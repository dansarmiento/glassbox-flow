import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

afterEach(cleanup);
import type {
  GlassboxMetadata,
  MetricCompareArtifact,
  RichVisualArtifact,
  TableDeltaArtifact,
} from "../../../contracts/generated";
import { GenericArtifactCard } from "../GenericArtifactCard";
import type { ArtifactEnvelope } from "../types";

const BASE_METADATA: GlassboxMetadata = {
  schema_version: "glassbox.v1.1",
  repo_id: "lakehouse-pyspark-migration-kit",
  node_id: "duckdb_pyspark_parity",
  stage: "silver",
  iteration: 1,
  emitted_at: "2026-12-23T12:10:20Z",
  lineage_keys: { migration_job: "omop_claims_rollup_v2" },
  lens_hint: "both",
  access_context: {
    auth_mode: "obo_rls",
    principal_label: "lakehouse_analyst_obo",
    has_token_present: true,
    fail_closed_enforced: true,
  },
};

const TABLE_DELTA_ARTIFACT: TableDeltaArtifact = {
  artifact_type: "table_delta",
  table_name: "gold_omop_claims_rollup",
  display_meta: { parity_delta_usd: "0.00", suppressed_cells: 1 },
  before: {
    label: "DuckDB Reference Engine",
    row_count: 480,
    null_rate: 0.0,
    columns: [
      { name: "cohort_id", value_type: "string", nullable: false },
      { name: "patient_count", value_type: "suppressed", nullable: false },
      { name: "total_allowed_usd", value_type: "decimal_str", nullable: false },
      { name: "parity_delta_usd", value_type: "decimal_str", nullable: false },
    ],
    sample_rows: [
      {
        cohort_id: "omop-hot-01",
        patient_count: 48210,
        total_allowed_usd: "41250800.25",
        parity_delta_usd: "0.00",
      },
      {
        cohort_id: "omop-rare-99",
        patient_count: "<10 (Suppressed)",
        total_allowed_usd: "18420.00",
        parity_delta_usd: "0.00",
      },
    ],
  },
  after: {
    label: "PySpark Migrated Candidate",
    row_count: 480,
    null_rate: 0.0,
    columns: [
      { name: "cohort_id", value_type: "string", nullable: false },
      { name: "patient_count", value_type: "suppressed", nullable: false },
      { name: "total_allowed_usd", value_type: "decimal_str", nullable: false },
      { name: "parity_delta_usd", value_type: "decimal_str", nullable: false },
    ],
    sample_rows: [
      {
        cohort_id: "omop-hot-01",
        patient_count: 48210,
        total_allowed_usd: "41250800.25",
        parity_delta_usd: "0.00",
      },
      {
        cohort_id: "omop-rare-99",
        patient_count: "<10 (Suppressed)",
        total_allowed_usd: "18420.00",
        parity_delta_usd: "0.00",
      },
    ],
  },
  parity_checksum: {
    reference_sha256:
      "9041efda5cbc281c07c99bb34aec872063a518be871517b966a08872be0dedf0",
    candidate_sha256:
      "9041efda5cbc281c07c99bb34aec872063a518be871517b966a08872be0dedf0",
    matched: true,
  },
  suppressed_cells: [
    {
      snapshot: "after",
      row_index: 1,
      column: "patient_count",
      display_value: "<10 (Suppressed)",
      policy_code: "OMOP_SMALL_CELL_LT10",
    },
  ],
  diff_highlights: [
    {
      column: "total_allowed_usd",
      metric_label: "Aggregate Monetary Parity (USD)",
      before_value: "84219504.75",
      after_value: "84219504.75",
      delta_value: "0.00",
      is_parity_pass: true,
    },
  ],
};

const METRIC_COMPARE_ARTIFACT: MetricCompareArtifact = {
  artifact_type: "metric_compare",
  comparison_title: "Zipfian Skew Join Wall-Clock Runtime (1.2M Rows)",
  unit: "seconds",
  baseline: {
    label: "Baseline Unoptimized Spark",
    value: "48.16",
    value_type: "decimal_str",
  },
  current: {
    label: "AQE Skew + Delta Skipping",
    value: "28.00",
    value_type: "decimal_str",
  },
  delta_badge: "1.72x speedup | 71.4% Delta files skipped",
  chart_hint: "bar_pair",
  engine_telemetry: {
    shuffle_read_bytes: 184549376,
    shuffle_write_bytes: 142606336,
    disk_spill_bytes: 0,
    delta_files_scanned: 20,
    delta_files_skipped: 50,
    delta_commit_version: 42,
    output_checksum_match: true,
  },
};

