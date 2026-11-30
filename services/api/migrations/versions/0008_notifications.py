"""notifications

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-30

In-app notifications (FR-017). The worker writes one per owner when a match first
reaches the high band; the unique key makes that once per match, however often
the job runs. A notification names only the owner's own listing, so it never
shows anything about a listing that stops being public later.
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notifications",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column(
            "listing_id",
            sa.Uuid(),
            sa.ForeignKey("listings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "match_id", sa.Uuid(), sa.ForeignKey("matches.id", ondelete="CASCADE"), nullable=True
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("user_id", "kind", "match_id", name="notifications_once"),
        sa.CheckConstraint("kind IN ('strong_match')", name="notifications_kind"),
    )
    op.create_index("ix_notifications_user", "notifications", ["user_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_notifications_user", table_name="notifications")
    op.drop_table("notifications")
