"""CLI `glassbox doctor` environment, port hygiene, and telemetry diagnostics (M1)."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import re
import socket
import sys
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any, Final
from urllib.parse import urlparse

import httpx
import typer
from pydantic import ValidationError
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from src.config import load_runtime_config
from src.contracts.schemas import BANNED_LEGACY_PORTS, GlassboxRuntimeConfig

__all__ = [
    "CheckStatus",
    "DoctorCheck",
    "DoctorReport",
    "doctor_command",
    "run_doctor",
]

_FORBIDDEN_JVM_PACKAGES: Final[frozenset[str]] = frozenset(
    {"pyspark", "delta-spark", "delta_spark", "py4j"}
)
_FORBIDDEN_JVM_NORMALIZED: Final[frozenset[str]] = frozenset({"pyspark", "delta-spark", "py4j"})
_FORBIDDEN_JVM_MODULE_SPECS: Final[tuple[str, ...]] = ("pyspark", "delta", "delta_spark", "py4j")
_TELEMETRY_CHECK_NAMES: Final[frozenset[str]] = frozenset({"telemetry_mlflow", "telemetry_phoenix"})
_HOST_HOME_PREFIX: Final[str] = "/" + "Users" + "/"
_SENSITIVE_TEXT_RE: Final[re.Pattern[str]] = re.compile(
    r"(?:"
    + r"(?<![A-Za-z0-9])"
    + re.escape(_HOST_HOME_PREFIX)
    + r"[A-Za-z0-9._-]+"
    + r"|\bdapi[A-Fa-f0-9]{16,}\b"
    + r"|(?i:\bbearer\s+[A-Za-z0-9._~+/=-]{16,})"
    + r"|\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"
    + r"|\b[A-Za-z][A-Za-z0-9+.-]*://[^\s/@:'\"`]*:[^\s/@'\"`]+@[^\s/'\"`]+"
    + r")"
)


class CheckStatus(StrEnum):
    """Tri-state status for individual `glassbox doctor` checks."""

    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"


@dataclass(frozen=True, slots=True)
class DoctorCheck:
    """Single diagnostic check outcome produced by `run_doctor`."""

    name: str
    status: CheckStatus
    summary: str
    detail: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize check result to a JSON-safe dictionary."""
        return {
            "name": self.name,
            "status": self.status.value,
            "summary": self.summary,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class DoctorReport:
    """Aggregated report returned by `run_doctor`."""

    passed: bool
    offline: bool
    strict: bool
    checks: tuple[DoctorCheck, ...]

    def to_json_dict(self) -> dict[str, Any]:
        """Serialize report to the machine-readable `--json` structure."""
        return {
            "passed": self.passed,
            "offline": self.offline,
            "strict": self.strict,
            "checks": [check.to_dict() for check in self.checks],
        }


def _normalize_pkg_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip()).lower()


def _redact_sensitive_text(text: str) -> str:
    return _SENSITIVE_TEXT_RE.sub("[REDACTED]", text)


def _format_config_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        parts: list[str] = []
        for err in exc.errors(include_input=False)[:4]:
            loc = ".".join(str(segment) for segment in err.get("loc", ()))
            msg = _redact_sensitive_text(str(err.get("msg", "validation error")))
            parts.append(f"{loc}: {msg}" if loc else msg)
        if exc.error_count() > 4:
            parts.append(f"(+{exc.error_count() - 4} more)")
        return "; ".join(parts) or "Invalid runtime configuration."
    return _redact_sensitive_text(str(exc)) or type(exc).__name__


def _check_python_runtime() -> DoctorCheck:
    version_parts = tuple(sys.version_info[:3])
    version_str = ".".join(str(part) for part in version_parts)
    if tuple(sys.version_info[:2]) == (3, 12):
        return DoctorCheck(
            name="python_runtime",
            status=CheckStatus.PASS,
            summary=f"Python {version_str}",
        )
    return DoctorCheck(
        name="python_runtime",
        status=CheckStatus.FAIL,
        summary=f"Unsupported Python {version_str}",
        detail="glassbox-flow requires Python 3.12 (pinned in .python-version and pyproject.toml).",
    )


