from fastapi import FastAPI,HTTPException
from pydantic import BaseModel
import httpx
import math

app=FastAPI()

LLAMA_URL = "http://localhost:8080/v1/chat/completions"
OLLAMA_URL = "http://localhost:11434/api/embed"
EMBED_MODEL = "nomic-embed-text"

documents = []  # list to store the documents
chunks = []  # list to store the chunks


class Question(BaseModel): ## define the schema for the request body
    question: str

class DocumentIn(BaseModel):
    user_id: str
    title: str
    text: str




def build_prompt(question, top):
    context = "\n\n".join(f"[{c['id']}] {c['text']}" for _, c in top)
    return (
        "Answer the question using ONLY the context below.\n"
        "If the answer is not in the context, reply exactly: I don't know. Write nothing else.\n"
        "If you do answer, end with: Sources: followed by the chunk ids you used.\n\n"
        f"Context:\n{context}\n\n"
        f"Question: {question}"
    )


@app.post("/ask")
async def ask(q: Question):
    if not chunks:
        raise HTTPException(status_code=404, detail="No documents yet. POST /documents first.")

    query_vector = (await embed(["search_query: " + q.question]))[0]
    top = search(query_vector, k=3)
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
        raise HTTPException(status_code=503, detail="AI server (llama-server) is not running")
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="AI server (llama-server) took too long")

    answer = r.json()["choices"][0]["message"]["content"]
    return {
        "answer": answer,
        "chunk_ids": [c["id"] for _, c in top],
        "scores": [round(s, 4) for s, _ in top],
    }
def chunk_text(text, size=500, overlap=50):
    pieces = []
    start = 0
    while start < len(text):
        end = start + size
        pieces.append(text[start:end])
        if end >= len(text):     # this chunk already reached the end(to stop chunk making due to wastage of embedding when the text reaches the end)
            break
        start = end - overlap
    return pieces

async def embed(texts):
    body = {"model": EMBED_MODEL, "input": texts}
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            r = await client.post(OLLAMA_URL, json=body)
    except httpx.ConnectError:
        raise HTTPException(status_code=503, detail="Embedding server (Ollama) is not running")
    return r.json()["embeddings"]

def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)

def search(query_vector, k=3):
    scored = []
    for chunk in chunks:
        score = cosine(query_vector, chunk["vector"])
        scored.append((score, chunk))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return scored[:k]


class SearchIn(BaseModel):
    question: str


@app.post("/search")
async def search_chunks(body: SearchIn):
    if not chunks:
        raise HTTPException(status_code=404, detail="No documents yet. POST /documents first.")

    query_vector = (await embed(["search_query: " + body.question]))[0]
    top = search(query_vector, k=3)

    return {
        "question": body.question,
        "results": [
            {
                "chunk_id": c["id"],
                "doc_id": c["doc_id"],
                "score": round(s, 4),
                "preview": c["text"][:120],
            }
            for s, c in top
        ],
    }

@app.post("/documents", status_code=201)
async def create_document(doc: DocumentIn):
    pieces = chunk_text(doc.text)
    vectors = await embed(["search_document: " + p for p in pieces])

    doc_id = len(documents) + 1
    documents.append({
        "id": doc_id,
        "user_id": doc.user_id,
        "title": doc.title,
        "text": doc.text,
    })

    chunk_ids = []
    for piece, vector in zip(pieces, vectors):
        chunk_id = len(chunks) + 1
        chunks.append({
            "id": chunk_id,
            "doc_id": doc_id,
            "user_id": doc.user_id,
            "text": piece,
            "vector": vector,
        })
        chunk_ids.append(chunk_id)

    return {"doc_id": doc_id, "chunk_ids": chunk_ids, "dims": len(vectors[0])}

def find_document(docs_id):
    for doc in documents:
        if doc["id"] == docs_id:
            return doc
    return None

@app.get("/documents/{doc_id}")
def get_document(doc_id: int):
    doc = find_document(doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail=f"Document {doc_id} not found")
    chunk_ids = [c["id"] for c in chunks if c["doc_id"] == doc_id]
    return {"document": doc, "chunk_ids": chunk_ids}