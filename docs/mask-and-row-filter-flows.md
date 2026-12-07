# Developer guide: column masks and row filters

This document describes the **end-to-end enforcement chain** for presentation masking and
row-level filtering as used by this app. It is the source of truth for how Unity Catalog
functions, policies, tags, and app-managed registries fit together — and which pieces the app
regenerates vs which are static.

Default catalog/schema names below assume:

| Config | Default |
| --- | --- |
| `APP_CATALOG` | `data_governance_app` |
| `APP_SCHEMA` | `app` |
| `ABAC_FUNCTION_SCHEMA` | `masking_functions` |
| `MASK_VARIANT_POLICY_NAME` | `mask_sensitivity_variant` |
| `ROW_FILTER_POLICY_NAME` | `rf_by_dimension` |
| `MASK_RULE_TAG_KEY` | `mask_rule` (fallback; the Data access settings page value wins once saved) |
| `DATA_TYPE_TAG_KEY` | `data_type` (fallback; the Data access settings page value wins once saved) |
| `ROW_FILTER_TAG_KEY` | `row_filter` |

The mask rule and data type tag keys are also editable on the **Data access settings** page
(`maskRuleTagKey`, `dataTypeTagKey`). Changing either one does not retag columns. Retag the
affected columns with the new key, then sync the mask pack, or the policies will not match.

Code owners:

| Area | Primary files |
| --- | --- |
| Mask registry + pack | `backend/app/services/mask_rules.py` |
| Mask UDF SQL builders | `backend/app/services/mask_handler_sql.py` |
| Row-filter pack | `backend/app/services/row_filters.py` |
| Identity mirror for UDFs | `backend/app/services/identity_uc_sync.py` |
| Access Explorer (read path) | `backend/app/services/access_explorer.py` |
| Models | `backend/app/models/mask_rule.py`, `row_filter.py`, `access_explorer.py` |

---

## Mental model

Authorization and presentation are separate:

1. **Who may see a clear value?** Column tags `access_path` + `sensitivity` plus the
   caller’s `sensitivity` identity attribute (via `has_sensitivity`).
2. **How does a denied value look?** Column tag `mask_rule` → registry → `apply_mask_rule`.
3. **Which rows are visible?** Column tag `row_filter=<dimension>` → `has_row_access(row, dim)`.

Unity Catalog table **grants** (who may `SELECT` a table at all) are handled by the separate
tag-driven sync; see the **Grants sync** guide. This guide covers ABAC masks and row filters,
which apply only after a caller can already read the table.

```mermaid
flowchart TD
  query["User SELECT on tagged table"] --> policy["ABAC policy MATCH COLUMNS"]
  policy -->|column mask| maskVariant["mask_variant(...)"]
  policy -->|row filter| hasRow["has_row_access(value, dim)"]
  maskVariant --> hasSens["has_sensitivity(category.sensitivity)"]
  hasSens -->|allowed| clear["return value"]
  hasSens -->|denied| apply["apply_mask_rule(value, mask_rule)"]
  apply --> resolve["_resolve_mask_handler(mask_rule)"]
  resolve --> registry["UC mirror mask_rule_definitions"]
  apply --> handlers["builtin CASE / custom expression"]
  hasRow --> idMirror["UC mirror identity_attributes"]
```

---

## Column mask flow

### 1. Tags on the column (static metadata)

| Tag | Role |
| --- | --- |
| `access_path` | Left side of the required path (e.g. `finance.budget`). Same key as the table's access tag; on a sensitive column it is the table's path |
| `sensitivity` | Right side / leaf (e.g. `PII.Name`) |
| `data_type` | Routes geometry/geography to separate policies; required by the VARIANT policy match |
| `mask_rule` | Presentation algorithm name (registry key). Missing/unknown → `full` |

**Required path** checked by auth: `concat_ws('.', access_path, sensitivity)`  
Example: `finance.budget.PII.Name`.

