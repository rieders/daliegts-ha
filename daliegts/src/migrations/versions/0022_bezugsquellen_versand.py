"""Bezugsquellen: Hersteller-Nr., Lieferstatus, „gleichwertig“; Lieferanten: Mindermengenzuschlag, Lieferzeit, „bitte prüfen“ (v0.38.5)

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-16 12:00:00

Regel: nur additive Änderungen. Idempotent (Spalten, die es schon gibt, werden übersprungen).
"""
from alembic import op
import sqlalchemy as sa


revision = '0022'
down_revision = '0021'
branch_labels = None
depends_on = None

COLUMNS = {
    'supplier_parts': [
        sa.Column('mpn', sa.String(length=120), nullable=False, server_default=''),
        sa.Column('availability', sa.String(length=120), nullable=False, server_default=''),
        sa.Column('equivalent', sa.Boolean(), nullable=False, server_default='0'),
    ],
    'suppliers': [
        sa.Column('small_order_fee', sa.Float(), nullable=True),
        sa.Column('small_order_below', sa.Float(), nullable=True),
        sa.Column('delivery_time', sa.String(length=60), nullable=False, server_default=''),
        sa.Column('shipping_unchecked', sa.Boolean(), nullable=False, server_default='0'),
    ],
}


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    for table, cols in COLUMNS.items():
        have = {c["name"] for c in insp.get_columns(table)}
        todo = [c for c in cols if c.name not in have]
        if not todo:
            continue
        with op.batch_alter_table(table, schema=None) as batch_op:
            for c in todo:
                batch_op.add_column(c)


def downgrade() -> None:
    for table, cols in COLUMNS.items():
        with op.batch_alter_table(table, schema=None) as batch_op:
            for c in cols:
                batch_op.drop_column(c.name)
