"""Tests for automatic table -> column access-path and data_type tag propagation during sync."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from backend.app.repositories.memory import InMemoryStorageProvider
from backend.app.models.data_access import DataAccessSettings, SyncTrigger
from backend.app.services.column_tag_propagation import (
    ColumnTagRow,
    build_alter_column_set_tags_sql,
    normalize_uc_data_type,
    plan_column_tag_propagation,
)
from backend.app.services.data_access import DataAccessService
from backend.app.services.data_access_planner import TagRow


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("STRING", "string"),
        ("varchar(100)", "varchar"),
        ("CHAR(2)", "char"),
        ("INT", "int"),
        ("INTEGER", "int"),
        ("BIGINT", "bigint"),
        ("LONG", "bigint"),
        ("SMALLINT", "smallint"),
        ("TINYINT", "tinyint"),
        ("DOUBLE", "double"),
        ("FLOAT", "float"),
        ("DECIMAL(18,2)", "decimal"),
        ("BOOLEAN", "boolean"),
        ("BOOL", "boolean"),
        ("DATE", "date"),
        ("TIMESTAMP", "timestamp"),
        ("TIMESTAMP_NTZ", "timestamp_ntz"),
        ("ARRAY<STRING>", "array"),
        ("MAP<STRING, INT>", "map"),
        ("STRUCT<a: INT>", "struct"),
        ("GEOMETRY(4326)", "geometry"),
        ("GEOGRAPHY(4326)", "geography"),
        ("", None),
        (None, None),
        ("UNKNOWN_CUSTOM", None),
    ],
)
def test_normalize_uc_data_type(raw: str | None, expected: str | None) -> None:
    assert normalize_uc_data_type(raw) == expected


@pytest.mark.parametrize(
    "access_keys,table_values",
    [
        (["domain", "dataset"], {"domain": "finance", "dataset": "budget"}),
        (
            ["domain", "business_unit", "dataset"],
            {"domain": "finance", "business_unit": "ocfo", "dataset": "budget"},
        ),
        (
            ["domain", "business_unit", "source_system", "dataset"],
            {
                "domain": "finance",
                "business_unit": "gpd",
                "source_system": "femago",
                "dataset": "panel",
            },
        ),
    ],
)
def test_plan_propagates_any_depth_and_missing_data_type(
    access_keys: list[str],
    table_values: dict[str, str],
) -> None:
    """Works dynamically for 2-, 3-, or 4-level access_tag_keys + missing data_type."""
    settings = DataAccessSettings(
        access_tag_key=access_keys[0],
        access_tag_keys=access_keys,
        sensitivity_tag_keys=["information_type", "data_element"],
    )
    table_tags = [
        TagRow(level="table", catalog="prog", schema="s", table="t", tag_name=k, tag_value=v)
        for k, v in table_values.items()
    ]
    # Column has sensitivity tags only — missing all access tags AND data_type
    col_tags = [
        ColumnTagRow("prog", "s", "t", "applicant_name", "information_type", "pii"),
        ColumnTagRow("prog", "s", "t", "applicant_name", "data_element", "name"),
        # Non-sensitive column should NOT be touched
        ColumnTagRow("prog", "s", "t", "record_id", "mask_rule", "full"),
    ]
    col_types = {
        ("prog.s.t", "applicant_name"): "VARCHAR(255)",
        ("prog.s.t", "record_id"): "STRING",
    }

    planned = plan_column_tag_propagation(settings, table_tags, col_tags, col_types)
    assert len(planned) == 1
    item = planned[0]
    assert item.full_name == "prog.s.t"
    assert item.column_name == "applicant_name"
    assert item.tags_to_set == {**table_values, "data_type": "varchar"}


def test_plan_skips_already_aligned_columns_and_views() -> None:
    settings = DataAccessSettings(
        access_tag_key="domain",
        access_tag_keys=["domain", "dataset"],
        sensitivity_tag_keys=["information_type", "data_element"],
    )
    table_tags = [
        TagRow("table", "c", "s", "tbl", "domain", "people"),
        TagRow("table", "c", "s", "tbl", "dataset", "survivors"),
        TagRow("table", "c", "s", "vw", "domain", "people"),
        TagRow("table", "c", "s", "vw", "dataset", "survivors"),
    ]
    col_tags = [
        # Already has everything matching
        ColumnTagRow("c", "s", "tbl", "ok_col", "domain", "people"),
        ColumnTagRow("c", "s", "tbl", "ok_col", "dataset", "survivors"),
        ColumnTagRow("c", "s", "tbl", "ok_col", "information_type", "pii"),
        ColumnTagRow("c", "s", "tbl", "ok_col", "data_type", "string"),
        # Drifted dataset tag + missing data_type
        ColumnTagRow("c", "s", "tbl", "drifted_col", "domain", "people"),
        ColumnTagRow("c", "s", "tbl", "drifted_col", "dataset", "old_dataset"),
        ColumnTagRow("c", "s", "tbl", "drifted_col", "information_type", "pii"),
        # View column should be ignored
        ColumnTagRow("c", "s", "vw", "view_col", "information_type", "pii"),
    ]
    col_types = {
        ("c.s.tbl", "drifted_col"): "DECIMAL(18,2)",
        ("c.s.vw", "view_col"): "STRING",
    }

    planned = plan_column_tag_propagation(
        settings, table_tags, col_tags, col_types, view_tables={"c.s.vw"}
    )
    assert len(planned) == 1
    assert planned[0].column_name == "drifted_col"
    assert planned[0].tags_to_set == {"dataset": "survivors", "data_type": "decimal"}


def test_build_alter_column_set_tags_sql() -> None:
    sql = build_alter_column_set_tags_sql(
        "individual_assistance.survivor_registrations.registrations",
        "applicant_name",
        {"domain": "people", "data_type": "string"},
    )
    assert sql == (
        "ALTER TABLE `individual_assistance`.`survivor_registrations`.`registrations` "
        "ALTER COLUMN `applicant_name` SET TAGS ('data_type' = 'string', 'domain' = 'people')"
    )


def test_sync_plans_and_applies_column_tags() -> None:
    storage = InMemoryStorageProvider()
    sql = MagicMock()
    sql.configured = True
    factory = MagicMock()
    svc = DataAccessService(storage=storage, sql=sql, factory=factory)

    # Configure 3-level data access + 2-level sensitivity
    settings = DataAccessSettings(
        access_tag_key="domain",
        access_tag_keys=["domain", "business_unit", "dataset"],
        sensitivity_tag_keys=["information_type", "data_element"],
    )
    storage.settings.put_many({"data_access": settings.model_dump(mode="json")}, "admin")

    svc._tag_loader = lambda _s: [
        TagRow("table", "finance", "budget", "records", "domain", "finance"),
        TagRow("table", "finance", "budget", "records", "business_unit", "ocfo"),
        TagRow("table", "finance", "budget", "records", "dataset", "budget"),
        TagRow("table", "finance", "budget", "records", "data_governance_status", "ready"),
    ]
    svc._grant_loader = lambda _s: []
    svc._group_loader = lambda _s: []
    svc._assignment_loader = lambda _s: []
    svc._member_loader = lambda _s, _g: []
    svc._column_tag_loader = lambda _s: (
        [
            ColumnTagRow("finance", "budget", "records", "account_no", "information_type", "fin"),
            ColumnTagRow("finance", "budget", "records", "account_no", "data_element", "bank_acct"),
        ],
        {("finance.budget.records", "account_no"): "STRING"},
        set(),
    )

    run = svc.run_sync(mode="dry_run", trigger=SyncTrigger.USER, actor="admin")
    assert run.summary is not None
    assert run.summary.column_tags_to_set == 1
    assert run.plan is not None
    assert len(run.plan.column_tags_to_set) == 1
    assert run.plan.column_tags_to_set[0].tags_to_set == {
        "domain": "finance",
        "business_unit": "ocfo",
        "dataset": "budget",
        "data_type": "string",
    }
    sql.execute.assert_not_called()

    # Now test _apply_column_tags executes the ALTER TABLE statement
    errors: list[str] = []
    svc._apply_column_tags(run.plan.column_tags_to_set, errors, concurrency=2)
    assert errors == []
    sql.execute.assert_called_once()
    executed_sql = sql.execute.call_args[0][0]
    assert "ALTER TABLE `finance`.`budget`.`records` ALTER COLUMN `account_no` SET TAGS" in executed_sql
    assert "'data_type' = 'string'" in executed_sql
    assert "'business_unit' = 'ocfo'" in executed_sql
