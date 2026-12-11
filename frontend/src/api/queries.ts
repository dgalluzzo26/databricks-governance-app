/**
 * @file TanStack Query hooks wrapping {@link ApiServices} calls, plus the shared query-key registry.
 *
 * Query hooks pass TanStack's abort signal through to the HTTP layer. Mutation hooks
 * invalidate the queries their writes affect on success. Errors surface as {@link ApiError}.
 * App-wide defaults (no refetch on window focus, no retry on 4xx) are set on the
 * `QueryClient` in `app/App.tsx`; `staleTime` is 0 unless a hook says otherwise.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useApi } from "./ApiProvider";
import type {
  RecoveryGitSettings,
  AssignAttributeRequest,
  AttachRowFilterRequest,
  AssignmentListParams,
  BulkAssignRequest,
  CreateAccessRequestBody,
  DecideAccessRequestBody,
  PolicyListParams,
  UpsertAttributeDefinitionRequest,
  UpsertCategoryApproverRequest,
  AnalyzeTableRequest,
  MaskHandlerDraftRequest,
  MaskHandlerValidateRequest,
  UpsertMaskRuleRequest,
  UpsertPolicyExceptionRequest,
  UpsertRowFilterDimensionRequest,
  AppSettings,
  DataAccessAnalytics,
  DataAccessSettings,
  GapKind,
  GapStatus,
  PrincipalKind,
  RequestStatusFilter,
  TableQueryParams,
  TagChangeKind,
  TaskStatus,
  SecurableKind,
  SubscriptionDraft,
} from "./types";

/**
 * Query keys for cached server state.
 *
 * @remarks
 * Keys are hierarchical so prefix invalidation works: e.g. `["identity-assignments"]` covers
 * every `attributeAssignments(params)` key and `myAttributes`, and `["row-filters"]` /
 * `["mask-rules"]` cover every key in those families. Governed-tag and Access Explorer keys
 * are built inline in their hooks and are not listed here.
 */
/**
 * Cache-key fragment for a table's sort and filters, so each sort or filter change is cached
 * separately. Keep in sync with `tableQuery` in `services.ts`.
 */
export function tableQueryKey(params?: TableQueryParams): string {
  return JSON.stringify([params?.sort ?? "", params?.direction ?? "", params?.filters ?? {}]);
}

export const queryKeys = {
  me: ["me"] as const,
  appInfo: ["app-info"] as const,
  policies: (params: PolicyListParams) => ["policies", params] as const,
  policy: (id: string) => ["policy", id] as const,
  attributeDefinitions: ["identity-definitions"] as const,
  grantableAttributes: ["identity-grantable-attributes"] as const,
  attributeAssignments: (params: AssignmentListParams) => ["identity-assignments", params] as const,
  myAttributes: ["identity-assignments", "me"] as const,
  myAccess: ["identity-my-access"] as const,
  myAccessResources: (key: string, value: string) =>
    ["identity-my-access", "resources", key, value] as const,
  categoryApprovers: ["category-approvers"] as const,
  myAccessRequests: ["access-requests", "mine"] as const,
  approvals: ["approvals"] as const,
  rowFilterDimensions: ["row-filters", "dimensions"] as const,
  rowFilterPack: ["row-filters", "pack"] as const,
  rowFilterAttachments: ["row-filters", "attachments"] as const,
  maskRules: ["mask-rules"] as const,
  maskRulePack: ["mask-rules", "pack"] as const,
  helpFlows: ["help", "flows"] as const,
  helpDocs: ["help", "docs"] as const,
  helpDoc: (slug: string) => ["help", "docs", slug] as const,
  helpApiReference: ["help", "api-reference"] as const,
  policyExceptions: ["policy-exceptions"] as const,
  subscriptions: ["subscriptions"] as const,
  subscriptionCatalog: ["subscriptions", "catalog"] as const,
  subscription: (id: string) => ["subscriptions", id] as const,
  subscriptionOptions: ["subscriptions", "options"] as const,
  subscriptionBrowse: (kind: string, parent: string | null) =>
    ["subscriptions", "browse", kind, parent ?? ""] as const,
  dataAccessSettings: ["data-access", "settings"] as const,
  appSettings: ["app-settings"] as const,
  recoverySettings: ["recovery", "settings"] as const,
  dataAccessReadiness: ["data-access", "readiness"] as const,
  dataAccessRuns: (mode: "dry_run" | "apply", page: number, table: string) =>
    ["data-access", "runs", mode, page, table] as const,
  dataAccessLatestRun: (mode: "dry_run" | "apply") =>
    ["data-access", "runs", "latest", mode] as const,
  dataAccessRun: (runId: string) => ["data-access", "runs", "id", runId] as const,
  dataAccessAnalytics: (days: number) => ["data-access", "analytics", days] as const,
  dataAccessAnalyticsRuns: (mode: string, page: number, pageSize: number, table: string) =>
    ["data-access", "analytics", "runs", mode, page, pageSize, table] as const,
  dataAccessAnalyticsGrants: (mode: string, change: string, page: number, pageSize: number, table: string) =>
    ["data-access", "analytics", "grants", mode, change, page, pageSize, table] as const,
  usageOverview: (days: number) => ["usage-analytics", "overview", days] as const,
  usageTables: (days: number, q?: string, limit?: number) =>
    ["usage-analytics", "tables", days, q ?? "", limit ?? 50] as const,
  usageUsers: (days: number, q?: string, limit?: number) =>
    ["usage-analytics", "users", days, q ?? "", limit ?? 50] as const,
  usageTableDetail: (table: string, days: number) =>
    ["usage-analytics", "table-detail", table, days] as const,
  accessTables: (days: number, q?: string, limit?: number) =>
    ["usage-analytics", "access", "tables", days, q ?? "", limit ?? 50] as const,
  accessTableDetail: (table: string, days: number) =>
    ["usage-analytics", "access", "table-detail", table, days] as const,
  accessUnused: (days: number, limit?: number) =>
    ["usage-analytics", "access", "unused", days, limit ?? 200] as const,
  accessNoAccess: (days: number, limit?: number) =>
    ["usage-analytics", "access", "no-access", days, limit ?? 200] as const,
  dataAccessPending: ["data-access", "pending"] as const,
  dataAccessPendingItems: (kind: string, status: string, q: string, page: number, pageSize: number, table: string) =>
    ["data-access", "pending", "items", kind, status, q, page, pageSize, table] as const,
  dataAccessTagChanges: (change: string, scope: string, page: number, pageSize: number, table: string) =>
    ["data-access", "tag-changes", change, scope, page, pageSize, table] as const,
  myAccessStatus: ["data-access", "access-status", "me"] as const,
  accessStatus: (ids: string) => ["data-access", "access-status", ids] as const,
  performanceSummary: (hours: number) => ["performance", "summary", hours] as const,
  performanceSlowRequests: (hours: number, page: number, pageSize: number, table: string) =>
    ["performance", "slow-requests", hours, page, pageSize, table] as const,
  performanceCapacity: ["performance", "capacity"] as const,
  performanceAppCost: (days: number) => ["performance", "app-cost", days] as const,
  performanceRequests: (hours: number, status: string, page: number, pageSize: number, table: string) =>
    ["performance", "requests", hours, status, page, pageSize, table] as const,
  performanceTasks: (hours: number, status: string, page: number, pageSize: number, table: string) =>
    ["performance", "tasks", hours, status, page, pageSize, table] as const,
  activity: ["activity"] as const,
  directoryPrincipals: (q: string, kind?: string) => ["directory", "principals", q, kind ?? ""] as const,
};

/**
 * Fetches the signed-in user (`GET /me`).
 *
 * @remarks Key: `queryKeys.me`. Stale after 5 minutes.
 * @returns The query result for {@link CurrentUser}.
 */
export function useCurrentUser() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.me,
    queryFn: ({ signal }) => api.identity.me(signal),
    staleTime: 5 * 60_000,
  });
}

/**
 * Fetches deployment info (`GET /app-info`, admin only).
 *
 * @remarks Key: `queryKeys.appInfo`. Stale after 30 seconds.
 * @param enabled - Set `false` to skip fetching (e.g. for non-admins). Defaults to `true`.
 * @returns The query result for {@link AppInfo}.
 */
