"""Positive and negative contract verification tests for glassbox.v1.1 (C1-C8 + Protocols)."""

from __future__ import annotations

import hashlib
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import jsonpatch
import pytest
from pydantic import TypeAdapter, ValidationError

from src.config import GlassboxSettings, load_runtime_config
from src.contracts import (
    BANNED_LEGACY_PORTS,
    MAX_BUNDLE_BYTES,
    AccessContext,
    ArtifactEmittedPayload,
    ArtifactRole,
    ArtifactType,
    AstCheckResult,
    AuthMode,
    BaseGeneratorSpec,
    ChartHint,
    CheckSeverity,
    CodeGateArtifact,
    CodeLanguage,
    ColumnValueType,
    DeepLinks,
    DeterministicRuleEval,
    EdgeTraversedPayload,
    EngineTelemetry,
    EventSinkProtocol,
    ExecutionStatus,
    ExecutionSummary,
    FindingPolarity,
    GlassboxArtifact,
    GlassboxMetadata,
    GlassboxRuntimeConfig,
    GuardrailEvaluatedPayload,
    GuardrailOutcome,
    HitlAction,
    HitlDecisionArtifact,
    HitlDisposition,
    HitlResolution,
    JsonPatchOperation,
    JsonStateArtifact,
    KpiTone,
    MetricCompareArtifact,
    MetricPoint,
    MetricValueType,
    NodeKind,
    ParityChecksum,
    PipelineMode,
    ProvenanceFinding,
    RawEntitySnapshot,
    Rfc6902Op,
    RichVisualArtifact,
    RuleCategory,
    ScrubberProtocol,
    SnapshotSide,
    SourceDocument,
    SourceManifestArtifact,
    StageType,
    SummaryKpi,
    SuppressedCell,
    TableColumnSchema,
    TableDeltaArtifact,
    TableSnapshot,
    TelemetryPointers,
    TextCitation,
    TextProvenanceArtifact,
    TokenUsage,
    TopologyEdge,
    TopologyNode,
    TopologySpec,
    TraceBundleReceipt,
    TraceValidatorProtocol,
    VisualRenderer,
    ZeroPhiAttestation,
)

# ---------------------------------------------------------------------------
# C1: GlassboxMetadata, AccessContext, TelemetryPointers, display_meta
# ---------------------------------------------------------------------------


def test_c1_metadata_frozen_and_extra_forbid(sample_metadata: GlassboxMetadata) -> None:
    assert sample_metadata.schema_version == "glassbox.v1.1"
    assert sample_metadata.lineage_keys == {
        "patient_id": "syn-p-00412",
        "encounter_id": "syn-enc-9001",
    }

    with pytest.raises(ValidationError):
        sample_metadata.repo_id = "mutated"  # type: ignore[misc]

    payload = sample_metadata.model_dump()
    payload["unexpected_key"] = "forbidden"
    with pytest.raises(ValidationError):
        GlassboxMetadata.model_validate(payload)


def test_c1_rejects_raw_token_fields_and_secret_values() -> None:
    with pytest.raises(ValidationError):
        AccessContext.model_validate(
            {
                "auth_mode": "obo_rls",
                "principal_label": "analyst",
                "has_token_present": True,
                "fail_closed_enforced": True,
                "access_token": "dapi" + "0123456789abcdef01234567",
            }
        )

    fake_pat = "dapi" + "0123456789abcdef01234567"
    with pytest.raises(ValidationError):
        AccessContext(
            auth_mode=AuthMode.OBO_RLS,
            principal_label=fake_pat,
            has_token_present=True,
            fail_closed_enforced=True,
        )


def test_c1_rejects_naive_datetime_and_non_finite_latency(
    sample_access_context: AccessContext,
) -> None:
    with pytest.raises(ValidationError):
        GlassboxMetadata(
            repo_id="repo",
            node_id="node",
            stage=StageType.AGENT,
            emitted_at=datetime(2026, 12, 23, 12, 0, 0),  # naive!
            access_context=sample_access_context,
        )

    for bad_float in (math.nan, math.inf, -math.inf):
        with pytest.raises(ValidationError):
            TelemetryPointers(latency_ms=bad_float)


