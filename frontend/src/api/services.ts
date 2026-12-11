/**
 * @file Typed service classes, one per backend router, that map method calls to `/api` endpoints.
 *
 * Every method delegates to {@link HttpClient}, so any non-2xx response rejects with
 * {@link ApiError}. Path segments are URI-encoded; query parameters are snake_case.
 */
import { HttpClient } from "./httpClient";
import type {
  RecoveryApplyRequest,
  RecoveryApplyResult,
  RecoveryGitSettings,
  RecoveryImportPreview,
  RecoveryPreview,
  RecoveryPushResult,
  AccessRequest,
  AccessRequestList,
  AnalyzeAttributeRequest,
  ApiReference,
  AppInfo,
  AttributeExplorerResult,
  GroupMembersRequest,
  GroupMembersResult,
  DataAccessReadiness,
  DataAccessRun,
  DataAccessAnalytics,
  DataAccessRunList,
  DataAccessViewPage,
  AccessStatusList,
  GapItemPage,
  GapKind,
  GapStatus,
  PendingSummary,
  TagChangeKind,
  TagChangePage,
  AppCostReport,
  PerformanceCapacity,
  PerformanceSlowRequestPage,
  PerformanceSummary,
  ActivityFeed,
  RequestPage,
  RequestStatusFilter,
  TaskPage,
  TaskRecord,
  TaskStatus,
  AppSettings,
  UsageOverview,
  UsageTableList,
  UsageUserList,
  UsageTableDetail,
  UsageRefreshResponse,
  AccessTableList,
  AccessTableDetail,
  AccessUnusedList,
  AccessNoAccessList,
  DataAccessSettings,
  DataAccessSettingsView,
  HelpDocList,
  DirectoryPrincipalList,
  PrincipalKind,
  AttachRowFilterRequest,
  ApprovalInbox,
  AssignAttributeRequest,
  AssignmentListParams,
  AttributeAssignmentList,
  AttributeDefinition,
  AttributeDefinitionList,
  BulkAssignRequest,
  BulkAssignResult,
  GrantableAttributeList,
  CategoryApproverList,
  CreateAccessRequestBody,
  CurrentUser,
  DecideAccessRequestBody,
  GovernedTagList,
  IdentityAttributeAssignment,
  MyAccessResources,
  MyAccessResourcesRequest,
  MyAccessSnapshot,
  ApplyPolicyExceptionsResult,
  PolicyDetail,
  PolicyException,
  PolicyExceptionList,
  PolicyListParams,
  PolicyListResponse,
  UpsertPolicyExceptionRequest,
  RowFilterAttachment,
  RowFilterAttachmentList,
  RowFilterDimension,
  RowFilterDimensionList,
  MaskHandlerDraft,
  MaskHandlerDraftRequest,
  MaskHandlerValidateRequest,
  MaskHandlerValidateResult,
  MaskRuleDefinition,
  MaskRuleList,
  MaskRulePackStatus,
  MaskingConfigStatus,
  RowFilterPackStatus,
  SeedPreview,
  UpsertAttributeDefinitionRequest,
  UpsertCategoryApproverRequest,
  UpsertMaskRuleRequest,
  UpsertRowFilterDimensionRequest,
  AnalyzeTableRequest,
  TableAccessInsight,
  TableSearchResult,
  TreeCatalogList,
  TreeSchemaList,
  TreeTableList,
  TableQueryParams,
  BrowseItem,
  SecurableKind,
  Subscription,
  SubscriptionDraft,
  SubscriptionCatalogList,
  SubscriptionList,
  SubscriptionOptions,
  SubscriptionPreview,
  SubscriptionSyncState,
} from "./types";

/**
 * Builds a query string from the given parameters, skipping `undefined` and empty values.
 *
 * @param params - Query parameter names (already snake_case) to values.
 * @returns `"?a=1&b=2"`, or `""` when no parameter has a value.
 */
function toQuery(params: Record<string, string | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value) search.set(key, value);
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

/**
 * Sort and filter query values for a paged endpoint. Blank filters are dropped, and
 * `direction` is only sent with a sort column.
 */
function tableQuery(params: TableQueryParams | undefined): Record<string, string | undefined> {
  const active = Object.entries(params?.filters ?? {}).filter(([, text]) => text.trim() !== "");
  return {
    sort: params?.sort,
    direction: params?.sort ? (params.direction ?? "asc") : undefined,
    filters: active.length ? JSON.stringify(Object.fromEntries(active)) : undefined,
  };
}

/** Current-user identity endpoint. */
export class IdentityApi {
  /** @param http - Shared HTTP client. */
  constructor(private readonly http: HttpClient) {}

  /**
   * `GET /me` — the signed-in user, including admin/approver flags.
   *
   * @param signal - Optional abort signal.
   * @returns The current user.
   * @throws {@link ApiError} On a non-2xx response.
   */
  me(signal?: AbortSignal): Promise<CurrentUser> {
    return this.http.get<CurrentUser>("/me", signal);
  }
}

/** Workspace directory search for users and groups (admin only). */
export class DirectoryApi {
  /** @param http - Shared HTTP client. */
  constructor(private readonly http: HttpClient) {}

  /**
   * `GET /directory/principals` — search users and/or groups by name substring.
   *
   * @param q - Search text (at least 2 characters).
   * @param kind - Optional `USER` or `GROUP` filter.
   * @param signal - Optional abort signal.
   * @returns Matching principals.
   */
  searchPrincipals(
    q: string,
    kind?: PrincipalKind,
    signal?: AbortSignal,
  ): Promise<DirectoryPrincipalList> {
    return this.http.get<DirectoryPrincipalList>(
      `/directory/principals${toQuery({
        q,
        kind,
        limit: "20",
      })}`,
      signal,
    );
  }
}

/** App deployment info endpoint. */
export class AppInfoApi {
  /** @param http - Shared HTTP client. */
  constructor(private readonly http: HttpClient) {}

  /**
   * `GET /app-info` — deployment and storage configuration (admin only).
   *
   * @param signal - Optional abort signal.
   * @returns The app info.
   * @throws {@link ApiError} On a non-2xx response (403 for non-admins).
   */
  get(signal?: AbortSignal): Promise<AppInfo> {
    return this.http.get<AppInfo>("/app-info", signal);
  }
}

/** App-wide runtime settings (admin only). */
export class AppSettingsApi {
  /** @param http - Shared HTTP client. */
  constructor(private readonly http: HttpClient) {}

  /**
   * `GET /app-settings` — app-wide runtime settings (admin only).
   *
   * @param signal - Optional abort signal.
   * @returns The stored settings, or defaults.
   */
  get(signal?: AbortSignal): Promise<AppSettings> {
    return this.http.get<AppSettings>("/app-settings", signal);
  }

  /**
   * `PUT /app-settings` — save app-wide runtime settings (admin only).
   *
   * @param body - Settings to store. Fields left out keep their stored values.
   * @returns The stored settings.
   */
  save(body: AppSettings): Promise<AppSettings> {
    return this.http.put<AppSettings>("/app-settings", body);
  }
}

/** Tag-driven data-access group dry-run (admin only). */
export class DataAccessApi {
  /** @param http - Shared HTTP client. */
  constructor(private readonly http: HttpClient) {}

  /**
   * `GET /data-access/settings` — current dry-run settings (admin only).
   *
   * @param signal - Optional abort signal.
   * @returns Settings plus the minimum allowed interval.
   */
  getSettings(signal?: AbortSignal): Promise<DataAccessSettingsView> {
    return this.http.get<DataAccessSettingsView>("/data-access/settings", signal);
  }

