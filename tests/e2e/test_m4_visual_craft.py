"""Playwright E2E visual craft, XSS sanitization, zero-CDN, and subpath export gate (M4)."""

from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import socket
import struct
import sys
import threading
import time
from collections.abc import Iterator
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Final
from urllib.parse import urlparse

import httpx
import pytest
import uvicorn
from playwright.sync_api import Browser, Page, expect, sync_playwright
from typer.testing import CliRunner

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from examples.lakehouse_pilot.pilot_runner import run_lakehouse_pilot_offline  # noqa: E402
from examples.lakehouse_pilot.stage0_loader import (  # noqa: E402
    build_stage0_builder,
    default_access_context,
)

from src.cli import app as cli_app  # noqa: E402
from src.contracts.artifacts import (  # noqa: E402
    KpiTone,
    RichVisualArtifact,
    SummaryKpi,
    VisualRenderer,
)
from src.contracts.schemas import (  # noqa: E402
    ArtifactRole,
    ColumnValueType,
    GlassboxRuntimeConfig,
    LensHint,
    NodeKind,
    PipelineMode,
    StageType,
    TableColumnSchema,
    TopologyEdge,
    TopologyNode,
    TopologySpec,
)
from src.sdk.batch_helpers import build_table_delta_artifact  # noqa: E402
from src.sdk.emitter import GlassboxEmitter  # noqa: E402
from src.sdk.sinks import NdjsonSink  # noqa: E402
from src.server import create_replay_app, prepare_validated_traces  # noqa: E402

FRONTEND_DIST: Final[Path] = REPO_ROOT / "frontend" / "dist"
SCREENSHOT_DIR: Final[Path] = REPO_ROOT / "docs" / "screenshots" / "m4"
VIEWPORTS: Final[tuple[tuple[int, int], ...]] = ((1440, 900), (1280, 720))
_PNG_MAGIC: Final[bytes] = b"\x89PNG\r\n\x1a\n"
_LOOPBACK_HOSTS: Final[frozenset[str]] = frozenset({"127.0.0.1", "localhost", "::1"})

_MACOS_HOME_PREFIX: Final[str] = "/" + "Users" + "/"
_DOM_LEAK_RES: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    (
        "macOS host path",
        re.compile(r"(?<![A-Za-z0-9])" + re.escape(_MACOS_HOME_PREFIX) + r"[A-Za-z0-9._-]+"),
    ),
    ("Databricks PAT", re.compile(r"\bdapi[A-Fa-f0-9]{16,}\b")),
    ("Bearer token", re.compile(r"\bbearer\s+[A-Za-z0-9._~+/=-]{16,}", re.IGNORECASE)),
    (
        "JWT",
        re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"),
    ),
)

_WEBGL_SPY_SCRIPT: Final[str] = """
(() => {
  window.__gbxWebglRequests = 0;
  const origGetContext = HTMLCanvasElement.prototype.getContext;
  HTMLCanvasElement.prototype.getContext = function(contextType, ...args) {
    if (typeof contextType === "string" && contextType.toLowerCase().includes("webgl")) {
      window.__gbxWebglRequests += 1;
    }
    return origGetContext.call(this, contextType, ...args);
  };
})();
"""


class _ThreadSafeUvicornServer(uvicorn.Server):
    """Uvicorn server subclass safe to run inside a non-main daemon thread."""

    def install_signal_handlers(self) -> None:
        return None


class _QuietStaticHandler(SimpleHTTPRequestHandler):
    """Silent static file handler for subpath export E2E verification."""

    def log_message(self, format: str, *args: object) -> None:
        _ = (format, args)


def _should_update_screenshots() -> bool:
    return os.environ.get("GLASSBOX_UPDATE_SCREENSHOTS", "0").strip().lower() in {
        "1",
        "true",
        "yes",
    }


def _read_png_dimensions(path: Path) -> tuple[int, int]:
    header = path.read_bytes()[:24]
    assert len(header) >= 24 and header[:8] == _PNG_MAGIC, f"Invalid PNG header: {path.name}"
    width, height = struct.unpack(">II", header[16:24])
    return width, height


