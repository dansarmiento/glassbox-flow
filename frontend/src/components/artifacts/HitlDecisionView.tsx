import { useEffect, useState, type ReactElement } from "react";
import {
  CheckCircle2,
  ExternalLink,
  Lock,
  ShieldAlert,
  UserCheck,
} from "lucide-react";
import type {
  HitlAction,
  HitlDecisionArtifact,
  HitlDisposition,
} from "../../contracts/generated";
import { ArtifactCardHeader, LineageValue } from "./displayMeta";
import type { ArtifactRendererProps } from "./types";

const DISPOSITION_STYLES: Readonly<Record<HitlDisposition, string>> = {
  ESCALATE_HUMAN: "border-[#F59E0B]/60 bg-[#F59E0B]/20 text-[#F59E0B]",
  DENY_CANDIDATE: "border-[#F59E0B]/60 bg-[#F59E0B]/20 text-[#F59E0B]",
  APPROVE_CANDIDATE: "border-[#10B981]/50 bg-[#10B981]/15 text-[#10B981]",
};

const ACTION_LABELS: Readonly<Record<HitlAction, string>> = {
  APPROVE: "Approve Request",
  REQUEST_MORE_INFO: "Request More Info",
  ESCALATE_CLINICAL_DIRECTOR: "Escalate to Clinical Director",
  HUMAN_DENY_WITH_RATIONALE: "Human Deny with Rationale",
};

const LIVE_ACTION_STYLES: Readonly<Record<HitlAction, string>> = {
  APPROVE:
    "border-[#10B981]/45 bg-[#1A2234] text-slate-100 hover:border-[#10B981] hover:bg-[#10B981]/15 focus:ring-[#10B981]/50",
  REQUEST_MORE_INFO:
    "border-[#22D3EE]/45 bg-[#1A2234] text-slate-100 hover:border-[#22D3EE] hover:bg-[#22D3EE]/15 focus:ring-[#22D3EE]/50",
  ESCALATE_CLINICAL_DIRECTOR:
    "border-[#F59E0B]/45 bg-[#1A2234] text-slate-100 hover:border-[#F59E0B] hover:bg-[#F59E0B]/15 focus:ring-[#F59E0B]/50",
  HUMAN_DENY_WITH_RATIONALE:
    "border-[#EF4444]/45 bg-[#1A2234] text-slate-100 hover:border-[#EF4444] hover:bg-[#EF4444]/15 focus:ring-[#EF4444]/50",
};

