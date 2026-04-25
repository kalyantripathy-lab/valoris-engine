import pandas as pd
import re
import sys
import os

# =====================================================
# VALORIS GENERIC SPEND INTELLIGENCE ENGINE
# No client-specific dependency
# Works with mapped / semi-standard GL, AP, spend, bank files
# =====================================================

# -----------------------------
# INPUT FILE
# -----------------------------
if len(sys.argv) < 2:
    print("Usage:")
    print("python3 main.py <input_excel_or_csv_file>")
    print("")
    print("Example:")
    print("python3 main.py sample_gl.xlsx")
    sys.exit(1)

INPUT_FILE = sys.argv[1]
OUTPUT_FILE = "valoris_spend_cube_output.xlsx"

# -----------------------------
# COLUMN ALIASES
# -----------------------------
COLUMN_ALIASES = {
    "Vendor": [
        "vendor", "vendor name", "supplier", "supplier name",
        "name", "payee", "beneficiary", "merchant"
    ],
    "Amount": [
        "amount", "net amount", "transaction amount", "value",
        "debit/credit amount", "base amount", "functional amount"
    ],
    "Date": [
        "date", "posting date", "voucher date", "transaction date",
        "document date", "invoice date", "gl date"
    ],
    "Account": [
        "account", "gl account", "account code", "account name",
        "ledger account", "nominal account"
    ],
    "Description": [
        "description", "memo", "narration", "details",
        "transaction description", "reference"
    ],
    "Category": [
        "category", "l1 category", "primary category",
        "spend category", "expense category"
    ],
    "Entity": [
        "entity", "subsidiary", "company", "company name",
        "legal entity", "business unit"
    ],
    "Currency": [
        "currency", "currency code", "transaction currency"
    ]
}

BAD_VENDOR_PATTERNS = [
    "CREDIT CARD",
    "AP CREDIT CARD",
    "PAYROLL",
    "REIMBURSEMENT",
    "CLEARING"
]

LEGAL_SUFFIXES = [
    "PVT LTD", "PRIVATE LIMITED", "LTD", "LIMITED",
    "INC", "LLC", "GMBH", "AG", "BV", "SA", "PLC",
    "CORP", "CORPORATION", "CO", "COMPANY"
]

# -----------------------------
# HELPERS
# -----------------------------
def normalize_col(col):
    return str(col).strip().lower().replace("_", " ")

def find_column(df, target):
    normalized_cols = {normalize_col(c): c for c in df.columns}

    for alias in COLUMN_ALIASES[target]:
        alias_norm = normalize_col(alias)
        if alias_norm in normalized_cols:
            return normalized_cols[alias_norm]

    for col_norm, original_col in normalized_cols.items():
        for alias in COLUMN_ALIASES[target]:
            if alias in col_norm:
                return original_col

    return None

def load_file(path):
    ext = os.path.splitext(path)[1].lower()

    if ext == ".csv":
        return pd.read_csv(path)

    if ext in [".xlsx", ".xls"]:
        sheets = pd.read_excel(path, sheet_name=None)

        # Pick sheet with most usable rows
        best_sheet = None
        best_rows = -1

        for sheet_name, sheet_df in sheets.items():
            non_empty_rows = sheet_df.dropna(how="all").shape[0]
            if non_empty_rows > best_rows:
                best_rows = non_empty_rows
                best_sheet = sheet_name

        print("Selected sheet:", best_sheet)
        return sheets[best_sheet]

    raise ValueError("Unsupported file type. Use .xlsx, .xls, or .csv")

def clean_amount(series):
    return (
        series.astype(str)
        .str.replace(",", "", regex=False)
        .str.replace("$", "", regex=False)
        .str.replace("€", "", regex=False)
        .str.replace("£", "", regex=False)
        .str.replace("(", "-", regex=False)
        .str.replace(")", "", regex=False)
        .str.strip()
        .replace(["nan", "None", ""], None)
        .astype(float)
    )

