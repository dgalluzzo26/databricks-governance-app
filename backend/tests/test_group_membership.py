"""Tests for Account SCIM group member inspection (nested groups, cycles, depth cap)."""

from __future__ import annotations

from typing import Any

from backend.app.models.principal import PrincipalKind
from backend.app.services.group_membership import clear_directory_cache, inspect_group_members


class _FakeScimApi:
    def __init__(
        self,
        groups: list[dict[str, Any]],
        users: list[dict[str, Any]],
        sps: list[dict[str, Any]] | None = None,
    ) -> None:
        self._groups = groups
        self._users = users
        self._sps = sps or []

    def do(self, method: str, path: str, query: dict[str, Any] | None = None) -> Any:
        if path.endswith("/Groups"):
            return {"Resources": self._groups, "totalResults": len(self._groups)}
        if path.endswith("/Users"):
            return {"Resources": self._users, "totalResults": len(self._users)}
        if path.endswith("/ServicePrincipals"):
            return {"Resources": self._sps, "totalResults": len(self._sps)}
        raise AssertionError(f"Unexpected path: {path}")


class _FakeClient:
    def __init__(self, api: _FakeScimApi) -> None:
        self.api_client = api


def test_inspect_group_members_expands_nested_and_detects_cycles() -> None:
    clear_directory_cache()
    client = _FakeClient(
        _FakeScimApi(
            groups=[
                {
                    "id": "g-root",
                    "displayName": "govapp-sbx-admins",
                    "members": [
                        {"value": "u1", "display": "Alice", "$ref": "Users/u1"},
                        {"value": "g-child", "display": "data-eng", "$ref": "Groups/g-child"},
                    ],
                },
                {
                    "id": "g-child",
                    "displayName": "data-eng",
                    "members": [
                        {"value": "u2", "display": "Bob", "$ref": "Users/u2"},
                        {"value": "sp1", "display": "etl-sp", "$ref": "ServicePrincipals/sp1"},
                        {"value": "g-root", "display": "govapp-sbx-admins", "$ref": "Groups/g-root"},
                    ],
                },
            ],
            users=[
                {"id": "u1", "userName": "alice@example.com", "displayName": "Alice"},
                {"id": "u2", "userName": "bob@example.com", "displayName": "Bob"},
            ],
            sps=[
                {"id": "sp1", "applicationId": "app-123", "displayName": "etl-sp"},
            ],
        )
    )

    res = inspect_group_members(client, "govapp-sbx-admins")
    assert res.found is True
    assert [m.principal_name for m in res.direct_members] == ["data-eng", "alice@example.com"]
    assert res.cycles_detected == ["govapp-sbx-admins"]
    assert res.max_depth_reached is False

    by_principal = {m.principal_name: m for m in res.effective_members}
    assert set(by_principal.keys()) == {"alice@example.com", "bob@example.com", "app-123"}
    assert by_principal["alice@example.com"].via_paths == [[]]
    assert by_principal["bob@example.com"].via_paths == [["data-eng"]]
    assert by_principal["app-123"].kind == PrincipalKind.SERVICE_PRINCIPAL
    assert by_principal["app-123"].via_paths == [["data-eng"]]
