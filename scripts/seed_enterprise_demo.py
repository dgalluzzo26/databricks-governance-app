#!/usr/bin/env python3
"""Seed the demo from the FEMA enterprise function model (Option 3 in docs/fema-data-model-options.html).

For each of the 12 groups (8 Enterprise business units + 4 Mission units):

  * Catalog ``ent_<unit>`` tagged ``access_path=<unit>``, ``data_access_controlled=true``
  * Schema ``<subdomain>`` per subdomain, tagged ``access_path=<unit>.<subdomain>``
  * One table per suggested table in the doc, with ten sample rows each.
    Sensitive columns carry the subdomain's sensitivity tags; ``state`` carries
    ``row_filter=<unit>.state``.

Reuses the SQL runner, tag-policy helpers, and sample values from
``seed_data_governance_demo.py``. That script's ``dga_`` catalogs and
``seed_program_demo.py``'s ``prog_`` catalogs are not touched.

Usage:
  python scripts/seed_enterprise_demo.py --dry-run
  python scripts/seed_enterprise_demo.py --profile <profile> --warehouse-id <id>
  python scripts/seed_enterprise_demo.py --profile <profile> --warehouse-id <id> --unit workforce_and_hr
"""

from __future__ import annotations

import argparse
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from seed_data_governance_demo import (  # noqa: E402
    ACCESS_LEVEL_TAG,
    ACCESS_TAG,
    ALL_TYPES_SCHEMA,
    ALL_TYPES_SENSITIVITY_LEAVES,
    ALL_TYPES_TABLE,
    ENROLLMENT_TAG,
    REVIEW_TAG,
    REVIEW_VALUE,
    STATES,
    DatabricksSql,
    _sample,
    _sensitive_tags,
    all_types_path,
    build_all_types,
    ensure_all_types_policies,
    ensure_tag_policy,
    is_enterprise_table,
    tag_clause,
)

CATALOG_PREFIX = "ent_"
SENSITIVITY_TAG = "sensitivity"
ROW_FILTER_TAG = "row_filter"
ROWS_PER_TABLE = 10
NON_SENSITIVE = {"Public", "Aggregate"}

