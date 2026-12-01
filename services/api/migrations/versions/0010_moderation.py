"""reports and moderation

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-01

Reports on listings (FR-022), account status for suspension (FR-023) and a
notification kind for the owner of a moderated listing (ADR-013). A partial
unique index keeps one open report per reporter and listing.
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

REASONS = "'suspicious', 'inappropriate', 'duplicate', 'incorrect', 'other'"


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
    )
    op.create_check_constraint("users_status", "users", "status IN ('active', 'suspended')")

    op.create_table(
        "reports",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "listing_id",
            sa.Uuid(),
            sa.ForeignKey("listings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "reporter_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("reason", sa.String(16), nullable=False),
        sa.Column("details", sa.String(1000), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column(
            "moderator_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("resolution", sa.String(40), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(f"reason IN ({REASONS})", name="reports_reason"),
        sa.CheckConstraint("status IN ('open', 'actioned', 'dismissed')", name="reports_status"),
    )
    op.create_index("ix_reports_open", "reports", ["status", "created_at"])
    op.create_index("ix_reports_listing", "reports", ["listing_id"])
    op.create_index(
        "reports_one_open_per_reporter",
        "reports",
        ["listing_id", "reporter_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )

    op.drop_constraint("notifications_kind", "notifications", type_="check")
    op.create_check_constraint(
        "notifications_kind",
        "notifications",
        "kind IN ('strong_match', 'claim_received', 'claim_update', 'listing_moderated')",
    )


def downgrade() -> None:
    op.execute("DELETE FROM notifications WHERE kind = 'listing_moderated'")
    op.drop_constraint("notifications_kind", "notifications", type_="check")
    op.create_check_constraint(
        "notifications_kind",
        "notifications",
        "kind IN ('strong_match', 'claim_received', 'claim_update')",
    )
    op.drop_index("reports_one_open_per_reporter", table_name="reports")
    op.drop_index("ix_reports_listing", table_name="reports")
    op.drop_index("ix_reports_open", table_name="reports")
    op.drop_table("reports")
    op.drop_constraint("users_status", "users", type_="check")
    op.drop_column("users", "status")
