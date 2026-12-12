"""auth: record the client address on audit rows

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-12
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "audit_log",
        sa.Column("client_ip", sa.String(length=45), nullable=True),
        schema="auth",
    )


def downgrade() -> None:
    op.drop_column("audit_log", "client_ip", schema="auth")