# Option 3 enterprise function model (internal and mission).
# Each entry: (unit name, [(subdomain name, [sensitivity], [tables])]).
UNITS: list[tuple[str, list[tuple[str, list[str], list[str]]]]] = [
    (
        "Workforce and HR",
        [
            (
                "Employee records and positions",
                ["PII", "SPII.SSN"],
                ["employee_master", "employee_contact_info", "position_descriptions", "org_hierarchy"],
            ),
            (
                "Recruiting and onboarding",
                ["PII"],
                ["job_requisitions", "candidate_applications", "onboarding_tasks", "new_hire_records"],
            ),
            (
                "Time, leave and pay",
                ["PII", "FIN.Income"],
                ["timecard_entries", "leave_balances", "salary_history", "pay_grades"],
            ),
            (
                "Benefits and health",
                ["PHI.Medical", "SPII"],
                [
                    "benefit_enrollments",
                    "benefit_elections",
                    "accommodation_requests",
                    "occupational_health_referrals",
                ],
            ),
            (
                "Performance and employee relations",
                ["PII", "LEGAL"],
                [
                    "performance_appraisals",
                    "goal_plans",
                    "employee_cases",
                    "grievance_records",
                    "separation_actions",
                    "exit_interviews",
                ],
            ),
            (
                "Workforce planning",
                ["Aggregate"],
                ["workforce_forecasts", "skills_inventory"],
            ),
        ],
    ),
    (
        "Personnel security",
        [
            (
                "Investigations and adjudication",
                ["SPII.Criminal", "SPII.Biometric"],
                [
                    "investigation_cases",
                    "investigation_results",
                    "adjudication_decisions",
                    "adjudication_appeals",
                    "suitability_cases",
                    "reinvestigation_cases",
                ],
            ),
            (
                "Clearances and access",
                ["SEC.Secret", "PII.GovId"],
                [
                    "clearance_grants",
                    "clearance_levels",
                    "access_authorizations",
                    "badge_records",
                    "credential_issuance_log",
                    "security_briefings",
                ],
            ),
            (
                "Continuous evaluation and insider threat",
                ["SEC.ThreatInfo", "LEGAL.Investigation"],
                [
                    "ce_alerts",
                    "ce_reviews",
                    "foreign_contact_reports",
                    "insider_threat_referrals",
                    "security_violations",
                    "violation_actions",
                ],
            ),
        ],
    ),
    (
        "Finance and budget",
        [
            (
                "Budget formulation and execution",
                ["BUS.Predecisional"],
                ["budget_requests", "budget_justifications", "apportionments", "allotments"],
            ),
            (
                "Obligations and ledger",
                ["FIN.Award"],
                [
                    "obligation_records",
                    "obligation_adjustments",
                    "gl_journal_entries",
                    "chart_of_accounts",
                    "cost_pools",
                    "cost_allocations",
                ],
            ),
            (
                "Payments and treasury",
                ["FIN.BankAcct"],
                ["payment_batches", "payment_vouchers", "treasury_accounts", "cash_transactions"],
            ),
            (
                "Payroll and travel",
                ["PII", "FIN.BankAcct"],
                [
                    "payroll_runs",
                    "payroll_deductions",
                    "travel_authorizations",
                    "travel_vouchers",
                    "charge_card_accounts",
                    "charge_card_transactions",
                ],
            ),
            (
                "Reporting and reconciliation",
                ["FIN"],
                ["financial_statements", "reporting_adjustments", "reconciliation_items"],
            ),
        ],
    ),
    (
        "Acquisition and contracts",
        [
            (
                "Requirements and solicitations",
                ["BUS.Predecisional"],
                ["acquisition_requests", "solicitations", "award_evaluations", "policy_waivers"],
            ),
            (
                "Awards and orders",
                ["BUS.Procurement"],
                [
                    "contract_awards",
                    "contract_modifications",
                    "task_orders",
                    "delivery_orders",
                    "reimbursable_agreements",
                    "purchase_card_transactions",
                ],
            ),
            (
                "Vendors and performance",
                ["BUS.Proprietary", "PII.Email"],
                [
                    "vendor_registry",
                    "vendor_registrations",
                    "performance_ratings",
                    "deliverable_status",
                    "small_business_goals",
                    "small_business_awards",
                ],
            ),
            (
                "Protests and closeout",
                ["LEGAL"],
                ["bid_protests", "closeout_records"],
            ),
        ],
    ),
    (
        "Facilities and assets",
        [
            (
                "Real property and leases",
                ["BUS"],
                [
                    "property_register",
                    "property_inventory",
                    "lease_agreements",
                    "lease_payments",
                    "capital_projects",
                    "project_milestones",
                    "disposal_records",
                ],
            ),
            (
                "Space and maintenance",
                ["PII.Name", "BUS"],
                [
                    "space_assignments",
                    "desk_assignments",
                    "work_orders",
                    "maintenance_schedules",
                    "utility_meter_readings",
                    "facility_permits",
                ],
            ),
            (
                "Equipment and fleet",
                ["BUS"],
                [
                    "equipment_inventory",
                    "equipment_assignments",
                    "fleet_vehicles",
                    "fleet_trips",
                    "mobile_asset_status",
                ],
            ),
            (
                "Physical security",
                ["SEC.Infrastructure"],
                ["facility_access_events", "camera_systems"],
            ),
        ],
    ),
    (
        "Information technology and data",
        [
            (
                "Systems, applications and licenses",
                ["BUS"],
                [
                    "system_inventory",
                    "system_owners",
                    "application_catalog",
                    "application_releases",
                    "license_inventory",
                    "it_investment_portfolio",
                ],
            ),
            (
                "Identity and access",
                ["SEC.Systems"],
                ["access_grants", "access_reviews"],
            ),
            (
                "Security operations and logs",
                ["SEC.Secret", "PII.OnlineId"],
                ["security_alerts", "incident_tickets", "audit_events", "access_logs"],
            ),
            (
                "Network and service desk",
                ["SEC.Systems", "PII.Name"],
                ["network_devices", "network_outages", "service_tickets", "service_requests"],
            ),
            (
                "Data platform and catalog",
                ["BUS"],
                [
                    "pipeline_runs",
                    "data_quality_checks",
                    "dataset_catalog",
                    "lineage_edges",
                    "workspace_registry",
                    "cloud_account_costs",
                ],
            ),
        ],
    ),
    (
        "Legal, policy and records",
        [
            (
                "Policy and directives",
                ["Public", "BUS"],
                [
                    "policy_documents",
                    "policy_reviews",
                    "directive_register",
                    "delegation_orders",
                    "regulation_tracker",
                ],
            ),
            (
                "Legal matters and litigation",
                ["LEGAL.Privileged", "LEGAL.Litigation"],
                [
                    "legal_matters",
                    "legal_opinions",
                    "litigation_cases",
                    "litigation_holds",
                    "attorney_credentials",
                ],
            ),
            (
                "FOIA and privacy",
                ["PII"],
                [
                    "foia_requests",
                    "foia_responses",
                    "privacy_impact_assessments",
                    "system_of_records_notices",
                ],
            ),
            (
                "Ethics and civil rights",
                ["PII", "LEGAL.Investigation"],
                ["ethics_disclosures", "ethics_cases", "civil_rights_complaints"],
            ),
            (
                "Records and oversight",
                ["BUS"],
                ["records_schedule", "records_disposition", "oversight_requests"],
            ),
        ],
    ),
    (
        "Enterprise performance, audit and risk",
        [
            (
                "Audits and inspector reviews",
                ["LEGAL.Investigation"],
                [
                    "audit_engagements",
                    "audit_findings",
                    "ig_reviews",
                    "ig_recommendations",
                    "corrective_action_plans",
                ],
            ),
            (
                "Controls and improper payments",
                ["BUS"],
                [
                    "control_test_results",
                    "control_inventory",
                    "improper_payment_reviews",
                    "improper_payment_samples",
                ],
            ),
            (
                "Risk and continuity",
                ["BUS.Predecisional"],
                ["enterprise_risk_register", "risk_treatments", "continuity_plans"],
            ),
            (
                "Performance and strategy",
                ["BUS"],
                [
                    "performance_metrics",
                    "performance_targets",
                    "strategic_goals",
                    "strategic_milestones",
                    "management_reports",
                    "program_evaluation_reports",
                    "survey_responses",
                ],
            ),
        ],
    ),
    (
        "Mission operations and incidents",
        [
            (
                "Declarations and missions",
                ["BUS"],
                [
                    "declaration_requests",
                    "declaration_decisions",
                    "mission_assignments",
                    "mission_assignment_status",
                    "field_office_status",
                ],
            ),
            (
                "Operations and planning",
                ["BUS"],
                [
                    "tactical_actions",
                    "tactical_task_log",
                    "incident_action_plans",
                    "action_objectives",
                    "eoc_activations",
                    "eoc_staffing_shifts",
                ],
            ),
            (
                "Situational awareness",
                ["PII.Address"],
                ["sitrep_items", "situation_snapshots", "preliminary_damage_assessments"],
            ),
            (
                "Resources",
                ["BUS"],
                ["resource_requests", "request_fulfillment"],
            ),
            (
                "Mass care and recovery centers",
                ["PII", "PHI"],
                ["shelter_census", "feeding_site_counts", "drc_visits", "drc_service_records"],
            ),
            (
                "Search and rescue",
                ["PII.Geo"],
                ["sar_deployments", "rescue_incidents"],
            ),
        ],
    ),
    (
        "Disaster assistance programs",
        [
            (
                "Applicant registrations",
                ["SPII.SSN", "PII"],
                ["applicant_registrations", "applicant_household_members", "applicant_contacts"],
            ),
            (
                "Eligibility and appeals",
                ["PII", "SPII"],
                ["eligibility_decisions", "program_appeals", "dob_checks"],
            ),
            (
                "Individual assistance payments",
                ["FIN.BankAcct"],
                [
                    "ia_payment_transactions",
                    "ia_payment_batches",
                    "recoupment_cases",
                    "recoupment_payments",
                ],
            ),
            (
                "Housing",
                ["PII.Address"],
                ["direct_housing_units", "direct_housing_occupancy"],
            ),
            (
                "Public assistance and mitigation awards",
                ["FIN.Award", "BUS"],
                ["pa_project_worksheets", "pa_project_obligations", "hma_awards", "hma_project_costs"],
            ),
            (
                "Flood insurance",
                ["PII", "FIN.Insurance"],
                ["nfip_policies_in_force", "nfip_claims", "nfip_claim_payments"],
            ),
        ],
    ),
    (
        "Risk, hazards and mapping",
        [
            (
                "Planning and capability assessments",
                ["BUS.Predecisional"],
                [
                    "hazard_planning_docs",
                    "thira_scenarios",
                    "thira_capability_targets",
                    "capability_assessment_results",
                ],
            ),
            (
                "Hazard and flood analytics",
                ["Public", "BUS"],
                [
                    "flood_map_panels",
                    "flood_map_revisions",
                    "risk_index_scores",
                    "risk_index_inputs",
                    "hazard_model_runs",
                    "hazard_model_outputs",
                    "resilience_indices",
                    "exposure_inventory",
                ],
            ),
            (
                "Threat information",
                ["SEC.ThreatInfo"],
                ["threat_reports", "threat_indicators"],
            ),
            (
                "Critical infrastructure and safety",
                ["SEC.Infrastructure"],
                [
                    "ci_asset_register",
                    "ci_dependencies",
                    "dam_inventory",
                    "dam_inspections",
                    "radiation_monitoring",
                ],
            ),
        ],
    ),
    (
        "Preparedness, partners and engagement",
        [
            (
                "Training courses and enrollments",
                ["PII"],
                [
                    "course_catalog",
                    "course_versions",
                    "class_schedules",
                    "class_rosters",
                    "qualification_records",
                    "position_qualifications",
                ],
            ),
            (
                "Exercises",
                ["BUS"],
                ["exercise_plans", "exercise_evaluations"],
            ),
            (
                "Partner agreements",
                ["BUS.Predecisional"],
                [
                    "state_agreements",
                    "tribal_agreements",
                    "mou_register",
                    "mou_obligations",
                    "partner_commitments",
                ],
            ),
            (
                "Public alerts and affairs",
                ["PII.Phone", "PII.Name"],
                ["alert_messages", "alert_activations", "press_releases", "media_inquiries"],
            ),
            (
                "Outreach and digital engagement",
                ["PII.Email", "PII.OnlineId"],
                [
                    "outreach_events",
                    "outreach_attendance",
                    "web_analytics",
                    "social_posts",
                    "translation_requests",
                ],
            ),
        ],
    ),
]


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