def _assert_valid_png(path: Path, *, expected_size: tuple[int, int]) -> None:
    assert path.is_file(), f"Screenshot {path.name} is missing."
    size_bytes = path.stat().st_size
    assert size_bytes > 10_000, f"Screenshot {path.name} unexpectedly small ({size_bytes} bytes)."
    dims = _read_png_dimensions(path)
    assert dims == expected_size, (
        f"Screenshot {path.name} IHDR mismatch: expected {expected_size}, got {dims}."
    )


def _capture_verified_png(
    page: Page,
    filename: str,
    capture_dir: Path,
    *,
    expected_size: tuple[int, int],
) -> Path:
    if _should_update_screenshots():
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        target = SCREENSHOT_DIR / filename
        page.screenshot(path=str(target), full_page=False)
        _assert_valid_png(target, expected_size=expected_size)
        return target

    capture_dir.mkdir(parents=True, exist_ok=True)
    fresh = capture_dir / filename
    page.screenshot(path=str(fresh), full_page=False)
    _assert_valid_png(fresh, expected_size=expected_size)

    committed = SCREENSHOT_DIR / filename
    _assert_valid_png(committed, expected_size=expected_size)
    return fresh


def _require_frontend_dist() -> Path:
    dist_index = FRONTEND_DIST / "index.html"
    if not dist_index.is_file():
        pytest.fail(
            "frontend/dist/index.html is missing — zero test softening policy prohibits skipping. "
            "Run 'cd frontend && npm run build' before running M4 visual craft E2E tests."
        )
    return FRONTEND_DIST


def _poll_health(base_url: str, *, thread: threading.Thread, deadline_s: float = 8.0) -> None:
    deadline = time.monotonic() + deadline_s
    last_err = "no response yet"
    while time.monotonic() < deadline:
        if not thread.is_alive():
            raise RuntimeError("Replay server daemon thread exited unexpectedly during startup.")
        try:
            with httpx.Client(timeout=0.5, trust_env=False) as client:
                resp = client.get(f"{base_url}/api/health")
            if resp.status_code == 200:
                return
            last_err = f"HTTP {resp.status_code}"
        except httpx.HTTPError as exc:
            last_err = f"{type(exc).__name__}: {exc}"
        time.sleep(0.05)
    raise TimeoutError(
        f"Replay server did not become healthy within {deadline_s:.1f}s ({last_err})."
    )


@contextlib.contextmanager
def _run_replay_server(trace_paths: list[Path]) -> Iterator[str]:
    dist_dir = _require_frontend_dist()
    config = GlassboxRuntimeConfig()
    prepared, reports = prepare_validated_traces(trace_paths, config=config)
    assert len(prepared) == len(trace_paths) and all(r.passed for r in reports)

    replay_app = create_replay_app(prepared, dist_dir=dist_dir, config=config)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    port = int(sock.getsockname()[1])

    uv_config = uvicorn.Config(
        replay_app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        access_log=False,
    )
    server = _ThreadSafeUvicornServer(uv_config)
    thread = threading.Thread(
        target=server.run,
        kwargs={"sockets": [sock]},
        daemon=True,
        name="glassbox-m4-e2e-replay",
    )
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    try:
        _poll_health(base_url, thread=thread, deadline_s=8.0)
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)
        with contextlib.suppress(OSError):
            sock.close()


def _is_loopback_or_inline_url(raw_url: str) -> bool:
    parsed = urlparse(raw_url)
    if parsed.scheme in {"data", "blob", "about"}:
        return True
    return parsed.scheme in {"http", "https"} and (parsed.hostname or "") in _LOOPBACK_HOSTS


def _new_monitored_page(
    browser: Browser,
    *,
    width: int,
    height: int,
) -> tuple[Page, list[str], list[str], list[str], list[str]]:
    context = browser.new_context(viewport={"width": width, "height": height})
    context.add_init_script(_WEBGL_SPY_SCRIPT)
    page = context.new_page()
    console_errors: list[str] = []
    page_errors: list[str] = []
    external_requests: list[str] = []
    api_requests: list[str] = []

    page.on(
        "console",
        lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
    )
    page.on("pageerror", lambda err: page_errors.append(str(err)))

    def _on_request(req: object) -> None:
        url = str(getattr(req, "url", ""))
        if "/api/" in url:
            api_requests.append(url)
        if not _is_loopback_or_inline_url(url):
            external_requests.append(url)

    page.on("request", _on_request)
    return page, console_errors, page_errors, external_requests, api_requests


