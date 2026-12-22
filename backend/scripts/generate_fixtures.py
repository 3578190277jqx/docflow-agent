"""Generate realistic synthetic PDF documents for Cross-Border & Manufacturing scenarios."""

from __future__ import annotations

import json
from pathlib import Path

import pymupdf as fitz
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"

FIXTURE_SPECS = [
    # --- Cross-Border Commercial Invoices ---
    {
        "id": "cb_inv_clean_01",
        "title": "CB-01 Clean Commercial Invoice",
        "doc_type": "crossborder_invoice",
        "filename": "cb_inv_clean_01.pdf",
        "expected_decision": "auto_dispatch",
        "expected_anomaly": False,
        "description": "Valid invoice matching ERP PO-2026-8801; auto-dispatches via MCP.",
        "fields": {
            "invoice_no": "INV-2026-9001",
            "po_number": "PO-2026-8801",
            "supplier": "Shenzhen NovaTech Co., Ltd.",
            "currency": "USD",
            "hs_code": "85183000",
            "sku": "SKU-BT-400",
            "quantity": "500",
            "unit_price": "18.50",
            "total_amount": "9250.00",
            "gross_weight": "148.5",
            "net_weight": "132.0",
            "incoterms": "FOB Shenzhen",
        },
    },
    {
        "id": "cb_inv_math_err_02",
        "title": "CB-02 Arithmetic Total Mismatch",
        "doc_type": "crossborder_invoice",
        "filename": "cb_inv_math_err_02.pdf",
        "expected_decision": "awaiting_approval",
        "expected_anomaly": True,
        "description": "Invoice total shows 3900.00 instead of 300 x 12.00 = 3600.00.",
        "fields": {
            "invoice_no": "INV-2026-9002",
            "po_number": "PO-2026-8802",
            "supplier": "Ningbo Apex Homeware Ltd.",
            "currency": "USD",
            "hs_code": "39241000",
            "sku": "SKU-HM-210",
            "quantity": "300",
            "unit_price": "12.00",
            "total_amount": "3900.00",
            "gross_weight": "210.0",
            "net_weight": "195.0",
            "incoterms": "CIF Los Angeles",
        },
    },
    {
        "id": "cb_inv_weight_inv_03",
        "title": "CB-03 Gross/Net Weight Inversion",
        "doc_type": "crossborder_invoice",
        "filename": "cb_inv_weight_inv_03.pdf",
        "expected_decision": "awaiting_approval",
        "expected_anomaly": True,
        "description": "Customs packing weight invalid (Gross 88.0kg < Net 95.5kg).",
        "fields": {
            "invoice_no": "INV-2026-9003",
            "po_number": "PO-2026-8803",
            "supplier": "Guangzhou AeroPack Logistics",
            "currency": "EUR",
            "hs_code": "42029200",
            "sku": "SKU-PK-905",
            "quantity": "200",
            "unit_price": "24.00",
            "total_amount": "4800.00",
            "gross_weight": "88.0",
            "net_weight": "95.5",
            "incoterms": "DDP Hamburg",
        },
    },
    {
        "id": "cb_inv_qty_mismatch_04",
        "title": "CB-04 ERP PO Quantity Mismatch",
        "doc_type": "crossborder_invoice",
        "filename": "cb_inv_qty_mismatch_04.pdf",
        "expected_decision": "awaiting_approval",
        "expected_anomaly": True,
        "description": "Supplier invoiced 450 pcs while ERP PO-2026-8804 expects 400 pcs.",
        "fields": {
            "invoice_no": "INV-2026-9004",
            "po_number": "PO-2026-8804",
            "supplier": "Shenzhen NovaTech Co., Ltd.",
            "currency": "USD",
            "hs_code": "85183000",
            "sku": "SKU-BT-402",
            "quantity": "450",
            "unit_price": "15.00",
            "total_amount": "6750.00",
            "gross_weight": "130.0",
            "net_weight": "118.0",
            "incoterms": "FOB Shenzhen",
        },
    },
    {
        "id": "cb_inv_blur_conf_05",
        "title": "CB-05 Low-Confidence Scan (VLM Route)",
        "doc_type": "crossborder_invoice",
        "filename": "cb_inv_blur_conf_05.pdf",
        "expected_decision": "awaiting_approval",
        "expected_anomaly": True,
        "description": "Blurry HS Code triggers tiered VLM routing and HITL confirmation.",
        "fields": {
            "invoice_no": "INV-2026-9005",
            "po_number": "PO-2026-8805",
            "supplier": "Hangzhou SilkRoad Apparel",
            "currency": "USD",
            "hs_code": "62044300 [BLUR]",
            "sku": "SKU-AP-118",
            "quantity": "250",
            "unit_price": "22.00",
            "total_amount": "5500.00",
            "gross_weight": "96.0",
            "net_weight": "89.0",
            "incoterms": "FOB Ningbo",
        },
        "ground_truth_overrides": {"hs_code": "62044300"},
    },
    # --- Manufacturing IQC Inspection Reports ---
    {
        "id": "mfg_iqc_clean_01",
        "title": "MFG-01 Clean IQC Shaft Report",
        "doc_type": "manufacturing_iqc",
        "filename": "mfg_iqc_clean_01.pdf",
        "expected_decision": "auto_dispatch",
        "expected_anomaly": False,
        "description": "Drive shaft 12.01mm within [11.95, 12.05] & AQL ok; auto-releases lot.",
        "fields": {
            "report_no": "IQC-2026-501",
            "lot_no": "LOT-202612-A01",
            "part_no": "PN-SHAFT-12MM",
            "supplier": "Suzhou Precision Metal Co.",
            "sample_size": "100",
            "defect_qty": "1",
            "measured_value": "12.01",
            "spec_range": "11.95 - 12.05 mm",
            "inspector": "L. Chen (QA-04)",
        },
    },
    {
        "id": "mfg_iqc_tolerance_02",
        "title": "MFG-02 Dimension Out of Tolerance",
        "doc_type": "manufacturing_iqc",
        "filename": "mfg_iqc_tolerance_02.pdf",
        "expected_decision": "awaiting_approval",
        "expected_anomaly": True,
        "description": "Gear outer diameter 45.28mm exceeds MES upper spec 45.10mm.",
        "fields": {
            "report_no": "IQC-2026-502",
            "lot_no": "LOT-202612-B09",
            "part_no": "PN-GEAR-45T",
            "supplier": "Wuxi Mechatronics Ltd.",
            "sample_size": "80",
            "defect_qty": "1",
            "measured_value": "45.28",
            "spec_range": "44.90 - 45.10 mm",
            "inspector": "W. Zhang (QA-02)",
        },
    },
    {
        "id": "mfg_iqc_aql_fail_03",
        "title": "MFG-03 AQL Defect Rate Exceeded",
        "doc_type": "manufacturing_iqc",
        "filename": "mfg_iqc_aql_fail_03.pdf",
        "expected_decision": "awaiting_approval",
        "expected_anomaly": True,
        "description": "Housing defect rate 6.0% (6/100) exceeds MES AQL limit of 2.5%.",
        "fields": {
            "report_no": "IQC-2026-503",
            "lot_no": "LOT-202612-C14",
            "part_no": "PN-HOUSING-AL",
            "supplier": "Dongguan DieCast Works",
            "sample_size": "100",
            "defect_qty": "6",
            "measured_value": "80.12",
            "spec_range": "80.00 - 80.20 mm",
            "inspector": "H. Liu (QA-07)",
        },
    },
    {
        "id": "mfg_iqc_unknown_part_04",
        "title": "MFG-04 Unregistered MES Part No.",
        "doc_type": "manufacturing_iqc",
        "filename": "mfg_iqc_unknown_part_04.pdf",
        "expected_decision": "awaiting_approval",
        "expected_anomaly": True,
        "description": "Part PN-MOTOR-999 not found in MES BOM master table.",
        "fields": {
            "report_no": "IQC-2026-504",
            "lot_no": "LOT-202612-D03",
            "part_no": "PN-MOTOR-999",
            "supplier": "Changzhou Motion Co.",
            "sample_size": "50",
            "defect_qty": "0",
            "measured_value": "25.00",
            "spec_range": "24.90 - 25.10 mm",
            "inspector": "L. Chen (QA-04)",
        },
    },
    {
        "id": "mfg_iqc_clean_05",
        "title": "MFG-05 Clean PCB Rev2 IQC",
        "doc_type": "manufacturing_iqc",
        "filename": "mfg_iqc_clean_05.pdf",
        "expected_decision": "auto_dispatch",
        "expected_anomaly": False,
        "description": "Servo Controller PCB thickness 1.60mm & 0 defects; auto-releases lot.",
        "fields": {
            "report_no": "IQC-2026-505",
            "lot_no": "LOT-202612-E22",
            "part_no": "PN-PCB-CTRL2",
            "supplier": "Kunshan Circuit Tech",
            "sample_size": "100",
            "defect_qty": "0",
            "measured_value": "1.60",
            "spec_range": "1.55 - 1.65 mm",
            "inspector": "M. Sun (QA-01)",
        },
    },
]


