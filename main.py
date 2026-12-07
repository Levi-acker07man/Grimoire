from fastapi import FastAPI,HTTPException
from pydantic import BaseModel
import httpx

app=FastAPI()

LLAMA_URL = "http://localhost:8080/v1/chat/completions"
documents = []  # list to store the documents
chunks = []  # list to store the chunks


class Question(BaseModel): ## define the schema for the request body
    question: str

class DocumentIn(BaseModel):
    user_id: str
    title: str
    text: str




@app.post("/ask")
async def ask(q: Question):# define the endpoint to handle the request
    body = {
        "messages": [{"role": "user", "content": q.question}], # chat history block for the llama server
        "max_tokens": 200,
    }
    async with httpx.AsyncClient(timeout=120) as client: ## send the request to the llama server and wait for the response 
        try:
            r = await client.post(LLAMA_URL, json=body)    #reply from llama server
        except httpx.HTTPError:
            raise HTTPException(status_code=503, detail="Error occurred while fetching response from Llama server")
    data = r.json()
    answer = data["choices"][0]["message"]["content"]
    return {"answer": answer}

def chunk_text(text, size=500, overlap=50): #fucniton to split the text into chunks t feed to the llama server
    pieces=[]
    start=0
    while start < len(text):
        pieces.append(text[start:start+size])
        start+=size- overlap
    return pieces

@app.post("/documents",status_code=201)
def create_document(doc: DocumentIn):
    doc_id=len(documents) + 1#will generate a new documnet_id according to le of document 
    documents.append({
        "id": doc_id,
        "user_id": doc.user_id,
        "title": doc.title,
        "text": doc.text
    })

    chunk_ids=[]
    for piece in chunk_text(doc.text):
        chunk_id=len(chunks) + 1
        chunks.append({
            "id": chunk_id,
            "doc_id": doc_id,
            "user_id": doc.user_id,
            "text": piece,
        })
        chunk_ids.append(chunk_id)

    return{"doc_id":doc_id,"chunk_ids":chunk_ids}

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