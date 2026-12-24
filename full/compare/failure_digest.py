#!/usr/bin/env python3
"""compare/failure_digest.py PLAN: failure classes and deterministic trajectory digest."""
import hashlib
import json
import os
import sys


def load(plan):
    ledger = plan if os.path.isfile(plan) else os.path.join(plan, "ledger.jsonl")
    rows, plan_data = [], {}
    try:
        with open(ledger, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try: item = json.loads(line)
                except ValueError: continue
                if not isinstance(item, dict): continue
                data = item.get("data") if isinstance(item.get("data"), dict) else item
                if item.get("kind") == "plan":
                    plan_data = data.get("file") if isinstance(data.get("file"), dict) else data
                elif item.get("kind") == "run" or "task" in data:
                    rows.append(data)
    except OSError:
        pass
    return rows, plan_data


def arm_of(row):
    value = row.get("arm") or row.get("cell")
    if isinstance(value, dict):
        value = value.get("name") or value.get("cell")
    return str(value).split("#")[0] if isinstance(value, str) else "arm"


def classify(row):
    mode = str(row.get("failure") or row.get("failure_mode") or row.get("mode") or "").lower()
    why = str(row.get("why") or "").lower()
    ended = str(row.get("ended") or "").lower()
    if row.get("cut_by") or "cap_cut" in mode or "cap-cut" in mode:
        return "cap_cut"
    if mode == "timeout" or ended == "timeout" or "timeout" in why:
        return "timeout"
    if mode == "crash" or ended in ("crashed", "lost", "forged", "refused") or "crash" in mode:
        return "crash"
    if mode in ("wrong_done", "wrong-done", "wrongdone") or "wrong done" in why or "wrong_done" in why:
        return "wrong_done"
    return None


def main(argv):
    if len(argv) != 2:
        sys.stderr.write("usage: failure_digest.py PLAN\n")
        return 2
    rows, plan_data = load(argv[1])
    arms = []
    for row in rows:
        arm = arm_of(row)
        if arm not in arms:
            arms.append(arm)
    known_list = plan_data.get("known_losses") if isinstance(plan_data, dict) else []
    known_list = known_list if isinstance(known_list, list) else []
    out = []
    for arm in arms:
        counts = {"timeout": 0, "crash": 0, "wrong_done": 0, "cap_cut": 0}
        known_loss = False
        digest = hashlib.sha256()
        for row in sorted([r for r in rows if arm_of(r) == arm],
                          key=lambda r: json.dumps(r, sort_keys=True, separators=(",", ":"))):
            kind = classify(row)
            if kind:
                counts[kind] += 1
            if row.get("known_loss") is True or str(row.get("task")) in known_list:
                known_loss = True
            digest.update(json.dumps({"task": row.get("task"), "run": row.get("run"),
                                      "ended": row.get("ended"), "why": row.get("why"),
                                      "cut_by": row.get("cut_by")}, sort_keys=True, separators=(",", ":")).encode())
        out.append({"arm": arm, "timeout": counts["timeout"], "crash": counts["crash"],
                    "wrong_done": counts["wrong_done"], "cap_cut": counts["cap_cut"],
                    "known_loss": known_loss, "digest": digest.hexdigest()})
    print(json.dumps({"arms": out}, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