def test_c1_display_meta_bounds(sample_access_context: AccessContext) -> None:
    too_many_keys: dict[str, str | int | bool] = {f"k{i}": i for i in range(13)}
    with pytest.raises(ValidationError):
        GlassboxMetadata(
            repo_id="repo",
            node_id="node",
            stage=StageType.AGENT,
            emitted_at=datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC),
            access_context=sample_access_context,
            display_meta=too_many_keys,
        )

    with pytest.raises(ValidationError):
        GlassboxMetadata(
            repo_id="repo",
            node_id="node",
            stage=StageType.AGENT,
            emitted_at=datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC),
            access_context=sample_access_context,
            display_meta={"too_long": "x" * 121},
        )

    with pytest.raises(ValidationError):
        GlassboxMetadata.model_validate(
            {
                "repo_id": "repo",
                "node_id": "node",
                "stage": "agent",
                "emitted_at": "2026-12-23T12:00:00Z",
                "access_context": sample_access_context.model_dump(),
                "display_meta": {"bad_float": 1.25},
            }
        )


@pytest.mark.parametrize("legacy_port", sorted(BANNED_LEGACY_PORTS))
def test_c1_and_c8_reject_banned_legacy_ports(legacy_port: int) -> None:
    with pytest.raises(ValidationError):
        DeepLinks(mlflow_url=f"http://127.0.0.1:{legacy_port}/traces")

    with pytest.raises(ValidationError):
        GlassboxRuntimeConfig(port=legacy_port)

    with pytest.raises(ValidationError):
        GlassboxRuntimeConfig(phoenix_uri=f"http://127.0.0.1:{legacy_port}")


# ---------------------------------------------------------------------------
# C2: TopologySpec
# ---------------------------------------------------------------------------


def test_c2_topology_invariants() -> None:
    # Missing Stage 0 origin when declares_synthetic_origin=True
    with pytest.raises(ValidationError):
        TopologySpec(
            topology_id="t1",
            pipeline_mode=PipelineMode.AGENTIC,
            declares_synthetic_origin=True,
            nodes=[
                TopologyNode(
                    node_id="n1",
                    label="Agent",
                    kind=NodeKind.AGENT,
                    stage=StageType.AGENT,
                )
            ],
        )

    # Dangling edge target
    with pytest.raises(ValidationError):
        TopologySpec(
            topology_id="t2",
            pipeline_mode=PipelineMode.ETL,
            declares_synthetic_origin=True,
            nodes=[
                TopologyNode(
                    node_id="origin",
                    label="Origin",
                    kind=NodeKind.SOURCE,
                    stage=StageType.ORIGIN,
                )
            ],
            edges=[TopologyEdge(edge_id="e1", source="origin", target="missing")],
        )


# ---------------------------------------------------------------------------
# C3: SourceManifestArtifact
# ---------------------------------------------------------------------------


def test_c3_source_manifest_allows_false_is_synthetic_and_caps_sample_rows() -> None:
    # Alignment 2: is_synthetic is bool (not Literal[True]) so M1 can test fail-closed rejection.
    manifest = SourceManifestArtifact(
        zero_phi_attestation=ZeroPhiAttestation(
            is_synthetic=False,
            verified_by="m1_fail_closed_test",
            badge_label="UNVERIFIED",
        ),
        base_generator=BaseGeneratorSpec(tool="TestGen", version="0.1"),
    )
    assert manifest.zero_phi_attestation.is_synthetic is False

    # Sample rows hard-capped at 25.
    with pytest.raises(ValidationError):
        RawEntitySnapshot(
            table_name="raw_tbl",
            primary_key="id",
            lineage_key_field="patient_id",
            total_rows=100,
            columns=[TableColumnSchema(name="id", value_type=ColumnValueType.INTEGER)],
            sample_rows=[{"id": i} for i in range(26)],
        )


# ---------------------------------------------------------------------------
# C4: TextProvenanceArtifact
# ---------------------------------------------------------------------------


