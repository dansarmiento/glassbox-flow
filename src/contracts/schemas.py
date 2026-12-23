"""AST-pure frozen schemas for glassbox.v1.1 (C1, C2, C8, shared primitives, and enums).

AST-Pure Leaf Law: this module may import ONLY Python 3.12 stdlib and pydantic v2.
"""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Annotated, Final, Literal
from urllib.parse import urlparse

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, model_validator

SCHEMA_VERSION: Final[Literal["glassbox.v1.1"]] = "glassbox.v1.1"
MAX_BUNDLE_BYTES: Final[int] = 2_097_152
MAX_SAMPLE_ROWS: Final[int] = 25
MAX_DISPLAY_META_KEYS: Final[int] = 12
MAX_DISPLAY_META_STR_LEN: Final[int] = 120
BANNED_LEGACY_PORTS: Final[frozenset[int]] = frozenset({5000, 5432, 6006, 18080, 8080})
SUPPRESSED_CELL_MARKER: Final[Literal["<10 (Suppressed)"]] = "<10 (Suppressed)"

_DECIMAL_STR_RE: Final[re.Pattern[str]] = re.compile(r"^[+-]?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$")
_SHA256_HEX_RE: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{64}$")
_HOST_HOME_PREFIX: Final[str] = "/" + "Users" + "/"
_HOST_USER_PATH_RE: Final[re.Pattern[str]] = re.compile(
    r"(?<![A-Za-z0-9])" + re.escape(_HOST_HOME_PREFIX) + r"[A-Za-z0-9._-]+"
)
_SECRET_LEAK_RE: Final[re.Pattern[str]] = re.compile(
    r"(?:\bdapi[A-Fa-f0-9]{16,}\b"
    r"|(?i:\bbearer\s+[A-Za-z0-9._~+/=-]{16,})"
    r"|\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"
    r"|\b[A-Za-z][A-Za-z0-9+.-]*://[^\s/@:'\"`]*:[^\s/@'\"`]+@[^\s/'\"`]+)"
)


def _reject_bool_for_int(value: object) -> object:
    if isinstance(value, bool):
        raise ValueError("Boolean is not a valid integer.")
    return value


def _reject_bool_for_float(value: object) -> object:
    if isinstance(value, bool):
        raise ValueError("Boolean is not a valid finite float.")
    return value


def _validate_finite_float(value: float) -> float:
    if math.isnan(value) or math.isinf(value):
        raise ValueError("Float value must be finite (NaN and Inf are forbidden).")
    return value


def _validate_utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Datetime must be timezone-aware (UTC).")
    return value.astimezone(UTC)


def validate_decimal_str(value: object) -> str:
    """Validate a strict decimal string (no floats, currency symbols, commas, or exponents)."""
    if not isinstance(value, str):
        raise ValueError("decimal_str value must be a string, not a raw float or numeric literal.")
    if not _DECIMAL_STR_RE.match(value):
        raise ValueError(
            f"Invalid decimal_str {value!r}: expected canonical decimal digits "
            "without $, commas, or exponents."
        )
    try:
        dec = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"Unparseable decimal_str {value!r}.") from exc
    if not dec.is_finite():
        raise ValueError("decimal_str must be finite.")
    return value


def _validate_sha256_hex(value: str) -> str:
    if not _SHA256_HEX_RE.match(value):
        raise ValueError("Expected a 64-character lowercase hexadecimal SHA-256 digest.")
    return value


def _validate_display_meta(value: object) -> dict[str, str | int | bool]:
    if not isinstance(value, dict):
        raise ValueError("display_meta must be a mapping of str -> (str | int | bool).")
    if len(value) > MAX_DISPLAY_META_KEYS:
        raise ValueError(
            f"display_meta cannot exceed {MAX_DISPLAY_META_KEYS} keys (got {len(value)})."
        )
    validated: dict[str, str | int | bool] = {}
    for raw_key, raw_val in value.items():
        if not isinstance(raw_key, str) or not raw_key:
            raise ValueError("display_meta keys must be non-empty strings.")
        if isinstance(raw_val, (bool, int)):
            validated[raw_key] = raw_val
        elif isinstance(raw_val, str):
            if len(raw_val) > MAX_DISPLAY_META_STR_LEN:
                raise ValueError(
                    f"display_meta[{raw_key!r}] exceeds {MAX_DISPLAY_META_STR_LEN} characters."
                )
            if _HOST_USER_PATH_RE.search(raw_val) or _SECRET_LEAK_RE.search(raw_val):
                raise ValueError(
                    f"display_meta[{raw_key!r}] contains a prohibited host path or secret token."
                )
            validated[raw_key] = raw_val
        else:
            raise ValueError(
                f"display_meta[{raw_key!r}] must be str | int | bool "
                f"(got {type(raw_val).__name__})."
            )
    return validated


