"""Preisverlauf aus Kassenbons (v0.38.33)

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-29 22:00:00

Regel: nur additive Änderungen – vier neue Tabellen. Idempotent.
"""
from alembic import op
import sqlalchemy as sa


revision = '0028'
down_revision = '0027'
branch_labels = None
depends_on = None


def _s(name, n, default=""):
    return sa.Column(name, sa.String(length=n), nullable=False, server_default=default)


def _f(name):
    return sa.Column(name, sa.Float(), nullable=True)


def upgrade() -> None:
    have = sa.inspect(op.get_bind()).get_table_names()
    if "receipts" not in have:
        op.create_table("receipts", sa.Column("id", sa.Integer(), primary_key=True), _s("shop", 80), _s("source", 12, "foto"), sa.Column("ext_id", sa.String(length=120), nullable=True, unique=True),
                        sa.Column("date", sa.Date(), nullable=False, index=True), _f("total"), sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
                        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True))
    if "receipt_lines" not in have:
        op.create_table("receipt_lines", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("receipt_id", sa.Integer(), sa.ForeignKey("receipts.id", ondelete="CASCADE"), nullable=False, index=True),
                        sa.Column("position", sa.Integer(), nullable=False, server_default="0"), _s("text", 200), sa.Column("qty", sa.Float(), nullable=False, server_default="1"), _s("unit", 10, "Stk"),
                        sa.Column("unit_price", sa.Float(), nullable=False, server_default="0"), sa.Column("discount", sa.Float(), nullable=False, server_default="0"),
                        _s("status", 10, "open"), sa.Column("item_id", sa.Integer(), sa.ForeignKey("items.id", ondelete="SET NULL"), nullable=True, index=True),
                        sa.Column("stocked", sa.Boolean(), nullable=False, server_default="0"))
    if "receipt_maps" not in have:
        op.create_table("receipt_maps", sa.Column("id", sa.Integer(), primary_key=True), _s("shop_key", 80), _s("text_key", 200),
                        sa.Column("item_id", sa.Integer(), sa.ForeignKey("items.id", ondelete="CASCADE"), nullable=True), sa.UniqueConstraint("shop_key", "text_key"))
    if "price_points" not in have:
        op.create_table("price_points", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("item_id", sa.Integer(), sa.ForeignKey("items.id", ondelete="CASCADE"), nullable=False, index=True),
                        sa.Column("line_id", sa.Integer(), sa.ForeignKey("receipt_lines.id", ondelete="CASCADE"), nullable=True, unique=True), sa.Column("date", sa.Date(), nullable=False, index=True),
                        _s("shop", 80), sa.Column("price", sa.Float(), nullable=False), sa.Column("qty", sa.Float(), nullable=False, server_default="1"), _s("unit", 10, "Stk"),
                        sa.Column("base_price", sa.Float(), nullable=False), _s("base_unit", 10, "Stk"), sa.Column("promo", sa.Boolean(), nullable=False, server_default="0"), _s("source", 12, "manuell"))


def downgrade() -> None:
    for t in ("price_points", "receipt_maps", "receipt_lines", "receipts"):
        op.drop_table(t)
