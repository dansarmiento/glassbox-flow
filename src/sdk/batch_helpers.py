"""Pure-Python batch lakehouse helpers for C5/C6/C7 artifacts (Zero-JVM)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from src.contracts.artifacts import (
    AstCheckResult,
    ChartHint,
    CodeGateArtifact,
    CodeLanguage,
    DiffHighlight,
    EngineTelemetry,
    ExecutionSummary,
    MetricCompareArtifact,
    MetricPoint,
    MetricValueType,
    OperatorHighlight,
    ParityChecksum,
    SnapshotSide,
    SuppressedCell,
    TableDeltaArtifact,
    TableSnapshot,
)
from src.contracts.schemas import (
    MAX_SAMPLE_ROWS,
    SUPPRESSED_CELL_MARKER,
    ColumnValueType,
    DisplayMetaValue,
    TableColumnSchema,
    validate_decimal_str,
)
from src.sdk.budget import cap_sample_rows, trim_text_with_meta

__all__ = [
    "build_metric_compare_artifact",
    "build_spark_plan_code_gate",
    "build_table_delta_artifact",
    "compute_parity_checksum",
    "format_decimal_str",
    "suppress_small_cells",
]


def _require_non_bool_int(value: object, *, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be a non-bool integer (got {type(value).__name__}).")
    return value


def format_decimal_str(value: Decimal | int | str, *, places: int = 2) -> str:
    """Format Decimal, int, or decimal string as canonical fixed-point decimal_str."""
    validated_places = _require_non_bool_int(places, name="places")
    if validated_places < 0:
        raise ValueError(f"places must be >= 0 (got {validated_places}).")
    if isinstance(value, bool):
        raise TypeError("format_decimal_str rejects bool values.")
    if isinstance(value, float):
        raise TypeError("format_decimal_str rejects raw float values; pass Decimal, int, or str.")

    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, int):
        dec = Decimal(value)
    elif isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Empty string is not a valid decimal_str.")
        if "$" in cleaned or "," in cleaned:
            raise ValueError(
                f"Decimal input must not include currency symbols or commas (got {value!r})."
            )
        try:
            dec = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"Unparseable decimal string {value!r}.") from exc
    else:
        raise TypeError(
            f"format_decimal_str expects Decimal, int, or str (got {type(value).__name__})."
        )

    if not dec.is_finite():
        raise ValueError(f"Decimal value must be finite (got {value!r}).")

    quantum = Decimal(1) if validated_places == 0 else Decimal(1).scaleb(-validated_places)
    quantized = dec.quantize(quantum, rounding=ROUND_HALF_UP)
    if quantized == 0:
        quantized = Decimal(0).quantize(quantum)

    formatted = format(quantized, "f")
    return validate_decimal_str(formatted)


def suppress_small_cells(
    rows: Sequence[Mapping[str, Any]],
    *,
    count_columns: Sequence[str],
    threshold: int = 10,
    suppress_zero: bool = False,
    snapshot: SnapshotSide = SnapshotSide.AFTER,
    policy_code: str = "OMOP_SMALL_CELL_LT10",
) -> tuple[list[dict[str, Any]], list[SuppressedCell]]:
    """Suppress integer count cells below threshold to '<10 (Suppressed)'."""
    validated_threshold = _require_non_bool_int(threshold, name="threshold")
    if validated_threshold < 1:
        raise ValueError(f"threshold must be >= 1 (got {validated_threshold}).")

    unique_count_cols = list(dict.fromkeys(count_columns))
    suppressed_rows: list[dict[str, Any]] = []
    suppressed_cells: list[SuppressedCell] = []

    for row_idx, row in enumerate(rows):
        copied = dict(row)
        for col in unique_count_cols:
            if col not in copied:
                continue
            val = copied[col]
            if val is None or isinstance(val, bool) or not isinstance(val, int):
                continue
            should_suppress = (
                (0 <= val < validated_threshold)
                if suppress_zero
                else (0 < val < validated_threshold)
            )
            if should_suppress:
                copied[col] = SUPPRESSED_CELL_MARKER
                suppressed_cells.append(
                    SuppressedCell(
                        snapshot=snapshot,
                        row_index=row_idx,
                        column=col,
                        policy_code=policy_code,
                    )
                )
        suppressed_rows.append(copied)

    return suppressed_rows, suppressed_cells


def _format_decimal_columns_on_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    decimal_columns: Sequence[str],
    decimal_places: int,
) -> list[dict[str, Any]]:
    unique_dec_cols = list(dict.fromkeys(decimal_columns))
    formatted_rows: list[dict[str, Any]] = []
    for row in rows:
        copied = dict(row)
        for col in unique_dec_cols:
            if col not in copied:
                continue
            val = copied[col]
            if val is None or val == SUPPRESSED_CELL_MARKER:
                continue
            copied[col] = format_decimal_str(val, places=decimal_places)
        formatted_rows.append(copied)
    return formatted_rows


def _canonical_sort_rows(
    rows: list[dict[str, Any]],
    *,
    sort_keys: Sequence[str] | None,
) -> list[dict[str, Any]]:
    if not sort_keys:
        return rows

    def _row_key(item: dict[str, Any]) -> tuple[tuple[int, str], ...]:
        parts: list[tuple[int, str]] = []
        for key in sort_keys:
            val = item.get(key)
            if val is None:
                parts.append((0, ""))
            else:
                encoded = json.dumps(
                    val,
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                    allow_nan=False,
                )
                parts.append((1, encoded))
        return tuple(parts)

    return sorted(rows, key=_row_key)


def _hash_canonical_rows(rows: list[dict[str, Any]]) -> str:
    payload = json.dumps(
        rows,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def compute_parity_checksum(
    before_rows: Sequence[Mapping[str, Any]],
    after_rows: Sequence[Mapping[str, Any]],
    *,
    sort_keys: Sequence[str] | None = None,
    decimal_columns: Sequence[str] = (),
    decimal_places: int = 2,
) -> ParityChecksum:
    """Compute canonical SHA-256 parity checksum over before and after row collections."""
    canon_before = _canonical_sort_rows(
        _format_decimal_columns_on_rows(
            before_rows,
            decimal_columns=decimal_columns,
            decimal_places=decimal_places,
        ),
        sort_keys=sort_keys,
    )
    canon_after = _canonical_sort_rows(
        _format_decimal_columns_on_rows(
            after_rows,
            decimal_columns=decimal_columns,
            decimal_places=decimal_places,
        ),
        sort_keys=sort_keys,
    )
    reference_sha = _hash_canonical_rows(canon_before)
    candidate_sha = _hash_canonical_rows(canon_after)
    return ParityChecksum(
        reference_sha256=reference_sha,
        candidate_sha256=candidate_sha,
        matched=(reference_sha == candidate_sha),
    )


def _compute_null_rate(rows: Sequence[Mapping[str, Any]], col_names: Sequence[str]) -> float:
    if not rows or not col_names:
        return 0.0
    total_cells = len(rows) * len(col_names)
    null_cells = sum(1 for row in rows for col in col_names if row.get(col) is None)
    return round(null_cells / total_cells, 6)


def _apply_suppressed_column_types(
    columns: Sequence[TableColumnSchema],
    count_column_set: frozenset[str],
) -> list[TableColumnSchema]:
    return [
        TableColumnSchema(
            name=col.name,
            value_type=(
                ColumnValueType.SUPPRESSED if col.name in count_column_set else col.value_type
            ),
            nullable=col.nullable,
            description=col.description,
        )
        for col in columns
    ]


def _collect_post_cap_suppressed_cells(
    sample_rows: Sequence[Mapping[str, Any]],
    *,
    count_columns: Sequence[str],
    snapshot: SnapshotSide,
    policy_code: str,
) -> list[SuppressedCell]:
    cells: list[SuppressedCell] = []
    for row_idx, row in enumerate(sample_rows):
        for col in count_columns:
            if row.get(col) == SUPPRESSED_CELL_MARKER:
                cells.append(
                    SuppressedCell(
                        snapshot=snapshot,
                        row_index=row_idx,
                        column=col,
                        policy_code=policy_code,
                    )
                )
    return cells


def build_table_delta_artifact(
    *,
    table_name: str,
    before_label: str,
    after_label: str,
    columns: Sequence[TableColumnSchema],
    before_rows: Sequence[Mapping[str, Any]],
    after_rows: Sequence[Mapping[str, Any]],
    after_columns: Sequence[TableColumnSchema] | None = None,
    decimal_columns: Sequence[str] = (),
    decimal_places: int = 2,
    count_columns: Sequence[str] = (),
    suppression_threshold: int = 10,
    suppress_zero: bool = False,
    policy_code: str = "OMOP_SMALL_CELL_LT10",
    sort_keys: Sequence[str] | None = None,
    lineage_keys: Mapping[str, str] | None = None,
    lineage_key_field: str | None = None,
    max_sample_rows: int = MAX_SAMPLE_ROWS,
    strict_pinned_overflow: bool = False,
    before_row_count: int | None = None,
    after_row_count: int | None = None,
    before_null_rate: float | None = None,
    after_null_rate: float | None = None,
    diff_highlights: Sequence[DiffHighlight] = (),
    display_meta: Mapping[str, DisplayMetaValue] | None = None,
) -> TableDeltaArtifact:
    """Build C6 TableDeltaArtifact with decimal parity, <10 suppression, and <= 25 row cap."""
    unique_count_cols = list(dict.fromkeys(count_columns))
    count_col_set = frozenset(unique_count_cols)

    # 1. Format decimal_columns on full before and after rows.
    formatted_before = _format_decimal_columns_on_rows(
        before_rows,
        decimal_columns=decimal_columns,
        decimal_places=decimal_places,
    )
    formatted_after = _format_decimal_columns_on_rows(
        after_rows,
        decimal_columns=decimal_columns,
        decimal_places=decimal_places,
    )

    # 2. Apply small-cell privacy suppression on full before and after rows.
    suppressed_before, _ = suppress_small_cells(
        formatted_before,
        count_columns=unique_count_cols,
        threshold=suppression_threshold,
        suppress_zero=suppress_zero,
        snapshot=SnapshotSide.BEFORE,
        policy_code=policy_code,
    )
    suppressed_after, _ = suppress_small_cells(
        formatted_after,
        count_columns=unique_count_cols,
        threshold=suppression_threshold,
        suppress_zero=suppress_zero,
        snapshot=SnapshotSide.AFTER,
        policy_code=policy_code,
    )

    # 3. Compute post-suppression SHA-256 parity checksum on full rows.
    parity_checksum = compute_parity_checksum(
        suppressed_before,
        suppressed_after,
        sort_keys=sort_keys,
    )

    # 4. Cap both snapshots to <= max_sample_rows with lineage pinning.
    before_sample = cap_sample_rows(
        suppressed_before,
        lineage_keys=lineage_keys,
        max_rows=max_sample_rows,
        lineage_key_field=lineage_key_field,
        strict_pinned_overflow=strict_pinned_overflow,
    )
    after_sample = cap_sample_rows(
        suppressed_after,
        lineage_keys=lineage_keys,
        max_rows=max_sample_rows,
        lineage_key_field=lineage_key_field,
        strict_pinned_overflow=strict_pinned_overflow,
    )

    # 5. Collect SuppressedCell pointers aligned to post-cap sample_rows on BOTH snapshots.
    suppressed_cells = [
        *_collect_post_cap_suppressed_cells(
            before_sample,
            count_columns=unique_count_cols,
            snapshot=SnapshotSide.BEFORE,
            policy_code=policy_code,
        ),
        *_collect_post_cap_suppressed_cells(
            after_sample,
            count_columns=unique_count_cols,
            snapshot=SnapshotSide.AFTER,
            policy_code=policy_code,
        ),
    ]

    # 6. Mark count_columns with ColumnValueType.SUPPRESSED in both snapshot schemas.
    before_cols = _apply_suppressed_column_types(columns, count_col_set)
    after_cols = _apply_suppressed_column_types(
        after_columns if after_columns is not None else columns,
        count_col_set,
    )

    # 7. Compute null_rate from full rows if omitted and materialize TableDeltaArtifact.
    resolved_before_null_rate = (
        before_null_rate
        if before_null_rate is not None
        else _compute_null_rate(suppressed_before, [col.name for col in before_cols])
    )
    resolved_after_null_rate = (
        after_null_rate
        if after_null_rate is not None
        else _compute_null_rate(suppressed_after, [col.name for col in after_cols])
    )

    before_snapshot = TableSnapshot(
        label=before_label,
        row_count=before_row_count if before_row_count is not None else len(before_rows),
        null_rate=resolved_before_null_rate,
        columns=before_cols,
        sample_rows=before_sample,
    )
    after_snapshot = TableSnapshot(
        label=after_label,
        row_count=after_row_count if after_row_count is not None else len(after_rows),
        null_rate=resolved_after_null_rate,
        columns=after_cols,
        sample_rows=after_sample,
    )
    return TableDeltaArtifact(
        table_name=table_name,
        before=before_snapshot,
        after=after_snapshot,
        parity_checksum=parity_checksum,
        suppressed_cells=suppressed_cells,
        diff_highlights=list(diff_highlights),
        display_meta=dict(display_meta) if display_meta is not None else {},
    )


def build_spark_plan_code_gate(
    *,
    plan_text: str,
    ast_checks: Sequence[AstCheckResult],
    execution_summary: ExecutionSummary,
    operator_highlights: Sequence[OperatorHighlight] = (),
    max_chars: int = 8_192,
    display_meta: Mapping[str, DisplayMetaValue] | None = None,
) -> CodeGateArtifact:
    """Build C5 CodeGateArtifact for Spark EXPLAIN FORMATTED plans with bounded text trimming."""
    trimmed_plan, updated_meta = trim_text_with_meta(
        plan_text,
        max_chars=max_chars,
        display_meta=display_meta,
    )
    return CodeGateArtifact(
        language=CodeLanguage.SPARK_PLAN,
        code_text=trimmed_plan,
        ast_checks=list(ast_checks),
        operator_highlights=list(operator_highlights),
        execution_summary=execution_summary,
        display_meta=updated_meta,
    )


def _normalize_metric_value(
    value: Decimal | int | float | str,
    *,
    value_type: MetricValueType,
    decimal_places: int,
) -> str | int | float:
    if value_type == MetricValueType.DECIMAL_STR:
        if isinstance(value, float):
            raise TypeError(
                "MetricValueType.DECIMAL_STR rejects raw float values; pass Decimal, int, or str."
            )
        return format_decimal_str(value, places=decimal_places)
    if value_type == MetricValueType.INTEGER:
        return _require_non_bool_int(value, name="metric value")
    if isinstance(value, (bool, str)):
        raise TypeError(
            f"MetricValueType.FLOAT requires a numeric value (got {type(value).__name__})."
        )
    return float(value)


def build_metric_compare_artifact(
    *,
    comparison_title: str,
    unit: str,
    baseline_label: str,
    baseline_value: Decimal | int | float | str,
    current_label: str,
    current_value: Decimal | int | float | str,
    delta_badge: str,
    chart_hint: ChartHint = ChartHint.BAR_PAIR,
    value_type: MetricValueType = MetricValueType.DECIMAL_STR,
    decimal_places: int = 2,
    engine_telemetry: EngineTelemetry | None = None,
    display_meta: Mapping[str, DisplayMetaValue] | None = None,
) -> MetricCompareArtifact:
    """Build C7 MetricCompareArtifact with strict decimal_str formatting when requested."""
    baseline = MetricPoint(
        label=baseline_label,
        value=_normalize_metric_value(
            baseline_value,
            value_type=value_type,
            decimal_places=decimal_places,
        ),
        value_type=value_type,
    )
    current = MetricPoint(
        label=current_label,
        value=_normalize_metric_value(
            current_value,
            value_type=value_type,
            decimal_places=decimal_places,
        ),
        value_type=value_type,
    )
    return MetricCompareArtifact(
        comparison_title=comparison_title,
        unit=unit,
        baseline=baseline,
        current=current,
        delta_badge=delta_badge,
        chart_hint=chart_hint,
        engine_telemetry=engine_telemetry,
        display_meta=dict(display_meta) if display_meta is not None else {},
    )
