import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Cpu,
  Database as DbIcon,
  FileText,
  Gauge,
  GitCompare,
  Keyboard,
  Play,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  Terminal,
  Upload,
  Wrench,
  XCircle,
} from "lucide-react";
import { DocumentStage } from "./components/DocumentStage";
import { ParticleField, type FxMode, type ParticleFieldHandle } from "./components/ParticleField";
import type {
  DocumentType,
  EvalReport,
  FixtureItem,
  PipelineStage,
  StageState,
  TerminalEntry,
  WorkflowRun,
} from "./types";

const API_BASE = "";

function initialPipeline(): StageState[] {
  return [
    { id: "ingest", label: "INGEST", sublabel: "PDF / Image load", status: "idle" },
    { id: "parse", label: "PARSE / OCR", sublabel: "PyMuPDF · RapidOCR", status: "idle" },
    { id: "mcp_lookup", label: "MCP LOOKUP", sublabel: "ERP / MES master", status: "idle" },
    { id: "validate", label: "RULE ENGINE", sublabel: "Math · Tol · AQL", status: "idle" },
    { id: "decision", label: "DECISION", sublabel: "Auto / HITL gate", status: "idle" },
  ];
}

function nowTimeStr(): string {
  return new Date().toTimeString().slice(0, 8);
}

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
  return dt === "crossborder_invoice" ? "Cross-Border ERP" : "Manufacturing MES";
}

function parseNum(v: string | undefined): number | null {
  if (!v) return null;
  const cleaned = v.replace(/[,$€]/g, "").trim();
  const n = Number(cleaned);
  return Number.isFinite(n) ? n : null;
}

function resolveMasterSnapshot(run: WorkflowRun): Record<string, unknown> | null {
  if (run.master_snapshot) return run.master_snapshot;
  for (const call of run.mcp_calls) {
    if (call.tool_name === "erp_get_order" && call.result?.order) {
      return call.result.order as Record<string, unknown>;
    }
    if (call.tool_name === "mes_get_spec" && call.result?.spec) {
      return call.result.spec as Record<string, unknown>;
    }
  }
  return null;
}

function pipelineFromRun(run: WorkflowRun): StageState[] {
  const lookupTool = run.doc_type === "crossborder_invoice" ? "erp_get_order" : "mes_get_spec";
  const master = resolveMasterSnapshot(run);
  const hasErr = run.issues.some((i) => i.severity === "error");
  const hasWarn = run.issues.some((i) => i.severity === "warning");
  const decisionStatus =
    run.status === "awaiting_approval"
      ? "warn"
      : run.status === "rejected"
      ? "error"
      : "done";

  return [
    { id: "ingest", label: "INGEST", sublabel: run.filename, status: "done" },
    {
      id: "parse",
      label: "PARSE / OCR",
      sublabel: `${run.parse_meta.parser_mode} · ${run.parse_meta.estimated_tokens} tok`,
      status: run.parse_meta.vlm_routed_fields.length > 0 ? "warn" : "done",
      latencyMs: run.parse_meta.parse_latency_ms,
    },
    {
      id: "mcp_lookup",
      label: "MCP LOOKUP",
      sublabel: master ? `${lookupTool} · FOUND` : `${lookupTool} · MISS`,
      status: master ? "done" : "error",
      latencyMs: run.mcp_calls[0]?.latency_ms,
    },
    {
      id: "validate",
      label: "RULE ENGINE",
      sublabel: run.issues.length === 0 ? "All invariants pass" : `${run.issues.length} issue(s)`,
      status: hasErr ? "error" : hasWarn ? "warn" : "done",
    },
    { id: "decision", label: "DECISION", sublabel: run.status, status: decisionStatus },
  ];
}

function trackGlow(e: React.MouseEvent<HTMLElement>) {
  const rect = e.currentTarget.getBoundingClientRect();
  e.currentTarget.style.setProperty("--mx", `${e.clientX - rect.left}px`);
  e.currentTarget.style.setProperty("--my", `${e.clientY - rect.top}px`);
}

