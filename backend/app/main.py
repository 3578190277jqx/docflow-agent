from __future__ import annotations

import json
import os
import shutil
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from app.db import ConflictError, Database, NotFoundError
from app.models import ApprovalRequest, DocumentType, WorkflowRun
from app.parser import render_pdf_page_png
from app.workflow import DocFlowEngine

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DOCFLOW_DATA_DIR", str(BASE_DIR / "data")))
UPLOAD_DIR = DATA_DIR / "uploads"
FIXTURES_DIR = BASE_DIR / "fixtures"
EVAL_REPORT_PATH = DATA_DIR / "eval_report.json"

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

db = Database(os.getenv("DOCFLOW_DB_PATH", str(DATA_DIR / "docflow.sqlite3")))
engine = DocFlowEngine(db)

app = FastAPI(
    title="DocFlow-Agent API",
    version="0.1.0",
    description="Multimodal document extraction, deterministic validation, durable HITL approval, and MCP integration.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "docflow-agent"}


@app.get("/api/fixtures")
def list_fixtures() -> list[dict]:
    manifest = FIXTURES_DIR / "manifest.json"
    if not manifest.exists():
        return []
    return json.loads(manifest.read_text(encoding="utf-8"))


@app.post("/api/fixtures/{fixture_id}/ingest", response_model=WorkflowRun)
def ingest_fixture(fixture_id: str) -> WorkflowRun:
    manifest = FIXTURES_DIR / "manifest.json"
    if not manifest.exists():
        raise HTTPException(status_code=404, detail="Fixtures not generated yet.")
    items = json.loads(manifest.read_text(encoding="utf-8"))
    target = next((x for x in items if x["id"] == fixture_id), None)
    if not target:
        raise HTTPException(status_code=404, detail=f"Fixture '{fixture_id}' not found.")
    pdf_path = FIXTURES_DIR / target["filename"]
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail=f"PDF file missing: {target['filename']}")
    return engine.ingest_and_process(
        pdf_path=pdf_path,
        filename=target["filename"],
        doc_type_hint=DocumentType(target["doc_type"]),
    )


@app.post("/api/documents/ingest", response_model=WorkflowRun)
async def ingest_document(
    file: UploadFile = File(...),
    doc_type: DocumentType | None = Form(default=None),
) -> WorkflowRun:
    allowed_ext = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}
    if not file.filename or Path(file.filename).suffix.lower() not in allowed_ext:
        raise HTTPException(
            status_code=400, detail="Only PDF and image files (PNG/JPG/WEBP) are supported."
        )
    dest = UPLOAD_DIR / f"{uuid.uuid4().hex[:8]}_{Path(file.filename).name}"
    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    return engine.ingest_and_process(pdf_path=dest, filename=file.filename, doc_type_hint=doc_type)


@app.get("/api/runs", response_model=list[WorkflowRun])
def list_runs(doc_type: str | None = None) -> list[WorkflowRun]:
    return db.list_runs(doc_type=doc_type)


@app.get("/api/runs/{run_id}", response_model=WorkflowRun)
def get_run(run_id: str) -> WorkflowRun:
    try:
        run, _ = db.get_run(run_id)
        return run
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/runs/{run_id}/pages/{page_num}")
def get_run_page_image(run_id: str, page_num: int = 1) -> Response:
    try:
        _, pdf_path = db.get_run(run_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if not Path(pdf_path).exists():
        raise HTTPException(status_code=404, detail="Underlying PDF file no longer exists.")
    png_bytes = render_pdf_page_png(pdf_path, page_num=page_num, zoom=2.0)
    return Response(content=png_bytes, media_type="image/png")


@app.post("/api/runs/{run_id}/review", response_model=WorkflowRun)
def review_run(run_id: str, req: ApprovalRequest) -> WorkflowRun:
    try:
        return engine.submit_approval(run_id, req)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/evals/latest")
def get_latest_eval() -> dict:
    if not EVAL_REPORT_PATH.exists():
        return {"available": False, "message": "Run evals/run_eval.py to generate benchmark."}
    return {"available": True, **json.loads(EVAL_REPORT_PATH.read_text(encoding="utf-8"))}
