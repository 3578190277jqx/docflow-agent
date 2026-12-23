"""Real LangGraph StateGraph orchestration for DocFlow-Agent.

Graph topology:
    START -> ingest -> parse -> mcp_lookup -> validate
          -> (has_blocking ? hitl_interrupt : auto_dispatch) -> END

Each node emits a SpanRecord capturing start offset and duration (ms) for
LangSmith-style waterfall visualization in the frontend telemetry tab.
"""

from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Any, Callable, Iterator, TypedDict

from langgraph.graph import END, START, StateGraph

from app.mcp_server import McpToolClient
from app.models import (
    AuditEvent,
    DocumentType,
    ExtractedField,
    LineItem,
    McpCallRecord,
    ParseMetadata,
    Severity,
    SpanRecord,
    ValidationIssue,
    WorkflowStatus,
    utc_now_iso,
)
from app.parser import parse_pdf_document
from app.rules import validate_document
from app.vlm import VlmConfig


class DocFlowState(TypedDict, total=False):
    run_id: str
    pdf_path: str
    filename: str
    doc_type_hint: DocumentType | None
    vlm_config: VlmConfig | None
    auto_dispatch_clean: bool
    confidence_threshold: float
    price_tolerance: float
    t0: float
    pacing_delay_s: float
    size_kb: float
    ingest_ms: float
    doc_type: DocumentType
    fields: list[ExtractedField]
    line_items: list[LineItem]
    parse_meta: ParseMetadata
    lookup_tool: str
    lookup_ms: float
    external_record: dict[str, Any] | None
    issues: list[ValidationIssue]
    val_ms: float
    has_blocking: bool
    status: WorkflowStatus
    requires_human_approval: bool
    approval_reason: str | None
    events: list[AuditEvent]
    mcp_calls: list[McpCallRecord]
    spans: list[SpanRecord]


