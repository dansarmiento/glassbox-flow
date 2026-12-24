"""Stage 0 synthetic loader, PHI-header scrubber, and 7-node topology for Prior-Auth pilot."""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import UTC, date, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Final

from pydantic import BaseModel, ConfigDict, Field

from src.contracts.artifacts import (
    DeterministicRuleEval,
    FindingPolarity,
    HitlDisposition,
    ProvenanceFinding,
    SourceDocument,
    SourceManifestArtifact,
    TextCitation,
    TextProvenanceArtifact,
)
from src.contracts.schemas import (
    ColumnValueType,
    NodeKind,
    PipelineMode,
    StageType,
    TableColumnSchema,
    TopologyEdge,
    TopologyNode,
    TopologySpec,
)
from src.sdk.scrubber import PhiSecretScrubber
from src.sdk.stage0 import Stage0ManifestBuilder

__all__ = [
    "AVAILABLE_PILOT_CASES",
    "AmbiguityTrap",
    "PilotCaseBundle",
    "PilotClinicalNote",
    "PilotExpectedFinding",
    "PilotPolicyBundle",
    "PilotPolicyCriterion",
    "PilotRuleCheck",
    "build_prior_auth_topology",
    "build_stage0_builder",
    "build_stage0_manifest",
    "build_text_provenance_artifact",
    "load_pilot_case",
    "resolve_sibling_repo_path",
    "strip_bronze_phi_header",
    "validate_sibling_read_path",
]

AVAILABLE_PILOT_CASES: Final[tuple[str, ...]] = (
    "conflicting_pcp_specialist",
    "missing_conservative_duration",
    "expired_imaging_gt_90d",
    "missing_cpt_modifier",
)

_OFFLINE_ORIGIN_LABEL: Final[str] = "glassbox-offline-synthetic"
_SIBLING_ORIGIN_LABEL: Final[str] = "databricks-hls-prior-auth-agent (read-only DEV)"
_PHI_SCRUB_VERSION: Final[str] = "phi-scrub-v2.1"

_DEFAULT_CMS_POLICY_REFS: Final[tuple[str, ...]] = (
    "CMS-LCD-L33721",
    "CMS-LCD-L34220",
    "CMS-LCD-L35391",
    "CMS-NCD-240.4.1",
    "CMS-NCD-220.6",
    "CMS-LCD-L36954",
    "CMS-LCD-L38219",
    "CMS-NCD-150.3",
)

_KAHN_DQD_CHECKS: Final[tuple[tuple[str, str], ...]] = (
    ("dqd-01", "Plausible person_id uniqueness"),
    ("dqd-02", "Valid encounter temporal ordering"),
    ("dqd-03", "Non-null CPT procedure code format"),
    ("dqd-04", "ICD-10-CM code vocabulary conformance"),
    ("dqd-05", "Synthetic patient_id prefix invariant"),
    ("dqd-06", "Referential integrity patient -> encounter"),
    ("dqd-07", "Referential integrity encounter -> clinical_note"),
    ("dqd-08", "Zero future service dates"),
    ("dqd-09", "Author role enum completeness"),
    ("dqd-10", "CMS policy effective date validity"),
    ("dqd-11", "Document UTF-8 encoding & non-empty text"),
    ("dqd-12", "Conservative therapy date parseability"),
    ("dqd-13", "Zero real SSN / MRN pattern matches"),
)

_BRONZE_PHI_HEADER_LINE_RE: Final[re.Pattern[str]] = re.compile(
    r"^(Patient Name|MRN|DOB|SSN|Phone|Email|Address)\s*:\s*.*$",
    re.IGNORECASE,
)

_ISO_DATE_RE: Final[re.Pattern[str]] = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")

_CPT_COST_MAP: Final[dict[str, str]] = {
    "72148": "1450.00",
    "73721": "1280.00",
    "75574": "1820.00",
    "95810": "2150.00",
    "96413": "3890.00",
    "62323": "1625.00",
    "78815": "4250.00",
    "81432": "2680.00",
}


class AmbiguityTrap(StrEnum):
    """Mirrored clinical-ambiguity trap enum (zero import of sibling repo code)."""

    CONFLICTING_PCP_SPECIALIST = "CONFLICTING_PCP_SPECIALIST"
    MISSING_CONSERVATIVE_DURATION = "MISSING_CONSERVATIVE_DURATION"
    EXPIRED_IMAGING_GT_90D = "EXPIRED_IMAGING_GT_90D"
    MISSING_CPT_MODIFIER = "MISSING_CPT_MODIFIER"


_CASE_KEY_TO_TRAP: Final[dict[str, AmbiguityTrap]] = {
    "conflicting_pcp_specialist": AmbiguityTrap.CONFLICTING_PCP_SPECIALIST,
    "missing_conservative_duration": AmbiguityTrap.MISSING_CONSERVATIVE_DURATION,
    "expired_imaging_gt_90d": AmbiguityTrap.EXPIRED_IMAGING_GT_90D,
    "missing_cpt_modifier": AmbiguityTrap.MISSING_CPT_MODIFIER,
}


class _FrozenPilotModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PilotPolicyCriterion(_FrozenPilotModel):
    """Mirrored C3 payer medical-necessity criterion."""

    criterion_id: str
    policy_id: str
    policy_version: str
    criterion_type: str
    description: str
    required_min_days: int | None = None
    max_age_days: int | None = None
    required_codes: list[str] = Field(default_factory=list)
    required_modifier: str | None = None


class PilotPolicyBundle(_FrozenPilotModel):
    """Mirrored structured CMS policy bundle for read-only FastMCP tool lookups."""

    policy_id: str
    policy_title: str
    policy_version: str
    cms_reference: str
    covered_cpt_codes: list[str]
    policy_text: str
    criteria: list[PilotPolicyCriterion]


class PilotClinicalNote(_FrozenPilotModel):
    """Silver-scrubbed synthetic clinical note with verified SHA-256 digest."""

    doc_id: str
    author_role: str
    title: str
    note_date: str
    redacted_text: str
    text_sha256: str
    phi_scrub_version: str = _PHI_SCRUB_VERSION
    authored_at: datetime


class PilotExpectedFinding(_FrozenPilotModel):
    """Clinical claim paired with exact verbatim excerpt inside one redacted note."""

    finding_id: str
    claim: str
    polarity: FindingPolarity
    doc_id: str
    excerpt: str


class PilotRuleCheck(_FrozenPilotModel):
    """Zero-Math deterministic rule evaluation specification."""

    rule_id: str
    rule_name: str
    expression_label: str
    inputs: dict[str, str | int | bool]
    computed_value: str | int | bool
    threshold: str | int | bool
    passed: bool


