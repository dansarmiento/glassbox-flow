"""Shared fail-closed trace bundle preparation, manifest builder, and FastAPI replay app (M2)."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from src.contracts.schemas import (
    SCHEMA_VERSION,
    GlassboxEventName,
    GlassboxRuntimeConfig,
    TraceBundleReceipt,
)
from src.sdk.scrubber import PhiSecretScrubber
from src.sdk.validator import TraceValidationReport, TraceValidator

__all__ = [
    "PreparedTrace",
    "build_manifest_payload",
    "create_replay_app",
    "prepare_validated_traces",
    "resolve_dist_dir",
    "sanitize_trace_slug",
]

_NON_SLUG_RE: Final[re.Pattern[str]] = re.compile(r"[^a-z0-9_-]+")
_MULTI_HYPHEN_RE: Final[re.Pattern[str]] = re.compile(r"-{2,}")
_TITLE_SPLIT_RE: Final[re.Pattern[str]] = re.compile(r"[-_]+")
_NO_STORE_HEADERS: Final[dict[str, str]] = {"Cache-Control": "no-store"}
_DEFAULT_ZERO_PHI_BADGE: Final[str] = "100% SYNTHETIC — ZERO PHI"


@dataclass(frozen=True, slots=True)
class PreparedTrace:
    """Validated trace bundle metadata prepared for local replay or static export."""

    trace_id: str
    filename: str
    source_path: Path
    title: str
    repo_id: str
    topology_id: str
    pipeline_mode: str
    zero_phi_badge: str
    lineage_keys: dict[str, str]
    receipt: TraceBundleReceipt


def sanitize_trace_slug(path: Path, seen_slugs: set[str]) -> str:
    """Derive a collision-free URL-safe trace slug from a file path."""
    lowered = path.name.lower()
    if lowered.endswith(".gbx.ndjson"):
        stem = lowered[: -len(".gbx.ndjson")]
    elif lowered.endswith(".ndjson"):
        stem = lowered[: -len(".ndjson")]
    else:
        stem = lowered

    cleaned = _NON_SLUG_RE.sub("-", stem)
    cleaned = _MULTI_HYPHEN_RE.sub("-", cleaned).strip("-")
    base = cleaned if cleaned else "trace"

    if base not in seen_slugs:
        seen_slugs.add(base)
        return base

    suffix = 2
    while f"{base}-{suffix}" in seen_slugs:
        suffix += 1
    candidate = f"{base}-{suffix}"
    seen_slugs.add(candidate)
    return candidate


def _humanize_slug(slug: str) -> str:
    parts = [part.capitalize() for part in _TITLE_SPLIT_RE.split(slug) if part]
    return " ".join(parts) if parts else "Trace"


def _extract_trace_metadata(path: Path, *, slug: str) -> tuple[str, str, str, str, dict[str, str]]:
    """Extract sanitized trace-level display metadata from a validated NDJSON file."""
    repo_id: str | None = None
    topology_id: str | None = None
    pipeline_mode: str | None = None
    zero_phi_badge: str | None = None
    lineage_keys: dict[str, str] = {}

    raw_text = path.read_text(encoding="utf-8")
    for line in raw_text.splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        if not isinstance(event, dict):
            continue

        metadata = event.get("metadata")
        if isinstance(metadata, dict):
            glassbox_md = metadata.get("glassbox")
            if isinstance(glassbox_md, dict):
                if repo_id is None:
                    raw_repo = glassbox_md.get("repo_id")
                    if isinstance(raw_repo, str) and raw_repo:
                        repo_id = raw_repo
                raw_lineage = glassbox_md.get("lineage_keys")
                if isinstance(raw_lineage, dict):
                    for key, val in raw_lineage.items():
                        if (
                            isinstance(key, str)
                            and isinstance(val, str)
                            and key not in lineage_keys
                        ):
                            lineage_keys[key] = val

        if event.get("type") != "CUSTOM":
            continue
        event_name = event.get("name")
        value = event.get("value")
        if not isinstance(value, dict):
            continue

        if event_name == GlassboxEventName.TOPOLOGY_DECLARED.value:
            topology = value.get("topology")
            if isinstance(topology, dict):
                raw_topo_id = topology.get("topology_id")
                raw_mode = topology.get("pipeline_mode")
                if topology_id is None and isinstance(raw_topo_id, str) and raw_topo_id:
                    topology_id = raw_topo_id
                if pipeline_mode is None and isinstance(raw_mode, str) and raw_mode:
                    pipeline_mode = raw_mode
        elif event_name == GlassboxEventName.ORIGIN_MANIFEST.value:
            manifest = value.get("manifest")
            if isinstance(manifest, dict):
                attestation = manifest.get("zero_phi_attestation")
                if isinstance(attestation, dict):
                    raw_badge = attestation.get("badge_label")
                    if zero_phi_badge is None and isinstance(raw_badge, str) and raw_badge:
                        zero_phi_badge = raw_badge

    return (
        repo_id or "unknown-repo",
        topology_id or f"topo-{slug}",
        pipeline_mode or "hybrid",
        zero_phi_badge or _DEFAULT_ZERO_PHI_BADGE,
        lineage_keys,
    )


def prepare_validated_traces(
    paths: Sequence[Path],
    *,
    config: GlassboxRuntimeConfig,
) -> tuple[list[PreparedTrace], list[TraceValidationReport]]:
    """Validate all traces fail-closed and build PreparedTrace records if all pass."""
    validator = TraceValidator(max_bundle_bytes=config.max_bundle_bytes)
    reports = [validator.validate_report(path) for path in paths]

    if not reports or any(not report.passed or report.receipt is None for report in reports):
        return [], reports

    prepared: list[PreparedTrace] = []
    seen_slugs: set[str] = set()
    for path, report in zip(paths, reports, strict=True):
        receipt = report.receipt
        if receipt is None:
            return [], reports
        slug = sanitize_trace_slug(path, seen_slugs)
        repo_id, topology_id, pipeline_mode, zero_phi_badge, lineage_keys = _extract_trace_metadata(
            path,
            slug=slug,
        )
        prepared.append(
            PreparedTrace(
                trace_id=slug,
                filename=f"{slug}.gbx.ndjson",
                source_path=path.resolve(),
                title=_humanize_slug(slug),
                repo_id=repo_id,
                topology_id=topology_id,
                pipeline_mode=pipeline_mode,
                zero_phi_badge=zero_phi_badge,
                lineage_keys=lineage_keys,
                receipt=receipt,
            )
        )

    return prepared, reports


def build_manifest_payload(
    prepared: Sequence[PreparedTrace],
    *,
    mode: Literal["replay", "export"],
    config: GlassboxRuntimeConfig,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Build the canonical ./traces/manifest.json payload with zero host paths or secrets."""
    if not prepared:
        raise ValueError("At least one validated trace is required to build a manifest.")

    timestamp = datetime.now(UTC) if generated_at is None else generated_at
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("generated_at must be a timezone-aware UTC datetime.")
    iso_utc = timestamp.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    traces_payload: list[dict[str, Any]] = [
        {
            "id": item.trace_id,
            "file": item.filename,
            "title": item.title,
            "repo_id": item.repo_id,
            "topology_id": item.topology_id,
            "pipeline_mode": item.pipeline_mode,
            "event_count": item.receipt.event_count,
            "byte_size": item.receipt.byte_size,
            "sha256": item.receipt.sha256,
            "is_synthetic_verified": item.receipt.is_synthetic_verified,
            "zero_phi_badge": item.zero_phi_badge,
            "artifact_types_present": [art.value for art in item.receipt.artifact_types_present],
            "lineage_keys": dict(item.lineage_keys),
        }
        for item in prepared
    ]

    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": iso_utc,
        "mode": mode,
        "default_trace_id": prepared[0].trace_id,
        "telemetry_base_uris": {
            "mlflow_uri": config.mlflow_uri,
            "phoenix_uri": config.phoenix_uri,
        },
        "traces": traces_payload,
    }
    return PhiSecretScrubber().scrub_and_validate(payload, strict=True)


