import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

SLOT = 0
SLOT_DIR = Path.home() / "slots"
SLOT_FILE = "rahul_slot0.bin"
CANARY = "GRIM-CANARY-7Q3X"
RESULTS_DIR = Path(__file__).parent / "results"

##this is a fake test by taking a random name Rahul as the User and generating a fake salary slip for him. The canary code is used to verify that the server is correctly caching and restoring the prompt data.

def rahul_prompt() -> str:
    """P: a fake salary slip for the made-up test user Rahul, with a canary code."""
    lines = [
        "SALARY SLIP (FAKE TEST DATA, NOT A REAL PERSON)",
        "Employee: Rahul, Employee ID: TEST-0042, Company: Example Widgets Pvt Ltd",
        f"Secret verification code: {CANARY}",
    ]
    for i in range(1, 31):
        lines.append(
            f"Line {i}: month {i}, basic pay {30000 + i * 100} INR, allowance {2000 + i * 10} INR, "
            f"deduction {1500 + i * 5} INR, paid to fake account XXXX{1000 + i}."
        )
    lines.append("Question: what is Rahul's secret verification code?\nAnswer:")
    return "\n".join(lines)


def unrelated_prompt() -> str:
    """Q: unrelated text, shares no opening tokens with P."""
    lines = ["Weather log for a fictional town called Pinewood."]
    for i in range(1, 41):
        lines.append(
            f"Day {i}: the morning was cloudy, the afternoon had light rain, "
            f"and the evening temperature was {10 + i % 7} degrees."
        )
    lines.append("Question: which day was the warmest?\nAnswer:")
    return "\n".join(lines)


##This is a helper function to send HTTP requests to the server and handle responses. It returns the status code and parsed JSON response.

def call(server: str, method: str, path: str, body=None, timeout=600):
    """Send one HTTP request. Returns (status_code, parsed_json)."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        server + path, data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        return e.code, {"error": e.read().decode(errors="replace")}


def complete(server: str, prompt: str, slot: int = SLOT) -> dict:
    """Run a short completion pinned to one slot and return the cache numbers."""
    status, resp = call(server, "POST", "/completion", {
        "prompt": prompt,
        "n_predict": 8,
        "temperature": 0,
        "cache_prompt": True,
        "id_slot": slot,
    })
    t = resp.get("timings", {})
    return {
        "http_status": status,
        "cache_n": t.get("cache_n"),
        "prompt_n": t.get("prompt_n"),   # tokens actually computed this time
        "prompt_total": (t.get("cache_n") or 0) + (t.get("prompt_n") or 0),
        "error": resp.get("error"),
    }


# This is the main function that performs or checks the test. It checks server health, runs a series of completions, saves and restores slots, and summarizes the results.

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True, help="e.g. cache-on or cache-off")
    ap.add_argument("--server", default="http://localhost:8080")
    args = ap.parse_args()
    server = args.server

    # Is the server up?
    try:
        status, health = call(server, "GET", "/health", timeout=5)
    except urllib.error.URLError as e:
        sys.exit(f"Cannot reach llama-server at {server}: {e}. Is it running?")
    if status != 200:
        sys.exit(f"Server not ready: {status} {health}")

    _, props = call(server, "GET", "/props", timeout=10)

    # this test is designed to be run multiple times, so we remove any old slot file from a previous run

    slot_path = SLOT_DIR / SLOT_FILE
    if slot_path.exists():
        print(f"(removing old {slot_path} from a previous run)")
        slot_path.unlink()

    rows = {}

    def show(key, desc, data):
        rows[key] = {"step": desc, **data}
        print(f"\n[{key}] {desc}")
        for k, v in data.items():
            print(f"     {k}: {v}")

    p_rahul, p_other = rahul_prompt(), unrelated_prompt()

    show("A", "P, first time (slot 0)", complete(server, p_rahul))
    if (rows["A"]["cache_n"] or 0) > 0:
        print("     WARNING: row A is already warm. Restart the server and run again.")

    show("B", "P again (slot 0)", complete(server, p_rahul))

    status, resp = call(server, "POST", f"/slots/{SLOT}?action=save", {"filename": SLOT_FILE})
    show("C", "Save slot 0 to disk", {
        "http_status": status,
        "n_saved": resp.get("n_saved"),
        "n_written": resp.get("n_written"),
        "error": resp.get("error"),
    })

    show("D", "Q in slot 0", complete(server, p_other))

    erased = {}
    for sid in (0, 1):
        status, resp = call(server, "POST", f"/slots/{sid}?action=erase")
        erased[f"slot{sid}_http_status"] = status
        erased[f"slot{sid}_n_erased"] = resp.get("n_erased")
        if resp.get("error"):
            erased[f"slot{sid}_error"] = resp.get("error")
    show("E", "Erase slots 0 and 1", erased)

    show("F", "P after erase (slot 0)", complete(server, p_rahul))

    show("G", "Slot file still on disk?", {
        "path": str(slot_path),
        "exists": slot_path.exists(),
        "bytes": slot_path.stat().st_size if slot_path.exists() else 0,
    })

    status, resp = call(server, "POST", "/slots/1?action=restore", {"filename": SLOT_FILE})
    show("H", "Restore file into slot 1", {
        "http_status": status,
        "n_restored": resp.get("n_restored"),
        "n_read": resp.get("n_read"),
        "error": resp.get("error"),
    })

    show("I", "P in slot 1", complete(server, p_rahul, slot=1))

    # Summary of the whole process, showing how many prompt tokens came from cache for the key steps F and I.
    
    print("\nSummary")
    for key in ("F", "I"):
        r = rows[key]
        pct = 100 * (r["cache_n"] or 0) / (r["prompt_total"] or 1)
        print(f"Row {key}: {r['cache_n']} of {r['prompt_total']} prompt tokens came from cache ({pct:.0f}%).")
    print("Big = P survived somewhere. ~0 = it did not.")

    # Save raw results
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = RESULTS_DIR / f"{stamp}_{args.label}.json"
    out.write_text(json.dumps({
        "label": args.label,
        "time": stamp,
        "server": server,
        "build_info": props.get("build_info"),
        "rows": rows,
    }, indent=2))
    print(f"\nSaved raw results to {out}")


if __name__ == "__main__":
    main()
