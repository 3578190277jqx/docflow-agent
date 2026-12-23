from __future__ import annotations

import csv
import io
import json
import os
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from app.db import ConflictError, Database, NotFoundError
from app.models import (
    ApprovalRequest,
    DocumentType,
    ErpOrderUpsert,
    MesSpecUpsert,
    PolicyConfig,
    VlmTestRequest,
    WorkflowRun,
)
from app.parser import render_pdf_page_png
from app.vlm import VlmConfig, test_vlm_connection
from app.workflow import DocFlowEngine

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DOCFLOW_DATA_DIR", str(BASE_DIR / "data")))
UPLOAD_DIR = DATA_DIR / "uploads"
FIXTURES_DIR = BASE_DIR / "fixtures"
EVAL_REPORT_PATH = DATA_DIR / "eval_report.json"
MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB
ALLOWED_UPLOAD_EXTS = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}
_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9._\-\u4e00-\u9fff]+")

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

db = Database(os.getenv("DOCFLOW_DB_PATH", str(DATA_DIR / "docflow.sqlite3")))
engine = DocFlowEngine(db)

app = FastAPI(
    title="DocFlow-Agent API",
    version="0.2.0",
    description="Multimodal document extraction (PyMuPDF + RapidOCR + VLM), deterministic validation, durable HITL approval, and MCP integration.",
)