def _wait_workbench_ready(page: Page) -> None:
    page.get_by_test_id("glassbox-app").wait_for(state="visible", timeout=10_000)
    page.locator('[data-testid="pipeline-rail"][data-rail-ready="true"]').wait_for(
        state="visible",
        timeout=10_000,
    )
    page.evaluate("() => document.fonts.ready")


def _assert_zero_svg_nan_attributes(page: Page, root_selector: str) -> None:
    bad_attrs = page.evaluate(
        """(sel) => {
          const root = document.querySelector(sel);
          if (!root) return ["missing root"];
          const bad = [];
          const svgs = root.querySelectorAll("svg, svg *");
          for (const el of svgs) {
            for (const attr of Array.from(el.attributes)) {
              if (/\\bNaN\\b|Infinity/i.test(attr.value)) {
                bad.push(`${el.tagName}@${attr.name}=${attr.value}`);
              }
            }
          }
          return bad;
        }""",
        root_selector,
    )
    assert bad_attrs == [], f"Non-finite SVG attributes under {root_selector!r}: {bad_attrs}"


def _assert_zero_overflow_and_zero_leaks(page: Page) -> None:
    overflow = page.evaluate(
        "() => ({ scrollWidth: document.documentElement.scrollWidth, "
        "clientWidth: document.documentElement.clientWidth })"
    )
    assert overflow["scrollWidth"] <= overflow["clientWidth"], (
        f"Horizontal overflow detected: {overflow}"
    )

    webgl_requests = page.evaluate("() => window.__gbxWebglRequests || 0")
    assert webgl_requests == 0, f"Forbidden WebGL canvas context requests: {webgl_requests}"

    dom_snapshot = page.evaluate(
        "() => document.documentElement.innerText + '\\n' + document.documentElement.innerHTML"
    )
    for label, pattern in _DOM_LEAK_RES:
        assert pattern.search(dom_snapshot) is None, f"DOM leaked {label} pattern."


def _assert_element_or_descendant_has_rgb(page: Page, selector: str, rgb_triplet: str) -> None:
    matched = page.evaluate(
        """([sel, target]) => {
          const roots = Array.from(document.querySelectorAll(sel));
          const props = [
            "color",
            "backgroundColor",
            "borderColor",
            "borderTopColor",
            "borderRightColor",
            "borderBottomColor",
            "borderLeftColor",
            "outlineColor",
            "fill",
            "stroke",
          ];
          for (const root of roots) {
            const nodes = [root, ...root.querySelectorAll("*")];
            for (const el of nodes) {
              const style = window.getComputedStyle(el);
              for (const prop of props) {
                const value = style[prop];
                if (typeof value === "string" && value.includes(target)) {
                  return true;
                }
              }
            }
          }
          return false;
        }""",
        [selector, rgb_triplet],
    )
    assert matched, f"Expected RGB triplet {rgb_triplet!r} on {selector!r} or its descendants."


def _assert_obsidian_tokens_and_fonts(page: Page) -> None:
    body_bg = page.evaluate("() => window.getComputedStyle(document.body).backgroundColor")
    assert body_bg == "rgb(9, 13, 20)", f"Expected Obsidian canvas rgb(9, 13, 20), got {body_bg!r}"

    loaded_fonts = page.evaluate(
        """async () => {
          await document.fonts.ready;
          return Array.from(document.fonts)
            .filter((font) => font.status === "loaded")
            .map((font) => font.family.toLowerCase());
        }"""
    )
    assert any("inter" in family for family in loaded_fonts), (
        f"Expected Inter loaded in document.fonts, got {loaded_fonts!r}"
    )
    assert any("jetbrains mono" in family for family in loaded_fonts), (
        f"Expected JetBrains Mono loaded in document.fonts, got {loaded_fonts!r}"
    )


@pytest.fixture(scope="module")
def lakehouse_showcase_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out_dir = tmp_path_factory.mktemp("m4_lakehouse_showcase")
    trace_path = out_dir / "lakehouse_showcase.gbx.ndjson"
    receipt = run_lakehouse_pilot_offline(output_path=trace_path)
    assert receipt.passed is True
    assert receipt.within_2mb_budget is True
    return trace_path


