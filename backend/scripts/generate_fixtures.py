"""Generate realistic synthetic PDF & scanned PNG documents for Cross-Border & Manufacturing scenarios.

Includes structured bordered tables, vector stamps/seals, 1D barcodes, and subtle scanned paper texture.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import numpy as np
import pymupdf as fitz
from PIL import Image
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
    # --- Multi-Line Table Fixtures ---
    {
        "id": "cb_inv_multiline_07",
        "title": "CB-07 Multi-SKU Invoice (Line 2 Error)",
        "doc_type": "crossborder_invoice",
        "filename": "cb_inv_multiline_07.pdf",
        "expected_decision": "awaiting_approval",
        "expected_anomaly": True,
        "description": "3-SKU invoice where Line 2 calculates 100 x 12.00 = 1200.00 but states 1350.00.",
        "fields": {
            "invoice_no": "INV-2026-9007",
            "po_number": "PO-2026-8807",
            "supplier": "Shenzhen GlobalLink Supply",
            "currency": "USD",
            "hs_code": "85183000",
            "sku": "MULTI-SKU",
            "quantity": "350",
            "unit_price": "0.00",
            "total_amount": "6250.00",
            "gross_weight": "165.0",
            "net_weight": "149.0",
            "incoterms": "FOB Shenzhen",
        },
        "line_rows": [
            "ITEM-1 | SKU-BT-400 | 200 | 18.50 | 3700.00",
            "ITEM-2 | SKU-HM-210 | 100 | 12.00 | 1350.00",
            "ITEM-3 | SKU-PK-905 | 50 | 24.00 | 1200.00",
        ],
    },
    {
        "id": "mfg_iqc_multiline_07",
        "title": "MFG-07 Multi-Checkpoint IQC (CHK-2 Fail)",
        "doc_type": "manufacturing_iqc",
        "filename": "mfg_iqc_multiline_07.pdf",
        "expected_decision": "awaiting_approval",
        "expected_anomaly": True,
        "description": "3-checkpoint IQC sheet where Bore Depth CHK-2 (25.24mm) exceeds [24.90, 25.10].",
        "fields": {
            "report_no": "IQC-2026-507",
            "lot_no": "LOT-202612-M07",
            "part_no": "PN-SHAFT-12MM",
            "supplier": "Suzhou Precision Metal Co.",
            "sample_size": "100",
            "defect_qty": "1",
            "measured_value": "12.01",
            "spec_range": "11.95 - 12.05 mm",
            "inspector": "Q. Zhou (QA-05)",
        },
        "checkpoint_rows": [
            "CHK-1 | Outer Diameter | 11.95 - 12.05 | 12.01",
            "CHK-2 | Bore Depth | 24.90 - 25.10 | 25.24",
            "CHK-3 | Chamfer Width | 0.95 - 1.05 | 1.00",
        ],
    },
]


def _draw_barcode(c: canvas.Canvas, x: float, y: float, seed_text: str) -> None:
    c.saveState()
    c.setFillColor(colors.HexColor("#0f172a"))
    cursor = x
    for i, ch in enumerate(seed_text * 3):
        bar_w = 1.2 + (ord(ch) % 3) * 0.9
        if i % 2 == 0:
            c.rect(cursor, y, bar_w, 26, fill=1, stroke=0)
        cursor += bar_w + 1.1
        if cursor > x + 130:
            break
    c.setFont("Courier", 7)
    c.drawString(x, y - 9, f"*{seed_text}*")
    c.restoreState()


def _draw_vector_stamp(
    c: canvas.Canvas, cx: float, cy: float, title: str, subtitle: str, hex_color: str
) -> None:
    c.saveState()
    c.translate(cx, cy)
    c.rotate(14)
    c.setStrokeColor(colors.HexColor(hex_color))
    c.setFillColor(colors.HexColor(hex_color))
    c.setLineWidth(2.2)
    c.ellipse(-62, -32, 62, 32, stroke=1, fill=0)
    c.setLineWidth(0.9)
    c.ellipse(-56, -26, 56, 26, stroke=1, fill=0)
    c.setFont("Helvetica-Bold", 9.5)
    c.drawCentredString(0, 4, title)
    c.setFont("Helvetica", 7.5)
    c.drawCentredString(0, -10, subtitle)
    c.restoreState()


def _draw_table_row(
    c: canvas.Canvas, x: float, y: float, w: float, h: float, label: str, val: str, alt: bool
) -> None:
    if alt:
        c.setFillColor(colors.HexColor("#f8fafc"))
        c.rect(x, y, w, h, fill=1, stroke=0)
    c.setStrokeColor(colors.HexColor("#cbd5e1"))
    c.setLineWidth(0.7)
    c.rect(x, y, w, h, fill=0, stroke=1)
    c.setFillColor(colors.HexColor("#334155"))
    c.setFont("Helvetica-Bold", 10.5)
    c.drawString(x + 12, y + 9, label)
    label_w = c.stringWidth(label, "Helvetica-Bold", 10.5)
    c.setFillColor(colors.HexColor("#0f172a"))
    c.setFont("Helvetica", 10.5)
    c.drawString(x + 12 + label_w + 8, y + 9, val)


def _render_invoice_pdf(path: Path, f: dict[str, str], line_rows: list[str] | None = None) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    w, h = A4

    # Top industrial dark-navy header
    c.setFillColor(colors.HexColor("#0b192c"))
    c.rect(0, h - 92, w, 92, fill=1, stroke=0)
    c.setFillColor(colors.HexColor("#38bdf8"))
    c.rect(0, h - 96, w, 4, fill=1, stroke=0)

    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 15.5)
    c.drawString(42, h - 40, "COMMERCIAL INVOICE & PACKING LIST")
    c.setFont("Helvetica", 8.5)
    c.setFillColor(colors.HexColor("#cbd5e1"))
    c.drawString(42, h - 59, "CROSS-BORDER CUSTOMS CLEARANCE & ERP RECONCILIATION")
    c.drawString(42, h - 74, "ISSUED ELECTRONICALLY · SYNTHETIC BENCHMARK FIXTURE")

    # Right header barcode box
    c.setFillColor(colors.white)
    c.roundRect(w - 190, h - 80, 152, 56, 4, fill=1, stroke=0)
    _draw_barcode(c, w - 180, h - 62, f["invoice_no"])

    # Section 1: Shipment & Trade Header Table
    y = h - 130
    c.setFillColor(colors.HexColor("#0f4c81"))
    c.rect(42, y, w - 84, 24, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 10.5)
    c.drawString(52, y + 7, "1. SHIPMENT & TRADE METADATA")

    header_rows = [
        ("Invoice No.:", f["invoice_no"]),
        ("PO Number:", f["po_number"]),
        ("Supplier:", f["supplier"]),
        ("Currency:", f["currency"]),
        ("Incoterms:", f["incoterms"]),
        ("HS Code:", f["hs_code"]),
    ]
    for idx, (label, val) in enumerate(header_rows):
        y -= 28
        _draw_table_row(c, 42, y, w - 84, 28, label, val, idx % 2 == 1)

    # Section 2: Line Item & Customs Valuation Table
    y -= 44
    c.setFillColor(colors.HexColor("#0f4c81"))
    c.rect(42, y, w - 84, 24, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 10.5)
    c.drawString(52, y + 7, "2. LINE ITEM VALUATION & CUSTOMS WEIGHT DECLARATION")

    item_rows = [
        ("SKU:", f["sku"]),
        ("Quantity:", f["quantity"]),
        ("Unit Price:", f["unit_price"]),
        ("Total Amount:", f["total_amount"]),
        ("Gross Weight (kg):", f["gross_weight"]),
        ("Net Weight (kg):", f["net_weight"]),
    ]
    for idx, (label, val) in enumerate(item_rows):
        y -= 28
        _draw_table_row(c, 42, y, w - 84, 28, label, val, idx % 2 == 1)

    if line_rows:
        y -= 38
        c.setFillColor(colors.HexColor("#0369a1"))
        c.rect(42, y, w - 84, 22, fill=1, stroke=0)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 9.5)
        c.drawString(52, y + 6, "3. SKU LINE-ITEM BREAKDOWN (ROW | SKU | QTY | UNIT PRICE | LINE TOTAL)")
        for idx, row_text in enumerate(line_rows):
            y -= 24
            if idx % 2 == 1:
                c.setFillColor(colors.HexColor("#f8fafc"))
                c.rect(42, y, w - 84, 24, fill=1, stroke=0)
            c.setStrokeColor(colors.HexColor("#cbd5e1"))
            c.setLineWidth(0.7)
            c.rect(42, y, w - 84, 24, fill=0, stroke=1)
            c.setFillColor(colors.HexColor("#0f172a"))
            c.setFont("Courier", 9.5)
            c.drawString(52, y + 7, row_text)

    # Exporter Declaration + Red Vector Stamp
    y -= 68
    c.setStrokeColor(colors.HexColor("#cbd5e1"))
    c.setFillColor(colors.HexColor("#f8fafc"))
    c.roundRect(42, y, w - 84, 52, 4, fill=1, stroke=1)
    c.setFillColor(colors.HexColor("#334155"))
    c.setFont("Helvetica-Bold", 9)
    c.drawString(54, y + 34, "EXPORTER DECLARATION:")
    c.setFont("Helvetica", 8.5)
    c.drawString(
        54,
        y + 18,
        "We hereby certify that the goods, quantities, weights, and values declared on this invoice are true and correct.",
    )
    _draw_vector_stamp(c, w - 135, y + 26, "EXPORT VERIFIED", "CUSTOMS SEAL · CN", "#dc2626")

    c.setFont("Helvetica-Oblique", 8.5)
    c.setFillColor(colors.HexColor("#64748b"))
    c.drawString(42, 42, "DocFlow-Agent High-Fidelity Fixture · Page 1 of 1")
    c.save()


def _render_iqc_pdf(path: Path, f: dict[str, str], checkpoint_rows: list[str] | None = None) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    w, h = A4

    # Top industrial slate-emerald header
    c.setFillColor(colors.HexColor("#0f172a"))
    c.rect(0, h - 92, w, 92, fill=1, stroke=0)
    c.setFillColor(colors.HexColor("#10b981"))
    c.rect(0, h - 96, w, 4, fill=1, stroke=0)

    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(42, h - 40, "INCOMING QUALITY CONTROL (IQC) REPORT")
    c.setFont("Helvetica", 8.5)
    c.setFillColor(colors.HexColor("#cbd5e1"))
    c.drawString(42, h - 59, "RECEIVING INSPECTION · ISO 2859-1 AQL & TOLERANCE SHEET")
    c.drawString(42, h - 74, "MES INBOUND QUALITY GATE · SYNTHETIC BENCHMARK FIXTURE")

    c.setFillColor(colors.white)
    c.roundRect(w - 190, h - 80, 152, 56, 4, fill=1, stroke=0)
    _draw_barcode(c, w - 180, h - 62, f["report_no"])

    # Section 1: Material & Lot Identification
    y = h - 134
    c.setFillColor(colors.HexColor("#1e293b"))
    c.rect(42, y, w - 84, 24, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 10.5)
    c.drawString(52, y + 7, "1. MATERIAL & BATCH IDENTIFICATION")

    id_rows = [
        ("Report No.:", f["report_no"]),
        ("Lot No.:", f["lot_no"]),
        ("Part No.:", f["part_no"]),
        ("Supplier:", f["supplier"]),
    ]
    for idx, (label, val) in enumerate(id_rows):
        y -= 30
        _draw_table_row(c, 42, y, w - 84, 30, label, val, idx % 2 == 1)

    # Section 2: Sampling & Dimensional Measurement
    y -= 48
    c.setFillColor(colors.HexColor("#1e293b"))
    c.rect(42, y, w - 84, 24, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 10.5)
    c.drawString(52, y + 7, "2. AQL SAMPLING & CRITICAL DIMENSION VERIFICATION")

    qa_rows = [
        ("Sample Size:", f["sample_size"]),
        ("Defect Qty:", f["defect_qty"]),
        ("Measured Value (mm):", f["measured_value"]),
        ("Spec Range:", f["spec_range"]),
        ("Inspector:", f["inspector"]),
    ]
    for idx, (label, val) in enumerate(qa_rows):
        y -= 30
        _draw_table_row(c, 42, y, w - 84, 30, label, val, idx % 2 == 1)

    if checkpoint_rows:
        y -= 40
        c.setFillColor(colors.HexColor("#0f766e"))
        c.rect(42, y, w - 84, 22, fill=1, stroke=0)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 9.5)
        c.drawString(52, y + 6, "3. MULTI-POINT INSPECTION MATRIX (ID | CHECKPOINT | SPEC mm | MEASURED mm)")
        for idx, row_text in enumerate(checkpoint_rows):
            y -= 24
            if idx % 2 == 1:
                c.setFillColor(colors.HexColor("#f8fafc"))
                c.rect(42, y, w - 84, 24, fill=1, stroke=0)
            c.setStrokeColor(colors.HexColor("#cbd5e1"))
            c.setLineWidth(0.7)
            c.rect(42, y, w - 84, 24, fill=0, stroke=1)
            c.setFillColor(colors.HexColor("#0f172a"))
            c.setFont("Courier", 9.5)
            c.drawString(52, y + 7, row_text)

    # QA Lab Footer & Vector Inspection Stamp
    y -= 78
    c.setStrokeColor(colors.HexColor("#cbd5e1"))
    c.setFillColor(colors.HexColor("#f8fafc"))
    c.roundRect(42, y, w - 84, 58, 4, fill=1, stroke=1)
    c.setFillColor(colors.HexColor("#334155"))
    c.setFont("Helvetica-Bold", 9)
    c.drawString(54, y + 38, "QUALITY LAB INSTRUMENT CALIBRATION:")
    c.setFont("Helvetica", 8.5)
    c.drawString(
        54,
        y + 20,
        "Measured with Mitutoyo Digital Micrometer (Calibrated 2026-Q4). Disposition pending MES rule validation.",
    )
    _draw_vector_stamp(c, w - 135, y + 29, "IQC LAB SEAL", "MES QA GATE · OK", "#0284c7")

    c.setFont("Helvetica-Oblique", 8.5)
    c.setFillColor(colors.HexColor("#64748b"))
    c.drawString(42, 42, "DocFlow-Agent High-Fidelity Fixture · Page 1 of 1")
    c.save()


def _apply_subtle_scan_texture(png_bytes: bytes) -> bytes:
    """Add light warm-paper tint & subtle scanner grain so raster fixtures look genuinely scanned."""
    with Image.open(io.BytesIO(png_bytes)) as img:
        arr = np.array(img.convert("RGB"), dtype=np.int16)
        rng = np.random.default_rng(42)
        noise = rng.integers(-3, 4, size=arr.shape, dtype=np.int16)
        # Warm slight off-white scanner tint + fine grain
        tinted = np.clip(arr + noise - np.array([2, 1, 3], dtype=np.int16), 0, 255).astype(np.uint8)
        out = io.BytesIO()
        Image.fromarray(tinted).save(out, format="PNG")
        return out.getvalue()


def generate_all() -> None:
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    manifest = []
    for spec in FIXTURE_SPECS:
        out_path = FIXTURES_DIR / spec["filename"]
        if spec["doc_type"] == "crossborder_invoice":
            _render_invoice_pdf(out_path, spec["fields"], spec.get("line_rows"))
        else:
            _render_iqc_pdf(out_path, spec["fields"], spec.get("checkpoint_rows"))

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
            "Scanned paper PNG (no text layer); parsed offline via RapidOCR ONNX + BBox.",
        ),
        (
            "mfg_iqc_tolerance_02",
            "mfg_iqc_scan_ocr_06",
            "MFG-06 Scanned PNG IQC Out-of-Spec (RapidOCR)",
            "mfg_iqc_scan_ocr_06.png",
            "Scanned paper PNG with 45.28mm out-of-tolerance defect caught via RapidOCR.",
        ),
    ]
    by_id = {m["id"]: m for m in manifest}
    for src_id, new_id, title, png_name, desc in scan_pairs:
        src = by_id[src_id]
        doc = fitz.open(str(FIXTURES_DIR / src["filename"]))
        try:
            pix = doc[0].get_pixmap(matrix=fitz.Matrix(2.0, 2.0), alpha=False)
            scanned_png = _apply_subtle_scan_texture(pix.tobytes("png"))
            (FIXTURES_DIR / png_name).write_bytes(scanned_png)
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
    print(f"Generated {len(manifest)} high-fidelity fixtures (10 PDFs + 2 scanned PNGs) in {FIXTURES_DIR}")


if __name__ == "__main__":
    generate_all()
