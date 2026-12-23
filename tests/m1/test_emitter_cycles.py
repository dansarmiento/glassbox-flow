"""Tests for GlassboxEmitter, NoOpEmitter, sinks, telemetry, and dual golden-flow round-trips."""

from __future__ import annotations

import hashlib
import json
import types
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from ag_ui.core import CustomEvent, EventType, StateDeltaEvent, StepStartedEvent
from pydantic import ValidationError

from src.contracts import (
    AccessContext,
    ArtifactRole,
    ArtifactType,
    AstCheckResult,
    AuthMode,
    ChartHint,
    CheckSeverity,
    ColumnValueType,
    DeterministicRuleEval,
    DiffHighlight,
    EngineTelemetry,
    ExecutionStatus,
    ExecutionSummary,
    FindingPolarity,
    GlassboxEventName,
    GlassboxMetadata,
    GlassboxRuntimeConfig,
    GuardrailOutcome,
    HitlAction,
    HitlDecisionArtifact,
    HitlDisposition,
    JsonPatchOperation,
    JsonStateArtifact,
    MetricValueType,
    NodeKind,
    OperatorHighlight,
    PipelineMode,
    ProvenanceFinding,
    Rfc6902Op,
    RuleCategory,
    SourceDocument,
    StageType,
    TableColumnSchema,
    TextCitation,
    TextProvenanceArtifact,
    TokenUsage,
    TopologyEdge,
    TopologyNode,
    TopologySpec,
)
from src.sdk import (
    BudgetGuard,
    CompositeSink,
    GlassboxEmitter,
    GlassboxEmitterProtocol,
    MemoryListSink,
    NdjsonSink,
    NoOpEmitter,
    ScrubViolationError,
    Stage0ManifestBuilder,
    TraceBudgetExceededError,
    TraceValidator,
    build_deep_links,
    build_metric_compare_artifact,
    build_spark_plan_code_gate,
    build_table_delta_artifact,
    create_emitter,
    encode_ndjson_line,
    resolve_telemetry_pointers,
)


def _step_clock(start: datetime, step_seconds: int = 1):
    current = [start]

    def _tick() -> datetime:
        val = current[0]
        current[0] = val + timedelta(seconds=step_seconds)
        return val

    return _tick


def _monotonic_sequence(values: list[float]):
    iterator = iter(values)

    def _next() -> float:
        return next(iterator)

    return _next


def _make_access_context() -> AccessContext:
    return AccessContext(
        auth_mode=AuthMode.LOCAL_SYNTHETIC,
        principal_label="demo_sdk_reviewer",
        allowed_scopes=["prior_auth:read", "hitl:queue"],
        masked_columns=["synthetic_ssn"],
        has_token_present=True,
        fail_closed_enforced=True,
    )


def _sample_topology(pipeline_mode: PipelineMode, origin_id: str, worker_id: str) -> TopologySpec:
    return TopologySpec(
        topology_id=f"topo-{pipeline_mode.value}-01",
        pipeline_mode=pipeline_mode,
        declares_synthetic_origin=True,
        nodes=[
            TopologyNode(
                node_id=origin_id,
                label="Stage 0 Synthetic Origin",
                kind=NodeKind.SOURCE,
                stage=StageType.ORIGIN,
            ),
            TopologyNode(
                node_id=worker_id,
                label="Primary Worker Node",
                kind=NodeKind.AGENT if pipeline_mode != PipelineMode.ETL else NodeKind.TRANSFORM,
                stage=StageType.AGENT if pipeline_mode != PipelineMode.ETL else StageType.SILVER,
            ),
            TopologyNode(
                node_id="serving_sink",
                label="Serving Sink",
                kind=NodeKind.SINK,
                stage=StageType.SERVING,
            ),
        ],
        edges=[
            TopologyEdge(
                edge_id="e-origin-worker",
                source=origin_id,
                target=worker_id,
                is_cyclic=False,
            ),
            TopologyEdge(
                edge_id="e-worker-retry",
                source=worker_id,
                target=worker_id,
                is_cyclic=True,
                condition="retry_verification",
            ),
            TopologyEdge(
                edge_id="e-worker-sink",
                source=worker_id,
                target="serving_sink",
                is_cyclic=False,
            ),
        ],
    )


def test_cyclic_three_loop_iterations_and_monotonic_latency() -> None:
    sink = MemoryListSink()
    start_dt = datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC)
    emitter = GlassboxEmitter(
        repo_id="databricks-hls-prior-auth-agent",
        access_context=_make_access_context(),
        sink=sink,
        clock=_step_clock(start_dt, step_seconds=2),
        monotonic_clock=_monotonic_sequence(
            [1.0, 1.125, 2.0, 2.25, 3.0, 3.5, 4.0, 4.1, 5.0, 5.1, 6.0, 6.1]
        ),
        probe_active_telemetry=False,
    )

    assert emitter.current_iteration("langgraph_policy_eval") == 0

    observed_iterations: list[int] = []
    for loop_idx in range(3):
        with emitter.stage(
            node_id="langgraph_policy_eval",
            stage=StageType.AGENT,
            step_name=f"policy_eval_iter_{loop_idx + 1}",
            gen_ai_operation="chat",
        ) as st:
            observed_iterations.append(st.iteration)
            st.token_usage = TokenUsage(
                prompt_tokens=100 * st.iteration,
                completion_tokens=20 * st.iteration,
                total_tokens=120 * st.iteration,
            )

    assert observed_iterations == [1, 2, 3]
    assert emitter.current_iteration("langgraph_policy_eval") == 3

    started = [ev for ev in sink.events if ev["type"] == EventType.STEP_STARTED.value]
    finished = [ev for ev in sink.events if ev["type"] == EventType.STEP_FINISHED.value]
    assert [ev["metadata"]["glassbox"]["iteration"] for ev in started] == [1, 2, 3]
    assert [ev["metadata"]["glassbox"]["iteration"] for ev in finished] == [1, 2, 3]
    assert [ev["metadata"]["glassbox"]["telemetry"]["latency_ms"] for ev in finished] == [
        125.0,
        250.0,
        500.0,
    ]
    assert [
        ev["metadata"]["glassbox"]["telemetry"]["token_usage"]["total_tokens"] for ev in finished
    ] == [120, 240, 360]

    # Explicit iteration updates high-water mark cleanly and preserves monotonicity.
    with emitter.stage(
        node_id="langgraph_policy_eval",
        stage=StageType.AGENT,
        iteration=5,
    ) as explicit_st:
        assert explicit_st.iteration == 5
    assert emitter.current_iteration("langgraph_policy_eval") == 5

    # Explicit lower iteration keeps high-water mark at 5; next auto-increment becomes 6.
    with emitter.stage(
        node_id="langgraph_policy_eval",
        stage=StageType.AGENT,
        iteration=2,
    ) as low_st:
        assert low_st.iteration == 2
    assert emitter.current_iteration("langgraph_policy_eval") == 5

    with emitter.stage(
        node_id="langgraph_policy_eval",
        stage=StageType.AGENT,
    ) as auto_next_st:
        assert auto_next_st.iteration == 6
    assert emitter.current_iteration("langgraph_policy_eval") == 6


