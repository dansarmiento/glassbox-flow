"""Shared pytest fixtures and canonical C1-C8 builders for glassbox-flow contract tests."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from src.contracts import (
    AccessContext,
    AuthMode,
    DeepLinks,
    GlassboxMetadata,
    LensHint,
    StageType,
    TelemetryPointers,
    TokenUsage,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def prior_auth_fixture_path() -> Path:
    return REPO_ROOT / "fixtures" / "prior_auth_golden.gbx.ndjson"


@pytest.fixture(scope="session")
def lakehouse_fixture_path() -> Path:
    return REPO_ROOT / "fixtures" / "lakehouse_golden.gbx.ndjson"


@pytest.fixture
def sample_access_context() -> AccessContext:
    return AccessContext(
        auth_mode=AuthMode.OBO_RLS,
        principal_label="demo_reviewer",
        allowed_scopes=["prior_auth:read"],
        masked_columns=["synthetic_ssn"],
        has_token_present=True,
        fail_closed_enforced=True,
    )


@pytest.fixture
def sample_metadata(sample_access_context: AccessContext) -> GlassboxMetadata:
    return GlassboxMetadata(
        repo_id="databricks-hls-prior-auth-agent",
        node_id="langgraph_policy_eval",
        stage=StageType.AGENT,
        iteration=1,
        emitted_at=datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC),
        lineage_keys={"patient_id": "syn-p-00412", "encounter_id": "syn-enc-9001"},
        lens_hint=LensHint.BOTH,
        access_context=sample_access_context,
        telemetry=TelemetryPointers(
            otel_trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
            otel_span_id="00f067aa0ba902b7",
            mlflow_trace_id="tr-demo-001",
            gen_ai_operation="chat",
            token_usage=TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150),
            latency_ms=42.5,
            deep_links=DeepLinks(
                mlflow_url="http://127.0.0.1:5050/#/experiments/1/traces/tr-demo-001",
                phoenix_url="http://127.0.0.1:6007/projects/glassbox/traces/4bf92f3577b34da6a3ce929d0e0e4736",
            ),
        ),
        display_meta={"case_id": "pa-req-00412", "synthetic": True},
    )
