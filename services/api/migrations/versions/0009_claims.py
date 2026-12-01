"""claims and audit trail

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-01

Claims (FR-018 to FR-021, ADR-012) with their private message thread, and the
audit trail (FR-024). Two partial unique indexes enforce the lifecycle where a
race could break it: a user has at most one open claim on a listing, and a
listing has at most one accepted claim. Notifications gain a claim link and two
claim kinds.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

STATUSES = "'pending', 'info_requested', 'accepted', 'rejected', 'withdrawn', 'resolved', 'closed'"
OPEN = "status IN ('pending', 'info_requested', 'accepted')"


def upgrade() -> None:
    op.create_table(
        "claims",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "listing_id",
            sa.Uuid(),
            sa.ForeignKey("listings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "claimant_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "match_id", sa.Uuid(), sa.ForeignKey("matches.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("proof", sa.String(2000), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(f"status IN ({STATUSES})", name="claims_status"),
        sa.CheckConstraint("char_length(proof) >= 20", name="claims_proof_length"),
    )
    op.create_index("ix_claims_listing", "claims", ["listing_id", "created_at"])
    op.create_index("ix_claims_claimant", "claims", ["claimant_id", "created_at"])
    op.create_index(
        "claims_one_open_per_claimant",
        "claims",
        ["listing_id", "claimant_id"],
        unique=True,
        postgresql_where=sa.text(OPEN),
    )
    op.create_index(
        "claims_one_accepted_per_listing",
        "claims",
        ["listing_id"],
        unique=True,
        postgresql_where=sa.text("status = 'accepted'"),
    )

    op.create_table(
        "claim_messages",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "claim_id", sa.Uuid(), sa.ForeignKey("claims.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "author_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("body", sa.String(2000), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("char_length(body) >= 1", name="claim_messages_body"),
    )
    op.create_index("ix_claim_messages_claim", "claim_messages", ["claim_id", "id"])

    op.create_table(
        "audit_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "actor_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("target_type", sa.String(16), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column(
            "details",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_audit_events_target", "audit_events", ["target_type", "target_id"])
    op.create_index("ix_audit_events_created", "audit_events", ["created_at"])

    op.add_column(
        "notifications",
        sa.Column(
            "claim_id", sa.Uuid(), sa.ForeignKey("claims.id", ondelete="CASCADE"), nullable=True
        ),
    )
    op.drop_constraint("notifications_kind", "notifications", type_="check")
    op.create_check_constraint(
        "notifications_kind",
        "notifications",
        "kind IN ('strong_match', 'claim_received', 'claim_update')",
    )


def downgrade() -> None:
    op.execute("DELETE FROM notifications WHERE kind <> 'strong_match'")
    op.drop_constraint("notifications_kind", "notifications", type_="check")
    op.create_check_constraint("notifications_kind", "notifications", "kind IN ('strong_match')")
    op.drop_column("notifications", "claim_id")
    op.drop_index("ix_audit_events_created", table_name="audit_events")
    op.drop_index("ix_audit_events_target", table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_index("ix_claim_messages_claim", table_name="claim_messages")
    op.drop_table("claim_messages")
    op.drop_index("claims_one_accepted_per_listing", table_name="claims")
    op.drop_index("claims_one_open_per_claimant", table_name="claims")
    op.drop_index("ix_claims_claimant", table_name="claims")
    op.drop_index("ix_claims_listing", table_name="claims")
    op.drop_table("claims")
