"""CLI `glassbox export` command producing a zero-backend static replay bundle (M2)."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Any

import typer
from pydantic import ValidationError
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from src.cli.validate_cmd import expand_trace_paths
from src.config import load_runtime_config
from src.contracts.schemas import SCHEMA_VERSION
from src.sdk.scrubber import PhiSecretScrubber
from src.sdk.validator import TraceValidationReport
from src.server.static_app import (
    PreparedTrace,
    build_manifest_payload,
    prepare_validated_traces,
    resolve_dist_dir,
)

__all__ = ["export_command"]


def _scrub_text(raw: str, scrubber: PhiSecretScrubber) -> str:
    scrubbed = scrubber.scrub_and_validate({"arg": raw}, strict=False)
    return str(scrubbed["arg"])


def _emit_json(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")


def _emit_error(
    *,
    title: str,
    errors: Sequence[str],
    json_output: bool,
) -> None:
    if json_output:
        _emit_json({"passed": False, "errors": list(errors)})
        return
    err_console = Console(stderr=True)
    body = "\n".join(f"- {escape(err)}" for err in errors)
    err_console.print(Panel(body, title=title, border_style="red", expand=False))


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


def _validate_out_destination(
    out: Path,
    *,
    force: bool,
    scrubber: PhiSecretScrubber,
) -> str | None:
    safe_out = _scrub_text(str(out), scrubber)
    if out.exists() and not out.is_dir():
        return f"Export destination exists and is not a directory: {safe_out}"
    if out.is_symlink() and not out.is_dir():
        return f"Export destination exists as a non-directory symlink: {safe_out}"
    for ancestor in out.parents:
        if ancestor.exists() and not ancestor.is_dir():
            return f"Export destination parent is not a directory: {safe_out}"
    if out.is_dir():
        has_entries = any(out.iterdir())
        if has_entries and not force:
            return f"Export destination is non-empty (pass --force to overwrite): {safe_out}"
    return None


def _render_validation_failures(
    reports: Sequence[TraceValidationReport],
    *,
    json_output: bool,
    scrubber: PhiSecretScrubber,
) -> None:
    if json_output:
        _emit_json(
            {
                "passed": False,
                "results": [report.to_json_dict() for report in reports],
            }
        )
        return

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
    _emit_error(
        title="Export Blocked — Trace Validation Failed",
        errors=lines,
        json_output=False,
    )


def _stage_and_promote_export(
    *,
    prepared: Sequence[PreparedTrace],
    dist_dir: Path,
    out: Path,
    manifest_payload: dict[str, Any],
) -> None:
    out_resolved = out.resolve()
    out_resolved.parent.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tempfile.mkdtemp(prefix=".glassbox-export-", dir=out_resolved.parent))
    backup_dir: Path | None = None

    try:
        for entry in sorted(dist_dir.iterdir(), key=lambda item: item.name):
            if entry.name in {"manifest.json", "traces"}:
                continue
            target = stage_dir / entry.name
            if entry.is_dir():
                shutil.copytree(entry, target)
            else:
                shutil.copy2(entry, target)

        traces_dir = stage_dir / "traces"
        traces_dir.mkdir(parents=True, exist_ok=True)
        for item in prepared:
            shutil.copy2(item.source_path, traces_dir / item.filename)

        (traces_dir / "manifest.json").write_text(
            json.dumps(manifest_payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        (stage_dir / ".nojekyll").write_text("", encoding="utf-8")
        os.chmod(stage_dir, 0o755)

        try:
            if out_resolved.exists():
                backup_dir = Path(
                    tempfile.mkdtemp(prefix=".glassbox-export-old-", dir=out_resolved.parent)
                )
                backup_dir.rmdir()
                out_resolved.rename(backup_dir)
            stage_dir.rename(out_resolved)
        except Exception:
            if backup_dir is not None and backup_dir.exists() and not out_resolved.exists():
                backup_dir.rename(out_resolved)
            raise
    finally:
        if backup_dir is not None and backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)
        if stage_dir.exists():
            shutil.rmtree(stage_dir, ignore_errors=True)


def _render_rich_export_summary(
    prepared: Sequence[PreparedTrace],
) -> None:
    console = Console()
    table = Table(title="Glassbox Static Export", expand=False)
    table.add_column("Trace File", no_wrap=True)
    table.add_column("Events", justify="right", no_wrap=True)
    table.add_column("Bytes", justify="right", no_wrap=True)
    table.add_column("Mode", no_wrap=True)

    for item in prepared:
        table.add_row(
            escape(item.filename),
            str(item.receipt.event_count),
            f"{item.receipt.byte_size:,}",
            escape(item.pipeline_mode),
        )

    console.print(table)
    console.print("[bold green]Export complete[/bold green]: traces/manifest.json + .nojekyll")


def export_command(
    paths: Annotated[
        list[str],
        typer.Argument(help="One or more .gbx.ndjson trace paths or glob patterns."),
    ],
    out: Annotated[
        Path,
        typer.Option("--out", "-o", help="Destination directory for static export bundle."),
    ],
    dist_dir: Annotated[
        Path | None,
        typer.Option("--dist-dir", help="Path to built frontend dist directory."),
    ] = None,
    force: Annotated[
        bool,
        typer.Option("--force", help="Overwrite an existing non-empty destination directory."),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Emit machine-readable JSON summary to stdout."),
    ] = False,
) -> None:
    """Validate traces fail-closed and export a self-contained static HTML bundle."""
    scrubber = PhiSecretScrubber()

    try:
        runtime_cfg = load_runtime_config()
    except (ValidationError, ValueError) as exc:
        _emit_error(
            title="Export Configuration Error",
            errors=[_format_config_error(exc, scrubber)],
            json_output=json_output,
        )
        raise typer.Exit(code=1) from None

    resolved_paths, missing = expand_trace_paths(paths)
    if missing or not resolved_paths:
        errors = (
            [_scrub_text(msg, scrubber) for msg in missing]
            if missing
            else ["No trace paths provided."]
        )
        _emit_error(title="Export Path Error", errors=errors, json_output=json_output)
        raise typer.Exit(code=2)

    out_error = _validate_out_destination(out, force=force, scrubber=scrubber)
    if out_error is not None:
        _emit_error(title="Export Destination Error", errors=[out_error], json_output=json_output)
        raise typer.Exit(code=2)

    prepared, reports = prepare_validated_traces(resolved_paths, config=runtime_cfg)
    if not prepared or any(not report.passed or report.receipt is None for report in reports):
        _render_validation_failures(reports, json_output=json_output, scrubber=scrubber)
        raise typer.Exit(code=1)

    try:
        resolved_dist = resolve_dist_dir(dist_dir)
    except FileNotFoundError as exc:
        _emit_error(
            title="Export Dist Bundle Error",
            errors=[_scrub_text(str(exc), scrubber)],
            json_output=json_output,
        )
        raise typer.Exit(code=2) from None

    manifest_payload = build_manifest_payload(prepared, mode="export", config=runtime_cfg)
    _stage_and_promote_export(
        prepared=prepared,
        dist_dir=resolved_dist,
        out=out,
        manifest_payload=manifest_payload,
    )

    if json_output:
        _emit_json(
            {
                "passed": True,
                "schema_version": SCHEMA_VERSION,
                "trace_count": len(prepared),
                "traces": [entry["file"] for entry in manifest_payload["traces"]],
                "manifest": "traces/manifest.json",
                "nojekyll": True,
            }
        )
    else:
        _render_rich_export_summary(prepared)
