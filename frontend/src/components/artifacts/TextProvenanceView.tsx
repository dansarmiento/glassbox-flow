import type { ReactElement, ReactNode } from "react";
import {
  Calculator,
  CheckCircle2,
  FileText,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import type {
  FindingPolarity,
  SourceDocument,
  TextCitation,
  TextProvenanceArtifact,
} from "../../contracts/generated";
import {
  ArtifactCardHeader,
  LineageValue,
  truncateSha256,
} from "./displayMeta";
import type { ArtifactRendererProps } from "./types";

interface PolarityStyle {
  readonly label: string;
  readonly badge: string;
  readonly mark: string;
}

// SURGICAL LOCK 1: supports = Emerald #10B981, contradicts = Crimson #EF4444 (NEVER amber), absent = muted slate
const POLARITY_STYLES: Readonly<Record<FindingPolarity, PolarityStyle>> = {
  supports: {
    label: "Supports",
    badge: "border-[#10B981]/50 bg-[#10B981]/15 text-[#10B981]",
    mark: "border-[#10B981]/50 bg-[#10B981]/15 text-[#10B981]",
  },
  contradicts: {
    label: "Contradicts",
    badge: "border-[#EF4444]/60 bg-[#EF4444]/15 text-[#EF4444]",
    mark: "border-[#EF4444]/60 bg-[#EF4444]/15 text-[#EF4444]",
  },
  absent: {
    label: "Absent",
    badge: "border-slate-500/40 bg-slate-700/30 text-slate-300",
    mark: "border-slate-500/40 bg-slate-700/30 text-slate-300",
  },
};

interface AnnotatedCitation {
  readonly citation: TextCitation;
  readonly polarity: FindingPolarity;
  readonly findingId: string;
}

function renderHighlightedDocumentText(
  doc: SourceDocument,
  docCitations: readonly AnnotatedCitation[],
  lens: "customer" | "developer",
  activeLineageValue: string | null,
): ReactNode {
  if (doc.text == null) {
    return (
      <div
        data-testid={`source-doc-redacted-${doc.doc_id}`}
        className="rounded border border-dashed border-[#243047] bg-[#090D14]/80 px-3 py-2.5 text-xs italic text-slate-400"
      >
        Inline document text redacted / omitted
      </div>
    );
  }

  const codepoints = Array.from(doc.text);
  const totalLen = codepoints.length;

  const sorted = [...docCitations]
    .filter((item) => item.citation.char_start < item.citation.char_end)
    .sort((a, b) => {
      if (a.citation.char_start !== b.citation.char_start) {
        return a.citation.char_start - b.citation.char_start;
      }
      return a.citation.char_end - b.citation.char_end;
    });

  const nodes: ReactNode[] = [];
  let cursor = 0;

  sorted.forEach((entry, idx) => {
    const rawStart = Math.max(0, entry.citation.char_start);
    const rawEnd = Math.min(totalLen, entry.citation.char_end);
    const start = Math.max(rawStart, cursor);

    if (start >= rawEnd) {
      return;
    }

    if (start > cursor) {
      const plainSegment = codepoints.slice(cursor, start).join("");
      nodes.push(
        <LineageValue
          key={`plain-${doc.doc_id}-${idx}`}
          value={plainSegment}
          activeLineageValue={activeLineageValue}
        />,
      );
    }

    const citedSegment = codepoints.slice(start, rawEnd).join("");
    const style = POLARITY_STYLES[entry.polarity];

    nodes.push(
      <mark
        key={`cit-${doc.doc_id}-${entry.findingId}-${idx}`}
        data-polarity={entry.polarity}
        data-citation-range={`${entry.citation.char_start}:${entry.citation.char_end}`}
        className={`rounded border px-0.5 py-0.25 ${style.mark}`}
      >
        {citedSegment}
        {lens === "developer" && (
          <span className="ml-1 inline-block rounded bg-[#090D14]/85 px-1 font-mono text-[10px] tabular-nums text-slate-300">
            [{entry.citation.char_start}:{entry.citation.char_end}]
          </span>
        )}
      </mark>,
    );

    cursor = rawEnd;
  });

  if (cursor < totalLen) {
    const tailSegment = codepoints.slice(cursor).join("");
    nodes.push(
      <LineageValue
        key={`tail-${doc.doc_id}`}
        value={tailSegment}
        activeLineageValue={activeLineageValue}
      />,
    );
  }

  return (
    <p className="text-xs leading-relaxed text-slate-200 whitespace-pre-wrap break-words">
      {nodes}
    </p>
  );
}

export function TextProvenanceView({
  artifact,
  envelope,
  lens,
  activeLineageValue,
  focusedDocId,
  onSelectEvidenceRef,
}: ArtifactRendererProps<TextProvenanceArtifact>): ReactElement {
  const citationsByDoc = new Map<string, AnnotatedCitation[]>();
  for (const finding of artifact.findings) {
    for (const citation of finding.citations ?? []) {
      const list = citationsByDoc.get(citation.doc_id) ?? [];
      list.push({
        citation,
        polarity: finding.polarity,
        findingId: finding.finding_id,
      });
      citationsByDoc.set(citation.doc_id, list);
    }
  }

  const ruleEval = artifact.deterministic_rule_eval ?? null;

  return (
    <section
      data-testid="artifact-text_provenance"
      className="min-w-0 space-y-4 rounded-lg border border-[#243047] bg-[#111827] p-4"
    >
      <ArtifactCardHeader
        envelope={envelope}
        artifactDisplayMeta={artifact.display_meta}
        lens={lens}
        activeLineageValue={activeLineageValue}
        badge={
          <span
            className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase ${
              artifact.grounding_verified
                ? "border-[#10B981]/50 bg-[#10B981]/15 text-[#10B981]"
                : "border-[#EF4444]/60 bg-[#EF4444]/15 text-[#EF4444]"
            }`}
          >
            <ShieldCheck className="h-3 w-3" aria-hidden="true" />
            {artifact.grounding_verified ? "Grounding Verified" : "Unverified"}
          </span>
        }
      />

      {/* Side-by-side Multi-Author Source Documents */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 min-w-0">
        {artifact.source_docs.map((doc) => {
          const isFocused = focusedDocId === doc.doc_id;
          const docCitations = citationsByDoc.get(doc.doc_id) ?? [];

          return (
            <article
              key={doc.doc_id}
              data-testid={`source-doc-${doc.doc_id}`}
              data-focused={isFocused ? "true" : undefined}
              className={`min-w-0 flex flex-col justify-between gap-2.5 rounded-md border bg-[#1A2234]/75 p-3 transition-colors ${
                isFocused
                  ? "border-[#22D3EE] ring-2 ring-[#22D3EE]/50"
                  : "border-[#243047]"
              }`}
            >
              <div className="min-w-0 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#243047] pb-2">
                  <div className="flex flex-wrap items-center gap-2 min-w-0">
                    <span className="inline-flex items-center gap-1 rounded border border-[#22D3EE]/40 bg-[#22D3EE]/10 px-2 py-0.5 text-[11px] font-semibold text-[#22D3EE]">
                      <FileText className="h-3 w-3" aria-hidden="true" />
                      {doc.author_role}
                    </span>
                    <h4 className="text-xs font-semibold text-slate-100 truncate">
                      {doc.title}
                    </h4>
                  </div>
                  {doc.authored_at && (
                    <span className="font-mono text-[11px] tabular-nums text-slate-400">
                      {doc.authored_at}
                    </span>
                  )}
                </div>

                {lens === "developer" && (
                  <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10px]">
                    <span className="rounded border border-[#243047] bg-[#090D14] px-1.5 py-0.5 text-slate-300">
                      {doc.doc_id}
                    </span>
                    <span
                      title={doc.text_sha256}
                      className="rounded border border-[#243047] bg-[#090D14] px-1.5 py-0.5 text-slate-400"
                    >
                      sha256:{truncateSha256(doc.text_sha256)}
                    </span>
                    <span className="rounded border border-[#243047] bg-[#090D14] px-1.5 py-0.5 text-slate-400">
                      {doc.phi_scrub_version}
                    </span>
                    {artifact.grounding_verified && (
                      <span className="rounded border border-[#10B981]/50 bg-[#10B981]/15 px-1.5 py-0.5 text-[#10B981]">
                        grounding_verified
                      </span>
                    )}
                  </div>
                )}

                <div className="rounded border border-[#243047]/80 bg-[#090D14]/65 p-2.5">
                  {renderHighlightedDocumentText(
                    doc,
                    docCitations,
                    lens,
                    activeLineageValue,
                  )}
                </div>
              </div>
            </article>
          );
        })}
      </div>

      {/* Findings List */}
      {artifact.findings.length > 0 && (
        <div className="min-w-0 space-y-2">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Grounded Findings ({artifact.findings.length})
          </h4>
          <ul className="space-y-2">
            {artifact.findings.map((finding) => {
              const style = POLARITY_STYLES[finding.polarity];
              const citations = finding.citations ?? [];

              return (
                <li
                  key={finding.finding_id}
                  data-testid={`finding-${finding.finding_id}`}
                  className="min-w-0 rounded-md border border-[#243047] bg-[#1A2234]/65 p-2.5 space-y-1.5"
                >
                  <div className="flex flex-wrap items-start gap-2">
                    <span
                      data-polarity={finding.polarity}
                      className={`inline-flex shrink-0 items-center rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase ${style.badge}`}
                    >
                      {style.label}
                    </span>
                    <p className="min-w-0 flex-1 text-xs leading-relaxed text-slate-200">
                      <LineageValue
                        value={finding.claim}
                        activeLineageValue={activeLineageValue}
                      />
                    </p>
                  </div>

                  {citations.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5 pl-0 sm:pl-1">
                      {citations.map((cit, citIdx) => (
                        <button
                          key={`${finding.finding_id}-cit-${citIdx}`}
                          type="button"
                          onClick={() => onSelectEvidenceRef?.(cit.doc_id)}
                          className="inline-flex items-center gap-1 rounded border border-[#243047] bg-[#090D14] px-2 py-0.5 font-mono text-[11px] tabular-nums text-slate-300 transition-colors hover:border-[#22D3EE] hover:text-[#22D3EE]"
                        >
                          <span>{cit.doc_id}</span>
                          <span className="text-slate-500">
                            [{cit.char_start}:{cit.char_end}]
                          </span>
                        </button>
                      ))}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}

      {/* Deterministic Zero-Math Rule Evaluation Card */}
      {ruleEval && (
        <div
          data-testid="zero-math-rule-card"
          className={`min-w-0 rounded-md border p-3 space-y-2.5 ${
            ruleEval.passed
              ? "border-[#10B981]/50 bg-[#10B981]/10"
              : "border-[#EF4444]/60 bg-[#EF4444]/10"
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0">
              <Calculator
                className={`h-4 w-4 shrink-0 ${
                  ruleEval.passed ? "text-[#10B981]" : "text-[#EF4444]"
                }`}
                aria-hidden="true"
              />
              <div className="min-w-0">
                <div className="text-xs font-semibold text-slate-100">
                  {ruleEval.rule_name}
                </div>
                {lens === "developer" && (
                  <div className="font-mono text-[11px] text-slate-400">
                    {ruleEval.rule_id}
                  </div>
                )}
              </div>
            </div>
            <span
              data-testid="zero-math-verdict"
              className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 font-mono text-[11px] font-semibold uppercase ${
                ruleEval.passed
                  ? "border-[#10B981]/50 bg-[#10B981]/15 text-[#10B981]"
                  : "border-[#EF4444]/60 bg-[#EF4444]/15 text-[#EF4444]"
              }`}
            >
              {ruleEval.passed ? (
                <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
              ) : (
                <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              {ruleEval.passed ? "Pass" : "Threshold Unmet"}
            </span>
          </div>

          <div className="overflow-x-auto rounded border border-[#243047] bg-[#090D14] px-2.5 py-1.5 font-mono text-xs text-[#22D3EE]">
            {ruleEval.expression_label}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-1.5">
              {Object.entries(ruleEval.inputs).map(([inKey, inVal]) => (
                <span
                  key={inKey}
                  className="inline-flex items-center gap-1 rounded border border-[#243047] bg-[#090D14] px-2 py-0.5 font-mono text-[11px]"
                >
                  <span className="text-slate-400">{inKey}:</span>
                  <span className="tabular-nums text-slate-200">
                    {String(inVal)}
                  </span>
                </span>
              ))}
            </div>

            <div className="flex items-center gap-2 rounded border border-[#243047] bg-[#090D14] px-2.5 py-1 font-mono text-xs tabular-nums">
              <span className="text-slate-400">computed</span>
              <span
                className={`font-semibold ${
                  ruleEval.passed ? "text-[#10B981]" : "text-[#EF4444]"
                }`}
              >
                {String(ruleEval.computed_value)}
              </span>
              <span className="text-slate-500">vs threshold</span>
              <span className="font-semibold text-slate-100">
                {String(ruleEval.threshold)}
              </span>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