@dataclass(frozen=True)
class BusinessUnit:
    slug: str
    name: str
    subdomains: tuple[Subdomain, ...]


@dataclass(frozen=True)
class Subdomain:
    slug: str
    name: str
    sensitivity: tuple[str, ...]
    tables: tuple[str, ...]


@dataclass(frozen=True)
class TableSpec:
    name: str
    columns_sql: str
    rows_sql: str
    table_tags: dict[str, str]
    column_tags: dict[str, dict[str, str]]


def build_model(unit_filter: list[str] | None = None) -> list[BusinessUnit]:
    model: list[BusinessUnit] = []
    for unit_name, subs in UNITS:
        unit_slug = slugify(unit_name)
        if unit_filter and unit_slug not in unit_filter:
            continue
        subdomains = tuple(
            Subdomain(slugify(name), name, tuple(sens), tuple(tables)) for name, sens, tables in subs
        )
        for sub in subdomains:
            if len(set(sub.tables)) != len(sub.tables):
                raise ValueError(f"duplicate table name in {unit_slug}.{sub.slug}")
        model.append(BusinessUnit(unit_slug, unit_name, subdomains))
    if unit_filter:
        unknown = set(unit_filter) - {u.slug for u in model}
        if unknown:
            raise ValueError(f"unknown unit(s): {sorted(unknown)}")
    return model