def normalize_vendor(name):
    name = str(name).upper()
    name = re.sub(r"[^A-Z0-9 ]", " ", name)

    for suffix in LEGAL_SUFFIXES:
        name = re.sub(rf"\b{suffix}\b", "", name)

    return re.sub(r"\s+", " ", name).strip()

def infer_category(account, description):
    text = f"{account} {description}".upper()

    if any(x in text for x in ["AWS", "SOFTWARE", "CLOUD", "SAAS", "IT", "TECH", "LICENSE"]):
        return "Information Technology"

    if any(x in text for x in ["LEGAL", "CONSULT", "ADVISORY", "AUDIT", "TAX", "PROFESSIONAL"]):
        return "Professional Services"

    if any(x in text for x in ["TRAVEL", "HOTEL", "FLIGHT", "AIR", "TAXI", "UBER", "MEAL"]):
        return "Travel & Entertainment"

    if any(x in text for x in ["MARKETING", "ADVERTISING", "PR", "EVENT", "MEDIA"]):
        return "Marketing"

    if any(x in text for x in ["RENT", "FACILITY", "OFFICE", "UTILITIES", "ELECTRICITY"]):
        return "Facilities"

    if any(x in text for x in ["BANK", "FEE", "INSURANCE", "TAX", "INTEREST"]):
        return "Non Procurable"

    return "General Services"

# -----------------------------
# LOAD DATA
# -----------------------------
raw_df = load_file(INPUT_FILE)
raw_df = raw_df.dropna(how="all").copy()

# -----------------------------
# MAP COLUMNS
# -----------------------------
vendor_col = find_column(raw_df, "Vendor")
amount_col = find_column(raw_df, "Amount")
date_col = find_column(raw_df, "Date")
account_col = find_column(raw_df, "Account")
description_col = find_column(raw_df, "Description")
category_col = find_column(raw_df, "Category")
entity_col = find_column(raw_df, "Entity")
currency_col = find_column(raw_df, "Currency")

if amount_col is None:
    raise ValueError("Amount column not found. Please include a column like Amount / Net Amount / Transaction Amount.")

if vendor_col is None and description_col is None:
    raise ValueError("Vendor or Description column not found. At least one is required.")

# -----------------------------
# STANDARDIZE INPUT
# -----------------------------
df = pd.DataFrame()

df["Vendor"] = raw_df[vendor_col] if vendor_col else raw_df[description_col]
df["Amount"] = clean_amount(raw_df[amount_col])
df["Date"] = pd.to_datetime(raw_df[date_col], errors="coerce") if date_col else pd.NaT
df["Account"] = raw_df[account_col] if account_col else "UNMAPPED_ACCOUNT"
df["Description"] = raw_df[description_col] if description_col else ""
df["Entity"] = raw_df[entity_col] if entity_col else "UNMAPPED_ENTITY"
df["Currency"] = raw_df[currency_col] if currency_col else "UNMAPPED_CURRENCY"

if category_col:
    df["Primary_Category_Source"] = raw_df[category_col]
else:
    df["Primary_Category_Source"] = df.apply(
        lambda r: infer_category(r["Account"], r["Description"]),
        axis=1
    )

df = df.dropna(subset=["Amount"])
df["Vendor"] = df["Vendor"].ffill().fillna("UNKNOWN_VENDOR")
df["Vendor_Norm"] = df["Vendor"].apply(normalize_vendor)
df["Vendor_Norm"] = df["Vendor_Norm"].replace("", "UNKNOWN_VENDOR")

ORIGINAL_GL = df["Amount"].sum()

# -----------------------------
# REMOVE BAD / NON-ANALYTIC VENDORS
# UNKNOWN is retained
# -----------------------------
pattern = "|".join(BAD_VENDOR_PATTERNS)

bad_rows = df[df["Vendor_Norm"].str.contains(pattern, case=False, na=False)].copy()
BAD_SPEND = bad_rows["Amount"].sum()

df_clean = df[~df["Vendor_Norm"].str.contains(pattern, case=False, na=False)].copy()
CLEAN_GL = df_clean["Amount"].sum()

