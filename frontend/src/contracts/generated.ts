/*
 * AUTO-GENERATED FILE — DO NOT EDIT MANUALLY.
 * Source: src/contracts/ (glassbox.v1.1)
 * Generator: scripts/export_ts_contracts.py
 */

export const GLASSBOX_SCHEMA_VERSION = "glassbox.v1.1" as const;
export const GLASSBOX_EVENT_NAMES = ["glassbox.topology.declared", "glassbox.origin.manifest", "glassbox.edge.traversed", "glassbox.guardrail.evaluated", "glassbox.artifact.emitted"] as const;
export const GLASSBOX_ARTIFACT_TYPES = ["source_manifest", "text_provenance", "code_gate", "hitl_decision", "table_delta", "metric_compare", "json_state", "rich_visual"] as const;

export interface AccessContext {
  readonly allowed_scopes?: readonly string[];
  readonly auth_mode: AuthMode;
  readonly fail_closed_enforced: boolean;
  readonly has_token_present: boolean;
  readonly masked_columns?: readonly string[];
  readonly principal_label: string;
}

export interface ArtifactEmittedPayload {
  readonly artifact_id: string;
  readonly artifact_type: ArtifactType;
  readonly business_caption: string;
  readonly dev_notes?: string | null;
  readonly display_meta?: Readonly<Record<string, string | number | boolean>>;
  readonly event_name: "glassbox.artifact.emitted";
  readonly payload: SourceManifestArtifact | TextProvenanceArtifact | CodeGateArtifact | HitlDecisionArtifact | TableDeltaArtifact | MetricCompareArtifact | JsonStateArtifact | RichVisualArtifact;
  readonly role: ArtifactRole;
}

export type ArtifactRole = "input" | "intermediate" | "output";

export type ArtifactType = "source_manifest" | "text_provenance" | "code_gate" | "hitl_decision" | "table_delta" | "metric_compare" | "json_state" | "rich_visual";

export interface AstCheckResult {
  readonly check_id: string;
  readonly message: string;
  readonly passed: boolean;
  readonly rule_name: string;
  readonly severity: CheckSeverity;
}

export type AuthMode = "obo_rls" | "service_principal" | "local_synthetic" | "anonymous_blocked";

export interface BaseGeneratorSpec {
  readonly parameters?: Readonly<Record<string, string | number | boolean>>;
  readonly seed?: number | null;
  readonly tool: string;
  readonly version: string;
}

export type ChartHint = "bar_pair" | "partition_bars" | "grid_skip" | "gauge";

export type CheckSeverity = "info" | "warn" | "error";

export interface CodeGateArtifact {
  readonly artifact_type: "code_gate";
  readonly ast_checks: readonly AstCheckResult[];
  readonly code_text: string;
  readonly display_meta?: Readonly<Record<string, string | number | boolean>>;
  readonly execution_summary: ExecutionSummary;
  readonly language: CodeLanguage;
  readonly operator_highlights?: readonly OperatorHighlight[];
}

export type CodeLanguage = "sql" | "python" | "json_tool" | "spark_plan";

export type ColumnValueType = "string" | "integer" | "float" | "boolean" | "decimal_str" | "timestamp_utc" | "suppressed";

export interface DeepLinks {
  readonly mlflow_url?: string | null;
  readonly phoenix_url?: string | null;
}

export interface DeterministicRuleEval {
  readonly computed_value: string | number | boolean;
  readonly expression_label: string;
  readonly inputs: Readonly<Record<string, string | number | boolean>>;
  readonly passed: boolean;
  readonly rule_id: string;
  readonly rule_name: string;
  readonly threshold: string | number | boolean;
}

export interface DiffHighlight {
  readonly after_value: string;
  readonly before_value: string;
  readonly column: string;
  readonly delta_value: string;
  readonly is_parity_pass: boolean;
  readonly metric_label: string;
}

export interface EdgeTraversedPayload {
  readonly condition_label?: string | null;
  readonly display_meta?: Readonly<Record<string, string | number | boolean>>;
  readonly edge_id: string;
  readonly event_name: "glassbox.edge.traversed";
  readonly iteration: number;
  readonly latency_ms?: number | null;
  readonly source_node_id: string;
  readonly target_node_id: string;
}

