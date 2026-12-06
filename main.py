from fastapi import FastAPI,HTTPException
from pydantic import BaseModel
import httpx

app=FastAPI()

LLAMA_URL = "http://localhost:8080/v1/chat/completions"

class Question(BaseModel): ## define the schema for the request body
    question: str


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