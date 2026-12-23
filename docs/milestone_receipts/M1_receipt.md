# Milestone M1 Receipt — Pure-Python SDK, Fail-Closed Scrubber & Offline CLI

- **Milestone:** M1 — Pure-Python SDK, Fail-Closed Scrubber & Offline CLI
- **Base Tag:** `m0-contracts-frozen` (`6c60273`)
- **Branch:** `feat/m1-sdk-scrubber-cli`
- **Target Exit Tag:** `m1-sdk-verified`
- **Date:** 2026-12-23
- **Status:** Complete — ready for human commit, merge, and `m1-sdk-verified` tag in Native Terminal (no `git add`, `git commit`, `git merge`, or `git tag` executed by automation)

## Executive Summary

Milestone M1 delivers the pure-Python 3.12 `glassbox-flow` SDK (`src/sdk/`), offline-safe Typer CLI (`src/cli/`), and comprehensive M1 test suite (`tests/m1/`) on top of the frozen M0 `glassbox.v1.1` contracts without touching any frozen governance fence, fixture, lockfile, or contract file. It adds context-managed AG-UI 1.0 emission with cycle tracking, a zero-I/O `NoOpEmitter`, fail-closed PHI/secret/host-path scrubbing, atomic `2 MiB` / `25`-row budget enforcement, canonical `TraceValidator` bundle auditing with C8 `TraceBundleReceipt` generation, Zero-JVM batch parity helpers, and `glassbox --version`, `validate`, and `doctor` CLI commands.

## Delivered Artifact Manifest

### SDK Layer (`src/sdk/` — 9 files)

| File | Responsibility |
| :--- | :--- |
| `src/sdk/__init__.py` | Public SDK export surface (`__all__`) for M2+ adapters, servers, and CLI consumers |
| `src/sdk/emitter.py` | `GlassboxEmitter`, `GlassboxEmitterProtocol`, `NoOpEmitter`, `RunContext`, `StageContext`, and `create_emitter` (`GLASSBOX_ENABLED`) with monotonic `(node_id, iteration)` tracking, injectable UTC clock, C1 metadata enforcement on `emit_event()`, RFC 6902 alias normalization, and unconditional stack cleanup |
| `src/sdk/sinks.py` | `NdjsonSink` (budget-guarded disk writes), `MemoryListSink` (`to_sse_frames()` via `EventEncoder`), and `CompositeSink` fan-out |
| `src/sdk/scrubber.py` | `PhiSecretScrubber`, `ScrubCategory`, `ScrubFinding`, and `ScrubViolationError` with `strict=True` fail-closed blocking, `strict=False` deterministic redaction, and container/non-`str`-key/bytes/`PathLike`/`MappingProxyType`/`set`/`frozenset`/multi-value-header coverage |
| `src/sdk/budget.py` | `BudgetGuard` (`SizeBudgetEnforcer` alias), `encode_ndjson_line()`, `cap_sample_rows()` (`<= 25` rows with lineage pinning), `trim_text_with_meta()`, `TraceBudgetExceededError`, and `SampleRowCapExceededError` |
| `src/sdk/stage0.py` | Fluent `Stage0ManifestBuilder` producing validated C3 `SourceManifestArtifact` with `<= 25` pinned sample rows |
| `src/sdk/telemetry.py` | Lazy zero-dependency `resolve_telemetry_pointers()` (`is_valid` span guard) and `build_deep_links()` (`:5050` MLflow 3, `:6007` Arize Phoenix) |
| `src/sdk/validator.py` | Canonical `TraceValidator` (`TraceValidatorProtocol`), `TraceValidationReport`, `TraceValidationIssue`, and `TraceValidationError` enforcing Stage 0 attestation, linear-time context-aware banned legacy port checks, RFC 6902 wire alias hygiene, lineage consistency, and host-path-safe C8 `TraceBundleReceipt` generation |
| `src/sdk/batch_helpers.py` | Pure-Python `format_decimal_str()`, `suppress_small_cells()` (`0 < count < 10` → `"<10 (Suppressed)"` with post-cap row index alignment), `compute_parity_checksum()` (post-suppression SHA-256), `build_table_delta_artifact()`, `build_spark_plan_code_gate()`, and `build_metric_compare_artifact()` |

