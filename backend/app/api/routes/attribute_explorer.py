"""Attribute Explorer API — who holds a path and which tables it unlocks."""

from __future__ import annotations

from fastapi import APIRouter

from backend.app.api.deps import Container, User
from backend.app.core.errors import ForbiddenError
from backend.app.models.attribute_explorer import (
    AnalyzeAttributeRequest,
    AttributeExplorerResult,
    GroupMembersRequest,
    GroupMembersResult,
)

router = APIRouter(prefix="/attribute-explorer", tags=["attribute-explorer"])


@router.post("/analyze", response_model=AttributeExplorerResult)
def analyze_attribute(
    body: AnalyzeAttributeRequest, user: User, container: Container
) -> AttributeExplorerResult:
    """Inspect holders and affected resources for one attribute path.

    App admins may analyze any path. Category / data-access / dimension approvers may only
    analyze paths they are authorized to decide. Data access returns unlocked tables;
    sensitivity returns masked columns; row filters return attached table columns.

    Args:
        body: Attribute key and value.
        user: Signed-in user.
        container: Service container.

    Returns:
        Holders, affected resources, and group metadata when applicable.
    """
    if not (user.is_admin or user.is_approver):
        raise ForbiddenError("Attribute Explorer is limited to admins and approvers")
    return container.attribute_explorer.analyze(body, user)


@router.post("/group-members", response_model=GroupMembersResult)
def inspect_group(
    body: GroupMembersRequest, user: User, container: Container
) -> GroupMembersResult:
    """Return direct and effective (nested-expanded) members for one account group."""
    if not (user.is_admin or user.is_approver):
        raise ForbiddenError("Attribute Explorer is limited to admins and approvers")
    return container.attribute_explorer.group_members(body, user)
