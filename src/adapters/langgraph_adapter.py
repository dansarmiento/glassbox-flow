"""LangGraph v2 astream_events adapter with cyclic iteration and HITL interrupt/resume."""

from __future__ import annotations

import copy
import importlib
import math
import time
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Final, Literal, Protocol, runtime_checkable

import jsonpatch
from pydantic import BaseModel, TypeAdapter

from src.contracts.artifacts import (
    GlassboxArtifact,
    HitlAction,
    HitlDecisionArtifact,
    HitlDisposition,
    HitlResolution,
    JsonPatchOperation,
    JsonStateArtifact,
)
from src.contracts.schemas import (
    ArtifactRole,
    DisplayMetaValue,
    GuardrailOutcome,
    LensHint,
    NodeKind,
    RuleCategory,
    StageType,
    TokenUsage,
    TopologyEdge,
    TopologyNode,
    TopologySpec,
)
from src.sdk.emitter import GlassboxEmitterProtocol, RunContext, StageContext
from src.sdk.scrubber import PhiSecretScrubber

__all__ = [
    "CompiledGraphProtocol",
    "HitlResponderProtocol",
    "LangGraphGlassboxAdapter",
    "ResumeCommand",
    "build_langgraph_resume_command",
]

_ARTIFACT_ADAPTER: Final[TypeAdapter[Any]] = TypeAdapter(GlassboxArtifact)
_DEFAULT_HITL_ACTIONS: Final[tuple[HitlAction, ...]] = (
    HitlAction.APPROVE,
    HitlAction.REQUEST_MORE_INFO,
    HitlAction.ESCALATE_CLINICAL_DIRECTOR,
    HitlAction.HUMAN_DENY_WITH_RATIONALE,
)


@dataclass(frozen=True, slots=True)
class ResumeCommand:
    """Fallback resume command mirroring langgraph.types.Command(resume=...)."""

    resume: Any


@runtime_checkable
class CompiledGraphProtocol(Protocol):
    """Structural protocol matching a compiled LangGraph runnable supporting v2 event streams."""

    def astream_events(
        self,
        input: Any,
        config: Mapping[str, Any] | None = None,
        *,
        version: Literal["v2"] = "v2",
    ) -> AsyncIterator[Mapping[str, Any]]: ...


@runtime_checkable
class HitlResponderProtocol(Protocol):
    """Async callback resolving a paused HitlDecisionArtifact into a human HitlResolution."""

    async def __call__(
        self,
        artifact: HitlDecisionArtifact,
        artifact_id: str,
        /,
    ) -> HitlResolution: ...


@dataclass(slots=True)
class _ActiveNodeStep:
    node_id: str
    stage: StageType
    iteration: int
    stage_cm: AbstractContextManager[StageContext]
    stage_ctx: StageContext
    started_mono: float
    nesting_depth: int = 0


def build_langgraph_resume_command(resume_value: Any) -> Any:
    """Build langgraph.types.Command(resume=...) lazily, falling back to ResumeCommand."""
    try:
        lg_types = importlib.import_module("langgraph.types")
    except Exception:
        return ResumeCommand(resume=resume_value)

    command_cls = getattr(lg_types, "Command", None)
    if callable(command_cls):
        return command_cls(resume=resume_value)
    return ResumeCommand(resume=resume_value)