def focus_columns(sensitivity: tuple[str, ...]) -> list[tuple[str, str]]:
    """(column name, sensitivity leaf or class) for each sensitive column."""
    cols: list[tuple[str, str]] = []
    for leaf in sensitivity:
        if leaf in NON_SENSITIVE:
            continue
        name = "full_name" if leaf == "PII.Name" else f"{leaf.split('.')[-1].lower()}_value"
        cols.append((name, leaf))
    return cols


def table_spec(unit: BusinessUnit, sub: Subdomain, table: str) -> TableSpec:
    path = f"{unit.slug}.{sub.slug}"
    focus = focus_columns(sub.sensitivity)
    middle = [(name, "STRING") for name, _ in focus] if focus else [("label", "STRING")]

    columns = [("record_id", "BIGINT"), *middle, ("state", "STRING"), ("amount_usd", "DOUBLE")]
    columns_sql = ", ".join(f"`{name}` {dtype}" for name, dtype in columns)

    rows = []
    for i in range(1, ROWS_PER_TABLE + 1):
        mid_vals = [f"'{_sample(leaf, i)}'" for _, leaf in focus] if focus else [f"'{table}-{i:03d}'"]
        vals = [str(i), *mid_vals, f"'{STATES[(i - 1) % len(STATES)]}'", f"{i * 1250.5:.2f}"]
        rows.append("(" + ", ".join(vals) + ")")

    enterprise = is_enterprise_table(table)
    column_tags = {name: _sensitive_tags(path, leaf) for name, leaf in focus}
    if not enterprise:
        column_tags["state"] = {"row_filter": f"{unit.slug}.state"}
    return TableSpec(
        name=table,
        columns_sql=columns_sql,
        rows_sql=", ".join(rows),
        table_tags={
            ACCESS_TAG: path,
            REVIEW_TAG: REVIEW_VALUE,
            ACCESS_LEVEL_TAG: "enterprise" if enterprise else "restricted",
        },
        column_tags=column_tags,
    )


