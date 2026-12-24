"""Deterministic Zero-JVM Lakehouse Migration showcase built on glassbox-flow SDK (M4)."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

from examples.lakehouse_pilot.stage0_loader import (
    AGGREGATE_ALLOWED_USD,
    COHORT_ROLLUP_TOTAL_ROWS,
    DEFAULT_LINEAGE_KEYS,
    LAKEHOUSE_REPO_ID,
    LAKEHOUSE_TOPOLOGY_ID,
    ZIPFIAN_ALPHA,
    ZIPFIAN_SEED,
    ZIPFIAN_TOTAL_ROWS,
    build_lakehouse_topology,
    build_stage0_builder,
    build_stage0_manifest,
    default_access_context,
    generate_bronze_zipfian_rows,
    generate_gold_cohort_rollup_rows,
)

if TYPE_CHECKING:
    from examples.lakehouse_pilot.pilot_runner import (
        build_executive_rich_visuals,
        build_explain_code_gate,
        build_parity_table_delta,
        build_performance_metric_compares,
        run_lakehouse_pilot_offline,
    )

_RUNNER_EXPORTS: frozenset[str] = frozenset(
    {
        "build_executive_rich_visuals",
        "build_explain_code_gate",
        "build_parity_table_delta",
        "build_performance_metric_compares",
        "run_lakehouse_pilot_offline",
    }
)


def __getattr__(name: str) -> Any:
    """Lazily expose pilot_runner symbols so `python -m ...pilot_runner` avoids runpy warnings."""
    if name in _RUNNER_EXPORTS:
        mod = importlib.import_module("examples.lakehouse_pilot.pilot_runner")
        return getattr(mod, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "AGGREGATE_ALLOWED_USD",
    "COHORT_ROLLUP_TOTAL_ROWS",
    "DEFAULT_LINEAGE_KEYS",
    "LAKEHOUSE_REPO_ID",
    "LAKEHOUSE_TOPOLOGY_ID",
    "ZIPFIAN_ALPHA",
    "ZIPFIAN_SEED",
    "ZIPFIAN_TOTAL_ROWS",
    "build_executive_rich_visuals",
    "build_explain_code_gate",
    "build_lakehouse_topology",
    "build_parity_table_delta",
    "build_performance_metric_compares",
    "build_stage0_builder",
    "build_stage0_manifest",
    "default_access_context",
    "generate_bronze_zipfian_rows",
    "generate_gold_cohort_rollup_rows",
    "run_lakehouse_pilot_offline",
]
