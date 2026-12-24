"""Comprehensive tests for M3 LiveRunHub, HubEventSink, HITL pause/resume, and create_live_app."""

from __future__ import annotations

import asyncio
import json
import socket
from collections.abc import AsyncIterator, Mapping
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import RedirectResponse, StreamingResponse
from fastapi.testclient import TestClient

from src.contracts.artifacts import (
    BaseGeneratorSpec,
    HitlAction,
    HitlDecisionArtifact,
    HitlDisposition,
    HitlResolution,
    SourceManifestArtifact,
    ZeroPhiAttestation,
)
from src.contracts.protocols import EventSinkProtocol
from src.contracts.schemas import (
    SCHEMA_VERSION,
    ArtifactRole,
    GlassboxEventName,
    GlassboxRuntimeConfig,
    GuardrailOutcome,
    NodeKind,
    PipelineMode,
    RuleCategory,
    StageType,
    TopologyEdge,
    TopologyNode,
    TopologySpec,
)
from src.sdk.emitter import GlassboxEmitterProtocol
from src.sdk.validator import TraceValidator
from src.server import (
    HitlConflictError,
    HitlValidationError,
    HubEventSink,
    LiveRunHub,
    LiveRunStatus,
    RunNotFoundError,
    create_live_app,
    normalize_hitl_action,
    resolve_confined_record_path,
    validate_attach_url,
)

# ---------------------------------------------------------------------------
# Dynamic synthetic leak helpers (zero literal secrets or macOS home paths)
# ---------------------------------------------------------------------------


def _dyn_pat() -> str:
    return "dapi" + "0123456789abcdef01234567"


def _dyn_ssn() -> str:
    return "123" + "-" + "45" + "-" + "6789"


def _dyn_macos_path() -> str:
    return "/" + "Users" + "/demo_clinician/private/export.txt"


def _dyn_basic_auth_loopback() -> str:
    return "http://" + "svc:" + "s3cr3tPass" + "@127.0.0.1:8135/events"


# ---------------------------------------------------------------------------
# Shared test builders & fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def stub_dist_dir(tmp_path: Path) -> Path:
    """Create a minimal built frontend dist stub independent of frontend/dist."""
    dist = tmp_path / "stub_dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text(
        '<!doctype html><html><body><div id="root">glassbox-live-stub</div>'
        '<script type="module" src="./assets/app.js"></script></body></html>\n',
        encoding="utf-8",
    )
    (assets / "app.js").write_text("console.log('glassbox-live-stub');\n", encoding="utf-8")
    return dist


def _sample_topology() -> TopologySpec:
    return TopologySpec(
        topology_id="topo-live-m3-test",
        pipeline_mode=PipelineMode.HYBRID,
        declares_synthetic_origin=True,
        nodes=[
            TopologyNode(
                node_id="origin",
                label="Synthetic Origin",
                kind=NodeKind.SOURCE,
                stage=StageType.ORIGIN,
            ),
            TopologyNode(
                node_id="hitl_gate",
                label="Clinician HITL Gate",
                kind=NodeKind.HITL,
                stage=StageType.HITL,
            ),
            TopologyNode(
                node_id="serving",
                label="Final Disposition",
                kind=NodeKind.SINK,
                stage=StageType.SERVING,
            ),
        ],
        edges=[
            TopologyEdge(edge_id="e1", source="origin", target="hitl_gate"),
            TopologyEdge(edge_id="e2", source="hitl_gate", target="serving"),
        ],
    )


def _sample_manifest() -> SourceManifestArtifact:
    return SourceManifestArtifact(
        zero_phi_attestation=ZeroPhiAttestation(
            is_synthetic=True,
            verified_by="m3-test-suite",
            badge_label="100% SYNTHETIC — ZERO PHI",
        ),
        base_generator=BaseGeneratorSpec(
            tool="synthetic-m3-harness",
            version="1.0.0",
            seed=42,
        ),
    )


def _sample_hitl_artifact(
    *,
    available_actions: list[HitlAction] | None = None,
) -> HitlDecisionArtifact:
    return HitlDecisionArtifact(
        gate_title="Prior Auth Clinical Escalation Gate",
        subject_id="syn-pa-00412",
        disposition=HitlDisposition.DENY_CANDIDATE,
        autonomous_denial_blocked=True,
        reason_code="STEP_THERAPY_GAP",
        rationale_summary="Autonomous denial blocked pending human clinician determination.",
        evidence_refs=["doc-note-1", "rule-step-therapy"],
        available_actions=(
            available_actions
            if available_actions is not None
            else [
                HitlAction.APPROVE,
                HitlAction.REQUEST_MORE_INFO,
                HitlAction.ESCALATE_CLINICAL_DIRECTOR,
                HitlAction.HUMAN_DENY_WITH_RATIONALE,
            ]
        ),
        resolution=None,
    )


def _read_fixture_lines(path: Path) -> list[str]:
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _parse_sse_frame(frame: str) -> tuple[int, dict[str, Any]]:
    seq_id: int | None = None
    data_lines: list[str] = []
    for line in frame.splitlines():
        if line.startswith("id:"):
            seq_id = int(line[3:].strip())
        elif line.startswith("data:"):
            val = line[5:]
            if val.startswith(" "):
                val = val[1:]
            data_lines.append(val)
    assert seq_id is not None, f"Missing id: in SSE frame: {frame!r}"
    assert data_lines, f"Missing data: in SSE frame: {frame!r}"
    return seq_id, json.loads("\n".join(data_lines))


