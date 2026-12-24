# glassbox-flow

**Version:** `1.0.0` · **Contract Schema:** `glassbox.v1.1` · **Wire Protocol:** AG-UI 1.0 · **Runtime:** Pure Python 3.12 + React 19 / TypeScript (Zero-JVM)

`glassbox-flow` is a zero-pollution observability workbench, strict contract spine, and bi-directional live AG-UI 1.0 inspector for agentic workflows and lakehouse ETL pipelines. It pairs a 2D Obsidian Instrument Panel with deterministic offline replay, multi-scenario static HTML export, and interactive Human-in-the-Loop (HITL) pause/resume.

---

## 2D Obsidian Instrument Panel Philosophy

`glassbox-flow` treats pipeline and agent inspection as a precision engineering instrument rather than a decorative graph:

- **Obsidian Dark Tokens:** `#090D14` canvas background, `#111827` primary panels, `#1A2234` elevated headers, `#243047` hairline borders, `#22D3EE` cyan active data trace, `#10B981` emerald verified pass, `#F59E0B` amber HITL interlock / warning, and `#EF4444` red fail-closed block.
- **Deterministic 2D Motion:** Automatic ELK layout inside React Flow with declarative SVG `<animateMotion>` packet traversal synced to step scrubbing and cyclic iteration pills (`Run 1/2 -> Run 2/2`). Zero WebGL canvases and zero external font or chart CDNs.
- **Typographic Precision:** Self-hosted `Inter` for labels and `JetBrains Mono` for SQL ASTs, Spark EXPLAIN plans, SHA-256 receipts, RFC 6902 JSON patches, character offsets, and telemetry IDs, with `font-variant-numeric: tabular-nums` on every metric, row count, parity delta (`0.00`), and timestamp.
- **Dual-Lens Inspection:** Instant toggle (`L`) between **Customer Lens** (plain-language captions, decision interlocks, KPI summaries, privacy badges) and **Developer Lens** (technical notes, raw RFC 6902 patches, Spark EXPLAIN highlights, engine counters, and read-only MLflow / Phoenix deep links).

---

## Architecture & Frozen Contract Spine

All events flow over standard **AG-UI 1.0** envelopes (`BaseEvent`) with C1 `GlassboxMetadata` attached canonically at `BaseEvent.metadata["glassbox"]` and five domain custom events:

- `glassbox.topology.declared` — pipeline DAG or cyclic graph topology (`TopologyNode.kind` strictly reserved for nodes).
- `glassbox.origin.manifest` — Stage 0 synthetic data provenance (`ZeroPhiAttestation`, generator spec, SHA-256 digests).
- `glassbox.edge.traversed` — animated edge transitions with monotonic `(node_id, iteration)` tracking.
- `glassbox.guardrail.evaluated` — fail-closed policy, DQD, AST, RLS, clinical, and parity gate outcomes.
- `glassbox.artifact.emitted` — typed inspection artifacts discriminated by the 8-way `artifact_type` union.

### Architectural Fences & Single-Source Codegen

- **AST-Pure Contract Leaf (`src/contracts/`):** Imports only Python 3.12 stdlib, `pydantic` v2, and intra-package `src.contracts.*`. Every model enforces `ConfigDict(extra="forbid", frozen=True)`, finite floats, UTC timezone-aware datetimes, `StrEnum` categoricals, strict `decimal_str` monetary values, and bounded `display_meta` (`<= 12` keys, `<= 120` chars/string).
- **Import-Linter Layer Hierarchy (`.importlinter`):** Strictly enforces:

  ```text
  src.cli -> src.server -> src.adapters -> src.sdk -> src.config -> src.contracts
  ```

- **Zero-Drift Python -> TypeScript Codegen:** `uv run python scripts/export_ts_contracts.py --check` verifies exact parity between Python Pydantic contracts and `frontend/src/contracts/glassbox.v1.1.schema.json` + `frontend/src/contracts/generated.ts`.

---

## 8/8 Universal Artifact Renderers

Every `artifact_type` in `glassbox.v1.1` has a dedicated, zero-XSS Obsidian renderer supporting Customer and Developer lenses:

