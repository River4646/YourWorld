import hashlib
import json
import logging
import time
import unicodedata
from copy import deepcopy

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend import cache_redis, maas_engine
from backend.db_rds import Audit, Memory, Runtime, Session, State, World, utcnow
from backend.rules import BADGE_KEYWORDS, BADGE_MEMORY, apply_badge
from backend.schemas import InteractResponse
from backend.seed_world import PERSONAS, PLAYER, initialize, validate_states

logger = logging.getLogger("yourworld")


class ApiError(Exception):
    def __init__(self, status, code, message, request_id=None, retryable=False):
        self.status, self.code, self.message = status, code, message
        self.request_id, self.retryable = request_id, retryable


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def normalize(value):
    return unicodedata.normalize("NFKC", value).strip().lower()


def world_response(world):
    return {"status": "success", "world_id": world.world_id, "player_id": world.player_id, "epoch": world.epoch, "revision": world.revision}


def require_world(session, world_id, player_id, request_id=None, lock=False):
    query = select(World).where(World.world_id == world_id)
    world = session.scalar(query.with_for_update() if lock else query)
    if world is None:
        raise ApiError(404, "WORLD_NOT_FOUND", "世界不存在，请先创建世界。", request_id)
    if player_id != PLAYER or world.player_id != player_id:
        raise ApiError(403, "FORBIDDEN", "玩家不匹配。", request_id)
    return world


def create_world(request):
    try:
        with Session.begin() as session:
            world = session.scalar(select(World).where(World.world_id == request.world_id).with_for_update())
            created = world is None
            if world is None:
                if request.player_id != PLAYER or request.seed_version != "demo_v1":
                    raise ApiError(422, "INVALID_REQUEST", "无效的演示玩家或种子版本。")
                world = World(world_id=request.world_id, player_id=PLAYER, seed_version="demo_v1", epoch=1, revision=0)
                session.add(world)
                session.flush()
                initialize(session, world)
            elif world.player_id != request.player_id or world.seed_version != request.seed_version:
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "该世界标识已用于其他创建参数。")
            return {**world_response(world), "seed_version": world.seed_version}, created
    except IntegrityError:
        # A concurrent identical create may have won the unique world ID.
        with Session() as session:
            world = session.get(World, request.world_id)
            if world and world.player_id == request.player_id and world.seed_version == request.seed_version:
                return {**world_response(world), "seed_version": world.seed_version}, False
        raise


def receipt(session, request, request_hash):
    audit = session.scalar(select(Audit).where(Audit.world_id == request.world_id, Audit.epoch == request.epoch, Audit.request_id == request.request_id))
    if audit:
        if audit.request_hash != request_hash:
            raise ApiError(409, "IDEMPOTENCY_CONFLICT", "同一请求标识不能用于不同内容。", request.request_id)
        return deepcopy(audit.response_json)
    return None


def read_snapshot(request, request_hash, memory_enabled):
    with Session() as session, session.begin():
        world = require_world(session, request.world_id, request.player_id, request.request_id)
        replay = receipt(session, request, request_hash)
        if replay:
            return None, replay
        if world.epoch != request.epoch:
            raise ApiError(409, "EPOCH_CONFLICT", "世界已重置，请刷新。", request.request_id)
        states = {row.state_key: row.state_value for row in session.scalars(select(State).where(State.world_id == world.world_id))}
        validate_states(states)
        runtime = {row.npc_id: {"emotion": row.emotion, "last": row.last_interaction_revision} for row in session.scalars(select(Runtime).where(Runtime.world_id == world.world_id))}
        memories = list(session.scalars(select(Memory).where(Memory.world_id == world.world_id, Memory.epoch == world.epoch, Memory.player_id == request.player_id, Memory.npc_id == request.npc_id))) if memory_enabled else []
        scored = [(sum(normalize(word) in normalize(request.player_input) for word in row.keywords), row) for row in memories]
        recalled = [row for score, row in sorted(scored, key=lambda item: (item[0], item[1].importance_score, item[1].created_revision, item[1].memory_id), reverse=True) if score > 0][:3]
        return {"epoch": world.epoch, "revision": world.revision, "states": deepcopy(states), "runtime": deepcopy(runtime), "memories": [{"memory_id": row.memory_id, "summary_text": row.summary_text, "importance_score": float(row.importance_score), "source_kind": row.source_kind, "anchor_key": row.anchor_key} for row in recalled]}, None


