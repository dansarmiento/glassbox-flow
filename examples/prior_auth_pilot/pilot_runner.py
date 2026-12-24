"""Prior Authorization pilot runner: FastMCP + LangGraph adapters, offline record, and CLI."""

from __future__ import annotations

import argparse
import asyncio
import importlib
import inspect
import sys
import webbrowser
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal
from urllib.parse import urlparse

import httpx
from examples.prior_auth_pilot.stage0_loader import (
    AVAILABLE_PILOT_CASES,
    PilotCaseBundle,
    build_prior_auth_topology,
    build_stage0_builder,
    build_text_provenance_artifact,
    load_pilot_case,
    resolve_sibling_repo_path,
)

from src.adapters.fastmcp_adapter import register_glassbox_middleware
from src.adapters.langgraph_adapter import (
    HitlResponderProtocol,
    LangGraphGlassboxAdapter,
    ResumeCommand,
)
from src.config import load_runtime_config
from src.contracts.artifacts import (
    HitlAction,
    HitlDecisionArtifact,
    HitlResolution,
)
from src.contracts.schemas import (
    AccessContext,
    ArtifactRole,
    AuthMode,
    GlassboxRuntimeConfig,
    GuardrailOutcome,
    LensHint,
    RuleCategory,
    StageType,
    TraceBundleReceipt,
    validate_telemetry_url,
)
from src.sdk.emitter import GlassboxEmitter, GlassboxEmitterProtocol
from src.sdk.scrubber import PhiSecretScrubber
from src.sdk.sinks import MemoryListSink, NdjsonSink
from src.sdk.validator import TraceValidator

__all__ = [
    "PriorAuthFastMCPServer",
    "PriorAuthLangGraph",
    "build_pilot_run_factory",
    "main",
    "probe_local_fastmcp_readonly",
    "run_pilot_offline",
    "run_pilot_offline_async",
]

_DECISION_ACTION_MAP: Final[dict[str, HitlAction]] = {
    "approve": HitlAction.APPROVE,
    "request_info": HitlAction.REQUEST_MORE_INFO,
    "request_more_info": HitlAction.REQUEST_MORE_INFO,
    "escalate": HitlAction.ESCALATE_CLINICAL_DIRECTOR,
    "escalate_clinical_director": HitlAction.ESCALATE_CLINICAL_DIRECTOR,
    "deny": HitlAction.HUMAN_DENY_WITH_RATIONALE,
    "human_deny": HitlAction.HUMAN_DENY_WITH_RATIONALE,
    "human_deny_with_rationale": HitlAction.HUMAN_DENY_WITH_RATIONALE,
}


@dataclass(frozen=True, slots=True)
class _McpToolMessage:
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True, slots=True)
class _McpCallContext:
    method: str
    message: _McpToolMessage