| Contract | `artifact_type` | Customer Lens Capabilities | Developer Lens Capabilities |
| :--- | :--- | :--- | :--- |
| **C3** | `source_manifest` | `ZeroPhiAttestation` synthetic badge, origin generator summary, bounded preview (`<= 25` rows) | Full generator parameters, preprocessing step chain, SHA-256 input/output digests |
| **C4** | `text_provenance` | Inline highlighted evidence spans with emerald support / red contradiction polarity and deterministic zero-math rule cards | Exact `[start, end)` character offsets, document IDs, rule thresholds, and provenance metadata |
| **C4** | `code_gate` | Plain-language gate verdict (`PASS`, `WARN`, `BLOCK`, `ESCALATE`) and rule category summary | Syntax-tokenized SQL, Python, `json_tool`, and `spark_plan` views with 1-indexed highlighted operator/rule lines |
| **C5** | `hitl_decision` | Amber `AUTONOMOUS DENIAL BLOCKED` interlock, clickable evidence deep-jumps, interactive live disposition or read-only replay lock | Immutable pre/post-resolution timeline snapshots, reviewer attribution, operator notes, and policy rule IDs |
| **C6** | `table_delta` | Before/after table parity badge, exact `0.00` `decimal_str` variance highlights, amber `<10 (Suppressed)` small-cell privacy badges | Reference vs. candidate SHA-256 parity checksums, typed column schemas, and suppressed-cell policy codes |
| **C7** | `metric_compare` | Baseline vs. candidate comparison cards (`bar_pair`, `partition_bars`, `grid_skip`, `gauge`) with semantic delta badges | Spark/Delta engine telemetry (shuffle read/write, disk spill, Delta files scanned/skipped, commit version, checksum parity) |
| **C7** | `json_state` | Changed-key summary and scoped state overview | Expandable RFC 6902 JSON Patch viewer (`add`, `remove`, `replace`, `move`, `copy`, `test` with canonical `"from"` wire alias) and before-state diff |
| **C7** | `rich_visual` | Declarative offline charts (`plotly_json`), geographic overlays (`geojson_map`), and formatted `markdown_table` views with KPI chips | Raw declarative visual spec inspection, series/feature metadata, and zero-CDN offline rendering |

---

## Quickstart & CLI Reference

### Prerequisites & Build

- Python **3.12** managed via `uv`
- Node.js **22** with `npm`

```bash
uv sync --locked
cd frontend && npm ci && npm run build && cd ..
```

### CLI Commands (`uv run glassbox ...`)

| Command | Description |
| :--- | :--- |
| `uv run glassbox --version` | Print package version and `glassbox.v1.1` contract schema version. |
| `uv run glassbox doctor [--offline] [--strict] [--json]` | Audit Python 3.12 runtime, Zero-JVM compliance, `127.0.0.1:8130` ownership, banned legacy ports, and read-only telemetry endpoints. |
| `uv run glassbox validate <paths...> [--json]` | Fail-closed validation of `.gbx.ndjson` bundles producing a C8 `TraceBundleReceipt` (2 MiB budget, synthetic attestation, zero secrets, zero host paths). |
| `uv run glassbox replay <paths...> [--host 127.0.0.1] [--port 8130] [--dist-dir <dir>] [--open\|--no-open]` | Serve validated `.gbx.ndjson` traces locally in the 2D Obsidian Instrument Panel (read-only replay mode). |
| `uv run glassbox export <paths...> --out <dir> [--title <title>] [--dist-dir <dir>] [--force] [--json]` | Export one or more validated traces into a self-contained static HTML bundle (`traces/manifest.json` + `.nojekyll`) with zero backend dependencies. |
| `uv run glassbox attach <sse_url> [--record <path>] [--host 127.0.0.1] [--port 8130] [--dist-dir <dir>] [--open\|--no-open]` | Proxy an upstream loopback AG-UI 1.0 SSE stream into the live workbench with SSRF/redirect guards and optional scrubbed `.gbx.ndjson` recording. |

Example replay of both bundled golden traces:

```bash
uv run glassbox validate fixtures/*.gbx.ndjson
uv run glassbox replay fixtures/prior_auth_golden.gbx.ndjson fixtures/lakehouse_golden.gbx.ndjson
```

Keyboard controls inside the workbench: `ArrowLeft` / `ArrowRight` step, `Space` play/pause, `0` jump to Stage 0 origin, `L` toggle Customer/Developer lens, `R` expand/collapse pipeline rail.

---

## Zero-Touch Pilots

Both domain pilots are fully isolated under `examples/` and operate 100% offline with synthetic data:

### 1. Prior-Auth Live HITL Pilot (`examples/prior_auth_pilot/`)