export function useAppInfo(enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.appInfo,
    queryFn: ({ signal }) => api.appInfo.get(signal),
    staleTime: 30_000,
    enabled,
  });
}

/**
 * Fetches data-access dry-run settings (`GET /data-access/settings`, admin only).
 *
 * @remarks Key: `queryKeys.dataAccessSettings`.
 * @returns The query result for {@link DataAccessSettingsView}.
 */
export function useDataAccessSettings() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.dataAccessSettings,
    queryFn: ({ signal }) => api.dataAccess.getSettings(signal),
  });
}

/**
 * Saves data-access dry-run settings (`PUT /data-access/settings`).
 *
 * @returns A mutation taking {@link DataAccessSettings}.
 */
export function useSaveDataAccessSettings() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Saving data-access settings…" },
    mutationFn: (body: DataAccessSettings) => api.dataAccess.saveSettings(body),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["data-access"] });
    },
  });
}

/**
 * Fetches app-wide runtime settings (`GET /app-settings`, admin only).
 *
 * @remarks Key: `queryKeys.appSettings`.
 * @returns The query result for {@link AppSettings}.
 */
export function useAppSettings() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.appSettings,
    queryFn: ({ signal }) => api.appSettings.get(signal),
  });
}

/**
 * Saves app-wide runtime settings (`PUT /app-settings`).
 *
 * @returns A mutation taking {@link AppSettings}.
 */
export function useSaveAppSettings() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Saving app settings…" },
    mutationFn: (body: AppSettings) => api.appSettings.save(body),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: queryKeys.appSettings });
    },
  });
}

/**
 * Probes Account Admin SP readiness for data-access sync (`GET /data-access/readiness`).
 *
 * @remarks Key: `queryKeys.dataAccessReadiness`. Stale after 30 seconds.
 * @returns The query result for {@link DataAccessReadiness}.
 */
export function useDataAccessReadiness() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.dataAccessReadiness,
    queryFn: ({ signal }) => api.dataAccess.readiness(signal),
    staleTime: 30_000,
  });
}

/**
 * Fetches paginated data-access runs for one mode (`GET /data-access/runs`).
 *
 * @param mode - ``dry_run`` or ``apply`` (tab-scoped history).
 * @param page - 1-based page index.
 * @returns The query result for {@link DataAccessRunList}.
 */
export function useDataAccessRuns(mode: "dry_run" | "apply", page = 1, table?: TableQueryParams) {
  const api = useApi();
  const latest = useDataAccessLatestRun(mode);
  const running = latest.data?.status === "running";
  return useQuery({
    queryKey: queryKeys.dataAccessRuns(mode, page, tableQueryKey(table)),
    queryFn: ({ signal }) => api.dataAccess.listRuns({ mode, page, pageSize: 20, ...table }, signal),
    placeholderData: keepPreviousData,
    refetchInterval: running ? 3000 : false,
  });
}

/**
 * Fetches the latest run for one mode including its plan (`GET /data-access/runs/latest`).
 *
 * Polls every 3s while the latest run is still ``running`` so Run now can return as soon as
 * the Job starts without waiting for the Apps proxy timeout.
 *
 * @param mode - ``dry_run`` or ``apply``.
 * @returns The query result for {@link DataAccessRun} or `null`.
 */
export function useDataAccessLatestRun(mode: "dry_run" | "apply") {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.dataAccessLatestRun(mode),
    queryFn: ({ signal }) => api.dataAccess.latestRun(mode, signal),
    refetchInterval: (query) => (query.state.data?.status === "running" ? 3000 : false),
  });
}

/**
 * Fetches sync analytics for the admin dashboard (`GET /data-access/analytics`).
 *
 * @param days - Window length in days.
 * @returns The query result for {@link DataAccessAnalytics}.
 */
export function useDataAccessAnalytics(days: number) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.dataAccessAnalytics(days),
    queryFn: ({ signal }) => api.dataAccess.analytics(days, signal),
  });
}

/**
 * Fetches usage overview for enrolled catalogs (`GET /usage-analytics/overview`).
 *
 * @param days - Window length in days.
 */
export function useUsageOverview(days: number) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.usageOverview(days),
    queryFn: ({ signal }) => api.usageAnalytics.overview(days, signal),
  });
}

/**
 * Lists enrolled tables with usage stats (`GET /usage-analytics/tables`).
 */
export function useUsageTables(days: number, q?: string, limit?: number) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.usageTables(days, q, limit),
    queryFn: ({ signal }) => api.usageAnalytics.tables(days, q, limit, signal),
  });
}

/**
 * Lists users who accessed enrolled tables (`GET /usage-analytics/users`).
 */
export function useUsageUsers(days: number, q?: string, limit?: number) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.usageUsers(days, q, limit),
    queryFn: ({ signal }) => api.usageAnalytics.users(days, q, limit, signal),
  });
}

/**
 * Fetches drilldown details for a single table (`GET /usage-analytics/table-detail`).
 */
export function useUsageTableDetail(tableFullName: string | null, days: number) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.usageTableDetail(tableFullName ?? "", days),
    queryFn: ({ signal }) =>
      tableFullName ? api.usageAnalytics.tableDetail(tableFullName, days, signal) : Promise.reject(new Error("No table selected")),
    enabled: Boolean(tableFullName),
  });
}


/**
 * Lists governed tables with holder vs usage counts (`GET /usage-analytics/access/tables`).
 */
export function useAccessTables(days: number, q?: string, limit?: number) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.accessTables(days, q, limit),
    queryFn: ({ signal }) => api.usageAnalytics.accessTables(days, q, limit, signal),
  });
}

/**
 * Holders and reader gaps for one governed table (`GET /usage-analytics/access/table-detail`).
 */
export function useAccessTableDetail(tableFullName: string | null, days: number) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.accessTableDetail(tableFullName ?? "", days),
    queryFn: ({ signal }) =>
      tableFullName
        ? api.usageAnalytics.accessTableDetail(tableFullName, days, signal)
        : Promise.reject(new Error("No table selected")),
    enabled: Boolean(tableFullName),
  });
}

/**
 * Holders with zero reads in the window (`GET /usage-analytics/access/unused`).
 */
export function useAccessUnused(days: number, limit?: number) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.accessUnused(days, limit),
    queryFn: ({ signal }) => api.usageAnalytics.accessUnused(days, limit, signal),
  });
}

/**
 * Readers with no assigned grant (`GET /usage-analytics/access/no-access`).
 */
export function useAccessNoAccess(days: number, limit?: number) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.accessNoAccess(days, limit),
    queryFn: ({ signal }) => api.usageAnalytics.accessNoAccess(days, limit, signal),
  });
}

/**
 * Triggers an on-demand usage rollup job run (`POST /usage-analytics/refresh`).
 */
export function useRefreshUsageRollup() {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => api.usageAnalytics.refresh(),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["usage-analytics"] });
    },
    meta: { busyMessage: "Starting usage rollup…" },
  });
}

/**
 * Fetches one page of `data_access_runs_v` (`GET /data-access/analytics/runs`).
 *
 * @param params - Optional mode filter, 1-based page, and page size.
 * @returns The query result for {@link DataAccessViewPage}. Keeps the previous page on screen while the next loads.
 */
export function useDataAccessAnalyticsRuns(
  params: {
    mode?: "dry_run" | "apply";
    page: number;
    pageSize: number;
  } & TableQueryParams,
) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.dataAccessAnalyticsRuns(
      params.mode ?? "all",
      params.page,
      params.pageSize,
      tableQueryKey(params),
    ),
    queryFn: ({ signal }) => api.dataAccess.analyticsRuns(params, signal),
    placeholderData: keepPreviousData,
  });
}

/**
 * Fetches one page of `data_access_run_grants_v` (`GET /data-access/analytics/grants`).
 *
 * @param params - Optional mode and change filters, 1-based page, and page size.
 * @returns The query result for {@link DataAccessViewPage}. Keeps the previous page on screen while the next loads.
 */
