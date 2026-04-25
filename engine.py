import os
import re
import pandas as pd

COLUMN_ALIASES = {
    "Vendor": ["vendor", "vendor name", "supplier", "name", "payee"],
    "Amount": ["amount", "net amount", "value", "transaction amount"],
    "Description": ["description", "memo", "narration"],
    "Account": ["account", "gl account", "account code"],
}

BAD_VENDOR_PATTERNS = ["CREDIT CARD", "PAYROLL", "CLEARING"]

LEGAL_SUFFIXES = ["LTD", "LIMITED", "PVT", "INC", "LLC", "GMBH"]


def normalize_col(col):
    return str(col).strip().lower()


def find_column(df, target):
    for col in df.columns:
        for alias in COLUMN_ALIASES[target]:
            if alias in normalize_col(col):
                return col
    return None


def load_file(path):
    if path.endswith(".csv"):
        return pd.read_csv(path)
    return pd.read_excel(path)


def clean_amount(series):
    cleaned = (
        series.astype(str)
        .str.replace(",", "", regex=False)
        .str.replace("$", "", regex=False)
        .str.replace("(", "-", regex=False)
        .str.replace(")", "", regex=False)
        .str.replace("#REF!", "", regex=False)
        .str.replace("#VALUE!", "", regex=False)
        .str.replace("#N/A", "", regex=False)
        .str.strip()
    )
    return pd.to_numeric(cleaned, errors="coerce")


def normalize_vendor(name):
    name = str(name).upper()
    name = re.sub(r"[^A-Z0-9 ]", " ", name)

    for s in LEGAL_SUFFIXES:
        name = re.sub(rf"\b{s}\b", "", name)

    name = re.sub(r"\s+", " ", name).strip()
    return name if name else "UNKNOWN_VENDOR"


def df_to_records(df):
    return df.fillna("").to_dict(orient="records")


def run_valoris_engine(input_file_path):

    raw_df = load_file(input_file_path)
    raw_df = raw_df.dropna(how="all")

    vendor_col = find_column(raw_df, "Vendor")
    amount_col = find_column(raw_df, "Amount")
    desc_col = find_column(raw_df, "Description")
    acc_col = find_column(raw_df, "Account")

    if amount_col is None:
        raise ValueError("Amount column not found")

    if vendor_col is None and desc_col is None:
        raise ValueError("Vendor or Description column not found")

    df = pd.DataFrame()

    df["Vendor"] = raw_df[vendor_col] if vendor_col else raw_df[desc_col]
    df["Amount"] = clean_amount(raw_df[amount_col])
    df["Description"] = raw_df[desc_col] if desc_col else ""
    df["Account"] = raw_df[acc_col] if acc_col else ""

    df = df.dropna(subset=["Amount"])
    df["Vendor"] = df["Vendor"].fillna("UNKNOWN_VENDOR")
    df["Vendor_Norm"] = df["Vendor"].apply(normalize_vendor)

    ORIGINAL_GL = float(df["Amount"].sum())

    pattern = "|".join(BAD_VENDOR_PATTERNS)
    df_clean = df[~df["Vendor_Norm"].str.contains(pattern, case=False, na=False)].copy()

    CLEAN_GL = float(df_clean["Amount"].sum())

    vendor_summary = (
        df_clean.groupby("Vendor_Norm", as_index=False)
        .agg(
            Net_Spend=("Amount", "sum"),
            Txn=("Amount", "count")
        )
        .sort_values("Net_Spend", ascending=False)
    )

    VENDOR_CUBE_TOTAL = float(vendor_summary["Net_Spend"].sum())

    # POSITIVE BASE (CRITICAL FIX)
    POSITIVE_TOTAL = float(
        vendor_summary[vendor_summary["Net_Spend"] > 0]["Net_Spend"].sum()
    )

    # Share %
    if POSITIVE_TOTAL > 0:
        vendor_summary["Share_%"] = vendor_summary["Net_Spend"].apply(
            lambda x: (x / POSITIVE_TOTAL * 100) if x > 0 else 0
        )
    else:
        vendor_summary["Share_%"] = 0

    vendor_summary["Cum_%"] = vendor_summary["Share_%"].cumsum()

    # Risk
    vendor_summary["Risk_Flag"] = "TAIL"
    vendor_summary.loc[
        (vendor_summary["Net_Spend"] > 0) & (vendor_summary["Cum_%"] <= 80),
        "Risk_Flag"
    ] = "CORE"

    vendor_summary.loc[
        (vendor_summary["Net_Spend"] > 0) & (vendor_summary["Cum_%"] <= 50),
        "Risk_Flag"
    ] = "STRATEGIC"

    vendor_summary.loc[vendor_summary["Net_Spend"] < 0, "Risk_Flag"] = "CREDIT"
    vendor_summary.loc[vendor_summary["Net_Spend"] == 0, "Risk_Flag"] = "ZERO"

    # Actions
    def action(flag):
        return {
            "STRATEGIC": "Review strategic supplier concentration",
            "CORE": "Review core supplier efficiency",
            "TAIL": "Review tail supplier fragmentation",
            "CREDIT": "Audit credit or reversal activity",
            "ZERO": "Review inactive vendor record"
        }.get(flag, "Review")

    vendor_summary["Action"] = vendor_summary["Risk_Flag"].apply(action)

    # Risk Summary FIXED
    risk_summary = (
        vendor_summary.groupby("Risk_Flag", as_index=False)
        .agg(
            Vendors=("Vendor_Norm", "count"),
            Spend=("Net_Spend", "sum")
        )
    )

    risk_summary["Share_%"] = risk_summary["Spend"].apply(
        lambda x: (x / POSITIVE_TOTAL * 100) if x > 0 and POSITIVE_TOTAL != 0 else 0
    )

    # Concentration
    top10_spend = float(vendor_summary.head(10)["Net_Spend"].sum())
    top20_spend = float(vendor_summary.head(20)["Net_Spend"].sum())

    concentration = pd.DataFrame({
        "Metric": ["Top10", "Top20"],
        "Spend": [top10_spend, top20_spend],
        "Share_%": [
            top10_spend / CLEAN_GL * 100 if CLEAN_GL else 0,
            top20_spend / CLEAN_GL * 100 if CLEAN_GL else 0
        ]
    })

    # Insights
    insights = []

    top10_share = float(vendor_summary.head(10)["Share_%"].sum())

    if top10_share > 50:
        insights.append({
            "Priority": "HIGH",
            "Headline": "High supplier concentration",
            "Detail": f"Top vendors represent {top10_share:.1f}% of positive spend."
        })

    credit_vendors = vendor_summary[vendor_summary["Net_Spend"] < 0]

    if not credit_vendors.empty:
        insights.append({
            "Priority": "REVIEW",
            "Headline": "Credit activity detected",
            "Detail": f"{len(credit_vendors)} vendors show net negative spend."
        })

    return {
        "control": {
            "original_gl": ORIGINAL_GL,
            "clean_gl": CLEAN_GL,
            "vendor_cube_total": VENDOR_CUBE_TOTAL,
            "variance": CLEAN_GL - VENDOR_CUBE_TOTAL,
            "status": "PASS" if round(CLEAN_GL, 2) == round(VENDOR_CUBE_TOTAL, 2) else "FAIL"
        },
        "top_vendors": df_to_records(vendor_summary.head(10)),
        "risk_summary": df_to_records(risk_summary),
        "category_summary": df_to_records(concentration),
        "executive_insights": insights
    }
