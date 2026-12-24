"""Loopback FastAPI live streaming and HITL resume server for glassbox-flow (M3)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Final, Literal

import httpx
from ag_ui.encoder import EventEncoder
from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from src.contracts.schemas import SCHEMA_VERSION, GlassboxRuntimeConfig
from src.sdk.scrubber import PhiSecretScrubber
from src.server.sse_hub import (
    HitlConflictError,
    HitlValidationError,
    LiveRunFactory,
    LiveRunHub,
    RunNotFoundError,
    resolve_confined_record_path,
    validate_attach_url,
)
from src.server.static_app import resolve_dist_dir

__all__ = ["create_live_app"]

_NO_STORE_HEADERS: Final[dict[str, str]] = {"Cache-Control": "no-store"}
_SSE_HEADERS: Final[dict[str, str]] = {
    "Cache-Control": "no-store",
    "X-Accel-Buffering": "no",
}


class StartRunRequest(BaseModel):
    """Request body for POST /api/glassbox/runs."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["runner", "attach"] = "runner"
    upstream_url: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    case_id: str | None = None
    record_path: str | None = None
    run_id: str | None = None
    thread_id: str | None = None
    repo_id: str | None = None


class ResumeHitlRequest(BaseModel):
    """Request body for POST /api/glassbox/runs/{run_id}/resume."""

    model_config = ConfigDict(extra="forbid")

    action: str
    operator_note: str | None = None
    rationale: str | None = None
    resolved_by: str = "clinician_operator"
    artifact_id: str | None = None


def _scrub_detail(message: str, scrubber: PhiSecretScrubber) -> str:
    scrubbed = scrubber.scrub_and_validate({"detail": message}, strict=False)
    return str(scrubbed["detail"])


def _parse_last_event_id(
    header_value: str | None,
    query_value: str | None,
) -> int | None:
    raw = header_value if header_value is not None and header_value.strip() != "" else query_value
    if raw is None or raw.strip() == "":
        return None
    stripped = raw.strip()
    if not stripped.isdigit():
        raise HTTPException(
            status_code=400,
            detail="Invalid Last-Event-ID; expected a non-negative integer.",
        )
    return int(stripped)


