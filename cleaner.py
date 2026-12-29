from pathlib import Path

import httpx

LLAMA_BASE = "http://localhost:8080"
SLOT_DIR = Path.home() / "slots"


async def erase_slots() -> dict:
    erased = []
    failed = []
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.get(f"{LLAMA_BASE}/slots")
            r.raise_for_status()

            for slot in r.json():
                slot_id = slot["id"]
                r = await client.post(f"{LLAMA_BASE}/slots/{slot_id}?action=erase")
                if r.status_code == 200:
                    erased.append({"slot": slot_id, "tokens": r.json()["n_erased"]})
                else:
                    failed.append(slot_id)
    except httpx.HTTPError as error:
        return {"ok": False, "erased": erased, "failed": failed,
                "error": type(error).__name__}

    return {"ok": not failed, "erased": erased, "failed": failed}


def delete_slot_files() -> dict:
    deleted = []
    for file in SLOT_DIR.glob("*.bin"):
        file.unlink()
        deleted.append(file.name)

    left = [file.name for file in SLOT_DIR.glob("*") if file.is_file()]
    return {"ok": not left, "deleted": deleted, "left": left}