_raw_origins = os.getenv(
    "DOCFLOW_CORS_ORIGINS",
    "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173",
)
_cors_origins = [o.strip() for o in _raw_origins.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials="*" not in _cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _safe_upload_path(filename: str) -> tuple[Path, str]:
    base = Path(filename).name
    ext = Path(base).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTS:
        raise HTTPException(
            status_code=400,
            detail="Only PDF and image files (PNG/JPG/WEBP) are supported.",
        )
    safe_stem = _SAFE_STEM_RE.sub("_", Path(base).stem).strip("._")[:80] or "document"
    upload_root = UPLOAD_DIR.resolve()
    dest = (upload_root / f"{uuid.uuid4().hex[:8]}_{safe_stem}{ext}").resolve()
    if not dest.is_relative_to(upload_root):
        raise HTTPException(status_code=400, detail="Invalid upload filename.")
    return dest, f"{safe_stem}{ext}"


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
    if not file.filename:
        raise HTTPException(
            status_code=400, detail="Only PDF and image files (PNG/JPG/WEBP) are supported."
        )
    dest, safe_name = _safe_upload_path(file.filename)
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Uploaded file exceeds 15MB limit.")
    dest.write_bytes(content)
    return StreamingResponse(
        _sse_stream(
            engine.ingest_and_process_stream(
                pdf_path=dest,
                filename=safe_name,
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
    if not file.filename:
        raise HTTPException(
            status_code=400, detail="Only PDF and image files (PNG/JPG/WEBP) are supported."
        )
    dest, safe_name = _safe_upload_path(file.filename)
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Uploaded file exceeds 15MB limit.")
    dest.write_bytes(content)
    return engine.ingest_and_process(pdf_path=dest, filename=safe_name, doc_type_hint=doc_type)


@app.post("/api/documents/ingest/batch")
async def ingest_documents_batch(
    files: list[UploadFile] = File(...),
    doc_type: DocumentType | None = Form(default=None),
) -> dict:
    """Ingest up to multiple PDFs/images concurrently using ThreadPoolExecutor(max_workers=4)."""
    staged: list[tuple[Path, str]] = []
    errors: list[dict[str, str]] = []

    for f in files:
        fname = f.filename or "unnamed"
        try:
            dest, safe_name = _safe_upload_path(fname)
        except HTTPException:
            errors.append({"filename": fname, "error": "Unsupported file extension or invalid filename."})
            continue
        content = await f.read()
        if not content:
            errors.append({"filename": fname, "error": "File is empty."})
            continue
        if len(content) > MAX_UPLOAD_BYTES:
            errors.append({"filename": fname, "error": "File exceeds 15MB limit."})
            continue
        dest.write_bytes(content)
        staged.append((dest, safe_name))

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


@app.post("/api/master/erp")
def upsert_erp_order(order: ErpOrderUpsert) -> dict:
    return db.upsert_erp_order(order)


@app.get("/api/master/mes")
def list_mes_specs() -> list[dict]:
    return db.list_mes_specs()


@app.post("/api/master/mes")
def upsert_mes_spec(spec: MesSpecUpsert) -> dict:
    return db.upsert_mes_spec(spec)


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
    if page_num < 1:
        raise HTTPException(status_code=400, detail="page_num must be >= 1")
    try:
        run, pdf_path = db.get_run(run_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if page_num > run.parse_meta.page_count:
        raise HTTPException(status_code=404, detail=f"Page {page_num} out of range")
    if not Path(pdf_path).exists():
        raise HTTPException(status_code=404, detail="Underlying PDF file no longer exists.")
    try:
        png_bytes = render_pdf_page_png(pdf_path, page_num=page_num, zoom=2.0)
    except (IndexError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=f"Page {page_num} out of range") from exc
    return Response(content=png_bytes, media_type="image/png")


@app.get("/api/runs/{run_id}/export")
def export_run(run_id: str, format: str = "json") -> Response:
    try:
        run, _ = db.get_run(run_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    fmt = format.strip().lower()
    if fmt == "json":
        payload = json.dumps(run.model_dump(mode="json"), ensure_ascii=False, indent=2)
        return Response(
            content=payload,
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="docflow_{run_id}.json"'},
        )
    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["section", "key_or_row", "label", "value", "confidence", "status", "note"])
        for f in run.fields:
            note = f"source={f.source}"
            if f.original_value is not None:
                note += f"; original={f.original_value}"
            writer.writerow(
                ["field", f.key, f.label, f.value, f"{f.confidence:.4f}", run.status.value, note]
            )
        for item in run.line_items:
            if item.measured_value is not None or item.spec_min is not None or item.spec_max is not None:
                val = f"measured={item.measured_value}; spec=[{item.spec_min}, {item.spec_max}]"
            else:
                val = f"qty={item.quantity}; unit_price={item.unit_price}; line_total={item.line_total}"
            writer.writerow(
                [
                    "line_item",
                    str(item.line_no),
                    f"{item.sku_or_item} {item.description}".strip(),
                    val,
                    "",
                    item.status,
                    item.note or "",
                ]
            )
        for issue in run.issues:
            writer.writerow(
                [
                    "issue",
                    issue.code,
                    issue.severity.value,
                    issue.message,
                    "",
                    issue.severity.value,
                    ", ".join(issue.field_keys),
                ]
            )
        csv_text = "\ufeff" + buf.getvalue()
        return Response(
            content=csv_text,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="docflow_{run_id}.csv"'},
        )
    if fmt == "md":
        lines = [
            "---",
            f"run_id: {run.run_id}",
            f"doc_type: {run.doc_type.value}",
            f"filename: {run.filename}",
            f"status: {run.status.value}",
            f"version: {run.version}",
            f"parser_mode: {run.parse_meta.parser_mode}",
            f"graph_engine: {run.graph_engine}",
            "---",
            "",
            f"# {run.filename}",
            "",
            "## Extracted Fields",
            "",
            "| Key | Label | Value | Confidence | Source | Provenance |",
            "| :--- | :--- | :--- | :---: | :--- | :--- |",
        ]
        anchors: list[str] = []
        for f in run.fields:
            if f.bbox is not None:
                b = f.bbox
                prov = f"`p{b.page} [{b.x0:.4f},{b.y0:.4f},{b.x1:.4f},{b.y1:.4f}]`"
                anchors.append(
                    f"<!-- provenance: run_id={run.run_id} page={b.page} key={f.key} "
                    f"bbox=[{b.x0:.4f},{b.y0:.4f},{b.x1:.4f},{b.y1:.4f}] conf={f.confidence:.4f} -->"
                )
            else:
                prov = "—"
            val_esc = f.value.replace("|", "\\|")
            lines.append(
                f"| `{f.key}` | {f.label} | {val_esc} | {f.confidence:.2f} | `{f.source}` | {prov} |"
            )
        if anchors:
            lines.append("")
            lines.extend(anchors)
        if run.line_items:
            lines.extend(
                [
                    "",
                    "## Line Items",
                    "",
                    "| Row | SKU / Checkpoint | Details | Status | Provenance |",
                    "| :---: | :--- | :--- | :---: | :--- |",
                ]
            )
            for item in run.line_items:
                if item.measured_value is not None or item.spec_min is not None or item.spec_max is not None:
                    detail = f"measured={item.measured_value}; spec=[{item.spec_min}, {item.spec_max}]"
                else:
                    detail = f"qty={item.quantity}; unit_price={item.unit_price}; line_total={item.line_total}"
                if item.bbox is not None:
                    b = item.bbox
                    prov = f"`p{b.page} [{b.x0:.4f},{b.y0:.4f},{b.x1:.4f},{b.y1:.4f}]`"
                else:
                    prov = "—"
                label = f"{item.sku_or_item} {item.description}".strip().replace("|", "\\|")
                lines.append(f"| {item.line_no} | {label} | {detail} | {item.status} | {prov} |")
        lines.extend(["", "## Deterministic Validation Issues", ""])
        if run.issues:
            for issue in run.issues:
                lines.append(f"- **[{issue.severity.value.upper()}] `{issue.code}`**: {issue.message}")
        else:
            lines.append("All deterministic checks passed.")
        md_text = "\n".join(lines) + "\n"
        return Response(
            content=md_text,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="docflow_{run_id}.md"'},
        )
    raise HTTPException(status_code=400, detail="Unsupported export format. Use 'json', 'csv', or 'md'.")


@app.post("/api/vlm/test")
def probe_vlm_connection(req: VlmTestRequest) -> dict:
    provider = req.provider
    base_url = req.base_url.strip()
    model = req.model.strip()
    if provider == "ollama":
        base_url = base_url or "http://127.0.0.1:11434"
        model = model or "qwen2.5vl:7b"
    elif provider == "openai_compat":
        base_url = base_url or "https://api.openai.com/v1"
        model = model or "gpt-4o-mini"
    cfg = VlmConfig(
        provider=provider,
        base_url=base_url.rstrip("/"),
        model=model,
        api_key=req.api_key.strip() or os.getenv("DOCFLOW_VLM_API_KEY", "").strip(),
    )
    return test_vlm_connection(cfg)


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
