"""Migration checks that need no database: one head, and the SQL renders."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.db import sqlalchemy_url

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


@pytest.fixture
def config(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://waldo:secret@localhost:5432/waldo")
    return Config(str(ALEMBIC_INI))


def test_single_head(config):
    # Two heads means two branches added migrations in parallel; merge them.
    assert len(ScriptDirectory.from_config(config).get_heads()) == 1


def test_upgrade_sql_renders(config, capsys):
    command.upgrade(config, "head", sql=True)
    sql = capsys.readouterr().out
    assert "CREATE EXTENSION IF NOT EXISTS vector" in sql
    assert "CREATE TABLE photo_embeddings" in sql
    assert "CREATE TABLE matches" in sql
    assert "CREATE TABLE match_feedback" in sql
    assert "CREATE TABLE notifications" in sql
    assert "CREATE TABLE claims" in sql
    assert "CREATE TABLE audit_events" in sql
    assert "CREATE TABLE reports" in sql
    assert "CREATE TABLE app_settings" in sql
    assert "CREATE UNIQUE INDEX claims_one_accepted_per_listing" in sql
    assert "alembic_version" in sql



@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("postgresql://u:p@db:5432/waldo", "postgresql+psycopg://u:p@db:5432/waldo"),
        ("postgresql+psycopg://u:p@db/waldo", "postgresql+psycopg://u:p@db/waldo"),
    ],
)
def test_sqlalchemy_url_uses_psycopg3(given, expected):
    assert sqlalchemy_url(given) == expected
