from __future__ import annotations

import re
from typing import Any

from app.models import DocumentType, ExtractedField, LineItem, Severity, ValidationIssue

CONFIDENCE_THRESHOLD = 0.85


def _parse_float(value: str) -> float | None:
    cleaned = value.replace(",", "").replace("$", "").replace("€", "").strip()
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def validate_document(
    doc_type: DocumentType,
    fields: list[ExtractedField],
    external_record: dict[str, Any] | None,
    line_items: list[LineItem] | None = None,
    confidence_threshold: float = CONFIDENCE_THRESHOLD,
    price_tolerance: float = 0.01,
) -> list[ValidationIssue]:
    fmap = {f.key: f for f in fields}
    issues: list[ValidationIssue] = []

    # Reset row-level status before checking
    if line_items:
        for item in line_items:
            item.status = "ok"
            item.note = None

    # 1. Universal low-confidence & missing value checks
    for f in fields:
        if not f.value.strip():
            issues.append(
                ValidationIssue(
                    code="MISSING_FIELD",
                    severity=Severity.ERROR,
                    message=f"Required field '{f.label}' is missing or unreadable.",
                    field_keys=[f.key],
                    expected="Non-empty value",
                    actual="<empty>",
                )
            )
        elif f.confidence < confidence_threshold and f.source != "human_override":
            issues.append(
                ValidationIssue(
                    code="LOW_CONFIDENCE",
                    severity=Severity.WARNING,
                    message=f"Field '{f.label}' has low extraction confidence ({f.confidence:.2f} < {confidence_threshold:.2f}). Human verification required.",
                    field_keys=[f.key],
                    expected=f">= {confidence_threshold:.2f}",
                    actual=f"{f.confidence:.2f}",
                )
            )

    if doc_type == DocumentType.CROSSBORDER_INVOICE:
        issues.extend(
            _validate_crossborder_invoice(
                fmap, external_record, line_items or [], price_tolerance=price_tolerance
            )
        )
    else:
        issues.extend(_validate_manufacturing_iqc(fmap, external_record, line_items or []))

    return issues


