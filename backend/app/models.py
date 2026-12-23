from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class DocumentType(str, Enum):
    CROSSBORDER_INVOICE = "crossborder_invoice"
    MANUFACTURING_IQC = "manufacturing_iqc"


class WorkflowStatus(str, Enum):
    INGESTED = "ingested"
    PARSED = "parsed"
    VALIDATED = "validated"
    AWAITING_APPROVAL = "awaiting_approval"
    AUTO_APPROVED = "auto_approved"
    APPROVED = "approved"
    REJECTED = "rejected"
    DISPATCHED = "dispatched"


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class BBox(BaseModel):
    """Normalized bounding box [0..1] relative to page width/height."""

    page: int = 1
    x0: float = Field(ge=0.0, le=1.0)
    y0: float = Field(ge=0.0, le=1.0)
    x1: float = Field(ge=0.0, le=1.0)
    y1: float = Field(ge=0.0, le=1.0)


class ExtractedField(BaseModel):
    key: str
    label: str
    value: str
    confidence: float = Field(ge=0.0, le=1.0)
    bbox: BBox | None = None
    source: str = "layout_parser"  # layout_parser | vlm_fallback | human_override
    original_value: str | None = None


class SpanRecord(BaseModel):
    """LangGraph node execution span for latency waterfall tracing."""

    name: str
    node: str
    start_ms: float = 0.0
    duration_ms: float = 0.0
    status: str = "ok"  # ok | warn | error
    meta: dict[str, Any] = Field(default_factory=dict)


class LineItem(BaseModel):
    line_no: int
    sku_or_item: str
    description: str = ""
    quantity: float = 0.0
    unit_price: float = 0.0
    line_total: float = 0.0
    spec_min: float | None = None
    spec_max: float | None = None
    measured_value: float | None = None
    bbox: BBox | None = None
    status: str = "ok"  # ok | error
    note: str | None = None


class ValidationIssue(BaseModel):
    code: str
    severity: Severity
    message: str
    field_keys: list[str] = Field(default_factory=list)
    expected: str | None = None
    actual: str | None = None


class McpCallRecord(BaseModel):
    id: str
    tool_name: str
    arguments: dict[str, Any]
    result: dict[str, Any]
    latency_ms: float
    idempotent_replay: bool = False
    created_at: str


class AuditEvent(BaseModel):
    id: str
    run_id: str
    version: int
    event_type: str
    actor: str
    detail: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class ParseMetadata(BaseModel):
    page_count: int
    page_width: float
    page_height: float
    parser_mode: str = "layout_deterministic"
    vlm_routed_fields: list[str] = Field(default_factory=list)
    parse_latency_ms: float = 0.0
    estimated_tokens: int = 0


class WorkflowRun(BaseModel):
    run_id: str
    doc_type: DocumentType
    filename: str
    status: WorkflowStatus
    version: int
    requires_human_approval: bool
    approval_reason: str | None = None
    fields: list[ExtractedField] = Field(default_factory=list)
    line_items: list[LineItem] = Field(default_factory=list)
    issues: list[ValidationIssue] = Field(default_factory=list)
    parse_meta: ParseMetadata
    master_snapshot: dict[str, Any] | None = None
    spans: list[SpanRecord] = Field(default_factory=list)
    graph_engine: str = "langgraph"
    mcp_calls: list[McpCallRecord] = Field(default_factory=list)
    audit_events: list[AuditEvent] = Field(default_factory=list)
    created_at: str
    updated_at: str


class ApprovalRequest(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    version: int = Field(ge=1)
    reviewer: str = "reviewer@docflow.demo"
    comment: str = ""
    field_overrides: dict[str, str] = Field(default_factory=dict)


class PolicyConfig(BaseModel):
    confidence_threshold: float = Field(default=0.85, ge=0.5, le=0.99)
    price_tolerance: float = Field(default=0.01, ge=0.0, le=5.0)
    auto_dispatch_clean: bool = True
    webhook_channel: str = Field(default="feishu", pattern="^(feishu|dingtalk|slack)$")
    notify_on_hitl: bool = True
    vlm_provider: str = Field(default="none", pattern="^(none|ollama|openai_compat)$")
    vlm_base_url: str = Field(default="", max_length=256)
    vlm_model: str = Field(default="", max_length=128)


class VlmTestRequest(BaseModel):
    provider: str = Field(pattern="^(none|ollama|openai_compat)$")
    base_url: str = Field(default="", max_length=256)
    model: str = Field(default="", max_length=128)
    api_key: str = Field(default="", max_length=256)


class NotificationRecord(BaseModel):
    id: str
    run_id: str
    channel: str
    title: str
    summary: str
    severity: str
    payload: dict[str, Any] = Field(default_factory=dict)
    status: str = "delivered_mock"
    created_at: str


class ErpOrderUpsert(BaseModel):
    po_number: str = Field(min_length=2, max_length=64)
    supplier: str = Field(min_length=1, max_length=120)
    currency: str = Field(default="USD", min_length=3, max_length=6)
    sku: str = Field(min_length=1, max_length=64)
    expected_qty: float = Field(gt=0)
    expected_unit_price: float = Field(ge=0)
    expected_total: float = Field(ge=0)
    status: str = Field(default="open", max_length=32)


class MesSpecUpsert(BaseModel):
    part_no: str = Field(min_length=2, max_length=64)
    part_name: str = Field(min_length=1, max_length=120)
    supplier: str = Field(min_length=1, max_length=120)
    spec_min: float
    spec_max: float
    unit: str = Field(default="mm", max_length=16)
    aql_limit: float = Field(gt=0, le=1.0)

    @model_validator(mode="after")
    def validate_range(self) -> "MesSpecUpsert":
        if self.spec_max < self.spec_min:
            raise ValueError("spec_max must be >= spec_min")
        return self


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
