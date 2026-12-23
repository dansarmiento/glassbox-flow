import type {
  ArtifactEmittedPayload,
  EdgeTraversedPayload,
  GlassboxAgUiEvent,
  GlassboxMetadata,
  GuardrailEvaluatedPayload,
  JsonPatchOperation,
  OriginManifestPayload,
  Rfc6902Op,
  TopologyDeclaredPayload,
} from "../contracts/generated";

const VALID_RFC6902_OPS: ReadonlySet<string> = new Set<Rfc6902Op>([
  "add",
  "remove",
  "replace",
  "move",
  "copy",
  "test",
]);

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function isGlassboxMetadata(value: unknown): value is GlassboxMetadata {
  if (!isRecord(value)) {
    return false;
  }
  return (
    value.schema_version === "glassbox.v1.1" &&
    typeof value.repo_id === "string" &&
    typeof value.node_id === "string" &&
    typeof value.stage === "string" &&
    typeof value.emitted_at === "string" &&
    isRecord(value.access_context) &&
    typeof value.access_context.auth_mode === "string" &&
    typeof value.access_context.principal_label === "string" &&
    typeof value.access_context.has_token_present === "boolean" &&
    typeof value.access_context.fail_closed_enforced === "boolean"
  );
}

export function getGlassboxMetadata(event: GlassboxAgUiEvent): GlassboxMetadata | null {
  const candidate = event.metadata?.glassbox;
  return isGlassboxMetadata(candidate) ? candidate : null;
}

export function isTopologyDeclaredPayload(value: unknown): value is TopologyDeclaredPayload {
  if (!isRecord(value) || value.event_name !== "glassbox.topology.declared") {
    return false;
  }
  const topology = value.topology;
  return (
    isRecord(topology) &&
    typeof topology.topology_id === "string" &&
    typeof topology.pipeline_mode === "string" &&
    Array.isArray(topology.nodes)
  );
}

export function isOriginManifestPayload(value: unknown): value is OriginManifestPayload {
  if (!isRecord(value) || value.event_name !== "glassbox.origin.manifest") {
    return false;
  }
  return (
    typeof value.artifact_id === "string" &&
    isRecord(value.manifest) &&
    value.manifest.artifact_type === "source_manifest" &&
    isRecord(value.manifest.zero_phi_attestation)
  );
}

export function isEdgeTraversedPayload(value: unknown): value is EdgeTraversedPayload {
  if (!isRecord(value) || value.event_name !== "glassbox.edge.traversed") {
    return false;
  }
  return (
    typeof value.edge_id === "string" &&
    typeof value.source_node_id === "string" &&
    typeof value.target_node_id === "string" &&
    typeof value.iteration === "number"
  );
}

export function isGuardrailEvaluatedPayload(value: unknown): value is GuardrailEvaluatedPayload {
  if (!isRecord(value) || value.event_name !== "glassbox.guardrail.evaluated") {
    return false;
  }
  return (
    typeof value.gate_id === "string" &&
    typeof value.gate_name === "string" &&
    typeof value.verdict === "string" &&
    typeof value.rule_category === "string" &&
    typeof value.business_message === "string" &&
    typeof value.technical_detail === "string"
  );
}

export function isArtifactEmittedPayload(value: unknown): value is ArtifactEmittedPayload {
  if (!isRecord(value) || value.event_name !== "glassbox.artifact.emitted") {
    return false;
  }
  return (
    typeof value.artifact_id === "string" &&
    typeof value.artifact_type === "string" &&
    typeof value.role === "string" &&
    typeof value.business_caption === "string" &&
    isRecord(value.payload) &&
    typeof value.payload.artifact_type === "string"
  );
}

export function getStepName(event: GlassboxAgUiEvent): string | null {
  if (typeof event.stepName === "string" && event.stepName.length > 0) {
    return event.stepName;
  }
  if (typeof event.step_name === "string" && event.step_name.length > 0) {
    return event.step_name;
  }
  return null;
}

export interface ToolCallFields {
  readonly toolCallId: string | null;
  readonly toolCallName: string | null;
  readonly delta: string | null;
  readonly content: string | null;
  readonly role: string | null;
  readonly messageId: string | null;
}

export function getToolCallFields(event: GlassboxAgUiEvent): ToolCallFields | null {
  const toolCallId =
    typeof event.toolCallId === "string"
      ? event.toolCallId
      : typeof event.tool_call_id === "string"
        ? event.tool_call_id
        : null;
  const toolCallName =
    typeof event.toolCallName === "string"
      ? event.toolCallName
      : typeof event.tool_call_name === "string"
        ? event.tool_call_name
        : null;
  const delta = typeof event.delta === "string" ? event.delta : null;
  const content = typeof event.content === "string" ? event.content : null;
  const role = typeof event.role === "string" ? event.role : null;
  const messageId =
    typeof event.messageId === "string"
      ? event.messageId
      : typeof event.message_id === "string"
        ? event.message_id
        : null;

  if (
    toolCallId === null &&
    toolCallName === null &&
    delta === null &&
    content === null &&
    messageId === null
  ) {
    return null;
  }

  return {
    toolCallId,
    toolCallName,
    delta,
    content,
    role,
    messageId,
  };
}

function isJsonPatchOperation(value: unknown): value is JsonPatchOperation {
  if (!isRecord(value)) {
    return false;
  }
  if (typeof value.op !== "string" || !VALID_RFC6902_OPS.has(value.op)) {
    return false;
  }
  if (typeof value.path !== "string") {
    return false;
  }
  if (value.from !== undefined && value.from !== null && typeof value.from !== "string") {
    return false;
  }
  return true;
}

export function getStateDeltaOps(event: GlassboxAgUiEvent): readonly JsonPatchOperation[] | null {
  if (event.type !== "STATE_DELTA" || !Array.isArray(event.delta)) {
    return null;
  }
  const ops: JsonPatchOperation[] = [];
  for (const candidate of event.delta) {
    if (isJsonPatchOperation(candidate)) {
      ops.push(candidate);
    }
  }
  return ops;
}

export function getStateSnapshot(event: GlassboxAgUiEvent): Readonly<Record<string, unknown>> | null {
  if (event.type !== "STATE_SNAPSHOT") {
    return null;
  }
  return isRecord(event.snapshot) ? event.snapshot : null;
}

export function getRunResult(event: GlassboxAgUiEvent): unknown {
  if ("result" in event && event.result !== undefined) {
    return event.result;
  }
  return null;
}