def _check_zero_jvm_env() -> DoctorCheck:
    detected: set[str] = set()

    for dist in importlib.metadata.distributions():
        raw_name: str | None = None
        metadata = getattr(dist, "metadata", None)
        if metadata is not None:
            raw_name = metadata.get("Name")
        if not raw_name:
            raw_name = getattr(dist, "name", None)
        if not raw_name:
            continue
        normalized = _normalize_pkg_name(str(raw_name))
        if raw_name.strip().lower() in _FORBIDDEN_JVM_PACKAGES or (
            normalized in _FORBIDDEN_JVM_NORMALIZED
        ):
            detected.add(normalized)

    for mod_name in _FORBIDDEN_JVM_MODULE_SPECS:
        try:
            spec = importlib.util.find_spec(mod_name)
        except (ModuleNotFoundError, ValueError):
            spec = None
        if spec is not None:
            detected.add(_normalize_pkg_name(mod_name))

    if detected:
        found_list = ", ".join(sorted(detected))
        return DoctorCheck(
            name="zero_jvm_env",
            status=CheckStatus.FAIL,
            summary=f"Forbidden JVM package(s) detected: {found_list}",
            detail=(
                "Zero-JVM Law forbids pyspark, delta-spark, and py4j in the active "
                "Python environment."
            ),
        )

    return DoctorCheck(
        name="zero_jvm_env",
        status=CheckStatus.PASS,
        summary="Zero JVM packages in active Python environment",
    )


def _check_runtime_config_ports() -> tuple[DoctorCheck, GlassboxRuntimeConfig | None]:
    try:
        config = load_runtime_config()
    except (ValidationError, ValueError) as exc:
        return (
            DoctorCheck(
                name="runtime_config_ports",
                status=CheckStatus.FAIL,
                summary="Invalid runtime configuration or banned legacy port",
                detail=_format_config_error(exc),
            ),
            None,
        )

    violations: list[str] = []
    if config.host not in {"127.0.0.1", "localhost"}:
        violations.append("GLASSBOX_HOST must be loopback (127.0.0.1 or localhost).")
    if config.port in BANNED_LEGACY_PORTS:
        violations.append(f"GLASSBOX_PORT uses banned legacy port :{config.port}.")

    for env_label, url in (
        ("GLASSBOX_MLFLOW_URI", config.mlflow_uri),
        ("GLASSBOX_PHOENIX_URI", config.phoenix_uri),
    ):
        parsed = urlparse(url)
        if parsed.port is not None and parsed.port in BANNED_LEGACY_PORTS:
            violations.append(f"{env_label} uses banned legacy port :{parsed.port}.")

    if violations:
        return (
            DoctorCheck(
                name="runtime_config_ports",
                status=CheckStatus.FAIL,
                summary="Runtime port hygiene check failed",
                detail="; ".join(violations),
            ),
            None,
        )

    return (
        DoctorCheck(
            name="runtime_config_ports",
            status=CheckStatus.PASS,
            summary=f"Loopback {config.host}:{config.port}; telemetry URIs valid",
            detail=f"MLflow={config.mlflow_uri}, Phoenix={config.phoenix_uri}",
        ),
        config,
    )


def _check_owned_port(config: GlassboxRuntimeConfig | None) -> DoctorCheck:
    if config is None:
        return DoctorCheck(
            name="owned_port_8130",
            status=CheckStatus.WARN,
            summary="skipped (invalid runtime config)",
        )

    target = f"{config.host}:{config.port}"
    try:
        with socket.create_connection((config.host, config.port), timeout=0.25):
            return DoctorCheck(
                name="owned_port_8130",
                status=CheckStatus.WARN,
                summary=f"{target} in_use",
                detail="An active process is listening on the configured glassbox port.",
            )
    except ConnectionRefusedError:
        return DoctorCheck(
            name="owned_port_8130",
            status=CheckStatus.PASS,
            summary=f"{target} free",
        )
    except TimeoutError:
        return DoctorCheck(
            name="owned_port_8130",
            status=CheckStatus.WARN,
            summary=f"{target} probe timed out",
            detail="Non-destructive loopback TCP connect probe timed out.",
        )
    except OSError as exc:
        return DoctorCheck(
            name="owned_port_8130",
            status=CheckStatus.WARN,
            summary=f"{target} probe inconclusive ({type(exc).__name__})",
            detail=_redact_sensitive_text(str(exc)) or type(exc).__name__,
        )