def _make_simple_runner(
    *,
    step_count: int = 3,
    pause_for_hitl: bool = False,
    available_actions: list[HitlAction] | None = None,
    hitl_artifact_id: str = "art-hitl-001",
    delay_between_steps_s: float = 0.0,
):
    async def _runner(
        emitter: GlassboxEmitterProtocol,
        hitl_responder: Any,
        run_id: str,
        thread_id: str,
        params: Mapping[str, Any],
    ) -> None:
        case_id = str(params.get("case_id", "syn-pa-00412"))
        with emitter.run(
            thread_id=thread_id,
            run_id=run_id,
            lineage_keys={"patient_id": "syn-p-00412", "case_id": case_id},
        ):
            emitter.declare_topology(_sample_topology())
            emitter.emit_origin_manifest(
                artifact_id="art-origin-001",
                manifest=_sample_manifest(),
            )
            for idx in range(1, step_count + 1):
                if delay_between_steps_s > 0:
                    await asyncio.sleep(delay_between_steps_s)
                with emitter.stage(node_id="origin", stage=StageType.ORIGIN):
                    emitter.emit_edge_traversed(
                        edge_id="e1",
                        source_node_id="origin",
                        target_node_id="hitl_gate",
                        stage=StageType.HITL,
                        condition_label=f"step-{idx}",
                    )
            if pause_for_hitl:
                unresolved = _sample_hitl_artifact(available_actions=available_actions)
                emitter.emit_artifact(
                    artifact_id=hitl_artifact_id,
                    role=ArtifactRole.INTERMEDIATE,
                    payload=unresolved,
                    business_caption="Awaiting human clinician review.",
                    node_id="hitl_gate",
                    stage=StageType.HITL,
                )
                resolution: HitlResolution = await hitl_responder(unresolved, hitl_artifact_id)
                resolved_artifact = unresolved.model_copy(update={"resolution": resolution})
                emitter.emit_artifact(
                    artifact_id=f"{hitl_artifact_id}-resolved",
                    role=ArtifactRole.OUTPUT,
                    payload=resolved_artifact,
                    business_caption="Clinician determination recorded.",
                    node_id="hitl_gate",
                    stage=StageType.HITL,
                )

    return _runner


async def _wait_for_status(
    hub: LiveRunHub,
    run_id: str,
    target: LiveRunStatus,
    *,
    timeout_s: float = 3.0,
) -> None:
    deadline = asyncio.get_running_loop().time() + timeout_s
    while asyncio.get_running_loop().time() < deadline:
        if hub.get_run(run_id).status == target:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(
        f"Timed out waiting for run {run_id!r} to reach {target.value} "
        f"(current={hub.get_run(run_id).status.value})."
    )


# ---------------------------------------------------------------------------
# 1. normalize_hitl_action
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("approve", HitlAction.APPROVE),
        ("APPROVE", HitlAction.APPROVE),
        ("  ApPrOvE  ", HitlAction.APPROVE),
        ("request_info", HitlAction.REQUEST_MORE_INFO),
        ("REQUEST_MORE_INFO", HitlAction.REQUEST_MORE_INFO),
        ("escalate", HitlAction.ESCALATE_CLINICAL_DIRECTOR),
        ("ESCALATE_CLINICAL_DIRECTOR", HitlAction.ESCALATE_CLINICAL_DIRECTOR),
        ("human_deny", HitlAction.HUMAN_DENY_WITH_RATIONALE),
        ("HUMAN_DENY_WITH_RATIONALE", HitlAction.HUMAN_DENY_WITH_RATIONALE),
    ],
)
def test_normalize_hitl_action_aliases_and_canonical(raw: str, expected: HitlAction) -> None:
    assert normalize_hitl_action(raw) is expected


def test_normalize_hitl_action_rejects_unknown_without_echoing_secrets() -> None:
    with pytest.raises(ValueError, match="Unknown HITL action"):
        normalize_hitl_action("autonomous_deny")

    secret = _dyn_pat()
    with pytest.raises(ValueError) as exc_info:
        normalize_hitl_action(secret)
    assert secret not in str(exc_info.value)
    assert "[REDACTED:PAT]" in str(exc_info.value)


# ---------------------------------------------------------------------------
# 2. validate_attach_url (SSRF, DNS rebinding, banned ports, self-attach)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "valid_url",
    [
        "http://127.0.0.1:8131/events",
        "http://localhost:9001/ag-ui/sse",
        "http://[::1]:8132/stream",
        "https://127.0.0.1:8443/events",
        "http://127.0.0.1/events",
        "https://localhost/events",
    ],
)
def test_validate_attach_url_accepts_safe_loopback(valid_url: str) -> None:
    assert validate_attach_url(valid_url, bound_host="127.0.0.1", bound_port=8130) == valid_url


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "http://127.0.0.1:8131/events\x00tail",
        "http://127.0.0.1:8131/events?a=1 b=2",
        "file:///etc/passwd",
        "ftp://127.0.0.1:8131/events",
        "ws://127.0.0.1:8131/events",
        "http://example.com:8131/events",
        "http://169.254.169.254/latest/meta-data",
        "http://0.0.0.0:8131/events",
        "http://127.0.0.2:8131/events",
        "http://user@127.0.0.1:8131/events",
        "http://127.0.0.1:5000/events",
        "http://127.0.0.1:5432/events",
        "http://127.0.0.1:6006/events",
        "http://127.0.0.1:18080/events",
        "http://127.0.0.1:8080/events",
        "http://127.0.0.1:0/events",
        "http://127.0.0.1:99999/events",
    ],
)
def test_validate_attach_url_rejects_ssrf_schemes_creds_and_banned_ports(bad_url: str) -> None:
    with pytest.raises(ValueError):
        validate_attach_url(bad_url, bound_host="127.0.0.1", bound_port=8130)


def test_validate_attach_url_blocks_secrets_and_host_paths_zero_echo() -> None:
    for secret_url, raw_secret in [
        (_dyn_basic_auth_loopback(), "s3cr3tPass"),
        (f"http://127.0.0.1:8131/events?tok={_dyn_pat()}", _dyn_pat()),
        (f"http://127.0.0.1:8131/events?p={_dyn_macos_path()}", _dyn_macos_path()),
    ]:
        with pytest.raises(ValueError) as exc_info:
            validate_attach_url(secret_url, bound_host="127.0.0.1", bound_port=8130)
        assert raw_secret not in str(exc_info.value)


def test_validate_attach_url_blocks_dns_rebinding_and_resolution_failures() -> None:
    def _rebind_external(_host: str, _port: int, **_kw: Any) -> list[Any]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 8131))]

    def _rebind_mixed(_host: str, _port: int, **_kw: Any) -> list[Any]:
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 8131)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.42", 8131)),
        ]

    def _resolve_empty(_host: str, _port: int) -> list[Any]:
        return []

    def _resolve_error(_host: str, _port: int) -> list[Any]:
        raise socket.gaierror("DNS failed")

    for bad_resolver in (_rebind_external, _rebind_mixed, _resolve_empty, _resolve_error):
        with pytest.raises(ValueError):
            validate_attach_url(
                "http://localhost:8131/events",
                bound_host="127.0.0.1",
                bound_port=8130,
                resolver=bad_resolver,
            )