def test_injectable_utc_clock_syncs_timestamp_and_rejects_naive_datetime() -> None:
    sink = MemoryListSink()
    fixed = datetime(2026, 12, 23, 15, 30, 45, tzinfo=UTC)
    emitter = GlassboxEmitter(
        repo_id="glassbox-test-repo",
        access_context=_make_access_context(),
        sink=sink,
        clock=lambda: fixed,
        probe_active_telemetry=False,
    )

    event_dict = emitter.emit_guardrail_evaluated(
        gate_id="g-clock",
        gate_name="Clock Check",
        verdict=GuardrailOutcome.PASS,
        rule_category=RuleCategory.DQD,
        business_message="Clock sync check.",
        technical_detail="Verified synced timestamps.",
        node_id="guard_node",
    )

    expected_ms = int(fixed.timestamp() * 1000)
    assert event_dict["timestamp"] == expected_ms
    parsed_emitted = datetime.fromisoformat(event_dict["metadata"]["glassbox"]["emitted_at"])
    assert parsed_emitted == fixed

    naive_emitter = GlassboxEmitter(
        repo_id="glassbox-test-repo",
        access_context=_make_access_context(),
        sink=MemoryListSink(),
        clock=lambda: datetime(2026, 12, 23, 15, 30, 45),
        probe_active_telemetry=False,
    )
    with pytest.raises(ValueError, match="timezone-aware"):
        naive_emitter.emit_guardrail_evaluated(
            gate_id="g-naive",
            gate_name="Naive Clock",
            verdict=GuardrailOutcome.PASS,
            rule_category=RuleCategory.DQD,
            business_message="Should fail.",
            technical_detail="Naive datetime rejected.",
            node_id="guard_node",
        )


def test_rfc6902_wire_alias_normalization_on_state_delta_and_json_state() -> None:
    sink = MemoryListSink()
    emitter = GlassboxEmitter(
        repo_id="databricks-hls-prior-auth-agent",
        access_context=_make_access_context(),
        sink=sink,
        probe_active_telemetry=False,
    )

    ops: list[JsonPatchOperation | dict[str, Any]] = [
        JsonPatchOperation.model_validate(
            {"op": Rfc6902Op.MOVE, "from_path": "/draft_status", "path": "/status"}
        ),
        {"op": "copy", "from_path": "/source_note", "path": "/archived_note"},
        JsonPatchOperation(op=Rfc6902Op.REPLACE, path="/iteration", value=2),
        JsonPatchOperation(op=Rfc6902Op.REMOVE, path="/obsolete_flag"),
    ]

    delta_ev = emitter.emit_state_delta(
        delta=ops,
        node_id="langgraph_policy_eval",
        stage=StageType.AGENT,
        iteration=2,
    )
    assert delta_ev["type"] == EventType.STATE_DELTA.value
    assert delta_ev["delta"][0] == {"op": "move", "from": "/draft_status", "path": "/status"}
    assert delta_ev["delta"][1] == {
        "op": "copy",
        "from": "/source_note",
        "path": "/archived_note",
    }
    assert "from_path" not in json.dumps(delta_ev)

    artifact = JsonStateArtifact(
        state_scope="langgraph.prior_auth_state",
        patch_rfc6902=[
            JsonPatchOperation.model_validate(
                {"op": Rfc6902Op.MOVE, "from_path": "/draft_status", "path": "/status"}
            ),
            JsonPatchOperation(op=Rfc6902Op.REPLACE, path="/iteration", value=2),
        ],
        changed_keys=["status", "iteration"],
        before_state={"draft_status": "PENDING", "iteration": 1},
    )
    art_ev = emitter.emit_artifact(
        artifact_id="art-state-move",
        role=ArtifactRole.INTERMEDIATE,
        payload=artifact,
        business_caption="Promoted draft status to final state.",
        node_id="langgraph_policy_eval",
        stage=StageType.AGENT,
        iteration=2,
    )
    serialized_art = json.dumps(art_ev)
    assert "from_path" not in serialized_art
    assert art_ev["value"]["payload"]["patch_rfc6902"][0]["from"] == "/draft_status"


def test_strict_scrub_blocks_and_non_strict_emits_single_non_recursive_warning() -> None:
    fake_pat = "dapi" + "0123456789abcdef01234567"
    fake_host_path = "/" + "Users" + "/synthetic_alice/private_trace.txt"
    fake_ssn = "123" + "-45-" + "6789"
    sensitive_text = f"Debug pat={fake_pat} file={fake_host_path} ssn={fake_ssn}"

    # 1. strict_scrub=True blocks before sink emission.
    strict_sink = MemoryListSink()
    strict_emitter = GlassboxEmitter(
        repo_id="glassbox-test-repo",
        access_context=_make_access_context(),
        sink=strict_sink,
        strict_scrub=True,
        probe_active_telemetry=False,
    )
    with pytest.raises(ScrubViolationError) as exc_info:
        strict_emitter.emit_tool_call_result(
            message_id="msg-1",
            tool_call_id="tc-1",
            content=sensitive_text,
            node_id="tool_node",
        )
    assert len(exc_info.value.findings) == 3
    assert strict_sink.events == []

    # 2. strict_scrub=False redacts + emits exactly ONE non-recursive WARN guardrail event.
    warn_sink = MemoryListSink()
    warn_emitter = GlassboxEmitter(
        repo_id="glassbox-test-repo",
        access_context=_make_access_context(),
        sink=warn_sink,
        strict_scrub=False,
        default_lineage_keys={"patient_id": "syn-p-001"},
        probe_active_telemetry=False,
    )
    emitted = warn_emitter.emit_tool_call_result(
        message_id="msg-2",
        tool_call_id="tc-2",
        content=sensitive_text,
        node_id="tool_node",
        iteration=2,
    )

    assert len(warn_sink.events) == 2
    assert emitted["content"] == warn_sink.events[0]["content"]
    assert "[REDACTED:PAT]" in emitted["content"]
    assert "[REDACTED:HOST_PATH]" in emitted["content"]
    assert "[REDACTED:PHI_SSN]" in emitted["content"]

    warn_ev = warn_sink.events[1]
    assert warn_ev["type"] == EventType.CUSTOM.value
    assert warn_ev["name"] == GlassboxEventName.GUARDRAIL_EVALUATED.value
    warn_val = warn_ev["value"]
    assert warn_val["gate_id"] == "glassbox-sdk-scrubber"
    assert warn_val["verdict"] == GuardrailOutcome.WARN.value
    assert warn_val["rule_category"] == RuleCategory.PHI_SAFETY.value
    assert warn_val["display_meta"] == {"finding_count": 3, "redacted": True}
    assert warn_ev["metadata"]["glassbox"]["node_id"] == "tool_node"
    assert warn_ev["metadata"]["glassbox"]["iteration"] == 2
    assert warn_ev["metadata"]["glassbox"]["lineage_keys"] == {"patient_id": "syn-p-001"}

    full_wire = warn_sink.to_ndjson()
    assert fake_pat not in full_wire
    assert fake_host_path not in full_wire
    assert fake_ssn not in full_wire