def test_c4_text_provenance_verifies_sha256_and_offsets() -> None:
    doc_text = "Synthetic note: 21 elapsed days of physical therapy."
    good_sha = hashlib.sha256(doc_text.encode("utf-8")).hexdigest()
    excerpt = "21 elapsed days"
    start = doc_text.index(excerpt)

    valid = TextProvenanceArtifact(
        source_docs=[
            SourceDocument(
                doc_id="d1",
                author_role="PT",
                title="Note",
                text_sha256=good_sha,
                phi_scrub_version="v2.1",
                text=doc_text,
            )
        ],
        findings=[
            ProvenanceFinding(
                finding_id="f1",
                claim="Only 21 days elapsed.",
                polarity=FindingPolarity.CONTRADICTS,
                citations=[
                    TextCitation(
                        doc_id="d1",
                        char_start=start,
                        char_end=start + len(excerpt),
                        excerpt=excerpt,
                    )
                ],
            )
        ],
        grounding_verified=True,
        deterministic_rule_eval=DeterministicRuleEval(
            rule_id="r1",
            rule_name="elapsed_days",
            expression_label="days >= 42",
            inputs={"days": 21},
            computed_value=21,
            threshold=42,
            passed=False,
        ),
    )
    assert valid.artifact_type == ArtifactType.TEXT_PROVENANCE

    # Bad SHA-256 must fail
    with pytest.raises(ValidationError):
        TextProvenanceArtifact(
            source_docs=[
                SourceDocument(
                    doc_id="d1",
                    author_role="PT",
                    title="Note",
                    text_sha256="0" * 64,
                    phi_scrub_version="v2.1",
                    text=doc_text,
                )
            ],
            findings=valid.findings,
            grounding_verified=True,
        )

    # Bad excerpt offset must fail
    with pytest.raises(ValidationError):
        TextProvenanceArtifact(
            source_docs=valid.source_docs,
            findings=[
                ProvenanceFinding(
                    finding_id="f1",
                    claim="Mismatch",
                    polarity=FindingPolarity.SUPPORTS,
                    citations=[
                        TextCitation(
                            doc_id="d1",
                            char_start=0,
                            char_end=10,
                            excerpt="wrong text",
                        )
                    ],
                )
            ],
            grounding_verified=True,
        )


# ---------------------------------------------------------------------------
# C5: CodeGateArtifact, HitlDecisionArtifact, GuardrailEvaluatedPayload
# ---------------------------------------------------------------------------


def test_c5_hitl_decision_blocks_autonomous_denial() -> None:
    # Autonomous final DENIED is not even a valid enum value.
    with pytest.raises(ValidationError):
        HitlDecisionArtifact.model_validate(
            {
                "gate_title": "PA Gate",
                "subject_id": "syn-p-00412",
                "disposition": "DENIED",
                "autonomous_denial_blocked": False,
                "reason_code": "R1",
                "rationale_summary": "Denied",
                "evidence_refs": ["e1"],
                "available_actions": ["APPROVE"],
            }
        )

    # DENY_CANDIDATE requires autonomous_denial_blocked=True
    with pytest.raises(ValidationError):
        HitlDecisionArtifact(
            gate_title="PA Gate",
            subject_id="syn-p-00412",
            disposition=HitlDisposition.DENY_CANDIDATE,
            autonomous_denial_blocked=False,
            reason_code="R1",
            rationale_summary="Unmet",
            evidence_refs=["e1"],
            available_actions=[HitlAction.REQUEST_MORE_INFO],
        )

    # ESCALATE_HUMAN permits autonomous_denial_blocked=True (syn-p-00412 golden case)
    escalated = HitlDecisionArtifact(
        gate_title="PA Gate",
        subject_id="syn-p-00412",
        disposition=HitlDisposition.ESCALATE_HUMAN,
        autonomous_denial_blocked=True,
        reason_code="CONFLICT",
        rationale_summary="Conflict requires human MD.",
        evidence_refs=["e1"],
        available_actions=[HitlAction.ESCALATE_CLINICAL_DIRECTOR],
    )
    assert escalated.autonomous_denial_blocked is True

    # Non-human resolution must be rejected
    with pytest.raises(ValidationError):
        HitlResolution(
            resolved_by="agent",
            action=HitlAction.HUMAN_DENY_WITH_RATIONALE,
            rationale="auto",
            resolved_at=datetime(2026, 12, 23, 12, 5, 0, tzinfo=UTC),
        )


