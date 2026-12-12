#!/usr/bin/env python3
"""Seed FEMA Program-Based Unity Catalogs, Schemas, Dummy Tables, and Governed Tags.

Creates 16 FEMA program catalogs (named prog_<program>) (9 mission/public programs + 7 internal enterprise &
mission-support / shared reference catalogs), their suggested schemas, and realistic
dummy tables with the same governed tag taxonomy used by the Data Governance App:
  - Catalog gate:  data_access_controlled = 'true'
  - Access path:   domain, business_unit, source_system, dataset
  - Governance:    access_level ('enterprise' | 'restricted'), data_governance_status = 'ready'
  - Sensitivity:   information_type, data_element (NO legacy 'sensitivity' tag)
  - Masking & RLS: data_type, mask_rule, row_filter ('<domain>.state')

Usage:
  .venv/bin/python scripts/seed_program_catalogs.py --profile govapp-sbx-sp --warehouse-id 93f834d36e9c7fdb
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any

from databricks.sdk import WorkspaceClient
from databricks.sdk.config import Config
from databricks.sdk.service.tags import TagPolicy, Value


@dataclass(frozen=True)
class ColSpec:
    name: str
    sql_type: str
    info_type: str | None = None
    data_element: str | None = None
    mask_rule: str | None = None
    is_state_rf: bool = False


@dataclass(frozen=True)
class TableSpec:
    catalog: str
    schema: str
    table: str
    domain: str
    business_unit: str
    source_system: str
    access_level: str  # "enterprise" | "restricted"
    description: str
    columns: list[ColSpec]
    rows: list[tuple[Any, ...]] = field(default_factory=list)


@dataclass(frozen=True)
class ProgramCatalogSpec:
    catalog: str
    comment: str
    domain: str
    business_unit: str
    default_source_system: str
    schemas: list[str]
    default_enterprise: bool = False


PROGRAMS: list[ProgramCatalogSpec] = [
    # ---- Mission & Public Programs (9) ----
    ProgramCatalogSpec(
        catalog="prog_individual_assistance",
        comment="ORR Recovery Directorate — Individual Assistance survivor registrations, inspections, payments, and mass care.",
        domain="finance",
        business_unit="ia",
        default_source_system="individual_assistance",
        schemas=[
            "survivor_registrations",
            "housing_inspections",
            "ia_payments",
            "mass_care",
            "recovery_centers",
            "recoupment",
            "customer_surveys",
        ],
    ),
    ProgramCatalogSpec(
        catalog="prog_public_assistance",
        comment="ORR Recovery Directorate — Public Assistance applicants, project worksheets, obligations, and damage assessments.",
        domain="finance",
        business_unit="pa",
        default_source_system="grants_manager",
        schemas=[
            "pa_applicants",
            "project_worksheets",
            "pa_obligations",
            "preliminary_damage",
            "debris_and_reimbursement",
        ],
    ),
    ProgramCatalogSpec(
        catalog="prog_response_operations",
        comment="ORR Response & Field Operations — Disaster declarations, operations centers, mission assignments, and situational awareness.",
        domain="incidents",
        business_unit="orr",
        default_source_system="webeoc",
        schemas=[
            "declarations",
            "operations_centers",
            "mission_assignments",
            "resource_requests",
            "incident_planning",
            "weather_and_outages",
            "critical_infrastructure",
            "alerts",
        ],
    ),
    ProgramCatalogSpec(
        catalog="prog_logistics",
        comment="ORR Logistics Management Directorate — Property accountability (LIMS), supply chain (LSCMS), commodities, and housing units.",
        domain="assets",
        business_unit="logistics",
        default_source_system="lims",
        schemas=[
            "property_accountability",
            "commodities",
            "housing_units",
            "distribution_centers",
            "supply_chain",
        ],
    ),
    ProgramCatalogSpec(
        catalog="prog_hazard_mitigation",
        comment="Resilience FIMA — Hazard mitigation grants, NFIP policies and claims, flood mapping, and risk analytics.",
        domain="threats_and_hazards",
        business_unit="fima",
        default_source_system="pivot",
        schemas=[
            "mitigation_grants",
            "nfip_policies",
            "nfip_claims",
            "nfip_communities",
            "flood_mapping",
            "risk_index",
            "resilience_analytics",
        ],
    ),
    ProgramCatalogSpec(
        catalog="prog_grants_management",
        comment="Resilience Grant Programs Directorate — Non-disaster preparedness grants, fire grants, and FEMA GO reviews.",
        domain="finance",
        business_unit="gpd",
        default_source_system="femago",
        schemas=[
            "non_disaster_grants",
            "grant_recipients",
            "subgrant_reviews",
            "fire_grants",
            "program_evaluations",
        ],
    ),
    ProgramCatalogSpec(
        catalog="prog_national_preparedness",
        comment="Resilience National Preparedness & Continuity Programs — Preparedness planning, training, exercises, and continuity.",
        domain="training_and_exercises",
        business_unit="nted",
        default_source_system="nted",
        schemas=[
            "preparedness_planning",
            "training_and_courses",
            "exercises",
            "qualifications",
            "continuity_programs",
            "state_territorial",
            "tribal_nations",
        ],
    ),
    ProgramCatalogSpec(
        catalog="prog_environmental_historic_preservation",
        comment="Resilience OEHP — Environmental and historic preservation compliance reviews (ARTEMIS).",
        domain="authorities",
        business_unit="ehp",
        default_source_system="artemis",
        schemas=[
            "ehp_reviews",
            "compliance_records",
            "historic_sites",
            "environmental_assessments",
        ],
    ),
    ProgramCatalogSpec(
        catalog="prog_fire_administration",
        comment="U.S. Fire Administration (USFA) — National fire incident reporting (NFIRS/NERIS), fire departments, and analytics.",
        domain="incidents",
        business_unit="usfa",
        default_source_system="nfirs",
        schemas=[
            "fire_incident_reporting",
            "fire_departments",
            "national_fire_analytics",
            "fire_prevention",
        ],
    ),
    # ---- Internal Enterprise & Mission Support (7) ----
    ProgramCatalogSpec(
        catalog="prog_finance",
        comment="Office of the Chief Financial Officer (OCFO) — Budget, Disaster Relief Fund, ledger, and payroll (IFMIS).",
        domain="finance",
        business_unit="ocfo",
        default_source_system="ifmis",
        schemas=[
            "budget",
            "disaster_relief_fund",
            "accounting_ledger",
            "payroll",
            "financial_reporting",
        ],
    ),
    ProgramCatalogSpec(
        catalog="prog_human_capital",
        comment="Mission Support OCHCO — Employees, reservists, job applicants, workforce readiness, and deployments (DTS).",
        domain="people",
        business_unit="ochco",
        default_source_system="dts",
        schemas=[
            "employees",
            "reservists",
            "job_applicants",
            "workforce_readiness",
            "deployments",
        ],
    ),
    ProgramCatalogSpec(
        catalog="prog_procurement_and_acquisitions",
        comment="Mission Support OCPO — Contracts, vendors, purchase orders, and contractor performance.",
        domain="finance",
        business_unit="ocpo",
        default_source_system="prism",
        schemas=[
            "contracts",
            "vendors",
            "purchase_orders",
            "contractor_performance",
        ],
    ),
    ProgramCatalogSpec(
        catalog="prog_information_technology",
        comment="Mission Support OCIO — Enterprise applications, data platform telemetry, identity/access, and audit logs.",
        domain="information_technology",
        business_unit="cio",
        default_source_system="servicenow",
        schemas=[
            "applications",
            "data_platform",
            "identity_access",
            "audit_logs",
            "cybersecurity",
        ],
    ),
    ProgramCatalogSpec(
        catalog="prog_administrative_and_facilities",
        comment="Mission Support OCAO & OCSO — Real property, FEMA offices, records management, physical security, and policy.",
        domain="assets",
        business_unit="ocao",
        default_source_system="facilities",
        schemas=[
            "real_property",
            "fema_offices",
            "records_management",
            "physical_security",
            "policy",
        ],
    ),
    ProgramCatalogSpec(
        catalog="prog_external_affairs",
        comment="Office of the Administrator — External Affairs, contact center, field outreach, data sharing, and performance.",
        domain="communications",
        business_unit="external",
        default_source_system="oppa",
        schemas=[
            "contact_center",
            "field_outreach",
            "data_sharing",
            "performance",
        ],
    ),
    ProgramCatalogSpec(
        catalog="prog_reference_data",
        comment="Enterprise Shared Reference & Geospatial — Census demographics, jurisdictions, GIS boundaries, and hazard codes.",
        domain="organizations",
        business_unit="external",
        default_source_system="openfema",
        schemas=[
            "demographics_and_census",
            "jurisdictions",
            "geospatial_boundaries",
            "hazard_codes",
        ],
        default_enterprise=True,
    ),
]


# Custom rich tables for marquee schemas across programs; remaining schemas get a
# standardized realistic table so every schema in all 16 catalogs has governed sample data.
RICH_TABLES: dict[tuple[str, str], TableSpec] = {
    ("prog_individual_assistance", "survivor_registrations"): TableSpec(
        catalog="prog_individual_assistance",
        schema="survivor_registrations",
        table="registrations",
        domain="people",
        business_unit="ia",
        source_system="individual_assistance",
        access_level="restricted",
        description="Individual Assistance disaster survivor registrations with PII masking and state row filter.",
        columns=[
            ColSpec("registration_id", "STRING"),
            ColSpec("disaster_number", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("applicant_name", "STRING", info_type="pii", data_element="name", mask_rule="full"),
            ColSpec("applicant_email", "STRING", info_type="pii", data_element="email", mask_rule="email"),
            ColSpec("applicant_phone", "STRING", info_type="pii", data_element="phone", mask_rule="phone"),
            ColSpec("applicant_ssn", "STRING", info_type="spii", data_element="ssn", mask_rule="keep_last_4"),
            ColSpec("eligibility_status", "STRING"),
        ],
        rows=[
            ("IA-REG-1001", "DR-4828", "FL", "Maria Gonzalez", "m.gonzalez@example.org", "305-555-0142", "123-45-6789", "ELIGIBLE"),
            ("IA-REG-1002", "DR-4827", "NC", "James Carter", "j.carter@example.org", "828-555-0198", "987-65-4321", "PENDING"),
            ("IA-REG-1003", "DR-4798", "TX", "Priya Patel", "p.patel@example.org", "713-555-0114", "555-12-3456", "ELIGIBLE"),
            ("IA-REG-1004", "DR-4810", "CA", "David Kim", "d.kim@example.org", "415-555-0177", "444-33-2211", "INELIGIBLE"),
        ],
    ),
    ("prog_individual_assistance", "ia_payments"): TableSpec(
        catalog="prog_individual_assistance",
        schema="ia_payments",
        table="disbursements",
        domain="finance",
        business_unit="ia",
        source_system="individual_assistance",
        access_level="restricted",
        description="Individual Assistance EFT grant disbursements with bank account masking.",
        columns=[
            ColSpec("payment_id", "STRING"),
            ColSpec("disaster_number", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("recipient_name", "STRING", info_type="pii", data_element="name", mask_rule="full"),
            ColSpec("bank_account", "STRING", info_type="fin", data_element="bank_acct", mask_rule="keep_last_4"),
            ColSpec("amount_usd", "DOUBLE"),
        ],
        rows=[
            ("PMT-9001", "DR-4828", "FL", "Maria Gonzalez", "881200449312", 4250.00),
            ("PMT-9002", "DR-4827", "NC", "James Carter", "774100998210", 3100.00),
            ("PMT-9003", "DR-4798", "TX", "Priya Patel", "663900112455", 5800.00),
        ],
    ),
    ("prog_response_operations", "declarations"): TableSpec(
        catalog="prog_response_operations",
        schema="declarations",
        table="disaster_declarations",
        domain="incidents",
        business_unit="orr",
        source_system="openfema",
        access_level="enterprise",
        description="Enterprise presidential disaster declarations published via OpenFEMA.",
        columns=[
            ColSpec("disaster_number", "STRING"),
            ColSpec("state", "STRING"),
            ColSpec("incident_type", "STRING"),
            ColSpec("declaration_title", "STRING"),
            ColSpec("fy_declared", "INT"),
        ],
        rows=[
            ("DR-4828", "FL", "Hurricane", "HURRICANE MILTON", 2025),
            ("DR-4827", "NC", "Hurricane", "HURRICANE HELENE", 2024),
            ("DR-4798", "TX", "Hurricane", "HURRICANE BERYL", 2024),
            ("DR-4810", "CA", "Wildfire", "PACIFIC PALISADES FIRE", 2025),
        ],
    ),
    ("prog_logistics", "property_accountability"): TableSpec(
        catalog="prog_logistics",
        schema="property_accountability",
        table="lims_assets",
        domain="assets",
        business_unit="logistics",
        source_system="lims",
        access_level="restricted",
        description="LIMS personal property and deployable equipment accountability records.",
        columns=[
            ColSpec("asset_tag", "STRING"),
            ColSpec("asset_category", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("custodian_name", "STRING", info_type="pii", data_element="name", mask_rule="full"),
            ColSpec("acquisition_cost_usd", "DOUBLE"),
            ColSpec("status", "STRING"),
        ],
        rows=[
            ("LIMS-4401", "Mobile Command Vehicle", "FL", "R. Thompson", 485000.0, "DEPLOYED"),
            ("LIMS-4402", "Satellite Comm Kit", "NC", "L. Vance", 24500.0, "DEPLOYED"),
            ("LIMS-4403", "Emergency Generator 150kW", "TX", "M. Brooks", 78000.0, "IN_STORAGE"),
        ],
    ),
    ("prog_fire_administration", "fire_incident_reporting"): TableSpec(
        catalog="prog_fire_administration",
        schema="fire_incident_reporting",
        table="nfirs_incidents",
        domain="incidents",
        business_unit="usfa",
        source_system="nfirs",
        access_level="enterprise",
        description="USFA National Fire Incident Reporting System (NFIRS / NERIS) incident records.",
        columns=[
            ColSpec("incident_id", "STRING"),
            ColSpec("fdid", "STRING"),
            ColSpec("state", "STRING"),
            ColSpec("incident_type_code", "STRING"),
            ColSpec("property_loss_usd", "DOUBLE"),
        ],
        rows=[
            ("NFIRS-2025-001", "FL013", "FL", "111-Building Fire", 145000.0),
            ("NFIRS-2025-002", "CA037", "CA", "141-Wildland Fire", 890000.0),
            ("NFIRS-2025-003", "TX201", "TX", "321-EMS Call", 0.0),
        ],
    ),
    ("prog_grants_management", "subgrant_reviews"): TableSpec(
        catalog="prog_grants_management",
        schema="subgrant_reviews",
        table="subgrant_closeout_review_obj",
        domain="finance",
        business_unit="gpd",
        source_system="femago",
        access_level="restricted",
        description="FEMA GO subgrant closeout review panel records.",
        columns=[
            ColSpec("review_id", "STRING"),
            ColSpec("grant_program", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("reviewer_email", "STRING", info_type="pii", data_element="email", mask_rule="email"),
            ColSpec("award_amount_usd", "DOUBLE"),
            ColSpec("closeout_status", "STRING"),
        ],
        rows=[
            ("FGO-701", "AFG", "FL", "gpd.reviewer1@fema.dhs.gov", 420000.0, "APPROVED"),
            ("FGO-702", "SAFER", "NC", "gpd.reviewer2@fema.dhs.gov", 875000.0, "IN_REVIEW"),
            ("FGO-703", "SHSP", "TX", "gpd.reviewer3@fema.dhs.gov", 1250000.0, "APPROVED"),
        ],
    ),
    ("prog_finance", "disaster_relief_fund"): TableSpec(
        catalog="prog_finance",
        schema="disaster_relief_fund",
        table="drf_obligations_summary",
        domain="finance",
        business_unit="ocfo",
        source_system="ifmis",
        access_level="enterprise",
        description="Enterprise monthly Disaster Relief Fund obligations summary by fiscal year and fund.",
        columns=[
            ColSpec("fiscal_year", "INT"),
            ColSpec("fund_code", "STRING"),
            ColSpec("total_obligated_usd", "DOUBLE"),
            ColSpec("unobligated_balance_usd", "DOUBLE"),
        ],
        rows=[
            (2026, "DRF-MAJ", 12400000000.0, 6500000000.0),
            (2026, "DRF-BASE", 3100000000.0, 17300000000.0),
            (2025, "DRF-MAJ", 19800000000.0, 1100000000.0),
        ],
    ),
    ("prog_human_capital", "employees"): TableSpec(
        catalog="prog_human_capital",
        schema="employees",
        table="workforce_roster",
        domain="people",
        business_unit="ochco",
        source_system="dts",
        access_level="restricted",
        description="FEMA internal workforce roster with PII masking and state row filter.",
        columns=[
            ColSpec("employee_id", "STRING"),
            ColSpec("cadre", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("employee_name", "STRING", info_type="pii", data_element="name", mask_rule="full"),
            ColSpec("work_email", "STRING", info_type="pii", data_element="email", mask_rule="email"),
            ColSpec("employment_type", "STRING"),
        ],
        rows=[
            ("EMP-101", "Individual Assistance", "FL", "Alex Rivera", "a.rivera@fema.dhs.gov", "PFT"),
            ("EMP-102", "Logistics", "NC", "Jordan Blake", "j.blake@fema.dhs.gov", "RESERVIST"),
            ("EMP-103", "Public Assistance", "TX", "Taylor Chen", "t.chen@fema.dhs.gov", "CORE"),
        ],
    ),
    ("prog_procurement_and_acquisitions", "vendors"): TableSpec(
        catalog="prog_procurement_and_acquisitions",
        schema="vendors",
        table="vendor_master",
        domain="organizations",
        business_unit="ocpo",
        source_system="prism",
        access_level="restricted",
        description="FEMA acquisition vendor master with EFT bank account masking.",
        columns=[
            ColSpec("vendor_id", "STRING"),
            ColSpec("vendor_name", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("eft_account", "STRING", info_type="fin", data_element="bank_acct", mask_rule="keep_last_4"),
            ColSpec("active_flag", "STRING"),
        ],
        rows=[
            ("VND-001", "Gulf Coast Debris Services LLC", "FL", "881200449312", "Y"),
            ("VND-002", "Appalachian Logistics Corp", "NC", "774100998210", "Y"),
            ("VND-003", "Lone Star Mobile Housing Inc", "TX", "663900112455", "Y"),
        ],
    ),
    ("prog_reference_data", "jurisdictions"): TableSpec(
        catalog="prog_reference_data",
        schema="jurisdictions",
        table="fips_counties",
        domain="organizations",
        business_unit="external",
        source_system="openfema",
        access_level="enterprise",
        description="Enterprise shared FIPS state and county reference lookup table.",
        columns=[
            ColSpec("fips_code", "STRING"),
            ColSpec("state", "STRING"),
            ColSpec("county_name", "STRING"),
            ColSpec("fema_region", "INT"),
        ],
        rows=[
            ("12057", "FL", "Hillsborough County", 4),
            ("37021", "NC", "Buncombe County", 4),
            ("48201", "TX", "Harris County", 6),
            ("06037", "CA", "Los Angeles County", 9),
        ],
    ),
}


def _default_table_for(prog: ProgramCatalogSpec, schema: str) -> TableSpec:
    al = "enterprise" if prog.default_enterprise else "restricted"
    if al == "enterprise":
        cols = [
            ColSpec("record_id", "STRING"),
            ColSpec("state", "STRING"),
            ColSpec("category", "STRING"),
            ColSpec("metric_value", "DOUBLE"),
            ColSpec("as_of_year", "INT"),
        ]
        rows = [
            (f"{schema[:4].upper()}-001", "FL", "Standard", 1250.0, 2026),
            (f"{schema[:4].upper()}-002", "NC", "Standard", 980.0, 2026),
            (f"{schema[:4].upper()}-003", "TX", "Priority", 2140.0, 2026),
        ]
    else:
        cols = [
            ColSpec("record_id", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("contact_name", "STRING", info_type="pii", data_element="name", mask_rule="full"),
            ColSpec("contact_email", "STRING", info_type="pii", data_element="email", mask_rule="email"),
            ColSpec("status", "STRING"),
        ]
        rows = [
            (f"{schema[:4].upper()}-001", "FL", "Morgan Ellis", "m.ellis@example.org", "ACTIVE"),
            (f"{schema[:4].upper()}-002", "NC", "Casey Jordan", "c.jordan@example.org", "ACTIVE"),
            (f"{schema[:4].upper()}-003", "TX", "Riley Quinn", "r.quinn@example.org", "CLOSED"),
        ]
    return TableSpec(
        catalog=prog.catalog,
        schema=schema,
        table="records",
        domain=prog.domain,
        business_unit=prog.business_unit,
        source_system=prog.default_source_system,
        access_level=al,
        description=f"Governed {prog.catalog.replace('_', ' ')} — {schema.replace('_', ' ')} records.",
        columns=cols,
        rows=rows,
    )


def _exec(w: WorkspaceClient, wh: str, sql: str) -> None:
    res = w.statement_execution.execute_statement(
        warehouse_id=wh, statement=sql, wait_timeout="50s"
    )
    if res.status and res.status.error:
        raise RuntimeError(f"SQL failed: {res.status.error.message}\n  SQL: {sql[:240]}")


def _merge_tag_policy(w: WorkspaceClient, tag_key: str, add_values: list[str], description: str) -> None:
    existing_vals: set[str] = set()
    exists = False
    try:
        cur = w.tag_policies.get_tag_policy(tag_key=tag_key)
        exists = True
        existing_vals = {v.name for v in (cur.values or []) if v.name}
    except Exception:
        exists = False

    merged = sorted(existing_vals | set(add_values))
    policy = TagPolicy(
        tag_key=tag_key,
        description=description,
        values=[Value(name=v) for v in merged],
    )
    if exists:
        if set(merged) != existing_vals:
            w.tag_policies.update_tag_policy(
                tag_key=tag_key, tag_policy=policy, update_mask="description,values"
            )
            print(f"  Updated governed tag '{tag_key}': {len(existing_vals)} -> {len(merged)} values")
        else:
            print(f"  Governed tag '{tag_key}' already has all {len(merged)} values")
    else:
        w.tag_policies.create_tag_policy(tag_policy=policy)
        print(f"  Created governed tag '{tag_key}': {len(merged)} values")


def _sql_literal(v: Any) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, (int, float)):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


def _materialize_table(w: WorkspaceClient, wh: str, spec: TableSpec) -> None:
    full = f"`{spec.catalog}`.`{spec.schema}`.`{spec.table}`"
    col_defs = ", ".join(f"`{c.name}` {c.sql_type}" for c in spec.columns)
    desc = spec.description.replace("'", "''")
    _exec(w, wh, f"CREATE OR REPLACE TABLE {full} ({col_defs}) COMMENT '{desc}'")

    if spec.rows:
        values_sql = ", ".join(
            "(" + ", ".join(_sql_literal(v) for v in row) + ")" for row in spec.rows
        )
        _exec(w, wh, f"INSERT INTO {full} VALUES {values_sql}")

    table_tags = {
        "domain": spec.domain,
        "business_unit": spec.business_unit,
        "source_system": spec.source_system,
        "dataset": spec.schema,
        "access_level": spec.access_level,
        "data_governance_status": "ready",
    }
    tag_pairs = ", ".join(f"'{k}' = '{v}'" for k, v in table_tags.items())
    _exec(w, wh, f"ALTER TABLE {full} SET TAGS ({tag_pairs})")

    for col in spec.columns:
        col_tags: dict[str, str] = {}
        if col.info_type and col.data_element:
            col_tags["domain"] = spec.domain
            col_tags["business_unit"] = spec.business_unit
            col_tags["source_system"] = spec.source_system
            col_tags["dataset"] = spec.schema
            col_tags["information_type"] = col.info_type
            col_tags["data_element"] = col.data_element
            col_tags["data_type"] = col.sql_type.lower()
            if col.mask_rule:
                col_tags["mask_rule"] = col.mask_rule
        if col.is_state_rf and spec.access_level == "restricted":
            col_tags["row_filter"] = f"{spec.domain}.state"
        if col_tags:
            cpairs = ", ".join(f"'{k}' = '{v}'" for k, v in col_tags.items())
            _exec(w, wh, f"ALTER TABLE {full} ALTER COLUMN `{col.name}` SET TAGS ({cpairs})")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed FEMA program-based Unity Catalogs and dummy data")
    parser.add_argument("--profile", default="govapp-sbx-sp", help="Databricks CLI profile")
    parser.add_argument("--warehouse-id", default="93f834d36e9c7fdb", help="SQL warehouse ID")
    args = parser.parse_args()

    w = WorkspaceClient(config=Config(profile=args.profile, retry_timeout_seconds=60))
    wh = args.warehouse_id

    tables: list[TableSpec] = []
    for prog in PROGRAMS:
        for sch in prog.schemas:
            tables.append(RICH_TABLES.get((prog.catalog, sch), _default_table_for(prog, sch)))

    print(f"Seeding {len(PROGRAMS)} FEMA program catalogs, {len(tables)} schemas & tables...")

    # Step 1: Merge any new tag values into existing governed tag policies (never dropping existing values)
    print("\n==> Step 1: Updating governed tag policies")
    _merge_tag_policy(w, "domain", sorted({t.domain for t in tables}), "FEMA top-level business domain")
    _merge_tag_policy(w, "business_unit", sorted({t.business_unit for t in tables}), "FEMA business unit / directorate")
    _merge_tag_policy(w, "source_system", sorted({t.source_system for t in tables}), "FEMA source system identifier")
    _merge_tag_policy(w, "dataset", sorted({t.schema for t in tables}), "Logical dataset / program schema")
    _merge_tag_policy(
        w,
        "information_type",
        sorted({c.info_type for t in tables for c in t.columns if c.info_type}),
        "Sensitivity information type",
    )
    _merge_tag_policy(
        w,
        "data_element",
        sorted({c.data_element for t in tables for c in t.columns if c.data_element}),
        "Sensitivity data element",
    )
    _merge_tag_policy(w, "access_level", ["enterprise", "restricted"], "Enterprise vs restricted access level")

    # Step 2: Create all 16 program catalogs & enroll them with data_access_controlled = 'true'
    print("\n==> Step 2: Creating & enrolling 16 program catalogs")
    for prog in PROGRAMS:
        comment = prog.comment.replace("'", "''")
        _exec(w, wh, f"CREATE CATALOG IF NOT EXISTS `{prog.catalog}` COMMENT '{comment}'")
        _exec(
            w,
            wh,
            f"ALTER CATALOG `{prog.catalog}` SET TAGS ("
            f"'data_access_controlled' = 'true', 'domain' = '{prog.domain}', 'business_unit' = '{prog.business_unit}')",
        )
        _exec(w, wh, f"DROP SCHEMA IF EXISTS `{prog.catalog}`.`default` CASCADE")
        print(f"  Ready catalog: {prog.catalog} ({len(prog.schemas)} schemas)")

    # Step 3: Create all schemas in parallel
    print("\n==> Step 3: Creating schemas & schema tags")
    schema_tasks = [(prog, sch) for prog in PROGRAMS for sch in prog.schemas]

    def _create_schema(prog: ProgramCatalogSpec, sch: str) -> None:
        _exec(w, wh, f"CREATE SCHEMA IF NOT EXISTS `{prog.catalog}`.`{sch}`")
        _exec(
            w,
            wh,
            f"ALTER SCHEMA `{prog.catalog}`.`{sch}` SET TAGS ("
            f"'domain' = '{prog.domain}', 'business_unit' = '{prog.business_unit}', 'dataset' = '{sch}')",
        )

    with ThreadPoolExecutor(max_workers=12) as ex:
        futs = {ex.submit(_create_schema, p, s): f"{p.catalog}.{s}" for p, s in schema_tasks}
        for fut in as_completed(futs):
            fut.result()
    print(f"  Created/tagged {len(schema_tasks)}/{len(schema_tasks)} schemas.")

    # Step 4: Materialize & tag all tables in parallel
    print("\n==> Step 4: Materializing & tagging dummy tables")
    done = 0
    errors: list[tuple[str, Exception]] = []
    with ThreadPoolExecutor(max_workers=12) as ex:
        futs = {ex.submit(_materialize_table, w, wh, spec): f"{spec.catalog}.{spec.schema}.{spec.table}" for spec in tables}
        for fut in as_completed(futs):
            lbl = futs[fut]
            try:
                fut.result()
                done += 1
            except Exception as exc:
                errors.append((lbl, exc))
                print(f"  ERROR {lbl}: {exc}")

    print(f"\nCompleted {done}/{len(tables)} tables across {len(PROGRAMS)} program catalogs (errors={len(errors)}).")
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