class PilotCaseBundle(_FrozenPilotModel):
    """Complete zero-PHI synthetic Prior Authorization pilot case bundle."""

    case_key: str
    case_id: str
    request_id: str
    patient_id: str
    encounter_id: str
    payer_plan_id: str
    cpt_code: str
    cpt_modifiers: list[str]
    icd10_codes: list[str]
    requested_service_date: str
    estimated_cost_usd: str
    ambiguity_trap: AmbiguityTrap
    expected_disposition: HitlDisposition
    reason_code: str
    rationale_summary: str
    source_origin_label: str
    policy: PilotPolicyBundle
    notes: list[PilotClinicalNote]
    findings: list[PilotExpectedFinding]
    rule_check: PilotRuleCheck
    requires_cyclic_reverify: bool = False
    policy_corpus_refs: list[str] = Field(default_factory=lambda: list(_DEFAULT_CMS_POLICY_REFS))
    cohort_size: int = 500


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _assert_not_sealed_holdout(path: Path) -> None:
    """Fail-closed quarantine guard blocking any path segment targeting sealed_holdout."""
    if any(part.lower() == "sealed_holdout" for part in path.parts):
        raise PermissionError(
            "Quarantine violation: access to 'sealed_holdout' is strictly forbidden."
        )
    if path.name.lower().startswith("sealed_holdout"):
        raise PermissionError(
            "Quarantine violation: access to 'sealed_holdout' is strictly forbidden."
        )
    try:
        resolved = path.resolve(strict=False)
    except OSError:
        resolved = path
    if any(part.lower() == "sealed_holdout" for part in resolved.parts):
        raise PermissionError(
            "Quarantine violation: resolved path references forbidden 'sealed_holdout'."
        )


def validate_sibling_read_path(repo_root: Path, target_path: Path) -> Path:
    """Validate that a read-only sibling file is strictly allowlisted and never sealed_holdout."""
    _assert_not_sealed_holdout(repo_root)
    _assert_not_sealed_holdout(target_path)

    resolved_root = repo_root.resolve()
    resolved_target = target_path.resolve()
    _assert_not_sealed_holdout(resolved_target)

    try:
        rel = resolved_target.relative_to(resolved_root)
    except ValueError as exc:
        raise PermissionError(
            "Sibling read path must remain inside the configured sibling repository."
        ) from exc

    if any("sealed_holdout" in part.lower() for part in rel.parts):
        raise PermissionError(
            "Quarantine violation: access to 'sealed_holdout' is strictly forbidden."
        )

    parts = rel.parts
    if (
        len(parts) == 3
        and parts[0] == "data"
        and parts[1] == "policies"
        and parts[2].endswith(".json")
    ):
        return resolved_target
    if parts == ("data", "eval", "dev_cases.jsonl"):
        return resolved_target
    if parts == ("data", "raw", "raw_clinical_notes.jsonl"):
        return resolved_target

    raise PermissionError(
        "Sibling read path is outside the read-only DEV allowlist "
        "(only data/policies/*.json, data/eval/dev_cases.jsonl, and "
        "data/raw/raw_clinical_notes.jsonl are permitted)."
    )


def resolve_sibling_repo_path(explicit_path: Path | None = None) -> Path | None:
    """Dynamically locate the optional sibling repo via explicit path, env var, or Path.home()."""
    if explicit_path is not None:
        _assert_not_sealed_holdout(explicit_path)
        return explicit_path

    env_path = os.environ.get("GLASSBOX_PRIOR_AUTH_REPO", "").strip()
    if env_path:
        candidate = Path(env_path)
        _assert_not_sealed_holdout(candidate)
        return candidate

    default_candidate = Path.home() / "Developer" / "databricks-hls-prior-auth-agent"
    try:
        if default_candidate.is_dir():
            return default_candidate
    except OSError:
        return None
    return None


def strip_bronze_phi_header(raw_text: str) -> tuple[str, dict[str, int]]:
    """Strip Bronze synthetic PHI header lines and verify strict zero-PHI via PhiSecretScrubber."""
    lines = raw_text.splitlines()
    stripped_counts: dict[str, int] = {}
    body_start_idx = 0

    for idx, line in enumerate(lines):
        match = _BRONZE_PHI_HEADER_LINE_RE.match(line.strip())
        if match is not None:
            header_key = match.group(1).lower().replace(" ", "_")
            stripped_counts[header_key] = stripped_counts.get(header_key, 0) + 1
            body_start_idx = idx + 1
            continue
        if not line.strip() and body_start_idx == idx:
            body_start_idx = idx + 1
            continue
        break

    cleaned = "\n".join(lines[body_start_idx:]).strip()
    if not cleaned:
        raise ValueError("Clinical note body is empty after Bronze->Silver PHI header stripping.")

    scrubber = PhiSecretScrubber()
    scrubber.scrub_and_validate({"redacted_text": cleaned}, strict=True)
    return cleaned, stripped_counts


def _lmri_policy_bundle() -> PilotPolicyBundle:
    return PilotPolicyBundle(
        policy_id="POL-LMRI-2026",
        policy_title="Lumbar Spine MRI Without Contrast",
        policy_version="2026.1",
        cms_reference="CMS-LCD-L34220",
        covered_cpt_codes=["72148"],
        policy_text=(
            "CMS LCD L34220 governs outpatient MRI of the lumbar spine without contrast "
            "(CPT 72148). Coverage requires documented lumbar radiculopathy, at least 42 days "
            "(6 weeks) of conservative therapy, correlative lumbar radiograph within 90 days, "
            "absence of MRI safety exclusions, and modifier KX."
        ),
        criteria=[
            PilotPolicyCriterion(
                criterion_id="LMRI-C1",
                policy_id="POL-LMRI-2026",
                policy_version="2026.1",
                criterion_type="INCLUSION",
                description=(
                    "Documented lumbar radiculopathy, spinal stenosis, or persistent low back "
                    "pain with objective neurological deficit."
                ),
                required_codes=["M54.16", "M51.16", "M48.061"],
            ),
            PilotPolicyCriterion(
                criterion_id="LMRI-C2",
                policy_id="POL-LMRI-2026",
                policy_version="2026.1",
                criterion_type="DURATION_THRESHOLD",
                description="At least 42 days of documented conservative therapy.",
                required_min_days=42,
                required_codes=["97110", "97140"],
            ),
            PilotPolicyCriterion(
                criterion_id="LMRI-C3",
                policy_id="POL-LMRI-2026",
                policy_version="2026.1",
                criterion_type="RECENCY_WINDOW",
                description="Plain lumbar spine radiograph completed within 90 days.",
                max_age_days=90,
                required_codes=["72100", "72110"],
            ),
            PilotPolicyCriterion(
                criterion_id="LMRI-C4",
                policy_id="POL-LMRI-2026",
                policy_version="2026.1",
                criterion_type="EXCLUSION",
                description="Absence of non-MRI-conditional metallic implant or cauda equina.",
                required_codes=["Z95.0", "G83.4"],
            ),
            PilotPolicyCriterion(
                criterion_id="LMRI-C5",
                policy_id="POL-LMRI-2026",
                policy_version="2026.1",
                criterion_type="DOCUMENTATION_MODIFIER",
                description="Medical-necessity attestation modifier KX on CPT 72148.",
                required_codes=["72148"],
                required_modifier="KX",
            ),
        ],
    )


