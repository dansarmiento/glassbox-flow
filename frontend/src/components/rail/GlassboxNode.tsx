import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import {
  Cpu,
  Database,
  HardDriveDownload,
  ShieldCheck,
  SlidersHorizontal,
  UserCheck,
} from "lucide-react";
import { memo, type MouseEvent, type ReactElement } from "react";
import type { NodeKind, StageType } from "../../contracts/generated";
import type { NodeExecutionStatus } from "../../store/replayAdapter";
import { NODE_HEIGHT, NODE_WIDTH } from "./elkLayout";

export interface GlassboxNodeData extends Record<string, unknown> {
  readonly nodeId: string;
  readonly label: string;
  readonly kind: NodeKind;
  readonly stage: StageType;
  readonly status: NodeExecutionStatus;
  readonly isActive: boolean;
  readonly iterations: readonly number[];
  readonly activeIteration: number;
  readonly artifactCount: number;
  readonly latencyMs: number | null;
  readonly onSelectNode: (nodeId: string) => void;
  readonly onSelectIteration: (nodeId: string, iteration: number) => void;
}

export type GlassboxFlowNode = Node<GlassboxNodeData, "glassboxNode">;

function renderKindIcon(kind: NodeKind): ReactElement {
  const iconClass = "w-3.5 h-3.5 shrink-0";
  switch (kind) {
    case "source":
      return <Database className={iconClass} />;
    case "transform":
      return <SlidersHorizontal className={iconClass} />;
    case "agent":
      return <Cpu className={iconClass} />;
    case "guardrail":
      return <ShieldCheck className={iconClass} />;
    case "hitl":
      return <UserCheck className={iconClass} />;
    case "sink":
      return <HardDriveDownload className={iconClass} />;
  }
}

function getStatusColors(status: NodeExecutionStatus, isActive: boolean): {
  border: string;
  dot: string;
  badgeText: string;
  badgeLabel: string;
} {
  if (isActive) {
    const activeDot =
      status === "escalated" || status === "retrying" || status === "warn"
        ? "bg-[#F59E0B]"
        : status === "blocked"
          ? "bg-[#EF4444]"
          : status === "passed" || status === "settled"
            ? "bg-[#10B981]"
            : "bg-[#22D3EE]";
    return {
      border: "border-[#22D3EE] shadow-[0_0_0_1px_#22D3EE,0_0_14px_rgba(34,211,238,0.22)]",
      dot: activeDot,
      badgeText: "text-[#22D3EE]",
      badgeLabel: status === "retrying" ? "RETRY" : status.toUpperCase(),
    };
  }

  switch (status) {
    case "passed":
      return {
        border: "border-[#10B981]/60 hover:border-[#10B981]",
        dot: "bg-[#10B981]",
        badgeText: "text-[#10B981]",
        badgeLabel: "PASS",
      };
    case "settled":
      return {
        border: "border-[#10B981]/75 hover:border-[#10B981]",
        dot: "bg-[#10B981]",
        badgeText: "text-[#10B981]",
        badgeLabel: "SETTLED",
      };
    case "warn":
      return {
        border: "border-[#F59E0B]/70 hover:border-[#F59E0B]",
        dot: "bg-[#F59E0B]",
        badgeText: "text-[#F59E0B]",
        badgeLabel: "WARN",
      };
    case "escalated":
      return {
        border: "border-[#F59E0B]/85 hover:border-[#F59E0B]",
        dot: "bg-[#F59E0B]",
        badgeText: "text-[#F59E0B]",
        badgeLabel: "HITL",
      };
    case "retrying":
      return {
        border: "border-[#F59E0B]/80 hover:border-[#F59E0B]",
        dot: "bg-[#F59E0B]",
        badgeText: "text-[#F59E0B]",
        badgeLabel: "RETRY",
      };
    case "blocked":
      return {
        border: "border-[#EF4444]/85 hover:border-[#EF4444]",
        dot: "bg-[#EF4444]",
        badgeText: "text-[#EF4444]",
        badgeLabel: "BLOCK",
      };
    case "active":
      return {
        border: "border-[#22D3EE]/70 hover:border-[#22D3EE]",
        dot: "bg-[#22D3EE]",
        badgeText: "text-[#22D3EE]",
        badgeLabel: "ACTIVE",
      };
    case "pending":
      return {
        border: "border-[#243047] hover:border-slate-500",
        dot: "bg-slate-600",
        badgeText: "text-slate-400",
        badgeLabel: "PENDING",
      };
  }
}

