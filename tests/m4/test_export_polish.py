"""Unit and CLI tests for M4 `glassbox export` polish and v1.0.0 version metadata."""

from __future__ import annotations

import importlib.metadata
import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

import src
from src.cli import app
from src.cli.main import _resolve_version
from src.contracts.schemas import SCHEMA_VERSION
from src.sdk.validator import TraceValidator

ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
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


@pytest.fixture
def titled_stub_dist_dir(tmp_path: Path) -> Path:
    dist = tmp_path / "titled_stub_dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text(
        "<!doctype html><html lang='en'><head>"
        "<meta charset='UTF-8' />"
        "<title>glassbox-flow — 2D Instrument Panel</title>"
        "</head><body><div id='root'>stub</div>"
        "<script type='module' src='./assets/app.js'></script></body></html>\n",
        encoding="utf-8",
    )
    (assets / "app.js").write_text("console.log('stub');\n", encoding="utf-8")
    return dist


# ---------------------------------------------------------------------------
# Version 1.0.0 metadata sync
# ---------------------------------------------------------------------------


def test_version_is_1_0_0_across_package_cli_and_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert src.__version__ == "1.0.0"

    for flag in ("--version", "-V"):
        res = RUNNER.invoke(app, [flag])
        assert res.exit_code == 0, res.output
        assert res.stdout.strip() == f"glassbox-flow 1.0.0 (schema {SCHEMA_VERSION})"

    def _missing_pkg(_name: str) -> str:
        raise importlib.metadata.PackageNotFoundError("glassbox-flow")

    monkeypatch.setattr(importlib.metadata, "version", _missing_pkg)
    assert _resolve_version() == "1.0.0"


# ---------------------------------------------------------------------------
# `glassbox export --title` HTML escaping & backslash regex safety
# ---------------------------------------------------------------------------