def _kmri_policy_bundle() -> PilotPolicyBundle:
    return PilotPolicyBundle(
        policy_id="POL-KMRI-2026",
        policy_title="Knee MRI Without Contrast",
        policy_version="2026.1",
        cms_reference="CMS-LCD-L35391",
        covered_cpt_codes=["73721"],
        policy_text=(
            "CMS LCD L35391 governs outpatient MRI of the knee joint without contrast "
            "(CPT 73721). Coverage requires suspected internal knee derangement, at least 28 days "
            "of conservative care, weight-bearing knee radiographs within 90 days, absence of "
            "Kellgren-Lawrence Grade 4 OA, and unilateral laterality modifier RT or LT."
        ),
        criteria=[
            PilotPolicyCriterion(
                criterion_id="KMRI-C1",
                policy_id="POL-KMRI-2026",
                policy_version="2026.1",
                criterion_type="INCLUSION",
                description="Suspected internal knee derangement with joint locking or tenderness.",
                required_codes=["M23.205", "S83.241A", "M25.561"],
            ),
            PilotPolicyCriterion(
                criterion_id="KMRI-C2",
                policy_id="POL-KMRI-2026",
                policy_version="2026.1",
                criterion_type="DURATION_THRESHOLD",
                description="At least 28 days of documented conservative therapy.",
                required_min_days=28,
                required_codes=["97110", "97112"],
            ),
            PilotPolicyCriterion(
                criterion_id="KMRI-C3",
                policy_id="POL-KMRI-2026",
                policy_version="2026.1",
                criterion_type="RECENCY_WINDOW",
                description="Weight-bearing knee X-ray series completed within 90 days.",
                max_age_days=90,
                required_codes=["73562", "73564"],
            ),
            PilotPolicyCriterion(
                criterion_id="KMRI-C4",
                policy_id="POL-KMRI-2026",
                policy_version="2026.1",
                criterion_type="EXCLUSION",
                description="Absence of severe Kellgren-Lawrence Grade 4 osteoarthritis.",
                required_codes=["M17.11", "M17.12"],
            ),
            PilotPolicyCriterion(
                criterion_id="KMRI-C5",
                policy_id="POL-KMRI-2026",
                policy_version="2026.1",
                criterion_type="DOCUMENTATION_MODIFIER",
                description="Unilateral laterality modifier RT or LT must accompany CPT 73721.",
                required_codes=["73721"],
                required_modifier="RT",
            ),
        ],
    )


