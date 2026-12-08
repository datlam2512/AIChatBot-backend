"""resize document_chunks.embedding to 1024 for bge-m3

Chunk text is kept; old 768-dimension vectors cannot be converted,
so they are cleared to NULL. Run `python -m app.reembed_chunks`
afterwards to fill them with the new embedding model.

Revision ID: a7c3e1f40b21
Revises: 11d53ad265dd
Create Date: 2026-12-08

"""
from typing import Sequence, Union

from alembic import op


revision: str = "a7c3e1f40b21"
down_revision: Union[str, Sequence[str], None] = "11d53ad265dd"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _resize(dimensions: int) -> None:
    # pgvector lives in "extensions" on Supabase and in "public" locally.
    op.execute(f"""
        DO $$
        DECLARE vector_schema text;
        BEGIN
            SELECT n.nspname INTO vector_schema
            FROM pg_type t
            JOIN pg_namespace n ON n.oid = t.typnamespace
            WHERE t.typname = 'vector'
            LIMIT 1;

            ALTER TABLE document_chunks
                ALTER COLUMN embedding DROP NOT NULL;

            EXECUTE format(
                'ALTER TABLE document_chunks '
                'ALTER COLUMN embedding TYPE %I.vector({dimensions}) USING NULL',
                vector_schema
            );
        END $$;
    """)


def upgrade() -> None:
    _resize(1024)


def downgrade() -> None:
    # Vectors are cleared again: re-embed with a 768-dimension model.
    _resize(768)
