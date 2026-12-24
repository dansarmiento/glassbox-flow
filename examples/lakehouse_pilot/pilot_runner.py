"""Pure-Python offline Lakehouse Migration showcase runner (Zero-JVM, M4)."""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

from examples.lakehouse_pilot.stage0_loader import (
    AGGREGATE_ALLOWED_USD,
    COHORT_ROLLUP_TOTAL_ROWS,
    DEFAULT_LINEAGE_KEYS,
    LAKEHOUSE_REPO_ID,
    LAKEHOUSE_TOPOLOGY_ID,
    ZIPFIAN_SEED,
    ZIPFIAN_TOTAL_ROWS,
    build_lakehouse_topology,
    build_stage0_builder,
    default_access_context,
    generate_gold_cohort_rollup_rows,
)

from src.config import load_runtime_config
from src.contracts.artifacts import (
    AstCheckResult,
    ChartHint,
    CheckSeverity,
    CodeGateArtifact,
    DiffHighlight,
    EngineTelemetry,
    ExecutionStatus,
    ExecutionSummary,
    KpiTone,
    MetricCompareArtifact,
    MetricValueType,
    OperatorHighlight,
    RichVisualArtifact,
    SummaryKpi,
    TableDeltaArtifact,
    VisualRenderer,
)
from src.contracts.schemas import (
    ArtifactRole,
    ColumnValueType,
    GlassboxRuntimeConfig,
    GuardrailOutcome,
    LensHint,
    RuleCategory,
    StageType,
    TableColumnSchema,
    TelemetryPointers,
    TraceBundleReceipt,
)
from src.sdk.batch_helpers import (
    build_metric_compare_artifact,
    build_spark_plan_code_gate,
    build_table_delta_artifact,
    format_decimal_str,
)
from src.sdk.emitter import GlassboxEmitter
from src.sdk.scrubber import PhiSecretScrubber
from src.sdk.sinks import NdjsonSink
from src.sdk.telemetry import resolve_telemetry_pointers
from src.sdk.validator import TraceValidator

__all__ = [
    "build_executive_rich_visuals",
    "build_explain_code_gate",
    "build_parity_table_delta",
    "build_performance_metric_compares",
    "main",
    "run_lakehouse_pilot_offline",
]

_OTEL_TRACE_ID: Final[str] = "7c91e4b2a0384fd18e6b92045c7a31de"
_MLFLOW_TRACE_ID: Final[str] = "tr-lh-showcase-202701"
_EXPERIMENT_ID: Final[str] = "2"
_PHOENIX_PROJECT: Final[str] = "glassbox"
_BASE_TIMESTAMP: Final[datetime] = datetime(2026, 12, 23, 14, 0, 0, tzinfo=UTC)

_SPARK_PHYSICAL_PLAN: Final[str] = "\n".join(
    [
        "== Physical Plan ==",
        "AdaptiveSparkPlan isFinalPlan=true (9)",
        (
            "+- HashAggregate(keys=[cohort_id#12, region#14], "
            "functions=[sum(allowed_amount_usd#18), count(distinct patient_key#11)]) (8)"
        ),
        "   +- AQEShuffleRead coalesced (7)",
        "      +- ShuffleQueryStage 2 (6)",
        (
            "         +- BroadcastHashJoin [cohort_id#12], [cohort_id#41], "
            "Inner, BuildRight (5)  -- AQE converted from SortMergeJoin"
        ),
        "            :- AQEShuffleRead coalesced and skewed (4)",
        "            :  +- ShuffleQueryStage 1 (3)",
        (
            "            :     +- FileScan parquet omop_claims "
            "[cohort_id#12, region#14, allowed_amount_usd#18] "
            "PartitionFilters: [service_month = 2026-12], "
            "PushedFilters: [IsNotNull(cohort_id)] (2)"
        ),
        (
            "            +- BroadcastExchange "
            "HashedRelationBroadcastMode(List(input[0, string, false])) (1)"
        ),
        "               +- FileScan parquet dim_omop_cohorts [cohort_id#41, policy#42] (0)",
    ]
)

_SCORECARD_MARKDOWN: Final[str] = "\n".join(
    [
        "| Metric / Cohort | DuckDB Reference | PySpark Migrated | Parity Delta | Status |",
        "| --- | ---: | ---: | ---: | --- |",
        (
            "| Aggregate Allowed Amount (480 cohorts) "
            "| $84,219,504.75 | $84,219,504.75 | $0.00 | PASS |"
        ),
        ("| Hot-Key Cohort (`omop-hot-01`) | $35,372,191.99 | $35,372,191.99 | $0.00 | PASS |"),
        (
            "| Rare Cohort (`omop-rare-98`, patients) "
            "| <10 (Suppressed) | <10 (Suppressed) | 0 leaks | SUPPRESSED |"
        ),
        (
            "| Rare Cohort (`omop-rare-99`, patients) "
            "| <10 (Suppressed) | <10 (Suppressed) | 0 leaks | SUPPRESSED |"
        ),
        "| Skew Join Wall-Clock Runtime | 48.16 s | 28.00 s | 1.72x faster | PASS |",
        "| Delta Files Scanned (Commit v42) | 70 files | 20 files | 71.4% skipped | PASS |",
        "| Disk Spill Bytes | 0 B | 0 B | 0 B | PASS |",
    ]
)


