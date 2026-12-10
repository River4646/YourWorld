"""HTTP entry points for the open workshop map."""
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse

from backend import world_engine, world_service
from backend.config import ROOT, settings
from backend.service import ApiError, digest
from backend.world_schemas import Player, WorldAction, WorldActionResponse, WorldConfig, WorldGameKey, WorldGameResponse


LOCAL_PLAY_HEADER = "x-yourworld-local-play"


def direct_local_play(request):
    port = getattr(request.app.state, "world_local_play_port", None)
    if port is None or (settings().app_mode, settings().app_profile) != ("local", "demo"):
        return False
    host = f"127.0.0.1:{port}"
    if (
        request.client is None or request.client.host != "127.0.0.1"
        or request.scope.get("server") != ("127.0.0.1", port)
        or request.scope.get("scheme") != "http"
        or request.headers.getlist("host") != [host]
        or any(name in ("forwarded", "x-real-ip") or name.startswith("x-forwarded-") for name in request.headers)
    ):
        return False
    origins = request.headers.getlist("origin")
    return origins == [f"http://{host}"] or (not origins and request.method == "GET")


def install(app, access, errors):
    async def world_access(request: Request, x_demo_token: str | None = Header(default=None)):
        local_header = request.headers.getlist(LOCAL_PLAY_HEADER)
        if local_header and getattr(request.app.state, "world_local_play_port", None) is not None:
            if local_header == ["1"] and direct_local_play(request):
                return
            raise ApiError(401, "UNAUTHORIZED", "此请求未通过本机试玩验证。")
        await access(x_demo_token)

    router = APIRouter(prefix="/api/v1/world", dependencies=[Depends(world_access)])

    @router.get("/config", response_model=WorldConfig, responses=errors)
    async def config():
        mode = world_engine.mode()
        label = "华为云 MaaS · 实际调用以回执为准" if mode == "maas" else "本地规则演练 · 未调用模型"
        return WorldConfig(mode=mode, label=label, model=world_engine.model())

    @router.post("/games", response_model=WorldGameResponse, responses={201: {"model": WorldGameResponse}, **errors})
    async def create(body: WorldGameKey, response: Response):
        result, created = await run_in_threadpool(world_service.create, body, world_engine.mode())
        response.status_code = 201 if created else 200
        return result

    @router.get("/games/{game_id}", response_model=WorldGameResponse, responses=errors)
    async def game(game_id: str, player_id: Player = "player_demo_01"):
        try:
            game_id = str(UUID(game_id))
        except ValueError:
            raise ApiError(422, "INVALID_REQUEST", "局标识无效。") from None
        return await run_in_threadpool(world_service.get, game_id, player_id, world_engine.mode())

    @router.post("/actions", response_model=WorldActionResponse, responses=errors)
    async def action(body: WorldAction, request: Request, response: Response):
        request.state.request_id = body.request_id
        mode = world_engine.mode()
        request_hash = digest({
            **body.model_dump(), "mode": mode, "model": world_engine.model(),
            "prompt_version": world_engine.PROMPT_VERSION, "rule_version": world_engine.RULE_VERSION,
        })
        snapshot, previous = await run_in_threadpool(world_service.snapshot, body, mode, request_hash)
        if previous is not None:
            response.headers["Idempotency-Replayed"] = "true"
            return previous
        decision = await world_engine.decide(body, snapshot) if body.action in ("craft", "talk") else None
        result, replay = await run_in_threadpool(world_service.commit, body, mode, request_hash, decision)
        if replay:
            response.headers["Idempotency-Replayed"] = "true"
        return result

    app.include_router(router)

    @app.get("/world", include_in_schema=False)
    def world_page(request: Request):
        path = ROOT / "frontend" / "world.html"
        headers = {"Cache-Control": "no-store"}
        if direct_local_play(request):
            html = path.read_text(encoding="utf-8")
            return HTMLResponse(html.replace("<body>", '<body data-local-play="true">', 1), headers=headers)
        return FileResponse(path, headers=headers)

    @app.get("/world.js", include_in_schema=False)
    async def world_script():
        return FileResponse(ROOT / "frontend" / "world.js", media_type="text/javascript")

    @app.get("/world.css", include_in_schema=False)
    async def world_styles():
        return FileResponse(ROOT / "frontend" / "world.css", media_type="text/css")
