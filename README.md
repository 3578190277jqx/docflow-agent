# DocFlow-Agent — 多模态单据解析与自动化审批工作流引擎

[![CI](https://github.com/3578190277jqx/docflow-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/3578190277jqx/docflow-agent/actions/workflows/ci.yml)

面向 **跨境电商供应链单据** 与 **制造业 IQC 来料质检** 双场景的 AI 应用工程系统：将非结构化 PDF/图像单据解析为带**归一化坐标框（Bounding Box）溯源**的结构化字段，结合**确定性业务规则校验**、**持久化人工审批（HITL + 乐观锁）**、**标准 MCP Server 工具接入**以及**量化 Eval Benchmark**，完整隔离模型不确定性与核心业务写操作。

## 技术栈（Tech Stack）

| 层级 | 技术选型 | 核心用途 |
| :--- | :--- | :--- |
| **后端与工作流** | `Python 3.11+` · `FastAPI` · `Uvicorn` · `Pydantic v2` | REST API、严格数据契约校验、异步上传与状态机编排 |
| **文档与离线 OCR 解析** | `PyMuPDF (pymupdf)` · `RapidOCR (PaddleOCR ONNX)` · `Pillow` · `ReportLab` | 电子 PDF 词块坐标（BBox）提取、纯图像/扫描件离线 OCR 识别与真实像素 BBox 生成、合成单据生成 |
| **视觉模型路由（VLM）** | `httpx` · `Ollama Vision API` (`qwen2.5vl`) · `OpenAI-Compatible VLM` | 低置信度字段 / 纯扫描件分层路由、JSON Schema 强约束、本地代理隔离（`trust_env=False`）与超时优雅降级 |
| **工具协议与外部集成** | `MCP v2 SDK (MCPServer)` | 标准 `stdio` MCP Server，封装 ERP/MES 查询与带 `idempotency_key` 的幂等回写工具 |
| **存储与事务一致性** | `SQLite (WAL 模式)` · `BEGIN IMMEDIATE` · 乐观锁 `version` | 持久化工作流断点恢复、审计轨迹原子落库、并发/过期页面审批防重 |
| **前端工作台** | `React 19` · `TypeScript` · `Vite` · `SVG BBox Overlay` · `Lucide` | 左右分栏审核台、字段/异常与原图坐标框双向联动高亮、字段人工修正、MCP 轨迹与 Eval 面板 |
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

1. **多模态坐标溯源（Visual BBox Grounding）**
   - 使用 PyMuPDF 提取 PDF 版面词块坐标并渲染高清页面图像，前端通过 SVG 覆盖层实现**右侧字段/异常告警与左侧原图坐标框双向联动高亮**。
   - 支持分层路由（Tiered Routing）：高置信度字段由确定性版面解析直接处理，仅低置信度/模糊字段路由至可选 VLM 复核，相比全页 VLM 显著降低 Token 成本。
2. **双场景确定性规则引擎（绝不让 LLM 做算术或直接放行）**
   - **跨境电商商业发票 / 装箱单**：自动校验 `数量 × 单价 = 总金额`、毛重 ≥ 净重、HS Code 格式，并通过 MCP 查询模拟 ERP 采购订单完成 SKU/数量/单价/币种四维对账。
   - **制造业 IQC 来料质检单**：通过 MCP 查询模拟 MES 物料主数据，自动校验关键实测尺寸公差范围 `[spec_min, spec_max]` 与抽检不良率 `AQL` 上限。
3. **持久化人工审批工作流（Durable HITL & 乐观锁防重）**
   - 所有异常或低置信度单据在 SQLite WAL + `BEGIN IMMEDIATE` 事务中持久化挂起（跨进程重启可恢复）。
   - 审核员可在前端修正提取字段并重新触发确定性校验；审批接口强制校验版本号 `version`，杜绝旧页面重复审批。
4. **标准 MCP Server 集成（FastMCP）**
   - 将 ERP 查单/回写（`erp_get_order`, `erp_sync_invoice`）与 MES 规格查询/异常派单（`mes_get_spec`, `mes_dispatch_iqc`）封装为标准 MCP 工具（支持独立 `stdio` 模式运行），所有外部写操作均带 `idempotency_key` 幂等保障与耗时追踪。
5. **量化 Eval Benchmark 闭环**
   - 内置 10 份由 ReportLab 合成的双场景真实排版 PDF（含正常单、算术错单、毛净重倒挂、ERP 数量差异、模糊扫描、尺寸超差、AQL 超标、未登记料号），一键输出字段准确率、异常拦截召回率、误报率、P95 延迟与 Token 节省对比报告（见 `docs/EVAL_REPORT.md`）。

## 快速启动

### 方式一：Windows 一键启动

```powershell
.\start.ps1
```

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
