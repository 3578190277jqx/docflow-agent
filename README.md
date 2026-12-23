# DocFlow-Agent — 多模态单据解析与自动化审批工作流引擎

[![CI](https://github.com/3578190277jqx/docflow-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/3578190277jqx/docflow-agent/actions/workflows/ci.yml)

面向 **跨境电商供应链单据** 与 **制造业 IQC 来料质检** 双场景的 AI 应用工程系统：将非结构化 PDF/图像单据解析为带**归一化坐标框（Bounding Box）溯源**的结构化字段，结合**确定性业务规则校验**、**持久化人工审批（HITL + 乐观锁）**、**标准 MCP Server 工具接入**以及**量化 Eval Benchmark**，完整隔离模型不确定性与核心业务写操作。

## 流程演示

**发票金额异常如何处理**　发票写着 3,900 美元，300 件商品按单价 12 美元计算应为 3,600 美元。系统标出原文位置并拦截差异，审核人核对采购单后修正金额，再回写模拟 ERP。

![发票金额异常如何处理，16 秒循环动画](docs/demo/walkthrough.gif)

[高清 MP4](docs/demo/walkthrough.mp4) · [单据样本](backend/fixtures/manifest.json) · [审批测试](backend/tests/test_docflow.py)

> 动画根据仓库业务逻辑绘制，使用模拟数据，界面为示意图。

## 技术栈（Tech Stack）

| 层级 | 技术选型 | 核心用途 |
| :--- | :--- | :--- |
| **后端与工作流** | `Python 3.11+` · `LangGraph (StateGraph)` · `FastAPI` · `Uvicorn` · `Pydantic v2` | 真实 LangGraph 状态图编排与条件路由、Span 级耗时追踪、REST/SSE 流式接口、批量并行上传（`ThreadPoolExecutor`） |
| **文档与离线 OCR 解析** | `PyMuPDF (pymupdf)` · `RapidOCR (PaddleOCR ONNX)` · `Pillow` · `ReportLab` | 电子 PDF 词块坐标（BBox）提取、纯图像/扫描件离线 OCR 识别与真实像素 BBox 生成、合成单据生成 |
| **视觉模型路由（VLM）** | `httpx` · `Ollama Vision API` (`qwen2.5vl`) · `OpenAI-Compatible VLM` | 低置信度字段 / 纯扫描件分层路由、JSON Schema 强约束、本地代理隔离（`trust_env=False`）与超时优雅降级 |
| **工具协议与外部集成** | `MCP v2 SDK (MCPServer)` | 标准 `stdio` MCP Server，封装 ERP/MES 查询与带 `idempotency_key` 的幂等回写工具 |
| **存储与事务一致性** | `SQLite (WAL 模式)` · `BEGIN IMMEDIATE` · 乐观锁 `version` | 持久化工作流断点恢复、审计轨迹原子落库、并发/过期页面审批防重 |
| **前端工作台** | `React 19` · `TypeScript` · `Vite` · `Canvas 60fps 粒子` · `SSE` · `i18n` | 极简浅色默认 + 深浅双模一键切换、原生中英双语（`中 / EN`，告别浏览器机翻）、全屏拖拽上传 & `Ctrl+V` 贴截图、三标签减负（`概览与审批 / 字段明细 / 日志 & MCP`）、人话版审单结论与 Toast 反馈 |
| **测试与评测** | `Pytest` · `httpx.MockTransport` · 自研 `Eval Benchmark` | 端到端单测、Mock VLM 路由/超时降级测试、Field Exact Match / Anomaly Recall / P95 / Token 节省量化报告 |

## 系统架构

```mermaid
flowchart LR
  A["PDF / PNG / JPG 单据"] --> B{"是否含文本层?"}
  B -->|"电子 PDF"| B1["Layer 1: PyMuPDF 版面词块坐标"]
  B -->|"扫描件 / 图片"| B2["Layer 2: RapidOCR (PaddleOCR ONNX) 离线 OCR"]
  B1 --> D["结构化字段 + 真实归一化 BBox"]
  B2 --> D
  D -->|"低置信度 < 0.85"| C["Layer 3: VLM 分层兜底 (Ollama / OpenAI)"]
  C -->|"JSON Schema + 降级保护"| D
  D --> E["MCP 查询主数据 (ERP PO / MES Spec)"]
  E --> F["确定性规则引擎 (算术/公差/AQL/对账)"]
  F -->|"无异常"| G["MCP 幂等回写 ERP/MES"]
  F -->|"有异常 / 低置信度"| H["SQLite WAL 持久化挂起 (HITL)"]
  H -->|"人工修正 + 乐观锁 vN 审批"| F
```

## 核心亮点

1. **清新极简双模工作台 + 原生中英双语 + 60fps 光粒子引擎**
   - 默认清新浅色主题与原生中文文案（`notranslate` 告别机翻），右上角一键切换 **`中 / EN`**、**`浅色 / 深色`** 与粒子 **`生动 / 极简`** 模式。
   - **极速输入与减负交互**：支持全屏拖拽上传与 **`Ctrl+V` 直接粘贴剪贴板截图**秒起离线 OCR；右侧采用 **`概览与审批 / 字段明细 / 日志 & MCP`** 三标签排布，顶部配备一句话人话版审单结论卡与丝滑 Toast 反馈。
   - **沉浸画布与事件粒子**：文档画布支持滚轮缩放（`60%–240%`）与拖拽平移、点击 BBox 就地弹出毛玻璃编辑浮窗、SSE 5 节点流式光粒爆发及快捷键（`↑`/`↓` 切单、`A` 通过、`R` 驳回、`+`/`-`/`0` 缩放、`?` 查看全部）。
2. **高仿真单据 + 多模态坐标溯源（Visual BBox Grounding）**
   - 内置 **14 份高仿真单据**（12 份 PDF + 2 份含扫描纸张颗粒感的纯图像 PNG），覆盖单行/多行 SKU 发票与多测点 IQC 质检单，带边框表格、条形码与矢量印章（红章海关出口章 / 蓝章 IQC 质检章）。
   - 三层解析：`PyMuPDF`（电子 PDF）→ `RapidOCR`（PaddleOCR ONNX 离线扫描图）→ 可选 `VLM` 分层兜底；SVG 覆盖层实现发光 BBox 与右侧字段/异常告警双向联动高亮及悬浮标签胶囊。
3. **ERP/MES 可视化 Diff 对账与公差仪表盘**
   - 右侧直观展示「单据提取值 vs ERP/MES 主数据预期值」逐项 Diff（高亮 `✗ DIFF` 差异行），制造业 IQC 场景自带 **Dimensional Tolerance Gauge 公差仪表盘**（绿色安全区 `[LSL, USL]` + 发光实测指针）。
4. **双场景多行明细核验与批量并行处理（绝不让 LLM 做算术或直接放行）**
   - **跨境电商多行 SKU 发票**：自动解析 `ITEM-N` 表格行与每行 BBox，逐行核验 `数量 × 单价 = 小计` 与整单汇总，并与 ERP 采购单四维对账。
   - **制造业多测点 IQC 质检单**：自动解析 `CHK-N` 多测点公差矩阵并逐项判定 `[spec_min, spec_max]`、AQL 不良率与 MES 物料主数据。
   - **批量并行上传 + LangGraph Span 耗时瀑布图**：新增 `/api/documents/ingest/batch` 支持多文件并行入库；`日志 & MCP` 标签页内置 **LangSmith 风格耗时瀑布图**，直观展示各 LangGraph 节点起止时间与耗时。
5. **规则策略热配置 + 模拟 Webhook 告警 + 主数据台账与运营看板**
   - 顶栏 **`策略`** 抽屉支持动态调整置信度拦截阈值、金额容差、自动放行开关与通知渠道（飞书卡片 / 钉钉机器人 / Slack Webhook），并可一键**保存并重跑当前单据**（`POST /api/runs/{id}/revalidate`）。
   - 顶栏 **`看板`** 弹窗集成两大视图：
     - **运营统计**：聚合总处理单数、首轮自动放行率、人工拦截率、平均解析耗时、高频异常分布柱状图及模拟 Webhook 推送记录。
     - **主数据台账（ERP / MES）**：支持在线查看与动态新增/更新采购单（`POST /api/master/erp`）及物料公差标准（`POST /api/master/mes`，含 `spec_max >= spec_min` 强校验），重跑未登记物料单据即可即时生效。
6. **持久化人工审批工作流（Durable HITL & 乐观锁防重）**
   - 所有异常或低置信度单据在 SQLite WAL + `BEGIN IMMEDIATE` 事务中持久化挂起（跨进程重启可恢复）。
   - 审核员可在前端修正提取字段并重新触发确定性校验；审批接口强制校验版本号 `version`，杜绝旧页面重复审批与并发竞态。
7. **标准 MCP Server、检索导出、安全加固与量化 Eval Benchmark**
   - 基于 MCP v2 SDK (`MCPServer`) 封装 `erp_get_order`, `erp_sync_invoice`, `mes_get_spec`, `mes_dispatch_iqc` 标准工具，写操作带 `idempotency_key` 幂等保障。
   - **侧栏实时搜索过滤 & 结构化导出**：支持按文件名、ID、状态、异常码与中英文标题实时筛选；一键导出 **JSON**、带 UTF-8 BOM（兼容 Excel 中文）的 **CSV**，以及参考 **Docling / LandingAI ADE** 的 **RAG-ready Markdown + `__provenance__` 坐标锚点**（`GET /api/runs/{id}/export?format=json|csv|md`）。
   - **BYOK 视觉模型热切换与快速键盘审单**：参考 **Docpulse-AI** 与 **LandingAI** 审单台模式，`策略` 抽屉支持运行时切换 `关闭 (仅 OCR) / Ollama 本地 / OpenAI 兼容` 并一键探测连通性（`POST /api/vlm/test`，API Key 仅用于探测不落盘）；工作台支持 **`N` / `P`** 快捷键逐个跳转定位异常/低置信度字段并自动翻页高亮原图 BBox。
   - **安全加固**：支持 `DOCFLOW_CORS_ORIGINS` 可配置跨域（避免 `*` 与凭据冲突）、上传文件名清洗与 `UPLOAD_DIR` 路径防穿越校验、以及分页渲染页码边界检查（越界返回 `400` / `404`）。
   - **14 份混合单据 Eval Benchmark**（见 `docs/EVAL_REPORT.md`）：Field Exact Match **99.32%**、Anomaly Recall **100.0%**、False Positive Rate **0.0%**、Token 节省 **99.5%**，配套 **25 项自动化测试**（`pytest` 全覆盖）。

## 快速启动

### 方式一：Windows 双击一键启动（推荐）

直接双击项目根目录的 `start.bat`（自动检查样本与 Eval 报告、拉起后端 `:8000` 与前端 `:5173`，并自动打开浏览器）：

```bat
start.bat
```

*(PowerShell 用户也可以使用 `.\start.ps1`。)*

### 方式二：Docker Compose 生产式启动

```bash
docker compose up --build -d
# 访问前端工作台：http://127.0.0.1:5173
```

### 方式三：手动启动

```powershell
# 1. 安装后端依赖、生成 10 份合成 PDF 单据并运行 Eval 评测
cd backend
uv sync --extra dev
uv run python scripts/generate_fixtures.py
uv run python evals/run_eval.py
uv run pytest -v

# 2. 启动后端 API (http://127.0.0.1:8000)
uv run uvicorn app.main:app --port 8000

# 3. 启动前端工作台 (http://127.0.0.1:5173)
cd ..\frontend
npm install
npm run dev
```

### 独立运行标准 MCP Server (stdio)

```powershell
cd backend
uv run python -m app.mcp_server
```
