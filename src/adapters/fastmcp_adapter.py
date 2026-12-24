"""FastMCP 2.x tool-call middleware emitting AG-UI TOOL_CALL_* events and C5 CodeGateArtifact."""

from __future__ import annotations

import importlib
import json
import math
import time
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from src.contracts.artifacts import (
    AstCheckResult,
    CheckSeverity,
    CodeGateArtifact,
    CodeLanguage,
    ExecutionStatus,
    ExecutionSummary,
    OperatorHighlight,
)
from src.contracts.schemas import ArtifactRole, StageType
from src.sdk.budget import trim_text_with_meta
from src.sdk.emitter import GlassboxEmitterProtocol
from src.sdk.scrubber import PhiSecretScrubber

__all__ = [
    "GlassboxFastMCPMiddleware",
    "register_glassbox_middleware",
]


def _resolve_middleware_base() -> type[Any]:
    """Lazily resolve fastmcp.server.middleware.Middleware without hard dependency."""
    try:
        mod = importlib.import_module("fastmcp.server.middleware")
    except Exception:
        return object

    middleware_cls = getattr(mod, "Middleware", None)
    return middleware_cls if isinstance(middleware_cls, type) else object


if TYPE_CHECKING:
    _MiddlewareBase: type[Any] = object
else:
    _MiddlewareBase = _resolve_middleware_base()


