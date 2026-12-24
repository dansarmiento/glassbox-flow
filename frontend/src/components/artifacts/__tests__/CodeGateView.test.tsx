import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

afterEach(cleanup);
import type {
  CodeGateArtifact,
  GlassboxMetadata,
} from "../../../contracts/generated";
import { CodeGateView } from "../CodeGateView";
import { tokenizeCode } from "../syntaxTokenizer";
import type { ArtifactEnvelope } from "../types";

const BASE_METADATA: GlassboxMetadata = {
  schema_version: "glassbox.v1.1",
  repo_id: "lakehouse-pyspark-migration-kit",
  node_id: "spark_explain_gate",
  stage: "gold",
  iteration: 1,
  emitted_at: "2026-12-23T12:10:28Z",
  lineage_keys: { migration_job: "omop_claims_rollup_v2" },
  lens_hint: "both",
  access_context: {
    auth_mode: "obo_rls",
    principal_label: "lakehouse_analyst_obo",
    has_token_present: true,
    fail_closed_enforced: true,
  },
};

const SPARK_ENVELOPE: ArtifactEnvelope = {
  artifact_id: "art-lh-explain-003",
  artifact_type: "code_gate",
  role: "intermediate",
  business_caption:
    "Verified Spark execution plan handles skewed cohorts automatically without disk spill.",
  dev_notes:
    "EXPLAIN FORMATTED confirms AQE skew join split and Delta file skipping.",
  display_meta: { aqe_skew: true, spill_bytes: 0 },
  node_id: "spark_explain_gate",
  iteration: 1,
  frame_index: 7,
};

const SPARK_CODE_GATE: CodeGateArtifact = {
  artifact_type: "code_gate",
  language: "spark_plan",
  code_text: [
    "== Physical Plan ==",
    "AdaptiveSparkPlan (7)",
    "+- HashAggregate (6)",
    "   +- AQEShuffleRead coalesced (5)",
    "      +- ShuffleQueryStage 1 (4)",
    "         +- SortMergeJoin [cohort_id#12], [cohort_id#41], Inner (isSkew=true) (3)",
    "            :- AQEShuffleRead coalesced and skewed (2)",
    "            +- FileScan parquet omop_claims [partitionFilters=[service_month='2026-12']] (1)",
  ].join("\n"),
  ast_checks: [
    {
      check_id: "spark-plan-01",
      rule_name: "aqe_skew_join_enabled",
      passed: true,
      severity: "info",
      message: "AQE skewed partition split active on SortMergeJoin [cohort_id].",
    },
    {
      check_id: "spark-plan-02",
      rule_name: "delta_partition_pruning_active",
      passed: true,
      severity: "info",
      message:
        "FileScan prunes 50 of 70 Delta data files (71.4% file skipping).",
    },
  ],
  operator_highlights: [
    {
      line_start: 6,
      line_end: 7,
      operator: "SortMergeJoin (isSkew=true)",
      note: "AQE dynamically splits hot Zipfian partition omop-hot-01.",
      severity: "info",
    },
    {
      line_start: 8,
      line_end: 8,
      operator: "FileScan parquet",
      note: "Delta data skipping prunes 71.4% of files via partition/Z-order stats.",
      severity: "info",
    },
  ],
  execution_summary: {
    status: "passed",
    engine: "Spark 4.0 Photon / AQE (plan capture)",
    summary:
      "EXPLAIN FORMATTED verified AQE skew split and zero BroadcastNestedLoopJoin.",
    duration_ms: 18.5,
    rows_affected: 1200000,
  },
};