def validate_telemetry_url(url: str, *, field_name: str) -> str:
    """Validate a read-only telemetry URL against banned ports, credentials, and host paths."""
    if _HOST_USER_PATH_RE.search(url) or _SECRET_LEAK_RE.search(url):
        raise ValueError(f"{field_name} must not contain host user paths or secret tokens.")
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError(f"{field_name} must be a valid http(s) URL (got {url!r}).")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError(f"{field_name} must not embed credentials.")
    if parsed.port is not None and parsed.port in BANNED_LEGACY_PORTS:
        raise ValueError(
            f"{field_name} uses banned legacy port :{parsed.port} "
            f"(banned: {sorted(BANNED_LEGACY_PORTS)})."
        )
    return url


NonBoolInt = Annotated[int, BeforeValidator(_reject_bool_for_int)]
FiniteFloat = Annotated[
    float,
    BeforeValidator(_reject_bool_for_float),
    AfterValidator(_validate_finite_float),
]
UtcDatetime = Annotated[datetime, AfterValidator(_validate_utc_datetime)]
DecimalStr = Annotated[str, BeforeValidator(validate_decimal_str)]
Sha256Hex = Annotated[str, AfterValidator(_validate_sha256_hex)]
DisplayMetaValue = str | int | bool
DisplayMeta = Annotated[
    dict[str, DisplayMetaValue],
    BeforeValidator(_validate_display_meta),
]
ScalarCell = str | int | bool | FiniteFloat | None