@pytest.fixture(scope="module")
def m4_replay_server_url(
    prior_auth_fixture_path: Path,
    lakehouse_fixture_path: Path,
    lakehouse_showcase_path: Path,
) -> Iterator[str]:
    with _run_replay_server(
        [prior_auth_fixture_path, lakehouse_fixture_path, lakehouse_showcase_path]
    ) as base_url:
        yield base_url


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    _require_frontend_dist()
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch(headless=True)
        try:
            yield chromium
        finally:
            chromium.close()


def test_m4_visual_craft_capture_8_pngs_and_renderers(
    m4_replay_server_url: str,
    browser: Browser,
    tmp_path: Path,
) -> None:
    """Capture 4 deterministic M4 views x 2 viewports (8 PNGs) and audit all M4 renderers."""
    captured_files: list[str] = []
    capture_dir = tmp_path / "m4_screenshots"

    for width, height in VIEWPORTS:
        page, console_errors, page_errors, external_requests, _ = _new_monitored_page(
            browser,
            width=width,
            height=height,
        )
        try:
            # Load Lakehouse Showcase directly via URL query param
            page.goto(
                f"{m4_replay_server_url}/?trace=lakehouse_showcase&lens=customer",
                wait_until="networkidle",
            )
            _wait_workbench_ready(page)
            _assert_obsidian_tokens_and_fonts(page)

            # 1. TableDeltaView (Customer Lens): $0.00 parity, SHA-256 badge, <10 amber, lineage row
            page.get_by_test_id("lineage-selector").select_option("cohort_id")
            page.get_by_test_id("rail-node-duckdb_pyspark_parity").click()
            table_card = page.get_by_test_id("artifact-table_delta")
            expect(table_card).to_be_visible(timeout=10_000)
            expect(table_card).to_contain_text("$84,219,504.75")
            expect(table_card).to_contain_text("$0.00")

            parity_badge = page.get_by_test_id("table-delta-parity-badge")
            expect(parity_badge).to_be_visible()
            expect(parity_badge).to_contain_text("SHA-256 Parity Matched")
            _assert_element_or_descendant_has_rgb(
                page,
                '[data-testid="table-delta-parity-badge"]',
                "16, 185, 129",
            )

            suppressed = page.get_by_test_id("suppressed-cell-badge").first
            expect(suppressed).to_be_visible()
            expect(suppressed).to_contain_text("<10 (Suppressed)")
            _assert_element_or_descendant_has_rgb(
                page,
                '[data-testid="suppressed-cell-badge"]',
                "245, 158, 11",
            )

            assert page.locator('[data-lineage-row="true"]').count() >= 2
            expect(page.get_by_test_id("table-delta-developer-panel")).to_have_count(0)
            page.get_by_test_id("table-delta-snapshot-before").scroll_into_view_if_needed()
            _assert_zero_overflow_and_zero_leaks(page)

            shot1 = _capture_verified_png(
                page,
                f"01_table_delta_parity_customer_{width}x{height}.png",
                capture_dir,
                expected_size=(width, height),
            )
            captured_files.append(shot1.name)

            # Verify Developer Lens exposes 64-char SHA-256 panel on TableDeltaView
            page.get_by_test_id("lens-developer").click()
            expect(page.get_by_test_id("table-delta-developer-panel")).to_be_visible()

            # 2. MetricCompareView (Customer hides EngineTelemetry; Developer reveals all cards)
            page.get_by_test_id("lens-customer").click()
            page.get_by_test_id("rail-node-delta_perf_benchmark").click()
            page.get_by_test_id("artifact-tab-art-lh-mc-bar-pair").click()
            metric_card = page.get_by_test_id("artifact-metric_compare")
            expect(metric_card).to_be_visible(timeout=10_000)
            expect(page.get_by_test_id("metric-chart-bar_pair")).to_be_visible()
            expect(page.get_by_test_id("metric-engine-telemetry")).to_have_count(0)
            _assert_zero_svg_nan_attributes(page, '[data-testid="artifact-metric_compare"]')

            page.get_by_test_id("lens-developer").click()
            telemetry_panel = page.get_by_test_id("metric-engine-telemetry")
            expect(telemetry_panel).to_be_visible()
            expect(telemetry_panel).to_contain_text("0 B")
            expect(telemetry_panel).to_contain_text("v42")
            expect(telemetry_panel).to_contain_text("71.4%")

            expect(page.get_by_test_id("telemetry-footer")).to_be_visible()
            mlflow_href = page.get_by_test_id("deep-link-mlflow").get_attribute("href") or ""
            phoenix_href = page.get_by_test_id("deep-link-phoenix").get_attribute("href") or ""
            assert mlflow_href.startswith("http://127.0.0.1:5050")
            assert phoenix_href.startswith("http://127.0.0.1:6007")
            telemetry_panel.scroll_into_view_if_needed()
            _assert_zero_overflow_and_zero_leaks(page)

            shot2 = _capture_verified_png(
                page,
                f"02_metric_compare_telemetry_developer_{width}x{height}.png",
                capture_dir,
                expected_size=(width, height),
            )
            captured_files.append(shot2.name)

            # Audit all 3 remaining ChartHint SVG renderers via node artifact tabs
            for tab_id, chart_testid in (
                ("artifact-tab-art-lh-mc-partition-bars", "metric-chart-partition_bars"),
                ("artifact-tab-art-lh-mc-grid-skip", "metric-chart-grid_skip"),
                ("artifact-tab-art-lh-mc-gauge", "metric-chart-gauge"),
            ):
                page.get_by_test_id(tab_id).click()
                expect(page.get_by_test_id(chart_testid)).to_be_visible()
                _assert_zero_svg_nan_attributes(page, '[data-testid="artifact-metric_compare"]')

            # 3. RichVisualView (Customer Lens): plotly_json, geojson_map, markdown_table
            page.get_by_test_id("lens-customer").click()
            page.get_by_test_id("rail-node-executive_visual_pack").click()
            page.get_by_test_id("artifact-tab-art-lh-rv-plotly").click()
            visual_card = page.get_by_test_id("artifact-rich_visual")
            expect(visual_card).to_be_visible(timeout=10_000)
            expect(page.get_by_test_id("rich-visual-plotly")).to_be_visible()
            expect(page.get_by_test_id("rich-visual-kpis")).to_be_visible()
            expect(page.get_by_test_id("rich-visual-developer-spec")).to_have_count(0)
            _assert_zero_svg_nan_attributes(page, '[data-testid="rich-visual-plotly"]')
            page.get_by_test_id("rich-visual-plotly").scroll_into_view_if_needed()
            _assert_zero_overflow_and_zero_leaks(page)

            shot3 = _capture_verified_png(
                page,
                f"03_rich_visual_suite_customer_{width}x{height}.png",
                capture_dir,
                expected_size=(width, height),
            )
            captured_files.append(shot3.name)

            # Verify geojson_map and markdown_table renderers via node artifact tabs
            page.get_by_test_id("artifact-tab-art-lh-rv-geojson").click()
            geo_box = page.get_by_test_id("rich-visual-geojson")
            expect(geo_box).to_be_visible()
            assert geo_box.locator("svg path, svg circle").count() >= 4
            _assert_zero_svg_nan_attributes(page, '[data-testid="rich-visual-geojson"]')

            page.get_by_test_id("artifact-tab-art-lh-rv-markdown").click()
            md_box = page.get_by_test_id("rich-visual-markdown-table")
            expect(md_box).to_be_visible()
            expect(md_box.locator("table")).to_be_visible()
            expect(md_box).to_contain_text("$0.00")
            expect(md_box.get_by_test_id("suppressed-cell-badge").first).to_be_visible()

            # 4. CodeGateView (Developer Lens): spark_plan operator diff strip & 1-indexed lines
            page.get_by_test_id("lens-developer").click()
            page.get_by_test_id("rail-node-spark_explain_gate").click()
            code_card = page.get_by_test_id("artifact-code_gate")
            expect(code_card).to_be_visible(timeout=10_000)
            op_strip = page.get_by_test_id("spark-plan-operator-strip")
            expect(op_strip).to_be_visible()
            diff_chip = page.get_by_test_id("spark-plan-diff-chip").first
            expect(diff_chip).to_be_visible()
            expect(diff_chip).to_contain_text("SortMergeJoin -> BroadcastHashJoin")

            highlighted = page.get_by_test_id("code-gate-pre").locator('[data-highlighted="true"]')
            assert highlighted.count() >= 3
            expect(page.get_by_test_id("code-gate-ast-checks")).to_be_visible()
            page.get_by_test_id("operator-callout-6").scroll_into_view_if_needed()
            _assert_zero_overflow_and_zero_leaks(page)

            shot4 = _capture_verified_png(
                page,
                f"04_spark_plan_code_gate_developer_{width}x{height}.png",
                capture_dir,
                expected_size=(width, height),
            )
            captured_files.append(shot4.name)

            assert external_requests == [], f"Forbidden external CDN requests: {external_requests}"
            assert console_errors == [], f"Console errors at {width}x{height}: {console_errors}"
            assert page_errors == [], f"Page errors at {width}x{height}: {page_errors}"
        finally:
            page.context.close()

    assert len(captured_files) == 8