const JSON_TOOL_GATE: CodeGateArtifact = {
  artifact_type: "code_gate",
  language: "json_tool",
  code_text: [
    "{",
    '  "cpt_code": "72148",',
    '  "icd10_code": "M54.16",',
    '  "policy_id": "CMS-LCD-L33721",',
    '  "tool": "cms_policy_lookup"',
    "}",
  ].join("\n"),
  ast_checks: [
    {
      check_id: "mcp-ast-01",
      rule_name: "fastmcp_read_only_schema",
      passed: true,
      severity: "info",
      message:
        "FastMCP tool payload conforms to read-only CMS policy lookup schema.",
    },
    {
      check_id: "mcp-ast-02",
      rule_name: "zero_phi_in_tool_args",
      passed: false,
      severity: "error",
      message: "Synthetic failure check test row.",
    },
  ],
  operator_highlights: [
    {
      line_start: 3,
      line_end: 5,
      operator: "cms_policy_lookup",
      note: "Resolves CMS-LCD-L33721 42-day conservative therapy requirement.",
      severity: "warn",
    },
  ],
  execution_summary: {
    status: "warning",
    engine: "FastMCP 2.x (read-only)",
    summary: "Resolved CMS-LCD-L33721 criteria in 31.0 ms.",
    duration_ms: 31.0,
    rows_affected: 1,
  },
};

