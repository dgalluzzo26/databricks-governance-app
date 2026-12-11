import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { ApiProvider } from "@/api/ApiProvider";
import type { ApiServices } from "@/api/services";
import type {
  AccessRequestList,
  RecoveryApplyResult,
  RecoveryGitSettings,
  RecoveryImportPreview,
  RecoveryPreview,
  RecoveryPushResult,
  AppInfo,
  ApprovalInbox,
  AssignAttributeRequest,
  AttachRowFilterRequest,
  AttributeAssignmentList,
  AttributeDefinitionList,
  BulkAssignRequest,
  BulkAssignResult,
  CategoryApproverList,
  GrantableAttributeList,
  CreateAccessRequestBody,
  CurrentUser,
  DecideAccessRequestBody,
  GovernedTagList,
  IdentityAttributeAssignment,
  PolicyDetail,
  PolicyListResponse,
  MaskRuleList,
  MaskRulePackStatus,
  RowFilterAttachmentList,
  RowFilterDimensionList,
  RowFilterPackStatus,
  UpsertAttributeDefinitionRequest,
  UpsertCategoryApproverRequest,
  UpsertMaskRuleRequest,
  UpsertPolicyExceptionRequest,
  UpsertRowFilterDimensionRequest,
  MaskHandlerValidateRequest,
  MyAccessResources,
  MyAccessResourcesRequest,
  MyAccessSnapshot,
  MyAccessSubscription,
  TableAccessInsight,
  DataAccessAnalytics,
  DataAccessViewPage,
  AccessStatusList,
  GapItemPage,
  PendingSummary,
  TagChangePage,
  UsageOverview,
  AccessTableList,
  AccessTableDetail,
  AccessUnusedList,
  AccessNoAccessList,
  AppCostReport,
  ActivityFeed,
  RequestPage,
  TaskPage,
  TaskRecord,
  PerformanceCapacity,
  PerformanceSlowRequestPage,
  PerformanceSummary,
  DataAccessReadiness,
  DataAccessRun,
  AppSettings,
  Subscription,
  SubscriptionDraft,
  SubscriptionOptions,
  DataAccessSettings,
  DataAccessSettingsView,
  DirectoryPrincipalList,
} from "@/api/types";
import { PreferencesProvider } from "@/app/preferences";
import { routes } from "@/app/routes";
import { ViewAsProvider } from "@/app/viewAs";

export const testUser: CurrentUser = {
  userName: "ana.lopez@example.com",
  email: "ana.lopez@example.com",
  displayName: "Ana Lopez",
  userId: "1",
  groups: ["admins", "users"],
  isAdmin: true,
  isApprover: true,
  workspaceHost: "https://example.cloud.databricks.com",
};

export const testRecoverySettings: RecoveryGitSettings = {
  repoUrl: "",
  branch: "main",
  pathPrefix: "governance-export",
  username: "",
  tokenSecretKey: "git-token",
  scheduleEnabled: false,
  intervalHours: 24,
};

export const testRecoveryPreview: RecoveryPreview = {
  generatedAt: "2026-11-11T23:00:00Z",
  generatedBy: "admin@example.com",
  target: "",
  git: testRecoverySettings,
  files: [
    { path: "manifest.yaml", records: 0, content: "version: 1\n" },
    {
      path: "masking/config.yaml",
      records: 0,
      content: "joinable_salt:\n  configured: true\n  value: <redacted>\n",
    },
  ],
  warnings: ["The joinable salt is not exported (value redacted)."],
};

export const testRecoveryPushResult: RecoveryPushResult = {
  pushedAt: "2026-11-11T23:05:00Z",
  pushedBy: "admin@example.com",
  target: "https://github.com/acme/gov-backup.git@main:governance-export",
  commitSha: "c0ffee1234567890",
  committed: true,
  branchCreated: false,
  files: 8,
};

export const testRecoveryImportPreview: RecoveryImportPreview = {
  importedAt: "2026-11-11T23:10:00Z",
  importedBy: "admin@example.com",
  source: "https://github.com/acme/gov-backup.git@main:governance-export",
  commitSha: "c0ffee1234567890",
  files: [
    { path: "manifest.yaml", records: 0, content: "version: 1\n" },
    {
      path: "identity/assignments.yaml",
      records: 1,
      content: "assignments:\n  - assignment_id: snap-a1\n",
    },
  ],
  warnings: ["Recover writes app storage only."],
  occupancy: {
    appHasState: false,
    definitions: 0,
    assignments: 0,
    approvers: 0,
    maskRules: 0,
    policyExceptions: 0,
    subscriptions: 0,
    dataAccessConfigured: false,
    summary: "empty",
  },
  manifest: {
    version: 1,
    generatedAt: "2026-11-11T12:00:00Z",
    generatedBy: "admin@example.com",
  },
};

export const testRecoveryApplyResult: RecoveryApplyResult = {
  appliedAt: "2026-11-11T23:11:00Z",
  appliedBy: "admin@example.com",
  source: "https://github.com/acme/gov-backup.git@main:governance-export",
  commitSha: "c0ffee1234567890",
  counts: {
    definitions: 1,
    assignments: 1,
    approvers: 1,
    maskRules: 1,
    policyExceptions: 1,
    subscriptions: 1,
    appSettings: 1,
    dataAccess: 1,
  },
  warnings: ["Re-run identity UC sync, mask-rule sync, and data-access apply so Unity Catalog matches."],
  appHadState: false,
};

export const testDataAccessSettings: DataAccessSettingsView = {
  settings: {
    accessTagKey: "access_path",
    reviewTagKey: "data_governance_status",
    reviewTagValue: "ready",
    maskRuleTagKey: "mask_rule",
    dataTypeTagKey: "data_type",
    groupPrefix: "dac_",
    hierarchySeparator: ".",
    enrollmentCatalogTagKey: "data_access_controlled",
    enrollmentCatalogTagValue: "true",
    allowedCatalogs: [],
    dataPrivileges: ["SELECT"],
    intervalMinutes: 15,
    scheduleEnabled: true,
    scheduleMode: "dry_run",
    conflictPolicy: "hold",
    dryRun: true,
    grantConcurrency: 64,
    membershipConcurrency: 8,
    warehouseAutoscale: false,
    warehouseMaxClusters: 8,
    warehouseBaselineClusters: 4,
  },
  minIntervalMinutes: 5,
  applyAvailable: true,
  enrolledCatalogs: ["data_governance_demo", "dgalluzzo_sandbox_7474655957102538"],
};

export const testAppSettings: AppSettings = {
  disableMetadataCache: false,
  subscriptionsRequireAdminApproval: true,
  subscriptionMaxDays: 365,
};

export const testSubscriptionOptions: SubscriptionOptions = {
  canCreate: true,
  isAdmin: true,
  requiresApproval: false,
  maxDays: 365,
  groupPrefix: "dac_subscription_",
  accessTagKey: "access_path",
  allowedPaths: [],
  tagKeys: ["access_path", "region", "sensitivity"],
  tagValues: { access_path: ["people", "people.ia"], region: ["east", "west"] },
  privileges: {
    CATALOG: ["USE CATALOG", "APPLY TAG", "SELECT", "ALL PRIVILEGES", "MANAGE"],
    SCHEMA: ["USE SCHEMA", "SELECT", "MODIFY", "CREATE TABLE"],
    TABLE: ["APPLY TAG", "SELECT", "MODIFY", "ALL PRIVILEGES", "MANAGE"],
    VOLUME: ["READ VOLUME", "WRITE VOLUME"],
    FUNCTION: ["EXECUTE"],
    MODEL: ["EXECUTE"],
    EXTERNAL_LOCATION: ["READ FILES", "WRITE FILES"],
    WORKSPACE_FOLDER: ["CAN_READ", "CAN_RUN", "CAN_EDIT", "CAN_MANAGE"],
    DASHBOARD: ["CAN_READ", "CAN_RUN", "CAN_EDIT", "CAN_MANAGE"],
    GENIE_SPACE: ["CAN_READ", "CAN_RUN", "CAN_EDIT", "CAN_MANAGE"],
    APP: ["CAN_USE", "CAN_MANAGE"],
    SQL_WAREHOUSE: ["CAN_VIEW", "CAN_MONITOR", "CAN_USE", "CAN_MANAGE"],
  },
  presets: {
    READ: { SCHEMA: ["SELECT"], TABLE: ["SELECT"], VOLUME: ["READ VOLUME"], DASHBOARD: ["CAN_RUN"], APP: ["CAN_USE"] },
    BUILD: { SCHEMA: ["SELECT", "MODIFY", "CREATE TABLE"], TABLE: ["APPLY TAG", "SELECT", "MODIFY"], DASHBOARD: ["CAN_EDIT"] },
    VOLUME_READ_WRITE: { VOLUME: ["READ VOLUME", "WRITE VOLUME"] },
    ADMIN: { CATALOG: ["ALL PRIVILEGES", "MANAGE"], TABLE: ["ALL PRIVILEGES", "MANAGE"], DASHBOARD: ["CAN_MANAGE"] },
  },
};

export const testSubscription: Subscription = {
  subscriptionId: "sub-1",
  name: "ia_engineers",
  displayName: "IA engineers",
  description: "Build access for the IA engineering team",
  groupName: "dac_subscription_ia_engineers",
  status: "APPROVED",
  phase: "ACTIVE",
  startsAt: "2026-11-01T00:00:00Z",
  expiresAt: "2099-01-01T00:00:00Z",
  reviewExempt: false,
  subjects: [{ principalName: "ana.lopez@example.com", principalType: "USER" }],
  resources: [
    {
      selector: "TAG_MATCH",
      securableKind: null,
      fullName: null,
      conditions: [{ tagKey: "access_path", values: ["people.ia"], match: "PREFIX" }],
      levels: ["TABLE"],
      preset: "READ",
      privileges: [],
    },
  ],
  attributes: [],
  createdBy: "admin@example.com",
  createdAt: "2026-11-01T00:00:00Z",
  updatedAt: "2026-11-01T00:00:00Z",
  decidedBy: null,
  decidedAt: null,
  decisionNote: null,
  revokedBy: null,
  revokedAt: null,
  lastSync: {
    syncedAt: "2026-11-18T00:00:00Z",
    ok: true,
    active: true,
    matchedObjects: 1,
    grants: [{ securableKind: "TABLE", fullName: "dga_people.ia.claims", privilege: "SELECT" }],
    members: 1,
    grantsAdded: 1,
    grantsRevoked: 0,
    membersAdded: 1,
    membersRemoved: 0,
    errors: [],
  },
};

