import os
import re
import pandas as pd

# ─────────────────────────────────────────────
# CONSTANTS
# ─────────────────────────────────────────────

LEGAL_SUFFIXES = [
    "LTD", "LIMITED", "PVT", "PRIVATE", "INC", "LLC", "GMBH",
    "AG", "CORP", "CO", "BV", "PLC", "SAS", "SARL", "LLP",
    "CORPORATION", "UNLIMITED COMPANY", "N V", "P C", "S A"
]

# Country/region/branch qualifiers stripped from vendor names during
# normalization. Longest phrases first so multi-word tokens (e.g.
# "NORTH AMERICA") match intact before their component words would.
GEO_TOKENS = sorted([
    "UK", "US", "USA", "INDIA", "EUROPE", "EMEA", "IRELAND", "CANADA",
    "APAC", "GERMANY", "FRANCE", "SINGAPORE", "AUSTRALIA", "JAPAN",
    "BRAZIL", "MEXICO", "NORTH AMERICA", "LATAM", "CY", "BRANCH",
    "REGION", "GLOBAL", "INTERNATIONAL", "WORLDWIDE"
], key=len, reverse=True)

NOISE = [
    "BAU", "INCLUDING", "SHIFT", "CHARGE", "ALLOWANCE", "SERVICES",
    "SERVICE", "INVOICE", "PAYMENT", "COST", "EXPENSE", "FEE",
    "QUALITY", "NIGHT", "TRANSITION", "RENDERED", "CHARGES", "FOR", "TO"
]

MONTHS = [
    "JAN", "FEB", "MAR", "APR", "MAY", "JUN",
    "JUL", "JULY", "AUG", "SEP", "OCT", "NOV", "DEC"
]

COLUMN_ALIASES = {
    "Vendor": ["vendor", "vendor name", "supplier", "supplier name", "name", "payee", "party"],
    "Amount": ["amount", "net amount", "value", "transaction amount", "net_amount"],
    "Description": ["description", "memo", "narration", "details", "reference"],
    "Category": ["category", "account", "account name", "gl account", "account_code"],
}

EXCLUDE_FROM_OVERLAP = {
    "UNKNOWN VENDOR",
    "UNKNOWN_VENDOR",
    "UNIDENTIFIED VENDOR SETTLEMENT",
    "UNIDENTIFIED VENDOR",
    "CLEARING SUSPENSE 22417",
    "AP CLEARING",
    "MISC VENDOR TBD",
    "NON VENDOR",
    "ROU AMORTIZATION CF",
}

# ─────────────────────────────────────────────
# DEPENDENCY MODEL
# Encoded operator knowledge — Kalyan Tripathy
# Derived from Crownpeak-Attraqt integration (9 months)
#
# Six rules that sequence every SaaS PMI:
#
# Rule 1: Workspace + SSO + Endpoint Security gates everything
#   — Okta/SSO is the kill switch for all app access
#   — Workspace (Google vs Microsoft) determines auth chain
#   — Endpoint security (CrowdStrike/SentinelOne) is device-level, co-decided
#   — Nothing else can migrate until identity layer is resolved
#
# Rule 2: ERP follows Workspace+SSO
#   — ERP is the financial record of truth
#   — All other systems feed into or pull from ERP
#   — Cannot consolidate reporting until books are on one system
#
# Rule 3: CRM follows ERP — then triggers GTM cascade
#   — CRM is the hub of the entire GTM stack
#   — ZoomInfo, Outreach, Gong, Marketo all push/pull from CRM
#   — CRM decision automatically sequences entire Tier 3
#
# Rule 4: Cloud Infrastructure is a parallel cascade
#   — Cloud provider decision (AWS/GCP/Azure) triggers domino
#   — DevOps, CI/CD, Observability, Data Warehouse all follow
#   — Independent of Tier 1 — runs in parallel
#
# Rule 5: GTM stack cascades from CRM in three waves
#   — Wave A: Lead gen + enrichment (feeds INTO CRM — upstream)
#   — Wave B: Marketing automation (CRM-hub-and-spoke)
#   — Wave C: Post-sales stack (pulls FROM CRM — downstream)
#
# Rule 6: Tier 4 — acquirer standard wins by default
#   — Lowest switching cost, highest replaceability
#   — No migration decision needed — just execution
# ─────────────────────────────────────────────

# L1 category → (dependency_group, dependency_order, gate_note)
# dependency_group: which rule governs this category
# dependency_order: sort order within the full plan (lower = earlier)
# gate_note: what must be decided before this category can move