def _build_hostile_xss_trace(output_path: Path) -> Path:
    """Emit a synthetic trace embedding hostile XSS/SVG payloads across M4 renderers."""
    topology = TopologySpec(
        topology_id="topo-xss-probe-v1",
        pipeline_mode=PipelineMode.ETL,
        declares_synthetic_origin=True,
        nodes=[
            TopologyNode(
                node_id="origin_xss",
                label="Stage 0 XSS Probe",
                kind=NodeKind.SOURCE,
                stage=StageType.ORIGIN,
            ),
            TopologyNode(
                node_id="xss_render_pack",
                label="XSS Render Pack",
                kind=NodeKind.TRANSFORM,
                stage=StageType.GOLD,
            ),
        ],
        edges=[
            TopologyEdge(edge_id="xss-e-1", source="origin_xss", target="xss_render_pack"),
        ],
    )
    img_payload = "<img src=x onerror='window.__gbxXss=1'>"
    script_payload = "<script>window.__gbxXss=2</script>"
    js_link = "[Click Me](" + "java" + "script:window.__gbxXss=3)"
    data_link = "[Data Link](data:text/html,<script>window.__gbxXss=4</script>)"

    cfg = GlassboxRuntimeConfig()
    sink = NdjsonSink(output_path, max_bytes=cfg.max_bundle_bytes)
    emitter = GlassboxEmitter(
        repo_id="glassbox-flow-xss-probe",
        access_context=default_access_context(),
        sink=sink,
        strict_scrub=True,
        default_lineage_keys={"probe_id": "xss-01"},
        runtime_config=cfg,
        probe_active_telemetry=False,
    )

    with (
        emitter,
        emitter.run(
            thread_id="thread-xss-01",
            run_id="run-xss-01",
            node_id="origin_xss",
            stage=StageType.ORIGIN,
            finish_node_id="xss_render_pack",
            finish_stage=StageType.GOLD,
        ),
    ):
        emitter.declare_topology(topology, node_id="origin_xss", stage=StageType.ORIGIN)
        build_stage0_builder().emit(
            emitter,
            artifact_id="art-xss-origin",
            node_id="origin_xss",
            business_caption="Synthetic XSS test origin (zero PHI).",
        )
        emitter.emit_edge_traversed(
            edge_id="xss-e-1",
            source_node_id="origin_xss",
            target_node_id="xss_render_pack",
            stage=StageType.GOLD,
        )

        # 1. Hostile TableDeltaArtifact
        table_art = build_table_delta_artifact(
            table_name=f"gold_xss_{img_payload}",
            before_label="Ref",
            after_label="Cand",
            columns=[
                TableColumnSchema(name="cohort_id", value_type=ColumnValueType.STRING),
                TableColumnSchema(name="amount_usd", value_type=ColumnValueType.DECIMAL_STR),
            ],
            before_rows=[{"cohort_id": img_payload, "amount_usd": "0.00"}],
            after_rows=[{"cohort_id": img_payload, "amount_usd": "0.00"}],
            decimal_columns=("amount_usd",),
        )
        emitter.emit_artifact(
            artifact_id="art-xss-table",
            role=ArtifactRole.INTERMEDIATE,
            payload=table_art,
            business_caption=f"Table XSS test {script_payload}",
            node_id="xss_render_pack",
            stage=StageType.GOLD,
            lens_hint=LensHint.BOTH,
        )

        # 2. Hostile plotly_json with zero-span coordinates
        plotly_art = RichVisualArtifact(
            renderer=VisualRenderer.PLOTLY_JSON,
            spec={
                "data": [
                    {
                        "type": "bar",
                        "name": img_payload,
                        "x": [script_payload],
                        "y": [0],
                        "marker": {"color": "url(javascript:alert(1))"},
                    }
                ],
                "layout": {"title": f"Chart {img_payload} {script_payload}"},
            },
            caption=f"Plotly XSS probe {img_payload}",
            summary_kpis=[SummaryKpi(label=img_payload, value="0.00", tone=KpiTone.POSITIVE)],
        )
        emitter.emit_artifact(
            artifact_id="art-xss-plotly",
            role=ArtifactRole.OUTPUT,
            payload=plotly_art,
            business_caption="Plotly XSS sanitization check.",
            node_id="xss_render_pack",
            stage=StageType.GOLD,
        )

        # 3. Hostile geojson_map with single point (zero-span bounding box)
        geo_art = RichVisualArtifact(
            renderer=VisualRenderer.GEOJSON_MAP,
            spec={
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [-73.8, 42.8]},
                        "properties": {"label": img_payload, "note": script_payload},
                    }
                ],
            },
            caption="GeoJSON single-point zero-span & XSS check.",
        )
        emitter.emit_artifact(
            artifact_id="art-xss-geojson",
            role=ArtifactRole.OUTPUT,
            payload=geo_art,
            business_caption="GeoJSON XSS sanitization check.",
            node_id="xss_render_pack",
            stage=StageType.GOLD,
        )

        # 4. Hostile markdown_table with javascript:/data: links & HTML tags
        md_art = RichVisualArtifact(
            renderer=VisualRenderer.MARKDOWN_TABLE,
            spec="\n".join(
                [
                    "| Field | Payload |",
                    "| --- | --- |",
                    f"| ImgTag | {img_payload} |",
                    f"| ScriptTag | {script_payload} |",
                    f"| JsLink | {js_link} |",
                    f"| DataLink | {data_link} |",
                ]
            ),
            caption="Markdown XSS & link allowlist check.",
        )
        emitter.emit_artifact(
            artifact_id="art-xss-markdown",
            role=ArtifactRole.OUTPUT,
            payload=md_art,
            business_caption="Markdown XSS sanitization check.",
            node_id="xss_render_pack",
            stage=StageType.GOLD,
        )

    return output_path


