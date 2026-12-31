from sqlalchemy.orm import Session

import models

def add_document(db: Session, user_id: str, title: str, body: str,
                 chunks: list[str], vectors: list[list[float]]) -> models.Document:
    if len(chunks) != len(vectors):
        raise ValueError("each chunk needs exactly one vector")

    doc = models.Document(user_id=user_id, title=title, body=body)
    db.add(doc)
    db.flush()  # sends the INSERT now, so doc.id gets its number

    for i, (chunk_text, vec) in enumerate(zip(chunks, vectors)):
        db.add(models.Chunk(document_id=doc.id, position=i,
                            content=chunk_text, embedding=vec))

    db.commit()
    db.refresh(doc)
    return doc

def search(db: Session, query_vec: list[float], user_id: str, k: int = 3):
    distance = models.Chunk.embedding.cosine_distance(query_vec)
    rows = (
        db.query(models.Chunk, distance.label("distance"))
        .join(models.Document, models.Document.id == models.Chunk.document_id)
        .filter(models.Document.user_id == user_id)
        .order_by(distance)
        .limit(k)
        .all()
    )
    return [(chunk, 1 - dist) for chunk, dist in rows]

def get_document(db: Session, doc_id: int):
    return db.query(models.Document).filter(models.Document.id == doc_id).first()


def chunk_ids_of(db: Session, doc_id: int) -> list[int]:
    rows = (
        db.query(models.Chunk.id)
        .filter(models.Chunk.document_id == doc_id)
        .order_by(models.Chunk.position)
        .all()
    )
    return [row.id for row in rows]

def has_chunks(db: Session, user_id: str) -> bool:
    return (
        db.query(models.Chunk.id)
        .join(models.Document, models.Document.id == models.Chunk.document_id)
        .filter(models.Document.user_id == user_id)
        .first()
    ) is not None


def delete_document(db: Session, doc_id: int) -> dict:
    chunk_ids = chunk_ids_of(db, doc_id)

    db.query(models.Document).filter(models.Document.id == doc_id).delete(
        synchronize_session=False)
    db.commit()

    chunks_left = (
        db.query(models.Chunk.id)
        .filter(models.Chunk.document_id == doc_id)
        .count()
    )
    return {
        "chunks_deleted": len(chunk_ids),
        "chunk_ids": chunk_ids,
        "chunks_left": chunks_left,
    }