def catalog_name(unit: BusinessUnit) -> str:
    return f"{CATALOG_PREFIX}{unit.slug}"


def create_catalog(sql: DatabricksSql, unit: BusinessUnit) -> None:
    cat = catalog_name(unit)
    sql.execute(f"CREATE CATALOG IF NOT EXISTS `{cat}`")
    sql.execute(
        f"ALTER CATALOG `{cat}` SET TAGS ("
        + tag_clause({ACCESS_TAG: unit.slug, REVIEW_TAG: REVIEW_VALUE, ENROLLMENT_TAG: "true"})
        + ")"
    )


def build_subdomain(sql: DatabricksSql, unit: BusinessUnit, sub: Subdomain) -> None:
    """Create the schema and its tables, load sample rows, and tag everything. Safe to re-run."""
    path = f"{unit.slug}.{sub.slug}"
    schema = f"`{catalog_name(unit)}`.`{sub.slug}`"
    sql.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
    sql.execute(
        f"ALTER SCHEMA {schema} SET TAGS ({tag_clause({ACCESS_TAG: path, REVIEW_TAG: REVIEW_VALUE})})"
    )
    for table in sub.tables:
        spec = table_spec(unit, sub, table)
        fqn = f"{schema}.`{spec.name}`"
        sql.execute(f"CREATE TABLE IF NOT EXISTS {fqn} ({spec.columns_sql})")
        count_rows = sql.execute(f"SELECT COUNT(*) FROM {fqn}")
        if int((count_rows[0][0] if count_rows else 0) or 0) == 0:
            sql.execute(f"INSERT INTO {fqn} VALUES {spec.rows_sql}")
        sql.execute(f"ALTER TABLE {fqn} SET TAGS ({tag_clause(spec.table_tags)})")
        for column, tags in spec.column_tags.items():
            sql.execute(f"ALTER TABLE {fqn} ALTER COLUMN `{column}` SET TAGS ({tag_clause(tags)})")


def access_path_values(model: list[BusinessUnit]) -> list[str]:
    values = [u.slug for u in model]
    values += [f"{u.slug}.{s.slug}" for u in model for s in u.subdomains]
    values += [all_types_path(u.slug) for u in model]
    return sorted(set(values))


def sensitivity_values(model: list[BusinessUnit]) -> list[str]:
    values = {leaf for u in model for s in u.subdomains for leaf in s.sensitivity}
    values |= set(ALL_TYPES_SENSITIVITY_LEAVES)
    return sorted(values - NON_SENSITIVE)


