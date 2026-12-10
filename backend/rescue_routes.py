from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from backend.config import ROOT, settings
from backend.local_play import playtest_page
from backend import rescue_engine, rescue_service
from backend.rescue_rules import visible_context
from backend.rescue_schemas import CreateRescue, RescueConfigResponse, RescueGameResponse, RescueTurn, RescueTurnResponse
from backend.service import ApiError, digest


def install(app, access, errors):
    router = APIRouter(prefix="/api/v1/rescue", dependencies=[Depends(access)])

    @router.get("/config", response_model=RescueConfigResponse, responses=errors)
    async def config():
        current = settings()
        return {"mode": current.model_mode, "label": "本地规则演练 · 未接真实模型" if current.model_mode == "stub" else "华为云 MaaS · 本局调用以实际回执为准", "model": "deterministic-rescue-stub" if current.model_mode == "stub" else current.maas_model}

    @router.post("/games", response_model=RescueGameResponse, responses={201: {"model": RescueGameResponse}, **errors})
    async def create(body: CreateRescue, response: Response):
        result, created = await run_in_threadpool(rescue_service.create, body)
        response.status_code = 201 if created else 200
        return result

    @router.get("/games/{game_id}", response_model=RescueGameResponse, responses=errors)
    async def game(game_id: str, player_id: str = "player_demo_01"):
        try:
            game_id = str(UUID(game_id))
        except ValueError:
            raise ApiError(422, "INVALID_REQUEST", "局标识无效。") from None
        return await run_in_threadpool(rescue_service.get, game_id, player_id)

    @router.post("/turns", response_model=RescueTurnResponse, responses=errors)
    async def turn(body: RescueTurn, request: Request, response: Response):
        request.state.request_id = body.request_id
        config = settings()
        identity = {**body.model_dump(), "mode": config.model_mode, "model": config.maas_model if config.model_mode == "maas" else "stub"}
        # A request already committed in v1 keeps its original result after upgrade.
        request_hashes = (
            digest({**identity, "prompt_version": rescue_engine.PROMPT_VERSION, "rule_version": rescue_engine.RULE_VERSION}),
            digest({**identity, "prompt_version": "rescue_prompt_v1", "rule_version": "rescue_rule_v1"}),
        )
        snapshot, replay = await run_in_threadpool(rescue_service.snapshot, body, request_hashes)
        if replay:
            response.headers["Idempotency-Replayed"] = "true"
            return replay
        context = visible_context(snapshot, body.npc_id)
        decision = await rescue_engine.decide(body, context)
        result, replayed = await run_in_threadpool(rescue_service.commit, body, request_hashes, snapshot, decision)
        if replayed:
            response.headers["Idempotency-Replayed"] = "true"
        return result

    app.include_router(router)

    @app.get("/rescue", include_in_schema=False)
    def rescue_page(request: Request):
        return playtest_page(request, "rescue.html")

    @app.get("/rescue.js", include_in_schema=False)
    async def rescue_script():
        return FileResponse(ROOT / "frontend" / "rescue.js", media_type="text/javascript")

    @app.get("/rescue.css", include_in_schema=False)
    async def rescue_styles():
        return FileResponse(ROOT / "frontend" / "rescue.css", media_type="text/css")
