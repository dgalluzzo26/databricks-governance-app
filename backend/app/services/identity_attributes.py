"""Identity attribute definitions and principal assignments.

Identity attributes (e.g. hierarchical ``sensitivity`` paths or row-filter dimension values)
are what the ABAC column-mask and row-filter UDFs evaluate. Definitions draw their vocabulary
from governed tags, a fixed list, or a SQL seed query; assignments grant a value to a user or
group, optionally with an expiry. Primary storage (Lakebase) is the source of truth and every
write is mirrored to Unity Catalog Delta tables and audited.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from backend.app.clients.sql import SqlExecutor
from backend.app.core.errors import AppError, ForbiddenError, InvalidRequestError, NotFoundError
from backend.app.models.access_request import SENSITIVITY_ATTRIBUTE_KEY
from backend.app.models.audit import AuditEvent
from backend.app.models.data_access import DataAccessSettings
from backend.app.models.identity_attribute import (
    ALL_VALUES,
    SENSITIVITY_TAG_KEY,
    AssignAttributeRequest,
    AttributeAssignmentFilter,
    AttributeAssignmentList,
    AttributeDefinition,
    AttributeDefinitionList,
    AttributeSource,
    BulkAssignItemResult,
    BulkAssignRequest,
    BulkAssignResult,
    GovernedTagList,
    GovernedTagSummary,
    IdentityAttributeAssignment,
    UpsertAttributeDefinitionRequest,
    ValueSource,
    is_data_access_definition,
    is_sensitivity_definition,
)
from backend.app.models.principal import PrincipalKind
from backend.app.models.user import CurrentUser
from backend.app.repositories.base import StorageProvider
from backend.app.services.data_access_planner import is_managed_group
from backend.app.services.governed_tags import GovernedTagService
from backend.app.services.identity_uc_sync import IdentityUcSync
from backend.app.services.value_seed import run_seed_sql

logger = logging.getLogger(__name__)

_DATA_ACCESS_SETTINGS_KEY = "data_access"
_DEFAULT_ACCESS_TAG_KEY = "access_path"
_DEFAULT_GROUP_PREFIX = "dac_"

ASSIGNMENT_ASSIGNED = "assigned"
ASSIGNMENT_REVOKED = "revoked"
AssignmentListener = Callable[[str, IdentityAttributeAssignment, CurrentUser], None]

# Caps for POST /identity/assignments/bulk (also enforced by the request model field lengths).
_BULK_MAX_PRINCIPALS = 50
_BULK_MAX_ATTRIBUTES = 20
_BULK_MAX_GRANTS = 500


class IdentityAttributeService:
    """App-managed identity attribute definitions and assignments.

    Definitions are bound to governed tags; assignment values must come from those tags.
    When Lakebase is primary, writes are mirrored to Unity Catalog Delta so column-mask
    UDFs can look up attributes (UC SQL cannot query Lakebase).

    Args:
        storage: Primary storage provider for definitions, assignments, and audit events.
        governed_tags: Governed tag reader used to resolve tag-bound vocabularies.
        uc_sync: Unity Catalog mirror; when None, writes are not mirrored.
        sql: SQL executor used to run SQL seed queries; required for SQL-seeded definitions.
    """

    def __init__(
        self,
        storage: StorageProvider,
        governed_tags: GovernedTagService,
        uc_sync: IdentityUcSync | None = None,
        sql: SqlExecutor | None = None,
    ) -> None:
        self._storage = storage
        self._governed_tags = governed_tags
        self._uc_sync = uc_sync
        self._sql = sql
        self._listeners: list[AssignmentListener] = []

    def add_listener(self, listener: AssignmentListener) -> None:
        """Call ``listener(event, assignment, actor)`` after each new assignment or revoke.

        Listener failures are logged and never fail the assignment.

        Args:
            listener: Callback receiving ``assigned`` or ``revoked``, the saved assignment, and the actor.
        """
        self._listeners.append(listener)

    def _notify(self, event: str, assignment: IdentityAttributeAssignment, actor: CurrentUser) -> None:
        """Run listeners, isolating their failures from the caller."""
        for listener in self._listeners:
            try:
                listener(event, assignment, actor)
            except Exception:  # noqa: BLE001 - side effects must not undo the assignment
                logger.exception("Assignment listener failed for %s %s", event, assignment.assignment_id)

    def list_governed_tags(self, *, q: str | None = None, limit: int = 50) -> GovernedTagList:
        """List governed tags that definitions can bind to.

        Args:
            q: Optional case-insensitive search over key, description, and values.
            limit: Maximum tags to return.

        Returns:
            Matching governed tags.

        Raises:
            UpstreamError: If tag policies cannot be listed.
        """
        return self._governed_tags.list_tags(q=q, limit=limit)

    def all_governed_tags(self) -> list[GovernedTagSummary]:
        """Every governed tag with its allowed values, uncapped (cached)."""
        return self._governed_tags.list_all()

    def list_definitions(self) -> AttributeDefinitionList:
        """List all attribute definitions with their current allowed values resolved.

        Returns:
            Definitions whose governed-tag vocabularies are resolved live.
        """
        definitions = [self._enrich(item) for item in self._storage.identity_attributes.list_definitions()]
        return AttributeDefinitionList(definitions=definitions, total=len(definitions))

    def get_definition(self, key: str) -> AttributeDefinition:
        """Return one attribute definition with its allowed values resolved.

        Args:
            key: Attribute key.

        Returns:
            The enriched definition.

        Raises:
            NotFoundError: If no definition exists for the key.
        """
        definition = self._storage.identity_attributes.get_definition(key)
        if definition is None:
            raise NotFoundError(f"Attribute definition '{key}' was not found")
        return self._enrich(definition)

    def access_tag_keys(self) -> list[str]:
        """Return the ordered data-access UC tag keys (e.g. ``['domain', 'subdomain']`` or ``['access_path']``)."""
        raw = self._storage.settings.get_all().get(_DATA_ACCESS_SETTINGS_KEY)
        if not raw:
            return [_DEFAULT_ACCESS_TAG_KEY]
        try:
            return [k.lower() for k in DataAccessSettings.model_validate(raw).access_tag_keys]
        except Exception:  # noqa: BLE001
            return [_DEFAULT_ACCESS_TAG_KEY]

    def access_tag_key(self) -> str:
        """Return the primary (root) configured data-access UC tag key (default ``access_path``)."""
        return self.access_tag_keys()[0]

    def sensitivity_tag_keys(self) -> list[str]:
        """Return the ordered sensitivity UC tag keys (e.g. ``['information_type', 'data_element']``)."""
        raw = self._storage.settings.get_all().get(_DATA_ACCESS_SETTINGS_KEY)
        if not raw:
            return [SENSITIVITY_TAG_KEY]
        try:
            return [k.lower() for k in DataAccessSettings.model_validate(raw).sensitivity_tag_keys]
        except Exception:  # noqa: BLE001
            return [SENSITIVITY_TAG_KEY]

    def managed_group_prefix(self) -> str:
        """Return the Data Access managed-group prefix (default ``dac_``)."""
        raw = self._storage.settings.get_all().get(_DATA_ACCESS_SETTINGS_KEY)
        if not raw:
            return _DEFAULT_GROUP_PREFIX
        try:
            return DataAccessSettings.model_validate(raw).group_prefix or _DEFAULT_GROUP_PREFIX
        except Exception:  # noqa: BLE001
            return _DEFAULT_GROUP_PREFIX

    def _reject_managed_group_principal(self, principal_name: str, principal_type: PrincipalKind) -> None:
        """Block assigning attributes directly to Data Access sync groups."""
        if principal_type != PrincipalKind.GROUP:
            return
        prefix = self.managed_group_prefix()
        if is_managed_group(principal_name, prefix):
            raise InvalidRequestError(
                f"'{principal_name}' is a managed Data Access group ({prefix}*). "
                "Assign attributes to users or real groups instead; membership in "
                f"{prefix}* groups is synced automatically."
            )

    def find_sensitivity_definition(self) -> AttributeDefinition | None:
        """Return the sensitivity definition when configured, else None."""
        definition = self._storage.identity_attributes.get_definition(SENSITIVITY_ATTRIBUTE_KEY)
        return self._enrich(definition) if definition is not None else None

    def find_data_access_definition(self, access_tag_key: str | None = None) -> AttributeDefinition | None:
        """Return the definition linked to the data-access UC tag(s), if any.

        Matches by attribute key or ``governed_tag_keys`` matching the configured access tag(s).

        Args:
            access_tag_key: Optional single tag override; defaults to Data Access settings.

        Returns:
            The enriched definition, or None when unset.
        """
        needles = [access_tag_key.strip().lower()] if access_tag_key else self.access_tag_keys()
        if not needles:
            return None
        for item in self._storage.identity_attributes.list_definitions():
            if is_data_access_definition(item.key, item.governed_tag_keys, needles):
                return self._enrich(item)
        return None

    def preview_seed(self, value_sql: str) -> list[str]:
        """Run a seed query without saving anything, for previewing a SQL vocabulary.

        Args:
            value_sql: Candidate SELECT/WITH seed query.

        Returns:
            Distinct values the query would seed.

        Raises:
            NotConfiguredError: If no SQL warehouse is configured.
            InvalidRequestError: If the query is invalid, too large, or returns nothing.
        """
        return run_seed_sql(self._sql, value_sql)

    def refresh_definition(self, key: str, actor: CurrentUser) -> AttributeDefinition:
        """Re-run a SQL definition's seed query and store the result.

        Delegates to ``upsert_definition``, so the definition is mirrored to Unity Catalog
        and audited.

        Args:
            key: Attribute key of a SQL-seeded definition.
            actor: The admin triggering the refresh.

        Returns:
            The definition with its refreshed vocabulary.

        Raises:
            NotFoundError: If the definition does not exist.
            InvalidRequestError: If it is not SQL-seeded or the seed query fails validation.
            NotConfiguredError: If no SQL warehouse is configured.
        """
        current = self.get_definition(key)
        if current.value_source != ValueSource.SQL:
            raise InvalidRequestError(f"Attribute '{key}' is not SQL-seeded")
        return self.upsert_definition(
            UpsertAttributeDefinitionRequest(
                key=current.key,
                description=current.description,
                value_source=ValueSource.SQL,
                value_sql=current.value_sql,
                scope_path=current.scope_path,
            ),
            actor,
        )

    def upsert_definition(
        self, request: UpsertAttributeDefinitionRequest, actor: CurrentUser
    ) -> AttributeDefinition:
        """Create or replace an attribute definition.

        Governed-tag definitions store only the tag keys (values are resolved live and the
        description defaults to the first tag description); SQL definitions store the seed
        query's result; manual definitions store the supplied list. SQL and manual
        vocabularies always include ``*``. Mirrors the definition to Unity Catalog (without values) and
        records an ``identity_attribute_definition.upserted`` audit event.

        Args:
            request: Key, description, value source, and source-specific inputs.
            actor: The admin making the change.

        Returns:
            The saved, enriched definition.

        Raises:
            InvalidRequestError: If a referenced governed tag does not exist, the seed
                query is invalid, or a second sensitivity / data-access definition is created.
            NotConfiguredError: If a SQL seed is requested without a SQL warehouse.
            UpstreamError: If governed tags cannot be read.
        """
        repo = self._storage.identity_attributes
        existing = repo.get_definition(request.key)
        now = datetime.now(UTC)
        description = request.description
        tag_keys: list[str] = []
        stored_values: list[str] = []
        governed_keys = list(request.governed_tag_keys)
        if request.value_source == ValueSource.GOVERNED_TAGS:
            governed_keys = self._inherit_sensitivity_tags(request.key, governed_keys)
            tags = self._governed_tags.require_tags(governed_keys)
            tag_keys = [tag.tag_key for tag in tags]
            if not description:
                description = next((tag.description for tag in tags if tag.description), None)
        elif request.value_source == ValueSource.SQL:
            stored_values = run_seed_sql(self._sql, request.value_sql or "")
        else:
            stored_values = request.allowed_values
        self._enforce_purpose_uniqueness(request.key, tag_keys, existing=existing)
        definition = AttributeDefinition(
            key=request.key,
            description=description,
            governed_tag_keys=tag_keys,
            value_source=request.value_source,
            value_sql=request.value_sql,
            scope_path=request.scope_path or (existing.scope_path if existing else None),
            # Governed-tag values are resolved live by _enrich, so only other sources store them.
            allowed_values=(
                [] if request.value_source == ValueSource.GOVERNED_TAGS else _with_all_values(stored_values)
            ),
            created_by=existing.created_by if existing else actor.user_name,
            created_at=existing.created_at if existing else now,
            updated_by=actor.user_name,
            updated_at=now,
        )
        saved_raw = repo.upsert_definition(definition)
        if (
            saved_raw.key.lower() == "data_access"
            and saved_raw.value_source == ValueSource.GOVERNED_TAGS
            and saved_raw.governed_tag_keys
        ):
            self._sync_data_access_settings_tags(saved_raw.governed_tag_keys, actor.user_name)
        elif (
            saved_raw.key.lower() == SENSITIVITY_ATTRIBUTE_KEY
            and saved_raw.value_source == ValueSource.GOVERNED_TAGS
            and saved_raw.governed_tag_keys
        ):
            access_lower = {k.lower() for k in self.access_tag_keys()}
            sens_only = [t for t in saved_raw.governed_tag_keys if t.lower() not in access_lower]
            if sens_only:
                self._sync_sensitivity_settings_tags(sens_only, actor.user_name)
        saved = self._enrich(saved_raw)
        self._mirror_definition(saved)
        self._audit(
            "identity_attribute_definition.upserted",
            actor.user_name,
            {
                "key": saved.key,
                "governed_tag_keys": saved.governed_tag_keys,
                "value_source": saved.value_source.value,
                "value_sql": saved.value_sql,
                "allowed_value_count": len(saved.allowed_values),
            },
        )
        return saved

    def delete_definition(self, key: str, actor: CurrentUser) -> None:
        """Delete an attribute definition that has no active assignments.

        Also removes it from the Unity Catalog mirror and records an
        ``identity_attribute_definition.deleted`` audit event.

        Args:
            key: Attribute key.
            actor: The admin making the change.

        Raises:
            InvalidRequestError: If active assignments still reference the attribute.
            NotFoundError: If no definition exists for the key.
        """
        active = self._storage.identity_attributes.list_assignments(
            AttributeAssignmentFilter(attribute_key=key, include_inactive=False)
        )
        if active:
            raise InvalidRequestError(
                f"Cannot delete attribute '{key}' while {len(active)} active assignment(s) exist"
            )
        if not self._storage.identity_attributes.delete_definition(key):
            raise NotFoundError(f"Attribute definition '{key}' was not found")
        if self._uc_sync is not None:
            with self._uc_sync.lock:
                self._uc_sync.repo.delete_definition(key)
        self._audit("identity_attribute_definition.deleted", actor.user_name, {"key": key})

    def get_assignment(self, assignment_id: str) -> IdentityAttributeAssignment:
        """Return one assignment by id.

        Args:
            assignment_id: Assignment identifier.

        Returns:
            The assignment.

        Raises:
            NotFoundError: If the assignment does not exist.
        """
        current = self._storage.identity_attributes.get_assignment(assignment_id)
        if current is None:
            raise NotFoundError(f"Assignment {assignment_id} was not found")
        return current

    def list_assignments(
        self,
        *,
        principal_name: str | None = None,
        principal_search: str | None = None,
        principal_type: PrincipalKind | None = None,
        attribute_key: str | None = None,
        include_inactive: bool = False,
        actor: CurrentUser | None = None,
        can_decide: Callable[[str, str], bool] | None = None,
    ) -> AttributeAssignmentList:
        """List assignments matching optional filters.

        When ``actor`` is a non-admin, ``can_decide(attribute_key, attribute_value)`` must be
        provided; only assignments that pass are returned. Admins (and callers that omit
        ``actor``) see every matching row.

        Args:
            principal_name: Restrict to one principal (exact match).
            principal_search: Restrict to principals whose name contains this text.
            principal_type: Restrict to USER or GROUP principals.
            attribute_key: Restrict to one attribute.
            include_inactive: Include revoked and expired assignments.
            actor: Signed-in user; non-admins get a scoped list.
            can_decide: Path authority check for non-admin actors.

        Returns:
            Matching assignments.
        """
        items = self._storage.identity_attributes.list_assignments(
            AttributeAssignmentFilter(
                principal_name=principal_name,
                principal_search=(principal_search or "").strip() or None,
                principal_type=principal_type,
                attribute_key=attribute_key,
                include_inactive=include_inactive,
            )
        )
        if actor is not None and not actor.is_admin:
            if can_decide is None:
                raise ForbiddenError("Assignment listing for approvers requires a path authority check")
            items = [item for item in items if can_decide(item.attribute_key, item.attribute_value)]
        return AttributeAssignmentList(assignments=items, total=len(items))

    def list_for_user(self, user: CurrentUser, *, unique: bool = True) -> AttributeAssignmentList:
        """Active attributes for the signed-in user and their groups.

        Direct USER assignments plus assignments to any of the user's groups. When
        ``unique`` is true (the default, used by UDFs, Access Explorer, and My attributes),
        rows are de-duplicated by (key, value) with direct grants taking precedence. My
        access passes ``unique=False`` so a value held both directly and via a group is
        listed twice.

        Args:
            user: The signed-in user, including resolved group memberships.
            unique: When true, keep one row per (key, value).

        Returns:
            The user's effective active assignments.
        """
        repo = self._storage.identity_attributes
        direct = repo.list_assignments(
            AttributeAssignmentFilter(
                principal_name=user.user_name,
                principal_type=PrincipalKind.USER,
                include_inactive=False,
            )
        )
        via_groups: list[IdentityAttributeAssignment] = []
        for group in user.attribute_groups:
            via_groups.extend(
                repo.list_assignments(
                    AttributeAssignmentFilter(
                        principal_name=group,
                        principal_type=PrincipalKind.GROUP,
                        include_inactive=False,
                    )
                )
            )
        merged: list[IdentityAttributeAssignment] = []
        if unique:
            seen: set[tuple[str, str]] = set()
            for item in [*direct, *via_groups]:
                key = (item.attribute_key, item.attribute_value)
                if key in seen:
                    continue
                seen.add(key)
                merged.append(item)
        else:
            merged = [*direct, *via_groups]
        return AttributeAssignmentList(assignments=merged, total=len(merged))

    def assign(
        self,
        request: AssignAttributeRequest,
        actor: CurrentUser,
        *,
        source: AttributeSource = AttributeSource.MANUAL,
    ) -> IdentityAttributeAssignment:
        """Grant an attribute value to a user or group.

        The value is validated case-insensitively against the definition's vocabulary and
        stored in canonical casing. Idempotent: if the principal already holds the value,
        the existing assignment is returned, or its expiry is updated when a different one
        is requested. New assignments are persisted, mirrored to Unity Catalog, and recorded
        as an ``identity_attribute.assigned`` audit event.

        Args:
            request: Principal, attribute key/value, justification, and optional expiry.
            actor: The admin or approver granting the value.
            source: How the grant originated (manual or via an approved access request).

        Returns:
            The new, existing, or renewed assignment.

        Raises:
            InvalidRequestError: If the definition is unknown, the value is not allowed, or a
                governed-tag definition is not linked to any tag.
            NotFoundError: If an existing assignment disappears while updating its expiry.
        """
        if source != AttributeSource.SUBSCRIPTION:
            self._reject_managed_group_principal(request.principal_name, request.principal_type)
        definition = self._storage.identity_attributes.get_definition(request.attribute_key)
        if definition is None:
            raise InvalidRequestError(
                f"Unknown attribute key '{request.attribute_key}'. Create the definition first."
            )
        enriched = self._enrich(definition)
        allowed = {value.lower(): value for value in enriched.allowed_values}
        requested_value = request.attribute_value.strip()
        if allowed and requested_value.lower() not in allowed:
            if enriched.value_source == ValueSource.GOVERNED_TAGS:
                origin = f"governed tag(s) {', '.join(enriched.governed_tag_keys)}"
            else:
                origin = "the definition's value list"
            raise InvalidRequestError(
                f"Value '{request.attribute_value}' is not allowed for '{request.attribute_key}'. "
                f"Allowed values come from {origin}: {', '.join(enriched.allowed_values[:50])}"
            )
        if (
            enriched.value_source == ValueSource.GOVERNED_TAGS
            and not enriched.governed_tag_keys
            and not enriched.allowed_values
        ):
            raise InvalidRequestError(
                f"Attribute '{request.attribute_key}' is not linked to any governed tags"
            )
        canonical_value = allowed.get(requested_value.lower(), requested_value)

        existing = self._storage.identity_attributes.list_assignments(
            AttributeAssignmentFilter(
                principal_name=request.principal_name,
                principal_type=request.principal_type,
                attribute_key=request.attribute_key,
                include_inactive=False,
            )
        )
        now = datetime.now(UTC)
        for item in existing:
            if item.attribute_value.lower() == canonical_value.lower() and item.active:
                if request.expires_at is not None and request.expires_at != item.expires_at:
                    return self.update_expiry(item.assignment_id, request.expires_at, actor)
                return item

        assignment = IdentityAttributeAssignment(
            assignment_id=str(uuid.uuid4()),
            principal_name=request.principal_name.strip(),
            principal_type=request.principal_type,
            attribute_key=request.attribute_key,
            attribute_value=canonical_value,
            source=source,
            granted_by=actor.user_name,
            justification=request.justification,
            expires_at=request.expires_at,
            created_at=now,
        )
        saved = self._storage.identity_attributes.add_assignment(assignment)
        self._mirror_assignment(saved)
        self._audit(
            "identity_attribute.assigned",
            actor.user_name,
            {
                "assignment_id": saved.assignment_id,
                "principal_name": saved.principal_name,
                "principal_type": saved.principal_type.value,
                "attribute_key": saved.attribute_key,
                "attribute_value": saved.attribute_value,
                "source": saved.source.value,
            },
        )
        self._notify(ASSIGNMENT_ASSIGNED, saved, actor)
        return saved

    def bulk_assign(
        self,
        request: BulkAssignRequest,
        actor: CurrentUser,
        *,
        require_can_decide: Callable[[str, str], None] | None = None,
    ) -> BulkAssignResult:
        """Grant every principal × attribute pair, sharing justification and expiry.

        Each successful create or renew is audited individually (no bulk audit event).
        Per-item failures are collected; earlier successes are not rolled back.

        Args:
            request: Principals, attribute rows, and shared justification/expiry.
            actor: Admin or path approver granting the values.
            require_can_decide: When set (non-admin callers), called once per distinct
                ``(attribute_key, attribute_value)`` before the loop; should raise
                ``ForbiddenError`` when the actor cannot grant that path.

        Returns:
            Succeeded, skipped (already held), and failed items.

        Raises:
            ForbiddenError: If the caller is not an admin and ``require_can_decide`` is omitted,
                or if a distinct attribute value is out of scope (raised before any grant).
            InvalidRequestError: If caps are exceeded or lists are empty after trimming.
        """
        principals = [
            (p.principal_name.strip(), p.principal_type)
            for p in request.principals
            if p.principal_name.strip()
        ]
        attributes = [
            (a.attribute_key.strip(), a.attribute_value.strip())
            for a in request.attributes
            if a.attribute_key.strip() and a.attribute_value.strip()
        ]
        if not principals:
            raise InvalidRequestError("Select at least one principal")
        if not attributes:
            raise InvalidRequestError("Add at least one attribute and value")
        if len(principals) > _BULK_MAX_PRINCIPALS:
            raise InvalidRequestError(f"At most {_BULK_MAX_PRINCIPALS} principals per bulk assign")
        if len(attributes) > _BULK_MAX_ATTRIBUTES:
            raise InvalidRequestError(f"At most {_BULK_MAX_ATTRIBUTES} attribute rows per bulk assign")
        total = len(principals) * len(attributes)
        if total > _BULK_MAX_GRANTS:
            raise InvalidRequestError(
                f"At most {_BULK_MAX_GRANTS} grants per bulk assign "
                f"({len(principals)} principals × {len(attributes)} attributes = {total})"
            )
        if not actor.is_admin:
            if require_can_decide is None:
                raise ForbiddenError("Only app admins and path approvers can assign attributes")
            seen_paths: set[tuple[str, str]] = set()
            for key, value in attributes:
                path = (key.lower(), value.lower())
                if path in seen_paths:
                    continue
                seen_paths.add(path)
                require_can_decide(key, value)

        succeeded: list[IdentityAttributeAssignment] = []
        skipped: list[BulkAssignItemResult] = []
        failed: list[BulkAssignItemResult] = []
        for principal_name, principal_type in principals:
            for attribute_key, attribute_value in attributes:
                existing = self._active_assignment(
                    principal_name, principal_type, attribute_key, attribute_value
                )
                try:
                    saved = self.assign(
                        AssignAttributeRequest(
                            principal_name=principal_name,
                            principal_type=principal_type,
                            attribute_key=attribute_key,
                            attribute_value=attribute_value,
                            justification=request.justification,
                            expires_at=request.expires_at,
                        ),
                        actor,
                        source=AttributeSource.MANUAL,
                    )
                except AppError as exc:
                    failed.append(
                        BulkAssignItemResult(
                            principal_name=principal_name,
                            principal_type=principal_type,
                            attribute_key=attribute_key,
                            attribute_value=attribute_value,
                            reason=exc.message,
                        )
                    )
                    continue
                if (
                    existing is not None
                    and existing.assignment_id == saved.assignment_id
                    and existing.expires_at == saved.expires_at
                ):
                    skipped.append(
                        BulkAssignItemResult(
                            principal_name=principal_name,
                            principal_type=principal_type,
                            attribute_key=attribute_key,
                            attribute_value=attribute_value,
                            reason="Already held",
                        )
                    )
                else:
                    succeeded.append(saved)
        return BulkAssignResult(
            succeeded=succeeded,
            skipped=skipped,
            failed=failed,
            total_requested=total,
        )

    def _active_assignment(
        self,
        principal_name: str,
        principal_type: PrincipalKind,
        attribute_key: str,
        attribute_value: str,
    ) -> IdentityAttributeAssignment | None:
        """Return the active assignment for this principal and value, if any."""
        needle = attribute_value.strip().lower()
        for item in self._storage.identity_attributes.list_assignments(
            AttributeAssignmentFilter(
                principal_name=principal_name,
                principal_type=principal_type,
                attribute_key=attribute_key,
                include_inactive=False,
            )
        ):
            if item.active and item.attribute_value.lower() == needle:
                return item
        return None

    def update_expiry(
        self, assignment_id: str, expires_at: datetime, actor: CurrentUser
    ) -> IdentityAttributeAssignment:
        """Change the expiry of an active assignment.

        Persists the change, mirrors it to Unity Catalog, and records an
        ``identity_attribute.renewed`` audit event.

        Args:
            assignment_id: Identifier of the active assignment.
            expires_at: New expiry.
            actor: The admin or approver making the change.

        Returns:
            The updated assignment.

        Raises:
            NotFoundError: If the assignment does not exist or is inactive.
        """
        current = self._storage.identity_attributes.get_assignment(assignment_id)
        if current is None or not current.active:
            raise NotFoundError(f"Assignment {assignment_id} was not found")
        updated = self._storage.identity_attributes.update_assignment_expiry(
            assignment_id, expires_at, actor.user_name
        )
        if updated is None:
            raise NotFoundError(f"Assignment {assignment_id} was not found")
        self._mirror_assignment(updated)
        self._audit(
            "identity_attribute.renewed",
            actor.user_name,
            {
                "assignment_id": updated.assignment_id,
                "principal_name": updated.principal_name,
                "attribute_key": updated.attribute_key,
                "attribute_value": updated.attribute_value,
                "expires_at": updated.expires_at.isoformat() if updated.expires_at else None,
            },
        )
        return updated

    def revoke(self, assignment_id: str, actor: CurrentUser) -> IdentityAttributeAssignment:
        """Revoke an assignment so UDFs stop honoring it.

        Idempotent for already-inactive assignments (returned unchanged, no audit). Otherwise
        marks it revoked in storage and in the Unity Catalog mirror and records an
        ``identity_attribute.revoked`` audit event.

        Args:
            assignment_id: Identifier of the assignment.
            actor: The admin revoking it.

        Returns:
            The revoked (or already inactive) assignment.

        Raises:
            NotFoundError: If the assignment does not exist.
        """
        current = self._storage.identity_attributes.get_assignment(assignment_id)
        if current is None:
            raise NotFoundError(f"Assignment {assignment_id} was not found")
        if not current.active:
            return current
        updated = self._storage.identity_attributes.revoke_assignment(
            assignment_id, actor.user_name, datetime.now(UTC)
        )
        if updated is None:
            raise NotFoundError(f"Assignment {assignment_id} was not found")
        if self._uc_sync is not None:
            revoked_at = updated.revoked_at or datetime.now(UTC)
            with self._uc_sync.lock:
                self._uc_sync.repo.revoke_assignment(assignment_id, actor.user_name, revoked_at)
        self._audit(
            "identity_attribute.revoked",
            actor.user_name,
            {
                "assignment_id": assignment_id,
                "principal_name": updated.principal_name,
                "attribute_key": updated.attribute_key,
                "attribute_value": updated.attribute_value,
            },
        )
        self._notify(ASSIGNMENT_REVOKED, updated, actor)
        return updated

    def sync_to_uc(self) -> dict[str, int]:
        """Full replace of the UC Delta mirror from primary storage.

        Use to repair drift; regular writes are mirrored incrementally.

        Returns:
            Counts of mirrored ``definitions`` and ``assignments``.

        Raises:
            InvalidRequestError: If no Unity Catalog mirror is configured.
            UpstreamError: If the mirror DDL or writes fail.
        """
        if self._uc_sync is None:
            raise InvalidRequestError("UC identity sync is not configured for this deployment")
        return self._uc_sync.full_sync(self._storage.identity_attributes)

    def _mirror_definition(self, definition: AttributeDefinition) -> None:
        """Upsert the definition into the UC mirror without allowed values, if configured."""
        if self._uc_sync is None:
            return
        with self._uc_sync.lock:
            self._uc_sync.repo.upsert_definition(definition.model_copy(update={"allowed_values": []}))

    def _mirror_assignment(self, assignment: IdentityAttributeAssignment) -> None:
        """Upsert the assignment into the UC mirror, if one is configured."""
        if self._uc_sync is None:
            return
        with self._uc_sync.lock:
            self._uc_sync.repo.upsert_assignment(assignment)

    def _inherit_sensitivity_tags(self, key: str | None, tag_keys: list[str]) -> list[str]:
        """Force the sensitivity definition to include the data-access access tag.

        The client picks one tag (the sensitivity tag). The access tag from the data-access
        definition is prepended. Create is rejected until a data-access definition exists.

        Args:
            key: Attribute key being saved.
            tag_keys: Client-supplied governed tags.

        Returns:
            Tag keys to persist, access tag first when this is the sensitivity definition.

        Raises:
            InvalidRequestError: If sensitivity is saved before data access, or more than one
                non-access tag is supplied.
        """
        if not is_sensitivity_definition(key or "", tag_keys):
            return tag_keys
        data_access = self.find_data_access_definition()
        if data_access is None:
            raise InvalidRequestError(
                "Create a data-access definition first so sensitivity can inherit its access tag"
            )
        access_tags = [tag for tag in data_access.governed_tag_keys if tag.strip()] or self.access_tag_keys()
        access_lower = {tag.strip().lower() for tag in access_tags}
        others = [tag for tag in tag_keys if tag.strip().lower() not in access_lower]
        if not others:
            others = [SENSITIVITY_TAG_KEY]
        return [*access_tags, *others]

    def _enforce_purpose_uniqueness(
        self,
        key: str | None,
        tag_keys: list[str],
        *,
        existing: AttributeDefinition | None,
    ) -> None:
        """Allow only one sensitivity and one data-access definition.

        Sensitivity is the definition whose key is ``sensitivity``. Data access is any
        definition that includes the configured access UC tag among ``governed_tag_keys``.

        Args:
            key: Attribute key being saved.
            tag_keys: Governed tags on the definition (empty for free-form / SQL).
            existing: Prior row when updating; None on create.

        Raises:
            InvalidRequestError: When a second purpose-bound definition would be created, or
                when editing a data-access definition would drop the access tag.
        """
        attr_key = (key or "").strip().lower()
        access_tags = self.access_tag_keys()
        tags_lower = {tag.lower() for tag in tag_keys}
        links_access_tag = is_data_access_definition(attr_key, tag_keys, access_tags)

        if attr_key == SENSITIVITY_ATTRIBUTE_KEY:
            # Key uniqueness already prevents a second sensitivity row; nothing else to do.
            return

        if links_access_tag or attr_key == access_tags[0]:
            missing = [t for t in access_tags if t not in tags_lower]
            if missing and attr_key != "data_access":
                raise InvalidRequestError(
                    f"Data-access definitions must include governed tag(s): {', '.join(access_tags)}"
                )
            if not tag_keys:
                raise InvalidRequestError("Data-access definitions must include at least one governed tag")
            current = self.find_data_access_definition()
            if current is not None and current.key.lower() != attr_key:
                raise InvalidRequestError(
                    f"A data-access definition already exists as '{current.key}'. "
                    "Edit that definition instead of creating another."
                )
            return

        # Editing the existing data-access def must keep at least one governed tag;
        # non-'data_access' keys must keep the configured access tag(s).
        if existing is not None and is_data_access_definition(
            existing.key, existing.governed_tag_keys, access_tags
        ):
            if attr_key == "data_access" and tag_keys:
                return
            raise InvalidRequestError(
                f"Data-access definition '{existing.key}' must keep governed tag(s): {', '.join(access_tags)}"
            )

    def _sync_data_access_settings_tags(self, tag_keys: list[str], actor: str) -> None:
        """Keep DataAccessSettings.access_tag_keys and sensitivity definition aligned with data_access."""
        cleaned = [k.strip() for k in tag_keys if k and k.strip()]
        if not cleaned:
            return
        raw = self._storage.settings.get_all().get(_DATA_ACCESS_SETTINGS_KEY)
        try:
            current = DataAccessSettings.model_validate(raw) if raw else DataAccessSettings()
        except Exception:  # noqa: BLE001
            current = DataAccessSettings()
        if [k.lower() for k in current.access_tag_keys] != [k.lower() for k in cleaned]:
            updated = current.model_copy(
                update={"access_tag_key": cleaned[0], "access_tag_keys": cleaned}
            )
            self._storage.settings.put_many(
                {_DATA_ACCESS_SETTINGS_KEY: updated.model_dump(mode="json")}, actor
            )
        sens = self._storage.identity_attributes.get_definition(SENSITIVITY_ATTRIBUTE_KEY)
        if sens is not None and sens.value_source == ValueSource.GOVERNED_TAGS:
            old_access = {k.lower() for k in current.access_tag_keys} | {k.lower() for k in cleaned}
            leaves = [t for t in sens.governed_tag_keys if t.lower() not in old_access] or [
                SENSITIVITY_TAG_KEY
            ]
            next_sens_tags = [*cleaned, *leaves]
            if [k.lower() for k in sens.governed_tag_keys] != [k.lower() for k in next_sens_tags]:
                updated_sens = sens.model_copy(
                    update={"governed_tag_keys": next_sens_tags, "updated_by": actor}
                )
                self._storage.identity_attributes.upsert_definition(updated_sens)
                self._mirror_definition(self._enrich(updated_sens))

    def _sync_sensitivity_settings_tags(self, sens_tag_keys: list[str], actor: str) -> None:
        """Keep DataAccessSettings.sensitivity_tag_keys aligned with the sensitivity definition."""
        cleaned = [k.strip() for k in sens_tag_keys if k and k.strip()]
        if not cleaned:
            return
        raw = self._storage.settings.get_all().get(_DATA_ACCESS_SETTINGS_KEY)
        try:
            current = DataAccessSettings.model_validate(raw) if raw else DataAccessSettings()
        except Exception:  # noqa: BLE001
            current = DataAccessSettings()
        if [k.lower() for k in current.sensitivity_tag_keys] != [k.lower() for k in cleaned]:
            updated = current.model_copy(update={"sensitivity_tag_keys": cleaned})
            self._storage.settings.put_many(
                {_DATA_ACCESS_SETTINGS_KEY: updated.model_dump(mode="json")}, actor
            )

    def _enrich(self, definition: AttributeDefinition) -> AttributeDefinition:
        """Return a copy of the definition with its effective allowed values.

        Non-tag definitions get ``*`` added to their stored values. Governed-tag definitions
        resolve values live from their tags (legacy rows without tag keys fall back to a tag
        named after the definition key); if the lookup fails, the stored values are kept and
        the error is surfaced in the description so the definition stays usable.

        Args:
            definition: Definition as stored.

        Returns:
            The enriched copy.
        """
        if definition.value_source != ValueSource.GOVERNED_TAGS:
            return definition.model_copy(
                update={"allowed_values": _with_all_values(definition.allowed_values)}
            )
        tag_keys = definition.governed_tag_keys or (
            [definition.key] if definition.key and not definition.governed_tag_keys else []
        )
        # Legacy rows may only have manual allowed_values and no tag link yet.
        if not tag_keys:
            return definition
        try:
            values = self._allowed_values_for_tags(tag_keys)
        except Exception as exc:  # noqa: BLE001
            # Keep the definition usable even if tag lookup fails temporarily.
            return definition.model_copy(
                update={
                    "governed_tag_keys": tag_keys,
                    "allowed_values": definition.allowed_values,
                    "description": definition.description or str(exc),
                }
            )
        return definition.model_copy(update={"governed_tag_keys": tag_keys, "allowed_values": values})

    def _composed_access_paths(self, access_keys: list[str]) -> list[str]:
        """Return valid hierarchical paths for multi-tag data access (e.g. ``['domain', 'subdomain']``).

        Starts with all root values from ``access_keys[0]`` and adds every contiguous
        dotted combination actually tagged on Unity Catalog schemas/tables so invalid
        cross-products (like ``people.grants``) are never suggested. Cached for 60s so
        per-table Access Explorer / routing lookups never re-query ``information_schema``.
        """
        import time

        cache_key = tuple(k.lower() for k in access_keys)
        now = time.monotonic()
        cache = getattr(self, "_composed_paths_cache", None)
        if cache is None:
            cache = {}
            self._composed_paths_cache = cache
        cached = cache.get(cache_key)
        if cached is not None and (now - cached[0]) < 60.0:
            return list(cached[1])

        values: list[str] = []
        seen: set[str] = set()
        for root_val in self._governed_tags.get_tag(access_keys[0]).values:
            if root_val and root_val.lower() not in seen:
                seen.add(root_val.lower())
                values.append(root_val)

        if len(access_keys) < 2 or self._sql is None:
            cache[cache_key] = (now, values)
            return list(values)

        from backend.app.clients.sql import string_literal

        keys_l = [k.lower() for k in access_keys]
        in_sql = ", ".join(string_literal(k) for k in keys_l)
        try:
            rows = self._sql.query(
                f"""
                SELECT level_id, tag_name, tag_value FROM (
                  SELECT concat_ws('.', catalog_name, schema_name) AS level_id,
                         lower(tag_name) AS tag_name, tag_value
                  FROM system.information_schema.schema_tags
                  WHERE lower(tag_name) IN ({in_sql})
                  UNION ALL
                  SELECT concat_ws('.', catalog_name, schema_name, table_name) AS level_id,
                         lower(tag_name) AS tag_name, tag_value
                  FROM system.information_schema.table_tags
                  WHERE lower(tag_name) IN ({in_sql})
                )
                """
            )
        except Exception:  # noqa: BLE001 - fall back to root values when SQL is unavailable
            return values

        by_obj: dict[str, dict[str, str]] = {}
        for row in rows:
            oid = str(row.get("level_id") or "")
            k = str(row.get("tag_name") or "").lower()
            v = str(row.get("tag_value") or "").strip()
            if oid and k and v:
                by_obj.setdefault(oid, {})[k] = v

        discovered: list[str] = []
        for tag_map in by_obj.values():
            parts: list[str] = []
            for k in keys_l:
                v = tag_map.get(k)
                if not v:
                    break
                parts.append(v)
                path = ".".join(parts)
                if path.lower() not in seen:
                    seen.add(path.lower())
                    discovered.append(path)
        values.extend(sorted(discovered, key=str.lower))
        cache[cache_key] = (now, values)
        return list(values)

    def _composed_sensitivity_leaves(self, sens_keys: list[str]) -> list[str]:
        """Return valid sensitivity leaves for single- or multi-tag sensitivity (e.g. ``['information_type', 'data_element']``).

        When 2+ tags are bound, starts with root values from ``sens_keys[0]`` and adds
        every contiguous dotted combination actually tagged on Unity Catalog columns
        (cached for 60s).
        """
        if len(sens_keys) == 1:
            return self._governed_tags.get_tag(sens_keys[0]).values

        import time

        cache_key = ("sens", *(k.lower() for k in sens_keys))
        now = time.monotonic()
        cache = getattr(self, "_composed_paths_cache", None)
        if cache is None:
            cache = {}
            self._composed_paths_cache = cache
        cached = cache.get(cache_key)
        if cached is not None and (now - cached[0]) < 60.0:
            return list(cached[1])

        values: list[str] = []
        seen: set[str] = set()
        for root_val in self._governed_tags.get_tag(sens_keys[0]).values:
            if root_val and root_val.lower() not in seen:
                seen.add(root_val.lower())
                values.append(root_val)

        if self._sql is None:
            cache[cache_key] = (now, values)
            return list(values)

        from backend.app.clients.sql import string_literal

        keys_l = [k.lower() for k in sens_keys]
        in_sql = ", ".join(string_literal(k) for k in keys_l)
        try:
            rows = self._sql.query(
                f"""
                SELECT concat_ws('.', catalog_name, schema_name, table_name, column_name) AS col_id,
                       lower(tag_name) AS tag_name, tag_value
                FROM system.information_schema.column_tags
                WHERE lower(tag_name) IN ({in_sql})
                """
            )
        except Exception:  # noqa: BLE001
            return values

        by_col: dict[str, dict[str, str]] = {}
        for row in rows:
            cid = str(row.get("col_id") or "")
            k = str(row.get("tag_name") or "").lower()
            v = str(row.get("tag_value") or "").strip()
            if cid and k and v:
                by_col.setdefault(cid, {})[k] = v

        discovered: list[str] = []
        for tag_map in by_col.values():
            parts: list[str] = []
            for k in keys_l:
                v = tag_map.get(k)
                if not v:
                    break
                parts.append(v)
                path = ".".join(parts)
                if path.lower() not in seen:
                    seen.add(path.lower())
                    discovered.append(path)
        values.extend(sorted(discovered, key=str.lower))
        cache[cache_key] = (now, values)
        return list(values)

    def _allowed_values_for_tags(self, tag_keys: list[str]) -> list[str]:
        """Resolve assignment vocabulary from governed tags.

        Supports single- or multi-tag data access (e.g. ``['domain', 'business_unit',
        'source_system', 'dataset']``) and single- or multi-tag sensitivity (e.g.
        ``['information_type', 'data_element']``). Composes ``<access_path>.<sensitivity>``.
        """
        access_keys = self.access_tag_keys()
        access_set = {k.lower() for k in access_keys}
        present_access = [tag for tag in tag_keys if tag.lower() in access_set]
        other = [tag for tag in tag_keys if tag.lower() not in access_set]

        if len(present_access) == len(access_keys) and access_keys:
            if len(access_keys) == 1:
                categories = self._governed_tags.get_tag(present_access[0]).values
            else:
                categories = self._composed_access_paths(present_access)
            if not other:
                return categories
            leaves = self._composed_sensitivity_leaves(other)
            values: list[str] = []
            seen: set[str] = set()
            for category in categories:
                if category not in seen:
                    values.append(category)
                    seen.add(category)
            for category in categories:
                for leaf in leaves:
                    path = f"{category}.{leaf}"
                    if path in seen:
                        continue
                    values.append(path)
                    seen.add(path)
            return values
        return self._governed_tags.values_for_keys(tag_keys)

    def _audit(self, event_type: str, actor: str, payload: dict) -> None:
        """Record an audit event in storage."""
        self._storage.audit.record(
            AuditEvent(
                event_id=str(uuid.uuid4()),
                event_type=event_type,
                actor=actor,
                payload=payload,
                created_at=datetime.now(UTC),
            )
        )


def _with_all_values(values: list[str]) -> list[str]:
    """Free-form / SQL vocabularies always allow ``*`` (all rows for a row-filter dimension).

    Args:
        values: Stored vocabulary values.

    Returns:
        The values with ``*`` first and any other ``*`` occurrences removed.
    """
    rest = [value for value in values if value != ALL_VALUES]
    return [ALL_VALUES, *rest]
