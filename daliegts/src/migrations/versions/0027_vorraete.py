"""Vorräte: Lebensmittel mit MHD, Vorlauf je Ort, Tokens mit begrenztem Zweck (v0.38.32)

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-29 20:00:00

Regel: nur additive Änderungen – eine Tabelle und drei Spalten. Idempotent.
"""
from alembic import op
import sqlalchemy as sa


revision = '0027'
down_revision = '0026'
branch_labels = None
depends_on = None

COLS = (("stock_lots", "expiry_kind", 10, "mhd"), ("locations", "expiry_lead", 40, ""), ("api_tokens", "scope", 20, ""))


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    for table, name, n, default in COLS:
        if name not in {c["name"] for c in insp.get_columns(table)}:
            op.add_column(table, sa.Column(name, sa.String(length=n), nullable=False, server_default=default))
    if "food_items" not in insp.get_table_names():
        op.create_table(
            "food_items",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("item_id", sa.Integer(), sa.ForeignKey("items.id", ondelete="CASCADE"), nullable=False, unique=True),
            sa.Column("ingredient", sa.String(length=120), nullable=False, server_default="", index=True),
            sa.Column("brand", sa.String(length=120), nullable=False, server_default=""),
            sa.Column("pack_qty", sa.Float(), nullable=True),
            sa.Column("pack_unit", sa.String(length=10), nullable=False, server_default=""),
            sa.Column("off_category", sa.String(length=120), nullable=False, server_default=""),
        )


def downgrade() -> None:
    op.drop_table("food_items")
    for table, name, _n, _d in COLS:
        op.drop_column(table, name)