Admins set tags in UC (`ALTER TABLE … ALTER COLUMN … SET TAGS`). The app does **not** rewrite
column tags when editing mask rules (except ensuring governed tag *values* exist for
`mask_rule`).

### 2. Metastore policy `mask_sensitivity_variant` — **app-regenerated**

Created by `MaskRuleService._recreate_variant_policy` on **Sync registry / Ensure pack**.

- Scope: `ON METASTORE`, `TO account users`, `FOR TABLES`
- When: `has_tag_value('data_access_controlled', 'true')` (catalog enrollment tag; configurable
  via Data Access settings). Tables inherit the catalog tag for this check.
- Match: columns with `access_path`, `sensitivity`, `data_type` where `data_type` is
  **not** `geometry` or `geography`
- Action: `COLUMN MASK data_governance_app.masking_functions.mask_variant`
- Passes: category, sensitivity, and `mask_rule` tag values via `get_column_tag_value`

Geometry / geography columns use two sibling policies, `mask_sensitivity_geometry` and
`mask_sensitivity_geography`, also created by `MaskRuleService._recreate_geo_policies` on
**Sync registry / Ensure pack**. They share the same `WHEN` enrollment clause and `EXCEPT`
principals, match `access_path` + `sensitivity` + `data_type = geometry|geography`,
and call `mask_geometry_4326` / `mask_geography_4326`.

Those UDFs are created by `_ensure_geo_functions` (pack sync) and by the
`masking_functions` setup step (deploy). Parameter/return types must be SRID-qualified
(`GEOMETRY(4326)` / `GEOGRAPHY(4326)`); bare `GEOMETRY` / `GEOGRAPHY` fail with
`UNSUPPORTED_DATATYPE` on SQL warehouses. Denied callers get `NULL`.

### 3. Function `mask_variant` — **app-owned (setup step + pack sync)**

FQN: `data_governance_app.masking_functions.mask_variant(value VARIANT, access_path STRING, sensitivity STRING, mask_rule STRING) RETURNS VARIANT`

Intended body (must stay aligned with Access Explorer):

1. If `has_sensitivity(concat_ws('.', access_path, sensitivity))` → return `value`
2. Else → `apply_mask_rule(value, mask_rule)`

Built by `build_mask_variant_sql` in `backend/app/services/abac_udfs.py`, shared by
`MaskRuleService._ensure_auth_functions` (pack sync) and the `masking_functions` setup step, so
both emit identical DDL. Do not confuse it with `apply_mask_rule`, which is regenerated from the
mask rule registry.

### 4. Function `has_sensitivity` — **app-owned (setup step + pack sync)**

FQN: `data_governance_app.masking_functions.has_sensitivity(required_path STRING) RETURNS BOOLEAN`

Reads the UC Delta mirror `data_governance_app.app.identity_attributes` and returns true when
the session user (or a group via `is_account_group_member`) holds an active, unexpired,
unrevoked `sensitivity` attribute whose value:

- equals `required_path`, or
- is a **prefix** of it (`required_path LIKE concat(value, '.%')`)

Built by `build_has_sensitivity_sql` in `abac_udfs.py`. Access Explorer mirrors this logic in Python (`has_sensitivity_access`) so suggestions match
enforcement without executing the UDF.

Identity rows are written by `IdentityAttributeService` and mirrored by `IdentityUcSync`
(Lakebase → UC) so UDFs can read them.

### 5. Function `_resolve_mask_handler` — **app-regenerated**

Builder: `build_resolve_handler_sql` in `mask_handler_sql.py`.  
Triggered by: upsert/delete/seed/ensure salt/ensure pack → `regenerate_apply_mask_rule`.

Looks up `mask_rule` in UC `…app.mask_rule_definitions`:

- `kind = custom` → returns `rule_key` (each custom handler is its own CASE key)
- builtin → returns `handler` (`full`, `joinable`, `email`, `phone`, `keep_last_n`)
- missing → `full`

