"""Unit and integration tests for LangGraphGlassboxAdapter (M3)."""

from __future__ import annotations

import sys
import types
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import pytest

from src.adapters import (
    CompiledGraphProtocol,
    HitlResponderProtocol,
    LangGraphGlassboxAdapter,
    ResumeCommand,
    build_langgraph_resume_command,
)
from src.contracts.artifacts import (
    HitlAction,
    HitlDecisionArtifact,
    HitlDisposition,
    HitlResolution,
)
from src.contracts.schemas import (
    AccessContext,
    AuthMode,
    GlassboxEventName,
    GuardrailOutcome,
    NodeKind,
    PipelineMode,
    RuleCategory,
    StageType,
    TopologyEdge,
    TopologyNode,
    TopologySpec,
)
from src.sdk.emitter import GlassboxEmitter, NoOpEmitter
from src.sdk.sinks import MemoryListSink, NdjsonSink
from src.sdk.stage0 import Stage0ManifestBuilder
from src.sdk.validator import TraceValidator


def _access_context() -> AccessContext:
    return AccessContext(
        auth_mode=AuthMode.LOCAL_SYNTHETIC,
        principal_label="unit_test_reviewer",
        allowed_scopes=["prior_auth:read", "hitl:queue"],
        masked_columns=["synthetic_ssn"],
        has_token_present=True,
        fail_closed_enforced=True,
    )


def _sample_topology() -> TopologySpec:
    return TopologySpec(
        topology_id="topo-lg-test",
        pipeline_mode=PipelineMode.AGENTIC,
        declares_synthetic_origin=True,
        nodes=[
            TopologyNode(
                node_id="origin",
                label="Stage 0 Origin",
                kind=NodeKind.SOURCE,
                stage=StageType.ORIGIN,
            ),
            TopologyNode(
                node_id="eval_node",
                label="Policy Evaluator",
                kind=NodeKind.AGENT,
                stage=StageType.AGENT,
            ),
            TopologyNode(
                node_id="hitl_gate",
                label="Human Gate",
                kind=NodeKind.HITL,
                stage=StageType.HITL,
            ),
            TopologyNode(
                node_id="sink",
                label="Final Sink",
                kind=NodeKind.SINK,
                stage=StageType.SERVING,
            ),
        ],
        edges=[
            TopologyEdge(edge_id="e-origin-eval", source="origin", target="eval_node"),
            TopologyEdge(
                edge_id="e-eval-retry",
                source="eval_node",
                target="eval_node",
                is_cyclic=True,
                condition="reverify_conflict",
            ),
            TopologyEdge(edge_id="e-eval-hitl", source="eval_node", target="hitl_gate"),
            TopologyEdge(edge_id="e-hitl-sink", source="hitl_gate", target="sink"),
        ],
    )


@dataclass
class _FakeInterrupt:
    value: Any