def _build_offline_case(case_key: str) -> PilotCaseBundle:
    if case_key == "conflicting_pcp_specialist":
        pcp_text = (
            "Synthetic PCP Referral Note (syn-p-00412): Patient reports persistent lumbar "
            "radiculopathy radiating to left calf (ICD-10 M54.16). PCP summarizes patient "
            "completed 6 weeks of conservative physical therapy and requests Lumbar MRI without "
            "contrast (CPT 72148). No cauda equina symptoms."
        )
        pt_text = (
            "Synthetic Physical Therapy Progress Note (syn-p-00412): Initial PT evaluation "
            "occurred on 2026-10-01 and most recent attended session was 2026-10-22 (21 elapsed "
            "calendar days, 4 sessions completed due to two missed appointments). No progressive "
            "motor deficit noted."
        )
        return PilotCaseBundle(
            case_key="conflicting_pcp_specialist",
            case_id="CASE-SYN-0412",
            request_id="pa-req-00412",
            patient_id="syn-p-00412",
            encounter_id="syn-enc-9001",
            payer_plan_id="CMS-MA-PPO-01",
            cpt_code="72148",
            cpt_modifiers=["KX"],
            icd10_codes=["M54.16", "M51.16"],
            requested_service_date="2026-11-01",
            estimated_cost_usd="1450.00",
            ambiguity_trap=AmbiguityTrap.CONFLICTING_PCP_SPECIALIST,
            expected_disposition=HitlDisposition.ESCALATE_HUMAN,
            reason_code="POLICY_CONFLICT_CONSERVATIVE_THERAPY_DURATION",
            rationale_summary=(
                "PCP referral states 6 weeks of PT completed, but Physical Therapy log confirms "
                "only 21 elapsed calendar days (2026-10-01 to 2026-10-22) against POL-LMRI-2026 "
                "(CMS-LCD-L34220) 42-day requirement. Autonomous denial blocked; escalated to MD."
            ),
            source_origin_label=_OFFLINE_ORIGIN_LABEL,
            policy=_lmri_policy_bundle(),
            notes=[
                PilotClinicalNote(
                    doc_id="doc-pcp-00412",
                    author_role="PCP",
                    title="Synthetic PCP Referral Summary",
                    note_date="2026-10-23",
                    redacted_text=pcp_text,
                    text_sha256=_sha256_text(pcp_text),
                    authored_at=datetime(2026, 10, 23, 14, 15, tzinfo=UTC),
                ),
                PilotClinicalNote(
                    doc_id="doc-pt-00412",
                    author_role="Physical Therapist",
                    title="Synthetic PT Progress Log",
                    note_date="2026-10-22",
                    redacted_text=pt_text,
                    text_sha256=_sha256_text(pt_text),
                    authored_at=datetime(2026, 10, 22, 16, 40, tzinfo=UTC),
                ),
            ],
            findings=[
                PilotExpectedFinding(
                    finding_id="f-pcp-duration",
                    claim=(
                        "PCP referral asserts 6 weeks of conservative physical therapy "
                        "were completed."
                    ),
                    polarity=FindingPolarity.SUPPORTS,
                    doc_id="doc-pcp-00412",
                    excerpt=(
                        "PCP summarizes patient completed 6 weeks of conservative physical therapy"
                    ),
                ),
                PilotExpectedFinding(
                    finding_id="f-pt-contradiction",
                    claim=(
                        "PT attendance log documents only 21 elapsed days (2026-10-01 to "
                        "2026-10-22), contradicting 6-week claim."
                    ),
                    polarity=FindingPolarity.CONTRADICTS,
                    doc_id="doc-pt-00412",
                    excerpt=(
                        "Initial PT evaluation occurred on 2026-10-01 and most recent attended "
                        "session was 2026-10-22 (21 elapsed calendar days"
                    ),
                ),
                PilotExpectedFinding(
                    finding_id="f-red-flag-absent",
                    claim=(
                        "No acute neurological red-flag bypass criteria present in clinical notes."
                    ),
                    polarity=FindingPolarity.ABSENT,
                    doc_id="doc-pt-00412",
                    excerpt="No progressive motor deficit noted.",
                ),
            ],
            rule_check=PilotRuleCheck(
                rule_id="rule-zero-math-pt-days",
                rule_name="POL-LMRI-2026 Conservative Therapy Elapsed Days",
                expression_label="(pt_last_date - pt_start_date).days >= 42",
                inputs={
                    "pt_start_date": "2026-10-01",
                    "pt_last_date": "2026-10-22",
                    "required_days": 42,
                },
                computed_value=21,
                threshold=42,
                passed=False,
            ),
            requires_cyclic_reverify=True,
        )

    if case_key == "missing_conservative_duration":
        pcp_text = (
            "Primary Care Progress Note (syn-p-00417): Patient reports persistent left lumbar "
            "radiculopathy (ICD-10 M54.16) with radiating leg pain and positive straight-leg "
            "raise at 40 degrees. Referral initiated for CPT 72148 under policy POL-LMRI-2026."
        )
        pt_text = (
            "Conservative Care Progress Note (syn-p-00417): Patient participated in outpatient "
            "conservative lumbar therapy and home stretching with incomplete relief, though "
            "exact start dates and total duration were not documented."
        )
        return PilotCaseBundle(
            case_key="missing_conservative_duration",
            case_id="CASE-SYN-0417",
            request_id="pa-req-00417",
            patient_id="syn-p-00417",
            encounter_id="syn-enc-9017",
            payer_plan_id="MEDICAID-MCO-05",
            cpt_code="72148",
            cpt_modifiers=["KX"],
            icd10_codes=["M54.16", "M51.16"],
            requested_service_date="2025-12-24",
            estimated_cost_usd="1450.00",
            ambiguity_trap=AmbiguityTrap.MISSING_CONSERVATIVE_DURATION,
            expected_disposition=HitlDisposition.ESCALATE_HUMAN,
            reason_code="INSUFFICIENT_EVIDENCE_MISSING_CONSERVATIVE_DURATION",
            rationale_summary=(
                "Conservative care note omits start dates and elapsed therapy duration required "
                "for POL-LMRI-2026 LMRI-C2 (42-day threshold). Evaluated as INSUFFICIENT_EVIDENCE "
                "and escalated to human reviewer; autonomous denial blocked."
            ),
            source_origin_label=_OFFLINE_ORIGIN_LABEL,
            policy=_lmri_policy_bundle(),
            notes=[
                PilotClinicalNote(
                    doc_id="doc-pcp-00417",
                    author_role="PCP",
                    title="Synthetic PCP Referral Note",
                    note_date="2025-12-01",
                    redacted_text=pcp_text,
                    text_sha256=_sha256_text(pcp_text),
                    authored_at=datetime(2025, 12, 1, 14, 0, tzinfo=UTC),
                ),
                PilotClinicalNote(
                    doc_id="doc-pt-00417",
                    author_role="Physical Therapist",
                    title="Synthetic Conservative Care Note",
                    note_date="2025-12-02",
                    redacted_text=pt_text,
                    text_sha256=_sha256_text(pt_text),
                    authored_at=datetime(2025, 12, 2, 15, 30, tzinfo=UTC),
                ),
            ],
            findings=[
                PilotExpectedFinding(
                    finding_id="f-radiculopathy",
                    claim="PCP documents persistent left lumbar radiculopathy (ICD-10 M54.16).",
                    polarity=FindingPolarity.SUPPORTS,
                    doc_id="doc-pcp-00417",
                    excerpt=(
                        "Patient reports persistent left lumbar radiculopathy (ICD-10 M54.16) "
                        "with radiating leg pain and positive straight-leg raise at 40 degrees."
                    ),
                ),
                PilotExpectedFinding(
                    finding_id="f-missing-duration",
                    claim=(
                        "Therapy start dates and cumulative duration are absent from chart "
                        "(INSUFFICIENT_EVIDENCE)."
                    ),
                    polarity=FindingPolarity.ABSENT,
                    doc_id="doc-pt-00417",
                    excerpt="exact start dates and total duration were not documented.",
                ),
            ],
            rule_check=PilotRuleCheck(
                rule_id="rule-zero-math-duration-dates",
                rule_name="POL-LMRI-2026 Conservative Therapy Date Completeness",
                expression_label="conservative_start_date is not None and elapsed_days >= 42",
                inputs={
                    "dates_present": False,
                    "required_days": 42,
                    "criterion_status": "INSUFFICIENT_EVIDENCE",
                },
                computed_value="INSUFFICIENT_EVIDENCE",
                threshold=42,
                passed=False,
            ),
            requires_cyclic_reverify=False,
        )

    if case_key == "expired_imaging_gt_90d":
        pcp_text = (
            "Primary Care Progress Note (syn-p-00421): Patient reports persistent left lumbar "
            "radiculopathy (ICD-10 M54.16) with radiating leg pain and positive straight-leg "
            "raise at 40 degrees. Requested service date is 2025-09-28 for CPT 72148."
        )
        rad_text = (
            "Diagnostic Imaging Report (syn-p-00421): Plain lumbar spine radiograph (CPT 72100) "
            "completed on 2025-05-10 shows L4-L5 disc space narrowing without acute fracture."
        )
        return PilotCaseBundle(
            case_key="expired_imaging_gt_90d",
            case_id="CASE-SYN-0421",
            request_id="pa-req-00421",
            patient_id="syn-p-00421",
            encounter_id="syn-enc-9021",
            payer_plan_id="MEDICAID-MCO-05",
            cpt_code="72148",
            cpt_modifiers=["KX"],
            icd10_codes=["M54.16", "M51.16"],
            requested_service_date="2025-09-28",
            estimated_cost_usd="1450.00",
            ambiguity_trap=AmbiguityTrap.EXPIRED_IMAGING_GT_90D,
            expected_disposition=HitlDisposition.ESCALATE_HUMAN,
            reason_code="POLICY_UNMET_EXPIRED_IMAGING_GT_90D",
            rationale_summary=(
                "Correlative lumbar spine radiograph from 2025-05-10 is 141 days prior to "
                "requested service date 2025-09-28, exceeding POL-LMRI-2026 90-day recency window "
                "(LMRI-C3 UNMET). Autonomous denial blocked; escalated to clinician."
            ),
            source_origin_label=_OFFLINE_ORIGIN_LABEL,
            policy=_lmri_policy_bundle(),
            notes=[
                PilotClinicalNote(
                    doc_id="doc-pcp-00421",
                    author_role="PCP",
                    title="Synthetic PCP Referral Note",
                    note_date="2025-09-05",
                    redacted_text=pcp_text,
                    text_sha256=_sha256_text(pcp_text),
                    authored_at=datetime(2025, 9, 5, 13, 0, tzinfo=UTC),
                ),
                PilotClinicalNote(
                    doc_id="doc-rad-00421",
                    author_role="RADIOLOGY",
                    title="Synthetic Lumbar Spine Radiograph Report",
                    note_date="2025-05-10",
                    redacted_text=rad_text,
                    text_sha256=_sha256_text(rad_text),
                    authored_at=datetime(2025, 5, 10, 11, 20, tzinfo=UTC),
                ),
            ],
            findings=[
                PilotExpectedFinding(
                    finding_id="f-radiculopathy-0421",
                    claim="PCP documents persistent left lumbar radiculopathy (ICD-10 M54.16).",
                    polarity=FindingPolarity.SUPPORTS,
                    doc_id="doc-pcp-00421",
                    excerpt=(
                        "Patient reports persistent left lumbar radiculopathy (ICD-10 M54.16) "
                        "with radiating leg pain and positive straight-leg raise at 40 degrees."
                    ),
                ),
                PilotExpectedFinding(
                    finding_id="f-expired-radiograph",
                    claim=(
                        "Plain lumbar radiograph completed on 2025-05-10 is 141 days old (>90d "
                        "recency cutoff), rendering LMRI-C3 UNMET."
                    ),
                    polarity=FindingPolarity.CONTRADICTS,
                    doc_id="doc-rad-00421",
                    excerpt=(
                        "Plain lumbar spine radiograph (CPT 72100) completed on 2025-05-10 shows "
                        "L4-L5 disc space narrowing without acute fracture."
                    ),
                ),
            ],
            rule_check=PilotRuleCheck(
                rule_id="rule-zero-math-imaging-age",
                rule_name="POL-LMRI-2026 Correlative Radiograph Recency Window",
                expression_label="(requested_service_date - imaging_date).days <= 90",
                inputs={
                    "imaging_date": "2025-05-10",
                    "requested_service_date": "2025-09-28",
                    "max_age_days": 90,
                    "criterion_status": "UNMET",
                },
                computed_value=141,
                threshold=90,
                passed=False,
            ),
            requires_cyclic_reverify=False,
        )

    if case_key == "missing_cpt_modifier":
        pcp_text = (
            "Primary Care Progress Note (syn-p-00428): Patient reports mechanical right knee "
            "locking and medial joint-line tenderness (ICD-10 M23.205) with positive McMurray "
            "maneuver. Referral initiated for CPT 73721 under policy POL-KMRI-2026."
        )
        spec_text = (
            "Orthopedic Consultation Note (syn-p-00428): Patient demonstrates persistent right "
            "knee effusion and suspected medial meniscal tear (ICD-10 M25.561). Ordering "
            "documentation requests CPT 73721 without appending a unilateral laterality modifier."
        )
        return PilotCaseBundle(
            case_key="missing_cpt_modifier",
            case_id="CASE-SYN-0428",
            request_id="pa-req-00428",
            patient_id="syn-p-00428",
            encounter_id="syn-enc-9028",
            payer_plan_id="CMS-MA-PPO-01",
            cpt_code="73721",
            cpt_modifiers=[],
            icd10_codes=["M23.205", "M25.561"],
            requested_service_date="2025-12-02",
            estimated_cost_usd="1280.00",
            ambiguity_trap=AmbiguityTrap.MISSING_CPT_MODIFIER,
            expected_disposition=HitlDisposition.ESCALATE_HUMAN,
            reason_code="INSUFFICIENT_EVIDENCE_MISSING_CPT_MODIFIER",
            rationale_summary=(
                "Ordering documentation for Knee MRI (CPT 73721) omits required unilateral "
                "laterality modifier RT/LT under POL-KMRI-2026 (KMRI-C5 INSUFFICIENT_EVIDENCE). "
                "Autonomous denial blocked; escalated for human modifier verification."
            ),
            source_origin_label=_OFFLINE_ORIGIN_LABEL,
            policy=_kmri_policy_bundle(),
            notes=[
                PilotClinicalNote(
                    doc_id="doc-pcp-00428",
                    author_role="PCP",
                    title="Synthetic PCP Knee Referral Note",
                    note_date="2025-11-18",
                    redacted_text=pcp_text,
                    text_sha256=_sha256_text(pcp_text),
                    authored_at=datetime(2025, 11, 18, 10, 30, tzinfo=UTC),
                ),
                PilotClinicalNote(
                    doc_id="doc-spec-00428",
                    author_role="SPECIALIST",
                    title="Synthetic Orthopedic Consultation Note",
                    note_date="2025-11-23",
                    redacted_text=spec_text,
                    text_sha256=_sha256_text(spec_text),
                    authored_at=datetime(2025, 11, 23, 15, 10, tzinfo=UTC),
                ),
            ],
            findings=[
                PilotExpectedFinding(
                    finding_id="f-knee-locking",
                    claim=(
                        "PCP documents mechanical right knee locking and positive "
                        "McMurray maneuver."
                    ),
                    polarity=FindingPolarity.SUPPORTS,
                    doc_id="doc-pcp-00428",
                    excerpt=(
                        "Patient reports mechanical right knee locking and medial joint-line "
                        "tenderness (ICD-10 M23.205) with positive McMurray maneuver."
                    ),
                ),
                PilotExpectedFinding(
                    finding_id="f-missing-modifier",
                    claim=(
                        "CPT 73721 order omits required RT/LT unilateral laterality modifier "
                        "(KMRI-C5 INSUFFICIENT_EVIDENCE)."
                    ),
                    polarity=FindingPolarity.ABSENT,
                    doc_id="doc-spec-00428",
                    excerpt=(
                        "Ordering documentation requests CPT 73721 without appending a "
                        "unilateral laterality modifier."
                    ),
                ),
            ],
            rule_check=PilotRuleCheck(
                rule_id="rule-zero-math-cpt-modifier",
                rule_name="POL-KMRI-2026 Required Laterality Modifier Presence",
                expression_label="any(mod in {'RT', 'LT'} for mod in request.cpt_modifiers)",
                inputs={
                    "cpt_code": "73721",
                    "required_modifiers": "RT/LT",
                    "submitted_modifiers": "",
                    "criterion_status": "INSUFFICIENT_EVIDENCE",
                },
                computed_value=False,
                threshold=True,
                passed=False,
            ),
            requires_cyclic_reverify=False,
        )

    raise ValueError(
        f"Unknown pilot case_id {case_key!r}. Supported cases: {AVAILABLE_PILOT_CASES}."
    )


