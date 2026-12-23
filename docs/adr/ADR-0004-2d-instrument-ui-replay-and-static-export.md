# ADR-0004 — 2D Instrument UI, Incremental Replay Engine & Unified Static Export

- **Status:** Accepted (Milestone M2, targeting exit tag `m2-ui-replay-verified`)
- **Milestone:** M2
- **Date:** 2026-12-23
- **Scope:** `frontend/` (excluding frozen `frontend/src/contracts/`), `src/server/`, `src/cli/replay_cmd.py`, `src/cli/export_cmd.py`, `src/cli/main.py`, `tests/m2/`, `tests/e2e/`

## Context

Milestones M0 and M1 froze the `glassbox.v1.1` contracts (`src/contracts/`, `frontend/src/contracts/`), `.importlinter` dependency fences, fail-closed `.agents/hooks/` guards, golden synthetic fixtures (`fixtures/`), and pure-Python SDK/validator/CLI stack (`src/sdk/`, `src/cli/`). Milestone M2 implements the first interactive human-facing surface on top of those frozen boundaries without introducing any backend database, live agent runner, or external CDN dependency.

Four architectural pressures govern M2:

1. **Clinical-Precision Legibility Without External Assets:** Enterprise and regulated healthcare reviewers require crisp typography, deterministic dark obsidian contrast, and offline/air-gapped reliability at both `1440x900` and `1280x720` with zero WebGL overhead and zero external font or script CDNs.
2. **Cyclic Topology Readability & Rendering Efficiency:** Agentic workflows contain self-loops and multi-node retry back-edges alongside forward DAG stages. Standard layered DAG engines scramble layer assignment when fed raw cycles, and broad React Flow store subscriptions cause unnecessary re-renders during timeline scrubbing.
3. **Live/Replay Parity & Prototype-Safe Patch Application:** M2 replays offline `.gbx.ndjson` bundles, while M3 will stream identical AG-UI 1.0 frames over live SSE. The client reducer must support incremental O(1) per-event appends, preserve retry frame history across same-`artifact_id` emissions, and reject prototype-pollution vectors inside untrusted RFC 6902 JSON Patch documents.
4. **Identical Local Replay and Zero-Backend Static Export:** Reviewers need one validated bundle layout served both interactively on loopback (`127.0.0.1:8130`) via `glassbox replay` and as a portable static directory via `glassbox export` that works unchanged at `/` or any URL subpath (such as `/subpath-demo/`).

## Decision

### 1. Offline-First 2D Obsidian Instrument Panel Stack

`frontend/` delivers the 2D clinical-precision instrument panel mandated by ADR-0001 using:

- **Core Toolchain:** Vite 6 (`vite.config.ts` with `base: "./"` and `sourcemap: false`), React 19, strict TypeScript (`tsc -b --noEmit`), Zustand 5, and Tailwind CSS v4 (`@tailwindcss/vite`).
- **CSS Layering:** `frontend/src/index.css` imports `@xyflow/react/dist/style.css` inside `layer(base)` (`@import "@xyflow/react/dist/style.css" layer(base);`) before `@import "tailwindcss";` so React Flow base rules never clobber Tailwind v4 utility classes, while mapping canonical obsidian tokens (`#090D14`, `#111827`, `#1A2234`, `#243047`, `#22D3EE`, `#10B981`, `#F59E0B`, `#EF4444`) into `@theme`.
- **Bundled Local Typography:** `@fontsource-variable/inter` and `@fontsource/jetbrains-mono` (`400`, `500`, `600`) ship directly in the Vite asset bundle with `font-variant-numeric: tabular-nums` utility rules—zero external CDN requests and zero runtime font fetches.
- **Explicit Exclusions:** Zero WebGL/Three.js contexts, zero HTML-injection sinks, zero runtime `eval()`, and zero CSS `stroke-dasharray` animation loops.

### 2. Locked 25/75 Pipeline Rail (`@xyflow/react` + `elkjs` + Declarative SVG)