class _CyclicHitlGraph:
    """Mock compiled LangGraph exercising nested subchains, cyclic retries, tokens, and HITL."""

    def __init__(self) -> None:
        self.received_inputs: list[Any] = []

    async def astream_events(
        self,
        input: Any,
        config: Mapping[str, Any] | None = None,
        *,
        version: Literal["v2"] = "v2",
    ) -> AsyncIterator[Mapping[str, Any]]:
        _ = config, version
        self.received_inputs.append(input)

        if isinstance(input, ResumeCommand):
            yield {
                "event": "on_chain_start",
                "name": "sink",
                "metadata": {"langgraph_node": "sink", "condition_label": "human_resolved"},
                "data": {"input": input.resume},
            }
            yield {
                "event": "on_chain_end",
                "name": "sink",
                "metadata": {"langgraph_node": "sink"},
                "data": {
                    "output": {
                        "status": "QUEUED_FINAL",
                        "resolved_action": input.resume["action"],
                    }
                },
            }
            return

        # Pass 1: eval_node iter 1 with nested RunnableSequence & two chat model calls
        yield {
            "event": "on_chain_start",
            "name": "LangGraph",
            "metadata": {},
            "data": {},
        }
        yield {
            "event": "on_chain_start",
            "name": "eval_node",
            "metadata": {"langgraph_node": "eval_node"},
            "data": {"input": input},
        }
        # Nested sub-chain inside eval_node must NOT increment iteration or emit fake self-loop!
        yield {
            "event": "on_chain_start",
            "name": "RunnableSequence",
            "metadata": {"langgraph_node": "eval_node"},
            "data": {},
        }
        yield {
            "event": "on_chat_model_end",
            "name": "ChatModel",
            "metadata": {"langgraph_node": "eval_node"},
            "data": {
                "output": {
                    "usage_metadata": {
                        "input_tokens": 100,
                        "output_tokens": 25,
                        "total_tokens": 125,
                    }
                }
            },
        }
        yield {
            "event": "on_chat_model_end",
            "name": "ChatModel",
            "metadata": {"langgraph_node": "eval_node"},
            "data": {
                "output": {
                    "response_metadata": {
                        "token_usage": {
                            "prompt_tokens": 50,
                            "completion_tokens": 15,
                            "total_tokens": 65,
                        }
                    }
                }
            },
        }
        yield {
            "event": "on_chain_end",
            "name": "RunnableSequence",
            "metadata": {"langgraph_node": "eval_node"},
            "data": {"output": "ignored_inner_output"},
        }
        yield {
            "event": "on_chain_end",
            "name": "eval_node",
            "metadata": {"langgraph_node": "eval_node"},
            "data": {
                "output": {
                    "iteration": 1,
                    "needs_retry": True,
                    # Dynamic concatenated leak value must be scrubbed before STATE_DELTA!
                    "transient_secret": "dapi" + "0123456789abcdef01234567",
                }
            },
        }

        # Cyclic self-loop: eval_node iter 2
        yield {
            "event": "on_chain_start",
            "name": "eval_node",
            "metadata": {
                "langgraph_node": "eval_node",
                "condition_label": "reverify_conflict",
            },
            "data": {},
        }
        yield {
            "event": "on_custom_event",
            "name": "glassbox.guardrail",
            "metadata": {"langgraph_node": "eval_node"},
            "data": {
                "gate_id": "gate-conflict-01",
                "gate_name": "Conflict Guard",
                "verdict": GuardrailOutcome.ESCALATE.value,
                "rule_category": RuleCategory.CLINICAL_POLICY.value,
                "business_message": "Detected clinical conflict; escalating to human reviewer.",
                "technical_detail": "PCP vs PT duration mismatch triggered cyclic re-verify.",
                "evidence_refs": ["doc-01"],
            },
        }
        yield {
            "event": "on_chain_end",
            "name": "eval_node",
            "metadata": {"langgraph_node": "eval_node"},
            "data": {
                "output": {
                    "iteration": 2,
                    "needs_retry": False,
                    "candidate_disposition": "ESCALATE_HUMAN",
                }
            },
        }

        # HITL gate triggers LangGraph __interrupt__
        yield {
            "event": "on_chain_start",
            "name": "hitl_gate",
            "metadata": {"langgraph_node": "hitl_gate"},
            "data": {},
        }
        yield {
            "event": "on_chain_end",
            "name": "hitl_gate",
            "metadata": {"langgraph_node": "hitl_gate"},
            "data": {
                "output": {
                    "awaiting_human": True,
                    "__interrupt__": (
                        _FakeInterrupt(
                            value={
                                "artifact_id": "art-hitl-test-01",
                                "gate_title": "Clinical Review Gate",
                                "subject_id": "syn-p-001",
                                "disposition": HitlDisposition.ESCALATE_HUMAN.value,
                                "autonomous_denial_blocked": True,
                                "reason_code": "THERAPY_CONFLICT",
                                "rationale_summary": "Needs clinician verification.",
                                "evidence_refs": ["doc-01"],
                                "available_actions": [
                                    HitlAction.APPROVE.value,
                                    HitlAction.REQUEST_MORE_INFO.value,
                                ],
                            }
                        ),
                    ),
                }
            },
        }


