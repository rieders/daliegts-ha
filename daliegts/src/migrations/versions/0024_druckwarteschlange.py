"""Druckwarteschlange für Etiketten; Bestands-Etikett mit Menge und Fach (v0.38.20)

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-28 12:00:00

Regel: nur additive Änderungen. Idempotent.
Die bisherige Standardvorlage für Bestände zeigte das Fach nicht. Ist sie noch unverändert der Standard, kommt eine
zweite Vorlage „Bestand – Menge und Fach 55×16“ dazu und wird Standard; die alte bleibt auswählbar.
"""
import json

from alembic import op
import sqlalchemy as sa


revision = '0024'
down_revision = '0023'
branch_labels = None
depends_on = None

OLD_LINES = [("name", "m", True), ("qty", "m", False), ("batch", "s", False), ("code", "s", False)]
NEW_LINES = [("name", "m", True), ("qty_batch", "m", False), ("location", "s", False), ("code", "s", False)]
NEW_NAME = "Bestand – Menge und Fach 55×16"


def upgrade() -> None:
    bind = op.get_bind()
    if "label_queue" not in sa.inspect(bind).get_table_names():
        op.create_table(
            'label_queue',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('kind', sa.String(length=12), nullable=False),
            sa.Column('ref_id', sa.Integer(), nullable=False),
            sa.Column('template_id', sa.Integer(), nullable=True),
            sa.Column('copies', sa.Integer(), nullable=False, server_default='1'),
            sa.Column('reason', sa.String(length=300), nullable=False, server_default=''),
            sa.Column('user_id', sa.Integer(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=False),
        )
        op.create_index('ix_label_queue_ref', 'label_queue', ['kind', 'ref_id'])
    rows = bind.execute(sa.text("SELECT id, name, lines, media, symbology, code_pos FROM label_templates WHERE kind = 'lot' AND is_default = 1")).fetchall()
    if len(rows) != 1:
        return
    t = rows[0]
    lines = json.loads(t.lines) if isinstance(t.lines, str) else (t.lines or [])
    plain = [(x.get("f"), x.get("size"), bool(x.get("bold"))) for x in lines if not x.get("text")]
    if (t.media, t.symbology, t.code_pos) != ("brother55x16", "qr", "left") or plain != OLD_LINES or len(lines) != len(OLD_LINES):
        return  # selbst gestaltet: nicht anfassen
    bind.execute(sa.text("UPDATE label_templates SET is_default = 0 WHERE id = :i"), {"i": t.id})
    bind.execute(sa.text("INSERT INTO label_templates (name, kind, media, width_mm, height_mm, symbology, code_pos, lines, is_default, created_at) "
                         "VALUES (:n, 'lot', 'brother55x16', 55, 16, 'qr', 'left', :l, 1, CURRENT_TIMESTAMP)"),
                 {"n": NEW_NAME, "l": json.dumps([{"f": f, "size": s, "bold": b, "text": ""} for f, s, b in NEW_LINES])})


def downgrade() -> None:
    op.drop_table('label_queue')