### 6. Function `apply_mask_rule` — **app-regenerated**

Builder: `build_apply_mask_rule_sql`.

Signature: `(value VARIANT, mask_rule STRING) RETURNS VARIANT`

Behavior:

1. `NULL` in → `NULL` out  
2. Non-STRING variant → `NULL` (presentation handlers are string-only in v1)  
3. `CASE` on `_resolve_mask_handler(mask_rule)`:
   - **Builtin `full`**: `'***'`
   - **Builtin `joinable`**: `sha2` of lower(trim(v)) with salt from `masking_config.joinable_salt`
   - **Builtin `email` / `phone` / `keep_last_n`**: fixed SQL (see `builtin_branch_sql`)
   - **Custom**: stored expression over `v` (substituted with `cast(value AS STRING)`), allowlisted
     by `sanitize_expression`
4. Else `'***'`

Custom handlers require warehouse **validate** + HMAC `validation_token` before save. Optional
LLM draft uses Foundation Model endpoint `MASK_HANDLER_LLM_ENDPOINT`.

### 7. Registry storage

| Layer | Tables | Who writes |
| --- | --- | --- |
| App state | Lakebase `mask_rule_definitions`, `masking_config` (or in-memory/Delta backends) | App API |
| UC mirror (UDF-readable) | `data_governance_app.app.mask_rule_definitions`, `.masking_config` | `MaskRuleService.sync_to_uc` (app SP when Lakebase) |

Governed tag values for `mask_rule` are ensured via `GovernedTagService.ensure_values` so
admins can attach the names as column tags.

### Query-time cost of masked columns

On a 100k-row bench table cloned from `abac_type_test` (server-side
`CREATE TABLE AS SELECT *`, median of 3 runs after one warmup on the app warehouse):

| Masked columns | Median CTAS | Delta vs 0 |
| --- | ---: | ---: |
| 0 | ~1.9 s | — |
| 5 | ~3.9 s | ~+2.0 s |
| 10 | ~5.9 s | ~+4.0 s |
| 15 | ~7.0 s | ~+5.1 s |
| 23 (all) | ~13.6 s | ~+11.7 s |

Roughly **0.3–0.5 s per additional masked column** on this warehouse and row count.
Presentation handlers (`email`, `phone`, `joinable`, `keep_last_4`) and geo policies add more
than simple `non-string` nulling. Saving a mask **rule** is a different cost: it regenerates
`apply_mask_rule` on the warehouse (see Performance expected time for Save mask rule).

Reproduce with `scripts/mask_column_perf.py` (results: `scripts/mask_column_perf_results.json`).

### Decision flow: one column value at query time

```mermaid
flowchart TD
  q["SELECT reads a column value"] --> tagged{"Column has access_path, sensitivity, data_type tags?"}
  tagged -->|no| clearNoPolicy["No app mask policy matches: value returned"]
  tagged -->|yes| geo{"data_type is geometry or geography?"}
  geo -->|yes| geoPolicy["Static geo policies (outside this pack)"]
  geo -->|no| except{"Caller in policy EXCEPT list (app/admin SPs, Policy exceptions)?"}
  except -->|yes| clearExcept["Value returned unmasked"]
  except -->|no| variant["mask_variant(value, category, sensitivity, mask_rule)"]
  variant --> path["required_path = category.sensitivity, e.g. finance.budget.PII.Name"]
  path --> holder{"Active, unexpired, unrevoked sensitivity assignment for session user or one of their account groups?"}
  holder -->|no| mask
  holder -->|yes| match{"Assigned value equals required_path or is a dot-prefix of it?"}
  match -->|yes| clear["Value returned"]
  match -->|no| mask["apply_mask_rule(value, mask_rule)"]
  mask --> isNull{"value is NULL?"}
  isNull -->|yes| nullOut["NULL"]
  isNull -->|no| isString{"VARIANT holds a STRING?"}
  isString -->|no| nullOut2["NULL"]
  isString -->|yes| resolve["_resolve_mask_handler(mask_rule)"]
  resolve --> known{"mask_rule in UC mask_rule_definitions?"}
  known -->|no or tag missing| full["full: ***"]
  known -->|custom| custom["Stored custom expression over the value"]
  known -->|builtin| builtin{"handler"}
  builtin -->|full| full
  builtin -->|joinable| joinable["sha2 of lower(trim(v)) with salt"]
  builtin -->|email / phone / keep_last_n| fixed["Fixed SQL partial mask"]
```

