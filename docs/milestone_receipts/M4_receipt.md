# Milestone M4 Receipt — Lakehouse Renderers, Production Packaging & v1.0.0 Public Release

- **Milestone:** M4 — Lakehouse Renderers, Production Packaging & `v1.0.0` Public Release
- **Base Commit / Tag:** `f349b25c406e107cc1a98d53bcc04abcf8833e7a` (`m3-live-pilot-verified`)
- **Branch:** `feat/m4-lakehouse-renderers-release`
- **Contract Schema:** `glassbox.v1.1`
- **Package Version:** `glassbox-flow 1.0.0`
- **Target Annotated Release Tag:** `v1.0.0`
- **Date:** 2026-12-23
- **Status:** Complete — ready for Phase 8B human commit, merge, and annotated `v1.0.0` tag in Native Terminal (no `git add`, `git commit`, `git merge`, or `git tag` executed by automation)

## Executive Summary

Milestone M4 completes `glassbox-flow` for its **`v1.0.0` public release** on frozen contract schema `glassbox.v1.1` (see [ADR-0006](../adr/ADR-0006-lakehouse-renderers-packaging-and-v1-release.md) and prior [M3_receipt.md](./M3_receipt.md)). It closes the remaining three typed artifact renderers (`TableDeltaView`, `MetricCompareView`, and `RichVisualView`) to reach `8/8` universal artifact coverage, adds `spark_plan` physical-plan operator diff highlighting to `CodeGateView`, enforces pure-string arbitrary-precision decimal formatting and Dual-Lens telemetry isolation, splits Vite vendor bundles to hold the entry chunk at `206.5 KiB` (`< 512 KiB`), ships a deterministic offline Lakehouse batch showcase (`examples/lakehouse_pilot/`), hardens `--title` and digest summaries in `glassbox export`, adds 3-job Ubuntu Linux CI and GitHub Pages workflows, aligns release metadata to `1.0.0` with zero dependency churn, and passes an independent cold-start audit (`VERDICT: APPROVED`, `0` findings) alongside `9/9 PASS` on the Native Terminal Red-Gate suite.

## Delivered Capabilities & File Inventory

### Frontend Renderers, UI Polish & Vite Chunking (`frontend/`)

