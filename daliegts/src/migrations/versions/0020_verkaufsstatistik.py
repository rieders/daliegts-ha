"""Tonträger: Discogs-Verkaufsstatistik (von Hand eingefügt) als Reserve für den Marktwert (v0.37.5)

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-13 18:00:00

Regel: nur additive Änderungen. Idempotent (Spalten, die es schon gibt, werden übersprungen).
"""
from alembic import op
import sqlalchemy as sa


revision = '0020'
down_revision = '0019'
branch_labels = None
depends_on = None

COLUMNS = [
    ('sales_low', sa.Float(), {}),
    ('sales_median', sa.Float(), {}),
    ('sales_high', sa.Float(), {}),
    ('sales_currency', sa.String(length=3), {'nullable': False, 'server_default': 'EUR'}),
    ('sales_last_sold', sa.Date(), {}),
    ('sales_updated_at', sa.DateTime(), {}),
]


def upgrade() -> None:
    have = {c["name"] for c in sa.inspect(op.get_bind()).get_columns('media_records')}
    todo = [(n, t, kw) for n, t, kw in COLUMNS if n not in have]
    if not todo:
        return
    with op.batch_alter_table('media_records', schema=None) as batch_op:
        for name, typ, kw in todo:
            batch_op.add_column(sa.Column(name, typ, nullable=kw.get('nullable', True), server_default=kw.get('server_default')))


def downgrade() -> None:
    with op.batch_alter_table('media_records', schema=None) as batch_op:
        for name, _t, _kw in reversed(COLUMNS):
            batch_op.drop_column(name)
