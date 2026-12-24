import { useEffect, useState, type ReactElement } from "react";
import {
  AlertTriangle,
  ArrowRightLeft,
  CheckCircle2,
  Code2,
  Cpu,
  ShieldCheck,
  Terminal,
  XCircle,
} from "lucide-react";
import type {
  CheckSeverity,
  CodeGateArtifact,
  ExecutionStatus,
  OperatorHighlight,
} from "../../contracts/generated";
import { ArtifactCardHeader, formatInteger } from "./displayMeta";
import { SYNTAX_TOKEN_CLASSES, tokenizeCode } from "./syntaxTokenizer";
import type { ArtifactRendererProps } from "./types";

const EXECUTION_STATUS_STYLES: Readonly<
  Record<ExecutionStatus, { readonly badge: string; readonly label: string }>
> = {
  passed: {
    badge: "border-[#10B981]/50 bg-[#10B981]/15 text-[#10B981]",
    label: "PASSED",
  },
  warning: {
    badge: "border-[#F59E0B]/60 bg-[#F59E0B]/15 text-[#F59E0B]",
    label: "WARNING",
  },
  blocked: {
    badge: "border-[#EF4444]/60 bg-[#EF4444]/15 text-[#EF4444]",
    label: "BLOCKED",
  },
};

const SEVERITY_BADGE_STYLES: Readonly<Record<CheckSeverity, string>> = {
  info: "border-[#22D3EE]/40 bg-[#22D3EE]/10 text-[#22D3EE]",
  warn: "border-[#F59E0B]/60 bg-[#F59E0B]/15 text-[#F59E0B]",
  error: "border-[#EF4444]/60 bg-[#EF4444]/15 text-[#EF4444]",
};

const HIGHLIGHT_LINE_STYLES: Readonly<Record<CheckSeverity, string>> = {
  info: "border-l-2 border-[#22D3EE] bg-[#22D3EE]/10",
  warn: "border-l-2 border-[#F59E0B] bg-[#F59E0B]/10",
  error: "border-l-2 border-[#EF4444] bg-[#EF4444]/12",
};

const HIGHLIGHT_CALLOUT_STYLES: Readonly<Record<CheckSeverity, string>> = {
  info: "border-[#22D3EE]/40 bg-[#090D14]/90 text-[#22D3EE]",
  warn: "border-[#F59E0B]/50 bg-[#090D14]/90 text-[#F59E0B]",
  error: "border-[#EF4444]/50 bg-[#090D14]/90 text-[#EF4444]",
};

function highestSeverity(
  highlights: readonly OperatorHighlight[],
): CheckSeverity {
  if (highlights.some((h) => h.severity === "error")) {
    return "error";
  }
  if (highlights.some((h) => h.severity === "warn")) {
    return "warn";
  }
  return "info";
}

interface SparkPlanChip {
  readonly id: string;
  readonly label: string;
  readonly lineNumber: number;
  readonly kind: "diff" | "emerald" | "cyan" | "warning";
  readonly title: string;
}

const SPARK_CHIP_STYLES: Readonly<Record<SparkPlanChip["kind"], string>> = {
  diff: "border-[#10B981]/50 bg-[#22D3EE]/12 text-[#22D3EE] hover:border-[#22D3EE]",
  emerald: "border-[#10B981]/50 bg-[#10B981]/12 text-[#10B981] hover:border-[#10B981]",
  cyan: "border-[#22D3EE]/45 bg-[#22D3EE]/10 text-[#22D3EE] hover:border-[#22D3EE]",
  warning: "border-[#EF4444]/60 bg-[#EF4444]/15 text-[#EF4444] hover:border-[#EF4444]",
};

function findFirstMatchingLine(
  lines: readonly string[],
  predicate: (line: string) => boolean,
): number | null {
  for (let idx = 0; idx < lines.length; idx += 1) {
    const text = lines[idx];
    if (text !== undefined && predicate(text)) {
      return idx + 1;
    }
  }
  return null;
}

