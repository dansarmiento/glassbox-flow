import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

afterEach(cleanup);
import type {
  GlassboxMetadata,
  JsonStateArtifact,
} from "../../../contracts/generated";
import { JsonStateView } from "../JsonStateView";
import type { ArtifactEnvelope } from "../types";

const BASE_METADATA: GlassboxMetadata = {
  schema_version: "glassbox.v1.1",
  repo_id: "databricks-hls-prior-auth-agent",
  node_id: "langgraph_policy_eval",
  stage: "agent",
  iteration: 2,
  emitted_at: "2026-12-23T12:00:57Z",
  lineage_keys: { patient_id: "syn-p-00412", request_id: "pa-req-00412" },
  lens_hint: "both",
  access_context: {
    auth_mode: "local_synthetic",
    principal_label: "clinical_reviewer_demo",
    has_token_present: true,
    fail_closed_enforced: true,
  },
};

const BASE_ENVELOPE: ArtifactEnvelope = {
  artifact_id: "art-pa-state-003",
  artifact_type: "json_state",
  role: "intermediate",
  business_caption:
    "Updated workflow state after cyclic contradiction check: routed to human review.",
  dev_notes:
    "RFC 6902 delta verified against langgraph.prior_auth_state iteration 1 -> 2.",
  display_meta: { patch_ops: 4, iteration: 2 },
  node_id: "langgraph_policy_eval",
  iteration: 2,
  frame_index: 17,
};

const GOLDEN_JSON_STATE: JsonStateArtifact = {
  artifact_type: "json_state",
  state_scope: "langgraph.prior_auth_state",
  patch_rfc6902: [
    { op: "replace", path: "/iteration", value: 2 },
    { op: "replace", path: "/conservative_therapy_met", value: false },
    { op: "replace", path: "/contradiction_detected", value: true },
    { op: "replace", path: "/candidate_disposition", value: "ESCALATE_HUMAN" },
  ],
  changed_keys: [
    "iteration",
    "conservative_therapy_met",
    "contradiction_detected",
    "candidate_disposition",
  ],
  before_state: {
    iteration: 1,
    conservative_therapy_met: null,
    contradiction_detected: false,
    candidate_disposition: "PENDING",
  },
};

describe("JsonStateView", () => {
  it("enforces SURGICAL LOCK 2: starts collapsed in customer lens, toggles on click, and auto-expands in developer lens", async () => {
    const user = userEvent.setup();

    const { rerender } = render(
      <JsonStateView
        artifact={GOLDEN_JSON_STATE}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    expect(screen.getByTestId("artifact-json_state")).toBeInTheDocument();
    expect(screen.getByText("langgraph.prior_auth_state")).toBeInTheDocument();

    // Collapsed by default in Customer Lens
    expect(
      screen.queryByTestId("json-state-patch-panel"),
    ).not.toBeInTheDocument();

    const toggle = screen.getByTestId("json-state-diff-toggle");
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle).toHaveTextContent("Show RFC 6902 Diff (4 ops)");

    // Clicking expands patch panel
    await user.click(toggle);
    expect(screen.getByTestId("json-state-patch-panel")).toBeInTheDocument();
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(toggle).toHaveTextContent("Hide RFC 6902 Diff");

    // Switching lens to developer resets to auto-expanded
    rerender(
      <JsonStateView
        artifact={GOLDEN_JSON_STATE}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );
    expect(screen.getByTestId("json-state-patch-panel")).toBeInTheDocument();

    // Switching back to customer resets to collapsed
    rerender(
      <JsonStateView
        artifact={GOLDEN_JSON_STATE}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );
    expect(
      screen.queryByTestId("json-state-patch-panel"),
    ).not.toBeInTheDocument();

    // Expanding in customer lens, then switching artifact_id resets to collapsed
    await user.click(screen.getByTestId("json-state-diff-toggle"));
    expect(screen.getByTestId("json-state-patch-panel")).toBeInTheDocument();
    rerender(
      <JsonStateView
        artifact={GOLDEN_JSON_STATE}
        envelope={{ ...BASE_ENVELOPE, artifact_id: "art-pa-state-004" }}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );
    expect(
      screen.queryByTestId("json-state-patch-panel"),
    ).not.toBeInTheDocument();
  });

  it("auto-expands immediately in developer lens and renders RFC 6902 from column for move/copy ops", () => {
    const moveCopyArtifact: JsonStateArtifact = {
      artifact_type: "json_state",
      state_scope: "langgraph.routing_state",
      before_state: {
        draft_owner: "syn-p-00412",
        reviewer_queue: "unassigned",
      },
      changed_keys: ["active_subject", "backup_subject"],
      patch_rfc6902: [
        { op: "move", from: "/draft_owner", path: "/active_subject" },
        { op: "copy", from: "/active_subject", path: "/backup_subject" },
      ],
    };

    const { container } = render(
      <JsonStateView
        artifact={moveCopyArtifact}
        envelope={{ ...BASE_ENVELOPE, artifact_id: "art-pa-state-move" }}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey="patient_id"
        activeLineageValue="syn-p-00412"
      />,
    );

    const panel = screen.getByTestId("json-state-patch-panel");
    expect(panel).toBeInTheDocument();
    expect(within(panel).getByText("from")).toBeInTheDocument();
    expect(within(panel).getByText("/draft_owner")).toBeInTheDocument();
    expect(within(panel).getAllByText("/active_subject").length).toBeGreaterThanOrEqual(2);
    expect(within(panel).getByText("move")).toBeInTheDocument();
    expect(within(panel).getByText("copy")).toBeInTheDocument();

    // Hardened RFC 6902 patch applier computes After State with copied/moved value highlighted by LineageValue
    const marks = container.querySelectorAll('mark[data-lineage-match="true"]');
    expect(marks.length).toBeGreaterThanOrEqual(2);
  });

  it("blocks poisoned prototype-pollution patch ops without reconstructedState and renders a safe fallback notice alongside before_state", () => {
    const poisonedArtifact: JsonStateArtifact = {
      artifact_type: "json_state",
      state_scope: "langgraph.untrusted_trace_state",
      before_state: {
        iteration: 1,
        candidate_disposition: "PENDING",
      },
      changed_keys: ["candidate_disposition"],
      patch_rfc6902: [
        { op: "add", path: "/__proto__/polluted", value: true },
        { op: "remove", path: "/__proto__/toString" },
      ],
    };

    render(
      <JsonStateView
        artifact={poisonedArtifact}
        envelope={{ ...BASE_ENVELOPE, artifact_id: "art-pa-state-poisoned" }}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    // Renders safely with fallback alert and preserved Before State
    expect(screen.getByTestId("artifact-json_state")).toBeInTheDocument();
    const alert = screen.getByTestId("json-state-patch-error");
    expect(alert).toBeInTheDocument();
    expect(alert).toHaveTextContent("__proto__");
    expect(screen.getByTestId("json-state-after-fallback")).toBeInTheDocument();
    expect(screen.getByText("Before State")).toBeInTheDocument();
    expect(screen.getByText('"PENDING"')).toBeInTheDocument();

    // Object.prototype must remain completely unpolluted and intact
    expect(({} as Record<string, unknown>).polluted).toBeUndefined();
    expect(Object.prototype.hasOwnProperty.call(Object.prototype, "polluted")).toBe(false);
    expect(typeof ({}).toString).toBe("function");
    expect(Object.getPrototypeOf({})).toBe(Object.prototype);
  });
});
