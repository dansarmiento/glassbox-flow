# Milestone M2 Receipt — 2D Instrument UI, Incremental Replay Engine & Static Export

- **Milestone:** M2 — 2D Instrument UI, Incremental Replay Engine & Static Export
- **Base Tag:** `m1-sdk-verified` (`5763d208641e80878a5eb6ad576a07a28ba4c84f`)
- **Branch:** `feat/m2-instrument-ui-replay`
- **Target Exit Tag:** `m2-ui-replay-verified`
- **Date:** 2026-12-23
- **Status:** Complete — ready for Phase 8B human commit, merge, and `m2-ui-replay-verified` tag in Native Terminal (no `git add`, `git commit`, `git merge`, or `git tag` executed by automation)

## Executive Summary

Milestone M2 delivers the offline-first 2D Obsidian Clinical-Precision Instrument Panel (`frontend/`), the shared fail-closed FastAPI replay and manifest layer (`src/server/static_app.py`), loopback `glassbox replay` and atomic `glassbox export` CLI commands (`src/cli/`), automated backend and Playwright visual-craft/subpath E2E suites (`tests/m2/`, `tests/e2e/`), and 8 deterministic visual-craft PNG captures (`docs/screenshots/m2/`). All M0 and M1 frozen fences (`src/contracts/`, `src/sdk/`, `pyproject.toml`, `uv.lock`, `.importlinter`, `.agents/`, `fixtures/`, `frontend/src/contracts/`, `tests/contracts/`, `tests/m1/`, `.gitignore`) remained strictly untouched.

## Delivered Artifact Manifest

### Frontend Configuration & Shell (`frontend/` — excluding frozen `frontend/src/contracts/`)

| Area | Files | Responsibility |
| :--- | :--- | :--- |
| Build & tooling config | `frontend/package.json`, `frontend/package-lock.json`, `frontend/vite.config.ts`, `frontend/tsconfig.json`, `frontend/tsconfig.app.json`, `frontend/tsconfig.node.json`, `frontend/index.html`, `frontend/src/test/setup.ts` | Vite 6 (`base: "./"`, `sourcemap: false`), React 19, strict TypeScript 5.8, Tailwind CSS v4, Vitest 3 (`jsdom`), bundled `@fontsource-variable/inter` and `@fontsource/jetbrains-mono`. |
| App entry & theme tokens | `frontend/src/main.tsx`, `frontend/src/App.tsx`, `frontend/src/index.css` | `@xyflow/react/dist/style.css` imported in `layer(base)`, obsidian dark `@theme` tokens, URL query synchronization (`trace`, `step`, `lens`, `lineage`), and keyboard shortcuts. |
| Pipeline rail (`frontend/src/components/rail/`) | `PipelineRail.tsx`, `GlassboxNode.tsx`, `GlassboxPulseEdge.tsx`, `elkLayout.ts`, `__tests__/elkLayout.test.ts` | Locked 25/75 top rail (`25vh` default / `40vh` expanded), `elkjs` `RIGHT` layered layout with Stage 0 pinned `FIRST`, bottom-routed cyclic edges with declarative SVG `<animateMotion>`, memoized `210×84px` nodes. |
| Shell chrome (`frontend/src/components/chrome/`) | `HeaderBar.tsx`, `ScrubberBar.tsx`, `ArtifactStage.tsx`, `ContextualEventCard.tsx`, `TelemetryFooter.tsx` | Trace selector, Zero-PHI badge, access-context indicator, lineage switcher, dual Customer/Developer lens toggle, playback scrubber, contextual event card, and read-only `:5050`/`:6007` deep links. |
| Artifact renderers (`frontend/src/components/artifacts/`) | `SourceManifestView.tsx`, `TextProvenanceView.tsx`, `CodeGateView.tsx`, `HitlDecisionView.tsx`, `JsonStateView.tsx`, `GenericArtifactCard.tsx`, `displayMeta.tsx`, `syntaxTokenizer.ts`, `types.ts`, `index.ts`, plus 6 unit test files in `__tests__/` | 5 pilot-critical renderers (Zero-PHI manifest, Emerald/Crimson codepoint-safe provenance, pure-TS code/EXPLAIN tokenizer, Amber read-only HITL interlock with clickable `evidence_refs`, dual-lens RFC 6902 diff view) plus `GenericArtifactCard` (`table_delta`, `metric_compare`, `rich_visual`, fallback). |
| Store & replay engine (`frontend/src/store/`) | `eventGuards.ts`, `rfc6902.ts`, `replayAdapter.ts`, `telemetryLinks.ts`, `useGlassboxStore.ts`, `__tests__/replayAdapter.test.ts` | O(1) incremental `reduceNextEvent()` + `appendEvent()` M3 SSE seam, Stage 0 same-iteration enrichment, `artifactFramesByIteration` retry history, hardened prototype-pollution-resistant RFC 6902 engine, banned-port link guard, and strictly relative `./traces/*` fetches. |

