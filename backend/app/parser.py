from __future__ import annotations

import io
import re
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
import pymupdf as fitz
from PIL import Image

from app.models import BBox, DocumentType, ExtractedField, LineItem, ParseMetadata
from app.ocr import run_ocr_on_png
from app.vlm import VlmConfig, extract_fields_with_vlm

SUPPORTED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


@dataclass
class TextLineBox:
    page: int
    text: str
    bbox: BBox
    words: list[tuple[str, BBox]]
    ocr_confidence: float | None = None


INVOICE_FIELD_SPECS: list[tuple[str, str, str]] = [
    ("invoice_no", "Invoice No.", r"Invoice\s*No\.?\s*[:#]?\s*(.+)"),
    ("po_number", "PO Number", r"PO\s*Number\s*[:#]?\s*(.+)"),
    ("supplier", "Supplier / Exporter", r"Supplier\s*[:#]?\s*(.+)"),
    ("currency", "Currency", r"Currency\s*[:#]?\s*([A-Z]{3})"),
    ("hs_code", "HS Code", r"HS\s*Code\s*[:#]?\s*(.+)"),
    ("sku", "SKU", r"SKU\s*[:#]?\s*([A-Za-z0-9\-]+)"),
    ("quantity", "Quantity", r"Quantity\s*[:#]?\s*([0-9.,]+)"),
    ("unit_price", "Unit Price", r"Unit\s*Price\s*[:#]?\s*([0-9.,]+)"),
    ("total_amount", "Total Amount", r"Total\s*Amount\s*[:#]?\s*([0-9.,]+)"),
    ("gross_weight", "Gross Weight (kg)", r"Gross\s*Weight\s*(?:\(kg\))?\s*[:#]?\s*([0-9.,]+)"),
    ("net_weight", "Net Weight (kg)", r"Net\s*Weight\s*(?:\(kg\))?\s*[:#]?\s*([0-9.,]+)"),
    ("incoterms", "Incoterms", r"Incoterms\s*[:#]?\s*(.+)"),
]

IQC_FIELD_SPECS: list[tuple[str, str, str]] = [
    ("report_no", "IQC Report No.", r"Report\s*No\.?\s*[:#]?\s*(.+)"),
    ("lot_no", "Batch / Lot No.", r"Lot\s*No\.?\s*[:#]?\s*(.+)"),
    ("part_no", "Part Number", r"Part\s*No\.?\s*[:#]?\s*([A-Za-z0-9\-]+)"),
    ("supplier", "Supplier", r"Supplier\s*[:#]?\s*(.+)"),
    ("sample_size", "Sample Size", r"Sample\s*Size\s*[:#]?\s*([0-9]+)"),
    ("defect_qty", "Defect Qty", r"Defect\s*Qty\s*[:#]?\s*([0-9]+)"),
    ("measured_value", "Measured Dimension (mm)", r"Measured\s*Value\s*(?:\(mm\))?\s*[:#]?\s*([0-9.,]+)"),
    ("spec_range", "Documented Spec Range", r"Spec\s*Range\s*[:#]?\s*(.+)"),
    ("inspector", "Inspector Sign-off", r"Inspector\s*[:#]?\s*(.+)"),
]


def _clamp01(v: float) -> float:
    return max(0.0, min(1.0, round(v, 4)))


def _extract_lines_with_boxes(doc: fitz.Document) -> list[TextLineBox]:
    lines: list[TextLineBox] = []
    for page_idx in range(len(doc)):
        page = doc[page_idx]
        pw, ph = page.rect.width, page.rect.height
        words_raw = page.get_text("words")
        grouped: dict[tuple[int, int], list[tuple]] = {}
        for w in words_raw:
            grouped.setdefault((w[5], w[6]), []).append(w)

        for (_, _), wlist in sorted(grouped.items(), key=lambda kv: (kv[1][0][1], kv[1][0][0])):
            wlist.sort(key=lambda w: w[0])
            text = " ".join(w[4] for w in wlist).strip()
            if not text:
                continue
            x0 = _clamp01(min(w[0] for w in wlist) / pw)
            y0 = _clamp01(min(w[1] for w in wlist) / ph)
            x1 = _clamp01(max(w[2] for w in wlist) / pw)
            y1 = _clamp01(max(w[3] for w in wlist) / ph)
            word_boxes = [
                (
                    w[4],
                    BBox(
                        page=page_idx + 1,
                        x0=_clamp01(w[0] / pw),
                        y0=_clamp01(w[1] / ph),
                        x1=_clamp01(w[2] / pw),
                        y1=_clamp01(w[3] / ph),
                    ),
                )
                for w in wlist
            ]
            lines.append(
                TextLineBox(
                    page=page_idx + 1,
                    text=text,
                    bbox=BBox(page=page_idx + 1, x0=x0, y0=y0, x1=x1, y1=y1),
                    words=word_boxes,
                )
            )
    return lines