@pytest.mark.parametrize(
    "self_url",
    [
        "http://127.0.0.1:8130/events",
        "http://localhost:8130/events",
        "http://[::1]:8130/events",
    ],
)
def test_validate_attach_url_blocks_self_attach(self_url: str) -> None:
    with pytest.raises(ValueError, match="Refusing self-attach to live server port"):
        validate_attach_url(self_url, bound_host="127.0.0.1", bound_port=8130)


# ---------------------------------------------------------------------------
# 3. resolve_confined_record_path (Surgical Lock #1)
# ---------------------------------------------------------------------------


def test_resolve_confined_record_path_valid_and_rejections(tmp_path: Path) -> None:
    record_dir = tmp_path / "recordings"
    resolved = resolve_confined_record_path("demo_run-01.gbx.ndjson", record_dir=record_dir)
    assert resolved == record_dir.resolve() / "demo_run-01.gbx.ndjson"
    assert record_dir.is_dir()

    # Symlink escape attempt
    outside = tmp_path / "outside.gbx.ndjson"
    outside.write_text("", encoding="utf-8")
    symlink_path = record_dir / "escape.gbx.ndjson"
    symlink_path.symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        resolve_confined_record_path("escape.gbx.ndjson", record_dir=record_dir)

    # Existing directory matching filename pattern
    dir_target = record_dir / "dir_target.gbx.ndjson"
    dir_target.mkdir()
    with pytest.raises(ValueError, match="directory"):
        resolve_confined_record_path("dir_target.gbx.ndjson", record_dir=record_dir)

    bad_candidates = [
        "",
        "   ",
        "ok.gbx.ndjson\x00",
        "../escape.gbx.ndjson",
        "nested/ok.gbx.ndjson",
        "nested\\ok.gbx.ndjson",
        "a..b.gbx.ndjson",
        "/tmp/abs.gbx.ndjson",
        "missing_ext.ndjson",
        "bad.json",
        ".hidden.gbx.ndjson",
        "-leading-dash.gbx.ndjson",
        "spaces in name.gbx.ndjson",
    ]
    for bad in bad_candidates:
        with pytest.raises(ValueError):
            resolve_confined_record_path(bad, record_dir=record_dir)


# ---------------------------------------------------------------------------
# 4. LiveRunHub: SSE sequence IDs, Last-Event-ID, keepalive, buffer, backpressure
# ---------------------------------------------------------------------------


async def test_hub_monotonic_ids_last_event_id_resume_and_recording(tmp_path: Path) -> None:
    record_file = tmp_path / "live_recorded.gbx.ndjson"
    hub = LiveRunHub(config=GlassboxRuntimeConfig())

    with pytest.raises(KeyError):
        hub.subscribe("nonexistent-run")
    with pytest.raises(RunNotFoundError):
        hub.get_run("nonexistent-run")

    rec = hub.start_runner_run(
        _make_simple_runner(step_count=2),
        record_path=record_file,
        run_id="run-seq-test",
    )
    assert rec.recording is True
    assert hub.active_run_id == "run-seq-test"

    frames: list[str] = []
    async for frame in hub.subscribe(rec.run_id):
        if frame.startswith(":"):
            continue
        frames.append(frame)

    final_rec = await hub.wait_for_run(rec.run_id)
    assert final_rec.status == LiveRunStatus.COMPLETED
    assert hub.active_run_count == 0

    parsed = [_parse_sse_frame(f) for f in frames]
    seq_ids = [seq for seq, _ in parsed]
    assert seq_ids == list(range(1, len(parsed) + 1))
    assert parsed[0][1]["type"] == "RUN_STARTED"
    assert parsed[-1][1]["type"] == "RUN_FINISHED"

    # Reconnect with Last-Event-ID = 3 replays strictly seq_id > 3 with zero gaps/duplicates.
    resumed: list[str] = []
    async for frame in hub.subscribe(rec.run_id, last_event_id=3):
        resumed.append(frame)
    resumed_ids = [_parse_sse_frame(f)[0] for f in resumed]
    assert resumed_ids == list(range(4, len(parsed) + 1))

    # Recorded .gbx.ndjson passes M1 TraceValidator fail-closed!
    receipt = TraceValidator().validate_ndjson(record_file)
    assert receipt.passed is True
    assert receipt.event_count == len(parsed)
    assert receipt.is_synthetic_verified is True
    assert receipt.zero_secret_violations is True
    assert receipt.zero_host_path_leaks is True

    await hub.shutdown()


async def test_hub_keepalive_during_pause_and_threaded_emit(tmp_path: Path) -> None:
    hub = LiveRunHub(config=GlassboxRuntimeConfig(), keepalive_interval_s=0.05)
    record_file = tmp_path / "threaded.gbx.ndjson"
    release_event = asyncio.Event()

    async def _threaded_runner(
        emitter: GlassboxEmitterProtocol,
        _hitl: Any,
        run_id: str,
        thread_id: str,
        _params: Mapping[str, Any],
    ) -> None:
        def _sync_start() -> None:
            emitter.declare_topology(_sample_topology())
            emitter.emit_origin_manifest(artifact_id="art-origin-t", manifest=_sample_manifest())

        with emitter.run(thread_id=thread_id, run_id=run_id):
            await asyncio.to_thread(_sync_start)
            await release_event.wait()

    rec = hub.start_runner_run(_threaded_runner, record_path=record_file, run_id="run-threaded")

    keepalive_seen = False
    event_frames: list[str] = []

    async for frame in hub.subscribe(rec.run_id):
        if frame == ": keepalive\n\n":
            keepalive_seen = True
            release_event.set()
            continue
        event_frames.append(frame)

    await hub.wait_for_run(rec.run_id)
    assert keepalive_seen is True
    assert len(event_frames) >= 4
    receipt = TraceValidator().validate_ndjson(record_file)
    assert receipt.passed is True
    await hub.shutdown()