DEPENDENCY_MAP = {
    # Rule 1 — Workspace + SSO + Endpoint Security (gates everything)
    "Identity & SSO":       ("Rule1_Gate",  1,  "FIRST: SSO is the kill switch for all app access. Decide before anything else moves."),
    "Workspace":            ("Rule1_Gate",  2,  "FIRST: Workspace decision determines authentication chain for entire stack."),
    "Security":             ("Rule1_Gate",  3,  "FIRST: Endpoint security is device-level — co-decided with Workspace + SSO."),

    # Rule 2 — ERP (follows Workspace + SSO)
    "ERP":                  ("Rule2_ERP",   4,  "AFTER Workspace + SSO: ERP is the financial record of truth. All other systems feed from it."),

    # Rule 3 — CRM (follows ERP, triggers GTM cascade)
    "CRM":                  ("Rule3_CRM",   5,  "AFTER ERP: CRM is the GTM hub. Decision here automatically sequences the entire GTM stack below."),
    "CS & Support":         ("Rule3_CRM",   6,  "AFTER CRM: Customer support tools feed bidirectionally with CRM."),

    # Rule 4 — Cloud Infrastructure cascade (parallel to Tier 1)
    "Cloud Infrastructure": ("Rule4_Cloud", 7,  "PARALLEL: Cloud provider decision (AWS/GCP/Azure) triggers automatic domino — all hosted tools follow."),
    "DevOps":               ("Rule4_Cloud", 8,  "CASCADES from Cloud: DevOps tooling follows cloud provider decision automatically."),
    "Observability":        ("Rule4_Cloud", 9,  "CASCADES from Cloud: Monitoring and APM follow cloud provider decision automatically."),

    # Rule 5 — GTM cascade from CRM (three waves)
    "Revenue Intelligence": ("Rule5_GTM_A", 10, "GTM Wave A (AFTER CRM): Lead gen and enrichment feeds INTO CRM — resolve upstream first."),
    "BI & Analytics":       ("Rule5_GTM_A", 11, "GTM Wave A (AFTER CRM): Analytics layer pulls from CRM and data warehouse."),
    "Marketing Automation": ("Rule5_GTM_B", 12, "GTM Wave B (AFTER CRM): Marketing automation follows hub-and-spoke model with CRM at center."),
    "CS & Success":         ("Rule5_GTM_C", 13, "GTM Wave C (AFTER CRM): Post-sales stack pulls FROM CRM — resolve downstream last."),

    # Rule 6 — Tier 4 acquirer default
    "Project Management":   ("Rule6_Default", 14, "ACQUIRER DEFAULT: Lowest switching cost. Acquirer standard wins — execution only, no migration decision needed."),
    "HRIS":                 ("Rule6_Default", 15, "ACQUIRER DEFAULT: HR systems follow Workspace decision. Acquirer standard applies."),
    "Finance Ops":          ("Rule6_Default", 16, "ACQUIRER DEFAULT: Finance ops tools follow ERP decision. Acquirer standard applies."),
    "Procurement":          ("Rule6_Default", 17, "ACQUIRER DEFAULT: Procurement tools follow ERP decision. Acquirer standard applies."),
    "Travel & Expense":     ("Rule6_Default", 18, "ACQUIRER DEFAULT: T&E tools are Tier 4 — acquirer standard wins."),
    "Unknown":              ("Rule6_Default", 19, "REVIEW REQUIRED: Category could not be determined from GL data. Manual review needed."),
}

# Window assignment by dependency order
def get_window(order):
    if order <= 3:
        return "Days 1-30 — GATE DECISION"
    elif order <= 6:
        return "Days 1-30 — Sequential"
    elif order <= 9:
        return "Days 31-60 — Parallel Track"
    elif order <= 13:
        return "Days 31-60 — GTM Cascade"
    else:
        return "Days 61-90 — Acquirer Default"

# ─────────────────────────────────────────────
# VELOCITY L1 TAXONOMY
# ─────────────────────────────────────────────