def test_c5_guardrail_and_code_gate_models() -> None:
    guardrail = GuardrailEvaluatedPayload(
        gate_id="g1",
        gate_name="Clinical Policy Gate",
        verdict=GuardrailOutcome.ESCALATE,
        rule_category=RuleCategory.CLINICAL_POLICY,
        business_message="Escalated to human reviewer.",
        technical_detail="21d < 42d with author conflict.",
    )
    assert guardrail.verdict == GuardrailOutcome.ESCALATE

    code_gate = CodeGateArtifact(
        language=CodeLanguage.SQL,
        code_text="SELECT 1;",
        ast_checks=[
            AstCheckResult(
                check_id="c1",
                rule_name="read_only",
                passed=True,
                severity=CheckSeverity.INFO,
                message="OK",
            )
        ],
        execution_summary=ExecutionSummary(
            status=ExecutionStatus.PASSED,
            engine="DuckDB",
            summary="Passed",
        ),
    )
    assert code_gate.artifact_type == ArtifactType.CODE_GATE


# ---------------------------------------------------------------------------
# C6: TableDeltaArtifact
# ---------------------------------------------------------------------------


def test_c6_table_delta_enforces_decimal_str_parity_and_suppression() -> None:
    cols = [
        TableColumnSchema(name="amount_usd", value_type=ColumnValueType.DECIMAL_STR),
        TableColumnSchema(name="patient_count", value_type=ColumnValueType.SUPPRESSED),
    ]
    digest = "a" * 64
    snap = TableSnapshot(
        label="DuckDB",
        row_count=1,
        null_rate=0.0,
        columns=cols,
        sample_rows=[{"amount_usd": "0.00", "patient_count": "<10 (Suppressed)"}],
    )
    delta = TableDeltaArtifact(
        table_name="gold_claims",
        before=snap,
        after=snap,
        parity_checksum=ParityChecksum(
            reference_sha256=digest,
            candidate_sha256=digest,
            matched=True,
        ),
        suppressed_cells=[
            SuppressedCell(
                snapshot=SnapshotSide.AFTER,
                row_index=0,
                column="patient_count",
                policy_code="OMOP_LT10",
            )
        ],
    )
    assert delta.parity_checksum.matched is True

    # Raw float money rejected on decimal_str column
    with pytest.raises(ValidationError):
        TableSnapshot(
            label="BadFloat",
            row_count=1,
            null_rate=0.0,
            columns=cols,
            sample_rows=[{"amount_usd": 12.5, "patient_count": 15}],
        )

    # Dollar-prefixed money rejected
    with pytest.raises(ValidationError):
        TableSnapshot(
            label="BadCurrency",
            row_count=1,
            null_rate=0.0,
            columns=cols,
            sample_rows=[{"amount_usd": "$12.50", "patient_count": 15}],
        )

    # Lying parity_checksum rejected
    with pytest.raises(ValidationError):
        ParityChecksum(reference_sha256="a" * 64, candidate_sha256="b" * 64, matched=True)


# ---------------------------------------------------------------------------
# C7 & C8 & Discriminator Alignment & Config & Protocols
# ---------------------------------------------------------------------------


def test_c7_metric_json_state_rich_visual_and_discriminator() -> None:
    metric = MetricCompareArtifact(
        comparison_title="Skew Runtime",
        unit="seconds",
        baseline=MetricPoint(label="Base", value="48.16", value_type=MetricValueType.DECIMAL_STR),
        current=MetricPoint(label="Opt", value="28.00", value_type=MetricValueType.DECIMAL_STR),
        delta_badge="1.72x",
        chart_hint=ChartHint.BAR_PAIR,
        engine_telemetry=EngineTelemetry(delta_files_scanned=20, delta_files_skipped=50),
    )
    assert metric.artifact_type == ArtifactType.METRIC_COMPARE

    with pytest.raises(ValidationError):
        MetricPoint(label="Bad", value=12.5, value_type=MetricValueType.DECIMAL_STR)

    json_state = JsonStateArtifact(
        state_scope="graph",
        patch_rfc6902=[JsonPatchOperation(op=Rfc6902Op.REPLACE, path="/step", value=2)],
        changed_keys=["step"],
        before_state={"step": 1},
    )
    visual = RichVisualArtifact(
        renderer=VisualRenderer.MARKDOWN_TABLE,
        spec="| Metric | Value |\n|---|---|\n| Speedup | 1.72x |",
        caption="Summary",
        summary_kpis=[SummaryKpi(label="Speedup", value="1.72x", tone=KpiTone.POSITIVE)],
    )

    adapter: TypeAdapter[GlassboxArtifact] = TypeAdapter(GlassboxArtifact)
    for art in (metric, json_state, visual):
        round_tripped = adapter.validate_python(art.model_dump(mode="json"))
        assert round_tripped.artifact_type == art.artifact_type

    # Mismatched outer artifact_type vs payload.artifact_type must fail
    with pytest.raises(ValidationError):
        ArtifactEmittedPayload(
            artifact_id="a1",
            role=ArtifactRole.OUTPUT,
            artifact_type=ArtifactType.TABLE_DELTA,
            business_caption="Mismatch",
            payload=visual,
        )

    edge_evt = EdgeTraversedPayload(
        edge_id="e1",
        source_node_id="a",
        target_node_id="b",
        iteration=1,
    )
    assert edge_evt.iteration == 1


