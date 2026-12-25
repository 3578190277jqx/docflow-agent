# DocFlow-Agent Evaluation Benchmark Report

| Metric | Value |
| :--- | :--- |
| Synthetic documents | 14 (12 PDF, 2 PNG) |
| Scenarios | 7 crossborder_invoice, 7 manufacturing_iqc |
| HITL decisions | TP 10, FP 0, FN 0, TN 4 |
| Field Exact Match | **99.32%** (146/147) |
| Anomaly Recall (HITL Interception) | **100.0%** |
| False Positive Rate | **0.0%** |
| P95 End-to-End Latency | **2935.35 ms** |
| Estimated avg tokens vs assumed baseline | **12.9** vs 2400 (**99.5% estimated difference**) |

Synthetic fixtures only. Token counts are estimates, not measured costs. Latency varies by machine.

## Per-Document Breakdown

| Fixture | Scenario | Field Acc | Expected -> Detected | Triggered Rules | Mismatched fields | Latency |
| :--- | :--- | :---: | :---: | :--- | :--- | ---: |
| `cb_inv_clean_01` | `crossborder_invoice` | 100% | Clean -> **Auto** | `—` | — | 48.69 ms |
| `cb_inv_math_err_02` | `crossborder_invoice` | 100% | Anomaly -> **HITL** | `ARITHMETIC_MISMATCH` | — | 20.4 ms |
| `cb_inv_weight_inv_03` | `crossborder_invoice` | 100% | Anomaly -> **HITL** | `WEIGHT_INVERSION` | — | 19.84 ms |
| `cb_inv_qty_mismatch_04` | `crossborder_invoice` | 100% | Anomaly -> **HITL** | `ERP_QTY_MISMATCH` | — | 18.18 ms |
| `cb_inv_blur_conf_05` | `crossborder_invoice` | 100% | Anomaly -> **HITL** | `LOW_CONFIDENCE` | — | 18.7 ms |
| `mfg_iqc_clean_01` | `manufacturing_iqc` | 100% | Clean -> **Auto** | `—` | — | 18.66 ms |
| `mfg_iqc_tolerance_02` | `manufacturing_iqc` | 100% | Anomaly -> **HITL** | `TOLERANCE_OUT_OF_SPEC` | — | 17.77 ms |
| `mfg_iqc_aql_fail_03` | `manufacturing_iqc` | 100% | Anomaly -> **HITL** | `AQL_EXCEEDED` | — | 18.07 ms |
| `mfg_iqc_unknown_part_04` | `manufacturing_iqc` | 100% | Anomaly -> **HITL** | `MES_SPEC_NOT_FOUND` | — | 18.81 ms |
| `mfg_iqc_clean_05` | `manufacturing_iqc` | 100% | Clean -> **Auto** | `—` | — | 19.37 ms |
| `cb_inv_multiline_07` | `crossborder_invoice` | 100% | Anomaly -> **HITL** | `LINE_ARITHMETIC_MISMATCH, LINE_SUM_MISMATCH` | — | 19.53 ms |
| `mfg_iqc_multiline_07` | `manufacturing_iqc` | 100% | Anomaly -> **HITL** | `CHECKPOINT_OUT_OF_SPEC` | — | 18.85 ms |
| `cb_inv_scan_ocr_06` | `crossborder_invoice` | 92% | Clean -> **Auto** | `—` | incoterms | 2935.35 ms |
| `mfg_iqc_scan_ocr_06` | `manufacturing_iqc` | 100% | Anomaly -> **HITL** | `TOLERANCE_OUT_OF_SPEC` | — | 1890.44 ms |
