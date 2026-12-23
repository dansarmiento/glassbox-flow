import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

afterEach(cleanup);
import type {
  GlassboxMetadata,
  IntakeQualityGate,
  SourceManifestArtifact,
} from "../../../contracts/generated";
import { SourceManifestView } from "../SourceManifestView";
import type { ArtifactEnvelope } from "../types";

const BASE_METADATA: GlassboxMetadata = {
  schema_version: "glassbox.v1.1",
  repo_id: "databricks-hls-prior-auth-agent",
  node_id: "origin_synthea",
  stage: "origin",
  iteration: 1,
  emitted_at: "2026-12-23T12:00:09Z",
  lineage_keys: { patient_id: "syn-p-00412", request_id: "pa-req-00412" },
  lens_hint: "both",
  access_context: {
    auth_mode: "local_synthetic",
    principal_label: "clinical_reviewer_demo",
    allowed_scopes: ["prior_auth:read"],
    masked_columns: ["synthetic_ssn"],
    has_token_present: true,
    fail_closed_enforced: true,
  },
};

const BASE_ENVELOPE: ArtifactEnvelope = {
  artifact_id: "art-pa-origin-001",
  artifact_type: "source_manifest",
  role: "input",
  business_caption:
    "Verified 100% synthetic Synthea intake for syn-p-00412 with 8 CMS policies and 13/13 Kahn DQD passes.",
  dev_notes:
    "Stage 0 origin manifest anchored to syn-p-00412; zero real PHI present.",
  display_meta: { dqd_checks: "13/13", policies: 8 },
  node_id: "origin_synthea",
  iteration: 1,
  frame_index: 3,
};

function make13KahnGates(): IntakeQualityGate[] {
  return Array.from({ length: 13 }, (_, idx) => ({
    gate_id: `dqd-${String(idx + 1).padStart(2, "0")}`,
    gate_name: `Kahn DQD conformance check ${idx + 1}`,
    passed: true,
    checked_records: 500,
    failed_records: 0,
    details: `Detailed verification note for gate ${idx + 1}.`,
  }));
}

const GOLDEN_MANIFEST: SourceManifestArtifact = {
  artifact_type: "source_manifest",
  display_meta: { dqd_passed: 13, cms_policies: 8, synthetic: true },
  zero_phi_attestation: {
    is_synthetic: true,
    verified_by: "glassbox_origin_validator_v1",
    badge_label: "100% SYNTHETIC — ZERO PHI",
  },
  base_generator: {
    tool: "Synthea",
    version: "3.3.0",
    seed: 202612,
    parameters: {
      cohort_size: 500,
      clinical_module: "lumbar_radiculopathy",
      cms_policy_count: 8,
    },
  },
  prep_enrichment_chain: [
    {
      step_id: "prep-01",
      name: "Synthea FHIR R4 Export",
      description: "Generate synthetic patient cohort and clinical notes.",
      record_count_out: 500,
    },
    {
      step_id: "prep-02",
      name: "CMS NCD/LCD Policy Attachment",
      description: "Attach 8 structured CMS NCD/LCD medical necessity criteria.",
      record_count_out: 8,
    },
    {
      step_id: "prep-03",
      name: "Kahn DQD 13-Check Validation",
      description: "Execute 13 Kahn Data Quality Dashboard conformance checks.",
      record_count_out: 500,
    },
  ],
  intake_quality_gates: make13KahnGates(),
  raw_entity_snapshots: [
    {
      table_name: "bronze_synthea_prior_auth_requests",
      primary_key: "request_id",
      lineage_key_field: "patient_id",
      total_rows: 500,
      columns: [
        { name: "request_id", value_type: "string", nullable: false },
        { name: "patient_id", value_type: "string", nullable: false },
        { name: "cpt_code", value_type: "string", nullable: false },
        { name: "estimated_cost_usd", value_type: "decimal_str", nullable: false },
      ],
      sample_rows: [
        {
          request_id: "pa-req-00412",
          patient_id: "syn-p-00412",
          cpt_code: "72148",
          estimated_cost_usd: "1450.00",
        },
      ],
    },
  ],
  policy_corpus_refs: ["CMS-LCD-L33721", "CMS-NCD-220.2"],
};

