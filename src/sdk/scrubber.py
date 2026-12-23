"""Fail-closed PII, PHI, host-path, and secret scrubber for glassbox-flow SDK (M1)."""

from __future__ import annotations

import copy
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final

__all__ = [
    "PhiSecretScrubber",
    "ScrubCategory",
    "ScrubFinding",
    "ScrubViolationError",
]


class ScrubCategory(StrEnum):
    """Top-level leak category aligned with C8 TraceBundleReceipt booleans."""

    SECRET = "secret"
    HOST_PATH = "host_path"
    PHI = "phi"


@dataclass(frozen=True, slots=True)
class ScrubFinding:
    """Metadata-only scrubber finding (never stores raw matched secret/PHI/path text)."""

    category: ScrubCategory
    rule_name: str
    json_path: str


class ScrubViolationError(ValueError):
    """Raised in fail-closed strict mode when secrets, host paths, or PHI are detected."""

    def __init__(self, findings: Sequence[ScrubFinding]) -> None:
        self.findings: tuple[ScrubFinding, ...] = tuple(findings)
        summary = ", ".join(
            f"{finding.category.value}:{finding.rule_name}@{finding.json_path}"
            for finding in self.findings
        )
        super().__init__(
            f"Fail-closed scrubber blocked payload ({len(self.findings)} finding(s)): {summary}"
        )


@dataclass(frozen=True, slots=True)
class _TextRule:
    category: ScrubCategory
    rule_name: str
    marker: str
    pattern: re.Pattern[str]


_MACOS_HOME_PREFIX: Final[str] = "/" + "Users" + "/"
_LINUX_HOME_PREFIX: Final[str] = "/" + "home" + "/"
_WIN_HOME_PREFIX: Final[str] = r"[A-Za-z]:\\" + "Users" + r"\\"
_WIN_HOME_JSON_PREFIX: Final[str] = r"[A-Za-z]:\\\\" + "Users" + r"\\\\"

_ALREADY_REDACTED_RE: Final[re.Pattern[str]] = re.compile(r"^\[REDACTED:[A-Z_]+\]$")

_SENSITIVE_DICT_KEYS: Final[frozenset[str]] = frozenset(
    {
        "x-forwarded-access-token",
        "authorization",
        "x-api-key",
        "api_key",
        "access_token",
        "client_secret",
        "refresh_token",
        "id_token",
        "password",
        "passwd",
        "secret_key",
        "databricks_token",
    }
)

_SAFE_CONTRACT_KEYS: Final[frozenset[str]] = frozenset(
    {
        "has_token_present",
        "masked_columns",
        "fail_closed_enforced",
        "principal_label",
        "auth_mode",
        "allowed_scopes",
    }
)

_HOST_PATH_RE: Final[re.Pattern[str]] = re.compile(
    r"(?:"
    r"(?<![A-Za-z0-9])" + re.escape(_MACOS_HOME_PREFIX) + r"[A-Za-z0-9._-]+(?:/[^\s'\"`,;)}\]]*)?"
    r"|(?<![A-Za-z0-9])" + re.escape(_LINUX_HOME_PREFIX) + r"[A-Za-z0-9._-]+(?:/[^\s'\"`,;)}\]]*)?"
    r"|(?<![A-Za-z0-9])" + _WIN_HOME_JSON_PREFIX + r"[A-Za-z0-9._-]+(?:\\\\[^\s'\"`,;)}\]]*)?"
    r"|(?<![A-Za-z0-9])" + _WIN_HOME_PREFIX + r"[A-Za-z0-9._-]+(?:\\[^\s'\"`,;)}\]]*)?"
    r")"
)

