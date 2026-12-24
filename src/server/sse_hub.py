"""Live AG-UI 1.0 SSE hub, HITL pause/resume coordinator, and SSRF/confinement guards (M3)."""

from __future__ import annotations

import asyncio
import copy
import ipaddress
import json
import re
import socket
import threading
import uuid
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Final, Literal

import httpx
from ag_ui.core import CustomEvent, Event, EventType, RunErrorEvent
from ag_ui.encoder import EventEncoder
from pydantic import TypeAdapter, ValidationError

from src.config import load_runtime_config
from src.contracts.artifacts import (
    GlassboxCustomEventPayload,
    GuardrailEvaluatedPayload,
    HitlAction,
    HitlDecisionArtifact,
    HitlResolution,
)
from src.contracts.schemas import (
    BANNED_LEGACY_PORTS,
    AccessContext,
    AuthMode,
    GlassboxEventName,
    GlassboxMetadata,
    GlassboxRuntimeConfig,
    GuardrailOutcome,
    LensHint,
    RuleCategory,
    StageType,
)
from src.sdk.budget import BudgetGuard, TraceBudgetExceededError
from src.sdk.emitter import GlassboxEmitter, GlassboxEmitterProtocol
from src.sdk.scrubber import PhiSecretScrubber, ScrubFinding
from src.sdk.sinks import NdjsonSink
from src.sdk.telemetry import resolve_telemetry_pointers

__all__ = [
    "HitlConflictError",
    "HitlValidationError",
    "HubEventSink",
    "LiveRunFactory",
    "LiveRunHub",
    "LiveRunRecord",
    "LiveRunStatus",
    "RunNotFoundError",
    "normalize_hitl_action",
    "resolve_confined_record_path",
    "validate_attach_url",
]

type LiveRunFactory = Callable[
    [
        GlassboxEmitterProtocol,
        Callable[[HitlDecisionArtifact, str], Awaitable[HitlResolution]],
        str,
        str,
        Mapping[str, Any],
    ],
    Awaitable[Any],
]

_AGUI_EVENT_ADAPTER: Final[TypeAdapter[Any]] = TypeAdapter(Event)
_CUSTOM_PAYLOAD_ADAPTER: Final[TypeAdapter[Any]] = TypeAdapter(GlassboxCustomEventPayload)

_LOOPBACK_HOSTNAMES: Final[frozenset[str]] = frozenset({"127.0.0.1", "localhost", "::1"})
_CONFINED_RECORD_BASENAME_RE: Final[re.Pattern[str]] = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]*\.gbx\.ndjson$"
)

_HITL_ACTION_ALIASES: Final[dict[str, HitlAction]] = {
    "approve": HitlAction.APPROVE,
    "request_info": HitlAction.REQUEST_MORE_INFO,
    "request_more_info": HitlAction.REQUEST_MORE_INFO,
    "escalate": HitlAction.ESCALATE_CLINICAL_DIRECTOR,
    "escalate_clinical_director": HitlAction.ESCALATE_CLINICAL_DIRECTOR,
    "human_deny": HitlAction.HUMAN_DENY_WITH_RATIONALE,
    "human_deny_with_rationale": HitlAction.HUMAN_DENY_WITH_RATIONALE,
}

_BANNED_PORT_PATTERN: Final[str] = "|".join(
    str(port) for port in sorted(BANNED_LEGACY_PORTS, key=lambda p: (-len(str(p)), p))
)
_BANNED_PORT_TOKEN_RE: Final[re.Pattern[str]] = re.compile(
    r":(?:" + _BANNED_PORT_PATTERN + r")(?![0-9A-Za-z.])"
)
_IPV4_OCTET: Final[str] = r"(?:25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])"
_BANNED_PORT_PREFIX_RES: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(
        r"[A-Za-z][A-Za-z0-9+.-]{0,31}://(?:[^\s/@'\"`,;)}\]]+@)?"
        r"(?:\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9](?:[A-Za-z0-9._-]{0,253}[A-Za-z0-9])?)$"
    ),
    re.compile(r"(?<![0-9A-Za-z._-])localhost$", re.IGNORECASE),
    re.compile(r"(?<![0-9A-Za-z._-])" + _IPV4_OCTET + r"(?:\." + _IPV4_OCTET + r"){3}$"),
    re.compile(r"\[[0-9A-Fa-f:.]+\]$"),
    re.compile(
        r"(?<![0-9A-Za-z._-])(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$"
    ),
)
_BIND_DIRECT_PREFIX_CHARS: Final[frozenset[str]] = frozenset(
    {" ", "\t", "\n", "\r", "\f", "\v", "(", "[", "="}
)
_BIND_QUOTE_BEFORE_CHARS: Final[frozenset[str]] = _BIND_DIRECT_PREFIX_CHARS | {","}
_TERMINAL_EVENT_TYPES: Final[frozenset[EventType]] = frozenset(
    {EventType.RUN_FINISHED, EventType.RUN_ERROR}
)


class LiveRunStatus(StrEnum):
    """Lifecycle status for a managed live Glassbox run."""

    RUNNING = "running"
    PAUSED_HITL = "paused_hitl"
    COMPLETED = "completed"
    ERROR = "error"


class RunNotFoundError(KeyError):
    """Raised when a requested live run_id does not exist (maps to HTTP 404)."""

    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        super().__init__(run_id)

    def __str__(self) -> str:
        return f"Live run not found: {self.run_id!r}"


class HitlConflictError(RuntimeError):
    """Raised when a HITL resolution conflicts with run state or pending artifact (HTTP 409)."""


class HitlValidationError(ValueError):
    """Raised when a HITL resolution payload fails validation (HTTP 422)."""


def _scrub_text(raw: str, scrubber: PhiSecretScrubber) -> str:
    scrubbed = scrubber.scrub_and_validate({"text": raw}, strict=False)
    return str(scrubbed["text"])


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Non-standard JSON constant {token!r} is forbidden.")


def _find_banned_port_matches(text: str) -> list[str]:
    """Return banned ':PORT' tokens in URL, host, or standalone bind contexts."""
    matches: list[str] = []
    for token_match in _BANNED_PORT_TOKEN_RE.finditer(text):
        pos = token_match.start()
        if pos == 0:
            matches.append(token_match.group(0))
            continue

        prev_char = text[pos - 1]
        if prev_char in _BIND_DIRECT_PREFIX_CHARS:
            matches.append(token_match.group(0))
            continue
        if prev_char == "'" and (pos == 1 or text[pos - 2] in _BIND_QUOTE_BEFORE_CHARS):
            matches.append(token_match.group(0))
            continue

        prefix = text[max(0, pos - 256) : pos]
        if any(pattern.search(prefix) is not None for pattern in _BANNED_PORT_PREFIX_RES):
            matches.append(token_match.group(0))
    return matches


def _find_banned_ports_in_payload(value: Any) -> list[str]:
    """Recursively scan a JSON-compatible payload for banned legacy port references."""
    found: list[str] = []
    if isinstance(value, str):
        found.extend(_find_banned_port_matches(value))
    elif isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str):
                found.extend(_find_banned_port_matches(key))
            found.extend(_find_banned_ports_in_payload(item))
    elif isinstance(value, (list, tuple)):
        for item in value:
            found.extend(_find_banned_ports_in_payload(item))
    return found


