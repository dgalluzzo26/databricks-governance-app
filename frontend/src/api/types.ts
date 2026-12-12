/**
 * @file Wire types for the governance backend API.
 *
 * Each interface is a camelCase mirror of a backend pydantic model (`backend/app/models`).
 * Backend `datetime` fields arrive as ISO-8601 strings; optional backend fields arrive as
 * `null` rather than being omitted.
 */

/** The signed-in user as resolved by the backend from the Databricks Apps proxy identity (`GET /me`). */
export interface CurrentUser {
  /** Workspace user name (usually the email address); used as the principal name in assignments and requests. */
  userName: string;
  email: string;
  displayName: string;
  /** Databricks SCIM user id, when the backend could resolve it. */
  userId: string | null;
  /** Workspace group names the user belongs to. */
  groups: string[];
  /** Member of the configured app admin group; unlocks admin-only pages and endpoints. */
  isAdmin: boolean;
  /** Can decide access requests: always `true` for admins, otherwise `true` when the user or one of their groups is a category approver. */
  isApprover: boolean;
  /** Databricks workspace host URL, when known. */
  workspaceHost: string | null;
}

/** Health of the app's primary storage backend. */
export interface StorageHealth {
  /** Storage backend kind (e.g. Lakebase, Delta, or in-memory). */
  backend: string;
  healthy: boolean;
  /** Storage location when healthy, or the error reason when unhealthy. */
  detail: string | null;
}

/** Deployment and configuration summary (`GET /app-info`, admin only). */
export interface AppInfo {
  appName: string;
  version: string;
  workspaceHost: string | null;
  /** How the backend authenticates to Databricks (backend `AUTH_MODE`). */
  authMode: string;
  /** SQL warehouse used for UC queries; `null` when not configured. */
  warehouseId: string | null;
  /** Unity Catalog catalog holding the app's mirror tables and UDFs. */
  appCatalog: string;
  /** Unity Catalog schema holding the app's mirror tables and UDFs. */
  appSchema: string;
  /** Workspace group whose members are app admins. */
  adminGroup: string;
  /** Secret scope holding the admin service principal credentials. */
  adminSecretScope: string;
  /** Whether admin service principal credentials are available. */
  adminSpConfigured: boolean;
  storage: StorageHealth;
}

/** Where an ABAC policy is attached: the metastore itself or a specific catalog. */
export type PolicyScopeKind = "metastore" | "catalog";

/** A governed tag reference on a policy; `value` is `null` when the policy matches on tag key only. */
export interface TagRef {
  key: string;
  value: string | null;
}

/** A `MATCH COLUMNS` entry of an ABAC policy. */
export interface MatchColumnInfo {
  /** Alias the policy uses to refer to the matched column. */
  alias: string;
  /** Tag condition expression the column must satisfy; `null` when unconditional. */
  condition: string | null;
}

/** Column-mask clause of an ABAC policy. */
export interface ColumnMaskInfo {
  /** Fully qualified mask UDF name. */
  functionName: string;
  /** Match-column alias the mask is applied to. */
  onColumn: string;
}

/** Row-filter clause of an ABAC policy. */
export interface RowFilterInfo {
  /** Fully qualified row-filter UDF name. */
  functionName: string;
  /** Match-column aliases passed to the filter function, in order. */
  using: string[];
}

/** Privileges granted or denied by a GRANT/DENY policy. */
export interface GrantDenyInfo {
  privileges: string[];
}

/** A securable (table or column) that satisfies a policy WHEN / MATCH COLUMNS condition. */
export interface AffectedAsset {
  /** Kind of securable, e.g. `TABLE` or `COLUMN`. */
  assetType: string;
  /** Dotted full name (`catalog.schema.table[.column]`). */
  fullName: string;
  catalogName: string | null;
  schemaName: string | null;
  tableName: string | null;
  /** Set only for column-level assets. */
  columnName: string | null;
  /** Tag key that caused the match, when known. */
  matchedTagKey: string | null;
  /** Tag value that caused the match, when known. */
  matchedTagValue: string | null;
}

/** List-view projection of a Unity Catalog ABAC policy. */
export interface PolicySummary {
  id: string;
  name: string;
  /** Upper-case policy type with the `POLICY_TYPE_` prefix stripped (e.g. `COLUMN_MASK`, `ROW_FILTER`), or `UNKNOWN`. */
  policyType: string;
  scopeKind: PolicyScopeKind;
  /** Upper-case securable type the policy is attached to (e.g. `METASTORE`, `CATALOG`). */
  onSecurableType: string;
  /** Full name of the securable the policy is attached to (metastore name for metastore-level policies). */
  onSecurableFullname: string;
  catalogName: string | null;
  /** Upper-case securable type the policy applies to (e.g. `TABLE`); `null` when unspecified. */
  forSecurableType: string | null;
  /** Principals the policy applies to (`TO` clause). */
  toPrincipals: string[];
  /** Principals exempt from the policy (`EXCEPT` clause). */
  exceptPrincipals: string[];
  /** `WHEN` condition SQL, if any. */
  whenCondition: string | null;
  governedTags: TagRef[];
  privileges: string[];
  createdBy: string | null;
}

/** Full policy details, including clauses and the assets it currently matches (`GET /policies/{id}`). */
export interface PolicyDetail extends PolicySummary {
  comment: string | null;
  matchColumns: MatchColumnInfo[];
  /** Present only for column-mask policies. */
  columnMask: ColumnMaskInfo | null;
  /** Present only for row-filter policies. */
  rowFilter: RowFilterInfo | null;
  /** Present only for GRANT policies. */
  grant: GrantDenyInfo | null;
  /** Present only for DENY policies. */
  deny: GrantDenyInfo | null;
  /** Creation time as epoch milliseconds (from the Databricks SDK), when available. */
  createdAt: number | null;
  /** Last-update time as epoch milliseconds (from the Databricks SDK), when available. */
  updatedAt: number | null;
  updatedBy: string | null;
  affectedAssets: AffectedAsset[];
  /** `true` when `affectedAssets` was capped by the backend's asset limit. */
  affectedAssetsTruncated: boolean;
  /** Explanation when the asset list is truncated, skipped, or discovery could not run. */
  affectedAssetsNote: string | null;
}

/** Policies split into metastore-level and catalog-level buckets (`GET /policies`). */
export interface PolicyListResponse {
  metastoreName: string | null;
  metastore: PolicySummary[];
  catalog: PolicySummary[];
  /** Total across both buckets. */
  total: number;
}

/** Optional filters for `GET /policies`; unset or empty values are omitted from the query string. */
export interface PolicyListParams {
  scope?: PolicyScopeKind;
  /** Sent as `policy_type`. */
  policyType?: string;
  catalog?: string;
  /** Free-text search. */
  q?: string;
}

/** Kind of Databricks principal an attribute, approver, or exception targets. */
export type PrincipalKind = "USER" | "GROUP" | "SERVICE_PRINCIPAL";

/** A Unity Catalog governed tag and its allowed values. */
export interface GovernedTagSummary {
  tagKey: string;
  description: string | null;
  /** Allowed values defined by the tag policy (may be a subset; see `valueCount`). */
  values: string[];
  /** Total number of allowed values. */
  valueCount: number;
}

/** Governed tags matching a search (`GET /identity/governed-tags`). */
export interface GovernedTagList {
  tags: GovernedTagSummary[];
  total: number;
  /** `true` when the backend stopped at its result limit. */
  truncated: boolean;
}

/**
 * Where an attribute definition gets its allowed values: live from governed tags, from an
 * admin-maintained list, or from a seed SQL query.
 */
export type ValueSource = "governed_tags" | "free_form" | "sql";

/** An app-managed identity attribute (Unity Catalog cannot attach attributes to identities yet). */
export interface AttributeDefinition {
  /** Attribute key; for governed-tag definitions it defaults to the first governed tag key. */
  key: string;
  description: string | null;
  /** Governed tags whose values back this attribute; empty for free-form and SQL definitions. */
  governedTagKeys: string[];
  valueSource: ValueSource;
  /** Seed query for `valueSource: "sql"`; refreshed into `allowedValues`. `null` for other sources. */
  valueSql: string | null;
  /** Access-path this definition is scoped to (row-filter dimensions). */
  scopePath?: string | null;
  /** Governed tags: resolved live. Free-form / SQL: stored, always including "*". */
  allowedValues: string[];
  createdBy: string | null;
  /** ISO-8601 timestamp. */
  createdAt: string | null;
  updatedBy: string | null;
  /** ISO-8601 timestamp. */
  updatedAt: string | null;
}

/** All attribute definitions (`GET /identity/definitions`). */
export interface AttributeDefinitionList {
  definitions: AttributeDefinition[];
  total: number;
}

/**
 * Body for `PUT /identity/definitions` (create or replace by key).
 *
 * @remarks
 * The backend requires at least one `governedTagKeys` entry for `governed_tags`, a `key` for
 * `free_form`/`sql`, and `valueSql` for `sql`. Lists are trimmed and de-duplicated server-side.
 */
