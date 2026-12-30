from pathlib import Path

import httpx

LLAMA_BASE = "http://localhost:8080"
SLOT_DIR = Path.home() / "slots"
CACHE_DIR = Path.home() / "diskcache"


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


async def clear_ram_cache() -> dict:
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.post(f"{LLAMA_BASE}/prompt-cache/clear")
    except httpx.HTTPError as error:
        return {"ok": False, "error": type(error).__name__}

    if r.status_code != 200:
        return {"ok": False, "error": f"status {r.status_code}"}
    return {"ok": True}


def delete_cache_files() -> dict:
    deleted = 0
    for file in CACHE_DIR.glob("*.cache*"):
        file.unlink(missing_ok=True)
        deleted += 1

    left = len(list(CACHE_DIR.glob("*.cache*")))
    return {"ok": left == 0, "deleted": deleted, "left": left}


async def clean_all() -> dict:
    report = {
        "slots": await erase_slots(),
        "ram_cache": await clear_ram_cache(),
        "slot_files": delete_slot_files(),
        "disk_cache": delete_cache_files(),
    }
    report["ok"] = all(part["ok"] for part in report.values())
    return report