class PriorAuthFastMCPServer:
    """Protocol-faithful async read-only FastMCP server supporting middleware registration."""

    def __init__(self, case: PilotCaseBundle) -> None:
        self._case: PilotCaseBundle = case
        self._middlewares: list[Any] = []

    def add_middleware(self, middleware: Any) -> None:
        """Register a FastMCP-compatible middleware callable."""
        self._middlewares.append(middleware)

    async def call_tool(self, name: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
        """Dispatch a read-only tools/call invocation through registered middleware."""
        context = _McpCallContext(
            method="tools/call",
            message=_McpToolMessage(name=name, arguments=dict(arguments)),
        )

        async def _terminal(ctx: _McpCallContext) -> dict[str, Any]:
            return self._execute_readonly_tool(ctx.message.name, ctx.message.arguments)

        next_fn: Callable[[Any], Awaitable[Any]] = _terminal
        for middleware in reversed(self._middlewares):
            prev_next = next_fn

            async def _chained(
                ctx: Any,
                *,
                _mw: Any = middleware,
                _nxt: Callable[[Any], Awaitable[Any]] = prev_next,
            ) -> Any:
                return await _mw(ctx, _nxt)

            next_fn = _chained

        result = await next_fn(context)
        return dict(result) if isinstance(result, Mapping) else {"value": result}

    def _execute_readonly_tool(self, name: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
        if name == "get_policy_criteria_by_cpt":
            policy = self._case.policy
            dur = next((c.required_min_days for c in policy.criteria if c.required_min_days), None)
            max_age = next((c.max_age_days for c in policy.criteria if c.max_age_days), None)
            req_mod = next(
                (c.required_modifier for c in policy.criteria if c.required_modifier), None
            )
            return {
                "policy_id": policy.policy_id,
                "policy_title": policy.policy_title,
                "cms_reference": policy.cms_reference,
                "cpt_code": str(arguments.get("cpt_code") or self._case.cpt_code),
                "required_conservative_therapy_days": dur,
                "max_imaging_age_days": max_age,
                "required_modifier": req_mod,
                "criteria": [
                    {
                        "criterion_id": c.criterion_id,
                        "criterion_type": c.criterion_type,
                        "required_min_days": c.required_min_days,
                        "max_age_days": c.max_age_days,
                        "required_modifier": c.required_modifier,
                    }
                    for c in policy.criteria
                ],
            }

        if name == "get_redacted_patient_notes":
            return {
                "request_id": str(arguments.get("request_id") or self._case.request_id),
                "patient_id": str(arguments.get("patient_id") or self._case.patient_id),
                "notes": [
                    {
                        "doc_id": n.doc_id,
                        "author_role": n.author_role,
                        "note_date": n.note_date,
                        "text_sha256": n.text_sha256,
                        "phi_scrub_version": n.phi_scrub_version,
                    }
                    for n in self._case.notes
                ],
            }

        raise ValueError(f"Unsupported read-only FastMCP tool: {name!r}.")


class PriorAuthLangGraph:
    """Protocol-faithful async LangGraph v2 event emitter for the Prior Authorization pilot."""

    def __init__(
        self,
        case: PilotCaseBundle,
        mcp_server: PriorAuthFastMCPServer,
        *,
        step_delay_s: float = 0.0,
    ) -> None:
        self._case: PilotCaseBundle = case
        self._mcp_server: PriorAuthFastMCPServer = mcp_server
        self._step_delay_s: float = max(0.0, float(step_delay_s))

    async def _pause_if_configured(self) -> None:
        if self._step_delay_s > 0.0:
            await asyncio.sleep(self._step_delay_s)

    async def astream_events(
        self,
        input: Any,
        config: Mapping[str, Any] | None = None,
        *,
        version: Literal["v2"] = "v2",
    ) -> AsyncIterator[Mapping[str, Any]]:
        """Yield LangGraph v2 events for scrub, FastMCP lookup, cyclic eval, guard, and HITL."""
        _ = config, version
        case = self._case

        if isinstance(input, ResumeCommand) or (
            not isinstance(input, Mapping) and hasattr(input, "resume")
        ):
            resume_payload = input.resume
            resume_map = resume_payload if isinstance(resume_payload, Mapping) else {}
            await self._pause_if_configured()
            yield {
                "event": "on_chain_start",
                "name": "sink_review_queue",
                "metadata": {
                    "langgraph_node": "sink_review_queue",
                    "condition_label": "human_decision_recorded",
                },
                "data": {"input": resume_map},
            }
            await self._pause_if_configured()
            yield {
                "event": "on_chain_end",
                "name": "sink_review_queue",
                "metadata": {"langgraph_node": "sink_review_queue"},
                "data": {
                    "output": {
                        "hitl_gate_status": "RESOLVED",
                        "final_action": str(
                            resume_map.get("action") or HitlAction.REQUEST_MORE_INFO.value
                        ),
                        "resolved_by": str(
                            resume_map.get("resolved_by") or "dr_synthetic_reviewer_01"
                        ),
                        "disposition": case.expected_disposition.value,
                        "autonomous_denial_blocked": True,
                    }
                },
            }
            return

        # 1. Bronze/Silver PHI Scrub Gate
        await self._pause_if_configured()
        yield {
            "event": "on_chain_start",
            "name": "silver_phi_scrub",
            "metadata": {
                "langgraph_node": "silver_phi_scrub",
                "condition_label": "13_kahn_dqd_passed",
            },
            "data": {"input": dict(input) if isinstance(input, Mapping) else {}},
        }
        scrubber = PhiSecretScrubber()
        for note in case.notes:
            scrubber.scrub_and_validate(
                {"doc_id": note.doc_id, "text": note.redacted_text}, strict=True
            )
        yield {
            "event": "on_custom_event",
            "name": "glassbox.guardrail",
            "metadata": {"langgraph_node": "silver_phi_scrub"},
            "data": {
                "gate_id": "gate-phi-scrub-01",
                "gate_name": "Bronze-to-Silver PHI Scrubber",
                "verdict": GuardrailOutcome.PASS.value,
                "rule_category": RuleCategory.PHI_SAFETY.value,
                "business_message": (
                    "All synthetic clinical notes passed PHI redaction before model inference."
                ),
                "technical_detail": (
                    f"phi-scrub-v2.1 verified 0 raw SSN/MRN/DOB leaks across "
                    f"{len(case.notes)} note(s)."
                ),
                "evidence_refs": [note.doc_id for note in case.notes],
                "stage": StageType.SILVER.value,
            },
        }
        await self._pause_if_configured()
        yield {
            "event": "on_chain_end",
            "name": "silver_phi_scrub",
            "metadata": {"langgraph_node": "silver_phi_scrub"},
            "data": {
                "output": {
                    "phi_scrub_passed": True,
                    "redacted_note_count": len(case.notes),
                }
            },
        }

        # 2. FastMCP Read-Only Policy & Redacted Chart Lookup
        await self._pause_if_configured()
        yield {
            "event": "on_chain_start",
            "name": "fastmcp_policy_lookup",
            "metadata": {
                "langgraph_node": "fastmcp_policy_lookup",
                "condition_label": "phi_clean",
            },
            "data": {"input": {"cpt_code": case.cpt_code}},
        }
        policy_result = await self._mcp_server.call_tool(
            "get_policy_criteria_by_cpt",
            {
                "cpt_code": case.cpt_code,
                "policy_id": case.policy.policy_id,
                "icd10_codes": list(case.icd10_codes),
            },
        )
        notes_result = await self._mcp_server.call_tool(
            "get_redacted_patient_notes",
            {
                "request_id": case.request_id,
                "patient_id": case.patient_id,
            },
        )
        await self._pause_if_configured()
        yield {
            "event": "on_chain_end",
            "name": "fastmcp_policy_lookup",
            "metadata": {"langgraph_node": "fastmcp_policy_lookup"},
            "data": {
                "output": {
                    "policy_id": str(policy_result["policy_id"]),
                    "cms_reference": str(policy_result["cms_reference"]),
                    "criteria_count": len(policy_result.get("criteria", [])),
                    "notes_loaded": len(notes_result.get("notes", [])),
                }
            },
        }

        # 3. LangGraph Policy Comparator (with cyclic Run 1/2 -> Run 2/2 on contradiction traps)
        text_provenance = build_text_provenance_artifact(case)
        text_art_id = f"art-pa-text-{case.request_id}"

        await self._pause_if_configured()
        yield {
            "event": "on_chain_start",
            "name": "langgraph_policy_eval",
            "metadata": {
                "langgraph_node": "langgraph_policy_eval",
                "condition_label": "policy_loaded",
            },
            "data": {"input": {"policy_id": case.policy.policy_id}},
        }
        yield {
            "event": "on_chat_model_end",
            "name": "ChatModel",
            "metadata": {"langgraph_node": "langgraph_policy_eval"},
            "data": {
                "output": {
                    "usage_metadata": {
                        "input_tokens": 820,
                        "output_tokens": 195,
                        "total_tokens": 1015,
                    }
                }
            },
        }

        if case.requires_cyclic_reverify:
            await self._pause_if_configured()
            yield {
                "event": "on_chain_end",
                "name": "langgraph_policy_eval",
                "metadata": {"langgraph_node": "langgraph_policy_eval"},
                "data": {
                    "output": {
                        "iteration": 1,
                        "contradiction_detected": True,
                        "reverify_required": True,
                        "candidate_disposition": "PENDING",
                    }
                },
            }

            await self._pause_if_configured()
            yield {
                "event": "on_chain_start",
                "name": "langgraph_policy_eval",
                "metadata": {
                    "langgraph_node": "langgraph_policy_eval",
                    "condition_label": "pcp_vs_pt_conflict",
                },
                "data": {"input": {"reverify": True}},
            }
            yield {
                "event": "on_chat_model_end",
                "name": "ChatModel",
                "metadata": {"langgraph_node": "langgraph_policy_eval"},
                "data": {
                    "output": {
                        "usage_metadata": {
                            "input_tokens": 960,
                            "output_tokens": 240,
                            "total_tokens": 1200,
                        }
                    }
                },
            }
            yield {
                "event": "on_custom_event",
                "name": "glassbox.artifact",
                "metadata": {"langgraph_node": "langgraph_policy_eval"},
                "data": {
                    "artifact_id": text_art_id,
                    "role": ArtifactRole.INTERMEDIATE.value,
                    "payload": text_provenance,
                    "business_caption": (
                        f"Detected multi-author clinical contradiction "
                        f"({case.ambiguity_trap.value}); Zero-Math rule check failed."
                    ),
                    "dev_notes": (
                        "All citations SHA-256 & char-offset grounded; Zero-Math deterministic "
                        "rule evaluated after cyclic re-verification."
                    ),
                    "artifact_display_meta": {"iteration": 2, "grounding_verified": True},
                    "gen_ai_operation": "chat",
                },
            }
            await self._pause_if_configured()
            yield {
                "event": "on_chain_end",
                "name": "langgraph_policy_eval",
                "metadata": {"langgraph_node": "langgraph_policy_eval"},
                "data": {
                    "output": {
                        "iteration": 2,
                        "conservative_therapy_met": case.rule_check.passed,
                        "contradiction_detected": True,
                        "reverify_required": False,
                        "candidate_disposition": case.expected_disposition.value,
                    }
                },
            }
        else:
            yield {
                "event": "on_custom_event",
                "name": "glassbox.artifact",
                "metadata": {"langgraph_node": "langgraph_policy_eval"},
                "data": {
                    "artifact_id": text_art_id,
                    "role": ArtifactRole.INTERMEDIATE.value,
                    "payload": text_provenance,
                    "business_caption": (
                        f"Grounded clinical findings for {case.ambiguity_trap.value}; "
                        "Zero-Math deterministic rule check did not pass."
                    ),
                    "dev_notes": (
                        "All citations SHA-256 & char-offset grounded; deterministic Python "
                        "rule engine computed criterion outcome."
                    ),
                    "artifact_display_meta": {"iteration": 1, "grounding_verified": True},
                    "gen_ai_operation": "chat",
                },
            }
            await self._pause_if_configured()
            yield {
                "event": "on_chain_end",
                "name": "langgraph_policy_eval",
                "metadata": {"langgraph_node": "langgraph_policy_eval"},
                "data": {
                    "output": {
                        "iteration": 1,
                        "rule_passed": case.rule_check.passed,
                        "ambiguity_trap": case.ambiguity_trap.value,
                        "candidate_disposition": case.expected_disposition.value,
                    }
                },
            }

        # 4. No-Autonomous-Denial Safety Guardrail
        await self._pause_if_configured()
        yield {
            "event": "on_chain_start",
            "name": "autonomous_denial_guard",
            "metadata": {
                "langgraph_node": "autonomous_denial_guard",
                "condition_label": case.rule_check.rule_id,
            },
            "data": {"input": {"candidate_disposition": case.expected_disposition.value}},
        }
        yield {
            "event": "on_custom_event",
            "name": "glassbox.guardrail",
            "metadata": {"langgraph_node": "autonomous_denial_guard"},
            "data": {
                "gate_id": "gate-no-auto-deny-02",
                "gate_name": "No-Autonomous-Denial Clinical Safety Guardrail",
                "verdict": GuardrailOutcome.ESCALATE.value,
                "rule_category": RuleCategory.CLINICAL_POLICY.value,
                "business_message": (
                    f"Autonomous denial blocked ({case.ambiguity_trap.value}); "
                    "mandatory human clinical review required."
                ),
                "technical_detail": (
                    f"Rule {case.rule_check.rule_id} evaluated passed={case.rule_check.passed}; "
                    f"enforced {case.expected_disposition.value} with "
                    "autonomous_denial_blocked=True."
                ),
                "evidence_refs": [text_art_id, case.rule_check.rule_id],
                "payload_display_meta": {"autonomous_denial_blocked": True},
                "stage": StageType.GUARDRAIL.value,
            },
        }
        await self._pause_if_configured()
        yield {
            "event": "on_chain_end",
            "name": "autonomous_denial_guard",
            "metadata": {"langgraph_node": "autonomous_denial_guard"},
            "data": {
                "output": {
                    "autonomous_denial_blocked": True,
                    "human_review_required": True,
                }
            },
        }

        # 5. Amber HITL Escalation Gate (__interrupt__)
        await self._pause_if_configured()
        yield {
            "event": "on_chain_start",
            "name": "hitl_escalation_gate",
            "metadata": {
                "langgraph_node": "hitl_escalation_gate",
                "condition_label": "escalate_human",
            },
            "data": {"input": {"subject_id": case.patient_id}},
        }
        hitl_artifact = HitlDecisionArtifact(
            gate_title=(
                f"Prior Authorization Clinical Review Gate — "
                f"{case.policy.policy_title} (CPT {case.cpt_code})"
            ),
            subject_id=case.patient_id,
            disposition=case.expected_disposition,
            autonomous_denial_blocked=True,
            reason_code=case.reason_code,
            rationale_summary=case.rationale_summary,
            evidence_refs=[
                text_art_id,
                *[note.doc_id for note in case.notes],
                case.policy.cms_reference,
            ],
            available_actions=[
                HitlAction.APPROVE,
                HitlAction.REQUEST_MORE_INFO,
                HitlAction.ESCALATE_CLINICAL_DIRECTOR,
                HitlAction.HUMAN_DENY_WITH_RATIONALE,
            ],
            resolution=None,
            display_meta={
                "badge_color": "amber",
                "patient_id": case.patient_id,
                "ambiguity_trap": case.ambiguity_trap.value,
            },
        )
        await self._pause_if_configured()
        yield {
            "event": "on_chain_end",
            "name": "hitl_escalation_gate",
            "metadata": {"langgraph_node": "hitl_escalation_gate"},
            "data": {
                "output": {
                    "hitl_gate_status": "AWAITING_HUMAN",
                    "__interrupt__": {
                        "artifact_id": f"art-pa-hitl-{case.request_id}",
                        "artifact": hitl_artifact,
                    },
                }
            },
        }


def probe_local_fastmcp_readonly(
    url: str = "http://127.0.0.1:8110/mcp",
    timeout_s: float = 1.5,
) -> dict[str, Any]:
    """Perform a read-only loopback probe against an optional local FastMCP endpoint."""
    validate_telemetry_url(url, field_name="fastmcp_url")
    parsed = urlparse(url)
    if parsed.hostname not in {"127.0.0.1", "localhost"}:
        raise ValueError("probe_local_fastmcp_readonly only permits loopback hosts.")

    try:
        with httpx.Client(timeout=timeout_s, trust_env=False) as client:
            response = client.post(
                url,
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                headers={"Accept": "application/json, text/event-stream"},
            )
        return {
            "url": url,
            "reachable": 200 <= response.status_code < 500,
            "status_code": response.status_code,
            "detail": "ok" if response.status_code < 500 else f"http_{response.status_code}",
        }
    except httpx.HTTPError as exc:
        return {
            "url": url,
            "reachable": False,
            "status_code": None,
            "detail": type(exc).__name__,
        }


def build_pilot_run_factory(
    *,
    default_case_id: str = "conflicting_pcp_specialist",
    sibling_repo_path: Path | None = None,
    step_delay_s: float = 0.0,
    probe_fastmcp_url: str | None = None,
) -> Callable[..., Awaitable[dict[str, Any]]]:
    """Return an async run factory decoupled from src.server for live or offline execution."""

    async def _run_pilot(
        emitter: GlassboxEmitterProtocol,
        hitl_responder: HitlResponderProtocol | None,
        run_id: str,
        thread_id: str,
        params: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        case_id = str((params or {}).get("case_id") or default_case_id)
        case = load_pilot_case(case_id, sibling_repo_path=sibling_repo_path)
        topology = build_prior_auth_topology()
        lineage_keys = {
            "patient_id": case.patient_id,
            "encounter_id": case.encounter_id,
            "request_id": case.request_id,
        }

        probe_meta: dict[str, str | int | bool] = {}
        if probe_fastmcp_url is not None:
            probe_result = probe_local_fastmcp_readonly(probe_fastmcp_url)
            probe_meta["local_fastmcp_reachable"] = bool(probe_result["reachable"])

        with emitter.run(
            thread_id=thread_id,
            run_id=run_id,
            node_id="origin_synthea",
            stage=StageType.ORIGIN,
            finish_node_id="sink_review_queue",
            finish_stage=StageType.SERVING,
            lineage_keys=lineage_keys,
        ) as run_ctx:
            emitter.declare_topology(
                topology,
                node_id="origin_synthea",
                stage=StageType.ORIGIN,
                lineage_keys=lineage_keys,
            )

            stage0_builder = build_stage0_builder(case)
            stage0_builder.emit(
                emitter,
                artifact_id=f"art-pa-origin-{case.request_id}",
                node_id="origin_synthea",
                business_caption=(
                    f"Verified 100% synthetic Synthea intake ({case.source_origin_label}) "
                    f"with {len(case.policy_corpus_refs)} CMS policies and 13/13 Kahn DQD passes."
                ),
                dev_notes=(
                    f"Stage 0 origin manifest anchored to {case.patient_id}; zero real PHI present."
                ),
                artifact_display_meta={
                    "dqd_checks": "13/13",
                    "policies": len(case.policy_corpus_refs),
                    **probe_meta,
                },
                lens_hint=LensHint.BOTH,
                lineage_keys=lineage_keys,
            )

            mcp_server = PriorAuthFastMCPServer(case)
            register_glassbox_middleware(
                mcp_server,
                emitter,
                node_id="fastmcp_policy_lookup",
                stage=StageType.AGENT,
                lineage_keys=lineage_keys,
            )

            graph = PriorAuthLangGraph(case, mcp_server, step_delay_s=step_delay_s)
            adapter = LangGraphGlassboxAdapter(
                emitter,
                topology=topology,
                state_scope="langgraph.prior_auth_state",
            )
            initial_state: dict[str, Any] = {
                "case_id": case.case_id,
                "request_id": case.request_id,
                "cpt_code": case.cpt_code,
                "iteration": 1,
                "contradiction_detected": False,
                "candidate_disposition": "PENDING",
            }
            final_state = await adapter.run(
                graph,
                initial_state,
                thread_id=thread_id,
                run_id=run_id,
                hitl_responder=hitl_responder,
                emit_run_envelope=False,
                declare_topology=False,
                initial_state=initial_state,
                lineage_keys=lineage_keys,
                finish_node_id="sink_review_queue",
            )
            run_ctx.result = {
                "case_id": case.case_id,
                "disposition": case.expected_disposition.value,
                "autonomous_denial_blocked": True,
                "final_action": final_state.get("final_action"),
            }
            return final_state

    return _run_pilot


def _resolve_hitl_action(decision: str) -> HitlAction:
    normalized = decision.strip().lower()
    if normalized in _DECISION_ACTION_MAP:
        return _DECISION_ACTION_MAP[normalized]
    try:
        return HitlAction(decision.strip().upper())
    except ValueError as exc:
        valid = ", ".join(sorted(_DECISION_ACTION_MAP))
        raise ValueError(f"Unknown HITL decision {decision!r}. Expected one of: {valid}.") from exc


def _default_access_context() -> AccessContext:
    return AccessContext(
        auth_mode=AuthMode.LOCAL_SYNTHETIC,
        principal_label="clinical_reviewer_demo",
        allowed_scopes=["prior_auth:read", "cms_policy:read", "hitl:queue"],
        masked_columns=["synthetic_ssn", "exact_birth_date"],
        has_token_present=True,
        fail_closed_enforced=True,
    )


async def run_pilot_offline_async(
    *,
    output_path: Path,
    case_id: str = "conflicting_pcp_specialist",
    decision: str = "request_info",
    operator_note: str = (
        "Requesting signed physical therapy attendance log and clinician clarification."
    ),
    resolved_by: str = "dr_synthetic_reviewer_01",
    sibling_repo_path: Path | None = None,
    runtime_config: GlassboxRuntimeConfig | None = None,
) -> TraceBundleReceipt:
    """Run pilot offline asynchronously and validate .gbx.ndjson via TraceValidator."""
    action = _resolve_hitl_action(decision)
    cfg = runtime_config if runtime_config is not None else load_runtime_config()
    run_factory = build_pilot_run_factory(
        default_case_id=case_id,
        sibling_repo_path=sibling_repo_path,
        step_delay_s=0.0,
    )

    async def _deterministic_responder(
        artifact: HitlDecisionArtifact,
        artifact_id: str,
    ) -> HitlResolution:
        _ = artifact, artifact_id
        return HitlResolution(
            resolved_by=resolved_by,
            action=action,
            rationale=operator_note,
            resolved_at=datetime.now(UTC),
        )

    sink = NdjsonSink(output_path, max_bytes=cfg.max_bundle_bytes)
    emitter = GlassboxEmitter(
        repo_id="databricks-hls-prior-auth-agent",
        access_context=_default_access_context(),
        sink=sink,
        runtime_config=cfg,
        strict_scrub=True,
    )
    with emitter:
        await run_factory(
            emitter,
            _deterministic_responder,
            f"run-{case_id}-01",
            f"thread-{case_id}",
            {"case_id": case_id},
        )
        emitter.flush()

    validator = TraceValidator(max_bundle_bytes=cfg.max_bundle_bytes)
    return validator.validate_ndjson(output_path)


def run_pilot_offline(
    *,
    output_path: Path,
    case_id: str = "conflicting_pcp_specialist",
    decision: str = "request_info",
    operator_note: str = (
        "Requesting signed physical therapy attendance log and clinician clarification."
    ),
    resolved_by: str = "dr_synthetic_reviewer_01",
    sibling_repo_path: Path | None = None,
    runtime_config: GlassboxRuntimeConfig | None = None,
) -> TraceBundleReceipt:
    """Run the Prior Authorization pilot offline end-to-end and return a validated C8 receipt."""
    return asyncio.run(
        run_pilot_offline_async(
            output_path=output_path,
            case_id=case_id,
            decision=decision,
            operator_note=operator_note,
            resolved_by=resolved_by,
            sibling_repo_path=sibling_repo_path,
            runtime_config=runtime_config,
        )
    )


def _import_server_symbol(module_names: Sequence[str], symbol_name: str) -> Any:
    for mod_name in module_names:
        try:
            mod = importlib.import_module(mod_name)
        except ImportError:
            continue
        found = getattr(mod, symbol_name, None)
        if found is not None:
            return found
    raise ImportError(
        f"Required live server symbol {symbol_name!r} is unavailable in {list(module_names)}."
    )


def _call_with_supported_kwargs(callable_obj: Any, /, *args: Any, **kwargs: Any) -> Any:
    sig = inspect.signature(callable_obj)
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
    if has_var_kw:
        return callable_obj(*args, **kwargs)
    filtered = {k: v for k, v in kwargs.items() if k in sig.parameters}
    return callable_obj(*args, **filtered)


def _run_serve_mode(args: argparse.Namespace) -> int:
    """Lazily import src.server live runtime and launch the interactive Prior-Auth pilot UI."""
    live_run_hub_cls = _import_server_symbol(
        ("src.server", "src.server.sse_hub"),
        "LiveRunHub",
    )
    create_live_app_fn = _import_server_symbol(
        ("src.server", "src.server.live_app"),
        "create_live_app",
    )
    resolve_dist_dir_fn = _import_server_symbol(
        ("src.server", "src.server.static_app"),
        "resolve_dist_dir",
    )
    uvicorn_mod = importlib.import_module("uvicorn")

    sibling_path = _resolve_cli_sibling_path(args.sibling_repo)
    base_cfg = load_runtime_config()
    cfg = GlassboxRuntimeConfig(
        host=args.host,
        port=args.port,
        mlflow_uri=base_cfg.mlflow_uri,
        phoenix_uri=base_cfg.phoenix_uri,
        max_bundle_bytes=base_cfg.max_bundle_bytes,
        max_sample_rows=base_cfg.max_sample_rows,
    )
    dist_dir = resolve_dist_dir_fn(Path(args.dist_dir) if args.dist_dir else None)
    run_factory = build_pilot_run_factory(
        default_case_id=args.case,
        sibling_repo_path=sibling_path,
        step_delay_s=args.step_delay,
    )

    hub = _call_with_supported_kwargs(live_run_hub_cls, config=cfg)
    app = _call_with_supported_kwargs(
        create_live_app_fn,
        hub,
        dist_dir=dist_dir,
        config=cfg,
        run_factory=run_factory,
        available_cases=AVAILABLE_PILOT_CASES,
        default_record_path=Path(args.record) if args.record else None,
        auto_start_params={"case_id": args.case} if args.auto_start else None,
    )

    url = f"http://{cfg.host}:{cfg.port}/"
    if args.open:
        webbrowser.open(url)
    uvicorn_mod.run(app, host=cfg.host, port=cfg.port, log_level="info")
    return 0


def _run_upstream_sse_mode(args: argparse.Namespace) -> int:
    """Lazily import FastAPI/uvicorn to expose a loopback AG-UI SSE stream for glassbox attach."""
    fastapi_mod = importlib.import_module("fastapi")
    responses_mod = importlib.import_module("fastapi.responses")
    uvicorn_mod = importlib.import_module("uvicorn")

    sibling_path = _resolve_cli_sibling_path(args.sibling_repo)
    base_cfg = load_runtime_config()
    cfg = GlassboxRuntimeConfig(
        host=args.host,
        port=args.port,
        mlflow_uri=base_cfg.mlflow_uri,
        phoenix_uri=base_cfg.phoenix_uri,
        max_bundle_bytes=base_cfg.max_bundle_bytes,
        max_sample_rows=base_cfg.max_sample_rows,
    )
    action = _resolve_hitl_action(args.decision)
    run_factory = build_pilot_run_factory(
        default_case_id=args.case,
        sibling_repo_path=sibling_path,
        step_delay_s=args.step_delay,
    )

    app = fastapi_mod.FastAPI(title="glassbox-prior-auth-upstream-sse")

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "mode": "upstream-sse", "case_id": args.case}

    @app.get("/api/events")
    async def stream_events() -> Any:
        memory_sink = MemoryListSink()
        emitter = GlassboxEmitter(
            repo_id="databricks-hls-prior-auth-agent",
            access_context=_default_access_context(),
            sink=memory_sink,
            runtime_config=cfg,
            strict_scrub=True,
        )

        async def _auto_responder(
            artifact: HitlDecisionArtifact,
            artifact_id: str,
        ) -> HitlResolution:
            _ = artifact, artifact_id
            return HitlResolution(
                resolved_by=args.resolved_by,
                action=action,
                rationale=args.operator_note,
                resolved_at=datetime.now(UTC),
            )

        with emitter:
            await run_factory(
                emitter,
                _auto_responder,
                f"run-sse-{args.case}-01",
                f"thread-sse-{args.case}",
                {"case_id": args.case},
            )
        frames = memory_sink.to_sse_frames()

        async def _frame_gen() -> AsyncIterator[str]:
            for frame in frames:
                yield frame
                if args.step_delay > 0:
                    await asyncio.sleep(args.step_delay)

        return responses_mod.StreamingResponse(
            _frame_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache"},
        )

    uvicorn_mod.run(app, host=cfg.host, port=cfg.port, log_level="info")
    return 0


def _resolve_cli_sibling_path(raw_arg: str | None) -> Path | None:
    if raw_arg is None:
        return None
    if raw_arg == "__AUTO__":
        return resolve_sibling_repo_path()
    return resolve_sibling_repo_path(Path(raw_arg))


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m examples.prior_auth_pilot.pilot_runner",
        description="glassbox-flow Prior Authorization live & offline pilot runner.",
    )
    mode_group = parser.add_mutually_exclusive_group(required=True)
    mode_group.add_argument(
        "--record-only",
        action="store_true",
        help="Execute deterministically offline and write a validated .gbx.ndjson bundle.",
    )
    mode_group.add_argument(
        "--serve",
        action="store_true",
        help="Serve the interactive live Prior-Auth pilot UI on loopback.",
    )
    mode_group.add_argument(
        "--upstream-sse",
        action="store_true",
        help="Serve a loopback AG-UI SSE stream for `glassbox attach` demonstrations.",
    )

    parser.add_argument(
        "--case",
        default="conflicting_pcp_specialist",
        help=f"Pilot case key ({', '.join(AVAILABLE_PILOT_CASES)}) or sibling DEV case_id.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output .gbx.ndjson path (required with --record-only).",
    )
    parser.add_argument(
        "--record",
        type=Path,
        default=None,
        help="Optional recording .gbx.ndjson path when using --serve.",
    )
    parser.add_argument(
        "--decision",
        default="request_info",
        help="HITL decision action for --record-only or --upstream-sse.",
    )
    parser.add_argument(
        "--operator-note",
        default="Requesting signed physical therapy attendance log and clinician clarification.",
        help="Human reviewer rationale note for deterministic HITL resolution.",
    )
    parser.add_argument(
        "--resolved-by",
        default="dr_synthetic_reviewer_01",
        help="Human reviewer label for HitlResolution.",
    )
    parser.add_argument(
        "--sibling-repo",
        nargs="?",
        const="__AUTO__",
        default=None,
        help="Optional read-only sibling repo path (omit value to auto-discover).",
    )
    parser.add_argument(
        "--host",
        choices=("127.0.0.1", "localhost"),
        default="127.0.0.1",
        help="Loopback bind host.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Loopback bind port (default 8130 for --serve, 8131 for --upstream-sse).",
    )
    parser.add_argument(
        "--step-delay",
        type=float,
        default=0.08,
        help="Optional per-step delay in seconds for live visual pacing.",
    )
    parser.add_argument(
        "--auto-start",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Automatically start a pilot run on --serve boot.",
    )
    parser.add_argument(
        "--open",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Open browser automatically in --serve mode.",
    )
    parser.add_argument(
        "--dist-dir",
        default=None,
        help="Optional built frontend dist directory for --serve.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for offline recording, interactive live serving, or upstream SSE."""
    parser = _build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.record_only:
        if args.out is None:
            parser.error("--record-only requires --out <path>.")
        sibling_path = _resolve_cli_sibling_path(args.sibling_repo)
        receipt = run_pilot_offline(
            output_path=args.out,
            case_id=args.case,
            decision=args.decision,
            operator_note=args.operator_note,
            resolved_by=args.resolved_by,
            sibling_repo_path=sibling_path,
        )
        print(receipt.model_dump_json(indent=2))
        return 0 if receipt.passed else 1

    if args.serve:
        if args.port is None:
            args.port = 8130
        return _run_serve_mode(args)

    if args.upstream_sse:
        if args.port is None:
            args.port = 8131
        return _run_upstream_sse_mode(args)

    return 2


if __name__ == "__main__":
    sys.exit(main())
