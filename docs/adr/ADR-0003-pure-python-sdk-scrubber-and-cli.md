# ADR-0003 — Pure-Python SDK, Fail-Closed Scrubber, Canonical Trace Validator & Offline CLI

- **Status:** Accepted (Milestone M1, frozen at tag `m1-sdk-verified`)
- **Milestone:** M1
- **Date:** 2026-12-23
- **Scope:** `src/sdk/`, `src/cli/`, `tests/m1/`

## Context

Milestone M0 sealed the zero-dependency `glassbox.v1.1` contract spine (`src/contracts/`), single-source JSON Schema and TypeScript codegen (`frontend/src/contracts/`), import-layer boundaries (`.importlinter`), fail-closed `PreToolUse` guards (`.agents/hooks/`), and two synthetic golden `.gbx.ndjson` replay bundles.

Milestone M1 builds the runtime producer, privacy/budget enforcement, canonical trace validation, and operator diagnostic layers directly on top of those frozen contracts. Three constraints govern the design:

1. **Zero-Mutation of Frozen Fences:** `src/contracts/`, `frontend/src/contracts/`, `.importlinter`, `.agents/`, `pyproject.toml`, `uv.lock`, `fixtures/`, and `tests/contracts/` must remain untouched.
2. **Zero-JVM & Minimal Footprint:** Every SDK helper, batch receipt builder, validator, and CLI command runs purely on Python 3.12 (`>=3.12,<3.13`) with zero `pyspark`, `delta`, `delta-spark`, `py4j`, or OpenJDK dependencies, and zero hard runtime dependency on OpenTelemetry or MLflow SDKs.
3. **Reusable Validation Boundary:** Both the offline CLI (`src/cli/validate_cmd.py`) and upcoming M2/M3 server and export layers need one authoritative `.gbx.ndjson` validator without violating `.importlinter` isolation rules (`src.cli -> src.server -> src.adapters -> src.sdk -> src.config -> src.contracts`).

## Decision

### 1. Pure-Python AG-UI 1.0 Emitter & Zero-I/O `NoOpEmitter` Path

`src/sdk/emitter.py`, `src/sdk/sinks.py`, `src/sdk/stage0.py`, and `src/sdk/telemetry.py` implement the live and offline event-emission pipeline with full contract parity:

- **`GlassboxEmitter` & Context-Managed Execution (`run()` / `stage()`):**
  - Tracks monotonic `(node_id, iteration)` cycle counts across retries and loops so cyclic agentic workflows emit deterministic `iter` metadata without caller bookkeeping.
  - Accepts an injectable UTC clock callable for reproducible timestamps across unit tests and golden bundle generation.
  - Enforces C1 `GlassboxMetadata` (`schema_version = "glassbox.v1.1"`) attachment and validation on `BaseEvent.metadata["glassbox"]`—including raw `emit_event()` calls—preventing unvalidated or metadata-stripped AG-UI events from reaching sinks.
  - Normalizes RFC 6902 `JsonPatchOperation` entries on the wire via `model_dump(mode="json", by_alias=True)` so `"from"` aliases serialize canonically and forbidden `from_path` keys never leak into traces.
  - Guarantees unconditional run/stage stack cleanup in `finally` blocks while preserving original caller exceptions without masking.
- **Zero-I/O `NoOpEmitter` Factory:** `create_emitter(..., enabled=...)` respects `GLASSBOX_ENABLED` (`0`, `false`, `no`, `off` disable emission) and returns a `NoOpEmitter` implementing `GlassboxEmitterProtocol` so instrumented workloads pay zero serialization, scrubbing, or sink I/O cost when observability is disabled.
- **Composable Event Sinks (`src/sdk/sinks.py`):**
  - `NdjsonSink` writes line-delimited JSON to disk under atomic fail-closed budget enforcement.
  - `MemoryListSink` buffers serialized AG-UI events in memory and exposes `to_sse_frames()` backed by `ag_ui.encoder.EventEncoder` for live SSE parity with offline NDJSON output.
  - `CompositeSink` fans events out deterministically to multiple `EventSinkProtocol` destinations.
- **Stage 0 Builder & Lazy Telemetry Pointers:**
  - `Stage0ManifestBuilder` (`src/sdk/stage0.py`) provides a fluent builder for C3 `SourceManifestArtifact` with `<= 25` lineage-pinned sample rows.
  - `src/sdk/telemetry.py` constructs read-only `DeepLinks` (`:5050` MLflow 3, `:6007` Arize Phoenix) and lazily probes `opentelemetry.trace` without requiring `opentelemetry` to be installed. Active span IDs are extracted only when `span_context.is_valid` is true, and all-zero sentinel IDs are normalized to `None`.

