"""Playwright E2E visual craft, dual-lens, keyboard, and subpath static-export gate (M2)."""

from __future__ import annotations

import contextlib
import functools
import os
import re
import socket
import threading
import time
from collections.abc import Iterator
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Final

import httpx
import pytest
import uvicorn
from playwright.sync_api import Browser, Page, expect, sync_playwright
from typer.testing import CliRunner

from src.cli import app as cli_app
from src.contracts.schemas import GlassboxRuntimeConfig
from src.server import create_replay_app, prepare_validated_traces

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[2]
FRONTEND_DIST: Final[Path] = REPO_ROOT / "frontend" / "dist"
SCREENSHOT_DIR: Final[Path] = REPO_ROOT / "docs" / "screenshots" / "m2"
VIEWPORTS: Final[tuple[tuple[int, int], ...]] = ((1440, 900), (1280, 720))
_PNG_MAGIC: Final[bytes] = b"\x89PNG\r\n\x1a\n"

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


def _require_frontend_dist() -> Path:
    dist_index = FRONTEND_DIST / "index.html"
    if not dist_index.is_file():
        pytest.fail(
            "frontend/dist/index.html is missing — zero test softening policy prohibits skipping. "
            "Run 'cd frontend && npm run build' before running E2E visual craft tests."
        )
    return FRONTEND_DIST


def _poll_health(base_url: str, *, thread: threading.Thread, deadline_s: float = 8.0) -> None:
    deadline = time.monotonic() + deadline_s
    last_err: str = "no response yet"
    while time.monotonic() < deadline:
        if not thread.is_alive():
            raise RuntimeError("Replay server daemon thread exited unexpectedly during startup.")
        try:
            resp = httpx.get(f"{base_url}/api/health", timeout=0.5)
            if resp.status_code == 200:
                return
            last_err = f"HTTP {resp.status_code}"
        except httpx.HTTPError as exc:
            last_err = f"{type(exc).__name__}: {exc}"
        time.sleep(0.05)
    raise TimeoutError(
        f"Replay server did not become healthy within {deadline_s:.1f}s ({last_err})."
    )


@pytest.fixture(scope="module")
def replay_server_url(
    prior_auth_fixture_path: Path,
    lakehouse_fixture_path: Path,
) -> Iterator[str]:
    """Run create_replay_app() on an ephemeral loopback socket with tight health polling."""
    dist_dir = _require_frontend_dist()
    config = GlassboxRuntimeConfig()
    prepared, reports = prepare_validated_traces(
        [prior_auth_fixture_path, lakehouse_fixture_path],
        config=config,
    )
    assert len(prepared) == 2 and all(report.passed for report in reports)
    assert prepared[0].trace_id == "prior_auth_golden"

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
        name="glassbox-e2e-replay",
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


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    """Launch headless Chromium once for the M2 visual craft suite."""
    _require_frontend_dist()
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch(headless=True)
        try:
            yield chromium
        finally:
            chromium.close()


def _new_monitored_page(
    browser: Browser,
    *,
    width: int,
    height: int,
) -> tuple[Page, list[str], list[str]]:
    context = browser.new_context(viewport={"width": width, "height": height})
    context.add_init_script(_WEBGL_SPY_SCRIPT)
    page = context.new_page()
    console_errors: list[str] = []
    page_errors: list[str] = []

    page.on(
        "console",
        lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
    )
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    return page, console_errors, page_errors