def detect_document_type(lines: list[TextLineBox], hint: DocumentType | None = None) -> DocumentType:
    if hint is not None:
        return hint
    joined = " ".join(l.text.upper() for l in lines)
    if "IQC" in joined or "INSPECTION REPORT" in joined or "LOT NO" in joined or "PART NO" in joined:
        return DocumentType.MANUFACTURING_IQC
    return DocumentType.CROSSBORDER_INVOICE


def _value_bbox_from_line(line: TextLineBox) -> BBox:
    tokens = [w for w, _ in line.words]
    colon_idx = -1
    for i, tok in enumerate(tokens):
        if ":" in tok:
            colon_idx = i
            break
    if colon_idx != -1 and colon_idx + 1 < len(line.words):
        sub = line.words[colon_idx + 1 :]
        return BBox(
            page=line.page,
            x0=min(b.x0 for _, b in sub),
            y0=min(b.y0 for _, b in sub),
            x1=max(b.x1 for _, b in sub),
            y1=max(b.y1 for _, b in sub),
        )
    return line.bbox


def _estimate_confidence(raw_value: str, line: TextLineBox) -> float:
    val = raw_value.strip()
    if not val or val.upper() in {"N/A", "TBD", "PENDING", "MISSING", "?"}:
        return 0.42
    if "[BLUR]" in line.text.upper() or "?" in val or "~" in val:
        return 0.68
    if line.ocr_confidence is not None:
        return round(min(0.99, max(0.0, line.ocr_confidence)), 4)
    return 0.96


def render_pdf_page_png(pdf_path: str | Path, page_num: int = 1, zoom: float = 2.0) -> bytes:
    path = Path(pdf_path)
    if path.suffix.lower() in SUPPORTED_IMAGE_SUFFIXES:
        with Image.open(path) as img:
            buf = io.BytesIO()
            img.convert("RGB").save(buf, format="PNG")
            return buf.getvalue()

    doc = fitz.open(str(path))
    try:
        idx = max(0, min(page_num - 1, len(doc) - 1))
        page = doc[idx]
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        return pix.tobytes("png")
    finally:
        doc.close()


