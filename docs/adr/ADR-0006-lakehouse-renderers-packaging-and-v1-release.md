# ADR-0006 — Lakehouse Artifact Renderers, Production Packaging & v1.0.0 Public Release

- **Status:** Accepted (Milestone M4, `v1.0.0` Public Release)
- **Milestone:** M4
- **Date:** 2026-12-23
- **Base Baseline:** `m3-live-pilot-verified` (`f349b25c406e107cc1a98d53bcc04abcf8833e7a`)
- **Scope:** `frontend/src/components/artifacts/`, `frontend/src/components/chrome/`, `frontend/vite.config.ts`, `examples/lakehouse_pilot/`, `src/cli/export_cmd.py`, `src/cli/main.py`, `src/__init__.py`, `pyproject.toml`, `uv.lock`, `frontend/package.json`, `frontend/package-lock.json`, `.github/workflows/`, `README.md`, `tests/m4/`, `tests/e2e/test_m4_visual_craft.py`, `tests/e2e/test_m2_visual_craft.py`, `tests/e2e/test_m3_live_hitl.py`, `docs/screenshots/m4/`

## Context

Milestones M0–M3 (sealed at tag `m3-live-pilot-verified`, commit `f349b25c406e107cc1a98d53bcc04abcf8833e7a`, see [ADR-0005](./ADR-0005-live-sse-adapters-and-zero-touch-pilot.md)) established the frozen `glassbox.v1.1` contract spine, the pure-Python SDK/scrubber/validator/CLI stack, zero-dependency lazy LangGraph v2 and FastMCP 2.x adapters, the bi-directional loopback AG-UI 1.0 SSE workbench with interactive HITL pause/resume, and the zero-touch Prior-Auth pilot. At the close of M3, five of the eight `glassbox.v1.1` artifact types had dedicated typed React views while `table_delta`, `metric_compare`, and `rich_visual` still fell back to `GenericArtifactCard`.

Milestone M4 completes `glassbox-flow` for its **`v1.0.0` public release** by closing the remaining three artifact renderers, adding Spark physical-plan operator diff highlighting, shipping a deterministic offline Lakehouse batch showcase, polishing static GitHub Pages exports, adding Ubuntu Linux CI parity, and aligning package metadata to `1.0.0`. Five constraints governed every decision:

1. **Frozen Contract & Runtime Core:** `src/contracts/`, `src/sdk/`, `src/adapters/`, `src/server/`, `.importlinter`, `.agents/`, `fixtures/`, `frontend/src/contracts/`, and `tests/{contracts,m1,m2,m3}/` remain 100% untouched.
2. **Zero-Dependency Visual Surface & Zero-XSS Posture:** Data-rich charts, geospatial projections, and Markdown tables must render strictly in local 2D React/SVG/DOM with zero heavyweight visualization bundles, zero WebGL, zero `dangerouslySetInnerHTML` sinks, and zero external CDN requests.
3. **Exact Monetary Precision & Dual-Lens Separation:** Financial values encoded as `decimal_str` must never suffer IEEE-754 floating-point drift, and engine-level compute telemetry must stay scoped to Developer Lens.
4. **Minimal Packaging Alignment Only:** Advancing from `0.1.0` to `1.0.0` must touch only version metadata with zero Python or npm dependency additions or lockfile churn, preserving the Zero-JVM law.
5. **Cross-Platform CI Determinism & Public-Repo Hygiene:** GitHub Actions on Ubuntu Linux must enforce full Python, frontend, bundle-size, and Chromium E2E gates without font-hinting dirty diffs or private metadata leaks.

## Decision

### 1. Complete 8/8 Typed Artifact Renderers & `spark_plan` Operator Diff Strip

M4 completes full typed frontend coverage across all eight `glassbox.v1.1` `artifact_type` discriminators while preserving the defensive fallback path:

- **Three New Dedicated Renderers (`frontend/src/components/artifacts/`):**
  - `TableDeltaView.tsx` (`table_delta`): Renders source/target parity deltas, row-count reconciliation, exact string-formatted monetary parity fields, and amber `<10 (Suppressed)` small-cell privacy badges.
  - `MetricCompareView.tsx` (`metric_compare`): Displays baseline-versus-optimized metric comparisons with explicit deltas, chart hints, and Dual-Lens-gated `EngineTelemetry` cards.
  - `RichVisualView.tsx` (`rich_visual`): Renders declarative visual payloads (`plotly_json`, `geojson_map`, and `markdown_table`) purely in local React/SVG/DOM.
- **Additive `spark_plan` Highlighting (`CodeGateView.tsx`):**
  - Extends `CodeGateView` with an additive physical-plan operator summary strip (`buildSparkPlanChips`, `data-testid="spark-plan-operator-strip"`) restricted strictly to `language === "spark_plan"`.
  - Surfaces clickable operator chips highlighting `SortMergeJoin -> BroadcastHashJoin` plan rewrites, `AQEShuffleRead`, `AQE Skew Split` (`isSkew=true`), and `FileScan pruning` callouts without altering SQL, Python, or `json_tool` views.
- **Routing & Defensive Fallback (`ArtifactStage.tsx`, `GenericArtifactCard.tsx`):**
  - Routes all `8/8` `artifact_type` variants to dedicated typed views in `ArtifactStage.tsx` (re-exported via `frontend/src/components/artifacts/index.ts`).
  - Retains `GenericArtifactCard.tsx` and its unit suite (`GenericArtifactCard.test.tsx`) completely untouched as a defensive fallback for unforeseen or future contract extensions.

### 2. Zero-Dependency 2D Obsidian SVG/DOM `RichVisualView`

Rather than bundling Plotly.js, WebGL shaders, or external mapping libraries (~1 MB+ uncompressed/minified bloat and complex CSP/offline risks), `RichVisualView.tsx` implements three self-contained 2D React/SVG/DOM renderers tailored to the Obsidian dark instrument palette:

- **`plotly_json`:** Supports `bar`, `scatter`, and `pie` trace types plus `layout.grid` multi-panel layouts in crisp 2D SVG, with a safe tabular fallback whenever an input contains unsupported trace types or configurations.
- **`geojson_map`:** Projects GeoJSON geometries using pure 2D SVG bounding-box math with an explicit zero-span guard so degenerate point or constant-coordinate bounds render cleanly without division-by-zero or `NaN` SVG attributes.
- **`markdown_table`:** Parses table content into an AST rendered strictly as React DOM elements with:
  - strict `http`/`https` link scheme allowlisting,
  - rejection of `BANNED_LEGACY_PORTS` in link targets, and
  - automatic amber `<10 (Suppressed)` detection and visual badge styling.

Across the entire frontend production tree, this yields zero `dangerouslySetInnerHTML` calls, zero XSS HTML-injection sinks, zero WebGL contexts, and zero external CDN calls.

### 3. Pure-String Decimal Precision (`decimalFormat.ts`) & Dual-Lens Isolation

- **Pure-String Monetary Formatting (`frontend/src/components/artifacts/decimalFormat.ts`):** Formats contract `decimal_str` values (such as `$84,219,504.75`, `$0.00`, and arbitrary-precision decimals beyond `Number.MAX_SAFE_INTEGER`) strictly via string parsing, grouping, and sign/fraction handling—with zero `Number()` or `parseFloat()` coercion anywhere in the formatting path.
- **Dual-Lens Telemetry Isolation (`MetricCompareView.tsx`):** Enforces that `EngineTelemetry` cards (compute/shuffle/stage internals) render strictly inside **Developer Lens**, keeping **Customer Lens** focused on business KPIs, reconciliation outcomes, and small-cell privacy cues.

### 4. Deterministic Vite Code Splitting (`frontend/vite.config.ts`)

Adding three rich typed renderers pushed the unsplit application entry chunk to `2,026.75 kB`. To keep initial load predictable and enforce a strict `512 KiB` CI entry-chunk budget without external CDNs:

- `frontend/vite.config.ts` defines deterministic `rollupOptions.output.manualChunks` splitting:
  - `vendor-elk` (`node_modules/elkjs`),
  - `vendor-xyflow` (`node_modules/@xyflow`), and
  - `vendor-react` (`react`, `react-dom`, `scheduler`, `zustand`, `lucide-react`).