export interface UpsertAttributeDefinitionRequest {
  /** Optional for governed-tag definitions (defaults to the first governed tag key). */
  key?: string | null;
  description?: string | null;
  /** Defaults to `"governed_tags"` on the backend. */
  valueSource?: ValueSource;
  governedTagKeys: string[];
  /** Used for `free_form` definitions. */
  allowedValues?: string[];
  /** Required when `valueSource` is `"sql"`; ignored otherwise. */
  valueSql?: string | null;
}

/** A row-filter dimension: identity attribute + `row_filter` tag **value** (`finance.budget.state`). */
export interface RowFilterDimension {
  /** Path-qualified dimension key; also the `row_filter` tag value and identity attribute key. */
  key: string;
  /** Access-path this dimension is scoped to. */
  accessPath: string | null;
  /** Short filter name (`state`). */
  name: string | null;
  description: string | null;
  valueSource: ValueSource;
  valueSql: string | null;
  allowedValueCount: number;
  /** A few allowed values for display. */
  sampleValues: string[];
  /** Number of table columns currently tagged with this dimension. */
  attachmentCount: number;
}

/** All row-filter dimensions (`GET /row-filters/dimensions`). */
export interface RowFilterDimensionList {
  dimensions: RowFilterDimension[];
  total: number;
}

/** Body for `PUT /row-filters/dimensions` (create or replace by key). */
export interface UpsertRowFilterDimensionRequest {
  /** Access-path value from the data-access vocabulary. */
  accessPath: string;
  /** Short name such as `state`. */
  name: string;
  /** Optional; built as `{accessPath}.{name}` when omitted. */
  key?: string;
  description?: string | null;
  /** Row-filter dimensions cannot be backed by governed tags. */
  valueSource: "free_form" | "sql";
  /** Used for `free_form` dimensions. */
  allowedValues?: string[];
  /** Seed query for `sql` dimensions. */
  valueSql?: string | null;
}

/** Result of dry-running a seed SQL query (`POST /row-filters/seed-preview`). */
export interface SeedPreview {
  /** Distinct values the query returned (possibly a sample). */
  values: string[];
  total: number;
}

/** Sync state of the metastore row-filter "pack": the `row_filter` tag, its UDF, and the ABAC policy. */
export interface RowFilterPackStatus {
  /** Governed tag key used to mark filtered columns (e.g. `row_filter`). */
  tagKey: string;
  /** Values currently allowed on the governed tag. */
  tagValues: string[];
  /** Fully qualified row-filter UDF name. */
  functionName: string;
  policyName: string;
  policyExists: boolean;
  /** The policy's current `MATCH COLUMNS` condition, if the policy exists. */
  policyMatchColumns: string | null;
  /** Principals in the policy's `EXCEPT` clause. */
  policyExceptPrincipals: string[];
  /** Dimension keys the pack should cover. */
  dimensions: string[];
  /** Dimension keys not yet present as governed tag values. */
  missingTagValues: string[];
  /** `true` when tag values, UDF, and policy all match the current dimensions. */
  inSync: boolean;
}

/** Body for `POST /row-filters/attachments`: tag a column so it is filtered by a dimension. */
export interface AttachRowFilterRequest {
  /** `catalog.schema.table`. */
  tableFullName: string;
  columnName: string;
  /** Dimension key (same pattern as {@link UpsertRowFilterDimensionRequest.key}). */
  dimension: string;
}

/** A column tagged with a row-filter dimension. */
export interface RowFilterAttachment {
  /** `catalog.schema.table`. */
  tableFullName: string;
  columnName: string;
  /** Dimension key. */
  dimension: string;
}

/** All row-filter attachments (`GET /row-filters/attachments`). */
export interface RowFilterAttachmentList {
  attachments: RowFilterAttachment[];
  total: number;
}

/** A record that a principal holds one value of an identity attribute. */
export interface IdentityAttributeAssignment {
  assignmentId: string;
  principalName: string;
  principalType: PrincipalKind;
  attributeKey: string;
  /** Held value; `"*"` grants every value (e.g. all rows for a row-filter dimension). */
  attributeValue: string;
  /** How the assignment was created: `MANUAL`, `ACCESS_REQUEST`, or `IDENTITY_POLICY`. */
  source: string;
  grantedBy: string | null;
  justification: string | null;
  /** ISO-8601 expiry; `null` means the assignment never expires. */
  expiresAt: string | null;
  /** ISO-8601 timestamp. */
  createdAt: string;
  /** ISO-8601 revocation time; `null` while not revoked. */
  revokedAt: string | null;
  revokedBy: string | null;
  /** Computed server-side: not revoked and not yet expired. */
  active: boolean;
}

/** A list of attribute assignments. */
export interface AttributeAssignmentList {
  assignments: IdentityAttributeAssignment[];
  total: number;
}

/** Body for `POST /identity/assignments` (admin or path approver grants one value to one principal). */
export interface AssignAttributeRequest {
  principalName: string;
  principalType: PrincipalKind;
  attributeKey: string;
  attributeValue: string;
  justification?: string | null;
  /** ISO-8601 expiry; omit or `null` for no expiry. */
  expiresAt?: string | null;
}

/** One principal in `POST /identity/assignments/bulk`. */
export interface BulkPrincipal {
  principalName: string;
  principalType: PrincipalKind;
}

/** One attribute key/value in `POST /identity/assignments/bulk`. */
export interface BulkAttribute {
  attributeKey: string;
  attributeValue: string;
}

/** Body for `POST /identity/assignments/bulk` (shared justification and expiry). */
export interface BulkAssignRequest {
  principals: BulkPrincipal[];
  attributes: BulkAttribute[];
  justification?: string | null;
  /** ISO-8601 expiry; omit or `null` for no expiry. */
  expiresAt?: string | null;
}

/** One skipped or failed grant from a bulk assign. */
export interface BulkAssignItemResult {
  principalName: string;
  principalType: PrincipalKind;
  attributeKey: string;
  attributeValue: string;
  reason: string;
}

/** Outcome of `POST /identity/assignments/bulk`. */
export interface BulkAssignResult {
  succeeded: IdentityAttributeAssignment[];
  skipped: BulkAssignItemResult[];
  failed: BulkAssignItemResult[];
  totalRequested: number;
}

/** One attribute key the caller may grant (`GET /identity/grantable-attributes`). */
export interface GrantableAttribute {
  key: string;
  /** Paths the caller covers for this key; empty for admins (all values). */
  categories: string[];
}

/** Attribute keys the signed-in admin or approver may grant. */
export interface GrantableAttributeList {
  attributes: GrantableAttribute[];
  total: number;
}

/** Optional filters for `GET /identity/assignments`; sent as snake_case query parameters. */
export interface AssignmentListParams {
  /** Exact principal name (case-insensitive). */
  principalName?: string;
  /** Principals whose name contains this text (case-insensitive); used by the search box. */
  principalSearch?: string;
  principalType?: PrincipalKind;
  attributeKey?: string;
  /** Include revoked and expired assignments (default `false`). */
  includeInactive?: boolean;
}

/** Lifecycle state of an access request. */
export type AccessRequestStatus = "PENDING" | "APPROVED" | "DENIED" | "CANCELLED";
/** Approval inbox entry kind: a new access request, or an expiring assignment due for renewal. */
export type ApprovalItemKind = "REQUEST" | "RENEWAL" | "SUBSCRIPTION_RENEWAL";
/** Who reviews a request: the approvers of its sensitivity category, or app admins as the fallback. */
export type RequestRouteKind = "category_approvers" | "app_admins";

/** A principal who can decide a request, shown to the requester. */
export interface ApproverPreview {
  principalName: string;
  /** Principal kind as a string (typically a {@link PrincipalKind} value). */
  principalType: string;
}

/** A principal allowed to decide requests under an access path. */
export interface CategoryApprover {
  approverId: string;
  /** Stored as `access`; ignored by routing. */
  attributeKey: string;
  /** Access-path prefix; covers data access, sensitivity, and row filters under that path. */
  categoryPath: string;
  principalName: string;
  principalType: PrincipalKind;
  createdBy: string | null;
  /** ISO-8601 timestamp. */
  createdAt: string;
}

/** Category approvers (`GET /identity/category-approvers`). */
export interface CategoryApproverList {
  approvers: CategoryApprover[];
  total: number;
}

/** A principal exempt from every app-managed mask and row-filter policy (added to their `EXCEPT` lists). */
export interface PolicyException {
  /** Stable id; built-in system exceptions use `system:<principalName>`. */
  exceptionId: string;
  principalName: string;
  principalType: PrincipalKind;
  note: string | null;
  createdBy: string | null;
  /** ISO-8601 timestamp. */
  createdAt: string;
  /** `true` for built-in app/admin service principals, which cannot be edited or deleted. */
  system: boolean;
}

/** Built-in plus configured policy exceptions (`GET /policy-exceptions`). */
export interface PolicyExceptionList {
  /** System exceptions first, then configured ones (duplicates of system principals are hidden). */
  exceptions: PolicyException[];
  total: number;
  /** Principal names of the built-in system exceptions. */
  systemPrincipals: string[];
}

