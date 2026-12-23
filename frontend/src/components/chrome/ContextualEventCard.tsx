import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  GitCompare,
  Network,
  PlayCircle,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  Wrench,
} from "lucide-react";
import type { ReactElement } from "react";
import type { LensMode } from "../artifacts/types";
import type { GuardrailOutcome, TopologyNode } from "../../contracts/generated";
import { getStepName, getToolCallFields, isRecord } from "../../store/eventGuards";
import type { TimelineFrame } from "../../store/replayAdapter";

export interface ContextualEventCardProps {
  readonly frame: TimelineFrame;
  readonly node: TopologyNode | null;
  readonly lens: LensMode;
  readonly onSelectEvidenceRef: (refId: string) => void;
}

function getGuardrailStyles(verdict: GuardrailOutcome): {
  border: string;
  badge: string;
  label: string;
  icon: ReactElement;
} {
  switch (verdict) {
    case "pass":
      return {
        border: "border-[#10B981]/60",
        badge: "bg-[#10B981]/15 text-[#10B981] border-[#10B981]/50",
        label: "PASS",
        icon: <ShieldCheck className="w-4 h-4 text-[#10B981]" />,
      };
    case "warn":
      return {
        border: "border-[#F59E0B]/60",
        badge: "bg-[#F59E0B]/15 text-[#F59E0B] border-[#F59E0B]/50",
        label: "WARN",
        icon: <AlertTriangle className="w-4 h-4 text-[#F59E0B]" />,
      };
    case "escalate":
      return {
        border: "border-[#F59E0B]/80",
        badge: "bg-[#F59E0B]/15 text-[#F59E0B] border-[#F59E0B]/60",
        label: "ESCALATE HUMAN",
        icon: <ShieldAlert className="w-4 h-4 text-[#F59E0B]" />,
      };
    case "block":
      return {
        border: "border-[#EF4444]/80",
        badge: "bg-[#EF4444]/15 text-[#EF4444] border-[#EF4444]/60",
        label: "BLOCKED",
        icon: <ShieldAlert className="w-4 h-4 text-[#EF4444]" />,
      };
  }
}

function formatJsonPreview(raw: string): string {
  try {
    return JSON.stringify(JSON.parse(raw), null, 2);
  } catch {
    return raw;
  }
}

