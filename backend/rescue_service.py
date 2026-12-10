"""MySQL is the sole authority for rescue turns, positions, and receipts."""
from copy import deepcopy
import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.db_rds import Session, utcnow
from backend.event_memory import ConfirmedEvent, MemoryScope, archive_confirmed
from backend.rescue_engine import Decision, trace
from backend.rescue_models import RescueGame, RescueReceipt
from backend.rescue_rules import initial_state, resolve, validate_candidate
from backend.rescue_schemas import RescueGameResponse, RescueTurnResponse
from backend.service import ApiError

logger = logging.getLogger("yourworld")


def require_game(session, game_id, player_id, request_id=None, lock=False):
    query = select(RescueGame).where(RescueGame.game_id == game_id)
    game = session.scalar(query.with_for_update() if lock else query)
    if game is None:
        raise ApiError(404, "GAME_NOT_FOUND", "没有找到这局营救，请开新一局。", request_id)
    if player_id != game.player_id:
        raise ApiError(403, "FORBIDDEN", "玩家与本局不匹配。", request_id)
    return game


def describe(game, history):
    return {"status": "success", "game_id": game.game_id, "player_id": game.player_id, "revision": game.revision, "turns_used": game.turns_used, "turns_remaining": 3 - game.turns_used, "game_status": game.game_status, "state": deepcopy(game.state_json), "history": history}


def history_for(session, game_id):
    rows = session.scalars(select(RescueReceipt).where(RescueReceipt.game_id == game_id).order_by(RescueReceipt.revision))
    return [deepcopy(row.response_json["history"][-1]) for row in rows]


def create(request):
    try:
        with Session.begin() as session:
            game = session.scalar(select(RescueGame).where(RescueGame.game_id == request.game_id).with_for_update())
            created = game is None
            if created:
                game = RescueGame(game_id=request.game_id, player_id=request.player_id, revision=0, turns_used=0, game_status="ACTIVE", state_json=initial_state())
                session.add(game)
                session.flush()
            elif game.player_id != request.player_id:
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "该局标识已用于不同的创建参数。")
            result = RescueGameResponse.model_validate(describe(game, history_for(session, game.game_id))).model_dump(mode="json")
            return result, created
    except IntegrityError:
        with Session() as session:
            game = session.get(RescueGame, request.game_id)
            if game and game.player_id == request.player_id:
                return RescueGameResponse.model_validate(describe(game, history_for(session, game.game_id))).model_dump(mode="json"), False
        raise


def get(game_id, player_id):
    with Session() as session, session.begin():
        game = require_game(session, game_id, player_id)
        return RescueGameResponse.model_validate(describe(game, history_for(session, game_id))).model_dump(mode="json")


def replay(session, request, request_hashes):
    row = session.scalar(select(RescueReceipt).where(RescueReceipt.game_id == request.game_id, RescueReceipt.request_id == request.request_id))
    if row is None:
        return None
    if row.request_hash not in request_hashes:
        raise ApiError(409, "IDEMPOTENCY_CONFLICT", "同一请求标识不能用于不同内容或配置。", request.request_id)
    return deepcopy(row.response_json)


def snapshot(request, request_hashes):
    with Session() as session, session.begin():
        game = require_game(session, request.game_id, request.player_id, request.request_id)
        previous = replay(session, request, request_hashes)
        if previous:
            return None, previous
        if game.revision != request.expected_revision:
            raise ApiError(409, "STATE_CONFLICT", "本局已更新，请刷新后重新决定。", request.request_id)
        if game.game_status != "ACTIVE":
            raise ApiError(409, "GAME_FINISHED", "这局已经结束，请开新一局。", request.request_id)
        return describe(game, history_for(session, game.game_id)), None


def commit(request, request_hashes, prior, decision: Decision):
    try:
        validate_candidate(decision.candidate.model_dump(), request.npc_id)
    except ValueError:
        raise ApiError(502, "MODEL_OUTPUT_INVALID", "角色动作不合法，本轮没有消耗。", request.request_id) from None
    with Session.begin() as session:
        game = require_game(session, request.game_id, request.player_id, request.request_id, lock=True)
        previous = replay(session, request, request_hashes)
        if previous:
            return previous, True
        if game.revision != prior["revision"] or game.revision != request.expected_revision:
            raise ApiError(409, "STATE_CONFLICT", "本局已更新，请刷新后重新决定。", request.request_id)
        if game.game_status != "ACTIVE":
            raise ApiError(409, "GAME_FINISHED", "这局已经结束，请开新一局。", request.request_id)
        turn = game.turns_used + 1
        state, status, result, dialogue = resolve(game.state_json, request.npc_id, decision.candidate, turn)
        game.state_json, game.game_status = state, status
        game.revision, game.turns_used, game.updated_at = turn, turn, utcnow()
        history = [*deepcopy(prior["history"]), {"request_id": request.request_id, "revision": turn, "npc_id": request.npc_id, "player_input": request.player_input, "npc_dialogue": dialogue, "result": result, "provider": decision.metadata}]
        response = RescueTurnResponse.model_validate({**describe(game, history), "request_id": request.request_id, "npc_id": request.npc_id, "npc_dialogue": dialogue, "result": result, "provider": decision.metadata}).model_dump(mode="json")
        session.add(RescueReceipt(game_id=game.game_id, request_id=request.request_id, request_hash=request_hashes[0], revision=turn, npc_id=request.npc_id, player_input=request.player_input, response_json=response))
        if status == "WON" and result["action"] == "escort_back_alley":
            escort = next(event for event in state["events"] if event["kind"] == "ALLEY_RESCUED" and event["turn"] == turn)
            archive_confirmed(session, MemoryScope("rescue", game.game_id, 1, game.player_id), ConfirmedEvent(
                event_id=escort["event_id"], kind=escort["kind"], request_id=request.request_id,
                revision=turn, fact=escort["text"],
                keywords=("证人", "护送", "带走", "带到", "脱身", "后巷", "巷口", "离开"),
                audience=(escort["actor"],),
            ))
    try:
        trace({"event": "rescue_turn_committed", "game_id": request.game_id, "request_id": request.request_id, "revision": response["revision"], "mode": decision.metadata["mode"], "outcome": result["outcome"], "game_status": status})
    except ApiError:
        logger.warning("rescue_post_commit_trace_unavailable; authoritative receipt preserved")
    return response, False