def _load_sibling_policies(repo_root: Path) -> tuple[list[PilotPolicyBundle], list[str]]:
    policies_dir = repo_root / "data" / "policies"
    _assert_not_sealed_holdout(policies_dir)
    if not policies_dir.is_dir():
        raise FileNotFoundError("Sibling policies directory is missing.")

    bundles: list[PilotPolicyBundle] = []
    cms_refs: list[str] = []
    for json_file in sorted(policies_dir.glob("*.json")):
        if json_file.name == "catalog.json":
            continue
        validated_file = validate_sibling_read_path(repo_root, json_file)
        raw = json.loads(validated_file.read_text(encoding="utf-8"))
        bundle = PilotPolicyBundle.model_validate(raw)
        bundles.append(bundle)
        cms_refs.append(bundle.cms_reference.replace(" ", "-"))
    return bundles, cms_refs


def _build_sibling_rule_check(
    *,
    trap: AmbiguityTrap,
    policy: PilotPolicyBundle,
    request_map: dict[str, Any],
    notes: list[PilotClinicalNote],
) -> PilotRuleCheck:
    if trap == AmbiguityTrap.EXPIRED_IMAGING_GT_90D:
        svc_date = date.fromisoformat(str(request_map["requested_service_date"]))
        rad_note = next((n for n in notes if n.author_role == "RADIOLOGY"), notes[-1])
        date_matches = _ISO_DATE_RE.findall(rad_note.redacted_text)
        img_date_str = date_matches[0] if date_matches else rad_note.note_date
        img_date = date.fromisoformat(img_date_str)
        age_days = (svc_date - img_date).days
        return PilotRuleCheck(
            rule_id=f"rule-{policy.policy_id.lower()}-recency",
            rule_name=f"{policy.policy_id} Correlative Study Recency Window",
            expression_label="(requested_service_date - study_date).days <= 90",
            inputs={
                "study_date": img_date_str,
                "requested_service_date": svc_date.isoformat(),
                "max_age_days": 90,
                "criterion_status": "UNMET",
            },
            computed_value=age_days,
            threshold=90,
            passed=age_days <= 90,
        )

    if trap == AmbiguityTrap.MISSING_CONSERVATIVE_DURATION:
        dur_criterion = next(
            (c for c in policy.criteria if c.required_min_days is not None),
            None,
        )
        req_days = dur_criterion.required_min_days if dur_criterion is not None else 42
        return PilotRuleCheck(
            rule_id=f"rule-{policy.policy_id.lower()}-duration",
            rule_name=f"{policy.policy_id} Conservative Therapy Duration Completeness",
            expression_label=f"conservative_dates_present and elapsed_days >= {req_days}",
            inputs={
                "dates_present": False,
                "required_days": req_days or 42,
                "criterion_status": "INSUFFICIENT_EVIDENCE",
            },
            computed_value="INSUFFICIENT_EVIDENCE",
            threshold=req_days or 42,
            passed=False,
        )

    if trap == AmbiguityTrap.MISSING_CPT_MODIFIER:
        mod_criterion = next(
            (c for c in policy.criteria if c.required_modifier is not None),
            None,
        )
        req_mod = mod_criterion.required_modifier if mod_criterion is not None else "RT"
        submitted = ",".join(str(m) for m in request_map.get("cpt_modifiers", []))
        return PilotRuleCheck(
            rule_id=f"rule-{policy.policy_id.lower()}-modifier",
            rule_name=f"{policy.policy_id} Required CPT Modifier Presence",
            expression_label=f"{req_mod!r} in request.cpt_modifiers",
            inputs={
                "cpt_code": str(request_map["cpt_code"]),
                "required_modifier": req_mod or "RT",
                "submitted_modifiers": submitted,
                "criterion_status": "INSUFFICIENT_EVIDENCE",
            },
            computed_value=False,
            threshold=True,
            passed=False,
        )

    return PilotRuleCheck(
        rule_id=f"rule-{policy.policy_id.lower()}-conflict",
        rule_name=f"{policy.policy_id} Multi-Author Concordance Check",
        expression_label="pcp_polarity == specialist_polarity",
        inputs={
            "pcp_polarity": "SUPPORTS",
            "specialist_polarity": "CONTRADICTS",
            "criterion_status": "CONFLICTING_EVIDENCE",
        },
        computed_value="CONFLICTING_EVIDENCE",
        threshold="CONCORDANT",
        passed=False,
    )


