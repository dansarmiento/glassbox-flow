import type {
  ArtifactEnvelope,
  ReconstructedStateContext,
} from "../components/artifacts/types";
import type {
  ArtifactType,
  EdgeTraversedPayload,
  GlassboxAgUiEvent,
  GlassboxArtifact,
  GlassboxMetadata,
  GuardrailEvaluatedPayload,
  JsonPatchOperation,
  PipelineMode,
  TopologySpec,
} from "../contracts/generated";
import {
  getGlassboxMetadata,
  getRunResult,
  getStateDeltaOps,
  getStateSnapshot,
  getStepName,
  getToolCallFields,
  isArtifactEmittedPayload,
  isEdgeTraversedPayload,
  isGuardrailEvaluatedPayload,
  isOriginManifestPayload,
  isTopologyDeclaredPayload,
} from "./eventGuards";
import { applyJsonPatchSafe, deepClone } from "./rfc6902";

export interface TraceManifestEntry {
  readonly id: string;
  readonly file: string;
  readonly title: string;
  readonly repo_id: string;
  readonly topology_id: string;
  readonly pipeline_mode: PipelineMode;
  readonly event_count: number;
  readonly byte_size: number;
  readonly sha256: string;
  readonly is_synthetic_verified: boolean;
  readonly zero_phi_badge: string;
  readonly artifact_types_present: readonly ArtifactType[];
  readonly lineage_keys: Readonly<Record<string, string>>;
}

export interface TraceManifestLiveConfig {
  readonly api_base: string;
  readonly active_run_id?: string | null;
  readonly can_start_run?: boolean;
  readonly available_cases?: readonly string[];
}

export interface TraceManifest {
  readonly schema_version: string;
  readonly generated_at: string;
  readonly mode: string;
  readonly default_trace_id: string;
  readonly telemetry_base_uris: {
    readonly mlflow_uri: string;
    readonly phoenix_uri: string;
  };
  readonly traces: readonly TraceManifestEntry[];
  readonly live?: TraceManifestLiveConfig;
}

export type NodeExecutionStatus =
  | "pending"
  | "active"
  | "passed"
  | "warn"
  | "escalated"
  | "blocked"
  | "retrying"
  | "settled";

export interface NodeExecutionSnapshot {
  readonly nodeId: string;
  readonly status: NodeExecutionStatus;
  readonly iterations: readonly number[];
  readonly latestIteration: number;
  readonly lastFrameByIteration: Readonly<Record<number, number>>;
  readonly artifactIdsByIteration: Readonly<Record<number, readonly string[]>>;
  readonly artifactFramesByIteration: Readonly<Record<number, readonly number[]>>;
  readonly artifactIds: readonly string[];
  readonly guardrails: readonly GuardrailEvaluatedPayload[];
  readonly lastGuardrailFrameIndex: number | null;
  readonly latencyMs: number | null;
  readonly tokenTotal: number | null;
  readonly hasStepStarted: boolean;
  readonly hasStepFinished: boolean;
}

export interface EdgeExecutionSnapshot {
  readonly edgeId: string;
  readonly source: string;
  readonly target: string;
  readonly isCyclic: boolean;
  readonly label: string | null;
  readonly condition: string | null;
  readonly traversedCount: number;
  readonly lastIteration: number | null;
  readonly lastLatencyMs: number | null;
  readonly lastConditionLabel: string | null;
  readonly isPulsing: boolean;
  readonly isSettled: boolean;
}

export interface StoredArtifactRecord {
  readonly artifact: GlassboxArtifact;
  readonly envelope: ArtifactEnvelope;
  readonly metadata: GlassboxMetadata;
  readonly reconstructedState?: ReconstructedStateContext;
}

export interface EvidenceTarget {
  readonly artifactId: string;
  readonly frameIndex: number;
  readonly nodeId: string;
  readonly docId?: string;
}

