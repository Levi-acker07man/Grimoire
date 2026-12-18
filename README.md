# Grimoire

A RAG system that can truly forget. When a user deletes a document, Grimoire removes it from every layer of the stack, including the inference engine's own caches, and then checks that it is really gone.

Work in progress. Phase 1 (proving the leak) and Phase 2 (the RAG app) are done. Phase 3 (Postgres + pgvector) is next.

## The problem

A user uploads a private document to an AI assistant, asks a few questions, and later asks for it to be deleted. The app deletes the file and its embeddings, and the inference server reports that its cache was erased.

But the server can still have the document in memory. Send the same text again and it answers instantly, reusing what it was supposed to forget.

A RAG app copies your data into many places:

- the database (original text and chunks)
- the vector store (embeddings)
- cached answers
- the inference engine's caches

Most deletion tools clean the first two or three. Nobody cleans the last one. In llama.cpp, the engine Grimoire uses, a prompt can live in three places:

| Place | What it is | Cleared by `POST /slots/{id}?action=erase`? |
|---|---|---|
| Slot | the KV cache for the current request | yes |
| RAM prompt cache (`--cache-ram`) | old prompts kept in RAM for reuse | **no** |
| Slot file on disk (`--slot-save-path`) | a saved copy of a slot | **no** |

## How Grimoire works

```
upload  ->  save, chunk, embed  ->  record every copy in a ledger
ask     ->  retrieve chunks     ->  llama-server answers  ->  record which slots saw them
delete  ->  follow the ledger   ->  clear DB, vectors, cache, slots, RAM cache, slot files
verify  ->  canary + cache checks  ->  signed deletion certificate
```

1. **Upload.** The document is saved, split into chunks and embedded. Every copy (chunks, vectors, cached answers) is recorded in a ledger that links it back to the document and its owner. *(The ledger is planned for Phase 3.)*
2. **Ask.** Grimoire retrieves the best chunks and sends them to llama-server with the question.
3. **Delete.** Grimoire follows the ledger and removes every copy: database rows, vectors, cached answers, slot contents, the RAM prompt cache and saved slot files. *(Phase 4.)*
4. **Verify.** A unique canary string planted in the document must never come back, re-sending the document must show `cache_n` close to 0, and vector search must return nothing for it. *(Phase 5.)*
5. **Certificate.** The user gets a signed record of what was deleted and which checks passed. *(Phase 5.)*

## What I found (Phase 1)

Before building the fix, I checked that the leak is real.

Setup: Ubuntu laptop, CPU only, llama.cpp b12977, Llama 3.2 3B, `-np 2 -c 4096`.
Test data: a fake salary slip (904 tokens) and some unrelated text.

The probe sends the slip, saves the slot to disk, pushes the slip out with other text, erases **both** slots, and then sends the slip again. `cache_n` is how many tokens the server reused instead of reading them again.

| `--cache-ram` | Slip sent again after erasing all slots |
|---|---|
| 1024 (on) | `cache_n = 903` of 904. The slip came back from the RAM cache. |
| 0 (off) | `cache_n = 0`. Nothing came back. |

Only one setting changed, so the RAM prompt cache is where the slip was hiding. The erase itself reported success: it cleared 483 tokens, and all of them were the unrelated text, not the slip.

The slot file was a second leak. After the erase it was still on disk (104 MB), and restoring it brought back 903 of the 904 tokens.

Full numbers: [findings.md](findings.md). Raw output: [run1.txt](run1.txt), [run2.txt](run2.txt).

## The RAG app (Phase 2)

A small question-answering app over your own documents:

- **API:** FastAPI, with `/documents` to upload and `/ask` to ask a question.
- **Embeddings:** `nomic-embed-text` through Ollama (768 numbers per chunk).
- **Search:** cosine similarity over all chunks (brute force), top-k chunks per question.
- **Answers:** Llama 3.2 3B on llama-server. Answers cite the chunk IDs they used, and the app says "I don't know" when no chunk is close enough.
- **Storage for now:** Python lists in memory, so a restart wipes them. Phase 3 moves them to Postgres.
- **Speed on CPU:** answer time went from 36.7 s to 21.3 s. TODO: one line on what you changed to get this.

TODO: add the run commands for the app (how to start it and one example `curl` for `/documents` and `/ask`).

## Update: testing the llama.cpp fix (Dec 2026)

llama.cpp [PR #32872](https://github.com/ggml-org/llama.cpp/pull/32872) adds `POST /prompt-cache/clear`, which empties the RAM prompt cache. I tested it on Linux (CPU only, Llama 3.2 3B, prompts of about 162 tokens) and posted the results on the PR:

| Requests | Sequence | `cache_n` on the last P |
|---|---|---|
| not pinned to a slot | P, Q, erase, P | 161 |
| not pinned | P, Q, erase, clear, P | 0 |
| not pinned | P, Q, clear, erase, P | 0 |
| pinned (`id_slot: 0`) | P, Q, P (no erase) | 161 |
| pinned (`id_slot: 0`) | P, Q, erase, P | 0 |

On that newer build, erase alone already gave a cold start when requests were pinned to a slot, while Phase 1 (older build b12977, pinned, 904-token prompt) still got 903 back. So the behaviour may differ between versions. Next step: re-run `probe.py` on a current build, both pinned and unpinned.

## Reproduce Phase 1

Start llama-server:

```bash
llama-server -m llama3.2-3b.gguf -np 2 -c 4096 --cache-ram 1024 --slot-save-path ~/slots --port 8080
```

Run the probe in another terminal:

```bash
python probe.py
```

Then restart the server with `--cache-ram 0` and run the probe again. Restart the server before every run, because restarting is the only way to empty the RAM cache on builds without `/prompt-cache/clear`.

## Roadmap

- [x] Phase 1: reproduce the leak (slot erase leaves the prompt in RAM and on disk)
- [x] Phase 2: a small RAG app: FastAPI + llama-server + Ollama embeddings
- [ ] Phase 3: Postgres + pgvector and the copy ledger
- [ ] Phase 4: the delete pipeline
- [ ] Phase 5: verification checks and the signed deletion certificate

## Related

- [llama.cpp issue #32048](https://github.com/ggml-org/llama.cpp/issues/32048): slot erase does not clear the `--cache-ram` prompt cache
- [llama.cpp PR #32872](https://github.com/ggml-org/llama.cpp/pull/32872): adds an endpoint to clear the RAM prompt cache
- [Warp](https://github.com/siliconcordat/warp): a zero-trust inference project that also has to deal with llama-server state surviving erase. Grimoire focuses on deleting one user's document across a whole RAG stack.

All test data is fake.
