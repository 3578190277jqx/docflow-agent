from __future__ import annotations

import os
import time
import uuid
from pathlib import Path
from typing import Any, Iterator

from app.db import ConflictError, Database
from app.graph import DocFlowState, build_docflow_graph, stream_docflow_graph
from app.mcp_server import McpToolClient
from app.models import (
    ApprovalRequest,
    AuditEvent,
    DocumentType,
    McpCallRecord,
    NotificationRecord,
    PolicyConfig,
    Severity,
    WorkflowRun,
    WorkflowStatus,
    utc_now_iso,
)
from app.rules import validate_document
from app.vlm import VlmConfig


class DocFlowEngine:
    """Durable, versioned document workflow orchestrator powered by LangGraph StateGraph."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.mcp = McpToolClient(db)
        self.graph = build_docflow_graph(self.mcp, self._dispatch_external)

    def ingest_and_process(
        self,
        pdf_path: str | Path,
        filename: str,
        doc_type_hint: DocumentType | None = None,
        auto_dispatch_clean: bool = True,
    ) -> WorkflowRun:
        final_run: WorkflowRun | None = None
        for ev in self.ingest_and_process_stream(
            pdf_path=pdf_path,
            filename=filename,
            doc_type_hint=doc_type_hint,
            auto_dispatch_clean=auto_dispatch_clean,
            pacing_delay_s=0.0,
        ):
            if ev["event"] == "complete":
                final_run = WorkflowRun(**ev["run"])
        assert final_run is not None
        return final_run

    def ingest_and_process_stream(
        self,
        pdf_path: str | Path,
        filename: str,
        doc_type_hint: DocumentType | None = None,
        auto_dispatch_clean: bool | None = None,
        pacing_delay_s: float = 0.16,
    ) -> Iterator[dict[str, Any]]:
        policy = self.db.get_policy()
        run_id = f"run_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        vlm_cfg: VlmConfig | None = None
        if policy.vlm_provider == "ollama":
            vlm_cfg = VlmConfig(
                provider="ollama",
                base_url=(policy.vlm_base_url or "http://127.0.0.1:11434").rstrip("/"),
                model=policy.vlm_model or "qwen2.5vl:7b",
                api_key="",
            )
        elif policy.vlm_provider == "openai_compat":
            vlm_cfg = VlmConfig(
                provider="openai_compat",
                base_url=(policy.vlm_base_url or "https://api.openai.com/v1").rstrip("/"),
                model=policy.vlm_model or "gpt-4o-mini",
                api_key=os.getenv("DOCFLOW_VLM_API_KEY", "").strip(),
            )
        initial_state: DocFlowState = {
            "run_id": run_id,
            "pdf_path": str(pdf_path),
            "filename": filename,
            "doc_type_hint": doc_type_hint,
            "vlm_config": vlm_cfg,
            "auto_dispatch_clean": (
                policy.auto_dispatch_clean if auto_dispatch_clean is None else auto_dispatch_clean
            ),
            "confidence_threshold": policy.confidence_threshold,
            "price_tolerance": policy.price_tolerance,
            "t0": time.perf_counter(),
            "pacing_delay_s": pacing_delay_s,
            "events": [],
            "mcp_calls": [],
            "spans": [],
        }

        final_state: dict[str, Any] = dict(initial_state)
        for node_name, merged in stream_docflow_graph(
            self.graph, initial_state, pacing_delay_s=pacing_delay_s
        ):
            final_state = merged
            if node_name == "ingest":
                yield {
                    "event": "stage",
                    "stage": "ingest",
                    "status": "done",
                    "message": f"Loaded {filename} ({merged.get('size_kb', 0)} KB) via LangGraph [{run_id}]",
                    "filename": filename,
                    "latency_ms": merged.get("ingest_ms", 0.0),
                }
            elif node_name == "parse":
                pm = merged["parse_meta"]
                yield {
                    "event": "stage",
                    "stage": "parse",
                    "status": "done",
                    "parser_mode": pm.parser_mode,
                    "field_count": len(merged["fields"]),
                    "line_items_count": len(merged["line_items"]),
                    "vlm_routed_fields": pm.vlm_routed_fields,
                    "latency_ms": pm.parse_latency_ms,
                    "estimated_tokens": pm.estimated_tokens,
                }
            elif node_name == "mcp_lookup":
                yield {
                    "event": "stage",
                    "stage": "mcp_lookup",
                    "status": "done",
                    "tool_name": merged["lookup_tool"],
                    "found": merged.get("external_record") is not None,
                    "master_snapshot": merged.get("external_record"),
                    "latency_ms": merged.get("lookup_ms", 0.0),
                }
            elif node_name == "validate":
                issues = merged["issues"]
                yield {
                    "event": "stage",
                    "stage": "validate",
                    "status": "done",
                    "issues_count": len(issues),
                    "issue_codes": [i.code for i in issues],
                    "latency_ms": merged.get("val_ms", 0.0),
                }

        run = WorkflowRun(
            run_id=run_id,
            doc_type=final_state["doc_type"],
            filename=filename,
            status=final_state["status"],
            version=1,
            requires_human_approval=final_state["requires_human_approval"],
            approval_reason=final_state.get("approval_reason"),
            fields=final_state["fields"],
            line_items=final_state["line_items"],
            issues=final_state["issues"],
            parse_meta=final_state["parse_meta"],
            master_snapshot=final_state.get("external_record"),
            spans=final_state.get("spans", []),
            graph_engine="langgraph",
            mcp_calls=final_state.get("mcp_calls", []),
            audit_events=final_state.get("events", []),
            created_at=now,
            updated_at=now,
        )
        self.db.save_new_run(
            run,
            str(Path(pdf_path).resolve()),
            run.audit_events,
            run.mcp_calls,
        )
        if run.status == WorkflowStatus.AWAITING_APPROVAL and policy.notify_on_hitl:
            self._emit_mock_notification(
                policy=policy,
                run_id=run.run_id,
                title=f"待人工复核 · {run.filename}",
                summary=f"拦截到 {len(run.issues)} 项异常 ({', '.join(i.code for i in run.issues[:3])})，已挂起等待审批。",
                severity="warn",
                extra={"status": run.status.value, "issues": [i.code for i in run.issues]},
            )
        yield {
            "event": "complete",
            "stage": "decision",
            "status": run.status.value,
            "run": run.model_dump(),
        }

    def revalidate_run(self, run_id: str) -> WorkflowRun:
        """Re-run deterministic validation on an existing run using the latest hot-reloaded policy."""
        run, _ = self.db.get_run(run_id)
        policy = self.db.get_policy()
        updated_fields = [f.model_copy(deep=True) for f in run.fields]
        updated_items = [item.model_copy(deep=True) for item in run.line_items]
        fmap = {f.key: f for f in updated_fields}

        new_mcp_calls: list[McpCallRecord] = []
        external_record = run.master_snapshot
        if external_record is None:
            if run.doc_type == DocumentType.CROSSBORDER_INVOICE:
                po_no = fmap["po_number"].value.strip() if "po_number" in fmap else ""
                if po_no:
                    call = self.mcp.call("erp_get_order", {"po_number": po_no})
                    new_mcp_calls.append(call)
                    external_record = call.result.get("order")
            else:
                part_no = fmap["part_no"].value.strip() if "part_no" in fmap else ""
                if part_no:
                    call = self.mcp.call("mes_get_spec", {"part_no": part_no})
                    new_mcp_calls.append(call)
                    external_record = call.result.get("spec")

        issues = validate_document(
            run.doc_type,
            updated_fields,
            external_record,
            line_items=updated_items,
            confidence_threshold=policy.confidence_threshold,
            price_tolerance=policy.price_tolerance,
        )
        has_blocking = any(i.severity in (Severity.ERROR, Severity.WARNING) for i in issues)

        if has_blocking:
            new_status = WorkflowStatus.AWAITING_APPROVAL
            requires_approval = True
            reason = f"Policy recheck (conf>={policy.confidence_threshold:.2f}) flagged {len(issues)} issue(s)."
        else:
            requires_approval = False
            reason = None
            if policy.auto_dispatch_clean:
                dispatch_call = self._dispatch_external(
                    run_id=run_id,
                    doc_type=run.doc_type,
                    fmap=fmap,
                    decision="approve",
                    issues_count=0,
                )
                new_mcp_calls.append(dispatch_call)
                new_status = WorkflowStatus.DISPATCHED
            else:
                new_status = WorkflowStatus.AUTO_APPROVED

        ev = AuditEvent(
            id=f"ev_{uuid.uuid4().hex[:10]}",
            run_id=run_id,
            version=run.version + 1,
            event_type="policy_revalidated",
            actor="docflow.policy",
            detail={
                "confidence_threshold": policy.confidence_threshold,
                "price_tolerance": policy.price_tolerance,
                "issues_count": len(issues),
                "new_status": new_status.value,
            },
            created_at=utc_now_iso(),
        )
        self.db.update_run_atomic(
            run_id=run_id,
            expected_version=run.version,
            new_status=new_status,
            requires_human_approval=requires_approval,
            approval_reason=reason,
            fields=updated_fields,
            issues=issues,
            events=[ev],
            mcp_calls=new_mcp_calls,
            master_snapshot=external_record,
        )
        refreshed, _ = self.db.get_run(run_id)
        return refreshed

    def submit_approval(self, run_id: str, req: ApprovalRequest) -> WorkflowRun:
        run, _ = self.db.get_run(run_id)
        if run.status != WorkflowStatus.AWAITING_APPROVAL:
            raise ConflictError(
                f"Run {run_id} is in status '{run.status.value}' and cannot be reviewed."
            )
        if run.version != req.version:
            raise ConflictError(
                f"Stale version: client sent v{req.version}, latest is v{run.version}."
            )

        updated_fields = [f.model_copy(deep=True) for f in run.fields]
        updated_items = [item.model_copy(deep=True) for item in run.line_items]
        overrides_applied: dict[str, dict[str, str]] = {}
        for f in updated_fields:
            if f.key in req.field_overrides:
                new_val = req.field_overrides[f.key].strip()
                if new_val != f.value:
                    f.original_value = f.original_value or f.value
                    overrides_applied[f.key] = {"old": f.value, "new": new_val}
                    f.value = new_val
                    f.confidence = 1.0
                    f.source = "human_override"

        fmap = {f.key: f for f in updated_fields}
        new_mcp_calls: list[McpCallRecord] = []
        new_events: list[AuditEvent] = []

        external_record = None
        if run.doc_type == DocumentType.CROSSBORDER_INVOICE:
            po_no = fmap["po_number"].value.strip() if "po_number" in fmap else ""
            if po_no:
                call = self.mcp.call("erp_get_order", {"po_number": po_no})
                new_mcp_calls.append(call)
                external_record = call.result.get("order")
        else:
            part_no = fmap["part_no"].value.strip() if "part_no" in fmap else ""
            if part_no:
                call = self.mcp.call("mes_get_spec", {"part_no": part_no})
                new_mcp_calls.append(call)
                external_record = call.result.get("spec")

        policy = self.db.get_policy()
        revalidated_issues = validate_document(
            run.doc_type,
            updated_fields,
            external_record,
            line_items=updated_items,
            confidence_threshold=policy.confidence_threshold,
            price_tolerance=policy.price_tolerance,
        )

        if overrides_applied:
            new_events.append(
                AuditEvent(
                    id=f"ev_{uuid.uuid4().hex[:10]}",
                    run_id=run_id,
                    version=run.version + 1,
                    event_type="human_fields_corrected",
                    actor=req.reviewer,
                    detail={"overrides": overrides_applied},
                    created_at=utc_now_iso(),
                )
            )

        dispatch_call = self._dispatch_external(
            run_id=run_id,
            doc_type=run.doc_type,
            fmap=fmap,
            decision=req.decision,
            issues_count=len(revalidated_issues),
        )
        new_mcp_calls.append(dispatch_call)

        new_status = (
            WorkflowStatus.DISPATCHED if req.decision == "approve" else WorkflowStatus.REJECTED
        )
        new_events.append(
            AuditEvent(
                id=f"ev_{uuid.uuid4().hex[:10]}",
                run_id=run_id,
                version=run.version + 1,
                event_type=f"human_{req.decision}d_and_dispatched",
                actor=req.reviewer,
                detail={
                    "comment": req.comment,
                    "remaining_issues": [i.code for i in revalidated_issues],
                    "mcp_tool": dispatch_call.tool_name,
                    "mcp_result": dispatch_call.result,
                },
                created_at=utc_now_iso(),
            )
        )

        self.db.update_run_atomic(
            run_id=run_id,
            expected_version=req.version,
            new_status=new_status,
            requires_human_approval=False,
            approval_reason=None,
            fields=updated_fields,
            issues=revalidated_issues,
            events=new_events,
            mcp_calls=new_mcp_calls,
            master_snapshot=external_record,
        )
        refreshed, _ = self.db.get_run(run_id)
        self._emit_mock_notification(
            policy=policy,
            run_id=run_id,
            title=f"审批完成 ({'已通过' if req.decision == 'approve' else '已驳回'}) · {run.filename}",
            summary=f"审核员 {req.reviewer} 执行 {req.decision}（v{refreshed.version}），已通过 MCP 同步。",
            severity="ok" if req.decision == "approve" else "error",
            extra={"decision": req.decision, "version": refreshed.version, "comment": req.comment},
        )
        return refreshed

    def _emit_mock_notification(
        self,
        policy: PolicyConfig,
        run_id: str,
        title: str,
        summary: str,
        severity: str,
        extra: dict[str, Any],
    ) -> None:
        channel = policy.webhook_channel
        if channel == "feishu":
            payload: dict[str, Any] = {
                "msg_type": "interactive",
                "card": {"header": {"title": {"content": title}}, "elements": [{"tag": "markdown", "content": summary}]},
                "meta": extra,
            }
        elif channel == "dingtalk":
            payload = {"msgtype": "markdown", "markdown": {"title": title, "text": summary}, "meta": extra}
        else:
            payload = {"text": f"*{title}*\n{summary}", "meta": extra}
        self.db.add_notification(
            NotificationRecord(
                id=f"ntf_{uuid.uuid4().hex[:10]}",
                run_id=run_id,
                channel=channel,
                title=title,
                summary=summary,
                severity=severity,
                payload=payload,
                status="delivered_mock",
                created_at=utc_now_iso(),
            )
        )

    def _dispatch_external(
        self,
        run_id: str,
        doc_type: DocumentType,
        fmap: dict,
        decision: str,
        issues_count: int,
    ) -> McpCallRecord:
        idem_key = f"{run_id}:{decision}"
        if doc_type == DocumentType.CROSSBORDER_INVOICE:
            return self.mcp.call(
                "erp_sync_invoice",
                {
                    "invoice_no": fmap["invoice_no"].value if "invoice_no" in fmap else "",
                    "po_number": fmap["po_number"].value if "po_number" in fmap else "",
                    "decision": decision,
                    "total_amount": fmap["total_amount"].value if "total_amount" in fmap else "",
                    "idempotency_key": idem_key,
                },
            )
        return self.mcp.call(
            "mes_dispatch_iqc",
            {
                "lot_no": fmap["lot_no"].value if "lot_no" in fmap else "",
                "part_no": fmap["part_no"].value if "part_no" in fmap else "",
                "decision": decision,
                "issues_count": issues_count,
                "idempotency_key": idem_key,
            },
        )