def build_parity_table_delta(
    *,
    lineage_keys: Mapping[str, str] | None = None,
) -> TableDeltaArtifact:
    """Build C6 TableDeltaArtifact certifying $0.00 decimal_str parity and <10 suppression."""
    resolved_lineage = dict(DEFAULT_LINEAGE_KEYS)
    if lineage_keys is not None:
        resolved_lineage.update(lineage_keys)

    gold_rows = generate_gold_cohort_rollup_rows()
    aggregate_str = format_decimal_str(
        sum((Decimal(row["total_allowed_usd"]) for row in gold_rows), Decimal("0.00"))
    )
    if Decimal(aggregate_str) != AGGREGATE_ALLOWED_USD:
        raise ValueError(f"Expected aggregate {AGGREGATE_ALLOWED_USD}, got {aggregate_str}.")

    columns = [
        TableColumnSchema(name="cohort_id", value_type=ColumnValueType.STRING, nullable=False),
        TableColumnSchema(name="region", value_type=ColumnValueType.STRING, nullable=False),
        TableColumnSchema(name="patient_count", value_type=ColumnValueType.INTEGER, nullable=False),
        TableColumnSchema(
            name="total_allowed_usd",
            value_type=ColumnValueType.DECIMAL_STR,
            nullable=False,
        ),
        TableColumnSchema(
            name="parity_delta_usd",
            value_type=ColumnValueType.DECIMAL_STR,
            nullable=False,
        ),
    ]

    diff_highlights = [
        DiffHighlight(
            column="total_allowed_usd",
            metric_label="Aggregate Monetary Parity (USD)",
            before_value=aggregate_str,
            after_value=aggregate_str,
            delta_value=format_decimal_str(Decimal("0.00")),
            is_parity_pass=True,
        ),
        DiffHighlight(
            column="patient_count",
            metric_label="OMOP Small-Cell Suppression (<10)",
            before_value="<10 (Suppressed)",
            after_value="<10 (Suppressed)",
            delta_value="0 leaks (2 cohorts)",
            is_parity_pass=True,
        ),
        DiffHighlight(
            column="parity_delta_usd",
            metric_label="Max Per-Cohort Drift (USD)",
            before_value="0.00",
            after_value="0.00",
            delta_value="0.00",
            is_parity_pass=True,
        ),
    ]

    return build_table_delta_artifact(
        table_name="gold_omop_claims_rollup",
        before_label="DuckDB Reference Engine",
        after_label="PySpark Migrated Candidate",
        columns=columns,
        before_rows=gold_rows,
        after_rows=gold_rows,
        decimal_columns=("total_allowed_usd", "parity_delta_usd"),
        count_columns=("patient_count",),
        suppression_threshold=10,
        policy_code="OMOP_SMALL_CELL_LT10",
        sort_keys=("cohort_id",),
        lineage_keys=resolved_lineage,
        lineage_key_field="cohort_id",
        before_row_count=COHORT_ROLLUP_TOTAL_ROWS,
        after_row_count=COHORT_ROLLUP_TOTAL_ROWS,
        before_null_rate=0.0,
        after_null_rate=0.0,
        diff_highlights=diff_highlights,
        display_meta={
            "parity_delta_usd": "0.00",
            "aggregate_usd": aggregate_str,
            "suppressed_cells": 2,
            "parity_matched": True,
        },
    )


def build_explain_code_gate() -> CodeGateArtifact:
    """Build C5 CodeGateArtifact(spark_plan) with AQE BroadcastHashJoin and Delta pruning."""
    ast_checks = [
        AstCheckResult(
            check_id="spark-plan-01",
            rule_name="aqe_join_conversion_verified",
            passed=True,
            severity=CheckSeverity.INFO,
            message=(
                "Verified SortMergeJoin -> BroadcastHashJoin optimization in AdaptiveSparkPlan."
            ),
        ),
        AstCheckResult(
            check_id="spark-plan-02",
            rule_name="aqe_skew_split_active",
            passed=True,
            severity=CheckSeverity.INFO,
            message="AQEShuffleRead coalesced and skewed splits hot Zipfian key omop-hot-01.",
        ),
        AstCheckResult(
            check_id="spark-plan-03",
            rule_name="delta_partition_pruning_active",
            passed=True,
            severity=CheckSeverity.INFO,
            message="FileScan parquet prunes 50 of 70 Delta data files (71.4% skipping).",
        ),
    ]
    operator_highlights = [
        OperatorHighlight(
            line_start=6,
            line_end=6,
            operator="SortMergeJoin -> BroadcastHashJoin",
            note=(
                "AQE dynamically converted SortMergeJoin to BroadcastHashJoin on "
                "dim_omop_cohorts, removing the right-side shuffle exchange."
            ),
            severity=CheckSeverity.INFO,
        ),
        OperatorHighlight(
            line_start=7,
            line_end=7,
            operator="AQEShuffleRead coalesced and skewed",
            note=(
                "AQE skew join split redistributed hot Zipfian cohort omop-hot-01 across "
                "balanced sub-partitions with 0 bytes disk spill."
            ),
            severity=CheckSeverity.INFO,
        ),
        OperatorHighlight(
            line_start=9,
            line_end=9,
            operator="FileScan parquet",
            note=(
                "Delta Lake partition filters and Z-order min/max stats skipped 50/70 files "
                "(71.4% I/O reduction)."
            ),
            severity=CheckSeverity.INFO,
        ),
    ]
    execution_summary = ExecutionSummary(
        status=ExecutionStatus.PASSED,
        engine="Spark 4.0 Photon / AQE (plan capture)",
        summary=(
            "EXPLAIN FORMATTED certified SortMergeJoin -> BroadcastHashJoin conversion, "
            "AQE skew split, and 71.4% Delta partition pruning."
        ),
        duration_ms=18.5,
        rows_affected=ZIPFIAN_TOTAL_ROWS,
    )
    return build_spark_plan_code_gate(
        plan_text=_SPARK_PHYSICAL_PLAN,
        ast_checks=ast_checks,
        operator_highlights=operator_highlights,
        execution_summary=execution_summary,
        display_meta={
            "aqe_skew": True,
            "join_strategy": "BroadcastHashJoin",
            "spill_bytes": 0,
        },
    )


