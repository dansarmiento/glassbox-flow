import { useState, type ReactElement } from "react";
import {
  Check,
  CheckCircle2,
  Copy,
  Filter,
  ShieldAlert,
  ShieldCheck,
  Table2,
  XCircle,
} from "lucide-react";
import type {
  SnapshotSide,
  SuppressedCell,
  TableColumnSchema,
  TableDeltaArtifact,
  TableSnapshot,
} from "../../contracts/generated";
import {
  formatDecimalString,
  formatUsdDecimalString,
  isDecimalString,
  isUsdField,
} from "./decimalFormat";
import {
  ArtifactCardHeader,
  formatInteger,
  LineageValue,
  truncateSha256,
} from "./displayMeta";
import type { ArtifactRendererProps } from "./types";

const MAX_SAMPLE_ROWS = 25;
const SUPPRESSED_MARKER = "<10 (Suppressed)";

type CellPrimitive = string | number | boolean | null | undefined;
type SampleRow = Readonly<Record<string, string | number | boolean | null>>;

function isNumericColumn(col: TableColumnSchema): boolean {
  return (
    col.value_type === "decimal_str" ||
    col.value_type === "integer" ||
    col.value_type === "float"
  );
}

function formatHighlightValue(
  raw: string,
  column: string,
  metricLabel: string,
): string {
  if (!isDecimalString(raw)) {
    return raw;
  }
  return isUsdField(column, metricLabel)
    ? formatUsdDecimalString(raw)
    : formatDecimalString(raw);
}

function formatCellDisplay(
  cellVal: CellPrimitive,
  col: TableColumnSchema,
): { readonly display: CellPrimitive; readonly title?: string } {
  if (cellVal === null || cellVal === undefined) {
    return { display: cellVal };
  }

  if (col.value_type === "decimal_str") {
    const raw = String(cellVal);
    const formatted = isUsdField(col.name)
      ? formatUsdDecimalString(raw)
      : formatDecimalString(raw);
    return { display: formatted, title: raw };
  }

  if (col.value_type === "integer" && typeof cellVal === "number") {
    return {
      display: Number.isFinite(cellVal) ? formatInteger(cellVal) : String(cellVal),
      title: String(cellVal),
    };
  }

  if (col.value_type === "float" && typeof cellVal === "number") {
    return {
      display: Number.isFinite(cellVal)
        ? cellVal.toLocaleString("en-US", { maximumFractionDigits: 4 })
        : String(cellVal),
      title: String(cellVal),
    };
  }

  return { display: cellVal };
}

function rowMatchesLineage(
  row: SampleRow,
  columns: readonly TableColumnSchema[],
  needle: string,
): boolean {
  if (needle.length === 0) {
    return false;
  }
  for (const col of columns) {
    const rawVal = row[col.name];
    if (rawVal === null || rawVal === undefined) {
      continue;
    }
    if (String(rawVal).includes(needle)) {
      return true;
    }
    const { display } = formatCellDisplay(rawVal, col);
    if (display !== null && display !== undefined && String(display).includes(needle)) {
      return true;
    }
  }
  return false;
}

function computeRowDiffMask(
  beforeRows: readonly SampleRow[],
  afterRows: readonly SampleRow[],
  allColumnNames: readonly string[],
): readonly boolean[] {
  const maxLen = Math.max(beforeRows.length, afterRows.length);
  const diffMask: boolean[] = [];

  for (let i = 0; i < maxLen; i += 1) {
    const bRow = beforeRows[i];
    const aRow = afterRows[i];
    if (!bRow || !aRow) {
      diffMask.push(true);
      continue;
    }
    let differs = false;
    for (const colName of allColumnNames) {
      if (bRow[colName] !== aRow[colName]) {
        differs = true;
        break;
      }
    }
    diffMask.push(differs);
  }

  return diffMask;
}

interface SnapshotTableProps {
  readonly snapshot: TableSnapshot;
  readonly otherSnapshot: TableSnapshot;
  readonly side: SnapshotSide;
  readonly suppressedMap: ReadonlyMap<string, SuppressedCell>;
  readonly columnPolicyFallback: ReadonlyMap<string, string>;
  readonly activeLineageValue: string | null;
  readonly diffOnly: boolean;
  readonly rowDiffMask: readonly boolean[];
}

