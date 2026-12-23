import type { DocumentType, FixtureItem, PipelineStage, WorkflowRun } from "./types";

export type Lang = "zh" | "en";
export type ThemeMode = "light" | "dark";

export const STATUS_LABELS: Record<string, Record<Lang, string>> = {
  ingested: { zh: "已接入", en: "ingested" },
  parsed: { zh: "已解析", en: "parsed" },
  validated: { zh: "已校验", en: "validated" },
  awaiting_approval: { zh: "待人工复核", en: "awaiting_approval" },
  auto_approved: { zh: "自动通过", en: "auto_approved" },
  approved: { zh: "已通过", en: "approved" },
  rejected: { zh: "已驳回建单", en: "rejected" },
  dispatched: { zh: "已派单同步", en: "dispatched" },
};

export const STAGE_META: Record<PipelineStage, { label: Record<Lang, string>; sub: Record<Lang, string> }> = {
  ingest: {
    label: { zh: "单据接入", en: "INGEST" },
    sub: { zh: "PDF / 图片加载", en: "PDF / Image load" },
  },
  parse: {
    label: { zh: "解析 / OCR", en: "PARSE / OCR" },
    sub: { zh: "PyMuPDF · 离线 OCR", en: "PyMuPDF · RapidOCR" },
  },
  mcp_lookup: {
    label: { zh: "MCP 查主数据", en: "MCP LOOKUP" },
    sub: { zh: "ERP / MES 联查", en: "ERP / MES master" },
  },
  validate: {
    label: { zh: "规则核验", en: "RULE ENGINE" },
    sub: { zh: "算术 · 公差 · AQL", en: "Math · Tol · AQL" },
  },
  decision: {
    label: { zh: "审批决策", en: "DECISION" },
    sub: { zh: "自动放行 / 人工门禁", en: "Auto / HITL gate" },
  },
};

export const FIELD_LABELS: Record<string, Record<Lang, string>> = {
  invoice_no: { zh: "发票号", en: "Invoice No." },
  po_number: { zh: "采购单号", en: "PO Number" },
  supplier: { zh: "供应商", en: "Supplier" },
  currency: { zh: "币种", en: "Currency" },
  hs_code: { zh: "海关编码 (HS)", en: "HS Code" },
  sku: { zh: "商品 SKU", en: "SKU" },
  quantity: { zh: "数量", en: "Quantity" },
  unit_price: { zh: "单价", en: "Unit Price" },
  total_amount: { zh: "总金额", en: "Total Amount" },
  gross_weight: { zh: "毛重 (kg)", en: "Gross Weight (kg)" },
  net_weight: { zh: "净重 (kg)", en: "Net Weight (kg)" },
  incoterms: { zh: "贸易术语", en: "Incoterms" },
  report_no: { zh: "质检单号", en: "Report No." },
  lot_no: { zh: "批次号", en: "Lot No." },
  part_no: { zh: "物料料号", en: "Part Number" },
  sample_size: { zh: "抽检样本量", en: "Sample Size" },
  defect_qty: { zh: "不良品数", en: "Defect Qty" },
  measured_value: { zh: "实测尺寸 (mm)", en: "Measured (mm)" },
  spec_range: { zh: "标准公差范围", en: "Spec Range" },
  inspector: { zh: "检验员", en: "Inspector" },
};

export const SOURCE_LABELS: Record<string, Record<Lang, string>> = {
  layout_parser: { zh: "版面解析", en: "layout_parser" },
  rapidocr_onnx: { zh: "离线 OCR", en: "rapidocr_onnx" },
  vlm_fallback: { zh: "视觉模型兜底", en: "vlm_fallback" },
  human_override: { zh: "人工修正", en: "human_override" },
};

export const PARSER_MODE_LABELS: Record<string, Record<Lang, string>> = {
  layout_deterministic: { zh: "电子版面解析", en: "layout_deterministic" },
  rapidocr_onnx: { zh: "本地离线 OCR", en: "rapidocr_onnx" },
  image_scan_no_ocr: { zh: "扫描件未识别", en: "image_scan_no_ocr" },
};