### Server & CLI Layer (`src/server/` & `src/cli/`)

| File | Lines | Responsibility |
| :--- | ---: | :--- |
| `src/server/__init__.py` | 21 | Public `src.server` export surface (`PreparedTrace`, `build_manifest_payload`, `create_replay_app`, `prepare_validated_traces`, `resolve_dist_dir`, `sanitize_trace_slug`). |
| `src/server/static_app.py` | 319 | Shared fail-closed `TraceValidator` preparation, collision-safe slugging, `PhiSecretScrubber`-verified manifest builder, dist resolver, and loopback FastAPI replay app (`/api/health`, `/manifest.json` 404, `/traces/manifest.json`, allowlisted `/traces/{trace_file:path}`, `Cache-Control: no-store`). |
| `src/cli/replay_cmd.py` | 171 | `glassbox replay` enforcing loopback host/port policy (`127.0.0.1:8130` default), fail-closed trace validation before starting `uvicorn`, scrubbed exit-code-2 path errors, and `--no-open` default. |
| `src/cli/export_cmd.py` | 292 | `glassbox export` with fail-closed validation, non-empty `--force` guard, sibling temp-dir atomic staging + rollback swap, `./traces/manifest.json`, `./traces/<slug>.gbx.ndjson`, `./.nojekyll`, `0o755` dir mode, and `--json` summary mode. |
| `src/cli/main.py` | 59 | Registers `replay` and `export` alongside M1 `validate` and `doctor` subcommands. |

### Automated M2 & E2E Test Suites (`tests/m2/` & `tests/e2e/`)

| File | Lines | Coverage Focus |
| :--- | ---: | :--- |
| `tests/m2/__init__.py` | — | Package marker for M2 unit and CLI integration tests. |
| `tests/m2/test_replay_and_export.py` | 719 | `24` collected tests (across `15` test functions): slug normalization/collision disambiguation, manifest schema, FastAPI headers/path-traversal rejection, export happy path/JSON/nested parents/fail-closed exit codes/`--force`/scrubbing, replay defaults/non-loopback & banned-port rejection/invalid-trace blocking. |
| `tests/e2e/__init__.py` | — | Package marker for Playwright E2E visual craft tests. |
| `tests/e2e/test_m2_visual_craft.py` | 648 | `4` Playwright E2E tests covering `8` PNG captures and obsidian token/WebGL-spy/leakage gates at `1440x900` and `1280x720`, lakehouse trace switch (`code_gate` + `table_delta`), record threading + HITL evidence jump + keyboard shortcuts, and `/subpath-demo/` static-export serving. |

### Deterministic Playwright Visual Craft PNGs (`docs/screenshots/m2/` — 8 files)

| Viewport `1440x900` | Viewport `1280x720` | Captured State |
| :--- | :--- | :--- |
| `docs/screenshots/m2/01_stage0_origin_customer_1440x900.png` | `docs/screenshots/m2/01_stage0_origin_customer_1280x720.png` | Stage 0 origin `source_manifest` landing view (Customer Lens) |
| `docs/screenshots/m2/02_policy_grounding_customer_1440x900.png` | `docs/screenshots/m2/02_policy_grounding_customer_1280x720.png` | Policy grounding `text_provenance` view with Emerald/Crimson highlights (Customer Lens) |
| `docs/screenshots/m2/03_hitl_interlock_customer_1440x900.png` | `docs/screenshots/m2/03_hitl_interlock_customer_1280x720.png` | Amber HITL clinical interlock read-only replay workbench (Customer Lens) |
| `docs/screenshots/m2/04_developer_lens_inspector_1440x900.png` | `docs/screenshots/m2/04_developer_lens_inspector_1280x720.png` | Developer Lens inspector with expanded diagnostics and telemetry footer |

### Milestone Governance Documentation (`docs/` — 2 new files)

| File | Responsibility |
| :--- | :--- |
| `docs/adr/ADR-0004-2d-instrument-ui-replay-and-static-export.md` | Accepted M2 ADR documenting UI stack, 25/75 locked rail, incremental reducer, hardened RFC 6902 engine, 5+1 renderers, unified bundle layout, and read-only telemetry policy. |
| `docs/milestone_receipts/M2_receipt.md` | This milestone sign-off receipt and verified gate record. |

## Verified Gate Summary

### Frontend Verification (`frontend/`)

