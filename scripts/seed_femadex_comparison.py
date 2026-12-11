#!/usr/bin/env python3
"""Seed the FEMADex Source-System vs. Domain/Subdomain comparison environment.

Based on analysis of FEMADex_Tables.csv (59 catalogs, 18,889 objects):

1. Rationalizes the ``access_path`` governed tag policy to 12 domains / 59 data-backed
   subdomains (pruning 57 unused subdomains and adding 4 real FEMADex ones:
   ``authorities.environmental_historic_preservation``, ``incidents.fire_reporting``,
   ``organizations.demographics_and_census``, ``threats_and_hazards.weather_and_outages``).
2. Updates ``dga_<domain>`` catalogs to drop the pruned unused subdomain schemas and add
   the 4 new subdomain schemas.
3. Creates 8 pilot source-system catalogs (``src_<system>``) with ``ssz``, ``odp``, and
   ``data_products`` schemas:
     - ``src_individual_assistance``
     - ``src_femago``
     - ``src_dts``
     - ``src_ifmis``
     - ``src_openfema``
     - ``src_eaglei``
     - ``src_pivot``
     - ``src_artemis``
4. Enforces the ``ssz`` staging-only boundary: ``ssz`` tables are tagged with
   ``source_system`` and ``layer=ssz`` only — NO ``data_governance_status=ready`` and NO
   ``access_level=enterprise``, so end users never receive access to staging tables.
5. Mirrors every ``odp`` and ``data_products`` table (identical schema, dummy rows,
   ``access_path``, ``source_system``, ``access_level``, column masks, and ``row_filter``
   tags) into both ``src_<system>.<layer>.<table>`` and ``dga_<domain>.<subdomain>.<table>``
   for an apples-to-apples comparison of:
     - Physical Source-System layout + Domain/Subdomain tag-driven access control
     - Physical Domain/Subdomain layout + Domain/Subdomain tag-driven access control

Usage:
  .venv/bin/python scripts/seed_femadex_comparison.py --profile govapp-sbx-sp --warehouse-id 93f834d36e9c7fdb
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any

from databricks.sdk import WorkspaceClient
from databricks.sdk.config import Config
from databricks.sdk.service.tags import TagPolicy, Value

# ---------------------------------------------------------------------------
# 1. Rationalized 12 Domains / 59 Subdomains (derived from FEMADex_Tables.csv)
# ---------------------------------------------------------------------------

DOMAINS: dict[str, list[str]] = {
    "assessments": [
        "customer_surveys",
        "housing_inspections",
        "performance",
        "program_evaluations",
    ],
    "assets": [
        "commodities",
        "housing_units",
        "real_property",
    ],
    "authorities": [
        "environmental_historic_preservation",  # NEW (artemis, cpt, femago ehp_svc)
        "policy",
        "records_management",
    ],
    "communications": [
        "alerts",
        "contact_center",
        "field_outreach",
    ],
    "external_coordination": [
        "data_sharing",
        "state_territorial",
        "tribal_nations",
    ],
    "finance": [
        "budget",
        "contracts",
        "disaster_relief_fund",
        "grants",
        "hazard_mitigation",
        "ia_payments",
        "nfip_claims",
        "nfip_policies",
        "payroll",
        "public_assistance",
        "recoupment",
    ],
    "incidents": [
        "declarations",
        "fire_reporting",  # NEW (eommr NFIRS, neris)
        "mass_care",
        "mission_assignments",
        "operations_centers",
        "preliminary_damage",
        "recovery_centers",
        "resource_requests",
    ],
    "information_technology": [
        "applications",
        "audit_logs",
        "data_platform",
        "identity_access",
    ],
    "organizations": [
        "demographics_and_census",  # NEW (census, cdc SVI, cejst)
        "fema_offices",
        "grant_recipients",
        "jurisdictions",
        "nfip_communities",
        "pa_applicants",
        "vendors",
    ],
    "people": [
        "employees",
        "job_applicants",
        "reservists",
        "survivors",
    ],
    "threats_and_hazards": [
        "critical_infrastructure",
        "flood_mapping",
        "planning",
        "resilience_analytics",
        "risk_index",
        "weather_and_outages",  # NEW (eaglei, power_outage_us, noaa, uscg)
    ],
    "training_and_exercises": [
        "courses",
        "learning_content",
        "qualifications",
    ],
}

PILOT_SOURCE_SYSTEMS = [
    "individual_assistance",
    "femago",
    "dts",
    "ifmis",
    "openfema",
    "eaglei",
    "pivot",
    "artemis",
]

ALL_SOURCE_SYSTEMS = [*PILOT_SOURCE_SYSTEMS, "femadex"]

BUSINESS_UNIT_BY_SOURCE: dict[str, str] = {
    "individual_assistance": "ia",
    "femago": "gpd",
    "dts": "orr",
    "ifmis": "ocfo",
    "openfema": "openfema",
    "eaglei": "orr",
    "pivot": "fima",
    "artemis": "ehp",
}

BUSINESS_UNIT_BY_DOMAIN: dict[str, str] = {
    "assessments": "ia",
    "assets": "logistics",
    "authorities": "ehp",
    "communications": "external",
    "external_coordination": "external",
    "finance": "ocfo",
    "incidents": "orr",
    "information_technology": "cio",
    "organizations": "gpd",
    "people": "ochco",
    "threats_and_hazards": "fima",
    "training_and_exercises": "nted",
}

ALL_BUSINESS_UNITS = sorted(
    set(BUSINESS_UNIT_BY_SOURCE.values()) | set(BUSINESS_UNIT_BY_DOMAIN.values()) | {"pa"}
)

INFORMATION_TYPES = ["bus", "fin", "legal", "phi", "pii", "sec", "spii"]

DATA_ELEMENTS = [
    "address",
    "agency_id",
    "award",
    "bank_acct",
    "biometric",
    "credit",
    "demographic",
    "disability",
    "dob",
    "email",
    "geo",
    "income",
    "infrastructure",
    "name",
    "phone",
    "predecisional",
    "privileged",
    "protected",
    "secret",
    "ssn",
    "systems",
]

_ELEMENT_MAP: dict[str, str] = {
    "agencyid": "agency_id",
    "bankacct": "bank_acct",
}


def split_sensitivity(raw: str) -> tuple[str, str]:
    """Split legacy ``TYPE.Element`` sensitivity into ``(information_type, data_element)``."""
    parts = raw.strip().split(".", 1)
    info_type = parts[0].strip().lower()
    raw_el = (parts[1] if len(parts) > 1 else parts[0]).strip().lower()
    data_el = _ELEMENT_MAP.get(raw_el, raw_el)
    return info_type, data_el


@dataclass(frozen=True)
class ColSpec:
    name: str
    sql_type: str
    sensitivity: str | None = None  # e.g. "PII.Name", "FIN.BankAcct"
    mask_rule: str | None = None    # e.g. "full", "email", "phone", "keep_last_n"
    is_state_rf: bool = False       # applies row_filter=<domain>.state when restricted


@dataclass(frozen=True)
class TableSpec:
    source_system: str
    layer: str  # "ssz" | "odp" | "data_products"
    table_name: str
    domain: str
    subdomain: str
    access_level: str  # "enterprise" | "restricted" | "staging"
    description: str
    columns: list[ColSpec]
    rows: list[tuple[Any, ...]] = field(default_factory=list)

    @property
    def business_unit(self) -> str:
        return BUSINESS_UNIT_BY_SOURCE.get(
            self.source_system, BUSINESS_UNIT_BY_DOMAIN.get(self.domain, "external")
        )

    @property
    def dataset(self) -> str:
        if self.table_name == "subgrant_closeout_review_obj":
            return "panel"
        return self.subdomain

    @property
    def access_path(self) -> str:
        return f"{self.domain}.{self.business_unit}.{self.source_system}.{self.dataset}"

    @property
    def is_staging(self) -> bool:
        return self.layer == "ssz"


# ---------------------------------------------------------------------------
# 2. Pilot Tables across the 8 Source Systems (real FEMADex table names)
# ---------------------------------------------------------------------------

PILOT_TABLES: list[TableSpec] = [
    # === 1. individual_assistance ===
    TableSpec(
        source_system="individual_assistance",
        layer="ssz",
        table_name="nemis_rgsn",
        domain="people",
        subdomain="survivors",
        access_level="restricted",
        description="NEMIS survivor registration records (staged in ssz with masks/row-filter; exposed to users via odp view).",
        columns=[
            ColSpec("registration_id", "STRING"),
            ColSpec("disaster_number", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("applicant_name", "STRING", sensitivity="PII.Name", mask_rule="full"),
            ColSpec("applicant_email", "STRING", sensitivity="PII.Email", mask_rule="email"),
            ColSpec("ssn_last4", "STRING", sensitivity="PII.SSN", mask_rule="keep_last_4"),
        ],
        rows=[
            ("REG-10001", "DR-4798", "FL", "Maria Gonzalez", "maria.g@example.org", "4821"),
            ("REG-10002", "DR-4798", "NC", "James Carter", "j.carter@example.org", "9104"),
            ("REG-10003", "DR-4801", "TX", "Priya Patel", "priya.p@example.org", "3378"),
            ("REG-10004", "DR-4805", "CA", "David Kim", "dkim@example.org", "7750"),
        ],
    ),
    TableSpec(
        source_system="individual_assistance",
        layer="odp",
        table_name="nemis_ctg_elgy",
        domain="people",
        subdomain="survivors",
        access_level="restricted",
        description="Individual Assistance applicant eligibility determinations by disaster and state.",
        columns=[
            ColSpec("registration_id", "STRING"),
            ColSpec("disaster_number", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("applicant_name", "STRING", sensitivity="PII.Name", mask_rule="full"),
            ColSpec("applicant_email", "STRING", sensitivity="PII.Email", mask_rule="email"),
            ColSpec("eligibility_status", "STRING"),
        ],
        rows=[
            ("REG-10001", "DR-4798", "FL", "Maria Gonzalez", "maria.g@example.org", "ELIGIBLE"),
            ("REG-10002", "DR-4798", "NC", "James Carter", "j.carter@example.org", "PENDING_INSPECTION"),
            ("REG-10003", "DR-4801", "TX", "Priya Patel", "priya.p@example.org", "ELIGIBLE"),
            ("REG-10004", "DR-4805", "CA", "David Kim", "dkim@example.org", "INELIGIBLE"),
        ],
    ),
    TableSpec(
        source_system="individual_assistance",
        layer="odp",
        table_name="nemis_inspn",
        domain="assessments",
        subdomain="housing_inspections",
        access_level="restricted",
        description="Field housing damage inspection outcomes for Individual Assistance applicants.",
        columns=[
            ColSpec("inspection_id", "STRING"),
            ColSpec("registration_id", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("property_address", "STRING", sensitivity="PII.Address", mask_rule="full"),
            ColSpec("verified_loss_usd", "DOUBLE"),
            ColSpec("habitability_flag", "STRING"),
        ],
        rows=[
            ("INSP-501", "REG-10001", "FL", "412 Palm Ave, Tampa, FL", 18450.0, "UNINHABITABLE"),
            ("INSP-502", "REG-10002", "NC", "88 Oak Ridge Rd, Asheville, NC", 27900.0, "UNINHABITABLE"),
            ("INSP-503", "REG-10003", "TX", "1904 Bayou Ln, Houston, TX", 9200.0, "HABITABLE"),
            ("INSP-504", "REG-10004", "CA", "75 Pine St, Redding, CA", 3100.0, "HABITABLE"),
        ],
    ),
    TableSpec(
        source_system="individual_assistance",
        layer="odp",
        table_name="nemis_emg_ext_financial",
        domain="finance",
        subdomain="ia_payments",
        access_level="restricted",
        description="Individual Assistance disbursement records and bank routing references.",
        columns=[
            ColSpec("payment_id", "STRING"),
            ColSpec("registration_id", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("bank_account", "STRING", sensitivity="FIN.BankAcct", mask_rule="keep_last_4"),
            ColSpec("approved_amount_usd", "DOUBLE"),
            ColSpec("disbursement_status", "STRING"),
        ],
        rows=[
            ("PAY-9001", "REG-10001", "FL", "004821993412", 14200.0, "DISBURSED"),
            ("PAY-9002", "REG-10002", "NC", "009104558201", 21500.0, "APPROVED"),
            ("PAY-9003", "REG-10003", "TX", "003378114908", 6800.0, "DISBURSED"),
            ("PAY-9004", "REG-10004", "CA", "007750226190", 0.0, "DENIED"),
        ],
    ),
    TableSpec(
        source_system="individual_assistance",
        layer="data_products",
        table_name="ia_disaster_summary",
        domain="finance",
        subdomain="ia_payments",
        access_level="enterprise",
        description="Public/enterprise aggregate of Individual Assistance registrations and total aid by disaster and state.",
        columns=[
            ColSpec("disaster_number", "STRING"),
            ColSpec("state", "STRING"),
            ColSpec("valid_registrations", "INT"),
            ColSpec("total_approved_usd", "DOUBLE"),
        ],
        rows=[
            ("DR-4798", "FL", 48210, 184500000.0),
            ("DR-4798", "NC", 31940, 142300000.0),
            ("DR-4801", "TX", 22480, 76900000.0),
            ("DR-4805", "CA", 11350, 38100000.0),
        ],
    ),

    # === 2. femago ===
    TableSpec(
        source_system="femago",
        layer="ssz",
        table_name="core_svc_funding_opportunity",
        domain="finance",
        subdomain="grants",
        access_level="enterprise",
        description="FEMA GO funding opportunity announcements (staged in ssz; exposed to users via odp view).",
        columns=[
            ColSpec("opportunity_id", "STRING"),
            ColSpec("program_code", "STRING"),
            ColSpec("fiscal_year", "INT"),
            ColSpec("total_funding_usd", "DOUBLE"),
        ],
        rows=[
            ("OPP-2026-BRIC", "BRIC", 2026, 750000000.0),
            ("OPP-2026-AFG", "AFG", 2026, 324000000.0),
            ("OPP-2026-EMP", "EMPG", 2026, 355000000.0),
        ],
    ),
    TableSpec(
        source_system="femago",
        layer="odp",
        table_name="organization_svc_org",
        domain="organizations",
        subdomain="grant_recipients",
        access_level="restricted",
        description="FEMA GO registered grant recipient organizations and primary points of contact.",
        columns=[
            ColSpec("org_id", "STRING"),
            ColSpec("org_name", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("uei_number", "STRING"),
            ColSpec("poc_email", "STRING", sensitivity="PII.Email", mask_rule="email"),
        ],
        rows=[
            ("ORG-201", "City of Tampa Emergency Mgmt", "FL", "K9M4X2P8Q1R7", "grants@tampa.example.gov"),
            ("ORG-202", "Buncombe County Flood Control", "NC", "B4N7L1V9W3T2", "eoc@buncombe.example.gov"),
            ("ORG-203", "Harris County Flood District", "TX", "H8C2D6F4J9K1", "finance@hcfcd.example.gov"),
            ("ORG-204", "Cal OES Mitigation Division", "CA", "C5O3E7S1M4N8", "mitigation@caloes.example.gov"),
        ],
    ),
    TableSpec(
        source_system="femago",
        layer="odp",
        table_name="ehp_svc_review",
        domain="authorities",
        subdomain="environmental_historic_preservation",
        access_level="restricted",
        description="FEMA GO Environmental and Historic Preservation (EHP/NEPA) review records.",
        columns=[
            ColSpec("review_id", "STRING"),
            ColSpec("subgrant_id", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("nepa_level", "STRING"),
            ColSpec("reviewer_name", "STRING", sensitivity="PII.Name", mask_rule="full"),
            ColSpec("determination", "STRING"),
        ],
        rows=[
            ("EHP-301", "SG-8801", "FL", "CATEX", "Elena Rostova", "APPROVED_WITH_CONDITIONS"),
            ("EHP-302", "SG-8802", "NC", "EA", "Marcus Vance", "IN_REVIEW"),
            ("EHP-303", "SG-8803", "TX", "CATEX", "Sandra Morales", "APPROVED"),
            ("EHP-304", "SG-8804", "CA", "EIS", "Tariq Al-Mansoor", "PENDING_SHPO"),
        ],
    ),
    TableSpec(
        source_system="femago",
        layer="data_products",
        table_name="subgrant_closeout_review_obj",
        domain="finance",
        subdomain="grants",
        access_level="restricted",
        description="Curated FEMA GO subgrant closeout review metrics and obligated amounts.",
        columns=[
            ColSpec("subgrant_id", "STRING"),
            ColSpec("org_id", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("program_code", "STRING"),
            ColSpec("obligated_usd", "DOUBLE"),
            ColSpec("closeout_status", "STRING"),
        ],
        rows=[
            ("SG-8801", "ORG-201", "FL", "BRIC", 4250000.0, "READY_FOR_CLOSEOUT"),
            ("SG-8802", "ORG-202", "NC", "HMGP", 1890000.0, "ACTIVE"),
            ("SG-8803", "ORG-203", "TX", "FMA", 6100000.0, "CLOSED"),
            ("SG-8804", "ORG-204", "CA", "AFG", 940000.0, "ACTIVE"),
        ],
    ),
    TableSpec(
        source_system="femago",
        layer="odp",
        table_name="ref_svc_region_state_ref",
        domain="organizations",
        subdomain="fema_offices",
        access_level="enterprise",
        description="Enterprise reference mapping of US states and territories to FEMA Regions I-X.",
        columns=[
            ColSpec("state_code", "STRING"),
            ColSpec("state_name", "STRING"),
            ColSpec("fema_region", "STRING"),
            ColSpec("regional_office_city", "STRING"),
        ],
        rows=[
            ("FL", "Florida", "Region IV", "Atlanta"),
            ("NC", "North Carolina", "Region IV", "Atlanta"),
            ("TX", "Texas", "Region VI", "Denton"),
            ("CA", "California", "Region IX", "Oakland"),
            ("NY", "New York", "Region II", "New York"),
        ],
    ),

    # === 3. dts ===
    TableSpec(
        source_system="dts",
        layer="ssz",
        table_name="dbo_personnel",
        domain="people",
        subdomain="employees",
        access_level="restricted",
        description="DTS personnel roster (staged in ssz with masks/row-filter; exposed to users via odp view).",
        columns=[
            ColSpec("personnel_id", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("full_name", "STRING", sensitivity="PII.Name", mask_rule="full"),
            ColSpec("cadre", "STRING"),
            ColSpec("phone", "STRING", sensitivity="PII.Phone", mask_rule="phone"),
        ],
        rows=[
            ("PER-401", "FL", "Jordan Hayes", "Individual Assistance", "202-555-0141"),
            ("PER-402", "NC", "Aisha Brooks", "Logistics", "202-555-0182"),
            ("PER-403", "TX", "Carlos Mendez", "Public Assistance", "202-555-0193"),
            ("PER-404", "CA", "Hannah Park", "Planning", "202-555-0124"),
        ],
    ),
    TableSpec(
        source_system="dts",
        layer="odp",
        table_name="dbo_position_fed",
        domain="people",
        subdomain="reservists",
        access_level="restricted",
        description="DTS reservist and federal employee qualified positions and contact details.",
        columns=[
            ColSpec("personnel_id", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("full_name", "STRING", sensitivity="PII.Name", mask_rule="full"),
            ColSpec("phone", "STRING", sensitivity="PII.Phone", mask_rule="phone"),
            ColSpec("cadre", "STRING"),
            ColSpec("qualification_level", "STRING"),
        ],
        rows=[
            ("PER-401", "FL", "Jordan Hayes", "202-555-0141", "Individual Assistance", "QUALIFIED"),
            ("PER-402", "NC", "Aisha Brooks", "202-555-0182", "Logistics", "QUALIFIED"),
            ("PER-403", "TX", "Carlos Mendez", "202-555-0193", "Public Assistance", "TRAINEE"),
            ("PER-404", "CA", "Hannah Park", "202-555-0124", "Planning", "QUALIFIED"),
        ],
    ),
    TableSpec(
        source_system="dts",
        layer="odp",
        table_name="dbo_deployment_request",
        domain="incidents",
        subdomain="resource_requests",
        access_level="restricted",
        description="Operational field deployment requests by incident, cadre, and state.",
        columns=[
            ColSpec("request_id", "STRING"),
            ColSpec("disaster_number", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("cadre", "STRING"),
            ColSpec("requested_headcount", "INT"),
            ColSpec("filled_headcount", "INT"),
        ],
        rows=[
            ("DEP-701", "DR-4798", "FL", "Individual Assistance", 45, 42),
            ("DEP-702", "DR-4798", "NC", "Logistics", 30, 28),
            ("DEP-703", "DR-4801", "TX", "Public Assistance", 25, 25),
            ("DEP-704", "DR-4805", "CA", "Planning", 15, 12),
        ],
    ),
    TableSpec(
        source_system="dts",
        layer="data_products",
        table_name="internal_stats_deployment_request",
        domain="incidents",
        subdomain="resource_requests",
        access_level="enterprise",
        description="Enterprise deployment fill-rate KPIs across FEMA cadres and regions.",
        columns=[
            ColSpec("fema_region", "STRING"),
            ColSpec("cadre", "STRING"),
            ColSpec("requests_total", "INT"),
            ColSpec("fill_rate_pct", "DOUBLE"),
        ],
        rows=[
            ("Region IV", "Individual Assistance", 128, 93.8),
            ("Region IV", "Logistics", 94, 91.5),
            ("Region VI", "Public Assistance", 76, 97.4),
            ("Region IX", "Planning", 42, 85.7),
        ],
    ),

    # === 4. ifmis ===
    TableSpec(
        source_system="ifmis",
        layer="ssz",
        table_name="opsifmis_fund_defaults",
        domain="finance",
        subdomain="budget",
        access_level="restricted",
        description="IFMIS fund defaults and budget authority (staged in ssz; exposed to users via odp view).",
        columns=[
            ColSpec("fund_code", "STRING"),
            ColSpec("appropriation_year", "INT"),
            ColSpec("budget_authority_usd", "DOUBLE"),
        ],
        rows=[
            ("DRF-BASE", 2026, 20400000000.0),
            ("DRF-MAJ", 2026, 18900000000.0),
            ("OPS-SAL", 2026, 1450000000.0),
        ],
    ),
    TableSpec(
        source_system="ifmis",
        layer="odp",
        table_name="opsifmis_grnh",
        domain="finance",
        subdomain="grants",
        access_level="restricted",
        description="IFMIS grant obligation headers and disbursement balances by state.",
        columns=[
            ColSpec("grant_doc_id", "STRING"),
            ColSpec("fund_code", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("obligated_usd", "DOUBLE"),
            ColSpec("disbursed_usd", "DOUBLE"),
        ],
        rows=[
            ("IFM-G101", "DRF-MAJ", "FL", 52000000.0, 39400000.0),
            ("IFM-G102", "DRF-MAJ", "NC", 34500000.0, 21100000.0),
            ("IFM-G103", "DRF-BASE", "TX", 18200000.0, 15900000.0),
            ("IFM-G104", "DRF-MAJ", "CA", 27800000.0, 19600000.0),
        ],
    ),
    TableSpec(
        source_system="ifmis",
        layer="odp",
        table_name="opsifmis_vend",
        domain="organizations",
        subdomain="vendors",
        access_level="restricted",
        description="IFMIS vendor master with EFT bank account references.",
        columns=[
            ColSpec("vendor_id", "STRING"),
            ColSpec("vendor_name", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("eft_account", "STRING", sensitivity="FIN.BankAcct", mask_rule="keep_last_4"),
            ColSpec("active_flag", "STRING"),
        ],
        rows=[
            ("VND-001", "Gulf Coast Debris Services LLC", "FL", "881200449312", "Y"),
            ("VND-002", "Appalachian Logistics Corp", "NC", "774100998210", "Y"),
            ("VND-003", "Lone Star Mobile Housing Inc", "TX", "663900112455", "Y"),
            ("VND-004", "Pacific Grid Restoration LLC", "CA", "552800774199", "Y"),
        ],
    ),
    TableSpec(
        source_system="ifmis",
        layer="data_products",
        table_name="drf_obligations_summary",
        domain="finance",
        subdomain="disaster_relief_fund",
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

    # === 5. openfema (all odp/data_products = enterprise) ===
    TableSpec(
        source_system="openfema",
        layer="ssz",
        table_name="femaweb_disaster_declarations",
        domain="incidents",
        subdomain="declarations",
        access_level="enterprise",
        description="OpenFEMA disaster declarations (staged in ssz; exposed to users via enterprise odp view).",
        columns=[
            ColSpec("disaster_number", "STRING"),
            ColSpec("state", "STRING"),
            ColSpec("incident_type", "STRING"),
            ColSpec("declaration_title", "STRING"),
        ],
        rows=[
            ("DR-4798", "FL", "Hurricane", "HURRICANE HELENE"),
            ("DR-4801", "TX", "Severe Storm", "SEVERE STORMS AND FLOODING"),
            ("DR-4805", "CA", "Fire", "WILDFIRES"),
        ],
    ),
    TableSpec(
        source_system="openfema",
        layer="odp",
        table_name="hazard_mitigation_assistance_projects",
        domain="finance",
        subdomain="hazard_mitigation",
        access_level="enterprise",
        description="Public OpenFEMA dataset of Hazard Mitigation Assistance (HMA) funded projects.",
        columns=[
            ColSpec("project_id", "STRING"),
            ColSpec("state", "STRING"),
            ColSpec("program_area", "STRING"),
            ColSpec("project_type", "STRING"),
            ColSpec("federal_share_obligated_usd", "DOUBLE"),
        ],
        rows=[
            ("HMA-2025-01", "FL", "HMGP", "Elevation of Private Structures", 3850000.0),
            ("HMA-2025-02", "NC", "BRIC", "Stormwater Management", 5200000.0),
            ("HMA-2025-03", "TX", "FMA", "Property Acquisition", 7100000.0),
            ("HMA-2025-04", "CA", "BRIC", "Wildfire Defensible Space", 4400000.0),
        ],
    ),
    TableSpec(
        source_system="openfema",
        layer="odp",
        table_name="nfip_community_status",
        domain="organizations",
        subdomain="nfip_communities",
        access_level="enterprise",
        description="Public OpenFEMA NFIP community participation and CRS class status.",
        columns=[
            ColSpec("cid", "STRING"),
            ColSpec("community_name", "STRING"),
            ColSpec("state", "STRING"),
            ColSpec("crs_class", "INT"),
            ColSpec("participating_flag", "STRING"),
        ],
        rows=[
            ("120114", "City of Tampa", "FL", 5, "Y"),
            ("370031", "Buncombe County", "NC", 7, "Y"),
            ("480287", "Harris County", "TX", 5, "Y"),
            ("060354", "City of Redding", "CA", 6, "Y"),
        ],
    ),
    TableSpec(
        source_system="openfema",
        layer="data_products",
        table_name="public_assistance_funded_projects_summary",
        domain="finance",
        subdomain="public_assistance",
        access_level="enterprise",
        description="Public OpenFEMA summary of Public Assistance obligated project totals by disaster and state.",
        columns=[
            ColSpec("disaster_number", "STRING"),
            ColSpec("state", "STRING"),
            ColSpec("damage_category", "STRING"),
            ColSpec("project_count", "INT"),
            ColSpec("federal_share_obligated_usd", "DOUBLE"),
        ],
        rows=[
            ("DR-4798", "FL", "A - Debris Removal", 214, 148000000.0),
            ("DR-4798", "NC", "C - Roads and Bridges", 186, 212000000.0),
            ("DR-4801", "TX", "B - Emergency Protective Measures", 142, 89500000.0),
            ("DR-4805", "CA", "F - Public Utilities", 64, 54200000.0),
        ],
    ),

    # === 6. eaglei (all odp/data_products = enterprise) ===
    TableSpec(
        source_system="eaglei",
        layer="ssz",
        table_name="county_summary",
        domain="threats_and_hazards",
        subdomain="weather_and_outages",
        access_level="enterprise",
        description="EAGLE-I county power outage summary (staged in ssz; exposed to users via enterprise odp view).",
        columns=[
            ColSpec("fips_code", "STRING"),
            ColSpec("county_name", "STRING"),
            ColSpec("state", "STRING"),
            ColSpec("customers_out", "INT"),
        ],
        rows=[
            ("12057", "Hillsborough", "FL", 142800),
            ("37021", "Buncombe", "NC", 88400),
            ("48201", "Harris", "TX", 64100),
            ("06089", "Shasta", "CA", 19200),
        ],
    ),
    TableSpec(
        source_system="eaglei",
        layer="odp",
        table_name="state_max24hour_summary",
        domain="threats_and_hazards",
        subdomain="weather_and_outages",
        access_level="enterprise",
        description="Enterprise EAGLE-I 24-hour peak power outage summary by state.",
        columns=[
            ColSpec("state", "STRING"),
            ColSpec("max_customers_out_24h", "INT"),
            ColSpec("total_covered_customers", "INT"),
            ColSpec("pct_out", "DOUBLE"),
        ],
        rows=[
            ("FL", 412000, 11200000, 3.68),
            ("NC", 268000, 5400000, 4.96),
            ("TX", 145000, 13800000, 1.05),
            ("CA", 52000, 15100000, 0.34),
        ],
    ),
    TableSpec(
        source_system="eaglei",
        layer="data_products",
        table_name="county_max24hour_summary_latest_record",
        domain="threats_and_hazards",
        subdomain="weather_and_outages",
        access_level="enterprise",
        description="Latest EAGLE-I county-level peak outage snapshot for situational awareness dashboards.",
        columns=[
            ColSpec("fips_code", "STRING"),
            ColSpec("county_name", "STRING"),
            ColSpec("state", "STRING"),
            ColSpec("max_customers_out_24h", "INT"),
        ],
        rows=[
            ("12057", "Hillsborough", "FL", 142800),
            ("37021", "Buncombe", "NC", 88400),
            ("48201", "Harris", "TX", 64100),
            ("06089", "Shasta", "CA", 19200),
        ],
    ),

    # === 7. pivot (NFIP) ===
    TableSpec(
        source_system="pivot",
        layer="ssz",
        table_name="nfip_policies",
        domain="finance",
        subdomain="nfip_policies",
        access_level="restricted",
        description="Pivot NFIP flood policies (staged in ssz with state row-filter; exposed to users via odp view).",
        columns=[
            ColSpec("policy_id", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("flood_zone", "STRING"),
            ColSpec("coverage_building_usd", "DOUBLE"),
        ],
        rows=[
            ("POL-3001", "FL", "AE", 250000.0),
            ("POL-3002", "NC", "AE", 210000.0),
            ("POL-3003", "TX", "VE", 250000.0),
            ("POL-3004", "CA", "X", 180000.0),
        ],
    ),
    TableSpec(
        source_system="pivot",
        layer="odp",
        table_name="nfip_claims",
        domain="finance",
        subdomain="nfip_claims",
        access_level="restricted",
        description="NFIP flood insurance claim settlements with policyholder PII and payout amounts.",
        columns=[
            ColSpec("claim_id", "STRING"),
            ColSpec("policy_id", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("policyholder_name", "STRING", sensitivity="PII.Name", mask_rule="full"),
            ColSpec("property_address", "STRING", sensitivity="PII.Address", mask_rule="full"),
            ColSpec("amount_paid_building_usd", "DOUBLE"),
        ],
        rows=[
            ("CLM-6001", "POL-3001", "FL", "Robert Alvarez", "910 Bayshore Blvd, Tampa, FL", 84500.0),
            ("CLM-6002", "POL-3002", "NC", "Claire Bennett", "42 River Rd, Asheville, NC", 112000.0),
            ("CLM-6003", "POL-3003", "TX", "Devon Brooks", "305 Seawall Dr, Galveston, TX", 96400.0),
            ("CLM-6004", "POL-3004", "CA", "Mei Lin", "18 Creek View, Sacramento, CA", 22300.0),
        ],
    ),
    TableSpec(
        source_system="pivot",
        layer="data_products",
        table_name="nfip_fma_repetitive_loss",
        domain="finance",
        subdomain="hazard_mitigation",
        access_level="restricted",
        description="Repetitive-loss NFIP properties eligible for Flood Mitigation Assistance (FMA) buyouts.",
        columns=[
            ColSpec("property_id", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("property_address", "STRING", sensitivity="PII.Address", mask_rule="full"),
            ColSpec("loss_count", "INT"),
            ColSpec("cumulative_paid_usd", "DOUBLE"),
        ],
        rows=[
            ("RLP-101", "FL", "910 Bayshore Blvd, Tampa, FL", 4, 245000.0),
            ("RLP-102", "NC", "42 River Rd, Asheville, NC", 3, 198000.0),
            ("RLP-103", "TX", "305 Seawall Dr, Galveston, TX", 5, 412000.0),
            ("RLP-104", "CA", "18 Creek View, Sacramento, CA", 2, 67500.0),
        ],
    ),

    # === 8. artemis (EHP / NEPA) ===
    TableSpec(
        source_system="artemis",
        layer="ssz",
        table_name="ehp_ehp_case",
        domain="authorities",
        subdomain="environmental_historic_preservation",
        access_level="restricted",
        description="ARTEMIS EHP case tracking (staged in ssz with state row-filter; exposed to users via odp view).",
        columns=[
            ColSpec("case_id", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("nepa_level", "STRING"),
            ColSpec("case_status", "STRING"),
        ],
        rows=[
            ("ART-101", "FL", "CATEX", "CLOSED"),
            ("ART-102", "NC", "EA", "OPEN"),
            ("ART-103", "TX", "CATEX", "CLOSED"),
            ("ART-104", "CA", "EIS", "OPEN"),
        ],
    ),
    TableSpec(
        source_system="artemis",
        layer="odp",
        table_name="ehp_em_def_nepa_level",
        domain="authorities",
        subdomain="environmental_historic_preservation",
        access_level="enterprise",
        description="Enterprise reference definitions for NEPA environmental review levels (CATEX, EA, EIS).",
        columns=[
            ColSpec("nepa_level", "STRING"),
            ColSpec("nepa_title", "STRING"),
            ColSpec("typical_review_days", "INT"),
        ],
        rows=[
            ("CATEX", "Categorical Exclusion", 15),
            ("EA", "Environmental Assessment", 90),
            ("EIS", "Environmental Impact Statement", 365),
        ],
    ),
    TableSpec(
        source_system="artemis",
        layer="data_products",
        table_name="silver_nepa_determination_mv",
        domain="authorities",
        subdomain="environmental_historic_preservation",
        access_level="restricted",
        description="Curated ARTEMIS NEPA environmental determinations by state and historic preservation officer.",
        columns=[
            ColSpec("case_id", "STRING"),
            ColSpec("state", "STRING", is_state_rf=True),
            ColSpec("nepa_level", "STRING"),
            ColSpec("lead_officer_name", "STRING", sensitivity="PII.Name", mask_rule="full"),
            ColSpec("determination_status", "STRING"),
        ],
        rows=[
            ("ART-101", "FL", "CATEX", "Elena Rostova", "NO_SIGNIFICANT_IMPACT"),
            ("ART-102", "NC", "EA", "Marcus Vance", "MITIGATION_REQUIRED"),
            ("ART-103", "TX", "CATEX", "Sandra Morales", "NO_SIGNIFICANT_IMPACT"),
            ("ART-104", "CA", "EIS", "Tariq Al-Mansoor", "PENDING_CONSULTATION"),
        ],
    ),
]


def _sql_lit(val: Any) -> str:
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    if isinstance(val, (int, float)):
        return str(val)
    escaped = str(val).replace("'", "''")
    return f"'{escaped}'"


def _exec(w: WorkspaceClient, wh: str, stmt: str) -> None:
    res = w.statement_execution.execute_statement(
        warehouse_id=wh,
        statement=stmt,
        wait_timeout="50s",
    )
    if res.status and res.status.state and res.status.state.value != "SUCCEEDED":
        err = res.status.error.message if res.status.error else str(res.status)
        raise RuntimeError(f"SQL failed ({err}): {stmt[:160]}")


def _ensure_tag_policy(w: WorkspaceClient, tag_key: str, values: list[str], description: str) -> None:
    val_objs = [Value(name=v) for v in sorted(set(values))]
    try:
        existing = w.tag_policies.get_tag_policy(tag_key)
        w.tag_policies.update_tag_policy(
            tag_key=tag_key,
            tag_policy=TagPolicy(
                tag_key=tag_key,
                description=existing.description or description,
                values=val_objs,
            ),
            update_mask="values",
        )
        print(f"  Updated governed tag '{tag_key}': {len(val_objs)} values")
    except Exception:
        w.tag_policies.create_tag_policy(
            tag_policy=TagPolicy(
                tag_key=tag_key,
                description=description,
                values=val_objs,
            )
        )
        print(f"  Created governed tag '{tag_key}': {len(val_objs)} values")


def _materialize_table(
    w: WorkspaceClient,
    wh: str,
    full_name: str,
    spec: TableSpec,
    *,
    is_staging: bool,
) -> str:
    cols_ddl = ", ".join(f"`{c.name}` {c.sql_type}" for c in spec.columns)
    desc = spec.description.replace("'", "''")
    _exec(w, wh, f"CREATE TABLE IF NOT EXISTS {full_name} ({cols_ddl}) COMMENT '{desc}'")

    # Insert dummy rows only if empty
    check = w.statement_execution.execute_statement(
        warehouse_id=wh,
        statement=f"SELECT count(*) FROM {full_name}",
        wait_timeout="30s",
    )
    cnt = int((check.result.data_array or [["0"]])[0][0]) if check.result else 0
    if cnt == 0 and spec.rows:
        values_sql = ", ".join(
            "(" + ", ".join(_sql_lit(v) for v in row) + ")" for row in spec.rows
        )
        _exec(w, wh, f"INSERT INTO {full_name} VALUES {values_sql}")

    # Table-level tags
    if is_staging:
        # Staging only (ssz): NO data_governance_status=ready, NO access_level=enterprise
        table_tags = {
            "source_system": spec.source_system,
            "layer": "ssz",
        }
    else:
        table_tags = {
            "domain": spec.domain,
            "business_unit": spec.business_unit,
            "source_system": spec.source_system,
            "dataset": spec.dataset,
            "access_level": spec.access_level,
            "data_governance_status": "ready",
        }
    tag_pairs = ", ".join(f"'{k}' = '{v}'" for k, v in table_tags.items())
    _exec(w, wh, f"ALTER TABLE {full_name} SET TAGS ({tag_pairs})")

    # Column-level tags (masks & row filters apply on ssz staging tables too so odp views inherit them)
    for col in spec.columns:
        col_tags: dict[str, str] = {}
        if col.sensitivity:
            info_type, data_el = split_sensitivity(col.sensitivity)
            col_tags["domain"] = spec.domain
            col_tags["business_unit"] = spec.business_unit
            col_tags["source_system"] = spec.source_system
            col_tags["dataset"] = spec.dataset
            col_tags["information_type"] = info_type
            col_tags["data_element"] = data_el
            col_tags["data_type"] = "string"
            if col.mask_rule:
                col_tags["mask_rule"] = col.mask_rule
        if col.is_state_rf and spec.access_level == "restricted":
            col_tags["row_filter"] = f"{spec.domain}.state"
        if col_tags:
            cpairs = ", ".join(f"'{k}' = '{v}'" for k, v in col_tags.items())
            _exec(w, wh, f"ALTER TABLE {full_name} ALTER COLUMN `{col.name}` SET TAGS ({cpairs})")

    # Every ssz table gets a governed ODP view so end users query ODP (never ssz directly).
    if is_staging:
        odp_view = f"`src_{spec.source_system}`.`odp`.`{spec.table_name}`"
        _exec(
            w,
            wh,
            f"CREATE OR REPLACE VIEW {odp_view} COMMENT '{desc}' AS SELECT * FROM {full_name}",
        )
        odp_tags = {
            "domain": spec.domain,
            "business_unit": spec.business_unit,
            "source_system": spec.source_system,
            "dataset": spec.dataset,
            "access_level": spec.access_level,
            "data_governance_status": "ready",
        }
        odp_pairs = ", ".join(f"'{k}' = '{v}'" for k, v in odp_tags.items())
        _exec(w, wh, f"ALTER VIEW {odp_view} SET TAGS ({odp_pairs})")

    return full_name


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed FEMADex source-system vs domain/subdomain comparison.")
    parser.add_argument("--profile", default="govapp-sbx-sp")
    parser.add_argument("--warehouse-id", default="93f834d36e9c7fdb")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-prune-dga", action="store_true")
    args = parser.parse_args()

    print(f"Rationalized taxonomy: {len(DOMAINS)} domains, {sum(len(v) for v in DOMAINS.values())} subdomains")
    print(f"Pilot source systems: {len(PILOT_SOURCE_SYSTEMS)} ({', '.join(PILOT_SOURCE_SYSTEMS)})")
    staged = [t for t in PILOT_TABLES if t.is_staging]
    governed = [t for t in PILOT_TABLES if not t.is_staging]
    enterprise = [t for t in governed if t.access_level == "enterprise"]
    print(
        f"Pilot tables: {len(PILOT_TABLES)} in src_* "
        f"({len(staged)} ssz staging-only + {len(governed)} governed odp/data_products, "
        f"of which {len(enterprise)} enterprise) + {len(governed)} mirrored in dga_*"
    )
    if args.dry_run:
        return

    w = WorkspaceClient(config=Config(profile=args.profile, retry_timeout_seconds=30))
    wh = args.warehouse_id

    # Step 1: Update governed tag policies (4-level data access + 2-level sensitivity)
    print("\n==> Step 1: Updating governed tag policies")
    domain_values = sorted(DOMAINS.keys())
    dataset_values = sorted(
        {sub for subs in DOMAINS.values() for sub in subs}
        | {t.dataset for t in PILOT_TABLES}
        | {"all_data_types", "panel"}
    )
    _ensure_tag_policy(w, "domain", domain_values, "FEMA top-level business domain")
    _ensure_tag_policy(w, "business_unit", ALL_BUSINESS_UNITS, "FEMA business unit / directorate")
    _ensure_tag_policy(w, "source_system", ALL_SOURCE_SYSTEMS, "FEMADex source system identifier")
    _ensure_tag_policy(w, "dataset", dataset_values, "Logical dataset within a source system")
    _ensure_tag_policy(w, "information_type", INFORMATION_TYPES, "Sensitivity information type (e.g. pii, fin)")
    _ensure_tag_policy(w, "data_element", DATA_ELEMENTS, "Sensitivity data element (e.g. name, email, ssn)")
    _ensure_tag_policy(w, "access_level", ["enterprise", "restricted"], "Broadly shareable enterprise vs restricted")

    # Step 2: Reconcile dga_* schemas (drop unused pruned subdomains, tag all schemas with domain + subdomain)
    print("\n==> Step 2: Reconciling dga_* domain/subdomain schemas")
    for dom, subs in DOMAINS.items():
        cat = f"dga_{dom}"
        _exec(w, wh, f"ALTER CATALOG `{cat}` SET TAGS ('domain' = '{dom}')")
        keep = set(subs) | {"all_data_types", "information_schema"}
        existing_schemas = {s.name for s in w.schemas.list(catalog_name=cat)}
        if "default" in existing_schemas:
            _exec(w, wh, f"DROP SCHEMA IF EXISTS `{cat}`.`default` CASCADE")
        if not args.skip_prune_dga:
            to_drop = sorted(existing_schemas - keep)
            for sch in to_drop:
                _exec(w, wh, f"DROP SCHEMA IF EXISTS `{cat}`.`{sch}` CASCADE")
            if to_drop:
                print(f"  {cat}: dropped {len(to_drop)} unused schemas")
        bu = BUSINESS_UNIT_BY_DOMAIN.get(dom, "external")
        for sub in subs:
            if sub not in existing_schemas:
                _exec(w, wh, f"CREATE SCHEMA IF NOT EXISTS `{cat}`.`{sub}`")
                print(f"  {cat}: created new schema {sub}")
            _exec(
                w,
                wh,
                f"ALTER SCHEMA `{cat}`.`{sub}` SET TAGS ('domain' = '{dom}', 'business_unit' = '{bu}', 'dataset' = '{sub}')",
            )

    # Step 3: Create the 8 src_* catalogs with ssz, odp, data_products schemas & enroll them
    print("\n==> Step 3: Creating & enrolling 8 src_* catalogs (ssz / odp / data_products)")
    for sys_name in PILOT_SOURCE_SYSTEMS:
        cat = f"src_{sys_name}"
        _exec(w, wh, f"CREATE CATALOG IF NOT EXISTS `{cat}`")
        _exec(
            w,
            wh,
            f"ALTER CATALOG `{cat}` SET TAGS ('data_access_controlled' = 'true', 'source_system' = '{sys_name}')",
        )
        _exec(w, wh, f"DROP SCHEMA IF EXISTS `{cat}`.`default` CASCADE")
        for layer in ("ssz", "odp", "data_products"):
            comment = (
                "Staging/Source Zone (staging only — no end-user access)"
                if layer == "ssz"
                else ("Operational Data Products" if layer == "odp" else "Curated Data Products")
            )
            _exec(w, wh, f"CREATE SCHEMA IF NOT EXISTS `{cat}`.`{layer}` COMMENT '{comment}'")
        print(f"  Ready: {cat} (ssz, odp, data_products)")

    # Step 4: Materialize tables in src_* AND mirror governed tables into dga_* in parallel
    print("\n==> Step 4: Materializing tables in src_* and mirroring governed tables in dga_*")
    tasks: list[tuple[str, TableSpec, bool]] = []
    for spec in PILOT_TABLES:
        src_full = f"`src_{spec.source_system}`.`{spec.layer}`.`{spec.table_name}`"
        tasks.append((src_full, spec, spec.is_staging))
        dga_full = f"`dga_{spec.domain}`.`{spec.subdomain}`.`{spec.table_name}`"
        tasks.append((dga_full, spec, False))

    done = 0
    errors: list[tuple[str, Exception]] = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {
            ex.submit(_materialize_table, w, wh, full, spec, is_staging=is_stg): full
            for full, spec, is_stg in tasks
        }
        for fut in as_completed(futs):
            full = futs[fut]
            try:
                fut.result()
                done += 1
            except Exception as exc:
                errors.append((full, exc))
                print(f"  ERROR {full}: {exc}")

    print(f"\nCompleted {done}/{len(tasks)} table materializations (errors={len(errors)}).")
    if errors:
        raise SystemExit(1)

    # Step 5: Backfill all pre-existing dga_* tables & sensitive columns with 4-level access + 2-level sensitivity tags
    print("\n==> Step 5: Backfilling existing dga_* tables & columns with 4-level access + 2-level sensitivity tags")
    pilot_dga_keys = {(f"dga_{s.domain}", s.subdomain, s.table_name) for s in PILOT_TABLES}
    tbl_res = w.statement_execution.execute_statement(
        warehouse_id=wh,
        statement=(
            "SELECT table_catalog, table_schema, table_name, table_type "
            "FROM system.information_schema.tables "
            "WHERE table_catalog LIKE 'dga_%' "
            "AND table_schema NOT IN ('information_schema', 'default')"
        ),
        wait_timeout="50s",
    )
    existing_dga_tables = [
        (r[0], r[1], r[2], r[3])
        for r in (tbl_res.result.data_array or [])
        if (r[0], r[1], r[2]) not in pilot_dga_keys
    ]

    # Fetch existing column sensitivity tags on those pre-existing dga_* tables
    col_res = w.statement_execution.execute_statement(
        warehouse_id=wh,
        statement=(
            "SELECT catalog_name, schema_name, table_name, column_name, tag_value "
            "FROM system.information_schema.column_tags "
            "WHERE catalog_name LIKE 'dga_%' AND lower(tag_name) = 'sensitivity'"
        ),
        wait_timeout="50s",
    )
    sens_by_table: dict[tuple[str, str, str], list[tuple[str, str]]] = {}
    for r in (col_res.result.data_array or []):
        key = (r[0], r[1], r[2])
        if key not in pilot_dga_keys:
            sens_by_table.setdefault(key, []).append((r[3], r[4]))

    # Fetch existing table access_level tags so we preserve enterprise vs restricted
    al_res = w.statement_execution.execute_statement(
        warehouse_id=wh,
        statement=(
            "SELECT catalog_name, schema_name, table_name, tag_value "
            "FROM system.information_schema.table_tags "
            "WHERE catalog_name LIKE 'dga_%' AND lower(tag_name) = 'access_level'"
        ),
        wait_timeout="50s",
    )
    al_by_table = {(r[0], r[1], r[2]): str(r[3]).strip().lower() for r in (al_res.result.data_array or [])}

    def _backfill_one(cat: str, sch: str, tbl: str, ttype: str) -> None:
        dom = cat[len("dga_"):]
        bu = BUSINESS_UNIT_BY_DOMAIN.get(dom, "external")
        src_sys = "femadex"
        ds = sch
        al = al_by_table.get((cat, sch, tbl))
        if al not in {"enterprise", "restricted"}:
            al = "enterprise" if tbl == "summary" else "restricted"
        stmt_kind = "VIEW" if "VIEW" in str(ttype).upper() else "TABLE"
        full = f"`{cat}`.`{sch}`.`{tbl}`"
        _exec(
            w,
            wh,
            f"ALTER {stmt_kind} {full} SET TAGS ("
            f"'domain' = '{dom}', 'business_unit' = '{bu}', "
            f"'source_system' = '{src_sys}', 'dataset' = '{ds}', "
            f"'access_level' = '{al}', 'data_governance_status' = 'ready')",
        )
        if stmt_kind == "TABLE":
            for col_name, raw_sens in sens_by_table.get((cat, sch, tbl), []):
                info_type, data_el = split_sensitivity(raw_sens)
                _exec(
                    w,
                    wh,
                    f"ALTER TABLE {full} ALTER COLUMN `{col_name}` SET TAGS ("
                    f"'domain' = '{dom}', 'business_unit' = '{bu}', "
                    f"'source_system' = '{src_sys}', 'dataset' = '{ds}', "
                    f"'information_type' = '{info_type}', 'data_element' = '{data_el}')",
                )
                _exec(
                    w,
                    wh,
                    f"ALTER TABLE {full} ALTER COLUMN `{col_name}` UNSET TAGS ('sensitivity')",
                )

    bf_done = 0
    bf_errors: list[tuple[str, Exception]] = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        bf_futs = {
            ex.submit(_backfill_one, cat, sch, tbl, ttype): f"{cat}.{sch}.{tbl}"
            for cat, sch, tbl, ttype in existing_dga_tables
        }
        for fut in as_completed(bf_futs):
            label = bf_futs[fut]
            try:
                fut.result()
                bf_done += 1
            except Exception as exc:
                bf_errors.append((label, exc))
                print(f"  BACKFILL ERROR {label}: {exc}")

    print(f"Backfilled {bf_done}/{len(existing_dga_tables)} existing dga_* tables (errors={len(bf_errors)}).")
    if bf_errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
