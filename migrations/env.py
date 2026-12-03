import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine

from app import models  # noqa: F401  (registriert Tabellen)
from app.db import Base

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)

# Migrationen laufen mit dem Besitzer-Konto (MIGRATION_DATABASE_URL),
# die App selbst mit einem eingeschränkten Konto (DATABASE_URL).
url = os.environ.get("MIGRATION_DATABASE_URL") or os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://zeit:devpass@localhost:5432/zeit"
)


def run_migrations_online() -> None:
    engine = create_engine(url)
    with engine.connect() as conn:
        context.configure(connection=conn, target_metadata=Base.metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
