---
trigger: always_on
description: Frozen contract architecture, AST purity, TS codegen parity, and import-linter fences for glassbox.v1.1.
---

# 01 — Contracts & Architectural Fences

## AST-Pure Leaf Law (`src/contracts/`)
- Every module in `src/contracts/` may import **ONLY**:
  1. Python 3.12 standard library (`sys.stdlib_module_names`, including `hashlib`, `datetime`, `decimal`, `enum`, `pathlib`, `re`, `typing`) and `__future__`.
  2. `pydantic` (v2).
  3. Intra-package `src.contracts.*` modules.
- Strictly forbidden inside `src/contracts/`: `ag_ui`, `pydantic_settings`, `fastapi`, `langgraph`, `fastmcp`, `mlflow`, `opentelemetry`, `pyspark`, `delta`, `jsonpatch`, and any other `src.*` module (`src.config`, `src.sdk`, `src.adapters`, `src.server`, `src.cli`).

## Pydantic v2 Strictness (`glassbox.v1.1`)
- All contract models inherit `FrozenContractModel` with `ConfigDict(extra="forbid", frozen=True)`.
- Reject `NaN` and `±Inf` on all float fields; require timezone-aware UTC datetimes; use `StrEnum` for every categorical field.
- Bounded UI escape hatch `display_meta: dict[str, str | int | bool]` is capped at `<= 12` keys and `<= 120` chars per string value.
- Monetary values use strict `decimal_str` strings (never raw Python floats, `$` prefixes, or thousands commas).
- `HitlDecisionArtifact` never permits autonomous final `DENIED`; `DENY_CANDIDATE` requires `autonomous_denial_blocked=True`, and `ESCALATE_HUMAN` permits `autonomous_denial_blocked=True`.

## Event & Discriminator Conventions
- C1 `GlassboxMetadata` is attached at `BaseEvent.metadata["glassbox"]` on every AG-UI 1.0 wire event.
- Outer AG-UI 1.0 envelope fields use standard AG-UI camelCase; `glassbox.v1.1` payload fields use `snake_case` verbatim.
- `artifact_type` is the 8-way Literal discriminator across C3–C7; `kind` is reserved strictly for `TopologyNode.kind`.

## Single-Source TS Codegen & Import Fences
- `frontend/src/contracts/glassbox.v1.1.schema.json` and `frontend/src/contracts/generated.ts` are generated strictly by `uv run python scripts/export_ts_contracts.py` and verified with `--check`.
- Layer hierarchy enforced by `.importlinter`: `src.cli -> src.server -> src.adapters -> src.sdk -> src.config -> src.contracts`.
- `src/contracts/`, `.importlinter`, `.agents/hooks.json`, and `.agents/hooks/` are frozen governance boundaries.