VENDOR_TAXONOMY = {
    # Tier 1 — ERP
    "SAP":          ("Software (SaaS)", "ERP", "Enterprise ERP", 1),
    "ORACLE":       ("Software (SaaS)", "ERP", "Enterprise ERP", 1),
    "NETSUITE":     ("Software (SaaS)", "ERP", "Mid-Market ERP", 1),
    "WORKDAY":      ("Software (SaaS)", "HRIS", "HR & Finance ERP", 1),
    "DYNAMICS":     ("Software (SaaS)", "ERP", "Microsoft ERP", 1),
    "QUICKBOOKS":   ("Software (SaaS)", "ERP", "SMB ERP", 1),
    "XERO":         ("Software (SaaS)", "ERP", "SMB ERP", 1),
    # Tier 1 — CRM
    "SALESFORCE":   ("Software (SaaS)", "CRM", "Sales CRM", 1),
    "HUBSPOT":      ("Software (SaaS)", "CRM", "Marketing CRM", 1),
    "PIPEDRIVE":    ("Software (SaaS)", "CRM", "Sales CRM", 1),
    "ZOHO":         ("Software (SaaS)", "CRM", "SMB CRM", 1),
    # Tier 1 — CS & Support
    "ZENDESK":      ("Software (SaaS)", "CS & Support", "Customer Support", 1),
    "INTERCOM":     ("Software (SaaS)", "CS & Support", "Customer Messaging", 1),
    "FRESHDESK":    ("Software (SaaS)", "CS & Support", "Customer Support", 1),
    "FRESHWORKS":   ("Software (SaaS)", "CS & Support", "Customer Support", 1),
    "GAINSIGHT":    ("Software (SaaS)", "CS & Support", "Customer Success", 1),
    # Tier 1 — Workspace
    "MICROSOFT":    ("Software (SaaS)", "Workspace", "Productivity Suite", 1),
    "GOOGLE":       ("Software (SaaS)", "Workspace", "Productivity Suite", 1),
    "GSUITE":       ("Software (SaaS)", "Workspace", "Productivity Suite", 1),
    "ZOOM":         ("Software (SaaS)", "Workspace", "Video Conferencing", 1),
    "SLACK":        ("Software (SaaS)", "Workspace", "Team Messaging", 1),
    # Tier 1 — HRIS
    "BAMBOOHR":     ("Software (SaaS)", "HRIS", "HR Management", 1),
    "RIPPLING":     ("Software (SaaS)", "HRIS", "HR & Payroll", 1),
    "DEEL":         ("Software (SaaS)", "HRIS", "Global Payroll", 1),
    "GUSTO":        ("Software (SaaS)", "HRIS", "Payroll", 1),
    "DARWINBOX":    ("Software (SaaS)", "HRIS", "HR Management", 1),
    "KEKA":         ("Software (SaaS)", "HRIS", "HR Management", 1),
    "GREYTHR":      ("Software (SaaS)", "HRIS", "HR Management", 1),
    "DAYFORCE":     ("Software (SaaS)", "HRIS", "HR & Payroll", 1),
    "ADP":          ("Software (SaaS)", "HRIS", "Payroll Processing", 1),
    "GREENHOUSE":   ("Software (SaaS)", "HRIS", "Recruiting", 1),
    # Tier 1 — Identity & SSO
    "OKTA":         ("Software (SaaS)", "Identity & SSO", "Identity Provider", 1),
    "AUTH0":        ("Software (SaaS)", "Identity & SSO", "Auth Platform", 1),
    "ONELOGIN":     ("Software (SaaS)", "Identity & SSO", "SSO", 1),
    "JUMPCLOUD":    ("Software (SaaS)", "Identity & SSO", "Directory & SSO", 1),
    # Tier 2 — Cloud Infrastructure
    "AMAZON":       ("Cloud Spends", "Cloud Infrastructure", "Compute & Storage", 2),
    "AWS":          ("Cloud Spends", "Cloud Infrastructure", "Compute & Storage", 2),
    "AZURE":        ("Cloud Spends", "Cloud Infrastructure", "Compute & Storage", 2),
    "GCP":          ("Cloud Spends", "Cloud Infrastructure", "Compute & Storage", 2),
    "GOOGLE CLOUD": ("Cloud Spends", "Cloud Infrastructure", "Compute & Storage", 2),
    "DIGITALOCEAN": ("Cloud Spends", "Cloud Infrastructure", "Compute & Storage", 2),
    "SNOWFLAKE":    ("Cloud Spends", "Cloud Infrastructure", "Data Warehouse", 2),
    "DATABRICKS":   ("Cloud Spends", "Cloud Infrastructure", "Data Platform", 2),
    # Tier 2 — DevOps
    "GITHUB":       ("IT / R&D / Engineering", "DevOps", "Source Control & CI", 2),
    "GITLAB":       ("IT / R&D / Engineering", "DevOps", "Source Control & CI", 2),
    "CIRCLECI":     ("IT / R&D / Engineering", "DevOps", "CI/CD", 2),
    "DOCKER":       ("IT / R&D / Engineering", "DevOps", "Containerisation", 2),
    "VERCEL":       ("IT / R&D / Engineering", "DevOps", "Deployment", 2),
    "RENDER":       ("IT / R&D / Engineering", "DevOps", "Deployment", 2),
    # Tier 2 — Observability
    "DATADOG":      ("IT / R&D / Engineering", "Observability", "Monitoring & APM", 2),
    "SUMO LOGIC":   ("IT / R&D / Engineering", "Observability", "Log Management", 2),
    "SUMOLOGIC":    ("IT / R&D / Engineering", "Observability", "Log Management", 2),
    "NEW RELIC":    ("IT / R&D / Engineering", "Observability", "APM", 2),
    "NEWRELIC":     ("IT / R&D / Engineering", "Observability", "APM", 2),
    "GRAFANA":      ("IT / R&D / Engineering", "Observability", "Dashboarding", 2),
    "PAGERDUTY":    ("IT / R&D / Engineering", "Observability", "Incident Management", 2),
    "SPLUNK":       ("IT / R&D / Engineering", "Observability", "SIEM & Log", 2),
    # Tier 2 — Security
    "CROWDSTRIKE":  ("IT / R&D / Engineering", "Security", "Endpoint Security", 2),
    "SENTINELONE":  ("IT / R&D / Engineering", "Security", "Endpoint Security", 2),
    "SNYK":         ("IT / R&D / Engineering", "Security", "Application Security", 2),
    "1PASSWORD":    ("IT / R&D / Engineering", "Security", "Password Management", 2),
    "LACEWORK":     ("IT / R&D / Engineering", "Security", "Cloud Security", 2),
    # Tier 3 — Marketing Automation
    "MARKETO":      ("GTM", "Marketing Automation", "B2B Marketing", 3),
    "MAILCHIMP":    ("GTM", "Marketing Automation", "Email Marketing", 3),
    "KLAVIYO":      ("GTM", "Marketing Automation", "Email Marketing", 3),
    "BRAZE":        ("GTM", "Marketing Automation", "Customer Engagement", 3),
    "DEMANDBASE":   ("GTM", "Marketing Automation", "ABM Platform", 3),
    # Tier 3 — Revenue Intelligence
    "GONG":         ("GTM", "Revenue Intelligence", "Conversation Analytics", 3),
    "CLARI":        ("GTM", "Revenue Intelligence", "Revenue Forecasting", 3),
    "OUTREACH":     ("GTM", "Revenue Intelligence", "Sales Engagement", 3),
    "SALESLOFT":    ("GTM", "Revenue Intelligence", "Sales Engagement", 3),
    "APOLLO":       ("GTM", "Revenue Intelligence", "Sales Intelligence", 3),
    "ZOOMINFO":     ("GTM", "Revenue Intelligence", "Sales Intelligence", 3),
    "LUSHA":        ("GTM", "Revenue Intelligence", "Sales Intelligence", 3),
    "LOOM":         ("GTM", "Revenue Intelligence", "Video Messaging", 3),
    "CALENDLY":     ("GTM", "Revenue Intelligence", "Scheduling", 3),
    "LINKEDIN":     ("GTM", "Revenue Intelligence", "Sales Intelligence", 3),
    "SPROUT":       ("GTM", "Marketing Automation", "Social Media", 3),
    "SEMRUSH":      ("GTM", "Marketing Automation", "SEO", 3),
    # Tier 3 — BI & Analytics
    "TABLEAU":      ("GTM", "BI & Analytics", "Data Visualisation", 3),
    "LOOKER":       ("GTM", "BI & Analytics", "Data Visualisation", 3),
    "MIXPANEL":     ("GTM", "BI & Analytics", "Product Analytics", 3),
    "AMPLITUDE":    ("GTM", "BI & Analytics", "Product Analytics", 3),
    # Tier 4 — Project Management & Design
    "JIRA":         ("Software (SaaS)", "Project Management", "Engineering PM", 4),
    "ASANA":        ("Software (SaaS)", "Project Management", "Work Management", 4),
    "MONDAY":       ("Software (SaaS)", "Project Management", "Work Management", 4),
    "NOTION":       ("Software (SaaS)", "Project Management", "Docs & Wiki", 4),
    "CONFLUENCE":   ("Software (SaaS)", "Project Management", "Docs & Wiki", 4),
    "LINEAR":       ("Software (SaaS)", "Project Management", "Engineering PM", 4),
    "FIGMA":        ("Software (SaaS)", "Project Management", "Design", 4),
    "MIRO":         ("Software (SaaS)", "Project Management", "Whiteboarding", 4),
    "AIRTABLE":     ("Software (SaaS)", "Project Management", "Work Management", 4),
    # Tier 4 — Finance & Procurement
    "SPENDFLO":     ("Software (SaaS)", "Procurement", "SaaS Procurement", 4),
    "COUPA":        ("Software (SaaS)", "Procurement", "Enterprise Procurement", 4),
    "IRONCLAD":     ("Software (SaaS)", "Procurement", "Contract Management", 4),
    "DOCUSIGN":     ("Software (SaaS)", "Procurement", "Contract Signing", 4),
    "CARTA":        ("Software (SaaS)", "Finance Ops", "Cap Table", 4),
    "BREX":         ("Software (SaaS)", "Finance Ops", "Corporate Cards", 4),
    "RAMP":         ("Software (SaaS)", "Finance Ops", "Corporate Cards", 4),
    "STRIPE":       ("Software (SaaS)", "Finance Ops", "Payments", 4),
    "EXPENSIFY":    ("Software (SaaS)", "Finance Ops", "Expense Management", 4),
    "BILL":         ("Software (SaaS)", "Finance Ops", "AP Automation", 4),
    # Travel
    "NAVAN":        ("Software (SaaS)", "Travel & Expense", "T&E Management", 4),
    "TRAVELPERK":   ("Software (SaaS)", "Travel & Expense", "T&E Management", 4),
    "BCD":          ("Software (SaaS)", "Travel & Expense", "T&E Management", 4),
}