- The resulting production build keeps `sourcemap: false`, emits zero external CDN references, and reduces the application entry chunk from `2,026.75 kB` to **`211,462` bytes (`206.5 KiB`)**—less than half the `512 KiB` CI budget.

### 5. Approved Minimal Packaging Amendment (`v0.1.0` → `v1.0.0`)

An explicit milestone-start metadata-only amendment aligned package version strings from `0.1.0` to `1.0.0` for public release:

- **Amended Metadata Files:** `pyproject.toml`, `uv.lock`, `src/__init__.py`, `src/cli/main.py`, `frontend/package.json`, and `frontend/package-lock.json`.
- **Zero Dependency Churn:** `uv.lock` remains locked at exactly **`42` Zero-JVM Python packages** (`15` declared dependencies; zero JVM, PySpark, Delta, or OpenJDK packages), and `frontend/package-lock.json` remains locked at exactly **`204` npm packages**.
- **Unchanged Runtime & Governance Core:** `src/contracts/`, `src/sdk/`, `src/adapters/`, `src/server/`, `.importlinter`, `.agents/`, `fixtures/`, `frontend/src/contracts/`, and `tests/{contracts,m1,m2,m3}/` carry zero diffs.

### 6. Zero-Touch Lakehouse Batch Showcase (`examples/lakehouse_pilot/`)

`examples/lakehouse_pilot/` (`__init__.py`, `stage0_loader.py`, `pilot_runner.py`) delivers a 100% offline, deterministic, pure-Python Lakehouse batch showcase built directly on frozen `src/sdk/batch_helpers.py` with zero sibling repository reads or edits:

- Exercises all four `ChartHints`, all three `RichVisual` renderers (`plotly_json`, `geojson_map`, `markdown_table`), exact `$0.00` monetary parity reconciliation, `OMOP_SMALL_CELL_LT10` suppression (`<10 (Suppressed)`), `spark_plan` `CodeGate` operator diff highlighting, and fail-closed OBO RLS attestation.
- Uses a deterministic clock (`_DeterministicClock`) and synthetic Zipfian Bronze/Gold generators (`generate_bronze_zipfian_rows`, `generate_gold_cohort_rollup_rows`) so repeated offline runs yield identical trace bytes and SHA-256 digests (`35` events, `70,741` bytes, `d5e8937532e961658d66e6b831bdb64a0c0bb028e462785e12a32d13b425c05f`).

### 7. GitHub Pages Export Polish & Ubuntu Linux CI Parity

- **Hardened `--title` & Export Digest Summary (`src/cli/export_cmd.py`):**
  - Adds a backward-compatible `--title` flag validated by `validate_export_title()`: scrubbed through `PhiSecretScrubber(..., strict=True)`, bounded to `1..120` characters, rejecting ASCII control characters, and inserted via `_rewrite_html_title()` using `html.escape` inside a backslash-safe lambda `re.sub` replacement (preventing `\1` or backslash backreference injection).
  - Fails closed before creating or promoting any output directory when validation rejects hostile inputs, echoing zero rejected secret or path substrings.
  - Emits an additive SHA-256 and byte-count summary while keeping `src/server/static_app.py` and the `traces/manifest.json` schema 100% frozen.
- **Ubuntu Linux CI & Pages Workflows (`.github/workflows/ci.yml`, `.github/workflows/pages.yml`):**
  - Implements a 3-job CI pipeline (`python-gates`, `frontend-gates`, `e2e-chromium`) plus automated static GitHub Pages deployment (`pages.yml`).
  - Introduces an opt-in `GLASSBOX_UPDATE_SCREENSHOTS=1` guard across `tests/e2e/test_m2_visual_craft.py`, `tests/e2e/test_m3_live_hitl.py`, and `tests/e2e/test_m4_visual_craft.py`. Default CI runs (`GLASSBOX_UPDATE_SCREENSHOTS=0`) verify rendering assertions without overwriting committed baseline PNGs, eliminating dirty diffs caused by Linux FreeType/Skia font-hinting differences relative to macOS baselines.

