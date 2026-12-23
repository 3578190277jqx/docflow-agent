# DocFlow-Agent Evaluation Benchmark Report

| Metric | Value |
| :--- | :--- |
| Total Synthetic PDFs | 14 (5 Cross-Border + 5 Manufacturing IQC) |
| Field Exact Match | **99.3%** |
| Anomaly Recall (HITL Interception) | **100.0%** |
| False Positive Rate | **0.0%** |
| P95 End-to-End Latency | **3190.41 ms** |
| Tiered Routing Avg Tokens vs Full-Page VLM | **12.9** vs 2400 (**99.5% saved**) |

## Per-Document Breakdown

| Fixture | Scenario | Field Acc | Expected -> Detected | Triggered Rules | Latency |
| :--- | :--- | :---: | :---: | :--- | ---: |
| `cb_inv_clean_01` | `crossborder_invoice` | 100% | Clean -> **Auto** | `—` | 55.13 ms |
| `cb_inv_math_err_02` | `crossborder_invoice` | 100% | Anomaly -> **HITL** | `ARITHMETIC_MISMATCH` | 13.55 ms |
| `cb_inv_weight_inv_03` | `crossborder_invoice` | 100% | Anomaly -> **HITL** | `WEIGHT_INVERSION` | 12.9 ms |
| `cb_inv_qty_mismatch_04` | `crossborder_invoice` | 100% | Anomaly -> **HITL** | `ERP_QTY_MISMATCH` | 12.45 ms |
| `cb_inv_blur_conf_05` | `crossborder_invoice` | 100% | Anomaly -> **HITL** | `LOW_CONFIDENCE` | 12.09 ms |
| `mfg_iqc_clean_01` | `manufacturing_iqc` | 100% | Clean -> **Auto** | `—` | 26.23 ms |
| `mfg_iqc_tolerance_02` | `manufacturing_iqc` | 100% | Anomaly -> **HITL** | `TOLERANCE_OUT_OF_SPEC` | 13.46 ms |
| `mfg_iqc_aql_fail_03` | `manufacturing_iqc` | 100% | Anomaly -> **HITL** | `AQL_EXCEEDED` | 13.88 ms |
| `mfg_iqc_unknown_part_04` | `manufacturing_iqc` | 100% | Anomaly -> **HITL** | `MES_SPEC_NOT_FOUND` | 12.74 ms |
| `mfg_iqc_clean_05` | `manufacturing_iqc` | 100% | Clean -> **Auto** | `—` | 17.05 ms |
| `cb_inv_multiline_07` | `crossborder_invoice` | 100% | Anomaly -> **HITL** | `LINE_ARITHMETIC_MISMATCH, LINE_SUM_MISMATCH` | 12.52 ms |
| `mfg_iqc_multiline_07` | `manufacturing_iqc` | 100% | Anomaly -> **HITL** | `CHECKPOINT_OUT_OF_SPEC` | 13.3 ms |
| `cb_inv_scan_ocr_06` | `crossborder_invoice` | 92% | Clean -> **Auto** | `—` | 3190.41 ms |
| `mfg_iqc_scan_ocr_06` | `manufacturing_iqc` | 100% | Anomaly -> **HITL** | `TOLERANCE_OUT_OF_SPEC` | 2151.14 ms |
