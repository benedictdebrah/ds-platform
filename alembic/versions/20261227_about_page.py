"""about page

Revision ID: 8c1f0a6d2b37
Revises: 005efacc84c5
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8c1f0a6d2b37"
down_revision: str | Sequence[str] | None = "005efacc84c5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("curriculum_syncs", sa.Column("about_html_url", sa.Text(), nullable=True))
    op.add_column(
        "curriculum_syncs", sa.Column("about_checksum", sa.String(length=64), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("curriculum_syncs", "about_checksum")
    op.drop_column("curriculum_syncs", "about_html_url")