export function useDataAccessAnalyticsGrants(
  params: {
    mode?: "dry_run" | "apply";
    change?: "add" | "revoke";
    page: number;
    pageSize: number;
  } & TableQueryParams,
) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.dataAccessAnalyticsGrants(
      params.mode ?? "all",
      params.change ?? "all",
      params.page,
      params.pageSize,
      tableQueryKey(params),
    ),
    queryFn: ({ signal }) => api.dataAccess.analyticsGrants(params, signal),
    placeholderData: keepPreviousData,
  });
}

/**
 * Fetches the health-monitor summary for a window (`GET /performance/summary`).
 *
 * @param hours - Window length in hours.
 * @returns The query result for {@link PerformanceSummary}.
 */
export function usePerformanceSummary(hours: number) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.performanceSummary(hours),
    queryFn: ({ signal }) => api.performance.summary(hours, signal),
  });
}

/**
 * Fetches one page of slow requests (`GET /performance/slow-requests`).
 *
 * @param params - Window in hours, 1-based page, and page size.
 * @returns The query result for the slow-request page. Keeps the previous page on screen while the next loads.
 */
export function usePerformanceSlowRequests(
  params: { hours: number; page: number; pageSize: number } & TableQueryParams,
) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.performanceSlowRequests(params.hours, params.page, params.pageSize, tableQueryKey(params)),
    queryFn: ({ signal }) => api.performance.slowRequests(params, signal),
    placeholderData: keepPreviousData,
  });
}

/**
 * Fetches current app, Lakebase, and warehouse sizing (`GET /performance/capacity`).
 *
 * @returns The query result for the capacity report.
 */
export function usePerformanceCapacity() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.performanceCapacity,
    queryFn: ({ signal }) => api.performance.capacity(signal),
  });
}

/**
 * Fetches app cost for a window (`GET /performance/app-cost`). Billing is slow to read, so the
 * result is kept for five minutes rather than refetched on every focus.
 *
 * @param days - Window length in UTC days.
 */
export function usePerformanceAppCost(days: number) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.performanceAppCost(days),
    queryFn: ({ signal }) => api.performance.appCost(days, signal),
    staleTime: 5 * 60 * 1000,
  });
}

/**
 * Fetches one page of every user's requests (`GET /performance/requests`, admin).
 *
 * @param params - Window, status filter, page, page size, and table query.
 */
export function usePerformanceRequests(
  params: { hours: number; status: RequestStatusFilter; page: number; pageSize: number } & TableQueryParams,
) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.performanceRequests(
      params.hours,
      params.status,
      params.page,
      params.pageSize,
      tableQueryKey(params),
    ),
    queryFn: ({ signal }) => api.performance.requests(params, signal),
    placeholderData: keepPreviousData,
  });
}

/**
 * Fetches one page of every user's tracked tasks (`GET /performance/tasks`, admin).
 * Polls every five seconds while any task in the window is still running.
 *
 * @param params - Window, optional status, page, page size, and table query.
 */
export function usePerformanceTasks(
  params: { hours: number; status: TaskStatus | null; page: number; pageSize: number } & TableQueryParams,
) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.performanceTasks(
      params.hours,
      params.status ?? "all",
      params.page,
      params.pageSize,
      tableQueryKey(params),
    ),
    queryFn: ({ signal }) => api.performance.tasks(params, signal),
    placeholderData: keepPreviousData,
    refetchInterval: (query) => ((query.state.data?.running ?? 0) > 0 ? 5000 : false),
  });
}

/** Poll interval while the caller has running tasks or actions in flight. */
export const ACTIVITY_FAST_POLL_MS = 1500;
/** Poll interval otherwise, so badges pick up background Job outcomes. */
export const ACTIVITY_IDLE_POLL_MS = 30000;

/**
 * Fetches the caller's own tasks and failed requests (`GET /activity`) for the Activity panel.
 *
 * @param busy - True while the UI has a mutation in flight; polls fast so steps show live.
 */
export function useActivityFeed(busy: boolean) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.activity,
    queryFn: ({ signal }) => api.activity.feed(signal),
    refetchInterval: (query) =>
      busy || (query.state.data?.tasks.running ?? 0) > 0 ? ACTIVITY_FAST_POLL_MS : ACTIVITY_IDLE_POLL_MS,
    refetchIntervalInBackground: false,
    retry: false,
    meta: { silent: true },
  });
}

/**
 * Fetches one stored run including its plan (`GET /data-access/runs/{runId}`).
 *
 * @param runId - Run identifier; disabled while `null`.
 */
export function useDataAccessRun(runId: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.dataAccessRun(runId ?? ""),
    queryFn: ({ signal }) => api.dataAccess.getRun(runId ?? "", signal),
    enabled: runId !== null,
  });
}

/**
 * Runs a data-access sync now (`POST /data-access/runs`).
 *
 * @returns A mutation taking `dry_run` | `apply`, resolving to a {@link DataAccessRun}.
 */
export function useRunDataAccessSync() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Starting data-access sync…" },
    mutationFn: (mode: "dry_run" | "apply" = "dry_run") => api.dataAccess.runNow(mode),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["data-access"] });
    },
  });
}

/**
 * Fetches outstanding data-access sync work (`GET /data-access/pending`, admin only).
 *
 * @remarks Key: `queryKeys.dataAccessPending`.
 * @returns The query result for {@link PendingSummary}.
 */
export function useDataAccessPending() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.dataAccessPending,
    queryFn: ({ signal }) => api.dataAccess.pendingSummary(signal),
  });
}

/**
 * Fetches one page of outstanding items (`GET /data-access/pending/items`, admin only).
 *
 * @param params - Kind (or `expired`), status, search text, and page (1-based).
 * @returns The query result for {@link GapItemPage}; keeps the previous page while loading.
 */
export function useDataAccessPendingItems(
  params: {
    kind?: GapKind | "expired";
    status?: GapStatus;
    q?: string;
    page: number;
    pageSize: number;
  } & TableQueryParams,
) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.dataAccessPendingItems(
      params.kind ?? "all",
      params.status ?? "all",
      params.q ?? "",
      params.page,
      params.pageSize,
      tableQueryKey(params),
    ),
    queryFn: ({ signal }) => api.dataAccess.pendingItems(params, signal),
    placeholderData: keepPreviousData,
  });
}

/**
 * Fetches tables whose data-access tagging changed (`GET /data-access/tag-changes`, admin only).
 *
 * @param params - Change kind, scope, and page (1-based).
 * @returns The query result for {@link TagChangePage}; keeps the previous page while loading.
 */
export function useDataAccessTagChanges(
  params: {
    change?: TagChangeKind;
    scope: "latest" | "all";
    page: number;
    pageSize: number;
  } & TableQueryParams,
) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.dataAccessTagChanges(
      params.change ?? "all",
      params.scope,
      params.page,
      params.pageSize,
      tableQueryKey(params),
    ),
    queryFn: ({ signal }) => api.dataAccess.tagChanges(params, signal),
    placeholderData: keepPreviousData,
  });
}

/**
 * Fetches whether the signed-in user's data-access attributes give access yet.
 *
 * @remarks Key: `queryKeys.myAccessStatus`.
 * @returns The query result for {@link AccessStatusList}.
 */
export function useMyAccessStatus() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.myAccessStatus,
    queryFn: ({ signal }) => api.dataAccess.myAccessStatus(signal),
    staleTime: 15_000,
  });
}

/**
 * Fetches access status for a page of assignments (`POST /data-access/access-status`, admin only).
 *
 * @param assignmentIds - Assignments on the visible page; disabled when empty.
 * @returns The query result for {@link AccessStatusList}.
 */
export function useAccessStatus(assignmentIds: string[]) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.accessStatus(assignmentIds.join(",")),
    queryFn: () => api.dataAccess.accessStatus(assignmentIds),
    enabled: assignmentIds.length > 0,
    placeholderData: keepPreviousData,
  });
}

/**
 * Attribute Explorer reverse lookup (`POST /attribute-explorer/analyze`).
 *
 * @returns A mutation taking `{ attributeKey, attributeValue }`.
 */
export function useAnalyzeAttribute() {
  const api = useApi();
  return useMutation({
    meta: { busyMessage: "Analyzing attribute…" },
    mutationFn: (body: { attributeKey: string; attributeValue: string }) =>
      api.attributeExplorer.analyze(body),
  });
}

/**
 * Inspect direct and nested-expanded members of one Account SCIM group.
 */
