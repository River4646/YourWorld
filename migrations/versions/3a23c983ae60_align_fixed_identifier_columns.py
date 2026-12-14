"""Align fixed identifiers with contract CHAR lengths without deleting data."""
from alembic import op
import sqlalchemy as sa

revision = "3a23c983ae60"
down_revision = "f71ba942ad81"
branch_labels = None
depends_on = None

CHILDREN = ("world_state_ledger", "npc_runtime_state", "episodic_memory_archive", "safety_audit_log")


def convert(target, existing):
    inspector = sa.inspect(op.get_bind())
    keys = []
    for table in CHILDREN:
        for key in inspector.get_foreign_keys(table):
            if key["referred_table"] == "world_instance":
                keys.append((table, key))
                op.drop_constraint(key["name"], table, type_="foreignkey")
    for table in ("world_instance", *CHILDREN):
        op.alter_column(table, "world_id", type_=target(36), existing_type=existing(36), existing_nullable=False)
    for table, column, length in (("episodic_memory_archive", "source_request_id", 36), ("safety_audit_log", "request_id", 36), ("safety_audit_log", "request_hash", 64)):
        op.alter_column(table, column, type_=target(length), existing_type=existing(length), existing_nullable=False)
    for table, key in keys:
        op.create_foreign_key(key["name"], table, "world_instance", key["constrained_columns"], key["referred_columns"], ondelete="CASCADE")


def upgrade():
    convert(sa.CHAR, sa.String)


def downgrade():
    convert(sa.String, sa.CHAR)
