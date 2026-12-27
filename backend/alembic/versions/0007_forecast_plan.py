"""Прогноз: дата утверждения, рекомендуемая добыча по карьерам

Revision ID: 0007
Revises: 0006
"""
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("forecasts", sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "plan_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("forecast_id", sa.Integer(), sa.ForeignKey("forecasts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("quarry_id", sa.Integer(), sa.ForeignKey("quarries.id"), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("volume_m3", sa.Numeric(12, 2), nullable=False),
    )


def downgrade():
    op.drop_table("plan_items")
    op.drop_column("forecasts", "approved_at")
