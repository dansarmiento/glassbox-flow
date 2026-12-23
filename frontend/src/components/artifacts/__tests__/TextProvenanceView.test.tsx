import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(cleanup);
import type {
  GlassboxMetadata,
  TextProvenanceArtifact,
} from "../../../contracts/generated";
import { TextProvenanceView } from "../TextProvenanceView";
import type { ArtifactEnvelope } from "../types";

const BASE_METADATA: GlassboxMetadata = {
  schema_version: "glassbox.v1.1",
  repo_id: "databricks-hls-prior-auth-agent",
  node_id: "langgraph_policy_eval",
  stage: "agent",
  iteration: 2,
  emitted_at: "2026-12-23T12:00:51Z",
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
  artifact_id: "art-pa-text-002",
  artifact_type: "text_provenance",
  role: "intermediate",
  business_caption:
    "Detected PCP vs PT contradiction: PT log shows 21 elapsed days vs 42-day CMS threshold.",
  dev_notes:
    "All citations SHA-256 & char-offset grounded; Zero-Math date delta evaluated deterministically.",
  display_meta: { iteration: 2, grounding_verified: true },
  node_id: "langgraph_policy_eval",
  iteration: 2,
  frame_index: 15,
};

const GOLDEN_TEXT_PROVENANCE: TextProvenanceArtifact = {
  artifact_type: "text_provenance",
  display_meta: { authors_compared: 2, contradiction: true, elapsed_days: 21 },
  source_docs: [
    {
      doc_id: "doc-pcp-00412",
      author_role: "PCP",
      title: "Synthetic PCP Referral Summary",
      text_sha256:
        "1cfa2455c345721cbeff8cb7753fdf6a07b3142218c28a01c71a0c68612dc160",
      phi_scrub_version: "phi-scrub-v2.1",
      text: "Synthetic PCP Referral Note (syn-p-00412): Patient reports persistent lumbar radiculopathy radiating to left calf. PCP summarizes patient completed 6 weeks of conservative physical therapy and requests Lumbar MRI without contrast (CPT 72148). No cauda equina symptoms.",
      authored_at: "2026-10-23T14:15:00Z",
    },
    {
      doc_id: "doc-pt-00412",
      author_role: "Physical Therapist",
      title: "Synthetic PT Progress Log",
      text_sha256:
        "c1af0b6d39018b8e06141f2abb6065751ee9a3e4b1b27f68f7cc26c268b911ab",
      phi_scrub_version: "phi-scrub-v2.1",
      text: "Synthetic Physical Therapy Progress Note (syn-p-00412): Initial PT evaluation occurred on 2026-10-01 and most recent attended session was 2026-10-22 (21 elapsed calendar days, 4 sessions completed due to two missed appointments). No progressive motor deficit noted.",
      authored_at: "2026-10-22T16:40:00Z",
    },
  ],
  findings: [
    {
      finding_id: "f-pcp-duration",
      claim:
        "PCP referral asserts 6 weeks of conservative physical therapy were completed.",
      polarity: "supports",
      citations: [
        {
          doc_id: "doc-pcp-00412",
          char_start: 115,
          char_end: 188,
          excerpt:
            "PCP summarizes patient completed 6 weeks of conservative physical therapy",
        },
      ],
    },
    {
      finding_id: "f-pt-contradiction",
      claim:
        "PT attendance log documents only 21 elapsed days (2026-10-01 to 2026-10-22), contradicting 6-week claim.",
      polarity: "contradicts",
      citations: [
        {
          doc_id: "doc-pt-00412",
          char_start: 56,
          char_end: 174,
          excerpt:
            "Initial PT evaluation occurred on 2026-10-01 and most recent attended session was 2026-10-22 (21 elapsed calendar days",
        },
      ],
    },
    {
      finding_id: "f-red-flag-absent",
      claim:
        "No acute neurological red-flag bypass criteria present in clinical notes.",
      polarity: "absent",
      citations: [
        {
          doc_id: "doc-pt-00412",
          char_start: 230,
          char_end: 265,
          excerpt: "No progressive motor deficit noted.",
        },
      ],
    },
  ],
  grounding_verified: true,
  deterministic_rule_eval: {
    rule_id: "rule-zero-math-pt-days",
    rule_name: "CMS-LCD-L33721 Conservative Therapy Elapsed Days",
    expression_label: "(pt_last_date - pt_start_date).days >= 42",
    inputs: {
      pt_start_date: "2026-10-01",
      pt_last_date: "2026-10-22",
      required_days: 42,
    },
    computed_value: 21,
    threshold: 42,
    passed: false,
  },
};