  /**
   * `PUT /data-access/settings` — persist dry-run settings (admin only).
   *
   * @param body - Settings to store. Apply mode is rejected until that phase ships.
   * @returns The stored settings view.
   */
  saveSettings(body: DataAccessSettings): Promise<DataAccessSettingsView> {
    return this.http.put<DataAccessSettingsView>("/data-access/settings", body);
  }

  /**
   * `GET /data-access/readiness` — Account Admin SP probes (admin only).
   *
   * @param signal - Optional abort signal.
   * @returns Per-check results and rolled-up ready flags.
   */
  readiness(signal?: AbortSignal): Promise<DataAccessReadiness> {
    return this.http.get<DataAccessReadiness>("/data-access/readiness", signal);
  }

  /**
   * `GET /data-access/analytics` — KPIs, daily activity, failures, and fingerprints (admin only).
   *
   * @param days - Window length in days (1..30).
   * @param signal - Optional abort signal.
   * @returns The analytics payload for the window.
   */
  analytics(days: number, signal?: AbortSignal): Promise<DataAccessAnalytics> {
    return this.http.get<DataAccessAnalytics>(`/data-access/analytics?days=${days}`, signal);
  }

  /**
   * `GET /data-access/analytics/runs` — one page of `data_access_runs_v` (Lakebase only).
   *
   * @param params - Optional mode filter and 1-based page.
   * @param signal - Optional abort signal.
   * @returns The page of run rows, or an unavailable page on other storage backends.
   */
  analyticsRuns(
    params?: { mode?: "dry_run" | "apply"; page?: number; pageSize?: number } & TableQueryParams,
    signal?: AbortSignal,
  ): Promise<DataAccessViewPage> {
    return this.http.get<DataAccessViewPage>(
      `/data-access/analytics/runs${toQuery({
        mode: params?.mode,
        page: params?.page != null ? String(params.page) : undefined,
        page_size: params?.pageSize != null ? String(params.pageSize) : undefined,
        ...tableQuery(params),
      })}`,
      signal,
    );
  }

  /**
   * `GET /data-access/analytics/grants` — one page of `data_access_run_grants_v` (Lakebase only).
   *
   * @param params - Optional mode and change filters and 1-based page.
   * @param signal - Optional abort signal.
   * @returns The page of planned grant changes, or an unavailable page on other backends.
   */
  analyticsGrants(
    params?: {
      mode?: "dry_run" | "apply";
      change?: "add" | "revoke";
      page?: number;
      pageSize?: number;
    } & TableQueryParams,
    signal?: AbortSignal,
  ): Promise<DataAccessViewPage> {
    return this.http.get<DataAccessViewPage>(
      `/data-access/analytics/grants${toQuery({
        mode: params?.mode,
        change: params?.change,
        page: params?.page != null ? String(params.page) : undefined,
        page_size: params?.pageSize != null ? String(params.pageSize) : undefined,
        ...tableQuery(params),
      })}`,
      signal,
    );
  }

  /**
   * `GET /data-access/runs` — paginated runs for the last 30 days (summaries only).
   *
   * @param params - Optional mode filter and page.
   * @param signal - Optional abort signal.
   * @returns Paginated run list.
   */
  listRuns(
    params?: { mode?: "dry_run" | "apply"; page?: number; pageSize?: number } & TableQueryParams,
    signal?: AbortSignal,
  ): Promise<DataAccessRunList> {
    return this.http.get<DataAccessRunList>(
      `/data-access/runs${toQuery({
        mode: params?.mode,
        page: params?.page != null ? String(params.page) : undefined,
        page_size: params?.pageSize != null ? String(params.pageSize) : undefined,
        ...tableQuery(params),
      })}`,
      signal,
    );
  }

  /**
   * `GET /data-access/runs/latest` — most recent run including its truncated plan.
   *
   * @param mode - Optional ``dry_run`` or ``apply`` filter.
   * @param signal - Optional abort signal.
   * @returns The latest matching run, or `null` when none exist.
   */
  latestRun(mode?: "dry_run" | "apply", signal?: AbortSignal): Promise<DataAccessRun | null> {
    return this.http.get<DataAccessRun | null>(
      `/data-access/runs/latest${toQuery({ mode })}`,
      signal,
    );
  }

  /**
   * `GET /data-access/runs/{runId}` — one stored run including its sampled plan.
   *
   * @param runId - Identifier from the history list.
   * @param signal - Optional abort signal.
   * @returns The run.
   */
  getRun(runId: string, signal?: AbortSignal): Promise<DataAccessRun> {
    return this.http.get<DataAccessRun>(`/data-access/runs/${encodeURIComponent(runId)}`, signal);
  }

  /**
   * `POST /data-access/runs` — run a sync now (`dry_run` or `apply`).
   *
   * @param mode - Plan only, or mutate groups / membership / grants.
   * @returns The finished run.
   */
  runNow(mode: "dry_run" | "apply" = "dry_run"): Promise<DataAccessRun> {
    return this.http.post<DataAccessRun>("/data-access/runs", { mode });
  }

  /**
   * `GET /data-access/pending` — outstanding sync work by kind, plus tag change counts.
   *
   * @param signal - Optional abort signal.
   * @returns Counts and when they were computed.
   */
  pendingSummary(signal?: AbortSignal): Promise<PendingSummary> {
    return this.http.get<PendingSummary>("/data-access/pending", signal);
  }

  /**
   * `GET /data-access/pending/items` — one page of outstanding items.
   *
   * @param params - Kind (or `expired`), status, search text, and page.
   * @param signal - Optional abort signal.
   * @returns The page and total.
   */
  pendingItems(
    params: {
      kind?: GapKind | "expired";
      status?: GapStatus;
      q?: string;
      page: number;
      pageSize: number;
    } & TableQueryParams,
    signal?: AbortSignal,
  ): Promise<GapItemPage> {
    return this.http.get<GapItemPage>(
      `/data-access/pending/items${toQuery({
        kind: params.kind,
        status: params.status,
        q: params.q || undefined,
        page: String(params.page),
        page_size: String(params.pageSize),
        ...tableQuery(params),
      })}`,
      signal,
    );
  }

  /**
   * `GET /data-access/tag-changes` — tables whose data-access tagging changed, newest first.
   *
   * @param params - Change kind, scope (`latest` sync or `all` retained), and page.
   * @param signal - Optional abort signal.
   * @returns The page and total.
   */
  tagChanges(
    params: {
      change?: TagChangeKind;
      scope: "latest" | "all";
      page: number;
      pageSize: number;
    } & TableQueryParams,
    signal?: AbortSignal,
  ): Promise<TagChangePage> {
    return this.http.get<TagChangePage>(
      `/data-access/tag-changes${toQuery({
        change: params.change,
        scope: params.scope,
        page: String(params.page),
        page_size: String(params.pageSize),
        ...tableQuery(params),
      })}`,
      signal,
    );
  }

  /**
   * `GET /data-access/access-status/me` — whether the signed-in user's data-access attributes work yet.
   *
   * @param signal - Optional abort signal.
   * @returns One status per data-access assignment.
   */
  myAccessStatus(signal?: AbortSignal): Promise<AccessStatusList> {
    return this.http.get<AccessStatusList>("/data-access/access-status/me", signal);
  }

  /**
   * `POST /data-access/access-status` — access status for up to 200 assignments (admin only).
   *
   * @param assignmentIds - Assignments to report on; non data-access ones are skipped.
   * @returns One status per data-access assignment.
   */
  accessStatus(assignmentIds: string[]): Promise<AccessStatusList> {
    return this.http.post<AccessStatusList>("/data-access/access-status", { assignmentIds });
  }
}

/** Attribute Explorer — holders and unlocked tables for a path. */
export class AttributeExplorerApi {
  /** @param http - Shared HTTP client. */
  constructor(private readonly http: HttpClient) {}

