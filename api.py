from fastapi import FastAPI, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
import tempfile
import os

from velocity_engine import run_velocity_engine

app = FastAPI(title="Velocity Integration — Diagnostic Engine API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize database schema on startup
@app.on_event("startup")
def startup_event():
    try:
        from db import init_schema
        init_schema()
        print("Database schema initialized")
    except Exception as e:
        print(f"Database init warning: {e}")


@app.get("/")
def health_check():
    return {
        "status": "ok",
        "product": "Velocity Integration",
        "version": "v1-diagnostic",
        "message": "Two GL files in. Overlap map and consolidation plan out."
    }


@app.get("/history")
def deal_history():
    """
    Return all past diagnostic runs stored in Postgres.
    This is the learning loop — every run compounds the database.
    """
    try:
        from db import get_deal_history, get_vendor_count
        deals = get_deal_history()
        vendor_count = get_vendor_count()
        return {
            "status": "ok",
            "canonical_vendor_count": vendor_count,
            "deals": deals
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.post("/analyze-dual")
async def analyze_dual(
    file_a: UploadFile = File(...),
    file_b: UploadFile = File(...)
):
    """
    Core Velocity diagnostic endpoint.
    Accepts two GL files, runs dual-company diagnostic,
    writes results to Postgres, returns overlap map and consolidation plan.
    """
    suffix_a = os.path.splitext(file_a.filename)[1]
    suffix_b = os.path.splitext(file_b.filename)[1]

    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix_a) as tmp_a:
        tmp_a.write(await file_a.read())
        path_a = tmp_a.name

    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix_b) as tmp_b:
        tmp_b.write(await file_b.read())
        path_b = tmp_b.name

    try:
        result = run_velocity_engine(
            path_a, path_b,
            filename_a=file_a.filename,
            filename_b=file_b.filename
        )

        # Write to Postgres — the learning loop
        deal_id = None
        try:
            from db import write_deal
            deal_id = write_deal(
                result,
                file_a.filename,
                file_b.filename
            )
            result["deal_id"] = deal_id
            result["persisted"] = True
        except Exception as db_error:
            result["persisted"] = False
            result["db_note"] = str(db_error)

        return result

    finally:
        for p in [path_a, path_b]:
            if os.path.exists(p):
                os.remove(p)


@app.post("/analyze")
async def analyze_single(file: UploadFile = File(...)):
    """
    Legacy single-file endpoint — kept for Valoris frontend compatibility.
    """
    from engine import run_valoris_engine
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