def create_live_app(
    hub: LiveRunHub,
    *,
    dist_dir: Path,
    config: GlassboxRuntimeConfig,
    run_factory: LiveRunFactory | None = None,
    available_cases: Sequence[str] = (),
    allow_record_path: bool = False,
    record_dir: Path | None = None,
    default_record_path: Path | None = None,
    auto_attach_url: str | None = None,
    auto_attach_record_path: Path | None = None,
    auto_start_params: Mapping[str, Any] | None = None,
    attach_http_client: httpx.AsyncClient | None = None,
) -> FastAPI:
    """Create the loopback FastAPI live streaming + HITL workbench application."""
    resolved_dist = resolve_dist_dir(dist_dir)
    scrubber = PhiSecretScrubber()
    cases_list = list(available_cases)
    sse_media_type = EventEncoder().get_content_type()

    if auto_attach_url is not None:
        validate_attach_url(
            auto_attach_url,
            bound_host=config.host,
            bound_port=config.port,
        )

    @asynccontextmanager
    async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if auto_attach_url is not None:
            hub.start_attach_run(
                auto_attach_url,
                bound_host=config.host,
                bound_port=config.port,
                record_path=auto_attach_record_path,
                http_client=attach_http_client,
            )
        elif auto_start_params is not None and run_factory is not None:
            hub.start_runner_run(
                run_factory,
                record_path=default_record_path,
                params=auto_start_params,
            )
        try:
            yield
        finally:
            await hub.shutdown()

    app = FastAPI(
        title="glassbox-flow live",
        version=SCHEMA_VERSION,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=_lifespan,
    )

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "schema_version": SCHEMA_VERSION,
            "mode": "live",
            "active_runs": hub.active_run_count,
        }

    @app.get("/manifest.json")
    def reject_root_manifest() -> None:
        raise HTTPException(status_code=404, detail="Not found.")

    @app.get("/traces/manifest.json")
    def traces_manifest() -> JSONResponse:
        iso_utc = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        payload: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "generated_at": iso_utc,
            "mode": "live",
            "default_trace_id": "",
            "telemetry_base_uris": {
                "mlflow_uri": config.mlflow_uri,
                "phoenix_uri": config.phoenix_uri,
            },
            "traces": [],
            "live": {
                "api_base": "/api/glassbox",
                "active_run_id": hub.active_run_id,
                "can_start_run": run_factory is not None,
                "available_cases": cases_list,
            },
        }
        scrubbed = scrubber.scrub_and_validate(payload, strict=True)
        return JSONResponse(content=scrubbed, headers=_NO_STORE_HEADERS)

    @app.post("/api/glassbox/runs", status_code=201)
    async def start_run(
        body: Annotated[StartRunRequest | None, Body()] = None,
    ) -> JSONResponse:
        req = body if body is not None else StartRunRequest()

        effective_record_path: Path | None
        if req.record_path is not None:
            if not allow_record_path or record_dir is None:
                raise HTTPException(
                    status_code=400,
                    detail="Client-supplied record_path is disabled.",
                )
            try:
                effective_record_path = resolve_confined_record_path(
                    req.record_path,
                    record_dir=record_dir,
                )
            except ValueError as exc:
                raise HTTPException(
                    status_code=422,
                    detail=_scrub_detail(str(exc), scrubber),
                ) from None
        else:
            effective_record_path = default_record_path

        if req.mode == "attach":
            if req.upstream_url is None or not req.upstream_url.strip():
                raise HTTPException(
                    status_code=422,
                    detail="upstream_url is required when mode='attach'.",
                )
            try:
                record = hub.start_attach_run(
                    req.upstream_url,
                    bound_host=config.host,
                    bound_port=config.port,
                    record_path=effective_record_path,
                    run_id=req.run_id,
                    http_client=attach_http_client,
                )
            except ValueError as exc:
                msg = str(exc)
                status_code = 409 if "Duplicate live run_id" in msg else 422
                raise HTTPException(
                    status_code=status_code,
                    detail=_scrub_detail(msg, scrubber),
                ) from None
            return JSONResponse(
                status_code=201,
                content=record.to_created_dict(),
                headers=_NO_STORE_HEADERS,
            )

        if req.upstream_url is not None:
            raise HTTPException(
                status_code=422,
                detail="upstream_url is only permitted when mode='attach'.",
            )

        if run_factory is None:
            raise HTTPException(
                status_code=400,
                detail="Starting runner runs is disabled on this live server.",
            )

        merged_params = dict(req.params)
        if req.case_id is not None:
            if cases_list and req.case_id not in cases_list:
                raise HTTPException(
                    status_code=422,
                    detail=_scrub_detail(f"Unknown case_id {req.case_id!r}.", scrubber),
                )
            merged_params.setdefault("case_id", req.case_id)

        try:
            record = hub.start_runner_run(
                run_factory,
                record_path=effective_record_path,
                params=merged_params,
                run_id=req.run_id,
                thread_id=req.thread_id,
                repo_id=req.repo_id if req.repo_id is not None else "glassbox-live",
            )
        except ValueError as exc:
            msg = str(exc)
            status_code = 409 if "Duplicate live run_id" in msg else 422
            raise HTTPException(
                status_code=status_code,
                detail=_scrub_detail(msg, scrubber),
            ) from None

        return JSONResponse(
            status_code=201,
            content=record.to_created_dict(),
            headers=_NO_STORE_HEADERS,
        )

    @app.get("/api/glassbox/runs/{run_id}")
    def get_run_status(run_id: str) -> JSONResponse:
        try:
            record = hub.get_run(run_id)
        except RunNotFoundError:
            raise HTTPException(status_code=404, detail="Live run not found.") from None
        return JSONResponse(content=record.to_status_dict(), headers=_NO_STORE_HEADERS)

    @app.get("/api/glassbox/runs/{run_id}/events")
    async def stream_run_events(
        run_id: str,
        request: Request,
        last_event_id: Annotated[str | None, Query()] = None,
    ) -> StreamingResponse:
        try:
            hub.get_run(run_id)
        except RunNotFoundError:
            raise HTTPException(status_code=404, detail="Live run not found.") from None

        parsed_last_id = _parse_last_event_id(
            request.headers.get("last-event-id"),
            last_event_id,
        )
        return StreamingResponse(
            hub.subscribe(run_id, last_event_id=parsed_last_id),
            media_type=sse_media_type,
            headers=_SSE_HEADERS,
        )

    @app.post("/api/glassbox/runs/{run_id}/resume")
    async def resume_hitl(
        run_id: str,
        body: ResumeHitlRequest,
    ) -> JSONResponse:
        effective_note = body.operator_note if body.operator_note is not None else body.rationale
        try:
            resolved_artifact_id, resolution, redacted = await hub.submit_hitl_resolution(
                run_id,
                action=body.action,
                operator_note=effective_note,
                resolved_by=body.resolved_by,
                artifact_id=body.artifact_id,
            )
        except RunNotFoundError:
            raise HTTPException(status_code=404, detail="Live run not found.") from None
        except HitlConflictError as exc:
            raise HTTPException(
                status_code=409,
                detail=_scrub_detail(str(exc), scrubber),
            ) from None
        except HitlValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail=_scrub_detail(str(exc), scrubber),
            ) from None

        current_status = hub.get_run(run_id).status.value
        return JSONResponse(
            status_code=200,
            content={
                "run_id": run_id,
                "status": current_status,
                "artifact_id": resolved_artifact_id,
                "redacted": redacted,
                "resolution": resolution.model_dump(mode="json"),
            },
            headers=_NO_STORE_HEADERS,
        )

    app.mount("/", StaticFiles(directory=resolved_dist, html=True), name="static")
    return app