def test_c8_receipt_config_and_protocols(monkeypatch: pytest.MonkeyPatch) -> None:
    receipt = TraceBundleReceipt(
        trace_path="fixtures/prior_auth_golden.gbx.ndjson",
        event_count=10,
        byte_size=4096,
        within_2mb_budget=True,
        is_synthetic_verified=True,
        zero_secret_violations=True,
        zero_host_path_leaks=True,
        passed=True,
    )
    assert receipt.passed is True

    with pytest.raises(ValidationError):
        TraceBundleReceipt(
            trace_path="fixtures/too_big.gbx.ndjson",
            event_count=10,
            byte_size=MAX_BUNDLE_BYTES + 1,
            within_2mb_budget=True,
            is_synthetic_verified=True,
            zero_secret_violations=True,
            zero_host_path_leaks=True,
            passed=True,
        )

    monkeypatch.delenv("GLASSBOX_PORT", raising=False)
    monkeypatch.delenv("GLASSBOX_MLFLOW_URI", raising=False)
    monkeypatch.delenv("GLASSBOX_PHOENIX_URI", raising=False)
    cfg = load_runtime_config()
    assert cfg.host == "127.0.0.1"
    assert cfg.port == 8130
    assert cfg.mlflow_uri == "http://127.0.0.1:5050"
    assert cfg.phoenix_uri == "http://127.0.0.1:6007"

    monkeypatch.setenv("GLASSBOX_PORT", "5000")
    with pytest.raises(ValidationError):
        GlassboxSettings().to_runtime_config()

    class _DummySink:
        def emit(self, event_dict: dict[str, Any]) -> None:
            _ = event_dict

        def flush(self) -> None:
            return None

        def close(self) -> None:
            return None

    class _DummyScrubber:
        def scrub_and_validate(self, payload: dict[str, Any], *, strict: bool) -> dict[str, Any]:
            _ = strict
            return payload

    class _DummyValidator:
        def validate_ndjson(self, path: Path) -> TraceBundleReceipt:
            return TraceBundleReceipt(
                trace_path=str(path),
                event_count=1,
                byte_size=128,
                within_2mb_budget=True,
                is_synthetic_verified=True,
                zero_secret_violations=True,
                zero_host_path_leaks=True,
                passed=True,
            )

    assert isinstance(_DummySink(), EventSinkProtocol)
    assert isinstance(_DummyScrubber(), ScrubberProtocol)
    assert isinstance(_DummyValidator(), TraceValidatorProtocol)


# ---------------------------------------------------------------------------
# Phase 5 Root-Cause Remediation Regression Tests (Findings #3, #4, #5, #6)
# ---------------------------------------------------------------------------


