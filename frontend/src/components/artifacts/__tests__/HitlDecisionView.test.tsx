import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(cleanup);
import type {
  GlassboxMetadata,
  HitlDecisionArtifact,
} from "../../../contracts/generated";
import { HitlDecisionView } from "../HitlDecisionView";
import type { ArtifactEnvelope } from "../types";

const BASE_METADATA: GlassboxMetadata = {
  schema_version: "glassbox.v1.1",
  repo_id: "databricks-hls-prior-auth-agent",
  node_id: "hitl_escalation_gate",
  stage: "hitl",
  iteration: 2,
  emitted_at: "2026-12-23T12:01:12Z",
  lineage_keys: { patient_id: "syn-p-00412", request_id: "pa-req-00412" },
  lens_hint: "business",
  access_context: {
    auth_mode: "local_synthetic",
    principal_label: "clinical_reviewer_demo",
    has_token_present: true,
    fail_closed_enforced: true,
  },
};

const BASE_ENVELOPE: ArtifactEnvelope = {
  artifact_id: "art-pa-hitl-004",
  artifact_type: "hitl_decision",
  role: "output",
  business_caption:
    "Amber HITL Gate: Escalated syn-p-00412 to clinician; autonomous denial blocked.",
  dev_notes: "HitlDecisionArtifact awaits human clinician action (resolution=null).",
  display_meta: {
    disposition: "ESCALATE_HUMAN",
    autonomous_denial_blocked: true,
  },
  node_id: "hitl_escalation_gate",
  iteration: 2,
  frame_index: 21,
};

const GOLDEN_HITL: HitlDecisionArtifact = {
  artifact_type: "hitl_decision",
  display_meta: { badge_color: "amber", patient_id: "syn-p-00412" },
  gate_title:
    "Prior Authorization Clinical Review Gate — Lumbar MRI (CPT 72148)",
  subject_id: "syn-p-00412",
  disposition: "ESCALATE_HUMAN",
  autonomous_denial_blocked: true,
  reason_code: "POLICY_CONFLICT_CONSERVATIVE_THERAPY_DURATION",
  rationale_summary:
    "PCP referral states 6 weeks of PT completed, but PT attendance log confirms only 21 elapsed calendar days (2026-10-01 to 2026-10-22) against CMS-LCD-L33721 42-day requirement. Autonomous denial blocked; routed for clinician review.",
  evidence_refs: [
    "art-pa-text-002",
    "doc-pcp-00412",
    "doc-pt-00412",
    "CMS-LCD-L33721",
  ],
  available_actions: [
    "APPROVE",
    "REQUEST_MORE_INFO",
    "ESCALATE_CLINICAL_DIRECTOR",
    "HUMAN_DENY_WITH_RATIONALE",
  ],
  resolution: null,
};

