"""Storage for the open workshop; original world and rescue tables stay independent."""
from datetime import datetime

from sqlalchemy import CHAR, BigInteger, CheckConstraint, ForeignKey, JSON, String, UniqueConstraint
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from backend.db_rds import Base, utcnow


class WorldGame(Base):
    __tablename__ = "workshop_game"
    __table_args__ = (
        CheckConstraint("revision >= 0", name="ck_workshop_game_revision"),
        CheckConstraint("game_status IN ('ACTIVE','WON')", name="ck_workshop_game_status"),
        CheckConstraint("mode IN ('rules','maas')", name="ck_workshop_game_mode"),
        CheckConstraint("JSON_TYPE(state_json) = 'OBJECT'", name="ck_workshop_game_state"),
    )
    game_id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    player_id: Mapped[str] = mapped_column(String(64))
    mode: Mapped[str] = mapped_column(String(8))
    revision: Mapped[int] = mapped_column(BigInteger)
    game_status: Mapped[str] = mapped_column(String(16))
    state_json: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), default=utcnow)


class WorldReceipt(Base):
    __tablename__ = "workshop_action_receipt"
    __table_args__ = (
        UniqueConstraint("game_id", "request_id", name="uq_workshop_action_request"),
        UniqueConstraint("game_id", "revision", name="uq_workshop_action_revision"),
        CheckConstraint("revision >= 1", name="ck_workshop_action_revision"),
        CheckConstraint("JSON_TYPE(history_json) = 'OBJECT' AND JSON_TYPE(response_json) = 'OBJECT'", name="ck_workshop_action_json"),
    )
    receipt_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    game_id: Mapped[str] = mapped_column(CHAR(36), ForeignKey("workshop_game.game_id", ondelete="CASCADE"))
    request_id: Mapped[str] = mapped_column(CHAR(36))
    request_hash: Mapped[str] = mapped_column(CHAR(64))
    revision: Mapped[int] = mapped_column(BigInteger)
    history_json: Mapped[dict] = mapped_column(JSON)
    response_json: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), default=utcnow)