# -----------------------------
# VENDOR CUBE
# -----------------------------
vendor_summary = (
    df_clean
    .groupby("Vendor_Norm", as_index=False)
    .agg(
        Net_Spend=("Amount", "sum"),
        Transaction_Count=("Amount", "count")
    )
)

vendor_category = (
    df_clean
    .groupby(["Vendor_Norm", "Primary_Category_Source"], as_index=False)
    .agg(Net_Spend=("Amount", "sum"))
)

vendor_category["Abs"] = vendor_category["Net_Spend"].abs()

primary = (
    vendor_category
    .sort_values(["Vendor_Norm", "Abs"], ascending=[True, False])
    .drop_duplicates("Vendor_Norm")
    [["Vendor_Norm", "Primary_Category_Source"]]
    .rename(columns={"Primary_Category_Source": "Primary_Category"})
)

vendor_summary = vendor_summary.merge(primary, on="Vendor_Norm", how="left")
vendor_summary["Primary_Category"] = vendor_summary["Primary_Category"].fillna("Unmapped")
vendor_summary = vendor_summary.sort_values("Net_Spend", ascending=False)

# -----------------------------
# PARETO RISK MODEL
# -----------------------------
positive_vendors = vendor_summary[vendor_summary["Net_Spend"] > 0].copy()
positive_vendors = positive_vendors.sort_values("Net_Spend", ascending=False)

total_positive = positive_vendors["Net_Spend"].sum()

positive_vendors["Spend_%"] = positive_vendors["Net_Spend"] / total_positive * 100
positive_vendors["Cum_Spend"] = positive_vendors["Net_Spend"].cumsum()
positive_vendors["Cum_%"] = positive_vendors["Cum_Spend"] / total_positive * 100

positive_vendors["Risk_Flag"] = "TAIL_VENDOR"
positive_vendors.loc[positive_vendors["Cum_%"] <= 80, "Risk_Flag"] = "CORE_VENDOR"
positive_vendors.loc[positive_vendors["Cum_%"] <= 50, "Risk_Flag"] = "STRATEGIC_VENDOR"

vendor_summary = vendor_summary.merge(
    positive_vendors[["Vendor_Norm", "Spend_%", "Cum_%", "Risk_Flag"]],
    on="Vendor_Norm",
    how="left"
)

vendor_summary["Risk_Flag"] = vendor_summary["Risk_Flag"].fillna("TAIL_VENDOR")
vendor_summary["Spend_%"] = vendor_summary["Spend_%"].fillna(0)
vendor_summary["Cum_%"] = vendor_summary["Cum_%"].fillna(0)

vendor_summary.loc[
    vendor_summary["Vendor_Norm"].str.contains("UNKNOWN", case=False, na=False),
    "Risk_Flag"
] = "DATA_QUALITY_UNKNOWN_VENDOR"

vendor_summary.loc[
    vendor_summary["Net_Spend"] < 0,
    "Risk_Flag"
] = "CREDIT_NEGATIVE_VENDOR"

vendor_summary.loc[
    vendor_summary["Net_Spend"] == 0,
    "Risk_Flag"
] = "ZERO_NET_VENDOR"

# -----------------------------
# OPPORTUNITY / ACTION / PRIORITY
# -----------------------------
vendor_summary["Opportunity_Flag"] = "NONE"

vendor_summary.loc[vendor_summary["Risk_Flag"] == "STRATEGIC_VENDOR", "Opportunity_Flag"] = "NEGOTIATION_LEVERAGE"
vendor_summary.loc[vendor_summary["Risk_Flag"] == "CORE_VENDOR", "Opportunity_Flag"] = "RATE_OPTIMIZATION"
vendor_summary.loc[vendor_summary["Risk_Flag"] == "TAIL_VENDOR", "Opportunity_Flag"] = "TAIL_CONSOLIDATION"
vendor_summary.loc[vendor_summary["Risk_Flag"] == "CREDIT_NEGATIVE_VENDOR", "Opportunity_Flag"] = "CREDIT_LEAKAGE"
vendor_summary.loc[vendor_summary["Risk_Flag"] == "DATA_QUALITY_UNKNOWN_VENDOR", "Opportunity_Flag"] = "DATA_FIX"
vendor_summary.loc[vendor_summary["Risk_Flag"] == "ZERO_NET_VENDOR", "Opportunity_Flag"] = "CLOSE_VENDOR"

