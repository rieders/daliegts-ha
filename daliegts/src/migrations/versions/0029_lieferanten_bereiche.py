"""Lieferanten nach Bereich, Läden für Lebensmittel (v0.38.35)

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-29 23:00:00

Regel: nur additive Änderungen – eine Spalte am Lieferanten, drei an der Bezugsquelle. Idempotent. Eingeordnet wird beim Start (services/suppliers.py).
"""
from alembic import op
import sqlalchemy as sa


revision = '0029'
down_revision = '0028'
branch_labels = None
depends_on = None

NEW = (("suppliers", "areas", lambda: sa.Column("areas", sa.String(length=80), nullable=False, server_default="")),
       ("supplier_parts", "branch", lambda: sa.Column("branch", sa.String(length=80), nullable=False, server_default="")),
       ("supplier_parts", "size_qty", lambda: sa.Column("size_qty", sa.Float(), nullable=True)),
       ("supplier_parts", "size_unit", lambda: sa.Column("size_unit", sa.String(length=10), nullable=False, server_default="")))


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    for table, name, col in NEW:
        if name not in {c["name"] for c in insp.get_columns(table)}:
            op.add_column(table, col())


def downgrade() -> None:
    for table, name, _ in reversed(NEW):
        op.drop_column(table, name)