export const FIXTURE_ZH: Record<string, { title: string; desc: string }> = {
  cb_inv_clean_01: {
    title: "CB-01 正常商业发票",
    desc: "金额与 ERP 采购单 PO-2026-8801 完全一致，自动放行。",
  },
  cb_inv_math_err_02: {
    title: "CB-02 金额算术错误",
    desc: "发票总额 3900.00 与 300 × 12.00 = 3600.00 不符，触发拦截。",
  },
  cb_inv_weight_inv_03: {
    title: "CB-03 毛重小于净重",
    desc: "报关重量逻辑异常（毛重 88.0kg < 净重 95.5kg）。",
  },
  cb_inv_qty_mismatch_04: {
    title: "CB-04 采购数量对不上",
    desc: "供应商开票 450 件，但 ERP 预期 400 件，差异待核查。",
  },
  cb_inv_blur_conf_05: {
    title: "CB-05 模糊字段 (VLM 路由)",
    desc: "HS 编码低置信度，触发视觉模型分层路由与人工复核。",
  },
  cb_inv_scan_ocr_06: {
    title: "CB-06 扫描件发票 (离线 OCR)",
    desc: "无文本层纸质扫描图，本地 RapidOCR 识别并自动对账。",
  },
  mfg_iqc_clean_01: {
    title: "MFG-01 合格传动轴 IQC",
    desc: "实测 12.01mm 在 [11.95, 12.05] 公差内且 AQL 合格。",
  },
  mfg_iqc_tolerance_02: {
    title: "MFG-02 尺寸超公差",
    desc: "齿轮外径 45.28mm 超出 MES 公差上限 45.10mm。",
  },
  mfg_iqc_aql_fail_03: {
    title: "MFG-03 AQL 不良率超标",
    desc: "抽检不良率 6.0% (6/100) 超出 MES 上限 2.5%。",
  },
  mfg_iqc_unknown_part_04: {
    title: "MFG-04 未登记物料号",
    desc: "料号 PN-MOTOR-999 未在 MES 物料主数据中注册。",
  },
  mfg_iqc_clean_05: {
    title: "MFG-05 合格控制板 PCB",
    desc: "厚度 1.60mm、零不良，核验通过自动入库放行。",
  },
  mfg_iqc_scan_ocr_06: {
    title: "MFG-06 扫描件超差单 (离线 OCR)",
    desc: "无文本层扫描图，离线 OCR 捕获 45.28mm 超差并拦截。",
  },
  cb_inv_multiline_07: {
    title: "CB-07 多行 SKU 发票 (第 2 行算错)",
    desc: "3 行 SKU 逐行校验，第 2 行 100 × 12.00 应为 1200.00，实写 1350.00。",
  },
  mfg_iqc_multiline_07: {
    title: "MFG-07 多测点 IQC (测点 2 超差)",
    desc: "3 测点公差矩阵，内孔深度 CHK-2 实测 25.24mm 超出 [24.90, 25.10]。",
  },
};

export function localizeFixture(f: FixtureItem, lang: Lang): { title: string; description: string } {
  if (lang === "zh" && FIXTURE_ZH[f.id]) {
    return { title: FIXTURE_ZH[f.id].title, description: FIXTURE_ZH[f.id].desc };
  }
  return { title: f.title, description: f.description };
}

export function localizeStatus(status: string, lang: Lang): string {
  return STATUS_LABELS[status]?.[lang] ?? status;
}

export function localizeField(key: string, fallback: string, lang: Lang): string {
  return FIELD_LABELS[key]?.[lang] ?? fallback;
}

export function localizeSource(source: string, lang: Lang): string {
  return SOURCE_LABELS[source]?.[lang] ?? source;
}

export function localizeParserMode(mode: string, lang: Lang): string {
  if (lang === "zh" && PARSER_MODE_LABELS[mode]) return PARSER_MODE_LABELS[mode].zh;
  return mode;
}

export function localizeDocType(dt: DocumentType, lang: Lang): string {
  if (lang === "zh") return dt === "crossborder_invoice" ? "跨境 ERP" : "制造 MES";
  return dt === "crossborder_invoice" ? "Cross-Border ERP" : "Manufacturing MES";
}