def _shared_engine_telemetry() -> EngineTelemetry:
    return EngineTelemetry(
        shuffle_read_bytes=184_549_376,
        shuffle_write_bytes=142_606_336,
        disk_spill_bytes=0,
        delta_files_scanned=20,
        delta_files_skipped=50,
        delta_commit_version=42,
        output_checksum_match=True,
    )


def build_performance_metric_compares() -> list[tuple[str, str, str, MetricCompareArtifact]]:
    """Build all 4 ChartHint MetricCompareArtifact variants for delta_perf_benchmark."""
    telemetry = _shared_engine_telemetry()

    bar_pair = build_metric_compare_artifact(
        comparison_title="Skew Join Wall-Clock Runtime",
        unit="seconds",
        baseline_label="Baseline Unoptimized Spark",
        baseline_value="48.16",
        current_label="AQE Skew + Delta Skipping",
        current_value="28.00",
        delta_badge="1.72x speedup | 71.4% Delta files skipped",
        chart_hint=ChartHint.BAR_PAIR,
        value_type=MetricValueType.DECIMAL_STR,
        engine_telemetry=telemetry,
        display_meta={"speedup": "1.72x", "files_skipped_pct": "71.4%", "spill_bytes": 0},
    )

    partition_bars = build_metric_compare_artifact(
        comparison_title="Hot-Key Partition Skew Share",
        unit="%",
        baseline_label="Baseline Zipfian Hot Partition",
        baseline_value="42.00",
        current_label="AQE Split Balanced Partitions",
        current_value="8.50",
        delta_badge="4.94x skew reduction | 200 -> 248 partitions",
        chart_hint=ChartHint.PARTITION_BARS,
        value_type=MetricValueType.DECIMAL_STR,
        engine_telemetry=telemetry,
        display_meta={
            "partitions_before": 200,
            "partitions_after": 248,
            "hot_key_share": "0.42",
        },
    )

    grid_skip = build_metric_compare_artifact(
        comparison_title="Delta Lake Data Skipping",
        unit="files",
        baseline_label="Total Delta Table Files",
        baseline_value=70,
        current_label="Delta Files Scanned",
        current_value=20,
        delta_badge="50/70 files skipped (71.4%)",
        chart_hint=ChartHint.GRID_SKIP,
        value_type=MetricValueType.INTEGER,
        engine_telemetry=telemetry,
        display_meta={"files_total": 70, "files_scanned": 20, "files_skipped": 50},
    )

    gauge = build_metric_compare_artifact(
        comparison_title="Monetary Parity & SLA Compliance",
        unit="%",
        baseline_label="Pre-Migration Decimal Audit",
        baseline_value="98.40",
        current_label="Post-Migration Certified Parity",
        current_value="100.00",
        delta_badge="$0.00 parity variance | 100.00% SLA",
        chart_hint=ChartHint.GAUGE,
        value_type=MetricValueType.DECIMAL_STR,
        engine_telemetry=telemetry,
        display_meta={"parity_delta_usd": "0.00", "sla_target_pct": "100.00"},
    )

    return [
        (
            "art-lh-mc-bar-pair",
            "Achieved 1.72x skew join speedup (48.16s -> 28.00s) with 0 bytes disk spill.",
            "bar_pair benchmark: 20 scanned / 50 skipped files at Delta commit v42.",
            bar_pair,
        ),
        (
            "art-lh-mc-partition-bars",
            "Reduced hot-key partition skew share from 42.00% to 8.50% via AQE split.",
            "partition_bars benchmark: 200 baseline partitions split into 248 balanced tasks.",
            partition_bars,
        ),
        (
            "art-lh-mc-grid-skip",
            "Skipped 50 of 70 Delta Lake data files (71.4% I/O pruned) on commit v42.",
            "grid_skip benchmark: 20 scanned vs 50 skipped Parquet files via Z-order stats.",
            grid_skip,
        ),
        (
            "art-lh-mc-gauge",
            "Certified 100.00% monetary parity compliance ($0.00 variance across $84.22M).",
            "gauge benchmark: all 480 cohort rollups matched DuckDB SHA-256 reference.",
            gauge,
        ),
    ]


