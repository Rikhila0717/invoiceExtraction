"""
FastAPI server — the HTTP bridge between n8n and the invoice processing pipeline.

Endpoints:
    POST /api/process   — accepts a PDF file (+ metadata), runs the full pipeline.
    GET  /api/result/{job_id} — retrieve a stored job result.
    GET  /api/health     — liveness probe for Docker.
    GET  /                — simple status page.
"""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse

from src.config import EXCEL_PATH
from src.excel_loader import VendorContractData
from src.job_store import JobStatus, JobStore
from src.pipeline import process_invoice

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="StackBirds Invoice Agent API",
    version="1.0.0",
    description="AI-powered invoice extraction, validation, and decision API.",
)

store = JobStore()

ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".tiff", ".bmp"}


def _load_contract_data() -> VendorContractData:
    if not EXCEL_PATH.exists():
        raise HTTPException(
            status_code=500,
            detail=f"Reference Excel file not found at {EXCEL_PATH}",
        )
    return VendorContractData(str(EXCEL_PATH))


# ── Routes ────────────────────────────────────────────────────────────────


@app.get("/", response_class=HTMLResponse)
async def index():
    return """
    <html>
    <head><title>StackBirds Invoice Agent</title></head>
    <body style="font-family:sans-serif;max-width:600px;margin:4rem auto;text-align:center;">
        <h1>StackBirds Invoice Agent API</h1>
        <p>The pipeline is running. Use <code>POST /api/process</code> to submit an invoice.</p>
        <p><a href="/docs">Interactive API docs (Swagger)</a></p>
    </body>
    </html>
    """


@app.get("/api/health")
async def health():
    return {"status": "ok"}


@app.post("/api/process")
async def process(
    file: UploadFile = File(...),
    user_email: str = Form(""),
    email_subject: str = Form(""),
):
    """
    Accept a PDF/image file, run the full invoice pipeline, and return the result.

    n8n sends the Gmail attachment here after the user confirms processing.
    """
    suffix = Path(file.filename or "unknown").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unsupported file type '{suffix}'. "
                f"Accepted: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
            ),
        )

    contents = await file.read()
    if not contents:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(contents)
        tmp_path = Path(tmp.name)

    job = store.create(
        user_email=user_email,
        filename=file.filename or "unknown",
        file_path=str(tmp_path),
    )

    try:
        store.update_status(job.job_id, JobStatus.PROCESSING)

        contract_data = _load_contract_data()
        result = process_invoice(tmp_path, contract_data)
        result_dict = result.model_dump()

        status = result.decision.status.value
        if status == "INVALID":
            store.update_status(job.job_id, JobStatus.INVALID, result=result_dict)
        else:
            store.update_status(job.job_id, JobStatus.COMPLETE, result=result_dict)

        return JSONResponse(
            content={
                "job_id": job.job_id,
                "status": status,
                "result": result_dict,
            }
        )

    except Exception as e:
        logger.exception("Pipeline failed for job %s", job.job_id)
        store.update_status(job.job_id, JobStatus.FAILED, error=str(e))
        raise HTTPException(status_code=500, detail=f"Pipeline error: {e}")

    finally:
        tmp_path.unlink(missing_ok=True)


@app.get("/api/result/{job_id}")
async def get_result(job_id: str):
    """Retrieve a stored job result by ID (used for dashboard deep-linking)."""
    job = store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
    return job.model_dump()