def _wait_workbench_ready(page: Page) -> None:
    page.get_by_test_id("glassbox-app").wait_for(state="visible", timeout=10_000)
    page.locator('[data-testid="pipeline-rail"][data-rail-ready="true"]').wait_for(
        state="visible",
        timeout=10_000,
    )
    page.evaluate("() => document.fonts.ready")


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

    surface_match = page.evaluate(
        """() => {
          const testIds = ["header-bar", "artifact-stage", "telemetry-footer", "scrubber-bar"];
          for (const id of testIds) {
            const root = document.querySelector(`[data-testid="${id}"]`);
            if (!root) continue;
            const candidates = [root, ...root.querySelectorAll("*")];
            for (const el of candidates) {
              if (window.getComputedStyle(el).backgroundColor === "rgb(17, 24, 39)") {
                return true;
              }
            }
          }
          return false;
        }"""
    )
    assert surface_match, "Expected Obsidian primary surface rgb(17, 24, 39) on workbench panels."

    loaded_fonts = page.evaluate(
        """async () => {
          await document.fonts.ready;
          return Array.from(document.fonts)
            .filter((font) => font.status === "loaded")
            .map((font) => font.family.toLowerCase());
        }"""
    )
    assert any("inter" in family for family in loaded_fonts), (
        f"Expected Inter / Inter Variable loaded in document.fonts, got {loaded_fonts!r}"
    )
    assert any("jetbrains mono" in family for family in loaded_fonts), (
        f"Expected JetBrains Mono loaded in document.fonts, got {loaded_fonts!r}"
    )

    counter_font_numeric = page.evaluate(
        """() => {
          const el = document.querySelector('[data-testid="scrubber-counter"]');
          return el ? window.getComputedStyle(el).fontVariantNumeric : "";
        }"""
    )
    assert "tabular-nums" in counter_font_numeric, (
        f"Expected tabular-nums on scrubber-counter, got {counter_font_numeric!r}"
    )


def _should_update_screenshots() -> bool:
    return os.environ.get("GLASSBOX_UPDATE_SCREENSHOTS", "0").strip().lower() in {
        "1",
        "true",
        "yes",
    }


def _assert_valid_png(path: Path, *, label: str) -> None:
    assert path.is_file(), f"{label} {path.name} is missing."
    data = path.read_bytes()
    assert len(data) > 10_000, f"{label} {path.name} is unexpectedly small ({len(data)} bytes)."
    assert data.startswith(_PNG_MAGIC), f"{label} {path.name} has an invalid PNG magic header."


def _capture_verified_png(page: Page, filename: str, capture_dir: Path) -> Path:
    if _should_update_screenshots():
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        target = SCREENSHOT_DIR / filename
        page.screenshot(path=str(target), full_page=False)
        _assert_valid_png(target, label="Updated screenshot")
        return target

    capture_dir.mkdir(parents=True, exist_ok=True)
    fresh = capture_dir / filename
    page.screenshot(path=str(fresh), full_page=False)
    _assert_valid_png(fresh, label="Captured screenshot")

    baseline = SCREENSHOT_DIR / filename
    _assert_valid_png(baseline, label="Committed baseline screenshot")
    return fresh


