# ADR-0002 — AG-UI 1.0 Event Spine, OTel/MLflow Correlation Pointers & Zero-Dependency Frozen Contracts (`glassbox.v1.1`)

- **Status:** Accepted
- **Milestone:** M0
- **Date:** 2026-12-23
- **Scope:** `src/contracts/`, `src/config.py`, `scripts/export_ts_contracts.py`, `frontend/src/contracts/`, `.importlinter`

## Context

`glassbox-flow` must inspect two fundamentally different workload styles through one stable contract:

1. **Agentic Clinical / Policy Workflows** (for example, healthcare prior-authorization review with multi-author text grounding, deterministic rule evaluation, cyclic retries, and human-in-the-loop escalation).
2. **Lakehouse Data & Migration Pipelines** (for example, PySpark-to-SQL/Delta modernization with AST checks, Spark `EXPLAIN FORMATTED` gates, row/checksum parity deltas, small-cell privacy suppression, and engine telemetry).

Without a single frozen contract spine, projects typically drift into three failure modes:

- Divergent live-streaming and offline-replay formats that double parser logic and introduce subtle demo discrepancies.
- Bloated trace bundles that duplicate full OpenTelemetry or MLflow span storage inside UI replay files.
- Silent schema skew between Python backend models and TypeScript frontend types, compounded by heavy runtime imports (frameworks or JVM stacks) leaking into core contract definitions.

## Decision

### 1. Single AG-UI 1.0 Event Spine

Every live and offline trace in `glassbox-flow` uses a single **AG-UI 1.0** event spine:

- **Canonical Metadata Envelope:** C1 `GlassboxMetadata` (`schema_version = "glassbox.v1.1"`) attaches directly to AG-UI 1.0's native `BaseEvent.metadata["glassbox"]` field (round-trip verified via `EventEncoder`). Outer AG-UI 1.0 envelope fields retain standard camelCase; inner `glassbox.v1.1` payloads use `snake_case` verbatim.
- **Five Typed `CUSTOM` Events:** Discriminated on `event_name` (`GlassboxEventName`):
  1. `glassbox.topology.declared` (`TopologyDeclaredPayload`)
  2. `glassbox.origin.manifest` (`OriginManifestPayload`)
  3. `glassbox.edge.traversed` (`EdgeTraversedPayload`)
  4. `glassbox.guardrail.evaluated` (`GuardrailEvaluatedPayload`)
  5. `glassbox.artifact.emitted` (`ArtifactEmittedPayload`)
- **8-Way Artifact Discriminator:** `artifact_type` (`ArtifactType`) discriminates all C3–C7 payloads (`source_manifest`, `text_provenance`, `code_gate`, `hitl_decision`, `table_delta`, `metric_compare`, `json_state`, `rich_visual`). The identifier `kind` is reserved strictly for `TopologyNode.kind`.
- **Dual Transport Parity:** The identical serialized AG-UI 1.0 event stream powers both:
  - **Live SSE** served exclusively from loopback `127.0.0.1:8130`.
  - **Offline `.gbx.ndjson` replay bundles**, hard-capped at `<= 2 MiB` (`2,097,152` bytes) and audited by C8 `TraceBundleReceipt`.

### 2. Lightweight OTel/MLflow Correlation Pointers & Port Policy

Rather than duplicating full span storage inside replay files, C1 `GlassboxMetadata.telemetry` (`TelemetryPointers`) stores lightweight correlation pointers (`otel_trace_id`, `otel_span_id`, `mlflow_trace_id`, `gen_ai_operation`, `token_usage`, `latency_ms`) paired with validated read-only `DeepLinks`.

- **Owned Server Port:** `127.0.0.1:8130` (loopback only: `"127.0.0.1"` or `"localhost"`).
- **Default Read-Only Deep Links (`src/config.py`):**
  - MLflow 3: `http://127.0.0.1:5050` (`GLASSBOX_MLFLOW_URI`)
  - Arize Phoenix: `http://127.0.0.1:6007` (`GLASSBOX_PHOENIX_URI`)