def _to_json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return str(value)
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        if value.tzinfo is not None and value.utcoffset() is not None:
            return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, BaseModel):
        return _to_json_safe(value.model_dump(mode="json", by_alias=True))
    if isinstance(value, Mapping):
        return {str(k): _to_json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_json_safe(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return [_to_json_safe(item) for item in sorted(value, key=repr)]
    if hasattr(value, "structured_content") and value.structured_content is not None:
        return _to_json_safe(value.structured_content)
    if hasattr(value, "content") and value.content is not None:
        return _to_json_safe(value.content)
    if hasattr(value, "text") and isinstance(value.text, str):
        return value.text
    return str(value)


def _extract_method(context: Any) -> str | None:
    if isinstance(context, Mapping):
        raw = context.get("method")
        return str(raw) if raw is not None else None
    raw_attr = getattr(context, "method", None)
    return str(raw_attr) if raw_attr is not None else None


def _extract_tool_call(context: Any) -> tuple[str, Any]:
    message = (
        context.get("message")
        if isinstance(context, Mapping)
        else getattr(context, "message", None)
    )
    target = message if message is not None else context

    if isinstance(target, Mapping):
        raw_name = target.get("name") or target.get("tool_name") or "unknown_tool"
        raw_args = target.get("arguments")
    else:
        raw_name = (
            getattr(target, "name", None) or getattr(target, "tool_name", None) or "unknown_tool"
        )
        raw_args = getattr(target, "arguments", None)

    tool_name = str(raw_name).strip() or "unknown_tool"
    return tool_name, raw_args


def _infer_rows_affected(result: Any) -> int | None:
    if isinstance(result, list):
        return len(result)
    if isinstance(result, Mapping):
        for key in ("rows", "notes", "criteria", "items", "records"):
            val = result.get(key)
            if isinstance(val, list):
                return len(val)
        return 1
    return None


class GlassboxFastMCPMiddleware(_MiddlewareBase):
    """FastMCP middleware emitting TOOL_CALL_START/ARGS/END/RESULT and C5 CodeGateArtifact."""

    def __init__(
        self,
        emitter: GlassboxEmitterProtocol,
        *,
        node_id: str = "fastmcp_tool_call",
        stage: StageType = StageType.AGENT,
        engine_label: str = "FastMCP 2.x (read-only)",
        emit_code_gate: bool = True,
        max_payload_chars: int = 8_192,
        lineage_keys: Mapping[str, str] | None = None,
        scrubber: PhiSecretScrubber | None = None,
        monotonic_clock: Callable[[], float] | None = None,
    ) -> None:
        if not node_id.strip():
            raise ValueError("node_id must be a non-empty string.")
        if not engine_label.strip():
            raise ValueError("engine_label must be a non-empty string.")
        if (
            isinstance(max_payload_chars, bool)
            or not isinstance(max_payload_chars, int)
            or max_payload_chars < 64
        ):
            raise ValueError(
                f"max_payload_chars must be an integer >= 64 (got {max_payload_chars!r})."
            )

        self._emitter: GlassboxEmitterProtocol = emitter
        self._node_id: str = node_id
        self._stage: StageType = stage
        self._engine_label: str = engine_label
        self._emit_code_gate: bool = emit_code_gate
        self._max_payload_chars: int = max_payload_chars
        self._lineage_keys: dict[str, str] | None = (
            dict(lineage_keys) if lineage_keys is not None else None
        )
        self._scrubber: PhiSecretScrubber = (
            scrubber if scrubber is not None else PhiSecretScrubber()
        )
        self._monotonic_clock: Callable[[], float] = (
            monotonic_clock if monotonic_clock is not None else time.perf_counter
        )
        self._call_counter: int = 0

    async def __call__(
        self,
        context: Any,
        call_next: Callable[[Any], Awaitable[Any]],
    ) -> Any:
        """FastMCP middleware dispatch entrypoint routing tools/call to on_call_tool."""
        if _extract_method(context) == "tools/call":
            return await self.on_call_tool(context, call_next)
        return await call_next(context)

    async def on_call_tool(
        self,
        context: Any,
        call_next: Callable[[Any], Awaitable[Any]],
    ) -> Any:
        """Intercept FastMCP tool execution and emit AG-UI tool events + C5 CodeGateArtifact."""
        self._call_counter += 1
        seq = self._call_counter
        tool_call_id = f"tc-mcp-{seq:03d}"
        message_id = f"msg-tool-res-{seq:03d}"
        artifact_id = f"art-mcp-codegate-{seq:03d}"

        tool_name, raw_arguments = _extract_tool_call(context)
        schema_valid = raw_arguments is None or isinstance(raw_arguments, (Mapping, BaseModel))
        if raw_arguments is None:
            normalized_args: dict[str, Any] = {}
        elif isinstance(raw_arguments, (BaseModel, Mapping)):
            normalized_args = _to_json_safe(raw_arguments)
        else:
            normalized_args = {"value": _to_json_safe(raw_arguments)}

        scrubbed_args, arg_findings = self._scrubber.scrub_with_findings(
            normalized_args,
            strict=False,
        )
        args_redacted = bool(arg_findings)
        raw_args_json = json.dumps(scrubbed_args, indent=2, sort_keys=True, ensure_ascii=False)
        scrubbed_args_json, args_meta = trim_text_with_meta(
            raw_args_json,
            max_chars=self._max_payload_chars,
        )
        line_count = max(1, len(scrubbed_args_json.splitlines()))

        self._emitter.emit_tool_call_start(
            tool_call_id=tool_call_id,
            tool_call_name=tool_name,
            node_id=self._node_id,
            stage=self._stage,
            lineage_keys=self._lineage_keys,
            display_meta={"tool_name": tool_name, **args_meta},
        )
        self._emitter.emit_tool_call_args(
            tool_call_id=tool_call_id,
            delta=scrubbed_args_json,
            node_id=self._node_id,
            stage=self._stage,
            lineage_keys=self._lineage_keys,
        )

        start_mono = self._monotonic_clock()
        try:
            result = await call_next(context)
        except BaseException as exc:
            latency_ms = max(0.0, round((self._monotonic_clock() - start_mono) * 1000.0, 3))
            scrubbed_err_map, _ = self._scrubber.scrub_with_findings(
                {"error_type": type(exc).__name__, "detail": str(exc)},
                strict=False,
            )
            err_json_raw = json.dumps(scrubbed_err_map, sort_keys=True, ensure_ascii=False)
            err_content, err_meta = trim_text_with_meta(
                err_json_raw,
                max_chars=self._max_payload_chars,
            )

            self._emitter.emit_tool_call_end(
                tool_call_id=tool_call_id,
                node_id=self._node_id,
                stage=self._stage,
                lineage_keys=self._lineage_keys,
            )
            self._emitter.emit_tool_call_result(
                message_id=message_id,
                tool_call_id=tool_call_id,
                content=err_content,
                node_id=self._node_id,
                stage=self._stage,
                lineage_keys=self._lineage_keys,
                latency_ms=latency_ms,
                display_meta={"error": True, **err_meta},
            )

            if self._emit_code_gate:
                blocked_gate = CodeGateArtifact(
                    language=CodeLanguage.JSON_TOOL,
                    code_text=scrubbed_args_json,
                    ast_checks=[
                        AstCheckResult(
                            check_id="mcp-ast-01",
                            rule_name="fastmcp_read_only_schema",
                            passed=schema_valid,
                            severity=CheckSeverity.INFO if schema_valid else CheckSeverity.WARN,
                            message=(
                                "FastMCP tool payload conforms to structured argument mapping."
                                if schema_valid
                                else "FastMCP tool arguments required wrapper normalization."
                            ),
                        ),
                        AstCheckResult(
                            check_id="mcp-ast-02",
                            rule_name="zero_phi_in_tool_args",
                            passed=not args_redacted,
                            severity=CheckSeverity.INFO
                            if not args_redacted
                            else CheckSeverity.WARN,
                            message=(
                                "Zero sensitive tokens or PHI patterns detected in tool arguments."
                                if not args_redacted
                                else (
                                    f"Redacted {len(arg_findings)} sensitive pattern(s) "
                                    "in tool arguments."
                                )
                            ),
                        ),
                        AstCheckResult(
                            check_id="mcp-exec-03",
                            rule_name="fastmcp_tool_execution",
                            passed=False,
                            severity=CheckSeverity.ERROR,
                            message=f"Tool invocation failed with {type(exc).__name__}.",
                        ),
                    ],
                    operator_highlights=[
                        OperatorHighlight(
                            line_start=1,
                            line_end=line_count,
                            operator=tool_name,
                            note=(
                                f"Blocked/failed FastMCP tool '{tool_name}' ({type(exc).__name__})."
                            ),
                            severity=CheckSeverity.ERROR,
                        )
                    ],
                    execution_summary=ExecutionSummary(
                        status=ExecutionStatus.BLOCKED,
                        engine=self._engine_label,
                        summary=(
                            f"FastMCP tool {tool_name} raised {type(exc).__name__} "
                            f"after {latency_ms:.1f} ms."
                        ),
                        duration_ms=latency_ms,
                    ),
                )
                self._emitter.emit_artifact(
                    artifact_id=artifact_id,
                    role=ArtifactRole.INTERMEDIATE,
                    payload=blocked_gate,
                    business_caption=f"FastMCP tool '{tool_name}' failed ({type(exc).__name__}).",
                    dev_notes=f"Blocked CodeGateArtifact recorded after {latency_ms:.1f} ms.",
                    node_id=self._node_id,
                    stage=self._stage,
                    lineage_keys=self._lineage_keys,
                    latency_ms=latency_ms,
                    artifact_display_meta={
                        "tool_name": tool_name,
                        "status": ExecutionStatus.BLOCKED.value,
                        "redacted": args_redacted,
                    },
                )
            raise

        latency_ms = max(0.0, round((self._monotonic_clock() - start_mono) * 1000.0, 3))
        self._emitter.emit_tool_call_end(
            tool_call_id=tool_call_id,
            node_id=self._node_id,
            stage=self._stage,
            lineage_keys=self._lineage_keys,
        )

        json_safe_result = _to_json_safe(result)
        scrubbed_res_wrap, res_findings = self._scrubber.scrub_with_findings(
            {"result": json_safe_result},
            strict=False,
        )
        scrubbed_result = scrubbed_res_wrap["result"]
        if isinstance(scrubbed_result, str):
            raw_result_str = scrubbed_result
        else:
            raw_result_str = json.dumps(scrubbed_result, sort_keys=True, ensure_ascii=False)
        result_text, result_meta = trim_text_with_meta(
            raw_result_str,
            max_chars=self._max_payload_chars,
        )

        any_redacted = args_redacted or bool(res_findings)
        self._emitter.emit_tool_call_result(
            message_id=message_id,
            tool_call_id=tool_call_id,
            content=result_text,
            node_id=self._node_id,
            stage=self._stage,
            lineage_keys=self._lineage_keys,
            latency_ms=latency_ms,
            display_meta={"redacted": any_redacted, **result_meta},
        )

        if self._emit_code_gate:
            status = ExecutionStatus.WARNING if any_redacted else ExecutionStatus.PASSED
            code_gate = CodeGateArtifact(
                language=CodeLanguage.JSON_TOOL,
                code_text=scrubbed_args_json,
                ast_checks=[
                    AstCheckResult(
                        check_id="mcp-ast-01",
                        rule_name="fastmcp_read_only_schema",
                        passed=schema_valid,
                        severity=CheckSeverity.INFO if schema_valid else CheckSeverity.WARN,
                        message=(
                            "FastMCP tool payload conforms to read-only argument schema."
                            if schema_valid
                            else "FastMCP tool arguments required wrapper normalization."
                        ),
                    ),
                    AstCheckResult(
                        check_id="mcp-ast-02",
                        rule_name="zero_phi_in_tool_args",
                        passed=not any_redacted,
                        severity=CheckSeverity.INFO if not any_redacted else CheckSeverity.WARN,
                        message=(
                            "Zero sensitive tokens or PHI patterns detected in tool payload."
                            if not any_redacted
                            else (
                                f"Redacted {len(arg_findings) + len(res_findings)} sensitive "
                                "pattern(s) across tool arguments/result."
                            )
                        ),
                    ),
                ],
                operator_highlights=[
                    OperatorHighlight(
                        line_start=1,
                        line_end=line_count,
                        operator=tool_name,
                        note=f"Executed FastMCP tool '{tool_name}' in {latency_ms:.1f} ms.",
                        severity=CheckSeverity.INFO if not any_redacted else CheckSeverity.WARN,
                    )
                ],
                execution_summary=ExecutionSummary(
                    status=status,
                    engine=self._engine_label,
                    summary=(
                        f"Resolved {tool_name} in {latency_ms:.1f} ms"
                        + (" (sensitive patterns redacted)." if any_redacted else ".")
                    ),
                    duration_ms=latency_ms,
                    rows_affected=_infer_rows_affected(json_safe_result),
                ),
            )
            self._emitter.emit_artifact(
                artifact_id=artifact_id,
                role=ArtifactRole.INTERMEDIATE,
                payload=code_gate,
                business_caption=(
                    f"Validated read-only FastMCP tool call '{tool_name}' ({status.value})."
                ),
                dev_notes=(f"FastMCP middleware intercepted {tool_name}; redacted={any_redacted}."),
                node_id=self._node_id,
                stage=self._stage,
                lineage_keys=self._lineage_keys,
                latency_ms=latency_ms,
                artifact_display_meta={
                    "tool_name": tool_name,
                    "status": status.value,
                    "redacted": any_redacted,
                    **args_meta,
                },
            )

        return result


def register_glassbox_middleware(
    mcp_server: Any,
    emitter: GlassboxEmitterProtocol,
    **kwargs: Any,
) -> GlassboxFastMCPMiddleware:
    """Register GlassboxFastMCPMiddleware on a FastMCP server in a single line."""
    add_middleware = getattr(mcp_server, "add_middleware", None)
    if not callable(add_middleware):
        raise TypeError("mcp_server must provide a callable add_middleware(middleware) method.")
    middleware = GlassboxFastMCPMiddleware(emitter, **kwargs)
    add_middleware(middleware)
    return middleware
