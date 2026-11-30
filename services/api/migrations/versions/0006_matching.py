"""photo embeddings and matches

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-30

The worker writes both tables (services/worker/app/matching.py); the api reads
matches. Embeddings are keyed by model version, so a new model's vectors sit
beside the old ones until every photo is re-embedded, and are never compared
with them. The vector column has no fixed size for the same reason. Ranking
scans the candidates exactly; an approximate index is not worth it below
tens of thousands of photos.
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE photo_embeddings (
            photo_id uuid NOT NULL REFERENCES listing_photos (id) ON DELETE CASCADE,
            model_version varchar(40) NOT NULL,
            embedding vector NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (photo_id, model_version)
        )
        """
    )
    op.create_table(
        "matches",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "lost_listing_id",
            sa.Uuid(),
            sa.ForeignKey("listings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "found_listing_id",
            sa.Uuid(),
            sa.ForeignKey("listings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # Each signal is 0..1; score is their weighted sum (SRS 7.3).
        sa.Column("visual_score", sa.Float(), nullable=False),
        sa.Column("category_score", sa.Float(), nullable=False),
        sa.Column("area_score", sa.Float(), nullable=False),
        sa.Column("time_score", sa.Float(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("band", sa.String(8), nullable=False),
        sa.Column("model_version", sa.String(40), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        # One row per pair, so a retried or repeated job updates it instead of adding one.
        sa.UniqueConstraint("lost_listing_id", "found_listing_id", name="matches_pair"),
        sa.CheckConstraint("band IN ('high', 'medium', 'low')", name="matches_band"),
        sa.CheckConstraint("score >= 0 AND score <= 1", name="matches_score"),
    )
    op.create_index("ix_matches_found", "matches", ["found_listing_id"])


def downgrade() -> None:
    op.drop_index("ix_matches_found", table_name="matches")
    op.drop_table("matches")
    op.execute("DROP TABLE photo_embeddings")
