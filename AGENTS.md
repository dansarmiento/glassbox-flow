# glassbox-flow — Repository Governance

## Mission & Toolchain
- Pure **Python 3.12** (managed exclusively via `uv` and pinned in `.python-version` + `pyproject.toml`) and **TypeScript/Node** (`frontend/`, introduced in M2).
- **Zero-JVM Law**: NEVER add `pyspark`, `delta-spark`, `py4j`, or OpenJDK dependencies to this repository.
- Always run Python tools, scripts, linters, and tests via `uv run` (never system Python or Homebrew Python 3.15).

## Port Ownership & Read-Only Telemetry
- `glassbox-flow` exclusively owns **`127.0.0.1:8130`**.
- Read-only telemetry deep links default in `src/config.py` to:
  - MLflow 3 (OrbStack Project 0): `http://127.0.0.1:5050` (`GLASSBOX_MLFLOW_URI`)
  - Arize Phoenix: `http://127.0.0.1:6007` (`GLASSBOX_PHOENIX_URI`)
- **Banned Legacy Ports**: `:5000`, `:5432`, `:6006`, `:18080`, `:8080` are prohibited across configs, deep links, code, and fixtures.

## Frozen Contract Fences (`glassbox.v1.1`)
- `src/contracts/` is an **AST-pure leaf package**: imports ONLY Python 3.12 stdlib (`sys.stdlib_module_names`), `pydantic` v2, and intra-package `src.contracts.*`.
- All models in `src/contracts/` enforce `ConfigDict(extra="forbid", frozen=True)`, finite floats, UTC timezone-aware datetimes, and `StrEnum` categoricals.
- `BaseEvent.metadata["glassbox"]` is the canonical location for C1 `GlassboxMetadata` across all AG-UI 1.0 events.
- `artifact_type` is the 8-way discriminator across C3–C7; `kind` is reserved strictly for `TopologyNode.kind`.
- `scripts/export_ts_contracts.py --check` enforces zero drift between Python contracts and `frontend/src/contracts/`.
- `.importlinter` enforces `src.cli -> src.server -> src.adapters -> src.sdk -> src.config -> src.contracts` and isolates `src.contracts` and `src.sdk`.

## Privacy, Zero-Leakage & Sibling Repo Boundaries
- **100% Synthetic Data Only**: Zero PHI, zero PII, zero raw credentials, zero PATs (`dapi...`), zero `Bearer` / JWT tokens, and zero macOS home directory paths (`<macOS-home>/<username>/`) in code, fixtures, or telemetry.
- **Zero Edits to Sibling Repos**: Never modify `~/Developer/databricks-hls-prior-auth-agent`, `~/Developer/lakehouse-pyspark-migration-kit`, or `~/Developer/databricks-local-platform-mirror`.
- **No Destructive Host Operations**: Never run `sudo`, `sysctl`, `docker restart`, or global `pip install`.