def test_m4_xss_sanitization_and_svg_numeric_guards(
    browser: Browser,
    tmp_path: Path,
) -> None:
    """Verify zero XSS execution, zero dangerous DOM sinks, and zero NaN SVG attributes."""
    xss_trace = _build_hostile_xss_trace(tmp_path / "xss_probe.gbx.ndjson")

    with _run_replay_server([xss_trace]) as base_url:
        page, console_errors, page_errors, external_requests, _ = _new_monitored_page(
            browser,
            width=1440,
            height=900,
        )
        try:
            page.goto(f"{base_url}/", wait_until="networkidle")
            _wait_workbench_ready(page)
            page.get_by_test_id("rail-node-xss_render_pack").click()

            for tab_id, expected_testid in (
                ("artifact-tab-art-xss-table", "artifact-table_delta"),
                ("artifact-tab-art-xss-plotly", "rich-visual-plotly"),
                ("artifact-tab-art-xss-geojson", "rich-visual-geojson"),
                ("artifact-tab-art-xss-markdown", "rich-visual-markdown-table"),
            ):
                page.get_by_test_id(tab_id).click()
                expect(page.get_by_test_id(expected_testid)).to_be_visible(timeout=5_000)
                _assert_zero_svg_nan_attributes(page, f'[data-testid="{expected_testid}"]')

                xss_findings = page.evaluate(
                    """() => {
                      const root = document.getElementById("root");
                      if (!root) return { missingRoot: true };
                      const scripts = root.querySelectorAll("script, iframe, foreignObject").length;
                      const onHandlers = root.querySelectorAll(
                        "[onerror],[onload],[onclick]"
                      ).length;
                      const badHrefs = Array.from(root.querySelectorAll("a[href]"))
                        .map((a) => a.getAttribute("href") || "")
                        .filter((h) => /^\\s*(javascript:|data:|vbscript:)/i.test(h));
                      return {
                        flag: window.__gbxXss ?? null,
                        scripts,
                        onHandlers,
                        badHrefs,
                      };
                    }"""
                )
                assert xss_findings["flag"] is None, f"XSS executed: {xss_findings}"
                assert xss_findings["scripts"] == 0, f"Dangerous tags injected: {xss_findings}"
                assert xss_findings["onHandlers"] == 0, f"Inline handlers found: {xss_findings}"
                assert xss_findings["badHrefs"] == [], f"Dangerous hrefs found: {xss_findings}"

            assert external_requests == [], (
                f"External requests during XSS probe: {external_requests}"
            )
            assert console_errors == [], f"Console errors during XSS probe: {console_errors}"
            assert page_errors == [], f"Page errors during XSS probe: {page_errors}"
        finally:
            page.context.close()


