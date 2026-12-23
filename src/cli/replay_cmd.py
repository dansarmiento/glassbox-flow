"""CLI `glassbox replay` command serving validated traces on loopback (M2)."""

from __future__ import annotations

import webbrowser
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

import typer
import uvicorn
from pydantic import ValidationError
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel

from src.cli.validate_cmd import expand_trace_paths
from src.config import load_runtime_config
from src.contracts.schemas import GlassboxRuntimeConfig
from src.sdk.scrubber import PhiSecretScrubber
from src.sdk.validator import TraceValidationReport
from src.server.static_app import (
    create_replay_app,
    prepare_validated_traces,
    resolve_dist_dir,
)

__all__ = ["replay_command"]


def _scrub_text(raw: str, scrubber: PhiSecretScrubber) -> str:
    scrubbed = scrubber.scrub_and_validate({"arg": raw}, strict=False)
    return str(scrubbed["arg"])


def _format_config_error(exc: Exception, scrubber: PhiSecretScrubber) -> str:
    if isinstance(exc, ValidationError):
        parts: list[str] = []
        for err in exc.errors(include_input=False)[:4]:
            loc = ".".join(str(segment) for segment in err.get("loc", ()))
            msg = _scrub_text(str(err.get("msg", "validation error")), scrubber)
            parts.append(f"{loc}: {msg}" if loc else msg)
        if exc.error_count() > 4:
            parts.append(f"(+{exc.error_count() - 4} more)")
        return "; ".join(parts) or "Invalid runtime configuration."
    return _scrub_text(str(exc), scrubber) or type(exc).__name__


def _emit_stderr_panel(title: str, lines: Sequence[str]) -> None:
    err_console = Console(stderr=True)
    body = "\n".join(f"- {escape(line)}" for line in lines)
    err_console.print(Panel(body, title=title, border_style="red", expand=False))


def _render_validation_failures(
    reports: Sequence[TraceValidationReport],
    scrubber: PhiSecretScrubber,
) -> None:
    lines: list[str] = []
    for report in reports:
        if report.passed and report.receipt is not None:
            continue
        safe_trace = _scrub_text(report.trace_path, scrubber)
        if not report.issues:
            lines.append(f"{safe_trace}: validation failed")
            continue
        for issue in report.issues:
            loc_parts: list[str] = []
            if issue.line_number is not None:
                loc_parts.append(f"line {issue.line_number}")
            if issue.json_path is not None:
                loc_parts.append(_scrub_text(issue.json_path, scrubber))
            loc_suffix = f" ({', '.join(loc_parts)})" if loc_parts else ""
            safe_msg = _scrub_text(issue.message, scrubber)
            lines.append(f"{safe_trace} [{issue.code}]{loc_suffix}: {safe_msg}")
    _emit_stderr_panel("Replay Blocked — Trace Validation Failed", lines)


def _resolve_effective_config(
    *,
    host: str | None,
    port: int | None,
) -> GlassboxRuntimeConfig:
    base = load_runtime_config()
    effective_host = host if host is not None else base.host
    effective_port = port if port is not None else base.port
    return GlassboxRuntimeConfig.model_validate(
        {
            "host": effective_host,
            "port": effective_port,
            "mlflow_uri": base.mlflow_uri,
            "phoenix_uri": base.phoenix_uri,
            "max_bundle_bytes": base.max_bundle_bytes,
            "max_sample_rows": base.max_sample_rows,
        }
    )


def replay_command(
    paths: Annotated[
        list[str],
        typer.Argument(help="One or more .gbx.ndjson trace paths or glob patterns."),
    ],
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
        typer.Option("--open/--no-open", help="Open the replay UI in the default browser."),
    ] = False,
) -> None:
    """Validate traces fail-closed and serve the Glassbox replay inspector locally."""
    scrubber = PhiSecretScrubber()

    try:
        runtime_cfg = _resolve_effective_config(host=host, port=port)
    except (ValidationError, ValueError) as exc:
        _emit_stderr_panel(
            "Replay Configuration Error",
            [_format_config_error(exc, scrubber)],
        )
        raise typer.Exit(code=1) from None

    resolved_paths, missing = expand_trace_paths(paths)
    if missing or not resolved_paths:
        errors = (
            [_scrub_text(msg, scrubber) for msg in missing]
            if missing
            else ["No trace paths provided."]
        )
        _emit_stderr_panel("Replay Path Error", errors)
        raise typer.Exit(code=2)

    prepared, reports = prepare_validated_traces(resolved_paths, config=runtime_cfg)
    if not prepared or any(not report.passed or report.receipt is None for report in reports):
        _render_validation_failures(reports, scrubber)
        raise typer.Exit(code=1)

    try:
        resolved_dist = resolve_dist_dir(dist_dir)
    except FileNotFoundError as exc:
        _emit_stderr_panel("Replay Dist Bundle Error", [_scrub_text(str(exc), scrubber)])
        raise typer.Exit(code=2) from None

    replay_app = create_replay_app(prepared, dist_dir=resolved_dist, config=runtime_cfg)
    url = f"http://{runtime_cfg.host}:{runtime_cfg.port}/"

    console = Console()
    console.print(
        Panel(
            f"Serving [bold cyan]{len(prepared)}[/bold cyan] validated trace(s) at "
            f"[bold green]{escape(url)}[/bold green]",
            title="Glassbox Replay",
            border_style="cyan",
            expand=False,
        )
    )

    if open_browser:
        webbrowser.open(url)

    uvicorn.run(replay_app, host=runtime_cfg.host, port=runtime_cfg.port, log_level="info")