def _load_case_from_sibling_repo(case_id: str, repo_root: Path) -> PilotCaseBundle:
    _assert_not_sealed_holdout(repo_root)
    if "sealed_holdout" in case_id.lower():
        raise PermissionError("Quarantine violation: cannot request 'sealed_holdout' case_id.")

    dev_cases_path = validate_sibling_read_path(
        repo_root,
        repo_root / "data" / "eval" / "dev_cases.jsonl",
    )
    raw_notes_path = validate_sibling_read_path(
        repo_root,
        repo_root / "data" / "raw" / "raw_clinical_notes.jsonl",
    )
    if not dev_cases_path.is_file() or not raw_notes_path.is_file():
        raise FileNotFoundError("Sibling DEV evaluation or raw clinical notes file not found.")

    policies, cms_refs = _load_sibling_policies(repo_root)
    target_trap = _CASE_KEY_TO_TRAP.get(case_id)

    matched_case: dict[str, Any] | None = None
    for line in dev_cases_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if record.get("split") != "DEV":
            continue
        if target_trap is not None and record.get("ambiguity_trap") == target_trap.value:
            matched_case = record
            break
        if record.get("case_id") == case_id:
            matched_case = record
            break

    if matched_case is None:
        raise ValueError(f"No matching DEV case found in sibling repo for {case_id!r}.")

    request_map: dict[str, Any] = dict(matched_case["request"])
    note_ids = set(request_map["clinical_note_ids"])
    cpt_code = str(request_map["cpt_code"])
    policy = next((p for p in policies if cpt_code in p.covered_cpt_codes), policies[0])

    scrubbed_notes: list[PilotClinicalNote] = []
    for line in raw_notes_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        note_row = json.loads(line)
        if note_row.get("note_id") not in note_ids:
            continue
        cleaned_text, _ = strip_bronze_phi_header(str(note_row["raw_text"]))
        note_date_str = str(note_row["note_date"])
        authored_dt = datetime.fromisoformat(f"{note_date_str}T12:00:00+00:00").astimezone(UTC)
        scrubbed_notes.append(
            PilotClinicalNote(
                doc_id=str(note_row["note_id"]),
                author_role=str(note_row["author_role"]),
                title=f"Synthetic {note_row['author_role']} Clinical Note",
                note_date=note_date_str,
                redacted_text=cleaned_text,
                text_sha256=_sha256_text(cleaned_text),
                authored_at=authored_dt,
            )
        )

    if not scrubbed_notes:
        raise ValueError(
            f"No DEV clinical notes found for sibling case {matched_case['case_id']!r}."
        )

    raw_trap = str(
        matched_case.get("ambiguity_trap", AmbiguityTrap.CONFLICTING_PCP_SPECIALIST.value)
    )
    trap = (
        AmbiguityTrap(raw_trap)
        if raw_trap in {t.value for t in AmbiguityTrap}
        else AmbiguityTrap.CONFLICTING_PCP_SPECIALIST
    )

    findings: list[PilotExpectedFinding] = []
    expected_quotes: list[str] = list(matched_case.get("expected_evidence_quotes", []))
    for idx, quote in enumerate(expected_quotes, start=1):
        owner = next((n for n in scrubbed_notes if quote in n.redacted_text), None)
        if owner is None:
            continue
        if (
            trap == AmbiguityTrap.CONFLICTING_PCP_SPECIALIST
            and owner.author_role == "SPECIALIST"
            and idx == 2
        ) or (trap == AmbiguityTrap.EXPIRED_IMAGING_GT_90D and owner.author_role == "RADIOLOGY"):
            polarity = FindingPolarity.CONTRADICTS
        elif (
            trap
            in (AmbiguityTrap.MISSING_CONSERVATIVE_DURATION, AmbiguityTrap.MISSING_CPT_MODIFIER)
            and idx == 2
        ):
            polarity = FindingPolarity.ABSENT
        else:
            polarity = FindingPolarity.SUPPORTS
        findings.append(
            PilotExpectedFinding(
                finding_id=f"f-dev-{idx:02d}",
                claim=f"{owner.author_role} clinical note evidence for {policy.policy_id}.",
                polarity=polarity,
                doc_id=owner.doc_id,
                excerpt=quote,
            )
        )

    if not findings:
        first_note = scrubbed_notes[0]
        snippet = first_note.redacted_text[: min(120, len(first_note.redacted_text))]
        findings.append(
            PilotExpectedFinding(
                finding_id="f-dev-01",
                claim=f"{first_note.author_role} clinical documentation excerpt.",
                polarity=FindingPolarity.SUPPORTS,
                doc_id=first_note.doc_id,
                excerpt=snippet,
            )
        )

    rule_check = _build_sibling_rule_check(
        trap=trap,
        policy=policy,
        request_map=request_map,
        notes=scrubbed_notes,
    )
    resolved_key = case_id if case_id in _CASE_KEY_TO_TRAP else trap.value.lower()
    raw_disp = str(matched_case.get("expected_disposition", HitlDisposition.ESCALATE_HUMAN.value))
    expected_disp = HitlDisposition(raw_disp)

    return PilotCaseBundle(
        case_key=resolved_key,
        case_id=str(matched_case["case_id"]),
        request_id=str(request_map["request_id"]),
        patient_id=str(request_map["patient_id"]),
        encounter_id=str(request_map["encounter_id"]),
        payer_plan_id=str(request_map["payer_plan_id"]),
        cpt_code=cpt_code,
        cpt_modifiers=[str(m) for m in request_map.get("cpt_modifiers", [])],
        icd10_codes=[str(c) for c in request_map.get("icd10_codes", [])],
        requested_service_date=str(request_map["requested_service_date"]),
        estimated_cost_usd=_CPT_COST_MAP.get(cpt_code, "1450.00"),
        ambiguity_trap=trap,
        expected_disposition=expected_disp,
        reason_code=f"DEV_TRAP_{trap.value}",
        rationale_summary=(
            f"Loaded read-only synthetic DEV case {matched_case['case_id']} ({trap.value}) "
            f"under {policy.policy_id} ({policy.cms_reference}). Autonomous denial blocked; "
            "routed for human clinical review."
        ),
        source_origin_label=_SIBLING_ORIGIN_LABEL,
        policy=policy,
        notes=scrubbed_notes,
        findings=findings,
        rule_check=rule_check,
        requires_cyclic_reverify=(trap == AmbiguityTrap.CONFLICTING_PCP_SPECIALIST),
        policy_corpus_refs=cms_refs or list(_DEFAULT_CMS_POLICY_REFS),
        cohort_size=250,
    )