  /**
   * `POST /attribute-explorer/analyze` — reverse lookup for admins / path approvers.
   *
   * @param body - Attribute key and value.
   * @returns Holders, optional tables, and group metadata.
   */
  analyze(body: AnalyzeAttributeRequest): Promise<AttributeExplorerResult> {
    return this.http.post<AttributeExplorerResult>("/attribute-explorer/analyze", body);
  }

  /**
   * `POST /attribute-explorer/group-members` — inspect direct and nested members of a group.
   */
  groupMembers(body: GroupMembersRequest): Promise<GroupMembersResult> {
    return this.http.post<GroupMembersResult>("/attribute-explorer/group-members", body);
  }
}

/** Read-only access to Unity Catalog ABAC policies (admin only). */
export class PoliciesApi {
  /** @param http - Shared HTTP client. */
  constructor(private readonly http: HttpClient) {}

  /**
   * `GET /policies` — policies grouped into metastore and catalog buckets.
   *
   * @param params - Optional filters, sent as `scope`, `policy_type`, `catalog`, and `q`.
   * @param signal - Optional abort signal.
   * @returns The grouped policy list.
   * @throws {@link ApiError} On a non-2xx response.
   */
  list(params: PolicyListParams = {}, signal?: AbortSignal): Promise<PolicyListResponse> {
    return this.http.get<PolicyListResponse>(
      `/policies${toQuery({
        scope: params.scope,
        policy_type: params.policyType,
        catalog: params.catalog,
        q: params.q,
      })}`,
      signal,
    );
  }

  /**
   * `GET /policies/{policyId}` — one policy with its clauses and affected assets.
   *
   * @param policyId - Policy id.
   * @param signal - Optional abort signal.
   * @returns The policy detail.
   * @throws {@link ApiError} On a non-2xx response (404 if not found).
   */
  get(policyId: string, signal?: AbortSignal): Promise<PolicyDetail> {
    return this.http.get<PolicyDetail>(`/policies/${encodeURIComponent(policyId)}`, signal);
  }
}

/**
 * Identity attributes, assignments, category approvers, access requests, and renewals
 * (all routes under `/identity`).
 */
export class IdentityAttributesApi {
  /** @param http - Shared HTTP client. */
  constructor(private readonly http: HttpClient) {}

  /**
   * `GET /identity/governed-tags?q=&limit=100` — governed tags available to back attribute definitions.
   *
   * @param q - Optional search text.
   * @param signal - Optional abort signal.
   * @returns Up to 100 governed tags.
   * @throws {@link ApiError} On a non-2xx response.
   */
  listGovernedTags(q?: string, signal?: AbortSignal): Promise<GovernedTagList> {
    return this.http.get<GovernedTagList>(`/identity/governed-tags${toQuery({ q, limit: "100" })}`, signal);
  }

  /**
   * `GET /identity/definitions` — all attribute definitions.
   *
   * @param signal - Optional abort signal.
   * @returns The definitions.
   * @throws {@link ApiError} On a non-2xx response.
   */
  listDefinitions(signal?: AbortSignal): Promise<AttributeDefinitionList> {
    return this.http.get<AttributeDefinitionList>("/identity/definitions", signal);
  }

  /**
   * `PUT /identity/definitions` — create or replace an attribute definition (admin only).
   *
   * @param body - Definition to save.
   * @returns The saved definition.
   * @throws {@link ApiError} On a non-2xx response (422 on validation errors).
   */
  upsertDefinition(body: UpsertAttributeDefinitionRequest): Promise<AttributeDefinition> {
    return this.http.put<AttributeDefinition>("/identity/definitions", body);
  }

  /**
   * `DELETE /identity/definitions/{key}` — delete an attribute definition (admin only).
   *
   * @param key - Attribute key.
   * @returns Resolves when deleted (HTTP 204).
   * @throws {@link ApiError} On a non-2xx response.
   */
  deleteDefinition(key: string): Promise<void> {
    return this.http.delete<void>(`/identity/definitions/${encodeURIComponent(key)}`);
  }

  /**
   * `GET /identity/grantable-attributes` — attribute keys the caller may grant.
   *
   * App admins get every definition. Path approvers get keys (and category paths) they cover.
   *
   * @param signal - Optional abort signal.
   * @returns Grantable attribute keys.
   * @throws {@link ApiError} On a non-2xx response.
   */
  listGrantableAttributes(signal?: AbortSignal): Promise<GrantableAttributeList> {
    return this.http.get<GrantableAttributeList>("/identity/grantable-attributes", signal);
  }

  /**
   * `GET /identity/assignments` — assignments across principals (admins and path approvers).
   *
   * Approvers only receive assignments for paths they can decide.
   *
   * @param params - Optional filters, sent as `principal_name`, `principal_type`, `attribute_key`, and
   *   `include_inactive=true` when requested.
   * @param signal - Optional abort signal.
   * @returns Matching assignments.
   * @throws {@link ApiError} On a non-2xx response.
   */
  listAssignments(params: AssignmentListParams = {}, signal?: AbortSignal): Promise<AttributeAssignmentList> {
    return this.http.get<AttributeAssignmentList>(
      `/identity/assignments${toQuery({
        principal_name: params.principalName,
        principal_search: params.principalSearch,
        principal_type: params.principalType,
        attribute_key: params.attributeKey,
        include_inactive: params.includeInactive ? "true" : undefined,
      })}`,
      signal,
    );
  }

  /**
   * `GET /identity/assignments/me` — the signed-in user's assignments.
   *
   * @param signal - Optional abort signal.
   * @returns The caller's assignments.
   * @throws {@link ApiError} On a non-2xx response.
   */
  myAssignments(signal?: AbortSignal): Promise<AttributeAssignmentList> {
    return this.http.get<AttributeAssignmentList>("/identity/assignments/me", signal);
  }

  /**
   * `GET /identity/my-access` — groups and effective attributes for the signed-in user.
   *
   * @param signal - Optional abort signal.
   * @returns Snapshot of groups, attributes, and summary counts.
   * @throws {@link ApiError} On a non-2xx response.
   */
  myAccess(signal?: AbortSignal): Promise<MyAccessSnapshot> {
    return this.http.get<MyAccessSnapshot>("/identity/my-access", signal);
  }

  /**
   * `POST /identity/my-access/resources` — tables/columns for one held attribute.
   *
   * @param body - Attribute key and value the caller holds.
   * @returns Affected resources for that path.
   * @throws {@link ApiError} On a non-2xx response.
   */
  myAccessResources(body: MyAccessResourcesRequest): Promise<MyAccessResources> {
    return this.http.post<MyAccessResources>("/identity/my-access/resources", body);
  }

  /**
   * `POST /identity/assignments` — grant an attribute value to a principal.
   *
   * App admins may assign any defined value. Path approvers may only assign values they can decide.
   *
   * @param body - Assignment to create.
   * @returns The created assignment.
   * @throws {@link ApiError} On a non-2xx response.
   */
  assign(body: AssignAttributeRequest): Promise<IdentityAttributeAssignment> {
    return this.http.post<IdentityAttributeAssignment>("/identity/assignments", body);
  }

  /**
   * `POST /identity/assignments/bulk` — grant many principals × many attribute values.
   *
   * Justification and expiry are shared. Each grant is still created and audited individually.
   *
   * @param body - Principals, attribute rows, and shared justification/expiry.
   * @returns Succeeded, skipped, and failed items.
   * @throws {@link ApiError} On a non-2xx response.
   */
  bulkAssign(body: BulkAssignRequest): Promise<BulkAssignResult> {
    return this.http.post<BulkAssignResult>("/identity/assignments/bulk", body);
  }

