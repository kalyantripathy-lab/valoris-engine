@app.get("/")
def health_check():
    return {
        "status": "ok",
        "product": "Velocity Integration",
        "version": "v1-diagnostic",
        "message": "Two GL files in. Overlap map and consolidation plan out."
    }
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


@app.get("/")
def health_check():
    return {
        "status": "ok",
        "product": "Velocity Integration",
        "version": "v1-diagnostic",
        "message": "Two GL files in. Overlap map and consolidation plan out."
    }


@app.post("/analyze-dual")
async def analyze_dual(
    file_a: UploadFile = File(..., description="GL file — Company A (acquirer)"),
    file_b: UploadFile = File(..., description="GL file — Company B (target)")
):
    """
    Core Velocity diagnostic endpoint.
    Accepts two GL files (Excel), runs dual-company spend cube,
    detects overlaps (Path 1 + Path 2), returns consolidation plan.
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
        result = run_velocity_engine(path_a, path_b)
        return result
    finally:
        for p in [path_a, path_b]:
            if os.path.exists(p):
                os.remove(p)


# Keep the original single-file endpoint live
# so the existing Valoris frontend does not break
@app.post("/analyze")
async def analyze_single(file: UploadFile = File(...)):
    """
    Legacy single-file endpoint — kept for Valoris frontend compatibility.
    For Velocity demos use /analyze-dual.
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
