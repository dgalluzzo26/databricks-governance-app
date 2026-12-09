"""Tests for parallel workspace group assignment and entitlement patching."""

from __future__ import annotations

import threading
from typing import Any

from backend.app.services.workspace_access import WorkspaceGroupAccess


class _FakeApiClient:
    def __init__(
        self,
        assigned: list[str] | None = None,
        entitlements: dict[str, list[str]] | None = None,
        fail_assign: set[str] | None = None,
        fail_patch: set[str] | None = None,
    ) -> None:
        self._assigned = set(assigned or [])
        self._entitlements = dict(entitlements or {})
        self._fail_assign = set(fail_assign or [])
        self._fail_patch = set(fail_patch or [])
        self._lock = threading.Lock()
        self.puts: list[str] = []
        self.patches: list[tuple[str, list[str]]] = []

    def do(self, method: str, path: str, query: dict[str, Any] | None = None, body: Any = None) -> Any:
        if method == "GET" and path.endswith("/permissionassignments"):
            return {"permission_assignments": [{"principal": {"principal_id": pid}} for pid in self._assigned]}
        if method == "PUT" and "/permissionassignments/principals/" in path:
            gid = path.rsplit("/", 1)[-1]
            if gid in self._fail_assign:
                raise RuntimeError(f"boom assign {gid}")
            with self._lock:
                self.puts.append(gid)
            return {}
        if method == "GET" and path.endswith("/scim/v2/Groups"):
            return {
                "Resources": [
                    {"id": gid, "entitlements": [{"value": e} for e in ents]}
                    for gid, ents in self._entitlements.items()
                ]
            }
        if method == "PATCH" and "/scim/v2/Groups/" in path:
            gid = path.rsplit("/", 1)[-1]
            if gid in self._fail_patch:
                raise RuntimeError(f"boom patch {gid}")
            added = [item["value"] for item in body["Operations"][0]["value"]]
            with self._lock:
                self.patches.append((gid, added))
            return {}
        raise AssertionError(f"Unexpected call: {method} {path}")


def test_ensure_assigns_and_patches_in_parallel_skipping_existing() -> None:
    api = _FakeApiClient(
        assigned=["g1"],
        entitlements={"g1": ["workspace-access", "databricks-sql-access"], "g2": ["workspace-access"]},
    )
    errors: list[str] = []
    changed = WorkspaceGroupAccess(lambda: api).ensure(
        {"dac_a": "g1", "dac_b": "g2", "dac_c": "g3"},
        ["workspace-access", "databricks-sql-access"],
        errors,
        concurrency=4,
    )
    assert errors == []
    assert set(api.puts) == {"g2", "g3"}
    assert dict(api.patches) == {
        "g2": ["databricks-sql-access"],
        "g3": ["databricks-sql-access", "workspace-access"],
    }
    # 2 assignments + 2 entitlement patches
    assert changed == 4


def test_ensure_collects_errors_without_aborting_other_groups() -> None:
    api = _FakeApiClient(fail_assign={"g2"}, fail_patch={"g3"})
    errors: list[str] = []
    changed = WorkspaceGroupAccess(lambda: api).ensure(
        {"dac_a": "g1", "dac_b": "g2", "dac_c": "g3"},
        ["workspace-access"],
        errors,
        concurrency=4,
    )
    # g1 and g3 assigned (2), g1 patched (1); g2 failed assign (not patched), g3 failed patch
    assert changed == 3
    assert len(errors) == 2
    assert any("assign dac_b to workspace" in e for e in errors)
    assert any("add entitlements to dac_c" in e for e in errors)