def commit_interaction(request, request_hash, experiment, snapshot, candidate, started, window_available, blocked):
    with Session.begin() as session:
        world = require_world(session, request.world_id, request.player_id, request.request_id, lock=True)
        replay = receipt(session, request, request_hash)
        if replay:
            return replay, True
        if world.epoch != request.epoch:
            raise ApiError(409, "EPOCH_CONFLICT", "世界已重置，请刷新。", request.request_id)
        if world.revision != snapshot["revision"]:
            raise ApiError(409, "STATE_CONFLICT", "世界已更新，请刷新后决定是否再次交互。", request.request_id)
        revision = world.revision + 1
        states, emotions = snapshot["states"], {npc: data["emotion"] for npc, data in snapshot["runtime"].items()}
        dialogue, mutations, action_results, memory_npcs = candidate.npc_dialogue, [], [], []
        if blocked:
            dialogue = "这里是边境酒馆。那些事不在我的职责里，咱们还是谈谈镇上的事。"
        elif candidate.proposed_actions:
            # The substitute only proposes R_BADGE in this focused milestone.
            if candidate.proposed_actions[0].action != "show_guard_badge":
                raise ApiError(502, "MODEL_OUTPUT_INVALID", "当前固定回复不支持该候选动作。", request.request_id)
            result, dialogue, mutations, memory_npcs, states, emotions = apply_badge(request.npc_id, states, emotions)
            action_results = [result]
        for mutation in mutations:
            row = session.get(State, (world.world_id, mutation["state_key"]))
            row.state_value, row.last_modified_by = mutation["new_value"], request.npc_id
            row.update_reason, row.updated_revision, row.updated_at = mutation["reason"], revision, utcnow()
        for npc, emotion in emotions.items():
            row = session.get(Runtime, (world.world_id, npc))
            if row.emotion != emotion:
                row.emotion, row.updated_revision, row.updated_at = emotion, revision, utcnow()
            if npc == request.npc_id and not blocked:
                row.last_interaction_revision, row.updated_revision, row.updated_at = revision, revision, utcnow()
        if experiment in ("full", "no_cache"):
            for npc in memory_npcs:
                exists = session.scalar(select(Memory.memory_id).where(Memory.world_id == world.world_id, Memory.epoch == world.epoch, Memory.npc_id == npc, Memory.anchor_key == "rule:badge_acknowledged"))
                if exists is None:
                    session.add(Memory(world_id=world.world_id, epoch=world.epoch, player_id=PLAYER, npc_id=npc, anchor_key="rule:badge_acknowledged", summary_text=BADGE_MEMORY, keywords=BADGE_KEYWORDS, importance_score=0.90, source_kind="RULE", source_request_id=request.request_id, created_revision=revision))
        world.revision, world.updated_at = revision, utcnow()
        telemetry = {"cache_hit": False, "cache_eligible": False, "model_calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "tokens_saved_estimate": None, "latency_ms": max(0, round((time.perf_counter() - started) * 1000)), "recalled_memories": [{key: value for key, value in memory.items() if key != "anchor_key"} for memory in snapshot["memories"]], "window_available": window_available}
        response = {**world_response(world), "request_id": request.request_id, "npc_id": request.npc_id, "npc_name": PERSONAS[request.npc_id][0], "npc_dialogue": dialogue, "is_ooc_blocked": blocked, "current_emotion": emotions[request.npc_id], "world_mutations": mutations, "action_results": action_results, "telemetry": telemetry}
        # Validate before persisting the exact replayable response.
        response = InteractResponse.model_validate(response).model_dump(mode="json")
        session.add(Audit(world_id=world.world_id, epoch=world.epoch, request_id=request.request_id, request_hash=request_hash, revision=revision, player_id=PLAYER, npc_id=request.npc_id, player_input=request.player_input, is_ooc_blocked=blocked, cache_eligible=False, cache_hit=False, model_calls=0, prompt_tokens=0, completion_tokens=0, tokens_saved_estimate=None, latency_ms=telemetry["latency_ms"], triggered_mutations=mutations, response_json=response, experiment=experiment))
        return response, False


def reset(request):
    request_hash = digest(request.model_dump())
    with Session.begin() as session:
        world = require_world(session, request.world_id, request.player_id, request.request_id, lock=True)
        old = world.last_reset_receipt
        if old and old["request_id"] == request.request_id:
            if old["request_hash"] != request_hash:
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "同一重置标识不能用于不同内容。", request.request_id)
            return old["response"], True
        if world.epoch != request.expected_epoch:
            raise ApiError(409, "EPOCH_CONFLICT", "世界已重置，请刷新。", request.request_id)
        world.epoch += 1
        initialize(session, world)
        response = {**world_response(world), "request_id": request.request_id}
        world.last_reset_receipt = {"request_id": request.request_id, "request_hash": request_hash, "response": response}
        return response, False