| File | Lines | Change | Responsibility |
| :--- | ---: | :---: | :--- |
| `frontend/src/components/artifacts/decimalFormat.ts` | 123 | Added | Pure-string monetary `decimal_str` formatter (`$84,219,504.75`, `$0.00`, precision beyond `Number.MAX_SAFE_INTEGER`) with zero `Number()` / `parseFloat()` coercion. |
| `frontend/src/components/artifacts/TableDeltaView.tsx` | 665 | Added | Dedicated `table_delta` renderer with parity reconciliation, pure-string monetary formatting, and amber `<10 (Suppressed)` badges. |
| `frontend/src/components/artifacts/MetricCompareView.tsx` | 906 | Added | Dedicated `metric_compare` renderer with delta visuals and Developer-Lens-only `EngineTelemetry` cards. |
| `frontend/src/components/artifacts/RichVisualView.tsx` | 1,714 | Added | Zero-dependency 2D SVG/DOM renderer for `plotly_json` (`bar`, `scatter`, `pie`, `layout.grid` + fallback table), `geojson_map` (bounding-box projection with zero-span guard), and `markdown_table` (AST-parsed table, `http`/`https` link allowlist, banned-port rejection, amber `<10 (Suppressed)` detection). |
| `frontend/src/components/artifacts/CodeGateView.tsx` | 508 | Modified | Additive `spark_plan` physical-plan operator summary strip (`buildSparkPlanChips`, `SortMergeJoin -> BroadcastHashJoin`, `AQEShuffleRead`, `AQE Skew Split`, `FileScan pruning`). |
| `frontend/src/components/artifacts/index.ts` | 10 | Modified | Exports `TableDeltaView`, `MetricCompareView`, and `RichVisualView` alongside the M2/M3 views. |
| `frontend/src/components/chrome/ArtifactStage.tsx` | 452 | Modified | Completes `8/8` typed `artifact_type` dispatch while keeping `GenericArtifactCard` as defensive fallback. |
| `frontend/src/components/chrome/HeaderBar.tsx` | 235 | Modified | Release-ready header polish for multi-scenario replay and live badges. |
| `frontend/src/components/chrome/TelemetryFooter.tsx` | 145 | Modified | Compact footer alignment and Developer Lens telemetry link clarity. |
| `frontend/vite.config.ts` | 40 | Modified | Deterministic `manualChunks` splitting (`vendor-elk`, `vendor-xyflow`, `vendor-react`), shrinking the entry chunk from `2,026.75 kB` to `211,462` bytes (`206.5 KiB`). |
| `frontend/src/components/artifacts/__tests__/decimalFormat.test.ts` | 142 | Added | `5` Vitest specs verifying pure-string precision past `Number.MAX_SAFE_INTEGER`. |
| `frontend/src/components/artifacts/__tests__/TableDeltaView.test.tsx` | 313 | Added | `3` Vitest specs for monetary parity and `<10 (Suppressed)` rendering. |
| `frontend/src/components/artifacts/__tests__/MetricCompareView.test.tsx` | 256 | Added | `3` Vitest specs covering metric deltas and Dual-Lens `EngineTelemetry` isolation. |
| `frontend/src/components/artifacts/__tests__/RichVisualView.test.tsx` | 421 | Added | `6` Vitest specs covering `plotly_json`, `geojson_map`, `markdown_table`, allowlisted links, and fallback safety. |
| `frontend/src/components/artifacts/__tests__/CodeGateView.test.tsx` | 338 | Modified | `5` Vitest specs including additive `spark_plan` operator strip assertions. |

### Zero-Touch Lakehouse Showcase, Export CLI & Packaging Alignment

| File | Lines | Change | Responsibility |
| :--- | ---: | :---: | :--- |
| `examples/lakehouse_pilot/__init__.py` | 73 | Added | Public package exports for the offline Lakehouse batch showcase. |
| `examples/lakehouse_pilot/stage0_loader.py` | 444 | Added | Pure-Python synthetic topology, OBO RLS access context, Zipfian Bronze rows, and Gold cohort rollup builders. |
| `examples/lakehouse_pilot/pilot_runner.py` | 1,113 | Added | Deterministic showcase on frozen `src/sdk/batch_helpers.py` covering all `4` `ChartHints`, all `3` `RichVisual` renderers, `$0.00` parity, `OMOP_SMALL_CELL_LT10` suppression, `spark_plan` `CodeGate`, and fail-closed OBO RLS. |
| `src/cli/export_cmd.py` | 434 | Modified | Backward-compatible `--title` (`validate_export_title()` with `PhiSecretScrubber(..., strict=True)`, `1..120` chars, control-char rejection, backslash-safe lambda `html.escape` rewrite) and additive SHA-256 / byte summary output (leaving `src/server/static_app.py` manifest schema frozen). |
| `tests/m4/__init__.py` | 1 | Added | Package marker for M4 test suites. |
| `tests/m4/test_lakehouse_pilot.py` | 330 | Added | `5` pytest tests verifying deterministic Lakehouse showcase output, parity, suppression, and contract compliance. |
| `tests/m4/test_export_polish.py` | 315 | Added | `5` pytest tests verifying `--title` scrubbing, escaping, failure hygiene, and SHA-256 export summaries. |
| `pyproject.toml`, `uv.lock`, `frontend/package.json`, `frontend/package-lock.json` | — | Modified | Approved metadata-only version alignment `v0.1.0` → `v1.0.0` (`5` insertions / `5` deletions across the 4 manifest/lock files; `42` Python packages and `204` npm packages unchanged). |
| `src/__init__.py`, `src/cli/main.py` | 8 / 61 | Modified | Aligns runtime `__version__` and CLI version output to `1.0.0` (`1` insertion / `1` deletion each). |