- **Banned Legacy Ports (`BANNED_LEGACY_PORTS`):** `:5000`, `:5432`, `:6006`, `:18080`, and `:8080` are prohibited and fail validation in both `GlassboxRuntimeConfig` and `DeepLinks`.
- **Fail-Closed Auth Metadata:** `AccessContext` stores only boolean `has_token_present` and `fail_closed_enforced` flags alongside non-secret labels and scopes—never raw tokens, credentials, or host paths.

### 3. AST-Pure Zero-Dependency `src/contracts/` Leaf (`glassbox.v1.1`)

`src/contracts/` is enforced as a pure leaf package:

- **Import Allowlist:** Python 3.12 standard library (`sys.stdlib_module_names`, `__future__`), Pydantic v2, and intra-package `src.contracts.*` only. Frameworks and external SDKs (`ag_ui`, `pydantic_settings`, `fastapi`, `langgraph`, `fastmcp`, `mlflow`, `opentelemetry`, `pyspark`, `delta`, `jsonpatch`) and all outer `src.*` modules are strictly forbidden.
- **Immutability & Strictness:** Every model inherits `FrozenContractModel` with `ConfigDict(extra="forbid", frozen=True)`. Categorical fields use `StrEnum`.
- **Scalar & Time Safety:**
  - `NonBoolInt` rejects Python `bool` masquerading as `int`.
  - `FiniteFloat` rejects `bool`, `NaN`, and `±Inf`.
  - `UtcDatetime` requires timezone-aware datetimes and normalizes to UTC.
  - `Sha256Hex` requires 64-character lowercase hexadecimal digests.
- **Bounded UI Escape Hatch:** `display_meta` (`dict[str, str | int | bool]`) is capped at `<= 12` keys and `<= 120` characters per string value, with inline host-path (`<macOS-home>/<username>/`) and secret-pattern validation. Minor presentation tags can be added without churning the frozen contract version.
- **Decimal Monetary Safety:** Monetary and fixed-precision values travel as validated canonical strings (`DecimalStr` — rejecting raw floats, `$` prefixes, commas, and exponents) paired with `value_type="decimal_str"` on `ColumnValueType` and `MetricValueType`, preventing IEEE-754 floating-point drift in JavaScript/TypeScript consumers.
- **Pydantic v2 Attribute Hygiene:** C3 `RawEntitySnapshot` and C6 `TableSnapshot` use the `columns` wire key rather than `schema` so models never shadow Pydantic v2's `BaseModel.schema` attribute.
- **RFC 6902 Wire Fidelity:** `JsonPatchOperation` binds `from_path` with `alias="from"`, `populate_by_name=True`, `serialize_by_alias=True`, and a wrap `@model_serializer` that emits standard RFC 6902 `"from"` keys, strips `null` `"from"`, and strips `null` `"value"` on `remove`/`move`/`copy` operations.
- **Safety & Privacy Invariants:**
  - `HitlDecisionArtifact` structurally forbids autonomous final `DENIED`: `DENY_CANDIDATE` requires `autonomous_denial_blocked=True`, and `HitlResolution.resolved_by` rejects autonomous actor labels (`agent`, `auto`, `autonomous`, `bot`, `llm`, `model`, `system`, or `agent:`-prefixed strings).
  - Small-cell privacy suppression requires the exact marker `"<10 (Suppressed)"` in `TableDeltaArtifact.suppressed_cells` and matching snapshot cell values.
  - Sample snapshots in C3 and C6 are hard-capped at `<= 25` rows (`MAX_SAMPLE_ROWS = 25`).
  - `TextProvenanceArtifact` verifies inline document SHA-256 digests and exact character-offset citation excerpts.
  - `TraceBundleReceipt` enforces consistency among `within_2mb_budget`, `is_synthetic_verified`, `zero_secret_violations`, `zero_host_path_leaks`, and `passed`.
- **Structural Protocols:** `src/contracts/protocols.py` exports three `@runtime_checkable` boundary protocols (`EventSinkProtocol`, `ScrubberProtocol`, `TraceValidatorProtocol`).

