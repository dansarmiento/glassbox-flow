import type { ReactElement } from "react";
import {
  Activity,
  BarChart3,
  CheckCircle2,
  Database,
  ShieldCheck,
  Table2,
  XCircle,
} from "lucide-react";
import type {
  GlassboxArtifact,
  KpiTone,
  MetricCompareArtifact,
  RichVisualArtifact,
  SnapshotSide,
  SuppressedCell,
  TableDeltaArtifact,
  TableSnapshot,
} from "../../contracts/generated";
import {
  ArtifactCardHeader,
  formatBytes,
  formatInteger,
  LineageValue,
  truncateSha256,
} from "./displayMeta";
import type { ArtifactRendererProps } from "./types";

const MAX_SAMPLE_ROWS = 25;

const KPI_TONE_STYLES: Readonly<Record<KpiTone, string>> = {
  neutral: "border-[#243047] bg-[#1A2234] text-slate-100",
  positive: "border-[#10B981]/50 bg-[#10B981]/10 text-[#10B981]",
  warning: "border-[#F59E0B]/60 bg-[#F59E0B]/10 text-[#F59E0B]",
  critical: "border-[#EF4444]/60 bg-[#EF4444]/10 text-[#EF4444]",
};

function renderSnapshotTable(
  snapshot: TableSnapshot,
  side: SnapshotSide,
  suppressedMap: ReadonlyMap<string, SuppressedCell>,
  activeLineageValue: string | null,
): ReactElement {
  const rows = (snapshot.sample_rows ?? []).slice(0, MAX_SAMPLE_ROWS);

  return (
    <div className="min-w-0 space-y-1.5 rounded-md border border-[#243047] bg-[#090D14]/70 p-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-xs font-semibold text-slate-200">
          {snapshot.label}
        </span>
        <div className="flex items-center gap-2 font-mono text-[11px] tabular-nums text-slate-400">
          <span>{formatInteger(snapshot.row_count)} rows</span>
          <span>·</span>
          <span>null {(snapshot.null_rate * 100).toFixed(1)}%</span>
        </div>
      </div>

      {rows.length > 0 ? (
        <div className="overflow-x-auto rounded border border-[#243047]">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="bg-[#1A2234] text-[11px] text-slate-300">
              <tr>
                {snapshot.columns.map((col) => (
                  <th
                    key={col.name}
                    className={`whitespace-nowrap border-b border-[#243047] px-2 py-1.5 font-mono font-semibold ${
                      col.value_type === "decimal_str" ||
                      col.value_type === "integer" ||
                      col.value_type === "float"
                        ? "text-right"
                        : "text-left"
                    }`}
                  >
                    {col.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-[#243047]/70 bg-[#111827]">
              {rows.map((row, rowIdx) => (
                <tr key={`${side}-r-${rowIdx}`}>
                  {snapshot.columns.map((col) => {
                    const cellVal = row[col.name];
                    const supKey = `${side}:${rowIdx}:${col.name}`;
                    const supRecord = suppressedMap.get(supKey);
                    const isSuppressed =
                      cellVal === "<10 (Suppressed)" || supRecord !== undefined;

                    return (
                      <td
                        key={col.name}
                        className={`whitespace-nowrap px-2 py-1.5 ${
                          col.value_type === "decimal_str" ||
                          col.value_type === "integer" ||
                          col.value_type === "float"
                            ? "text-right"
                            : "text-left"
                        }`}
                      >
                        {isSuppressed ? (
                          <span
                            data-testid="suppressed-cell-badge"
                            title={
                              supRecord
                                ? `Suppressed (${supRecord.policy_code})`
                                : "Small-cell privacy suppression"
                            }
                            className="inline-flex items-center rounded border border-[#F59E0B]/60 bg-[#F59E0B]/15 px-1.5 py-0.5 font-mono text-[11px] font-medium text-[#F59E0B]"
                          >
                            &lt;10 (Suppressed)
                          </span>
                        ) : (
                          <LineageValue
                            value={cellVal}
                            activeLineageValue={activeLineageValue}
                            className={
                              col.value_type === "decimal_str"
                                ? "font-mono tabular-nums text-slate-100"
                                : col.value_type === "integer" ||
                                    col.value_type === "float"
                                  ? "font-mono tabular-nums text-slate-200"
                                  : "font-mono text-slate-200"
                            }
                          />
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-xs italic text-slate-500">No sample rows captured.</p>
      )}
    </div>
  );
}

function renderTableDelta(
  artifact: TableDeltaArtifact,
  lens: "customer" | "developer",
  activeLineageValue: string | null,
): ReactElement {
  const {
    table_name: tableName,
    parity_checksum: checksum,
    diff_highlights: highlights = [],
    suppressed_cells: suppressedCells = [],
    before,
    after,
  } = artifact;

  const suppressedMap = new Map<string, SuppressedCell>();
  for (const sup of suppressedCells) {
    const side: SnapshotSide = sup.snapshot ?? "after";
    suppressedMap.set(`${side}:${sup.row_index}:${sup.column}`, sup);
  }

  return (
    <div className="min-w-0 space-y-3">
      {/* Table Name & Parity Checksum Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[#243047] bg-[#1A2234] p-3">
        <div className="flex items-center gap-2 min-w-0">
          <Table2 className="h-4 w-4 shrink-0 text-[#22D3EE]" aria-hidden="true" />
          <span className="font-mono text-xs font-semibold text-[#22D3EE] break-all">
            <LineageValue
              value={tableName}
              activeLineageValue={activeLineageValue}
            />
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span
            data-testid="table-delta-parity-badge"
            className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 font-mono text-[11px] font-semibold uppercase ${
              checksum.matched
                ? "border-[#10B981]/50 bg-[#10B981]/15 text-[#10B981]"
                : "border-[#EF4444]/60 bg-[#EF4444]/15 text-[#EF4444]"
            }`}
          >
            {checksum.matched ? (
              <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            {checksum.matched ? "SHA-256 Parity Matched" : "Checksum Mismatch"}
          </span>

          {lens === "developer" && (
            <span
              title={`ref=${checksum.reference_sha256} cand=${checksum.candidate_sha256}`}
              className="rounded border border-[#243047] bg-[#090D14] px-2 py-0.5 font-mono text-[10px] text-slate-400"
            >
              sha256:{truncateSha256(checksum.candidate_sha256)}
            </span>
          )}
        </div>
      </div>

      {/* Diff Highlights KPI Strip */}
      {highlights.length > 0 && (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
          {highlights.map((hl, idx) => (
            <div
              key={`${hl.column}-${idx}`}
              className="min-w-0 rounded-md border border-[#243047] bg-[#1A2234]/75 p-2.5 space-y-1"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-slate-300">
                  {hl.metric_label}
                </span>
                <span
                  className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase ${
                    hl.is_parity_pass
                      ? "border-[#10B981]/50 bg-[#10B981]/15 text-[#10B981]"
                      : "border-[#EF4444]/60 bg-[#EF4444]/15 text-[#EF4444]"
                  }`}
                >
                  {hl.is_parity_pass ? "PASS" : "DIFF"}
                </span>
              </div>
              <div className="flex flex-wrap items-baseline justify-between gap-2 font-mono">
                <span className="text-sm font-semibold tabular-nums text-slate-100">
                  delta: {hl.delta_value}
                </span>
                <span className="text-[11px] tabular-nums text-slate-400">
                  {hl.before_value} → {hl.after_value}
                </span>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Before / After Sample Tables */}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3 min-w-0">
        {renderSnapshotTable(before, "before", suppressedMap, activeLineageValue)}
        {renderSnapshotTable(after, "after", suppressedMap, activeLineageValue)}
      </div>
    </div>
  );
}

function renderMetricCompare(
  artifact: MetricCompareArtifact,
  lens: "customer" | "developer",
  activeLineageValue: string | null,
): ReactElement {
  const {
    comparison_title: title,
    delta_badge: deltaBadge,
    unit,
    baseline,
    current,
    engine_telemetry: telemetry,
    chart_hint: chartHint,
  } = artifact;

  const totalFiles =
    telemetry?.delta_files_scanned != null &&
    telemetry?.delta_files_skipped != null
      ? telemetry.delta_files_scanned + telemetry.delta_files_skipped
      : null;

  return (
    <div className="min-w-0 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[#243047] bg-[#1A2234] p-3">
        <div className="flex items-center gap-2 min-w-0">
          <Activity className="h-4 w-4 shrink-0 text-[#22D3EE]" aria-hidden="true" />
          <h4 className="text-xs sm:text-sm font-semibold text-slate-100">
            <LineageValue
              value={title}
              activeLineageValue={activeLineageValue}
            />
          </h4>
        </div>
        <span className="rounded border border-[#10B981]/50 bg-[#10B981]/15 px-2 py-0.5 font-mono text-xs font-semibold tabular-nums text-[#10B981]">
          {deltaBadge}
        </span>
      </div>

      {/* Baseline vs Current Comparison Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div className="min-w-0 rounded-md border border-[#243047] bg-[#1A2234]/70 p-3 space-y-1">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Baseline · {baseline.label}
          </div>
          <div className="flex items-baseline gap-1.5 font-mono tabular-nums">
            <span className="text-2xl font-semibold text-[#F59E0B]">
              {String(baseline.value)}
            </span>
            <span className="text-xs text-slate-400">{unit}</span>
          </div>
          {lens === "developer" && (
            <div className="font-mono text-[10px] text-slate-500">
              type={baseline.value_type} · hint={chartHint}
            </div>
          )}
        </div>

        <div className="min-w-0 rounded-md border border-[#22D3EE]/40 bg-[#22D3EE]/8 p-3 space-y-1">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-[#22D3EE]">
            Current · {current.label}
          </div>
          <div className="flex items-baseline gap-1.5 font-mono tabular-nums">
            <span className="text-2xl font-semibold text-[#22D3EE]">
              {String(current.value)}
            </span>
            <span className="text-xs text-slate-300">{unit}</span>
          </div>
          {lens === "developer" && (
            <div className="font-mono text-[10px] text-slate-400">
              type={current.value_type}
            </div>
          )}
        </div>
      </div>

      {/* Engine Telemetry Counters */}
      {telemetry && (
        <div className="min-w-0 space-y-1.5">
          <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            <Database className="h-3.5 w-3.5 text-[#22D3EE]" aria-hidden="true" />
            <span>Engine Telemetry</span>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 font-mono text-xs">
            {telemetry.shuffle_read_bytes != null && (
              <div className="rounded border border-[#243047] bg-[#090D14] p-2">
                <div className="text-[10px] text-slate-500">Shuffle Read</div>
                <div className="tabular-nums text-slate-200">
                  {formatBytes(telemetry.shuffle_read_bytes)}
                </div>
              </div>
            )}
            {telemetry.shuffle_write_bytes != null && (
              <div className="rounded border border-[#243047] bg-[#090D14] p-2">
                <div className="text-[10px] text-slate-500">Shuffle Write</div>
                <div className="tabular-nums text-slate-200">
                  {formatBytes(telemetry.shuffle_write_bytes)}
                </div>
              </div>
            )}
            {telemetry.disk_spill_bytes != null && (
              <div className="rounded border border-[#243047] bg-[#090D14] p-2">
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
              <div className="rounded border border-[#243047] bg-[#090D14] p-2">
                <div className="text-[10px] text-slate-500">Delta Scanned</div>
                <div className="tabular-nums text-slate-200">
                  {formatInteger(telemetry.delta_files_scanned)}
                  {totalFiles ? ` / ${formatInteger(totalFiles)}` : ""}
                </div>
              </div>
            )}
            {telemetry.delta_files_skipped != null && (
              <div className="rounded border border-[#243047] bg-[#090D14] p-2">
                <div className="text-[10px] text-slate-500">Delta Skipped</div>
                <div className="tabular-nums font-semibold text-[#10B981]">
                  {formatInteger(telemetry.delta_files_skipped)}
                  {totalFiles && totalFiles > 0
                    ? ` (${((telemetry.delta_files_skipped / totalFiles) * 100).toFixed(1)}%)`
                    : ""}
                </div>
              </div>
            )}
            {telemetry.delta_commit_version != null && (
              <div className="rounded border border-[#243047] bg-[#090D14] p-2">
                <div className="text-[10px] text-slate-500">Commit Version</div>
                <div className="tabular-nums text-[#22D3EE]">
                  v{telemetry.delta_commit_version}
                </div>
              </div>
            )}
            {telemetry.output_checksum_match != null && (
              <div className="rounded border border-[#243047] bg-[#090D14] p-2">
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
    </div>
  );
}

function renderRichVisual(
  artifact: RichVisualArtifact,
  lens: "customer" | "developer",
  activeLineageValue: string | null,
): ReactElement {
  const {
    caption,
    renderer,
    summary_kpis: kpis = [],
    spec,
  } = artifact;

  return (
    <div className="min-w-0 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[#243047] bg-[#1A2234] p-3">
        <div className="flex items-center gap-2 min-w-0">
          <BarChart3 className="h-4 w-4 shrink-0 text-[#22D3EE]" aria-hidden="true" />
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

      {kpis.length > 0 && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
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

      {renderer === "markdown_table" && typeof spec === "string" && (
        <pre className="overflow-x-auto rounded-md border border-[#243047] bg-[#090D14] p-3 font-mono text-xs text-slate-200 whitespace-pre">
          {spec}
        </pre>
      )}

      {lens === "developer" && typeof spec !== "string" && (
        <div className="space-y-1">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Visual Spec Preview ({renderer})
          </div>
          <pre className="max-h-60 overflow-auto rounded-md border border-[#243047] bg-[#090D14] p-2.5 font-mono text-[11px] text-slate-300">
            {JSON.stringify(spec, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
}

export function GenericArtifactCard({
  artifact,
  envelope,
  lens,
  activeLineageValue,
}: ArtifactRendererProps<GlassboxArtifact>): ReactElement {
  let body: ReactElement;

  switch (artifact.artifact_type) {
    case "table_delta":
      body = renderTableDelta(artifact, lens, activeLineageValue);
      break;
    case "metric_compare":
      body = renderMetricCompare(artifact, lens, activeLineageValue);
      break;
    case "rich_visual":
      body = renderRichVisual(artifact, lens, activeLineageValue);
      break;
    default: {
      const entries = Object.entries(
        artifact as unknown as Record<string, unknown>,
      ).filter(([k]) => k !== "artifact_type" && k !== "display_meta");
      body = (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
          {entries.map(([k, v]) => (
            <div
              key={k}
              className="rounded-md border border-[#243047] bg-[#1A2234]/70 p-2.5 font-mono text-xs"
            >
              <div className="text-[10px] uppercase text-slate-400">{k}</div>
              <div className="mt-0.5 text-slate-200 break-all">
                <LineageValue
                  value={typeof v === "object" ? JSON.stringify(v) : String(v)}
                  activeLineageValue={activeLineageValue}
                />
              </div>
            </div>
          ))}
        </div>
      );
      break;
    }
  }

  return (
    <section
      data-testid={`artifact-generic-${artifact.artifact_type}`}
      className="min-w-0 space-y-4 rounded-lg border border-[#243047] bg-[#111827] p-4"
    >
      <ArtifactCardHeader
        envelope={envelope}
        artifactDisplayMeta={artifact.display_meta}
        lens={lens}
        activeLineageValue={activeLineageValue}
      />

      {body}

      {lens === "developer" && (
        <div
          data-testid="generic-developer-json"
          className="min-w-0 space-y-1.5 border-t border-[#243047] pt-3"
        >
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Raw Payload (Read-Only)
          </div>
          <pre className="max-h-72 overflow-auto rounded-md border border-[#243047] bg-[#090D14] p-3 font-mono text-[11px] leading-relaxed text-slate-300">
            {JSON.stringify(artifact, null, 2)}
          </pre>
        </div>
      )}
    </section>
  );
}
