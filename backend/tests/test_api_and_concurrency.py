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
    assert len(fixtures) == 14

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


def test_human_correction_of_unregistered_part_updates_master_snapshot(tmp_path: Path) -> None:
    if not (FIXTURES_DIR / "manifest.json").exists():
        generate_all()
    engine = DocFlowEngine(Database(tmp_path / "override_master.sqlite3"))
    run = engine.ingest_and_process(
        FIXTURES_DIR / "mfg_iqc_unknown_part_04.pdf",
        "mfg_iqc_unknown_part_04.pdf",
        DocumentType.MANUFACTURING_IQC,
    )
    assert run.status.value == "awaiting_approval"
    assert run.master_snapshot is None

    updated = engine.submit_approval(
        run.run_id,
        ApprovalRequest(
            decision="approve",
            version=1,
            reviewer="qa-lead@demo.com",
            comment="Mapped unregistered part to PN-SHAFT-12MM and confirmed 12.01mm.",
            field_overrides={"part_no": "PN-SHAFT-12MM", "measured_value": "12.01"},
        ),
    )
    assert updated.status.value == "dispatched"
    assert updated.master_snapshot is not None
    assert updated.master_snapshot["part_no"] == "PN-SHAFT-12MM"
    assert updated.issues == []


def test_multipage_scanned_pdf_runs_ocr_across_all_pages(tmp_path: Path) -> None:
    import pymupdf as fitz
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    from app.parser import parse_pdf_document

    def make_raster_page(pdf_file: Path, lines: list[tuple[str, str]]) -> bytes:
        c = canvas.Canvas(str(pdf_file), pagesize=A4)
        _, h = A4
        c.setFont("Helvetica-Bold", 16)
        c.drawString(42, h - 60, "INCOMING QUALITY CONTROL (IQC) REPORT")
        y = h - 120
        c.setFont("Helvetica", 12)
        for label, val in lines:
            c.drawString(42, y, f"{label}: {val}")
            y -= 32
        c.save()
        doc = fitz.open(str(pdf_file))
        try:
            return doc[0].get_pixmap(matrix=fitz.Matrix(2.0, 2.0), alpha=False).tobytes("png")
        finally:
            doc.close()

    p1_png = make_raster_page(
        tmp_path / "p1_src.pdf",
        [
            ("Report No.", "IQC-2026-991"),
            ("Lot No.", "LOT-202612-MP1"),
            ("Part No.", "PN-SHAFT-12MM"),
            ("Supplier", "Suzhou Precision Metal Co."),
        ],
    )
    p2_png = make_raster_page(
        tmp_path / "p2_src.pdf",
        [
            ("Sample Size", "100"),
            ("Defect Qty", "0"),
            ("Measured Value (mm)", "12.02"),
            ("Spec Range", "11.95 - 12.05 mm"),
            ("Inspector", "L. Chen (QA-04)"),
        ],
    )

    multi_pdf = tmp_path / "multipage_scan.pdf"
    out_doc = fitz.open()
    for img_bytes in (p1_png, p2_png):
        page = out_doc.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=img_bytes)
    out_doc.save(str(multi_pdf))
    out_doc.close()

    doc_type, fields, _, meta = parse_pdf_document(multi_pdf, DocumentType.MANUFACTURING_IQC)
    assert doc_type == DocumentType.MANUFACTURING_IQC
    assert meta.page_count == 2
    assert meta.parser_mode == "rapidocr_onnx"
    fmap = {f.key: f for f in fields}
    assert fmap["report_no"].value == "IQC-2026-991"
    assert fmap["report_no"].bbox is not None and fmap["report_no"].bbox.page == 1
    assert fmap["measured_value"].value == "12.02"
    assert fmap["measured_value"].bbox is not None and fmap["measured_value"].bbox.page == 2


def test_api_upload_sse_stream_and_error_bounds(tmp_path: Path) -> None:
    import json

    client = _setup_isolated_app(tmp_path)

    bad_ext = client.post(
        "/api/documents/ingest/stream",
        files={"file": ("malware.exe", b"MZ", "application/octet-stream")},
    )
    assert bad_ext.status_code == 400

    empty_file = client.post(
        "/api/documents/ingest/stream",
        files={"file": ("blank.pdf", b"", "application/pdf")},
    )
    assert empty_file.status_code == 400

    png_bytes = (FIXTURES_DIR / "cb_inv_scan_ocr_06.png").read_bytes()
    with client.stream(
        "POST",
        "/api/documents/ingest/stream",
        files={"file": ("scan_stream.png", png_bytes, "image/png")},
        data={"doc_type": "crossborder_invoice"},
    ) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers.get("content-type", "")
        events = [json.loads(line[6:]) for line in resp.iter_lines() if line.startswith("data: ")]

    assert [e["stage"] for e in events] == ["ingest", "parse", "mcp_lookup", "validate", "decision"]
    assert events[1]["parser_mode"] == "rapidocr_onnx"
    assert events[-1]["event"] == "complete"
    assert events[-1]["run"]["status"] == "dispatched"