def test_protocols_and_resume_command_builder(monkeypatch: pytest.MonkeyPatch) -> None:
    graph = _CyclicHitlGraph()
    assert isinstance(graph, CompiledGraphProtocol)

    async def _responder(art: HitlDecisionArtifact, art_id: str) -> HitlResolution:
        _ = art, art_id
        return HitlResolution(
            resolved_by="dr_reviewer_01",
            action=HitlAction.APPROVE,
            rationale="Approved after chart review.",
            resolved_at=datetime.now(UTC),
        )

    assert isinstance(_responder, HitlResponderProtocol)

    # Without langgraph installed, falls back cleanly to ResumeCommand
    fallback = build_langgraph_resume_command({"action": "APPROVE"})
    assert isinstance(fallback, ResumeCommand)
    assert fallback.resume == {"action": "APPROVE"}

    # With mocked langgraph.types.Command, lazily instantiates it
    fake_mod = types.ModuleType("langgraph.types")

    class _FakeCommand:
        def __init__(self, *, resume: Any) -> None:
            self.resume = resume

    fake_mod.Command = _FakeCommand  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "langgraph.types", fake_mod)
    cmd = build_langgraph_resume_command({"action": "REQUEST_MORE_INFO"})
    assert isinstance(cmd, _FakeCommand)
    assert cmd.resume == {"action": "REQUEST_MORE_INFO"}