def _render_invoice_pdf(path: Path, f: dict[str, str]) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    w, h = A4

    # Header bar
    c.setFillColor(colors.HexColor("#0f4c81"))
    c.rect(0, h - 78, w, 78, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(42, h - 42, "COMMERCIAL INVOICE & PACKING LIST")
    c.setFont("Helvetica", 10)
    c.drawString(42, h - 60, "Cross-Border Trade Fulfillment Document (Synthetic Fixture)")

    # Metadata block
    c.setFillColor(colors.HexColor("#111827"))
    y = h - 115
    rows = [
        ("Invoice No.:", f["invoice_no"]),
        ("PO Number:", f["po_number"]),
        ("Supplier:", f["supplier"]),
        ("Currency:", f["currency"]),
        ("Incoterms:", f["incoterms"]),
        ("HS Code:", f["hs_code"]),
    ]
    for label, val in rows:
        c.setFont("Helvetica-Bold", 11)
        c.drawString(42, y, f"{label} {val}")
        y -= 24

    # Divider
    y -= 10
    c.setStrokeColor(colors.HexColor("#cbd5e1"))
    c.line(42, y, w - 42, y)
    y -= 28

    c.setFont("Helvetica-Bold", 12)
    c.drawString(42, y, "Line Item & Customs Weight Summary")
    y -= 26

    item_rows = [
        ("SKU:", f["sku"]),
        ("Quantity:", f["quantity"]),
        ("Unit Price:", f["unit_price"]),
        ("Total Amount:", f["total_amount"]),
        ("Gross Weight (kg):", f["gross_weight"]),
        ("Net Weight (kg):", f["net_weight"]),
    ]
    for label, val in item_rows:
        c.setFont("Helvetica", 11)
        c.drawString(42, y, f"{label} {val}")
        y -= 24

    c.setFont("Helvetica-Oblique", 9)
    c.setFillColor(colors.HexColor("#64748b"))
    c.drawString(42, 48, "Generated by DocFlow-Agent synthetic benchmark suite.")
    c.save()


def _render_iqc_pdf(path: Path, f: dict[str, str]) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    w, h = A4

    c.setFillColor(colors.HexColor("#1e293b"))
    c.rect(0, h - 78, w, 78, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(42, h - 42, "INCOMING QUALITY CONTROL (IQC) REPORT")
    c.setFont("Helvetica", 10)
    c.drawString(42, h - 60, "Manufacturing Receiving & Tolerance Verification (Synthetic Fixture)")

    c.setFillColor(colors.HexColor("#111827"))
    y = h - 118
    rows = [
        ("Report No.:", f["report_no"]),
        ("Lot No.:", f["lot_no"]),
        ("Part No.:", f["part_no"]),
        ("Supplier:", f["supplier"]),
    ]
    for label, val in rows:
        c.setFont("Helvetica-Bold", 11)
        c.drawString(42, y, f"{label} {val}")
        y -= 26

    y -= 10
    c.setStrokeColor(colors.HexColor("#cbd5e1"))
    c.line(42, y, w - 42, y)
    y -= 28

    c.setFont("Helvetica-Bold", 12)
    c.drawString(42, y, "Sampling & Dimensional Inspection")
    y -= 26

    qa_rows = [
        ("Sample Size:", f["sample_size"]),
        ("Defect Qty:", f["defect_qty"]),
        ("Measured Value (mm):", f["measured_value"]),
        ("Spec Range:", f["spec_range"]),
        ("Inspector:", f["inspector"]),
    ]
    for label, val in qa_rows:
        c.setFont("Helvetica", 11)
        c.drawString(42, y, f"{label} {val}")
        y -= 26

    c.setFont("Helvetica-Oblique", 9)
    c.setFillColor(colors.HexColor("#64748b"))
    c.drawString(42, 48, "Generated by DocFlow-Agent synthetic benchmark suite.")
    c.save()


def generate_all() -> None:
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    manifest = []
    for spec in FIXTURE_SPECS:
        out_path = FIXTURES_DIR / spec["filename"]
        if spec["doc_type"] == "crossborder_invoice":
            _render_invoice_pdf(out_path, spec["fields"])
        else:
            _render_iqc_pdf(out_path, spec["fields"])

        gt = dict(spec["fields"])
        gt.update(spec.get("ground_truth_overrides", {}))
        manifest.append(
            {
                "id": spec["id"],
                "title": spec["title"],
                "doc_type": spec["doc_type"],
                "filename": spec["filename"],
                "expected_decision": spec["expected_decision"],
                "expected_anomaly": spec["expected_anomaly"],
                "description": spec["description"],
                "ground_truth": gt,
            }
        )

    # Generate 2 rasterized pure-PNG scanned documents (no PDF text layer) for real RapidOCR demo & eval
    scan_pairs = [
        (
            "cb_inv_clean_01",
            "cb_inv_scan_ocr_06",
            "CB-06 Scanned PNG Invoice (RapidOCR)",
            "cb_inv_scan_ocr_06.png",
            "Pure raster PNG scan (no text layer); parsed offline via RapidOCR ONNX + BBox.",
        ),
        (
            "mfg_iqc_tolerance_02",
            "mfg_iqc_scan_ocr_06",
            "MFG-06 Scanned PNG IQC Out-of-Spec (RapidOCR)",
            "mfg_iqc_scan_ocr_06.png",
            "Pure raster PNG scan with 45.28mm out-of-tolerance defect caught via RapidOCR.",
        ),
    ]
    by_id = {m["id"]: m for m in manifest}
    for src_id, new_id, title, png_name, desc in scan_pairs:
        src = by_id[src_id]
        doc = fitz.open(str(FIXTURES_DIR / src["filename"]))
        try:
            pix = doc[0].get_pixmap(matrix=fitz.Matrix(2.0, 2.0), alpha=False)
            (FIXTURES_DIR / png_name).write_bytes(pix.tobytes("png"))
        finally:
            doc.close()
        manifest.append(
            {
                "id": new_id,
                "title": title,
                "doc_type": src["doc_type"],
                "filename": png_name,
                "expected_decision": src["expected_decision"],
                "expected_anomaly": src["expected_anomaly"],
                "description": desc,
                "ground_truth": src["ground_truth"],
            }
        )

    (FIXTURES_DIR / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"Generated {len(manifest)} fixtures (10 PDFs + 2 scanned PNGs) in {FIXTURES_DIR}")


if __name__ == "__main__":
    generate_all()
