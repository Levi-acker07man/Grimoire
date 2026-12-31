import httpx
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

import cleaner
import models
import store
from database import Base, engine, get_db

Base.metadata.create_all(bind=engine)

app = FastAPI()

LLAMA_URL = "http://localhost:8080/v1/chat/completions"
OLLAMA_URL = "http://localhost:11434/api/embed"
EMBED_MODEL = "nomic-embed-text"


class Question(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    user_id: str = Field(min_length=1)
    question: str = Field(min_length=1)


class DocumentIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    user_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    text: str = Field(min_length=1)


def get_own_document(db, doc_id, user_id):
    doc = store.get_document(db, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail=f"Document {doc_id} not found")
    if doc.user_id != user_id:
        raise HTTPException(status_code=403,
                            detail="Only the owner can use this document")
    return doc


def chunk_text(text, size=500, overlap=50):
    pieces = []
    start = 0
    while start < len(text):
        end = start + size
        pieces.append(text[start:end])
        if end >= len(text):
            break
        start = end - overlap
    return pieces


async def embed(texts):
    body = {"model": EMBED_MODEL, "input": texts}
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            r = await client.post(OLLAMA_URL, json=body)
    except httpx.ConnectError:
        raise HTTPException(status_code=503,
                            detail="Embedding server (Ollama) is not running")
    return r.json()["embeddings"]


def build_prompt(question, top):
    context = "\n\n".join(f"[{chunk.id}] {chunk.content}" for chunk, _ in top)
    return (
        "Answer the question using ONLY the context below.\n"
        "If the answer is not in the context, reply exactly: I don't know. Write nothing else.\n"
        "If you do answer, end with: Sources: followed by the chunk ids you used.\n\n"
        f"Context:\n{context}\n\n"
        f"Question: {question}"
    )


@app.post("/documents", status_code=201)
async def create_document(doc: DocumentIn, db: Session = Depends(get_db)):
    pieces = chunk_text(doc.text)
    vectors = await embed(["search_document: " + p for p in pieces])
    new_doc = store.add_document(db, doc.user_id, doc.title, doc.text,
                                 pieces, vectors)
    return {
        "doc_id": new_doc.id,
        "chunk_ids": store.chunk_ids_of(db, new_doc.id),
        "dims": len(vectors[0]),
    }


@app.get("/documents/{doc_id}")
def get_document(doc_id: int, user_id: str, db: Session = Depends(get_db)):
    doc = get_own_document(db, doc_id, user_id)
    return {
        "document": {"id": doc.id, "user_id": doc.user_id, "title": doc.title,
                     "text": doc.body, "created_at": doc.created_at},
        "chunk_ids": store.chunk_ids_of(db, doc_id),
    }


@app.post("/search")
async def search_chunks(q: Question, db: Session = Depends(get_db)):
    if not store.has_chunks(db, q.user_id):
        raise HTTPException(status_code=404,
                            detail="No documents yet. POST /documents first.")
    query_vector = (await embed(["search_query: " + q.question]))[0]
    top = store.search(db, query_vec=query_vector, user_id=q.user_id, k=3)
    return {
        "question": q.question,
        "results": [
            {"chunk_id": c.id, "doc_id": c.document_id,
             "score": round(s, 4), "preview": c.content[:120]}
            for c, s in top
        ],
    }


@app.post("/ask")
async def ask(q: Question, db: Session = Depends(get_db)):
    if not store.has_chunks(db, q.user_id):
        raise HTTPException(status_code=404,
                            detail="No documents yet. POST /documents first.")

    query_vector = (await embed(["search_query: " + q.question]))[0]
    top = store.search(db, query_vec=query_vector, user_id=q.user_id, k=3)
    prompt = build_prompt(q.question, top)

    body = {
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 150,
        "temperature": 0.1,
    }
    try:
        async with httpx.AsyncClient(timeout=300) as client:
            r = await client.post(LLAMA_URL, json=body)
    except httpx.ConnectError:
        raise HTTPException(status_code=503,
                            detail="AI server (llama-server) is not running")
    except httpx.TimeoutException:
        raise HTTPException(status_code=504,
                            detail="AI server (llama-server) took too long")

    answer = r.json()["choices"][0]["message"]["content"]
    return {
        "answer": answer,
        "chunk_ids": [c.id for c, _ in top],
        "scores": [round(s, 4) for _, s in top],
    }


@app.delete("/documents/{doc_id}")
async def delete_document(doc_id: int, user_id: str, db: Session = Depends(get_db)):
    get_own_document(db, doc_id, user_id)

    report = store.delete_document(db, doc_id)
    caches = await cleaner.clean_all()

    return {
        "doc_id": doc_id,
        "complete": report["chunks_left"] == 0 and caches["ok"],
        "database": report,
        "caches": caches,
    }


@app.post("/cleanup")
async def cleanup():
    return await cleaner.clean_all()