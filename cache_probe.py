import sys
from pathlib import Path

from probe import call, rahul_prompt, unrelated_prompt

SERVER = "http://localhost:8080"
CACHE_DIR = Path.home() / "diskcache"

P = rahul_prompt()
Q = unrelated_prompt()


def send(prompt, slot=None):
    body = {"prompt": prompt, "n_predict": 1, "temperature": 0, "cache_prompt": True}
    if slot is not None:
        body["id_slot"] = slot
    status, reply = call(SERVER, "POST", "/completion", body)
    return reply["timings"]["cache_n"]


def erase():
    for slot in (0, 1):
        call(SERVER, "POST", f"/slots/{slot}?action=erase")


def clear():
    status, reply = call(SERVER, "POST", "/prompt-cache/clear")
    if status != 200:
        sys.exit(f"clear did not work: status {status}. Is this the PR build?")


def show_files():
    files = list(CACHE_DIR.glob("*.cache"))
    size = sum(f.stat().st_size for f in files) / 1e6
    print(f"files on disk: {len(files)} ({size:.0f} MB)")


def ram_test():
    for name, slot in (("pinned", 0), ("not pinned", None)):
        for use_clear in (False, True):
            erase()
            clear()
            send(P, slot)
            send(Q, slot)
            erase()
            if use_clear:
                clear()
            label = "erase + clear" if use_clear else "erase only"
            print(f"{name}, {label}: P reused = {send(P, slot)}")


step = sys.argv[1]

if step == "ram":
    ram_test()

elif step == "first":
    print("P reused =", send(P))
    print("Q reused =", send(Q))
    erase()
    print("slots erased")
    show_files()

elif step == "again":
    show_files()
    print("P reused =", send(P))

elif step == "clear":
    erase()
    clear()
    print("slots erased, RAM cache cleared")
    show_files()
    print("P reused =", send(P))