const RICH_VISUAL_ARTIFACT: RichVisualArtifact = {
  artifact_type: "rich_visual",
  renderer: "plotly_json",
  caption:
    "Side-by-side runtime speedup (1.72x) and Delta data skipping efficiency.",
  spec: { data: [{ type: "bar", x: ["Baseline", "AQE"], y: [48.16, 28.0] }] },
  summary_kpis: [
    { label: "Skew Speedup", value: "1.72x", unit: null, tone: "positive" },
    { label: "Delta File Skip", value: "71.4%", unit: null, tone: "positive" },
    {
      label: "Monetary Parity Delta",
      value: "0.00",
      unit: "USD",
      tone: "positive",
    },
    { label: "Disk Spill", value: "0", unit: "bytes", tone: "neutral" },
  ],
};

function makeEnvelope(
  type: ArtifactEnvelope["artifact_type"],
  id: string,
): ArtifactEnvelope {
  return {
    artifact_id: id,
    artifact_type: type,
    role: "intermediate",
    business_caption: `Business caption for ${type}`,
    dev_notes: `Technical notes for ${type}`,
    display_meta: {},
    node_id: "duckdb_pyspark_parity",
    iteration: 1,
    frame_index: 5,
  };
}

describe("GenericArtifactCard", () => {
  it("renders table_delta with 0.00 decimal_str parity, emerald checksum badge, and amber <10 (Suppressed) privacy pills", () => {
    const { container } = render(
      <GenericArtifactCard
        artifact={TABLE_DELTA_ARTIFACT}
        envelope={makeEnvelope("table_delta", "art-lh-table-002")}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey="cohort_id"
        activeLineageValue="omop-hot-01"
      />,
    );

    const root = screen.getByTestId("artifact-generic-table_delta");
    expect(root).toBeInTheDocument();
    expect(screen.getByText("gold_omop_claims_rollup")).toBeInTheDocument();

    const parityBadge = screen.getByTestId("table-delta-parity-badge");
    expect(parityBadge).toHaveTextContent("SHA-256 Parity Matched");
    expect(parityBadge.className).toContain("#10B981");

    expect(screen.getByText("delta: 0.00")).toBeInTheDocument();

    const suppressedBadges = screen.getAllByTestId("suppressed-cell-badge");
    expect(suppressedBadges.length).toBeGreaterThanOrEqual(2);
    for (const badge of suppressedBadges) {
      expect(badge).toHaveTextContent("<10 (Suppressed)");
      expect(badge.className).toContain("#F59E0B");
    }

    // Lineage highlighting matches omop-hot-01
    const marks = container.querySelectorAll('mark[data-lineage-match="true"]');
    expect(marks.length).toBeGreaterThanOrEqual(2);

    // Developer JSON viewer visible in developer lens
    expect(screen.getByTestId("generic-developer-json")).toBeInTheDocument();
  });

  it("renders metric_compare with baseline/current decimal_str values and engine telemetry counters", () => {
    render(
      <GenericArtifactCard
        artifact={METRIC_COMPARE_ARTIFACT}
        envelope={makeEnvelope("metric_compare", "art-lh-metric-004")}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    const root = screen.getByTestId("artifact-generic-metric_compare");
    expect(root).toBeInTheDocument();
    expect(
      within(root).getByText("1.72x speedup | 71.4% Delta files skipped"),
    ).toBeInTheDocument();
    expect(within(root).getByText("48.16")).toBeInTheDocument();
    expect(within(root).getByText("28.00")).toBeInTheDocument();
    expect(within(root).getByText("0 B")).toBeInTheDocument();
    expect(within(root).getByText("v42")).toBeInTheDocument();
    expect(within(root).getByText("50 (71.4%)")).toBeInTheDocument();
    expect(screen.queryByTestId("generic-developer-json")).not.toBeInTheDocument();
  });

  it("renders rich_visual with summary_kpis strip, renderer badge, and developer spec preview", () => {
    render(
      <GenericArtifactCard
        artifact={RICH_VISUAL_ARTIFACT}
        envelope={makeEnvelope("rich_visual", "art-lh-visual-005")}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    expect(screen.getByTestId("artifact-generic-rich_visual")).toBeInTheDocument();
    expect(screen.getByTestId("rich-visual-renderer-badge")).toHaveTextContent(
      "plotly_json",
    );
    expect(screen.getByText("1.72x")).toBeInTheDocument();
    expect(screen.getByText("71.4%")).toBeInTheDocument();
    expect(screen.getByText("0.00")).toBeInTheDocument();
    expect(screen.getByTestId("generic-developer-json")).toBeInTheDocument();
  });
});
