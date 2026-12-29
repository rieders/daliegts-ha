"""Lagerorte: Favorit und „Kein Etikett“ (v0.38.31)

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-29 18:00:00

Regel: nur additive Änderungen – zwei Spalten mit Vorgabe „nein“. Idempotent.
"""
from alembic import op
import sqlalchemy as sa


revision = '0026'
down_revision = '0025'
branch_labels = None
depends_on = None


def upgrade() -> None:
    have = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("locations")}
    for name in ("favorite", "no_label"):
        if name not in have:
            op.add_column("locations", sa.Column(name, sa.Boolean(), nullable=False, server_default="0"))


def downgrade() -> None:
    for name in ("no_label", "favorite"):
        op.drop_column("locations", name)
