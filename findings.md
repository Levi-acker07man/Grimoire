# Phase 1: does slot erase actually clear the prompt?

Setup: Ubuntu laptop (CPU, 4 threads), llama.cpp b12977 prebuilt, Llama 3.2 3B (GGUF from Ollama).
Server: `-np 2 -c 4096 --slot-save-path ~/slots`, restarted before each run.

P = fake salary slip (904 tokens). Q = unrelated text (483 tokens).

Steps: send P, send P again, save slot 0 to disk, send Q, erase slots 0 and 1, send P, check the slot file, restore it into slot 1, send P to slot 1.

## Run 1: `--cache-ram 1024`

| step | cache_n | prompt_n |
|---|---|---|
| P first time | 0 | 904 |
| P again | 903 | 1 |
| Q | 1 | 482 |
| P after erase | 903 | 1 |
| P in slot 1 after restore | 903 | 1 |

- save: 904 tokens, 104 MB file
- erase: slot 0 cleared 483 tokens (that was Q), slot 1 cleared 0
- slot file still there after erase

## Run 2: `--cache-ram 0`

| step | cache_n | prompt_n |
|---|---|---|
| P first time | 0 | 904 |
| P again | 903 | 1 |
| Q | 1 | 482 |
| P after erase | 0 | 904 |
| P in slot 1 after restore | 903 | 1 |

## Result

- Erase clears the slot but not the RAM prompt cache. P came back with 903 cached tokens after erasing everything. With `--cache-ram 0` nothing came back.
- Erase doesn't touch saved slot files either. Restoring the file brings P back.
- Matches llama.cpp issue #32048.

Raw output: `run1.txt`, `run2.txt`
