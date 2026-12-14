from datetime import datetime

from sqlalchemy import CHAR, BigInteger, CheckConstraint, ForeignKey, Integer, JSON, String, UniqueConstraint
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from backend.db_rds import Base, utcnow


class RescueGame(Base):
    __tablename__ = "rescue_game"
    __table_args__ = (
        CheckConstraint("revision BETWEEN 0 AND 3 AND turns_used = revision", name="ck_rescue_turns"),
        CheckConstraint("game_status IN ('ACTIVE','WON','LOST')", name="ck_rescue_status"),
        CheckConstraint("JSON_TYPE(state_json) = 'OBJECT'", name="ck_rescue_state_object"),
    )
    game_id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    player_id: Mapped[str] = mapped_column(String(64))
    revision: Mapped[int] = mapped_column(Integer)
    turns_used: Mapped[int] = mapped_column(Integer)
    game_status: Mapped[str] = mapped_column(String(16))
    state_json: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), default=utcnow)


class RescueReceipt(Base):
    __tablename__ = "rescue_turn_receipt"
    __table_args__ = (
        UniqueConstraint("game_id", "request_id", name="uq_rescue_request"),
        UniqueConstraint("game_id", "revision", name="uq_rescue_revision"),
        CheckConstraint("revision BETWEEN 1 AND 3", name="ck_rescue_receipt_revision"),
    )
    receipt_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    game_id: Mapped[str] = mapped_column(CHAR(36), ForeignKey("rescue_game.game_id", ondelete="CASCADE"))
    request_id: Mapped[str] = mapped_column(CHAR(36))
    request_hash: Mapped[str] = mapped_column(CHAR(64))
    revision: Mapped[int] = mapped_column(Integer)
    npc_id: Mapped[str] = mapped_column(String(64), ForeignKey("npc_persona_config.npc_id"))
    player_input: Mapped[str] = mapped_column(String(1000))
    response_json: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), default=utcnow)