### Ubuntu Linux CI Workflows & Public Documentation

| File | Lines | Change | Responsibility |
| :--- | ---: | :---: | :--- |
| `.github/workflows/ci.yml` | 401 | Added | 3-job Ubuntu Linux CI pipeline (`python-gates`, `frontend-gates`, `e2e-chromium`) enforcing lint, type, import-fence, contract-sync, Vitest, bundle-size, and Chromium E2E checks. |
| `.github/workflows/pages.yml` | 72 | Added | Static GitHub Pages build and deployment workflow publishing the subpath-safe multi-scenario demo bundle. |
| `README.md` | 229 | Added | Public-facing repository overview, architecture summary, quickstart, CLI reference, and release links (see [README.md](../../README.md)). |

### Playwright Visual Craft Gate & M4 Screenshots (`tests/e2e/` & `docs/screenshots/m4/`)

| File | Lines | Change | Responsibility |
| :--- | ---: | :---: | :--- |
| `tests/e2e/test_m4_visual_craft.py` | 908 | Added | `3` Playwright E2E tests covering M4 artifact views, Dual-Lens switching, and opt-in `GLASSBOX_UPDATE_SCREENSHOTS=1` screenshot capture. |
| `tests/e2e/test_m2_visual_craft.py` | 682 | Modified | Adds opt-in `GLASSBOX_UPDATE_SCREENSHOTS=1` guard (`4` E2E tests unchanged in assertion strength). |
| `tests/e2e/test_m3_live_hitl.py` | 519 | Modified | Adds opt-in `GLASSBOX_UPDATE_SCREENSHOTS=1` guard (`1` E2E test unchanged in assertion strength). |

#### Verified M4 Baseline Screenshots (`docs/screenshots/m4/` — 8 PNGs)

| File | Size (Bytes) | IHDR Dimensions | Captured Surface |
| :--- | ---: | :---: | :--- |
| [`01_table_delta_parity_customer_1280x720.png`](../screenshots/m4/01_table_delta_parity_customer_1280x720.png) | 104,669 | `1280x720` | `TableDeltaView` `$0.00` parity & suppression — Customer Lens (`1280x720`) |
| [`01_table_delta_parity_customer_1440x900.png`](../screenshots/m4/01_table_delta_parity_customer_1440x900.png) | 135,757 | `1440x900` | `TableDeltaView` `$0.00` parity & suppression — Customer Lens (`1440x900`) |
| [`02_metric_compare_telemetry_developer_1280x720.png`](../screenshots/m4/02_metric_compare_telemetry_developer_1280x720.png) | 92,461 | `1280x720` | `MetricCompareView` + `EngineTelemetry` — Developer Lens (`1280x720`) |
| [`02_metric_compare_telemetry_developer_1440x900.png`](../screenshots/m4/02_metric_compare_telemetry_developer_1440x900.png) | 109,026 | `1440x900` | `MetricCompareView` + `EngineTelemetry` — Developer Lens (`1440x900`) |
| [`03_rich_visual_suite_customer_1280x720.png`](../screenshots/m4/03_rich_visual_suite_customer_1280x720.png) | 91,847 | `1280x720` | `RichVisualView` SVG/DOM suite — Customer Lens (`1280x720`) |
| [`03_rich_visual_suite_customer_1440x900.png`](../screenshots/m4/03_rich_visual_suite_customer_1440x900.png) | 122,779 | `1440x900` | `RichVisualView` SVG/DOM suite — Customer Lens (`1440x900`) |
| [`04_spark_plan_code_gate_developer_1280x720.png`](../screenshots/m4/04_spark_plan_code_gate_developer_1280x720.png) | 146,611 | `1280x720` | `CodeGateView` `spark_plan` operator diff strip — Developer Lens (`1280x720`) |
| [`04_spark_plan_code_gate_developer_1440x900.png`](../screenshots/m4/04_spark_plan_code_gate_developer_1440x900.png) | 172,448 | `1440x900` | `CodeGateView` `spark_plan` operator diff strip — Developer Lens (`1440x900`) |

