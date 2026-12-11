"""Subscriptions: reserved group prefix, validation, resolution, reconcile, and scope."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from backend.app.core.errors import ForbiddenError, InvalidRequestError
from backend.app.models.app_settings import AppSettings
from backend.app.models.data_access import DataAccessSettings, MembershipAction
from backend.app.models.identity_attribute import AttributeSource, IdentityAttributeAssignment
from backend.app.models.principal import PrincipalKind
from backend.app.models.subscription import (
    PrivilegePreset,
    ResourceSelector,
    SecurableKind,
    SubscriptionDraft,
    SubscriptionResource,
    SubscriptionStatus,
    TagCondition,
    TagMatchMode,
    privileges_for,
)
from backend.app.models.user import CurrentUser
from backend.app.repositories.memory import InMemoryStorageProvider
from backend.app.services.app_settings import AppSettingsService
from backend.app.services.data_access_planner import (
    ActualGrant,
    ActualMember,
    AssignmentRow,
    TagRow,
    is_subscription_group,
    plan_data_access,
)
from backend.app.services.subscription_engine import SubscriptionEngine, TagInventory
from backend.app.services.subscriptions import SubscriptionService

ADMIN = CurrentUser(
    user_name="admin@example.com", email="admin@example.com", display_name="Admin", is_admin=True
)
APPROVER = CurrentUser(
    user_name="appr@example.com", email="appr@example.com", display_name="Approver", is_approver=True
)
SETTINGS = DataAccessSettings()


# ---------------------------------------------------------------- planner prefix


def test_subscription_groups_are_reserved_from_data_access_sync() -> None:
    assert is_subscription_group("dac_subscription_ia_build", "dac_")
    assert not is_subscription_group("dac_people", "dac_")
    tags = [
        TagRow("table", "c", "s", "t", "access_path", "people"),
        TagRow("table", "c", "s", "t", "data_governance_status", "ready"),
        TagRow("table", "c", "s", "u", "access_path", "subscription.x"),
        TagRow("table", "c", "s", "u", "data_governance_status", "ready"),
    ]
    plan = plan_data_access(
        SETTINGS,
        tags,
        [ActualGrant("table", "c.s.other", "dac_subscription_ia_build", "SELECT")],
        {"dac_people"},
        assignments=[],
        actual_members=[ActualMember("dac_people", "dac_subscription_ia_build", "GROUP")],
    )
    assert plan.grants_to_revoke == []
    assert "subscription.x" in plan.invalid_values
    removes = [m for m in plan.membership_changes if m.action == MembershipAction.REMOVE]
    assert [(m.group, m.principal_name) for m in removes] == [("dac_people", "dac_subscription_ia_build")]


def test_subscription_group_kept_in_dac_group_while_assigned() -> None:
    tags = [
        TagRow("table", "c", "s", "t", "access_path", "people"),
        TagRow("table", "c", "s", "t", "data_governance_status", "ready"),
    ]
    plan = plan_data_access(
        SETTINGS,
        tags,
        [],
        {"dac_people"},
        assignments=[AssignmentRow("dac_subscription_x", "GROUP", "people")],
        actual_members=[ActualMember("dac_people", "dac_subscription_x", "GROUP")],
    )
    assert plan.membership_changes == []


# ---------------------------------------------------------------- models


def _object(
    kind: SecurableKind, name: str, preset: PrivilegePreset = PrivilegePreset.READ
) -> SubscriptionResource:
    return SubscriptionResource(
        selector=ResourceSelector.OBJECT, securable_kind=kind, full_name=name, preset=preset
    )


def _draft(**overrides: Any) -> SubscriptionDraft:
    data: dict[str, Any] = {
        "name": "ia_build",
        "display_name": "IA build",
        "expires_at": datetime.now(UTC) + timedelta(days=30),
        "subjects": [{"principal_name": "ana@example.com", "principal_type": "USER"}],
        "resources": [
            {
                "selector": "TAG_MATCH",
                "conditions": [{"tag_key": "access_path", "values": ["people.ia"], "match": "PREFIX"}],
                "levels": ["TABLE"],
                "preset": "READ",
            }
        ],
    }
    data.update(overrides)
    return SubscriptionDraft.model_validate(data)


@pytest.mark.parametrize("name", ["IA Build", "ia-build", "ia__build", "_ia", "ia build!"])
def test_names_must_be_slugs(name: str) -> None:
    with pytest.raises(ValueError):
        _draft(name=name)
    assert _draft(name="IA_build").name == "ia_build"


def test_object_names_need_the_right_parts() -> None:
    with pytest.raises(ValueError):
        _object(SecurableKind.TABLE, "c.s")
    with pytest.raises(ValueError):
        _object(SecurableKind.WORKSPACE_FOLDER, "Shared/x")
    assert _object(SecurableKind.SCHEMA, "c.s").full_name == "c.s"


def test_presets_only_grant_privileges_valid_for_the_object_type() -> None:
    assert privileges_for(SecurableKind.TABLE, PrivilegePreset.BUILD, []) == ["APPLY TAG", "SELECT", "MODIFY"]
    assert privileges_for(SecurableKind.VOLUME, PrivilegePreset.READ, []) == ["READ VOLUME"]
    assert privileges_for(SecurableKind.WORKSPACE_FOLDER, PrivilegePreset.BUILD, []) == ["CAN_EDIT"]
    assert privileges_for(SecurableKind.APP, PrivilegePreset.READ, []) == ["CAN_USE"]
    assert privileges_for(SecurableKind.DASHBOARD, PrivilegePreset.READ, []) == ["CAN_RUN"]
    assert privileges_for(SecurableKind.SQL_WAREHOUSE, PrivilegePreset.ADMIN, []) == ["CAN_MANAGE"]
    assert privileges_for(SecurableKind.CATALOG, PrivilegePreset.ADMIN, []) == ["ALL PRIVILEGES", "MANAGE"]
    assert privileges_for(SecurableKind.EXTERNAL_LOCATION, PrivilegePreset.READ, []) == ["READ FILES"]


def test_build_matches_the_data_editor_preset_at_catalog_level() -> None:
    data_editor = {
        "APPLY TAG",
        "BROWSE",
        "READ VOLUME",
        "SELECT",
        "MODIFY",
        "WRITE VOLUME",
        "CREATE FUNCTION",
        "CREATE MATERIALIZED VIEW",
        "CREATE MODEL",
        "CREATE SCHEMA",
        "CREATE TABLE",
        "CREATE VOLUME",
    }
    assert set(privileges_for(SecurableKind.CATALOG, PrivilegePreset.BUILD, [])) == data_editor
    with pytest.raises(ValueError):
        SubscriptionResource(
            selector=ResourceSelector.OBJECT,
            securable_kind=SecurableKind.FUNCTION,
            full_name="c.s.f",
            preset=PrivilegePreset.CUSTOM,
            privileges=["SELECT"],
        )


# ---------------------------------------------------------------- engine fakes


def _inventory() -> TagInventory:
    inv = TagInventory()
    rows = [
        (SecurableKind.CATALOG, "dga_people", {"data_governance_status": "ready"}),
        (
            SecurableKind.SCHEMA,
            "dga_people.ia",
            {"access_path": "people.ia", "data_governance_status": "ready"},
        ),
        (
            SecurableKind.TABLE,
            "dga_people.ia.claims",
            {"access_path": "people.ia.nemis", "data_governance_status": "ready"},
        ),
        (
            SecurableKind.TABLE,
            "dga_people.ia.drafts",
            {"access_path": "people.ia.nemis", "data_governance_status": "draft"},
        ),
        (SecurableKind.TABLE, "dga_people.hr.staff", {"access_path": "people.hr"}),
        (SecurableKind.VOLUME, "dga_people.ia.files", {"access_path": "people.ia"}),
    ]
    for kind, name, tags in rows:
        inv.tags[(kind, name.lower())] = tags
        inv.names[(kind, name.lower())] = name
    return inv


class _Sql:
    def __init__(self) -> None:
        self.executed: list[str] = []
        self.configured = True

    def execute(self, statement: str) -> None:
        self.executed.append(statement)

    def query(self, statement: str) -> list[dict]:
        return []


class _DataAccess:
    def __init__(self) -> None:
        self.groups: dict[str, str] = {}
        self.members: dict[str, set[str]] = {}

    def _settings(self) -> DataAccessSettings:
        return SETTINGS

    def list_enrolled_catalogs(self, *_: Any, **__: Any) -> list[str]:
        return ["dga_people"]

    def _find_group_id(self, group: str) -> str | None:
        return self.groups.get(group)

    def _account_scim_create_group(self, group: str) -> str:
        self.groups[group] = f"g-{group}"
        self.members[f"g-{group}"] = set()
        return self.groups[group]

    def _resolve_principal_id(self, name: str, kind: str, errors: list[str]) -> str:
        return f"id-{name}"

    def _patch_member_add(self, group_id: str, member_id: str) -> None:
        self.members[group_id].add(member_id)

    def _patch_member_remove(self, group_id: str, member_id: str) -> None:
        self.members[group_id].discard(member_id)


class _Api:
    def __init__(self, data_access: _DataAccess) -> None:
        self.data_access = data_access
        self.workspace_calls: list[tuple[str, str]] = []
        self.bodies: dict[str, Any] = {}

    def do(self, method: str, path: str, query: Any = None, body: Any = None) -> Any:
        if path.startswith("/api/2.0/account/scim/v2/Groups/"):
            gid = path.rsplit("/", 1)[-1]
            return {"members": [{"value": m} for m in sorted(self.data_access.members.get(gid, set()))]}
        if path == "/api/2.0/preview/permissionassignments":
            return {"permission_assignments": []}
        if path == "/api/2.0/preview/scim/v2/Groups":
            return {"Resources": []}
        self.workspace_calls.append((method, path))
        if method == "PUT":
            self.bodies[path] = body
        if method == "GET" and path.startswith("/api/2.0/permissions/"):
            return {
                "access_control_list": [
                    {
                        "user_name": "owner@example.com",
                        "all_permissions": [{"permission_level": "CAN_MANAGE"}],
                    },
                    {
                        "group_name": "dac_subscription_ia_build",
                        "all_permissions": [{"permission_level": "CAN_RUN"}],
                    },
                    {
                        "group_name": "admins",
                        "all_permissions": [{"permission_level": "CAN_MANAGE", "inherited": True}],
                    },
                ]
            }
        return {}


class _Identity:
    def __init__(self, storage: InMemoryStorageProvider) -> None:
        self.storage = storage
        self.assigned: list[tuple[str, str]] = []
        self.revoked: list[str] = []

    def assign(self, request: Any, actor: Any, *, source: AttributeSource) -> Any:
        self.assigned.append((request.attribute_key, request.attribute_value))
        item = IdentityAttributeAssignment(
            assignment_id=f"a-{len(self.assigned)}",
            principal_name=request.principal_name,
            principal_type=request.principal_type,
            attribute_key=request.attribute_key,
            attribute_value=request.attribute_value,
            source=source,
            expires_at=request.expires_at,
            created_at=datetime.now(UTC),
        )
        return self.storage.identity_attributes.add_assignment(item)

    def revoke(self, assignment_id: str, actor: Any) -> Any:
        self.revoked.append(assignment_id)
        return self.storage.identity_attributes.revoke_assignment(assignment_id, "engine", datetime.now(UTC))

    def list_definitions(self) -> Any:
        return SimpleNamespace(definitions=[])

    def get_definition(self, key: str) -> Any:
        return SimpleNamespace(key=key, allowed_values=[])

    def find_data_access_definition(self) -> Any:
        return SimpleNamespace(key="data_access")

    def all_governed_tags(self) -> list[Any]:
        return [
            SimpleNamespace(tag_key="access_path", values=["people", "people.ia"]),
            SimpleNamespace(tag_key="Region", values=["west", "east"]),
        ]


def _engine() -> tuple[SubscriptionEngine, InMemoryStorageProvider, _Sql, _DataAccess, _Identity, _Api]:
    storage = InMemoryStorageProvider()
    sql = _Sql()
    data_access = _DataAccess()
    api = _Api(data_access)
    factory = SimpleNamespace(admin=lambda: SimpleNamespace(api_client=api))
    identity = _Identity(storage)
    engine = SubscriptionEngine(storage, sql, factory, data_access, identity)  # type: ignore[arg-type]
    engine.tag_loader = lambda catalogs, keys: _inventory()
    engine.grant_loader = lambda settings: {}
    return engine, storage, sql, data_access, identity, api


# ---------------------------------------------------------------- resolution


def test_tag_match_uses_prefix_and_review_gate() -> None:
    engine, *_ = _engine()
    resolution = engine.resolve(
        _draft().resources, review_exempt=False, settings=SETTINGS, inventory=_inventory()
    )
    assert [o.full_name for o in resolution.objects] == ["dga_people.ia.claims"]
    assert resolution.skipped_unreviewed == 1
    privileges = {(g.securable_kind.value, g.full_name, g.privilege) for g in resolution.grants.values()}
    assert privileges == {
        ("CATALOG", "dga_people", "USE CATALOG"),
        ("SCHEMA", "dga_people.ia", "USE SCHEMA"),
        ("TABLE", "dga_people.ia.claims", "SELECT"),
    }
    exempt = engine.resolve(_draft().resources, review_exempt=True, settings=SETTINGS, inventory=_inventory())
    assert len(exempt.objects) == 2


def test_picked_volume_uses_parent_review_tag() -> None:
    engine, *_ = _engine()
    resources = [_object(SecurableKind.VOLUME, "dga_people.ia.files", PrivilegePreset.VOLUME_READ_WRITE)]
    resolution = engine.resolve(resources, review_exempt=False, settings=SETTINGS, inventory=_inventory())
    assert resolution.objects[0].privileges == ["READ VOLUME", "WRITE VOLUME"]
    assert resolution.objects[0].access_path == "people.ia"


# ---------------------------------------------------------------- reconcile


def _service(
    engine: SubscriptionEngine,
    storage: InMemoryStorageProvider,
    identity: _Identity,
    *,
    access_service: Any = None,
    **app: Any,
):
    app_settings = AppSettingsService(storage, None)
    if app:
        app_settings.save_settings(AppSettings(**app), ADMIN)
    access = access_service or SimpleNamespace(
        grantable_attributes=lambda actor: SimpleNamespace(
            attributes=[SimpleNamespace(key="sensitivity", categories=["people.ia"])]
        ),
        _can_decide_for=lambda actor, value, attribute_key: value.startswith("people.ia"),
    )
    return SubscriptionService(storage, engine, identity, access, app_settings, None)  # type: ignore[arg-type]


def test_admin_subscription_applies_then_strips_on_revoke() -> None:
    engine, storage, sql, data_access, identity, api = _engine()
    service = _service(engine, storage, identity)
    draft = _draft(attributes=[{"attribute_key": "sensitivity", "attribute_value": "people.ia.pii"}])
    created = service.create(draft, ADMIN)
    assert created.status == SubscriptionStatus.APPROVED
    assert created.group_name == "dac_subscription_ia_build"

    state = service.reconcile(created.subscription_id)
    assert state is not None and state.ok and state.active
    gid = data_access.groups["dac_subscription_ia_build"]
    assert data_access.members[gid] == {"id-ana@example.com"}
    assert "GRANT SELECT ON TABLE `dga_people`.`ia`.`claims` TO `dac_subscription_ia_build`" in sql.executed
    assert identity.assigned == [("sensitivity", "people.ia.pii")]
    assert ("PUT", f"/api/2.0/preview/permissionassignments/principals/{gid}") in api.workspace_calls

    engine.grant_loader = lambda settings: {
        "dac_subscription_ia_build": {
            ("TABLE", "dga_people.ia.claims", "SELECT"),
            ("CATALOG", "dga_people", "USE CATALOG"),
            ("SCHEMA", "dga_people.ia", "USE SCHEMA"),
        }
    }
    service.revoke(created.subscription_id, ADMIN)
    state = service.reconcile(created.subscription_id)
    assert state is not None and not state.active and state.grants_revoked == 3
    assert data_access.members[gid] == set()
    assert (
        "REVOKE SELECT ON TABLE `dga_people`.`ia`.`claims` FROM `dac_subscription_ia_build`" in sql.executed
    )
    assert identity.revoked == ["a-1"]


def test_scheduled_subscription_waits_for_its_start() -> None:
    engine, storage, sql, data_access, identity, _ = _engine()
    service = _service(engine, storage, identity)
    created = service.create(_draft(starts_at=datetime.now(UTC) + timedelta(days=2)), ADMIN)
    state = service.reconcile(created.subscription_id)
    assert state is not None and not state.active
    assert data_access.groups == {}
    assert sql.executed == []


def test_window_must_fit_the_maximum() -> None:
    engine, storage, *_rest = _engine()
    identity = _rest[2]
    service = _service(engine, storage, identity, subscription_max_days=10)
    with pytest.raises(InvalidRequestError):
        service.create(_draft(), ADMIN)
    service = _service(engine, storage, identity, subscription_max_days=60)
    service.create(_draft(), ADMIN)
    with pytest.raises(InvalidRequestError):
        service.create(_draft(), ADMIN)


def test_approver_subscriptions_wait_and_stay_in_scope() -> None:
    engine, storage, _sql, _da, identity, _ = _engine()
    service = _service(engine, storage, identity)
    created = service.create(_draft(), APPROVER)
    assert created.status == SubscriptionStatus.PENDING_APPROVAL

    outside = _draft(
        name="hr",
        resources=[
            {
                "selector": "TAG_MATCH",
                "conditions": [{"tag_key": "access_path", "values": ["people.hr"], "match": "PREFIX"}],
            }
        ],
    )
    with pytest.raises(ForbiddenError):
        service.create(outside, APPROVER)
    unscoped = _draft(
        name="all_ready",
        resources=[
            {
                "selector": "TAG_MATCH",
                "conditions": [{"tag_key": "data_governance_status", "values": ["ready"]}],
            }
        ],
    )
    with pytest.raises(ForbiddenError):
        service.create(unscoped, APPROVER)
    picked_outside = _draft(
        name="hr_pick", resources=[_object(SecurableKind.TABLE, "dga_people.hr.staff").model_dump()]
    )
    with pytest.raises(ForbiddenError):
        service.create(picked_outside, APPROVER)
    with pytest.raises(ForbiddenError):
        service.create(_draft(name="exempt", review_exempt=True), APPROVER)

    approved = service.decide(created.subscription_id, SimpleNamespace(approve=True, note=None), ADMIN)  # type: ignore[arg-type]
    assert approved.status == SubscriptionStatus.APPROVED
    assert approved.decided_by == ADMIN.user_name


def test_approver_subscriptions_skip_review_when_setting_is_off() -> None:
    engine, storage, _sql, _da, identity, _ = _engine()
    service = _service(engine, storage, identity, subscriptions_require_admin_approval=False)
    assert service.create(_draft(), APPROVER).status == SubscriptionStatus.APPROVED


def test_managed_groups_cannot_be_subjects() -> None:
    engine, storage, _sql, _da, identity, _ = _engine()
    service = _service(engine, storage, identity)
    draft = _draft(subjects=[{"principal_name": "dac_people", "principal_type": PrincipalKind.GROUP}])
    with pytest.raises(InvalidRequestError):
        service.create(draft, ADMIN)


def test_tag_condition_requires_values() -> None:
    with pytest.raises(ValueError):
        TagCondition(tag_key="access_path", values=["  "], match=TagMatchMode.PREFIX)


def test_options_offer_every_governed_tag_and_hide_admin_from_approvers() -> None:
    engine, storage, _sql, _da, identity, _ = _engine()
    service = _service(engine, storage, identity)
    options = service.options(ADMIN)
    assert "Region" in options.tag_keys
    assert options.tag_values["region"] == ["east", "west"]
    assert options.presets["BUILD"]["TABLE"] == ["APPLY TAG", "SELECT", "MODIFY"]
    assert options.presets["ADMIN"]["CATALOG"] == ["ALL PRIVILEGES", "MANAGE"]
    assert "ADMIN" not in service.options(APPROVER).presets


def test_external_locations_and_workspace_objects_are_granted() -> None:
    engine, storage, sql, _da, identity, api = _engine()
    service = _service(engine, storage, identity)
    draft = _draft(
        resources=[
            _object(SecurableKind.EXTERNAL_LOCATION, "landing", PrivilegePreset.BUILD).model_dump(),
            {**_object(SecurableKind.DASHBOARD, "d1").model_dump(), "label": "Claims"},
        ]
    )
    created = service.create(draft, ADMIN)
    preview = service.preview(draft, ADMIN)
    assert [(o.securable_kind, o.label) for o in preview.objects] == [
        (SecurableKind.DASHBOARD, "Claims"),
        (SecurableKind.EXTERNAL_LOCATION, None),
    ]
    state = service.reconcile(created.subscription_id)
    assert state is not None and state.ok
    assert "GRANT READ FILES ON EXTERNAL LOCATION `landing` TO `dac_subscription_ia_build`" in sql.executed
    assert not any("USE CATALOG" in stmt for stmt in sql.executed)
    body = api.bodies["/api/2.0/permissions/dashboards/d1"]
    assert body["access_control_list"] == [
        {"user_name": "owner@example.com", "permission_level": "CAN_MANAGE"},
        {"group_name": "dac_subscription_ia_build", "permission_level": "CAN_RUN"},
    ]


def test_workspace_level_change_is_one_write() -> None:
    engine, storage, _sql, _da, identity, api = _engine()
    service = _service(engine, storage, identity)
    created = service.create(_draft(resources=[_object(SecurableKind.GENIE_SPACE, "g1").model_dump()]), ADMIN)
    service.reconcile(created.subscription_id)
    stored = storage.subscriptions.get_subscription(created.subscription_id)
    assert stored is not None
    stored.resources[0].preset = PrivilegePreset.BUILD
    storage.subscriptions.save_subscription(stored)
    api.bodies.clear()
    state = service.reconcile(created.subscription_id)
    assert state is not None and state.ok
    puts = [c for c in api.workspace_calls if c == ("PUT", "/api/2.0/permissions/genie/g1")]
    assert len(puts) == 2
    assert api.bodies["/api/2.0/permissions/genie/g1"]["access_control_list"][-1] == {
        "group_name": "dac_subscription_ia_build",
        "permission_level": "CAN_EDIT",
    }


def test_approvers_cannot_use_admin_level_or_workspace_objects() -> None:
    engine, storage, _sql, _da, identity, _ = _engine()
    service = _service(engine, storage, identity)
    admin_level = _draft(
        resources=[
            {
                "selector": "TAG_MATCH",
                "conditions": [{"tag_key": "access_path", "values": ["people.ia"], "match": "PREFIX"}],
                "preset": "ADMIN",
            }
        ]
    )
    with pytest.raises(ForbiddenError):
        service.create(admin_level, APPROVER)
    with pytest.raises(ForbiddenError):
        service.create(_draft(resources=[_object(SecurableKind.APP, "claims-app").model_dump()]), APPROVER)
    with pytest.raises(ForbiddenError):
        service.browse(APPROVER, SecurableKind.DASHBOARD, None)


def test_co_approver_scope_visibility_and_editing() -> None:
    """Co-approvers covering the same scope share visibility/edits; other approvers do not."""
    from backend.app.core.errors import NotFoundError
    from backend.app.models.user import CurrentUser

    engine, storage, _sql, _da, identity, _ = _engine()
    co_approver = CurrentUser(
        user_name="co.approver@example.com",
        email="co.approver@example.com",
        display_name="Co Approver",
        is_admin=False,
        is_approver=True,
        groups=[],
    )
    hr_approver = CurrentUser(
        user_name="hr.approver@example.com",
        email="hr.approver@example.com",
        display_name="HR Approver",
        is_admin=False,
        is_approver=True,
        groups=[],
    )

    def _grantable(actor: CurrentUser):
        cats = ["people.hr"] if actor.user_name == hr_approver.user_name else ["people.ia"]
        return SimpleNamespace(attributes=[SimpleNamespace(key="sensitivity", categories=cats)])

    def _can_decide(actor: CurrentUser, value: str, attribute_key: str) -> bool:
        del attribute_key
        prefix = "people.hr" if actor.user_name == hr_approver.user_name else "people.ia"
        return value.startswith(prefix)

    service = _service(engine, storage, identity)
    service._access_requests = SimpleNamespace(  # type: ignore[assignment]
        grantable_attributes=_grantable,
        _can_decide_for=_can_decide,
    )

    ia_sub = service.create(_draft(name="ia_shared"), APPROVER)
    admin_only = service.create(_draft(name="admin_exempt", review_exempt=True), ADMIN)

    # Co-approver sees IA subscription, not admin-exempt one; HR approver sees neither.
    assert [s.name for s in service.list(co_approver).subscriptions] == ["ia_shared"]
    assert service.list(hr_approver).subscriptions == []
    assert len(service.list(ADMIN).subscriptions) == 2

    with pytest.raises(NotFoundError):
        service.get(ia_sub.subscription_id, hr_approver)
    with pytest.raises(NotFoundError):
        service.get(admin_only.subscription_id, co_approver)

    # Co-approver can edit while PENDING_APPROVAL.
    edited = service.update(ia_sub.subscription_id, _draft(name="ia_shared", display_name="Updated by co"), co_approver)
    assert edited.display_name == "Updated by co"

    # Once approved with approval flag ON, non-admin cannot edit.
    service.decide(ia_sub.subscription_id, SimpleNamespace(approve=True, note=None), ADMIN)  # type: ignore[arg-type]
    with pytest.raises(ForbiddenError):
        service.update(ia_sub.subscription_id, _draft(name="ia_shared", display_name="Too late"), co_approver)

    # When approval flag is OFF, co-approver can edit an APPROVED subscription in scope.
    service._app_settings.save_settings(AppSettings(subscriptions_require_admin_approval=False), ADMIN)
    edited_active = service.update(
        ia_sub.subscription_id, _draft(name="ia_shared", display_name="Active edit"), co_approver
    )
    assert edited_active.display_name == "Active edit"

    # Revoke then re-enable: obeys approval flag for approvers and clears revoked fields.
    revoked = service.revoke(ia_sub.subscription_id, co_approver)
    assert revoked.status == SubscriptionStatus.REVOKED
    service._app_settings.save_settings(AppSettings(subscriptions_require_admin_approval=True), ADMIN)
    re_pending = service.reactivate(ia_sub.subscription_id, co_approver)
    assert re_pending.status == SubscriptionStatus.PENDING_APPROVAL
    assert re_pending.revoked_by is None

    service.revoke(ia_sub.subscription_id, ADMIN)
    re_active = service.reactivate(ia_sub.subscription_id, ADMIN)
    assert re_active.status == SubscriptionStatus.APPROVED
    assert re_active.revoked_by is None


def test_subscription_approvers_catalog_and_join_approval() -> None:
    """Users browse requestable subscriptions, apply, and approvers (or admins) approve into subjects."""
    from backend.app.models.access_request import (
        AccessRequestRouteKind,
        DecideAccessRequestBody,
    )
    from backend.app.models.subscription import (
        RequestSubscriptionAccessBody,
        SubscriptionApprover,
    )
    from backend.app.models.user import CurrentUser
    from backend.app.services.access_requests import AccessRequestService

    engine, storage, _sql, _da, identity, _ = _engine()
    access_requests = AccessRequestService(storage, identity)
    # Wire the real access-request service so request_join exercises its routing code.
    service = _service(engine, storage, identity, access_service=access_requests)
    reconciled: list[str] = []
    access_requests._reconcile_subscription = lambda sub_id: reconciled.append(sub_id)  # noqa: SLF001

    sub_approver = CurrentUser(
        user_name="sub-owner@example.com",
        email="sub-owner@example.com",
        display_name="Sub Owner",
        is_admin=False,
        is_approver=False,
        groups=[],
    )
    regular_user = CurrentUser(
        user_name="bob@example.com",
        email="bob@example.com",
        display_name="Bob",
        is_admin=False,
        is_approver=False,
        groups=[],
    )

    with_approver = service.create(
        _draft(
            name="ia_catalog",
            display_name="IA Catalog Bundle",
            requestable=True,
            approvers=[
                SubscriptionApprover(principal_name="sub-owner@example.com", principal_type=PrincipalKind.USER)
            ],
        ),
        ADMIN,
    )
    admin_only_approver = service.create(
        _draft(name="open_bundle", display_name="Open Bundle", requestable=True, approvers=[]),
        ADMIN,
    )
    service.create(
        _draft(name="private_oig", display_name="Private OIG", requestable=False),
        ADMIN,
    )

    # Subscription approver qualifies for the approvals inbox even without category approver rows.
    assert access_requests.is_category_approver(sub_approver) is True
    assert access_requests.is_category_approver(regular_user) is False

    # Regular user sees only requestable active subscriptions (not private_oig).
    catalog = service.catalog(regular_user)
    names = {item.name for item in catalog.items}
    assert names == {"ia_catalog", "open_bundle"}

    # Bob applies to the subscription with an explicit approver.
    req1 = service.request_join(
        with_approver.subscription_id,
        RequestSubscriptionAccessBody(justification="Need IA datasets for Q4 report"),
        regular_user,
    )
    assert req1.routed_to == AccessRequestRouteKind.CATEGORY_APPROVERS
    assert req1.display_label == "IA Catalog Bundle"
    assert [a.principal_name for a in req1.approvers] == ["sub-owner@example.com"]

    # Bob's request shows up in his own My requests list.
    mine = access_requests.list_mine(regular_user)
    assert [r.request_id for r in mine.requests] == [req1.request_id]
    assert mine.requests[0].display_label == "IA Catalog Bundle"

    # Sub-owner sees req1 in inbox; non-approver cannot approve.
    owner_inbox = access_requests.approvals_inbox(sub_approver)
    assert [i.request.request_id for i in owner_inbox.items if i.request] == [req1.request_id]
    with pytest.raises(ForbiddenError):
        access_requests.approve_request(req1.request_id, DecideAccessRequestBody(), regular_user)

    # Approving adds Bob to subjects and reconciles the subscription.
    approved1 = access_requests.approve_request(req1.request_id, DecideAccessRequestBody(note="Welcome"), sub_approver)
    assert approved1.status.value == "APPROVED"
    updated_sub = storage.subscriptions.get_subscription(with_approver.subscription_id)
    assert updated_sub is not None
    assert any(s.principal_name == "bob@example.com" for s in updated_sub.subjects)
    assert reconciled == [with_approver.subscription_id]

    # Bob applies to the subscription with NO approvers -> routes to APP_ADMINS.
    req2 = service.request_join(
        admin_only_approver.subscription_id,
        RequestSubscriptionAccessBody(justification="Need open bundle"),
        regular_user,
    )
    assert req2.routed_to == AccessRequestRouteKind.APP_ADMINS
    assert req2.approvers == []
    with pytest.raises(ForbiddenError):
        access_requests.approve_request(req2.request_id, DecideAccessRequestBody(), sub_approver)
    approved2 = access_requests.approve_request(req2.request_id, DecideAccessRequestBody(), ADMIN)
    assert approved2.status.value == "APPROVED"
    updated_open = storage.subscriptions.get_subscription(admin_only_approver.subscription_id)
    assert updated_open is not None
    assert any(s.principal_name == "bob@example.com" for s in updated_open.subjects)


def test_subscription_30_day_renewal_in_approvals_inbox() -> None:
    """Subscriptions expiring within 30 days surface in Approvals for their approvers/admins."""
    from backend.app.models.access_request import (
        ApprovalItemKind,
        DecideAccessRequestBody,
    )
    from backend.app.models.subscription import SubscriptionApprover
    from backend.app.models.user import CurrentUser
    from backend.app.services.access_requests import AccessRequestService

    engine, storage, _sql, _da, identity, _ = _engine()
    access_requests = AccessRequestService(storage, identity)
    service = _service(engine, storage, identity, access_service=access_requests)
    reconciled: list[str] = []
    access_requests._reconcile_subscription = lambda sub_id: reconciled.append(sub_id)  # noqa: SLF001

    sub_approver = CurrentUser(
        user_name="sub-owner@example.com",
        email="sub-owner@example.com",
        display_name="Sub Owner",
        is_admin=False,
        is_approver=False,
        groups=[],
    )
    now = datetime.now(UTC)

    # Expiring in 10 days (within 30-day renewal window), with explicit approver.
    expiring_sub = service.create(
        _draft(
            name="expiring_soon",
            display_name="Expiring Soon Bundle",
            expires_at=now + timedelta(days=10),
            approvers=[
                SubscriptionApprover(principal_name="sub-owner@example.com", principal_type=PrincipalKind.USER)
            ],
        ),
        ADMIN,
    )
    # Expiring in 60 days (outside 30-day renewal window).
    service.create(
        _draft(
            name="far_future",
            display_name="Far Future Bundle",
            expires_at=now + timedelta(days=60),
        ),
        ADMIN,
    )
    # Expiring in 15 days, no explicit approvers -> admin only.
    admin_expiring = service.create(
        _draft(
            name="admin_expiring",
            display_name="Admin Expiring Bundle",
            expires_at=now + timedelta(days=15),
        ),
        ADMIN,
    )

    # Sub approver sees only their expiring subscription.
    owner_inbox = access_requests.approvals_inbox(sub_approver)
    assert [(i.kind, i.subscription_id) for i in owner_inbox.items] == [
        (ApprovalItemKind.SUBSCRIPTION_RENEWAL, expiring_sub.subscription_id)
    ]

    # Admin sees both expiring subscriptions (not far_future).
    admin_inbox = access_requests.approvals_inbox(ADMIN)
    assert {i.subscription_id for i in admin_inbox.items if i.kind == ApprovalItemKind.SUBSCRIPTION_RENEWAL} == {
        expiring_sub.subscription_id,
        admin_expiring.subscription_id,
    }

    # Approving renewal extends expires_at, reconciles, and removes it from the 30-day window.
    new_end = now + timedelta(days=120)
    renewed = access_requests.approve_subscription_renewal(
        expiring_sub.subscription_id,
        DecideAccessRequestBody(expires_at=new_end, note="Extended for Q2"),
        sub_approver,
    )
    assert renewed.expires_at == new_end
    assert reconciled == [expiring_sub.subscription_id]
    assert access_requests.approvals_inbox(sub_approver).items == []

    # Dismissing hides admin_expiring for its current expiry.
    access_requests.dismiss_subscription_renewal(admin_expiring.subscription_id, ADMIN)
    assert access_requests.approvals_inbox(ADMIN).items == []
