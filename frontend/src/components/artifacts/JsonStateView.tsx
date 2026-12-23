import { useState, type ReactElement } from "react";
import {
  AlertTriangle,
  ArrowRight,
  ChevronDown,
  ChevronRight,
  GitCommitHorizontal,
} from "lucide-react";
import type { JsonStateArtifact, Rfc6902Op } from "../../contracts/generated";
import { applyJsonPatchSafe, decodeJsonPointer } from "../../store/rfc6902";
import { ArtifactCardHeader, LineageValue } from "./displayMeta";
import type { ArtifactRendererProps } from "./types";

const OP_BADGE_STYLES: Readonly<Record<Rfc6902Op, string>> = {
  add: "border-[#10B981]/50 bg-[#10B981]/15 text-[#10B981]",
  replace: "border-[#22D3EE]/50 bg-[#22D3EE]/15 text-[#22D3EE]",
  remove: "border-[#EF4444]/60 bg-[#EF4444]/15 text-[#EF4444]",
  move: "border-[#F59E0B]/60 bg-[#F59E0B]/15 text-[#F59E0B]",
  copy: "border-[#F59E0B]/60 bg-[#F59E0B]/15 text-[#F59E0B]",
  test: "border-slate-500/40 bg-slate-700/30 text-slate-300",
};

function getTopLevelPatchKey(pointer: string): string | null {
  try {
    const segments = decodeJsonPointer(pointer);
    return segments[0] ?? null;
  } catch {
    return null;
  }
}

function formatStateValue(val: unknown): string {
  if (val === undefined) {
    return "undefined";
  }
  if (val === null) {
    return "null";
  }
  if (typeof val === "string") {
    return val;
  }
  if (typeof val === "number" || typeof val === "boolean") {
    return String(val);
  }
  return JSON.stringify(val);
}

function formatJsonInline(val: unknown): string {
  if (val === undefined) {
    return "—";
  }
  return JSON.stringify(val);
}

