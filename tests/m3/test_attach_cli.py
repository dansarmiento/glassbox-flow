"""CLI integration tests for `glassbox attach` (M3)."""

from __future__ import annotations

import socket
import webbrowser
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from src.cli import app
from src.contracts.schemas import SCHEMA_VERSION

RUNNER = CliRunner()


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


def _dyn_pat() -> str:
    return "dapi" + "0123456789abcdef01234567"


def _dyn_macos_home() -> str:
    return "/" + "Users" + "/synthetic_attach_user"


@pytest.fixture
def stub_dist_dir(tmp_path: Path) -> Path:
    """Create a minimal built frontend dist stub independent of frontend/dist."""
    dist = tmp_path / "stub_dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text(
        '<!doctype html><html><body><div id="root">glassbox-attach-stub</div></body></html>\n',
        encoding="utf-8",
    )
    (assets / "app.js").write_text("console.log('glassbox-attach-stub');\n", encoding="utf-8")
    return dist


def test_cli_help_registers_attach_command() -> None:
    res = RUNNER.invoke(app, ["--help"])
    assert res.exit_code == 0
    assert "attach" in res.output


def test_attach_happy_path_defaults_and_surgical_lock_1(
    stub_dist_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    uvicorn_calls: list[dict[str, Any]] = []
    browser_calls: list[str] = []

    def _fake_uvicorn_run(
        fastapi_app: Any,
        *,
        host: str,
        port: int,
        log_level: str,
    ) -> None:
        uvicorn_calls.append(
            {"app": fastapi_app, "host": host, "port": port, "log_level": log_level}
        )

    def _fake_browser_open(url: str) -> bool:
        browser_calls.append(url)
        return True

    monkeypatch.setattr(uvicorn, "run", _fake_uvicorn_run)
    monkeypatch.setattr(webbrowser, "open", _fake_browser_open)

    res = RUNNER.invoke(
        app,
        [
            "attach",
            "http://127.0.0.1:8135/events",
            "--dist-dir",
            str(stub_dist_dir),
        ],
    )
    assert res.exit_code == 0, res.output
    assert len(uvicorn_calls) == 1
    assert uvicorn_calls[0]["host"] == "127.0.0.1"
    assert uvicorn_calls[0]["port"] == 8130
    assert uvicorn_calls[0]["log_level"] == "info"
    assert browser_calls == []
    assert "http://127.0.0.1:8135/events" in res.output

    # Verify the FastAPI app routes without entering lifespan (avoids hitting port 8135).
    client = TestClient(uvicorn_calls[0]["app"])
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json() == {
        "status": "ok",
        "schema_version": SCHEMA_VERSION,
        "mode": "live",
        "active_runs": 0,
    }
    manifest = client.get("/traces/manifest.json").json()
    assert manifest["mode"] == "live"
    assert manifest["live"]["can_start_run"] is False

    # Surgical Lock #1: attach mode NEVER enables client HTTP record_path!
    blocked = client.post(
        "/api/glassbox/runs",
        json={"record_path": "unauthorized.gbx.ndjson"},
    )
    assert blocked.status_code == 400
    assert blocked.json()["detail"] == "Client-supplied record_path is disabled."


def test_attach_custom_host_port_open_browser_and_record_option(
    stub_dist_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    uvicorn_calls: list[dict[str, Any]] = []
    browser_calls: list[str] = []

    def _fake_uvicorn_run(
        fastapi_app: Any,
        *,
        host: str,
        port: int,
        log_level: str,
    ) -> None:
        uvicorn_calls.append(
            {"app": fastapi_app, "host": host, "port": port, "log_level": log_level}
        )

    monkeypatch.setattr(uvicorn, "run", _fake_uvicorn_run)
    monkeypatch.setattr(webbrowser, "open", lambda url: (browser_calls.append(url), True)[1])

    record_target = tmp_path / "nested_records" / "session.gbx.ndjson"
    assert not record_target.parent.exists()

    res = RUNNER.invoke(
        app,
        [
            "attach",
            "http://localhost:8141/ag-ui/events",
            "--record",
            str(record_target),
            "--host",
            "localhost",
            "--port",
            "8140",
            "--dist-dir",
            str(stub_dist_dir),
            "--open",
        ],
    )
    assert res.exit_code == 0, res.output
    assert record_target.parent.is_dir()
    assert len(uvicorn_calls) == 1
    assert uvicorn_calls[0]["host"] == "localhost"
    assert uvicorn_calls[0]["port"] == 8140
    assert browser_calls == ["http://localhost:8140/"]
    assert _dyn_macos_home() not in res.output


@pytest.mark.parametrize(
    "cli_args",
    [
        ["http://127.0.0.1:8135/events", "--host", "0.0.0.0"],
        ["http://127.0.0.1:8135/events", "--port", "5000"],
        ["http://127.0.0.1:8135/events", "--port", "5432"],
        ["http://127.0.0.1:8135/events", "--port", "6006"],
        ["http://127.0.0.1:8135/events", "--port", "18080"],
        ["http://127.0.0.1:8135/events", "--port", "8080"],
        ["http://example.com:8135/events"],
        ["http://169.254.169.254/latest/meta-data"],
        ["http://0.0.0.0:8135/events"],
        ["http://127.0.0.1:5000/events"],
        ["http://127.0.0.1:8080/events"],
        ["http://127.0.0.1:8130/events"],
        ["http://localhost:8130/events"],
        ["http://localhost:8145/events", "--port", "8145"],
        ["file:///etc/passwd"],
    ],
)
def test_attach_fail_closed_exit_1_without_starting_server(
    cli_args: list[str],
    stub_dist_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    started = False

    def _fail_if_called(*_args: object, **_kwargs: object) -> None:
        nonlocal started
        started = True

    monkeypatch.setattr(uvicorn, "run", _fail_if_called)

    res = RUNNER.invoke(
        app,
        ["attach", *cli_args, "--dist-dir", str(stub_dist_dir)],
    )
    assert res.exit_code == 1
    assert started is False


def test_attach_fail_closed_blocks_credentials_secrets_and_dns_rebinding_zero_echo(
    stub_dist_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    monkeypatch.setattr(
        uvicorn,
        "run",
        lambda *_a, **_kw: pytest.fail("uvicorn.run must not be called"),
    )

    pat = _dyn_pat()
    res_pat = RUNNER.invoke(
        app,
        [
            "attach",
            f"http://127.0.0.1:8135/events?tok={pat}",
            "--dist-dir",
            str(stub_dist_dir),
        ],
    )
    assert res_pat.exit_code == 1
    assert pat not in res_pat.output

    basic_pass = "s3cr3tPass"
    basic_url = "http://" + "svc:" + basic_pass + "@127.0.0.1:8135/events"
    res_basic = RUNNER.invoke(
        app,
        ["attach", basic_url, "--dist-dir", str(stub_dist_dir)],
    )
    assert res_basic.exit_code == 1
    assert basic_pass not in res_basic.output

    # Simulate DNS rebinding of localhost -> external IP
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_a, **_kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 8135))],
    )
    res_rebind = RUNNER.invoke(
        app,
        ["attach", "http://localhost:8135/events", "--dist-dir", str(stub_dist_dir)],
    )
    assert res_rebind.exit_code == 1


