"""Trace bundle validator producing C8 TraceBundleReceipt for .gbx.ndjson files (M1)."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from ag_ui.core import Event, EventType
from pydantic import TypeAdapter, ValidationError

from src.contracts.artifacts import (
    ArtifactEmittedPayload,
    GlassboxCustomEventPayload,
    OriginManifestPayload,
    SourceManifestArtifact,
)
from src.contracts.schemas import (
    BANNED_LEGACY_PORTS,
    MAX_BUNDLE_BYTES,
    ArtifactType,
    GlassboxMetadata,
    TraceBundleReceipt,
)
from src.sdk.scrubber import PhiSecretScrubber, ScrubCategory, ScrubFinding

__all__ = [
    "TraceValidationError",
    "TraceValidationIssue",
    "TraceValidationReport",
    "TraceValidator",
]

_AGUI_EVENT_ADAPTER: Final[TypeAdapter[Any]] = TypeAdapter(Event)
_CUSTOM_PAYLOAD_ADAPTER: Final[TypeAdapter[Any]] = TypeAdapter(GlassboxCustomEventPayload)
_BANNED_PORT_PATTERN: Final[str] = "|".join(
    str(port) for port in sorted(BANNED_LEGACY_PORTS, key=lambda p: (-len(str(p)), p))
)
_BANNED_PORT_TOKEN_RE: Final[re.Pattern[str]] = re.compile(
    r":(?:" + _BANNED_PORT_PATTERN + r")(?![0-9A-Za-z.])"
)
_IPV4_OCTET: Final[str] = r"(?:25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])"
_BANNED_PORT_PREFIX_RES: Final[tuple[re.Pattern[str], ...]] = (
    # 1. URL with explicit scheme (e.g. http://mlflow:5000, postgres://db.local:5432/app)
    re.compile(
        r"[A-Za-z][A-Za-z0-9+.-]{0,31}://(?:[^\s/@'\"`,;)}\]]+@)?"
        r"(?:\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9](?:[A-Za-z0-9._-]{0,253}[A-Za-z0-9])?)$"
    ),
    # 2. localhost:PORT
    re.compile(r"(?<![0-9A-Za-z._-])localhost$", re.IGNORECASE),
    # 3. IPv4:PORT (e.g. 127.0.0.1:5000, 0.0.0.0:8080)
    re.compile(r"(?<![0-9A-Za-z._-])" + _IPV4_OCTET + r"(?:\." + _IPV4_OCTET + r"){3}$"),
    # 4. Bracketed IPv6:PORT (e.g. [::1]:8080)
    re.compile(r"\[[0-9A-Fa-f:.]+\]$"),
    # 5. domain.tld:PORT (e.g. db.local:5432, mlflow.internal.org:5000)
    re.compile(
        r"(?<![0-9A-Za-z._-])(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$"
    ),
)
_BIND_DIRECT_PREFIX_CHARS: Final[frozenset[str]] = frozenset(
    {" ", "\t", "\n", "\r", "\f", "\v", "(", "[", "="}
)
_BIND_QUOTE_BEFORE_CHARS: Final[frozenset[str]] = _BIND_DIRECT_PREFIX_CHARS | {","}


def _find_banned_port_matches(text: str) -> list[str]:
    """Return banned ':PORT' tokens in URL, host, or standalone bind contexts in O(N) time."""
    matches: list[str] = []
    for token_match in _BANNED_PORT_TOKEN_RE.finditer(text):
        pos = token_match.start()
        if pos == 0:
            matches.append(token_match.group(0))
            continue

        prev_char = text[pos - 1]
        if prev_char in _BIND_DIRECT_PREFIX_CHARS:
            matches.append(token_match.group(0))
            continue
        if prev_char == "'" and (pos == 1 or text[pos - 2] in _BIND_QUOTE_BEFORE_CHARS):
            matches.append(token_match.group(0))
            continue

        prefix = text[max(0, pos - 256) : pos]
        if any(pattern.search(prefix) is not None for pattern in _BANNED_PORT_PREFIX_RES):
            matches.append(token_match.group(0))
    return matches


@dataclass(frozen=True, slots=True)
class TraceValidationIssue:
    """Structured structural or policy issue emitted during trace validation."""

    code: str
    message: str
    line_number: int | None = None
    json_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize issue to a JSON-safe dictionary."""
        return {
            "code": self.code,
            "message": self.message,
            "line_number": self.line_number,
            "json_path": self.json_path,
        }