## Alternatives Considered

| Area | Rejected Alternative | Why Rejected |
| :--- | :--- | :--- |
| Rich visuals | Bundle Plotly.js / WebGL charting and mapping SDKs | Adds ~1 MB+ bundle bloat, introduces WebGL/headless-GPU fragility, widens XSS/CSP surface, and risks external CDN/font dependencies. |
| Monetary formatting | Parse `decimal_str` with `Number()` / `parseFloat()` + `Intl.NumberFormat` | Loses precision past `Number.MAX_SAFE_INTEGER` and introduces binary floating-point rounding drift in `$0.00` parity audits. |
| Bundle sizing | Raise Vite warning threshold and ship one ~2 MB entry chunk | Masks entry-chunk regressions and degrades initial static GitHub Pages load time. |
| E2E baselines | Overwrite PNG screenshots unconditionally during `pytest` runs | Triggers spurious dirty diffs on Ubuntu Linux CI due to FreeType/Skia font-hinting differences against macOS golden PNGs. |
| Export title | Extend `traces/manifest.json` schema with title metadata | Unnecessarily mutates frozen `src/server/static_app.py` and manifest contracts when rewriting the exported `index.html` `<title>` achieves the goal cleanly. |

## Consequences & Trade-Offs

### Positive
- **Full 8/8 Contract Coverage:** Every `glassbox.v1.1` `artifact_type` now renders via a dedicated, strictly typed, zero-XSS Obsidian instrument view while retaining `GenericArtifactCard` as a safety net.
- **Lean, Self-Contained Bundle:** Splitting vendor libraries holds the entry chunk at `206.5 KiB` (`< 512 KiB` CI budget) with zero external CDN requests and zero WebGL requirements.
- **Precision & Privacy by Construction:** Pure-string `decimalFormat.ts`, `<10 (Suppressed)` badges across tables and Markdown views, strict `http`/`https` link allowlisting, and Dual-Lens isolation protect accuracy and confidentiality by default.
- **Reproducible Public Release Pipeline:** Offline deterministic Lakehouse generation, scrubbed static HTML exports, and 3-job Ubuntu Linux CI parity prepare `glassbox-flow` cleanly for public hosting and GitHub Pages publishing.

### Negative / Trade-Offs
- **Bounded `plotly_json` Subset:** Supporting `bar`, `scatter`, `pie`, and `layout.grid` natively avoids heavyweight bundles at the cost of falling back to a safe data table for exotic trace types (for example, 3D WebGL meshes).
- **Manual Baseline Refresh:** Gating screenshot writes behind `GLASSBOX_UPDATE_SCREENSHOTS=1` prevents spurious CI diffs but requires intentional developer opt-in whenever committed visual baselines change.
- **Metadata-Only Bump Scope:** Keeping `src/server/static_app.py` and `traces/manifest.json` frozen preserves backward compatibility with M2/M3 consumers while leaving browser-side arbitrary file loading and broader release automation to post-`v1.0.0` backlog items.

## Verification Criteria

All M4 acceptance gates and verification receipts are recorded in [M4_receipt.md](../milestone_receipts/M4_receipt.md), confirming:

- `8/8` typed artifact renderers active with `GenericArtifactCard` retained and untouched;
- `70` passing Vitest tests (`14` files) and Vite entry chunk `211,462` bytes (`206.5 KiB < 512 KiB`) with `0` external CDN references;
- `417` offline M0–M4 pytest tests, `1` live M3 workstation pytest test, and `8` Playwright E2E tests (`GLASSBOX_UPDATE_SCREENSHOTS=0`, `0` dirty diffs);
- `0` frozen-fence diffs and metadata-only `v0.1.0` → `v1.0.0` alignment across `42` Python packages and `204` npm packages;
- `13` unseen hostile `--title` probes rejected cleanly and `VERDICT: APPROVED` (`0` Critical / High / Medium / Low findings) from the independent cold-start audit; and
- `9/9 PASS` on the Native Terminal Red-Gate suite plus human live browser sign-off on `127.0.0.1:8130`.
