import { ArrowUpRight, GitBranch, Layers, Play, Radio } from "lucide-react";
import type { ReactElement } from "react";
import {
  CodeGateView,
  GenericArtifactCard,
  HitlDecisionView,
  JsonStateView,
  MetricCompareView,
  RichVisualView,
  SourceManifestView,
  TableDeltaView,
  TextProvenanceView,
} from "../artifacts/index";
import type {
  ArtifactRendererProps,
  LensMode,
  LiveHitlControls,
} from "../artifacts/types";
import type { StoredArtifactRecord } from "../../store/replayAdapter";
import { useGlassboxStore } from "../../store/useGlassboxStore";
import { ContextualEventCard } from "./ContextualEventCard";
import { TelemetryFooter } from "./TelemetryFooter";

function renderArtifactRecord(
  record: StoredArtifactRecord,
  lens: LensMode,
  activeLineageKey: string | null,
  activeLineageValue: string | null,
  focusedDocId: string | null,
  onSelectEvidenceRef: (refId: string) => void,
  liveHitl?: LiveHitlControls,
): ReactElement {
  const baseProps = {
    envelope: record.envelope,
    metadata: record.metadata,
    lens,
    activeLineageKey,
    activeLineageValue,
    focusedDocId,
    onSelectEvidenceRef,
    reconstructedState: record.reconstructedState,
  };

  switch (record.artifact.artifact_type) {
    case "source_manifest":
      return <SourceManifestView {...baseProps} artifact={record.artifact} />;
    case "text_provenance":
      return <TextProvenanceView {...baseProps} artifact={record.artifact} />;
    case "code_gate":
      return <CodeGateView {...baseProps} artifact={record.artifact} />;
    case "hitl_decision":
      return (
        <HitlDecisionView
          {...baseProps}
          artifact={record.artifact}
          liveHitl={liveHitl}
        />
      );
    case "json_state":
      return <JsonStateView {...baseProps} artifact={record.artifact} />;
    case "table_delta":
      return <TableDeltaView {...baseProps} artifact={record.artifact} />;
    case "metric_compare":
      return <MetricCompareView {...baseProps} artifact={record.artifact} />;
    case "rich_visual":
      return <RichVisualView {...baseProps} artifact={record.artifact} />;
    default: {
      const genericProps: ArtifactRendererProps = {
        ...baseProps,
        artifact: record.artifact,
      };
      return <GenericArtifactCard {...genericProps} />;
    }
  }
}

function formatArtifactTabLabel(
  rec: StoredArtifactRecord | undefined,
  artifactId: string,
  hasDuplicateType: boolean,
): string {
  if (!rec) {
    return artifactId;
  }
  if (!hasDuplicateType) {
    return rec.envelope.artifact_type;
  }
  switch (rec.artifact.artifact_type) {
    case "metric_compare":
      return `${rec.envelope.artifact_type} · ${rec.artifact.chart_hint}`;
    case "rich_visual":
      return `${rec.envelope.artifact_type} · ${rec.artifact.renderer}`;
    case "code_gate":
      return `${rec.envelope.artifact_type} · ${rec.artifact.language}`;
    default:
      return `${rec.envelope.artifact_type} · ${artifactId}`;
  }
}

