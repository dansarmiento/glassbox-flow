"""Prior Authorization live observability pilot built on glassbox-flow adapters (M3)."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

from examples.prior_auth_pilot.stage0_loader import (
    AVAILABLE_PILOT_CASES,
    AmbiguityTrap,
    PilotCaseBundle,
    PilotClinicalNote,
    PilotExpectedFinding,
    PilotPolicyBundle,
    PilotPolicyCriterion,
    PilotRuleCheck,
    build_prior_auth_topology,
    build_stage0_builder,
    build_stage0_manifest,
    build_text_provenance_artifact,
    load_pilot_case,
    resolve_sibling_repo_path,
    strip_bronze_phi_header,
    validate_sibling_read_path,
)

if TYPE_CHECKING:
    from examples.prior_auth_pilot.pilot_runner import (
        PriorAuthFastMCPServer,
        PriorAuthLangGraph,
        build_pilot_run_factory,
        probe_local_fastmcp_readonly,
        run_pilot_offline,
        run_pilot_offline_async,
    )

_RUNNER_EXPORTS: frozenset[str] = frozenset(
    {
        "PriorAuthFastMCPServer",
        "PriorAuthLangGraph",
        "build_pilot_run_factory",
        "probe_local_fastmcp_readonly",
        "run_pilot_offline",
        "run_pilot_offline_async",
    }
)


def __getattr__(name: str) -> Any:
    """Lazily expose pilot_runner symbols so `python -m ...pilot_runner` avoids runpy warnings."""
    if name in _RUNNER_EXPORTS:
        mod = importlib.import_module("examples.prior_auth_pilot.pilot_runner")
        return getattr(mod, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "AVAILABLE_PILOT_CASES",
    "AmbiguityTrap",
    "PilotCaseBundle",
    "PilotClinicalNote",
    "PilotExpectedFinding",
    "PilotPolicyBundle",
    "PilotPolicyCriterion",
    "PilotRuleCheck",
    "PriorAuthFastMCPServer",
    "PriorAuthLangGraph",
    "build_pilot_run_factory",
    "build_prior_auth_topology",
    "build_stage0_builder",
    "build_stage0_manifest",
    "build_text_provenance_artifact",
    "load_pilot_case",
    "probe_local_fastmcp_readonly",
    "resolve_sibling_repo_path",
    "run_pilot_offline",
    "run_pilot_offline_async",
    "strip_bronze_phi_header",
    "validate_sibling_read_path",
]
