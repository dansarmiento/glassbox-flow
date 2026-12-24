"""Unit tests for GlassboxFastMCPMiddleware and register_glassbox_middleware (M3)."""

from __future__ import annotations

import json
import sys
import types
from dataclasses import dataclass
from typing import Any

import pytest

from src.adapters import GlassboxFastMCPMiddleware, register_glassbox_middleware
from src.adapters.fastmcp_adapter import _resolve_middleware_base
from src.contracts.artifacts import CodeLanguage, ExecutionStatus
from src.contracts.schemas import AccessContext, AuthMode, GlassboxEventName, StageType
from src.sdk.emitter import GlassboxEmitter
from src.sdk.sinks import MemoryListSink


def _access_context() -> AccessContext:
    return AccessContext(
        auth_mode=AuthMode.LOCAL_SYNTHETIC,
        principal_label="mcp_test_client",
        allowed_scopes=["cms_policy:read"],
        masked_columns=[],
        has_token_present=True,
        fail_closed_enforced=True,
    )


@dataclass(frozen=True)
class _ToolMsg:
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class _Ctx:
    method: str
    message: _ToolMsg | None = None


class _FakeFastMCPServer:
    def __init__(self) -> None:
        self.middlewares: list[Any] = []

    def add_middleware(self, mw: Any) -> None:
        self.middlewares.append(mw)


def test_resolve_middleware_base_and_registration(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _resolve_middleware_base() is object

    fake_mod = types.ModuleType("fastmcp.server.middleware")

    class _FakeBaseMiddleware:
        pass

    fake_mod.Middleware = _FakeBaseMiddleware  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "fastmcp.server.middleware", fake_mod)
    assert _resolve_middleware_base() is _FakeBaseMiddleware

    sink = MemoryListSink()
    emitter = GlassboxEmitter(
        repo_id="test-repo",
        access_context=_access_context(),
        sink=sink,
        probe_active_telemetry=False,
    )
    server = _FakeFastMCPServer()
    mw = register_glassbox_middleware(server, emitter, node_id="fastmcp_policy_lookup")
    assert isinstance(mw, GlassboxFastMCPMiddleware)
    assert server.middlewares == [mw]

    with pytest.raises(TypeError, match="add_middleware"):
        register_glassbox_middleware(object(), emitter)


async def test_non_tool_call_method_passes_through_without_emitting() -> None:
    sink = MemoryListSink()
    emitter = GlassboxEmitter(
        repo_id="test-repo",
        access_context=_access_context(),
        sink=sink,
        probe_active_telemetry=False,
    )
    mw = GlassboxFastMCPMiddleware(emitter, node_id="fastmcp_policy_lookup")
    expected = {"tools": ["get_policy_criteria_by_cpt"]}

    async def _next(ctx: Any) -> Any:
        _ = ctx
        return expected

    result = await mw(_Ctx(method="tools/list"), _next)
    assert result is expected
    assert sink.events == []


async def test_tool_call_emits_agui_events_and_code_gate_and_returns_unmodified() -> None:
    sink = MemoryListSink()
    emitter = GlassboxEmitter(
        repo_id="test-repo",
        access_context=_access_context(),
        sink=sink,
        strict_scrub=True,
        probe_active_telemetry=False,
    )
    mw = GlassboxFastMCPMiddleware(
        emitter,
        node_id="fastmcp_policy_lookup",
        stage=StageType.AGENT,
        engine_label="FastMCP 2.x (read-only)",
    )
    sentinel_result = {
        "policy_id": "POL-LMRI-2026",
        "required_conservative_therapy_days": 42,
        "criteria": [{"id": "LMRI-C1"}, {"id": "LMRI-C2"}],
    }

    async def _next(ctx: Any) -> Any:
        _ = ctx
        return sentinel_result

    ctx = _Ctx(
        method="tools/call",
        message=_ToolMsg(
            name="get_policy_criteria_by_cpt",
            arguments={"cpt_code": "72148", "icd10_codes": ["M54.16"]},
        ),
    )
    returned = await mw(ctx, _next)
    assert returned is sentinel_result

    events = sink.events
    assert [ev["type"] for ev in events] == [
        "TOOL_CALL_START",
        "TOOL_CALL_ARGS",
        "TOOL_CALL_END",
        "TOOL_CALL_RESULT",
        "CUSTOM",
    ]
    assert events[0]["toolCallName"] == "get_policy_criteria_by_cpt"
    assert events[0]["toolCallId"] == events[1]["toolCallId"] == events[2]["toolCallId"]
    assert events[3]["toolCallId"] == events[0]["toolCallId"]
    assert events[3]["role"] == "tool"
    assert json.loads(events[1]["delta"]) == {
        "cpt_code": "72148",
        "icd10_codes": ["M54.16"],
    }

    gate_ev = events[4]
    assert gate_ev["name"] == GlassboxEventName.ARTIFACT_EMITTED.value
    payload = gate_ev["value"]["payload"]
    assert payload["artifact_type"] == "code_gate"
    assert payload["language"] == CodeLanguage.JSON_TOOL.value
    assert payload["execution_summary"]["status"] == ExecutionStatus.PASSED.value
    assert payload["execution_summary"]["rows_affected"] == 2
    assert all(chk["passed"] for chk in payload["ast_checks"])


