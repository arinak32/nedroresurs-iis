"""Лицензии: вид пользования, участок, ресурсы, обязательства со сроками

Revision ID: 0005
Revises: 0004
"""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("licenses", sa.Column("kind", sa.String(20), server_default="mining", nullable=False))
    op.add_column("licenses", sa.Column("area_name", sa.String(100), nullable=True))
    op.add_column("licenses", sa.Column("location", sa.String(200), nullable=True))
    op.add_column("licenses", sa.Column("resources_m3", sa.Numeric(12, 0), nullable=True))
    op.add_column("licenses", sa.Column("registered_on", sa.Date(), nullable=True))
    op.create_table(
        "license_obligations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("license_id", sa.Integer(), sa.ForeignKey("licenses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("done_on", sa.Date(), nullable=True),
    )


def downgrade():
    op.drop_table("license_obligations")
    for col in ("registered_on", "resources_m3", "location", "area_name", "kind"):
        op.drop_column("licenses", col)