/** Body for `PUT /policy-exceptions`. */
export interface UpsertPolicyExceptionRequest {
  principalName: string;
  principalType: PrincipalKind;
  note?: string | null;
}

/** Result of rebuilding the mask and row-filter packs with the current exception list (`POST /policy-exceptions/apply`). */
export interface ApplyPolicyExceptionsResult {
  /** Ordered principal names now in the policies' `EXCEPT` clauses. */
  exceptPrincipals: string[];
  maskPackSynced: boolean;
  rowFilterPackSynced: boolean;
}

/** One USER or GROUP to register as an access-path approver. */
export interface ApproverPrincipal {
  principalName: string;
  principalType: PrincipalKind;
}

/** Body for `PUT /identity/category-approvers`. Values are trimmed and must be non-empty. */
export interface UpsertCategoryApproverRequest {
  /** Ignored; stored as `access`. */
  attributeKey?: string;
  categoryPath: string;
  /** Legacy single principal; folded into `principals` when both are set. */
  principalName?: string | null;
  principalType?: PrincipalKind | null;
  /** Users and/or groups to register for this path. */
  principals?: ApproverPrincipal[];
}

/** A user's request to be granted an identity attribute value (typically a sensitivity path). */
export interface AccessRequest {
  requestId: string;
  requesterName: string;
  attributeKey: string;
  attributeValue: string;
  /** ISO-8601 expiry the requester asked for. */
  requestedExpiresAt: string;
  justification: string;
  status: AccessRequestStatus;
  decidedBy: string | null;
  /** ISO-8601 decision time; `null` while pending. */
  decidedAt: string | null;
  decisionNote: string | null;
  /** ISO-8601 expiry set by the approver; may differ from `requestedExpiresAt`. */
  approvedExpiresAt: string | null;
  /** ISO-8601 timestamp. */
  createdAt: string;
  /** Configured approver category the request routed to (sensitivity requests only). */
  resolvedCategory: string | null;
  routedTo: RequestRouteKind | null;
  /** Principals who can decide this request. */
  approvers: ApproverPreview[];
  /** Friendly label (e.g. subscription display name for subscription join requests). */
  displayLabel?: string | null;
}

/** A list of access requests. */
export interface AccessRequestList {
  requests: AccessRequest[];
  total: number;
}

/** Body for `POST /identity/access-requests`. */
export interface CreateAccessRequestBody {
  /** Defaults to `"sensitivity"` on the backend; lower-cased server-side. */
  attributeKey?: string;
  attributeValue: string;
  /** ISO-8601 expiry; must be in the future. */
  requestedExpiresAt: string;
  justification: string;
}

/** Optional body for approving/denying a request or approving a renewal. */
export interface DecideAccessRequestBody {
  /** ISO-8601 expiry override; omitted means keep the requested (or current) expiry. */
  expiresAt?: string | null;
  /** Decision note, up to 2000 characters. */
  note?: string | null;
}

/**
 * One entry in the caller's approval inbox.
 *
 * @remarks
 * Exactly one of `request` (for `REQUEST`) or `assignment` (for `RENEWAL`) is set.
 */
export interface ApprovalInboxItem {
  kind: ApprovalItemKind;
  request: AccessRequest | null;
  assignment: IdentityAttributeAssignment | null;
  subscriptionId?: string | null;
  displayLabel?: string | null;
  routedTo?: RequestRouteKind | null;
  resolvedCategory: string | null;
  attributeValue: string;
  /** Requester (for requests) or assignment holder (for renewals). */
  principalName: string;
  /** Requested expiry (for requests) or current expiry (for renewals), ISO-8601. */
  expiresAt: string | null;
}

/** Pending requests and due renewals the caller may decide (`GET /identity/approvals`). */
export interface ApprovalInbox {
  items: ApprovalInboxItem[];
  total: number;
}


/** Builtin mask algorithm ids. Custom handlers use their rule key as the handler id. */
export type MaskHandler = "full" | "joinable" | "email" | "phone" | "keep_last_n";
/** Whether a mask rule uses a builtin handler or an admin-authored SQL expression. */
export type MaskRuleKind = "builtin" | "custom";

/**
 * A presentation mask rule: a `mask_rule` tag value mapped to how a denied value is shown.
 *
 * @remarks
 * Authorization (masked vs unmasked) is decided by sensitivity tags; the mask rule only
 * chooses the denied presentation.
 */
export interface MaskRuleDefinition {
  /** Rule key; also the `mask_rule` tag value on columns. */
  ruleKey: string;
  description: string | null;
  kind: MaskRuleKind;
  /** Builtin {@link MaskHandler} id, or the rule key for custom rules. */
  handler: string;
  /** SQL expression over the input `v`, for custom rules; `null` for builtins. */
  expression: string | null;
  /** Handler parameters, e.g. `{ n: 4 }` for `keep_last_n`; empty for other handlers. */
  params: Record<string, unknown>;
  /** ISO-8601 time the custom expression was last validated. */
  validatedAt: string | null;
  updatedBy: string | null;
  /** ISO-8601 timestamp. */
  updatedAt: string | null;
}

/** All mask rules. */
export interface MaskRuleList {
  rules: MaskRuleDefinition[];
  total: number;
}

/**
 * Body for `PUT /mask-rules` (create or replace by rule key).
 *
 * @remarks
 * Custom rules require `expression` and a `validationToken` from a successful
 * validate call. Builtin rules default `handler` to `ruleKey`.
 */
export interface UpsertMaskRuleRequest {
  /** Must match `^[a-z][a-z0-9_]{0,62}$`; lower-cased server-side. */
  ruleKey: string;
  description?: string | null;
  /** Defaults to `"builtin"`. */
  kind?: MaskRuleKind;
  /** Builtin handler id; ignored for custom rules. */
  handler?: MaskHandler | string | null;
  /** Custom SQL expression over `v`; required when `kind` is `"custom"`. */
  expression?: string | null;
  /** Only `n` (1–64, default 4) for `keep_last_n` is honored. */
  params?: Record<string, unknown>;
  /** Token from {@link MaskHandlerValidateResult}; required for custom rules. */
  validationToken?: string | null;
}

/** Body for `POST /mask-rules/handlers/draft`: ask the LLM to write or fix a custom mask expression. */
export interface MaskHandlerDraftRequest {
  /** Natural-language description of the desired mask (3–4000 characters). */
  prompt: string;
  /** Current expression to revise, if any. */
  expression?: string | null;
  /** Validation errors from a previous attempt, fed back to the LLM. */
  errors?: string[];
}

/** An LLM-drafted custom mask expression. */
export interface MaskHandlerDraft {
  expression: string;
  explanation: string;
  /** Suggested sample inputs for validation (at most 10). */
  sampleInputs: string[];
}

/** Body for `POST /mask-rules/handlers/validate`: run an expression against sample inputs on the warehouse. */
export interface MaskHandlerValidateRequest {
  expression: string;
  /** Inputs to test; the backend uses default samples when empty. */
  sampleInputs?: string[];
}

/** Output of a mask expression for one sample input; exactly one of `output`/`error` is meaningful. */
export interface MaskHandlerSampleResult {
  input: string;
  /** Masked value; `null` if the expression returned NULL or errored. */
  output: string | null;
  /** SQL error for this input, if it failed. */
  error: string | null;
}

/** Result of validating a custom mask expression. */
export interface MaskHandlerValidateResult {
  /** `true` when every sample evaluated without error. */
  ok: boolean;
  /** The sanitized expression that was evaluated. */
  expression: string;
  samples: MaskHandlerSampleResult[];
  /** Issued only when `ok`; pass it to {@link UpsertMaskRuleRequest.validationToken} to save a custom rule. */
  validationToken: string | null;
}

/** Sync state of the metastore mask "pack": salt, `mask_rule` tag, `apply_mask_rule` UDF, and ABAC policy. */
export interface MaskingConfigStatus {
  /** Whether the salt used by the `joinable` (hash) handler exists. */
  joinableSaltConfigured: boolean;
  /** Governed tag key used on columns to pick a mask rule (e.g. `mask_rule`). */
  tagKey: string;
  /** Values currently allowed on the governed tag. */
  tagValues: string[];
  /** Rule keys not yet present as governed tag values. */
  missingTagValues: string[];
  policyName: string;
  policyExists: boolean;
  /** Whether the policy passes the column's mask rule to the UDF. */
  policyPassesMaskRule: boolean;
  /** Fully qualified mask UDF name. */
  functionName: string;
  /** Whether the UDF body includes every custom rule's handler. */
  udfInSync: boolean;
  /** `true` when every component is in sync. */
  inSync: boolean;
}

/** Mask pack status plus the current rules (`GET /mask-rules/pack`). */
export interface MaskRulePackStatus {
  config: MaskingConfigStatus;
  rules: MaskRuleDefinition[];
}