async def test_hub_replay_buffer_respects_budget_guard_cap() -> None:
    small_budget = 3500
    hub = LiveRunHub(config=GlassboxRuntimeConfig(max_bundle_bytes=small_budget))
    rec = hub.start_runner_run(_make_simple_runner(step_count=12), run_id="run-bounded")
    final_rec = await hub.wait_for_run(rec.run_id)

    assert final_rec.status == LiveRunStatus.COMPLETED
    assert final_rec.event_count > final_rec.buffered_event_count
    assert final_rec.buffered_event_count >= 1

    buffered_frames = [f async for f in hub.subscribe(rec.run_id)]
    total_bytes = sum(len(f.encode("utf-8")) for f in buffered_frames)
    assert total_bytes <= small_budget
    # Latest buffered frame is still RUN_FINISHED!
    assert _parse_sse_frame(buffered_frames[-1])[1]["type"] == "RUN_FINISHED"
    await hub.shutdown()


async def test_hub_backpressure_drops_slow_subscriber_without_affecting_recording_or_fast_client(
    tmp_path: Path,
) -> None:
    record_file = tmp_path / "backpressure.gbx.ndjson"
    hub = LiveRunHub(config=GlassboxRuntimeConfig(), subscriber_queue_maxsize=2)
    started = asyncio.Event()
    gate = asyncio.Event()

    async def _burst_runner(
        emitter: GlassboxEmitterProtocol,
        _hitl: Any,
        run_id: str,
        thread_id: str,
        _params: Mapping[str, Any],
    ) -> None:
        with emitter.run(thread_id=thread_id, run_id=run_id):
            started.set()
            await gate.wait()
            emitter.declare_topology(_sample_topology())
            await asyncio.sleep(0)
            emitter.emit_origin_manifest(artifact_id="art-origin-bp", manifest=_sample_manifest())
            await asyncio.sleep(0)
            for idx in range(15):
                emitter.emit_edge_traversed(
                    edge_id="e1",
                    source_node_id="origin",
                    target_node_id="hitl_gate",
                    stage=StageType.HITL,
                    condition_label=f"burst-{idx}",
                )
                await asyncio.sleep(0)

    rec = hub.start_runner_run(_burst_runner, record_path=record_file, run_id="run-bp")
    await started.wait()

    # Slow subscriber consumes 1 frame (RUN_STARTED) then stalls.
    slow_iter = hub.subscribe(rec.run_id)
    first_slow = await anext(slow_iter)
    slow_last_id, first_ev = _parse_sse_frame(first_slow)
    assert slow_last_id == 1
    assert first_ev["type"] == "RUN_STARTED"

    # Fast subscriber consumes concurrently.
    fast_frames: list[str] = []

    async def _fast_consumer() -> None:
        async for frame in hub.subscribe(rec.run_id):
            if not frame.startswith(":"):
                fast_frames.append(frame)

    fast_task = asyncio.create_task(_fast_consumer())
    await asyncio.sleep(0.02)

    # Release burst of 17+ events while slow_iter does NOT read!
    gate.set()
    final_rec = await hub.wait_for_run(rec.run_id)
    await fast_task

    assert final_rec.status == LiveRunStatus.COMPLETED
    assert len(fast_frames) == final_rec.event_count

    # Slow subscriber exits cleanly (EOF) upon overflow without hanging.
    slow_extra: list[str] = []
    async for frame in slow_iter:
        slow_extra.append(frame)
    assert slow_extra == []

    # Reconnecting slow subscriber with its last received ID recovers all remaining frames.
    recovered = [f async for f in hub.subscribe(rec.run_id, last_event_id=slow_last_id)]
    assert len(recovered) == final_rec.event_count - slow_last_id
    assert _parse_sse_frame(recovered[0])[0] == 2
    assert _parse_sse_frame(recovered[-1])[1]["type"] == "RUN_FINISHED"

    # Recording on disk has EVERY event intact and passes TraceValidator!
    receipt = TraceValidator().validate_ndjson(record_file)
    assert receipt.passed is True
    assert receipt.event_count == final_rec.event_count
    await hub.shutdown()


async def test_hub_event_sink_direct_scrubs_and_emits_zero_echo_warn(
    prior_auth_fixture_path: Path,
) -> None:
    hub = LiveRunHub(config=GlassboxRuntimeConfig())
    # Verify protocol conformance and direct scrubbing via an attached run's sink.
    raw_events = [json.loads(line) for line in _read_fixture_lines(prior_auth_fixture_path)]
    pat = _dyn_pat()
    dirty_event = json.loads(json.dumps(raw_events[3]))
    dirty_event["value"]["dev_notes"] = f"leaked_token={pat}"

    ready = asyncio.Event()
    done = asyncio.Event()

    async def _noop_runner(
        _emitter: GlassboxEmitterProtocol,
        _hitl: Any,
        _run_id: str,
        _thread_id: str,
        _params: Mapping[str, Any],
    ) -> None:
        ready.set()
        await done.wait()

    rec = hub.start_runner_run(_noop_runner, run_id="run-sink-scrub")
    await ready.wait()
    managed = hub._get_managed_run(rec.run_id)
    assert isinstance(managed.sink, HubEventSink)
    assert isinstance(managed.sink, EventSinkProtocol)

    managed.sink.emit(raw_events[0])
    managed.sink.emit(dirty_event)
    done.set()
    await hub.wait_for_run(rec.run_id)

    frames = [f async for f in hub.subscribe(rec.run_id)]
    joined = "".join(frames)
    assert pat not in joined
    assert "[REDACTED:PAT]" in joined

    events = [_parse_sse_frame(f)[1] for f in frames]
    warn_events = [
        ev
        for ev in events
        if ev.get("type") == "CUSTOM"
        and ev.get("name") == GlassboxEventName.GUARDRAIL_EVALUATED.value
        and ev.get("value", {}).get("gate_id") == "glassbox-sse-hub-scrubber"
    ]
    assert len(warn_events) == 1
    assert warn_events[0]["value"]["verdict"] == GuardrailOutcome.WARN.value
    assert warn_events[0]["value"]["rule_category"] == RuleCategory.PHI_SAFETY.value
    await hub.shutdown()


# ---------------------------------------------------------------------------
# 5. HITL Pause / Resume, Validation, Redaction, Concurrency, Zero Duplicate
# ---------------------------------------------------------------------------