PARENT_ROLLUP = {
    "AWS": "AMAZON",
    "AMAZON WEB SERVICES": "AMAZON",
    "AZURE": "MICROSOFT",
    "MICROSOFT 365": "MICROSOFT",
    "OFFICE 365": "MICROSOFT",
    "GOOGLE CLOUD": "GOOGLE",
    "GOOGLE WORKSPACE": "GOOGLE",
    "GSUITE": "GOOGLE",
    "AUTH0": "OKTA",
    "GONG IO": "GONG",
    "ZENLEADS": "APOLLO",
    "JIRA SOFTWARE": "JIRA",
    "JIRA CLOUD": "JIRA",
    "GITHUB B V": "GITHUB",
    "GITLAB B V": "GITLAB",
    "GITLAB INDIA": "GITLAB",
    "OUTREACH UK": "OUTREACH",
    "OUTREACH CORPORATION": "OUTREACH",
    "DEEL UK": "DEEL",
    "DEEL INDIA": "DEEL",
    "NEW RELIC UK": "NEW RELIC",
    "DATADOG UK": "DATADOG",
    "STRIPE PAYMENTS": "STRIPE",
    "STRIPE INDIA": "STRIPE",
    "SALESFORCE IRELAND": "SALESFORCE",
    "OKTA UK": "OKTA",
    "BAMBOO HR": "BAMBOOHR",
    "GOOGLE IRELAND WORKSPACE": "GOOGLE",
    "ZOOM VIDEO COMMUNICATIONS": "ZOOM",
    "CONFLUENCE CLOUD": "CONFLUENCE",
    "CONFLUENCE CLOUD CANADA": "CONFLUENCE",
    "IRONCLAD EUROPE": "IRONCLAD",
    "IRONCLAD INDIA": "IRONCLAD",
    "DOCUSIGN INTERNATIONAL EMEA": "DOCUSIGN",
    "AMAZON WEB": "AMAZON",
}

