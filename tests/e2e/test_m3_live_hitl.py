"""Playwright E2E live AG-UI 1.0 SSE streaming, interactive HITL, and export gate (M3)."""

from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import socket
import sys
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

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from examples.prior_auth_pilot.pilot_runner import build_pilot_run_factory  # noqa: E402
from examples.prior_auth_pilot.stage0_loader import AVAILABLE_PILOT_CASES  # noqa: E402

from src.cli import app as cli_app  # noqa: E402
from src.contracts.schemas import MAX_BUNDLE_BYTES, GlassboxRuntimeConfig  # noqa: E402
from src.server import LiveRunHub, create_live_app  # noqa: E402

FRONTEND_DIST: Final[Path] = REPO_ROOT / "frontend" / "dist"
SCREENSHOT_DIR: Final[Path] = REPO_ROOT / "docs" / "screenshots" / "m3"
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
    """Silent static file handler for exported bundle read-only verification."""

    def log_message(self, format: str, *args: object) -> None:
        _ = (format, args)


def _require_frontend_dist() -> Path:
    dist_index = FRONTEND_DIST / "index.html"
    if not dist_index.is_file():
        pytest.fail(
            "frontend/dist/index.html is missing — zero test softening policy prohibits skipping. "
            "Run 'cd frontend && npm run build' before running M3 Live HITL E2E tests."
        )
    return FRONTEND_DIST


def _poll_health(base_url: str, *, thread: threading.Thread, deadline_s: float = 8.0) -> None:
    deadline = time.monotonic() + deadline_s
    last_err = "no response yet"
    while time.monotonic() < deadline:
        if not thread.is_alive():
            raise RuntimeError("Live server daemon thread exited unexpectedly during startup.")
        try:
            with httpx.Client(timeout=0.5, trust_env=False) as client:
                resp = client.get(f"{base_url}/api/health")
            if resp.status_code == 200:
                return
            last_err = f"HTTP {resp.status_code}"
        except httpx.HTTPError as exc:
            last_err = f"{type(exc).__name__}: {exc}"
        time.sleep(0.05)
    raise TimeoutError(f"Live server did not become healthy within {deadline_s:.1f}s ({last_err}).")


def _new_monitored_page(
    browser: Browser,
    *,
    width: int,
    height: int,
) -> tuple[Page, list[str], list[str], list[str]]:
    context = browser.new_context(viewport={"width": width, "height": height})
    context.add_init_script(_WEBGL_SPY_SCRIPT)
    page = context.new_page()
    console_errors: list[str] = []
    page_errors: list[str] = []
    api_requests: list[str] = []

    page.on(
        "console",
        lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
    )
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on(
        "request",
        lambda req: api_requests.append(req.url) if "/api/" in req.url else None,
    )
    return page, console_errors, page_errors, api_requests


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


def _bind_live_socket() -> tuple[socket.socket, int]:
    use_ephemeral = os.environ.get("GLASSBOX_E2E_EPHEMERAL_PORT", "0").strip().lower() in {
        "1",
        "true",
        "yes",
    }
    target_port = 0 if use_ephemeral else 8130
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("127.0.0.1", target_port))
    except OSError as exc:
        sock.close()
        pytest.fail(
            f"Could not bind 127.0.0.1:{target_port} for M3 Live HITL E2E ({exc}). "
            "Stop any conflicting server on :8130 or set GLASSBOX_E2E_EPHEMERAL_PORT=1."
        )
    sock.listen(128)
    actual_port = int(sock.getsockname()[1])
    return sock, actual_port


