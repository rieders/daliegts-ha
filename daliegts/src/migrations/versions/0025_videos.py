"""Sammlung: Videos (DVD, Blu-ray, VHS …) (v0.38.27)

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-29 12:00:00

Regel: nur additive Änderungen – eine neue Tabelle, nichts Vorhandenes wird angefasst. Idempotent.
"""
from alembic import op
import sqlalchemy as sa


revision = '0025'
down_revision = '0024'
branch_labels = None
depends_on = None


def _s(name: str, n: int, default: str = '') -> sa.Column:
    return sa.Column(name, sa.String(length=n), nullable=False, server_default=default)


def upgrade() -> None:
    if "video_records" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        'video_records',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('item_id', sa.Integer(), sa.ForeignKey('items.id', ondelete='CASCADE'), nullable=False, unique=True),
        _s('title', 300), _s('title_sort', 300), _s('original_title', 300),
        sa.Column('year', sa.Integer(), nullable=True),
        _s('director', 300), _s('actors', 500), _s('genre', 120),
        sa.Column('runtime', sa.Integer(), nullable=True),
        _s('fsk', 10), _s('studio', 200), _s('region', 40), _s('languages', 200), _s('subtitles', 200), _s('aspect_ratio', 60),
        sa.Column('discs', sa.Integer(), nullable=True),
        _s('edition', 120), _s('series', 200), _s('season', 20), _s('episode', 60),
        _s('medium', 20, 'DVD'), _s('condition', 40),
        sa.Column('tmdb_id', sa.String(length=20), nullable=True),
        _s('tmdb_type', 5),
        sa.Column('digitized', sa.Boolean(), nullable=False, server_default='0'),
        _s('digitized_path', 500),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
    )
    op.create_index('ix_video_records_title_sort', 'video_records', ['title_sort'])
    op.create_index('ix_video_records_tmdb_id', 'video_records', ['tmdb_id'])


def downgrade() -> None:
    op.drop_table('video_records')