  /**
   * `POST /identity/assignments/{assignmentId}/revoke` — revoke an assignment.
   *
   * App admins may revoke any assignment. Approvers may revoke assignments for paths they
   * can decide (same scope as Attribute Explorer).
   *
   * @param assignmentId - Assignment id.
   * @returns The assignment with `revokedAt`/`revokedBy` set.
   * @throws {@link ApiError} On a non-2xx response.
   */
  revoke(assignmentId: string): Promise<IdentityAttributeAssignment> {
    return this.http.post<IdentityAttributeAssignment>(
      `/identity/assignments/${encodeURIComponent(assignmentId)}/revoke`,
    );
  }

  /**
   * `GET /identity/category-approvers` — category approvers (admin only).
   *
   * @param categoryPath - Optional filter, sent as `category_path`.
   * @param signal - Optional abort signal.
   * @returns The approvers.
   * @throws {@link ApiError} On a non-2xx response.
   */
  listCategoryApprovers(
    categoryPath?: string,
    signal?: AbortSignal,
    attributeKey?: string,
  ): Promise<CategoryApproverList> {
    return this.http.get<CategoryApproverList>(
      `/identity/category-approvers${toQuery({
        category_path: categoryPath,
        attribute_key: attributeKey,
      })}`,
      signal,
    );
  }

  /**
   * `PUT /identity/category-approvers` — add an approver for a category path (admin only).
   *
   * @param body - Approver to save.
   * @returns The saved approver.
   * @throws {@link ApiError} On a non-2xx response.
   */
  upsertCategoryApprover(body: UpsertCategoryApproverRequest): Promise<CategoryApproverList> {
    return this.http.put<CategoryApproverList>("/identity/category-approvers", body);
  }

  /**
   * `DELETE /identity/category-approvers/{approverId}` — remove a category approver (admin only).
   *
   * @param approverId - Approver id.
   * @returns Resolves when deleted (HTTP 204).
   * @throws {@link ApiError} On a non-2xx response.
   */
  deleteCategoryApprover(approverId: string): Promise<void> {
    return this.http.delete<void>(`/identity/category-approvers/${encodeURIComponent(approverId)}`);
  }

  /**
   * `POST /identity/access-requests` — submit an access request as the signed-in user.
   *
   * @param body - Requested attribute value, expiry, and justification.
   * @returns The created request (status `PENDING`) with routing and approvers.
   * @throws {@link ApiError} On a non-2xx response.
   */
  createAccessRequest(body: CreateAccessRequestBody): Promise<AccessRequest> {
    return this.http.post<AccessRequest>("/identity/access-requests", body);
  }

  /**
   * `GET /identity/access-requests/mine` — the signed-in user's own requests.
   *
   * @param signal - Optional abort signal.
   * @returns The caller's requests.
   * @throws {@link ApiError} On a non-2xx response.
   */
  myAccessRequests(signal?: AbortSignal): Promise<AccessRequestList> {
    return this.http.get<AccessRequestList>("/identity/access-requests/mine", signal);
  }

  /**
   * `POST /identity/access-requests/{requestId}/cancel` — cancel one of the caller's pending requests.
   *
   * @param requestId - Request id.
   * @returns The request with status `CANCELLED`.
   * @throws {@link ApiError} On a non-2xx response.
   */
  cancelAccessRequest(requestId: string): Promise<AccessRequest> {
    return this.http.post<AccessRequest>(
      `/identity/access-requests/${encodeURIComponent(requestId)}/cancel`,
    );
  }

  /**
   * `GET /identity/approvals` — pending requests and due renewals the caller may decide.
   *
   * @param signal - Optional abort signal.
   * @returns The caller's approval inbox.
   * @throws {@link ApiError} On a non-2xx response.
   */
  approvalsInbox(signal?: AbortSignal): Promise<ApprovalInbox> {
    return this.http.get<ApprovalInbox>("/identity/approvals", signal);
  }

  /**
   * `POST /identity/access-requests/{requestId}/approve` — approve a request, granting the attribute.
   *
   * @param requestId - Request id.
   * @param body - Optional expiry override and note.
   * @returns The request with status `APPROVED`.
   * @throws {@link ApiError} On a non-2xx response (403 if the caller cannot decide it).
   */
  approveAccessRequest(requestId: string, body: DecideAccessRequestBody = {}): Promise<AccessRequest> {
    return this.http.post<AccessRequest>(
      `/identity/access-requests/${encodeURIComponent(requestId)}/approve`,
      body,
    );
  }

  /**
   * `POST /identity/access-requests/{requestId}/deny` — deny a request.
   *
   * @param requestId - Request id.
   * @param body - Optional note (`expiresAt` is ignored for denials).
   * @returns The request with status `DENIED`.
   * @throws {@link ApiError} On a non-2xx response (403 if the caller cannot decide it).
   */
  denyAccessRequest(requestId: string, body: DecideAccessRequestBody = {}): Promise<AccessRequest> {
    return this.http.post<AccessRequest>(
      `/identity/access-requests/${encodeURIComponent(requestId)}/deny`,
      body,
    );
  }

  /**
   * `POST /identity/renewals/{assignmentId}/approve` — extend an active sensitivity assignment
   * that is within its renewal window.
   *
   * @param assignmentId - Assignment id.
   * @param body - Optional new expiry (defaults to the current expiry) and note.
   * @returns The assignment with its updated `expiresAt`.
   * @throws {@link ApiError} On a non-2xx response.
   */
  approveRenewal(
    assignmentId: string,
    body: DecideAccessRequestBody = {},
  ): Promise<IdentityAttributeAssignment> {
    return this.http.post<IdentityAttributeAssignment>(
      `/identity/renewals/${encodeURIComponent(assignmentId)}/approve`,
      body,
    );
  }

  /**
   * `POST /identity/renewals/{assignmentId}/dismiss` — hide a renewal from the inbox without
   * changing the assignment, which still expires as scheduled.
   *
   * @param assignmentId - Assignment id.
   * @returns Resolves when dismissed (HTTP 204).
   * @throws {@link ApiError} On a non-2xx response.
   */
  dismissRenewal(assignmentId: string): Promise<void> {
    return this.http.post<void>(`/identity/renewals/${encodeURIComponent(assignmentId)}/dismiss`);
  }

  /**
   * `POST /identity/renewals/subscriptions/{subscriptionId}/approve` — extend an expiring
   * subscription from the approvals inbox.
   */
  approveSubscriptionRenewal(
    subscriptionId: string,
    body: DecideAccessRequestBody = {},
  ): Promise<Subscription> {
    return this.http.post<Subscription>(
      `/identity/renewals/subscriptions/${encodeURIComponent(subscriptionId)}/approve`,
      body,
    );
  }

  /**
   * `POST /identity/renewals/subscriptions/{subscriptionId}/dismiss` — hide a subscription
   * renewal reminder from the inbox for its current expiry.
   */
  dismissSubscriptionRenewal(subscriptionId: string): Promise<void> {
    return this.http.post<void>(
      `/identity/renewals/subscriptions/${encodeURIComponent(subscriptionId)}/dismiss`,
    );
  }
}

/** Row-filter dimensions, the row-filter policy pack, and column attachments (routes under `/row-filters`). */
export class RowFiltersApi {
  /** @param http - Shared HTTP client. */
  constructor(private readonly http: HttpClient) {}

  /**
   * `GET /row-filters/dimensions` — all row-filter dimensions.
   *
   * @param signal - Optional abort signal.
   * @returns The dimensions.
   * @throws {@link ApiError} On a non-2xx response.
   */
  listDimensions(signal?: AbortSignal): Promise<RowFilterDimensionList> {
    return this.http.get<RowFilterDimensionList>("/row-filters/dimensions", signal);
  }

