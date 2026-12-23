"""Tests for Stage0ManifestBuilder fluent API, lineage pinning, and TraceValidator checks."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from src.contracts import (
    AccessContext,
    ArtifactRole,
    ArtifactType,
    AuthMode,
    ColumnValueType,
    GlassboxEventName,
    StageType,
    TableColumnSchema,
)
from src.sdk import (
    GlassboxEmitter,
    MemoryListSink,
    NdjsonSink,
    SampleRowCapExceededError,
    Stage0ManifestBuilder,
    TraceValidator,
)


def _make_access_context() -> AccessContext:
    return AccessContext(
        auth_mode=AuthMode.LOCAL_SYNTHETIC,
        principal_label="stage0_builder_test",
        allowed_scopes=["stage0:read"],
        masked_columns=[],
        has_token_present=False,
        fail_closed_enforced=True,
    )


def test_stage0_builder_requires_attestation_and_generator() -> None:
    builder = Stage0ManifestBuilder()
    with pytest.raises(ValueError, match="with_attestation"):
        builder.build()

    builder.with_attestation(
        is_synthetic=True,
        verified_by="stage0_test_validator",
        badge_label="100% SYNTHETIC",
    )
    with pytest.raises(ValueError, match="with_generator"):
        builder.build()


def test_stage0_builder_fluent_api_and_lineage_pinning() -> None:
    rows = [
        {
            "request_id": f"pa-req-{idx:05d}",
            "patient_id": f"syn-p-{idx:05d}",
            "estimated_cost_usd": f"{100 + idx}.00",
        }
        for idx in range(40)
    ]

    manifest = (
        Stage0ManifestBuilder()
        .with_attestation(
            is_synthetic=True,
            verified_by="glassbox_stage0_v1",
            badge_label="100% SYNTHETIC — ZERO PHI",
        )
        .with_generator(
            tool="Synthea",
            version="3.3.0",
            seed=202612,
            parameters={"cohort_size": 40},
        )
        .add_prep_step(
            step_id="prep-01",
            name="Synthea Export",
            description="Generate synthetic patient cohort.",
            record_count_out=40,
        )
        .add_quality_gate(
            gate_id="dqd-01",
            gate_name="Kahn DQD Completeness",
            passed=True,
            checked_records=40,
            failed_records=0,
            details="Zero missing identifiers.",
        )
        .add_entity_snapshot(
            table_name="bronze_synthea_requests",
            primary_key="request_id",
            lineage_key_field="patient_id",
            columns=[
                TableColumnSchema(name="request_id", value_type=ColumnValueType.STRING),
                TableColumnSchema(name="patient_id", value_type=ColumnValueType.STRING),
                TableColumnSchema(
                    name="estimated_cost_usd",
                    value_type=ColumnValueType.DECIMAL_STR,
                ),
            ],
            rows=rows,
            lineage_keys={"patient_id": "syn-p-00038"},
        )
        .add_policy_corpus_refs(["CMS-LCD-L33721", "CMS-NCD-220.2"])
        .with_display_meta({"synthetic": True, "dqd_passed": 1})
        .build()
    )

    assert manifest.artifact_type == ArtifactType.SOURCE_MANIFEST
    assert manifest.zero_phi_attestation.is_synthetic is True
    assert manifest.base_generator.tool == "Synthea"
    assert len(manifest.prep_enrichment_chain) == 1
    assert len(manifest.intake_quality_gates) == 1
    assert manifest.policy_corpus_refs == ["CMS-LCD-L33721", "CMS-NCD-220.2"]
    assert manifest.display_meta == {"synthetic": True, "dqd_passed": 1}

    snap = manifest.raw_entity_snapshots[0]
    assert snap.total_rows == 40
    assert len(snap.sample_rows) == 25
    assert snap.sample_rows[0]["patient_id"] == "syn-p-00038"


def test_stage0_builder_strict_pinned_overflow_raises() -> None:
    rows = [{"id": f"r-{i}", "cohort": "hot"} for i in range(6)]
    builder = (
        Stage0ManifestBuilder()
        .with_attestation(
            is_synthetic=True,
            verified_by="validator",
            badge_label="SYNTHETIC",
        )
        .with_generator(tool="SyntheticGen", version="1.0.0")
    )
    with pytest.raises(SampleRowCapExceededError):
        builder.add_entity_snapshot(
            table_name="bronze_hot",
            primary_key="id",
            lineage_key_field="cohort",
            columns=[
                TableColumnSchema(name="id", value_type=ColumnValueType.STRING),
                TableColumnSchema(name="cohort", value_type=ColumnValueType.STRING),
            ],
            rows=rows,
            lineage_keys={"cohort": "hot"},
            max_rows=3,
            strict_pinned_overflow=True,
        )


def test_stage0_builder_emit_artifact_true_vs_false_and_validator(tmp_path: Path) -> None:
    builder = (
        Stage0ManifestBuilder()
        .with_attestation(
            is_synthetic=True,
            verified_by="glassbox_stage0_v1",
            badge_label="100% SYNTHETIC — ZERO PHI",
        )
        .with_generator(tool="Synthea", version="3.3.0", seed=12345)
        .add_quality_gate(
            gate_id="dqd-01",
            gate_name="Zero PHI Gate",
            passed=True,
            checked_records=10,
        )
    )

    # emit_artifact=True emits BOTH origin.manifest and artifact.emitted (INPUT).
    sink_both = MemoryListSink()
    emitter_both = GlassboxEmitter(
        repo_id="glassbox-stage0-test",
        access_context=_make_access_context(),
        sink=sink_both,
        clock=lambda: datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC),
        probe_active_telemetry=False,
    )
    manifest = builder.emit(
        emitter_both,
        artifact_id="art-origin-1",
        node_id="origin_node",
        business_caption="Synthetic Stage 0 origin.",
        dev_notes="Verified synthetic.",
        emit_artifact=True,
        artifact_display_meta={"verified": True},
    )
    assert manifest.artifact_type == ArtifactType.SOURCE_MANIFEST
    assert [ev["name"] for ev in sink_both.events] == [
        GlassboxEventName.ORIGIN_MANIFEST.value,
        GlassboxEventName.ARTIFACT_EMITTED.value,
    ]
    assert sink_both.events[1]["value"]["role"] == ArtifactRole.INPUT.value
    assert sink_both.events[1]["value"]["artifact_type"] == ArtifactType.SOURCE_MANIFEST.value
    assert sink_both.events[1]["value"]["display_meta"] == {"verified": True}

    # emit_artifact=False emits ONLY origin.manifest.
    sink_only = MemoryListSink()
    emitter_only = GlassboxEmitter(
        repo_id="glassbox-stage0-test",
        access_context=_make_access_context(),
        sink=sink_only,
        clock=lambda: datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC),
        probe_active_telemetry=False,
    )
    builder.emit(
        emitter_only,
        artifact_id="art-origin-2",
        node_id="origin_node",
        business_caption="Origin only.",
        emit_artifact=False,
        stage=StageType.ORIGIN,
    )
    assert [ev["name"] for ev in sink_only.events] == [GlassboxEventName.ORIGIN_MANIFEST.value]

    # TraceValidator round-trip: is_synthetic=True passes; is_synthetic=False fails receipt.
    valid_path = tmp_path / "stage0_valid.gbx.ndjson"
    with NdjsonSink(valid_path) as ndjson_sink:
        emitter_file = GlassboxEmitter(
            repo_id="glassbox-stage0-test",
            access_context=_make_access_context(),
            sink=ndjson_sink,
            clock=lambda: datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC),
            probe_active_telemetry=False,
        )
        builder.emit(
            emitter_file,
            artifact_id="art-origin-valid",
            node_id="origin_node",
            business_caption="Valid Stage 0 trace.",
        )

    receipt = TraceValidator().validate_ndjson(valid_path)
    assert receipt.passed is True
    assert receipt.is_synthetic_verified is True
    assert receipt.artifact_types_present == [ArtifactType.SOURCE_MANIFEST]

    invalid_path = tmp_path / "stage0_non_synthetic.gbx.ndjson"
    with NdjsonSink(invalid_path) as ndjson_sink_bad:
        emitter_bad = GlassboxEmitter(
            repo_id="glassbox-stage0-test",
            access_context=_make_access_context(),
            sink=ndjson_sink_bad,
            clock=lambda: datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC),
            probe_active_telemetry=False,
        )
        (
            Stage0ManifestBuilder()
            .with_attestation(
                is_synthetic=False,
                verified_by="glassbox_stage0_v1",
                badge_label="NON-SYNTHETIC TEST",
            )
            .with_generator(tool="TestGen", version="0.1.0")
            .emit(
                emitter_bad,
                artifact_id="art-origin-bad",
                node_id="origin_node",
                business_caption="Non-synthetic trace should fail verification.",
            )
        )

    bad_receipt = TraceValidator().validate_ndjson(invalid_path)
    assert bad_receipt.is_synthetic_verified is False
    assert bad_receipt.passed is False