/**
 * How the current user sees a column: in the clear, masked, outside any app policy, or
 * returned as NULL by the geometry/geography policies.
 */
export type ColumnAccessState = "unmasked" | "masked" | "not_governed" | "geo_masked";
/** Kind of attribute the Access Explorer suggests requesting. */
export type SuggestedAttributeKind = "sensitivity" | "row_filter" | "data_access";

/** A user or group from the workspace directory (`GET /directory/principals`). */
export interface DirectoryPrincipal {
  name: string;
  displayName: string;
  principalType: PrincipalKind;
  email: string | null;
}

/** Directory search results for the principal picker. */
export interface DirectoryPrincipalList {
  principals: DirectoryPrincipal[];
  total: number;
  truncated: boolean;
}

/** A table matching an Access Explorer search. */
export interface TableSearchHit {
  catalogName: string;
  schemaName: string;
  tableName: string;
}

/** Tables whose `catalog.schema.table` name contains the query (`GET /access-explorer/search`). */
export interface TableSearchResult {
  tables: TableSearchHit[];
  total: number;
}

/** Governance tag values found on a column; each is `null` when the tag is absent. */
export interface ColumnTagMap {
  /** `access_path` tag (first segment of the required sensitivity path). */
  sensitivityCategory: string | null;
  /** `sensitivity` tag (second segment of the required sensitivity path). */
  sensitivity: string | null;
  /** `mask_rule` tag selecting the denied presentation; missing means `full`. */
  maskRule: string | null;
  /** `data_type` governance tag (not the SQL type); geometry/geography route to geo policies. */
  dataType: string | null;
  /** `row_filter` tag naming a row-filter dimension. */
  rowFilter: string | null;
}

/** Per-column explanation of how masking applies to the current user. */
export interface ColumnAccessInsight {
  columnName: string;
  /** SQL data type from `information_schema`, when known. */
  dataType: string | null;
  tags: ColumnTagMap;
  accessState: ColumnAccessState;
  /** `<access_path>.<sensitivity>` the user must hold to unmask; `null` when the column lacks those tags. */
  requiredSensitivityPath: string | null;
  /** Whether the user holds the required sensitivity path (or the column is untagged). */
  userHasAccess: boolean;
  /** Effective mask rule key (`full` when the tag is missing); `null` for ungoverned and geo columns. */
  maskRuleKey: string | null;
  maskHandler: string | null;
  /** {@link MaskRuleKind} as a string. */
  maskKind: string | null;
  maskDescription: string | null;
  /** ABAC policy that governs the column. */
  policyName: string | null;
  notes: string | null;
}

/** Row-filter state of the analyzed table for the current user. */
export interface RowFilterInsight {
  /** Whether a column on the table carries a `row_filter` tag. */
  attached: boolean;
  dimensionKey: string | null;
  columnName: string | null;
  policyName: string | null;
  functionName: string | null;
  /** User holds `"*"` for the dimension and sees every row. */
  userHasWildcard: boolean;
  /** Dimension values the user holds. */
  userValues: string[];
  /** Whether the user will see any rows at all (no assignment means no rows). */
  userCanSeeRows: boolean;
  notes: string | null;
}

/** An attribute the user could request to gain access to masked columns or filtered rows. */
export interface SuggestedAttribute {
  kind: SuggestedAttributeKind;
  attributeKey: string;
  attributeValue: string;
  /** Human-readable explanation of what the attribute would unlock. */
  reason: string;
  /** Whether a request can be submitted now (e.g. `false` when the dimension has no definition yet). */
  requestable: boolean;
  /** `true` when the user already holds this value; the UI shows "Already held" instead of a reviewer. */
  alreadyHeld: boolean;
  /** In-app route that pre-fills the request form, e.g. `/identity?tab=request&key=...&value=...`. */
  requestPath: string | null;
  /** Columns that would be unmasked or unfiltered. */
  columnNames: string[];
  /** Required sensitivity paths this value covers (`["*"]` for row-filter wildcards). */
  coversPaths: string[];
  /** `true` for a broader parent path covering several required leaf paths. */
  isHierarchyParent: boolean;
  routedTo: RequestRouteKind | null;
  resolvedCategory: string | null;
  approvers: ApproverPreview[];
  /** Active subscriptions that already grant table access without holding this attribute. */
  grantedBySubscriptions?: string[];
}

/** A requestable subscription that covers a table in Access Explorer. */
export interface AvailableSubscription {
  subscriptionId: string;
  name: string;
  displayName: string;
  description: string | null;
  expiresAt: string;
  routedTo: RequestRouteKind;
  approvers: ApproverPreview[];
  pendingRequestId: string | null;
}

/** Full Access Explorer analysis of a catalog, schema, or table (`POST /access-explorer/analyze`). */
export interface TableAccessInsight {
  tableFullName: string;
  /** `catalog`, `schema`, or `table`. */
  securableLevel?: "catalog" | "schema" | "table";
  catalogName: string;
  schemaName: string;
  tableName: string;
  /** Unity Catalog table type, e.g. `MANAGED`, `EXTERNAL`, or `VIEW`. */
  tableType?: string;
  columns: ColumnAccessInsight[];
  /** First row-filter insight (or a not-attached placeholder). */
  rowFilter: RowFilterInsight;
  /** Every row-filter dimension in effect; views can inherit several from their sources. */
  rowFilters?: RowFilterInsight[];
  /** Ordered data-access, sensitivity, then row-filter suggestions. */
  suggestions: SuggestedAttribute[];
  /** Active requestable subscriptions covering this table that the user can apply to join. */
  availableSubscriptions?: AvailableSubscription[];
  /** Human-readable summary of the analysis. */
  summary: string;
}

/** Body for `POST /access-explorer/analyze`. */
export interface AnalyzeTableRequest {
  /** `catalog`, `catalog.schema`, or `catalog.schema.table`. Preferred field. */
  fullName?: string;
  /** Legacy alias still accepted by the backend. */
  tableFullName?: string;
}

/** Catalogs for the Access Explorer tree (`GET /access-explorer/tree/catalogs`). */
export interface TreeCatalogList {
  catalogs: { catalogName: string }[];
  total: number;
  /** `true` when the backend stopped at its result limit. */
  truncated: boolean;
}

/** Schemas in one catalog for the Access Explorer tree. */
export interface TreeSchemaList {
  schemas: { catalogName: string; schemaName: string }[];
  total: number;
  /** `true` when the backend stopped at its result limit. */
  truncated: boolean;
}

/** Tables in one schema for the Access Explorer tree; `tableType` is the UC table type (e.g. `MANAGED`, `VIEW`). */
export interface TreeTableList {
  tables: { catalogName: string; schemaName: string; tableName: string; tableType: string }[];
  total: number;
  /** `true` when the backend stopped at its result limit. */
  truncated: boolean;
}

/** Legacy setting; SELECT is table-only so parent/child mismatches are not reported. */
export type DataAccessConflictPolicy = "hold" | "warn";

/** Admin-editable configuration for the data-access group dry-run. */
export interface DataAccessSettings {
  accessTagKey: string;
  /** Ordered governed tag keys that compose the data-access path (e.g. `["domain", "business_unit", "source_system", "dataset"]`). */
  accessTagKeys?: string[];
  /** Ordered governed tag keys that compose the sensitivity suffix (e.g. `["information_type", "data_element"]`). */
  sensitivityTagKeys?: string[];
  reviewTagKey: string;
  reviewTagValue: string;
  /** Governed tag that picks the mask rule on a column (default `mask_rule`). */
  maskRuleTagKey: string;
  /** Governed tag that carries the column data type, e.g. geometry (default `data_type`). */
  dataTypeTagKey: string;
  groupPrefix: string;
  hierarchySeparator: string;
  /** Catalog tag key that enrolls a catalog in the governance perimeter. */
  enrollmentCatalogTagKey: string;
  /** Required value of the enrollment catalog tag. */
  enrollmentCatalogTagValue: string;
  /** @deprecated Ignored; perimeter is enrollment-tag discovery only. */
  allowedCatalogs: string[];
  dataPrivileges: string[];
  intervalMinutes: number;
  /** When false, the background scheduler is paused. */
  scheduleEnabled: boolean;
  /** What each scheduled tick does: plan only, or plan-then-apply. */
  scheduleMode: "dry_run" | "apply";
  conflictPolicy: DataAccessConflictPolicy;
  dryRun: boolean;
  /** Cap on in-flight GRANT/REVOKE statements during apply (workers = size × clusters, up to this). */
  grantConcurrency: number;
  /** Parallel membership resolve and patch workers during apply. */
  membershipConcurrency: number;
  /** Raise the SQL warehouse's max clusters for the grants phase, then return to the baseline. */
  warehouseAutoscale: boolean;
  /** Warehouse max clusters during the grants phase. */
  warehouseMaxClusters: number;
  /** Warehouse max clusters after the grants phase. */
  warehouseBaselineClusters: number;
}