export const testUsageOverview: UsageOverview = {
  available: true,
  detail: null,
  days: 30,
  generatedAt: "2026-11-17T06:00:00Z",
  kpis: {
    totalTableReads: 467,
    activeUsers: 12,
    tablesAccessed: 8,
    sensitiveColumnReads: 80,
    clearReads: 10,
    maskedReads: 65,
    exemptReads: 5,
  },
  lastRun: {
    runId: "run-test-1",
    status: "success",
    finishedAt: "2026-11-17T06:04:00Z",
    dataAsOf: "2026-11-16T22:00:00Z",
    windowStart: "2026-08-19",
    windowEnd: "2026-11-17",
    readEvents: 467,
    catalogs: ["data_governance_demo"],
  },
  dailyTrends: [
    {
      date: "2026-11-16",
      reads: 100,
      distinctUsers: 10,
      clearReads: 8,
      maskedReads: 45,
    },
  ],
  topTables: [
    {
      tableFullName: "data_governance_demo.people.employees_pending_hires",
      catalogName: "data_governance_demo",
      schemaName: "people",
      tableName: "employees_pending_hires",
      reads: 120,
      distinctUsers: 8,
      lastReadAt: "2026-11-16T22:00:00Z",
    },
  ],
  topUsers: [
    {
      userName: "david.galluzzo@databricks.com",
      reads: 120,
      distinctTables: 5,
      lastReadAt: "2026-11-16T22:00:00Z",
    },
  ],
  sensitiveBreakdown: [
    {
      sensitivityPath: "finance.budget.PII.Name",
      reads: 80,
      clearReads: 10,
      maskedReads: 65,
      exemptReads: 5,
      distinctUsers: 4,
      distinctTables: 2,
    },
  ],
};


export const testAccessTableList: AccessTableList = {
  asOf: "2026-11-17",
  days: 30,
  total: 1,
  tables: [
    {
      tableFullName: "data_governance_demo.finance.budget",
      catalogName: "data_governance_demo",
      schemaName: "finance",
      tableName: "budget",
      tagValue: "finance.budget",
      holders: 3,
      holdersWithReads: 1,
      unusedHolders: 2,
      readersWithoutAccess: 1,
      reads: 40,
      lastReadAt: "2026-11-16T10:00:00Z",
    },
  ],
};

export const testAccessTableDetail: AccessTableDetail = {
  tableFullName: "data_governance_demo.finance.budget",
  tagValue: "finance.budget",
  days: 30,
  asOf: "2026-11-17",
  holders: [
    {
      userName: "ana@example.com",
      grants: [{ viaType: "GROUP", viaPrincipal: "finance_readers", heldValue: "finance" }],
      reads: 40,
      lastReadAt: "2026-11-16T10:00:00Z",
      used: true,
    },
    {
      userName: "bo@example.com",
      grants: [{ viaType: "USER", viaPrincipal: "bo@example.com", heldValue: "finance.budget" }],
      reads: 0,
      lastReadAt: null,
      used: false,
    },
  ],
  readersWithoutAccess: [
    { userName: "eve@example.com", reads: 7, lastReadAt: "2026-11-15T09:00:00Z" },
  ],
};

export const testAccessUnused: AccessUnusedList = {
  days: 30,
  total: 1,
  items: [
    {
      tableFullName: "data_governance_demo.finance.budget",
      tagValue: "finance.budget",
      userName: "bo@example.com",
      grants: [{ viaType: "USER", viaPrincipal: "bo@example.com", heldValue: "finance.budget" }],
    },
  ],
};

export const testAccessNoAccess: AccessNoAccessList = {
  days: 30,
  total: 1,
  items: [
    {
      tableFullName: "data_governance_demo.finance.budget",
      userName: "eve@example.com",
      reads: 7,
      lastReadAt: "2026-11-15T09:00:00Z",
    },
  ],
};

export const testDataAccessReadiness: DataAccessReadiness = {
  dryRunReady: true,
  applyReady: true,
  checks: [
    { id: "credentials", label: "Account Admin SP credentials", ok: true, requiredFor: "dry_run", detail: "Present" },
    { id: "warehouse", label: "SQL warehouse", ok: true, requiredFor: "dry_run", detail: "Configured" },
  ],
  setupReady: true,
  setupChecks: [
    {
      id: "sensitivity_definition",
      label: "Sensitivity definition",
      ok: true,
      requiredFor: "setup",
      detail: "Configured as 'sensitivity'",
    },
    {
      id: "data_access_definition",
      label: "Data-access definition",
      ok: true,
      requiredFor: "setup",
      detail: "Configured as 'data_access' → tag 'access_path'",
    },
  ],
};

export const testDataAccessRun: DataAccessRun = {
  runId: "run-1",
  status: "success",
  trigger: "user",
  mode: "dry_run",
  startedAt: "2026-11-11T18:00:00Z",
  finishedAt: "2026-11-11T18:00:02Z",
  triggeredBy: "ana.lopez@example.com",
  error: null,
  fingerprint: "abc123",
  durationSeconds: 2,
  summary: {
    eligibleObjects: 1,
    skippedUnreviewed: 0,
    uniqueValues: 1,
    groupsToCreate: 1,
    groupsExisting: 0,
    grantsToAdd: 3,
    grantsToRevoke: 0,
    grantsUnchanged: 0,
    membersToAdd: 1,
    membersToRemove: 0,
    conflicts: 0,
    invalidValues: 0,
  },
  plan: {
    fingerprint: "abc123",
    truncated: false,
    driftSinceLastRun: ["No previous successful dry-run to compare"],
    invalidValues: [],
    applyErrors: [],
    membershipChanges: [
      {
        group: "dac_finance_budget",
        principalName: "ana.lopez@example.com",
        principalType: "USER",
        action: "add",
        reason: "Identity assignment finance.budget",
      },
    ],
    summary: {
      eligibleObjects: 1,
      skippedUnreviewed: 0,
      uniqueValues: 1,
      groupsToCreate: 1,
      groupsExisting: 0,
      grantsToAdd: 3,
      grantsToRevoke: 0,
      grantsUnchanged: 0,
      membersToAdd: 1,
      membersToRemove: 0,
      conflicts: 0,
      invalidValues: 0,
    },
    groups: [{ name: "dac_finance_budget", value: "finance.budget", parentGroup: null, exists: false }],
    grantsToAdd: [
      {
        securableType: "table",
        fullName: "sandbox.finance.budget",
        principal: "dac_finance_budget",
        privilege: "SELECT",
        reason: "tagged table",
      },
    ],
    grantsToRevoke: [],
    conflicts: [],
  },
};

export const testAppInfo: AppInfo = {
  appName: "data-governance-app",
  version: "0.1.0",
  workspaceHost: "https://example.cloud.databricks.com",
  authMode: "service_principal",
  warehouseId: "abc123",
  appCatalog: "data_governance_app",
  appSchema: "app",
  adminGroup: "admins",
  adminSecretScope: "databricks-governance-app",
  adminSpConfigured: true,
  storage: { backend: "lakebase", healthy: true, detail: "governance.governance_app" },
};

export const testPolicies: PolicyListResponse = {
  metastoreName: "metastore_aws_us_east_1",
  metastore: [
    {
      id: "meta-1",
      name: "metastore_default_mask",
      policyType: "COLUMN_MASK",
      scopeKind: "metastore",
      onSecurableType: "METASTORE",
      onSecurableFullname: "metastore_aws_us_east_1",
      catalogName: null,
      forSecurableType: "TABLE",
      toPrincipals: ["account users"],
      exceptPrincipals: [],
      whenCondition: "has_tag('dga_sensitivity')",
      governedTags: [{ key: "dga_sensitivity", value: null }],
      privileges: [],
      createdBy: "admin",
    },
  ],
  catalog: [
    {
      id: "cat-1",
      name: "approved_models",
      policyType: "GRANT",
      scopeKind: "catalog",
      onSecurableType: "SCHEMA",
      onSecurableFullname: "system.ai",
      catalogName: "system",
      forSecurableType: "MODEL",
      toPrincipals: ["account users"],
      exceptPrincipals: [],
      whenCondition: "has_tag('ai.model_family')",
      governedTags: [{ key: "ai.model_family", value: null }],
      privileges: ["EXECUTE"],
      createdBy: "admin",
    },
  ],
  total: 2,
};

const sampleCatalogPolicy = testPolicies.catalog[0]!;

export const testPolicyDetail: PolicyDetail = {
  ...sampleCatalogPolicy,
  comment: "Only approved model families",
  matchColumns: [],
  columnMask: null,
  rowFilter: null,
  grant: { privileges: ["EXECUTE"] },
  deny: null,
  createdAt: 1,
  updatedAt: 2,
  updatedBy: "admin",
  affectedAssets: [],
  affectedAssetsTruncated: false,
  affectedAssetsNote:
    "Affected-asset discovery for MODEL is not available yet; showing principals, tags, and conditions only.",
};