Example: column tagged `finance.budget` + `PII.Name` + `mask_rule=joinable`. A user holding
`sensitivity=finance` sees clear text (prefix match). A user holding `finance.contracts` sees the
salted hash. A user holding nothing sees the hash too.

### Decision flow: admin edits a mask rule

```mermaid
flowchart TD
  edit["Admin: upsert / delete / seed rule, rotate salt"] --> customRule{"Custom handler?"}
  customRule -->|yes| validated{"Has valid HMAC validation_token from /handlers/validate?"}
  validated -->|no| reject["422: validate first"]
  validated -->|yes| save
  customRule -->|no| save["Save to app storage (Lakebase / Delta / memory)"]
  save --> mirror["sync_to_uc: replace UC mask_rule_definitions + masking_config"]
  mirror --> regen["Regenerate _resolve_mask_handler + apply_mask_rule"]
  regen --> tagValues["ensure_values: rule names become governed mask_rule tag values"]
  tagValues --> live["Next query uses the new handler; no table changes needed"]
  pack["Admin: Sync registry, UDF and policy (ensure_pack)"] --> mirror
  pack --> policy["Recreate mask_sensitivity_variant with current EXCEPT list"]
```

### Maintenance cheat sheet (masks)

| Artifact | Maintained by | When it changes |
| --- | --- | --- |
| Column tags | Humans / setup | Ad-hoc |
| `has_sensitivity` | Setup + App `ensure_pack` | Deploy / pack sync |
| `mask_variant` | Setup + App `ensure_pack` | Deploy / pack sync |
| `mask_geometry_4326` / `mask_geography_4326` | Setup + App `ensure_pack` | Deploy / pack sync |
| `mask_sensitivity_geometry` / `mask_sensitivity_geography` | App `ensure_pack` | Pack sync |
| Geo mask functions + policies | Manual / outside pack | Rare |
| `mask_sensitivity_variant` policy | App `ensure_pack` | Pack sync |
| `_resolve_mask_handler` | App regen | Every rule upsert/delete/seed/salt/pack |
| `apply_mask_rule` | App regen | Same |
| Lakebase + UC registry | App CRUD + `sync_to_uc` | Every mutation |
| Joinable salt | App rotate / seed | Explicit |

---

## Row filter flow

### 1. Dimension = identity attribute + governed tag value

A **dimension** is an identity attribute definition whose key is also a value of the governed
tag `row_filter` (e.g. `state`). Allowed values always include `*` (wildcard = all rows).

Created in the app UI (`Row filters` → dimension form) via
`RowFilterService.upsert_dimension` → identity definition + `ensure_values('row_filter', [key])`
→ `ensure_pack`.

### 2. Attachment = column tag

`attach` runs:

```sql
ALTER TABLE catalog.schema.table
ALTER COLUMN col SET TAGS ('row_filter' = 'state');
```

One dimension per table. Listed from `system.information_schema.column_tags`.

### 3. Function `has_row_access` — **app-regenerated**

Builder: `build_function_sql` in `row_filters.py`.  
FQN: `data_governance_app.masking_functions.has_row_access(row_value STRING, dim STRING) RETURNS BOOLEAN`

True when the UC identity mirror has an active assignment for `session_user()` or a group with:

- `attribute_key = dim`, and  
- `attribute_value = '*'` **or** equals `row_value` (case-insensitive for non-`*`)

Default deny when the caller has no matching attribute.

### 4. Policy `rf_by_dimension` — **app-regenerated**

Builder: `build_policy_sql`. Recreated on every `ensure_pack`.

- `ROW FILTER has_row_access`
- `WHEN has_tag_value('data_access_controlled', 'true')` (same enrollment tag as masks)
- `MATCH COLUMNS` is the OR of `has_tag_value('row_filter', '<each dimension>')`
- Passes `(column_value, get_column_tag_value(c, 'row_filter'))`
- `EXCEPT` built-in app + admin service principals **plus** any principals in the global
  Policy exceptions registry (Data Service groups, break-glass users, other SPs)
- If no dimensions exist → `DROP POLICY`

### Global policy exceptions

UI: `/exceptions` · API: `/api/policy-exceptions`

Admins manage a registry of USER / GROUP / SERVICE_PRINCIPAL principals that are added to the
`EXCEPT` clause on both `mask_sensitivity_variant` and `rf_by_dimension`. Saving an exception
(or clicking **Re-apply to policies**) regenerates both packs. App and admin SPs are always
included as built-in system exceptions and cannot be removed.

### Decision flow: one row at query time

```mermaid
flowchart TD
  q["SELECT scans a table"] --> tagged{"A column is tagged row_filter = a registered dimension?"}
  tagged -->|no| all["No app row filter: all rows visible"]
  tagged -->|yes| except{"Caller in rf_by_dimension EXCEPT list?"}
  except -->|yes| allExcept["All rows visible"]
  except -->|no| fn["has_row_access(column value, dimension)"]
  fn --> holder{"Active, unexpired, unrevoked assignment with attribute_key = dimension for session user or one of their account groups?"}
  holder -->|no| deny["Row hidden (default deny)"]
  holder -->|yes| value{"attribute_value is * or equals the row value (case-insensitive)?"}
  value -->|yes| show["Row visible"]
  value -->|no| deny
```

Example: `us_states.state` tagged `row_filter=finance.state`. A user with `finance.state=CA`
and `finance.state=NY` sees two rows; a user with `finance.state=*` sees all; a user with no
`finance.state` assignment sees none.

### Decision flow: admin configures a dimension

```mermaid
flowchart TD
  upsert["Admin: upsert dimension (e.g. state)"] --> def["Identity definition key=state; allowed values include *"]
  def --> tagValue["ensure_values: state becomes a governed row_filter tag value"]
  tagValue --> pack["ensure_pack"]
  pack --> fn["CREATE OR REPLACE FUNCTION has_row_access"]
  fn --> dims{"Any dimensions registered?"}
  dims -->|no| drop["DROP POLICY rf_by_dimension"]
  dims -->|yes| policy["CREATE OR REPLACE POLICY rf_by_dimension MATCH any registered dimension, EXCEPT exceptions"]
  attach["Admin: attach dimension to table.column"] --> oneDim{"Table already has a different dimension?"}
  oneDim -->|yes| reject["422: one dimension per table"]
  oneDim -->|no| setTag["ALTER TABLE ... ALTER COLUMN ... SET TAGS (row_filter = state)"]
```

### Maintenance cheat sheet (row filters)

| Artifact | Maintained by | When it changes |
| --- | --- | --- |
| Dimension definitions | App (identity defs) | Upsert/delete dimension |
| `row_filter` tag values | App `ensure_values` | Dimension upsert |
| Column attachments | App attach/detach | Explicit |
| `has_row_access` | App `ensure_pack` | Dimension or pack sync |
| `rf_by_dimension` policy | App `ensure_pack` | Same |
| Identity mirror rows | Assign / approve / sync-uc | Attribute lifecycle |

---

## App roles (admin vs user)

