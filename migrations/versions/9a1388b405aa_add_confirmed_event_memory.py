"""Archive confirmed events for both save types and persist recall dialogue."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "9a1388b405aa"
down_revision = "cfe122f06539"
branch_labels = None
depends_on = None

ARCHIVE = "episodic_memory_archive"


def upgrade():
    op.alter_column(ARCHIVE, "world_id", existing_type=sa.CHAR(36), nullable=True)
    op.add_column(ARCHIVE, sa.Column("rescue_game_id", sa.CHAR(36)))
    op.add_column(ARCHIVE, sa.Column("source_event_id", sa.CHAR(36)))
    op.add_column(ARCHIVE, sa.Column("event_kind", sa.String(40)))
    op.create_unique_constraint("uq_memory_rescue_anchor", ARCHIVE, ["rescue_game_id", "npc_id", "anchor_key"])
    op.create_index("ix_memory_rescue_recall", ARCHIVE, ["rescue_game_id", "player_id", "npc_id", "created_revision"])
    op.create_foreign_key("fk_memory_rescue_game", ARCHIVE, "rescue_game", ["rescue_game_id"], ["game_id"], ondelete="CASCADE")

    op.create_table(
        "memory_recall_receipt",
        sa.Column("receipt_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("scope_kind", sa.String(8), nullable=False),
        sa.Column("scope_id", sa.CHAR(36), nullable=False),
        sa.Column("epoch", sa.BigInteger(), nullable=False),
        sa.Column("player_id", sa.String(64), nullable=False),
        sa.Column("npc_id", sa.String(64), sa.ForeignKey("npc_persona_config.npc_id"), nullable=False),
        sa.Column("request_id", sa.CHAR(36), nullable=False),
        sa.Column("request_hash", sa.CHAR(64), nullable=False),
        sa.Column("turn_index", sa.BigInteger()),
        sa.Column("question", sa.String(1000), nullable=False),
        sa.Column("response_json", sa.JSON(), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.UniqueConstraint("scope_kind", "scope_id", "epoch", "player_id", "request_id", name="uq_recall_request"),
        sa.UniqueConstraint("scope_kind", "scope_id", "epoch", "player_id", "npc_id", "turn_index", name="uq_recall_turn"),
        sa.CheckConstraint("scope_kind IN ('world','rescue') AND epoch >= 1 AND (turn_index IS NULL OR turn_index >= 1)", name="ck_recall_scope"),
    )
    # The legacy badge event has exactly one authoritative receipt per world epoch.
    op.execute(sa.text("""
        UPDATE episodic_memory_archive
        SET source_event_id = source_request_id, event_kind = 'BADGE_ACKNOWLEDGED'
        WHERE anchor_key = 'rule:badge_acknowledged' AND source_kind = 'RULE'
    """))
    # Use the successful turn's own event, not the player's dialogue or a later snapshot.
    op.execute(sa.text("""
        INSERT INTO episodic_memory_archive (
            rescue_game_id, epoch, player_id, npc_id, anchor_key, summary_text, keywords,
            importance_score, source_kind, source_request_id, source_event_id, event_kind,
            created_revision, created_at
        )
        SELECT r.game_id, 1, g.player_id, e.actor, e.event_id, e.fact,
               JSON_ARRAY('证人', '护送', '带走', '带到', '脱身', '后巷', '巷口', '离开'),
               0.90, 'RULE', r.request_id, e.event_id, 'ALLEY_RESCUED', r.revision, r.created_at
        FROM rescue_turn_receipt AS r
        JOIN rescue_game AS g ON g.game_id = r.game_id
        CROSS JOIN JSON_TABLE(r.response_json, '$.state.events[*]' COLUMNS (
            event_id CHAR(36) PATH '$.event_id',
            event_turn INT PATH '$.turn',
            event_kind VARCHAR(40) PATH '$.kind',
            actor VARCHAR(64) PATH '$.actor',
            fact VARCHAR(300) PATH '$.text'
        )) AS e
        WHERE r.npc_id = 'npc_informant' AND e.actor = r.npc_id
          AND e.event_turn = r.revision AND e.event_kind = 'ALLEY_RESCUED'
          AND JSON_UNQUOTE(JSON_EXTRACT(r.response_json, '$.result.action')) = 'escort_back_alley'
          AND JSON_UNQUOTE(JSON_EXTRACT(r.response_json, '$.result.outcome')) = 'APPLIED'
          AND JSON_UNQUOTE(JSON_EXTRACT(r.response_json, '$.game_status')) = 'WON'
    """))


def downgrade():
    op.drop_table("memory_recall_receipt")
    op.execute(sa.text("DELETE FROM episodic_memory_archive WHERE rescue_game_id IS NOT NULL"))
    op.drop_constraint("fk_memory_rescue_game", ARCHIVE, type_="foreignkey")
    op.drop_index("ix_memory_rescue_recall", table_name=ARCHIVE)
    op.drop_constraint("uq_memory_rescue_anchor", ARCHIVE, type_="unique")
    op.drop_column(ARCHIVE, "event_kind")
    op.drop_column(ARCHIVE, "source_event_id")
    op.drop_column(ARCHIVE, "rescue_game_id")
    op.alter_column(ARCHIVE, "world_id", existing_type=sa.CHAR(36), nullable=False)
