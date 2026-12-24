"""Server layer for local replay, live SSE streaming, and static trace bundles (M2-M3)."""

from __future__ import annotations

from src.server.live_app import create_live_app
from src.server.sse_hub import (
    HitlConflictError,
    HitlValidationError,
    HubEventSink,
    LiveRunFactory,
    LiveRunHub,
    LiveRunRecord,
    LiveRunStatus,
    RunNotFoundError,
    normalize_hitl_action,
    resolve_confined_record_path,
    validate_attach_url,
)
from src.server.static_app import (
    PreparedTrace,
    build_manifest_payload,
    create_replay_app,
    prepare_validated_traces,
    resolve_dist_dir,
    sanitize_trace_slug,
)

__all__ = [
    "HitlConflictError",
    "HitlValidationError",
    "HubEventSink",
    "LiveRunFactory",
    "LiveRunHub",
    "LiveRunRecord",
    "LiveRunStatus",
    "PreparedTrace",
    "RunNotFoundError",
    "build_manifest_payload",
    "create_live_app",
    "create_replay_app",
    "normalize_hitl_action",
    "prepare_validated_traces",
    "resolve_confined_record_path",
    "resolve_dist_dir",
    "sanitize_trace_slug",
    "validate_attach_url",
]
