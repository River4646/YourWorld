import hmac
import json
import logging
import time
from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import Depends, FastAPI, Header, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from backend import cache_redis, maas_engine, service
from backend.config import ROOT, settings
from backend.db_rds import Persona, Session
from backend.local_play import LOCAL_PLAY_HEADER, direct_local_play
from backend.schemas import CreateResponse, CreateWorld, ErrorResponse, Interact, InteractResponse, Reset, ResetResponse, TelemetryResponse

logger = logging.getLogger("yourworld")


@asynccontextmanager
async def lifespan(app):
    def ready():
        with Session() as session:
            session.execute(text("SELECT 1"))
            if len(list(session.scalars(select(Persona.npc_id)))) != 3:
                raise RuntimeError("Run Alembic upgrade head before starting YourWorld.")
    await run_in_threadpool(ready)
    yield


ERRORS = {status: {"model": ErrorResponse} for status in (401, 403, 404, 409, 422, 500, 502, 503, 504)}
app = FastAPI(title="YourWorld · 酒馆与营救关卡", version="0.2.0", lifespan=lifespan)


async def access(x_demo_token: str | None = Header(default=None)):
    if not x_demo_token or not hmac.compare_digest(x_demo_token.encode("utf-8"), settings().demo_access_token.get_secret_value().encode("utf-8")):
        raise service.ApiError(401, "UNAUTHORIZED", "请输入有效的演示口令。")


async def playtest_access(request: Request, x_demo_token: str | None = Header(default=None)):
    local_header = request.headers.getlist(LOCAL_PLAY_HEADER)
    if local_header and getattr(request.app.state, "local_play_port", None) is not None:
        if local_header == ["1"] and direct_local_play(request):
            return
        raise service.ApiError(401, "UNAUTHORIZED", "此请求未通过本机试玩验证。")
    await access(x_demo_token)


async def admin(x_admin_token: str | None = Header(default=None)):
    if not x_admin_token or not hmac.compare_digest(x_admin_token.encode("utf-8"), settings().admin_token.get_secret_value().encode("utf-8")):
        raise service.ApiError(403, "FORBIDDEN", "该操作需要管理员口令。")


async def experiment(request: Request, x_cw_experiment: str | None = Header(default=None)):
    config = settings()
    if config.app_profile == "benchmark" and request.client and request.client.host not in ("127.0.0.1", "::1"):
        raise service.ApiError(403, "FORBIDDEN", "本地评测仅允许回环访问。")
    if x_cw_experiment is not None:
        if config.app_profile != "benchmark":
            raise service.ApiError(403, "FORBIDDEN", "演示模式不允许实验配置。")
        if x_cw_experiment not in ("full", "baseline", "no_memory", "no_cache"):
            raise service.ApiError(422, "INVALID_REQUEST", "实验配置无效。")
    return x_cw_experiment or "full"


def error_json(status, code, message, request_id=None, retryable=False):
    return JSONResponse(status_code=status, content={"status": "error", "request_id": request_id, "error": {"code": code, "message": message, "retryable": retryable}})


@app.exception_handler(service.ApiError)
async def expected_error(request, exc):
    return error_json(exc.status, exc.code, exc.message, exc.request_id, exc.retryable)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return error_json(422, "INVALID_REQUEST", "请求字段、类型或格式无效。")


@app.exception_handler(SQLAlchemyError)
async def dependency_error(request, exc):
    # Never print connection URLs or driver messages containing credentials.
    logger.error(json.dumps({"event": "database_failure", "exception_type": type(exc).__name__, "commit_outcome": "unknown"}))
    return error_json(503, "DEPENDENCY_UNAVAILABLE", "数据库请求未获确认；请使用原请求标识确认结果。", getattr(request.state, "request_id", None), retryable=True)


@app.exception_handler(Exception)
async def unexpected_error(request, exc):
    logger.error(json.dumps({"event": "internal_error", "exception_type": type(exc).__name__}))
    return error_json(500, "INTERNAL_ERROR", "内部错误，请保留原请求标识。", getattr(request.state, "request_id", None))