# ─────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────

def normalize_col(c):
    return str(c).strip().lower().replace("_", " ")


def find_column(df, target):
    for col in df.columns:
        col_norm = normalize_col(col)
        for alias in COLUMN_ALIASES[target]:
            if alias == col_norm or alias in col_norm:
                return col
    return None


def clean_amount(s):
    cleaned = (
        s.astype(str)
        .str.replace(",", "", regex=False)
        .str.replace("$", "", regex=False)
        .str.replace("€", "", regex=False)
        .str.replace("£", "", regex=False)
        .str.replace("(", "-", regex=False)
        .str.replace(")", "", regex=False)
        .str.replace("#REF!", "", regex=False)
        .str.replace("#VALUE!", "", regex=False)
        .str.replace("#N/A", "", regex=False)
        .str.strip()
    )
    return pd.to_numeric(cleaned, errors="coerce")


def normalize_vendor(raw_name):
    name = str(raw_name).upper().strip()

    if name in ["", "NAN", "NONE", "NULL", "0"]:
        return "UNKNOWN VENDOR"

    # Strip Ramp transaction prefix
    ramp_match = re.match(r'^RAMP\s+(CARD\s+/\s+|CARD\s+|TXN\s+\d+\s+|TXN\s+)(.+)$', name)
    if ramp_match:
        name = ramp_match.group(2).strip()

    # Strip V-code prefixes
    name = re.sub(r"^V\d{3,5}\s+", "", name)

    name = re.sub(r"[^A-Z0-9 &]", " ", name)

    for s in LEGAL_SUFFIXES:
        name = re.sub(rf"\b{s}\b", "", name)
    for g in GEO_TOKENS:
        name = re.sub(rf"\b{g}\b", "", name)
    for m in MONTHS:
        name = re.sub(rf"\b{m}\b", "", name)

    name = re.sub(r"\b20\d{2}\b", "", name)
    name = re.sub(r"\b\d{4,}\b", "", name)

    for w in NOISE:
        name = re.sub(rf"\b{w}\b", "", name)

    name = re.sub(r"\s+", " ", name).strip()

    if name in ["", "NAN", "NONE", "NULL"]:
        return "UNKNOWN VENDOR"

    # Parent rollup
    for keyword, parent in PARENT_ROLLUP.items():
        if keyword in name:
            return parent

    return name


def get_taxonomy(vendor_norm):
    for keyword, taxonomy in VENDOR_TAXONOMY.items():
        if keyword in vendor_norm:
            return taxonomy
    return ("Software (SaaS)", "Unknown", "Review Required", None)


def get_dependency(l1_category):
    return DEPENDENCY_MAP.get(
        l1_category,
        ("Rule6_Default", 19, "ACQUIRER DEFAULT: Tier 4 category — acquirer standard wins.")
    )


