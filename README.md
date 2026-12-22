# DocFlow-Agent — 多模态单据解析与自动化审批工作流引擎

面向 **跨境电商供应链单据** 与 **制造业 IQC 来料质检** 双场景的 AI 应用工程系统：将非结构化 PDF 单据解析为带**归一化坐标框（Bounding Box）溯源**的结构化字段，结合**确定性业务规则校验**、**持久化人工审批（HITL + 乐观锁）**、**标准 MCP Server 工具接入**以及**量化 Eval Benchmark**，完整隔离模型不确定性与核心业务写操作。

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

### 方式二：手动启动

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