def map_action(flag):
    actions = {
        "NEGOTIATION_LEVERAGE": "Review top suppliers for concentration, contract exposure, and commercial leverage.",
        "RATE_OPTIMIZATION": "Benchmark core suppliers and review pricing / rate-card consistency.",
        "TAIL_CONSOLIDATION": "Review long-tail suppliers for rationalization and process simplification.",
        "CREDIT_LEAKAGE": "Investigate credits, reversals, refunds, and billing process issues.",
        "DATA_FIX": "Resolve vendor master data gaps and improve supplier identification.",
        "CLOSE_VENDOR": "Review zero-net activity and close inactive vendor records where appropriate."
    }
    return actions.get(flag, "No immediate action.")

vendor_summary["Recommended_Action"] = vendor_summary["Opportunity_Flag"].apply(map_action)

def assign_priority(row):
    if row["Risk_Flag"] == "STRATEGIC_VENDOR":
        return "HIGH"
    if row["Risk_Flag"] == "CORE_VENDOR":
        return "MEDIUM"
    if row["Risk_Flag"] in ["CREDIT_NEGATIVE_VENDOR", "DATA_QUALITY_UNKNOWN_VENDOR"]:
        return "REVIEW"
    return "LOW"

vendor_summary["Priority"] = vendor_summary.apply(assign_priority, axis=1)

# -----------------------------
# SUMMARIES
# -----------------------------
category_summary = (
    vendor_summary
    .groupby("Primary_Category", as_index=False)
    .agg(Net_Spend=("Net_Spend", "sum"))
)

category_summary["Share_%"] = category_summary["Net_Spend"] / CLEAN_GL * 100
category_summary = category_summary.sort_values("Net_Spend", ascending=False)

top10 = vendor_summary.head(10)
top20 = vendor_summary.head(20)

top10_spend = vendor_summary.head(10)["Net_Spend"].sum()
top20_spend = vendor_summary.head(20)["Net_Spend"].sum()
top50_spend = vendor_summary.head(50)["Net_Spend"].sum()

concentration = pd.DataFrame({
    "Metric": ["Top 10", "Top 20", "Top 50"],
    "Spend": [top10_spend, top20_spend, top50_spend],
    "Share_%": [
        top10_spend / CLEAN_GL * 100 if CLEAN_GL else 0,
        top20_spend / CLEAN_GL * 100 if CLEAN_GL else 0,
        top50_spend / CLEAN_GL * 100 if CLEAN_GL else 0
    ]
})

risk_summary = (
    vendor_summary
    .groupby("Risk_Flag", as_index=False)
    .agg(
        Vendor_Count=("Vendor_Norm", "count"),
        Net_Spend=("Net_Spend", "sum")
    )
)

risk_summary["Share_%"] = risk_summary["Net_Spend"] / CLEAN_GL * 100
risk_summary = risk_summary.sort_values("Net_Spend", ascending=False)

opportunity_summary = (
    vendor_summary
    .groupby("Opportunity_Flag", as_index=False)
    .agg(
        Vendor_Count=("Vendor_Norm", "count"),
        Net_Spend=("Net_Spend", "sum")
    )
)

opportunity_summary["Share_%"] = opportunity_summary["Net_Spend"] / CLEAN_GL * 100
opportunity_summary = opportunity_summary.sort_values("Net_Spend", ascending=False)

priority_summary = (
    vendor_summary
    .groupby("Priority", as_index=False)
    .agg(
        Vendor_Count=("Vendor_Norm", "count"),
        Net_Spend=("Net_Spend", "sum")
    )
)