export default function App() {
  const [filterType, setFilterType] = useState<"all" | DocumentType>("all");
  const [fxMode, setFxMode] = useState<FxMode>("vivid");
  const [zoom, setZoom] = useState<number>(1.0);
  const [fixtures, setFixtures] = useState<FixtureItem[]>([]);
  const [runs, setRuns] = useState<WorkflowRun[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [currentPage, setCurrentPage] = useState<number>(1);
  const [highlightedKeys, setHighlightedKeys] = useState<string[]>([]);
  const [fieldEdits, setFieldEdits] = useState<Record<string, string>>({});
  const [reviewComment, setReviewComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [isStreaming, setIsStreaming] = useState(false);
  const [pipeline, setPipeline] = useState<StageState[]>(initialPipeline());
  const [logs, setLogs] = useState<TerminalEntry[]>([
    {
      id: "boot-1",
      timestamp: nowTimeStr(),
      tag: "SYSTEM",
      message: "DocFlow-Agent Command Center ready. Particle FX online.",
    },
  ]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [showEvalModal, setShowEvalModal] = useState(false);
  const [showShortcutsModal, setShowShortcutsModal] = useState(false);
  const [evalReport, setEvalReport] = useState<EvalReport | null>(null);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const terminalRef = useRef<HTMLDivElement | null>(null);
  const particleRef = useRef<ParticleFieldHandle | null>(null);
  const stageNodeRefs = useRef<Partial<Record<PipelineStage, HTMLDivElement | null>>>({});
  const approveBtnRef = useRef<HTMLButtonElement | null>(null);
  const rejectBtnRef = useRef<HTMLButtonElement | null>(null);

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

  const fieldMap = useMemo(() => {
    const m: Record<string, string> = {};
    if (selectedRun) {
      for (const f of selectedRun.fields) {
        m[f.key] = fieldEdits[f.key] ?? f.value;
      }
    }
    return m;
  }, [selectedRun, fieldEdits]);

  const activeMaster = useMemo(
    () => (selectedRun ? resolveMasterSnapshot(selectedRun) : null),
    [selectedRun]
  );

  function burstAtElement(el: HTMLElement | null | undefined, color: string, secondaryColor?: string, count = 26, ring = true) {
    if (!particleRef.current) return;
    if (el) {
      const r = el.getBoundingClientRect();
      particleRef.current.triggerBurst({
        x: r.left + r.width / 2,
        y: r.top + r.height / 2,
        color,
        secondaryColor,
        count,
        ring,
      });
    } else {
      particleRef.current.triggerBurst({
        x: window.innerWidth * 0.65,
        y: window.innerHeight * 0.5,
        color,
        secondaryColor,
        count,
        ring,
      });
    }
  }

  function pushLog(tag: TerminalEntry["tag"], message: string, latencyMs?: number) {
    setLogs((prev) => [
      ...prev.slice(-60),
      {
        id: `${Date.now()}-${Math.random().toString(16).slice(2, 6)}`,
        timestamp: nowTimeStr(),
        tag,
        message,
        latencyMs,
      },
    ]);
  }

  function updateStage(
    stageId: PipelineStage,
    patch: Partial<Pick<StageState, "status" | "sublabel" | "latencyMs" | "badge">>
  ) {
    setPipeline((prev) => prev.map((s) => (s.id === stageId ? { ...s, ...patch } : s)));
  }

  useEffect(() => {
    if (terminalRef.current) {
      terminalRef.current.scrollTop = terminalRef.current.scrollHeight;
    }
  }, [logs]);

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
          setPipeline(pipelineFromRun(data[0]));
        }
      }
    } catch {
      setErrorMsg("Backend unreachable. Start FastAPI on port 8000.");
      pushLog("ERROR", "Failed to reach FastAPI backend at :8000");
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
      if (!isStreaming) {
        setPipeline(pipelineFromRun(selectedRun));
      }
    }
  }, [selectedRun?.run_id, selectedRun?.version]);

  // Global keyboard shortcuts (disabled when typing in form inputs)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
        if (e.key === "Escape") {
          setShowEvalModal(false);
          setShowShortcutsModal(false);
        }
        return;
      }
      if (e.key === "Escape") {
        setShowEvalModal(false);
        setShowShortcutsModal(false);
      } else if (e.key === "?") {
        setShowShortcutsModal((v) => !v);
      } else if (e.key === "+" || e.key === "=") {
        e.preventDefault();
        setZoom((z) => Math.min(2.4, Number((z + 0.2).toFixed(2))));
      } else if (e.key === "-") {
        e.preventDefault();
        setZoom((z) => Math.max(0.6, Number((z - 0.2).toFixed(2))));
      } else if (e.key === "0") {
        setZoom(1.0);
      } else if (e.key === "ArrowDown" && filteredRuns.length > 0) {
        e.preventDefault();
        const idx = filteredRuns.findIndex((r) => r.run_id === selectedRun?.run_id);
        const next = filteredRuns[(idx + 1) % filteredRuns.length];
        if (next) setSelectedRunId(next.run_id);
      } else if (e.key === "ArrowUp" && filteredRuns.length > 0) {
        e.preventDefault();
        const idx = filteredRuns.findIndex((r) => r.run_id === selectedRun?.run_id);
        const prev = filteredRuns[(idx - 1 + filteredRuns.length) % filteredRuns.length];
        if (prev) setSelectedRunId(prev.run_id);
      } else if ((e.key === "a" || e.key === "A") && selectedRun?.status === "awaiting_approval" && !busy) {
        handleReview("approve");
      } else if ((e.key === "r" || e.key === "R") && selectedRun?.status === "awaiting_approval" && !busy) {
        handleReview("reject");
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [filteredRuns, selectedRun, busy, fieldEdits, reviewComment]);

  function focusFields(keys: string[]) {
    setHighlightedKeys(keys);
    if (selectedRun && keys.length > 0) {
      const first = selectedRun.fields.find((f) => f.key === keys[0] && f.bbox);
      if (first?.bbox && first.bbox.page !== currentPage) {
        setCurrentPage(first.bbox.page);
      }
    }
  }

  function handleInlineApply(
    fieldKey: string,
    newValue: string,
    clientPoint: { x: number; y: number }
  ) {
    setFieldEdits((prev) => ({ ...prev, [fieldKey]: newValue }));
    pushLog("HITL", `Inline edit staged for ${fieldKey} -> "${newValue}"`);
    particleRef.current?.triggerBurst({
      x: clientPoint.x,
      y: clientPoint.y,
      color: "#38bdf8",
      secondaryColor: "#10b981",
      count: 24,
      ring: true,
    });
  }

  async function consumeSseStream(response: Response): Promise<WorkflowRun | null> {
    if (!response.body) return null;
    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";
    let finalRun: WorkflowRun | null = null;

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const chunks = buffer.split("\n\n");
      buffer = chunks.pop() ?? "";

      for (const chunk of chunks) {
        const line = chunk.split("\n").find((l) => l.startsWith("data: "));
        if (!line) continue;
        const payload = JSON.parse(line.slice(6));

        if (payload.event === "stage") {
          const st = payload.stage as PipelineStage;
          if (st === "ingest") {
            updateStage("ingest", { status: "done", sublabel: payload.filename, latencyMs: payload.latency_ms });
            updateStage("parse", { status: "running", sublabel: "Scanning layers..." });
            burstAtElement(stageNodeRefs.current.ingest, "#10b981", "#38bdf8", 16, false);
            pushLog("INGEST", payload.message, payload.latency_ms);
          } else if (st === "parse") {
            const isOcr = String(payload.parser_mode).includes("ocr");
            const hasVlm = (payload.vlm_routed_fields?.length ?? 0) > 0;
            updateStage("parse", {
              status: hasVlm ? "warn" : "done",
              sublabel: `${payload.parser_mode} · ${payload.estimated_tokens} tok`,
              latencyMs: payload.latency_ms,
            });
            updateStage("mcp_lookup", { status: "running", sublabel: "Calling MCP server..." });
            burstAtElement(stageNodeRefs.current.parse, hasVlm ? "#f59e0b" : "#38bdf8", "#7dd3fc", 20, false);
            pushLog(
              isOcr ? "OCR" : "PARSE",
              `Extracted ${payload.field_count} fields via ${payload.parser_mode}` +
                (hasVlm ? ` (VLM routed: ${payload.vlm_routed_fields.join(", ")})` : ""),
              payload.latency_ms
            );
          } else if (st === "mcp_lookup") {
            updateStage("mcp_lookup", {
              status: payload.found ? "done" : "error",
              sublabel: `${payload.tool_name} · ${payload.found ? "FOUND" : "MISS"}`,
              latencyMs: payload.latency_ms,
            });
            updateStage("validate", { status: "running", sublabel: "Checking invariants..." });
            burstAtElement(stageNodeRefs.current.mcp_lookup, payload.found ? "#a78bfa" : "#f43f5e", "#38bdf8", 20, false);
            pushLog(
              "MCP",
              `${payload.tool_name}() -> ${payload.found ? "Master record matched" : "Record not found"}`,
              payload.latency_ms
            );
          } else if (st === "validate") {
            const cnt = Number(payload.issues_count ?? 0);
            updateStage("validate", {
              status: cnt === 0 ? "done" : "error",
              sublabel: cnt === 0 ? "All invariants pass" : `${cnt} issue(s) flagged`,
              latencyMs: payload.latency_ms,
            });
            updateStage("decision", { status: "running", sublabel: "Evaluating gate..." });
            burstAtElement(stageNodeRefs.current.validate, cnt === 0 ? "#10b981" : "#f43f5e", "#fbbf24", 22, true);
            pushLog(
              "RULE",
              cnt === 0
                ? "Deterministic validation PASSED (0 violations)."
                : `Flagged ${cnt} violation(s): ${(payload.issue_codes ?? []).join(", ")}`,
              payload.latency_ms
            );
          }
        } else if (payload.event === "complete" && payload.run) {
          finalRun = payload.run as WorkflowRun;
          const dStatus =
            finalRun.status === "awaiting_approval"
              ? "warn"
              : finalRun.status === "rejected"
              ? "error"
              : "done";
          updateStage("decision", { status: dStatus, sublabel: finalRun.status });
          burstAtElement(
            stageNodeRefs.current.decision,
            finalRun.status === "awaiting_approval" ? "#f59e0b" : "#10b981",
            "#38bdf8",
            32,
            true
          );
          pushLog(
            finalRun.status === "awaiting_approval" ? "HITL" : "MCP",
            finalRun.status === "awaiting_approval"
              ? `Interrupted for human review (v${finalRun.version}) — durable SQLite WAL lock active.`
              : `Auto-approved & dispatched via MCP (${finalRun.run_id}).`
          );
        }
      }
    }
    return finalRun;
  }

  async function runStream(url: string, init: RequestInit, label: string) {
    setBusy(true);
    setIsStreaming(true);
    setErrorMsg(null);
    setZoom(1.0);
    setPipeline([
      { id: "ingest", label: "INGEST", sublabel: label, status: "running" },
      { id: "parse", label: "PARSE / OCR", sublabel: "Waiting...", status: "idle" },
      { id: "mcp_lookup", label: "MCP LOOKUP", sublabel: "Waiting...", status: "idle" },
      { id: "validate", label: "RULE ENGINE", sublabel: "Waiting...", status: "idle" },
      { id: "decision", label: "DECISION", sublabel: "Waiting...", status: "idle" },
    ]);
    pushLog("SYSTEM", `Starting SSE pipeline for ${label}...`);

    try {
      const res = await fetch(url, init);
      if (!res.ok) throw new Error(await res.text());
      const created = await consumeSseStream(res);
      if (created) {
        setRuns((prev) => [created, ...prev.filter((r) => r.run_id !== created.run_id)]);
        setSelectedRunId(created.run_id);
      }
    } catch (err) {
      setErrorMsg(String(err));
      pushLog("ERROR", `Stream failed: ${String(err)}`);
    } finally {
      setIsStreaming(false);
      setBusy(false);
    }
  }

  async function handleIngestFixture(fixture: FixtureItem) {
    await runStream(
      `${API_BASE}/api/fixtures/${fixture.id}/ingest/stream`,
      { method: "POST" },
      fixture.filename
    );
  }

  async function handleUploadPdf(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    if (filterType !== "all") form.append("doc_type", filterType);
    await runStream(`${API_BASE}/api/documents/ingest/stream`, { method: "POST", body: form }, file.name);
    if (fileInputRef.current) fileInputRef.current.value = "";
  }

  async function handleResetDemo() {
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await fetch(`${API_BASE}/api/runs/reset`, { method: "POST" });
      if (!res.ok) throw new Error(await res.text());
      setRuns([]);
      setSelectedRunId(null);
      setPipeline(initialPipeline());
      pushLog("SYSTEM", "Demo workspace cleared (SQLite runs & dispatches reset).");
    } catch (e) {
      setErrorMsg(String(e));
    } finally {
      setBusy(false);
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
      setPipeline(pipelineFromRun(updated));
      burstAtElement(
        decision === "approve" ? approveBtnRef.current : rejectBtnRef.current,
        decision === "approve" ? "#10b981" : "#f43f5e",
        decision === "approve" ? "#38bdf8" : "#fbbf24",
        42,
        true
      );
      pushLog(
        "HITL",
        `Human ${decision.toUpperCase()} committed (v${updated.version}) -> ${updated.status}`
      );
    } catch (err) {
      setErrorMsg(String(err));
      pushLog("ERROR", `Review rejected: ${String(err)}`);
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

  // Visual Diff rows for Cross-Border ERP or Manufacturing MES
  const diffRows = useMemo(() => {
    if (!selectedRun) return [];
    const ms = activeMaster;
    if (!ms) return [];
    if (selectedRun.doc_type === "crossborder_invoice") {
      const qtyDoc = parseNum(fieldMap.quantity);
      const qtyExp = Number(ms.expected_qty);
      const priceDoc = parseNum(fieldMap.unit_price);
      const priceExp = Number(ms.expected_unit_price);
      const totalDoc = parseNum(fieldMap.total_amount);
      const totalExp = Number(ms.expected_total);
      return [
        {
          label: "SKU",
          docVal: fieldMap.sku || "—",
          masterVal: String(ms.sku),
          match: (fieldMap.sku || "").trim() === String(ms.sku).trim(),
        },
        {
          label: "Currency",
          docVal: fieldMap.currency || "—",
          masterVal: String(ms.currency),
          match: (fieldMap.currency || "").trim().toUpperCase() === String(ms.currency).toUpperCase(),
        },
        {
          label: "Quantity",
          docVal: fieldMap.quantity || "—",
          masterVal: String(ms.expected_qty),
          match: qtyDoc !== null && Math.abs(qtyDoc - qtyExp) < 1e-6,
        },
        {
          label: "Unit Price",
          docVal: fieldMap.unit_price || "—",
          masterVal: priceExp.toFixed(2),
          match: priceDoc !== null && Math.abs(priceDoc - priceExp) <= 0.01,
        },
        {
          label: "Total Amount",
          docVal: fieldMap.total_amount || "—",
          masterVal: totalExp.toFixed(2),
          match: totalDoc !== null && Math.abs(totalDoc - totalExp) <= 0.01,
        },
      ];
    }

    const sample = parseNum(fieldMap.sample_size) ?? 0;
    const defects = parseNum(fieldMap.defect_qty) ?? 0;
    const rate = sample > 0 ? defects / sample : null;
    const aqlLimit = Number(ms.aql_limit);
    const measured = parseNum(fieldMap.measured_value);
    const specMin = Number(ms.spec_min);
    const specMax = Number(ms.spec_max);
    return [
      {
        label: "Part Number",
        docVal: fieldMap.part_no || "—",
        masterVal: String(ms.part_no),
        match: (fieldMap.part_no || "").trim() === String(ms.part_no),
      },
      {
        label: `Measured (${String(ms.unit)})`,
        docVal: measured !== null ? measured.toFixed(2) : "—",
        masterVal: `[${specMin.toFixed(2)}, ${specMax.toFixed(2)}]`,
        match: measured !== null && measured >= specMin && measured <= specMax,
      },
      {
        label: "AQL Defect Rate",
        docVal: rate !== null ? `${(rate * 100).toFixed(2)}%` : "—",
        masterVal: `<= ${(aqlLimit * 100).toFixed(2)}%`,
        match: rate !== null && rate <= aqlLimit + 1e-9,
      },
    ];
  }, [selectedRun, fieldMap, activeMaster]);

  // Tolerance Gauge geometry for Manufacturing IQC
  const gaugeData = useMemo(() => {
    if (!selectedRun || selectedRun.doc_type !== "manufacturing_iqc" || !activeMaster) {
      return null;
    }
    const ms = activeMaster;
    const specMin = Number(ms.spec_min);
    const specMax = Number(ms.spec_max);
    const measured = parseNum(fieldMap.measured_value);
    if (!Number.isFinite(specMin) || !Number.isFinite(specMax) || measured === null) return null;
    const span = Math.max(0.05, specMax - specMin);
    const pad = Math.max(span * 1.4, Math.abs(measured - (specMin + specMax) / 2) * 1.3);
    const center = (specMin + specMax) / 2;
    const lo = center - pad;
    const hi = center + pad;
    const toPct = (v: number) => Math.max(2, Math.min(98, ((v - lo) / (hi - lo)) * 100));
    const inSpec = measured >= specMin && measured <= specMax;
    return {
      specMin,
      specMax,
      measured,
      unit: String(ms.unit ?? "mm"),
      safeLeft: toPct(specMin),
      safeWidth: Math.max(6, toPct(specMax) - toPct(specMin)),
      markerPct: toPct(measured),
      inSpec,
    };
  }, [selectedRun, fieldMap, activeMaster]);

  return (
    <>
      <ParticleField ref={particleRef} fxMode={fxMode} isScanning={isStreaming} />

      <div className="app-shell">
        {/* Top Bar */}
        <header className="topbar">
          <div className="brand">
            <div className="brand-mark">DF</div>
            <div>
              <div className="brand-title">
                DocFlow-Agent
                <span className={`live-dot ${isStreaming ? "scanning" : ""}`} />
                <span className="badge badge-cyan" style={{ fontSize: 9.5 }}>
                  {isStreaming ? "SSE STREAMING" : "COMMAND CENTER"}
                </span>
              </div>
              <div className="brand-sub">
                PyMuPDF · RapidOCR (ONNX) · Tiered VLM · Deterministic Rules · Durable HITL · MCP v2
              </div>
            </div>
          </div>

          <div className="topbar-controls">
            <div className="seg-group">
              <button
                className={`seg-btn ${filterType === "all" ? "active" : ""}`}
                onClick={() => setFilterType("all")}
              >
                All
              </button>
              <button
                className={`seg-btn ${filterType === "crossborder_invoice" ? "active" : ""}`}
                onClick={() => setFilterType("crossborder_invoice")}
              >
                Cross-Border
              </button>
              <button
                className={`seg-btn ${filterType === "manufacturing_iqc" ? "active" : ""}`}
                onClick={() => setFilterType("manufacturing_iqc")}
              >
                Manufacturing
              </button>
            </div>

            <button
              className={`btn fx-toggle ${fxMode === "vivid" ? "vivid" : ""}`}
              title="Toggle Light Particle Engine mode"
              onClick={() => {
                const next: FxMode = fxMode === "vivid" ? "minimal" : "vivid";
                setFxMode(next);
                pushLog("SYSTEM", `Particle FX mode switched to ${next.toUpperCase()}.`);
              }}
            >
              <Sparkles size={13} /> FX: {fxMode === "vivid" ? "Vivid" : "Minimal"}
            </button>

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
              <Upload size={13} /> Upload
            </button>

            <button className="btn" onClick={openEvalModal}>
              <BarChart3 size={13} /> Eval
            </button>

            <button
              className="btn"
              title="Keyboard shortcuts (?)"
              onClick={() => setShowShortcutsModal(true)}
            >
              <Keyboard size={13} />
            </button>

            <button className="btn" disabled={busy || runs.length === 0} onClick={handleResetDemo}>
              <RotateCcw size={13} />
            </button>
          </div>
        </header>

        {/* 5-Node Live Pipeline HUD */}
        <section className="pipeline-hud">
          <div className="pipeline-track">
            {pipeline.map((st, idx) => (
              <React.Fragment key={st.id}>
                <div
                  ref={(el) => {
                    stageNodeRefs.current[st.id] = el;
                  }}
                  className={`pipeline-node ${st.status}`}
                >
                  <div className="node-ring">{idx + 1}</div>
                  <div className="node-meta">
                    <div className="row-between">
                      <span className="node-title">{st.label}</span>
                      {st.latencyMs !== undefined && (
                        <span className="mono" style={{ fontSize: 9.5, color: "#38bdf8" }}>
                          {st.latencyMs}ms
                        </span>
                      )}
                    </div>
                    <div className="node-sub">{st.sublabel}</div>
                  </div>
                </div>
                {idx < pipeline.length - 1 && (
                  <div
                    className={`pipeline-connector ${
                      st.status === "done" || st.status === "warn" || st.status === "error"
                        ? pipeline[idx + 1].status === "running"
                          ? "active"
                          : "done"
                        : ""
                    }`}
                  />
                )}
              </React.Fragment>
            ))}
          </div>
        </section>

        {errorMsg && (
          <div
            style={{
              background: "rgba(244, 63, 94, 0.16)",
              color: "#fda4af",
              padding: "7px 16px",
              borderBottom: "1px solid rgba(244, 63, 94, 0.4)",
              fontSize: 12,
            }}
          >
            {errorMsg}
          </div>
        )}

        <main className="workspace">
          {/* Left Sidebar */}
          <aside className="sidebar">
            <div className="pane-header">
              <span>Demo Fixtures ({filteredFixtures.length})</span>
              <Cpu size={12} color="#38bdf8" />
            </div>
            <div className="scroll-area" style={{ maxHeight: "48%" }}>
              {filteredFixtures.map((f) => (
                <div
                  key={f.id}
                  className="fixture-card glow-card"
                  onMouseMove={trackGlow}
                  onClick={() => !busy && handleIngestFixture(f)}
                  style={{ opacity: busy ? 0.65 : 1 }}
                >
                  <div className="row-between">
                    <strong style={{ fontSize: 12, color: "#f8fafc" }}>{f.title}</strong>
                    <Play size={12} color="#38bdf8" />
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
                      {f.expected_decision === "auto_dispatch" ? "Clean" : "HITL Gate"}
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
                <div style={{ color: "var(--text-muted)", padding: 10, fontSize: 12 }}>
                  Click any fixture above to stream live PDF / RapidOCR extraction and MCP lookup.
                </div>
              )}
              {filteredRuns.map((r) => (
                <button
                  key={r.run_id}
                  className={`run-card glow-card ${selectedRun?.run_id === r.run_id ? "selected" : ""}`}
                  onMouseMove={trackGlow}
                  onClick={() => setSelectedRunId(r.run_id)}
                >
                  <div className="row-between">
                    <span className="mono" style={{ fontWeight: 600, color: "#f8fafc" }}>
                      {r.filename}
                    </span>
                    <span className="mono" style={{ color: "var(--cyan)" }}>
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

          {/* Center Pane: Zoomable DocumentStage + Laser Scan Trail + Inline BBox Popover */}
          <section className="viewer-pane">
            <div className="pane-header" style={{ gap: 8, whiteSpace: "nowrap" }}>
              <span>
                <FileText size={13} style={{ verticalAlign: "middle", marginRight: 6, color: "#38bdf8" }} />
                Visual Grounding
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
                  <span className="mono" style={{ color: "var(--cyan)" }}>
                    {selectedRun.parse_meta.parser_mode} · {selectedRun.parse_meta.parse_latency_ms}ms ·{" "}
                    {selectedRun.parse_meta.estimated_tokens} tok
                  </span>
                </div>
              )}
            </div>

            {selectedRun ? (
              <DocumentStage
                run={selectedRun}
                currentPage={currentPage}
                isStreaming={isStreaming}
                highlightedKeys={highlightedKeys}
                issueFieldSet={issueFieldSet}
                fieldEdits={fieldEdits}
                zoom={zoom}
                onZoomChange={setZoom}
                onFocusFields={focusFields}
                onClearFocus={() => setHighlightedKeys([])}
                onApplyFieldEdit={handleInlineApply}
              />
            ) : (
              <div className="viewer-canvas">
                <div className="scan-placeholder">
                  <Cpu size={32} color="#38bdf8" style={{ marginBottom: 10 }} />
                  <div style={{ color: "#f8fafc", fontWeight: 600, fontSize: 14, marginBottom: 6 }}>
                    {isStreaming ? "Executing Live Document Scan..." : "Ready for Ingestion"}
                  </div>
                  <div>
                    Select a Cross-Border Invoice or Manufacturing IQC fixture on the left, or upload a
                    scanned PNG/PDF to watch the live 5-stage SSE pipeline, particle scan, and zoomable
                    neon BBox grounding.
                  </div>
                </div>
              </div>
            )}
          </section>

          {/* Right Pane: Telemetry, Diff, Rule Checks, Approval, Fields & MCP */}
          <section className="inspector-pane">
            <div className="pane-header">
              <span>Telemetry, Diff & HITL Controls</span>
              {selectedRun && (
                <span className={statusBadgeClass(selectedRun.status)}>
                  {selectedRun.status} (v{selectedRun.version})
                </span>
              )}
            </div>

            <div className="scroll-area">
              <div className="section-card glow-card" onMouseMove={trackGlow}>
                <div className="section-title">
                  <span>
                    <Terminal size={13} style={{ verticalAlign: "middle", marginRight: 6, color: "#38bdf8" }} />
                    Live Agent & MCP Telemetry
                  </span>
                  <span className="mono" style={{ fontSize: 10, color: isStreaming ? "#38bdf8" : "#64748b" }}>
                    {isStreaming ? "● STREAMING" : "IDLE"}
                  </span>
                </div>
                <div className="terminal-box" ref={terminalRef}>
                  {logs.map((entry) => (
                    <div key={entry.id} className="term-line">
                      <span className="term-ts">{entry.timestamp}</span>
                      <span className={`term-tag ${entry.tag}`}>[{entry.tag}]</span>
                      <span className="term-msg">
                        {entry.message}
                        {entry.latencyMs !== undefined ? ` (${entry.latencyMs}ms)` : ""}
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              {selectedRun && (
                <>
                  {/* ERP / MES Visual Diff Reconciliation */}
                  <div className="section-card glow-card" onMouseMove={trackGlow}>
                    <div className="section-title">
                      <span>
                        <GitCompare size={13} style={{ verticalAlign: "middle", marginRight: 6, color: "#a78bfa" }} />
                        {selectedRun.doc_type === "crossborder_invoice"
                          ? "ERP PO Reconciliation Diff"
                          : "MES Spec & AQL Reconciliation"}
                      </span>
                      <span className={activeMaster ? "badge badge-ok" : "badge badge-err"}>
                        <DbIcon size={10} style={{ marginRight: 4 }} />
                        {activeMaster ? "Master Matched" : "Master Missing"}
                      </span>
                    </div>

                    {!activeMaster ? (
                      <div style={{ color: "#fda4af", fontSize: 12 }}>
                        No matching master record found in{" "}
                        {selectedRun.doc_type === "crossborder_invoice" ? "ERP PO table" : "MES BOM specs"}.
                        Routed safely to HITL manual review.
                      </div>
                    ) : (
                      <>
                        <table className="diff-table">
                          <thead>
                            <tr>
                              <th>Field</th>
                              <th>Document Value</th>
                              <th>Master Expected</th>
                              <th>Status</th>
                            </tr>
                          </thead>
                          <tbody>
                            {diffRows.map((row) => (
                              <tr
                                key={row.label}
                                className={row.match ? "diff-row-match" : "diff-row-mismatch"}
                              >
                                <td>{row.label}</td>
                                <td className="mono">{row.docVal}</td>
                                <td className="mono">{row.masterVal}</td>
                                <td>{row.match ? "✓ OK" : "✗ DIFF"}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>

                        {gaugeData && (
                          <div className="gauge-wrap">
                            <div className="row-between">
                              <span style={{ fontSize: 11, fontWeight: 600, color: "#e2e8f0" }}>
                                <Gauge size={12} style={{ verticalAlign: "middle", marginRight: 5 }} />
                                Dimensional Tolerance Gauge
                              </span>
                              <span className={gaugeData.inSpec ? "badge badge-ok" : "badge badge-err"}>
                                {gaugeData.measured.toFixed(2)} {gaugeData.unit} (
                                {gaugeData.inSpec ? "IN SPEC" : "OUT OF SPEC"})
                              </span>
                            </div>
                            <div className="gauge-bar">
                              <div
                                className="gauge-safe-zone"
                                style={{
                                  left: `${gaugeData.safeLeft}%`,
                                  width: `${gaugeData.safeWidth}%`,
                                }}
                              />
                              <div
                                className={`gauge-marker ${gaugeData.inSpec ? "ok" : "bad"}`}
                                style={{ left: `${gaugeData.markerPct}%` }}
                                title={`Measured: ${gaugeData.measured} ${gaugeData.unit}`}
                              />
                            </div>
                            <div className="gauge-labels mono">
                              <span>LSL: {gaugeData.specMin.toFixed(2)} {gaugeData.unit}</span>
                              <span>Safe Zone</span>
                              <span>USL: {gaugeData.specMax.toFixed(2)} {gaugeData.unit}</span>
                            </div>
                          </div>
                        )}
                      </>
                    )}
                  </div>

                  {/* Rule Checks */}
                  <div className="section-card glow-card" onMouseMove={trackGlow}>
                    <div className="section-title">
                      <span>
                        <ShieldAlert size={13} style={{ verticalAlign: "middle", marginRight: 6 }} />
                        Deterministic Rule Checks ({selectedRun.issues.length})
                      </span>
                      {selectedRun.issues.length === 0 && (
                        <span className="badge badge-ok">All Rules Passed</span>
                      )}
                    </div>
                    {selectedRun.issues.length === 0 ? (
                      <div style={{ color: "#34d399", fontSize: 12 }}>
                        <CheckCircle2 size={14} style={{ verticalAlign: "middle", marginRight: 5 }} />
                        Arithmetic, invariants, and ERP/MES master reconciliation passed.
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

                  {/* HITL Approval Gate */}
                  {selectedRun.status === "awaiting_approval" && (
                    <div className="section-card glow-card highlight-warn" onMouseMove={trackGlow}>
                      <div className="section-title">
                        <span>Human-in-the-Loop Gate (Optimistic Lock v{selectedRun.version})</span>
                        <span className="badge badge-warn">A / R</span>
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
                          ref={approveBtnRef}
                          className="btn btn-approve"
                          disabled={busy}
                          onClick={() => handleReview("approve")}
                        >
                          <CheckCircle2 size={14} /> Approve & Dispatch MCP
                        </button>
                        <button
                          ref={rejectBtnRef}
                          className="btn btn-reject"
                          disabled={busy}
                          onClick={() => handleReview("reject")}
                        >
                          <XCircle size={14} /> Reject & Open NCR
                        </button>
                      </div>
                    </div>
                  )}

                  {/* Extracted Fields */}
                  <div className="section-card glow-card" onMouseMove={trackGlow}>
                    <div className="section-title">
                      <span>Extracted Fields (Hover to glow BBox)</span>
                      <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                        {selectedRun.status === "awaiting_approval" ? "Editable" : "Locked"}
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
                          <label style={{ fontWeight: 500, fontSize: 11.5 }}>
                            {f.label}
                            {f.source === "human_override" && (
                              <span className="badge badge-ok" style={{ marginLeft: 4, fontSize: 9.5 }}>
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
                              color: f.confidence < 0.85 ? "#fbbf24" : "#34d399",
                            }}
                          >
                            {Math.round(f.confidence * 100)}%
                          </span>
                        </div>
                      );
                    })}
                  </div>

                  {/* MCP Trace */}
                  <div className="section-card glow-card" onMouseMove={trackGlow}>
                    <div className="section-title">
                      <span>
                        <Wrench size={13} style={{ verticalAlign: "middle", marginRight: 6, color: "#a78bfa" }} />
                        MCP Tool Execution Trace ({selectedRun.mcp_calls.length})
                      </span>
                    </div>
                    {selectedRun.mcp_calls.map((c) => (
                      <div key={c.id} className="trace-item">
                        <div className="row-between">
                          <strong className="mono" style={{ color: "#c4b5fd" }}>
                            {c.tool_name}
                          </strong>
                          <span className="mono" style={{ color: "var(--text-muted)" }}>
                            {c.latency_ms}ms {c.idempotent_replay ? "· REPLAY" : ""}
                          </span>
                        </div>
                        <pre
                          className="mono"
                          style={{
                            margin: "4px 0 0 0",
                            padding: 7,
                            background: "rgba(3, 7, 18, 0.78)",
                            border: "1px solid rgba(148, 163, 184, 0.14)",
                            borderRadius: 5,
                            overflowX: "auto",
                            color: "#cbd5e1",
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
                <h3 style={{ margin: 0, color: "#f8fafc" }}>DocFlow-Agent Eval Benchmark</h3>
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
                      <div className="kpi-val" style={{ color: "#34d399" }}>
                        {((evalReport.anomaly_recall ?? 0) * 100).toFixed(1)}%
                      </div>
                      <div className="kpi-label">Anomaly Recall</div>
                    </div>
                    <div className="kpi-box">
                      <div className="kpi-val" style={{ color: "#fbbf24" }}>
                        {evalReport.p95_latency_ms} ms
                      </div>
                      <div className="kpi-label">P95 Latency (incl. OCR)</div>
                    </div>
                    <div className="kpi-box">
                      <div className="kpi-val" style={{ color: "#a78bfa" }}>
                        {evalReport.token_savings_pct}%
                      </div>
                      <div className="kpi-label">Token Saved vs Full VLM</div>
                    </div>
                  </div>

                  <table className="eval-table">
                    <thead>
                      <tr>
                        <th>Fixture ID</th>
                        <th>Scenario</th>
                        <th>Field Acc</th>
                        <th>Expected → Detected</th>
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
                            <strong style={{ color: c.detected_anomaly ? "#fbbf24" : "#34d399" }}>
                              {c.detected_anomaly ? "HITL" : "Auto"}
                            </strong>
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

        {/* Keyboard Shortcuts Modal */}
        {showShortcutsModal && (
          <div className="modal-backdrop" onClick={() => setShowShortcutsModal(false)}>
            <div className="modal-card" style={{ width: "min(440px, 90vw)" }} onClick={(e) => e.stopPropagation()}>
              <div className="row-between" style={{ marginBottom: 10 }}>
                <h3 style={{ margin: 0, color: "#f8fafc" }}>Keyboard Shortcuts</h3>
                <button className="btn" onClick={() => setShowShortcutsModal(false)}>
                  Close
                </button>
              </div>
              <div className="shortcut-row">
                <span>Switch workflow run</span>
                <span><kbd className="kbd">↑</kbd> / <kbd className="kbd">↓</kbd></span>
              </div>
              <div className="shortcut-row">
                <span>Approve awaiting run</span>
                <kbd className="kbd">A</kbd>
              </div>
              <div className="shortcut-row">
                <span>Reject awaiting run</span>
                <kbd className="kbd">R</kbd>
              </div>
              <div className="shortcut-row">
                <span>Zoom document canvas</span>
                <span><kbd className="kbd">+</kbd> / <kbd className="kbd">-</kbd></span>
              </div>
              <div className="shortcut-row">
                <span>Reset zoom & pan</span>
                <kbd className="kbd">0</kbd>
              </div>
              <div className="shortcut-row" style={{ borderBottom: "none" }}>
                <span>Close popover / modal</span>
                <kbd className="kbd">Esc</kbd>
              </div>
            </div>
          </div>
        )}
      </div>
    </>
  );
}