def ensure_policies(profile: str, model: list[BusinessUnit]) -> None:
    print("Ensuring governed tag policies…")
    ensure_tag_policy(
        profile,
        ACCESS_TAG,
        "FEMA enterprise function model: unit or unit.subdomain (scope for grants and masks)",
        access_path_values(model),
    )
    ensure_tag_policy(
        profile,
        SENSITIVITY_TAG,
        "Sensitivity class (PII) or class.leaf (PII.Name); required path = access_path.sensitivity",
        sensitivity_values(model),
    )
    # row_filter is a governed tag: every unit.state used on a state column must be allowed.
    ensure_tag_policy(
        profile,
        ROW_FILTER_TAG,
        "Row filter dimension (unit.state for the enterprise function model)",
        [f"{u.slug}.state" for u in model],
    )
    ensure_tag_policy(
        profile, REVIEW_TAG, "Data governance status for data-access eligibility", [REVIEW_VALUE]
    )
    ensure_tag_policy(profile, ENROLLMENT_TAG, "Catalog enrollment for app data-access control", ["true"])


def print_plan(model: list[BusinessUnit]) -> None:
    tables = 0
    for unit in model:
        print(f"{catalog_name(unit)}  (access_path={unit.slug})")
        for sub in unit.subdomains:
            tables += len(sub.tables)
            sens = ", ".join(sub.sensitivity) or "none"
            path = f"{unit.slug}.{sub.slug}"
            print(f"  {sub.slug}  (access_path={path}; sensitivity: {sens}; tables: {len(sub.tables)})")
    subs = sum(len(u.subdomains) for u in model)
    print()
    print(f"{len(model)} catalogs, {subs} schemas, {tables} tables, {tables * ROWS_PER_TABLE} rows")


def seed(profile: str, warehouse_id: str, model: list[BusinessUnit], workers: int) -> None:
    subs = [(u, s) for u in model for s in u.subdomains]
    table_count = sum(len(s.tables) for _, s in subs)
    print(
        f"Seeding {len(model)} catalogs, {len(subs)} schemas, {table_count} tables (prefix {CATALOG_PREFIX})"
    )
    ensure_policies(profile, model)
    ensure_all_types_policies(profile)

    sql = DatabricksSql(profile, warehouse_id)
    print("Creating catalogs…")
    for unit in model:
        create_catalog(sql, unit)
        print(f"  {catalog_name(unit)}")

    print(f"Creating all-data-types table in each catalog ({ALL_TYPES_SCHEMA}.{ALL_TYPES_TABLE})…")
    for unit in model:
        build_all_types(sql, catalog_name(unit), unit.slug)
        print(f"  {catalog_name(unit)}.{ALL_TYPES_SCHEMA}.{ALL_TYPES_TABLE}")

    print(f"Creating schemas and tables ({workers} workers)…")
    failures: list[str] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(build_subdomain, sql, u, s): (u, s) for u, s in subs}
        for done, future in enumerate(as_completed(futures), start=1):
            unit, sub = futures[future]
            label = f"{catalog_name(unit)}.{sub.slug}"
            try:
                future.result()
                print(f"  [{done}/{len(subs)}] {label}")
            except Exception as exc:  # noqa: BLE001
                failures.append(f"{label}: {exc}")
                print(f"  [{done}/{len(subs)}] {label} FAILED")
    if failures:
        raise RuntimeError(f"{len(failures)} subdomain(s) failed:\n" + "\n".join(failures[:10]))

    print()
    print("Done.")
    print(f"  catalogs: {len(model)}")
    print(f"  schemas: {len(subs)}")
    print(f"  tables: {table_count}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--profile", help="Databricks CLI profile (required unless --dry-run)")
    parser.add_argument("--warehouse-id", help="SQL warehouse id (required unless --dry-run)")
    parser.add_argument(
        "--unit",
        action="append",
        help="Limit to one business unit slug, e.g. workforce_and_hr (repeat for several). Default: all 12.",
    )
    parser.add_argument("--workers", type=int, default=6, help="Parallel schema builders (default 6)")
    parser.add_argument("--dry-run", action="store_true", help="Print the plan and exit without changes")
    args = parser.parse_args()

    try:
        model = build_model(args.unit)
    except ValueError as exc:
        parser.error(str(exc))

    if args.dry_run:
        print_plan(model)
        return 0
    if not args.profile or not args.warehouse_id:
        parser.error("--profile and --warehouse-id are required unless --dry-run is set")
    try:
        seed(args.profile, args.warehouse_id, model, args.workers)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
