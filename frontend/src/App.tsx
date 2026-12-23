import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Bell,
  CheckCircle2,
  ClipboardCheck,
  Copy,
  Cpu,
  Database as DbIcon,
  Download,
  FileText,
  Gauge,
  GitCompare,
  Keyboard,
  Languages,
  ListChecks,
  Moon,
  Play,
  RotateCcw,
  Search,
  ShieldAlert,
  SlidersHorizontal,
  Sparkles,
  Sun,
  Terminal,
  Upload,
  Wrench,
  X,
  XCircle,
} from "lucide-react";
import { DocumentStage } from "./components/DocumentStage";
import { ParticleField, type FxMode, type ParticleFieldHandle } from "./components/ParticleField";
import {
  buildPlainSummary,
  localizeDocType,
  localizeField,
  localizeFixture,
  localizeParserMode,
  localizeSource,
  localizeStatus,
  STAGE_META,
  UI,
  type Lang,
  type ThemeMode,
} from "./i18n";
import type {
  AnalyticsSummary,
  DocumentType,
  ErpOrderRecord,
  EvalReport,
  FixtureItem,
  MesSpecRecord,
  PipelineStage,
  PolicyConfig,
  StageState,
  TerminalEntry,
  WorkflowRun,
} from "./types";

const API_BASE = "";

type InspectorTab = "overview" | "fields" | "telemetry";

interface ToastMsg {
  id: string;
  tone: "ok" | "warn" | "err" | "info";
  text: string;
}

function initialPipeline(lang: Lang): StageState[] {
  const order: PipelineStage[] = ["ingest", "parse", "mcp_lookup", "validate", "decision"];
  return order.map((id) => ({
    id,
    label: STAGE_META[id].label[lang],
    sublabel: STAGE_META[id].sub[lang],
    status: "idle",
  }));
}

function nowTimeStr(): string {
  return new Date().toTimeString().slice(0, 8);
}

function statusBadgeClass(status: string): string {
  if (status === "dispatched" || status === "auto_approved" || status === "approved") {
    return "badge badge-ok";
  }
  if (status === "awaiting_approval") return "badge badge-warn";
  if (status === "rejected") return "badge badge-err";
  return "badge badge-neutral";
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

function pipelineFromRun(run: WorkflowRun, lang: Lang): StageState[] {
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
    { id: "ingest", label: STAGE_META.ingest.label[lang], sublabel: run.filename, status: "done" },
    {
      id: "parse",
      label: STAGE_META.parse.label[lang],
      sublabel: `${localizeParserMode(run.parse_meta.parser_mode, lang)} · ${run.parse_meta.estimated_tokens} tok`,
      status: run.parse_meta.vlm_routed_fields.length > 0 ? "warn" : "done",
      latencyMs: run.parse_meta.parse_latency_ms,
    },
    {
      id: "mcp_lookup",
      label: STAGE_META.mcp_lookup.label[lang],
      sublabel: master
        ? `${lookupTool} · ${lang === "zh" ? "已匹配" : "FOUND"}`
        : `${lookupTool} · ${lang === "zh" ? "未找到" : "MISS"}`,
      status: master ? "done" : "error",
      latencyMs: run.mcp_calls[0]?.latency_ms,
    },
    {
      id: "validate",
      label: STAGE_META.validate.label[lang],
      sublabel:
        run.issues.length === 0
          ? lang === "zh"
            ? "全部规则通过"
            : "All pass"
          : lang === "zh"
          ? `${run.issues.length} 项异常`
          : `${run.issues.length} issue(s)`,
      status: hasErr ? "error" : hasWarn ? "warn" : "done",
    },
    {
      id: "decision",
      label: STAGE_META.decision.label[lang],
      sublabel: localizeStatus(run.status, lang),
      status: decisionStatus,
    },
  ];
}

function trackGlow(e: React.MouseEvent<HTMLElement>) {
  const rect = e.currentTarget.getBoundingClientRect();
  e.currentTarget.style.setProperty("--mx", `${e.clientX - rect.left}px`);
  e.currentTarget.style.setProperty("--my", `${e.clientY - rect.top}px`);
}