/** App-wide runtime settings (`GET/PUT /app-settings`, admin only). */
export interface AppSettings {
  /**
   * When true, shared Unity Catalog metadata reads (Access Explorer, Attribute Explorer, policy
   * lists, enrolled catalogs) bypass the in-process cache. Intended for demos.
   */
  disableMetadataCache: boolean;
  /** When true, subscriptions created by approvers wait for an app admin. */
  subscriptionsRequireAdminApproval: boolean;
  /** Longest allowed subscription window, in days. */
  subscriptionMaxDays: number;
  /** Schema names (case-insensitive) hidden from Access Explorer's tree browser and search. */
  hiddenSchemas?: string[];
}

/** Settings plus constants the UI needs (`GET /data-access/settings`). */
export interface DataAccessSettingsView {
  settings: DataAccessSettings;
  minIntervalMinutes: number;
  applyAvailable: boolean;
  /** Catalogs currently carrying the enrollment tag (from UC). */
  enrolledCatalogs: string[];
}

/** One Account Admin SP / warehouse capability probe. */
export interface DataAccessReadinessCheck {
  id: string;
  label: string;
  ok: boolean;
  requiredFor: string;
  detail: string | null;
}

/** Rolled-up readiness for dry-run vs apply (`GET /data-access/readiness`). */
export interface DataAccessReadiness {
  dryRunReady: boolean;
  applyReady: boolean;
  checks: DataAccessReadinessCheck[];
  /** Identity definition setup (sensitivity + data-access). */
  setupChecks: DataAccessReadinessCheck[];
  /** True when both required Identity definitions are configured. */
  setupReady: boolean;
}

/** A managed group the dry-run would create or reuse. */
export interface DataAccessPlannedGroup {
  name: string;
  value: string;
  parentGroup: string | null;
  exists: boolean;
}

/** One privilege on one securable for one managed group. */
export interface DataAccessPlannedGrant {
  securableType: string;
  fullName: string;
  principal: string;
  privilege: string;
  reason: string;
}

/** Ancestor grant that would expose a descendant the tags do not allow. */
export interface DataAccessConflict {
  ancestorType: string;
  ancestorName: string;
  ancestorValue: string;
  descendantName: string;
  descendantValue: string | null;
  reason: string;
}

/** Counts for a dry-run / apply plan. */
export interface DataAccessPlanSummary {
  eligibleObjects: number;
  skippedUnreviewed: number;
  uniqueValues: number;
  groupsToCreate: number;
  groupsExisting: number;
  grantsToAdd: number;
  grantsToRevoke: number;
  grantsUnchanged: number;
  membersToAdd: number;
  membersToRemove: number;
  columnTagsToSet?: number;
  conflicts: number;
  invalidValues: number;
}

/** One sensitive column whose missing access-path or data_type tags will be set by sync. */
export interface PlannedColumnTag {
  fullName: string;
  columnName: string;
  tagsToSet: Record<string, string>;
  reason: string;
}

/** Identity-driven membership change for a managed group. */
export interface DataAccessMembershipChange {
  group: string;
  principalName: string;
  principalType: string;
  action: "add" | "remove";
  reason: string;
}

/** Truncated dry-run / apply plan. */
export interface DataAccessPlan {
  summary: DataAccessPlanSummary;
  fingerprint: string;
  groups: DataAccessPlannedGroup[];
  grantsToAdd: DataAccessPlannedGrant[];
  grantsToRevoke: DataAccessPlannedGrant[];
  membershipChanges: DataAccessMembershipChange[];
  columnTagsToSet?: PlannedColumnTag[];
  conflicts: DataAccessConflict[];
  invalidValues: string[];
  truncated: boolean;
  driftSinceLastRun: string[];
  applyErrors: string[];
}

/** Attribute Explorer analyze request / response. */
export type AttributeExplorerKind = "data_access" | "sensitivity" | "row_filter" | "other";
export type AttributeHolderMatch = "exact" | "descendant" | "ancestor" | "related";

export interface AnalyzeAttributeRequest {
  attributeKey: string;
  /** Omit or empty for row-filter overview (all principals + values). */
  attributeValue?: string;
}

export interface AttributeHolder {
  principalName: string;
  principalType: PrincipalKind;
  attributeValue: string;
  match: AttributeHolderMatch;
  expiresAt: string | null;
  assignmentId: string;
}

/** Row-filter overview: one principal with every value they hold. */
export interface AttributePrincipalSummary {
  principalName: string;
  principalType: PrincipalKind;
  values: string[];
  expiresAt: string | null;
}

/** Resource affected by an attribute path (unlocked table, masked column, or filtered column). */
export interface UnlockedTable {
  fullName: string;
  tagValue: string;
  match: AttributeHolderMatch;
  groupName: string | null;
  /** Column carrying a sensitivity or row-filter tag, when applicable. */
  columnName?: string | null;
}

export interface AttributeExplorerResult {
  attributeKey: string;
  attributeValue: string;
  kind: AttributeExplorerKind;
  groupName: string | null;
  parentGroup: string | null;
  holders: AttributeHolder[];
  principals: AttributePrincipalSummary[];
  tables: UnlockedTable[];
  note: string | null;
}

export interface GroupMembersRequest {
  groupName: string;
  attributeKey?: string | null;
  attributeValue?: string;
  maxDepth?: number;
}

export interface GroupDirectMember {
  id: string;
  displayName: string;
  principalName: string;
  kind: PrincipalKind;
}

export interface EffectiveGroupMember {
  id: string;
  displayName: string;
  principalName: string;
  kind: PrincipalKind;
  viaPaths: string[][];
}

export interface GroupMembersResult {
  groupName: string;
  found: boolean;
  directMembers: GroupDirectMember[];
  effectiveMembers: EffectiveGroupMember[];
  maxDepthReached: boolean;
  cyclesDetected: string[];
  truncated: boolean;
}

/** One of the caller's groups on Identity → My access. */
export interface MyAccessGroup {
  name: string;
  attributeCount: number;
}

/** One effective attribute on Identity → My access. */
export interface MyAccessAttribute {
  assignmentId: string;
  attributeKey: string;
  attributeValue: string;
  kind: AttributeExplorerKind;
  principalType: PrincipalKind;
  principalName: string;
  expiresAt: string | null;
  accessStatus?: AccessStatus | null;
}

/** Personal access overview (`GET /identity/my-access`). */
export interface MyAccessSnapshot {
  groups: MyAccessGroup[];
  attributes: MyAccessAttribute[];
  groupCount: number;
  attributeCount: number;
  directAttributeCount: number;
  inheritedAttributeCount: number;
  dataAccessReadyCount: number;
  subscriptions: MyAccessSubscription[];
  subscriptionCount: number;
}

/** A subscription the caller is a subject of, directly or through a group. */
export interface MyAccessSubscription {
  subscriptionId: string;
  name: string;
  displayName: string;
  groupName: string;
  phase: SubscriptionPhase;
  startsAt: string;
  expiresAt: string;
  /** "Direct" or the group the caller belongs to. */
  via: string;
  resources: SubscriptionResource[];
  /** Grants held at the last sync; empty when the subscription is not in effect. */
  grants: SubscriptionGrant[];
  matchedObjects: number;
  lastSyncedAt: string | null;
  syncOk: boolean | null;
}

/** Request body for `POST /identity/my-access/resources`. */
export interface MyAccessResourcesRequest {
  attributeKey: string;
  attributeValue: string;
}

/** Resources unlocked/filtered by one held attribute. */
export interface MyAccessResources {
  attributeKey: string;
  attributeValue: string;
  kind: AttributeExplorerKind;
  tables: UnlockedTable[];
}

/** Who may see a help guide (Help UI filters by effective role / View as). */
export type HelpAudience = "user" | "approver" | "admin";

/** One guide listed by `GET /help/docs`. */
export interface HelpDoc {
  slug: string;
  title: string;
  description: string;
  sourcePath: string;
  /** Roles that see this guide; Help filters with the effective user. */
  audiences: HelpAudience[];
}

/** Guides available in the Help page, in display order. */
export interface HelpDocList {
  docs: HelpDoc[];
}

/** Minimum caller role an endpoint requires. */
export type EndpointAccess = "public" | "user" | "admin";

/** A path or query parameter of a backend endpoint. */
export interface ApiParameter {
  name: string;
  location: "path" | "query";
  required: boolean;
  type: string;
  description: string | null;
}

/** One backend route, generated from the FastAPI route table. */
export interface ApiEndpoint {
  method: string;
  path: string;
  tag: string;
  summary: string;
  description: string;
  access: EndpointAccess;
  requestBody: string | null;
  responseModel: string | null;
  parameters: ApiParameter[];
  handler: string;
}

/** Every `/api` endpoint (`GET /help/api-reference`). */
export interface ApiReference {
  endpoints: ApiEndpoint[];
}

/** Paginated sync history (`GET /data-access/runs`). */
export interface DataAccessRunList {
  runs: DataAccessRun[];
  total: number;
  page: number;
  pageSize: number;
  mode: "dry_run" | "apply" | null;
  retentionDays: number;
}