### Milestone Governance Documentation (`docs/` — 2 new files)

| File | Responsibility |
| :--- | :--- |
| [`docs/adr/ADR-0006-lakehouse-renderers-packaging-and-v1-release.md`](../adr/ADR-0006-lakehouse-renderers-packaging-and-v1-release.md) | Accepted M4 ADR covering `8/8` renderers, zero-dep SVG/DOM `RichVisualView`, pure-string `decimalFormat.ts`, Vite chunking, `v1.0.0` packaging amendment, offline Lakehouse showcase, export hardening, and Ubuntu CI parity. |
| `docs/milestone_receipts/M4_receipt.md` | This release receipt, audit record, and `9/9` Native Terminal Red-Gate evidence table. |

## Frozen-Fence & Minimal Amendment Compliance

- **Zero Diffs Across All Frozen Boundaries:**
  - `src/contracts/` — `0` diffs
  - `src/sdk/` — `0` diffs
  - `src/adapters/` — `0` diffs
  - `src/server/` — `0` diffs
  - `.importlinter` — `0` diffs
  - `.agents/` — `0` diffs
  - `fixtures/` — `0` diffs
  - `frontend/src/contracts/` — `0` diffs
  - `tests/contracts/`, `tests/m1/`, `tests/m2/`, `tests/m3/` — `0` diffs
  - `.gitignore` — `0` diffs
  - `docs/screenshots/m2/`, `docs/screenshots/m3/` — `0` diffs
  - `frontend/src/components/artifacts/GenericArtifactCard.tsx` and `GenericArtifactCard.test.tsx` — `0` diffs
- **Approved Minimal Packaging Amendment (`v0.1.0` → `v1.0.0`):**
  - `pyproject.toml` (`+1/-1`), `uv.lock` (`+1/-1`), `frontend/package.json` (`+1/-1`), and `frontend/package-lock.json` (`+2/-2`): **`5` insertions / `5` deletions** total, metadata-only, with `42` Python packages and `204` npm packages unchanged and zero JVM/PySpark/Delta dependencies.
  - `src/__init__.py` (`+1/-1`) and `src/cli/main.py` (`+1/-1`) align runtime and CLI reported version strings to `1.0.0`.
- **Sibling Repository Isolation:** Zero reads from and zero edits to `databricks-hls-prior-auth-agent`, `lakehouse-pyspark-migration-kit`, and `databricks-local-platform-mirror`.

## Independent Cold-Start Audit Summary

The completed M4 implementation authored by the **primary implementation model** was verified via an independent cold-start adversarial audit executed by a **distinct high-reasoning auditor model**, preserving strict separation between authoring and verification:

- **Adversarial `--title` Probes (`13` unseen cases):** All `13` hostile export title inputs (secrets, host paths, control characters, regex backreferences, oversized strings, and HTML/script payloads) exited `1` with zero output directory creation and zero secret or path echoes.
- **Test Integrity & Security Checks:** Verified anti-test-softening compliance across modified E2E/unit suites (strictly additive assertions), executed a static XSS sink scan (`0` production hits across frontend code), and locally executed all `3` inline CI checks.
- **Audit Verdict:** **`VERDICT: APPROVED`** — **`0` Critical, `0` High, `0` Medium, and `0` Low findings**.

## Native Terminal 9-Point Red-Gate Results (`9/9 PASS`)

