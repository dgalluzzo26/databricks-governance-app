"""Expand Account SCIM groups to the user names they contain, nested groups included.

The usage rollup needs every *holder* of a data-access grant, including members who never read
anything, so it cannot rely on per-user lookups (those only cover users seen in usage). This module
lists groups once with their members and resolves member ids to account ``userName`` values.

Member entries carry the person's display name (``David Galluzzo``), not their email, so USER members
are resolved through a paged Account SCIM user listing keyed by SCIM id.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Protocol

from backend.app.models.attribute_explorer import (
    EffectiveGroupMember,
    GroupDirectMember,
    GroupMembersResult,
)
from backend.app.models.principal import PrincipalKind

logger = logging.getLogger(__name__)

ACCOUNT_SCIM_GROUPS = "/api/2.0/account/scim/v2/Groups"
ACCOUNT_SCIM_USERS = "/api/2.0/account/scim/v2/Users"
ACCOUNT_SCIM_SPS = "/api/2.0/account/scim/v2/ServicePrincipals"
# Match DataAccessService Account SCIM listings: one large page, warn if truncated.
PAGE_SIZE = 10000
_DIRECTORY_CACHE_TTL_SECONDS = 60.0


@dataclass(frozen=True)
class _DirectorySnapshot:
    loaded_at: float
    groups_by_id: dict[str, dict[str, Any]]
    groups_by_name: dict[str, dict[str, Any]]
    users_by_id: dict[str, tuple[str, str]]  # id -> (userName, displayName)
    sps_by_id: dict[str, tuple[str, str]]  # id -> (applicationId, displayName)


_cache_lock = threading.Lock()
_directory_cache: _DirectorySnapshot | None = None


def clear_directory_cache() -> None:
    """Clear the cached Account SCIM directory snapshot (used in tests)."""
    global _directory_cache
    with _cache_lock:
        _directory_cache = None


def _get_directory_snapshot(client: ScimClient) -> _DirectorySnapshot:
    global _directory_cache
    now = time.monotonic()
    with _cache_lock:
        if _directory_cache is not None and (now - _directory_cache.loaded_at) < _DIRECTORY_CACHE_TTL_SECONDS:
            return _directory_cache
    groups = list_scim(client, ACCOUNT_SCIM_GROUPS, "id,displayName,members")
    users = list_scim(client, ACCOUNT_SCIM_USERS, "id,userName,displayName")
    try:
        sps = list_scim(client, ACCOUNT_SCIM_SPS, "id,displayName,applicationId")
    except Exception as exc:  # noqa: BLE001
        logger.warning("Account SCIM ServicePrincipals listing failed: %s", exc)
        sps = []

    groups_by_id = {str(g["id"]): g for g in groups if g.get("id")}
    groups_by_name: dict[str, dict[str, Any]] = {}
    for g in groups:
        name = str(g.get("displayName") or "").strip().lower()
        if name and name not in groups_by_name:
            groups_by_name[name] = g
    users_by_id = {
        str(u["id"]): (
            str(u.get("userName") or "").strip(),
            str(u.get("displayName") or u.get("userName") or "").strip(),
        )
        for u in users
        if u.get("id")
    }
    sps_by_id = {
        str(sp["id"]): (
            str(sp.get("applicationId") or sp.get("displayName") or "").strip(),
            str(sp.get("displayName") or sp.get("applicationId") or "").strip(),
        )
        for sp in sps
        if sp.get("id")
    }
    snapshot = _DirectorySnapshot(
        loaded_at=time.monotonic(),
        groups_by_id=groups_by_id,
        groups_by_name=groups_by_name,
        users_by_id=users_by_id,
        sps_by_id=sps_by_id,
    )
    with _cache_lock:
        _directory_cache = snapshot
    return snapshot


class ScimApi(Protocol):
    """The slice of ``WorkspaceClient.api_client`` used for SCIM listings."""

    def do(self, method: str, path: str, query: dict[str, Any] | None = None) -> Any:
        """Perform one REST call and return the decoded JSON body."""
        ...


class ScimClient(Protocol):
    """Anything exposing ``api_client`` (the Databricks SDK ``WorkspaceClient`` does)."""

    api_client: ScimApi


def list_scim(client: ScimClient, path: str, attributes: str) -> list[dict[str, Any]]:
    """Read Account SCIM resources, paging until exhausted (count capped per request)."""
    resources: list[dict[str, Any]] = []
    start = 1
    total = 0
    while True:
        payload = client.api_client.do(
            "GET",
            path,
            query={"attributes": attributes, "startIndex": start, "count": PAGE_SIZE},
        )
        if not isinstance(payload, dict):
            break
        page = [r for r in (payload.get("Resources") or []) if isinstance(r, dict)]
        resources.extend(page)
        try:
            total = int(payload.get("totalResults") or 0)
        except (TypeError, ValueError):
            total = 0
        start += len(page)
        if not page:
            break
        if total and start > total:
            break
        if not total and len(page) < PAGE_SIZE:
            break
    if total and len(resources) < total:
        logger.warning(
            "Account SCIM %s returned %s of %s resources; later pages may be incomplete",
            path,
            len(resources),
            total,
        )
    return resources


def expand_group_members(client: ScimClient, group_names: Iterable[str]) -> dict[str, set[str]]:
    """Map each requested group (lowercase name) to the lowercase user names it contains.

    Nested groups are followed (cycle-safe). Groups that do not exist in the account map to an
    empty set and are logged, so a stale assignment never fails the whole rollup.
    """
    wanted = sorted({str(name).strip().lower() for name in group_names if str(name or "").strip()})
    if not wanted:
        return {}
    groups = list_scim(client, ACCOUNT_SCIM_GROUPS, "id,displayName,members")
    users = {
        str(u["id"]): str(u.get("userName") or "").strip().lower()
        for u in list_scim(client, ACCOUNT_SCIM_USERS, "id,userName")
        if u.get("id")
    }
    by_id = {str(g["id"]): g for g in groups if g.get("id")}
    by_name: dict[str, dict[str, Any]] = {}
    for group in groups:
        name = str(group.get("displayName") or "").strip().lower()
        if name and name not in by_name:
            by_name[name] = group

    result: dict[str, set[str]] = {}
    for name in wanted:
        root = by_name.get(name)
        if root is None:
            logger.warning("Group %s holds data access but was not found in Account SCIM", name)
            result[name] = set()
            continue
        result[name] = _collect_users(root, by_id, users)
    return result


def _ref_is(ref: str, resource: str) -> bool:
    """True when a SCIM ``$ref`` such as ``Groups/123`` (or ``/Groups/123``) names ``resource``."""
    return ref.startswith(f"{resource}/") or f"/{resource}/" in ref


def _collect_users(root: dict[str, Any], by_id: dict[str, dict[str, Any]], users: dict[str, str]) -> set[str]:
    found: set[str] = set()
    seen: set[str] = set()
    stack = [root]
    while stack:
        group = stack.pop()
        group_id = str(group.get("id") or "")
        if group_id in seen:
            continue
        seen.add(group_id)
        for entry in group.get("members") or []:
            if not isinstance(entry, dict):
                continue
            member_id = str(entry.get("value") or "").strip()
            ref = str(entry.get("$ref") or "").lower()
            kind = str(entry.get("type") or "").upper()
            if kind == "GROUP" or _ref_is(ref, "groups"):
                child = by_id.get(member_id)
                if child is not None:
                    stack.append(child)
                continue
            if kind == "SERVICE_PRINCIPAL" or _ref_is(ref, "serviceprincipals"):
                continue
            email = users.get(member_id, "")
            if not email:
                display = str(entry.get("display") or "").strip().lower()
                email = display if "@" in display else ""
            if "@" in email:
                found.add(email)
    return found


def _classify_member(entry: dict[str, Any]) -> PrincipalKind:
    ref = str(entry.get("$ref") or "").lower()
    kind = str(entry.get("type") or "").upper()
    if kind == "GROUP" or _ref_is(ref, "groups"):
        return PrincipalKind.GROUP
    if kind == "SERVICE_PRINCIPAL" or _ref_is(ref, "serviceprincipals"):
        return PrincipalKind.SERVICE_PRINCIPAL
    return PrincipalKind.USER


def _resolve_entry(
    entry: dict[str, Any], snapshot: _DirectorySnapshot
) -> GroupDirectMember | None:
    member_id = str(entry.get("value") or "").strip()
    if not member_id:
        return None
    display = str(entry.get("display") or "").strip()
    kind = _classify_member(entry)
    if kind == PrincipalKind.GROUP:
        group = snapshot.groups_by_id.get(member_id)
        name = str((group or {}).get("displayName") or display or member_id).strip()
        return GroupDirectMember(id=member_id, display_name=name, principal_name=name, kind=kind)
    if kind == PrincipalKind.SERVICE_PRINCIPAL:
        app_id, sp_name = snapshot.sps_by_id.get(member_id, (display or member_id, display or member_id))
        return GroupDirectMember(
            id=member_id,
            display_name=sp_name or app_id or member_id,
            principal_name=app_id or sp_name or member_id,
            kind=kind,
        )
    user_name, user_display = snapshot.users_by_id.get(member_id, (display or member_id, display or member_id))
    return GroupDirectMember(
        id=member_id,
        display_name=user_display or user_name or member_id,
        principal_name=user_name or user_display or member_id,
        kind=kind,
    )


def inspect_group_members(
    client: ScimClient,
    group_name: str,
    *,
    max_depth: int = 5,
    max_members: int = 2000,
) -> GroupMembersResult:
    """Return direct and effective (nested-expanded) members of one Account SCIM group.

    Traverses nested groups breadth-first up to ``max_depth`` with cycle detection.
    """
    trimmed = group_name.strip()
    snapshot = _get_directory_snapshot(client)
    root = snapshot.groups_by_name.get(trimmed.lower())
    if root is None:
        return GroupMembersResult(group_name=trimmed, found=False)

    root_id = str(root.get("id") or "")
    root_display = str(root.get("displayName") or trimmed).strip()

    direct_members: list[GroupDirectMember] = []
    for entry in root.get("members") or []:
        if not isinstance(entry, dict):
            continue
        resolved = _resolve_entry(entry, snapshot)
        if resolved is not None:
            direct_members.append(resolved)

    kind_order = {PrincipalKind.GROUP: 0, PrincipalKind.USER: 1, PrincipalKind.SERVICE_PRINCIPAL: 2}
    direct_members.sort(key=lambda m: (kind_order.get(m.kind, 9), m.principal_name.lower()))

    effective_by_key: dict[tuple[PrincipalKind, str], EffectiveGroupMember] = {}
    cycles_detected: set[str] = set()
    max_depth_reached = False
    truncated = False

    # Queue items: (group_dict, via_path_of_group_names, ancestor_group_ids)
    queue: deque[tuple[dict[str, Any], list[str], frozenset[str]]] = deque(
        [(root, [], frozenset({root_id}))]
    )
    visited_states: set[tuple[str, int]] = {(root_id, 0)}

    while queue:
        group, via_path, ancestors = queue.popleft()
        depth = len(via_path)
        for entry in group.get("members") or []:
            if not isinstance(entry, dict):
                continue
            resolved = _resolve_entry(entry, snapshot)
            if resolved is None:
                continue
            if resolved.kind == PrincipalKind.GROUP:
                child = snapshot.groups_by_id.get(resolved.id)
                if child is None:
                    continue
                if resolved.id in ancestors:
                    cycles_detected.add(resolved.display_name)
                    continue
                if depth + 1 > max_depth:
                    max_depth_reached = True
                    continue
                state = (resolved.id, depth + 1)
                if state in visited_states:
                    continue
                visited_states.add(state)
                queue.append((child, [*via_path, resolved.display_name], ancestors | {resolved.id}))
                continue

            key = (resolved.kind, resolved.id)
            existing = effective_by_key.get(key)
            if existing is not None:
                if via_path not in existing.via_paths and len(existing.via_paths) < 5:
                    existing.via_paths.append(via_path)
            else:
                if len(effective_by_key) >= max_members:
                    truncated = True
                    continue
                effective_by_key[key] = EffectiveGroupMember(
                    id=resolved.id,
                    display_name=resolved.display_name,
                    principal_name=resolved.principal_name,
                    kind=resolved.kind,
                    via_paths=[via_path],
                )

    effective_members = sorted(
        effective_by_key.values(),
        key=lambda m: (kind_order.get(m.kind, 9), m.principal_name.lower()),
    )
    return GroupMembersResult(
        group_name=root_display,
        found=True,
        direct_members=direct_members,
        effective_members=effective_members,
        max_depth_reached=max_depth_reached,
        cycles_detected=sorted(cycles_detected),
        truncated=truncated,
    )
