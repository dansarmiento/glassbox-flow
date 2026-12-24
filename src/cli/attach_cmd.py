"""CLI `glassbox attach` command proxying a loopback AG-UI 1.0 SSE stream (M3)."""

from __future__ import annotations

import webbrowser
from pathlib import Path
from typing import Annotated

import typer
import uvicorn
from pydantic import ValidationError
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel

from src.cli.replay_cmd import (
    _emit_stderr_panel,
    _format_config_error,
    _resolve_effective_config,
    _scrub_text,
)
from src.sdk.scrubber import PhiSecretScrubber
from src.server.live_app import create_live_app
from src.server.sse_hub import LiveRunHub, validate_attach_url
from src.server.static_app import resolve_dist_dir

__all__ = ["attach_command"]


def _validate_record_target(record: Path, scrubber: PhiSecretScrubber) -> None:
    raw_str = str(record)
    if "\x00" in raw_str or not raw_str.strip():
        raise ValueError("Invalid --record path.")
    if record.exists() and record.is_dir():
        safe = _scrub_text(raw_str, scrubber)
        raise ValueError(f"--record path points to an existing directory: {safe}")
    parent = record.parent
    if parent.exists() and not parent.is_dir():
        safe_parent = _scrub_text(str(parent), scrubber)
        raise ValueError(f"--record parent is not a directory: {safe_parent}")
    try:
        parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        safe_err = _scrub_text(str(exc), scrubber)
        raise ValueError(f"Unable to prepare --record parent directory: {safe_err}") from None


def attach_command(
    sse_url: Annotated[
        str,
        typer.Argument(
            help="Loopback upstream AG-UI 1.0 SSE endpoint URL (127.0.0.1, localhost, or ::1)."
        ),
    ],
    record: Annotated[
        Path | None,
        typer.Option(
            "--record",
            help="Optional .gbx.ndjson file path to record scrubbed live AG-UI events.",
        ),
    ] = None,
    host: Annotated[
        str | None,
        typer.Option("--host", help="Loopback bind host (127.0.0.1 or localhost)."),
    ] = None,
    port: Annotated[
        int | None,
        typer.Option("--port", help="Loopback bind port (default 8130)."),
    ] = None,
    dist_dir: Annotated[
        Path | None,
        typer.Option("--dist-dir", help="Path to built frontend dist directory."),
    ] = None,
    open_browser: Annotated[
        bool,
        typer.Option("--open/--no-open", help="Open the live inspector UI in the default browser."),
    ] = False,
) -> None:
    """Attach to a loopback AG-UI 1.0 SSE stream and serve the live Glassbox inspector."""
    scrubber = PhiSecretScrubber()

    try:
        runtime_cfg = _resolve_effective_config(host=host, port=port)
    except (ValidationError, ValueError) as exc:
        _emit_stderr_panel(
            "Attach Configuration Error",
            [_format_config_error(exc, scrubber)],
        )
        raise typer.Exit(code=1) from None

    try:
        validated_sse_url = validate_attach_url(
            sse_url,
            bound_host=runtime_cfg.host,
            bound_port=runtime_cfg.port,
        )
    except ValueError as exc:
        _emit_stderr_panel(
            "Attach URL Blocked",
            [_scrub_text(str(exc), scrubber)],
        )
        raise typer.Exit(code=1) from None

    try:
        resolved_dist = resolve_dist_dir(dist_dir)
    except FileNotFoundError as exc:
        _emit_stderr_panel("Attach Dist Bundle Error", [_scrub_text(str(exc), scrubber)])
        raise typer.Exit(code=2) from None

    if record is not None:
        try:
            _validate_record_target(record, scrubber)
        except ValueError as exc:
            _emit_stderr_panel("Attach Record Path Error", [_scrub_text(str(exc), scrubber)])
            raise typer.Exit(code=2) from None

    hub = LiveRunHub(config=runtime_cfg)
    live_app = create_live_app(
        hub,
        dist_dir=resolved_dist,
        config=runtime_cfg,
        allow_record_path=False,
        auto_attach_url=validated_sse_url,
        auto_attach_record_path=record,
    )

    url = f"http://{runtime_cfg.host}:{runtime_cfg.port}/"
    safe_upstream = _scrub_text(validated_sse_url, scrubber)
    panel_lines = [
        f"Attaching to [bold cyan]{escape(safe_upstream)}[/bold cyan]",
        f"Serving live inspector at [bold green]{escape(url)}[/bold green]",
    ]
    if record is not None:
        safe_record = _scrub_text(str(record), scrubber)
        panel_lines.append(f"Recording validated trace to [bold]{escape(safe_record)}[/bold]")

    console = Console()
    console.print(
        Panel(
            "\n".join(panel_lines),
            title="Glassbox Live Attach",
            border_style="cyan",
            expand=False,
        )
    )

    if open_browser:
        webbrowser.open(url)

    uvicorn.run(live_app, host=runtime_cfg.host, port=runtime_cfg.port, log_level="info")