export function useGroupMembers(
  groupName: string | null,
  scope?: { attributeKey?: string | null; attributeValue?: string },
) {
  const api = useApi();
  const trimmed = groupName?.trim() ?? "";
  return useQuery({
    queryKey: ["attribute-explorer", "group-members", trimmed, scope?.attributeKey ?? "", scope?.attributeValue ?? ""],
    enabled: Boolean(trimmed),
    staleTime: 30_000,
    queryFn: () =>
      api.attributeExplorer.groupMembers({
        groupName: trimmed,
        attributeKey: scope?.attributeKey ?? undefined,
        attributeValue: scope?.attributeValue ?? "",
      }),
  });
}

/**
 * Searches workspace users/groups for the principal picker (`GET /directory/principals`).
 *
 * @remarks Disabled until the query has at least 2 characters. Stale after 30 seconds.
 * @param q - Search text.
 * @param kind - Optional `USER` or `GROUP` filter.
 * @returns The query result for {@link DirectoryPrincipalList}.
 */
export function usePrincipalSearch(q: string, kind?: PrincipalKind) {
  const api = useApi();
  const trimmed = q.trim();
  return useQuery({
    queryKey: queryKeys.directoryPrincipals(trimmed, kind),
    queryFn: ({ signal }) => api.directory.searchPrincipals(trimmed, kind, signal),
    enabled: trimmed.length >= 2,
    staleTime: 30_000,
  });
}

/**
 * Fetches ABAC policies matching the given filters (`GET /policies`).
 *
 * @remarks Key: `queryKeys.policies(params)`, so each filter combination is cached separately. Stale after 30 seconds.
 * @param params - Optional scope/type/catalog/search filters.
 * @returns The query result for {@link PolicyListResponse}.
 */
export function usePolicies(params: PolicyListParams = {}) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.policies(params),
    queryFn: ({ signal }) => api.policies.list(params, signal),
    staleTime: 30_000,
  });
}

/**
 * Fetches one policy's detail (`GET /policies/{id}`).
 *
 * @remarks Key: `queryKeys.policy(policyId)`. Disabled until `policyId` is truthy. Stale after 30 seconds.
 * @param policyId - Policy id, typically from the route; `undefined` disables the query.
 * @returns The query result for {@link PolicyDetail}.
 */
export function usePolicy(policyId: string | undefined) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.policy(policyId ?? ""),
    queryFn: ({ signal }) => api.policies.get(policyId!, signal),
    enabled: Boolean(policyId),
    staleTime: 30_000,
  });
}

/**
 * Searches governed tags (`GET /identity/governed-tags`, up to 100 results).
 *
 * @remarks Key: `["governed-tags", q ?? ""]`. Stale after 60 seconds.
 * @param q - Optional search text.
 * @returns The query result for {@link GovernedTagList}.
 */
export function useGovernedTags(q?: string) {
  const api = useApi();
  return useQuery({
    queryKey: ["governed-tags", q ?? ""] as const,
    queryFn: ({ signal }) => api.identityAttributes.listGovernedTags(q, signal),
    staleTime: 60_000,
  });
}

/**
 * Fetches all identity attribute definitions (`GET /identity/definitions`).
 *
 * @remarks Key: `queryKeys.attributeDefinitions`. Stale after 30 seconds.
 * @returns The query result for {@link AttributeDefinitionList}.
 */
export function useAttributeDefinitions() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.attributeDefinitions,
    queryFn: ({ signal }) => api.identityAttributes.listDefinitions(signal),
    staleTime: 30_000,
  });
}

/**
 * Fetches attribute keys the caller may grant (`GET /identity/grantable-attributes`).
 *
 * @remarks Key: `queryKeys.grantableAttributes`. Stale after 30 seconds.
 * @returns The query result for {@link GrantableAttributeList}.
 */
export function useGrantableAttributes() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.grantableAttributes,
    queryFn: ({ signal }) => api.identityAttributes.listGrantableAttributes(signal),
    staleTime: 30_000,
  });
}

/**
 * Fetches attribute assignments across principals (`GET /identity/assignments`).
 *
 * Admins see all matching rows; path approvers only see paths they can decide.
 *
 * @remarks Key: `queryKeys.attributeAssignments(params)`. Stale after 15 seconds.
 * @param params - Optional principal/attribute filters and `includeInactive`.
 * @returns The query result for {@link AttributeAssignmentList}.
 */
export function useAttributeAssignments(params: AssignmentListParams = {}) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.attributeAssignments(params),
    queryFn: ({ signal }) => api.identityAttributes.listAssignments(params, signal),
    staleTime: 15_000,
  });
}

/**
 * Fetches the signed-in user's own attribute assignments (`GET /identity/assignments/me`).
 *
 * @remarks Key: `queryKeys.myAttributes`. Stale after 15 seconds.
 * @returns The query result for {@link AttributeAssignmentList}.
 */
export function useMyAttributes() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.myAttributes,
    queryFn: ({ signal }) => api.identityAttributes.myAssignments(signal),
    staleTime: 15_000,
  });
}

/**
 * Fetches the signed-in user's groups and effective attributes (`GET /identity/my-access`).
 *
 * @remarks Key: `queryKeys.myAccess`. Stale after 15 seconds.
 */
export function useMyAccess() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.myAccess,
    queryFn: ({ signal }) => api.identityAttributes.myAccess(signal),
    staleTime: 15_000,
  });
}

/**
 * Lazily loads tables/columns for one held attribute (`POST /identity/my-access/resources`).
 *
 * @param key - Attribute key when expanded; null disables the query.
 * @param value - Attribute value when expanded.
 */
export function useMyAccessResources(key: string | null, value: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.myAccessResources(key ?? "", value ?? ""),
    queryFn: () =>
      api.identityAttributes.myAccessResources({
        attributeKey: key ?? "",
        attributeValue: value ?? "",
      }),
    enabled: Boolean(key && value),
    staleTime: 60_000,
  });
}

/**
 * Creates or replaces an attribute definition (`PUT /identity/definitions`).
 *
 * @remarks Invalidates `queryKeys.attributeDefinitions` on success.
 * @returns A mutation taking an {@link UpsertAttributeDefinitionRequest}.
 */
export function useUpsertAttributeDefinition() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Saving definition…" },
    mutationFn: (body: UpsertAttributeDefinitionRequest) => api.identityAttributes.upsertDefinition(body),
    onSuccess: () => client.invalidateQueries({ queryKey: queryKeys.attributeDefinitions }),
  });
}

/**
 * Deletes an attribute definition by key (`DELETE /identity/definitions/{key}`).
 *
 * @remarks Invalidates `queryKeys.attributeDefinitions` on success.
 * @returns A mutation taking the attribute key.
 */
export function useDeleteAttributeDefinition() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Deleting definition…" },
    mutationFn: (key: string) => api.identityAttributes.deleteDefinition(key),
    onSuccess: () => client.invalidateQueries({ queryKey: queryKeys.attributeDefinitions }),
  });
}

/**
 * Grants an attribute value to a principal (`POST /identity/assignments`).
 *
 * @remarks Invalidates every `["identity-assignments", ...]` query (admin lists and `myAttributes`) on success.
 * @returns A mutation taking an {@link AssignAttributeRequest}.
 */
export function useAssignAttribute() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Assigning attribute…" },
    mutationFn: (body: AssignAttributeRequest) => api.identityAttributes.assign(body),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["identity-assignments"] });
      client.invalidateQueries({ queryKey: queryKeys.myAccess });
      client.invalidateQueries({ queryKey: ["data-access"] });
    },
  });
}

/**
 * Grants many principals × many attribute values (`POST /identity/assignments/bulk`).
 *
 * @remarks Invalidates every `["identity-assignments", ...]` query on success.
 * @returns A mutation taking a {@link BulkAssignRequest}.
 */
export function useBulkAssignAttributes() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Assigning attributes…" },
    mutationFn: (body: BulkAssignRequest) => api.identityAttributes.bulkAssign(body),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["identity-assignments"] });
      client.invalidateQueries({ queryKey: queryKeys.myAccess });
      client.invalidateQueries({ queryKey: ["data-access"] });
    },
  });
}