Demonstrates cyclic LangGraph policy evaluation (`Run 1/2 -> Run 2/2`), FastMCP tool interception, grounded clinical contradiction spans (`21d` vs `42d` therapy gap), and bi-directional HITL pause/resume across four synthetic ambiguity cases (`conflicting_pcp_specialist`, `missing_conservative_duration`, `expired_imaging_gt_90d`, `missing_cpt_modifier`):

```bash
# Deterministic offline recording + C8 receipt validation
uv run python -m examples.prior_auth_pilot.pilot_runner \
  --record-only --case conflicting_pcp_specialist --out /tmp/prior_auth_demo.gbx.ndjson

# Interactive live AG-UI 1.0 SSE workbench on http://127.0.0.1:8130
uv run python -m examples.prior_auth_pilot.pilot_runner --serve --case conflicting_pcp_specialist

# Upstream SSE mode for `glassbox attach`
uv run python -m examples.prior_auth_pilot.pilot_runner --upstream-sse --port 8131
uv run glassbox attach http://127.0.0.1:8131/events --record /tmp/attached_prior_auth.gbx.ndjson
```

### 2. Lakehouse Batch Showcase Pilot (`examples/lakehouse_pilot/`)

Pure-Python Zero-JVM lakehouse migration showcase exercising `source_manifest`, `code_gate` (`spark_plan`), `table_delta` (`0.00` `decimal_str` parity + `<10 (Suppressed)` small-cell privacy masking), `metric_compare` (Spark/Delta engine counters), and all three `rich_visual` renderers (`plotly_json`, `geojson_map`, `markdown_table`):

```bash
uv run python -m examples.lakehouse_pilot.pilot_runner \
  --out /tmp/lakehouse_showcase.gbx.ndjson --json
uv run glassbox validate /tmp/lakehouse_showcase.gbx.ndjson
uv run glassbox replay /tmp/lakehouse_showcase.gbx.ndjson
```

---

## Live AG-UI 1.0 SSE & Zero-Dependency Adapters

`src/adapters/` integrates external agent runtimes without adding heavy runtime dependencies to `pyproject.toml`:

- **`LangGraphGlassboxAdapter` (`src/adapters/langgraph_adapter.py`):** Wraps any graph implementing `CompiledGraphProtocol` (`astream_events(..., version="v2")`), tracks cyclic `(node_id, iteration)` state, emits RFC 6902 `STATE_DELTA` patches (`jsonpatch` with canonical `"from"` wire alias), correlates OTel/MLflow spans, and bridges HITL interrupts via `ResumeCommand` and an injected async `HitlResponderProtocol`.
- **`GlassboxFastMCPMiddleware` (`src/adapters/fastmcp_adapter.py`):** Lazily inherits `fastmcp.server.middleware.Middleware`, intercepts `tools/call` via `on_call_tool`, emits scrubbed `CodeGateArtifact(language="json_tool")` events, and records `ExecutionStatus.BLOCKED` while re-raising exceptions unmasked.
- **Live SSE Hub (`src/server/sse_hub.py`, `src/server/live_app.py`):** Monotonic 1-based SSE event IDs, `2 MiB` bounded replay buffer with `Last-Event-ID` catch-up, `15s` keepalive heartbeats, per-subscriber backpressure, per-run optimistic HITL lock (`artifact_id`), zero-echo scrubbing, and SSRF/DNS-rebinding/redirect-safe `validate_attach_url()`.

---

## GitHub Pages Multi-Scenario Static Export

`glassbox export` generates a zero-backend static bundle that works at both root paths and nested GitHub Pages subpaths (`base: "./"`, relative `traces/manifest.json`, `.nojekyll`, zero `/api/*` requests):

```bash
uv run python -m examples.lakehouse_pilot.pilot_runner \
  --out /tmp/lakehouse_showcase.gbx.ndjson --json

uv run glassbox export \
  fixtures/prior_auth_golden.gbx.ndjson \
  fixtures/lakehouse_golden.gbx.ndjson \
  /tmp/lakehouse_showcase.gbx.ndjson \
  --out _site \
  --title "glassbox-flow — Interactive Replay" \
  --force \
  --json
```

The repository ships `.github/workflows/pages.yml` to build and deploy this multi-scenario static site to GitHub Pages automatically on `v*` release tags or manual `workflow_dispatch`.

---

## Port Ownership, Privacy & Zero-JVM Invariants

