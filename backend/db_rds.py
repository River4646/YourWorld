from datetime import datetime, timezone

from sqlalchemy import CHAR, BigInteger, Boolean, CheckConstraint, ForeignKey, Index, Integer, JSON, Numeric, String, Text, UniqueConstraint, create_engine
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from backend.config import settings

EMOTION_CHECK = "JSON_TYPE({column}) = 'OBJECT' AND JSON_LENGTH({column}) = 4 AND JSON_CONTAINS_PATH({column}, 'all', '$.trust', '$.anger', '$.fear', '$.joy') AND " + " AND ".join(f"JSON_TYPE(JSON_EXTRACT({{column}}, '$.{key}')) = 'INTEGER' AND JSON_EXTRACT({{column}}, '$.{key}') BETWEEN 0 AND 100" for key in ("trust", "anger", "fear", "joy"))
STATE_CHECK = " OR ".join([
    "(state_key IN ('player_has_guard_badge','secret_forge_unlocked','player_wanted_status','bargain_completed') AND JSON_TYPE(state_value) = 'BOOLEAN')",
    "(state_key = 'player_gold' AND JSON_TYPE(state_value) = 'INTEGER' AND state_value BETWEEN 0 AND 1000000)",
    "(state_key = 'blacksmith_discount_rate' AND JSON_TYPE(state_value) IN ('INTEGER','DOUBLE','DECIMAL') AND state_value IN (1.0,0.9,0.8))",
    "(state_key = 'blackmarket_pass_status' AND JSON_TYPE(state_value) = 'STRING' AND JSON_UNQUOTE(state_value) IN ('NONE','GRANTED'))",
    "(state_key = 'town_alert_level' AND JSON_TYPE(state_value) = 'STRING' AND JSON_UNQUOTE(state_value) IN ('LOW','HIGH'))",
    "(state_key = 'guard_attitude' AND JSON_TYPE(state_value) = 'STRING' AND JSON_UNQUOTE(state_value) IN ('NEUTRAL','FRIENDLY','HOSTILE'))",
])


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Persona(Base):
    __tablename__ = "npc_persona_config"
    __table_args__ = (CheckConstraint(EMOTION_CHECK.format(column="base_emotion"), name="ck_persona_emotion"),)
    npc_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    role_title: Mapped[str] = mapped_column(String(64))
    speech_style: Mapped[str] = mapped_column(Text)
    forbidden_topics: Mapped[list] = mapped_column(JSON)
    base_emotion: Mapped[dict] = mapped_column(JSON)
    persona_version: Mapped[str] = mapped_column(String(32))


class World(Base):
    __tablename__ = "world_instance"
    __table_args__ = (CheckConstraint("epoch >= 1 AND revision >= 0", name="ck_world_version"),)
    world_id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    player_id: Mapped[str] = mapped_column(String(64))
    epoch: Mapped[int] = mapped_column(BigInteger)
    revision: Mapped[int] = mapped_column(BigInteger)
    seed_version: Mapped[str] = mapped_column(String(32))
    last_reset_receipt: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), default=utcnow)


class State(Base):
    __tablename__ = "world_state_ledger"
    __table_args__ = (CheckConstraint("updated_revision >= 0", name="ck_state_revision"), CheckConstraint(STATE_CHECK, name="ck_state_value"))
    world_id: Mapped[str] = mapped_column(CHAR(36), ForeignKey("world_instance.world_id", ondelete="CASCADE"), primary_key=True)
    state_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    state_name: Mapped[str] = mapped_column(String(128))
    state_value: Mapped[object] = mapped_column(JSON)
    last_modified_by: Mapped[str] = mapped_column(String(64))
    update_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_revision: Mapped[int] = mapped_column(BigInteger)
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), default=utcnow)


class Runtime(Base):
    __tablename__ = "npc_runtime_state"
    __table_args__ = (CheckConstraint("last_interaction_revision >= 0 AND updated_revision >= 0", name="ck_runtime_revision"), CheckConstraint(EMOTION_CHECK.format(column="emotion"), name="ck_runtime_emotion"))
    world_id: Mapped[str] = mapped_column(CHAR(36), ForeignKey("world_instance.world_id", ondelete="CASCADE"), primary_key=True)
    npc_id: Mapped[str] = mapped_column(String(64), ForeignKey("npc_persona_config.npc_id"), primary_key=True)
    emotion: Mapped[dict] = mapped_column(JSON)
    last_interaction_revision: Mapped[int] = mapped_column(BigInteger)
    updated_revision: Mapped[int] = mapped_column(BigInteger)
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), default=utcnow)


