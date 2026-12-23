"""Offline local OCR engine powered by RapidOCR (PaddleOCR ONNX runtime).

Converts rasterized PDF pages or uploaded PNG/JPG document photos into
normalized TextLineBox structures with real pixel-level bounding boxes
and per-line OCR confidence scores.
"""

from __future__ import annotations

import io
import re
import threading
from dataclasses import dataclass
from typing import Any

import numpy as np
from PIL import Image

from app.models import BBox

_OCR_ENGINE: Any | None = None
_OCR_LOCK = threading.Lock()


@dataclass
class OcrLineBox:
    page: int
    text: str
    confidence: float
    bbox: BBox
    words: list[tuple[str, BBox]]


def _clamp01(v: float) -> float:
    return max(0.0, min(1.0, round(v, 4)))


def normalize_ocr_text(text: str) -> str:
    """Fix common PaddleOCR spacing artifacts around punctuation without altering data."""
    s = re.sub(r"\s+", " ", text).strip()
    # Fix numeric range spacing: "44.90 -45.10" or "44.90- 45.10" -> "44.90 - 45.10"
    s = re.sub(r"(\d+\.\d+)\s*-\s*(\d+\.\d+)", r"\1 - \2", s)
    # Fix initials spacing: "W.Zhang" -> "W. Zhang"
    s = re.sub(r"\b([A-Z])\.([A-Z][a-z]+)", r"\1. \2", s)
    # Fix missing space before opening parenthesis: "Zhang(QA-02)" -> "Zhang (QA-02)"
    s = re.sub(r"([A-Za-z0-9])\(", r"\1 (", s)
    return s


def get_ocr_engine() -> Any:
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        with _OCR_LOCK:
            if _OCR_ENGINE is None:
                from rapidocr_onnxruntime import RapidOCR

                _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def run_ocr_on_png(png_bytes: bytes, page_num: int = 1) -> list[OcrLineBox]:
    """Run local ONNX OCR on PNG bytes and group horizontal boxes into logical lines."""
    with Image.open(io.BytesIO(png_bytes)) as img:
        rgb = img.convert("RGB")
        width, height = float(rgb.width), float(rgb.height)
        arr = np.array(rgb)

    engine = get_ocr_engine()
    result, _ = engine(arr)
    if not result:
        return []

    raw_items: list[tuple[float, float, str, float, BBox]] = []
    for entry in result:
        # RapidOCR entry: [polygon_4_points, text, confidence]
        poly, text, conf = entry[0], str(entry[1]).strip(), float(entry[2])
        if not text:
            continue
        xs = [float(pt[0]) for pt in poly]
        ys = [float(pt[1]) for pt in poly]
        x0 = _clamp01(min(xs) / width)
        y0 = _clamp01(min(ys) / height)
        x1 = _clamp01(max(xs) / width)
        y1 = _clamp01(max(ys) / height)
        y_center = (y0 + y1) / 2.0
        raw_items.append((y_center, x0, text, conf, BBox(page=page_num, x0=x0, y0=y0, x1=x1, y1=y1)))

    # Sort top-to-bottom, left-to-right and merge segments on the same visual line
    raw_items.sort(key=lambda item: (item[0], item[1]))
    grouped: list[list[tuple[float, float, str, float, BBox]]] = []
    for item in raw_items:
        if not grouped:
            grouped.append([item])
            continue
        last_line = grouped[-1]
        avg_y = sum(x[0] for x in last_line) / len(last_line)
        if abs(item[0] - avg_y) <= 0.016:
            last_line.append(item)
        else:
            grouped.append([item])

    lines: list[OcrLineBox] = []
    for grp in grouped:
        grp.sort(key=lambda x: x[1])
        merged_text = normalize_ocr_text(" ".join(x[2] for x in grp))
        min_conf = min(x[3] for x in grp)
        merged_bbox = BBox(
            page=page_num,
            x0=min(x[4].x0 for x in grp),
            y0=min(x[4].y0 for x in grp),
            x1=max(x[4].x1 for x in grp),
            y1=max(x[4].y1 for x in grp),
        )
        words = [(x[2], x[4]) for x in grp]
        lines.append(
            OcrLineBox(
                page=page_num,
                text=merged_text,
                confidence=round(min_conf, 4),
                bbox=merged_bbox,
                words=words,
            )
        )
    return lines
