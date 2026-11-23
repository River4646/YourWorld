"""Require all emotion keys; MySQL CHECK must not accept UNKNOWN."""
from alembic import op

revision = "f71ba942ad81"
down_revision = "e6bec867d470"
branch_labels = None
depends_on = None


def expression(column, require_paths):
    parts = [f"JSON_TYPE({column}) = 'OBJECT'", f"JSON_LENGTH({column}) = 4"]
    if require_paths:
        parts.append(f"JSON_CONTAINS_PATH({column}, 'all', '$.trust', '$.anger', '$.fear', '$.joy')")
    for key in ("trust", "anger", "fear", "joy"):
        parts.extend([f"JSON_TYPE(JSON_EXTRACT({column}, '$.{key}')) = 'INTEGER'", f"JSON_EXTRACT({column}, '$.{key}') BETWEEN 0 AND 100"])
    return " AND ".join(parts)


def replace(require_paths):
    for table, column, name in (("npc_persona_config", "base_emotion", "ck_persona_emotion"), ("npc_runtime_state", "emotion", "ck_runtime_emotion")):
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, expression(column, require_paths))


def upgrade():
    replace(True)


def downgrade():
    replace(False)
