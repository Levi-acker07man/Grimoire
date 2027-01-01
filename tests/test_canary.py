import secrets

import httpx
import pytest

import main
import models
from cleaner import CACHE_DIR, LLAMA_BASE, SLOT_DIR

ALICE = "test-alice"
QUESTION = "What is the secret code of Alice?"


def is_on(url):
    try:
        return httpx.get(url, timeout=5).status_code == 200
    except httpx.HTTPError:
        return False


pytestmark = pytest.mark.skipif(
    not (is_on(f"{LLAMA_BASE}/health") and is_on("http://localhost:11434")),
    reason="start llama-server and Ollama first",
)


@pytest.fixture
def prompts(monkeypatch):
    saved = []
    real_build_prompt = main.build_prompt

    def spy(question, top):
        prompt = real_build_prompt(question, top)
        saved.append(prompt)
        return prompt

    monkeypatch.setattr(main, "build_prompt", spy)
    return saved


@pytest.fixture(autouse=True)
def clean_before_and_after(client):
    client.post("/cleanup")
    yield
    client.post("/cleanup")


def send(prompt):
    body = {"messages": [{"role": "user", "content": prompt}],
            "max_tokens": 1, "temperature": 0}
    timings = httpx.post(main.LLAMA_URL, json=body, timeout=300).json()["timings"]
    reused = timings["cache_n"]
    total = reused + timings["prompt_n"]
    return reused, total


def test_deleted_document_is_really_gone(client, db, prompts):
    canary = "GRIM-CANARY-" + secrets.token_hex(4)
    text = f"The secret code of Alice is {canary}. " + "Alice works in the train office. " * 30

    # 1. plant the canary and ask about it
    r = client.post("/documents", json={"user_id": ALICE, "title": "Secret", "text": text})
    doc_id = r.json()["doc_id"]
    r = client.post("/ask", json={"user_id": ALICE, "question": QUESTION})
    print("\nanswer:", r.json()["answer"])
    prompt = prompts[0]
    assert canary in prompt

    # 2. show the leak: erase the slots only
    send("Tell me about the weather on Mars.")
    for slot in (0, 1):
        httpx.post(f"{LLAMA_BASE}/slots/{slot}?action=erase", timeout=60)
    reused, total = send(prompt)
    print(f"after erase only:  {reused} of {total} tokens came back")
    assert reused > total * 0.9

    # 3. leave copies everywhere, then delete the document
    httpx.post(f"{LLAMA_BASE}/slots/0?action=save", json={"filename": "canary.bin"}, timeout=60)
    CACHE_DIR.mkdir(exist_ok=True)
    (CACHE_DIR / "canary.cache").write_text(canary)
    send("Tell me about the weather on Mars.")
    report = client.delete(f"/documents/{doc_id}?user_id={ALICE}").json()
    assert report["complete"] is True

    # 4. prove that nothing is left
    assert db.query(models.Chunk).filter(models.Chunk.document_id == doc_id).count() == 0
    assert list(SLOT_DIR.glob("*.bin")) == []
    assert list(CACHE_DIR.glob("*.cache*")) == []
    reused, total = send(prompt)
    print(f"after full delete: {reused} of {total} tokens came back")
    assert reused == 0

    # 5. ask again
    r = client.post("/ask", json={"user_id": ALICE, "question": QUESTION})
    assert r.status_code == 404
    assert canary not in r.text


def test_cleanup_clears_a_prompt_still_in_its_slot(client):
    prompt = f"The secret code of Bob is {secrets.token_hex(8)}. " + "Bob has a cat. " * 20
    send(prompt)
    reused, total = send(prompt)
    assert reused > total * 0.9

    client.post("/cleanup")
    reused, total = send(prompt)
    assert reused == 0