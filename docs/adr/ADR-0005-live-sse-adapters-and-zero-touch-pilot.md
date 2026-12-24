# ADR-0005 — Live AG-UI 1.0 SSE Adapters, Bi-Directional HITL Workbench & Zero-Touch Prior-Auth Pilot

- **Status:** Accepted (Milestone M3, sealed at tag `m3-live-pilot-verified`)
- **Milestone:** M3
- **Date:** 2026-12-23
- **Scope:** `src/adapters/`, `src/server/sse_hub.py`, `src/server/live_app.py`, `src/server/__init__.py`, `src/cli/attach_cmd.py`, `src/cli/main.py`, `frontend/src/` (excluding frozen `frontend/src/contracts/`), `examples/prior_auth_pilot/`, `tests/m3/`, `tests/e2e/test_m3_live_hitl.py`

## Context

Milestones M0–M2 established the frozen `glassbox.v1.1` contract spine (`src/contracts/`, `frontend/src/contracts/`), pure-Python SDK/scrubber/validator/CLI stack (`src/sdk/`, `src/cli/`), `.importlinter` architectural fences, fail-closed `PreToolUse` guards (`.agents/hooks/`), golden synthetic bundles (`fixtures/`), and the offline-first 2D Obsidian Instrument Panel with incremental replay and subpath-safe static export (`frontend/`, `src/server/static_app.py`).

Milestone M3 upgrades `glassbox-flow` from an offline static replay panel into a **bi-directional live AG-UI 1.0 SSE workbench** on `127.0.0.1:8130` with interactive human-in-the-loop (HITL) pause/resume, zero-pollution LangGraph and FastMCP adapters, and an isolated zero-touch Prior-Auth pilot. Four strict governance constraints shape every M3 boundary:

1. **Zero Mutation of Frozen Fences:** `src/contracts/`, `src/sdk/`, `pyproject.toml`, `uv.lock`, `.importlinter`, `.agents/hooks.json` (and `.agents/hooks/`), `fixtures/`, and all sibling repositories remain 100% frozen and untouched.
2. **Zero Hard Framework Pins & Zero-JVM Preservation:** LangGraph and FastMCP integrations must operate cleanly without adding hard runtime dependencies, lockfile churn, or any JVM/PySpark packages.
3. **Hardened Live Transport & Fail-Closed HITL Governance:** Streaming live runs over SSE introduces concurrent resume races, slow-subscriber backpressure, untrusted upstream frames, SSRF/DNS-rebinding attach risks, and recording path-traversal risks that must all fail closed while keeping recorded NDJSON traces intact.
4. **Zero-Regression Replay & Static Export Parity:** Offline `glassbox replay` and static GitHub Pages exports must continue functioning with zero backend probes, zero 404 console errors, identical declarative SVG motion, and immutable historical HITL audit frames.

## Decision

### 1. Zero-Dependency Structural & Lazy Adapters (`src/adapters/`)

To keep `pyproject.toml` and `uv.lock` 100% frozen (Zero-JVM, zero PySpark, zero hard pins on LangGraph or FastMCP), `src/adapters/` relies strictly on structural typing and lazy runtime module resolution:

- **LangGraph v2 Adapter (`src/adapters/langgraph_adapter.py`):**
  - Exposes `CompiledGraphProtocol` (structural typing around `astream_events`), the local `ResumeCommand` dataclass fallback, and `build_langgraph_resume_command()` which lazily imports `langgraph.types.Command` when installed and falls back cleanly to `ResumeCommand` otherwise.
  - `LangGraphGlassboxAdapter` wraps `compiled_graph.astream_events(..., version="v2")` externally—requiring zero invasive edits inside graph node code—and tracks monotonic `(node_id, iteration)` cycle counts across retry loops.
  - Emits RFC 6902 `STATE_DELTA` patches via `jsonpatch.make_patch(...)` serialized with the canonical `"from"` wire alias (never `from_path`), alongside OpenTelemetry/MLflow telemetry correlation pointers from `src/sdk/telemetry.py`.
  - Bridges interactive HITL interrupts through an injected async `HitlResponderProtocol`, keeping `src/adapters` strictly decoupled from `src.server` in full compliance with `.importlinter` (`src.cli -> src.server -> src.adapters -> src.sdk -> src.config -> src.contracts`).
