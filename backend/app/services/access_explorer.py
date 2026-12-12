"""Per-table access insights: column masks, row filters, and attribute suggestions.

Lets a signed-in user browse Unity Catalog (search or a lazy catalog/schema/table tree) and
explain, for one table, which columns the metastore ABAC mask policies will mask for them,
whether the app-managed row filter hides rows, and which identity attributes they could
request to gain access. The analysis is read-only: it mirrors the ``has_sensitivity`` and
``has_row_access`` UDF semantics in Python over information_schema metadata and the caller's
app-managed attribute assignments, and previews who would review each suggested request.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from contextvars import ContextVar
from typing import Any, NamedTuple, TypeVar

from databricks.sdk.errors import NotFound

from backend.app.clients.cache import TtlCache
from backend.app.clients.sql import SqlExecutor, string_literal
from backend.app.clients.workspace import WorkspaceClientFactory
from backend.app.core.concurrency import run_parallel
from backend.app.core.config import AppConfig
from backend.app.core.errors import InvalidRequestError, NotFoundError
from backend.app.models.data_access import compose_access_path
from backend.app.models.access_explorer import (
    AnalyzeTableRequest,
    ApproverPreview,
    AvailableSubscription,
    ColumnAccessInsight,
    ColumnAccessState,
    ColumnTagMap,
    RequestRouteKind,
    RowFilterInsight,
    SuggestedAttribute,
    SuggestedAttributeKind,
    TableAccessInsight,
    TableSearchHit,
    TableSearchResult,
    TreeCatalog,
    TreeCatalogList,
    TreeSchema,
    TreeSchemaList,
    TreeTable,
    TreeTableList,
)
from backend.app.models.access_request import (
    SENSITIVITY_ATTRIBUTE_KEY,
    SUBSCRIPTION_REQUEST_KEY,
    AccessRequestStatus,
)
from backend.app.models.mask_rule import MaskRuleKind
from backend.app.models.user import CurrentUser
from backend.app.services.access_requests import AccessRequestService
from backend.app.services.data_access import DataAccessService
from backend.app.services.identity_attributes import IdentityAttributeService
from backend.app.services.mask_rules import MaskRuleService
from backend.app.services.row_filters import RowFilterService

logger = logging.getLogger(__name__)

T = TypeVar("T")

# Approver-routing memo for the analyze call running in this context (see analyze_table).
_ROUTING_LOOKUPS: ContextVar[Any] = ContextVar("explorer_routing_lookups", default=None)

_GEO_TYPES = frozenset({"geometry", "geography"})
_TREE_LIMIT = 500
_METADATA_REFRESH_SECONDS = 120
_IDENT_MAX = 255


def _require_identifier(value: str, label: str) -> str:
    """Validate a raw catalog/schema name used as a SQL string literal filter.

    Args:
        value: Name supplied by the caller.
        label: Kind of securable, used in the error message.

    Returns:
        The stripped name.

    Raises:
        InvalidRequestError: If the name is empty, too long, or contains control characters.
    """
    name = (value or "").strip()
    if not name or len(name) > _IDENT_MAX or any(ch in name for ch in "\x00\n\r"):
        raise InvalidRequestError(f"Invalid {label} name")
    return name


_BASE_TAG_KEYS = ("row_filter",)


def _tag_keys(
    mask_rule_key: str,
    data_type_key: str,
    access_keys: tuple[str, ...] = ("access_path",),
    sensitivity_keys: tuple[str, ...] = ("sensitivity",),
) -> tuple[str, ...]:
    """Governed tag names the explorer reads; access, sensitivity, mask rule, and data type come from settings."""
    return tuple(
        dict.fromkeys((*access_keys, *sensitivity_keys, *_BASE_TAG_KEYS, mask_rule_key, data_type_key))
    )


class _ColumnSource(NamedTuple):
    """One source column that a view column reads, from ``system.access.column_lineage``."""

    table_full_name: str
    column_name: str


def has_sensitivity_access(held_paths: set[str], required_path: str) -> bool:
    """Mirror has_sensitivity(): exact match or held path is a prefix of the required path.

    Comparison is case-insensitive and prefix matching respects dotted segments, so holding
    ``pii`` grants ``pii.high`` but holding ``pi`` does not.

    Args:
        held_paths: Sensitivity paths the user holds (e.g. ``pii`` or ``pii.high``).
        required_path: The column's ``access_path.sensitivity`` path.

    Returns:
        True if any held path grants the required path; False for an empty required path.
    """
    required = required_path.strip().lower()
    if not required:
        return False
    for held in held_paths:
        value = held.strip().lower()
        if not value:
            continue
        if required == value or required.startswith(f"{value}."):
            return True
    return False


class AccessExplorerService:
    """Read-only explorer that explains a user's effective access to Unity Catalog tables.

    Args:
        config: App configuration (policy names, ABAC function schema).
        sql: SQL executor used for information_schema lookups.
        identity_attributes: Source of the caller's attribute assignments and definitions.
        mask_rules: Mask rule registry used to describe denied-column presentation.
        row_filters: Row-filter service used as a fallback to find table attachments.
        access_requests: Optional request service used to preview approver routing; when
            omitted, every suggestion is shown as routed to app admins.
        data_access: Optional data-access settings used for tagged-level grant suggestions.
        metadata_cache: Optional cache for tree listings, search hits, and per-table metadata
            (refreshed in the background).
        workspace: Optional client factory; table and table-tag reads use the REST APIs.
    """

    def __init__(
        self,
        config: AppConfig,
        sql: SqlExecutor,
        identity_attributes: IdentityAttributeService,
        mask_rules: MaskRuleService,
        row_filters: RowFilterService,
        access_requests: AccessRequestService | None = None,
        data_access: DataAccessService | None = None,
        metadata_cache: TtlCache | None = None,
        workspace: WorkspaceClientFactory | None = None,
        subscriptions: Any = None,
        app_settings: Any = None,
    ) -> None:
        self._config = config
        self._sql = sql
        self._metadata_cache = metadata_cache
        self._workspace = workspace
        self._identity = identity_attributes
        self._mask_rules = mask_rules
        self._row_filters = row_filters
        self._access_requests = access_requests
        self._data_access = data_access
        self._subscriptions = subscriptions
        self._app_settings = app_settings

    def _hidden_schemas(self) -> set[str]:
        """Lower-cased schema names configured to stay hidden in Access Explorer."""
        if self._app_settings is None:
            return set()
        return {s.strip().lower() for s in self._app_settings.get_settings().hidden_schemas if s.strip()}

    def search_tables(self, query: str, *, limit: int = 40) -> TableSearchResult:
        """Find tables whose ``catalog.schema.table`` name contains a substring.

        Matching is a case-insensitive literal substring (``_`` and ``%`` are not wildcards)
        over tables visible to the SQL executor's identity.

        Args:
            query: Search text; must be at least 2 characters after trimming.
            limit: Maximum hits to return, clamped to 1-100.

        Returns:
            Matching tables ordered by full name.

        Raises:
            InvalidRequestError: If the query is shorter than 2 characters.
        """
        q = (query or "").strip()
        if len(q) < 2:
            raise InvalidRequestError("Search query must be at least 2 characters")
        limit = max(1, min(limit, 100))
        catalog_filter = self._enrolled_catalog_sql("table_catalog")
        if catalog_filter is None:
            return TableSearchResult(tables=[], total=0)
        # instr() is a literal substring match, so _ and % in names are not wildcards.
        needle = string_literal(q.lower())
        hidden = self._hidden_schemas()
        hidden_sql = (
            f"AND lower(table_schema) NOT IN ({', '.join(string_literal(s) for s in sorted(hidden))})"
            if hidden
            else ""
        )
        rows = self._cached(
            ("table-search", q.lower(), limit, catalog_filter, hidden_sql),
            lambda: self._sql.query(
                f"""
                SELECT table_catalog, table_schema, table_name
                FROM system.information_schema.tables
                WHERE instr(lower(concat_ws('.', table_catalog, table_schema, table_name)), {needle}) > 0
                  {catalog_filter}
                  {hidden_sql}
                ORDER BY table_catalog, table_schema, table_name
                LIMIT {limit}
                """
            ),
        )
        tables = [
            TableSearchHit(
                catalog_name=str(row["table_catalog"]),
                schema_name=str(row["table_schema"]),
                table_name=str(row["table_name"]),
            )
            for row in rows
        ]
        return TableSearchResult(tables=tables, total=len(tables))

    # --- tree browser (lazy: one level per request) ---------------------------------

    def list_catalogs(self) -> TreeCatalogList:
        """List enrollment-tagged catalogs for the top level of the tree browser.

        Returns:
            Up to the tree limit of catalogs, with ``truncated`` set when more exist.
        """
        enrolled = self._enrolled_catalogs()
        truncated = len(enrolled) > _TREE_LIMIT
        items = [TreeCatalog(catalog_name=name) for name in enrolled[:_TREE_LIMIT]]
        return TreeCatalogList(catalogs=items, total=len(items), truncated=truncated)

    def list_schemas(self, catalog: str) -> TreeSchemaList:
        """List schemas in a catalog for the tree browser, excluding ``information_schema``.

        Args:
            catalog: Catalog name.

        Returns:
            Up to the tree limit of schemas, with ``truncated`` set when more exist.

        Raises:
            InvalidRequestError: If the catalog name is invalid or not enrollment-tagged.
        """
        name = _require_identifier(catalog, "catalog")
        self._require_enrolled_catalog(name)
        hidden = self._hidden_schemas()
        hidden_sql = (
            f"AND lower(schema_name) NOT IN ({', '.join(string_literal(s) for s in sorted(hidden))})"
            if hidden
            else ""
        )
        rows = self._cached(
            ("tree-schemas", name.lower(), hidden_sql),
            lambda: self._sql.query(
                f"""
                SELECT schema_name
                FROM system.information_schema.schemata
                WHERE catalog_name = {string_literal(name)}
                  AND schema_name <> 'information_schema'
                  {hidden_sql}
                ORDER BY schema_name
                LIMIT {_TREE_LIMIT + 1}
                """
            ),
        )
        truncated = len(rows) > _TREE_LIMIT
        items = [TreeSchema(catalog_name=name, schema_name=str(r["schema_name"])) for r in rows[:_TREE_LIMIT]]
        return TreeSchemaList(schemas=items, total=len(items), truncated=truncated)

    def list_tables(self, catalog: str, schema: str) -> TreeTableList:
        """List tables and views in a schema for the tree browser.

        Args:
            catalog: Catalog name.
            schema: Schema name.

        Returns:
            Up to the tree limit of tables, with ``truncated`` set when more exist.

        Raises:
            InvalidRequestError: If the catalog or schema name is invalid or not enrolled.
        """
        cat = _require_identifier(catalog, "catalog")
        sch = _require_identifier(schema, "schema")
        self._require_enrolled_catalog(cat)
        rows = self._cached(
            ("tree-tables", cat.lower(), sch.lower()),
            lambda: self._sql.query(
                f"""
                SELECT table_name, table_type
                FROM system.information_schema.tables
                WHERE table_catalog = {string_literal(cat)}
                  AND table_schema = {string_literal(sch)}
                ORDER BY table_name
                LIMIT {_TREE_LIMIT + 1}
                """
            ),
        )
        truncated = len(rows) > _TREE_LIMIT
        items = [
            TreeTable(
                catalog_name=cat,
                schema_name=sch,
                table_name=str(r["table_name"]),
                table_type=str(r.get("table_type") or ""),
            )
            for r in rows[:_TREE_LIMIT]
        ]
        return TreeTableList(tables=items, total=len(items), truncated=truncated)

    def analyze_table(self, request: AnalyzeTableRequest, user: CurrentUser) -> TableAccessInsight:
        """Explain column masks, row filters, and attribute gaps for one table.

        Args:
            request: Three-part ``catalog.schema.table`` name.
            user: The signed-in user whose attributes are evaluated.

        Returns:
            Access insight and suggested attribute requests (including data-access).

        Raises:
            InvalidRequestError: If the name is not a valid three-part table name or the
                catalog is not enrollment-tagged.
            NotFoundError: If the table does not exist or is not visible.
        """
        lookups = self._access_requests.routing_lookups() if self._access_requests is not None else None
        token = _ROUTING_LOOKUPS.set(lookups)
        try:
            return self._analyze_table(request, user)
        finally:
            _ROUTING_LOOKUPS.reset(token)

    def _analyze_table(self, request: AnalyzeTableRequest, user: CurrentUser) -> TableAccessInsight:
        """Body of :meth:`analyze_table`; approver routing reads share one memo per call."""
        parts = [p for p in request.resolved_name().split(".") if p]
        if len(parts) != 3:
            raise InvalidRequestError("Analyze a catalog.schema.table (table-level access only)")
        catalog, schema, table = parts[0], parts[1], parts[2]
        _require_identifier(catalog, "catalog")
        _require_identifier(schema, "schema")
        _require_identifier(table, "table")
        self._require_enrolled_catalog(catalog)
        access_keys, review_key, review_value, separator = self._access_tag_keys()
        obj_tag_keys = {*access_keys, review_key}
        table_type, columns, table_column_tags, object_tags = self._cached(
            ("table-analysis", f"{catalog}.{schema}.{table}".lower(), access_keys, review_key),
            lambda: self._load_table_metadata(catalog, schema, table, obj_tag_keys),
        )
        is_view = table_type == "VIEW"

        lineage_error: str | None = None
        view_sources: dict[str, list[_ColumnSource]] = {}
        source_tags: dict[str, dict[str, dict[str, str]]] = {}
        tags_by_col: dict[str, dict[str, str]] = {}
        if is_view:
            # Views carry no column tags; each column inherits from its lineage sources.
            def _load_view_lineage() -> tuple[
                dict[str, list[_ColumnSource]], str | None, dict[str, dict[str, dict[str, str]]]
            ]:
                vs, lerr = self._view_column_sources(catalog, schema, table)
                stags: dict[str, dict[str, dict[str, str]]] = {}
                for source_table in sorted({s.table_full_name for group in vs.values() for s in group}):
                    src_catalog, src_schema, src_table = source_table.split(".")
                    stags[source_table] = self._column_tags_for_table(src_catalog, src_schema, src_table)
                return vs, lerr, stags

            view_sources, lineage_error, source_tags = self._cached(
                ("view-lineage", f"{catalog}.{schema}.{table}".lower(), access_keys),
                _load_view_lineage,
            )
        else:
            tags_by_col = table_column_tags

        held = self._held_attribute_values(user)
        sensitivity_held = held.get("sensitivity", set())
        rules_by_key = {r.rule_key.lower(): r for r in self._mask_rules.list_rules().rules}

        insights: list[ColumnAccessInsight] = []
        for col in columns:
            col_name = str(col["column_name"])
            col_type = None if col.get("full_data_type") is None else str(col["full_data_type"])
            if is_view:
                insights.append(
                    self._inherited_column_insight(
                        column_name=col_name,
                        sql_type=col_type,
                        sources=view_sources.get(col_name.lower(), []),
                        source_tags=source_tags,
                        sensitivity_held=sensitivity_held,
                        rules_by_key=rules_by_key,
                        lineage_error=lineage_error,
                    )
                )
                continue
            raw_tags = tags_by_col.get(col_name, {})
            tags = self._column_tag_map(raw_tags, table_tags=object_tags)
            insights.append(
                self._column_insight(
                    column_name=col_name,
                    sql_type=col_type,
                    tags=tags,
                    sensitivity_held=sensitivity_held,
                    rules_by_key=rules_by_key,
                )
            )

        if is_view:
            row_filters = self._inherited_row_filters(catalog, schema, table, held, view_sources, source_tags)
        else:
            row_filters = [self._row_filter_insight(catalog, schema, table, held, tags_by_col)]
        row_filter = (
            row_filters[0]
            if row_filters
            else RowFilterInsight(attached=False, notes="No row_filter inherited from source tables.")
        )
        suggestions = self._suggestions(insights, row_filters, held)
        dac = self._data_access_suggestion(
            "table",
            f"{catalog}.{schema}.{table}",
            held,
            tags=object_tags,
            keys=(access_keys, review_key, review_value, separator),
            user=user,
        )
        if dac is not None:
            suggestions = [dac, *suggestions]
        masked = sum(
            1
            for c in insights
            if c.access_state in {ColumnAccessState.MASKED, ColumnAccessState.GEO_MASKED}
            and not c.user_has_access
        )
        unmasked = sum(1 for c in insights if c.user_has_access)
        summary_parts = [
            f"{len(insights)} columns",
            f"{unmasked} unmasked for you" if unmasked else "no unmasked governed columns",
            f"{masked} still masked" if masked else "no masked columns pending",
        ]
        if row_filter.attached:
            if row_filter.user_can_see_rows:
                summary_parts.append(f"row filter {row_filter.dimension_key} allows some/all rows")
            else:
                summary_parts.append(f"row filter {row_filter.dimension_key} hides all rows")
        else:
            summary_parts.append("no row filter")
        if dac is not None:
            summary_parts.append(f"data access tag {dac.attribute_value}")

        available_subscriptions = self._available_subscriptions_for_table(f"{catalog}.{schema}.{table}", user)

        return TableAccessInsight(
            table_full_name=f"{catalog}.{schema}.{table}",
            securable_level="table",
            catalog_name=catalog,
            schema_name=schema,
            table_name=table,
            table_type=table_type,
            columns=insights,
            row_filter=row_filter,
            row_filters=row_filters,
            suggestions=suggestions,
            available_subscriptions=available_subscriptions,
            summary="; ".join(summary_parts),
        )

    def _load_table_metadata(
        self, catalog: str, schema: str, table: str, tag_keys: set[str]
    ) -> tuple[str, list[dict[str, Any]], dict[str, dict[str, str]], dict[str, str]]:
        """Load table type, columns, column tags, and access/review tags for one table.

        Uses the Unity Catalog REST APIs for the table and its own tags (no warehouse time) and
        one information_schema query for column tags. Falls back to information_schema for
        everything when no workspace client is configured or the REST reads fail.

        Raises:
            NotFoundError: If the table does not exist or is not visible.
        """
        full_name = f"{catalog}.{schema}.{table}"
        if self._workspace is not None:
            try:
                info, column_tags, object_tags = run_parallel(
                    lambda: self._workspace.admin().tables.get(full_name),
                    lambda: self._column_tags_for_table(catalog, schema, table),
                    lambda: self._rest_table_tags(full_name, tag_keys),
                )
            except NotFound as exc:
                raise NotFoundError(f"Table '{full_name}' was not found") from exc
            except Exception as exc:  # noqa: BLE001 - fall back to information_schema
                logger.warning(
                    "REST table lookup failed for %s; using information_schema: %s", full_name, exc
                )
            else:
                raw_type = getattr(info.table_type, "value", info.table_type)
                columns = [
                    {"column_name": c.name, "full_data_type": c.type_text}
                    for c in sorted(info.columns or [], key=lambda c: c.position or 0)
                ]
                return str(raw_type or "").strip().upper(), columns, column_tags, object_tags

        exists, columns, column_tags, object_tags = run_parallel(
            lambda: self._sql.query(
                f"""
                SELECT table_type
                FROM system.information_schema.tables
                WHERE table_catalog = {string_literal(catalog)}
                  AND table_schema = {string_literal(schema)}
                  AND table_name = {string_literal(table)}
                LIMIT 1
                """
            ),
            lambda: self._sql.query(
                f"""
                SELECT column_name, full_data_type
                FROM system.information_schema.columns
                WHERE table_catalog = {string_literal(catalog)}
                  AND table_schema = {string_literal(schema)}
                  AND table_name = {string_literal(table)}
                ORDER BY ordinal_position
                """
            ),
            lambda: self._column_tags_for_table(catalog, schema, table),
            lambda: self._object_tags("table", full_name, tag_keys),
        )
        if not exists:
            raise NotFoundError(f"Table '{full_name}' was not found")
        return str(exists[0].get("table_type") or "").strip().upper(), columns, column_tags, object_tags

    def _rest_table_tags(self, full_name: str, keys: set[str]) -> dict[str, str]:
        """Read the table's own tags for ``keys`` from the entity tag assignments API."""
        out: dict[str, str] = {}
        for item in self._workspace.admin().entity_tag_assignments.list("tables", full_name):
            key = (item.tag_key or "").strip().lower()
            if key in keys and item.tag_value is not None:
                out[key] = str(item.tag_value).strip()
        return out

    def _subscriptions_covering_table(self, full_name: str, user: CurrentUser | None) -> list[str]:
        """Return display names of active subscriptions that grant ``user`` read access to ``full_name``."""
        if user is None or self._subscriptions is None:
            return []
        parts = [p.strip("`").lower() for p in full_name.split(".") if p.strip("`")]
        if len(parts) != 3:
            return []
        catalog, schema, table = parts
        targets = {
            f"{catalog}.{schema}.{table}",
            f"{catalog}.{schema}",
            catalog,
        }
        me = {n.lower() for n in (user.user_name, user.email) if n}
        groups = {g.lower() for g in user.attribute_groups}
        read_privs = {"SELECT", "ALL PRIVILEGES"}
        names: list[str] = []
        for sub in self._subscriptions.list_subscriptions():
            if not sub.in_effect() or sub.last_sync is None or not sub.last_sync.active:
                continue
            subject_match = any(
                (s.principal_type.value == "USER" and s.principal_name.lower() in me)
                or (s.principal_type.value == "GROUP" and s.principal_name.lower() in groups)
                for s in sub.subjects
            )
            if not subject_match:
                continue
            grant_match = any(
                g.privilege.upper() in read_privs and g.full_name.strip("`").lower() in targets
                for g in sub.last_sync.grants
            )
            if grant_match:
                names.append(sub.display_name or sub.name)
        return sorted(set(names), key=str.lower)

    def _available_subscriptions_for_table(
        self, full_name: str, user: CurrentUser | None
    ) -> list[AvailableSubscription]:
        """Return requestable active subscriptions covering ``full_name`` that ``user`` is not yet in."""
        if user is None or self._subscriptions is None:
            return []
        parts = [p.strip("`").lower() for p in full_name.split(".") if p.strip("`")]
        if len(parts) != 3:
            return []
        catalog, schema, table = parts
        targets = {f"{catalog}.{schema}.{table}", f"{catalog}.{schema}", catalog}
        me = {n.lower() for n in (user.user_name, user.email) if n}
        groups = {g.lower() for g in user.attribute_groups}
        read_privs = {"SELECT", "ALL PRIVILEGES"}

        pending_by_sub: dict[str, str] = {}
        if self._access_requests is not None:
            for req in self._access_requests._storage.access_requests.list_for_requester(user.user_name):  # noqa: SLF001
                if (
                    req.attribute_key.lower() == SUBSCRIPTION_REQUEST_KEY
                    and req.status == AccessRequestStatus.PENDING
                ):
                    pending_by_sub[req.attribute_value] = req.request_id

        available: list[AvailableSubscription] = []
        for sub in self._subscriptions.list_subscriptions():
            if not sub.requestable or not sub.in_effect() or sub.last_sync is None or not sub.last_sync.active:
                continue
            already_member = any(
                (s.principal_type.value == "USER" and s.principal_name.lower() in me)
                or (s.principal_type.value == "GROUP" and s.principal_name.lower() in groups)
                for s in sub.subjects
            )
            if already_member:
                continue
            grant_match = any(
                g.privilege.upper() in read_privs and g.full_name.strip("`").lower() in targets
                for g in sub.last_sync.grants
            )
            if not grant_match:
                continue
            approvers = [
                ApproverPreview(principal_name=a.principal_name, principal_type=a.principal_type.value)
                for a in sub.approvers
            ]
            available.append(
                AvailableSubscription(
                    subscription_id=sub.subscription_id,
                    name=sub.name,
                    display_name=sub.display_name,
                    description=sub.description,
                    expires_at=sub.expires_at,
                    routed_to=RequestRouteKind.CATEGORY_APPROVERS if approvers else RequestRouteKind.APP_ADMINS,
                    approvers=approvers,
                    pending_request_id=pending_by_sub.get(sub.subscription_id),
                )
            )
        available.sort(key=lambda item: item.display_name.lower())
        return available

    def _data_access_suggestion(
        self,
        level: str,
        full_name: str,
        held: dict[str, set[str]],
        *,
        tags: dict[str, str] | None = None,
        keys: tuple[str, str, str] | None = None,
        user: CurrentUser | None = None,
    ) -> SuggestedAttribute | None:
        """Build a data-access suggestion when the object has both required tags.

        Args:
            level: ``catalog``, ``schema``, or ``table``.
            full_name: Object full name.
            held: Attribute values the user already holds, keyed by attribute.
            tags: Object tags already loaded for the access/review keys; read when omitted.
            keys: ``(access_key, review_key, review_value)`` already resolved; read when omitted.

        Returns:
            A suggestion when the object is eligible; None otherwise.
        """
        access_keys, review_key, review_value, separator = keys or self._access_tag_keys()
        if tags is None:
            tags = self._object_tags(level, full_name, {*access_keys, review_key})
        access_value = compose_access_path(tags, access_keys, separator)
        if not access_value:
            return None
        if (tags.get(review_key) or "").lower() != review_value:
            return None
        # Identity key may differ from the UC tag(s) (e.g. key=data_access, tags=domain+subdomain).
        definition = self._definition_for_access_tag()
        attribute_key = (definition.key if definition is not None else access_keys[0]).lower()
        held_values = {v.lower() for v in held.get(attribute_key, set())}
        already_by_attr = access_value.lower() in held_values or any(
            access_value.lower().startswith(f"{h}.") for h in held_values
        )
        via_subscriptions = (
            self._subscriptions_covering_table(full_name, user)
            if level == "table" and not already_by_attr
            else []
        )
        already = already_by_attr or bool(via_subscriptions)
        allowed = {v.lower() for v in (definition.allowed_values if definition else [])}
        requestable = (
            not already and definition is not None and (not allowed or access_value.lower() in allowed)
        )
        routing = None
        if self._access_requests is not None:
            routing = self._access_requests.resolve_attribute_routing(
                attribute_key, access_value, _ROUTING_LOOKUPS.get()
            )
        routed_to = RequestRouteKind.APP_ADMINS
        approvers: list[ApproverPreview] = []
        resolved = None
        if routing is not None:
            routed_to = (
                RequestRouteKind.CATEGORY_APPROVERS
                if routing["routed_to"].value == "category_approvers"
                else RequestRouteKind.APP_ADMINS
            )
            resolved = routing["resolved_category"]
            approvers = [
                ApproverPreview(
                    principal_name=a.principal_name,
                    principal_type=a.principal_type.value,
                )
                for a in routing["approvers"]
            ]
        who = (
            ", ".join(a.principal_name for a in approvers)
            if routed_to == RequestRouteKind.CATEGORY_APPROVERS and approvers
            else "app admins"
        )
        if already_by_attr:
            reason = f"You already hold {attribute_key}={access_value}"
        elif via_subscriptions:
            label = "subscription" if len(via_subscriptions) == 1 else "subscriptions"
            reason = f"You already have access via {label} {', '.join(via_subscriptions)}"
        elif definition is None:
            joined_tags = ", ".join(access_keys)
            reason = (
                f"{level.title()} is tagged {access_value}, but no Identity attribute is linked "
                f"to governed tag '{joined_tags}' — create or edit a definition under "
                "Identity → Definitions"
            )
        elif requestable:
            reason = f"Request {attribute_key}={access_value} for this {level}; reviewed by {who}"
        else:
            reason = (
                f"{level.title()} is tagged {access_value} but that value is not in the "
                f"'{attribute_key}' allowed values yet"
            )
        return SuggestedAttribute(
            kind=SuggestedAttributeKind.DATA_ACCESS,
            attribute_key=attribute_key,
            attribute_value=access_value,
            reason=reason,
            requestable=requestable,
            already_held=already_by_attr,
            request_path=f"/identity?tab=request&key={attribute_key}&value={access_value}"
            if requestable
            else None,
            column_names=[],
            covers_paths=[access_value],
            is_hierarchy_parent=False,
            routed_to=routed_to,
            resolved_category=resolved,
            approvers=approvers,
            granted_by_subscriptions=via_subscriptions,
        )

    def _column_tags_for_table(self, catalog: str, schema: str, table: str) -> dict[str, dict[str, str]]:
        """Read explorer-relevant column tags for one table or view, keyed by column name."""
        access_keys = self._access_tag_keys()[0]
        sens_keys = tuple(self._mask_rules.sensitivity_tag_keys())
        tag_in_list = ", ".join(
            string_literal(k) for k in _tag_keys(*self._mask_rules.tag_keys(), access_keys, sens_keys)
        )
        tag_rows = self._sql.query(
            f"""
            SELECT column_name, tag_name, tag_value
            FROM system.information_schema.column_tags
            WHERE catalog_name = {string_literal(catalog)}
              AND schema_name = {string_literal(schema)}
              AND table_name = {string_literal(table)}
              AND lower(tag_name) IN ({tag_in_list})
            """
        )
        tags_by_col: dict[str, dict[str, str]] = defaultdict(dict)
        for row in tag_rows:
            name = str(row["column_name"])
            key = str(row["tag_name"]).strip().lower()
            value = None if row.get("tag_value") is None else str(row["tag_value"])
            if key and value is not None:
                tags_by_col[name][key] = value
        return dict(tags_by_col)

    def _view_column_sources(
        self, catalog: str, schema: str, view: str
    ) -> tuple[dict[str, list[_ColumnSource]], str | None]:
        """Map each view column to the source table columns it reads, from column lineage.

        Lineage is recorded by Unity Catalog when queries run, so a view that has never been
        queried has no rows. Keys are lower-cased view column names.

        Returns:
            ``(sources, error)``; ``error`` is set when lineage could not be read.
        """
        full_name = f"{catalog}.{schema}.{view}"
        try:
            rows = self._sql.query(
                f"""
                SELECT DISTINCT target_column_name, source_table_full_name, source_column_name
                FROM system.access.column_lineage
                WHERE lower(target_table_full_name) = lower({string_literal(full_name)})
                  AND source_table_full_name IS NOT NULL
                  AND source_column_name IS NOT NULL
                LIMIT 5000
                """
            )
        except Exception as exc:  # noqa: BLE001 - lineage is optional for analysis
            logger.warning("Could not read column lineage for %s: %s", full_name, exc)
            return {}, str(exc)
        sources: dict[str, list[_ColumnSource]] = defaultdict(list)
        for row in rows:
            source_table = str(row["source_table_full_name"])
            if source_table.count(".") != 2:
                continue
            target = str(row["target_column_name"]).lower()
            source = _ColumnSource(source_table, str(row["source_column_name"]))
            if source not in sources[target]:
                sources[target].append(source)
        return dict(sources), None

    def _inherited_column_insight(
        self,
        *,
        column_name: str,
        sql_type: str | None,
        sources: list[_ColumnSource],
        source_tags: dict[str, dict[str, dict[str, str]]],
        sensitivity_held: set[str],
        rules_by_key: dict,
        lineage_error: str | None,
    ) -> ColumnAccessInsight:
        """Classify a view column using the governance tags of its source columns.

        When several sources are governed, the column is reported as the strictest one: the
        first governed source the user does not hold, otherwise the first governed source.
        Every source is named in the notes.
        """
        if not sources:
            note = (
                f"Could not read column lineage: {lineage_error}"
                if lineage_error
                else "No column lineage recorded yet. Query this view once so UC records its sources."
            )
            insight = self._column_insight(
                column_name=column_name,
                sql_type=sql_type,
                tags=ColumnTagMap(),
                sensitivity_held=sensitivity_held,
                rules_by_key=rules_by_key,
            )
            return insight.model_copy(update={"notes": note})

        candidates: list[tuple[_ColumnSource, ColumnAccessInsight]] = []
        for source in sources:
            raw = source_tags.get(source.table_full_name, {}).get(source.column_name, {})
            tags = self._column_tag_map(raw)
            candidates.append(
                (
                    source,
                    self._column_insight(
                        column_name=column_name,
                        sql_type=sql_type,
                        tags=tags,
                        sensitivity_held=sensitivity_held,
                        rules_by_key=rules_by_key,
                    ),
                )
            )
        governed = [c for c in candidates if c[1].access_state != ColumnAccessState.NOT_GOVERNED]
        pool = governed or candidates
        denied = [c for c in pool if not c[1].user_has_access]
        _, chosen = (denied or pool)[0]
        names = ", ".join(f"{s.table_full_name}.{s.column_name}" for s, _ in candidates)
        note = f"Inherited from {names}."
        if chosen.notes:
            note = f"{note} {chosen.notes}"
        return chosen.model_copy(update={"notes": note})

    def _inherited_row_filters(
        self,
        catalog: str,
        schema: str,
        view: str,
        held: dict[str, set[str]],
        sources: dict[str, list[_ColumnSource]],
        source_tags: dict[str, dict[str, dict[str, str]]],
    ) -> list[RowFilterInsight]:
        """One row-filter insight per distinct ``row_filter`` dimension on any source column."""
        first_column: dict[str, tuple[str, str]] = {}
        for view_column, group in sorted(sources.items()):
            for source in group:
                dim = (
                    source_tags.get(source.table_full_name, {}).get(source.column_name, {}).get("row_filter")
                    or ""
                ).strip()
                if dim and dim.lower() not in first_column:
                    first_column[dim.lower()] = (dim, view_column)
        return [
            self._row_filter_insight(catalog, schema, view, held, {column: {"row_filter": dim}})
            for dim, column in first_column.values()
        ]

    def _column_tag_map(
        self, raw: dict[str, str], table_tags: dict[str, str] | None = None
    ) -> ColumnTagMap:
        """Column tags read from a lower-case tag dict, using configured access, sensitivity, mask rule, and data type keys.

        When a sensitive column has not yet received the table's access-path tags (e.g. before
        the next Data Access sync propagates them), falls back to ``table_tags``.
        """
        mask_rule_key, data_type_key = self._mask_rules.tag_keys()
        access_keys, _review_key, _review_value, separator = self._access_tag_keys()
        sens_keys = self._mask_rules.sensitivity_tag_keys()
        merged_access = {
            k: raw.get(k) or (table_tags or {}).get(k) or "" for k in access_keys
        }
        return ColumnTagMap(
            sensitivity_category=compose_access_path(merged_access, access_keys, separator),
            sensitivity=compose_access_path(raw, sens_keys, separator),
            mask_rule=raw.get(mask_rule_key),
            data_type=raw.get(data_type_key),
            row_filter=raw.get("row_filter"),
        )

    def _access_tag_keys(self) -> tuple[tuple[str, ...], str, str, str]:
        """Return ``(access_tag_keys, review_tag_key, review_tag_value, hierarchy_separator)``."""
        settings = self._data_access.get_settings().settings if self._data_access is not None else None
        keys = tuple(k.lower() for k in (settings.access_tag_keys if settings else ["access_path"]))
        return (
            keys,
            (settings.review_tag_key if settings else "data_governance_status").lower(),
            (settings.review_tag_value if settings else "ready").strip().lower(),
            settings.hierarchy_separator if settings else ".",
        )

    def _cached(self, key: tuple, loader: Callable[[], T]) -> T:
        """Load through the metadata cache (background refresh) when one is configured."""
        if self._metadata_cache is None:
            return loader()
        return self._metadata_cache.get_or_refresh(key, loader, refresh_after=_METADATA_REFRESH_SECONDS)

    def _enrolled_catalogs(self) -> list[str]:
        """Return enrollment-tagged catalogs, or empty when data-access is unavailable."""
        if self._data_access is None:
            return []
        return self._data_access.list_enrolled_catalogs()

    def _enrolled_catalog_sql(self, column: str) -> str | None:
        """Return an AND-clause limiting ``column`` to enrolled catalogs, or None if none."""
        enrolled = self._enrolled_catalogs()
        if not enrolled:
            return None
        allowed = ", ".join(string_literal(c.lower()) for c in enrolled)
        return f"AND lower({column}) IN ({allowed})"

    def _require_enrolled_catalog(self, catalog: str) -> None:
        """Raise if ``catalog`` is not in the enrollment-tag perimeter."""
        enrolled = {c.lower() for c in self._enrolled_catalogs()}
        if catalog.lower() not in enrolled:
            tag_key = "data_access_controlled"
            if self._data_access is not None:
                tag_key = self._data_access.get_settings().settings.enrollment_catalog_tag_key
            raise InvalidRequestError(
                f"Catalog '{catalog}' is not enrolled (missing '{tag_key}' catalog tag)"
            )

    def _definition_for_access_tag(self, access_tag_key: str | None = None):
        """Find the Identity attribute whose key or governed tags match the configured data-access tag(s)."""
        return self._identity.find_data_access_definition(access_tag_key)

    def _object_tags(self, level: str, full_name: str, keys: set[str]) -> dict[str, str]:
        """Read access/review tags for one catalog, schema, or table."""
        key_sql = ", ".join(string_literal(k) for k in sorted(keys))
        if level == "catalog":
            rows = self._sql.query(
                f"""
                SELECT tag_name, tag_value FROM system.information_schema.catalog_tags
                WHERE catalog_name = {string_literal(full_name)}
                  AND lower(tag_name) IN ({key_sql})
                """
            )
        elif level == "schema":
            catalog, schema = full_name.split(".", 1)
            rows = self._sql.query(
                f"""
                SELECT tag_name, tag_value FROM system.information_schema.schema_tags
                WHERE catalog_name = {string_literal(catalog)}
                  AND schema_name = {string_literal(schema)}
                  AND lower(tag_name) IN ({key_sql})
                """
            )
        else:
            catalog, schema, table = full_name.split(".", 2)
            rows = self._sql.query(
                f"""
                SELECT tag_name, tag_value FROM system.information_schema.table_tags
                WHERE catalog_name = {string_literal(catalog)}
                  AND schema_name = {string_literal(schema)}
                  AND table_name = {string_literal(table)}
                  AND lower(tag_name) IN ({key_sql})
                """
            )
        out: dict[str, str] = {}
        for row in rows:
            key = str(row["tag_name"]).strip().lower()
            value = None if row.get("tag_value") is None else str(row["tag_value"]).strip()
            if key and value is not None:
                out[key] = value
        return out

    def _held_attribute_values(self, user: CurrentUser) -> dict[str, set[str]]:
        """Group the user's active attribute values by lower-cased attribute key."""
        held: dict[str, set[str]] = defaultdict(set)
        for item in self._identity.list_for_user(user).assignments:
            held[item.attribute_key.lower()].add(item.attribute_value)
        return held

    def _column_insight(
        self,
        *,
        column_name: str,
        sql_type: str | None,
        tags: ColumnTagMap,
        sensitivity_held: set[str],
        rules_by_key: dict,
    ) -> ColumnAccessInsight:
        """Classify one column against the metastore mask policies.

        A column is governed only when it carries ``access_path``, ``sensitivity``,
        and ``data_type`` tags. Geometry/geography columns fall under the geo policies (denied
        values become NULL); all other governed columns use the variant mask policy, whose
        denied presentation comes from the ``mask_rule`` tag (unknown or missing rules fall
        back to ``full``).

        Args:
            column_name: Column name.
            sql_type: Full SQL data type from information_schema, if known.
            tags: Governance tags on the column.
            sensitivity_held: Sensitivity paths the user holds.
            rules_by_key: Mask rule definitions keyed by lower-cased rule key.

        Returns:
            The column's access state, required sensitivity path, and mask details.
        """
        category = (tags.sensitivity_category or "").strip()
        sensitivity = (tags.sensitivity or "").strip()
        data_type = (tags.data_type or "").strip().lower()
        has_auth_tags = bool(category and sensitivity)
        required = f"{category}.{sensitivity}" if has_auth_tags else None
        user_has = has_sensitivity_access(sensitivity_held, required) if required else False

        if not has_auth_tags or not data_type:
            return ColumnAccessInsight(
                column_name=column_name,
                data_type=sql_type,
                tags=tags,
                access_state=ColumnAccessState.NOT_GOVERNED,
                required_sensitivity_path=required,
                user_has_access=True if not has_auth_tags else user_has,
                notes=(
                    "Missing access_path, sensitivity, or data_type tag — "
                    "not matched by the metastore mask policy."
                    if not (has_auth_tags and data_type)
                    else None
                ),
            )

        if data_type in _GEO_TYPES:
            return ColumnAccessInsight(
                column_name=column_name,
                data_type=sql_type,
                tags=tags,
                access_state=ColumnAccessState.GEO_MASKED if not user_has else ColumnAccessState.UNMASKED,
                required_sensitivity_path=required,
                user_has_access=user_has,
                mask_rule_key=None,
                mask_handler=None,
                mask_kind=None,
                mask_description="Geometry/geography columns return NULL when denied",
                policy_name=(
                    "mask_sensitivity_geometry" if data_type == "geometry" else "mask_sensitivity_geography"
                ),
                notes="Authorized via has_sensitivity; denied values become NULL (geo policy).",
            )

        rule_key = (tags.mask_rule or "full").strip() or "full"
        rule = rules_by_key.get(rule_key.lower())
        if rule is None:
            handler = "full"
            kind = MaskRuleKind.BUILTIN.value
            description = "Unknown mask_rule — falls back to full redact"
        else:
            handler = rule.handler
            kind = rule.kind.value
            description = rule.description

        return ColumnAccessInsight(
            column_name=column_name,
            data_type=sql_type,
            tags=tags,
            access_state=ColumnAccessState.UNMASKED if user_has else ColumnAccessState.MASKED,
            required_sensitivity_path=required,
            user_has_access=user_has,
            mask_rule_key=rule_key,
            mask_handler=handler,
            mask_kind=kind,
            mask_description=description,
            policy_name=self._config.mask_variant_policy_name,
            notes=(None if user_has else f"Denied presentation via apply_mask_rule handler '{handler}'."),
        )

    def _row_filter_insight(
        self,
        catalog: str,
        schema: str,
        table: str,
        held: dict[str, set[str]],
        tags_by_col: dict[str, dict[str, str]],
    ) -> RowFilterInsight:
        """Describe whether the app row filter applies to the table and what the user sees.

        The dimension is taken from a ``row_filter`` column tag on the table, falling back to
        the row-filter service's attachment index. Mirrors ``has_row_access``: holding ``*``
        passes every row, holding specific values passes matching rows, and holding nothing
        for the dimension denies every row.

        Args:
            catalog: Catalog name.
            schema: Schema name.
            table: Table name.
            held: The user's held attribute values keyed by lower-cased attribute key.
            tags_by_col: Governance tags already loaded for the table's columns.

        Returns:
            Row-filter insight; ``attached`` is False when no dimension applies or the
            attachment lookup failed.
        """
        policy_name = self._config.row_filter_policy_name
        function_name = f"{self._config.app_catalog}.{self._config.abac_function_schema}.has_row_access"
        # Prefer the column tags already loaded for this table (works even if the
        # dimension is not yet registered in the app pack).
        tag_match: tuple[str, str] | None = None
        for column_name, tags in tags_by_col.items():
            dim = (tags.get("row_filter") or "").strip()
            if dim:
                tag_match = (column_name, dim)
                break
        if tag_match is None:
            return RowFilterInsight(
                attached=False,
                policy_name=policy_name,
                function_name=function_name,
                notes="No row_filter tag on this table.",
            )
        col, dim = tag_match

        values = sorted(held.get(dim.lower(), set()), key=str.lower)
        has_star = any(v == "*" for v in values)
        can_see = bool(values)  # any value (including *) means some rows; empty = none
        return RowFilterInsight(
            attached=True,
            dimension_key=dim,
            column_name=col,
            policy_name=policy_name,
            function_name=function_name,
            user_has_wildcard=has_star,
            user_values=values,
            user_can_see_rows=can_see,
            notes=(
                "You hold * — all rows pass the filter."
                if has_star
                else (
                    f"You hold {', '.join(values)} — only matching rows are visible."
                    if values
                    else f"No '{dim}' attribute — has_row_access denies every row."
                )
            ),
        )

    def _suggestions(
        self,
        columns: list[ColumnAccessInsight],
        row_filters: list[RowFilterInsight],
        held: dict[str, set[str]],
    ) -> list[SuggestedAttribute]:
        """Build attribute requests that would widen the user's access to the table.

        Produces one sensitivity suggestion per distinct missing leaf path (no broader
        hierarchy parents). For a row-filtered table without ``*``, also suggests ``*`` and
        each concrete dimension value the user lacks; row-filter requests always route to
        app admins and are only requestable once the dimension's attribute definition exists.

        Args:
            columns: Column insights for the table.
            row_filters: Row-filter insights for the table, one per dimension (views can have several).
            held: All held attribute values keyed by lower-cased attribute key.

        Returns:
            Suggestions ordered leaf paths first, then row-filter values.
        """
        path_to_cols: dict[str, list[str]] = defaultdict(list)
        path_canonical: dict[str, str] = {}
        for col in columns:
            if col.user_has_access or not col.required_sensitivity_path:
                continue
            if col.access_state == ColumnAccessState.NOT_GOVERNED:
                continue
            path = col.required_sensitivity_path
            key = path.lower()
            path_canonical[key] = path
            path_to_cols[key].append(col.column_name)

        allowed = {v.lower(): v for v in self._sensitivity_allowed_values()}
        suggestions: list[SuggestedAttribute] = []

        # One suggestion per distinct required leaf path (deduped across columns).
        # Broader hierarchy parents are omitted so users only see the specific access they need.
        for key, cols in sorted(path_to_cols.items(), key=lambda item: item[0]):
            path = path_canonical[key]
            suggestions.append(
                self._sensitivity_suggestion(
                    path=path,
                    column_names=cols,
                    covers_paths=[path],
                    is_parent=False,
                    reason=(f"Unmask {len(cols)} column(s) that require sensitivity path {path}"),
                    requestable=key in allowed or not allowed,
                )
            )

        for row_filter in row_filters:
            suggestions.extend(self._row_filter_suggestions(row_filter, held))
        return suggestions

    def _row_filter_suggestions(
        self, row_filter: RowFilterInsight, held: dict[str, set[str]]
    ) -> list[SuggestedAttribute]:
        """Requests that would reveal more rows for one row-filter dimension."""
        suggestions: list[SuggestedAttribute] = []
        if row_filter.attached and row_filter.dimension_key and not row_filter.user_has_wildcard:
            dim = row_filter.dimension_key
            held_dim = held.get(dim.lower(), set())
            dim_def = None
            allowed: list[str] = []
            try:
                dim_def = self._identity.get_definition(dim)
                allowed = list(dim_def.allowed_values)
            except Exception:  # noqa: BLE001 - missing definition is a valid explorer state
                dim_def = None
            # Always offer * (full row access) when the user does not hold it.
            star_allowed = not allowed or any(v == "*" for v in allowed)
            if "*" not in {v.lower() for v in held_dim} and star_allowed:
                suggestions.append(
                    self._row_filter_suggestion(
                        dim=dim,
                        value="*",
                        column_name=row_filter.column_name,
                        requestable=dim_def is not None,
                        reason=(
                            (
                                f"Row filter dimension '{dim}' is tagged on this table but has no "
                                "identity attribute definition yet — an admin must create it "
                                "(Row filters page) before requests can be submitted."
                            )
                            if dim_def is None
                            else (
                                f"Row filter on column {row_filter.column_name} uses dimension "
                                f"'{dim}'. Request * to see all rows"
                            )
                        ),
                    )
                )
            # Also offer concrete dimension values the user does not already hold.
            for value in allowed:
                if value == "*" or value.lower() in {v.lower() for v in held_dim}:
                    continue
                suggestions.append(
                    self._row_filter_suggestion(
                        dim=dim,
                        value=value,
                        column_name=row_filter.column_name,
                        requestable=True,
                        reason=(
                            f"Row filter on column {row_filter.column_name}: request "
                            f"{dim}={value} to see matching rows"
                        ),
                    )
                )
        return suggestions

    def _row_filter_suggestion(
        self,
        *,
        dim: str,
        value: str,
        column_name: str | None,
        reason: str,
        requestable: bool,
    ) -> SuggestedAttribute:
        """Build a row-filter suggestion annotated with its approval routing preview.

        Designated dimension approvers win when configured; otherwise app admins review.
        """
        routing = (
            self._access_requests.resolve_attribute_routing(dim, value, _ROUTING_LOOKUPS.get())
            if self._access_requests is not None
            else {
                "resolved_category": None,
                "routed_to": RequestRouteKind.APP_ADMINS,
                "approvers": [],
            }
        )
        routed = routing["routed_to"]
        route_kind = routed if isinstance(routed, RequestRouteKind) else RequestRouteKind(str(routed))
        approvers = [
            ApproverPreview(
                principal_name=a.principal_name,
                principal_type=a.principal_type.value
                if hasattr(a.principal_type, "value")
                else str(a.principal_type),
            )
            for a in routing["approvers"]
        ]
        route_note = (
            "App admins will review (no dimension approvers configured)."
            if route_kind == RequestRouteKind.APP_ADMINS
            else (
                f"Routed to {dim} approvers: "
                + ", ".join(f"{a.principal_name} ({a.principal_type})" for a in approvers)
            )
        )
        return SuggestedAttribute(
            kind=SuggestedAttributeKind.ROW_FILTER,
            attribute_key=dim,
            attribute_value=value,
            reason=f"{reason}. {route_note}",
            requestable=requestable,
            request_path=(f"/identity?tab=request&key={dim}&value={value}" if requestable else None),
            column_names=[column_name] if column_name else [],
            covers_paths=[value],
            is_hierarchy_parent=False,
            routed_to=route_kind,
            resolved_category=routing["resolved_category"],
            approvers=approvers,
        )

    def _sensitivity_suggestion(
        self,
        *,
        path: str,
        column_names: list[str],
        covers_paths: list[str],
        is_parent: bool,
        reason: str,
        requestable: bool,
    ) -> SuggestedAttribute:
        """Build a sensitivity suggestion annotated with its approval routing preview.

        Routing goes to the approvers of the most-specific configured category covering
        ``path``, else to app admins (always app admins when no request service is wired).

        Args:
            path: Sensitivity path to request.
            column_names: Columns the grant would unmask.
            covers_paths: Required leaf paths the grant satisfies.
            is_parent: Whether ``path`` is a broader hierarchy parent of the leaves.
            reason: Human-readable reason; the routing note is appended.
            requestable: Whether the UI should allow submitting the request.

        Returns:
            The suggestion with routing kind, resolved category, and approver preview.
        """
        routing = (
            self._access_requests.resolve_routing(path, _ROUTING_LOOKUPS.get())
            if self._access_requests is not None
            else {
                "resolved_category": None,
                "routed_to": RequestRouteKind.APP_ADMINS,
                "approvers": [],
            }
        )
        routed = routing["routed_to"]
        route_kind = routed if isinstance(routed, RequestRouteKind) else RequestRouteKind(str(routed))
        approvers = [
            ApproverPreview(
                principal_name=a.principal_name,
                principal_type=a.principal_type.value
                if hasattr(a.principal_type, "value")
                else str(a.principal_type),
            )
            for a in routing["approvers"]
        ]
        route_note = (
            "App admins will review (no category approvers configured)."
            if route_kind == RequestRouteKind.APP_ADMINS
            else (
                f"Routed to {routing['resolved_category']} approvers: "
                + ", ".join(f"{a.principal_name} ({a.principal_type})" for a in approvers)
            )
        )
        return SuggestedAttribute(
            kind=SuggestedAttributeKind.SENSITIVITY,
            attribute_key=SENSITIVITY_ATTRIBUTE_KEY,
            attribute_value=path,
            reason=f"{reason}. {route_note}",
            requestable=requestable,
            request_path=f"/identity?tab=request&value={path}",
            column_names=column_names,
            covers_paths=covers_paths,
            is_hierarchy_parent=is_parent,
            routed_to=route_kind,
            resolved_category=routing["resolved_category"],
            approvers=approvers,
        )

    def _sensitivity_allowed_values(self) -> list[str]:
        """Return the sensitivity attribute vocabulary, or an empty list if unavailable."""
        try:
            definition = self._identity.get_definition(SENSITIVITY_ATTRIBUTE_KEY)
        except Exception:  # noqa: BLE001
            return []
        return list(definition.allowed_values)
