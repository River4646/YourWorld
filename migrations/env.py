from alembic import context
from backend.db_rds import Base, engine
from backend import rescue_models, world_models  # register additive models for migration checks

with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()
