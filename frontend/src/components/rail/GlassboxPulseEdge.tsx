import {
  BaseEdge,
  EdgeLabelRenderer,
  getSmoothStepPath,
  type Edge,
  type EdgeProps,
} from "@xyflow/react";
import { memo, type ReactElement } from "react";

export interface GlassboxEdgeData extends Record<string, unknown> {
  readonly edgeId: string;
  readonly label: string | null;
  readonly isCyclic: boolean;
  readonly isSelfLoop: boolean;
  readonly isPulsing: boolean;
  readonly isSettled: boolean;
  readonly traversedCount: number;
  readonly lastIteration: number | null;
  readonly conditionLabel: string | null;
}

export type GlassboxFlowEdge = Edge<GlassboxEdgeData, "glassboxPulse">;

function GlassboxPulseEdgeComponent({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  data,
}: EdgeProps<GlassboxFlowEdge>): ReactElement {
  const isCyclic = Boolean(data?.isCyclic);
  const isSelfLoop = Boolean(data?.isSelfLoop);
  const isPulsing = Boolean(data?.isPulsing);
  const isSettled = Boolean(data?.isSettled);
  const label = data?.label ?? null;
  const lastIteration = data?.lastIteration ?? null;

  let edgePath: string;
  let badgeX: number;
  let badgeY: number;

  if (isSelfLoop) {
    // Smooth bottom-routed cubic Bezier dropping cleanly beneath the node.
    edgePath = `M ${sourceX},${sourceY} C ${sourceX + 26},${sourceY + 52} ${targetX - 26},${targetY + 52} ${targetX},${targetY}`;
    badgeX = (sourceX + targetX) / 2;
    badgeY = Math.max(sourceY, targetY) + 46;
  } else if (isCyclic) {
    // Multi-node cyclic back-edge routed underneath the rail.
    const loopY = Math.max(sourceY, targetY) + 46;
    edgePath = `M ${sourceX},${sourceY} C ${sourceX},${loopY} ${targetX},${loopY} ${targetX},${targetY}`;
    badgeX = (sourceX + targetX) / 2;
    badgeY = loopY + 4;
  } else {
    const [smoothPath, labelX, labelY] = getSmoothStepPath({
      sourceX,
      sourceY,
      sourcePosition,
      targetX,
      targetY,
      targetPosition,
      borderRadius: 8,
    });
    edgePath = smoothPath;
    badgeX = labelX;
    badgeY = labelY - 12;
  }

  let strokeColor = "#243047";
  let strokeWidth = 1.5;
  let strokeOpacity = 1;

  if (isCyclic) {
    strokeColor = "#F59E0B";
    strokeWidth = isPulsing || isSettled ? 2 : 1.5;
    strokeOpacity = isPulsing || isSettled ? 1 : 0.45;
  } else if (isPulsing) {
    strokeColor = "#22D3EE";
    strokeWidth = 2.25;
  } else if (isSettled) {
    strokeColor = "#10B981";
    strokeWidth = 1.75;
    strokeOpacity = 0.85;
  }

  const hasCyclicTraversal = lastIteration !== null || isPulsing || isSettled;
  const pulseFill = isCyclic ? "#F59E0B" : "#22D3EE";
  const cyclicBadgeText = hasCyclicTraversal
    ? `iter ${lastIteration ?? 2} · ${label ?? "retry"}`
    : (label ?? "cyclic retry");

  return (
    <g
      data-testid={`rail-edge-${id}`}
      data-cyclic={isCyclic ? "true" : "false"}
      data-pulsing={isPulsing ? "true" : "false"}
      data-settled={isSettled ? "true" : "false"}
    >
      <BaseEdge
        id={id}
        path={edgePath}
        style={{
          stroke: strokeColor,
          strokeWidth,
          strokeOpacity,
          fill: "none",
        }}
      />

      {isPulsing && (
        <>
          <circle r={7} fill={pulseFill} fillOpacity={0.22}>
            <animateMotion dur="1.6s" repeatCount="indefinite" path={edgePath} />
          </circle>
          <circle r={4} fill={pulseFill} data-testid={`edge-pulse-${id}`}>
            <animateMotion dur="1.6s" repeatCount="indefinite" path={edgePath} />
          </circle>
        </>
      )}

      {isCyclic && (
        <EdgeLabelRenderer>
          <div
            data-testid={`cyclic-badge-${id}`}
            style={{
              position: "absolute",
              transform: `translate(-50%, -50%) translate(${badgeX}px, ${badgeY}px)`,
              pointerEvents: "none",
            }}
            className={`nodrag nopan rounded-full border px-2 py-0.5 font-mono-tabular text-[10px] leading-none whitespace-nowrap ${
              hasCyclicTraversal
                ? "bg-[#1A2234] border-[#F59E0B] text-[#F59E0B]"
                : "bg-[#111827] border-[#243047] text-slate-400"
            }`}
          >
            {cyclicBadgeText}
          </div>
        </EdgeLabelRenderer>
      )}
    </g>
  );
}

export const GlassboxPulseEdge = memo(GlassboxPulseEdgeComponent);
