"""AG-UI 1.0 GlassboxEmitter, NoOpEmitter, and create_emitter factory (glassbox.v1.1)."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, nullcontext, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Literal, Protocol, Self, runtime_checkable

from ag_ui.core import (
    BaseEvent,
    CustomEvent,
    EventType,
    RunErrorEvent,
    RunFinishedEvent,
    RunStartedEvent,
    StateDeltaEvent,
    StepFinishedEvent,
    StepStartedEvent,
    ToolCallArgsEvent,
    ToolCallEndEvent,
    ToolCallResultEvent,
    ToolCallStartEvent,
)
from pydantic import BaseModel

from src.config import load_runtime_config
from src.contracts.artifacts import (
    ArtifactEmittedPayload,
    EdgeTraversedPayload,
    GlassboxArtifact,
    GuardrailEvaluatedPayload,
    JsonPatchOperation,
    OriginManifestPayload,
    SourceManifestArtifact,
    TopologyDeclaredPayload,
)
from src.contracts.protocols import EventSinkProtocol, ScrubberProtocol
from src.contracts.schemas import (
    AccessContext,
    ArtifactRole,
    DisplayMetaValue,
    GlassboxEventName,
    GlassboxMetadata,
    GlassboxRuntimeConfig,
    GuardrailOutcome,
    LensHint,
    RuleCategory,
    StageType,
    TelemetryPointers,
    TokenUsage,
    TopologySpec,
)
from src.sdk.scrubber import PhiSecretScrubber, ScrubFinding
from src.sdk.sinks import NdjsonSink
from src.sdk.telemetry import resolve_telemetry_pointers

__all__ = [
    "GlassboxEmitter",
    "GlassboxEmitterProtocol",
    "NoOpEmitter",
    "RunContext",
    "StageContext",
    "create_emitter",
]

_DISABLED_ENV_VALUES = frozenset({"0", "false", "no", "off"})


@dataclass(slots=True)
class RunContext:
    """Mutable context yielded by emitter.run(...) for run lifecycle tracking."""

    thread_id: str
    run_id: str
    node_id: str
    stage: StageType
    finish_node_id: str | None = None
    finish_stage: StageType = StageType.SERVING
    result: Any = None
    lineage_keys: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class StageContext:
    """Mutable context yielded by emitter.stage(...) for cyclic step and token tracking."""

    node_id: str
    stage: StageType
    iteration: int
    step_name: str
    lens_hint: LensHint = LensHint.BOTH
    lineage_keys: dict[str, str] = field(default_factory=dict)
    gen_ai_operation: str | None = None
    token_usage: TokenUsage | None = None
    display_meta: dict[str, DisplayMetaValue] = field(default_factory=dict)


@runtime_checkable
class GlassboxEmitterProtocol(Protocol):
    """Structural contract shared by GlassboxEmitter and NoOpEmitter."""

    @contextmanager
    def run(
        self,
        *,
        thread_id: str,
        run_id: str,
        node_id: str = "origin",
        stage: StageType = StageType.ORIGIN,
        finish_node_id: str | None = None,
        finish_stage: StageType = StageType.SERVING,
        result: Any = None,
        lineage_keys: Mapping[str, str] | None = None,
    ) -> Iterator[RunContext]: ...

    @contextmanager
    def stage(
        self,
        *,
        node_id: str,
        stage: StageType,
        step_name: str | None = None,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        gen_ai_operation: str | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
    ) -> Iterator[StageContext]: ...

    def declare_topology(
        self,
        topology: TopologySpec,
        *,
        node_id: str = "origin",
        stage: StageType = StageType.ORIGIN,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]: ...

    def emit_origin_manifest(
        self,
        *,
        artifact_id: str,
        manifest: SourceManifestArtifact,
        node_id: str = "origin",
        stage: StageType = StageType.ORIGIN,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]: ...

    def emit_edge_traversed(
        self,
        *,
        edge_id: str,
        source_node_id: str,
        target_node_id: str,
        stage: StageType,
        node_id: str | None = None,
        iteration: int | None = None,
        condition_label: str | None = None,
        latency_ms: float | None = None,
        payload_display_meta: Mapping[str, DisplayMetaValue] | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]: ...

    def emit_guardrail_evaluated(
        self,
        *,
        gate_id: str,
        gate_name: str,
        verdict: GuardrailOutcome,
        rule_category: RuleCategory,
        business_message: str,
        technical_detail: str,
        node_id: str,
        stage: StageType = StageType.GUARDRAIL,
        evidence_refs: Sequence[str] = (),
        payload_display_meta: Mapping[str, DisplayMetaValue] | None = None,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        latency_ms: float | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]: ...

    def emit_artifact(
        self,
        *,
        artifact_id: str,
        role: ArtifactRole,
        payload: GlassboxArtifact,
        business_caption: str,
        node_id: str,
        stage: StageType,
        dev_notes: str | None = None,
        artifact_display_meta: Mapping[str, DisplayMetaValue] | None = None,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        gen_ai_operation: str | None = None,
        token_usage: TokenUsage | None = None,
        latency_ms: float | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]: ...

    def emit_tool_call_start(
        self,
        *,
        tool_call_id: str,
        tool_call_name: str,
        node_id: str,
        stage: StageType = StageType.AGENT,
        parent_message_id: str | None = None,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        gen_ai_operation: str | None = "execute_tool",
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]: ...

    def emit_tool_call_args(
        self,
        *,
        tool_call_id: str,
        delta: str,
        node_id: str,
        stage: StageType = StageType.AGENT,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        gen_ai_operation: str | None = "execute_tool",
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]: ...

    def emit_tool_call_end(
        self,
        *,
        tool_call_id: str,
        node_id: str,
        stage: StageType = StageType.AGENT,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        gen_ai_operation: str | None = "execute_tool",
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]: ...

    def emit_tool_call_result(
        self,
        *,
        message_id: str,
        tool_call_id: str,
        content: str,
        node_id: str,
        stage: StageType = StageType.AGENT,
        role: Literal["tool"] = "tool",
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        gen_ai_operation: str | None = "execute_tool",
        latency_ms: float | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]: ...

    def emit_state_delta(
        self,
        *,
        delta: Sequence[JsonPatchOperation | Mapping[str, Any]],
        node_id: str,
        stage: StageType = StageType.AGENT,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]: ...

    def emit_event(self, event: BaseEvent) -> dict[str, Any]: ...

    def current_iteration(self, node_id: str) -> int: ...

    def flush(self) -> None: ...

    def close(self) -> None: ...

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...


@runtime_checkable
class _FindingsScrubberProtocol(Protocol):
    def scrub_with_findings(
        self,
        payload: dict[str, Any],
        *,
        strict: bool = True,
    ) -> tuple[dict[str, Any], Sequence[ScrubFinding]]: ...


def _validate_iteration(iteration: int) -> int:
    if isinstance(iteration, bool) or not isinstance(iteration, int) or iteration < 1:
        raise ValueError(f"iteration must be a non-bool integer >= 1 (got {iteration!r}).")
    return iteration


class GlassboxEmitter:
    """Fail-closed AG-UI 1.0 event emitter stamping C1 GlassboxMetadata on every wire event."""

    def __init__(
        self,
        *,
        repo_id: str,
        access_context: AccessContext,
        sink: EventSinkProtocol,
        scrubber: ScrubberProtocol | None = None,
        strict_scrub: bool = True,
        default_lineage_keys: Mapping[str, str] | None = None,
        default_display_meta: Mapping[str, DisplayMetaValue] | None = None,
        runtime_config: GlassboxRuntimeConfig | None = None,
        experiment_id: str = "1",
        phoenix_project: str = "glassbox",
        clock: Callable[[], datetime] | None = None,
        monotonic_clock: Callable[[], float] | None = None,
        probe_active_telemetry: bool = True,
    ) -> None:
        if not repo_id.strip():
            raise ValueError("repo_id must be a non-empty string.")
        self._repo_id: str = repo_id
        self._access_context: AccessContext = access_context
        self._sink: EventSinkProtocol = sink
        self._scrubber: ScrubberProtocol = scrubber if scrubber is not None else PhiSecretScrubber()
        self._strict_scrub: bool = strict_scrub
        self._default_lineage_keys: dict[str, str] = (
            dict(default_lineage_keys) if default_lineage_keys is not None else {}
        )
        self._default_display_meta: dict[str, DisplayMetaValue] = (
            dict(default_display_meta) if default_display_meta is not None else {}
        )
        self._runtime_config: GlassboxRuntimeConfig = (
            runtime_config if runtime_config is not None else load_runtime_config()
        )
        self._experiment_id: str = experiment_id
        self._phoenix_project: str = phoenix_project
        self._clock: Callable[[], datetime] = (
            clock if clock is not None else lambda: datetime.now(UTC)
        )
        self._monotonic_clock: Callable[[], float] = (
            monotonic_clock if monotonic_clock is not None else time.perf_counter
        )
        self._probe_active_telemetry: bool = probe_active_telemetry
        self._node_iterations: dict[str, int] = {}
        self._run_stack: list[RunContext] = []
        self._stage_stack: list[StageContext] = []
        self._in_redaction_warning: bool = False

    def _now_utc(self) -> tuple[datetime, int]:
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("GlassboxEmitter clock must return a timezone-aware UTC datetime.")
        utc_now = now.astimezone(UTC)
        return utc_now, int(utc_now.timestamp() * 1000)

    def _resolve_iteration(self, node_id: str, explicit_iteration: int | None) -> int:
        if explicit_iteration is not None:
            return _validate_iteration(explicit_iteration)
        for stage_ctx in reversed(self._stage_stack):
            if stage_ctx.node_id == node_id:
                return stage_ctx.iteration
        return max(1, self._node_iterations.get(node_id, 1))

    def _merge_lineage_keys(self, lineage_keys: Mapping[str, str] | None) -> dict[str, str]:
        merged = dict(self._default_lineage_keys)
        for run_ctx in self._run_stack:
            merged.update(run_ctx.lineage_keys)
        for stage_ctx in self._stage_stack:
            merged.update(stage_ctx.lineage_keys)
        if lineage_keys is not None:
            merged.update(lineage_keys)
        return merged

    def _merge_display_meta(
        self,
        display_meta: Mapping[str, DisplayMetaValue] | None,
    ) -> dict[str, DisplayMetaValue]:
        merged = dict(self._default_display_meta)
        if display_meta is not None:
            merged.update(display_meta)
        return merged

    def _build_metadata(
        self,
        *,
        node_id: str,
        stage: StageType,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        gen_ai_operation: str | None = None,
        token_usage: TokenUsage | None = None,
        latency_ms: float | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> tuple[GlassboxMetadata, int]:
        utc_now, timestamp_ms = self._now_utc()
        resolved_iter = self._resolve_iteration(node_id, iteration)
        resolved_telemetry = (
            telemetry
            if telemetry is not None
            else resolve_telemetry_pointers(
                gen_ai_operation=gen_ai_operation,
                token_usage=token_usage,
                latency_ms=latency_ms,
                experiment_id=self._experiment_id,
                phoenix_project=self._phoenix_project,
                config=self._runtime_config,
                probe_active_contexts=self._probe_active_telemetry,
            )
        )
        metadata = GlassboxMetadata(
            repo_id=self._repo_id,
            node_id=node_id,
            stage=stage,
            iteration=resolved_iter,
            emitted_at=utc_now,
            lineage_keys=self._merge_lineage_keys(lineage_keys),
            lens_hint=lens_hint,
            access_context=self._access_context,
            telemetry=resolved_telemetry,
            display_meta=self._merge_display_meta(display_meta),
        )
        return metadata, timestamp_ms

    def _extract_metadata(self, event: BaseEvent) -> GlassboxMetadata | None:
        raw_meta = event.metadata
        if isinstance(raw_meta, dict) and "glassbox" in raw_meta:
            try:
                return GlassboxMetadata.model_validate(raw_meta["glassbox"])
            except Exception:
                return None
        return None

    def _emit_redaction_warning(
        self,
        *,
        source_metadata: GlassboxMetadata | None,
        findings: Sequence[ScrubFinding],
    ) -> None:
        self._in_redaction_warning = True
        try:
            utc_now, timestamp_ms = self._now_utc()
            refs = [f"{finding.rule_name}@{finding.json_path}" for finding in findings[:12]]
            payload = GuardrailEvaluatedPayload(
                gate_id="glassbox-sdk-scrubber",
                gate_name="Glassbox SDK PhiSecretScrubber",
                verdict=GuardrailOutcome.WARN,
                rule_category=RuleCategory.PHI_SAFETY,
                business_message=(
                    f"Redacted {len(findings)} sensitive pattern(s) before trace emission."
                ),
                technical_detail="Redacted rules: " + ", ".join(refs),
                evidence_refs=refs,
                display_meta={"finding_count": len(findings), "redacted": True},
            )
            if source_metadata is not None:
                warn_md = GlassboxMetadata(
                    repo_id=source_metadata.repo_id,
                    node_id=source_metadata.node_id,
                    stage=source_metadata.stage,
                    iteration=source_metadata.iteration,
                    emitted_at=utc_now,
                    lineage_keys=dict(source_metadata.lineage_keys),
                    lens_hint=source_metadata.lens_hint,
                    access_context=source_metadata.access_context,
                    telemetry=resolve_telemetry_pointers(
                        experiment_id=self._experiment_id,
                        phoenix_project=self._phoenix_project,
                        config=self._runtime_config,
                        probe_active_contexts=self._probe_active_telemetry,
                    ),
                    display_meta=dict(source_metadata.display_meta),
                )
            else:
                warn_md = GlassboxMetadata(
                    repo_id=self._repo_id,
                    node_id="glassbox_sdk_scrubber",
                    stage=StageType.GUARDRAIL,
                    iteration=1,
                    emitted_at=utc_now,
                    lineage_keys=self._merge_lineage_keys(None),
                    lens_hint=LensHint.BOTH,
                    access_context=self._access_context,
                    telemetry=resolve_telemetry_pointers(
                        experiment_id=self._experiment_id,
                        phoenix_project=self._phoenix_project,
                        config=self._runtime_config,
                        probe_active_contexts=self._probe_active_telemetry,
                    ),
                    display_meta=self._merge_display_meta(None),
                )
            warn_event = CustomEvent(
                name=GlassboxEventName.GUARDRAIL_EVALUATED.value,
                value=payload.model_dump(mode="json", by_alias=True),
                timestamp=timestamp_ms,
                metadata={"glassbox": warn_md.model_dump(mode="json")},
            )
            self._sink.emit(warn_event.model_dump(mode="json", by_alias=True))
        finally:
            self._in_redaction_warning = False

    def _dispatch(
        self,
        event: BaseEvent,
        source_metadata: GlassboxMetadata | None = None,
    ) -> dict[str, Any]:
        event_dict = event.model_dump(mode="json", by_alias=True)
        findings: list[ScrubFinding] = []
        if isinstance(self._scrubber, PhiSecretScrubber):
            scrubbed, findings = self._scrubber.scrub_with_findings(
                event_dict,
                strict=self._strict_scrub,
            )
        elif isinstance(self._scrubber, _FindingsScrubberProtocol):
            scrubbed, raw_findings = self._scrubber.scrub_with_findings(
                event_dict,
                strict=self._strict_scrub,
            )
            findings = list(raw_findings)
        else:
            scrubbed = self._scrubber.scrub_and_validate(
                event_dict,
                strict=self._strict_scrub,
            )

        self._sink.emit(scrubbed)

        if not self._strict_scrub and findings and not self._in_redaction_warning:
            resolved_md = (
                source_metadata if source_metadata is not None else self._extract_metadata(event)
            )
            self._emit_redaction_warning(source_metadata=resolved_md, findings=findings)

        return scrubbed

    @contextmanager
    def run(
        self,
        *,
        thread_id: str,
        run_id: str,
        node_id: str = "origin",
        stage: StageType = StageType.ORIGIN,
        finish_node_id: str | None = None,
        finish_stage: StageType = StageType.SERVING,
        result: Any = None,
        lineage_keys: Mapping[str, str] | None = None,
    ) -> Iterator[RunContext]:
        """Emit RUN_STARTED on entry and RUN_FINISHED (or RUN_ERROR) on exit."""
        ctx = RunContext(
            thread_id=thread_id,
            run_id=run_id,
            node_id=node_id,
            stage=stage,
            finish_node_id=finish_node_id,
            finish_stage=finish_stage,
            result=result,
            lineage_keys=dict(lineage_keys) if lineage_keys is not None else {},
        )
        self._run_stack.append(ctx)
        try:
            start_md, start_ts = self._build_metadata(
                node_id=ctx.node_id,
                stage=ctx.stage,
                iteration=1,
            )
            start_event = RunStartedEvent(
                thread_id=ctx.thread_id,
                run_id=ctx.run_id,
                timestamp=start_ts,
                metadata={"glassbox": start_md.model_dump(mode="json")},
            )
            self._dispatch(start_event, start_md)
        except BaseException:
            self._run_stack.pop()
            raise

        try:
            yield ctx
        except BaseException as exc:
            with suppress(Exception):
                err_node = ctx.finish_node_id or ctx.node_id
                err_md, err_ts = self._build_metadata(
                    node_id=err_node,
                    stage=ctx.finish_stage,
                )
                err_event = RunErrorEvent(
                    message=str(exc) or type(exc).__name__,
                    code=type(exc).__name__,
                    timestamp=err_ts,
                    metadata={"glassbox": err_md.model_dump(mode="json")},
                )
                self._dispatch(err_event, err_md)
            raise
        else:
            fin_node = ctx.finish_node_id or ctx.node_id
            fin_md, fin_ts = self._build_metadata(
                node_id=fin_node,
                stage=ctx.finish_stage,
            )
            fin_event = RunFinishedEvent(
                thread_id=ctx.thread_id,
                run_id=ctx.run_id,
                result=ctx.result,
                timestamp=fin_ts,
                metadata={"glassbox": fin_md.model_dump(mode="json")},
            )
            self._dispatch(fin_event, fin_md)
        finally:
            self._run_stack.pop()

    @contextmanager
    def stage(
        self,
        *,
        node_id: str,
        stage: StageType,
        step_name: str | None = None,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        gen_ai_operation: str | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
    ) -> Iterator[StageContext]:
        """Track monotonic (node_id, iteration) and bracket work with STEP_STARTED/STEP_FINISHED."""
        prev_iter = self._node_iterations.get(node_id, 0)
        if iteration is None:
            resolved_iter = prev_iter + 1
            self._node_iterations[node_id] = resolved_iter
        else:
            resolved_iter = _validate_iteration(iteration)
            self._node_iterations[node_id] = max(prev_iter, resolved_iter)

        resolved_step_name = step_name if step_name is not None else node_id
        ctx = StageContext(
            node_id=node_id,
            stage=stage,
            iteration=resolved_iter,
            step_name=resolved_step_name,
            lens_hint=lens_hint,
            lineage_keys=dict(lineage_keys) if lineage_keys is not None else {},
            gen_ai_operation=gen_ai_operation,
            display_meta=dict(display_meta) if display_meta is not None else {},
        )
        self._stage_stack.append(ctx)
        try:
            start_md, start_ts = self._build_metadata(
                node_id=ctx.node_id,
                stage=ctx.stage,
                iteration=ctx.iteration,
                lens_hint=ctx.lens_hint,
                display_meta=ctx.display_meta,
                gen_ai_operation=ctx.gen_ai_operation,
            )
            start_event = StepStartedEvent(
                step_name=ctx.step_name,
                timestamp=start_ts,
                metadata={"glassbox": start_md.model_dump(mode="json")},
            )
            self._dispatch(start_event, start_md)
            start_mono = self._monotonic_clock()
        except BaseException:
            self._stage_stack.pop()
            raise

        exc_active = False
        try:
            yield ctx
        except BaseException:
            exc_active = True
            raise
        finally:
            self._stage_stack.pop()
            with suppress(Exception) if exc_active else nullcontext():
                elapsed_ms = max(0.0, round((self._monotonic_clock() - start_mono) * 1000.0, 3))
                fin_md, fin_ts = self._build_metadata(
                    node_id=ctx.node_id,
                    stage=ctx.stage,
                    iteration=ctx.iteration,
                    lens_hint=ctx.lens_hint,
                    lineage_keys=ctx.lineage_keys,
                    display_meta=ctx.display_meta,
                    gen_ai_operation=ctx.gen_ai_operation,
                    token_usage=ctx.token_usage,
                    latency_ms=elapsed_ms,
                )
                fin_event = StepFinishedEvent(
                    step_name=ctx.step_name,
                    timestamp=fin_ts,
                    metadata={"glassbox": fin_md.model_dump(mode="json")},
                )
                self._dispatch(fin_event, fin_md)

    def declare_topology(
        self,
        topology: TopologySpec,
        *,
        node_id: str = "origin",
        stage: StageType = StageType.ORIGIN,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        """Emit a C2 glassbox.topology.declared custom event."""
        payload = TopologyDeclaredPayload(topology=topology)
        md, ts_ms = self._build_metadata(
            node_id=node_id,
            stage=stage,
            iteration=iteration,
            lens_hint=lens_hint,
            lineage_keys=lineage_keys,
            display_meta=display_meta,
            telemetry=telemetry,
        )
        event = CustomEvent(
            name=GlassboxEventName.TOPOLOGY_DECLARED.value,
            value=payload.model_dump(mode="json", by_alias=True),
            timestamp=ts_ms,
            metadata={"glassbox": md.model_dump(mode="json")},
        )
        return self._dispatch(event, md)

    def emit_origin_manifest(
        self,
        *,
        artifact_id: str,
        manifest: SourceManifestArtifact,
        node_id: str = "origin",
        stage: StageType = StageType.ORIGIN,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        """Emit a Stage 0 glassbox.origin.manifest custom event."""
        payload = OriginManifestPayload(artifact_id=artifact_id, manifest=manifest)
        md, ts_ms = self._build_metadata(
            node_id=node_id,
            stage=stage,
            iteration=iteration,
            lens_hint=lens_hint,
            lineage_keys=lineage_keys,
            display_meta=display_meta,
            telemetry=telemetry,
        )
        event = CustomEvent(
            name=GlassboxEventName.ORIGIN_MANIFEST.value,
            value=payload.model_dump(mode="json", by_alias=True),
            timestamp=ts_ms,
            metadata={"glassbox": md.model_dump(mode="json")},
        )
        return self._dispatch(event, md)

    def emit_edge_traversed(
        self,
        *,
        edge_id: str,
        source_node_id: str,
        target_node_id: str,
        stage: StageType,
        node_id: str | None = None,
        iteration: int | None = None,
        condition_label: str | None = None,
        latency_ms: float | None = None,
        payload_display_meta: Mapping[str, DisplayMetaValue] | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        """Emit a glassbox.edge.traversed custom event for acyclic or cyclic transitions."""
        resolved_node = node_id if node_id is not None else target_node_id
        resolved_iter = self._resolve_iteration(resolved_node, iteration)
        payload = EdgeTraversedPayload(
            edge_id=edge_id,
            source_node_id=source_node_id,
            target_node_id=target_node_id,
            iteration=resolved_iter,
            condition_label=condition_label,
            latency_ms=latency_ms,
            display_meta=(dict(payload_display_meta) if payload_display_meta is not None else {}),
        )
        md, ts_ms = self._build_metadata(
            node_id=resolved_node,
            stage=stage,
            iteration=resolved_iter,
            lens_hint=lens_hint,
            lineage_keys=lineage_keys,
            display_meta=display_meta,
            latency_ms=latency_ms,
            telemetry=telemetry,
        )
        event = CustomEvent(
            name=GlassboxEventName.EDGE_TRAVERSED.value,
            value=payload.model_dump(mode="json", by_alias=True),
            timestamp=ts_ms,
            metadata={"glassbox": md.model_dump(mode="json")},
        )
        return self._dispatch(event, md)

    def emit_guardrail_evaluated(
        self,
        *,
        gate_id: str,
        gate_name: str,
        verdict: GuardrailOutcome,
        rule_category: RuleCategory,
        business_message: str,
        technical_detail: str,
        node_id: str,
        stage: StageType = StageType.GUARDRAIL,
        evidence_refs: Sequence[str] = (),
        payload_display_meta: Mapping[str, DisplayMetaValue] | None = None,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        latency_ms: float | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        """Emit a glassbox.guardrail.evaluated custom event."""
        payload = GuardrailEvaluatedPayload(
            gate_id=gate_id,
            gate_name=gate_name,
            verdict=verdict,
            rule_category=rule_category,
            business_message=business_message,
            technical_detail=technical_detail,
            evidence_refs=list(evidence_refs),
            display_meta=(dict(payload_display_meta) if payload_display_meta is not None else {}),
        )
        md, ts_ms = self._build_metadata(
            node_id=node_id,
            stage=stage,
            iteration=iteration,
            lens_hint=lens_hint,
            lineage_keys=lineage_keys,
            display_meta=display_meta,
            latency_ms=latency_ms,
            telemetry=telemetry,
        )
        event = CustomEvent(
            name=GlassboxEventName.GUARDRAIL_EVALUATED.value,
            value=payload.model_dump(mode="json", by_alias=True),
            timestamp=ts_ms,
            metadata={"glassbox": md.model_dump(mode="json")},
        )
        return self._dispatch(event, md)

    def emit_artifact(
        self,
        *,
        artifact_id: str,
        role: ArtifactRole,
        payload: GlassboxArtifact,
        business_caption: str,
        node_id: str,
        stage: StageType,
        dev_notes: str | None = None,
        artifact_display_meta: Mapping[str, DisplayMetaValue] | None = None,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        gen_ai_operation: str | None = None,
        token_usage: TokenUsage | None = None,
        latency_ms: float | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        """Emit a glassbox.artifact.emitted custom event wrapping any C3-C7 artifact."""
        envelope = ArtifactEmittedPayload(
            artifact_id=artifact_id,
            role=role,
            artifact_type=payload.artifact_type,
            business_caption=business_caption,
            dev_notes=dev_notes,
            display_meta=(dict(artifact_display_meta) if artifact_display_meta is not None else {}),
            payload=payload,
        )
        md, ts_ms = self._build_metadata(
            node_id=node_id,
            stage=stage,
            iteration=iteration,
            lens_hint=lens_hint,
            lineage_keys=lineage_keys,
            display_meta=display_meta,
            gen_ai_operation=gen_ai_operation,
            token_usage=token_usage,
            latency_ms=latency_ms,
            telemetry=telemetry,
        )
        event = CustomEvent(
            name=GlassboxEventName.ARTIFACT_EMITTED.value,
            value=envelope.model_dump(mode="json", by_alias=True),
            timestamp=ts_ms,
            metadata={"glassbox": md.model_dump(mode="json")},
        )
        return self._dispatch(event, md)

    def emit_tool_call_start(
        self,
        *,
        tool_call_id: str,
        tool_call_name: str,
        node_id: str,
        stage: StageType = StageType.AGENT,
        parent_message_id: str | None = None,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        gen_ai_operation: str | None = "execute_tool",
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        """Emit an AG-UI 1.0 TOOL_CALL_START event."""
        md, ts_ms = self._build_metadata(
            node_id=node_id,
            stage=stage,
            iteration=iteration,
            lens_hint=lens_hint,
            lineage_keys=lineage_keys,
            display_meta=display_meta,
            gen_ai_operation=gen_ai_operation,
            telemetry=telemetry,
        )
        event = ToolCallStartEvent(
            tool_call_id=tool_call_id,
            tool_call_name=tool_call_name,
            parent_message_id=parent_message_id,
            timestamp=ts_ms,
            metadata={"glassbox": md.model_dump(mode="json")},
        )
        return self._dispatch(event, md)

    def emit_tool_call_args(
        self,
        *,
        tool_call_id: str,
        delta: str,
        node_id: str,
        stage: StageType = StageType.AGENT,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        gen_ai_operation: str | None = "execute_tool",
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        """Emit an AG-UI 1.0 TOOL_CALL_ARGS event."""
        md, ts_ms = self._build_metadata(
            node_id=node_id,
            stage=stage,
            iteration=iteration,
            lens_hint=lens_hint,
            lineage_keys=lineage_keys,
            display_meta=display_meta,
            gen_ai_operation=gen_ai_operation,
            telemetry=telemetry,
        )
        event = ToolCallArgsEvent(
            tool_call_id=tool_call_id,
            delta=delta,
            timestamp=ts_ms,
            metadata={"glassbox": md.model_dump(mode="json")},
        )
        return self._dispatch(event, md)

    def emit_tool_call_end(
        self,
        *,
        tool_call_id: str,
        node_id: str,
        stage: StageType = StageType.AGENT,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        gen_ai_operation: str | None = "execute_tool",
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        """Emit an AG-UI 1.0 TOOL_CALL_END event."""
        md, ts_ms = self._build_metadata(
            node_id=node_id,
            stage=stage,
            iteration=iteration,
            lens_hint=lens_hint,
            lineage_keys=lineage_keys,
            display_meta=display_meta,
            gen_ai_operation=gen_ai_operation,
            telemetry=telemetry,
        )
        event = ToolCallEndEvent(
            tool_call_id=tool_call_id,
            timestamp=ts_ms,
            metadata={"glassbox": md.model_dump(mode="json")},
        )
        return self._dispatch(event, md)

    def emit_tool_call_result(
        self,
        *,
        message_id: str,
        tool_call_id: str,
        content: str,
        node_id: str,
        stage: StageType = StageType.AGENT,
        role: Literal["tool"] = "tool",
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        gen_ai_operation: str | None = "execute_tool",
        latency_ms: float | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        """Emit an AG-UI 1.0 TOOL_CALL_RESULT event."""
        md, ts_ms = self._build_metadata(
            node_id=node_id,
            stage=stage,
            iteration=iteration,
            lens_hint=lens_hint,
            lineage_keys=lineage_keys,
            display_meta=display_meta,
            gen_ai_operation=gen_ai_operation,
            latency_ms=latency_ms,
            telemetry=telemetry,
        )
        event = ToolCallResultEvent(
            message_id=message_id,
            tool_call_id=tool_call_id,
            content=content,
            role=role,
            timestamp=ts_ms,
            metadata={"glassbox": md.model_dump(mode="json")},
        )
        return self._dispatch(event, md)

    def emit_state_delta(
        self,
        *,
        delta: Sequence[JsonPatchOperation | Mapping[str, Any]],
        node_id: str,
        stage: StageType = StageType.AGENT,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        """Normalize RFC 6902 operations with 'from' alias and emit AG-UI STATE_DELTA."""
        normalized_ops = [
            JsonPatchOperation.model_validate(op).model_dump(mode="json", by_alias=True)
            for op in delta
        ]
        md, ts_ms = self._build_metadata(
            node_id=node_id,
            stage=stage,
            iteration=iteration,
            lens_hint=lens_hint,
            lineage_keys=lineage_keys,
            display_meta=display_meta,
            telemetry=telemetry,
        )
        event = StateDeltaEvent.model_validate(
            {
                "type": EventType.STATE_DELTA.value,
                "timestamp": ts_ms,
                "metadata": {"glassbox": md.model_dump(mode="json")},
                "delta": normalized_ops,
            }
        )
        return self._dispatch(event, md)

    def emit_event(self, event: BaseEvent) -> dict[str, Any]:
        """Validate C1 metadata (and RFC 6902 ops on StateDeltaEvent), scrub, and emit."""
        raw_meta = event.metadata
        if not isinstance(raw_meta, Mapping) or "glassbox" not in raw_meta:
            raise ValueError(
                "BaseEvent passed to emit_event() must include a mapping metadata "
                "containing a valid 'glassbox' C1 GlassboxMetadata payload."
            )
        validated_md = GlassboxMetadata.model_validate(raw_meta["glassbox"])
        normalized_meta: dict[str, Any] = dict(raw_meta)
        normalized_meta["glassbox"] = validated_md.model_dump(mode="json")

        event_to_emit: BaseEvent
        if isinstance(event, StateDeltaEvent):
            if not isinstance(event.delta, Sequence) or isinstance(event.delta, (str, bytes)):
                raise ValueError("StateDeltaEvent.delta must be a sequence of RFC 6902 operations.")
            normalized_ops: list[dict[str, Any]] = []
            for op in event.delta:
                candidate = (
                    op.model_dump(mode="json", by_alias=True) if isinstance(op, BaseModel) else op
                )
                normalized_ops.append(
                    JsonPatchOperation.model_validate(candidate).model_dump(
                        mode="json",
                        by_alias=True,
                    )
                )
            base_payload = event.model_dump(
                mode="json",
                by_alias=True,
                exclude={"delta", "metadata"},
            )
            base_payload["metadata"] = normalized_meta
            base_payload["delta"] = normalized_ops
            event_to_emit = StateDeltaEvent.model_validate(base_payload)
        else:
            event_to_emit = event.model_copy(update={"metadata": normalized_meta})

        return self._dispatch(event_to_emit, validated_md)

    def current_iteration(self, node_id: str) -> int:
        """Return the highest iteration recorded for node_id (0 if not yet entered)."""
        return self._node_iterations.get(node_id, 0)

    def flush(self) -> None:
        """Flush the underlying sink."""
        self._sink.flush()

    def close(self) -> None:
        """Close the underlying sink."""
        self._sink.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


class NoOpEmitter:
    """Zero-overhead emitter performing zero serialization, zero scrubbing, and zero I/O."""

    def __init__(self) -> None:
        self._node_iterations: dict[str, int] = {}

    @contextmanager
    def run(
        self,
        *,
        thread_id: str,
        run_id: str,
        node_id: str = "origin",
        stage: StageType = StageType.ORIGIN,
        finish_node_id: str | None = None,
        finish_stage: StageType = StageType.SERVING,
        result: Any = None,
        lineage_keys: Mapping[str, str] | None = None,
    ) -> Iterator[RunContext]:
        yield RunContext(
            thread_id=thread_id,
            run_id=run_id,
            node_id=node_id,
            stage=stage,
            finish_node_id=finish_node_id,
            finish_stage=finish_stage,
            result=result,
            lineage_keys=dict(lineage_keys) if lineage_keys is not None else {},
        )

    @contextmanager
    def stage(
        self,
        *,
        node_id: str,
        stage: StageType,
        step_name: str | None = None,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        gen_ai_operation: str | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
    ) -> Iterator[StageContext]:
        prev_iter = self._node_iterations.get(node_id, 0)
        if iteration is None:
            resolved_iter = prev_iter + 1
            self._node_iterations[node_id] = resolved_iter
        else:
            resolved_iter = _validate_iteration(iteration)
            self._node_iterations[node_id] = max(prev_iter, resolved_iter)
        yield StageContext(
            node_id=node_id,
            stage=stage,
            iteration=resolved_iter,
            step_name=step_name if step_name is not None else node_id,
            lens_hint=lens_hint,
            lineage_keys=dict(lineage_keys) if lineage_keys is not None else {},
            gen_ai_operation=gen_ai_operation,
            display_meta=dict(display_meta) if display_meta is not None else {},
        )

    def declare_topology(
        self,
        topology: TopologySpec,
        *,
        node_id: str = "origin",
        stage: StageType = StageType.ORIGIN,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        return {}

    def emit_origin_manifest(
        self,
        *,
        artifact_id: str,
        manifest: SourceManifestArtifact,
        node_id: str = "origin",
        stage: StageType = StageType.ORIGIN,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        return {}

    def emit_edge_traversed(
        self,
        *,
        edge_id: str,
        source_node_id: str,
        target_node_id: str,
        stage: StageType,
        node_id: str | None = None,
        iteration: int | None = None,
        condition_label: str | None = None,
        latency_ms: float | None = None,
        payload_display_meta: Mapping[str, DisplayMetaValue] | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        return {}

    def emit_guardrail_evaluated(
        self,
        *,
        gate_id: str,
        gate_name: str,
        verdict: GuardrailOutcome,
        rule_category: RuleCategory,
        business_message: str,
        technical_detail: str,
        node_id: str,
        stage: StageType = StageType.GUARDRAIL,
        evidence_refs: Sequence[str] = (),
        payload_display_meta: Mapping[str, DisplayMetaValue] | None = None,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        latency_ms: float | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        return {}

    def emit_artifact(
        self,
        *,
        artifact_id: str,
        role: ArtifactRole,
        payload: GlassboxArtifact,
        business_caption: str,
        node_id: str,
        stage: StageType,
        dev_notes: str | None = None,
        artifact_display_meta: Mapping[str, DisplayMetaValue] | None = None,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        gen_ai_operation: str | None = None,
        token_usage: TokenUsage | None = None,
        latency_ms: float | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        return {}

    def emit_tool_call_start(
        self,
        *,
        tool_call_id: str,
        tool_call_name: str,
        node_id: str,
        stage: StageType = StageType.AGENT,
        parent_message_id: str | None = None,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        gen_ai_operation: str | None = "execute_tool",
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        return {}

    def emit_tool_call_args(
        self,
        *,
        tool_call_id: str,
        delta: str,
        node_id: str,
        stage: StageType = StageType.AGENT,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        gen_ai_operation: str | None = "execute_tool",
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        return {}

    def emit_tool_call_end(
        self,
        *,
        tool_call_id: str,
        node_id: str,
        stage: StageType = StageType.AGENT,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        gen_ai_operation: str | None = "execute_tool",
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        return {}

    def emit_tool_call_result(
        self,
        *,
        message_id: str,
        tool_call_id: str,
        content: str,
        node_id: str,
        stage: StageType = StageType.AGENT,
        role: Literal["tool"] = "tool",
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        gen_ai_operation: str | None = "execute_tool",
        latency_ms: float | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        return {}

    def emit_state_delta(
        self,
        *,
        delta: Sequence[JsonPatchOperation | Mapping[str, Any]],
        node_id: str,
        stage: StageType = StageType.AGENT,
        iteration: int | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
        display_meta: Mapping[str, DisplayMetaValue] | None = None,
        telemetry: TelemetryPointers | None = None,
    ) -> dict[str, Any]:
        return {}

    def emit_event(self, event: BaseEvent) -> dict[str, Any]:
        return {}

    def current_iteration(self, node_id: str) -> int:
        return self._node_iterations.get(node_id, 0)

    def flush(self) -> None:
        return None

    def close(self) -> None:
        return None

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


def create_emitter(
    *,
    repo_id: str,
    access_context: AccessContext,
    sink: EventSinkProtocol | Callable[[], EventSinkProtocol] | None = None,
    output_path: Path | str | None = None,
    enabled: bool | None = None,
    scrubber: ScrubberProtocol | None = None,
    strict_scrub: bool = True,
    default_lineage_keys: Mapping[str, str] | None = None,
    default_display_meta: Mapping[str, DisplayMetaValue] | None = None,
    runtime_config: GlassboxRuntimeConfig | None = None,
    experiment_id: str = "1",
    phoenix_project: str = "glassbox",
    clock: Callable[[], datetime] | None = None,
    monotonic_clock: Callable[[], float] | None = None,
    probe_active_telemetry: bool = True,
    max_bytes: int | None = None,
    mode: Literal["w", "a"] = "w",
    flush_each: bool = True,
) -> GlassboxEmitterProtocol:
    """Create a GlassboxEmitter or zero-I/O NoOpEmitter based on enabled / GLASSBOX_ENABLED."""
    if enabled is None:
        is_enabled = (
            os.environ.get("GLASSBOX_ENABLED", "true").strip().lower() not in _DISABLED_ENV_VALUES
        )
    else:
        is_enabled = bool(enabled)

    if not is_enabled:
        return NoOpEmitter()

    if sink is not None and output_path is not None:
        raise ValueError("Specify either 'sink' or 'output_path', not both.")

    if sink is not None:
        resolved_sink = sink() if callable(sink) else sink
    elif output_path is not None:
        effective_max = (
            max_bytes
            if max_bytes is not None
            else (runtime_config.max_bundle_bytes if runtime_config is not None else None)
        )
        resolved_sink = NdjsonSink(
            output_path,
            max_bytes=effective_max,
            mode=mode,
            flush_each=flush_each,
        )
    else:
        raise ValueError("An enabled emitter requires either 'sink' or 'output_path'.")

    return GlassboxEmitter(
        repo_id=repo_id,
        access_context=access_context,
        sink=resolved_sink,
        scrubber=scrubber,
        strict_scrub=strict_scrub,
        default_lineage_keys=default_lineage_keys,
        default_display_meta=default_display_meta,
        runtime_config=runtime_config,
        experiment_id=experiment_id,
        phoenix_project=phoenix_project,
        clock=clock,
        monotonic_clock=monotonic_clock,
        probe_active_telemetry=probe_active_telemetry,
    )
