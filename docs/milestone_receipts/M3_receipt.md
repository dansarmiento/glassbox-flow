# Milestone M3 Receipt — Live AG-UI 1.0 SSE Workbench, Zero-Pollution Adapters & Zero-Touch Prior-Auth Pilot

- **Milestone:** M3 — Live AG-UI 1.0 SSE Workbench, Zero-Pollution Adapters & Zero-Touch Prior-Auth Pilot
- **Base Tag:** `m2-ui-replay-verified` (`af0b606`)
- **Branch:** `feat/m3-live-sse-pilot`
- **Target Exit Tag:** `m3-live-pilot-verified`
- **Date:** 2026-12-23
- **Status:** Complete — ready for Phase 8B human commit, merge, and `m3-live-pilot-verified` tag in Native Terminal (no `git add`, `git commit`, `git merge`, or `git tag` executed by automation)

## Executive Summary

Milestone M3 upgrades `glassbox-flow` from an offline static replay panel (M2) into a bi-directional live AG-UI 1.0 SSE workbench on `127.0.0.1:8130` with interactive HITL pause/resume, zero-dependency lazy adapters for LangGraph v2 and FastMCP 2.x (`src/adapters/`), an SSRF-hardened `glassbox attach` CLI proxy (`src/cli/attach_cmd.py`), live mode negotiation and immutable historical HITL snapshots in the 2D Obsidian Instrument Panel (`frontend/src/`), and an isolated zero-touch Prior-Auth pilot (`examples/prior_auth_pilot/`). Every M0–M2 frozen fence (`src/contracts/`, `src/sdk/`, `pyproject.toml`, `uv.lock`, `.importlinter`, `.agents/hooks.json`, `fixtures/`, `frontend/src/contracts/`) and all three sibling repositories remained 100% untouched.

## Delivered Artifact Manifest

### Zero-Dependency Adapters (`src/adapters/`)

| File | Lines | Responsibility |
| :--- | ---: | :--- |
| `src/adapters/__init__.py` | 25 | Public export surface (`CompiledGraphProtocol`, `GlassboxFastMCPMiddleware`, `HitlResponderProtocol`, `LangGraphGlassboxAdapter`, `ResumeCommand`, `build_langgraph_resume_command`, `register_glassbox_middleware`). |
| `src/adapters/langgraph_adapter.py` | 1,013 | External `astream_events(..., version="v2")` wrapper, `CompiledGraphProtocol`, `ResumeCommand` + lazy `langgraph.types.Command` resolution, monotonic `(node_id, iteration)` cycle tracking, RFC 6902 `STATE_DELTA` patches via `jsonpatch` with canonical `"from"` wire alias, OTel/MLflow correlation, and injected async `HitlResponderProtocol` bridge. |
| `src/adapters/fastmcp_adapter.py` | 463 | Lazy `fastmcp.server.middleware.Middleware` inheritance, `GlassboxFastMCPMiddleware` routing `tools/call` via `on_call_tool`, `TOOL_CALL_*` + scrubbed `CodeGateArtifact(language="json_tool")` emission, and `ExecutionStatus.BLOCKED` recording while re-raising exceptions unmasked. |

### Live SSE Server & Attach CLI (`src/server/` & `src/cli/`)

| File | Lines | Responsibility |
| :--- | ---: | :--- |
| `src/server/__init__.py` | 47 | Exports M3 live server symbols alongside M2 static replay symbols (`create_live_app`, `LiveRunHub`, `HubEventSink`, `normalize_hitl_action`, `resolve_confined_record_path`, `validate_attach_url`, and error/status types). |
| `src/server/sse_hub.py` | 1,654 | Monotonic 1-based SSE sequence IDs with `EventEncoder` parity, `2 MiB` bounded replay buffer with `Last-Event-ID` catch-up, `15.0s` keepalive comments, non-blocking per-subscriber `asyncio.Queue(maxsize=256)` overflow drop-and-reconnect, upstream frame quarantine, per-run `asyncio.Lock` + `artifact_id` optimistic HITL guard, canonical/shorthand `HitlAction` mapping, `strict=False` zero-echo redaction, confined recording path validator, and SSRF/DNS-rebinding/redirect-safe `validate_attach_url()`. |
| `src/server/live_app.py` | 350 | Loopback FastAPI live app serving `/api/health`, `/manifest.json` (`404`), `/traces/manifest.json` (`mode: "live"` + `live` block), `POST /api/glassbox/runs`, `GET /api/glassbox/runs/{run_id}`, `GET /api/glassbox/runs/{run_id}/events`, `POST /api/glassbox/runs/{run_id}/resume`, `allow_record_path=False` default, and built static assets with `Cache-Control: no-store`. |
| `src/cli/attach_cmd.py` | 150 | `glassbox attach` command enforcing strict loopback host/port policy, `validate_attach_url()` SSRF checks, `--record` target validation, scrubbed error panels, and `--no-open` default. |
| `src/cli/main.py` | 61 | Registers `attach` alongside `validate`, `doctor`, `replay`, and `export`. |