  /**
   * `PUT /row-filters/dimensions` — create or replace a dimension (admin only).
   *
   * @param body - Dimension to save.
   * @returns The saved dimension.
   * @throws {@link ApiError} On a non-2xx response.
   */
  upsertDimension(body: UpsertRowFilterDimensionRequest): Promise<RowFilterDimension> {
    return this.http.put<RowFilterDimension>("/row-filters/dimensions", body);
  }

  /**
   * `DELETE /row-filters/dimensions/{key}` — delete a dimension (admin only).
   *
   * @param key - Dimension key.
   * @returns Resolves when deleted (HTTP 204).
   * @throws {@link ApiError} On a non-2xx response.
   */
  deleteDimension(key: string): Promise<void> {
    return this.http.delete<void>(`/row-filters/dimensions/${encodeURIComponent(key)}`);
  }

  /**
   * `POST /row-filters/dimensions/{key}/refresh` — re-run a SQL-backed dimension's seed query (admin only).
   *
   * @param key - Dimension key.
   * @returns The dimension with refreshed values.
   * @throws {@link ApiError} On a non-2xx response.
   */
  refreshDimension(key: string): Promise<RowFilterDimension> {
    return this.http.post<RowFilterDimension>(`/row-filters/dimensions/${encodeURIComponent(key)}/refresh`);
  }

  /**
   * `POST /row-filters/seed-preview` — dry-run a seed query without saving (admin only).
   *
   * @param valueSql - SQL returning candidate dimension values.
   * @returns The values the query would produce.
   * @throws {@link ApiError} On a non-2xx response (e.g. invalid SQL).
   */
  previewSeed(valueSql: string): Promise<SeedPreview> {
    return this.http.post<SeedPreview>("/row-filters/seed-preview", { valueSql });
  }

  /**
   * `GET /row-filters/pack` — sync status of the row-filter tag, UDF, and policy (admin only).
   *
   * @param signal - Optional abort signal.
   * @returns The pack status.
   * @throws {@link ApiError} On a non-2xx response.
   */
  packStatus(signal?: AbortSignal): Promise<RowFilterPackStatus> {
    return this.http.get<RowFilterPackStatus>("/row-filters/pack", signal);
  }

  /**
   * `POST /row-filters/pack/ensure` — make the tag values, UDF, and metastore policy match the
   * current dimensions (admin only).
   *
   * @returns The pack status after reconciliation.
   * @throws {@link ApiError} On a non-2xx response.
   */
  ensurePack(): Promise<RowFilterPackStatus> {
    return this.http.post<RowFilterPackStatus>("/row-filters/pack/ensure");
  }

  /**
   * `GET /row-filters/attachments` — columns tagged with a row-filter dimension (admin only).
   *
   * @param signal - Optional abort signal.
   * @returns The attachments.
   * @throws {@link ApiError} On a non-2xx response.
   */
  listAttachments(signal?: AbortSignal): Promise<RowFilterAttachmentList> {
    return this.http.get<RowFilterAttachmentList>("/row-filters/attachments", signal);
  }

  /**
   * `POST /row-filters/attachments` — tag a column with a dimension so its rows are filtered (admin only).
   *
   * @param body - Table, column, and dimension.
   * @returns The created attachment.
   * @throws {@link ApiError} On a non-2xx response.
   */
  attach(body: AttachRowFilterRequest): Promise<RowFilterAttachment> {
    return this.http.post<RowFilterAttachment>("/row-filters/attachments", body);
  }

  /**
   * `DELETE /row-filters/attachments?table_full_name=&column_name=` — remove a column's row-filter tag (admin only).
   *
   * @param tableFullName - `catalog.schema.table`.
   * @param columnName - Column name.
   * @returns Resolves when removed (HTTP 204).
   * @throws {@link ApiError} On a non-2xx response.
   */
  detach(tableFullName: string, columnName: string): Promise<void> {
    return this.http.delete<void>(
      `/row-filters/attachments${toQuery({ table_full_name: tableFullName, column_name: columnName })}`,
    );
  }
}

/** Mask rules, the mask policy pack, and custom-handler authoring (admin-only routes under `/mask-rules`). */
export class MaskRulesApi {
  /** @param http - Shared HTTP client. */
  constructor(private readonly http: HttpClient) {}

  /**
   * `GET /mask-rules` — all mask rules.
   *
   * @param signal - Optional abort signal.
   * @returns The rules.
   * @throws {@link ApiError} On a non-2xx response.
   */
  list(signal?: AbortSignal): Promise<MaskRuleList> {
    return this.http.get<MaskRuleList>("/mask-rules", signal);
  }

  /**
   * `PUT /mask-rules` — create or replace a mask rule.
   *
   * @param body - Rule to save; custom rules need a validation token.
   * @returns The saved rule.
   * @throws {@link ApiError} On a non-2xx response.
   */
  upsert(body: UpsertMaskRuleRequest): Promise<MaskRuleDefinition> {
    return this.http.put<MaskRuleDefinition>("/mask-rules", body);
  }

  /**
   * `DELETE /mask-rules/{ruleKey}` — delete a mask rule.
   *
   * @param ruleKey - Rule key.
   * @returns Resolves when deleted (HTTP 204).
   * @throws {@link ApiError} On a non-2xx response.
   */
  delete(ruleKey: string): Promise<void> {
    return this.http.delete<void>(`/mask-rules/${encodeURIComponent(ruleKey)}`);
  }

  /**
   * `POST /mask-rules/seed` — add any missing default builtin rules (and the joinable salt) without
   * overwriting existing rules.
   *
   * @returns All rules after seeding.
   * @throws {@link ApiError} On a non-2xx response.
   */
  seed(): Promise<MaskRuleList> {
    return this.http.post<MaskRuleList>("/mask-rules/seed");
  }

  /**
   * `GET /mask-rules/pack` — sync status of the mask salt, tag, UDF, and policy, plus the rules.
   *
   * @param signal - Optional abort signal.
   * @returns The pack status.
   * @throws {@link ApiError} On a non-2xx response.
   */
  packStatus(signal?: AbortSignal): Promise<MaskRulePackStatus> {
    return this.http.get<MaskRulePackStatus>("/mask-rules/pack", signal);
  }

  /**
   * `POST /mask-rules/pack/ensure` — seed defaults if empty, ensure the salt and tag values, sync the
   * UC registry, and recreate the mask UDF and policy.
   *
   * @returns The pack status after reconciliation.
   * @throws {@link ApiError} On a non-2xx response.
   */
  ensurePack(): Promise<MaskRulePackStatus> {
    return this.http.post<MaskRulePackStatus>("/mask-rules/pack/ensure");
  }

  /**
   * `POST /mask-rules/sync-uc` — replace the Unity Catalog registry tables from primary storage.
   *
   * @returns Row counts written, keyed by table.
   * @throws {@link ApiError} On a non-2xx response.
   */
  syncUc(): Promise<Record<string, number>> {
    return this.http.post<Record<string, number>>("/mask-rules/sync-uc");
  }

  /**
   * `POST /mask-rules/salt/rotate` — generate a new salt for the `joinable` handler.
   *
   * @remarks
   * Rotating changes every `joinable` masked output, so previously captured masked values no longer match.
   *
   * @returns The masking config status after rotation.
   * @throws {@link ApiError} On a non-2xx response.
   */
  rotateSalt(): Promise<MaskingConfigStatus> {
    return this.http.post<MaskingConfigStatus>("/mask-rules/salt/rotate");
  }