async def test_hitl_pause_resume_validation_redaction_and_double_resume_conflict(
    tmp_path: Path,
) -> None:
    record_file = tmp_path / "hitl_scrubbed.gbx.ndjson"
    hub = LiveRunHub(config=GlassboxRuntimeConfig())
    rec = hub.start_runner_run(
        _make_simple_runner(
            step_count=1,
            pause_for_hitl=True,
            available_actions=[
                HitlAction.APPROVE,
                HitlAction.HUMAN_DENY_WITH_RATIONALE,
            ],
            hitl_artifact_id="art-hitl-gate-1",
        ),
        record_path=record_file,
        run_id="run-hitl-1",
    )

    await _wait_for_status(hub, rec.run_id, LiveRunStatus.PAUSED_HITL)
    paused = hub.get_run(rec.run_id)
    assert paused.pending_hitl_artifact_id == "art-hitl-gate-1"
    status_dict = paused.to_status_dict()
    assert status_dict["pending_hitl"] is not None
    assert status_dict["pending_hitl"]["artifact_id"] == "art-hitl-gate-1"

    # Mismatched artifact_id -> HitlConflictError (409)
    with pytest.raises(HitlConflictError):
        await hub.submit_hitl_resolution(
            rec.run_id,
            action="approve",
            artifact_id="wrong-artifact-id",
        )

    # Disallowed action (not in available_actions) -> HitlValidationError (422)
    with pytest.raises(HitlValidationError, match="not permitted"):
        await hub.submit_hitl_resolution(rec.run_id, action="escalate")

    # Unknown action -> HitlValidationError (422)
    with pytest.raises(HitlValidationError):
        await hub.submit_hitl_resolution(rec.run_id, action="invalid_action")

    # HUMAN_DENY_WITH_RATIONALE with empty note -> HitlValidationError (422)
    with pytest.raises(HitlValidationError, match="non-empty operator rationale"):
        await hub.submit_hitl_resolution(rec.run_id, action="human_deny", operator_note="   ")

    # Autonomous resolved_by actors -> HitlValidationError (422)
    for bad_actor in ("agent", "bot", "llm", "system", "agent:prior_auth"):
        with pytest.raises(HitlValidationError):
            await hub.submit_hitl_resolution(
                rec.run_id,
                action="approve",
                operator_note="Approved",
                resolved_by=bad_actor,
            )

    # Banned legacy port in operator_note -> HitlValidationError (422)
    with pytest.raises(HitlValidationError, match="banned legacy ports"):
        await hub.submit_hitl_resolution(
            rec.run_id,
            action="approve",
            operator_note="See http://127.0.0.1:5000/runs/1",
        )

    # Run must STILL be PAUSED_HITL after all rejected attempts!
    assert hub.get_run(rec.run_id).status == LiveRunStatus.PAUSED_HITL

    # Concurrent double-resume: one succeeds with scrubbed note, second gets HitlConflictError!
    ssn = _dyn_ssn()
    pat = _dyn_pat()
    host_path = _dyn_macos_path()
    dirty_note = f"Reviewed chart ssn={ssn} tok={pat} src={host_path}; clinically justified."

    results = await asyncio.gather(
        hub.submit_hitl_resolution(
            rec.run_id,
            action="human_deny",
            operator_note=dirty_note,
            resolved_by="dr_jane_clinician",
            artifact_id="art-hitl-gate-1",
        ),
        hub.submit_hitl_resolution(
            rec.run_id,
            action="approve",
            operator_note="Second concurrent attempt",
            resolved_by="dr_second",
            artifact_id="art-hitl-gate-1",
        ),
        return_exceptions=True,
    )

    successes = [r for r in results if not isinstance(r, BaseException)]
    conflicts = [r for r in results if isinstance(r, HitlConflictError)]
    assert len(successes) == 1
    assert len(conflicts) == 1

    resolved_artifact_id, resolution, redacted = successes[0]
    assert resolved_artifact_id == "art-hitl-gate-1"
    assert isinstance(resolution, HitlResolution)
    assert resolution.action == HitlAction.HUMAN_DENY_WITH_RATIONALE
    assert resolution.resolved_by == "dr_jane_clinician"
    assert redacted is True
    for leaked in (ssn, pat, host_path):
        assert leaked not in resolution.rationale
    assert "[REDACTED:PHI_SSN]" in resolution.rationale
    assert "[REDACTED:PAT]" in resolution.rationale
    assert "[REDACTED:HOST_PATH]" in resolution.rationale

    final_rec = await hub.wait_for_run(rec.run_id)
    assert final_rec.status == LiveRunStatus.COMPLETED

    # Verify zero-echo WARN guardrail + exactly 2 hitl_decision artifacts (unresolved + resolved)
    frames = [f async for f in hub.subscribe(rec.run_id)]
    raw_stream = "".join(frames)
    for leaked in (ssn, pat, host_path):
        assert leaked not in raw_stream

    events = [_parse_sse_frame(f)[1] for f in frames]
    hitl_note_warns = [
        ev
        for ev in events
        if ev.get("type") == "CUSTOM"
        and ev.get("name") == GlassboxEventName.GUARDRAIL_EVALUATED.value
        and ev.get("value", {}).get("gate_id") == "glassbox-hitl-note-scrubber"
    ]
    assert len(hitl_note_warns) == 1
    assert hitl_note_warns[0]["value"]["verdict"] == GuardrailOutcome.WARN.value
    assert hitl_note_warns[0]["value"]["rule_category"] == RuleCategory.PHI_SAFETY.value

    hitl_artifacts = [
        ev
        for ev in events
        if ev.get("type") == "CUSTOM"
        and ev.get("name") == GlassboxEventName.ARTIFACT_EMITTED.value
        and ev.get("value", {}).get("artifact_type") == "hitl_decision"
    ]
    assert len(hitl_artifacts) == 2
    assert hitl_artifacts[0]["value"]["payload"]["resolution"] is None
    assert hitl_artifacts[1]["value"]["payload"]["resolution"]["action"] == (
        HitlAction.HUMAN_DENY_WITH_RATIONALE.value
    )

    # Recorded .gbx.ndjson passes M1 TraceValidator fail-closed!
    receipt = TraceValidator().validate_ndjson(record_file)
    assert receipt.passed is True
    await hub.shutdown()


