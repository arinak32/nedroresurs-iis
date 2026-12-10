"""Одна лицензия (участок недр) — несколько карьеров: ссылка на лицензию переносится в карьер

Revision ID: 0006
Revises: 0005
"""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("quarries", sa.Column("license_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_quarries_license", "quarries", "licenses", ["license_id"], ["id"], ondelete="SET NULL")
    op.execute("UPDATE quarries q SET license_id = l.id FROM licenses l WHERE l.quarry_id = q.id")
    # демо-данные: участки «Лесозавод-3» и «Объездной-2» включают по два карьера, условные лицензии №3 и №4 не нужны
    op.execute("""
        UPDATE quarries SET license_id = (SELECT id FROM licenses WHERE number = 'БРН 034753 ТП')
        WHERE name IN ('Карьер №1', 'Карьер №2') AND EXISTS (SELECT 1 FROM licenses WHERE number = 'БРН 034753 ТП');
        UPDATE quarries SET license_id = (SELECT id FROM licenses WHERE number = 'БРН 034754 ТП')
        WHERE name IN ('Карьер №3', 'Карьер №4') AND EXISTS (SELECT 1 FROM licenses WHERE number = 'БРН 034754 ТП');
        DELETE FROM license_obligations WHERE license_id IN
            (SELECT id FROM licenses WHERE number IN ('БРН 0003 ТЭ', 'БРН 0004 ТЭ')
             AND id NOT IN (SELECT license_id FROM quarries WHERE license_id IS NOT NULL));
        DELETE FROM licenses WHERE number IN ('БРН 0003 ТЭ', 'БРН 0004 ТЭ')
            AND id NOT IN (SELECT license_id FROM quarries WHERE license_id IS NOT NULL);
    """)
    op.drop_column("licenses", "quarry_id")


def downgrade():
    op.add_column("licenses", sa.Column("quarry_id", sa.Integer(), nullable=True))
    op.execute("UPDATE licenses l SET quarry_id = (SELECT min(id) FROM quarries q WHERE q.license_id = l.id)")
    op.execute("DELETE FROM license_obligations WHERE license_id IN (SELECT id FROM licenses WHERE quarry_id IS NULL)")
    op.execute("DELETE FROM licenses WHERE quarry_id IS NULL")
    op.alter_column("licenses", "quarry_id", nullable=False)
    op.create_foreign_key("licenses_quarry_id_fkey", "licenses", "quarries", ["quarry_id"], ["id"])
    op.drop_constraint("fk_quarries_license", "quarries", type_="foreignkey")
    op.drop_column("quarries", "license_id")