- **Exclusive Owned Port:** `127.0.0.1:8130` (strictly loopback `127.0.0.1` or `localhost`).
- **Read-Only Telemetry Deep Links:** Default to MLflow 3 at `http://127.0.0.1:5050` (`GLASSBOX_MLFLOW_URI`) and Arize Phoenix at `http://127.0.0.1:6007` (`GLASSBOX_PHOENIX_URI`).
- **Banned Legacy Ports:** `:5000`, `:5432`, `:6006`, `:18080`, and `:8080` are rejected fail-closed by runtime config, trace validation, and frontend telemetry link sanitization.
- **Privacy & Zero-Leakage:**
  - 100% synthetic fixtures and traces attested via C3 `ZeroPhiAttestation`.
  - Small-cell suppression uses the exact `<10 (Suppressed)` marker; table previews are capped at `<= 25` rows; bundle size is capped at `<= 2 MiB`.
  - `AccessContext` records only boolean flags (`has_token_present`, `fail_closed_enforced`) and non-secret scope labels — zero raw tokens, credentials, or workstation paths.
- **Zero-JVM Law:** Pure Python 3.12 + TypeScript/React 19; `pyspark`, `delta-spark`, `py4j`, and OpenJDK are strictly forbidden and verified in `glassbox doctor` and CI.

---

## Visual Craft Gallery

Verified headless Chromium captures across offline replay, live HITL streaming, and universal lakehouse renderers (`1440x900` baselines; `1280x720` baselines also tracked under `docs/screenshots/`):

### Offline Replay & Dual-Lens Workbench (M2)

| Stage 0 Synthetic Origin (Customer Lens) | Grounded Policy Contradiction & Cyclic Retry |
| :---: | :---: |
| ![Stage 0 Origin](docs/screenshots/m2/01_stage0_origin_customer_1440x900.png) | ![Policy Grounding](docs/screenshots/m2/02_policy_grounding_customer_1440x900.png) |

| HITL Autonomous-Denial Interlock | Developer Lens Inspector & Telemetry Deep Links |
| :---: | :---: |
| ![HITL Interlock](docs/screenshots/m2/03_hitl_interlock_customer_1440x900.png) | ![Developer Lens](docs/screenshots/m2/04_developer_lens_inspector_1440x900.png) |

### Live AG-UI 1.0 SSE & Bi-Directional HITL (M3)

| Live Stream Paused at Amber HITL Gate | Post-Resolution Audit Card After Resume |
| :---: | :---: |
| ![Live HITL Paused](docs/screenshots/m3/m3_live_hitl_paused_1440x900.png) | ![Live HITL Resolved](docs/screenshots/m3/m3_live_hitl_resolved_1440x900.png) |

### Universal Lakehouse Renderers & Spark Plan Gate (M4)

| Table Delta Parity & Small-Cell Suppression (Customer Lens) | Metric Compare & Spark/Delta Telemetry (Developer Lens) |
| :---: | :---: |
| ![Table Delta Parity](docs/screenshots/m4/01_table_delta_parity_customer_1440x900.png) | ![Metric Compare Telemetry](docs/screenshots/m4/02_metric_compare_telemetry_developer_1440x900.png) |

| Rich Visual Suite: Plotly, GeoJSON & Markdown (Customer Lens) | Spark EXPLAIN Code Gate Highlights (Developer Lens) |
| :---: | :---: |
| ![Rich Visual Suite](docs/screenshots/m4/03_rich_visual_suite_customer_1440x900.png) | ![Spark Plan Code Gate](docs/screenshots/m4/04_spark_plan_code_gate_developer_1440x900.png) |

---

## Development & CI Verification

The `.github/workflows/ci.yml` workflow enforces three sequential gates (`python-gates`, `frontend-gates`, `e2e-chromium`). Run the full suite locally:

```bash
# Python lint, format, strict typecheck, import fences, and TS contract parity
uv run ruff check src examples scripts tests .agents/hooks
uv run ruff format --check src examples scripts tests .agents/hooks
uv run basedpyright
uv run basedpyright examples
uv run lint-imports
uv run python scripts/export_ts_contracts.py --check

# Offline Python unit & integration suites
uv run pytest tests/contracts tests/m1 tests/m2 tests/m3 tests/m4 -m "not live"

# Frontend typecheck, unit tests, and production bundle
cd frontend && npm ci && npm run typecheck && npm run test && npm run build && cd ..

# Playwright E2E suite (read-only baseline check; leaves committed screenshots untouched)
GLASSBOX_UPDATE_SCREENSHOTS=0 uv run pytest tests/e2e -v

# Opt-in screenshot baseline refresh (only when intentionally updating docs/screenshots/)
GLASSBOX_UPDATE_SCREENSHOTS=1 uv run pytest tests/e2e -v
```