export interface EngineTelemetry {
  readonly delta_commit_version?: number | null;
  readonly delta_files_scanned?: number | null;
  readonly delta_files_skipped?: number | null;
  readonly disk_spill_bytes?: number | null;
  readonly output_checksum_match?: boolean | null;
  readonly shuffle_read_bytes?: number | null;
  readonly shuffle_write_bytes?: number | null;
}

export type ExecutionStatus = "passed" | "blocked" | "warning";

export interface ExecutionSummary {
  readonly duration_ms?: number | null;
  readonly engine: string;
  readonly rows_affected?: number | null;
  readonly status: ExecutionStatus;
  readonly summary: string;
}

export type FindingPolarity = "supports" | "contradicts" | "absent";

export type GlassboxEventName = "glassbox.topology.declared" | "glassbox.origin.manifest" | "glassbox.edge.traversed" | "glassbox.guardrail.evaluated" | "glassbox.artifact.emitted";

export interface GlassboxMetadata {
  readonly access_context: AccessContext;
  readonly display_meta?: Readonly<Record<string, string | number | boolean>>;
  readonly emitted_at: string;
  readonly iteration?: number;
  readonly lens_hint?: LensHint;
  readonly lineage_keys?: Readonly<Record<string, string>>;
  readonly node_id: string;
  readonly repo_id: string;
  readonly schema_version: "glassbox.v1.1";
  readonly stage: StageType;
  readonly telemetry?: TelemetryPointers;
}

export interface GlassboxRuntimeConfig {
  readonly host?: "127.0.0.1" | "localhost";
  readonly max_bundle_bytes?: number;
  readonly max_sample_rows?: number;
  readonly mlflow_uri?: string;
  readonly phoenix_uri?: string;
  readonly port?: number;
}

export interface GuardrailEvaluatedPayload {
  readonly business_message: string;
  readonly display_meta?: Readonly<Record<string, string | number | boolean>>;
  readonly event_name: "glassbox.guardrail.evaluated";
  readonly evidence_refs?: readonly string[];
  readonly gate_id: string;
  readonly gate_name: string;
  readonly rule_category: RuleCategory;
  readonly technical_detail: string;
  readonly verdict: GuardrailOutcome;
}

export type GuardrailOutcome = "pass" | "warn" | "block" | "escalate";

export type HitlAction = "APPROVE" | "REQUEST_MORE_INFO" | "ESCALATE_CLINICAL_DIRECTOR" | "HUMAN_DENY_WITH_RATIONALE";

export interface HitlDecisionArtifact {
  readonly artifact_type: "hitl_decision";
  readonly autonomous_denial_blocked: boolean;
  readonly available_actions: readonly HitlAction[];
  readonly display_meta?: Readonly<Record<string, string | number | boolean>>;
  readonly disposition: HitlDisposition;
  readonly evidence_refs: readonly string[];
  readonly gate_title: string;
  readonly rationale_summary: string;
  readonly reason_code: string;
  readonly resolution?: HitlResolution | null;
  readonly subject_id: string;
}

export type HitlDisposition = "APPROVE_CANDIDATE" | "DENY_CANDIDATE" | "ESCALATE_HUMAN";

export interface HitlResolution {
  readonly action: HitlAction;
  readonly rationale: string;
  readonly resolved_at: string;
  readonly resolved_by: string;
}

export interface IntakeQualityGate {
  readonly checked_records: number;
  readonly details?: string | null;
  readonly failed_records: number;
  readonly gate_id: string;
  readonly gate_name: string;
  readonly passed: boolean;
}

export interface JsonPatchOperation {
  readonly from?: string | null;
  readonly op: Rfc6902Op;
  readonly path: string;
  readonly value?: unknown;
}

export interface JsonStateArtifact {
  readonly artifact_type: "json_state";
  readonly before_state?: Readonly<Record<string, unknown>> | null;
  readonly changed_keys: readonly string[];
  readonly display_meta?: Readonly<Record<string, string | number | boolean>>;
  readonly patch_rfc6902: readonly JsonPatchOperation[];
  readonly state_scope: string;
}

export type KpiTone = "neutral" | "positive" | "warning" | "critical";

export type LensHint = "business" | "developer" | "both";

