from __future__ import annotations

import json
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from app.db import ConflictError, Database, NotFoundError
from app.models import ApprovalRequest, DocumentType, PolicyConfig, WorkflowRun
from app.parser import render_pdf_page_png
from app.workflow import DocFlowEngine

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DOCFLOW_DATA_DIR", str(BASE_DIR / "data")))
UPLOAD_DIR = DATA_DIR / "uploads"
FIXTURES_DIR = BASE_DIR / "fixtures"
EVAL_REPORT_PATH = DATA_DIR / "eval_report.json"
MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

db = Database(os.getenv("DOCFLOW_DB_PATH", str(DATA_DIR / "docflow.sqlite3")))
engine = DocFlowEngine(db)

app = FastAPI(
    title="DocFlow-Agent API",
    version="0.2.0",
    description="Multimodal document extraction (PyMuPDF + RapidOCR + VLM), deterministic validation, durable HITL approval, and MCP integration.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_observability_headers(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID") or f"req_{uuid.uuid4().hex[:10]}"
    t0 = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
    response.headers["X-Request-ID"] = req_id
    response.headers["X-Process-Time-Ms"] = str(elapsed_ms)
    return response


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


def _sse_stream(events):
    for ev in events:
        yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"


@app.post("/api/fixtures/{fixture_id}/ingest/stream")
def ingest_fixture_stream(fixture_id: str) -> StreamingResponse:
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
    return StreamingResponse(
        _sse_stream(
            engine.ingest_and_process_stream(
                pdf_path=pdf_path,
                filename=target["filename"],
                doc_type_hint=DocumentType(target["doc_type"]),
                pacing_delay_s=0.16,
            )
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/documents/ingest/stream")
async def ingest_document_stream(
    file: UploadFile = File(...),
    doc_type: DocumentType | None = Form(default=None),
) -> StreamingResponse:
    allowed_ext = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}
    if not file.filename or Path(file.filename).suffix.lower() not in allowed_ext:
        raise HTTPException(
            status_code=400, detail="Only PDF and image files (PNG/JPG/WEBP) are supported."
        )
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Uploaded file exceeds 15MB limit.")
    dest = UPLOAD_DIR / f"{uuid.uuid4().hex[:8]}_{Path(file.filename).name}"
    dest.write_bytes(content)
    return StreamingResponse(
        _sse_stream(
            engine.ingest_and_process_stream(
                pdf_path=dest,
                filename=file.filename,
                doc_type_hint=doc_type,
                pacing_delay_s=0.16,
            )
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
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
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Uploaded file exceeds 15MB limit.")
    dest = UPLOAD_DIR / f"{uuid.uuid4().hex[:8]}_{Path(file.filename).name}"
    dest.write_bytes(content)
    return engine.ingest_and_process(pdf_path=dest, filename=file.filename, doc_type_hint=doc_type)


@app.post("/api/documents/ingest/batch")
async def ingest_documents_batch(
    files: list[UploadFile] = File(...),
    doc_type: DocumentType | None = Form(default=None),
) -> dict:
    """Ingest up to multiple PDFs/images concurrently using ThreadPoolExecutor(max_workers=4)."""
    allowed_ext = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}
    staged: list[tuple[Path, str]] = []
    errors: list[dict[str, str]] = []

    for f in files:
        fname = f.filename or "unnamed"
        if Path(fname).suffix.lower() not in allowed_ext:
            errors.append({"filename": fname, "error": "Unsupported file extension."})
            continue
        content = await f.read()
        if not content:
            errors.append({"filename": fname, "error": "File is empty."})
            continue
        if len(content) > MAX_UPLOAD_BYTES:
            errors.append({"filename": fname, "error": "File exceeds 15MB limit."})
            continue
        dest = UPLOAD_DIR / f"{uuid.uuid4().hex[:8]}_{Path(fname).name}"
        dest.write_bytes(content)
        staged.append((dest, fname))

    def _run_one(item: tuple[Path, str]) -> WorkflowRun:
        path_obj, orig_name = item
        return engine.ingest_and_process(
            pdf_path=path_obj, filename=orig_name, doc_type_hint=doc_type
        )

    runs: list[dict] = []
    if staged:
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [(orig_name, pool.submit(_run_one, (p, orig_name))) for p, orig_name in staged]
            for orig_name, fut in futures:
                try:
                    runs.append(fut.result().model_dump())
                except Exception as exc:
                    errors.append({"filename": orig_name, "error": str(exc)})

    return {
        "total": len(files),
        "succeeded": len(runs),
        "failed": len(errors),
        "runs": runs,
        "errors": errors,
    }


@app.post("/api/runs/reset")
def reset_runs() -> dict[str, int]:
    deleted = db.reset_runs()
    return {"deleted_runs": deleted}


@app.get("/api/master/erp")
def list_erp_orders() -> list[dict]:
    return db.list_erp_orders()


@app.get("/api/master/mes")
def list_mes_specs() -> list[dict]:
    return db.list_mes_specs()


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


@app.get("/api/policy", response_model=PolicyConfig)
def get_policy() -> PolicyConfig:
    return db.get_policy()


@app.put("/api/policy", response_model=PolicyConfig)
def update_policy(policy: PolicyConfig) -> PolicyConfig:
    return db.save_policy(policy)


@app.post("/api/runs/{run_id}/revalidate", response_model=WorkflowRun)
def revalidate_run(run_id: str) -> WorkflowRun:
    try:
        return engine.revalidate_run(run_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/notifications")
def list_notifications(limit: int = 30) -> list[dict]:
    return [n.model_dump() for n in db.list_notifications(limit=limit)]


@app.get("/api/analytics/summary")
def get_analytics_summary() -> dict:
    return db.get_analytics_summary()