def df_to_records(df):
    return df.fillna("").to_dict(orient="records")


def company_name_from_filename(filename):
    """
    Derive a normalized company name from an uploaded GL filename, so it
    can be compared against Vendor_Norm values for intercompany detection.
    """
    base = str(filename)
    base = os.path.basename(base)
    base = os.path.splitext(base)[0]
    base = re.sub(r"[^A-Za-z0-9 ]", " ", base)

    strip_words = ["SYNTHETIC", "GL", "DEIDENTIFIED", "DATA", "FILE", "EXPORT"]
    for w in strip_words:
        base = re.sub(rf"\b{w}\b", " ", base, flags=re.IGNORECASE)

    base = re.sub(r"\s+", " ", base).strip()
    return normalize_vendor(base)


def is_related_party(vendor_norm, company_names_norm):
    """
    True if vendor_norm is (or contains, for names 6+ chars) any of the
    given normalized company names — flags a company's own subsidiary or
    entity billing as intercompany spend rather than a third-party vendor.
    """
    if not vendor_norm:
        return False
    for company_norm in company_names_norm:
        if not company_norm:
            continue
        if vendor_norm == company_norm:
            return True
        if len(company_norm) >= 6 and company_norm in vendor_norm:
            return True
    return False


# ─────────────────────────────────────────────
# SINGLE COMPANY PROCESSING
# ─────────────────────────────────────────────

def process_single_company(file_path, company_label, other_company_names_norm=None):
    other_company_names_norm = other_company_names_norm or []
    df_raw = pd.read_excel(file_path)
    df_raw = df_raw.dropna(how="all")

    vendor_col = find_column(df_raw, "Vendor")
    amount_col = find_column(df_raw, "Amount")
    desc_col = find_column(df_raw, "Description")

    if amount_col is None:
        raise ValueError(f"Company {company_label}: Amount column not found")
    if vendor_col is None and desc_col is None:
        raise ValueError(f"Company {company_label}: Vendor or Description column not found")

    df = pd.DataFrame()
    if vendor_col:
        df["Vendor"] = df_raw[vendor_col]
    else:
        df["Vendor"] = None

    df["Vendor"] = df["Vendor"].astype(str).str.strip()
    df["Vendor"] = df["Vendor"].replace(
        ["", "nan", "NaN", "NAN", "None", "NONE", "NULL", "0"], None
    )
    if desc_col:
        df["Vendor"] = df["Vendor"].fillna(df_raw[desc_col])
    df["Vendor"] = df["Vendor"].fillna("UNKNOWN VENDOR")

    df["Amount"] = clean_amount(df_raw[amount_col])
    df = df.dropna(subset=["Amount"])

    control_total = float(df["Amount"].sum())

    df["Vendor_Norm"] = df["Vendor"].apply(normalize_vendor)
    df["Company"] = company_label

    vendor_agg = (
        df.groupby("Vendor_Norm", as_index=False)
        .agg(Net_Spend=("Amount", "sum"), Txn=("Amount", "count"))
        .sort_values("Net_Spend", ascending=False)
    )
    vendor_agg["Company"] = company_label

    vendor_agg["Is_Related_Party"] = vendor_agg["Vendor_Norm"].apply(
        lambda v: is_related_party(v, other_company_names_norm)
    )

    taxonomy_rows = vendor_agg["Vendor_Norm"].apply(
        lambda v: pd.Series(get_taxonomy(v), index=["L0", "L1", "L2", "Tier"])
    )
    vendor_agg = pd.concat([vendor_agg, taxonomy_rows], axis=1)

    agg_total = float(vendor_agg["Net_Spend"].sum())
    variance = round(control_total - agg_total, 2)
    status = "RECONCILED" if variance == 0 else "VARIANCE_DETECTED"

    return vendor_agg, control_total, agg_total, variance, status


# ─────────────────────────────────────────────
# OVERLAP DETECTION
# ─────────────────────────────────────────────