async def test_hitl_default_rationale_for_non_deny_action() -> None:
    hub = LiveRunHub(config=GlassboxRuntimeConfig())
    rec = hub.start_runner_run(
        _make_simple_runner(step_count=1, pause_for_hitl=True),
        run_id="run-hitl-default-note",
    )
    await _wait_for_status(hub, rec.run_id, LiveRunStatus.PAUSED_HITL)

    _, resolution, redacted = await hub.submit_hitl_resolution(
        rec.run_id,
        action="request_info",
        operator_note=None,
    )
    assert redacted is False
    assert resolution.action == HitlAction.REQUEST_MORE_INFO
    assert resolution.rationale == ("Operator selected REQUEST_MORE_INFO via live HITL workbench.")
    final_rec = await hub.wait_for_run(rec.run_id)
    assert final_rec.status == LiveRunStatus.COMPLETED
    await hub.shutdown()


# ---------------------------------------------------------------------------
# 6. Upstream Attach Mode + Quarantine + Redirect Rejection
# ---------------------------------------------------------------------------


async def test_start_attach_run_streams_quarantines_scrubs_and_records(
    prior_auth_fixture_path: Path,
    tmp_path: Path,
) -> None:
    golden_lines = _read_fixture_lines(prior_auth_fixture_path)
    ssn = _dyn_ssn()
    pat = _dyn_pat()

    # Build a dirty-but-scrubbable event (SSN in dev_notes)
    scrubbable_ev = json.loads(golden_lines[3])
    scrubbable_ev["value"]["dev_notes"] = f"Upstream operator note ssn={ssn}"

    # Build a banned-port event
    banned_port_ev = json.loads(golden_lines[3])
    banned_port_ev["value"]["dev_notes"] = "Legacy MLflow http://127.0.0.1:5000/runs/9"

    # Build a missing-C1 event
    missing_c1_ev = json.loads(golden_lines[0])
    missing_c1_ev["metadata"] = {}

    upstream_app = FastAPI()

    @upstream_app.get("/events")
    async def upstream_events() -> StreamingResponse:
        async def _gen() -> AsyncIterator[str]:
            yield ": upstream-keepalive\n\n"
            yield f"data: {golden_lines[0]}\n\n"
            yield f"data: {golden_lines[1]}\n\n"
            yield f"data: {golden_lines[2]}\n\n"
            yield f"data: {json.dumps(scrubbable_ev)}\n\n"
            # Hostile / malformed frames to quarantine cleanly:
            yield f"data: {{not valid json {pat}\n\n"
            yield 'data: ["not-an-object"]\n\n'
            yield 'data: {"type":"NOT_AN_AGUI_TYPE"}\n\n'
            yield f"data: {json.dumps(missing_c1_ev)}\n\n"
            yield f"data: {json.dumps(banned_port_ev)}\n\n"
            yield f"data: {golden_lines[-1]}\n\n"

        return StreamingResponse(_gen(), media_type="text/event-stream")

    record_file = tmp_path / "attached_recorded.gbx.ndjson"
    hub = LiveRunHub(config=GlassboxRuntimeConfig())

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=upstream_app),
        follow_redirects=False,
    ) as client:
        rec = hub.start_attach_run(
            "http://127.0.0.1:9001/events",
            bound_host="127.0.0.1",
            bound_port=8130,
            record_path=record_file,
            http_client=client,
        )
        final_rec = await hub.wait_for_run(rec.run_id)

    assert final_rec.status == LiveRunStatus.COMPLETED
    assert final_rec.quarantined_event_count == 5
    assert final_rec.redaction_count == 1

    frames = [f async for f in hub.subscribe(rec.run_id)]
    stream_text = "".join(frames)
    assert ssn not in stream_text
    assert pat not in stream_text
    assert ":5000" not in stream_text
    assert "[REDACTED:PHI_SSN]" in stream_text

    # Recorded trace passes M1 TraceValidator cleanly!
    receipt = TraceValidator().validate_ndjson(record_file)
    assert receipt.passed is True
    assert receipt.zero_secret_violations is True
    assert receipt.zero_host_path_leaks is True
    assert receipt.is_synthetic_verified is True
    await hub.shutdown()


async def test_start_attach_run_rejects_upstream_redirect() -> None:
    redirect_app = FastAPI()

    @redirect_app.get("/events")
    async def redirect_to_external() -> RedirectResponse:
        return RedirectResponse(url="http://169.254.169.254/latest/meta-data", status_code=302)

    hub = LiveRunHub(config=GlassboxRuntimeConfig())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=redirect_app),
        follow_redirects=False,
    ) as client:
        rec = hub.start_attach_run(
            "http://127.0.0.1:9002/events",
            bound_host="127.0.0.1",
            bound_port=8130,
            http_client=client,
        )
        final_rec = await hub.wait_for_run(rec.run_id)

    assert final_rec.status == LiveRunStatus.ERROR
    assert final_rec.error_message is not None
    assert "302" in final_rec.error_message
    await hub.shutdown()


# ---------------------------------------------------------------------------
# 7. create_live_app FastAPI Routes, Surgical Lock #1, Live HITL Round-Trip
# ---------------------------------------------------------------------------