def test_langgraph_state_graph_compiles_with_expected_nodes(tmp_path: Path) -> None:
    engine = DocFlowEngine(Database(tmp_path / "lg_compile.sqlite3"))
    nodes = set(engine.graph.get_graph().nodes.keys())
    for required in ("ingest", "parse", "mcp_lookup", "validate", "hitl_interrupt", "auto_dispatch"):
        assert required in nodes


def test_multiline_invoice_and_iqc_validate_rows_and_record_langgraph_spans(tmp_path: Path) -> None:
    if not (FIXTURES_DIR / "manifest.json").exists():
        generate_all()
    engine = DocFlowEngine(Database(tmp_path / "multiline.sqlite3"))

    # Multi-SKU invoice: Row 2 math error (100 * 12 = 1200 != 1350) + total rollup mismatch
    inv_run = engine.ingest_and_process(
        FIXTURES_DIR / "cb_inv_multiline_07.pdf",
        "cb_inv_multiline_07.pdf",
        DocumentType.CROSSBORDER_INVOICE,
    )
    assert inv_run.graph_engine == "langgraph"
    assert len(inv_run.line_items) == 3
    assert [i.status for i in inv_run.line_items] == ["ok", "error", "ok"]
    assert any(i.code == "LINE_ARITHMETIC_MISMATCH" for i in inv_run.issues)
    assert any(i.code == "LINE_SUM_MISMATCH" for i in inv_run.issues)
    assert inv_run.status.value == "awaiting_approval"
    assert [s.node for s in inv_run.spans] == [
        "ingest",
        "parse",
        "mcp_lookup",
        "validate",
        "hitl_interrupt",
    ]

    # Multi-checkpoint IQC: CHK-2 out of tolerance [24.90, 25.10] (measured 25.24)
    iqc_run = engine.ingest_and_process(
        FIXTURES_DIR / "mfg_iqc_multiline_07.pdf",
        "mfg_iqc_multiline_07.pdf",
        DocumentType.MANUFACTURING_IQC,
    )
    assert len(iqc_run.line_items) == 3
    assert [i.status for i in iqc_run.line_items] == ["ok", "error", "ok"]
    assert any(i.code == "CHECKPOINT_OUT_OF_SPEC" for i in iqc_run.issues)
    assert iqc_run.line_items[1].bbox is not None


