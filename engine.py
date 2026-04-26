import re
import pandas as pd

COLUMN_ALIASES = {
    "Vendor": ["vendor", "vendor name", "supplier", "supplier name", "name", "payee", "party"],
    "Amount": ["amount", "net amount", "value", "transaction amount"],
    "Description": ["description", "memo", "narration", "details", "reference"],
}

LEGAL_SUFFIXES = ["LTD", "LIMITED", "PVT", "PRIVATE", "INC", "LLC", "GMBH", "AG", "CORP", "CO"]

MONTHS = [
    "JAN", "FEB", "MAR", "APR", "MAY", "JUN",
    "JUL", "JULY", "AUG", "SEP", "OCT", "NOV", "DEC"
]

NOISE = [
    "BAU", "INCLUDING", "SHIFT", "CHARGE", "ALLOWANCE",
    "SERVICES", "SERVICE", "INVOICE", "PAYMENT",
    "COST", "EXPENSE", "FEE", "QUALITY", "NIGHT",
    "TRANSITION", "RENDERED", "CHARGES", "FOR", "TO"
]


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


def base_clean(name):
    name = str(name).upper().strip()

    if name in ["", "NAN", "NONE", "NULL", "0"]:
        return "UNKNOWN_VENDOR"

    name = re.sub(r"[^A-Z0-9 &]", " ", name)

    if name.startswith("DENTITY"):
        name = "I" + name

    for s in LEGAL_SUFFIXES:
        name = re.sub(rf"\b{s}\b", "", name)

    for m in MONTHS:
        name = re.sub(rf"\b{m}\b", "", name)

    name = re.sub(r"\b20\d{2}\b", "", name)
    name = re.sub(r"\b\d{2}\b", "", name)

    for w in NOISE:
        name = re.sub(rf"\b{w}\b", "", name)

    name = re.sub(r"\s+", " ", name).strip()

    if name in ["", "NAN", "NONE", "NULL"]:
        return "UNKNOWN_VENDOR"

    return name


def consolidate_vendor(name):
    name = base_clean(name)

    if "IDENTITY VERIFICATION" in name:
        return "IDENTITY VERIFICATION"

    if "AWS" in name or "AMAZON WEB" in name:
        return "AWS"

    if "NEXTWEALTH" in name:
        return "NEXTWEALTH ENTREPRENEURS"

    return name


def df_to_records(df):
    return df.fillna("").to_dict(orient="records")


def run_valoris_engine(file_path):

    df_raw = pd.read_excel(file_path)
    df_raw = df_raw.dropna(how="all")

    vendor_col = find_column(df_raw, "Vendor")
    amount_col = find_column(df_raw, "Amount")
    desc_col = find_column(df_raw, "Description")

    if amount_col is None:
        raise ValueError("Amount column not found")

    if vendor_col is None and desc_col is None:
        raise ValueError("Vendor or Description column not found")

    df = pd.DataFrame()

    if vendor_col:
        df["Vendor"] = df_raw[vendor_col]
    else:
        df["Vendor"] = None

    df["Vendor"] = df["Vendor"].astype(str).str.strip()
    df["Vendor"] = df["Vendor"].replace(
        ["", "nan", "NaN", "NAN", "None", "NONE", "NULL", "0"],
        None
    )

    if desc_col:
        df["Vendor"] = df["Vendor"].fillna(df_raw[desc_col])

    df["Vendor"] = df["Vendor"].fillna("UNKNOWN_VENDOR")

    df["Amount"] = clean_amount(df_raw[amount_col])
    df = df.dropna(subset=["Amount"])

    df["Vendor_Norm"] = df["Vendor"].apply(consolidate_vendor)

    df["Vendor_Norm"] = df["Vendor_Norm"].replace(
        ["", "NAN", "NONE", "NULL"],
        "UNKNOWN_VENDOR"
    )

    ORIGINAL_GL = float(df["Amount"].sum())

    vendor_summary = (
        df.groupby("Vendor_Norm", as_index=False)
        .agg(
            Net_Spend=("Amount", "sum"),
            Txn=("Amount", "count")
        )
        .sort_values("Net_Spend", ascending=False)
    )

    VENDOR_CUBE_TOTAL = float(vendor_summary["Net_Spend"].sum())

    POSITIVE_TOTAL = float(
        vendor_summary[vendor_summary["Net_Spend"] > 0]["Net_Spend"].sum()
    )

    if POSITIVE_TOTAL > 0:
        vendor_summary["Share_%"] = vendor_summary["Net_Spend"].apply(
            lambda x: (x / POSITIVE_TOTAL * 100) if x > 0 else 0
        )
    else:
        vendor_summary["Share_%"] = 0

    vendor_summary["Cum_%"] = vendor_summary["Share_%"].cumsum()

    def risk(row):
        if row["Net_Spend"] < 0:
            return "CREDIT"
        if row["Net_Spend"] == 0:
            return "ZERO"
        if row["Share_%"] >= 10:
            return "STRATEGIC"
        if row["Cum_%"] <= 80:
            return "CORE"
        return "TAIL"

    vendor_summary["Risk_Flag"] = vendor_summary.apply(risk, axis=1)

    def action(flag):
        return {
            "STRATEGIC": "Review strategic supplier concentration",
            "CORE": "Review core supplier efficiency",
            "TAIL": "Review tail supplier fragmentation",
            "CREDIT": "Audit credit activity",
            "ZERO": "Close inactive vendors"
        }.get(flag, "Review")

    vendor_summary["Action"] = vendor_summary["Risk_Flag"].apply(action)

    risk_summary = (
        vendor_summary.groupby("Risk_Flag", as_index=False)
        .agg(
            Vendors=("Vendor_Norm", "count"),
            Spend=("Net_Spend", "sum")
        )
    )

    risk_summary["Share_%"] = risk_summary["Spend"].apply(
        lambda x: (x / POSITIVE_TOTAL * 100) if x > 0 and POSITIVE_TOTAL else 0
    )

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

    unknown_count = int((vendor_summary["Vendor_Norm"] == "UNKNOWN_VENDOR").sum())

    if unknown_count > 0:
        insights.append({
            "Priority": "REVIEW",
            "Headline": "Vendor data quality issue",
            "Detail": f"{unknown_count} vendor records could not be clearly identified."
        })

    return {
        "control": {
            "original_gl": ORIGINAL_GL,
            "vendor_cube_total": VENDOR_CUBE_TOTAL,
            "variance": ORIGINAL_GL - VENDOR_CUBE_TOTAL,
            "status": "PASS" if round(ORIGINAL_GL, 2) == round(VENDOR_CUBE_TOTAL, 2) else "FAIL"
        },
        "top_vendors": df_to_records(vendor_summary.head(10)),
        "risk_summary": df_to_records(risk_summary),
        "executive_insights": insights
    }