### CLI Layer (`src/cli/` — 4 files)

| File | Responsibility |
| :--- | :--- |
| `src/cli/__init__.py` | Public CLI package export (`app`) |
| `src/cli/main.py` | Root Typer app (`glassbox`), `--version` / `-V` callback (`glassbox-flow 0.1.0 (schema glassbox.v1.1)`), and subcommand wiring |
| `src/cli/validate_cmd.py` | Multi-path and glob `glassbox validate` command calling `TraceValidator`, with Rich/JSON output and sanitized exit-code-2 missing-path errors |
| `src/cli/doctor_cmd.py` | CI-safe `glassbox doctor` checking Python `3.12`, Zero-JVM packages and module specs (`pyspark`, `delta`, `delta-spark`, `delta_spark`, `py4j`), banned-port runtime config, loopback `127.0.0.1:8130` availability, and optional read-only `:5050` / `:6007` probes (`--offline` supported) |

### M1 Test Suite (`tests/m1/` — 7 files, 137 collected/passed tests)

| File | Coverage Focus |
| :--- | :--- |
| `tests/m1/test_emitter_cycles.py` | Context-managed `run()`/`stage()`, monotonic `(node_id, iteration)` cycles, `NoOpEmitter`, `emit_event()` metadata validation, RFC 6902 alias normalization, and stack/exception cleanup |
| `tests/m1/test_scrubber_fail_closed.py` | `strict=True` fail-closed blocking, zero raw echo, non-recursive `glassbox.guardrail.evaluated` warn emission, non-`str` keys, `MappingProxyType`, `PathLike`, `bytes`, `set`/`frozenset`, and multi-value header scrubbing |
| `tests/m1/test_size_budget.py` | Pre-write atomic `2,097,152`-byte cap, UTF-8 + LF accounting, `cap_sample_rows()` lineage pinning, and `trim_text_with_meta()` |
| `tests/m1/test_stage0_builder.py` | Fluent `Stage0ManifestBuilder` validation and `<= 25` row pinning |
| `tests/m1/test_trace_validator.py` | Golden fixture validation, Stage 0 attestation, linear-time context-aware banned-port checks (compact JSON numeric non-false-positives), RFC 6902 wire alias hygiene, lineage consistency, and C8 receipt integrity |
| `tests/m1/test_batch_helpers.py` | Strict `Decimal` string formatting (rejecting `float`/`bool`), `0 < count < 10` small-cell suppression with post-cap row index alignment, post-suppression SHA-256 `parity_checksum`, and C5/C6/C7 builders |
| `tests/m1/test_cli_validate_and_doctor.py` | `glassbox --version`, multi-path/glob `validate`, sanitized exit-code-2 missing paths, `--offline` and live-mocked `doctor`, and `delta` module-spec Zero-JVM detection |

### Milestone Governance Documentation (`docs/` — 2 new files)

| File | Responsibility |
| :--- | :--- |
| `docs/adr/ADR-0003-pure-python-sdk-scrubber-and-cli.md` | Accepted M1 architecture decision record freezing SDK, scrubber, validator placement, batch helper, and CLI design |
| `docs/milestone_receipts/M1_receipt.md` | This milestone sign-off receipt and verified red-gate record |

*(Total M1 deliverable count: **20** code/test files across `src/sdk/`, `src/cli/`, and `tests/m1/`, plus **2** governance docs under `docs/`.)*

## Independent Cold-Start Audit Summary

The completed M1 implementation underwent independent adversarial cold-start review separating authoring from verification:

- **Initial Cold-Start Review:** A **distinct high-reasoning auditor model** reviewed the implementation produced by the **primary implementation model** and flagged **6** edge-case findings (**0** Critical, **2** High, **2** Medium, **2** Low):
  1. Banned-port false positives on compact JSON numeric payloads in trace validation.
  2. Scrubber coverage gaps for non-`str` dictionary keys, alternate container types (`MappingProxyType`, `PathLike`, `bytes`, `set`/`frozenset`), and multi-value headers.
  3. Metadata validation gaps on direct `emit_event()` calls.
  4. Stack cleanup and exception preservation edge cases across nested `run()` / `stage()` context exits.
  5. Unsanitized path arguments echoed on CLI `validate` exit-code-2 missing-path errors.
  6. Missing `delta` module-spec detection in `doctor` Zero-JVM checks.
