from __future__ import annotations

from pathlib import Path

import pytest

from app.db import ConflictError, Database
from app.models import ApprovalRequest, DocumentType, WorkflowStatus
from app.workflow import DocFlowEngine
from scripts.generate_fixtures import FIXTURES_DIR, generate_all


@pytest.fixture(scope="session", autouse=True)
def ensure_fixtures() -> None:
    if not (FIXTURES_DIR / "manifest.json").exists():
        generate_all()


@pytest.fixture()
def engine(tmp_path: Path) -> DocFlowEngine:
    db = Database(tmp_path / "test_docflow.sqlite3")
    return DocFlowEngine(db)


def test_clean_crossborder_invoice_auto_dispatches_via_mcp(engine: DocFlowEngine) -> None:
    run = engine.ingest_and_process(
        FIXTURES_DIR / "cb_inv_clean_01.pdf",
        "cb_inv_clean_01.pdf",
        DocumentType.CROSSBORDER_INVOICE,
    )
    assert run.status == WorkflowStatus.DISPATCHED
    assert run.issues == []
    assert any(c.tool_name == "erp_get_order" for c in run.mcp_calls)
    assert any(c.tool_name == "erp_sync_invoice" for c in run.mcp_calls)
    # Verify normalized bboxes are present and valid
    for f in run.fields:
        assert f.bbox is not None
        assert 0.0 <= f.bbox.x0 < f.bbox.x1 <= 1.0
        assert 0.0 <= f.bbox.y0 < f.bbox.y1 <= 1.0


def test_arithmetic_mismatch_interrupts_for_hitl_and_supports_human_correction(
    engine: DocFlowEngine,
) -> None:
    run = engine.ingest_and_process(
        FIXTURES_DIR / "cb_inv_math_err_02.pdf",
        "cb_inv_math_err_02.pdf",
        DocumentType.CROSSBORDER_INVOICE,
    )
    assert run.status == WorkflowStatus.AWAITING_APPROVAL
    assert any(i.code == "ARITHMETIC_MISMATCH" for i in run.issues)

    # Human reviewer corrects total_amount from 3900.00 -> 3600.00 and approves
    updated = engine.submit_approval(
        run.run_id,
        ApprovalRequest(
            decision="approve",
            version=run.version,
            reviewer="ops@demo.com",
            comment="Corrected typo on total amount after verifying PO.",
            field_overrides={"total_amount": "3600.00"},
        ),
    )
    assert updated.status == WorkflowStatus.DISPATCHED
    assert updated.version == 2
    assert updated.issues == []
    assert any(c.tool_name == "erp_sync_invoice" for c in updated.mcp_calls)


def test_stale_version_approval_is_rejected_by_optimistic_lock(tmp_path: Path) -> None:
    db_path = tmp_path / "durable.sqlite3"
    engine1 = DocFlowEngine(Database(db_path))
    run = engine1.ingest_and_process(
        FIXTURES_DIR / "mfg_iqc_tolerance_02.pdf",
        "mfg_iqc_tolerance_02.pdf",
        DocumentType.MANUFACTURING_IQC,
    )
    assert run.status == WorkflowStatus.AWAITING_APPROVAL
    assert any(i.code == "TOLERANCE_OUT_OF_SPEC" for i in run.issues)

    # Simulate process restart with a fresh engine instance bound to same SQLite DB
    engine2 = DocFlowEngine(Database(db_path))
    reviewed = engine2.submit_approval(
        run.run_id,
        ApprovalRequest(decision="reject", version=1, comment="Quarantine lot for NCR"),
    )
    assert reviewed.status == WorkflowStatus.REJECTED
    assert reviewed.version == 2

    # Replay with stale version=1 must fail with ConflictError
    with pytest.raises(ConflictError):
        engine2.submit_approval(
            run.run_id,
            ApprovalRequest(decision="approve", version=1),
        )