def _validate_crossborder_invoice(
    fmap: dict[str, ExtractedField],
    erp_order: dict[str, Any] | None,
    line_items: list[LineItem],
    price_tolerance: float = 0.01,
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []

    sku_val = fmap["sku"].value.strip() if "sku" in fmap else ""
    is_multi_sku = len(line_items) > 1 or sku_val.upper() == "MULTI-SKU"
    qty = _parse_float(fmap["quantity"].value) if "quantity" in fmap else None
    unit_price = _parse_float(fmap["unit_price"].value) if "unit_price" in fmap else None
    total_amount = _parse_float(fmap["total_amount"].value) if "total_amount" in fmap else None
    gross_w = _parse_float(fmap["gross_weight"].value) if "gross_weight" in fmap else None
    net_w = _parse_float(fmap["net_weight"].value) if "net_weight" in fmap else None
    hs_code = fmap["hs_code"].value.strip() if "hs_code" in fmap else ""

    # Multi-line SKU arithmetic & rollup validation
    if len(line_items) > 1:
        computed_sum = 0.0
        for item in line_items:
            row_expected = round(item.quantity * item.unit_price, 2)
            computed_sum += row_expected
            if abs(row_expected - item.line_total) > price_tolerance:
                item.status = "error"
                item.note = f"Expected {row_expected:.2f}, got {item.line_total:.2f}"
                issues.append(
                    ValidationIssue(
                        code="LINE_ARITHMETIC_MISMATCH",
                        severity=Severity.ERROR,
                        message=(
                            f"Line {item.line_no} ({item.sku_or_item}): "
                            f"{item.quantity:g} x {item.unit_price:.2f} = {row_expected:.2f}, "
                            f"but document states {item.line_total:.2f}."
                        ),
                        field_keys=["total_amount"],
                        expected=f"{row_expected:.2f}",
                        actual=f"{item.line_total:.2f}",
                    )
                )
        if total_amount is not None and abs(round(computed_sum, 2) - total_amount) > price_tolerance:
            issues.append(
                ValidationIssue(
                    code="LINE_SUM_MISMATCH",
                    severity=Severity.ERROR,
                    message=(
                        f"Invoice total ({total_amount:.2f}) does not match sum of verified "
                        f"line items ({computed_sum:.2f})."
                    ),
                    field_keys=["total_amount"],
                    expected=f"{computed_sum:.2f}",
                    actual=f"{total_amount:.2f}",
                )
            )
    elif not is_multi_sku and qty is not None and unit_price is not None and total_amount is not None:
        computed = round(qty * unit_price, 2)
        if abs(computed - total_amount) > price_tolerance:
            issues.append(
                ValidationIssue(
                    code="ARITHMETIC_MISMATCH",
                    severity=Severity.ERROR,
                    message=(
                        f"Invoice total ({total_amount:.2f}) does not match "
                        f"Quantity ({qty:g}) x Unit Price ({unit_price:.2f}) = {computed:.2f}."
                    ),
                    field_keys=["quantity", "unit_price", "total_amount"],
                    expected=f"{computed:.2f}",
                    actual=f"{total_amount:.2f}",
                )
            )

    if gross_w is not None and net_w is not None and gross_w < net_w:
        issues.append(
            ValidationIssue(
                code="WEIGHT_INVERSION",
                severity=Severity.ERROR,
                message=f"Gross weight ({gross_w} kg) cannot be less than net weight ({net_w} kg).",
                field_keys=["gross_weight", "net_weight"],
                expected=f">= {net_w} kg",
                actual=f"{gross_w} kg",
            )
        )

    hs_digits = re.sub(r"[.\s\-]", "", hs_code)
    if hs_code and not re.fullmatch(r"\d{6,10}", hs_digits):
        issues.append(
            ValidationIssue(
                code="INVALID_HS_CODE",
                severity=Severity.ERROR,
                message=f"HS Code '{hs_code}' is invalid; expected 6-10 numeric digits.",
                field_keys=["hs_code"],
                expected="6-10 digits",
                actual=hs_code,
            )
        )

    po_no = fmap["po_number"].value.strip() if "po_number" in fmap else ""
    if po_no:
        if erp_order is None:
            issues.append(
                ValidationIssue(
                    code="ERP_PO_NOT_FOUND",
                    severity=Severity.ERROR,
                    message=f"PO '{po_no}' does not exist in ERP master records.",
                    field_keys=["po_number"],
                    expected="Existing ERP PO",
                    actual=po_no,
                )
            )
        else:
            if sku_val != erp_order["sku"]:
                issues.append(
                    ValidationIssue(
                        code="ERP_SKU_MISMATCH",
                        severity=Severity.ERROR,
                        message=f"SKU '{sku_val}' does not match ERP PO SKU '{erp_order['sku']}'.",
                        field_keys=["sku", "po_number"],
                        expected=erp_order["sku"],
                        actual=sku_val,
                    )
                )
            if qty is not None and abs(qty - float(erp_order["expected_qty"])) > 1e-6:
                issues.append(
                    ValidationIssue(
                        code="ERP_QTY_MISMATCH",
                        severity=Severity.ERROR,
                        message=(
                            f"Invoiced quantity ({qty:g}) differs from ERP PO expected quantity "
                            f"({erp_order['expected_qty']:g})."
                        ),
                        field_keys=["quantity", "po_number"],
                        expected=f"{erp_order['expected_qty']:g}",
                        actual=f"{qty:g}",
                    )
                )
            if (
                not is_multi_sku
                and unit_price is not None
                and abs(unit_price - float(erp_order["expected_unit_price"])) > price_tolerance
            ):
                issues.append(
                    ValidationIssue(
                        code="ERP_PRICE_MISMATCH",
                        severity=Severity.ERROR,
                        message=(
                            f"Unit price ({unit_price:.2f}) differs from ERP contracted price "
                            f"({erp_order['expected_unit_price']:.2f})."
                        ),
                        field_keys=["unit_price", "po_number"],
                        expected=f"{erp_order['expected_unit_price']:.2f}",
                        actual=f"{unit_price:.2f}",
                    )
                )
            if fmap["currency"].value.strip().upper() != erp_order["currency"].upper():
                issues.append(
                    ValidationIssue(
                        code="ERP_CURRENCY_MISMATCH",
                        severity=Severity.ERROR,
                        message=(
                            f"Currency '{fmap['currency'].value}' differs from ERP PO currency "
                            f"'{erp_order['currency']}'."
                        ),
                        field_keys=["currency", "po_number"],
                        expected=erp_order["currency"],
                        actual=fmap["currency"].value,
                    )
                )

    return issues


def _validate_manufacturing_iqc(
    fmap: dict[str, ExtractedField],
    mes_spec: dict[str, Any] | None,
    line_items: list[LineItem],
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []

    sample_size = _parse_float(fmap["sample_size"].value) if "sample_size" in fmap else None
    defect_qty = _parse_float(fmap["defect_qty"].value) if "defect_qty" in fmap else None
    measured = _parse_float(fmap["measured_value"].value) if "measured_value" in fmap else None
    part_no = fmap["part_no"].value.strip() if "part_no" in fmap else ""

    if sample_size is not None and defect_qty is not None and defect_qty > sample_size:
        issues.append(
            ValidationIssue(
                code="INVALID_DEFECT_COUNT",
                severity=Severity.ERROR,
                message=f"Defect Qty ({defect_qty:g}) cannot exceed Sample Size ({sample_size:g}).",
                field_keys=["defect_qty", "sample_size"],
                expected=f"<= {sample_size:g}",
                actual=f"{defect_qty:g}",
            )
        )

    # Multi-checkpoint dimensional checks
    if len(line_items) > 1:
        for item in line_items:
            if (
                item.spec_min is not None
                and item.spec_max is not None
                and item.measured_value is not None
                and not (item.spec_min <= item.measured_value <= item.spec_max)
            ):
                item.status = "error"
                item.note = f"{item.measured_value:.2f} outside [{item.spec_min:.2f}, {item.spec_max:.2f}]"
                issues.append(
                    ValidationIssue(
                        code="CHECKPOINT_OUT_OF_SPEC",
                        severity=Severity.ERROR,
                        message=(
                            f"{item.sku_or_item} ({item.description}): measured {item.measured_value:.2f} mm "
                            f"is outside [{item.spec_min:.2f}, {item.spec_max:.2f}] mm."
                        ),
                        field_keys=["measured_value"],
                        expected=f"[{item.spec_min:.2f}, {item.spec_max:.2f}]",
                        actual=f"{item.measured_value:.2f}",
                    )
                )

    if part_no:
        if mes_spec is None:
            issues.append(
                ValidationIssue(
                    code="MES_SPEC_NOT_FOUND",
                    severity=Severity.ERROR,
                    message=f"Part Number '{part_no}' not found in MES BOM/Spec master table.",
                    field_keys=["part_no"],
                    expected="Registered MES Part No.",
                    actual=part_no,
                )
            )
        else:
            spec_min = float(mes_spec["spec_min"])
            spec_max = float(mes_spec["spec_max"])
            aql_limit = float(mes_spec["aql_limit"])

            if measured is not None and not (spec_min <= measured <= spec_max):
                issues.append(
                    ValidationIssue(
                        code="TOLERANCE_OUT_OF_SPEC",
                        severity=Severity.ERROR,
                        message=(
                            f"Measured dimension ({measured:.3f} {mes_spec['unit']}) is outside MES "
                            f"tolerance [{spec_min:.3f}, {spec_max:.3f}] {mes_spec['unit']}."
                        ),
                        field_keys=["measured_value", "spec_range"],
                        expected=f"[{spec_min:.3f}, {spec_max:.3f}]",
                        actual=f"{measured:.3f}",
                    )
                )

            if sample_size and sample_size > 0 and defect_qty is not None:
                defect_rate = defect_qty / sample_size
                if defect_rate > aql_limit + 1e-9:
                    issues.append(
                        ValidationIssue(
                            code="AQL_EXCEEDED",
                            severity=Severity.ERROR,
                            message=(
                                f"Defect rate {defect_rate * 100:.2f}% ({int(defect_qty)}/{int(sample_size)}) "
                                f"exceeds MES AQL limit of {aql_limit * 100:.2f}%."
                            ),
                            field_keys=["defect_qty", "sample_size"],
                            expected=f"<= {aql_limit * 100:.2f}%",
                            actual=f"{defect_rate * 100:.2f}%",
                        )
                    )

    return issues
