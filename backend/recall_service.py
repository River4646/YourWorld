"""Load the per-NPC context and save replies without advancing the game."""

from dataclasses import dataclass

from sqlalchemy import select

from backend import cache_redis, event_memory, rescue_service
from backend.db_rds import Persona, RecallReceipt, Runtime, Session
from backend.event_memory import MemoryScope
from backend.recall_schemas import RecallResponse
from backend.rescue_models import RescueReceipt
from backend.service import ApiError, digest, require_world


@dataclass
class Snapshot:
    revision: int
    turn_index: int
    context: dict
    window_available: bool
    memories: list[dict]


def scope_for(body):
    return MemoryScope(body.scope_kind, body.scope_id, body.epoch, body.player_id)


def game_revision(session, body, *, lock=False):
    if body.scope_kind == "rescue":
        return rescue_service.require_game(session, body.scope_id, body.player_id, body.request_id, lock=lock).revision
    world = require_world(session, body.scope_id, body.player_id, body.request_id, lock=lock)
    if world.epoch != body.epoch:
        raise ApiError(409, "EPOCH_CONFLICT", "世界已重置，请按新世代重新提问。", body.request_id)
    return world.revision


def replay(session, body, scope, request_hash):
    row = session.scalar(select(RecallReceipt).filter_by(**scope.receipt_keys(), request_id=body.request_id))
    if row is None:
        return None
    if row.request_hash != request_hash:
        raise ApiError(409, "IDEMPOTENCY_CONFLICT", "同一请求标识不能用于不同回忆问题或配置。", body.request_id)
    return row.response_json


def recent_receipts(scope, npc_id):
    return (
        select(RecallReceipt).filter_by(**scope.receipt_keys(), npc_id=npc_id)
        .where(RecallReceipt.turn_index.is_not(None)).order_by(RecallReceipt.turn_index.desc())
    )


def game_dialogue(session, scope, npc_id, limit):
    if scope.kind == "rescue":
        rows = list(session.scalars(
            select(RescueReceipt).filter_by(game_id=scope.scope_id, npc_id=npc_id)
            .order_by(RescueReceipt.revision.desc()).limit(limit)
        ))
        return [{"question": row.player_input, "answer": row.response_json["npc_dialogue"]} for row in reversed(rows)]

    high_water = session.get(Runtime, (scope.scope_id, npc_id)).last_interaction_revision
    recent = cache_redis.recent_dialogue(scope.scope_id, scope.epoch, npc_id, high_water)
    return recent[-limit:] if recent is not None else None


def read_snapshot(body, request_hash, memory_enabled):
    scope = scope_for(body)
    with Session.begin() as session:
        revision = game_revision(session, body)
        previous = replay(session, body, scope, request_hash)
        if previous is not None:
            return None, previous
        rows = list(session.scalars(recent_receipts(scope, body.npc_id).limit(6)))
        earlier = game_dialogue(session, scope, body.npc_id, 6 - len(rows)) if len(rows) < 6 else []
        recent = (earlier or []) + [
            {"question": row.question, "answer": row.response_json["npc_dialogue"]} for row in reversed(rows)
        ]
        persona = session.get(Persona, body.npc_id)
        context = {
            "character": {"name": persona.name, "role": persona.role_title},
            "recent_dialogue": recent, "question": body.question,
        }
        selected = event_memory.search(session, scope, body.npc_id, body.question, confirmed_only=True) if memory_enabled else []
        snapshot = Snapshot(
            revision=revision, turn_index=rows[0].turn_index if rows else 0, context=context,
            window_available=earlier is not None, memories=[event_memory.source(row) for row in selected],
        )
        return snapshot, None


def commit(body, request_hash, snapshot, memory_enabled, preview, answer, provider):
    scope = scope_for(body)
    with Session.begin() as session:
        revision = game_revision(session, body, lock=True)
        previous = replay(session, body, scope, request_hash)
        if previous is not None:
            return previous, True
        latest = session.scalar(recent_receipts(scope, body.npc_id).limit(1))
        if revision != snapshot.revision or (latest.turn_index if latest else 0) != snapshot.turn_index:
            raise ApiError(409, "STATE_CONFLICT", "提问期间存档或对话已更新，请重新提问。", body.request_id)

        turn_index = None if preview else snapshot.turn_index + 1
        result = RecallResponse(
            **answer, scope_kind=scope.kind, scope_id=scope.scope_id, epoch=scope.epoch, npc_id=body.npc_id,
            request_id=body.request_id, game_revision=revision, turn_index=turn_index, memory_enabled=memory_enabled,
            recent_turns=len(snapshot.context["recent_dialogue"]), recent_window_available=snapshot.window_available,
            common_context_sha256=digest(snapshot.context), sources=snapshot.memories,
            supplied_memory_ids=[item["memory_id"] for item in snapshot.memories], provider=provider,
        ).model_dump(mode="json")
        session.add(RecallReceipt(
            **scope.receipt_keys(), npc_id=body.npc_id, request_id=body.request_id, request_hash=request_hash,
            turn_index=turn_index, question=body.question, response_json=result,
        ))
        return result, False