- **Remediation:** All **6** findings were remediated at root cause by the **primary implementation model**, accompanied by **17** new regression tests.
- **Follow-Up Cold-Start Re-Audit:** The **distinct high-reasoning auditor model** re-audited the remediated tree and issued `VERDICT: APPROVED` with **0** new findings.

## 9-Point Native Terminal Red-Gate Summary

Verified result from the Phase 6 Native Terminal 9-point red-gate run on branch `feat/m1-sdk-scrubber-cli`: **9/9 PASS**.

| # | Gate Check | Result | Recorded Evidence |
| :-: | :--- | :--- | :--- |
| 1 | Python runtime & locked environment | PASS | `Python 3.12.16` locked environment (`42` packages) |
| 2 | Zero-JVM hygiene | PASS | `0` forbidden packages or module specs (`pyspark`, `delta`, `delta-spark`, `delta_spark`, `py4j`, OpenJDK absent) |
| 3 | Lint & formatting | PASS | `ruff check` (`All checks passed!`), `ruff format --check` (`38` files formatted) |
| 4 | Static type checking | PASS | `basedpyright` (`0` errors, `0` warnings, `0` notes) |
| 5 | Architectural import fences | PASS | `lint-imports` (`3` kept, `0` broken across `21` files / `45` dependencies) |
| 6 | Single-source contract parity | PASS | `scripts/export_ts_contracts.py --check` (`glassbox.v1.1` JSON Schema & `generated.ts` in sync) |
| 7 | Automated test suite | PASS | `pytest -v`: `265` passed in `7.67s` (`128` M0 contract tests + `137` M1 SDK/scrubber/validator/CLI tests; `0` skipped) |
| 8 | Native CLI smoke checks | PASS | `glassbox --version` (`glassbox-flow 0.1.0`, schema `glassbox.v1.1`); `glassbox doctor --offline` (`PASS`, `127.0.0.1:8130` free); live `glassbox doctor` (MLflow HTTP `200` at `127.0.0.1:5050`, Phoenix HTTP `200` at `127.0.0.1:6007`); `glassbox validate fixtures/*.gbx.ndjson` (`lakehouse_golden.gbx.ndjson`: `14` events / `30,909` B `PASS`; `prior_auth_golden.gbx.ndjson`: `26` events / `50,692` B `PASS`) |
| 9 | Frozen fences, public hygiene & non-interference | PASS | `0` edits to `src/contracts/`, `pyproject.toml`, `uv.lock`, `.importlinter`, `.agents/`, `fixtures/`, `frontend/`, `tests/contracts/`; `0` literal host paths, `0` secrets, `0` personal emails; sibling repositories clean |

*(The two Phase 8A documentation additions under `docs/` are checked independently via Python public-hygiene scanning and `git status --short` without modifying any code, test, config, or frozen-fence file.)*

## M2 Forward Handoff & Frozen Fence Expansion

Beginning in Milestone M2, `src/sdk/` joins the frozen governance fences alongside `src/contracts/`, `frontend/src/contracts/`, `.importlinter`, and `.agents/hooks.json` (and `.agents/hooks/`). M2 adapters, server endpoints, and frontend views consume `src/sdk/` strictly through its exported API without bypassing fail-closed scrubbing, budget guards, or `TraceValidator`.

## Human Commit, Merge & Tag Handoff

No `git add`, `git commit`, `git merge`, or `git tag` command has been executed by automation. Upon review of this receipt and `docs/adr/ADR-0003-pure-python-sdk-scrubber-and-cli.md`, the human engineer will finalize the M1 commit on `feat/m1-sdk-scrubber-cli`, merge as desired, and apply the `m1-sdk-verified` tag in Native Terminal.