/** One stored dry-run execution (`GET/POST /data-access/runs`). */
export interface DataAccessRun {
  runId: string;
  status: "running" | "success" | "failed";
  trigger: "schedule" | "user";
  mode: string;
  startedAt: string;
  finishedAt: string | null;
  triggeredBy: string;
  error: string | null;
  summary: DataAccessPlanSummary | null;
  plan: DataAccessPlan | null;
  fingerprint: string | null;
  /** Wall-clock seconds from start to finish; null while running. */
  durationSeconds?: number | null;
}

/** Git target for recovery exports. The token is never sent to the browser; only its secret key name. */
export interface RecoveryGitSettings {
  repoUrl: string;
  branch: string;
  pathPrefix: string;
  username: string;
  tokenSecretKey: string;
  /** When true, the app pushes on ``intervalHours`` (requires a configured repo). */
  scheduleEnabled: boolean;
  /** Hours between scheduled pushes (1–24; default 24 = nightly). */
  intervalHours: number;
  /** When the last successful scheduled push finished (read-only). */
  lastScheduledSuccessAt?: string | null;
  /** When the last scheduled attempt started (read-only). */
  lastScheduledAttemptAt?: string | null;
  /** Error from the last failed scheduled attempt, if any (read-only). */
  lastScheduledError?: string | null;
  /** Commit SHA from the last successful scheduled push (read-only). */
  lastScheduledCommitSha?: string | null;
  /** Whether that success wrote a new commit (read-only). */
  lastScheduledCommitted?: boolean | null;
}

/** One YAML file a recovery push would commit. */
export interface RecoveryFile {
  path: string;
  records: number;
  content: string;
}

/** Dry-run recovery export (`POST /recovery/export/preview`). */
export interface RecoveryPreview {
  generatedAt: string;
  generatedBy: string;
  target: string;
  git: RecoveryGitSettings;
  files: RecoveryFile[];
  warnings: string[];
}

/** Result of pushing the export to Git (`POST /recovery/export/push`). The token is never included. */
export interface RecoveryPushResult {
  pushedAt: string;
  pushedBy: string;
  target: string;
  commitSha: string;
  committed: boolean;
  branchCreated: boolean;
  files: number;
}

/** Current app occupancy used to warn before recover. */
export interface RecoveryOccupancy {
  appHasState: boolean;
  definitions: number;
  assignments: number;
  approvers: number;
  maskRules: number;
  policyExceptions: number;
  subscriptions: number;
  dataAccessConfigured: boolean;
  summary: string;
}

/** Summary of the imported manifest.yaml. */
export interface RecoveryManifestSummary {
  version?: number | null;
  generatedAt?: string | null;
  generatedBy?: string | null;
}

/** Dry-run import from Git (`POST /recovery/import`). Writes nothing. */
export interface RecoveryImportPreview {
  importedAt: string;
  importedBy: string;
  source: string;
  commitSha: string;
  files: RecoveryFile[];
  warnings: string[];
  occupancy: RecoveryOccupancy;
  manifest: RecoveryManifestSummary;
}

/** Body for `POST /recovery/recover`. */
export interface RecoveryApplyRequest {
  confirm: boolean;
}

/** Counts written by recover. */
export interface RecoveryApplyCounts {
  definitions: number;
  assignments: number;
  approvers: number;
  maskRules: number;
  policyExceptions: number;
  subscriptions: number;
  appSettings: number;
  dataAccess: number;
}

/** Result of applying an imported snapshot (`POST /recovery/recover`). */
export interface RecoveryApplyResult {
  appliedAt: string;
  appliedBy: string;
  source: string;
  commitSha: string;
  counts: RecoveryApplyCounts;
  warnings: string[];
  appHadState: boolean;
}

/** Headline KPIs for the data-access analytics window (`GET /data-access/analytics`). */
export interface DataAccessAnalyticsKpis {
  totalRuns: number;
  successRuns: number;
  failedRuns: number;
  runningRuns: number;
  /** Successes over finished runs, 0..1; null when nothing finished. */
  successRate: number | null;
  avgDurationSeconds: number | null;
  lastSuccessAt: string | null;
  lastFailureAt: string | null;
  distinctFingerprints: number;
  /** Times the desired state changed between consecutive successful runs of the same mode. */
  fingerprintChanges: number;
}

/** One UTC day and mode of sync activity. */
export interface DataAccessAnalyticsDay {
  day: string;
  mode: "dry_run" | "apply";
  runs: number;
  success: number;
  failed: number;
  grantsAdded: number;
  grantsRevoked: number;
  membersAdded: number;
  membersRemoved: number;
  avgDurationSeconds: number | null;
}

/** A recent failed sync. */
export interface DataAccessAnalyticsFailure {
  runId: string;
  mode: "dry_run" | "apply";
  startedAt: string;
  triggeredBy: string;
  error: string | null;
}

/** How often one desired-state fingerprint appeared across successful runs. */
export interface DataAccessAnalyticsFingerprint {
  fingerprint: string;
  runs: number;
  firstSeen: string;
  lastSeen: string;
}

/** Dashboard payload for data-access sync analytics (`GET /data-access/analytics`). */
export interface DataAccessAnalytics {
  days: number;
  generatedAt: string;
  kpis: DataAccessAnalyticsKpis;
  daily: DataAccessAnalyticsDay[];
  failures: DataAccessAnalyticsFailure[];
  fingerprints: DataAccessAnalyticsFingerprint[];
}

/**
 * One page of rows from a data-access SQL view (`GET /data-access/analytics/runs` or
 * `/analytics/grants`). Rows are keyed by camelCase column name.
 */
export interface DataAccessViewPage {
  rows: Record<string, unknown>[];
  total: number;
  page: number;
  pageSize: number;
  /** View the rows came from, e.g. `data_access_runs_v`. */
  source: string;
  /** False when the backend has no SQL views (memory or Delta storage). */
  available: boolean;
  detail: string | null;
}

/** One kind of change the data-access sync still has to make. */
export type GapKind =
  | "group_create"
  | "group_nest"
  | "member_add"
  | "member_remove"
  | "grant_add"
  | "grant_revoke";

/** Pending until the next apply; failed when the last apply tried and errored. */
export type GapStatus = "pending" | "failed";

/** One outstanding change between desired and actual data-access state. */
export interface GapItem {
  itemKey: string;
  kind: GapKind;
  status: GapStatus;
  groupName: string | null;
  principalName: string | null;
  principalType: string | null;
  securableType: string | null;
  fullName: string | null;
  privilege: string | null;
  value: string | null;
  reason: string;
  error: string | null;
  runId: string | null;
  computedAt: string;
}

/** When the outstanding-work list was last computed. */
export interface GapMeta {
  runId: string;
  mode: "dry_run" | "apply";
  computedAt: string;
  tablesTracked: number;
  /** True when that run took the first tag snapshot, so no tag changes exist yet. */
  tagBaseline: boolean;
}

/** Outstanding item counts by kind (`GET /data-access/pending`). */
export interface PendingCounts {
  groupCreate: number;
  groupNest: number;
  memberAdd: number;
  memberRemove: number;
  grantAdd: number;
  grantRevoke: number;
  failed: number;
  expiredSinceSync: number;
}

/** Tag changes detected by the last sync. */
export interface TagChangeCounts {
  newlyEligible: number;
  noLongerEligible: number;
  valueChanged: number;
}

/** Headline view of what the data-access sync still has to do. */
export interface PendingSummary {
  meta: GapMeta | null;
  counts: PendingCounts;
  tagChanges: TagChangeCounts;
  total: number;
}

/** One page of outstanding items (`GET /data-access/pending/items`). */
export interface GapItemPage {
  items: GapItem[];
  total: number;
  page: number;
  pageSize: number;
}

/** How a table's data-access tagging changed between syncs. */
export type TagChangeKind = "newly_eligible" | "no_longer_eligible" | "value_changed";

/** One table whose tagging changed since the previous sync. */
export interface TagChange {
  runId: string;
  detectedAt: string;
  fullName: string;
  change: TagChangeKind;
  oldValue: string | null;
  newValue: string | null;
}

/** One page of tag changes (`GET /data-access/tag-changes`). */
export interface TagChangePage {
  items: TagChange[];
  total: number;
  page: number;
  pageSize: number;
}

/** Whether the assignee is in the assignment's `dac_*` group. */
export type MembershipState =
  | "member"
  | "pending_sync"
  | "failed"
  | "orphaned"
  | "removal_pending"
  | "removed"
  | "not_applicable"
  | "unknown";

/** Whether groups, nesting, and grants under the assignment's path are in place. */
export type StructureState = "ready" | "pending_sync" | "not_applicable" | "unknown";

/** Whether one data-access assignment actually gives access yet. */
export interface AccessStatus {
  assignmentId: string;
  principalName: string;
  value: string;
  groupName: string | null;
  membership: MembershipState;
  structure: StructureState;
  detail: string;
}

/** Access status for a set of data-access assignments. */
export interface AccessStatusList {
  statuses: AccessStatus[];
}