def _check_telemetry_endpoint(
    name: str,
    label: str,
    url: str | None,
    *,
    offline: bool,
    timeout_s: float,
) -> DoctorCheck:
    if offline:
        return DoctorCheck(
            name=name,
            status=CheckStatus.PASS,
            summary="skipped (--offline)",
        )
    if url is None:
        return DoctorCheck(
            name=name,
            status=CheckStatus.WARN,
            summary="skipped (invalid runtime config)",
        )

    try:
        resp = httpx.get(url, timeout=timeout_s, follow_redirects=False)
    except httpx.HTTPError as exc:
        return DoctorCheck(
            name=name,
            status=CheckStatus.WARN,
            summary=f"{label} unreachable ({type(exc).__name__})",
            detail=url,
        )

    if resp.status_code < 500:
        return DoctorCheck(
            name=name,
            status=CheckStatus.PASS,
            summary=f"{label} reachable (HTTP {resp.status_code})",
            detail=url,
        )
    return DoctorCheck(
        name=name,
        status=CheckStatus.WARN,
        summary=f"{label} unhealthy (HTTP {resp.status_code})",
        detail=url,
    )


def run_doctor(
    *,
    offline: bool = False,
    strict: bool = False,
    timeout_s: float = 0.75,
) -> DoctorReport:
    """Execute all glassbox environment, port hygiene, and telemetry diagnostics."""
    python_check = _check_python_runtime()
    zero_jvm_check = _check_zero_jvm_env()
    config_check, config = _check_runtime_config_ports()
    port_check = _check_owned_port(config)
    mlflow_check = _check_telemetry_endpoint(
        "telemetry_mlflow",
        "MLflow",
        config.mlflow_uri if config is not None else None,
        offline=offline,
        timeout_s=timeout_s,
    )
    phoenix_check = _check_telemetry_endpoint(
        "telemetry_phoenix",
        "Phoenix",
        config.phoenix_uri if config is not None else None,
        offline=offline,
        timeout_s=timeout_s,
    )

    checks = (
        python_check,
        zero_jvm_check,
        config_check,
        port_check,
        mlflow_check,
        phoenix_check,
    )
    has_failure = any(check.status == CheckStatus.FAIL for check in checks)
    has_strict_telemetry_warn = strict and any(
        check.name in _TELEMETRY_CHECK_NAMES and check.status == CheckStatus.WARN
        for check in checks
    )
    passed = not has_failure and not has_strict_telemetry_warn

    return DoctorReport(
        passed=passed,
        offline=offline,
        strict=strict,
        checks=checks,
    )


def _render_rich_doctor(report: DoctorReport) -> None:
    console = Console()
    table = Table(title="Glassbox Doctor")
    table.add_column("Check", no_wrap=True)
    table.add_column("Status", no_wrap=True)
    table.add_column("Summary", overflow="fold")
    table.add_column("Detail", overflow="fold")

    status_styles = {
        CheckStatus.PASS: "[bold green]PASS[/bold green]",
        CheckStatus.WARN: "[bold yellow]WARN[/bold yellow]",
        CheckStatus.FAIL: "[bold red]FAIL[/bold red]",
    }

    for check in report.checks:
        table.add_row(
            escape(check.name),
            status_styles[check.status],
            escape(check.summary),
            escape(check.detail) if check.detail else "-",
        )

    console.print(table)


def doctor_command(
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Emit machine-readable JSON to stdout."),
    ] = False,
    offline: Annotated[
        bool,
        typer.Option("--offline", help="Skip live HTTP probes to MLflow and Phoenix."),
    ] = False,
    strict: Annotated[
        bool,
        typer.Option("--strict", help="Exit non-zero if telemetry probes return warnings."),
    ] = False,
) -> None:
    """Audit Python 3.12 runtime, Zero-JVM hygiene, port ownership, and read-only telemetry."""
    report = run_doctor(offline=offline, strict=strict)

    if json_output:
        sys.stdout.write(json.dumps(report.to_json_dict(), ensure_ascii=False) + "\n")
    else:
        _render_rich_doctor(report)

    if not report.passed:
        raise typer.Exit(code=1)