export function ContextualEventCard({
  frame,
  node,
  lens,
  onSelectEvidenceRef,
}: ContextualEventCardProps): ReactElement {
  const {
    event,
    eventType,
    customEventName,
    guardrailEvent,
    edgeEvent,
    stateDeltaOps,
    runResult,
    metadata,
  } = frame;

  const toolCall = getToolCallFields(event);
  const stepName = getStepName(event);

  return (
    <div
      data-testid="contextual-event-card"
      data-event-type={customEventName ?? eventType}
      className="rounded-lg border border-[#243047] bg-[#111827] overflow-hidden"
    >
      {/* Card Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#243047] bg-[#1A2234] px-4 py-2.5">
        <div className="flex items-center gap-2 min-w-0">
          <span className="rounded border border-[#22D3EE]/40 bg-[#22D3EE]/10 px-2 py-0.5 font-mono text-[10px] font-semibold text-[#22D3EE]">
            {customEventName ?? eventType}
          </span>
          <span className="text-xs font-medium text-slate-100 truncate">
            {frame.summaryLabel}
          </span>
        </div>

        <div className="flex items-center gap-2 font-mono-tabular text-[11px] text-slate-400">
          <span>Step {frame.frameIndex + 1}</span>
          <span>·</span>
          <span>iter {frame.activeIteration}</span>
          <span>·</span>
          <span>{metadata.emitted_at}</span>
        </div>
      </div>

      {/* Card Body */}
      <div className="p-4 space-y-4">
        {/* Guardrail Evaluated */}
        {guardrailEvent && (
          <div className={`rounded-lg border p-4 bg-[#090D14] space-y-3 ${getGuardrailStyles(guardrailEvent.verdict).border}`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                {getGuardrailStyles(guardrailEvent.verdict).icon}
                <h3 className="text-sm font-semibold text-slate-100">
                  {guardrailEvent.gate_name}
                </h3>
              </div>
              <div className="flex items-center gap-2">
                <span className="rounded border border-[#243047] bg-[#1A2234] px-2 py-0.5 font-mono text-[10px] text-slate-300">
                  {guardrailEvent.rule_category}
                </span>
                <span
                  className={`rounded border px-2 py-0.5 font-mono text-[10px] font-semibold ${getGuardrailStyles(guardrailEvent.verdict).badge}`}
                >
                  {getGuardrailStyles(guardrailEvent.verdict).label}
                </span>
              </div>
            </div>

            <p className="text-sm text-slate-200 leading-relaxed">
              {guardrailEvent.business_message}
            </p>

            {lens === "developer" && (
              <div className="rounded border border-[#243047] bg-[#111827] px-3 py-2 font-mono text-xs text-slate-300">
                <div className="text-[10px] uppercase tracking-wider text-slate-500 mb-1">
                  Technical Detail ({guardrailEvent.gate_id})
                </div>
                {guardrailEvent.technical_detail}
              </div>
            )}

            {guardrailEvent.evidence_refs && guardrailEvent.evidence_refs.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 pt-1">
                <span className="text-[11px] font-medium text-slate-400 mr-1">
                  Evidence Refs:
                </span>
                {guardrailEvent.evidence_refs.map((refId) => (
                  <button
                    key={refId}
                    type="button"
                    data-testid={`event-evidence-ref-${refId}`}
                    onClick={() => onSelectEvidenceRef(refId)}
                    className="rounded border border-[#22D3EE]/40 bg-[#1A2234] px-2 py-0.5 font-mono text-[11px] text-[#22D3EE] hover:border-[#22D3EE] hover:bg-[#22D3EE]/10 transition-colors cursor-pointer"
                  >
                    {refId}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Edge Traversed */}
        {edgeEvent && (
          <div className="rounded-lg border border-[#243047] bg-[#090D14] p-4 space-y-3">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              {edgeEvent.source_node_id === edgeEvent.target_node_id ? (
                <RefreshCw className="w-4 h-4 text-[#F59E0B]" />
              ) : (
                <ArrowRight className="w-4 h-4 text-[#22D3EE]" />
              )}
              <span className="font-mono text-xs text-slate-200">{edgeEvent.source_node_id}</span>
              <span className="text-slate-500">→</span>
              <span className="font-mono text-xs text-[#22D3EE]">{edgeEvent.target_node_id}</span>
              {edgeEvent.source_node_id === edgeEvent.target_node_id && (
                <span className="rounded-full border border-[#F59E0B]/60 bg-[#F59E0B]/15 px-2 py-0.5 font-mono-tabular text-[10px] text-[#F59E0B]">
                  Cyclic Retry · iter {edgeEvent.iteration}
                </span>
              )}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <div className="rounded border border-[#243047] bg-[#111827] px-3 py-2">
                <div className="text-[10px] uppercase text-slate-400">Edge ID</div>
                <div className="font-mono text-xs text-slate-100 mt-0.5">{edgeEvent.edge_id}</div>
              </div>
              <div className="rounded border border-[#243047] bg-[#111827] px-3 py-2">
                <div className="text-[10px] uppercase text-slate-400">Condition</div>
                <div className="font-mono text-xs text-slate-100 mt-0.5">
                  {edgeEvent.condition_label ?? "unconditional"}
                </div>
              </div>
              <div className="rounded border border-[#243047] bg-[#111827] px-3 py-2">
                <div className="text-[10px] uppercase text-slate-400">Hop Latency</div>
                <div className="font-mono-tabular text-xs text-[#22D3EE] mt-0.5">
                  {typeof edgeEvent.latency_ms === "number"
                    ? `${edgeEvent.latency_ms.toFixed(1)} ms`
                    : "—"}
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Tool Call Events */}
        {toolCall && (
          <div className="rounded-lg border border-[#243047] bg-[#090D14] p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Wrench className="w-4 h-4 text-[#22D3EE]" />
                <span className="font-mono text-xs font-semibold text-slate-100">
                  {toolCall.toolCallName ?? toolCall.toolCallId ?? "Tool Invocation"}
                </span>
              </div>
              {toolCall.toolCallId && (
                <span className="rounded border border-[#243047] bg-[#1A2234] px-2 py-0.5 font-mono text-[10px] text-slate-300">
                  {toolCall.toolCallId}
                </span>
              )}
            </div>

            {toolCall.delta && (
              <div>
                <div className="text-[10px] uppercase tracking-wider text-slate-400 mb-1">
                  Tool Call Arguments
                </div>
                <pre className="rounded border border-[#243047] bg-[#111827] p-3 font-mono text-xs text-slate-200 overflow-x-auto">
                  {formatJsonPreview(toolCall.delta)}
                </pre>
              </div>
            )}

            {toolCall.content && (
              <div>
                <div className="text-[10px] uppercase tracking-wider text-slate-400 mb-1">
                  Tool Result Payload
                </div>
                <pre className="rounded border border-[#243047] bg-[#111827] p-3 font-mono text-xs text-[#10B981] overflow-x-auto">
                  {formatJsonPreview(toolCall.content)}
                </pre>
              </div>
            )}
          </div>
        )}

        {/* STATE_DELTA */}
        {stateDeltaOps && stateDeltaOps.length > 0 && (
          <div className="rounded-lg border border-[#243047] bg-[#090D14] p-4 space-y-3">
            <div className="flex items-center gap-2">
              <GitCompare className="w-4 h-4 text-[#22D3EE]" />
              <span className="text-sm font-medium text-slate-100">
                RFC 6902 State Delta ({stateDeltaOps.length} operation
                {stateDeltaOps.length === 1 ? "" : "s"})
              </span>
            </div>

            <div className="overflow-x-auto rounded border border-[#243047]">
              <table className="w-full text-left border-collapse font-mono text-xs">
                <thead>
                  <tr className="bg-[#1A2234] text-slate-400 border-b border-[#243047]">
                    <th className="px-3 py-1.5 font-medium">Op</th>
                    <th className="px-3 py-1.5 font-medium">Path</th>
                    <th className="px-3 py-1.5 font-medium">Value</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#243047] bg-[#111827]">
                  {stateDeltaOps.map((op, index) => (
                    <tr key={`${op.op}-${op.path}-${index}`}>
                      <td className="px-3 py-1.5 text-[#F59E0B]">{op.op}</td>
                      <td className="px-3 py-1.5 text-[#22D3EE]">{op.path}</td>
                      <td className="px-3 py-1.5 text-slate-200">
                        {op.value !== undefined ? JSON.stringify(op.value) : op.from ?? "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* STEP_STARTED / STEP_FINISHED */}
        {(eventType === "STEP_STARTED" || eventType === "STEP_FINISHED") && (
          <div className="rounded-lg border border-[#243047] bg-[#090D14] p-4 space-y-2.5">
            <div className="flex items-center gap-2">
              {eventType === "STEP_FINISHED" ? (
                <CheckCircle2 className="w-4 h-4 text-[#10B981]" />
              ) : (
                <PlayCircle className="w-4 h-4 text-[#22D3EE]" />
              )}
              <span className="text-sm font-medium text-slate-100">
                {node?.label ?? frame.activeNodeId}
              </span>
              {stepName && (
                <span className="rounded border border-[#243047] bg-[#1A2234] px-2 py-0.5 font-mono text-[10px] text-slate-300">
                  {stepName}
                </span>
              )}
            </div>
            {node?.description && (
              <p className="text-xs text-slate-300 leading-relaxed">{node.description}</p>
            )}
            {(metadata.telemetry?.token_usage || typeof metadata.telemetry?.latency_ms === "number") && (
              <div className="flex flex-wrap items-center gap-2 pt-1 font-mono-tabular text-[11px]">
                {typeof metadata.telemetry.latency_ms === "number" && (
                  <span className="rounded border border-[#243047] bg-[#111827] px-2 py-1 text-[#22D3EE]">
                    Latency: {metadata.telemetry.latency_ms.toFixed(1)} ms
                  </span>
                )}
                {metadata.telemetry.token_usage && (
                  <span className="rounded border border-[#243047] bg-[#111827] px-2 py-1 text-slate-200">
                    Tokens: {metadata.telemetry.token_usage.total_tokens} (
                    {metadata.telemetry.token_usage.prompt_tokens} prompt /{" "}
                    {metadata.telemetry.token_usage.completion_tokens} completion)
                  </span>
                )}
              </div>
            )}
          </div>
        )}

        {/* Topology Declared */}
        {customEventName === "glassbox.topology.declared" && frame.topology && (
          <div className="rounded-lg border border-[#243047] bg-[#090D14] p-4 space-y-2">
            <div className="flex items-center gap-2">
              <Network className="w-4 h-4 text-[#22D3EE]" />
              <span className="text-sm font-semibold text-slate-100">
                Declared Topology: {frame.topology.topology_id}
              </span>
            </div>
            <p className="text-xs text-slate-300">
              Pipeline mode{" "}
              <span className="font-mono text-[#22D3EE]">{frame.topology.pipeline_mode}</span> with{" "}
              <span className="font-mono-tabular text-slate-100">
                {frame.topology.nodes.length}
              </span>{" "}
              nodes and{" "}
              <span className="font-mono-tabular text-slate-100">
                {(frame.topology.edges ?? []).length}
              </span>{" "}
              edges. Synthetic origin declared:{" "}
              <span className="font-mono text-[#10B981]">
                {frame.topology.declares_synthetic_origin ? "verified" : "unspecified"}
              </span>
              .
            </p>
          </div>
        )}

        {/* RUN_STARTED / RUN_FINISHED */}
        {(eventType === "RUN_STARTED" || eventType === "RUN_FINISHED") && (
          <div className="rounded-lg border border-[#243047] bg-[#090D14] p-4 space-y-3">
            <div className="flex items-center gap-2">
              {eventType === "RUN_FINISHED" ? (
                <CheckCircle2 className="w-4 h-4 text-[#10B981]" />
              ) : (
                <PlayCircle className="w-4 h-4 text-[#22D3EE]" />
              )}
              <span className="text-sm font-semibold text-slate-100">
                {eventType === "RUN_FINISHED"
                  ? "Pipeline Execution Settled"
                  : "Pipeline Run Initialized"}
              </span>
            </div>
            {node?.description && <p className="text-xs text-slate-300">{node.description}</p>}

            {isRecord(runResult) && (
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 pt-1">
                {Object.entries(runResult).map(([key, val]) => (
                  <div
                    key={key}
                    className="rounded border border-[#243047] bg-[#111827] px-3 py-2"
                  >
                    <div className="font-mono text-[10px] uppercase text-slate-400">{key}</div>
                    <div className="font-mono-tabular text-xs font-semibold text-[#10B981] mt-0.5">
                      {String(val)}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Developer Lens: Raw AG-UI Event Envelope */}
        {lens === "developer" && (
          <details className="rounded border border-[#243047] bg-[#090D14]">
            <summary className="flex items-center gap-2 px-3 py-2 font-mono text-[11px] text-slate-300 cursor-pointer select-none hover:text-[#22D3EE]">
              <Terminal className="w-3.5 h-3.5 text-slate-400" />
              <span>Raw AG-UI 1.0 Event Envelope ({metadata.repo_id})</span>
            </summary>
            <pre className="border-t border-[#243047] p-3 font-mono text-[11px] text-slate-300 overflow-x-auto max-h-64">
              {JSON.stringify(event, null, 2)}
            </pre>
          </details>
        )}
      </div>
    </div>
  );
}