def test_manufacturing_aql_failure_and_mcp_idempotency(engine: DocFlowEngine) -> None:
    run = engine.ingest_and_process(
        FIXTURES_DIR / "mfg_iqc_aql_fail_03.pdf",
        "mfg_iqc_aql_fail_03.pdf",
        DocumentType.MANUFACTURING_IQC,
    )
    assert run.status == WorkflowStatus.AWAITING_APPROVAL
    assert any(i.code == "AQL_EXCEEDED" for i in run.issues)

    # Direct MCP idempotency check
    call1 = engine.mcp.call(
        "mes_dispatch_iqc",
        {
            "lot_no": "LOT-202612-C14",
            "part_no": "PN-HOUSING-AL",
            "decision": "reject",
            "issues_count": 1,
            "idempotency_key": "idem-test-001",
        },
    )
    call2 = engine.mcp.call(
        "mes_dispatch_iqc",
        {
            "lot_no": "LOT-202612-C14",
            "part_no": "PN-HOUSING-AL",
            "decision": "reject",
            "issues_count": 1,
            "idempotency_key": "idem-test-001",
        },
    )
    assert call1.idempotent_replay is False
    assert call2.idempotent_replay is True


def test_vlm_tiered_routing_ollama_and_timeout_fallback() -> None:
    import json
    import httpx
    from app.parser import parse_pdf_document
    from app.vlm import VlmConfig, is_local_endpoint

    assert is_local_endpoint("http://127.0.0.1:11434") is True
    assert is_local_endpoint("http://host.docker.internal:11434") is True
    assert is_local_endpoint("https://api.openai.com/v1") is False

    # 1. Mock Ollama returning structured JSON for the blurry HS code field only
    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://127.0.0.1:11434/api/chat"
        return httpx.Response(
            200,
            json={
                "message": {"content": json.dumps({"hs_code": "62044300"})},
                "prompt_eval_count": 140,
                "eval_count": 25,
            },
        )

    cfg = VlmConfig(
        provider="ollama",
        base_url="http://127.0.0.1:11434",
        model="qwen2.5vl:7b",
        api_key="",
    )
    _, fields, _, meta = parse_pdf_document(
        FIXTURES_DIR / "cb_inv_blur_conf_05.pdf",
        doc_type_hint=DocumentType.CROSSBORDER_INVOICE,
        vlm_config=cfg,
        vlm_transport=httpx.MockTransport(ok_handler),
    )
    hs_field = next(f for f in fields if f.key == "hs_code")
    assert meta.parser_mode == "tiered_layout_plus_vlm(ollama)"
    assert meta.vlm_routed_fields == ["hs_code"]
    assert hs_field.source == "vlm_fallback"
    assert hs_field.value == "62044300"
    assert meta.estimated_tokens == 165

    # 2. Timeout must degrade gracefully without crashing or faking high confidence
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("simulated timeout")

    _, fields_fail, _, meta_fail = parse_pdf_document(
        FIXTURES_DIR / "cb_inv_blur_conf_05.pdf",
        doc_type_hint=DocumentType.CROSSBORDER_INVOICE,
        vlm_config=cfg,
        vlm_transport=httpx.MockTransport(timeout_handler),
    )
    hs_fail = next(f for f in fields_fail if f.key == "hs_code")
    assert meta_fail.parser_mode == "vlm_fallback_failed(ollama)"
    assert hs_fail.confidence < 0.85


def test_scanned_image_document_ingests_safely_into_hitl(
    engine: DocFlowEngine, tmp_path: Path
) -> None:
    from app.parser import render_pdf_page_png

    # Rasterize a PDF into a pure PNG image (no text layer)
    png_bytes = render_pdf_page_png(FIXTURES_DIR / "cb_inv_clean_01.pdf", page_num=1, zoom=1.0)
    img_path = tmp_path / "scanned_invoice.png"
    img_path.write_bytes(png_bytes)

    run = engine.ingest_and_process(
        img_path, "scanned_invoice.png", DocumentType.CROSSBORDER_INVOICE
    )
    # Without VLM enabled, a pure scanned image must never auto-approve; it interrupts for HITL
    assert run.status == WorkflowStatus.AWAITING_APPROVAL
    assert run.parse_meta.parser_mode == "image_scan_no_vlm"
    assert any(i.code == "MISSING_FIELD" for i in run.issues)

