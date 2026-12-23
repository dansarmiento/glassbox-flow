"""AST-pure C3-C7 artifact contracts and 5 AG-UI 1.0 custom event payloads (glassbox.v1.1).

AST-Pure Leaf Law: imports ONLY Python 3.12 stdlib, pydantic v2, and src.contracts.schemas.
"""

from __future__ import annotations

import hashlib
from enum import StrEnum
from typing import Annotated, Any, Final, Literal

from pydantic import (
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

from src.contracts.schemas import (
    MAX_SAMPLE_ROWS,
    SUPPRESSED_CELL_MARKER,
    ArtifactRole,
    ArtifactType,
    ColumnValueType,
    DisplayMeta,
    FiniteFloat,
    FrozenContractModel,
    GlassboxEventName,
    GuardrailOutcome,
    NonBoolInt,
    RuleCategory,
    ScalarCell,
    Sha256Hex,
    TableColumnSchema,
    TopologySpec,
    UtcDatetime,
    validate_decimal_str,
)

_FORBIDDEN_AUTONOMOUS_ACTORS: Final[frozenset[str]] = frozenset(
    {"agent", "auto", "autonomous", "bot", "llm", "model", "system"}
)


def _validate_snapshot_columns_and_cells(
    *,
    owner_kind: str,
    owner_label: str,
    columns: list[TableColumnSchema],
    sample_rows: list[dict[str, ScalarCell]],
) -> None:
    """Enforce unique column names, strict decimal_str cells, and non-bool numeric cells."""
    col_types: dict[str, ColumnValueType] = {}
    for col in columns:
        if col.name in col_types:
            raise ValueError(f"Duplicate column name {col.name!r} in {owner_kind}.")
        col_types[col.name] = col.value_type

    decimal_cols = {
        name for name, vtype in col_types.items() if vtype == ColumnValueType.DECIMAL_STR
    }
    numeric_cols = {
        name
        for name, vtype in col_types.items()
        if vtype in {ColumnValueType.INTEGER, ColumnValueType.FLOAT}
    }

    for row_idx, row in enumerate(sample_rows):
        for col_name in decimal_cols:
            cell = row.get(col_name)
            if cell is None or cell == SUPPRESSED_CELL_MARKER:
                continue
            try:
                validate_decimal_str(cell)
            except ValueError as exc:
                raise ValueError(
                    f"{owner_kind} {owner_label!r} row[{row_idx}][{col_name!r}] "
                    f"violates value_type='decimal_str': {exc}"
                ) from exc
        for col_name in numeric_cols:
            cell = row.get(col_name)
            if isinstance(cell, bool):
                raise ValueError(
                    f"{owner_kind} {owner_label!r} row[{row_idx}][{col_name!r}] "
                    f"must not use a boolean for value_type={col_types[col_name].value!r}."
                )


class ArtifactBase(FrozenContractModel):
    """Shared immutable base for all 8 C3-C7 artifact payloads."""

    display_meta: DisplayMeta = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# C3: SourceManifestArtifact
# ---------------------------------------------------------------------------


class ZeroPhiAttestation(FrozenContractModel):
    """Synthetic provenance attestation (is_synthetic is bool so M1 can test False rejection)."""

    is_synthetic: bool
    verified_by: str = Field(min_length=1)
    badge_label: str = Field(min_length=1)


class BaseGeneratorSpec(FrozenContractModel):
    """Generator metadata for Stage 0 synthetic data origin."""

    tool: str = Field(min_length=1)
    version: str = Field(min_length=1)
    seed: NonBoolInt | None = None
    parameters: dict[str, str | int | FiniteFloat | bool] = Field(default_factory=dict)


class PrepEnrichmentStep(FrozenContractModel):
    """Single preprocessing or enrichment step in Stage 0 provenance."""

    step_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    record_count_out: NonBoolInt | None = Field(default=None, ge=0)


class IntakeQualityGate(FrozenContractModel):
    """Intake DQD or structural gate recorded at Stage 0."""

    gate_id: str = Field(min_length=1)
    gate_name: str = Field(min_length=1)
    passed: bool
    checked_records: NonBoolInt = Field(ge=0)
    failed_records: NonBoolInt = Field(ge=0)
    details: str | None = None


class RawEntitySnapshot(FrozenContractModel):
    """Bounded Stage 0 entity sample (<= 25 sample_rows)."""

    table_name: str = Field(min_length=1)
    primary_key: str = Field(min_length=1)
    lineage_key_field: str = Field(min_length=1)
    total_rows: NonBoolInt = Field(ge=0)
    columns: list[TableColumnSchema] = Field(min_length=1)
    sample_rows: list[dict[str, ScalarCell]] = Field(
        default_factory=list,
        max_length=MAX_SAMPLE_ROWS,
    )

    @model_validator(mode="after")
    def _validate_columns_and_decimal_cells(self) -> RawEntitySnapshot:
        _validate_snapshot_columns_and_cells(
            owner_kind="RawEntitySnapshot",
            owner_label=self.table_name,
            columns=self.columns,
            sample_rows=self.sample_rows,
        )
        return self


class SourceManifestArtifact(ArtifactBase):
    """C3: Stage 0 origin provenance, quality gates, and bounded raw snapshots."""

    artifact_type: Literal[ArtifactType.SOURCE_MANIFEST] = ArtifactType.SOURCE_MANIFEST
    zero_phi_attestation: ZeroPhiAttestation
    base_generator: BaseGeneratorSpec
    prep_enrichment_chain: list[PrepEnrichmentStep] = Field(default_factory=list)
    intake_quality_gates: list[IntakeQualityGate] = Field(default_factory=list)
    raw_entity_snapshots: list[RawEntitySnapshot] = Field(default_factory=list)
    policy_corpus_refs: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# C4: TextProvenanceArtifact
# ---------------------------------------------------------------------------


class FindingPolarity(StrEnum):
    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    ABSENT = "absent"


class SourceDocument(FrozenContractModel):
    """Scrubbed source document with SHA-256 hash and optional inline text."""

    doc_id: str = Field(min_length=1)
    author_role: str = Field(min_length=1)
    title: str = Field(min_length=1)
    text_sha256: Sha256Hex
    phi_scrub_version: str = Field(min_length=1)
    text: str | None = None
    authored_at: UtcDatetime | None = None


class TextCitation(FrozenContractModel):
    """Character-offset citation grounding a claim inside a SourceDocument."""

    doc_id: str = Field(min_length=1)
    char_start: NonBoolInt = Field(ge=0)
    char_end: NonBoolInt = Field(gt=0)
    excerpt: str = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_span(self) -> TextCitation:
        if self.char_start >= self.char_end:
            raise ValueError("TextCitation requires char_start < char_end.")
        return self


class ProvenanceFinding(FrozenContractModel):
    """Extracted clinical or policy finding with polarity and character-offset citations."""

    finding_id: str = Field(min_length=1)
    claim: str = Field(min_length=1)
    polarity: FindingPolarity
    citations: list[TextCitation] = Field(default_factory=list)


class DeterministicRuleEval(FrozenContractModel):
    """Zero-Math deterministic rule evaluation (e.g., elapsed-day therapy duration)."""

    rule_id: str = Field(min_length=1)
    rule_name: str = Field(min_length=1)
    expression_label: str = Field(min_length=1)
    inputs: dict[str, str | int | bool]
    computed_value: str | int | bool
    threshold: str | int | bool
    passed: bool


class TextProvenanceArtifact(ArtifactBase):
    """C4: Multi-author text grounding with SHA-256 + character-offset verification."""

    artifact_type: Literal[ArtifactType.TEXT_PROVENANCE] = ArtifactType.TEXT_PROVENANCE
    source_docs: list[SourceDocument] = Field(min_length=1)
    findings: list[ProvenanceFinding] = Field(min_length=1)
    grounding_verified: bool
    deterministic_rule_eval: DeterministicRuleEval | None = None

    @model_validator(mode="after")
    def _verify_grounding(self) -> TextProvenanceArtifact:
        docs_by_id: dict[str, SourceDocument] = {}
        for doc in self.source_docs:
            if doc.doc_id in docs_by_id:
                raise ValueError(f"Duplicate source_doc doc_id: {doc.doc_id!r}.")
            if doc.text is not None:
                actual_sha = hashlib.sha256(doc.text.encode("utf-8")).hexdigest()
                if actual_sha != doc.text_sha256:
                    raise ValueError(
                        f"SourceDocument {doc.doc_id!r} text_sha256 mismatch: "
                        f"expected {doc.text_sha256}, got {actual_sha}."
                    )
            docs_by_id[doc.doc_id] = doc

        for finding in self.findings:
            if (
                self.grounding_verified
                and finding.polarity in {FindingPolarity.SUPPORTS, FindingPolarity.CONTRADICTS}
                and not finding.citations
            ):
                raise ValueError(
                    f"Finding {finding.finding_id!r} with polarity={finding.polarity.value!r} "
                    "requires at least one citation when grounding_verified=True."
                )
            for citation in finding.citations:
                doc = docs_by_id.get(citation.doc_id)
                if doc is None:
                    raise ValueError(f"Citation references unknown doc_id {citation.doc_id!r}.")
                if doc.text is not None:
                    if citation.char_end > len(doc.text):
                        raise ValueError(
                            f"Citation char_end ({citation.char_end}) exceeds length "
                            f"({len(doc.text)}) of doc {doc.doc_id!r}."
                        )
                    actual_slice = doc.text[citation.char_start : citation.char_end]
                    if actual_slice != citation.excerpt:
                        raise ValueError(
                            f"Citation excerpt mismatch in doc {doc.doc_id!r} at "
                            f"[{citation.char_start}:{citation.char_end}]: "
                            f"expected {citation.excerpt!r}, got {actual_slice!r}."
                        )
        return self


# ---------------------------------------------------------------------------
# C5: CodeGateArtifact & HitlDecisionArtifact
# ---------------------------------------------------------------------------


class CodeLanguage(StrEnum):
    SQL = "sql"
    PYTHON = "python"
    JSON_TOOL = "json_tool"
    SPARK_PLAN = "spark_plan"


class CheckSeverity(StrEnum):
    INFO = "info"
    WARN = "warn"
    ERROR = "error"


class ExecutionStatus(StrEnum):
    PASSED = "passed"
    BLOCKED = "blocked"
    WARNING = "warning"


class AstCheckResult(FrozenContractModel):
    """Single static or policy check result over code, SQL, tool JSON, or Spark EXPLAIN."""

    check_id: str = Field(min_length=1)
    rule_name: str = Field(min_length=1)
    passed: bool
    severity: CheckSeverity
    message: str = Field(min_length=1)


class OperatorHighlight(FrozenContractModel):
    """Line-range operator highlight for SQL/Spark EXPLAIN/tool payloads."""

    line_start: NonBoolInt = Field(ge=1)
    line_end: NonBoolInt = Field(ge=1)
    operator: str = Field(min_length=1)
    note: str = Field(min_length=1)
    severity: CheckSeverity = CheckSeverity.INFO

    @model_validator(mode="after")
    def _validate_lines(self) -> OperatorHighlight:
        if self.line_end < self.line_start:
            raise ValueError("OperatorHighlight requires line_end >= line_start.")
        return self


class ExecutionSummary(FrozenContractModel):
    """Execution status summary for C5 CodeGateArtifact."""

    status: ExecutionStatus
    engine: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    duration_ms: FiniteFloat | None = Field(default=None, ge=0.0)
    rows_affected: NonBoolInt | None = Field(default=None, ge=0)


class CodeGateArtifact(ArtifactBase):
    """C5: Verified SQL, Python, JSON tool call, or Spark EXPLAIN FORMATTED gate."""

    artifact_type: Literal[ArtifactType.CODE_GATE] = ArtifactType.CODE_GATE
    language: CodeLanguage
    code_text: str = Field(min_length=1)
    ast_checks: list[AstCheckResult] = Field(min_length=1)
    operator_highlights: list[OperatorHighlight] = Field(default_factory=list)
    execution_summary: ExecutionSummary


class HitlDisposition(StrEnum):
    """Non-autonomous HITL dispositions (autonomous final DENIED is structurally impossible)."""

    APPROVE_CANDIDATE = "APPROVE_CANDIDATE"
    DENY_CANDIDATE = "DENY_CANDIDATE"
    ESCALATE_HUMAN = "ESCALATE_HUMAN"


class HitlAction(StrEnum):
    APPROVE = "APPROVE"
    REQUEST_MORE_INFO = "REQUEST_MORE_INFO"
    ESCALATE_CLINICAL_DIRECTOR = "ESCALATE_CLINICAL_DIRECTOR"
    HUMAN_DENY_WITH_RATIONALE = "HUMAN_DENY_WITH_RATIONALE"


class HitlResolution(FrozenContractModel):
    """Human-authored resolution attached once a clinician/reviewer acts on a HITL gate."""

    resolved_by: str = Field(min_length=1)
    action: HitlAction
    rationale: str = Field(min_length=1)
    resolved_at: UtcDatetime

    @model_validator(mode="after")
    def _require_human_resolver(self) -> HitlResolution:
        normalized = self.resolved_by.strip().lower()
        if normalized in _FORBIDDEN_AUTONOMOUS_ACTORS or normalized.startswith("agent:"):
            raise ValueError(
                "HitlResolution.resolved_by must identify a human reviewer "
                f"(got {self.resolved_by!r})."
            )
        return self


class HitlDecisionArtifact(ArtifactBase):
    """C5: Human-in-the-loop gate preventing autonomous final denials."""

    artifact_type: Literal[ArtifactType.HITL_DECISION] = ArtifactType.HITL_DECISION
    gate_title: str = Field(min_length=1)
    subject_id: str = Field(min_length=1)
    disposition: HitlDisposition
    autonomous_denial_blocked: bool
    reason_code: str = Field(min_length=1)
    rationale_summary: str = Field(min_length=1)
    evidence_refs: list[str] = Field(min_length=1)
    available_actions: list[HitlAction] = Field(min_length=1)
    resolution: HitlResolution | None = None

    @model_validator(mode="after")
    def _enforce_no_autonomous_denial(self) -> HitlDecisionArtifact:
        if (
            self.disposition == HitlDisposition.DENY_CANDIDATE
            and not self.autonomous_denial_blocked
        ):
            raise ValueError(
                "HitlDecisionArtifact with disposition='DENY_CANDIDATE' requires "
                "autonomous_denial_blocked=True."
            )
        return self


# ---------------------------------------------------------------------------
# C6: TableDeltaArtifact
# ---------------------------------------------------------------------------


class SnapshotSide(StrEnum):
    BEFORE = "before"
    AFTER = "after"


class TableSnapshot(FrozenContractModel):
    """Before/after table statistics, columns (never shadowing BaseModel.schema), and <=25 rows."""

    label: str = Field(min_length=1)
    row_count: NonBoolInt = Field(ge=0)
    null_rate: FiniteFloat = Field(ge=0.0, le=1.0)
    columns: list[TableColumnSchema] = Field(min_length=1)
    sample_rows: list[dict[str, ScalarCell]] = Field(
        default_factory=list,
        max_length=MAX_SAMPLE_ROWS,
    )

    @model_validator(mode="after")
    def _validate_columns_and_decimal_cells(self) -> TableSnapshot:
        _validate_snapshot_columns_and_cells(
            owner_kind="TableSnapshot",
            owner_label=self.label,
            columns=self.columns,
            sample_rows=self.sample_rows,
        )
        return self


class ParityChecksum(FrozenContractModel):
    """Reference vs candidate SHA-256 parity receipt for C6 TableDeltaArtifact."""

    reference_sha256: Sha256Hex
    candidate_sha256: Sha256Hex
    matched: bool

    @model_validator(mode="after")
    def _validate_match(self) -> ParityChecksum:
        expected = self.reference_sha256 == self.candidate_sha256
        if self.matched != expected:
            raise ValueError(
                f"ParityChecksum.matched ({self.matched}) disagrees with "
                f"SHA-256 equality ({expected})."
            )
        return self


class SuppressedCell(FrozenContractModel):
    """Small-cell privacy suppression pointer (<10 (Suppressed))."""

    snapshot: SnapshotSide = SnapshotSide.AFTER
    row_index: NonBoolInt = Field(ge=0)
    column: str = Field(min_length=1)
    display_value: Literal["<10 (Suppressed)"] = SUPPRESSED_CELL_MARKER
    policy_code: str = Field(min_length=1)


class DiffHighlight(FrozenContractModel):
    """Summary parity or delta highlight on a C6 TableDeltaArtifact."""

    column: str = Field(min_length=1)
    metric_label: str = Field(min_length=1)
    before_value: str
    after_value: str
    delta_value: str
    is_parity_pass: bool


class TableDeltaArtifact(ArtifactBase):
    """C6: Before/after table parity delta with strict decimal_str and small-cell suppression."""

    artifact_type: Literal[ArtifactType.TABLE_DELTA] = ArtifactType.TABLE_DELTA
    table_name: str = Field(min_length=1)
    before: TableSnapshot
    after: TableSnapshot
    parity_checksum: ParityChecksum
    suppressed_cells: list[SuppressedCell] = Field(default_factory=list)
    diff_highlights: list[DiffHighlight] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_suppressed_cells(self) -> TableDeltaArtifact:
        for cell in self.suppressed_cells:
            snap = self.before if cell.snapshot == SnapshotSide.BEFORE else self.after
            if cell.row_index >= len(snap.sample_rows):
                raise ValueError(
                    f"SuppressedCell row_index={cell.row_index} out of bounds for "
                    f"{cell.snapshot.value} snapshot ({len(snap.sample_rows)} sample rows)."
                )
            row = snap.sample_rows[cell.row_index]
            if row.get(cell.column) != SUPPRESSED_CELL_MARKER:
                raise ValueError(
                    f"SuppressedCell {cell.snapshot.value}[{cell.row_index}][{cell.column!r}] "
                    f"must contain {SUPPRESSED_CELL_MARKER!r} (got {row.get(cell.column)!r})."
                )
        return self


# ---------------------------------------------------------------------------
# C7: MetricCompareArtifact, JsonStateArtifact, RichVisualArtifact
# ---------------------------------------------------------------------------


class ChartHint(StrEnum):
    BAR_PAIR = "bar_pair"
    PARTITION_BARS = "partition_bars"
    GRID_SKIP = "grid_skip"
    GAUGE = "gauge"


class MetricValueType(StrEnum):
    DECIMAL_STR = "decimal_str"
    FLOAT = "float"
    INTEGER = "integer"


class MetricPoint(FrozenContractModel):
    """Single baseline or current metric measurement with strict value_type enforcement."""

    label: str = Field(min_length=1)
    value: str | NonBoolInt | FiniteFloat
    value_type: MetricValueType

    @field_validator("value", mode="before")
    @classmethod
    def _reject_bool_value(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("MetricPoint.value must not be a boolean.")
        return value

    @model_validator(mode="after")
    def _validate_typed_value(self) -> MetricPoint:
        if isinstance(self.value, bool):
            raise ValueError("MetricPoint.value must not be a boolean.")
        if self.value_type == MetricValueType.DECIMAL_STR:
            validate_decimal_str(self.value)
        elif self.value_type == MetricValueType.INTEGER:
            if not isinstance(self.value, int):
                raise ValueError("MetricPoint with value_type='integer' requires an int value.")
        elif self.value_type == MetricValueType.FLOAT and isinstance(self.value, str):
            raise ValueError("MetricPoint with value_type='float' requires a numeric value.")
        return self


class EngineTelemetry(FrozenContractModel):
    """Optional Spark / Delta Lake engine counters for C7 MetricCompareArtifact."""

    shuffle_read_bytes: NonBoolInt | None = Field(default=None, ge=0)
    shuffle_write_bytes: NonBoolInt | None = Field(default=None, ge=0)
    disk_spill_bytes: NonBoolInt | None = Field(default=None, ge=0)
    delta_files_scanned: NonBoolInt | None = Field(default=None, ge=0)
    delta_files_skipped: NonBoolInt | None = Field(default=None, ge=0)
    delta_commit_version: NonBoolInt | None = Field(default=None, ge=0)
    output_checksum_match: bool | None = None


class MetricCompareArtifact(ArtifactBase):
    """C7: Baseline vs current metric comparison with decimal_str and engine telemetry."""

    artifact_type: Literal[ArtifactType.METRIC_COMPARE] = ArtifactType.METRIC_COMPARE
    comparison_title: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    baseline: MetricPoint
    current: MetricPoint
    delta_badge: str = Field(min_length=1)
    chart_hint: ChartHint
    engine_telemetry: EngineTelemetry | None = None


class Rfc6902Op(StrEnum):
    ADD = "add"
    REMOVE = "remove"
    REPLACE = "replace"
    MOVE = "move"
    COPY = "copy"
    TEST = "test"


class JsonPatchOperation(FrozenContractModel):
    """Single RFC 6902 JSON Patch operation."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        populate_by_name=True,
        serialize_by_alias=True,
    )

    op: Rfc6902Op
    path: str = Field(pattern=r"^/.*")
    value: Any = None
    from_path: str | None = Field(default=None, alias="from")

    @model_validator(mode="after")
    def _validate_from_path(self) -> JsonPatchOperation:
        if self.op in {Rfc6902Op.MOVE, Rfc6902Op.COPY} and (
            self.from_path is None or not self.from_path.startswith("/")
        ):
            raise ValueError(f"RFC 6902 op={self.op.value!r} requires a '/'-prefixed 'from' path.")
        return self

    @model_serializer(mode="wrap")
    def _serialize_rfc6902(self, handler: SerializerFunctionWrapHandler):
        # Unannotated return preserves full Pydantic serialization JSON Schema.
        data = handler(self)
        if isinstance(data, dict):
            if "from_path" in data:
                data["from"] = data.pop("from_path")
            if data.get("from") is None:
                data.pop("from", None)
            if (
                self.op in {Rfc6902Op.REMOVE, Rfc6902Op.MOVE, Rfc6902Op.COPY}
                and data.get("value") is None
            ):
                data.pop("value", None)
        return data


class JsonStateArtifact(ArtifactBase):
    """C7: RFC 6902 state delta inspection artifact (e.g., LangGraph state mutation)."""

    artifact_type: Literal[ArtifactType.JSON_STATE] = ArtifactType.JSON_STATE
    state_scope: str = Field(min_length=1)
    patch_rfc6902: list[JsonPatchOperation] = Field(min_length=1)
    changed_keys: list[str] = Field(min_length=1)
    before_state: dict[str, Any] | None = None


class VisualRenderer(StrEnum):
    PLOTLY_JSON = "plotly_json"
    GEOJSON_MAP = "geojson_map"
    MARKDOWN_TABLE = "markdown_table"


class KpiTone(StrEnum):
    NEUTRAL = "neutral"
    POSITIVE = "positive"
    WARNING = "warning"
    CRITICAL = "critical"


class SummaryKpi(FrozenContractModel):
    """KPI summary chip paired with a C7 RichVisualArtifact."""

    label: str = Field(min_length=1)
    value: str = Field(min_length=1)
    unit: str | None = None
    tone: KpiTone = KpiTone.NEUTRAL


class RichVisualArtifact(ArtifactBase):
    """C7: Declarative Plotly JSON, GeoJSON, or Markdown visual specification."""

    artifact_type: Literal[ArtifactType.RICH_VISUAL] = ArtifactType.RICH_VISUAL
    renderer: VisualRenderer
    spec: dict[str, Any] | str
    caption: str = Field(min_length=1)
    summary_kpis: list[SummaryKpi] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_spec_matches_renderer(self) -> RichVisualArtifact:
        if self.renderer in {VisualRenderer.PLOTLY_JSON, VisualRenderer.GEOJSON_MAP}:
            if not isinstance(self.spec, dict):
                raise ValueError(f"renderer={self.renderer.value!r} requires a JSON object spec.")
        elif self.renderer == VisualRenderer.MARKDOWN_TABLE and (
            not isinstance(self.spec, str) or not self.spec.strip()
        ):
            raise ValueError("renderer='markdown_table' requires a non-empty markdown string.")
        return self


# ---------------------------------------------------------------------------
# 8-Way Discriminated Artifact Union
# ---------------------------------------------------------------------------

GlassboxArtifact = Annotated[
    SourceManifestArtifact
    | TextProvenanceArtifact
    | CodeGateArtifact
    | HitlDecisionArtifact
    | TableDeltaArtifact
    | MetricCompareArtifact
    | JsonStateArtifact
    | RichVisualArtifact,
    Field(discriminator="artifact_type"),
]


# ---------------------------------------------------------------------------
# 5 AG-UI 1.0 CUSTOM Event Value Payloads
# (C1 GlassboxMetadata lives at BaseEvent.metadata["glassbox"])
# ---------------------------------------------------------------------------


class TopologyDeclaredPayload(FrozenContractModel):
    """CustomEvent.value for name='glassbox.topology.declared'."""

    event_name: Literal[GlassboxEventName.TOPOLOGY_DECLARED] = GlassboxEventName.TOPOLOGY_DECLARED
    topology: TopologySpec


class OriginManifestPayload(FrozenContractModel):
    """CustomEvent.value for name='glassbox.origin.manifest'."""

    event_name: Literal[GlassboxEventName.ORIGIN_MANIFEST] = GlassboxEventName.ORIGIN_MANIFEST
    artifact_id: str = Field(min_length=1)
    manifest: SourceManifestArtifact


class EdgeTraversedPayload(FrozenContractModel):
    """CustomEvent.value for name='glassbox.edge.traversed'."""

    event_name: Literal[GlassboxEventName.EDGE_TRAVERSED] = GlassboxEventName.EDGE_TRAVERSED
    edge_id: str = Field(min_length=1)
    source_node_id: str = Field(min_length=1)
    target_node_id: str = Field(min_length=1)
    iteration: NonBoolInt = Field(ge=1)
    condition_label: str | None = None
    latency_ms: FiniteFloat | None = Field(default=None, ge=0.0)
    display_meta: DisplayMeta = Field(default_factory=dict)


class GuardrailEvaluatedPayload(FrozenContractModel):
    """CustomEvent.value for name='glassbox.guardrail.evaluated'."""

    event_name: Literal[GlassboxEventName.GUARDRAIL_EVALUATED] = (
        GlassboxEventName.GUARDRAIL_EVALUATED
    )
    gate_id: str = Field(min_length=1)
    gate_name: str = Field(min_length=1)
    verdict: GuardrailOutcome
    rule_category: RuleCategory
    business_message: str = Field(min_length=1)
    technical_detail: str = Field(min_length=1)
    evidence_refs: list[str] = Field(default_factory=list)
    display_meta: DisplayMeta = Field(default_factory=dict)


class ArtifactEmittedPayload(FrozenContractModel):
    """CustomEvent.value for name='glassbox.artifact.emitted'."""

    event_name: Literal[GlassboxEventName.ARTIFACT_EMITTED] = GlassboxEventName.ARTIFACT_EMITTED
    artifact_id: str = Field(min_length=1)
    role: ArtifactRole
    artifact_type: ArtifactType
    business_caption: str = Field(min_length=1)
    dev_notes: str | None = None
    display_meta: DisplayMeta = Field(default_factory=dict)
    payload: GlassboxArtifact

    @model_validator(mode="after")
    def _validate_discriminator_alignment(self) -> ArtifactEmittedPayload:
        if self.artifact_type != self.payload.artifact_type:
            raise ValueError(
                f"ArtifactEmittedPayload.artifact_type ({self.artifact_type.value!r}) "
                f"does not match payload.artifact_type ({self.payload.artifact_type.value!r})."
            )
        return self


GlassboxCustomEventPayload = Annotated[
    TopologyDeclaredPayload
    | OriginManifestPayload
    | EdgeTraversedPayload
    | GuardrailEvaluatedPayload
    | ArtifactEmittedPayload,
    Field(discriminator="event_name"),
]
