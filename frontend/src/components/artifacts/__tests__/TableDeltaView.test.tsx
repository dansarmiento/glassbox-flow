import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type {
  GlassboxMetadata,
  TableDeltaArtifact,
} from "../../../contracts/generated";
import { TableDeltaView } from "../TableDeltaView";
import type { ArtifactEnvelope } from "../types";

afterEach(cleanup);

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

const BASE_ENVELOPE: ArtifactEnvelope = {
  artifact_id: "art-lh-table-002",
  artifact_type: "table_delta",
  role: "intermediate",
  business_caption:
    "Certified $0.00 DuckDB-vs-PySpark monetary parity with OMOP <10 small-cell suppression.",
  dev_notes:
    "Exact SHA-256 parity across 480 cohort rollups using strict decimal_str columns.",
  display_meta: { parity_matched: true, delta_usd: "0.00" },
  node_id: "duckdb_pyspark_parity",
  iteration: 1,
  frame_index: 5,
};

const MATCHED_TABLE_DELTA: TableDeltaArtifact = {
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
        cohort_id: "omop-std-02",
        patient_count: 12940,
        total_allowed_usd: "42968704.50",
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
        cohort_id: "omop-std-02",
        patient_count: 12940,
        total_allowed_usd: "42968704.50",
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
      row_index: 2,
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
    {
      column: "patient_count",
      metric_label: "OMOP Small-Cell Suppression",
      before_value: "<10 (Suppressed)",
      after_value: "<10 (Suppressed)",
      delta_value: "0 leaks",
      is_parity_pass: true,
    },
  ],
};

describe("TableDeltaView", () => {
  it("renders matched parity verdict, pure-string USD formatting with raw tooltips, and <10 (Suppressed) amber badges", () => {
    render(
      <TableDeltaView
        artifact={MATCHED_TABLE_DELTA}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    expect(screen.getByTestId("artifact-table_delta")).toBeInTheDocument();

    const parityBadge = screen.getByTestId("table-delta-parity-badge");
    expect(parityBadge).toHaveTextContent("SHA-256 Parity Matched");
    expect(parityBadge.className).toContain("#10B981");

    // Diff highlights USD formatted cleanly without float coercion
    const highlights = screen.getByTestId("table-delta-diff-highlights");
    expect(within(highlights).getByText("$0.00")).toBeInTheDocument();
    expect(within(highlights).getAllByText("$84,219,504.75")).toHaveLength(2);
    expect(within(highlights).getByText("0 leaks")).toBeInTheDocument();

    // Snapshot table USD formatting + raw tooltip
    const afterTable = screen.getByTestId("table-delta-snapshot-after");
    const formattedAmount = within(afterTable).getByText("$41,250,800.25");
    expect(formattedAmount.closest("[title]")).toHaveAttribute(
      "title",
      "41250800.25",
    );

    // Amber <10 (Suppressed) privacy pills with OMOP policy_code title
    const suppressedBadges = screen.getAllByTestId("suppressed-cell-badge");
    expect(suppressedBadges).toHaveLength(2);
    for (const badge of suppressedBadges) {
      expect(badge).toHaveTextContent("<10 (Suppressed)");
      expect(badge.className).toContain("#F59E0B");
      expect(badge.getAttribute("title")).toContain("OMOP_SMALL_CELL_LT10");
    }

    // Identical snapshots do not render the diff-only toggle
    expect(
      screen.queryByTestId("table-delta-diff-toggle"),
    ).not.toBeInTheDocument();

    // Customer lens hides developer panel
    expect(
      screen.queryByTestId("table-delta-developer-panel"),
    ).not.toBeInTheDocument();
  });

  it("applies full-row cyan lineage highlight alongside inline lineage marks", () => {
    const { container } = render(
      <TableDeltaView
        artifact={MATCHED_TABLE_DELTA}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey="cohort_id"
        activeLineageValue="omop-hot-01"
      />,
    );

    const highlightedRows = container.querySelectorAll(
      'tr[data-lineage-row="true"]',
    );
    expect(highlightedRows).toHaveLength(2);
    for (const row of highlightedRows) {
      expect(row.className).toContain("#22D3EE");
    }

    const marks = container.querySelectorAll('mark[data-lineage-match="true"]');
    expect(marks.length).toBeGreaterThanOrEqual(2);
  });

  it("handles checksum mismatch, differing rows filter toggle, and pointer-based suppression", () => {
    const mismatched: TableDeltaArtifact = {
      ...MATCHED_TABLE_DELTA,
      after: {
        ...MATCHED_TABLE_DELTA.after,
        sample_rows: [
          {
            cohort_id: "omop-hot-01",
            patient_count: 48210,
            total_allowed_usd: "41250800.25",
            parity_delta_usd: "0.00",
          },
          {
            cohort_id: "omop-std-02",
            patient_count: 12940,
            total_allowed_usd: "42968705.00",
            parity_delta_usd: "0.50",
          },
          {
            cohort_id: "omop-rare-99",
            patient_count: 7, // Suppressed via suppressed_cells pointer even if raw differs
            total_allowed_usd: "18420.00",
            parity_delta_usd: "0.00",
          },
        ],
      },
      parity_checksum: {
        reference_sha256:
          "9041efda5cbc281c07c99bb34aec872063a518be871517b966a08872be0dedf0",
        candidate_sha256:
          "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff",
        matched: false,
      },
      diff_highlights: [
        {
          column: "total_allowed_usd",
          metric_label: "Aggregate Monetary Parity (USD)",
          before_value: "84219504.75",
          after_value: "84219505.25",
          delta_value: "0.50",
          is_parity_pass: false,
        },
      ],
    };

    render(
      <TableDeltaView
        artifact={mismatched}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    const parityBadge = screen.getByTestId("table-delta-parity-badge");
    expect(parityBadge).toHaveTextContent("Checksum Mismatch");
    expect(parityBadge.className).toContain("#EF4444");

    const toggle = screen.getByTestId("table-delta-diff-toggle");
    expect(toggle).toHaveTextContent("All rows (3)");

    // Filter to differing rows only (row 1 and row 2 differ)
    fireEvent.click(toggle);
    expect(toggle).toHaveTextContent("Differences only (2)");

    const afterTable = screen.getByTestId("table-delta-snapshot-after");
    expect(within(afterTable).queryByText("omop-hot-01")).not.toBeInTheDocument();
    expect(within(afterTable).getByText("omop-std-02")).toBeInTheDocument();
    expect(within(afterTable).getByText("omop-rare-99")).toBeInTheDocument();
    // Original row index 2 suppression pointer still matches after filtering!
    expect(
      within(afterTable).getByTestId("suppressed-cell-badge"),
    ).toHaveAttribute("title", expect.stringContaining("OMOP_SMALL_CELL_LT10"));

    // Developer lens panel displays full 64-char hashes, column schemas, and suppression audit
    const devPanel = screen.getByTestId("table-delta-developer-panel");
    expect(
      within(devPanel).getByText(
        "9041efda5cbc281c07c99bb34aec872063a518be871517b966a08872be0dedf0",
      ),
    ).toBeInTheDocument();
    expect(
      within(devPanel).getByText(
        "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff",
      ),
    ).toBeInTheDocument();
    expect(within(devPanel).getByText("OMOP_SMALL_CELL_LT10")).toBeInTheDocument();
    expect(within(devPanel).getByTestId("table-delta-copy-sha256")).toBeInTheDocument();
  });
});
