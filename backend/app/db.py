from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from app.models import (
    AuditEvent,
    DocumentType,
    ErpOrderUpsert,
    ExtractedField,
    LineItem,
    McpCallRecord,
    MesSpecUpsert,
    NotificationRecord,
    ParseMetadata,
    PolicyConfig,
    SpanRecord,
    ValidationIssue,
    WorkflowRun,
    WorkflowStatus,
    utc_now_iso,
)


class ConflictError(Exception):
    """Raised on optimistic lock version mismatch or invalid state transition."""


class NotFoundError(Exception):
    """Raised when a workflow run or business record does not exist."""


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS workflow_runs (
    run_id TEXT PRIMARY KEY,
    doc_type TEXT NOT NULL,
    filename TEXT NOT NULL,
    pdf_path TEXT NOT NULL,
    status TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    requires_human_approval INTEGER NOT NULL DEFAULT 0,
    approval_reason TEXT,
    fields_json TEXT NOT NULL,
    line_items_json TEXT NOT NULL,
    issues_json TEXT NOT NULL,
    parse_meta_json TEXT NOT NULL,
    master_snapshot_json TEXT,
    spans_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_events (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    actor TEXT NOT NULL,
    detail_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES workflow_runs(run_id)
);

CREATE TABLE IF NOT EXISTS mcp_calls (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    idempotency_key TEXT,
    arguments_json TEXT NOT NULL,
    result_json TEXT NOT NULL,
    latency_ms REAL NOT NULL,
    idempotent_replay INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES workflow_runs(run_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_mcp_idempotency
ON mcp_calls(tool_name, idempotency_key)
WHERE idempotency_key IS NOT NULL;

CREATE TABLE IF NOT EXISTS erp_orders (
    po_number TEXT PRIMARY KEY,
    supplier TEXT NOT NULL,
    currency TEXT NOT NULL,
    sku TEXT NOT NULL,
    expected_qty REAL NOT NULL,
    expected_unit_price REAL NOT NULL,
    expected_total REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
);

CREATE TABLE IF NOT EXISTS mes_specs (
    part_no TEXT PRIMARY KEY,
    part_name TEXT NOT NULL,
    supplier TEXT NOT NULL,
    spec_min REAL NOT NULL,
    spec_max REAL NOT NULL,
    unit TEXT NOT NULL,
    aql_limit REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS external_dispatches (
    idempotency_key TEXT PRIMARY KEY,
    target_system TEXT NOT NULL,
    reference_no TEXT NOT NULL,
    action TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_policy (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    policy_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    channel TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    severity TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


SEED_ERP_ORDERS = [
    ("PO-2026-8801", "Shenzhen NovaTech Co., Ltd.", "USD", "SKU-BT-400", 500.0, 18.50, 9250.00, "open"),
    ("PO-2026-8802", "Ningbo Apex Homeware Ltd.", "USD", "SKU-HM-210", 300.0, 12.00, 3600.00, "open"),
    ("PO-2026-8803", "Guangzhou AeroPack Logistics", "EUR", "SKU-PK-905", 200.0, 24.00, 4800.00, "open"),
    ("PO-2026-8804", "Shenzhen NovaTech Co., Ltd.", "USD", "SKU-BT-402", 400.0, 15.00, 6000.00, "open"),
    ("PO-2026-8805", "Hangzhou SilkRoad Apparel", "USD", "SKU-AP-118", 250.0, 22.00, 5500.00, "open"),
    ("PO-2026-8807", "Shenzhen GlobalLink Supply", "USD", "MULTI-SKU", 350.0, 0.0, 6100.00, "open"),
]

SEED_MES_SPECS = [
    ("PN-SHAFT-12MM", "Precision Drive Shaft 12mm", "Suzhou Precision Metal Co.", 11.95, 12.05, "mm", 0.02),
    ("PN-GEAR-45T", "Helical Gear 45-Tooth", "Wuxi Mechatronics Ltd.", 44.90, 45.10, "mm", 0.015),
    ("PN-HOUSING-AL", "CNC Aluminum Motor Housing", "Dongguan DieCast Works", 80.00, 80.20, "mm", 0.025),
    ("PN-PCB-CTRL2", "Servo Controller PCB Rev2", "Kunshan Circuit Tech", 1.55, 1.65, "mm", 0.01),
]


class Database:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), isolation_level=None, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            yield conn
            if conn.in_transaction:
                conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def init_db(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(SCHEMA_SQL)
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(workflow_runs)").fetchall()
            }
            if "master_snapshot_json" not in cols:
                conn.execute("ALTER TABLE workflow_runs ADD COLUMN master_snapshot_json TEXT")
            if "spans_json" not in cols:
                conn.execute("ALTER TABLE workflow_runs ADD COLUMN spans_json TEXT")
        finally:
            conn.close()
        with self.transaction() as conn:
            conn.executemany(
                """
                INSERT OR IGNORE INTO erp_orders
                (po_number, supplier, currency, sku, expected_qty, expected_unit_price, expected_total, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                SEED_ERP_ORDERS,
            )
            conn.executemany(
                """
                INSERT OR IGNORE INTO mes_specs
                (part_no, part_name, supplier, spec_min, spec_max, unit, aql_limit)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                SEED_MES_SPECS,
            )

    def get_erp_order(self, po_number: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM erp_orders WHERE po_number = ?", (po_number.strip(),)
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def get_mes_spec(self, part_no: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM mes_specs WHERE part_no = ?", (part_no.strip(),)
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def record_external_dispatch(
        self,
        idempotency_key: str,
        target_system: str,
        reference_no: str,
        action: str,
        payload: dict[str, Any],
    ) -> tuple[dict[str, Any], bool]:
        with self.transaction() as conn:
            existing = conn.execute(
                "SELECT * FROM external_dispatches WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if existing:
                return (
                    {
                        "dispatch_id": existing["idempotency_key"],
                        "target_system": existing["target_system"],
                        "reference_no": existing["reference_no"],
                        "action": existing["action"],
                        "created_at": existing["created_at"],
                        "status": "already_dispatched",
                    },
                    True,
                )
            now = utc_now_iso()
            conn.execute(
                """
                INSERT INTO external_dispatches
                (idempotency_key, target_system, reference_no, action, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    idempotency_key,
                    target_system,
                    reference_no,
                    action,
                    json.dumps(payload, ensure_ascii=False),
                    now,
                ),
            )
            return (
                {
                    "dispatch_id": idempotency_key,
                    "target_system": target_system,
                    "reference_no": reference_no,
                    "action": action,
                    "created_at": now,
                    "status": "dispatched",
                },
                False,
            )

    def save_new_run(
        self,
        run: WorkflowRun,
        pdf_path: str,
        initial_events: list[AuditEvent],
        mcp_calls: list[McpCallRecord],
    ) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO workflow_runs (
                    run_id, doc_type, filename, pdf_path, status, version,
                    requires_human_approval, approval_reason,
                    fields_json, line_items_json, issues_json, parse_meta_json,
                    master_snapshot_json, spans_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run.run_id,
                    run.doc_type.value,
                    run.filename,
                    pdf_path,
                    run.status.value,
                    run.version,
                    1 if run.requires_human_approval else 0,
                    run.approval_reason,
                    json.dumps([f.model_dump() for f in run.fields], ensure_ascii=False),
                    json.dumps([i.model_dump() for i in run.line_items], ensure_ascii=False),
                    json.dumps([i.model_dump() for i in run.issues], ensure_ascii=False),
                    json.dumps(run.parse_meta.model_dump(), ensure_ascii=False),
                    json.dumps(run.master_snapshot, ensure_ascii=False)
                    if run.master_snapshot is not None
                    else None,
                    json.dumps([s.model_dump() for s in run.spans], ensure_ascii=False),
                    run.created_at,
                    run.updated_at,
                ),
            )
            for ev in initial_events:
                conn.execute(
                    """
                    INSERT INTO audit_events (id, run_id, version, event_type, actor, detail_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ev.id,
                        ev.run_id,
                        ev.version,
                        ev.event_type,
                        ev.actor,
                        json.dumps(ev.detail, ensure_ascii=False),
                        ev.created_at,
                    ),
                )
            for call in mcp_calls:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO mcp_calls
                    (id, run_id, tool_name, idempotency_key, arguments_json, result_json, latency_ms, idempotent_replay, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        call.id,
                        run.run_id,
                        call.tool_name,
                        call.arguments.get("idempotency_key"),
                        json.dumps(call.arguments, ensure_ascii=False),
                        json.dumps(call.result, ensure_ascii=False),
                        call.latency_ms,
                        1 if call.idempotent_replay else 0,
                        call.created_at,
                    ),
                )

    def update_run_atomic(
        self,
        run_id: str,
        expected_version: int,
        new_status: WorkflowStatus,
        requires_human_approval: bool,
        approval_reason: str | None,
        fields: list[ExtractedField],
        issues: list[ValidationIssue],
        events: list[AuditEvent],
        mcp_calls: list[McpCallRecord],
        master_snapshot: dict[str, Any] | None = None,
    ) -> int:
        now = utc_now_iso()
        new_version = expected_version + 1
        with self.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE workflow_runs
                SET status = ?,
                    version = ?,
                    requires_human_approval = ?,
                    approval_reason = ?,
                    fields_json = ?,
                    issues_json = ?,
                    master_snapshot_json = ?,
                    updated_at = ?
                WHERE run_id = ? AND version = ?
                """,
                (
                    new_status.value,
                    new_version,
                    1 if requires_human_approval else 0,
                    approval_reason,
                    json.dumps([f.model_dump() for f in fields], ensure_ascii=False),
                    json.dumps([i.model_dump() for i in issues], ensure_ascii=False),
                    json.dumps(master_snapshot, ensure_ascii=False)
                    if master_snapshot is not None
                    else None,
                    now,
                    run_id,
                    expected_version,
                ),
            )
            if cur.rowcount == 0:
                exists = conn.execute(
                    "SELECT version, status FROM workflow_runs WHERE run_id = ?", (run_id,)
                ).fetchone()
                if not exists:
                    raise NotFoundError(f"Workflow run {run_id} not found")
                raise ConflictError(
                    f"Version conflict on {run_id}: expected v{expected_version}, "
                    f"current is v{exists['version']} ({exists['status']})"
                )

            for ev in events:
                conn.execute(
                    """
                    INSERT INTO audit_events (id, run_id, version, event_type, actor, detail_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ev.id,
                        ev.run_id,
                        new_version,
                        ev.event_type,
                        ev.actor,
                        json.dumps(ev.detail, ensure_ascii=False),
                        ev.created_at,
                    ),
                )
            for call in mcp_calls:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO mcp_calls
                    (id, run_id, tool_name, idempotency_key, arguments_json, result_json, latency_ms, idempotent_replay, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        call.id,
                        run_id,
                        call.tool_name,
                        call.arguments.get("idempotency_key"),
                        json.dumps(call.arguments, ensure_ascii=False),
                        json.dumps(call.result, ensure_ascii=False),
                        call.latency_ms,
                        1 if call.idempotent_replay else 0,
                        call.created_at,
                    ),
                )
        return new_version

    def _hydrate_run(self, conn: sqlite3.Connection, row: sqlite3.Row) -> WorkflowRun:
        run_id = row["run_id"]
        ev_rows = conn.execute(
            "SELECT * FROM audit_events WHERE run_id = ? ORDER BY created_at ASC", (run_id,)
        ).fetchall()
        mcp_rows = conn.execute(
            "SELECT * FROM mcp_calls WHERE run_id = ? ORDER BY created_at ASC", (run_id,)
        ).fetchall()

        return WorkflowRun(
            run_id=run_id,
            doc_type=DocumentType(row["doc_type"]),
            filename=row["filename"],
            status=WorkflowStatus(row["status"]),
            version=row["version"],
            requires_human_approval=bool(row["requires_human_approval"]),
            approval_reason=row["approval_reason"],
            fields=[ExtractedField(**x) for x in json.loads(row["fields_json"])],
            line_items=[LineItem(**x) for x in json.loads(row["line_items_json"])],
            issues=[ValidationIssue(**x) for x in json.loads(row["issues_json"])],
            parse_meta=ParseMetadata(**json.loads(row["parse_meta_json"])),
            master_snapshot=json.loads(row["master_snapshot_json"])
            if "master_snapshot_json" in row.keys() and row["master_snapshot_json"]
            else None,
            spans=[SpanRecord(**s) for s in json.loads(row["spans_json"])]
            if "spans_json" in row.keys() and row["spans_json"]
            else [],
            mcp_calls=[
                McpCallRecord(
                    id=m["id"],
                    tool_name=m["tool_name"],
                    arguments=json.loads(m["arguments_json"]),
                    result=json.loads(m["result_json"]),
                    latency_ms=m["latency_ms"],
                    idempotent_replay=bool(m["idempotent_replay"]),
                    created_at=m["created_at"],
                )
                for m in mcp_rows
            ],
            audit_events=[
                AuditEvent(
                    id=e["id"],
                    run_id=e["run_id"],
                    version=e["version"],
                    event_type=e["event_type"],
                    actor=e["actor"],
                    detail=json.loads(e["detail_json"]),
                    created_at=e["created_at"],
                )
                for e in ev_rows
            ],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def get_run(self, run_id: str) -> tuple[WorkflowRun, str]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM workflow_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            if not row:
                raise NotFoundError(f"Workflow run {run_id} not found")
            return self._hydrate_run(conn, row), row["pdf_path"]
        finally:
            conn.close()

    def list_runs(self, doc_type: str | None = None) -> list[WorkflowRun]:
        conn = self._connect()
        try:
            if doc_type:
                rows = conn.execute(
                    "SELECT * FROM workflow_runs WHERE doc_type = ? ORDER BY created_at DESC",
                    (doc_type,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM workflow_runs ORDER BY created_at DESC"
                ).fetchall()
            return [self._hydrate_run(conn, r) for r in rows]
        finally:
            conn.close()

    def list_erp_orders(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM erp_orders ORDER BY po_number ASC").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def list_mes_specs(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM mes_specs ORDER BY part_no ASC").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def upsert_erp_order(self, order: ErpOrderUpsert) -> dict[str, Any]:
        data = {
            "po_number": order.po_number.strip(),
            "supplier": order.supplier.strip(),
            "currency": order.currency.strip().upper(),
            "sku": order.sku.strip(),
            "expected_qty": order.expected_qty,
            "expected_unit_price": order.expected_unit_price,
            "expected_total": order.expected_total,
            "status": order.status.strip() or "open",
        }
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO erp_orders
                (po_number, supplier, currency, sku, expected_qty, expected_unit_price, expected_total, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["po_number"],
                    data["supplier"],
                    data["currency"],
                    data["sku"],
                    data["expected_qty"],
                    data["expected_unit_price"],
                    data["expected_total"],
                    data["status"],
                ),
            )
        return data

    def upsert_mes_spec(self, spec: MesSpecUpsert) -> dict[str, Any]:
        data = {
            "part_no": spec.part_no.strip(),
            "part_name": spec.part_name.strip(),
            "supplier": spec.supplier.strip(),
            "spec_min": spec.spec_min,
            "spec_max": spec.spec_max,
            "unit": spec.unit.strip() or "mm",
            "aql_limit": spec.aql_limit,
        }
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO mes_specs
                (part_no, part_name, supplier, spec_min, spec_max, unit, aql_limit)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["part_no"],
                    data["part_name"],
                    data["supplier"],
                    data["spec_min"],
                    data["spec_max"],
                    data["unit"],
                    data["aql_limit"],
                ),
            )
        return data

    def reset_runs(self) -> int:
        with self.transaction() as conn:
            count = conn.execute("SELECT COUNT(*) FROM workflow_runs").fetchone()[0]
            conn.execute("DELETE FROM audit_events")
            conn.execute("DELETE FROM mcp_calls")
            conn.execute("DELETE FROM external_dispatches")
            conn.execute("DELETE FROM notifications")
            conn.execute("DELETE FROM workflow_runs")
            return int(count)

    def get_policy(self) -> PolicyConfig:
        conn = self._connect()
        try:
            row = conn.execute("SELECT policy_json FROM app_policy WHERE id = 1").fetchone()
            if not row:
                return PolicyConfig()
            return PolicyConfig(**json.loads(row["policy_json"]))
        finally:
            conn.close()

    def save_policy(self, policy: PolicyConfig) -> PolicyConfig:
        now = utc_now_iso()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO app_policy (id, policy_json, updated_at)
                VALUES (1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    policy_json = excluded.policy_json,
                    updated_at = excluded.updated_at
                """,
                (json.dumps(policy.model_dump(), ensure_ascii=False), now),
            )
        return policy

    def add_notification(self, rec: NotificationRecord) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO notifications
                (id, run_id, channel, title, summary, severity, payload_json, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.id,
                    rec.run_id,
                    rec.channel,
                    rec.title,
                    rec.summary,
                    rec.severity,
                    json.dumps(rec.payload, ensure_ascii=False),
                    rec.status,
                    rec.created_at,
                ),
            )

    def list_notifications(self, limit: int = 30) -> list[NotificationRecord]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM notifications ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [
                NotificationRecord(
                    id=r["id"],
                    run_id=r["run_id"],
                    channel=r["channel"],
                    title=r["title"],
                    summary=r["summary"],
                    severity=r["severity"],
                    payload=json.loads(r["payload_json"]),
                    status=r["status"],
                    created_at=r["created_at"],
                )
                for r in rows
            ]
        finally:
            conn.close()

    def get_analytics_summary(self) -> dict[str, Any]:
        runs = self.list_runs()
        total = len(runs)
        auto_passed = sum(
            1 for r in runs if r.status in (WorkflowStatus.DISPATCHED, WorkflowStatus.AUTO_APPROVED) and r.version == 1
        )
        awaiting = sum(1 for r in runs if r.status == WorkflowStatus.AWAITING_APPROVAL)
        rejected = sum(1 for r in runs if r.status == WorkflowStatus.REJECTED)
        avg_parse_ms = round(
            sum(r.parse_meta.parse_latency_ms for r in runs) / total, 2
        ) if total else 0.0
        avg_tokens = round(
            sum(r.parse_meta.estimated_tokens for r in runs) / total, 1
        ) if total else 0.0

        counts: dict[str, int] = {}
        for r in runs:
            for issue in r.issues:
                counts[issue.code] = counts.get(issue.code, 0) + 1
        breakdown = [
            {"code": code, "count": cnt}
            for code, cnt in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ]
        recent_notifications = [n.model_dump() for n in self.list_notifications(limit=20)]
        return {
            "total_runs": total,
            "auto_pass_rate": round(auto_passed / total, 4) if total else 0.0,
            "hitl_rate": round(awaiting / total, 4) if total else 0.0,
            "rejected_count": rejected,
            "avg_parse_ms": avg_parse_ms,
            "avg_tokens": avg_tokens,
            "issue_breakdown": breakdown,
            "recent_notifications": recent_notifications,
        }