def telemetry(world_id, player_id):
    with Session() as session, session.begin():
        world = require_world(session, world_id, player_id)
        states = list(session.scalars(select(State).where(State.world_id == world_id).order_by(State.state_key)))
        runtime = list(session.scalars(select(Runtime).where(Runtime.world_id == world_id)))
        memories = list(session.scalars(select(Memory).where(Memory.world_id == world_id, Memory.epoch == world.epoch, Memory.player_id == player_id).order_by(Memory.importance_score.desc(), Memory.created_revision.desc(), Memory.memory_id.desc())))
        logs = list(session.scalars(select(Audit).where(Audit.world_id == world_id, Audit.epoch == world.epoch).order_by(Audit.revision.desc())))
        eligible, hits = sum(row.cache_eligible for row in logs), sum(row.cache_hit for row in logs)
        metrics = {"completed_requests": len(logs), "cache_eligible_requests": eligible, "cache_hits": hits, "cache_hit_rate": hits / eligible if eligible else None, "avg_latency_ms": sum(row.latency_ms for row in logs) / len(logs) if logs else None, "model_calls": sum(row.model_calls for row in logs), "prompt_tokens": sum(row.prompt_tokens for row in logs) if all(row.prompt_tokens is not None for row in logs) else None, "completion_tokens": sum(row.completion_tokens for row in logs) if all(row.completion_tokens is not None for row in logs) else None, "ooc_blocked_count": sum(row.is_ooc_blocked for row in logs)}
        return {**world_response(world), "world_states": [{"state_key": row.state_key, "state_name": row.state_name, "state_value": row.state_value, "updated_revision": row.updated_revision} for row in states], "npc_status_map": {row.npc_id: {"npc_name": PERSONAS[row.npc_id][0], "current_emotion": row.emotion, "memory_anchors": [{"memory_id": m.memory_id, "summary_text": m.summary_text, "importance_score": float(m.importance_score), "source_kind": m.source_kind, "created_revision": m.created_revision} for m in memories if m.npc_id == row.npc_id][:5]} for row in runtime}, "metrics": metrics, "recent_audit_logs": [{"request_id": row.request_id, "revision": row.revision, "npc_id": row.npc_id, "is_ooc_blocked": row.is_ooc_blocked, "cache_hit": row.cache_hit, "latency_ms": row.latency_ms, "world_mutations": row.triggered_mutations, "created_at": row.created_at.isoformat(timespec="microseconds") + "Z"} for row in logs[:10]]}