_TEXT_RULES: Final[tuple[_TextRule, ...]] = (
    _TextRule(
        category=ScrubCategory.SECRET,
        rule_name="pat",
        marker="[REDACTED:PAT]",
        pattern=re.compile(r"\bdapi[A-Fa-f0-9]{16,}\b"),
    ),
    _TextRule(
        category=ScrubCategory.SECRET,
        rule_name="bearer_token",
        marker="[REDACTED:BEARER]",
        pattern=re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{16,}"),
    ),
    _TextRule(
        category=ScrubCategory.SECRET,
        rule_name="jwt",
        marker="[REDACTED:JWT]",
        pattern=re.compile(
            r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"
        ),
    ),
    _TextRule(
        category=ScrubCategory.SECRET,
        rule_name="api_key",
        marker="[REDACTED:API_KEY]",
        pattern=re.compile(
            r"(?:\bsk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{20,}\b"
            r"|\bAIza[0-9A-Za-z_-]{35}\b)"
        ),
    ),
    _TextRule(
        category=ScrubCategory.SECRET,
        rule_name="basic_auth_url",
        marker="[REDACTED:BASIC_AUTH]",
        pattern=re.compile(r"\b[A-Za-z][A-Za-z0-9+.-]*://[^\s/@:'\"`]*:[^\s/@'\"`]+@[^\s/'\"`]+"),
    ),
    _TextRule(
        category=ScrubCategory.SECRET,
        rule_name="auth_header",
        marker="[REDACTED:AUTH_HEADER]",
        pattern=re.compile(
            r"(?i)\b(?:x-forwarded-access-token|authorization|x-api-key)"
            r"\s*[:=]\s*(?!\[REDACTED:[A-Z_]+\])(?:(?:basic|bearer|digest|negotiate)[ \t]+)?\S+"
        ),
    ),
    _TextRule(
        category=ScrubCategory.HOST_PATH,
        rule_name="host_path",
        marker="[REDACTED:HOST_PATH]",
        pattern=_HOST_PATH_RE,
    ),
    _TextRule(
        category=ScrubCategory.PHI,
        rule_name="phi_ssn",
        marker="[REDACTED:PHI_SSN]",
        pattern=re.compile(r"(?<![A-Za-z0-9-])\d{3}-\d{2}-\d{4}(?![A-Za-z0-9-])"),
    ),
    _TextRule(
        category=ScrubCategory.PHI,
        rule_name="phi_mrn",
        marker="[REDACTED:PHI_MRN]",
        pattern=re.compile(r"(?i)\bMRN\s*[:#=-]\s*[A-Za-z0-9-]{5,}\b"),
    ),
    _TextRule(
        category=ScrubCategory.PHI,
        rule_name="phi_email",
        marker="[REDACTED:PHI_EMAIL]",
        pattern=re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    ),
    _TextRule(
        category=ScrubCategory.PHI,
        rule_name="phi_phone",
        marker="[REDACTED:PHI_PHONE]",
        pattern=re.compile(
            r"(?<![A-Za-z0-9-])(?:\+?1[-.\s]?)?"
            r"(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}(?![A-Za-z0-9-])"
        ),
    ),
)


def _sorted_set_elements(items: set[Any] | frozenset[Any]) -> list[Any]:
    return sorted(items, key=lambda item: (type(item).__qualname__, repr(item)))


def _ensure_hashable_key(value: Any, raw_type_name: str) -> Any:
    try:
        hash(value)
    except TypeError:
        return f"[REDACTED:KEY:{raw_type_name}]"
    return value


def _extract_sensitive_key_name(raw_key: Any) -> str:
    if isinstance(raw_key, str):
        return raw_key.strip().lower()
    if isinstance(raw_key, (bytes, bytearray, memoryview)):
        return bytes(raw_key).decode("utf-8", errors="replace").strip().lower()
    return ""


