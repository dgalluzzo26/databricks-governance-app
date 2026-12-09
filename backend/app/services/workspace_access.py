"""Give app-managed account groups access to this workspace.

``dac_*`` and ``dac_subscription_*`` groups are account groups, so their members cannot
open the workspace until the group is assigned to it. Assignment uses the workspace
permission-assignment API (``USER`` permission); entitlements are then added through
workspace SCIM, where an identity-federated account group keeps its account id.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from backend.app.services.data_access_profile import Progress, timed_call

logger = logging.getLogger(__name__)

_ASSIGNMENTS = "/api/2.0/preview/permissionassignments"
_WORKSPACE_GROUPS = "/api/2.0/preview/scim/v2/Groups"
_PATCH_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
DEFAULT_CONCURRENCY = 8


class WorkspaceGroupAccess:
    """Assigns account groups to the workspace with a minimum set of entitlements.

    Args:
        api_client: Callable returning an API client with workspace admin rights
            (``factory.admin().api_client``).
    """

    def __init__(self, api_client: Any) -> None:
        self._api_client = api_client

    def assigned_principal_ids(self) -> set[str]:
        """Principal ids already assigned to the workspace."""
        with timed_call("workspace_access.list_assignments"):
            payload = self._api_client().do("GET", _ASSIGNMENTS)
        items = payload.get("permission_assignments") if isinstance(payload, dict) else None
        return {
            str((item.get("principal") or {}).get("principal_id"))
            for item in items or []
            if (item.get("principal") or {}).get("principal_id") is not None
        }

    def group_entitlements(self, group_ids: set[str]) -> dict[str, set[str]]:
        """Current entitlements of the given workspace groups (missing ids are absent)."""
        out: dict[str, set[str]] = {}
        if not group_ids:
            return out
        with timed_call("workspace_access.list_entitlements"):
            payload = self._api_client().do(
                "GET", _WORKSPACE_GROUPS, query={"attributes": "id,entitlements", "count": 10000}
            )
        for group in (payload.get("Resources") if isinstance(payload, dict) else None) or []:
            gid = str(group.get("id") or "")
            if gid in group_ids:
                out[gid] = {str(e.get("value")) for e in group.get("entitlements") or [] if e.get("value")}
        return out

    def ensure(
        self,
        group_ids: dict[str, str],
        entitlements: list[str],
        errors: list[str],
        *,
        assigned: set[str] | None = None,
        concurrency: int = DEFAULT_CONCURRENCY,
    ) -> int:
        """Assign each group to the workspace and add any missing entitlements.

        Args:
            group_ids: Group display name to account (and workspace) SCIM id.
            entitlements: Entitlements every group must hold; empty skips the step.
            errors: Failure messages are appended here.
            assigned: Pre-loaded assigned principal ids; loaded when None.
            concurrency: Max parallel workspace API requests (clamped to >= 1).

        Returns:
            Number of groups changed (assigned or given entitlements).
        """
        if not entitlements or not group_ids:
            return 0
        try:
            current = assigned if assigned is not None else self.assigned_principal_ids()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"list workspace assignments: {exc}")
            return 0
        changed = 0
        api = self._api_client()
        max_workers = max(1, concurrency)

        to_assign = [(name, gid) for name, gid in sorted(group_ids.items()) if gid not in current]
        if to_assign:
            progress = Progress("workspace_access.assign", len(to_assign))

            def _assign_one(name: str, gid: str) -> tuple[str, str, Exception | None]:
                try:
                    with timed_call("workspace_access.assign_group"):
                        api.do("PUT", f"{_ASSIGNMENTS}/principals/{gid}", body={"permissions": ["USER"]})
                    return name, gid, None
                except Exception as exc:  # noqa: BLE001
                    return name, gid, exc

            with ThreadPoolExecutor(
                max_workers=min(max_workers, len(to_assign)),
                thread_name_prefix="ws-assign",
            ) as pool:
                futures = [pool.submit(_assign_one, name, gid) for name, gid in to_assign]
                for future in as_completed(futures):
                    name, gid, exc = future.result()
                    if exc is None:
                        current.add(gid)
                        changed += 1
                    else:
                        errors.append(f"assign {name} to workspace: {exc}")
                    progress.tick()

        try:
            held = self.group_entitlements(set(group_ids.values()))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"read group entitlements: {exc}")
            return changed

        wanted = set(entitlements)
        to_patch = [
            (name, gid, missing)
            for name, gid in sorted(group_ids.items())
            if gid in current
            for missing in (sorted(wanted - held.get(gid, set())),)
            if missing
        ]
        if to_patch:
            progress = Progress("workspace_access.entitlements", len(to_patch))

            def _patch_one(name: str, gid: str, missing: list[str]) -> tuple[str, Exception | None]:
                try:
                    with timed_call("workspace_access.patch_entitlements"):
                        api.do(
                            "PATCH",
                            f"{_WORKSPACE_GROUPS}/{gid}",
                            body={
                                "schemas": [_PATCH_SCHEMA],
                                "Operations": [
                                    {
                                        "op": "add",
                                        "path": "entitlements",
                                        "value": [{"value": e} for e in missing],
                                    }
                                ],
                            },
                        )
                    return name, None
                except Exception as exc:  # noqa: BLE001
                    return name, exc

            with ThreadPoolExecutor(
                max_workers=min(max_workers, len(to_patch)),
                thread_name_prefix="ws-entitle",
            ) as pool:
                futures = [pool.submit(_patch_one, name, gid, missing) for name, gid, missing in to_patch]
                for future in as_completed(futures):
                    name, exc = future.result()
                    if exc is None:
                        changed += 1
                    else:
                        errors.append(f"add entitlements to {name}: {exc}")
                    progress.tick()

        if changed:
            logger.info("Workspace access: %d managed group(s) assigned or entitled", changed)
        return changed
