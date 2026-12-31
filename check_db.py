import models
import store
from database import Base, SessionLocal, engine

Base.metadata.create_all(bind=engine)


def fake_vector(hot: int) -> list[float]:
    vec = [0.0] * models.EMBED_DIM
    vec[hot] = 1.0
    return vec


db = SessionLocal()
try:
    doc = store.add_document(
        db,
        user_id="test",
        title="test.txt",
        body="three short test chunks",
        chunks=["about trains", "about salary", "about cats"],
        vectors=[fake_vector(0), fake_vector(1), fake_vector(2)],
    )
    print("saved document", doc.id)

    query = fake_vector(1)
    for chunk, score in store.search(db, query_vec=query, user_id="test", k=2):
        print(f"chunk {chunk.id}: {chunk.content!r}  similarity={score:.2f}")

    doc_id = doc.id
    db.delete(doc)
    db.commit()
    left = db.query(models.Chunk).filter(models.Chunk.document_id == doc_id).count()
    print("chunks left for that document:", left)
finally:
    db.close()