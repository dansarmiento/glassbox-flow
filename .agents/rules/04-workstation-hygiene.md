---
trigger: always_on
description: Workstation port registry, Python 3.12 uv discipline, Zero-JVM rule, and sibling repo isolation.
---

# 04 — Workstation Hygiene

## Port Registry & Non-Interference
- Exclusive owned port: **`127.0.0.1:8130`** (reserved in `~/.config/workstation-models/registry.yaml`).
- Read-only telemetry deep links:
  - MLflow 3 (OrbStack Project 0): `http://127.0.0.1:5050` (`GLASSBOX_MLFLOW_URI`)
  - Arize Phoenix: `http://127.0.0.1:6007` (`GLASSBOX_PHOENIX_URI`)
- Banned legacy ports: `:5000`, `:5432`, `:6006`, `:18080`, `:8080` — rejected by `GlassboxRuntimeConfig` and `DeepLinks`.
- Bind local servers strictly to loopback (`127.0.0.1` or `localhost`).

## Python 3.12 & Zero-JVM Law
- Pin Python 3.12 explicitly (`.python-version = 3.12`, `requires-python = ">=3.12,<3.13"`). Do not use Homebrew Python 3.15 or macOS system Python 3.9.
- Run all Python commands via `uv run` and never install packages into system Python.
- Never add `pyspark`, `delta-spark`, `py4j`, or OpenJDK to this repository.

## Host & Sibling Repo Protection
- Never run `sudo`, `sysctl`, `docker restart`, `docker compose restart`, or `orb restart`.
- Zero edits to sibling repositories:
  - `~/Developer/databricks-hls-prior-auth-agent`
  - `~/Developer/lakehouse-pyspark-migration-kit`
  - `~/Developer/databricks-local-platform-mirror`