def test_regression_json_patch_operation_wire_and_rfc6902_parity() -> None:
    """Finding #3: default model_dump(mode='json') emits 'from' (never 'from_path')
    and passes jsonpatch.JsonPatch directly across all 6 RFC 6902 ops."""
    ops = [
        JsonPatchOperation(op=Rfc6902Op.ADD, path="/draft", value="init"),
        JsonPatchOperation.model_validate(
            {"op": Rfc6902Op.COPY, "path": "/backup", "from_path": "/draft"}
        ),
        JsonPatchOperation.model_validate(
            {"op": Rfc6902Op.MOVE, "path": "/final", "from": "/backup"}
        ),
        JsonPatchOperation(op=Rfc6902Op.REPLACE, path="/final", value="ESCALATE_HUMAN"),
        JsonPatchOperation(op=Rfc6902Op.TEST, path="/final", value="ESCALATE_HUMAN"),
        JsonPatchOperation(op=Rfc6902Op.REMOVE, path="/draft"),
    ]

    raw_patch = [op.model_dump(mode="json") for op in ops]
    for item in raw_patch:
        assert "from_path" not in item
    assert raw_patch[0] == {"op": "add", "path": "/draft", "value": "init"}
    assert raw_patch[1] == {"op": "copy", "path": "/backup", "from": "/draft"}
    assert raw_patch[2] == {"op": "move", "path": "/final", "from": "/backup"}
    assert raw_patch[3] == {"op": "replace", "path": "/final", "value": "ESCALATE_HUMAN"}
    assert raw_patch[4] == {"op": "test", "path": "/final", "value": "ESCALATE_HUMAN"}
    assert raw_patch[5] == {"op": "remove", "path": "/draft"}

    applied = jsonpatch.JsonPatch(raw_patch).apply({}, in_place=False)
    assert applied == {"final": "ESCALATE_HUMAN"}

    # Preserve explicit null values on replace/test/add while omitting 'from'.
    null_replace = JsonPatchOperation(op=Rfc6902Op.REPLACE, path="/final", value=None)
    assert null_replace.model_dump(mode="json") == {
        "op": "replace",
        "path": "/final",
        "value": None,
    }
    assert jsonpatch.JsonPatch([null_replace.model_dump(mode="json")]).apply(
        {"final": "ESCALATE_HUMAN"}, in_place=False
    ) == {"final": None}

    # Nested inside JsonStateArtifact with default model_dump(mode="json")
    artifact = JsonStateArtifact(
        state_scope="langgraph.state",
        patch_rfc6902=ops,
        changed_keys=["final"],
        before_state={},
    )
    dumped_artifact = artifact.model_dump(mode="json")
    assert all("from_path" not in op for op in dumped_artifact["patch_rfc6902"])
    assert jsonpatch.JsonPatch(dumped_artifact["patch_rfc6902"]).apply({}, in_place=False) == {
        "final": "ESCALATE_HUMAN"
    }
    # Round-trip validation using RFC 6902 alias "from"
    reloaded = JsonStateArtifact.model_validate(dumped_artifact)
    assert reloaded.patch_rfc6902[1].from_path == "/draft"
    assert reloaded.patch_rfc6902[2].from_path == "/backup"


@pytest.mark.parametrize("bad_bool", [True, False])
@pytest.mark.parametrize(
    "value_type",
    [MetricValueType.FLOAT, MetricValueType.INTEGER, MetricValueType.DECIMAL_STR],
)
def test_regression_metric_point_rejects_booleans(
    bad_bool: bool,
    value_type: MetricValueType,
) -> None:
    """Finding #4: MetricPoint.value rejects True/False before union coercion."""
    with pytest.raises(ValidationError):
        MetricPoint.model_validate(
            {"label": "metric", "value": bad_bool, "value_type": value_type.value}
        )


@pytest.mark.parametrize("bad_bool", [True, False])
def test_regression_numeric_contract_fields_reject_booleans(
    bad_bool: bool,
    sample_access_context: AccessContext,
) -> None:
    """Finding #4: Audit all int/FiniteFloat fields across schemas.py and artifacts.py."""
    with pytest.raises(ValidationError):
        TokenUsage.model_validate(
            {"prompt_tokens": bad_bool, "completion_tokens": 1, "total_tokens": 2}
        )
    with pytest.raises(ValidationError):
        GlassboxMetadata.model_validate(
            {
                "repo_id": "repo",
                "node_id": "node",
                "stage": "agent",
                "iteration": bad_bool,
                "emitted_at": "2026-12-23T12:00:00Z",
                "access_context": sample_access_context.model_dump(),
            }
        )
    with pytest.raises(ValidationError):
        TelemetryPointers.model_validate({"latency_ms": bad_bool})
    with pytest.raises(ValidationError):
        TraceBundleReceipt.model_validate(
            {
                "trace_path": "a.gbx.ndjson",
                "event_count": bad_bool,
                "byte_size": 10,
                "within_2mb_budget": True,
                "is_synthetic_verified": True,
                "zero_secret_violations": True,
                "zero_host_path_leaks": True,
                "passed": True,
            }
        )
    with pytest.raises(ValidationError):
        GlassboxRuntimeConfig.model_validate({"port": bad_bool})
    with pytest.raises(ValidationError):
        EngineTelemetry.model_validate({"delta_files_scanned": bad_bool})
    with pytest.raises(ValidationError):
        EdgeTraversedPayload.model_validate(
            {
                "edge_id": "e1",
                "source_node_id": "a",
                "target_node_id": "b",
                "iteration": bad_bool,
            }
        )
    with pytest.raises(ValidationError):
        TextCitation.model_validate(
            {"doc_id": "d1", "char_start": bad_bool, "char_end": 5, "excerpt": "hello"}
        )
    with pytest.raises(ValidationError):
        TableSnapshot.model_validate(
            {
                "label": "snap",
                "row_count": bad_bool,
                "null_rate": 0.0,
                "columns": [{"name": "c", "value_type": "integer"}],
            }
        )
    with pytest.raises(ValidationError):
        RawEntitySnapshot.model_validate(
            {
                "table_name": "raw",
                "primary_key": "id",
                "lineage_key_field": "id",
                "total_rows": bad_bool,
                "columns": [{"name": "id", "value_type": "integer"}],
            }
        )