def detect_overlaps(df_a, df_b):
    path1 = []
    path2 = []

    eligible_a = df_a[
        (~df_a["Vendor_Norm"].isin(EXCLUDE_FROM_OVERLAP)) &
        (~df_a["Is_Related_Party"])
    ]
    eligible_b = df_b[
        (~df_b["Vendor_Norm"].isin(EXCLUDE_FROM_OVERLAP)) &
        (~df_b["Is_Related_Party"])
    ]

    vendors_a = set(eligible_a["Vendor_Norm"].unique())
    vendors_b = set(eligible_b["Vendor_Norm"].unique())
    common_vendors = vendors_a & vendors_b

    # Path 1 — same vendor both sides
    for vendor in common_vendors:
        row_a = eligible_a[eligible_a["Vendor_Norm"] == vendor].iloc[0]
        row_b = eligible_b[eligible_b["Vendor_Norm"] == vendor].iloc[0]
        spend_a = float(row_a["Net_Spend"])
        spend_b = float(row_b["Net_Spend"])
        combined = spend_a + spend_b
        tier = int(row_a["Tier"]) if pd.notna(row_a["Tier"]) else 4
        l1 = row_a["L1"]

        dep_group, dep_order, gate_note = get_dependency(l1)

        path1.append({
            "Path": "Path 1 — Same Supplier",
            "Vendor": vendor,
            "L1_Category": l1,
            "Tier": tier,
            "Dependency_Group": dep_group,
            "Dependency_Order": dep_order,
            "Gate_Note": gate_note,
            "Spend_Company_A": round(spend_a, 2),
            "Spend_Company_B": round(spend_b, 2),
            "Combined_Spend": round(combined, 2),
            "Action": f"Consolidate contracts — negotiate combined volume deal for {vendor}",
            "Priority": f"Tier {tier}"
        })

    # Path 2 — same L1 category, different vendors
    categories_a = set(eligible_a["L1"].unique()) - {"Unknown"}
    categories_b = set(eligible_b["L1"].unique()) - {"Unknown"}
    shared_categories = categories_a & categories_b

    for category in shared_categories:
        vendors_in_cat_a = eligible_a[
            (eligible_a["L1"] == category) &
            (~eligible_a["Vendor_Norm"].isin(common_vendors))
        ]["Vendor_Norm"].tolist()

        vendors_in_cat_b = eligible_b[
            (eligible_b["L1"] == category) &
            (~eligible_b["Vendor_Norm"].isin(common_vendors))
        ]["Vendor_Norm"].tolist()

        if not vendors_in_cat_a or not vendors_in_cat_b:
            continue

        spend_a = float(eligible_a[eligible_a["L1"] == category]["Net_Spend"].sum())
        spend_b = float(eligible_b[eligible_b["L1"] == category]["Net_Spend"].sum())
        combined = spend_a + spend_b

        tier_vals = eligible_a[eligible_a["L1"] == category]["Tier"].dropna()
        tier = int(tier_vals.iloc[0]) if len(tier_vals) > 0 else 4

        dep_group, dep_order, gate_note = get_dependency(category)

        path2.append({
            "Path": "Path 2 — Migration Decision",
            "L1_Category": category,
            "Tier": tier,
            "Dependency_Group": dep_group,
            "Dependency_Order": dep_order,
            "Gate_Note": gate_note,
            "Vendors_Company_A": ", ".join(vendors_in_cat_a[:3]),
            "Vendors_Company_B": ", ".join(vendors_in_cat_b[:3]),
            "Spend_Company_A": round(spend_a, 2),
            "Spend_Company_B": round(spend_b, 2),
            "Combined_Spend": round(combined, 2),
            "Action": f"Migration decision required — choose winner in {category}",
            "Priority": f"Tier {tier}"
        })

    # Sort by dependency order (not just tier) — this is the key upgrade
    path1_sorted = sorted(path1, key=lambda x: (x["Dependency_Order"], -x["Combined_Spend"]))
    path2_sorted = sorted(path2, key=lambda x: (x["Dependency_Order"], -x["Combined_Spend"]))

    for i, row in enumerate(path1_sorted):
        row["Sequence_Rank"] = i + 1
    for i, row in enumerate(path2_sorted):
        row["Sequence_Rank"] = i + 1

    return path1_sorted, path2_sorted


# ─────────────────────────────────────────────
# CONSOLIDATION PLAN — DEPENDENCY-AWARE
# ─────────────────────────────────────────────

def generate_consolidation_plan(path1, path2):
    plan = []
    all_items = path1 + path2

    # Sort by dependency order — the encoded operator logic
    all_items_sorted = sorted(
        all_items,
        key=lambda x: (x.get("Dependency_Order", 19), -x.get("Combined_Spend", 0))
    )

    for i, item in enumerate(all_items_sorted):
        dep_order = item.get("Dependency_Order", 19)
        gate_note = item.get("Gate_Note", "")
        window = get_window(dep_order)

        if item["Path"].startswith("Path 1"):
            action = (
                f"Consolidate {item['Vendor']} contracts — "
                f"pull MSA and order forms from both entities, negotiate combined volume pricing. "
                f"{gate_note}"
            )
        else:
            action = (
                f"Migration decision: {item['L1_Category']} — "
                f"evaluate {item.get('Vendors_Company_A', '')} vs {item.get('Vendors_Company_B', '')} "
                f"on usage, switching cost, and renewal proximity. "
                f"{gate_note}"
            )

        plan.append({
            "Sequence": i + 1,
            "Window": window,
            "Dependency_Group": item.get("Dependency_Group", ""),
            "Path": item["Path"],
            "Category": item.get("L1_Category", ""),
            "Vendor_or_Category": item.get("Vendor", item.get("L1_Category", "")),
            "Tier": item.get("Tier", 4),
            "Combined_Spend": item.get("Combined_Spend", 0),
            "Action": action,
            "Dependency_Note": gate_note,
            "Renewal_Note": "Renewal date sequencing requires contract data — not yet available"
        })

    return plan


