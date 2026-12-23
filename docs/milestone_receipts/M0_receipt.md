# Milestone M0 Receipt — Governance Bootstrap, Frozen Contracts (`glassbox.v1.1`) & Golden Fixtures

- **Milestone:** M0 — Governance Bootstrap, Frozen Contracts (`glassbox.v1.1`) & Golden Fixtures
- **Branch:** `main`
- **Target Tag:** `m0-contracts-frozen`
- **Date:** 2026-12-23
- **Status:** Complete — ready for human commit and `m0-contracts-frozen` tag in Native Terminal (no `git commit` or `git tag` executed by automation)

## Executive Summary

Milestone M0 establishes the repository governance rules, fail-closed `PreToolUse` safety hooks, machine-enforced import-layer boundaries, AST-pure frozen `glassbox.v1.1` contracts, single-source JSON Schema + TypeScript codegen, two 100% synthetic golden `.gbx.ndjson` replay fixtures covering all 8 `artifact_type` variants, and the foundational architecture decision records (`ADR-0001`, `ADR-0002`).

## Scope Delivered

| Area | Artifacts | Summary |
| :--- | :--- | :--- |
| Governance rules | `.agents/rules/01-contracts-and-fences.md` .. `04-workstation-hygiene.md` | Enforces AST-pure leaf rules, obsidian dark visual standards (`02`), synthetic-only privacy/secret hygiene (`03`), and port/Python 3.12/Zero-JVM/sibling-repo protection (`04`). |
| Fail-closed `PreToolUse` hooks | `.agents/hooks.json`, `.agents/hooks/shell_guard.py`, `.agents/hooks/data_leakage_guard.py`, `.agents/hooks/contract_immutability_guard.py` | Three Python 3.12 stdlib guards executed with `uv run --no-project --python 3.12` (10s timeout) gating shell execution, secret/host-path leakage, and frozen boundary edits. |
| Architectural fences | `.importlinter` | 3 machine-enforced contracts: `contracts_zero_internal_imports`, `layered_architecture` (`src.cli -> src.server -> src.adapters -> src.sdk -> src.config -> src.contracts`), and `sdk_isolated_from_server_and_adapters`. |
| Frozen `glassbox.v1.1` contracts | `src/contracts/__init__.py`, `src/contracts/schemas.py`, `src/contracts/artifacts.py`, `src/contracts/protocols.py` | C1–C8 frozen Pydantic v2 models (`extra="forbid"`, `frozen=True`), 5 typed AG-UI 1.0 `CUSTOM` event payloads (`glassbox.topology.declared`, `glassbox.origin.manifest`, `glassbox.edge.traversed`, `glassbox.guardrail.evaluated`, `glassbox.artifact.emitted`), and 3 `@runtime_checkable` Protocols (`EventSinkProtocol`, `ScrubberProtocol`, `TraceValidatorProtocol`). |
| Runtime configuration | `src/config.py` | `GlassboxSettings` (`GLASSBOX_*` prefix) and `load_runtime_config()` constructing frozen C8 `GlassboxRuntimeConfig`: owns `127.0.0.1:8130`, defaults read-only deep links to `http://127.0.0.1:5050` (MLflow 3) and `http://127.0.0.1:6007` (Arize Phoenix), and rejects banned legacy ports (`:5000`, `:5432`, `:6006`, `:18080`, `:8080`). |
| Single-source codegen | `scripts/export_ts_contracts.py`, `frontend/src/contracts/glassbox.v1.1.schema.json`, `frontend/src/contracts/generated.ts` | Deterministic pure-Python Draft 2020-12 JSON Schema + `erasableSyntaxOnly`-safe TypeScript emitter producing **72** exported type/interface declarations (plus 3 `as const` runtime constants) and **0** runtime TypeScript `enum`s, verified via `--check`. |
| Golden synthetic fixtures | `fixtures/prior_auth_golden.gbx.ndjson` (`50,692` bytes / `26` events), `fixtures/lakehouse_golden.gbx.ndjson` (`30,909` bytes / `14` events) | 100% synthetic replay bundles well under the `2,097,152`-byte budget (`81,601` bytes / `40` events combined); together exercise all 8 `artifact_type` variants (`source_manifest`, `text_provenance`, `code_gate`, `hitl_decision`, `table_delta`, `metric_compare`, `json_state`, `rich_visual`). |
| Governance docs | `docs/adr/ADR-0001-2d-glass-box-instrument-panel.md`, `docs/adr/ADR-0002-agui-event-spine-and-frozen-contracts.md`, `docs/milestone_receipts/M0_receipt.md` | Accepted M0 architecture decisions and milestone sign-off record. |