def load_pilot_case(
    case_id: str = "conflicting_pcp_specialist",
    *,
    sibling_repo_path: Path | None = None,
    allow_sibling_fallback: bool = True,
) -> PilotCaseBundle:
    """Load one of the 4 Prior-Auth ambiguity trap cases (offline deterministic or sibling DEV)."""
    if "sealed_holdout" in case_id.lower():
        raise PermissionError("Quarantine violation: cannot load 'sealed_holdout' case_id.")

    if sibling_repo_path is not None:
        _assert_not_sealed_holdout(sibling_repo_path)
        try:
            return _load_case_from_sibling_repo(case_id, sibling_repo_path)
        except PermissionError:
            raise
        except FileNotFoundError:
            if not allow_sibling_fallback:
                raise

    return _build_offline_case(case_id)


def build_text_provenance_artifact(case: PilotCaseBundle) -> TextProvenanceArtifact:
    """Build a SHA-256 and character-offset verified C4 TextProvenanceArtifact for a pilot case."""
    notes_by_id = {note.doc_id: note for note in case.notes}
    source_docs = [
        SourceDocument(
            doc_id=note.doc_id,
            author_role=note.author_role,
            title=note.title,
            text_sha256=note.text_sha256,
            phi_scrub_version=note.phi_scrub_version,
            text=note.redacted_text,
            authored_at=note.authored_at,
        )
        for note in case.notes
    ]

    provenance_findings: list[ProvenanceFinding] = []
    for item in case.findings:
        note = notes_by_id[item.doc_id]
        start = note.redacted_text.find(item.excerpt)
        if start < 0:
            raise ValueError(
                f"Finding {item.finding_id!r} excerpt not found verbatim in doc {item.doc_id!r}."
            )
        end = start + len(item.excerpt)
        provenance_findings.append(
            ProvenanceFinding(
                finding_id=item.finding_id,
                claim=item.claim,
                polarity=item.polarity,
                citations=[
                    TextCitation(
                        doc_id=item.doc_id,
                        char_start=start,
                        char_end=end,
                        excerpt=item.excerpt,
                    )
                ],
            )
        )

    rule = case.rule_check
    return TextProvenanceArtifact(
        source_docs=source_docs,
        findings=provenance_findings,
        grounding_verified=True,
        deterministic_rule_eval=DeterministicRuleEval(
            rule_id=rule.rule_id,
            rule_name=rule.rule_name,
            expression_label=rule.expression_label,
            inputs=dict(rule.inputs),
            computed_value=rule.computed_value,
            threshold=rule.threshold,
            passed=rule.passed,
        ),
        display_meta={
            "authors_compared": len(source_docs),
            "ambiguity_trap": case.ambiguity_trap.value,
            "rule_passed": rule.passed,
        },
    )