  /**
   * `POST /mask-rules/handlers/draft` — ask the configured LLM serving endpoint to draft a custom mask expression.
   *
   * @param body - Prompt, plus optional current expression and validation errors to fix.
   * @returns The drafted expression, explanation, and sample inputs.
   * @throws {@link ApiError} On a non-2xx response (e.g. LLM endpoint not configured or failed).
   */
  draftHandler(body: MaskHandlerDraftRequest): Promise<MaskHandlerDraft> {
    return this.http.post<MaskHandlerDraft>("/mask-rules/handlers/draft", body);
  }

  /**
   * `POST /mask-rules/handlers/validate` — evaluate a custom expression against sample inputs on the SQL warehouse.
   *
   * @param body - Expression and optional sample inputs.
   * @returns Per-sample results, and a validation token when every sample succeeded.
   * @throws {@link ApiError} On a non-2xx response.
   */
  validateHandler(body: MaskHandlerValidateRequest): Promise<MaskHandlerValidateResult> {
    return this.http.post<MaskHandlerValidateResult>("/mask-rules/handlers/validate", body);
  }
}

/** Access Explorer: table search, catalog tree, and per-user table access analysis (routes under `/access-explorer`). */
export class AccessExplorerApi {
  /** @param http - Shared HTTP client. */
  constructor(private readonly http: HttpClient) {}

  /**
   * `GET /access-explorer/search?q=&limit=` — tables whose full name contains `q`.
   *
   * @param q - Search text (the backend requires at least 2 characters).
   * @param limit - Maximum number of results. Defaults to 40.
   * @param signal - Optional abort signal.
   * @returns Matching tables.
   * @throws {@link ApiError} On a non-2xx response.
   */
  search(q: string, limit = 40, signal?: AbortSignal): Promise<TableSearchResult> {
    return this.http.get<TableSearchResult>(
      `/access-explorer/search${toQuery({ q, limit: String(limit) })}`,
      signal,
    );
  }

  /**
   * `POST /access-explorer/analyze` — explain how masks and row filters apply to the caller for one table.
   *
   * @param body - Table to analyze.
   * @returns Column, row-filter, and suggested-attribute insights.
   * @throws {@link ApiError} On a non-2xx response.
   */
  analyze(body: AnalyzeTableRequest): Promise<TableAccessInsight> {
    return this.http.post<TableAccessInsight>("/access-explorer/analyze", body);
  }

  /**
   * `GET /access-explorer/tree/catalogs` — catalogs for the browse tree.
   *
   * @param signal - Optional abort signal.
   * @returns The catalogs.
   * @throws {@link ApiError} On a non-2xx response.
   */
  catalogs(signal?: AbortSignal): Promise<TreeCatalogList> {
    return this.http.get<TreeCatalogList>("/access-explorer/tree/catalogs", signal);
  }

  /**
   * `GET /access-explorer/tree/schemas?catalog=` — schemas in a catalog.
   *
   * @param catalog - Catalog name.
   * @param signal - Optional abort signal.
   * @returns The schemas.
   * @throws {@link ApiError} On a non-2xx response.
   */
  schemas(catalog: string, signal?: AbortSignal): Promise<TreeSchemaList> {
    return this.http.get<TreeSchemaList>(
      `/access-explorer/tree/schemas${toQuery({ catalog })}`,
      signal,
    );
  }

  /**
   * `GET /access-explorer/tree/tables?catalog=&schema=` — tables in a schema.
   *
   * @param catalog - Catalog name.
   * @param schema - Schema name.
   * @param signal - Optional abort signal.
   * @returns The tables.
   * @throws {@link ApiError} On a non-2xx response.
   */
  tables(catalog: string, schema: string, signal?: AbortSignal): Promise<TreeTableList> {
    return this.http.get<TreeTableList>(
      `/access-explorer/tree/tables${toQuery({ catalog, schema })}`,
      signal,
    );
  }
}

/** In-app help content. */
export class HelpApi {
  /** @param http - Shared HTTP client. */
  constructor(private readonly http: HttpClient) {}

  /**
   * `GET /help/flows` — the mask and row-filter developer guide.
   *
   * @param signal - Optional abort signal.
   * @returns The guide as raw Markdown.
   * @throws {@link ApiError} On a non-2xx response (404 if the document is missing).
   */
  flows(signal?: AbortSignal): Promise<string> {
    return this.http.getText("/help/flows", signal);
  }

  /**
   * `GET /help/docs` — the developer guides shown as Help tabs.
   *
   * @param signal - Optional abort signal.
   * @returns Guides in display order.
   */
  docs(signal?: AbortSignal): Promise<HelpDocList> {
    return this.http.get<HelpDocList>("/help/docs", signal);
  }

  /**
   * `GET /help/docs/{slug}` — one developer guide.
   *
   * @param slug - Guide key from {@link HelpApi.docs}.
   * @param signal - Optional abort signal.
   * @returns The guide as raw Markdown.
   * @throws {@link ApiError} On a non-2xx response (404 for an unknown slug).
   */
  doc(slug: string, signal?: AbortSignal): Promise<string> {
    return this.http.getText(`/help/docs/${encodeURIComponent(slug)}`, signal);
  }

  /**
   * `GET /help/api-reference` — every backend endpoint from the live route table.
   *
   * @param signal - Optional abort signal.
   * @returns Endpoints in registration order.
   */
  apiReference(signal?: AbortSignal): Promise<ApiReference> {
    return this.http.get<ApiReference>("/help/api-reference", signal);
  }
}

/** Global ABAC policy exceptions (admin-only routes under `/policy-exceptions`). */
export class PolicyExceptionsApi {
  /** @param http - Shared HTTP client. */
  constructor(private readonly http: HttpClient) {}

  /**
   * `GET /policy-exceptions` — built-in system exceptions plus configured ones.
   *
   * @param signal - Optional abort signal.
   * @returns The exceptions.
   * @throws {@link ApiError} On a non-2xx response.
   */
  list(signal?: AbortSignal): Promise<PolicyExceptionList> {
    return this.http.get<PolicyExceptionList>("/policy-exceptions", signal);
  }

  /**
   * `PUT /policy-exceptions` — add or update an exception.
   *
   * @remarks
   * The backend rebuilds the mask and row-filter packs after saving, so the change takes effect immediately.
   *
   * @param body - Exception to save.
   * @returns The saved exception.
   * @throws {@link ApiError} On a non-2xx response (e.g. the principal is already a system exception).
   */
  upsert(body: UpsertPolicyExceptionRequest): Promise<PolicyException> {
    return this.http.put<PolicyException>("/policy-exceptions", body);
  }

  /**
   * `DELETE /policy-exceptions/{exceptionId}` — remove a configured exception and rebuild the packs.
   *
   * @remarks
   * The backend responds with `{ ok: true }`; the body is not used. System exceptions cannot be deleted.
   *
   * @param exceptionId - Exception id.
   * @returns Resolves when deleted.
   * @throws {@link ApiError} On a non-2xx response.
   */
  delete(exceptionId: string): Promise<void> {
    return this.http.delete<void>(`/policy-exceptions/${encodeURIComponent(exceptionId)}`);
  }

  /**
   * `POST /policy-exceptions/apply` — rebuild the mask and row-filter packs so their `EXCEPT` lists
   * match the current exceptions.
   *
   * @returns The applied principal list and which packs were synced.
   * @throws {@link ApiError} On a non-2xx response.
   */
  apply(): Promise<ApplyPolicyExceptionsResult> {
    return this.http.post<ApplyPolicyExceptionsResult>("/policy-exceptions/apply");
  }
}

/** Time-boxed access subscriptions (`/api/subscriptions`, admins and approvers). */
export class SubscriptionsApi {
  /** @param http - Shared HTTP client. */
  constructor(private readonly http: HttpClient) {}

