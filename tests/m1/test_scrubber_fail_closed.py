"""Fail-closed unit tests for PhiSecretScrubber (M1)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from src.contracts.protocols import ScrubberProtocol
from src.sdk.scrubber import (
    PhiSecretScrubber,
    ScrubCategory,
    ScrubFinding,
    ScrubViolationError,
)


def _dyn_pat() -> str:
    return "dapi" + "0123456789abcdef01234567"


def _dyn_bearer() -> str:
    return "Bearer " + "synthetic_tok_" + "1234567890"


def _dyn_jwt() -> str:
    return (
        "eyJhbGciOiJIUzI1NiJ9"
        + "."
        + "eyJzdWIiOiIxMjM0NTY3ODkwIn0"
        + "."
        + "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
    )


def _dyn_sk_key() -> str:
    return "sk-proj-" + "syntheticKey0123456789abcd"


def _dyn_google_key() -> str:
    return "AIza" + "SySyntheticKey0123456789abcdef01234"


def _dyn_basic_auth() -> str:
    return "https://" + "svc:" + "s3cr3tPass" + "@db.internal.local/query"


def _dyn_macos_path() -> str:
    return "/" + "Users" + "/alice/trace.txt"


def _dyn_linux_path() -> str:
    return "/" + "home" + "/bob/.config/trace.log"


def _dyn_win_path() -> str:
    return "C:\\" + "Users" + "\\carol\\trace.txt"


def _dyn_ssn() -> str:
    return "123" + "-" + "45" + "-" + "6789"


def _dyn_mrn() -> str:
    return "MRN" + ": " + "98765432"


def _dyn_email() -> str:
    return "patient.doe" + "@" + "clinic.example.org"


def _dyn_phone() -> str:
    return "+1-" + "555" + "-123" + "-4567"


def test_scrubber_implements_protocol() -> None:
    scrubber = PhiSecretScrubber()
    assert isinstance(scrubber, ScrubberProtocol)
    proto_ref: ScrubberProtocol = scrubber
    clean = proto_ref.scrub_and_validate({"status": "ok", "patient_id": "syn-p-00412"}, strict=True)
    assert clean == {"status": "ok", "patient_id": "syn-p-00412"}


@pytest.mark.parametrize(
    ("raw_value", "expected_category", "expected_rule", "expected_marker"),
    [
        (_dyn_pat(), ScrubCategory.SECRET, "pat", "[REDACTED:PAT]"),
        (_dyn_bearer(), ScrubCategory.SECRET, "bearer_token", "[REDACTED:BEARER]"),
        (
            "bearer " + "AbCdEfGhIjKlMnOp+/=~.-",
            ScrubCategory.SECRET,
            "bearer_token",
            "[REDACTED:BEARER]",
        ),
        (_dyn_jwt(), ScrubCategory.SECRET, "jwt", "[REDACTED:JWT]"),
        (_dyn_sk_key(), ScrubCategory.SECRET, "api_key", "[REDACTED:API_KEY]"),
        (_dyn_google_key(), ScrubCategory.SECRET, "api_key", "[REDACTED:API_KEY]"),
        (_dyn_basic_auth(), ScrubCategory.SECRET, "basic_auth_url", "[REDACTED:BASIC_AUTH]"),
        (
            "X-Forwarded-Access-Token: " + "opaque_tok_9876",
            ScrubCategory.SECRET,
            "auth_header",
            "[REDACTED:AUTH_HEADER]",
        ),
        (
            "Authorization: Basic " + "dXNlcjpwYXNz",
            ScrubCategory.SECRET,
            "auth_header",
            "[REDACTED:AUTH_HEADER]",
        ),
        (
            "x-api-key=" + "custom_secret_value",
            ScrubCategory.SECRET,
            "auth_header",
            "[REDACTED:AUTH_HEADER]",
        ),
        (_dyn_macos_path(), ScrubCategory.HOST_PATH, "host_path", "[REDACTED:HOST_PATH]"),
        ("/" + "Users" + "/alice", ScrubCategory.HOST_PATH, "host_path", "[REDACTED:HOST_PATH]"),
        (_dyn_linux_path(), ScrubCategory.HOST_PATH, "host_path", "[REDACTED:HOST_PATH]"),
        (_dyn_win_path(), ScrubCategory.HOST_PATH, "host_path", "[REDACTED:HOST_PATH]"),
        (_dyn_ssn(), ScrubCategory.PHI, "phi_ssn", "[REDACTED:PHI_SSN]"),
        (_dyn_mrn(), ScrubCategory.PHI, "phi_mrn", "[REDACTED:PHI_MRN]"),
        ("mrn#" + "A12345", ScrubCategory.PHI, "phi_mrn", "[REDACTED:PHI_MRN]"),
        (_dyn_email(), ScrubCategory.PHI, "phi_email", "[REDACTED:PHI_EMAIL]"),
        (_dyn_phone(), ScrubCategory.PHI, "phi_phone", "[REDACTED:PHI_PHONE]"),
        ("(555) " + "123-4567", ScrubCategory.PHI, "phi_phone", "[REDACTED:PHI_PHONE]"),
    ],
)
def test_all_11_rules_strict_fail_closed_and_deterministic_redaction(
    raw_value: str,
    expected_category: ScrubCategory,
    expected_rule: str,
    expected_marker: str,
) -> None:
    scrubber = PhiSecretScrubber()
    payload: dict[str, Any] = {"nested": {"note": f"prefix {raw_value} suffix"}}
    snapshot = copy.deepcopy(payload)

    with pytest.raises(ScrubViolationError) as exc_info:
        scrubber.scrub_and_validate(payload, strict=True)

    err = exc_info.value
    assert any(
        f.category == expected_category
        and f.rule_name == expected_rule
        and f.json_path == "$.nested.note"
        for f in err.findings
    )
    # Fail-closed error message must NEVER echo raw secret/PHI/host-path strings.
    assert raw_value not in str(err)
    assert payload == snapshot

    scrubbed, findings = scrubber.scrub_with_findings(payload, strict=False)
    assert payload == snapshot
    assert scrubbed is not payload
    assert expected_marker in scrubbed["nested"]["note"]
    assert raw_value not in scrubbed["nested"]["note"]
    assert any(f.rule_name == expected_rule for f in findings)

    # Idempotency: re-validating redacted output in strict=True must pass cleanly.
    revalidated = scrubber.scrub_and_validate(scrubbed, strict=True)
    assert revalidated == scrubbed


def test_basic_auth_url_does_not_false_positive_as_phi_email() -> None:
    scrubber = PhiSecretScrubber()
    findings = scrubber.scan_raw_text(_dyn_basic_auth())
    assert [f.rule_name for f in findings] == ["basic_auth_url"]
    assert [f.category for f in findings] == [ScrubCategory.SECRET]


@pytest.mark.parametrize(
    "header_key",
    [
        "x-forwarded-access-token",
        "X-Forwarded-Access-Token",
        "authorization",
        "Authorization",
        "x-api-key",
        "api_key",
        "access_token",
        "client_secret",
        "refresh_token",
        "id_token",
        "password",
        "passwd",
        "secret_key",
        "databricks_token",
    ],
)
def test_sensitive_dict_keys_blocked_and_redacted(header_key: str) -> None:
    scrubber = PhiSecretScrubber()
    raw_secret = "opaque_secret_" + "value_42"
    payload = {"headers": {header_key: raw_secret}}

    with pytest.raises(ScrubViolationError) as exc_info:
        scrubber.scrub_and_validate(payload, strict=True)

    assert exc_info.value.findings == (
        ScrubFinding(
            category=ScrubCategory.SECRET,
            rule_name="auth_header",
            json_path=f"$.headers.{header_key}",
        ),
    )
    assert raw_secret not in str(exc_info.value)

    scrubbed = scrubber.scrub_and_validate(payload, strict=False)
    assert scrubbed["headers"][header_key] == "[REDACTED:AUTH_HEADER]"
    # Already-redacted value and empty/non-string values pass cleanly.
    assert scrubber.scrub_and_validate(scrubbed, strict=True) == scrubbed
    assert scrubber.scan_payload({header_key: ""}) == []
    assert scrubber.scan_payload({header_key: None}) == []
    assert scrubber.scan_payload({header_key: True}) == []


def test_safe_contract_keys_never_flagged() -> None:
    scrubber = PhiSecretScrubber()
    payload = {
        "access_context": {
            "auth_mode": "obo_rls",
            "principal_label": "clinical_reviewer_demo",
            "allowed_scopes": ["prior_auth:read"],
            "masked_columns": ["synthetic_ssn", "exact_birth_date"],
            "has_token_present": True,
            "fail_closed_enforced": True,
        },
        "detail": "phi-scrub-v2.1 verified 0 raw SSN/MRN/DOB leaks across 2 notes.",
        "dqd": "Zero real SSN / MRN pattern matches",
        "gate": "Prior Authorization Clinical Review Gate",
    }
    assert scrubber.scan_payload(payload) == []
    assert scrubber.scrub_and_validate(payload, strict=True) == payload


def test_nul_bytes_flagged_in_values_keys_and_raw_text() -> None:
    scrubber = PhiSecretScrubber()

    raw_findings = scrubber.scan_raw_text("clean\x00suffix", json_path="line:4")
    assert raw_findings == [
        ScrubFinding(category=ScrubCategory.SECRET, rule_name="nul_byte", json_path="line:4")
    ]

    payload = {"field": "abc\x00def"}
    with pytest.raises(ScrubViolationError) as exc_info:
        scrubber.scrub_and_validate(payload, strict=True)
    assert exc_info.value.findings[0].rule_name == "nul_byte"
    assert exc_info.value.findings[0].category == ScrubCategory.SECRET

    scrubbed = scrubber.scrub_and_validate(payload, strict=False)
    assert "\x00" not in scrubbed["field"]
    assert "[REDACTED:AUTH_HEADER]" in scrubbed["field"]


def test_recursive_dict_list_tuple_and_dict_key_scanning() -> None:
    scrubber = PhiSecretScrubber()
    secret_key = _dyn_pat()
    host_path = _dyn_macos_path()
    ssn = _dyn_ssn()
    payload: dict[str, Any] = {
        secret_key: "value",
        "items": [
            {"nested_tuple": ("safe", host_path, (ssn,))},
        ],
    }

    with pytest.raises(ScrubViolationError) as exc_info:
        scrubber.scrub_and_validate(payload, strict=True)

    err_text = str(exc_info.value)
    assert secret_key not in err_text
    assert host_path not in err_text
    assert ssn not in err_text
    rules = {f.rule_name for f in exc_info.value.findings}
    assert rules == {"pat", "host_path", "phi_ssn"}

    scrubbed, _ = scrubber.scrub_with_findings(payload, strict=False)
    assert "[REDACTED:PAT]" in scrubbed
    assert secret_key not in scrubbed
    assert isinstance(scrubbed["items"][0]["nested_tuple"], tuple)
    assert scrubbed["items"][0]["nested_tuple"] == (
        "safe",
        "[REDACTED:HOST_PATH]",
        ("[REDACTED:PHI_SSN]",),
    )
    assert scrubber.scrub_and_validate(scrubbed, strict=True) == scrubbed


def test_scan_raw_text_detects_json_escaped_windows_path() -> None:
    scrubber = PhiSecretScrubber()
    raw_line = json.dumps({"path": _dyn_win_path()})
    findings = scrubber.scan_raw_text(raw_line, json_path="line:1")
    assert any(
        f.category == ScrubCategory.HOST_PATH and f.rule_name == "host_path" for f in findings
    )


def test_non_dict_payload_raises_type_error() -> None:
    scrubber = PhiSecretScrubber()
    with pytest.raises(TypeError):
        scrubber.scrub_with_findings(["not", "a", "dict"])  # type: ignore[arg-type]


def test_h02_non_str_dict_keys_zero_echo_and_scrubbed() -> None:
    scrubber = PhiSecretScrubber()
    fake_pat = _dyn_pat()
    fake_path = _dyn_macos_path()
    fake_ssn = _dyn_ssn()

    tuple_key = (fake_pat, fake_path)
    bytes_key = fake_pat.encode("utf-8")
    path_key = Path(fake_path)
    payload: dict[Any, Any] = {
        tuple_key: fake_ssn,
        bytes_key: "clean_value",
        path_key: "clean_path_value",
    }

    with pytest.raises(ScrubViolationError) as exc_info:
        scrubber.scrub_and_validate(payload, strict=True)

    err_text = str(exc_info.value)
    assert fake_pat not in err_text
    assert fake_path not in err_text
    assert fake_ssn not in err_text
    assert "<non_str_key:tuple>" in err_text
    assert "<non_str_key:bytes>" in err_text
    assert any(f.rule_name == "pat" for f in exc_info.value.findings)
    assert any(f.rule_name == "host_path" for f in exc_info.value.findings)
    assert any(f.rule_name == "phi_ssn" for f in exc_info.value.findings)

    scrubbed, findings = scrubber.scrub_with_findings(payload, strict=False)
    assert findings
    assert tuple_key not in scrubbed
    assert bytes_key not in scrubbed
    assert path_key not in scrubbed
    assert ("[REDACTED:PAT]", "[REDACTED:HOST_PATH]") in scrubbed
    assert scrubbed[("[REDACTED:PAT]", "[REDACTED:HOST_PATH]")] == "[REDACTED:PHI_SSN]"
    assert b"[REDACTED:PAT]" in scrubbed
    assert "[REDACTED:HOST_PATH]" in scrubbed
    assert scrubber.scrub_and_validate(scrubbed, strict=True) == scrubbed


def test_h02_extended_python_types_pathlike_bytes_sets_and_mapping_proxy() -> None:
    scrubber = PhiSecretScrubber()
    fake_pat = _dyn_pat()
    fake_path = _dyn_macos_path()
    fake_ssn = _dyn_ssn()
    fake_email = _dyn_email()

    class _CustomPathLike:
        def __init__(self, value: str) -> None:
            self._value = value

        def __fspath__(self) -> str:
            return self._value

    payload: dict[str, Any] = {
        "path_obj": Path(fake_path),
        "custom_path": _CustomPathLike(fake_path),
        "clean_path": Path("fixtures/prior_auth_golden.gbx.ndjson"),
        "raw_bytes": f"tok={fake_pat}".encode(),
        "raw_bytearray": bytearray(f"ssn={fake_ssn}".encode()),
        "raw_memoryview": memoryview(f"path={fake_path}".encode()),
        "tag_set": {"safe_tag", fake_ssn},
        "frozen_tags": frozenset({"safe_frozen", fake_email}),
        "proxy": MappingProxyType(
            {
                "nested_secret": fake_pat,
                "inner_proxy": MappingProxyType({"inner_ssn": fake_ssn}),
            }
        ),
    }

    with pytest.raises(ScrubViolationError) as exc_info:
        scrubber.scrub_and_validate(payload, strict=True)

    err_text = str(exc_info.value)
    for raw in (fake_pat, fake_path, fake_ssn, fake_email):
        assert raw not in err_text
    found_rules = {f.rule_name for f in exc_info.value.findings}
    assert {"pat", "host_path", "phi_ssn", "phi_email"} <= found_rules

    scrubbed, _ = scrubber.scrub_with_findings(payload, strict=False)
    assert scrubbed["path_obj"] == "[REDACTED:HOST_PATH]"
    assert scrubbed["custom_path"] == "[REDACTED:HOST_PATH]"
    assert scrubbed["clean_path"] == Path("fixtures/prior_auth_golden.gbx.ndjson")
    assert scrubbed["raw_bytes"] == b"tok=[REDACTED:PAT]"
    assert isinstance(scrubbed["raw_bytearray"], bytearray)
    assert bytes(scrubbed["raw_bytearray"]) == b"ssn=[REDACTED:PHI_SSN]"
    assert scrubbed["raw_memoryview"] == b"path=[REDACTED:HOST_PATH]"
    assert isinstance(scrubbed["tag_set"], set)
    assert scrubbed["tag_set"] == {"safe_tag", "[REDACTED:PHI_SSN]"}
    assert isinstance(scrubbed["frozen_tags"], frozenset)
    assert scrubbed["frozen_tags"] == frozenset({"safe_frozen", "[REDACTED:PHI_EMAIL]"})
    assert isinstance(scrubbed["proxy"], dict)
    assert scrubbed["proxy"] == {
        "nested_secret": "[REDACTED:PAT]",
        "inner_proxy": {"inner_ssn": "[REDACTED:PHI_SSN]"},
    }

    # Top-level MappingProxyType is also supported directly by scan_payload / scrub_with_findings.
    top_proxy = MappingProxyType({"secret": fake_pat})
    top_findings = scrubber.scan_payload(top_proxy)
    assert [f.rule_name for f in top_findings] == ["pat"]

    # Idempotency check on scrubbed output.
    assert scrubber.scrub_and_validate(scrubbed, strict=True) == scrubbed


def test_h02_multi_value_and_nested_sensitive_header_containers_blocked_and_redacted() -> None:
    scrubber = PhiSecretScrubber()
    opaque_list_tok = "opaque_token" + "_list_01"
    opaque_tuple_tok = "opaque_token" + "_tuple_02"
    opaque_set_tok = "opaque_token" + "_set_03"
    opaque_frozen_tok = "opaque_token" + "_frozen_04"
    opaque_nested_tok = "opaque_token" + "_nested_05"

    payload: dict[str, Any] = {
        "X-Forwarded-Access-Token": [opaque_list_tok],
        "Authorization": (opaque_tuple_tok,),
        "x-api-key": {opaque_set_tok},
        "client_secret": frozenset({opaque_frozen_tok}),
        "password": MappingProxyType({"raw": [opaque_nested_tok], "empty": ""}),
    }

    with pytest.raises(ScrubViolationError) as exc_info:
        scrubber.scrub_and_validate(payload, strict=True)

    err_text = str(exc_info.value)
    for tok in (
        opaque_list_tok,
        opaque_tuple_tok,
        opaque_set_tok,
        opaque_frozen_tok,
        opaque_nested_tok,
    ):
        assert tok not in err_text
    assert len(exc_info.value.findings) == 5
    assert all(
        f.category == ScrubCategory.SECRET and f.rule_name == "auth_header"
        for f in exc_info.value.findings
    )

    scrubbed = scrubber.scrub_and_validate(payload, strict=False)
    assert scrubbed["X-Forwarded-Access-Token"] == ["[REDACTED:AUTH_HEADER]"]
    assert scrubbed["Authorization"] == ("[REDACTED:AUTH_HEADER]",)
    assert scrubbed["x-api-key"] == {"[REDACTED:AUTH_HEADER]"}
    assert scrubbed["client_secret"] == frozenset({"[REDACTED:AUTH_HEADER]"})
    assert scrubbed["password"] == {"raw": ["[REDACTED:AUTH_HEADER]"], "empty": ""}

    # Already-redacted multi-value headers and empty containers re-validate cleanly.
    assert scrubber.scrub_and_validate(scrubbed, strict=True) == scrubbed
    assert scrubber.scan_payload({"X-Forwarded-Access-Token": []}) == []


def test_zero_false_positives_on_both_golden_fixtures(
    prior_auth_fixture_path: Path,
    lakehouse_fixture_path: Path,
) -> None:
    scrubber = PhiSecretScrubber()
    for fixture_path in (prior_auth_fixture_path, lakehouse_fixture_path):
        lines = [ln for ln in fixture_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        assert lines
        for line_no, line in enumerate(lines, start=1):
            raw_findings = scrubber.scan_raw_text(line, json_path=f"{fixture_path.name}:{line_no}")
            assert raw_findings == [], f"Raw false positive on {fixture_path.name}:{line_no}"
            parsed = json.loads(line)
            assert isinstance(parsed, dict)
            payload_findings = scrubber.scan_payload(parsed)
            assert payload_findings == [], (
                f"Payload false positive on {fixture_path.name}:{line_no}"
            )
            assert scrubber.scrub_and_validate(parsed, strict=True) == parsed
