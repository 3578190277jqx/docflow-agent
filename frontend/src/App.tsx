import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  FileText,
  Play,
  ShieldAlert,
  Upload,
  Wrench,
  XCircle,
} from "lucide-react";
import type { DocumentType, EvalReport, FixtureItem, WorkflowRun } from "./types";

const API_BASE = "";

function statusBadgeClass(status: string): string {
  if (status === "dispatched" || status === "auto_approved" || status === "approved") {
    return "badge badge-ok";
  }
  if (status === "awaiting_approval") {
    return "badge badge-warn";
  }
  if (status === "rejected") {
    return "badge badge-err";
  }
  return "badge badge-neutral";
}

function docTypeLabel(dt: DocumentType): string {
  return dt === "crossborder_invoice" ? "Cross-Border Invoice" : "Manufacturing IQC";
}

export default function App() {
  const [filterType, setFilterType] = useState<"all" | DocumentType>("all");
  const [fixtures, setFixtures] = useState<FixtureItem[]>([]);
  const [runs, setRuns] = useState<WorkflowRun[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [currentPage, setCurrentPage] = useState<number>(1);
  const [highlightedKeys, setHighlightedKeys] = useState<string[]>([]);
  const [fieldEdits, setFieldEdits] = useState<Record<string, string>>({});
  const [reviewComment, setReviewComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [showEvalModal, setShowEvalModal] = useState(false);
  const [evalReport, setEvalReport] = useState<EvalReport | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const selectedRun = useMemo(
    () => runs.find((r) => r.run_id === selectedRunId) ?? runs[0] ?? null,
    [runs, selectedRunId]
  );

  const filteredFixtures = useMemo(
    () => (filterType === "all" ? fixtures : fixtures.filter((f) => f.doc_type === filterType)),
    [fixtures, filterType]
  );

  const filteredRuns = useMemo(
    () => (filterType === "all" ? runs : runs.filter((r) => r.doc_type === filterType)),
    [runs, filterType]
  );

  const issueFieldSet = useMemo(() => {
    const s = new Set<string>();
    if (selectedRun) {
      for (const issue of selectedRun.issues) {
        for (const k of issue.field_keys) s.add(k);
      }
    }
    return s;
  }, [selectedRun]);

  async function refreshAll() {
    try {
      const [fixRes, runRes] = await Promise.all([
        fetch(`${API_BASE}/api/fixtures`),
        fetch(`${API_BASE}/api/runs`),
      ]);
      if (fixRes.ok) setFixtures(await fixRes.json());
      if (runRes.ok) {
        const data: WorkflowRun[] = await runRes.json();
        setRuns(data);
        if (!selectedRunId && data.length > 0) {
          setSelectedRunId(data[0].run_id);
        }
      }
    } catch {
      setErrorMsg("Backend unreachable. Start FastAPI on port 8000.");
    }
  }

  useEffect(() => {
    refreshAll();
  }, []);

  useEffect(() => {
    if (selectedRun) {
      const nextEdits: Record<string, string> = {};
      for (const f of selectedRun.fields) {
        nextEdits[f.key] = f.value;
      }
      setFieldEdits(nextEdits);
      setCurrentPage(1);
      setHighlightedKeys([]);
      setReviewComment("");
    }
  }, [selectedRun?.run_id, selectedRun?.version]);

  function focusFields(keys: string[]) {
    setHighlightedKeys(keys);
    if (selectedRun && keys.length > 0) {
      const first = selectedRun.fields.find((f) => f.key === keys[0] && f.bbox);
      if (first?.bbox && first.bbox.page !== currentPage) {
        setCurrentPage(first.bbox.page);
      }
    }
  }

  async function handleResetDemo() {
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await fetch(`${API_BASE}/api/runs/reset`, { method: "POST" });
      if (!res.ok) throw new Error(await res.text());
      setRuns([]);
      setSelectedRunId(null);
    } catch (e) {
      setErrorMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleIngestFixture(fixtureId: string) {
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await fetch(`${API_BASE}/api/fixtures/${fixtureId}/ingest`, {
        method: "POST",
      });
      if (!res.ok) throw new Error(await res.text());
      const created: WorkflowRun = await res.json();
      setRuns((prev) => [created, ...prev]);
      setSelectedRunId(created.run_id);
    } catch (e) {
      setErrorMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleUploadPdf(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      const form = new FormData();
      form.append("file", file);
      if (filterType !== "all") form.append("doc_type", filterType);
      const res = await fetch(`${API_BASE}/api/documents/ingest`, {
        method: "POST",
        body: form,
      });
      if (!res.ok) throw new Error(await res.text());
      const created: WorkflowRun = await res.json();
      setRuns((prev) => [created, ...prev]);
      setSelectedRunId(created.run_id);
    } catch (err) {
      setErrorMsg(String(err));
    } finally {
      setBusy(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  async function handleReview(decision: "approve" | "reject") {
    if (!selectedRun) return;
    if (decision === "approve") {
      const hasErrors = selectedRun.issues.some((i) => i.severity === "error");
      const hasEdits = selectedRun.fields.some(
        (f) => (fieldEdits[f.key] ?? f.value).trim() !== f.value.trim()
      );
      if (hasErrors && !hasEdits) {
        const ok = window.confirm(
          "This document still has unresolved ERROR-level validation issues without field edits. Force approve and dispatch via MCP anyway?"
        );
        if (!ok) return;
      }
    }
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await fetch(`${API_BASE}/api/runs/${selectedRun.run_id}/review`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          decision,
          version: selectedRun.version,
          reviewer: "ops-reviewer@docflow.demo",
          comment: reviewComment,
          field_overrides: fieldEdits,
        }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({ detail: "Review failed" }));
        throw new Error(body.detail || "Review failed");
      }
      const updated: WorkflowRun = await res.json();
      setRuns((prev) => prev.map((r) => (r.run_id === updated.run_id ? updated : r)));
    } catch (err) {
      setErrorMsg(String(err));
    } finally {
      setBusy(false);
    }
  }

  async function openEvalModal() {
    setShowEvalModal(true);
    try {
      const res = await fetch(`${API_BASE}/api/evals/latest`);
      if (res.ok) setEvalReport(await res.json());
    } catch {
      setEvalReport({ available: false });
    }
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">DF</div>
          <div>
            <div className="brand-title">DocFlow-Agent</div>
            <div className="brand-sub">
              Multimodal BBox Grounding · Deterministic Rules · Durable HITL · MCP
            </div>
          </div>
        </div>

        <div className="topbar-controls">
          <div className="seg-group">
            <button
              className={`seg-btn ${filterType === "all" ? "active" : ""}`}
              onClick={() => setFilterType("all")}
            >
              All Scenarios
            </button>
            <button
              className={`seg-btn ${filterType === "crossborder_invoice" ? "active" : ""}`}
              onClick={() => setFilterType("crossborder_invoice")}
            >
              Cross-Border ERP
            </button>
            <button
              className={`seg-btn ${filterType === "manufacturing_iqc" ? "active" : ""}`}
              onClick={() => setFilterType("manufacturing_iqc")}
            >
              Manufacturing MES
            </button>
          </div>

          <input
            ref={fileInputRef}
            type="file"
            accept="application/pdf,image/png,image/jpeg,image/webp"
            style={{ display: "none" }}
            onChange={handleUploadPdf}
          />
          <button
            className="btn btn-primary"
            disabled={busy}
            onClick={() => fileInputRef.current?.click()}
          >
            <Upload size={14} /> Upload PDF / Image
          </button>

          <button className="btn" onClick={openEvalModal}>
            <BarChart3 size={14} /> Eval Benchmark
          </button>

          <button className="btn" disabled={busy || runs.length === 0} onClick={handleResetDemo}>
            Reset Demo
          </button>
        </div>
      </header>

      {errorMsg && (
        <div
          style={{
            background: "#fef2f2",
            color: "#991b1b",
            padding: "8px 16px",
            borderBottom: "1px solid #fecaca",
            fontSize: 12,
          }}
        >
          {errorMsg}
        </div>
      )}

      <main className="workspace">
        {/* Left Sidebar: Demo Fixtures & Runs */}
        <aside className="sidebar">
          <div className="pane-header">
            <span>Demo Fixtures ({filteredFixtures.length})</span>
          </div>
          <div className="scroll-area" style={{ maxHeight: "46%" }}>
            {filteredFixtures.map((f) => (
              <div key={f.id} className="fixture-card" onClick={() => handleIngestFixture(f.id)}>
                <div className="row-between">
                  <strong style={{ fontSize: 12 }}>{f.title}</strong>
                  <Play size={12} color="#0f4c81" />
                </div>
                <div style={{ color: "var(--text-muted)", fontSize: 11, marginTop: 3 }}>
                  {f.description}
                </div>
                <div className="row-between" style={{ marginTop: 6 }}>
                  <span className="badge badge-neutral">{docTypeLabel(f.doc_type)}</span>
                  <span
                    className={
                      f.expected_decision === "auto_dispatch"
                        ? "badge badge-ok"
                        : "badge badge-warn"
                    }
                  >
                    {f.expected_decision === "auto_dispatch" ? "Clean" : "HITL Trigger"}
                  </span>
                </div>
              </div>
            ))}
          </div>

          <div className="pane-header" style={{ borderTop: "1px solid var(--border)" }}>
            <span>Workflow Runs ({filteredRuns.length})</span>
          </div>
          <div className="scroll-area">
            {filteredRuns.length === 0 && (
              <div style={{ color: "var(--text-muted)", padding: 10 }}>
                Click any Demo Fixture above or upload a PDF to start a durable workflow run.
              </div>
            )}
            {filteredRuns.map((r) => (
              <button
                key={r.run_id}
                className={`run-card ${selectedRun?.run_id === r.run_id ? "selected" : ""}`}
                onClick={() => setSelectedRunId(r.run_id)}
              >
                <div className="row-between">
                  <span className="mono" style={{ fontWeight: 600 }}>
                    {r.filename}
                  </span>
                  <span className="mono" style={{ color: "var(--text-muted)" }}>
                    v{r.version}
                  </span>
                </div>
                <div className="row-between" style={{ marginTop: 6 }}>
                  <span className={statusBadgeClass(r.status)}>{r.status}</span>
                  <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                    {r.issues.length} issue(s)
                  </span>
                </div>
              </button>
            ))}
          </div>
        </aside>

        {/* Center Pane: PDF Image + SVG Interactive BBox Overlay */}
        <section className="viewer-pane">
          <div className="pane-header" style={{ background: "var(--surface)" }}>
            <span>
              <FileText size={13} style={{ verticalAlign: "middle", marginRight: 6 }} />
              Document Visual Grounding (Click or hover fields to highlight BBox)
            </span>
            {selectedRun && (
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                {selectedRun.parse_meta.page_count > 1 && (
                  <div style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                    <button
                      className="btn"
                      style={{ padding: "2px 7px" }}
                      disabled={currentPage <= 1}
                      onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                    >
                      Prev
                    </button>
                    <span className="mono">
                      p.{currentPage}/{selectedRun.parse_meta.page_count}
                    </span>
                    <button
                      className="btn"
                      style={{ padding: "2px 7px" }}
                      disabled={currentPage >= selectedRun.parse_meta.page_count}
                      onClick={() =>
                        setCurrentPage((p) => Math.min(selectedRun.parse_meta.page_count, p + 1))
                      }
                    >
                      Next
                    </button>
                  </div>
                )}
                <span className="mono">
                  {selectedRun.parse_meta.parser_mode} · {selectedRun.parse_meta.parse_latency_ms}ms ·{" "}
                  {selectedRun.parse_meta.estimated_tokens} tok
                </span>
              </div>
            )}
          </div>

          <div className="viewer-canvas">
            {selectedRun ? (
              <div className="doc-stage">
                <img
                  src={`${API_BASE}/api/runs/${selectedRun.run_id}/pages/${currentPage}`}
                  alt={`${selectedRun.filename} page ${currentPage}`}
                />
                <svg
                  className="bbox-overlay"
                  viewBox="0 0 1000 1000"
                  preserveAspectRatio="none"
                >
                  {selectedRun.fields.map((f) => {
                    if (!f.bbox || f.bbox.page !== currentPage) return null;
                    const isFocused = highlightedKeys.includes(f.key);
                    const hasIssue = issueFieldSet.has(f.key);
                    const isLowConf = f.confidence < 0.85 && f.source !== "human_override";
                    const stroke = hasIssue
                      ? "#dc2626"
                      : isLowConf
                      ? "#d97706"
                      : isFocused
                      ? "#0f4c81"
                      : "#16a34a";
                    const fill = isFocused
                      ? "rgba(15, 76, 129, 0.22)"
                      : hasIssue
                      ? "rgba(220, 38, 38, 0.14)"
                      : isLowConf
                      ? "rgba(217, 119, 6, 0.16)"
                      : "rgba(22, 163, 74, 0.08)";
                    return (
                      <rect
                        key={f.key}
                        x={f.bbox.x0 * 1000 - 3}
                        y={f.bbox.y0 * 1000 - 3}
                        width={(f.bbox.x1 - f.bbox.x0) * 1000 + 6}
                        height={(f.bbox.y1 - f.bbox.y0) * 1000 + 6}
                        fill={fill}
                        stroke={stroke}
                        strokeWidth={isFocused ? 3.5 : 1.8}
                        rx={3}
                        style={{ cursor: "pointer" }}
                        onMouseEnter={() => focusFields([f.key])}
                        onMouseLeave={() => setHighlightedKeys([])}
                      >
                        <title>
                          {f.label}: {f.value} (conf {Math.round(f.confidence * 100)}%)
                        </title>
                      </rect>
                    );
                  })}
                </svg>
              </div>
            ) : (
              <div style={{ color: "var(--text-muted)", marginTop: 80 }}>
                Select or ingest a PDF document to inspect extracted fields and bounding boxes.
              </div>
            )}
          </div>
        </section>

        {/* Right Pane: Validation, Structured Form, Approval & MCP Trace */}
        <section className="inspector-pane">
          <div className="pane-header">
            <span>Extraction, Rules & MCP Trace</span>
            {selectedRun && (
              <span className={statusBadgeClass(selectedRun.status)}>
                {selectedRun.status} (v{selectedRun.version})
              </span>
            )}
          </div>

          <div className="scroll-area">
            {!selectedRun ? (
              <div style={{ color: "var(--text-muted)", padding: 12 }}>No active run selected.</div>
            ) : (
              <>
                {/* Deterministic Validation Card */}
                <div className="section-card">
                  <div className="section-title">
                    <span>
                      <ShieldAlert size={14} style={{ verticalAlign: "middle", marginRight: 6 }} />
                      Deterministic Rule Checks ({selectedRun.issues.length})
                    </span>
                    {selectedRun.issues.length === 0 && (
                      <span className="badge badge-ok">All Rules Passed</span>
                    )}
                  </div>
                  {selectedRun.issues.length === 0 ? (
                    <div style={{ color: "var(--ok)", fontSize: 12 }}>
                      <CheckCircle2 size={14} style={{ verticalAlign: "middle", marginRight: 5 }} />
                      Arithmetic, tolerance/weight invariants, and ERP/MES master reconciliation
                      passed.
                    </div>
                  ) : (
                    selectedRun.issues.map((issue, idx) => (
                      <div
                        key={`${issue.code}-${idx}`}
                        className={`issue-item ${issue.severity}`}
                        onMouseEnter={() => focusFields(issue.field_keys)}
                        onMouseLeave={() => setHighlightedKeys([])}
                      >
                        <div className="row-between">
                          <strong style={{ fontSize: 12 }}>
                            <AlertTriangle
                              size={13}
                              style={{ verticalAlign: "middle", marginRight: 5 }}
                            />
                            {issue.code}
                          </strong>
                          <span className="mono" style={{ fontSize: 11 }}>
                            {issue.expected ? `exp: ${issue.expected}` : ""}
                          </span>
                        </div>
                        <div style={{ marginTop: 3, fontSize: 12 }}>{issue.message}</div>
                      </div>
                    ))
                  )}
                </div>

                {/* Extracted Fields Form */}
                <div className="section-card">
                  <div className="section-title">
                    <span>Extracted Fields (Hover to highlight BBox)</span>
                    <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                      {selectedRun.status === "awaiting_approval"
                        ? "Editable before approval"
                        : "Locked"}
                    </span>
                  </div>
                  {selectedRun.fields.map((f) => {
                    const isFocused = highlightedKeys.includes(f.key);
                    const hasIssue = issueFieldSet.has(f.key);
                    return (
                      <div
                        key={f.key}
                        className={`field-row ${isFocused ? "active" : ""} ${
                          hasIssue ? "has-issue" : ""
                        }`}
                        onMouseEnter={() => focusFields([f.key])}
                        onMouseLeave={() => setHighlightedKeys([])}
                      >
                        <label style={{ fontWeight: 500, fontSize: 12 }}>
                          {f.label}
                          {f.source === "human_override" && (
                            <span
                              className="badge badge-ok"
                              style={{ marginLeft: 4, fontSize: 10 }}
                            >
                              edited
                            </span>
                          )}
                        </label>
                        <input
                          className="field-input"
                          value={fieldEdits[f.key] ?? f.value}
                          disabled={selectedRun.status !== "awaiting_approval"}
                          onChange={(e) =>
                            setFieldEdits((prev) => ({ ...prev, [f.key]: e.target.value }))
                          }
                        />
                        <span
                          className="mono"
                          style={{
                            textAlign: "right",
                            color: f.confidence < 0.85 ? "var(--warn)" : "var(--ok)",
                          }}
                        >
                          {Math.round(f.confidence * 100)}%
                        </span>
                      </div>
                    );
                  })}
                </div>

                {/* Durable HITL Approval Box */}
                {selectedRun.status === "awaiting_approval" && (
                  <div className="section-card" style={{ borderColor: "#f59e0b" }}>
                    <div className="section-title">
                      <span>Human-in-the-Loop Approval (Optimistic Lock v{selectedRun.version})</span>
                    </div>
                    <input
                      className="field-input"
                      placeholder="Optional reviewer note (recorded in immutable audit log)..."
                      value={reviewComment}
                      onChange={(e) => setReviewComment(e.target.value)}
                      style={{ marginBottom: 10 }}
                    />
                    <div style={{ display: "flex", gap: 8 }}>
                      <button
                        className="btn btn-approve"
                        disabled={busy}
                        onClick={() => handleReview("approve")}
                      >
                        <CheckCircle2 size={14} /> Approve & Dispatch via MCP
                      </button>
                      <button
                        className="btn btn-reject"
                        disabled={busy}
                        onClick={() => handleReview("reject")}
                      >
                        <XCircle size={14} /> Reject & Open Exception
                      </button>
                    </div>
                  </div>
                )}

                {/* MCP Tool Call Trace */}
                <div className="section-card">
                  <div className="section-title">
                    <span>
                      <Wrench size={13} style={{ verticalAlign: "middle", marginRight: 6 }} />
                      MCP Tool Execution Trace ({selectedRun.mcp_calls.length})
                    </span>
                  </div>
                  {selectedRun.mcp_calls.map((c) => (
                    <div key={c.id} className="trace-item">
                      <div className="row-between">
                        <strong className="mono">{c.tool_name}</strong>
                        <span className="mono" style={{ color: "var(--text-muted)" }}>
                          {c.latency_ms}ms {c.idempotent_replay ? "· REPLAY" : ""}
                        </span>
                      </div>
                      <pre
                        className="mono"
                        style={{
                          margin: "4px 0 0 0",
                          padding: 6,
                          background: "var(--surface-subtle)",
                          borderRadius: 5,
                          overflowX: "auto",
                        }}
                      >
                        {JSON.stringify({ args: c.arguments, result: c.result }, null, 2)}
                      </pre>
                    </div>
                  ))}
                </div>
              </>
            )}
          </div>
        </section>
      </main>

      {/* Eval Benchmark Modal */}
      {showEvalModal && (
        <div className="modal-backdrop" onClick={() => setShowEvalModal(false)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="row-between">
              <h3 style={{ margin: 0 }}>DocFlow-Agent Eval Benchmark</h3>
              <button className="btn" onClick={() => setShowEvalModal(false)}>
                Close
              </button>
            </div>
            {!evalReport?.available ? (
              <p style={{ color: "var(--text-muted)" }}>
                No benchmark report found yet. Run <code>uv run python evals/run_eval.py</code> in{" "}
                <code>backend/</code>.
              </p>
            ) : (
              <>
                <div className="kpi-grid">
                  <div className="kpi-box">
                    <div className="kpi-val">
                      {((evalReport.field_exact_match ?? 0) * 100).toFixed(1)}%
                    </div>
                    <div className="kpi-label">Field Exact Match</div>
                  </div>
                  <div className="kpi-box">
                    <div className="kpi-val">
                      {((evalReport.anomaly_recall ?? 0) * 100).toFixed(1)}%
                    </div>
                    <div className="kpi-label">Anomaly Recall</div>
                  </div>
                  <div className="kpi-box">
                    <div className="kpi-val">{evalReport.p95_latency_ms} ms</div>
                    <div className="kpi-label">P95 Parse+Validate Latency</div>
                  </div>
                  <div className="kpi-box">
                    <div className="kpi-val">{evalReport.token_savings_pct}%</div>
                    <div className="kpi-label">Token Saved vs Full-Page VLM</div>
                  </div>
                </div>

                <table className="eval-table">
                  <thead>
                    <tr>
                      <th>Fixture ID</th>
                      <th>Scenario</th>
                      <th>Field Acc</th>
                      <th>Expected / Detected</th>
                      <th>Triggered Rules</th>
                      <th>Latency</th>
                    </tr>
                  </thead>
                  <tbody>
                    {evalReport.cases?.map((c) => (
                      <tr key={c.id}>
                        <td className="mono">{c.id}</td>
                        <td>{c.doc_type}</td>
                        <td>{(c.field_accuracy * 100).toFixed(0)}%</td>
                        <td>
                          {c.expected_anomaly ? "Anomaly" : "Clean"} →{" "}
                          <strong>{c.detected_anomaly ? "HITL" : "Auto"}</strong>
                        </td>
                        <td className="mono">{c.issue_codes.join(", ") || "—"}</td>
                        <td className="mono">{c.latency_ms}ms</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
