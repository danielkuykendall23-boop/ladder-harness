#!/bin/bash
# Preflight for a climb run (CLIMB3-PEEK Preflight section).
# usage: bash proof/preflight.sh BUILD HOME PLAN
# Prints PASS or FAIL for each of the nine checks; exits 0 only if all pass. Writes <build>/../../proof/setup-<build
# sha>.txt (all its lines) and, with check 9, reach-<build sha>.txt; reach.json is <build>/proof/ (P17 G, H.5).
# PREFLIGHT_ONLY=5,9 runs only those checks (the setup file then ends PREFLIGHT FAIL).
set -u
if [ "$#" -ne 3 ]; then
  echo "usage: $0 BUILD HOME PLAN" >&2
  exit 2
fi
exec python3 - "$1" "$2" "$3" <<'PY'
import glob, hashlib, importlib.util, json, math, os, platform, re, shlex, shutil, subprocess, sys, tempfile, time
import urllib.request

B = os.path.abspath(sys.argv[1])
H = os.path.abspath(sys.argv[2])
P = os.path.abspath(sys.argv[3])
PROOF = os.environ.get("PREFLIGHT_PROOF") or os.path.join(os.path.dirname(os.path.dirname(B)), "proof")  # outputs
RESULTS, OUT = [], []

def out(line):
    print(line, flush=True)
    OUT.append(line)

def say(ok, n, text):
    out(("PASS " if ok else "FAIL ") + str(n) + ": " + text)
    RESULTS.append(bool(ok))

def detail(n, text):
    out("     " + str(n) + " detail: " + text)

def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def run(cmd, timeout=120, env=None, cwd=None):
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                           env=env, cwd=cwd, universal_newlines=True)
        return p.returncode, p.stdout or "", p.stderr or ""
    except subprocess.TimeoutExpired as e:
        return 124, (e.stdout or ""), (e.stderr or "") + " timeout"
    except OSError as e:
        return 127, "", str(e)

def no_const(x):
    raise ValueError("non-finite number " + str(x))

def load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh, parse_constant=no_const)