export const testGovernedTags: GovernedTagList = {
  tags: [
    {
      tagKey: "dga_domain",
      description: "Business domain",
      values: ["finance", "finance.budget", "hr"],
      valueCount: 3,
    },
    {
      tagKey: "sub_domain",
      description: "Subdomain hierarchy",
      values: ["finance.contracts"],
      valueCount: 1,
    },
    {
      tagKey: "access_path",
      description: "Business sensitivity category",
      values: ["public", "finance", "finance.budget"],
      valueCount: 3,
    },
    {
      tagKey: "sensitivity",
      description: "Shared PII hierarchy",
      values: ["PII", "PII.Name"],
      valueCount: 2,
    },
  ],
  total: 4,
  truncated: false,
};

export const testDefinitions: AttributeDefinitionList = {
  definitions: [
    {
      key: "data_access",
      description: "FEMA access tree",
      governedTagKeys: ["access_path"],
      valueSource: "governed_tags",
      valueSql: null,
      allowedValues: ["public", "finance", "finance.budget"],
      createdBy: "admin",
      createdAt: "2026-01-01T00:00:00Z",
      updatedBy: "admin",
      updatedAt: "2026-01-01T00:00:00Z",
    },
    {
      key: "dga_domain",
      description: "Business domain",
      governedTagKeys: ["dga_domain"],
      valueSource: "governed_tags",
      valueSql: null,
      allowedValues: ["finance", "finance.budget", "hr"],
      createdBy: "admin",
      createdAt: "2026-01-01T00:00:00Z",
      updatedBy: "admin",
      updatedAt: "2026-01-01T00:00:00Z",
    },
    {
      key: "sensitivity",
      description: "used to control access to masking",
      governedTagKeys: ["access_path", "sensitivity"],
      valueSource: "governed_tags",
      valueSql: null,
      allowedValues: [
        "public",
        "finance",
        "finance.budget",
        "finance.budget.PII",
        "public.PII.Name",
        "finance.budget.PII.Name",
      ],
      createdBy: "admin",
      createdAt: "2026-01-01T00:00:00Z",
      updatedBy: "admin",
      updatedAt: "2026-01-01T00:00:00Z",
    },
    {
      key: "finance.state",
      description: "Row filter dimension: US state abbreviation",
      governedTagKeys: [],
      valueSource: "sql",
      valueSql: "SELECT DISTINCT abbreviation FROM cat.sch.us_states",
      allowedValues: ["*", "CA", "NY", "TX"],
      scopePath: "finance",
      createdBy: "admin",
      createdAt: "2026-01-01T00:00:00Z",
      updatedBy: "admin",
      updatedAt: "2026-01-01T00:00:00Z",
    },
  ],
  total: 4,
};

export const testRowFilterDimensions: RowFilterDimensionList = {
  dimensions: [
    {
      key: "finance.state",
      accessPath: "finance",
      name: "state",
      description: "Row filter dimension: US state abbreviation",
      valueSource: "sql",
      valueSql: "SELECT DISTINCT abbreviation FROM cat.sch.us_states",
      allowedValueCount: 3,
      sampleValues: ["CA", "NY", "TX"],
      attachmentCount: 1,
    },
  ],
  total: 1,
};

export const testRowFilterPack: RowFilterPackStatus = {
  tagKey: "row_filter",
  tagValues: ["geo_region", "finance.state", "region"],
  functionName: "`data_governance_app`.`masking_functions`.`has_row_access`",
  policyName: "rf_by_dimension",
  policyExists: true,
  policyMatchColumns: "has_tag_value('row_filter', 'finance.state') AS c",
  policyExceptPrincipals: ["app-sp"],
  dimensions: ["finance.state"],
  missingTagValues: [],
  inSync: true,
};

export const testRowFilterAttachments: RowFilterAttachmentList = {
  attachments: [
    { tableFullName: "cat.sch.us_states", columnName: "abbreviation", dimension: "finance.state" },
  ],
  total: 1,
};

export const testTableAccessInsight: TableAccessInsight = {
  tableFullName: "demo.default.customers",
  catalogName: "demo",
  schemaName: "default",
  tableName: "customers",
  summary: "3 columns; 0 unmasked governed columns; 2 still masked; row filter state hides all rows",
  columns: [
    {
      columnName: "s_name",
      dataType: "string",
      tags: {
        sensitivityCategory: "finance.budget",
        sensitivity: "PII.Name",
        maskRule: "full",
        dataType: "string",
        rowFilter: null,
      },
      accessState: "masked",
      requiredSensitivityPath: "finance.budget.PII.Name",
      userHasAccess: false,
      maskRuleKey: "full",
      maskHandler: "full",
      maskKind: "builtin",
      maskDescription: "Full redact",
      policyName: "mask_sensitivity_variant",
      notes: "Denied presentation via apply_mask_rule handler 'full'.",
    },
    {
      columnName: "id",
      dataType: "int",
      tags: {
        sensitivityCategory: null,
        sensitivity: null,
        maskRule: null,
        dataType: null,
        rowFilter: null,
      },
      accessState: "not_governed",
      requiredSensitivityPath: null,
      userHasAccess: true,
      maskRuleKey: null,
      maskHandler: null,
      maskKind: null,
      maskDescription: null,
      policyName: null,
      notes: null,
    },
  ],
  rowFilter: {
    attached: true,
    dimensionKey: "state",
    columnName: "s_open",
    policyName: "rf_by_dimension",
    functionName: "data_governance_app.masking_functions.has_row_access",
    userHasWildcard: false,
    userValues: [],
    userCanSeeRows: false,
    notes: "No 'state' attribute — has_row_access denies every row.",
  },
  suggestions: [
    {
      kind: "sensitivity",
      attributeKey: "sensitivity",
      attributeValue: "finance.budget.PII.Name",
      reason: "Unmask 1 column(s) that require sensitivity path finance.budget.PII.Name. App admins will review (no category approvers configured).",
      requestable: true,
      alreadyHeld: false,
      requestPath: "/identity?tab=request&value=finance.budget.PII.Name",
      columnNames: ["s_name"],
      coversPaths: ["finance.budget.PII.Name"],
      isHierarchyParent: false,
      routedTo: "app_admins",
      resolvedCategory: null,
      approvers: [],
    },
    {
      kind: "row_filter",
      attributeKey: "state",
      attributeValue: "*",
      reason: "Row filter uses state. Request * to see all rows. App admins will review.",
      requestable: true,
      alreadyHeld: false,
      requestPath: null,
      columnNames: ["s_open"],
      coversPaths: ["*"],
      isHierarchyParent: false,
      routedTo: "app_admins",
      resolvedCategory: null,
      approvers: [],
    },
    {
      kind: "data_access",
      attributeKey: "data_access",
      attributeValue: "finance",
      reason: "You already hold data_access=finance",
      requestable: false,
      alreadyHeld: true,
      requestPath: null,
      columnNames: [],
      coversPaths: [],
      isHierarchyParent: false,
      routedTo: "app_admins",
      resolvedCategory: null,
      approvers: [],
    },
    {
      kind: "row_filter",
      attributeKey: "state",
      attributeValue: "CA",
      reason: "Row filter on column s_open: request state=CA to see matching rows.",
      requestable: true,
      alreadyHeld: false,
      requestPath: null,
      columnNames: ["s_open"],
      coversPaths: ["CA"],
      isHierarchyParent: false,
      routedTo: "app_admins",
      resolvedCategory: null,
      approvers: [],
    },
  ],
};

export const testMyAttributes: AttributeAssignmentList = {
  assignments: [
    {
      assignmentId: "a1",
      principalName: "ana.lopez@example.com",
      principalType: "USER",
      attributeKey: "dga_domain",
      attributeValue: "finance.budget",
      source: "MANUAL",
      grantedBy: "admin",
      justification: null,
      expiresAt: "2026-12-31T23:59:00Z",
      createdAt: "2026-01-01T00:00:00Z",
      revokedAt: null,
      revokedBy: null,
      active: true,
    },
  ],
  total: 1,
};

export const testMyAccessSubscription: MyAccessSubscription = {
  subscriptionId: "sub-1",
  name: "ia_engineers",
  displayName: "IA engineers",
  groupName: "dac_subscription_ia_engineers",
  phase: "ACTIVE",
  startsAt: "2026-11-01T00:00:00Z",
  expiresAt: "2026-12-31T23:59:00Z",
  via: "users",
  resources: [
    {
      selector: "TAG_MATCH",
      conditions: [{ tagKey: "access_path", values: ["people.ia"], match: "PREFIX" }],
      levels: ["TABLE"],
      preset: "READ",
      privileges: [],
    },
  ],
  grants: [
    { securableKind: "TABLE", fullName: "dga_people.ia.claims", privilege: "SELECT" },
    { securableKind: "CATALOG", fullName: "dga_people", privilege: "USE CATALOG" },
  ],
  matchedObjects: 1,
  lastSyncedAt: "2026-11-19T12:00:00Z",
  syncOk: true,
};

export const testMyAccess: MyAccessSnapshot = {
  subscriptions: [testMyAccessSubscription],
  subscriptionCount: 1,
  groups: [
    { name: "admins", attributeCount: 1 },
    { name: "users", attributeCount: 1 },
  ],
  attributes: [
    {
      assignmentId: "a1",
      attributeKey: "sensitivity",
      attributeValue: "finance.budget",
      kind: "sensitivity",
      principalType: "USER",
      principalName: "ana.lopez@example.com",
      expiresAt: "2026-12-31T23:59:00Z",
      accessStatus: null,
    },
    {
      assignmentId: "a-group",
      attributeKey: "state",
      attributeValue: "CA",
      kind: "row_filter",
      principalType: "GROUP",
      principalName: "users",
      expiresAt: null,
      accessStatus: null,
    },
    {
      assignmentId: "a-dac",
      attributeKey: "data_access",
      attributeValue: "finance",
      kind: "data_access",
      principalType: "USER",
      principalName: "ana.lopez@example.com",
      expiresAt: "2026-12-31T23:59:00Z",
      accessStatus: {
        assignmentId: "a-dac",
        principalName: "ana.lopez@example.com",
        value: "finance",
        groupName: "dac_finance",
        membership: "member",
        structure: "ready",
        detail: "Member of dac_finance; groups and grants are in place",
      },
    },
    {
      assignmentId: "a-dac-group",
      attributeKey: "data_access",
      attributeValue: "finance",
      kind: "data_access",
      principalType: "GROUP",
      principalName: "admins",
      expiresAt: null,
      accessStatus: {
        assignmentId: "a-dac-group",
        principalName: "admins",
        value: "finance",
        groupName: "dac_finance",
        membership: "member",
        structure: "ready",
        detail: "Member of dac_finance; groups and grants are in place",
      },
    },
  ],
  groupCount: 2,
  attributeCount: 4,
  directAttributeCount: 2,
  inheritedAttributeCount: 2,
  dataAccessReadyCount: 2,
};

