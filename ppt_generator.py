import pandas as pd
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.enum.text import PP_ALIGN

EXCEL_FILE = "valoris_spend_cube_output.xlsx"
OUTPUT_PPT = "valoris_cxo_pack.pptx"

prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)

def fmt_money(x):
    try:
        return f"${x/1_000_000:.1f}M"
    except:
        return str(x)

def fmt_pct(x):
    try:
        return f"{x:.1f}%"
    except:
        return str(x)

def add_title(slide, title, subtitle=None):
    box = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.2), Inches(0.6))
    tf = box.text_frame
    tf.text = title
    tf.paragraphs[0].font.size = Pt(30)
    tf.paragraphs[0].font.bold = True

    if subtitle:
        sub = slide.shapes.add_textbox(Inches(0.55), Inches(0.95), Inches(12), Inches(0.4))
        stf = sub.text_frame
        stf.text = subtitle
        stf.paragraphs[0].font.size = Pt(14)

def add_bullets(slide, bullets, x=0.7, y=1.4, w=12, h=5):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True

    for i, bullet in enumerate(bullets):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = bullet
        p.font.size = Pt(18)
        p.space_after = Pt(10)

def add_table(slide, df, x, y, w, h, max_rows=8):
    df = df.head(max_rows).copy()
    rows, cols = df.shape
    table = slide.shapes.add_table(rows + 1, cols, Inches(x), Inches(y), Inches(w), Inches(h)).table

    for c, col in enumerate(df.columns):
        table.cell(0, c).text = str(col)
        table.cell(0, c).text_frame.paragraphs[0].font.bold = True
        table.cell(0, c).text_frame.paragraphs[0].font.size = Pt(10)

    for r in range(rows):
        for c in range(cols):
            val = df.iloc[r, c]
            if isinstance(val, float):
                val = round(val, 2)
            table.cell(r + 1, c).text = str(val)
            table.cell(r + 1, c).text_frame.paragraphs[0].font.size = Pt(9)

def read_sheet(name):
    return pd.read_excel(EXCEL_FILE, sheet_name=name)

qa = read_sheet("QA_Control")
exec_insights = read_sheet("Executive_Insights")
category_summary = read_sheet("Category_Summary")
concentration = read_sheet("Concentration")
risk_summary = read_sheet("Risk_Summary")
opportunity_summary = read_sheet("Opportunity_Summary")
top10 = read_sheet("Top10_Overall")
category_deep = read_sheet("Category_Deep_Dive")

# Slide 1
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_title(slide, "Valoris CxO Spend Intelligence Pack", "Audit-controlled procurement intelligence output")

# Slide 2 — QA
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_title(slide, "Control Total Reconciliation")
add_table(slide, qa, 0.8, 1.4, 11.8, 3.5, max_rows=10)

# Slide 3 — Executive Insights
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_title(slide, "Executive Insights")
bullets = []
for _, row in exec_insights.head(6).iterrows():
    bullets.append(f"{row['Priority']}: {row['Insight_Headline']} — {row['Evidence']}")
add_bullets(slide, bullets)

# Slide 4 — Category Summary
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_title(slide, "Spend by Category")
add_table(slide, category_summary, 0.7, 1.2, 12, 4.8, max_rows=10)

# Slide 5 — Concentration
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_title(slide, "Vendor Concentration")
add_table(slide, concentration, 1.0, 1.5, 7.5, 2.5, max_rows=5)
add_bullets(slide, [
    "High concentration indicates strong negotiation focus.",
    "Top vendor groups should be reviewed first for commercial leverage.",
], x=1.0, y=4.4, w=11, h=1.5)

# Slide 6 — Risk Summary
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_title(slide, "Risk Segmentation")
add_table(slide, risk_summary, 0.8, 1.3, 12, 4.6, max_rows=10)

# Slide 7 — Opportunity Summary
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_title(slide, "Actionable Opportunity Areas")
add_table(slide, opportunity_summary, 0.8, 1.3, 12, 4.6, max_rows=10)

# Slide 8 — Top Vendors
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_title(slide, "Top 10 Vendors")
cols = ["Vendor_Norm", "Primary_Category", "Net_Spend", "Risk_Flag", "Priority"]
add_table(slide, top10[cols], 0.4, 1.1, 12.6, 5.7, max_rows=10)

# Slide 9 — Category Deep Dive
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_title(slide, "Category Deep Dive")
cols = [
    "Primary_Category",
    "Category_Spend",
    "Category_Share_%",
    "Vendor_Count",
    "Top5_Vendor_Share_%",
    "Primary_Risk_Signal"
]
add_table(slide, category_deep[cols], 0.3, 1.1, 12.8, 5.7, max_rows=8)

# Slide 10 — Recommended Management Actions
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_title(slide, "Recommended Management Actions")
bullets = [
    "Prioritize strategic supplier reviews for high-spend vendors.",
    "Launch category-level reviews where concentration is material.",
    "Rationalize fragmented tail suppliers to reduce vendor complexity.",
    "Investigate credit-heavy suppliers and strengthen invoice controls.",
    "Clean inactive and zero-net vendor records from the supplier base."
]
add_bullets(slide, bullets)

prs.save(OUTPUT_PPT)

print("PowerPoint created:", OUTPUT_PPT)