/** Which resource a performance recommendation is about. */
export type PerformanceTarget = "app" | "lakebase" | "warehouse" | "none";

/** How urgent a performance recommendation is. */
export type PerformanceSeverity = "info" | "warning" | "critical";

/** Headline numbers for the health-monitor window (`GET /performance/summary`). */
export interface PerformanceKpis {
  totalRequests: number;
  slowRequests: number;
  errorRequests: number;
  /** Slow over total, 0..1; null with no traffic. */
  slowRate: number | null;
  p95Ms: number | null;
  /** Share of slow-request time spent on the SQL warehouse, 0..1. */
  warehouseShare: number | null;
  /** Share of slow-request time spent on Lakebase, 0..1. */
  lakebaseShare: number | null;
  /** Share of slow-request time in the app itself (including Databricks REST calls), 0..1. */
  appShare: number | null;
  peakConcurrency: number;
}

/** Latency statistics for one API activity over the window. */
export interface PerformanceActivity {
  activity: string;
  method: string;
  route: string;
  expectedMs: number;
  count: number;
  errorCount: number;
  slowCount: number;
  avgMs: number;
  p50Ms: number;
  p95Ms: number;
  maxMs: number;
  avgWarehouseMs: number;
  avgLakebaseMs: number;
  avgAppMs: number;
}

/** Hourly roll-up across all activities. */
export interface PerformanceHour {
  hour: string;
  count: number;
  slowCount: number;
  p95Ms: number;
  avgWarehouseMs: number;
  avgLakebaseMs: number;
  avgAppMs: number;
  peakConcurrency: number;
}

/** One sizing recommendation derived from slow-request attribution. */
export interface PerformanceRecommendation {
  target: PerformanceTarget;
  severity: PerformanceSeverity;
  title: string;
  detail: string;
}

/** Health-monitor payload for the window (`GET /performance/summary`). */
export interface PerformanceSummary {
  hours: number;
  generatedAt: string;
  kpis: PerformanceKpis;
  activities: PerformanceActivity[];
  hourly: PerformanceHour[];
  recommendations: PerformanceRecommendation[];
}

/** One slow request (slower than its activity's expected time). */
export interface PerformanceSlowRequest {
  recordedAt: string;
  activity: string;
  method: string;
  route: string;
  statusCode: number;
  durationMs: number;
  expectedMs: number;
  warehouseMs: number;
  lakebaseMs: number;
  appMs: number;
  userName: string | null;
}

/** One page of slow requests, newest first (`GET /performance/slow-requests`). */
export interface PerformanceSlowRequestPage {
  items: PerformanceSlowRequest[];
  total: number;
  page: number;
  pageSize: number;
}

/** Current sizing of one resource (`GET /performance/capacity`). */
export interface PerformanceCapacitySetting {
  target: PerformanceTarget;
  name: string;
  size: string | null;
  autoscaling: string | null;
  detail: string | null;
  available: boolean;
}

/** App, Lakebase, and warehouse sizing (`GET /performance/capacity`). */
export interface PerformanceCapacity {
  settings: PerformanceCapacitySetting[];
}

/** Lifecycle of a tracked task. */
export type TaskStatus = "running" | "succeeded" | "failed";

/** Lifecycle of one task step. */
export type TaskStepStatus = "running" | "done" | "failed";

/** One step of a tracked task, in start order. `depth` is 1 for steps started inside another. */
export interface TaskStep {
  name: string;
  status: TaskStepStatus;
  startedAt: string;
  finishedAt: string | null;
  detail: string | null;
  depth: number;
}

/** One tracked multi-step operation (inline request or followed Job run). */
export interface TaskRecord {
  taskId: string;
  kind: string;
  title: string;
  actor: string;
  status: TaskStatus;
  steps: TaskStep[];
  startedAt: string;
  finishedAt: string | null;
  updatedAt: string;
  errorCode: string | null;
  errorMessage: string | null;
  requestId: string | null;
  link: string | null;
  summary: string | null;
  durationSeconds: number | null;
}

/** A page of tasks with window-wide running and failed counts. */
export interface TaskPage {
  items: TaskRecord[];
  total: number;
  page: number;
  pageSize: number;
  running: number;
  failed: number;
}

/** One stored API request (activity panel errors and admin request history). */
export interface RequestRecord {
  recordedAt: string;
  method: string;
  route: string;
  activity: string;
  statusCode: number;
  ok: boolean;
  durationMs: number;
  userName: string | null;
  requestId: string | null;
  errorCode: string | null;
  errorMessage: string | null;
}

/** A page of requests with window-wide success and failure counts. */
export interface RequestPage {
  items: RequestRecord[];
  total: number;
  page: number;
  pageSize: number;
  succeeded: number;
  failed: number;
}

/** The signed-in user's own tasks and failed requests (`GET /activity`). */
export interface ActivityFeed {
  tasks: TaskPage;
  errors: RequestPage;
}

/** Status filter for the admin request history. */
export type RequestStatusFilter = "all" | "succeeded" | "failed";

/** One UTC day of app cost in USD, by billing source (list prices). */
export interface AppCostDay {
  usageDate: string;
  /** Always-on Databricks Apps compute for this app. */
  appUsd: number;
  /** Dedicated SQL warehouse, all hours of the day. */
  warehouseUsd: number;
  /** Data-access sync job compute. */
  jobUsd: number;
  /** Lakebase Postgres for this app's endpoint. */
  lakebaseUsd: number;
}

/** App cost report (`GET /performance/app-cost`). Amounts are list prices, not invoice amounts. */
export interface AppCostReport {
  available: boolean;
  detail: string | null;
  appName: string;
  dedicatedWarehouseId: string | null;
  /** Billing endpoint_id for this app's Lakebase (e.g. ep-…), when known. */
  lakebaseEndpointId?: string | null;
  days: number;
  generatedAt: string;
  /** App compute so far today (partial day). */
  todayAppUsd: number;
  /** App compute over the last seven UTC days, today included. */
  appUsdLast7Days: number;
  /** Average app compute per day that has usage; null when there is none. */
  appUsdPerActiveDay: number | null;
  /** Lakebase list-price spend so far today. */
  todayLakebaseUsd: number;
  /** Lakebase spend over the last seven UTC days. */
  lakebaseUsdLast7Days: number;
  /** Finished sync runs (dry-run and apply) in the window. */
  syncCount: number;
  /** Warehouse and job cost that falls inside those runs' start and finish times. */
  syncUsd: number;
  /** `syncUsd / syncCount`; null with no syncs. */
  avgUsdPerSync: number | null;
  /** Usage records with no list price (counted as $0). */
  unpricedRecords: number;
  lagNote: string;
  daily: AppCostDay[];
}

/**
 * Server-side sort and column filters for paged tables. Sent as `sort`, `direction`, and
 * `filters` (JSON object of column key to text). Blank filters are not sent.
 */
export interface TableQueryParams {
  /** Column key from the endpoint's whitelist; omit for the default order. */
  sort?: string;
  direction?: "asc" | "desc";
  /** Case-insensitive "contains" text per column key. */
  filters?: Record<string, string>;
}

/** Headline usage metrics over a time window (`GET /usage-analytics/overview`). */
export interface UsageKpis {
  totalTableReads: number;
  activeUsers: number;
  tablesAccessed: number;
  sensitiveColumnReads: number;
  clearReads: number;
  maskedReads: number;
  exemptReads: number;
}

/** Metadata from the latest usage rollup run. */
export interface UsageLastRun {
  runId: string;
  status: string;
  finishedAt: string | null;
  dataAsOf: string | null;
  windowStart: string | null;
  windowEnd: string | null;
  readEvents: number;
  catalogs: string[];
}

/** One day of usage metrics for trend charts. */
export interface UsageDailyPoint {
  date: string;
  reads: number;
  distinctUsers: number;
  clearReads: number;
  maskedReads: number;
}

/** Aggregated usage for one table in an enrolled catalog. */
export interface UsageTableSummary {
  tableFullName: string;
  catalogName: string;
  schemaName: string;
  tableName: string;
  reads: number;
  distinctUsers: number;
  lastReadAt: string | null;
}

/** Aggregated usage for one user across enrolled tables. */
export interface UsageUserSummary {
  userName: string;
  reads: number;
  distinctTables: number;
  lastReadAt: string | null;
}

/** Aggregated reads for one sensitivity path, with access mode breakdown. */
export interface UsageSensitiveSummary {
  sensitivityPath: string;
  reads: number;
  clearReads: number;
  maskedReads: number;
  exemptReads: number;
  distinctUsers: number;
  distinctTables: number;
}

/** Full overview payload for the Usage analytics tab (`GET /usage-analytics/overview`). */
export interface UsageOverview {
  available: boolean;
  detail: string | null;
  /** Backend error code when the overview could not load (e.g. `warehouse_unavailable`). */
  errorCode?: string | null;
  days: number;
  generatedAt: string;
  kpis: UsageKpis;
  lastRun: UsageLastRun | null;
  dailyTrends: UsageDailyPoint[];
  topTables: UsageTableSummary[];
  topUsers: UsageUserSummary[];
  sensitiveBreakdown: UsageSensitiveSummary[];
}