export const testCategoryApprovers: CategoryApproverList = {
  approvers: [
    {
      approverId: "ap1",
      attributeKey: "access",
      categoryPath: "finance",
      principalName: "finance-owners",
      principalType: "GROUP",
      createdBy: "admin",
      createdAt: "2026-01-01T00:00:00Z",
    },
  ],
  total: 1,
};

export const testMyAccessRequests: AccessRequestList = {
  requests: [
    {
      requestId: "req1",
      requesterName: "ana.lopez@example.com",
      attributeKey: "sensitivity",
      attributeValue: "finance.budget.PII.Name",
      requestedExpiresAt: "2026-12-31T00:00:00Z",
      justification: "Quarterly close",
      status: "PENDING",
      decidedBy: null,
      decidedAt: null,
      decisionNote: null,
      approvedExpiresAt: null,
      createdAt: "2026-01-01T00:00:00Z",
      resolvedCategory: "finance",
      routedTo: "category_approvers",
      approvers: [{ principalName: "finance-owners", principalType: "GROUP" }],
    },
  ],
  total: 1,
};

export const testApprovals: ApprovalInbox = {
  items: [
    {
      kind: "REQUEST",
      request: testMyAccessRequests.requests[0]!,
      assignment: null,
      resolvedCategory: "finance",
      attributeValue: "finance.budget.PII.Name",
      principalName: "ana.lopez@example.com",
      expiresAt: "2026-12-31T00:00:00Z",
    },
  ],
  total: 1,
};


export const testMaskRules: MaskRuleList = {
  rules: [
    {
      ruleKey: "full",
      description: "Full redact",
      kind: "builtin",
      handler: "full",
      expression: null,
      params: {},
      validatedAt: null,
      updatedBy: "admin",
      updatedAt: "2026-01-01T00:00:00Z",
    },
    {
      ruleKey: "email",
      description: "Keep email domain",
      kind: "builtin",
      handler: "email",
      expression: null,
      params: {},
      validatedAt: null,
      updatedBy: "admin",
      updatedAt: "2026-01-01T00:00:00Z",
    },
    {
      ruleKey: "joinable",
      description: "Deterministic hash for joins",
      kind: "builtin",
      handler: "joinable",
      expression: null,
      params: {},
      validatedAt: null,
      updatedBy: "admin",
      updatedAt: "2026-01-01T00:00:00Z",
    },
  ],
  total: 3,
};

export const testMaskRulePack: MaskRulePackStatus = {
  config: {
    joinableSaltConfigured: true,
    tagKey: "mask_rule",
    tagValues: ["full", "email", "phone", "joinable", "keep_last_4"],
    missingTagValues: [],
    policyName: "mask_sensitivity_variant",
    policyExists: true,
    policyPassesMaskRule: true,
    functionName: "`data_governance_app`.`masking_functions`.`mask_variant`",
    udfInSync: true,
    inSync: true,
  },
  rules: testMaskRules.rules,
};

/** Analytics fixture: two days of dry-run and apply activity with one failure. */
export const testDataAccessAnalytics: DataAccessAnalytics = {
  days: 30,
  generatedAt: "2026-11-12T12:00:00Z",
  kpis: {
    totalRuns: 6,
    successRuns: 4,
    failedRuns: 1,
    runningRuns: 1,
    successRate: 0.8,
    avgDurationSeconds: 12.5,
    lastSuccessAt: "2026-11-12T11:00:00Z",
    lastFailureAt: "2026-11-12T09:00:00Z",
    distinctFingerprints: 2,
    fingerprintChanges: 1,
  },
  daily: [
    {
      day: "2026-11-11",
      mode: "dry_run",
      runs: 2,
      success: 2,
      failed: 0,
      grantsAdded: 4,
      grantsRevoked: 0,
      membersAdded: 1,
      membersRemoved: 0,
      avgDurationSeconds: 10,
    },
    {
      day: "2026-11-12",
      mode: "dry_run",
      runs: 2,
      success: 1,
      failed: 1,
      grantsAdded: 2,
      grantsRevoked: 1,
      membersAdded: 0,
      membersRemoved: 0,
      avgDurationSeconds: 15,
    },
    {
      day: "2026-11-12",
      mode: "apply",
      runs: 2,
      success: 1,
      failed: 0,
      grantsAdded: 3,
      grantsRevoked: 0,
      membersAdded: 2,
      membersRemoved: 1,
      avgDurationSeconds: 20,
    },
  ],
  failures: [
    {
      runId: "run-fail-1",
      mode: "dry_run",
      startedAt: "2026-11-12T09:00:00Z",
      triggeredBy: "scheduler",
      error: "Warehouse unavailable",
    },
  ],
  fingerprints: [
    {
      fingerprint: "035e259276c5fb22",
      runs: 3,
      firstSeen: "2026-11-11T08:00:00Z",
      lastSeen: "2026-11-12T11:00:00Z",
    },
  ],
};

/** Sample performance summary (one window of traffic with one slow activity). */
export const testPerformanceSummary: PerformanceSummary = {
  hours: 24,
  generatedAt: "2026-11-12T12:00:00Z",
  kpis: {
    totalRequests: 120,
    slowRequests: 6,
    errorRequests: 1,
    slowRate: 0.05,
    p95Ms: 4200,
    warehouseShare: 0.75,
    lakebaseShare: 0.1,
    appShare: 0.15,
    peakConcurrency: 4,
  },
  activities: [
    {
      activity: "Approve permission request",
      method: "POST",
      route: "/api/identity/access-requests/{request_id}/approve",
      expectedMs: 5000,
      count: 10,
      errorCount: 0,
      slowCount: 3,
      avgMs: 4800,
      p50Ms: 4000,
      p95Ms: 9000,
      maxMs: 9500,
      avgWarehouseMs: 3900,
      avgLakebaseMs: 200,
      avgAppMs: 700,
    },
    {
      activity: "Load signed-in user",
      method: "GET",
      route: "/api/me",
      expectedMs: 1000,
      count: 100,
      errorCount: 0,
      slowCount: 0,
      avgMs: 80,
      p50Ms: 70,
      p95Ms: 150,
      maxMs: 300,
      avgWarehouseMs: 0,
      avgLakebaseMs: 0,
      avgAppMs: 80,
    },
  ],
  hourly: [
    {
      hour: "2026-11-12T11:00:00Z",
      count: 120,
      slowCount: 6,
      p95Ms: 4200,
      avgWarehouseMs: 300,
      avgLakebaseMs: 20,
      avgAppMs: 60,
      peakConcurrency: 4,
    },
  ],
  recommendations: [
    {
      target: "warehouse",
      severity: "warning",
      title: "Approve permission request: warehouse time dominates",
      detail: "90% of slow time in 3 runs went to the warehouse. Raise the SQL warehouse size or max clusters.",
    },
  ],
};

/** Sample slow-request page. */
export const testRunningTask: TaskRecord = {
  taskId: "task-running",
  kind: "mask_rules.pack",
  title: "Sync mask policy pack",
  actor: "admin@example.com",
  status: "running",
  steps: [
    {
      name: "Sync mask registry to Unity Catalog",
      status: "done",
      startedAt: "2026-11-12T11:59:00Z",
      finishedAt: "2026-11-12T11:59:04Z",
      detail: "4 of 4 rules",
      depth: 0,
    },
    {
      name: "Recreate column mask policy",
      status: "running",
      startedAt: "2026-11-12T11:59:04Z",
      finishedAt: null,
      detail: null,
      depth: 0,
    },
  ],
  startedAt: "2026-11-12T11:59:00Z",
  finishedAt: null,
  updatedAt: "2026-11-12T11:59:04Z",
  errorCode: null,
  errorMessage: null,
  requestId: "req-running-01",
  link: "/mask-rules",
  summary: null,
  durationSeconds: null,
};

export const testFailedTask: TaskRecord = {
  taskId: "task-failed",
  kind: "policy_exceptions.apply",
  title: "Apply policy exceptions",
  actor: "admin@example.com",
  status: "failed",
  steps: [
    {
      name: "Rebuild mask policy pack",
      status: "failed",
      startedAt: "2026-11-12T11:40:00Z",
      finishedAt: "2026-11-12T11:40:30Z",
      detail: "SQL warehouse governance-wh is starting",
      depth: 0,
    },
  ],
  startedAt: "2026-11-12T11:40:00Z",
  finishedAt: "2026-11-12T11:40:30Z",
  updatedAt: "2026-11-12T11:40:30Z",
  errorCode: "warehouse_unavailable",
  errorMessage: "SQL warehouse governance-wh is starting",
  requestId: "req-failed-01",
  link: "/exceptions",
  summary: null,
  durationSeconds: 30,
};

export const testActivityFeed: ActivityFeed = {
  tasks: { items: [], total: 0, page: 1, pageSize: 30, running: 0, failed: 0 },
  errors: { items: [], total: 0, page: 1, pageSize: 30, succeeded: 0, failed: 0 },
};