export function HitlDecisionView({
  artifact,
  envelope,
  lens,
  activeLineageValue,
  onSelectEvidenceRef,
  liveHitl,
}: ArtifactRendererProps<HitlDecisionArtifact>): ReactElement {
  const {
    gate_title: gateTitle,
    disposition,
    autonomous_denial_blocked: autonomousDenialBlocked,
    subject_id: subjectId,
    reason_code: reasonCode,
    rationale_summary: rationaleSummary,
    evidence_refs: evidenceRefs,
    available_actions: availableActions,
    resolution,
  } = artifact;

  const [operatorNote, setOperatorNote] = useState("");

  useEffect(() => {
    setOperatorNote("");
  }, [envelope.artifact_id]);

  const isInteractiveLiveGate = Boolean(
    liveHitl?.enabled && liveHitl.isPausedAtGate && !resolution,
  );
  const isSubmitting = Boolean(liveHitl?.submitting);

  return (
    <section
      data-testid="artifact-hitl_decision"
      className="min-w-0 space-y-4 rounded-lg border border-[#243047] bg-[#111827] p-4"
    >
      <ArtifactCardHeader
        envelope={envelope}
        artifactDisplayMeta={artifact.display_meta}
        lens={lens}
        activeLineageValue={activeLineageValue}
      />

      {/* Amber Clinical Interlock Banner */}
      <div
        data-testid="hitl-interlock-banner"
        className="min-w-0 rounded-lg border border-[#F59E0B]/60 bg-[#F59E0B]/10 p-3.5 space-y-2.5"
      >
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="flex items-start gap-2.5 min-w-0">
            <ShieldAlert
              className="mt-0.5 h-5 w-5 shrink-0 text-[#F59E0B]"
              aria-hidden="true"
            />
            <div className="min-w-0 space-y-1">
              <h4 className="text-sm font-semibold text-slate-100 leading-snug">
                {gateTitle}
              </h4>
              <div className="flex flex-wrap items-center gap-2 font-mono text-xs">
                <span className="text-slate-400">
                  subject:{" "}
                  <LineageValue
                    value={subjectId}
                    activeLineageValue={activeLineageValue}
                    className="text-slate-100 font-semibold"
                  />
                </span>
                <span className="text-slate-600">·</span>
                <span className="rounded border border-[#F59E0B]/30 bg-[#090D14]/70 px-1.5 py-0.5 text-[11px] text-[#F59E0B]">
                  {reasonCode}
                </span>
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            <span
              data-testid="hitl-disposition-badge"
              className={`inline-flex items-center rounded border px-2 py-0.5 font-mono text-[11px] font-semibold uppercase ${DISPOSITION_STYLES[disposition]}`}
            >
              {disposition}
            </span>
            {autonomousDenialBlocked && (
              <span
                data-testid="hitl-autonomous-denial-blocked"
                className="inline-flex items-center gap-1 rounded border border-[#F59E0B]/70 bg-[#F59E0B]/20 px-2 py-0.5 font-mono text-[11px] font-semibold uppercase text-[#F59E0B]"
              >
                <Lock className="h-3 w-3" aria-hidden="true" />
                AUTONOMOUS DENIAL BLOCKED
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Clinical Rationale Card */}
      <div className="min-w-0 rounded-md border border-[#243047] bg-[#1A2234] p-3 space-y-1.5">
        <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          Clinical Rationale Summary
        </div>
        <p className="text-xs sm:text-sm leading-relaxed text-slate-200 break-words">
          <LineageValue
            value={rationaleSummary}
            activeLineageValue={activeLineageValue}
          />
        </p>
      </div>

      {/* Clickable Evidence References */}
      {evidenceRefs.length > 0 && (
        <div className="min-w-0 space-y-1.5">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Grounded Evidence References ({evidenceRefs.length})
          </div>
          <div className="flex flex-wrap gap-2">
            {evidenceRefs.map((ref) => (
              <button
                key={ref}
                type="button"
                data-testid={`hitl-evidence-${ref}`}
                onClick={() => onSelectEvidenceRef?.(ref)}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#243047] bg-[#1A2234] px-2.5 py-1 font-mono text-xs text-slate-200 transition-colors hover:border-[#22D3EE] hover:bg-[#22D3EE]/10 hover:text-[#22D3EE] focus:outline-none focus:ring-2 focus:ring-[#22D3EE]/50 cursor-pointer"
              >
                <span>{ref}</span>
                <ExternalLink className="h-3 w-3 opacity-75" aria-hidden="true" />
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Human Actions Workbench */}
      <div className="min-w-0 rounded-md border border-[#243047] bg-[#090D14]/70 p-3 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <UserCheck className="h-4 w-4 text-[#F59E0B]" aria-hidden="true" />
            <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
              Human Actions Workbench
            </h4>
          </div>
          {isInteractiveLiveGate ? (
            <span
              data-testid="hitl-live-badge"
              className="inline-flex items-center gap-1.5 rounded border border-[#F59E0B]/60 bg-[#F59E0B]/15 px-2 py-0.5 font-mono text-[11px] font-medium text-[#F59E0B]"
            >
              <UserCheck className="h-3 w-3 text-[#F59E0B]" aria-hidden="true" />
              Live HITL Gate — Awaiting Clinician Decision
            </span>
          ) : (
            <span
              data-testid="hitl-readonly-badge"
              className="inline-flex items-center gap-1.5 rounded border border-[#243047] bg-[#1A2234] px-2 py-0.5 text-[11px] text-slate-300"
            >
              <Lock className="h-3 w-3 text-[#F59E0B]" aria-hidden="true" />
              Replay Mode (Read-Only) — Live HITL disposition enabled in M3
            </span>
          )}
        </div>

        {resolution ? (
          <div
            data-testid="hitl-resolution-card"
            className="rounded-md border border-[#10B981]/50 bg-[#10B981]/10 p-3 space-y-1.5"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 font-mono text-xs font-semibold text-[#10B981]">
                <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                Resolved: {ACTION_LABELS[resolution.action]} ({resolution.action})
              </span>
              <span className="font-mono text-[11px] tabular-nums text-slate-300">
                {resolution.resolved_at}
              </span>
            </div>
            <div className="font-mono text-xs text-slate-300">
              Clinician: <span className="text-slate-100">{resolution.resolved_by}</span>
            </div>
            <p className="text-xs leading-relaxed text-slate-200">
              <LineageValue
                value={resolution.rationale}
                activeLineageValue={activeLineageValue}
              />
            </p>
          </div>
        ) : isInteractiveLiveGate && liveHitl ? (
          <div className="space-y-3">
            <div className="space-y-1.5">
              <label
                htmlFor={`hitl-operator-note-${envelope.artifact_id}`}
                className="block text-[11px] font-semibold uppercase tracking-wider text-slate-400"
              >
                Clinician Operator Note
              </label>
              <textarea
                id={`hitl-operator-note-${envelope.artifact_id}`}
                data-testid="hitl-operator-note"
                rows={3}
                value={operatorNote}
                disabled={isSubmitting}
                onChange={(event) => setOperatorNote(event.target.value)}
                placeholder="Enter synthetic clinical disposition rationale..."
                className="w-full rounded-md border border-[#243047] bg-[#090D14] px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:border-[#22D3EE] focus:outline-none focus:ring-2 focus:ring-[#22D3EE]/40 disabled:opacity-55 disabled:cursor-not-allowed resize-y"
              />
            </div>

            {liveHitl.error && (
              <div
                data-testid="hitl-submit-error"
                role="alert"
                className="rounded-md border border-[#EF4444]/60 bg-[#EF4444]/10 px-3 py-2 font-mono text-xs text-[#EF4444]"
              >
                {liveHitl.error}
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {availableActions.map((action) => (
                <button
                  key={action}
                  type="button"
                  disabled={isSubmitting}
                  data-testid={`hitl-action-${action}`}
                  onClick={() => void liveHitl.onSubmitDecision(action, operatorNote)}
                  className={`flex flex-col items-start gap-0.5 rounded-md border px-3 py-2 text-left text-xs transition-colors focus:outline-none focus:ring-2 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer ${LIVE_ACTION_STYLES[action]}`}
                >
                  <span className="font-semibold text-slate-100">
                    {ACTION_LABELS[action]}
                  </span>
                  {lens === "developer" && (
                    <span className="font-mono text-[10px] text-slate-400">
                      {action}
                    </span>
                  )}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {availableActions.map((action) => (
              <button
                key={action}
                type="button"
                disabled
                data-testid={`hitl-action-${action}`}
                className="flex flex-col items-start gap-0.5 rounded-md border border-[#243047] bg-[#1A2234]/60 px-3 py-2 text-left text-xs text-slate-400 opacity-65 cursor-not-allowed"
              >
                <span className="font-semibold text-slate-200">
                  {ACTION_LABELS[action]}
                </span>
                {lens === "developer" && (
                  <span className="font-mono text-[10px] text-slate-500">
                    {action}
                  </span>
                )}
              </button>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
