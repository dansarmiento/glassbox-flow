"""Tests for pure-Python batch lakehouse helpers (C5/C6/C7, Zero-JVM)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from src.contracts import (
    SUPPRESSED_CELL_MARKER,
    AstCheckResult,
    ChartHint,
    CheckSeverity,
    CodeLanguage,
    ColumnValueType,
    EngineTelemetry,
    ExecutionStatus,
    ExecutionSummary,
    MetricValueType,
    SnapshotSide,
    TableColumnSchema,
)
from src.sdk import (
    build_metric_compare_artifact,
    build_spark_plan_code_gate,
    build_table_delta_artifact,
    compute_parity_checksum,
    format_decimal_str,
    suppress_small_cells,
)


def test_format_decimal_str_valid_rounding_and_rejections() -> None:
    assert format_decimal_str(Decimal("1234.5")) == "1234.50"
    assert format_decimal_str(42) == "42.00"
    assert format_decimal_str(42, places=0) == "42"
    assert format_decimal_str(" 19.995 ") == "20.00"
    assert format_decimal_str(Decimal("1.005")) == "1.01"
    assert format_decimal_str(Decimal("-1.005")) == "-1.01"
    assert format_decimal_str(Decimal("-0.001")) == "0.00"
    assert format_decimal_str(Decimal("-0.00")) == "0.00"
    assert format_decimal_str(Decimal("1e6")) == "1000000.00"
    assert format_decimal_str(Decimal("0.12345"), places=4) == "0.1235"

    with pytest.raises(TypeError, match="raw float"):
        format_decimal_str(12.34)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="bool"):
        format_decimal_str(True)
    with pytest.raises(ValueError, match="finite"):
        format_decimal_str(Decimal("NaN"))
    with pytest.raises(ValueError, match="finite"):
        format_decimal_str(Decimal("Infinity"))
    with pytest.raises(ValueError, match="currency"):
        format_decimal_str("$100.00")
    with pytest.raises(ValueError, match="currency"):
        format_decimal_str("1,000.00")
    with pytest.raises(ValueError, match="places"):
        format_decimal_str(Decimal("1.00"), places=-1)


def test_suppress_small_cells_threshold_zero_and_non_mutation() -> None:
    rows = [
        {"cohort_id": "c-zero", "patient_count": 0, "flag": True},
        {"cohort_id": "c-one", "patient_count": 1, "flag": False},
        {"cohort_id": "c-nine", "patient_count": 9, "flag": True},
        {"cohort_id": "c-ten", "patient_count": 10, "flag": False},
        {"cohort_id": "c-none", "patient_count": None, "flag": False},
    ]

    out, suppressed = suppress_small_cells(
        rows,
        count_columns=("patient_count", "flag"),
        threshold=10,
        suppress_zero=False,
        snapshot=SnapshotSide.AFTER,
    )
    # Caller input is never mutated.
    assert rows[1]["patient_count"] == 1
    assert out[0]["patient_count"] == 0
    assert out[1]["patient_count"] == SUPPRESSED_CELL_MARKER
    assert out[2]["patient_count"] == SUPPRESSED_CELL_MARKER
    assert out[3]["patient_count"] == 10
    assert out[4]["patient_count"] is None
    # Booleans are ignored even if passed in count_columns.
    assert out[0]["flag"] is True
    assert [(c.snapshot, c.row_index, c.column, c.display_value) for c in suppressed] == [
        (SnapshotSide.AFTER, 1, "patient_count", SUPPRESSED_CELL_MARKER),
        (SnapshotSide.AFTER, 2, "patient_count", SUPPRESSED_CELL_MARKER),
    ]

    out_with_zero, suppressed_with_zero = suppress_small_cells(
        rows,
        count_columns=("patient_count",),
        threshold=10,
        suppress_zero=True,
        snapshot=SnapshotSide.BEFORE,
    )
    assert out_with_zero[0]["patient_count"] == SUPPRESSED_CELL_MARKER
    assert [c.row_index for c in suppressed_with_zero] == [0, 1, 2]
    assert all(c.snapshot == SnapshotSide.BEFORE for c in suppressed_with_zero)


def test_compute_parity_checksum_order_independent_and_mismatch() -> None:
    before_rows = [
        {"cohort_id": "b", "total_usd": Decimal("25.5")},
        {"cohort_id": "a", "total_usd": "10.00"},
    ]
    after_rows = [
        {"cohort_id": "a", "total_usd": Decimal("10.000")},
        {"cohort_id": "b", "total_usd": "25.50"},
    ]

    parity = compute_parity_checksum(
        before_rows,
        after_rows,
        sort_keys=("cohort_id",),
        decimal_columns=("total_usd",),
    )
    assert parity.matched is True
    assert parity.reference_sha256 == parity.candidate_sha256
    assert len(parity.reference_sha256) == 64

    # Without sort_keys, reversed order mismatches.
    order_sensitive = compute_parity_checksum(
        before_rows,
        after_rows,
        decimal_columns=("total_usd",),
    )
    assert order_sensitive.matched is False

    # Value mismatch produces matched=False.
    diverged = compute_parity_checksum(
        before_rows,
        [
            {"cohort_id": "a", "total_usd": "10.00"},
            {"cohort_id": "b", "total_usd": "25.51"},
        ],
        sort_keys=("cohort_id",),
        decimal_columns=("total_usd",),
    )
    assert diverged.matched is False
    assert diverged.reference_sha256 != diverged.candidate_sha256


def test_build_table_delta_artifact_post_cap_alignment_both_snapshots() -> None:
    # 35 rows: row index 32 has a small cell (<10) AND matches lineage_keys so it pins to index 0!
    before_rows: list[dict[str, object]] = []
    after_rows: list[dict[str, object]] = []
    for idx in range(35):
        cohort = f"omop-{idx:03d}"
        if idx == 32:
            # Post-suppression parity: 3 and 7 both become "<10 (Suppressed)" -> parity matches!
            before_count = 3
            after_count = 7
        elif idx == 2:
            before_count = 5
            after_count = 5
        else:
            before_count = 100 + idx
            after_count = 100 + idx

        note = None if idx == 0 else f"ok-{idx}"
        before_rows.append(
            {
                "cohort_id": cohort,
                "patient_count": before_count,
                "total_allowed_usd": Decimal("100.00") + Decimal(idx),
                "note": note,
            }
        )
        after_rows.append(
            {
                "cohort_id": cohort,
                "patient_count": after_count,
                "total_allowed_usd": f"{100 + idx}.00",
                "note": note,
            }
        )

    columns = [
        TableColumnSchema(name="cohort_id", value_type=ColumnValueType.STRING),
        TableColumnSchema(name="patient_count", value_type=ColumnValueType.INTEGER),
        TableColumnSchema(name="total_allowed_usd", value_type=ColumnValueType.DECIMAL_STR),
        TableColumnSchema(name="note", value_type=ColumnValueType.STRING, nullable=True),
    ]

    artifact = build_table_delta_artifact(
        table_name="gold_omop_rollup",
        before_label="DuckDB Reference",
        after_label="PySpark Candidate",
        columns=columns,
        before_rows=before_rows,
        after_rows=list(reversed(after_rows)),
        decimal_columns=("total_allowed_usd",),
        count_columns=("patient_count",),
        sort_keys=("cohort_id",),
        lineage_keys={"cohort_id": "omop-032"},
        lineage_key_field="cohort_id",
    )

    # Full-row post-suppression parity matched despite reversed after_rows and 3 vs 7 (<10)!
    assert artifact.parity_checksum.matched is True
    assert artifact.before.row_count == 35
    assert artifact.after.row_count == 35
    assert len(artifact.before.sample_rows) == 25
    assert len(artifact.after.sample_rows) == 25

    # Lineage-pinned small-cell row moved to index 0 on both snapshots.
    assert artifact.before.sample_rows[0]["cohort_id"] == "omop-032"
    assert artifact.before.sample_rows[0]["patient_count"] == SUPPRESSED_CELL_MARKER
    assert artifact.after.sample_rows[0]["cohort_id"] == "omop-032"
    assert artifact.after.sample_rows[0]["patient_count"] == SUPPRESSED_CELL_MARKER

    # SuppressedCell entries exist on BOTH snapshots and point to exact post-cap indices.
    before_suppressed = [c for c in artifact.suppressed_cells if c.snapshot == SnapshotSide.BEFORE]
    after_suppressed = [c for c in artifact.suppressed_cells if c.snapshot == SnapshotSide.AFTER]
    assert len(before_suppressed) >= 1
    assert len(after_suppressed) >= 1
    assert any(c.row_index == 0 and c.column == "patient_count" for c in before_suppressed)
    assert any(c.row_index == 0 and c.column == "patient_count" for c in after_suppressed)

    # Column schema upgraded count_columns to ColumnValueType.SUPPRESSED on both snapshots.
    before_col_map = {c.name: c.value_type for c in artifact.before.columns}
    after_col_map = {c.name: c.value_type for c in artifact.after.columns}
    assert before_col_map["patient_count"] == ColumnValueType.SUPPRESSED
    assert after_col_map["patient_count"] == ColumnValueType.SUPPRESSED

    # Null rate computed from full rows: 1 null cell out of 35 * 4 = 140 cells.
    expected_null_rate = round(1 / (35 * 4), 6)
    assert artifact.before.null_rate == expected_null_rate
    assert artifact.after.null_rate == expected_null_rate


def test_build_spark_plan_code_gate_truncation_and_metadata() -> None:
    check = AstCheckResult(
        check_id="spark-01",
        rule_name="aqe_skew_join",
        passed=True,
        severity=CheckSeverity.INFO,
        message="AQE enabled.",
    )
    summary = ExecutionSummary(
        status=ExecutionStatus.PASSED,
        engine="Spark 4.0 Photon",
        summary="Verified plan.",
    )

    short_gate = build_spark_plan_code_gate(
        plan_text="== Physical Plan ==\nAdaptiveSparkPlan",
        ast_checks=[check],
        execution_summary=summary,
        max_chars=256,
        display_meta={"aqe": True},
    )
    assert short_gate.language == CodeLanguage.SPARK_PLAN
    assert "truncated" not in short_gate.display_meta
    assert short_gate.display_meta["aqe"] is True

    long_plan = "== Physical Plan ==\n" + ("+- Project [cohort_id]\n" * 40)
    trimmed_gate = build_spark_plan_code_gate(
        plan_text=long_plan,
        ast_checks=[check],
        execution_summary=summary,
        max_chars=120,
        display_meta={"aqe": True},
    )
    assert trimmed_gate.language == CodeLanguage.SPARK_PLAN
    assert len(trimmed_gate.code_text) <= 120
    assert trimmed_gate.code_text.endswith("... [TRUNCATED]")
    assert trimmed_gate.display_meta["truncated"] is True
    assert trimmed_gate.display_meta["aqe"] is True


def test_build_metric_compare_artifact_decimal_int_float_and_rejections() -> None:
    dec_art = build_metric_compare_artifact(
        comparison_title="Skew Join Runtime",
        unit="seconds",
        baseline_label="Baseline",
        baseline_value=Decimal("48.16"),
        current_label="Optimized",
        current_value="28",
        delta_badge="1.72x speedup",
        chart_hint=ChartHint.BAR_PAIR,
        value_type=MetricValueType.DECIMAL_STR,
        engine_telemetry=EngineTelemetry(
            delta_files_scanned=20,
            delta_files_skipped=50,
            output_checksum_match=True,
        ),
    )
    assert dec_art.baseline.value == "48.16"
    assert dec_art.current.value == "28.00"
    assert dec_art.engine_telemetry is not None
    assert dec_art.engine_telemetry.delta_files_skipped == 50

    # Raw float rejected under DECIMAL_STR.
    with pytest.raises(TypeError, match="raw float"):
        build_metric_compare_artifact(
            comparison_title="Invalid Float",
            unit="USD",
            baseline_label="Baseline",
            baseline_value=48.16,
            current_label="Optimized",
            current_value="28.00",
            delta_badge="n/a",
            value_type=MetricValueType.DECIMAL_STR,
        )

    # INTEGER and FLOAT modes work properly.
    int_art = build_metric_compare_artifact(
        comparison_title="Files Scanned",
        unit="files",
        baseline_label="Before",
        baseline_value=70,
        current_label="After",
        current_value=20,
        delta_badge="-71.4%",
        value_type=MetricValueType.INTEGER,
    )
    assert int_art.baseline.value == 70
    assert int_art.current.value == 20

    flt_art = build_metric_compare_artifact(
        comparison_title="Speedup Ratio",
        unit="x",
        baseline_label="Before",
        baseline_value=1.0,
        current_label="After",
        current_value=1.72,
        delta_badge="1.72x",
        chart_hint=ChartHint.GAUGE,
        value_type=MetricValueType.FLOAT,
    )
    assert flt_art.baseline.value == 1.0
    assert flt_art.current.value == 1.72
