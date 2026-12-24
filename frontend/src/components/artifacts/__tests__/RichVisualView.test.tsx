import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type {
  GlassboxMetadata,
  RichVisualArtifact,
} from "../../../contracts/generated";
import { RichVisualView } from "../RichVisualView";
import type { ArtifactEnvelope } from "../types";

afterEach(cleanup);

const BASE_METADATA: GlassboxMetadata = {
  schema_version: "glassbox.v1.1",
  repo_id: "lakehouse-pyspark-migration-kit",
  node_id: "delta_perf_benchmark",
  stage: "gold",
  iteration: 1,
  emitted_at: "2026-12-23T12:10:40Z",
  lineage_keys: { migration_job: "omop_claims_rollup_v2" },
  lens_hint: "business",
  access_context: {
    auth_mode: "obo_rls",
    principal_label: "lakehouse_analyst_obo",
    has_token_present: true,
    fail_closed_enforced: true,
  },
};

const BASE_ENVELOPE: ArtifactEnvelope = {
  artifact_id: "art-lh-visual-005",
  artifact_type: "rich_visual",
  role: "output",
  business_caption:
    "Executive performance chart: 1.72x faster joins, 71.4% Delta files skipped, $0.00 parity.",
  dev_notes: "Declarative Plotly JSON spec styled with obsidian palette tokens.",
  display_meta: { renderer: "plotly_json", kpis: 4 },
  node_id: "delta_perf_benchmark",
  iteration: 1,
  frame_index: 10,
};