def test_m2_visual_craft_capture_8_pngs_and_tokens(
    replay_server_url: str,
    browser: Browser,
    tmp_path: Path,
) -> None:
    """Capture all 8 M2 visual craft screenshots across 1440x900 & 1280x720 with strict audits."""
    capture_dir = tmp_path / "m2_screenshots"
    captured_files: list[str] = []

    for width, height in VIEWPORTS:
        page, console_errors, page_errors = _new_monitored_page(
            browser,
            width=width,
            height=height,
        )
        try:
            # 1. Stage 0 origin_synthea (Customer Lens)
            page.goto(f"{replay_server_url}/", wait_until="networkidle")
            _wait_workbench_ready(page)
            expect(page.get_by_test_id("header-bar")).to_be_visible()
            expect(page.get_by_test_id("zero-phi-badge")).to_be_visible()
            expect(page.get_by_test_id("access-context-pill")).to_be_visible()
            expect(page.get_by_test_id("artifact-source_manifest")).to_be_visible()
            expect(page.get_by_test_id("scrubber-bar")).to_be_visible()
            expect(page.get_by_test_id("telemetry-footer")).to_be_hidden()

            _assert_obsidian_tokens_and_fonts(page)
            _assert_zero_overflow_and_zero_leaks(page)
            shot1 = _capture_verified_png(
                page,
                f"01_stage0_origin_customer_{width}x{height}.png",
                capture_dir,
            )
            captured_files.append(shot1.name)

            # 2. Policy grounding @ langgraph_policy_eval iter 2 (Customer Lens)
            page.goto(
                f"{replay_server_url}/?trace=prior_auth_golden&step=17&lens=customer",
                wait_until="networkidle",
            )
            _wait_workbench_ready(page)
            expect(page.get_by_test_id("artifact-text_provenance")).to_be_visible()
            expect(page.get_by_test_id("node-iter-langgraph_policy_eval-2")).to_be_visible()
            expect(page.get_by_test_id("node-iter-langgraph_policy_eval-2")).to_contain_text("2")

            retry_edge = page.get_by_test_id("rail-edge-e-eval-retry")
            retry_edge.wait_for(state="attached", timeout=10_000)
            retry_box = retry_edge.bounding_box()
            assert retry_box is not None and (retry_box["width"] > 0 or retry_box["height"] > 0)
            expect(page.get_by_test_id("cyclic-badge-e-eval-retry")).to_be_visible()

            animate_motion_count = page.evaluate(
                """() => Array.from(document.querySelectorAll("svg *"))
                .filter((el) => el.localName.toLowerCase() === "animatemotion").length"""
            )
            assert animate_motion_count >= 1, (
                "Expected declarative SVG <animateMotion> element for packet traversal."
            )

            _assert_element_or_descendant_has_rgb(
                page,
                '[data-polarity="contradicts"]',
                "239, 68, 68",
            )
            zero_math = page.get_by_test_id("zero-math-rule-card")
            expect(zero_math).to_be_visible()
            expect(zero_math).to_contain_text("21")
            expect(zero_math).to_contain_text("42")

            _assert_zero_overflow_and_zero_leaks(page)
            shot2 = _capture_verified_png(
                page,
                f"02_policy_grounding_customer_{width}x{height}.png",
                capture_dir,
            )
            captured_files.append(shot2.name)

            # 3. HITL Interlock @ hitl_escalation_gate (Customer Lens)
            page.goto(
                f"{replay_server_url}/?trace=prior_auth_golden&step=24&lens=customer",
                wait_until="networkidle",
            )
            _wait_workbench_ready(page)
            hitl_card = page.get_by_test_id("artifact-hitl_decision")
            expect(hitl_card).to_be_visible()
            expect(page.get_by_test_id("hitl-interlock-banner")).to_be_visible()
            _assert_element_or_descendant_has_rgb(
                page,
                '[data-testid="hitl-interlock-banner"]',
                "245, 158, 11",
            )
            hitl_text = hitl_card.inner_text().lower()
            assert "autonomous" in hitl_text and "blocked" in hitl_text
            expect(page.get_by_test_id("hitl-readonly-badge")).to_be_visible()

            disabled_action_count = hitl_card.locator(
                'button:disabled, button[aria-disabled="true"]'
            ).count()
            assert disabled_action_count >= 4, (
                f"Expected >= 4 disabled read-only HITL action buttons, got {disabled_action_count}"
            )
            expect(page.get_by_test_id("hitl-evidence-art-pa-text-002")).to_be_enabled()

            _assert_zero_overflow_and_zero_leaks(page)
            shot3 = _capture_verified_png(
                page,
                f"03_hitl_interlock_customer_{width}x{height}.png",
                capture_dir,
            )
            captured_files.append(shot3.name)

            # 4. Developer Lens Inspector @ langgraph_policy_eval iter 2 (json_state)
            page.goto(
                f"{replay_server_url}/?trace=prior_auth_golden&step=19&lens=customer",
                wait_until="networkidle",
            )
            _wait_workbench_ready(page)
            expect(page.get_by_test_id("artifact-json_state")).to_be_visible()
            expect(page.get_by_test_id("json-state-diff-toggle")).to_be_visible()
            expect(page.get_by_test_id("json-state-patch-panel")).to_be_hidden()

            page.get_by_test_id("lens-developer").click()
            expect(page.get_by_test_id("json-state-patch-panel")).to_be_visible()
            expect(page.get_by_test_id("telemetry-footer")).to_be_visible()

            mlflow_href = page.get_by_test_id("deep-link-mlflow").get_attribute("href") or ""
            phoenix_href = page.get_by_test_id("deep-link-phoenix").get_attribute("href") or ""
            assert mlflow_href.startswith("http://127.0.0.1:5050"), (
                f"Expected MLflow :5050 deep link, got {mlflow_href!r}"
            )
            assert phoenix_href.startswith("http://127.0.0.1:6007"), (
                f"Expected Phoenix :6007 deep link, got {phoenix_href!r}"
            )

            _assert_zero_overflow_and_zero_leaks(page)
            shot4 = _capture_verified_png(
                page,
                f"04_developer_lens_inspector_{width}x{height}.png",
                capture_dir,
            )
            captured_files.append(shot4.name)

            assert console_errors == [], f"Console errors at {width}x{height}: {console_errors}"
            assert page_errors == [], f"Uncaught page errors at {width}x{height}: {page_errors}"
        finally:
            page.context.close()

    assert len(captured_files) == 8


