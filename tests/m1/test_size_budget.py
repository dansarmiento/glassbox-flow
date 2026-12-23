"""Unit tests for size budget guard, NDJSON encoding, row capping, and text trimming (M1)."""

from __future__ import annotations

import math
from types import MappingProxyType

import pytest

from src.contracts.schemas import MAX_BUNDLE_BYTES, MAX_DISPLAY_META_KEYS, MAX_SAMPLE_ROWS
from src.sdk.budget import (
    BudgetGuard,
    SampleRowCapExceededError,
    SizeBudgetEnforcer,
    TraceBudgetExceededError,
    cap_sample_rows,
    encode_ndjson_line,
    trim_text_with_meta,
)


def test_encode_ndjson_line_compact_utf8_and_rejects_non_finite() -> None:
    line = encode_ndjson_line({"label": "100% SYNTHETIC — ZERO PHI", "count": 2})
    assert line.endswith(b"\n")
    assert line.decode("utf-8") == '{"label":"100% SYNTHETIC — ZERO PHI","count":2}\n'

    proxy_line = encode_ndjson_line(MappingProxyType({"a": 1}))
    assert proxy_line == b'{"a":1}\n'

    with pytest.raises(ValueError):
        encode_ndjson_line({"bad": math.nan})
    with pytest.raises(ValueError):
        encode_ndjson_line({"bad": math.inf})


def test_budget_guard_alias_properties_and_atomic_overflow() -> None:
    assert SizeBudgetEnforcer is BudgetGuard

    guard = BudgetGuard(max_bytes=100, warn_ratio=0.8)
    assert guard.max_bytes == 100
    assert guard.bytes_written == 0
    assert guard.remaining_bytes == 100
    assert guard.utilization == 0.0
    assert guard.is_warning is False

    assert guard.check_and_reserve(79) == 79
    assert guard.is_warning is False
    assert guard.check_and_reserve(1) == 80
    assert guard.is_warning is True
    assert guard.remaining_bytes == 20
    assert guard.utilization == pytest.approx(0.8)

    # Overflow must raise BEFORE mutating bytes_written.
    with pytest.raises(TraceBudgetExceededError) as exc_info:
        guard.check_and_reserve(21)
    assert exc_info.value.current_bytes == 80
    assert exc_info.value.attempted_bytes == 21
    assert exc_info.value.max_bytes == 100
    assert guard.bytes_written == 80
    assert guard.remaining_bytes == 20

    # Exact remaining bytes succeed cleanly.
    assert guard.check_and_reserve(20) == 100
    assert guard.remaining_bytes == 0
    assert guard.utilization == 1.0
    assert guard.check_and_reserve(0) == 100

    guard.reset()
    assert guard.bytes_written == 0
    assert guard.remaining_bytes == 100
    assert guard.is_warning is False


@pytest.mark.parametrize(
    ("max_bytes", "warn_ratio"),
    [
        (True, 0.85),
        (False, 0.85),
        (0, 0.85),
        (-10, 0.85),
        (MAX_BUNDLE_BYTES + 1, 0.85),
        (100, 0.0),
        (100, -0.1),
        (100, 1.01),
        (100, math.nan),
        (100, math.inf),
        (100, True),
    ],
)
def test_budget_guard_rejects_invalid_init_args(max_bytes: object, warn_ratio: object) -> None:
    with pytest.raises(ValueError):
        BudgetGuard(max_bytes=max_bytes, warn_ratio=warn_ratio)  # type: ignore[arg-type]