def _build_plotly_visual() -> RichVisualArtifact:
    spec: dict[str, Any] = {
        "data": [
            {
                "type": "bar",
                "name": "Wall-Clock Runtime (s)",
                "x": ["Baseline Skew", "AQE + BHJ + Liquid"],
                "y": [48.16, 28.0],
                "marker": {"color": ["#F59E0B", "#22D3EE"]},
                "xaxis": "x",
                "yaxis": "y",
            },
            {
                "type": "scatter",
                "mode": "lines+markers",
                "name": "Commit Latency Trend (s)",
                "x": ["v38", "v39", "v40", "v41", "v42"],
                "y": [48.16, 41.2, 34.8, 30.1, 28.0],
                "line": {"color": "#10B981", "width": 2.5},
                "marker": {"color": "#22D3EE", "size": 7},
                "xaxis": "x2",
                "yaxis": "y2",
            },
        ],
        "layout": {
            "paper_bgcolor": "#090D14",
            "plot_bgcolor": "#111827",
            "font": {"family": "Inter, sans-serif", "color": "#E5E7EB"},
            "title": "Zipfian 1.2M Skew Speedup (1.72x) & Commit Latency Trend",
            "grid": {"rows": 1, "columns": 2, "pattern": "independent"},
            "xaxis": {"title": "Execution Mode", "gridcolor": "#1F2937"},
            "yaxis": {"title": "Seconds", "gridcolor": "#1F2937"},
            "xaxis2": {"title": "Delta Commit", "gridcolor": "#1F2937"},
            "yaxis2": {"title": "Seconds", "gridcolor": "#1F2937"},
            "showlegend": True,
        },
    }
    return RichVisualArtifact(
        renderer=VisualRenderer.PLOTLY_JSON,
        spec=spec,
        caption=(
            "2-panel Obsidian benchmark comparing skew runtime reduction (bar) "
            "and Delta commit-over-commit latency convergence (scatter)."
        ),
        summary_kpis=[
            SummaryKpi(label="Skew Speedup", value="1.72x", tone=KpiTone.POSITIVE),
            SummaryKpi(label="Delta File Skip", value="71.4%", tone=KpiTone.POSITIVE),
            SummaryKpi(
                label="Monetary Parity Delta",
                value="0.00",
                unit="USD",
                tone=KpiTone.POSITIVE,
            ),
            SummaryKpi(label="Disk Spill", value="0", unit="bytes", tone=KpiTone.NEUTRAL),
        ],
        display_meta={"theme": "obsidian", "panels": 2, "trace_types": "bar+scatter"},
    )


def _build_geojson_visual() -> RichVisualArtifact:
    regions: list[dict[str, Any]] = [
        {
            "id": "us-northeast",
            "region": "Northeast",
            "cohort_count": 142,
            "allowed_total_usd": "39583167.22",
            "parity_delta_usd": "0.00",
            "suppressed_cohorts": 0,
            "polygon": [
                [[-80.5, 39.5], [-67.0, 39.5], [-67.0, 47.0], [-80.5, 47.0], [-80.5, 39.5]]
            ],
            "centroid": [-73.8, 42.8],
        },
        {
            "id": "us-midwest",
            "region": "Midwest",
            "cohort_count": 118,
            "allowed_total_usd": "16869720.95",
            "parity_delta_usd": "0.00",
            "suppressed_cohorts": 1,
            "polygon": [
                [[-104.0, 37.0], [-80.5, 37.0], [-80.5, 49.0], [-104.0, 49.0], [-104.0, 37.0]]
            ],
            "centroid": [-91.5, 42.5],
        },
        {
            "id": "us-south",
            "region": "South",
            "cohort_count": 124,
            "allowed_total_usd": "14335735.81",
            "parity_delta_usd": "0.00",
            "suppressed_cohorts": 1,
            "polygon": [
                [[-106.5, 25.5], [-75.5, 25.5], [-75.5, 37.0], [-106.5, 37.0], [-106.5, 25.5]]
            ],
            "centroid": [-89.0, 32.0],
        },
        {
            "id": "us-west",
            "region": "West",
            "cohort_count": 96,
            "allowed_total_usd": "13430880.77",
            "parity_delta_usd": "0.00",
            "suppressed_cohorts": 0,
            "polygon": [
                [[-124.5, 32.5], [-104.0, 32.5], [-104.0, 49.0], [-124.5, 49.0], [-124.5, 32.5]]
            ],
            "centroid": [-115.0, 40.5],
        },
    ]

    features: list[dict[str, Any]] = []
    for entry in regions:
        shared_props = {
            "region": entry["region"],
            "cohort_count": entry["cohort_count"],
            "allowed_total_usd": entry["allowed_total_usd"],
            "parity_delta_usd": entry["parity_delta_usd"],
            "suppressed_cohorts": entry["suppressed_cohorts"],
        }
        features.append(
            {
                "type": "Feature",
                "id": f"{entry['id']}-boundary",
                "geometry": {"type": "Polygon", "coordinates": entry["polygon"]},
                "properties": {**shared_props, "feature_role": "region_boundary"},
            }
        )
        features.append(
            {
                "type": "Feature",
                "id": f"{entry['id']}-centroid",
                "geometry": {"type": "Point", "coordinates": entry["centroid"]},
                "properties": {**shared_props, "feature_role": "region_centroid"},
            }
        )

    spec: dict[str, Any] = {
        "type": "FeatureCollection",
        "features": features,
    }
    return RichVisualArtifact(
        renderer=VisualRenderer.GEOJSON_MAP,
        spec=spec,
        caption=(
            "Synthetic US regional OMOP claims rollup footprint across 4 regions "
            "(480 cohorts, $84,219,504.75 aggregate, $0.00 parity variance)."
        ),
        summary_kpis=[
            SummaryKpi(label="US Synthetic Regions", value="4", tone=KpiTone.NEUTRAL),
            SummaryKpi(label="Total Cohorts", value="480", tone=KpiTone.NEUTRAL),
            SummaryKpi(
                label="Regional Parity Delta",
                value="0.00",
                unit="USD",
                tone=KpiTone.POSITIVE,
            ),
            SummaryKpi(
                label="Small-Cell Protected",
                value="2",
                unit="cohorts",
                tone=KpiTone.WARNING,
            ),
        ],
        display_meta={"crs": "WGS84", "regions": 4, "synthetic_only": True},
    )