def _has_rfc6902_from_path_violation(data: Mapping[str, Any]) -> bool:
    """Reject raw 'from_path' where RFC 6902 wire format mandates 'from'."""
    event_type = data.get("type")
    if event_type == EventType.STATE_DELTA.value:
        delta = data.get("delta")
        if isinstance(delta, list):
            return any(isinstance(op, dict) and "from_path" in op for op in delta)
    elif event_type == EventType.CUSTOM.value:
        val = data.get("value")
        if isinstance(val, dict):
            payload = val.get("payload")
            if isinstance(payload, dict) and "patch_rfc6902" in payload:
                ops = payload.get("patch_rfc6902")
                if isinstance(ops, list):
                    return any(isinstance(op, dict) and "from_path" in op for op in ops)
    return False


def _format_utc_iso(ts: datetime) -> str:
    return ts.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def normalize_hitl_action(raw: str) -> HitlAction:
    """Map UI shorthand or canonical HitlAction names to HitlAction fail-closed."""
    if not isinstance(raw, str):
        raise ValueError("HITL action must be a string.")
    normalized = raw.strip().lower()
    action = _HITL_ACTION_ALIASES.get(normalized)
    if action is None:
        safe = _scrub_text(raw, PhiSecretScrubber())
        raise ValueError(f"Unknown HITL action {safe!r}.")
    return action


def _call_resolver(
    resolver: Callable[..., Any] | None,
    hostname: str,
    port: int,
) -> Any:
    if resolver is None:
        return socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    try:
        return resolver(hostname, port, type=socket.SOCK_STREAM)
    except TypeError:
        return resolver(hostname, port)


def validate_attach_url(
    url: str,
    *,
    bound_host: str,
    bound_port: int,
    resolver: Callable[..., Any] | None = None,
) -> str:
    """Validate a loopback SSE URL against SSRF, DNS rebinding, banned ports, and self-attach."""
    if not isinstance(url, str):
        raise ValueError("Attach URL must be a string.")
    if "\x00" in url:
        raise ValueError("Attach URL must not contain NUL bytes.")
    cleaned = url.strip()
    if not cleaned:
        raise ValueError("Attach URL must not be empty.")
    if cleaned != url or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise ValueError("Attach URL must not contain whitespace or control characters.")

    scrubber = PhiSecretScrubber()
    if scrubber.scan_raw_text(cleaned, json_path="$attach_url"):
        raise ValueError("Attach URL contains prohibited credentials, secrets, or host paths.")

    from urllib.parse import urlparse

    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Attach URL scheme must be 'http' or 'https'.")
    if not parsed.hostname:
        raise ValueError("Attach URL must include a hostname.")
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ValueError("Attach URL must not embed credentials.")

    hostname = parsed.hostname.strip().lower().strip("[]")
    if hostname not in _LOOPBACK_HOSTNAMES:
        raise ValueError(
            "Attach URL host must be a loopback address (127.0.0.1, localhost, or ::1)."
        )

    try:
        explicit_port = parsed.port
    except ValueError as exc:
        raise ValueError("Attach URL contains an invalid port.") from exc

    effective_port = (
        explicit_port if explicit_port is not None else (443 if parsed.scheme == "https" else 80)
    )
    if effective_port < 1 or effective_port > 65535:
        raise ValueError(f"Attach URL port {effective_port} is out of valid range.")
    if effective_port in BANNED_LEGACY_PORTS:
        raise ValueError(
            f"Attach URL uses banned legacy port :{effective_port} "
            f"(banned: {sorted(BANNED_LEGACY_PORTS)})."
        )

    try:
        addrinfos = _call_resolver(resolver, hostname, effective_port)
    except Exception as exc:
        raise ValueError(
            f"Failed to resolve attach URL hostname {hostname!r}: {type(exc).__name__}."
        ) from exc

    resolved_entries = list(addrinfos) if addrinfos is not None else []
    if not resolved_entries:
        raise ValueError(f"Attach URL hostname {hostname!r} resolved to zero addresses.")

    for entry in resolved_entries:
        if not isinstance(entry, tuple) or len(entry) < 5:
            raise ValueError("DNS resolver returned malformed address info.")
        sockaddr = entry[4]
        if not isinstance(sockaddr, tuple) or len(sockaddr) < 1:
            raise ValueError("DNS resolver returned malformed socket address.")
        raw_ip = str(sockaddr[0])
        try:
            ip_obj = ipaddress.ip_address(raw_ip)
        except ValueError as exc:
            raise ValueError(f"Attach URL resolved to invalid IP address {raw_ip!r}.") from exc
        if not ip_obj.is_loopback:
            raise ValueError(
                f"Attach URL hostname {hostname!r} resolved to non-loopback IP {ip_obj}."
            )

    normalized_bound_host = bound_host.strip().lower().strip("[]")
    if normalized_bound_host in _LOOPBACK_HOSTNAMES and effective_port == bound_port:
        raise ValueError(f"Refusing self-attach to live server port :{bound_port}.")

    return cleaned


def resolve_confined_record_path(record_path: str, *, record_dir: Path) -> Path:
    """Resolve a client-supplied trace filename strictly confined within record_dir."""
    if not isinstance(record_path, str):
        raise ValueError("record_path must be a string.")
    if "\x00" in record_path:
        raise ValueError("record_path must not contain NUL bytes.")
    if not record_path or not record_path.strip() or record_path != record_path.strip():
        raise ValueError("record_path must be a non-empty basename without surrounding whitespace.")
    if "/" in record_path or "\\" in record_path or ".." in record_path:
        raise ValueError("record_path must be a plain filename without path separators or '..'.")
    if Path(record_path).is_absolute():
        raise ValueError("record_path must not be an absolute path.")
    if not _CONFINED_RECORD_BASENAME_RE.fullmatch(record_path):
        raise ValueError("record_path must match ^[A-Za-z0-9][A-Za-z0-9._-]*\\.gbx\\.ndjson$.")

    scrubber = PhiSecretScrubber()
    if scrubber.scan_raw_text(record_path, json_path="$record_path"):
        raise ValueError("record_path contains prohibited secret or host-path patterns.")

    record_dir.mkdir(parents=True, exist_ok=True)
    base = record_dir.resolve()
    candidate = base / record_path

    if candidate.is_symlink():
        raise ValueError("record_path must not target a symlink.")
    if candidate.exists() and candidate.is_dir():
        raise ValueError("record_path must not target an existing directory.")

    resolved = candidate.resolve()
    if resolved.parent != base or not resolved.is_relative_to(base) or resolved.name != record_path:
        raise ValueError("record_path escaped confined record directory.")
    return resolved


