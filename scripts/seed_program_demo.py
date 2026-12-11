#!/usr/bin/env python3
"""Seed the demo from the FEMA program model (Option 1 in docs/fema-data-model-options.html).

For each of the 12 FEMA program areas:

  * Catalog ``prog_<program>`` tagged ``access_path=<program>``, ``data_access_controlled=true``
  * Schema ``<subprogram>`` per subprogram, tagged ``access_path=<program>.<subprogram>``
  * One table per suggested table in the doc, with ten sample rows each.
    Sensitive columns carry the subprogram's sensitivity tags; ``state`` carries
    ``row_filter=<program>.state``.

Reuses the SQL runner, tag-policy helpers, and sample values from
``seed_data_governance_demo.py``. That script's ``dga_`` catalogs are not touched.

Usage:
  python scripts/seed_program_demo.py --dry-run
  python scripts/seed_program_demo.py --profile <profile> --warehouse-id <id>
  python scripts/seed_program_demo.py --profile <profile> --warehouse-id <id> --program individual_assistance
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

CATALOG_PREFIX = "prog_"
SENSITIVITY_TAG = "sensitivity"
ROW_FILTER_TAG = "row_filter"
ROWS_PER_TABLE = 10
NON_SENSITIVE = {"Public", "Aggregate"}

# Option 1 program model. Each entry: (program name, [(subprogram name, [sensitivity], [tables])]).
PROGRAMS: list[tuple[str, list[tuple[str, list[str], list[str]]]]] = [
    (
        "Individual Assistance",
        [
            (
                "Applicant registration",
                ["SPII.SSN", "PII.Address"],
                ["applicant_registrations", "applicant_household_members", "applicant_contacts"],
            ),
            (
                "Eligibility and appeals",
                ["PII", "SPII"],
                ["eligibility_decisions", "program_appeals", "dob_checks"],
            ),
            ("Inspections", ["PII.Address"], ["ia_inspections", "inspection_findings"]),
            (
                "Payments and recoupment",
                ["FIN.BankAcct"],
                ["ia_payment_transactions", "ia_payment_batches", "disbursements", "recoupment_cases"],
            ),
            ("Direct housing", ["PII.Address"], ["direct_housing_units", "direct_housing_occupancy"]),
            ("Case management", ["PHI.Medical", "PII"], ["ia_case_management", "case_notes"]),
            ("Program metrics", ["Aggregate"], ["ia_metrics"]),
        ],
    ),
    (
        "Public Assistance",
        [
            ("Applicants and agreements", ["BUS"], ["pa_applicants", "applicant_agreements"]),
            (
                "Projects and scope",
                ["BUS"],
                ["project_worksheets", "damage_inventories", "cost_estimates", "pa_reviews"],
            ),
            (
                "Funding and payments",
                ["FIN.Award"],
                ["project_obligations", "project_payments", "pa_insurance"],
            ),
            ("Contract oversight", ["BUS.Procurement"], ["pa_contract_oversight"]),
            ("Appeals, closeout and performance", ["BUS"], ["pa_appeals", "pa_closeout", "pa_metrics"]),
        ],
    ),
    (
        "Hazard Mitigation Assistance",
        [
            (
                "Applications and analysis",
                ["BUS"],
                ["mitigation_applications", "benefit_cost_analyses", "mitigation_plans"],
            ),
            (
                "Awards and funding",
                ["FIN.Award"],
                ["mitigation_awards", "hma_project_costs", "subrecipient_reports"],
            ),
            (
                "Property projects",
                ["PII.Address"],
                ["property_acquisitions", "elevation_projects", "retrofit_projects"],
            ),
            (
                "Monitoring and closeout",
                ["BUS"],
                ["grant_monitoring", "hma_closeout", "hma_policy_changes", "hma_metrics"],
            ),
        ],
    ),
    (
        "National Flood Insurance Program",
        [
            (
                "Policies and claims",
                ["PII", "FIN.Insurance"],
                ["nfip_policies", "policy_renewals", "premium_rating", "nfip_claims", "claims_adjustments"],
            ),
            (
                "Payments and financials",
                ["FIN.BankAcct", "FIN.Insurance"],
                ["claims_payments", "reinsurance_contracts", "nfip_financials"],
            ),
            ("Producers and carriers", ["BUS", "PII.Name"], ["wyo_carriers", "agent_records"]),
            ("Communities and flood maps", ["BUS"], ["nfip_communities", "flood_map_updates"]),
        ],
    ),
    (
        "Preparedness Grants",
        [
            ("Notices and applications", ["BUS"], ["grant_notices", "grant_applications"]),
            (
                "Awards and allocations",
                ["FIN.Award"],
                [
                    "grant_awards",
                    "subrecipient_allocations",
                    "sl_preparedness_awards",
                    "training_grants",
                    "equipment_grants",
                ],
            ),
            ("Drawdowns and reporting", ["FIN.Award"], ["drawdowns", "performance_reports"]),
            (
                "Monitoring and closeout",
                ["BUS"],
                ["grant_monitoring", "compliance_findings", "grant_closeout"],
            ),
        ],
    ),
    (
        "Disaster Finance and Obligations",
        [
            ("Funding and budget", ["BUS.Predecisional"], ["declaration_funding", "budget_allocations"]),
            (
                "Obligations and costs",
                ["FIN.Award"],
                ["obligations", "contract_obligations", "incident_costs"],
            ),
            (
                "Payments and reimbursements",
                ["FIN.BankAcct"],
                ["payment_requests", "reimbursements", "treasury_records"],
            ),
            ("Reconciliation and reporting", ["FIN"], ["fin_reconciliations", "fin_reports"]),
            ("Audit and improper payments", ["BUS"], ["spend_audits", "improper_payment_reviews"]),
        ],
    ),
    (
        "Logistics and Supply Chain",
        [
            (
                "Inventory and supply requests",
                ["BUS"],
                ["dc_inventory", "commodity_stock", "supply_requests", "housing_unit_inventory"],
            ),
            ("Sites and warehouses", ["SEC.Infrastructure"], ["warehouse_sites"]),
            ("Shipments and transport", ["BUS"], ["shipments", "transport_contracts"]),
            ("Fleet and equipment", ["BUS"], ["logistics_fleet", "mobile_assets", "maintenance_schedules"]),
            ("Vendors and performance", ["BUS.Procurement"], ["vendor_performance", "logistics_metrics"]),
        ],
    ),
    (
        "Response Operations and Deployment",
        [
            ("Teams and rosters", ["PII.Name"], ["imt_rosters", "deployment_rosters", "usar_teams"]),
            ("Readiness", ["BUS"], ["readiness_status", "response_equipment"]),
            (
                "Activations and missions",
                ["BUS"],
                [
                    "incident_activations",
                    "mission_assignments",
                    "joint_field_ops",
                    "field_office_status",
                    "incident_timelines",
                ],
            ),
            ("After-action and metrics", ["BUS"], ["response_aar_items", "response_metrics"]),
        ],
    ),
    (
        "Risk Analysis and Mapping",
        [
            (
                "Flood hazard maps",
                ["Public", "BUS"],
                [
                    "flood_hazard_maps",
                    "map_modernization",
                    "elevation_data",
                    "map_coverage",
                    "mapping_sources",
                ],
            ),
            (
                "Risk models",
                ["BUS.Predecisional"],
                ["risk_rating_models", "hazard_model_inputs", "model_validation"],
            ),
            (
                "Property risk and map changes",
                ["PII.Address"],
                ["property_risk_scores", "map_change_requests"],
            ),
            ("Risk products and metrics", ["Public", "Aggregate"], ["risk_products", "risk_metrics"]),
        ],
    ),
    (
        "Alerts and Public Engagement",
        [
            ("Alerts", ["PII.Geo"], ["alert_activations", "alert_recipients"]),
            ("Public information", ["Public"], ["public_releases", "web_content"]),
            (
                "Outreach and engagement",
                ["PII.Email", "PII.OnlineId"],
                [
                    "community_meetings",
                    "outreach_campaigns",
                    "social_engagement",
                    "subscriber_prefs",
                    "public_feedback",
                    "engagement_metrics",
                ],
            ),
            (
                "Accessibility and language access",
                ["PHI.Disability"],
                ["accessibility_requests", "translation_requests"],
            ),
        ],
    ),
    (
        "Training and Workforce Readiness",
        [
            (
                "Courses and schedules",
                ["Public", "BUS"],
                ["course_catalog", "continuing_education", "training_metrics"],
            ),
            (
                "Enrollment and completion",
                ["PII"],
                ["course_enrollments", "completion_records", "certificate_issuance"],
            ),
            (
                "Qualifications and credentials",
                ["PII.GovId"],
                ["position_qualifications", "credentials", "instructor_quals", "personnel_readiness"],
            ),
            ("Exercises and trainers", ["PII"], ["exercise_participation", "train_the_trainer_records"]),
        ],
    ),
    (
        "Partnerships and Tribal Relations",
        [
            ("Agreements", ["BUS"], ["state_agreements", "mou_register", "coordination_agreements"]),
            ("Tribal relations", ["BUS"], ["tribal_relations", "tribal_declarations"]),
            (
                "Contacts and engagement",
                ["PII.Name"],
                ["regional_contacts", "engagement_logs", "partner_meetings"],
            ),
            (
                "Commitments and performance",
                ["FIN.Award"],
                ["partner_commitments", "partner_capabilities", "partner_reviews", "partner_training"],
            ),
        ],
    ),
]


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


@dataclass(frozen=True)
class Program:
    slug: str
    name: str
    subprograms: tuple[Subprogram, ...]


@dataclass(frozen=True)
class Subprogram:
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


def build_model(program_filter: list[str] | None = None) -> list[Program]:
    model: list[Program] = []
    for prog_name, subs in PROGRAMS:
        prog_slug = slugify(prog_name)
        if program_filter and prog_slug not in program_filter:
            continue
        subprograms = tuple(
            Subprogram(slugify(name), name, tuple(sens), tuple(tables)) for name, sens, tables in subs
        )
        for sub in subprograms:
            if len(set(sub.tables)) != len(sub.tables):
                raise ValueError(f"duplicate table name in {prog_slug}.{sub.slug}")
        model.append(Program(prog_slug, prog_name, subprograms))
    if program_filter:
        unknown = set(program_filter) - {p.slug for p in model}
        if unknown:
            raise ValueError(f"unknown program(s): {sorted(unknown)}")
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


def table_spec(program: Program, sub: Subprogram, table: str) -> TableSpec:
    path = f"{program.slug}.{sub.slug}"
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
        column_tags["state"] = {"row_filter": f"{program.slug}.state"}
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


def catalog_name(program: Program) -> str:
    return f"{CATALOG_PREFIX}{program.slug}"


def create_catalog(sql: DatabricksSql, program: Program) -> None:
    cat = catalog_name(program)
    sql.execute(f"CREATE CATALOG IF NOT EXISTS `{cat}`")
    sql.execute(
        f"ALTER CATALOG `{cat}` SET TAGS ("
        + tag_clause({ACCESS_TAG: program.slug, REVIEW_TAG: REVIEW_VALUE, ENROLLMENT_TAG: "true"})
        + ")"
    )


def build_subprogram(sql: DatabricksSql, program: Program, sub: Subprogram) -> None:
    """Create the schema and its tables, load sample rows, and tag everything. Safe to re-run."""
    path = f"{program.slug}.{sub.slug}"
    schema = f"`{catalog_name(program)}`.`{sub.slug}`"
    sql.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
    sql.execute(
        f"ALTER SCHEMA {schema} SET TAGS ({tag_clause({ACCESS_TAG: path, REVIEW_TAG: REVIEW_VALUE})})"
    )
    for table in sub.tables:
        spec = table_spec(program, sub, table)
        fqn = f"{schema}.`{spec.name}`"
        sql.execute(f"CREATE TABLE IF NOT EXISTS {fqn} ({spec.columns_sql})")
        count_rows = sql.execute(f"SELECT COUNT(*) FROM {fqn}")
        if int((count_rows[0][0] if count_rows else 0) or 0) == 0:
            sql.execute(f"INSERT INTO {fqn} VALUES {spec.rows_sql}")
        sql.execute(f"ALTER TABLE {fqn} SET TAGS ({tag_clause(spec.table_tags)})")
        for column, tags in spec.column_tags.items():
            sql.execute(f"ALTER TABLE {fqn} ALTER COLUMN `{column}` SET TAGS ({tag_clause(tags)})")


def access_path_values(model: list[Program]) -> list[str]:
    values = [p.slug for p in model]
    values += [f"{p.slug}.{s.slug}" for p in model for s in p.subprograms]
    values += [all_types_path(p.slug) for p in model]
    return sorted(set(values))


def sensitivity_values(model: list[Program]) -> list[str]:
    values = {leaf for p in model for s in p.subprograms for leaf in s.sensitivity}
    values |= set(ALL_TYPES_SENSITIVITY_LEAVES)
    return sorted(values - NON_SENSITIVE)


def ensure_policies(profile: str, model: list[Program]) -> None:
    print("Ensuring governed tag policies…")
    ensure_tag_policy(
        profile,
        ACCESS_TAG,
        "FEMA program model: program or program.subprogram (scope for grants and masks)",
        access_path_values(model),
    )
    ensure_tag_policy(
        profile,
        SENSITIVITY_TAG,
        "Sensitivity class (PII) or class.leaf (PII.Name); required path = access_path.sensitivity",
        sensitivity_values(model),
    )
    # row_filter is a governed tag: every program.state used on a state column must be allowed.
    ensure_tag_policy(
        profile,
        ROW_FILTER_TAG,
        "Row filter dimension (program.state for the program model)",
        [f"{p.slug}.state" for p in model],
    )
    ensure_tag_policy(
        profile, REVIEW_TAG, "Data governance status for data-access eligibility", [REVIEW_VALUE]
    )
    ensure_tag_policy(profile, ENROLLMENT_TAG, "Catalog enrollment for app data-access control", ["true"])


def print_plan(model: list[Program]) -> None:
    tables = 0
    for program in model:
        print(f"{catalog_name(program)}  (access_path={program.slug})")
        for sub in program.subprograms:
            tables += len(sub.tables)
            sens = ", ".join(sub.sensitivity) or "none"
            path = f"{program.slug}.{sub.slug}"
            print(f"  {sub.slug}  (access_path={path}; sensitivity: {sens}; tables: {len(sub.tables)})")
    subs = sum(len(p.subprograms) for p in model)
    print()
    print(f"{len(model)} catalogs, {subs} schemas, {tables} tables, {tables * ROWS_PER_TABLE} rows")


def seed(profile: str, warehouse_id: str, model: list[Program], workers: int) -> None:
    subs = [(p, s) for p in model for s in p.subprograms]
    table_count = sum(len(s.tables) for _, s in subs)
    print(
        f"Seeding {len(model)} catalogs, {len(subs)} schemas, {table_count} tables (prefix {CATALOG_PREFIX})"
    )
    ensure_policies(profile, model)
    ensure_all_types_policies(profile)

    sql = DatabricksSql(profile, warehouse_id)
    print("Creating catalogs…")
    for program in model:
        create_catalog(sql, program)
        print(f"  {catalog_name(program)}")

    print(f"Creating all-data-types table in each catalog ({ALL_TYPES_SCHEMA}.{ALL_TYPES_TABLE})…")
    for program in model:
        build_all_types(sql, catalog_name(program), program.slug)
        print(f"  {catalog_name(program)}.{ALL_TYPES_SCHEMA}.{ALL_TYPES_TABLE}")

    print(f"Creating schemas and tables ({workers} workers)…")
    failures: list[str] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(build_subprogram, sql, p, s): (p, s) for p, s in subs}
        for done, future in enumerate(as_completed(futures), start=1):
            program, sub = futures[future]
            label = f"{catalog_name(program)}.{sub.slug}"
            try:
                future.result()
                print(f"  [{done}/{len(subs)}] {label}")
            except Exception as exc:  # noqa: BLE001
                failures.append(f"{label}: {exc}")
                print(f"  [{done}/{len(subs)}] {label} FAILED")
    if failures:
        raise RuntimeError(f"{len(failures)} subprogram(s) failed:\n" + "\n".join(failures[:10]))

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
        "--program",
        action="append",
        help="Limit to one program slug, e.g. individual_assistance (repeat for several). Default: all 12.",
    )
    parser.add_argument("--workers", type=int, default=6, help="Parallel schema builders (default 6)")
    parser.add_argument("--dry-run", action="store_true", help="Print the plan and exit without changes")
    args = parser.parse_args()

    try:
        model = build_model(args.program)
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