export function ArtifactStage(): ReactElement {
  const manifest = useGlassboxStore((s) => s.manifest);
  const frames = useGlassboxStore((s) => s.frames);
  const stepIndex = useGlassboxStore((s) => s.stepIndex);
  const reducerState = useGlassboxStore((s) => s.reducerState);
  const lens = useGlassboxStore((s) => s.lens);
  const activeLineageKey = useGlassboxStore((s) => s.activeLineageKey);
  const focusedDocId = useGlassboxStore((s) => s.focusedDocId);
  const traceLoading = useGlassboxStore((s) => s.traceLoading);
  const traceError = useGlassboxStore((s) => s.traceError);
  const sessionMode = useGlassboxStore((s) => s.sessionMode);
  const liveRunId = useGlassboxStore((s) => s.liveRunId);
  const liveStatus = useGlassboxStore((s) => s.liveStatus);
  const liveError = useGlassboxStore((s) => s.liveError);
  const canStartLiveRun = useGlassboxStore((s) => s.canStartLiveRun);
  const availableLiveCases = useGlassboxStore((s) => s.availableLiveCases);
  const selectedLiveCase = useGlassboxStore((s) => s.selectedLiveCase);
  const pendingHitlArtifactId = useGlassboxStore((s) => s.pendingHitlArtifactId);
  const hitlSubmitting = useGlassboxStore((s) => s.hitlSubmitting);
  const hitlError = useGlassboxStore((s) => s.hitlError);

  const jumpToArtifact = useGlassboxStore((s) => s.jumpToArtifact);
  const jumpToEvidenceRef = useGlassboxStore((s) => s.jumpToEvidenceRef);
  const setSelectedLiveCase = useGlassboxStore((s) => s.setSelectedLiveCase);
  const startLiveRun = useGlassboxStore((s) => s.startLiveRun);
  const submitHitlDecision = useGlassboxStore((s) => s.submitHitlDecision);

  const currentFrame = frames[stepIndex] ?? null;

  if (traceLoading) {
    return (
      <main
        data-testid="artifact-stage"
        className="flex-1 min-h-0 overflow-y-auto overflow-x-hidden bg-[#090D14] flex items-center justify-center p-6"
      >
        <div className="rounded-lg border border-[#243047] bg-[#111827] px-5 py-4 font-mono text-xs text-slate-300">
          Loading synthetic trace stream...
        </div>
      </main>
    );
  }

  if (sessionMode === "live" && frames.length === 0 && !traceError) {
    const isConnecting = liveStatus === "connecting";
    return (
      <main
        data-testid="artifact-stage"
        className="flex-1 min-h-0 overflow-y-auto overflow-x-hidden bg-[#090D14] flex items-center justify-center p-6"
      >
        <div
          data-testid="live-workbench-empty"
          className="w-full max-w-lg rounded-lg border border-[#243047] bg-[#111827] p-6 space-y-4"
        >
          <div className="flex items-center gap-2.5">
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-[#22D3EE]/50 bg-[#1A2234] text-[#22D3EE]">
              <Radio className="h-4 w-4" aria-hidden="true" />
            </span>
            <div className="min-w-0">
              <div className="font-mono text-[11px] uppercase tracking-wider text-[#22D3EE]">
                Live AG-UI 1.0 SSE Workbench
              </div>
              <h1 className="text-sm font-semibold text-slate-100">
                Synthetic Prior-Authorization Execution
              </h1>
            </div>
          </div>

          {availableLiveCases.length > 0 && (
            <div className="space-y-1.5">
              <label
                htmlFor="live-case-select"
                className="block font-mono text-[11px] uppercase tracking-wider text-slate-400"
              >
                Synthetic Case Scenario
              </label>
              <select
                id="live-case-select"
                data-testid="live-case-selector"
                value={selectedLiveCase}
                disabled={isConnecting}
                onChange={(event) => setSelectedLiveCase(event.target.value)}
                className="w-full rounded-md border border-[#243047] bg-[#090D14] px-3 py-2 font-mono text-xs text-slate-100 focus:border-[#22D3EE] focus:outline-none disabled:opacity-50 cursor-pointer"
              >
                {availableLiveCases.map((caseId) => (
                  <option
                    key={caseId}
                    value={caseId}
                    className="bg-[#111827] text-slate-100"
                  >
                    {caseId}
                  </option>
                ))}
              </select>
            </div>
          )}

          {liveError && (
            <div
              data-testid="live-workbench-error"
              role="alert"
              className="rounded-md border border-[#EF4444]/60 bg-[#EF4444]/10 px-3 py-2 font-mono text-xs text-[#EF4444]"
            >
              {liveError}
            </div>
          )}

          {canStartLiveRun ? (
            <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
              <p className="text-xs text-slate-400">
                {isConnecting
                  ? "Connecting to live AG-UI 1.0 SSE stream..."
                  : "Launch an interactive synthetic run with live HITL escalation."}
              </p>
              <button
                type="button"
                data-testid="live-start-run-btn"
                disabled={isConnecting}
                onClick={() => void startLiveRun(selectedLiveCase)}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#22D3EE] bg-[#22D3EE]/15 px-3.5 py-2 font-mono text-xs font-semibold text-[#22D3EE] hover:bg-[#22D3EE]/25 disabled:opacity-50 disabled:cursor-not-allowed transition-colors cursor-pointer"
              >
                <Play className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Start Live Prior-Auth Run</span>
              </button>
            </div>
          ) : (
            <p className="font-mono text-xs text-slate-300">
              Waiting for live AG-UI 1.0 SSE stream...
              {liveRunId ? ` (run: ${liveRunId})` : ""}
            </p>
          )}
        </div>
      </main>
    );
  }

  if (traceError || !currentFrame) {
    return (
      <main
        data-testid="artifact-stage"
        className="flex-1 min-h-0 overflow-y-auto overflow-x-hidden bg-[#090D14] flex items-center justify-center p-6"
      >
        <div className="rounded-lg border border-[#EF4444]/60 bg-[#111827] px-5 py-4 text-xs text-slate-200 max-w-lg">
          <div className="font-mono text-[#EF4444] font-semibold mb-1">Trace Unavailable</div>
          <p className="text-slate-300">
            {traceError ?? "No timeline frames loaded yet. Select a trace bundle from the header."}
          </p>
        </div>
      </main>
    );
  }

  const buildLiveHitlControls = (
    record: StoredArtifactRecord,
  ): LiveHitlControls | undefined => {
    if (sessionMode !== "live" || record.artifact.artifact_type !== "hitl_decision") {
      return undefined;
    }
    return {
      enabled: true,
      isPausedAtGate:
        !record.artifact.resolution &&
        pendingHitlArtifactId === record.envelope.artifact_id &&
        (liveStatus === "paused_hitl" || liveStatus === "resuming"),
      submitting: hitlSubmitting,
      error: hitlError,
      onSubmitDecision: (action, operatorNote) =>
        submitHitlDecision(action, operatorNote, record.envelope.artifact_id),
    };
  };

  const topologyNode =
    reducerState.topology?.nodes.find((n) => n.node_id === currentFrame.activeNodeId) ?? null;

  const fullNodeSnap = reducerState.nodes[currentFrame.activeNodeId] ?? null;
  const iterArtifactIds =
    fullNodeSnap?.artifactIdsByIteration[currentFrame.activeIteration] ??
    fullNodeSnap?.artifactIds ??
    [];
  const tabArtifactIds =
    iterArtifactIds.length > 1
      ? iterArtifactIds
      : (fullNodeSnap?.artifactIds ?? []).length > 1
        ? (fullNodeSnap?.artifactIds ?? [])
        : [];

  const activeLineageValue =
    activeLineageKey && currentFrame.metadata.lineage_keys
      ? (currentFrame.metadata.lineage_keys[activeLineageKey] ?? null)
      : null;

  const currentArtifactRecord = currentFrame.currentArtifactId
    ? (currentFrame.artifactsById[currentFrame.currentArtifactId] ?? null)
    : null;

  const stickyArtifactRecord =
    !currentArtifactRecord && currentFrame.stickyArtifactId
      ? (currentFrame.artifactsById[currentFrame.stickyArtifactId] ?? null)
      : null;

  const stickyOnSameNode =
    stickyArtifactRecord !== null &&
    stickyArtifactRecord.envelope.node_id === currentFrame.activeNodeId;

  return (
    <main
      data-testid="artifact-stage"
      className="flex-1 min-h-0 overflow-y-auto overflow-x-hidden bg-[#090D14]"
    >
      <div className="mx-auto max-w-6xl px-4 sm:px-6 py-4 space-y-4">
        {/* Node Context Header & Multi-Artifact Switcher */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#243047] pb-3">
          <div className="min-w-0 space-y-0.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded border border-[#243047] bg-[#1A2234] px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider text-[#22D3EE]">
                {currentFrame.metadata.stage}
              </span>
              <h1 className="text-sm sm:text-base font-semibold text-slate-100 truncate">
                {topologyNode?.label ?? currentFrame.activeNodeId}
              </h1>
              <span className="rounded border border-[#243047] bg-[#111827] px-2 py-0.5 font-mono-tabular text-[10px] text-slate-300">
                iter {currentFrame.activeIteration}
              </span>
              {activeLineageKey && activeLineageValue && (
                <span
                  data-testid="active-lineage-pill"
                  className="inline-flex items-center gap-1 rounded border border-[#22D3EE]/50 bg-[#22D3EE]/10 px-2 py-0.5 font-mono text-[10px] text-[#22D3EE]"
                >
                  <GitBranch className="w-3 h-3" />
                  <span>
                    {activeLineageKey}={activeLineageValue}
                  </span>
                </span>
              )}
            </div>
            {topologyNode?.description && (
              <p className="text-xs text-slate-400">{topologyNode.description}</p>
            )}
          </div>

          {tabArtifactIds.length > 1 && (
            <div
              role="tablist"
              aria-label="Node Artifacts"
              className="flex flex-wrap items-center gap-1.5"
            >
              <Layers className="w-3.5 h-3.5 text-slate-400 mr-0.5" aria-hidden="true" />
              {tabArtifactIds.map((artifactId) => {
                const rec = reducerState.artifactsById[artifactId];
                const isSelected = currentFrame.currentArtifactId === artifactId;
                const sameTypeCount = rec
                  ? tabArtifactIds.filter(
                      (id) =>
                        reducerState.artifactsById[id]?.envelope.artifact_type ===
                        rec.envelope.artifact_type,
                    ).length
                  : 0;
                return (
                  <button
                    key={artifactId}
                    type="button"
                    role="tab"
                    aria-selected={isSelected}
                    data-testid={`artifact-tab-${artifactId}`}
                    onClick={() => jumpToArtifact(artifactId)}
                    className={`rounded border px-2.5 py-1 font-mono text-[11px] transition-colors cursor-pointer ${
                      isSelected
                        ? "border-[#22D3EE] bg-[#1A2234] text-[#22D3EE] font-semibold"
                        : "border-[#243047] bg-[#111827] text-slate-300 hover:border-slate-500 hover:text-slate-100"
                    }`}
                  >
                    {formatArtifactTabLabel(rec, artifactId, sameTypeCount > 1)}
                  </button>
                );
              })}
            </div>
          )}
        </div>

        {/* Primary Stage Surface */}
        {currentArtifactRecord ? (
          renderArtifactRecord(
            currentArtifactRecord,
            lens,
            activeLineageKey,
            activeLineageValue,
            focusedDocId,
            jumpToEvidenceRef,
            buildLiveHitlControls(currentArtifactRecord),
          )
        ) : (
          <div className="space-y-4">
            <ContextualEventCard
              frame={currentFrame}
              node={topologyNode}
              lens={lens}
              onSelectEvidenceRef={jumpToEvidenceRef}
            />

            {stickyArtifactRecord && (
              <div className="rounded-lg border border-[#243047] bg-[#111827] overflow-hidden">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#243047] bg-[#1A2234]/70 px-4 py-2">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="font-mono text-[10px] uppercase tracking-wider text-slate-400">
                      {stickyOnSameNode ? "Node Artifact Context" : "Latest Upstream Artifact"}
                    </span>
                    <span className="rounded border border-[#243047] bg-[#090D14] px-1.5 py-0.5 font-mono text-[10px] text-[#22D3EE]">
                      {stickyArtifactRecord.envelope.artifact_type}
                    </span>
                    <span className="text-xs text-slate-300 truncate">
                      {stickyArtifactRecord.envelope.business_caption}
                    </span>
                  </div>
                  <button
                    type="button"
                    data-testid={`jump-sticky-${stickyArtifactRecord.envelope.artifact_id}`}
                    onClick={() => jumpToArtifact(stickyArtifactRecord.envelope.artifact_id)}
                    className="inline-flex items-center gap-1 rounded border border-[#243047] bg-[#090D14] px-2 py-0.5 font-mono text-[10px] text-[#22D3EE] hover:border-[#22D3EE] transition-colors cursor-pointer shrink-0"
                  >
                    <span>Inspect Artifact</span>
                    <ArrowUpRight className="w-3 h-3" />
                  </button>
                </div>

                {stickyOnSameNode && (
                  <div className="p-3">
                    {renderArtifactRecord(
                      stickyArtifactRecord,
                      lens,
                      activeLineageKey,
                      activeLineageValue,
                      focusedDocId,
                      jumpToEvidenceRef,
                      buildLiveHitlControls(stickyArtifactRecord),
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* Developer Lens Read-Only Telemetry Footer */}
        {lens === "developer" && (
          <TelemetryFooter
            metadata={currentFrame.metadata}
            telemetryBaseUris={manifest?.telemetry_base_uris ?? null}
            sessionMode={sessionMode}
          />
        )}
      </div>
    </main>
  );
}