export function buildPlainSummary(run: WorkflowRun, lang: Lang): { tone: "ok" | "warn" | "err"; text: string } {
  const errIssues = run.issues.filter((i) => i.severity === "error");
  const warnIssues = run.issues.filter((i) => i.severity === "warning");

  if (run.status === "rejected") {
    return {
      tone: "err",
      text:
        lang === "zh"
          ? `已由人工驳回并同步创建异常隔离单（v${run.version}），外部写入已幂等留痕。`
          : `Rejected by reviewer (v${run.version}) and quarantine NCR dispatched idempotently.`,
    };
  }
  if (run.status === "dispatched" || run.status === "auto_approved") {
    return {
      tone: "ok",
      text:
        lang === "zh"
          ? `核验通过！全部字段与主数据一致，已通过 MCP 安全同步至业务系统（v${run.version}）。`
          : `All checks passed. Reconciled with master data and synced safely via MCP (v${run.version}).`,
    };
  }
  if (errIssues.length > 0) {
    const first = errIssues[0];
    return {
      tone: "err",
      text:
        lang === "zh"
          ? `拦截到 ${errIssues.length} 项硬性异常（如 ${first.code}），请在核对原图高亮框后修正字段或驳回建单。`
          : `Blocked ${errIssues.length} critical violation(s) (${first.code}). Edit highlighted fields or reject.`,
    };
  }
  if (warnIssues.length > 0) {
    return {
      tone: "warn",
      text:
        lang === "zh"
          ? `存在 ${warnIssues.length} 项低置信度提示（建议复核原图黄框），确认无误即可放行。`
          : `${warnIssues.length} low-confidence field(s) need quick human confirmation before dispatch.`,
    };
  }
  return {
    tone: "ok",
    text:
      lang === "zh"
        ? "单据解析完成，等待确认。"
        : "Document parsed and ready for review.",
  };
}