Membership in the configured **admin group** (`ADMIN_GROUP`, default `admins`) makes someone an
**App admin**. Everyone else is a **User**. Category approvers are Users who are also listed under
Identity → Category approvers (or belong to a listed group); `/api/me` exposes `isApprover`.

| Area | User | Category approver | App admin |
| --- | --- | --- | --- |
| Access explorer | yes | yes | yes |
| Identity → My attributes / Request access / My requests | yes | yes | yes |
| Approvals | no | yes | yes |
| Identity → Assignments | no | yes (paths they decide) | yes |
| Identity → Category approvers / Definitions | no | no | yes |
| Policies, Exceptions, Row filters, Mask rules, App status | no | no | yes |
| Help | yes | yes | yes |

The top bar shows **Admin**, **Approver**, or **User** next to the signed-in display name.

---

## Access Explorer (read + request path)

UI: `/access-explorer` · API: `POST /api/access-explorer/analyze`, `GET /api/access-explorer/search`

For a table the service:

1. Loads columns + relevant column tags from `information_schema`
2. Evaluates mask match the same way as `mask_sensitivity_variant` (and flags geo separately)
3. Resolves `mask_rule` through the **app registry** (same fallback to `full`)
4. Compares the user’s `sensitivity` attributes with `has_sensitivity_access`
5. Detects a `row_filter` tag on the table’s columns (falls back to the pack attachment index)
6. Suggests requestable attributes the user can submit from the explorer (or Identity → Request):
   - **Sensitivity** — one suggestion per distinct missing required path, plus optional **hierarchy
     parents** that cover 2+ missing leaves (when that parent is an allowed value)
   - **Row filter** — dimension `*` (all rows) and any concrete allowed values the user does not
     already hold

### Views inherit from their sources

Views carry no column tags. Setting one would make UC reject the view with
`UNSUPPORTED_NESTED_ROW_OR_COLUMN_ACCESS_POLICY`, because the base table already has a mask or
row filter. Masks and row filters still apply when the view is queried, so the explorer follows
lineage instead:

1. `system.access.column_lineage` maps each view column to its source table columns
   (`target_table_full_name` = view, `source_table_full_name` / `source_column_name` = source).
2. Source column tags (`access_path`, `sensitivity`, `mask_rule`, `data_type`,
   `row_filter`) are read from each source table.
3. A view column is reported as the strictest governed source: the first the user does not hold,
   otherwise the first governed source. All sources are named in the column notes.
4. Every distinct `row_filter` dimension across all source columns becomes its own row-filter
   suggestion. Join views can therefore show several dimensions.

If lineage is empty, the column is shown as not governed with "No column lineage recorded yet".
Lineage is recorded when queries run, so query a view once before analyzing it.

The view's own object tags (`access_path`, `data_governance_status`) are kept, so data-access
grant suggestions still apply to the view.

UC grants are intentionally omitted for now.

### Who reviews a request

| Attribute | Routing |
| --- | --- |
| `sensitivity` | Most-specific **access-path approvers** (users and/or groups) whose path is a prefix of the requested value. If none match → **app admins**. |
| Data-access attribute (linked to `access_path`) | Same most-specific path routing as `sensitivity`. |
| Row-filter dimensions (`finance.state`, …) | Same access-path approvers as the dimension's `scope_path`. If none match → **app admins**. |

Create requests via `POST /api/identity/access-requests` with `attribute_key` + `attribute_value`
(defaults to `sensitivity` when `attribute_key` is omitted). Approvals appear on the **Approvals**
page. Admins and path approvers can also grant directly from **Identity → Assignments**
(`POST /api/identity/assignments` or `/assignments/bulk`).

### Decision flow: request to enforcement

