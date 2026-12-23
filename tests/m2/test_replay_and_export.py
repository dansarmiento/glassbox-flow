"""Unit and CLI integration tests for M2 replay server, manifest builder, and static export."""

from __future__ import annotations

import json
import re
import webbrowser
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from src.cli import app
from src.contracts.schemas import MAX_BUNDLE_BYTES, SCHEMA_VERSION, GlassboxRuntimeConfig
from src.server import (
    build_manifest_payload,
    create_replay_app,
    prepare_validated_traces,
    resolve_dist_dir,
    sanitize_trace_slug,
)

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


@pytest.fixture
def stub_dist_dir(tmp_path: Path) -> Path:
    """Create a minimal built frontend dist stub independent of frontend/dist."""
    dist = tmp_path / "stub_dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text(
        '<!doctype html><html><body><div id="root">glassbox-stub</div>'
        '<script type="module" src="./assets/app.js"></script></body></html>\n',
        encoding="utf-8",
    )
    (assets / "app.js").write_text("console.log('glassbox-stub');\n", encoding="utf-8")
    return dist


# ---------------------------------------------------------------------------
# Slug sanitization, manifest schema, and dist_dir resolution
# ---------------------------------------------------------------------------


def test_sanitize_trace_slug_normalization_and_collision_suffixing() -> None:
    seen: set[str] = set()
    assert sanitize_trace_slug(Path("Prior_Auth Golden.gbx.ndjson"), seen) == "prior_auth-golden"
    assert sanitize_trace_slug(Path("Prior_Auth Golden.ndjson"), seen) == "prior_auth-golden-2"
    assert (
        sanitize_trace_slug(Path("prior_auth---golden.GBX.NDJSON"), seen) == "prior_auth-golden-3"
    )
    assert sanitize_trace_slug(Path("!!!.gbx.ndjson"), seen) == "trace"
    assert sanitize_trace_slug(Path("---.ndjson"), seen) == "trace-2"


def test_prepare_and_build_manifest_payload_exact_schema(
    prior_auth_fixture_path: Path,
    lakehouse_fixture_path: Path,
) -> None:
    config = GlassboxRuntimeConfig()
    prepared, reports = prepare_validated_traces(
        [prior_auth_fixture_path, lakehouse_fixture_path],
        config=config,
    )
    assert len(prepared) == 2
    assert len(reports) == 2
    assert all(report.passed for report in reports)

    fixed_ts = datetime(2026, 12, 23, 19, 45, 12, 654321, tzinfo=UTC)
    manifest = build_manifest_payload(
        prepared,
        mode="replay",
        config=config,
        generated_at=fixed_ts,
    )

    assert set(manifest.keys()) == {
        "schema_version",
        "generated_at",
        "mode",
        "default_trace_id",
        "telemetry_base_uris",
        "traces",
    }
    assert manifest["schema_version"] == SCHEMA_VERSION
    assert manifest["generated_at"] == "2026-12-23T19:45:12Z"
    assert manifest["mode"] == "replay"
    assert manifest["default_trace_id"] == "prior_auth_golden"
    assert manifest["telemetry_base_uris"] == {
        "mlflow_uri": "http://127.0.0.1:5050",
        "phoenix_uri": "http://127.0.0.1:6007",
    }

    expected_trace_keys = {
        "id",
        "file",
        "title",
        "repo_id",
        "topology_id",
        "pipeline_mode",
        "event_count",
        "byte_size",
        "sha256",
        "is_synthetic_verified",
        "zero_phi_badge",
        "artifact_types_present",
        "lineage_keys",
    }
    assert len(manifest["traces"]) == 2
    first, second = manifest["traces"]
    assert set(first.keys()) == expected_trace_keys
    assert set(second.keys()) == expected_trace_keys

    assert first["id"] == "prior_auth_golden"
    assert first["file"] == "prior_auth_golden.gbx.ndjson"
    assert first["repo_id"] == "databricks-hls-prior-auth-agent"
    assert first["topology_id"] == "topo-prior-auth-v1"
    assert first["pipeline_mode"] == "hybrid"
    assert first["is_synthetic_verified"] is True
    assert first["zero_phi_badge"] == "100% SYNTHETIC — ZERO PHI"
    assert first["lineage_keys"]["patient_id"] == "syn-p-00412"
    assert "text_provenance" in first["artifact_types_present"]
    assert "hitl_decision" in first["artifact_types_present"]

    assert second["id"] == "lakehouse_golden"
    assert second["file"] == "lakehouse_golden.gbx.ndjson"
    assert second["repo_id"] == "lakehouse-pyspark-migration-kit"
    assert second["topology_id"] == "topo-lakehouse-migration-v1"
    assert second["pipeline_mode"] == "etl"
    assert second["lineage_keys"]["migration_job"] == "omop_claims_rollup_v2"

    serialized = json.dumps(manifest)
    host_home_prefix = "/" + "Users" + "/"
    assert host_home_prefix not in serialized
    assert str(prior_auth_fixture_path.parent) not in serialized


