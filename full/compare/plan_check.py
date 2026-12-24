#!/usr/bin/env python3
"""compare/plan_check.py HOME_OR_LEDGER: the caps and the budget cuts of the last plan's run rows (A.34: never a
reserve row, never another plan's row)."""
import json, sys
from endrun import load as endrun_load
def load(plan):
    n, plan_data, rows = endrun_load(plan)
    return rows, plan_data
def arm_of(row):
    value = row.get("arm") or row.get("cell"); value = (value.get("name") or value.get("cell")) if isinstance(value,
        dict) else value
    return str(value).split("#")[0] if isinstance(value, str) else "arm"
def main(argv):
    if len(argv) != 2: sys.stderr.write("usage: plan_check.py PLAN\n"); return 2
    rows, plan_data = load(argv[1]); pd = plan_data if isinstance(plan_data, dict) else {}
    caps = pd.get("caps") if isinstance(pd.get("caps"), dict) else {}
    budget = pd.get("budget") if isinstance(pd.get("budget"), dict) else {}
    if not budget and isinstance(pd.get("cells"), list) and pd["cells"]: budget = (pd["cells"][0]
        or {}).get("budget") or {}
    calls = caps.get("calls", budget.get("calls", 0))
    if not calls:
        for cell in pd.get("cells") or []:
            calls = ((cell or {}).get("settings") or {}).get("calls", 0)
            if calls: break
    cap = {"wall": int(caps.get("wall", budget.get("seconds", 0)) or 0), "tokens": int(caps.get("tokens",
        budget.get("tokens", 0)) or 0), "calls": int(calls or 0)}
    arms = []
    for row in rows:
        arm = arm_of(row)
        if arm not in arms: arms.append(arm)
    out = []
    for arm in arms:
        cut1 = cutw = 0
        for row in rows:
            if arm_of(row) != arm or not row.get("cut_by"): continue
            if int(row.get("tries") or 1) <= 1: cut1 += 1
            else: cutw += 1
        out.append({"arm": arm, "cut_try1": cut1, "cut_within": cutw})
    print(json.dumps({"caps": cap, "arms": out}, separators=(",", ":")))
    return 0
if __name__ == "__main__":
    sys.exit(main(sys.argv))