```mermaid
flowchart TD
  submit["POST /identity/access-requests (key, value, expiry, justification)"] --> future{"Expiry in the future?"}
  future -->|no| e1["422 expiry must be in the future"]
  future -->|yes| vocab{"Value in the definition's allowed values (case-insensitive)?"}
  vocab -->|no| e2["422 not allowed"]
  vocab -->|yes| dup{"Requester already has a pending request for key=value?"}
  dup -->|yes| e3["422 already pending"]
  dup -->|no| route{"Attribute key"}
  route -->|sensitivity, data-access, or row-filter| path["Most-specific configured access path that covers the value"]
  path --> hasApprovers{"Matched path has approvers?"}
  hasApprovers -->|yes| approvers["Routed to those users and groups"]
  hasApprovers -->|no| admins["Routed to app admins"]
  approvers --> decide{"Approve or deny (approver for this route, or app admin)"}
  admins --> decide
  decide -->|deny| denied["Request denied; nothing assigned"]
  decide -->|approve| assign["IdentityAttributeService.assign (USER, source=ACCESS_REQUEST)"]
  assign --> mirrorRow["Upsert UC mirror identity_attributes"]
  mirrorRow --> enforce{"Attribute key"}
  enforce -->|sensitivity| unmask["has_sensitivity now true: columns unmask on next query"]
  enforce -->|row-filter dimension| rows["has_row_access now true: rows appear on next query"]
  enforce -->|data-access| group["Next grants-sync apply adds the user to the dac_* group"]
```

Expiry and revocation run the same chain in reverse: the mirror row becomes inactive, the UDFs stop
matching immediately, and the next grants-sync apply removes data-access group membership.

---

## Identity attributes that power both flows

| Attribute key | Used by | How users get it |
| --- | --- | --- |
| `sensitivity` | `has_sensitivity` / column unmask | Access request → access-path approvers (or app admin) → assign; or Identity → Assignments (admin / path approver) |
| Row-filter dimension keys (`finance.state`, …) | `has_row_access` | Access request → access-path approvers for the dimension scope (or app admin) → assign; or Identity → Assignments |
| Data-access attribute | Grants sync `dac_*` group membership | Access request → access-path approvers (or app admin) → assign; or Identity → Assignments |

Mirror table: `data_governance_app.app.identity_attributes` (synced from Lakebase when that
backend is active).

---

## First-start seeding of the default mask rules

A new app starts with an empty rule registry. On the first start of the serving app, a background
thread (after the UC mirror resync) seeds the built-in rules (`full`, `email`, `phone`, `joinable`,
`keep_last_4`), the joinable salt, and the `mask_rule` tag values, then regenerates
`apply_mask_rule`. It does the same work as **Mask rules → Seed defaults**.

- **Once only.** Progress is stored in app settings (`mask_rules_bootstrap`): absent = never
  tried, `pending` = started but not finished (retried on the next start), `done` = finished.
  Rules an admin deletes later are not brought back.
- **Existing apps are untouched.** An app that already has rules is marked `done` and left alone.
- **One instance seeds.** A shared lease (`mask_rules_bootstrap_lock`) keeps two app instances
  from seeding at once, which could produce two different joinable salts.
- **Not the policies.** Seeding does not create the metastore mask policies; run **Sync registry,
  UDF and policy** for that.
- **Failures are logged, not fatal.** If seeding fails (for example the admin secret scope is not
  readable yet) the app still starts and retries on the next start. **Seed defaults** in the UI
  still works at any time.
- **Switch.** Set `MASK_RULES_AUTO_SEED=false` to turn it off. The sync Job never seeds.

## Operational checklist

1. After deploy: the default mask rules are seeded automatically on the first start of a new app
   (see [First-start seeding](#first-start-seeding-of-the-default-mask-rules)); confirm they are
   listed under **Mask rules**, then **Sync registry, UDF and policy**  
2. **Row filters → Sync pack** after adding dimensions  
3. Tag columns with the three sensitivity tags + `data_type` + optional `mask_rule`  
4. Attach at most one `row_filter` dimension per table  
5. Confirm `pack_status.in_sync` / `udf_in_sync` in the UI  
6. Use Access Explorer on a table to verify suggestions match expected denial behavior