def resolve_dist_dir(dist_dir: Path | None = None) -> Path:
    """Resolve and verify the built frontend dist directory containing index.html."""
    scrubber = PhiSecretScrubber()
    if dist_dir is None:
        target = Path(__file__).resolve().parents[2] / "frontend" / "dist"
        display_target = "frontend/dist"
    else:
        target = dist_dir
        scrubbed = scrubber.scrub_and_validate({"arg": str(dist_dir)}, strict=False)
        display_target = str(scrubbed["arg"])

    if not target.is_dir() or not (target / "index.html").is_file():
        raise FileNotFoundError(
            f"Frontend dist directory is missing or incomplete ({display_target}). "
            "Run 'cd frontend && npm run build' or pass --dist-dir."
        )
    return target.resolve()


def create_replay_app(
    prepared: Sequence[PreparedTrace],
    *,
    dist_dir: Path,
    config: GlassboxRuntimeConfig,
) -> FastAPI:
    """Create the loopback FastAPI application serving traces, manifest, and built UI."""
    if not prepared:
        raise ValueError("At least one validated trace is required to start replay.")

    resolved_dist = resolve_dist_dir(dist_dir)
    manifest_payload = build_manifest_payload(prepared, mode="replay", config=config)
    trace_allowlist: dict[str, Path] = {
        item.filename: item.source_path.resolve() for item in prepared
    }

    app = FastAPI(
        title="glassbox-flow replay",
        version=SCHEMA_VERSION,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "schema_version": SCHEMA_VERSION,
            "mode": "replay",
            "trace_count": len(prepared),
        }

    @app.get("/manifest.json")
    def reject_root_manifest() -> None:
        raise HTTPException(status_code=404, detail="Not found.")

    @app.get("/traces/manifest.json")
    def traces_manifest() -> JSONResponse:
        return JSONResponse(content=manifest_payload, headers=_NO_STORE_HEADERS)

    @app.get("/traces/{trace_file:path}")
    def serve_trace(trace_file: str) -> FileResponse:
        target = trace_allowlist.get(trace_file)
        if target is None or not target.is_file():
            raise HTTPException(status_code=404, detail="Trace not found.")
        return FileResponse(
            path=target,
            media_type="application/x-ndjson",
            headers=_NO_STORE_HEADERS,
        )

    app.mount("/", StaticFiles(directory=resolved_dist, html=True), name="static")
    return app