class PhiSecretScrubber:
    """Deterministic fail-closed scrubber implementing ScrubberProtocol.

    Detects and either blocks (`strict=True`) or redacts (`strict=False`) secrets,
    workstation host paths, NUL bytes, and raw PHI patterns without mutating caller data.
    """

    def scrub_and_validate(
        self,
        payload: Mapping[Any, Any],
        *,
        strict: bool = True,
    ) -> dict[Any, Any]:
        """Scrub a mapping payload; raises ScrubViolationError when strict=True and leaks exist."""
        scrubbed, _ = self.scrub_with_findings(payload, strict=strict)
        return scrubbed

    def scrub_with_findings(
        self,
        payload: Mapping[Any, Any],
        *,
        strict: bool = True,
    ) -> tuple[dict[Any, Any], list[ScrubFinding]]:
        """Recursively scrub a mapping and return (scrubbed_dict_copy, findings)."""
        if not isinstance(payload, Mapping):
            raise TypeError(f"Expected mapping payload, got {type(payload).__name__}.")
        findings: list[ScrubFinding] = []
        scrubbed = self._walk_mapping(payload, json_path="$", findings=findings)
        if strict and findings:
            raise ScrubViolationError(findings)
        return scrubbed, findings

    def scan_payload(self, payload: Mapping[Any, Any]) -> list[ScrubFinding]:
        """Scan a mapping payload non-destructively and return all findings."""
        _, findings = self.scrub_with_findings(payload, strict=False)
        return findings

    def scan_raw_text(self, text: str, *, json_path: str = "$raw") -> list[ScrubFinding]:
        """Scan raw text (e.g., an NDJSON line) and return findings without echoing raw values."""
        _, findings = self._scrub_text(text, json_path=json_path)
        return findings

    def _scrub_text(self, text: str, *, json_path: str) -> tuple[str, list[ScrubFinding]]:
        working = text
        findings: list[ScrubFinding] = []

        if "\x00" in working:
            findings.append(
                ScrubFinding(
                    category=ScrubCategory.SECRET,
                    rule_name="nul_byte",
                    json_path=json_path,
                )
            )
            working = working.replace("\x00", "[REDACTED:AUTH_HEADER]")

        for rule in _TEXT_RULES:
            updated, count = rule.pattern.subn(rule.marker, working)
            if count > 0:
                findings.append(
                    ScrubFinding(
                        category=rule.category,
                        rule_name=rule.rule_name,
                        json_path=json_path,
                    )
                )
                working = updated

        return working, findings

    def _walk_mapping(
        self,
        mapping: Mapping[Any, Any],
        *,
        json_path: str,
        findings: list[ScrubFinding],
        sensitive_context: bool = False,
    ) -> dict[Any, Any]:
        result: dict[Any, Any] = {}
        for raw_key, raw_val in mapping.items():
            if isinstance(raw_key, str):
                scrubbed_key, key_findings = self._scrub_text(raw_key, json_path=json_path)
                for key_finding in key_findings:
                    findings.append(
                        ScrubFinding(
                            category=key_finding.category,
                            rule_name=key_finding.rule_name,
                            json_path=f"{json_path}.<key:{scrubbed_key}>",
                        )
                    )
                normalized_key = raw_key.strip().lower()
                child_path = f"{json_path}.{scrubbed_key}"
                out_key: Any = scrubbed_key
            else:
                key_type_name = type(raw_key).__name__
                key_path = f"{json_path}.<non_str_key:{key_type_name}>"
                normalized_key = _extract_sensitive_key_name(raw_key)
                scrubbed_non_str = self._walk_value(raw_key, json_path=key_path, findings=findings)
                out_key = _ensure_hashable_key(scrubbed_non_str, key_type_name)
                child_path = key_path

            is_sensitive_field = sensitive_context or (
                normalized_key in _SENSITIVE_DICT_KEYS and normalized_key not in _SAFE_CONTRACT_KEYS
            )
            if is_sensitive_field:
                result[out_key] = self._walk_sensitive_value(
                    raw_val,
                    json_path=child_path,
                    findings=findings,
                )
                continue

            result[out_key] = self._walk_value(raw_val, json_path=child_path, findings=findings)

        return result

    def _walk_sensitive_value(
        self,
        value: Any,
        *,
        json_path: str,
        findings: list[ScrubFinding],
    ) -> Any:
        if isinstance(value, str):
            if value == "" or _ALREADY_REDACTED_RE.fullmatch(value):
                return value
            if "\x00" in value:
                findings.append(
                    ScrubFinding(
                        category=ScrubCategory.SECRET,
                        rule_name="nul_byte",
                        json_path=json_path,
                    )
                )
            findings.append(
                ScrubFinding(
                    category=ScrubCategory.SECRET,
                    rule_name="auth_header",
                    json_path=json_path,
                )
            )
            return "[REDACTED:AUTH_HEADER]"

        if isinstance(value, (bytes, bytearray, memoryview)):
            raw_bytes = bytes(value)
            if not raw_bytes:
                return bytearray() if isinstance(value, bytearray) else b""
            decoded = raw_bytes.decode("utf-8", errors="replace")
            if _ALREADY_REDACTED_RE.fullmatch(decoded):
                return bytearray(raw_bytes) if isinstance(value, bytearray) else raw_bytes
            if b"\x00" in raw_bytes:
                findings.append(
                    ScrubFinding(
                        category=ScrubCategory.SECRET,
                        rule_name="nul_byte",
                        json_path=json_path,
                    )
                )
            findings.append(
                ScrubFinding(
                    category=ScrubCategory.SECRET,
                    rule_name="auth_header",
                    json_path=json_path,
                )
            )
            redacted = b"[REDACTED:AUTH_HEADER]"
            return bytearray(redacted) if isinstance(value, bytearray) else redacted

        if isinstance(value, os.PathLike):
            raw_path = os.fspath(value)
            decoded = (
                raw_path.decode("utf-8", errors="replace")
                if isinstance(raw_path, bytes)
                else raw_path
            )
            if decoded == "" or _ALREADY_REDACTED_RE.fullmatch(decoded):
                return copy.deepcopy(value)
            if "\x00" in decoded:
                findings.append(
                    ScrubFinding(
                        category=ScrubCategory.SECRET,
                        rule_name="nul_byte",
                        json_path=json_path,
                    )
                )
            findings.append(
                ScrubFinding(
                    category=ScrubCategory.SECRET,
                    rule_name="auth_header",
                    json_path=json_path,
                )
            )
            return "[REDACTED:AUTH_HEADER]"

        if isinstance(value, Mapping):
            return self._walk_mapping(
                value,
                json_path=json_path,
                findings=findings,
                sensitive_context=True,
            )

        if isinstance(value, list):
            return [
                self._walk_sensitive_value(item, json_path=f"{json_path}[{idx}]", findings=findings)
                for idx, item in enumerate(value)
            ]

        if isinstance(value, tuple):
            return tuple(
                self._walk_sensitive_value(item, json_path=f"{json_path}[{idx}]", findings=findings)
                for idx, item in enumerate(value)
            )

        if isinstance(value, (set, frozenset)):
            ordered = _sorted_set_elements(value)
            scrubbed_items = [
                _ensure_hashable_key(
                    self._walk_sensitive_value(
                        item,
                        json_path=f"{json_path}[{idx}]",
                        findings=findings,
                    ),
                    type(item).__name__,
                )
                for idx, item in enumerate(ordered)
            ]
            return (
                frozenset(scrubbed_items) if isinstance(value, frozenset) else set(scrubbed_items)
            )

        return copy.deepcopy(value)

    def _walk_value(
        self,
        value: Any,
        *,
        json_path: str,
        findings: list[ScrubFinding],
    ) -> Any:
        if isinstance(value, str):
            scrubbed, text_findings = self._scrub_text(value, json_path=json_path)
            findings.extend(text_findings)
            return scrubbed

        if isinstance(value, (bytes, bytearray, memoryview)):
            raw_bytes = bytes(value)
            decoded = raw_bytes.decode("utf-8", errors="replace")
            scrubbed_text, text_findings = self._scrub_text(decoded, json_path=json_path)
            findings.extend(text_findings)
            if text_findings:
                redacted = scrubbed_text.encode("utf-8")
                return bytearray(redacted) if isinstance(value, bytearray) else redacted
            return bytearray(raw_bytes) if isinstance(value, bytearray) else raw_bytes

        if isinstance(value, os.PathLike):
            raw_path = os.fspath(value)
            decoded = (
                raw_path.decode("utf-8", errors="replace")
                if isinstance(raw_path, bytes)
                else raw_path
            )
            scrubbed_text, path_findings = self._scrub_text(decoded, json_path=json_path)
            findings.extend(path_findings)
            if path_findings:
                return scrubbed_text
            return copy.deepcopy(value)

        if isinstance(value, Mapping):
            return self._walk_mapping(value, json_path=json_path, findings=findings)

        if isinstance(value, list):
            return [
                self._walk_value(item, json_path=f"{json_path}[{idx}]", findings=findings)
                for idx, item in enumerate(value)
            ]

        if isinstance(value, tuple):
            return tuple(
                self._walk_value(item, json_path=f"{json_path}[{idx}]", findings=findings)
                for idx, item in enumerate(value)
            )

        if isinstance(value, (set, frozenset)):
            ordered = _sorted_set_elements(value)
            scrubbed_items = [
                _ensure_hashable_key(
                    self._walk_value(item, json_path=f"{json_path}[{idx}]", findings=findings),
                    type(item).__name__,
                )
                for idx, item in enumerate(ordered)
            ]
            return (
                frozenset(scrubbed_items) if isinstance(value, frozenset) else set(scrubbed_items)
            )

        return copy.deepcopy(value)
