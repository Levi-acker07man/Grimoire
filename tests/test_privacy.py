import pytest

import cleaner
import main
import models

ALICE = {"user_id": "test-alice", "title": "Pay", "text": "Alice earns 90000 rupees a month."}
BOB = {"user_id": "test-bob", "title": "Cat", "text": "Bob has a cat."}


@pytest.fixture(autouse=True)
def fake_ai(monkeypatch):
    async def fake_embed(texts):
        return [[1.0] + [0.0] * 767 for _ in texts]

    async def fake_clean_all():
        return {"ok": True}

    monkeypatch.setattr(main, "embed", fake_embed)
    monkeypatch.setattr(cleaner, "clean_all", fake_clean_all)


def upload(client, doc):
    r = client.post("/documents", json=doc)
    assert r.status_code == 201
    return r.json()["doc_id"]


def test_search_shows_only_my_documents(client):
    upload(client, ALICE)
    upload(client, BOB)

    r = client.post("/search", json={"user_id": "test-bob", "question": "What does Alice earn?"})

    previews = [result["preview"] for result in r.json()["results"]]
    assert previews == ["Bob has a cat."]


def test_other_user_cannot_open_or_delete(client):
    doc_id = upload(client, ALICE)

    assert client.get(f"/documents/{doc_id}?user_id=test-bob").status_code == 403
    assert client.delete(f"/documents/{doc_id}?user_id=test-bob").status_code == 403
    assert client.get(f"/documents/{doc_id}?user_id=test-alice").status_code == 200


def test_empty_text_is_refused_and_not_saved(client, db):
    before = db.query(models.Document).count()

    r = client.post("/documents", json={"user_id": "test-bob", "title": "Empty", "text": "   "})

    assert r.status_code == 422
    assert db.query(models.Document).count() == before


def test_delete_removes_the_document_and_its_chunks(client, db):
    doc_id = upload(client, ALICE)

    r = client.delete(f"/documents/{doc_id}?user_id=test-alice")

    assert r.status_code == 200
    assert r.json()["complete"] is True
    assert db.query(models.Chunk).filter(models.Chunk.document_id == doc_id).count() == 0
    assert client.get(f"/documents/{doc_id}?user_id=test-alice").status_code == 404