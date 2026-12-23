import type { ReactElement } from "react";
import {
  CheckCircle2,
  Database,
  FileText,
  Layers,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import type {
  SourceManifestArtifact,
  TableColumnSchema,
} from "../../contracts/generated";
import {
  ArtifactCardHeader,
  formatInteger,
  LineageValue,
} from "./displayMeta";
import type { ArtifactRendererProps } from "./types";

const MAX_SAMPLE_ROWS = 25;

function renderSnapshotCell(
  value: string | number | boolean | null | undefined,
  col: TableColumnSchema,
  activeLineageValue: string | null,
): ReactElement {
  if (value === "<10 (Suppressed)" || col.value_type === "suppressed") {
    return (
      <span className="inline-flex items-center rounded border border-[#F59E0B]/60 bg-[#F59E0B]/15 px-1.5 py-0.5 font-mono text-[11px] font-medium text-[#F59E0B]">
        {String(value ?? "<10 (Suppressed)")}
      </span>
    );
  }

  if (col.value_type === "decimal_str") {
    return (
      <LineageValue
        value={value}
        activeLineageValue={activeLineageValue}
        className="font-mono tabular-nums text-slate-100"
      />
    );
  }

  if (col.value_type === "integer" || col.value_type === "float") {
    return (
      <LineageValue
        value={value}
        activeLineageValue={activeLineageValue}
        className="font-mono tabular-nums text-slate-200"
      />
    );
  }

  return (
    <LineageValue
      value={value}
      activeLineageValue={activeLineageValue}
      className="font-mono text-slate-200"
    />
  );
}

export function SourceManifestView({
  artifact,
  envelope,
  lens,
  activeLineageValue,
}: ArtifactRendererProps<SourceManifestArtifact>): ReactElement {
  const {
    zero_phi_attestation: attestation,
    base_generator: generator,
    prep_enrichment_chain: prepChain = [],
    intake_quality_gates: dqdGates = [],
    policy_corpus_refs: policyRefs = [],
    raw_entity_snapshots: snapshots = [],
  } = artifact;

  const passedGateCount = dqdGates.filter((g) => g.passed).length;
  const allGatesPassed = dqdGates.length > 0 && passedGateCount === dqdGates.length;
  const generatorParams = Object.entries(generator.parameters ?? {});

  return (
    <section
      data-testid="artifact-source_manifest"
      className="min-w-0 space-y-4 rounded-lg border border-[#243047] bg-[#111827] p-4"
    >
      <ArtifactCardHeader
        envelope={envelope}
        artifactDisplayMeta={artifact.display_meta}
        lens={lens}
        activeLineageValue={activeLineageValue}
      />

      {/* Zero-PHI Attestation Header */}
      <div
        data-testid="manifest-zero-phi"
        className={`flex flex-wrap items-center justify-between gap-2 rounded-md border px-3 py-2.5 ${
          attestation.is_synthetic
            ? "border-[#10B981]/50 bg-[#10B981]/10"
            : "border-[#EF4444]/60 bg-[#EF4444]/15"
        }`}
      >
        <div className="flex items-center gap-2.5 min-w-0">
          {attestation.is_synthetic ? (
            <ShieldCheck
              className="h-5 w-5 shrink-0 text-[#10B981]"
              aria-hidden="true"
            />
          ) : (
            <ShieldAlert
              className="h-5 w-5 shrink-0 text-[#EF4444]"
              aria-hidden="true"
            />
          )}
          <div className="min-w-0">
            <div
              className={`text-xs font-semibold uppercase tracking-wide ${
                attestation.is_synthetic ? "text-[#10B981]" : "text-[#EF4444]"
              }`}
            >
              {attestation.badge_label}
            </div>
            <div className="font-mono text-[11px] text-slate-300 truncate">
              Verified by {attestation.verified_by}
            </div>
          </div>
        </div>
        <span
          className={`rounded border px-2 py-0.5 font-mono text-[11px] font-semibold uppercase ${
            attestation.is_synthetic
              ? "border-[#10B981]/50 bg-[#10B981]/15 text-[#10B981]"
              : "border-[#EF4444]/60 bg-[#EF4444]/20 text-[#EF4444]"
          }`}
        >
          {attestation.is_synthetic ? "SYNTHETIC PASS" : "PHI ATTESTATION FAILED"}
        </span>
      </div>

      {/* Base Generator Strip */}
      <div className="min-w-0 rounded-md border border-[#243047] bg-[#1A2234] p-3 space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <Database className="h-4 w-4 shrink-0 text-[#22D3EE]" aria-hidden="true" />
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Base Generator
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2 font-mono text-xs">
            <span className="font-semibold text-slate-100">{generator.tool}</span>
            <span className="rounded border border-[#243047] bg-[#090D14] px-1.5 py-0.5 tabular-nums text-slate-300">
              v{generator.version}
            </span>
            {generator.seed != null && (
              <span className="rounded border border-[#22D3EE]/30 bg-[#22D3EE]/10 px-1.5 py-0.5 tabular-nums text-[#22D3EE]">
                seed={generator.seed}
              </span>
            )}
          </div>
        </div>
        {generatorParams.length > 0 && (
          <div className="flex flex-wrap gap-1.5 pt-1 border-t border-[#243047]/70">
            {generatorParams.map(([paramKey, paramVal]) => (
              <span
                key={paramKey}
                className="inline-flex items-center gap-1 rounded border border-[#243047] bg-[#090D14] px-2 py-0.5 font-mono text-[11px]"
              >
                <span className="text-slate-400">{paramKey}:</span>
                <span className="tabular-nums text-slate-200">
                  {String(paramVal)}
                </span>
              </span>
            ))}
          </div>
        )}
      </div>

      {/* Prep Enrichment Chain Stepper */}
      {prepChain.length > 0 && (
        <div className="min-w-0 space-y-2">
          <div className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-[#22D3EE]" aria-hidden="true" />
            <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Prep Enrichment Chain ({prepChain.length})
            </h4>
          </div>
          <ol className="space-y-2">
            {prepChain.map((step, index) => (
              <li
                key={step.step_id}
                className="flex flex-wrap items-start justify-between gap-2 rounded-md border border-[#243047] bg-[#1A2234]/70 px-3 py-2"
              >
                <div className="flex items-start gap-2.5 min-w-0 flex-1">
                  <span className="mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded border border-[#22D3EE]/40 bg-[#22D3EE]/10 font-mono text-[11px] font-semibold tabular-nums text-[#22D3EE]">
                    {index + 1}
                  </span>
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs font-semibold text-slate-100">
                        {step.name}
                      </span>
                      {lens === "developer" && (
                        <span className="font-mono text-[11px] text-slate-400">
                          {step.step_id}
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-slate-300 leading-snug">
                      {step.description}
                    </p>
                  </div>
                </div>
                {step.record_count_out != null && (
                  <span className="shrink-0 rounded border border-[#243047] bg-[#090D14] px-2 py-0.5 font-mono text-[11px] tabular-nums text-slate-200">
                    {formatInteger(step.record_count_out)} out
                  </span>
                )}
              </li>
            ))}
          </ol>
        </div>
      )}

      {/* Intake Quality Gates (Kahn DQD) */}
      {dqdGates.length > 0 && (
        <div data-testid="manifest-dqd-grid" className="min-w-0 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Intake Quality Gates (Kahn DQD)
            </h4>
            <span
              data-testid="manifest-dqd-summary"
              className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 font-mono text-xs font-semibold tabular-nums ${
                allGatesPassed
                  ? "border-[#10B981]/50 bg-[#10B981]/15 text-[#10B981]"
                  : "border-[#EF4444]/60 bg-[#EF4444]/15 text-[#EF4444]"
              }`}
            >
              {passedGateCount}/{dqdGates.length} Passed
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {dqdGates.map((gate) => (
              <div
                key={gate.gate_id}
                className="min-w-0 rounded-md border border-[#243047] bg-[#1A2234]/60 p-2.5 space-y-1"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="font-mono text-[11px] text-slate-400">
                      {gate.gate_id}
                    </div>
                    <div className="text-xs font-medium text-slate-100 leading-snug">
                      {gate.gate_name}
                    </div>
                  </div>
                  <span
                    className={`inline-flex shrink-0 items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase ${
                      gate.passed
                        ? "border-[#10B981]/50 bg-[#10B981]/15 text-[#10B981]"
                        : "border-[#EF4444]/60 bg-[#EF4444]/15 text-[#EF4444]"
                    }`}
                  >
                    {gate.passed ? (
                      <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                    ) : (
                      <XCircle className="h-3 w-3" aria-hidden="true" />
                    )}
                    {gate.passed ? "PASS" : "FAIL"}
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-3 font-mono text-[11px] tabular-nums text-slate-400">
                  <span>checked: {formatInteger(gate.checked_records)}</span>
                  <span
                    className={
                      gate.failed_records > 0 ? "text-[#EF4444]" : "text-slate-400"
                    }
                  >
                    failed: {formatInteger(gate.failed_records)}
                  </span>
                </div>

                {lens === "developer" && gate.details && (
                  <p className="pt-1 border-t border-[#243047]/60 text-[11px] text-slate-400 leading-snug">
                    {gate.details}
                  </p>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Policy Corpus Refs */}
      {policyRefs.length > 0 && (
        <div className="min-w-0 space-y-1.5">
          <div className="flex items-center gap-1.5">
            <FileText className="h-3.5 w-3.5 text-[#22D3EE]" aria-hidden="true" />
            <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Policy Corpus References ({policyRefs.length})
            </h4>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {policyRefs.map((ref) => (
              <span
                key={ref}
                className="rounded border border-[#243047] bg-[#1A2234] px-2 py-0.5 font-mono text-[11px] text-slate-200"
              >
                <LineageValue
                  value={ref}
                  activeLineageValue={activeLineageValue}
                />
              </span>
            ))}
          </div>
        </div>
      )}

      {/* Bounded Raw Entity Snapshots (<= 25 rows) */}
      {snapshots.length > 0 && (
        <div className="min-w-0 space-y-3">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Raw Entity Snapshots
          </h4>
          {snapshots.map((snapshot) => {
            const boundedRows = (snapshot.sample_rows ?? []).slice(0, MAX_SAMPLE_ROWS);
            return (
              <div
                key={snapshot.table_name}
                className="min-w-0 space-y-2 rounded-md border border-[#243047] bg-[#090D14]/70 p-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2 min-w-0">
                    <span className="font-mono text-xs font-semibold text-[#22D3EE] break-all">
                      <LineageValue
                        value={snapshot.table_name}
                        activeLineageValue={activeLineageValue}
                      />
                    </span>
                    {lens === "developer" && (
                      <span className="font-mono text-[11px] text-slate-400">
                        pk={snapshot.primary_key} · lineage={snapshot.lineage_key_field}
                      </span>
                    )}
                  </div>
                  <span className="font-mono text-[11px] tabular-nums text-slate-300">
                    {formatInteger(snapshot.total_rows)} total rows
                  </span>
                </div>

                {boundedRows.length > 0 ? (
                  <div className="overflow-x-auto rounded border border-[#243047]">
                    <table className="w-full border-collapse text-left text-xs">
                      <thead className="bg-[#1A2234] text-[11px] text-slate-300">
                        <tr>
                          {snapshot.columns.map((col) => (
                            <th
                              key={col.name}
                              className={`whitespace-nowrap border-b border-[#243047] px-2.5 py-1.5 font-mono font-semibold ${
                                col.value_type === "decimal_str" ||
                                col.value_type === "integer" ||
                                col.value_type === "float"
                                  ? "text-right"
                                  : "text-left"
                              }`}
                            >
                              <div>{col.name}</div>
                              {lens === "developer" && (
                                <div className="text-[10px] font-normal text-slate-500">
                                  {col.value_type}
                                </div>
                              )}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#243047]/70 bg-[#111827]">
                        {boundedRows.map((row, rowIdx) => (
                          <tr key={`${snapshot.table_name}-row-${rowIdx}`}>
                            {snapshot.columns.map((col) => (
                              <td
                                key={col.name}
                                className={`whitespace-nowrap px-2.5 py-1.5 ${
                                  col.value_type === "decimal_str" ||
                                  col.value_type === "integer" ||
                                  col.value_type === "float"
                                    ? "text-right"
                                    : "text-left"
                                }`}
                              >
                                {renderSnapshotCell(
                                  row[col.name],
                                  col,
                                  activeLineageValue,
                                )}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p className="text-xs italic text-slate-500">
                    No sample rows captured.
                  </p>
                )}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
