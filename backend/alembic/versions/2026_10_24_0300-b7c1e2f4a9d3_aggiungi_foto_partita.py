"""Aggiungi tabella foto_partita (sessione live)

Revision ID: b7c1e2f4a9d3
Revises: 9d0e9a878ca9
Create Date: 2026-10-24 03:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'b7c1e2f4a9d3'
down_revision: str | None = '9d0e9a878ca9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('foto_partita',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('partita_id', sa.String(length=36), nullable=False),
    sa.Column('ts_scatto', sa.DateTime(timezone=True), nullable=False),
    sa.Column('tipo', sa.String(length=20), nullable=False),
    sa.Column('file_path', sa.String(length=500), nullable=False),
    sa.Column('dimensione_byte', sa.Integer(), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('data_ricezione', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['partita_id'], ['partita.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('foto_partita', schema=None) as batch_op:
        batch_op.create_index('ix_foto_partita_ts', ['partita_id', 'ts_scatto'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('foto_partita', schema=None) as batch_op:
        batch_op.drop_index('ix_foto_partita_ts')
    op.drop_table('foto_partita')
