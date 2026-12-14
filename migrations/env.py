from alembic import context
from backend.db_rds import Base, engine
from backend import rescue_models  # register additive models for migration checks


def include_name(name, type_, parent_names):
    # Keep tables from the retired workshop migration outside autogeneration.
    return type_ != "table" or name not in {"workshop_game", "workshop_action_receipt"}


with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True, include_name=include_name)
    with context.begin_transaction():
        context.run_migrations()
