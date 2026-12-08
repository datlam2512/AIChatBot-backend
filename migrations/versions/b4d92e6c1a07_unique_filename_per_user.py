"""make document filenames unique per user, not across all users

Revision ID: b4d92e6c1a07
Revises: a7c3e1f40b21
Create Date: 2026-12-08

"""
from typing import Sequence, Union

from alembic import op


revision: str = "b4d92e6c1a07"
down_revision: Union[str, Sequence[str], None] = "a7c3e1f40b21"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_documents_filename_normalized")
    op.execute(
        "CREATE UNIQUE INDEX uq_documents_user_filename_normalized "
        "ON documents (user_id, lower(trim(filename)))"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_documents_user_filename_normalized")
    op.execute(
        "CREATE UNIQUE INDEX uq_documents_filename_normalized "
        "ON documents (lower(trim(filename)))"
    )
