"""Milestone M3 pytest configuration (registers 'live' marker without modifying frozen files)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def pytest_configure(config: pytest.Config) -> None:
    """Register the optional workstation 'live' marker for M3 sibling/service probes."""
    config.addinivalue_line(
        "markers",
        "live: optional workstation test requiring read-only sibling repo or local services",
    )
