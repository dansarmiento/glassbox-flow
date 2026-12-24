import type { ReactElement } from "react";
import { Activity, Database, ShieldCheck } from "lucide-react";
import type {
  ChartHint,
  EngineTelemetry,
  MetricCompareArtifact,
  MetricPoint,
} from "../../contracts/generated";
import {
  formatMetricPointValue,
  isDecimalString,
  isUsdField,
} from "./decimalFormat";
import {
  ArtifactCardHeader,
  formatBytes,
  formatInteger,
  LineageValue,
} from "./displayMeta";
import type { ArtifactRendererProps } from "./types";

const CHART_HINT_LABELS: Readonly<Record<ChartHint, string>> = {
  bar_pair: "bar_pair",
  partition_bars: "partition_bars",
  grid_skip: "grid_skip",
  gauge: "gauge",
};

function safeNum(value: number, fallback = 0): number {
  return Number.isFinite(value) ? Number(value.toFixed(2)) : fallback;
}

/**
 * Extracts an approximate finite numeric magnitude strictly for proportional SVG
 * geometry (bar heights, gauge angle). Never used to format displayed text.
 */
function toChartMagnitude(point: MetricPoint): number {
  if (typeof point.value === "number") {
    return Number.isFinite(point.value) ? point.value : 0;
  }
  const raw = point.value.trim();
  if (!isDecimalString(raw)) {
    return 0;
  }
  const parsed = Number.parseFloat(raw);
  return Number.isFinite(parsed) ? parsed : 0;
}

function truncateSvgLabel(label: string, maxLen = 28): string {
  if (label.length <= maxLen) {
    return label;
  }
  return `${label.slice(0, maxLen - 1)}…`;
}

interface BarPairChartProps {
  readonly baseline: MetricPoint;
  readonly current: MetricPoint;
  readonly baselineText: string;
  readonly currentText: string;
  readonly unit: string;
  readonly title: string;
}

function BarPairChart({
  baseline,
  current,
  baselineText,
  currentText,
  unit,
  title,
}: BarPairChartProps): ReactElement {
  const baseVal = Math.max(0, toChartMagnitude(baseline));
  const currVal = Math.max(0, toChartMagnitude(current));
  const maxVal = Math.max(baseVal, currVal, 1);

  const chartTop = 34;
  const chartBottom = 148;
  const chartHeight = chartBottom - chartTop;

  const baseHeight =
    baseVal > 0 ? Math.max(4, (baseVal / maxVal) * chartHeight) : 2;
  const currHeight =
    currVal > 0 ? Math.max(4, (currVal / maxVal) * chartHeight) : 2;

  const baseY = safeNum(chartBottom - baseHeight);
  const currY = safeNum(chartBottom - currHeight);

  const gridLevels = [0.25, 0.5, 0.75, 1];
  const suffix = unit && !isUsdField(baseline.label, unit) ? ` ${unit}` : "";

  return (
    <svg
      data-testid="metric-chart-bar_pair"
      role="img"
      aria-label={`Bar comparison chart for ${title}`}
      viewBox="0 0 560 192"
      className="w-full h-auto block"
    >
      <rect
        x="0.5"
        y="0.5"
        width="559"
        height="191"
        rx="6"
        fill="#090D14"
        stroke="#243047"
      />

      {/* Horizontal hairline gridlines */}
      {gridLevels.map((ratio) => {
        const y = safeNum(chartBottom - ratio * chartHeight);
        return (
          <line
            key={`grid-${ratio}`}
            x1="44"
            y1={y}
            x2="532"
            y2={y}
            stroke="#243047"
            strokeWidth="1"
            strokeDasharray="3 3"
          />
        );
      })}

      {/* Baseline axis */}
      <line
        x1="44"
        y1={chartBottom}
        x2="532"
        y2={chartBottom}
        stroke="#243047"
        strokeWidth="1.5"
      />

      {/* Baseline bar (#F59E0B) */}
      <rect
        x="118"
        y={baseY}
        width="116"
        height={safeNum(baseHeight)}
        rx="4"
        fill="#F59E0B"
        fillOpacity="0.85"
      />
      <text
        x="176"
        y={safeNum(baseY - 8)}
        textAnchor="middle"
        fill="#F59E0B"
        fontSize="12"
        fontWeight="600"
        fontFamily="JetBrains Mono, monospace"
      >
        {`${baselineText}${suffix}`}
      </text>
      <text
        x="176"
        y="170"
        textAnchor="middle"
        fill="#CBD5E1"
        fontSize="11"
        fontFamily="Inter, sans-serif"
      >
        {truncateSvgLabel(baseline.label, 26)}
      </text>

      {/* Current bar (#22D3EE) */}
      <rect
        x="326"
        y={currY}
        width="116"
        height={safeNum(currHeight)}
        rx="4"
        fill="#22D3EE"
        fillOpacity="0.9"
      />
      <text
        x="384"
        y={safeNum(currY - 8)}
        textAnchor="middle"
        fill="#22D3EE"
        fontSize="12"
        fontWeight="600"
        fontFamily="JetBrains Mono, monospace"
      >
        {`${currentText}${suffix}`}
      </text>
      <text
        x="384"
        y="170"
        textAnchor="middle"
        fill="#E2E8F0"
        fontSize="11"
        fontFamily="Inter, sans-serif"
      >
        {truncateSvgLabel(current.label, 26)}
      </text>
    </svg>
  );
}

