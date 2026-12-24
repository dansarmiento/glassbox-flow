import { useState, type ReactElement, type ReactNode } from "react";
import { BarChart3, Check, Copy, Globe2, Table2 } from "lucide-react";
import type { KpiTone, RichVisualArtifact } from "../../contracts/generated";
import { ArtifactCardHeader, LineageValue } from "./displayMeta";
import type { ArtifactRendererProps } from "./types";

const HEX_COLOR_RE = /^#[0-9A-Fa-f]{6}$/;
const BANNED_LEGACY_PORTS = new Set(["5000", "5432", "6006", "18080", "8080"]);
const OBSIDIAN_PALETTE = [
  "#22D3EE",
  "#10B981",
  "#F59E0B",
  "#60A5FA",
  "#A78BFA",
  "#EF4444",
] as const;

const SUPPRESSED_MARKER = "<10 (Suppressed)";

const KPI_TONE_STYLES: Readonly<Record<KpiTone, string>> = {
  neutral: "border-[#243047] bg-[#1A2234] text-slate-100",
  positive: "border-[#10B981]/50 bg-[#10B981]/10 text-[#10B981]",
  warning: "border-[#F59E0B]/60 bg-[#F59E0B]/10 text-[#F59E0B]",
  critical: "border-[#EF4444]/60 bg-[#EF4444]/10 text-[#EF4444]",
};

function isPlainRecord(val: unknown): val is Record<string, unknown> {
  return typeof val === "object" && val !== null && !Array.isArray(val);
}

function safeNum(val: number, fallback = 0): number {
  return Number.isFinite(val) ? Number(val.toFixed(2)) : fallback;
}

function sanitizeColor(candidate: unknown, fallback: string): string {
  if (typeof candidate === "string") {
    const trimmed = candidate.trim();
    if (HEX_COLOR_RE.test(trimmed)) {
      return trimmed;
    }
  }
  return fallback;
}

function sanitizeLinkHref(rawHref: string): string | null {
  const trimmed = rawHref.trim();
  if (trimmed.length === 0 || trimmed.startsWith("//")) {
    return null;
  }
  // Reject control characters
  if (/[\u0000-\u001F\u007F]/.test(trimmed)) {
    return null;
  }
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return null;
    }
    if (parsed.username !== "" || parsed.password !== "") {
      return null;
    }
    if (parsed.port !== "" && BANNED_LEGACY_PORTS.has(parsed.port)) {
      return null;
    }
    return parsed.toString();
  } catch {
    return null;
  }
}

function parseJsonSpec(
  spec: Readonly<Record<string, unknown>> | string,
): Record<string, unknown> | null {
  if (isPlainRecord(spec)) {
    return spec;
  }
  if (typeof spec === "string") {
    try {
      const parsed: unknown = JSON.parse(spec);
      return isPlainRecord(parsed) ? parsed : null;
    } catch {
      return null;
    }
  }
  return null;
}

