#!/usr/bin/env python3
"""Apply ``access_level`` (enterprise / restricted) tags to existing demo tables.

For every table in ``prog_*``, ``dga_*``, and ``ent_*`` catalogs:
  * Tags broadly-shareable summary / reference tables ``access_level = 'enterprise'``
    and removes any ``row_filter`` column tag from them so enterprise subscriptions
    can read rows without failing closed.
  * Tags all remaining tables ``access_level = 'restricted'``.

Safe to re-run (idempotent).

Example:
    python3 -u scripts/apply_access_level_tags.py \\
      --profile govapp-sbx-sp \\
      --warehouse-id 93f834d36e9c7fdb
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from seed_data_governance_demo import (  # noqa: E402
    ACCESS_LEVEL_TAG,
    DatabricksSql,
    ensure_access_level_policy,
    is_enterprise_table,
)

DEFAULT_PREFIXES = ("prog_", "dga_", "ent_")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True, help="Databricks CLI profile (SP or admin user)")
    parser.add_argument("--warehouse-id", required=True, help="SQL warehouse ID")
    parser.add_argument(
        "--prefixes",
        nargs="+",
        default=list(DEFAULT_PREFIXES),
        help="Catalog prefixes to update (default: prog_ dga_ ent_)",
    )
    parser.add_argument("--workers", type=int, default=12, help="Parallel SQL workers (default: 12)")
    parser.add_argument("--dry-run", action="store_true", help="Print planned changes without executing SQL")
    return parser.parse_args()


def _catalog_filter(prefixes: list[str], column: str = "table_catalog") -> str:
    return " OR ".join(f"{column} LIKE '{p}%'" for p in prefixes)


def _fqn(catalog: str, schema: str, table: str) -> str:
    return f"`{catalog}`.`{schema}`.`{table}`"


def main() -> None:
    args = _parse_args()
    if not args.dry_run:
        ensure_access_level_policy(args.profile)

    sql = DatabricksSql(args.profile, args.warehouse_id)
    cat_where = _catalog_filter(args.prefixes, "table_catalog")

    tables_rows = sql.execute(
        f"""
        SELECT table_catalog, table_schema, table_name
        FROM system.information_schema.tables
        WHERE table_schema != 'information_schema'
          AND ({cat_where})
        ORDER BY 1, 2, 3
        """
    )
    rf_rows = sql.execute(
        f"""
        SELECT catalog_name, schema_name, table_name, column_name
        FROM system.information_schema.column_tags
        WHERE tag_name = 'row_filter'
          AND ({_catalog_filter(args.prefixes, 'catalog_name')})
        """
    )
    rf_cols_by_table: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    for row in rf_rows:
        rf_cols_by_table[(str(row[0]), str(row[1]), str(row[2]))].append(str(row[3]))

    statements: list[tuple[str, str]] = []
    enterprise_count = 0
    restricted_count = 0
    unset_rf_count = 0

    for row in tables_rows:
        catalog, schema, table = str(row[0]), str(row[1]), str(row[2])
        enterprise = is_enterprise_table(table)
        level = "enterprise" if enterprise else "restricted"
        if enterprise:
            enterprise_count += 1
        else:
            restricted_count += 1
        fqn = _fqn(catalog, schema, table)
        statements.append((f"tag {catalog}.{schema}.{table} -> {level}", f"ALTER TABLE {fqn} SET TAGS ('{ACCESS_LEVEL_TAG}' = '{level}')"))
        if enterprise:
            for col in rf_cols_by_table.get((catalog, schema, table), []):
                unset_rf_count += 1
                statements.append(
                    (
                        f"unset row_filter {catalog}.{schema}.{table}.{col}",
                        f"ALTER TABLE {fqn} ALTER COLUMN `{col}` UNSET TAGS ('row_filter')",
                    )
                )

    print(
        f"Planned for {len(tables_rows)} tables: "
        f"{enterprise_count} enterprise, {restricted_count} restricted, "
        f"{unset_rf_count} row_filter column tags to remove "
        f"({len(statements)} SQL statements)."
    )
    if args.dry_run:
        return

    done = 0
    errors: list[str] = []
    total = len(statements)

    def _run(item: tuple[str, str]) -> tuple[str, Exception | None]:
        label, stmt = item
        try:
            sql.execute(stmt)
            return label, None
        except Exception as exc:  # noqa: BLE001
            return label, exc

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = [pool.submit(_run, item) for item in statements]
        for future in as_completed(futures):
            label, exc = future.result()
            done += 1
            if exc is not None:
                errors.append(f"{label}: {exc}")
                print(f"ERROR [{done}/{total}] {label}: {exc}", flush=True)
            elif done % 50 == 0 or done == total:
                print(f"Progress: {done}/{total} ({round(100 * done / total)}%)", flush=True)

    print(f"Done. Succeeded={total - len(errors)}, Failed={len(errors)}")
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