class FrozenContractModel(BaseModel):
    """Strict immutable base model for every glassbox.v1.1 contract."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class PipelineMode(StrEnum):
    AGENTIC = "agentic"
    ETL = "etl"
    HYBRID = "hybrid"


class StageType(StrEnum):
    ORIGIN = "origin"
    BRONZE = "bronze"
    SILVER = "silver"
    GOLD = "gold"
    AGENT = "agent"
    GUARDRAIL = "guardrail"
    HITL = "hitl"
    SERVING = "serving"


class LensHint(StrEnum):
    BUSINESS = "business"
    DEVELOPER = "developer"
    BOTH = "both"


class NodeKind(StrEnum):
    """Reserved strictly for TopologyNode.kind (never used as an artifact discriminator)."""

    SOURCE = "source"
    TRANSFORM = "transform"
    AGENT = "agent"
    GUARDRAIL = "guardrail"
    HITL = "hitl"
    SINK = "sink"


class AuthMode(StrEnum):
    OBO_RLS = "obo_rls"
    SERVICE_PRINCIPAL = "service_principal"
    LOCAL_SYNTHETIC = "local_synthetic"
    ANONYMOUS_BLOCKED = "anonymous_blocked"


class ArtifactType(StrEnum):
    """8-way discriminator across C3-C7 artifacts."""

    SOURCE_MANIFEST = "source_manifest"
    TEXT_PROVENANCE = "text_provenance"
    CODE_GATE = "code_gate"
    HITL_DECISION = "hitl_decision"
    TABLE_DELTA = "table_delta"
    METRIC_COMPARE = "metric_compare"
    JSON_STATE = "json_state"
    RICH_VISUAL = "rich_visual"


class ArtifactRole(StrEnum):
    INPUT = "input"
    INTERMEDIATE = "intermediate"
    OUTPUT = "output"


class GuardrailOutcome(StrEnum):
    PASS = "pass"
    WARN = "warn"
    BLOCK = "block"
    ESCALATE = "escalate"


class RuleCategory(StrEnum):
    PHI_SAFETY = "phi_safety"
    SQL_AST = "sql_ast"
    RLS_POLICY = "rls_policy"
    DQD = "dqd"
    CLINICAL_POLICY = "clinical_policy"
    PARITY = "parity"


class GlassboxEventName(StrEnum):
    TOPOLOGY_DECLARED = "glassbox.topology.declared"
    ORIGIN_MANIFEST = "glassbox.origin.manifest"
    EDGE_TRAVERSED = "glassbox.edge.traversed"
    GUARDRAIL_EVALUATED = "glassbox.guardrail.evaluated"
    ARTIFACT_EMITTED = "glassbox.artifact.emitted"


class ColumnValueType(StrEnum):
    STRING = "string"
    INTEGER = "integer"
    FLOAT = "float"
    BOOLEAN = "boolean"
    DECIMAL_STR = "decimal_str"
    TIMESTAMP_UTC = "timestamp_utc"
    SUPPRESSED = "suppressed"


class TableColumnSchema(FrozenContractModel):
    """Column metadata shared across C3 raw entity snapshots and C6 table deltas."""

    name: str = Field(min_length=1)
    value_type: ColumnValueType
    nullable: bool = False
    description: str | None = None


class DeepLinks(FrozenContractModel):
    """Read-only telemetry deep links to Project 0 MLflow 3 (:5050) and Phoenix (:6007)."""

    mlflow_url: str | None = None
    phoenix_url: str | None = None

    @model_validator(mode="after")
    def _validate_links(self) -> DeepLinks:
        if self.mlflow_url is not None:
            validate_telemetry_url(self.mlflow_url, field_name="mlflow_url")
        if self.phoenix_url is not None:
            validate_telemetry_url(self.phoenix_url, field_name="phoenix_url")
        return self


class TokenUsage(FrozenContractModel):
    """LLM token accounting for a single span or step."""

    prompt_tokens: NonBoolInt = Field(ge=0)
    completion_tokens: NonBoolInt = Field(ge=0)
    total_tokens: NonBoolInt = Field(ge=0)

    @model_validator(mode="after")
    def _validate_total(self) -> TokenUsage:
        if self.total_tokens < self.prompt_tokens + self.completion_tokens:
            raise ValueError("total_tokens must be >= prompt_tokens + completion_tokens.")
        return self


class TelemetryPointers(FrozenContractModel):
    """Read-only observability pointers attached inside C1 GlassboxMetadata."""

    otel_trace_id: str | None = None
    otel_span_id: str | None = None
    mlflow_trace_id: str | None = None
    gen_ai_operation: str | None = None
    token_usage: TokenUsage | None = None
    latency_ms: FiniteFloat | None = Field(default=None, ge=0.0)
    deep_links: DeepLinks = Field(default_factory=DeepLinks)


class AccessContext(FrozenContractModel):
    """Fail-closed authorization metadata (boolean has_token_present only; zero raw tokens)."""

    auth_mode: AuthMode
    principal_label: str = Field(min_length=1)
    allowed_scopes: list[str] = Field(default_factory=list)
    masked_columns: list[str] = Field(default_factory=list)
    has_token_present: bool
    fail_closed_enforced: bool

    @model_validator(mode="after")
    def _reject_secret_values(self) -> AccessContext:
        candidates = [self.principal_label, *self.allowed_scopes, *self.masked_columns]
        for text in candidates:
            if _SECRET_LEAK_RE.search(text) or _HOST_USER_PATH_RE.search(text):
                raise ValueError("AccessContext must never contain raw tokens or host user paths.")
        return self


class GlassboxMetadata(FrozenContractModel):
    """C1: Canonical metadata attached at BaseEvent.metadata['glassbox'] on every AG-UI event."""

    schema_version: Literal["glassbox.v1.1"] = SCHEMA_VERSION
    repo_id: str = Field(min_length=1)
    node_id: str = Field(min_length=1)
    stage: StageType
    iteration: NonBoolInt = Field(default=1, ge=1)
    emitted_at: UtcDatetime
    lineage_keys: dict[str, str] = Field(default_factory=dict)
    lens_hint: LensHint = LensHint.BOTH
    access_context: AccessContext
    telemetry: TelemetryPointers = Field(default_factory=TelemetryPointers)
    display_meta: DisplayMeta = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_lineage_keys(self) -> GlassboxMetadata:
        for key, val in self.lineage_keys.items():
            if not key or not val:
                raise ValueError("lineage_keys entries must have non-empty keys and values.")
            if _SECRET_LEAK_RE.search(val) or _HOST_USER_PATH_RE.search(val):
                raise ValueError("lineage_keys must not contain secret tokens or host paths.")
        return self


class TopologyNode(FrozenContractModel):
    """Single node inside C2 TopologySpec."""

    node_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    kind: NodeKind
    stage: StageType
    description: str | None = None
    display_meta: DisplayMeta = Field(default_factory=dict)


class TopologyEdge(FrozenContractModel):
    """Directed edge (acyclic or cyclic) inside C2 TopologySpec."""

    edge_id: str = Field(min_length=1)
    source: str = Field(min_length=1)
    target: str = Field(min_length=1)
    label: str | None = None
    is_cyclic: bool = False
    condition: str | None = None


class TopologySpec(FrozenContractModel):
    """C2: Pipeline topology graph declared at trace start."""

    topology_id: str = Field(min_length=1)
    pipeline_mode: PipelineMode
    declares_synthetic_origin: bool = True
    nodes: list[TopologyNode] = Field(min_length=1)
    edges: list[TopologyEdge] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_graph(self) -> TopologySpec:
        node_ids: set[str] = set()
        for node in self.nodes:
            if node.node_id in node_ids:
                raise ValueError(f"Duplicate topology node_id: {node.node_id!r}.")
            node_ids.add(node.node_id)

        edge_ids: set[str] = set()
        for edge in self.edges:
            if edge.edge_id in edge_ids:
                raise ValueError(f"Duplicate topology edge_id: {edge.edge_id!r}.")
            edge_ids.add(edge.edge_id)
            if edge.source not in node_ids:
                raise ValueError(
                    f"Edge {edge.edge_id!r} references unknown source {edge.source!r}."
                )
            if edge.target not in node_ids:
                raise ValueError(
                    f"Edge {edge.edge_id!r} references unknown target {edge.target!r}."
                )

        if self.declares_synthetic_origin:
            has_origin = any(
                node.stage == StageType.ORIGIN and node.kind == NodeKind.SOURCE
                for node in self.nodes
            )
            if not has_origin:
                raise ValueError(
                    "TopologySpec with declares_synthetic_origin=True requires at least one "
                    "Stage 0 node with stage='origin' and kind='source'."
                )
        return self


class TraceBundleReceipt(FrozenContractModel):
    """C8: Validation receipt produced when auditing a .gbx.ndjson trace bundle."""

    schema_version: Literal["glassbox.v1.1"] = SCHEMA_VERSION
    trace_path: str = Field(min_length=1)
    event_count: NonBoolInt = Field(ge=1)
    byte_size: NonBoolInt = Field(ge=0)
    within_2mb_budget: bool
    is_synthetic_verified: bool
    zero_secret_violations: bool
    zero_host_path_leaks: bool
    passed: bool
    sha256: Sha256Hex | None = None
    validated_at: UtcDatetime | None = None
    artifact_types_present: list[ArtifactType] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_receipt_consistency(self) -> TraceBundleReceipt:
        expected_budget = self.byte_size <= MAX_BUNDLE_BYTES
        if self.within_2mb_budget != expected_budget:
            raise ValueError(
                f"within_2mb_budget ({self.within_2mb_budget}) disagrees with "
                f"byte_size={self.byte_size} <= {MAX_BUNDLE_BYTES}."
            )
        expected_passed = (
            self.within_2mb_budget
            and self.is_synthetic_verified
            and self.zero_secret_violations
            and self.zero_host_path_leaks
        )
        if self.passed != expected_passed:
            raise ValueError(
                f"passed ({self.passed}) must equal the conjunction of budget, synthetic, "
                "secret, and host-path verification flags."
            )
        return self


class GlassboxRuntimeConfig(FrozenContractModel):
    """C8: AST-pure frozen runtime configuration (constructed by src/config.py BaseSettings)."""

    host: Literal["127.0.0.1", "localhost"] = "127.0.0.1"
    port: NonBoolInt = Field(default=8130, ge=1024, le=65535)
    mlflow_uri: str = "http://127.0.0.1:5050"
    phoenix_uri: str = "http://127.0.0.1:6007"
    max_bundle_bytes: NonBoolInt = Field(default=MAX_BUNDLE_BYTES, ge=1, le=MAX_BUNDLE_BYTES)
    max_sample_rows: NonBoolInt = Field(default=MAX_SAMPLE_ROWS, ge=1, le=MAX_SAMPLE_ROWS)

    @model_validator(mode="after")
    def _validate_ports_and_uris(self) -> GlassboxRuntimeConfig:
        if self.port in BANNED_LEGACY_PORTS:
            raise ValueError(
                f"port :{self.port} is a banned legacy port "
                f"(banned: {sorted(BANNED_LEGACY_PORTS)})."
            )
        validate_telemetry_url(self.mlflow_uri, field_name="mlflow_uri")
        validate_telemetry_url(self.phoenix_uri, field_name="phoenix_uri")
        return self
