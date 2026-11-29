"""Alembic environment: reads DATABASE_URL and serialises concurrent runs."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool, text

from app.db import sqlalchemy_url

# Any fixed number works; it only has to be the same for every migration run.
MIGRATION_LOCK_ID = 816_001

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def run_offline() -> None:
    """Print the SQL instead of running it (alembic upgrade head --sql)."""
    context.configure(url=sqlalchemy_url(), literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    engine = create_engine(sqlalchemy_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            # Two api pods starting together both run migrations; the second
            # waits here, then finds nothing left to do. Released on commit.
            connection.execute(
                text("SELECT pg_advisory_xact_lock(:id)"), {"id": MIGRATION_LOCK_ID}
            )
            context.run_migrations()


if context.is_offline_mode():
    run_offline()
else:
    run_online()