def _build_markdown_visual() -> RichVisualArtifact:
    return RichVisualArtifact(
        renderer=VisualRenderer.MARKDOWN_TABLE,
        spec=_SCORECARD_MARKDOWN,
        caption=(
            "Executive Lakehouse Migration Scorecard certifying $0.00 monetary parity "
            "and OMOP <10 (Suppressed) small-cell privacy."
        ),
        summary_kpis=[
            SummaryKpi(label="Aggregate Parity", value="$0.00", tone=KpiTone.POSITIVE),
            SummaryKpi(label="Privacy Policy", value="OMOP <10", tone=KpiTone.WARNING),
            SummaryKpi(label="Runtime Speedup", value="1.72x", tone=KpiTone.POSITIVE),
        ],
        display_meta={"rows": 7, "policy": "OMOP_SMALL_CELL_LT10"},
    )


def build_executive_rich_visuals() -> list[tuple[str, str, str, RichVisualArtifact]]:
    """Build all 3 RichVisualArtifact renderers for executive_visual_pack."""
    return [
        (
            "art-lh-rv-plotly",
            "Executive dual-panel Plotly chart: 1.72x skew speedup & commit latency trend.",
            "Declarative Plotly JSON layout.grid (bar + scatter) with Obsidian dark tokens.",
            _build_plotly_visual(),
        ),
        (
            "art-lh-rv-geojson",
            "Synthetic US regional OMOP claims GeoJSON footprint with $0.00 regional parity.",
            "WGS84 FeatureCollection containing 4 regional Polygons and 4 centroid Points.",
            _build_geojson_visual(),
        ),
        (
            "art-lh-rv-markdown",
            "Executive Lakehouse Migration Scorecard with $0.00 parity and <10 suppression.",
            "Markdown summary table reconciling DuckDB Reference vs PySpark Migrated.",
            _build_markdown_visual(),
        ),
    ]


class _DeterministicClock:
    """Deterministic UTC wall clock and monotonic clock for bit-exact showcase traces."""

    def __init__(self, start_utc: datetime = _BASE_TIMESTAMP, step_seconds: int = 4) -> None:
        self._current_utc = start_utc
        self._step = timedelta(seconds=step_seconds)
        self._mono = 1000.0

    def now_utc(self) -> datetime:
        ts = self._current_utc
        self._current_utc = self._current_utc + self._step
        return ts

    def monotonic(self) -> float:
        val = self._mono
        self._mono += 0.042
        return val


def _make_telemetry(
    *,
    span_seq: int,
    config: GlassboxRuntimeConfig,
    latency_ms: float | None = None,
) -> TelemetryPointers:
    return resolve_telemetry_pointers(
        otel_trace_id=_OTEL_TRACE_ID,
        otel_span_id=f"22b091cc0ed1{span_seq:04x}",
        mlflow_trace_id=_MLFLOW_TRACE_ID,
        latency_ms=latency_ms,
        experiment_id=_EXPERIMENT_ID,
        phoenix_project=_PHOENIX_PROJECT,
        config=config,
        probe_active_contexts=False,
    )