@dataclass(frozen=True, slots=True)
class LiveRunRecord:
    """Immutable snapshot of a live run's status and telemetry counters."""

    run_id: str
    thread_id: str
    mode: Literal["runner", "attach"]
    status: LiveRunStatus
    events_url: str
    resume_url: str
    recording: bool
    event_count: int
    buffered_event_count: int
    quarantined_event_count: int
    redaction_count: int
    pending_hitl_artifact_id: str | None
    pending_hitl_artifact: HitlDecisionArtifact | None
    created_at: datetime
    updated_at: datetime
    error_message: str | None = None

    def to_created_dict(self) -> dict[str, Any]:
        """Serialize concise 201 Created payload (zero host paths)."""
        return {
            "run_id": self.run_id,
            "thread_id": self.thread_id,
            "mode": self.mode,
            "status": self.status.value,
            "events_url": self.events_url,
            "resume_url": self.resume_url,
            "recording": self.recording,
        }

    def to_status_dict(self) -> dict[str, Any]:
        """Serialize full GET /api/glassbox/runs/{run_id} status payload (zero host paths)."""
        pending_hitl: dict[str, Any] | None = None
        if (
            self.status == LiveRunStatus.PAUSED_HITL
            and self.pending_hitl_artifact_id is not None
            and self.pending_hitl_artifact is not None
        ):
            pending_hitl = {
                "artifact_id": self.pending_hitl_artifact_id,
                "gate_title": self.pending_hitl_artifact.gate_title,
                "subject_id": self.pending_hitl_artifact.subject_id,
                "disposition": self.pending_hitl_artifact.disposition.value,
                "reason_code": self.pending_hitl_artifact.reason_code,
                "available_actions": [
                    act.value for act in self.pending_hitl_artifact.available_actions
                ],
            }
        return {
            "run_id": self.run_id,
            "thread_id": self.thread_id,
            "mode": self.mode,
            "status": self.status.value,
            "events_url": self.events_url,
            "resume_url": self.resume_url,
            "recording": self.recording,
            "event_count": self.event_count,
            "buffered_event_count": self.buffered_event_count,
            "quarantined_event_count": self.quarantined_event_count,
            "redaction_count": self.redaction_count,
            "pending_hitl": pending_hitl,
            "created_at": _format_utc_iso(self.created_at),
            "updated_at": _format_utc_iso(self.updated_at),
            "error": self.error_message,
        }


@dataclass(slots=True)
class _BufferedFrame:
    seq_id: int
    sse_frame: str
    byte_len: int
    is_terminal: bool


@dataclass(slots=True, eq=False)
class _Subscriber:
    queue: asyncio.Queue[tuple[int, str, bool] | None]
    overflowed: bool = False
    closed: bool = False


@dataclass(slots=True)
class _ManagedRun:
    run_id: str
    thread_id: str
    mode: Literal["runner", "attach"]
    repo_id: str
    access_context: AccessContext
    recording: bool
    replay_budget: BudgetGuard
    loop: asyncio.AbstractEventLoop | None
    status: LiveRunStatus = LiveRunStatus.RUNNING
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    next_seq_id: int = 1
    event_count: int = 0
    quarantined_event_count: int = 0
    redaction_count: int = 0
    is_terminal: bool = False
    stream_closed: bool = False
    error_message: str | None = None
    latest_metadata: GlassboxMetadata | None = None
    replay_buffer: deque[_BufferedFrame] = field(default_factory=deque)
    subscribers: set[_Subscriber] = field(default_factory=set)
    state_lock: threading.RLock = field(default_factory=threading.RLock)
    hitl_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    pending_hitl_artifact_id: str | None = None
    pending_hitl_artifact: HitlDecisionArtifact | None = None
    pending_hitl_future: asyncio.Future[HitlResolution] | None = None
    sink: HubEventSink | None = None
    task: asyncio.Task[None] | None = None

    def snapshot(self) -> LiveRunRecord:
        with self.state_lock:
            return LiveRunRecord(
                run_id=self.run_id,
                thread_id=self.thread_id,
                mode=self.mode,
                status=self.status,
                events_url=f"/api/glassbox/runs/{self.run_id}/events",
                resume_url=f"/api/glassbox/runs/{self.run_id}/resume",
                recording=self.recording,
                event_count=self.event_count,
                buffered_event_count=len(self.replay_buffer),
                quarantined_event_count=self.quarantined_event_count,
                redaction_count=self.redaction_count,
                pending_hitl_artifact_id=self.pending_hitl_artifact_id,
                pending_hitl_artifact=self.pending_hitl_artifact,
                created_at=self.created_at,
                updated_at=self.updated_at,
                error_message=self.error_message,
            )


def _is_on_loop(loop: asyncio.AbstractEventLoop | None) -> bool:
    if loop is None:
        return False
    try:
        return asyncio.get_running_loop() is loop
    except RuntimeError:
        return False