def test_prepare_validated_traces_collision_disambiguation(
    prior_auth_fixture_path: Path,
    tmp_path: Path,
) -> None:
    dir_a = tmp_path / "run_a"
    dir_b = tmp_path / "run_b"
    dir_a.mkdir()
    dir_b.mkdir()
    trace_a = dir_a / "demo.gbx.ndjson"
    trace_b = dir_b / "demo.gbx.ndjson"
    raw = prior_auth_fixture_path.read_bytes()
    trace_a.write_bytes(raw)
    trace_b.write_bytes(raw)

    prepared, reports = prepare_validated_traces(
        [trace_a, trace_b],
        config=GlassboxRuntimeConfig(),
    )
    assert len(reports) == 2
    assert [item.trace_id for item in prepared] == ["demo", "demo-2"]
    assert [item.filename for item in prepared] == ["demo.gbx.ndjson", "demo-2.gbx.ndjson"]


def test_resolve_dist_dir_missing_raises_actionable_scrubbed_error() -> None:
    synthetic_home = "/" + "Users" + "/demo_operator/missing_dist"
    with pytest.raises(FileNotFoundError) as exc_info:
        resolve_dist_dir(Path(synthetic_home))

    msg = str(exc_info.value)
    assert "cd frontend && npm run build" in msg
    assert "--dist-dir" in msg
    assert synthetic_home not in msg
    assert "[REDACTED:HOST_PATH]" in msg


# ---------------------------------------------------------------------------
# FastAPI Replay App (TestClient)
# ---------------------------------------------------------------------------


def test_replay_app_routes_headers_and_traversal_rejection(
    prior_auth_fixture_path: Path,
    lakehouse_fixture_path: Path,
    stub_dist_dir: Path,
) -> None:
    config = GlassboxRuntimeConfig()
    prepared, _ = prepare_validated_traces(
        [prior_auth_fixture_path, lakehouse_fixture_path],
        config=config,
    )
    replay_app = create_replay_app(prepared, dist_dir=stub_dist_dir, config=config)
    client = TestClient(replay_app)

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json() == {
        "status": "ok",
        "schema_version": SCHEMA_VERSION,
        "mode": "replay",
        "trace_count": 2,
    }

    manifest_resp = client.get("/traces/manifest.json")
    assert manifest_resp.status_code == 200
    assert manifest_resp.headers.get("cache-control") == "no-store"
    manifest_data = manifest_resp.json()
    assert manifest_data["mode"] == "replay"
    assert manifest_data["default_trace_id"] == "prior_auth_golden"
    assert [t["file"] for t in manifest_data["traces"]] == [
        "prior_auth_golden.gbx.ndjson",
        "lakehouse_golden.gbx.ndjson",
    ]

    trace_resp = client.get("/traces/prior_auth_golden.gbx.ndjson")
    assert trace_resp.status_code == 200
    assert trace_resp.headers.get("cache-control") == "no-store"
    assert trace_resp.headers.get("content-type", "").startswith("application/x-ndjson")
    assert trace_resp.content == prior_auth_fixture_path.read_bytes()

    assert client.get("/manifest.json").status_code == 404
    assert client.get("/traces/unknown.gbx.ndjson").status_code == 404
    assert client.get("/traces/..%2F..%2Fetc%2Fpasswd").status_code == 404
    assert client.get("/traces/..%2Findex.html").status_code == 404
    assert client.get("/traces/sub/prior_auth_golden.gbx.ndjson").status_code == 404

    index_resp = client.get("/")
    assert index_resp.status_code == 200
    assert "glassbox-stub" in index_resp.text

    asset_resp = client.get("/assets/app.js")
    assert asset_resp.status_code == 200
    assert "glassbox-stub" in asset_resp.text