async def test_cyclic_iterations_tokens_scrubbed_deltas_and_hitl_resume() -> None:
    sink = MemoryListSink()
    emitter = GlassboxEmitter(
        repo_id="test-repo",
        access_context=_access_context(),
        sink=sink,
        strict_scrub=True,
        probe_active_telemetry=False,
    )
    adapter = LangGraphGlassboxAdapter(
        emitter,
        topology=_sample_topology(),
        state_scope="langgraph.test_state",
    )
    graph = _CyclicHitlGraph()

    seen_interrupts: list[tuple[str, HitlDecisionArtifact]] = []

    async def _responder(art: HitlDecisionArtifact, art_id: str) -> HitlResolution:
        seen_interrupts.append((art_id, art))
        assert art.resolution is None
        assert art.autonomous_denial_blocked is True
        return HitlResolution(
            resolved_by="dr_synthetic_01",
            action=HitlAction.REQUEST_MORE_INFO,
            rationale="Please attach signed therapy log.",
            resolved_at=datetime.now(UTC),
        )

    final_state = await adapter.run(
        graph,
        {"iteration": 0, "needs_retry": False},
        thread_id="thread-01",
        run_id="run-01",
        hitl_responder=_responder,
    )

    assert len(graph.received_inputs) == 2
    assert isinstance(graph.received_inputs[1], ResumeCommand)
    assert len(seen_interrupts) == 1
    assert seen_interrupts[0][0] == "art-hitl-test-01"
    assert final_state["status"] == "QUEUED_FINAL"
    assert final_state["resolved_action"] == "REQUEST_MORE_INFO"
    # Scrubbed secret never appears raw in returned state or emitted events
    assert final_state["transient_secret"] == "[REDACTED:PAT]"

    events = sink.events
    assert events[0]["type"] == "RUN_STARTED"
    assert events[-1]["type"] == "RUN_FINISHED"

    # Verify cyclic edge traversal with iteration=2
    edge_events = [
        ev
        for ev in events
        if ev["type"] == "CUSTOM" and ev["name"] == GlassboxEventName.EDGE_TRAVERSED.value
    ]
    edge_ids = [ev["value"]["edge_id"] for ev in edge_events]
    assert edge_ids == ["e-origin-eval", "e-eval-retry", "e-eval-hitl", "e-hitl-sink"]
    retry_edge = next(ev for ev in edge_events if ev["value"]["edge_id"] == "e-eval-retry")
    assert retry_edge["value"]["iteration"] == 2
    assert retry_edge["value"]["condition_label"] == "reverify_conflict"
    assert retry_edge["value"]["display_meta"]["cyclic_retry"] is True

    # Verify accumulated LLM TokenUsage on eval_node iter 1 STEP_FINISHED (150 prompt, 40 comp)
    eval_fin_events = [
        ev
        for ev in events
        if ev["type"] == "STEP_FINISHED" and ev["metadata"]["glassbox"]["node_id"] == "eval_node"
    ]
    assert len(eval_fin_events) == 2
    iter1_tel = eval_fin_events[0]["metadata"]["glassbox"]["telemetry"]
    assert iter1_tel["gen_ai_operation"] == "chat"
    assert iter1_tel["token_usage"] == {
        "prompt_tokens": 150,
        "completion_tokens": 40,
        "total_tokens": 190,
    }
    assert iter1_tel["latency_ms"] >= 0.0

    # Verify STATE_DELTA and JsonStateArtifact emitted with zero raw secrets
    state_deltas = [ev for ev in events if ev["type"] == "STATE_DELTA"]
    assert len(state_deltas) >= 3
    json_state_artifacts = [
        ev
        for ev in events
        if ev["type"] == "CUSTOM"
        and ev["name"] == GlassboxEventName.ARTIFACT_EMITTED.value
        and ev["value"]["artifact_type"] == "json_state"
    ]
    assert len(json_state_artifacts) == len(state_deltas)

    # Verify HitlDecisionArtifact emitted twice with SAME artifact_id: unresolved then resolved
    hitl_events = [
        ev
        for ev in events
        if ev["type"] == "CUSTOM"
        and ev["name"] == GlassboxEventName.ARTIFACT_EMITTED.value
        and ev["value"]["artifact_type"] == "hitl_decision"
    ]
    assert len(hitl_events) == 2
    assert hitl_events[0]["value"]["artifact_id"] == "art-hitl-test-01"
    assert hitl_events[1]["value"]["artifact_id"] == "art-hitl-test-01"
    assert hitl_events[0]["value"]["payload"]["resolution"] is None
    assert hitl_events[1]["value"]["payload"]["resolution"]["action"] == "REQUEST_MORE_INFO"
    assert hitl_events[1]["value"]["payload"]["resolution"]["resolved_by"] == "dr_synthetic_01"


async def test_missing_hitl_responder_raises_runtime_error() -> None:
    sink = MemoryListSink()
    emitter = GlassboxEmitter(
        repo_id="test-repo",
        access_context=_access_context(),
        sink=sink,
        strict_scrub=True,
        probe_active_telemetry=False,
    )
    adapter = LangGraphGlassboxAdapter(emitter, topology=_sample_topology())

    with pytest.raises(RuntimeError, match="without a hitl_responder"):
        await adapter.run(
            _CyclicHitlGraph(),
            {"iteration": 0},
            thread_id="thread-err",
            run_id="run-err",
            hitl_responder=None,
        )

    assert sink.events[-1]["type"] == "RUN_ERROR"


