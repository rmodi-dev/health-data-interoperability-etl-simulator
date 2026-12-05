"""auth: oidc identity link table

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "oidc_identity",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("subject", sa.String(length=128), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["auth.app_user.id"],
            name="fk_oidc_identity_user_id_app_user",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_oidc_identity"),
        sa.UniqueConstraint("provider", "subject", name="uq_oidc_identity_provider_subject"),
        schema="auth",
    )
    op.create_index(
        "ix_oidc_identity_user_id", "oidc_identity", ["user_id"], unique=False, schema="auth"
    )


def downgrade() -> None:
    op.drop_index("ix_oidc_identity_user_id", table_name="oidc_identity", schema="auth")
    op.drop_table("oidc_identity", schema="auth")