Realizing ADR-0001's 25/75 viewport ratio in a compact horizontal strip, `PipelineRail.tsx` allocates ~25% of viewport height (`h-[25vh]`, clamped `176px–236px` by default; expandable to `h-[40vh]`, clamped `240px–380px`) to the locked top Pipeline Execution Rail and ~75% to the primary artifact and inspection workspace:

- **Acyclic-Only ELK Layering (`elkLayout.ts`):** Uses `elkjs` (`elk.algorithm: "layered"`, `elk.direction: "RIGHT"`) over forward acyclic edges only. Stage 0 origin nodes (`stage === "origin" && kind === "source"`) carry `elk.layered.layering.layerConstraint: "FIRST"` so every trace anchors left-to-right from its attested data origin.
- **Bottom-Routed Cyclic Edges (`GlassboxPulseEdge.tsx`):** Cyclic back-edges (`Boolean(edge.is_cyclic) || edge.source === edge.target`) are excluded from ELK layering and routed cleanly beneath the rail via smooth cubic Bezier paths with `EdgeLabelRenderer` iteration badges (`iter N · ...`). Active traversals animate strictly via declarative SVG `<animateMotion dur="1.6s" repeatCount="indefinite" />` pulse circles—zero CSS `stroke-dasharray` loops and zero imperative `requestAnimationFrame` animation engines.
- **Memoized Node & Edge Discipline (`GlassboxNode.tsx`):** Fixed `210×84px` (`NODE_WIDTH = 210`, `NODE_HEIGHT = 84`) nodes and custom edges are wrapped in `memo(...)`, with `NODE_TYPES` and `EDGE_TYPES` hoisted to module scope. `GlassboxNode` consumes explicit immutable `GlassboxNodeData` props and click callbacks rather than subscribing broadly to React Flow's internal store, keeping scrubbing responsive.

### 3. Transport-Agnostic O(1) Incremental `TimelineFrame` Reducer & Hardened RFC 6902 Engine

`frontend/src/store/replayAdapter.ts`, `frontend/src/store/useGlassboxStore.ts`, and `frontend/src/store/rfc6902.ts` separate event ingestion from transport:

- **Incremental Append API (M3 Live SSE Parity):** `reduceNextEvent(state, event)` produces the next `TimelineFrame` in O(1) incremental step work over carried snapshots rather than re-reducing the entire log per frame. `useGlassboxStore.appendEvent(event, followTail)` reuses the exact same reducer path so M3 live SSE streams plug into the store without altering view components.
- **Stage 0 Same-Iteration Enrichment:** When `glassbox.artifact.emitted` enriches an already-declared Stage 0 `source_manifest` sharing the same `(node_id, iteration, artifact_id)`, `hasEnrichedStage0Artifact` and `isSameIterationEnrichment` merge envelope fields and upsert by `artifact_id` in place—avoiding duplicate Stage 0 cards while landing reviewers directly on the enriched origin view.
- **Per-Iteration Retry Frame History:** `NodeExecutionSnapshot.artifactFramesByIteration` records every emitted artifact frame index per iteration rather than overwriting a single slot. Same-`artifact_id` retries and cyclic `Run 1/N` / `Run 2/N` pill jumps preserve complete historical navigation.
- **Single Hardened RFC 6902 Patch Applier (`rfc6902.ts`):** Blocks `FORBIDDEN_PROTOTYPE_KEYS` (`__proto__`, `constructor`, `prototype`) across pointer decoding, cloning, equality checks, traversal, and assignment; restricts object traversal to `isPlainObject()` own properties; and writes keys exclusively via `Object.defineProperty(...)`. Both `replayAdapter.ts` and `JsonStateView.tsx` share `applyJsonPatchSafe()` and `decodeJsonPointer()` directly—no duplicate local patch applier exists anywhere in the UI.

### 4. Five Pilot-Critical Artifact Renderers & Structured Fallback