@pytest.fixture(scope="module")
def live_server_fixture(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[str, Path]]:
    """Run create_live_app() with Prior-Auth pilot on 127.0.0.1:8130 (or ephemeral opt-in)."""
    dist_dir = _require_frontend_dist()
    record_dir = tmp_path_factory.mktemp("m3_live_recordings")
    record_path = record_dir / "prior_auth_live_e2e.gbx.ndjson"

    sock, port = _bind_live_socket()
    config = GlassboxRuntimeConfig(host="127.0.0.1", port=port)
    hub = LiveRunHub(config=config)
    run_factory = build_pilot_run_factory(
        default_case_id="conflicting_pcp_specialist",
        step_delay_s=0.06,
    )
    live_app = create_live_app(
        hub,
        dist_dir=dist_dir,
        config=config,
        run_factory=run_factory,
        available_cases=AVAILABLE_PILOT_CASES,
        allow_record_path=False,
        default_record_path=record_path,
    )

    uv_config = uvicorn.Config(
        live_app,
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
        name="glassbox-e2e-live",
    )
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    try:
        _poll_health(base_url, thread=thread, deadline_s=8.0)
        yield base_url, record_path
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)
        with contextlib.suppress(OSError):
            sock.close()


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    """Launch headless Chromium once for the M3 Live HITL E2E suite."""
    _require_frontend_dist()
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch(headless=True)
        try:
            yield chromium
        finally:
            chromium.close()


def _wait_recorded_file_ready(base_url: str, run_id: str, record_path: Path) -> None:
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        with httpx.Client(timeout=1.0, trust_env=False) as client:
            resp = client.get(f"{base_url}/api/glassbox/runs/{run_id}")
        if (
            resp.status_code == 200
            and resp.json().get("status") == "completed"
            and record_path.is_file()
            and record_path.stat().st_size > 0
        ):
            return
        time.sleep(0.05)
    pytest.fail(
        f"Live run {run_id!r} did not finalize recorded trace {record_path.name!r} in time."
    )


