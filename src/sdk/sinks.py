"""Event sinks for glassbox-flow SDK (NDJSON file, in-memory list + SSE, composite fan-out)."""

from __future__ import annotations

import copy
from collections.abc import Sequence
from pathlib import Path
from types import TracebackType
from typing import Any, BinaryIO, Final, Literal, Self

from ag_ui.core import Event
from ag_ui.encoder import EventEncoder
from pydantic import TypeAdapter

from src.config import load_runtime_config
from src.contracts.protocols import EventSinkProtocol
from src.sdk.budget import BudgetGuard, encode_ndjson_line

__all__ = [
    "CompositeSink",
    "MemoryListSink",
    "NdjsonSink",
]

_AGUI_EVENT_ADAPTER: Final[TypeAdapter[Any]] = TypeAdapter(Event)


class NdjsonSink:
    """Line-delimited JSON file sink enforcing the glassbox.v1.1 2 MB budget fail-closed."""

    def __init__(
        self,
        path: Path | str,
        *,
        budget_guard: BudgetGuard | None = None,
        max_bytes: int | None = None,
        mode: Literal["w", "a"] = "w",
        flush_each: bool = True,
    ) -> None:
        if mode not in ("w", "a"):
            raise ValueError(f"Unsupported NdjsonSink mode {mode!r}: expected 'w' or 'a'.")

        self._path: Path = Path(path)
        if budget_guard is None:
            effective_max = (
                max_bytes if max_bytes is not None else load_runtime_config().max_bundle_bytes
            )
            budget_guard = BudgetGuard(max_bytes=effective_max)
        self._budget_guard: BudgetGuard = budget_guard

        if mode == "a" and self._path.exists():
            existing_bytes = self._path.stat().st_size
            self._budget_guard.check_and_reserve(existing_bytes)

        self._path.parent.mkdir(parents=True, exist_ok=True)
        binary_mode = "wb" if mode == "w" else "ab"
        self._stream: BinaryIO = self._path.open(binary_mode)
        self._flush_each: bool = flush_each
        self._closed: bool = False

    @property
    def path(self) -> Path:
        """Return the destination .gbx.ndjson path."""
        return self._path

    @property
    def budget_guard(self) -> BudgetGuard:
        """Return the active byte-budget guard tracking bytes written to disk."""
        return self._budget_guard

    def emit(self, event_dict: dict[str, Any]) -> None:
        """Encode and write one AG-UI event line if within the configured byte budget."""
        if self._closed:
            raise ValueError("Cannot emit to a closed NdjsonSink.")
        line_bytes = encode_ndjson_line(event_dict)
        self._budget_guard.check_and_reserve(len(line_bytes))
        self._stream.write(line_bytes)
        if self._flush_each:
            self._stream.flush()

    def flush(self) -> None:
        """Flush buffered NDJSON bytes to disk."""
        if not self._closed:
            self._stream.flush()

    def close(self) -> None:
        """Flush and close the underlying binary file stream."""
        if not self._closed:
            try:
                self._stream.flush()
            finally:
                self._stream.close()
                self._closed = True

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


class MemoryListSink:
    """In-memory sink storing deep-copied event dicts with NDJSON and AG-UI SSE export."""

    def __init__(self, *, budget_guard: BudgetGuard | None = None) -> None:
        self._events: list[dict[str, Any]] = []
        self._budget_guard: BudgetGuard | None = budget_guard
        self._closed: bool = False

    @property
    def events(self) -> list[dict[str, Any]]:
        """Return a shallow copy of the collected event dictionaries."""
        return list(self._events)

    @property
    def budget_guard(self) -> BudgetGuard | None:
        """Return the optional byte-budget guard."""
        return self._budget_guard

    def emit(self, event_dict: dict[str, Any]) -> None:
        """Deep-copy and append an event dictionary, enforcing optional byte budget first."""
        if self._closed:
            raise ValueError("Cannot emit to a closed MemoryListSink.")
        copied = copy.deepcopy(event_dict)
        if self._budget_guard is not None:
            line_bytes = encode_ndjson_line(copied)
            self._budget_guard.check_and_reserve(len(line_bytes))
        self._events.append(copied)

    def flush(self) -> None:
        """No-op flush satisfying EventSinkProtocol."""

    def close(self) -> None:
        """Mark the sink closed to prevent subsequent emit calls."""
        self._closed = True

    def to_ndjson(self) -> str:
        """Serialize collected events into a UTF-8 NDJSON string."""
        return "".join(encode_ndjson_line(ev).decode("utf-8") for ev in self._events)

    def to_sse_frames(self) -> list[str]:
        """Validate every collected event against AG-UI 1.0 and encode as SSE frames."""
        encoder = EventEncoder()
        frames: list[str] = []
        for ev in self._events:
            parsed = _AGUI_EVENT_ADAPTER.validate_python(ev)
            frames.append(encoder.encode(parsed))
        return frames

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


class CompositeSink:
    """Fan-out sink forwarding emit, flush, and close across child sinks in order."""

    def __init__(self, sinks: Sequence[EventSinkProtocol]) -> None:
        self._sinks: tuple[EventSinkProtocol, ...] = tuple(sinks)

    @property
    def sinks(self) -> tuple[EventSinkProtocol, ...]:
        """Return the ordered tuple of child sinks."""
        return self._sinks

    def emit(self, event_dict: dict[str, Any]) -> None:
        """Emit an event dictionary to every child sink in order."""
        for sink in self._sinks:
            sink.emit(event_dict)

    def flush(self) -> None:
        """Flush every child sink in order."""
        for sink in self._sinks:
            sink.flush()

    def close(self) -> None:
        """Close every child sink, propagating the first error after attempting all closes."""
        first_error: BaseException | None = None
        for sink in self._sinks:
            try:
                sink.close()
            except Exception as exc:
                if first_error is None:
                    first_error = exc
        if first_error is not None:
            raise first_error

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()
