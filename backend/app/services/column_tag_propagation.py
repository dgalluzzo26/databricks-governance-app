"""Plan and build SQL for propagating table access tags & data_type onto sensitive columns.

Unity Catalog ABAC ``COLUMN MASK`` policies evaluate tags on the column itself (table tags
do not automatically inherit down to columns in UC policy expressions). During Data Access
sync, this module checks every base table carrying the configured ``access_tag_keys`` (2, 3,
4, or any number of levels) and ensures every column tagged with any configured
``sensitivity_tag_keys`` also carries:
  1. The table's contiguous access-path tags (filling missing or drifted values), and
  2. The ``data_type`` tag derived from Unity Catalog column metadata when missing.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.app.clients.sql import quote_identifier, string_literal
from backend.app.models.data_access import DataAccessSettings, PlannedColumnTag
from backend.app.services.data_access_planner import TagRow


@dataclass(frozen=True)
class ColumnTagRow:
    """One row from ``system.information_schema.column_tags``."""

    catalog: str
    schema: str
    table: str
    column: str
    tag_name: str
    tag_value: str

    @property
    def table_full_name(self) -> str:
        return f"{self.catalog}.{self.schema}.{self.table}"


_TYPE_ALIASES: dict[str, str] = {
    "string": "string",
    "char": "char",
    "varchar": "varchar",
    "tinyint": "tinyint",
    "byte": "tinyint",
    "smallint": "smallint",
    "short": "smallint",
    "int": "int",
    "integer": "int",
    "bigint": "bigint",
    "long": "bigint",
    "float": "float",
    "real": "float",
    "double": "double",
    "decimal": "decimal",
    "numeric": "decimal",
    "dec": "decimal",
    "boolean": "boolean",
    "bool": "boolean",
    "date": "date",
    "timestamp": "timestamp",
    "timestamp_ntz": "timestamp_ntz",
    "time": "time",
    "binary": "binary",
    "array": "array",
    "map": "map",
    "struct": "struct",
    "geometry": "geometry",
    "geography": "geography",
}


def normalize_uc_data_type(raw_type: str | None) -> str | None:
    """Map a Unity Catalog SQL data type string to the governed ``data_type`` tag value.

    Strips precision/scale/generic parameters (e.g. ``DECIMAL(18,2)`` -> ``decimal``,
    ``ARRAY<STRING>`` -> ``array``, ``GEOMETRY(4326)`` -> ``geometry``) and normalizes
    common SQL aliases (``INTEGER`` -> ``int``, ``LONG`` -> ``bigint``, ``BOOL`` -> ``boolean``).
    """
    if not raw_type:
        return None
    cleaned = raw_type.strip().lower()
    if not cleaned:
        return None
    # Strip trailing (...) or <...> type parameters
    for sep in ("(", "<", " "):
        if sep in cleaned:
            cleaned = cleaned.split(sep, 1)[0].strip()
    return _TYPE_ALIASES.get(cleaned)


def plan_column_tag_propagation(
    settings: DataAccessSettings,
    table_tag_rows: list[TagRow],
    column_tag_rows: list[ColumnTagRow],
    column_types: dict[tuple[str, str], str],
    *,
    view_tables: set[str] | None = None,
) -> list[PlannedColumnTag]:
    """Compute column tag updates needed for UC ABAC masking on sensitive columns.

    Args:
        settings: Active Data Access settings (provides ``access_tag_keys``,
            ``sensitivity_tag_keys``, and ``data_type_tag_key``).
        table_tag_rows: Table-level tag rows already loaded by sync.
        column_tag_rows: Column-level tag rows for enrolled catalogs.
        column_types: Map of ``(table_full_name_lower, column_name_lower)`` -> UC SQL data_type.
        view_tables: Optional set of lower-cased ``catalog.schema.table`` names that are views
            (skipped because ``ALTER TABLE ... ALTER COLUMN SET TAGS`` only applies to tables).

    Returns:
        Deterministic list of ``PlannedColumnTag`` entries, sorted by ``(full_name, column_name)``.
    """
    access_keys = [k.lower() for k in settings.access_tag_keys if k.strip()]
    sens_keys = {k.lower() for k in settings.sensitivity_tag_keys if k.strip()}
    dt_key = (settings.data_type_tag_key or "data_type").strip().lower()
    if not access_keys or not sens_keys:
        return []

    views = {v.lower() for v in (view_tables or set())}

    # 1. Collect table-level access tags per table (contiguous from root access key)
    raw_table_tags: dict[str, dict[str, str]] = {}
    table_display_name: dict[str, str] = {}
    for row in table_tag_rows:
        if row.level != "table" or not row.schema or not row.table:
            continue
        tname = f"{row.catalog}.{row.schema}.{row.table}"
        tkey = tname.lower()
        if tkey in views:
            continue
        k = row.tag_name.lower()
        if k in access_keys:
            table_display_name.setdefault(tkey, tname)
            raw_table_tags.setdefault(tkey, {})[k] = row.tag_value.strip()

    expected_access_by_table: dict[str, dict[str, str]] = {}
    for tkey, ttags in raw_table_tags.items():
        contiguous: dict[str, str] = {}
        for k in access_keys:
            val = (ttags.get(k) or "").strip()
            if not val:
                break
            contiguous[k] = val
        if contiguous:
            expected_access_by_table[tkey] = contiguous

    if not expected_access_by_table:
        return []

    # 2. Group column tags by (table_lower, col_lower)
    col_tags_map: dict[tuple[str, str], dict[str, str]] = {}
    col_display_name: dict[tuple[str, str], tuple[str, str]] = {}
    for crow in column_tag_rows:
        tkey = crow.table_full_name.lower()
        if tkey not in expected_access_by_table:
            continue
        ckey = crow.column.lower()
        pair = (tkey, ckey)
        col_display_name.setdefault(pair, (table_display_name.get(tkey, crow.table_full_name), crow.column))
        col_tags_map.setdefault(pair, {})[crow.tag_name.lower()] = crow.tag_value.strip()

    # 3. For every sensitive column, find missing/mismatched access tags + missing data_type
    planned: list[PlannedColumnTag] = []
    for (tkey, ckey), ctags in sorted(col_tags_map.items()):
        has_sensitivity = any(bool(ctags.get(sk)) for sk in sens_keys)
        if not has_sensitivity:
            continue

        tags_to_set: dict[str, str] = {}
        reasons: list[str] = []

        missing_or_drifted: list[str] = []
        for k, expected_val in expected_access_by_table[tkey].items():
            if (ctags.get(k) or "").strip() != expected_val:
                tags_to_set[k] = expected_val
                missing_or_drifted.append(k)
        if missing_or_drifted:
            reasons.append(f"propagate table access tags ({', '.join(missing_or_drifted)})")

        if dt_key and not (ctags.get(dt_key) or "").strip():
            raw_dt = column_types.get((tkey, ckey))
            norm_dt = normalize_uc_data_type(raw_dt)
            if norm_dt:
                tags_to_set[dt_key] = norm_dt
                reasons.append(f"set {dt_key}={norm_dt}")

        if tags_to_set:
            tname, cname = col_display_name[(tkey, ckey)]
            planned.append(
                PlannedColumnTag(
                    full_name=tname,
                    column_name=cname,
                    tags_to_set=tags_to_set,
                    reason="; ".join(reasons),
                )
            )

    return planned


def build_alter_column_set_tags_sql(
    full_name: str,
    column_name: str,
    tags_to_set: dict[str, str],
) -> str:
    """Build ``ALTER TABLE `cat`.`sch`.`tbl` ALTER COLUMN `col` SET TAGS (...)`` SQL."""
    parts = full_name.split(".")
    if len(parts) != 3:
        raise ValueError(f"Expected 3-part table name, got {full_name!r}")
    quoted_table = ".".join(quote_identifier(p) for p in parts)
    quoted_col = quote_identifier(column_name)
    pairs = ", ".join(
        f"{string_literal(k)} = {string_literal(v)}" for k, v in sorted(tags_to_set.items())
    )
    return f"ALTER TABLE {quoted_table} ALTER COLUMN {quoted_col} SET TAGS ({pairs})"