## Live `PreToolUse` Hook Verification Summary

All three guards demonstrated live fail-closed token-0 denial during M0 verification:

| Guard | Live Denied Probes | Outcome |
| :--- | :--- | :--- |
| `shell-guard` | Host `sysctl` invocation; direct sibling-repo mutation; chained sibling-repo mutation | PASS — blocked at token 0 before tool execution |
| `data-leakage-guard` | Literal host home path (`<macOS-home>/<username>/`); `run_command` lowercase HTTP bearer-token file-write leak | PASS — blocked at token 0 before tool execution |
| `contract-immutability-guard` | Direct `write_file` against frozen contracts; spaceless shell redirect targeting `>>src/contracts/...` | PASS — blocked at token 0 before tool execution |

## Independent Cold-Start Audit Summary

The completed M0 implementation underwent two independent cold-start audit passes separating authoring from review:

- **Pass 1:** A **distinct high-reasoning auditor model** reviewed the artifacts authored by the **primary implementation model** and surfaced **8** findings. All 8 findings were remediated at root cause by the primary implementation model.
- **Pass 2:** The distinct high-reasoning auditor model surfaced **1 HIGH `TS2304` codegen finding** (an unexported `GlassboxEventName` type reference in generated TypeScript). Remediation exported `GlassboxEventName` in JSON Schema `$defs` (via `GlassboxContractCatalog.event_name`) and `frontend/src/contracts/generated.ts`, and added a static unresolved-type checker in `tests/contracts/test_ts_codegen_parity.py`.
- **Final Audit Verdict:** `VERDICT: APPROVED` (**0 CRITICAL / 0 HIGH / 0 MEDIUM** findings).

## 9-Point Native Terminal Red-Gate Summary

Verified result from the M0 pre-documentation Native Terminal red-gate run on branch `main`: **9/9 PASS**.

| # | Gate Check | Result | Recorded Evidence |
| :-: | :--- | :--- | :--- |
| 1 | Python runtime pinned | PASS | `Python 3.12.16` |
| 2 | Dependency lock & Zero-JVM hygiene | PASS | `42` locked packages; `0` JVM packages (`pyspark`, `delta-spark`, `py4j`, OpenJDK absent) |
| 3 | Lint & formatting | PASS | `ruff check` and `ruff format` clean |
| 4 | Static type checking | PASS | `basedpyright` `0` errors |
| 5 | Architectural import fences | PASS | `lint-imports`: `3` kept / `0` broken |
| 6 | Single-source contract parity | PASS | `scripts/export_ts_contracts.py --check` in sync (`glassbox.v1.1`) |
| 7 | Automated test suite | PASS | `pytest`: `128` passed |
| 8 | Owned port availability | PASS | `127.0.0.1:8130` free |
| 9 | Privacy, leakage & sibling-repo hygiene | PASS | `0` secret hits, `0` host-path hits, all sibling repositories clean |

*(Subsequent M0 governance documentation additions under `docs/` are verified independently via directory listing, regex hygiene scan, and `git status` / `git tag -l` checks without altering any frozen or code directories.)*

## Parked Non-Blocking Advisories for M2

1. **Full TypeScript Compiler Superseding Static Token Scan:** In M2, `npm --prefix frontend run typecheck` (`tsc --noEmit`) will supersede the Python PascalCase-only static unresolved-type token extractor currently implemented in `tests/contracts/test_ts_codegen_parity.py`.
2. **Project-Root Frontend CLI Invocation:** In M2, frontend CLI commands should target `frontend` as a project root rather than passing `frontend/src/contracts/...` directly on the command line so `contract-immutability-guard` continues guarding generated TypeScript contracts without false-positive friction.

## Human Commit & Tag Handoff

No `git commit` or `git tag` command has been executed by automation. Upon review of this receipt and `docs/adr/`, the human engineer will create the initial M0 commit on `main` and apply the `m0-contracts-frozen` tag in Native Terminal.