def build_docflow_graph(
    mcp_client: McpToolClient,
    dispatch_fn: Callable[[str, DocumentType, dict[str, ExtractedField], str, int], McpCallRecord],
):
    """Compile and return the LangGraph StateGraph for DocFlow-Agent."""

    def _rel_ms(t0: float) -> float:
        return round((time.perf_counter() - t0) * 1000, 2)

    def node_ingest(state: DocFlowState) -> dict[str, Any]:
        t0 = state["t0"]
        start_ms = _rel_ms(t0)
        ts = time.perf_counter()
        p = Path(state["pdf_path"])
        size_kb = round(p.stat().st_size / 1024, 1) if p.exists() else 0.0
        dur = round((time.perf_counter() - ts) * 1000, 2)
        span = SpanRecord(
            name="Ingest Document",
            node="ingest",
            start_ms=start_ms,
            duration_ms=dur,
            status="ok",
            meta={"filename": state["filename"], "size_kb": size_kb},
        )
        return {
            "size_kb": size_kb,
            "ingest_ms": dur,
            "spans": [*state.get("spans", []), span],
        }

    def node_parse(state: DocFlowState) -> dict[str, Any]:
        t0 = state["t0"]
        start_ms = _rel_ms(t0)
        doc_type, fields, line_items, parse_meta = parse_pdf_document(
            state["pdf_path"],
            state.get("doc_type_hint"),
            vlm_config=state.get("vlm_config"),
        )
        ev = AuditEvent(
            id=f"ev_{uuid.uuid4().hex[:10]}",
            run_id=state["run_id"],
            version=1,
            event_type="document_parsed",
            actor="langgraph.parse",
            detail={
                "doc_type": doc_type.value,
                "parser_mode": parse_meta.parser_mode,
                "vlm_routed_fields": parse_meta.vlm_routed_fields,
                "line_items_count": len(line_items),
                "latency_ms": parse_meta.parse_latency_ms,
            },
            created_at=utc_now_iso(),
        )
        span = SpanRecord(
            name=f"Parse ({parse_meta.parser_mode})",
            node="parse",
            start_ms=start_ms,
            duration_ms=parse_meta.parse_latency_ms,
            status="warn" if parse_meta.vlm_routed_fields else "ok",
            meta={
                "fields": len(fields),
                "line_items": len(line_items),
                "tokens": parse_meta.estimated_tokens,
            },
        )
        return {
            "doc_type": doc_type,
            "fields": fields,
            "line_items": line_items,
            "parse_meta": parse_meta,
            "events": [*state.get("events", []), ev],
            "spans": [*state.get("spans", []), span],
        }

    def node_mcp_lookup(state: DocFlowState) -> dict[str, Any]:
        t0 = state["t0"]
        start_ms = _rel_ms(t0)
        doc_type = state["doc_type"]
        fmap = {f.key: f for f in state["fields"]}
        mcp_calls = list(state.get("mcp_calls", []))
        external_record: dict[str, Any] | None = None
        lookup_tool = (
            "erp_get_order"
            if doc_type == DocumentType.CROSSBORDER_INVOICE
            else "mes_get_spec"
        )
        lookup_ms = 0.0
        if doc_type == DocumentType.CROSSBORDER_INVOICE:
            po_no = fmap["po_number"].value.strip() if "po_number" in fmap else ""
            if po_no:
                call = mcp_client.call("erp_get_order", {"po_number": po_no})
                mcp_calls.append(call)
                external_record = call.result.get("order")
                lookup_ms = call.latency_ms
        else:
            part_no = fmap["part_no"].value.strip() if "part_no" in fmap else ""
            if part_no:
                call = mcp_client.call("mes_get_spec", {"part_no": part_no})
                mcp_calls.append(call)
                external_record = call.result.get("spec")
                lookup_ms = call.latency_ms

        span = SpanRecord(
            name=f"MCP {lookup_tool}",
            node="mcp_lookup",
            start_ms=start_ms,
            duration_ms=lookup_ms,
            status="ok" if external_record is not None else "error",
            meta={"found": external_record is not None},
        )
        return {
            "lookup_tool": lookup_tool,
            "lookup_ms": lookup_ms,
            "external_record": external_record,
            "mcp_calls": mcp_calls,
            "spans": [*state.get("spans", []), span],
        }

    def node_validate(state: DocFlowState) -> dict[str, Any]:
        t0 = state["t0"]
        start_ms = _rel_ms(t0)
        ts = time.perf_counter()
        line_items = [item.model_copy(deep=True) for item in state["line_items"]]
        issues = validate_document(
            state["doc_type"],
            state["fields"],
            state.get("external_record"),
            line_items=line_items,
            confidence_threshold=state.get("confidence_threshold", 0.85),
            price_tolerance=state.get("price_tolerance", 0.01),
        )
        val_ms = round((time.perf_counter() - ts) * 1000, 2)
        has_blocking = any(i.severity in (Severity.ERROR, Severity.WARNING) for i in issues)
        ev = AuditEvent(
            id=f"ev_{uuid.uuid4().hex[:10]}",
            run_id=state["run_id"],
            version=1,
            event_type="deterministic_validation_completed",
            actor="langgraph.validate",
            detail={"issues_count": len(issues), "issue_codes": [i.code for i in issues]},
            created_at=utc_now_iso(),
        )
        span = SpanRecord(
            name="Deterministic Rules",
            node="validate",
            start_ms=start_ms,
            duration_ms=val_ms,
            status="error" if has_blocking else "ok",
            meta={"issues_count": len(issues)},
        )
        return {
            "line_items": line_items,
            "issues": issues,
            "val_ms": val_ms,
            "has_blocking": has_blocking,
            "events": [*state.get("events", []), ev],
            "spans": [*state.get("spans", []), span],
        }

    def route_after_validate(state: DocFlowState) -> str:
        return "hitl_interrupt" if state["has_blocking"] else "auto_dispatch"

    def node_hitl_interrupt(state: DocFlowState) -> dict[str, Any]:
        t0 = state["t0"]
        start_ms = _rel_ms(t0)
        ts = time.perf_counter()
        reason = f"{len(state['issues'])} validation issue(s) require human review before external sync."
        ev = AuditEvent(
            id=f"ev_{uuid.uuid4().hex[:10]}",
            run_id=state["run_id"],
            version=1,
            event_type="workflow_interrupted_for_hitl",
            actor="langgraph.hitl_interrupt",
            detail={"reason": reason},
            created_at=utc_now_iso(),
        )
        dur = round((time.perf_counter() - ts) * 1000, 2)
        span = SpanRecord(
            name="HITL Interrupt Gate",
            node="hitl_interrupt",
            start_ms=start_ms,
            duration_ms=dur,
            status="warn",
            meta={"reason": reason},
        )
        return {
            "status": WorkflowStatus.AWAITING_APPROVAL,
            "requires_human_approval": True,
            "approval_reason": reason,
            "events": [*state.get("events", []), ev],
            "spans": [*state.get("spans", []), span],
        }

    def node_auto_dispatch(state: DocFlowState) -> dict[str, Any]:
        t0 = state["t0"]
        start_ms = _rel_ms(t0)
        ts = time.perf_counter()
        mcp_calls = list(state.get("mcp_calls", []))
        events = list(state.get("events", []))
        if state.get("auto_dispatch_clean", True):
            fmap = {f.key: f for f in state["fields"]}
            dispatch_call = dispatch_fn(
                state["run_id"], state["doc_type"], fmap, "approve", 0
            )
            mcp_calls.append(dispatch_call)
            events.append(
                AuditEvent(
                    id=f"ev_{uuid.uuid4().hex[:10]}",
                    run_id=state["run_id"],
                    version=1,
                    event_type="auto_approved_and_dispatched",
                    actor="langgraph.auto_dispatch",
                    detail={"mcp_tool": dispatch_call.tool_name, "result": dispatch_call.result},
                    created_at=utc_now_iso(),
                )
            )
            status = WorkflowStatus.DISPATCHED
            name = f"MCP {dispatch_call.tool_name}"
        else:
            status = WorkflowStatus.AUTO_APPROVED
            name = "Auto Approve"
        dur = round((time.perf_counter() - ts) * 1000, 2)
        span = SpanRecord(
            name=name,
            node="auto_dispatch",
            start_ms=start_ms,
            duration_ms=dur,
            status="ok",
            meta={"status": status.value},
        )
        return {
            "status": status,
            "requires_human_approval": False,
            "approval_reason": None,
            "mcp_calls": mcp_calls,
            "events": events,
            "spans": [*state.get("spans", []), span],
        }

    builder = StateGraph(DocFlowState)
    builder.add_node("ingest", node_ingest)
    builder.add_node("parse", node_parse)
    builder.add_node("mcp_lookup", node_mcp_lookup)
    builder.add_node("validate", node_validate)
    builder.add_node("hitl_interrupt", node_hitl_interrupt)
    builder.add_node("auto_dispatch", node_auto_dispatch)

    builder.add_edge(START, "ingest")
    builder.add_edge("ingest", "parse")
    builder.add_edge("parse", "mcp_lookup")
    builder.add_edge("mcp_lookup", "validate")
    builder.add_conditional_edges(
        "validate",
        route_after_validate,
        {
            "hitl_interrupt": "hitl_interrupt",
            "auto_dispatch": "auto_dispatch",
        },
    )
    builder.add_edge("hitl_interrupt", END)
    builder.add_edge("auto_dispatch", END)

    return builder.compile()


def stream_docflow_graph(
    compiled_graph: Any,
    initial_state: DocFlowState,
    pacing_delay_s: float = 0.0,
) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield (node_name, merged_state) after each LangGraph node finishes."""
    merged: dict[str, Any] = dict(initial_state)
    for update in compiled_graph.stream(initial_state, stream_mode="updates"):
        for node_name, delta in update.items():
            if isinstance(delta, dict):
                merged.update(delta)
            yield node_name, dict(merged)
            if pacing_delay_s > 0 and node_name not in ("hitl_interrupt", "auto_dispatch"):
                time.sleep(pacing_delay_s)
