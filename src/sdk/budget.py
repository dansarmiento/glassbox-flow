"""Trace size-budget guard, NDJSON encoder, sample-row capping, and text trimming (M1)."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from typing import Any

from src.contracts.schemas import (
    MAX_BUNDLE_BYTES,
    MAX_DISPLAY_META_KEYS,
    MAX_SAMPLE_ROWS,
    DisplayMetaValue,
)

__all__ = [
    "BudgetGuard",
    "SampleRowCapExceededError",
    "SizeBudgetEnforcer",
    "TraceBudgetExceededError",
    "cap_sample_rows",
    "encode_ndjson_line",
    "trim_text_with_meta",
]


class TraceBudgetExceededError(ValueError):
    """Raised when reserving bytes would exceed the configured trace bundle cap."""

    def __init__(self, current_bytes: int, attempted_bytes: int, max_bytes: int) -> None:
        self.current_bytes = current_bytes
        self.attempted_bytes = attempted_bytes
        self.max_bytes = max_bytes
        projected = current_bytes + attempted_bytes
        super().__init__(
            f"Trace bundle budget exceeded: {projected} bytes > {max_bytes} max bytes "
            f"(current={current_bytes}, attempted={attempted_bytes})."
        )


class SampleRowCapExceededError(ValueError):
    """Raised when pinned lineage rows alone exceed max_rows under strict mode."""

    def __init__(self, row_count: int, max_rows: int, pinned_count: int) -> None:
        self.row_count = row_count
        self.max_rows = max_rows
        self.pinned_count = pinned_count
        super().__init__(
            f"Pinned sample rows ({pinned_count}) exceed max_rows={max_rows} "
            f"(total_rows={row_count})."
        )


def _require_non_bool_int(value: object, *, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be a non-bool integer (got {type(value).__name__}).")
    return value


def encode_ndjson_line(event_dict: Mapping[str, Any]) -> bytes:
    """Serialize an event mapping to compact UTF-8 NDJSON bytes with a trailing newline."""
    payload = event_dict if isinstance(event_dict, dict) else dict(event_dict)
    return (
        json.dumps(
            payload,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
        + b"\n"
    )


class BudgetGuard:
    """Stateful byte-budget enforcer guarding the 2 MB glassbox.v1.1 bundle limit."""

    def __init__(
        self,
        max_bytes: int = MAX_BUNDLE_BYTES,
        *,
        warn_ratio: float = 0.85,
    ) -> None:
        validated_max = _require_non_bool_int(max_bytes, name="max_bytes")
        if validated_max < 1 or validated_max > MAX_BUNDLE_BYTES:
            raise ValueError(
                f"max_bytes must be within [1, {MAX_BUNDLE_BYTES}] (got {validated_max})."
            )
        if isinstance(warn_ratio, bool) or not isinstance(warn_ratio, (int, float)):
            raise ValueError("warn_ratio must be a finite float in (0.0, 1.0].")
        ratio = float(warn_ratio)
        if math.isnan(ratio) or math.isinf(ratio) or ratio <= 0.0 or ratio > 1.0:
            raise ValueError(f"warn_ratio must be in (0.0, 1.0] (got {warn_ratio!r}).")

        self._max_bytes: int = validated_max
        self._warn_ratio: float = ratio
        self._bytes_written: int = 0

    @property
    def max_bytes(self) -> int:
        return self._max_bytes

    @property
    def bytes_written(self) -> int:
        return self._bytes_written

    @property
    def remaining_bytes(self) -> int:
        return self._max_bytes - self._bytes_written

    @property
    def utilization(self) -> float:
        return self._bytes_written / self._max_bytes

    @property
    def is_warning(self) -> bool:
        return self.utilization >= self._warn_ratio

    def check_and_reserve(self, byte_len: int) -> int:
        """Reserve byte_len if within budget; raises TraceBudgetExceededError without mutating."""
        validated_len = _require_non_bool_int(byte_len, name="byte_len")
        if validated_len < 0:
            raise ValueError(f"byte_len must be >= 0 (got {validated_len}).")
        if self._bytes_written + validated_len > self._max_bytes:
            raise TraceBudgetExceededError(
                current_bytes=self._bytes_written,
                attempted_bytes=validated_len,
                max_bytes=self._max_bytes,
            )
        self._bytes_written += validated_len
        return self._bytes_written

    def reset(self) -> None:
        """Reset reserved byte count to zero."""
        self._bytes_written = 0


SizeBudgetEnforcer = BudgetGuard


def cap_sample_rows(
    rows: Sequence[Mapping[str, Any]],
    lineage_keys: Mapping[str, str] | None = None,
    *,
    max_rows: int = MAX_SAMPLE_ROWS,
    lineage_key_field: str | None = None,
    strict_pinned_overflow: bool = False,
) -> list[dict[str, Any]]:
    """Cap sample rows to <= MAX_SAMPLE_ROWS while pinning lineage-matching rows first."""
    validated_max = _require_non_bool_int(max_rows, name="max_rows")
    if validated_max < 1 or validated_max > MAX_SAMPLE_ROWS:
        raise ValueError(f"max_rows must be within [1, {MAX_SAMPLE_ROWS}] (got {validated_max}).")

    if not lineage_keys:
        return [dict(row) for row in rows[:validated_max]]

    lineage_values = set(lineage_keys.values())
    lineage_items = tuple(lineage_keys.items())
    pinned: list[dict[str, Any]] = []
    unpinned: list[dict[str, Any]] = []

    for row in rows:
        is_pinned = (
            lineage_key_field is not None
            and lineage_key_field in row
            and str(row[lineage_key_field]) in lineage_values
        ) or any(k in row and str(row[k]) == v for k, v in lineage_items)
        copied = dict(row)
        if is_pinned:
            pinned.append(copied)
        else:
            unpinned.append(copied)

    if len(pinned) > validated_max and strict_pinned_overflow:
        raise SampleRowCapExceededError(
            row_count=len(rows),
            max_rows=validated_max,
            pinned_count=len(pinned),
        )

    selected = pinned[:validated_max]
    remaining = validated_max - len(selected)
    if remaining > 0:
        selected.extend(unpinned[:remaining])
    return selected


def trim_text_with_meta(
    text: str,
    *,
    max_chars: int = 8_192,
    display_meta: Mapping[str, DisplayMetaValue] | None = None,
    suffix: str = "\n... [TRUNCATED]",
) -> tuple[str, dict[str, DisplayMetaValue]]:
    """Trim oversized text to max_chars and stamp display_meta['truncated'] = True."""
    validated_max = _require_non_bool_int(max_chars, name="max_chars")
    min_chars = len(suffix) + 1
    if validated_max < min_chars:
        raise ValueError(
            f"max_chars must be >= len(suffix) + 1 ({min_chars}, got {validated_max})."
        )

    copied_meta: dict[str, DisplayMetaValue] = (
        dict(display_meta) if display_meta is not None else {}
    )
    if len(text) <= validated_max:
        return text, copied_meta

    trimmed = text[: validated_max - len(suffix)] + suffix
    copied_meta["truncated"] = True
    if len(copied_meta) > MAX_DISPLAY_META_KEYS:
        raise ValueError(
            f"Adding 'truncated' exceeds MAX_DISPLAY_META_KEYS ({MAX_DISPLAY_META_KEYS})."
        )
    return trimmed, copied_meta
