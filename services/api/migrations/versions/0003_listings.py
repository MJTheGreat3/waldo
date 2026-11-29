"""listings and their status history

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-29
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

KINDS = "('lost', 'found')"
CATEGORIES = (
    "('electronics', 'id_cards', 'keys', 'bags', 'clothing', 'accessories', 'books', 'other')"
)
STATUSES = "('draft', 'active', 'claim_pending', 'resolved', 'closed', 'hidden', 'removed')"


def upgrade() -> None:
    op.create_table(
        "listings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("title", sa.String(100), nullable=False),
        sa.Column("description", sa.String(1000), nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("area", sa.String(100), nullable=False),
        sa.Column("occurred_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("occurred_to", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(f"kind IN {KINDS}", name="listings_kind_valid"),
        sa.CheckConstraint(f"category IN {CATEGORIES}", name="listings_category_valid"),
        sa.CheckConstraint(f"status IN {STATUSES}", name="listings_status_valid"),
        sa.CheckConstraint("occurred_from <= occurred_to", name="listings_occurred_range"),
        sa.CheckConstraint("char_length(title) >= 2", name="listings_title_length"),
        sa.CheckConstraint("char_length(description) >= 10", name="listings_description_length"),
    )
    op.create_index("listings_owner_idx", "listings", ["owner_id", "created_at"])
    # Browsing reads active listings newest first.
    op.create_index("listings_status_created_idx", "listings", ["status", "created_at"])

    op.create_table(
        "listing_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "listing_id",
            sa.Uuid(),
            sa.ForeignKey("listings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "actor_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("from_status", sa.String(16), nullable=True),
        sa.Column("to_status", sa.String(16), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("listing_events_listing_idx", "listing_events", ["listing_id", "id"])


def downgrade() -> None:
    op.drop_table("listing_events")
    op.drop_table("listings")
