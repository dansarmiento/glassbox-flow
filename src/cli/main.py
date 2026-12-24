"""Typer CLI entrypoint (`glassbox`) for validation, diagnostics, replay, export, and attach."""

from __future__ import annotations

import importlib.metadata
from typing import Annotated

import typer

from src.cli.attach_cmd import attach_command
from src.cli.doctor_cmd import doctor_command
from src.cli.export_cmd import export_command
from src.cli.replay_cmd import replay_command
from src.cli.validate_cmd import validate_command
from src.contracts.schemas import SCHEMA_VERSION

__all__ = ["app"]

app = typer.Typer(
    name="glassbox",
    no_args_is_help=True,
    add_completion=False,
    help="glassbox-flow AG-UI 1.0 observability & offline trace validation CLI.",
)


def _resolve_version() -> str:
    try:
        return importlib.metadata.version("glassbox-flow")
    except importlib.metadata.PackageNotFoundError:
        return "0.1.0"


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"glassbox-flow {_resolve_version()} (schema {SCHEMA_VERSION})")
        raise typer.Exit(code=0)


@app.callback()
def _main_callback(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            help="Show glassbox-flow version and schema version, then exit.",
            callback=_version_callback,
            is_eager=True,
        ),
    ] = False,
) -> None:
    """glassbox-flow CLI root callback."""
    _ = version


app.command(name="validate")(validate_command)
app.command(name="doctor")(doctor_command)
app.command(name="replay")(replay_command)
app.command(name="export")(export_command)
app.command(name="attach")(attach_command)