function buildSparkPlanChips(
  codeText: string,
  highlights: readonly OperatorHighlight[],
): readonly SparkPlanChip[] {
  const lines = codeText.replace(/\r\n/g, "\n").split("\n");
  const chips: SparkPlanChip[] = [];

  // 1. Plan optimization diff highlights ("->" or "→")
  highlights.forEach((hl, idx) => {
    const opHasArrow = hl.operator.includes("->") || hl.operator.includes("→");
    const noteHasArrow = hl.note.includes("->") || hl.note.includes("→");
    if (opHasArrow || noteHasArrow) {
      chips.push({
        id: `diff-${idx}-${hl.line_start}`,
        label: opHasArrow ? hl.operator : `${hl.operator}: ${hl.note}`,
        lineNumber: hl.line_start,
        kind: "diff",
        title: `Line ${hl.line_start}: ${hl.note}`,
      });
    }
  });

  // 2. Canonical physical plan operator signals
  const bnljLine =
    findFirstMatchingLine(lines, (l) => l.includes("BroadcastNestedLoopJoin")) ??
    highlights.find((h) => h.operator.includes("BroadcastNestedLoopJoin"))?.line_start ??
    null;
  if (bnljLine !== null) {
    chips.push({
      id: `op-bnlj-${bnljLine}`,
      label: "BroadcastNestedLoopJoin",
      lineNumber: bnljLine,
      kind: "warning",
      title: `Line ${bnljLine}: Cartesian/nested-loop join warning`,
    });
  }

  const skewLine =
    findFirstMatchingLine(lines, (l) => l.includes("isSkew=true")) ??
    highlights.find((h) => h.operator.includes("isSkew=true"))?.line_start ??
    null;
  if (skewLine !== null) {
    chips.push({
      id: `op-skew-${skewLine}`,
      label: "AQE Skew Split",
      lineNumber: skewLine,
      kind: "emerald",
      title: `Line ${skewLine}: AQE skewed partition split (isSkew=true)`,
    });
  }

  const bhjLine = findFirstMatchingLine(lines, (l) =>
    l.includes("BroadcastHashJoin"),
  );
  if (bhjLine !== null) {
    chips.push({
      id: `op-bhj-${bhjLine}`,
      label: "BroadcastHashJoin",
      lineNumber: bhjLine,
      kind: "emerald",
      title: `Line ${bhjLine}: BroadcastHashJoin operator`,
    });
  }

  const aqeShuffleLine = findFirstMatchingLine(lines, (l) =>
    l.includes("AQEShuffleRead"),
  );
  if (aqeShuffleLine !== null) {
    chips.push({
      id: `op-aqe-shuffle-${aqeShuffleLine}`,
      label: "AQEShuffleRead",
      lineNumber: aqeShuffleLine,
      kind: "cyan",
      title: `Line ${aqeShuffleLine}: Adaptive shuffle read coalescing`,
    });
  }

  const fileScanLine = findFirstMatchingLine(lines, (l) =>
    l.includes("FileScan"),
  );
  if (fileScanLine !== null) {
    const scanText = lines[fileScanLine - 1] ?? "";
    const hasPruning =
      scanText.includes("partitionFilters") ||
      scanText.includes("PushedFilters") ||
      scanText.includes("DataFilters");
    chips.push({
      id: `op-filescan-${fileScanLine}`,
      label: hasPruning ? "FileScan pruning" : "FileScan",
      lineNumber: fileScanLine,
      kind: "emerald",
      title: `Line ${fileScanLine}: ${hasPruning ? "Partition/data skipping pruning active" : "FileScan operator"}`,
    });
  }

  return chips;
}