  /** `GET /subscriptions/options` — wizard choices for the signed-in user. */
  options(signal?: AbortSignal): Promise<SubscriptionOptions> {
    return this.http.get<SubscriptionOptions>("/subscriptions/options", signal);
  }

  /** `GET /subscriptions/catalog` — self-service catalog of requestable subscriptions. */
  catalog(signal?: AbortSignal): Promise<SubscriptionCatalogList> {
    return this.http.get<SubscriptionCatalogList>("/subscriptions/catalog", signal);
  }

  /** `POST /subscriptions/catalog/{id}/request` — apply to join a requestable subscription. */
  requestJoin(subscriptionId: string, justification: string): Promise<AccessRequest> {
    return this.http.post<AccessRequest>(
      `/subscriptions/catalog/${encodeURIComponent(subscriptionId)}/request`,
      { justification },
    );
  }

  /** `GET /subscriptions` — all for admins, own for approvers. */
  list(signal?: AbortSignal): Promise<SubscriptionList> {
    return this.http.get<SubscriptionList>("/subscriptions", signal);
  }

  /** `GET /subscriptions/{id}`. */
  get(subscriptionId: string, signal?: AbortSignal): Promise<Subscription> {
    return this.http.get<Subscription>(`/subscriptions/${encodeURIComponent(subscriptionId)}`, signal);
  }

  /** `POST /subscriptions/preview` — objects and grants a draft reaches now. */
  preview(body: SubscriptionDraft): Promise<SubscriptionPreview> {
    return this.http.post<SubscriptionPreview>("/subscriptions/preview", body);
  }

  /** `GET /subscriptions/browse` — object names for the picker. */
  browse(kind: SecurableKind, parent: string | null, signal?: AbortSignal): Promise<{ items: BrowseItem[] }> {
    return this.http.get<{ items: BrowseItem[] }>(
      `/subscriptions/browse${toQuery({ kind, parent: parent ?? undefined })}`,
      signal,
    );
  }

  /** `POST /subscriptions` — create (admins' apply at once). */
  create(body: SubscriptionDraft): Promise<Subscription> {
    return this.http.post<Subscription>("/subscriptions", body);
  }

  /** `PUT /subscriptions/{id}` — edit. */
  update(subscriptionId: string, body: SubscriptionDraft): Promise<Subscription> {
    return this.http.put<Subscription>(`/subscriptions/${encodeURIComponent(subscriptionId)}`, body);
  }

  /** `POST /subscriptions/{id}/decision` — approve or deny (admins). */
  decide(subscriptionId: string, approve: boolean, note?: string): Promise<Subscription> {
    return this.http.post<Subscription>(`/subscriptions/${encodeURIComponent(subscriptionId)}/decision`, {
      approve,
      note: note ?? null,
    });
  }

  /** `POST /subscriptions/{id}/extend` — move the end time. */
  extend(subscriptionId: string, expiresAt: string): Promise<Subscription> {
    return this.http.post<Subscription>(`/subscriptions/${encodeURIComponent(subscriptionId)}/extend`, {
      expiresAt,
    });
  }

  /** `POST /subscriptions/{id}/revoke` — end now and strip access. */
  revoke(subscriptionId: string): Promise<Subscription> {
    return this.http.post<Subscription>(`/subscriptions/${encodeURIComponent(subscriptionId)}/revoke`);
  }

  /** `POST /subscriptions/{id}/reactivate` — re-enable a revoked subscription. */
  reactivate(subscriptionId: string): Promise<Subscription> {
    return this.http.post<Subscription>(`/subscriptions/${encodeURIComponent(subscriptionId)}/reactivate`);
  }

  /** `POST /subscriptions/{id}/sync` — reconcile now. */
  sync(subscriptionId: string): Promise<SubscriptionSyncState> {
    return this.http.post<SubscriptionSyncState>(`/subscriptions/${encodeURIComponent(subscriptionId)}/sync`);
  }

  /** `DELETE /subscriptions/{id}` — delete one that no longer holds access (admins). */
  delete(subscriptionId: string): Promise<void> {
    return this.http.delete<void>(`/subscriptions/${encodeURIComponent(subscriptionId)}`);
  }
}

/** The full set of API services exposed to components via `useApi()`. */
/** Recovery export preview and Git target settings (`/api/recovery`, admin only). */
export class RecoveryApi {
  /** @param http - Shared HTTP client. */
  constructor(private readonly http: HttpClient) {}

  /**
   * `GET /recovery/settings` — saved Git target settings, or defaults.
   *
   * @param signal - Optional abort signal.
   * @returns The settings (never includes the token).
   */
  getSettings(signal?: AbortSignal): Promise<RecoveryGitSettings> {
    return this.http.get<RecoveryGitSettings>("/recovery/settings", signal);
  }

  /**
   * `PUT /recovery/settings` — save the Git target settings.
   *
   * @param body - Settings to store.
   * @returns The settings as stored.
   */
  saveSettings(body: RecoveryGitSettings): Promise<RecoveryGitSettings> {
    return this.http.put<RecoveryGitSettings>("/recovery/settings", body);
  }

  /**
   * `POST /recovery/export/preview` — build the export files without writing to Git.
   *
   * @returns The files, target, and warnings for this snapshot.
   */
  previewExport(): Promise<RecoveryPreview> {
    return this.http.post<RecoveryPreview>("/recovery/export/preview", {});
  }

  /**
   * `POST /recovery/export/push` — commit the export to the saved repository and branch.
   *
   * @returns The commit reference and whether a new commit was pushed.
   */
  pushExport(): Promise<RecoveryPushResult> {
    return this.http.post<RecoveryPushResult>("/recovery/export/push", {});
  }

  /**
   * `POST /recovery/import` — fetch the snapshot from Git without writing app state.
   *
   * @returns Parsed files, occupancy warning, and follow-up notes.
   */
  importFromGit(): Promise<RecoveryImportPreview> {
    return this.http.post<RecoveryImportPreview>("/recovery/import", {});
  }

  /**
   * `POST /recovery/recover` — pull again and upsert the snapshot into app storage.
   *
   * @param body - Must set `confirm` to true.
   * @returns Counts written per section.
   */
  recover(body: RecoveryApplyRequest): Promise<RecoveryApplyResult> {
    return this.http.post<RecoveryApplyResult>("/recovery/recover", body);
  }
}

/** Health monitor: request latency, slow requests, and current resource sizing (admin only). */
export class PerformanceApi {
  /** @param http - Shared HTTP client. */
  constructor(private readonly http: HttpClient) {}

  /**
   * `GET /performance/summary` — KPIs, per-activity stats, hourly roll-up, and recommendations.
   *
   * @param hours - Window length in hours (1..336).
   * @param signal - Optional abort signal.
   */
  summary(hours: number, signal?: AbortSignal): Promise<PerformanceSummary> {
    return this.http.get<PerformanceSummary>(`/performance/summary?hours=${hours}`, signal);
  }

  /**
   * `GET /performance/slow-requests` — one page of slower-than-expected requests, newest first.
   *
   * @param params - Window in hours and 1-based page.
   * @param signal - Optional abort signal.
   */
  slowRequests(
    params: { hours: number; page: number; pageSize: number } & TableQueryParams,
    signal?: AbortSignal,
  ): Promise<PerformanceSlowRequestPage> {
    return this.http.get<PerformanceSlowRequestPage>(
      `/performance/slow-requests${toQuery({
        hours: String(params.hours),
        page: String(params.page),
        page_size: String(params.pageSize),
        ...tableQuery(params),
      })}`,
      signal,
    );
  }

  /**
   * `GET /performance/capacity` — current app, Lakebase, and warehouse sizing.
   *
   * @param signal - Optional abort signal.
   */
  capacity(signal?: AbortSignal): Promise<PerformanceCapacity> {
    return this.http.get<PerformanceCapacity>("/performance/capacity", signal);
  }