/**
 * Revokes an attribute assignment (`POST /identity/assignments/{id}/revoke`).
 *
 * Admins and path approvers may revoke. Invalidates every `["identity-assignments", ...]`
 * query on success.
 *
 * @returns A mutation taking the assignment id.
 */
export function useRevokeAttribute() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Revoking attribute…" },
    mutationFn: (assignmentId: string) => api.identityAttributes.revoke(assignmentId),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["identity-assignments"] });
      client.invalidateQueries({ queryKey: queryKeys.myAccess });
      client.invalidateQueries({ queryKey: ["data-access"] });
    },
  });
}

/**
 * Fetches all category approvers (`GET /identity/category-approvers`, admin only).
 *
 * @remarks Key: `queryKeys.categoryApprovers`. Stale after 15 seconds.
 * @returns The query result for {@link CategoryApproverList}.
 */
export function useCategoryApprovers() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.categoryApprovers,
    queryFn: ({ signal }) => api.identityAttributes.listCategoryApprovers(undefined, signal),
    staleTime: 15_000,
  });
}

/**
 * Adds or updates a category approver (`PUT /identity/category-approvers`).
 *
 * @remarks Invalidates `queryKeys.categoryApprovers` on success.
 * @returns A mutation taking an {@link UpsertCategoryApproverRequest}.
 */
export function useUpsertCategoryApprover() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Saving approvers…" },
    mutationFn: (body: UpsertCategoryApproverRequest) => api.identityAttributes.upsertCategoryApprover(body),
    onSuccess: () => client.invalidateQueries({ queryKey: queryKeys.categoryApprovers }),
  });
}

/**
 * Removes a category approver (`DELETE /identity/category-approvers/{id}`).
 *
 * @remarks Invalidates `queryKeys.categoryApprovers` on success.
 * @returns A mutation taking the approver id.
 */
export function useDeleteCategoryApprover() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Removing approver…" },
    mutationFn: (approverId: string) => api.identityAttributes.deleteCategoryApprover(approverId),
    onSuccess: () => client.invalidateQueries({ queryKey: queryKeys.categoryApprovers }),
  });
}

/**
 * Fetches the signed-in user's own access requests (`GET /identity/access-requests/mine`).
 *
 * @remarks Key: `queryKeys.myAccessRequests`. Stale after 15 seconds.
 * @returns The query result for {@link AccessRequestList}.
 */
export function useMyAccessRequests() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.myAccessRequests,
    queryFn: ({ signal }) => api.identityAttributes.myAccessRequests(signal),
    staleTime: 15_000,
  });
}

/**
 * Submits an access request as the signed-in user (`POST /identity/access-requests`).
 *
 * @remarks Invalidates `queryKeys.myAccessRequests` and `queryKeys.approvals` on success.
 * @returns A mutation taking a {@link CreateAccessRequestBody}.
 */
export function useCreateAccessRequest() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Submitting request…" },
    mutationFn: (body: CreateAccessRequestBody) => api.identityAttributes.createAccessRequest(body),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: queryKeys.myAccessRequests });
      client.invalidateQueries({ queryKey: queryKeys.approvals });
    },
  });
}

/**
 * Cancels one of the caller's pending requests (`POST /identity/access-requests/{id}/cancel`).
 *
 * @remarks Invalidates `queryKeys.myAccessRequests` and `queryKeys.approvals` on success.
 * @returns A mutation taking the request id.
 */
export function useCancelAccessRequest() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Cancelling request…" },
    mutationFn: (requestId: string) => api.identityAttributes.cancelAccessRequest(requestId),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: queryKeys.myAccessRequests });
      client.invalidateQueries({ queryKey: queryKeys.approvals });
    },
  });
}

/**
 * Fetches the caller's approval inbox: pending requests and due renewals (`GET /identity/approvals`).
 *
 * @param enabled - When false, skips the fetch (e.g. nav badge for non-approvers).
 * @remarks Key: `queryKeys.approvals`. Stale after 15 seconds.
 * @returns The query result for {@link ApprovalInbox}.
 */
export function useApprovalsInbox(enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.approvals,
    queryFn: ({ signal }) => api.identityAttributes.approvalsInbox(signal),
    staleTime: 15_000,
    enabled,
  });
}

/**
 * Approves an access request (`POST /identity/access-requests/{id}/approve`), which grants the attribute.
 *
 * @remarks
 * Invalidates `queryKeys.approvals`, `queryKeys.myAccessRequests`, and every
 * `["identity-assignments", ...]` query on success.
 *
 * @returns A mutation taking `{ requestId, body? }`, where `body` can override the expiry and add a note.
 */
export function useApproveAccessRequest() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Approving request…" },
    mutationFn: ({ requestId, body }: { requestId: string; body?: DecideAccessRequestBody }) =>
      api.identityAttributes.approveAccessRequest(requestId, body),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: queryKeys.approvals });
      client.invalidateQueries({ queryKey: queryKeys.myAccessRequests });
      client.invalidateQueries({ queryKey: ["identity-assignments"] });
      client.invalidateQueries({ queryKey: queryKeys.myAccess });
      client.invalidateQueries({ queryKey: ["data-access"] });
    },
  });
}

/**
 * Denies an access request (`POST /identity/access-requests/{id}/deny`).
 *
 * @remarks Invalidates `queryKeys.approvals` and `queryKeys.myAccessRequests` on success.
 * @returns A mutation taking `{ requestId, body? }`, where `body` can carry a decision note.
 */
export function useDenyAccessRequest() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Denying request…" },
    mutationFn: ({ requestId, body }: { requestId: string; body?: DecideAccessRequestBody }) =>
      api.identityAttributes.denyAccessRequest(requestId, body),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: queryKeys.approvals });
      client.invalidateQueries({ queryKey: queryKeys.myAccessRequests });
    },
  });
}

/**
 * Extends an expiring sensitivity assignment (`POST /identity/renewals/{id}/approve`).
 *
 * @remarks Invalidates `queryKeys.approvals` and every `["identity-assignments", ...]` query on success.
 * @returns A mutation taking `{ assignmentId, body? }`, where `body` can set the new expiry and a note.
 */
export function useApproveRenewal() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Approving renewal…" },
    mutationFn: ({ assignmentId, body }: { assignmentId: string; body?: DecideAccessRequestBody }) =>
      api.identityAttributes.approveRenewal(assignmentId, body),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: queryKeys.approvals });
      client.invalidateQueries({ queryKey: ["identity-assignments"] });
      client.invalidateQueries({ queryKey: queryKeys.myAccess });
    },
  });
}

/**
 * Dismisses a renewal from the inbox without changing the assignment (`POST /identity/renewals/{id}/dismiss`).
 *
 * @remarks Invalidates `queryKeys.approvals` on success.
 * @returns A mutation taking the assignment id.
 */
export function useDismissRenewal() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Dismissing renewal…" },
    mutationFn: (assignmentId: string) => api.identityAttributes.dismissRenewal(assignmentId),
    onSuccess: () => client.invalidateQueries({ queryKey: queryKeys.approvals }),
  });
}

/**
 * Extends an expiring subscription from the approvals inbox
 * (`POST /identity/renewals/subscriptions/{id}/approve`).
 */
export function useApproveSubscriptionRenewal() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Renewing subscription…" },
    mutationFn: ({
      subscriptionId,
      body,
    }: {
      subscriptionId: string;
      body?: DecideAccessRequestBody;
    }) => api.identityAttributes.approveSubscriptionRenewal(subscriptionId, body),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: queryKeys.approvals });
      client.invalidateQueries({ queryKey: queryKeys.subscriptions });
      client.invalidateQueries({ queryKey: queryKeys.subscriptionCatalog });
    },
  });
}

/**
 * Dismisses a subscription renewal reminder from the inbox
 * (`POST /identity/renewals/subscriptions/{id}/dismiss`).
 */
export function useDismissSubscriptionRenewal() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Dismissing subscription renewal…" },
    mutationFn: (subscriptionId: string) =>
      api.identityAttributes.dismissSubscriptionRenewal(subscriptionId),
    onSuccess: () => client.invalidateQueries({ queryKey: queryKeys.approvals }),
  });
}

/**
 * Fetches all row-filter dimensions (`GET /row-filters/dimensions`).
 *
 * @remarks Key: `queryKeys.rowFilterDimensions`. Uses the default `staleTime` (0).
 * @returns The query result for {@link RowFilterDimensionList}.
 */
