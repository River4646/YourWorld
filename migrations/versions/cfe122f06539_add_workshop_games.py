"""Add isolated workshop games and action receipts."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "cfe122f06539"
down_revision = "b9b7c3fbd112"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "workshop_game",
        sa.Column("game_id", sa.CHAR(36), primary_key=True),
        sa.Column("player_id", sa.String(64), nullable=False),
        sa.Column("mode", sa.String(8), nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("game_status", sa.String(16), nullable=False),
        sa.Column("state_json", sa.JSON(), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.CheckConstraint("revision >= 0", name="ck_workshop_game_revision"),
        sa.CheckConstraint("game_status IN ('ACTIVE','WON')", name="ck_workshop_game_status"),
        sa.CheckConstraint("mode IN ('rules','maas')", name="ck_workshop_game_mode"),
        sa.CheckConstraint("JSON_TYPE(state_json) = 'OBJECT'", name="ck_workshop_game_state"),
    )
    op.create_table(
        "workshop_action_receipt",
        sa.Column("receipt_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("game_id", sa.CHAR(36), sa.ForeignKey("workshop_game.game_id", ondelete="CASCADE"), nullable=False),
        sa.Column("request_id", sa.CHAR(36), nullable=False),
        sa.Column("request_hash", sa.CHAR(64), nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("history_json", sa.JSON(), nullable=False),
        sa.Column("response_json", sa.JSON(), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.UniqueConstraint("game_id", "request_id", name="uq_workshop_action_request"),
        sa.UniqueConstraint("game_id", "revision", name="uq_workshop_action_revision"),
        sa.CheckConstraint("revision >= 1", name="ck_workshop_action_revision"),
        sa.CheckConstraint("JSON_TYPE(history_json) = 'OBJECT' AND JSON_TYPE(response_json) = 'OBJECT'", name="ck_workshop_action_json"),
    )


def downgrade():
    op.drop_table("workshop_action_receipt")
    op.drop_table("workshop_game")
