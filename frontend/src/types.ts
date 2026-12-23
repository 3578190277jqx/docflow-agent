export type DocumentType = "crossborder_invoice" | "manufacturing_iqc";

export type PipelineStage =
  | "ingest"
  | "parse"
  | "mcp_lookup"
  | "validate"
  | "decision";

export type StageStatus = "idle" | "running" | "done" | "warn" | "error";

export interface StageState {
  id: PipelineStage;
  label: string;
  sublabel: string;
  status: StageStatus;
  latencyMs?: number;
  badge?: string;
}

export interface TerminalEntry {
  id: string;
  timestamp: string;
  tag: "INGEST" | "PARSE" | "OCR" | "MCP" | "RULE" | "HITL" | "SYSTEM" | "ERROR";
  message: string;
  latencyMs?: number;
}

export interface BBox {
  page: number;
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export interface ExtractedField {
  key: string;
  label: string;
  value: string;
  confidence: number;
  bbox: BBox | null;
  source: string;
  original_value?: string | null;
}

export interface ValidationIssue {
  code: string;
  severity: "info" | "warning" | "error";
  message: string;
  field_keys: string[];
  expected?: string | null;
  actual?: string | null;
}

export interface McpCallRecord {
  id: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  result: Record<string, unknown>;
  latency_ms: number;
  idempotent_replay: boolean;
  created_at: string;
}

export interface AuditEvent {
  id: string;
  run_id: string;
  version: number;
  event_type: string;
  actor: string;
  detail: Record<string, unknown>;
  created_at: string;
}

export interface ParseMetadata {
  page_count: number;
  page_width: number;
  page_height: number;
  parser_mode: string;
  vlm_routed_fields: string[];
  parse_latency_ms: number;
  estimated_tokens: number;
}

export interface SpanRecord {
  name: string;
  node: string;
  start_ms: number;
  duration_ms: number;
  status: string;
  meta: Record<string, unknown>;
}

export interface LineItem {
  line_no: number;
  sku_or_item: string;
  description: string;
  quantity: number;
  unit_price: number;
  line_total: number;
  spec_min?: number | null;
  spec_max?: number | null;
  measured_value?: number | null;
  bbox?: BBox | null;
  status: string;
  note?: string | null;
}

export interface WorkflowRun {
  run_id: string;
  doc_type: DocumentType;
  filename: string;
  status: string;
  version: number;
  requires_human_approval: boolean;
  approval_reason?: string | null;
  fields: ExtractedField[];
  line_items: LineItem[];
  issues: ValidationIssue[];
  parse_meta: ParseMetadata;
  master_snapshot?: Record<string, unknown> | null;
  spans: SpanRecord[];
  graph_engine?: string;
  mcp_calls: McpCallRecord[];
  audit_events: AuditEvent[];
  created_at: string;
  updated_at: string;
}

export interface FixtureItem {
  id: string;
  title: string;
  doc_type: DocumentType;
  filename: string;
  expected_decision: string;
  description: string;
}

export interface PolicyConfig {
  confidence_threshold: number;
  price_tolerance: number;
  auto_dispatch_clean: boolean;
  webhook_channel: "feishu" | "dingtalk" | "slack";
  notify_on_hitl: boolean;
  vlm_provider?: "none" | "ollama" | "openai_compat";
  vlm_base_url?: string;
  vlm_model?: string;
}

export interface NotificationRecord {
  id: string;
  run_id: string;
  channel: string;
  title: string;
  summary: string;
  severity: string;
  payload: Record<string, unknown>;
  status: string;
  created_at: string;
}

export interface AnalyticsSummary {
  total_runs: number;
  auto_pass_rate: number;
  hitl_rate: number;
  rejected_count: number;
  avg_parse_ms: number;
  avg_tokens: number;
  issue_breakdown: Array<{ code: string; count: number }>;
  recent_notifications: NotificationRecord[];
}

export interface ErpOrderRecord {
  po_number: string;
  supplier: string;
  currency: string;
  sku: string;
  expected_qty: number;
  expected_unit_price: number;
  expected_total: number;
  status: string;
}

export interface MesSpecRecord {
  part_no: string;
  part_name: string;
  supplier: string;
  spec_min: number;
  spec_max: number;
  unit: string;
  aql_limit: number;
}

export interface EvalReport {
  available: boolean;
  total_documents?: number;
  field_exact_match?: number;
  anomaly_recall?: number;
  false_positive_rate?: number;
  p95_latency_ms?: number;
  tiered_avg_tokens?: number;
  full_vlm_baseline_tokens?: number;
  token_savings_pct?: number;
  cases?: Array<{
    id: string;
    doc_type: string;
    field_accuracy: number;
    expected_anomaly: boolean;
    detected_anomaly: boolean;
    issue_codes: string[];
    latency_ms: number;
  }>;
}