def test_live_app_health_manifest_static_and_record_path_lock_disabled_by_default(
    stub_dist_dir: Path,
    tmp_path: Path,
) -> None:
    config = GlassboxRuntimeConfig()
    hub = LiveRunHub(config=config)
    live_app = create_live_app(
        hub,
        dist_dir=stub_dist_dir,
        config=config,
        run_factory=_make_simple_runner(step_count=1),
        available_cases=("pa-req-00412", "pa-req-00999"),
    )

    with TestClient(live_app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json() == {
            "status": "ok",
            "schema_version": SCHEMA_VERSION,
            "mode": "live",
            "active_runs": 0,
        }

        assert client.get("/manifest.json").status_code == 404

        manifest_resp = client.get("/traces/manifest.json")
        assert manifest_resp.status_code == 200
        assert manifest_resp.headers.get("cache-control") == "no-store"
        manifest = manifest_resp.json()
        assert manifest["schema_version"] == SCHEMA_VERSION
        assert manifest["mode"] == "live"
        assert manifest["default_trace_id"] == ""
        assert manifest["traces"] == []
        assert manifest["telemetry_base_uris"] == {
            "mlflow_uri": "http://127.0.0.1:5050",
            "phoenix_uri": "http://127.0.0.1:6007",
        }
        assert manifest["live"] == {
            "api_base": "/api/glassbox",
            "active_run_id": None,
            "can_start_run": True,
            "available_cases": ["pa-req-00412", "pa-req-00999"],
        }

        # Surgical Lock #1: client-supplied record_path is disabled by default -> 400!
        blocked = client.post(
            "/api/glassbox/runs",
            json={"record_path": "client_attempt.gbx.ndjson"},
        )
        assert blocked.status_code == 400
        assert blocked.json()["detail"] == "Client-supplied record_path is disabled."
        assert not (tmp_path / "client_attempt.gbx.ndjson").exists()

        # Unknown run returns 404 on status, events, and resume
        assert client.get("/api/glassbox/runs/missing-id").status_code == 404
        assert client.get("/api/glassbox/runs/missing-id/events").status_code == 404
        assert (
            client.post(
                "/api/glassbox/runs/missing-id/resume",
                json={"action": "approve"},
            ).status_code
            == 404
        )

        # Static frontend assets served cleanly
        assert "glassbox-live-stub" in client.get("/").text
        assert "glassbox-live-stub" in client.get("/assets/app.js").text


async def test_live_app_confined_record_path_and_end_to_end_hitl_http_flow(
    stub_dist_dir: Path,
    tmp_path: Path,
) -> None:
    config = GlassboxRuntimeConfig()
    hub = LiveRunHub(config=config)
    record_dir = tmp_path / "confined_traces"
    live_app = create_live_app(
        hub,
        dist_dir=stub_dist_dir,
        config=config,
        run_factory=_make_simple_runner(step_count=1, pause_for_hitl=True),
        available_cases=("pa-req-00412",),
        allow_record_path=True,
        record_dir=record_dir,
    )

    async with live_app.router.lifespan_context(live_app):
        transport = httpx.ASGITransport(app=live_app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8130"
        ) as client:
            # Traversal and bad filenames blocked with 422
            for bad_name in ("../escape.gbx.ndjson", "/tmp/abs.gbx.ndjson", "bad.ndjson"):
                resp = await client.post(
                    "/api/glassbox/runs",
                    json={"record_path": bad_name},
                )
                assert resp.status_code == 422

            # Start confined recorded run
            create_resp = await client.post(
                "/api/glassbox/runs",
                json={
                    "case_id": "pa-req-00412",
                    "record_path": "live_hitl_e2e.gbx.ndjson",
                },
            )
            assert create_resp.status_code == 201
            created = create_resp.json()
            assert set(created.keys()) == {
                "run_id",
                "thread_id",
                "mode",
                "status",
                "events_url",
                "resume_url",
                "recording",
            }
            assert created["mode"] == "runner"
            assert created["recording"] is True
            run_id = created["run_id"]

            # Manifest now reflects active_run_id
            manifest_resp = await client.get("/traces/manifest.json")
            assert manifest_resp.json()["live"]["active_run_id"] == run_id

            # Wait until paused at HITL gate
            await _wait_for_status(hub, run_id, LiveRunStatus.PAUSED_HITL)
            status_resp = await client.get(f"/api/glassbox/runs/{run_id}")
            assert status_resp.status_code == 200
            assert status_resp.json()["status"] == "paused_hitl"

            # Invalid Last-Event-ID rejected with 400
            bad_sse = await client.get(
                f"/api/glassbox/runs/{run_id}/events",
                headers={"Last-Event-ID": "not-a-number"},
            )
            assert bad_sse.status_code == 400

            # Validation failure on autonomous actor -> 422
            bad_actor = await client.post(
                f"/api/glassbox/runs/{run_id}/resume",
                json={"action": "approve", "resolved_by": "agent"},
            )
            assert bad_actor.status_code == 422

            # Resume concurrently while streaming SSE
            received_frames: list[str] = []

            async def _consume_sse() -> None:
                async with client.stream("GET", f"/api/glassbox/runs/{run_id}/events") as sse_resp:
                    assert sse_resp.status_code == 200
                    assert sse_resp.headers["content-type"].startswith("text/event-stream")
                    assert sse_resp.headers["cache-control"] == "no-store"
                    assert sse_resp.headers["x-accel-buffering"] == "no"
                    buf: list[str] = []
                    async for line in sse_resp.aiter_lines():
                        if line == "":
                            if buf:
                                received_frames.append("\n".join(buf) + "\n\n")
                                buf.clear()
                        else:
                            buf.append(line)

            sse_task = asyncio.create_task(_consume_sse())
            await asyncio.sleep(0.02)

            resume_resp = await client.post(
                f"/api/glassbox/runs/{run_id}/resume",
                json={
                    "action": "approve",
                    "operator_note": "Clinically verified against policy.",
                    "resolved_by": "dr_reviewer_01",
                },
            )
            assert resume_resp.status_code == 200
            resume_body = resume_resp.json()
            assert resume_body["run_id"] == run_id
            assert resume_body["artifact_id"] == "art-hitl-001"
            assert resume_body["redacted"] is False
            assert resume_body["resolution"]["action"] == "APPROVE"

            # Second resume after completion/resume -> 409 Conflict
            dup_resp = await client.post(
                f"/api/glassbox/runs/{run_id}/resume",
                json={"action": "approve"},
            )
            assert dup_resp.status_code == 409

            await sse_task

            # Query param ?last_event_id=2 and Last-Event-ID header both resume cleanly
            parsed_all = [_parse_sse_frame(f) for f in received_frames if not f.startswith(":")]
            assert parsed_all[-1][1]["type"] == "RUN_FINISHED"

            q_resp = await client.get(f"/api/glassbox/runs/{run_id}/events?last_event_id=2")
            assert q_resp.status_code == 200
            q_frames = [blk for blk in q_resp.text.strip().split("\n\n") if blk.strip()]
            assert [_parse_sse_frame(f)[0] for f in q_frames] == list(range(3, len(parsed_all) + 1))

            h_resp = await client.get(
                f"/api/glassbox/runs/{run_id}/events",
                headers={"Last-Event-ID": "3"},
            )
            assert h_resp.status_code == 200
            h_frames = [blk for blk in h_resp.text.strip().split("\n\n") if blk.strip()]
            assert [_parse_sse_frame(f)[0] for f in h_frames] == list(range(4, len(parsed_all) + 1))

    recorded_path = record_dir / "live_hitl_e2e.gbx.ndjson"
    assert recorded_path.is_file()
    receipt = TraceValidator().validate_ndjson(recorded_path)
    assert receipt.passed is True


async def test_live_app_lifespan_auto_start_and_default_record_path(
    stub_dist_dir: Path,
    tmp_path: Path,
) -> None:
    config = GlassboxRuntimeConfig()
    hub = LiveRunHub(config=config)
    default_record = tmp_path / "server_side_default.gbx.ndjson"

    live_app = create_live_app(
        hub,
        dist_dir=stub_dist_dir,
        config=config,
        run_factory=_make_simple_runner(step_count=1),
        allow_record_path=False,
        default_record_path=default_record,
        auto_start_params={"case_id": "auto-case-01"},
    )

    async with live_app.router.lifespan_context(live_app):
        assert hub.active_run_id is not None
        final_rec = await hub.wait_for_run(hub.active_run_id)
        assert final_rec.status == LiveRunStatus.COMPLETED
        assert final_rec.recording is True

    assert default_record.is_file()
    assert TraceValidator().validate_ndjson(default_record).passed is True


async def test_live_app_unhandled_runner_error_emits_run_error(
    stub_dist_dir: Path,
) -> None:
    config = GlassboxRuntimeConfig()
    hub = LiveRunHub(config=config)
    secret = _dyn_pat()

    async def _failing_runner(
        _emitter: GlassboxEmitterProtocol,
        _hitl: Any,
        _run_id: str,
        _thread_id: str,
        _params: Mapping[str, Any],
    ) -> None:
        raise RuntimeError(f"boom secret={secret}")

    live_app = create_live_app(
        hub,
        dist_dir=stub_dist_dir,
        config=config,
        run_factory=_failing_runner,
    )

    async with live_app.router.lifespan_context(live_app):
        rec = hub.start_runner_run(_failing_runner, run_id="run-err")
        final_rec = await hub.wait_for_run(rec.run_id)
        assert final_rec.status == LiveRunStatus.ERROR
        assert final_rec.error_message is not None
        assert secret not in final_rec.error_message
        assert "[REDACTED:PAT]" in final_rec.error_message

        frames = [f async for f in hub.subscribe(rec.run_id)]
        assert len(frames) == 1
        _, ev = _parse_sse_frame(frames[0])
        assert ev["type"] == "RUN_ERROR"
        assert secret not in ev["message"]


async def test_live_app_start_run_accepts_frontend_mode_runner_and_attach(
    stub_dist_dir: Path,
    prior_auth_fixture_path: Path,
) -> None:
    config = GlassboxRuntimeConfig()
    fixture_lines = _read_fixture_lines(prior_auth_fixture_path)

    upstream_app = FastAPI()

    @upstream_app.get("/events")
    async def upstream_events() -> StreamingResponse:
        async def _gen() -> AsyncIterator[str]:
            for line in fixture_lines:
                yield f"data: {line}\n\n"

        return StreamingResponse(_gen(), media_type="text/event-stream")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=upstream_app),
        follow_redirects=False,
    ) as upstream_client:
        hub = LiveRunHub(config=config)
        live_app = create_live_app(
            hub,
            dist_dir=stub_dist_dir,
            config=config,
            run_factory=_make_simple_runner(step_count=1),
            available_cases=("conflicting_pcp_specialist",),
            attach_http_client=upstream_client,
        )

        async with (
            live_app.router.lifespan_context(live_app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=live_app),
                base_url="http://127.0.0.1:8130",
            ) as client,
        ):
            # Frontend payload sends {"mode": "runner", "case_id": ...}
            runner_resp = await client.post(
                "/api/glassbox/runs",
                json={"mode": "runner", "case_id": "conflicting_pcp_specialist"},
            )
            assert runner_resp.status_code == 201
            runner_id = runner_resp.json()["run_id"]
            assert (await hub.wait_for_run(runner_id)).status == LiveRunStatus.COMPLETED

            # Attach mode requires loopback upstream_url
            missing_url = await client.post("/api/glassbox/runs", json={"mode": "attach"})
            assert missing_url.status_code == 422

            ssrf_resp = await client.post(
                "/api/glassbox/runs",
                json={"mode": "attach", "upstream_url": "http://169.254.169.254/latest"},
            )
            assert ssrf_resp.status_code == 422

            banned_resp = await client.post(
                "/api/glassbox/runs",
                json={"mode": "attach", "upstream_url": "http://127.0.0.1:5000/events"},
            )
            assert banned_resp.status_code == 422

            attach_resp = await client.post(
                "/api/glassbox/runs",
                json={"mode": "attach", "upstream_url": "http://127.0.0.1:9123/events"},
            )
            assert attach_resp.status_code == 201
            attach_id = attach_resp.json()["run_id"]
            assert (await hub.wait_for_run(attach_id)).status == LiveRunStatus.COMPLETED

            # Runner mode rejects stray upstream_url
            bad_combo = await client.post(
                "/api/glassbox/runs",
                json={"mode": "runner", "upstream_url": "http://127.0.0.1:9123/events"},
            )
            assert bad_combo.status_code == 422