def test_attach_exit_2_on_missing_dist_dir_and_invalid_record_target(
    stub_dist_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    monkeypatch.setattr(
        uvicorn,
        "run",
        lambda *_a, **_kw: pytest.fail("uvicorn.run must not be called"),
    )

    home_prefix = _dyn_macos_home()
    missing_dist = home_prefix + "/private/missing_dist"
    res_dist = RUNNER.invoke(
        app,
        [
            "attach",
            "http://127.0.0.1:8135/events",
            "--dist-dir",
            missing_dist,
        ],
    )
    assert res_dist.exit_code == 2
    assert home_prefix not in res_dist.output
    assert "[REDACTED:HOST_PATH]" in res_dist.output

    # --record pointing to existing directory -> exit 2
    existing_dir = tmp_path / "record_dir_existing"
    existing_dir.mkdir()
    res_dir = RUNNER.invoke(
        app,
        [
            "attach",
            "http://127.0.0.1:8135/events",
            "--dist-dir",
            str(stub_dist_dir),
            "--record",
            str(existing_dir),
        ],
    )
    assert res_dir.exit_code == 2

    # --record whose parent is a regular file -> exit 2
    blocker_file = tmp_path / "not_a_dir"
    blocker_file.write_text("file", encoding="utf-8")
    res_parent = RUNNER.invoke(
        app,
        [
            "attach",
            "http://127.0.0.1:8135/events",
            "--dist-dir",
            str(stub_dist_dir),
            "--record",
            str(blocker_file / "trace.gbx.ndjson"),
        ],
    )
    assert res_parent.exit_code == 2
