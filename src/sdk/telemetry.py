"""Read-only telemetry pointer resolution and deep-link construction (OTel + MLflow)."""

from __future__ import annotations

import importlib
from typing import Final

from src.config import load_runtime_config
from src.contracts.schemas import (
    DeepLinks,
    GlassboxRuntimeConfig,
    TelemetryPointers,
    TokenUsage,
)

__all__ = [
    "build_deep_links",
    "resolve_telemetry_pointers",
]

_ZERO_TRACE_ID: Final[str] = "0" * 32
_ZERO_SPAN_ID: Final[str] = "0" * 16


def _normalize_id(value: str | None, *, zero_sentinel: str | None = None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if zero_sentinel is not None and cleaned == zero_sentinel:
        return None
    return cleaned


def _probe_active_otel_ids() -> tuple[str | None, str | None]:
    """Lazily inspect an active OpenTelemetry span without requiring opentelemetry installed."""
    try:
        otel_trace = importlib.import_module("opentelemetry.trace")
    except Exception:
        return None, None

    try:
        get_current_span = getattr(otel_trace, "get_current_span", None)
        if not callable(get_current_span):
            return None, None
        span = get_current_span()
        if span is None:
            return None, None
        get_span_context = getattr(span, "get_span_context", None)
        if not callable(get_span_context):
            return None, None
        span_context = get_span_context()
        if span_context is None:
            return None, None
        if not bool(getattr(span_context, "is_valid", False)):
            return None, None

        raw_trace_id = getattr(span_context, "trace_id", 0)
        raw_span_id = getattr(span_context, "span_id", 0)
        if (
            isinstance(raw_trace_id, bool)
            or not isinstance(raw_trace_id, int)
            or isinstance(raw_span_id, bool)
            or not isinstance(raw_span_id, int)
            or raw_trace_id <= 0
            or raw_span_id <= 0
        ):
            return None, None

        return f"{raw_trace_id:032x}", f"{raw_span_id:016x}"
    except Exception:
        return None, None


def _probe_active_mlflow_trace_id() -> str | None:
    """Lazily inspect an active MLflow 3 trace without requiring mlflow installed."""
    try:
        mlflow_mod = importlib.import_module("mlflow")
    except Exception:
        return None

    try:
        get_active_trace_id = getattr(mlflow_mod, "get_active_trace_id", None)
        if callable(get_active_trace_id):
            trace_id = get_active_trace_id()
            if isinstance(trace_id, str) and trace_id.strip():
                return trace_id.strip()

        get_active_span = getattr(mlflow_mod, "get_current_active_span", None)
        if callable(get_active_span):
            span = get_active_span()
            if span is not None:
                for attr in ("request_id", "trace_id"):
                    candidate = getattr(span, attr, None)
                    if isinstance(candidate, str) and candidate.strip():
                        return candidate.strip()
    except Exception:
        return None
    return None


def build_deep_links(
    *,
    mlflow_trace_id: str | None = None,
    otel_trace_id: str | None = None,
    experiment_id: str = "1",
    phoenix_project: str = "glassbox",
    config: GlassboxRuntimeConfig | None = None,
) -> DeepLinks:
    """Construct validated read-only MLflow (:5050) and Phoenix (:6007) deep links."""
    cfg = config if config is not None else load_runtime_config()
    clean_mlflow = _normalize_id(mlflow_trace_id)
    clean_otel = _normalize_id(otel_trace_id, zero_sentinel=_ZERO_TRACE_ID)

    mlflow_url = (
        f"{cfg.mlflow_uri.rstrip('/')}/#/experiments/{experiment_id}/traces/{clean_mlflow}"
        if clean_mlflow is not None
        else None
    )
    phoenix_url = (
        f"{cfg.phoenix_uri.rstrip('/')}/projects/{phoenix_project}/traces/{clean_otel}"
        if clean_otel is not None
        else None
    )
    return DeepLinks(mlflow_url=mlflow_url, phoenix_url=phoenix_url)


def resolve_telemetry_pointers(
    *,
    otel_trace_id: str | None = None,
    otel_span_id: str | None = None,
    mlflow_trace_id: str | None = None,
    gen_ai_operation: str | None = None,
    token_usage: TokenUsage | None = None,
    latency_ms: float | None = None,
    experiment_id: str = "1",
    phoenix_project: str = "glassbox",
    config: GlassboxRuntimeConfig | None = None,
    probe_active_contexts: bool = True,
) -> TelemetryPointers:
    """Resolve explicit and optional active OTel/MLflow context into C1 TelemetryPointers."""
    resolved_otel_trace_id = _normalize_id(otel_trace_id, zero_sentinel=_ZERO_TRACE_ID)
    resolved_otel_span_id = _normalize_id(otel_span_id, zero_sentinel=_ZERO_SPAN_ID)
    resolved_mlflow_trace_id = _normalize_id(mlflow_trace_id)

    if probe_active_contexts:
        if resolved_otel_trace_id is None or resolved_otel_span_id is None:
            active_trace_id, active_span_id = _probe_active_otel_ids()
            if resolved_otel_trace_id is None:
                resolved_otel_trace_id = active_trace_id
            if resolved_otel_span_id is None:
                resolved_otel_span_id = active_span_id
        if resolved_mlflow_trace_id is None:
            resolved_mlflow_trace_id = _probe_active_mlflow_trace_id()

    deep_links = build_deep_links(
        mlflow_trace_id=resolved_mlflow_trace_id,
        otel_trace_id=resolved_otel_trace_id,
        experiment_id=experiment_id,
        phoenix_project=phoenix_project,
        config=config,
    )
    return TelemetryPointers(
        otel_trace_id=resolved_otel_trace_id,
        otel_span_id=resolved_otel_span_id,
        mlflow_trace_id=resolved_mlflow_trace_id,
        gen_ai_operation=gen_ai_operation,
        token_usage=token_usage,
        latency_ms=latency_ms,
        deep_links=deep_links,
    )