function toFiniteNumber(val: unknown): number | null {
  if (typeof val === "number") {
    return Number.isFinite(val) ? val : null;
  }
  if (typeof val === "string" && val.trim().length > 0) {
    const parsed = Number(val);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function formatAxisTick(val: number): string {
  if (!Number.isFinite(val)) {
    return "0";
  }
  if (Math.abs(val) >= 1000) {
    return Math.round(val).toLocaleString("en-US");
  }
  return Number.isInteger(val) ? String(val) : val.toFixed(1);
}

function truncateLabel(text: string, maxLen = 18): string {
  if (text.length <= maxLen) {
    return text;
  }
  return `${text.slice(0, maxLen - 1)}…`;
}

// ---------------------------------------------------------------------------
// 1. Plotly JSON 2D Declarative SVG Renderer
// ---------------------------------------------------------------------------

interface ParsedPlotlyTrace {
  readonly index: number;
  readonly type: string;
  readonly name: string;
  readonly xaxis: string;
  readonly yaxis: string;
  readonly mode: string;
  readonly hole: number;
  readonly x: readonly unknown[];
  readonly y: readonly unknown[];
  readonly labels: readonly unknown[];
  readonly values: readonly unknown[];
  readonly markerColors: readonly string[];
  readonly singleColor: string;
}

function parsePlotlyTrace(raw: unknown, index: number): ParsedPlotlyTrace | null {
  if (!isPlainRecord(raw)) {
    return null;
  }
  const type = typeof raw.type === "string" ? raw.type.toLowerCase() : "scatter";
  const name =
    typeof raw.name === "string" && raw.name.trim().length > 0
      ? raw.name.trim()
      : `Trace ${index + 1}`;
  const xaxis = typeof raw.xaxis === "string" ? raw.xaxis : "x";
  const yaxis = typeof raw.yaxis === "string" ? raw.yaxis : "y";
  const mode = typeof raw.mode === "string" ? raw.mode : "lines+markers";
  const rawHole = toFiniteNumber(raw.hole);
  const hole =
    rawHole !== null ? Math.min(0.75, Math.max(0, rawHole)) : 0.42;

  const defaultColor = OBSIDIAN_PALETTE[index % OBSIDIAN_PALETTE.length] ?? "#22D3EE";
  const marker = isPlainRecord(raw.marker) ? raw.marker : null;
  const lineObj = isPlainRecord(raw.line) ? raw.line : null;

  let singleColor: string = defaultColor;
  let markerColors: string[] = [];

  if (marker && Array.isArray(marker.color)) {
    markerColors = marker.color.map((c, cIdx) =>
      sanitizeColor(
        c,
        OBSIDIAN_PALETTE[cIdx % OBSIDIAN_PALETTE.length] ?? defaultColor,
      ),
    );
    singleColor = markerColors[0] ?? defaultColor;
  } else if (marker && typeof marker.color === "string") {
    singleColor = sanitizeColor(marker.color, defaultColor);
  } else if (lineObj && typeof lineObj.color === "string") {
    singleColor = sanitizeColor(lineObj.color, defaultColor);
  }

  return {
    index,
    type,
    name,
    xaxis,
    yaxis,
    mode,
    hole,
    x: Array.isArray(raw.x) ? raw.x : [],
    y: Array.isArray(raw.y) ? raw.y : [],
    labels: Array.isArray(raw.labels) ? raw.labels : [],
    values: Array.isArray(raw.values) ? raw.values : [],
    markerColors,
    singleColor,
  };
}

function extractLayoutTitle(layout: Record<string, unknown> | null): string | null {
  if (!layout) {
    return null;
  }
  if (typeof layout.title === "string" && layout.title.trim().length > 0) {
    return layout.title.trim();
  }
  if (isPlainRecord(layout.title) && typeof layout.title.text === "string") {
    const trimmed = layout.title.text.trim();
    return trimmed.length > 0 ? trimmed : null;
  }
  return null;
}

function PlotlyFallbackTable({
  traces,
  reason,
}: {
  readonly traces: readonly ParsedPlotlyTrace[];
  readonly reason: string;
}): ReactElement {
  return (
    <div
      data-testid="rich-visual-plotly-fallback"
      className="min-w-0 space-y-2 rounded-md border border-[#243047] bg-[#090D14] p-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-[#F59E0B]">
          Declarative Fallback Summary
        </span>
        <span className="text-[11px] text-slate-400">{reason}</span>
      </div>

      {traces.length > 0 ? (
        <div className="overflow-x-auto rounded border border-[#243047]">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="bg-[#1A2234] font-mono text-[11px] text-slate-300">
              <tr>
                <th className="border-b border-[#243047] px-2.5 py-1.5">#</th>
                <th className="border-b border-[#243047] px-2.5 py-1.5">Name</th>
                <th className="border-b border-[#243047] px-2.5 py-1.5">Type</th>
                <th className="border-b border-[#243047] px-2.5 py-1.5 text-right">
                  Points
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#243047]/70 bg-[#111827] font-mono">
              {traces.map((t) => {
                const count = Math.max(t.x.length, t.y.length, t.values.length);
                return (
                  <tr key={`fb-${t.index}`}>
                    <td className="px-2.5 py-1.5 tabular-nums text-slate-400">
                      {t.index + 1}
                    </td>
                    <td className="px-2.5 py-1.5 text-slate-200">{t.name}</td>
                    <td className="px-2.5 py-1.5 text-[#22D3EE]">{t.type}</td>
                    <td className="px-2.5 py-1.5 text-right tabular-nums text-slate-300">
                      {count}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="font-mono text-xs text-slate-400">
          No renderable Plotly traces present in spec.
        </p>
      )}
    </div>
  );
}

function renderBarPanel(
  traces: readonly ParsedPlotlyTrace[],
  panelTitle: string,
  panelKey: string,
): ReactElement {
  // Collect ordered category labels across traces in this panel
  const categories: string[] = [];
  const categoryIndex = new Map<string, number>();

  for (const trace of traces) {
    const count = Math.max(trace.x.length, trace.y.length);
    for (let i = 0; i < count; i += 1) {
      const cat =
        trace.x[i] !== undefined && trace.x[i] !== null
          ? String(trace.x[i])
          : `#${i + 1}`;
      if (!categoryIndex.has(cat)) {
        categoryIndex.set(cat, categories.length);
        categories.push(cat);
      }
    }
  }

  const allValues: number[] = [];
  for (const trace of traces) {
    for (const rawY of trace.y) {
      const n = toFiniteNumber(rawY);
      if (n !== null) {
        allValues.push(n);
      }
    }
  }

  const rawMin = allValues.length > 0 ? Math.min(0, ...allValues) : 0;
  const rawMax = allValues.length > 0 ? Math.max(0, ...allValues) : 1;
  const span = rawMax - rawMin;
  const yMin = span === 0 ? (rawMin === 0 ? 0 : rawMin - Math.abs(rawMin) * 0.2) : rawMin;
  const yMax = span === 0 ? (rawMax === 0 ? 1 : rawMax * 1.2) : rawMax * 1.12;
  const effectiveSpan = yMax - yMin || 1;

  const width = 400;
  const height = 210;
  const padLeft = 48;
  const padRight = 18;
  const padTop = 26;
  const padBottom = 42;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  const toY = (v: number): number =>
    safeNum(padTop + ((yMax - v) / effectiveSpan) * plotH);
  const zeroY = toY(0);

  const catCount = Math.max(1, categories.length);
  const groupW = plotW / catCount;
  const traceCount = Math.max(1, traces.length);
  const barGap = 4;
  const innerGroupW = groupW * 0.68;
  const barW = Math.max(
    8,
    Math.min(64, (innerGroupW - barGap * (traceCount - 1)) / traceCount),
  );
  const totalBarsW = barW * traceCount + barGap * (traceCount - 1);

  const ticks = [0, 0.5, 1].map((t) => yMin + t * effectiveSpan);

  return (
    <div
      key={panelKey}
      className="min-w-0 rounded-md border border-[#243047] bg-[#090D14] p-2.5 space-y-1.5"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-mono text-[11px] font-semibold text-slate-200 truncate">
          {panelTitle}
        </span>
        {traces.length > 1 && (
          <div className="flex flex-wrap items-center gap-2 text-[10px] text-slate-400">
            {traces.map((t) => (
              <span key={`lg-${t.index}`} className="inline-flex items-center gap-1">
                <span
                  className="inline-block h-2 w-2 rounded-xs"
                  style={{ backgroundColor: t.singleColor }}
                />
                <span>{t.name}</span>
              </span>
            ))}
          </div>
        )}
      </div>

      <svg
        role="img"
        aria-label={`Bar chart: ${panelTitle}`}
        viewBox={`0 0 ${width} ${height}`}
        className="w-full h-auto block"
      >
        <rect x="0" y="0" width={width} height={height} fill="#111827" rx="4" />

        {/* Horizontal gridlines + Y ticks */}
        {ticks.map((tickVal, idx) => {
          const y = toY(tickVal);
          return (
            <g key={`yt-${idx}`}>
              <line
                x1={padLeft}
                y1={y}
                x2={width - padRight}
                y2={y}
                stroke="#243047"
                strokeWidth="1"
                strokeDasharray="3 3"
              />
              <text
                x={padLeft - 6}
                y={safeNum(y + 3)}
                textAnchor="end"
                fill="#94A3B8"
                fontSize="10"
                fontFamily="JetBrains Mono, monospace"
              >
                {formatAxisTick(tickVal)}
              </text>
            </g>
          );
        })}

        {/* Zero baseline */}
        <line
          x1={padLeft}
          y1={zeroY}
          x2={width - padRight}
          y2={zeroY}
          stroke="#243047"
          strokeWidth="1.5"
        />

        {/* Category bars */}
        {categories.map((cat, catIdx) => {
          const groupCenterX = padLeft + catIdx * groupW + groupW / 2;
          const groupStartX = groupCenterX - totalBarsW / 2;

          return (
            <g key={`cat-${catIdx}`}>
              {traces.map((trace, tIdx) => {
                // Find matching point for this category
                let matchedIdx = -1;
                for (let pIdx = 0; pIdx < trace.y.length; pIdx += 1) {
                  const pCat =
                    trace.x[pIdx] !== undefined && trace.x[pIdx] !== null
                      ? String(trace.x[pIdx])
                      : `#${pIdx + 1}`;
                  if (pCat === cat) {
                    matchedIdx = pIdx;
                    break;
                  }
                }
                if (matchedIdx === -1) {
                  return null;
                }

                const numericVal = toFiniteNumber(trace.y[matchedIdx]);
                if (numericVal === null) {
                  return null;
                }

                const valY = toY(numericVal);
                const topY = Math.min(valY, zeroY);
                const barH = Math.max(2, Math.abs(zeroY - valY));
                const bx = safeNum(groupStartX + tIdx * (barW + barGap));
                const fill =
                  trace.markerColors[matchedIdx] ?? trace.singleColor;
                const strokeColor =
                  fill.toUpperCase() === "#243047" ? "#F59E0B" : fill;

                return (
                  <g key={`b-${trace.index}-${catIdx}`}>
                    <rect
                      x={bx}
                      y={safeNum(topY)}
                      width={safeNum(barW)}
                      height={safeNum(barH)}
                      rx="3"
                      fill={fill}
                      stroke={strokeColor}
                      strokeWidth="1"
                    />
                    <text
                      x={safeNum(bx + barW / 2)}
                      y={safeNum(topY - 6)}
                      textAnchor="middle"
                      fill="#E2E8F0"
                      fontSize="10"
                      fontWeight="600"
                      fontFamily="JetBrains Mono, monospace"
                    >
                      {formatAxisTick(numericVal)}
                    </text>
                  </g>
                );
              })}

              <text
                x={safeNum(groupCenterX)}
                y={height - 14}
                textAnchor="middle"
                fill="#CBD5E1"
                fontSize="10"
                fontFamily="Inter, sans-serif"
              >
                {truncateLabel(cat, 16)}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

function renderScatterPanel(
  traces: readonly ParsedPlotlyTrace[],
  panelTitle: string,
  panelKey: string,
): ReactElement {
  const width = 400;
  const height = 210;
  const padLeft = 48;
  const padRight = 18;
  const padTop = 24;
  const padBottom = 38;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  interface ScatterPt {
    readonly x: number;
    readonly y: number;
    readonly label: string;
  }

  // Detect numeric vs categorical X
  const series = traces.map((trace) => {
    const pts: ScatterPt[] = [];
    const len = Math.max(trace.x.length, trace.y.length);
    for (let i = 0; i < len; i += 1) {
      const yNum = toFiniteNumber(trace.y[i]);
      if (yNum === null) {
        continue;
      }
      const xRaw = trace.x[i];
      const xNum = toFiniteNumber(xRaw);
      pts.push({
        x: xNum !== null ? xNum : i,
        y: yNum,
        label: xRaw !== undefined && xRaw !== null ? String(xRaw) : String(i),
      });
    }
    return { trace, pts };
  });

  const allX = series.flatMap((s) => s.pts.map((p) => p.x));
  const allY = series.flatMap((s) => s.pts.map((p) => p.y));

  const minX = allX.length > 0 ? Math.min(...allX) : 0;
  const maxX = allX.length > 0 ? Math.max(...allX) : 1;
  const minY = allY.length > 0 ? Math.min(...allY) : 0;
  const maxY = allY.length > 0 ? Math.max(...allY) : 1;

  const spanX = maxX - minX;
  const spanY = maxY - minY;

  const toX = (v: number): number =>
    spanX === 0
      ? safeNum(padLeft + plotW / 2)
      : safeNum(padLeft + ((v - minX) / spanX) * plotW);
  const toY = (v: number): number =>
    spanY === 0
      ? safeNum(padTop + plotH / 2)
      : safeNum(padTop + ((maxY - v) / spanY) * plotH);

  const yTicks =
    spanY === 0 ? [minY] : [minY, minY + spanY / 2, maxY];

  return (
    <div
      key={panelKey}
      className="min-w-0 rounded-md border border-[#243047] bg-[#090D14] p-2.5 space-y-1.5"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-mono text-[11px] font-semibold text-slate-200 truncate">
          {panelTitle}
        </span>
        <div className="flex flex-wrap items-center gap-2 text-[10px] text-slate-400">
          {series.map(({ trace }) => (
            <span
              key={`slg-${trace.index}`}
              className="inline-flex items-center gap-1"
            >
              <span
                className="inline-block h-2 w-2 rounded-full"
                style={{ backgroundColor: trace.singleColor }}
              />
              <span>{trace.name}</span>
            </span>
          ))}
        </div>
      </div>

      <svg
        role="img"
        aria-label={`Scatter chart: ${panelTitle}`}
        viewBox={`0 0 ${width} ${height}`}
        className="w-full h-auto block"
      >
        <rect x="0" y="0" width={width} height={height} fill="#111827" rx="4" />

        {yTicks.map((tv, idx) => {
          const y = toY(tv);
          return (
            <g key={`sy-${idx}`}>
              <line
                x1={padLeft}
                y1={y}
                x2={width - padRight}
                y2={y}
                stroke="#243047"
                strokeWidth="1"
                strokeDasharray="3 3"
              />
              <text
                x={padLeft - 6}
                y={safeNum(y + 3)}
                textAnchor="end"
                fill="#94A3B8"
                fontSize="10"
                fontFamily="JetBrains Mono, monospace"
              >
                {formatAxisTick(tv)}
              </text>
            </g>
          );
        })}

        <line
          x1={padLeft}
          y1={height - padBottom}
          x2={width - padRight}
          y2={height - padBottom}
          stroke="#243047"
          strokeWidth="1.5"
        />

        {series.map(({ trace, pts }) => {
          const showLines = trace.mode.includes("lines") && pts.length > 1;
          const showMarkers = trace.mode.includes("markers") || pts.length === 1;
          const polyPoints = pts
            .map((p) => `${toX(p.x)},${toY(p.y)}`)
            .join(" ");

          return (
            <g key={`sc-${trace.index}`}>
              {showLines && (
                <polyline
                  points={polyPoints}
                  fill="none"
                  stroke={trace.singleColor}
                  strokeWidth="2"
                />
              )}
              {showMarkers &&
                pts.map((p, idx) => (
                  <circle
                    key={`pt-${trace.index}-${idx}`}
                    cx={toX(p.x)}
                    cy={toY(p.y)}
                    r="4"
                    fill={trace.markerColors[idx] ?? trace.singleColor}
                    stroke="#090D14"
                    strokeWidth="1.5"
                  />
                ))}
            </g>
          );
        })}

        {series[0]?.pts.slice(0, 6).map((p, idx) => (
          <text
            key={`sx-${idx}`}
            x={toX(p.x)}
            y={height - 14}
            textAnchor="middle"
            fill="#94A3B8"
            fontSize="10"
            fontFamily="JetBrains Mono, monospace"
          >
            {truncateLabel(p.label, 10)}
          </text>
        ))}
      </svg>
    </div>
  );
}

function renderPiePanel(
  trace: ParsedPlotlyTrace,
  panelKey: string,
): ReactElement {
  const slices: { readonly label: string; readonly value: number; readonly color: string }[] = [];
  const len = Math.max(trace.labels.length, trace.values.length);
  for (let i = 0; i < len; i += 1) {
    const val = toFiniteNumber(trace.values[i]);
    if (val === null || val < 0) {
      continue;
    }
    const label =
      trace.labels[i] !== undefined && trace.labels[i] !== null
        ? String(trace.labels[i])
        : `Slice ${i + 1}`;
    const color =
      trace.markerColors[i] ??
      OBSIDIAN_PALETTE[i % OBSIDIAN_PALETTE.length] ??
      "#22D3EE";
    slices.push({ label, value: val, color });
  }

  const total = slices.reduce((acc, s) => acc + s.value, 0);
  const cx = 105;
  const cy = 105;
  const outerR = 78;
  const innerR = safeNum(outerR * trace.hole);

  let cumulativeAngle = -Math.PI / 2;

  return (
    <div
      key={panelKey}
      className="min-w-0 rounded-md border border-[#243047] bg-[#090D14] p-3 space-y-2"
    >
      <div className="font-mono text-[11px] font-semibold text-slate-200">
        {trace.name}
      </div>

      <div className="flex flex-wrap items-center gap-4">
        <svg
          role="img"
          aria-label={`Pie chart: ${trace.name}`}
          viewBox="0 0 210 210"
          className="h-44 w-44 shrink-0"
        >
          {total <= 0 ? (
            <circle
              cx={cx}
              cy={cy}
              r={outerR}
              fill="none"
              stroke="#243047"
              strokeWidth="16"
            />
          ) : (
            slices.map((slice, idx) => {
              if (slice.value <= 0) {
                return null;
              }
              const fraction = slice.value / total;
              if (fraction >= 0.9999) {
                return (
                  <g key={`pie-full-${idx}`}>
                    <circle cx={cx} cy={cy} r={outerR} fill={slice.color} />
                    {innerR > 0 && (
                      <circle cx={cx} cy={cy} r={innerR} fill="#090D14" />
                    )}
                  </g>
                );
              }
              const startAngle = cumulativeAngle;
              const endAngle = startAngle + fraction * Math.PI * 2;
              cumulativeAngle = endAngle;
              const largeArc = fraction > 0.5 ? 1 : 0;

              const x1 = safeNum(cx + outerR * Math.cos(startAngle));
              const y1 = safeNum(cy + outerR * Math.sin(startAngle));
              const x2 = safeNum(cx + outerR * Math.cos(endAngle));
              const y2 = safeNum(cy + outerR * Math.sin(endAngle));

              const d =
                innerR > 0
                  ? [
                      `M ${x1} ${y1}`,
                      `A ${outerR} ${outerR} 0 ${largeArc} 1 ${x2} ${y2}`,
                      `L ${safeNum(cx + innerR * Math.cos(endAngle))} ${safeNum(cy + innerR * Math.sin(endAngle))}`,
                      `A ${innerR} ${innerR} 0 ${largeArc} 0 ${safeNum(cx + innerR * Math.cos(startAngle))} ${safeNum(cy + innerR * Math.sin(startAngle))}`,
                      "Z",
                    ].join(" ")
                  : `M ${cx} ${cy} L ${x1} ${y1} A ${outerR} ${outerR} 0 ${largeArc} 1 ${x2} ${y2} Z`;

              return (
                <path
                  key={`pie-${idx}`}
                  d={d}
                  fill={slice.color}
                  stroke="#090D14"
                  strokeWidth="1.5"
                />
              );
            })
          )}
          <text
            x={cx}
            y={safeNum(cy + 4)}
            textAnchor="middle"
            fill="#E2E8F0"
            fontSize="12"
            fontWeight="600"
            fontFamily="JetBrains Mono, monospace"
          >
            {formatAxisTick(total)}
          </text>
        </svg>

        <ul className="min-w-0 flex-1 space-y-1.5 font-mono text-xs">
          {slices.map((slice, idx) => {
            const pct = total > 0 ? ((slice.value / total) * 100).toFixed(1) : "0.0";
            return (
              <li
                key={`plg-${idx}`}
                className="flex items-center justify-between gap-2 rounded border border-[#243047] bg-[#111827] px-2 py-1"
              >
                <span className="inline-flex items-center gap-1.5 min-w-0">
                  <span
                    className="h-2.5 w-2.5 shrink-0 rounded-xs"
                    style={{ backgroundColor: slice.color }}
                  />
                  <span className="truncate text-slate-200">{slice.label}</span>
                </span>
                <span className="shrink-0 tabular-nums text-slate-300">
                  {formatAxisTick(slice.value)}{" "}
                  <span className="text-slate-500">({pct}%)</span>
                </span>
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}

function PlotlyJsonSubRenderer({
  spec,
}: {
  readonly spec: Readonly<Record<string, unknown>> | string;
}): ReactElement {
  const parsed = parseJsonSpec(spec);
  if (!parsed || !Array.isArray(parsed.data)) {
    return (
      <div data-testid="rich-visual-plotly" className="min-w-0">
        <PlotlyFallbackTable
          traces={[]}
          reason="Spec does not contain a valid Plotly data array."
        />
      </div>
    );
  }

  const traces = parsed.data
    .map((entry, idx) => parsePlotlyTrace(entry, idx))
    .filter((t): t is ParsedPlotlyTrace => t !== null);

  if (traces.length === 0) {
    return (
      <div data-testid="rich-visual-plotly" className="min-w-0">
        <PlotlyFallbackTable traces={[]} reason="Plotly data array is empty." />
      </div>
    );
  }

  const supportedTypes = new Set(["bar", "scatter", "pie"]);
  const unsupported = traces.filter((t) => !supportedTypes.has(t.type));
  if (unsupported.length > 0) {
    return (
      <div data-testid="rich-visual-plotly" className="min-w-0">
        <PlotlyFallbackTable
          traces={traces}
          reason={`Unsupported trace type (${unsupported.map((u) => u.type).join(", ")}); showing declarative summary.`}
        />
      </div>
    );
  }

  const layout = isPlainRecord(parsed.layout) ? parsed.layout : null;
  const layoutTitle = extractLayoutTitle(layout);

  // Group traces into panels by (xaxis, yaxis) or separate pie traces
  const panels = new Map<string, ParsedPlotlyTrace[]>();
  for (const trace of traces) {
    const key =
      trace.type === "pie"
        ? `pie-${trace.index}`
        : `${trace.xaxis}:${trace.yaxis}`;
    const existing = panels.get(key);
    if (existing) {
      existing.push(trace);
    } else {
      panels.set(key, [trace]);
    }
  }

  const gridObj = layout && isPlainRecord(layout.grid) ? layout.grid : null;
  const gridCols = toFiniteNumber(gridObj?.columns) ?? panels.size;
  const useTwoColGrid = panels.size > 1 && gridCols >= 2;

  return (
    <div data-testid="rich-visual-plotly" className="min-w-0 space-y-2.5">
      {layoutTitle && (
        <div className="text-xs font-semibold text-slate-200 px-0.5">
          {layoutTitle}
        </div>
      )}

      <div
        className={`grid gap-3 min-w-0 ${
          useTwoColGrid ? "grid-cols-1 md:grid-cols-2" : "grid-cols-1"
        }`}
      >
        {Array.from(panels.entries()).map(([panelKey, panelTraces]) => {
          const first = panelTraces[0];
          if (!first) {
            return null;
          }
          if (first.type === "pie") {
            return renderPiePanel(first, panelKey);
          }
          if (panelTraces.every((t) => t.type === "bar")) {
            return renderBarPanel(
              panelTraces,
              panelTraces.length === 1 ? first.name : panelTraces.map((t) => t.name).join(" vs "),
              panelKey,
            );
          }
          return renderScatterPanel(
            panelTraces,
            panelTraces.length === 1 ? first.name : panelTraces.map((t) => t.name).join(" / "),
            panelKey,
          );
        })}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// 2. GeoJSON 2D SVG Map Sub-Renderer
// ---------------------------------------------------------------------------

type LonLat = readonly [number, number];

interface NormalizedGeoFeature {
  readonly id: string;
  readonly geometryType: string;
  readonly points: readonly LonLat[];
  readonly lines: readonly (readonly LonLat[])[];
  readonly polygons: readonly (readonly (readonly LonLat[])[])[];
  readonly properties: Readonly<Record<string, unknown>>;
  readonly color: string;
}

function parseLonLat(raw: unknown): LonLat | null {
  if (!Array.isArray(raw) || raw.length < 2) {
    return null;
  }
  const lon = toFiniteNumber(raw[0]);
  const lat = toFiniteNumber(raw[1]);
  if (lon === null || lat === null) {
    return null;
  }
  return [lon, lat];
}

function parseRing(raw: unknown): readonly LonLat[] {
  if (!Array.isArray(raw)) {
    return [];
  }
  return raw.map(parseLonLat).filter((p): p is LonLat => p !== null);
}

function extractFeatureFromGeometry(
  geometry: Record<string, unknown>,
  properties: Readonly<Record<string, unknown>>,
  id: string,
  index: number,
): NormalizedGeoFeature | null {
  const gType = typeof geometry.type === "string" ? geometry.type : "";
  const coords = geometry.coordinates;
  const fallbackColor =
    OBSIDIAN_PALETTE[index % OBSIDIAN_PALETTE.length] ?? "#22D3EE";
  const propColor = sanitizeColor(
    properties.color ?? properties.stroke ?? properties.fill,
    fallbackColor,
  );

  const points: LonLat[] = [];
  const lines: (readonly LonLat[])[] = [];
  const polygons: (readonly (readonly LonLat[])[])[] = [];

  if (gType === "Point") {
    const pt = parseLonLat(coords);
    if (pt) {
      points.push(pt);
    }
  } else if (gType === "MultiPoint" && Array.isArray(coords)) {
    for (const c of coords) {
      const pt = parseLonLat(c);
      if (pt) {
        points.push(pt);
      }
    }
  } else if (gType === "LineString") {
    const line = parseRing(coords);
    if (line.length >= 2) {
      lines.push(line);
    }
  } else if (gType === "MultiLineString" && Array.isArray(coords)) {
    for (const part of coords) {
      const line = parseRing(part);
      if (line.length >= 2) {
        lines.push(line);
      }
    }
  } else if (gType === "Polygon" && Array.isArray(coords)) {
    const rings = coords.map(parseRing).filter((r) => r.length >= 3);
    if (rings.length > 0) {
      polygons.push(rings);
    }
  } else if (gType === "MultiPolygon" && Array.isArray(coords)) {
    for (const poly of coords) {
      if (Array.isArray(poly)) {
        const rings = poly.map(parseRing).filter((r) => r.length >= 3);
        if (rings.length > 0) {
          polygons.push(rings);
        }
      }
    }
  } else {
    return null;
  }

  if (points.length === 0 && lines.length === 0 && polygons.length === 0) {
    return null;
  }

  return {
    id,
    geometryType: gType,
    points,
    lines,
    polygons,
    properties,
    color: propColor,
  };
}

function normalizeGeoJsonFeatures(
  spec: Readonly<Record<string, unknown>> | string,
): readonly NormalizedGeoFeature[] {
  const parsed = parseJsonSpec(spec);
  if (!parsed || typeof parsed.type !== "string") {
    return [];
  }

  if (parsed.type === "FeatureCollection" && Array.isArray(parsed.features)) {
    const out: NormalizedGeoFeature[] = [];
    parsed.features.forEach((rawFeat, idx) => {
      if (!isPlainRecord(rawFeat) || !isPlainRecord(rawFeat.geometry)) {
        return;
      }
      const props = isPlainRecord(rawFeat.properties) ? rawFeat.properties : {};
      const id =
        rawFeat.id !== undefined && rawFeat.id !== null
          ? String(rawFeat.id)
          : typeof props.name === "string"
            ? props.name
            : `feature-${idx + 1}`;
      const norm = extractFeatureFromGeometry(rawFeat.geometry, props, id, idx);
      if (norm) {
        out.push(norm);
      }
    });
    return out;
  }

  if (parsed.type === "Feature" && isPlainRecord(parsed.geometry)) {
    const props = isPlainRecord(parsed.properties) ? parsed.properties : {};
    const id =
      parsed.id !== undefined && parsed.id !== null
        ? String(parsed.id)
        : "feature-1";
    const norm = extractFeatureFromGeometry(parsed.geometry, props, id, 0);
    return norm ? [norm] : [];
  }

  // Raw Geometry
  const norm = extractFeatureFromGeometry(parsed, {}, "geometry-1", 0);
  return norm ? [norm] : [];
}

function GeoJsonMapSubRenderer({
  spec,
}: {
  readonly spec: Readonly<Record<string, unknown>> | string;
}): ReactElement {
  const features = normalizeGeoJsonFeatures(spec);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [hoveredId, setHoveredId] = useState<string | null>(null);

  if (features.length === 0) {
    return (
      <div
        data-testid="rich-visual-geojson"
        className="rounded-md border border-[#243047] bg-[#090D14] p-4 font-mono text-xs text-slate-400"
      >
        No valid finite GeoJSON geometries found in spec.
      </div>
    );
  }

  // Compute safe finite bounding box
  let minLon = Number.POSITIVE_INFINITY;
  let maxLon = Number.NEGATIVE_INFINITY;
  let minLat = Number.POSITIVE_INFINITY;
  let maxLat = Number.NEGATIVE_INFINITY;

  const visit = ([lon, lat]: LonLat): void => {
    if (lon < minLon) minLon = lon;
    if (lon > maxLon) maxLon = lon;
    if (lat < minLat) minLat = lat;
    if (lat > maxLat) maxLat = lat;
  };

  for (const feat of features) {
    feat.points.forEach(visit);
    feat.lines.forEach((line) => line.forEach(visit));
    feat.polygons.forEach((poly) => poly.forEach((ring) => ring.forEach(visit)));
  }

  // Guard zero-span bounding boxes cleanly
  if (maxLon === minLon) {
    minLon -= 0.5;
    maxLon += 0.5;
  }
  if (maxLat === minLat) {
    minLat -= 0.5;
    maxLat += 0.5;
  }

  const lonSpan = maxLon - minLon || 1;
  const latSpan = maxLat - minLat || 1;

  const width = 640;
  const height = 300;
  const pad = 28;
  const innerW = width - pad * 2;
  const innerH = height - pad * 2;

  const scale = Math.min(innerW / lonSpan, innerH / latSpan);
  const offsetX = pad + (innerW - lonSpan * scale) / 2;
  const offsetY = pad + (innerH - latSpan * scale) / 2;

  const project = ([lon, lat]: LonLat): readonly [number, number] => [
    safeNum(offsetX + (lon - minLon) * scale),
    safeNum(offsetY + (maxLat - lat) * scale),
  ];

  const activeFeatureId = selectedId ?? hoveredId ?? features[0]?.id ?? null;
  const activeFeature =
    features.find((f) => f.id === activeFeatureId) ?? features[0] ?? null;

  return (
    <div data-testid="rich-visual-geojson" className="min-w-0 space-y-2.5">
      <div className="overflow-hidden rounded-md border border-[#243047] bg-[#090D14]">
        <svg
          role="img"
          aria-label={`GeoJSON 2D map with ${features.length} features`}
          viewBox="0 0 640 300"
          className="w-full h-auto block"
        >
          <rect x="0" y="0" width="640" height="300" fill="#090D14" />

          {/* Graticule hairlines */}
          {[0.25, 0.5, 0.75].map((r) => (
            <g key={`grat-${r}`}>
              <line
                x1={safeNum(width * r)}
                y1="10"
                x2={safeNum(width * r)}
                y2="290"
                stroke="#243047"
                strokeWidth="1"
                strokeDasharray="3 4"
              />
              <line
                x1="10"
                y1={safeNum(height * r)}
                x2="630"
                y2={safeNum(height * r)}
                stroke="#243047"
                strokeWidth="1"
                strokeDasharray="3 4"
              />
            </g>
          ))}

          {/* Features */}
          {features.map((feat) => {
            const isActive = feat.id === activeFeatureId;

            return (
              <g
                key={feat.id}
                data-feature-id={feat.id}
                onClick={() =>
                  setSelectedId((prev) => (prev === feat.id ? null : feat.id))
                }
                onMouseEnter={() => setHoveredId(feat.id)}
                onMouseLeave={() => setHoveredId(null)}
                className="cursor-pointer"
              >
                {feat.polygons.map((poly, pIdx) => {
                  const d = poly
                    .map((ring) => {
                      const cmds = ring.map((pt, idx) => {
                        const [px, py] = project(pt);
                        return `${idx === 0 ? "M" : "L"} ${px} ${py}`;
                      });
                      return `${cmds.join(" ")} Z`;
                    })
                    .join(" ");

                  return (
                    <path
                      key={`poly-${feat.id}-${pIdx}`}
                      d={d}
                      fill={feat.color}
                      fillOpacity={isActive ? "0.42" : "0.22"}
                      stroke={isActive ? "#F8FAFC" : feat.color}
                      strokeWidth={isActive ? "2" : "1.5"}
                    />
                  );
                })}

                {feat.lines.map((line, lIdx) => {
                  const d = line
                    .map((pt, idx) => {
                      const [px, py] = project(pt);
                      return `${idx === 0 ? "M" : "L"} ${px} ${py}`;
                    })
                    .join(" ");
                  return (
                    <path
                      key={`line-${feat.id}-${lIdx}`}
                      d={d}
                      fill="none"
                      stroke={isActive ? "#F8FAFC" : feat.color}
                      strokeWidth={isActive ? "3" : "2"}
                    />
                  );
                })}

                {feat.points.map((pt, ptIdx) => {
                  const [px, py] = project(pt);
                  return (
                    <circle
                      key={`pt-${feat.id}-${ptIdx}`}
                      cx={px}
                      cy={py}
                      r={isActive ? "7" : "5"}
                      fill={feat.color}
                      stroke={isActive ? "#F8FAFC" : "#090D14"}
                      strokeWidth="1.8"
                    />
                  );
                })}
              </g>
            );
          })}

          {/* Corner bounding box telemetry */}
          <text
            x="12"
            y="290"
            fill="#64748B"
            fontSize="10"
            fontFamily="JetBrains Mono, monospace"
          >
            {`lon [${minLon.toFixed(2)}, ${maxLon.toFixed(2)}] · lat [${minLat.toFixed(2)}, ${maxLat.toFixed(2)}]`}
          </text>
        </svg>
      </div>

      {/* Interactive Feature Properties Inspector (escaped React text only) */}
      {activeFeature && (
        <div
          data-testid="geojson-feature-inspector"
          className="rounded-md border border-[#243047] bg-[#1A2234]/75 p-2.5 space-y-1.5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 font-mono text-xs text-[#22D3EE]">
              <Globe2 className="h-3.5 w-3.5" aria-hidden="true" />
              <span className="font-semibold">{activeFeature.id}</span>
            </div>
            <span className="rounded border border-[#243047] bg-[#090D14] px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
              {activeFeature.geometryType}
            </span>
          </div>

          {Object.keys(activeFeature.properties).length > 0 ? (
            <div className="flex flex-wrap gap-1.5 font-mono text-[11px]">
              {Object.entries(activeFeature.properties).map(([k, v]) => (
                <span
                  key={k}
                  className="inline-flex items-center gap-1 rounded border border-[#243047] bg-[#090D14] px-2 py-0.5 text-slate-200"
                >
                  <span className="text-slate-400">{k}:</span>
                  <span>
                    {typeof v === "object" && v !== null
                      ? JSON.stringify(v)
                      : String(v)}
                  </span>
                </span>
              ))}
            </div>
          ) : (
            <p className="font-mono text-[11px] text-slate-500">
              No properties attached to feature.
            </p>
          )}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// 3. Markdown Pipe-Table Sub-Renderer (Strict Link & HTML Sanitization)
// ---------------------------------------------------------------------------

type CellAlign = "left" | "center" | "right";

interface ParsedMarkdownTable {
  readonly headers: readonly string[];
  readonly alignments: readonly CellAlign[];
  readonly rows: readonly (readonly string[])[];
}

function splitPipeRow(line: string): readonly string[] {
  let trimmed = line.trim();
  if (trimmed.startsWith("|")) {
    trimmed = trimmed.slice(1);
  }
  if (trimmed.endsWith("|")) {
    trimmed = trimmed.slice(0, -1);
  }
  return trimmed.split("|").map((cell) => cell.trim());
}

function parseSeparatorAlignments(line: string): readonly CellAlign[] | null {
  if (!line.includes("|")) {
    return null;
  }
  const cells = splitPipeRow(line);
  if (cells.length === 0) {
    return null;
  }
  const alignments: CellAlign[] = [];
  for (const cell of cells) {
    if (!/^:?-{3,}:?$/.test(cell)) {
      return null;
    }
    if (cell.startsWith(":") && cell.endsWith(":")) {
      alignments.push("center");
    } else if (cell.endsWith(":")) {
      alignments.push("right");
    } else {
      alignments.push("left");
    }
  }
  return alignments;
}

function parseMarkdownPipeTable(raw: string): ParsedMarkdownTable | null {
  const lines = raw
    .replace(/\r\n/g, "\n")
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l.length > 0);

  if (lines.length < 2) {
    return null;
  }

  for (let i = 0; i < lines.length - 1; i += 1) {
    const headerLine = lines[i];
    const sepLine = lines[i + 1];
    if (!headerLine || !sepLine || !headerLine.includes("|")) {
      continue;
    }
    const alignments = parseSeparatorAlignments(sepLine);
    if (!alignments) {
      continue;
    }
    const headers = splitPipeRow(headerLine);
    if (headers.length !== alignments.length || headers.length === 0) {
      continue;
    }

    const rows: (readonly string[])[] = [];
    for (let r = i + 2; r < lines.length; r += 1) {
      const rowLine = lines[r];
      if (!rowLine || !rowLine.includes("|")) {
        break;
      }
      const cols = splitPipeRow(rowLine);
      const normalized = headers.map((_, colIdx) => cols[colIdx] ?? "");
      rows.push(normalized);
    }

    return { headers, alignments, rows };
  }

  return null;
}

const INLINE_TOKEN_RE = /(`[^`]+`|\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\))/g;

function renderSafeInlineMarkdown(
  cellText: string,
  activeLineageValue: string | null,
): ReactNode {
  if (cellText.trim() === SUPPRESSED_MARKER) {
    return (
      <span
        data-testid="suppressed-cell-badge"
        className="inline-flex items-center rounded border border-[#F59E0B]/60 bg-[#F59E0B]/15 px-1.5 py-0.5 font-mono text-[11px] font-medium text-[#F59E0B]"
      >
        {SUPPRESSED_MARKER}
      </span>
    );
  }

  const nodes: ReactNode[] = [];
  let lastIndex = 0;
  let tokenIdx = 0;

  INLINE_TOKEN_RE.lastIndex = 0;
  let match = INLINE_TOKEN_RE.exec(cellText);

  while (match !== null) {
    if (match.index > lastIndex) {
      nodes.push(
        <LineageValue
          key={`txt-${tokenIdx}`}
          value={cellText.slice(lastIndex, match.index)}
          activeLineageValue={activeLineageValue}
        />,
      );
      tokenIdx += 1;
    }

    const token = match[0];
    if (token.startsWith("`") && token.endsWith("`")) {
      nodes.push(
        <code
          key={`code-${tokenIdx}`}
          className="rounded border border-[#243047] bg-[#090D14] px-1 py-0.5 font-mono text-[11px] text-[#22D3EE]"
        >
          {token.slice(1, -1)}
        </code>,
      );
    } else if (token.startsWith("**") && token.endsWith("**")) {
      nodes.push(
        <strong key={`bold-${tokenIdx}`} className="font-semibold text-slate-100">
          {token.slice(2, -2)}
        </strong>,
      );
    } else if (token.startsWith("[")) {
      const linkMatch = token.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
      if (linkMatch && linkMatch[1] !== undefined && linkMatch[2] !== undefined) {
        const label = linkMatch[1];
        const rawHref = linkMatch[2];
        const safeHref = sanitizeLinkHref(rawHref);
        if (safeHref !== null) {
          nodes.push(
            <a
              key={`lnk-${tokenIdx}`}
              href={safeHref}
              target="_blank"
              rel="noopener noreferrer"
              className="text-[#22D3EE] underline decoration-[#22D3EE]/50 hover:text-[#67E8F9]"
            >
              {label}
            </a>,
          );
        } else {
          nodes.push(
            <span
              key={`blocked-lnk-${tokenIdx}`}
              data-sanitized-link="blocked"
              className="text-slate-300"
            >
              {label}
            </span>,
          );
        }
      } else {
        nodes.push(token);
      }
    }

    tokenIdx += 1;
    lastIndex = match.index + token.length;
    match = INLINE_TOKEN_RE.exec(cellText);
  }

  if (lastIndex < cellText.length) {
    nodes.push(
      <LineageValue
        key={`tail-${tokenIdx}`}
        value={cellText.slice(lastIndex)}
        activeLineageValue={activeLineageValue}
      />,
    );
  }

  return nodes.length > 0 ? nodes : cellText;
}

function alignClass(align: CellAlign): string {
  if (align === "right") return "text-right";
  if (align === "center") return "text-center";
  return "text-left";
}

function MarkdownTableSubRenderer({
  spec,
  activeLineageValue,
}: {
  readonly spec: Readonly<Record<string, unknown>> | string;
  readonly activeLineageValue: string | null;
}): ReactElement {
  const rawMarkdown =
    typeof spec === "string"
      ? spec
      : isPlainRecord(spec) && typeof spec.markdown === "string"
        ? spec.markdown
        : JSON.stringify(spec, null, 2);

  const parsed = parseMarkdownPipeTable(rawMarkdown);

  if (!parsed) {
    return (
      <div data-testid="rich-visual-markdown-table" className="min-w-0">
        <pre className="overflow-x-auto rounded-md border border-[#243047] bg-[#090D14] p-3 font-mono text-xs text-slate-200 whitespace-pre-wrap">
          {rawMarkdown}
        </pre>
      </div>
    );
  }

  return (
    <div data-testid="rich-visual-markdown-table" className="min-w-0">
      <div className="overflow-x-auto rounded-md border border-[#243047]">
        <table className="w-full border-collapse text-xs">
          <thead className="bg-[#1A2234] text-[11px] text-slate-300">
            <tr>
              {parsed.headers.map((header, idx) => (
                <th
                  key={`mh-${idx}`}
                  className={`whitespace-nowrap border-b border-[#243047] px-3 py-2 font-mono font-semibold ${alignClass(parsed.alignments[idx] ?? "left")}`}
                >
                  {renderSafeInlineMarkdown(header, activeLineageValue)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-[#243047]/70 bg-[#111827] text-slate-200">
            {parsed.rows.map((row, rowIdx) => (
              <tr key={`mr-${rowIdx}`}>
                {row.map((cell, colIdx) => (
                  <td
                    key={`mc-${rowIdx}-${colIdx}`}
                    className={`px-3 py-2 font-mono tabular-nums ${alignClass(parsed.alignments[colIdx] ?? "left")}`}
                  >
                    {renderSafeInlineMarkdown(cell, activeLineageValue)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main RichVisualView Component
// ---------------------------------------------------------------------------

export function RichVisualView({
  artifact,
  envelope,
  lens,
  activeLineageValue,
}: ArtifactRendererProps<RichVisualArtifact>): ReactElement {
  const [copiedSpec, setCopiedSpec] = useState(false);

  const { caption, renderer, summary_kpis: kpis = [], spec } = artifact;
  const serializedSpec =
    typeof spec === "string" ? spec : JSON.stringify(spec, null, 2);

  const handleCopySpec = (): void => {
    if (typeof navigator !== "undefined" && navigator.clipboard) {
      void navigator.clipboard.writeText(serializedSpec);
    }
    setCopiedSpec(true);
    window.setTimeout(() => setCopiedSpec(false), 1400);
  };

  return (
    <section
      data-testid="artifact-rich_visual"
      data-renderer={renderer}
      className="min-w-0 space-y-4 rounded-lg border border-[#243047] bg-[#111827] p-4"
    >
      <ArtifactCardHeader
        envelope={envelope}
        artifactDisplayMeta={artifact.display_meta}
        lens={lens}
        activeLineageValue={activeLineageValue}
      />

      {/* Caption & Renderer Badge */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[#243047] bg-[#1A2234] p-3">
        <div className="flex items-center gap-2 min-w-0">
          {renderer === "geojson_map" ? (
            <Globe2
              className="h-4 w-4 shrink-0 text-[#22D3EE]"
              aria-hidden="true"
            />
          ) : renderer === "markdown_table" ? (
            <Table2
              className="h-4 w-4 shrink-0 text-[#22D3EE]"
              aria-hidden="true"
            />
          ) : (
            <BarChart3
              className="h-4 w-4 shrink-0 text-[#22D3EE]"
              aria-hidden="true"
            />
          )}
          <p className="text-xs sm:text-sm font-medium text-slate-200">
            <LineageValue
              value={caption}
              activeLineageValue={activeLineageValue}
            />
          </p>
        </div>

        <span
          data-testid="rich-visual-renderer-badge"
          className="rounded border border-[#22D3EE]/40 bg-[#22D3EE]/10 px-2 py-0.5 font-mono text-[11px] font-semibold text-[#22D3EE]"
        >
          {renderer}
        </span>
      </div>

      {/* Summary KPI Strip */}
      {kpis.length > 0 && (
        <div
          data-testid="rich-visual-kpis"
          className="grid grid-cols-2 sm:grid-cols-4 gap-2"
        >
          {kpis.map((kpi, idx) => {
            const tone: KpiTone = kpi.tone ?? "neutral";
            return (
              <div
                key={`${kpi.label}-${idx}`}
                className={`min-w-0 rounded-md border p-2.5 space-y-1 ${KPI_TONE_STYLES[tone]}`}
              >
                <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400 truncate">
                  {kpi.label}
                </div>
                <div className="flex items-baseline gap-1 font-mono tabular-nums">
                  <span className="text-lg font-semibold">{kpi.value}</span>
                  {kpi.unit && (
                    <span className="text-[11px] text-slate-400">
                      {kpi.unit}
                    </span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Visual Renderer Dispatch */}
      {renderer === "plotly_json" && <PlotlyJsonSubRenderer spec={spec} />}
      {renderer === "geojson_map" && <GeoJsonMapSubRenderer spec={spec} />}
      {renderer === "markdown_table" && (
        <MarkdownTableSubRenderer
          spec={spec}
          activeLineageValue={activeLineageValue}
        />
      )}

      {/* Developer Lens Read-Only Spec Preview */}
      {lens === "developer" && (
        <div
          data-testid="rich-visual-developer-spec"
          className="min-w-0 space-y-1.5 border-t border-[#243047] pt-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Visual Spec Source ({renderer})
            </span>
            <button
              type="button"
              data-testid="rich-visual-copy-spec"
              onClick={handleCopySpec}
              className="inline-flex items-center gap-1 rounded border border-[#243047] bg-[#1A2234] px-2 py-0.5 font-mono text-[10px] text-slate-200 hover:border-[#22D3EE] transition-colors cursor-pointer"
            >
              {copiedSpec ? (
                <>
                  <Check className="h-3 w-3 text-[#10B981]" aria-hidden="true" />
                  <span className="text-[#10B981]">Copied</span>
                </>
              ) : (
                <>
                  <Copy className="h-3 w-3" aria-hidden="true" />
                  <span>Copy Spec</span>
                </>
              )}
            </button>
          </div>
          <pre className="max-h-64 overflow-auto rounded-md border border-[#243047] bg-[#090D14] p-2.5 font-mono text-[11px] leading-relaxed text-slate-300">
            {serializedSpec}
          </pre>
        </div>
      )}
    </section>
  );
}