class TraceValidationError(ValueError):
    """Raised by validate_ndjson when structural validation fails and no receipt is produced."""

    def __init__(self, trace_path: str, issues: Sequence[TraceValidationIssue]) -> None:
        self.trace_path = trace_path
        self.issues: tuple[TraceValidationIssue, ...] = tuple(issues)
        codes = ", ".join(issue.code for issue in self.issues)
        super().__init__(
            f"Trace validation failed for {trace_path!r} ({len(self.issues)} issue(s)): {codes}"
        )


@dataclass(frozen=True, slots=True)
class TraceValidationReport:
    """Full validation report wrapping either a C8 TraceBundleReceipt or structural errors."""

    trace_path: str
    passed: bool
    receipt: TraceBundleReceipt | None
    issues: tuple[TraceValidationIssue, ...]

    def to_json_dict(self) -> dict[str, Any]:
        """Return C8 receipt JSON when present, otherwise a structured error report."""
        if self.receipt is not None:
            return self.receipt.model_dump(mode="json")
        return {
            "passed": False,
            "trace_path": self.trace_path,
            "errors": [issue.to_dict() for issue in self.issues],
        }


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Non-standard JSON constant {token!r} is forbidden.")


def _summarize_validation_error(exc: ValidationError, scrubber: PhiSecretScrubber) -> str:
    parts: list[str] = []
    for err in exc.errors(include_input=False)[:3]:
        loc = ".".join(str(segment) for segment in err.get("loc", ()))
        msg = str(err.get("msg", "validation error"))
        parts.append(f"{loc}: {msg}" if loc else msg)
    extra = f" (+{exc.error_count() - 3} more)" if exc.error_count() > 3 else ""
    raw_summary = "; ".join(parts) + extra
    safe_summary, _ = scrubber.scrub_with_findings({"summary": raw_summary}, strict=False)
    return str(safe_summary["summary"])


def _scan_banned_ports(
    value: Any,
    *,
    line_number: int,
    json_path: str,
    issues: list[TraceValidationIssue],
    scrubber: PhiSecretScrubber,
) -> None:
    if isinstance(value, str):
        for port_token in _find_banned_port_matches(value):
            safe_path_str = str(scrubber.scrub_and_validate({"p": json_path}, strict=False)["p"])
            issues.append(
                TraceValidationIssue(
                    code="BANNED_LEGACY_PORT",
                    message=f"Prohibited legacy port {port_token} detected in string value.",
                    line_number=line_number,
                    json_path=safe_path_str,
                )
            )
    elif isinstance(value, dict):
        for key, item in value.items():
            key_str = str(key)
            if isinstance(key, str):
                for port_token in _find_banned_port_matches(key):
                    safe_path_str = str(
                        scrubber.scrub_and_validate({"p": f"{json_path}.<key>"}, strict=False)["p"]
                    )
                    issues.append(
                        TraceValidationIssue(
                            code="BANNED_LEGACY_PORT",
                            message=f"Prohibited legacy port {port_token} detected in key.",
                            line_number=line_number,
                            json_path=safe_path_str,
                        )
                    )
            _scan_banned_ports(
                item,
                line_number=line_number,
                json_path=f"{json_path}.{key_str}",
                issues=issues,
                scrubber=scrubber,
            )
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            _scan_banned_ports(
                item,
                line_number=line_number,
                json_path=f"{json_path}[{idx}]",
                issues=issues,
                scrubber=scrubber,
            )


def _check_rfc6902_wire_aliases(
    data: dict[str, Any],
    *,
    line_number: int,
    issues: list[TraceValidationIssue],
) -> None:
    event_type = data.get("type")
    if event_type == EventType.STATE_DELTA.value:
        delta = data.get("delta")
        if isinstance(delta, list):
            for idx, op in enumerate(delta):
                if isinstance(op, dict) and "from_path" in op:
                    issues.append(
                        TraceValidationIssue(
                            code="RFC6902_WIRE_ALIAS",
                            message="RFC 6902 wire operation must use 'from', not 'from_path'.",
                            line_number=line_number,
                            json_path=f"$.delta[{idx}].from_path",
                        )
                    )
    elif event_type == EventType.CUSTOM.value:
        val = data.get("value")
        if isinstance(val, dict):
            payload = val.get("payload")
            if isinstance(payload, dict) and (
                payload.get("artifact_type") == ArtifactType.JSON_STATE.value
                or "patch_rfc6902" in payload
            ):
                ops = payload.get("patch_rfc6902")
                if isinstance(ops, list):
                    for idx, op in enumerate(ops):
                        if isinstance(op, dict) and "from_path" in op:
                            issues.append(
                                TraceValidationIssue(
                                    code="RFC6902_WIRE_ALIAS",
                                    message=(
                                        "RFC 6902 wire operation must use 'from', not 'from_path'."
                                    ),
                                    line_number=line_number,
                                    json_path=f"$.value.payload.patch_rfc6902[{idx}].from_path",
                                )
                            )