### Frontend Live Workbench & HITL Controls (`frontend/src/` — excluding frozen `frontend/src/contracts/`)

| File | Lines | Responsibility |
| :--- | ---: | :--- |
| `frontend/src/store/liveSseAdapter.ts` | 325 | Native `EventSource` wrapper (`LiveSseAdapter`), `LiveConnectionStatus` / `SessionMode` types, live run start & HITL resume API helpers, and `LiveApiError`. |
| `frontend/src/store/useGlassboxStore.ts` | 795 | Manifest-driven `mode: "live"` detection (zero `/api/*` probes in offline/export modes), single-reducer `appendEvent()` SSE ingestion, `followLive` auto-disengage on backward scrubbing/jumps, live run lifecycle actions, and HITL submission state. |
| `frontend/src/store/replayAdapter.ts` | 819 | Extended `TraceManifest` with optional `TraceManifestLiveConfig` (`live` block) while keeping offline `TimelineFrame` reduction and `artifactFramesByIteration` history untouched. |
| `frontend/src/App.tsx` | 222 | Wires live session initialization alongside unchanged offline replay and static export startup paths. |
| `frontend/src/components/artifacts/HitlDecisionView.tsx` | 302 | Enables interactive disposition controls and operator note input strictly at the active paused live gate (`liveHitl.enabled && liveHitl.isPausedAtGate && !resolution`), preserving read-only replay interlocks and immutable pre-resolution historical snapshots. |
| `frontend/src/components/artifacts/types.ts` | 48 | Adds optional `LiveHitlControls` prop contract for `HitlDecisionView`. |
| `frontend/src/components/chrome/ArtifactStage.tsx` | 414 | Live run launcher card, scoped `liveHitl` prop wiring, error/submitting feedback, and seamless rendering of paused vs. resolved HITL frames. |
| `frontend/src/components/chrome/HeaderBar.tsx` | 226 | Live run status pill (`LIVE · <run_id>`) replacing the replay trace dropdown when `sessionMode === "live"`. |
| `frontend/src/components/chrome/ScrubberBar.tsx` | 260 | Live connection status badge (`IDLE`, `CONNECTING`, `LIVE`, `PAUSED (HITL)`, `RESUMING`, `COMPLETED`, `RECONNECTING`, `ERROR`) and Follow-Live toggle control. |
| `frontend/src/store/__tests__/liveSseAdapter.test.ts` | 604 | `6` Vitest tests covering `LiveSseAdapter` lifecycle, reconnect/error handling, and live API helpers. |
| `frontend/src/components/chrome/__tests__/ScrubberBar.live.test.tsx` | 159 | `3` Vitest tests verifying live status badges and Follow-Live scrubber behavior. |
| `frontend/src/components/artifacts/__tests__/HitlDecisionView.test.tsx` | 284 | `4` Vitest tests (updated with M3 interactive live-gate and immutable resolved-snapshot assertions). |

### Zero-Touch Prior-Auth Pilot (`examples/prior_auth_pilot/`)

| File | Lines | Responsibility |
| :--- | ---: | :--- |
| `examples/prior_auth_pilot/__init__.py` | 80 | Public exports with lazy `pilot_runner` attribute loading to avoid `runpy` warnings. |
| `examples/prior_auth_pilot/stage0_loader.py` | 1,416 | Deterministic offline synthetic bundles covering all 4 `AmbiguityTrap` modes (`CONFLICTING_PCP_SPECIALIST`, `MISSING_CONSERVATIVE_DURATION`, `EXPIRED_IMAGING_GT_90D`, `MISSING_CPT_MODIFIER`), opt-in read-only sibling DEV allowlist (`data/policies/*.json` excluding `catalog.json`, `data/eval/dev_cases.jsonl`, DEV-matched rows of `data/raw/raw_clinical_notes.jsonl`), `sealed_holdout` quarantine (blocking traversal/symlinks), pre-SHA-256 `strip_bronze_phi_header()`, and Stage 0/topology/provenance builders. |
| `examples/prior_auth_pilot/pilot_runner.py` | 1,117 | `PriorAuthLangGraph` (cyclic `Run 1/2 -> Run 2/2` retry for `CONFLICTING_PCP_SPECIALIST`), `PriorAuthFastMCPServer`, offline trace runner, upstream SSE mode, and lazy `src.server` imports strictly inside `--serve`. |

### Automated M3 & Live E2E Test Suites (`tests/m3/` & `tests/e2e/`)