describe("SourceManifestView", () => {
  it("renders emerald Zero-PHI attestation, 13/13 Kahn DQD gates, decimal_str, and lineage highlights", () => {
    const { container } = render(
      <SourceManifestView
        artifact={GOLDEN_MANIFEST}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey="patient_id"
        activeLineageValue="syn-p-00412"
      />,
    );

    expect(screen.getByTestId("artifact-source_manifest")).toBeInTheDocument();

    const zeroPhi = screen.getByTestId("manifest-zero-phi");
    expect(zeroPhi).toHaveTextContent("100% SYNTHETIC — ZERO PHI");
    expect(zeroPhi).toHaveTextContent("glassbox_origin_validator_v1");
    expect(zeroPhi.className).toContain("#10B981");

    const dqdGrid = screen.getByTestId("manifest-dqd-grid");
    expect(within(dqdGrid).getByTestId("manifest-dqd-summary")).toHaveTextContent(
      "13/13 Passed",
    );
    expect(within(dqdGrid).getByText("dqd-01")).toBeInTheDocument();
    expect(within(dqdGrid).getByText("dqd-13")).toBeInTheDocument();

    // Base generator & policy refs
    expect(screen.getByText("Synthea")).toBeInTheDocument();
    expect(screen.getByText("seed=202612")).toBeInTheDocument();
    expect(screen.getByText("CMS-LCD-L33721")).toBeInTheDocument();

    // decimal_str value rendered with monospace + tabular-nums
    const costCell = screen.getByText("1450.00");
    expect(costCell.className).toContain("font-mono");
    expect(costCell.className).toContain("tabular-nums");

    // Lineage highlighting matches syn-p-00412
    const marks = container.querySelectorAll('mark[data-lineage-match="true"]');
    expect(marks.length).toBeGreaterThanOrEqual(2);
    expect(marks[0]).toHaveTextContent("syn-p-00412");

    // Developer details hidden in customer lens
    expect(screen.queryByTestId("artifact-dev-notes")).not.toBeInTheDocument();
    expect(
      screen.queryByText("Detailed verification note for gate 1."),
    ).not.toBeInTheDocument();
  });

  it("shows dev_notes, artifact_id, and DQD details in developer lens and crimson banner when is_synthetic=false", () => {
    const failedManifest: SourceManifestArtifact = {
      ...GOLDEN_MANIFEST,
      zero_phi_attestation: {
        is_synthetic: false,
        verified_by: "glassbox_origin_validator_v1",
        badge_label: "UNVERIFIED ORIGIN — BLOCKED",
      },
    };

    render(
      <SourceManifestView
        artifact={failedManifest}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    const zeroPhi = screen.getByTestId("manifest-zero-phi");
    expect(zeroPhi.className).toContain("#EF4444");
    expect(zeroPhi).toHaveTextContent("PHI ATTESTATION FAILED");

    expect(screen.getByTestId("artifact-header-id")).toHaveTextContent(
      "art-pa-origin-001",
    );
    expect(screen.getByTestId("artifact-dev-notes")).toBeInTheDocument();
    expect(
      screen.getByText("Detailed verification note for gate 1."),
    ).toBeInTheDocument();
  });

  it("enforces bounded <=25 sample rows and <=12 display_meta chips", () => {
    const oversizedRows = Array.from({ length: 30 }, (_, idx) => ({
      request_id: `pa-req-${idx}`,
      patient_id: `syn-p-${idx}`,
      cpt_code: "72148",
      estimated_cost_usd: "100.00",
    }));
    const manyMeta: Record<string, string> = {};
    for (let i = 0; i < 16; i += 1) {
      manyMeta[`k_${i}`] = `val_${i}`;
    }

    const boundedManifest: SourceManifestArtifact = {
      ...GOLDEN_MANIFEST,
      display_meta: manyMeta,
      raw_entity_snapshots: [
        {
          ...GOLDEN_MANIFEST.raw_entity_snapshots![0]!,
          sample_rows: oversizedRows,
        },
      ],
    };

    const { container } = render(
      <SourceManifestView
        artifact={boundedManifest}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    const bodyRows = container.querySelectorAll("tbody tr");
    expect(bodyRows.length).toBe(25);

    const metaWrap = screen.getByTestId("artifact-display-meta");
    expect(metaWrap.children.length).toBeLessThanOrEqual(12);
  });
});
