import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type {
  ChartHint,
  GlassboxMetadata,
  MetricCompareArtifact,
} from "../../../contracts/generated";
import { MetricCompareView } from "../MetricCompareView";
import type { ArtifactEnvelope } from "../types";

afterEach(cleanup);

const BASE_METADATA: GlassboxMetadata = {
  schema_version: "glassbox.v1.1",
  repo_id: "lakehouse-pyspark-migration-kit",
  node_id: "delta_perf_benchmark",
  stage: "gold",
  iteration: 1,
  emitted_at: "2026-12-23T12:10:36Z",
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
  artifact_id: "art-lh-metric-004",
  artifact_type: "metric_compare",
  role: "intermediate",
  business_caption:
    "Achieved 1.72x runtime speedup and skipped 71.4% of Delta files with zero disk spill.",
  dev_notes:
    "20 scanned / 50 skipped files (commit v42); output_checksum_match=True.",
  display_meta: { speedup: "1.72x", file_skip: "71.4%" },
  node_id: "delta_perf_benchmark",
  iteration: 1,
  frame_index: 9,
};

const GOLDEN_METRIC_COMPARE: MetricCompareArtifact = {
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
  display_meta: { speedup: "1.72x", files_skipped_pct: "71.4%" },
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

describe("MetricCompareView", () => {
  it("hides EngineTelemetry in Customer Lens and shows it strictly in Developer Lens", () => {
    const { rerender } = render(
      <MetricCompareView
        artifact={GOLDEN_METRIC_COMPARE}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    const root = screen.getByTestId("artifact-metric_compare");
    expect(root).toHaveAttribute("data-chart-hint", "bar_pair");
    expect(
      within(screen.getByTestId("metric-card-baseline")).getByText("48.16"),
    ).toBeInTheDocument();
    expect(
      within(screen.getByTestId("metric-card-current")).getByText("28.00"),
    ).toBeInTheDocument();

    // STRICT: EngineTelemetry hidden in Customer Lens
    expect(
      screen.queryByTestId("metric-engine-telemetry"),
    ).not.toBeInTheDocument();

    // Switch to Developer Lens -> EngineTelemetry appears
    rerender(
      <MetricCompareView
        artifact={GOLDEN_METRIC_COMPARE}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    const telemetryPanel = screen.getByTestId("metric-engine-telemetry");
    expect(telemetryPanel).toBeInTheDocument();
    expect(within(telemetryPanel).getByText("176.0 MB")).toBeInTheDocument();
    expect(within(telemetryPanel).getByText("136.0 MB")).toBeInTheDocument();
    expect(within(telemetryPanel).getByText("0 B")).toBeInTheDocument();
    expect(within(telemetryPanel).getByText("20 / 70")).toBeInTheDocument();
    expect(within(telemetryPanel).getByText("50 (71.4%)")).toBeInTheDocument();
    expect(within(telemetryPanel).getByText("v42")).toBeInTheDocument();
    expect(within(telemetryPanel).getByText("Verified")).toBeInTheDocument();
  });

  it.each<ChartHint>(["bar_pair", "partition_bars", "grid_skip", "gauge"])(
    "renders declarative 2D SVG for chart_hint=%s with zero canvas and zero NaN attributes",
    (chartHint) => {
      const artifact: MetricCompareArtifact = {
        ...GOLDEN_METRIC_COMPARE,
        chart_hint: chartHint,
        display_meta: {
          hot_key_share: 0.42,
          partitions_before: 200,
          partitions_after: 48,
        },
      };

      const { container } = render(
        <MetricCompareView
          artifact={artifact}
          envelope={BASE_ENVELOPE}
          metadata={BASE_METADATA}
          lens="customer"
          activeLineageKey={null}
          activeLineageValue={null}
        />,
      );

      expect(screen.getByTestId("artifact-metric_compare")).toHaveAttribute(
        "data-chart-hint",
        chartHint,
      );
      const svg = screen.getByTestId(`metric-chart-${chartHint}`);
      expect(svg.tagName.toLowerCase()).toBe("svg");
      expect(svg).toHaveAttribute("role", "img");
      expect(container.querySelector("canvas")).toBeNull();
      expect(svg.innerHTML).not.toContain("NaN");
      expect(svg.innerHTML).not.toContain("Infinity");
    },
  );

  it("caps grid_skip at 100 normalized tiles and falls back cleanly without engine_telemetry", () => {
    const hugeSkip: MetricCompareArtifact = {
      ...GOLDEN_METRIC_COMPARE,
      chart_hint: "grid_skip",
      engine_telemetry: {
        delta_files_scanned: 300,
        delta_files_skipped: 700,
        disk_spill_bytes: 1048576,
      },
    };

    const { rerender } = render(
      <MetricCompareView
        artifact={hugeSkip}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    const svg = screen.getByTestId("metric-chart-grid_skip");
    // 100 normalized tiles + 1 background rect + 2 legend rects = 103 rects
    expect(svg.querySelectorAll("rect").length).toBe(103);
    expect(svg).toHaveTextContent("300/1,000 scanned · 70.0% skipped");
    expect(
      within(screen.getByTestId("metric-engine-telemetry")).getByText("1.0 MB")
        .className,
    ).toContain("#F59E0B");

    // Without engine_telemetry: proportional fallback, zero NaN
    rerender(
      <MetricCompareView
        artifact={{
          ...GOLDEN_METRIC_COMPARE,
          chart_hint: "grid_skip",
          engine_telemetry: null,
        }}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    const fallbackSvg = screen.getByTestId("metric-chart-grid_skip");
    expect(fallbackSvg.innerHTML).not.toContain("NaN");
    expect(
      screen.queryByTestId("metric-engine-telemetry"),
    ).not.toBeInTheDocument();
  });

  it("preserves exact high-precision USD decimal_str and guards zero/NaN values in gauge", () => {
    const monetaryGauge: MetricCompareArtifact = {
      artifact_type: "metric_compare",
      comparison_title: "Monetary Parity Guardrail",
      unit: "USD",
      baseline: {
        label: "Reference Exposure",
        value: "99999999999999999.99",
        value_type: "decimal_str",
      },
      current: {
        label: "Candidate Exposure",
        value: "0.00",
        value_type: "decimal_str",
      },
      delta_badge: "$0.00 variance",
      chart_hint: "gauge",
      engine_telemetry: null,
    };

    render(
      <MetricCompareView
        artifact={monetaryGauge}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    expect(
      within(screen.getByTestId("metric-card-baseline")).getByText(
        "$99,999,999,999,999,999.99",
      ),
    ).toBeInTheDocument();
    expect(
      within(screen.getByTestId("metric-card-current")).getByText("$0.00"),
    ).toBeInTheDocument();

    const gaugeSvg = screen.getByTestId("metric-chart-gauge");
    expect(gaugeSvg.innerHTML).not.toContain("NaN");
  });
});