export interface MetricCompareArtifact {
  readonly artifact_type: "metric_compare";
  readonly baseline: MetricPoint;
  readonly chart_hint: ChartHint;
  readonly comparison_title: string;
  readonly current: MetricPoint;
  readonly delta_badge: string;
  readonly display_meta?: Readonly<Record<string, string | number | boolean>>;
  readonly engine_telemetry?: EngineTelemetry | null;
  readonly unit: string;
}

export interface MetricPoint {
  readonly label: string;
  readonly value: string | number;
  readonly value_type: MetricValueType;
}

export type MetricValueType = "decimal_str" | "float" | "integer";

export type NodeKind = "source" | "transform" | "agent" | "guardrail" | "hitl" | "sink";

export interface OperatorHighlight {
  readonly line_end: number;
  readonly line_start: number;
  readonly note: string;
  readonly operator: string;
  readonly severity?: CheckSeverity;
}

export interface OriginManifestPayload {
  readonly artifact_id: string;
  readonly event_name: "glassbox.origin.manifest";
  readonly manifest: SourceManifestArtifact;
}

export interface ParityChecksum {
  readonly candidate_sha256: string;
  readonly matched: boolean;
  readonly reference_sha256: string;
}

export type PipelineMode = "agentic" | "etl" | "hybrid";

export interface PrepEnrichmentStep {
  readonly description: string;
  readonly name: string;
  readonly record_count_out?: number | null;
  readonly step_id: string;
}

export interface ProvenanceFinding {
  readonly citations?: readonly TextCitation[];
  readonly claim: string;
  readonly finding_id: string;
  readonly polarity: FindingPolarity;
}

export interface RawEntitySnapshot {
  readonly columns: readonly TableColumnSchema[];
  readonly lineage_key_field: string;
  readonly primary_key: string;
  readonly sample_rows?: readonly (Readonly<Record<string, string | number | boolean | null>>)[];
  readonly table_name: string;
  readonly total_rows: number;
}

export type Rfc6902Op = "add" | "remove" | "replace" | "move" | "copy" | "test";

export interface RichVisualArtifact {
  readonly artifact_type: "rich_visual";
  readonly caption: string;
  readonly display_meta?: Readonly<Record<string, string | number | boolean>>;
  readonly renderer: VisualRenderer;
  readonly spec: Readonly<Record<string, unknown>> | string;
  readonly summary_kpis?: readonly SummaryKpi[];
}

export type RuleCategory = "phi_safety" | "sql_ast" | "rls_policy" | "dqd" | "clinical_policy" | "parity";

export type SnapshotSide = "before" | "after";

export interface SourceDocument {
  readonly author_role: string;
  readonly authored_at?: string | null;
  readonly doc_id: string;
  readonly phi_scrub_version: string;
  readonly text?: string | null;
  readonly text_sha256: string;
  readonly title: string;
}

export interface SourceManifestArtifact {
  readonly artifact_type: "source_manifest";
  readonly base_generator: BaseGeneratorSpec;
  readonly display_meta?: Readonly<Record<string, string | number | boolean>>;
  readonly intake_quality_gates?: readonly IntakeQualityGate[];
  readonly policy_corpus_refs?: readonly string[];
  readonly prep_enrichment_chain?: readonly PrepEnrichmentStep[];
  readonly raw_entity_snapshots?: readonly RawEntitySnapshot[];
  readonly zero_phi_attestation: ZeroPhiAttestation;
}

export type StageType = "origin" | "bronze" | "silver" | "gold" | "agent" | "guardrail" | "hitl" | "serving";

export interface SummaryKpi {
  readonly label: string;
  readonly tone?: KpiTone;
  readonly unit?: string | null;
  readonly value: string;
}

export interface SuppressedCell {
  readonly column: string;
  readonly display_value: "<10 (Suppressed)";
  readonly policy_code: string;
  readonly row_index: number;
  readonly snapshot?: SnapshotSide;
}

export interface TableColumnSchema {
  readonly description?: string | null;
  readonly name: string;
  readonly nullable?: boolean;
  readonly value_type: ColumnValueType;
}