### 2. Fail-Closed `PhiSecretScrubber` & 2 MiB / 25-Row Budget Guard

`src/sdk/scrubber.py` and `src/sdk/budget.py` enforce privacy, secret hygiene, and bounded bundle size prior to sink writes:

- **Dual-Mode `PhiSecretScrubber`:**
  - **`strict=True` (fail-closed default for sensitive boundaries):** Raises `ScrubViolationError` carrying only metadata-only `ScrubFinding` entries (`category`, `rule_name`, `json_path`) with zero raw secret, host-path, or PHI value echo.
  - **`strict=False` (deterministic redaction):** Replaces matched substrings with deterministic placeholders without mutating caller objects. When invoked inside `GlassboxEmitter`, redaction emits a single non-recursive `glassbox.guardrail.evaluated` warning event rather than recursing into another scrub-emission cycle.
  - **Exhaustive Traversal Coverage:** Inspects and handles `str` and non-`str` dictionary keys, immutable `MappingProxyType` and general `Mapping` containers, `os.PathLike` objects, `bytes` / `bytearray` / `memoryview` payloads (including NUL-byte checks), `set` / `frozenset` collections (with deterministic ordering), and multi-value HTTP/header structures so sensitive values cannot bypass inspection via alternate Python container types.
  - **Leak Categories Aligned to C8:** Findings classify into `ScrubCategory.SECRET`, `ScrubCategory.HOST_PATH`, and `ScrubCategory.PHI`, mapping directly to `TraceBundleReceipt` booleans.
- **Atomic `BudgetGuard` & Sample Capping (`src/sdk/budget.py`):**
  - `BudgetGuard` (`SizeBudgetEnforcer` alias) performs pre-write byte accounting over UTF-8 + trailing LF encoded lines against the `2,097,152`-byte (`2 MiB`) hard cap, raising `TraceBudgetExceededError` before writing an overflowing line so partial/corrupted bundles are never produced.
  - `cap_sample_rows()` enforces the `<= 25` row ceiling (`MAX_SAMPLE_ROWS = 25`) while prioritizing pinned lineage rows (raising `SampleRowCapExceededError` if pinned rows alone exceed the cap in strict mode).
  - `trim_text_with_meta()` deterministically truncates oversized text payloads and records bounded truncation metadata compatible with `display_meta`.

### 3. Canonical `TraceValidator` in `src/sdk/validator.py` (Layering Compliance)

`TraceValidator` (implementing `TraceValidatorProtocol` from `src/contracts/protocols.py`) lives inside `src/sdk/` rather than `src/cli/`:

- **Architectural Placement Rationale:** Under `.importlinter`, `src.sdk` is isolated from `src.server`, `src.adapters`, and `src.cli`. Placing the canonical validator in `src/sdk/validator.py` allows `src/cli/validate_cmd.py` and future M2/M3 server replay and bundle-export layers to share one validation engine with zero duplicated logic and zero layer-fence inversions.
- **Enforced Bundle Invariants:**
  - **Stage 0 Synthetic Attestation:** Verifies every bundle carries a valid Stage 0 `OriginManifestPayload` / `SourceManifestArtifact` with `zero_phi_attestation`.
  - **Linear-Time Context-Aware Banned-Port Detection:** Scans values and keys in linear time for `BANNED_LEGACY_PORTS` (`:5000`, `:5432`, `:6006`, `:18080`, `:8080`) using delimiter/context awareness so compact JSON numeric payloads (for example, `"count":5000`) never trigger false positives while URI/host-port strings are rejected.
  - **RFC 6902 Wire Alias Hygiene:** Rejects forbidden `from_path` keys in serialized patch payloads, enforcing canonical `"from"` wire keys.
  - **Lineage Key Consistency:** Cross-checks declared lineage references across origin manifests and downstream artifacts.
  - **Host-Path-Safe C8 Receipt:** Emits `TraceBundleReceipt` (and structured `TraceValidationReport` / `TraceValidationIssue` diagnostics) confirming `within_2mb_budget`, `is_synthetic_verified`, `zero_secret_violations`, `zero_host_path_leaks`, and `passed` without echoing raw secret or host-path substrings.