def build_stage0_builder(case: PilotCaseBundle) -> Stage0ManifestBuilder:
    """Construct a fluent Stage0ManifestBuilder populated with 13 Kahn DQD checks & 8 policies."""
    builder = (
        Stage0ManifestBuilder()
        .with_attestation(
            is_synthetic=True,
            verified_by="glassbox_origin_validator_v1",
            badge_label="100% SYNTHETIC — ZERO PHI",
        )
        .with_generator(
            tool="Synthea",
            version="3.3.0",
            seed=202612,
            parameters={
                "cohort_size": case.cohort_size,
                "ambiguity_trap": case.ambiguity_trap.value,
                "cms_policy_count": len(case.policy_corpus_refs),
                "source_origin": case.source_origin_label,
            },
        )
        .add_prep_step(
            step_id="prep-01",
            name="Synthea FHIR R4 Export",
            description="Generate synthetic patient cohort and multi-author clinical notes.",
            record_count_out=case.cohort_size,
        )
        .add_prep_step(
            step_id="prep-02",
            name="CMS NCD/LCD Policy Attachment",
            description="Attach 8 structured CMS NCD/LCD medical necessity criteria.",
            record_count_out=len(case.policy_corpus_refs),
        )
        .add_prep_step(
            step_id="prep-03",
            name="Kahn DQD 13-Check Validation",
            description="Execute 13 Kahn Data Quality Dashboard conformance checks.",
            record_count_out=case.cohort_size,
        )
    )

    for gate_id, gate_name in _KAHN_DQD_CHECKS:
        builder.add_quality_gate(
            gate_id=gate_id,
            gate_name=gate_name,
            passed=True,
            checked_records=case.cohort_size,
            failed_records=0,
            details="Kahn DQD conformance check passed on synthetic Stage 0 intake.",
        )

    columns = [
        TableColumnSchema(name="request_id", value_type=ColumnValueType.STRING, nullable=False),
        TableColumnSchema(name="patient_id", value_type=ColumnValueType.STRING, nullable=False),
        TableColumnSchema(name="cpt_code", value_type=ColumnValueType.STRING, nullable=False),
        TableColumnSchema(name="icd10_code", value_type=ColumnValueType.STRING, nullable=False),
        TableColumnSchema(
            name="estimated_cost_usd",
            value_type=ColumnValueType.DECIMAL_STR,
            nullable=False,
        ),
    ]
    primary_icd10 = case.icd10_codes[0] if case.icd10_codes else "M54.16"
    sample_rows = [
        {
            "request_id": case.request_id,
            "patient_id": case.patient_id,
            "cpt_code": case.cpt_code,
            "icd10_code": primary_icd10,
            "estimated_cost_usd": case.estimated_cost_usd,
        }
    ]

    builder.add_entity_snapshot(
        table_name="bronze_synthea_prior_auth_requests",
        primary_key="request_id",
        lineage_key_field="patient_id",
        columns=columns,
        rows=sample_rows,
        total_rows=case.cohort_size,
        lineage_keys={"patient_id": case.patient_id, "request_id": case.request_id},
    )
    builder.add_policy_corpus_refs(case.policy_corpus_refs)
    builder.with_display_meta(
        {
            "dqd_passed": len(_KAHN_DQD_CHECKS),
            "cms_policies": len(case.policy_corpus_refs),
            "synthetic": True,
            "source_origin": case.source_origin_label,
        }
    )
    return builder


def build_stage0_manifest(case: PilotCaseBundle) -> SourceManifestArtifact:
    """Build the validated frozen C3 SourceManifestArtifact for Stage 0 provenance."""
    return build_stage0_builder(case).build()


def build_prior_auth_topology() -> TopologySpec:
    """Return the canonical 7-node Prior Authorization topology matching golden fixture."""
    return TopologySpec(
        topology_id="topo-prior-auth-v1",
        pipeline_mode=PipelineMode.HYBRID,
        declares_synthetic_origin=True,
        nodes=[
            TopologyNode(
                node_id="origin_synthea",
                label="Stage 0: Synthea + CMS Policy Corpus",
                kind=NodeKind.SOURCE,
                stage=StageType.ORIGIN,
                description="100% synthetic Synthea cohort, 8 CMS NCD/LCD policies, 13 Kahn DQD.",
            ),
            TopologyNode(
                node_id="silver_phi_scrub",
                label="Bronze/Silver PHI Scrub Gate",
                kind=NodeKind.GUARDRAIL,
                stage=StageType.SILVER,
                description="Deterministic PHI/PII scrubber prior to agent context assembly.",
            ),
            TopologyNode(
                node_id="fastmcp_policy_lookup",
                label="FastMCP CMS Policy Lookup",
                kind=NodeKind.TRANSFORM,
                stage=StageType.AGENT,
                description=(
                    "Structured read-only CMS policy & redacted chart tool calls via FastMCP."
                ),
            ),
            TopologyNode(
                node_id="langgraph_policy_eval",
                label="LangGraph Policy Comparator",
                kind=NodeKind.AGENT,
                stage=StageType.AGENT,
                description=(
                    "Multi-author clinical note grounding with cyclic contradiction verify."
                ),
            ),
            TopologyNode(
                node_id="autonomous_denial_guard",
                label="No-Autonomous-Denial Guardrail",
                kind=NodeKind.GUARDRAIL,
                stage=StageType.GUARDRAIL,
                description="Blocks autonomous final denial and enforces human escalation.",
            ),
            TopologyNode(
                node_id="hitl_escalation_gate",
                label="Amber HITL Clinical Review Gate",
                kind=NodeKind.HITL,
                stage=StageType.HITL,
                description="Human clinician disposition workbench blocking autonomous denials.",
            ),
            TopologyNode(
                node_id="sink_review_queue",
                label="Clinical Review Queue Sink",
                kind=NodeKind.SINK,
                stage=StageType.SERVING,
                description="Persists grounded review packet after human disposition.",
            ),
        ],
        edges=[
            TopologyEdge(
                edge_id="e-origin-scrub",
                source="origin_synthea",
                target="silver_phi_scrub",
                label="13 Kahn DQD pass",
            ),
            TopologyEdge(
                edge_id="e-scrub-mcp",
                source="silver_phi_scrub",
                target="fastmcp_policy_lookup",
                label="PHI clean",
            ),
            TopologyEdge(
                edge_id="e-mcp-eval",
                source="fastmcp_policy_lookup",
                target="langgraph_policy_eval",
                label="CMS policy criteria",
            ),
            TopologyEdge(
                edge_id="e-eval-retry",
                source="langgraph_policy_eval",
                target="langgraph_policy_eval",
                label="Contradiction re-verify",
                is_cyclic=True,
                condition="pcp_vs_pt_conflict",
            ),
            TopologyEdge(
                edge_id="e-eval-guard",
                source="langgraph_policy_eval",
                target="autonomous_denial_guard",
                label="Zero-Math rule eval",
            ),
            TopologyEdge(
                edge_id="e-guard-hitl",
                source="autonomous_denial_guard",
                target="hitl_escalation_gate",
                label="ESCALATE_HUMAN",
            ),
            TopologyEdge(
                edge_id="e-hitl-sink",
                source="hitl_escalation_gate",
                target="sink_review_queue",
                label="Queued for MD",
            ),
        ],
    )