async def test_tool_call_scrubs_secrets_phi_and_truncates_oversized_payloads() -> None:
    sink = MemoryListSink()
    emitter = GlassboxEmitter(
        repo_id="test-repo",
        access_context=_access_context(),
        sink=sink,
        strict_scrub=True,
        probe_active_telemetry=False,
    )
    mw = GlassboxFastMCPMiddleware(
        emitter,
        node_id="fastmcp_policy_lookup",
        max_payload_chars=128,
    )

    fake_pat = "dapi" + "abcdef0123456789abcdef01"
    fake_ssn = "123" + "-" + "45" + "-" + "6789"
    fake_host_path = "/" + "Users" + "/alice/secret.json"
    raw_result = {"note": f"result with {fake_ssn} and " + ("x" * 200)}

    async def _next(ctx: Any) -> Any:
        _ = ctx
        return raw_result

    mapping_ctx = {
        "method": "tools/call",
        "message": {
            "name": "get_redacted_patient_notes",
            "arguments": {"token": fake_pat, "file": fake_host_path, "pad": "y" * 200},
        },
    }
    returned = await mw(mapping_ctx, _next)
    # Middleware must return original result unmodified to caller
    assert returned is raw_result

    serialized_all = json.dumps(sink.events)
    assert fake_pat not in serialized_all
    assert fake_ssn not in serialized_all
    assert fake_host_path not in serialized_all
    assert "[TRUNCATED]" in sink.events[1]["delta"]
    assert "[TRUNCATED]" in sink.events[3]["content"]

    gate_payload = sink.events[4]["value"]["payload"]
    assert gate_payload["execution_summary"]["status"] == ExecutionStatus.WARNING.value
    phi_check = next(
        c for c in gate_payload["ast_checks"] if c["rule_name"] == "zero_phi_in_tool_args"
    )
    assert phi_check["passed"] is False


async def test_tool_call_exception_emits_blocked_gate_and_reraises() -> None:
    sink = MemoryListSink()
    emitter = GlassboxEmitter(
        repo_id="test-repo",
        access_context=_access_context(),
        sink=sink,
        strict_scrub=True,
        probe_active_telemetry=False,
    )
    mw = GlassboxFastMCPMiddleware(emitter, node_id="fastmcp_policy_lookup")
    fake_bearer = "Bearer " + "secretTokenValue1234567890"

    async def _failing_next(ctx: Any) -> Any:
        _ = ctx
        raise RuntimeError(f"ABAC_DENIED for {fake_bearer}")

    ctx = _Ctx(
        method="tools/call",
        message=_ToolMsg(name="get_policy_criteria_by_cpt", arguments={"cpt_code": "72148"}),
    )

    with pytest.raises(RuntimeError, match="ABAC_DENIED"):
        await mw(ctx, _failing_next)

    assert [ev["type"] for ev in sink.events] == [
        "TOOL_CALL_START",
        "TOOL_CALL_ARGS",
        "TOOL_CALL_END",
        "TOOL_CALL_RESULT",
        "CUSTOM",
    ]
    all_text = json.dumps(sink.events)
    assert fake_bearer not in all_text
    assert "[REDACTED:BEARER]" in sink.events[3]["content"]
    gate_payload = sink.events[4]["value"]["payload"]
    assert gate_payload["execution_summary"]["status"] == ExecutionStatus.BLOCKED.value


async def test_emit_code_gate_false_skips_artifact_event() -> None:
    sink = MemoryListSink()
    emitter = GlassboxEmitter(
        repo_id="test-repo",
        access_context=_access_context(),
        sink=sink,
        probe_active_telemetry=False,
    )
    mw = GlassboxFastMCPMiddleware(emitter, node_id="fastmcp_policy_lookup", emit_code_gate=False)

    async def _next(ctx: Any) -> Any:
        _ = ctx
        return {"ok": True}

    await mw(
        _Ctx(method="tools/call", message=_ToolMsg(name="ping", arguments={})),
        _next,
    )
    assert [ev["type"] for ev in sink.events] == [
        "TOOL_CALL_START",
        "TOOL_CALL_ARGS",
        "TOOL_CALL_END",
        "TOOL_CALL_RESULT",
    ]
