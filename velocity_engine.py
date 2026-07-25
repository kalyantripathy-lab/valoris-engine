import re
import pandas as pd

# ─────────────────────────────────────────────
# CONSTANTS
# ─────────────────────────────────────────────

LEGAL_SUFFIXES = [
    "LTD", "LIMITED", "PVT", "PRIVATE", "INC", "LLC", "GMBH",
    "AG", "CORP", "CO", "BV", "PLC", "SAS", "SARL", "LLP"
]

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

# Vendors that should never appear in overlap detection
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
# VELOCITY L1 TAXONOMY
# ─────────────────────────────────────────────

VENDOR_TAXONOMY = {
    # Tier 1 — ERP
    "SAP": ("Software (SaaS)", "ERP", "Enterprise ERP", 1),
    "ORACLE": ("Software (SaaS)", "ERP", "Enterprise ERP", 1),
    "NETSUITE": ("Software (SaaS)", "ERP", "Mid-Market ERP", 1),
    "WORKDAY": ("Software (SaaS)", "HRIS", "HR & Finance ERP", 1),
    "DYNAMICS": ("Software (SaaS)", "ERP", "Microsoft ERP", 1),
    "QUICKBOOKS": ("Software (SaaS)", "ERP", "SMB ERP", 1),
    "XERO": ("Software (SaaS)", "ERP", "SMB ERP", 1),
    # Tier 1 — CRM
    "SALESFORCE": ("Software (SaaS)", "CRM", "Sales CRM", 1),
    "HUBSPOT": ("Software (SaaS)", "CRM", "Marketing CRM", 1),
    "PIPEDRIVE": ("Software (SaaS)", "CRM", "Sales CRM", 1),
    "ZOHO": ("Software (SaaS)", "CRM", "SMB CRM", 1),
    # Tier 1 — CS & Support
    "ZENDESK": ("Software (SaaS)", "CS & Support", "Customer Support", 1),
    "INTERCOM": ("Software (SaaS)", "CS & Support", "Customer Messaging", 1),
    "FRESHDESK": ("Software (SaaS)", "CS & Support", "Customer Support", 1),
    "FRESHWORKS": ("Software (SaaS)", "CS & Support", "Customer Support", 1),
    # Tier 1 — Workspace
    "MICROSOFT": ("Software (SaaS)", "Workspace", "Productivity Suite", 1),
    "GOOGLE": ("Software (SaaS)", "Workspace", "Productivity Suite", 1),
    "GSUITE": ("Software (SaaS)", "Workspace", "Productivity Suite", 1),
    "ZOOM": ("Software (SaaS)", "Workspace", "Video Conferencing", 1),
    "SLACK": ("Software (SaaS)", "Workspace", "Team Messaging", 1),
    # Tier 1 — HRIS
    "BAMBOOHR": ("Software (SaaS)", "HRIS", "HR Management", 1),
    "RIPPLING": ("Software (SaaS)", "HRIS", "HR & Payroll", 1),
    "DEEL": ("Software (SaaS)", "HRIS", "Global Payroll", 1),
    "GUSTO": ("Software (SaaS)", "HRIS", "Payroll", 1),
    "DARWINBOX": ("Software (SaaS)", "HRIS", "HR Management", 1),
    "KEKA": ("Software (SaaS)", "HRIS", "HR Management", 1),
    "GREYTHR": ("Software (SaaS)", "HRIS", "HR Management", 1),
    # Tier 1 — Identity & SSO
    "OKTA": ("Software (SaaS)", "Identity & SSO", "Identity Provider", 1),
    "AUTH0": ("Software (SaaS)", "Identity & SSO", "Auth Platform", 1),
    "ONELOGIN": ("Software (SaaS)", "Identity & SSO", "SSO", 1),
    "JUMPCLOUD": ("Software (SaaS)", "Identity & SSO", "Directory & SSO", 1),
    # Tier 2 — Cloud Infrastructure
    "AMAZON": ("Cloud Spends", "Cloud Infrastructure", "Compute & Storage", 2),
    "AWS": ("Cloud Spends", "Cloud Infrastructure", "Compute & Storage", 2),
    "AZURE": ("Cloud Spends", "Cloud Infrastructure", "Compute & Storage", 2),
    "GCP": ("Cloud Spends", "Cloud Infrastructure", "Compute & Storage", 2),
    "GOOGLE CLOUD": ("Cloud Spends", "Cloud Infrastructure", "Compute & Storage", 2),
    "DIGITALOCEAN": ("Cloud Spends", "Cloud Infrastructure", "Compute & Storage", 2),
    # Tier 2 — DevOps
    "GITHUB": ("IT / R&D / Engineering", "DevOps", "Source Control & CI", 2),
    "GITLAB": ("IT / R&D / Engineering", "DevOps", "Source Control & CI", 2),
    "CIRCLECI": ("IT / R&D / Engineering", "DevOps", "CI/CD", 2),
    "DOCKER": ("IT / R&D / Engineering", "DevOps", "Containerisation", 2),
    "VERCEL": ("IT / R&D / Engineering", "DevOps", "Deployment", 2),
    "RENDER": ("IT / R&D / Engineering", "DevOps", "Deployment", 2),
    # Tier 2 — Observability
    "DATADOG": ("IT / R&D / Engineering", "Observability", "Monitoring & APM", 2),
    "SUMO LOGIC": ("IT / R&D / Engineering", "Observability", "Log Management", 2),
    "SUMOLOGIC": ("IT / R&D / Engineering", "Observability", "Log Management", 2),
    "NEW RELIC": ("IT / R&D / Engineering", "Observability", "APM", 2),
    "NEWRELIC": ("IT / R&D / Engineering", "Observability", "APM", 2),
    "GRAFANA": ("IT / R&D / Engineering", "Observability", "Dashboarding", 2),
    "PAGERDUTY": ("IT / R&D / Engineering", "Observability", "Incident Management", 2),
    "SPLUNK": ("IT / R&D / Engineering", "Observability", "SIEM & Log", 2),
    # Tier 2 — Security
    "CROWDSTRIKE": ("IT / R&D / Engineering", "Security", "Endpoint Security", 2),
    "SENTINELONE": ("IT / R&D / Engineering", "Security", "Endpoint Security", 2),
    "SNYK": ("IT / R&D / Engineering", "Security", "Application Security", 2),
    "1PASSWORD": ("IT / R&D / Engineering", "Security", "Password Management", 2),
    # Tier 3 — Marketing Automation
    "MARKETO": ("GTM", "Marketing Automation", "B2B Marketing", 3),
    "MAILCHIMP": ("GTM", "Marketing Automation", "Email Marketing", 3),
    "KLAVIYO": ("GTM", "Marketing Automation", "Email Marketing", 3),
    "BRAZE": ("GTM", "Marketing Automation", "Customer Engagement", 3),
    # Tier 3 — Revenue Intelligence
    "GONG": ("GTM", "Revenue Intelligence", "Conversation Analytics", 3),
    "CLARI": ("GTM", "Revenue Intelligence", "Revenue Forecasting", 3),
    "OUTREACH": ("GTM", "Revenue Intelligence", "Sales Engagement", 3),
    "SALESLOFT": ("GTM", "Revenue Intelligence", "Sales Engagement", 3),
    "APOLLO": ("GTM", "Revenue Intelligence", "Sales Intelligence", 3),
    "ZOOMINFO": ("GTM", "Revenue Intelligence", "Sales Intelligence", 3),
    "LUSHA": ("GTM", "Revenue Intelligence", "Sales Intelligence", 3),
    "LOOM": ("GTM", "Revenue Intelligence", "Video Messaging", 3),
    "CALENDLY": ("GTM", "Revenue Intelligence", "Scheduling", 3),
    # Tier 3 — BI & Analytics
    "TABLEAU": ("GTM", "BI & Analytics", "Data Visualisation", 3),
    "LOOKER": ("GTM", "BI & Analytics", "Data Visualisation", 3),
    "MIXPANEL": ("GTM", "BI & Analytics", "Product Analytics", 3),
    "AMPLITUDE": ("GTM", "BI & Analytics", "Product Analytics", 3),
    # Tier 4 — Project Management & Design
    "JIRA": ("Software (SaaS)", "Project Management", "Engineering PM", 4),
    "ASANA": ("Software (SaaS)", "Project Management", "Work Management", 4),
    "MONDAY": ("Software (SaaS)", "Project Management", "Work Management", 4),
    "NOTION": ("Software (SaaS)", "Project Management", "Docs & Wiki", 4),
    "CONFLUENCE": ("Software (SaaS)", "Project Management", "Docs & Wiki", 4),
    "LINEAR": ("Software (SaaS)", "Project Management", "Engineering PM", 4),
    "FIGMA": ("Software (SaaS)", "Project Management", "Design", 4),
    # Tier 4 — Finance & Procurement
    "SPENDFLO": ("Software (SaaS)", "Procurement", "SaaS Procurement", 4),
    "COUPA": ("Software (SaaS)", "Procurement", "Enterprise Procurement", 4),
    "IRONCLAD": ("Software (SaaS)", "Procurement", "Contract Management", 4),
    "DOCUSIGN": ("Software (SaaS)", "Procurement", "Contract Signing", 4),
    "BREX": ("Software (SaaS)", "Finance Ops", "Corporate Cards", 4),
    "RAMP": ("Software (SaaS)", "Finance Ops", "Corporate Cards", 4),
    "STRIPE": ("Software (SaaS)", "Finance Ops", "Payments", 4),
    # Travel
    "NAVAN": ("Software (SaaS)", "Travel & Expense", "T&E Management", 4),
    "TRAVELPERK": ("Software (SaaS)", "Travel & Expense", "T&E Management", 4),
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

    # Strip Ramp transaction prefix — extract real vendor name
    ramp_match = re.match(r'^RAMP\s+TXN\s+\d+\s+(.+)$', name)
    if ramp_match:
        name = ramp_match.group(1).strip()

    # Strip other card/reseller prefixes
    for prefix in ["V594 ", "V3862 ", "V1435 ", "V2172 ", "V2088 ", "V4212 ", "V3815 "]:
        if name.startswith(prefix):
            name = name[len(prefix):].strip()

    name = re.sub(r"^V\d{3,5}\s+", "", name)

    name = re.sub(r"[^A-Z0-9 &]", " ", name)

    for s in LEGAL_SUFFIXES:
        name = re.sub(rf"\b{s}\b", "", name)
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


def df_to_records(df):
    return df.fillna("").to_dict(orient="records")


# ─────────────────────────────────────────────
# SINGLE COMPANY PROCESSING
# ─────────────────────────────────────────────

def process_single_company(file_path, company_label):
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

    # Exclude unknown/unclassified vendors from overlap detection
    eligible_a = df_a[~df_a["Vendor_Norm"].isin(EXCLUDE_FROM_OVERLAP)]
    eligible_b = df_b[~df_b["Vendor_Norm"].isin(EXCLUDE_FROM_OVERLAP)]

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

        path1.append({
            "Path": "Path 1 — Same Supplier",
            "Vendor": vendor,
            "L1_Category": row_a["L1"],
            "Tier": tier,
            "Spend_Company_A": round(spend_a, 2),
            "Spend_Company_B": round(spend_b, 2),
            "Combined_Spend": round(combined, 2),
            "Action": "Consolidate contracts — negotiate combined volume deal",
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

        path2.append({
            "Path": "Path 2 — Migration Decision",
            "L1_Category": category,
            "Tier": tier,
            "Vendors_Company_A": ", ".join(vendors_in_cat_a[:3]),
            "Vendors_Company_B": ", ".join(vendors_in_cat_b[:3]),
            "Spend_Company_A": round(spend_a, 2),
            "Spend_Company_B": round(spend_b, 2),
            "Combined_Spend": round(combined, 2),
            "Action": "Choose winning vendor — sequence migration by renewal date",
            "Priority": f"Tier {tier}"
        })

    path1_sorted = sorted(path1, key=lambda x: (x["Tier"], -x["Combined_Spend"]))
    path2_sorted = sorted(path2, key=lambda x: (x["Tier"], -x["Combined_Spend"]))

    for i, row in enumerate(path1_sorted):
        row["Sequence_Rank"] = i + 1
    for i, row in enumerate(path2_sorted):
        row["Sequence_Rank"] = i + 1

    return path1_sorted, path2_sorted


# ─────────────────────────────────────────────
# CONSOLIDATION PLAN
# ─────────────────────────────────────────────

def generate_consolidation_plan(path1, path2):
    plan = []
    all_items = path1 + path2
    all_items_sorted = sorted(
        all_items, key=lambda x: (x.get("Tier", 4), -x.get("Combined_Spend", 0))
    )

    for i, item in enumerate(all_items_sorted):
        if item["Path"].startswith("Path 1"):
            window = "Days 1-30" if i < 3 else "Days 31-60" if i < 6 else "Days 61-90"
            action = (
                f"Initiate contract consolidation with {item['Vendor']} — "
                f"pull MSA and order forms from both entities, negotiate combined volume pricing"
            )
        else:
            window = "Days 31-60" if i < 5 else "Days 61-90"
            action = (
                f"Decide winner in {item['L1_Category']} — evaluate "
                f"{item.get('Vendors_Company_A', '')} vs {item.get('Vendors_Company_B', '')} "
                f"on usage, switching cost, and renewal proximity"
            )

        plan.append({
            "Sequence": i + 1,
            "Window": window,
            "Path": item["Path"],
            "Category": item.get("L1_Category", ""),
            "Vendor_or_Category": item.get("Vendor", item.get("L1_Category", "")),
            "Tier": item.get("Tier", 4),
            "Combined_Spend": item.get("Combined_Spend", 0),
            "Action": action,
            "Note": "Renewal date sequencing requires contract data — not yet available"
        })

    return plan


# ─────────────────────────────────────────────
# MAIN ENTRY POINT
# ─────────────────────────────────────────────

def run_velocity_engine(file_path_a, file_path_b):
    df_a, ctrl_a, agg_a, var_a, status_a = process_single_company(file_path_a, "A")
    df_b, ctrl_b, agg_b, var_b, status_b = process_single_company(file_path_b, "B")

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

    top_a = df_to_records(df_a.head(10)[["Vendor_Norm", "Net_Spend", "Txn", "L1", "Tier"]])
    top_b = df_to_records(df_b.head(10)[["Vendor_Norm", "Net_Spend", "Txn", "L1", "Tier"]])

    path1_spend = sum(r["Combined_Spend"] for r in path1)
    path2_spend = sum(r["Combined_Spend"] for r in path2)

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
        "path1_overlaps": path1,
        "path2_overlaps": path2,
        "consolidation_plan": plan,
        "top_vendors_a": top_a,
        "top_vendors_b": top_b,
        "limitation_note": (
            "Consolidation plan sequenced by Tier and spend only. "
            "Renewal-date sequencing requires contract data (Agent 2 — not yet built). "
            "Flag this explicitly when demoing."
        )
    }