describe("TextProvenanceView", () => {
  it("enforces SURGICAL LOCK 1: contradicts uses Crimson #EF4444 (NEVER amber) and renders multi-citation doc-pt-00412", () => {
    const { container } = render(
      <TextProvenanceView
        artifact={GOLDEN_TEXT_PROVENANCE}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey="patient_id"
        activeLineageValue="syn-p-00412"
        focusedDocId="doc-pt-00412"
      />,
    );

    expect(screen.getByTestId("artifact-text_provenance")).toBeInTheDocument();

    // Focused doc has cyan ring
    const ptDocCard = screen.getByTestId("source-doc-doc-pt-00412");
    expect(ptDocCard).toHaveAttribute("data-focused", "true");
    expect(ptDocCard.className).toContain("#22D3EE");

    // Multi-citation inside doc-pt-00412: BOTH [56:174] contradicts AND [230:265] absent
    const ptMarks = ptDocCard.querySelectorAll("mark[data-polarity]");
    expect(ptMarks.length).toBe(2);

    const contradictsMark = ptMarks[0]!;
    expect(contradictsMark).toHaveAttribute("data-polarity", "contradicts");
    expect(contradictsMark).toHaveAttribute("data-citation-range", "56:174");
    expect(contradictsMark).toHaveTextContent(
      "Initial PT evaluation occurred on 2026-10-01 and most recent attended session was 2026-10-22 (21 elapsed calendar days",
    );
    expect(contradictsMark).toHaveTextContent("[56:174]");
    // Crimson #EF4444 — NEVER amber #F59E0B
    expect(contradictsMark.className).toContain("#EF4444");
    expect(contradictsMark.className).not.toContain("#F59E0B");
    expect(contradictsMark.className).not.toContain("amber");

    const absentMark = ptMarks[1]!;
    expect(absentMark).toHaveAttribute("data-polarity", "absent");
    expect(absentMark).toHaveAttribute("data-citation-range", "230:265");
    expect(absentMark).toHaveTextContent("No progressive motor deficit noted.");
    expect(absentMark).toHaveTextContent("[230:265]");
    expect(absentMark.className).toContain("slate");

    // Supports citation uses Emerald #10B981
    const pcpDocCard = screen.getByTestId("source-doc-doc-pcp-00412");
    const supportsMark = pcpDocCard.querySelector(
      'mark[data-polarity="supports"]',
    );
    expect(supportsMark).not.toBeNull();
    expect(supportsMark?.className).toContain("#10B981");

    // Finding polarity badge for contradicts is also Crimson #EF4444, never amber
    const contradictsFinding = screen.getByTestId("finding-f-pt-contradiction");
    const contradictsBadge = contradictsFinding.querySelector(
      '[data-polarity="contradicts"]',
    );
    expect(contradictsBadge?.className).toContain("#EF4444");
    expect(contradictsBadge?.className).not.toContain("#F59E0B");

    // Non-citation segment lineage match lights up syn-p-00412
    const lineageMarks = container.querySelectorAll(
      'mark[data-lineage-match="true"]',
    );
    expect(lineageMarks.length).toBeGreaterThanOrEqual(2);

    // Zero-Math rule card shows 21 vs 42 and crimson Threshold Unmet verdict
    const zeroMathCard = screen.getByTestId("zero-math-rule-card");
    expect(zeroMathCard).toHaveTextContent(
      "(pt_last_date - pt_start_date).days >= 42",
    );
    expect(zeroMathCard).toHaveTextContent("21");
    expect(zeroMathCard).toHaveTextContent("42");
    const verdict = within(zeroMathCard).getByTestId("zero-math-verdict");
    expect(verdict).toHaveTextContent("Threshold Unmet");
    expect(verdict.className).toContain("#EF4444");
  });

  it("handles null doc.text gracefully and invokes onSelectEvidenceRef on citation chip click", async () => {
    const user = userEvent.setup();
    const onSelectEvidenceRef = vi.fn();

    const redactedArtifact: TextProvenanceArtifact = {
      ...GOLDEN_TEXT_PROVENANCE,
      source_docs: [
        {
          ...GOLDEN_TEXT_PROVENANCE.source_docs[0]!,
          text: null,
        },
        GOLDEN_TEXT_PROVENANCE.source_docs[1]!,
      ],
    };

    render(
      <TextProvenanceView
        artifact={redactedArtifact}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey={null}
        activeLineageValue={null}
        onSelectEvidenceRef={onSelectEvidenceRef}
      />,
    );

    expect(
      screen.getByTestId("source-doc-redacted-doc-pcp-00412"),
    ).toHaveTextContent("Inline document text redacted / omitted");

    const citationButton = screen.getByRole("button", {
      name: /doc-pt-00412\s*\[56:174\]/,
    });
    await user.click(citationButton);
    expect(onSelectEvidenceRef).toHaveBeenCalledWith("doc-pt-00412");
  });

  it("slices citations safely by Unicode codepoints when multi-unit characters precede spans", () => {
    const unicodeArtifact: TextProvenanceArtifact = {
      artifact_type: "text_provenance",
      grounding_verified: true,
      source_docs: [
        {
          doc_id: "doc-uni-01",
          author_role: "PCP",
          title: "Unicode Note",
          text_sha256: "a".repeat(64),
          phi_scrub_version: "phi-scrub-v2.1",
          // 🩺 is 1 codepoint (2 UTF-16 code units); "🩺 Note: PASS" -> "PASS" is codepoints 8..12
          text: "🩺 Note: PASS",
        },
      ],
      findings: [
        {
          finding_id: "f-uni",
          claim: "Unicode offset verification",
          polarity: "supports",
          citations: [
            {
              doc_id: "doc-uni-01",
              char_start: 8,
              char_end: 12,
              excerpt: "PASS",
            },
          ],
        },
      ],
    };

    render(
      <TextProvenanceView
        artifact={unicodeArtifact}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    const docEl = screen.getByTestId("source-doc-doc-uni-01");
    const mark = docEl.querySelector('mark[data-polarity="supports"]');
    expect(mark).toHaveTextContent("PASS");
  });
});
