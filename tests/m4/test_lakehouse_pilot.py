"""Offline tests for the Zero-JVM Lakehouse Migration showcase pilot (M4)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from examples.lakehouse_pilot import (
    LAKEHOUSE_TOPOLOGY_ID,
    ZIPFIAN_SEED,
    ZIPFIAN_TOTAL_ROWS,
    build_lakehouse_topology,
    build_stage0_manifest,
    run_lakehouse_pilot_offline,
)

from src.contracts.artifacts import ChartHint, CodeLanguage, VisualRenderer
from src.contracts.schemas import (
    BANNED_LEGACY_PORTS,
    MAX_SAMPLE_ROWS,
    SUPPRESSED_CELL_MARKER,
    PipelineMode,
    TraceBundleReceipt,
)
from src.sdk.validator import TraceValidator

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_ndjson(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


@pytest.fixture
def stub_dist_dir(tmp_path: Path) -> Path:
    dist = tmp_path / "stub_dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text(
        "<!doctype html><html><head><title>glassbox-flow — 2D Instrument Panel</title></head>"
        '<body><div id="root">stub</div></body></html>\n',
        encoding="utf-8",
    )
    (assets / "app.js").write_text("console.log('stub');\n", encoding="utf-8")
    return dist


def test_zero_jvm_environment_and_pilot_sources() -> None:
    for forbidden_pkg in ("pyspark", "delta", "py4j"):
        assert importlib.util.find_spec(forbidden_pkg) is None

    pilot_dir = REPO_ROOT / "examples" / "lakehouse_pilot"
    for py_file in sorted(pilot_dir.glob("*.py")):
        source = py_file.read_text(encoding="utf-8")
        assert "import pyspark" not in source
        assert "from pyspark" not in source
        assert "import py4j" not in source
        assert "from delta" not in source


def test_lakehouse_topology_and_stage0_manifest_invariants() -> None:
    topology = build_lakehouse_topology()
    assert topology.topology_id == LAKEHOUSE_TOPOLOGY_ID
    assert topology.pipeline_mode == PipelineMode.ETL
    assert topology.declares_synthetic_origin is True
    assert len(topology.nodes) == 7
    assert len(topology.edges) == 6
    assert [node.node_id for node in topology.nodes] == [
        "origin_zipfian",
        "duckdb_pyspark_parity",
        "spark_explain_gate",
        "delta_perf_benchmark",
        "executive_visual_pack",
        "obo_rls_guardrail",
        "gold_omop_serving",
    ]

    manifest = build_stage0_manifest()
    assert manifest.zero_phi_attestation.is_synthetic is True
    assert manifest.zero_phi_attestation.badge_label == "100% SYNTHETIC ZIPFIAN — ZERO PHI"
    assert manifest.base_generator.seed == ZIPFIAN_SEED
    assert manifest.base_generator.parameters["alpha"] == 1.35
    assert manifest.base_generator.parameters["row_count"] == ZIPFIAN_TOTAL_ROWS
    assert len(manifest.raw_entity_snapshots) == 1
    snap = manifest.raw_entity_snapshots[0]
    assert snap.total_rows == ZIPFIAN_TOTAL_ROWS
    assert 1 <= len(snap.sample_rows) <= MAX_SAMPLE_ROWS
    assert snap.sample_rows[0]["cohort_id"] == "omop-hot-01"


def test_run_lakehouse_pilot_offline_deterministic_and_validator_pass(tmp_path: Path) -> None:
    trace_a = tmp_path / "lakehouse_a.gbx.ndjson"
    trace_b = tmp_path / "lakehouse_b.gbx.ndjson"

    receipt_a = run_lakehouse_pilot_offline(output_path=trace_a)
    receipt_b = run_lakehouse_pilot_offline(output_path=trace_b)

    assert trace_a.read_bytes() == trace_b.read_bytes()
    assert receipt_a.sha256 == receipt_b.sha256
    assert receipt_a.passed is True
    assert receipt_a.within_2mb_budget is True
    assert receipt_a.is_synthetic_verified is True
    assert receipt_a.zero_secret_violations is True
    assert receipt_a.zero_host_path_leaks is True

    validator_receipt = TraceValidator().validate_ndjson(trace_a)
    assert validator_receipt.passed is True
    assert validator_receipt.sha256 == receipt_a.sha256

    raw_text = trace_a.read_text(encoding="utf-8")
    assert "http://127.0.0.1:5050" in raw_text
    assert "http://127.0.0.1:6007" in raw_text
    for banned_port in BANNED_LEGACY_PORTS:
        assert f":{banned_port}" not in raw_text


def test_lakehouse_showcase_emits_all_required_artifacts_and_variants(tmp_path: Path) -> None:
    trace_path = tmp_path / "lakehouse_showcase.gbx.ndjson"
    receipt = run_lakehouse_pilot_offline(output_path=trace_path)
    assert receipt.passed is True

    events = _load_ndjson(trace_path)
    assert events[0]["type"] == "RUN_STARTED"
    assert events[-1]["type"] == "RUN_FINISHED"
    assert events[-1]["metadata"]["glassbox"]["node_id"] == "gold_omop_serving"
    assert events[-1]["result"]["parity_delta_usd"] == "0.00"
    assert events[-1]["result"]["parity_matched"] is True

    first_md = events[0]["metadata"]["glassbox"]
    assert first_md["lineage_keys"] == {
        "migration_job": "omop_claims_rollup_v2",
        "cohort_id": "omop-hot-01",
        "partition_date": "2026-12-01",
    }
    assert first_md["access_context"]["auth_mode"] == "obo_rls"
    assert first_md["access_context"]["principal_label"] == "lakehouse_analyst_obo"
    assert first_md["access_context"]["has_token_present"] is True
    assert first_md["access_context"]["fail_closed_enforced"] is True

    artifacts_by_id: dict[str, dict[str, Any]] = {}
    guardrail_events: list[dict[str, Any]] = []
    for ev in events:
        if ev.get("type") != "CUSTOM":
            continue
        if ev.get("name") == "glassbox.artifact.emitted":
            val = ev["value"]
            artifacts_by_id[val["artifact_id"]] = ev
        elif ev.get("name") == "glassbox.guardrail.evaluated":
            guardrail_events.append(ev)

    # C6 TableDeltaArtifact
    table_ev = artifacts_by_id["art-lh-table-002"]
    assert table_ev["metadata"]["glassbox"]["node_id"] == "duckdb_pyspark_parity"
    table_payload = table_ev["value"]["payload"]
    assert table_payload["table_name"] == "gold_omop_claims_rollup"
    assert table_payload["before"]["label"] == "DuckDB Reference Engine"
    assert table_payload["after"]["label"] == "PySpark Migrated Candidate"
    assert table_payload["parity_checksum"]["matched"] is True
    assert table_payload["after"]["sample_rows"][0]["cohort_id"] == "omop-hot-01"
    assert len(table_payload["suppressed_cells"]) >= 2
    assert all(
        cell["display_value"] == SUPPRESSED_CELL_MARKER
        and cell["policy_code"] == "OMOP_SMALL_CELL_LT10"
        for cell in table_payload["suppressed_cells"]
    )
    agg_highlight = table_payload["diff_highlights"][0]
    assert agg_highlight["before_value"] == "84219504.75"
    assert agg_highlight["after_value"] == "84219504.75"
    assert agg_highlight["delta_value"] == "0.00"
    assert agg_highlight["is_parity_pass"] is True

    # C5 CodeGateArtifact(spark_plan)
    plan_ev = artifacts_by_id["art-lh-explain-003"]
    assert plan_ev["metadata"]["glassbox"]["node_id"] == "spark_explain_gate"
    plan_payload = plan_ev["value"]["payload"]
    assert plan_payload["language"] == CodeLanguage.SPARK_PLAN.value
    assert all(chk["passed"] is True for chk in plan_payload["ast_checks"])
    operators = [hl["operator"] for hl in plan_payload["operator_highlights"]]
    assert "SortMergeJoin -> BroadcastHashJoin" in operators
    assert "AQEShuffleRead coalesced and skewed" in operators
    assert "FileScan parquet" in operators
    plan_lines = plan_payload["code_text"].splitlines()
    for hl in plan_payload["operator_highlights"]:
        assert 1 <= hl["line_start"] <= hl["line_end"] <= len(plan_lines)

    # C7 MetricCompareArtifact — ALL 4 ChartHint variants on delta_perf_benchmark
    metric_ids = [
        "art-lh-mc-bar-pair",
        "art-lh-mc-partition-bars",
        "art-lh-mc-grid-skip",
        "art-lh-mc-gauge",
    ]
    seen_hints: set[str] = set()
    for art_id in metric_ids:
        ev = artifacts_by_id[art_id]
        assert ev["metadata"]["glassbox"]["node_id"] == "delta_perf_benchmark"
        payload = ev["value"]["payload"]
        seen_hints.add(payload["chart_hint"])
        telemetry = payload["engine_telemetry"]
        assert telemetry["delta_files_scanned"] == 20
        assert telemetry["delta_files_skipped"] == 50
        assert telemetry["disk_spill_bytes"] == 0
        assert telemetry["delta_commit_version"] == 42
        assert telemetry["output_checksum_match"] is True
    assert seen_hints == {hint.value for hint in ChartHint}

    part_payload = artifacts_by_id["art-lh-mc-partition-bars"]["value"]["payload"]
    assert part_payload["display_meta"] == {
        "partitions_before": 200,
        "partitions_after": 248,
        "hot_key_share": "0.42",
    }
    grid_payload = artifacts_by_id["art-lh-mc-grid-skip"]["value"]["payload"]
    assert grid_payload["baseline"]["value"] == 70
    assert grid_payload["baseline"]["value_type"] == "integer"
    assert grid_payload["current"]["value"] == 20
    assert grid_payload["current"]["value_type"] == "integer"

    # C7 RichVisualArtifact — ALL 3 VisualRenderer types on executive_visual_pack
    visual_ids = ["art-lh-rv-plotly", "art-lh-rv-geojson", "art-lh-rv-markdown"]
    seen_renderers: set[str] = set()
    for art_id in visual_ids:
        ev = artifacts_by_id[art_id]
        assert ev["metadata"]["glassbox"]["node_id"] == "executive_visual_pack"
        payload = ev["value"]["payload"]
        seen_renderers.add(payload["renderer"])
        assert len(payload["summary_kpis"]) >= 3
    assert seen_renderers == {renderer.value for renderer in VisualRenderer}

    plotly_spec = artifacts_by_id["art-lh-rv-plotly"]["value"]["payload"]["spec"]
    assert plotly_spec["layout"]["grid"]["rows"] == 1
    assert plotly_spec["layout"]["grid"]["columns"] == 2
    assert [trace["type"] for trace in plotly_spec["data"]] == ["bar", "scatter"]
    assert plotly_spec["data"][1]["xaxis"] == "x2"
    assert plotly_spec["data"][1]["yaxis"] == "y2"
    assert len(artifacts_by_id["art-lh-rv-plotly"]["value"]["payload"]["summary_kpis"]) == 4

    geo_spec = artifacts_by_id["art-lh-rv-geojson"]["value"]["payload"]["spec"]
    assert geo_spec["type"] == "FeatureCollection"
    geom_types = {feat["geometry"]["type"] for feat in geo_spec["features"]}
    assert geom_types == {"Polygon", "Point"}
    assert all(feat["properties"]["parity_delta_usd"] == "0.00" for feat in geo_spec["features"])

    md_spec = artifacts_by_id["art-lh-rv-markdown"]["value"]["payload"]["spec"]
    assert "$0.00" in md_spec
    assert SUPPRESSED_CELL_MARKER in md_spec

    # Guardrail evaluated on obo_rls_guardrail
    assert len(guardrail_events) == 1
    gr_ev = guardrail_events[0]
    assert gr_ev["metadata"]["glassbox"]["node_id"] == "obo_rls_guardrail"
    assert gr_ev["value"]["verdict"] == "pass"
    assert gr_ev["value"]["rule_category"] == "rls_policy"
    assert gr_ev["value"]["evidence_refs"] == ["art-lh-table-002"]


def test_pilot_runner_cli_out_json_and_lazy_export_without_runpy_warning(
    tmp_path: Path,
    stub_dist_dir: Path,
) -> None:
    out_trace = tmp_path / "cli_lakehouse.gbx.ndjson"
    proc = subprocess.run(
        [
            sys.executable,
            "-W",
            "error::RuntimeWarning",
            "-m",
            "examples.lakehouse_pilot.pilot_runner",
            "--out",
            str(out_trace),
            "--json",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stderr == ""

    host_home_prefix = "/" + "Users" + "/"
    assert host_home_prefix not in proc.stdout

    receipt = TraceBundleReceipt.model_validate(json.loads(proc.stdout))
    assert receipt.passed is True
    assert receipt.within_2mb_budget is True
    assert receipt.is_synthetic_verified is True

    export_dir = tmp_path / "exported_showcase"
    proc_export = subprocess.run(
        [
            sys.executable,
            "-W",
            "error::RuntimeWarning",
            "-m",
            "examples.lakehouse_pilot.pilot_runner",
            "--out",
            str(out_trace),
            "--export-dir",
            str(export_dir),
            "--dist-dir",
            str(stub_dist_dir),
            "--title",
            "Lakehouse M4 Showcase",
            "--json",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_export.returncode == 0, proc_export.stderr
    assert host_home_prefix not in proc_export.stdout
    export_json = json.loads(proc_export.stdout)
    assert export_json["passed"] is True
    assert export_json["export"]["manifest"] == "traces/manifest.json"
    assert export_json["export"]["nojekyll"] is True
    assert export_json["export"]["title"] == "Lakehouse M4 Showcase"
    assert (export_dir / ".nojekyll").is_file()
    assert (export_dir / "traces" / "manifest.json").is_file()
    assert "<title>Lakehouse M4 Showcase</title>" in (export_dir / "index.html").read_text(
        encoding="utf-8"
    )