| Gate Check | Result | Recorded Evidence |
| :--- | :--- | :--- |
| Deterministic install | PASS | `npm ci` clean against `frontend/package-lock.json` |
| TypeScript strict check | PASS | `tsc -b --noEmit` (exit `0`) |
| Unit tests | PASS | Vitest `36` passed across `8` test files (`CodeGateView`, `GenericArtifactCard`, `HitlDecisionView`, `JsonStateView`, `SourceManifestView`, `TextProvenanceView`, `elkLayout`, `replayAdapter`) |
| Production build & static hygiene | PASS | Vite production build clean; `0` external CDN URLs, `0` XSS sinks, `0` CSS `stroke-dasharray` loops |

### Python, Contracts & Automated Tests

| Gate Check | Result | Recorded Evidence |
| :--- | :--- | :--- |
| Python runtime & Zero-JVM | PASS | `Python 3.12.16`; Zero-JVM verified |
| Lint & formatting | PASS | `ruff check` and `ruff format --check` clean across `45` files |
| Static type checking | PASS | `basedpyright`: `0` errors, `0` warnings, `0` notes |
| Architectural import fences | PASS | `lint-imports`: `3` kept, `0` broken (`24` files / `63` dependencies) |
| Single-source contract parity | PASS | `scripts/export_ts_contracts.py --check` (`glassbox.v1.1` in sync) |
| Full pytest & Playwright E2E | PASS | `pytest -v`: `293` passed, `0` skipped (`128` M0 contract tests + `137` M1 SDK/CLI tests + `24` M2 replay/export tests + `4` Playwright E2E tests including `/subpath-demo/` static-export serving and `8` PNG visual craft captures at `1440x900` and `1280x720`) |

## Independent Cold-Start Audit & Root-Cause Remediation

The completed M2 implementation underwent independent adversarial cold-start review separating authoring from verification:

- **Initial Cold-Start Audit:** A **distinct high-reasoning auditor model** reviewed the implementation produced by the **primary implementation model** and surfaced **3** findings (`0` Critical, `2` High, `1` Medium):
  1. **HIGH — RFC 6902 Prototype-Pollution Resistance (`frontend/src/store/rfc6902.ts`):** Hardened JSON Pointer decoding, deep cloning, equality checks, traversal, and property assignment to block `__proto__`, `constructor`, and `prototype` keys using plain-object checks and `Object.defineProperty`.
  2. **HIGH — Duplicate Local Patch Applier (`frontend/src/components/artifacts/JsonStateView.tsx`):** Removed the duplicate local patch applier and consolidated all RFC 6902 evaluation onto the single hardened `applyJsonPatchSafe()` / `decodeJsonPointer()` implementation in `frontend/src/store/rfc6902.ts`.
  3. **MEDIUM — Retry Frame History (`frontend/src/store/replayAdapter.ts`):** Preserved per-iteration `artifactFramesByIteration` entries across same-`artifact_id` retries instead of overwriting prior frame indices.
- **Remediation:** All **3** findings were fixed at root cause by the **primary implementation model** with dedicated regression tests.
- **Fresh-Session Cold-Start Re-Audit:** The **distinct high-reasoning auditor model** independently re-audited the remediated tree in a fresh session and issued `VERDICT: APPROVED` (**0 Critical, 0 High, 0 Medium, 0 Low**).

## Native Terminal 9-Point Red-Gate Summary

Verified result from the M2 Native Terminal 9-point red-gate run on branch `feat/m2-instrument-ui-replay`: **9/9 PASS**.

- Owned port `127.0.0.1:8130` verified free natively.
- Live `glassbox doctor` verified MLflow 3 (`http://127.0.0.1:5050`) HTTP `200` and Arize Phoenix (`http://127.0.0.1:6007`) HTTP `200`.
- CLI `glassbox export` smoke bundle layout verified (`./index.html`, `./assets/*`, `./traces/manifest.json`, `./traces/<slug>.gbx.ndjson`, `./.nojekyll`).
- Privacy & leakage hygiene scan verified `0` literal host paths or secrets across `74` scanned files.
- Frozen-fence integrity verified `0` edits across `src/contracts/`, `src/sdk/`, `pyproject.toml`, `uv.lock`, `.importlinter`, `.agents/`, `fixtures/`, `frontend/src/contracts/`, `tests/contracts/`, `tests/m1/`, and `.gitignore`.
- Root repository and all sibling repositories verified clean.

## Human Visual Craft & Live Replay Sign-Off

**Approved** by the human engineer after reviewing all `8` deterministic Playwright PNG screenshots (`1440x900` and `1280x720`) in `docs/screenshots/m2/` and completing a live `glassbox replay` walkthrough on `http://127.0.0.1:8130`.

## Phase 8B Human Commit, Merge & Tag Handoff

No `git add`, `git commit`, `git merge`, or `git tag` command has been executed by automation. Upon reviewing `docs/adr/ADR-0004-2d-instrument-ui-replay-and-static-export.md` and this receipt, the human engineer will execute Phase 8B (commit on `feat/m2-instrument-ui-replay`, merge, and apply tag `m2-ui-replay-verified`) in Native Terminal.