export function CodeGateView({
  artifact,
  envelope,
  lens,
  activeLineageValue,
}: ArtifactRendererProps<CodeGateArtifact>): ReactElement {
  const [focusedLine, setFocusedLine] = useState<number | null>(null);

  useEffect(() => {
    setFocusedLine(null);
  }, [envelope.artifact_id]);

  const {
    execution_summary: exec,
    language,
    code_text: codeText,
    operator_highlights: highlights = [],
    ast_checks: astChecks,
  } = artifact;

  const tokenizedLines = tokenizeCode(codeText, language);
  const sparkPlanChips =
    language === "spark_plan" ? buildSparkPlanChips(codeText, highlights) : [];
  const statusStyle = EXECUTION_STATUS_STYLES[exec.status];
  const passedChecks = astChecks.filter((c) => c.passed).length;
  const allChecksPassed = astChecks.length > 0 && passedChecks === astChecks.length;

  return (
    <section
      data-testid="artifact-code_gate"
      className="min-w-0 space-y-4 rounded-lg border border-[#243047] bg-[#111827] p-4"
    >
      <ArtifactCardHeader
        envelope={envelope}
        artifactDisplayMeta={artifact.display_meta}
        lens={lens}
        activeLineageValue={activeLineageValue}
        badge={
          <span className="inline-flex items-center gap-1 rounded border border-[#22D3EE]/40 bg-[#22D3EE]/10 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[#22D3EE]">
            <Code2 className="h-3 w-3" aria-hidden="true" />
            {language}
          </span>
        }
      />

      {/* Execution Summary Header Strip */}
      <div className="min-w-0 rounded-md border border-[#243047] bg-[#1A2234] p-3 space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2 min-w-0">
            <span
              data-testid="code-gate-status"
              className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 font-mono text-[11px] font-semibold uppercase ${statusStyle.badge}`}
            >
              {exec.status === "passed" && (
                <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              {exec.status === "warning" && (
                <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              {exec.status === "blocked" && (
                <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              {statusStyle.label}
            </span>
            <span className="inline-flex items-center gap-1 font-mono text-xs text-slate-200">
              <Terminal className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
              {exec.engine}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] tabular-nums">
            {exec.duration_ms != null && (
              <span className="rounded border border-[#243047] bg-[#090D14] px-2 py-0.5 text-slate-200">
                {exec.duration_ms.toFixed(1)} ms
              </span>
            )}
            {exec.rows_affected != null && (
              <span className="rounded border border-[#243047] bg-[#090D14] px-2 py-0.5 text-slate-200">
                {formatInteger(exec.rows_affected)}{" "}
                {exec.rows_affected === 1 ? "row" : "rows"}
              </span>
            )}
          </div>
        </div>

        <p className="text-xs leading-snug text-slate-300">{exec.summary}</p>
      </div>

      {/* Physical Plan Operator Summary Strip (spark_plan only) */}
      {language === "spark_plan" && (
        <div
          data-testid="spark-plan-operator-strip"
          className="min-w-0 rounded-md border border-[#243047] bg-[#1A2234]/80 px-3 py-2 space-y-1.5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              <Cpu className="h-3.5 w-3.5 text-[#22D3EE]" aria-hidden="true" />
              <span>Physical Plan Operators</span>
            </div>
            {focusedLine !== null && (
              <span className="font-mono text-[10px] tabular-nums text-[#22D3EE]">
                Focused line {focusedLine}
              </span>
            )}
          </div>

          {sparkPlanChips.length > 0 ? (
            <div className="flex flex-wrap items-center gap-1.5">
              {sparkPlanChips.map((chip) => {
                const isActive = focusedLine === chip.lineNumber;
                return (
                  <button
                    key={chip.id}
                    type="button"
                    data-testid={
                      chip.kind === "diff"
                        ? "spark-plan-diff-chip"
                        : `spark-plan-op-chip-${chip.id}`
                    }
                    title={chip.title}
                    aria-pressed={isActive}
                    onClick={() =>
                      setFocusedLine((prev) =>
                        prev === chip.lineNumber ? null : chip.lineNumber,
                      )
                    }
                    className={`inline-flex items-center gap-1.5 rounded border px-2 py-0.5 font-mono text-[11px] font-medium transition-colors cursor-pointer ${
                      SPARK_CHIP_STYLES[chip.kind]
                    } ${isActive ? "ring-1 ring-[#22D3EE]" : ""}`}
                  >
                    {chip.kind === "diff" && (
                      <ArrowRightLeft className="h-3 w-3 shrink-0" aria-hidden="true" />
                    )}
                    {chip.kind === "warning" && (
                      <AlertTriangle className="h-3 w-3 shrink-0" aria-hidden="true" />
                    )}
                    <span>{chip.label}</span>
                    <span className="text-[10px] tabular-nums opacity-75">
                      L{chip.lineNumber}
                    </span>
                  </button>
                );
              })}
            </div>
          ) : (
            <p className="font-mono text-[11px] text-slate-500">
              Standard Spark physical plan — click operator callouts below to inspect.
            </p>
          )}
        </div>
      )}

      {/* 1-Indexed Tokenized Code Viewer */}
      <div className="min-w-0 overflow-hidden rounded-md border border-[#243047] bg-[#090D14]">
        <div className="flex items-center justify-between border-b border-[#243047] bg-[#1A2234]/70 px-3 py-1.5 font-mono text-[11px] text-slate-400">
          <span>{language}</span>
          <span className="tabular-nums">{tokenizedLines.length} lines</span>
        </div>

        <pre
          data-testid="code-gate-pre"
          className="m-0 overflow-x-auto py-2 font-mono text-xs leading-relaxed"
        >
          {tokenizedLines.map((line) => {
            const matchingHighlights = highlights.filter(
              (h) => h.line_start <= line.lineNumber && line.lineNumber <= h.line_end,
            );
            const startingHighlights = highlights.filter(
              (h) => h.line_start === line.lineNumber,
            );
            const isHighlighted = matchingHighlights.length > 0;
            const isFocused = focusedLine === line.lineNumber;
            const sev = isHighlighted
              ? highestSeverity(matchingHighlights)
              : null;

            return (
              <div
                key={`line-${line.lineNumber}`}
                data-line-number={line.lineNumber}
                data-highlighted={isHighlighted ? "true" : undefined}
                data-focused={isFocused ? "true" : undefined}
                className={`px-3 py-0.5 ${
                  sev !== null
                    ? HIGHLIGHT_LINE_STYLES[sev]
                    : "border-l-2 border-transparent"
                } ${isFocused ? "ring-1 ring-inset ring-[#22D3EE]/70 bg-[#22D3EE]/15" : ""}`}
              >
                <div className="flex items-baseline gap-3">
                  <span className="w-7 shrink-0 select-none text-right font-mono text-[11px] tabular-nums text-slate-500">
                    {line.lineNumber}
                  </span>
                  <code className="whitespace-pre text-slate-200">
                    {line.tokens.length === 0
                      ? " "
                      : line.tokens.map((tok, tokIdx) => (
                          <span
                            key={`t-${line.lineNumber}-${tokIdx}`}
                            className={SYNTAX_TOKEN_CLASSES[tok.kind]}
                          >
                            {tok.text}
                          </span>
                        ))}
                  </code>
                </div>

                {startingHighlights.length > 0 && (
                  <div className="mt-1 ml-10 flex flex-wrap gap-1.5">
                    {startingHighlights.map((hl, hlIdx) => {
                      const hlSev: CheckSeverity = hl.severity ?? "info";
                      return (
                        <div
                          key={`hl-${line.lineNumber}-${hlIdx}`}
                          data-testid={`operator-callout-${line.lineNumber}`}
                          className={`inline-flex flex-wrap items-center gap-1.5 rounded border px-2 py-0.5 font-sans text-[11px] whitespace-normal ${HIGHLIGHT_CALLOUT_STYLES[hlSev]}`}
                        >
                          <span className="font-mono font-semibold">
                            {hl.operator}
                          </span>
                          <span className="text-slate-300">— {hl.note}</span>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
        </pre>
      </div>

      {/* AST Checks Table */}
      {astChecks.length > 0 && (
        <div data-testid="code-gate-ast-checks" className="min-w-0 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              <ShieldCheck className="h-4 w-4 text-[#22D3EE]" aria-hidden="true" />
              <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                AST &amp; Plan Checks
              </h4>
            </div>
            <span
              className={`rounded border px-2 py-0.5 font-mono text-[11px] font-semibold tabular-nums ${
                allChecksPassed
                  ? "border-[#10B981]/50 bg-[#10B981]/15 text-[#10B981]"
                  : "border-[#EF4444]/60 bg-[#EF4444]/15 text-[#EF4444]"
              }`}
            >
              {passedChecks}/{astChecks.length} Passed
            </span>
          </div>

          <div className="overflow-x-auto rounded-md border border-[#243047]">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="bg-[#1A2234] text-[11px] uppercase tracking-wider text-slate-400">
                <tr>
                  <th className="border-b border-[#243047] px-2.5 py-1.5 w-16">
                    Status
                  </th>
                  <th className="border-b border-[#243047] px-2.5 py-1.5">
                    Rule
                  </th>
                  <th className="border-b border-[#243047] px-2.5 py-1.5 w-20">
                    Severity
                  </th>
                  <th className="border-b border-[#243047] px-2.5 py-1.5">
                    Message
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#243047]/70 bg-[#111827]">
                {astChecks.map((check) => (
                  <tr key={check.check_id}>
                    <td className="whitespace-nowrap px-2.5 py-2">
                      {check.passed ? (
                        <span className="inline-flex items-center gap-1 font-mono text-[11px] font-semibold text-[#10B981]">
                          <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                          PASS
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 font-mono text-[11px] font-semibold text-[#EF4444]">
                          <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                          FAIL
                        </span>
                      )}
                    </td>
                    <td className="px-2.5 py-2 font-mono text-xs text-slate-200 whitespace-nowrap">
                      <div>{check.rule_name}</div>
                      {lens === "developer" && (
                        <div className="text-[10px] text-slate-500">
                          {check.check_id}
                        </div>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-2.5 py-2">
                      <span
                        className={`inline-flex rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase ${SEVERITY_BADGE_STYLES[check.severity]}`}
                      >
                        {check.severity}
                      </span>
                    </td>
                    <td className="px-2.5 py-2 text-xs text-slate-300">
                      {check.message}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