class HubEventSink:
    """EventSinkProtocol validating, scrubbing, recording, buffering, and fanning out SSE frames."""

    def __init__(
        self,
        hub: LiveRunHub,
        run: _ManagedRun,
        *,
        record_sink: NdjsonSink | None = None,
        quarantine_invalid: bool = False,
    ) -> None:
        self._hub: LiveRunHub = hub
        self._run: _ManagedRun = run
        self._record_sink: NdjsonSink | None = record_sink
        self._quarantine_invalid: bool = quarantine_invalid
        self._encoder: EventEncoder = EventEncoder()
        self._closed: bool = False
        self._in_redaction_warning: bool = False

    def _build_guardrail_warn_event(
        self,
        *,
        gate_id: str,
        gate_name: str,
        rule_category: RuleCategory,
        business_message: str,
        technical_detail: str,
        evidence_refs: list[str],
        source_metadata: GlassboxMetadata,
        finding_count: int,
    ) -> dict[str, Any]:
        utc_now = datetime.now(UTC)
        timestamp_ms = int(utc_now.timestamp() * 1000)
        payload = GuardrailEvaluatedPayload(
            gate_id=gate_id,
            gate_name=gate_name,
            verdict=GuardrailOutcome.WARN,
            rule_category=rule_category,
            business_message=business_message,
            technical_detail=technical_detail,
            evidence_refs=evidence_refs[:12],
            display_meta={"finding_count": finding_count, "redacted": True},
        )
        warn_md = GlassboxMetadata(
            repo_id=source_metadata.repo_id,
            node_id=source_metadata.node_id,
            stage=StageType.GUARDRAIL,
            iteration=source_metadata.iteration,
            emitted_at=utc_now,
            lineage_keys=dict(source_metadata.lineage_keys),
            lens_hint=LensHint.BOTH,
            access_context=source_metadata.access_context,
            telemetry=resolve_telemetry_pointers(
                config=self._hub.config,
                probe_active_contexts=False,
            ),
            display_meta={},
        )
        warn_event = CustomEvent(
            name=GlassboxEventName.GUARDRAIL_EVALUATED.value,
            value=payload.model_dump(mode="json", by_alias=True),
            timestamp=timestamp_ms,
            metadata={"glassbox": warn_md.model_dump(mode="json")},
        )
        return warn_event.model_dump(mode="json", by_alias=True)

    def record_quarantine(self, reason_code: str, *, emit_warn: bool = True) -> None:
        """Record a dropped malformed/policy-violating upstream frame without forwarding leaks."""
        warn_dict: dict[str, Any] | None = None
        with self._run.state_lock:
            self._run.quarantined_event_count += 1
            self._run.updated_at = datetime.now(UTC)
            latest_md = self._run.latest_metadata
            if (
                emit_warn
                and latest_md is not None
                and not self._in_redaction_warning
                and not self._run.is_terminal
            ):
                warn_dict = self._build_guardrail_warn_event(
                    gate_id="glassbox-sse-hub-quarantine",
                    gate_name="Glassbox Live SSE Hub Quarantine",
                    rule_category=RuleCategory.PHI_SAFETY,
                    business_message=(
                        "Quarantined an upstream SSE frame that violated glassbox.v1.1 "
                        "contract or port policy."
                    ),
                    technical_detail=f"Quarantined upstream frame: {reason_code}",
                    evidence_refs=[reason_code],
                    source_metadata=latest_md,
                    finding_count=1,
                )
        if warn_dict is not None:
            self._emit_internal(warn_dict, allow_redaction_warn=False)

    def _quarantine_or_raise(self, reason_code: str, message: str) -> None:
        if self._quarantine_invalid:
            self.record_quarantine(reason_code, emit_warn=True)
            return
        raise ValueError(message)

    def emit(self, event_dict: dict[str, Any]) -> None:
        """Validate, scrub, record, buffer, and fan out one AG-UI 1.0 event dictionary."""
        self._emit_internal(event_dict, allow_redaction_warn=True)

    def _emit_internal(self, event_dict: Any, *, allow_redaction_warn: bool) -> None:
        if self._closed:
            raise ValueError("Cannot emit to a closed HubEventSink.")
        if not isinstance(event_dict, Mapping):
            self._quarantine_or_raise("non_mapping_event", "Event payload must be a JSON object.")
            return

        scrubbed, findings = self._hub.scrubber.scrub_with_findings(event_dict, strict=False)

        banned_ports = _find_banned_ports_in_payload(scrubbed)
        if banned_ports:
            self._quarantine_or_raise(
                "banned_legacy_port",
                f"Prohibited legacy port(s) detected in live event: {', '.join(banned_ports[:4])}.",
            )
            return

        if _has_rfc6902_from_path_violation(scrubbed):
            self._quarantine_or_raise(
                "rfc6902_wire_alias",
                "RFC 6902 wire operation must use 'from', not 'from_path'.",
            )
            return

        try:
            validated_event = _AGUI_EVENT_ADAPTER.validate_python(scrubbed)
        except ValidationError:
            self._quarantine_or_raise(
                "agui_schema_error",
                "Live event failed AG-UI 1.0 schema validation.",
            )
            return

        raw_meta = getattr(validated_event, "metadata", None)
        if not isinstance(raw_meta, dict) or "glassbox" not in raw_meta:
            self._quarantine_or_raise(
                "missing_c1_metadata",
                "Live event is missing required metadata['glassbox'] C1 payload.",
            )
            return

        try:
            validated_md = GlassboxMetadata.model_validate(raw_meta["glassbox"])
        except ValidationError:
            self._quarantine_or_raise(
                "invalid_c1_metadata",
                "Live event failed C1 GlassboxMetadata validation.",
            )
            return

        if validated_event.type == EventType.CUSTOM:
            try:
                custom_payload = _CUSTOM_PAYLOAD_ADAPTER.validate_python(validated_event.value)
            except ValidationError:
                self._quarantine_or_raise(
                    "invalid_custom_payload",
                    "Live custom event failed glassbox.v1.1 custom payload validation.",
                )
                return
            if custom_payload.event_name.value != validated_event.name:
                self._quarantine_or_raise(
                    "custom_event_name_mismatch",
                    f"CustomEvent.name ({validated_event.name!r}) does not match "
                    f"value.event_name ({custom_payload.event_name.value!r}).",
                )
                return

        canonical_dict: dict[str, Any] = validated_event.model_dump(mode="json", by_alias=True)
        is_terminal = validated_event.type in _TERMINAL_EVENT_TYPES

        warn_dict: dict[str, Any] | None = None
        if findings and allow_redaction_warn and not self._in_redaction_warning:
            refs = [f"{finding.rule_name}@{finding.json_path}" for finding in findings[:12]]
            warn_dict = self._build_guardrail_warn_event(
                gate_id="glassbox-sse-hub-scrubber",
                gate_name="Glassbox Live SSE Hub Scrubber",
                rule_category=RuleCategory.PHI_SAFETY,
                business_message=(
                    f"Redacted {len(findings)} sensitive pattern(s) before live SSE emission."
                ),
                technical_detail="Redacted rules: " + ", ".join(refs),
                evidence_refs=refs,
                source_metadata=validated_md,
                finding_count=len(findings),
            )

        # If this event is terminal and triggered redaction, emit WARN first so SSE subscribers
        # receive the redaction warning before the terminal EOF event.
        if warn_dict is not None and is_terminal:
            self._emit_redaction_warn(warn_dict)

        self._commit_validated_event(
            canonical_dict=canonical_dict,
            validated_event=validated_event,
            validated_md=validated_md,
            is_terminal=is_terminal,
            had_redaction=bool(findings),
        )

        if warn_dict is not None and not is_terminal:
            self._emit_redaction_warn(warn_dict)

    def _emit_redaction_warn(self, warn_dict: dict[str, Any]) -> None:
        self._in_redaction_warning = True
        try:
            self._emit_internal(warn_dict, allow_redaction_warn=False)
        finally:
            self._in_redaction_warning = False

    def _commit_validated_event(
        self,
        *,
        canonical_dict: dict[str, Any],
        validated_event: Any,
        validated_md: GlassboxMetadata,
        is_terminal: bool,
        had_redaction: bool,
    ) -> None:
        encoded_body = self._encoder.encode(validated_event)
        with self._run.state_lock:
            # 1. Tee to NdjsonSink independently of SSE subscriber queues (slow SSE never drops).
            if self._record_sink is not None:
                try:
                    self._record_sink.emit(canonical_dict)
                except TraceBudgetExceededError:
                    if self._quarantine_invalid:
                        with suppress(Exception):
                            self._record_sink.close()
                        self._record_sink = None
                    else:
                        raise

            # 2. Assign monotonic 1-based sequence ID and format SSE frame.
            seq_id = self._run.next_seq_id
            self._run.next_seq_id += 1
            sse_frame = f"id: {seq_id}\n{encoded_body}"
            frame_bytes = len(sse_frame.encode("utf-8"))

            # 3. Buffer inside bounded replay buffer respecting BudgetGuard(max_bundle_bytes).
            self._append_bounded_buffer(
                _BufferedFrame(
                    seq_id=seq_id,
                    sse_frame=sse_frame,
                    byte_len=frame_bytes,
                    is_terminal=is_terminal,
                )
            )

            # 4. Update run counters, latest C1 metadata, and terminal lifecycle state.
            self._run.event_count += 1
            if had_redaction:
                self._run.redaction_count += 1
            self._run.latest_metadata = validated_md
            self._run.updated_at = datetime.now(UTC)
            if validated_event.type == EventType.RUN_FINISHED:
                self._run.status = LiveRunStatus.COMPLETED
                self._run.is_terminal = True
            elif validated_event.type == EventType.RUN_ERROR:
                self._run.status = LiveRunStatus.ERROR
                self._run.is_terminal = True
                raw_msg = getattr(validated_event, "message", None)
                if isinstance(raw_msg, str) and raw_msg and self._run.error_message is None:
                    self._run.error_message = raw_msg

            loop = self._run.loop

        # 5. Fan out to active SSE subscribers on the event loop thread (non-blocking).
        if _is_on_loop(loop):
            self._hub.deliver_frame_on_loop(self._run, seq_id, sse_frame, is_terminal)
        elif loop is not None and not loop.is_closed():
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(
                    self._hub.deliver_frame_on_loop,
                    self._run,
                    seq_id,
                    sse_frame,
                    is_terminal,
                )

    def _append_bounded_buffer(self, frame: _BufferedFrame) -> None:
        budget = self._run.replay_budget
        if frame.byte_len > budget.max_bytes:
            return
        if budget.bytes_written + frame.byte_len > budget.max_bytes:
            while (
                self._run.replay_buffer
                and self._buffered_byte_total() + frame.byte_len > budget.max_bytes
            ):
                self._run.replay_buffer.popleft()
            remaining_bytes = self._buffered_byte_total()
            budget.reset()
            if remaining_bytes > 0:
                budget.check_and_reserve(remaining_bytes)
        budget.check_and_reserve(frame.byte_len)
        self._run.replay_buffer.append(frame)

    def _buffered_byte_total(self) -> int:
        return sum(item.byte_len for item in self._run.replay_buffer)

    def flush(self) -> None:
        """Flush underlying optional NdjsonSink."""
        with self._run.state_lock:
            if self._record_sink is not None:
                self._record_sink.flush()

    def close(self) -> None:
        """Flush and close underlying optional NdjsonSink."""
        with self._run.state_lock:
            if not self._closed:
                self._closed = True
                if self._record_sink is not None:
                    try:
                        self._record_sink.close()
                    finally:
                        self._record_sink = None


