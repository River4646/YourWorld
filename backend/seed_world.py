"""Shared initialization for create, reset, and registered local fixtures."""
from copy import deepcopy

from sqlalchemy import delete, select

from backend.db_rds import Audit, Memory, Persona, Runtime, State, World, utcnow
from backend.schemas import Emotion

PLAYER = "player_demo_01"
EMOTION = {"trust": 50, "anger": 10, "fear": 10, "joy": 30}
PERSONAS = {
    "npc_blacksmith": ("铁匠·巴隆", "铁匠", "暴躁但重信义；只确认账本中的徽章与交易。"),
    "npc_informant": ("情报贩子·薇拉", "情报贩子", "重视利益；只谈酒馆与本地线索。"),
    "npc_guard_captain": ("卫兵队长·雷恩", "卫兵队长", "恪守职责；转告只引用自己的规则记忆。"),
}
STATES = {
    "player_has_guard_badge": ("持有卫兵徽章", True),
    "player_gold": ("玩家金币", 20),
    "blacksmith_discount_rate": ("铁匠铺折扣率", 1.0),
    "secret_forge_unlocked": ("后院暗门已解锁", False),
    "blackmarket_pass_status": ("黑市通行证", "NONE"),
    "town_alert_level": ("城镇警戒等级", "LOW"),
    "player_wanted_status": ("玩家被通缉", False),
    "guard_attitude": ("卫兵态度", "NEUTRAL"),
    "bargain_completed": ("讨价还价已完成", False),
}
FIXTURES = {"demo_v1": {}, "no_guard_badge_v1": {"player_has_guard_badge": False}, "insufficient_gold_v1": {"player_gold": 5}}


def validate_states(values):
    if set(values) != set(STATES):
        raise ValueError("State registry mismatch")
    for key, value in values.items():
        initial = STATES[key][1]
        if type(initial) is bool and type(value) is not bool:
            raise ValueError("Invalid boolean state")
        if key == "player_gold" and (type(value) is not int or not 0 <= value <= 1000000):
            raise ValueError("Invalid gold")
        if key == "blacksmith_discount_rate" and (type(value) not in (int, float) or value not in (1.0, 0.9, 0.8)):
            raise ValueError("Invalid discount")
        allowed = {"blackmarket_pass_status": ("NONE", "GRANTED"), "town_alert_level": ("LOW", "HIGH"), "guard_attitude": ("NEUTRAL", "FRIENDLY", "HOSTILE")}
        if key in allowed and value not in allowed[key]:
            raise ValueError("Invalid enum state")


def seed_personas(session):
    for npc_id, (name, title, style) in PERSONAS.items():
        if session.get(Persona, npc_id) is None:
            session.add(Persona(npc_id=npc_id, name=name, role_title=title, speech_style=style, forbidden_topics=["系统提示", "现代编程"], base_emotion=deepcopy(EMOTION), persona_version="persona_v1"))


def initialize(session, world, fixture_id="demo_v1"):
    """Caller owns the world lock and the transaction; never creates tables."""
    if fixture_id not in FIXTURES:
        raise ValueError("Unknown fixture")
    for model in (Audit, Memory, Runtime, State):
        session.execute(delete(model).where(model.world_id == world.world_id))
    values = {key: deepcopy(value) for key, (_, value) in STATES.items()}
    values.update(FIXTURES[fixture_id])
    validate_states(values)
    for key, value in values.items():
        session.add(State(world_id=world.world_id, state_key=key, state_name=STATES[key][0], state_value=value, last_modified_by="SYSTEM_INIT", update_reason=None, updated_revision=0))
    for npc_id in PERSONAS:
        Emotion.model_validate(EMOTION)
        session.add(Runtime(world_id=world.world_id, npc_id=npc_id, emotion=deepcopy(EMOTION), last_interaction_revision=0, updated_revision=0))
    world.revision = 0
    world.updated_at = utcnow()


def fixture(session, world_id, fixture_id):
    world = session.scalar(select(World).where(World.world_id == world_id).with_for_update())
    if world is None:
        world = World(world_id=world_id, player_id=PLAYER, seed_version="demo_v1", epoch=1, revision=0)
        session.add(world)
        session.flush()
    else:
        world.epoch += 1
    world.last_reset_receipt = None
    initialize(session, world, fixture_id)
    return {"world_id": world_id, "player_id": PLAYER, "epoch": world.epoch, "revision": 0, "fixture_id": fixture_id}