interface PartitionBarsChartProps {
  readonly baseline: MetricPoint;
  readonly current: MetricPoint;
  readonly displayMeta?: Readonly<Record<string, string | number | boolean>>;
  readonly title: string;
}

function PartitionBarsChart({
  baseline,
  current,
  displayMeta,
  title,
}: PartitionBarsChartProps): ReactElement {
  const rawHotShare = displayMeta?.hot_key_share;
  const parsedHotShare =
    typeof rawHotShare === "number" && Number.isFinite(rawHotShare)
      ? rawHotShare
      : typeof rawHotShare === "string" && isDecimalString(rawHotShare)
        ? Number.parseFloat(rawHotShare)
        : 0.42;
  const hotShare = Math.min(0.85, Math.max(0.22, parsedHotShare));

  // Build 6 deterministic skewed baseline buckets summing to 1.0
  const tailPool = Math.max(0.15, 1 - hotShare);
  const tailWeights = [0.36, 0.25, 0.17, 0.13, 0.09];
  const skewedBuckets = [
    hotShare,
    ...tailWeights.map((w) => w * tailPool),
  ];

  // Balanced current buckets (scaled mildly by current/baseline ratio if valid)
  const baseMag = Math.max(0, toChartMagnitude(baseline));
  const currMag = Math.max(0, toChartMagnitude(current));
  const scaleFactor =
    baseMag > 0 && currMag > 0
      ? Math.min(1.1, Math.max(0.35, currMag / baseMag))
      : 0.7;
  const balancedWeights = [0.175, 0.168, 0.166, 0.164, 0.164, 0.163];
  const balancedBuckets = balancedWeights.map((w) => w * scaleFactor);

  const maxBucket = Math.max(...skewedBuckets, ...balancedBuckets, 0.2);
  const chartTop = 40;
  const chartBottom = 160;
  const chartHeight = chartBottom - chartTop;

  const partBefore = displayMeta?.partitions_before;
  const partAfter = displayMeta?.partitions_after;
  const metaReadout =
    partBefore !== undefined && partAfter !== undefined
      ? `partitions: ${String(partBefore)} → ${String(partAfter)}`
      : `hot partition share: ${(hotShare * 100).toFixed(0)}% → ${(balancedWeights[0]! * 100).toFixed(0)}%`;

  return (
    <svg
      data-testid="metric-chart-partition_bars"
      role="img"
      aria-label={`Partition distribution chart for ${title}`}
      viewBox="0 0 560 206"
      className="w-full h-auto block"
    >
      <rect
        x="0.5"
        y="0.5"
        width="559"
        height="205"
        rx="6"
        fill="#090D14"
        stroke="#243047"
      />

      {/* Legend & partition hint */}
      <rect x="20" y="14" width="10" height="10" rx="2" fill="#F59E0B" />
      <text
        x="36"
        y="23"
        fill="#CBD5E1"
        fontSize="11"
        fontFamily="Inter, sans-serif"
      >
        Skewed Baseline
      </text>
      <rect x="148" y="14" width="10" height="10" rx="2" fill="#22D3EE" />
      <text
        x="164"
        y="23"
        fill="#CBD5E1"
        fontSize="11"
        fontFamily="Inter, sans-serif"
      >
        AQE Balanced Current
      </text>
      <text
        x="540"
        y="23"
        textAnchor="end"
        fill="#94A3B8"
        fontSize="10"
        fontFamily="JetBrains Mono, monospace"
      >
        {metaReadout}
      </text>

      {/* Hairline axis */}
      <line
        x1="28"
        y1={chartBottom}
        x2="536"
        y2={chartBottom}
        stroke="#243047"
        strokeWidth="1.5"
      />

      {skewedBuckets.map((skewVal, idx) => {
        const balVal = balancedBuckets[idx] ?? 0.16;
        const groupX = 44 + idx * 82;
        const skewH = Math.max(3, (skewVal / maxBucket) * chartHeight);
        const balH = Math.max(3, (balVal / maxBucket) * chartHeight);

        return (
          <g key={`part-${idx}`}>
            <rect
              x={safeNum(groupX)}
              y={safeNum(chartBottom - skewH)}
              width="24"
              height={safeNum(skewH)}
              rx="3"
              fill="#F59E0B"
              fillOpacity={idx === 0 ? "0.95" : "0.7"}
            />
            <rect
              x={safeNum(groupX + 28)}
              y={safeNum(chartBottom - balH)}
              width="24"
              height={safeNum(balH)}
              rx="3"
              fill="#22D3EE"
              fillOpacity="0.88"
            />
            <text
              x={safeNum(groupX + 26)}
              y="180"
              textAnchor="middle"
              fill="#94A3B8"
              fontSize="10"
              fontFamily="JetBrains Mono, monospace"
            >
              {idx === 0 ? "P0 (hot)" : `P${idx}`}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

interface GridSkipChartProps {
  readonly baseline: MetricPoint;
  readonly current: MetricPoint;
  readonly unit: string;
  readonly telemetry?: EngineTelemetry | null;
  readonly title: string;
}

function GridSkipChart({
  baseline,
  current,
  unit,
  telemetry,
  title,
}: GridSkipChartProps): ReactElement {
  let scanned = 0;
  let skipped = 0;
  let total = 0;

  if (
    telemetry?.delta_files_scanned != null &&
    telemetry?.delta_files_skipped != null &&
    Number.isFinite(telemetry.delta_files_scanned) &&
    Number.isFinite(telemetry.delta_files_skipped) &&
    telemetry.delta_files_scanned >= 0 &&
    telemetry.delta_files_skipped >= 0 &&
    telemetry.delta_files_scanned + telemetry.delta_files_skipped > 0
  ) {
    scanned = Math.round(telemetry.delta_files_scanned);
    skipped = Math.round(telemetry.delta_files_skipped);
    total = scanned + skipped;
  } else {
    const baseMag = Math.max(0, toChartMagnitude(baseline));
    const currMag = Math.max(0, toChartMagnitude(current));
    if (unit === "%" || unit.toLowerCase().includes("percent")) {
      const pct = Math.min(100, Math.max(0, currMag));
      skipped = Math.round(pct);
      scanned = 100 - skipped;
      total = 100;
    } else if (baseMag > 0 && currMag <= baseMag) {
      scanned = Math.round(currMag);
      skipped = Math.round(baseMag - currMag);
      total = Math.max(1, scanned + skipped);
    } else {
      scanned = 30;
      skipped = 70;
      total = 100;
    }
  }

  const maxTiles = 100;
  const tileCount = Math.min(maxTiles, Math.max(1, total));
  const skippedTiles =
    total > maxTiles
      ? Math.min(tileCount, Math.max(0, Math.round((skipped / total) * tileCount)))
      : Math.min(tileCount, Math.max(0, skipped));
  const scannedTiles = tileCount - skippedTiles;
  const skipPct = total > 0 ? ((skipped / total) * 100).toFixed(1) : "0.0";

  const cols = 20;
  const tileSize = 18;
  const gap = 6;
  const rows = Math.max(1, Math.ceil(tileCount / cols));
  const gridWidth = cols * tileSize + (cols - 1) * gap;
  const startX = safeNum((560 - gridWidth) / 2);
  const startY = 44;
  const svgHeight = safeNum(startY + rows * (tileSize + gap) + 22);

  const tiles = Array.from({ length: tileCount }, (_, idx) => ({
    idx,
    isSkipped: idx >= scannedTiles,
  }));

  return (
    <svg
      data-testid="metric-chart-grid_skip"
      role="img"
      aria-label={`Delta file skipping matrix for ${title}`}
      viewBox={`0 0 560 ${svgHeight}`}
      className="w-full h-auto block"
    >
      <rect
        x="0.5"
        y="0.5"
        width="559"
        height={safeNum(svgHeight - 1)}
        rx="6"
        fill="#090D14"
        stroke="#243047"
      />

      {/* Legend & exact readout */}
      <rect
        x="20"
        y="14"
        width="10"
        height="10"
        rx="2"
        fill="#243047"
        stroke="#F59E0B"
        strokeWidth="1.2"
      />
      <text
        x="36"
        y="23"
        fill="#CBD5E1"
        fontSize="11"
        fontFamily="Inter, sans-serif"
      >
        Scanned
      </text>
      <rect x="104" y="14" width="10" height="10" rx="2" fill="#10B981" />
      <text
        x="120"
        y="23"
        fill="#CBD5E1"
        fontSize="11"
        fontFamily="Inter, sans-serif"
      >
        Skipped
      </text>
      <text
        x="540"
        y="23"
        textAnchor="end"
        fill="#10B981"
        fontSize="11"
        fontWeight="600"
        fontFamily="JetBrains Mono, monospace"
      >
        {`${formatInteger(scanned)}/${formatInteger(total)} scanned · ${skipPct}% skipped`}
      </text>

      {tiles.map((tile) => {
        const col = tile.idx % cols;
        const row = Math.floor(tile.idx / cols);
        const x = safeNum(startX + col * (tileSize + gap));
        const y = safeNum(startY + row * (tileSize + gap));
        return (
          <rect
            key={`tile-${tile.idx}`}
            x={x}
            y={y}
            width={tileSize}
            height={tileSize}
            rx="3"
            fill={tile.isSkipped ? "#10B981" : "#243047"}
            fillOpacity={tile.isSkipped ? "0.85" : "1"}
            stroke={tile.isSkipped ? "#10B981" : "#F59E0B"}
            strokeWidth="1.2"
          />
        );
      })}
    </svg>
  );
}

interface GaugeChartProps {
  readonly baseline: MetricPoint;
  readonly current: MetricPoint;
  readonly baselineText: string;
  readonly currentText: string;
  readonly unit: string;
  readonly title: string;
}

function GaugeChart({
  baseline,
  current,
  baselineText,
  currentText,
  unit,
  title,
}: GaugeChartProps): ReactElement {
  const baseVal = Math.max(0, toChartMagnitude(baseline));
  const currVal = Math.max(0, toChartMagnitude(current));

  const isPercent = unit === "%" || unit.toLowerCase().includes("percent");
  const maxScale = isPercent ? 100 : Math.max(baseVal, currVal, 1) * 1.15;

  const currRatio = Math.min(1, Math.max(0, currVal / maxScale));
  const baseRatio = Math.min(1, Math.max(0, baseVal / maxScale));

  const cx = 180;
  const cy = 150;
  const r = 104;

  // Semicircle from PI (left, 0%) to 0 (right, 100%)
  const pointOnArc = (ratio: number, radius: number): readonly [number, number] => {
    const angle = Math.PI * (1 - ratio);
    return [safeNum(cx + radius * Math.cos(angle)), safeNum(cy - radius * Math.sin(angle))];
  };

  const [startX, startY] = pointOnArc(0, r);
  const [endX, endY] = pointOnArc(1, r);
  const [currX, currY] = pointOnArc(Math.max(0.005, currRatio), r);
  const [tickInnerX, tickInnerY] = pointOnArc(baseRatio, r - 13);
  const [tickOuterX, tickOuterY] = pointOnArc(baseRatio, r + 13);

  const trackPath = `M ${startX} ${startY} A ${r} ${r} 0 0 1 ${endX} ${endY}`;
  const valuePath = `M ${startX} ${startY} A ${r} ${r} 0 0 1 ${currX} ${currY}`;
  const arcColor =
    isPercent ? (currRatio >= 0.7 ? "#10B981" : "#22D3EE") : currVal <= baseVal ? "#10B981" : "#22D3EE";

  const unitSuffix = unit && !isUsdField(current.label, unit) ? ` ${unit}` : "";

  return (
    <svg
      data-testid="metric-chart-gauge"
      role="img"
      aria-label={`Gauge chart for ${title}`}
      viewBox="0 0 360 190"
      className="mx-auto w-full max-w-md h-auto block"
    >
      <rect
        x="0.5"
        y="0.5"
        width="359"
        height="189"
        rx="6"
        fill="#090D14"
        stroke="#243047"
      />

      {/* Background semicircular track */}
      <path
        d={trackPath}
        fill="none"
        stroke="#243047"
        strokeWidth="16"
        strokeLinecap="round"
      />

      {/* Active current value arc */}
      {currRatio > 0 && (
        <path
          d={valuePath}
          fill="none"
          stroke={arcColor}
          strokeWidth="16"
          strokeLinecap="round"
        />
      )}

      {/* Baseline reference marker tick (#F59E0B) */}
      <line
        x1={tickInnerX}
        y1={tickInnerY}
        x2={tickOuterX}
        y2={tickOuterY}
        stroke="#F59E0B"
        strokeWidth="3"
        strokeLinecap="round"
      />

      {/* Center readout */}
      <text
        x={cx}
        y="124"
        textAnchor="middle"
        fill={arcColor}
        fontSize="24"
        fontWeight="700"
        fontFamily="JetBrains Mono, monospace"
      >
        {`${currentText}${unit === "%" ? "%" : ""}`}
      </text>
      {unit && unit !== "%" && !isUsdField(current.label, unit) && (
        <text
          x={cx}
          y="142"
          textAnchor="middle"
          fill="#94A3B8"
          fontSize="11"
          fontFamily="JetBrains Mono, monospace"
        >
          {unit}
        </text>
      )}
      <text
        x={cx}
        y="172"
        textAnchor="middle"
        fill="#F59E0B"
        fontSize="11"
        fontFamily="JetBrains Mono, monospace"
      >
        {`Baseline: ${baselineText}${unitSuffix}`}
      </text>
    </svg>
  );
}

export function MetricCompareView({
  artifact,
  envelope,
  lens,
  activeLineageValue,
}: ArtifactRendererProps<MetricCompareArtifact>): ReactElement {
  const {
    comparison_title: title,
    delta_badge: deltaBadge,
    unit,
    baseline,
    current,
    chart_hint: chartHint,
    engine_telemetry: telemetry,
  } = artifact;

  const baselineFormatted = formatMetricPointValue(baseline, unit);
  const currentFormatted = formatMetricPointValue(current, unit);

  const totalFiles =
    telemetry?.delta_files_scanned != null &&
    telemetry?.delta_files_skipped != null
      ? telemetry.delta_files_scanned + telemetry.delta_files_skipped
      : null;

  const showUnitNextToBaseline =
    unit.length > 0 && !isUsdField(baseline.label, unit);
  const showUnitNextToCurrent =
    unit.length > 0 && !isUsdField(current.label, unit);

  return (
    <section
      data-testid="artifact-metric_compare"
      data-chart-hint={chartHint}
      className="min-w-0 space-y-4 rounded-lg border border-[#243047] bg-[#111827] p-4"
    >
      <ArtifactCardHeader
        envelope={envelope}
        artifactDisplayMeta={artifact.display_meta}
        lens={lens}
        activeLineageValue={activeLineageValue}
      />

      {/* Comparison Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[#243047] bg-[#1A2234] p-3">
        <div className="flex items-center gap-2 min-w-0">
          <Activity
            className="h-4 w-4 shrink-0 text-[#22D3EE]"
            aria-hidden="true"
          />
          <h4 className="text-xs sm:text-sm font-semibold text-slate-100">
            <LineageValue
              value={title}
              activeLineageValue={activeLineageValue}
            />
          </h4>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded border border-[#10B981]/50 bg-[#10B981]/15 px-2.5 py-0.5 font-mono text-xs font-semibold tabular-nums text-[#10B981]">
            {deltaBadge}
          </span>
          <span className="rounded border border-[#22D3EE]/40 bg-[#22D3EE]/10 px-2 py-0.5 font-mono text-[10px] font-semibold text-[#22D3EE]">
            {CHART_HINT_LABELS[chartHint]}
          </span>
        </div>
      </div>

      {/* Baseline (#F59E0B) vs Current (#22D3EE) KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div
          data-testid="metric-card-baseline"
          className="min-w-0 rounded-md border border-[#F59E0B]/40 bg-[#1A2234]/75 p-3 space-y-1"
        >
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Baseline · {baseline.label}
          </div>
          <div className="flex items-baseline gap-1.5 font-mono tabular-nums">
            <span
              title={String(baseline.value)}
              className="text-2xl font-semibold text-[#F59E0B]"
            >
              {baselineFormatted}
            </span>
            {showUnitNextToBaseline && (
              <span className="text-xs text-slate-400">{unit}</span>
            )}
          </div>
        </div>

        <div
          data-testid="metric-card-current"
          className="min-w-0 rounded-md border border-[#22D3EE]/45 bg-[#22D3EE]/8 p-3 space-y-1"
        >
          <div className="text-[11px] font-semibold uppercase tracking-wider text-[#22D3EE]">
            Current · {current.label}
          </div>
          <div className="flex items-baseline gap-1.5 font-mono tabular-nums">
            <span
              title={String(current.value)}
              className="text-2xl font-semibold text-[#22D3EE]"
            >
              {currentFormatted}
            </span>
            {showUnitNextToCurrent && (
              <span className="text-xs text-slate-300">{unit}</span>
            )}
          </div>
        </div>
      </div>

      {/* 2D Obsidian Declarative SVG Chart */}
      <div className="min-w-0">
        {chartHint === "bar_pair" && (
          <BarPairChart
            baseline={baseline}
            current={current}
            baselineText={baselineFormatted}
            currentText={currentFormatted}
            unit={unit}
            title={title}
          />
        )}
        {chartHint === "partition_bars" && (
          <PartitionBarsChart
            baseline={baseline}
            current={current}
            displayMeta={artifact.display_meta}
            title={title}
          />
        )}
        {chartHint === "grid_skip" && (
          <GridSkipChart
            baseline={baseline}
            current={current}
            unit={unit}
            telemetry={telemetry}
            title={title}
          />
        )}
        {chartHint === "gauge" && (
          <GaugeChart
            baseline={baseline}
            current={current}
            baselineText={baselineFormatted}
            currentText={currentFormatted}
            unit={unit}
            title={title}
          />
        )}
      </div>

      {/* Developer Lens-Only Engine Telemetry Panel */}
      {lens === "developer" && telemetry != null && (
        <div
          data-testid="metric-engine-telemetry"
          className="min-w-0 space-y-2.5 rounded-md border border-[#243047] bg-[#090D14] p-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              <Database
                className="h-3.5 w-3.5 text-[#22D3EE]"
                aria-hidden="true"
              />
              <span>Engine Telemetry</span>
            </div>
            <div className="flex flex-wrap items-center gap-2 font-mono text-[10px] text-slate-400">
              <span>baseline={baseline.value_type}</span>
              <span>·</span>
              <span>current={current.value_type}</span>
              <span>·</span>
              <span>hint={chartHint}</span>
            </div>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-2 font-mono text-xs">
            {telemetry.shuffle_read_bytes != null && (
              <div className="rounded border border-[#243047] bg-[#111827] p-2">
                <div className="text-[10px] text-slate-500">Shuffle Read</div>
                <div className="tabular-nums text-slate-200">
                  {formatBytes(telemetry.shuffle_read_bytes)}
                </div>
              </div>
            )}
            {telemetry.shuffle_write_bytes != null && (
              <div className="rounded border border-[#243047] bg-[#111827] p-2">
                <div className="text-[10px] text-slate-500">Shuffle Write</div>
                <div className="tabular-nums text-slate-200">
                  {formatBytes(telemetry.shuffle_write_bytes)}
                </div>
              </div>
            )}
            {telemetry.disk_spill_bytes != null && (
              <div className="rounded border border-[#243047] bg-[#111827] p-2">
                <div className="text-[10px] text-slate-500">Disk Spill</div>
                <div
                  className={`tabular-nums font-semibold ${
                    telemetry.disk_spill_bytes === 0
                      ? "text-[#10B981]"
                      : "text-[#F59E0B]"
                  }`}
                >
                  {formatBytes(telemetry.disk_spill_bytes)}
                </div>
              </div>
            )}
            {telemetry.delta_files_scanned != null && (
              <div className="rounded border border-[#243047] bg-[#111827] p-2">
                <div className="text-[10px] text-slate-500">Delta Scanned</div>
                <div className="tabular-nums text-slate-200">
                  {formatInteger(telemetry.delta_files_scanned)}
                  {totalFiles !== null ? ` / ${formatInteger(totalFiles)}` : ""}
                </div>
              </div>
            )}
            {telemetry.delta_files_skipped != null && (
              <div className="rounded border border-[#243047] bg-[#111827] p-2">
                <div className="text-[10px] text-slate-500">Delta Skipped</div>
                <div className="tabular-nums font-semibold text-[#10B981]">
                  {formatInteger(telemetry.delta_files_skipped)}
                  {totalFiles !== null && totalFiles > 0
                    ? ` (${((telemetry.delta_files_skipped / totalFiles) * 100).toFixed(1)}%)`
                    : ""}
                </div>
              </div>
            )}
            {telemetry.delta_commit_version != null && (
              <div className="rounded border border-[#243047] bg-[#111827] p-2">
                <div className="text-[10px] text-slate-500">Delta Commit</div>
                <div className="tabular-nums text-[#22D3EE]">
                  v{telemetry.delta_commit_version}
                </div>
              </div>
            )}
            {telemetry.output_checksum_match != null && (
              <div className="rounded border border-[#243047] bg-[#111827] p-2">
                <div className="text-[10px] text-slate-500">Checksum Match</div>
                <div
                  className={`inline-flex items-center gap-1 font-semibold ${
                    telemetry.output_checksum_match
                      ? "text-[#10B981]"
                      : "text-[#EF4444]"
                  }`}
                >
                  <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  {telemetry.output_checksum_match ? "Verified" : "Mismatch"}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
