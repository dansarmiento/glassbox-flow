import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import type { TopologySpec } from "../../../contracts/generated";
import { isTopologyDeclaredPayload } from "../../../store/eventGuards";
import { parseNdjsonTrace } from "../../../store/replayAdapter";
import { computeElkLayout, NODE_HEIGHT, NODE_WIDTH } from "../elkLayout";

function extractTopologyFromFixture(filename: string): TopologySpec {
  const fixturePath = path.resolve(process.cwd(), "..", "fixtures", filename);
  const events = parseNdjsonTrace(readFileSync(fixturePath, "utf-8"));
  for (const event of events) {
    if (event.type === "CUSTOM" && isTopologyDeclaredPayload(event.value)) {
      return event.value.topology;
    }
  }
  throw new Error(`No topology declared in fixture ${filename}`);
}

function assertNoOverlaps(
  positions: Readonly<Record<string, { x: number; y: number; width: number; height: number }>>,
): void {
  const entries = Object.entries(positions);
  for (let i = 0; i < entries.length; i += 1) {
    for (let j = i + 1; j < entries.length; j += 1) {
      const a = entries[i]?.[1];
      const b = entries[j]?.[1];
      if (!a || !b) {
        continue;
      }
      const overlapsX = a.x < b.x + b.width && a.x + a.width > b.x;
      const overlapsY = a.y < b.y + b.height && a.y + a.height > b.y;
      expect(overlapsX && overlapsY).toBe(false);
    }
  }
}

describe("computeElkLayout", () => {
  it("lays out prior_auth_golden cleanly left-to-right while excluding cyclic self-loop e-eval-retry", async () => {
    const topology = extractTopologyFromFixture("prior_auth_golden.gbx.ndjson");
    const result = await computeElkLayout(topology);

    expect(NODE_WIDTH).toBe(210);
    expect(NODE_HEIGHT).toBe(84);
    expect(result.hasCyclicEdges).toBe(true);
    expect(result.excludedCyclicEdgeIds).toEqual(["e-eval-retry"]);
    expect(result.forwardEdgeIds).toHaveLength(6);
    expect(Object.keys(result.positions)).toHaveLength(7);

    // Stage 0 origin_synthea is pinned FIRST (strictly leftmost).
    const originPos = result.positions.origin_synthea!;
    for (const [nodeId, pos] of Object.entries(result.positions)) {
      expect(pos.width).toBe(210);
      expect(pos.height).toBe(84);
      if (nodeId !== "origin_synthea") {
        expect(originPos.x).toBeLessThan(pos.x);
      }
    }

    // Strict monotonic horizontal ordering along the 7-stage pipeline.
    const orderedIds = [
      "origin_synthea",
      "silver_phi_scrub",
      "fastmcp_policy_lookup",
      "langgraph_policy_eval",
      "autonomous_denial_guard",
      "hitl_escalation_gate",
      "sink_review_queue",
    ];
    for (let i = 0; i < orderedIds.length - 1; i += 1) {
      const left = result.positions[orderedIds[i]!]!;
      const right = result.positions[orderedIds[i + 1]!]!;
      expect(left.x + left.width).toBeLessThan(right.x);
    }

    assertNoOverlaps(result.positions);
  });

  it("lays out lakehouse_golden deterministically with zero overlaps and Stage 0 leftmost", async () => {
    const topology = extractTopologyFromFixture("lakehouse_golden.gbx.ndjson");
    const first = await computeElkLayout(topology);
    const second = await computeElkLayout(topology);

    expect(first.hasCyclicEdges).toBe(false);
    expect(first.forwardEdgeIds).toHaveLength(5);
    expect(first.positions).toEqual(second.positions);

    const originPos = first.positions.origin_zipfian!;
    const sinkPos = first.positions.gold_omop_serving!;
    expect(originPos.x).toBeLessThan(sinkPos.x);
    assertNoOverlaps(first.positions);
  });

  it("handles multi-node cyclic back-edges without ELK cycle failures", async () => {
    const cyclicTopology: TopologySpec = {
      topology_id: "topo-cyclic-backedge-test",
      pipeline_mode: "agentic",
      declares_synthetic_origin: true,
      nodes: [
        { node_id: "n0", label: "Stage 0", kind: "source", stage: "origin" },
        { node_id: "n1", label: "Planner", kind: "agent", stage: "agent" },
        { node_id: "n2", label: "Verifier", kind: "guardrail", stage: "guardrail" },
      ],
      edges: [
        { edge_id: "e0", source: "n0", target: "n1", is_cyclic: false },
        { edge_id: "e1", source: "n1", target: "n2", is_cyclic: false },
        { edge_id: "e-back", source: "n2", target: "n1", is_cyclic: true, label: "Revise" },
      ],
    };

    const result = await computeElkLayout(cyclicTopology);
    expect(result.hasCyclicEdges).toBe(true);
    expect(result.excludedCyclicEdgeIds).toEqual(["e-back"]);
    expect(result.forwardEdgeIds).toEqual(["e0", "e1"]);
    expect(result.positions.n0!.x).toBeLessThan(result.positions.n1!.x);
    expect(result.positions.n1!.x).toBeLessThan(result.positions.n2!.x);
    assertNoOverlaps(result.positions);
  });
});