async def test_max_interrupt_rounds_guard_and_autonomous_denial_block() -> None:
    class _InfiniteInterruptGraph:
        async def astream_events(
            self,
            input: Any,
            config: Mapping[str, Any] | None = None,
            *,
            version: Literal["v2"] = "v2",
        ) -> AsyncIterator[Mapping[str, Any]]:
            _ = input, config, version
            yield {
                "event": "on_chain_start",
                "name": "hitl_gate",
                "metadata": {"langgraph_node": "hitl_gate"},
                "data": {},
            }
            yield {
                "event": "on_chain_end",
                "name": "hitl_gate",
                "metadata": {"langgraph_node": "hitl_gate"},
                "data": {"output": {"__interrupt__": {"reason": "Looping interrupt"}}},
            }

    async def _responder(art: HitlDecisionArtifact, art_id: str) -> HitlResolution:
        _ = art, art_id
        return HitlResolution(
            resolved_by="dr_reviewer_01",
            action=HitlAction.REQUEST_MORE_INFO,
            rationale="More info requested.",
            resolved_at=datetime.now(UTC),
        )

    emitter = NoOpEmitter()
    adapter = LangGraphGlassboxAdapter(
        emitter,
        topology=_sample_topology(),
        max_interrupt_rounds=2,
        emit_json_state_artifacts=False,
    )

    with pytest.raises(RuntimeError, match="Exceeded max_interrupt_rounds"):
        await adapter.run(
            _InfiniteInterruptGraph(),
            {},
            thread_id="t-loop",
            run_id="r-loop",
            hitl_responder=_responder,
        )

    # Custom interrupt mapper attempting autonomous denial on ESCALATE_HUMAN fails closed
    def _bad_mapper(raw: Any, node_id: str, iteration: int) -> tuple[str, HitlDecisionArtifact]:
        _ = raw, node_id, iteration
        return (
            "art-bad-hitl",
            HitlDecisionArtifact(
                gate_title="Bad Gate",
                subject_id="syn-p-01",
                disposition=HitlDisposition.ESCALATE_HUMAN,
                autonomous_denial_blocked=False,
                reason_code="BAD",
                rationale_summary="Should be rejected by adapter.",
                evidence_refs=["ref-1"],
                available_actions=[HitlAction.APPROVE],
                resolution=None,
            ),
        )

    bad_adapter = LangGraphGlassboxAdapter(
        NoOpEmitter(),
        topology=_sample_topology(),
        interrupt_mapper=_bad_mapper,
    )
    with pytest.raises(ValueError, match="autonomous_denial_blocked=True"):
        await bad_adapter.run(
            _InfiniteInterruptGraph(),
            {},
            thread_id="t-bad",
            run_id="r-bad",
            hitl_responder=_responder,
        )


async def test_langgraph_adapter_ndjson_validates_with_trace_validator(tmp_path: Path) -> None:
    out_path = tmp_path / "lg_trace.gbx.ndjson"
    sink = NdjsonSink(out_path)
    emitter = GlassboxEmitter(
        repo_id="test-repo",
        access_context=_access_context(),
        sink=sink,
        strict_scrub=True,
        probe_active_telemetry=False,
    )
    topology = _sample_topology()
    adapter = LangGraphGlassboxAdapter(emitter, topology=topology)

    async def _responder(art: HitlDecisionArtifact, art_id: str) -> HitlResolution:
        _ = art, art_id
        return HitlResolution(
            resolved_by="dr_synthetic_reviewer",
            action=HitlAction.APPROVE,
            rationale="Verified synthetic evidence.",
            resolved_at=datetime.now(UTC),
        )

    with (
        emitter,
        emitter.run(
            thread_id="t-val",
            run_id="r-val",
            node_id="origin",
            stage=StageType.ORIGIN,
            finish_node_id="sink",
        ),
    ):
        emitter.declare_topology(topology, node_id="origin", stage=StageType.ORIGIN)
        (
            Stage0ManifestBuilder()
            .with_attestation(
                is_synthetic=True,
                verified_by="test_validator",
                badge_label="100% SYNTHETIC — ZERO PHI",
            )
            .with_generator(tool="Synthea", version="3.3.0", seed=1)
            .emit(
                emitter,
                artifact_id="art-stage0-test",
                node_id="origin",
                business_caption="Synthetic Stage 0 origin.",
            )
        )
        await adapter.run(
            _CyclicHitlGraph(),
            {"iteration": 0},
            thread_id="t-val",
            run_id="r-val",
            hitl_responder=_responder,
            emit_run_envelope=False,
            declare_topology=False,
        )

    receipt = TraceValidator().validate_ndjson(out_path)
    assert receipt.passed is True
    assert receipt.is_synthetic_verified is True
    assert receipt.zero_secret_violations is True
    assert receipt.zero_host_path_leaks is True


