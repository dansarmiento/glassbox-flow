"""Offline and optional live workstation tests for the Prior Authorization pilot (M3)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from examples.prior_auth_pilot.pilot_runner import (
    main,
    probe_local_fastmcp_readonly,
    run_pilot_offline,
)
from examples.prior_auth_pilot.stage0_loader import (
    AVAILABLE_PILOT_CASES,
    AmbiguityTrap,
    build_prior_auth_topology,
    build_stage0_manifest,
    build_text_provenance_artifact,
    load_pilot_case,
    resolve_sibling_repo_path,
    strip_bronze_phi_header,
    validate_sibling_read_path,
)

from src.config import load_runtime_config
from src.contracts.schemas import ArtifactType, GlassboxEventName
from src.sdk.scrubber import PhiSecretScrubber
from src.sdk.telemetry import build_deep_links


def test_surgical_lock_2_pilot_runner_does_not_import_src_server() -> None:
    """Importing pilot_runner must NOT pull in src.server (strictly lazy inside --serve)."""
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "import examples.prior_auth_pilot.pilot_runner as pr; "
                "assert not any("
                "m == 'src.server' or m.startswith('src.server.') for m in sys.modules"
                "); "
                "assert callable(pr.build_pilot_run_factory); "
                "assert callable(pr.run_pilot_offline)"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize("case_id", AVAILABLE_PILOT_CASES)
def test_all_four_offline_ambiguity_traps_end_to_end(
    case_id: str,
    tmp_path: Path,
) -> None:
    case = load_pilot_case(case_id)
    assert case.case_key == case_id
    assert case.source_origin_label == "glassbox-offline-synthetic"

    manifest = build_stage0_manifest(case)
    assert manifest.zero_phi_attestation.is_synthetic is True
    assert len(manifest.intake_quality_gates) == 13
    assert all(g.passed for g in manifest.intake_quality_gates)
    assert len(manifest.policy_corpus_refs) == 8
    assert len(manifest.raw_entity_snapshots) == 1
    assert len(manifest.raw_entity_snapshots[0].sample_rows) <= 25

    provenance = build_text_provenance_artifact(case)
    assert provenance.grounding_verified is True
    assert provenance.deterministic_rule_eval is not None
    assert provenance.deterministic_rule_eval.passed is False

    out_path = tmp_path / f"{case_id}.gbx.ndjson"
    receipt = run_pilot_offline(
        output_path=out_path,
        case_id=case_id,
        decision="request_info",
        operator_note="Clinician requested supporting documentation.",
        resolved_by="dr_synthetic_reviewer_01",
    )

    assert receipt.passed is True
    assert receipt.within_2mb_budget is True
    assert receipt.is_synthetic_verified is True
    assert receipt.zero_secret_violations is True
    assert receipt.zero_host_path_leaks is True
    assert {
        ArtifactType.SOURCE_MANIFEST,
        ArtifactType.CODE_GATE,
        ArtifactType.TEXT_PROVENANCE,
        ArtifactType.JSON_STATE,
        ArtifactType.HITL_DECISION,
    }.issubset(set(receipt.artifact_types_present))

    raw_lines = [ln for ln in out_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    events = [json.loads(ln) for ln in raw_lines]
    assert events[0]["type"] == "RUN_STARTED"
    assert events[-1]["type"] == "RUN_FINISHED"

    # Verify unresolved + resolved HitlDecisionArtifact share the exact same artifact_id
    hitl_events = [
        ev
        for ev in events
        if ev["type"] == "CUSTOM"
        and ev["name"] == GlassboxEventName.ARTIFACT_EMITTED.value
        and ev["value"]["artifact_type"] == "hitl_decision"
    ]
    assert len(hitl_events) == 2
    assert hitl_events[0]["value"]["artifact_id"] == hitl_events[1]["value"]["artifact_id"]
    assert hitl_events[0]["value"]["payload"]["resolution"] is None
    assert hitl_events[0]["value"]["payload"]["autonomous_denial_blocked"] is True
    assert hitl_events[1]["value"]["payload"]["resolution"]["action"] == "REQUEST_MORE_INFO"
    assert hitl_events[1]["value"]["payload"]["autonomous_denial_blocked"] is True

    # For primary showcase conflicting_pcp_specialist, verify cyclic Run 1/2 -> Run 2/2
    if case_id == "conflicting_pcp_specialist":
        assert case.ambiguity_trap == AmbiguityTrap.CONFLICTING_PCP_SPECIALIST
        assert case.cpt_code == "72148"
        retry_edges = [
            ev
            for ev in events
            if ev["type"] == "CUSTOM"
            and ev["name"] == GlassboxEventName.EDGE_TRAVERSED.value
            and ev["value"]["edge_id"] == "e-eval-retry"
        ]
        assert len(retry_edges) == 1
        assert retry_edges[0]["value"]["iteration"] == 2
        assert retry_edges[0]["value"]["source_node_id"] == "langgraph_policy_eval"
        assert retry_edges[0]["value"]["target_node_id"] == "langgraph_policy_eval"


def test_prior_auth_topology_matches_seven_nodes() -> None:
    topo = build_prior_auth_topology()
    assert len(topo.nodes) == 7
    assert [n.node_id for n in topo.nodes] == [
        "origin_synthea",
        "silver_phi_scrub",
        "fastmcp_policy_lookup",
        "langgraph_policy_eval",
        "autonomous_denial_guard",
        "hitl_escalation_gate",
        "sink_review_queue",
    ]
    cyclic_edges = [e for e in topo.edges if e.is_cyclic]
    assert len(cyclic_edges) == 1
    assert cyclic_edges[0].edge_id == "e-eval-retry"


def test_strip_bronze_phi_header_removes_synthetic_phi_cleanly() -> None:
    raw_note = "\n".join(
        [
            "Patient Name: Synthetic Patient",
            "MRN: " + "MRN-" + "12345678",
            "DOB: 1980-01-01",
            "SSN: " + "123" + "-" + "45" + "-" + "6789",
            "Phone: (555) " + "123-4567",
            "Email: synth.user" + "@" + "example.org",
            "Address: 100 Oak Ave, Denver, CO 80202",
            "",
            "Primary Care Progress Note (Note Date: 2026-01-10):",
            "Patient reports persistent left lumbar radiculopathy (ICD-10 M54.16).",
        ]
    )
    cleaned, counts = strip_bronze_phi_header(raw_note)
    assert cleaned.startswith("Primary Care Progress Note")
    assert set(counts) == {"patient_name", "mrn", "dob", "ssn", "phone", "email", "address"}
    assert PhiSecretScrubber().scan_payload({"text": cleaned}) == []


def test_sealed_holdout_quarantine_and_allowlist_enforcement(tmp_path: Path) -> None:
    holdout_dir = tmp_path / "data" / "sealed_holdout"
    holdout_dir.mkdir(parents=True)
    holdout_file = holdout_dir / "holdout_cases.jsonl"
    holdout_file.write_text("{}\n", encoding="utf-8")

    with pytest.raises(PermissionError, match="sealed_holdout"):
        validate_sibling_read_path(tmp_path, holdout_file)

    with pytest.raises(PermissionError, match="sealed_holdout"):
        load_pilot_case(
            "conflicting_pcp_specialist",
            sibling_repo_path=holdout_dir,
            allow_sibling_fallback=True,
        )

    with pytest.raises(PermissionError, match="sealed_holdout"):
        load_pilot_case("sealed_holdout_001")

    with pytest.raises(PermissionError, match="sealed_holdout"):
        resolve_sibling_repo_path(holdout_dir)

    other_file = tmp_path / "data" / "other" / "secret.json"
    other_file.parent.mkdir(parents=True)
    other_file.write_text("{}\n", encoding="utf-8")
    with pytest.raises(PermissionError, match="allowlist"):
        validate_sibling_read_path(tmp_path, other_file)


def test_cli_record_only_and_graceful_fastmcp_probe(tmp_path: Path) -> None:
    out_file = tmp_path / "cli_record.gbx.ndjson"
    exit_code = main(
        [
            "--record-only",
            "--out",
            str(out_file),
            "--case",
            "missing_cpt_modifier",
            "--decision",
            "escalate",
        ]
    )
    assert exit_code == 0
    assert out_file.is_file()

    # Non-loopback and banned ports rejected
    with pytest.raises(ValueError, match="loopback"):
        probe_local_fastmcp_readonly("http://example.com:8110/mcp")
    with pytest.raises(ValueError, match="banned legacy port"):
        probe_local_fastmcp_readonly("http://127.0.0.1:8080/mcp")

    # Unused loopback port reports reachable=False gracefully without raising
    probe = probe_local_fastmcp_readonly("http://127.0.0.1:1/mcp", timeout_s=0.3)
    assert probe["reachable"] is False


@pytest.mark.live
def test_live_workstation_sibling_dev_loader_deep_links_and_fastmcp_probe(
    tmp_path: Path,
) -> None:
    sibling_path = resolve_sibling_repo_path()
    if sibling_path is None or not (sibling_path / "data" / "eval" / "dev_cases.jsonl").is_file():
        pytest.skip("Optional sibling repo databricks-hls-prior-auth-agent not present on host.")

    cfg = load_runtime_config()
    links = build_deep_links(
        mlflow_trace_id="tr-pa-live-001",
        otel_trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
        config=cfg,
    )
    assert links.mlflow_url is not None and ":5050/" in links.mlflow_url
    assert links.phoenix_url is not None and ":6007/" in links.phoenix_url

    scrubber = PhiSecretScrubber()
    for case_id in AVAILABLE_PILOT_CASES:
        case = load_pilot_case(
            case_id,
            sibling_repo_path=sibling_path,
            allow_sibling_fallback=False,
        )
        assert case.source_origin_label == "databricks-hls-prior-auth-agent (read-only DEV)"
        assert scrubber.scan_payload(case.model_dump(mode="json")) == []

        out_path = tmp_path / f"live_{case_id}.gbx.ndjson"
        receipt = run_pilot_offline(
            output_path=out_path,
            case_id=case_id,
            decision="request_info",
            sibling_repo_path=sibling_path,
        )
        assert receipt.passed is True
        assert receipt.zero_secret_violations is True
        assert receipt.zero_host_path_leaks is True
        assert receipt.is_synthetic_verified is True

    probe = probe_local_fastmcp_readonly("http://127.0.0.1:8110/mcp", timeout_s=1.0)
    assert isinstance(probe["reachable"], bool)