export interface UsageTableList {
  tables: UsageTableSummary[];
  total: number;
}

export interface UsageUserList {
  users: UsageUserSummary[];
  total: number;
}

export interface UsageColumnSummary {
  columnName: string;
  sensitivityPath: string | null;
  accessMode: string;
  reads: number;
  distinctUsers: number;
  lastReadAt: string | null;
}

export interface UsageUserTableSummary {
  userName: string;
  reads: number;
  lastReadAt: string | null;
}

export interface UsageRecentReadEvent {
  eventTime: string;
  userName: string;
  entityType: string | null;
  directAccess: boolean;
}

export interface UsageTableDetail {
  tableFullName: string;
  days: number;
  reads: number;
  distinctUsers: number;
  lastReadAt: string | null;
  users: UsageUserTableSummary[];
  columns: UsageColumnSummary[];
  recentReads: UsageRecentReadEvent[];
}

export interface UsageRefreshResponse {
  started: boolean;
  message: string;
  jobId: string | null;
  runId: string | null;
}


/** One grant behind a holder: a direct USER assignment or a GROUP the user belongs to. */
export interface AccessGrant {
  viaType: string;
  viaPrincipal: string;
  heldValue: string;
}

/** One user who holds access to a governed table, with reads in the window. */
export interface AccessHolder {
  userName: string;
  grants: AccessGrant[];
  reads: number;
  lastReadAt: string | null;
  used: boolean;
}

/** Access vs usage for one governed table. */
export interface AccessTableSummary {
  tableFullName: string;
  catalogName: string;
  schemaName: string;
  tableName: string;
  tagValue: string;
  holders: number;
  holdersWithReads: number;
  unusedHolders: number;
  readersWithoutAccess: number;
  reads: number;
  lastReadAt: string | null;
}

/** Governed tables with access and usage counts. */
export interface AccessTableList {
  asOf: string | null;
  days: number;
  tables: AccessTableSummary[];
  total: number;
}

/** Holders and reader gaps for one governed table. */
export interface AccessTableDetail {
  tableFullName: string;
  tagValue: string;
  days: number;
  asOf: string | null;
  holders: AccessHolder[];
  readersWithoutAccess: UsageUserTableSummary[];
}

/** A holder with no reads in the window on one governed table. */
export interface AccessUnusedItem {
  tableFullName: string;
  tagValue: string;
  userName: string;
  grants: AccessGrant[];
}

/** Holders with unused access. */
export interface AccessUnusedList {
  days: number;
  total: number;
  items: AccessUnusedItem[];
}

/** A user with reads on a governed table who holds no assigned grant there. */
export interface AccessNoAccessItem {
  tableFullName: string;
  userName: string;
  reads: number;
  lastReadAt: string | null;
}

/** Reads without assigned access. */
export interface AccessNoAccessList {
  days: number;
  total: number;
  items: AccessNoAccessItem[];
}

/** Decision state of a subscription. */
export type SubscriptionStatus = "PENDING_APPROVAL" | "APPROVED" | "DENIED" | "REVOKED";

/** Status combined with the time window. */
export type SubscriptionPhase =
  | "PENDING_APPROVAL"
  | "SCHEDULED"
  | "ACTIVE"
  | "EXPIRING"
  | "EXPIRED"
  | "DENIED"
  | "REVOKED";

/** Object types a subscription can grant on. */
export type SecurableKind =
  | "CATALOG"
  | "SCHEMA"
  | "TABLE"
  | "VOLUME"
  | "FUNCTION"
  | "MODEL"
  | "EXTERNAL_LOCATION"
  | "WORKSPACE_FOLDER"
  | "DASHBOARD"
  | "GENIE_SPACE"
  | "APP"
  | "SQL_WAREHOUSE";

/** Named privilege bundle; CUSTOM uses the explicit list. */
export type PrivilegePreset = "READ" | "BUILD" | "VOLUME_READ_WRITE" | "ADMIN" | "CUSTOM";

/** One governed-tag test in a tag-match resource. */
export interface TagCondition {
  tagKey: string;
  values: string[];
  /** PREFIX matches the value or anything under it; EXACT matches the value only. */
  match: "PREFIX" | "EXACT";
}

/** What a subscription reaches and with which privileges. */
export interface SubscriptionResource {
  selector: "OBJECT" | "TAG_MATCH";
  securableKind?: SecurableKind | null;
  fullName?: string | null;
  /** Display name for objects picked by ID (dashboards, Genie spaces, warehouses). */
  label?: string | null;
  conditions: TagCondition[];
  levels: SecurableKind[];
  preset: PrivilegePreset;
  privileges: string[];
}

/** A principal covered by a subscription. */
export interface SubscriptionSubject {
  principalName: string;
  principalType: PrincipalKind;
}

/** An Identity attribute value the subscription group holds while active. */
export interface ConferredAttribute {
  attributeKey: string;
  attributeValue: string;
}

/** One grant the engine holds for a subscription group. */
export interface SubscriptionGrant {
  securableKind: SecurableKind;
  fullName: string;
  privilege: string;
}

/** Outcome of the last engine run for one subscription. */
export interface SubscriptionSyncState {
  syncedAt: string;
  ok: boolean;
  active: boolean;
  matchedObjects: number;
  grants: SubscriptionGrant[];
  members: number;
  grantsAdded: number;
  grantsRevoked: number;
  membersAdded: number;
  membersRemoved: number;
  errors: string[];
}

/** User or group designated to approve self-service join requests for a subscription. */
export interface SubscriptionApprover {
  principalName: string;
  principalType: "USER" | "GROUP";
}

/** A time-boxed access bundle owned by one account group. */
export interface Subscription {
  subscriptionId: string;
  name: string;
  displayName: string;
  description: string | null;
  groupName: string;
  status: SubscriptionStatus;
  phase: SubscriptionPhase;
  startsAt: string;
  expiresAt: string;
  reviewExempt: boolean;
  requestable?: boolean;
  approvers?: SubscriptionApprover[];
  subjects: SubscriptionSubject[];
  resources: SubscriptionResource[];
  attributes: ConferredAttribute[];
  createdBy: string;
  createdAt: string;
  updatedAt: string;
  decidedBy: string | null;
  decidedAt: string | null;
  decisionNote: string | null;
  revokedBy: string | null;
  revokedAt: string | null;
  lastSync: SubscriptionSyncState | null;
}

/** Body to create or edit a subscription. */
export interface SubscriptionDraft {
  name: string;
  displayName: string;
  description?: string | null;
  startsAt?: string | null;
  expiresAt: string;
  reviewExempt: boolean;
  requestable?: boolean;
  approvers?: SubscriptionApprover[];
  subjects: SubscriptionSubject[];
  resources: SubscriptionResource[];
  attributes: ConferredAttribute[];
}

/** Self-service catalog entry for a requestable subscription. */
export interface SubscriptionCatalogItem {
  subscriptionId: string;
  name: string;
  displayName: string;
  description: string | null;
  phase: SubscriptionPhase;
  startsAt: string;
  expiresAt: string;
  resources: SubscriptionResource[];
  attributes: ConferredAttribute[];
  matchedObjects: string[];
  approvers: SubscriptionApprover[];
  routedTo: RequestRouteKind;
  isMember: boolean;
  pendingRequestId: string | null;
}

/** Requestable subscriptions returned by `GET /subscriptions/catalog`. */
export interface SubscriptionCatalogList {
  items: SubscriptionCatalogItem[];
  total: number;
}

/** Subscriptions visible to the caller. */
export interface SubscriptionList {
  subscriptions: Subscription[];
  total: number;
}

/** One object a draft resolves to. */
export interface MatchedObject {
  securableKind: SecurableKind;
  fullName: string;
  label?: string | null;
  privileges: string[];
  accessPath: string | null;
  reviewed: boolean;
}

/** What a draft would reach right now. */
export interface SubscriptionPreview {
  groupName: string;
  objects: MatchedObject[];
  totalObjects: number;
  skippedUnreviewed: number;
  grantCount: number;
  truncated: boolean;
  warnings: string[];
}

/** Choices the wizard needs for the signed-in user. */
export interface SubscriptionOptions {
  canCreate: boolean;
  isAdmin: boolean;
  requiresApproval: boolean;
  maxDays: number;
  groupPrefix: string;
  accessTagKey: string;
  /** Access paths the caller may use; empty means any (admins). */
  allowedPaths: string[];
  tagKeys: string[];
  /** Allowed values per governed tag key (lower-case keys). */
  tagValues: Record<string, string[]>;
  /** Valid privileges per object type. */
  privileges: Record<string, string[]>;
  /** Privileges each preset grants, per object type (ADMIN only for app admins). */
  presets: Record<string, Record<string, string[]>>;
}

/** One object listed by the object picker. */
export interface BrowseItem {
  name: string;
  comment: string;
  label?: string;
}