export function useRowFilterDimensions() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.rowFilterDimensions,
    queryFn: ({ signal }) => api.rowFilters.listDimensions(signal),
  });
}

/**
 * Fetches row-filter pack sync status (`GET /row-filters/pack`, admin only).
 *
 * @remarks Key: `queryKeys.rowFilterPack`.
 * @param enabled - Set `false` to skip fetching (e.g. for non-admins). Defaults to `true`.
 * @returns The query result for {@link RowFilterPackStatus}.
 */
export function useRowFilterPack(enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.rowFilterPack,
    queryFn: ({ signal }) => api.rowFilters.packStatus(signal),
    enabled,
  });
}

/**
 * Fetches all row-filter column attachments (`GET /row-filters/attachments`, admin only).
 *
 * @remarks Key: `queryKeys.rowFilterAttachments`.
 * @returns The query result for {@link RowFilterAttachmentList}.
 */
export function useRowFilterAttachments() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.rowFilterAttachments,
    queryFn: ({ signal }) => api.rowFilters.listAttachments(signal),
  });
}

/**
 * Returns a callback that invalidates every `["row-filters", ...]` query and `queryKeys.attributeDefinitions`.
 *
 * @remarks Row-filter dimensions are also identity attribute definitions, so both caches must refresh together.
 * @returns A function resolving once both invalidations complete.
 */
function useInvalidateRowFilters() {
  const client = useQueryClient();
  return () =>
    Promise.all([
      client.invalidateQueries({ queryKey: ["row-filters"] }),
      client.invalidateQueries({ queryKey: queryKeys.attributeDefinitions }),
    ]);
}

/**
 * Creates or replaces a row-filter dimension (`PUT /row-filters/dimensions`).
 *
 * @remarks Invalidates all row-filter queries and attribute definitions on success.
 * @returns A mutation taking an {@link UpsertRowFilterDimensionRequest}.
 */
export function useUpsertRowFilterDimension() {
  const api = useApi();
  const invalidate = useInvalidateRowFilters();
  return useMutation({
    mutationFn: (body: UpsertRowFilterDimensionRequest) => api.rowFilters.upsertDimension(body),
    onSuccess: invalidate,
  });
}

/**
 * Deletes a row-filter dimension (`DELETE /row-filters/dimensions/{key}`).
 *
 * @remarks Invalidates all row-filter queries and attribute definitions on success.
 * @returns A mutation taking the dimension key.
 */
export function useDeleteRowFilterDimension() {
  const api = useApi();
  const invalidate = useInvalidateRowFilters();
  return useMutation({
    mutationFn: (key: string) => api.rowFilters.deleteDimension(key),
    onSuccess: invalidate,
  });
}

/**
 * Re-runs a SQL-backed dimension's seed query (`POST /row-filters/dimensions/{key}/refresh`).
 *
 * @remarks Invalidates all row-filter queries and attribute definitions on success.
 * @returns A mutation taking the dimension key.
 */
export function useRefreshRowFilterDimension() {
  const api = useApi();
  const invalidate = useInvalidateRowFilters();
  return useMutation({
    mutationFn: (key: string) => api.rowFilters.refreshDimension(key),
    onSuccess: invalidate,
  });
}

/**
 * Dry-runs a seed SQL query without saving (`POST /row-filters/seed-preview`).
 *
 * @remarks Read-only; invalidates nothing.
 * @returns A mutation taking the SQL text and resolving to a {@link SeedPreview}.
 */
export function usePreviewSeed() {
  const api = useApi();
  return useMutation({ mutationFn: (valueSql: string) => api.rowFilters.previewSeed(valueSql) });
}

/**
 * Reconciles the row-filter tag, UDF, and policy with the current dimensions (`POST /row-filters/pack/ensure`).
 *
 * @remarks Invalidates all row-filter queries and attribute definitions on success.
 * @returns A mutation with no variables.
 */
export function useEnsureRowFilterPack() {
  const api = useApi();
  const invalidate = useInvalidateRowFilters();
  return useMutation({
    meta: { busyMessage: "Syncing row-filter pack…" },
    mutationFn: () => api.rowFilters.ensurePack(),
    onSuccess: invalidate,
  });
}

/**
 * Tags a column with a row-filter dimension (`POST /row-filters/attachments`).
 *
 * @remarks Invalidates all row-filter queries and attribute definitions on success.
 * @returns A mutation taking an {@link AttachRowFilterRequest}.
 */
export function useAttachRowFilter() {
  const api = useApi();
  const invalidate = useInvalidateRowFilters();
  return useMutation({
    mutationFn: (body: AttachRowFilterRequest) => api.rowFilters.attach(body),
    onSuccess: invalidate,
  });
}

/**
 * Removes a column's row-filter tag (`DELETE /row-filters/attachments`).
 *
 * @remarks Invalidates all row-filter queries and attribute definitions on success.
 * @returns A mutation taking `{ tableFullName, columnName }`.
 */
export function useDetachRowFilter() {
  const api = useApi();
  const invalidate = useInvalidateRowFilters();
  return useMutation({
    mutationFn: ({ tableFullName, columnName }: { tableFullName: string; columnName: string }) =>
      api.rowFilters.detach(tableFullName, columnName),
    onSuccess: invalidate,
  });
}

/**
 * Fetches all mask rules (`GET /mask-rules`, admin only).
 *
 * @remarks Key: `queryKeys.maskRules`.
 * @returns The query result for {@link MaskRuleList}.
 */
export function useMaskRules() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.maskRules,
    queryFn: ({ signal }) => api.maskRules.list(signal),
  });
}

/**
 * Fetches mask pack sync status and rules (`GET /mask-rules/pack`, admin only).
 *
 * @remarks Key: `queryKeys.maskRulePack`.
 * @param enabled - Set `false` to skip fetching (e.g. for non-admins). Defaults to `true`.
 * @returns The query result for {@link MaskRulePackStatus}.
 */
export function useMaskRulePack(enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.maskRulePack,
    queryFn: ({ signal }) => api.maskRules.packStatus(signal),
    enabled,
  });
}

/**
 * Returns a callback that invalidates every `["mask-rules", ...]` query (rule list and pack status).
 *
 * @returns A function resolving once invalidation completes.
 */
function useInvalidateMaskRules() {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: ["mask-rules"] });
}

/**
 * Creates or replaces a mask rule (`PUT /mask-rules`).
 *
 * @remarks Invalidates all mask-rule queries on success.
 * @returns A mutation taking an {@link UpsertMaskRuleRequest}.
 */
export function useUpsertMaskRule() {
  const api = useApi();
  const invalidate = useInvalidateMaskRules();
  return useMutation({
    mutationFn: (body: UpsertMaskRuleRequest) => api.maskRules.upsert(body),
    onSuccess: invalidate,
  });
}

/**
 * Deletes a mask rule (`DELETE /mask-rules/{ruleKey}`).
 *
 * @remarks Invalidates all mask-rule queries on success.
 * @returns A mutation taking the rule key.
 */
export function useDeleteMaskRule() {
  const api = useApi();
  const invalidate = useInvalidateMaskRules();
  return useMutation({
    mutationFn: (ruleKey: string) => api.maskRules.delete(ruleKey),
    onSuccess: invalidate,
  });
}

/**
 * Adds any missing default builtin mask rules (`POST /mask-rules/seed`).
 *
 * @remarks Invalidates all mask-rule queries on success.
 * @returns A mutation with no variables.
 */
export function useSeedMaskRules() {
  const api = useApi();
  const invalidate = useInvalidateMaskRules();
  return useMutation({
    meta: { busyMessage: "Seeding mask rules…" },
    mutationFn: () => api.maskRules.seed(),
    onSuccess: invalidate,
  });
}

/**
 * Reconciles the mask salt, tag, UC registry, UDF, and policy (`POST /mask-rules/pack/ensure`).
 *
 * @remarks Invalidates all mask-rule queries on success.
 * @returns A mutation with no variables.
 */
export function useEnsureMaskRulePack() {
  const api = useApi();
  const invalidate = useInvalidateMaskRules();
  return useMutation({
    meta: { busyMessage: "Syncing mask pack…" },
    mutationFn: () => api.maskRules.ensurePack(),
    onSuccess: invalidate,
  });
}

