"""Deterministic single-source JSON Schema + TypeScript contract exporter.

Runs in pure Python 3.12 without Node/npm. Emits:
- frontend/src/contracts/glassbox.v1.1.schema.json
- frontend/src/contracts/generated.ts

Use `--check` for zero-drift verification.
"""

from __future__ import annotations

import argparse
import difflib
import json
import sys
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from src.contracts import (
    SCHEMA_VERSION,
    ArtifactEmittedPayload,
    ArtifactType,
    EdgeTraversedPayload,
    GlassboxArtifact,
    GlassboxCustomEventPayload,
    GlassboxEventName,
    GlassboxMetadata,
    GlassboxRuntimeConfig,
    GuardrailEvaluatedPayload,
    OriginManifestPayload,
    TopologyDeclaredPayload,
    TopologySpec,
    TraceBundleReceipt,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_JSON_PATH = REPO_ROOT / "frontend" / "src" / "contracts" / "glassbox.v1.1.schema.json"
TS_OUTPUT_PATH = REPO_ROOT / "frontend" / "src" / "contracts" / "generated.ts"


class GlassboxContractCatalog(BaseModel):
    """Root serialization catalog pulling every exported C1-C8 type into $defs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    metadata: GlassboxMetadata
    topology: TopologySpec
    artifact: GlassboxArtifact
    topology_declared: TopologyDeclaredPayload
    origin_manifest: OriginManifestPayload
    edge_traversed: EdgeTraversedPayload
    guardrail_evaluated: GuardrailEvaluatedPayload
    artifact_emitted: ArtifactEmittedPayload
    custom_event_payload: GlassboxCustomEventPayload
    event_name: GlassboxEventName
    receipt: TraceBundleReceipt
    runtime_config: GlassboxRuntimeConfig


def build_json_schema() -> dict[str, Any]:
    """Generate canonical Pydantic v2 JSON Schema (serialization mode)."""
    schema = GlassboxContractCatalog.model_json_schema(mode="serialization")
    schema["$id"] = f"https://glassbox-flow.local/schemas/{SCHEMA_VERSION}.schema.json"
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    return schema


def render_json_schema(schema: dict[str, Any]) -> str:
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


def _ts_literal(val: Any) -> str:
    return json.dumps(val, ensure_ascii=True)


def _ts_prop_name(name: str) -> str:
    if name.isidentifier() and not name.startswith("$"):
        return name
    return json.dumps(name, ensure_ascii=True)


def _schema_to_ts(node: dict[str, Any], indent: int = 0) -> str:
    if "$ref" in node:
        ref = str(node["$ref"])
        return ref.rsplit("/", maxsplit=1)[-1]

    if "const" in node:
        return _ts_literal(node["const"])

    if "enum" in node:
        return " | ".join(_ts_literal(item) for item in node["enum"])

    for union_key in ("oneOf", "anyOf"):
        if union_key in node:
            parts: list[str] = []
            for sub in node[union_key]:
                rendered = _schema_to_ts(sub, indent)
                if rendered not in parts:
                    parts.append(rendered)
            return " | ".join(parts)

    if "allOf" in node:
        parts = [_schema_to_ts(sub, indent) for sub in node["allOf"]]
        return " & ".join(parts)

    schema_type = node.get("type")
    if isinstance(schema_type, list):
        mapped = [_schema_to_ts({**node, "type": t}, indent) for t in schema_type]
        deduped: list[str] = []
        for item in mapped:
            if item not in deduped:
                deduped.append(item)
        return " | ".join(deduped)

    if schema_type == "string":
        return "string"
    if schema_type in {"integer", "number"}:
        return "number"
    if schema_type == "boolean":
        return "boolean"
    if schema_type == "null":
        return "null"

    if schema_type == "array":
        items = node.get("items")
        if isinstance(items, dict):
            inner = _schema_to_ts(items, indent)
            if " | " in inner or " & " in inner:
                return f"readonly ({inner})[]"
            return f"readonly {inner}[]"
        return "readonly unknown[]"

    if schema_type == "object":
        props = node.get("properties")
        if isinstance(props, dict) and props:
            req = set(node.get("required", []))
            pad = " " * (indent + 2)
            close_pad = " " * indent
            lines = ["{"]
            for key in sorted(props.keys()):
                prop_schema = props[key]
                is_required = key in req or "const" in prop_schema
                opt = "" if is_required else "?"
                ts_type = _schema_to_ts(prop_schema, indent + 2)
                lines.append(f"{pad}readonly {_ts_prop_name(key)}{opt}: {ts_type};")
            lines.append(f"{close_pad}}}")
            return "\n".join(lines)

        additional = node.get("additionalProperties")
        if isinstance(additional, dict):
            val_type = _schema_to_ts(additional, indent)
            return f"Readonly<Record<string, {val_type}>>"
        if additional is False:
            return "Readonly<Record<string, never>>"
        return "Readonly<Record<string, unknown>>"

    return "unknown"


def _emit_def(name: str, definition: dict[str, Any]) -> str:
    if "enum" in definition:
        members = " | ".join(_ts_literal(v) for v in definition["enum"])
        return f"export type {name} = {members};"

    if definition.get("type") == "object" and isinstance(definition.get("properties"), dict):
        props: dict[str, Any] = definition["properties"]
        required = set(definition.get("required", []))
        lines = [f"export interface {name} {{"]
        for prop_name in sorted(props.keys()):
            prop_schema = props[prop_name]
            is_required = prop_name in required or "const" in prop_schema
            opt = "" if is_required else "?"
            ts_type = _schema_to_ts(prop_schema, indent=2)
            lines.append(f"  readonly {_ts_prop_name(prop_name)}{opt}: {ts_type};")
        lines.append("}")
        return "\n".join(lines)

    return f"export type {name} = {_schema_to_ts(definition)};"


def render_typescript(schema: dict[str, Any]) -> str:
    """Deterministically translate canonical JSON Schema $defs into strict TypeScript."""
    defs: dict[str, dict[str, Any]] = schema.get("$defs", {})
    event_names = ", ".join(_ts_literal(item.value) for item in GlassboxEventName)
    artifact_types = ", ".join(_ts_literal(item.value) for item in ArtifactType)

    lines: list[str] = [
        "/*",
        " * AUTO-GENERATED FILE — DO NOT EDIT MANUALLY.",
        f" * Source: src/contracts/ ({SCHEMA_VERSION})",
        " * Generator: scripts/export_ts_contracts.py",
        " */",
        "",
        f'export const GLASSBOX_SCHEMA_VERSION = "{SCHEMA_VERSION}" as const;',
        f"export const GLASSBOX_EVENT_NAMES = [{event_names}] as const;",
        f"export const GLASSBOX_ARTIFACT_TYPES = [{artifact_types}] as const;",
        "",
    ]

    for def_name in sorted(defs.keys()):
        lines.append(_emit_def(def_name, defs[def_name]))
        lines.append("")

    # Explicit top-level discriminated unions matching Python type aliases.
    artifact_union = " | ".join(
        [
            "SourceManifestArtifact",
            "TextProvenanceArtifact",
            "CodeGateArtifact",
            "HitlDecisionArtifact",
            "TableDeltaArtifact",
            "MetricCompareArtifact",
            "JsonStateArtifact",
            "RichVisualArtifact",
        ]
    )
    custom_payload_union = " | ".join(
        [
            "TopologyDeclaredPayload",
            "OriginManifestPayload",
            "EdgeTraversedPayload",
            "GuardrailEvaluatedPayload",
            "ArtifactEmittedPayload",
        ]
    )

    lines.extend(
        [
            f"export type GlassboxArtifact = {artifact_union};",
            "",
            f"export type GlassboxCustomEventPayload = {custom_payload_union};",
            "",
            "export interface GlassboxEventMetadataEnvelope {",
            "  readonly glassbox?: GlassboxMetadata;",
            "  readonly [key: string]: unknown;",
            "}",
            "",
            "export interface GlassboxAgUiEvent {",
            "  readonly type: string;",
            "  readonly timestamp?: number;",
            "  readonly rawEvent?: unknown;",
            "  readonly metadata?: GlassboxEventMetadataEnvelope;",
            "  readonly name?: GlassboxEventName | string;",
            "  readonly value?: GlassboxCustomEventPayload | unknown;",
            "  readonly [key: string]: unknown;",
            "}",
            "",
        ]
    )

    return "\n".join(lines)


def _check_file(path: Path, expected: str) -> list[str]:
    if not path.exists():
        return [f"Missing generated file: {path.relative_to(REPO_ROOT).as_posix()}"]
    actual = path.read_text(encoding="utf-8")
    if actual == expected:
        return []
    diff = list(
        difflib.unified_diff(
            actual.splitlines(keepends=True),
            expected.splitlines(keepends=True),
            fromfile=f"{path.relative_to(REPO_ROOT).as_posix()} (on disk)",
            tofile=f"{path.relative_to(REPO_ROOT).as_posix()} (expected)",
            n=2,
        )
    )
    return [f"Drift detected in {path.relative_to(REPO_ROOT).as_posix()}:\n{''.join(diff[:40])}"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export glassbox.v1.1 JSON Schema & TypeScript.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify on-disk generated files match current Python contracts byte-for-byte.",
    )
    args = parser.parse_args(argv)

    schema = build_json_schema()
    schema_text = render_json_schema(schema)
    ts_text = render_typescript(schema)

    if args.check:
        errors = [
            *_check_file(SCHEMA_JSON_PATH, schema_text),
            *_check_file(TS_OUTPUT_PATH, ts_text),
        ]
        if errors:
            for err in errors:
                sys.stderr.write(err + "\n")
            return 1
        sys.stdout.write(
            f"OK: {SCHEMA_JSON_PATH.relative_to(REPO_ROOT).as_posix()} and "
            f"{TS_OUTPUT_PATH.relative_to(REPO_ROOT).as_posix()} are in sync ({SCHEMA_VERSION}).\n"
        )
        return 0

    SCHEMA_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    SCHEMA_JSON_PATH.write_text(schema_text, encoding="utf-8")
    TS_OUTPUT_PATH.write_text(ts_text, encoding="utf-8")
    sys.stdout.write(
        f"Wrote {SCHEMA_JSON_PATH.relative_to(REPO_ROOT).as_posix()} "
        f"({len(schema_text)} bytes) and {TS_OUTPUT_PATH.relative_to(REPO_ROOT).as_posix()} "
        f"({len(ts_text)} bytes).\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
