"""Unit tests for TraceValidator and C8 TraceBundleReceipt generation (M1)."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from src.contracts.protocols import TraceValidatorProtocol
from src.contracts.schemas import MAX_BUNDLE_BYTES, ArtifactType
from src.sdk.budget import encode_ndjson_line
from src.sdk.validator import (
    TraceValidationError,
    TraceValidator,
)


def _load_events(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _write_events(path: Path, events: list[dict[str, Any]]) -> Path:
    path.write_bytes(b"".join(encode_ndjson_line(ev) for ev in events))
    return path


def test_validator_implements_protocol_and_validates_init() -> None:
    validator = TraceValidator()
    assert isinstance(validator, TraceValidatorProtocol)
    proto_ref: TraceValidatorProtocol = validator
    assert proto_ref is validator

    with pytest.raises(ValueError):
        TraceValidator(max_bundle_bytes=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        TraceValidator(max_bundle_bytes=0)
    with pytest.raises(ValueError):
        TraceValidator(max_bundle_bytes=MAX_BUNDLE_BYTES + 1)


def test_golden_fixtures_produce_passing_c8_receipts(
    prior_auth_fixture_path: Path,
    lakehouse_fixture_path: Path,
) -> None:
    fixed_time = datetime(2026, 12, 23, 18, 0, 0, tzinfo=UTC)
    validator = TraceValidator(clock=lambda: fixed_time)

    pa_report = validator.validate_report(prior_auth_fixture_path)
    lh_report = validator.validate_report(lakehouse_fixture_path)

    for fixture_path, report in (
        (prior_auth_fixture_path, pa_report),
        (lakehouse_fixture_path, lh_report),
    ):
        assert report.passed is True
        assert report.issues == ()
        assert report.receipt is not None
        receipt = report.receipt
        assert receipt.passed is True
        assert receipt.within_2mb_budget is True
        assert receipt.is_synthetic_verified is True
        assert receipt.zero_secret_violations is True
        assert receipt.zero_host_path_leaks is True
        assert receipt.byte_size == len(fixture_path.read_bytes())
        assert receipt.sha256 == hashlib.sha256(fixture_path.read_bytes()).hexdigest()
        assert receipt.validated_at == fixed_time
        assert receipt.trace_path == f"fixtures/{fixture_path.name}"
        assert report.to_json_dict() == receipt.model_dump(mode="json")
        assert validator.validate_ndjson(fixture_path) == receipt

    assert pa_report.receipt is not None
    assert lh_report.receipt is not None
    combined = set(pa_report.receipt.artifact_types_present) | set(
        lh_report.receipt.artifact_types_present
    )
    assert combined == set(ArtifactType)


def test_missing_file_raises_file_not_found(tmp_path: Path) -> None:
    validator = TraceValidator()
    with pytest.raises(FileNotFoundError):
        validator.validate_ndjson(tmp_path / "missing.gbx.ndjson")


def test_invalid_utf8_and_empty_trace_fail_structurally(tmp_path: Path) -> None:
    validator = TraceValidator()

    bad_utf8 = tmp_path / "bad_utf8.gbx.ndjson"
    bad_utf8.write_bytes(b"\xff\xfe\x00invalid")
    report_utf8 = validator.validate_report(bad_utf8)
    assert report_utf8.passed is False
    assert report_utf8.receipt is None
    assert report_utf8.trace_path == "bad_utf8.gbx.ndjson"
    assert any(issue.code == "INVALID_UTF8" for issue in report_utf8.issues)
    assert report_utf8.to_json_dict()["passed"] is False
    assert report_utf8.to_json_dict()["errors"]

    empty_file = tmp_path / "empty.gbx.ndjson"
    empty_file.write_text("\n   \n", encoding="utf-8")
    with pytest.raises(TraceValidationError) as exc_info:
        validator.validate_ndjson(empty_file)
    assert any(issue.code == "EMPTY_TRACE" for issue in exc_info.value.issues)


def test_malformed_json_and_non_standard_nan_fail_structurally(tmp_path: Path) -> None:
    validator = TraceValidator()
    trace = tmp_path / "malformed.gbx.ndjson"
    trace.write_text('{"bad": \n[1, 2, 3]\n{"value": NaN}\n', encoding="utf-8")
    report = validator.validate_report(trace)
    assert report.passed is False
    assert report.receipt is None
    malformed = [issue for issue in report.issues if issue.code == "MALFORMED_JSON"]
    assert [issue.line_number for issue in malformed] == [1, 2, 3]


@pytest.mark.parametrize(
    "bad_port_str",
    [
        "http://127.0.0.1:5000",
        "http://mlflow:5000",
        "localhost:6006",
        "http://localhost:6006/traces",
        "postgres://db.local:5432/app",
        "db.local:5432",
        "0.0.0.0:5000",
        "[::1]:8080",
        "http://127.0.0.1:18080/v1",
        "bind :18080",
        "service bound on :8080",
        ":5000",
        "addr=:8080",
        "listen ':6006'",
    ],
)
def test_banned_legacy_ports_rejected_while_numeric_5000_passes(
    prior_auth_fixture_path: Path,
    tmp_path: Path,
    bad_port_str: str,
) -> None:
    validator = TraceValidator()
    events = _load_events(prior_auth_fixture_path)

    # Numeric 5000 in JSON must NEVER false-positive.
    events_numeric = _load_events(prior_auth_fixture_path)
    events_numeric[2]["value"]["manifest"]["raw_entity_snapshots"][0]["total_rows"] = 5000
    clean_trace = _write_events(tmp_path / "numeric_5000.gbx.ndjson", events_numeric)
    assert validator.validate_ndjson(clean_trace).passed is True

    # String containing a banned legacy port must fail with BANNED_LEGACY_PORT.
    events[3]["value"]["dev_notes"] = f"Endpoint {bad_port_str}"
    bad_trace = _write_events(tmp_path / "banned_port.gbx.ndjson", events)
    report = validator.validate_report(bad_trace)
    assert report.passed is False
    assert report.receipt is None
    assert any(issue.code == "BANNED_LEGACY_PORT" for issue in report.issues)


def test_h01_compact_json_and_ratios_pass_without_banned_port_false_positives(
    prior_auth_fixture_path: Path,
    lakehouse_fixture_path: Path,
    tmp_path: Path,
) -> None:
    validator = TraceValidator()
    compact_json = '{"total_rows":5000,"cohort_count":8080,"cost":5000.00}'
    ratio_text = "Downsampling ratio 1:5000 with threshold 10:8080 and budget 1:18080"

    # 1. ToolCallArgsEvent and ToolCallResultEvent carrying compact JSON & ratios pass cleanly.
    pa_events = _load_events(prior_auth_fixture_path)
    args_ev = next(ev for ev in pa_events if ev["type"] == "TOOL_CALL_ARGS")
    result_ev = next(ev for ev in pa_events if ev["type"] == "TOOL_CALL_RESULT")
    args_ev["delta"] = compact_json
    result_ev["content"] = f"{compact_json} | {ratio_text}"

    pa_trace = _write_events(tmp_path / "compact_json_tool_calls.gbx.ndjson", pa_events)
    pa_report = validator.validate_report(pa_trace)
    assert pa_report.passed is True
    assert pa_report.issues == ()
    assert pa_report.receipt is not None

    # 2. CodeGateArtifact carrying compact JSON & ratios passes cleanly.
    lh_events = _load_events(lakehouse_fixture_path)
    code_gate_ev = next(
        ev
        for ev in lh_events
        if ev["type"] == "CUSTOM" and ev["value"].get("artifact_type") == "code_gate"
    )
    code_gate_ev["value"]["payload"]["code_text"] = (
        code_gate_ev["value"]["payload"]["code_text"]
        + f"\n-- Ratio {ratio_text}\nSELECT '{compact_json}' AS summary_json;\n"
    )
    lh_trace = _write_events(tmp_path / "compact_json_code_gate.gbx.ndjson", lh_events)
    lh_report = validator.validate_report(lh_trace)
    assert lh_report.passed is True
    assert lh_report.issues == ()
    assert lh_report.receipt is not None

    # 3. Malformed JSON line still triggers raw-line fallback secret scanning.
    fake_pat = "dapi" + "fedcba9876543210fedcba98"
    broken_trace = tmp_path / "malformed_with_secret.gbx.ndjson"
    broken_trace.write_text(f'{{"broken": "{fake_pat}"\n', encoding="utf-8")
    broken_report = validator.validate_report(broken_trace)
    assert broken_report.passed is False
    assert broken_report.receipt is None
    issue_codes = {issue.code for issue in broken_report.issues}
    assert "MALFORMED_JSON" in issue_codes
    assert "SECRET_LEAK_DETECTED" in issue_codes
    assert all(fake_pat not in issue.message for issue in broken_report.issues)

    # 4. Banned-port message never echoes credentials from a basic-auth URL.
    fake_pw = "s3cr3tPass" + "Word99"
    bad_url = "postgres://" + "svc:" + fake_pw + "@db.local:5432/app"
    pa_cred_events = _load_events(prior_auth_fixture_path)
    pa_cred_events[3]["value"]["dev_notes"] = f"connect={bad_url}"
    cred_trace = _write_events(tmp_path / "banned_port_cred.gbx.ndjson", pa_cred_events)
    cred_report = validator.validate_report(cred_trace)
    assert cred_report.passed is False
    assert any(issue.code == "BANNED_LEGACY_PORT" for issue in cred_report.issues)
    assert all(fake_pw not in issue.message for issue in cred_report.issues)


def test_rfc6902_wire_alias_from_path_rejected_in_state_delta_and_json_state(
    prior_auth_fixture_path: Path,
    tmp_path: Path,
) -> None:
    validator = TraceValidator()

    # Case 1: STATE_DELTA.delta contains 'from_path'.
    events_delta = _load_events(prior_auth_fixture_path)
    delta_ev = next(ev for ev in events_delta if ev["type"] == "STATE_DELTA")
    delta_ev["delta"].append({"op": "copy", "from_path": "/iteration", "path": "/iter_copy"})
    delta_trace = _write_events(tmp_path / "bad_delta.gbx.ndjson", events_delta)
    report_delta = validator.validate_report(delta_trace)
    assert report_delta.receipt is None
    assert any(issue.code == "RFC6902_WIRE_ALIAS" for issue in report_delta.issues)

    # Case 2: JsonStateArtifact.patch_rfc6902 contains 'from_path'.
    events_state = _load_events(prior_auth_fixture_path)
    state_ev = next(
        ev
        for ev in events_state
        if ev["type"] == "CUSTOM" and ev["value"].get("artifact_type") == "json_state"
    )
    state_ev["value"]["payload"]["patch_rfc6902"].append(
        {"op": "copy", "from_path": "/iteration", "path": "/iter_copy"}
    )
    state_trace = _write_events(tmp_path / "bad_json_state.gbx.ndjson", events_state)
    report_state = validator.validate_report(state_trace)
    assert report_state.receipt is None
    assert any(issue.code == "RFC6902_WIRE_ALIAS" for issue in report_state.issues)


def test_schema_metadata_lineage_and_custom_name_structural_errors(
    prior_auth_fixture_path: Path,
    tmp_path: Path,
) -> None:
    validator = TraceValidator()

    # 1. AGUI_SCHEMA_ERROR
    events = _load_events(prior_auth_fixture_path)
    events[0]["type"] = "NOT_A_REAL_AGUI_EVENT"
    rep = validator.validate_report(_write_events(tmp_path / "bad_agui.gbx.ndjson", events))
    assert rep.receipt is None
    assert any(i.code == "AGUI_SCHEMA_ERROR" for i in rep.issues)

    # 2. METADATA_SCHEMA_ERROR (missing metadata['glassbox'])
    events = _load_events(prior_auth_fixture_path)
    events[0]["metadata"] = {}
    rep = validator.validate_report(_write_events(tmp_path / "bad_meta.gbx.ndjson", events))
    assert rep.receipt is None
    assert any(i.code == "METADATA_SCHEMA_ERROR" for i in rep.issues)

    # 3. LINEAGE_KEY_CONFLICT
    events = _load_events(prior_auth_fixture_path)
    events[1]["metadata"]["glassbox"]["lineage_keys"]["patient_id"] = "syn-p-99999"
    rep = validator.validate_report(_write_events(tmp_path / "bad_lineage.gbx.ndjson", events))
    assert rep.receipt is None
    assert any(i.code == "LINEAGE_KEY_CONFLICT" for i in rep.issues)

    # 4. CUSTOM_PAYLOAD_SCHEMA_ERROR
    events = _load_events(prior_auth_fixture_path)
    events[1]["value"] = {"event_name": "glassbox.unknown.event"}
    rep = validator.validate_report(_write_events(tmp_path / "bad_custom.gbx.ndjson", events))
    assert rep.receipt is None
    assert any(i.code == "CUSTOM_PAYLOAD_SCHEMA_ERROR" for i in rep.issues)

    # 5. CUSTOM_EVENT_NAME_MISMATCH
    events = _load_events(prior_auth_fixture_path)
    events[1]["name"] = "glassbox.origin.manifest"
    rep = validator.validate_report(_write_events(tmp_path / "bad_name.gbx.ndjson", events))
    assert rep.receipt is None
    assert any(i.code == "CUSTOM_EVENT_NAME_MISMATCH" for i in rep.issues)


def test_policy_failures_produce_failing_receipt_without_leaking_raw_values(
    prior_auth_fixture_path: Path,
    tmp_path: Path,
) -> None:
    validator = TraceValidator()

    # 1. Missing origin manifest -> is_synthetic_verified=False
    events_no_origin = [
        ev
        for ev in _load_events(prior_auth_fixture_path)
        if not (ev["type"] == "CUSTOM" and ev["name"] == "glassbox.origin.manifest")
    ]
    rep = validator.validate_report(
        _write_events(tmp_path / "no_origin.gbx.ndjson", events_no_origin)
    )
    assert rep.receipt is not None
    assert rep.receipt.is_synthetic_verified is False
    assert rep.receipt.passed is False
    assert any(i.code == "MISSING_ORIGIN_MANIFEST" for i in rep.issues)

    # 2. is_synthetic=False -> is_synthetic_verified=False
    events_not_syn = _load_events(prior_auth_fixture_path)
    events_not_syn[2]["value"]["manifest"]["zero_phi_attestation"]["is_synthetic"] = False
    rep = validator.validate_report(_write_events(tmp_path / "not_syn.gbx.ndjson", events_not_syn))
    assert rep.receipt is not None
    assert rep.receipt.is_synthetic_verified is False
    assert rep.receipt.passed is False
    assert any(i.code == "SYNTHETIC_ATTESTATION_FAILED" for i in rep.issues)

    # 3. Secret leak -> zero_secret_violations=False (no raw secret echoed in issues)
    fake_pat = "dapi" + "0123456789abcdef01234567"
    events_secret = _load_events(prior_auth_fixture_path)
    events_secret[3]["value"]["dev_notes"] = f"token={fake_pat}"
    rep = validator.validate_report(
        _write_events(tmp_path / "secret_leak.gbx.ndjson", events_secret)
    )
    assert rep.receipt is not None
    assert rep.receipt.zero_secret_violations is False
    assert rep.receipt.passed is False
    assert any(i.code == "SECRET_LEAK_DETECTED" for i in rep.issues)
    assert all(fake_pat not in i.message for i in rep.issues)

    # 3b. Sensitive dict key leak inside RunFinishedEvent.result -> zero_secret_violations=False
    opaque_secret = "opaque_header_" + "token_999"
    events_hdr = _load_events(prior_auth_fixture_path)
    events_hdr[-1]["result"]["Authorization"] = opaque_secret
    rep = validator.validate_report(
        _write_events(tmp_path / "header_secret_leak.gbx.ndjson", events_hdr)
    )
    assert rep.receipt is not None
    assert rep.receipt.zero_secret_violations is False
    assert rep.receipt.passed is False
    assert any(i.code == "SECRET_LEAK_DETECTED" for i in rep.issues)
    assert all(opaque_secret not in i.message for i in rep.issues)

    # 2b. Emitted SourceManifestArtifact with is_synthetic=False overrides passing origin manifest
    events_emitted_not_syn = _load_events(prior_auth_fixture_path)
    events_emitted_not_syn[3]["value"]["payload"]["zero_phi_attestation"]["is_synthetic"] = False
    rep = validator.validate_report(
        _write_events(tmp_path / "emitted_not_syn.gbx.ndjson", events_emitted_not_syn)
    )
    assert rep.receipt is not None
    assert rep.receipt.is_synthetic_verified is False
    assert rep.receipt.passed is False
    assert any(i.code == "SYNTHETIC_ATTESTATION_FAILED" for i in rep.issues)

    # 4. Host path leak -> zero_host_path_leaks=False
    fake_path = "/" + "Users" + "/alice/private.txt"
    events_path = _load_events(prior_auth_fixture_path)
    events_path[3]["value"]["dev_notes"] = f"saved to {fake_path}"
    rep = validator.validate_report(_write_events(tmp_path / "path_leak.gbx.ndjson", events_path))
    assert rep.receipt is not None
    assert rep.receipt.zero_host_path_leaks is False
    assert rep.receipt.passed is False
    assert any(i.code == "HOST_PATH_LEAK_DETECTED" for i in rep.issues)
    assert all(fake_path not in i.message for i in rep.issues)

    # 5. PHI leak -> is_synthetic_verified=False
    fake_ssn = "123" + "-" + "45" + "-" + "6789"
    events_phi = _load_events(prior_auth_fixture_path)
    events_phi[3]["value"]["dev_notes"] = f"leaked {fake_ssn}"
    rep = validator.validate_report(_write_events(tmp_path / "phi_leak.gbx.ndjson", events_phi))
    assert rep.receipt is not None
    assert rep.receipt.is_synthetic_verified is False
    assert rep.receipt.passed is False
    assert any(i.code == "PHI_LEAK_DETECTED" for i in rep.issues)
    assert all(fake_ssn not in i.message for i in rep.issues)


def test_over_2mb_budget_and_custom_budget_handling(
    prior_auth_fixture_path: Path,
    tmp_path: Path,
) -> None:
    base_events = _load_events(prior_auth_fixture_path)

    # Tighter custom max_bundle_bytes (< MAX_BUNDLE_BYTES) reports clean structural error.
    small_trace = _write_events(tmp_path / "small.gbx.ndjson", base_events)
    tight_validator = TraceValidator(max_bundle_bytes=1024)
    tight_report = tight_validator.validate_report(small_trace)
    assert tight_report.passed is False
    assert tight_report.receipt is None
    assert any(i.code == "BUNDLE_BUDGET_EXCEEDED" for i in tight_report.issues)
    with pytest.raises(TraceValidationError):
        tight_validator.validate_ndjson(small_trace)

    # Actual > 2 MB trace produces C8 receipt with within_2mb_budget=False, passed=False.
    bloated_events = _load_events(prior_auth_fixture_path)
    bloated_events[3]["value"]["dev_notes"] = "A" * (MAX_BUNDLE_BYTES + 1024)
    big_trace = _write_events(tmp_path / "over_2mb.gbx.ndjson", bloated_events)
    assert big_trace.stat().st_size > MAX_BUNDLE_BYTES

    fixed_time = datetime(2026, 12, 23, 18, 30, 0, tzinfo=UTC)
    default_validator = TraceValidator(clock=lambda: fixed_time)
    big_report = default_validator.validate_report(big_trace)
    assert big_report.receipt is not None
    assert big_report.receipt.within_2mb_budget is False
    assert big_report.receipt.passed is False
    assert big_report.receipt.is_synthetic_verified is True
    assert big_report.receipt.zero_secret_violations is True
    assert big_report.receipt.zero_host_path_leaks is True
    assert big_report.receipt.trace_path == "over_2mb.gbx.ndjson"
    assert any(i.code == "BUNDLE_SIZE_EXCEEDED" for i in big_report.issues)
    assert default_validator.validate_ndjson(big_trace) == big_report.receipt

    # Live default clock returns UTC timezone-aware timestamp; naive clock is rejected.
    live_receipt = TraceValidator().validate_ndjson(small_trace)
    assert live_receipt.validated_at is not None
    assert live_receipt.validated_at.tzinfo == UTC
    assert live_receipt.trace_path == "small.gbx.ndjson"

    naive_validator = TraceValidator(clock=lambda: datetime(2026, 12, 23, 12, 0, 0))
    with pytest.raises(ValueError, match="timezone-aware"):
        naive_validator.validate_report(small_trace)