def test_batch_parallel_upload_ingests_multiple_documents(tmp_path: Path) -> None:
    client = _setup_isolated_app(tmp_path)
    inv_bytes = (FIXTURES_DIR / "cb_inv_clean_01.pdf").read_bytes()
    iqc_bytes = (FIXTURES_DIR / "mfg_iqc_multiline_07.pdf").read_bytes()

    resp = client.post(
        "/api/documents/ingest/batch",
        files=[
            ("files", ("batch_inv.pdf", inv_bytes, "application/pdf")),
            ("files", ("batch_iqc.pdf", iqc_bytes, "application/pdf")),
            ("files", ("invalid.txt", b"nope", "text/plain")),
        ],
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 3
    assert body["succeeded"] == 2
    assert body["failed"] == 1
    assert len(body["runs"]) == 2
    assert {r["status"] for r in body["runs"]} == {"dispatched", "awaiting_approval"}


def test_policy_hot_config_and_revalidate_run(tmp_path: Path) -> None:
    client = _setup_isolated_app(tmp_path)

    # CB-05 has blurry HS code (conf 0.68 < default 0.85) -> awaiting_approval
    ingest = client.post("/api/fixtures/cb_inv_blur_conf_05/ingest")
    assert ingest.status_code == 200
    run = ingest.json()
    assert run["status"] == "awaiting_approval"
    assert any(i["code"] == "LOW_CONFIDENCE" for i in run["issues"])

    # Lower confidence threshold to 0.60 via policy hot-config
    put_res = client.put(
        "/api/policy",
        json={
            "confidence_threshold": 0.60,
            "price_tolerance": 0.01,
            "auto_dispatch_clean": True,
            "webhook_channel": "feishu",
            "notify_on_hitl": True,
        },
    )
    assert put_res.status_code == 200
    assert put_res.json()["confidence_threshold"] == 0.60

    # Revalidate run under new policy -> clears LOW_CONFIDENCE & auto-dispatches
    reval = client.post(f"/api/runs/{run['run_id']}/revalidate")
    assert reval.status_code == 200
    updated = reval.json()
    assert updated["status"] == "dispatched"
    assert updated["issues"] == []
    assert updated["version"] == 2


def test_notifications_recorded_on_hitl_and_approval(tmp_path: Path) -> None:
    client = _setup_isolated_app(tmp_path)
    client.put(
        "/api/policy",
        json={
            "confidence_threshold": 0.85,
            "price_tolerance": 0.01,
            "auto_dispatch_clean": True,
            "webhook_channel": "dingtalk",
            "notify_on_hitl": True,
        },
    )
    ingest = client.post("/api/fixtures/mfg_iqc_tolerance_02/ingest")
    run = ingest.json()
    assert run["status"] == "awaiting_approval"

    rev = client.post(
        f"/api/runs/{run['run_id']}/review",
        json={"decision": "reject", "version": 1, "comment": "Hold lot"},
    )
    assert rev.status_code == 200

    notifs = client.get("/api/notifications").json()
    assert len(notifs) == 2
    assert all(n["channel"] == "dingtalk" and n["status"] == "delivered_mock" for n in notifs)


def test_analytics_summary_aggregates_runs_and_issue_breakdown(tmp_path: Path) -> None:
    client = _setup_isolated_app(tmp_path)
    client.post("/api/fixtures/cb_inv_clean_01/ingest")
    client.post("/api/fixtures/cb_inv_qty_mismatch_04/ingest")

    summary = client.get("/api/analytics/summary").json()
    assert summary["total_runs"] == 2
    assert summary["auto_pass_rate"] == 0.5
    assert summary["hitl_rate"] == 0.5
    assert summary["avg_parse_ms"] >= 0.0
    assert any(item["code"] == "ERP_QTY_MISMATCH" for item in summary["issue_breakdown"])
    assert len(summary["recent_notifications"]) == 1


def test_export_run_json_and_csv(tmp_path: Path) -> None:
    import json

    client = _setup_isolated_app(tmp_path)
    ingest = client.post("/api/fixtures/cb_inv_multiline_07/ingest")
    assert ingest.status_code == 200
    run_id = ingest.json()["run_id"]

    # JSON export
    res_json = client.get(f"/api/runs/{run_id}/export?format=json")
    assert res_json.status_code == 200
    assert "attachment" in res_json.headers.get("content-disposition", "")
    assert f"docflow_{run_id}.json" in res_json.headers.get("content-disposition", "")
    parsed = json.loads(res_json.text)
    assert parsed["run_id"] == run_id
    assert len(parsed["line_items"]) == 3

    # CSV export with UTF-8 BOM
    res_csv = client.get(f"/api/runs/{run_id}/export?format=csv")
    assert res_csv.status_code == 200
    assert "attachment" in res_csv.headers.get("content-disposition", "")
    assert res_csv.text.startswith("\ufeff")
    assert "field," in res_csv.text
    assert "line_item," in res_csv.text
    assert "issue," in res_csv.text

    # Unsupported format
    res_bad = client.get(f"/api/runs/{run_id}/export?format=xml")
    assert res_bad.status_code == 400


def test_upload_filename_sanitization_and_page_bounds(tmp_path: Path) -> None:
    client = _setup_isolated_app(tmp_path)
    png_bytes = (FIXTURES_DIR / "cb_inv_scan_ocr_06.png").read_bytes()

    resp = client.post(
        "/api/documents/ingest",
        files={"file": ("../../evil<>name.png", png_bytes, "image/png")},
        data={"doc_type": "crossborder_invoice"},
    )
    assert resp.status_code == 200
    run = resp.json()
    assert ".." not in run["filename"]
    assert "<" not in run["filename"]
    assert ">" not in run["filename"]
    assert run["filename"].endswith(".png")
    run_id = run["run_id"]
    _, stored_path = main_mod.db.get_run(run_id)
    assert Path(stored_path).resolve().is_relative_to(main_mod.UPLOAD_DIR.resolve())

    # Page bounds checks
    assert client.get(f"/api/runs/{run_id}/pages/0").status_code == 400
    assert client.get(f"/api/runs/{run_id}/pages/99").status_code == 404


def test_master_data_upsert_and_revalidate_unregistered_part(tmp_path: Path) -> None:
    client = _setup_isolated_app(tmp_path)

    # 1. Ingest unregistered part fixture -> MES_SPEC_NOT_FOUND
    ingest = client.post("/api/fixtures/mfg_iqc_unknown_part_04/ingest")
    assert ingest.status_code == 200
    run = ingest.json()
    run_id = run["run_id"]
    assert run["status"] == "awaiting_approval"
    assert any(i["code"] == "MES_SPEC_NOT_FOUND" for i in run["issues"])
    measured = next(float(f["value"]) for f in run["fields"] if f["key"] == "measured_value")

    # 2. Invalid spec range (spec_max < spec_min) must return 422
    bad_spec = client.post(
        "/api/master/mes",
        json={
            "part_no": "PN-MOTOR-999",
            "part_name": "Servo Motor 999",
            "supplier": "Demo Works",
            "spec_min": 50.0,
            "spec_max": 40.0,
            "unit": "mm",
            "aql_limit": 0.05,
        },
    )
    assert bad_spec.status_code == 422

    # 3. Register PN-MOTOR-999 covering measured value
    ok_spec = client.post(
        "/api/master/mes",
        json={
            "part_no": "PN-MOTOR-999",
            "part_name": "Servo Motor 999",
            "supplier": "Demo Works",
            "spec_min": round(measured - 0.5, 2),
            "spec_max": round(measured + 0.5, 2),
            "unit": "mm",
            "aql_limit": 0.05,
        },
    )
    assert ok_spec.status_code == 200
    assert ok_spec.json()["part_no"] == "PN-MOTOR-999"

    # 4. Revalidate -> auto-dispatches with updated master_snapshot
    reval = client.post(f"/api/runs/{run_id}/revalidate")
    assert reval.status_code == 200
    updated = reval.json()
    assert updated["status"] == "dispatched"
    assert updated["issues"] == []
    assert updated["master_snapshot"]["part_no"] == "PN-MOTOR-999"

    # 5. ERP PO upsert appears in list endpoint
    erp_res = client.post(
        "/api/master/erp",
        json={
            "po_number": "PO-2026-9999",
            "supplier": "Test Supplier Ltd.",
            "currency": "usd",
            "sku": "SKU-TEST-99",
            "expected_qty": 100,
            "expected_unit_price": 12.5,
            "expected_total": 1250.0,
            "status": "open",
        },
    )
    assert erp_res.status_code == 200
    assert erp_res.json()["currency"] == "USD"
    all_erp = client.get("/api/master/erp").json()
    assert any(po["po_number"] == "PO-2026-9999" for po in all_erp)


def test_export_run_markdown_with_provenance(tmp_path: Path) -> None:
    client = _setup_isolated_app(tmp_path)
    ingest = client.post("/api/fixtures/cb_inv_multiline_07/ingest")
    assert ingest.status_code == 200
    run_id = ingest.json()["run_id"]

    res_md = client.get(f"/api/runs/{run_id}/export?format=md")
    assert res_md.status_code == 200
    assert "text/markdown" in res_md.headers.get("content-type", "")
    assert f"docflow_{run_id}.md" in res_md.headers.get("content-disposition", "")
    text = res_md.text
    assert f"run_id: {run_id}" in text
    assert "<!-- provenance:" in text
    assert "## Line Items" in text
    assert "## Deterministic Validation Issues" in text


def test_vlm_connection_test_endpoint_and_policy_byok(tmp_path: Path) -> None:
    import httpx
    from app.vlm import VlmConfig, test_vlm_connection

    client = _setup_isolated_app(tmp_path)

    # 1. Disabled VLM probe via HTTP
    res_off = client.post("/api/vlm/test", json={"provider": "none"})
    assert res_off.status_code == 200
    assert res_off.json()["ok"] is False

    # 2. Ollama /api/tags mock transport probe
    def _mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen2.5vl:7b"}]})
        return httpx.Response(404)

    probe = test_vlm_connection(
        VlmConfig(
            provider="ollama",
            base_url="http://127.0.0.1:11434",
            model="qwen2.5vl:7b",
            api_key="",
        ),
        transport=httpx.MockTransport(_mock_handler),
    )
    assert probe["ok"] is True
    assert "qwen2.5vl:7b" in probe["models"]

    # 3. Persist BYOK VLM settings inside policy
    put_res = client.put(
        "/api/policy",
        json={
            "confidence_threshold": 0.85,
            "price_tolerance": 0.01,
            "auto_dispatch_clean": True,
            "webhook_channel": "feishu",
            "notify_on_hitl": True,
            "vlm_provider": "ollama",
            "vlm_base_url": "http://127.0.0.1:11434",
            "vlm_model": "qwen2.5vl:7b",
        },
    )
    assert put_res.status_code == 200
    saved = client.get("/api/policy").json()
    assert saved["vlm_provider"] == "ollama"
    assert saved["vlm_base_url"] == "http://127.0.0.1:11434"
    assert saved["vlm_model"] == "qwen2.5vl:7b"