def test_m4_multi_scenario_subpath_export_and_zero_cdn(
    prior_auth_fixture_path: Path,
    lakehouse_fixture_path: Path,
    lakehouse_showcase_path: Path,
    browser: Browser,
    tmp_path: Path,
) -> None:
    """Export all 3 traces to /subpath-demo/ with --title and verify zero /api/* & zero CDN."""
    dist_dir = _require_frontend_dist()
    site_root = tmp_path / "site"
    subpath_out = site_root / "subpath-demo"

    runner = CliRunner()
    export_res = runner.invoke(
        cli_app,
        [
            "export",
            str(prior_auth_fixture_path),
            str(lakehouse_fixture_path),
            str(lakehouse_showcase_path),
            "--out",
            str(subpath_out),
            "--dist-dir",
            str(dist_dir),
            "--title",
            "glassbox-flow M4 Demo",
            "--json",
        ],
    )
    assert export_res.exit_code == 0, export_res.output
    payload = json.loads(export_res.output)
    assert payload["passed"] is True
    assert payload["trace_count"] == 3
    assert payload["title"] == "glassbox-flow M4 Demo"
    assert payload["total_trace_bytes"] > 0
    assert len(payload["trace_receipts"]) == 3
    assert (subpath_out / ".nojekyll").is_file()
    assert (subpath_out / "traces" / "manifest.json").is_file()

    handler = functools.partial(_QuietStaticHandler, directory=str(site_root))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = int(httpd.server_address[1])
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    http_errors: list[tuple[int, str]] = []
    page, console_errors, page_errors, external_requests, api_requests = _new_monitored_page(
        browser,
        width=1440,
        height=900,
    )
    page.on(
        "response",
        lambda resp: http_errors.append((resp.status, resp.url)) if resp.status >= 400 else None,
    )

    try:
        page.goto(f"http://127.0.0.1:{port}/subpath-demo/", wait_until="networkidle")
        _wait_workbench_ready(page)
        assert page.title() == "glassbox-flow M4 Demo"
        expect(page.get_by_test_id("static-export-badge")).to_be_visible()

        # Switch across all 3 bundled scenarios
        selector = page.get_by_test_id("trace-selector")
        selector.select_option("lakehouse_golden")
        page.get_by_test_id("rail-node-duckdb_pyspark_parity").wait_for(
            state="visible",
            timeout=10_000,
        )
        selector.select_option("lakehouse_showcase")
        page.get_by_test_id("rail-node-executive_visual_pack").wait_for(
            state="visible",
            timeout=10_000,
        )

        # Open RichVisualView & Developer Lens to verify static-export local-link hint
        page.get_by_test_id("rail-node-executive_visual_pack").click()
        expect(page.get_by_test_id("artifact-rich_visual")).to_be_visible()
        page.get_by_test_id("lens-developer").click()
        expect(page.get_by_test_id("telemetry-static-export-hint")).to_be_visible()
        expect(page.get_by_test_id("deep-link-mlflow")).to_be_visible()
        expect(page.get_by_test_id("deep-link-phoenix")).to_be_visible()

        _assert_zero_overflow_and_zero_leaks(page)
        assert api_requests == [], f"Static export issued forbidden /api/* calls: {api_requests}"
        assert external_requests == [], (
            f"Static export issued external CDN calls: {external_requests}"
        )
        assert http_errors == [], f"Static export HTTP >= 400 errors: {http_errors}"
        assert console_errors == [], f"Static export console errors: {console_errors}"
        assert page_errors == [], f"Static export page errors: {page_errors}"
    finally:
        page.context.close()
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5.0)