def _to_json_safe(value: Any) -> Any:
    """Recursively convert arbitrary Python/Pydantic state into finite JSON-safe values."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ValueError("Non-finite float value is forbidden in LangGraph state.")
        return value
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("Non-finite Decimal value is forbidden in LangGraph state.")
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
    return str(value)


def _extract_non_neg_int(mapping: Mapping[str, Any], *keys: str) -> int | None:
    for key in keys:
        raw = mapping.get(key)
        if not isinstance(raw, bool) and isinstance(raw, int) and raw >= 0:
            return raw
    return None


def _read_attr_or_key(obj: Any, key: str) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(key)
    return getattr(obj, key, None)


def _extract_token_usage(output: Any) -> TokenUsage | None:
    """Extract LLM TokenUsage from LangChain/LangGraph on_chat_model_end output payloads."""
    if output is None:
        return None

    candidates: list[Any] = []
    usage_meta = _read_attr_or_key(output, "usage_metadata")
    if usage_meta is not None:
        candidates.append(usage_meta)

    resp_meta = _read_attr_or_key(output, "response_metadata")
    if resp_meta is not None:
        for sub_key in ("token_usage", "usage", "usage_metadata"):
            sub = _read_attr_or_key(resp_meta, sub_key)
            if sub is not None:
                candidates.append(sub)

    llm_output = _read_attr_or_key(output, "llm_output")
    if llm_output is not None:
        for sub_key in ("token_usage", "usage"):
            sub = _read_attr_or_key(llm_output, sub_key)
            if sub is not None:
                candidates.append(sub)

    generations = _read_attr_or_key(output, "generations")
    if isinstance(generations, (list, tuple)) and generations:
        first_batch = generations[0]
        if isinstance(first_batch, (list, tuple)) and first_batch:
            gen_msg = _read_attr_or_key(first_batch[0], "message")
            if gen_msg is not None:
                gen_usage = _read_attr_or_key(gen_msg, "usage_metadata")
                if gen_usage is not None:
                    candidates.append(gen_usage)

    for candidate in candidates:
        if isinstance(candidate, BaseModel):
            cand_dict: Mapping[str, Any] = candidate.model_dump(mode="python")
        elif isinstance(candidate, Mapping):
            cand_dict = candidate
        else:
            continue

        prompt_toks = _extract_non_neg_int(cand_dict, "prompt_tokens", "input_tokens")
        completion_toks = _extract_non_neg_int(cand_dict, "completion_tokens", "output_tokens")
        total_toks = _extract_non_neg_int(cand_dict, "total_tokens")
        if prompt_toks is None and completion_toks is None and total_toks is None:
            continue

        resolved_prompt = prompt_toks or 0
        resolved_completion = completion_toks or 0
        resolved_total = max(total_toks or 0, resolved_prompt + resolved_completion)
        return TokenUsage(
            prompt_tokens=resolved_prompt,
            completion_tokens=resolved_completion,
            total_tokens=resolved_total,
        )
    return None


def _merge_token_usage(existing: TokenUsage | None, incoming: TokenUsage) -> TokenUsage:
    if existing is None:
        return incoming
    return TokenUsage(
        prompt_tokens=existing.prompt_tokens + incoming.prompt_tokens,
        completion_tokens=existing.completion_tokens + incoming.completion_tokens,
        total_tokens=existing.total_tokens + incoming.total_tokens,
    )


def _extract_changed_keys(ops: list[JsonPatchOperation]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for op in ops:
        segments = op.path.lstrip("/").split("/", 1)
        key = segments[0] if segments and segments[0] else "root"
        if key not in seen:
            seen.add(key)
            ordered.append(key)
    return ordered or ["state"]


def _unwrap_interrupt_payload(raw_interrupt: Any) -> Any:
    current: Any = raw_interrupt
    if isinstance(current, (list, tuple)):
        current = current[0] if current else None
    if not isinstance(current, (Mapping, BaseModel)) and hasattr(current, "value"):
        current = getattr(current, "value", current)
    return current


def _default_interrupt_mapper(
    raw_interrupt: Any,
    node_id: str,
    iteration: int,
) -> tuple[str, HitlDecisionArtifact]:
    """Convert a LangGraph __interrupt__ payload into an unresolved HitlDecisionArtifact."""
    unwrapped = _unwrap_interrupt_payload(raw_interrupt)
    default_artifact_id = f"art-hitl-{node_id}-iter-{iteration}"

    if isinstance(unwrapped, HitlDecisionArtifact):
        return default_artifact_id, unwrapped

    if isinstance(unwrapped, Mapping):
        raw_artifact_id = unwrapped.get("artifact_id")
        artifact_id = (
            raw_artifact_id.strip()
            if isinstance(raw_artifact_id, str) and raw_artifact_id.strip()
            else default_artifact_id
        )

        nested_artifact = unwrapped.get("artifact") or unwrapped.get("hitl_artifact")
        if isinstance(nested_artifact, HitlDecisionArtifact):
            return artifact_id, nested_artifact
        if isinstance(nested_artifact, Mapping):
            return artifact_id, HitlDecisionArtifact.model_validate(dict(nested_artifact))

        if "gate_title" in unwrapped and "subject_id" in unwrapped and "reason_code" in unwrapped:
            candidate = {k: v for k, v in unwrapped.items() if k != "artifact_id"}
            candidate.setdefault("autonomous_denial_blocked", True)
            candidate.setdefault("resolution", None)
            return artifact_id, HitlDecisionArtifact.model_validate(candidate)

        raw_disp = unwrapped.get("disposition", HitlDisposition.ESCALATE_HUMAN)
        disposition = (
            raw_disp if isinstance(raw_disp, HitlDisposition) else HitlDisposition(str(raw_disp))
        )
        raw_actions = unwrapped.get("available_actions")
        if isinstance(raw_actions, (list, tuple)) and raw_actions:
            actions = [a if isinstance(a, HitlAction) else HitlAction(str(a)) for a in raw_actions]
        else:
            actions = list(_DEFAULT_HITL_ACTIONS)

        raw_refs = unwrapped.get("evidence_refs")
        if isinstance(raw_refs, (list, tuple)) and raw_refs:
            evidence_refs = [str(ref) for ref in raw_refs]
        else:
            evidence_refs = [f"node:{node_id}"]

        gate_title = str(
            unwrapped.get("gate_title")
            or unwrapped.get("title")
            or f"HITL Clinical Review Gate — {node_id}"
        )
        subject_id = str(
            unwrapped.get("subject_id")
            or unwrapped.get("patient_id")
            or unwrapped.get("request_id")
            or "synthetic-subject"
        )
        reason_code = str(unwrapped.get("reason_code") or "HITL_INTERRUPT_REQUIRED")
        rationale_summary = str(
            unwrapped.get("rationale_summary")
            or unwrapped.get("reason")
            or unwrapped.get("question")
            or "Workflow paused at HITL gate for mandatory human review."
        )
        raw_blocked = unwrapped.get("autonomous_denial_blocked", True)
        autonomous_denial_blocked = bool(raw_blocked)
        if disposition in (HitlDisposition.DENY_CANDIDATE, HitlDisposition.ESCALATE_HUMAN):
            autonomous_denial_blocked = True

        return (
            artifact_id,
            HitlDecisionArtifact(
                gate_title=gate_title,
                subject_id=subject_id,
                disposition=disposition,
                autonomous_denial_blocked=autonomous_denial_blocked,
                reason_code=reason_code,
                rationale_summary=rationale_summary,
                evidence_refs=evidence_refs,
                available_actions=actions,
                resolution=None,
                display_meta={"badge_color": "amber"},
            ),
        )

    rationale = str(unwrapped).strip() or "Workflow paused at HITL gate for human review."
    return (
        default_artifact_id,
        HitlDecisionArtifact(
            gate_title=f"HITL Review Gate — {node_id}",
            subject_id="synthetic-subject",
            disposition=HitlDisposition.ESCALATE_HUMAN,
            autonomous_denial_blocked=True,
            reason_code="HITL_INTERRUPT_REQUIRED",
            rationale_summary=rationale,
            evidence_refs=[f"node:{node_id}"],
            available_actions=list(_DEFAULT_HITL_ACTIONS),
            resolution=None,
            display_meta={"badge_color": "amber"},
        ),
    )


class LangGraphGlassboxAdapter:
    """Translates LangGraph astream_events(version='v2') into glassbox.v1.1 AG-UI 1.0 streams."""

    def __init__(
        self,
        emitter: GlassboxEmitterProtocol,
        *,
        topology: TopologySpec,
        node_stage_map: Mapping[str, StageType] | None = None,
        state_scope: str = "langgraph.state",
        emit_json_state_artifacts: bool = True,
        max_interrupt_rounds: int = 4,
        resume_command_builder: Callable[[HitlResolution], Any] | None = None,
        interrupt_mapper: Callable[[Any, str, int], tuple[str, HitlDecisionArtifact]] | None = None,
        scrubber: PhiSecretScrubber | None = None,
    ) -> None:
        if not state_scope.strip():
            raise ValueError("state_scope must be a non-empty string.")
        if (
            isinstance(max_interrupt_rounds, bool)
            or not isinstance(max_interrupt_rounds, int)
            or max_interrupt_rounds < 1
        ):
            raise ValueError(
                f"max_interrupt_rounds must be a positive integer (got {max_interrupt_rounds!r})."
            )

        self._emitter: GlassboxEmitterProtocol = emitter
        self._topology: TopologySpec = topology
        self._state_scope: str = state_scope
        self._emit_json_state_artifacts: bool = emit_json_state_artifacts
        self._max_interrupt_rounds: int = max_interrupt_rounds
        self._resume_command_builder = resume_command_builder
        self._interrupt_mapper = interrupt_mapper
        self._scrubber: PhiSecretScrubber = (
            scrubber if scrubber is not None else PhiSecretScrubber()
        )

        self._nodes_by_id: dict[str, TopologyNode] = {n.node_id: n for n in topology.nodes}
        self._node_stage_map: dict[str, StageType] = {n.node_id: n.stage for n in topology.nodes}
        if node_stage_map is not None:
            self._node_stage_map.update(node_stage_map)

        self._edges_by_pair: dict[tuple[str, str], list[TopologyEdge]] = {}
        self._cyclic_node_ids: set[str] = set()
        for edge in topology.edges:
            self._edges_by_pair.setdefault((edge.source, edge.target), []).append(edge)
            if edge.is_cyclic or edge.source == edge.target:
                self._cyclic_node_ids.add(edge.target)

        origin_node = next(
            (n for n in topology.nodes if n.stage == StageType.ORIGIN),
            topology.nodes[0],
        )
        sink_node = next(
            (n for n in reversed(topology.nodes) if n.kind == NodeKind.SINK),
            topology.nodes[-1],
        )
        self._origin_node_id: str = origin_node.node_id
        self._sink_node_id: str = sink_node.node_id

    def _resolve_topology_node_id(self, event: Mapping[str, Any]) -> str | None:
        metadata = event.get("metadata")
        if isinstance(metadata, Mapping):
            meta_node = metadata.get("langgraph_node")
            if isinstance(meta_node, str) and meta_node in self._nodes_by_id:
                return meta_node
        raw_name = event.get("name")
        if isinstance(raw_name, str) and raw_name in self._nodes_by_id:
            return raw_name
        return None

    def _find_edge(
        self,
        source_node_id: str,
        target_node_id: str,
        *,
        condition_label: str | None,
    ) -> TopologyEdge | None:
        candidates = self._edges_by_pair.get((source_node_id, target_node_id))
        if not candidates:
            return None
        if condition_label is not None:
            for edge in candidates:
                if edge.condition == condition_label:
                    return edge
        if source_node_id == target_node_id:
            for edge in candidates:
                if edge.is_cyclic:
                    return edge
        return candidates[0]

    def _scrub_state_mapping(self, state: Mapping[str, Any]) -> dict[str, Any]:
        json_safe = _to_json_safe(dict(state))
        if not isinstance(json_safe, dict):
            return {}
        scrubbed, _ = self._scrubber.scrub_with_findings(json_safe, strict=False)
        return dict(scrubbed)

    def _handle_custom_glassbox_event(
        self,
        *,
        name: str,
        data: Any,
        active_step: _ActiveNodeStep | None,
        lineage_keys: Mapping[str, str] | None,
    ) -> None:
        if not isinstance(data, Mapping):
            return

        default_node_id = active_step.node_id if active_step is not None else self._origin_node_id
        node_id = str(data.get("node_id") or default_node_id)
        raw_stage = data.get("stage")
        if isinstance(raw_stage, StageType):
            stage = raw_stage
        elif isinstance(raw_stage, str):
            stage = StageType(raw_stage)
        elif active_step is not None and node_id == active_step.node_id:
            stage = active_step.stage
        else:
            stage = self._node_stage_map.get(node_id, StageType.AGENT)

        raw_iter = data.get("iteration")
        iteration: int | None
        if isinstance(raw_iter, int) and not isinstance(raw_iter, bool) and raw_iter >= 1:
            iteration = raw_iter
        elif active_step is not None and node_id == active_step.node_id:
            iteration = active_step.iteration
        else:
            iteration = None

        raw_lens = data.get("lens_hint", LensHint.BOTH)
        lens_hint = raw_lens if isinstance(raw_lens, LensHint) else LensHint(str(raw_lens))

        merged_lineage: dict[str, str] = dict(lineage_keys) if lineage_keys is not None else {}
        extra_lineage = data.get("lineage_keys")
        if isinstance(extra_lineage, Mapping):
            merged_lineage.update({str(k): str(v) for k, v in extra_lineage.items()})

        if name == "glassbox.artifact":
            raw_payload = data.get("payload")
            if raw_payload is None:
                return
            payload: GlassboxArtifact = _ARTIFACT_ADAPTER.validate_python(raw_payload)
            raw_role = data.get("role", ArtifactRole.INTERMEDIATE)
            role = raw_role if isinstance(raw_role, ArtifactRole) else ArtifactRole(str(raw_role))
            artifact_id = str(
                data.get("artifact_id")
                or f"art-{node_id}-{payload.artifact_type.value}-{iteration or 1}"
            )
            business_caption = str(
                data.get("business_caption")
                or f"Emitted {payload.artifact_type.value} artifact from {node_id}."
            )
            dev_notes_raw = data.get("dev_notes")
            dev_notes = str(dev_notes_raw) if dev_notes_raw is not None else None
            art_meta = data.get("artifact_display_meta")
            ev_meta = data.get("display_meta")
            raw_token = data.get("token_usage")
            token_usage = TokenUsage.model_validate(raw_token) if raw_token is not None else None
            raw_latency = data.get("latency_ms")
            latency_ms = (
                float(raw_latency)
                if isinstance(raw_latency, (int, float)) and not isinstance(raw_latency, bool)
                else None
            )
            raw_gen_ai = data.get("gen_ai_operation")
            gen_ai_op = str(raw_gen_ai) if raw_gen_ai is not None else None

            self._emitter.emit_artifact(
                artifact_id=artifact_id,
                role=role,
                payload=payload,
                business_caption=business_caption,
                dev_notes=dev_notes,
                node_id=node_id,
                stage=stage,
                artifact_display_meta=(dict(art_meta) if isinstance(art_meta, Mapping) else None),
                iteration=iteration,
                lens_hint=lens_hint,
                lineage_keys=merged_lineage or None,
                display_meta=dict(ev_meta) if isinstance(ev_meta, Mapping) else None,
                gen_ai_operation=gen_ai_op,
                token_usage=token_usage,
                latency_ms=latency_ms,
            )
        elif name == "glassbox.guardrail":
            raw_verdict = data.get("verdict")
            raw_category = data.get("rule_category")
            if raw_verdict is None or raw_category is None:
                return
            verdict = (
                raw_verdict
                if isinstance(raw_verdict, GuardrailOutcome)
                else GuardrailOutcome(str(raw_verdict))
            )
            rule_category = (
                raw_category
                if isinstance(raw_category, RuleCategory)
                else RuleCategory(str(raw_category))
            )
            gate_id = str(data.get("gate_id") or f"gate-{node_id}-{iteration or 1}")
            gate_name = str(data.get("gate_name") or f"Guardrail ({node_id})")
            business_message = str(data.get("business_message") or f"Guardrail verdict: {verdict}.")
            technical_detail = str(data.get("technical_detail") or business_message)
            raw_refs = data.get("evidence_refs", ())
            evidence_refs = (
                [str(r) for r in raw_refs] if isinstance(raw_refs, (list, tuple)) else []
            )
            payload_meta = data.get("payload_display_meta")
            ev_meta = data.get("display_meta")
            raw_latency = data.get("latency_ms")
            latency_ms = (
                float(raw_latency)
                if isinstance(raw_latency, (int, float)) and not isinstance(raw_latency, bool)
                else None
            )

            self._emitter.emit_guardrail_evaluated(
                gate_id=gate_id,
                gate_name=gate_name,
                verdict=verdict,
                rule_category=rule_category,
                business_message=business_message,
                technical_detail=technical_detail,
                node_id=node_id,
                stage=stage,
                evidence_refs=evidence_refs,
                payload_display_meta=(
                    dict(payload_meta) if isinstance(payload_meta, Mapping) else None
                ),
                iteration=iteration,
                lens_hint=lens_hint,
                lineage_keys=merged_lineage or None,
                display_meta=dict(ev_meta) if isinstance(ev_meta, Mapping) else None,
                latency_ms=latency_ms,
            )

    async def run(
        self,
        compiled_graph: CompiledGraphProtocol,
        input_state: Mapping[str, Any],
        *,
        thread_id: str,
        run_id: str,
        config: Mapping[str, Any] | None = None,
        hitl_responder: HitlResponderProtocol | None = None,
        emit_run_envelope: bool = True,
        declare_topology: bool = True,
        initial_state: Mapping[str, Any] | None = None,
        lineage_keys: Mapping[str, str] | None = None,
        finish_node_id: str | None = None,
    ) -> dict[str, Any]:
        """Run a LangGraph compiled graph, translating v2 events and handling HITL pause/resume."""
        resolved_finish_node = finish_node_id or self._sink_node_id
        finish_stage = self._node_stage_map.get(resolved_finish_node, StageType.SERVING)
        origin_stage = self._node_stage_map.get(self._origin_node_id, StageType.ORIGIN)

        run_cm: AbstractContextManager[RunContext | None] = (
            self._emitter.run(
                thread_id=thread_id,
                run_id=run_id,
                node_id=self._origin_node_id,
                stage=origin_stage,
                finish_node_id=resolved_finish_node,
                finish_stage=finish_stage,
                lineage_keys=lineage_keys,
            )
            if emit_run_envelope
            else nullcontext(None)
        )

        with run_cm as run_ctx:
            if declare_topology:
                self._emitter.declare_topology(
                    self._topology,
                    node_id=self._origin_node_id,
                    stage=origin_stage,
                    lineage_keys=lineage_keys,
                )

            seed_state = initial_state if initial_state is not None else input_state
            prev_state: dict[str, Any] = self._scrub_state_mapping(seed_state)
            node_iterations: dict[str, int] = {}
            last_node_id: str | None = None
            state_artifact_seq = 0
            interrupt_rounds = 0
            current_input: Any = dict(input_state)

            while True:
                active_steps: list[_ActiveNodeStep] = []
                pending_interrupt: tuple[Any, str, int] | None = None

                try:
                    async for ev in compiled_graph.astream_events(
                        current_input,
                        config=config,
                        version="v2",
                    ):
                        ev_type = ev.get("event")
                        ev_data = ev.get("data")
                        data_map: Mapping[str, Any] = (
                            ev_data if isinstance(ev_data, Mapping) else {}
                        )
                        ev_meta = ev.get("metadata")
                        meta_map: Mapping[str, Any] = (
                            ev_meta if isinstance(ev_meta, Mapping) else {}
                        )
                        node_id = self._resolve_topology_node_id(ev)

                        if ev_type == "on_chain_start" and node_id is not None:
                            existing_step = next(
                                (s for s in reversed(active_steps) if s.node_id == node_id),
                                None,
                            )
                            if existing_step is not None:
                                existing_step.nesting_depth += 1
                                continue

                            iteration = node_iterations.get(node_id, 0) + 1
                            node_iterations[node_id] = iteration
                            node_stage = self._node_stage_map.get(node_id, StageType.AGENT)

                            edge_source = last_node_id
                            if (
                                edge_source is None
                                and node_id != self._origin_node_id
                                and (self._origin_node_id, node_id) in self._edges_by_pair
                            ):
                                edge_source = self._origin_node_id

                            if edge_source is not None:
                                raw_cond = meta_map.get("condition_label") or meta_map.get(
                                    "glassbox_condition_label"
                                )
                                cond_label = str(raw_cond) if raw_cond is not None else None
                                edge = self._find_edge(
                                    edge_source,
                                    node_id,
                                    condition_label=cond_label,
                                )
                                if edge is not None:
                                    resolved_cond = cond_label or edge.condition
                                    payload_meta: dict[str, DisplayMetaValue] | None = (
                                        {"cyclic_retry": True} if edge.is_cyclic else None
                                    )
                                    self._emitter.emit_edge_traversed(
                                        edge_id=edge.edge_id,
                                        source_node_id=edge.source,
                                        target_node_id=edge.target,
                                        stage=node_stage,
                                        node_id=node_id,
                                        iteration=iteration,
                                        condition_label=resolved_cond,
                                        payload_display_meta=payload_meta,
                                        lineage_keys=lineage_keys,
                                    )

                            step_name = (
                                f"{node_id}_iter_{iteration}"
                                if (iteration > 1 or node_id in self._cyclic_node_ids)
                                else node_id
                            )
                            stage_cm = self._emitter.stage(
                                node_id=node_id,
                                stage=node_stage,
                                step_name=step_name,
                                iteration=iteration,
                                lineage_keys=lineage_keys,
                            )
                            stage_ctx = stage_cm.__enter__()
                            active_steps.append(
                                _ActiveNodeStep(
                                    node_id=node_id,
                                    stage=node_stage,
                                    iteration=iteration,
                                    stage_cm=stage_cm,
                                    stage_ctx=stage_ctx,
                                    started_mono=time.perf_counter(),
                                )
                            )

                        elif ev_type == "on_chat_model_end":
                            usage = _extract_token_usage(data_map.get("output"))
                            if usage is not None and active_steps:
                                target_step = (
                                    next(
                                        (s for s in reversed(active_steps) if s.node_id == node_id),
                                        active_steps[-1],
                                    )
                                    if node_id is not None
                                    else active_steps[-1]
                                )
                                target_step.stage_ctx.gen_ai_operation = "chat"
                                target_step.stage_ctx.token_usage = _merge_token_usage(
                                    target_step.stage_ctx.token_usage,
                                    usage,
                                )

                        elif ev_type == "on_custom_event":
                            custom_name = str(ev.get("name") or "")
                            current_step = active_steps[-1] if active_steps else None
                            if custom_name == "__interrupt__":
                                int_node = node_id or (
                                    current_step.node_id
                                    if current_step is not None
                                    else last_node_id or self._origin_node_id
                                )
                                int_iter = (
                                    current_step.iteration
                                    if current_step is not None
                                    else max(1, node_iterations.get(int_node, 1))
                                )
                                pending_interrupt = (ev_data, int_node, int_iter)
                            elif custom_name in {"glassbox.artifact", "glassbox.guardrail"}:
                                self._handle_custom_glassbox_event(
                                    name=custom_name,
                                    data=ev_data,
                                    active_step=current_step,
                                    lineage_keys=lineage_keys,
                                )

                        elif ev_type == "on_chain_end":
                            output = data_map.get("output")

                            if node_id is None:
                                if (
                                    pending_interrupt is None
                                    and isinstance(output, Mapping)
                                    and "__interrupt__" in output
                                ):
                                    fallback_node = (
                                        active_steps[-1].node_id
                                        if active_steps
                                        else last_node_id or self._origin_node_id
                                    )
                                    fallback_iter = max(1, node_iterations.get(fallback_node, 1))
                                    pending_interrupt = (
                                        output["__interrupt__"],
                                        fallback_node,
                                        fallback_iter,
                                    )
                                continue

                            match_idx = next(
                                (
                                    idx
                                    for idx in range(len(active_steps) - 1, -1, -1)
                                    if active_steps[idx].node_id == node_id
                                ),
                                None,
                            )
                            if match_idx is None:
                                if (
                                    pending_interrupt is None
                                    and isinstance(output, Mapping)
                                    and "__interrupt__" in output
                                ):
                                    pending_interrupt = (
                                        output["__interrupt__"],
                                        node_id,
                                        max(1, node_iterations.get(node_id, 1)),
                                    )
                                continue

                            step = active_steps[match_idx]
                            if step.nesting_depth > 0:
                                step.nesting_depth -= 1
                                if (
                                    pending_interrupt is None
                                    and isinstance(output, Mapping)
                                    and "__interrupt__" in output
                                ):
                                    pending_interrupt = (
                                        output["__interrupt__"],
                                        step.node_id,
                                        step.iteration,
                                    )
                                continue

                            if isinstance(output, Mapping):
                                if "__interrupt__" in output:
                                    pending_interrupt = (
                                        output["__interrupt__"],
                                        step.node_id,
                                        step.iteration,
                                    )

                                state_updates = {
                                    str(k): v for k, v in output.items() if k != "__interrupt__"
                                }
                                if state_updates:
                                    candidate_next = copy.deepcopy(prev_state)
                                    candidate_next.update(self._scrub_state_mapping(state_updates))
                                    raw_patch = jsonpatch.make_patch(
                                        prev_state,
                                        candidate_next,
                                    ).patch
                                    if raw_patch:
                                        patch_ops = [
                                            JsonPatchOperation.model_validate(op)
                                            for op in raw_patch
                                        ]
                                        self._emitter.emit_state_delta(
                                            delta=patch_ops,
                                            node_id=step.node_id,
                                            stage=step.stage,
                                            iteration=step.iteration,
                                            lineage_keys=lineage_keys,
                                        )
                                        if self._emit_json_state_artifacts:
                                            state_artifact_seq += 1
                                            changed_keys = _extract_changed_keys(patch_ops)
                                            state_art = JsonStateArtifact(
                                                state_scope=self._state_scope,
                                                patch_rfc6902=patch_ops,
                                                changed_keys=changed_keys,
                                                before_state=copy.deepcopy(prev_state),
                                            )
                                            self._emitter.emit_artifact(
                                                artifact_id=(
                                                    f"art-state-{step.node_id}-"
                                                    f"{state_artifact_seq:03d}"
                                                ),
                                                role=ArtifactRole.INTERMEDIATE,
                                                payload=state_art,
                                                business_caption=(
                                                    f"Updated {len(changed_keys)} workflow state "
                                                    f"field(s) in {step.node_id}."
                                                ),
                                                dev_notes=(
                                                    f"RFC 6902 delta ({len(patch_ops)} op(s)) on "
                                                    f"{self._state_scope} iter {step.iteration}."
                                                ),
                                                node_id=step.node_id,
                                                stage=step.stage,
                                                iteration=step.iteration,
                                                artifact_display_meta={
                                                    "patch_ops": len(patch_ops),
                                                    "iteration": step.iteration,
                                                },
                                                lineage_keys=lineage_keys,
                                            )
                                        prev_state = candidate_next

                            while len(active_steps) > match_idx:
                                closing = active_steps.pop()
                                closing.stage_cm.__exit__(None, None, None)
                            last_node_id = step.node_id
                except BaseException as exc:
                    while active_steps:
                        closing = active_steps.pop()
                        closing.stage_cm.__exit__(type(exc), exc, exc.__traceback__)
                    raise
                else:
                    while active_steps:
                        closing = active_steps.pop()
                        closing.stage_cm.__exit__(None, None, None)
                        last_node_id = closing.node_id

                if pending_interrupt is None:
                    break

                if interrupt_rounds >= self._max_interrupt_rounds:
                    raise RuntimeError(
                        f"Exceeded max_interrupt_rounds ({self._max_interrupt_rounds}) "
                        "while resuming LangGraph HITL interrupts."
                    )
                interrupt_rounds += 1

                raw_interrupt, int_node_id, int_iteration = pending_interrupt
                int_stage = self._node_stage_map.get(int_node_id, StageType.HITL)
                mapper = self._interrupt_mapper or _default_interrupt_mapper
                artifact_id, raw_hitl_artifact = mapper(raw_interrupt, int_node_id, int_iteration)
                hitl_artifact = HitlDecisionArtifact.model_validate(raw_hitl_artifact)

                if hitl_artifact.resolution is not None:
                    raise ValueError(
                        "Interrupted HitlDecisionArtifact must be unresolved (resolution=None)."
                    )
                if (
                    hitl_artifact.disposition
                    in (HitlDisposition.DENY_CANDIDATE, HitlDisposition.ESCALATE_HUMAN)
                    and not hitl_artifact.autonomous_denial_blocked
                ):
                    raise ValueError(
                        f"HitlDecisionArtifact with disposition={hitl_artifact.disposition.value!r}"
                        " requires autonomous_denial_blocked=True."
                    )

                self._emitter.emit_artifact(
                    artifact_id=artifact_id,
                    role=ArtifactRole.OUTPUT,
                    payload=hitl_artifact,
                    business_caption=(
                        f"HITL Gate ({hitl_artifact.disposition.value}): "
                        f"paused {hitl_artifact.subject_id} for human review."
                    ),
                    dev_notes=(
                        "HitlDecisionArtifact emitted at LangGraph interrupt (resolution=None)."
                    ),
                    node_id=int_node_id,
                    stage=int_stage,
                    iteration=int_iteration,
                    lens_hint=LensHint.BUSINESS,
                    artifact_display_meta={
                        "disposition": hitl_artifact.disposition.value,
                        "autonomous_denial_blocked": hitl_artifact.autonomous_denial_blocked,
                        "resolved": False,
                    },
                    lineage_keys=lineage_keys,
                )

                if hitl_responder is None:
                    raise RuntimeError("Graph interrupted at HITL gate without a hitl_responder.")

                raw_resolution = await hitl_responder(hitl_artifact, artifact_id)
                resolution = HitlResolution.model_validate(raw_resolution)
                resolved_artifact = HitlDecisionArtifact.model_validate(
                    hitl_artifact.model_copy(update={"resolution": resolution}).model_dump(
                        mode="python"
                    )
                )

                self._emitter.emit_artifact(
                    artifact_id=artifact_id,
                    role=ArtifactRole.OUTPUT,
                    payload=resolved_artifact,
                    business_caption=(
                        f"HITL Resolved ({resolution.action.value}) by {resolution.resolved_by}."
                    ),
                    dev_notes=(
                        f"Resolved HitlDecisionArtifact re-emitted with artifact_id={artifact_id}."
                    ),
                    node_id=int_node_id,
                    stage=int_stage,
                    iteration=int_iteration,
                    lens_hint=LensHint.BUSINESS,
                    artifact_display_meta={
                        "disposition": resolved_artifact.disposition.value,
                        "autonomous_denial_blocked": resolved_artifact.autonomous_denial_blocked,
                        "resolved": True,
                        "action": resolution.action.value,
                    },
                    lineage_keys=lineage_keys,
                )

                if self._resume_command_builder is not None:
                    current_input = self._resume_command_builder(resolution)
                else:
                    current_input = build_langgraph_resume_command(
                        resolution.model_dump(mode="json")
                    )
                last_node_id = int_node_id

            if run_ctx is not None:
                run_ctx.result = copy.deepcopy(prev_state)

        return copy.deepcopy(prev_state)