# ---------------------------------------------------------------------------
# `glassbox export`
# ---------------------------------------------------------------------------


def test_export_happy_path_and_json_output(
    prior_auth_fixture_path: Path,
    lakehouse_fixture_path: Path,
    stub_dist_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    out_dir = tmp_path / "exported_site"

    res = RUNNER.invoke(
        app,
        [
            "export",
            str(prior_auth_fixture_path),
            str(lakehouse_fixture_path),
            "--out",
            str(out_dir),
            "--dist-dir",
            str(stub_dist_dir),
            "--json",
        ],
    )
    assert res.exit_code == 0, res.output
    assert not ANSI_ESCAPE_RE.search(res.stdout)

    payload = json.loads(res.stdout)
    assert payload["passed"] is True
    assert payload["trace_count"] == 2
    assert payload["traces"] == [
        "prior_auth_golden.gbx.ndjson",
        "lakehouse_golden.gbx.ndjson",
    ]
    assert payload["manifest"] == "traces/manifest.json"
    assert payload["nojekyll"] is True

    host_home_prefix = "/" + "Users" + "/"
    assert host_home_prefix not in res.stdout

    assert (out_dir / "index.html").is_file()
    assert (out_dir / "assets" / "app.js").is_file()
    assert (out_dir / ".nojekyll").is_file()
    assert not (out_dir / "manifest.json").exists()

    manifest_file = out_dir / "traces" / "manifest.json"
    assert manifest_file.is_file()
    manifest_text = manifest_file.read_text(encoding="utf-8")
    assert host_home_prefix not in manifest_text
    manifest_data = json.loads(manifest_text)
    assert manifest_data["mode"] == "export"
    assert manifest_data["default_trace_id"] == "prior_auth_golden"
    assert len(manifest_data["traces"]) == 2

    assert (out_dir / "traces" / "prior_auth_golden.gbx.ndjson").read_bytes() == (
        prior_auth_fixture_path.read_bytes()
    )
    assert (out_dir / "traces" / "lakehouse_golden.gbx.ndjson").read_bytes() == (
        lakehouse_fixture_path.read_bytes()
    )


def test_export_creates_nested_nonexistent_parent_directories(
    prior_auth_fixture_path: Path,
    stub_dist_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    nested_out = tmp_path / "deep" / "nested" / "subpath-demo"
    assert not nested_out.parent.exists()

    res = RUNNER.invoke(
        app,
        [
            "export",
            str(prior_auth_fixture_path),
            "--out",
            str(nested_out),
            "--dist-dir",
            str(stub_dist_dir),
        ],
    )
    assert res.exit_code == 0, res.output
    assert (nested_out / "index.html").is_file()
    assert (nested_out / "traces" / "manifest.json").is_file()
    assert (nested_out / ".nojekyll").is_file()


def _make_invalid_trace(kind: str, base_fixture: Path, tmp_path: Path) -> tuple[Path, str | None]:
    events = _load_ndjson(base_fixture)
    secret_marker: str | None = None

    if kind == "non_synthetic":
        events[2]["value"]["manifest"]["zero_phi_attestation"]["is_synthetic"] = False
        events[3]["value"]["payload"]["zero_phi_attestation"]["is_synthetic"] = False
    elif kind == "oversized":
        events[3]["value"]["dev_notes"] = "x" * (MAX_BUNDLE_BYTES + 2048)
    elif kind == "pat_secret":
        secret_marker = "dapi" + "a1b2c3d4e5f6071899aa"
        events[3]["value"]["dev_notes"] = f"leaked={secret_marker}"
    elif kind == "host_path":
        secret_marker = "/" + "Users" + "/demo_leak/private/trace.csv"
        events[3]["value"]["dev_notes"] = f"source={secret_marker}"
    elif kind == "banned_port":
        events[3]["value"]["dev_notes"] = "legacy=http://127.0.0.1:5000/api"
    else:
        raise AssertionError(f"Unknown invalid trace kind: {kind}")

    bad_path = _write_ndjson(tmp_path / f"bad_{kind}.gbx.ndjson", events)
    return bad_path, secret_marker


@pytest.mark.parametrize(
    "kind",
    ["non_synthetic", "oversized", "pat_secret", "host_path", "banned_port"],
)
def test_export_fail_closed_invalid_traces_exit_1_and_create_zero_dirs(
    kind: str,
    prior_auth_fixture_path: Path,
    stub_dist_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    bad_trace, secret_marker = _make_invalid_trace(kind, prior_auth_fixture_path, tmp_path)
    out_parent = tmp_path / f"never_created_{kind}"
    out_dir = out_parent / "bundle"

    res = RUNNER.invoke(
        app,
        [
            "export",
            str(bad_trace),
            "--out",
            str(out_dir),
            "--dist-dir",
            str(stub_dist_dir),
            "--json",
        ],
    )
    assert res.exit_code == 1
    assert not ANSI_ESCAPE_RE.search(res.stdout)
    assert not out_dir.exists()
    assert not out_parent.exists()
    if secret_marker is not None:
        assert secret_marker not in res.stdout
        assert secret_marker not in res.output

    payload = json.loads(res.stdout)
    assert payload["passed"] is False


def test_export_rejects_regular_file_destination_exit_2(
    prior_auth_fixture_path: Path,
    stub_dist_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    file_out = tmp_path / "existing_file.txt"
    file_out.write_text("keep-me-intact", encoding="utf-8")

    res = RUNNER.invoke(
        app,
        [
            "export",
            str(prior_auth_fixture_path),
            "--out",
            str(file_out),
            "--dist-dir",
            str(stub_dist_dir),
            "--force",
        ],
    )
    assert res.exit_code == 2
    assert file_out.is_file()
    assert file_out.read_text(encoding="utf-8") == "keep-me-intact"


def test_export_non_empty_out_requires_force_and_replaces_with_force(
    prior_auth_fixture_path: Path,
    stub_dist_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    out_dir = tmp_path / "non_empty_site"
    out_dir.mkdir()
    sentinel = out_dir / "sentinel.txt"
    sentinel.write_text("do-not-delete", encoding="utf-8")

    blocked = RUNNER.invoke(
        app,
        [
            "export",
            str(prior_auth_fixture_path),
            "--out",
            str(out_dir),
            "--dist-dir",
            str(stub_dist_dir),
        ],
    )
    assert blocked.exit_code == 2
    assert sentinel.is_file()
    assert sentinel.read_text(encoding="utf-8") == "do-not-delete"
    assert not (out_dir / "traces").exists()

    forced = RUNNER.invoke(
        app,
        [
            "export",
            str(prior_auth_fixture_path),
            "--out",
            str(out_dir),
            "--dist-dir",
            str(stub_dist_dir),
            "--force",
            "--json",
        ],
    )
    assert forced.exit_code == 0, forced.output
    assert not sentinel.exists()
    assert (out_dir / "index.html").is_file()
    assert (out_dir / "traces" / "manifest.json").is_file()
    assert (out_dir / ".nojekyll").is_file()


def test_export_exit_2_scrubs_host_paths_for_missing_trace_and_missing_dist(
    prior_auth_fixture_path: Path,
    stub_dist_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    home_prefix = "/" + "Users" + "/synthetic_export_user"
    missing_trace = home_prefix + "/private/missing.gbx.ndjson"
    missing_dist = home_prefix + "/private/missing_dist"
    out_dir = tmp_path / "never_created"

    res_missing_trace = RUNNER.invoke(
        app,
        [
            "export",
            missing_trace,
            "--out",
            str(out_dir),
            "--dist-dir",
            str(stub_dist_dir),
            "--json",
        ],
    )
    assert res_missing_trace.exit_code == 2
    assert home_prefix not in res_missing_trace.output
    assert "[REDACTED:HOST_PATH]" in res_missing_trace.stdout
    assert not out_dir.exists()

    res_missing_dist = RUNNER.invoke(
        app,
        [
            "export",
            str(prior_auth_fixture_path),
            "--out",
            str(out_dir),
            "--dist-dir",
            missing_dist,
            "--json",
        ],
    )
    assert res_missing_dist.exit_code == 2
    assert home_prefix not in res_missing_dist.output
    assert "[REDACTED:HOST_PATH]" in res_missing_dist.stdout
    assert not out_dir.exists()


# ---------------------------------------------------------------------------
# `glassbox replay`
# ---------------------------------------------------------------------------


def test_replay_defaults_loopback_8130_and_no_open(
    prior_auth_fixture_path: Path,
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
            "replay",
            str(prior_auth_fixture_path),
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

    # Verify the FastAPI app passed to uvicorn serves /api/health
    client = TestClient(uvicorn_calls[0]["app"])
    assert client.get("/api/health").status_code == 200

    res_open = RUNNER.invoke(
        app,
        [
            "replay",
            str(prior_auth_fixture_path),
            "--host",
            "localhost",
            "--port",
            "8135",
            "--dist-dir",
            str(stub_dist_dir),
            "--open",
        ],
    )
    assert res_open.exit_code == 0, res_open.output
    assert uvicorn_calls[1]["host"] == "localhost"
    assert uvicorn_calls[1]["port"] == 8135
    assert browser_calls == ["http://localhost:8135/"]


@pytest.mark.parametrize(
    "extra_args",
    [
        ["--host", "0.0.0.0"],
        ["--port", "5000"],
        ["--port", "8080"],
        ["--port", "6006"],
        ["--port", "5432"],
        ["--port", "18080"],
    ],
)
def test_replay_fail_closed_on_non_loopback_and_banned_ports(
    extra_args: list[str],
    prior_auth_fixture_path: Path,
    stub_dist_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    called = False

    def _fail_if_called(*_args: object, **_kwargs: object) -> None:
        nonlocal called
        called = True

    monkeypatch.setattr(uvicorn, "run", _fail_if_called)

    res = RUNNER.invoke(
        app,
        [
            "replay",
            str(prior_auth_fixture_path),
            "--dist-dir",
            str(stub_dist_dir),
            *extra_args,
        ],
    )
    assert res.exit_code == 1
    assert called is False


def test_replay_fail_closed_on_invalid_trace_without_starting_server(
    prior_auth_fixture_path: Path,
    stub_dist_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    bad_trace, secret_marker = _make_invalid_trace("pat_secret", prior_auth_fixture_path, tmp_path)
    called = False

    def _fail_if_called(*_args: object, **_kwargs: object) -> None:
        nonlocal called
        called = True

    monkeypatch.setattr(uvicorn, "run", _fail_if_called)

    res = RUNNER.invoke(
        app,
        [
            "replay",
            str(bad_trace),
            "--dist-dir",
            str(stub_dist_dir),
        ],
    )
    assert res.exit_code == 1
    assert called is False
    assert secret_marker is not None
    assert secret_marker not in res.output
    assert "SECRET_LEAK_DETECTED" in res.output


def test_replay_exit_2_scrubs_host_paths_on_missing_trace_and_missing_dist(
    prior_auth_fixture_path: Path,
    stub_dist_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    home_prefix = "/" + "Users" + "/synthetic_replay_user"
    missing_trace = home_prefix + "/private/missing.gbx.ndjson"
    missing_dist = home_prefix + "/private/missing_dist"

    res_missing_trace = RUNNER.invoke(
        app,
        [
            "replay",
            missing_trace,
            "--dist-dir",
            str(stub_dist_dir),
        ],
    )
    assert res_missing_trace.exit_code == 2
    assert home_prefix not in res_missing_trace.output
    assert "[REDACTED:HOST_PATH]" in res_missing_trace.output

    res_missing_dist = RUNNER.invoke(
        app,
        [
            "replay",
            str(prior_auth_fixture_path),
            "--dist-dir",
            missing_dist,
        ],
    )
    assert res_missing_dist.exit_code == 2
    assert home_prefix not in res_missing_dist.output
    assert "[REDACTED:HOST_PATH]" in res_missing_dist.output