def test_m3_live_hitl_e2e_stream_pause_resume_and_export(
    live_server_fixture: tuple[str, Path],
    browser: Browser,
    tmp_path: Path,
) -> None:
    """Verify live SSE stream, pulse animation, cyclic retry, HITL resume, PNGs, and export."""
    base_url, record_path = live_server_fixture
    capture_dir = tmp_path / "m3_screenshots"
    captured_pngs: list[Path] = []
    last_run_id: str | None = None

    viewport_actions: tuple[tuple[int, int, str, str, bool], ...] = (
        (
            1440,
            900,
            "REQUEST_MORE_INFO",
            (
                "Confirmed 21d vs 42d PT gap on syn-p-00412; "
                "requesting updated clinic attendance log."
            ),
            True,
        ),
        (
            1280,
            720,
            "APPROVE",
            "Clinician reviewed therapy conflict and approved synthetic MRI exception.",
            False,
        ),
    )

    for width, height, hitl_action, operator_note, use_start_cta in viewport_actions:
        page, console_errors, page_errors, _ = _new_monitored_page(
            browser,
            width=width,
            height=height,
        )
        try:
            if use_start_cta:
                page.goto(f"{base_url}/", wait_until="networkidle")
                page.get_by_test_id("glassbox-app").wait_for(state="visible", timeout=10_000)
                page.evaluate("() => document.fonts.ready")

                # First viewport tests clicking the interactive Start Live Prior-Auth Run CTA
                start_btn = page.get_by_test_id("live-start-run-btn")
                expect(start_btn).to_be_visible(timeout=5_000)
                start_btn.click()
            else:
                # Second viewport starts a fresh run via POST /api/glassbox/runs & ?run= deep link
                with httpx.Client(timeout=5.0, trust_env=False) as client:
                    created = client.post(
                        f"{base_url}/api/glassbox/runs",
                        json={"mode": "runner", "case_id": "conflicting_pcp_specialist"},
                    )
                assert created.status_code == 201
                fresh_run_id = str(created.json()["run_id"])
                page.goto(f"{base_url}/?run={fresh_run_id}", wait_until="domcontentloaded")
                page.get_by_test_id("glassbox-app").wait_for(state="visible", timeout=10_000)
                page.evaluate("() => document.fonts.ready")

            # Rail computes layout and streams live events into paused amber HITL gate
            page.locator('[data-testid="pipeline-rail"][data-rail-ready="true"]').wait_for(
                state="visible",
                timeout=15_000,
            )
            expect(
                page.locator('[data-testid="live-status-badge"][data-live-status="paused_hitl"]')
            ).to_be_visible(timeout=15_000)

            # Verify active SVG <animateMotion> pulse on live incoming edge into HITL gate
            pulse_circle = page.get_by_test_id("edge-pulse-e-guard-hitl")
            expect(pulse_circle).to_be_attached(timeout=5_000)
            animate_motion_count = page.evaluate(
                """() => document.querySelectorAll(
                    '[data-testid="edge-pulse-e-guard-hitl"] animateMotion'
                ).length"""
            )
            assert animate_motion_count >= 1, "Expected live SVG <animateMotion> on e-guard-hitl."

            # Verify cyclic Run 1/2 -> Run 2/2 pills on langgraph_policy_eval
            expect(page.get_by_test_id("node-iter-langgraph_policy_eval-1")).to_contain_text(
                "Run 1/2"
            )
            expect(page.get_by_test_id("node-iter-langgraph_policy_eval-2")).to_contain_text(
                "Run 2/2"
            )
            expect(page.get_by_test_id("cyclic-badge-e-eval-retry")).to_be_visible()

            # Verify amber HITL interlock banner & enabled interactive live controls
            expect(page.get_by_test_id("hitl-interlock-banner")).to_be_visible()
            expect(page.get_by_test_id("hitl-autonomous-denial-blocked")).to_contain_text(
                "AUTONOMOUS DENIAL BLOCKED"
            )
            expect(page.get_by_test_id("hitl-live-badge")).to_be_visible()
            note_box = page.get_by_test_id("hitl-operator-note")
            expect(note_box).to_be_enabled()
            action_btn = page.get_by_test_id(f"hitl-action-{hitl_action}")
            expect(action_btn).to_be_enabled()

            # Scroll Human Actions Workbench cleanly into view & capture verified >10 KB PNG
            action_btn.scroll_into_view_if_needed()
            _assert_zero_overflow_and_zero_leaks(page)
            captured_pngs.append(
                _capture_verified_png(
                    page,
                    f"m3_live_hitl_paused_{width}x{height}.png",
                    capture_dir,
                )
            )

            # Backward scrub disengages Follow Live; Jump to Live snaps back to paused HITL gate
            follow_btn = page.get_by_test_id("scrubber-follow-live")
            expect(follow_btn).to_have_attribute("data-following", "true")
            page.get_by_test_id("scrubber-prev").click()
            expect(follow_btn).to_have_attribute("data-following", "false")
            follow_btn.click()
            expect(follow_btn).to_have_attribute("data-following", "true")
            expect(page.get_by_test_id("hitl-operator-note")).to_be_visible()

            # Enter operator note and submit HITL decision
            note_box.fill(operator_note)
            action_btn.click()

            # Stream resumes cleanly and reaches RUN_FINISHED (completed)
            expect(
                page.locator('[data-testid="live-status-badge"][data-live-status="completed"]')
            ).to_be_visible(timeout=15_000)

            # Click hitl_escalation_gate to inspect the live resolved HITL audit card
            page.get_by_test_id("rail-node-hitl_escalation_gate").click()
            resolution_card = page.get_by_test_id("hitl-resolution-card")
            expect(resolution_card).to_be_visible(timeout=5_000)
            expect(resolution_card).to_contain_text(hitl_action)
            expect(resolution_card).to_contain_text("clinician_operator")
            expect(resolution_card).to_contain_text(operator_note)

            # Scroll resolved HITL audit card cleanly into view & capture verified >10 KB PNG
            resolution_card.scroll_into_view_if_needed()
            _assert_zero_overflow_and_zero_leaks(page)
            captured_pngs.append(
                _capture_verified_png(
                    page,
                    f"m3_live_hitl_resolved_{width}x{height}.png",
                    capture_dir,
                )
            )

            # Verify Surgical Lock #3 in browser: scrubbing backward to the earlier paused HITL
            # frame shows the immutable unresolved snapshot (read-only, no resolution card)
            page.get_by_test_id("scrubber-prev").click()
            expect(page.get_by_test_id("hitl-readonly-badge")).to_be_visible()
            expect(page.get_by_test_id("hitl-resolution-card")).to_have_count(0)
            expect(page.get_by_test_id("hitl-operator-note")).to_have_count(0)

            # Capture run_id from URL query param (?run=...)
            run_id_param = page.evaluate(
                "() => new URLSearchParams(window.location.search).get('run')"
            )
            assert isinstance(run_id_param, str) and run_id_param
            last_run_id = run_id_param

            assert console_errors == [], (
                f"Browser console errors ({width}x{height}): {console_errors}"
            )
            assert page_errors == [], f"Uncaught page errors ({width}x{height}): {page_errors}"
        finally:
            page.context.close()

    assert len(captured_pngs) == 4
    assert last_run_id is not None

    # Wait for server-side NdjsonSink flush/close, then verify recorded .gbx.ndjson
    _wait_recorded_file_ready(base_url, last_run_id, record_path)
    assert record_path.stat().st_size <= MAX_BUNDLE_BYTES

    runner = CliRunner()
    validate_res = runner.invoke(cli_app, ["validate", str(record_path), "--json"])
    assert validate_res.exit_code == 0, f"glassbox validate failed: {validate_res.output}"
    receipt_json = json.loads(validate_res.output)
    assert receipt_json["passed"] is True
    assert receipt_json["within_2mb_budget"] is True
    assert receipt_json["is_synthetic_verified"] is True
    assert receipt_json["zero_secret_violations"] is True
    assert receipt_json["zero_host_path_leaks"] is True

    export_dir = tmp_path / "m3_recorded_export"
    export_res = runner.invoke(
        cli_app,
        ["export", str(record_path), "--out", str(export_dir), "--force", "--json"],
    )
    assert export_res.exit_code == 0, f"glassbox export failed: {export_res.output}"
    assert (export_dir / ".nojekyll").is_file()
    assert (export_dir / "traces" / "manifest.json").is_file()

    # Serve exported static bundle and verify 100% read-only & ZERO /api/* requests!
    handler = functools.partial(_QuietStaticHandler, directory=str(export_dir))
    static_server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    static_port = int(static_server.server_address[1])
    static_thread = threading.Thread(target=static_server.serve_forever, daemon=True)
    static_thread.start()

    page, console_errors, page_errors, api_requests = _new_monitored_page(
        browser,
        width=1440,
        height=900,
    )
    try:
        page.goto(f"http://127.0.0.1:{static_port}/", wait_until="networkidle")
        page.locator('[data-testid="pipeline-rail"][data-rail-ready="true"]').wait_for(
            state="visible",
            timeout=10_000,
        )
        page.get_by_test_id("rail-node-hitl_escalation_gate").click()
        expect(page.get_by_test_id("hitl-resolution-card")).to_be_visible(timeout=5_000)
        expect(page.get_by_test_id("hitl-readonly-badge")).to_be_visible()
        expect(page.get_by_test_id("hitl-operator-note")).to_have_count(0)
        expect(page.get_by_test_id("live-status-badge")).to_have_count(0)
        _assert_zero_overflow_and_zero_leaks(page)

        assert api_requests == [], (
            f"Exported static bundle issued forbidden /api/* calls: {api_requests}"
        )
        assert console_errors == [], f"Exported bundle console errors: {console_errors}"
        assert page_errors == [], f"Exported bundle page errors: {page_errors}"
    finally:
        page.context.close()
        static_server.shutdown()
        static_server.server_close()
        static_thread.join(timeout=3.0)