# ─────────────────────────────────────────────
# MAIN ENTRY POINT
# ─────────────────────────────────────────────

def run_velocity_engine(file_path_a, file_path_b, filename_a=None, filename_b=None):
    company_name_a = company_name_from_filename(filename_a) if filename_a else ""
    company_name_b = company_name_from_filename(filename_b) if filename_b else ""
    # Related-party billing can appear on either side of the deal, so both
    # company names are checked against both companies' vendor lists.
    both_company_names = [n for n in [company_name_a, company_name_b] if n]

    df_a, ctrl_a, agg_a, var_a, status_a = process_single_company(
        file_path_a, "A", other_company_names_norm=both_company_names
    )
    df_b, ctrl_b, agg_b, var_b, status_b = process_single_company(
        file_path_b, "B", other_company_names_norm=both_company_names
    )

    if status_a != "RECONCILED" or status_b != "RECONCILED":
        return {
            "status": "STOPPED",
            "reason": (
                f"Reconciliation failed. "
                f"Company A: {status_a} (variance {var_a}). "
                f"Company B: {status_b} (variance {var_b}). "
                f"Fix data before proceeding."
            ),
            "control": {
                "company_a": {
                    "control_total": ctrl_a,
                    "aggregated_total": agg_a,
                    "variance": var_a,
                    "status": status_a
                },
                "company_b": {
                    "control_total": ctrl_b,
                    "aggregated_total": agg_b,
                    "variance": var_b,
                    "status": status_b
                },
            }
        }

    combined_total = ctrl_a + ctrl_b
    path1, path2 = detect_overlaps(df_a, df_b)
    plan = generate_consolidation_plan(path1, path2)

    non_related_a = df_a[~df_a["Is_Related_Party"]]
    non_related_b = df_b[~df_b["Is_Related_Party"]]

    top_a = df_to_records(non_related_a.head(10)[["Vendor_Norm", "Net_Spend", "Txn", "L1", "Tier"]])
    top_b = df_to_records(non_related_b.head(10)[["Vendor_Norm", "Net_Spend", "Txn", "L1", "Tier"]])

    related_party_flagged_a = df_to_records(
        df_a[df_a["Is_Related_Party"]][["Vendor_Norm", "Net_Spend", "Txn", "L1", "Tier"]]
    )
    related_party_flagged_b = df_to_records(
        df_b[df_b["Is_Related_Party"]][["Vendor_Norm", "Net_Spend", "Txn", "L1", "Tier"]]
    )

    path1_spend = sum(r["Combined_Spend"] for r in path1)
    path2_spend = sum(r["Combined_Spend"] for r in path2)

    # Gate summary — what must be decided first
    gate_items = [
        item for item in plan
        if item.get("Dependency_Group") == "Rule1_Gate"
    ]

    return {
        "status": "RECONCILED",
        "control": {
            "company_a": {
                "control_total": round(ctrl_a, 2),
                "aggregated_total": round(agg_a, 2),
                "variance": var_a,
                "status": status_a,
                "vendor_count": len(df_a)
            },
            "company_b": {
                "control_total": round(ctrl_b, 2),
                "aggregated_total": round(agg_b, 2),
                "variance": var_b,
                "status": status_b,
                "vendor_count": len(df_b)
            },
            "combined_total": round(combined_total, 2)
        },
        "overlap_summary": {
            "path1_count": len(path1),
            "path2_count": len(path2),
            "path1_combined_spend": round(path1_spend, 2),
            "path2_combined_spend": round(path2_spend, 2),
            "total_overlap_spend": round(path1_spend + path2_spend, 2)
        },
        "gate_decisions": gate_items,
        "path1_overlaps": path1,
        "path2_overlaps": path2,
        "consolidation_plan": plan,
        "top_vendors_a": top_a,
        "top_vendors_b": top_b,
        "related_party_flagged_a": related_party_flagged_a,
        "related_party_flagged_b": related_party_flagged_b,
        "dependency_model": {
            "rule1": "Workspace + SSO + Endpoint Security gates everything — decide first",
            "rule2": "ERP follows Workspace + SSO decision",
            "rule3": "CRM follows ERP — triggers full GTM cascade",
            "rule4": "Cloud Infrastructure is a parallel cascade — one decision dominoes DevOps, Observability, Data",
            "rule5": "GTM cascades from CRM in three waves: Lead gen → Marketing → Post-sales",
            "rule6": "Tier 4 acquirer default — no migration decision needed, just execution"
        },
        "limitation_note": (
            "Consolidation plan sequenced by operator dependency logic (6 rules). "
            "Renewal-date sequencing requires contract data (Agent 2 — not yet built). "
            "Flag this explicitly when demoing."
        )
    }