describe("HitlDecisionView", () => {
  it("renders amber #F59E0B interlock, autonomous denial blocked pill, disabled actions, and clickable evidence refs", async () => {
    const user = userEvent.setup();
    const onSelectEvidenceRef = vi.fn();

    const { container } = render(
      <HitlDecisionView
        artifact={GOLDEN_HITL}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey="patient_id"
        activeLineageValue="syn-p-00412"
        onSelectEvidenceRef={onSelectEvidenceRef}
      />,
    );

    expect(screen.getByTestId("artifact-hitl_decision")).toBeInTheDocument();

    // Amber #F59E0B interlock banner
    const banner = screen.getByTestId("hitl-interlock-banner");
    expect(banner.className).toContain("#F59E0B");
    expect(banner).toHaveTextContent(
      "Prior Authorization Clinical Review Gate — Lumbar MRI (CPT 72148)",
    );
    expect(banner).toHaveTextContent(
      "POLICY_CONFLICT_CONSERVATIVE_THERAPY_DURATION",
    );

    expect(
      screen.getByTestId("hitl-autonomous-denial-blocked"),
    ).toHaveTextContent("AUTONOMOUS DENIAL BLOCKED");
    expect(screen.getByTestId("hitl-disposition-badge")).toHaveTextContent(
      "ESCALATE_HUMAN",
    );

    // Read-only replay badge + all action buttons strictly disabled
    expect(screen.getByTestId("hitl-readonly-badge")).toHaveTextContent(
      "Replay Mode (Read-Only) — Live HITL disposition enabled in M3",
    );
    for (const action of GOLDEN_HITL.available_actions) {
      const btn = screen.getByTestId(`hitl-action-${action}`);
      expect(btn).toBeDisabled();
    }

    // Clickable evidence refs invoke callback
    await user.click(screen.getByTestId("hitl-evidence-art-pa-text-002"));
    await user.click(screen.getByTestId("hitl-evidence-doc-pt-00412"));
    expect(onSelectEvidenceRef).toHaveBeenNthCalledWith(1, "art-pa-text-002");
    expect(onSelectEvidenceRef).toHaveBeenNthCalledWith(2, "doc-pt-00412");

    // Lineage highlighting lights up syn-p-00412
    const marks = container.querySelectorAll('mark[data-lineage-match="true"]');
    expect(marks.length).toBeGreaterThanOrEqual(2);
  });

  it("renders resolution audit card when artifact.resolution is populated", () => {
    const resolvedArtifact: HitlDecisionArtifact = {
      ...GOLDEN_HITL,
      resolution: {
        action: "REQUEST_MORE_INFO",
        resolved_by: "dr_synthetic_md_01",
        resolved_at: "2026-12-23T13:15:00Z",
        rationale:
          "Requested verified PT attendance log for syn-p-00412 covering remaining 21 days.",
      },
    };

    render(
      <HitlDecisionView
        artifact={resolvedArtifact}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey="patient_id"
        activeLineageValue="syn-p-00412"
      />,
    );

    const card = screen.getByTestId("hitl-resolution-card");
    expect(card).toHaveTextContent("REQUEST_MORE_INFO");
    expect(card).toHaveTextContent("dr_synthetic_md_01");
    expect(card).toHaveTextContent("2026-12-23T13:15:00Z");
    expect(screen.queryByTestId("hitl-action-APPROVE")).not.toBeInTheDocument();
  });

  it("enables interactive Live HITL note entry and action submission when paused at live gate", async () => {
    const user = userEvent.setup();
    const onSubmitDecision = vi.fn().mockResolvedValue(undefined);

    render(
      <HitlDecisionView
        artifact={GOLDEN_HITL}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey="patient_id"
        activeLineageValue="syn-p-00412"
        liveHitl={{
          enabled: true,
          isPausedAtGate: true,
          submitting: false,
          error: null,
          onSubmitDecision,
        }}
      />,
    );

    expect(screen.getByTestId("hitl-live-badge")).toHaveTextContent(
      "Live HITL Gate — Awaiting Clinician Decision",
    );
    expect(screen.queryByTestId("hitl-readonly-badge")).not.toBeInTheDocument();

    const noteInput = screen.getByTestId("hitl-operator-note");
    await user.type(noteInput, "Please provide full 6-week PT attendance sheet.");

    const actionBtn = screen.getByTestId("hitl-action-REQUEST_MORE_INFO");
    expect(actionBtn).toBeEnabled();
    await user.click(actionBtn);

    expect(onSubmitDecision).toHaveBeenCalledTimes(1);
    expect(onSubmitDecision).toHaveBeenCalledWith(
      "REQUEST_MORE_INFO",
      "Please provide full 6-week PT attendance sheet.",
    );
  });

  it("locks controls while submitting, displays inline API errors, and transitions to resolution card once resolved", () => {
    const onSubmitDecision = vi.fn().mockResolvedValue(undefined);

    const { rerender } = render(
      <HitlDecisionView
        artifact={GOLDEN_HITL}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey="patient_id"
        activeLineageValue="syn-p-00412"
        liveHitl={{
          enabled: true,
          isPausedAtGate: true,
          submitting: true,
          error: null,
          onSubmitDecision,
        }}
      />,
    );

    expect(screen.getByTestId("hitl-operator-note")).toBeDisabled();
    for (const action of GOLDEN_HITL.available_actions) {
      expect(screen.getByTestId(`hitl-action-${action}`)).toBeDisabled();
    }

    // Inline 422 / 409 error feedback with buttons unlocked for retry
    rerender(
      <HitlDecisionView
        artifact={GOLDEN_HITL}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey="patient_id"
        activeLineageValue="syn-p-00412"
        liveHitl={{
          enabled: true,
          isPausedAtGate: true,
          submitting: false,
          error: "Validation failed (422): operator_note is required.",
          onSubmitDecision,
        }}
      />,
    );

    expect(screen.getByTestId("hitl-submit-error")).toHaveTextContent(
      "Validation failed (422): operator_note is required.",
    );
    expect(screen.getByTestId("hitl-action-APPROVE")).toBeEnabled();

    // Transitions cleanly to resolution card once resolved artifact arrives
    const resolvedArtifact: HitlDecisionArtifact = {
      ...GOLDEN_HITL,
      resolution: {
        action: "APPROVE",
        resolved_by: "dr_synthetic_md_01",
        resolved_at: "2026-12-24T00:15:00Z",
        rationale: "Approved after clinician chart verification.",
      },
    };

    rerender(
      <HitlDecisionView
        artifact={resolvedArtifact}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey="patient_id"
        activeLineageValue="syn-p-00412"
        liveHitl={{
          enabled: true,
          isPausedAtGate: false,
          submitting: false,
          error: null,
          onSubmitDecision,
        }}
      />,
    );

    expect(screen.getByTestId("hitl-resolution-card")).toHaveTextContent(
      "Approved after clinician chart verification.",
    );
    expect(screen.queryByTestId("hitl-operator-note")).not.toBeInTheDocument();
    expect(screen.queryByTestId("hitl-action-APPROVE")).not.toBeInTheDocument();
  });
});