def test_noop_emitter_and_create_emitter_disabled_zero_io(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out_file = tmp_path / "never_created.gbx.ndjson"
    factory_called = False

    def _boom_sink_factory() -> MemoryListSink:
        nonlocal factory_called
        factory_called = True
        raise AssertionError("Sink factory must not be invoked when disabled.")

    monkeypatch.setenv("GLASSBOX_ENABLED", "false")
    emitter_from_env = create_emitter(
        repo_id="glassbox-test-repo",
        access_context=_make_access_context(),
        output_path=out_file,
    )
    assert isinstance(emitter_from_env, NoOpEmitter)
    assert isinstance(emitter_from_env, GlassboxEmitterProtocol)
    assert not out_file.exists()

    emitter_with_factory = create_emitter(
        repo_id="glassbox-test-repo",
        access_context=_make_access_context(),
        sink=_boom_sink_factory,
    )
    assert isinstance(emitter_with_factory, NoOpEmitter)
    assert not factory_called

    # Exercise all context managers and emit methods with zero I/O.
    with emitter_from_env:
        with emitter_from_env.run(thread_id="t-noop", run_id="r-noop") as run_ctx:
            assert run_ctx.run_id == "r-noop"
            with emitter_from_env.stage(node_id="n1", stage=StageType.AGENT) as st:
                assert st.iteration == 1
                assert (
                    emitter_from_env.emit_edge_traversed(
                        edge_id="e1",
                        source_node_id="origin",
                        target_node_id="n1",
                        stage=StageType.AGENT,
                    )
                    == {}
                )
                assert (
                    emitter_from_env.emit_tool_call_start(
                        tool_call_id="tc1",
                        tool_call_name="lookup",
                        node_id="n1",
                    )
                    == {}
                )
                assert (
                    emitter_from_env.emit_tool_call_args(
                        tool_call_id="tc1",
                        delta="{}",
                        node_id="n1",
                    )
                    == {}
                )
                assert emitter_from_env.emit_tool_call_end(tool_call_id="tc1", node_id="n1") == {}
                assert (
                    emitter_from_env.emit_tool_call_result(
                        message_id="m1",
                        tool_call_id="tc1",
                        content="ok",
                        node_id="n1",
                    )
                    == {}
                )
                assert emitter_from_env.emit_state_delta(delta=[], node_id="n1") == {}
                assert emitter_from_env.emit_event(CustomEvent(name="x", value={})) == {}
        emitter_from_env.flush()
    assert not out_file.exists()

    # Explicit enabled=True overrides env var.
    enabled_emitter = create_emitter(
        repo_id="glassbox-test-repo",
        access_context=_make_access_context(),
        output_path=out_file,
        enabled=True,
        probe_active_telemetry=False,
    )
    assert isinstance(enabled_emitter, GlassboxEmitter)
    enabled_emitter.close()
    assert out_file.exists()


def test_ndjson_sink_append_budget_zero_partial_write_and_composite_sink(tmp_path: Path) -> None:
    ndjson_path = tmp_path / "budget_test.gbx.ndjson"
    ev1 = {"type": "STEP_STARTED", "stepName": "s1", "timestamp": 1700000000000}
    ev2 = {"type": "STEP_FINISHED", "stepName": "s1", "timestamp": 1700000001000}
    ev_huge = {"type": "STEP_FINISHED", "stepName": "x" * 200, "timestamp": 1700000002000}

    len1 = len(encode_ndjson_line(ev1))
    len2 = len(encode_ndjson_line(ev2))

    # Write first event cleanly.
    with NdjsonSink(ndjson_path, max_bytes=len1 + len2 + 5, mode="w") as sink1:
        sink1.emit(ev1)
        assert sink1.path == ndjson_path
        assert sink1.budget_guard.bytes_written == len1

    # Append second event within budget, then attempt huge event -> zero partial write!
    with NdjsonSink(ndjson_path, max_bytes=len1 + len2 + 5, mode="a") as sink2:
        assert sink2.budget_guard.bytes_written == len1
        sink2.emit(ev2)
        assert sink2.budget_guard.bytes_written == len1 + len2
        bytes_before = ndjson_path.read_bytes()

        with pytest.raises(TraceBudgetExceededError):
            sink2.emit(ev_huge)

        assert ndjson_path.read_bytes() == bytes_before
        assert sink2.budget_guard.bytes_written == len1 + len2

    # Opening in append mode when existing file already exceeds max_bytes fails immediately.
    with pytest.raises(TraceBudgetExceededError):
        NdjsonSink(ndjson_path, max_bytes=len1, mode="a")

    # MemoryListSink budget + deep-copy isolation.
    mem_guard = BudgetGuard(max_bytes=len1 + 10)
    mem_sink = MemoryListSink(budget_guard=mem_guard)
    mutable_ev = dict(ev1)
    mem_sink.emit(mutable_ev)
    mutable_ev["stepName"] = "mutated"
    assert mem_sink.events[0]["stepName"] == "s1"
    with pytest.raises(TraceBudgetExceededError):
        mem_sink.emit(ev_huge)

    # CompositeSink fan-out + resilient close even when first child raises.
    closed_calls: list[str] = []

    class _FailingCloseSink:
        def emit(self, event_dict: dict[str, Any]) -> None:
            pass

        def flush(self) -> None:
            pass

        def close(self) -> None:
            closed_calls.append("first")
            raise RuntimeError("close failure")

    class _HealthyCloseSink:
        def emit(self, event_dict: dict[str, Any]) -> None:
            pass

        def flush(self) -> None:
            pass

        def close(self) -> None:
            closed_calls.append("second")

    composite = CompositeSink([_FailingCloseSink(), _HealthyCloseSink()])
    with pytest.raises(RuntimeError, match="close failure"):
        composite.close()
    assert closed_calls == ["first", "second"]


def test_run_context_emits_run_error_on_exception() -> None:
    sink = MemoryListSink()
    emitter = GlassboxEmitter(
        repo_id="glassbox-test-repo",
        access_context=_make_access_context(),
        sink=sink,
        probe_active_telemetry=False,
    )
    with (
        pytest.raises(RuntimeError, match="synthetic boom"),
        emitter.run(
            thread_id="t-err",
            run_id="r-err",
        ),
    ):
        raise RuntimeError("synthetic boom")

    event_types = [ev["type"] for ev in sink.events]
    assert event_types == [EventType.RUN_STARTED.value, EventType.RUN_ERROR.value]
    assert sink.events[1]["message"] == "synthetic boom"
    assert sink.events[1]["code"] == "RuntimeError"


def test_m01_emit_event_enforces_c1_metadata_and_rfc6902_hygiene() -> None:
    sink = MemoryListSink()
    fixed_dt = datetime(2026, 12, 23, 16, 0, 0, tzinfo=UTC)
    emitter = GlassboxEmitter(
        repo_id="glassbox-test-repo",
        access_context=_make_access_context(),
        sink=sink,
        clock=lambda: fixed_dt,
        probe_active_telemetry=False,
    )

    # 1. Unstamped BaseEvent (metadata=None or missing 'glassbox') fails closed.
    with pytest.raises(ValueError, match="glassbox"):
        emitter.emit_event(StepStartedEvent(step_name="unstamped"))
    with pytest.raises(ValueError, match="glassbox"):
        emitter.emit_event(StepStartedEvent(step_name="empty_meta", metadata={}))
    assert sink.events == []

    # 2. Invalid metadata['glassbox'] fails closed with ValidationError.
    with pytest.raises(ValidationError):
        emitter.emit_event(
            StepStartedEvent(
                step_name="bad_meta",
                metadata={"glassbox": {"repo_id": "only_partial"}},
            )
        )
    assert sink.events == []

    # 3. Validly stamped BaseEvent is accepted and emitted.
    valid_md = GlassboxMetadata(
        repo_id="glassbox-test-repo",
        node_id="custom_node",
        stage=StageType.AGENT,
        iteration=1,
        emitted_at=fixed_dt,
        lineage_keys={"patient_id": "syn-p-100"},
        access_context=_make_access_context(),
    )
    stamped_event = StepStartedEvent(
        step_name="valid_step",
        timestamp=int(fixed_dt.timestamp() * 1000),
        metadata={"glassbox": valid_md.model_dump(mode="json")},
    )
    emitted = emitter.emit_event(stamped_event)
    assert emitted["type"] == EventType.STEP_STARTED.value
    assert emitted["metadata"]["glassbox"]["node_id"] == "custom_node"
    assert len(sink.events) == 1

    # 4. StateDeltaEvent with raw 'from_path' is normalized to 'from' via JsonPatchOperation.
    raw_delta_event = StateDeltaEvent.model_construct(
        type=EventType.STATE_DELTA,
        timestamp=int(fixed_dt.timestamp() * 1000),
        metadata={"glassbox": valid_md.model_dump(mode="json")},
        delta=[
            {"op": "move", "from_path": "/draft_status", "path": "/status"},
            {"op": "replace", "path": "/iteration", "value": 2},
        ],
    )
    emitted_delta = emitter.emit_event(raw_delta_event)
    assert emitted_delta["type"] == EventType.STATE_DELTA.value
    assert emitted_delta["delta"][0] == {
        "op": "move",
        "from": "/draft_status",
        "path": "/status",
    }
    assert "from_path" not in json.dumps(emitted_delta)

    # 5. StateDeltaEvent with invalid RFC 6902 op fails closed before sink.
    bad_delta_event = StateDeltaEvent.model_construct(
        type=EventType.STATE_DELTA,
        timestamp=int(fixed_dt.timestamp() * 1000),
        metadata={"glassbox": valid_md.model_dump(mode="json")},
        delta=[{"op": "move", "path": "/missing_from"}],
    )
    count_before = len(sink.events)
    with pytest.raises(ValidationError):
        emitter.emit_event(bad_delta_event)
    assert len(sink.events) == count_before


def test_m02_stage_pops_stack_on_exit_metadata_error_and_preserves_user_exceptions() -> None:
    # 1. Normal stage exit where exit _build_metadata raises: error surfaces AND _stage_stack
    #    is cleanly popped so zero stale lineage leaks into subsequent events.
    sink = MemoryListSink()
    fixed_dt = datetime(2026, 12, 23, 16, 15, 0, tzinfo=UTC)
    emitter = GlassboxEmitter(
        repo_id="glassbox-test-repo",
        access_context=_make_access_context(),
        sink=sink,
        clock=lambda: fixed_dt,
        probe_active_telemetry=False,
    )

    real_build_metadata = emitter._build_metadata
    call_count = 0

    def _fail_second_metadata(*args: Any, **kwargs: Any) -> Any:
        nonlocal call_count
        call_count += 1
        if call_count == 2:
            raise RuntimeError("exit metadata build failed")
        return real_build_metadata(*args, **kwargs)

    emitter._build_metadata = _fail_second_metadata  # type: ignore[method-assign]

    with (
        pytest.raises(RuntimeError, match="exit metadata build failed"),
        emitter.stage(
            node_id="stale_risk_node",
            stage=StageType.AGENT,
            lineage_keys={"leaked_stage_key": "must_not_persist"},
        ),
    ):
        pass

    assert emitter._stage_stack == []
    emitter._build_metadata = real_build_metadata  # type: ignore[method-assign]
    subsequent = emitter.emit_guardrail_evaluated(
        gate_id="g-after-stage",
        gate_name="Post-Stage Hygiene",
        verdict=GuardrailOutcome.PASS,
        rule_category=RuleCategory.DQD,
        business_message="Subsequent event must carry zero stale stage lineage.",
        technical_detail="Verified empty _stage_stack.",
        node_id="post_node",
    )
    assert "leaked_stage_key" not in subsequent["metadata"]["glassbox"]["lineage_keys"]

    # 2. User exception inside stage() is NEVER masked when exit _build_metadata raises.
    class _UserStageError(RuntimeError):
        pass

    stage_call_count = 0

    def _fail_stage_exit_meta(*args: Any, **kwargs: Any) -> Any:
        nonlocal stage_call_count
        stage_call_count += 1
        if stage_call_count == 2:
            raise RuntimeError("secondary stage exit metadata error")
        return real_build_metadata(*args, **kwargs)

    emitter._build_metadata = _fail_stage_exit_meta  # type: ignore[method-assign]
    with (
        pytest.raises(_UserStageError, match="original stage failure"),
        emitter.stage(
            node_id="user_exc_stage",
            stage=StageType.AGENT,
            lineage_keys={"stage_exc_key": "must_not_persist"},
        ),
    ):
        raise _UserStageError("original stage failure")

    assert emitter._stage_stack == []

    # 3. User exception inside run() is NEVER masked when error-exit _build_metadata raises.
    class _UserRunError(RuntimeError):
        pass

    run_call_count = 0

    def _fail_run_exit_meta(*args: Any, **kwargs: Any) -> Any:
        nonlocal run_call_count
        run_call_count += 1
        if run_call_count == 2:
            raise RuntimeError("secondary run exit metadata error")
        return real_build_metadata(*args, **kwargs)

    emitter._build_metadata = _fail_run_exit_meta  # type: ignore[method-assign]
    with (
        pytest.raises(_UserRunError, match="original run failure"),
        emitter.run(
            thread_id="t-run-preserve",
            run_id="r-run-preserve",
            lineage_keys={"run_exc_key": "must_not_persist"},
        ),
    ):
        raise _UserRunError("original run failure")

    assert emitter._run_stack == []
    emitter._build_metadata = real_build_metadata  # type: ignore[method-assign]
    post_run = emitter.emit_guardrail_evaluated(
        gate_id="g-after-run",
        gate_name="Post-Run Hygiene",
        verdict=GuardrailOutcome.PASS,
        rule_category=RuleCategory.DQD,
        business_message="Subsequent event must carry zero stale run lineage.",
        technical_detail="Verified empty _run_stack.",
        node_id="post_run_node",
    )
    assert "run_exc_key" not in post_run["metadata"]["glassbox"]["lineage_keys"]


def test_otel_inactive_and_active_spans_mlflow_and_banned_ports(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import src.sdk.telemetry as telemetry_mod

    # 1. Inactive OTel span (is_valid=False, trace_id=0, span_id=0) -> None, None, no phoenix_url.
    inactive_ctx = types.SimpleNamespace(is_valid=False, trace_id=0, span_id=0)
    inactive_span = types.SimpleNamespace(get_span_context=lambda: inactive_ctx)
    inactive_otel_mod = types.SimpleNamespace(get_current_span=lambda: inactive_span)

    def _import_inactive(name: str) -> Any:
        if name == "opentelemetry.trace":
            return inactive_otel_mod
        raise ModuleNotFoundError(name)

    monkeypatch.setattr(telemetry_mod.importlib, "import_module", _import_inactive)
    inactive_ptrs = resolve_telemetry_pointers(probe_active_contexts=True)
    assert inactive_ptrs.otel_trace_id is None
    assert inactive_ptrs.otel_span_id is None
    assert inactive_ptrs.mlflow_trace_id is None
    assert inactive_ptrs.deep_links.phoenix_url is None
    assert inactive_ptrs.deep_links.mlflow_url is None

    # Even if a broken span claims is_valid=True with zero IDs, zero IDs are rejected.
    zero_id_ctx = types.SimpleNamespace(is_valid=True, trace_id=0, span_id=0)
    zero_id_span = types.SimpleNamespace(get_span_context=lambda: zero_id_ctx)
    zero_otel_mod = types.SimpleNamespace(get_current_span=lambda: zero_id_span)
    monkeypatch.setattr(
        telemetry_mod.importlib,
        "import_module",
        lambda name: (
            zero_otel_mod
            if name == "opentelemetry.trace"
            else (_ for _ in ()).throw(ModuleNotFoundError(name))
        ),
    )
    zero_ptrs = resolve_telemetry_pointers(probe_active_contexts=True)
    assert zero_ptrs.otel_trace_id is None
    assert zero_ptrs.otel_span_id is None
    assert zero_ptrs.deep_links.phoenix_url is None

    # 2. Active valid OTel span + active MLflow trace -> formatted hex IDs + valid deep links.
    trace_int = 0x4BF92F3577B34DA6A3CE929D0E0E4736
    span_int = 0x00F067AA0BA902B7
    active_ctx = types.SimpleNamespace(is_valid=True, trace_id=trace_int, span_id=span_int)
    active_span = types.SimpleNamespace(get_span_context=lambda: active_ctx)
    active_otel_mod = types.SimpleNamespace(get_current_span=lambda: active_span)
    active_mlflow_mod = types.SimpleNamespace(get_active_trace_id=lambda: "tr-mlflow-active-99")

    def _import_active(name: str) -> Any:
        if name == "opentelemetry.trace":
            return active_otel_mod
        if name == "mlflow":
            return active_mlflow_mod
        raise ModuleNotFoundError(name)

    monkeypatch.setattr(telemetry_mod.importlib, "import_module", _import_active)
    active_ptrs = resolve_telemetry_pointers(
        experiment_id="7",
        phoenix_project="glassbox",
        probe_active_contexts=True,
    )
    assert active_ptrs.otel_trace_id == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert active_ptrs.otel_span_id == "00f067aa0ba902b7"
    assert active_ptrs.mlflow_trace_id == "tr-mlflow-active-99"
    assert (
        active_ptrs.deep_links.phoenix_url
        == "http://127.0.0.1:6007/projects/glassbox/traces/4bf92f3577b34da6a3ce929d0e0e4736"
    )
    assert (
        active_ptrs.deep_links.mlflow_url
        == "http://127.0.0.1:5050/#/experiments/7/traces/tr-mlflow-active-99"
    )

    # 3. Banned legacy ports rejected on build_deep_links (both via env and forged config).
    monkeypatch.setenv("GLASSBOX_MLFLOW_URI", "http://127.0.0.1:5000")
    with pytest.raises(ValidationError, match="banned legacy port"):
        build_deep_links(mlflow_trace_id="tr-001")
    monkeypatch.delenv("GLASSBOX_MLFLOW_URI")

    forged_phoenix_cfg = GlassboxRuntimeConfig.model_construct(
        host="127.0.0.1",
        port=8130,
        mlflow_uri="http://127.0.0.1:5050",
        phoenix_uri="http://127.0.0.1:6006",
        max_bundle_bytes=2_097_152,
        max_sample_rows=25,
    )
    with pytest.raises(ValidationError, match="banned legacy port"):
        build_deep_links(
            otel_trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
            config=forged_phoenix_cfg,
        )


def test_end_to_end_prior_auth_cyclic_golden_flow_round_trip(tmp_path: Path) -> None:
    out_path = tmp_path / "prior_auth_sdk_e2e.gbx.ndjson"
    mem_sink = MemoryListSink()
    start_dt = datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC)

    pcp_text = (
        "Synthetic PCP Referral (syn-p-00412): Patient completed 6 weeks of physical therapy."
    )
    pt_text = "Synthetic PT Log (syn-p-00412): Attended 4 sessions across 21 elapsed calendar days."

    with NdjsonSink(out_path) as file_sink:
        composite = CompositeSink([file_sink, mem_sink])
        emitter = GlassboxEmitter(
            repo_id="databricks-hls-prior-auth-agent",
            access_context=_make_access_context(),
            sink=composite,
            default_lineage_keys={"patient_id": "syn-p-00412", "request_id": "pa-req-00412"},
            clock=_step_clock(start_dt, step_seconds=3),
            monotonic_clock=_monotonic_sequence([1.0, 1.1, 2.0, 2.2, 3.0, 3.3]),
            probe_active_telemetry=False,
        )

        with emitter.run(
            thread_id="thread-pa-e2e",
            run_id="run-pa-e2e-01",
            node_id="origin_synthea",
            stage=StageType.ORIGIN,
            finish_node_id="serving_sink",
            finish_stage=StageType.SERVING,
            result={"disposition": "ESCALATE_HUMAN"},
        ):
            emitter.declare_topology(
                _sample_topology(
                    PipelineMode.HYBRID,
                    origin_id="origin_synthea",
                    worker_id="langgraph_policy_eval",
                ),
                node_id="origin_synthea",
            )

            Stage0ManifestBuilder().with_attestation(
                is_synthetic=True,
                verified_by="glassbox_sdk_e2e_v1",
                badge_label="100% SYNTHETIC — ZERO PHI",
            ).with_generator(
                tool="Synthea",
                version="3.3.0",
                seed=202612,
                parameters={"cohort_size": 500},
            ).add_prep_step(
                step_id="prep-01",
                name="FHIR Export",
                description="Export synthetic prior-auth records.",
                record_count_out=500,
            ).add_quality_gate(
                gate_id="dqd-01",
                gate_name="Kahn DQD Integrity",
                passed=True,
                checked_records=500,
            ).add_entity_snapshot(
                table_name="bronze_prior_auth_requests",
                primary_key="request_id",
                lineage_key_field="patient_id",
                columns=[
                    TableColumnSchema(name="request_id", value_type=ColumnValueType.STRING),
                    TableColumnSchema(name="patient_id", value_type=ColumnValueType.STRING),
                    TableColumnSchema(
                        name="estimated_cost_usd",
                        value_type=ColumnValueType.DECIMAL_STR,
                    ),
                ],
                rows=[
                    {
                        "request_id": "pa-req-00412",
                        "patient_id": "syn-p-00412",
                        "estimated_cost_usd": "1450.00",
                    }
                ],
                lineage_keys={"patient_id": "syn-p-00412"},
            ).add_policy_corpus_refs(["CMS-LCD-L33721"]).emit(
                emitter,
                artifact_id="art-pa-origin-001",
                node_id="origin_synthea",
                business_caption="Verified 100% synthetic Synthea Stage 0 intake.",
            )

            emitter.emit_tool_call_start(
                tool_call_id="tc-mcp-1",
                tool_call_name="fastmcp.cms_policy_lookup",
                node_id="langgraph_policy_eval",
            )
            emitter.emit_tool_call_args(
                tool_call_id="tc-mcp-1",
                delta='{"policy_id":"CMS-LCD-L33721"}',
                node_id="langgraph_policy_eval",
            )
            emitter.emit_tool_call_end(
                tool_call_id="tc-mcp-1",
                node_id="langgraph_policy_eval",
            )
            emitter.emit_tool_call_result(
                message_id="msg-mcp-1",
                tool_call_id="tc-mcp-1",
                content='{"required_days":42}',
                node_id="langgraph_policy_eval",
                latency_ms=25.0,
            )

            # 3-loop cyclic policy evaluation.
            for attempt in range(3):
                with emitter.stage(
                    node_id="langgraph_policy_eval",
                    stage=StageType.AGENT,
                    step_name=f"policy_eval_iter_{attempt + 1}",
                    gen_ai_operation="chat",
                ) as st:
                    if st.iteration > 1:
                        emitter.emit_edge_traversed(
                            edge_id="e-worker-retry",
                            source_node_id="langgraph_policy_eval",
                            target_node_id="langgraph_policy_eval",
                            stage=StageType.AGENT,
                            iteration=st.iteration,
                            condition_label="contradiction_reverify",
                            latency_ms=15.0,
                        )
                    st.token_usage = TokenUsage(
                        prompt_tokens=300,
                        completion_tokens=80,
                        total_tokens=380,
                    )

            pcp_excerpt = "Patient completed 6 weeks of physical therapy."
            pt_excerpt = "Attended 4 sessions across 21 elapsed calendar days."
            provenance = TextProvenanceArtifact(
                source_docs=[
                    SourceDocument(
                        doc_id="doc-pcp",
                        author_role="PCP",
                        title="Synthetic PCP Note",
                        text_sha256=hashlib.sha256(pcp_text.encode("utf-8")).hexdigest(),
                        phi_scrub_version="phi-scrub-v2.1",
                        text=pcp_text,
                    ),
                    SourceDocument(
                        doc_id="doc-pt",
                        author_role="Physical Therapist",
                        title="Synthetic PT Log",
                        text_sha256=hashlib.sha256(pt_text.encode("utf-8")).hexdigest(),
                        phi_scrub_version="phi-scrub-v2.1",
                        text=pt_text,
                    ),
                ],
                findings=[
                    ProvenanceFinding(
                        finding_id="f-pcp",
                        claim="PCP asserts 6 weeks of PT.",
                        polarity=FindingPolarity.SUPPORTS,
                        citations=[
                            TextCitation(
                                doc_id="doc-pcp",
                                char_start=pcp_text.index(pcp_excerpt),
                                char_end=pcp_text.index(pcp_excerpt) + len(pcp_excerpt),
                                excerpt=pcp_excerpt,
                            )
                        ],
                    ),
                    ProvenanceFinding(
                        finding_id="f-pt",
                        claim="PT log documents only 21 elapsed days.",
                        polarity=FindingPolarity.CONTRADICTS,
                        citations=[
                            TextCitation(
                                doc_id="doc-pt",
                                char_start=pt_text.index(pt_excerpt),
                                char_end=pt_text.index(pt_excerpt) + len(pt_excerpt),
                                excerpt=pt_excerpt,
                            )
                        ],
                    ),
                ],
                grounding_verified=True,
                deterministic_rule_eval=DeterministicRuleEval(
                    rule_id="rule-zero-math",
                    rule_name="CMS 42-day therapy check",
                    expression_label="elapsed_days >= 42",
                    inputs={"elapsed_days": 21, "required_days": 42},
                    computed_value=21,
                    threshold=42,
                    passed=False,
                ),
            )
            emitter.emit_artifact(
                artifact_id="art-pa-text-002",
                role=ArtifactRole.INTERMEDIATE,
                payload=provenance,
                business_caption="Grounded PCP vs PT contradiction (21d vs 42d).",
                node_id="langgraph_policy_eval",
                stage=StageType.AGENT,
            )

            patch_ops = [
                JsonPatchOperation.model_validate(
                    {"op": Rfc6902Op.MOVE, "from_path": "/draft_disp", "path": "/disposition"}
                ),
                JsonPatchOperation(op=Rfc6902Op.REPLACE, path="/iteration", value=3),
            ]
            emitter.emit_state_delta(
                delta=patch_ops,
                node_id="langgraph_policy_eval",
                stage=StageType.AGENT,
            )
            emitter.emit_artifact(
                artifact_id="art-pa-state-003",
                role=ArtifactRole.INTERMEDIATE,
                payload=JsonStateArtifact(
                    state_scope="langgraph.prior_auth_state",
                    patch_rfc6902=patch_ops,
                    changed_keys=["disposition", "iteration"],
                    before_state={"draft_disp": "ESCALATE_HUMAN", "iteration": 2},
                ),
                business_caption="State delta routed request to clinician review.",
                node_id="langgraph_policy_eval",
                stage=StageType.AGENT,
            )

            emitter.emit_guardrail_evaluated(
                gate_id="gate-no-auto-deny",
                gate_name="No-Autonomous-Denial Guardrail",
                verdict=GuardrailOutcome.ESCALATE,
                rule_category=RuleCategory.CLINICAL_POLICY,
                business_message="Blocked autonomous denial; routed to human clinician.",
                technical_detail="21d < 42d with PCP/PT conflict.",
                node_id="langgraph_policy_eval",
                stage=StageType.GUARDRAIL,
                evidence_refs=["art-pa-text-002"],
            )

            hitl = HitlDecisionArtifact(
                gate_title="Clinician Review Required",
                subject_id="pa-req-00412",
                disposition=HitlDisposition.ESCALATE_HUMAN,
                autonomous_denial_blocked=True,
                reason_code="PT_DURATION_CONFLICT",
                rationale_summary="PT log shows 21 elapsed days vs 42-day CMS threshold.",
                evidence_refs=["art-pa-text-002"],
                available_actions=[
                    HitlAction.REQUEST_MORE_INFO,
                    HitlAction.ESCALATE_CLINICAL_DIRECTOR,
                    HitlAction.HUMAN_DENY_WITH_RATIONALE,
                ],
            )
            emitter.emit_artifact(
                artifact_id="art-pa-hitl-004",
                role=ArtifactRole.OUTPUT,
                payload=hitl,
                business_caption="Amber HITL review gate created.",
                node_id="serving_sink",
                stage=StageType.HITL,
            )

    receipt = TraceValidator().validate_ndjson(out_path)
    assert receipt.passed is True
    assert receipt.within_2mb_budget is True
    assert receipt.is_synthetic_verified is True
    assert receipt.zero_secret_violations is True
    assert receipt.zero_host_path_leaks is True
    assert set(receipt.artifact_types_present) == {
        ArtifactType.SOURCE_MANIFEST,
        ArtifactType.TEXT_PROVENANCE,
        ArtifactType.JSON_STATE,
        ArtifactType.HITL_DECISION,
    }

    sse_frames = mem_sink.to_sse_frames()
    assert len(sse_frames) == receipt.event_count
    assert all(frame.startswith("data: ") and frame.endswith("\n\n") for frame in sse_frames)


def test_end_to_end_lakehouse_batch_golden_flow_round_trip(tmp_path: Path) -> None:
    out_path = tmp_path / "lakehouse_sdk_e2e.gbx.ndjson"
    mem_sink = MemoryListSink()
    start_dt = datetime(2026, 12, 23, 12, 10, 0, tzinfo=UTC)

    raw_rows = [
        {
            "cohort_id": f"omop-std-{idx:02d}",
            "patient_count": 100 + idx,
            "total_allowed_usd": Decimal("1000.00") + Decimal(idx),
        }
        for idx in range(30)
    ]
    raw_rows.append(
        {
            "cohort_id": "omop-rare-99",
            "patient_count": 4,
            "total_allowed_usd": Decimal("18420.00"),
        }
    )

    with NdjsonSink(out_path) as file_sink:
        composite = CompositeSink([file_sink, mem_sink])
        emitter = GlassboxEmitter(
            repo_id="lakehouse-pyspark-migration-kit",
            access_context=AccessContext(
                auth_mode=AuthMode.OBO_RLS,
                principal_label="lakehouse_analyst_obo",
                allowed_scopes=["uc:catalog.omop_gold.read"],
                masked_columns=["small_cell_patient_count"],
                has_token_present=True,
                fail_closed_enforced=True,
            ),
            sink=composite,
            default_lineage_keys={"cohort_id": "omop-rare-99", "migration_job": "omop_rollup_v2"},
            clock=_step_clock(start_dt, step_seconds=4),
            probe_active_telemetry=False,
        )

        with emitter.run(
            thread_id="thread-lh-e2e",
            run_id="run-lh-e2e-01",
            node_id="origin_zipfian",
            stage=StageType.ORIGIN,
            finish_node_id="serving_sink",
            finish_stage=StageType.SERVING,
            result={"parity_delta_usd": "0.00", "speedup": "1.72x"},
        ):
            emitter.declare_topology(
                _sample_topology(
                    PipelineMode.ETL,
                    origin_id="origin_zipfian",
                    worker_id="duckdb_pyspark_parity",
                ),
                node_id="origin_zipfian",
            )

            Stage0ManifestBuilder().with_attestation(
                is_synthetic=True,
                verified_by="glassbox_sdk_e2e_v1",
                badge_label="100% SYNTHETIC ZIPFIAN — ZERO PHI",
            ).with_generator(
                tool="ZipfianSyntheticGenerator",
                version="1.4.0",
                seed=202701,
                parameters={"alpha": 1.35, "row_count": 1_200_000},
            ).add_quality_gate(
                gate_id="lh-dqd-01",
                gate_name="Zipfian Seed & Decimal Audit",
                passed=True,
                checked_records=1_200_000,
            ).add_entity_snapshot(
                table_name="bronze_zipf_omop_claims",
                primary_key="cohort_id",
                lineage_key_field="cohort_id",
                columns=[
                    TableColumnSchema(name="cohort_id", value_type=ColumnValueType.STRING),
                    TableColumnSchema(name="patient_count", value_type=ColumnValueType.INTEGER),
                    TableColumnSchema(
                        name="total_allowed_usd",
                        value_type=ColumnValueType.DECIMAL_STR,
                    ),
                ],
                rows=[
                    {
                        "cohort_id": row["cohort_id"],
                        "patient_count": row["patient_count"],
                        "total_allowed_usd": f"{row['total_allowed_usd']:.2f}",
                    }
                    for row in raw_rows
                ],
                total_rows=1_200_000,
                lineage_keys={"cohort_id": "omop-rare-99"},
            ).emit(
                emitter,
                artifact_id="art-lh-origin-001",
                node_id="origin_zipfian",
                business_caption="Generated 1.2M synthetic Zipfian OMOP claims.",
            )

            table_delta = build_table_delta_artifact(
                table_name="gold_omop_claims_rollup",
                before_label="DuckDB Reference Engine",
                after_label="PySpark Migrated Candidate",
                columns=[
                    TableColumnSchema(name="cohort_id", value_type=ColumnValueType.STRING),
                    TableColumnSchema(name="patient_count", value_type=ColumnValueType.INTEGER),
                    TableColumnSchema(
                        name="total_allowed_usd",
                        value_type=ColumnValueType.DECIMAL_STR,
                    ),
                ],
                before_rows=raw_rows,
                after_rows=list(reversed(raw_rows)),
                decimal_columns=("total_allowed_usd",),
                count_columns=("patient_count",),
                sort_keys=("cohort_id",),
                lineage_keys={"cohort_id": "omop-rare-99"},
                lineage_key_field="cohort_id",
                diff_highlights=[
                    DiffHighlight(
                        column="total_allowed_usd",
                        metric_label="Aggregate Parity Delta",
                        before_value="48855.00",
                        after_value="48855.00",
                        delta_value="0.00",
                        is_parity_pass=True,
                    )
                ],
            )
            emitter.emit_artifact(
                artifact_id="art-lh-table-002",
                role=ArtifactRole.INTERMEDIATE,
                payload=table_delta,
                business_caption="Verified $0.00 decimal parity and <10 small-cell suppression.",
                node_id="duckdb_pyspark_parity",
                stage=StageType.SILVER,
            )

            code_gate = build_spark_plan_code_gate(
                plan_text=(
                    "== Physical Plan ==\n"
                    "AdaptiveSparkPlan\n"
                    "+- SortMergeJoin [cohort_id], Inner (isSkew=true)\n"
                ),
                ast_checks=[
                    AstCheckResult(
                        check_id="spark-01",
                        rule_name="aqe_skew_join_enabled",
                        passed=True,
                        severity=CheckSeverity.INFO,
                        message="AQE skew join split confirmed.",
                    )
                ],
                operator_highlights=[
                    OperatorHighlight(
                        line_start=3,
                        line_end=3,
                        operator="SortMergeJoin (isSkew=true)",
                        note="Splits hot Zipfian cohort partition.",
                    )
                ],
                execution_summary=ExecutionSummary(
                    status=ExecutionStatus.PASSED,
                    engine="Spark 4.0 Photon / AQE",
                    summary="Plan verified with zero BroadcastNestedLoopJoin.",
                    duration_ms=18.5,
                    rows_affected=1_200_000,
                ),
            )
            emitter.emit_artifact(
                artifact_id="art-lh-explain-003",
                role=ArtifactRole.INTERMEDIATE,
                payload=code_gate,
                business_caption="Spark EXPLAIN FORMATTED confirmed AQE skew join split.",
                node_id="duckdb_pyspark_parity",
                stage=StageType.GOLD,
            )

            metric_cmp = build_metric_compare_artifact(
                comparison_title="Zipfian Skew Join Runtime",
                unit="seconds",
                baseline_label="Unoptimized Spark",
                baseline_value=Decimal("48.16"),
                current_label="AQE Skew + Delta Skipping",
                current_value=Decimal("28.00"),
                delta_badge="1.72x speedup | 71.4% files skipped",
                chart_hint=ChartHint.BAR_PAIR,
                value_type=MetricValueType.DECIMAL_STR,
                engine_telemetry=EngineTelemetry(
                    shuffle_read_bytes=184_549_376,
                    disk_spill_bytes=0,
                    delta_files_scanned=20,
                    delta_files_skipped=50,
                    delta_commit_version=42,
                    output_checksum_match=True,
                ),
            )
            emitter.emit_artifact(
                artifact_id="art-lh-metric-004",
                role=ArtifactRole.OUTPUT,
                payload=metric_cmp,
                business_caption="1.72x speedup with zero disk spill.",
                node_id="serving_sink",
                stage=StageType.GOLD,
            )

            emitter.emit_guardrail_evaluated(
                gate_id="gate-obo-rls",
                gate_name="Unity Catalog OBO RLS Gate",
                verdict=GuardrailOutcome.PASS,
                rule_category=RuleCategory.RLS_POLICY,
                business_message="OBO RLS verified with zero raw token emission.",
                technical_detail="has_token_present=True, fail_closed_enforced=True.",
                node_id="serving_sink",
                stage=StageType.GUARDRAIL,
                evidence_refs=["art-lh-table-002"],
            )

    receipt = TraceValidator().validate_ndjson(out_path)
    assert receipt.passed is True
    assert receipt.within_2mb_budget is True
    assert receipt.is_synthetic_verified is True
    assert receipt.zero_secret_violations is True
    assert receipt.zero_host_path_leaks is True
    assert set(receipt.artifact_types_present) == {
        ArtifactType.SOURCE_MANIFEST,
        ArtifactType.TABLE_DELTA,
        ArtifactType.CODE_GATE,
        ArtifactType.METRIC_COMPARE,
    }

    sse_frames = mem_sink.to_sse_frames()
    assert len(sse_frames) == receipt.event_count
    assert all(frame.startswith("data: ") and frame.endswith("\n\n") for frame in sse_frames)