const GOLDEN_PLOTLY_ARTIFACT: RichVisualArtifact = {
  artifact_type: "rich_visual",
  renderer: "plotly_json",
  caption:
    "Side-by-side runtime speedup (1.72x) and Delta data skipping efficiency (50/70 files skipped).",
  spec: {
    data: [
      {
        type: "bar",
        name: "Runtime (s)",
        x: ["Baseline Skew", "AQE + Liquid"],
        y: [48.16, 28.0],
        marker: { color: ["#F59E0B", "#22D3EE"] },
      },
      {
        type: "bar",
        name: "Delta Files",
        x: ["Scanned", "Skipped"],
        y: [20, 50],
        marker: { color: ["#243047", "#10B981"] },
        xaxis: "x2",
        yaxis: "y2",
      },
    ],
    layout: {
      paper_bgcolor: "#090D14",
      plot_bgcolor: "#111827",
      font: { family: "Inter, sans-serif", color: "#E5E7EB" },
      title:
        "Zipfian 1.2M Skew Speedup (1.72x) & Delta File Skipping (71.4%)",
      grid: { rows: 1, columns: 2, pattern: "independent" },
    },
  },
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

describe("RichVisualView", () => {
  it("renders multi-panel plotly_json from golden lakehouse fixture with KPIs and dual-lens spec", () => {
    const { container, rerender } = render(
      <RichVisualView
        artifact={GOLDEN_PLOTLY_ARTIFACT}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    const root = screen.getByTestId("artifact-rich_visual");
    expect(root).toHaveAttribute("data-renderer", "plotly_json");
    expect(screen.getByTestId("rich-visual-renderer-badge")).toHaveTextContent(
      "plotly_json",
    );

    const plotly = screen.getByTestId("rich-visual-plotly");
    const svgs = plotly.querySelectorAll("svg");
    expect(svgs).toHaveLength(2);
    for (const svg of svgs) {
      expect(svg.innerHTML).not.toContain("NaN");
      expect(svg.innerHTML).not.toContain("Infinity");
    }
    expect(within(plotly).getByText("Runtime (s)")).toBeInTheDocument();
    expect(within(plotly).getByText("Delta Files")).toBeInTheDocument();

    expect(container.querySelector("canvas")).toBeNull();
    expect(container.querySelector("foreignObject")).toBeNull();
    expect(
      screen.queryByTestId("rich-visual-developer-spec"),
    ).not.toBeInTheDocument();

    // Developer lens exposes read-only JSON spec preview
    rerender(
      <RichVisualView
        artifact={GOLDEN_PLOTLY_ARTIFACT}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="developer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );
    expect(screen.getByTestId("rich-visual-developer-spec")).toBeInTheDocument();
  });

  it("renders scatter and pie plotly_json traces and guards zero-span/NaN coordinates and bad hex colors", () => {
    const scatterAndPie: RichVisualArtifact = {
      artifact_type: "rich_visual",
      renderer: "plotly_json",
      caption: "Scatter zero-span and Pie breakdown",
      spec: {
        data: [
          {
            type: "scatter",
            name: "Latency Trend",
            mode: "lines+markers",
            x: [1, 1, 1],
            y: [5, 5, Number.NaN],
            marker: { color: "url(javascript:alert(1))" },
          },
          {
            type: "pie",
            name: "File Pruning Share",
            labels: ["Skipped", "Scanned"],
            values: [50, 20],
            hole: 0.4,
            marker: { color: ["#10B981", "expression(evil)"] },
          },
        ],
        layout: { title: { text: "Scatter + Pie Telemetry" } },
      },
    };

    const { container } = render(
      <RichVisualView
        artifact={scatterAndPie}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    const plotly = screen.getByTestId("rich-visual-plotly");
    expect(within(plotly).getByText("Scatter + Pie Telemetry")).toBeInTheDocument();
    const svgs = plotly.querySelectorAll("svg");
    expect(svgs).toHaveLength(2);
    for (const svg of svgs) {
      expect(svg.innerHTML).not.toContain("NaN");
      expect(svg.innerHTML).not.toContain("Infinity");
      expect(svg.innerHTML).not.toContain("javascript:");
      expect(svg.innerHTML).not.toContain("expression(");
    }
    expect(container.querySelector("script")).toBeNull();
  });

  it("renders structured fallback table for unsupported plotly_json trace types", () => {
    const unsupported: RichVisualArtifact = {
      artifact_type: "rich_visual",
      renderer: "plotly_json",
      caption: "3D surface unsupported in 2D clinical renderer",
      spec: {
        data: [{ type: "surface", name: "3D Surface", x: [1, 2], y: [3, 4] }],
      },
    };

    render(
      <RichVisualView
        artifact={unsupported}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    const fallback = screen.getByTestId("rich-visual-plotly-fallback");
    expect(fallback).toBeInTheDocument();
    expect(within(fallback).getByText("surface")).toBeInTheDocument();
    expect(within(fallback).getByText("3D Surface")).toBeInTheDocument();
  });

  it("renders geojson_map with interactive feature inspector, zero-span guard, and escaped HTML properties", () => {
    const geoArtifact: RichVisualArtifact = {
      artifact_type: "rich_visual",
      renderer: "geojson_map",
      caption: "Synthetic Regional Care Network Coverage",
      spec: {
        type: "FeatureCollection",
        features: [
          {
            type: "Feature",
            id: "region-ne",
            properties: {
              name: "Northeast Cohort",
              cohorts: 480,
              note: "<script>alert(1)</script>",
              color: "#22D3EE",
            },
            geometry: {
              type: "Polygon",
              coordinates: [
                [
                  [-74.0, 40.7],
                  [-71.0, 40.7],
                  [-71.0, 42.4],
                  [-74.0, 42.4],
                  [-74.0, 40.7],
                ],
              ],
            },
          },
          {
            type: "Feature",
            id: "hub-bos",
            properties: {
              name: "Boston Hub",
              status: "verified",
              color: "#10B981",
            },
            geometry: {
              type: "Point",
              coordinates: [-71.06, 42.36],
            },
          },
          {
            type: "Feature",
            id: "bad-point",
            properties: { name: "Corrupt" },
            geometry: {
              type: "Point",
              coordinates: [Number.NaN, Number.POSITIVE_INFINITY],
            },
          },
        ],
      },
    };

    const { container, rerender } = render(
      <RichVisualView
        artifact={geoArtifact}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    const geoRoot = screen.getByTestId("rich-visual-geojson");
    const svg = geoRoot.querySelector("svg");
    expect(svg).not.toBeNull();
    expect(svg?.innerHTML).not.toContain("NaN");
    expect(svg?.innerHTML).not.toContain("Infinity");
    expect(container.querySelector("script")).toBeNull();

    // Default inspector displays first feature with escaped text
    const inspector = screen.getByTestId("geojson-feature-inspector");
    expect(inspector).toHaveTextContent("region-ne");
    expect(inspector).toHaveTextContent("<script>alert(1)</script>");

    // Clicking second feature switches inspector
    const hubGroup = geoRoot.querySelector('[data-feature-id="hub-bos"]');
    expect(hubGroup).not.toBeNull();
    fireEvent.click(hubGroup!);
    expect(screen.getByTestId("geojson-feature-inspector")).toHaveTextContent(
      "Boston Hub",
    );

    // Zero-span single-point FeatureCollection produces finite SVG attributes
    rerender(
      <RichVisualView
        artifact={{
          ...geoArtifact,
          spec: {
            type: "Feature",
            id: "single-pt",
            properties: { region: "single" },
            geometry: { type: "Point", coordinates: [-73.98, 40.75] },
          },
        }}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );
    const singleSvg = screen.getByTestId("rich-visual-geojson").querySelector("svg");
    expect(singleSvg?.innerHTML).not.toContain("NaN");
  });

  it("renders markdown_table with <10 (Suppressed) pills and blocks XSS, unsafe schemes, basic-auth URLs, and banned legacy ports", () => {
    const basicAuthUrl = [
      "https",
      "://",
      "analyst",
      ":",
      "secret123",
      "@example.com/private",
    ].join("");
    const jsScheme = ["java", "script:alert(1)"].join("");
    const dataScheme = ["data", ":text/html,<script>alert(1)</script>"].join("");
    const vbScheme = ["vb", "script:msgbox(1)"].join("");
    const protoRelative = "//evil.example/path";
    const bannedPortUrl = ["http://127.0.0.1", ":", "5000", "/legacy"].join("");
    const bannedPort8080 = ["http://127.0.0.1", ":", "8080", "/legacy"].join("");
    const safeUrl = "https://docs.databricks.com/en/delta/data-skipping.html";

    const mdSpec = [
      "| Cohort | Patients | Notes | Link |",
      "| :--- | ---: | :--- | :--- |",
      `| \`omop-hot-01\` | 48,210 | **Verified** <img src=x onerror=alert(1)> | [Delta Docs](${safeUrl}) |`,
      `| \`omop-rare-99\` | <10 (Suppressed) | [JS Bad](${jsScheme}) [Data Bad](${dataScheme}) | [VB Bad](${vbScheme}) |`,
      `| \`omop-sec-03\` | 105 | [Proto Rel](${protoRelative}) [Creds](${basicAuthUrl}) | [Port5k](${bannedPortUrl}) [Port8k](${bannedPort8080}) |`,
    ].join("\n");

    const mdArtifact: RichVisualArtifact = {
      artifact_type: "rich_visual",
      renderer: "markdown_table",
      caption: "Sanitized Cohort Rollup Table",
      spec: mdSpec,
    };

    const { container } = render(
      <RichVisualView
        artifact={mdArtifact}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    const mdRoot = screen.getByTestId("rich-visual-markdown-table");
    expect(mdRoot.querySelector("table")).not.toBeNull();

    // Zero injected HTML elements
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("iframe")).toBeNull();
    expect(mdRoot).toHaveTextContent("<img src=x onerror=alert(1)>");

    // Amber <10 (Suppressed) pill detected
    const supBadge = within(mdRoot).getByTestId("suppressed-cell-badge");
    expect(supBadge).toHaveTextContent("<10 (Suppressed)");
    expect(supBadge.className).toContain("#F59E0B");

    // Exactly ONE safe anchor rendered
    const anchors = mdRoot.querySelectorAll("a");
    expect(anchors).toHaveLength(1);
    expect(anchors[0]).toHaveAttribute("href", safeUrl);
    expect(anchors[0]).toHaveAttribute("target", "_blank");
    expect(anchors[0]).toHaveAttribute("rel", "noopener noreferrer");

    // All 7 disallowed links degraded to inert text spans
    const blockedLinks = mdRoot.querySelectorAll(
      '[data-sanitized-link="blocked"]',
    );
    expect(blockedLinks).toHaveLength(7);
  });

  it("falls back to escaped <pre> for non-tabular markdown_table specs", () => {
    const plainMd: RichVisualArtifact = {
      artifact_type: "rich_visual",
      renderer: "markdown_table",
      caption: "Plain summary fallback",
      spec: "No pipe table here\n<script>alert(1)</script>",
    };

    const { container } = render(
      <RichVisualView
        artifact={plainMd}
        envelope={BASE_ENVELOPE}
        metadata={BASE_METADATA}
        lens="customer"
        activeLineageKey={null}
        activeLineageValue={null}
      />,
    );

    const mdRoot = screen.getByTestId("rich-visual-markdown-table");
    expect(mdRoot.querySelector("pre")).not.toBeNull();
    expect(container.querySelector("script")).toBeNull();
    expect(mdRoot).toHaveTextContent("<script>alert(1)</script>");
  });
});