function humanizeKey(key: string): string {
  return key
    .replace(/_/g, " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function renderStatePanel(
  title: string,
  stateObj: Readonly<Record<string, unknown>> | null,
  changedKeySet: ReadonlySet<string>,
  accent: "before" | "after",
  activeLineageValue: string | null,
): ReactElement {
  const entries = stateObj ? Object.entries(stateObj) : [];

  return (
    <div className="min-w-0 rounded-md border border-[#243047] bg-[#090D14] overflow-hidden">
      <div className="flex items-center justify-between border-b border-[#243047] bg-[#1A2234]/75 px-3 py-1.5">
        <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-slate-300">
          {title}
        </span>
        <span className="font-mono text-[10px] tabular-nums text-slate-500">
          {entries.length} keys
        </span>
      </div>
      {stateObj === null ? (
        <div className="p-3 font-mono text-xs italic text-slate-500">
          null (snapshot not captured)
        </div>
      ) : (
        <div className="overflow-x-auto p-2.5 font-mono text-xs leading-relaxed">
          <div className="text-slate-500">{"{"}</div>
          {entries.map(([key, val], idx) => {
            const isChanged = changedKeySet.has(key);
            const rowHighlight = isChanged
              ? accent === "before"
                ? "border-l-2 border-[#F59E0B] bg-[#F59E0B]/10"
                : "border-l-2 border-[#22D3EE] bg-[#22D3EE]/10"
              : "border-l-2 border-transparent";

            return (
              <div
                key={key}
                data-changed={isChanged ? "true" : undefined}
                className={`pl-3 pr-2 py-0.5 whitespace-nowrap ${rowHighlight}`}
              >
                <span className="text-[#22D3EE]">&quot;{key}&quot;</span>
                <span className="text-slate-400">: </span>
                <LineageValue
                  value={formatJsonInline(val)}
                  activeLineageValue={activeLineageValue}
                  className={
                    typeof val === "number" || typeof val === "boolean"
                      ? "tabular-nums text-[#F59E0B]"
                      : typeof val === "string"
                        ? "text-[#10B981]"
                        : "text-slate-300"
                  }
                />
                {idx < entries.length - 1 && (
                  <span className="text-slate-500">,</span>
                )}
              </div>
            );
          })}
          <div className="text-slate-500">{"}"}</div>
        </div>
      )}
    </div>
  );
}

export function JsonStateView({
  artifact,
  envelope,
  lens,
  activeLineageValue,
  reconstructedState,
}: ArtifactRendererProps<JsonStateArtifact>): ReactElement {
  // SURGICAL LOCK 2: customer defaults collapsed, developer defaults expanded; resets on lens or artifact change.
  const stateKey = `${lens}:${envelope.artifact_id}`;
  const [trackedKey, setTrackedKey] = useState<string>(stateKey);
  const [isDiffExpanded, setIsDiffExpanded] = useState<boolean>(
    lens === "developer",
  );

  if (trackedKey !== stateKey) {
    setTrackedKey(stateKey);
    setIsDiffExpanded(lens === "developer");
  }

  const toggleDiff = (): void => {
    setIsDiffExpanded((prev) => !prev);
  };

  const beforeState: Readonly<Record<string, unknown>> | null =
    artifact.before_state ?? reconstructedState?.before ?? null;
  const hasPrecomputedAfter =
    reconstructedState?.after !== undefined && reconstructedState.after !== null;
  const fallbackPatchResult =
    !hasPrecomputedAfter && !reconstructedState?.error
      ? applyJsonPatchSafe(beforeState ?? {}, artifact.patch_rfc6902)
      : null;
  const patchError: string | null =
    reconstructedState?.error ?? fallbackPatchResult?.error ?? null;
  const afterState: Readonly<Record<string, unknown>> | null = hasPrecomputedAfter
    ? (reconstructedState?.after ?? null)
    : patchError === null
      ? (fallbackPatchResult?.state ?? {})
      : null;

  const opCount = artifact.patch_rfc6902.length;
  const hasFromColumn = artifact.patch_rfc6902.some(
    (op) => op.from !== undefined && op.from !== null && op.from !== "",
  );

  const changedKeySet = new Set<string>(artifact.changed_keys);
  for (const op of artifact.patch_rfc6902) {
    const firstSeg = getTopLevelPatchKey(op.path);
    if (firstSeg) {
      changedKeySet.add(firstSeg);
    }
  }

  return (
    <section
      data-testid="artifact-json_state"
      className="min-w-0 space-y-4 rounded-lg border border-[#243047] bg-[#111827] p-4"
    >
      <ArtifactCardHeader
        envelope={envelope}
        artifactDisplayMeta={artifact.display_meta}
        lens={lens}
        activeLineageValue={activeLineageValue}
      />

      {/* State Scope Bar & Dual-Lens Diff Toggle */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[#243047] bg-[#1A2234] px-3 py-2">
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          <GitCommitHorizontal
            className="h-4 w-4 shrink-0 text-[#22D3EE]"
            aria-hidden="true"
          />
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Scope
          </span>
          <span className="font-mono text-xs text-[#22D3EE] break-all">
            <LineageValue
              value={artifact.state_scope}
              activeLineageValue={activeLineageValue}
            />
          </span>
        </div>

        <button
          type="button"
          data-testid="json-state-diff-toggle"
          aria-expanded={isDiffExpanded}
          onClick={toggleDiff}
          className="inline-flex items-center gap-1.5 rounded border border-[#243047] bg-[#090D14] px-2.5 py-1 font-mono text-xs text-slate-200 transition-colors hover:border-[#22D3EE] hover:text-[#22D3EE] cursor-pointer"
        >
          {isDiffExpanded ? (
            <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
          )}
          <span className="tabular-nums">
            {isDiffExpanded
              ? "Hide RFC 6902 Diff"
              : `Show RFC 6902 Diff (${opCount} ${opCount === 1 ? "op" : "ops"})`}
          </span>
        </button>
      </div>

      {/* Patch Rejection Fallback Notice */}
      {patchError !== null && (
        <div
          role="alert"
          data-testid="json-state-patch-error"
          className="flex items-start gap-2.5 rounded-md border border-[#EF4444]/60 bg-[#EF4444]/10 px-3 py-2.5 text-xs text-slate-200"
        >
          <AlertTriangle
            className="mt-0.5 h-4 w-4 shrink-0 text-[#EF4444]"
            aria-hidden="true"
          />
          <div className="min-w-0 space-y-0.5">
            <div className="font-mono text-[11px] font-semibold uppercase tracking-wider text-[#EF4444]">
              RFC 6902 Patch Blocked — Preserving Before State
            </div>
            <p className="font-mono text-xs text-slate-300 break-words">
              {patchError}
            </p>
          </div>
        </div>
      )}

      {/* Changed Keys Summary Cards */}
      {artifact.changed_keys.length > 0 && (
        <div className="min-w-0 space-y-2">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Updated State Fields ({artifact.changed_keys.length})
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {artifact.changed_keys.map((key) => {
              const prevVal =
                beforeState && Object.prototype.hasOwnProperty.call(beforeState, key)
                  ? beforeState[key]
                  : undefined;
              const matchedPatch = [...artifact.patch_rfc6902]
                .reverse()
                .find((op) => getTopLevelPatchKey(op.path) === key);
              const nextVal =
                afterState && Object.prototype.hasOwnProperty.call(afterState, key)
                  ? afterState[key]
                  : patchError === null
                    ? matchedPatch?.value
                    : undefined;

              return (
                <div
                  key={key}
                  className="min-w-0 rounded-md border border-[#243047] bg-[#1A2234]/70 px-3 py-2 space-y-1"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-medium text-slate-200 truncate">
                      {lens === "developer" ? key : humanizeKey(key)}
                    </span>
                    {lens === "developer" && (
                      <span className="font-mono text-[10px] text-slate-500">
                        /{key}
                      </span>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5 font-mono text-xs">
                    {prevVal !== undefined && (
                      <>
                        <span className="rounded border border-[#243047] bg-[#090D14] px-1.5 py-0.5 tabular-nums text-slate-400 line-through">
                          {formatStateValue(prevVal)}
                        </span>
                        <ArrowRight
                          className="h-3 w-3 shrink-0 text-slate-500"
                          aria-hidden="true"
                        />
                      </>
                    )}
                    {patchError !== null ? (
                      <span className="rounded border border-[#EF4444]/50 bg-[#EF4444]/10 px-1.5 py-0.5 font-semibold text-[#EF4444]">
                        unapplied (blocked)
                      </span>
                    ) : (
                      <span className="rounded border border-[#22D3EE]/40 bg-[#22D3EE]/10 px-1.5 py-0.5 font-semibold tabular-nums text-[#22D3EE]">
                        <LineageValue
                          value={formatStateValue(nextVal)}
                          activeLineageValue={activeLineageValue}
                        />
                      </span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Expandable RFC 6902 Patch Panel + Side-by-Side Before -> After Diff */}
      {isDiffExpanded && (
        <div
          data-testid="json-state-patch-panel"
          className="min-w-0 space-y-3 border-t border-[#243047] pt-3"
        >
          <div className="space-y-1.5">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              RFC 6902 Patch Operations ({opCount})
            </div>
            <div className="overflow-x-auto rounded-md border border-[#243047]">
              <table className="w-full border-collapse text-left font-mono text-xs">
                <thead className="bg-[#1A2234] text-[11px] uppercase tracking-wider text-slate-400">
                  <tr>
                    <th className="border-b border-[#243047] px-2.5 py-1.5 w-24">
                      op
                    </th>
                    <th className="border-b border-[#243047] px-2.5 py-1.5">
                      path
                    </th>
                    {hasFromColumn && (
                      <th className="border-b border-[#243047] px-2.5 py-1.5">
                        from
                      </th>
                    )}
                    <th className="border-b border-[#243047] px-2.5 py-1.5">
                      value
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#243047]/70 bg-[#090D14]">
                  {artifact.patch_rfc6902.map((op, idx) => (
                    <tr key={`op-${idx}-${op.op}-${op.path}`}>
                      <td className="whitespace-nowrap px-2.5 py-1.5">
                        <span
                          className={`inline-flex rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase ${OP_BADGE_STYLES[op.op]}`}
                        >
                          {op.op}
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-2.5 py-1.5 text-slate-200">
                        {op.path}
                      </td>
                      {hasFromColumn && (
                        <td className="whitespace-nowrap px-2.5 py-1.5 text-[#F59E0B]">
                          {op.from ?? "—"}
                        </td>
                      )}
                      <td className="px-2.5 py-1.5 text-slate-200 break-all">
                        <LineageValue
                          value={formatJsonInline(op.value)}
                          activeLineageValue={activeLineageValue}
                          className="tabular-nums"
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 min-w-0">
            {renderStatePanel(
              "Before State",
              beforeState,
              changedKeySet,
              "before",
              activeLineageValue,
            )}
            {patchError !== null ? (
              <div
                data-testid="json-state-after-fallback"
                className="min-w-0 rounded-md border border-[#EF4444]/50 bg-[#090D14] overflow-hidden"
              >
                <div className="flex items-center justify-between border-b border-[#EF4444]/40 bg-[#1A2234]/75 px-3 py-1.5">
                  <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-[#EF4444]">
                    After State (Fallback)
                  </span>
                  <span className="font-mono text-[10px] uppercase text-[#EF4444]">
                    patch rejected
                  </span>
                </div>
                <div className="p-3 font-mono text-xs text-slate-300 space-y-1.5">
                  <p className="text-[#EF4444]">
                    Unable to compute After State safely; Before State preserved without mutation.
                  </p>
                  <p className="text-slate-400 break-words">{patchError}</p>
                </div>
              </div>
            ) : (
              renderStatePanel(
                "After State",
                afterState,
                changedKeySet,
                "after",
                activeLineageValue,
              )
            )}
          </div>
        </div>
      )}
    </section>
  );
}