export interface TimelineFrame {
  readonly frameIndex: number;
  readonly event: GlassboxAgUiEvent;
  readonly eventType: string;
  readonly customEventName: string | null;
  readonly metadata: GlassboxMetadata;
  readonly activeNodeId: string;
  readonly activeIteration: number;
  readonly topology: TopologySpec | null;
  readonly nodes: Readonly<Record<string, NodeExecutionSnapshot>>;
  readonly edges: Readonly<Record<string, EdgeExecutionSnapshot>>;
  readonly latestTraversedEdgeId: string | null;
  readonly currentArtifactId: string | null;
  readonly stickyArtifactId: string | null;
  readonly artifactsById: Readonly<Record<string, StoredArtifactRecord>>;
  readonly reconstructedState: Readonly<Record<string, unknown>>;
  readonly previousState: Readonly<Record<string, unknown>> | null;
  readonly stateDeltaOps: readonly JsonPatchOperation[] | null;
  readonly guardrailEvent: GuardrailEvaluatedPayload | null;
  readonly edgeEvent: EdgeTraversedPayload | null;
  readonly runResult: unknown;
  readonly zeroPhiBadge: string | null;
  readonly summaryLabel: string;
}

export interface ReplayReducerState {
  readonly frames: readonly TimelineFrame[];
  readonly topology: TopologySpec | null;
  readonly stage0NodeId: string | null;
  readonly stage0ArtifactFrameIndex: number | null;
  readonly hasEnrichedStage0Artifact: boolean;
  readonly zeroPhiBadge: string | null;
  readonly lineageKeys: Readonly<Record<string, string>>;
  readonly nodes: Readonly<Record<string, NodeExecutionSnapshot>>;
  readonly edges: Readonly<Record<string, EdgeExecutionSnapshot>>;
  readonly artifactsById: Readonly<Record<string, StoredArtifactRecord>>;
  readonly artifactOrder: readonly string[];
  readonly evidenceIndex: Readonly<Record<string, EvidenceTarget>>;
  readonly reconstructedState: Readonly<Record<string, unknown>>;
  readonly latestTraversedEdgeId: string | null;
  readonly latestArtifactId: string | null;
  readonly latestArtifactByNode: Readonly<Record<string, string>>;
}

function createEmptyNodeSnapshot(nodeId: string): NodeExecutionSnapshot {
  return {
    nodeId,
    status: "pending",
    iterations: [],
    latestIteration: 1,
    lastFrameByIteration: {},
    artifactIdsByIteration: {},
    artifactFramesByIteration: {},
    artifactIds: [],
    guardrails: [],
    lastGuardrailFrameIndex: null,
    latencyMs: null,
    tokenTotal: null,
    hasStepStarted: false,
    hasStepFinished: false,
  };
}

function appendUniqueNumber(list: readonly number[], value: number): readonly number[] {
  if (list.includes(value)) {
    return list;
  }
  return [...list, value].sort((a, b) => a - b);
}

function appendUniqueString(list: readonly string[], value: string): readonly string[] {
  if (list.includes(value)) {
    return list;
  }
  return [...list, value];
}

function isSevereStatus(status: NodeExecutionStatus): boolean {
  return status === "warn" || status === "escalated" || status === "blocked";
}

function deriveStatusFromArtifact(
  current: NodeExecutionStatus,
  artifact: GlassboxArtifact,
): NodeExecutionStatus {
  switch (artifact.artifact_type) {
    case "source_manifest":
      return "passed";
    case "hitl_decision":
      if (
        artifact.disposition === "ESCALATE_HUMAN" ||
        artifact.disposition === "DENY_CANDIDATE"
      ) {
        return "escalated";
      }
      return "passed";
    case "code_gate":
      if (artifact.execution_summary.status === "blocked") {
        return "blocked";
      }
      if (artifact.execution_summary.status === "warning") {
        return "warn";
      }
      return isSevereStatus(current) ? current : "passed";
    case "text_provenance": {
      const hasContradiction = artifact.findings.some((f) => f.polarity === "contradicts");
      const ruleFailed =
        artifact.deterministic_rule_eval !== null &&
        artifact.deterministic_rule_eval !== undefined &&
        !artifact.deterministic_rule_eval.passed;
      if (hasContradiction || ruleFailed) {
        return "warn";
      }
      return isSevereStatus(current) ? current : "passed";
    }
    default:
      return isSevereStatus(current) ? current : "passed";
  }
}

function deriveStatusFromGuardrail(verdict: GuardrailEvaluatedPayload["verdict"]): NodeExecutionStatus {
  switch (verdict) {
    case "pass":
      return "passed";
    case "warn":
      return "warn";
    case "escalate":
      return "escalated";
    case "block":
      return "blocked";
  }
}