/**
 * Rotates the `joinable` mask salt (`POST /mask-rules/salt/rotate`).
 *
 * @remarks Invalidates all mask-rule queries on success.
 * @returns A mutation with no variables.
 */
export function useRotateMaskSalt() {
  const api = useApi();
  const invalidate = useInvalidateMaskRules();
  return useMutation({
    meta: { busyMessage: "Rotating mask salt…" },
    mutationFn: () => api.maskRules.rotateSalt(),
    onSuccess: invalidate,
  });
}

/**
 * Asks the LLM to draft a custom mask expression (`POST /mask-rules/handlers/draft`).
 *
 * @remarks Has no server-side effect; invalidates nothing.
 * @returns A mutation taking a {@link MaskHandlerDraftRequest} and resolving to a {@link MaskHandlerDraft}.
 */
export function useDraftMaskHandler() {
  const api = useApi();
  return useMutation({
    mutationFn: (body: MaskHandlerDraftRequest) => api.maskRules.draftHandler(body),
  });
}

/**
 * Validates a custom mask expression against sample inputs (`POST /mask-rules/handlers/validate`).
 *
 * @remarks Invalidates nothing; a successful result carries the token needed to save the rule.
 * @returns A mutation taking a {@link MaskHandlerValidateRequest} and resolving to a {@link MaskHandlerValidateResult}.
 */
export function useValidateMaskHandler() {
  const api = useApi();
  return useMutation({
    mutationFn: (body: MaskHandlerValidateRequest) => api.maskRules.validateHandler(body),
  });
}

/**
 * Searches tables by name for the Access Explorer (`GET /access-explorer/search`, limit 40).
 *
 * @remarks
 * Key: `["access-explorer", "search", trimmedQuery]`. Only runs when `enabled` is `true` and the
 * trimmed query has at least 2 characters (the backend minimum).
 *
 * @param q - Raw search text; leading and trailing whitespace is ignored.
 * @param enabled - Set `false` to suspend searching. Defaults to `true`.
 * @returns The query result for {@link TableSearchResult}.
 */
export function useTableSearch(q: string, enabled = true) {
  const api = useApi();
  const trimmed = q.trim();
  return useQuery({
    queryKey: ["access-explorer", "search", trimmed],
    queryFn: ({ signal }) => api.accessExplorer.search(trimmed, 40, signal),
    enabled: enabled && trimmed.length >= 2,
  });
}

/**
 * Analyzes how masks and row filters apply to the caller for one table (`POST /access-explorer/analyze`).
 *
 * @remarks Exposed as a mutation so analysis runs on demand; results are not cached and nothing is invalidated.
 * @returns A mutation taking an {@link AnalyzeTableRequest} and resolving to a {@link TableAccessInsight}.
 */
export function useAnalyzeTable() {
  const api = useApi();
  return useMutation({
    mutationFn: (body: AnalyzeTableRequest) =>
      api.accessExplorer.analyze({
        fullName: body.fullName ?? body.tableFullName,
        tableFullName: body.tableFullName ?? body.fullName,
      }),
  });
}

/**
 * Fetches catalogs for the Access Explorer tree (`GET /access-explorer/tree/catalogs`).
 *
 * @remarks Key: `["access-explorer", "tree", "catalogs"]`.
 * @returns The query result for {@link TreeCatalogList}.
 */
export function useTreeCatalogs() {
  const api = useApi();
  return useQuery({
    queryKey: ["access-explorer", "tree", "catalogs"],
    queryFn: ({ signal }) => api.accessExplorer.catalogs(signal),
  });
}

/**
 * Fetches schemas in a catalog for the Access Explorer tree (`GET /access-explorer/tree/schemas`).
 *
 * @remarks Key: `["access-explorer", "tree", "schemas", catalog]`.
 * @param catalog - Catalog name.
 * @param enabled - Typically `true` only while the catalog node is expanded.
 * @returns The query result for {@link TreeSchemaList}.
 */
export function useTreeSchemas(catalog: string, enabled: boolean) {
  const api = useApi();
  return useQuery({
    queryKey: ["access-explorer", "tree", "schemas", catalog],
    queryFn: ({ signal }) => api.accessExplorer.schemas(catalog, signal),
    enabled,
  });
}

/**
 * Fetches tables in a schema for the Access Explorer tree (`GET /access-explorer/tree/tables`).
 *
 * @remarks Key: `["access-explorer", "tree", "tables", catalog, schema]`.
 * @param catalog - Catalog name.
 * @param schema - Schema name.
 * @param enabled - Typically `true` only while the schema node is expanded.
 * @returns The query result for {@link TreeTableList}.
 */
export function useTreeTables(catalog: string, schema: string, enabled: boolean) {
  const api = useApi();
  return useQuery({
    queryKey: ["access-explorer", "tree", "tables", catalog, schema],
    queryFn: ({ signal }) => api.accessExplorer.tables(catalog, schema, signal),
    enabled,
  });
}

/**
 * Fetches the mask/row-filter developer guide as Markdown (`GET /help/flows`).
 *
 * @remarks Key: `queryKeys.helpFlows`. Stale after 10 minutes.
 * @returns The query result for the Markdown string.
 */
export function useHelpFlows() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.helpFlows,
    queryFn: ({ signal }) => api.help.flows(signal),
    staleTime: 10 * 60_000,
  });
}

/**
 * Lists the developer guides shown as Help tabs (`GET /help/docs`).
 *
 * @remarks Key: `queryKeys.helpDocs`. Stale after 10 minutes.
 */
export function useHelpDocs() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.helpDocs,
    queryFn: ({ signal }) => api.help.docs(signal),
    staleTime: 10 * 60_000,
  });
}

/**
 * Fetches one developer guide as Markdown (`GET /help/docs/{slug}`).
 *
 * @param slug - Guide key; the query is disabled while `null`.
 * @remarks Key: `queryKeys.helpDoc(slug)`. Stale after 10 minutes.
 */
export function useHelpDoc(slug: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.helpDoc(slug ?? ""),
    queryFn: ({ signal }) => api.help.doc(slug ?? "", signal),
    enabled: slug !== null,
    staleTime: 10 * 60_000,
  });
}

/**
 * Fetches the generated backend API reference (`GET /help/api-reference`).
 *
 * @param enabled - Only fetch when the API reference view is open.
 * @remarks Key: `queryKeys.helpApiReference`. Stale after 10 minutes.
 */
export function useHelpApiReference(enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.helpApiReference,
    queryFn: ({ signal }) => api.help.apiReference(signal),
    enabled,
    staleTime: 10 * 60_000,
  });
}

/**
 * Fetches built-in and configured policy exceptions (`GET /policy-exceptions`, admin only).
 *
 * @remarks Key: `queryKeys.policyExceptions`.
 * @param enabled - Set `false` to skip fetching (e.g. for non-admins). Defaults to `true`.
 * @returns The query result for {@link PolicyExceptionList}.
 */
export function usePolicyExceptions(enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.policyExceptions,
    queryFn: ({ signal }) => api.policyExceptions.list(signal),
    enabled,
  });
}

/**
 * Adds or updates a policy exception (`PUT /policy-exceptions`).
 *
 * @remarks
 * The backend rebuilds the mask and row-filter packs after saving, so this invalidates
 * `queryKeys.policyExceptions`, `queryKeys.maskRulePack`, and `queryKeys.rowFilterPack` on success.
 *
 * @returns A mutation taking an {@link UpsertPolicyExceptionRequest}.
 */
export function useUpsertPolicyException() {
  const api = useApi();
  const invalidate = useInvalidatePolicyExceptionState();
  return useMutation({
    meta: { busyMessage: "Saving exception…" },
    mutationFn: (body: UpsertPolicyExceptionRequest) => api.policyExceptions.upsert(body),
    onSuccess: invalidate,
  });
}

/**
 * Removes a configured policy exception (`DELETE /policy-exceptions/{id}`).
 *
 * @remarks
 * The backend rebuilds the mask and row-filter packs after deleting, so this invalidates
 * `queryKeys.policyExceptions`, `queryKeys.maskRulePack`, and `queryKeys.rowFilterPack` on success.
 *
 * @returns A mutation taking the exception id.
 */
