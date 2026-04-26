from fastapi import FastAPI, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
import tempfile
import os
from io import BytesIO
import pandas as pd

from engine import run_valoris_engine

app = FastAPI(title="Valoris Spend Intelligence API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
def health_check():
    return {
        "status": "ok",
        "message": "Valoris API is running"
    }

@app.post("/analyze")
async def analyze_spend_file(file: UploadFile = File(...)):
    suffix = os.path.splitext(file.filename)[1]

    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name

    try:
        result = run_valoris_engine(tmp_path)
        return result
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

@app.post("/analyze-excel")
async def analyze_spend_file_excel(file: UploadFile = File(...)):
    suffix = os.path.splitext(file.filename)[1]

    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name

    try:
        result = run_valoris_engine(tmp_path)

        output = BytesIO()

        with pd.ExcelWriter(output, engine="openpyxl") as writer:
            pd.DataFrame([result.get("control", {})]).to_excel(
                writer, sheet_name="QA_Control", index=False
            )

            pd.DataFrame(result.get("executive_insights", [])).to_excel(
                writer, sheet_name="Executive_Insights", index=False
            )

            pd.DataFrame(result.get("top_vendors", [])).to_excel(
                writer, sheet_name="Vendor_Cube", index=False
            )

            pd.DataFrame(result.get("risk_summary", [])).to_excel(
                writer, sheet_name="Risk_Summary", index=False
            )

        output.seek(0)

        return StreamingResponse(
            output,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": "attachment; filename=valoris_spend_cube_report.xlsx"
            }
        )

    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