function registerEvidenceForArtifact(
  evidenceIndex: Record<string, EvidenceTarget>,
  artifactId: string,
  artifact: GlassboxArtifact,
  frameIndex: number,
  nodeId: string,
): void {
  evidenceIndex[artifactId] = { artifactId, frameIndex, nodeId };

  if (artifact.artifact_type === "source_manifest" && artifact.policy_corpus_refs) {
    for (const ref of artifact.policy_corpus_refs) {
      evidenceIndex[ref] = { artifactId, frameIndex, nodeId };
    }
  }

  if (artifact.artifact_type === "text_provenance") {
    for (const doc of artifact.source_docs) {
      evidenceIndex[doc.doc_id] = {
        artifactId,
        frameIndex,
        nodeId,
        docId: doc.doc_id,
      };
    }
    if (artifact.deterministic_rule_eval?.rule_id) {
      evidenceIndex[artifact.deterministic_rule_eval.rule_id] = {
        artifactId,
        frameIndex,
        nodeId,
      };
    }
  }
}

function buildSummaryLabel(
  event: GlassboxAgUiEvent,
  customEventName: string | null,
  nodeId: string,
): string {
  if (customEventName === "glassbox.topology.declared") {
    return "Topology Declared";
  }
  if (customEventName === "glassbox.origin.manifest") {
    return "Stage 0 Origin Manifest";
  }
  if (customEventName === "glassbox.edge.traversed" && isEdgeTraversedPayload(event.value)) {
    const edge = event.value;
    if (edge.source_node_id === edge.target_node_id) {
      return `Cyclic Retry (iter ${edge.iteration})`;
    }
    return `Flow -> ${edge.target_node_id}`;
  }
  if (customEventName === "glassbox.guardrail.evaluated" && isGuardrailEvaluatedPayload(event.value)) {
    return `Guardrail: ${event.value.gate_name}`;
  }
  if (customEventName === "glassbox.artifact.emitted" && isArtifactEmittedPayload(event.value)) {
    return `Artifact: ${event.value.artifact_type}`;
  }
  if (event.type === "STEP_STARTED") {
    return `Step Started: ${getStepName(event) ?? nodeId}`;
  }
  if (event.type === "STEP_FINISHED") {
    return `Step Finished: ${getStepName(event) ?? nodeId}`;
  }
  if (event.type === "TOOL_CALL_START") {
    const tc = getToolCallFields(event);
    return `Tool Start: ${tc?.toolCallName ?? tc?.toolCallId ?? nodeId}`;
  }
  if (event.type === "TOOL_CALL_ARGS") {
    return "Tool Arguments";
  }
  if (event.type === "TOOL_CALL_END") {
    return "Tool Call Complete";
  }
  if (event.type === "TOOL_CALL_RESULT") {
    return "Tool Result";
  }
  if (event.type === "STATE_DELTA") {
    return "State Delta (RFC 6902)";
  }
  if (event.type === "STATE_SNAPSHOT") {
    return "State Snapshot";
  }
  if (event.type === "RUN_STARTED") {
    return "Run Started";
  }
  if (event.type === "RUN_FINISHED") {
    return "Run Finished";
  }
  return customEventName ?? event.type;
}

export function createInitialReducerState(): ReplayReducerState {
  return {
    frames: [],
    topology: null,
    stage0NodeId: null,
    stage0ArtifactFrameIndex: null,
    hasEnrichedStage0Artifact: false,
    zeroPhiBadge: null,
    lineageKeys: {},
    nodes: {},
    edges: {},
    artifactsById: {},
    artifactOrder: [],
    evidenceIndex: {},
    reconstructedState: {},
    latestTraversedEdgeId: null,
    latestArtifactId: null,
    latestArtifactByNode: {},
  };
}

