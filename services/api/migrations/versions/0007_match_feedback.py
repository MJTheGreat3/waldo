"""match feedback

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-30

One verdict per owner per match (FR-016). The verdicts are also the labels for
tuning the match weights and thresholds (ADR-007), so the worker keeps any
match that has feedback when it removes stale ones.
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "match_feedback",
        sa.Column(
            "match_id",
            sa.Uuid(),
            sa.ForeignKey("matches.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("verdict", sa.String(16), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "verdict IN ('helpful', 'not_helpful', 'confirmed')", name="match_feedback_verdict"
        ),
    )


def downgrade() -> None:
    op.drop_table("match_feedback")