async def test_custom_interrupt_event_custom_resume_builder_and_otel_mlflow_pointers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_otel = types.ModuleType("opentelemetry.trace")

    class _FakeSpanCtx:
        is_valid = True
        trace_id = int("4bf92f3577b34da6a3ce929d0e0e4736", 16)
        span_id = int("00f067aa0ba902b7", 16)

    class _FakeSpan:
        def get_span_context(self) -> _FakeSpanCtx:
            return _FakeSpanCtx()

    fake_otel.get_current_span = lambda: _FakeSpan()  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "opentelemetry.trace", fake_otel)

    fake_mlflow = types.ModuleType("mlflow")
    fake_mlflow.get_active_trace_id = lambda: "tr-lg-otel-01"  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "mlflow", fake_mlflow)

    class _CustomEventInterruptGraph:
        def __init__(self) -> None:
            self.resumed_with: Any = None

        async def astream_events(
            self,
            input: Any,
            config: Mapping[str, Any] | None = None,
            *,
            version: Literal["v2"] = "v2",
        ) -> AsyncIterator[Mapping[str, Any]]:
            _ = config, version
            if isinstance(input, dict) and input.get("custom_resume"):
                self.resumed_with = input
                yield {
                    "event": "on_chain_start",
                    "name": "sink",
                    "metadata": {"langgraph_node": "sink"},
                    "data": {},
                }
                yield {
                    "event": "on_chain_end",
                    "name": "sink",
                    "metadata": {"langgraph_node": "sink"},
                    "data": {"output": {"done": True}},
                }
                return

            yield {
                "event": "on_chain_start",
                "name": "hitl_gate",
                "metadata": {"langgraph_node": "hitl_gate"},
                "data": {},
            }
            yield {
                "event": "on_custom_event",
                "name": "__interrupt__",
                "metadata": {"langgraph_node": "hitl_gate"},
                "data": {"reason": "Custom event interrupt requires MD sign-off."},
            }

    sink = MemoryListSink()
    emitter = GlassboxEmitter(
        repo_id="test-repo",
        access_context=_access_context(),
        sink=sink,
        strict_scrub=True,
        probe_active_telemetry=True,
    )
    adapter = LangGraphGlassboxAdapter(
        emitter,
        topology=_sample_topology(),
        resume_command_builder=lambda res: {"custom_resume": True, "action": res.action.value},
    )
    graph = _CustomEventInterruptGraph()

    async def _responder(artifact: HitlDecisionArtifact, artifact_id: str) -> HitlResolution:
        _ = artifact, artifact_id
        return HitlResolution(
            resolved_by="dr_custom_01",
            action=HitlAction.APPROVE,
            rationale="Approved via custom resume command builder.",
            resolved_at=datetime.now(UTC),
        )

    final_state = await adapter.run(
        graph,
        {"start": True},
        thread_id="t-custom",
        run_id="r-custom",
        hitl_responder=_responder,
    )
    assert final_state["done"] is True
    assert graph.resumed_with == {"custom_resume": True, "action": "APPROVE"}

    step_fin = [ev for ev in sink.events if ev["type"] == "STEP_FINISHED"]
    assert step_fin
    tel = step_fin[-1]["metadata"]["glassbox"]["telemetry"]
    assert tel["otel_trace_id"] == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert tel["mlflow_trace_id"] == "tr-lg-otel-01"
    assert ":5050/" in tel["deep_links"]["mlflow_url"]
    assert ":6007/" in tel["deep_links"]["phoenix_url"]
