#!/usr/bin/env python3
import hashlib, json, os, sys
def load(plan):
    base = plan if os.path.isdir(plan) else os.path.dirname(os.path.abspath(plan))
    for name in ("receipt.json", "endrun-receipt.json", "card.json"):
        path = os.path.join(base, name)
        if os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as handle: return base, json.load(handle)
            except (OSError, ValueError): return base, None
    ledger = plan if os.path.isfile(plan) else os.path.join(plan, "ledger.jsonl")
    try:
        with open(ledger, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try: item = json.loads(line)
                except ValueError: continue
                if isinstance(item, dict) and item.get("kind") == "plan":
                    data = item.get("data") or {}
                    if isinstance(data.get("receipt"), dict): return base, data["receipt"]
                    if isinstance(data.get("file"), dict) and "receipt" in data["file"]: return base, data["file"][
                        "receipt"]
    except OSError: pass
    return base, None


def digest(path):
    try:
        with open(path, "rb") as handle: return hashlib.sha256(handle.read()).hexdigest()
    except OSError: return None


def main(argv):
    if len(argv) != 2: sys.stderr.write("usage: card.py PLAN\n"); return 2
    base, receipt = load(argv[1])
    if not isinstance(receipt, dict): sys.stderr.write("card: no receipt\n"); return 1
    if "caps" not in receipt or "deviations" not in receipt: sys.stderr.write(
        "card: receipt lacks caps or deviations\n"); return 1
    command = receipt.get("command") or receipt.get("launch_command")
    if not command: sys.stderr.write("card: receipt lacks launch command\n"); return 1
    hashes = receipt.get("hashes")
    if isinstance(hashes, dict):
        for rel, want in sorted(hashes.items()):
            path = rel if os.path.isabs(rel) else os.path.join(base, rel)
            got = digest(path)
            if got is not None and got != want: sys.stderr.write("card: hash mismatch for %s\n" % rel); return 1
        hash_rows = ["%s: %s" % (k, v) for k, v in sorted(hashes.items())]
    else:
        hash_rows = ["%s: %s" % (k, receipt[k]) for k in ("build_sha", "prompt_sha", "tool_sha") if k in receipt]
    model = receipt.get("model") or receipt.get("served") or "not named"
    version = receipt.get("version") or receipt.get("model_version") or "not named"
    lines = ["build: %s" % (receipt.get("build") or receipt.get("build_sha") or "not named"),
             "model: %s %s" % (model, version), "launch: %s" % command,
             "caps: %s" % json.dumps(receipt.get("caps"), sort_keys=True),
             "deviations: %s" % json.dumps(receipt.get("deviations"), sort_keys=True)]
    lines += ["hash %s" % row for row in hash_rows]
    for line in lines[:60]: print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
