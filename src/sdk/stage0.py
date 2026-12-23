"""Fluent Stage 0 SourceManifestArtifact builder and emitter helper (C3)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Self

from src.contracts.artifacts import (
    BaseGeneratorSpec,
    IntakeQualityGate,
    PrepEnrichmentStep,
    RawEntitySnapshot,
    SourceManifestArtifact,
    ZeroPhiAttestation,
)
from src.contracts.schemas import (
    MAX_SAMPLE_ROWS,
    ArtifactRole,
    DisplayMetaValue,
    LensHint,
    StageType,
    TableColumnSchema,
)
from src.sdk.budget import cap_sample_rows
from src.sdk.emitter import GlassboxEmitterProtocol

__all__ = [
    "Stage0ManifestBuilder",
]


class Stage0ManifestBuilder:
    """Fluent builder constructing C3 SourceManifestArtifact with <= 25 row lineage pinning."""

    def __init__(self) -> None:
        self._attestation: ZeroPhiAttestation | None = None
        self._generator: BaseGeneratorSpec | None = None
        self._prep_steps: list[PrepEnrichmentStep] = []
        self._quality_gates: list[IntakeQualityGate] = []
        self._entity_snapshots: list[RawEntitySnapshot] = []
        self._policy_corpus_refs: list[str] = []
        self._display_meta: dict[str, DisplayMetaValue] = {}

    def with_attestation(
        self,
        *,
        is_synthetic: bool = True,
        verified_by: str,
        badge_label: str,
    ) -> Self:
        """Set Stage 0 zero-PHI synthetic provenance attestation."""
        self._attestation = ZeroPhiAttestation(
            is_synthetic=is_synthetic,
            verified_by=verified_by,
            badge_label=badge_label,
        )
        return self

    def with_generator(
        self,
        *,
        tool: str,
        version: str,
        seed: int | None = None,
        parameters: Mapping[str, str | int | float | bool] | None = None,
    ) -> Self:
        """Set Stage 0 base synthetic generator specification."""
        self._generator = BaseGeneratorSpec(
            tool=tool,
            version=version,
            seed=seed,
            parameters=dict(parameters) if parameters is not None else {},
        )
        return self

    def add_prep_step(
        self,
        *,
        step_id: str,
        name: str,
        description: str,
        record_count_out: int | None = None,
    ) -> Self:
        """Append a preprocessing or enrichment provenance step."""
        self._prep_steps.append(
            PrepEnrichmentStep(
                step_id=step_id,
                name=name,
                description=description,
                record_count_out=record_count_out,
            )
        )
        return self

    def add_quality_gate(
        self,
        *,
        gate_id: str,
        gate_name: str,
        passed: bool,
        checked_records: int,
        failed_records: int = 0,
        details: str | None = None,
    ) -> Self:
        """Append an intake data quality gate (e.g., Kahn DQD)."""
        self._quality_gates.append(
            IntakeQualityGate(
                gate_id=gate_id,
                gate_name=gate_name,
                passed=passed,
                checked_records=checked_records,
                failed_records=failed_records,
                details=details,
            )
        )
        return self

    def add_entity_snapshot(
        self,
        *,
        table_name: str,
        primary_key: str,
        lineage_key_field: str,
        columns: Sequence[TableColumnSchema],
        rows: Sequence[Mapping[str, Any]],
        total_rows: int | None = None,
        lineage_keys: Mapping[str, str] | None = None,
        max_rows: int = MAX_SAMPLE_ROWS,
        strict_pinned_overflow: bool = False,
    ) -> Self:
        """Cap rows via cap_sample_rows (pinning lineage matches first) and add snapshot."""
        capped_rows = cap_sample_rows(
            rows,
            lineage_keys=lineage_keys,
            max_rows=max_rows,
            lineage_key_field=lineage_key_field,
            strict_pinned_overflow=strict_pinned_overflow,
        )
        resolved_total = total_rows if total_rows is not None else len(rows)
        self._entity_snapshots.append(
            RawEntitySnapshot(
                table_name=table_name,
                primary_key=primary_key,
                lineage_key_field=lineage_key_field,
                total_rows=resolved_total,
                columns=list(columns),
                sample_rows=capped_rows,
            )
        )
        return self

    def add_policy_corpus_refs(self, refs: Sequence[str]) -> Self:
        """Append policy corpus references (e.g., CMS NCD/LCD identifiers)."""
        self._policy_corpus_refs.extend(refs)
        return self

    def with_display_meta(self, display_meta: Mapping[str, DisplayMetaValue]) -> Self:
        """Merge bounded display_meta entries onto the manifest."""
        self._display_meta.update(display_meta)
        return self

    def build(self) -> SourceManifestArtifact:
        """Construct and validate the frozen C3 SourceManifestArtifact."""
        if self._attestation is None:
            raise ValueError("Stage0ManifestBuilder requires with_attestation(...) before build().")
        if self._generator is None:
            raise ValueError("Stage0ManifestBuilder requires with_generator(...) before build().")
        return SourceManifestArtifact(
            zero_phi_attestation=self._attestation,
            base_generator=self._generator,
            prep_enrichment_chain=list(self._prep_steps),
            intake_quality_gates=list(self._quality_gates),
            raw_entity_snapshots=list(self._entity_snapshots),
            policy_corpus_refs=list(self._policy_corpus_refs),
            display_meta=dict(self._display_meta),
        )

    def emit(
        self,
        emitter: GlassboxEmitterProtocol,
        *,
        artifact_id: str,
        node_id: str,
        business_caption: str,
        dev_notes: str | None = None,
        emit_artifact: bool = True,
        stage: StageType = StageType.ORIGIN,
        artifact_display_meta: Mapping[str, DisplayMetaValue] | None = None,
        lens_hint: LensHint = LensHint.BOTH,
        lineage_keys: Mapping[str, str] | None = None,
    ) -> SourceManifestArtifact:
        """Build and emit Stage 0 origin manifest (and optionally the INPUT artifact event)."""
        manifest = self.build()
        emitter.emit_origin_manifest(
            artifact_id=artifact_id,
            manifest=manifest,
            node_id=node_id,
            stage=stage,
            lens_hint=lens_hint,
            lineage_keys=lineage_keys,
        )
        if emit_artifact:
            emitter.emit_artifact(
                artifact_id=artifact_id,
                role=ArtifactRole.INPUT,
                payload=manifest,
                business_caption=business_caption,
                dev_notes=dev_notes,
                node_id=node_id,
                stage=stage,
                artifact_display_meta=artifact_display_meta,
                lens_hint=lens_hint,
                lineage_keys=lineage_keys,
            )
        return manifest
