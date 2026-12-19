from sqlalchemy.orm import Session

import models

def add_document(db: Session, filename: str, chunks: list[str], vectors:list[list[float]])-> models.Document:
    if len(chunks) != len(vectors):
        raise ValueError("each chunk needs exactly one vector")

    doc = models.Document(filename=filename)
    db.add(doc)
    db.flush()  # sends the INSERT now, so doc.id gets its number

    for i, (chunk_text, vec) in enumerate(zip(chunks, vectors)):
        db.add(models.Chunk(document_id=doc.id, position=i,
                            content=chunk_text, embedding=vec))

    db.commit()
    db.refresh(doc)
    return doc

def search(db: Session, query_vec: list[float], k: int = 3):
    distance = models.Chunk.embedding.cosine_distance(query_vec)
    rows = (
        db.query(models.Chunk, distance.label("distance"))
        .order_by(distance)
        .limit(k)
        .all()
    )
    return [(chunk, 1 - dist) for chunk, dist in rows]