| File | Lines | Coverage Focus |
| :--- | ---: | :--- |
| `tests/m3/__init__.py` | 3 | Package marker for M3 unit and integration tests. |
| `tests/m3/conftest.py` | 20 | Shared M3 test fixtures. |
| `tests/m3/test_langgraph_adapter.py` | 702 | `6` test functions: v2 stream wrapping, cyclic iteration tracking, RFC 6902 `"from"` alias, telemetry correlation, lazy `Command` fallback, and HITL interrupt/resume. |
| `tests/m3/test_fastmcp_adapter.py` | 273 | `6` test functions: `tools/call` interception, `json_tool` scrubbing, `ExecutionStatus.BLOCKED` exception re-raise, and middleware registration. |
| `tests/m3/test_sse_hub_and_live_app.py` | 1,381 | `23` test functions: SSE framing/sequence IDs, `2 MiB` buffer & `Last-Event-ID` catch-up, queue overflow backpressure, upstream quarantine, concurrent resume races, autonomous-actor rejection, redaction zero-echo, `allow_record_path=False`, confined traversal/symlink checks, and SSRF URL guards. |
| `tests/m3/test_attach_cli.py` | 323 | `6` test functions: loopback attach enforcement, banned-port/credential/self-attach blocking, `--record` validation, and scrubbed error output. |
| `tests/m3/test_prior_auth_pilot.py` | 272 | `7` test functions: all 4 `AmbiguityTrap` offline bundles, `sealed_holdout` quarantine, Bronze PHI header stripping, lazy `--serve` isolation, and opt-in `live`-marked sibling DEV cohort check. |
| `tests/e2e/test_m3_live_hitl.py` | 486 | `1` Playwright E2E test against live `127.0.0.1:8130` capturing all `4` M3 paused/resolved HITL screenshots (`1280x720` and `1440x900`). |

### Deterministic M3 Visual Craft Screenshots (`docs/screenshots/m3/` — 4 files)

| File | Size (Bytes) | IHDR Dimensions | Valid PNG | Captured State |
| :--- | ---: | :---: | :---: | :--- |
| `docs/screenshots/m3/m3_live_hitl_paused_1280x720.png` | 107,501 | `1280x720` | Yes | Live SSE session paused at interactive Amber HITL gate (`1280x720`) |
| `docs/screenshots/m3/m3_live_hitl_paused_1440x900.png` | 134,499 | `1440x900` | Yes | Live SSE session paused at interactive Amber HITL gate (`1440x900`) |
| `docs/screenshots/m3/m3_live_hitl_resolved_1280x720.png` | 128,196 | `1280x720` | Yes | Post-resolution HITL card after live resume (`1280x720`) |
| `docs/screenshots/m3/m3_live_hitl_resolved_1440x900.png` | 158,256 | `1440x900` | Yes | Post-resolution HITL card after live resume (`1440x900`) |

### Milestone Governance Documentation (`docs/` — 2 new files)

| File | Responsibility |
| :--- | :--- |
| `docs/adr/ADR-0005-live-sse-adapters-and-zero-touch-pilot.md` | Accepted M3 ADR documenting lazy structural adapters, SSE hub/HITL/SSRF architecture, zero-404 live mode detection, immutable HITL frames, and zero-touch Prior-Auth pilot isolation. |
| `docs/milestone_receipts/M3_receipt.md` | This milestone sign-off receipt, audit summary, and verified gate record. |

## Independent Cold-Start Audit Summary

The completed M3 implementation produced by the **primary implementation model** underwent an independent cold-start adversarial audit by a **distinct high-reasoning auditor model**, separating authoring from verification:

- **Fence & Test Integrity:** Inspected all frozen governance fences (`src/contracts/`, `src/sdk/`, `pyproject.toml`, `uv.lock`, `.importlinter`, `.agents/hooks.json`, `fixtures/`, `frontend/src/contracts/`), verified strictly additive tests (zero test softening), and confirmed zero `pytest.skip` bypasses.
- **Unseen In-Memory & Tempdir Adversarial Probes:**
  - SSRF, DNS-rebinding, and HTTP redirect guards: `24` attack vectors blocked.
  - Confined recording path traversal and symlink escapes: `7` attack vectors blocked.
  - Concurrent HITL resume races: deterministic `[200, 409]` resolution outcome.
  - Autonomous-actor rejection (`422`) and zero-echo `strict=False` redaction guardrail verified.
  - Backpressure queue overflow + `Last-Event-ID` replay catch-up: `22/22` disk-recorded NDJSON events remained intact.
  - Upstream malformed frame quarantine verified.
  - `3`-iteration cyclic LangGraph execution + `2` sequential HITL rounds + canonical RFC 6902 `"from"` wire alias verified.
  - FastMCP middleware pass-through, `json_tool` scrubbing, and `ExecutionStatus.BLOCKED` exception re-raise verified.
  - `7` `sealed_holdout` quarantine probes blocked and pre-SHA-256 Bronze PHI header stripping verified.
  - `39`-file frontend static security scan: `0` XSS sinks, `0` CSS `stroke-dasharray` loops.
