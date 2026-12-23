from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient

import app.main as main_mod
from app.db import ConflictError, Database
from app.mcp_server import mcp
from app.models import ApprovalRequest, DocumentType
from app.workflow import DocFlowEngine
from scripts.generate_fixtures import FIXTURES_DIR, generate_all


def _setup_isolated_app(tmp_path: Path) -> TestClient:
    if not (FIXTURES_DIR / "manifest.json").exists():
        generate_all()
    test_db = Database(tmp_path / "api_test.sqlite3")
    main_mod.db = test_db
    main_mod.engine = DocFlowEngine(test_db)
    return TestClient(main_mod.app)


def test_fastapi_end_to_end_lifecycle_and_observability_headers(tmp_path: Path) -> None:
    client = _setup_isolated_app(tmp_path)

    # 1. Health + observability headers
    r = client.get("/health")
    assert r.status_code == 200
    assert r.headers.get("X-Request-ID", "").startswith("req_")
    assert float(r.headers["X-Process-Time-Ms"]) >= 0.0

    # 2. Master data endpoints
    assert len(client.get("/api/master/erp").json()) >= 5
    assert len(client.get("/api/master/mes").json()) >= 4

    # 3. Ingest fixture + render PNG page
    fixtures = client.get("/api/fixtures").json()
    assert len(fixtures) == 12

    ingest = client.post("/api/fixtures/cb_inv_math_err_02/ingest")
    assert ingest.status_code == 200
    run = ingest.json()
    assert run["status"] == "awaiting_approval"
    assert run["version"] == 1

    page_res = client.get(f"/api/runs/{run['run_id']}/pages/1")
    assert page_res.status_code == 200
    assert page_res.headers["content-type"] == "image/png"
    assert page_res.content[:8] == b"\x89PNG\r\n\x1a\n"

    # 4. Approve with field correction -> v2 dispatched
    rev = client.post(
        f"/api/runs/{run['run_id']}/review",
        json={
            "decision": "approve",
            "version": 1,
            "reviewer": "qa@docflow.demo",
            "comment": "Fixed total amount",
            "field_overrides": {"total_amount": "3600.00"},
        },
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "dispatched"
    assert rev.json()["version"] == 2

    # 5. Stale replay via HTTP must return 409 Conflict
    stale = client.post(
        f"/api/runs/{run['run_id']}/review",
        json={"decision": "reject", "version": 1},
    )
    assert stale.status_code == 409

    # 6. Reset demo clears runs cleanly
    reset_res = client.post("/api/runs/reset")
    assert reset_res.status_code == 200
    assert reset_res.json()["deleted_runs"] == 1
    assert client.get("/api/runs").json() == []


def test_upload_validation_rejects_bad_ext_and_empty_file(tmp_path: Path) -> None:
    client = _setup_isolated_app(tmp_path)

    bad_ext = client.post(
        "/api/documents/ingest",
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert bad_ext.status_code == 400

    empty_pdf = client.post(
        "/api/documents/ingest",
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )
    assert empty_pdf.status_code == 400

    # Valid scanned PNG upload routes through RapidOCR
    png_bytes = (FIXTURES_DIR / "cb_inv_scan_ocr_06.png").read_bytes()
    ok_png = client.post(
        "/api/documents/ingest",
        files={"file": ("scan_upload.png", png_bytes, "image/png")},
        data={"doc_type": "crossborder_invoice"},
    )
    assert ok_png.status_code == 200
    assert ok_png.json()["parse_meta"]["parser_mode"] == "rapidocr_onnx"
    assert ok_png.json()["status"] == "dispatched"


def test_concurrent_approvals_only_one_succeeds(tmp_path: Path) -> None:
    if not (FIXTURES_DIR / "manifest.json").exists():
        generate_all()
    db_path = tmp_path / "concurrent.sqlite3"
    engine = DocFlowEngine(Database(db_path))
    run = engine.ingest_and_process(
        FIXTURES_DIR / "mfg_iqc_aql_fail_03.pdf",
        "mfg_iqc_aql_fail_03.pdf",
        DocumentType.MANUFACTURING_IQC,
    )
    assert run.version == 1

    def worker(idx: int) -> str:
        worker_engine = DocFlowEngine(Database(db_path))
        try:
            worker_engine.submit_approval(
                run.run_id,
                ApprovalRequest(
                    decision="reject" if idx % 2 == 0 else "approve",
                    version=1,
                    reviewer=f"reviewer-{idx}@demo.com",
                ),
            )
            return "ok"
        except ConflictError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(worker, range(6)))

    assert outcomes.count("ok") == 1
    assert outcomes.count("conflict") == 5


def test_mcp_server_registers_all_four_standard_tools() -> None:
    # Verify FastMCP / MCPServer v2 tool registry exposes all 4 ERP/MES tools
    tool_manager = getattr(mcp, "_tool_manager", None)
    assert tool_manager is not None
    registered = set(tool_manager._tools.keys())
    expected = {
        "erp_get_order",
        "erp_sync_invoice",
        "mes_get_spec",
        "mes_dispatch_iqc",
    }
    assert expected.issubset(registered)


def test_sse_streaming_endpoint_emits_all_five_stages_and_master_snapshot(tmp_path: Path) -> None:
    import json

    client = _setup_isolated_app(tmp_path)

    for fixture_id, expected_parser, expected_master_key in [
        ("cb_inv_qty_mismatch_04", "layout_deterministic", "expected_qty"),
        ("mfg_iqc_scan_ocr_06", "rapidocr_onnx", "spec_max"),
    ]:
        with client.stream("POST", f"/api/fixtures/{fixture_id}/ingest/stream") as resp:
            assert resp.status_code == 200
            assert "text/event-stream" in resp.headers.get("content-type", "")
            events = []
            for line in resp.iter_lines():
                if line.startswith("data: "):
                    events.append(json.loads(line[6:]))

        stages = [e["stage"] for e in events]
        assert stages == ["ingest", "parse", "mcp_lookup", "validate", "decision"]
        assert events[1]["parser_mode"] == expected_parser
        complete_ev = events[-1]
        assert complete_ev["event"] == "complete"
        run = complete_ev["run"]
        assert run["status"] == "awaiting_approval"
        assert run["master_snapshot"] is not None
        assert expected_master_key in run["master_snapshot"]

