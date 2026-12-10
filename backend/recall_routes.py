"""Authenticated read-only gameplay dialogue backed by event memory."""

from fastapi import APIRouter, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool

from backend import recall_engine, recall_service
from backend.config import settings
from backend.recall_schemas import RecallRequest, RecallResponse
from backend.service import ApiError, digest


def install(app, access, experiment, errors):
    router = APIRouter(prefix="/api/v1/memory", dependencies=[Depends(access)])

    @router.post("/recall", response_model=RecallResponse, responses=errors)
    async def recall(body: RecallRequest, request: Request, response: Response, preview: bool = False,
                     exp: str = Depends(experiment)):
        request.state.request_id = body.request_id
        if preview and settings().app_profile != "benchmark":
            raise ApiError(403, "FORBIDDEN", "对照提问仅在本地评测模式下启用。", body.request_id)
        memory_enabled = exp in ("full", "no_cache")
        request_hash = digest({
            **body.model_dump(), "memory_enabled": memory_enabled,
            "preview": preview, "model": recall_engine.model(),
        })
        snapshot, replay = await run_in_threadpool(recall_service.read_snapshot, body, request_hash, memory_enabled)
        if replay is not None:
            response.headers["Idempotency-Replayed"] = "true"
            return replay
        answer, provider = await recall_engine.answer(body.request_id, snapshot.context, snapshot.memories)
        result, replayed = await run_in_threadpool(
            recall_service.commit, body, request_hash, snapshot, memory_enabled, preview, answer, provider,
        )
        if replayed:
            response.headers["Idempotency-Replayed"] = "true"
        return result

    app.include_router(router)
