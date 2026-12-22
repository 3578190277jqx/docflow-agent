"""Standard MCP Server (FastMCP) + in-process traceable dispatcher for ERP/MES tools.

Run standalone over stdio:
    uv run python -m app.mcp_server
"""

from __future__ import annotations

import os
import time
import uuid
from typing import Any

try:
    from mcp.server.mcpserver import MCPServer as _MCPServer
except ImportError:  # pragma: no cover - fallback for mcp v1
    from mcp.server.fastmcp import FastMCP as _MCPServer

from app.db import Database
from app.models import McpCallRecord, utc_now_iso

DEFAULT_DB_PATH = os.getenv("DOCFLOW_DB_PATH", "data/docflow.sqlite3")

mcp = _MCPServer("docflow-erp-mes-mcp")


def _get_default_db() -> Database:
    return Database(DEFAULT_DB_PATH)


@mcp.tool()
def erp_get_order(po_number: str) -> dict[str, Any]:
    """Query cross-border ERP purchase order master data by PO number."""
    db = _get_default_db()
    order = db.get_erp_order(po_number)
    if not order:
        return {"found": False, "po_number": po_number}
    return {"found": True, "order": order}


@mcp.tool()
def erp_sync_invoice(
    invoice_no: str,
    po_number: str,
    decision: str,
    total_amount: str,
    idempotency_key: str,
) -> dict[str, Any]:
    """Idempotently sync approved/rejected commercial invoice result back to ERP."""
    db = _get_default_db()
    result, replayed = db.record_external_dispatch(
        idempotency_key=idempotency_key,
        target_system="ERP",
        reference_no=invoice_no or po_number,
        action=f"invoice_{decision}",
        payload={
            "invoice_no": invoice_no,
            "po_number": po_number,
            "decision": decision,
            "total_amount": total_amount,
        },
    )
    return {**result, "idempotent_replay": replayed}


@mcp.tool()
def mes_get_spec(part_no: str) -> dict[str, Any]:
    """Query manufacturing MES part specification, tolerance bounds, and AQL limit."""
    db = _get_default_db()
    spec = db.get_mes_spec(part_no)
    if not spec:
        return {"found": False, "part_no": part_no}
    return {"found": True, "spec": spec}


@mcp.tool()
def mes_dispatch_iqc(
    lot_no: str,
    part_no: str,
    decision: str,
    issues_count: int,
    idempotency_key: str,
) -> dict[str, Any]:
    """Idempotently release incoming lot into inventory or open an NCR ticket in MES."""
    db = _get_default_db()
    action = "release_lot_to_inventory" if decision == "approve" else "create_ncr_quarantine_ticket"
    result, replayed = db.record_external_dispatch(
        idempotency_key=idempotency_key,
        target_system="MES",
        reference_no=lot_no or part_no,
        action=action,
        payload={
            "lot_no": lot_no,
            "part_no": part_no,
            "decision": decision,
            "issues_count": issues_count,
        },
    )
    return {**result, "idempotent_replay": replayed}


class McpToolClient:
    """Executes the exact MCP tool contract against a scoped Database and records traces."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def call(self, tool_name: str, arguments: dict[str, Any]) -> McpCallRecord:
        t0 = time.perf_counter()
        replayed = False

        if tool_name == "erp_get_order":
            order = self.db.get_erp_order(str(arguments.get("po_number", "")))
            result: dict[str, Any] = (
                {"found": True, "order": order}
                if order
                else {"found": False, "po_number": arguments.get("po_number", "")}
            )
        elif tool_name == "erp_sync_invoice":
            res, replayed = self.db.record_external_dispatch(
                idempotency_key=str(arguments["idempotency_key"]),
                target_system="ERP",
                reference_no=str(arguments.get("invoice_no") or arguments.get("po_number")),
                action=f"invoice_{arguments['decision']}",
                payload=arguments,
            )
            result = {**res, "idempotent_replay": replayed}
        elif tool_name == "mes_get_spec":
            spec = self.db.get_mes_spec(str(arguments.get("part_no", "")))
            result = (
                {"found": True, "spec": spec}
                if spec
                else {"found": False, "part_no": arguments.get("part_no", "")}
            )
        elif tool_name == "mes_dispatch_iqc":
            decision = str(arguments["decision"])
            action = (
                "release_lot_to_inventory"
                if decision == "approve"
                else "create_ncr_quarantine_ticket"
            )
            res, replayed = self.db.record_external_dispatch(
                idempotency_key=str(arguments["idempotency_key"]),
                target_system="MES",
                reference_no=str(arguments.get("lot_no") or arguments.get("part_no")),
                action=action,
                payload=arguments,
            )
            result = {**res, "idempotent_replay": replayed}
        else:
            raise ValueError(f"Unknown MCP tool: {tool_name}")

        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        return McpCallRecord(
            id=f"mcp_{uuid.uuid4().hex[:10]}",
            tool_name=tool_name,
            arguments=arguments,
            result=result,
            latency_ms=latency_ms,
            idempotent_replay=replayed,
            created_at=utc_now_iso(),
        )


if __name__ == "__main__":
    mcp.run()