class LiveRunHub:
    """In-memory AG-UI 1.0 live run coordinator, SSE replay hub, and HITL gate manager."""

    def __init__(
        self,
        *,
        config: GlassboxRuntimeConfig | None = None,
        keepalive_interval_s: float = 15.0,
        subscriber_queue_maxsize: int = 256,
        scrubber: PhiSecretScrubber | None = None,
    ) -> None:
        if keepalive_interval_s <= 0:
            raise ValueError("keepalive_interval_s must be > 0.")
        if isinstance(subscriber_queue_maxsize, bool) or subscriber_queue_maxsize < 1:
            raise ValueError("subscriber_queue_maxsize must be an integer >= 1.")

        self._config: GlassboxRuntimeConfig = (
            config if config is not None else load_runtime_config()
        )
        self._keepalive_interval_s: float = float(keepalive_interval_s)
        self._subscriber_queue_maxsize: int = subscriber_queue_maxsize
        self._scrubber: PhiSecretScrubber = (
            scrubber if scrubber is not None else PhiSecretScrubber()
        )
        self._runs: dict[str, _ManagedRun] = {}
        self._active_run_id: str | None = None
        self._hub_lock: threading.RLock = threading.RLock()

    @property
    def config(self) -> GlassboxRuntimeConfig:
        """Return the active GlassboxRuntimeConfig."""
        return self._config

    @property
    def scrubber(self) -> PhiSecretScrubber:
        """Return the PhiSecretScrubber instance used by this hub."""
        return self._scrubber

    @property
    def active_run_id(self) -> str | None:
        """Return the most recently started run_id, if any."""
        with self._hub_lock:
            return self._active_run_id

    @property
    def active_run_count(self) -> int:
        """Return the number of runs currently RUNNING or PAUSED_HITL."""
        with self._hub_lock:
            runs = list(self._runs.values())
        count = 0
        for run in runs:
            with run.state_lock:
                if run.status in {LiveRunStatus.RUNNING, LiveRunStatus.PAUSED_HITL}:
                    count += 1
        return count

    @property
    def run_count(self) -> int:
        """Return the total number of managed runs registered in this hub."""
        with self._hub_lock:
            return len(self._runs)

    def _get_managed_run(self, run_id: str) -> _ManagedRun:
        with self._hub_lock:
            run = self._runs.get(run_id)
        if run is None:
            raise RunNotFoundError(run_id)
        return run

    def get_run(self, run_id: str) -> LiveRunRecord:
        """Return an immutable status snapshot for run_id or raise RunNotFoundError."""
        return self._get_managed_run(run_id).snapshot()

    def list_runs(self) -> list[LiveRunRecord]:
        """Return status snapshots for all registered runs."""
        with self._hub_lock:
            runs = list(self._runs.values())
        return [run.snapshot() for run in runs]

    def deliver_frame_on_loop(
        self,
        run: _ManagedRun,
        seq_id: int,
        sse_frame: str,
        is_terminal: bool,
    ) -> None:
        """Fan out a single SSE frame to active subscribers on the event loop thread."""
        with run.state_lock:
            subscribers = list(run.subscribers)

        overflowed: list[_Subscriber] = []
        for sub in subscribers:
            if sub.overflowed or sub.closed:
                overflowed.append(sub)
                continue
            try:
                sub.queue.put_nowait((seq_id, sse_frame, is_terminal))
            except asyncio.QueueFull:
                sub.overflowed = True
                overflowed.append(sub)

        if overflowed:
            with run.state_lock:
                for sub in overflowed:
                    run.subscribers.discard(sub)

    def _close_run_streams(self, run: _ManagedRun) -> None:
        with run.state_lock:
            run.stream_closed = True
            loop = run.loop
            subscribers = list(run.subscribers)

        def _wake_all() -> None:
            for sub in subscribers:
                sub.closed = True
                with suppress(asyncio.QueueFull):
                    sub.queue.put_nowait(None)

        if _is_on_loop(loop):
            _wake_all()
        elif loop is not None and not loop.is_closed():
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(_wake_all)
        else:
            _wake_all()

    def subscribe(
        self,
        run_id: str,
        *,
        last_event_id: int | None = None,
    ) -> AsyncIterator[str]:
        """Return an async SSE frame iterator for run_id (raises KeyError if unknown)."""
        run = self._get_managed_run(run_id)
        return self._subscribe_stream(run, last_event_id=last_event_id)

    async def _subscribe_stream(
        self,
        run: _ManagedRun,
        *,
        last_event_id: int | None = None,
    ) -> AsyncIterator[str]:
        """Yield buffered and live SSE frames with Last-Event-ID resume and keepalives."""
        start_after = 0 if last_event_id is None else max(0, last_event_id)
        sub = _Subscriber(queue=asyncio.Queue(maxsize=self._subscriber_queue_maxsize))

        with run.state_lock:
            if run.loop is None:
                run.loop = asyncio.get_running_loop()
            snapshot_frames = [frame for frame in run.replay_buffer if frame.seq_id > start_after]
            already_closed = run.stream_closed
            if not already_closed and not (snapshot_frames and snapshot_frames[-1].is_terminal):
                run.subscribers.add(sub)

        last_yielded_seq = start_after
        try:
            for frame in snapshot_frames:
                if frame.seq_id > last_yielded_seq:
                    last_yielded_seq = frame.seq_id
                    yield frame.sse_frame
                if frame.is_terminal:
                    return

            if already_closed:
                return

            while True:
                if sub.overflowed:
                    return

                if not sub.queue.empty():
                    item = sub.queue.get_nowait()
                    if item is None:
                        return
                    seq_id, sse_frame, is_terminal = item
                    if seq_id > last_yielded_seq:
                        last_yielded_seq = seq_id
                        yield sse_frame
                    if is_terminal:
                        return
                    continue

                if sub.closed or run.stream_closed:
                    return

                try:
                    item = await asyncio.wait_for(
                        sub.queue.get(),
                        timeout=self._keepalive_interval_s,
                    )
                except TimeoutError:
                    if sub.overflowed or sub.closed or run.stream_closed:
                        return
                    yield ": keepalive\n\n"
                    continue

                if sub.overflowed or item is None:
                    return
                seq_id, sse_frame, is_terminal = item
                if seq_id > last_yielded_seq:
                    last_yielded_seq = seq_id
                    yield sse_frame
                if is_terminal:
                    return
        finally:
            with run.state_lock:
                run.subscribers.discard(sub)

    async def await_hitl_resolution(
        self,
        run_id: str,
        artifact: HitlDecisionArtifact,
        artifact_id: str,
    ) -> HitlResolution:
        """Pause run_id in PAUSED_HITL state and await a human HitlResolution."""
        run = self._get_managed_run(run_id)
        if not artifact_id.strip():
            raise ValueError("artifact_id must be a non-empty string.")

        loop = asyncio.get_running_loop()
        async with run.hitl_lock:
            with run.state_lock:
                if run.status in {LiveRunStatus.COMPLETED, LiveRunStatus.ERROR}:
                    raise HitlConflictError(
                        f"Cannot pause terminal run {run_id!r} (status={run.status.value!r})."
                    )
                if run.pending_hitl_future is not None and not run.pending_hitl_future.done():
                    raise HitlConflictError(f"Run {run_id!r} already has a pending HITL decision.")
                future: asyncio.Future[HitlResolution] = loop.create_future()
                run.status = LiveRunStatus.PAUSED_HITL
                run.pending_hitl_artifact_id = artifact_id
                run.pending_hitl_artifact = artifact
                run.pending_hitl_future = future
                run.updated_at = datetime.now(UTC)

        try:
            return await future
        finally:
            with run.state_lock:
                if run.pending_hitl_future is future:
                    run.pending_hitl_future = None
                    run.pending_hitl_artifact_id = None
                    run.pending_hitl_artifact = None
                    if run.status == LiveRunStatus.PAUSED_HITL:
                        run.status = LiveRunStatus.RUNNING
                    run.updated_at = datetime.now(UTC)

    async def submit_hitl_resolution(
        self,
        run_id: str,
        *,
        action: str,
        operator_note: str | None = None,
        resolved_by: str = "clinician_operator",
        artifact_id: str | None = None,
    ) -> tuple[str, HitlResolution, bool]:
        """Validate, scrub, and atomically resolve a paused HITL gate on run_id."""
        run = self._get_managed_run(run_id)

        async with run.hitl_lock:
            with run.state_lock:
                if (
                    run.status != LiveRunStatus.PAUSED_HITL
                    or run.pending_hitl_future is None
                    or run.pending_hitl_future.done()
                    or run.pending_hitl_artifact is None
                    or run.pending_hitl_artifact_id is None
                ):
                    raise HitlConflictError(
                        f"Run {run_id!r} is not currently paused awaiting HITL resolution."
                    )
                pending_artifact_id = run.pending_hitl_artifact_id
                pending_artifact = run.pending_hitl_artifact
                pending_future = run.pending_hitl_future
                latest_md = run.latest_metadata
                sink = run.sink

            if artifact_id is not None and artifact_id != pending_artifact_id:
                raise HitlConflictError(
                    f"Artifact ID mismatch: expected {pending_artifact_id!r}, got {artifact_id!r}."
                )

            try:
                canonical_action = normalize_hitl_action(action)
            except ValueError as exc:
                raise HitlValidationError(str(exc)) from None

            if canonical_action not in pending_artifact.available_actions:
                allowed = ", ".join(act.value for act in pending_artifact.available_actions)
                raise HitlValidationError(
                    f"Action {canonical_action.value!r} is not permitted for this gate "
                    f"(allowed: {allowed})."
                )

            scrub_input: dict[str, Any] = {
                "operator_note": operator_note if operator_note is not None else "",
                "resolved_by": resolved_by,
            }
            scrubbed_fields, findings = self._scrubber.scrub_with_findings(
                scrub_input,
                strict=False,
            )
            scrubbed_note = str(scrubbed_fields["operator_note"]).strip()
            scrubbed_resolver = str(scrubbed_fields["resolved_by"]).strip()

            if _find_banned_port_matches(scrubbed_note) or _find_banned_port_matches(
                scrubbed_resolver
            ):
                raise HitlValidationError(
                    "Operator note and resolved_by must not reference banned legacy ports."
                )

            if canonical_action == HitlAction.HUMAN_DENY_WITH_RATIONALE:
                if not scrubbed_note:
                    raise HitlValidationError(
                        "HUMAN_DENY_WITH_RATIONALE requires a non-empty operator rationale."
                    )
                final_rationale = scrubbed_note
            else:
                final_rationale = (
                    scrubbed_note
                    if scrubbed_note
                    else f"Operator selected {canonical_action.value} via live HITL workbench."
                )

            try:
                resolution = HitlResolution(
                    resolved_by=scrubbed_resolver,
                    action=canonical_action,
                    rationale=final_rationale,
                    resolved_at=datetime.now(UTC),
                )
            except ValidationError as exc:
                first_msg = (
                    str(exc.errors(include_input=False)[0].get("msg", "Invalid HITL resolution."))
                    if exc.errors(include_input=False)
                    else "Invalid HITL resolution."
                )
                raise HitlValidationError(_scrub_text(first_msg, self._scrubber)) from None

            redacted = bool(findings)
            if redacted and sink is not None:
                self._emit_hitl_redaction_warning(
                    run=run,
                    sink=sink,
                    findings=findings,
                    source_metadata=latest_md,
                )

            with run.state_lock:
                run.status = LiveRunStatus.RUNNING
                run.pending_hitl_artifact_id = None
                run.pending_hitl_artifact = None
                run.pending_hitl_future = None
                run.updated_at = datetime.now(UTC)

            pending_future.set_result(resolution)
            return pending_artifact_id, resolution, redacted

    def _emit_hitl_redaction_warning(
        self,
        *,
        run: _ManagedRun,
        sink: HubEventSink,
        findings: list[ScrubFinding],
        source_metadata: GlassboxMetadata | None,
    ) -> None:
        utc_now = datetime.now(UTC)
        timestamp_ms = int(utc_now.timestamp() * 1000)
        refs = [f"{finding.rule_name}@{finding.json_path}" for finding in findings[:12]]
        payload = GuardrailEvaluatedPayload(
            gate_id="glassbox-hitl-note-scrubber",
            gate_name="Glassbox HITL Operator Note Scrubber",
            verdict=GuardrailOutcome.WARN,
            rule_category=RuleCategory.PHI_SAFETY,
            business_message=(
                f"Redacted {len(findings)} sensitive pattern(s) from operator HITL resolution."
            ),
            technical_detail="Redacted rules: " + ", ".join(refs),
            evidence_refs=refs,
            display_meta={"finding_count": len(findings), "redacted": True},
        )
        base_md = source_metadata or GlassboxMetadata(
            repo_id=run.repo_id,
            node_id="hitl_gate",
            stage=StageType.HITL,
            iteration=1,
            emitted_at=utc_now,
            lineage_keys={},
            lens_hint=LensHint.BOTH,
            access_context=run.access_context,
            telemetry=resolve_telemetry_pointers(
                config=self._config,
                probe_active_contexts=False,
            ),
            display_meta={},
        )
        warn_md = GlassboxMetadata(
            repo_id=base_md.repo_id,
            node_id=base_md.node_id,
            stage=StageType.GUARDRAIL,
            iteration=base_md.iteration,
            emitted_at=utc_now,
            lineage_keys=dict(base_md.lineage_keys),
            lens_hint=LensHint.BOTH,
            access_context=base_md.access_context,
            telemetry=resolve_telemetry_pointers(
                config=self._config,
                probe_active_contexts=False,
            ),
            display_meta={},
        )
        warn_event = CustomEvent(
            name=GlassboxEventName.GUARDRAIL_EVALUATED.value,
            value=payload.model_dump(mode="json", by_alias=True),
            timestamp=timestamp_ms,
            metadata={"glassbox": warn_md.model_dump(mode="json")},
        )
        sink.emit(warn_event.model_dump(mode="json", by_alias=True))

    def _emit_synthetic_run_error(
        self,
        *,
        run: _ManagedRun,
        hub_sink: HubEventSink,
        message: str,
        code: str,
    ) -> None:
        utc_now = datetime.now(UTC)
        timestamp_ms = int(utc_now.timestamp() * 1000)
        with run.state_lock:
            base_md = run.latest_metadata
        if base_md is not None:
            err_md = GlassboxMetadata(
                repo_id=base_md.repo_id,
                node_id=base_md.node_id,
                stage=base_md.stage,
                iteration=base_md.iteration,
                emitted_at=utc_now,
                lineage_keys=dict(base_md.lineage_keys),
                lens_hint=LensHint.BOTH,
                access_context=base_md.access_context,
                telemetry=resolve_telemetry_pointers(
                    config=self._config,
                    probe_active_contexts=False,
                ),
                display_meta={},
            )
        else:
            err_md = GlassboxMetadata(
                repo_id=run.repo_id,
                node_id="live_runtime",
                stage=StageType.SERVING,
                iteration=1,
                emitted_at=utc_now,
                lineage_keys={},
                lens_hint=LensHint.BOTH,
                access_context=run.access_context,
                telemetry=resolve_telemetry_pointers(
                    config=self._config,
                    probe_active_contexts=False,
                ),
                display_meta={},
            )
        err_event = RunErrorEvent(
            message=message,
            code=code,
            timestamp=timestamp_ms,
            metadata={"glassbox": err_md.model_dump(mode="json")},
        )
        hub_sink.emit(err_event.model_dump(mode="json", by_alias=True))

    def _validate_identifier(self, value: str, *, field_name: str) -> str:
        cleaned = value.strip()
        if not cleaned or cleaned != value:
            raise ValueError(f"{field_name} must be a non-empty identifier without outer spaces.")
        if self._scrubber.scan_raw_text(cleaned, json_path=f"${field_name}"):
            raise ValueError(f"{field_name} contains prohibited secret or host-path patterns.")
        return cleaned

    def start_runner_run(
        self,
        run_factory: LiveRunFactory,
        *,
        record_path: Path | None = None,
        params: Mapping[str, Any] | None = None,
        run_id: str | None = None,
        thread_id: str | None = None,
        repo_id: str = "glassbox-live",
        access_context: AccessContext | None = None,
    ) -> LiveRunRecord:
        """Spawn a background live runner streaming through HubEventSink (+ optional record)."""
        resolved_run_id = (
            self._validate_identifier(run_id, field_name="run_id")
            if run_id is not None
            else f"run-{uuid.uuid4().hex[:12]}"
        )
        resolved_thread_id = (
            self._validate_identifier(thread_id, field_name="thread_id")
            if thread_id is not None
            else f"thr-{uuid.uuid4().hex[:12]}"
        )
        resolved_repo_id = self._validate_identifier(repo_id, field_name="repo_id")
        resolved_access_context = (
            access_context
            if access_context is not None
            else AccessContext(
                auth_mode=AuthMode.LOCAL_SYNTHETIC,
                principal_label="glassbox_live_operator",
                allowed_scopes=["glassbox:live"],
                masked_columns=[],
                has_token_present=False,
                fail_closed_enforced=True,
            )
        )

        loop = asyncio.get_running_loop()
        ndjson_sink = (
            NdjsonSink(
                record_path,
                max_bytes=self._config.max_bundle_bytes,
                mode="w",
                flush_each=True,
            )
            if record_path is not None
            else None
        )

        run = _ManagedRun(
            run_id=resolved_run_id,
            thread_id=resolved_thread_id,
            mode="runner",
            repo_id=resolved_repo_id,
            access_context=resolved_access_context,
            recording=ndjson_sink is not None,
            replay_budget=BudgetGuard(max_bytes=self._config.max_bundle_bytes),
            loop=loop,
        )
        hub_sink = HubEventSink(
            self,
            run,
            record_sink=ndjson_sink,
            quarantine_invalid=False,
        )
        run.sink = hub_sink

        with self._hub_lock:
            if resolved_run_id in self._runs:
                hub_sink.close()
                raise ValueError(f"Duplicate live run_id: {resolved_run_id!r}.")
            self._runs[resolved_run_id] = run
            self._active_run_id = resolved_run_id

        emitter = GlassboxEmitter(
            repo_id=resolved_repo_id,
            access_context=resolved_access_context,
            sink=hub_sink,
            runtime_config=self._config,
            strict_scrub=True,
        )

        run_params = copy.deepcopy(dict(params)) if params is not None else {}

        async def _hitl_responder(
            artifact: HitlDecisionArtifact,
            artifact_id: str,
        ) -> HitlResolution:
            return await self.await_hitl_resolution(resolved_run_id, artifact, artifact_id)

        async def _execute_runner() -> None:
            try:
                await run_factory(
                    emitter,
                    _hitl_responder,
                    resolved_run_id,
                    resolved_thread_id,
                    run_params,
                )
            except asyncio.CancelledError:
                with run.state_lock:
                    if run.status not in {LiveRunStatus.COMPLETED, LiveRunStatus.ERROR}:
                        run.status = LiveRunStatus.ERROR
                        run.error_message = "Run cancelled."
                        run.updated_at = datetime.now(UTC)
                raise
            except Exception as exc:
                safe_msg = _scrub_text(str(exc) or type(exc).__name__, self._scrubber)
                with run.state_lock:
                    run.error_message = safe_msg
                    already_terminal = run.is_terminal
                if not already_terminal:
                    with suppress(Exception):
                        self._emit_synthetic_run_error(
                            run=run,
                            hub_sink=hub_sink,
                            message=safe_msg,
                            code=type(exc).__name__,
                        )
                with run.state_lock:
                    run.status = LiveRunStatus.ERROR
                    run.updated_at = datetime.now(UTC)
            else:
                with run.state_lock:
                    if run.status not in {LiveRunStatus.COMPLETED, LiveRunStatus.ERROR}:
                        run.status = LiveRunStatus.COMPLETED
                        run.updated_at = datetime.now(UTC)
            finally:
                with suppress(Exception):
                    emitter.flush()
                with suppress(Exception):
                    emitter.close()
                self._close_run_streams(run)

        run.task = loop.create_task(_execute_runner(), name=f"glassbox-runner-{resolved_run_id}")
        return run.snapshot()

    def start_attach_run(
        self,
        upstream_url: str,
        *,
        bound_host: str,
        bound_port: int,
        record_path: Path | None = None,
        run_id: str | None = None,
        http_client: httpx.AsyncClient | None = None,
        resolver: Callable[..., Any] | None = None,
    ) -> LiveRunRecord:
        """Attach to a validated loopback SSE stream with quarantine and optional recording."""
        validated_url = validate_attach_url(
            upstream_url,
            bound_host=bound_host,
            bound_port=bound_port,
            resolver=resolver,
        )
        resolved_run_id = (
            self._validate_identifier(run_id, field_name="run_id")
            if run_id is not None
            else f"attach-{uuid.uuid4().hex[:12]}"
        )
        resolved_thread_id = f"thr-{resolved_run_id}"
        default_access = AccessContext(
            auth_mode=AuthMode.LOCAL_SYNTHETIC,
            principal_label="glassbox_attach_proxy",
            allowed_scopes=["glassbox:attach"],
            masked_columns=[],
            has_token_present=False,
            fail_closed_enforced=True,
        )

        loop = asyncio.get_running_loop()
        ndjson_sink = (
            NdjsonSink(
                record_path,
                max_bytes=self._config.max_bundle_bytes,
                mode="w",
                flush_each=True,
            )
            if record_path is not None
            else None
        )

        run = _ManagedRun(
            run_id=resolved_run_id,
            thread_id=resolved_thread_id,
            mode="attach",
            repo_id="glassbox-attach",
            access_context=default_access,
            recording=ndjson_sink is not None,
            replay_budget=BudgetGuard(max_bytes=self._config.max_bundle_bytes),
            loop=loop,
        )
        hub_sink = HubEventSink(
            self,
            run,
            record_sink=ndjson_sink,
            quarantine_invalid=True,
        )
        run.sink = hub_sink

        with self._hub_lock:
            if resolved_run_id in self._runs:
                hub_sink.close()
                raise ValueError(f"Duplicate live run_id: {resolved_run_id!r}.")
            self._runs[resolved_run_id] = run
            self._active_run_id = resolved_run_id

        def _process_sse_data(raw_payload: str) -> None:
            stripped = raw_payload.strip()
            if not stripped:
                return
            try:
                parsed = json.loads(stripped, parse_constant=_reject_json_constant)
            except (json.JSONDecodeError, ValueError):
                hub_sink.record_quarantine("malformed_json", emit_warn=True)
                return
            if not isinstance(parsed, dict):
                hub_sink.record_quarantine("non_object_json", emit_warn=True)
                return
            hub_sink.emit(parsed)

        async def _consume_upstream() -> None:
            owns_client = http_client is None
            client = (
                http_client
                if http_client is not None
                else httpx.AsyncClient(
                    follow_redirects=False,
                    timeout=httpx.Timeout(connect=10.0, read=None, write=10.0, pool=10.0),
                )
            )
            try:
                async with client.stream(
                    "GET",
                    validated_url,
                    headers={"Accept": "text/event-stream"},
                    follow_redirects=False,
                ) as response:
                    if response.status_code != 200:
                        raise RuntimeError(
                            f"Upstream SSE endpoint returned HTTP {response.status_code} "
                            "(redirects and non-200 responses are rejected)."
                        )

                    data_lines: list[str] = []
                    async for raw_line in response.aiter_lines():
                        line = raw_line.rstrip("\r")
                        if line == "":
                            if data_lines:
                                _process_sse_data("\n".join(data_lines))
                                data_lines.clear()
                            continue
                        if line.startswith(":"):
                            continue
                        if line.startswith("data:"):
                            payload_piece = line[5:]
                            if payload_piece.startswith(" "):
                                payload_piece = payload_piece[1:]
                            data_lines.append(payload_piece)

                    if data_lines:
                        _process_sse_data("\n".join(data_lines))
                        data_lines.clear()
            except asyncio.CancelledError:
                with run.state_lock:
                    if run.status not in {LiveRunStatus.COMPLETED, LiveRunStatus.ERROR}:
                        run.status = LiveRunStatus.ERROR
                        run.error_message = "Attach stream cancelled."
                        run.updated_at = datetime.now(UTC)
                raise
            except Exception as exc:
                safe_msg = _scrub_text(str(exc) or type(exc).__name__, self._scrubber)
                with run.state_lock:
                    run.error_message = safe_msg
                    already_terminal = run.is_terminal
                if not already_terminal:
                    with suppress(Exception):
                        self._emit_synthetic_run_error(
                            run=run,
                            hub_sink=hub_sink,
                            message=safe_msg,
                            code=type(exc).__name__,
                        )
                with run.state_lock:
                    run.status = LiveRunStatus.ERROR
                    run.updated_at = datetime.now(UTC)
            else:
                with run.state_lock:
                    if run.status not in {LiveRunStatus.COMPLETED, LiveRunStatus.ERROR}:
                        run.status = LiveRunStatus.COMPLETED
                        run.updated_at = datetime.now(UTC)
            finally:
                with suppress(Exception):
                    hub_sink.flush()
                with suppress(Exception):
                    hub_sink.close()
                if owns_client:
                    with suppress(Exception):
                        await client.aclose()
                self._close_run_streams(run)

        run.task = loop.create_task(_consume_upstream(), name=f"glassbox-attach-{resolved_run_id}")
        return run.snapshot()

    async def wait_for_run(self, run_id: str) -> LiveRunRecord:
        """Await completion of the background task for run_id and return its final snapshot."""
        run = self._get_managed_run(run_id)
        task = run.task
        if task is not None and not task.done():
            await asyncio.shield(task)
        return run.snapshot()

    async def shutdown(self) -> None:
        """Cancel all active background tasks, wake all subscribers, and close all sinks cleanly."""
        with self._hub_lock:
            runs = list(self._runs.values())

        tasks: list[asyncio.Task[None]] = []
        for run in runs:
            with run.state_lock:
                future = run.pending_hitl_future
                if future is not None and not future.done():
                    future.cancel()
                task = run.task
                if task is not None and not task.done():
                    task.cancel()
                    tasks.append(task)

        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

        for run in runs:
            self._close_run_streams(run)
            with run.state_lock:
                sink = run.sink
            if sink is not None:
                with suppress(Exception):
                    sink.close()