async def test_live_app_resume_accepts_rationale_alias(stub_dist_dir: Path) -> None:
    config = GlassboxRuntimeConfig()
    hub = LiveRunHub(config=config)
    live_app = create_live_app(
        hub,
        dist_dir=stub_dist_dir,
        config=config,
        run_factory=_make_simple_runner(step_count=1, pause_for_hitl=True),
    )

    async with (
        live_app.router.lifespan_context(live_app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=live_app),
            base_url="http://127.0.0.1:8130",
        ) as client,
    ):
        start_resp = await client.post("/api/glassbox/runs", json={"mode": "runner"})
        assert start_resp.status_code == 201
        run_id = start_resp.json()["run_id"]

        for _ in range(100):
            if hub.get_run(run_id).status == LiveRunStatus.PAUSED_HITL:
                break
            await asyncio.sleep(0.01)

        resume_resp = await client.post(
            f"/api/glassbox/runs/{run_id}/resume",
            json={
                "action": "approve",
                "rationale": "Clinician verified conservative PT criteria.",
                "artifact_id": "art-hitl-001",
            },
        )
        assert resume_resp.status_code == 200
        assert resume_resp.json()["resolution"]["action"] == "APPROVE"
        assert (
            resume_resp.json()["resolution"]["rationale"]
            == "Clinician verified conservative PT criteria."
        )
        assert (await hub.wait_for_run(run_id)).status == LiveRunStatus.COMPLETED
