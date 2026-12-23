"""CLI `glassbox validate` command for offline .gbx.ndjson trace auditing (M1)."""

from __future__ import annotations

import glob
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from src.sdk.scrubber import PhiSecretScrubber
from src.sdk.validator import TraceValidationReport, TraceValidator

__all__ = [
    "expand_trace_paths",
    "validate_command",
]

_GLOB_META_CHARS = ("*", "?", "[")


def _is_glob_pattern(raw_arg: str) -> bool:
    return any(char in raw_arg for char in _GLOB_META_CHARS)


def _sanitize_error_arg(raw_arg: str, scrubber: PhiSecretScrubber) -> str:
    scrubbed = scrubber.scrub_and_validate({"arg": raw_arg}, strict=False)
    return str(scrubbed["arg"])


def expand_trace_paths(raw_args: Sequence[str]) -> tuple[list[Path], list[str]]:
    """Expand literal trace paths and quoted glob patterns deterministically."""
    resolved_paths: list[Path] = []
    missing: list[str] = []
    seen: set[Path] = set()
    scrubber = PhiSecretScrubber()

    for raw_arg in raw_args:
        if _is_glob_pattern(raw_arg):
            matched_files = [
                Path(match)
                for match in sorted(glob.glob(raw_arg, recursive=True))
                if Path(match).is_file()
            ]
            if not matched_files:
                safe_arg = _sanitize_error_arg(raw_arg, scrubber)
                missing.append(f"Pattern matched no files: {safe_arg}")
                continue
            for candidate in matched_files:
                canonical = candidate.resolve()
                if canonical not in seen:
                    seen.add(canonical)
                    resolved_paths.append(candidate)
        else:
            candidate = Path(raw_arg)
            if not candidate.is_file():
                safe_arg = _sanitize_error_arg(raw_arg, scrubber)
                missing.append(f"File not found: {safe_arg}")
                continue
            canonical = candidate.resolve()
            if canonical not in seen:
                seen.add(canonical)
                resolved_paths.append(candidate)

    return resolved_paths, missing


def _emit_json(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")


def _render_rich_reports(reports: Sequence[TraceValidationReport]) -> None:
    console = Console()
    table = Table(title="Glassbox Trace Validation", expand=True)
    table.add_column("Trace", ratio=3, overflow="fold")
    table.add_column("Status", no_wrap=True)
    table.add_column("Events", justify="right", no_wrap=True)
    table.add_column("Bytes", justify="right", no_wrap=True)
    table.add_column("Synthetic", no_wrap=True)
    table.add_column("Secrets", no_wrap=True)
    table.add_column("Host Paths", no_wrap=True)
    table.add_column("Artifacts", ratio=2, overflow="fold")

    for report in reports:
        status_cell = (
            "[bold green]PASS[/bold green]" if report.passed else "[bold red]FAIL[/bold red]"
        )
        receipt = report.receipt
        if receipt is not None:
            events_cell = str(receipt.event_count)
            bytes_cell = f"{receipt.byte_size:,}"
            synthetic_cell = (
                "[green]PASS[/green]" if receipt.is_synthetic_verified else "[red]FAIL[/red]"
            )
            secrets_cell = (
                "[green]0[/green]" if receipt.zero_secret_violations else "[red]LEAK[/red]"
            )
            host_paths_cell = (
                "[green]0[/green]" if receipt.zero_host_path_leaks else "[red]LEAK[/red]"
            )
            artifacts_cell = ", ".join(item.value for item in receipt.artifact_types_present) or "-"
        else:
            events_cell = "-"
            bytes_cell = "-"
            synthetic_cell = "-"
            secrets_cell = "-"
            host_paths_cell = "-"
            artifacts_cell = "-"

        table.add_row(
            escape(report.trace_path),
            status_cell,
            events_cell,
            bytes_cell,
            synthetic_cell,
            secrets_cell,
            host_paths_cell,
            escape(artifacts_cell),
        )

    console.print(table)

    for report in reports:
        if not report.issues:
            continue
        console.print(f"\n[bold red]Issues for {escape(report.trace_path)}[/bold red]")
        for issue in report.issues:
            loc_parts: list[str] = []
            if issue.line_number is not None:
                loc_parts.append(f"line {issue.line_number}")
            if issue.json_path is not None:
                loc_parts.append(issue.json_path)
            loc_suffix = f" ({escape(', '.join(loc_parts))})" if loc_parts else ""
            console.print(f"  - [{escape(issue.code)}]{loc_suffix}: {escape(issue.message)}")


def validate_command(
    paths: Annotated[
        list[str],
        typer.Argument(help="One or more .gbx.ndjson trace paths or glob patterns."),
    ],
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Emit machine-readable JSON to stdout."),
    ] = False,
) -> None:
    """Validate one or more .gbx.ndjson trace bundles against glassbox.v1.1 contracts."""
    resolved_paths, missing = expand_trace_paths(paths)
    if missing or not resolved_paths:
        errors = missing if missing else ["No trace paths provided."]
        if json_output:
            _emit_json({"passed": False, "errors": errors})
        else:
            err_console = Console(stderr=True)
            body = "\n".join(f"- {escape(err)}" for err in errors)
            err_console.print(
                Panel(body, title="Trace Validation Error", border_style="red", expand=False)
            )
        raise typer.Exit(code=2)

    validator = TraceValidator()
    reports = [validator.validate_report(path) for path in resolved_paths]
    all_passed = all(report.passed for report in reports)

    if json_output:
        if len(reports) == 1:
            _emit_json(reports[0].to_json_dict())
        else:
            _emit_json(
                {
                    "passed": all_passed,
                    "results": [report.to_json_dict() for report in reports],
                }
            )
    else:
        _render_rich_reports(reports)

    if not all_passed:
        raise typer.Exit(code=1)