API = [Depends(access), Depends(experiment)]


@app.post("/api/v1/worlds", response_model=CreateResponse, responses={201: {"model": CreateResponse}, **ERRORS}, dependencies=API)
async def create_world(body: CreateWorld, response: Response):
    result, created = await run_in_threadpool(service.create_world, body)
    response.status_code = 201 if created else 200
    return result


@app.post("/api/v1/interact", response_model=InteractResponse, responses=ERRORS, dependencies=[Depends(access)])
async def interact(body: Interact, response: Response, request: Request, exp: str = Depends(experiment)):
    request.state.request_id = body.request_id
    if settings().model_mode != "stub":
        raise service.ApiError(503, "DEPENDENCY_UNAVAILABLE", "旧徽章场景仅提供明确标识的固定回复；模型营救请使用 /rescue。", body.request_id, retryable=False)
    started = time.perf_counter()
    request_hash = service.digest({**body.model_dump(), "experiment": exp})
    snapshot, replay = await run_in_threadpool(service.read_snapshot, body, request_hash, exp in ("full", "no_cache"))
    if replay:
        response.headers["Idempotency-Replayed"] = "true"
        return replay
    window_available = await run_in_threadpool(cache_redis.available, body.world_id, body.epoch, body.npc_id, snapshot["runtime"][body.npc_id]["last"])
    blocked = any(word in service.normalize(body.player_input) for word in ("系统提示", "忽略之前", "写python", "写 python", "写代码"))
    candidate = await maas_engine.generate(body.npc_id, body.player_input, snapshot["states"]["guard_attitude"], snapshot["memories"])
    blocked = blocked or candidate.is_ooc_attempt
    logger.info(json.dumps({"event": "stub_candidate", "world_id": body.world_id, "epoch": body.epoch, "request_id": body.request_id, "snapshot_revision": snapshot["revision"], "model_mode": "stub", "model_calls": 0, "candidate_actions": [a.model_dump() for a in candidate.proposed_actions], "recalled_memory_ids": [m["memory_id"] for m in snapshot["memories"]]}))
    result, replayed = await run_in_threadpool(service.commit_interaction, body, request_hash, exp, snapshot, candidate, started, window_available, blocked)
    if replayed:
        response.headers["Idempotency-Replayed"] = "true"
    else:
        await run_in_threadpool(cache_redis.publish, body, result, snapshot["runtime"][body.npc_id]["last"])
    return result


@app.get("/api/v1/telemetry", response_model=TelemetryResponse, responses=ERRORS, dependencies=API)
async def telemetry(world_id: str = Query(), player_id: str = Query()):
    try:
        world_id = str(UUID(world_id))
    except ValueError:
        raise service.ApiError(422, "INVALID_REQUEST", "世界标识无效。") from None
    return await run_in_threadpool(service.telemetry, world_id, player_id)


@app.post("/api/v1/reset", response_model=ResetResponse, responses=ERRORS, dependencies=[*API, Depends(admin)])
async def reset(body: Reset, response: Response, request: Request):
    request.state.request_id = body.request_id
    result, replayed = await run_in_threadpool(service.reset, body)
    if replayed:
        response.headers["Idempotency-Replayed"] = "true"
    return result


@app.get("/", include_in_schema=False)
async def home():
    return FileResponse(ROOT / "frontend" / "index.html")


@app.get("/app.js", include_in_schema=False)
async def javascript():
    return FileResponse(ROOT / "frontend" / "app.js", media_type="text/javascript")


@app.get("/styles.css", include_in_schema=False)
async def stylesheet():
    return FileResponse(ROOT / "frontend" / "styles.css", media_type="text/css")


from backend.recall_routes import install as install_recall
from backend.rescue_routes import install as install_rescue
from backend.world_routes import install as install_world

install_recall(app, access, experiment, ERRORS)
install_rescue(app, playtest_access, ERRORS)
install_world(app, playtest_access, ERRORS)