function SnapshotTable({
  snapshot,
  otherSnapshot,
  side,
  suppressedMap,
  columnPolicyFallback,
  activeLineageValue,
  diffOnly,
  rowDiffMask,
}: SnapshotTableProps): ReactElement {
  const boundedRows = (snapshot.sample_rows ?? []).slice(0, MAX_SAMPLE_ROWS);
  const otherRows = (otherSnapshot.sample_rows ?? []).slice(0, MAX_SAMPLE_ROWS);
  const needle = activeLineageValue?.trim() ?? "";

  const indexedRows = boundedRows
    .map((row, origIdx) => ({ row, origIdx }))
    .filter(({ origIdx }) => !diffOnly || Boolean(rowDiffMask[origIdx]));

  return (
    <div
      data-testid={`table-delta-snapshot-${side}`}
      className="min-w-0 space-y-2 rounded-md border border-[#243047] bg-[#090D14]/70 p-2.5"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <span className="rounded border border-[#243047] bg-[#1A2234] px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-slate-400">
            {side}
          </span>
          <span className="text-xs font-semibold text-slate-200 truncate">
            {snapshot.label}
          </span>
        </div>
        <div className="flex items-center gap-2 font-mono text-[11px] tabular-nums text-slate-400">
          <span>{formatInteger(snapshot.row_count)} rows</span>
          <span>·</span>
          <span>null {(snapshot.null_rate * 100).toFixed(1)}%</span>
        </div>
      </div>

      {indexedRows.length > 0 ? (
        <div className="overflow-x-auto rounded border border-[#243047]">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="bg-[#1A2234] text-[11px] text-slate-300">
              <tr>
                {snapshot.columns.map((col) => (
                  <th
                    key={col.name}
                    className={`whitespace-nowrap border-b border-[#243047] px-2.5 py-1.5 font-mono font-semibold ${
                      isNumericColumn(col) ? "text-right" : "text-left"
                    }`}
                  >
                    {col.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-[#243047]/70 bg-[#111827]">
              {indexedRows.map(({ row, origIdx }) => {
                const isLineageRow = rowMatchesLineage(row, snapshot.columns, needle);
                const otherRow = otherRows[origIdx];

                return (
                  <tr
                    key={`${side}-r-${origIdx}`}
                    data-row-index={origIdx}
                    data-lineage-row={isLineageRow ? "true" : undefined}
                    className={
                      isLineageRow
                        ? "bg-[#22D3EE]/8 ring-1 ring-inset ring-[#22D3EE]/35"
                        : undefined
                    }
                  >
                    {snapshot.columns.map((col) => {
                      const cellVal = row[col.name];
                      const otherVal = otherRow ? otherRow[col.name] : undefined;
                      const cellChanged = otherRow !== undefined && cellVal !== otherVal;
                      const supKey = `${side}:${origIdx}:${col.name}`;
                      const supRecord = suppressedMap.get(supKey);
                      const isSuppressed =
                        cellVal === SUPPRESSED_MARKER || supRecord !== undefined;

                      const policyCode =
                        supRecord?.policy_code ?? columnPolicyFallback.get(col.name);
                      const supTitle = policyCode
                        ? `Small-cell privacy policy: ${policyCode}`
                        : "Small-cell privacy suppression";

                      const { display, title } = formatCellDisplay(cellVal, col);

                      return (
                        <td
                          key={col.name}
                          data-cell-changed={cellChanged ? "true" : undefined}
                          className={`whitespace-nowrap px-2.5 py-1.5 ${
                            isNumericColumn(col) ? "text-right" : "text-left"
                          } ${cellChanged ? "bg-[#F59E0B]/10" : ""}`}
                        >
                          {isSuppressed ? (
                            <span
                              data-testid="suppressed-cell-badge"
                              title={supTitle}
                              className="inline-flex items-center rounded border border-[#F59E0B]/60 bg-[#F59E0B]/15 px-1.5 py-0.5 font-mono text-[11px] font-medium text-[#F59E0B]"
                            >
                              {SUPPRESSED_MARKER}
                            </span>
                          ) : (
                            <span title={title}>
                              <LineageValue
                                value={display}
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
                            </span>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-xs italic text-slate-500">
          {diffOnly
            ? "No differing rows in this snapshot."
            : "No sample rows captured."}
        </p>
      )}
    </div>
  );
}

export function TableDeltaView({
  artifact,
  envelope,
  lens,
  activeLineageValue,
}: ArtifactRendererProps<TableDeltaArtifact>): ReactElement {
  const [diffOnly, setDiffOnly] = useState(false);
  const [copiedChecksum, setCopiedChecksum] = useState(false);

  const {
    table_name: tableName,
    parity_checksum: checksum,
    diff_highlights: highlights = [],
    suppressed_cells: suppressedCells = [],
    before,
    after,
  } = artifact;

  const suppressedMap = new Map<string, SuppressedCell>();
  const columnPolicyFallback = new Map<string, string>();
  for (const sup of suppressedCells) {
    const side: SnapshotSide = sup.snapshot ?? "after";
    suppressedMap.set(`${side}:${sup.row_index}:${sup.column}`, sup);
    if (!columnPolicyFallback.has(sup.column)) {
      columnPolicyFallback.set(sup.column, sup.policy_code);
    }
  }

  const beforeRows = (before.sample_rows ?? []).slice(0, MAX_SAMPLE_ROWS);
  const afterRows = (after.sample_rows ?? []).slice(0, MAX_SAMPLE_ROWS);
  const allColNames = Array.from(
    new Set([
      ...before.columns.map((c) => c.name),
      ...after.columns.map((c) => c.name),
    ]),
  );
  const rowDiffMask = computeRowDiffMask(beforeRows, afterRows, allColNames);
  const differingRowCount = rowDiffMask.filter(Boolean).length;
  const hasRowDifferences = differingRowCount > 0;

  // Deduplicated schema inventory for developer panel
  const mergedSchema = new Map<string, TableColumnSchema>();
  for (const col of before.columns) {
    mergedSchema.set(col.name, col);
  }
  for (const col of after.columns) {
    mergedSchema.set(col.name, col);
  }

  const handleCopyChecksums = (): void => {
    const payload = `reference_sha256=${checksum.reference_sha256}\ncandidate_sha256=${checksum.candidate_sha256}`;
    if (typeof navigator !== "undefined" && navigator.clipboard) {
      void navigator.clipboard.writeText(payload);
    }
    setCopiedChecksum(true);
    window.setTimeout(() => setCopiedChecksum(false), 1400);
  };

  return (
    <section
      data-testid="artifact-table_delta"
      className="min-w-0 space-y-4 rounded-lg border border-[#243047] bg-[#111827] p-4"
    >
      <ArtifactCardHeader
        envelope={envelope}
        artifactDisplayMeta={artifact.display_meta}
        lens={lens}
        activeLineageValue={activeLineageValue}
      />

      {/* Parity Verdict Banner */}
      <div className="min-w-0 rounded-md border border-[#243047] bg-[#1A2234] p-3 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <Table2
              className="h-4 w-4 shrink-0 text-[#22D3EE]"
              aria-hidden="true"
            />
            <span className="font-mono text-xs sm:text-sm font-semibold text-[#22D3EE] break-all">
              <LineageValue
                value={tableName}
                activeLineageValue={activeLineageValue}
              />
            </span>
          </div>

          <span
            data-testid="table-delta-parity-badge"
            className={`inline-flex items-center gap-1.5 rounded border px-2.5 py-0.5 font-mono text-[11px] font-semibold uppercase ${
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
        </div>

        {/* Before / After Row & Null-Rate Pills */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#243047]/70 pt-2">
          <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] tabular-nums">
            <span className="inline-flex items-center gap-1.5 rounded border border-[#243047] bg-[#090D14] px-2 py-0.5 text-slate-300">
              <span className="text-slate-500">Before:</span>
              <span className="text-slate-100">
                {formatInteger(before.row_count)} rows
              </span>
              <span className="text-slate-600">·</span>
              <span className="text-slate-400">
                {(before.null_rate * 100).toFixed(1)}% null
              </span>
            </span>
            <span className="inline-flex items-center gap-1.5 rounded border border-[#243047] bg-[#090D14] px-2 py-0.5 text-slate-300">
              <span className="text-slate-500">After:</span>
              <span className="text-slate-100">
                {formatInteger(after.row_count)} rows
              </span>
              <span className="text-slate-600">·</span>
              <span className="text-slate-400">
                {(after.null_rate * 100).toFixed(1)}% null
              </span>
            </span>
            {lens === "developer" && (
              <span
                title={checksum.candidate_sha256}
                className="rounded border border-[#243047] bg-[#090D14] px-2 py-0.5 text-[10px] text-slate-400"
              >
                sha256:{truncateSha256(checksum.candidate_sha256)}
              </span>
            )}
          </div>

          {hasRowDifferences && (
            <button
              type="button"
              data-testid="table-delta-diff-toggle"
              aria-pressed={diffOnly}
              onClick={() => setDiffOnly((prev) => !prev)}
              className={`inline-flex items-center gap-1.5 rounded border px-2 py-0.5 font-mono text-[11px] transition-colors cursor-pointer ${
                diffOnly
                  ? "border-[#22D3EE] bg-[#22D3EE]/15 text-[#22D3EE] font-semibold"
                  : "border-[#243047] bg-[#090D14] text-slate-300 hover:border-slate-500"
              }`}
            >
              <Filter className="h-3 w-3" aria-hidden="true" />
              <span>
                {diffOnly
                  ? `Differences only (${differingRowCount})`
                  : `All rows (${Math.max(beforeRows.length, afterRows.length)})`}
              </span>
            </button>
          )}
        </div>
      </div>

      {/* Diff Highlights KPI Strip */}
      {highlights.length > 0 && (
        <div
          data-testid="table-delta-diff-highlights"
          className="grid grid-cols-1 sm:grid-cols-2 gap-2.5"
        >
          {highlights.map((hl, idx) => {
            const beforeFmt = formatHighlightValue(
              hl.before_value,
              hl.column,
              hl.metric_label,
            );
            const afterFmt = formatHighlightValue(
              hl.after_value,
              hl.column,
              hl.metric_label,
            );
            const deltaFmt = formatHighlightValue(
              hl.delta_value,
              hl.column,
              hl.metric_label,
            );

            return (
              <div
                key={`${hl.column}-${idx}`}
                className="min-w-0 rounded-md border border-[#243047] bg-[#1A2234]/75 p-3 space-y-1.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-medium text-slate-200 truncate">
                    {hl.metric_label}
                  </span>
                  <span
                    className={`shrink-0 rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase ${
                      hl.is_parity_pass
                        ? "border-[#10B981]/50 bg-[#10B981]/15 text-[#10B981]"
                        : "border-[#EF4444]/60 bg-[#EF4444]/15 text-[#EF4444]"
                    }`}
                  >
                    {hl.is_parity_pass ? "PASS" : "DIFF"}
                  </span>
                </div>

                <div className="flex flex-wrap items-baseline justify-between gap-2 font-mono">
                  <span
                    title={hl.delta_value}
                    className={`text-sm font-semibold tabular-nums ${
                      hl.is_parity_pass ? "text-[#10B981]" : "text-[#F59E0B]"
                    }`}
                  >
                    {deltaFmt}
                  </span>
                  <span className="text-[11px] tabular-nums text-slate-400">
                    <span title={hl.before_value}>{beforeFmt}</span>
                    <span className="mx-1 text-slate-600">→</span>
                    <span title={hl.after_value}>{afterFmt}</span>
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Side-by-Side Before / After Snapshot Tables */}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3 min-w-0">
        <SnapshotTable
          snapshot={before}
          otherSnapshot={after}
          side="before"
          suppressedMap={suppressedMap}
          columnPolicyFallback={columnPolicyFallback}
          activeLineageValue={activeLineageValue}
          diffOnly={diffOnly}
          rowDiffMask={rowDiffMask}
        />
        <SnapshotTable
          snapshot={after}
          otherSnapshot={before}
          side="after"
          suppressedMap={suppressedMap}
          columnPolicyFallback={columnPolicyFallback}
          activeLineageValue={activeLineageValue}
          diffOnly={diffOnly}
          rowDiffMask={rowDiffMask}
        />
      </div>

      {/* Developer Lens Panel */}
      {lens === "developer" && (
        <div
          data-testid="table-delta-developer-panel"
          className="min-w-0 space-y-3 rounded-md border border-[#243047] bg-[#090D14] p-3"
        >
          {/* Full SHA-256 Checksum Comparison */}
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                <ShieldCheck
                  className="h-3.5 w-3.5 text-[#22D3EE]"
                  aria-hidden="true"
                />
                <span>SHA-256 Parity Digests (Full 64-Char)</span>
              </div>
              <button
                type="button"
                data-testid="table-delta-copy-sha256"
                onClick={handleCopyChecksums}
                className="inline-flex items-center gap-1 rounded border border-[#243047] bg-[#1A2234] px-2 py-0.5 font-mono text-[10px] text-slate-200 hover:border-[#22D3EE] transition-colors cursor-pointer"
              >
                {copiedChecksum ? (
                  <>
                    <Check className="h-3 w-3 text-[#10B981]" aria-hidden="true" />
                    <span className="text-[#10B981]">Copied</span>
                  </>
                ) : (
                  <>
                    <Copy className="h-3 w-3" aria-hidden="true" />
                    <span>Copy Digests</span>
                  </>
                )}
              </button>
            </div>

            <div className="grid grid-cols-1 gap-1.5 font-mono text-[11px]">
              <div className="flex flex-wrap items-center gap-2 rounded border border-[#243047] bg-[#111827] px-2.5 py-1.5">
                <span className="w-20 shrink-0 text-slate-500">reference:</span>
                <code className="break-all text-slate-200">
                  {checksum.reference_sha256}
                </code>
              </div>
              <div className="flex flex-wrap items-center gap-2 rounded border border-[#243047] bg-[#111827] px-2.5 py-1.5">
                <span className="w-20 shrink-0 text-slate-500">candidate:</span>
                <code
                  className={`break-all ${
                    checksum.matched ? "text-[#10B981]" : "text-[#EF4444]"
                  }`}
                >
                  {checksum.candidate_sha256}
                </code>
              </div>
            </div>
          </div>

          {/* Column Schema Badges */}
          <div className="space-y-1.5 border-t border-[#243047]/80 pt-2.5">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Column Schema ({mergedSchema.size})
            </div>
            <div className="flex flex-wrap gap-1.5">
              {Array.from(mergedSchema.values()).map((col) => (
                <span
                  key={col.name}
                  title={col.description ?? undefined}
                  className="inline-flex items-center gap-1.5 rounded border border-[#243047] bg-[#1A2234] px-2 py-0.5 font-mono text-[11px]"
                >
                  <span className="text-slate-100">{col.name}</span>
                  <span className="text-[#22D3EE]">{col.value_type}</span>
                  <span className="text-slate-500">
                    {col.nullable === false ? "not null" : "nullable"}
                  </span>
                </span>
              ))}
            </div>
          </div>

          {/* Suppressed Cells Policy Audit List */}
          <div className="space-y-1.5 border-t border-[#243047]/80 pt-2.5">
            <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              <ShieldAlert
                className="h-3.5 w-3.5 text-[#F59E0B]"
                aria-hidden="true"
              />
              <span>
                Small-Cell Privacy Policy Audit ({suppressedCells.length})
              </span>
            </div>
            {suppressedCells.length > 0 ? (
              <ul className="space-y-1 font-mono text-[11px]">
                {suppressedCells.map((sup, idx) => (
                  <li
                    key={`${sup.snapshot ?? "after"}-${sup.row_index}-${sup.column}-${idx}`}
                    className="flex flex-wrap items-center justify-between gap-2 rounded border border-[#F59E0B]/40 bg-[#F59E0B]/10 px-2.5 py-1 text-slate-200"
                  >
                    <span>
                      <span className="text-[#F59E0B] font-semibold">
                        {sup.policy_code}
                      </span>
                      <span className="mx-1.5 text-slate-500">·</span>
                      <span>
                        {sup.snapshot ?? "after"}[row {sup.row_index}].{sup.column}
                      </span>
                    </span>
                    <span className="text-[#F59E0B]">{sup.display_value}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="font-mono text-[11px] text-slate-500">
                No suppressed cell pointers recorded.
              </p>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
