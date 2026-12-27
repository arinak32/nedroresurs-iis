"""План рейсов: алгоритм, объём и сравнение с базовым вариантом

Revision ID: 0008
Revises: 0007
"""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("route_plans", sa.Column("algorithm", sa.String(20), nullable=True))
    op.add_column("route_plans", sa.Column("stats_json", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("route_plans", "stats_json")
    op.drop_column("route_plans", "algorithm")
