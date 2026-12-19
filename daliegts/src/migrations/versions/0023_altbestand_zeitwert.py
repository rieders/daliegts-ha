"""Artikel: Altbestand (nicht gekauft), Kennzeichnung des Zeit-/Sammlerwerts, offener Schätzvorschlag (v0.38.11)

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-19 12:00:00

Regel: nur additive Änderungen. Idempotent (Spalten, die es schon gibt, werden übersprungen).
"""
from alembic import op
import sqlalchemy as sa


revision = '0023'
down_revision = '0022'
branch_labels = None
depends_on = None

COLUMNS = [
    sa.Column('legacy_stock', sa.Boolean(), nullable=False, server_default='0'),
    sa.Column('value_meta', sa.JSON(), nullable=True),
    sa.Column('value_suggestion', sa.JSON(), nullable=True),
]


def upgrade() -> None:
    have = {c["name"] for c in sa.inspect(op.get_bind()).get_columns('items')}
    todo = [c for c in COLUMNS if c.name not in have]
    if not todo:
        return
    with op.batch_alter_table('items', schema=None) as batch_op:
        for col in todo:
            batch_op.add_column(col)


def downgrade() -> None:
    with op.batch_alter_table('items', schema=None) as batch_op:
        for col in COLUMNS:
            batch_op.drop_column(col.name)
