"""Zero-drift single-source JSON Schema + TypeScript codegen parity tests."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from scripts.export_ts_contracts import build_json_schema, render_json_schema, render_typescript

from src.contracts import ArtifactType, GlassboxEventName

TS_BUILTIN_TYPES: frozenset[str] = frozenset(
    {
        "Record",
        "ReadonlyArray",
        "Partial",
        "Required",
        "Readonly",
        "Pick",
        "Omit",
    }
)

_COMMENT_OR_STRING_RE = re.compile(
    r'/\*[\s\S]*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',
)
_DECLARED_EXPORT_RE = re.compile(r"\bexport\s+(?:interface|type)\s+([A-Za-z_][A-Za-z0-9_]*)\b")
_EXPORT_DECL_START_RE = re.compile(
    r"\bexport\s+(interface|type)\s+([A-Za-z_][A-Za-z0-9_]*)\b",
)
_PASCAL_CASE_TYPE_RE = re.compile(r"\b[A-Z][A-Za-z0-9_]*\b")
_INDEX_SIGNATURE_RE = re.compile(
    r"^(?:readonly\s+)?\[[^:\]]+:\s*([^\]]+)\]\s*:\s*(.+)$",
    re.DOTALL,
)
_PROPERTY_DECL_RE = re.compile(
    r'^(?:readonly\s+)?(?:[A-Za-z_$][A-Za-z0-9_$]*|"")\??\s*:\s*(.+)$',
    re.DOTALL,
)


def _strip_comments_and_string_contents(ts_source: str) -> str:
    def _replace(match: re.Match[str]) -> str:
        token = match.group(0)
        if token.startswith(('"', "'")):
            return '""'
        return " "

    return _COMMENT_OR_STRING_RE.sub(_replace, ts_source)


def _find_matching_brace(text: str, open_idx: int) -> int:
    depth = 0
    for idx in range(open_idx, len(text)):
        ch = text[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return idx
    raise AssertionError(f"Unbalanced '{{' in generated TypeScript at offset {open_idx}")


def _find_top_level_semicolon(text: str, start_idx: int) -> int:
    depth = 0
    for idx in range(start_idx, len(text)):
        ch = text[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif ch == ";" and depth == 0:
            return idx
    raise AssertionError(f"Missing terminating ';' in export type at offset {start_idx}")


def _split_top_level_members(body: str) -> list[str]:
    members: list[str] = []
    depth = 0
    start = 0
    for idx, ch in enumerate(body):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif ch == ";" and depth == 0:
            member = body[start:idx].strip()
            if member:
                members.append(member)
            start = idx + 1
    trailing = body[start:].strip()
    if trailing:
        members.append(trailing)
    return members


def _extract_refs_from_type_expr(expr: str) -> set[str]:
    refs: set[str] = set()
    idx = 0
    while idx < len(expr):
        open_brace = expr.find("{", idx)
        if open_brace == -1:
            refs.update(_PASCAL_CASE_TYPE_RE.findall(expr[idx:]))
            break
        refs.update(_PASCAL_CASE_TYPE_RE.findall(expr[idx:open_brace]))
        close_brace = _find_matching_brace(expr, open_brace)
        refs.update(_extract_refs_from_object_body(expr[open_brace + 1 : close_brace]))
        idx = close_brace + 1
    return refs


def _extract_refs_from_object_body(body: str) -> set[str]:
    refs: set[str] = set()
    for member in _split_top_level_members(body):
        idx_match = _INDEX_SIGNATURE_RE.match(member)
        if idx_match:
            refs.update(_extract_refs_from_type_expr(idx_match.group(1)))
            refs.update(_extract_refs_from_type_expr(idx_match.group(2)))
            continue
        prop_match = _PROPERTY_DECL_RE.match(member)
        if prop_match:
            refs.update(_extract_refs_from_type_expr(prop_match.group(1)))
            continue
        raise AssertionError(f"Unrecognized interface/object member syntax: {member!r}")
    return refs


def _collect_ts_type_declarations_and_references(ts_source: str) -> tuple[set[str], set[str]]:
    sanitized = _strip_comments_and_string_contents(ts_source)
    declared = set(_DECLARED_EXPORT_RE.findall(sanitized))
    referenced: set[str] = set()

    pos = 0
    while True:
        match = _EXPORT_DECL_START_RE.search(sanitized, pos)
        if match is None:
            break
        kind = match.group(1)
        after_name = match.end()
        if kind == "interface":
            open_brace = sanitized.find("{", after_name)
            assert open_brace != -1, f"Missing '{{' for export interface {match.group(2)}"
            header_tail = sanitized[after_name:open_brace].strip()
            if header_tail.startswith("extends"):
                referenced.update(_extract_refs_from_type_expr(header_tail.removeprefix("extends")))
            close_brace = _find_matching_brace(sanitized, open_brace)
            referenced.update(
                _extract_refs_from_object_body(sanitized[open_brace + 1 : close_brace])
            )
            pos = close_brace + 1
        else:
            eq_idx = sanitized.find("=", after_name)
            assert eq_idx != -1, f"Missing '=' for export type {match.group(2)}"
            semi_idx = _find_top_level_semicolon(sanitized, eq_idx + 1)
            referenced.update(_extract_refs_from_type_expr(sanitized[eq_idx + 1 : semi_idx]))
            pos = semi_idx + 1

    return declared, referenced


def test_export_ts_contracts_check_zero_drift(repo_root: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(repo_root / "scripts" / "export_ts_contracts.py"), "--check"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"--check failed:\n{result.stdout}\n{result.stderr}"
    assert "in sync (glassbox.v1.1)" in result.stdout


def test_codegen_determinism_and_ts_surface(repo_root: Path) -> None:
    schema_1 = build_json_schema()
    schema_2 = build_json_schema()
    assert render_json_schema(schema_1) == render_json_schema(schema_2)
    assert render_typescript(schema_1) == render_typescript(schema_2)

    schema_path = repo_root / "frontend" / "src" / "contracts" / "glassbox.v1.1.schema.json"
    ts_path = repo_root / "frontend" / "src" / "contracts" / "generated.ts"

    parsed_schema = json.loads(schema_path.read_text(encoding="utf-8"))
    assert parsed_schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert "GlassboxEventName" in parsed_schema["$defs"]
    assert "GlassboxMetadata" in parsed_schema["$defs"]
    assert "TraceBundleReceipt" in parsed_schema["$defs"]

    ts_text = ts_path.read_text(encoding="utf-8")
    assert 'export const GLASSBOX_SCHEMA_VERSION = "glassbox.v1.1" as const;' in ts_text
    # Vite erasableSyntaxOnly compatibility: zero runtime TS `enum` declarations.
    assert re.search(r"\bexport\s+enum\b", ts_text) is None

    required_exports = [
        "export type GlassboxEventName =",
        "export interface GlassboxMetadata",
        "export interface TopologySpec",
        "export interface SourceManifestArtifact",
        "export interface TextProvenanceArtifact",
        "export interface CodeGateArtifact",
        "export interface HitlDecisionArtifact",
        "export interface TableDeltaArtifact",
        "export interface MetricCompareArtifact",
        "export interface JsonStateArtifact",
        "export interface RichVisualArtifact",
        "export interface TraceBundleReceipt",
        "export interface GlassboxRuntimeConfig",
        "export interface ArtifactEmittedPayload",
        "export type GlassboxArtifact =",
        "export type GlassboxCustomEventPayload =",
        "export interface GlassboxAgUiEvent",
    ]
    for marker in required_exports:
        assert marker in ts_text, f"Missing expected TS export: {marker}"

    for art_type in ArtifactType:
        assert f'readonly artifact_type: "{art_type.value}";' in ts_text

    for evt_name in GlassboxEventName:
        assert f'"{evt_name.value}"' in ts_text


def test_generated_ts_has_no_unresolved_type_references(repo_root: Path) -> None:
    ts_path = repo_root / "frontend" / "src" / "contracts" / "generated.ts"
    ts_text = ts_path.read_text(encoding="utf-8")

    declared, referenced = _collect_ts_type_declarations_and_references(ts_text)
    assert "GlassboxEventName" in declared
    assert "GlassboxEventName" in referenced

    unresolved = sorted(referenced - declared - TS_BUILTIN_TYPES)
    assert not unresolved, f"Unresolved TypeScript type references (TS2304): {unresolved}"


def test_unresolved_type_reference_checker_catches_missing_types() -> None:
    sample_ts = """
    export interface KnownType {
      readonly ok: string;
      readonly literal: "<10 (Suppressed)";
      readonly event?: MissingPropType;
      readonly items: ReadonlyArray<MissingArrayItem>;
      readonly mapping: Readonly<Record<string, MissingRecordVal>>;
      readonly subset: Partial<Required<Pick<Omit<KnownType, "ok">, "literal">>>;
    }

    export type SampleUnion = KnownType | MissingUnionMember;
    """
    declared, referenced = _collect_ts_type_declarations_and_references(sample_ts)
    assert declared == {"KnownType", "SampleUnion"}
    unresolved = sorted(referenced - declared - TS_BUILTIN_TYPES)
    assert unresolved == [
        "MissingArrayItem",
        "MissingPropType",
        "MissingRecordVal",
        "MissingUnionMember",
    ]
