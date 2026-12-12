"""Models for tag-driven data-access groups, dry-run plans, and sync runs."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field, computed_field, field_validator, model_validator

from backend.app.models.base import ApiModel


def compose_access_path(
    tags: dict[str, str],
    keys: list[str] | tuple[str, ...],
    sep: str = ".",
) -> str | None:
    """Compose a hierarchical access path from ordered tag keys on one object.

    Walks ``keys`` in order and collects contiguous non-empty values starting at the root
    key. For example, with ``keys=['domain', 'subdomain']``:
      - ``{'domain': 'finance', 'subdomain': 'grants'}`` -> ``'finance.grants'``
      - ``{'domain': 'finance'}`` -> ``'finance'``
      - ``{'subdomain': 'grants'}`` -> ``None`` (missing root key)
    With ``keys=['access_path']`` it simply returns ``tags.get('access_path')``.
    """
    if not keys:
        return None
    parts: list[str] = []
    for key in keys:
        val = (tags.get(key.lower()) or tags.get(key) or "").strip()
        if not val:
            break
        parts.append(val)
    return sep.join(parts) if parts else None

MIN_SYNC_INTERVAL_MINUTES = 5
DEFAULT_SYNC_INTERVAL_MINUTES = 15
# Sample rows kept on the plan for UI inspection; full counts live on the summary.
PLAN_ITEM_LIMIT = 25
# Persist enough history for the UI's 30-day window (paginated); prune older on write.
RUN_HISTORY_LIMIT = 500
RUN_HISTORY_RETENTION_DAYS = 30
RUN_HISTORY_PAGE_SIZE_DEFAULT = 20
RUN_HISTORY_PAGE_SIZE_MAX = 50


class ConflictPolicy(StrEnum):
    """Legacy setting kept for saved configs; SELECT is table-only so conflicts are unused.

    Attributes:
        HOLD: Historical fail-closed label; no longer changes the plan.
        WARN: Historical warn label; no longer changes the plan.
    """

    HOLD = "hold"
    WARN = "warn"


class SyncTrigger(StrEnum):
    """Who started a sync run."""

    SCHEDULE = "schedule"
    USER = "user"


class ScheduleMode(StrEnum):
    """What the background scheduler does each interval when enabled.

    Attributes:
        DRY_RUN: Plan only (no UC mutations).
        APPLY: Inventory → plan → mutate groups/membership/grants (same as Live apply).
    """

    DRY_RUN = "dry_run"
    APPLY = "apply"


class SyncRunStatus(StrEnum):
    """Lifecycle of a dry-run (or later apply) sync."""

    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"


class DataAccessSettings(ApiModel):
    """Admin-editable configuration for the data-access group sync.

    Attributes:
        access_tag_key: Governed tag whose values map to ``dac_*`` groups.
        review_tag_key: Tag that must also be present on the same object.
        review_tag_value: Required value of ``review_tag_key`` (e.g. ``ready``).
        group_prefix: Prefix for managed group names; values are slugified after it.
        hierarchy_separator: Splits an access value into parent prefixes for nested groups.
        enrollment_catalog_tag_key: Catalog tag that enrolls a catalog in the governance perimeter.
        enrollment_catalog_tag_value: Required value of ``enrollment_catalog_tag_key``.
        allowed_catalogs: Deprecated; ignored. Perimeter is enrollment-tag discovery only.
        data_privileges: Privileges granted on the tagged securable (traversal is added).
        interval_minutes: How often the Databricks sync Job runs when enabled.
        schedule_enabled: When false, the Job schedule is paused.
        schedule_mode: ``dry_run`` (plan only) or ``apply`` (plan then mutate UC).
        conflict_policy: Legacy field; parent/child tag mismatches are not reported.
        dry_run: Preferred mode for the settings form (legacy; schedule uses schedule_mode).
    """

    access_tag_key: str = "access_path"
    access_tag_keys: list[str] = Field(default_factory=list)
    sensitivity_tag_keys: list[str] = Field(default_factory=lambda: ["sensitivity"])
    review_tag_key: str = "data_governance_status"
    review_tag_value: str = "ready"
    # Governed tags that pick the mask rule and carry the data type used to route sensitivity
    # masks (geometry and geography get their own policies). Saved here so admins edit them in
    # the app; the defaults match the built-in tag names.
    mask_rule_tag_key: str = "mask_rule"
    data_type_tag_key: str = "data_type"
    group_prefix: str = "dac_"
    hierarchy_separator: str = "."
    enrollment_catalog_tag_key: str = "data_access_controlled"
    enrollment_catalog_tag_value: str = "true"
    allowed_catalogs: list[str] = Field(default_factory=list)
    data_privileges: list[str] = Field(default_factory=lambda: ["SELECT"])
    interval_minutes: int = DEFAULT_SYNC_INTERVAL_MINUTES
    schedule_enabled: bool = True
    schedule_mode: ScheduleMode = ScheduleMode.DRY_RUN
    conflict_policy: ConflictPolicy = ConflictPolicy.HOLD
    dry_run: bool = True
    # Concurrent GRANT/REVOKE statements during apply (1 = sequential).
    # Hard cap on in-flight GRANT/REVOKE statements; actual workers = size × clusters, up to this.
    grant_concurrency: int = Field(default=64, ge=1, le=64)
    # Parallel membership resolve and patch workers (patches to the same group stay sequential).
    membership_concurrency: int = Field(default=8, ge=1, le=32)
    # Raise the SQL warehouse's max clusters for the grants phase, then leave the baseline.
    warehouse_autoscale: bool = False
    # Ceiling during the grants phase (leave headroom so UI users are not starved by the sync).
    warehouse_max_clusters: int = Field(default=8, ge=1, le=10)
    # Ceiling after the grants phase, and the cluster count used for grant concurrency.
    warehouse_baseline_clusters: int = Field(default=4, ge=1, le=10)
    # dac_* and dac_subscription_* groups are assigned to this workspace with at least these
    # entitlements so account-level members can open it; empty leaves workspace access alone.
    workspace_entitlements: list[str] = Field(
        default_factory=lambda: ["workspace-access", "databricks-sql-access"]
    )

    @field_validator(
        "access_tag_key",
        "review_tag_key",
        "review_tag_value",
        "group_prefix",
        "enrollment_catalog_tag_key",
        "enrollment_catalog_tag_value",
        "mask_rule_tag_key",
        "data_type_tag_key",
    )
    @classmethod
    def _strip_nonempty(cls, value: str) -> str:
        """Reject blank tag keys, review values, and group prefixes."""
        text = value.strip()
        if not text:
            raise ValueError("must not be empty")
        return text

    @field_validator("hierarchy_separator")
    @classmethod
    def _single_separator(cls, value: str) -> str:
        """Require a single-character hierarchy separator."""
        text = value.strip()
        if len(text) != 1:
            raise ValueError("hierarchy_separator must be a single character")
        return text

    @model_validator(mode="after")
    def _sync_access_tag_keys(self) -> DataAccessSettings:
        """Keep ``access_tag_keys`` (ordered multi-tag path) and legacy ``access_tag_key`` in sync."""
        seen: set[str] = set()
        normalized: list[str] = []
        for raw in self.access_tag_keys:
            cleaned = (raw or "").strip()
            if cleaned and cleaned.lower() not in seen:
                seen.add(cleaned.lower())
                normalized.append(cleaned)
        if normalized:
            self.access_tag_keys = normalized
            self.access_tag_key = normalized[0]
        else:
            self.access_tag_keys = [self.access_tag_key]
        sens_seen: set[str] = set()
        sens_norm: list[str] = []
        for raw in self.sensitivity_tag_keys:
            cleaned = (raw or "").strip()
            if cleaned and cleaned.lower() not in sens_seen:
                sens_seen.add(cleaned.lower())
                sens_norm.append(cleaned)
        self.sensitivity_tag_keys = sens_norm or ["sensitivity"]
        return self

    @field_validator("interval_minutes")
    @classmethod
    def _min_interval(cls, value: int) -> int:
        """Clamp the scheduler interval to the configured minimum."""
        if value < MIN_SYNC_INTERVAL_MINUTES:
            raise ValueError(f"interval_minutes must be at least {MIN_SYNC_INTERVAL_MINUTES}")
        return value

    @field_validator("allowed_catalogs")
    @classmethod
    def _clean_catalogs(cls, values: list[str]) -> list[str]:
        """Strip blanks and drop empty catalog names."""
        return [v.strip() for v in values if v and v.strip()]

    @field_validator("data_privileges")
    @classmethod
    def _clean_privileges(cls, values: list[str]) -> list[str]:
        """Upper-case privilege names and require at least one."""
        cleaned = [v.strip().upper() for v in values if v and v.strip()]
        if not cleaned:
            raise ValueError("data_privileges must not be empty")
        return cleaned


class DataAccessSettingsView(ApiModel):
    """Settings plus constants the UI needs to render the form.

    Attributes:
        settings: Current persisted (or default) settings.
        min_interval_minutes: Smallest interval the API will accept.
        apply_available: True when live apply is implemented (still gated by readiness).
        enrolled_catalogs: Catalogs currently carrying the enrollment tag (from UC).
    """

    settings: DataAccessSettings
    min_interval_minutes: int = MIN_SYNC_INTERVAL_MINUTES
    apply_available: bool = True
    enrolled_catalogs: list[str] = Field(default_factory=list)


class RunDataAccessRequest(ApiModel):
    """Body for ``POST /data-access/runs``.

    Attributes:
        mode: ``dry_run`` plans only; ``apply`` mutates groups, membership, and grants.
    """

    mode: str = "dry_run"

    @field_validator("mode")
    @classmethod
    def _mode(cls, value: str) -> str:
        text = (value or "dry_run").strip().lower()
        if text not in {"dry_run", "apply"}:
            raise ValueError("mode must be dry_run or apply")
        return text


class ReadinessCheck(ApiModel):
    """One Account Admin SP / warehouse capability probe.

    Attributes:
        id: Stable machine id (e.g. ``credentials``, ``read_tags``).
        label: Short label for App Status.
        ok: True when the probe succeeded.
        required_for: ``dry_run`` or ``apply``.
        detail: Success note or the error text.
    """

    id: str
    label: str
    ok: bool
    required_for: str
    detail: str | None = None


class DataAccessReadiness(ApiModel):
    """Rolled-up Account Admin SP readiness for data-access sync.

    Attributes:
        dry_run_ready: All probes required to inventory tags and plan grants passed.
        apply_ready: All probes required to create groups and GRANT/REVOKE passed.
        checks: Individual Account Admin SP / warehouse probe results.
        setup_checks: Identity definition setup (sensitivity + data-access).
        setup_ready: True when both required Identity definitions are configured.
    """

    dry_run_ready: bool
    apply_ready: bool
    checks: list[ReadinessCheck]
    setup_checks: list[ReadinessCheck] = Field(default_factory=list)
    setup_ready: bool = False


class PlannedGroup(ApiModel):
    """A managed group the dry-run would create or reuse.

    Attributes:
        name: Unity Catalog / account group display name.
        value: Access-tag value this group represents.
        parent_group: Group that should be nested into this one, if any.
        exists: True when the group already exists in the account.
        nest_exists: True when ``parent_group`` is already a member of this group.
    """

    name: str
    value: str
    parent_group: str | None = None
    exists: bool = False
    nest_exists: bool = False


class PlannedGrant(ApiModel):
    """One privilege on one securable for one managed group.

    Attributes:
        securable_type: ``catalog``, ``schema``, or ``table``.
        full_name: Catalog, ``catalog.schema``, or ``catalog.schema.table``.
        principal: Managed group name.
        privilege: Privilege to add or revoke.
        reason: Why this grant is in the plan.
    """

    securable_type: str
    full_name: str
    principal: str
    privilege: str
    reason: str = ""


class MembershipAction(StrEnum):
    """Whether a principal should be added to or removed from a managed group."""

    ADD = "add"
    REMOVE = "remove"


class MembershipChange(ApiModel):
    """One Identity-driven membership change for a managed ``dac_*`` group.

    Attributes:
        group: Managed group display name.
        principal_name: User name, group name, or SP application id.
        principal_type: ``USER``, ``GROUP``, or ``SERVICE_PRINCIPAL``.
        action: Add or remove.
        reason: Why this change is in the plan.
    """

    group: str
    principal_name: str
    principal_type: str
    action: MembershipAction
    reason: str = ""


class DataAccessConflict(ApiModel):
    """An ancestor grant that would expose a descendant the tags do not allow.

    Attributes:
        ancestor_type: Securable type of the tagged ancestor.
        ancestor_name: Full name of the ancestor.
        ancestor_value: Access-tag value on the ancestor.
        descendant_name: Full name of the conflicting child.
        descendant_value: Access-tag value on the child, if any.
        reason: Human-readable explanation.
    """

    ancestor_type: str
    ancestor_name: str
    ancestor_value: str
    descendant_name: str
    descendant_value: str | None = None
    reason: str


class PlannedColumnTag(ApiModel):
    """One sensitive column whose access-path and/or ``data_type`` tags will be set by sync.

    Attributes:
        full_name: Three-part table name ``catalog.schema.table``.
        column_name: Column name on the table.
        tags_to_set: Missing or drifted ``tag_key -> tag_value`` pairs to apply.
        reason: Human-readable explanation.
    """

    full_name: str
    column_name: str
    tags_to_set: dict[str, str] = Field(default_factory=dict)
    reason: str = ""


class DataAccessPlanSummary(ApiModel):
    """Counts for a dry-run plan, used in history lists and KPIs.

    Attributes:
        eligible_objects: Tagged+reviewed objects that would receive grants.
        skipped_unreviewed: Objects with the access tag but without the review value.
        unique_values: Distinct access-tag values on eligible objects.
        groups_to_create: Managed groups that do not exist yet.
        groups_existing: Managed groups that already exist.
        grants_to_add: Privileges present in desired state but not in Unity Catalog.
        grants_to_revoke: Managed-prefix privileges in Unity Catalog but not desired.
        grants_unchanged: Desired privileges already present.
        members_to_add: Identity principals missing from their ``dac_*`` group.
        members_to_remove: Stale user/SP members not backed by an active assignment.
        conflicts: Always zero; retained for plan/summary shape compatibility.
        invalid_values: Access values that cannot become group names.
    """

    eligible_objects: int = 0
    skipped_unreviewed: int = 0
    unique_values: int = 0
    groups_to_create: int = 0
    groups_existing: int = 0
    grants_to_add: int = 0
    grants_to_revoke: int = 0
    grants_unchanged: int = 0
    members_to_add: int = 0
    members_to_remove: int = 0
    column_tags_to_set: int = 0
    conflicts: int = 0
    invalid_values: int = 0


class DataAccessPlan(ApiModel):
    """Full dry-run / apply plan (truncated lists plus complete summary counts).

    Attributes:
        summary: Counts for every category.
        fingerprint: Hash of the desired grant/group/membership set; used to detect drift.
        groups: Groups the sync would create or reuse (truncated).
        grants_to_add: Missing privileges (truncated).
        grants_to_revoke: Extra managed-prefix privileges (truncated).
        membership_changes: Identity-driven member add/remove (truncated).
        conflicts: Empty; SELECT is table-only so parent/child mismatches are not conflicts.
        invalid_values: Values that could not be turned into group names.
        truncated: True when any list was cut at ``PLAN_ITEM_LIMIT``.
        drift_since_last_run: Human-readable changes versus the previous successful plan.
        apply_errors: Per-step errors collected during apply (empty for dry-run).
    """

    summary: DataAccessPlanSummary
    fingerprint: str
    groups: list[PlannedGroup] = Field(default_factory=list)
    grants_to_add: list[PlannedGrant] = Field(default_factory=list)
    grants_to_revoke: list[PlannedGrant] = Field(default_factory=list)
    membership_changes: list[MembershipChange] = Field(default_factory=list)
    column_tags_to_set: list[PlannedColumnTag] = Field(default_factory=list)
    conflicts: list[DataAccessConflict] = Field(default_factory=list)
    invalid_values: list[str] = Field(default_factory=list)
    truncated: bool = False
    drift_since_last_run: list[str] = Field(default_factory=list)
    apply_errors: list[str] = Field(default_factory=list)
    # Outstanding-item key -> error for steps that failed during apply; never stored on the run.
    apply_failures: dict[str, str] = Field(default_factory=dict, exclude=True)


class DataAccessRunProfile(ApiModel):
    """Where one sync run spent its time, for performance analysis.

    Attributes:
        phases: Wall seconds per phase (``load.tags``, ``apply.grants``, ``job.startup``, ...).
        calls: Number of external calls per kind (``sql.grant``, ``scim.patch_group``, ...).
        call_seconds: Total wall seconds spent in each call kind.
        call_max_seconds: Slowest single call per kind.
        sizes: Row and item counts (tag rows, grants read, plan sizes, gap items, ...).
        notes: Warnings worth reading next to the numbers (for example truncated SCIM pages).
    """

    phases: dict[str, float] = Field(default_factory=dict)
    calls: dict[str, int] = Field(default_factory=dict)
    call_seconds: dict[str, float] = Field(default_factory=dict)
    call_max_seconds: dict[str, float] = Field(default_factory=dict)
    sizes: dict[str, int] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class DataAccessRun(ApiModel):
    """One stored sync execution (dry-run or apply).

    Attributes:
        run_id: Unique identifier.
        status: Running, success, or failed.
        trigger: Schedule or an admin clicking Run now.
        mode: ``dry_run`` or ``apply``.
        started_at: When the run began.
        finished_at: When it finished; None while running.
        triggered_by: User name or ``scheduler``.
        error: Failure message when status is failed.
        summary: Plan counts when the planner finished.
        plan: Truncated plan; omitted from history list entries.
        fingerprint: Desired-state hash from the plan.
        profile: Phase timings, call counts, and sizes; None for runs before profiling existed.
        duration_seconds: Elapsed wall time when finished; omitted from stored JSON.
    """

    run_id: str
    status: SyncRunStatus
    trigger: SyncTrigger
    mode: str = "dry_run"
    started_at: datetime
    finished_at: datetime | None = None
    triggered_by: str
    error: str | None = None
    summary: DataAccessPlanSummary | None = None
    plan: DataAccessPlan | None = None
    fingerprint: str | None = None
    profile: DataAccessRunProfile | None = None

    @computed_field
    @property
    def duration_seconds(self) -> float | None:
        """Wall-clock seconds from start to finish, or None while the run is in progress."""
        if self.finished_at is None:
            return None
        return round(max(0.0, (self.finished_at - self.started_at).total_seconds()), 1)


class DataAccessRunList(ApiModel):
    """Paginated sync history for the last retention window.

    Attributes:
        runs: Page of runs (summaries only; no full plans).
        total: Total matching runs in the retention window.
        page: 1-based page index.
        page_size: Page size used for this response.
        mode: Mode filter applied (``dry_run``, ``apply``), or None for all.
        retention_days: How many days of history are retained / returned.
    """

    runs: list[DataAccessRun] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = RUN_HISTORY_PAGE_SIZE_DEFAULT
    mode: str | None = None
    retention_days: int = RUN_HISTORY_RETENTION_DAYS


class DataAccessAnalyticsKpis(ApiModel):
    """Headline numbers for the analytics window.

    Attributes:
        total_runs: Runs started in the window (any status).
        success_runs: Runs that finished successfully.
        failed_runs: Runs that finished with an error.
        running_runs: Runs still in progress (or orphaned by a cancel).
        success_rate: Successes over finished runs, 0..1; None when nothing finished.
        avg_duration_seconds: Mean wall time across finished runs.
        last_success_at: Start time of the newest successful run.
        last_failure_at: Start time of the newest failed run.
        distinct_fingerprints: Distinct desired-state fingerprints across successful runs.
        fingerprint_changes: Times the desired state changed between consecutive successes of the same mode.
    """

    total_runs: int = 0
    success_runs: int = 0
    failed_runs: int = 0
    running_runs: int = 0
    success_rate: float | None = None
    avg_duration_seconds: float | None = None
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None
    distinct_fingerprints: int = 0
    fingerprint_changes: int = 0


class DataAccessAnalyticsDay(ApiModel):
    """One UTC day and mode of run activity, summed from successful plan summaries.

    Attributes:
        day: ISO date (UTC).
        mode: ``dry_run`` or ``apply``.
        runs: Runs started that day.
        success: Successful runs.
        failed: Failed runs.
        grants_added: Sum of planned GRANTs on successful runs.
        grants_revoked: Sum of planned REVOKEs on successful runs.
        members_added: Sum of planned membership adds.
        members_removed: Sum of planned membership removals.
        avg_duration_seconds: Mean wall time across finished runs that day; None when none finished.
    """

    day: str
    mode: str
    runs: int = 0
    success: int = 0
    failed: int = 0
    grants_added: int = 0
    grants_revoked: int = 0
    members_added: int = 0
    members_removed: int = 0
    avg_duration_seconds: float | None = None


class DataAccessAnalyticsFailure(ApiModel):
    """A recent failed run for the failures table.

    Attributes:
        run_id: Run identifier.
        mode: ``dry_run`` or ``apply``.
        started_at: When the run started.
        triggered_by: Who or what started it.
        error: Error text stored on the run.
    """

    run_id: str
    mode: str
    started_at: datetime
    triggered_by: str
    error: str | None = None


class DataAccessAnalyticsFingerprint(ApiModel):
    """How often one desired-state fingerprint appeared across successful runs.

    Attributes:
        fingerprint: 16-char hash of the desired state.
        runs: Successful runs that produced it.
        first_seen: Earliest run start with this fingerprint.
        last_seen: Latest run start with this fingerprint.
    """

    fingerprint: str
    runs: int
    first_seen: datetime
    last_seen: datetime


class DataAccessAnalytics(ApiModel):
    """Dashboard payload for the data-access sync analytics page.

    Attributes:
        days: Window length used.
        generated_at: When the payload was computed.
        kpis: Headline numbers.
        daily: Per-day, per-mode activity.
        failures: Most recent failed runs, newest first.
        fingerprints: Most frequent desired-state fingerprints.
    """

    days: int
    generated_at: datetime
    kpis: DataAccessAnalyticsKpis
    daily: list[DataAccessAnalyticsDay] = Field(default_factory=list)
    failures: list[DataAccessAnalyticsFailure] = Field(default_factory=list)
    fingerprints: list[DataAccessAnalyticsFingerprint] = Field(default_factory=list)


class DataAccessViewPage(ApiModel):
    """One page of rows from a data-access SQL view, keyed in camelCase.

    Attributes:
        rows: Page rows (column names converted to camelCase).
        total: Rows matching the filters across all pages.
        page: 1-based page index.
        page_size: Rows per page.
        source: View the rows came from (e.g. ``data_access_runs_v``).
        available: False when the backend has no SQL views (memory / Delta).
        detail: Why the page is unavailable, when it is.
    """

    rows: list[dict[str, Any]] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 25
    source: str = ""
    available: bool = True
    detail: str | None = None