- **Audit Verdict:** Issued **`VERDICT: APPROVED`** on the **first pass** with **0 Critical, 0 High, 0 Medium, and 0 Low findings**.

## Verified Gate Summary

### Environment, Lint, Type, Import & Contract Checks

| Gate Check | Result | Recorded Evidence |
| :--- | :--- | :--- |
| Python runtime & Zero-JVM | PASS | Python `3.12.16` locked environment (`42` packages); Zero-JVM verified (`0` forbidden packages or module specs); `pyproject.toml` and `uv.lock` 100% frozen |
| Lint & formatting | PASS | `ruff check`: `All checks passed!`; `ruff format --check`: `61` files formatted |
| Static type checking | PASS | `basedpyright`: `0` errors, `0` warnings, `0` notes; `basedpyright examples`: `0` errors, `0` warnings, `0` notes |
| Architectural import fences | PASS | `lint-imports`: `3` kept, `0` broken across `29` files / `94` dependencies |
| Single-source contract parity | PASS | `scripts/export_ts_contracts.py --check`: `glassbox.v1.1` JSON Schema & `generated.ts` in sync |

### Frontend Verification (`frontend/`)

| Gate Check | Result | Recorded Evidence |
| :--- | :--- | :--- |
| TypeScript strict check | PASS | `tsc -b --noEmit`: `0` errors |
| Unit tests | PASS | `vitest run`: `47` passed across `10` files (`+11` M3 tests over M2 baseline of `36`) |
| Production build | PASS | `vite build`: `1647` modules transformed cleanly |

### Python & End-to-End Test Suites

| Gate Check | Result | Recorded Evidence |
| :--- | :--- | :--- |
| Offline + E2E pytest | PASS | `391` passed, `1` deselected, `0` skipped (`128` M0 + `137` M1 + `24` M2 + `97` M3 offline + `4` M2 E2E + `1` M3 Live HITL E2E on `127.0.0.1:8130`) |
| Opt-in live sibling DEV check | PASS | `pytest -m live`: `1` passed against read-only sibling DEV cohort |

### Native CLI & Live Service Probes

| Probe | Result | Recorded Evidence |
| :--- | :--- | :--- |
| `glassbox --version` | PASS | `glassbox-flow 0.1.0` (schema `glassbox.v1.1`) |
| `glassbox doctor --offline` | PASS | PASS; owned port `127.0.0.1:8130` free |
| Live `glassbox doctor` | PASS | MLflow 3 HTTP `200` at `http://127.0.0.1:5050`; Arize Phoenix HTTP `200` at `http://127.0.0.1:6007` |
| `glassbox validate` (golden fixtures) | PASS | Both golden fixtures valid (`30,909` B / `14` events and `50,692` B / `26` events) |
| `glassbox validate` (M3 pilot recording) | PASS | Freshly recorded M3 pilot trace valid (`83,118` B / `55` events; all `5` artifact types PASS) |
| `glassbox export` smoke test | PASS | Static export bundle valid (`.nojekyll` + `traces/manifest.json`) |

## Native Terminal 9-Point Red-Gate Summary

Verified result from the Phase 6 Native Terminal 9-point red-gate run on branch `feat/m3-live-sse-pilot`: **9/9 PASS**.

- `0` frozen-fence diffs across all protected M0–M2 governance boundaries.
- `0` secret hits across scanned repository files.
- `0` M3 production banned-port references (`BANNED_LEGACY_PORTS`).
- `0` host-path leaks across `119` scanned files.
- Root `main` clean at `af0b606` (`m2-ui-replay-verified`).
- All three sibling repositories verified clean and untouched.

## Human Live Browser Sign-Off

**Approved** interactively by the human engineer during Phase 7 at `http://127.0.0.1:8130/` covering:

- Live AG-UI 1.0 SSE streaming and real-time node/edge progression.
- Cyclic `Run 1/2 -> Run 2/2` retry navigation.
- Follow-Live auto-disengage during manual timeline scrubbing and re-engagement at tail.
- Bi-directional HITL operator note submission and post-resolution card rendering.
- Developer Lens diagnostics and read-only telemetry links (`:5050` MLflow 3, `:6007` Arize Phoenix).

## Phase 8B Human Commit, Merge & Tag Handoff

No `git add`, `git commit`, `git merge`, or `git tag` command has been executed by automation. Upon reviewing `docs/adr/ADR-0005-live-sse-adapters-and-zero-touch-pilot.md` and this receipt, the human engineer will execute Phase 8B (commit on `feat/m3-live-sse-pilot`, merge, and apply tag `m3-live-pilot-verified`) in Native Terminal.