const HANDLE_STYLE_BASE = {
  width: 6,
  height: 6,
  background: "#243047",
  border: "1px solid #090D14",
  opacity: 0,
  pointerEvents: "none" as const,
};

function GlassboxNodeComponent({ data }: NodeProps<GlassboxFlowNode>): ReactElement {
  const {
    nodeId,
    label,
    kind,
    stage,
    status,
    isActive,
    iterations,
    activeIteration,
    artifactCount,
    latencyMs,
    onSelectNode,
    onSelectIteration,
  } = data;

  const colors = getStatusColors(status, isActive);
  const totalIterations = iterations.length;

  const handleCardClick = (): void => {
    onSelectNode(nodeId);
  };

  const handleIterClick = (event: MouseEvent<HTMLButtonElement>, iteration: number): void => {
    event.stopPropagation();
    onSelectIteration(nodeId, iteration);
  };

  return (
    <div
      data-testid={`rail-node-${nodeId}`}
      data-node-status={status}
      data-node-active={isActive ? "true" : "false"}
      role="button"
      tabIndex={0}
      onClick={handleCardClick}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onSelectNode(nodeId);
        }
      }}
      style={{ width: NODE_WIDTH, height: NODE_HEIGHT }}
      className={`relative flex flex-col justify-between rounded-lg border px-2.5 py-2 text-left transition-colors cursor-pointer select-none ${
        isActive ? "bg-[#1A2234]" : "bg-[#111827]"
      } ${colors.border}`}
    >
      <Handle id="left-in" type="target" position={Position.Left} style={HANDLE_STYLE_BASE} />
      <Handle id="right-out" type="source" position={Position.Right} style={HANDLE_STYLE_BASE} />
      <Handle
        id="cyclic-out"
        type="source"
        position={Position.Bottom}
        style={{ ...HANDLE_STYLE_BASE, left: "68%" }}
      />
      <Handle
        id="cyclic-in"
        type="target"
        position={Position.Bottom}
        style={{ ...HANDLE_STYLE_BASE, left: "32%" }}
      />

      {/* Top metadata row */}
      <div className="flex items-center justify-between gap-1.5 min-w-0">
        <div className={`flex items-center gap-1 min-w-0 ${colors.badgeText}`}>
          {renderKindIcon(kind)}
          <span className="font-mono text-[10px] uppercase tracking-wider truncate">
            {stage}
          </span>
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <span className={`w-1.5 h-1.5 rounded-full ${colors.dot}`} />
          <span className={`font-mono text-[9px] font-semibold tracking-wider ${colors.badgeText}`}>
            {colors.badgeLabel}
          </span>
        </div>
      </div>

      {/* Node title */}
      <div
        className="text-[11px] font-medium leading-tight text-slate-100 line-clamp-2 overflow-hidden"
        title={label}
      >
        {label}
      </div>

      {/* Bottom row: iteration pills or compact telemetry */}
      <div className="flex items-center justify-between gap-1 min-h-[16px]">
        {totalIterations > 1 ? (
          <div className="flex items-center gap-1">
            {iterations.map((iter) => {
              const isSelectedIter = isActive && activeIteration === iter;
              return (
                <button
                  key={iter}
                  type="button"
                  data-testid={`node-iter-${nodeId}-${iter}`}
                  aria-pressed={isSelectedIter}
                  onClick={(e) => handleIterClick(e, iter)}
                  className={`nodrag nopan font-mono-tabular text-[9px] px-1.5 py-0.5 rounded border leading-none cursor-pointer transition-colors ${
                    isSelectedIter
                      ? "bg-[#F59E0B]/20 border-[#F59E0B] text-[#F59E0B] font-semibold"
                      : "bg-[#090D14] border-[#243047] text-slate-300 hover:border-[#F59E0B]/70 hover:text-[#F59E0B]"
                  }`}
                >
                  Run {iter}/{totalIterations}
                </button>
              );
            })}
          </div>
        ) : (
          <span className="font-mono text-[9px] text-slate-400 truncate">
            {artifactCount > 0 ? `${artifactCount} artifact${artifactCount > 1 ? "s" : ""}` : kind}
          </span>
        )}

        {latencyMs !== null && (
          <span className="font-mono-tabular text-[9px] text-slate-400 shrink-0">
            {latencyMs.toFixed(1)}ms
          </span>
        )}
      </div>
    </div>
  );
}

export const GlassboxNode = memo(GlassboxNodeComponent);