export function useDeletePolicyException() {
  const api = useApi();
  const invalidate = useInvalidatePolicyExceptionState();
  return useMutation({
    meta: { busyMessage: "Removing exception…" },
    mutationFn: (exceptionId: string) => api.policyExceptions.delete(exceptionId),
    onSuccess: invalidate,
  });
}

/**
 * Returns a callback that invalidates the exception list and both policy pack status queries.
 *
 * @returns A function suitable for a mutation's `onSuccess`.
 */
function useInvalidatePolicyExceptionState() {
  const client = useQueryClient();
  return () => {
    void client.invalidateQueries({ queryKey: queryKeys.policyExceptions });
    void client.invalidateQueries({ queryKey: queryKeys.maskRulePack });
    void client.invalidateQueries({ queryKey: queryKeys.rowFilterPack });
  };
}

/**
 * Rebuilds the mask and row-filter packs with the current exceptions (`POST /policy-exceptions/apply`).
 *
 * @remarks Invalidates `queryKeys.policyExceptions`, `queryKeys.maskRulePack`, and `queryKeys.rowFilterPack` on success.
 * @returns A mutation with no variables, resolving to an {@link ApplyPolicyExceptionsResult}.
 */
export function useApplyPolicyExceptions() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Applying exceptions…" },
    mutationFn: () => api.policyExceptions.apply(),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: queryKeys.policyExceptions });
      void client.invalidateQueries({ queryKey: queryKeys.maskRulePack });
      void client.invalidateQueries({ queryKey: queryKeys.rowFilterPack });
    },
  });
}

/**
 * Loads the recovery Git target settings (`GET /recovery/settings`).
 *
 * @remarks Key: `queryKeys.recoverySettings`.
 * @returns The query result for {@link RecoveryGitSettings}.
 */
export function useRecoverySettings() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.recoverySettings,
    queryFn: ({ signal }) => api.recovery.getSettings(signal),
  });
}

/**
 * Saves the recovery Git target settings (`PUT /recovery/settings`).
 *
 * @returns A mutation taking {@link RecoveryGitSettings}.
 */
export function useSaveRecoverySettings() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Saving recovery settings…" },
    mutationFn: (body: RecoveryGitSettings) => api.recovery.saveSettings(body),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["recovery"] });
    },
  });
}

/**
 * Builds a dry-run recovery export (`POST /recovery/export/preview`). Writes nothing.
 *
 * @returns A mutation returning {@link RecoveryPreview}.
 */
export function usePreviewRecoveryExport() {
  const api = useApi();
  return useMutation({
    meta: { busyMessage: "Building recovery preview…" },
    mutationFn: () => api.recovery.previewExport(),
  });
}

/**
 * Commits the recovery export to the saved Git repository (`POST /recovery/export/push`).
 *
 * @remarks Uses the saved settings and the token stored in the secret scope.
 * @returns A mutation returning {@link RecoveryPushResult}.
 */
export function usePushRecoveryExport() {
  const api = useApi();
  return useMutation({
    meta: { busyMessage: "Pushing recovery export to Git…" },
    mutationFn: () => api.recovery.pushExport(),
  });
}

/**
 * Fetches a recovery snapshot from Git (`POST /recovery/import`). Writes nothing.
 *
 * @returns A mutation returning {@link RecoveryImportPreview}.
 */
export function useImportRecoveryFromGit() {
  const api = useApi();
  return useMutation({
    meta: { busyMessage: "Importing recovery snapshot from Git…" },
    mutationFn: () => api.recovery.importFromGit(),
  });
}

/**
 * Applies a recovery snapshot into app storage (`POST /recovery/recover`).
 *
 * @remarks Re-reads Git; requires confirm=true. Does not restore the joinable salt or sync UC.
 * @returns A mutation returning {@link RecoveryApplyResult}.
 */
export function useRecoverFromGit() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Recovering from Git snapshot…" },
    mutationFn: () => api.recovery.recover({ confirm: true }),
    onSuccess: () => {
      void client.invalidateQueries();
    },
  });
}

/** Wizard choices for the signed-in user (`GET /subscriptions/options`). */
export function useSubscriptionOptions() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.subscriptionOptions,
    queryFn: ({ signal }) => api.subscriptions.options(signal),
  });
}

/** Subscriptions visible to the caller (`GET /subscriptions`). */
export function useSubscriptions() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.subscriptions,
    queryFn: ({ signal }) => api.subscriptions.list(signal),
  });
}

/** Self-service catalog of requestable subscriptions (`GET /subscriptions/catalog`). */
export function useSubscriptionCatalog() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.subscriptionCatalog,
    queryFn: ({ signal }) => api.subscriptions.catalog(signal),
  });
}

/** Submit a self-service join request for a subscription (`POST /subscriptions/catalog/{id}/request`). */
export function useRequestSubscriptionAccess() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    meta: { busyMessage: "Submitting subscription request…" },
    mutationFn: ({ subscriptionId, justification }: { subscriptionId: string; justification: string }) =>
      api.subscriptions.requestJoin(subscriptionId, justification),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: queryKeys.subscriptionCatalog });
      void client.invalidateQueries({ queryKey: queryKeys.myAccessRequests });
      void client.invalidateQueries({ queryKey: queryKeys.approvals });
    },
  });
}

/** One subscription (`GET /subscriptions/{id}`). */
export function useSubscription(subscriptionId: string | undefined) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.subscription(subscriptionId ?? ""),
    queryFn: ({ signal }) => api.subscriptions.get(subscriptionId ?? "", signal),
    enabled: Boolean(subscriptionId),
  });
}

/**
 * Object names for the picker (`GET /subscriptions/browse`).
 *
 * @param kind - Object type to list.
 * @param parent - `catalog` or `catalog.schema` (folder path for workspace folders); null for catalogs.
 * @param enabled - Skip until the parent is chosen.
 */
export function useSubscriptionBrowse(kind: SecurableKind, parent: string | null, enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.subscriptionBrowse(kind, parent),
    queryFn: ({ signal }) => api.subscriptions.browse(kind, parent, signal),
    enabled,
    staleTime: 60_000,
  });
}

/** Preview what a draft reaches (`POST /subscriptions/preview`). */
export function usePreviewSubscription() {
  const api = useApi();
  return useMutation({
    meta: { busyMessage: "Matching objects…" },
    mutationFn: (body: SubscriptionDraft) => api.subscriptions.preview(body),
  });
}

function useInvalidateSubscriptions() {
  const client = useQueryClient();
  return () => {
    void client.invalidateQueries({ queryKey: queryKeys.subscriptions });
  };
}

/** Create or edit a subscription (`POST /subscriptions` or `PUT /subscriptions/{id}`). */
export function useSaveSubscription() {
  const api = useApi();
  const invalidate = useInvalidateSubscriptions();
  return useMutation({
    meta: { busyMessage: "Saving subscription…" },
    mutationFn: ({ id, body }: { id?: string; body: SubscriptionDraft }) =>
      id ? api.subscriptions.update(id, body) : api.subscriptions.create(body),
    onSuccess: invalidate,
  });
}

/** Approve, deny, extend, revoke, or sync one subscription. */
export function useSubscriptionAction() {
  const api = useApi();
  const invalidate = useInvalidateSubscriptions();
  return useMutation({
    meta: { busyMessage: "Updating subscription…" },
    mutationFn: async (
      action:
        | { kind: "approve" | "deny"; id: string; note?: string }
        | { kind: "extend"; id: string; expiresAt: string }
        | { kind: "revoke" | "reactivate" | "sync" | "delete"; id: string },
    ) => {
      switch (action.kind) {
        case "approve":
        case "deny":
          return api.subscriptions.decide(action.id, action.kind === "approve", action.note);
        case "extend":
          return api.subscriptions.extend(action.id, action.expiresAt);
        case "revoke":
          return api.subscriptions.revoke(action.id);
        case "reactivate":
          return api.subscriptions.reactivate(action.id);
        case "sync":
          return api.subscriptions.sync(action.id);
        case "delete":
          return api.subscriptions.delete(action.id);
      }
    },
    onSuccess: invalidate,
  });
}
