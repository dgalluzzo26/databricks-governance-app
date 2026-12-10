from __future__ import annotations

from typing import Any

import pytest

from backend.app.core.errors import InvalidRequestError, UpstreamError
from backend.app.models.identity_attribute import (
    AssignAttributeRequest,
    GovernedTagSummary,
    UpsertAttributeDefinitionRequest,
    ValueSource,
)
from backend.app.models.principal import PrincipalKind
from backend.app.models.row_filter import AttachRowFilterRequest, UpsertRowFilterDimensionRequest
from backend.app.services.identity_attributes import IdentityAttributeService
from backend.app.services.row_filters import RowFilterService, build_policy_sql
from backend.app.services.value_seed import run_seed_sql, validate_seed_sql
from backend.tests.test_identity_attributes import FakeGovernedTags, _admin


class FakeSql:
    configured = True

    def __init__(self) -> None:
        self.executed: list[str] = []
        self.column_tags: list[dict[str, Any]] = []
        self.seed_rows: list[dict[str, Any]] = [{"abbreviation": "NY"}, {"abbreviation": "CA"}]

    def query(self, statement: str, parameters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        if "column_tags" in statement:
            rows = self.column_tags
            if parameters and parameters.get("table"):
                pass
            if "table_name =" in statement:
                rows = [
                    r
                    for r in rows
                    if f"table_name = '{r['table_name']}'" in statement
                    or (parameters and parameters.get("table") == r["table_name"])
                ]
            return rows
        if "table_tags" in statement or "schema_tags" in statement or "catalog_tags" in statement:
            return [{"kind": "table", "tag_value": "finance"}]
        if "abac_policy_definitions" in statement:
            return []
        if "AS seed" in statement:
            return self.seed_rows
        return []

    def execute(self, statement: str, parameters: dict[str, Any] | None = None) -> None:
        self.executed.append(statement)


class RowFilterTags(FakeGovernedTags):
    def __init__(self) -> None:
        super().__init__()
        self.tags["row_filter"] = GovernedTagSummary(
            tag_key="row_filter", values=["geo_region"], value_count=1
        )

    def ensure_values(self, tag_key: str, values: list[str]) -> GovernedTagSummary:
        tag = self.tags.get(tag_key) or GovernedTagSummary(tag_key=tag_key, values=[], value_count=0)
        merged = [*tag.values, *[v for v in values if v not in tag.values]]
        self.tags[tag_key] = tag.model_copy(update={"values": merged, "value_count": len(merged)})
        return self.tags[tag_key]


class FakeWorkspace:
    app_client_id = "app-sp-id"
    admin_client_id = "admin-sp-id"


def _services(container) -> tuple[IdentityAttributeService, RowFilterService, FakeSql]:  # noqa: ANN001
    sql = FakeSql()
    tags = RowFilterTags()
    identity: IdentityAttributeService = container.identity_attributes
    identity._governed_tags = tags  # type: ignore[assignment]
    identity._sql = sql  # type: ignore[assignment]
    service = RowFilterService(
        container.config,
        FakeWorkspace(),
        sql,
        container.storage,
        tags,
        identity,  # type: ignore[arg-type]
    )
    return identity, service, sql


def _ensure_data_access(identity: IdentityAttributeService, actor: object) -> None:
    identity.upsert_definition(
        UpsertAttributeDefinitionRequest(key="data_access", governed_tag_keys=["access_path"]),
        actor,  # type: ignore[arg-type]
    )


def test_seed_sql_accepts_more_than_five_hundred_values() -> None:
    class Sql:
        configured = True

        def query(self, statement: str, parameters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
            assert "AS seed" in statement
            return [{"v": str(i)} for i in range(600)]

    values = run_seed_sql(Sql(), "SELECT DISTINCT disaster_number FROM t")  # type: ignore[arg-type]
    assert len(values) == 600
    assert values[0] == "0"
    assert values[-1] == "99"


def test_seed_sql_must_be_single_select() -> None:
    assert validate_seed_sql("SELECT DISTINCT a FROM t;") == "SELECT DISTINCT a FROM t"
    assert validate_seed_sql("-- note\nWITH x AS (SELECT 1) SELECT * FROM x")
    with pytest.raises(InvalidRequestError, match="single statement"):
        validate_seed_sql("SELECT 1; DROP TABLE t")
    with pytest.raises(InvalidRequestError, match="SELECT"):
        validate_seed_sql("DELETE FROM t")


def test_free_form_definition_always_allows_star(container) -> None:  # noqa: ANN001
    identity, _, _ = _services(container)
    actor = _admin()
    definition = identity.upsert_definition(
        UpsertAttributeDefinitionRequest(
            key="region", value_source=ValueSource.FREE_FORM, allowed_values=["East", "West"]
        ),
        actor,  # type: ignore[arg-type]
    )
    assert definition.allowed_values == ["*", "East", "West"]
    for value in ["*", "east"]:
        saved = identity.assign(
            AssignAttributeRequest(
                principal_name="analyst@example.com",
                principal_type=PrincipalKind.USER,
                attribute_key="region",
                attribute_value=value,
            ),
            actor,  # type: ignore[arg-type]
        )
        assert saved.attribute_value in {"*", "East"}
    with pytest.raises(InvalidRequestError, match="not allowed"):
        identity.assign(
            AssignAttributeRequest(
                principal_name="analyst@example.com",
                principal_type=PrincipalKind.USER,
                attribute_key="region",
                attribute_value="North",
            ),
            actor,  # type: ignore[arg-type]
        )


def test_sql_definition_seeds_values(container) -> None:  # noqa: ANN001
    identity, _, _ = _services(container)
    definition = identity.upsert_definition(
        UpsertAttributeDefinitionRequest(
            key="state", value_source=ValueSource.SQL, value_sql="SELECT DISTINCT abbreviation FROM t"
        ),
        _admin(),  # type: ignore[arg-type]
    )
    assert definition.value_source == ValueSource.SQL
    assert definition.allowed_values == ["*", "CA", "NY"]


def test_empty_seed_result_does_not_wipe_values(container) -> None:  # noqa: ANN001
    identity, _, sql = _services(container)
    request = UpsertAttributeDefinitionRequest(
        key="state", value_source=ValueSource.SQL, value_sql="SELECT DISTINCT abbreviation FROM t"
    )
    identity.upsert_definition(request, _admin())  # type: ignore[arg-type]
    sql.seed_rows = []
    with pytest.raises(InvalidRequestError, match="no values"):
        identity.refresh_definition("state", _admin())  # type: ignore[arg-type]
    assert identity.get_definition("state").allowed_values == ["*", "CA", "NY"]


def test_governed_tag_definition_still_requires_tags() -> None:
    with pytest.raises(ValueError, match="governed tag key"):
        UpsertAttributeDefinitionRequest(key="x")
    with pytest.raises(ValueError, match="value_sql"):
        UpsertAttributeDefinitionRequest(key="x", value_source=ValueSource.SQL)


def test_upsert_dimension_regenerates_policy(container) -> None:  # noqa: ANN001
    identity, service, sql = _services(container)
    actor = _admin()
    _ensure_data_access(identity, actor)
    dim = service.upsert_dimension(
        UpsertRowFilterDimensionRequest(
            access_path="finance",
            name="state",
            value_source=ValueSource.SQL,
            value_sql="SELECT abbreviation FROM t",
        ),
        actor,  # type: ignore[arg-type]
    )
    assert dim.key == "finance.state"
    assert dim.access_path == "finance"
    assert dim.allowed_value_count == 2
    policy = next(s for s in sql.executed if "CREATE OR REPLACE POLICY" in s)
    assert "has_tag('row_filter')" in policy
    assert "WHEN has_tag_value('data_access_controlled', 'true')" in policy
    assert "EXCEPT `app-sp-id`, `admin-sp-id`" in policy
    assert "geo_region" not in policy
    assert any("CREATE OR REPLACE FUNCTION" in s for s in sql.executed)


def test_row_filter_assignment_is_in_renewal_inbox_for_scope_approver(container) -> None:  # noqa: ANN001
    from datetime import UTC, datetime, timedelta

    from backend.app.models.access_request import UpsertCategoryApproverRequest
    from backend.app.models.identity_attribute import AssignAttributeRequest
    from backend.app.services.access_requests import AccessRequestService

    identity, service, _sql = _services(container)
    actor = _admin()
    _ensure_data_access(identity, actor)
    service.upsert_dimension(
        UpsertRowFilterDimensionRequest(
            access_path="finance",
            name="state",
            value_source=ValueSource.SQL,
            value_sql="SELECT abbreviation FROM t",
        ),
        actor,  # type: ignore[arg-type]
    )
    access = AccessRequestService(container.storage, identity)
    access.upsert_approver(
        UpsertCategoryApproverRequest(
            category_path="finance",
            principal_name="finance.lead@example.com",
            principal_type=PrincipalKind.USER,
        ),
        actor,  # type: ignore[arg-type]
    )
    finance_lead = type(
        "U", (), {"user_name": "finance.lead@example.com", "is_admin": False, "groups": ["users"]}
    )()
    grant = identity.assign(
        AssignAttributeRequest(
            principal_name="analyst@example.com",
            principal_type=PrincipalKind.USER,
            attribute_key="finance.state",
            attribute_value="CA",
            expires_at=datetime.now(UTC) + timedelta(days=10),
        ),
        actor,  # type: ignore[arg-type]
    )
    inbox = access.approvals_inbox(finance_lead)  # type: ignore[arg-type]
    renewal_ids = {
        item.assignment.assignment_id
        for item in inbox.items
        if item.kind.value == "RENEWAL" and item.assignment is not None
    }
    assert grant.assignment_id in renewal_ids


def test_upsert_dimension_retries_policy_when_tag_value_is_missing(
    container, monkeypatch: pytest.MonkeyPatch
) -> None:  # noqa: ANN001
    monkeypatch.setattr("backend.app.services.row_filters.time.sleep", lambda _s: None)
    identity, service, sql = _services(container)
    _ensure_data_access(identity, _admin())
    attempts = {"n": 0}
    original = sql.execute

    def execute(statement: str, parameters: dict[str, Any] | None = None) -> None:
        if "CREATE OR REPLACE POLICY" in statement:
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise UpstreamError(
                    "SQL statement failed: [RequestId=x ErrorClass=INVALID_PARAMETER_VALUE."
                    "UC_INVALID_POLICY_CONDITION] Invalid tag value 'state' for key 'row_filter'."
                )
        original(statement, parameters)

    sql.execute = execute  # type: ignore[method-assign]
    dim = service.upsert_dimension(
        UpsertRowFilterDimensionRequest(
            access_path="finance",
            name="state",
            value_source=ValueSource.SQL,
            value_sql="SELECT abbreviation FROM t",
        ),
        _admin(),  # type: ignore[arg-type]
    )
    assert dim.key == "finance.state"
    assert attempts["n"] == 2
    assert "has_tag('row_filter')" in sql.executed[-1]


def test_policy_sql_matches_every_dimension() -> None:
    text = build_policy_sql(
        "rf_by_dimension", "`c`.`s`.`has_row_access`", "row_filter", ["state", "region"], []
    )
    assert "has_tag('row_filter')" in text
    assert "has_tag_value('row_filter'" not in text
    assert "WHEN has_tag_value('data_access_controlled', 'true')" in text
    assert "EXCEPT" not in text
    assert "USING COLUMNS (c, get_column_tag_value(c, 'row_filter'))" in text


def test_attach_enforces_one_dimension_per_table(container) -> None:  # noqa: ANN001
    identity, service, sql = _services(container)
    actor = _admin()
    _ensure_data_access(identity, actor)
    for name in ["state", "region"]:
        service.upsert_dimension(
            UpsertRowFilterDimensionRequest(
                access_path="finance",
                name=name,
                value_source=ValueSource.FREE_FORM,
                allowed_values=["A"],
            ),
            actor,  # type: ignore[arg-type]
        )
    service.attach(
        AttachRowFilterRequest(
            table_full_name="cat.sch.us_states",
            column_name="abbreviation",
            dimension="finance.state",
        ),
        actor,  # type: ignore[arg-type]
    )
    assert "SET TAGS ('row_filter' = 'finance.state')" in sql.executed[-1]

    sql.column_tags = [
        {
            "catalog_name": "cat",
            "schema_name": "sch",
            "table_name": "us_states",
            "column_name": "abbreviation",
            "tag_value": "finance.state",
        }
    ]
    with pytest.raises(InvalidRequestError, match="one dimension per table"):
        service.attach(
            AttachRowFilterRequest(
                table_full_name="cat.sch.us_states",
                column_name="region_code",
                dimension="finance.region",
            ),
            actor,  # type: ignore[arg-type]
        )
    with pytest.raises(InvalidRequestError, match="three-part"):
        service.attach(
            AttachRowFilterRequest(
                table_full_name="sch.us_states", column_name="x", dimension="finance.state"
            ),
            actor,  # type: ignore[arg-type]
        )
    with pytest.raises(InvalidRequestError, match="Detach"):
        service.delete_dimension("finance.state", actor)  # type: ignore[arg-type]


def test_pack_with_no_dimensions_drops_policy_only_when_it_exists(container) -> None:  # noqa: ANN001
    """Databricks rejects DROP POLICY IF EXISTS; the drop must be guarded by a lookup."""
    _, service, sql = _services(container)
    service.ensure_pack(_admin())  # type: ignore[arg-type]
    assert not any("DROP POLICY" in s for s in sql.executed)

    original = sql.query

    def with_policy(statement: str, parameters=None):  # noqa: ANN001
        if "abac_policy_definitions" in statement:
            return [{"match_columns": "", "except_principals": ""}]
        return original(statement, parameters)

    sql.query = with_policy  # type: ignore[method-assign]
    service.ensure_pack(_admin())  # type: ignore[arg-type]
    drops = [s for s in sql.executed if "DROP POLICY" in s]
    assert drops == [f"DROP POLICY {service._config.row_filter_policy_name} ON METASTORE"]  # noqa: SLF001
    assert not any("IF EXISTS" in s for s in drops)


def test_pack_status_is_in_sync_with_no_dimensions_and_no_policy(container) -> None:  # noqa: ANN001
    _, service, _sql = _services(container)
    status = service.pack_status()
    assert status.policy_exists is False
    assert status.in_sync is True