priority_summary["Share_%"] = priority_summary["Net_Spend"] / CLEAN_GL * 100
priority_summary = priority_summary.sort_values("Net_Spend", ascending=False)

# -----------------------------
# EXECUTIVE INSIGHTS
# -----------------------------
insights = []

top10_share = concentration.loc[concentration["Metric"] == "Top 10", "Share_%"].values[0]
top_vendor = vendor_summary.iloc[0]
top_vendor_share = top_vendor["Net_Spend"] / CLEAN_GL * 100 if CLEAN_GL else 0
top_category = category_summary.iloc[0]

tail_row = risk_summary[risk_summary["Risk_Flag"] == "TAIL_VENDOR"]
credit_row = risk_summary[risk_summary["Risk_Flag"] == "CREDIT_NEGATIVE_VENDOR"]
zero_row = risk_summary[risk_summary["Risk_Flag"] == "ZERO_NET_VENDOR"]

if top10_share > 50:
    insights.append({
        "Priority": "HIGH",
        "Insight_Headline": "Supplier concentration is materially high",
        "Narrative": f"Top 10 suppliers control {top10_share:.1f}% of clean spend.",
        "Business_Impact": "Spend is concentrated in a small vendor group, increasing dependency and reducing flexibility.",
        "Recommended_Action": "Review top suppliers for concentration, contract exposure, and commercial leverage."
    })

if top_vendor_share > 10:
    insights.append({
        "Priority": "HIGH",
        "Insight_Headline": "Critical single vendor dependency identified",
        "Narrative": f"{top_vendor['Vendor_Norm']} represents {top_vendor_share:.1f}% of clean spend.",
        "Business_Impact": "Over-reliance on a single supplier may create commercial and operational exposure.",
        "Recommended_Action": "Assess supplier dependency and review mitigation options."
    })

if top_category["Share_%"] > 40:
    insights.append({
        "Priority": "HIGH",
        "Insight_Headline": "Spend concentration within a single category",
        "Narrative": f"{top_category['Primary_Category']} accounts for {top_category['Share_%']:.1f}% of clean spend.",
        "Business_Impact": "Cost exposure is concentrated in one category, requiring deeper review.",
        "Recommended_Action": "Review category-level cost drivers and supplier structure."
    })

if not tail_row.empty and tail_row["Share_%"].values[0] > 15:
    insights.append({
        "Priority": "MEDIUM",
        "Insight_Headline": "Supplier base fragmentation detected",
        "Narrative": f"{int(tail_row['Vendor_Count'].values[0])} tail vendors account for {tail_row['Share_%'].values[0]:.1f}% of clean spend.",
        "Business_Impact": "Fragmentation increases operational complexity and reduces spend visibility.",
        "Recommended_Action": "Review long-tail vendors for rationalization and governance improvement."
    })

if not credit_row.empty and credit_row["Net_Spend"].values[0] < 0:
    insights.append({
        "Priority": "REVIEW",
        "Insight_Headline": "Credit and reversal activity requires review",
        "Narrative": f"Net negative vendor spend totals {abs(credit_row['Net_Spend'].values[0]):,.0f}.",
        "Business_Impact": "Credit activity may indicate refunds, reversals, accounting adjustments, or process leakage.",
        "Recommended_Action": "Audit credit-heavy vendors and strengthen invoice / credit controls."
    })

if not zero_row.empty and zero_row["Vendor_Count"].values[0] > 0:
    insights.append({
        "Priority": "LOW",
        "Insight_Headline": "Inactive vendors present in supplier base",
        "Narrative": f"{int(zero_row['Vendor_Count'].values[0])} vendors show zero net spend.",
        "Business_Impact": "Zero-net suppliers add noise to vendor governance and reporting.",
        "Recommended_Action": "Review and close inactive vendor records where appropriate."
    })

executive_insights = pd.DataFrame(insights)

