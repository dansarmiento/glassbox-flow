import ELK, { type ElkExtendedEdge, type ElkNode } from "elkjs/lib/elk.bundled.js";
import type { TopologySpec } from "../../contracts/generated";

export const NODE_WIDTH = 210;
export const NODE_HEIGHT = 84;

export interface ElkNodePosition {
  readonly x: number;
  readonly y: number;
  readonly width: number;
  readonly height: number;
}

export interface ElkLayoutResult {
  readonly positions: Readonly<Record<string, ElkNodePosition>>;
  readonly width: number;
  readonly height: number;
  readonly hasCyclicEdges: boolean;
  readonly forwardEdgeIds: readonly string[];
  readonly excludedCyclicEdgeIds: readonly string[];
}

const elkInstance = new ELK();

export async function computeElkLayout(topology: TopologySpec): Promise<ElkLayoutResult> {
  const nodeIds = new Set(topology.nodes.map((node) => node.node_id));
  const declaredEdges = topology.edges ?? [];

  const forwardEdges: ElkExtendedEdge[] = [];
  const forwardEdgeIds: string[] = [];
  const excludedCyclicEdgeIds: string[] = [];

  for (const edge of declaredEdges) {
    const isCyclic = Boolean(edge.is_cyclic) || edge.source === edge.target;
    if (isCyclic) {
      excludedCyclicEdgeIds.push(edge.edge_id);
      continue;
    }
    if (!nodeIds.has(edge.source) || !nodeIds.has(edge.target)) {
      continue;
    }
    forwardEdgeIds.push(edge.edge_id);
    forwardEdges.push({
      id: edge.edge_id,
      sources: [edge.source],
      targets: [edge.target],
    });
  }

  const children: ElkNode[] = topology.nodes.map((node) => {
    const isStage0 = node.stage === "origin" && node.kind === "source";
    return {
      id: node.node_id,
      width: NODE_WIDTH,
      height: NODE_HEIGHT,
      ...(isStage0
        ? {
            layoutOptions: {
              "elk.layered.layering.layerConstraint": "FIRST",
            },
          }
        : {}),
    };
  });

  const graph: ElkNode = {
    id: topology.topology_id,
    layoutOptions: {
      "elk.algorithm": "layered",
      "elk.direction": "RIGHT",
      "elk.portConstraints": "FIXED_ORDER",
      "elk.spacing.nodeNode": "36",
      "elk.layered.spacing.nodeNodeBetweenLayers": "56",
      "elk.padding": "[top=18,left=20,bottom=64,right=20]",
    },
    children,
    edges: forwardEdges,
  };

  const laidOut = await elkInstance.layout(graph);
  const positions: Record<string, ElkNodePosition> = {};

  for (let i = 0; i < topology.nodes.length; i += 1) {
    const node = topology.nodes[i];
    if (!node) {
      continue;
    }
    const child = laidOut.children?.find((item) => item.id === node.node_id);
    const x = typeof child?.x === "number" && Number.isFinite(child.x) ? child.x : i * (NODE_WIDTH + 56);
    const y = typeof child?.y === "number" && Number.isFinite(child.y) ? child.y : 18;
    positions[node.node_id] = {
      x,
      y,
      width: NODE_WIDTH,
      height: NODE_HEIGHT,
    };
  }

  const width =
    typeof laidOut.width === "number" && Number.isFinite(laidOut.width)
      ? laidOut.width
      : topology.nodes.length * (NODE_WIDTH + 56);
  const height =
    typeof laidOut.height === "number" && Number.isFinite(laidOut.height)
      ? laidOut.height
      : NODE_HEIGHT + 82;

  return {
    positions,
    width,
    height,
    hasCyclicEdges: excludedCyclicEdgeIds.length > 0,
    forwardEdgeIds,
    excludedCyclicEdgeIds,
  };
}
