"""Artikel: Herkunft des Produktbilds (Shop + Produktlink) bei Übernahme über die Info-Provider (v0.38.3)

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-15 12:00:00

Regel: nur additive Änderungen. Idempotent (Spalten, die es schon gibt, werden übersprungen).
"""
from alembic import op
import sqlalchemy as sa


revision = '0021'
down_revision = '0020'
branch_labels = None
depends_on = None


def upgrade() -> None:
    have = {c["name"] for c in sa.inspect(op.get_bind()).get_columns('items')}
    if 'image_origin' in have:
        return
    with op.batch_alter_table('items', schema=None) as batch_op:
        batch_op.add_column(sa.Column('image_origin', sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('items', schema=None) as batch_op:
        batch_op.drop_column('image_origin')
