"""Public exports for the glassbox-flow Python SDK (M1)."""

from __future__ import annotations

from src.sdk.batch_helpers import (
    build_metric_compare_artifact,
    build_spark_plan_code_gate,
    build_table_delta_artifact,
    compute_parity_checksum,
    format_decimal_str,
    suppress_small_cells,
)
from src.sdk.budget import (
    BudgetGuard,
    SampleRowCapExceededError,
    SizeBudgetEnforcer,
    TraceBudgetExceededError,
    cap_sample_rows,
    encode_ndjson_line,
    trim_text_with_meta,
)
from src.sdk.emitter import (
    GlassboxEmitter,
    GlassboxEmitterProtocol,
    NoOpEmitter,
    RunContext,
    StageContext,
    create_emitter,
)
from src.sdk.scrubber import (
    PhiSecretScrubber,
    ScrubCategory,
    ScrubFinding,
    ScrubViolationError,
)
from src.sdk.sinks import (
    CompositeSink,
    MemoryListSink,
    NdjsonSink,
)
from src.sdk.stage0 import Stage0ManifestBuilder
from src.sdk.telemetry import (
    build_deep_links,
    resolve_telemetry_pointers,
)
from src.sdk.validator import (
    TraceValidationError,
    TraceValidationIssue,
    TraceValidationReport,
    TraceValidator,
)

__all__ = [
    "BudgetGuard",
    "CompositeSink",
    "GlassboxEmitter",
    "GlassboxEmitterProtocol",
    "MemoryListSink",
    "NdjsonSink",
    "NoOpEmitter",
    "PhiSecretScrubber",
    "RunContext",
    "SampleRowCapExceededError",
    "ScrubCategory",
    "ScrubFinding",
    "ScrubViolationError",
    "SizeBudgetEnforcer",
    "Stage0ManifestBuilder",
    "StageContext",
    "TraceBudgetExceededError",
    "TraceValidationError",
    "TraceValidationIssue",
    "TraceValidationReport",
    "TraceValidator",
    "build_deep_links",
    "build_metric_compare_artifact",
    "build_spark_plan_code_gate",
    "build_table_delta_artifact",
    "cap_sample_rows",
    "compute_parity_checksum",
    "create_emitter",
    "encode_ndjson_line",
    "format_decimal_str",
    "resolve_telemetry_pointers",
    "suppress_small_cells",
    "trim_text_with_meta",
]