`frontend/src/components/artifacts/` renders all 8 frozen `artifact_type` variants through 5 dedicated pilot-critical views plus `GenericArtifactCard`:

| Renderer | `artifact_type` | Key Design & Safety Guarantees |
| :--- | :--- | :--- |
| `SourceManifestView.tsx` | `source_manifest` | Zero-PHI attestation header, `<= 25`-row sample snapshot cap (`MAX_SAMPLE_ROWS = 25`), Amber `#F59E0B` styling for `"<10 (Suppressed)"` cells, `decimal_str` tabular numerals. |
| `TextProvenanceView.tsx` | `text_provenance` | Polarity lock: `supports` = Emerald `#10B981`, `contradicts` = Crimson `#EF4444` (never Amber), `absent` = muted slate; Unicode codepoint-safe `Array.from(doc.text)` character-offset slicing. |
| `CodeGateView.tsx` | `code_gate` | Pure-TypeScript `syntaxTokenizer.ts` (`tokenizeCode`) highlighting SQL/Spark `EXPLAIN FORMATTED` operators, keywords, strings, and numbers with zero external highlighter bundle or HTML-injection sinks. |
| `HitlDecisionView.tsx` | `hitl_decision` | Amber `#F59E0B` clinical interlock banner, `AUTONOMOUS DENIAL BLOCKED` badge when enforced, read-only replay interlock (`Replay Mode (Read-Only) — Live HITL disposition enabled in M3`), disabled action buttons, and clickable `evidence_refs` jumping straight to grounded citations. |
| `JsonStateView.tsx` | `json_state` | Dual-lens default: Customer Lens defaults collapsed, Developer Lens defaults auto-expanded (resetting on `${lens}:${envelope.artifact_id}`); invokes shared `applyJsonPatchSafe()` with fail-closed alert banner on blocked patches. |
| `GenericArtifactCard.tsx` | `table_delta`, `metric_compare`, `rich_visual`, fallback | Purpose-built tabular/KPI/spec views for `table_delta` (with small-cell suppression), `metric_compare`, and `rich_visual`, plus a generic key-value fallback and read-only raw JSON drawer in Developer Lens. |

Bounded `display_meta` chips, lineage value highlighting, and truncated SHA-256 display helpers live in `displayMeta.tsx`. Header, scrubber, contextual event card, artifact stage, and telemetry footer live in `frontend/src/components/chrome/`.

### 5. Unified Relative Static Bundle Layout & Atomic Fail-Closed Export

Both serving modes consume the identical relative bundle contract so client behavior never diverges between local replay and static hosting:

```text
./index.html
./assets/*
./traces/manifest.json
./traces/<slug>.gbx.ndjson
./.nojekyll
```

