# DocFlow-Agent Evaluation Benchmark Report

| Metric | Value |
| :--- | :--- |
| Total Synthetic PDFs | 12 (5 Cross-Border + 5 Manufacturing IQC) |
| Field Exact Match | **100.0%** |
| Anomaly Recall (HITL Interception) | **100.0%** |
| False Positive Rate | **0.0%** |
| P95 End-to-End Latency | **1983.79 ms** |
| Tiered Routing Avg Tokens vs Full-Page VLM | **15.0** vs 2400 (**99.4% saved**) |

## Per-Document Breakdown

| Fixture | Scenario | Field Acc | Expected -> Detected | Triggered Rules | Latency |
| :--- | :--- | :---: | :---: | :--- | ---: |
| `cb_inv_clean_01` | `crossborder_invoice` | 100% | Clean -> **Auto** | `—` | 17.93 ms |
| `cb_inv_math_err_02` | `crossborder_invoice` | 100% | Anomaly -> **HITL** | `ARITHMETIC_MISMATCH` | 10.57 ms |
| `cb_inv_weight_inv_03` | `crossborder_invoice` | 100% | Anomaly -> **HITL** | `WEIGHT_INVERSION` | 10.16 ms |
| `cb_inv_qty_mismatch_04` | `crossborder_invoice` | 100% | Anomaly -> **HITL** | `ERP_QTY_MISMATCH` | 10.1 ms |
| `cb_inv_blur_conf_05` | `crossborder_invoice` | 100% | Anomaly -> **HITL** | `LOW_CONFIDENCE` | 10.72 ms |
| `mfg_iqc_clean_01` | `manufacturing_iqc` | 100% | Clean -> **Auto** | `—` | 13.96 ms |
| `mfg_iqc_tolerance_02` | `manufacturing_iqc` | 100% | Anomaly -> **HITL** | `TOLERANCE_OUT_OF_SPEC` | 9.36 ms |
| `mfg_iqc_aql_fail_03` | `manufacturing_iqc` | 100% | Anomaly -> **HITL** | `AQL_EXCEEDED` | 8.98 ms |
| `mfg_iqc_unknown_part_04` | `manufacturing_iqc` | 100% | Anomaly -> **HITL** | `MES_SPEC_NOT_FOUND` | 9.97 ms |
| `mfg_iqc_clean_05` | `manufacturing_iqc` | 100% | Clean -> **Auto** | `—` | 14.02 ms |
| `cb_inv_scan_ocr_06` | `crossborder_invoice` | 100% | Clean -> **Auto** | `—` | 1983.79 ms |
| `mfg_iqc_scan_ocr_06` | `manufacturing_iqc` | 100% | Anomaly -> **HITL** | `TOLERANCE_OUT_OF_SPEC` | 1349.31 ms |
