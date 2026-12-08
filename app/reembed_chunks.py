"""Fill document_chunks.embedding where it is NULL, from the chunk text.

Run after the migration that resized the embedding column:
    python -m app.reembed_chunks

Safe to run again: it only touches chunks that still have no embedding.
"""
from sqlalchemy import func, select, update

from app.database import SessionLocal
from app.models import DocumentChunk
from app.services.embedding_service import EMBEDDING_MODEL, generate_embeddings

BATCH_SIZE = 50


def main() -> None:
    with SessionLocal() as db:
        total = db.scalar(
            select(func.count()).where(DocumentChunk.embedding.is_(None))
        )
        print(f"[REEMBED] {total} chunks without embedding, model {EMBEDDING_MODEL}")

        done = 0
        while True:
            rows = db.execute(
                select(DocumentChunk.id, DocumentChunk.content)
                .where(DocumentChunk.embedding.is_(None))
                .order_by(DocumentChunk.id)
                .limit(BATCH_SIZE)
            ).all()

            if not rows:
                break

            vectors = generate_embeddings([row.content for row in rows])

            for row, vector in zip(rows, vectors):
                db.execute(
                    update(DocumentChunk)
                    .where(DocumentChunk.id == row.id)
                    .values(embedding=vector)
                )

            db.commit()
            done += len(rows)
            print(f"[REEMBED] {done}/{total}")

    print("[REEMBED] Done")


if __name__ == "__main__":
    main()