def test_export_title_escapes_html_and_preserves_backslashes(
    lakehouse_fixture_path: Path,
    titled_stub_dist_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    out_dir = tmp_path / "titled_export"
    raw_title = '  Lakehouse <script>&"demo"\'s \\1 \\n \\g<0>  '
    expected_clean = 'Lakehouse <script>&"demo"\'s \\1 \\n \\g<0>'
    expected_html = (
        "<title>Lakehouse &lt;script&gt;&amp;&quot;demo&quot;&#x27;s \\1 \\n \\g&lt;0&gt;</title>"
    )

    res = RUNNER.invoke(
        app,
        [
            "export",
            str(lakehouse_fixture_path),
            "--out",
            str(out_dir),
            "--dist-dir",
            str(titled_stub_dist_dir),
            "--title",
            raw_title,
            "--json",
        ],
    )
    assert res.exit_code == 0, res.output
    assert not ANSI_ESCAPE_RE.search(res.stdout)

    payload = json.loads(res.stdout)
    assert payload["passed"] is True
    assert payload["title"] == expected_clean

    index_html = (out_dir / "index.html").read_text(encoding="utf-8")
    assert expected_html in index_html
    assert "<script>&" not in index_html
    assert "2D Instrument Panel" not in index_html


def _invalid_title_cases() -> list[tuple[str, str, str | None]]:
    pat_secret = "dapi" + "a1b2c3d4e5f6071899aa"
    bearer_secret = "Bearer " + "tok_0123456789abcdef9876"
    jwt_secret = (
        "eyJ"
        + "hbGciOiJIUzI1NiJ9."
        + "eyJ"
        + "zdWIiOiIxMjM0NTY3ODkwIn0."
        + "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
    )
    host_path = "/" + "Users" + "/demo_leak/private/bundle"
    basic_auth = "https://" + "svc_acct" + ":" + "p4ssw0rd_secret" + "@db.internal/lake"
    return [
        ("empty", "", None),
        ("whitespace_only", "    ", None),
        ("oversized_121", "A" * 121, None),
        ("newline_ctrl", "Title\nInjected", None),
        ("cr_ctrl", "Title\rInjected", None),
        ("nul_ctrl", "Title\x00Injected", None),
        ("pat_secret", f"Report {pat_secret}", pat_secret),
        ("bearer_secret", f"Report {bearer_secret}", bearer_secret),
        ("jwt_secret", f"Report {jwt_secret}", jwt_secret),
        ("host_path", f"Report {host_path}", host_path),
        ("basic_auth", f"Report {basic_auth}", "p4ssw0rd_secret"),
    ]


@pytest.mark.parametrize("case_name,bad_title,forbidden_echo", _invalid_title_cases())
@pytest.mark.parametrize("as_json", [True, False])
def test_export_title_fail_closed_zero_dirs_and_zero_secret_echo(
    case_name: str,
    bad_title: str,
    forbidden_echo: str | None,
    as_json: bool,
    lakehouse_fixture_path: Path,
    titled_stub_dist_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    out_parent = tmp_path / f"never_created_{case_name}_{as_json}"
    out_dir = out_parent / "site"

    args = [
        "export",
        str(lakehouse_fixture_path),
        "--out",
        str(out_dir),
        "--dist-dir",
        str(titled_stub_dist_dir),
        "--title",
        bad_title,
    ]
    if as_json:
        args.append("--json")

    res = RUNNER.invoke(app, args)
    assert res.exit_code == 1
    assert not out_dir.exists()
    assert not out_parent.exists()

    if forbidden_echo is not None:
        assert forbidden_echo not in res.stdout
        assert forbidden_echo not in res.output

    if as_json:
        assert not ANSI_ESCAPE_RE.search(res.stdout)
        data = json.loads(res.stdout)
        assert data["passed"] is False
        assert isinstance(data["errors"], list)
        assert len(data["errors"]) == 1


# ---------------------------------------------------------------------------
# Additive `--json` fields & enriched Rich summary table
# ---------------------------------------------------------------------------


def test_export_additive_json_preserves_m2_keys_and_manifest_schema(
    prior_auth_fixture_path: Path,
    lakehouse_fixture_path: Path,
    titled_stub_dist_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    out_dir = tmp_path / "additive_json_export"

    res = RUNNER.invoke(
        app,
        [
            "export",
            str(prior_auth_fixture_path),
            str(lakehouse_fixture_path),
            "--out",
            str(out_dir),
            "--dist-dir",
            str(titled_stub_dist_dir),
            "--json",
        ],
    )
    assert res.exit_code == 0, res.output
    assert not ANSI_ESCAPE_RE.search(res.stdout)

    payload = json.loads(res.stdout)
    # Existing M2 keys preserved
    assert payload["passed"] is True
    assert payload["schema_version"] == SCHEMA_VERSION
    assert payload["trace_count"] == 2
    assert payload["traces"] == [
        "prior_auth_golden.gbx.ndjson",
        "lakehouse_golden.gbx.ndjson",
    ]
    assert payload["manifest"] == "traces/manifest.json"
    assert payload["nojekyll"] is True
    assert "title" not in payload

    # Additive M4 fields
    validator = TraceValidator()
    rec_pa = validator.validate_ndjson(prior_auth_fixture_path)
    rec_lh = validator.validate_ndjson(lakehouse_fixture_path)
    expected_total_bytes = rec_pa.byte_size + rec_lh.byte_size
    assert payload["total_trace_bytes"] == expected_total_bytes
    assert payload["trace_receipts"] == [
        {
            "file": "prior_auth_golden.gbx.ndjson",
            "sha256": rec_pa.sha256,
            "byte_size": rec_pa.byte_size,
            "event_count": rec_pa.event_count,
            "artifact_types_count": len(rec_pa.artifact_types_present),
        },
        {
            "file": "lakehouse_golden.gbx.ndjson",
            "sha256": rec_lh.sha256,
            "byte_size": rec_lh.byte_size,
            "event_count": rec_lh.event_count,
            "artifact_types_count": len(rec_lh.artifact_types_present),
        },
    ]

    # Unmodified HTML title when --title is omitted
    assert "<title>glassbox-flow — 2D Instrument Panel</title>" in (
        out_dir / "index.html"
    ).read_text(encoding="utf-8")

    # Frozen M2 manifest keys unchanged
    manifest = json.loads((out_dir / "traces" / "manifest.json").read_text(encoding="utf-8"))
    assert set(manifest.keys()) == {
        "schema_version",
        "generated_at",
        "mode",
        "default_trace_id",
        "telemetry_base_uris",
        "traces",
    }


def test_export_rich_summary_includes_short_sha_artifact_count_and_total_bytes(
    prior_auth_fixture_path: Path,
    lakehouse_fixture_path: Path,
    titled_stub_dist_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_glassbox_env(monkeypatch)
    out_dir = tmp_path / "rich_export"

    validator = TraceValidator()
    rec_pa = validator.validate_ndjson(prior_auth_fixture_path)
    rec_lh = validator.validate_ndjson(lakehouse_fixture_path)
    assert rec_pa.sha256 is not None
    assert rec_lh.sha256 is not None
    total_bytes = rec_pa.byte_size + rec_lh.byte_size

    res = RUNNER.invoke(
        app,
        [
            "export",
            str(prior_auth_fixture_path),
            str(lakehouse_fixture_path),
            "--out",
            str(out_dir),
            "--dist-dir",
            str(titled_stub_dist_dir),
            "--title",
            "Release Showcase",
        ],
        env={"COLUMNS": "160"},
    )
    assert res.exit_code == 0, res.output
    assert "Release Showcase" in res.stdout
    assert rec_pa.sha256[:12] in res.stdout
    assert rec_lh.sha256[:12] in res.stdout
    assert f"{total_bytes:,}" in res.stdout
    assert str(len(rec_pa.artifact_types_present)) in res.stdout
    assert str(len(rec_lh.artifact_types_present)) in res.stdout
