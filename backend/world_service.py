"""Per-game persistence and revision-checked idempotent workshop commits."""
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.db_rds import Session, utcnow
from backend.service import ApiError
from backend.world_models import WorldGame, WorldReceipt
from backend.world_rules import initial_state, resolve
from backend.world_schemas import WorldActionResponse, WorldGameResponse, WorldHistory

HISTORY_LIMIT = 20


def require_game(session, game_id, player_id, mode, request_id=None, lock=False):
    query = select(WorldGame).where(WorldGame.game_id == game_id)
    game = session.scalar(query.with_for_update() if lock else query)
    if game is None:
        raise ApiError(404, "GAME_NOT_FOUND", "没有找到这份开放工坊存档。", request_id)
    if game.player_id != player_id:
        raise ApiError(403, "FORBIDDEN", "玩家与这份存档不匹配。", request_id)
    if game.mode != mode:
        raise ApiError(409, "GAME_MODE_MISMATCH", "这份存档使用另一个运行模式，请另开一局。", request_id)
    return game


def describe(game, history):
    return {
        "game_id": game.game_id, "player_id": game.player_id, "mode": game.mode,
        "revision": game.revision, "game_status": game.game_status,
        "state": game.state_json, "history": history,
    }


def history_for(session, game_id):
    newest = session.scalars(
        select(WorldReceipt.history_json)
        .where(WorldReceipt.game_id == game_id)
        .order_by(WorldReceipt.revision.desc())
        .limit(HISTORY_LIMIT)
    ).all()
    return list(reversed(newest))


def game_response(game, history):
    return WorldGameResponse.model_validate(describe(game, history)).model_dump(mode="json", by_alias=True)


def create(request, mode):
    try:
        with Session.begin() as session:
            game = session.get(WorldGame, request.game_id)
            if game is not None:
                return existing_create(session, game, request.player_id, mode)
            game = WorldGame(game_id=request.game_id, player_id=request.player_id, mode=mode, revision=0, game_status="ACTIVE", state_json=initial_state())
            session.add(game)
            return game_response(game, []), True
    except IntegrityError:
        with Session.begin() as session:
            game = session.get(WorldGame, request.game_id)
            if game is not None:
                return existing_create(session, game, request.player_id, mode)
        raise


def existing_create(session, game, player_id, mode):
    if (game.player_id, game.mode) != (player_id, mode):
        raise ApiError(409, "IDEMPOTENCY_CONFLICT", "该局标识已用于不同的创建参数。")
    return game_response(game, history_for(session, game.game_id)), False


def get(game_id, player_id, mode):
    with Session.begin() as session:
        game = require_game(session, game_id, player_id, mode)
        return game_response(game, history_for(session, game_id))


def replay(session, request, request_hash):
    receipt = session.scalar(
        select(WorldReceipt).where(WorldReceipt.game_id == request.game_id, WorldReceipt.request_id == request.request_id)
    )
    if receipt is None:
        return None
    if receipt.request_hash != request_hash:
        raise ApiError(409, "IDEMPOTENCY_CONFLICT", "同一请求标识不能用于不同内容或配置。", request.request_id)
    return receipt.response_json


def require_active(game, request):
    if game.revision != request.expected_revision:
        raise ApiError(409, "STATE_CONFLICT", "存档已经更新，请刷新后再操作。", request.request_id)
    if game.game_status != "ACTIVE":
        raise ApiError(409, "GAME_FINISHED", "这局已完成。可在新一局继续试验。", request.request_id)


def snapshot(request, mode, request_hash):
    with Session.begin() as session:
        game = require_game(session, request.game_id, request.player_id, mode, request.request_id)
        if (previous := replay(session, request, request_hash)) is not None:
            return None, previous
        require_active(game, request)
        return game_response(game, []), None


def commit(request, mode, request_hash, decision):
    with Session.begin() as session:
        game = require_game(session, request.game_id, request.player_id, mode, request.request_id, lock=True)
        if (previous := replay(session, request, request_hash)) is not None:
            return previous, True
        require_active(game, request)
        state, status, result = resolve(game.state_json, request, decision.candidate if decision else None)
        game.state_json, game.game_status = state, status
        game.revision, game.updated_at = game.revision + 1, utcnow()
        provider = decision.provider if decision else None
        entry = WorldHistory(
            request_id=request.request_id, revision=game.revision, action=request.action,
            player_input=getattr(request, "player_input", None), npc_id=getattr(request, "npc_id", None),
            result=result, provider=provider,
        ).model_dump(mode="json")
        history = [*history_for(session, game.game_id), entry][-HISTORY_LIMIT:]
        response = WorldActionResponse.model_validate({
            **describe(game, history), "request_id": request.request_id, "result": result, "provider": provider,
        }).model_dump(mode="json", by_alias=True)
        session.add(WorldReceipt(
            game_id=game.game_id, request_id=request.request_id, request_hash=request_hash,
            revision=game.revision, history_json=entry, response_json=response,
        ))
    return response, False
