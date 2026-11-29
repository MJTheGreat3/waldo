"""listing photos

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-29
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "listing_photos",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "listing_id",
            sa.Uuid(),
            sa.ForeignKey("listings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("width > 0 AND height > 0", name="listing_photos_dimensions"),
        sa.CheckConstraint("size_bytes > 0", name="listing_photos_size"),
    )
    op.create_index("ix_listing_photos_listing", "listing_photos", ["listing_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_listing_photos_listing", table_name="listing_photos")
    op.drop_table("listing_photos")
