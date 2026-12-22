"""stg: carry the OBX-2 value type so DQA can flag malformed numerics

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-22
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "lab_result",
        sa.Column("value_type", sa.String(length=8), nullable=True),
        schema="stg",
    )


def downgrade() -> None:
    op.drop_column("lab_result", "value_type", schema="stg")