  /**
   * `GET /performance/app-cost` — daily app compute, and warehouse and job cost per sync.
   *
   * @param days - Window length in UTC days (1–30).
   * @param signal - Optional abort signal.
   */
  appCost(days: number, signal?: AbortSignal): Promise<AppCostReport> {
    return this.http.get<AppCostReport>(`/performance/app-cost?days=${days}`, signal);
  }

  /**
   * `GET /performance/requests` — every user's requests, newest first, with success/failure counts.
   *
   * @param params - Window in hours, status filter, 1-based page, page size, and table query.
   * @param signal - Optional abort signal.
   */
  requests(
    params: { hours: number; status: RequestStatusFilter; page: number; pageSize: number } & TableQueryParams,
    signal?: AbortSignal,
  ): Promise<RequestPage> {
    return this.http.get<RequestPage>(
      `/performance/requests${toQuery({
        hours: String(params.hours),
        status: params.status,
        page: String(params.page),
        page_size: String(params.pageSize),
        ...tableQuery(params),
      })}`,
      signal,
    );
  }

  /**
   * `GET /performance/tasks` — every user's tracked tasks with their steps, newest first.
   *
   * @param params - Window in hours, optional status, 1-based page, page size, and table query.
   * @param signal - Optional abort signal.
   */
  tasks(
    params: { hours: number; status: TaskStatus | null; page: number; pageSize: number } & TableQueryParams,
    signal?: AbortSignal,
  ): Promise<TaskPage> {
    return this.http.get<TaskPage>(
      `/performance/tasks${toQuery({
        hours: String(params.hours),
        status: params.status ?? undefined,
        page: String(params.page),
        page_size: String(params.pageSize),
        ...tableQuery(params),
      })}`,
      signal,
    );
  }
}

/** The signed-in user's own tracked tasks and failed requests (activity panel). */
export class ActivityApi {
  /** @param http - Shared HTTP client. */
  constructor(private readonly http: HttpClient) {}

  /**
   * `GET /activity` — the caller's recent tasks and failed requests.
   *
   * @param signal - Optional abort signal.
   */
  feed(signal?: AbortSignal): Promise<ActivityFeed> {
    return this.http.get<ActivityFeed>("/activity", signal);
  }

  /**
   * `GET /activity/tasks/{taskId}` — one of the caller's tasks with its steps.
   *
   * @param taskId - Task identifier.
   * @param signal - Optional abort signal.
   */
  task(taskId: string, signal?: AbortSignal): Promise<TaskRecord> {
    return this.http.get<TaskRecord>(`/activity/tasks/${encodeURIComponent(taskId)}`, signal);
  }
}

export class UsageAnalyticsApi {
  constructor(private readonly http: HttpClient) {}

  overview(days: number = 30, signal?: AbortSignal): Promise<UsageOverview> {
    return this.http.get<UsageOverview>(`/usage-analytics/overview?days=${days}`, signal);
  }

  tables(days: number = 30, q?: string, limit: number = 50, signal?: AbortSignal): Promise<UsageTableList> {
    const params = new URLSearchParams({ days: String(days), limit: String(limit) });
    if (q) params.set("q", q);
    return this.http.get<UsageTableList>(`/usage-analytics/tables?${params.toString()}`, signal);
  }

  users(days: number = 30, q?: string, limit: number = 50, signal?: AbortSignal): Promise<UsageUserList> {
    const params = new URLSearchParams({ days: String(days), limit: String(limit) });
    if (q) params.set("q", q);
    return this.http.get<UsageUserList>(`/usage-analytics/users?${params.toString()}`, signal);
  }

  tableDetail(tableFullName: string, days: number = 30, signal?: AbortSignal): Promise<UsageTableDetail> {
    const params = new URLSearchParams({ table_full_name: tableFullName, days: String(days) });
    return this.http.get<UsageTableDetail>(`/usage-analytics/table-detail?${params.toString()}`, signal);
  }

  refresh(): Promise<UsageRefreshResponse> {
    return this.http.post<UsageRefreshResponse>("/usage-analytics/refresh", {});
  }

  exportUrl(kind: "tables" | "users" | "sensitive", days: number = 30): string {
    return `/api/usage-analytics/export?kind=${kind}&days=${days}`;
  }

  accessTables(days: number = 30, q?: string, limit: number = 50, signal?: AbortSignal): Promise<AccessTableList> {
    const params = new URLSearchParams({ days: String(days), limit: String(limit) });
    if (q) params.set("q", q);
    return this.http.get<AccessTableList>(`/usage-analytics/access/tables?${params.toString()}`, signal);
  }

  accessTableDetail(tableFullName: string, days: number = 30, signal?: AbortSignal): Promise<AccessTableDetail> {
    const params = new URLSearchParams({ table_full_name: tableFullName, days: String(days) });
    return this.http.get<AccessTableDetail>(`/usage-analytics/access/table-detail?${params.toString()}`, signal);
  }

  accessUnused(days: number = 30, limit: number = 200, signal?: AbortSignal): Promise<AccessUnusedList> {
    const params = new URLSearchParams({ days: String(days), limit: String(limit) });
    return this.http.get<AccessUnusedList>(`/usage-analytics/access/unused?${params.toString()}`, signal);
  }

  accessNoAccess(days: number = 30, limit: number = 200, signal?: AbortSignal): Promise<AccessNoAccessList> {
    const params = new URLSearchParams({ days: String(days), limit: String(limit) });
    return this.http.get<AccessNoAccessList>(`/usage-analytics/access/no-access?${params.toString()}`, signal);
  }

  accessExportUrl(kind: "tables" | "holders" | "unused" | "no-access", days: number = 30): string {
    return `/api/usage-analytics/access/export?kind=${kind}&days=${days}`;
  }
}

export interface ApiServices {
  identity: IdentityApi;
  directory: DirectoryApi;
  appInfo: AppInfoApi;
  dataAccess: DataAccessApi;
  usageAnalytics: UsageAnalyticsApi;
  appSettings: AppSettingsApi;
  policies: PoliciesApi;
  identityAttributes: IdentityAttributesApi;
  rowFilters: RowFiltersApi;
  maskRules: MaskRulesApi;
  accessExplorer: AccessExplorerApi;
  attributeExplorer: AttributeExplorerApi;
  help: HelpApi;
  policyExceptions: PolicyExceptionsApi;
  recovery: RecoveryApi;
  performance: PerformanceApi;
  activity: ActivityApi;
  subscriptions: SubscriptionsApi;
}

/**
 * Creates every service bound to one shared HTTP client.
 *
 * @param http - Client to use. Defaults to a new {@link HttpClient} targeting `/api`.
 * @returns The services bundle.
 */
export function createApiServices(http: HttpClient = new HttpClient()): ApiServices {
  return {
    identity: new IdentityApi(http),
    directory: new DirectoryApi(http),
    appInfo: new AppInfoApi(http),
    dataAccess: new DataAccessApi(http),
    usageAnalytics: new UsageAnalyticsApi(http),
    appSettings: new AppSettingsApi(http),
    performance: new PerformanceApi(http),
    activity: new ActivityApi(http),
    recovery: new RecoveryApi(http),
    policies: new PoliciesApi(http),
    identityAttributes: new IdentityAttributesApi(http),
    rowFilters: new RowFiltersApi(http),
    maskRules: new MaskRulesApi(http),
    accessExplorer: new AccessExplorerApi(http),
    attributeExplorer: new AttributeExplorerApi(http),
    help: new HelpApi(http),
    policyExceptions: new PolicyExceptionsApi(http),
    subscriptions: new SubscriptionsApi(http),
  };
}