export function reduceNextEvent(
  state: ReplayReducerState,
  event: GlassboxAgUiEvent,
): ReplayReducerState {
  const metadata = getGlassboxMetadata(event);
  if (!metadata) {
    return state;
  }

  const frameIndex = state.frames.length;
  const activeNodeId = metadata.node_id;
  const activeIteration = typeof metadata.iteration === "number" && metadata.iteration >= 1 ? metadata.iteration : 1;
  const customEventName =
    event.type === "CUSTOM" && typeof event.name === "string" ? event.name : null;

  let topology = state.topology;
  let stage0NodeId = state.stage0NodeId;
  let stage0ArtifactFrameIndex = state.stage0ArtifactFrameIndex;
  let hasEnrichedStage0Artifact = state.hasEnrichedStage0Artifact;
  let zeroPhiBadge = state.zeroPhiBadge;
  const lineageKeys: Record<string, string> = {
    ...state.lineageKeys,
    ...(metadata.lineage_keys ?? {}),
  };

  const nodes: Record<string, NodeExecutionSnapshot> = { ...state.nodes };
  const edges: Record<string, EdgeExecutionSnapshot> = { ...state.edges };
  const artifactsById: Record<string, StoredArtifactRecord> = { ...state.artifactsById };
  let artifactOrder: readonly string[] = state.artifactOrder;
  const evidenceIndex: Record<string, EvidenceTarget> = { ...state.evidenceIndex };
  let reconstructedState: Record<string, unknown> = state.reconstructedState as Record<
    string,
    unknown
  >;
  let previousState: Readonly<Record<string, unknown>> | null = null;
  let stateDeltaOps: readonly JsonPatchOperation[] | null = null;
  let latestTraversedEdgeId = state.latestTraversedEdgeId;
  let latestArtifactId = state.latestArtifactId;
  const latestArtifactByNode: Record<string, string> = { ...state.latestArtifactByNode };

  let currentArtifactId: string | null = null;
  let guardrailEvent: GuardrailEvaluatedPayload | null = null;
  let edgeEvent: EdgeTraversedPayload | null = null;
  let runResult: unknown = null;

  const ensureNode = (nodeId: string): NodeExecutionSnapshot => {
    const existing = nodes[nodeId];
    if (existing) {
      return existing;
    }
    const created = createEmptyNodeSnapshot(nodeId);
    nodes[nodeId] = created;
    return created;
  };

  // Ensure active node exists and records current iteration/frame/telemetry.
  const currentActive = ensureNode(activeNodeId);
  const incomingLatency =
    typeof metadata.telemetry?.latency_ms === "number" ? metadata.telemetry.latency_ms : null;
  const incomingTokens =
    typeof metadata.telemetry?.token_usage?.total_tokens === "number"
      ? metadata.telemetry.token_usage.total_tokens
      : null;

  let updatedActive: NodeExecutionSnapshot = {
    ...currentActive,
    iterations: appendUniqueNumber(currentActive.iterations, activeIteration),
    latestIteration: Math.max(currentActive.latestIteration, activeIteration),
    lastFrameByIteration: {
      ...currentActive.lastFrameByIteration,
      [activeIteration]: frameIndex,
    },
    latencyMs: incomingLatency ?? currentActive.latencyMs,
    tokenTotal:
      incomingTokens !== null
        ? (currentActive.tokenTotal ?? 0) + incomingTokens
        : currentActive.tokenTotal,
  };

  if (updatedActive.status === "pending") {
    updatedActive = { ...updatedActive, status: "active" };
  }
  nodes[activeNodeId] = updatedActive;

  // Handle AG-UI + Glassbox event types.
  if (customEventName === "glassbox.topology.declared" && isTopologyDeclaredPayload(event.value)) {
    topology = event.value.topology;
    for (const nodeSpec of topology.nodes) {
      if (!nodes[nodeSpec.node_id]) {
        nodes[nodeSpec.node_id] = createEmptyNodeSnapshot(nodeSpec.node_id);
      }
      if (nodeSpec.stage === "origin" && nodeSpec.kind === "source" && stage0NodeId === null) {
        stage0NodeId = nodeSpec.node_id;
      }
    }
    if (stage0NodeId === null && topology.nodes.length > 0) {
      const firstNode = topology.nodes[0];
      if (firstNode) {
        stage0NodeId = firstNode.node_id;
      }
    }
    for (const edgeSpec of topology.edges ?? []) {
      const existing = edges[edgeSpec.edge_id];
      const isCyclic = Boolean(edgeSpec.is_cyclic) || edgeSpec.source === edgeSpec.target;
      edges[edgeSpec.edge_id] = existing ?? {
        edgeId: edgeSpec.edge_id,
        source: edgeSpec.source,
        target: edgeSpec.target,
        isCyclic,
        label: edgeSpec.label ?? null,
        condition: edgeSpec.condition ?? null,
        traversedCount: 0,
        lastIteration: null,
        lastLatencyMs: null,
        lastConditionLabel: null,
        isPulsing: false,
        isSettled: false,
      };
    }
  } else if (
    customEventName === "glassbox.origin.manifest" &&
    isOriginManifestPayload(event.value)
  ) {
    const { artifact_id, manifest } = event.value;
    zeroPhiBadge = manifest.zero_phi_attestation.badge_label;
    if (stage0NodeId === null) {
      stage0NodeId = activeNodeId;
    }
    if (stage0ArtifactFrameIndex === null) {
      stage0ArtifactFrameIndex = frameIndex;
    }

    const existingRecord = artifactsById[artifact_id];
    const envelope: ArtifactEnvelope = {
      artifact_id,
      artifact_type: "source_manifest",
      role: existingRecord?.envelope.role ?? "input",
      business_caption:
        existingRecord?.envelope.business_caption ?? manifest.zero_phi_attestation.badge_label,
      dev_notes: existingRecord?.envelope.dev_notes ?? null,
      display_meta: existingRecord?.envelope.display_meta ?? manifest.display_meta ?? {},
      node_id: activeNodeId,
      iteration: activeIteration,
      frame_index: frameIndex,
    };

    artifactsById[artifact_id] = {
      artifact: manifest,
      envelope,
      metadata,
    };
    artifactOrder = appendUniqueString(artifactOrder, artifact_id);
    currentArtifactId = artifact_id;
    latestArtifactId = artifact_id;
    latestArtifactByNode[activeNodeId] = artifact_id;

    const targetNode = ensureNode(activeNodeId);
    const iterArtifacts = targetNode.artifactIdsByIteration[activeIteration] ?? [];
    const iterArtifactFrames = targetNode.artifactFramesByIteration[activeIteration] ?? [];
    nodes[activeNodeId] = {
      ...targetNode,
      status: "passed",
      artifactIds: appendUniqueString(targetNode.artifactIds, artifact_id),
      artifactIdsByIteration: {
        ...targetNode.artifactIdsByIteration,
        [activeIteration]: appendUniqueString(iterArtifacts, artifact_id),
      },
      artifactFramesByIteration: {
        ...targetNode.artifactFramesByIteration,
        [activeIteration]: appendUniqueNumber(iterArtifactFrames, frameIndex),
      },
    };

    registerEvidenceForArtifact(evidenceIndex, artifact_id, manifest, frameIndex, activeNodeId);
  } else if (
    customEventName === "glassbox.artifact.emitted" &&
    isArtifactEmittedPayload(event.value)
  ) {
    const payload = event.value;
    const { artifact_id, artifact_type, role, business_caption, dev_notes, display_meta } = payload;
    const artifact = payload.payload;

    if (artifact.artifact_type === "source_manifest") {
      zeroPhiBadge = artifact.zero_phi_attestation.badge_label;
      if (!hasEnrichedStage0Artifact) {
        stage0ArtifactFrameIndex = frameIndex;
        hasEnrichedStage0Artifact = true;
      }
      if (stage0NodeId === null) {
        stage0NodeId = activeNodeId;
      }
    }

    let artifactStateContext: ReconstructedStateContext | undefined;
    if (artifact.artifact_type === "json_state") {
      const beforeObj = artifact.before_state ?? reconstructedState;
      const patched = applyJsonPatchSafe(beforeObj, artifact.patch_rfc6902);
      artifactStateContext = {
        before: deepClone(beforeObj),
        after: patched.error ? null : patched.state,
        ...(patched.error ? { error: patched.error } : {}),
      };
      previousState = deepClone(beforeObj);
      reconstructedState = patched.state;
    }

    const existingRecord = artifactsById[artifact_id];
    const isSameIterationEnrichment =
      existingRecord !== undefined &&
      existingRecord.envelope.node_id === activeNodeId &&
      existingRecord.envelope.iteration === activeIteration;

    const envelope: ArtifactEnvelope = {
      artifact_id,
      artifact_type,
      role,
      business_caption:
        business_caption ||
        (isSameIterationEnrichment ? existingRecord.envelope.business_caption : ""),
      dev_notes:
        dev_notes ?? (isSameIterationEnrichment ? existingRecord.envelope.dev_notes : null),
      display_meta:
        display_meta ??
        artifact.display_meta ??
        (isSameIterationEnrichment ? existingRecord.envelope.display_meta : {}),
      node_id: activeNodeId,
      iteration: activeIteration,
      frame_index: frameIndex,
    };

    // Upsert by artifact_id (enriches Stage 0 origin manifest without duplicating).
    artifactsById[artifact_id] = {
      artifact,
      envelope,
      metadata,
      reconstructedState: artifactStateContext,
    };
    artifactOrder = appendUniqueString(artifactOrder, artifact_id);
    currentArtifactId = artifact_id;
    latestArtifactId = artifact_id;
    latestArtifactByNode[activeNodeId] = artifact_id;

    const targetNode = ensureNode(activeNodeId);
    const iterArtifacts = targetNode.artifactIdsByIteration[activeIteration] ?? [];
    const iterArtifactFrames = targetNode.artifactFramesByIteration[activeIteration] ?? [];
    nodes[activeNodeId] = {
      ...targetNode,
      status: deriveStatusFromArtifact(targetNode.status, artifact),
      artifactIds: appendUniqueString(targetNode.artifactIds, artifact_id),
      artifactIdsByIteration: {
        ...targetNode.artifactIdsByIteration,
        [activeIteration]: appendUniqueString(iterArtifacts, artifact_id),
      },
      artifactFramesByIteration: {
        ...targetNode.artifactFramesByIteration,
        [activeIteration]: appendUniqueNumber(iterArtifactFrames, frameIndex),
      },
    };

    registerEvidenceForArtifact(evidenceIndex, artifact_id, artifact, frameIndex, activeNodeId);
  } else if (
    customEventName === "glassbox.edge.traversed" &&
    isEdgeTraversedPayload(event.value)
  ) {
    const traversed = event.value;
    edgeEvent = traversed;
    latestTraversedEdgeId = traversed.edge_id;

    const isSelfLoop = traversed.source_node_id === traversed.target_node_id;
    const existingEdge = edges[traversed.edge_id];
    const isCyclic = existingEdge ? existingEdge.isCyclic : isSelfLoop;

    edges[traversed.edge_id] = {
      edgeId: traversed.edge_id,
      source: traversed.source_node_id,
      target: traversed.target_node_id,
      isCyclic,
      label: existingEdge?.label ?? traversed.condition_label ?? null,
      condition: existingEdge?.condition ?? traversed.condition_label ?? null,
      traversedCount: (existingEdge?.traversedCount ?? 0) + 1,
      lastIteration: traversed.iteration,
      lastLatencyMs: traversed.latency_ms ?? null,
      lastConditionLabel: traversed.condition_label ?? null,
      isPulsing: true,
      isSettled: true,
    };

    if (!isSelfLoop) {
      const sourceNode = ensureNode(traversed.source_node_id);
      if (sourceNode.status === "active" || sourceNode.status === "pending") {
        nodes[traversed.source_node_id] = {
          ...sourceNode,
          status: "passed",
        };
      }
      const targetNode = ensureNode(traversed.target_node_id);
      if (!isSevereStatus(targetNode.status) && targetNode.status !== "settled") {
        nodes[traversed.target_node_id] = {
          ...targetNode,
          status: "active",
        };
      }
    } else {
      const retryNode = ensureNode(traversed.target_node_id);
      nodes[traversed.target_node_id] = {
        ...retryNode,
        status: "retrying",
      };
    }
  } else if (
    customEventName === "glassbox.guardrail.evaluated" &&
    isGuardrailEvaluatedPayload(event.value)
  ) {
    const guard = event.value;
    guardrailEvent = guard;
    const targetNode = ensureNode(activeNodeId);
    nodes[activeNodeId] = {
      ...targetNode,
      status: deriveStatusFromGuardrail(guard.verdict),
      guardrails: [...targetNode.guardrails, guard],
      lastGuardrailFrameIndex: frameIndex,
    };
  } else if (event.type === "STEP_STARTED") {
    const targetNode = ensureNode(activeNodeId);
    nodes[activeNodeId] = {
      ...targetNode,
      status: targetNode.status === "retrying" ? "retrying" : "active",
      hasStepStarted: true,
    };
  } else if (event.type === "STEP_FINISHED") {
    const targetNode = ensureNode(activeNodeId);
    nodes[activeNodeId] = {
      ...targetNode,
      status: isSevereStatus(targetNode.status) ? targetNode.status : "passed",
      hasStepFinished: true,
    };
  } else if (event.type === "STATE_SNAPSHOT") {
    const snapshot = getStateSnapshot(event);
    if (snapshot) {
      previousState = deepClone(reconstructedState);
      reconstructedState = deepClone(snapshot);
    }
  } else if (event.type === "STATE_DELTA") {
    const ops = getStateDeltaOps(event);
    if (ops) {
      stateDeltaOps = ops;
      previousState = deepClone(reconstructedState);
      const patched = applyJsonPatchSafe(reconstructedState, ops);
      reconstructedState = patched.state;
    }
  } else if (event.type === "RUN_FINISHED") {
    runResult = getRunResult(event);
    // Clear active pulse cleanly on run completion and settle declared non-cyclic sink edges.
    latestTraversedEdgeId = null;
    for (const [edgeId, edgeSnap] of Object.entries(edges)) {
      if (!edgeSnap.isCyclic && edgeSnap.target === activeNodeId) {
        edges[edgeId] = {
          ...edgeSnap,
          isPulsing: false,
          isSettled: true,
        };
      }
    }
    const sinkNode = ensureNode(activeNodeId);
    nodes[activeNodeId] = {
      ...sinkNode,
      status: "settled",
    };
  }

  // Synchronize isPulsing across all edges based solely on latestTraversedEdgeId.
  const finalEdges: Record<string, EdgeExecutionSnapshot> = {};
  for (const [edgeId, edgeSnap] of Object.entries(edges)) {
    const isPulsing = latestTraversedEdgeId !== null && edgeId === latestTraversedEdgeId;
    finalEdges[edgeId] = {
      ...edgeSnap,
      isPulsing,
    };
  }

  const stickyArtifactId =
    currentArtifactId ?? latestArtifactByNode[activeNodeId] ?? latestArtifactId;

  const frame: TimelineFrame = {
    frameIndex,
    event,
    eventType: event.type,
    customEventName,
    metadata,
    activeNodeId,
    activeIteration,
    topology,
    nodes,
    edges: finalEdges,
    latestTraversedEdgeId,
    currentArtifactId,
    stickyArtifactId,
    artifactsById,
    reconstructedState,
    previousState,
    stateDeltaOps,
    guardrailEvent,
    edgeEvent,
    runResult,
    zeroPhiBadge,
    summaryLabel: buildSummaryLabel(event, customEventName, activeNodeId),
  };

  return {
    frames: [...state.frames, frame],
    topology,
    stage0NodeId,
    stage0ArtifactFrameIndex,
    hasEnrichedStage0Artifact,
    zeroPhiBadge,
    lineageKeys,
    nodes,
    edges: finalEdges,
    artifactsById,
    artifactOrder,
    evidenceIndex,
    reconstructedState,
    latestTraversedEdgeId,
    latestArtifactId,
    latestArtifactByNode,
  };
}

export function reduceEventsToFrames(events: readonly GlassboxAgUiEvent[]): ReplayReducerState {
  let state = createInitialReducerState();
  for (const event of events) {
    state = reduceNextEvent(state, event);
  }
  return state;
}

export function parseNdjsonTrace(rawText: string): GlassboxAgUiEvent[] {
  const events: GlassboxAgUiEvent[] = [];
  const lines = rawText.split(/\r?\n/);
  for (const line of lines) {
    const trimmed = line.trim();
    if (trimmed.length === 0) {
      continue;
    }
    const parsed: unknown = JSON.parse(trimmed);
    if (typeof parsed === "object" && parsed !== null && !Array.isArray(parsed)) {
      events.push(parsed as GlassboxAgUiEvent);
    }
  }
  return events;
}