### 4. Single-Source Deterministic Python → JSON Schema + TypeScript Codegen

- `scripts/export_ts_contracts.py` operates in pure Python 3.12 (no Node/npm dependency required during M0/M1) to produce:
  - `frontend/src/contracts/glassbox.v1.1.schema.json` (JSON Schema Draft 2020-12, serialization mode)
  - `frontend/src/contracts/generated.ts`
- **`erasableSyntaxOnly`-Safe Output:** Emits `export type` literal unions, `export interface` with `readonly` properties, `Readonly<Record<...>>` maps, and `as const` arrays—zero runtime TypeScript `enum` declarations.
- **Zero-Drift Gate:** `uv run python scripts/export_ts_contracts.py --check` verifies byte-for-byte parity between Python contracts and generated artifacts.

### 5. Zero-JVM Architecture & Machine-Enforced Layer Fences

- **Zero-JVM Law:** The repository runs purely on Python 3.12 (`>=3.12,<3.13`, managed exclusively via `uv`) and TypeScript/Node (`frontend/` starting in M2). `pyspark`, `delta-spark`, `py4j`, and OpenJDK dependencies are permanently prohibited.
- **Import Linter Fences (`.importlinter`):** Three machine-enforced contracts govern internal dependencies:
  1. `contracts_zero_internal_imports`: `src.contracts` cannot import `src.config`, `src.sdk`, `src.adapters`, `src.server`, or `src.cli`.
  2. `layered_architecture`: strict top-down direction `src.cli -> src.server -> src.adapters -> src.sdk -> src.config -> src.contracts`.
  3. `sdk_isolated_from_server_and_adapters`: `src.sdk` cannot import `src.server`, `src.adapters`, or `src.cli`.

## Consequences & Trade-Offs

### Positive
- **Zero Format Divergence:** Live SSE and offline `.gbx.ndjson` replay share one parser, one validator, and one event model.
- **Lean, Air-Gappable Bundles:** Storing OTel/MLflow IDs and deep links instead of full span trees keeps golden traces far under the `2 MiB` budget while preserving click-through investigation when telemetry backends are running.
- **Single Source of Truth:** Pure-Python deterministic codegen removes manual TypeScript contract mirroring and prevents silent numeric or enum drift.
- **Fast, Isolated Verification:** An AST-pure contract leaf and Zero-JVM toolchain run full type, lint, import-fence, and pytest checks in seconds on standard developer hardware and CI.

### Negative / Trade-Offs
- **Upfront Modeling Discipline:** Strict `extra="forbid"`, `NonBoolInt`, `decimal_str`, and explicit RFC 6902 alias handling require more care during fixture and adapter authoring than permissive dicts.
- **External Backend Assumption for Deep Links:** Offline bundles remain fully self-contained for UI replay, but following `mlflow_url` (`:5050`) or `phoenix_url` (`:6007`) links requires those read-only services to be reachable.
- **Subset TypeScript Emitter:** Pure-Python codegen targets a constrained JSON Schema subset; therefore, M2 `tsc --noEmit` verification complements `export_ts_contracts.py --check` to catch full TypeScript compiler issues.

## Frozen Fence Governance

The following boundaries are frozen after Milestone M0 and guarded by fail-closed `PreToolUse` hooks:

- `src/contracts/`
- `frontend/src/contracts/`
- `.importlinter`
- `.agents/hooks.json` and `.agents/hooks/`

Any post-M0 amendment requires:

1. An explicit **human-approved ADR** stating the rationale, wire-compatibility impact (`glassbox.v1.x` minor vs. major), and migration plan.
2. Intentional human-authorized unfreezing of the affected governance boundary.
3. Re-running `uv run python scripts/export_ts_contracts.py` to regenerate JSON Schema and TypeScript outputs atomically.
4. Passing the full verification suite (`export_ts_contracts.py --check`, `lint-imports`, `basedpyright`, `ruff`, `pytest`, and from M2 onward `tsc --noEmit`).