def test_m2_lakehouse_switch_code_gate_and_table_delta(
    replay_server_url: str,
    browser: Browser,
) -> None:
    """Switch to lakehouse_golden and audit CodeGateView (spark_plan) and TableDelta suppression."""
    page, console_errors, page_errors = _new_monitored_page(browser, width=1440, height=900)
    try:
        page.goto(f"{replay_server_url}/", wait_until="networkidle")
        _wait_workbench_ready(page)

        page.get_by_test_id("trace-selector").select_option("lakehouse_golden")
        page.get_by_test_id("rail-node-duckdb_pyspark_parity").wait_for(
            state="visible",
            timeout=10_000,
        )
        _wait_workbench_ready(page)
        expect(page.get_by_test_id("artifact-source_manifest")).to_be_visible()

        # TableDeltaArtifact with 0.00 decimal_str parity and <10 (Suppressed) amber badge
        page.get_by_test_id("rail-node-duckdb_pyspark_parity").click()
        table_card = page.get_by_test_id("artifact-table_delta")
        expect(table_card).to_be_visible()
        expect(table_card).to_contain_text("0.00")

        suppressed_badge = page.get_by_test_id("suppressed-cell-badge").first
        expect(suppressed_badge).to_be_visible()
        expect(suppressed_badge).to_contain_text("<10 (Suppressed)")
        _assert_element_or_descendant_has_rgb(
            page,
            '[data-testid="suppressed-cell-badge"]',
            "245, 158, 11",
        )

        # CodeGateArtifact (spark_plan) with 1-indexed highlighted operator lines
        page.get_by_test_id("rail-node-spark_explain_gate").click()
        expect(page.get_by_test_id("artifact-code_gate")).to_be_visible()
        code_pre = page.get_by_test_id("code-gate-pre")
        expect(code_pre).to_be_visible()
        highlighted_lines = code_pre.locator('[data-highlighted="true"]')
        highlighted_lines.first.wait_for(state="visible", timeout=5_000)
        assert highlighted_lines.count() >= 1, (
            "Expected at least one 1-indexed [data-highlighted='true'] line in spark_plan."
        )

        _assert_zero_overflow_and_zero_leaks(page)
        assert console_errors == []
        assert page_errors == []
    finally:
        page.context.close()