- **Relative Client Fetching (`useGlassboxStore.ts`):** Always requests `./traces/manifest.json` and `./traces/${entry.file}` (never leading-slash `/traces/...`), allowing the same built bundle to run at `/` or any subpath (verified under `/subpath-demo/`).
- **Shared Server Layer (`src/server/static_app.py`):** Centralizes collision-safe `sanitize_trace_slug()`, fail-closed `prepare_validated_traces()` (reusing `src/sdk/validator.py`'s `TraceValidator`), `PhiSecretScrubber`-verified `build_manifest_payload()`, `resolve_dist_dir()`, and `create_replay_app()`. Placing this module in `src/server/` preserves the `.importlinter` hierarchy (`src.cli -> src.server -> src.adapters -> src.sdk -> src.config -> src.contracts`) while sharing one preparation path between `replay` and `export`.
- **Loopback Replay Server (`src/cli/replay_cmd.py`):** Validates runtime config (loopback-only host and port policy defaulting to `127.0.0.1:8130`), validates every trace fail-closed before binding `uvicorn`, disables FastAPI docs/OpenAPI routes, rejects `/manifest.json` with HTTP `404`, serves allowlisted `/traces/{trace_file:path}` NDJSON files with `Cache-Control: no-store`, and defaults to `--no-open`.
- **Atomic Static Export (`src/cli/export_cmd.py`):** Validates all traces fail-closed before touching the filesystem, rejects regular-file destinations or non-empty directories without `--force`, copies `frontend/dist` + validated traces + `./traces/manifest.json` + empty `./.nojekyll` into a sibling staging temp directory (`0o755`), and promotes via rename with rollback backup swap on failure. Supports `--json` machine-readable output.
- **CLI Registration (`src/cli/main.py`):** Registers `replay` and `export` alongside M1's `validate` and `doctor`.

### 6. Read-Only Developer Lens Deep Links & Port Policy

`frontend/src/store/telemetryLinks.ts` and `TelemetryFooter.tsx` resolve correlation pointers safely:

- **Defaults:** MLflow 3 at `http://127.0.0.1:5050` and Arize Phoenix at `http://127.0.0.1:6007` (populated via `manifest.telemetry_base_uris`).
- **Validation & Filtering:** Accepts only `http:` and `https:` URLs, rejects URLs containing basic-auth credentials (`username` or `password`), and rejects all banned legacy ports (`:5000`, `:5432`, `:6006`, `:18080`, `:8080`).

## Consequences & Trade-Offs

### Positive
- **Zero Drift Between Replay and Static Export:** One validated bundle layout, one `TraceValidator` gate, and one React UI serve both `127.0.0.1:8130` local inspection and portable subpath static deployments.
- **Offline, Air-Gapped & Compression-Safe:** Local `@fontsource` fonts, `base: "./"`, pure-TS syntax tokenization, and obsidian 2D geometry eliminate external network dependencies, WebGL failures, and screen-share aliasing.
- **Defense-in-Depth Client & Server Hygiene:** Fail-closed scrubbing on manifest generation, allowlisted trace serving, `Cache-Control: no-store`, zero HTML-injection sinks, and prototype-pollution-hardened RFC 6902 patching protect reviewers from malformed or hostile trace inputs.
- **M3 Live-Stream Readiness:** `useGlassboxStore.appendEvent()` and `reduceNextEvent()` establish the exact O(1) state transition seam required for M3 live SSE and interactive HITL extensions.

### Negative / Trade-Offs
- **Top Rail Vertical Budget at `1280x720`:** Pinning the horizontal rail at `25vh` (`176px–236px`) prioritizes immediate DAG comprehension while requiring disciplined compact headers and scrollable artifact surfaces inside the remaining ~75% height.
- **Pure-TS Tokenizer Scope:** Hand-rolled tokenization in `syntaxTokenizer.ts` covers SQL, Python, Spark `EXPLAIN FORMATTED`, and JSON without pulling in heavy highlighter bundles, trading exhaustive grammar coverage for zero XSS risk and tiny offline bundle size.
- **Compact Renderers for Non-Pilot Variants:** `table_delta`, `metric_compare`, and `rich_visual` share `GenericArtifactCard.tsx` in M2; richer interactive delta/chart surfaces remain cleanly additive for subsequent milestones without disturbing frozen contracts.

## Frozen-Fence Compliance & Forward Handoff

Milestone M2 leaves every pre-existing frozen governance boundary completely untouched:

- `src/contracts/` — untouched
- `src/sdk/` — untouched
- `pyproject.toml` and `uv.lock` — untouched
- `.importlinter` — untouched
- `.agents/` (rules, `hooks.json`, and `PreToolUse` scripts) — untouched
- `fixtures/` — untouched
- `frontend/src/contracts/` — untouched
- `tests/contracts/` and `tests/m1/` — untouched
- `.gitignore` — untouched

M3 live SSE streaming and interactive HITL disposition endpoints build cleanly on `useGlassboxStore.appendEvent()`, `src/server/`, and the frozen `src/contracts/` and `src/sdk/` layers without modifying the static replay contract or weakening M2 read-only interlocks in replay mode.