export const testRequestPage: RequestPage = {
  items: [
    {
      recordedAt: "2026-11-12T11:30:00Z",
      method: "POST",
      route: "/api/mask-rules/pack/ensure",
      activity: "Sync mask policy pack",
      statusCode: 503,
      ok: false,
      durationMs: 90_500,
      userName: "admin@example.com",
      requestId: "req-503-abc",
      errorCode: "warehouse_unavailable",
      errorMessage: "SQL warehouse governance-wh is starting",
    },
    {
      recordedAt: "2026-11-12T11:29:00Z",
      method: "GET",
      route: "/api/me",
      activity: "Load signed-in user",
      statusCode: 200,
      ok: true,
      durationMs: 42,
      userName: "analyst@example.com",
      requestId: "req-200-def",
      errorCode: null,
      errorMessage: null,
    },
  ],
  total: 2,
  page: 1,
  pageSize: 25,
  succeeded: 1,
  failed: 1,
};

export const testTaskPage: TaskPage = {
  items: [testRunningTask, testFailedTask],
  total: 2,
  page: 1,
  pageSize: 25,
  running: 1,
  failed: 1,
};

export const testPerformanceSlowRequests: PerformanceSlowRequestPage = {
  items: [
    {
      recordedAt: "2026-11-12T11:30:00Z",
      activity: "Approve permission request",
      method: "POST",
      route: "/api/identity/access-requests/{request_id}/approve",
      statusCode: 200,
      durationMs: 9000,
      expectedMs: 5000,
      warehouseMs: 8000,
      lakebaseMs: 200,
      appMs: 800,
      userName: "admin@example.com",
    },
  ],
  total: 1,
  page: 1,
  pageSize: 25,
};

/** Sample app cost: one day of app compute, one sync whose warehouse and job cost is $5.50. */
export const testAppCost: AppCostReport = {
  available: true,
  detail: null,
  appName: "data-governance-app",
  dedicatedWarehouseId: "wh-app",
  lakebaseEndpointId: "ep-noisy-forest-d2p43vti",
  days: 30,
  generatedAt: "2026-11-13T12:00:00Z",
  todayAppUsd: 1.5,
  appUsdLast7Days: 7.5,
  appUsdPerActiveDay: 2.5,
  todayLakebaseUsd: 0.8,
  lakebaseUsdLast7Days: 3.2,
  syncCount: 1,
  syncUsd: 5.5,
  avgUsdPerSync: 5.5,
  unpricedRecords: 0,
  lagNote: "Billing data lags real usage by up to about a day.",
  daily: [
    { usageDate: "2026-11-12", appUsd: 1, warehouseUsd: 0, jobUsd: 0, lakebaseUsd: 0.4 },
    { usageDate: "2026-11-13", appUsd: 1.5, warehouseUsd: 8, jobUsd: 0.5, lakebaseUsd: 0.8 },
  ],
};

/** Sample sizing: app and warehouse readable, Lakebase unavailable. */
export const testPerformanceCapacity: PerformanceCapacity = {
  settings: [
    { target: "app", name: "data-governance-app", size: "MEDIUM", autoscaling: null, detail: "App compute size", available: true },
    {
      target: "lakebase",
      name: "primary",
      size: null,
      autoscaling: null,
      detail: "Could not read endpoint",
      available: false,
    },
    {
      target: "warehouse",
      name: "Governance WH",
      size: "Medium",
      autoscaling: "1–2 clusters",
      detail: "State: RUNNING, auto-stop 10 min",
      available: true,
    },
  ],
};

/** Sample run history page from `data_access_runs_v`. */
export const testDataAccessRunsPage: DataAccessViewPage = {
  rows: [
    {
      runId: "run-1",
      status: "success",
      mode: "apply",
      triggeredBy: "scheduler",
      startedAt: "2026-11-12T10:00:00Z",
      durationSeconds: 14.5,
      grantsToAdd: 4,
      grantsToRevoke: 1,
      membersToAdd: 2,
      membersToRemove: 0,
      applyErrorCount: 0,
      error: null,
      fingerprint: "abcdef1234567890",
    },
  ],
  total: 26,
  page: 1,
  pageSize: 25,
  source: "data_access_runs_v",
  available: true,
  detail: null,
};

/** Sample grant changes page from `data_access_run_grants_v`. */
export const testDataAccessGrantsPage: DataAccessViewPage = {
  rows: [
    {
      runId: "run-1",
      startedAt: "2026-11-12T10:00:00Z",
      mode: "apply",
      change: "add",
      securableType: "table",
      fullName: "main.sales.orders",
      principal: "dac_finance_readers",
      privilege: "SELECT",
      reason: "access_path=finance",
    },
  ],
  total: 1,
  page: 1,
  pageSize: 25,
  source: "data_access_run_grants_v",
  available: true,
  detail: null,
};

/** Outstanding work after a dry run: one item of most kinds, one failure. */
export const testPendingSummary: PendingSummary = {
  meta: {
    runId: "run-9",
    mode: "dry_run",
    computedAt: "2026-11-13T09:00:00Z",
    tablesTracked: 5123,
    tagBaseline: false,
  },
  counts: {
    groupCreate: 2,
    groupNest: 1,
    memberAdd: 3,
    memberRemove: 0,
    grantAdd: 17,
    grantRevoke: 4,
    failed: 1,
    expiredSinceSync: 2,
  },
  tagChanges: { newlyEligible: 6, noLongerEligible: 1, valueChanged: 2 },
  total: 27,
};

/** One page of outstanding items. */
export const testPendingItems: GapItemPage = {
  items: [
    {
      itemKey: "grant_add|table|main.sales.orders|dac_finance|SELECT",
      kind: "grant_add",
      status: "pending",
      groupName: "dac_finance",
      principalName: null,
      principalType: null,
      securableType: "table",
      fullName: "main.sales.orders",
      privilege: "SELECT",
      value: "finance",
      reason: "tagged table main.sales.orders",
      error: null,
      runId: "run-9",
      computedAt: "2026-11-13T09:00:00Z",
    },
    {
      itemKey: "group_nest|dac_finance_budget|dac_finance",
      kind: "group_nest",
      status: "failed",
      groupName: "dac_finance_budget",
      principalName: "dac_finance",
      principalType: "GROUP",
      securableType: null,
      fullName: null,
      privilege: null,
      value: "finance.budget",
      reason: "dac_finance must be a member of dac_finance_budget",
      error: "permission denied",
      runId: "run-9",
      computedAt: "2026-11-13T09:00:00Z",
    },
  ],
  total: 2,
  page: 1,
  pageSize: 25,
};

/** One page of tag changes from the last sync. */
export const testTagChanges: TagChangePage = {
  items: [
    {
      runId: "run-9",
      detectedAt: "2026-11-13T09:00:00Z",
      fullName: "main.sales.forecast",
      change: "value_changed",
      oldValue: "finance",
      newValue: "finance.budget",
    },
  ],
  total: 1,
  page: 1,
  pageSize: 25,
};

/** Access status for the default `a1` assignment: in the group, grants pending. */
export const testAccessStatus: AccessStatusList = {
  statuses: [
    {
      assignmentId: "a1",
      principalName: "ana.lopez@example.com",
      value: "finance.budget",
      groupName: "dac_finance_budget",
      membership: "member",
      structure: "pending_sync",
      detail: "Group was created at approval; nesting and table grants are added by the next sync",
    },
  ],
};

