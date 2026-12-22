from __future__ import annotations

import uuid
from pathlib import Path

from app.db import ConflictError, Database
from app.mcp_server import McpToolClient
from app.models import (
    ApprovalRequest,
    AuditEvent,
    DocumentType,
    McpCallRecord,
    Severity,
    WorkflowRun,
    WorkflowStatus,
    utc_now_iso,
)
from app.parser import parse_pdf_document
from app.rules import validate_document


class DocFlowEngine:
    """Durable, versioned document workflow orchestrator with HITL and MCP dispatch."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.mcp = McpToolClient(db)

    def ingest_and_process(
        self,
        pdf_path: str | Path,
        filename: str,
        doc_type_hint: DocumentType | None = None,
        auto_dispatch_clean: bool = True,
    ) -> WorkflowRun:
        run_id = f"run_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        events: list[AuditEvent] = []
        mcp_calls: list[McpCallRecord] = []

        # Step 1: Parse PDF with bbox grounding
        doc_type, fields, line_items, parse_meta = parse_pdf_document(pdf_path, doc_type_hint)
        events.append(
            AuditEvent(
                id=f"ev_{uuid.uuid4().hex[:10]}",
                run_id=run_id,
                version=1,
                event_type="document_parsed",
                actor="docflow.parser",
                detail={
                    "doc_type": doc_type.value,
                    "parser_mode": parse_meta.parser_mode,
                    "vlm_routed_fields": parse_meta.vlm_routed_fields,
                    "latency_ms": parse_meta.parse_latency_ms,
                },
                created_at=utc_now_iso(),
            )
        )

        # Step 2: Query ERP or MES master data via MCP
        fmap = {f.key: f for f in fields}
        external_record = None
        if doc_type == DocumentType.CROSSBORDER_INVOICE:
            po_number = fmap.get("po_number").value.strip() if fmap.get("po_number") else ""
            if po_number:
                call = self.mcp.call("erp_get_order", {"po_number": po_number})
                mcp_calls.append(call)
                external_record = call.result.get("order")
        else:
            part_no = fmap.get("part_no").value.strip() if fmap.get("part_no") else ""
            if part_no:
                call = self.mcp.call("mes_get_spec", {"part_no": part_no})
                mcp_calls.append(call)
                external_record = call.result.get("spec")

        # Step 3: Deterministic validation
        issues = validate_document(doc_type, fields, external_record)
        has_blocking = any(i.severity in (Severity.ERROR, Severity.WARNING) for i in issues)

        events.append(
            AuditEvent(
                id=f"ev_{uuid.uuid4().hex[:10]}",
                run_id=run_id,
                version=1,
                event_type="deterministic_validation_completed",
                actor="docflow.rules",
                detail={
                    "issues_count": len(issues),
                    "issue_codes": [i.code for i in issues],
                },
                created_at=utc_now_iso(),
            )
        )

        # Step 4: Route to durable HITL interrupt or auto-dispatch
        if has_blocking:
            status = WorkflowStatus.AWAITING_APPROVAL
            requires_approval = True
            approval_reason = f"{len(issues)} validation issue(s) require human review before external sync."
            events.append(
                AuditEvent(
                    id=f"ev_{uuid.uuid4().hex[:10]}",
                    run_id=run_id,
                    version=1,
                    event_type="workflow_interrupted_for_hitl",
                    actor="docflow.orchestrator",
                    detail={"reason": approval_reason},
                    created_at=utc_now_iso(),
                )
            )
        else:
            requires_approval = False
            approval_reason = None
            if auto_dispatch_clean:
                dispatch_call = self._dispatch_external(
                    run_id=run_id,
                    doc_type=doc_type,
                    fmap=fmap,
                    decision="approve",
                    issues_count=0,
                )
                mcp_calls.append(dispatch_call)
                status = WorkflowStatus.DISPATCHED
                events.append(
                    AuditEvent(
                        id=f"ev_{uuid.uuid4().hex[:10]}",
                        run_id=run_id,
                        version=1,
                        event_type="auto_approved_and_dispatched",
                        actor="docflow.orchestrator",
                        detail={"mcp_tool": dispatch_call.tool_name, "result": dispatch_call.result},
                        created_at=utc_now_iso(),
                    )
                )
            else:
                status = WorkflowStatus.AUTO_APPROVED

        run = WorkflowRun(
            run_id=run_id,
            doc_type=doc_type,
            filename=filename,
            status=status,
            version=1,
            requires_human_approval=requires_approval,
            approval_reason=approval_reason,
            fields=fields,
            line_items=line_items,
            issues=issues,
            parse_meta=parse_meta,
            mcp_calls=mcp_calls,
            audit_events=events,
            created_at=now,
            updated_at=now,
        )
        self.db.save_new_run(run, str(Path(pdf_path).resolve()), events, mcp_calls)
        return run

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

        # Re-fetch master record & re-run deterministic rules after any human edits
        external_record = None
        if run.doc_type == DocumentType.CROSSBORDER_INVOICE:
            po_no = fmap.get("po_number").value.strip() if fmap.get("po_number") else ""
            if po_no:
                call = self.mcp.call("erp_get_order", {"po_number": po_no})
                new_mcp_calls.append(call)
                external_record = call.result.get("order")
        else:
            part_no = fmap.get("part_no").value.strip() if fmap.get("part_no") else ""
            if part_no:
                call = self.mcp.call("mes_get_spec", {"part_no": part_no})
                new_mcp_calls.append(call)
                external_record = call.result.get("spec")

        revalidated_issues = validate_document(run.doc_type, updated_fields, external_record)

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
        )
        refreshed, _ = self.db.get_run(run_id)
        return refreshed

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
