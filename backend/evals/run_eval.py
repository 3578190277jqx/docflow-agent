"""End-to-end Eval Benchmark for DocFlow-Agent.

Measures:
- Field Exact Match accuracy against ground truth
- Anomaly Recall & False Positive Rate
- P95 Parse + Validation latency
- Token cost savings of tiered layout+VLM routing vs full-page VLM baseline
"""

from __future__ import annotations

import json
import math
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import Database
from app.models import DocumentType, WorkflowStatus
from app.workflow import DocFlowEngine

BASE_DIR = Path(__file__).resolve().parent.parent
FIXTURES_DIR = BASE_DIR / "fixtures"
REPORT_JSON = BASE_DIR / "data" / "eval_report.json"
REPORT_MD = BASE_DIR.parent / "docs" / "EVAL_REPORT.md"
FULL_VLM_BASELINE_TOKENS = 2400


def run_benchmark() -> dict:
    manifest = json.loads((FIXTURES_DIR / "manifest.json").read_text(encoding="utf-8"))
    cases = []
    total_fields = 0
    matched_fields = 0
    tp = fp = fn = tn = 0
    latencies: list[float] = []
    token_counts: list[int] = []

    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "eval.sqlite3")
        engine = DocFlowEngine(db)

        for item in manifest:
            pdf_path = FIXTURES_DIR / item["filename"]
            t0 = time.perf_counter()
            run = engine.ingest_and_process(
                pdf_path=pdf_path,
                filename=item["filename"],
                doc_type_hint=DocumentType(item["doc_type"]),
                auto_dispatch_clean=True,
            )
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            latencies.append(elapsed_ms)
            token_counts.append(run.parse_meta.estimated_tokens)

            gt: dict[str, str] = item["ground_truth"]
            extracted = {f.key: f.value for f in run.fields}
            case_matches = sum(1 for k, v in gt.items() if extracted.get(k, "").strip() == v.strip())
            total_fields += len(gt)
            matched_fields += case_matches

            expected_anomaly = bool(item["expected_anomaly"])
            detected_anomaly = run.status == WorkflowStatus.AWAITING_APPROVAL
            if expected_anomaly and detected_anomaly:
                tp += 1
            elif not expected_anomaly and detected_anomaly:
                fp += 1
            elif expected_anomaly and not detected_anomaly:
                fn += 1
            else:
                tn += 1

            cases.append(
                {
                    "id": item["id"],
                    "doc_type": item["doc_type"],
                    "field_accuracy": round(case_matches / len(gt), 4),
                    "expected_anomaly": expected_anomaly,
                    "detected_anomaly": detected_anomaly,
                    "issue_codes": [i.code for i in run.issues],
                    "latency_ms": elapsed_ms,
                    "estimated_tokens": run.parse_meta.estimated_tokens,
                }
            )

    latencies_sorted = sorted(latencies)
    p95_idx = max(0, math.ceil(0.95 * len(latencies_sorted)) - 1)
    p95_latency = latencies_sorted[p95_idx] if latencies_sorted else 0.0
    avg_tokens = round(sum(token_counts) / max(1, len(token_counts)), 1)
    savings_pct = round((1.0 - avg_tokens / FULL_VLM_BASELINE_TOKENS) * 100, 1)

    report = {
        "total_documents": len(cases),
        "field_exact_match": round(matched_fields / max(1, total_fields), 4),
        "anomaly_recall": round(tp / max(1, tp + fn), 4),
        "false_positive_rate": round(fp / max(1, fp + tn), 4),
        "p95_latency_ms": p95_latency,
        "tiered_avg_tokens": avg_tokens,
        "full_vlm_baseline_tokens": FULL_VLM_BASELINE_TOKENS,
        "token_savings_pct": savings_pct,
        "confusion_matrix": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        "cases": cases,
    }

    REPORT_JSON.parent.mkdir(parents=True, exist_ok=True)
    REPORT_JSON.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    REPORT_MD.parent.mkdir(parents=True, exist_ok=True)
    md_lines = [
        "# DocFlow-Agent Evaluation Benchmark Report",
        "",
        "| Metric | Value |",
        "| :--- | :--- |",
        f"| Total Synthetic PDFs | {report['total_documents']} (5 Cross-Border + 5 Manufacturing IQC) |",
        f"| Field Exact Match | **{report['field_exact_match'] * 100:.1f}%** |",
        f"| Anomaly Recall (HITL Interception) | **{report['anomaly_recall'] * 100:.1f}%** |",
        f"| False Positive Rate | **{report['false_positive_rate'] * 100:.1f}%** |",
        f"| P95 End-to-End Latency | **{report['p95_latency_ms']} ms** |",
        f"| Tiered Routing Avg Tokens vs Full-Page VLM | **{report['tiered_avg_tokens']}** vs {FULL_VLM_BASELINE_TOKENS} (**{report['token_savings_pct']}% saved**) |",
        "",
        "## Per-Document Breakdown",
        "",
        "| Fixture | Scenario | Field Acc | Expected -> Detected | Triggered Rules | Latency |",
        "| :--- | :--- | :---: | :---: | :--- | ---: |",
    ]
    for c in cases:
        exp_str = "Anomaly" if c["expected_anomaly"] else "Clean"
        det_str = "HITL" if c["detected_anomaly"] else "Auto"
        rules = ", ".join(c["issue_codes"]) or "—"
        md_lines.append(
            f"| `{c['id']}` | `{c['doc_type']}` | {c['field_accuracy']*100:.0f}% | {exp_str} -> **{det_str}** | `{rules}` | {c['latency_ms']} ms |"
        )
    REPORT_MD.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}, indent=2))
    return report


if __name__ == "__main__":
    run_benchmark()
