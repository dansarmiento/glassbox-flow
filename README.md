<div align="center">

# glassbox-flow

**Zero-pollution observability workbench, strict AG-UI 1.0 contract spine, and dual-lens live inspector for agentic workflows and lakehouse pipelines.**

[![CI](https://img.shields.io/github/actions/workflow/status/dansarmiento/glassbox-flow/ci.yml?branch=main&style=flat-square&label=CI)](https://github.com/dansarmiento/glassbox-flow/actions/workflows/ci.yml)
[![Live Demo](https://img.shields.io/badge/Live_Demo-GitHub_Pages-22D3EE?style=flat-square)](https://dansarmiento.github.io/glassbox-flow/)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)
![Schema glassbox.v1.1](https://img.shields.io/badge/Schema-glassbox.v1.1-10B981?style=flat-square)
![Zero-JVM](https://img.shields.io/badge/Runtime-Zero--JVM-F59E0B?style=flat-square)
[![MIT License](https://img.shields.io/badge/License-MIT-94A3B8?style=flat-square)](LICENSE)

[Live Demo](#live-interactive-demo) · [Showcase Gallery](#visual-showcase-gallery) · [Renderers](#88-universal-artifact-renderers) · [Architecture](#architecture--frozen-contract-spine) · [Quickstart](#quickstart--cli-reference) · [Ports & Security](#registered-port-map--privacy-invariants)

</div>

![glassbox-flow Live AG-UI 1.0 SSE workbench paused at the amber AUTONOMOUS DENIAL BLOCKED HITL clinical review gate](docs/screenshots/m3/m3_live_hitl_paused_1440x900.png)

<p align="center"><em>Live AG-UI 1.0 SSE stream (<code>run-834c74a54428</code>) halted at <code>PAUSED (HITL)</code> with the cyclic <code>Run 1/2 → Run 2/2</code> Hybrid Rail, <code>100% SYNTHETIC — ZERO PHI</code> attestation, amber <code>AUTONOMOUS DENIAL BLOCKED</code> interlock, grounded evidence chips, and interactive clinician disposition controls.</em></p>

---

## Live Interactive Demo

> [!TIP]
> **Explore immediately with zero backend setup:** [**https://dansarmiento.github.io/glassbox-flow/**](https://dansarmiento.github.io/glassbox-flow/)
>
> Hosted directly on GitHub Pages via [`glassbox export`](.github/workflows/pages.yml), the static workbench runs a **zero-server multi-scenario replay** entirely in your browser (`base: "./"`, relative `traces/manifest.json`, `.nojekyll`, zero `/api/*` requests):
>
> - **Prior-Auth Golden** — Cyclic policy verification (`Run 1/2 → Run 2/2`), multi-author clinical contradiction spans, and read-only HITL escalation.
> - **Lakehouse Golden** — Compact ETL parity, schema/guardrail verification, and typed engine artifact replay.
> - **Lakehouse Showcase** — Zipfian 1.2M synthetic claims migration featuring `$0.00` USD parity, `<10 (Suppressed)` privacy masking, Spark physical plan annotations, Delta telemetry, and declarative Plotly / GeoJSON / Markdown visuals.

---

## Why GlassBox Flow?

Most workflow inspectors trade auditability for heavy WebGL decoration or leak internal telemetry into UI bundles. `glassbox-flow` v1.0.0 (`glassbox.v1.1`) treats inspection as a deterministic, fail-closed engineering instrument built on **pure Python 3.12 (`uv`)** and **React 19 / TypeScript / Vite / Tailwind v4**:

| Design Pillar | Implementation |
| :--- | :--- |
| **25/75 2D Obsidian Instrument Panel** | Compact ELK + React Flow topology rail (~25% height) paired with a high-density artifact inspector (~75% height). Uses Obsidian dark tokens (`#090D14` canvas, `#111827` panels, `#1A2234` headers, `#243047` borders, `#22D3EE` active cyan, `#10B981` pass emerald, `#F59E0B` interlock amber, `#EF4444` block red), declarative SVG `<animateMotion>` packets, and self-hosted `Inter` + `JetBrains Mono` with `tabular-nums`. Zero WebGL, zero external CDNs, `< 512 KiB` entry JS chunk. |
| **Dual Customer / Developer Lens** | Instant toggle (`L`) between **Customer Lens** (plain-language verdicts, KPI summaries, privacy badges, HITL interlocks) and **Developer Lens** (RFC 6902 JSON patches, syntax-tokenized Spark EXPLAIN plans, engine counters, SHA-256 digests, and read-only MLflow 3 / Phoenix deep links). |
| **Zero-PHI · Zero-JVM · Fail-Closed** | 100% synthetic data attested via `ZeroPhiAttestation`, `<10 (Suppressed)` small-cell privacy masking, `<= 25` row previews, `<= 2 MiB` trace receipts, zero-echo secret/host-path scrubbing, and strict Zero-JVM enforcement (no `pyspark`, `delta-spark`, `py4j`, or OpenJDK anywhere in the dependency graph). |

---

## Visual Showcase Gallery

Verified headless Chromium captures at `1440x900` (`1280x720` baselines are also tracked under `docs/screenshots/`).

### Agentic Healthcare / Prior-Auth Flow

| Stage 0 Synthetic Origin · Customer Lens | Multi-Author Policy Grounding · Customer Lens |
| :---: | :---: |
| ![Stage 0 Synthetic Origin](docs/screenshots/m2/01_stage0_origin_customer_1440x900.png) | ![Multi-Author Policy Grounding](docs/screenshots/m2/02_policy_grounding_customer_1440x900.png) |
| `source_manifest` verifying `Synthea v3.3.0` (`seed=202612`, 500 synthetic patients), 8 CMS NCD/LCD policies, 13/13 Kahn DQD checks, and the 3-step prep enrichment chain under `100% SYNTHETIC — ZERO PHI`. | `text_provenance` on cyclic `Run 2/2` (`iter 2 · Contradiction re-verify`) contrasting the emerald PCP claim (6 weeks PT) against the red PT attendance log (21 elapsed calendar days vs 42-day threshold) with `[start:end]` offsets. |

| Live HITL Interlock — Paused · Customer Lens | Live HITL Interlock — Resolved · Customer Lens |
| :---: | :---: |
| ![Live HITL Interlock Paused](docs/screenshots/m3/m3_live_hitl_paused_1440x900.png) | ![Live HITL Interlock Resolved](docs/screenshots/m3/m3_live_hitl_resolved_1440x900.png) |
| Live SSE stream (`run-834c74a54428`) stopped at `PAUSED (HITL)` with `AUTONOMOUS DENIAL BLOCKED`, `POL-LMRI-2026 (CMS-LCD-L34220)` rationale, 4 evidence chips, note input, and 4 interactive disposition actions. | Post-resume `COMPLETED` stream (`Step 49 / 55`) showing the immutable `REQUEST_MORE_INFO` resolution card with UTC timestamp, `clinician_operator` attribution, operator rationale note, and read-only lock. |

| Replay HITL Interlock · Customer Lens | Developer Lens & RFC 6902 Inspector |
| :---: | :---: |
| ![Replay HITL Interlock](docs/screenshots/m2/03_hitl_interlock_customer_1440x900.png) | ![Developer Lens RFC 6902 Inspector](docs/screenshots/m2/04_developer_lens_inspector_1440x900.png) |
| Read-only `hitl_decision` gate for `syn-p-00412` (`CPT 72148`, `CMS-LCD-L33721`) locking live disposition buttons during offline/static replay while keeping grounded evidence deep-jumps clickable. | `json_state` diff (`langgraph.prior_auth_state`, `iter 1 → 2`) displaying 4 updated field transitions, expandable RFC 6902 patch table (`REPLACE /iteration`), and footer links to `MLflow :5050` and `Phoenix :6007`. |

### Lakehouse & Analytics Flow

| `TableDeltaView` — `$0.00` Parity & `<10` Suppression · Customer Lens | `MetricCompareView` & Engine Telemetry · Developer Lens |
| :---: | :---: |
| ![TableDelta Parity and Small-Cell Suppression](docs/screenshots/m4/01_table_delta_parity_customer_1440x900.png) | ![MetricCompare and Engine Telemetry](docs/screenshots/m4/02_metric_compare_telemetry_developer_1440x900.png) |
| Side-by-side DuckDB reference vs migrated candidate rollup (`480 rows · 0.0% null`, `$0.00` aggregate and per-cohort USD drift) with amber `<10 (Suppressed)` badges masking rare cohorts (`omop-rare-98`, `omop-rare-99`). | `bar_pair` runtime comparison (`28.00 seconds` AQE + Delta skipping vs unoptimized baseline) with shuffle read/write (`176.0 MB` / `136.0 MB`), `0 B` spill, `50 (71.4%)` Delta files skipped (`v42`), verified checksum, and `MLflow 3 (:5050)` / `Phoenix (:6007)` trace pointers. |

| `RichVisualView` Suite — Dual-Panel Plotly · Customer Lens | Spark Physical Plan `CodeGate` · Developer Lens |
| :---: | :---: |
| ![RichVisual Dual-Panel Plotly Suite](docs/screenshots/m4/03_rich_visual_suite_customer_1440x900.png) | ![Spark Physical Plan CodeGate](docs/screenshots/m4/04_spark_plan_code_gate_developer_1440x900.png) |
| Declarative zero-CDN `plotly_json` chart from the 3-artifact Executive Lakehouse Visual Pack (`plotly_json`, `geojson_map`, `markdown_table`), pairing 4 KPI chips (`1.72x` speedup, `71.4%` skip, `0.00 USD` drift, `0 bytes` spill) with runtime bar and commit latency trend panels (`v38`–`v42`). | `spark_plan` view (`AdaptiveSparkPlan isFinalPlan=true`, 11 lines) with operator jump chips (`SortMergeJoin → BroadcastHashJoin L6`, `AQEShuffleRead L4`, `FileScan pruning L9`), inline optimization callouts (50/70 files skipped), and `3/3 Passed` AST/plan checks. |

---

## 8/8 Universal Artifact Renderers

Every payload in `glassbox.v1.1` is discriminated by the 8-way `artifact_type` union (`kind` is reserved strictly for `TopologyNode.kind`) and rendered with zero-XSS declarative components:

| Contract | `artifact_type` | Customer Lens | Developer Lens |
| :--- | :--- | :--- | :--- |
| **C3** | `source_manifest` | `ZeroPhiAttestation` badge, generator summary, bounded preview (`<= 25` rows) | Generator parameters, enrichment chain, SHA-256 input/output digests |
| **C4** | `text_provenance` | Inline emerald support / red contradiction spans and zero-math rule cards | Exact `[start, end)` character offsets, document IDs, rule thresholds |
| **C4** | `code_gate` | Plain-language gate verdict (`PASS`, `WARN`, `BLOCK`, `ESCALATE`) and category | Tokenized SQL, Python, `json_tool`, and `spark_plan` views with 1-indexed highlights |
| **C5** | `hitl_decision` | Amber `AUTONOMOUS DENIAL BLOCKED` interlock, evidence chips, live/replay controls | Pre/post-resolution snapshots, reviewer attribution, operator notes, rule IDs |
| **C6** | `table_delta` | Before/after parity badge, exact `0.00` `decimal_str` drift, `<10 (Suppressed)` pills | Reference vs candidate SHA-256 checksums, column schemas, suppression codes |
| **C7** | `metric_compare` | Comparison cards (`bar_pair`, `partition_bars`, `grid_skip`, `gauge`) with delta badges | Shuffle read/write, disk spill, Delta files scanned/skipped, commit version, checksum |
| **C7** | `json_state` | Changed-key summary and scoped state overview | Expandable RFC 6902 patch viewer (`add`/`remove`/`replace`/`move`/`copy`/`test`, `"from"` alias) |
| **C7** | `rich_visual` | Declarative offline `plotly_json`, `geojson_map`, and `markdown_table` + KPI chips | Raw declarative visual spec inspection, series/feature metadata, zero-CDN rendering |

---

## Architecture & Frozen Contract Spine

```mermaid
flowchart LR
  CLI["src.cli"] --> SRV["src.server"]
  SRV --> ADP["src.adapters"]
  ADP --> SDK["src.sdk"]
  SDK --> CFG["src.config"]
  CFG --> CTR["src.contracts (AST-pure leaf)"]
```

- **Strict Import Fences (`.importlinter`):** Enforces the exact unidirectional chain above and isolates `src.contracts` (imports only Python 3.12 stdlib, `pydantic` v2, and intra-package `src.contracts.*`) and `src.sdk`.
- **Frozen Pydantic v2 Spine (`glassbox.v1.1`):** All models inherit `ConfigDict(extra="forbid", frozen=True)`, reject `NaN`/`±Inf`, require UTC timezone-aware datetimes, use `StrEnum` categoricals, strict `decimal_str` monetary values, and bounded `display_meta` (`<= 12` keys, `<= 120` chars/value).
- **Canonical AG-UI 1.0 Event Envelope:** Attaches C1 `GlassboxMetadata` at `BaseEvent.metadata["glassbox"]` and declares five domain custom events: `glassbox.topology.declared`, `glassbox.origin.manifest`, `glassbox.edge.traversed`, `glassbox.guardrail.evaluated`, and `glassbox.artifact.emitted`.
- **Single-Source Python → TypeScript Codegen:** `uv run python scripts/export_ts_contracts.py --check` enforces zero drift against [`frontend/src/contracts/glassbox.v1.1.schema.json`](frontend/src/contracts/glassbox.v1.1.schema.json) and [`frontend/src/contracts/generated.ts`](frontend/src/contracts/generated.ts).
- **Zero-Dependency Adapters & Live SSE Hub:**
  - [`LangGraphGlassboxAdapter`](src/adapters/langgraph_adapter.py) — Wraps `CompiledGraphProtocol`, tracks cyclic `(node_id, iteration)` state, emits RFC 6902 `STATE_DELTA` patches, correlates OTel/MLflow IDs, and bridges HITL interrupts.
  - [`GlassboxFastMCPMiddleware`](src/adapters/fastmcp_adapter.py) — Lazily intercepts `tools/call`, emits scrubbed `code_gate` (`json_tool`) events, and records `ExecutionStatus.BLOCKED` while re-raising errors unmasked.
  - [`sse_hub.py`](src/server/sse_hub.py) & [`live_app.py`](src/server/live_app.py) — 1-based SSE IDs, `2 MiB` bounded `Last-Event-ID` catch-up buffer, `15s` heartbeats, optimistic per-run HITL lock (`artifact_id`), zero-echo scrubbing, and SSRF/DNS-rebinding/redirect-safe `validate_attach_url()`.

### Architecture Decision Records

| ADR | Scope |
| :--- | :--- |
| [ADR-0001](docs/adr/ADR-0001-2d-glass-box-instrument-panel.md) | 2D glass-box instrument panel over 3D/WebGL factories |
| [ADR-0002](docs/adr/ADR-0002-agui-event-spine-and-frozen-contracts.md) | AG-UI 1.0 event spine, telemetry pointers, and frozen `glassbox.v1.1` contracts |
| [ADR-0003](docs/adr/ADR-0003-pure-python-sdk-scrubber-and-cli.md) | Pure-Python SDK, fail-closed scrubber, trace validator, and offline CLI |
| [ADR-0004](docs/adr/ADR-0004-2d-instrument-ui-replay-and-static-export.md) | 2D instrument UI, incremental replay engine, and unified static export |
| [ADR-0005](docs/adr/ADR-0005-live-sse-adapters-and-zero-touch-pilot.md) | Live AG-UI 1.0 SSE adapters, bi-directional HITL workbench, and Prior-Auth pilot |
| [ADR-0006](docs/adr/ADR-0006-lakehouse-renderers-packaging-and-v1-release.md) | Lakehouse renderers, production packaging, and `v1.0.0` public release |

---

## Quickstart & CLI Reference

**Prerequisites:** Python **3.12** managed via `uv`, and Node.js **22** with `npm`.

```bash
uv sync --locked
cd frontend && npm ci && npm run build && cd ..
```

### CLI Commands (`uv run glassbox ...`)

| Command | Purpose |
| :--- | :--- |
| `uv run glassbox --version` | Print package version (`1.0.0`) and contract schema (`glassbox.v1.1`). |
| `uv run glassbox doctor [--offline] [--strict] [--json]` | Audit Python 3.12, Zero-JVM compliance, `127.0.0.1:8130` ownership, banned ports, and telemetry endpoints. |
| `uv run glassbox validate <paths...> [--json]` | Fail-closed `.gbx.ndjson` validation returning a C8 `TraceBundleReceipt` (size, synthetic, secret, host-path checks). |
| `uv run glassbox replay <paths...> [--host 127.0.0.1] [--port 8130] [--dist-dir <dir>] [--open\|--no-open]` | Serve validated `.gbx.ndjson` traces locally in read-only replay mode. |
| `uv run glassbox export <paths...> --out <dir> [--title <title>] [--dist-dir <dir>] [--force] [--json]` | Build a self-contained static HTML replay bundle (`traces/manifest.json` + `.nojekyll`). |
| `uv run glassbox attach <sse_url> [--record <path>] [--host 127.0.0.1] [--port 8130] [--dist-dir <dir>] [--open\|--no-open]` | Proxy a loopback AG-UI 1.0 SSE stream with SSRF/redirect guards and optional scrubbed recording. |

### Replay Bundled Golden Traces

```bash
uv run glassbox validate fixtures/*.gbx.ndjson
uv run glassbox replay fixtures/prior_auth_golden.gbx.ndjson fixtures/lakehouse_golden.gbx.ndjson
```

**Keyboard shortcuts:** `ArrowLeft` / `ArrowRight` step · `Space` play/pause · `0` jump to Stage 0 · `L` toggle Customer/Developer lens · `R` toggle rail.

### Zero-Touch Pilot Runners

Both domain showcases live under `examples/` and execute 100% offline with synthetic data:

```bash
# 1. Prior-Auth Live HITL Pilot (4 synthetic ambiguity cases)
#    conflicting_pcp_specialist | missing_conservative_duration | expired_imaging_gt_90d | missing_cpt_modifier
uv run python -m examples.prior_auth_pilot.pilot_runner \
  --record-only --case conflicting_pcp_specialist --out /tmp/prior_auth_demo.gbx.ndjson
uv run python -m examples.prior_auth_pilot.pilot_runner --serve --case conflicting_pcp_specialist

# Upstream SSE + `glassbox attach` workflow
uv run python -m examples.prior_auth_pilot.pilot_runner --upstream-sse --port 8131
uv run glassbox attach http://127.0.0.1:8131/events --record /tmp/attached_prior_auth.gbx.ndjson

# 2. Lakehouse Batch Showcase Pilot (Zero-JVM; exercises all 8 artifact types)
uv run python -m examples.lakehouse_pilot.pilot_runner --out /tmp/lakehouse_showcase.gbx.ndjson --json
uv run glassbox validate /tmp/lakehouse_showcase.gbx.ndjson
uv run glassbox replay /tmp/lakehouse_showcase.gbx.ndjson
```

### Multi-Scenario Static Export (GitHub Pages Bundle)

Matches [`.github/workflows/pages.yml`](.github/workflows/pages.yml) (auto-deploys on `v*` tags or manual dispatch):

```bash
uv run glassbox export \
  fixtures/prior_auth_golden.gbx.ndjson \
  fixtures/lakehouse_golden.gbx.ndjson \
  /tmp/lakehouse_showcase.gbx.ndjson \
  --out _site \
  --title "glassbox-flow — Interactive Replay" \
  --force \
  --json
```

---

## Registered Port Map & Privacy Invariants

| Address / Port | Role | Policy |
| :--- | :--- | :--- |
| `127.0.0.1:8130` | `glassbox-flow` workbench & live SSE hub | Exclusively owned; loopback only (`127.0.0.1` / `localhost`) |
| `http://127.0.0.1:5050` | MLflow 3 telemetry (`GLASSBOX_MLFLOW_URI`) | Read-only Developer Lens deep link |
| `http://127.0.0.1:6007` | Arize Phoenix telemetry (`GLASSBOX_PHOENIX_URI`) | Read-only Developer Lens deep link |
| `:5000`, `:5432`, `:6006`, `:18080`, `:8080` | Banned legacy ports | Rejected fail-closed in config, validation, and UI link sanitization |

- **Synthetic Provenance Only:** All fixtures and showcase traces carry C3 `ZeroPhiAttestation`; zero real PHI or PII.
- **Bounded Disclosures:** Exact `<10 (Suppressed)` small-cell privacy masking, `<= 25` sample rows per preview, and `<= 2 MiB` (`2,097,152` bytes) per trace bundle.
- **Zero-Secret & Zero-Host-Path Hygiene:** `AccessContext` stores only boolean flags (`has_token_present`, `fail_closed_enforced`) and non-secret scope labels. Scrubbers and CI reject PATs, bearer tokens, JWTs, basic-auth URL credentials, non-synthetic email addresses, and workstation home paths.
- **Zero-JVM Enforcement:** `pyspark`, `delta-spark`, `py4j`, and OpenJDK are barred from `pyproject.toml`, `uv.lock`, and runtime imports, verified continuously by `glassbox doctor` and CI.

---

## Development & CI Verification

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs three sequential gates (`python-gates`, `frontend-gates`, `e2e-chromium`). Reproduce locally:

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

# Frontend typecheck, Vitest suite, and production bundle (< 512 KiB entry chunk, Zero-CDN)
cd frontend && npm ci && npm run typecheck && npm run test && npm run build && cd ..

# Playwright E2E suite (read-only verification; preserves committed screenshots)
GLASSBOX_UPDATE_SCREENSHOTS=0 uv run pytest tests/e2e -v
```

---

## License

Released under the [MIT License](LICENSE).