def run_lakehouse_pilot_offline(
    *,
    output_path: Path,
    runtime_config: GlassboxRuntimeConfig | None = None,
    thread_id: str = "thread-lh-showcase-202701",
    run_id: str = "run-lh-showcase-202701-01",
) -> TraceBundleReceipt:
    """Emit a deterministic Zero-JVM Lakehouse showcase trace and return its C8 receipt."""
    cfg = runtime_config if runtime_config is not None else load_runtime_config()
    topology = build_lakehouse_topology()
    lineage_keys = dict(DEFAULT_LINEAGE_KEYS)
    clock = _DeterministicClock()
    span_counter = 0

    def next_telemetry(latency_ms: float | None = None) -> TelemetryPointers:
        nonlocal span_counter
        span_counter += 1
        return _make_telemetry(span_seq=span_counter, config=cfg, latency_ms=latency_ms)

    sink = NdjsonSink(output_path, max_bytes=cfg.max_bundle_bytes)
    emitter = GlassboxEmitter(
        repo_id=LAKEHOUSE_REPO_ID,
        access_context=default_access_context(),
        sink=sink,
        strict_scrub=True,
        default_lineage_keys=lineage_keys,
        default_display_meta={"seed": ZIPFIAN_SEED, "rows": ZIPFIAN_TOTAL_ROWS},
        runtime_config=cfg,
        experiment_id=_EXPERIMENT_ID,
        phoenix_project=_PHOENIX_PROJECT,
        clock=clock.now_utc,
        monotonic_clock=clock.monotonic,
        probe_active_telemetry=False,
    )

    with (
        emitter,
        emitter.run(
            thread_id=thread_id,
            run_id=run_id,
            node_id="origin_zipfian",
            stage=StageType.ORIGIN,
            finish_node_id="gold_omop_serving",
            finish_stage=StageType.SERVING,
            lineage_keys=lineage_keys,
        ) as run_ctx,
    ):
        # 1. Stage 0: origin_zipfian
        with emitter.stage(
            node_id="origin_zipfian",
            stage=StageType.ORIGIN,
            step_name="origin_zipfian",
        ):
            emitter.declare_topology(
                topology,
                node_id="origin_zipfian",
                stage=StageType.ORIGIN,
                telemetry=next_telemetry(),
            )
            stage0_builder = build_stage0_builder(lineage_keys=lineage_keys)
            stage0_builder.emit(
                emitter,
                artifact_id="art-lh-origin-001",
                node_id="origin_zipfian",
                business_caption=(
                    "Generated 1,200,000 synthetic Zipfian OMOP claims rows "
                    "(seed=202701, alpha=1.35, zero PHI)."
                ),
                dev_notes=(
                    "100% synthetic Zipfian dataset anchored on cohort_id=omop-hot-01 "
                    "for DuckDB-vs-PySpark parity certification."
                ),
                artifact_display_meta={"seed": ZIPFIAN_SEED, "rows": ZIPFIAN_TOTAL_ROWS},
                lens_hint=LensHint.BOTH,
                lineage_keys=lineage_keys,
            )

        # Edge 1 -> 2
        emitter.emit_edge_traversed(
            edge_id="lh-sc-e-1",
            source_node_id="origin_zipfian",
            target_node_id="duckdb_pyspark_parity",
            stage=StageType.SILVER,
            condition_label="1_200_000_zipfian_rows",
            latency_ms=42.0,
            telemetry=next_telemetry(latency_ms=42.0),
        )

        # 2. duckdb_pyspark_parity (C6 TableDeltaArtifact)
        with emitter.stage(
            node_id="duckdb_pyspark_parity",
            stage=StageType.SILVER,
            step_name="duckdb_pyspark_parity",
        ):
            table_delta = build_parity_table_delta(lineage_keys=lineage_keys)
            emitter.emit_artifact(
                artifact_id="art-lh-table-002",
                role=ArtifactRole.INTERMEDIATE,
                payload=table_delta,
                business_caption=(
                    "Certified $0.00 DuckDB-vs-PySpark parity across $84,219,504.75 "
                    "with OMOP <10 small-cell suppression."
                ),
                dev_notes=(
                    "Exact post-suppression SHA-256 parity across 480 OMOP cohorts "
                    "with cohort_id=omop-hot-01 pinned first."
                ),
                node_id="duckdb_pyspark_parity",
                stage=StageType.SILVER,
                artifact_display_meta={
                    "parity_matched": True,
                    "delta_usd": "0.00",
                    "suppressed_cells": 2,
                },
                lens_hint=LensHint.BOTH,
                latency_ms=218.4,
                telemetry=next_telemetry(latency_ms=218.4),
            )

        # Edge 2 -> 3
        emitter.emit_edge_traversed(
            edge_id="lh-sc-e-2",
            source_node_id="duckdb_pyspark_parity",
            target_node_id="spark_explain_gate",
            stage=StageType.GOLD,
            condition_label="parity_verified",
            latency_ms=9.0,
            telemetry=next_telemetry(latency_ms=9.0),
        )

        # 3. spark_explain_gate (C5 CodeGateArtifact)
        with emitter.stage(
            node_id="spark_explain_gate",
            stage=StageType.GOLD,
            step_name="spark_explain_gate",
        ):
            code_gate = build_explain_code_gate()
            emitter.emit_artifact(
                artifact_id="art-lh-explain-003",
                role=ArtifactRole.INTERMEDIATE,
                payload=code_gate,
                business_caption=(
                    "Verified Spark plan converted SortMergeJoin -> BroadcastHashJoin "
                    "and split skewed partitions with zero disk spill."
                ),
                dev_notes=(
                    "EXPLAIN FORMATTED verified AQE BroadcastHashJoin, "
                    "AQEShuffleRead coalesced and skewed, and 71.4% Delta pruning."
                ),
                node_id="spark_explain_gate",
                stage=StageType.GOLD,
                artifact_display_meta={
                    "aqe_skew": True,
                    "join_converted": "BroadcastHashJoin",
                    "spill_bytes": 0,
                },
                lens_hint=LensHint.BOTH,
                latency_ms=18.5,
                telemetry=next_telemetry(latency_ms=18.5),
            )

        # Edge 3 -> 4
        emitter.emit_edge_traversed(
            edge_id="lh-sc-e-3",
            source_node_id="spark_explain_gate",
            target_node_id="delta_perf_benchmark",
            stage=StageType.GOLD,
            condition_label="plan_checks_passed",
            latency_ms=7.5,
            telemetry=next_telemetry(latency_ms=7.5),
        )

        # 4. delta_perf_benchmark (all 4 MetricCompareArtifact ChartHint variants)
        with emitter.stage(
            node_id="delta_perf_benchmark",
            stage=StageType.GOLD,
            step_name="delta_perf_benchmark",
        ):
            for (
                artifact_id,
                caption,
                dev_notes,
                metric_artifact,
            ) in build_performance_metric_compares():
                emitter.emit_artifact(
                    artifact_id=artifact_id,
                    role=ArtifactRole.INTERMEDIATE,
                    payload=metric_artifact,
                    business_caption=caption,
                    dev_notes=dev_notes,
                    node_id="delta_perf_benchmark",
                    stage=StageType.GOLD,
                    artifact_display_meta={
                        "chart_hint": metric_artifact.chart_hint.value,
                        "unit": metric_artifact.unit,
                    },
                    lens_hint=LensHint.BOTH,
                    latency_ms=70.0,
                    telemetry=next_telemetry(latency_ms=70.0),
                )

        # Edge 4 -> 5
        emitter.emit_edge_traversed(
            edge_id="lh-sc-e-4",
            source_node_id="delta_perf_benchmark",
            target_node_id="executive_visual_pack",
            stage=StageType.GOLD,
            condition_label="benchmarks_verified",
            latency_ms=8.2,
            telemetry=next_telemetry(latency_ms=8.2),
        )

        # 5. executive_visual_pack (all 3 RichVisualArtifact renderers)
        with emitter.stage(
            node_id="executive_visual_pack",
            stage=StageType.GOLD,
            step_name="executive_visual_pack",
        ):
            for artifact_id, caption, dev_notes, visual_artifact in build_executive_rich_visuals():
                emitter.emit_artifact(
                    artifact_id=artifact_id,
                    role=ArtifactRole.OUTPUT,
                    payload=visual_artifact,
                    business_caption=caption,
                    dev_notes=dev_notes,
                    node_id="executive_visual_pack",
                    stage=StageType.GOLD,
                    artifact_display_meta={
                        "renderer": visual_artifact.renderer.value,
                        "kpis": len(visual_artifact.summary_kpis),
                    },
                    lens_hint=LensHint.BUSINESS,
                    latency_ms=34.0,
                    telemetry=next_telemetry(latency_ms=34.0),
                )

        # Edge 5 -> 6
        emitter.emit_edge_traversed(
            edge_id="lh-sc-e-5",
            source_node_id="executive_visual_pack",
            target_node_id="obo_rls_guardrail",
            stage=StageType.GUARDRAIL,
            condition_label="visual_pack_emitted",
            latency_ms=5.1,
            telemetry=next_telemetry(latency_ms=5.1),
        )

        # 6. obo_rls_guardrail
        with emitter.stage(
            node_id="obo_rls_guardrail",
            stage=StageType.GUARDRAIL,
            step_name="obo_rls_guardrail",
        ):
            emitter.emit_guardrail_evaluated(
                gate_id="gate-obo-rls-01",
                gate_name="Fail-Closed Unity Catalog OBO RLS Gate",
                verdict=GuardrailOutcome.PASS,
                rule_category=RuleCategory.RLS_POLICY,
                business_message=(
                    "Row-level security verified under On-Behalf-Of user identity "
                    "with zero raw token leakage."
                ),
                technical_detail=(
                    "auth_mode=obo_rls, has_token_present=True, fail_closed_enforced=True, "
                    "masked=[beneficiary_hash, small_cell_patient_count]."
                ),
                node_id="obo_rls_guardrail",
                stage=StageType.GUARDRAIL,
                evidence_refs=["art-lh-table-002"],
                payload_display_meta={"auth_mode": "obo_rls", "fail_closed": True},
                latency_ms=6.8,
                telemetry=next_telemetry(latency_ms=6.8),
            )

        # Edge 6 -> 7
        emitter.emit_edge_traversed(
            edge_id="lh-sc-e-6",
            source_node_id="obo_rls_guardrail",
            target_node_id="gold_omop_serving",
            stage=StageType.SERVING,
            condition_label="obo_rls_passed",
            latency_ms=4.5,
            telemetry=next_telemetry(latency_ms=4.5),
        )

        # 7. gold_omop_serving
        with emitter.stage(
            node_id="gold_omop_serving",
            stage=StageType.SERVING,
            step_name="gold_omop_serving",
        ):
            run_ctx.result = {
                "topology_id": LAKEHOUSE_TOPOLOGY_ID,
                "aggregate_allowed_usd": format_decimal_str(AGGREGATE_ALLOWED_USD),
                "parity_delta_usd": "0.00",
                "parity_matched": True,
                "speedup": "1.72x",
                "files_skipped_pct": 71.4,
                "suppressed_cells": 2,
                "metric_compare_charts": 4,
                "rich_visual_renderers": 3,
            }

        emitter.flush()

    validator = TraceValidator(max_bundle_bytes=cfg.max_bundle_bytes)
    return validator.validate_ndjson(output_path)