export default function App() {
  const [lang, setLang] = useState<Lang>("zh");
  const [theme, setTheme] = useState<ThemeMode>("light");
  const [fxMode, setFxMode] = useState<FxMode>("vivid");
  const [activeTab, setActiveTab] = useState<InspectorTab>("overview");
  const [filterType, setFilterType] = useState<"all" | DocumentType>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [zoom, setZoom] = useState<number>(1.0);
  const [fixtures, setFixtures] = useState<FixtureItem[]>([]);
  const [runs, setRuns] = useState<WorkflowRun[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [currentPage, setCurrentPage] = useState<number>(1);
  const [highlightedKeys, setHighlightedKeys] = useState<string[]>([]);
  const [highlightedRowNo, setHighlightedRowNo] = useState<number | null>(null);
  const [batchCount, setBatchCount] = useState<number>(0);
  const [fieldEdits, setFieldEdits] = useState<Record<string, string>>({});
  const [reviewComment, setReviewComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [isStreaming, setIsStreaming] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const [pipeline, setPipeline] = useState<StageState[]>(() => initialPipeline("zh"));
  const [logs, setLogs] = useState<TerminalEntry[]>([
    {
      id: "boot-1",
      timestamp: nowTimeStr(),
      tag: "SYSTEM",
      message: "DocFlow-Agent Studio ready. Drag & drop or Ctrl+V screenshot enabled.",
    },
  ]);
  const [toasts, setToasts] = useState<ToastMsg[]>([]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [showEvalModal, setShowEvalModal] = useState(false);
  const [showShortcutsModal, setShowShortcutsModal] = useState(false);
  const [showPolicyDrawer, setShowPolicyDrawer] = useState(false);
  const [showDashboardModal, setShowDashboardModal] = useState(false);
  const [dashTab, setDashTab] = useState<"stats" | "master">("stats");
  const [erpOrders, setErpOrders] = useState<ErpOrderRecord[]>([]);
  const [mesSpecs, setMesSpecs] = useState<MesSpecRecord[]>([]);
  const [newErp, setNewErp] = useState({
    po_number: "",
    sku: "",
    expected_qty: "100",
    expected_unit_price: "10.00",
    supplier: "",
  });
  const [newMes, setNewMes] = useState({
    part_no: "",
    part_name: "",
    spec_min: "10.00",
    spec_max: "10.50",
    aql_limit: "0.025",
  });
  const [policy, setPolicy] = useState<PolicyConfig>({
    confidence_threshold: 0.85,
    price_tolerance: 0.01,
    auto_dispatch_clean: true,
    webhook_channel: "feishu",
    notify_on_hitl: true,
    vlm_provider: "none",
    vlm_base_url: "",
    vlm_model: "",
  });
  const [activeIssueIdx, setActiveIssueIdx] = useState(0);
  const [vlmTesting, setVlmTesting] = useState(false);
  const [analytics, setAnalytics] = useState<AnalyticsSummary | null>(null);
  const [evalReport, setEvalReport] = useState<EvalReport | null>(null);

  const t = UI[lang];
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const terminalRef = useRef<HTMLDivElement | null>(null);
  const particleRef = useRef<ParticleFieldHandle | null>(null);
  const stageNodeRefs = useRef<Partial<Record<PipelineStage, HTMLDivElement | null>>>({});
  const approveBtnRef = useRef<HTMLButtonElement | null>(null);
  const rejectBtnRef = useRef<HTMLButtonElement | null>(null);
  const dragCounterRef = useRef<number>(0);

  const selectedRun = useMemo(
    () => runs.find((r) => r.run_id === selectedRunId) ?? runs[0] ?? null,
    [runs, selectedRunId]
  );

  const filteredFixtures = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return fixtures.filter((f) => {
      if (filterType !== "all" && f.doc_type !== filterType) return false;
      if (!q) return true;
      const loc = localizeFixture(f, lang);
      return [f.id, f.title, f.filename, loc.title, loc.description].some((val) =>
        val.toLowerCase().includes(q)
      );
    });
  }, [fixtures, filterType, searchQuery, lang]);

  const filteredRuns = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return runs.filter((r) => {
      if (filterType !== "all" && r.doc_type !== filterType) return false;
      if (!q) return true;
      const issueCodes = r.issues.map((i) => i.code);
      return [r.filename, r.run_id, r.status, ...issueCodes].some((val) =>
        val.toLowerCase().includes(q)
      );
    });
  }, [runs, filterType, searchQuery]);

  const issueFieldSet = useMemo(() => {
    const s = new Set<string>();
    if (selectedRun) {
      for (const issue of selectedRun.issues) {
        for (const k of issue.field_keys) s.add(k);
      }
    }
    return s;
  }, [selectedRun]);

  const issueFieldList = useMemo(() => {
    if (!selectedRun) return [] as string[];
    const seen = new Set<string>();
    const list: string[] = [];
    for (const issue of selectedRun.issues) {
      for (const k of issue.field_keys) {
        if (!seen.has(k)) {
          seen.add(k);
          list.push(k);
        }
      }
    }
    if (list.length === 0) {
      for (const f of selectedRun.fields) {
        if (f.confidence < policy.confidence_threshold && !seen.has(f.key)) {
          seen.add(f.key);
          list.push(f.key);
        }
      }
    }
    return list;
  }, [selectedRun, policy.confidence_threshold]);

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

  const verdict = useMemo(
    () => (selectedRun ? buildPlainSummary(selectedRun, lang) : null),
    [selectedRun, lang]
  );

  // Sync theme attribute to <html>
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  // Update pipeline labels when user switches language
  useEffect(() => {
    if (selectedRun) {
      setPipeline(pipelineFromRun(selectedRun, lang));
    } else {
      setPipeline(initialPipeline(lang));
    }
  }, [lang]);

  function pushToast(text: string, tone: ToastMsg["tone"] = "info") {
    const id = `${Date.now()}-${Math.random().toString(16).slice(2, 6)}`;
    setToasts((prev) => [...prev.slice(-3), { id, tone, text }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((item) => item.id !== id));
    }, 2600);
  }

  function burstAtElement(
    el: HTMLElement | null | undefined,
    color: string,
    secondaryColor?: string,
    count = 26,
    ring = true
  ) {
    if (!particleRef.current) return;
    const x = el ? el.getBoundingClientRect().left + el.getBoundingClientRect().width / 2 : window.innerWidth * 0.65;
    const y = el ? el.getBoundingClientRect().top + el.getBoundingClientRect().height / 2 : window.innerHeight * 0.5;
    particleRef.current.triggerBurst({ x, y, color, secondaryColor, count, ring });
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
  }, [logs, activeTab]);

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
          setPipeline(pipelineFromRun(data[0], lang));
        }
      }
    } catch {
      setErrorMsg(lang === "zh" ? "后端未启动，请先双击运行 start.bat" : "Backend unreachable (:8000).");
      pushLog("ERROR", "Failed to reach FastAPI backend at :8000");
    }
  }

  useEffect(() => {
    refreshAll();
  }, []);

  useEffect(() => {
    if (selectedRun) {
      const nextEdits: Record<string, string> = {};
      for (const f of selectedRun.fields) nextEdits[f.key] = f.value;
      setFieldEdits(nextEdits);
      setCurrentPage(1);
      setHighlightedKeys([]);
      setActiveIssueIdx(0);
      setReviewComment("");
      if (!isStreaming) setPipeline(pipelineFromRun(selectedRun, lang));
    }
  }, [selectedRun?.run_id, selectedRun?.version]);

  async function uploadFiles(fileList: File[], sourceLabel?: string) {
    const allowed = /\.(pdf|png|jpe?g|webp)$/i;
    const valid = fileList.filter(
      (f) => allowed.test(f.name) || f.type.startsWith("image/") || f.type === "application/pdf"
    );
    if (valid.length === 0) {
      pushToast(lang === "zh" ? "仅支持 PDF / PNG / JPG / WEBP 文件" : "Only PDF / PNG / JPG / WEBP supported", "err");
      return;
    }
    if (valid.length === 1) {
      const form = new FormData();
      form.append("file", valid[0]);
      if (filterType !== "all") form.append("doc_type", filterType);
      if (sourceLabel) pushToast(sourceLabel, "info");
      await runStream(`${API_BASE}/api/documents/ingest/stream`, { method: "POST", body: form }, valid[0].name);
      return;
    }

    // Parallel batch ingestion for 2+ files
    setBusy(true);
    setBatchCount(valid.length);
    setErrorMsg(null);
    const form = new FormData();
    valid.forEach((f) => form.append("files", f));
    if (filterType !== "all") form.append("doc_type", filterType);
    pushLog("SYSTEM", `Starting parallel batch ingest (${valid.length} files)...`);
    try {
      const res = await fetch(`${API_BASE}/api/documents/ingest/batch`, { method: "POST", body: form });
      if (!res.ok) throw new Error(await res.text());
      const data = await res.json();
      const createdRuns: WorkflowRun[] = data.runs ?? [];
      if (createdRuns.length > 0) {
        setRuns((prev) => [
          ...createdRuns,
          ...prev.filter((r) => !createdRuns.some((c) => c.run_id === r.run_id)),
        ]);
        setSelectedRunId(createdRuns[0].run_id);
        setPipeline(pipelineFromRun(createdRuns[0], lang));
      }
      pushLog("SYSTEM", `Batch finished: ${data.succeeded}/${data.total} succeeded, ${data.failed} failed.`);
      pushToast(
        lang === "zh"
          ? `批量处理完成：成功 ${data.succeeded} / ${data.total}`
          : `Batch complete: ${data.succeeded} / ${data.total}`,
        data.failed > 0 ? "warn" : "ok"
      );
    } catch (err) {
      setErrorMsg(String(err));
      pushToast(lang === "zh" ? "批量上传失败" : "Batch upload failed", "err");
    } finally {
      setBatchCount(0);
      setBusy(false);
    }
  }

  async function uploadFile(file: File, sourceLabel?: string) {
    await uploadFiles([file], sourceLabel);
  }

  // Global Ctrl+V clipboard screenshot paste listener
  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      const items = e.clipboardData?.items;
      if (!items) return;
      for (let i = 0; i < items.length; i++) {
        const item = items[i];
        if (item.type.startsWith("image/")) {
          const blob = item.getAsFile();
          if (blob) {
            e.preventDefault();
            const ext = blob.type.split("/")[1] || "png";
            const file = new File([blob], `clipboard_scan_${Date.now()}.${ext}`, { type: blob.type });
            uploadFile(
              file,
              lang === "zh" ? "已捕获剪贴板截图，正在启动离线 OCR..." : "Clipboard screenshot captured, running OCR..."
            );
            return;
          }
        }
      }
    };
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, [lang, filterType, busy]);

  // Global keyboard shortcuts
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
        if (e.key === "Escape") {
          setShowEvalModal(false);
          setShowShortcutsModal(false);
          setShowPolicyDrawer(false);
          setShowDashboardModal(false);
        }
        return;
      }
      if (e.key === "Escape") {
        setShowEvalModal(false);
        setShowShortcutsModal(false);
        setShowPolicyDrawer(false);
        setShowDashboardModal(false);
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
      } else if ((e.key === "n" || e.key === "N") && issueFieldList.length > 0) {
        e.preventDefault();
        jumpToIssueField(1);
      } else if ((e.key === "p" || e.key === "P") && issueFieldList.length > 0) {
        e.preventDefault();
        jumpToIssueField(-1);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [filteredRuns, selectedRun, busy, fieldEdits, reviewComment, lang, issueFieldList, activeIssueIdx, currentPage]);

  function jumpToIssueField(delta: number) {
    if (issueFieldList.length === 0) return;
    const len = issueFieldList.length;
    const base = activeIssueIdx % len;
    const nextIdx = (base + delta + len) % len;
    setActiveIssueIdx(nextIdx);
    const key = issueFieldList[nextIdx];
    focusFields([key]);
  }

  async function handleTestVlm() {
    setVlmTesting(true);
    try {
      const res = await fetch(`${API_BASE}/api/vlm/test`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          provider: policy.vlm_provider ?? "none",
          base_url: policy.vlm_base_url ?? "",
          model: policy.vlm_model ?? "",
        }),
      });
      const data = await res.json();
      if (data.ok) {
        pushToast(
          lang === "zh"
            ? `VLM 连通正常 (${data.latency_ms}ms)`
            : `VLM connected (${data.latency_ms}ms)`,
          "ok"
        );
      } else {
        pushToast(data.error || data.message || (lang === "zh" ? "VLM 未启用或连接失败" : "VLM unreachable"), "warn");
      }
    } catch (err) {
      pushToast(String(err), "err");
    } finally {
      setVlmTesting(false);
    }
  }

  function handleExport(format: "json" | "csv" | "md") {
    if (!selectedRun) return;
    const url = `${API_BASE}/api/runs/${selectedRun.run_id}/export?format=${format}`;
    const link = document.createElement("a");
    link.href = url;
    link.download = `docflow_${selectedRun.run_id}.${format}`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    pushToast(t.exportDone, "ok");
  }

  async function handleCopyMarkdown() {
    if (!selectedRun) return;
    try {
      const res = await fetch(`${API_BASE}/api/runs/${selectedRun.run_id}/export?format=md`);
      if (!res.ok) throw new Error(await res.text());
      const md = await res.text();
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(md);
      } else {
        const ta = document.createElement("textarea");
        ta.value = md;
        ta.style.position = "fixed";
        ta.style.left = "-9999px";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
      }
      pushToast(t.copiedMd, "ok");
    } catch (err) {
      pushToast(String(err), "err");
    }
  }

  function focusFields(keys: string[]) {
    setHighlightedKeys(keys);
    if (selectedRun && keys.length > 0) {
      const first = selectedRun.fields.find((f) => f.key === keys[0] && f.bbox);
      if (first?.bbox && first.bbox.page !== currentPage) setCurrentPage(first.bbox.page);
    }
  }

  function handleInlineApply(
    fieldKey: string,
    newValue: string,
    clientPoint: { x: number; y: number }
  ) {
    setFieldEdits((prev) => ({ ...prev, [fieldKey]: newValue }));
    pushLog("HITL", `Inline edit staged: ${fieldKey} -> "${newValue}"`);
    pushToast(
      lang === "zh"
        ? `已暂存修改：${localizeField(fieldKey, fieldKey, lang)} = ${newValue}`
        : `Updated ${fieldKey} = ${newValue}`,
      "ok"
    );
    particleRef.current?.triggerBurst({
      x: clientPoint.x,
      y: clientPoint.y,
      color: theme === "dark" ? "#38bdf8" : "#0284c7",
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
            updateStage("parse", { status: "running", sublabel: lang === "zh" ? "扫描解析中..." : "Scanning..." });
            burstAtElement(stageNodeRefs.current.ingest, "#10b981", "#0ea5e9", 14, false);
            pushLog("INGEST", payload.message, payload.latency_ms);
          } else if (st === "parse") {
            const isOcr = String(payload.parser_mode).includes("ocr");
            const hasVlm = (payload.vlm_routed_fields?.length ?? 0) > 0;
            updateStage("parse", {
              status: hasVlm ? "warn" : "done",
              sublabel: `${localizeParserMode(payload.parser_mode, lang)} · ${payload.estimated_tokens} tok`,
              latencyMs: payload.latency_ms,
            });
            updateStage("mcp_lookup", { status: "running", sublabel: lang === "zh" ? "调用 MCP..." : "Querying MCP..." });
            burstAtElement(stageNodeRefs.current.parse, hasVlm ? "#f59e0b" : "#0ea5e9", "#38bdf8", 18, false);
            pushLog(isOcr ? "OCR" : "PARSE", `Extracted ${payload.field_count} fields via ${payload.parser_mode}`, payload.latency_ms);
          } else if (st === "mcp_lookup") {
            updateStage("mcp_lookup", {
              status: payload.found ? "done" : "error",
              sublabel: `${payload.tool_name} · ${payload.found ? (lang === "zh" ? "已匹配" : "FOUND") : (lang === "zh" ? "未找到" : "MISS")}`,
              latencyMs: payload.latency_ms,
            });
            updateStage("validate", { status: "running", sublabel: lang === "zh" ? "核验规则中..." : "Checking..." });
            burstAtElement(stageNodeRefs.current.mcp_lookup, payload.found ? "#6366f1" : "#e11d48", "#0ea5e9", 18, false);
            pushLog("MCP", `${payload.tool_name}() -> ${payload.found ? "FOUND" : "MISS"}`, payload.latency_ms);
          } else if (st === "validate") {
            const cnt = Number(payload.issues_count ?? 0);
            updateStage("validate", {
              status: cnt === 0 ? "done" : "error",
              sublabel: cnt === 0 ? (lang === "zh" ? "全部规则通过" : "All pass") : (lang === "zh" ? `${cnt} 项异常` : `${cnt} issue(s)`),
              latencyMs: payload.latency_ms,
            });
            updateStage("decision", { status: "running", sublabel: lang === "zh" ? "执行门禁..." : "Deciding..." });
            burstAtElement(stageNodeRefs.current.validate, cnt === 0 ? "#10b981" : "#e11d48", "#f59e0b", 20, true);
            pushLog(
              "RULE",
              cnt === 0 ? "Deterministic validation PASSED." : `Flagged ${cnt}: ${(payload.issue_codes ?? []).join(", ")}`,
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
          updateStage("decision", { status: dStatus, sublabel: localizeStatus(finalRun.status, lang) });
          burstAtElement(
            stageNodeRefs.current.decision,
            finalRun.status === "awaiting_approval" ? "#f59e0b" : "#10b981",
            "#0ea5e9",
            28,
            true
          );
          pushLog(
            finalRun.status === "awaiting_approval" ? "HITL" : "MCP",
            finalRun.status === "awaiting_approval"
              ? `Interrupted for human review (v${finalRun.version}).`
              : `Auto-dispatched via MCP (${finalRun.run_id}).`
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
    setActiveTab("overview");
    setPipeline([
      { id: "ingest", label: STAGE_META.ingest.label[lang], sublabel: label, status: "running" },
      { id: "parse", label: STAGE_META.parse.label[lang], sublabel: "...", status: "idle" },
      { id: "mcp_lookup", label: STAGE_META.mcp_lookup.label[lang], sublabel: "...", status: "idle" },
      { id: "validate", label: STAGE_META.validate.label[lang], sublabel: "...", status: "idle" },
      { id: "decision", label: STAGE_META.decision.label[lang], sublabel: "...", status: "idle" },
    ]);
    pushLog("SYSTEM", `Starting SSE stream for ${label}...`);

    try {
      const res = await fetch(url, init);
      if (!res.ok) throw new Error(await res.text());
      const created = await consumeSseStream(res);
      if (created) {
        setRuns((prev) => [created, ...prev.filter((r) => r.run_id !== created.run_id)]);
        setSelectedRunId(created.run_id);
        pushToast(
          created.status === "awaiting_approval"
            ? lang === "zh"
              ? `发现 ${created.issues.length} 项待核验问题`
              : `${created.issues.length} issue(s) need review`
            : lang === "zh"
            ? "核验通过，已自动派单同步"
            : "Verified & auto-dispatched",
          created.status === "awaiting_approval" ? "warn" : "ok"
        );
      }
    } catch (err) {
      setErrorMsg(String(err));
      pushLog("ERROR", `Stream failed: ${String(err)}`);
      pushToast(lang === "zh" ? "解析请求失败，请检查后端服务" : "Stream request failed", "err");
    } finally {
      setIsStreaming(false);
      setBusy(false);
    }
  }

  async function handleIngestFixture(fixture: FixtureItem) {
    await runStream(`${API_BASE}/api/fixtures/${fixture.id}/ingest/stream`, { method: "POST" }, fixture.filename);
  }

  async function handleUploadInput(e: React.ChangeEvent<HTMLInputElement>) {
    const list = e.target.files ? Array.from(e.target.files) : [];
    if (list.length === 0) return;
    await uploadFiles(list);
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
      setPipeline(initialPipeline(lang));
      pushLog("SYSTEM", "Workspace runs reset.");
      pushToast(lang === "zh" ? "已清空演示记录" : "Demo runs cleared", "info");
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
      if (hasErrors && !hasEdits && !window.confirm(t.forceApproveConfirm)) return;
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
      setPipeline(pipelineFromRun(updated, lang));
      burstAtElement(
        decision === "approve" ? approveBtnRef.current : rejectBtnRef.current,
        decision === "approve" ? "#10b981" : "#e11d48",
        decision === "approve" ? "#0ea5e9" : "#f59e0b",
        38,
        true
      );
      pushLog("HITL", `Human ${decision.toUpperCase()} committed (v${updated.version}) -> ${updated.status}`);
      pushToast(
        decision === "approve"
          ? lang === "zh"
            ? "已通过并同步至 ERP/MES"
            : "Approved & dispatched via MCP"
          : lang === "zh"
          ? "已驳回并创建异常隔离单"
          : "Rejected & NCR ticket created",
        decision === "approve" ? "ok" : "err"
      );
    } catch (err) {
      setErrorMsg(String(err));
      pushLog("ERROR", `Review failed: ${String(err)}`);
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

  async function openPolicyDrawer() {
    setShowPolicyDrawer(true);
    try {
      const res = await fetch(`${API_BASE}/api/policy`);
      if (res.ok) setPolicy(await res.json());
    } catch {
      // keep local policy defaults
    }
  }

  async function savePolicy(rerunCurrent: boolean) {
    setBusy(true);
    try {
      const res = await fetch(`${API_BASE}/api/policy`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(policy),
      });
      if (!res.ok) throw new Error(await res.text());
      const saved: PolicyConfig = await res.json();
      setPolicy(saved);

      if (rerunCurrent && selectedRun) {
        const rr = await fetch(`${API_BASE}/api/runs/${selectedRun.run_id}/revalidate`, {
          method: "POST",
        });
        if (!rr.ok) throw new Error(await rr.text());
        const refreshed: WorkflowRun = await rr.json();
        setRuns((prev) => prev.map((r) => (r.run_id === refreshed.run_id ? refreshed : r)));
        setPipeline(pipelineFromRun(refreshed, lang));
        pushToast(
          lang === "zh"
            ? `策略已生效并重跑：${localizeStatus(refreshed.status, lang)}`
            : `Policy applied & revalidated: ${refreshed.status}`,
          refreshed.status === "awaiting_approval" ? "warn" : "ok"
        );
        pushLog("SYSTEM", `Policy revalidated ${refreshed.run_id} -> ${refreshed.status} (v${refreshed.version})`);
      } else {
        pushToast(lang === "zh" ? "策略配置已保存" : "Policy saved", "ok");
      }
      setShowPolicyDrawer(false);
    } catch (err) {
      setErrorMsg(String(err));
      pushToast(lang === "zh" ? "保存策略失败" : "Failed to save policy", "err");
    } finally {
      setBusy(false);
    }
  }

  async function openDashboardModal() {
    setShowDashboardModal(true);
    try {
      const [sumRes, erpRes, mesRes] = await Promise.all([
        fetch(`${API_BASE}/api/analytics/summary`),
        fetch(`${API_BASE}/api/master/erp`),
        fetch(`${API_BASE}/api/master/mes`),
      ]);
      if (sumRes.ok) setAnalytics(await sumRes.json());
      if (erpRes.ok) setErpOrders(await erpRes.json());
      if (mesRes.ok) setMesSpecs(await mesRes.json());
    } catch {
      setAnalytics(null);
    }
  }

  async function handleUpsertErp(e: React.FormEvent) {
    e.preventDefault();
    const qty = Number(newErp.expected_qty);
    const price = Number(newErp.expected_unit_price);
    if (!newErp.po_number.trim() || !newErp.sku.trim() || !newErp.supplier.trim() || !Number.isFinite(qty) || qty <= 0 || !Number.isFinite(price) || price < 0) {
      return;
    }
    setBusy(true);
    try {
      const res = await fetch(`${API_BASE}/api/master/erp`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          po_number: newErp.po_number.trim(),
          sku: newErp.sku.trim(),
          supplier: newErp.supplier.trim(),
          currency: "USD",
          expected_qty: qty,
          expected_unit_price: price,
          expected_total: Number((qty * price).toFixed(2)),
          status: "open",
        }),
      });
      if (!res.ok) throw new Error(await res.text());
      const listRes = await fetch(`${API_BASE}/api/master/erp`);
      if (listRes.ok) setErpOrders(await listRes.json());
      setNewErp({ po_number: "", sku: "", expected_qty: "100", expected_unit_price: "10.00", supplier: "" });
      pushToast(t.masterSaved, "ok");
    } catch (err) {
      setErrorMsg(String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleUpsertMes(e: React.FormEvent) {
    e.preventDefault();
    const specMin = Number(newMes.spec_min);
    const specMax = Number(newMes.spec_max);
    const aql = Number(newMes.aql_limit);
    if (!newMes.part_no.trim() || !newMes.part_name.trim() || !Number.isFinite(specMin) || !Number.isFinite(specMax) || specMax < specMin || !Number.isFinite(aql) || aql <= 0) {
      return;
    }
    setBusy(true);
    try {
      const res = await fetch(`${API_BASE}/api/master/mes`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          part_no: newMes.part_no.trim(),
          part_name: newMes.part_name.trim(),
          supplier: "Manual Registry",
          spec_min: specMin,
          spec_max: specMax,
          unit: "mm",
          aql_limit: aql,
        }),
      });
      if (!res.ok) throw new Error(await res.text());
      const listRes = await fetch(`${API_BASE}/api/master/mes`);
      if (listRes.ok) setMesSpecs(await listRes.json());
      setNewMes({ part_no: "", part_name: "", spec_min: "10.00", spec_max: "10.50", aql_limit: "0.025" });
      pushToast(t.masterSaved, "ok");
    } catch (err) {
      setErrorMsg(String(err));
    } finally {
      setBusy(false);
    }
  }

  const diffRows = useMemo(() => {
    if (!selectedRun || !activeMaster) return [];
    const ms = activeMaster;
    if (selectedRun.doc_type === "crossborder_invoice") {
      const qtyDoc = parseNum(fieldMap.quantity);
      const qtyExp = Number(ms.expected_qty);
      const priceDoc = parseNum(fieldMap.unit_price);
      const priceExp = Number(ms.expected_unit_price);
      const totalDoc = parseNum(fieldMap.total_amount);
      const totalExp = Number(ms.expected_total);
      return [
        {
          label: localizeField("sku", "SKU", lang),
          docVal: fieldMap.sku || "—",
          masterVal: String(ms.sku),
          match: (fieldMap.sku || "").trim() === String(ms.sku).trim(),
        },
        {
          label: localizeField("currency", "Currency", lang),
          docVal: fieldMap.currency || "—",
          masterVal: String(ms.currency),
          match: (fieldMap.currency || "").trim().toUpperCase() === String(ms.currency).toUpperCase(),
        },
        {
          label: localizeField("quantity", "Quantity", lang),
          docVal: fieldMap.quantity || "—",
          masterVal: String(ms.expected_qty),
          match: qtyDoc !== null && Math.abs(qtyDoc - qtyExp) < 1e-6,
        },
        {
          label: localizeField("unit_price", "Unit Price", lang),
          docVal: fieldMap.unit_price || "—",
          masterVal: priceExp.toFixed(2),
          match: priceDoc !== null && Math.abs(priceDoc - priceExp) <= 0.01,
        },
        {
          label: localizeField("total_amount", "Total Amount", lang),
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
        label: localizeField("part_no", "Part Number", lang),
        docVal: fieldMap.part_no || "—",
        masterVal: String(ms.part_no),
        match: (fieldMap.part_no || "").trim() === String(ms.part_no),
      },
      {
        label: `${localizeField("measured_value", "Measured", lang)}`,
        docVal: measured !== null ? measured.toFixed(2) : "—",
        masterVal: `[${specMin.toFixed(2)}, ${specMax.toFixed(2)}]`,
        match: measured !== null && measured >= specMin && measured <= specMax,
      },
      {
        label: lang === "zh" ? "AQL 不良率" : "AQL Defect Rate",
        docVal: rate !== null ? `${(rate * 100).toFixed(2)}%` : "—",
        masterVal: `<= ${(aqlLimit * 100).toFixed(2)}%`,
        match: rate !== null && rate <= aqlLimit + 1e-9,
      },
    ];
  }, [selectedRun, fieldMap, activeMaster, lang]);

  const gaugeData = useMemo(() => {
    if (!selectedRun || selectedRun.doc_type !== "manufacturing_iqc" || !activeMaster) return null;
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
    return {
      specMin,
      specMax,
      measured,
      unit: String(ms.unit ?? "mm"),
      safeLeft: toPct(specMin),
      safeWidth: Math.max(6, toPct(specMax) - toPct(specMin)),
      markerPct: toPct(measured),
      inSpec: measured >= specMin && measured <= specMax,
    };
  }, [selectedRun, fieldMap, activeMaster]);

  // Full-window Drag & Drop handlers
  const onDragEnter = (e: React.DragEvent) => {
    e.preventDefault();
    dragCounterRef.current += 1;
    if (dragCounterRef.current === 1) setDragActive(true);
  };
  const onDragOver = (e: React.DragEvent) => {
    e.preventDefault();
  };
  const onDragLeave = (e: React.DragEvent) => {
    e.preventDefault();
    dragCounterRef.current = Math.max(0, dragCounterRef.current - 1);
    if (dragCounterRef.current === 0) setDragActive(false);
  };
  const onDrop = async (e: React.DragEvent) => {
    e.preventDefault();
    dragCounterRef.current = 0;
    setDragActive(false);
    const list = Array.from(e.dataTransfer.files ?? []);
    if (list.length > 0) await uploadFiles(list);
  };

  return (
    <>
      <ParticleField ref={particleRef} fxMode={fxMode} isScanning={isStreaming} theme={theme} />

      <div
        className="app-shell"
        onDragEnter={onDragEnter}
        onDragOver={onDragOver}
        onDragLeave={onDragLeave}
        onDrop={onDrop}
      >
        {/* Top Bar */}
        <header className="topbar">
          <div className="brand">
            <div className="brand-mark">DF</div>
            <div>
              <div className="brand-title">
                DocFlow-Agent
                <span className={`live-dot ${isStreaming ? "scanning" : ""}`} />
                <span className="badge badge-cyan" style={{ fontSize: 10 }}>
                  {isStreaming ? t.streaming : t.appTag}
                </span>
              </div>
              <div className="brand-sub">{t.subtitle}</div>
            </div>
          </div>

          <div className="topbar-controls">
            <div className="seg-group">
              <button
                className={`seg-btn ${filterType === "all" ? "active" : ""}`}
                onClick={() => setFilterType("all")}
              >
                {t.all}
              </button>
              <button
                className={`seg-btn ${filterType === "crossborder_invoice" ? "active" : ""}`}
                onClick={() => setFilterType("crossborder_invoice")}
              >
                {t.crossborder}
              </button>
              <button
                className={`seg-btn ${filterType === "manufacturing_iqc" ? "active" : ""}`}
                onClick={() => setFilterType("manufacturing_iqc")}
              >
                {t.manufacturing}
              </button>
            </div>

            <button
              className="btn"
              title="中 / EN"
              onClick={() => {
                const next: Lang = lang === "zh" ? "en" : "zh";
                setLang(next);
                pushToast(next === "zh" ? "已切换为中文界面" : "Switched to English", "info");
              }}
            >
              <Languages size={13} /> {lang === "zh" ? "EN" : "中"}
            </button>

            <button
              className="btn"
              title={theme === "light" ? t.dark : t.light}
              onClick={() => setTheme((m) => (m === "light" ? "dark" : "light"))}
            >
              {theme === "light" ? <Moon size={13} /> : <Sun size={13} />}
            </button>

            <button
              className={`btn fx-toggle ${fxMode === "vivid" ? "vivid" : ""}`}
              title="FX"
              onClick={() => {
                const next: FxMode = fxMode === "vivid" ? "minimal" : "vivid";
                setFxMode(next);
              }}
            >
              <Sparkles size={13} /> {fxMode === "vivid" ? t.fxVivid : t.fxMinimal}
            </button>

            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept="application/pdf,image/png,image/jpeg,image/webp"
              style={{ display: "none" }}
              onChange={handleUploadInput}
            />
            <button
              className="btn btn-primary"
              disabled={busy}
              onClick={() => fileInputRef.current?.click()}
            >
              <Upload size={13} /> {t.upload}
            </button>

            <button className="btn" onClick={openPolicyDrawer} title={t.policyTitle}>
              <SlidersHorizontal size={13} /> {t.policy}
            </button>

            <button className="btn" onClick={openDashboardModal} title={t.dashTitle}>
              <Activity size={13} /> {t.dashboard}
            </button>

            <button className="btn" onClick={openEvalModal}>
              <BarChart3 size={13} /> {t.eval}
            </button>

            <button
              className="btn"
              title={t.shortcutsTitle}
              onClick={() => setShowShortcutsModal(true)}
            >
              <Keyboard size={13} />
            </button>

            <button
              className="btn"
              title={t.reset}
              disabled={busy || runs.length === 0}
              onClick={handleResetDemo}
            >
              <RotateCcw size={13} />
            </button>
          </div>
        </header>

        {/* 5-Node Pipeline HUD */}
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
                        <span className="mono" style={{ fontSize: 9.5, color: "var(--accent-text)" }}>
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

        {batchCount > 0 && (
          <div className="batch-bar">
            <Cpu size={14} />
            <span>
              {t.batchProcessing} ({batchCount})...
            </span>
            <div className="batch-track">
              <div className="batch-fill" />
            </div>
          </div>
        )}

        {errorMsg && (
          <div
            style={{
              background: "var(--err-bg)",
              color: "var(--err-text)",
              padding: "7px 16px",
              borderBottom: "1px solid var(--err-border)",
              fontSize: 12,
            }}
          >
            {errorMsg}
          </div>
        )}

        <main className="workspace">
          {/* Left Sidebar */}
          <aside className="sidebar">
            <div className="sidebar-search-wrap">
              <div className="sidebar-search">
                <Search size={13} className="sidebar-search-icon" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder={t.searchPlaceholder}
                  aria-label={t.searchPlaceholder}
                />
                {searchQuery && (
                  <button
                    type="button"
                    className="sidebar-search-clear"
                    onClick={() => setSearchQuery("")}
                    aria-label="Clear search"
                  >
                    <X size={12} />
                  </button>
                )}
              </div>
            </div>
            <div className="pane-header">
              <span>{t.demoFixtures} ({filteredFixtures.length})</span>
              <Cpu size={13} color="var(--accent)" />
            </div>
            <div className="scroll-area" style={{ maxHeight: "49%" }}>
              {filteredFixtures.map((f) => {
                const loc = localizeFixture(f, lang);
                return (
                  <div
                    key={f.id}
                    className="fixture-card glow-card"
                    onMouseMove={trackGlow}
                    onClick={() => !busy && handleIngestFixture(f)}
                    style={{ opacity: busy ? 0.65 : 1 }}
                  >
                    <div className="row-between">
                      <strong style={{ fontSize: 12, color: "var(--text-strong)" }}>
                        {loc.title}
                      </strong>
                      <Play size={12} color="var(--accent)" />
                    </div>
                    <div className="fixture-desc" title={loc.description}>
                      {loc.description}
                    </div>
                    <div className="row-between" style={{ marginTop: 7 }}>
                      <span className="badge badge-neutral">{localizeDocType(f.doc_type, lang)}</span>
                      <span
                        className={
                          f.expected_decision === "auto_dispatch"
                            ? "badge badge-ok"
                            : "badge badge-warn"
                        }
                      >
                        {f.expected_decision === "auto_dispatch" ? t.cleanTag : t.hitlTag}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>

            <div className="pane-header" style={{ borderTop: "1px solid var(--border)" }}>
              <span>{t.workflowRuns} ({filteredRuns.length})</span>
            </div>
            <div className="scroll-area">
              {filteredRuns.length === 0 && (
                <div style={{ color: "var(--text-muted)", padding: 10, fontSize: 12 }}>
                  {t.emptyRuns}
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
                    <span
                      className="mono"
                      style={{
                        fontWeight: 600,
                        color: "var(--text-strong)",
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                        whiteSpace: "nowrap",
                      }}
                    >
                      {r.filename}
                    </span>
                    <span className="mono" style={{ color: "var(--accent-text)" }}>
                      v{r.version}
                    </span>
                  </div>
                  <div className="row-between" style={{ marginTop: 6 }}>
                    <span className={statusBadgeClass(r.status)}>
                      {localizeStatus(r.status, lang)}
                    </span>
                    <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                      {r.issues.length} {t.issuesUnit}
                    </span>
                  </div>
                </button>
              ))}
            </div>
          </aside>

          {/* Center Pane */}
          <section className="viewer-pane">
            <div className="pane-header">
              <span>
                <FileText size={13} style={{ verticalAlign: "middle", marginRight: 6, color: "var(--accent)" }} />
                {t.visualGrounding}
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
                  <span className="mono" style={{ color: "var(--accent-text)" }}>
                    {localizeParserMode(selectedRun.parse_meta.parser_mode, lang)} ·{" "}
                    {selectedRun.parse_meta.parse_latency_ms}ms ·{" "}
                    {selectedRun.parse_meta.estimated_tokens} tok
                  </span>
                </div>
              )}
            </div>

            {selectedRun ? (
              <DocumentStage
                run={selectedRun}
                lang={lang}
                currentPage={currentPage}
                isStreaming={isStreaming}
                highlightedKeys={highlightedKeys}
                highlightedRowNo={highlightedRowNo}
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
                  <Cpu size={32} color="var(--accent)" style={{ marginBottom: 10 }} />
                  <div
                    style={{
                      color: "var(--text-strong)",
                      fontWeight: 700,
                      fontSize: 15,
                      marginBottom: 8,
                    }}
                  >
                    {t.readyTitle}
                  </div>
                  <div style={{ fontSize: 12.5 }}>{t.readyDesc}</div>
                </div>
              </div>
            )}
          </section>

          {/* Right Pane: 3-Tab Decluttered Inspector */}
          <section className="inspector-pane">
            <div className="inspector-tabs">
              <button
                className={`tab-btn ${activeTab === "overview" ? "active" : ""}`}
                onClick={() => setActiveTab("overview")}
              >
                <ClipboardCheck size={14} /> {t.tabOverview}
                {selectedRun && selectedRun.issues.length > 0 && (
                  <span className="tab-badge warn">{selectedRun.issues.length}</span>
                )}
              </button>
              <button
                className={`tab-btn ${activeTab === "fields" ? "active" : ""}`}
                onClick={() => setActiveTab("fields")}
              >
                <ListChecks size={14} /> {t.tabFields}
                {selectedRun && <span className="tab-badge">{selectedRun.fields.length}</span>}
              </button>
              <button
                className={`tab-btn ${activeTab === "telemetry" ? "active" : ""}`}
                onClick={() => setActiveTab("telemetry")}
              >
                <Terminal size={14} /> {t.tabTelemetry}
                {selectedRun && <span className="tab-badge">{selectedRun.mcp_calls.length}</span>}
              </button>
            </div>

            <div className="scroll-area">
              {!selectedRun ? (
                <div className="section-card">
                  <div style={{ color: "var(--text-muted)", fontSize: 12.5 }}>{t.emptyRuns}</div>
                </div>
              ) : (
                <>
                  {/* TAB 1: Overview & Approval */}
                  {activeTab === "overview" && (
                    <>
                      {verdict && (
                        <div className={`verdict-banner ${verdict.tone}`}>
                          {verdict.tone === "ok" ? (
                            <CheckCircle2 size={18} style={{ flexShrink: 0, marginTop: 1 }} />
                          ) : verdict.tone === "warn" ? (
                            <AlertTriangle size={18} style={{ flexShrink: 0, marginTop: 1 }} />
                          ) : (
                            <ShieldAlert size={18} style={{ flexShrink: 0, marginTop: 1 }} />
                          )}
                          <div>{verdict.text}</div>
                        </div>
                      )}

                      <div className="export-bar" style={{ flexWrap: "wrap" }}>
                        {issueFieldList.length > 0 && (
                          <button
                            type="button"
                            className="btn"
                            style={{ marginRight: "auto" }}
                            onClick={() => jumpToIssueField(1)}
                            title="N / P"
                          >
                            <AlertTriangle size={12} color="var(--warn)" />{" "}
                            {t.nextIssueBtn} ({(activeIssueIdx % issueFieldList.length) + 1}/{issueFieldList.length})
                          </button>
                        )}
                        <button
                          type="button"
                          className="btn"
                          onClick={() => handleExport("json")}
                        >
                          <Download size={12} /> {t.exportJson}
                        </button>
                        <button
                          type="button"
                          className="btn"
                          onClick={() => handleExport("csv")}
                        >
                          <Download size={12} /> {t.exportCsv}
                        </button>
                        <button
                          type="button"
                          className="btn"
                          onClick={() => handleExport("md")}
                        >
                          <Download size={12} /> {t.exportMd}
                        </button>
                        <button
                          type="button"
                          className="btn"
                          onClick={handleCopyMarkdown}
                        >
                          <Copy size={12} /> {t.copyMd}
                        </button>
                      </div>

                      {selectedRun.status === "awaiting_approval" && (
                        <div className="section-card glow-card highlight-warn" onMouseMove={trackGlow}>
                          <div className="section-title">
                            <span>
                              {t.hitlGate} (v{selectedRun.version})
                            </span>
                            <span className="badge badge-warn">A / R</span>
                          </div>
                          <input
                            className="field-input"
                            placeholder={t.notePlaceholder}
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
                              <CheckCircle2 size={14} /> {t.approveBtn}
                            </button>
                            <button
                              ref={rejectBtnRef}
                              className="btn btn-reject"
                              disabled={busy}
                              onClick={() => handleReview("reject")}
                            >
                              <XCircle size={14} /> {t.rejectBtn}
                            </button>
                          </div>
                        </div>
                      )}

                      <div className="section-card glow-card" onMouseMove={trackGlow}>
                        <div className="section-title">
                          <span>
                            <GitCompare
                              size={13}
                              style={{ verticalAlign: "middle", marginRight: 6, color: "var(--accent)" }}
                            />
                            {selectedRun.doc_type === "crossborder_invoice" ? t.erpDiff : t.mesDiff}
                          </span>
                          <span className={activeMaster ? "badge badge-ok" : "badge badge-err"}>
                            <DbIcon size={10} style={{ marginRight: 4 }} />
                            {activeMaster ? t.masterMatched : t.masterMissing}
                          </span>
                        </div>

                        {!activeMaster ? (
                          <div style={{ color: "var(--err-text)", fontSize: 12 }}>
                            {t.masterMissingMsg}
                          </div>
                        ) : (
                          <>
                            <table className="diff-table">
                              <thead>
                                <tr>
                                  <th>{t.colField}</th>
                                  <th>{t.colDocVal}</th>
                                  <th>{t.colMasterVal}</th>
                                  <th>{t.colStatus}</th>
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
                                    <td>{row.match ? t.statusOk : t.statusDiff}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>

                            {gaugeData && (
                              <div className="gauge-wrap">
                                <div className="row-between">
                                  <span style={{ fontSize: 11.5, fontWeight: 600, color: "var(--text-strong)" }}>
                                    <Gauge size={13} style={{ verticalAlign: "middle", marginRight: 5 }} />
                                    {t.tolGauge}
                                  </span>
                                  <span className={gaugeData.inSpec ? "badge badge-ok" : "badge badge-err"}>
                                    {gaugeData.measured.toFixed(2)} {gaugeData.unit} (
                                    {gaugeData.inSpec ? t.inSpec : t.outOfSpec})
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
                                  />
                                </div>
                                <div className="gauge-labels mono">
                                  <span>LSL: {gaugeData.specMin.toFixed(2)} {gaugeData.unit}</span>
                                  <span>{t.safeZone}</span>
                                  <span>USL: {gaugeData.specMax.toFixed(2)} {gaugeData.unit}</span>
                                </div>
                              </div>
                            )}
                          </>
                        )}
                      </div>

                      {selectedRun.line_items && selectedRun.line_items.length > 1 && (
                        <div className="section-card glow-card" onMouseMove={trackGlow}>
                          <div className="section-title">
                            <span>
                              <ListChecks size={13} style={{ verticalAlign: "middle", marginRight: 6, color: "var(--accent)" }} />
                              {selectedRun.doc_type === "crossborder_invoice"
                                ? t.multilineInvTitle
                                : t.multilineIqcTitle}{" "}
                              ({selectedRun.line_items.length})
                            </span>
                            <span className={selectedRun.line_items.some((i) => i.status === "error") ? "badge badge-err" : "badge badge-ok"}>
                              {selectedRun.line_items.some((i) => i.status === "error") ? t.rowFail : t.rowPass}
                            </span>
                          </div>
                          {selectedRun.doc_type === "crossborder_invoice" ? (
                            <table className="multiline-table">
                              <thead>
                                <tr>
                                  <th>#</th>
                                  <th>SKU</th>
                                  <th>Qty</th>
                                  <th>Price</th>
                                  <th>Total</th>
                                  <th>{t.colStatus}</th>
                                </tr>
                              </thead>
                              <tbody>
                                {selectedRun.line_items.map((item) => (
                                  <tr
                                    key={item.line_no}
                                    className={item.status === "error" ? "row-err" : "row-ok"}
                                    onMouseEnter={() => setHighlightedRowNo(item.line_no)}
                                    onMouseLeave={() => setHighlightedRowNo(null)}
                                  >
                                    <td className="mono">{item.line_no}</td>
                                    <td className="mono">{item.sku_or_item}</td>
                                    <td className="mono">{item.quantity}</td>
                                    <td className="mono">{item.unit_price.toFixed(2)}</td>
                                    <td className="mono">{item.line_total.toFixed(2)}</td>
                                    <td title={item.note ?? ""}>
                                      {item.status === "error" ? t.rowFail : t.rowPass}
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          ) : (
                            <table className="multiline-table">
                              <thead>
                                <tr>
                                  <th>ID</th>
                                  <th>{lang === "zh" ? "检测项" : "Checkpoint"}</th>
                                  <th>{lang === "zh" ? "公差 (mm)" : "Spec (mm)"}</th>
                                  <th>{lang === "zh" ? "实测 (mm)" : "Measured"}</th>
                                  <th>{t.colStatus}</th>
                                </tr>
                              </thead>
                              <tbody>
                                {selectedRun.line_items.map((item) => (
                                  <tr
                                    key={item.line_no}
                                    className={item.status === "error" ? "row-err" : "row-ok"}
                                    onMouseEnter={() => setHighlightedRowNo(item.line_no)}
                                    onMouseLeave={() => setHighlightedRowNo(null)}
                                  >
                                    <td className="mono">{item.sku_or_item}</td>
                                    <td>{item.description}</td>
                                    <td className="mono">
                                      {item.spec_min != null && item.spec_max != null
                                        ? `${item.spec_min.toFixed(2)} - ${item.spec_max.toFixed(2)}`
                                        : "—"}
                                    </td>
                                    <td className="mono">
                                      {item.measured_value !== null && item.measured_value !== undefined
                                        ? item.measured_value.toFixed(2)
                                        : "—"}
                                    </td>
                                    <td title={item.note ?? ""}>
                                      {item.status === "error" ? t.rowFail : t.rowPass}
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          )}
                        </div>
                      )}

                      <div className="section-card glow-card" onMouseMove={trackGlow}>
                        <div className="section-title">
                          <span>
                            <ShieldAlert size={13} style={{ verticalAlign: "middle", marginRight: 6 }} />
                            {t.ruleChecks} ({selectedRun.issues.length})
                          </span>
                          {selectedRun.issues.length === 0 && (
                            <span className="badge badge-ok">{t.allPassed}</span>
                          )}
                        </div>
                        {selectedRun.issues.length === 0 ? (
                          <div style={{ color: "var(--ok-text)", fontSize: 12 }}>
                            <CheckCircle2 size={14} style={{ verticalAlign: "middle", marginRight: 5 }} />
                            {t.allPassedMsg}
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
                                  <AlertTriangle size={13} style={{ verticalAlign: "middle", marginRight: 5 }} />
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
                    </>
                  )}

                  {/* TAB 2: Extracted Fields */}
                  {activeTab === "fields" && (
                    <div className="section-card glow-card" onMouseMove={trackGlow}>
                      <div className="section-title">
                        <span>{t.extractedFields}</span>
                        <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                          {selectedRun.status === "awaiting_approval" ? t.editable : t.locked}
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
                              {localizeField(f.key, f.label, lang)}
                              {f.source === "human_override" && (
                                <span className="badge badge-ok" style={{ marginLeft: 4, fontSize: 9.5 }}>
                                  {t.edited}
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
                                color: f.confidence < 0.85 ? "var(--warn-text)" : "var(--ok-text)",
                              }}
                            >
                              {Math.round(f.confidence * 100)}%
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  )}

                  {/* TAB 3: Telemetry, LangGraph Waterfall & MCP Trace */}
                  {activeTab === "telemetry" && (
                    <>
                      {selectedRun.spans && selectedRun.spans.length > 0 && (() => {
                        const maxEnd = Math.max(
                          1,
                          ...selectedRun.spans.map((s) => s.start_ms + Math.max(s.duration_ms, 0.5))
                        );
                        return (
                          <div className="section-card glow-card" onMouseMove={trackGlow}>
                            <div className="section-title">
                              <span>
                                <Cpu size={13} style={{ verticalAlign: "middle", marginRight: 6, color: "var(--accent)" }} />
                                {t.waterfallTitle}
                              </span>
                              <span className="badge badge-cyan">
                                {selectedRun.graph_engine || "langgraph"} · {maxEnd.toFixed(1)}ms
                              </span>
                            </div>
                            {selectedRun.spans.map((sp, idx) => {
                              const leftPct = Math.max(0, Math.min(96, (sp.start_ms / maxEnd) * 100));
                              const widthPct = Math.max(
                                4,
                                Math.min(100 - leftPct, (Math.max(sp.duration_ms, 0.4) / maxEnd) * 100)
                              );
                              return (
                                <div key={`${sp.node}-${idx}`} className="waterfall-row">
                                  <span className="waterfall-name" title={sp.name}>
                                    {sp.name}
                                  </span>
                                  <div className="waterfall-track">
                                    <div
                                      className={`waterfall-bar ${sp.status}`}
                                      style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                                      title={`${sp.node}: +${sp.start_ms}ms · dur ${sp.duration_ms}ms`}
                                    />
                                  </div>
                                  <span className="mono waterfall-dur">{sp.duration_ms.toFixed(1)}ms</span>
                                </div>
                              );
                            })}
                          </div>
                        );
                      })()}

                      <div className="section-card glow-card" onMouseMove={trackGlow}>
                        <div className="section-title">
                          <span>
                            <Terminal size={13} style={{ verticalAlign: "middle", marginRight: 6, color: "var(--accent)" }} />
                            {t.telemetryTitle}
                          </span>
                          <span className="mono" style={{ fontSize: 10.5, color: isStreaming ? "var(--accent-text)" : "var(--text-muted)" }}>
                            {isStreaming ? t.streamingDot : t.idle}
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

                      <div className="section-card glow-card" onMouseMove={trackGlow}>
                        <div className="section-title">
                          <span>
                            <Wrench size={13} style={{ verticalAlign: "middle", marginRight: 6, color: "var(--accent)" }} />
                            {t.mcpTraceTitle} ({selectedRun.mcp_calls.length})
                          </span>
                        </div>
                        {selectedRun.mcp_calls.map((c) => (
                          <div key={c.id} className="trace-item">
                            <div className="row-between">
                              <strong className="mono" style={{ color: "var(--accent-text)" }}>
                                {c.tool_name}
                              </strong>
                              <span className="mono" style={{ color: "var(--text-muted)" }}>
                                {c.latency_ms}ms {c.idempotent_replay ? "· REPLAY" : ""}
                              </span>
                            </div>
                            <pre className="mono trace-pre">
                              {JSON.stringify({ args: c.arguments, result: c.result }, null, 2)}
                            </pre>
                          </div>
                        ))}
                      </div>
                    </>
                  )}
                </>
              )}
            </div>
          </section>
        </main>

        {/* Full-screen Drag & Drop Overlay */}
        {dragActive && (
          <div className="dropzone-overlay">
            <div className="dropzone-card">
              <Upload size={40} color="var(--accent)" style={{ marginBottom: 12 }} />
              <div style={{ fontSize: 18, fontWeight: 700, color: "var(--text-strong)", marginBottom: 6 }}>
                {t.dropTitle}
              </div>
              <div style={{ color: "var(--text-muted)", fontSize: 13 }}>{t.dropSub}</div>
            </div>
          </div>
        )}

        {/* Toast Notifications */}
        <div className="toast-stack" aria-live="polite">
          {toasts.map((msg) => (
            <div key={msg.id} className={`toast-item ${msg.tone}`}>
              {msg.tone === "ok" && <CheckCircle2 size={14} color="var(--ok)" />}
              {msg.tone === "warn" && <AlertTriangle size={14} color="var(--warn)" />}
              {msg.tone === "err" && <XCircle size={14} color="var(--err)" />}
              {msg.tone === "info" && <Sparkles size={14} color="var(--accent)" />}
              <span>{msg.text}</span>
            </div>
          ))}
        </div>

        {/* Eval Modal */}
        {showEvalModal && (
          <div className="modal-backdrop" onClick={() => setShowEvalModal(false)}>
            <div className="modal-card" onClick={(e) => e.stopPropagation()}>
              <div className="row-between">
                <h3 style={{ margin: 0, color: "var(--text-strong)" }}>{t.evalTitle}</h3>
                <button className="btn" onClick={() => setShowEvalModal(false)}>
                  {t.close}
                </button>
              </div>
              {!evalReport?.available ? (
                <p style={{ color: "var(--text-muted)" }}>
                  Run <code>uv run python evals/run_eval.py</code> in <code>backend/</code>.
                </p>
              ) : (
                <>
                  <div className="kpi-grid">
                    <div className="kpi-box">
                      <div className="kpi-val">
                        {((evalReport.field_exact_match ?? 0) * 100).toFixed(1)}%
                      </div>
                      <div className="kpi-label">{t.kpiMatch}</div>
                    </div>
                    <div className="kpi-box">
                      <div className="kpi-val" style={{ color: "var(--ok-text)" }}>
                        {((evalReport.anomaly_recall ?? 0) * 100).toFixed(1)}%
                      </div>
                      <div className="kpi-label">{t.kpiRecall}</div>
                    </div>
                    <div className="kpi-box">
                      <div className="kpi-val" style={{ color: "var(--warn-text)" }}>
                        {evalReport.p95_latency_ms} ms
                      </div>
                      <div className="kpi-label">{t.kpiP95}</div>
                    </div>
                    <div className="kpi-box">
                      <div className="kpi-val">{evalReport.token_savings_pct}%</div>
                      <div className="kpi-label">{t.kpiToken}</div>
                    </div>
                  </div>
                  <table className="eval-table">
                    <thead>
                      <tr>
                        <th>ID</th>
                        <th>Scenario</th>
                        <th>Acc</th>
                        <th>Expected → Detected</th>
                        <th>Rules</th>
                        <th>Latency</th>
                      </tr>
                    </thead>
                    <tbody>
                      {evalReport.cases?.map((c) => (
                        <tr key={c.id}>
                          <td className="mono">{c.id}</td>
                          <td>{localizeDocType(c.doc_type as DocumentType, lang)}</td>
                          <td>{(c.field_accuracy * 100).toFixed(0)}%</td>
                          <td>
                            {c.expected_anomaly ? (lang === "zh" ? "异常" : "Anomaly") : (lang === "zh" ? "正常" : "Clean")} →{" "}
                            <strong style={{ color: c.detected_anomaly ? "var(--warn-text)" : "var(--ok-text)" }}>
                              {c.detected_anomaly ? (lang === "zh" ? "人工复核" : "HITL") : (lang === "zh" ? "自动放行" : "Auto")}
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

        {/* Policy Hot-Config Slide-Over Drawer */}
        {showPolicyDrawer && (
          <div className="drawer-backdrop" onClick={() => setShowPolicyDrawer(false)}>
            <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
              <div className="row-between">
                <h3 style={{ margin: 0, color: "var(--text-strong)" }}>
                  <SlidersHorizontal size={15} style={{ verticalAlign: "middle", marginRight: 6 }} />
                  {t.policyTitle}
                </h3>
                <button className="btn" onClick={() => setShowPolicyDrawer(false)}>
                  {t.close}
                </button>
              </div>

              <div className="policy-group">
                <div className="policy-label">
                  <span>{t.policyConfLabel}</span>
                  <span className="mono" style={{ color: "var(--accent-text)" }}>
                    {(policy.confidence_threshold * 100).toFixed(0)}%
                  </span>
                </div>
                <input
                  className="policy-range"
                  type="range"
                  min={0.5}
                  max={0.99}
                  step={0.01}
                  value={policy.confidence_threshold}
                  onChange={(e) =>
                    setPolicy((p) => ({ ...p, confidence_threshold: Number(e.target.value) }))
                  }
                />
              </div>

              <div className="policy-group">
                <div className="policy-label">
                  <span>{t.policyTolLabel}</span>
                  <span className="mono" style={{ color: "var(--accent-text)" }}>
                    ±{policy.price_tolerance.toFixed(2)}
                  </span>
                </div>
                <input
                  className="policy-range"
                  type="range"
                  min={0}
                  max={5}
                  step={0.01}
                  value={policy.price_tolerance}
                  onChange={(e) =>
                    setPolicy((p) => ({ ...p, price_tolerance: Number(e.target.value) }))
                  }
                />
              </div>

              <div className="policy-group">
                <label className="row-between" style={{ cursor: "pointer", fontSize: 12.5 }}>
                  <span>{t.policyAutoDispatch}</span>
                  <input
                    type="checkbox"
                    checked={policy.auto_dispatch_clean}
                    onChange={(e) =>
                      setPolicy((p) => ({ ...p, auto_dispatch_clean: e.target.checked }))
                    }
                  />
                </label>
                <label
                  className="row-between"
                  style={{ cursor: "pointer", fontSize: 12.5, marginTop: 10 }}
                >
                  <span>{t.policyNotifyHitl}</span>
                  <input
                    type="checkbox"
                    checked={policy.notify_on_hitl}
                    onChange={(e) =>
                      setPolicy((p) => ({ ...p, notify_on_hitl: e.target.checked }))
                    }
                  />
                </label>
              </div>

              <div className="policy-group">
                <div className="policy-label">
                  <span>
                    <Bell size={13} style={{ verticalAlign: "middle", marginRight: 5 }} />
                    {t.policyChannel}
                  </span>
                </div>
                <div className="seg-group" style={{ width: "100%" }}>
                  {(["feishu", "dingtalk", "slack"] as const).map((ch) => (
                    <button
                      key={ch}
                      className={`seg-btn ${policy.webhook_channel === ch ? "active" : ""}`}
                      style={{ flex: 1 }}
                      onClick={() => setPolicy((p) => ({ ...p, webhook_channel: ch }))}
                    >
                      {ch === "feishu" ? t.chFeishu : ch === "dingtalk" ? t.chDingtalk : t.chSlack}
                    </button>
                  ))}
                </div>
              </div>

              <div className="policy-group">
                <div className="policy-label">
                  <span>{t.policyVlmTitle}</span>
                </div>
                <div className="seg-group" style={{ width: "100%", marginBottom: 8 }}>
                  {(["none", "ollama", "openai_compat"] as const).map((prov) => (
                    <button
                      key={prov}
                      type="button"
                      className={`seg-btn ${(policy.vlm_provider ?? "none") === prov ? "active" : ""}`}
                      style={{ flex: 1 }}
                      onClick={() => setPolicy((p) => ({ ...p, vlm_provider: prov }))}
                    >
                      {prov === "none" ? t.vlmOff : prov === "ollama" ? t.vlmOllama : t.vlmOpenai}
                    </button>
                  ))}
                </div>
                {(policy.vlm_provider ?? "none") !== "none" && (
                  <div style={{ display: "flex", flexDirection: "column", gap: 6, marginBottom: 8 }}>
                    <input
                      className="field-input"
                      placeholder={policy.vlm_provider === "ollama" ? "http://127.0.0.1:11434" : "https://api.openai.com/v1"}
                      value={policy.vlm_base_url ?? ""}
                      onChange={(e) => setPolicy((p) => ({ ...p, vlm_base_url: e.target.value }))}
                    />
                    <input
                      className="field-input"
                      placeholder={policy.vlm_provider === "ollama" ? "qwen2.5vl:7b" : "gpt-4o-mini"}
                      value={policy.vlm_model ?? ""}
                      onChange={(e) => setPolicy((p) => ({ ...p, vlm_model: e.target.value }))}
                    />
                  </div>
                )}
                <button
                  type="button"
                  className="btn"
                  style={{ width: "100%", justifyContent: "center" }}
                  disabled={vlmTesting}
                  onClick={handleTestVlm}
                >
                  {vlmTesting ? "..." : t.vlmTestBtn}
                </button>
              </div>

              <div style={{ display: "flex", flexDirection: "column", gap: 8, marginTop: "auto" }}>
                <button
                  className="btn btn-primary"
                  style={{ justifyContent: "center", padding: "9px 12px" }}
                  disabled={busy || !selectedRun}
                  onClick={() => savePolicy(true)}
                >
                  {t.policySaveRerun}
                </button>
                <button
                  className="btn"
                  style={{ justifyContent: "center", padding: "8px 12px" }}
                  disabled={busy}
                  onClick={() => savePolicy(false)}
                >
                  {t.policySave}
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Ops Analytics & Mock Notification Feed Modal */}
        {showDashboardModal && (
          <div className="modal-backdrop" onClick={() => setShowDashboardModal(false)}>
            <div className="modal-card" style={{ width: "min(780px, 94vw)" }} onClick={(e) => e.stopPropagation()}>
              <div className="row-between" style={{ marginBottom: 12 }}>
                <h3 style={{ margin: 0, color: "var(--text-strong)" }}>
                  <Activity size={16} style={{ verticalAlign: "middle", marginRight: 7 }} />
                  {t.dashTitle}
                </h3>
                <button className="btn" onClick={() => setShowDashboardModal(false)}>
                  {t.close}
                </button>
              </div>
              <div className="seg-group" style={{ marginBottom: 12 }}>
                <button
                  type="button"
                  className={`seg-btn ${dashTab === "stats" ? "active" : ""}`}
                  onClick={() => setDashTab("stats")}
                >
                  {t.dashTabStats}
                </button>
                <button
                  type="button"
                  className={`seg-btn ${dashTab === "master" ? "active" : ""}`}
                  onClick={() => setDashTab("master")}
                >
                  {t.dashTabMaster}
                </button>
              </div>
              {dashTab === "master" ? (
                <>
                  <div className="section-card">
                    <div className="section-title">
                      <span>{t.erpRegistry} ({erpOrders.length})</span>
                    </div>
                    <div style={{ maxHeight: 170, overflowY: "auto" }}>
                      <table className="diff-table">
                        <thead>
                          <tr>
                            <th>PO</th>
                            <th>SKU</th>
                            <th>{lang === "zh" ? "数量" : "Qty"}</th>
                            <th>{lang === "zh" ? "单价" : "Price"}</th>
                            <th>{lang === "zh" ? "总额" : "Total"}</th>
                            <th>{lang === "zh" ? "供应商" : "Supplier"}</th>
                          </tr>
                        </thead>
                        <tbody>
                          {erpOrders.map((po) => (
                            <tr key={po.po_number}>
                              <td className="mono">{po.po_number}</td>
                              <td className="mono">{po.sku}</td>
                              <td className="mono">{po.expected_qty}</td>
                              <td className="mono">{po.expected_unit_price.toFixed(2)}</td>
                              <td className="mono">{po.expected_total.toFixed(2)}</td>
                              <td>{po.supplier}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <form className="master-form-grid" onSubmit={handleUpsertErp}>
                      <input
                        className="field-input"
                        placeholder="PO Number"
                        value={newErp.po_number}
                        onChange={(e) => setNewErp((s) => ({ ...s, po_number: e.target.value }))}
                        required
                      />
                      <input
                        className="field-input"
                        placeholder="SKU"
                        value={newErp.sku}
                        onChange={(e) => setNewErp((s) => ({ ...s, sku: e.target.value }))}
                        required
                      />
                      <input
                        className="field-input"
                        type="number"
                        step="any"
                        placeholder="Qty"
                        value={newErp.expected_qty}
                        onChange={(e) => setNewErp((s) => ({ ...s, expected_qty: e.target.value }))}
                        required
                      />
                      <input
                        className="field-input"
                        type="number"
                        step="0.01"
                        placeholder="Unit Price"
                        value={newErp.expected_unit_price}
                        onChange={(e) => setNewErp((s) => ({ ...s, expected_unit_price: e.target.value }))}
                        required
                      />
                      <input
                        className="field-input"
                        placeholder="Supplier"
                        value={newErp.supplier}
                        onChange={(e) => setNewErp((s) => ({ ...s, supplier: e.target.value }))}
                        required
                      />
                      <button type="submit" className="btn btn-primary" disabled={busy}>
                        {t.addErpBtn}
                      </button>
                    </form>
                  </div>

                  <div className="section-card" style={{ marginBottom: 0 }}>
                    <div className="section-title">
                      <span>{t.mesRegistry} ({mesSpecs.length})</span>
                    </div>
                    <div style={{ maxHeight: 170, overflowY: "auto" }}>
                      <table className="diff-table">
                        <thead>
                          <tr>
                            <th>{lang === "zh" ? "料号" : "Part No"}</th>
                            <th>{lang === "zh" ? "名称" : "Name"}</th>
                            <th>{lang === "zh" ? "公差区间" : "Spec Range"}</th>
                            <th>AQL</th>
                          </tr>
                        </thead>
                        <tbody>
                          {mesSpecs.map((sp) => (
                            <tr key={sp.part_no}>
                              <td className="mono">{sp.part_no}</td>
                              <td>{sp.part_name}</td>
                              <td className="mono">
                                [{sp.spec_min.toFixed(2)}, {sp.spec_max.toFixed(2)}] {sp.unit}
                              </td>
                              <td className="mono">&lt;= {(sp.aql_limit * 100).toFixed(2)}%</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <form className="master-form-grid" onSubmit={handleUpsertMes}>
                      <input
                        className="field-input"
                        placeholder="Part No"
                        value={newMes.part_no}
                        onChange={(e) => setNewMes((s) => ({ ...s, part_no: e.target.value }))}
                        required
                      />
                      <input
                        className="field-input"
                        placeholder="Part Name"
                        value={newMes.part_name}
                        onChange={(e) => setNewMes((s) => ({ ...s, part_name: e.target.value }))}
                        required
                      />
                      <input
                        className="field-input"
                        type="number"
                        step="0.01"
                        placeholder="Spec Min"
                        value={newMes.spec_min}
                        onChange={(e) => setNewMes((s) => ({ ...s, spec_min: e.target.value }))}
                        required
                      />
                      <input
                        className="field-input"
                        type="number"
                        step="0.01"
                        placeholder="Spec Max"
                        value={newMes.spec_max}
                        onChange={(e) => setNewMes((s) => ({ ...s, spec_max: e.target.value }))}
                        required
                      />
                      <input
                        className="field-input"
                        type="number"
                        step="0.001"
                        placeholder="AQL (0-1)"
                        value={newMes.aql_limit}
                        onChange={(e) => setNewMes((s) => ({ ...s, aql_limit: e.target.value }))}
                        required
                      />
                      <button type="submit" className="btn btn-primary" disabled={busy}>
                        {t.addMesBtn}
                      </button>
                    </form>
                  </div>
                </>
              ) : !analytics ? (
                <p style={{ color: "var(--text-muted)" }}>Loading...</p>
              ) : (
                <>
                  <div className="kpi-grid">
                    <div className="kpi-box">
                      <div className="kpi-val">{analytics.total_runs}</div>
                      <div className="kpi-label">{t.dashTotal}</div>
                    </div>
                    <div className="kpi-box">
                      <div className="kpi-val" style={{ color: "var(--ok-text)" }}>
                        {(analytics.auto_pass_rate * 100).toFixed(1)}%
                      </div>
                      <div className="kpi-label">{t.dashAutoRate}</div>
                    </div>
                    <div className="kpi-box">
                      <div className="kpi-val" style={{ color: "var(--warn-text)" }}>
                        {(analytics.hitl_rate * 100).toFixed(1)}%
                      </div>
                      <div className="kpi-label">{t.dashHitlRate}</div>
                    </div>
                    <div className="kpi-box">
                      <div className="kpi-val">{analytics.avg_parse_ms} ms</div>
                      <div className="kpi-label">{t.dashAvgMs}</div>
                    </div>
                  </div>

                  <div className="section-card">
                    <div className="section-title">
                      <span>{t.dashIssues}</span>
                    </div>
                    {analytics.issue_breakdown.length === 0 ? (
                      <div style={{ color: "var(--text-muted)", fontSize: 12 }}>{t.dashNoIssues}</div>
                    ) : (
                      (() => {
                        const maxC = Math.max(1, ...analytics.issue_breakdown.map((x) => x.count));
                        return analytics.issue_breakdown.map((row) => (
                          <div key={row.code} className="bar-chart-row">
                            <span className="mono" style={{ overflowWrap: "anywhere" }}>
                              {row.code}
                            </span>
                            <div className="bar-chart-track">
                              <div
                                className="bar-chart-fill"
                                style={{ width: `${Math.max(8, (row.count / maxC) * 100)}%` }}
                              />
                            </div>
                            <span className="mono" style={{ textAlign: "right", fontWeight: 700 }}>
                              {row.count}
                            </span>
                          </div>
                        ));
                      })()
                    )}
                  </div>

                  <div className="section-card" style={{ marginBottom: 0 }}>
                    <div className="section-title">
                      <span>
                        <Bell size={13} style={{ verticalAlign: "middle", marginRight: 5 }} />
                        {t.dashNotifs} ({analytics.recent_notifications.length})
                      </span>
                    </div>
                    {analytics.recent_notifications.length === 0 ? (
                      <div style={{ color: "var(--text-muted)", fontSize: 12 }}>{t.dashNoNotifs}</div>
                    ) : (
                      <div style={{ maxHeight: 220, overflowY: "auto" }}>
                        {analytics.recent_notifications.map((n) => (
                          <div key={n.id} className={`notif-item ${n.severity}`}>
                            <div className="row-between">
                              <strong style={{ fontSize: 12, color: "var(--text-strong)" }}>
                                {n.title}
                              </strong>
                              <span className="badge badge-cyan">{n.channel}</span>
                            </div>
                            <div style={{ fontSize: 11.5, color: "var(--text-muted)", marginTop: 3 }}>
                              {n.summary}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </>
              )}
            </div>
          </div>
        )}

        {/* Shortcuts Modal */}
        {showShortcutsModal && (
          <div className="modal-backdrop" onClick={() => setShowShortcutsModal(false)}>
            <div className="modal-card" style={{ width: "min(440px, 90vw)" }} onClick={(e) => e.stopPropagation()}>
              <div className="row-between" style={{ marginBottom: 10 }}>
                <h3 style={{ margin: 0, color: "var(--text-strong)" }}>{t.shortcutsTitle}</h3>
                <button className="btn" onClick={() => setShowShortcutsModal(false)}>
                  {t.close}
                </button>
              </div>
              <div className="shortcut-row">
                <span>{t.scSwitch}</span>
                <span><kbd className="kbd">↑</kbd> / <kbd className="kbd">↓</kbd></span>
              </div>
              <div className="shortcut-row">
                <span>{t.scApprove}</span>
                <kbd className="kbd">A</kbd>
              </div>
              <div className="shortcut-row">
                <span>{t.scReject}</span>
                <kbd className="kbd">R</kbd>
              </div>
              <div className="shortcut-row">
                <span>{t.scNextIssue}</span>
                <span><kbd className="kbd">N</kbd> / <kbd className="kbd">P</kbd></span>
              </div>
              <div className="shortcut-row">
                <span>{t.scZoom}</span>
                <span><kbd className="kbd">+</kbd> / <kbd className="kbd">-</kbd></span>
              </div>
              <div className="shortcut-row">
                <span>{t.scReset}</span>
                <kbd className="kbd">0</kbd>
              </div>
              <div className="shortcut-row" style={{ borderBottom: "none" }}>
                <span>{t.scClose}</span>
                <kbd className="kbd">Esc</kbd>
              </div>
            </div>
          </div>
        )}
      </div>
    </>
  );
}
