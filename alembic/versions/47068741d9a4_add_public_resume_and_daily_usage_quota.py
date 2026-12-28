"""add_public_resume_and_daily_usage_quota

Revision ID: 47068741d9a4
Revises: ecb35d47a306
Create Date: 2026-12-26 14:19:49.645722

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "47068741d9a4"
down_revision: str | Sequence[str] | None = "ecb35d47a306"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("candidate_profile", sa.Column("public_resume_text", sa.Text(), nullable=True))
    op.create_table(
        "daily_usage_quota",
        sa.Column("usage_date", sa.Date(), nullable=False),
        sa.Column("used_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "used_count >= 0",
            name=op.f("ck_daily_usage_quota_non_negative_used_count"),
        ),
        sa.PrimaryKeyConstraint("usage_date", name=op.f("pk_daily_usage_quota")),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("daily_usage_quota")
    op.drop_column("candidate_profile", "public_resume_text")