| # | Red-Gate Check | Status | Verified Evidence |
| :-: | :--- | :---: | :--- |
| 1 | Runtime, Zero-JVM & Lockfiles | **PASS** | Python `3.12.16`; `42` locked Zero-JVM packages (`15` declared deps, `0` forbidden JVM modules/dists); `npm ci` (`204` packages). |
| 2 | Lint, Format & Static Typing | **PASS** | `ruff check` & `ruff format --check` (`68` Python files); `basedpyright` & `basedpyright examples` (`0/0/0`); `tsc -b --noEmit` (`0` errors). |
| 3 | Import Fences, Schema & YAML | **PASS** | `lint-imports`: `3` kept, `0` broken (`29` files / `94` deps); `export_ts_contracts.py --check` (`glassbox.v1.1`); `.github/workflows/ci.yml` and `pages.yml` YAML syntax valid. |
| 4 | Frontend Tests & Bundle Budget | **PASS** | Vitest: `70` passed (`14` test files); Vite build: `1,651` modules, entry chunk `index-Bdn46-3f.js` = `211,462` bytes (`206.5 KiB < 512 KiB`), `0` external CDN hits. |
| 5 | Python & Playwright E2E Suites | **PASS** | Offline M0–M4 pytest: `417` passed; live M3 workstation pytest: `1` passed; Playwright E2E (`GLASSBOX_UPDATE_SCREENSHOTS=0`): `8` passed (`4` M2 + `1` M3 + `3` M4) with `0` dirty diffs (`425` offline pytest + E2E total, `426` total pytest). |
| 6 | CLI & Live Workstation Probes | **PASS** | `glassbox --version` = `glassbox-flow 1.0.0` (schema `glassbox.v1.1`); `127.0.0.1:8130` free; live `glassbox doctor` HTTP `200` on MLflow (`:5050`) and Arize Phoenix (`:6007`); Lakehouse Showcase trace = `35` events / `70,741` bytes / `sha256 d5e8937532e961658d66e6b831bdb64a0c0bb028e462785e12a32d13b425c05f`; 3-scenario export = `152,342` total trace bytes (`.nojekyll` + `traces/manifest.json` + escaped title). |
| 7 | M4 Baseline Screenshots | **PASS** | `8` verified PNGs in `docs/screenshots/m4/` (exact `1280x720` and `1440x900` IHDRs, `91,847–172,448` bytes). |
| 8 | Security, Privacy & Link Hygiene | **PASS** | `0` secrets, `0` XSS sinks, `0` production banned ports (only frozen validator doc comment), `0` README hygiene hits or broken links, `0` local host-path leaks (`141` files scanned). |
| 9 | Git Baseline & Sibling Isolation | **PASS** | Root `main` clean at `f349b25`; all `3` sibling repositories clean and untouched. |

## Phase 7 Human Live Browser Walkthrough & Visual Craft Sign-Off

**Approved** interactively on `http://127.0.0.1:8130/` across:

- Multi-scenario replay switching covering **Prior-Auth Golden**, **Lakehouse Golden**, and **Lakehouse Showcase** bundles.
- `TableDeltaView` `$0.00` parity and `<10 (Suppressed)` badges, `MetricCompareView` Developer-Lens `EngineTelemetry` isolation, `RichVisualView` SVG/DOM suite, and `CodeGateView` `spark_plan` operator diff strip.
- Inspection and sign-off of all `8` M4 baseline PNG screenshots (`1280x720` and `1440x900`).

## Parked Post-`v1.0.0` Enhancements

The following non-blocking items are intentionally deferred beyond `v1.0.0`:

- Optional browser-side trace file drag-and-drop loader for ad-hoc local `.gbx.ndjson` inspection.
- Automated PyPI and container image release publishing workflows.
- Opt-in live telemetry SSE streaming plugins for external observability backends.

## Phase 8B Human Commit, Merge & Tag Handoff

No `git add`, `git commit`, `git merge`, or `git tag` command has been executed by automation. After reviewing [ADR-0006](../adr/ADR-0006-lakehouse-renderers-packaging-and-v1-release.md) and this receipt, the human engineer will execute Phase 8B (commit on `feat/m4-lakehouse-renderers-release`, merge to `main`, and apply annotated release tag `v1.0.0`) in Native Terminal.