def _export_static_bundle_lazy(
    *,
    trace_path: Path,
    export_dir: Path,
    dist_dir: Path | None,
    title: str | None,
    force: bool,
    config: GlassboxRuntimeConfig,
) -> dict[str, Any]:
    """Lazily import static export helpers so pilot_runner stays decoupled at import time."""
    static_app_mod = importlib.import_module("src.server.static_app")
    export_cmd_mod = importlib.import_module("src.cli.export_cmd")

    scrubber = PhiSecretScrubber()
    cleaned_title: str | None = None
    if title is not None:
        cleaned_title, title_err = export_cmd_mod.validate_export_title(title, scrubber=scrubber)
        if title_err is not None:
            raise ValueError(title_err)

    if export_dir.exists() and not export_dir.is_dir():
        raise ValueError("Export destination exists and is not a directory.")
    if export_dir.is_dir() and any(export_dir.iterdir()) and not force:
        raise ValueError("Export destination is non-empty (pass --force to overwrite).")

    prepared, reports = static_app_mod.prepare_validated_traces([trace_path], config=config)
    if not prepared or any(not rep.passed or rep.receipt is None for rep in reports):
        raise ValueError("Generated trace failed validation during static export.")

    resolved_dist = static_app_mod.resolve_dist_dir(dist_dir)
    manifest_payload = static_app_mod.build_manifest_payload(
        prepared,
        mode="export",
        config=config,
    )
    export_cmd_mod.stage_and_promote_export(
        prepared=prepared,
        dist_dir=resolved_dist,
        out=export_dir,
        manifest_payload=manifest_payload,
        cleaned_title=cleaned_title,
    )

    export_summary: dict[str, Any] = {
        "passed": True,
        "manifest": "traces/manifest.json",
        "nojekyll": True,
        "trace_count": len(prepared),
        "traces": [entry["file"] for entry in manifest_payload["traces"]],
    }
    if cleaned_title is not None:
        export_summary["title"] = cleaned_title
    return export_summary


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m examples.lakehouse_pilot.pilot_runner",
        description="Deterministic Zero-JVM Lakehouse Migration showcase trace generator (M4).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Destination path for the validated .gbx.ndjson trace bundle.",
    )
    parser.add_argument(
        "--export-dir",
        type=Path,
        default=None,
        help="Optional output directory to lazily build a static HTML export bundle.",
    )
    parser.add_argument(
        "--dist-dir",
        type=Path,
        default=None,
        help="Optional built frontend dist directory when using --export-dir.",
    )
    parser.add_argument(
        "--title",
        type=str,
        default=None,
        help="Optional custom HTML <title> when using --export-dir.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite an existing non-empty --export-dir.",
    )
    parser.add_argument(
        "--json",
        dest="json_output",
        action="store_true",
        help="Print clean JSON receipt to stdout with scrubbed paths.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint writing + validating the deterministic Lakehouse showcase trace."""
    parser = _build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    scrubber = PhiSecretScrubber()
    cfg = load_runtime_config()

    receipt = run_lakehouse_pilot_offline(output_path=args.out, runtime_config=cfg)
    payload: dict[str, Any] = receipt.model_dump(mode="json")

    if args.export_dir is not None:
        try:
            export_summary = _export_static_bundle_lazy(
                trace_path=args.out,
                export_dir=args.export_dir,
                dist_dir=args.dist_dir,
                title=args.title,
                force=args.force,
                config=cfg,
            )
        except (ValueError, FileNotFoundError) as exc:
            safe_err = str(scrubber.scrub_and_validate({"err": str(exc)}, strict=False)["err"])
            if args.json_output:
                sys.stdout.write(
                    json.dumps({"passed": False, "errors": [safe_err]}, ensure_ascii=False) + "\n"
                )
            else:
                sys.stderr.write(f"Export failed: {safe_err}\n")
            return 1
        payload["export"] = export_summary

    scrubbed_payload = scrubber.scrub_and_validate(payload, strict=True)
    if args.json_output:
        sys.stdout.write(json.dumps(scrubbed_payload, ensure_ascii=False) + "\n")
    else:
        short_sha = (receipt.sha256 or "")[:12]
        sys.stdout.write(
            f"Lakehouse showcase trace validated: {receipt.trace_path} "
            f"({receipt.event_count} events, {receipt.byte_size:,} bytes, sha256={short_sha})\n"
        )
        if "export" in scrubbed_payload:
            sys.stdout.write("Static export bundle written: traces/manifest.json + .nojekyll\n")
    return 0 if receipt.passed else 1


if __name__ == "__main__":
    sys.exit(main())