def test_regression_secret_and_bare_host_path_detection_in_schemas(
    sample_access_context: AccessContext,
) -> None:
    """Finding #5: lowercase/Base64 Bearer, basic-auth URLs, and bare host home paths."""
    bare_host_path = "HOME=" + "/" + "Users" + "/alice"
    lowercase_base64_bearer = "bearer " + "dG9rZW4rMTIzNC81Njc4=="
    basic_auth_url = "https://svc_user:s3cr3tPass@db.internal.local/v1"

    for secret_str in (bare_host_path, lowercase_base64_bearer, basic_auth_url):
        with pytest.raises(ValidationError):
            AccessContext(
                auth_mode=AuthMode.OBO_RLS,
                principal_label=secret_str,
                has_token_present=True,
                fail_closed_enforced=True,
            )
        with pytest.raises(ValidationError):
            GlassboxMetadata(
                repo_id="repo",
                node_id="node",
                stage=StageType.AGENT,
                emitted_at=datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC),
                lineage_keys={"ref": secret_str},
                access_context=sample_access_context,
            )
        with pytest.raises(ValidationError):
            GlassboxMetadata(
                repo_id="repo",
                node_id="node",
                stage=StageType.AGENT,
                emitted_at=datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC),
                access_context=sample_access_context,
                display_meta={"note": secret_str},
            )


def test_regression_c3_raw_entity_snapshot_column_uniqueness_and_decimal_str() -> None:
    """Finding #6: RawEntitySnapshot enforces unique columns and strict decimal_str."""
    cols = [
        TableColumnSchema(name="request_id", value_type=ColumnValueType.STRING),
        TableColumnSchema(name="estimated_cost_usd", value_type=ColumnValueType.DECIMAL_STR),
    ]

    valid = RawEntitySnapshot(
        table_name="bronze_pa",
        primary_key="request_id",
        lineage_key_field="request_id",
        total_rows=2,
        columns=cols,
        sample_rows=[
            {"request_id": "r1", "estimated_cost_usd": "1450.00"},
            {"request_id": "r2", "estimated_cost_usd": "<10 (Suppressed)"},
        ],
    )
    assert valid.total_rows == 2

    # Duplicate column names rejected
    with pytest.raises(ValidationError):
        RawEntitySnapshot(
            table_name="bronze_pa",
            primary_key="request_id",
            lineage_key_field="request_id",
            total_rows=1,
            columns=[
                TableColumnSchema(name="request_id", value_type=ColumnValueType.STRING),
                TableColumnSchema(name="request_id", value_type=ColumnValueType.STRING),
            ],
        )

    # Raw float money, currency symbols, thousands commas, NaN/Inf, booleans rejected
    for bad_cost in (1450.0, "$1,450.00", "1,450.00", "$1450.00", "NaN", "Inf", True, math.nan):
        with pytest.raises(ValidationError):
            RawEntitySnapshot.model_validate(
                {
                    "table_name": "bronze_pa",
                    "primary_key": "request_id",
                    "lineage_key_field": "request_id",
                    "total_rows": 1,
                    "columns": [c.model_dump() for c in cols],
                    "sample_rows": [{"request_id": "r1", "estimated_cost_usd": bad_cost}],
                }
            )