# -----------------------------
# VENDOR INSIGHTS
# -----------------------------
priority_order = {"HIGH": 1, "MEDIUM": 2, "REVIEW": 3, "LOW": 4}

vendor_insights = vendor_summary[[
    "Vendor_Norm",
    "Primary_Category",
    "Net_Spend",
    "Transaction_Count",
    "Spend_%",
    "Cum_%",
    "Risk_Flag",
    "Priority",
    "Opportunity_Flag",
    "Recommended_Action"
]].copy()

vendor_insights["Priority_Order"] = vendor_insights["Priority"].map(priority_order).fillna(9)
vendor_insights = vendor_insights.sort_values(["Priority_Order", "Net_Spend"], ascending=[True, False])
vendor_insights = vendor_insights.drop(columns=["Priority_Order"])

# -----------------------------
# CREDIT INTELLIGENCE
# -----------------------------
positive_spend = df_clean[df_clean["Amount"] > 0]["Amount"].sum()
negative_spend = df_clean[df_clean["Amount"] < 0]["Amount"].sum()
credit_intensity = abs(negative_spend) / positive_spend if positive_spend else 0

credit_intelligence = pd.DataFrame({
    "Metric": [
        "Positive Spend",
        "Negative Spend",
        "Credit Intensity %",
        "Credit Flag"
    ],
    "Value": [
        positive_spend,
        negative_spend,
        credit_intensity * 100,
        "HIGH" if credit_intensity > 0.03 else "OK"
    ]
})

# -----------------------------
# QA CONTROL
# -----------------------------
qa_control = pd.DataFrame({
    "Metric": [
        "Input File",
        "Original GL",
        "Removed Bad Vendor Spend",
        "Clean GL",
        "Vendor Cube Total",
        "Clean Control Variance",
        "Status"
    ],
    "Value": [
        INPUT_FILE,
        ORIGINAL_GL,
        BAD_SPEND,
        CLEAN_GL,
        vendor_summary["Net_Spend"].sum(),
        CLEAN_GL - vendor_summary["Net_Spend"].sum(),
        "PASS" if round(CLEAN_GL, 2) == round(vendor_summary["Net_Spend"].sum(), 2) else "FAIL"
    ]
})

# -----------------------------
# WRITE OUTPUT
# -----------------------------
with pd.ExcelWriter(OUTPUT_FILE, engine="openpyxl") as writer:
    qa_control.to_excel(writer, sheet_name="QA_Control", index=False)
    executive_insights.to_excel(writer, sheet_name="Executive_Insights", index=False)
    vendor_insights.to_excel(writer, sheet_name="Vendor_Insights", index=False)
    vendor_summary.to_excel(writer, sheet_name="Vendor_Cube", index=False)
    category_summary.to_excel(writer, sheet_name="Category_Summary", index=False)
    top10.to_excel(writer, sheet_name="Top10_Overall", index=False)
    top20.to_excel(writer, sheet_name="Top20_Overall", index=False)
    concentration.to_excel(writer, sheet_name="Concentration", index=False)
    credit_intelligence.to_excel(writer, sheet_name="Credit_Intelligence", index=False)
    risk_summary.to_excel(writer, sheet_name="Risk_Summary", index=False)
    opportunity_summary.to_excel(writer, sheet_name="Opportunity_Summary", index=False)
    priority_summary.to_excel(writer, sheet_name="Priority_Summary", index=False)
    bad_rows.to_excel(writer, sheet_name="Removed_Bad_Vendors", index=False)
    df_clean.to_excel(writer, sheet_name="Clean_GL_Data", index=False)

print("Excel output created:", OUTPUT_FILE)
print("Input file:", INPUT_FILE)
print("Original GL:", ORIGINAL_GL)
print("Removed Bad Vendor Spend:", BAD_SPEND)
print("Clean GL:", CLEAN_GL)
print("Vendor Cube Total:", vendor_summary["Net_Spend"].sum())
print("Status:", "PASS" if round(CLEAN_GL, 2) == round(vendor_summary["Net_Spend"].sum(), 2) else "FAIL")
