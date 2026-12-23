"""Unit and CLI tests for `glassbox validate`, `glassbox doctor`, and `--version` (M1)."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import re
import socket
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from src.cli import app
from src.cli.doctor_cmd import CheckStatus
from src.cli.validate_cmd import expand_trace_paths
from src.contracts.schemas import SCHEMA_VERSION, TraceBundleReceipt

ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
RUNNER = CliRunner()


def _load_ndjson(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _write_ndjson(path: Path, events: list[dict[str, Any]]) -> Path:
    payload = "".join(json.dumps(ev, separators=(",", ":")) + "\n" for ev in events)
    path.write_text(payload, encoding="utf-8")
    return path


class _DummySocket:
    """Context manager simulating an already-bound loopback port."""

    def __enter__(self) -> _DummySocket:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


def _mock_port_free(monkeypatch: pytest.MonkeyPatch) -> None:
    def _refuse(*_args: object, **_kwargs: object) -> object:
        raise ConnectionRefusedError("port is free")

    monkeypatch.setattr(socket, "create_connection", _refuse)


def _mock_port_in_use(monkeypatch: pytest.MonkeyPatch) -> None:
    def _connect(*_args: object, **_kwargs: object) -> _DummySocket:
        return _DummySocket()

    monkeypatch.setattr(socket, "create_connection", _connect)


def _clear_glassbox_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "GLASSBOX_HOST",
        "GLASSBOX_PORT",
        "GLASSBOX_MLFLOW_URI",
        "GLASSBOX_PHOENIX_URI",
        "GLASSBOX_MAX_BUNDLE_BYTES",
        "GLASSBOX_MAX_SAMPLE_ROWS",
    ):
        monkeypatch.delenv(var, raising=False)


# ---------------------------------------------------------------------------
# Version & root CLI
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("flag", ["--version", "-V"])
def test_cli_version_flag(flag: str) -> None:
    result = RUNNER.invoke(app, [flag])
    assert result.exit_code == 0
    assert "glassbox-flow" in result.stdout
    assert SCHEMA_VERSION in result.stdout


# ---------------------------------------------------------------------------
# `glassbox validate`
# ---------------------------------------------------------------------------


def test_validate_single_golden_fixture_json_and_rich(prior_auth_fixture_path: Path) -> None:
    json_res = RUNNER.invoke(app, ["validate", str(prior_auth_fixture_path), "--json"])
    assert json_res.exit_code == 0
    assert not ANSI_ESCAPE_RE.search(json_res.stdout)

    payload = json.loads(json_res.stdout)
    receipt = TraceBundleReceipt.model_validate(payload)
    assert receipt.passed is True
    assert receipt.within_2mb_budget is True
    assert receipt.is_synthetic_verified is True
    assert receipt.zero_secret_violations is True
    assert receipt.zero_host_path_leaks is True

    rich_res = RUNNER.invoke(
        app,
        ["validate", str(prior_auth_fixture_path)],
        env={"COLUMNS": "140"},
    )
    assert rich_res.exit_code == 0
    assert "PASS" in rich_res.stdout
    assert prior_auth_fixture_path.name in rich_res.stdout


def test_validate_multi_path_and_quoted_glob(
    prior_auth_fixture_path: Path,
    lakehouse_fixture_path: Path,
) -> None:
    multi_json = RUNNER.invoke(
        app,
        ["validate", str(prior_auth_fixture_path), str(lakehouse_fixture_path), "--json"],
    )
    assert multi_json.exit_code == 0
    assert not ANSI_ESCAPE_RE.search(multi_json.stdout)
    multi_data = json.loads(multi_json.stdout)
    assert multi_data["passed"] is True
    assert len(multi_data["results"]) == 2
    for item in multi_data["results"]:
        receipt = TraceBundleReceipt.model_validate(item)
        assert receipt.passed is True

    glob_pattern = "fixtures/*.gbx.ndjson"
    glob_json = RUNNER.invoke(app, ["validate", glob_pattern, "--json"])
    assert glob_json.exit_code == 0
    assert not ANSI_ESCAPE_RE.search(glob_json.stdout)
    glob_data = json.loads(glob_json.stdout)
    assert glob_data["passed"] is True
    assert len(glob_data["results"]) == 2
    trace_paths = [item["trace_path"] for item in glob_data["results"]]
    assert trace_paths == sorted(trace_paths)

    glob_rich = RUNNER.invoke(app, ["validate", glob_pattern], env={"COLUMNS": "140"})
    assert glob_rich.exit_code == 0
    assert "PASS" in glob_rich.stdout
    assert "lakehouse_golden.gbx.ndjson" in glob_rich.stdout
    assert "prior_auth_golden.gbx.ndjson" in glob_rich.stdout


def test_expand_trace_paths_deduplicates_preserving_order(
    prior_auth_fixture_path: Path,
    lakehouse_fixture_path: Path,
) -> None:
    resolved, missing = expand_trace_paths(
        [
            str(prior_auth_fixture_path),
            str(lakehouse_fixture_path),
            str(prior_auth_fixture_path),
        ]
    )
    assert missing == []
    assert [path.name for path in resolved] == [
        prior_auth_fixture_path.name,
        lakehouse_fixture_path.name,
    ]


def test_validate_failing_policy_missing_origin_manifest(
    prior_auth_fixture_path: Path,
    tmp_path: Path,
) -> None:
    events = [
        ev
        for ev in _load_ndjson(prior_auth_fixture_path)
        if not (ev.get("type") == "CUSTOM" and ev.get("name") == "glassbox.origin.manifest")
    ]
    bad_trace = _write_ndjson(tmp_path / "no_origin.gbx.ndjson", events)

    json_res = RUNNER.invoke(app, ["validate", str(bad_trace), "--json"])
    assert json_res.exit_code == 1
    assert not ANSI_ESCAPE_RE.search(json_res.stdout)
    receipt = TraceBundleReceipt.model_validate(json.loads(json_res.stdout))
    assert receipt.passed is False
    assert receipt.is_synthetic_verified is False

    rich_res = RUNNER.invoke(app, ["validate", str(bad_trace)])
    assert rich_res.exit_code == 1
    assert "FAIL" in rich_res.stdout
    assert "MISSING_ORIGIN_MANIFEST" in rich_res.stdout


def test_validate_failing_policy_synthetic_pat_leak(
    prior_auth_fixture_path: Path,
    tmp_path: Path,
) -> None:
    synthetic_pat = "dapi" + "0123456789abcdef01234567"
    events = _load_ndjson(prior_auth_fixture_path)
    events[3]["value"]["dev_notes"] = f"token={synthetic_pat}"

    leaky_trace = _write_ndjson(tmp_path / "pat_leak.gbx.ndjson", events)

    json_res = RUNNER.invoke(app, ["validate", str(leaky_trace), "--json"])
    assert json_res.exit_code == 1
    assert not ANSI_ESCAPE_RE.search(json_res.stdout)
    assert synthetic_pat not in json_res.stdout
    receipt = TraceBundleReceipt.model_validate(json.loads(json_res.stdout))
    assert receipt.passed is False
    assert receipt.zero_secret_violations is False

    rich_res = RUNNER.invoke(app, ["validate", str(leaky_trace)])
    assert rich_res.exit_code == 1
    assert synthetic_pat not in rich_res.stdout
    assert "SECRET_LEAK_DETECTED" in rich_res.stdout


def test_validate_structural_errors_malformed_and_empty(tmp_path: Path) -> None:
    malformed = tmp_path / "malformed.gbx.ndjson"
    malformed.write_text('{"type": "RUN_STARTED"\n', encoding="utf-8")

    mal_json = RUNNER.invoke(app, ["validate", str(malformed), "--json"])
    assert mal_json.exit_code == 1
    assert not ANSI_ESCAPE_RE.search(mal_json.stdout)
    mal_payload = json.loads(mal_json.stdout)
    assert mal_payload["passed"] is False
    assert mal_payload["trace_path"] == "malformed.gbx.ndjson"
    assert any(err["code"] == "MALFORMED_JSON" for err in mal_payload["errors"])

    mal_rich = RUNNER.invoke(app, ["validate", str(malformed)])
    assert mal_rich.exit_code == 1
    assert "FAIL" in mal_rich.stdout
    assert "MALFORMED_JSON" in mal_rich.stdout

    empty = tmp_path / "empty.gbx.ndjson"
    empty.write_text("\n   \n", encoding="utf-8")
    empty_json = RUNNER.invoke(app, ["validate", str(empty), "--json"])
    assert empty_json.exit_code == 1
    assert not ANSI_ESCAPE_RE.search(empty_json.stdout)
    empty_payload = json.loads(empty_json.stdout)
    assert empty_payload["passed"] is False
    assert empty_payload["trace_path"] == "empty.gbx.ndjson"
    assert any(err["code"] == "EMPTY_TRACE" for err in empty_payload["errors"])


def test_validate_multi_path_mixed_pass_and_fail_exits_1(
    prior_auth_fixture_path: Path,
    tmp_path: Path,
) -> None:
    empty = tmp_path / "empty_mixed.gbx.ndjson"
    empty.write_text("", encoding="utf-8")

    res = RUNNER.invoke(
        app,
        ["validate", str(prior_auth_fixture_path), str(empty), "--json"],
    )
    assert res.exit_code == 1
    assert not ANSI_ESCAPE_RE.search(res.stdout)
    payload = json.loads(res.stdout)
    assert payload["passed"] is False
    assert len(payload["results"]) == 2
    assert payload["results"][0]["passed"] is True
    assert payload["results"][1]["passed"] is False


def test_validate_missing_file_and_unmatched_glob_exit_2(tmp_path: Path) -> None:
    missing_file = str(tmp_path / "does_not_exist.gbx.ndjson")
    unmatched_glob = "fixtures/does_not_exist_*.gbx.ndjson"

    for arg in (missing_file, unmatched_glob):
        json_res = RUNNER.invoke(app, ["validate", arg, "--json"])
        assert json_res.exit_code == 2
        assert not ANSI_ESCAPE_RE.search(json_res.stdout)
        payload = json.loads(json_res.stdout)
        assert payload["passed"] is False
        assert isinstance(payload["errors"], list)
        assert len(payload["errors"]) == 1

        rich_res = RUNNER.invoke(app, ["validate", arg])
        assert rich_res.exit_code == 2


def test_l01_validate_exit_2_sanitizes_host_home_paths_in_json_and_stderr() -> None:
    home_prefix = "/" + "Users" + "/synthetic_alice"
    missing_home_file = home_prefix + "/private_traces/nonexistent.gbx.ndjson"
    unmatched_home_glob = home_prefix + "/private_traces/*.gbx.ndjson"

    for raw_arg in (missing_home_file, unmatched_home_glob):
        json_res = RUNNER.invoke(app, ["validate", raw_arg, "--json"])
        assert json_res.exit_code == 2
        assert not ANSI_ESCAPE_RE.search(json_res.stdout)
        assert home_prefix not in json_res.stdout
        assert home_prefix not in json_res.output
        payload = json.loads(json_res.stdout)
        assert payload["passed"] is False
        assert any("[REDACTED:HOST_PATH]" in err for err in payload["errors"])

        rich_res = RUNNER.invoke(app, ["validate", raw_arg])
        assert rich_res.exit_code == 2
        assert home_prefix not in rich_res.output
        assert "[REDACTED:HOST_PATH]" in rich_res.output


# ---------------------------------------------------------------------------
# `glassbox doctor`
# ---------------------------------------------------------------------------


def test_doctor_offline_json_and_rich(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_glassbox_env(monkeypatch)
    _mock_port_free(monkeypatch)

    json_res = RUNNER.invoke(app, ["doctor", "--offline", "--json"])
    assert json_res.exit_code == 0
    assert not ANSI_ESCAPE_RE.search(json_res.stdout)

    payload = json.loads(json_res.stdout)
    assert payload["passed"] is True
    assert payload["offline"] is True
    assert payload["strict"] is False
    by_name = {check["name"]: check for check in payload["checks"]}
    assert set(by_name) == {
        "python_runtime",
        "zero_jvm_env",
        "runtime_config_ports",
        "owned_port_8130",
        "telemetry_mlflow",
        "telemetry_phoenix",
    }
    for check in by_name.values():
        assert check["status"] == CheckStatus.PASS.value
    assert by_name["telemetry_mlflow"]["summary"] == "skipped (--offline)"
    assert by_name["telemetry_phoenix"]["summary"] == "skipped (--offline)"

    rich_res = RUNNER.invoke(app, ["doctor", "--offline"])
    assert rich_res.exit_code == 0
    assert "python_runtime" in rich_res.stdout
    assert "PASS" in rich_res.stdout


def test_doctor_telemetry_reachable_and_unreachable_strict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    _mock_port_free(monkeypatch)

    def _ok_get(url: str, **_kwargs: object) -> httpx.Response:
        return httpx.Response(200, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", _ok_get)
    ok_res = RUNNER.invoke(app, ["doctor", "--json"])
    assert ok_res.exit_code == 0
    assert not ANSI_ESCAPE_RE.search(ok_res.stdout)
    ok_data = json.loads(ok_res.stdout)
    assert ok_data["passed"] is True
    ok_checks = {c["name"]: c for c in ok_data["checks"]}
    assert ok_checks["telemetry_mlflow"]["status"] == "pass"
    assert ok_checks["telemetry_phoenix"]["status"] == "pass"

    def _fail_get(url: str, **_kwargs: object) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", _fail_get)

    warn_res = RUNNER.invoke(app, ["doctor", "--json"])
    assert warn_res.exit_code == 0
    warn_data = json.loads(warn_res.stdout)
    assert warn_data["passed"] is True
    warn_checks = {c["name"]: c for c in warn_data["checks"]}
    assert warn_checks["telemetry_mlflow"]["status"] == "warn"
    assert warn_checks["telemetry_phoenix"]["status"] == "warn"

    strict_res = RUNNER.invoke(app, ["doctor", "--strict", "--json"])
    assert strict_res.exit_code == 1
    strict_data = json.loads(strict_res.stdout)
    assert strict_data["passed"] is False
    assert strict_data["strict"] is True

    rich_warn_res = RUNNER.invoke(app, ["doctor"], env={"COLUMNS": "140"})
    assert rich_warn_res.exit_code == 0
    assert "WARN" in rich_warn_res.stdout
    assert "telemetry_mlflow" in rich_warn_res.stdout


def test_doctor_owned_port_free_vs_in_use(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_glassbox_env(monkeypatch)

    _mock_port_free(monkeypatch)
    free_res = RUNNER.invoke(app, ["doctor", "--offline", "--json"])
    assert free_res.exit_code == 0
    free_checks = {c["name"]: c for c in json.loads(free_res.stdout)["checks"]}
    assert free_checks["owned_port_8130"]["status"] == "pass"
    assert "free" in free_checks["owned_port_8130"]["summary"]

    _mock_port_in_use(monkeypatch)
    in_use_res = RUNNER.invoke(app, ["doctor", "--offline", "--json"])
    assert in_use_res.exit_code == 0
    in_use_data = json.loads(in_use_res.stdout)
    assert in_use_data["passed"] is True
    in_use_checks = {c["name"]: c for c in in_use_data["checks"]}
    assert in_use_checks["owned_port_8130"]["status"] == "warn"
    assert "in_use" in in_use_checks["owned_port_8130"]["summary"]


@pytest.mark.parametrize(
    ("env_var", "env_val"),
    [
        ("GLASSBOX_MLFLOW_URI", "http://127.0.0.1:5000"),
        ("GLASSBOX_PORT", "8080"),
        ("GLASSBOX_PHOENIX_URI", "http://127.0.0.1:6006"),
        ("GLASSBOX_HOST", "0.0.0.0"),
    ],
)
def test_doctor_banned_legacy_ports_and_non_loopback_fail(
    monkeypatch: pytest.MonkeyPatch,
    env_var: str,
    env_val: str,
) -> None:
    _clear_glassbox_env(monkeypatch)
    monkeypatch.setenv(env_var, env_val)

    res = RUNNER.invoke(app, ["doctor", "--json"])
    assert res.exit_code == 1
    assert not ANSI_ESCAPE_RE.search(res.stdout)
    data = json.loads(res.stdout)
    assert data["passed"] is False
    by_name = {c["name"]: c for c in data["checks"]}
    assert by_name["runtime_config_ports"]["status"] == "fail"
    assert by_name["owned_port_8130"]["status"] == "warn"
    assert by_name["owned_port_8130"]["summary"] == "skipped (invalid runtime config)"
    assert by_name["telemetry_mlflow"]["summary"] == "skipped (invalid runtime config)"
    assert by_name["telemetry_phoenix"]["summary"] == "skipped (invalid runtime config)"


def test_doctor_does_not_echo_credentials_in_invalid_uri(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    secret_pw = "supersecretpw999"
    bad_uri = "http://" + "alice" + ":" + secret_pw + "@127.0.0.1:5050"
    monkeypatch.setenv("GLASSBOX_MLFLOW_URI", bad_uri)

    res = RUNNER.invoke(app, ["doctor", "--offline", "--json"])
    assert res.exit_code == 1
    assert secret_pw not in res.stdout
    data = json.loads(res.stdout)
    assert data["passed"] is False


def test_doctor_forbidden_jvm_package_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_glassbox_env(monkeypatch)
    _mock_port_free(monkeypatch)

    fake_dist = SimpleNamespace(name="pyspark", metadata={"Name": "pyspark"})
    monkeypatch.setattr(importlib.metadata, "distributions", lambda: [fake_dist])

    res = RUNNER.invoke(app, ["doctor", "--offline", "--json"])
    assert res.exit_code == 1
    data = json.loads(res.stdout)
    assert data["passed"] is False
    by_name = {c["name"]: c for c in data["checks"]}
    assert by_name["zero_jvm_env"]["status"] == "fail"
    assert "pyspark" in by_name["zero_jvm_env"]["summary"]


@pytest.mark.parametrize("forbidden_mod", ["py4j", "delta"])
def test_doctor_forbidden_jvm_find_spec_fails(
    monkeypatch: pytest.MonkeyPatch,
    forbidden_mod: str,
) -> None:
    _clear_glassbox_env(monkeypatch)
    _mock_port_free(monkeypatch)

    real_find_spec = importlib.util.find_spec

    def _fake_find_spec(name: str, package: str | None = None) -> object:
        if name == forbidden_mod:
            return SimpleNamespace(name=forbidden_mod)
        return real_find_spec(name, package)

    monkeypatch.setattr(importlib.util, "find_spec", _fake_find_spec)

    res = RUNNER.invoke(app, ["doctor", "--offline", "--json"])
    assert res.exit_code == 1
    data = json.loads(res.stdout)
    assert data["passed"] is False
    by_name = {c["name"]: c for c in data["checks"]}
    assert by_name["zero_jvm_env"]["status"] == "fail"
    assert forbidden_mod in by_name["zero_jvm_env"]["summary"]


def test_doctor_wrong_python_version_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_glassbox_env(monkeypatch)
    _mock_port_free(monkeypatch)
    monkeypatch.setattr(sys, "version_info", (3, 11))

    res = RUNNER.invoke(app, ["doctor", "--offline", "--json"])
    assert res.exit_code == 1
    data = json.loads(res.stdout)
    assert data["passed"] is False
    by_name = {c["name"]: c for c in data["checks"]}
    assert by_name["python_runtime"]["status"] == "fail"
    assert "3.11" in by_name["python_runtime"]["summary"]