describe("CodeGateView & syntaxTokenizer", () => {
  it("highlights 1-indexed operator_highlights on spark_plan and renders AST checks", () => {
    render(
      <CodeGateView
        artifact={SPARK_CODE_GATE}
        envelope={SPARK_ENVELOPE}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    expect(screen.getByTestId("artifact-code_gate")).toBeInTheDocument();
    expect(screen.getByTestId("code-gate-status")).toHaveTextContent("PASSED");
    expect(screen.getByText("18.5 ms")).toBeInTheDocument();
    expect(screen.getByText("1,200,000 rows")).toBeInTheDocument();

    const pre = screen.getByTestId("code-gate-pre");
    const highlighted = pre.querySelectorAll('[data-highlighted="true"]');
    expect(highlighted.length).toBe(3); // lines 6, 7, 8
    expect(
      Array.from(highlighted).map((el) => el.getAttribute("data-line-number")),
    ).toEqual(["6", "7", "8"]);

    expect(screen.getByTestId("operator-callout-6")).toHaveTextContent(
      "SortMergeJoin (isSkew=true)",
    );
    expect(screen.getByTestId("operator-callout-8")).toHaveTextContent(
      "FileScan parquet",
    );

    const astTable = screen.getByTestId("code-gate-ast-checks");
    expect(within(astTable).getByText("aqe_skew_join_enabled")).toBeInTheDocument();
    expect(
      within(astTable).getByText("delta_partition_pruning_active"),
    ).toBeInTheDocument();
    expect(within(astTable).getByText("2/2 Passed")).toBeInTheDocument();
  });

  it("highlights 1-indexed operator_highlights on json_tool and surfaces failing AST checks", () => {
    render(
      <CodeGateView
        artifact={JSON_TOOL_GATE}
        envelope={{ ...SPARK_ENVELOPE, artifact_id: "art-pa-codegate-001" }}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    expect(screen.getByTestId("code-gate-status")).toHaveTextContent("WARNING");
    const pre = screen.getByTestId("code-gate-pre");
    const highlighted = pre.querySelectorAll('[data-highlighted="true"]');
    expect(
      Array.from(highlighted).map((el) => el.getAttribute("data-line-number")),
    ).toEqual(["3", "4", "5"]);

    const astTable = screen.getByTestId("code-gate-ast-checks");
    expect(within(astTable).getByText("1/2 Passed")).toBeInTheDocument();
    expect(within(astTable).getByText("FAIL")).toBeInTheDocument();
  });

  it("tokenizes sql, python, json_tool, and spark_plan losslessly with expected token kinds", () => {
    const sparkLines = tokenizeCode(SPARK_CODE_GATE.code_text, "spark_plan");
    expect(sparkLines).toHaveLength(8);
    expect(sparkLines[5]?.tokens.some((t) => t.kind === "operator" && t.text === "SortMergeJoin")).toBe(true);
    expect(sparkLines[5]?.tokens.some((t) => t.kind === "number" && t.text === "isSkew=true")).toBe(true);
    for (const line of sparkLines) {
      expect(line.tokens.map((t) => t.text).join("")).toBe(line.raw);
    }

    const sqlLines = tokenizeCode(
      "SELECT cohort_id, SUM(amount) FROM claims WHERE active = TRUE -- filter",
      "sql",
    );
    expect(sqlLines[0]?.tokens.some((t) => t.kind === "keyword" && t.text === "SELECT")).toBe(true);
    expect(sqlLines[0]?.tokens.some((t) => t.kind === "comment")).toBe(true);
    expect(sqlLines[0]?.tokens.map((t) => t.text).join("")).toBe(sqlLines[0]?.raw);

    const pyLines = tokenizeCode(
      'def check(days: int) -> bool:\n    return days >= 42  # CMS threshold',
      "python",
    );
    expect(pyLines[0]?.tokens.some((t) => t.kind === "keyword" && t.text === "def")).toBe(true);
    expect(pyLines[1]?.tokens.some((t) => t.kind === "number" && t.text === "42")).toBe(true);
    expect(pyLines[1]?.tokens.some((t) => t.kind === "comment")).toBe(true);
    for (const line of pyLines) {
      expect(line.tokens.map((t) => t.text).join("")).toBe(line.raw);
    }
  });
});

describe("CodeGateView spark_plan operator summary strip (M4)", () => {
  it("renders spark-plan-operator-strip only for spark_plan and focuses line on chip click", () => {
    const { rerender } = render(
      <CodeGateView
        artifact={SPARK_CODE_GATE}
        envelope={SPARK_ENVELOPE}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    const strip = screen.getByTestId("spark-plan-operator-strip");
    expect(strip).toBeInTheDocument();
    expect(within(strip).getByText("AQE Skew Split")).toBeInTheDocument();
    expect(within(strip).getByText("AQEShuffleRead")).toBeInTheDocument();
    expect(within(strip).getByText("FileScan pruning")).toBeInTheDocument();

    // Clicking AQE Skew Split chip focuses line 6 with data-focused="true"
    fireEvent.click(within(strip).getByText("AQE Skew Split"));
    const pre = screen.getByTestId("code-gate-pre");
    const focusedLine = pre.querySelector('[data-line-number="6"]');
    expect(focusedLine).toHaveAttribute("data-focused", "true");

    // Non-spark_plan language (json_tool) omits the spark plan operator strip
    rerender(
      <CodeGateView
        artifact={JSON_TOOL_GATE}
        envelope={{ ...SPARK_ENVELOPE, artifact_id: "art-pa-codegate-002" }}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );
    expect(
      screen.queryByTestId("spark-plan-operator-strip"),
    ).not.toBeInTheDocument();
  });

  it("renders spark-plan-diff-chip for optimization arrows and crimson warning chip for BroadcastNestedLoopJoin", () => {
    const diffPlan: CodeGateArtifact = {
      ...SPARK_CODE_GATE,
      code_text: [
        "== Physical Plan ==",
        "AdaptiveSparkPlan (4)",
        "+- BroadcastHashJoin [cohort_id#12], [cohort_id#41], Inner (3)",
        "   +- BroadcastNestedLoopJoin BuildRight, Cross (2)",
        "      +- FileScan parquet omop_claims [partitionFilters=[service_month='2026-12']] (1)",
      ].join("\n"),
      operator_highlights: [
        {
          line_start: 3,
          line_end: 3,
          operator: "SortMergeJoin -> BroadcastHashJoin",
          note: "AQE switched join strategy at runtime after filtering dim table.",
          severity: "info",
        },
        {
          line_start: 4,
          line_end: 4,
          operator: "BroadcastNestedLoopJoin",
          note: "Detected non-equi nested loop fallback.",
          severity: "error",
        },
      ],
    };

    render(
      <CodeGateView
        artifact={diffPlan}
        envelope={{ ...SPARK_ENVELOPE, artifact_id: "art-lh-explain-diff" }}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    const strip = screen.getByTestId("spark-plan-operator-strip");
    const diffChip = within(strip).getByTestId("spark-plan-diff-chip");
    expect(diffChip).toHaveTextContent("SortMergeJoin -> BroadcastHashJoin");

    // Clicking diff chip focuses line 3
    fireEvent.click(diffChip);
    const line3 = screen
      .getByTestId("code-gate-pre")
      .querySelector('[data-line-number="3"]');
    expect(line3).toHaveAttribute("data-focused", "true");

    // Crimson BroadcastNestedLoopJoin warning chip present
    const bnljButton = within(strip)
      .getByText("BroadcastNestedLoopJoin")
      .closest("button");
    expect(bnljButton).not.toBeNull();
    expect(bnljButton?.className).toContain("#EF4444");
  });
});
