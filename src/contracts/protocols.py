"""AST-pure structural Protocols for glassbox-flow (glassbox.v1.1).

AST-Pure Leaf Law: imports ONLY Python 3.12 stdlib and src.contracts.schemas.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from src.contracts.schemas import TraceBundleReceipt


@runtime_checkable
class EventSinkProtocol(Protocol):
    """Sink boundary accepting serialized AG-UI 1.0 event dictionaries."""

    def emit(self, event_dict: dict[str, Any]) -> None: ...

    def flush(self) -> None: ...

    def close(self) -> None: ...


@runtime_checkable
class ScrubberProtocol(Protocol):
    """Fail-closed PII/PHI/secret scrubber boundary (strict=True blocks on violation)."""

    def scrub_and_validate(self, payload: dict[str, Any], *, strict: bool) -> dict[str, Any]: ...


@runtime_checkable
class TraceValidatorProtocol(Protocol):
    """Validator boundary producing C8 TraceBundleReceipt for .gbx.ndjson files."""

    def validate_ndjson(self, path: Path) -> TraceBundleReceipt: ...
