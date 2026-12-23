import {
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type EdgeTypes,
  type NodeTypes,
} from "@xyflow/react";
import { Lock, Maximize2, Minimize2, Unlock } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactElement } from "react";
import { useGlassboxStore } from "../../store/useGlassboxStore";
import { computeElkLayout, NODE_HEIGHT, NODE_WIDTH, type ElkLayoutResult } from "./elkLayout";
import { GlassboxNode, type GlassboxFlowNode } from "./GlassboxNode";
import { GlassboxPulseEdge, type GlassboxFlowEdge } from "./GlassboxPulseEdge";

const NODE_TYPES: NodeTypes = {
  glassboxNode: GlassboxNode,
};

const EDGE_TYPES: EdgeTypes = {
  glassboxPulse: GlassboxPulseEdge,
};

const FIT_VIEW_OPTIONS = {
  padding: 0.14,
  duration: 0,
  includeHiddenNodes: false,
};

function PipelineRailCanvas(): ReactElement {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const { fitView } = useReactFlow();

  const frames = useGlassboxStore((s) => s.frames);
  const stepIndex = useGlassboxStore((s) => s.stepIndex);
  const reducerState = useGlassboxStore((s) => s.reducerState);
  const lens = useGlassboxStore((s) => s.lens);
  const railExpanded = useGlassboxStore((s) => s.railExpanded);
  const railLocked = useGlassboxStore((s) => s.railLocked);
  const jumpToNode = useGlassboxStore((s) => s.jumpToNode);
  const jumpToNodeIteration = useGlassboxStore((s) => s.jumpToNodeIteration);
  const toggleRailExpanded = useGlassboxStore((s) => s.toggleRailExpanded);
  const toggleRailLocked = useGlassboxStore((s) => s.toggleRailLocked);

  const currentFrame = frames[stepIndex] ?? null;
  const topology = reducerState.topology;
  const effectiveLocked = lens === "customer" ? true : railLocked;

  const [layoutResult, setLayoutResult] = useState<ElkLayoutResult | null>(null);
  const [railReady, setRailReady] = useState(false);

  // Recompute ELK layered coordinates only when topology changes.
  useEffect(() => {
    let cancelled = false;
    if (!topology) {
      setLayoutResult(null);
      setRailReady(false);
      return;
    }

    setRailReady(false);
    void computeElkLayout(topology).then((result) => {
      if (!cancelled) {
        setLayoutResult(result);
      }
    });

    return () => {
      cancelled = true;
    };
  }, [topology]);

  const nodes: GlassboxFlowNode[] = useMemo(() => {
    if (!topology || !layoutResult) {
      return [];
    }

    return topology.nodes.map((nodeSpec) => {
      const pos = layoutResult.positions[nodeSpec.node_id] ?? { x: 0, y: 18 };
      const frameSnap = currentFrame?.nodes[nodeSpec.node_id];
      const fullSnap = reducerState.nodes[nodeSpec.node_id];
      const isActive = currentFrame?.activeNodeId === nodeSpec.node_id;

      // Preserve all known iterations on the node so clicking Run 1/2 does not hide Run 2/2.
      const iterations = fullSnap?.iterations ?? frameSnap?.iterations ?? [];
      const activeIteration = isActive
        ? (currentFrame?.activeIteration ?? 1)
        : (frameSnap?.latestIteration ?? 1);

      return {
        id: nodeSpec.node_id,
        type: "glassboxNode",
        position: { x: pos.x, y: pos.y },
        initialWidth: NODE_WIDTH,
        initialHeight: NODE_HEIGHT,
        draggable: !effectiveLocked,
        selectable: true,
        data: {
          nodeId: nodeSpec.node_id,
          label: nodeSpec.label,
          kind: nodeSpec.kind,
          stage: nodeSpec.stage,
          status: frameSnap?.status ?? "pending",
          isActive,
          iterations,
          activeIteration,
          artifactCount: fullSnap?.artifactIds.length ?? 0,
          latencyMs: frameSnap?.latencyMs ?? null,
          onSelectNode: jumpToNode,
          onSelectIteration: jumpToNodeIteration,
        },
      };
    });
  }, [
    topology,
    layoutResult,
    currentFrame,
    reducerState.nodes,
    effectiveLocked,
    jumpToNode,
    jumpToNodeIteration,
  ]);

  const edges: GlassboxFlowEdge[] = useMemo(() => {
    if (!topology || !layoutResult) {
      return [];
    }

    return (topology.edges ?? []).map((edgeSpec) => {
      const edgeSnap = currentFrame?.edges[edgeSpec.edge_id];
      const isSelfLoop = edgeSpec.source === edgeSpec.target;
      const isCyclic = Boolean(edgeSpec.is_cyclic) || isSelfLoop;

      return {
        id: edgeSpec.edge_id,
        source: edgeSpec.source,
        target: edgeSpec.target,
        sourceHandle: isCyclic ? "cyclic-out" : "right-out",
        targetHandle: isCyclic ? "cyclic-in" : "left-in",
        type: "glassboxPulse",
        data: {
          edgeId: edgeSpec.edge_id,
          label: edgeSpec.label ?? null,
          isCyclic,
          isSelfLoop,
          isPulsing: edgeSnap?.isPulsing ?? false,
          isSettled: edgeSnap?.isSettled ?? false,
          traversedCount: edgeSnap?.traversedCount ?? 0,
          lastIteration: edgeSnap?.lastIteration ?? null,
          conditionLabel: edgeSnap?.lastConditionLabel ?? edgeSpec.condition ?? null,
        },
      };
    });
  }, [topology, layoutResult, currentFrame]);

  const runFitView = useCallback(() => {
    if (!layoutResult || nodes.length === 0) {
      return;
    }
    window.requestAnimationFrame(() => {
      void fitView(FIT_VIEW_OPTIONS).finally(() => {
        setRailReady(true);
      });
    });
  }, [fitView, layoutResult, nodes.length]);

  // Fit on layout ready or rail height toggle.
  useEffect(() => {
    if (!layoutResult || nodes.length === 0) {
      return;
    }
    runFitView();
  }, [layoutResult, railExpanded, nodes.length, runFitView]);

  // Re-fit on container resize via ResizeObserver.
  useEffect(() => {
    const el = containerRef.current;
    if (!el || typeof ResizeObserver === "undefined") {
      return;
    }
    const observer = new ResizeObserver(() => {
      runFitView();
    });
    observer.observe(el);
    return () => {
      observer.disconnect();
    };
  }, [runFitView]);

  const heightClass = railExpanded
    ? "h-[40vh] min-h-[240px] max-h-[380px]"
    : "h-[25vh] min-h-[176px] max-h-[236px]";

  return (
    <section
      ref={containerRef}
      aria-label="Pipeline Execution Rail"
      data-testid="pipeline-rail"
      data-rail-expanded={railExpanded ? "true" : "false"}
      data-rail-ready={railReady ? "true" : "false"}
      data-rail-locked={effectiveLocked ? "true" : "false"}
      className={`relative w-full shrink-0 border-b border-[#243047] bg-[#090D14] overflow-hidden ${heightClass}`}
    >
      {/* Top-left topology badge */}
      <div className="pointer-events-none absolute top-2 left-3 z-10 flex items-center gap-2">
        <span className="rounded border border-[#243047] bg-[#111827]/95 px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider text-slate-300">
          {topology ? `${topology.pipeline_mode} rail` : "pipeline rail"}
        </span>
        {topology && (
          <span className="hidden sm:inline font-mono-tabular text-[10px] text-slate-400">
            {topology.nodes.length} nodes · {(topology.edges ?? []).length} edges
          </span>
        )}
      </div>

      {/* Top-right rail controls */}
      <div className="absolute top-2 right-3 z-10 flex items-center gap-1.5">
        {lens === "developer" && (
          <button
            type="button"
            data-testid="rail-lock-toggle"
            onClick={toggleRailLocked}
            title={railLocked ? "Unlock pan/zoom (Developer)" : "Lock viewport (Developer)"}
            className={`inline-flex items-center gap-1 rounded border px-2 py-1 font-mono text-[10px] transition-colors cursor-pointer ${
              railLocked
                ? "border-[#243047] bg-[#111827] text-slate-300 hover:border-[#22D3EE] hover:text-[#22D3EE]"
                : "border-[#F59E0B] bg-[#1A2234] text-[#F59E0B]"
            }`}
          >
            {railLocked ? <Lock className="w-3 h-3" /> : <Unlock className="w-3 h-3" />}
            <span>{railLocked ? "Locked" : "Unlocked"}</span>
          </button>
        )}
        <button
          type="button"
          data-testid="rail-expand-toggle"
          onClick={toggleRailExpanded}
          title={railExpanded ? "Collapse rail height (R)" : "Expand rail height (R)"}
          className="inline-flex items-center gap-1 rounded border border-[#243047] bg-[#111827] px-2 py-1 font-mono text-[10px] text-slate-300 hover:border-[#22D3EE] hover:text-[#22D3EE] transition-colors cursor-pointer"
        >
          {railExpanded ? <Minimize2 className="w-3 h-3" /> : <Maximize2 className="w-3 h-3" />}
          <span>{railExpanded ? "25%" : "40%"}</span>
        </button>
      </div>

      {topology && layoutResult ? (
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={NODE_TYPES}
          edgeTypes={EDGE_TYPES}
          nodesDraggable={!effectiveLocked}
          nodesConnectable={false}
          elementsSelectable={true}
          zoomOnScroll={!effectiveLocked}
          panOnDrag={!effectiveLocked}
          zoomOnPinch={!effectiveLocked}
          zoomOnDoubleClick={false}
          preventScrolling={effectiveLocked}
          minZoom={0.25}
          maxZoom={layoutResult.hasCyclicEdges ? 0.9 : 1.05}
          fitView
          fitViewOptions={FIT_VIEW_OPTIONS}
          onInit={runFitView}
          proOptions={{ hideAttribution: true }}
        />
      ) : (
        <div className="flex h-full w-full items-center justify-center font-mono text-xs text-slate-500">
          Computing deterministic pipeline topology...
        </div>
      )}
    </section>
  );
}

export function PipelineRail(): ReactElement {
  return (
    <ReactFlowProvider>
      <PipelineRailCanvas />
    </ReactFlowProvider>
  );
}