export interface TableDeltaArtifact {
  readonly after: TableSnapshot;
  readonly artifact_type: "table_delta";
  readonly before: TableSnapshot;
  readonly diff_highlights?: readonly DiffHighlight[];
  readonly display_meta?: Readonly<Record<string, string | number | boolean>>;
  readonly parity_checksum: ParityChecksum;
  readonly suppressed_cells?: readonly SuppressedCell[];
  readonly table_name: string;
}

export interface TableSnapshot {
  readonly columns: readonly TableColumnSchema[];
  readonly label: string;
  readonly null_rate: number;
  readonly row_count: number;
  readonly sample_rows?: readonly (Readonly<Record<string, string | number | boolean | null>>)[];
}

export interface TelemetryPointers {
  readonly deep_links?: DeepLinks;
  readonly gen_ai_operation?: string | null;
  readonly latency_ms?: number | null;
  readonly mlflow_trace_id?: string | null;
  readonly otel_span_id?: string | null;
  readonly otel_trace_id?: string | null;
  readonly token_usage?: TokenUsage | null;
}

export interface TextCitation {
  readonly char_end: number;
  readonly char_start: number;
  readonly doc_id: string;
  readonly excerpt: string;
}

export interface TextProvenanceArtifact {
  readonly artifact_type: "text_provenance";
  readonly deterministic_rule_eval?: DeterministicRuleEval | null;
  readonly display_meta?: Readonly<Record<string, string | number | boolean>>;
  readonly findings: readonly ProvenanceFinding[];
  readonly grounding_verified: boolean;
  readonly source_docs: readonly SourceDocument[];
}

export interface TokenUsage {
  readonly completion_tokens: number;
  readonly prompt_tokens: number;
  readonly total_tokens: number;
}

export interface TopologyDeclaredPayload {
  readonly event_name: "glassbox.topology.declared";
  readonly topology: TopologySpec;
}

export interface TopologyEdge {
  readonly condition?: string | null;
  readonly edge_id: string;
  readonly is_cyclic?: boolean;
  readonly label?: string | null;
  readonly source: string;
  readonly target: string;
}

export interface TopologyNode {
  readonly description?: string | null;
  readonly display_meta?: Readonly<Record<string, string | number | boolean>>;
  readonly kind: NodeKind;
  readonly label: string;
  readonly node_id: string;
  readonly stage: StageType;
}

export interface TopologySpec {
  readonly declares_synthetic_origin?: boolean;
  readonly edges?: readonly TopologyEdge[];
  readonly nodes: readonly TopologyNode[];
  readonly pipeline_mode: PipelineMode;
  readonly topology_id: string;
}

export interface TraceBundleReceipt {
  readonly artifact_types_present?: readonly ArtifactType[];
  readonly byte_size: number;
  readonly event_count: number;
  readonly is_synthetic_verified: boolean;
  readonly passed: boolean;
  readonly schema_version: "glassbox.v1.1";
  readonly sha256?: string | null;
  readonly trace_path: string;
  readonly validated_at?: string | null;
  readonly within_2mb_budget: boolean;
  readonly zero_host_path_leaks: boolean;
  readonly zero_secret_violations: boolean;
}

export type VisualRenderer = "plotly_json" | "geojson_map" | "markdown_table";

export interface ZeroPhiAttestation {
  readonly badge_label: string;
  readonly is_synthetic: boolean;
  readonly verified_by: string;
}

export type GlassboxArtifact = SourceManifestArtifact | TextProvenanceArtifact | CodeGateArtifact | HitlDecisionArtifact | TableDeltaArtifact | MetricCompareArtifact | JsonStateArtifact | RichVisualArtifact;

export type GlassboxCustomEventPayload = TopologyDeclaredPayload | OriginManifestPayload | EdgeTraversedPayload | GuardrailEvaluatedPayload | ArtifactEmittedPayload;

export interface GlassboxEventMetadataEnvelope {
  readonly glassbox?: GlassboxMetadata;
  readonly [key: string]: unknown;
}

export interface GlassboxAgUiEvent {
  readonly type: string;
  readonly timestamp?: number;
  readonly rawEvent?: unknown;
  readonly metadata?: GlassboxEventMetadataEnvelope;
  readonly name?: GlassboxEventName | string;
  readonly value?: GlassboxCustomEventPayload | unknown;
  readonly [key: string]: unknown;
}