def test_budget_guard_rejects_bool_and_negative_reserve() -> None:
    guard = BudgetGuard(max_bytes=128)
    with pytest.raises(ValueError):
        guard.check_and_reserve(True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        guard.check_and_reserve(-1)
    assert guard.bytes_written == 0


def test_cap_sample_rows_without_lineage_and_shallow_copy() -> None:
    rows = [{"row_id": i, "patient_id": f"syn-p-{i:05d}"} for i in range(40)]
    capped = cap_sample_rows(rows)
    assert len(capped) == MAX_SAMPLE_ROWS
    assert [r["row_id"] for r in capped] == list(range(MAX_SAMPLE_ROWS))

    capped[0]["row_id"] = 9999
    assert rows[0]["row_id"] == 0


def test_cap_sample_rows_pins_lineage_key_value_and_field_matches() -> None:
    rows = [{"row_id": i, "patient_id": f"syn-p-{i:05d}", "cohort": f"c-{i}"} for i in range(40)]

    # Key-value match pins late rows (30 and 35) first in stable order.
    pinned_kv = cap_sample_rows(
        rows,
        lineage_keys={"patient_id": "syn-p-00035", "cohort": "c-30"},
        max_rows=5,
    )
    assert [r["row_id"] for r in pinned_kv] == [30, 35, 0, 1, 2]

    # lineage_key_field matches value against lineage_keys.values() even when key name differs.
    pinned_field = cap_sample_rows(
        rows,
        lineage_keys={"subject": "syn-p-00039"},
        lineage_key_field="patient_id",
        max_rows=4,
    )
    assert [r["row_id"] for r in pinned_field] == [39, 0, 1, 2]


def test_cap_sample_rows_pinned_overflow_strict_vs_non_strict() -> None:
    rows = [{"row_id": i, "patient_id": "syn-p-00412"} for i in range(10)]

    truncated = cap_sample_rows(
        rows,
        lineage_keys={"patient_id": "syn-p-00412"},
        max_rows=4,
        strict_pinned_overflow=False,
    )
    assert [r["row_id"] for r in truncated] == [0, 1, 2, 3]

    with pytest.raises(SampleRowCapExceededError) as exc_info:
        cap_sample_rows(
            rows,
            lineage_keys={"patient_id": "syn-p-00412"},
            max_rows=4,
            strict_pinned_overflow=True,
        )
    assert exc_info.value.row_count == 10
    assert exc_info.value.max_rows == 4
    assert exc_info.value.pinned_count == 10


@pytest.mark.parametrize("bad_max", [True, False, 0, -5, MAX_SAMPLE_ROWS + 1])
def test_cap_sample_rows_rejects_invalid_max_rows(bad_max: object) -> None:
    with pytest.raises(ValueError):
        cap_sample_rows([{"id": 1}], max_rows=bad_max)  # type: ignore[arg-type]


def test_trim_text_with_meta_behavior_and_meta_key_cap() -> None:
    meta = {"source": "clinical_note"}
    untouched, out_meta = trim_text_with_meta("short text", max_chars=50, display_meta=meta)
    assert untouched == "short text"
    assert out_meta == {"source": "clinical_note"}
    assert out_meta is not meta

    suffix = "\n... [TRUNCATED]"
    long_text = "x" * 100
    trimmed, trimmed_meta = trim_text_with_meta(
        long_text,
        max_chars=30,
        display_meta=meta,
        suffix=suffix,
    )
    assert len(trimmed) == 30
    assert trimmed.endswith(suffix)
    assert trimmed_meta == {"source": "clinical_note", "truncated": True}
    assert "truncated" not in meta

    # 11 existing keys + truncated == 12 (allowed).
    eleven_keys = {f"k{i}": i for i in range(MAX_DISPLAY_META_KEYS - 1)}
    _, twelve_meta = trim_text_with_meta("a" * 50, max_chars=25, display_meta=eleven_keys)
    assert len(twelve_meta) == MAX_DISPLAY_META_KEYS
    assert twelve_meta["truncated"] is True

    # 12 existing keys already containing truncated stays 12 (allowed).
    twelve_with_flag = {f"k{i}": i for i in range(MAX_DISPLAY_META_KEYS - 1)}
    twelve_with_flag["truncated"] = False
    _, updated_meta = trim_text_with_meta("a" * 50, max_chars=25, display_meta=twelve_with_flag)
    assert len(updated_meta) == MAX_DISPLAY_META_KEYS
    assert updated_meta["truncated"] is True

    # 12 existing keys without truncated -> adding truncated exceeds cap -> ValueError.
    twelve_full = {f"k{i}": i for i in range(MAX_DISPLAY_META_KEYS)}
    with pytest.raises(ValueError):
        trim_text_with_meta("a" * 50, max_chars=25, display_meta=twelve_full)

    # Rejects bool and max_chars too small for suffix + 1.
    with pytest.raises(ValueError):
        trim_text_with_meta("abc", max_chars=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        trim_text_with_meta("abc", max_chars=len(suffix), suffix=suffix)