### 4. Pure-Python Batch Helpers & Offline-Safe Typer CLI

`src/sdk/batch_helpers.py` and `src/cli/` provide lakehouse parity builders and operator diagnostics without requiring JVM tooling or live network services:

- **Dependency-Free Batch Helpers (`src/sdk/batch_helpers.py`):**
  - `format_decimal_str()` enforces canonical fixed-scale decimal strings (`ROUND_HALF_UP`) and rejects Python `float` and `bool` inputs to prevent IEEE-754 monetary drift.
  - `suppress_small_cells()` replaces counts strictly satisfying `0 < count < 10` with the canonical `"<10 (Suppressed)"` marker and aligns suppressed-cell row indices after the `<= 25` sample-row cap is applied.
  - `compute_parity_checksum()` computes deterministic SHA-256 `ParityChecksum` digests **after** small-cell suppression so stored checksums match exported snapshots exactly.
  - High-level builders (`build_table_delta_artifact()`, `build_spark_plan_code_gate()`, `build_metric_compare_artifact()`) produce validated C5/C6/C7 artifacts purely in Python.
- **Offline-Safe Typer CLI (`src/cli/`):**
  - `glassbox --version` prints the installed package version and frozen contract version (`glassbox-flow 0.1.0 (schema glassbox.v1.1)`).
  - `glassbox validate` expands multiple paths and quoted glob patterns deterministically via `TraceValidator`, supports human-readable Rich and machine-readable JSON output, and scrubs/sanitizes missing-path arguments before printing exit-code-2 errors so raw secrets or host paths are never echoed.
  - `glassbox doctor` checks Python `3.12` pinning, Zero-JVM package and module-spec cleanliness (explicitly checking `pyspark`, `delta`, `delta_spark`, `py4j`, and normalized `delta-spark`), runtime config banned-port policy, loopback `127.0.0.1:8130` availability, and optional read-only HTTP probes against `http://127.0.0.1:5050` (MLflow 3) and `http://127.0.0.1:6007` (Arize Phoenix) with `--offline` CI-safe mode.

## Consequences & Trade-Offs

### Positive
- **Single Validation Authority:** Offline CLI checks, automated test fixtures, and future M2/M3 server replay share `src/sdk/validator.py` with identical semantics.
- **Defense-in-Depth Hygiene:** Both write-time scrubbing (`PhiSecretScrubber` + `BudgetGuard`) and read-time verification (`TraceValidator`) fail closed without leaking sensitive values into exceptions or CLI output.
- **Reproducible, Low-Overhead Runtime:** Injectable clocks, deterministic container traversal, `NoOpEmitter`, and lazy optional telemetry probes keep overhead minimal and CI tests fast and offline-safe.
- **Zero-JVM Parity Tooling:** Fixed-precision decimal formatting, small-cell suppression, and post-suppression SHA-256 parity digests operate identically on laptops and CI runners without Spark or OpenJDK.

### Negative / Trade-Offs
- **Strict Input Discipline:** Callers must pass `Decimal`, `int`, or numeric `str` (never `float` or `bool`) to `format_decimal_str()`, and non-compliant `emit_event()` metadata raises immediately rather than degrading silently.
- **Pre-Write Budget Rigor:** Rejecting oversized events atomically requires upstream callers (such as M2/M3 adapters) to rely on `cap_sample_rows()` and `trim_text_with_meta()` to stay comfortably beneath the `2 MiB` bundle ceiling.
- **Context-Aware Port Scanning Complexity:** Linear-time delimiter checks for banned legacy ports add slightly more parsing code than a naive substring regex, traded deliberately to eliminate false positives on compact JSON numeric payloads.

## Frozen Fence Expansion & M2 Forward Handoff

Upon tagging `m1-sdk-verified`, **`src/sdk/` joins the frozen governance fences in Milestone M2** alongside:

- `src/contracts/`
- `frontend/src/contracts/`
- `.importlinter`
- `.agents/hooks.json` and `.agents/hooks/`

M2 adapter, FastAPI server, and frontend work must consume `src/sdk/` strictly through its exported public API (`src/sdk/__init__.py`) and `src/contracts/protocols.py` protocols without bypassing `PhiSecretScrubber`, `BudgetGuard`, or `TraceValidator`. Any post-M1 behavioral or signature change to `src/sdk/` requires an explicit human-approved ADR and full verification suite sign-off.
