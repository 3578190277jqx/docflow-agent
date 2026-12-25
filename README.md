# DocFlow-Agent · 跨境发票审核与来料质检

[![CI](https://github.com/3578190277jqx/docflow-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/3578190277jqx/docflow-agent/actions/workflows/ci.yml)
[复现评测](#复现评测) · [启动工作台](#启动工作台) · [逐单结果](docs/EVAL_REPORT.md) · [高清演示](docs/demo/walkthrough.mp4)

**300 件 × 12 美元，发票却写了 3,900 美元。** 这个项目把字段提取和金额校验分开。系统在 PDF 上标出原文，核对采购单，拦住有差异的发票。审核人修正为 3,600 美元后，系统重新核验并回写模拟 ERP。

![16 秒流程示意，核对发票金额并完成人工复核](docs/demo/walkthrough.gif)

动画使用合成数据，界面为流程示意。可以打开[这张发票](backend/fixtures/cb_inv_math_err_02.pdf)，或运行[从拦截到修正的测试](backend/tests/test_docflow.py)。

## 复现评测

使用 Python 3.12 和 uv，首次安装需要联网。仓库自带样本和标注。默认关闭视觉模型，无需 API Key、外部数据库或 ERP 账号。以下命令在同一个终端依次执行。

```bash
git clone https://github.com/3578190277jqx/docflow-agent.git
cd docflow-agent/backend
uv sync --python 3.12 --locked --extra dev
uv run --no-sync python -X utf8 evals/run_eval.py --check --output-dir .eval
uv run --no-sync python -X utf8 -m pytest -q
```

打开 `backend/.eval/EVAL_REPORT.md` 或 `backend/.eval/eval_report.json`。脚本会新建临时 SQLite 库。`--check` 遇到漏拦或误拦时返回非零退出码，字段不一致单列展示。省略 `--output-dir` 会更新仓库中的报告。

| 测什么 | 这批样本的结果 | 如何计数 |
| --- | --- | --- |
| 字段匹配 | 146 / 147，99.32% | 按[标注清单](backend/fixtures/manifest.json)逐字段去掉首尾空白后比较字符串 |
| 异常拦截 | 10 / 10 | 应拦截且实际进入 `awaiting_approval` |
| 正常放行 | 4 / 4 | 应放行且实际进入 `dispatched` |

14 份合成单据包括 7 份发票和 7 份质检单，文件为 12 份 PDF 和 2 张 PNG。[扫描发票](backend/fixtures/cb_inv_scan_ocr_06.png)的 `incoterms` 没有精确匹配，仍通过业务规则。**审核路由正确不代表所有字段正确**。这些数字只描述该样本集。报告中的 Token 差值按每页 2,400 Token 的假设估算，未测真实账单。耗时随设备和 OCR 冷启动变化。

只想看金额差异处理，可在 `backend` 运行下面这条测试。它会验证异常码、人工修正、版本更新和模拟回写。

```bash
uv run --no-sync python -m pytest -q tests/test_docflow.py -k arithmetic_mismatch
```

## 启动工作台

先按上面步骤安装依赖。在 `backend` 启动 API，保留终端。

```bash
uv run --no-sync uvicorn app.main:app --host 127.0.0.1 --port 8000
```

另开终端，从仓库根目录启动前端。使用 Node.js 22 和 npm。

```bash
cd frontend
npm ci
npm run dev -- --host 127.0.0.1 --strictPort
```

打开 [工作台](http://127.0.0.1:5173) 或 [API 文档](http://127.0.0.1:8000/docs)。上传 `backend/fixtures/cb_inv_math_err_02.pdf`，观察 `ARITHMETIC_MISMATCH`。也可直接在 API 文档调用 `POST /api/fixtures/cb_inv_math_err_02/ingest`。健康检查 `GET /health` 应返回 `status=ok`。前端构建用 `npm run build`。

两个演示项目均默认使用 8000 和 5173。端口被占用时先检查自己的终端，切换项目前用 Ctrl+C 停止对应服务。

## 代码导览

1. [解析](backend/app/parser.py)与 [OCR](backend/app/ocr.py)保留文本和坐标。电子 PDF 用 PyMuPDF，图片用 RapidOCR。可选视觉模型的回填分数是固定值，尚未用真实业务数据校准。
2. [LangGraph 工作流](backend/app/graph.py)串起解析、查单、[规则校验](backend/app/rules.py)和人工复核。模拟 ERP / MES 由 [MCP 工具](backend/app/mcp_server.py)提供，独立 stdio 服务可用 `uv run --no-sync python -m app.mcp_server` 启动。
3. [审批](backend/app/workflow.py)与 [SQLite 存储](backend/app/db.py)通过版本条件更新防止旧页面覆盖新决定。模拟回写和本地提交不在同一事务内。接入真实 ERP 前还需处理外部写入与本地提交之间的故障恢复。

## 依赖版本

[后端锁文件](backend/uv.lock)固定 FastAPI 0.168.4、LangGraph 1.3.6、MCP 2.4.0、PyMuPDF 2.3、RapidOCR ONNX Runtime 1.4.4。[前端锁文件](frontend/package-lock.json)固定 React 19.3.1、TypeScript 5.9.3、Vite 6.4.6。CI 使用 Python 3.12 和 Node.js 22。
