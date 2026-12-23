"""Deterministic pure-Python generator for glassbox-flow M0 golden .gbx.ndjson fixtures.

Emits pure AG-UI 1.0 wire events (one JSON object per line) with C1 GlassboxMetadata
attached natively at BaseEvent.metadata["glassbox"], covering all 8 C3-C7 artifact types
across two <= 2 MB, 100% synthetic trace bundles:
- fixtures/prior_auth_golden.gbx.ndjson
- fixtures/lakehouse_golden.gbx.ndjson
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import jsonpatch
from ag_ui.core import (
    BaseEvent,
    CustomEvent,
    EventType,
    RunFinishedEvent,
    RunStartedEvent,
    StateDeltaEvent,
    StepFinishedEvent,
    StepStartedEvent,
    ToolCallArgsEvent,
    ToolCallEndEvent,
    ToolCallResultEvent,
    ToolCallStartEvent,
)

from src.contracts import (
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
    DiffHighlight,
    EdgeTraversedPayload,
    EngineTelemetry,
    ExecutionStatus,
    ExecutionSummary,
    FindingPolarity,
    GlassboxEventName,
    GlassboxMetadata,
    GuardrailEvaluatedPayload,
    GuardrailOutcome,
    HitlAction,
    HitlDecisionArtifact,
    HitlDisposition,
    IntakeQualityGate,
    JsonPatchOperation,
    JsonStateArtifact,
    KpiTone,
    LensHint,
    MetricCompareArtifact,
    MetricPoint,
    MetricValueType,
    NodeKind,
    OperatorHighlight,
    OriginManifestPayload,
    ParityChecksum,
    PipelineMode,
    PrepEnrichmentStep,
    ProvenanceFinding,
    RawEntitySnapshot,
    Rfc6902Op,
    RichVisualArtifact,
    RuleCategory,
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
    TopologyDeclaredPayload,
    TopologyEdge,
    TopologyNode,
    TopologySpec,
    VisualRenderer,
    ZeroPhiAttestation,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES_DIR = REPO_ROOT / "fixtures"
PRIOR_AUTH_FIXTURE = FIXTURES_DIR / "prior_auth_golden.gbx.ndjson"
LAKEHOUSE_FIXTURE = FIXTURES_DIR / "lakehouse_golden.gbx.ndjson"

_BASE_TS = datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _epoch_ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def _dump_agui_line(event: BaseEvent) -> str:
    """Serialize via AG-UI BaseEvent.model_dump_json(by_alias=True) matching EventEncoder."""
    return event.model_dump_json(by_alias=True)


def _make_citation(doc_id: str, text: str, excerpt: str) -> TextCitation:
    start = text.index(excerpt)
    end = start + len(excerpt)
    return TextCitation(doc_id=doc_id, char_start=start, char_end=end, excerpt=excerpt)


def build_prior_auth_events() -> list[BaseEvent]:
    """Build synthetic Prior Auth trace for syn-p-00412 (C1-C5, C7 json_state)."""
    step_idx = 0

    def next_ts() -> datetime:
        nonlocal step_idx
        dt = _BASE_TS + timedelta(seconds=step_idx * 3)
        step_idx += 1
        return dt

    access_ctx = AccessContext(
        auth_mode=AuthMode.LOCAL_SYNTHETIC,
        principal_label="clinical_reviewer_demo",
        allowed_scopes=["prior_auth:read", "cms_policy:read", "hitl:queue"],
        masked_columns=["synthetic_ssn", "exact_birth_date"],
        has_token_present=True,
        fail_closed_enforced=True,
    )
    lineage = {
        "patient_id": "syn-p-00412",
        "encounter_id": "syn-enc-9001",
        "request_id": "pa-req-00412",
    }

    def meta(
        node_id: str,
        stage: StageType,
        *,
        iteration: int = 1,
        lens: LensHint = LensHint.BOTH,
        op: str | None = None,
        tokens: TokenUsage | None = None,
        latency_ms: float | None = None,
        emitted_at: datetime,
    ) -> dict[str, Any]:
        md = GlassboxMetadata(
            repo_id="databricks-hls-prior-auth-agent",
            node_id=node_id,
            stage=stage,
            iteration=iteration,
            emitted_at=emitted_at,
            lineage_keys=lineage,
            lens_hint=lens,
            access_context=access_ctx,
            telemetry=TelemetryPointers(
                otel_trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
                otel_span_id=f"00f067aa0ba9{step_idx:04x}",
                mlflow_trace_id="tr-pa-syn-00412",
                gen_ai_operation=op,
                token_usage=tokens,
                latency_ms=latency_ms,
                deep_links=DeepLinks(
                    mlflow_url="http://127.0.0.1:5050/#/experiments/1/traces/tr-pa-syn-00412",
                    phoenix_url="http://127.0.0.1:6007/projects/glassbox/traces/4bf92f3577b34da6a3ce929d0e0e4736",
                ),
            ),
            display_meta={"case_id": "pa-req-00412", "cpt_code": "72148"},
        )
        return {"glassbox": md.model_dump(mode="json", by_alias=True)}

    events: list[BaseEvent] = []

    # 1. RUN_STARTED
    t = next_ts()
    events.append(
        RunStartedEvent(
            type=EventType.RUN_STARTED,
            thread_id="thread-pa-00412",
            run_id="run-pa-00412-01",
            timestamp=_epoch_ms(t),
            metadata=meta("origin_synthea", StageType.ORIGIN, emitted_at=t),
        )
    )

    # 2. Topology Declared
    topology = TopologySpec(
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
                description="Structured CMS LCD L33721 tool call via FastMCP.",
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
                description="Human clinician disposition workbench for syn-p-00412.",
            ),
            TopologyNode(
                node_id="sink_review_queue",
                label="Clinical Review Queue Sink",
                kind=NodeKind.SINK,
                stage=StageType.SERVING,
                description="Persists grounded review packet for clinician sign-off.",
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
                label="CMS-LCD-L33721",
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
                label="Zero-Math 21d < 42d",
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
    t = next_ts()
    topo_payload = TopologyDeclaredPayload(topology=topology)
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.TOPOLOGY_DECLARED.value,
            value=topo_payload.model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("origin_synthea", StageType.ORIGIN, emitted_at=t),
        )
    )

    # 3. Stage 0 SourceManifestArtifact (13 Kahn DQD gates + 8 CMS NCD/LCD policies)
    dqd_names = [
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
    ]
    cms_policies = [
        "CMS-LCD-L33721",
        "CMS-LCD-L34220",
        "CMS-LCD-L35008",
        "CMS-NCD-220.2",
        "CMS-NCD-150.3",
        "CMS-LCD-L36954",
        "CMS-LCD-L38219",
        "CMS-NCD-220.6",
    ]
    pa_manifest = SourceManifestArtifact(
        zero_phi_attestation=ZeroPhiAttestation(
            is_synthetic=True,
            verified_by="glassbox_origin_validator_v1",
            badge_label="100% SYNTHETIC — ZERO PHI",
        ),
        base_generator=BaseGeneratorSpec(
            tool="Synthea",
            version="3.3.0",
            seed=202612,
            parameters={
                "cohort_size": 500,
                "clinical_module": "lumbar_radiculopathy",
                "cms_policy_count": 8,
            },
        ),
        prep_enrichment_chain=[
            PrepEnrichmentStep(
                step_id="prep-01",
                name="Synthea FHIR R4 Export",
                description="Generate synthetic patient cohort and multi-author clinical notes.",
                record_count_out=500,
            ),
            PrepEnrichmentStep(
                step_id="prep-02",
                name="CMS NCD/LCD Policy Attachment",
                description="Attach 8 structured CMS NCD/LCD medical necessity criteria.",
                record_count_out=8,
            ),
            PrepEnrichmentStep(
                step_id="prep-03",
                name="Kahn DQD 13-Check Validation",
                description="Execute 13 Kahn Data Quality Dashboard conformance checks.",
                record_count_out=500,
            ),
        ],
        intake_quality_gates=[
            IntakeQualityGate(
                gate_id=gid,
                gate_name=gname,
                passed=True,
                checked_records=500,
                failed_records=0,
                details="Kahn DQD conformance check passed on synthetic Stage 0 intake.",
            )
            for gid, gname in dqd_names
        ],
        raw_entity_snapshots=[
            RawEntitySnapshot(
                table_name="bronze_synthea_prior_auth_requests",
                primary_key="request_id",
                lineage_key_field="patient_id",
                total_rows=500,
                columns=[
                    TableColumnSchema(name="request_id", value_type=ColumnValueType.STRING),
                    TableColumnSchema(name="patient_id", value_type=ColumnValueType.STRING),
                    TableColumnSchema(name="cpt_code", value_type=ColumnValueType.STRING),
                    TableColumnSchema(name="icd10_code", value_type=ColumnValueType.STRING),
                    TableColumnSchema(
                        name="estimated_cost_usd", value_type=ColumnValueType.DECIMAL_STR
                    ),
                ],
                sample_rows=[
                    {
                        "request_id": "pa-req-00412",
                        "patient_id": "syn-p-00412",
                        "cpt_code": "72148",
                        "icd10_code": "M54.16",
                        "estimated_cost_usd": "1450.00",
                    }
                ],
            )
        ],
        policy_corpus_refs=cms_policies,
        display_meta={"dqd_passed": 13, "cms_policies": 8, "synthetic": True},
    )
    t = next_ts()
    origin_evt = OriginManifestPayload(artifact_id="art-pa-origin-001", manifest=pa_manifest)
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.ORIGIN_MANIFEST.value,
            value=origin_evt.model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("origin_synthea", StageType.ORIGIN, emitted_at=t),
        )
    )

    t = next_ts()
    origin_art_evt = ArtifactEmittedPayload(
        artifact_id="art-pa-origin-001",
        role=ArtifactRole.INPUT,
        artifact_type=ArtifactType.SOURCE_MANIFEST,
        business_caption=(
            "Verified 100% synthetic Synthea intake with 8 CMS policies and 13/13 Kahn DQD passes."
        ),
        dev_notes="Stage 0 origin manifest anchored to syn-p-00412; zero real PHI present.",
        display_meta={"dqd_checks": "13/13", "policies": 8},
        payload=pa_manifest,
    )
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.ARTIFACT_EMITTED.value,
            value=origin_art_evt.model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("origin_synthea", StageType.ORIGIN, emitted_at=t),
        )
    )

    # 4. Edge -> Bronze/Silver PHI Scrub Step + Guardrail
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.EDGE_TRAVERSED.value,
            value=EdgeTraversedPayload(
                edge_id="e-origin-scrub",
                source_node_id="origin_synthea",
                target_node_id="silver_phi_scrub",
                iteration=1,
                condition_label="13_kahn_dqd_passed",
                latency_ms=14.2,
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("silver_phi_scrub", StageType.SILVER, latency_ms=14.2, emitted_at=t),
        )
    )
    t = next_ts()
    events.append(
        StepStartedEvent(
            type=EventType.STEP_STARTED,
            step_name="silver_phi_scrub",
            timestamp=_epoch_ms(t),
            metadata=meta("silver_phi_scrub", StageType.SILVER, emitted_at=t),
        )
    )
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.GUARDRAIL_EVALUATED.value,
            value=GuardrailEvaluatedPayload(
                gate_id="gate-phi-scrub-01",
                gate_name="Bronze-to-Silver PHI Scrubber",
                verdict=GuardrailOutcome.PASS,
                rule_category=RuleCategory.PHI_SAFETY,
                business_message=(
                    "All synthetic clinical notes passed PHI redaction before model inference."
                ),
                technical_detail="phi-scrub-v2.1 verified 0 raw SSN/MRN/DOB leaks across 2 notes.",
                evidence_refs=["doc-pcp-00412", "doc-pt-00412"],
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("silver_phi_scrub", StageType.SILVER, latency_ms=8.5, emitted_at=t),
        )
    )
    t = next_ts()
    events.append(
        StepFinishedEvent(
            type=EventType.STEP_FINISHED,
            step_name="silver_phi_scrub",
            timestamp=_epoch_ms(t),
            metadata=meta("silver_phi_scrub", StageType.SILVER, emitted_at=t),
        )
    )

    # 5. FastMCP Policy Tool Call + C5 CodeGateArtifact (json_tool)
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.EDGE_TRAVERSED.value,
            value=EdgeTraversedPayload(
                edge_id="e-scrub-mcp",
                source_node_id="silver_phi_scrub",
                target_node_id="fastmcp_policy_lookup",
                iteration=1,
                condition_label="phi_clean",
                latency_ms=6.4,
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("fastmcp_policy_lookup", StageType.AGENT, latency_ms=6.4, emitted_at=t),
        )
    )
    tool_args_json = json.dumps(
        {
            "tool": "cms_policy_lookup",
            "policy_id": "CMS-LCD-L33721",
            "cpt_code": "72148",
            "icd10_code": "M54.16",
        },
        indent=2,
        sort_keys=True,
    )
    t = next_ts()
    events.append(
        ToolCallStartEvent(
            type=EventType.TOOL_CALL_START,
            tool_call_id="tc-mcp-001",
            tool_call_name="fastmcp.cms_policy_lookup",
            timestamp=_epoch_ms(t),
            metadata=meta(
                "fastmcp_policy_lookup",
                StageType.AGENT,
                op="execute_tool",
                emitted_at=t,
            ),
        )
    )
    t = next_ts()
    events.append(
        ToolCallArgsEvent(
            type=EventType.TOOL_CALL_ARGS,
            tool_call_id="tc-mcp-001",
            delta=tool_args_json,
            timestamp=_epoch_ms(t),
            metadata=meta(
                "fastmcp_policy_lookup", StageType.AGENT, op="execute_tool", emitted_at=t
            ),
        )
    )
    t = next_ts()
    events.append(
        ToolCallEndEvent(
            type=EventType.TOOL_CALL_END,
            tool_call_id="tc-mcp-001",
            timestamp=_epoch_ms(t),
            metadata=meta(
                "fastmcp_policy_lookup", StageType.AGENT, op="execute_tool", emitted_at=t
            ),
        )
    )
    t = next_ts()
    events.append(
        ToolCallResultEvent(
            type=EventType.TOOL_CALL_RESULT,
            message_id="msg-tool-res-001",
            tool_call_id="tc-mcp-001",
            role="tool",
            content=json.dumps(
                {
                    "policy_id": "CMS-LCD-L33721",
                    "required_conservative_therapy_days": 42,
                    "red_flag_bypass": True,
                }
            ),
            timestamp=_epoch_ms(t),
            metadata=meta(
                "fastmcp_policy_lookup",
                StageType.AGENT,
                op="execute_tool",
                latency_ms=31.0,
                emitted_at=t,
            ),
        )
    )

    mcp_code_gate = CodeGateArtifact(
        language=CodeLanguage.JSON_TOOL,
        code_text=tool_args_json,
        ast_checks=[
            AstCheckResult(
                check_id="mcp-ast-01",
                rule_name="fastmcp_read_only_schema",
                passed=True,
                severity=CheckSeverity.INFO,
                message="FastMCP tool payload conforms to read-only CMS policy lookup schema.",
            ),
            AstCheckResult(
                check_id="mcp-ast-02",
                rule_name="zero_phi_in_tool_args",
                passed=True,
                severity=CheckSeverity.INFO,
                message="Zero patient identifiers or PHI tokens transmitted to policy lookup tool.",
            ),
        ],
        operator_highlights=[
            OperatorHighlight(
                line_start=3,
                line_end=5,
                operator="cms_policy_lookup",
                note="Resolves CMS-LCD-L33721 42-day conservative therapy requirement.",
                severity=CheckSeverity.INFO,
            )
        ],
        execution_summary=ExecutionSummary(
            status=ExecutionStatus.PASSED,
            engine="FastMCP 2.x (read-only)",
            summary="Resolved CMS-LCD-L33721 criteria in 31.0 ms.",
            duration_ms=31.0,
            rows_affected=1,
        ),
    )
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.ARTIFACT_EMITTED.value,
            value=ArtifactEmittedPayload(
                artifact_id="art-pa-codegate-001",
                role=ArtifactRole.INTERMEDIATE,
                artifact_type=ArtifactType.CODE_GATE,
                business_caption=(
                    "Validated read-only FastMCP lookup for CMS-LCD-L33721 lumbar MRI criteria."
                ),
                dev_notes="FastMCP tool call schema-checked with zero PHI in tool arguments.",
                display_meta={"policy_id": "CMS-LCD-L33721", "read_only": True},
                payload=mcp_code_gate,
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("fastmcp_policy_lookup", StageType.AGENT, latency_ms=31.0, emitted_at=t),
        )
    )

    # 6. Cyclic LangGraph Policy Comparison (Iteration 1 -> Cyclic Retry Iteration 2)
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.EDGE_TRAVERSED.value,
            value=EdgeTraversedPayload(
                edge_id="e-mcp-eval",
                source_node_id="fastmcp_policy_lookup",
                target_node_id="langgraph_policy_eval",
                iteration=1,
                condition_label="policy_loaded",
                latency_ms=11.0,
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("langgraph_policy_eval", StageType.AGENT, iteration=1, emitted_at=t),
        )
    )
    t = next_ts()
    events.append(
        StepStartedEvent(
            type=EventType.STEP_STARTED,
            step_name="langgraph_policy_eval_iter_1",
            timestamp=_epoch_ms(t),
            metadata=meta(
                "langgraph_policy_eval",
                StageType.AGENT,
                iteration=1,
                op="chat",
                tokens=TokenUsage(prompt_tokens=820, completion_tokens=195, total_tokens=1015),
                latency_ms=412.5,
                emitted_at=t,
            ),
        )
    )
    # Cyclic edge traversal -> Iteration 2
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.EDGE_TRAVERSED.value,
            value=EdgeTraversedPayload(
                edge_id="e-eval-retry",
                source_node_id="langgraph_policy_eval",
                target_node_id="langgraph_policy_eval",
                iteration=2,
                condition_label="pcp_vs_pt_contradiction_reverify",
                latency_ms=265.0,
                display_meta={"cyclic_retry": True, "conflict": "therapy_duration"},
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("langgraph_policy_eval", StageType.AGENT, iteration=2, emitted_at=t),
        )
    )

    # C4 TextProvenanceArtifact with exact SHA-256 + character offsets + Zero-Math rule eval
    pcp_text = (
        "Synthetic PCP Referral Note (syn-p-00412): Patient reports persistent lumbar "
        "radiculopathy radiating to left calf. PCP summarizes patient completed 6 weeks of "
        "conservative physical therapy and requests Lumbar MRI without contrast (CPT 72148). "
        "No cauda equina symptoms."
    )
    pt_text = (
        "Synthetic Physical Therapy Progress Note (syn-p-00412): Initial PT evaluation occurred on "
        "2026-10-01 and most recent attended session was 2026-10-22 (21 elapsed calendar days, 4 "
        "sessions completed due to two missed appointments). No progressive motor deficit noted."
    )
    pcp_excerpt = "PCP summarizes patient completed 6 weeks of conservative physical therapy"
    pt_excerpt = (
        "Initial PT evaluation occurred on 2026-10-01 and most recent attended session "
        "was 2026-10-22 (21 elapsed calendar days"
    )
    redflag_excerpt = "No progressive motor deficit noted."

    text_prov = TextProvenanceArtifact(
        source_docs=[
            SourceDocument(
                doc_id="doc-pcp-00412",
                author_role="PCP",
                title="Synthetic PCP Referral Summary",
                text_sha256=_sha256_text(pcp_text),
                phi_scrub_version="phi-scrub-v2.1",
                text=pcp_text,
                authored_at=datetime(2026, 10, 23, 14, 15, 0, tzinfo=UTC),
            ),
            SourceDocument(
                doc_id="doc-pt-00412",
                author_role="Physical Therapist",
                title="Synthetic PT Progress Log",
                text_sha256=_sha256_text(pt_text),
                phi_scrub_version="phi-scrub-v2.1",
                text=pt_text,
                authored_at=datetime(2026, 10, 22, 16, 40, 0, tzinfo=UTC),
            ),
        ],
        findings=[
            ProvenanceFinding(
                finding_id="f-pcp-duration",
                claim=(
                    "PCP referral asserts 6 weeks of conservative physical therapy were completed."
                ),
                polarity=FindingPolarity.SUPPORTS,
                citations=[_make_citation("doc-pcp-00412", pcp_text, pcp_excerpt)],
            ),
            ProvenanceFinding(
                finding_id="f-pt-contradiction",
                claim=(
                    "PT attendance log documents only 21 elapsed days "
                    "(2026-10-01 to 2026-10-22), contradicting 6-week claim."
                ),
                polarity=FindingPolarity.CONTRADICTS,
                citations=[_make_citation("doc-pt-00412", pt_text, pt_excerpt)],
            ),
            ProvenanceFinding(
                finding_id="f-red-flag-absent",
                claim="No acute neurological red-flag bypass criteria present in clinical notes.",
                polarity=FindingPolarity.ABSENT,
                citations=[_make_citation("doc-pt-00412", pt_text, redflag_excerpt)],
            ),
        ],
        grounding_verified=True,
        deterministic_rule_eval=DeterministicRuleEval(
            rule_id="rule-zero-math-pt-days",
            rule_name="CMS-LCD-L33721 Conservative Therapy Elapsed Days",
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
        display_meta={"authors_compared": 2, "contradiction": True, "elapsed_days": 21},
    )
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.ARTIFACT_EMITTED.value,
            value=ArtifactEmittedPayload(
                artifact_id="art-pa-text-002",
                role=ArtifactRole.INTERMEDIATE,
                artifact_type=ArtifactType.TEXT_PROVENANCE,
                business_caption=(
                    "Detected PCP vs PT contradiction: PT log shows 21 elapsed days "
                    "vs 42-day CMS threshold."
                ),
                dev_notes=(
                    "All citations SHA-256 & char-offset grounded; "
                    "Zero-Math date delta evaluated deterministically."
                ),
                display_meta={"iteration": 2, "grounding_verified": True},
                payload=text_prov,
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta(
                "langgraph_policy_eval",
                StageType.AGENT,
                iteration=2,
                op="chat",
                tokens=TokenUsage(prompt_tokens=960, completion_tokens=240, total_tokens=1200),
                latency_ms=488.0,
                emitted_at=t,
            ),
        )
    )

    # C7 JsonStateArtifact + AG-UI STATE_DELTA (RFC 6902 LangGraph state mutation)
    before_lg_state: dict[str, Any] = {
        "iteration": 1,
        "conservative_therapy_met": None,
        "contradiction_detected": False,
        "candidate_disposition": "PENDING",
    }
    raw_rfc6902_patch: list[dict[str, Any]] = [
        {"op": "replace", "path": "/iteration", "value": 2},
        {"op": "replace", "path": "/conservative_therapy_met", "value": False},
        {"op": "replace", "path": "/contradiction_detected", "value": True},
        {"op": "replace", "path": "/candidate_disposition", "value": "ESCALATE_HUMAN"},
    ]
    # Verify patch cleanly applies via jsonpatch before emitting.
    after_lg_state = jsonpatch.JsonPatch(raw_rfc6902_patch).apply(before_lg_state, in_place=False)
    assert after_lg_state["candidate_disposition"] == "ESCALATE_HUMAN"

    t = next_ts()
    events.append(
        StateDeltaEvent.model_validate(
            {
                "type": EventType.STATE_DELTA.value,
                "delta": raw_rfc6902_patch,
                "timestamp": _epoch_ms(t),
                "metadata": meta(
                    "langgraph_policy_eval", StageType.AGENT, iteration=2, emitted_at=t
                ),
            }
        )
    )
    json_state_art = JsonStateArtifact(
        state_scope="langgraph.prior_auth_state",
        patch_rfc6902=[
            JsonPatchOperation(op=Rfc6902Op.REPLACE, path=p["path"], value=p["value"])
            for p in raw_rfc6902_patch
        ],
        changed_keys=[
            "iteration",
            "conservative_therapy_met",
            "contradiction_detected",
            "candidate_disposition",
        ],
        before_state=before_lg_state,
    )
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.ARTIFACT_EMITTED.value,
            value=ArtifactEmittedPayload(
                artifact_id="art-pa-state-003",
                role=ArtifactRole.INTERMEDIATE,
                artifact_type=ArtifactType.JSON_STATE,
                business_caption=(
                    "Updated workflow state after cyclic contradiction check: "
                    "routed to human review."
                ),
                dev_notes=(
                    "RFC 6902 delta verified against langgraph.prior_auth_state iteration 1 -> 2."
                ),
                display_meta={"patch_ops": 4, "iteration": 2},
                payload=json_state_art,
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("langgraph_policy_eval", StageType.AGENT, iteration=2, emitted_at=t),
        )
    )
    t = next_ts()
    events.append(
        StepFinishedEvent(
            type=EventType.STEP_FINISHED,
            step_name="langgraph_policy_eval_iter_2",
            timestamp=_epoch_ms(t),
            metadata=meta("langgraph_policy_eval", StageType.AGENT, iteration=2, emitted_at=t),
        )
    )

    # 7. No-Autonomous-Denial Guardrail -> Amber HITL Decision Artifact
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.EDGE_TRAVERSED.value,
            value=EdgeTraversedPayload(
                edge_id="e-eval-guard",
                source_node_id="langgraph_policy_eval",
                target_node_id="autonomous_denial_guard",
                iteration=2,
                condition_label="zero_math_21d_lt_42d",
                latency_ms=4.1,
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta(
                "autonomous_denial_guard", StageType.GUARDRAIL, iteration=2, emitted_at=t
            ),
        )
    )
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.GUARDRAIL_EVALUATED.value,
            value=GuardrailEvaluatedPayload(
                gate_id="gate-no-auto-deny-02",
                gate_name="No-Autonomous-Denial Clinical Safety Guardrail",
                verdict=GuardrailOutcome.ESCALATE,
                rule_category=RuleCategory.CLINICAL_POLICY,
                business_message=(
                    "Autonomous denial blocked; conflicting PCP/PT notes require "
                    "human clinical review."
                ),
                technical_detail=(
                    "Rule CMS-LCD-L33721 unmet (21d < 42d) with author conflict; "
                    "forced ESCALATE_HUMAN."
                ),
                evidence_refs=["art-pa-text-002", "rule-zero-math-pt-days"],
                display_meta={"autonomous_denial_blocked": True},
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta(
                "autonomous_denial_guard", StageType.GUARDRAIL, iteration=2, emitted_at=t
            ),
        )
    )
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.EDGE_TRAVERSED.value,
            value=EdgeTraversedPayload(
                edge_id="e-guard-hitl",
                source_node_id="autonomous_denial_guard",
                target_node_id="hitl_escalation_gate",
                iteration=2,
                condition_label="escalate_human",
                latency_ms=3.2,
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("hitl_escalation_gate", StageType.HITL, iteration=2, emitted_at=t),
        )
    )

    hitl_art = HitlDecisionArtifact(
        gate_title="Prior Authorization Clinical Review Gate — Lumbar MRI (CPT 72148)",
        subject_id="syn-p-00412",
        disposition=HitlDisposition.ESCALATE_HUMAN,
        autonomous_denial_blocked=True,
        reason_code="POLICY_CONFLICT_CONSERVATIVE_THERAPY_DURATION",
        rationale_summary=(
            "PCP referral states 6 weeks of PT completed, but PT attendance log confirms only "
            "21 elapsed calendar days (2026-10-01 to 2026-10-22) against CMS-LCD-L33721 42-day "
            "requirement. Autonomous denial blocked; routed for clinician review."
        ),
        evidence_refs=["art-pa-text-002", "doc-pcp-00412", "doc-pt-00412", "CMS-LCD-L33721"],
        available_actions=[
            HitlAction.APPROVE,
            HitlAction.REQUEST_MORE_INFO,
            HitlAction.ESCALATE_CLINICAL_DIRECTOR,
            HitlAction.HUMAN_DENY_WITH_RATIONALE,
        ],
        resolution=None,
        display_meta={"badge_color": "amber", "patient_id": "syn-p-00412"},
    )
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.ARTIFACT_EMITTED.value,
            value=ArtifactEmittedPayload(
                artifact_id="art-pa-hitl-004",
                role=ArtifactRole.OUTPUT,
                artifact_type=ArtifactType.HITL_DECISION,
                business_caption=(
                    "Amber HITL Gate: Escalated syn-p-00412 to clinician; "
                    "autonomous denial blocked."
                ),
                dev_notes="HitlDecisionArtifact awaits human clinician action (resolution=null).",
                display_meta={"disposition": "ESCALATE_HUMAN", "autonomous_denial_blocked": True},
                payload=hitl_art,
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta(
                "hitl_escalation_gate",
                StageType.HITL,
                iteration=2,
                lens=LensHint.BUSINESS,
                emitted_at=t,
            ),
        )
    )

    # 8. RUN_FINISHED
    t = next_ts()
    events.append(
        RunFinishedEvent(
            type=EventType.RUN_FINISHED,
            thread_id="thread-pa-00412",
            run_id="run-pa-00412-01",
            timestamp=_epoch_ms(t),
            result={"disposition": "ESCALATE_HUMAN", "autonomous_denial_blocked": True},
            metadata=meta("sink_review_queue", StageType.SERVING, iteration=2, emitted_at=t),
        )
    )
    return events


def build_lakehouse_events() -> list[BaseEvent]:
    """Build synthetic Lakehouse migration trace (C1-C3, C5 code_gate, C6, C7 metric+visual)."""
    step_idx = 0

    def next_ts() -> datetime:
        nonlocal step_idx
        dt = _BASE_TS + timedelta(minutes=10, seconds=step_idx * 4)
        step_idx += 1
        return dt

    access_ctx = AccessContext(
        auth_mode=AuthMode.OBO_RLS,
        principal_label="lakehouse_analyst_obo",
        allowed_scopes=["uc:catalog.omop_gold.read", "rls:region_northeast"],
        masked_columns=["beneficiary_hash", "small_cell_patient_count"],
        has_token_present=True,
        fail_closed_enforced=True,
    )
    lineage = {
        "migration_job": "omop_claims_rollup_v2",
        "partition_date": "2026-12-01",
        "cohort_seed": "zipf_202701",
    }

    def meta(
        node_id: str,
        stage: StageType,
        *,
        lens: LensHint = LensHint.BOTH,
        latency_ms: float | None = None,
        emitted_at: datetime,
    ) -> dict[str, Any]:
        md = GlassboxMetadata(
            repo_id="lakehouse-pyspark-migration-kit",
            node_id=node_id,
            stage=stage,
            iteration=1,
            emitted_at=emitted_at,
            lineage_keys=lineage,
            lens_hint=lens,
            access_context=access_ctx,
            telemetry=TelemetryPointers(
                otel_trace_id="9ac83e1042d14fa89b2c1045de7812aa",
                otel_span_id=f"11a089bb0cd1{step_idx:04x}",
                mlflow_trace_id="tr-lh-zipf-202701",
                gen_ai_operation=None,
                token_usage=None,
                latency_ms=latency_ms,
                deep_links=DeepLinks(
                    mlflow_url="http://127.0.0.1:5050/#/experiments/2/traces/tr-lh-zipf-202701",
                    phoenix_url="http://127.0.0.1:6007/projects/glassbox/traces/9ac83e1042d14fa89b2c1045de7812aa",
                ),
            ),
            display_meta={"seed": 202701, "rows": 1200000},
        )
        return {"glassbox": md.model_dump(mode="json", by_alias=True)}

    events: list[BaseEvent] = []

    # 1. RUN_STARTED
    t = next_ts()
    events.append(
        RunStartedEvent(
            type=EventType.RUN_STARTED,
            thread_id="thread-lh-202701",
            run_id="run-lh-202701-01",
            timestamp=_epoch_ms(t),
            metadata=meta("origin_zipfian", StageType.ORIGIN, emitted_at=t),
        )
    )

    # 2. Topology Declared
    topology = TopologySpec(
        topology_id="topo-lakehouse-migration-v1",
        pipeline_mode=PipelineMode.ETL,
        declares_synthetic_origin=True,
        nodes=[
            TopologyNode(
                node_id="origin_zipfian",
                label="Stage 0: Zipfian 1.2M Synthetic Claims",
                kind=NodeKind.SOURCE,
                stage=StageType.ORIGIN,
                description="Zipfian synthetic generator seed=202701, alpha=1.35, 1,200,000 rows.",
            ),
            TopologyNode(
                node_id="duckdb_pyspark_parity",
                label="DuckDB vs PySpark Parity Transform",
                kind=NodeKind.TRANSFORM,
                stage=StageType.SILVER,
                description=(
                    "Verifies $0.00 decimal_str parity, SHA-256 checksum, and <10 suppression."
                ),
            ),
            TopologyNode(
                node_id="spark_explain_gate",
                label="Spark EXPLAIN FORMATTED Gate",
                kind=NodeKind.GUARDRAIL,
                stage=StageType.GOLD,
                description="Static plan audit for AQE skew join split & Delta partition pruning.",
            ),
            TopologyNode(
                node_id="delta_perf_benchmark",
                label="Skew Speedup & File Skipping Metrics",
                kind=NodeKind.TRANSFORM,
                stage=StageType.GOLD,
                description="Measures 1.72x skew speedup and 71.4% Delta file skipping.",
            ),
            TopologyNode(
                node_id="obo_rls_guardrail",
                label="Fail-Closed OBO RLS Guardrail",
                kind=NodeKind.GUARDRAIL,
                stage=StageType.GUARDRAIL,
                description="Enforces Unity Catalog OBO RLS with zero raw token propagation.",
            ),
            TopologyNode(
                node_id="gold_omop_serving",
                label="Gold OMOP Rollup Sink",
                kind=NodeKind.SINK,
                stage=StageType.SERVING,
                description="Publishes parity-certified Gold OMOP rollup table.",
            ),
        ],
        edges=[
            TopologyEdge(
                edge_id="lh-e-1",
                source="origin_zipfian",
                target="duckdb_pyspark_parity",
                label="1.2M rows",
            ),
            TopologyEdge(
                edge_id="lh-e-2",
                source="duckdb_pyspark_parity",
                target="spark_explain_gate",
                label="0.00 parity",
            ),
            TopologyEdge(
                edge_id="lh-e-3",
                source="spark_explain_gate",
                target="delta_perf_benchmark",
                label="AQE plan pass",
            ),
            TopologyEdge(
                edge_id="lh-e-4",
                source="delta_perf_benchmark",
                target="obo_rls_guardrail",
                label="1.72x / 71.4%",
            ),
            TopologyEdge(
                edge_id="lh-e-5",
                source="obo_rls_guardrail",
                target="gold_omop_serving",
                label="OBO RLS pass",
            ),
        ],
    )
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.TOPOLOGY_DECLARED.value,
            value=TopologyDeclaredPayload(topology=topology).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("origin_zipfian", StageType.ORIGIN, emitted_at=t),
        )
    )

    # 3. Stage 0 SourceManifestArtifact (Zipfian seed=202701, alpha=1.35, 1.2M rows)
    lh_manifest = SourceManifestArtifact(
        zero_phi_attestation=ZeroPhiAttestation(
            is_synthetic=True,
            verified_by="glassbox_origin_validator_v1",
            badge_label="100% SYNTHETIC ZIPFIAN — ZERO PHI",
        ),
        base_generator=BaseGeneratorSpec(
            tool="ZipfianSyntheticGenerator",
            version="1.4.0",
            seed=202701,
            parameters={"alpha": 1.35, "row_count": 1_200_000, "hot_key_share": 0.42},
        ),
        prep_enrichment_chain=[
            PrepEnrichmentStep(
                step_id="lh-prep-01",
                name="Zipfian Claims Skew Generation",
                description="Generate 1.2M skewed OMOP claims rows with seed=202701, alpha=1.35.",
                record_count_out=1_200_000,
            ),
            PrepEnrichmentStep(
                step_id="lh-prep-02",
                name="OMOP Small-Cell Privacy Policy Tagging",
                description="Tag cohorts with patient_count < 10 for mandatory suppression.",
                record_count_out=1_200_000,
            ),
        ],
        intake_quality_gates=[
            IntakeQualityGate(
                gate_id="lh-dqd-01",
                gate_name="Zipfian Row Count & Deterministic Seed Audit",
                passed=True,
                checked_records=1_200_000,
                failed_records=0,
                details="Verified exactly 1,200,000 rows from seed=202701 (alpha=1.35).",
            ),
            IntakeQualityGate(
                gate_id="lh-dqd-02",
                gate_name="Decimal Precision Monetary Column Audit",
                passed=True,
                checked_records=1_200_000,
                failed_records=0,
                details="All monetary amounts stored as exact DECIMAL(18,2) strings.",
            ),
        ],
        raw_entity_snapshots=[
            RawEntitySnapshot(
                table_name="bronze_zipf_omop_claims",
                primary_key="claim_id",
                lineage_key_field="cohort_id",
                total_rows=1_200_000,
                columns=[
                    TableColumnSchema(name="claim_id", value_type=ColumnValueType.STRING),
                    TableColumnSchema(name="cohort_id", value_type=ColumnValueType.STRING),
                    TableColumnSchema(
                        name="allowed_amount_usd", value_type=ColumnValueType.DECIMAL_STR
                    ),
                    TableColumnSchema(name="service_month", value_type=ColumnValueType.STRING),
                ],
                sample_rows=[
                    {
                        "claim_id": "syn-clm-000001",
                        "cohort_id": "omop-hot-01",
                        "allowed_amount_usd": "425.50",
                        "service_month": "2026-12",
                    },
                    {
                        "claim_id": "syn-clm-000002",
                        "cohort_id": "omop-rare-99",
                        "allowed_amount_usd": "1290.00",
                        "service_month": "2026-12",
                    },
                ],
            )
        ],
        display_meta={"seed": 202701, "alpha": "1.35", "rows": 1200000},
    )
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.ORIGIN_MANIFEST.value,
            value=OriginManifestPayload(
                artifact_id="art-lh-origin-001",
                manifest=lh_manifest,
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("origin_zipfian", StageType.ORIGIN, emitted_at=t),
        )
    )
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.ARTIFACT_EMITTED.value,
            value=ArtifactEmittedPayload(
                artifact_id="art-lh-origin-001",
                role=ArtifactRole.INPUT,
                artifact_type=ArtifactType.SOURCE_MANIFEST,
                business_caption=(
                    "Generated 1.2M synthetic Zipfian claims rows (seed=202701, alpha=1.35)."
                ),
                dev_notes="Zero PHI synthetic Zipfian dataset ready for DuckDB vs PySpark parity.",
                display_meta={"seed": 202701, "rows": 1200000},
                payload=lh_manifest,
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("origin_zipfian", StageType.ORIGIN, emitted_at=t),
        )
    )

    # 4. C6 TableDeltaArtifact: DuckDB vs PySpark $0.00 decimal_str parity + SHA-256 + <10 cell
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.EDGE_TRAVERSED.value,
            value=EdgeTraversedPayload(
                edge_id="lh-e-1",
                source_node_id="origin_zipfian",
                target_node_id="duckdb_pyspark_parity",
                iteration=1,
                condition_label="1_200_000_rows",
                latency_ms=42.0,
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("duckdb_pyspark_parity", StageType.SILVER, latency_ms=42.0, emitted_at=t),
        )
    )

    parity_digest = _sha256_text("omop_claims_rollup_v2|seed=202701|total=84219504.75|rows=480")
    rollup_cols = [
        TableColumnSchema(name="cohort_id", value_type=ColumnValueType.STRING),
        TableColumnSchema(name="patient_count", value_type=ColumnValueType.SUPPRESSED),
        TableColumnSchema(name="total_allowed_usd", value_type=ColumnValueType.DECIMAL_STR),
        TableColumnSchema(name="parity_delta_usd", value_type=ColumnValueType.DECIMAL_STR),
    ]
    duckdb_rows: list[dict[str, Any]] = [
        {
            "cohort_id": "omop-hot-01",
            "patient_count": 48210,
            "total_allowed_usd": "41250800.25",
            "parity_delta_usd": "0.00",
        },
        {
            "cohort_id": "omop-std-02",
            "patient_count": 12940,
            "total_allowed_usd": "42968704.50",
            "parity_delta_usd": "0.00",
        },
        {
            "cohort_id": "omop-rare-99",
            "patient_count": "<10 (Suppressed)",
            "total_allowed_usd": "18420.00",
            "parity_delta_usd": "0.00",
        },
    ]
    table_delta = TableDeltaArtifact(
        table_name="gold_omop_claims_rollup",
        before=TableSnapshot(
            label="DuckDB Reference Engine",
            row_count=480,
            null_rate=0.0,
            columns=rollup_cols,
            sample_rows=duckdb_rows,
        ),
        after=TableSnapshot(
            label="PySpark Migrated Candidate",
            row_count=480,
            null_rate=0.0,
            columns=rollup_cols,
            sample_rows=duckdb_rows,
        ),
        parity_checksum=ParityChecksum(
            reference_sha256=parity_digest,
            candidate_sha256=parity_digest,
            matched=True,
        ),
        suppressed_cells=[
            SuppressedCell(
                snapshot=SnapshotSide.AFTER,
                row_index=2,
                column="patient_count",
                policy_code="OMOP_SMALL_CELL_LT10",
            )
        ],
        diff_highlights=[
            DiffHighlight(
                column="total_allowed_usd",
                metric_label="Aggregate Monetary Parity (USD)",
                before_value="84219504.75",
                after_value="84219504.75",
                delta_value="0.00",
                is_parity_pass=True,
            ),
            DiffHighlight(
                column="patient_count",
                metric_label="OMOP Small-Cell Suppression",
                before_value="<10 (Suppressed)",
                after_value="<10 (Suppressed)",
                delta_value="0 leaks",
                is_parity_pass=True,
            ),
        ],
        display_meta={"parity_delta_usd": "0.00", "suppressed_cells": 1},
    )
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.ARTIFACT_EMITTED.value,
            value=ArtifactEmittedPayload(
                artifact_id="art-lh-table-002",
                role=ArtifactRole.INTERMEDIATE,
                artifact_type=ArtifactType.TABLE_DELTA,
                business_caption=(
                    "Certified $0.00 DuckDB-vs-PySpark monetary parity with "
                    "OMOP <10 small-cell suppression."
                ),
                dev_notes=(
                    "Exact SHA-256 parity across 480 cohort rollups using "
                    "strict decimal_str columns."
                ),
                display_meta={"parity_matched": True, "delta_usd": "0.00"},
                payload=table_delta,
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta(
                "duckdb_pyspark_parity", StageType.SILVER, latency_ms=218.4, emitted_at=t
            ),
        )
    )

    # 5. C5 CodeGateArtifact: Spark EXPLAIN FORMATTED
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.EDGE_TRAVERSED.value,
            value=EdgeTraversedPayload(
                edge_id="lh-e-2",
                source_node_id="duckdb_pyspark_parity",
                target_node_id="spark_explain_gate",
                iteration=1,
                condition_label="parity_verified",
                latency_ms=9.0,
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("spark_explain_gate", StageType.GOLD, latency_ms=9.0, emitted_at=t),
        )
    )
    explain_text = "\n".join(
        [
            "== Physical Plan ==",
            "AdaptiveSparkPlan (7)",
            "+- HashAggregate (6)",
            "   +- AQEShuffleRead coalesced (5)",
            "      +- ShuffleQueryStage 1 (4)",
            "         +- SortMergeJoin [cohort_id#12], [cohort_id#41], Inner (isSkew=true) (3)",
            "            :- AQEShuffleRead coalesced and skewed (2)",
            "            +- FileScan parquet omop_claims "
            "[partitionFilters=[service_month='2026-12']] (1)",
        ]
    )
    spark_gate = CodeGateArtifact(
        language=CodeLanguage.SPARK_PLAN,
        code_text=explain_text,
        ast_checks=[
            AstCheckResult(
                check_id="spark-plan-01",
                rule_name="aqe_skew_join_enabled",
                passed=True,
                severity=CheckSeverity.INFO,
                message="AQE skewed partition split active on SortMergeJoin [cohort_id].",
            ),
            AstCheckResult(
                check_id="spark-plan-02",
                rule_name="delta_partition_pruning_active",
                passed=True,
                severity=CheckSeverity.INFO,
                message="FileScan prunes 50 of 70 Delta data files (71.4% file skipping).",
            ),
        ],
        operator_highlights=[
            OperatorHighlight(
                line_start=6,
                line_end=7,
                operator="SortMergeJoin (isSkew=true)",
                note="AQE dynamically splits hot Zipfian partition omop-hot-01.",
                severity=CheckSeverity.INFO,
            ),
            OperatorHighlight(
                line_start=8,
                line_end=8,
                operator="FileScan parquet",
                note="Delta data skipping prunes 71.4% of files via partition/Z-order stats.",
                severity=CheckSeverity.INFO,
            ),
        ],
        execution_summary=ExecutionSummary(
            status=ExecutionStatus.PASSED,
            engine="Spark 4.0 Photon / AQE (plan capture)",
            summary="EXPLAIN FORMATTED verified AQE skew split and zero BroadcastNestedLoopJoin.",
            duration_ms=18.5,
            rows_affected=1_200_000,
        ),
    )
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.ARTIFACT_EMITTED.value,
            value=ArtifactEmittedPayload(
                artifact_id="art-lh-explain-003",
                role=ArtifactRole.INTERMEDIATE,
                artifact_type=ArtifactType.CODE_GATE,
                business_caption=(
                    "Verified Spark execution plan handles skewed cohorts automatically "
                    "without disk spill."
                ),
                dev_notes="EXPLAIN FORMATTED confirms AQE skew join split and Delta file skipping.",
                display_meta={"aqe_skew": True, "spill_bytes": 0},
                payload=spark_gate,
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("spark_explain_gate", StageType.GOLD, latency_ms=18.5, emitted_at=t),
        )
    )

    # 6. C7 MetricCompareArtifact (1.72x skew speedup & 71.4% Delta file skipping)
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.EDGE_TRAVERSED.value,
            value=EdgeTraversedPayload(
                edge_id="lh-e-3",
                source_node_id="spark_explain_gate",
                target_node_id="delta_perf_benchmark",
                iteration=1,
                condition_label="plan_checks_passed",
                latency_ms=7.5,
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("delta_perf_benchmark", StageType.GOLD, latency_ms=7.5, emitted_at=t),
        )
    )
    metric_art = MetricCompareArtifact(
        comparison_title="Zipfian Skew Join Wall-Clock Runtime (1.2M Rows)",
        unit="seconds",
        baseline=MetricPoint(
            label="Baseline Unoptimized Spark",
            value="48.16",
            value_type=MetricValueType.DECIMAL_STR,
        ),
        current=MetricPoint(
            label="AQE Skew + Delta Skipping",
            value="28.00",
            value_type=MetricValueType.DECIMAL_STR,
        ),
        delta_badge="1.72x speedup | 71.4% Delta files skipped",
        chart_hint=ChartHint.BAR_PAIR,
        engine_telemetry=EngineTelemetry(
            shuffle_read_bytes=184_549_376,
            shuffle_write_bytes=142_606_336,
            disk_spill_bytes=0,
            delta_files_scanned=20,
            delta_files_skipped=50,
            delta_commit_version=42,
            output_checksum_match=True,
        ),
        display_meta={"speedup": "1.72x", "files_skipped_pct": "71.4%"},
    )
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.ARTIFACT_EMITTED.value,
            value=ArtifactEmittedPayload(
                artifact_id="art-lh-metric-004",
                role=ArtifactRole.INTERMEDIATE,
                artifact_type=ArtifactType.METRIC_COMPARE,
                business_caption=(
                    "Achieved 1.72x runtime speedup and skipped 71.4% of Delta files "
                    "with zero disk spill."
                ),
                dev_notes="20 scanned / 50 skipped files (commit v42); output_checksum_match=True.",
                display_meta={"speedup": "1.72x", "file_skip": "71.4%"},
                payload=metric_art,
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("delta_perf_benchmark", StageType.GOLD, latency_ms=280.0, emitted_at=t),
        )
    )

    # 7. C7 RichVisualArtifact (Plotly obsidian spec + summary_kpis)
    plotly_spec: dict[str, Any] = {
        "data": [
            {
                "type": "bar",
                "name": "Runtime (s)",
                "x": ["Baseline Skew", "AQE + Liquid"],
                "y": [48.16, 28.0],
                "marker": {"color": ["#F59E0B", "#22D3EE"]},
            },
            {
                "type": "bar",
                "name": "Delta Files",
                "x": ["Scanned", "Skipped"],
                "y": [20, 50],
                "marker": {"color": ["#243047", "#10B981"]},
                "xaxis": "x2",
                "yaxis": "y2",
            },
        ],
        "layout": {
            "paper_bgcolor": "#090D14",
            "plot_bgcolor": "#111827",
            "font": {"family": "Inter, sans-serif", "color": "#E5E7EB"},
            "title": "Zipfian 1.2M Skew Speedup (1.72x) & Delta File Skipping (71.4%)",
            "grid": {"rows": 1, "columns": 2, "pattern": "independent"},
        },
    }
    visual_art = RichVisualArtifact(
        renderer=VisualRenderer.PLOTLY_JSON,
        spec=plotly_spec,
        caption=(
            "Side-by-side runtime speedup (1.72x) and Delta data skipping efficiency "
            "(50/70 files skipped)."
        ),
        summary_kpis=[
            SummaryKpi(label="Skew Speedup", value="1.72x", tone=KpiTone.POSITIVE),
            SummaryKpi(label="Delta File Skip", value="71.4%", tone=KpiTone.POSITIVE),
            SummaryKpi(
                label="Monetary Parity Delta", value="0.00", unit="USD", tone=KpiTone.POSITIVE
            ),
            SummaryKpi(label="Disk Spill", value="0", unit="bytes", tone=KpiTone.NEUTRAL),
        ],
        display_meta={"theme": "obsidian", "panels": 2},
    )
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.ARTIFACT_EMITTED.value,
            value=ArtifactEmittedPayload(
                artifact_id="art-lh-visual-005",
                role=ArtifactRole.OUTPUT,
                artifact_type=ArtifactType.RICH_VISUAL,
                business_caption=(
                    "Executive performance chart: 1.72x faster joins, 71.4% Delta files skipped, "
                    "$0.00 parity."
                ),
                dev_notes="Declarative Plotly JSON spec styled with obsidian palette tokens.",
                display_meta={"renderer": "plotly_json", "kpis": 4},
                payload=visual_art,
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta(
                "delta_perf_benchmark",
                StageType.GOLD,
                lens=LensHint.BUSINESS,
                emitted_at=t,
            ),
        )
    )

    # 8. Fail-Closed OBO RLS Guardrail
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.EDGE_TRAVERSED.value,
            value=EdgeTraversedPayload(
                edge_id="lh-e-4",
                source_node_id="delta_perf_benchmark",
                target_node_id="obo_rls_guardrail",
                iteration=1,
                condition_label="benchmark_passed",
                latency_ms=5.1,
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("obo_rls_guardrail", StageType.GUARDRAIL, latency_ms=5.1, emitted_at=t),
        )
    )
    t = next_ts()
    events.append(
        CustomEvent(
            type=EventType.CUSTOM,
            name=GlassboxEventName.GUARDRAIL_EVALUATED.value,
            value=GuardrailEvaluatedPayload(
                gate_id="gate-obo-rls-01",
                gate_name="Fail-Closed Unity Catalog OBO RLS Gate",
                verdict=GuardrailOutcome.PASS,
                rule_category=RuleCategory.RLS_POLICY,
                business_message=(
                    "Row-level security verified under On-Behalf-Of user identity "
                    "with zero token leakage."
                ),
                technical_detail=(
                    "has_token_present=True, fail_closed_enforced=True, "
                    "masked=[beneficiary_hash, small_cell_patient_count]."
                ),
                evidence_refs=["art-lh-table-002"],
                display_meta={"auth_mode": "obo_rls", "fail_closed": True},
            ).model_dump(mode="json", by_alias=True),
            timestamp=_epoch_ms(t),
            metadata=meta("obo_rls_guardrail", StageType.GUARDRAIL, latency_ms=6.8, emitted_at=t),
        )
    )

    # 9. RUN_FINISHED
    t = next_ts()
    events.append(
        RunFinishedEvent(
            type=EventType.RUN_FINISHED,
            thread_id="thread-lh-202701",
            run_id="run-lh-202701-01",
            timestamp=_epoch_ms(t),
            result={"parity_delta_usd": "0.00", "speedup": "1.72x", "files_skipped_pct": 71.4},
            metadata=meta("gold_omop_serving", StageType.SERVING, emitted_at=t),
        )
    )
    return events


def render_ndjson(events: list[BaseEvent]) -> str:
    return "\n".join(_dump_agui_line(ev) for ev in events) + "\n"


def generate_all(output_dir: Path = FIXTURES_DIR) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    pa_path = output_dir / PRIOR_AUTH_FIXTURE.name
    lh_path = output_dir / LAKEHOUSE_FIXTURE.name

    pa_text = render_ndjson(build_prior_auth_events())
    lh_text = render_ndjson(build_lakehouse_events())

    pa_path.write_text(pa_text, encoding="utf-8")
    lh_path.write_text(lh_text, encoding="utf-8")
    return pa_path, lh_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate M0 golden .gbx.ndjson fixtures.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=FIXTURES_DIR,
        help="Destination directory for generated .gbx.ndjson fixtures.",
    )
    args = parser.parse_args(argv)
    pa_path, lh_path = generate_all(args.output_dir)
    sys.stdout.write(
        f"Generated {pa_path.name} ({pa_path.stat().st_size} bytes) and "
        f"{lh_path.name} ({lh_path.stat().st_size} bytes).\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