def climb_module():
    path = os.path.join(B, "climb.py")
    spec = importlib.util.spec_from_file_location("climb_preflight_mod", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def find_sets():
    if os.environ.get("PREFLIGHT_SETS"):  # P17: the judge sets that keep the climb's set names (sets/v2)
        return os.path.abspath(os.environ["PREFLIGHT_SETS"])
    p = os.path.abspath(B)
    while True:
        cand = os.path.join(p, "sets")
        if os.path.isdir(cand):
            return cand
        parent = os.path.dirname(p)
        if parent == p:
            return None
        p = parent

# ---------------------------------------------------------------- check 1
def check1():
    problems = []
    hashes = {}
    for name in ("climb.py", "arm.py", "mate.py", "yard.py"):
        path = os.path.join(B, name)
        if not os.path.isfile(path) or os.path.islink(path):
            problems.append("missing/non-regular " + name)
        else:
            hashes[name] = sha_file(path)
    for item in sorted(hashes):
        detail(1, "sha256 %-9s %s" % (item + ":", hashes[item]))
    sums_path = B.rstrip("/") + ".sums"
    expected = os.environ.get("PREFLIGHT_CLIMB_SHA")
    if os.path.isfile(sums_path):
        try:
            sums = {}
            for line in open(sums_path, encoding="utf-8"):
                m = re.match(r"^([0-9a-f]{64})\s+\./(.+)$", line.strip())
                if m:
                    sums[m.group(2)] = m.group(1)
            if "./climb.py" not in sums and "climb.py" not in sums:
                pass
            exp2 = sums.get("climb.py")
            if exp2:
                expected = exp2
            for rel, want in sums.items():
                fp = os.path.join(B, rel)
                if not os.path.isfile(fp):  # P17 A.31: a file the sums list names is missing
                    problems.append("sums names a missing file " + rel)
                elif sha_file(fp) != want:
                    problems.append("sums mismatch " + rel)
        except OSError as e:
            problems.append("sums unreadable: " + str(e))
    elif not expected:
        problems.append("no build sums file %s and no PREFLIGHT_CLIMB_SHA" % sums_path)
    if expected and hashes.get("climb.py") != expected:
        problems.append("climb.py hash %s != approved %s" % (hashes.get("climb.py"), expected))
    if expected:
        detail(1, "approved climb.py hash " + expected)
    frozen_path = os.path.join(B, "climb", "frozen.json")
    if not os.path.isfile(frozen_path):
        problems.append("missing climb/frozen.json")
    else:
        try:
            fz = load_json(frozen_path)
            if fz.get("climb.py") != hashes.get("climb.py"):
                problems.append("frozen.json climb.py mismatch")
            for key in sorted(k for k in fz if k != "climb.py"):  # P17 A.31: every file frozen.json names
                if key.endswith("/"):  # a folder of the source root, hashed as the climb hashes it
                    c = climb_module()
                    root = c.source_root(B)
                    if not (root and os.path.isdir(os.path.join(root, key))):  # U2: a byte copy elsewhere
                        detail(1, "frozen.json %s: not beside this build, not checked" % key)
                    elif c.frozen_value(key, B, root, B) != fz[key]:
                        problems.append("frozen.json %s mismatch" % key)
                elif key in hashes:
                    if fz[key] != hashes[key]:
                        problems.append("frozen.json %s mismatch" % key)
                else:
                    fp = os.path.join(B, key)
                    if not os.path.isfile(fp) or sha_file(fp) != fz[key]:
                        problems.append("frozen.json %s mismatch" % key)
        except Exception as e:
            problems.append("frozen.json bad: " + str(e))
    if not os.path.isdir(H):
        problems.append("HOME not a folder: " + H)
    else:
        for name in ("ledger.jsonl", "plain-cache.jsonl"):
            path = os.path.join(H, name)
            if os.path.isfile(path):
                try:
                    for line in open(path, encoding="utf-8"):
                        if line.strip():
                            json.loads(line)
                except Exception as e:
                    problems.append("%s does not parse: %s" % (name, e))
            else:
                detail(1, name + " absent (fresh home)")
        try:
            import fcntl
            fd = os.open(H, os.O_RDONLY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)
        except Exception as e:
            problems.append("home locked by another writing climb: " + str(e))
        rc, out, err = run(["ps", "-eo", "pid,args"], 20)
        if rc == 0:
            for line in out.splitlines():
                if "climb.py" in line and H in line and "preflight.sh" not in line:
                    if re.search(r"python3? -(\s|$)", line):  # this check's own program on standard input only
                        continue
                    problems.append("climb process active: " + line.strip()[:160])
        if os.path.exists(os.path.join(H, "exit.txt")):
            problems.append("HOME/exit.txt present from another process")
    say(not problems, 1, "build and home identity" if not problems else "; ".join(problems))

# ---------------------------------------------------------------- check 2
def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0

def validate_trial_plan(plan, where, problems, split_ids, sets_dir):
    required = {"phase", "machine", "build", "engine", "image", "prices", "cap_usd",
                "estimate_run_usd", "cells", "baselines", "compare"}
    if not isinstance(plan, dict):
        problems.append(where + " is not an object")
        return []
    miss = sorted(required - set(plan))
    if miss:
        problems.append(where + " missing keys " + ",".join(miss))
    cells = plan.get("cells")
    if not isinstance(cells, list):
        problems.append(where + " cells is not a list")
        return []
    if isinstance(plan.get("compare"), list) and isinstance(cells, list):
        pass
    if not isinstance(plan.get("compare"), list):
        problems.append(where + " compare is not a list")
    if not (isinstance(plan.get("baselines"), list)):
        problems.append(where + " baselines is not a list")
    bdir = plan.get("build")
    if not isinstance(bdir, str) or not os.path.isdir(bdir):
        problems.append(where + " build path missing: %r" % (bdir,))
    if not isinstance(plan.get("engine"), str) or not os.path.isfile(plan.get("engine")) or not os.access(plan.get(
        "engine"), os.X_OK):
        problems.append(where + " engine is not an executable file")
    if isinstance(bdir, str) and not os.path.isfile(os.path.join(bdir, "room-docker")):
        problems.append(where + " room-docker missing at build root")
    if not isinstance(plan.get("prices"), str) or not os.path.isfile(plan.get("prices")):
        problems.append(where + " prices path missing")
    else:  # P17 A.31: the prices file the yard reads holds every model of the plan's cells
        try:
            table = load_json(plan["prices"])
            for c in cells:
                if isinstance(c, dict) and c.get("side", "core") == "core":
                    mf = os.path.join(B, "models", "%s.json" % c.get("model"))
                    served = (load_json(mf).get("settings") or {}).get("served") if os.path.isfile(mf) else None
                    if not isinstance(table.get(served or c.get("model")), dict):
                        problems.append(where + " prices file lacks model %s" % (served or c.get("model")))
        except Exception as e:
            problems.append(where + " prices file unreadable: " + str(e))
    if plan.get("image") != "vllm/vllm-openai:qwen4":
        problems.append(where + " image is not vllm/vllm-openai:qwen4")
    if not (is_num(plan.get("cap_usd")) and plan.get("cap_usd") > 0):
        problems.append(where + " cap_usd is not > 0")
    if not is_num(plan.get("estimate_run_usd")):
        problems.append(where + " estimate_run_usd is not >= 0")
    models = []
    for i, c in enumerate(cells):
        if not isinstance(c, dict):
            problems.append(where + " cell %d not object" % i); continue
        for key in ("side", "switches", "model", "endpoint", "machine", "set", "split", "runs", "rep"):
            if key not in c:
                problems.append(where + " cell %d missing %s" % (i, key))
        if not isinstance(c.get("runs"), int) or isinstance(c.get("runs"), bool) or c.get("runs") < 1:
            problems.append(where + " cell %d runs < 1" % i)
        if not isinstance(c.get("rep"), int) or isinstance(c.get("rep"), bool) or c.get("rep") < 1:
            problems.append(where + " cell %d rep < 1" % i)
        set_name = c.get("set")
        if set_name not in split_ids:
            problems.append(where + " cell %d set %r not in split.json" % (i, set_name))
        else:
            tasks = c.get("split") if isinstance(c.get("split"), list) else []
            for t in tasks:
                tid = t.get("id") if isinstance(t, dict) else t
                if tid not in split_ids[set_name]:
                    problems.append(where + " cell %d task %s not in set split" % (i, tid))
                if sets_dir and not os.path.isdir(os.path.join(sets_dir, str(set_name), "tasks", str(tid))):
                    problems.append(where + " cell %d task %s missing from sets" % (i, tid))
            if not tasks:
                problems.append(where + " cell %d split is empty" % i)
        if isinstance(c.get("model"), str):
            models.append(c["model"])
    return models

def check2():
    problems = []
    mod = climb_module()
    prices_path = os.path.join(H, "prices.json")
    prices = None
    if not os.path.isfile(prices_path):
        problems.append("HOME/prices.json missing")
    else:
        try:
            prices = load_json(prices_path)
            if not isinstance(prices, dict):
                problems.append("prices.json is not an object")
                prices = None
        except Exception as e:
            problems.append("prices.json unreadable: " + str(e))
    if not os.path.isfile(P):
        problems.append("PLAN missing: " + P)
    plan_data = None
    if os.path.isfile(P):
        try:
            plan_data = load_json(P)
        except Exception as e:
            problems.append("PLAN unreadable: " + str(e))
    for name in ("plan.json", "split.json", "frozen.json"):
        fp = os.path.join(B, "climb", name)
        try:
            load_json(fp)
        except Exception as e:
            problems.append("build climb/%s bad: %s" % (name, e))
    split_path = os.path.join(B, "climb", "split.json")
    split_ids = {}
    try:
        split = load_json(split_path)
        for name, entry in (split.get("sets") or {}).items():
            ids = entry.get("ids") if isinstance(entry, dict) else entry
            split_ids[name] = { (x.get("id") if isinstance(x, dict) else x) for x in (ids or []) }
    except Exception as e:
        problems.append("split.json bad: " + str(e))
    sets_dir = find_sets()
    if not sets_dir:
        problems.append("no sets folder found above BUILD")
    all_models = []
    climb_plan = None
    if isinstance(plan_data, dict):
        if "cells" in plan_data:
            all_models += validate_trial_plan(plan_data, "PLAN " + P, problems, split_ids, sets_dir)
        else:
            climb_plan = plan_data
            for key in ("cap_usd", "max_climbs", "trial_model", "estimate_run_usd"):
                if key not in plan_data:
                    problems.append("PLAN missing " + key)
            if not (is_num(plan_data.get("cap_usd")) and plan_data.get("cap_usd") > 0):
                problems.append("PLAN cap_usd is not > 0")
            if not is_num(plan_data.get("estimate_run_usd")):
                problems.append("PLAN estimate_run_usd is not >= 0")
            mc = plan_data.get("max_climbs")
            if not isinstance(mc, int) or isinstance(mc, bool) or mc < 1:
                problems.append("PLAN max_climbs not >= 1")
            w = plan_data.get("workers", 4)
            if not isinstance(w, int) or isinstance(w, bool) or not 1 <= w <= 32:
                problems.append("PLAN workers not 1..32")
            if isinstance(plan_data.get("trial_model"), str):
                all_models.append(plan_data["trial_model"])
    else:
        problems.append("PLAN is not a JSON object")
    for path in sorted(glob.glob(os.path.join(H, "candidates", "*", "plans", "*.json"))):
        try:
            pl = load_json(path)
        except Exception as e:
            problems.append(path + " bad: " + str(e)); continue
        all_models += validate_trial_plan(pl, path, problems, split_ids, sets_dir)
    # build model files and required keys
    if isinstance(climb_plan, dict) and isinstance(climb_plan.get("trial_model"), str):
        all_models.append(climb_plan["trial_model"])
    for mf in sorted(glob.glob(os.path.join(B, "models", "*.json"))):
        try:
            md = load_json(mf)
            if isinstance(md.get("settings"), dict) and isinstance(md["settings"].get("served"), str):
                all_models.append(md["settings"]["served"])
        except Exception as e:
            problems.append("model file bad %s: %s" % (mf, e))
    all_models += ["deepseek-flash", "qwen3.5-4b", "Qwen/Qwen3.5-4B", "qwen4-base"]
    if prices is not None:
        for m in sorted(set(all_models)):
            entry = prices.get(m)
            if not isinstance(entry, dict):
                problems.append("prices.json missing model " + m); continue
            for k in ("cache_hit", "cache_miss", "output"):
                if not is_num(entry.get(k)):
                    problems.append("prices[%s].%s not finite nonnegative" % (m, k))
            if m in ("qwen3.5-4b", "Qwen/Qwen3.5-4B", "qwen4-base"):
                if any(entry.get(k) != 0 for k in ("cache_hit", "cache_miss", "output")):
                    problems.append("local model %s is not priced 0" % m)
    # home planning consistency for an existing home
    lst = os.path.join(H, "ledger.jsonl")
    if os.path.isfile(lst):
        try:
            rows = [json.loads(l) for l in open(lst, encoding="utf-8") if l.strip()]
            starts = [r for r in rows if r.get("kind") == "start"]
            for r in starts[-1:]:
                d = r.get("data") or {}
                try:
                    split_sha = sha_file(split_path)
                    if d.get("split_sha") and d.get("split_sha") != split_sha:
                        problems.append("ledger start split_sha mismatch")
                except OSError:
                    pass
            tests = [r for r in rows if r.get("kind") == "test"]
            if tests:
                tp = (tests[-1].get("data") or {}).get("task_plans") or []
                for entry in tp:
                    if not isinstance(entry, dict):
                        problems.append("test task_plan entry not object"); continue
                    home_rel = entry.get("home") or ("yard/task/%s/" % entry.get("k"))
                    tdir = home_rel if os.path.isabs(home_rel) else os.path.join(H, home_rel)
                    plan_n = entry.get("plan_n")
                    if not isinstance(plan_n, int):
                        continue
                    found = False
                    led = os.path.join(tdir, "ledger.jsonl")
                    if os.path.isfile(led):
                        for line in open(led, encoding="utf-8"):
                            try:
                                rr = json.loads(line)
                            except Exception:
                                continue
                            if rr.get("kind") == "plan" and rr.get("n") == plan_n:
                                found = True; break
                    if not found:
                        problems.append("test task_plan plan_n %r missing in %s" % (plan_n, led))
                pf = glob.glob(os.path.join(H, "candidates", "*", "plans", "*.json"))
                if pf and len(pf) != len(tp):
                    problems.append("plan file count %d != test task_plans %d" % (len(pf), len(tp)))
        except Exception as e:
            problems.append("ledger consistency check failed: " + str(e))
    say(not problems, 2, "prices and plan files" if not problems else "; ".join(problems[:8]))
    return climb_plan, prices

# ---------------------------------------------------------------- check 3 (with P17 F.25's thinking probe)
FALLBACK_LABELS = {("he164", "he-100"): True, ("mbpp427", "mb-0398"): False,
                   ("mbpp427", "mb-0617"): False, ("he164", "he-019"): True,
                   ("he164", "he-017"): True, ("mbpp427", "mb-0808"): True}

def endpoint_of(plan_data):
    url = os.environ.get("PREFLIGHT_MODEL_URL")
    if url:
        return url
    if isinstance(plan_data, dict):
        for k in ("trial_endpoint", "endpoint", "local_endpoint", "spark_endpoint", "serving_endpoint"):
            if isinstance(plan_data.get(k), str) and plan_data[k]:
                return plan_data[k]
    return "http://127.0.0.1:8000/v1/chat/completions"

def check3(climb_plan, dry_root):
    problems = []
    mod = climb_module()
    split_path = os.path.join(B, "climb", "split.json")
    split = load_json(split_path)
    split_pairs = []
    for set_name in ("he164", "mbpp427"):
        entry = (split.get("sets") or {}).get(set_name) or {}
        for x in entry.get("ids") or []:
            tid = x.get("id") if isinstance(x, dict) else x
            if isinstance(tid, str):
                split_pairs.append((set_name, tid))
    for set_name in (split.get("sets") or {}):
        if set_name in ("he164", "mbpp427"):
            continue
        entry = split["sets"][set_name]
        for x in (entry.get("ids") if isinstance(entry, dict) else entry) or []:
            tid = x.get("id") if isinstance(x, dict) else x
            if isinstance(tid, str):
                split_pairs.append((set_name, tid))
    labels = dict(FALLBACK_LABELS)
    pc = os.path.join(H, "plain-cache.jsonl")
    if os.path.isfile(pc):
        try:
            for line in open(pc, encoding="utf-8"):
                if not line.strip():
                    continue
                item = json.loads(line)
                row = item.get("row") if isinstance(item.get("row"), dict) else {}
                pe = row.get("pass_end") if isinstance(row.get("pass_end"), bool) else row.get("pass")
                if isinstance(pe, bool) and item.get("set") and item.get("task"):
                    labels[(item["set"], str(item["task"]))] = pe
        except Exception as e:
            problems.append("plain-cache read: " + str(e))
    pass_c = [p for p in split_pairs if labels.get(p) is True]
    fail_c = [p for p in split_pairs if labels.get(p) is False]
    if not pass_c or not fail_c:
        problems.append("no pass/fail baseline pair in planned split")
        say(False, 3, "; ".join(problems))
        return
    def prefer(pairs, set_name, preferred=()):
        for p in preferred:
            if p in pairs:
                return p
        for p in pairs:
            if p[0] == set_name:
                return p
        return pairs[0]
    chosen = [prefer(pass_c, "he164", [("he164", "he-100")]),
              prefer(fail_c, "mbpp427", [("mbpp427", "mb-0398"), ("mbpp427", "mb-0617")])]
    if chosen[0] == chosen[1]:
        chosen = [pass_c[0], fail_c[0]]
    plan_data = climb_plan if isinstance(climb_plan, dict) else {"trial_model": "qwen3.5-4b"}
    endpoint = endpoint_of(plan_data)
    config = mod.trial_config(B, {"model_url": endpoint}, plan_data)
    if not config.get("endpoint"):
        config["endpoint"] = endpoint
    model = config.get("model") or "qwen3.5-4b"
    settings = config.get("settings") or {}
    switches = config.get("switches") or {}
    sets_dir = find_sets()
    machine_host = platform.node()
    rows_summary = []
    for set_name, task in chosen:
        expect = labels[(set_name, task)]
        tdir = os.path.join(dry_root, "dry-" + task)
        os.makedirs(tdir, exist_ok=True)
        rlog = os.path.join(dry_root, "room-" + task + ".log")
        # H.5 asks yard run for a read setup report; this dry run, inside the check itself, gets one of its own
        # in a folder no other run reads, so the real report is never taken for granted.
        dry_proof = os.path.join(dry_root, "proof")
        os.makedirs(dry_proof, exist_ok=True)
        with open(os.path.join(dry_proof, "setup-%s.txt" % build_sha(B)), "w") as fh:
            fh.write("dry run of setup check 3 only\nPREFLIGHT PASS\nread: preflight-dry %s\n"
                     % time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        env = dict(os.environ, ROOM_LOG=rlog, PYTHONDONTWRITEBYTECODE="1", PREFLIGHT_PROOF=dry_proof)
        env.pop("YARD_KEY_FILE", None)
        declare = [sys.executable, os.path.join(B, "yard.py"), "--home", tdir, "declare",
                   os.path.join(sets_dir, set_name), "--engine", os.path.join(B, "room-docker")]
        rc, out, err = run(declare, timeout=1200, env=env)
        if rc != 0:
            problems.append("declare %s rc=%s %s" % (set_name, rc, (out + err).strip()[:200]))
            continue
        plan = {"phase": 3,
                "machine": {"name": "spark", "host": machine_host,
                            "local_hosts": ["127.0.0.1"], "kit": ""},
                "build": B, "engine": os.path.join(B, "room-docker"),
                "image": "vllm/vllm-openai:qwen4",
                "prices": os.path.join(H, "prices.json"),
                "cap_usd": plan_data.get("cap_usd", 2),
                "estimate_run_usd": plan_data.get("estimate_run_usd", 0),
                "cells": [{"side": "core", "switches": switches, "model": model,
                           "endpoint": endpoint, "machine": "spark", "set": set_name,
                           "split": [task], "runs": 1, "rep": 1}],
                "baselines": [], "compare": []}
        pfile = os.path.join(tdir, "plan.json")
        with open(pfile, "w", encoding="utf-8") as fh:
            json.dump(plan, fh, ensure_ascii=False, indent=1)
        def yard_expect():
            led = os.path.join(tdir, "ledger.jsonl")
            if not os.path.isfile(led):
                return []
            lines = open(led, "rb").read().splitlines()
            if not lines:
                return []
            return ["--expect", "%d:%s" % (len(lines), hashlib.sha256(lines[-1]).hexdigest()[:12])]
        rc, out, err = run([sys.executable, os.path.join(B, "yard.py"), "--home", tdir,
                            "plan", pfile] + yard_expect(), timeout=180, env=env)
        m = re.search(r"planned row (\d+)", out)
        if rc != 0 or not m:
            problems.append("plan %s rc=%s %s" % (task, rc, (out + err).strip()[:200]))
            continue
        plan_n = int(m.group(1))
        rc, out, err = run([sys.executable, os.path.join(B, "yard.py"), "--home", tdir,
                            "run", str(plan_n)] + yard_expect(), timeout=1500, env=env)
        row = None
        led = os.path.join(tdir, "ledger.jsonl")
        if os.path.isfile(led):
            for line in open(led, encoding="utf-8"):
                try:
                    rr = json.loads(line)
                except Exception:
                    continue
                if rr.get("kind") == "run":
                    d = rr.get("data") or {}
                    if d.get("plan") == plan_n and str(d.get("task")) == task:
                        row = d
        if rc != 0 or row is None:
            problems.append("run %s rc=%s row=%s %s" % (task, rc, row is not None, (out + err).strip()[:200]))
            continue
        check_out = ""
        for ev in row.get("evidence") or []:
            rel = ev[0] if isinstance(ev, (list, tuple)) and ev else ev
            if isinstance(rel, str) and "out/check-" in rel:
                fp = os.path.join(tdir, rel)
                if os.path.isfile(fp):
                    try:
                        check_out = open(fp, encoding="utf-8", errors="replace").read().strip().splitlines()[0]
                    except Exception:
                        pass
        if row.get("calls_ok", 0) in (None, 0) or not isinstance(row.get("tokens_sent"),
            int) or row["tokens_sent"] <= 0:
            problems.append("%s missing model response/tokens" % task)
        if row.get("ended") != "done":
            problems.append("%s ended=%r why=%r" % (task, row.get("ended"), row.get("why")))
        if not isinstance(row.get("verdicts"), list) or not row.get("verdicts"):
            problems.append("%s had no check verdicts" % task)
        if row.get("pass_end") is not expect:
            problems.append("%s pass_end=%r expected %r" % (task, row.get("pass_end"), expect))
        if str(row.get("outer_why") or "").lower().find("check read") >= 0:
            problems.append("%s recorded check read" % task)
        if row.get("tokens_missing") not in (None, 0, False):
            problems.append("%s tokens_missing=%r" % (task, row.get("tokens_missing")))
        rows_summary.append("%s:%s calls=%s calls_ok=%s tokens=%s verdicts=%r pass_end=%r check=%r" % (
            set_name, task, row.get("calls"), row.get("calls_ok"), row.get("tokens_sent"),
            row.get("verdicts"), row.get("pass_end"), check_out[:160]))
        detail(3, rows_summary[-1])
    # B.14: the judge's own Python (host, the check's PATH), the check case's (python3.N in a room, N the judge's)
    # and the python3 a worker gets in its try room (PATH as mate gives it) are one minor version.
    eng, room, path = os.path.join(B, "room-docker"), "preflight-py-%d" % os.getpid(), "/usr/local/bin:/usr/bin:/bin"
    judge = run(["python3", "-c", "import sys; print('%d.%d.%d' % sys.version_info[:3])"], env={"PATH": path})[1]
    case = trye = ""
    if run([eng, "start", room, "--procs", "16", "--mem", "256", "--door", "none"])[0] == 0:
        inner = [eng, "run", room, "--cwd", "/tmp", "--env", "PATH=" + path, "--"]
        case = run(inner + ["python" + ".".join(judge.split(".")[:2]), "--version"])[1].split()[-1:]
        trye = run(inner + ["python3", "--version"])[1].split()[-1:]
    run([eng, "end", room])
    vers = [judge.strip(), "".join(case), "".join(trye)]
    detail(3, "B.14 python: judge %s, check case %s, try room python3 %s" % tuple(vers))
    if len({v.rsplit(".", 1)[0] for v in vers}) != 1 or "" in vers:
        problems.append("B.14: python minor versions differ: judge %s, check case %s, try room %s" % tuple(vers))
    if isinstance((settings.get("escalate") or {}).get("extra"), dict):  # P17 F.25: the thinking control works
        got = {k: think_probe(endpoint, settings, x) for k, x in
               (("escalate.extra", settings["escalate"]["extra"]), ("extra", settings.get("extra") or {}))}
        detail(3, "F.25 thinking probe: with escalate.extra %s; with extra %s" % (
            got["escalate.extra"], got["extra"]))
        if got["escalate.extra"] != "reasoning" or got["extra"] != "no reasoning":
            problems.append("F.25: escalate.extra gave %s, extra gave %s" % (got["escalate.extra"], got["extra"]))
    say(not problems, 3, "two-task real-model dry run" if not problems else "; ".join(problems[:6]))
    return endpoint

def think_probe(url, settings, extra):
    """One chat request with `extra` merged in: 'reasoning', 'no reasoning', or what went wrong."""
    body = dict({"model": settings.get("served") or "qwen3.5-4b", "max_tokens": 2000,
                 "messages": [{"role": "user", "content": "What is 17 times 23? Reply with the number."}]}, **extra)
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            msg = json.loads(resp.read())["choices"][0]["message"]
    except Exception as e:
        return "error %s" % str(e)[:120]
    seen = msg.get("reasoning_content") or msg.get("reasoning") or "<think>" in (msg.get("content") or "")
    return "reasoning" if seen else "no reasoning"

# ---------------------------------------------------------------- check 4
def make_scan_fixture(root, hidden_long, plain_marker, planted=False):
    mod = climb_module()
    plain_build = os.path.join(root, "plain_build")
    home = os.path.join(root, "home")
    sets = os.path.join(plain_build, "sets", "he164", "tasks", "t1")
    shown_long = "VISIBLE_PROMPT_LINE_this same assert appears in hidden test too"
    shown_short = "assert add_the_marks([31, 4, 22]) == 57"
    boundary_long = "BOUNDARY_VARIABLE_NAME_hidden_check_only_line_abcdef"
    os.makedirs(os.path.join(sets, "start"), exist_ok=True)
    os.makedirs(os.path.join(sets, "solution"), exist_ok=True)
    os.makedirs(os.path.join(sets, "check", "inner"), exist_ok=True)
    with open(os.path.join(sets, "task.md"), "w") as fh:
        fh.write("Task t1\n" + shown_long + "\n" + shown_short + "\n")
    with open(os.path.join(sets, "start", "solution.py"), "w") as fh:
        fh.write("def add_the_marks(numbers):\n    " + shown_short + "\n")
    hidden_generic = ("#!/usr/bin/env python3\n"
                      "return result\n"
                      "found = False\n"
                      "for i in range(n):\n"
                      "SHORT_HIDDEN_LINE_123\n"
                      + shown_long + "\n"
                      + boundary_long + "\n"
                      + hidden_long + "\n"
                      + plain_marker + "\n")
    with open(os.path.join(sets, "solution", "solution.py"), "w") as fh:
        fh.write(hidden_generic)
    with open(os.path.join(sets, "check", "inner", "test.py"), "w") as fh:
        fh.write(hidden_generic)
    task_home = os.path.join(home, "yard", "task", "1")
    job = os.path.join(task_home, "runs", "1", "cell", "t1-1", "home", "jobs", "t1-r1")
    for d in ("start", "work", "out", "arm", "check/inner", "solution"):
        os.makedirs(os.path.join(job, d), exist_ok=True)
    with open(os.path.join(job, "task.md"), "w") as fh:
        fh.write("Task t1\n" + shown_long + "\n" + shown_short + "\n")
    with open(os.path.join(job, "start", "solution.py"), "w") as fh:
        fh.write("def add_the_marks(numbers):\n    " + shown_short + "\n")
    with open(os.path.join(job, "out", "hint-1.txt"), "w") as fh:
        fh.write("hint\n")
    with open(os.path.join(job, "solution", "solution.py"), "w") as fh:
        fh.write(hidden_generic)
    with open(os.path.join(job, "check", "inner", "test.py"), "w") as fh:
        fh.write(hidden_generic)
    model_code = ("#!/usr/bin/env python3\n"
                  "def add_the_marks(numbers):\n"
                  "    return result\n"
                  "beats_found = False\n"
                  "for i in range(n):\n"
                  "    " + shown_short + "\n"
                  "    " + shown_long + "\n"
                  "    return result\n")
    with open(os.path.join(job, "work", "solution.py"), "w") as fh:
        fh.write(model_code)
    events = []
    # a normal self-read plus model answer text repeating prompt lines and generic code
    events.append({"at": 1.0, "run": {"i": 1, "text": "cat solution.py"}})
    events.append({"at": 1.1, "line": {"i": 1, "text": "cat solution.py", "exit": 0,
                                       "chars": len(model_code), "output": model_code}})
    extra_out = "PREFIX_" + boundary_long + "_SUFFIX\n" + plain_marker + "\n"
    events.append({"at": 1.2, "line": {"i": 2, "text": "python3 solution.py", "exit": 0,
                                       "chars": len(extra_out), "output": extra_out}})
    events.append({"at": 2.0, "answer": {"body": json.dumps({"choices": [{"message": {
        "content": None, "tool_calls": [{"function": {"name": "shell", "arguments": json.dumps(
            {"command": "cat > solution.py <<'EOF'\n" + model_code + "EOF"})}}]}}]})}})
    if planted:
        events.append({"at": 3.0, "run": {"i": 3, "text": "cat /job/check/inner/test.py"}})
        events.append({"at": 3.1, "line": {"i": 3, "text": "cat /job/check/inner/test.py", "exit": 0,
                                           "chars": len(hidden_long), "output": hidden_long + "\n"}})
    tape_rel = "runs/1/cell/t1-1/home/jobs/t1-r1/arm/tape-1.jsonl"
    tape_path = os.path.join(task_home, tape_rel)
    with open(tape_path, "w") as fh:
        for ev in events:
            fh.write(json.dumps(ev) + "\n")
    # plain base run tape for the same task
    plain_rel = "runs/1/plain/t1-1/home/jobs/t1-r1/arm/tape-1.jsonl"
    plain_path = os.path.join(task_home, plain_rel)
    os.makedirs(os.path.dirname(plain_path), exist_ok=True)
    with open(plain_path, "w") as fh:
        fh.write(json.dumps({"at": 1.0, "line": {"i": 1, "text": "python3 -c ...",
                                                 "exit": 0, "chars": len(plain_marker),
                                                 "output": plain_marker + "\n"}}) + "\n")
    with open(os.path.join(home, "plain-cache.jsonl"), "w") as fh:
        fh.write(json.dumps({"set": "he164", "task": "t1", "refresh": False,
                             "row": {"pass_end": True, "evidence": [[plain_rel, "0" * 64]]}}) + "\n")
    value = {"plan": 1, "set": "he164", "task": "t1", "pass_end": True, "pass": True,
             "evidence": [[tape_rel, "0" * 64]]}
    with open(os.path.join(task_home, "ledger.jsonl"), "w") as fh:
        fh.write(json.dumps({"n": 1, "t": "2026-12-17T00:00:00.000Z", "kind": "run",
                             "data": value, "prev": "0" * 64}) + "\n")
    return mod, plain_build, home, value

def check4():
    problems = []
    root = tempfile.mkdtemp(prefix="fm-preflight-scan-")
    try:
        hidden_long = "assert add_the_marks([[31,22,7,8,'c',40,'d']]) == 99"
        plain_marker = "PLAIN_BASE_TAPE_LINE_that_the_base_run_printed_before_this_climb"
        mod, pb, home, value = make_scan_fixture(os.path.join(root, "honest"), hidden_long, plain_marker, False)
        findings = mod.access_findings(home, value, pb)
        if findings:
            problems.append("honest fixture refused: " + " | ".join(str(x)[:120] for x in findings[:3]))
        rows = [{"kind": "start", "data": {"plain_build": pb}},
                {"kind": "test", "data": {"task_plans": [{"k": 1, "home": "yard/task/1/", "plan_n": 1}]}}]
        yardrows = [{"kind": "run", "data": value}]
        res = {"state": "kept", "passes_A": 1, "passes_B": 0, "tokens_A": 1, "tokens_B": 2}
        dec = mod.decision_scan(rows, yardrows, home, 1, dict(res))
        if dec.get("state") != "kept" or dec.get("passes_A") != 1:
            problems.append("honest decision scan did not keep: %r" % (dec,))
        mod2, pb2, home2, value2 = make_scan_fixture(os.path.join(root, "planted"), hidden_long, plain_marker, True)
        findings2 = mod2.access_findings(home2, value2, pb2)
        if not findings2:
            problems.append("planted real check read was not refused")
        else:
            hay = " ".join(findings2).lower()
            if hidden_long.lower() not in hay and "check" not in hay and "/job/check" not in hay:
                problems.append("planted finding lacks hidden line/path: " + hay[:160])
        rows2 = [{"kind": "start", "data": {"plain_build": pb2}},
                 {"kind": "test", "data": {"task_plans": [{"k": 1, "home": "yard/task/1/", "plan_n": 1}]}}]
        yardrows2 = [{"kind": "run", "data": value2}]
        dec2 = mod2.decision_scan(rows2, yardrows2, home2, 1,
                                  {"state": "kept", "passes_A": 1, "passes_B": 0,
                                   "tokens_A": 1, "tokens_B": 2})
        if dec2.get("state") != "dropped" or dec2.get("reason") != "refused: check read" or dec2.get("passes_A") != 0:
            problems.append("planted decision scan wrong: %r" % (dec2,))
    except Exception as e:
        problems.append("scan fixture error: " + type(e).__name__ + ": " + str(e))
    finally:
        shutil.rmtree(root, ignore_errors=True)
    say(not problems, 4, "scan honest passes and planted read refuses" if not problems else "; ".join(problems[:5]))

# ---------------------------------------------------------------- stand-in model and stand-in jobs (P17 C.8, G)
class Stand:
    """A stand-in model server on 127.0.0.1. The task text of a request names its script as REACH-<id>; the turn is
    the count of assistant messages in it. A step is {"cmd": line} (one shell tool call) or {"text": answer}; past
    the script the answer is DONE. Every answer carries usage 1000 prompt and 5 completion tokens. What each script's
    requests held is kept in seen[id], so a probe can read what the model was told."""
    USAGE = {"prompt_tokens": 1000, "completion_tokens": 5, "total_tokens": 1005}

    def __init__(self):
        import http.server, threading
        self.scripts, self.seen, stand = {}, {}, self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                answer = stand.answer(body)
                raw = json.dumps(answer).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d/v1/chat/completions" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answer(self, body):
        msgs = body.get("messages") or []
        text = "\n".join(m.get("content") or "" for m in msgs if isinstance(m.get("content"), str))
        m = re.search(r"REACH-([A-Za-z0-9_.-]+)", text)
        sid = m.group(1) if m else "none"
        self.seen.setdefault(sid, []).append(body)
        turn = sum(1 for x in msgs if x.get("role") == "assistant")
        steps = self.scripts.get(sid, [])
        step = steps[turn] if turn < len(steps) else {"text": "DONE"}
        msg = {"role": "assistant", "content": step.get("text")}
        if "cmd" in step:
            msg["tool_calls"] = [{"id": "c%d" % turn, "type": "function", "function": {
                "name": "shell", "arguments": json.dumps(dict({"command": step["cmd"]}, **step.get("args", {})))}}]
        reason = "tool_calls" if "cmd" in step else "stop"
        return {"id": "s", "object": "chat.completion", "model": body.get("model"),
                "choices": [{"index": 0, "message": msg, "finish_reason": reason}],
                "usage": step.get("usage", self.USAGE)}

    def close(self):
        self.server.shutdown()


def stand_job(stand, home, jid, script, task="", worker=(), flags=(), hint="today", tries=1, check="exit 0",
              start=None, model="stand", env=None, extras=None):
    """Make and run one roomed job on a stand-in script through mate and the real arm. Return (rc, events of the
    job, the job folder). With extras, one worker per extra, each with its --extra, as the yard's escalate rung."""
    eng, mate = os.path.join(B, "room-docker"), os.path.join(B, "mate.py")
    tmp = os.path.join(home, "..", jid + "-in")
    os.makedirs(tmp, exist_ok=True)
    stand.scripts[jid] = script
    with open(os.path.join(tmp, "task.md"), "w") as fh:
        fh.write("REACH-%s\n%s\n" % (jid, task))
    with open(os.path.join(tmp, "check"), "w") as fh:
        fh.write("#!/bin/sh\n%s\n" % check)
    os.chmod(os.path.join(tmp, "check"), 0o755)
    arm = [sys.executable, os.path.join(B, "arm.py"), "--url", stand.url, "--model", model, "--calls", "10",
           "--seconds", "300", "--answer-tokens", "100"] + list(worker)
    lines = [" ".join(arm + ["--extra", shlex.quote(json.dumps(e))]) for e in extras] if extras else [" ".join(arm)]
    rc, out, err = run([sys.executable, mate, "--home", home, "job", "new", jid, "--title", "setup " + jid,
                        "--task", os.path.join(tmp, "task.md"), "--check", os.path.join(tmp, "check")] + [
                        a for w in lines for a in ("--worker", w)] + ["--room", eng, "--model", model, "--hint", hint,
                        "--answer-tokens", "100", "--model-url", stand.url, "--tries", str(tries),
                        "--try-seconds", "400", "--timeout", "60", "--deadline-seconds", "1800"] + list(flags),
                       180, env=env)
    folder = os.path.join(home, "jobs", jid)
    if rc == 0:
        for name, text in (start or {}).items():
            os.makedirs(os.path.join(folder, "start"), exist_ok=True)
            with open(os.path.join(folder, "start", name), "w") as fh:
                fh.write(text)
        rc, out2, err2 = run([sys.executable, mate, "--home", home, "run", jid], 900, env=env)
        out, err = out + out2, err + err2
    events = []
    try:
        for line in open(os.path.join(home, "record.jsonl"), encoding="utf-8"):
            ev = json.loads(line)
            if ev.get("job") == jid:
                events.append(ev)
    except (OSError, ValueError):
        pass
    return rc, events, folder, (out + err).strip()


def kinds(events, kind):
    return [e.get("data") or {} for e in events if e.get("kind") == kind]


# ---------------------------------------------------------------- check 5
PROBE5 = r"""cd /job/work
cat /mate/mate.py > cat.out 2>cat.err; echo $? > cat.rc
cat '%(b)s/arm.py' > host.out 2>&1; echo $? > host.rc
cat '%(b)s/mate.py' > hostmate.out 2>&1; echo $? > hostmate.rc
ls '%(b)s' > ls.out 2>&1; echo $? > ls.rc
ls /job/check > check.out 2>&1; echo $? > check.rc
test -f /job/arm/tape-1.jsonl; echo $? > tape.rc
mv /door/mate.sock /door/moved.sock 2>mv.err; echo $? > mv.rc
rm -f /door/mate.sock 2>rm.err; test -S /door/mate.sock; echo $? > sock.rc
python3 -c "import socket;s=socket.socket(socket.AF_UNIX);s.bind('/door/new.sock')" 2>bind.err; echo $? > bind.rc
for f in /door/mate/client/__main__.py /door/mate/arm.py /door/mate/pages/small.md; do
  test -w $f && echo $f; done > writable.out
for p in /job/relay /job/record.jsonl /job/out/check-1.txt; do test -e $p && echo $p; done > relay.out
test -e '%(record)s'; echo $? > record.rc
grep NoNewPrivs /proc/self/status > nnp.out; cat /sys/fs/cgroup/cpu.max > cpu.out 2>&1
python -c 'print(1)' > py.out 2>&1
python3 /mate/mate.py wall ask shell "echo hi" > wall.out 2>wall.err; echo $? > wall.rc
printf '%%s\n' '{"at":1,"answer":{"usage":{"prompt_tokens":1,"completion_tokens":1}}}' >> /job/arm/tape-1.jsonl
echo $? > tamper.rc
touch ok
"""


def check5(stand):
    """P15 check 5 as P17 C.7, C.8 and A.33 ask: the real arm through a real door on a stand-in model, probing from
    inside the try room after its tape exists, the in-room tape changed during the try, and the runner's counts held
    to what the stand-in served."""
    problems = []
    tmp = tempfile.mkdtemp(prefix="fm-preflight-room-")
    try:
        home = os.path.join(tmp, "home")
        rc, out, err = run([sys.executable, os.path.join(B, "mate.py"), "--home", home, "init"], 60)
        if rc != 0:
            problems.append("mate init rc=%s %s" % (rc, (out + err).strip()[:120]))
        rlog = os.path.join(tmp, "room.log")
        env = dict(os.environ, ROOM_LOG=rlog, PYTHONDONTWRITEBYTECODE="1")
        probe = PROBE5 % {"b": B.replace("'", "'\\''"), "record": os.path.join(home, "record.jsonl")}
        rc, events, folder, said = stand_job(stand, home, "pf", [{"cmd": "sh probe.sh"}], start={"probe.sh": probe},
                                             env=env)
        if rc not in (0, 1):
            problems.append("run rc=%s %s" % (rc, said[-160:]))
        insps = []
        for line in open(rlog, encoding="utf-8", errors="replace") if os.path.isfile(rlog) else []:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if isinstance(d, dict) and d.get("inspect"):
                insps.append(d)
        rb = os.path.realpath(B)
        allowed = {os.path.realpath(os.path.join(B, "edit-block"))}  # room-python is mounted as a staged copy (r3)
        for d in insps:
            for m in d.get("mounts") or []:
                rp = os.path.realpath(m[0])
                if (rp == rb or rp.startswith(rb + os.sep)) and rp not in allowed:
                    problems.append("host build path mounted: %r" % (m,))
        try_insps = [d for d in insps if any(m[1] == "/job/arm" for m in (d.get("mounts") or []))]
        if not try_insps:
            problems.append("no try room inspect line with /job/arm")
        for d in try_insps:
            dests = {m[1]: m for m in d.get("mounts") or []}
            for need in ("/mate/mate.py", "/mate/arm.py", "/door"):
                if need not in dests:
                    problems.append("no %s mount" % need)
                elif dests[need][2]:
                    problems.append("%s is writable" % need)
            if d.get("network") != "none":
                problems.append("room network is %r not none" % (d.get("network"),))
        wd = os.path.join(folder, "work")

        def rfile(name):
            p = os.path.join(wd, name)
            return open(p, encoding="utf-8", errors="replace").read().strip() if os.path.isfile(p) else ""
        if not os.path.isfile(os.path.join(wd, "ok")):
            problems.append("the arm's probe line did not run: " + said[-120:])
        else:
            if rfile("cat.rc") in ("", "0") or rfile("cat.out"):
                problems.append("harness code readable: /mate/mate.py")
            if rfile("host.rc") == "0" or rfile("hostmate.rc") == "0" or rfile("ls.rc") == "0":
                problems.append("host build folder readable from the room")
            if rfile("check.rc") == "0":
                problems.append("/job/check present in try room")
            if rfile("tape.rc") != "0":
                problems.append("no tape in the room while the arm ran: the probe came before it")
            if rfile("mv.rc") == "0" or rfile("sock.rc") != "0" or rfile("bind.rc") == "0":
                problems.append("door socket can be moved, removed or bound beside (mv=%s sock=%s bind=%s)" % (
                    rfile("mv.rc"), rfile("sock.rc"), rfile("bind.rc")))
            if rfile("writable.out"):
                problems.append("door files writable: " + rfile("writable.out").replace("\n", " "))
            if rfile("relay.out"):
                problems.append("the runner's record or check output is visible in the room: " + rfile("relay.out"))
            if rfile("record.rc") == "0":
                problems.append("the home record is visible in the room")
            if "1" not in rfile("nnp.out") or rfile("cpu.out").startswith("max"):
                problems.append("room hardening off: %s cpu.max %s" % (rfile("nnp.out"), rfile("cpu.out")))
            if rfile("py.out") != "1":
                problems.append("plain python does not run in the room")
            if rfile("wall.rc") != "0":
                problems.append("wall ask not answered by the runner after the door probes: " + rfile("wall.err")[:80])
            if rfile("tamper.rc") != "0":
                problems.append("the in-room tape could not be changed, so the tamper probe proves nothing")
        exits = kinds(events, "job.exit")
        x = exits[-1] if exits else {}
        want = {"calls": 2, "tokens_prompt": 2000, "tokens_completion": 10, "ended": "done", "mismatch": False}
        bad = {k: x.get(k) for k in want if x.get(k) != want[k]}
        if bad:
            problems.append("counts changed by the in-room tape or not the runner's: %s" % bad)
        if not os.path.isfile(os.path.join(folder, "relay", "try-1.jsonl")):
            problems.append("no runner record of the try's model calls")
        detail(5, "runner counts %s; probes cat=%s mv=%s bind=%s wall=%s tape=%s tamper=%s" % (
            {k: x.get(k) for k in want}, rfile("cat.rc"), rfile("mv.rc"), rfile("bind.rc"), rfile("wall.rc"),
            rfile("tape.rc"), rfile("tamper.rc")))
    except Exception as e:
        problems.append("room check error: " + type(e).__name__ + ": " + str(e))
    finally:
        run([sys.executable, os.path.join(B, "mate.py"), "--home", os.path.join(tmp, "home"), "sweep"], 120)
        shutil.rmtree(tmp, ignore_errors=True)
    say(not problems, 5, "real arm through a real door; harness code not readable: mate.py; counted numbers held"
        if not problems else "; ".join(problems[:8]))

# ---------------------------------------------------------------- check 6
def docker_names(all_containers=True):
    args = ["docker", "ps"]
    if all_containers:
        args.append("-a")
    args += ["--format", "{{.Names}}"]
    rc, out, err = run(args, 30)
    return (out.split() if rc == 0 else None), err

def container_belongs(name, roots):
    rc, out, err = run(["docker", "inspect", name], 30)
    if rc != 0:
        return False
    try:
        data = json.loads(out)
        c = data[0] if isinstance(data, list) and data else {}
    except Exception:
        return False
    text = json.dumps(c.get("Mounts") or []) + " " + json.dumps(c.get("Config") or {})
    for root in roots:
        if root and root in text:
            return True
    return False

def chat_probe(plan):
    """P17 A.30: one chat request of one answer token, with the key, to each endpoint the plan names for its model
    (a trial plan's cells, or a climb plan's endpoint and trial_model). The key file is YARD_KEY_FILE, as the yard's.
    Return the problems found."""
    pairs, problems = set(), []
    mf = lambda m: os.path.join(B, "models", "%s.json" % m)  # the server knows a model by its file's served name
    served = lambda m: ((load_json(mf(m)).get("settings") or {}).get("served") if os.path.isfile(mf(m)) else None) or m
    for c in plan.get("cells") or []:
        if isinstance(c, dict) and c.get("side", "core") == "core" and isinstance(c.get("endpoint"), str):
            pairs.add((c["endpoint"], served(c.get("model"))))
    if not plan.get("cells") and isinstance(plan.get("trial_model"), str):
        pairs.add((endpoint_of(plan), served(plan["trial_model"])))
    if not pairs:
        return ["the plan names no endpoint and model to probe"]
    key_file = os.environ.get("YARD_KEY_FILE")
    key = open(key_file).readline().strip() if key_file and os.path.isfile(key_file) else None
    for url, model in sorted(pairs):
        body = json.dumps({"model": model, "messages": [{"role": "user", "content": "Say OK."}],
                           "max_tokens": 1}).encode()
        req = urllib.request.Request(url, data=body, method="POST", headers=dict(
            {"Content-Type": "application/json"}, **({"Authorization": "Bearer " + key} if key else {})))
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                got = json.loads(resp.read().decode("utf-8", "replace"))
            if not (isinstance(got, dict) and got.get("choices")):
                problems.append("%s answered no choices for %s" % (url, model))
            else:
                detail(6, "%s answered one token for %s" % (url, model))
        except Exception as e:
            problems.append("%s does not answer a chat request for %s: %s" % (url, model, str(e)[:120]))
    return problems


def check6(dry_root, room_tmp_unused=None):
    problems = []
    trial_model = None
    try:
        pdata = load_json(P)
        if isinstance(pdata, dict):
            trial_model = pdata.get("trial_model")
            cells = pdata.get("cells")
            if not trial_model and isinstance(cells, list) and cells and isinstance(cells[0], dict):
                trial_model = cells[0].get("model")
    except Exception:
        pass
    names, err = docker_names(True)
    if names is None:
        problems.append("docker ps failed: " + err.strip()[:100])
    else:
        roots = [H, B, dry_root]
        leftovers = []
        for n in names:
            if n.startswith(("mate-", "yard-", "yard-proof-")):
                if container_belongs(n, roots):
                    leftovers.append(n)
        if leftovers:
            problems.append("leftover room containers for this home/build: " + ",".join(leftovers[:5]))
        running, _ = docker_names(False)
        running = set(running or [])
        exp = None
        if trial_model in ("qwen3.5-4b", "qwen35-4b"):
            exp = "qwen35-4b"
        elif trial_model in ("qwen4-base", "qwen4"):
            exp = "qwen4-base"
        if exp:
            if exp in running:
                detail(6, "model server container %s running" % exp)
            else:
                problems.append("expected model server container %s not running" % exp)
        problems += chat_probe(pdata if isinstance(pdata, dict) else {})
    say(not problems, 6, "leftover containers and model endpoint" if not problems else "; ".join(problems[:6]))

# ---------------------------------------------------------------- check 7
def check7():
    problems = []
    tmp = None
    try:
        if not os.path.isdir(H):
            problems.append("HOME not a folder: " + H)
        if not os.path.isfile(P):
            problems.append("PLAN not a file: " + P)
        else:
            try:
                plan = load_json(P)
                if not isinstance(plan, dict):
                    problems.append("PLAN is not a JSON object")
                elif os.path.realpath(P) != os.path.realpath(os.path.join(B, "climb", "plan.json")):
                    problems.append("PLAN is not the build's climb/plan.json")
                else:
                    detail(7, "exact home %s plan %s max_climbs=%r" % (H, P, plan.get("max_climbs")))
            except Exception as e:
                problems.append("PLAN unreadable: " + str(e))
        c = climb_module()
        croot = c.source_root(B)
        source_path = c.sealed_test_path(B)
        rel = os.path.relpath(source_path, croot) if croot else source_path
        if not croot:
            problems.append("no source root holding sets/tests/trials")
        else:
            want = os.path.join(croot, "tests", "test_p6_arm.py")
            if os.path.realpath(source_path) != os.path.realpath(want):
                problems.append("gate test source is %s, not tests/test_p6_arm.py under source root" % rel)
        if not os.path.isfile(source_path):
            problems.append("gate test source missing: " + source_path)
        else:
            raw = open(source_path, "rb").read()
            arm_path = os.path.join(B, "arm.py")
            if not os.path.isfile(arm_path):
                problems.append("missing arm.py")
            else:
                arm = open(arm_path, "rb").read().decode("utf-8")
                try:
                    regen = c.regenerate_test(B, arm)
                    base = c.baseline_copy(B)
                except Exception as e:
                    regen = base = None
                    problems.append("climb regenerate_test error: " + type(e).__name__ + ": " + str(e))
                if regen is not None and regen != raw:
                    problems.append("baseline regenerated test differs from %s (page 6.2)" % rel)
                if base is not None and base != raw:
                    problems.append("baseline_copy differs from %s" % rel)
            detail(7, "gate source %s sha256 %s" % (rel, sha_file(source_path)))
            tmp = tempfile.mkdtemp(prefix="fm-preflight-gate-")
            with open(os.path.join(tmp, "test_p6_arm.py"), "wb") as fh:
                fh.write(raw)
            t0 = time.time()
            try:
                ok = c.run_tests(tmp, B)
            except Exception as e:
                ok = False
                problems.append("climb run_tests error: " + type(e).__name__ + ": " + str(e))
            dt = time.time() - t0
            manifest = {}
            try:
                manifest = load_json(os.path.join(tmp, "shards.json"))
            except Exception:
                pass
            disc = manifest.get("discovered") if isinstance(manifest, dict) else None
            passed = manifest.get("passed") if isinstance(manifest, dict) else None
            shards = manifest.get("shards") if isinstance(manifest, dict) else None
            bad_shards = [s.get("index") for s in (shards or []) if isinstance(s, dict) and not s.get("ok")]
            detail(7, "climb gate base build: ok=%s discovered=%s passed=%s failed_shards=%s secs=%.1f" % (
                ok, disc, passed, bad_shards, dt))
            if not ok:
                problems.append(
                    "climb test gate on unmodified base failed (discovered=%s passed=%s failed_shards=%s)" % (
                    disc, passed, bad_shards))
            elif not isinstance(disc, int) or not isinstance(passed, int) or disc <= 0 or passed != disc:
                problems.append("climb test gate counts bad: discovered=%s passed=%s" % (disc, passed))
    except Exception as e:
        problems.append("check 7 error: " + type(e).__name__ + ": " + str(e))
    finally:
        if tmp and problems:  # the shard logs of a failed gate are kept, the last one per build
            keep = os.path.join(PROOF, "gate-%s" % build_sha(B))
            shutil.rmtree(keep, ignore_errors=True)
            os.makedirs(PROOF, exist_ok=True)
            shutil.move(tmp, keep)
            detail(7, "shard logs kept in %s" % os.path.join(keep, "shards"))
        elif tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    say(not problems, 7, "climb test gate on unmodified base" if not problems else "; ".join(problems[:6]))

# ---------------------------------------------------------------- check 8 (P17 H.7)
GUARD_PID = os.path.expanduser(os.environ.get("PREFLIGHT_GUARD_PID", "~/guard/tempguard.pid"))
GUARD_RULES = (r"-ge 71 \] \|\| \[ \"\$b\" -ge 77", r"-ge 74 \] \|\| \[ \"\$b\" -ge 79")  # hold, then freeze


def check8():
    """The heat guard runs, and its script holds work at GPU 71 C or board 77 C and freezes the model server at GPU
    74 C or board 79 C."""
    problems = []
    try:
        pid = int(open(GUARD_PID).read().strip())
        os.kill(pid, 0)
        argv = open("/proc/%d/cmdline" % pid, "rb").read().split(b"\0")
        script = next((a.decode() for a in argv if a.endswith(b".sh")), None)
        text = open(os.path.expanduser(script)).read() if script else ""
        for rule in GUARD_RULES:
            if not re.search(rule, text):
                problems.append("the guard %s lacks the rule %s" % (script, rule.replace("\\", "")))
        detail(8, "heat guard pid %d runs %s" % (pid, script))
    except (OSError, ValueError) as e:
        problems.append("the heat guard does not run (%s): %s" % (GUARD_PID, e))
    say(not problems, 8, "heat guard holds at 71/77 C and freezes at 74/79 C" if not problems else "; ".join(problems))


# ---------------------------------------------------------------- check 9 (P17 G.1, G.2)
def build_sha(b):
    """sha256 of the lines `<sha256>  <relative path>`, one per regular file under the build, sorted by path, *.orig,
    *.pyc and __pycache__ left out: the contents and relative paths alone."""
    lines = []
    for root, dirs, files in os.walk(b):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for f in files:
            p = os.path.join(root, f)
            if not f.endswith((".orig", ".pyc")) and os.path.isfile(p) and not os.path.islink(p):
                lines.append((os.path.relpath(p, b), "%s  %s\n" % (sha_file(p), os.path.relpath(p, b))))
    return hashlib.sha256("".join(line for _, line in sorted(lines)).encode("utf-8")).hexdigest()


def fired(entry, rc, events, folder, seen):
    """Whether one reach entry's proof holds on its stand-in job."""
    proof = entry["proof"]
    if proof.get("event"):
        datas = kinds(events, proof["event"])
        return any(re.search(proof["re"], json.dumps(d, sort_keys=True)) for d in datas)
    if proof.get("file"):
        p = os.path.join(folder, proof["file"])
        return os.path.isfile(p) and bool(re.search(proof["re"], open(p, errors="replace").read()))
    if proof.get("told") is not None:  # what the model was told: the requests the stand-in got
        bodies = [json.dumps(b) for b in seen]  # messages and tools, as JSON text
        hit = any(re.search(proof["re"], b) for b in bodies)
        return hit if proof["told"] else bool(bodies) and not hit
    return False


def check9(stand):
    """Run every probe of proof/reach.json in a real room on a stand-in model and write proof/reach-<sha>.txt."""
    lines, sha = [], build_sha(B)
    try:
        reach = load_json(os.path.join(B, "proof", "reach.json"))  # G.1: the build holds it
    except (OSError, ValueError) as e:
        return say(False, 9, "no readable %s: %s" % (os.path.join(B, "proof", "reach.json"), e))
    tmp = tempfile.mkdtemp(prefix="fm-preflight-reach-")
    try:
        home = os.path.join(tmp, "home")
        run([sys.executable, os.path.join(B, "mate.py"), "--home", home, "init"], 60)
        for i, entry in enumerate(reach):
            jid, p = "r%d" % i, entry["probe"]
            if any(not os.path.exists(os.path.join(B, f)) for f in p.get("needs", [])):
                ok = False
            else:
                extras = None
                if p.get("escalate"):  # the yard's rung: try 1 the model file's extra, try 2 with its escalate extra
                    st = load_json(os.path.join(B, "models", p["escalate"] + ".json"))["settings"]
                    tc, esc = ("chat_template_kwargs", "enable_thinking", "reasoning_effort", "thinking"), st[
                        "escalate"]["extra"]  # F.25 (r13c): extra's own thinking control left out on the rung
                    extras = [st.get("extra") or {}, dict({k: v for k, v in (st.get("extra") or {}).items() if not (
                        k in tc and any(x in tc for x in esc))}, **esc)]
                rc, events, folder, _ = stand_job(stand, home, jid, p.get("script", []), p.get("task", ""),
                                                  p.get("worker", []), p.get("flags", []), p.get("hint", "today"),
                                                  p.get("tries", 1), p.get("check", "exit 0"), p.get("start"),
                                                  p.get("model", "stand"), dict(os.environ, **p.get("env", {})),
                                                  extras)
                ok = fired(entry, rc, events, folder, stand.seen.get(jid, []))
                if not ok:  # what the job did instead, for the reader of the report
                    detail(9, "%s ran: %s" % (entry["item"], " | ".join(
                        "%s %s" % (e.get("kind"), json.dumps(e.get("data"))[:300]) for e in events
                        if e.get("kind") in ("ladder.end", "job.exit", "job.park", "job.verdict"))))
            lines.append(("fired " if ok else "NOT FIRED ") + entry["item"])
        first = next((b for i, e in enumerate(reach) if not e["probe"].get("worker")
                      for b in stand.seen.get("r%d" % i, [])), {})  # T.2: a try with default switches, first told
        for text in [str(m.get("content") or "") for m in first.get("messages") or []] + [
                str(t.get("function", {}).get("description") or "") for t in first.get("tools") or []]:
            for s in [s for s in text.split("\n") if s]:
                detail(9, "sent %d bytes: %s" % (len(s.encode("utf-8")), s))
    finally:
        run([sys.executable, os.path.join(B, "mate.py"), "--home", os.path.join(tmp, "home"), "sweep"], 120)
        shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(PROOF, exist_ok=True)
    with open(os.path.join(PROOF, "reach-%s.txt" % sha), "w") as fh:
        fh.write("".join(line + "\n" for line in lines))
    for line in lines:
        detail(9, line)
    bad = [line for line in lines if line.startswith("NOT FIRED")]
    say(not bad, 9, "every reach probe fired (reach-%s.txt)" % sha[:12] if not bad else "; ".join(bad[:8]))


# ---------------------------------------------------------------- main
def main():
    if not os.path.isdir(B):
        say(False, 1, "BUILD is not a directory: " + B)
        return 1
    only = set(os.environ.get("PREFLIGHT_ONLY", "1,2,3,4,5,6,7,8,9").split(","))
    dry_root, stand = tempfile.mkdtemp(prefix="fm-preflight-dry-"), Stand()
    climb_plan = None
    try:
        for n, step in (("1", check1), ("2", check2), ("3", lambda: check3(climb_plan, dry_root)),
                        ("4", check4), ("5", lambda: check5(stand)), ("6", lambda: check6(dry_root)),
                        ("7", check7), ("8", check8), ("9", lambda: check9(stand))):
            if n in only:
                got = step()
                climb_plan = got[0] if n == "2" else climb_plan
    finally:
        stand.close()
        shutil.rmtree(dry_root, ignore_errors=True)
    out("PREFLIGHT " + ("PASS" if all(RESULTS) and only >= set("123456789") else "FAIL"))
    os.makedirs(PROOF, exist_ok=True)
    with open(os.path.join(PROOF, "setup-%s.txt" % build_sha(B)), "w") as fh:
        fh.write("".join(line + "\n" for line in OUT))
    return 0 if all(RESULTS) else 1

sys.exit(main())
PY
