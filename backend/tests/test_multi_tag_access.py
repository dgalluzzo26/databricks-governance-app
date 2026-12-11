"""Tests for ordered multi-tag data access (e.g. domain + subdomain -> domain.subdomain)."""

from __future__ import annotations

from backend.app.models.data_access import DataAccessSettings, compose_access_path
from backend.app.models.identity_attribute import (
    UpsertAttributeDefinitionRequest,
    ValueSource,
    is_data_access_definition,
)
from backend.app.services import abac_udfs
from backend.app.services.data_access_planner import TagRow, plan_data_access
from backend.app.services.governed_tags import GovernedTagService
from backend.app.services.identity_attributes import IdentityAttributeService


class _FakeTagPolicies:
    def __init__(self, tags: dict[str, list[str]]) -> None:
        self._tags = tags

    def get_tag_policy(self, key: str):
        from types import SimpleNamespace

        return SimpleNamespace(
            tag_key=key,
            description=f"Tag {key}",
            values=[SimpleNamespace(name=v) for v in self._tags[key]],
        )

    def list_tag_policies(self):
        return [self.get_tag_policy(k) for k in self._tags]


class _FakeWorkspace:
    def __init__(self, tags: dict[str, list[str]]) -> None:
        from types import SimpleNamespace

        self._client = SimpleNamespace(tag_policies=_FakeTagPolicies(tags))

    def admin(self):
        return self._client

    def app(self):
        return self._client


class _Admin:
    user_name = "admin@example.com"
    is_admin = True


def test_compose_access_path_handles_single_and_multi_tags() -> None:
    assert compose_access_path({"access_path": "finance.grants"}, ["access_path"]) == "finance.grants"
    assert (
        compose_access_path({"domain": "finance", "subdomain": "grants"}, ["domain", "subdomain"])
        == "finance.grants"
    )
    assert compose_access_path({"domain": "finance"}, ["domain", "subdomain"]) == "finance"
    assert compose_access_path({"subdomain": "grants"}, ["domain", "subdomain"]) is None


def test_data_access_settings_syncs_legacy_and_multi_tag_keys() -> None:
    s1 = DataAccessSettings(access_tag_keys=["domain", "subdomain"])
    assert s1.access_tag_keys == ["domain", "subdomain"]
    assert s1.access_tag_key == "domain"

    s2 = DataAccessSettings(access_tag_key="access_path")
    assert s2.access_tag_keys == ["access_path"]
    assert s2.access_tag_key == "access_path"


def test_is_data_access_definition_matches_multi_tag_keys() -> None:
    assert is_data_access_definition("data_access", ["domain", "subdomain"], ["domain", "subdomain"])
    assert not is_data_access_definition(
        "sensitivity", ["domain", "subdomain", "sensitivity"], ["domain", "subdomain"]
    )
    assert not is_data_access_definition("state", ["state"], ["domain", "subdomain"])


def test_planner_composes_domain_and_subdomain_tags() -> None:
    settings = DataAccessSettings(
        access_tag_keys=["domain", "subdomain"],
        review_tag_key="data_governance_status",
        review_tag_value="ready",
    )
    tags = [
        TagRow("table", "src_femago", "odp", "awards", "domain", "finance"),
        TagRow("table", "src_femago", "odp", "awards", "subdomain", "grants"),
        TagRow("table", "src_femago", "odp", "awards", "data_governance_status", "ready"),
    ]
    plan = plan_data_access(settings, tags, [], [])
    group_names = {g.name for g in plan.groups}
    assert "dac_finance_grants" in group_names
    assert any(
        g.full_name == "src_femago.odp.awards" and g.principal == "dac_finance_grants"
        for g in plan.grants_to_add
    )


def test_abac_udfs_support_multi_tag_access_keys() -> None:
    variant_sql = abac_udfs.build_mask_variant_sql(
        "`c`.`s`.`mask_variant`",
        "`c`.`s`.`has_sensitivity`",
        "`c`.`s`.`apply_mask_rule`",
        access_tag_keys=["domain", "subdomain"],
    )
    assert "domain STRING,\n  subdomain STRING," in variant_sql
    assert "concat_ws('.', domain, subdomain, sensitivity)" in variant_sql

    geo_sql = abac_udfs.build_geo_mask_sql(
        "geometry",
        "`c`.`s`.`mask_geometry_4326`",
        "`c`.`s`.`has_sensitivity`",
        access_tag_keys=["domain", "subdomain"],
    )
    assert "domain STRING,\n  subdomain STRING," in geo_sql
    assert "concat_ws('.', domain, subdomain, sensitivity)" in geo_sql


