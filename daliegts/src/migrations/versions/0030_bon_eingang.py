"""Eingangsordner für Kassenbons (v0.38.37)

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-31 09:00:00

Regel: nur additive Änderungen – eine neue Tabelle. Idempotent.
"""
from alembic import op
import sqlalchemy as sa


revision = '0030'
down_revision = '0029'
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "receipt_inbox" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "receipt_inbox",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("digest", sa.String(length=64), nullable=False, unique=True),
        sa.Column("source", sa.String(length=12), nullable=False, server_default="foto"),
        sa.Column("status", sa.String(length=10), nullable=False, server_default="open"),
        sa.Column("data", sa.JSON(), nullable=True),
        sa.Column("error", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("notified", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
    )


def downgrade() -> None:
    op.drop_table("receipt_inbox")