def test_m2_record_threading_hitl_jump_and_keyboard_shortcuts(
    replay_server_url: str,
    browser: Browser,
) -> None:
    """Verify lineage record threading, HITL evidence deep-jump, and keyboard controls."""
    page, console_errors, page_errors = _new_monitored_page(browser, width=1440, height=900)
    try:
        # Record Threading via lineage-selector
        page.goto(f"{replay_server_url}/", wait_until="networkidle")
        _wait_workbench_ready(page)

        lineage_select = page.get_by_test_id("lineage-selector")
        expect(lineage_select).to_be_visible()
        option_values: list[str] = lineage_select.evaluate(
            "el => Array.from(el.options).map((o) => o.value).filter((v) => v && v.trim() !== '')"
        )
        assert option_values, "Expected at least one selectable lineage_key in lineage-selector."
        lineage_select.select_option(option_values[0])
        page.locator('[data-lineage-match="true"]').first.wait_for(
            state="attached",
            timeout=5_000,
        )
        assert page.locator('[data-lineage-match="true"]').count() >= 1, (
            "Expected [data-lineage-match='true'] highlights after selecting a lineage_key."
        )

        # Blur select so keyboard shortcuts are handled by the global workbench listener
        page.evaluate("() => { if (document.activeElement) document.activeElement.blur(); }")

        # Keyboard shortcuts: ArrowRight, ArrowLeft, Space, 0, L, R
        counter = page.get_by_test_id("scrubber-counter")
        initial_counter = counter.inner_text()

        page.keyboard.press("ArrowRight")
        expect(counter).not_to_have_text(initial_counter)

        page.keyboard.press("ArrowLeft")
        expect(counter).to_have_text(initial_counter)

        play_btn = page.get_by_test_id("scrubber-play")
        assert play_btn.get_attribute("data-playing") == "false"
        page.keyboard.press("Space")
        expect(play_btn).to_have_attribute("data-playing", "true")
        page.keyboard.press("Space")
        expect(play_btn).to_have_attribute("data-playing", "false")

        page.keyboard.press("ArrowRight")
        page.keyboard.press("ArrowRight")
        page.keyboard.press("0")
        expect(page.get_by_test_id("artifact-source_manifest")).to_be_visible()

        lens_host = page.locator("[data-lens]").first
        lens_before = lens_host.get_attribute("data-lens")
        assert lens_before in {"customer", "developer"}
        expected_after = "developer" if lens_before == "customer" else "customer"
        page.keyboard.press("l")
        expect(lens_host).to_have_attribute("data-lens", expected_after)
        page.keyboard.press("l")
        expect(lens_host).to_have_attribute("data-lens", lens_before)

        rail = page.get_by_test_id("pipeline-rail")
        expect(rail).to_have_attribute("data-rail-expanded", "false")
        page.keyboard.press("r")
        expect(rail).to_have_attribute("data-rail-expanded", "true")
        page.keyboard.press("r")
        expect(rail).to_have_attribute("data-rail-expanded", "false")

        # HITL evidence deep-jump: clicking hitl-evidence-art-pa-text-002 jumps to text_provenance
        page.goto(
            f"{replay_server_url}/?trace=prior_auth_golden&step=24&lens=customer",
            wait_until="networkidle",
        )
        _wait_workbench_ready(page)
        expect(page.get_by_test_id("artifact-hitl_decision")).to_be_visible()
        page.get_by_test_id("hitl-evidence-art-pa-text-002").click()
        expect(page.get_by_test_id("artifact-text_provenance")).to_be_visible()

        _assert_zero_overflow_and_zero_leaks(page)
        assert console_errors == []
        assert page_errors == []
    finally:
        page.context.close()


def test_m2_subpath_static_export_e2e(
    prior_auth_fixture_path: Path,
    lakehouse_fixture_path: Path,
    browser: Browser,
    tmp_path: Path,
) -> None:
    """Export both fixtures to a nested subpath and verify zero-backend static playback."""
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
            "--out",
            str(subpath_out),
            "--dist-dir",
            str(dist_dir),
            "--json",
        ],
    )
    assert export_res.exit_code == 0, export_res.output
    assert (subpath_out / ".nojekyll").is_file()
    assert (subpath_out / "traces" / "manifest.json").is_file()
    assert not (subpath_out / "manifest.json").exists()

    handler = functools.partial(_QuietStaticHandler, directory=str(site_root))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = int(httpd.server_address[1])
    thread = threading.Thread(
        target=httpd.serve_forever,
        daemon=True,
        name="glassbox-e2e-static",
    )
    thread.start()

    http_errors: list[tuple[int, str]] = []
    page, console_errors, page_errors = _new_monitored_page(browser, width=1440, height=900)
    page.on(
        "response",
        lambda resp: http_errors.append((resp.status, resp.url)) if resp.status >= 400 else None,
    )

    try:
        page.goto(f"http://127.0.0.1:{port}/subpath-demo/", wait_until="networkidle")
        _wait_workbench_ready(page)
        expect(page.get_by_test_id("artifact-source_manifest")).to_be_visible()
        expect(page.get_by_test_id("artifact-source_manifest")).to_contain_text("Synthea")

        page.get_by_test_id("trace-selector").select_option("lakehouse_golden")
        page.get_by_test_id("rail-node-origin_zipfian").wait_for(state="visible", timeout=10_000)
        _wait_workbench_ready(page)
        expect(page.get_by_test_id("artifact-source_manifest")).to_be_visible()
        expect(page.get_by_test_id("artifact-source_manifest")).to_contain_text("Zipfian")

        _assert_zero_overflow_and_zero_leaks(page)
        assert http_errors == [], f"Subpath static export HTTP >= 400 errors: {http_errors}"
        assert console_errors == [], f"Subpath static export console errors: {console_errors}"
        assert page_errors == [], f"Subpath static export page errors: {page_errors}"
    finally:
        page.context.close()
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5.0)