def parse_pdf_document(
    pdf_path: str | Path,
    doc_type_hint: DocumentType | None = None,
    vlm_config: VlmConfig | None = None,
    vlm_transport: httpx.BaseTransport | None = None,
    enable_ocr: bool = True,
) -> tuple[DocumentType, list[ExtractedField], list[LineItem], ParseMetadata]:
    t0 = time.perf_counter()
    path = Path(pdf_path)
    is_image = path.suffix.lower() in SUPPORTED_IMAGE_SUFFIXES

    if is_image:
        with Image.open(path) as img:
            pw, ph = float(img.width), float(img.height)
        page_count = 1
        lines: list[TextLineBox] = []
    else:
        doc = fitz.open(str(path))
        try:
            page_count = len(doc)
            first_page = doc[0]
            pw, ph = float(first_page.rect.width), float(first_page.rect.height)
            lines = _extract_lines_with_boxes(doc)
        finally:
            doc.close()

    # Layer 2: If uploaded image or scanned PDF with no text layer, run local RapidOCR (ONNX) across all pages
    used_ocr = False
    if not lines and enable_ocr:
        lines = []
        for pno in range(1, page_count + 1):
            png_for_ocr = render_pdf_page_png(path, page_num=pno, zoom=2.0)
            ocr_lines = run_ocr_on_png(png_for_ocr, page_num=pno)
            lines.extend(
                TextLineBox(
                    page=ol.page,
                    text=ol.text,
                    bbox=ol.bbox,
                    words=ol.words,
                    ocr_confidence=ol.confidence,
                )
                for ol in ocr_lines
            )
        used_ocr = True

    doc_type = detect_document_type(lines, doc_type_hint)
    specs = (
        INVOICE_FIELD_SPECS
        if doc_type == DocumentType.CROSSBORDER_INVOICE
        else IQC_FIELD_SPECS
    )

    base_source = "rapidocr_onnx" if used_ocr else "layout_parser"
    fields: list[ExtractedField] = []
    vlm_routed_fields: list[str] = []
    vlm_targets: list[tuple[str, str]] = []

    for key, label, pattern in specs:
        regex = re.compile(pattern, re.IGNORECASE)
        matched_field: ExtractedField | None = None
        for line in lines:
            m = regex.search(line.text)
            if m:
                raw_val = m.group(1).strip()
                clean_val = re.sub(r"\s*\[BLUR\]\s*", "", raw_val, flags=re.IGNORECASE).strip()
                conf = _estimate_confidence(raw_val, line)
                bbox = _value_bbox_from_line(line)
                if conf < 0.85:
                    vlm_routed_fields.append(key)
                    vlm_targets.append((key, label))
                matched_field = ExtractedField(
                    key=key,
                    label=label,
                    value=clean_val,
                    confidence=conf,
                    bbox=bbox,
                    source=base_source,
                )
                break
        if matched_field is None:
            fields.append(
                ExtractedField(
                    key=key,
                    label=label,
                    value="",
                    confidence=0.0,
                    bbox=None,
                    source=base_source,
                )
            )
            vlm_routed_fields.append(key)
            vlm_targets.append((key, label))
        else:
            fields.append(matched_field)

    # Layer 3: Optional tiered VLM fallback only for low-confidence or missing fields
    cfg = vlm_config or VlmConfig.from_env()
    vlm_tokens = 0
    if used_ocr:
        parser_mode = "rapidocr_onnx"
    elif is_image or not lines:
        parser_mode = "image_scan_no_ocr"
    else:
        parser_mode = "layout_deterministic"

    if vlm_targets and cfg.enabled:
        png_bytes = render_pdf_page_png(path, page_num=1, zoom=1.5)
        vlm_res = extract_fields_with_vlm(
            image_png_bytes=png_bytes,
            target_fields=vlm_targets,
            config=cfg,
            transport=vlm_transport,
        )
        if vlm_res.ok:
            vlm_tokens = vlm_res.tokens_used
            prefix = "tiered_ocr_plus_vlm" if used_ocr else "tiered_layout_plus_vlm"
            parser_mode = f"{prefix}({cfg.provider})"
            for f in fields:
                if f.key in vlm_res.values:
                    f.original_value = f.original_value or (f.value or None)
                    f.value = vlm_res.values[f.key]
                    f.confidence = 0.88
                    f.source = "vlm_fallback"
        else:
            parser_mode = f"vlm_fallback_failed({cfg.provider})"

    field_map = {f.key: f for f in fields}
    line_items: list[LineItem] = []
    if doc_type == DocumentType.CROSSBORDER_INVOICE:
        item_re = re.compile(
            r"ITEM-(\d+)\s*\|\s*([A-Za-z0-9\-]+)\s*\|\s*([0-9.,]+)\s*\|\s*([0-9.,]+)\s*\|\s*([0-9.,]+)",
            re.IGNORECASE,
        )
        for line in lines:
            m = item_re.search(line.text)
            if m:
                line_items.append(
                    LineItem(
                        line_no=int(m.group(1)),
                        sku_or_item=m.group(2).strip(),
                        description=f"Row {m.group(1)}",
                        quantity=float(m.group(3).replace(",", "")),
                        unit_price=float(m.group(4).replace(",", "")),
                        line_total=float(m.group(5).replace(",", "")),
                        bbox=line.bbox,
                    )
                )
        if not line_items:
            try:
                qty = float(field_map["quantity"].value.replace(",", "")) if field_map["quantity"].value else 0.0
                price = float(field_map["unit_price"].value.replace(",", "")) if field_map["unit_price"].value else 0.0
                total = float(field_map["total_amount"].value.replace(",", "")) if field_map["total_amount"].value else 0.0
            except ValueError:
                qty, price, total = 0.0, 0.0, 0.0
            line_items.append(
                LineItem(
                    line_no=1,
                    sku_or_item=field_map["sku"].value or "UNKNOWN",
                    description=f"HS {field_map['hs_code'].value or 'N/A'}",
                    quantity=qty,
                    unit_price=price,
                    line_total=total,
                    bbox=field_map["sku"].bbox,
                )
            )
    else:
        chk_re = re.compile(
            r"CHK-(\d+)\s*\|\s*([^|]+?)\s*\|\s*([0-9.]+)\s*-\s*([0-9.]+)\s*\|\s*([0-9.]+)",
            re.IGNORECASE,
        )
        for line in lines:
            m = chk_re.search(line.text)
            if m:
                line_items.append(
                    LineItem(
                        line_no=int(m.group(1)),
                        sku_or_item=f"CHK-{m.group(1)}",
                        description=m.group(2).strip(),
                        spec_min=float(m.group(3)),
                        spec_max=float(m.group(4)),
                        measured_value=float(m.group(5)),
                        bbox=line.bbox,
                    )
                )
        if not line_items:
            try:
                measured = float(field_map["measured_value"].value.replace(",", "")) if field_map["measured_value"].value else None
            except ValueError:
                measured = None
            line_items.append(
                LineItem(
                    line_no=1,
                    sku_or_item=field_map["part_no"].value or "UNKNOWN",
                    description=f"Lot {field_map['lot_no'].value or 'N/A'}",
                    measured_value=measured,
                    bbox=field_map["measured_value"].bbox,
                )
            )

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
    estimated_tokens = vlm_tokens if vlm_tokens > 0 else len(vlm_routed_fields) * 180

    meta = ParseMetadata(
        page_count=page_count,
        page_width=pw,
        page_height=ph,
        parser_mode=parser_mode,
        vlm_routed_fields=vlm_routed_fields,
        parse_latency_ms=elapsed_ms,
        estimated_tokens=estimated_tokens,
    )
    return doc_type, fields, line_items, meta
