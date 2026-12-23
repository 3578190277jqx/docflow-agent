import React, { useEffect, useRef, useState } from "react";
import { Check, Cpu, Maximize2, Move, X, ZoomIn, ZoomOut } from "lucide-react";
import { localizeField, localizeSource, UI, type Lang } from "../i18n";
import type { ExtractedField, WorkflowRun } from "../types";

interface DocumentStageProps {
  run: WorkflowRun;
  lang: Lang;
  currentPage: number;
  isStreaming: boolean;
  highlightedKeys: string[];
  highlightedRowNo?: number | null;
  issueFieldSet: Set<string>;
  fieldEdits: Record<string, string>;
  zoom: number;
  onZoomChange: (next: number) => void;
  onFocusFields: (keys: string[]) => void;
  onClearFocus: () => void;
  onApplyFieldEdit: (
    fieldKey: string,
    newValue: string,
    clientPoint: { x: number; y: number }
  ) => void;
}

export function DocumentStage({
  run,
  lang,
  currentPage,
  isStreaming,
  highlightedKeys,
  highlightedRowNo = null,
  issueFieldSet,
  fieldEdits,
  zoom,
  onZoomChange,
  onFocusFields,
  onClearFocus,
  onApplyFieldEdit,
}: DocumentStageProps) {
  const t = UI[lang];
  const [pan, setPan] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
  const [isDragging, setIsDragging] = useState(false);
  const dragStartRef = useRef<{ mx: number; my: number; px: number; py: number } | null>(null);
  const [activePopoverKey, setActivePopoverKey] = useState<string | null>(null);
  const [draftVal, setDraftVal] = useState<string>("");
  const popoverRef = useRef<HTMLFormElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const canEdit = run.status === "awaiting_approval";

  useEffect(() => {
    setActivePopoverKey(null);
    setPan({ x: 0, y: 0 });
  }, [run.run_id, currentPage]);

  useEffect(() => {
    if (zoom <= 1.0) setPan({ x: 0, y: 0 });
  }, [zoom]);

  useEffect(() => {
    if (activePopoverKey && inputRef.current) {
      inputRef.current.focus();
      inputRef.current.select();
    }
  }, [activePopoverKey]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && activePopoverKey) setActivePopoverKey(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [activePopoverKey]);

  const activePopoverField: ExtractedField | null = activePopoverKey
    ? run.fields.find((f) => f.key === activePopoverKey && f.bbox?.page === currentPage) ?? null
    : null;

  const focusedField: ExtractedField | null =
    !activePopoverField && highlightedKeys.length > 0
      ? run.fields.find((f) => f.key === highlightedKeys[0] && f.bbox?.page === currentPage) ?? null
      : null;

  function handleWheel(e: React.WheelEvent<HTMLDivElement>) {
    if (e.ctrlKey || e.metaKey || zoom > 1.0) {
      e.preventDefault();
      const delta = e.deltaY < 0 ? 0.14 : -0.14;
      onZoomChange(Math.max(0.6, Math.min(2.4, Number((zoom + delta).toFixed(2)))));
    }
  }

  function handlePointerDown(e: React.PointerEvent<HTMLDivElement>) {
    const target = e.target as HTMLElement;
    if (target.closest(".bbox-popover") || target.closest(".bbox-rect")) return;
    if (zoom > 1.0 && e.button === 0) {
      setIsDragging(true);
      dragStartRef.current = { mx: e.clientX, my: e.clientY, px: pan.x, py: pan.y };
      e.currentTarget.setPointerCapture(e.pointerId);
    }
    if (activePopoverKey && !target.closest(".bbox-popover")) {
      setActivePopoverKey(null);
    }
  }

  function handlePointerMove(e: React.PointerEvent<HTMLDivElement>) {
    if (!isDragging || !dragStartRef.current) return;
    setPan({
      x: dragStartRef.current.px + (e.clientX - dragStartRef.current.mx),
      y: dragStartRef.current.py + (e.clientY - dragStartRef.current.my),
    });
  }

  function handlePointerUp(e: React.PointerEvent<HTMLDivElement>) {
    if (isDragging) {
      setIsDragging(false);
      dragStartRef.current = null;
      try {
        e.currentTarget.releasePointerCapture(e.pointerId);
      } catch {
        // ignore
      }
    }
  }

  function handleResetView() {
    onZoomChange(1.0);
    setPan({ x: 0, y: 0 });
  }

  function openPopover(f: ExtractedField, e: React.MouseEvent) {
    e.stopPropagation();
    setActivePopoverKey(f.key);
    setDraftVal(fieldEdits[f.key] ?? f.value);
    onFocusFields([f.key]);
  }

  function commitPopover(e?: React.FormEvent) {
    if (e) e.preventDefault();
    if (!activePopoverField) return;
    const rect = popoverRef.current?.getBoundingClientRect();
    const pt = rect
      ? { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 }
      : { x: window.innerWidth * 0.45, y: window.innerHeight * 0.45 };
    onApplyFieldEdit(activePopoverField.key, draftVal.trim(), pt);
    setActivePopoverKey(null);
  }

  const popoverStyle: React.CSSProperties = activePopoverField?.bbox
    ? (() => {
        const b = activePopoverField.bbox;
        const leftPct = b.x1 * 100 + 1.5;
        const placeLeft = leftPct > 56;
        const topPct = Math.max(2, Math.min(72, b.y0 * 100 - 2));
        return {
          top: `${topPct}%`,
          left: placeLeft ? `${Math.max(2, b.x0 * 100 - 44)}%` : `${Math.min(54, leftPct)}%`,
          transformOrigin: placeLeft ? "right center" : "left center",
        };
      })()
    : {};

  return (
    <div className="stage-shell">
      <div className="stage-toolbar">
        <button
          type="button"
          className="toolbar-btn"
          title="-"
          onClick={() => onZoomChange(Math.max(0.6, Number((zoom - 0.2).toFixed(2))))}
        >
          <ZoomOut size={13} />
        </button>
        <span className="mono toolbar-pct">{Math.round(zoom * 100)}%</span>
        <button
          type="button"
          className="toolbar-btn"
          title="+"
          onClick={() => onZoomChange(Math.min(2.4, Number((zoom + 0.2).toFixed(2))))}
        >
          <ZoomIn size={13} />
        </button>
        <button type="button" className="toolbar-btn" title="0" onClick={handleResetView}>
          <Maximize2 size={12} /> {t.resetView}
        </button>
        {zoom > 1.0 && (
          <span className="mono toolbar-hint">
            <Move size={11} style={{ verticalAlign: "middle", marginRight: 3 }} />
            {t.dragHint}
          </span>
        )}
      </div>

      <div
        className={`viewer-canvas ${zoom > 1.0 ? "can-pan" : ""} ${isDragging ? "dragging" : ""}`}
        onWheel={handleWheel}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onDoubleClick={handleResetView}
      >
        <div
          className="doc-stage"
          style={{
            transform: `translate3d(${pan.x}px, ${pan.y}px, 0) scale(${zoom})`,
            transformOrigin: "top center",
          }}
        >
          <img
            src={`/api/runs/${run.run_id}/pages/${currentPage}`}
            alt={`${run.filename} page ${currentPage}`}
            draggable={false}
          />

          {isStreaming && (
            <>
              <div className="scan-veil" />
              <div className="scan-trail" />
              <div className="scan-laser" />
              <span className="hud-corner tl" />
              <span className="hud-corner tr" />
              <span className="hud-corner bl" />
              <span className="hud-corner br" />
            </>
          )}

          <svg className="bbox-overlay" viewBox="0 0 1000 1000" preserveAspectRatio="none">
            {run.line_items.length > 1 &&
              run.line_items.map((item) => {
                if (!item.bbox || item.bbox.page !== currentPage) return null;
                const isRowFocused = highlightedRowNo === item.line_no;
                const isRowErr = item.status === "error";
                const stroke = isRowErr ? "#e11d48" : isRowFocused ? "#0284c7" : "#0d9488";
                const fill = isRowFocused
                  ? "rgba(2, 132, 199, 0.22)"
                  : isRowErr
                  ? "rgba(225, 29, 72, 0.14)"
                  : "rgba(13, 148, 136, 0.06)";
                return (
                  <rect
                    key={`row-${item.line_no}`}
                    x={item.bbox.x0 * 1000 - 4}
                    y={item.bbox.y0 * 1000 - 3}
                    width={(item.bbox.x1 - item.bbox.x0) * 1000 + 8}
                    height={(item.bbox.y1 - item.bbox.y0) * 1000 + 6}
                    fill={fill}
                    stroke={stroke}
                    strokeWidth={isRowFocused ? 3.5 : 1.6}
                    strokeDasharray={isRowFocused ? undefined : "5 3"}
                    rx={3}
                    style={{
                      filter: isRowFocused || isRowErr ? `drop-shadow(0 0 6px ${stroke})` : "none",
                      pointerEvents: "none",
                    }}
                  />
                );
              })}
            {run.fields.map((f) => {
              if (!f.bbox || f.bbox.page !== currentPage) return null;
              const isFocused = highlightedKeys.includes(f.key) || activePopoverKey === f.key;
              const hasIssue = issueFieldSet.has(f.key);
              const isLowConf = f.confidence < 0.85 && f.source !== "human_override";
              const stroke = hasIssue
                ? "#e11d48"
                : isLowConf
                ? "#d97706"
                : isFocused
                ? "#0284c7"
                : "#059669";
              const fill = isFocused
                ? "rgba(2, 132, 199, 0.2)"
                : hasIssue
                ? "rgba(225, 29, 72, 0.14)"
                : isLowConf
                ? "rgba(217, 119, 6, 0.16)"
                : "rgba(5, 150, 105, 0.08)";
              const localLabel = localizeField(f.key, f.label, lang);
              return (
                <rect
                  key={f.key}
                  className="bbox-rect"
                  x={f.bbox.x0 * 1000 - 3}
                  y={f.bbox.y0 * 1000 - 3}
                  width={(f.bbox.x1 - f.bbox.x0) * 1000 + 6}
                  height={(f.bbox.y1 - f.bbox.y0) * 1000 + 6}
                  fill={fill}
                  stroke={stroke}
                  strokeWidth={isFocused ? 4 : 2}
                  rx={3}
                  style={{
                    cursor: "pointer",
                    filter: isFocused
                      ? `drop-shadow(0 0 7px ${stroke})`
                      : hasIssue
                      ? `drop-shadow(0 0 4px ${stroke})`
                      : "none",
                  }}
                  onMouseEnter={() => onFocusFields([f.key])}
                  onMouseLeave={() => {
                    if (!activePopoverKey) onClearFocus();
                  }}
                  onClick={(e) => openPopover(f, e)}
                >
                  <title>
                    {localLabel}: {fieldEdits[f.key] ?? f.value} ({Math.round(f.confidence * 100)}%)
                  </title>
                </rect>
              );
            })}

            {focusedField?.bbox &&
              (() => {
                const pillW = 240;
                const boxRight = focusedField.bbox.x1 * 1000 + 10;
                const fitsRight = boxRight + pillW <= 990;
                const pillX = fitsRight
                  ? boxRight
                  : Math.max(8, focusedField.bbox.x0 * 1000 - pillW - 10);
                const pillY = Math.max(
                  6,
                  Math.min(
                    970,
                    ((focusedField.bbox.y0 + focusedField.bbox.y1) / 2) * 1000 - 11
                  )
                );
                const labelTxt = `${localizeField(
                  focusedField.key,
                  focusedField.label,
                  lang
                )}: ${fieldEdits[focusedField.key] ?? focusedField.value}`.slice(0, 26);
                return (
                  <g pointerEvents="none">
                    <rect
                      x={pillX}
                      y={pillY}
                      width={pillW}
                      height={22}
                      rx={5}
                      fill="#0f172a"
                      fillOpacity={0.94}
                      stroke="#38bdf8"
                      strokeWidth={1.2}
                    />
                    <text
                      x={pillX + 8}
                      y={pillY + 15}
                      fill="#e0f2fe"
                      fontSize={12}
                      fontWeight={600}
                    >
                      {labelTxt}
                    </text>
                  </g>
                );
              })()}
          </svg>

          {activePopoverField && (
            <form
              ref={popoverRef}
              className="bbox-popover"
              style={popoverStyle}
              onSubmit={commitPopover}
              onClick={(e) => e.stopPropagation()}
            >
              <div className="row-between" style={{ marginBottom: 6 }}>
                <strong style={{ fontSize: 12.5, color: "var(--text-strong)" }}>
                  {localizeField(activePopoverField.key, activePopoverField.label, lang)}
                </strong>
                <button
                  type="button"
                  className="popover-close"
                  onClick={() => setActivePopoverKey(null)}
                  aria-label="Close popover"
                >
                  <X size={13} />
                </button>
              </div>

              <div className="row-between" style={{ marginBottom: 7, fontSize: 10.5 }}>
                <span className="badge badge-cyan">
                  <Cpu size={10} style={{ marginRight: 4 }} />
                  {localizeSource(activePopoverField.source, lang)}
                </span>
                <span
                  className="mono"
                  style={{
                    color: activePopoverField.confidence < 0.85 ? "var(--warn-text)" : "var(--ok-text)",
                  }}
                >
                  {Math.round(activePopoverField.confidence * 100)}% {t.confLabel}
                </span>
              </div>

              <div className="conf-track">
                <div
                  className="conf-fill"
                  style={{
                    width: `${Math.round(activePopoverField.confidence * 100)}%`,
                    background:
                      activePopoverField.confidence < 0.85
                        ? "linear-gradient(90deg, #d97706, #fbbf24)"
                        : "linear-gradient(90deg, #059669, #34d399)",
                  }}
                />
              </div>

              {canEdit ? (
                <div style={{ display: "flex", gap: 6, marginTop: 9 }}>
                  <input
                    ref={inputRef}
                    className="field-input"
                    value={draftVal}
                    onChange={(e) => setDraftVal(e.target.value)}
                  />
                  <button type="submit" className="btn btn-primary" style={{ padding: "4px 9px" }}>
                    <Check size={13} /> {t.applyBtn}
                  </button>
                </div>
              ) : (
                <div
                  className="mono"
                  style={{
                    marginTop: 8,
                    padding: "5px 8px",
                    borderRadius: 6,
                    background: "var(--surface-subtle)",
                    color: "var(--text)",
                  }}
                >
                  {fieldEdits[activePopoverField.key] ?? activePopoverField.value} {t.lockedSuffix}
                </div>
              )}
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