class TraceValidator:
    """Validator implementing TraceValidatorProtocol for .gbx.ndjson trace bundles."""

    def __init__(
        self,
        *,
        scrubber: PhiSecretScrubber | None = None,
        max_bundle_bytes: int = MAX_BUNDLE_BYTES,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if isinstance(max_bundle_bytes, bool) or not isinstance(max_bundle_bytes, int):
            raise ValueError("max_bundle_bytes must be a non-bool integer.")
        if max_bundle_bytes < 1 or max_bundle_bytes > MAX_BUNDLE_BYTES:
            raise ValueError(
                f"max_bundle_bytes must be within [1, {MAX_BUNDLE_BYTES}] (got {max_bundle_bytes})."
            )
        self._scrubber: PhiSecretScrubber = (
            scrubber if scrubber is not None else PhiSecretScrubber()
        )
        self._max_bundle_bytes: int = max_bundle_bytes
        self._clock: Callable[[], datetime] = (
            clock if clock is not None else lambda: datetime.now(UTC)
        )

    def validate_ndjson(self, path: Path) -> TraceBundleReceipt:
        """Validate a .gbx.ndjson file and return a C8 TraceBundleReceipt."""
        report = self.validate_report(path)
        if report.receipt is None:
            raise TraceValidationError(report.trace_path, report.issues)
        return report.receipt

    def validate_report(self, path: Path) -> TraceValidationReport:
        """Validate a .gbx.ndjson file and return a complete TraceValidationReport."""
        if not path.is_file():
            raise FileNotFoundError(f"Trace bundle not found: {path.name!r}")

        safe_path = self._safe_trace_path(path)
        raw_bytes = path.read_bytes()
        byte_size = len(raw_bytes)
        within_2mb_budget = byte_size <= MAX_BUNDLE_BYTES
        within_configured_budget = byte_size <= self._max_bundle_bytes
        sha256 = hashlib.sha256(raw_bytes).hexdigest()
        validated_at = self._clock()
        if validated_at.tzinfo is None or validated_at.utcoffset() is None:
            raise ValueError("TraceValidator clock must return a timezone-aware UTC datetime.")
        validated_at = validated_at.astimezone(UTC)

        structural_issues: list[TraceValidationIssue] = []
        policy_issues: list[TraceValidationIssue] = []

        if not within_configured_budget and within_2mb_budget:
            structural_issues.append(
                TraceValidationIssue(
                    code="BUNDLE_BUDGET_EXCEEDED",
                    message=(
                        f"Trace size ({byte_size} bytes) exceeds configured max_bundle_bytes "
                        f"({self._max_bundle_bytes})."
                    ),
                )
            )
        elif not within_2mb_budget:
            policy_issues.append(
                TraceValidationIssue(
                    code="BUNDLE_SIZE_EXCEEDED",
                    message=(
                        f"Trace size ({byte_size} bytes) exceeds 2 MB cap "
                        f"({MAX_BUNDLE_BYTES} bytes)."
                    ),
                )
            )

        try:
            raw_text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            structural_issues.append(
                TraceValidationIssue(
                    code="INVALID_UTF8",
                    message=f"Trace file is not valid UTF-8: {exc.reason}.",
                )
            )
            return TraceValidationReport(
                trace_path=safe_path,
                passed=False,
                receipt=None,
                issues=tuple(structural_issues + policy_issues),
            )

        indexed_lines = [
            (line_no, line)
            for line_no, line in enumerate(raw_text.splitlines(), start=1)
            if line.strip()
        ]
        if not indexed_lines:
            structural_issues.append(
                TraceValidationIssue(
                    code="EMPTY_TRACE",
                    message="Trace file contains zero non-empty NDJSON event lines.",
                )
            )
            return TraceValidationReport(
                trace_path=safe_path,
                passed=False,
                receipt=None,
                issues=tuple(structural_issues + policy_issues),
            )

        all_findings: list[tuple[int, ScrubFinding]] = []
        seen_lineage: dict[str, str] = {}
        artifact_types: set[ArtifactType] = set()
        has_origin_manifest = False
        all_manifests_synthetic = True

        for line_no, line in indexed_lines:
            try:
                data = json.loads(line, parse_constant=_reject_json_constant)
            except (json.JSONDecodeError, ValueError) as exc:
                raw_findings = self._scrubber.scan_raw_text(line, json_path=f"line:{line_no}")
                for finding in raw_findings:
                    all_findings.append((line_no, finding))
                structural_issues.append(
                    TraceValidationIssue(
                        code="MALFORMED_JSON",
                        message=f"Malformed JSON on line {line_no}: {type(exc).__name__}.",
                        line_number=line_no,
                    )
                )
                continue

            if not isinstance(data, dict):
                raw_findings = self._scrubber.scan_raw_text(line, json_path=f"line:{line_no}")
                for finding in raw_findings:
                    all_findings.append((line_no, finding))
                structural_issues.append(
                    TraceValidationIssue(
                        code="MALFORMED_JSON",
                        message=(
                            f"Expected JSON object on line {line_no}, got {type(data).__name__}."
                        ),
                        line_number=line_no,
                    )
                )
                continue

            payload_findings = self._scrubber.scan_payload(data)
            for finding in payload_findings:
                all_findings.append((line_no, finding))

            _scan_banned_ports(
                data,
                line_number=line_no,
                json_path="$",
                issues=structural_issues,
                scrubber=self._scrubber,
            )
            _check_rfc6902_wire_aliases(data, line_number=line_no, issues=structural_issues)

            try:
                event = _AGUI_EVENT_ADAPTER.validate_python(data)
            except ValidationError as exc:
                structural_issues.append(
                    TraceValidationIssue(
                        code="AGUI_SCHEMA_ERROR",
                        message=(
                            "AG-UI 1.0 schema validation failed: "
                            f"{_summarize_validation_error(exc, self._scrubber)}"
                        ),
                        line_number=line_no,
                        json_path="$",
                    )
                )
                continue

            raw_meta = getattr(event, "metadata", None)
            md: GlassboxMetadata | None = None
            if not isinstance(raw_meta, dict) or "glassbox" not in raw_meta:
                structural_issues.append(
                    TraceValidationIssue(
                        code="METADATA_SCHEMA_ERROR",
                        message="Event is missing required metadata['glassbox'] C1 payload.",
                        line_number=line_no,
                        json_path="$.metadata.glassbox",
                    )
                )
            else:
                try:
                    md = GlassboxMetadata.model_validate(raw_meta["glassbox"])
                except ValidationError as exc:
                    structural_issues.append(
                        TraceValidationIssue(
                            code="METADATA_SCHEMA_ERROR",
                            message=(
                                "Invalid C1 GlassboxMetadata: "
                                f"{_summarize_validation_error(exc, self._scrubber)}"
                            ),
                            line_number=line_no,
                            json_path="$.metadata.glassbox",
                        )
                    )

            if md is not None:
                for key, val in md.lineage_keys.items():
                    prev = seen_lineage.get(key)
                    if prev is not None and prev != val:
                        structural_issues.append(
                            TraceValidationIssue(
                                code="LINEAGE_KEY_CONFLICT",
                                message=f"Lineage key {key!r} conflicted across trace events.",
                                line_number=line_no,
                                json_path=f"$.metadata.glassbox.lineage_keys.{key}",
                            )
                        )
                    else:
                        seen_lineage[key] = val

            if event.type == EventType.CUSTOM:
                try:
                    custom_payload = _CUSTOM_PAYLOAD_ADAPTER.validate_python(event.value)
                except ValidationError as exc:
                    structural_issues.append(
                        TraceValidationIssue(
                            code="CUSTOM_PAYLOAD_SCHEMA_ERROR",
                            message=(
                                "Invalid glassbox custom event payload: "
                                f"{_summarize_validation_error(exc, self._scrubber)}"
                            ),
                            line_number=line_no,
                            json_path="$.value",
                        )
                    )
                else:
                    if custom_payload.event_name.value != event.name:
                        structural_issues.append(
                            TraceValidationIssue(
                                code="CUSTOM_EVENT_NAME_MISMATCH",
                                message=(
                                    f"CustomEvent.name ({event.name!r}) does not match "
                                    f"value.event_name ({custom_payload.event_name.value!r})."
                                ),
                                line_number=line_no,
                                json_path="$.name",
                            )
                        )
                    if isinstance(custom_payload, OriginManifestPayload):
                        has_origin_manifest = True
                        all_manifests_synthetic = (
                            all_manifests_synthetic
                            and custom_payload.manifest.zero_phi_attestation.is_synthetic
                        )
                        artifact_types.add(ArtifactType.SOURCE_MANIFEST)
                    elif isinstance(custom_payload, ArtifactEmittedPayload):
                        artifact_types.add(custom_payload.artifact_type)
                        if isinstance(custom_payload.payload, SourceManifestArtifact):
                            all_manifests_synthetic = (
                                all_manifests_synthetic
                                and custom_payload.payload.zero_phi_attestation.is_synthetic
                            )

        secret_findings = [(ln, f) for ln, f in all_findings if f.category == ScrubCategory.SECRET]
        host_path_findings = [
            (ln, f) for ln, f in all_findings if f.category == ScrubCategory.HOST_PATH
        ]
        phi_findings = [(ln, f) for ln, f in all_findings if f.category == ScrubCategory.PHI]

        zero_secret_violations = not secret_findings
        zero_host_path_leaks = not host_path_findings
        has_phi_leak = bool(phi_findings)
        is_synthetic_verified = has_origin_manifest and all_manifests_synthetic and not has_phi_leak
        passed = (
            within_2mb_budget
            and within_configured_budget
            and is_synthetic_verified
            and zero_secret_violations
            and zero_host_path_leaks
        )

        if not has_origin_manifest:
            policy_issues.append(
                TraceValidationIssue(
                    code="MISSING_ORIGIN_MANIFEST",
                    message="Trace is missing a Stage 0 glassbox.origin.manifest event.",
                )
            )
        elif not all_manifests_synthetic:
            policy_issues.append(
                TraceValidationIssue(
                    code="SYNTHETIC_ATTESTATION_FAILED",
                    message="SourceManifestArtifact zero_phi_attestation.is_synthetic is False.",
                )
            )

        for ln, finding in phi_findings:
            policy_issues.append(
                TraceValidationIssue(
                    code="PHI_LEAK_DETECTED",
                    message=f"PHI pattern detected ({finding.rule_name}).",
                    line_number=ln,
                    json_path=finding.json_path,
                )
            )
        for ln, finding in secret_findings:
            policy_issues.append(
                TraceValidationIssue(
                    code="SECRET_LEAK_DETECTED",
                    message=f"Secret pattern detected ({finding.rule_name}).",
                    line_number=ln,
                    json_path=finding.json_path,
                )
            )
        for ln, finding in host_path_findings:
            policy_issues.append(
                TraceValidationIssue(
                    code="HOST_PATH_LEAK_DETECTED",
                    message=f"Host path pattern detected ({finding.rule_name}).",
                    line_number=ln,
                    json_path=finding.json_path,
                )
            )

        if structural_issues:
            return TraceValidationReport(
                trace_path=safe_path,
                passed=False,
                receipt=None,
                issues=tuple(structural_issues + policy_issues),
            )

        receipt = TraceBundleReceipt(
            trace_path=safe_path,
            event_count=len(indexed_lines),
            byte_size=byte_size,
            within_2mb_budget=within_2mb_budget,
            is_synthetic_verified=is_synthetic_verified,
            zero_secret_violations=zero_secret_violations,
            zero_host_path_leaks=zero_host_path_leaks,
            passed=passed,
            sha256=sha256,
            validated_at=validated_at,
            artifact_types_present=sorted(artifact_types, key=lambda item: item.value),
        )
        return TraceValidationReport(
            trace_path=safe_path,
            passed=receipt.passed,
            receipt=receipt,
            issues=tuple(policy_issues),
        )

    def _safe_trace_path(self, path: Path) -> str:
        resolved = path.resolve()
        cwd = Path.cwd().resolve()
        try:
            candidate = resolved.relative_to(cwd).as_posix()
        except ValueError:
            candidate = path.name or "trace.gbx.ndjson"
        if not candidate or self._scrubber.scan_raw_text(candidate, json_path="$trace_path"):
            fallback = path.name or "trace.gbx.ndjson"
            if self._scrubber.scan_raw_text(fallback, json_path="$trace_path"):
                return "trace.gbx.ndjson"
            return fallback
        return candidate