export const UI = {
  zh: {
    appTag: "智能审单台",
    streaming: "实时解析中",
    subtitle: "支持拖拽上传 / Ctrl+V 贴截图 · 离线 OCR · 确定性规则 · MCP 同步",
    all: "全部",
    crossborder: "跨境",
    manufacturing: "制造",
    fxVivid: "生动",
    fxMinimal: "极简",
    light: "浅色",
    dark: "深色",
    upload: "上传",
    eval: "评测",
    policy: "策略",
    dashboard: "看板",
    policyTitle: "规则策略热配置",
    policyConfLabel: "置信度拦截阈值",
    policyTolLabel: "金额容差 (元/美元)",
    policyAutoDispatch: "无异常单自动通过 MCP 派单",
    policyNotifyHitl: "拦截进人工复核时发送告警通知",
    policyChannel: "模拟通知渠道",
    policySave: "保存策略",
    policySaveRerun: "保存并重跑当前单据",
    chFeishu: "飞书卡片",
    chDingtalk: "钉钉机器人",
    chSlack: "Slack Webhook",
    dashTitle: "运营统计看板 & 通知记录",
    dashTotal: "总处理单数",
    dashAutoRate: "首轮自动放行率",
    dashHitlRate: "人工拦截率",
    dashAvgMs: "平均解析耗时",
    dashIssues: "高频异常分布",
    dashNoIssues: "暂无异常记录",
    dashNotifs: "模拟 Webhook 推送记录",
    dashNoNotifs: "暂无推送记录（触发拦截或审批后自动生成）",
    demoFixtures: "示例单据",
    workflowRuns: "处理记录",
    emptyRuns: "点选上方任意单据，或直接拖拽 / Ctrl+V 粘贴截图开始体验。",
    cleanTag: "可自动放行",
    hitlTag: "需人工核验",
    issuesUnit: "项问题",
    visualGrounding: "原图坐标定位",
    readyTitle: "准备就绪，随时审单",
    readyDesc: "点击左侧示例单据，或直接把 PDF / 截图拖进窗口、按 Ctrl+V 粘贴剪贴板截图，立刻观看 5 节点流式解析与原图高亮。",
    dropTitle: "松手即可开始智能识别",
    dropSub: "支持 PDF / PNG / JPG / WEBP，无文本层扫描件自动启用本地离线 OCR",
    tabOverview: "概览与审批",
    tabFields: "字段明细",
    tabTelemetry: "日志 & MCP",
    erpDiff: "ERP 采购单对账",
    mesDiff: "MES 公差与 AQL 对账",
    masterMatched: "主数据已匹配",
    masterMissing: "主数据未找到",
    masterMissingMsg: "未在主数据表中查到对应记录，已安全拦截转人工处理。",
    colField: "字段",
    colDocVal: "单据值",
    colMasterVal: "系统预期",
    colStatus: "状态",
    statusOk: "✓ 一致",
    statusDiff: "✗ 差异",
    tolGauge: "尺寸公差仪表盘",
    inSpec: "公差内",
    outOfSpec: "超差",
    safeZone: "安全公差区",
    ruleChecks: "规则核验明细",
    allPassed: "全部通过",
    allPassedMsg: "算术校验、业务不变量与主数据对账均已通过。",
    hitlGate: "人工审批门禁",
    notePlaceholder: "选填审批备注（将不可篡改写入审计日志）...",
    approveBtn: "通过并派单 MCP",
    rejectBtn: "驳回并建异常单",
    extractedFields: "提取字段明细（悬停联动高亮）",
    editable: "可修改",
    locked: "已锁定",
    edited: "已改",
    telemetryTitle: "实时智能体与 MCP 日志",
    mcpTraceTitle: "MCP 工具调用轨迹",
    waterfallTitle: "LangGraph 节点耗时瀑布图",
    multilineInvTitle: "多行 SKU 明细核验",
    multilineIqcTitle: "多测点公差矩阵",
    batchProcessing: "正在并行批量处理",
    rowPass: "✓ 正常",
    rowFail: "✗ 异常",
    idle: "空闲",
    streamingDot: "● 流式传输中",
    reset: "清空",
    resetView: "复位",
    dragHint: "可拖拽",
    sourceLabel: "来源",
    confLabel: "置信度",
    applyBtn: "应用",
    lockedSuffix: "（已锁定）",
    evalTitle: "DocFlow-Agent 评测基准报告",
    close: "关闭",
    kpiMatch: "字段精确匹配",
    kpiRecall: "异常拦截召回率",
    kpiP95: "P95 延迟（含 OCR）",
    kpiToken: "较全页 VLM 省 Token",
    shortcutsTitle: "快捷键一览",
    scSwitch: "切换处理记录",
    scApprove: "审批通过当前待复核单据",
    scReject: "驳回当前待复核单据",
    scZoom: "放大 / 缩小原图画布",
    scReset: "重置画布缩放与位置",
    scClose: "关闭浮窗 / 弹窗",
    forceApproveConfirm: "当前单据仍存在未修正的异常项，确定强制通过并同步至业务系统吗？",
    searchPlaceholder: "搜索样本或记录...",
    exportJson: "导出 JSON",
    exportCsv: "导出 CSV",
    exportMd: "导出 MD",
    copyMd: "复制 MD",
    copiedMd: "已复制 RAG Markdown 到剪贴板",
    exportDone: "已导出核验报告",
    nextIssueBtn: "定位异常",
    scNextIssue: "跳转下一个 / 上一个异常字段",
    policyVlmTitle: "BYOK 视觉模型路由 (VLM)",
    vlmOff: "关闭 (仅 OCR)",
    vlmOllama: "Ollama 本地",
    vlmOpenai: "OpenAI 兼容",
    vlmTestBtn: "测试连通性",
    dashTabStats: "运营统计",
    dashTabMaster: "主数据台账 (ERP / MES)",
    erpRegistry: "ERP 采购单主数据",
    mesRegistry: "MES 物料公差标准",
    addErpBtn: "新增 / 更新 PO",
    addMesBtn: "新增 / 更新物料标准",
    masterSaved: "主数据已写入，重跑单据即可生效",
  },
  en: {
    appTag: "STUDIO",
    streaming: "STREAMING",
    subtitle: "Drag & drop or Ctrl+V screenshot · Offline OCR · Rules · MCP v2",
    all: "All",
    crossborder: "Trade",
    manufacturing: "Factory",
    fxVivid: "Vivid",
    fxMinimal: "Calm",
    light: "Light",
    dark: "Dark",
    upload: "Upload",
    eval: "Eval",
    policy: "Policy",
    dashboard: "Stats",
    policyTitle: "Live Policy Config",
    policyConfLabel: "Confidence Threshold",
    policyTolLabel: "Price Tolerance",
    policyAutoDispatch: "Auto-dispatch clean runs via MCP",
    policyNotifyHitl: "Send webhook alert on HITL interrupt",
    policyChannel: "Mock Alert Channel",
    policySave: "Save Policy",
    policySaveRerun: "Save & Revalidate Run",
    chFeishu: "Feishu Card",
    chDingtalk: "DingTalk Bot",
    chSlack: "Slack Webhook",
    dashTitle: "Ops Analytics & Alert Feed",
    dashTotal: "Total Runs",
    dashAutoRate: "Auto-Pass Rate",
    dashHitlRate: "HITL Hold Rate",
    dashAvgMs: "Avg Parse Latency",
    dashIssues: "Exception Breakdown",
    dashNoIssues: "No exceptions logged yet",
    dashNotifs: "Mock Webhook Deliveries",
    dashNoNotifs: "No notifications yet (generated on HITL or review)",
    demoFixtures: "Demo Docs",
    workflowRuns: "Recent Runs",
    emptyRuns: "Click any sample above, drag a file in, or press Ctrl+V to paste a screenshot.",
    cleanTag: "Auto Pass",
    hitlTag: "Needs Review",
    issuesUnit: "issue(s)",
    visualGrounding: "Visual Grounding",
    readyTitle: "Ready to Review",
    readyDesc: "Pick a fixture on the left, drop a PDF/image anywhere, or press Ctrl+V to paste a screenshot for instant 5-stage SSE parsing.",
    dropTitle: "Drop to Analyze Document",
    dropSub: "PDF / PNG / JPG / WEBP supported — scanned images auto-route to offline RapidOCR",
    tabOverview: "Overview",
    tabFields: "Fields",
    tabTelemetry: "Logs & MCP",
    erpDiff: "ERP PO Reconciliation",
    mesDiff: "MES Spec & AQL Check",
    masterMatched: "Master Matched",
    masterMissing: "Master Missing",
    masterMissingMsg: "No matching master record found. Safely held for human review.",
    colField: "Field",
    colDocVal: "Document",
    colMasterVal: "Expected",
    colStatus: "Result",
    statusOk: "✓ OK",
    statusDiff: "✗ DIFF",
    tolGauge: "Dimensional Tolerance Gauge",
    inSpec: "IN SPEC",
    outOfSpec: "OUT OF SPEC",
    safeZone: "Safe Zone",
    ruleChecks: "Rule Validation Checks",
    allPassed: "All Passed",
    allPassedMsg: "Arithmetic, invariants, and master reconciliation passed.",
    hitlGate: "Human Approval Gate",
    notePlaceholder: "Optional reviewer note (saved to immutable audit log)...",
    approveBtn: "Approve & Dispatch MCP",
    rejectBtn: "Reject & Open NCR",
    extractedFields: "Extracted Fields (Hover to glow)",
    editable: "Editable",
    locked: "Locked",
    edited: "edited",
    telemetryTitle: "Live Agent & MCP Telemetry",
    mcpTraceTitle: "MCP Tool Execution Trace",
    waterfallTitle: "LangGraph Span Waterfall",
    multilineInvTitle: "Multi-SKU Line-Item Check",
    multilineIqcTitle: "Multi-Checkpoint Matrix",
    batchProcessing: "Batch processing",
    rowPass: "✓ OK",
    rowFail: "✗ ERR",
    idle: "IDLE",
    streamingDot: "● STREAMING",
    reset: "Reset",
    resetView: "Reset",
    dragHint: "Drag",
    sourceLabel: "Source",
    confLabel: "conf",
    applyBtn: "Apply",
    lockedSuffix: "(locked)",
    evalTitle: "DocFlow-Agent Eval Benchmark",
    close: "Close",
    kpiMatch: "Field Exact Match",
    kpiRecall: "Anomaly Recall",
    kpiP95: "P95 Latency (incl. OCR)",
    kpiToken: "Token Saved vs VLM",
    shortcutsTitle: "Keyboard Shortcuts",
    scSwitch: "Switch workflow run",
    scApprove: "Approve awaiting run",
    scReject: "Reject awaiting run",
    scZoom: "Zoom document canvas",
    scReset: "Reset zoom & pan",
    scClose: "Close popover / modal",
    forceApproveConfirm: "This document still has unresolved ERROR issues without edits. Force approve and dispatch via MCP anyway?",
    searchPlaceholder: "Search fixtures or runs...",
    exportJson: "Export JSON",
    exportCsv: "Export CSV",
    exportMd: "Export MD",
    copyMd: "Copy MD",
    copiedMd: "Copied RAG Markdown to clipboard",
    exportDone: "Exported verification report",
    nextIssueBtn: "Next Issue",
    scNextIssue: "Jump next / prev flagged field",
    policyVlmTitle: "BYOK Vision Model (VLM)",
    vlmOff: "Off (OCR Only)",
    vlmOllama: "Local Ollama",
    vlmOpenai: "OpenAI Compat",
    vlmTestBtn: "Test Connection",
    dashTabStats: "Analytics",
    dashTabMaster: "Master Data (ERP / MES)",
    erpRegistry: "ERP Purchase Orders",
    mesRegistry: "MES Quality Specs",
    addErpBtn: "Upsert PO",
    addMesBtn: "Upsert MES Spec",
    masterSaved: "Master record saved — revalidate run to apply",
  },
} as const;