- **FastMCP 2.x Tool Middleware (`src/adapters/fastmcp_adapter.py`):**
  - Lazily resolves `fastmcp.server.middleware.Middleware` via `_resolve_middleware_base()` so the module imports and executes cleanly whether or not `fastmcp` is installed.
  - `GlassboxFastMCPMiddleware` (with `register_glassbox_middleware()` helper) intercepts `tools/call` requests through `__call__` -> `on_call_tool`, emits standard AG-UI `TOOL_CALL_*` lifecycle events paired with scrubbed `CodeGateArtifact(language="json_tool")` records, and captures `ExecutionStatus.BLOCKED` on failure while re-raising the original exception unmasked.

### 2. Bi-Directional AG-UI 1.0 SSE Hub, Confined Recording & SSRF-Hardened Attach

`src/server/sse_hub.py`, `src/server/live_app.py`, and `src/cli/attach_cmd.py` (registered in `src/cli/main.py`) implement the loopback live control plane and streaming proxy:

- **Sequence-Numbered Bounded SSE Hub (`src/server/sse_hub.py`):**
  - Assigns monotonic 1-based SSE sequence IDs with `ag_ui.encoder.EventEncoder` wire parity against offline `.gbx.ndjson` frames.
  - Maintains a `2 MiB` bounded per-run replay buffer (aligned with `BudgetGuard`'s `2 MiB` ceiling) supporting `Last-Event-ID` catch-up via HTTP header or query parameter (`_parse_last_event_id()` returns HTTP `400` on invalid non-integer values).
  - Emits periodic keepalive SSE comments (`keepalive_interval_s = 15.0`) to hold loopback connections healthy during idle HITL pauses.
  - Isolates each subscriber behind a non-blocking `asyncio.Queue(maxsize=256)` (`subscriber_queue_maxsize = 256`): slow-consumer queue overflow triggers drop-and-reconnect without blocking producer execution or dropping events from `NdjsonSink` disk recording.
  - Enforces upstream frame validation/quarantine (`quarantine_invalid`, tracking `quarantined_event_count`), rejecting `from_path` alias violations and `BANNED_LEGACY_PORTS` references before frames reach live subscribers.
- **Per-Run Locked HITL Resume (`src/server/live_app.py`, `src/server/sse_hub.py`):**
  - `POST /api/glassbox/runs/{run_id}/resume` executes under a per-run `asyncio.Lock` paired with an optimistic `artifact_id` guard matching the active `pending_hitl_artifact_id`.
  - `normalize_hitl_action()` maps both canonical `HitlAction` values and shorthand aliases (`approve`, `request_info`, `request_more_info`, `escalate`, `escalate_clinical_director`, `human_deny`, `human_deny_with_rationale`).
  - Returns HTTP `409` on duplicate, non-paused, or stale `artifact_id` resumes; returns HTTP `422` on autonomous actors or blank rationale when submitting `HUMAN_DENY_WITH_RATIONALE`.
  - Redacts operator notes with `PhiSecretScrubber(..., strict=False)`, emitting a zero-echo `WARN` guardrail event and returning a `redacted` boolean without echoing sensitive substrings in responses or logs.
- **Confined Recording Path Guard (`src/server/live_app.py`, `src/server/sse_hub.py`):**
  - `create_live_app()` defaults to `allow_record_path=False`, rejecting client-supplied `record_path` payloads with HTTP `400`.
  - When recording is explicitly enabled with a configured `record_dir`, `resolve_confined_record_path()` enforces a strict basename pattern (`^[A-Za-z0-9][A-Za-z0-9._-]*\.gbx\.ndjson$`) and blocks directory traversal and symlink escapes out of `record_dir`.
- **SSRF-Hardened `glassbox attach` (`src/cli/attach_cmd.py`, `src/server/sse_hub.py`):**
  - `validate_attach_url()` enforces loopback-only hostnames (`127.0.0.1`, `localhost`, `::1`), verifies that DNS-resolved IP addresses all remain loopback (blocking DNS-rebinding targets), rejects embedded credentials, rejects `BANNED_LEGACY_PORTS`, and blocks self-attach against the inspector's own bound host/port.
  - Upstream streaming requests disable HTTP redirects explicitly (`follow_redirects=False`).
  - `create_live_app()` continues serving `/api/health`, `/manifest.json` (`404`), `/traces/manifest.json`, `/api/glassbox/runs*`, and built static assets with `Cache-Control: no-store` (`X-Accel-Buffering: no` on SSE responses) and FastAPI OpenAPI/docs routes disabled.

### 3. Zero-404 Live Mode Detection & Immutable Historical HITL Snapshots (`frontend/src/`)

Frontend live capabilities layer cleanly onto M2's transport-agnostic store without probing `/api/*` in offline modes:

- **Manifest-Driven Mode Negotiation (`replayAdapter.ts`, `useGlassboxStore.ts`):**
  - Offline `glassbox replay` and static GitHub Pages exports remain 100% zero-server and emit zero `/api/*` probes. Live servers signal capability exclusively inside `./traces/manifest.json` via `mode: "live"` and an optional `live` configuration block (`api_base`, `active_run_id`, `can_start_run`, `available_cases`).
- **Single-Reducer SSE Parity (`liveSseAdapter.ts`, `useGlassboxStore.ts`):**
  - `LiveSseAdapter` wraps native `EventSource` and feeds incoming AG-UI 1.0 frames straight into `useGlassboxStore.appendEvent()` / `reduceNextEvent()`, reusing the exact same incremental reducer and declarative SVG `<animateMotion>` pulse animation as offline replay—zero duplicate state machine and zero CSS `stroke-dasharray` loops.
  - Backward scrubbing, node/artifact/iteration jumps, or explicit pause actions auto-disengage `followLive` so reviewers can inspect earlier retry iterations while live events continue arriving safely at the tail.
  - `HeaderBar.tsx` and `ScrubberBar.tsx` display live run identity and connection states (`IDLE`, `CONNECTING`, `LIVE`, `PAUSED (HITL)`, `RESUMING`, `COMPLETED`, `RECONNECTING`, `ERROR`) alongside Follow-Live controls.
- **Scoped Interactive HITL & Immutable Audit Frames (`HitlDecisionView.tsx`, `ArtifactStage.tsx`):**
  - Interactive HITL action buttons and operator note input activate strictly when `liveHitl.enabled && liveHitl.isPausedAtGate && !resolution` (at the active paused live gate).
  - When a resolved `HitlDecisionArtifact` sharing the same `artifact_id` arrives over SSE after human disposition, earlier pre-resolution frames remain immutable in timeline history so reviewers can verify the exact before/after state at every step.

### 4. Zero-Touch Prior-Auth Pilot & Holdout Quarantine (`examples/prior_auth_pilot/`)

`examples/prior_auth_pilot/stage0_loader.py` and `examples/prior_auth_pilot/pilot_runner.py` deliver a self-contained demonstration exercising every M3 adapter and live HITL capability:

- **Four Deterministic Offline `AmbiguityTrap` Scenarios:**
  - `CONFLICTING_PCP_SPECIALIST` (primary showcase featuring cyclic `Run 1/2 -> Run 2/2` re-verification across conflicting clinical notes),
  - `MISSING_CONSERVATIVE_DURATION`,
  - `EXPIRED_IMAGING_GT_90D`,
  - `MISSING_CPT_MODIFIER`.
- **Opt-In Read-Only Sibling DEV Loader & `sealed_holdout` Quarantine:**
  - `validate_sibling_read_path()` and `_assert_not_sealed_holdout()` strictly allowlist only `data/policies/*.json` (explicitly excluding `catalog.json`), `data/eval/dev_cases.jsonl`, and DEV-matched rows of `data/raw/raw_clinical_notes.jsonl`.
  - Any path segment or resolved symlink targeting `sealed_holdout`—or escaping the configured sibling repository root—fails closed with `PermissionError`.
  - `strip_bronze_phi_header()` removes raw synthetic Bronze PHI header lines (`Patient Name`, `MRN`, `DOB`, `SSN`, `Phone`, `Email`, `Address`) **before** computing SHA-256 digests and Unicode codepoint-safe character-offset provenance spans.
- **Layered `--serve` Execution & Sibling Isolation:**
  - `pilot_runner.py` lazily imports `src.server` symbols (`LiveRunHub`, `create_live_app`, `resolve_dist_dir`) only inside `_run_serve_mode()` (`--serve`), keeping default offline runs decoupled from FastAPI/Uvicorn startup.
  - The sibling `databricks-hls-prior-auth-agent` repository remains 100% read-only and untouched.

## Consequences & Trade-Offs

### Positive
- **True Live/Replay Symmetry:** One AG-UI 1.0 contract, one `EventEncoder` wire format, one client reducer, and one SVG `<animateMotion>` pipeline power offline replay, static subpath exports, attached upstream streams, and live HITL sessions.
- **Defense-in-Depth Runtime Security:** SSRF/DNS-rebinding/redirect checks, confined recording basenames, upstream frame quarantine, per-run resume locks, autonomous-actor blocking, zero-echo redaction, and `sealed_holdout` quarantine protect every untrusted M3 boundary.
- **Zero Lockfile or Sibling Churn:** External `astream_events(version="v2")` wrapping, lazy imports, and structural protocols keep `pyproject.toml`, `uv.lock`, and sibling repositories completely unchanged.
- **Auditable HITL Lineage:** Preserving pre-resolution frames immutably alongside post-resolution updates and cyclic `Run 1/2 -> Run 2/2` history satisfies clinical governance expectations for reproducible review.

### Negative / Trade-Offs
- **In-Memory Replay Horizon:** Bounding per-run SSE replay buffers at `2 MiB` prevents unbounded RAM growth on long sessions, trading indefinite in-memory catch-up for bounded footprint while full durable histories live in validated `.gbx.ndjson` recordings.
- **Loopback-Only Attach Scope:** Rejecting non-loopback hosts, DNS-resolved external IPs, and HTTP redirects intentionally restricts `glassbox attach` to trusted local streams; remote multi-tenant proxying requires dedicated authentication and TLS termination outside this milestone.
- **Conservative Sibling Allowlist:** Requiring an explicit 3-path allowlist and pre-hash Bronze header stripping couples the opt-in live pilot loader tightly to the sibling DEV schema, chosen deliberately to make holdout or raw-header leakage structurally impossible.

## Frozen-Fence Compliance & M4 Forward Handoff

Milestone M3 leaves every pre-existing governance boundary completely untouched:

- `src/contracts/` — untouched
- `src/sdk/` — untouched
- `pyproject.toml` and `uv.lock` — untouched
- `.importlinter` — untouched
- `.agents/hooks.json` and `.agents/hooks/` — untouched
- `fixtures/` — untouched
- `frontend/src/contracts/` — untouched
- All sibling repositories (including `databricks-hls-prior-auth-agent`) — untouched

Upon tagging `m3-live-pilot-verified`, **`src/adapters/` and the M3 live SSE contract join the verified baseline** heading into **Milestone M4 (Lakehouse Batch Pilot, Production Packaging, GitHub Pages Export Polish & Public Release)**. M4 builds batch lakehouse demonstrations, packaging polish, and public release documentation directly on top of the frozen M0–M3 contracts, SDK, adapters, live SSE server, and instrument panel.