export function fakeServices(
  overrides: {
    user?: CurrentUser | Error;
    appInfo?: AppInfo;
    policies?: PolicyListResponse | Error;
    policy?: PolicyDetail | Error;
    definitions?: AttributeDefinitionList | Error;
    assignments?: AttributeAssignmentList | Error;
    myAttributes?: AttributeAssignmentList | Error;
    myAccess?: MyAccessSnapshot | Error;
    governedTags?: GovernedTagList | Error;
    categoryApprovers?: CategoryApproverList | Error;
    myAccessRequests?: AccessRequestList | Error;
    approvals?: ApprovalInbox | Error;
    rowFilterDimensions?: RowFilterDimensionList | Error;
    rowFilterAttachments?: RowFilterAttachmentList | Error;
    maskRules?: MaskRuleList | Error;
    dataAccessSettings?: DataAccessSettingsView | Error;
    appSettings?: AppSettings | Error;
    dataAccessReadiness?: DataAccessReadiness | Error;
    dataAccessRun?: DataAccessRun | null | Error;
    dataAccessAnalytics?: DataAccessAnalytics | Error;
    dataAccessRuns?: DataAccessViewPage | Error;
    dataAccessGrants?: DataAccessViewPage | Error;
    pendingSummary?: PendingSummary | Error;
    pendingItems?: GapItemPage | Error;
    tagChanges?: TagChangePage | Error;
    accessStatus?: AccessStatusList | Error;
    performanceSummary?: PerformanceSummary | Error;
    performanceSlowRequests?: PerformanceSlowRequestPage | Error;
    performanceCapacity?: PerformanceCapacity | Error;
    performanceAppCost?: AppCostReport | Error;
    activity?: ActivityFeed | Error;
    performanceRequests?: RequestPage | Error;
    performanceTasks?: TaskPage | Error;
    subscriptions?: Subscription[];
    subscriptionOptions?: SubscriptionOptions;
  } = {},
): ApiServices {
  const governedTags = overrides.governedTags ?? testGovernedTags;
  const user = overrides.user ?? testUser;
  const policies = overrides.policies ?? testPolicies;
  const policy = overrides.policy ?? testPolicyDetail;
  const definitions = overrides.definitions ?? testDefinitions;
  const assignments = overrides.assignments ?? testMyAttributes;
  const myAttributes = overrides.myAttributes ?? testMyAttributes;
  const myAccess = overrides.myAccess ?? testMyAccess;
  const categoryApprovers = overrides.categoryApprovers ?? testCategoryApprovers;
  const myAccessRequests = overrides.myAccessRequests ?? testMyAccessRequests;
  const approvals = overrides.approvals ?? testApprovals;
  const rowFilterDimensions = overrides.rowFilterDimensions ?? testRowFilterDimensions;
  const rowFilterAttachments = overrides.rowFilterAttachments ?? testRowFilterAttachments;
  const maskRules = overrides.maskRules ?? testMaskRules;

  return {
    identity: { me: () => (user instanceof Error ? Promise.reject(user) : Promise.resolve(user)) },
    appInfo: { get: () => Promise.resolve(overrides.appInfo ?? testAppInfo) },
    directory: {
      searchPrincipals: async () =>
        ({
          principals: [
            {
              name: "ana.lopez@example.com",
              displayName: "Ana Lopez",
              principalType: "USER",
              email: "ana.lopez@example.com",
            },
            {
              name: "data-stewards",
              displayName: "data-stewards",
              principalType: "GROUP",
              email: null,
            },
          ],
          total: 2,
          truncated: false,
        }) satisfies DirectoryPrincipalList,
    },
    performance: {
      summary: async (hours: number) => {
        if (overrides.performanceSummary instanceof Error) return Promise.reject(overrides.performanceSummary);
        return { ...(overrides.performanceSummary ?? testPerformanceSummary), hours };
      },
      slowRequests: async (params: { page: number; pageSize: number }) => {
        if (overrides.performanceSlowRequests instanceof Error) {
          return Promise.reject(overrides.performanceSlowRequests);
        }
        return {
          ...(overrides.performanceSlowRequests ?? testPerformanceSlowRequests),
          page: params.page,
          pageSize: params.pageSize,
        };
      },
      capacity: async () => {
        if (overrides.performanceCapacity instanceof Error) return Promise.reject(overrides.performanceCapacity);
        return overrides.performanceCapacity ?? testPerformanceCapacity;
      },
      appCost: async (days: number) => {
        if (overrides.performanceAppCost instanceof Error) return Promise.reject(overrides.performanceAppCost);
        return { ...(overrides.performanceAppCost ?? testAppCost), days };
      },
      requests: async (params: { page: number; pageSize: number }) => {
        if (overrides.performanceRequests instanceof Error) return Promise.reject(overrides.performanceRequests);
        return { ...(overrides.performanceRequests ?? testRequestPage), page: params.page, pageSize: params.pageSize };
      },
      tasks: async (params: { page: number; pageSize: number }) => {
        if (overrides.performanceTasks instanceof Error) return Promise.reject(overrides.performanceTasks);
        return { ...(overrides.performanceTasks ?? testTaskPage), page: params.page, pageSize: params.pageSize };
      },
    },
    activity: {
      feed: async () => {
        if (overrides.activity instanceof Error) return Promise.reject(overrides.activity);
        return overrides.activity ?? testActivityFeed;
      },
      task: async (taskId: string) => ({ ...testRunningTask, taskId }),
    },
    recovery: {
      getSettings: async () => testRecoverySettings,
      saveSettings: async (body: RecoveryGitSettings) => body,
      previewExport: async () => testRecoveryPreview,
      pushExport: async () => testRecoveryPushResult,
      importFromGit: async () => testRecoveryImportPreview,
      recover: async () => testRecoveryApplyResult,
    },
    appSettings: {
      get: () =>
        overrides.appSettings instanceof Error
          ? Promise.reject(overrides.appSettings)
          : Promise.resolve(overrides.appSettings ?? testAppSettings),
      save: async (body: AppSettings) => body,
    },
    usageAnalytics: {
      overview: async () => testUsageOverview,
      tables: async () => ({ tables: testUsageOverview.topTables, total: testUsageOverview.topTables.length }),
      users: async () => ({ users: testUsageOverview.topUsers, total: testUsageOverview.topUsers.length }),
      tableDetail: async (tableFullName: string, days: number = 30) => ({
        tableFullName,
        days,
        reads: 120,
        distinctUsers: 8,
        lastReadAt: "2026-11-16T22:00:00Z",
        users: [{ userName: "david.galluzzo@databricks.com", reads: 120, lastReadAt: "2026-11-16T22:00:00Z" }],
        columns: [
          {
            columnName: "first_name",
            sensitivityPath: "finance.budget.PII.Name",
            accessMode: "masked",
            reads: 80,
            distinctUsers: 4,
            lastReadAt: "2026-11-16T22:00:00Z",
          },
        ],
        recentReads: [
          {
            eventTime: "2026-11-16T22:00:00Z",
            userName: "david.galluzzo@databricks.com",
            entityType: "DBSQL_QUERY",
            directAccess: true,
          },
        ],
      }),
      refresh: async () => ({ started: true, message: "Usage rollup job started", jobId: "123", runId: "456" }),
      exportUrl: (kind: "tables" | "users" | "sensitive", days: number = 30) =>
        `/api/usage-analytics/export?kind=${kind}&days=${days}`,
      accessTables: async () => testAccessTableList,
      accessTableDetail: async (tableFullName: string, days: number = 30) => ({
        ...testAccessTableDetail,
        tableFullName,
        days,
      }),
      accessUnused: async () => testAccessUnused,
      accessNoAccess: async () => testAccessNoAccess,
      accessExportUrl: (kind: "tables" | "holders" | "unused" | "no-access", days: number = 30) =>
        `/api/usage-analytics/access/export?kind=${kind}&days=${days}`,
    },
    dataAccess: {
      getSettings: () =>
        overrides.dataAccessSettings instanceof Error
          ? Promise.reject(overrides.dataAccessSettings)
          : Promise.resolve(overrides.dataAccessSettings ?? testDataAccessSettings),
      saveSettings: async (body: DataAccessSettings) => ({
        ...(overrides.dataAccessSettings instanceof Error
          ? testDataAccessSettings
          : (overrides.dataAccessSettings ?? testDataAccessSettings)),
        settings: body,
      }),
      readiness: () =>
        overrides.dataAccessReadiness instanceof Error
          ? Promise.reject(overrides.dataAccessReadiness)
          : Promise.resolve(overrides.dataAccessReadiness ?? testDataAccessReadiness),
      listRuns: async (
        params?: { mode?: "dry_run" | "apply"; page?: number; pageSize?: number },
      ) => {
        if (overrides.dataAccessRun instanceof Error) {
          return Promise.reject(overrides.dataAccessRun);
        }
        if (overrides.dataAccessRun === null) {
          return {
            runs: [],
            total: 0,
            page: params?.page ?? 1,
            pageSize: params?.pageSize ?? 20,
            mode: params?.mode ?? null,
            retentionDays: 30,
          };
        }
        const run = overrides.dataAccessRun ?? testDataAccessRun;
        const mode = params?.mode;
        const include = !mode || run.mode === mode;
        return {
          runs: include ? [run] : [],
          total: include ? 1 : 0,
          page: params?.page ?? 1,
          pageSize: params?.pageSize ?? 20,
          mode: mode ?? null,
          retentionDays: 30,
        };
      },
      getRun: async (runId: string) => {
        if (overrides.dataAccessRun instanceof Error) {
          return Promise.reject(overrides.dataAccessRun);
        }
        if (overrides.dataAccessRun === null) {
          throw new Error("Run not found");
        }
        const run = overrides.dataAccessRun ?? testDataAccessRun;
        if (run.runId !== runId) throw new Error("Run not found");
        return run;
      },
      latestRun: async (mode?: "dry_run" | "apply") => {
        if (overrides.dataAccessRun instanceof Error) {
          return Promise.reject(overrides.dataAccessRun);
        }
        if (overrides.dataAccessRun === null) return null;
        const run = overrides.dataAccessRun ?? testDataAccessRun;
        if (mode && run.mode !== mode) return null;
        return run;
      },
      analytics: async (days: number) => {
        if (overrides.dataAccessAnalytics instanceof Error) {
          return Promise.reject(overrides.dataAccessAnalytics);
        }
        return { ...(overrides.dataAccessAnalytics ?? testDataAccessAnalytics), days };
      },
      analyticsRuns: async (params?: { page?: number; pageSize?: number }) => {
        if (overrides.dataAccessRuns instanceof Error) return Promise.reject(overrides.dataAccessRuns);
        return {
          ...(overrides.dataAccessRuns ?? testDataAccessRunsPage),
          page: params?.page ?? 1,
          pageSize: params?.pageSize ?? 25,
        };
      },
      analyticsGrants: async (params?: { page?: number; pageSize?: number }) => {
        if (overrides.dataAccessGrants instanceof Error) return Promise.reject(overrides.dataAccessGrants);
        return {
          ...(overrides.dataAccessGrants ?? testDataAccessGrantsPage),
          page: params?.page ?? 1,
          pageSize: params?.pageSize ?? 25,
        };
      },
      runNow: async (_mode?: "dry_run" | "apply") =>
        overrides.dataAccessRun instanceof Error
          ? Promise.reject(overrides.dataAccessRun)
          : Promise.resolve(overrides.dataAccessRun ?? testDataAccessRun),
      pendingSummary: async () => {
        if (overrides.pendingSummary instanceof Error) return Promise.reject(overrides.pendingSummary);
        return overrides.pendingSummary ?? testPendingSummary;
      },
      pendingItems: async (params: { kind?: string; status?: string; page: number; pageSize: number }) => {
        if (overrides.pendingItems instanceof Error) return Promise.reject(overrides.pendingItems);
        const base = overrides.pendingItems ?? testPendingItems;
        const items = base.items.filter(
          (item) =>
            (!params.kind || params.kind === "expired" || item.kind === params.kind) &&
            (!params.status || item.status === params.status),
        );
        return { items, total: items.length, page: params.page, pageSize: params.pageSize };
      },
      tagChanges: async (params: { page: number; pageSize: number }) => {
        if (overrides.tagChanges instanceof Error) return Promise.reject(overrides.tagChanges);
        return { ...(overrides.tagChanges ?? testTagChanges), page: params.page, pageSize: params.pageSize };
      },
      myAccessStatus: async () => {
        if (overrides.accessStatus instanceof Error) return Promise.reject(overrides.accessStatus);
        return overrides.accessStatus ?? testAccessStatus;
      },
      accessStatus: async (ids: string[]) => {
        if (overrides.accessStatus instanceof Error) return Promise.reject(overrides.accessStatus);
        const all = overrides.accessStatus ?? testAccessStatus;
        return { statuses: all.statuses.filter((s) => ids.includes(s.assignmentId)) };
      },
    },
    attributeExplorer: {
      analyze: async (body: import("@/api/types").AnalyzeAttributeRequest) => {
        const value = body.attributeValue ?? "";
        if (!value) {
          return {
            attributeKey: body.attributeKey,
            attributeValue: "*",
            kind: "row_filter" as const,
            groupName: null,
            parentGroup: null,
            holders: [],
            principals: [
              {
                principalName: "ana.lopez@example.com",
                principalType: "USER" as const,
                values: ["CA", "NY"],
                expiresAt: null,
              },
              {
                principalName: "finance-analysts",
                principalType: "GROUP" as const,
                values: ["TX"],
                expiresAt: null,
              },
            ],
            tables: [
              {
                fullName: "sandbox.default.orders",
                columnName: "state_code",
                tagValue: body.attributeKey,
                match: "exact" as const,
                groupName: null,
              },
            ],
            note: "Row-filter dimension overview.",
          };
        }
        if (body.attributeKey === "sensitivity") {
          return {
            attributeKey: body.attributeKey,
            attributeValue: value,
            kind: "sensitivity" as const,
            groupName: null,
            parentGroup: null,
            holders: [
              {
                principalName: "ana.lopez@example.com",
                principalType: "USER" as const,
                attributeValue: value,
                match: "exact" as const,
                expiresAt: null,
                assignmentId: "as-1",
              },
            ],
            principals: [],
            tables: [
              {
                fullName: "sandbox.default.customers",
                columnName: "email",
                tagValue: value.includes(".") ? value : `${value}.PII.Name`,
                match: value.includes(".") ? ("exact" as const) : ("descendant" as const),
                groupName: null,
              },
            ],
            note: "Sensitivity unmasks matching columns.",
          };
        }
        return {
          attributeKey: body.attributeKey,
          attributeValue: value,
          kind: "data_access" as const,
          groupName: "dac_finance",
          parentGroup: null,
          holders: [
            {
              principalName: "ana.lopez@example.com",
              principalType: "USER" as const,
              attributeValue: value,
              match: "exact" as const,
              expiresAt: null,
              assignmentId: "as-1",
            },
          ],
          principals: [],
          tables: [
            {
              fullName: "sandbox.finance.budget",
              tagValue: value,
              match: "exact" as const,
              groupName: "dac_finance",
            },
          ],
          note: null,
        };
      },
    },
    policies: {
      list: () => (policies instanceof Error ? Promise.reject(policies) : Promise.resolve(policies)),
      get: () => (policy instanceof Error ? Promise.reject(policy) : Promise.resolve(policy)),
    },
    identityAttributes: {
      listDefinitions: () =>
        definitions instanceof Error ? Promise.reject(definitions) : Promise.resolve(definitions),
      listGovernedTags: () =>
        governedTags instanceof Error ? Promise.reject(governedTags) : Promise.resolve(governedTags),
      upsertDefinition: async (body: UpsertAttributeDefinitionRequest) => ({
        key: body.key ?? body.governedTagKeys[0] ?? "",
        description: body.description ?? null,
        governedTagKeys: body.governedTagKeys,
        valueSource: body.valueSource ?? "governed_tags",
        valueSql: body.valueSql ?? null,
        allowedValues: [],
        createdBy: "admin",
        createdAt: "2026-01-01T00:00:00Z",
        updatedBy: "admin",
        updatedAt: "2026-01-01T00:00:00Z",
      }),
      deleteDefinition: async () => undefined,
      listGrantableAttributes: async (): Promise<GrantableAttributeList> => {
        if (user instanceof Error) return Promise.reject(user);
        if (definitions instanceof Error) return Promise.reject(definitions);
        if (user.isAdmin) {
          return {
            attributes: definitions.definitions.map((item) => ({ key: item.key, categories: [] })),
            total: definitions.definitions.length,
          };
        }
        return {
          attributes: [
            { key: "data_access", categories: ["finance"] },
            { key: "sensitivity", categories: ["finance"] },
            { key: "finance.state", categories: ["finance"] },
          ],
          total: 3,
        };
      },
      listAssignments: () =>
        assignments instanceof Error ? Promise.reject(assignments) : Promise.resolve(assignments),
      myAssignments: () =>
        myAttributes instanceof Error ? Promise.reject(myAttributes) : Promise.resolve(myAttributes),
      myAccess: () => (myAccess instanceof Error ? Promise.reject(myAccess) : Promise.resolve(myAccess)),
      myAccessResources: async (body: MyAccessResourcesRequest): Promise<MyAccessResources> => ({
        attributeKey: body.attributeKey,
        attributeValue: body.attributeValue,
        kind: body.attributeKey === "state" ? "row_filter" : body.attributeKey === "data_access" ? "data_access" : "sensitivity",
        tables:
          body.attributeKey === "state"
            ? [
                {
                  fullName: "sandbox.default.orders",
                  columnName: "state_code",
                  tagValue: "state",
                  match: "exact",
                  groupName: null,
                },
              ]
            : body.attributeKey === "data_access"
              ? [
                  {
                    fullName: "sandbox.finance.budget",
                    tagValue: body.attributeValue,
                    match: "exact",
                    groupName: "dac_finance",
                  },
                ]
              : [
                  {
                    fullName: "sandbox.default.customers",
                    columnName: "email",
                    tagValue: body.attributeValue,
                    match: "exact",
                    groupName: null,
                  },
                ],
      }),
      assign: async (body: AssignAttributeRequest) =>
        ({
          assignmentId: "new",
          principalName: body.principalName,
          principalType: body.principalType,
          attributeKey: body.attributeKey,
          attributeValue: body.attributeValue,
          source: "MANUAL",
          grantedBy: "admin",
          justification: body.justification ?? null,
          expiresAt: body.expiresAt ?? null,
          createdAt: "2026-01-01T00:00:00Z",
          revokedAt: null,
          revokedBy: null,
          active: true,
        }) satisfies IdentityAttributeAssignment,
      bulkAssign: async (body: BulkAssignRequest): Promise<BulkAssignResult> => {
        const succeeded = body.principals.flatMap((principal) =>
          body.attributes.map((attribute, index) => ({
            assignmentId: `bulk-${index}-${principal.principalName}`,
            principalName: principal.principalName,
            principalType: principal.principalType,
            attributeKey: attribute.attributeKey,
            attributeValue: attribute.attributeValue,
            source: "MANUAL" as const,
            grantedBy: "admin",
            justification: body.justification ?? null,
            expiresAt: body.expiresAt ?? null,
            createdAt: "2026-01-01T00:00:00Z",
            revokedAt: null,
            revokedBy: null,
            active: true,
          })),
        );
        return {
          succeeded,
          skipped: [],
          failed: [],
          totalRequested: succeeded.length,
        };
      },
      revoke: async (assignmentId: string) => ({
        ...testMyAttributes.assignments[0]!,
        assignmentId,
        active: false,
        revokedAt: "2026-01-02T00:00:00Z",
        revokedBy: "admin",
      }),
      listCategoryApprovers: () =>
        categoryApprovers instanceof Error
          ? Promise.reject(categoryApprovers)
          : Promise.resolve(categoryApprovers),
      upsertCategoryApprover: async (body: UpsertCategoryApproverRequest) => {
        const principals = body.principals?.length
          ? body.principals
          : body.principalName && body.principalType
            ? [{ principalName: body.principalName, principalType: body.principalType }]
            : [];
        const approvers = principals.map((item, index) => ({
          approverId: `new-ap-${index}`,
          attributeKey: body.attributeKey ?? "access",
          categoryPath: body.categoryPath,
          principalName: item.principalName,
          principalType: item.principalType,
          createdBy: "admin",
          createdAt: "2026-01-01T00:00:00Z",
        }));
        return { approvers, total: approvers.length };
      },
      deleteCategoryApprover: async () => undefined,
      createAccessRequest: async (body: CreateAccessRequestBody) => ({
        requestId: "new-req",
        requesterName: "ana.lopez@example.com",
        attributeKey: body.attributeKey ?? "sensitivity",
        attributeValue: body.attributeValue,
        requestedExpiresAt: body.requestedExpiresAt,
        justification: body.justification,
        status: "PENDING" as const,
        decidedBy: null,
        decidedAt: null,
        decisionNote: null,
        approvedExpiresAt: null,
        createdAt: "2026-01-01T00:00:00Z",
        resolvedCategory: body.attributeKey && body.attributeKey !== "sensitivity" ? null : "finance",
        routedTo:
          body.attributeKey && body.attributeKey !== "sensitivity"
            ? ("app_admins" as const)
            : ("category_approvers" as const),
        approvers:
          body.attributeKey && body.attributeKey !== "sensitivity"
            ? []
            : [{ principalName: "finance-owners", principalType: "GROUP" }],
      }),
      myAccessRequests: () =>
        myAccessRequests instanceof Error
          ? Promise.reject(myAccessRequests)
          : Promise.resolve(myAccessRequests),
      cancelAccessRequest: async (requestId: string) => ({
        ...testMyAccessRequests.requests[0]!,
        requestId,
        status: "CANCELLED" as const,
      }),
      approvalsInbox: () =>
        approvals instanceof Error ? Promise.reject(approvals) : Promise.resolve(approvals),
      approveAccessRequest: async (requestId: string, _body?: DecideAccessRequestBody) => ({
        ...testMyAccessRequests.requests[0]!,
        requestId,
        status: "APPROVED" as const,
      }),
      denyAccessRequest: async (requestId: string, _body?: DecideAccessRequestBody) => ({
        ...testMyAccessRequests.requests[0]!,
        requestId,
        status: "DENIED" as const,
      }),
      approveRenewal: async (assignmentId: string) => ({
        ...testMyAttributes.assignments[0]!,
        assignmentId,
      }),
      dismissRenewal: async () => undefined,
      approveSubscriptionRenewal: async (subscriptionId: string) => ({
        subscriptionId,
        name: "sub",
        displayName: "Sub",
      }),
      dismissSubscriptionRenewal: async () => undefined,
    },
    maskRules: {
      list: () =>
        maskRules instanceof Error ? Promise.reject(maskRules) : Promise.resolve(maskRules),
      upsert: async (body: UpsertMaskRuleRequest) => ({
        ruleKey: body.ruleKey,
        description: body.description ?? null,
        kind: body.kind ?? "builtin",
        handler: String(body.handler ?? body.ruleKey),
        expression: body.expression ?? null,
        params: body.params ?? {},
        validatedAt: body.kind === "custom" ? "2026-01-01T00:00:00Z" : null,
        updatedBy: "admin",
        updatedAt: "2026-01-01T00:00:00Z",
      }),
      delete: async () => undefined,
      seed: async () => testMaskRules,
      packStatus: async () => testMaskRulePack,
      ensurePack: async () => testMaskRulePack,
      syncUc: async () => ({ rules: 3, salt_configured: 1 }),
      rotateSalt: async () => testMaskRulePack.config,
      draftHandler: async () => ({
        expression: "concat('ID-', sha2(lower(trim(v)), 256))",
        explanation: "Prefixed joinable hash",
        sampleInputs: ["alice@gmail.com", "CA"],
      }),
      validateHandler: async (body: MaskHandlerValidateRequest) => ({
        ok: true,
        expression: body.expression,
        samples: [
          { input: "alice@gmail.com", output: "ID-abc", error: null },
          { input: "CA", output: "ID-def", error: null },
        ],
        validationToken: "token",
      }),
    },
    rowFilters: {
      listDimensions: () =>
        rowFilterDimensions instanceof Error
          ? Promise.reject(rowFilterDimensions)
          : Promise.resolve(rowFilterDimensions),
      upsertDimension: async (body: UpsertRowFilterDimensionRequest) => ({
        key: body.key ?? `${body.accessPath}.${body.name}`,
        accessPath: body.accessPath,
        name: body.name,
        description: body.description ?? null,
        valueSource: body.valueSource,
        valueSql: body.valueSql ?? null,
        allowedValueCount: body.allowedValues?.length ?? 0,
        sampleValues: body.allowedValues ?? [],
        attachmentCount: 0,
      }),
      deleteDimension: async () => undefined,
      refreshDimension: async () => testRowFilterDimensions.dimensions[0]!,
      previewSeed: async () => ({ values: ["CA", "NY", "TX"], total: 3 }),
      packStatus: () => Promise.resolve(testRowFilterPack),
      ensurePack: async () => testRowFilterPack,
      listAttachments: () =>
        rowFilterAttachments instanceof Error
          ? Promise.reject(rowFilterAttachments)
          : Promise.resolve(rowFilterAttachments),
      attach: async (body: AttachRowFilterRequest) => body,
      detach: async () => undefined,
    },
    accessExplorer: {
      search: async () => ({
        tables: [
          { catalogName: "demo", schemaName: "default", tableName: "customers" },
          { catalogName: "demo", schemaName: "default", tableName: "abac_type_test" },
        ],
        total: 2,
      }),
      analyze: async () => testTableAccessInsight,
      catalogs: async () => ({
        catalogs: [{ catalogName: "demo" }, { catalogName: "sandbox" }],
        total: 2,
        truncated: false,
      }),
      schemas: async (catalog: string) => ({
        schemas: [{ catalogName: catalog, schemaName: "default" }],
        total: 1,
        truncated: false,
      }),
      tables: async (catalog: string, schema: string) => ({
        tables: [
          { catalogName: catalog, schemaName: schema, tableName: "customers", tableType: "MANAGED" },
          { catalogName: catalog, schemaName: schema, tableName: "orders_view", tableType: "VIEW" },
        ],
        total: 2,
        truncated: false,
      }),
    },
    help: {
      flows: async () =>
        "# Developer guide\n\n## Mental model\n\nMasks and row filters.\n\n## Row filter flow\n\nUse `state=*`.\n",
      docs: async () => ({
        docs: [
          {
            slug: "user",
            title: "User guide",
            description: "Access explorer for signed-in users.",
            sourcePath: "docs/user-guide.md",
            audiences: ["user"],
          },
          {
            slug: "approver",
            title: "Approver guide",
            description: "Approvals for category approvers.",
            sourcePath: "docs/approver-guide.md",
            audiences: ["approver"],
          },
          {
            slug: "masking-row-filters",
            title: "Masking & row filters",
            description: "Masks and row filters.",
            sourcePath: "docs/mask-and-row-filter-flows.md",
            audiences: ["admin"],
          },
          {
            slug: "grants-sync",
            title: "Grants sync",
            description: "dac_* groups and grants.",
            sourcePath: "docs/grants-sync.md",
            audiences: ["admin"],
          },
        ],
      }),
      doc: async (slug: string) => {
        if (slug === "grants-sync") {
          return "# Grants sync\n\n## Apply order and APIs\n\nAccount SCIM then GRANT.\n\n```mermaid\nflowchart TD\n  a --> b\n```\n";
        }
        if (slug === "user") {
          return "# User guide\n\n## Access explorer\n\nAnalyze a table and request attributes.\n";
        }
        if (slug === "approver") {
          return "# Approver guide\n\n## Approvals inbox\n\nApprove or deny requests.\n";
        }
        return "# Developer guide\n\n## Mental model\n\nMasks and row filters.\n\n## Row filter flow\n\nUse `state=*`.\n";
      },
      apiReference: async () => ({
        endpoints: [
          {
            method: "POST",
            path: "/api/data-access/runs",
            tag: "data-access",
            summary: "Run a data-access sync now (dry-run or apply).",
            description: "Requires app admin.",
            access: "admin" as const,
            requestBody: "RunDataAccessRequest | None",
            responseModel: "DataAccessRun",
            parameters: [],
            handler: "backend.app.api.routes.data_access.run_now",
          },
          {
            method: "GET",
            path: "/api/me",
            tag: "identity",
            summary: "Return the signed-in user.",
            description: "",
            access: "user" as const,
            requestBody: null,
            responseModel: "CurrentUser",
            parameters: [],
            handler: "backend.app.api.routes.me.me",
          },
        ],
      }),
    },
    policyExceptions: {
      list: async () => ({
        exceptions: [
          {
            exceptionId: "system:app-sp",
            principalName: "app-sp",
            principalType: "SERVICE_PRINCIPAL",
            note: "App service principal (built-in)",
            createdBy: null,
            createdAt: "2026-01-01T00:00:00Z",
            system: true,
          },
        ],
        total: 1,
        systemPrincipals: ["app-sp"],
      }),
      upsert: async (body: UpsertPolicyExceptionRequest) => ({
        exceptionId: "ex-1",
        principalName: body.principalName,
        principalType: body.principalType,
        note: body.note ?? null,
        createdBy: "admin",
        createdAt: "2026-01-01T00:00:00Z",
        system: false,
      }),
      delete: async () => undefined,
      apply: async () => ({
        exceptPrincipals: ["app-sp", "data-services"],
        maskPackSynced: true,
        rowFilterPackSynced: true,
      }),
    },
    subscriptions: {
      options: async () => overrides.subscriptionOptions ?? testSubscriptionOptions,
      catalog: async () => ({ items: [], total: 0 }),
      requestJoin: async (subscriptionId: string, justification: string) => ({
        requestId: "req-sub-1",
        requesterName: "test@example.com",
        attributeKey: "subscription",
        attributeValue: subscriptionId,
        requestedExpiresAt: testSubscription.expiresAt,
        justification,
        status: "PENDING",
        decidedBy: null,
        decidedAt: null,
        decisionNote: null,
        approvedExpiresAt: null,
        createdAt: new Date().toISOString(),
        resolvedCategory: testSubscription.displayName,
        routedTo: "APP_ADMINS",
        approvers: [],
        displayLabel: testSubscription.displayName,
      }),
      list: async () => {
        const subscriptions = overrides.subscriptions ?? [testSubscription];
        return { subscriptions, total: subscriptions.length };
      },
      get: async (id: string) => {
        const found = (overrides.subscriptions ?? [testSubscription]).find((s) => s.subscriptionId === id);
        if (!found) throw new Error("not found");
        return found;
      },
      preview: async () => ({
        groupName: "dac_subscription_x",
        objects: [],
        totalObjects: 0,
        skippedUnreviewed: 0,
        grantCount: 0,
        truncated: false,
        warnings: [],
      }),
      browse: async () => ({ items: [] }),
      create: async (body: SubscriptionDraft) => ({ ...testSubscription, ...body, subscriptionId: "sub-new" }),
      update: async (id: string, body: SubscriptionDraft) => ({ ...testSubscription, ...body, subscriptionId: id }),
      decide: async () => testSubscription,
      extend: async () => testSubscription,
      revoke: async () => testSubscription,
      sync: async () => testSubscription,
      delete: async () => undefined,
    },
  } as unknown as ApiServices;
}

export function renderApp(path = "/", services: ApiServices = fakeServices()) {
  sessionStorage.clear();
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  return render(
    <QueryClientProvider client={queryClient}>
      <PreferencesProvider>
        <ApiProvider services={services}>
          <ViewAsProvider>
            <RouterProvider router={router} />
          </ViewAsProvider>
        </ApiProvider>
      </PreferencesProvider>
    </QueryClientProvider>,
  );
}