def test_identity_definition_syncs_settings_and_sensitivity_tags(container) -> None:  # noqa: ANN001
    from backend.app.clients.cache import TtlCache

    tags_svc = GovernedTagService(
        _FakeWorkspace(
            {
                "access_path": ["finance"],
                "domain": ["finance", "people"],
                "subdomain": ["grants", "survivors"],
                "sensitivity": ["pii", "financial"],
            }
        ),
        TtlCache(60),
    )
    svc = IdentityAttributeService(container.storage, tags_svc, sql=None)
    actor = _Admin()

    svc.upsert_definition(
        UpsertAttributeDefinitionRequest(
            key="data_access",
            value_source=ValueSource.GOVERNED_TAGS,
            governed_tag_keys=["access_path"],
        ),
        actor,  # type: ignore[arg-type]
    )
    svc.upsert_definition(
        UpsertAttributeDefinitionRequest(
            key="sensitivity",
            value_source=ValueSource.GOVERNED_TAGS,
            governed_tag_keys=["sensitivity"],
        ),
        actor,  # type: ignore[arg-type]
    )

    # Switch data_access to ["domain", "subdomain"] -> settings and sensitivity follow automatically.
    updated = svc.upsert_definition(
        UpsertAttributeDefinitionRequest(
            key="data_access",
            value_source=ValueSource.GOVERNED_TAGS,
            governed_tag_keys=["domain", "subdomain"],
        ),
        actor,  # type: ignore[arg-type]
    )
    assert updated.governed_tag_keys == ["domain", "subdomain"]
    assert svc.access_tag_keys() == ["domain", "subdomain"]

    sens = svc.get_definition("sensitivity")
    assert sens.governed_tag_keys == ["domain", "subdomain", "sensitivity"]


def test_four_level_access_and_two_level_sensitivity(container) -> None:  # noqa: ANN001
    from backend.app.clients.cache import TtlCache

    # 1. ABAC UDFs with 4 access tags + 2 sensitivity tags
    variant_sql = abac_udfs.build_mask_variant_sql(
        "`c`.`s`.`mask_variant`",
        "`c`.`s`.`has_sensitivity`",
        "`c`.`s`.`apply_mask_rule`",
        access_tag_keys=["domain", "business_unit", "source_system", "dataset"],
        sensitivity_tag_keys=["information_type", "data_element"],
    )
    assert "domain STRING,\n  business_unit STRING,\n  source_system STRING,\n  dataset STRING," in variant_sql
    assert "information_type STRING,\n  data_element STRING," in variant_sql
    assert "concat_ws('.', domain, business_unit, source_system, dataset, information_type, data_element)" in variant_sql

    # 2. Planner composes 4-level path
    settings = DataAccessSettings(
        access_tag_keys=["domain", "business_unit", "source_system", "dataset"],
        sensitivity_tag_keys=["information_type", "data_element"],
    )
    tags = [
        TagRow("table", "src_femago", "odp", "panel", "domain", "finance"),
        TagRow("table", "src_femago", "odp", "panel", "business_unit", "gpd"),
        TagRow("table", "src_femago", "odp", "panel", "source_system", "femago"),
        TagRow("table", "src_femago", "odp", "panel", "dataset", "panel"),
        TagRow("table", "src_femago", "odp", "panel", "data_governance_status", "ready"),
    ]
    plan = plan_data_access(settings, tags, [], [])
    assert "dac_finance_gpd_femago_panel" in {g.name for g in plan.groups}

    # 3. IdentityAttributeService saves 4-level data_access + 2-level sensitivity and syncs settings
    tags_svc = GovernedTagService(
        _FakeWorkspace(
            {
                "domain": ["finance"],
                "business_unit": ["gpd"],
                "source_system": ["femago"],
                "dataset": ["panel"],
                "information_type": ["pii"],
                "data_element": ["name", "email"],
            }
        ),
        TtlCache(60),
    )
    svc = IdentityAttributeService(container.storage, tags_svc, sql=None)
    actor = _Admin()
    svc.upsert_definition(
        UpsertAttributeDefinitionRequest(
            key="data_access",
            value_source=ValueSource.GOVERNED_TAGS,
            governed_tag_keys=["domain", "business_unit", "source_system", "dataset"],
        ),
        actor,  # type: ignore[arg-type]
    )
    sens = svc.upsert_definition(
        UpsertAttributeDefinitionRequest(
            key="sensitivity",
            value_source=ValueSource.GOVERNED_TAGS,
            governed_tag_keys=["information_type", "data_element"],
        ),
        actor,  # type: ignore[arg-type]
    )
    assert sens.governed_tag_keys == [
        "domain",
        "business_unit",
        "source_system",
        "dataset",
        "information_type",
        "data_element",
    ]
    assert svc.access_tag_keys() == ["domain", "business_unit", "source_system", "dataset"]
    assert svc.sensitivity_tag_keys() == ["information_type", "data_element"]
