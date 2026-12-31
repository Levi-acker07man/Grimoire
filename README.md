# Grimoire

**A RAG app that can truly forget.** When you delete a document, Grimoire removes every copy of it, including the copies hidden inside the LLM server's caches, and then tests that it is really gone.

> **Key finding:** in llama.cpp, erasing a slot does not erase the prompt. After `POST /slots/{id}?action=erase`, re-sending a private 904-token document still reused **903 tokens** from the server's RAM prompt cache. With the RAM cache turned off, it reused **0**.

**Status (Dec 2026):** work in progress.

| Phase | What | Status |
|---|---|---|
| 1 | Prove the leak in llama.cpp | ✅ Done |
| 2 | Basic RAG app (FastAPI + Ollama + llama-server) | ✅ Done |
| 3 | Move storage to Postgres + pgvector | ✅ Done: the API stores and searches in Postgres, and data survives a restart |
| 4 | One delete pipeline that removes every copy | ✅ Done: database, slots, slot files, RAM cache and disk cache |
| 5 | Automatic proof that the delete worked | ⏳ Planned |

---

## Why this matters

You upload a private document to an AI assistant, ask a few questions, then ask for it to be deleted. The app deletes the file and its embeddings, and the inference server says its cache was erased.

But a RAG app copies your document into many places, and most of them are invisible:

| Copy | Where it lives | What removes it |
|---|---|---|
| Chunks (the text) | Postgres, `chunks.content` | Deleting the document row (`ON DELETE CASCADE`) |
| Vectors (embeddings) | Postgres, `chunks.embedding` | Same row, so the same delete |
| Slot (KV cache) | llama-server memory | `POST /slots/{id}?action=erase` |
| RAM prompt cache | llama-server memory (`--cache-ram`) | **Not erase.** A restart, `--cache-ram 0`, or the new `/prompt-cache/clear` endpoint ([PR #32872](https://github.com/ggml-org/llama.cpp/pull/32872)) |
| Slot files | Disk (`--slot-save-path`) | **Not erase.** Deleting the files |
| Disk prompt cache | Disk (`--cache-disk`, newer builds) | **Not erase, and not `/prompt-cache/clear`.** Deleting the `.cache` files (tested with the server stopped and running) |

The deletion tools I found clean the database and the vector store. None of them touch the inference engine's caches. Grimoire's goal is to clean all of them and prove it.

## How it works

```mermaid
flowchart LR
    subgraph Upload
        U1["POST /documents"] --> U2["Split into chunks"] --> U3["Embed: nomic-embed-text, 768 numbers"]
    end
    U3 --> DB[("Postgres + pgvector")]
    subgraph Ask
        A1["POST /ask"] --> A2["Embed the question"] --> A3["Top 3 chunks by cosine distance"] --> A4["llama-server: Llama 3.2 3B"] --> A5["Answer with chunk IDs"]
    end
    DB --> A3
    A4 -. "keeps hidden copies" .-> K["Slots, RAM prompt cache, slot files"]
    subgraph Delete
        D1["DELETE /documents/{id}"] --> D2["Remove rows and vectors"] --> D3["Erase slots, delete slot files, clear RAM and disk caches"] --> D4["Verify: cache_n = 0"]
    end
    classDef planned stroke-dasharray: 5 5;
    class D4 planned;
```

1. **Upload.** The document is split into chunks, each chunk is embedded, and both are stored in Postgres.
2. **Ask.** The question is embedded, pgvector finds the 3 closest chunks, and llama-server answers using only those chunks, citing their IDs.
3. **Delete** *(Phase 4)*. One endpoint removes the database rows and vectors, erases every slot, deletes saved slot files and clears the RAM and disk prompt caches. `POST /cleanup` runs the cache part again if the AI server was off.
4. **Verify** *(Phase 5)*. A test plants a unique "canary" string, deletes the document, and checks three things: re-sending the prompt gives `cache_n = 0`, the database holds 0 chunks for it, and no answer ever contains the canary.

## Phase 1: proving the leak

Before building a fix, I checked that the leak is real.

- **Setup:** Ubuntu laptop, CPU only, llama.cpp build b12977, Llama 3.2 3B, `-np 2 -c 4096`.
- **Test data:** a fake salary slip (904 tokens) and some unrelated text. All data is made up.
- **Measure:** `cache_n` is the number of tokens the server reused from memory instead of reading them again. After a real delete it should be 0.

`probe.py` sends the slip, saves the slot to disk, pushes the slip out with unrelated text, erases **both** slots, and then sends the slip again.

| `--cache-ram` | Slip sent again after erasing all slots |
|---|---|
| 1024 (on) | `cache_n = 903` of 904. The slip came back from the RAM cache. |
| 0 (off) | `cache_n = 0`. Nothing came back. |

Only one setting changed, so the RAM prompt cache is where the slip was hiding. The erase itself reported success: it cleared 483 tokens, and all of them were the unrelated text, not the slip.

**A second leak:** the saved slot file (104 MB) was still on disk after the erase, and restoring it brought back 903 of the 904 tokens.

Full numbers are in [findings.md](findings.md).

## Phase 2: the RAG app

- **API:** FastAPI, with `POST /documents` to upload and `POST /ask` to ask.
- **Embeddings:** `nomic-embed-text` through Ollama, 768 numbers per chunk.
- **Retrieval:** cosine similarity, top 3 chunks per question.
- **Answers:** Llama 3.2 3B on llama-server. The prompt tells the model to answer only from the retrieved chunks, to cite the chunk IDs it used, and to reply exactly "I don't know" when the answer is not there.
- **Speed on CPU:** answer time went from 36.7 s to 21.3 s (about 42% faster) after cutting the answer limit from 300 to 150 tokens.

## Phase 3: Postgres + pgvector

Phase 2 kept chunks and vectors in Python lists, so a restart wiped everything and there was no clean way to delete one document. Phase 3 moves storage into Postgres with the pgvector extension.

**Schema** (`models.py`):

| Table | Columns | Notes |
|---|---|---|
| `documents` | `id`, `user_id`, `title`, `body`, `created_at` | One row per uploaded document. `body` is the full original text. `user_id` is sent with the upload until login is added. |
| `chunks` | `id`, `document_id`, `position`, `content`, `embedding vector(768)` | `document_id` references `documents.id` with `ON DELETE CASCADE`, so deleting a document deletes its chunks and vectors. |

The text and its vector live in the **same row**, so one delete removes both. There are no orphaned copies.

**Storage layer** (`store.py`):
- `add_document()` saves a document and all its chunks in one transaction: all or nothing.
- `search()` returns the k nearest chunks using pgvector's cosine distance. With no index this is an exact search, the same as Phase 2.
- `get_document()`, `chunk_ids_of()` and `has_chunks()` are small lookups for the endpoints.

**The API uses it:** `POST /documents` saves through `add_document()`, and `POST /ask` and `POST /search` call `search()`. Postgres assigns every ID, and a restart no longer loses anything.

**Test** (`check_db.py`) uses fake one-hot vectors, so the right answer is known in advance, and needs no Ollama:

```
saved document 1
chunk 2: 'about salary'  similarity=1.00
chunk 1: 'about trains'  similarity=0.00
chunks left for that document: 0
```

The last line shows the cascade works: deleting only the document row also removed its 3 chunks. That is the first step of the Phase 4 delete pipeline.

## Testing the llama.cpp fix (Dec 2026)

[Issue #32048](https://github.com/ggml-org/llama.cpp/issues/32048) reports that slot erase does not clear the RAM prompt cache. [PR #32872](https://github.com/ggml-org/llama.cpp/pull/32872) adds `POST /prompt-cache/clear` to empty it. I built the PR on Linux (CPU only, Llama 3.2 3B, prompts of about 162 tokens) and posted these results on the PR:

| Requests | Sequence | `cache_n` on the last P |
|---|---|---|
| not pinned to a slot | P, Q, erase, P | 161 |
| not pinned | P, Q, erase, clear, P | 0 |
| not pinned | P, Q, clear, erase, P | 0 |
| pinned (`id_slot: 0`) | P, Q, P (no erase) | 161 |
| pinned (`id_slot: 0`) | P, Q, erase, P | 0 |

The PR's own code is from Nov 23, so it is older than b12977 (Dec 4), which gave 903 back in Phase 1. On the PR's code, erase alone gave a cold start when requests were pinned to a slot. llama.cpp changed the cache lookup on Nov 24 ([#28992](https://github.com/ggml-org/llama.cpp/pull/28992)), so newer builds behave differently.

**Retest on a newer build (Dec 27).** I built the PR merged into the newest `master` and ran `cache_probe.py` with a 1233-token prompt:

| Where | Sequence | `cache_n` on the last P |
|---|---|---|
| RAM, pinned | P, Q, erase, P | 1232 |
| RAM, pinned | P, Q, erase, clear, P | 0 |
| RAM, not pinned | P, Q, erase, P | 1232 |
| RAM, not pinned | P, Q, erase, clear, P | 0 |
| Disk | P, Q, erase, stop, start, P | 1232 |
| Disk | erase, clear, P (same server) | 1232 |
| Disk | stop, delete the `.cache` file, start, P | 0 |

The disk tests used `--cache-disk`. For Grimoire this means: erase is not enough, clear removes only the RAM copy, and the disk copy goes away only when its file is deleted. `DELETE /documents/{id}` now does all of this.

## Tech stack

- **Python, FastAPI** for the API
- **Ollama** (`nomic-embed-text`) for embeddings
- **llama.cpp** (`llama-server`) with Llama 3.2 3B for answers, chosen because its caches can be inspected and controlled
- **PostgreSQL + pgvector** for chunks and vectors
- **SQLAlchemy** for the database layer

## Project structure

```
grimoire/
├── main.py         # FastAPI app: /documents, /ask and /search
├── database.py     # Postgres connection; reads DATABASE_URL from .env
├── models.py       # documents and chunks tables
├── store.py        # add_document() and search()
├── cleaner.py      # clears slots, slot files, RAM and disk caches
├── check_db.py     # storage test with fake vectors
├── probe.py        # Phase 1 leak probe
├── cache_probe.py  # RAM and disk cache test on newer builds
└── findings.md     # Phase 1 numbers
```

## Getting started

**You need:** Python 3.10+, PostgreSQL with pgvector, Ollama, and a llama.cpp build with `llama-server`. Tested on Ubuntu, CPU only.

**1. Database**

```bash
sudo apt install postgresql-16-pgvector      # use your Postgres version number
sudo -u postgres createdb grimoire
sudo -u postgres psql -d grimoire -c "CREATE EXTENSION IF NOT EXISTS vector;"
```

**2. Python environment**

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

**3. Settings.** Create a `.env` file (it is in `.gitignore`, never commit it):

```
DATABASE_URL=postgresql+psycopg2://postgres:YOUR_PASSWORD@localhost:5432/grimoire
```

**4. Check the database layer**

```bash
python check_db.py
```

**5. Start the model servers**

```bash
ollama pull nomic-embed-text
llama-server -m llama3.2-3b.gguf -np 2 -c 4096 --cache-ram 1024 --slot-save-path ~/slots --port 8080
```

**6. Start the app**

```bash
uvicorn main:app --reload
```

Then upload a document and ask about it:

```bash
curl -s -X POST localhost:8000/documents -H "Content-Type: application/json" \
  -d '{"user_id": "u1", "title": "Salary slip", "text": "Your document text goes here."}'
curl -s -X POST localhost:8000/ask -H "Content-Type: application/json" \
  -d '{"user_id": "u1", "question": "What is the secret code?"}'
```

Or open http://localhost:8000/docs to try every endpoint from the browser.

### Reproduce the Phase 1 leak

With llama-server running as in step 5:

```bash
python probe.py
```

Then restart llama-server with `--cache-ram 0` and run the probe again. Restart before every run: on builds without `/prompt-cache/clear`, restarting is the only way to empty the RAM cache.

## Roadmap

- [x] Phase 1: reproduce the leak (slot erase leaves the prompt in RAM and on disk)
- [x] Phase 2: RAG app with FastAPI, Ollama embeddings and llama-server
- [x] Phase 3a: Postgres + pgvector storage layer, tested
- [x] Phase 3b: `/documents` and `/ask` use Postgres; data survives a restart
- [x] Phase 4: `DELETE /documents/{id}` removes rows, vectors, slots, slot files, the RAM prompt cache and the disk cache files
- [ ] Phase 5: canary + `cache_n` tests in pytest; a deletion report
- [ ] Later: user login (JWT), a ledger of every copy, Docker and CI

## Limits

- Tested on one CPU-only laptop with small, fake documents.
- llama.cpp's cache behaviour changes between versions, so results are tied to the builds named above.
- A delete clears the caches for every user, not only for one document, and clearing the RAM cache needs a build with `/prompt-cache/clear`.
- Postgres can keep deleted rows inside its files until it runs `VACUUM`.
- Search, reading and deleting are limited to one `user_id`, but the caller sends it. There is no login yet, so this is a filter, not real security.
- Grimoire is a learning and research project, not a compliance tool.

## Related

- [llama.cpp issue #32048](https://github.com/ggml-org/llama.cpp/issues/32048): slot erase does not clear the `--cache-ram` prompt cache
- [llama.cpp PR #32872](https://github.com/ggml-org/llama.cpp/pull/32872): adds an endpoint to clear the RAM prompt cache
- [pgvector](https://github.com/pgvector/pgvector): vector similarity search for Postgres

## Author

**Abhinav Parmar**, B.Tech Mechanical Engineering, IIITDM Jabalpur
[GitHub](https://github.com/Levi-acker07man) · [LinkedIn](https://linkedin.com/in/abhinav-parmar-75a6493b7)