class Memory(Base):
    __tablename__ = "episodic_memory_archive"
    __table_args__ = (
        UniqueConstraint("world_id", "epoch", "npc_id", "anchor_key", name="uq_memory_anchor"),
        Index("ix_memory_recall", "world_id", "epoch", "player_id", "npc_id", "created_revision"),
        UniqueConstraint("rescue_game_id", "npc_id", "anchor_key", name="uq_memory_rescue_anchor"),
        Index("ix_memory_rescue_recall", "rescue_game_id", "player_id", "npc_id", "created_revision"),
        CheckConstraint("importance_score >= 0 AND importance_score <= 1 AND created_revision >= 1 AND epoch >= 1", name="ck_memory_values"),
        CheckConstraint("source_kind IN ('RULE','REPORTED') AND JSON_TYPE(keywords) = 'ARRAY' AND JSON_LENGTH(keywords) BETWEEN 1 AND 8", name="ck_memory_content"),
    )
    memory_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    world_id: Mapped[str | None] = mapped_column(CHAR(36), ForeignKey("world_instance.world_id", ondelete="CASCADE"))
    rescue_game_id: Mapped[str | None] = mapped_column(CHAR(36), ForeignKey("rescue_game.game_id", name="fk_memory_rescue_game", ondelete="CASCADE"))
    epoch: Mapped[int] = mapped_column(BigInteger)
    player_id: Mapped[str] = mapped_column(String(64))
    npc_id: Mapped[str] = mapped_column(String(64), ForeignKey("npc_persona_config.npc_id"))
    anchor_key: Mapped[str] = mapped_column(String(64))
    summary_text: Mapped[str] = mapped_column(String(300))
    keywords: Mapped[list] = mapped_column(JSON)
    importance_score: Mapped[float] = mapped_column(Numeric(3, 2))
    source_kind: Mapped[str] = mapped_column(String(16))
    source_request_id: Mapped[str] = mapped_column(CHAR(36))
    source_event_id: Mapped[str | None] = mapped_column(CHAR(36))
    event_kind: Mapped[str | None] = mapped_column(String(40))
    created_revision: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), default=utcnow)


class Audit(Base):
    __tablename__ = "safety_audit_log"
    __table_args__ = (
        UniqueConstraint("world_id", "epoch", "request_id", name="uq_audit_request"),
        CheckConstraint("epoch >= 1 AND revision >= 1 AND model_calls >= 0 AND latency_ms >= 0", name="ck_audit_values"),
        CheckConstraint("(prompt_tokens IS NULL OR prompt_tokens >= 0) AND (completion_tokens IS NULL OR completion_tokens >= 0) AND (tokens_saved_estimate IS NULL OR tokens_saved_estimate >= 0)", name="ck_audit_usage"),
    )
    log_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    world_id: Mapped[str] = mapped_column(CHAR(36), ForeignKey("world_instance.world_id", ondelete="CASCADE"))
    epoch: Mapped[int] = mapped_column(BigInteger)
    request_id: Mapped[str] = mapped_column(CHAR(36))
    request_hash: Mapped[str] = mapped_column(CHAR(64))
    revision: Mapped[int] = mapped_column(BigInteger)
    player_id: Mapped[str] = mapped_column(String(64))
    npc_id: Mapped[str] = mapped_column(String(64), ForeignKey("npc_persona_config.npc_id"))
    player_input: Mapped[str] = mapped_column(String(1000))
    is_ooc_blocked: Mapped[bool] = mapped_column(Boolean)
    cache_eligible: Mapped[bool] = mapped_column(Boolean)
    cache_hit: Mapped[bool] = mapped_column(Boolean)
    model_calls: Mapped[int] = mapped_column(Integer)
    prompt_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tokens_saved_estimate: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer)
    triggered_mutations: Mapped[list] = mapped_column(JSON)
    response_json: Mapped[dict] = mapped_column(JSON)
    experiment: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), default=utcnow)


class RecallReceipt(Base):
    __tablename__ = "memory_recall_receipt"
    __table_args__ = (
        UniqueConstraint("scope_kind", "scope_id", "epoch", "player_id", "request_id", name="uq_recall_request"),
        UniqueConstraint("scope_kind", "scope_id", "epoch", "player_id", "npc_id", "turn_index", name="uq_recall_turn"),
        CheckConstraint("scope_kind IN ('world','rescue') AND epoch >= 1 AND (turn_index IS NULL OR turn_index >= 1)", name="ck_recall_scope"),
    )
    receipt_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    scope_kind: Mapped[str] = mapped_column(String(8))
    scope_id: Mapped[str] = mapped_column(CHAR(36))
    epoch: Mapped[int] = mapped_column(BigInteger)
    player_id: Mapped[str] = mapped_column(String(64))
    npc_id: Mapped[str] = mapped_column(String(64), ForeignKey("npc_persona_config.npc_id"))
    request_id: Mapped[str] = mapped_column(CHAR(36))
    request_hash: Mapped[str] = mapped_column(CHAR(64))
    turn_index: Mapped[int | None] = mapped_column(BigInteger)
    question: Mapped[str] = mapped_column(String(1000))
    response_json: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), default=utcnow)


engine = create_engine(settings().database_url.get_secret_value(), pool_pre_ping=True, connect_args={"connect_timeout": 5, "read_timeout": 10, "write_timeout": 10}, isolation_level="REPEATABLE READ")
Session = sessionmaker(engine, expire_on_commit=False)
