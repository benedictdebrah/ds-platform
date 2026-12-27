"""email links

Revision ID: 3b7de2915c40
Revises: 8c1f0a6d2b37
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3b7de2915c40"
down_revision: str | Sequence[str] | None = "8c1f0a6d2b37"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True)
    )
    # Accounts without a password were created from an address that GitHub had verified.
    op.execute("UPDATE users SET email_verified_at = created_at WHERE hashed_password IS NULL")
    op.create_table(
        "email_links",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "purpose",
            sa.Enum(
                "reset_password",
                "verify_email",
                name=op.f("ck_email_links_purpose_valid"),
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_email_links_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_links")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_email_links_token_hash")),
    )
    op.create_index(op.f("ix_email_links_user_id"), "email_links", ["user_id"])


def downgrade() -> None:
    op.drop_table("email_links")
    op.drop_column("users", "email_verified_at")
