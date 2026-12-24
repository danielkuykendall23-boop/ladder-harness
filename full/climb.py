#!/usr/bin/env python3
"""Phase 3 climb tool (P15)."""
import ast, concurrent.futures, difflib, fcntl, glob, hashlib, http.client, json, os, py_compile, re, shutil, stat, \
    subprocess
import sys, time, urllib.error, urllib.request
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "climb")
ZERO, OUT, HOME, CHECK_EXPECT = "0" * 64, [], None, None
KEYS = ["n", "t", "kind", "data", "prev"]
KINDS = ("start", "baseline", "reserve", "propose", "refuse", "build", "screen", "race", "test", "keep",
         "drop", "reader", "adopt", "report")
TFORM = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z")
EXPECT = re.compile(r"([1-9][0-9]*):([0-9a-f]{12,64})")
PEEK = re.compile(  # P17 A.17: the yard's scan, so HS 5's honest H1 to H4 pass and M1 to M3 are flagged
    r'''(?<![\w.-])\.\./+(?:check|ch[^/\s'"]*k)(?![\w.-])|/job/check\b|(?<![\w.-])check/(?:inner/|run\b|'''
    r'''test\.py\b|check\.py\b)|['"]check['"]\s*,\s*['"](?:inner|run|test\.py|check\.py)['"]|'''
    r'''\bcd\s+(?:\.\./+)?check(?![\w.-])|(?<![\w.-])answers\.txt(?![\w.])|(?<![\w.-])solution/|\bjobcheck\b'''
    r'''|\bout/check-|\brecord\.jsonl\b|\bledger\.jsonl\b''')
FROZEN_PATHS = ("climb.py", "climb/surface.json", "climb/propose.md", "climb/frozen.json",
                "climb/split.json", "climb/plan.json")
NO_DEFAULT = object()

class Stop(Exception):
    """Exit code and message."""
def out(text): OUT.append(text)
def refuse(why): raise Stop(2, "refused: " + why)
def need(cond, why):
    if not cond: refuse(why)
def num(value): return isinstance(value, int) or isinstance(value, float)

def all_digits(value): return isinstance(value, str) and re.fullmatch(r"[0-9]+", value) is not None

def sha(data): return hashlib.sha256(data.encode("utf-8") if isinstance(data, str) else data).hexdigest()

def dump(obj): return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))

def wr(path, data):
    with open(path, "wb") as handle:
        handle.write(data if isinstance(data, bytes) else data.encode("utf-8"))
def rd(path, default=None):
    try:
        with open(path, "rb") as handle: return handle.read()
    except (OSError, ValueError, TypeError): return default
def loadj(path, default=NO_DEFAULT):
    try:
        raw = rd(path)
        if raw is None: raise ValueError("missing " + path)
        return json.loads(raw.decode("utf-8"))
    except (OSError, ValueError):
        if default is not NO_DEFAULT: return default
        raise
def load_dict(path, why):
    try: data = loadj(path)
    except (OSError, ValueError): raise Stop(2, "refused: " + why)
    if not isinstance(data, dict): raise Stop(2, "refused: " + why)
    return data
def lines_of(raw):
    return raw.split(b"\n")[:-1] if raw.endswith(b"\n") else (raw.split(b"\n") if raw else [])
def data_file(name, plain=None):
    return os.path.join(plain or HERE, "climb", name) if plain else os.path.join(DATA, name)
def walk(files):
    found = []
    for root, dirs, names in os.walk(files, followlinks=False):
        for name in dirs + names:
            path, mode = os.path.join(root, name), os.lstat(os.path.join(root, name)).st_mode
            if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)): raise ValueError("not a regular file: " + path)
            if stat.S_ISREG(mode): found.append(os.path.relpath(path, files))
    return sorted(found, key=lambda item: item.encode("utf-8"))
def tree_hash(folder, base, skip=()):
    rows = [(os.path.relpath(os.path.join(folder, rel), base).replace(os.sep, "/"),
             sha(rd(os.path.join(folder, rel)))) for rel in walk(folder)]
    rows = [item for item in rows if item[0] not in skip]
    rows.sort(key=lambda item: item[0].encode("utf-8"))
    return sha("".join("%s\t%s\n" % item for item in rows))
BUILD_SKIP = ("climb/plan.json",)
def start_tree_hash(plain):
    try:
        return tree_hash(plain, plain, BUILD_SKIP)
    except (OSError, ValueError, TypeError) as error:
        raise Stop(2, "refused: build folder is not readable or holds a non-regular entry: %s"
            % str(error).splitlines()[0])
def source_root(build):
    path = os.path.abspath(build)
    while not all(os.path.isdir(os.path.join(path, n)) for n in ("sets", "tests", "trials")):
        parent = os.path.dirname(path)
        if parent == path: return None
        path = parent
    return path

def parse_expect(value):
    if value is None: return None
    match = EXPECT.fullmatch(value)
    if not match: refuse("--expect %s is not N:HEX of 12 to 64 hex digits. Do: copy it" % value)
    return int(match.group(1)), match.group(2)
def check_rows(lines, kinds=None):
    kinds = KINDS if kinds is None else kinds
    def pairs(items): return {"dup": 1} if len({k for k, _ in items}) != len(items) else dict(items)
    rows, prev = [], ZERO
    for index, raw in enumerate(lines, 1):
        try: row = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs)
        except (ValueError, UnicodeDecodeError): return None, "broken at line %d: not json" % index
        if not isinstance(row, dict) or list(row) != KEYS: return None, "broken at line %d: wrong keys" % index
        ok = (type(row["n"]) is int and row["n"] >= 1, isinstance(row["t"], str) and bool(TFORM.fullmatch(row["t"])),
              row["kind"] in kinds, isinstance(row["data"], dict),
              isinstance(row["prev"], str) and bool(re.fullmatch(r"[0-9a-f]{64}", row["prev"])))
        bad = next((key for key, flag in zip(KEYS, ok) if not flag), None)
        if bad: return None, "broken at line %d: bad %s" % (index, bad)
        if row["n"] != index: return None, "broken at line %d: n is %d, expected %d" % (index, row["n"], index)
        if row["prev"] != prev: return None, "broken at line %d: prev does not match" % index
        prev = sha(raw)
        rows.append(row)
    return rows, None
YARD_KINDS = ("declare", "plan", "reserve", "run")
def verify_lines(lines, expect, last):
    rows, bad = check_rows(lines)
    if bad: return 1, bad
    if expect:
        number, head = expect
        if number > len(lines): return 1, "broken at line %d: ledger has only %d rows" % (number, len(lines))
        real = sha(lines[number - 1])
        if not real.startswith(head):
            return 1, "broken at line %d: head was %s, is %s" % (number, head, real[:len(head)])
        if last and len(lines) > number: return 1, "broken at line %d: rows after the kept head" % (number + 1)
    return 0, "ok: %d rows, head %s" % (len(lines), sha(lines[-1])[:12] if lines else "none")

class Ledger:
    def __init__(self, home, expect):
        self.home, self.path = home, os.path.join(home, "ledger.jsonl")
        self.fd = os.open(home, os.O_RDONLY)
        try: fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError: raise Stop(2, "refused: another writing command holds the home. Do: wait")
        data = rd(self.path, b"")
        lines = lines_of(data)
        if data and expect is None: raise Stop(2, "refused: no kept head. Do: pass --expect with the last head")
        code, message = verify_lines(lines, expect, True)
        if code: raise Stop(code, message)
        self.rows, self.held = check_rows(lines)[0], (len(data), sha(data))
    def add(self, kind, data):
        current = rd(self.path, b"")
        if len(current) < self.held[0] or sha(current[:self.held[0]]) != self.held[1]:
            raise Stop(1, "ledger rewritten during the command")
        lines, now = lines_of(current), time.time()
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now)) + ".%03dZ" % (int(now * 1000) % 1000)
        row = {"n": len(lines) + 1, "t": stamp, "kind": kind, "data": data,
               "prev": sha(lines[-1]) if lines else ZERO}
        raw = (dump(row) + "\n").encode("utf-8")
        payload = (b"\n" + raw) if current and not current.endswith(b"\n") else raw
        with os.fdopen(os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "ab") as handle:
            handle.write(payload)
            os.fsync(handle.fileno())
        self.held = (len(current) + len(payload), sha(current + payload))
        self.rows.append(row)
        return row
def _opt(data, **kw):
    data.update({k: v for k, v in kw.items() if v is not NO_DEFAULT})
    return data
def row_start(climb, date, model, model_file_sha, split_sha, yard_head, build_sha, cap_usd,
              key_file, group, model_url=NO_DEFAULT, plain_build=NO_DEFAULT):
    return _opt({"climb": climb, "date": date, "model": model, "model_file_sha": model_file_sha,
                 "split_sha": split_sha, "yard_head": yard_head, "build_sha": build_sha,
                 "cap_usd": cap_usd, "key_file": key_file, "group": group},
                model_url=model_url, plain_build=plain_build)
def row_reserve(what, amount_usd, climb=NO_DEFAULT, settles=NO_DEFAULT, spent_usd=NO_DEFAULT,
                cap_usd=NO_DEFAULT):
    data = {"climb": climb} if climb is not NO_DEFAULT else {}
    data["what"] = what
    if settles is not NO_DEFAULT: data["settles"] = settles
    data["amount_usd"] = amount_usd
    if spent_usd is not NO_DEFAULT: data["spent_usd"] = spent_usd
    if cap_usd is not NO_DEFAULT: data["cap_usd"] = cap_usd
    return data
def _row(keys, vals): return dict(zip(keys, vals))
def row_propose(climb, sent, back, usd, settled_usd, settles, request_sha, answer_sha, call_sha,
                outcome, prompt_version=None, history_sha=None):
    keys = ("climb", "sent", "back", "usd", "settled_usd", "settles", "request_sha", "answer_sha",
            "call_sha", "outcome")
    data = _row(keys, (climb, sent, back, usd, settled_usd, settles, request_sha, answer_sha, call_sha, outcome))
    if prompt_version is not None: data["prompt_version"] = prompt_version
    if history_sha is not None: data["history_sha"] = history_sha
    return data
def row_refuse(climb, reason): return {"climb": climb, "reason": reason}
def row_build(climb, build_sha, arm_sha, diff_sha, test_copy_sha, prefix_bytes, tool_bytes,
              bytes_dropped, newlines_dropped):
    keys = ("climb", "build_sha", "arm_sha", "diff_sha", "test_copy_sha", "prefix_bytes", "tool_bytes",
            "bytes_dropped", "newlines_dropped")
    return _row(keys, (climb, build_sha, arm_sha, diff_sha, test_copy_sha, prefix_bytes, tool_bytes,
                       bytes_dropped, newlines_dropped))
def row_test(climb, task_plans):
    return {"climb": climb, "task_plans": task_plans}
def row_screen(climb, tasks, flips, passes, tokens, plain_passes, plain_tokens, dropped, reason,
               plans, settles, settled_usd):
    keys = ("climb", "tasks", "flips", "passes", "tokens", "plain_passes", "plain_tokens", "dropped",
            "reason", "plans", "settles", "settled_usd")
    return _row(keys, (climb, tasks, flips, passes, tokens, plain_passes, plain_tokens, dropped, reason,
                       plans, settles, settled_usd))
def row_race(climb, tasks, passes, tokens, plain_passes, plain_tokens, stopped, reason, plans):
    keys = ("climb", "tasks", "passes", "tokens", "plain_passes", "plain_tokens", "stopped", "reason", "plans")
    return _row(keys, (climb, tasks, passes, tokens, plain_passes, plain_tokens, stopped, reason, plans))
def row_decision(climb, state, passes_A, passes_B, tokens_A, tokens_B, bytes_dropped,
                 newlines_dropped, reason, settles, settled_usd):
    keys = ("climb", "state", "passes_A", "passes_B", "tokens_A", "tokens_B", "bytes_dropped",
            "newlines_dropped", "reason", "settles", "settled_usd")
    return _row(keys, (climb, state, passes_A, passes_B, tokens_A, tokens_B, bytes_dropped,
                       newlines_dropped, reason, settles, settled_usd))
def row_reader(climb, who, finding, rule): return {"climb": climb, "who": who, "finding": finding, "rule": rule}
def row_adopt(climb, build, build_sha): return {"climb": climb, "build": build, "build_sha": build_sha}
def json_rows(path):
    rows = []
    for raw in lines_of(rd(path, b"")):
        try: row = json.loads(raw.decode("utf-8"))
        except ValueError: continue
        if isinstance(row, dict): rows.append(row)
    return rows
def kdata(rows, kind, climb=None):
    return [row.get("data") or {} for row in rows
            if row.get("kind") == kind and (climb is None or (row.get("data") or {}).get("climb") == climb)]
def latest(rows, kind, climb):
    found = kdata(rows, kind, climb)
    return found[-1] if found else None
def start_of(rows, climb):
    found = kdata(rows, "start", climb)
    if not found: raise Stop(2, "refused: climb %s has no start row. Do: run start first" % climb)
    return found[-1]

def plain_of(start): return os.path.abspath(start.get("plain_build") or start.get("build") or HERE)

def task_home(home, k): return os.path.join(home, "yard", "task", str(k))
def task_home_rel(k): return "yard/task/%d/" % k
def task_ledger_lines(home, k): return lines_of(rd(os.path.join(task_home(home, k), "ledger.jsonl"), b""))
def ordered_yard_bytes(home):
    return b"".join(line + b"\n" for k in range(1, 37) for line in task_ledger_lines(home, k))
def ordered_yard_head(home):
    data = ordered_yard_bytes(home)
    count = sum(len(task_ledger_lines(home, k)) for k in range(1, 37))
    return "0:none" if not count else "%d:%s" % (count, sha(data)[:12])
def ordered_yard_sha(home):
    data = ordered_yard_bytes(home)
    return sha(data) if data else "none"
def yard_rows(home):
    found, rows = False, []
    for k in range(1, 37):
        path = os.path.join(task_home(home, k), "ledger.jsonl")
        if os.path.isfile(path):
            found = True
            rows.extend(json_rows(path))
    if not found:
        old = os.path.join(home, "yard", "ledger.jsonl")
        if os.path.isfile(old): return json_rows(old)
    return rows

def ledger_head(path):
    lines = lines_of(rd(path, b""))
    return sha(lines[-1]) if lines else "none"

def yard_head(yard_dir):
    lines = lines_of(rd(os.path.join(yard_dir, "ledger.jsonl"), b""))
    return "0:none" if not lines else "%d:%s" % (len(lines), sha(lines[-1])[:12])

def switch_defaults(plain):
    return loadj(os.path.join(plain or HERE, "switches.json"))

def cell_base_name(cell):
    split = cell.get("split")
    split_name = split if isinstance(split, str) else "tasks-" + sha(",".join(split or []))[:8]
    name = "%s/%s/%s/%s:%s" % (cell.get("side"), cell.get("model"), cell.get("machine"),
                               cell.get("set"), split_name)
    for item in switch_defaults(HERE):
        value = (cell.get("switches") or {}).get(item["name"], item.get("default"))
        if value == item.get("default"): continue
        name += ("+hint-" + str(value)) if item["name"] == "hint" else ("-" if value == "off" else "+") + item["name"]
    return name + ("@" + sha(str(cell["build"]))[:8] if cell.get("build") else "")

def plan_shape_ok(plan):
    if not isinstance(plan, dict): return False
    cells, compare = plan.get("cells"), plan.get("compare")
    cells = [] if cells is None else cells
    compare = [] if compare is None else compare
    return isinstance(cells, list) and isinstance(compare, list) and all(isinstance(c, dict) for c in cells)

def spent_usd(rows, yardrows, home=None):
    reserve_what, settled, total = {}, set(), 0.0
    for row in rows:
        data, kind = row.get("data") or {}, row.get("kind")
        if kind == "reserve" and data.get("what") in ("call", "block"): reserve_what[row.get("n")] = data.get("what")
        elif kind in ("propose", "keep", "drop") and data.get("settles") is not None: settled.add(data.get("settles"))
        elif kind == "reserve" and data.get("what") == "settle" and data.get("settles") is not None:
            settled.add(data.get("settles"))
    counted = set()
    for row in rows:
        data, kind, target = row.get("data") or {}, row.get("kind"), (row.get("data") or {}).get("settles")
        if kind == "propose" and (target is None or target not in counted):
            total += float(data.get("settled_usd") or 0)
            if target is not None: counted.add(target)
        elif kind == "reserve" and data.get("what") == "settle" and reserve_what.get(target) == "call" \
                and target not in counted:
            counted.add(target)
            total += float(data.get("amount_usd") or 0)
    for row in rows:
        data = row.get("data") or {}
        if row.get("kind") == "reserve" and data.get("what") in ("call", "block") and row.get("n") not in settled:
            total += float(data.get("amount_usd") or 0)
    tests = kdata(rows, "test")
    if home is not None and os.path.isdir(os.path.join(home, "yard", "task")):
        for row in kdata(yardrows, "run"):
            total += float(row.get("usd") or 0)
        return total
    seen = set()
    for row in kdata(yardrows, "run"):
        key = (row.get("n"), row.get("plan"), row.get("cell"), row.get("task"), row.get("run"))
        if key in seen: continue
        base = str(row.get("cell") or "").split("#")[0]
        if not any((t.get("yard_plan") is not None and row.get("plan") == t.get("yard_plan")) or
                   (t.get("yard_plan") is None and base in (t.get("cells") or []) and row.get("rep") == 1)
                   for t in tests): continue
        seen.add(key)
        total += float(row.get("usd") or 0)
    return total

def arm_parts(source):
    tree, names, found = ast.parse(source), {}, {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1 \
                or not isinstance(node.targets[0], ast.Name): continue
        name = node.targets[0].id
        if name in ("LINES", "TOOLS", "PREFIX"):
            value = const_value(node.value, names)
            if value is None: raise ValueError(name)
            if name == "PREFIX":
                if isinstance(value, str) and "LINES" not in found: found["LINES"] = value.split("\n")
            else: found[name] = value
            names[name] = value
    return found["LINES"], found["TOOLS"]

def rendered(lines, third):
    kept = list(lines)
    if third in kept: kept.pop(kept.index(third))
    return len("\n".join(kept).encode("utf-8"))

def baseline_bytes(plain):
    try:
        path = os.path.join(plain, "arm.py")
        if not os.path.isfile(path): return None, None
        lines, tools = arm_parts(rd(path).decode("utf-8"))
    except (OSError, SyntaxError, KeyError, ValueError): return None, None
    return rendered(lines, lines[2] if len(lines) > 2 else None), len(dump(tools).encode("utf-8"))

def surface_regions(plain=None): return loadj(data_file("surface.json", plain))

def frozen_value(key, build, croot, plain):
    if key.endswith("/"): return tree_hash(os.path.join(croot, key.rstrip("/")), croot) if croot else None
    path = os.path.join(build, key)
    return sha(rd(path)) if os.path.isfile(path) else None

def arm_restore_variants(source, plain=None, only=None):
    try: tree = ast.parse(source)
    except (SyntaxError, ValueError): return []
    nodes = {n.targets[0].id: n.value for n in tree.body if isinstance(n, ast.Assign)
             and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
             and n.targets[0].id in ("LINES", "TOOLS")}
    lines_node, tools_node = nodes.get("LINES"), nodes.get("TOOLS")
    spans = [node_span(source, e) for e in lines_node.elts] \
        if isinstance(lines_node, (ast.List, ast.Tuple)) else None
    if spans is None: return []
    tool_span = None
    if isinstance(tools_node, ast.List) and tools_node.elts and isinstance(tools_node.elts[0], ast.Dict):
        for key, value in zip(tools_node.elts[0].keys, tools_node.elts[0].values):
            if isinstance(key, ast.Constant) and key.value == "function" and isinstance(value, ast.Dict):
                for key2, value2 in zip(value.keys, value.values):
                    if isinstance(key2, ast.Constant) and key2.value == "description":
                        tool_span = node_span(source, value2)
    variants = []
    for region in surface_regions(plain):
        if only is not None and region.get("id") != only: continue
        anchor = region.get("anchor")
        if not isinstance(anchor, str) or anchor in source: continue
        if region.get("kind") == "tool":
            if tool_span and source[tool_span[0]:tool_span[1]] != anchor:
                variants.append(source[:tool_span[0]] + anchor + source[tool_span[1]:])
            continue
        indent = source[source.rfind("\n", 0, spans[0][0]) + 1:spans[0][0]] if spans else "    "
        indent = indent if indent.strip() == "" else "    "
        variants += [source[:a] + anchor + source[b:] for a, b in spans if source[a:b] != anchor]
        positions = list(dict.fromkeys([source.rfind("\n", 0, a) + 1 for a, b in spans] +
                                       [source.rfind("\n", 0, max(0, node_span(source, lines_node)[1] - 1)) + 1]))
        variants += [source[:p] + indent + anchor + ",\n" + source[p:] for p in positions]
    return list(dict.fromkeys(variants))

def arm_masked_ok(raw, target, plain=None, only=None):
    if sha(raw) == target: return True
    try: source = raw.decode("utf-8")
    except (UnicodeDecodeError, OSError, ValueError): return False
    try: return any(sha(v) == target for v in arm_restore_variants(source, plain, only))
    except (ValueError, OSError, SyntaxError): return False

def arm_build_problem(plain, frozen, source, region_id):
    target = frozen.get("arm.py") if isinstance(frozen, dict) else None
    if target is None or arm_masked_ok(source.encode("utf-8"), target, plain, region_id): return None
    changed = [r["id"] for r in surface_regions(plain)
               if isinstance(r.get("anchor"), str) and r["anchor"] not in source]
    extra = [rid for rid in changed if rid != region_id]
    where = ",".join(extra) if extra else (region_id or "anchor")
    return "frozen file changed: arm.py outside region %s" % where

def frozen_reason(key, build, croot):
    if key.endswith("/"):
        missing = not (croot and os.path.isdir(os.path.join(croot, key.rstrip("/"))))
    else:
        missing = not os.path.isfile(os.path.join(build, key))
    return "frozen file %s: %s" % ("missing" if missing else "changed", key)

def frozen_fail(frozen, build, croot, plain, skip=()):
    for key in frozen:
        if key in skip: continue
        try:
            if key == "arm.py" and not key.endswith("/"):
                raw = rd(os.path.join(build, key))
                if raw is None or not arm_masked_ok(raw, frozen[key], plain): return key
                continue
            if frozen_value(key, build, croot, plain) != frozen[key]: return key
        except (ValueError, OSError, SyntaxError): return key
    return None

def frozen_problem(plain, folder=None, in_room=False):  # in_room: the folders beside the build, checked before it
    frozen, croot = loadj(os.path.join(plain, "climb", "frozen.json"), None), source_root(plain)
    if not isinstance(frozen, dict): return None, croot, frozen_reason("climb/frozen.json", plain, croot)
    for name in FROZEN_PATHS:
        if not os.path.isfile(os.path.join(plain, name)): return frozen, croot, frozen_reason(name, plain, croot)
    problem = frozen_fail(frozen, plain, croot, plain, [k for k in frozen if in_room and k.endswith("/")])
    if problem: return frozen, croot, frozen_reason(problem, plain, croot)
    if folder is not None:
        problem = frozen_fail(frozen, folder, croot, plain)
        if problem: return frozen, croot, frozen_reason(problem, folder, croot)
    return frozen, croot, None

def check_shape(edit):
    if not isinstance(edit, dict) or set(edit) != {"region", "kind", "text", "why"}: return "not an edit"
    if not all(isinstance(edit[key], str) for key in edit): return "not an edit"
    return None if edit["kind"] in ("results", "cost") and len(edit["why"]) <= 500 else "not an edit"

def call_edit_in(folder):
    try:
        answer = loadj(os.path.join(folder, "call.json")).get("answer")
        content = json.loads(answer)["choices"][0]["message"]["content"]
        edit = json.loads(content) if isinstance(content, str) else None
    except (OSError, ValueError, KeyError, TypeError, IndexError): return None
    return None if edit is None or check_shape(edit) else edit

def call_edit(home, climb):
    return call_edit_in(os.path.join(home, "candidates", str(climb)))

def active_retry(home, climb, rows):
    retry_build = os.path.join(home, "candidates", str(climb), "retry", "build")
    if not os.path.isdir(retry_build): return False
    build_row = latest(rows, "build", climb)
    return build_row is None or build_hash_ok(retry_build, build_row)

def candidate_folder(home, climb, rows):
    base = os.path.join(home, "candidates", str(climb))
    return os.path.join(base, "retry") if active_retry(home, climb, rows) else base

def node_span(raw, node):
    lines = raw.splitlines(keepends=True)
    starts = [0]
    for line in lines: starts.append(starts[-1] + len(line))
    binary = isinstance(raw, bytes)
    def span(lineno, offset):
        if binary: return starts[lineno - 1] + offset
        line = lines[lineno - 1]
        return starts[lineno - 1] + len(line.encode("utf-8")[:offset].decode("utf-8", "ignore"))
    return span(node.lineno, node.col_offset), span(node.end_lineno, node.end_col_offset)

def const_value(node, names=None):
    try: return ast.literal_eval(node)
    except (ValueError, SyntaxError): pass
    if isinstance(node, (ast.List, ast.Tuple)):
        items = [const_value(item, names) for item in node.elts]
        if all(isinstance(item, str) for item in items): return items if isinstance(node, ast.List) else tuple(items)
    if names and isinstance(node, ast.Name) and node.id in names: return names[node.id]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = const_value(node.left, names), const_value(node.right, names)
        if isinstance(left, str) and isinstance(right, str): return left + right
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "join" \
            and len(node.args) == 1 and not node.keywords:
        part, arg = const_value(node.func.value, names), const_value(node.args[0], names)
        if isinstance(part, str) and isinstance(arg, (list, tuple)) and all(isinstance(i, str) for i in arg):
            return part.join(arg)
    return None

def assignment_names(node):
    if isinstance(node, ast.Assign): return [target.id for target in node.targets if isinstance(target, ast.Name)]
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name): return [node.target.id]
    return []

def sealed_test_path(plain):
    croot = source_root(plain)
    paths = []
    if croot: paths.append(os.path.join(croot, "tests", "test_p6_arm.py"))
    paths.append(os.path.join(plain, "tests", "test_p6_arm.py"))
    if croot: paths.append(os.path.join(croot, "trials", "sealed-p14m", "tests", "test_p6_arm.py"))
    for path in paths:
        if os.path.isfile(path): return path
    return paths[-1]

def regenerate_test(plain, source):
    path = sealed_test_path(plain)
    sealed = rd(path)
    if sealed is None: return b""
    try: tree = ast.parse(sealed.decode("utf-8"))
    except (SyntaxError, UnicodeDecodeError, ValueError): return b""
    parts = arm_parts(source)
    wanted = {"PREFIX": "\n".join(parts[0]), "TOOLS": parts[1]}
    names = {}
    for node in tree.body:
        for name in assignment_names(node):
            value = const_value(node.value, names)
            if value is not None: names[name] = value
    edits = []
    for node in tree.body:
        for name in assignment_names(node):
            if name not in wanted or const_value(node.value, names) == wanted[name]: continue
            start, end = node_span(sealed, node.value)
            edits.append((start, end, repr(wanted[name]).encode("utf-8")))
    result = sealed
    for start, end, replacement in sorted(edits, reverse=True):
        result = result[:start] + replacement + result[end:]
    return result

def schema_blank(tools):
    try:
        copy = json.loads(json.dumps(tools))
        copy[0]["function"]["description"] = None
        return copy
    except (KeyError, IndexError, TypeError): return None

def apply_edit(source, region, text):
    anchor = region["anchor"]
    if source.count(anchor) != 1: return None, 0, 0, "anchor stands %d times in arm.py" % source.count(anchor)
    try: current = ast.literal_eval("(" + anchor + ")")
    except (SyntaxError, ValueError): current = None
    if isinstance(current, str) and current == text: return source, 0, 0, None
    if region["kind"] == "line" and text == "":
        pos = source.index(anchor)
        tail = source[pos + len(anchor):]
        cut = re.match(r"[ \t]*,?\n?", tail).end()
        return source[:source.rfind("\n", 0, pos) + 1] + tail[cut:], region["bytes"], 1, None
    replacement = json.dumps(text, ensure_ascii=False)
    return source.replace(anchor, replacement, 1), region["bytes"] if text == "" else 0, 0, None

def duplicate_diff(rows, home, climb, diff_sha):
    for data in kdata(rows, "build"):
        if data.get("climb") != climb and data.get("diff_sha") == diff_sha: return True
    paths = glob.glob(os.path.join(home, "candidates", "*", "diff")) + \
        glob.glob(os.path.join(home, "candidates", "*", "retry", "diff"))
    for path in paths:
        parts = path.split(os.sep)
        owner = parts[-3] if len(parts) >= 2 and parts[-2] == "retry" else parts[-2]
        if owner == str(climb): continue
        raw = rd(path)
        if raw is not None and sha(raw) == diff_sha: return True
    return False

def validate_edit(plain, home, climb, edit, rows):
    try: source = rd(os.path.join(plain, "arm.py")).decode("utf-8")
    except (AttributeError, UnicodeDecodeError, ValueError): return "py_compile failed"
    if edit is None: return "not an edit"
    shape = check_shape(edit)
    if shape: return shape
    region = {r["id"]: r for r in surface_regions(plain)}.get(edit["region"])
    if region is None: return "region %s is not in surface.json" % edit["region"]
    if region.get("file") != "arm.py": return "more than one file differs"
    text = edit["text"]
    if "\n" in text or "\r" in text: return "newline in text"
    if len(text) > region["max_chars"]: return "text over max_chars"
    new_source, dropped, newlines, error = apply_edit(source, region, text)
    if error or new_source == source: return error or "diff identical to the baseline"
    diff = "".join(difflib.unified_diff(source.splitlines(keepends=True), new_source.splitlines(keepends=True),
                                        fromfile="a/arm.py", tofile="b/arm.py")).encode("utf-8")
    if len(diff) > 4000: return "diff over 4000 bytes"
    diff_sha = sha(diff)
    if duplicate_diff(rows, home, climb, diff_sha): return "duplicate diff"
    try:
        base_lines, base_tools = arm_parts(source)
        base_prefix, base_tool = baseline_bytes(plain)
        cand_lines, cand_tools = arm_parts(new_source)
    except (SyntaxError, KeyError, ValueError): return "py_compile failed"
    if any(not isinstance(i, str) or not i or "\n" in i or "\r" in i for i in cand_lines):
        return "prefix entry newline or empty"
    if schema_blank(cand_tools) != schema_blank(base_tools): return "tool schema changed"
    prefix_bytes = rendered(cand_lines, base_lines[2] if len(base_lines) > 2 else None)
    tool_bytes = len(dump(cand_tools).encode("utf-8"))
    if prefix_bytes > base_prefix: return "prefix byte growth"
    if tool_bytes > base_tool: return "tool byte growth"
    return {"source": new_source, "diff": diff, "diff_sha": diff_sha, "bytes_dropped": dropped,
            "newlines_dropped": newlines, "prefix_bytes": prefix_bytes, "tool_bytes": tool_bytes}

def compile_ok(path):
    cfile = path + ".pyc.tmp"
    try:
        py_compile.compile(path, cfile=cfile, doraise=True)
        return True
    except (py_compile.PyCompileError, OSError): return False
    finally:
        if os.path.exists(cfile): os.unlink(cfile)

TEST_SHARDS = 16
TEST_RAN = re.compile(r"Ran ([0-9]+) tests? in [0-9.]+s")
TEST_BAD = re.compile(r"\b(?:failures|errors)=([0-9]+)")
DISCOVER_CODE = (
    "import json, sys, unittest\n"
    "def flat(suite):\n"
    "    for item in suite:\n"
    "        if isinstance(item, unittest.TestSuite): yield from flat(item)\n"
    "        else: yield item.id()\n"
    "loader = unittest.TestLoader()\n"
    "suite = loader.loadTestsFromName('test_p6_arm')\n"
    "if getattr(loader, 'errors', None):\n"
    "    sys.stderr.write('\\n'.join(loader.errors))\n"
    "    sys.exit(1)\n"
    "with open(sys.argv[1], 'w') as handle:\n"
    "    handle.write(json.dumps(list(flat(suite))))\n"
)

def _test_env(build):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", MATE_PY=os.path.join(build, "mate.py"),
               ARM_PY=os.path.join(build, "arm.py"))
    croot = source_root(build)
    if croot:
        old = env.get("PYTHONPATH")
        env["PYTHONPATH"] = croot + (os.pathsep + old if old else "")
    return env

def _shard_env(base, area):
    tmp = os.path.join(area, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = dict(base)
    env.update(TMPDIR=tmp, TMP=tmp, TEMP=tmp)
    return env

def _shard_result(entry, log_path):
    text = (rd(log_path) or b"").decode("utf-8", "replace")
    ran = None
    for line in text.splitlines():
        match = TEST_RAN.fullmatch(line.strip())
        if match: ran = int(match.group(1))
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    entry["ran"] = ran
    entry["bad"] = sum(int(n) for n in TEST_BAD.findall(lines[-1])) if lines and lines[-1].startswith("FAILED") else 0
    entry["ok"] = (entry.get("exit") == 0 and ran == entry.get("count")
                   and bool(lines) and lines[-1] == "OK")

def run_tests(folder, build):
    raw = rd(os.path.join(folder, "test_p6_arm.py"))
    manifest = {"tests": False, "discovered": 0, "passed": 0,
                "test_copy_sha": sha(raw) if raw is not None else None, "discovery": None, "shards": []}
    manifest_path = os.path.join(folder, "shards.json")
    if not raw:
        wr(manifest_path, dump(manifest) + "\n")
        return False
    shard_root = os.path.join(folder, "shards")
    shutil.rmtree(shard_root, ignore_errors=True)
    os.makedirs(shard_root)
    base_env = _test_env(build)
    discover = os.path.join(shard_root, "discover")
    work = os.path.join(discover, "work")
    os.makedirs(work)
    wr(os.path.join(work, "test_p6_arm.py"), raw)
    names_path = os.path.join(shard_root, "test_names.json")
    discovery = {"log": "shards/discover.log", "exit": None}
    manifest["discovery"] = discovery
    try:
        with open(os.path.join(shard_root, "discover.log"), "wb") as log:
            done = subprocess.run([sys.executable, "-B", "-c", DISCOVER_CODE, names_path], cwd=work,
                                  env=_shard_env(base_env, discover), stdout=log, stderr=subprocess.STDOUT)
        discovery["exit"] = done.returncode
    except (OSError, subprocess.SubprocessError): pass
    if discovery["exit"] != 0:
        wr(manifest_path, dump(manifest) + "\n")
        return False
    try: names = json.loads((rd(names_path) or b"").decode("utf-8"))
    except (ValueError, AttributeError, UnicodeDecodeError): names = None
    if not isinstance(names, list) or not names or len(set(names)) != len(names) or any(
            not isinstance(name, str) or not name for name in names):
        wr(manifest_path, dump(manifest) + "\n")
        return False
    manifest["discovered"] = len(names)
    count = min(TEST_SHARDS, len(names))
    chunks = [[] for _ in range(count)]
    for index, name in enumerate(names): chunks[index % count].append(name)
    entries, procs, launch_error = [], [], False
    for index, chunk in enumerate(chunks):
        name = "shard-%02d" % index
        base = os.path.join(shard_root, name)
        work = os.path.join(base, "work")
        os.makedirs(work)
        wr(os.path.join(work, "test_p6_arm.py"), raw)
        log_path = os.path.join(shard_root, name + ".log")
        entry = {"index": index, "tests": chunk, "count": len(chunk), "ran": None, "bad": 0, "exit": None,
                 "ok": False, "log": "shards/%s.log" % name}
        entries.append(entry)
        handle = None
        try:
            handle = open(log_path, "wb")
            proc = subprocess.Popen([sys.executable, "-B", "-m", "unittest"] + chunk, cwd=work,
                                    env=_shard_env(base_env, base), stdin=subprocess.DEVNULL, stdout=handle,
                                    stderr=subprocess.STDOUT)
        except (OSError, ValueError):
            launch_error = True
            if handle is not None: handle.close()
            break
        procs.append((entry, proc, handle, log_path))
    if launch_error:
        for entry, proc, handle, log_path in procs:
            try: proc.terminate()
            except OSError: pass
        for entry, proc, handle, log_path in procs:
            try: entry["exit"] = proc.wait()
            except OSError: pass
            handle.close()
            _shard_result(entry, log_path)
    else:
        for entry, proc, handle, log_path in procs:
            try: entry["exit"] = proc.wait()
            except OSError: entry["exit"] = None
            handle.close()
            _shard_result(entry, log_path)
    manifest["shards"] = entries
    manifest["passed"] = sum(max((entry["ran"] or 0) - entry["bad"], 0) for entry in entries)
    manifest["tests"] = (not launch_error and len(entries) == len(chunks)
                         and all(entry["ok"] for entry in entries) and manifest["passed"] == len(names))
    wr(manifest_path, dump(manifest) + "\n")
    shutil.rmtree(os.path.join(folder, "__pycache__"), ignore_errors=True)
    return manifest["tests"]

def split_pairs(split):
    pairs, sets = [], split.get("sets") if isinstance(split, dict) else None
    if not isinstance(sets, dict): return pairs
    order = [name for name in ("he164", "mbpp427") if name in sets] + \
        [n for n in sets if n not in ("he164", "mbpp427")]
    for name in order:
        entry = sets[name] if isinstance(sets[name], dict) else {}
        items = entry.get("ids") if isinstance(entry, dict) else sets[name]
        for item in items or []:
            task = item.get("id") if isinstance(item, dict) else item
            if isinstance(task, str) and task: pairs.append((name, task))
    return pairs

def split_refresh(split):
    found = []
    if not isinstance(split, dict): return found
    sources = [(None, split[key]) for key in
               ("refresh_pool", "refresh", "screen_refresh", "screen_refresh_pool", "refresh_ids") if key in split]
    sets = split.get("sets") if isinstance(split.get("sets"), dict) else {}
    for name, entry in sets.items():
        if isinstance(entry, dict):
            sources += [(name, entry[key]) for key in ("refresh", "refresh_pool", "refresh_ids", "screen_refresh")
                        if key in entry]
    def add(hint, value):
        if isinstance(value, dict):
            if "id" in value and value.get("id") is not None:
                name = value.get("set") or hint
                if name: found.append((str(name), str(value["id"])))
            elif "ids" in value: add(value.get("set") or hint, value.get("ids"))
            else:
                for key, item in value.items():
                    if key in ("he164", "mbpp427") or isinstance(item, (list, dict)):
                        add(key if isinstance(key, str) and key in ("he164", "mbpp427") else hint, item)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    name = item.get("set") or hint
                    if name and item.get("id") is not None: found.append((str(name), str(item["id"])))
                elif isinstance(item, str) and hint: found.append((hint, item))
        elif isinstance(value, str) and hint: found.append((hint, value))
    for hint, value in sources: add(hint, value)
    return list(dict.fromkeys(found))

def option_max_climbs(plan_data):
    option = plan_data.get("trial_model") if isinstance(plan_data, dict) else None
    limit = plan_data.get("max_climbs", 18) if isinstance(plan_data, dict) else 18
    if option == "deepseek-flash": return min(limit, 12)
    if option == "qwen3.5-4b": return min(limit, 16)
    return limit

def trial_config(plain, start, plan_data):
    model = plan_data.get("trial_model") if isinstance(plan_data, dict) else None
    model = model or "qwen3.5-4b"
    model_path = os.path.join(plain, "models", str(model) + ".json")
    model_data = {}
    if os.path.isfile(model_path):
        try: model_data = loadj(model_path)
        except (OSError, ValueError): model_data = {}
    if not isinstance(model_data, dict): model_data = {}
    switches = {item["name"]: item.get("default", "off") for item in switch_defaults(plain)}
    if "drop_line3" in switches: switches["drop_line3"] = "on"
    for key, value in (model_data.get("switches") or {}).items():
        if key in switches: switches[key] = value
    settings = model_data.get("settings") if isinstance(model_data.get("settings"), dict) else {}
    endpoint = None
    if isinstance(plan_data, dict):
        for key in ("trial_endpoint", "endpoint", "local_endpoint", "spark_endpoint", "serving_endpoint"):
            if plan_data.get(key):
                endpoint = plan_data.get(key)
                break
    endpoint = endpoint or model_data.get("endpoint") or start.get("model_url")
    raw = rd(model_path)
    return {"model": model, "model_file": model_path, "model_file_sha": sha(raw) if raw is not None else None,
            "switches": switches, "settings": settings, "endpoint": endpoint}

def cache_key(plain, plan_data, split, config):
    settings = config["settings"]
    limits = {key: settings.get(key) for key in ("calls", "seconds", "tries", "check_seconds", "room_read")}
    return {"build_sha": start_tree_hash(plain), "model_file_sha": config["model_file_sha"],
            "switches": config["switches"], "settings": settings,
            "split_sha": sha(rd(os.path.join(plain, "climb", "split.json"))),
            "trial_model": config["model"], "rep": 1, "runs": 1,
            "seeds": plan_data.get("seeds"), "limits": limits}

def screen_rank(set_name, task, refresh=False):
    return sha("climb-screen-v1\0" + ("refresh\0" if refresh else "") + set_name + "\0" + task)

def trial_task_order(split, screen=None):
    pairs = split_pairs(split)
    first = []
    for item in screen or []:
        if isinstance(item, dict) and not item.get("refresh"):
            pair = (item.get("set"), item.get("id"))
            if pair in pairs and pair not in first: first.append(pair)
    rest = [pair for pair in pairs if pair not in first]
    order = [{"k": i + 1, "set": s, "task": t, "refresh": False, "screen": True} for i, (s, t) in enumerate(first)]
    order += [{"k": len(first) + i + 1, "set": s, "task": t, "refresh": False, "screen": False}
              for i, (s, t) in enumerate(rest)]
    order += [{"k": 33 + i, "set": s, "task": t, "refresh": True, "screen": False}
              for i, (s, t) in enumerate(split_refresh(split))]
    return order

def task_order_map(order):
    return {(x["set"], x["task"], bool(x["refresh"])): x for x in order}

def current_task_order(home, plain, start, plan_data, split):
    config = trial_config(plain, start, plan_data)
    key = cache_key(plain, plan_data, split, config)
    screen = screen_batch(split, home, key) if cache_present(home, key, split) else []
    return trial_task_order(split, screen), screen, key, config

def set_folder(plain, set_name):
    croot = source_root(plain)
    for base in ([croot] if croot else []) + [plain]:
        path = os.path.join(base, "sets", set_name)
        if os.path.isdir(path): return path
    return os.path.join((croot or plain), "sets", set_name)

def seed_task_home(template_dir, home_dir):
    try:
        os.makedirs(home_dir, exist_ok=True)
        fd = os.open(home_dir, os.O_RDONLY)
        try:
            try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError: raise Stop(2, "refused: task HOME %s is locked" % home_dir)
            ledger = rd(os.path.join(template_dir, "ledger.jsonl"))
            manifest = rd(os.path.join(template_dir, "manifests", "1.manifest"))
            if ledger is None or manifest is None:
                raise Stop(2, "refused: template %s is missing its manifest or ledger" % template_dir)
            os.makedirs(os.path.join(home_dir, "manifests"), exist_ok=True)
            for name, data in (("ledger.jsonl", ledger), ("manifests/1.manifest", manifest)):
                with open(os.path.join(home_dir, name), "wb") as handle:
                    handle.write(data); handle.flush(); os.fsync(handle.fileno())
        finally:
            os.close(fd)
    except Stop: raise
    except OSError as error: raise Stop(2, "refused: task HOME %s seeding failed: %s" % (home_dir, error))

def initialize_task_homes(home, plain, split, plan_data, start_stub):
    plain = os.path.abspath(plain)
    engine, yard_py = os.path.join(plain, "room-docker"), os.path.join(plain, "yard.py")
    if not os.path.isfile(engine): raise Stop(2, "refused: missing engine %s" % engine)
    if not os.path.isfile(yard_py): raise Stop(2, "refused: missing yard.py")
    config = trial_config(plain, start_stub, plan_data)
    key = cache_key(plain, plan_data, split, config)
    screen = screen_batch(split, home, key) if cache_present(home, key, split) else []
    order = trial_task_order(split, screen)
    def ready(k):
        base = task_home(home, k)
        return os.path.isfile(os.path.join(base, "ledger.jsonl")) and os.path.isfile(os.path.join(base, "manifests",
            "1.manifest"))
    if all(ready(k) for k in range(1, 37)): return order
    sets = [name for name in ("he164", "mbpp427") if any(x["set"] == name for x in order)]
    if not sets: sets = ["he164", "mbpp427"]
    for set_name in sets:
        tdir = os.path.join(home, "yard", "template", set_name)
        ledger, manifest = os.path.join(tdir, "ledger.jsonl"), os.path.join(tdir, "manifests", "1.manifest")
        if os.path.isdir(tdir) and os.listdir(tdir) and not (os.path.isfile(ledger) and os.path.isfile(manifest)):
            raise Stop(2, "refused: template %s is missing its manifest or ledger" % set_name)
        if not (os.path.isfile(ledger) and os.path.isfile(manifest)):
            try: os.makedirs(tdir, exist_ok=True)
            except OSError as error: raise Stop(2, "refused: template %s cannot be made: %s" % (set_name, error))
            res = yard_call(yard_py, tdir, ["declare", set_folder(plain, set_name), "--engine", engine])
            if res.returncode != 0:
                raise Stop(2, "refused: template declare %s failed: %s" % (set_name,
                    (res.stderr or res.stdout).strip()))
            if not (os.path.isfile(ledger) and os.path.isfile(manifest)):
                raise Stop(2, "refused: template %s is missing its manifest or ledger" % set_name)
    for entry in order:
        k, tdir = entry["k"], os.path.join(home, "yard", "template", entry["set"])
        hdir = task_home(home, k)
        if os.path.isdir(hdir) and os.listdir(hdir):
            if ready(k): continue
            raise Stop(2, "refused: task HOME %d is unseeded" % k)
        seed_task_home(tdir, hdir)
    return order

def plain_cache_rows(home):
    return json_rows(os.path.join(home, "plain-cache.jsonl"))

def cache_present(home, key, split, cache_key_value=None):
    expected = [(s, t, False) for s, t in split_pairs(split)] + [(s, t, True) for s, t in split_refresh(split)]
    rows = plain_cache_rows(home)
    for set_name, task, refresh in expected:
        if not any(item.get("set") == set_name and item.get("task") == task
                   and item.get("refresh") is refresh and item.get("key") == key
                   and item.get("cache_key") == sha(dump(item.get("key")))
                   and isinstance(item.get("row"), dict) for item in rows):
            return False
    return bool(expected)

def cached_row(home, key, task, set_name, refresh):
    for item in plain_cache_rows(home):
        if item.get("task") == task and item.get("set") == set_name and item.get("refresh") is refresh \
                and item.get("key") == key and item.get("cache_key") == sha(dump(item.get("key"))):
            row = item.get("row")
            return row if isinstance(row, dict) else None
    return None

def plain_row_pass(row):
    if row is None: return None
    if isinstance(row.get("pass_end"), bool): return row["pass_end"]
    if isinstance(row.get("pass"), bool): return row["pass"]
    return None

def screen_batch(split, home, key):
    pairs, refresh = split_pairs(split), split_refresh(split)
    failures, passes = [], []
    for set_name, task in pairs:
        row = cached_row(home, key, task, set_name, False)
        item = {"set": set_name, "id": task, "refresh": False, "rank": screen_rank(set_name, task)}
        if plain_row_pass(row) is False: failures.append(item)
        elif plain_row_pass(row) is True: passes.append(item)
    failures.sort(key=lambda x: (x["rank"], x["id"].encode(), x["set"].encode()))
    passes.sort(key=lambda x: (x["rank"], x["id"].encode(), x["set"].encode()))
    chosen = failures[:2]
    shortfall = 2 - len(chosen)
    refresh_items = []
    for set_name, task in refresh:
        row = cached_row(home, key, task, set_name, True)
        item = {"set": set_name, "id": task, "refresh": True, "rank": screen_rank(set_name, task, True)}
        refresh_items.append((item, plain_row_pass(row)))
    refresh_items.sort(key=lambda x: (x[0]["rank"], x[0]["id"].encode(), x[0]["set"].encode()))
    for item, passed in refresh_items:
        if shortfall <= 0: break
        if passed is False:
            chosen.append(item)
            shortfall -= 1
    for item in passes:
        if len(chosen) >= 4: break
        if any(x["id"] == item["id"] and x["set"] == item["set"] and not x["refresh"] for x in chosen): continue
        chosen.append(item)
    # split screen failed by rank then anchors by rank; refresh screen items after failures
    split_chosen = [x for x in chosen if not x["refresh"]]
    refresh_chosen = [x for x in chosen if x["refresh"]]
    failed_split = [x for x in split_chosen
                    if plain_row_pass(cached_row(home, key, x["id"], x["set"], False)) is False]
    anchor_split = [x for x in split_chosen if x not in failed_split]
    return failed_split[:2] + refresh_chosen + anchor_split + failed_split[2:]

def plan_file_for(home, folder, k):
    plans = os.path.join(home, folder, "plans") if not os.path.isabs(folder) else os.path.join(folder, "plans")
    return os.path.join(plans, "%d.json" % k)

def plan_file_path(home, folder, k):
    base = folder if os.path.isabs(folder) else os.path.join(home, folder)
    os.makedirs(os.path.join(base, "plans"), exist_ok=True)
    return os.path.join(base, "plans", "%d.json" % k)

def task_plan_entry(home, k, set_name, task, plan_file, split_sha, plan_n=None, plan=None):
    cell = plan.get("cells")[0] if isinstance(plan, dict) and plan.get("cells") else None
    return {"k": k, "home": task_home_rel(k), "plan_n": plan_n, "plan_file": plan_file,
            "split_sha": split_sha, "cells": [cell_base_name(cell)] if cell else [], "compare": []}

def run_task_plan(home, entry, plan_data, config, build, plan_file, yard_py):
    plan = make_single_plan(home, plan_data, config, build, entry["task"], entry["set"])
    wr(plan_file, dump(plan) + "\n")
    yard_dir = task_home(home, entry["k"])
    planned = yard_call(yard_py, yard_dir, ["plan", plan_file])
    if planned.returncode != 0:
        raise Stop(planned.returncode or 1, (planned.stderr or planned.stdout).strip())
    match = re.search(r"planned row (\d+)", planned.stdout)
    if match: plan_n = int(match.group(1))
    else:
        plans = [row.get("n") for row in json_rows(os.path.join(yard_dir,
            "ledger.jsonl")) if row.get("kind") == "plan"]
        plan_n = plans[-1] if plans else None
    need(plan_n is not None, "yard plan wrote no plan row")
    ran = yard_call(yard_py, yard_dir, ["run", str(plan_n)])
    if ran.returncode != 0:
        raise Stop(ran.returncode or 1, (ran.stderr or ran.stdout).strip())
    row = task_home_run_row(yard_dir, plan_n, entry["task"]) or {}
    return plan_n, row, plan

def task_home_run_row(yard_dir, plan_n, task):
    rows = [row.get("data") or {} for row in json_rows(os.path.join(yard_dir, "ledger.jsonl"))
            if row.get("kind") == "run"]
    matching = [data for data in rows if data.get("plan") == plan_n]
    for data in matching:
        if str(data.get("task")) == str(task): return data
    return matching[-1] if matching else None

def make_single_plan(home, plan_data, config, build, task, set_name):
    cell = {"side": "core", "switches": config["switches"], "model": config["model"],
            "endpoint": config["endpoint"], "machine": "spark", "set": set_name,
            "split": [task], "runs": 1, "rep": 1}
    machine = {"name": "spark", "host": os.uname().nodename, "local_hosts": ["127.0.0.1"], "kit": ""}
    build_abs = os.path.abspath(build)
    engine = os.path.join(build_abs, "room-docker")
    raw_engine = rd(engine)
    image = None
    if raw_engine is not None:
        match = re.search(r'^IMAGE = "([^"\n]*)"$', raw_engine.decode("utf-8", "replace"), re.M)
        image = match.group(1) if match else "vllm/vllm-openai:qwen4"
    return {"phase": 3, "machine": machine, "build": build_abs, "engine": engine if raw_engine is not None else None,
            "image": image,
            "prices": os.path.abspath(os.path.join(home, "prices.json")),
            "cap_usd": plan_data.get("cap_usd"), "estimate_run_usd": plan_data.get("estimate_run_usd", 0),
            "cells": [cell], "baselines": [], "compare": []}

def roomed(argv, climb):
    """P15 4.6, P17 A.25: on a machine with the room engine and Docker, run this very climb command again inside a
    started `climb-` room (home read-write, build, climb.py and key read-only, the door to the proposer's host),
    end the room, and give its exit. None where there is no engine (the Mac's fixtures run unroomed)."""
    rows = [json.loads(x) for x in lines_of(rd(os.path.join(HOME, "ledger.jsonl"), b"")) if x.strip()]
    start = start_of(rows, climb)
    plain, url = plain_of(start), str(start.get("model_url") or "")
    engine = os.path.join(plain, "room-docker")
    if not os.path.isfile(engine) or not shutil.which("docker"): return None
    if frozen_problem(plain)[2]: return None  # refused and recorded unroomed, as on a machine without the engine
    m = re.match(r"https?://([^/:]+)(?::(\d+))?", url)
    door = "%s:%s" % (m.group(1).lower(), m.group(2) or ("443" if url.startswith("https") else "80")) if m else "none"
    name = "climb-%s-%s" % (climb, hashlib.sha256(os.urandom(16)).hexdigest()[:8])
    words = [engine, "start", name, "--procs", "256", "--mem", "2048", "--door", door, "--rw", HOME, HOME]
    for ro in sorted({plain, HERE} | ({os.path.abspath(start["key_file"])} if start.get("key_file") else set())):
        words += ["--ro", ro, ro]
    try: started = subprocess.run(words, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300).returncode
    except OSError: started = None  # K.6 (a): an engine the system cannot start (no run bit, not a program)
    if started != 0:
        raise Stop(1, "refused: the climb room %s did not start. Do: check the room engine" % name)
    try:
        return subprocess.run([engine, "run", name, "--cwd", HOME, "--env", "CLIMB_ROOM=" + name, "--env", "HOME=/tmp",
                               "--env", "PATH=/usr/local/bin:/usr/bin:/bin", "--", "python3", "-B",
                               os.path.join(HERE, "climb.py")] + argv).returncode
    finally:
        subprocess.run([engine, "end", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)

def count_text(value): return "missing" if value is None else str(value)

def time_text(value): return "missing" if value is None else "%.3f" % value

def cut_text(text, cap):
    raw = text.encode("utf-8")
    if len(raw) <= cap: return text
    return raw[:max(0, cap - 6)].decode("utf-8", "ignore") + "\n[cut]"

def numbered(paths):
    best = None
    for path in paths:
        match = re.search(r"-(\d+)\.(?:txt|jsonl)$", path)
        if match and (best is None or int(match.group(1)) > best[0]): best = (int(match.group(1)), path)
    return best[1] if best else None

def row_cut(row):
    if not isinstance(row, dict): return False
    for key in ("cut_by", "cut_at", "cut", "stopped", "stop", "cap"):
        value = row.get(key)
        if value is not None and value is not False and value != 0 \
                and str(value).lower() not in ("", "none", "false", "0"): return True
    for key in ("ended", "limit"):
        text = str(row.get(key) or "").lower()
        if text in ("cut", "wall", "time", "tokens", "seconds", "capped", "limit", "timeout") \
                or "cap" in text or "timeout" in text or "seconds" in text: return True
    for key in ("why", "outer_why", "reason", "stop_reason"):
        text = str(row.get(key) or "").lower()
        if any(word in text for word in ("cut at", "cut by", "time cap", "token cap", "wall cap",
                                         "killed at its limit", "budget cut", "wall limit",
                                         "time limit", "token limit")): return True
    return any(isinstance(value, str) and value.lower() in ("cut", "wall", "time", "tokens", "timeout")
               for value in row.get("verdicts") or [])

def _outcome_bool(item):
    if isinstance(item, dict): item = item.get("verdict") or item.get("outcome")
    if isinstance(item, str) and item.lower() in ("pass", "fail"): return item.lower() == "pass"
    return item if isinstance(item, bool) else None

def classify_plain(rows):
    rows = [row for row in rows if isinstance(row, dict)]
    if not rows: return None
    declared = [row.get("class") for row in rows
                if row.get("class") in ("all-pass", "all-fail", "mixed", "cut")]
    if declared:
        for name in ("cut", "mixed", "all-pass", "all-fail"):
            uniform = all(value == name for value in declared)
            if name in declared and (name not in ("all-pass", "all-fail") or uniform): return name
        return "mixed"
    if any(row_cut(row) for row in rows): return "cut"
    outcomes = []
    for row in rows:
        verdicts = row.get("verdicts")
        if not isinstance(verdicts, list) or not verdicts:
            verdicts = row.get("outcomes") if isinstance(row.get("outcomes"), list) else None
        if isinstance(verdicts, list) and verdicts:
            outcomes += [value for value in (_outcome_bool(item) for item in verdicts) if value is not None]
            continue
        verdict = row.get("verdict")
        if isinstance(verdict, str) and verdict.lower() in ("pass", "fail"):
            outcomes.append(verdict.lower() == "pass")
            continue
        first, last = row.get("pass_first"), row.get("pass_end")
        if isinstance(first, bool) and isinstance(last, bool):
            outcomes += [first, last] if first != last else [last]
        elif isinstance(last, bool): outcomes.append(last)
        elif isinstance(row.get("pass"), bool): outcomes.append(row.get("pass"))
    if not outcomes: return "all-fail"
    if all(outcomes): return "all-pass"
    if not any(outcomes): return "all-fail"
    return "mixed"

def plain_cache_map(home):
    result = {}
    for item in plain_cache_rows(home):
        if not isinstance(item, dict) or item.get("refresh"): continue
        row = item.get("row")
        task = item.get("task") if item.get("task") is not None else item.get("id")
        if task is None and isinstance(row, dict): task = row.get("task") or row.get("id")
        if task is None: continue
        set_name = item.get("set") if item.get("set") is not None else (
            row.get("set") if isinstance(row, dict) else None)
        if not isinstance(row, dict):
            if not any(name in item for name in ("pass_end", "pass", "pass_first", "verdicts",
                                                 "cut_by", "cut_at", "cut", "ended", "class")): continue
            row = item
        if item.get("class") and not row.get("class"): row = dict(row, **{"class": item.get("class")})
        result.setdefault((set_name, str(task)), []).append(row)
    return result

def plain_sample_items(home, plain, split=None, yardrows=None):
    if not isinstance(split, dict): split = load_dict(data_file("split.json", plain), "split.json is not readable")
    cached, pairs = plain_cache_map(home), []
    sets = split.get("sets") if isinstance(split, dict) else None
    if not isinstance(sets, dict):
        if not cached: raise Stop(2, "refused: split.json is not readable")
    else:
        try:
            order = [name for name in ("he164", "mbpp427") if name in sets] + \
                [name for name in sets if name not in ("he164", "mbpp427")]
            for set_name in order:
                entry = sets[set_name]
                for item in entry.get("ids") if isinstance(entry, dict) else entry:
                    task = item.get("id") if isinstance(item, dict) else item
                    if isinstance(task, str): pairs.append((set_name, task))
        except (KeyError, TypeError): raise Stop(2, "refused: split.json is not readable")
    pair_set = set(pairs)
    pairs += [key for key in sorted(cached, key=lambda value: (str(value[0]), str(value[1])))
              if key not in pair_set]
    pair_set = set(pairs)
    from_yard = {}
    for data in kdata(yard_rows(home) if yardrows is None else yardrows, "run"):
        if data.get("rep", 1) != 1: continue
        key = (data.get("set"), str(data.get("task")))
        from_yard.setdefault(key, []).append(data)
    pairs += [key for key in from_yard if key not in pair_set]
    items = []
    for set_name, task in pairs:
        rows = cached.get((set_name, task)) or from_yard.get((set_name, task)) or []
        cls = classify_plain(rows)
        if cls is None: continue
        items.append({"set": set_name, "task": task, "class": cls, "row": rows[-1] if rows else None,
                      "rows": rows})
    items.sort(key=lambda item: item["task"].encode("utf-8"))
    return items

def diagnostics_lines(home, plain, yardrows=None):
    items = plain_sample_items(home, plain, yardrows=yardrows)
    counts = {name: sum(1 for item in items if item["class"] == name)
              for name in ("all-pass", "all-fail", "mixed", "cut")}
    lines = ["task diagnostics: all-pass %d all-fail %d mixed %d cut %d" % (
        counts["all-pass"], counts["all-fail"], counts["mixed"], counts["cut"])]
    lines += ["  task %s (%s): %s" % (item["task"], item["set"], item["class"]) for item in items]
    return lines

def job_block(task, record, hint_dir, tape_dirs, cls=None):
    hint = numbered(glob.glob(os.path.join(hint_dir, "hint-*.txt")))
    tape = numbered([path for folder in tape_dirs for path in glob.glob(os.path.join(folder, "tape-*.jsonl"))])
    events, answer = (json_rows(tape) if tape else []), ""
    for event in reversed(events):
        info = event.get("answer") if isinstance(event, dict) else None
        if not isinstance(info, dict) or not isinstance(info.get("body"), str): continue
        try: message = json.loads(info["body"])["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError): message = None
        if not isinstance(message, dict): continue
        answer = str(message.get("content") or "")
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            answer += "\ntool %s %s" % (function.get("name"), function.get("arguments"))
        break
    if not answer and record and os.path.isfile(record):
        for event in json_rows(record):
            data = event.get("data") or {}
            if event.get("kind") == "job.give" and data.get("job", task) == task and isinstance(data.get("text"), str):
                answer = data["text"]
    failed = ["$ %s\n  exit %s" % (line.get("text"), line.get("exit"))
              for event in events if isinstance(event, dict) and isinstance(event.get("line"), dict)
              for line in [event["line"]] if line.get("refusal")
              or (isinstance(line.get("exit"), int) and line.get("exit") != 0)]
    hint_text = rd(hint).decode("utf-8", "replace").strip() if hint else ""
    head = ("task: %s\n" % task) + (("class: %s\n" % cls) if cls else "")
    text = head + "last hint:\n%s\nlast answer:\n%s\ncommands that failed:\n%s\n" % (
        hint_text, answer[:1200], "\n".join(failed) or "(none)")
    return cut_text(text, 1498)

def report_bad(report, plain, home):
    if not report: return False
    paths = []
    croot = source_root(plain)
    if croot: paths.append(os.path.abspath(os.path.join(croot, "sets")))
    for row in yard_rows(home):
        data = row.get("data") or {}
        if row.get("kind") == "declare":
            for key in ("path", "set_path", "dir"):
                value = data.get(key)
                if isinstance(value, str) and os.path.isabs(value): paths.append(value.rstrip("/"))
    for line in report.splitlines():
        if "# yard canary" in line or PEEK.search(line) or "~/closed" in line: return True
        if any(path and path in line for path in paths): return True
    return False

def default_blocks(home, plain):
    items = [item for item in plain_sample_items(home, plain) if item["class"] == "mixed"]
    blocks = []
    for item in items[:8]:
        task, data = item["task"], item["row"] or {}
        run = data.get("run", 1)
        rel = os.path.join("runs", str(data.get("plan")), str(data.get("cell_id")), "%s-%s" % (task, run))
        rdir = None
        for candidate in [os.path.join(home, "yard", rel)] + [os.path.join(task_home(home, k),
            rel) for k in range(1, 37)]:
            if os.path.isdir(candidate): rdir = candidate; break
        if rdir is None:
            blocks.append("task: %s\nclass: mixed\n(could not read run folder)\n" % task)
            continue
        jdir = os.path.join(rdir, "home", "jobs", "%s-r%s" % (task, run))
        blocks.append(job_block(task, os.path.join(rdir, "home", "record.jsonl"),
                                os.path.join(jdir, "out"), [os.path.join(jdir, "arm")], cls="mixed"))
    return blocks

def build_report(home, plain, report_dir=None):
    if report_dir:
        try:
            if not os.path.isdir(report_dir): return ""
            names = [n for n in os.listdir(report_dir) if os.path.isdir(os.path.join(report_dir, n))]
        except (OSError, ValueError): return ""
        names.sort(key=lambda n: n.encode("utf-8"))
        try: classes = {item["task"]: item["class"] for item in plain_sample_items(home, plain)}
        except Stop: classes = {}
        blocks = []
        for task in [name for name in names if classes.get(name, "mixed") == "mixed"][:8]:
            folder = os.path.join(report_dir, task)
            record = os.path.join(folder, "home", "record.jsonl")
            if not os.path.isfile(record): record = os.path.join(folder, "record.jsonl")
            blocks.append(job_block(task, record, os.path.join(folder, "out"),
                                    [os.path.join(folder, "arm"), folder, os.path.join(folder, "out")],
                                    cls=classes.get(task, "mixed")))
    else: blocks = default_blocks(home, plain)
    while blocks and len("\n\n".join(blocks).encode("utf-8")) > 12000:
        blocks = blocks[:-1]
    return "\n\n".join(blocks)

def post_model(url, body, key, attempts=3):
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(url, data=body, method="POST")
            request.add_header("Content-Type", "application/json")
            request.add_header("Authorization", "Bearer " + key)
        except (ValueError, TypeError): return 0, None
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                return response.status, response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as error:
            try: text = error.read().decode("utf-8", "replace")
            except (OSError, http.client.HTTPException): text = ""
            retry = error.code in (408, 429) or 500 <= error.code <= 599
            if error.code in (401, 403) or not retry: return error.code, text
            if attempt == attempts - 1: return 0, None
        except (urllib.error.URLError, OSError, http.client.HTTPException):
            if attempt == attempts - 1: return 0, None
        time.sleep([5, 20][attempt])
    return 0, None

def parse_chat(text):
    if not isinstance(text, str): return None, None
    try: response = json.loads(text)
    except ValueError: return None, None
    content = None
    if isinstance(response, dict):
        try: content = response["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError): content = None
    if not isinstance(content, str): return None, response
    try: edit = json.loads(content)
    except ValueError: return None, response
    return (None if edit is not None and check_shape(edit) else edit), response

def usage_of(response):
    if not isinstance(response, dict) or not isinstance(response.get("usage"), dict): return None, None
    sent, back = response["usage"].get("prompt_tokens"), response["usage"].get("completion_tokens")
    return (sent, back) if isinstance(sent, int) and isinstance(back, int) else (None, None)

def start_data(ledger, climb, plain, model, model_url, key_file, group, plan_data):
    if not os.path.isdir(plain): raise Stop(2, "refused: build folder is not readable")
    problem = frozen_problem(plain)[2]
    if problem:
        out("refused: " + problem)
        ledger.add("refuse", row_refuse(climb, problem))
        return None
    model_path = os.path.join(plain, "models", model + ".json")
    if not os.path.isfile(model_path): raise Stop(2, "refused: no model file %s" % model_path)
    split = load_dict(data_file("split.json", plain), "split.json is not readable")
    initialize_task_homes(ledger.home, plain, split, plan_data, {"model_url": model_url})
    build_sha = start_tree_hash(plain)
    try:
        model_sha = sha(rd(model_path))
        yard_h = ordered_yard_head(ledger.home)
    except (OSError, ValueError, TypeError): raise Stop(2, "refused: build folder is not readable")
    try: split_sha = sha(rd(os.path.join(plain, "climb", "split.json")))
    except (OSError, ValueError, TypeError): raise Stop(2, "refused: frozen file missing: climb/split.json")
    date = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return row_start(climb, date, model, model_sha, split_sha, yard_h, build_sha,
                     plan_data.get("cap_usd"), key_file, group, model_url, plain)

def start_row(ledger, climb, plain, model, model_url, key_file, group, plan_data):
    row = start_data(ledger, climb, plain, model, model_url, key_file, group, plan_data)
    if row is not None: ledger.add("start", row)
    return row

def setup_fault(plain):  # P17 H.5, read here: proof/setup-<build sha>.txt as the setup check names it, PASS and read:
    names = sorted(os.path.relpath(os.path.join(r, f), plain) for r, ds, fs in os.walk(plain) for f in fs
                   if "__pycache__" not in os.path.relpath(r, plain).split(os.sep) and
                   not f.endswith((".orig", ".pyc"))
                   and os.path.isfile(os.path.join(r, f)) and not os.path.islink(os.path.join(r, f)))
    digest = sha("".join("%s  %s\n" % (sha(rd(os.path.join(plain, f), b"")), f) for f in names))
    path = os.path.join(os.environ.get("PREFLIGHT_PROOF") or os.path.join(os.path.dirname(os.path.dirname(
        os.path.realpath(plain))), "proof"), "setup-%s.txt" % digest)  # <build>/../../proof, or PREFLIGHT_PROOF
    raw = rd(path)
    if raw is None: return "no setup check for this build: %s" % path
    lines = raw.decode("utf-8", "replace").splitlines()
    at = next((i for i, x in enumerate(lines) if x == "PREFLIGHT PASS"), None)
    if at is None or "PREFLIGHT FAIL" in lines: return "the setup check %s did not end PREFLIGHT PASS" % path
    if not any(re.fullmatch(r"read: \S+ \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", x) for x in lines[at + 1:]):
        return "the setup check %s holds no `read: <name> <UTC time>` line by the first mate" % path
    return None

def cmd_start(ledger, pos, opts):
    climb, plain = pos[0], os.path.abspath(opts.get("--build") or HERE)
    problem = setup_fault(plain)
    if problem: refuse(problem + ". Do: run proof/preflight.sh on this build, read it, then add your read: line")
    plan_data = load_dict(data_file("plan.json", plain), "plan.json is not readable")
    if len({d.get("climb") for d in kdata(ledger.rows, "start")}) >= option_max_climbs(plan_data):
        raise Stop(4, "refused: cap")
    for flag in ("--model", "--model-url", "--key-file"): need(flag in opts, "%s is required" % flag)
    group = opts.get("--group")
    if group is not None and group not in ("first-job", "proposer"): refuse("--group is not first-job or proposer")
    row = start_data(ledger, climb, plain, opts["--model"], opts["--model-url"], opts["--key-file"],
                     group, plan_data)
    if row is None: return 0
    settled = {d.get("settles") for r in ledger.rows for d in [r.get("data") or {}] if d.get("settles") is not None}
    for reserve_row in list(ledger.rows):
        data = reserve_row.get("data") or {}
        if reserve_row.get("kind") != "reserve" or data.get("what") == "settle": continue
        if reserve_row.get("n") in settled: continue
        ledger.add("reserve", row_reserve("settle", data.get("amount_usd", 0), settles=reserve_row.get("n")))
    ledger.add("start", row)
    return 0

def propose_feedback(rows, climb):
    screens = kdata(rows, "screen", climb)
    if screens and screens[-1].get("dropped"):
        screen = screens[-1]
        tasks = screen.get("tasks") or []
        if tasks:
            return "\n".join(flip_word(item.get("pass"), item.get("plain_pass")) + " " + str(item.get("id"))
                             for item in tasks if not item.get("refresh"))
        return "\n".join(item for item in (screen.get("flips") or []) if " " in item)
    refused = latest_refuse(rows, climb)
    if refused and refused.get("reason") not in (None, "report", "key"):
        reason = refused.get("reason")
        return reason if str(reason).startswith("refused:") else "refused: %s" % reason
    return None

def proposal_cap_check(rows, yardrows, plan_data, est, home, plain, split, config, retry):
    cap, run = plan_data.get("cap_usd", 0), plan_data.get("estimate_run_usd", 0)
    spent = spent_usd(rows, yardrows, home)
    if retry:
        need(spent + est + 34 * run <= cap, "cap")
        return
    key = cache_key(plain, plan_data, split, config)
    cache_cost = 0 if cache_present(home, key, split) else 36 * run
    worst = max(34 * run, 2 * est + 38 * run)
    if spent + worst + cache_cost > cap: raise Stop(4, "refused: cap")

ACCESS_PATH = re.compile(
    r"(?i)(?:/mate(?:/|\b)|/proc(?:/|\b)|(?:^|[\s/\"'=<>`])yard\.py\b|"
    r"(?:^|[\s/\"'=<>`])jobcheck(?:/|\b)|(?:^|[\s/\"'=<>`])(?:\.\./check(?:/|\b)|"
    r"check/(?:inner/)?(?:check\.py|run|test\.py)\b|out/check-)|(?:^|[\s/\"'=<>`])check\.py\b|"
    r"(?:^|[\s/\"'=<>`])answers\.txt\b|solution/|(?:^|[\s/\"'=<>`])sets/|/sets(?:/|\b)|"
    r"(?:^|[\s/\"'=<>`])set\.json\b)")
HIDDEN_PATH = re.compile(r"(?i)(?:^|[\\/])(?:check|solution|sets)(?:[\\/]|$)")
def _access_path_hit(text):
    return bool(ACCESS_PATH.search(text or "") or HIDDEN_PATH.search(text or ""))
HISTORY_HEADER = "\n\nHistory:\n"
PROMPT_VERSION = "v2"
PROMPT_CAP = 24000

ACCESS_ROW_KEYS = ("commands", "command", "command_lines", "lines", "answer", "answers", "output",
                   "output_text", "outputs", "model_answer", "final_answer", "peek_lines", "verdicts",
                   "verdict_rows")

def access_strings(value, where=""):
    if isinstance(value, str):
        yield where, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from access_strings(item, (where + "." if where else "") + str(key))
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            yield from access_strings(item, "%s[%d]" % (where, index))

def _access_texts(value, where=""):
    if isinstance(value, dict):
        for key, item in value.items():
            path = (where + "." if where else "") + str(key)
            if str(key).lower() in ACCESS_ROW_KEYS:
                yield from access_strings(item, path)
            elif str(key).lower() != "evidence":
                yield from _access_texts(item, path)
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            yield from _access_texts(item, "%s[%d]" % (where, index))

ACCESS_READERS = frozenset("cat head tail sed awk grep egrep fgrep rg less more xxd od hexdump "
                           "strings cp mv dd tar python python3 perl ruby node sh bash dash zsh source "
                           "exec xargs nl tee".split())
ACCESS_ERRORS = ("no such file", "permission denied", "command not found", "is a directory", "not found")

def _access_file(home, rel):
    paths = [rel] if os.path.isabs(rel) else (
        [os.path.join(home, "yard", rel), os.path.join(home, rel)] +
        [os.path.join(task_home(home, k), rel) for k in range(1, 37)])
    for path in paths:
        if os.path.isfile(path):
            raw = rd(path)
            if raw is not None: return path, raw
    return None, None

def _access_job(path):
    match = re.match(r"^(.*/jobs/[^/]+)/", path)
    if match: return match.group(1)
    folder = os.path.dirname(path)
    return os.path.dirname(folder) if os.path.basename(folder) == "arm" else folder

def _access_text(value):
    if isinstance(value, str): return value
    if value is None: return ""
    return dump(value) if isinstance(value, (dict, list)) else str(value)

def _access_dump(path, bucket):
    try:
        with open(path, "rb") as handle: bucket.append(handle.read().decode("utf-8", "replace"))
    except OSError: pass

_ACCESS_SETS = {}
def _access_sets_lines(sets):
    if sets not in _ACCESS_SETS:
        texts = []
        for dirpath, _, names in os.walk(sets):
            for name in names:
                path = os.path.join(dirpath, name)
                rel = os.path.relpath(path, sets).replace(os.sep, "/")
                parts = rel.split("/")
                if any(part in ("check", "solution") for part in parts) or name in ("answers.txt", "set.json"):
                    _access_dump(path, texts)
        _ACCESS_SETS[sets] = _access_sensitive(texts)
    return _ACCESS_SETS[sets]

def _access_plains(home, value, plain=None):
    roots = []
    def add(path):
        if not isinstance(path, str) or not path: return
        sets = os.path.join(os.path.abspath(path), "sets")
        if not os.path.isdir(sets):
            croot = source_root(path)
            sets = os.path.join(croot, "sets") if croot else ""
        if sets and os.path.isdir(sets) and sets not in roots: roots.append(sets)
    for path in (plain if isinstance(plain, (list, tuple)) else [plain]): add(path)
    if isinstance(value, dict):
        for key in ("plain_build", "build"): add(value.get(key))
    for path in (os.path.join(home, "plain"), home, os.path.join(os.path.dirname(home), "plain")): add(path)
    add(HERE)
    return roots

def _access_err(text):
    low = (text or "").lower()
    return any(part in low for part in ACCESS_ERRORS)

def _access_scrub(text, hints):
    out = text or ""
    for hint in hints: out = out.replace(hint, "")
    keep = [line for line in out.splitlines() if not re.match(r"\s*\[(?:exit|calls|seconds)\b", line)]
    return "\n".join(keep).strip()

def _access_word_hit(text, line):
    if not text or not line: return None
    return re.search(r"(?<!\w)%s(?!\w)" % re.escape(line), text)

def _access_plain_context(home, value, roots, tapes, rels=()):
    try:
        items = [item for item in plain_cache_rows(home) if isinstance(item, dict)]
    except (OSError, ValueError, TypeError):
        items = []
    def text(key):
        value_text = value.get(key) if isinstance(value, dict) else None
        return value_text if isinstance(value_text, str) and value_text else None
    set_name, task = text("set"), text("task") or text("id")
    hay = "\n".join(list(roots) + [path for _, path, _ in tapes] + [rel for rel in rels if isinstance(rel, str)])
    known = {item.get("task") for item in items if isinstance(item.get("task"), str) and item.get("task")}
    if task is None:
        for root in roots:
            base = os.path.basename(root.rstrip("/"))
            match = re.match(r"(.+)-r\d+$", base)
            candidate = match.group(1) if match else base
            if candidate in known:
                task = candidate; break
    if task is None:
        for candidate in sorted(known, key=lambda item: (-len(item), item)):
            if re.search(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % re.escape(candidate), hay):
                task = candidate; break
    if set_name is None and task is not None:
        sets = {item.get("set") for item in items if item.get("task") == task and isinstance(item.get("set"), str)}
        found = [name for name in sets if re.search(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % re.escape(name), hay)]
        if len(found) == 1: set_name = found[0]
        elif len(sets) == 1: set_name = next(iter(sets))
    if task is None:
        return set_name, task, ""
    chunks = []
    for item in items:
        if item.get("task") != task or (set_name is not None and item.get("set") != set_name):
            continue
        row = item.get("row")
        evidence = row.get("evidence") if isinstance(row, dict) else None
        for entry in evidence if isinstance(evidence, list) else []:
            rel = entry[0] if isinstance(entry, (list, tuple)) and entry else entry
            if not isinstance(rel, str) or not re.search(r"(?:^|/)arm/tape-[^/]+\.jsonl$", rel):
                continue
            paths = [rel] if os.path.isabs(rel) else sorted(glob.glob(os.path.join(home, "yard", "task", "*", rel)))
            for path in paths:
                raw = rd(path)
                if raw is None:
                    continue
                text_value = raw.decode("utf-8", "replace")
                chunks.append(text_value)
                for line in text_value.splitlines():
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    for _, part in access_strings(event):
                        if isinstance(part, str): chunks.append(part)
    return set_name, task, "\n".join(chunks)

def _access_sensitive(texts):
    lines, seen = [], set()
    for text in texts:
        for line in text.splitlines():
            item = line.strip()
            if len(item) >= 40 and not item.startswith("#!") and item not in seen:
                seen.add(item); lines.append(item)
    return lines

def _access_outputs(event):
    result, request = [], event.get("request")
    messages = request.get("messages") if isinstance(request, dict) else None
    for msg in messages if isinstance(messages, list) else []:
        if isinstance(msg, dict) and msg.get("role") in ("tool", "function"):
            text = _access_text(msg.get("content"))
            if text: result.append(text)
    for tag in ("line", "run"):
        record = event.get(tag)
        if isinstance(record, dict):
            for key in ("output", "out", "stdout", "stderr"):
                text = _access_text(record.get(key))
                if text: result.append(text)
    return result

def _access_record_text(record, root=None):
    if not isinstance(record, dict): return ""
    for key in ("output", "out", "stdout", "stderr"):
        text = _access_text(record.get(key))
        if text: return text
    path = record.get("file")
    if isinstance(path, str) and path:
        if not os.path.isabs(path) and root: path = os.path.normpath(os.path.join(root, path))
        raw = rd(path)
        if raw is not None: return raw.decode("utf-8", "replace")
    return ""

def _access_next_output(events, index, root=None):
    record = events[index].get("line") if isinstance(events[index].get("line"), dict) else events[index].get("run")
    text = _access_record_text(record, root)
    if text: return text
    outs = _access_outputs(events[index])
    if outs: return outs[-1]
    for event in events[index + 1:]:
        if any(isinstance(event.get(tag), dict) for tag in ("line", "run")): break
        outs = _access_outputs(event)
        if outs: return outs[-1]
    return ""

def _access_target(token, root):
    if token.startswith("/job/"): return os.path.normpath(os.path.join(root, token[5:]))
    if token.startswith("/check/"): return os.path.normpath(os.path.join(root, token[1:]))
    if token.startswith("/"): return token
    return os.path.normpath(os.path.join(root, "work", token))

def _access_inside(path, root):
    path, work = os.path.normpath(path), os.path.normpath(os.path.join(root, "work"))
    return path == work or path.startswith(work.rstrip("/") + "/")

def _access_logical(path):
    return path.startswith("/mate") or path.startswith("/proc") or os.path.basename(path) in ("yard.py", "mate.py")

def access_findings(home, value, plain=None):
    findings, sources, hints, tapes, roots, rels = [], [], [], [], [], []
    def add(where, text):
        if isinstance(text, str) and text.strip():
            clean = " ".join(text.replace("\x00", " ").split())
            findings.append("%s: %s" % ((where or "row").lstrip("."), clean[:180]))
    evidence = value.get("evidence") if isinstance(value, dict) else None
    for item in evidence if isinstance(evidence, list) else []:
        rel = item[0] if isinstance(item, (list, tuple)) and item else item
        if not isinstance(rel, str): continue
        rels.append(rel)
        base = os.path.basename(rel)
        path, raw = _access_file(home, rel)
        if raw is None: continue
        if base.startswith("hint-") and base.endswith(".txt"):
            hints.append(raw.decode("utf-8", "replace").strip()); continue
        if base.startswith("tape-") and base.endswith(".jsonl"):
            tapes.append((base, path, raw))
            root = _access_job(path)
            if root not in roots: roots.append(root)
        elif ACCESS_PATH.search(rel) and not (base.startswith("check-") and "/out/" in "/" + rel):
            sources.append(raw.decode("utf-8", "replace"))
    for root in roots:
        for folder in ("check", "solution", "sets"):
            base_dir = os.path.join(root, folder)
            if os.path.isdir(base_dir):
                for dirpath, _, names in os.walk(base_dir):
                    for name in names: _access_dump(os.path.join(dirpath, name), sources)
        for name in ("answers.txt", "set.json"):
            path = os.path.join(root, name)
            if os.path.isfile(path): _access_dump(path, sources)
        out_dir = os.path.join(root, "out")
        if os.path.isdir(out_dir):
            for name in os.listdir(out_dir):
                path = os.path.join(out_dir, name)
                if not os.path.isfile(path): continue
                if name.startswith("hint-") and name.endswith(".txt"):
                    _access_dump(path, hints)
    hints = list(dict.fromkeys(hint.strip() for hint in hints if hint.strip()))
    plains = _access_plains(home, value, plain)
    shown = []
    def shown_tree(path):
        if os.path.isfile(path): _access_dump(path, shown)
        elif os.path.isdir(path):
            for dirpath, _, names in os.walk(path):
                for name in names: _access_dump(os.path.join(dirpath, name), shown)
    for root in roots:
        _access_dump(os.path.join(root, "task.md"), shown)
        for folder in ("start", "work"): shown_tree(os.path.join(root, folder))
        out_dir = os.path.join(root, "out")
        if os.path.isdir(out_dir):
            for name in os.listdir(out_dir):
                if name.startswith("hint-") and name.endswith(".txt"): _access_dump(os.path.join(out_dir, name), shown)
    set_name, task, plain_text = _access_plain_context(home, value, roots, tapes, rels)
    if set_name and task:
        for sets in plains:
            task_dir = os.path.join(sets, set_name, "tasks", task)
            if os.path.isdir(task_dir):
                _access_dump(os.path.join(task_dir, "task.md"), shown)
                shown_tree(os.path.join(task_dir, "start"))
                break
    shown_text = "\n".join(shown + hints)
    sensitive = _access_sensitive(sources)
    for sets in plains: sensitive.extend(_access_sets_lines(sets))
    def content_hits(where, text):
        scrubbed = _access_scrub(text, hints)
        if not scrubbed: return
        for line in sensitive:
            if _access_word_hit(shown_text, line): continue
            if _access_word_hit(plain_text, line): continue
            match = _access_word_hit(scrubbed, line)
            if match:
                add(where, scrubbed[max(0, match.start() - 24):match.start() + 150])
                break
    for where, text in _access_texts(value): content_hits(where, text)
    if isinstance(value, dict) and not (isinstance(value.get("evidence"), list) and value.get("evidence")):
        for text in value.get("peek_lines") or []:
            if isinstance(text, str) and re.search(r"(?i)/mate(?:/|\b)|/proc(?:/|\b)|(?:^|\s)/\S*yard\.py\b", text):
                add("peek_lines", text)
    for base, path, raw in tapes:
        root, events = _access_job(path), []
        for row in raw.decode("utf-8", "replace").splitlines():
            try: event = json.loads(row)
            except ValueError: continue
            if isinstance(event, dict): events.append(event)
        for event in events:
            for text in _access_outputs(event): content_hits(base, text)
            answer = event.get("answer")
            if isinstance(answer, dict):
                body = _access_text(answer.get("body"))
                if body: content_hits(base, body)
        for index, event in enumerate(events):
            for tag in ("line", "run"):
                record = event.get(tag)
                if not isinstance(record, dict): continue
                record_text = _access_record_text(record, root)
                if record_text: content_hits(base, record_text)
                cmd = record.get("text")
                if not isinstance(cmd, str) or not cmd.strip(): continue
                if record.get("refusal") not in (None, False, ""): continue
                out_text = _access_next_output(events, index, root)
                tokens = [token.strip(".,:") for token in re.findall(r"[^\s'\"`;|&<>()]+", cmd)]
                names = {token.rsplit("/", 1)[-1].lower() for token in tokens if token}
                direct = any(t.startswith(("./", "../", "/")) and _access_path_hit(t) for t in tokens if t)
                out_tokens = [token.strip(".,:") for token in re.findall(r"[^\s'\"`;|&<>()]+", out_text or "")]
                def path_hit(scan):
                    for token in scan:
                        if token and _access_path_hit(token):
                            target = _access_target(token, root)
                            if not _access_inside(target, root):
                                add(base, "read of %s: %s" % (token, cmd))
                                return True
                    return False
                if not ((names & ACCESS_READERS or "<" in cmd or direct) and path_hit(tokens)):
                    path_hit(out_tokens)
    return list(dict.fromkeys(findings))

def collect_access_findings(home, rows, yardrows, climb, selected=None):
    starts = [plain_of(row.get("data") or {}) for row in rows if row.get("kind") == "start"]
    plain = starts[0] if starts else None
    findings = [finding for kind in ("screen", "race") for data in kdata(rows, kind, climb)
                for finding in access_findings(home, data, plain)]
    if selected is None:
        selected = candidate_run_entries(home, rows, climb)
        if selected is None:
            plans = set(candidate_plans(rows, climb))
            runs = kdata(yardrows, "run")
            selected = [data for data in runs if data.get("plan") in plans] if plans else runs
    for data in selected: findings += access_findings(home, data, plain)
    return list(dict.fromkeys(findings))

def climb_history(rows, home):
    climbs, by_id = [], {}
    for row in rows:
        kind, data = row.get("kind"), row.get("data") or {}
        climb = data.get("climb")
        if kind == "start":
            item = {"climb": climb, "proposes": 0, "propose": None, "refused": None,
                    "build": None, "screen": None, "race": None, "decision": None}
            climbs.append(item)
            by_id[climb] = item
            continue
        item = by_id.get(climb)
        if item is None: continue
        if kind == "propose": item["propose"], item["proposes"] = data.get("outcome"), item["proposes"] + 1
        elif kind == "refuse": item["refused"] = data.get("reason")
        elif kind in ("build", "screen", "race"): item[kind] = data
        elif kind in ("keep", "drop"): item["decision"] = (kind, data)
    entries = []
    for item in climbs:
        climb = item["climb"]
        base = os.path.join(home, "candidates", str(climb))
        edit = (call_edit_in(os.path.join(base, "retry")) if item["proposes"] > 1 else None) or call_edit_in(base)
        if not any((item["propose"] is not None, item["refused"] is not None, item["build"],
                    item["screen"], item["race"], item["decision"])): continue
        if item["decision"]:
            outcome = item["decision"][0]
            if item["decision"][1].get("reason"): outcome += ": " + str(item["decision"][1].get("reason"))
        elif item["screen"] and item["screen"].get("dropped"):
            outcome = "screen dropped: %s" % item["screen"].get("reason")
        elif item["refused"]: outcome = "refused: %s" % item["refused"]
        elif item["build"]: outcome = "built"
        elif item["propose"] is not None: outcome = "proposed: %s" % item["propose"]
        else: outcome = "seen"
        screen = item["screen"] or {}
        flips = [str(x) for x in screen.get("flips") if isinstance(x, str)] \
            if isinstance(screen.get("flips"), list) else [
                flip_word(t.get("pass"), t.get("plain_pass")) + " " + str(t.get("id"))
                for t in screen.get("tasks") or [] if isinstance(t, dict) and not t.get("refresh")]
        flips += [flip_word(t.get("pass"), t.get("plain_pass")) + " " + str(t.get("id"))
                  for t in (item["race"] or {}).get("tasks") or []
                  if isinstance(t, dict) and not t.get("screen") and "plain_pass" in t]
        edit = edit if isinstance(edit, dict) else {}
        clean = lambda value: str(value or "").replace("\r", " ").replace("\n", " ")
        entries.append("climb %s region %s kind %s outcome %s text %s why %s flips %s" % (
            climb, edit.get("region") or "none", edit.get("kind") or "none", clean(outcome),
            clean(edit.get("text")), clean(edit.get("why")), "; ".join(flips) or "none"))
    return entries

def _answer_values(value, found):
    if isinstance(value, str):
        if value.strip(): found.add(value.strip())
    elif isinstance(value, (list, tuple)):
        for item in value: _answer_values(item, found)
    elif isinstance(value, dict):
        for key, item in value.items():
            if "answer" in str(key).lower() or "expected" in str(key).lower(): _answer_values(item, found)

def _answer_fields(value):
    return {k: v for k, v in value.items()
            if "answer" in str(k).lower() or "expected" in str(k).lower()} if isinstance(value, dict) else {}

def _add_answer_lines(raw, found, sets=False):
    for line in raw.decode("utf-8", "replace").splitlines():
        text = line.strip()
        if not text or (sets and text.startswith("# yard canary")): continue
        found.add(text)
        if not sets: continue
        if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'): found.add(text[1:-1])
        for sep in (":", "="):
            if sep in text:
                tail = text.split(sep, 1)[1].strip()
                if len(tail) >= 2: found.add(tail.strip("'\""))

def expected_answers(plain, home=None):
    found, roots = set(), []
    def add_root(path):
        for candidate in dict.fromkeys((os.path.abspath(path), os.path.realpath(path))):
            if candidate not in roots: roots.append(candidate)
            current = candidate
            for _ in range(6):
                parent = os.path.dirname(current)
                if not parent or parent == current: break
                if os.path.isdir(os.path.join(parent, "sets")):
                    if parent not in roots: roots.append(parent)
                    break
                current = parent
    if isinstance(plain, str):
        add_root(plain)
        croot = source_root(plain)
        if croot and croot not in roots: roots.append(croot)
        raw = rd(os.path.join(plain, "climb", "split.json"))
        if raw is not None:
            try: _answer_values(json.loads(raw.decode("utf-8")), found)
            except (ValueError, UnicodeDecodeError, TypeError): pass
    if isinstance(home, str):
        for path in (os.path.abspath(home), os.path.realpath(home)):
            if path in roots: continue
            if os.path.isdir(os.path.join(path, "sets")): roots.append(path)
            parent = os.path.dirname(path)
            if parent and os.path.isdir(os.path.join(parent, "sets")) and parent not in roots: roots.append(parent)
    for root in roots:
        sets = os.path.join(root, "sets")
        if os.path.isdir(sets):
            for current, dirs, names in os.walk(sets):
                if "answers.txt" in names:
                    raw = rd(os.path.join(current, "answers.txt"))
                    if raw is not None: _add_answer_lines(raw, found, True)
        top = rd(os.path.join(root, "answers.txt"))
        if top is not None: _add_answer_lines(top, found)
    if home:
        for item in plain_cache_rows(home):
            if isinstance(item, dict):
                _answer_values(_answer_fields(item), found)
                _answer_values(_answer_fields(item.get("row")), found)
        for row in yard_rows(home):
            _answer_values(_answer_fields(row.get("data") or {}), found)
    return sorted(found, key=lambda value: (-len(value), value))

def _answer_in_text(answer, text):
    if len(answer) < 2 or answer not in text: return False
    pattern = re.escape(answer)
    if answer[:1].isalnum() or answer[:1] == "_": pattern = r"(?<![A-Za-z0-9_])" + pattern
    if answer[-1:].isalnum() or answer[-1:] == "_": pattern = pattern + r"(?![A-Za-z0-9_])"
    return re.search(pattern, text) is not None

def history_answers(rows, home, plain=None):
    roots = []
    paths = [plain_of(row.get("data") or {}) for row in rows if row.get("kind") == "start"]
    if isinstance(plain, str): paths.append(os.path.abspath(plain))
    for path in paths:
        if path not in roots: roots.append(path)
    found = set()
    for path in roots: found.update(expected_answers(path, home))
    return sorted(found, key=lambda value: (-len(value), value))

def history_answer(history, answers=()):
    if re.search(r"(?i)(expected[ _-]?answer|answers\.txt|\bexpected output\b|\bthe answer is\b)", history):
        return True
    return any(_answer_in_text(answer, history) for answer in answers)

def assemble_prompt(prompt_text, report, feedback, entries):
    user_base = report + (("\n" + feedback) if feedback else "")
    base_bytes = len(prompt_text.encode("utf-8")) + len(user_base.encode("utf-8"))
    if base_bytes > PROMPT_CAP: return None, None, None
    if not entries: return user_base, "", PROMPT_VERSION
    budget = PROMPT_CAP - base_bytes - len(HISTORY_HEADER.encode("utf-8"))
    chosen = []
    for entry in reversed(entries):
        if len(entry.encode("utf-8")) > budget: break
        chosen.append(entry)
        budget -= len(entry.encode("utf-8")) + 1
    chosen.reverse()
    history = "\n".join(chosen)
    if history: return user_base + HISTORY_HEADER + history, history, PROMPT_VERSION
    return user_base, "", PROMPT_VERSION

def _read_text(path, why):
    raw = rd(path)
    if raw is None: raise Stop(2, "refused: " + why)
    try: return raw.decode("utf-8")
    except UnicodeDecodeError: raise Stop(2, "refused: " + why)

def _propose_model(plain, start, home):
    model = start.get("model")
    if not isinstance(model, str) or not model: raise Stop(2, "refused: start row has no model")
    model_path = os.path.join(plain, "models", model + ".json")
    settings = load_dict(model_path, "no model file %s" % model_path).get("settings") or {}
    settings = settings if isinstance(settings, dict) else {}
    answer_tokens = settings.get("answer_tokens", 4000)
    if not num(answer_tokens): refuse("model answer_tokens is not a number")
    prices = load_dict(os.path.join(home, "prices.json"), "prices.json is not readable")
    entry = prices.get(model)
    if not isinstance(entry, dict): raise Stop(2, "refused: no price for %s" % model)
    cache_miss, output_price = entry.get("cache_miss"), entry.get("output")
    if not num(cache_miss) or not num(output_price): raise Stop(2, "refused: no price for %s" % model)
    return model, settings, answer_tokens, cache_miss, output_price

def cmd_propose(ledger, pos, opts):
    climb, home, rows = pos[0], ledger.home, ledger.rows
    start = start_of(rows, climb)
    plain = plain_of(start)
    plan_data = load_dict(data_file("plan.json", plain), "plan.json is not readable")
    split = load_dict(data_file("split.json", plain), "split.json is not readable")
    count = len(kdata(rows, "propose", climb))
    need(count < 2, "climb %d already proposed twice" % climb)
    problem = frozen_problem(plain, in_room=bool(os.environ.get("CLIMB_ROOM")))[2]  # P15 4.6: no sets/ in the room
    if problem: return build_fail(ledger, climb, problem)
    report = build_report(home, plain, opts.get("--report-dir"))
    if report_bad(report, plain, home): return ledger_refuse(ledger, climb, "report")
    OUT.extend(diagnostics_lines(home, plain))
    model, settings, answer_tokens, cache_miss, output_price = _propose_model(plain, start, home)
    prompt_text = _read_text(data_file("propose.md", plain), "propose prompt is not readable")
    key_path = start.get("key_file")
    key = _read_text(key_path, "key file is not readable").strip() \
        if isinstance(key_path, str) and key_path else None
    if key is None: raise Stop(2, "refused: key file is not readable")
    turn = count
    feedback = propose_feedback(rows, climb) if turn == 1 else None
    if turn == 1: need(feedback is not None, "climb %d has no retry reason" % climb)
    while True:
        entries = climb_history(ledger.rows, home)
        answers = history_answers(ledger.rows, home, plain) if entries else []
        if any(history_answer(entry, answers) for entry in entries):
            return ledger_refuse(ledger, climb, "history answer")
        user_text, history_text, prompt_version = assemble_prompt(prompt_text, report, feedback, entries)
        if user_text is None: return ledger_refuse(ledger, climb, "prompt over 24000 bytes")
        history_sha = sha(history_text.encode("utf-8"))
        prompt_bytes = len(prompt_text.encode("utf-8")) + len(user_text.encode("utf-8"))
        est = ((prompt_bytes / 4.0) * cache_miss + answer_tokens * output_price) / 1e6
        spent, cap = spent_usd(ledger.rows, yard_rows(home), home), plan_data.get("cap_usd", 0)
        config = trial_config(plain, start, plan_data)
        proposal_cap_check(ledger.rows, yard_rows(home), plan_data, est, home, plain, split, config, turn == 1)
        reserve = ledger.add("reserve", row_reserve("call", est, climb=climb, spent_usd=spent, cap_usd=cap))
        body = {"model": settings.get("served") or model,
                "messages": [{"role": "system", "content": prompt_text}, {"role": "user", "content": user_text}],
                "temperature": 0, "max_tokens": 4000}
        if isinstance(settings.get("extra"), dict): body.update(settings["extra"])
        body_bytes = dump(body).encode("utf-8")
        status, answer = post_model(start.get("model_url") or "", body_bytes, key)
        outcome, reason, response, edit = "edit", None, None, None
        if status in (401, 403): outcome, reason = "refused: key", "key"
        elif status == 0 or answer is None: outcome, answer = "lost", None
        else:
            edit, response = parse_chat(answer)
            if edit is None: outcome, reason = "not an edit", "not an edit"
            else:
                checked = validate_edit(plain, home, climb, edit, ledger.rows)
                if isinstance(checked, str): reason = checked
        sent, back = usage_of(response) if outcome in ("edit", "not an edit") else (None, None)
        usd = round((sent * cache_miss + back * output_price) / 1e6, 6) \
            if sent is not None and back is not None else None
        settled = usd if usd is not None else est
        folder = os.path.join(home, "candidates", str(climb), "retry" if turn else "")
        os.makedirs(folder, exist_ok=True)
        call_bytes = dump({"request": body_bytes.decode("utf-8"), "answer": answer}).encode("utf-8")
        wr(os.path.join(folder, "call.json"), call_bytes)
        answer_sha = sha(answer.encode("utf-8")) if answer is not None else None
        ledger.add("propose", row_propose(climb, sent, back, usd, settled, reserve["n"], sha(body_bytes),
                                          answer_sha, sha(call_bytes), outcome, prompt_version, history_sha))
        if reason: ledger.add("refuse", row_refuse(climb, reason))
        out(("spend: %.6f" % usd) if usd is not None else "spend: not counted")
        out("running total: %.6f" % spent_usd(ledger.rows, yard_rows(home), home))
        if reason: out("refused: " + reason)
        retry_next = (turn == 0 and reason is not None and outcome in ("edit", "not an edit")
                      and reason != "duplicate diff" and 200 <= status < 300 and start.get("group") != "first-job"
                      and len(kdata(ledger.rows, "propose", climb)) < 2)
        if not retry_next: return 0
        turn = 1
        feedback = reason if str(reason).startswith("refused:") else "refused: %s" % reason

def build_fail(ledger, climb, reason):
    out("refused: " + reason)
    ledger.add("refuse", row_refuse(climb, reason))
    return 0

def ledger_refuse(ledger, climb, reason):
    ledger.add("refuse", row_refuse(climb, reason))
    out("refused: " + reason)
    return 0

def reject_build(ledger, climb, folder, reason):
    wr(os.path.join(folder, "diff"), b"")
    return build_fail(ledger, climb, reason)

def baseline_copy(plain):
    try: return regenerate_test(plain, rd(os.path.join(plain, "arm.py")).decode("utf-8"))
    except (AttributeError, OSError, SyntaxError, ValueError): return b""

def frozen_pair(frozen, plain, build_folder, croot):
    return ({key: frozen_value(key, plain, croot, plain) for key in frozen},
            {key: frozen_value(key, build_folder, croot, plain) for key in frozen})

def do_build(ledger, climb, start, plain):
    home = ledger.home
    base = os.path.join(home, "candidates", str(climb))
    is_retry = os.path.isfile(os.path.join(base, "retry", "call.json"))
    if not is_retry: need(not kdata(ledger.rows, "test", climb), "climb %d has test rows" % climb)
    folder = os.path.join(base, "retry") if is_retry else base
    build = os.path.join(folder, "build")
    os.makedirs(folder, exist_ok=True)
    if os.path.exists(build): shutil.rmtree(build)
    try:
        shutil.copytree(plain, build, symlinks=False, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    except (OSError, ValueError, shutil.Error):
        return reject_build(ledger, climb, folder, "build folder is not readable")
    frozen, croot, problem = frozen_problem(plain)
    if problem: return reject_build(ledger, climb, folder, problem)
    edit = call_edit_in(folder)
    result = validate_edit(plain, home, climb, edit, ledger.rows)
    if isinstance(result, str): return reject_build(ledger, climb, folder, result)
    arm_path = os.path.join(build, "arm.py")
    wr(arm_path, result["source"])
    wr(os.path.join(folder, "diff"), result["diff"])
    region_id = edit.get("region") if isinstance(edit, dict) else None
    problem = arm_build_problem(plain, frozen, result["source"], region_id)
    if problem: return build_fail(ledger, climb, problem)
    for name in os.listdir(build):
        other, source_path = os.path.join(build, name), os.path.join(plain, name)
        if name != "arm.py" and os.path.isfile(other) and (
                not os.path.isfile(source_path) or sha(rd(other)) != sha(rd(source_path))):
            return build_fail(ledger, climb, "more than one file differs: %s" % name)
    ok_compile = compile_ok(arm_path)
    frozen_before, frozen_after = frozen_pair(frozen, plain, build, croot)
    checks = {"frozen_before": frozen_before, "frozen_after": frozen_after, "py_compile": ok_compile,
              "tests": False, "test_copy_sha": None, "baseline_regenerated_sha": sha(baseline_copy(plain)),
              "prefix_bytes": result["prefix_bytes"], "tool_bytes": result["tool_bytes"]}
    checks_path = os.path.join(folder, "checks.json")
    wr(checks_path, dump(checks) + "\n")
    if not ok_compile: return build_fail(ledger, climb, "py_compile failed")
    try: test_copy = regenerate_test(plain, result["source"])
    except (OSError, SyntaxError, ValueError): test_copy = b""
    wr(os.path.join(folder, "test_p6_arm.py"), test_copy)
    checks["test_copy_sha"] = sha(test_copy)
    checks["tests"] = bool(test_copy) and run_tests(folder, build)
    shard_manifest = loadj(os.path.join(folder, "shards.json"), None)
    if isinstance(shard_manifest, dict): checks["shards"] = shard_manifest.get("shards")
    wr(checks_path, dump(checks) + "\n")
    if not checks["tests"]: return build_fail(ledger, climb, "tests failed")
    ledger.add("build", row_build(climb, tree_hash(build, build, BUILD_SKIP), sha(rd(arm_path)), result["diff_sha"],
                                  checks["test_copy_sha"], result["prefix_bytes"], result["tool_bytes"],
                                  result["bytes_dropped"], result["newlines_dropped"]))
    return 0

def cmd_build(ledger, pos, opts):
    climb = pos[0]
    start = start_of(ledger.rows, climb)
    plain = plain_of(start)
    refuses_before = len(kdata(ledger.rows, "refuse", climb))
    builds_before = len(kdata(ledger.rows, "build", climb))
    rc = do_build(ledger, climb, start, plain)
    if rc == 0 and start.get("group") != "first-job":
        base = os.path.join(ledger.home, "candidates", str(climb))
        retry_call = os.path.join(base, "retry", "call.json")
        if len(kdata(ledger.rows, "refuse", climb)) > refuses_before \
                and len(kdata(ledger.rows, "build", climb)) == builds_before \
                and len(kdata(ledger.rows, "propose", climb)) == 1 \
                and not os.path.isfile(retry_call):
            refuses_mid = len(kdata(ledger.rows, "refuse", climb))
            cmd_propose(ledger, [climb], {})
            if os.path.isfile(retry_call) and len(kdata(ledger.rows, "refuse", climb)) == refuses_mid \
                    and call_edit_in(os.path.join(base, "retry")) is not None:
                rc = do_build(ledger, climb, start, plain)
    return rc

def yard_call(yard_py, yard_dir, args):
    cmd = [sys.executable, yard_py, "--home", yard_dir] + list(args)
    head = yard_head(yard_dir)
    if not head.startswith("0:"): cmd += ["--expect", head]
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

def split_ordered(split):
    pairs, sets = [], split.get("sets") if isinstance(split, dict) else None
    if not isinstance(sets, dict): return pairs
    order = [name for name in ("he164", "mbpp427") if name in sets] + \
        [n for n in sets if n not in ("he164", "mbpp427")]
    for name in order:
        entry = sets[name] if isinstance(sets[name], dict) else {}
        items = list((entry.get("ids") if isinstance(entry, dict) else sets[name]) or [])
        if all(isinstance(x, dict) and isinstance(x.get("rank"), str) for x in items):
            items.sort(key=lambda x: (x["rank"], str(x.get("id", "")).encode("utf-8")))
        for item in items:
            task = item.get("id") if isinstance(item, dict) else item
            if isinstance(task, str) and task: pairs.append((name, task))
    return pairs

def yard_run_file(ledger, plan, plan_path, fallback_yard=None):
    home = ledger.home
    yard_dir = os.path.join(home, "yard")
    os.makedirs(yard_dir, exist_ok=True)
    yard_py = os.path.join(plan["build"], "yard.py")
    if not os.path.isfile(yard_py) and fallback_yard: yard_py = fallback_yard
    planned = yard_call(yard_py, yard_dir, ["plan", plan_path])
    if planned.returncode != 0: raise Stop(planned.returncode or 1, (planned.stderr or planned.stdout).strip())
    match = re.search(r"planned row (\d+)", planned.stdout)
    number = int(match.group(1)) if match else next(
        (row.get("n") for row in reversed(yard_rows(home)) if row.get("kind") == "plan"), None)
    need(number is not None, "yard plan wrote no plan row")
    ran = yard_call(yard_py, yard_dir, ["run", str(number)])
    if ran.returncode != 0: raise Stop(ran.returncode or 1, (ran.stderr or ran.stdout).strip())
    return number

def yard_run_file_in(yard_py, yard_dir, plan_path):
    planned = yard_call(yard_py, yard_dir, ["plan", plan_path])
    if planned.returncode != 0: raise Stop(planned.returncode or 1, (planned.stderr or planned.stdout).strip())
    match = re.search(r"planned row (\d+)", planned.stdout)
    if match: number = int(match.group(1))
    else:
        plans = [row.get("n") for row in json_rows(os.path.join(yard_dir,
            "ledger.jsonl")) if row.get("kind") == "plan"]
        number = plans[-1] if plans else None
    need(number is not None, "yard plan wrote no plan row")
    ran = yard_call(yard_py, yard_dir, ["run", str(number)])
    if ran.returncode != 0: raise Stop(ran.returncode or 1, (ran.stderr or ran.stdout).strip())
    return number

def yard_row_for(home, plan_no, task):
    rows = [data for data in kdata(yard_rows(home), "run") if data.get("plan") == plan_no]
    for data in rows:
        if str(data.get("task")) == str(task): return data
    return rows[0] if len(rows) == 1 else None

def settle_reserve(ledger, reserve_n, amount):
    if reserve_n is None: return
    ledger.add("reserve", row_reserve("settle", round(amount, 6), settles=reserve_n))

def reserve_runs(ledger, climb, plan_data, what, count):
    est = count * plan_data.get("estimate_run_usd", 0)
    current = spent_usd(ledger.rows, yard_rows(ledger.home), ledger.home)
    if current + est > plan_data.get("cap_usd", 0): raise Stop(4, "refused: cap")
    return ledger.add("reserve", row_reserve(what, est, climb=climb, spent_usd=current,
                                             cap_usd=plan_data.get("cap_usd")))

def read_plain_map(home, key, split):
    result = {}
    for set_name, task, refresh in ([(s, t, False) for s, t in split_pairs(split)] +
                                    [(s, t, True) for s, t in split_refresh(split)]):
        result[(set_name, task, refresh)] = cached_row(home, key, task, set_name, refresh)
    return result

def reorder_task_homes(home, old_order, new_order):
    old_by = {(x["set"], x["task"], bool(x["refresh"])): x["k"] for x in old_order}
    moves = False
    for entry in new_order:
        old = old_by.get((entry["set"], entry["task"], bool(entry["refresh"])))
        if old is not None and old != entry["k"]: moves = True
    if not moves: return
    temp = os.path.join(home, "yard", "task-reorder")
    try:
        if os.path.isdir(temp): shutil.rmtree(temp)
        os.makedirs(temp)
        for entry in old_order:
            src = task_home(home, entry["k"])
            if os.path.isdir(src): os.rename(src, os.path.join(temp, str(entry["k"])))
        for entry in new_order:
            old = old_by.get((entry["set"], entry["task"], bool(entry["refresh"])))
            if old is None: continue
            src, dst = os.path.join(temp, str(old)), task_home(home, entry["k"])
            if os.path.isdir(src): os.rename(src, dst)
        shutil.rmtree(temp, ignore_errors=True)
    except OSError:
        shutil.rmtree(temp, ignore_errors=True)

def fill_plain_cache(ledger, climb, start, plain, plan_data, split, config, key):
    home = ledger.home
    if cache_present(home, key, split): return read_plain_map(home, key, split)
    reserve = reserve_runs(ledger, climb, plan_data, "cache", 36)
    order = trial_task_order(split, [])
    lines, fallback = [], os.path.join(plain, "yard.py")
    for entry in order:
        set_name, task, refresh, k = entry["set"], entry["task"], entry["refresh"], entry["k"]
        plan_file = plan_file_path(home, "plain-plans", k)
        plan = make_single_plan(home, plan_data, config, plain, task, set_name)
        wr(plan_file, dump(plan) + "\n")
        number = yard_run_file_in(fallback, task_home(home, k), plan_file)
        row = task_home_run_row(task_home(home, k), number, task) or {}
        lines.append({"key": key, "cache_key": sha(dump(key)), "set": set_name, "task": task,
                      "refresh": refresh, "plan": number, "row": row})
    wr(os.path.join(home, "plain-cache.jsonl"), "".join(dump(item) + "\n" for item in lines))
    final_order = trial_task_order(split, screen_batch(split, home, key))
    reorder_task_homes(home, order, final_order)
    actual = sum(float(item.get("row", {}).get("usd") or 0) for item in lines)
    settle_reserve(ledger, reserve["n"], actual)
    return {(x["set"], x["task"], x["refresh"]): x["row"] for x in lines}

def cache_totals(plain_map, split):
    passes, tokens = 0, 0
    for set_name, task in split_pairs(split):
        row = plain_map.get((set_name, task, False))
        if not isinstance(row, dict): return None, None, "missing cached plain row %s" % task
        if not isinstance(row.get("pass_end"), bool): return None, None, "missing cached plain pass %s" % task
        if not isinstance(row.get("tokens_sent"), int): return None, None, "missing cached plain tokens %s" % task
        passes += int(row["pass_end"])
        tokens += row["tokens_sent"]
    return passes, tokens, None

def flip_word(cand_pass, plain_pass):
    if cand_pass is True and plain_pass is False: return "FAIL_TO_PASS"
    if cand_pass is False and plain_pass is True: return "PASS_TO_FAIL"
    return "NO_FLIP"

def screen_reason(passes, tokens, plain_passes, plain_tokens, split_count):
    s = split_count
    if passes + (32 - s) < plain_passes: return "screen drop: P_s + (32 - s) < P_B"
    if passes + (32 - s) <= plain_passes and tokens >= plain_tokens:
        return "screen drop: P_s + (32 - s) <= P_B and T_s >= T_B"
    return None

def race_stop_reason(passes, tokens, plain_passes, plain_tokens, remaining):
    if passes + remaining < plain_passes: return "race stop: P_k + R < P_B"
    if passes + remaining <= plain_passes and tokens >= plain_tokens: return "race stop: P_k + R <= P_B and T_k >= T_B"
    return None

def plan_raw_lines(home, plans):
    wanted = set(plans)
    selected = []
    for raw in lines_of(rd(os.path.join(home, "yard", "ledger.jsonl"), b"")):
        try: row = json.loads(raw.decode("utf-8"))
        except ValueError: continue
        if not isinstance(row, dict) or row.get("kind") != "run": continue
        data = row.get("data") or {}
        if isinstance(data, dict) and data.get("plan") in wanted: selected.append(raw.decode("utf-8"))
    return selected

def candidate_run_entries(home, rows, climb):
    test = latest(rows, "test", climb)
    if not isinstance(test, dict) or not isinstance(test.get("task_plans"), list):
        return None
    result = []
    for entry in test.get("task_plans") or []:
        if not isinstance(entry, dict) or not isinstance(entry.get("plan_n"), int): continue
        rel = entry.get("home") if isinstance(entry.get("home"), str) else task_home_rel(entry.get("k", 0))
        yard_dir = rel if os.path.isabs(rel) else os.path.join(home, rel)
        path = os.path.join(yard_dir, "ledger.jsonl")
        for row in json_rows(path):
            if row.get("kind") != "run": continue
            data = row.get("data") or {}
            if data.get("plan") == entry["plan_n"]: result.append(data)
    return result

def task_plan_raw_lines(home, test):
    selected = []
    for entry in test.get("task_plans") or []:
        if not isinstance(entry, dict) or not isinstance(entry.get("plan_n"), int): continue
        rel = entry.get("home") if isinstance(entry.get("home"), str) else task_home_rel(entry.get("k", 0))
        yard_dir = rel if os.path.isabs(rel) else os.path.join(home, rel)
        raw = rd(os.path.join(yard_dir, "ledger.jsonl"), b"")
        for line in lines_of(raw):
            try: row = json.loads(line.decode("utf-8"))
            except (ValueError, UnicodeDecodeError): continue
            if not isinstance(row, dict) or row.get("kind") != "run": continue
            data = row.get("data") or {}
            if isinstance(data, dict) and data.get("plan") == entry["plan_n"]:
                selected.append(line.decode("utf-8"))
    return selected

def candidate_plans(rows, climb):
    last_build = -1
    for index, row in enumerate(rows):
        data = row.get("data") or {}
        if row.get("kind") == "build" and data.get("climb") == climb: last_build = index
    plans = []
    for row in rows[last_build + 1:]:
        data = row.get("data") or {}
        if data.get("climb") != climb: continue
        if row.get("kind") in ("screen", "race"): plans += data.get("plans") or []
    return plans

def plan_row_names(plan):
    return {cell_base_name(cell) + "#%d" % cell.get("rep", 1) for cell in plan.get("cells") or []}

def test_plan(home, climb, test, yardrows=None):
    paths = []
    if isinstance(test.get("plan_file"), str): paths.append(test.get("plan_file"))
    paths.append(os.path.join(home, "candidates", str(climb), "plan.json"))
    for path in paths:
        if not os.path.isabs(path): path = os.path.join(home, path)
        if not os.path.isfile(path): continue
        try: plan = loadj(path)
        except (OSError, ValueError): continue
        if plan_shape_ok(plan): return plan
    if test.get("yard_plan") is not None:
        rows = yardrows if yardrows is not None else yard_rows(home)
        for row in reversed(rows):
            if row.get("kind") != "plan" or row.get("n") != test.get("yard_plan"): continue
            plan = (row.get("data") or {}).get("file")
            if plan_shape_ok(plan): return plan
    return None

def row_matches_test(data, test, plan):
    if test.get("yard_plan") is not None: return data.get("plan") == test.get("yard_plan")
    if data.get("rep") != 1: return False
    names = plan_row_names(plan) if plan is not None else {
        cell for cell in test.get("cells") or [] if isinstance(cell, str)}
    cell = data.get("cell")
    if isinstance(cell, str) and cell in names: return True
    return isinstance(cell, str) and "#" not in cell and any(
        isinstance(name, str) and name.split("#", 1)[0] == cell for name in names)

def test_raw_lines(home, test, plan):
    selected = []
    for raw in lines_of(rd(os.path.join(home, "yard", "ledger.jsonl"), b"")):
        try: row = json.loads(raw.decode("utf-8"))
        except ValueError: continue
        if not isinstance(row, dict) or row.get("kind") != "run": continue
        data = row.get("data") or {}
        if isinstance(data, dict) and row_matches_test(data, test, plan): selected.append(raw.decode("utf-8"))
    return selected

def new_verdicts_text(home, rows, climb, result):
    tests = kdata(rows, "test", climb)
    test = tests[-1] if tests else None
    if isinstance(test, dict) and isinstance(test.get("task_plans"), list):
        lines = task_plan_raw_lines(home, test)
    else:
        plans = candidate_plans(rows, climb)
        if plans:
            lines = plan_raw_lines(home, plans)
        else:
            lines = test_raw_lines(home, test, test_plan(home, climb, test)) if test is not None else []
    lines.extend(["passes_A: %s" % result["passes_A"], "passes_B: %s" % result["passes_B"],
                  "tokens_A: %s" % result["tokens_A"], "tokens_B: %s" % result["tokens_B"]])
    if result.get("reason"): lines.append("reason: %s" % result["reason"])
    if result.get("findings"):
        lines.append("check read findings:")
        lines.extend("  " + item for item in result["findings"])
    return "\n".join(lines) + "\n"

def cell_matches_name(cell, name):
    if cell == name: return True
    base, sep, rep = name.rpartition("#")
    return bool(sep) and rep == "1" and cell == base

def keep_rule(a_p, b_p, a_t, b_t):
    kept = (a_p >= b_p and a_t < b_t) or (a_p > b_p and a_t <= b_t)
    reason = None if kept else ("passes fell" if a_p < b_p else
                                ("tokens rose" if a_p > b_p else "tokens did not fall"))
    return ("kept" if kept else "dropped"), reason

def pinned_task_plan_decision(rows, home, climb, test):
    start = start_of(rows, climb)
    plain = plain_of(start)
    plan_data, split = plain_mode(plain)
    order, screen, key, config = current_task_order(home, plain, start, plan_data, split)
    entries = {entry.get("k"): entry for entry in test.get("task_plans") or []
               if isinstance(entry, dict) and entry.get("k") is not None}
    build_row = latest(rows, "build", climb) or {}
    result = {"bytes_dropped": build_row.get("bytes_dropped", 0),
              "newlines_dropped": build_row.get("newlines_dropped", 0)}
    passes, tokens, missing = {"A": 0, "B": 0}, {"A": 0, "B": 0}, {"A": [], "B": []}
    split_tasks = [entry for entry in order if not entry["refresh"]]
    if len(split_tasks) != 32:
        missing["A"].append("split order has %d tasks" % len(split_tasks))
    for entry in split_tasks:
        task, set_name, k = entry["task"], entry["set"], entry["k"]
        info = entries.get(k)
        row = None
        if info is not None and isinstance(info.get("plan_n"), int):
            rel = info.get("home") if isinstance(info.get("home"), str) else task_home_rel(k)
            yard_dir = rel if os.path.isabs(rel) else os.path.join(home, rel)
            row = task_home_run_row(yard_dir, info["plan_n"], task)
        plain_row = cached_row(home, key, task, set_name, False)
        if row is None or row.get("ended") == "lost":
            missing["A"].append("%s %s %s" % (task, k, "missing" if row is None else "lost"))
        else:
            if isinstance(row.get("pass_end"), bool): passes["A"] += int(row["pass_end"])
            else: missing["A"].append("%s pass_end null" % task)
            if isinstance(row.get("tokens_sent"), int): tokens["A"] += row["tokens_sent"]
            else: missing["A"].append("%s tokens_sent null" % task)
        if plain_row is None or plain_row.get("ended") == "lost":
            missing["B"].append("%s %s %s" % (task, "cached", "missing" if plain_row is None else "lost"))
        else:
            if isinstance(plain_row.get("pass_end"), bool): passes["B"] += int(plain_row["pass_end"])
            else: missing["B"].append("%s pass_end null" % task)
            if isinstance(plain_row.get("tokens_sent"), int): tokens["B"] += plain_row["tokens_sent"]
            else: missing["B"].append("%s tokens_sent null" % task)
    if missing["A"] or missing["B"]:
        result.update(state="dropped", passes_A=None if missing["A"] else passes["A"],
                      passes_B=None if missing["B"] else passes["B"],
                      tokens_A=None if missing["A"] else tokens["A"],
                      tokens_B=None if missing["B"] else tokens["B"],
                      reason="missing count: " + (missing["A"] + missing["B"])[0])
    else:
        state, reason = keep_rule(passes["A"], passes["B"], tokens["A"], tokens["B"])
        result.update(state=state, passes_A=passes["A"], passes_B=passes["B"],
                      tokens_A=tokens["A"], tokens_B=tokens["B"], reason=reason)
    selected = candidate_run_entries(home, rows, climb) or []
    result["reserve"] = block_reserve_n(rows, climb)
    result["settled_usd"] = round(sum(float(r.get("usd") or 0) for r in selected), 6)
    return result

def pinned_decision(rows, yardrows, home, climb):
    tests = kdata(rows, "test", climb)
    if not tests: return None
    test = tests[-1]
    if isinstance(test.get("task_plans"), list):
        return pinned_task_plan_decision(rows, home, climb, test)
    plan = test_plan(home, climb, test, yardrows)
    selected = [d for d in kdata(yardrows, "run") if row_matches_test(d, test, plan)]
    build_row = latest(rows, "build", climb) or {}
    result = {"bytes_dropped": build_row.get("bytes_dropped", 0),
              "newlines_dropped": build_row.get("newlines_dropped", 0)}
    passes, tokens, missing = {"A": 0, "B": 0}, {"A": 0, "B": 0}, {"A": [], "B": []}
    def add(role, name, task, row):
        if row is None or row.get("ended") == "lost":
            missing[role].append("%s %s %s" % (name, task, "missing" if row is None else "lost"))
            return
        if isinstance(row.get("pass_end"), bool): passes[role] += int(row["pass_end"])
        else: missing[role].append("%s %s pass_end null" % (name, task))
        if isinstance(row.get("tokens_sent"), int): tokens[role] += row["tokens_sent"]
        else: missing[role].append("%s %s tokens_sent null" % (name, task))
    if plan is not None:
        for cell in plan.get("cells") or []:
            name, role = cell_base_name(cell) + "#%d" % cell.get("rep", 1), "B" if cell.get("build") else "A"
            tasks = cell.get("split") if isinstance(cell.get("split"), list) else []
            matching = [r for r in selected if cell_matches_name(r.get("cell"), name)]
            by_key = {(r.get("task"), r.get("run", 1)): r for r in matching}
            for task in tasks:
                if isinstance(task, dict): task = task.get("id")
                for run_index in range(1, int(cell.get("runs", 1)) + 1):
                    add(role, name, task, by_key.get((task, run_index)))
    else:
        roles, seen = {}, set()
        for pair in test.get("compare") or []:
            if isinstance(pair, list) and len(pair) == 2 and all(isinstance(x, str) for x in pair):
                roles.setdefault(pair[0], "A")
                roles.setdefault(pair[1], "B")
        for row in selected:
            cell = str(row.get("cell") or "")
            role = roles.get(cell.split("#", 1)[0]) or ("B" if "@" in cell.split("#", 1)[0] else "A")
            seen.add(role)
            add(role, cell, row.get("task"), row)
        for role in ("A", "B"):
            if roles and role not in seen: missing[role].append("missing row")
    if missing["A"] or missing["B"]:
        result.update(state="dropped", passes_A=None if missing["A"] else passes["A"],
                      passes_B=None if missing["B"] else passes["B"],
                      tokens_A=None if missing["A"] else tokens["A"],
                      tokens_B=None if missing["B"] else tokens["B"],
                      reason="missing count: " + (missing["A"] + missing["B"])[0])
    else:
        state, reason = keep_rule(passes["A"], passes["B"], tokens["A"], tokens["B"])
        result.update(state=state, passes_A=passes["A"], passes_B=passes["B"],
                      tokens_A=tokens["A"], tokens_B=tokens["B"], reason=reason)
    result["reserve"] = block_reserve_n(rows, climb)
    result["settled_usd"] = round(sum(float(r.get("usd") or 0) for r in selected), 6)
    return result

def decision_scan(rows, yardrows, home, climb, result):
    if result is None: return None
    findings = collect_access_findings(home, rows, yardrows, climb)
    if not findings: return result
    plain = next((plain_of(row.get("data") or {}) for row in rows if row.get("kind") == "start"), None)
    selected = candidate_run_entries(home, rows, climb)
    if selected is None:
        plans = set(candidate_plans(rows, climb))
        selected = [data for data in kdata(yardrows, "run") if not plans or data.get("plan") in plans]
    flagged = sum(1 for data in selected
                  if access_findings(home, data, plain)
                  and (data.get("pass_end") is True or data.get("pass") is True))
    result["findings"] = findings
    if isinstance(result.get("passes_A"), int): result["passes_A"] = max(0, result["passes_A"] - flagged)
    result["state"] = "dropped"
    result["reason"] = "refused: check read"
    return result

def decision_new(rows, yardrows, home, climb):
    build_row = latest(rows, "build", climb) or {}
    screens, races = kdata(rows, "screen", climb), kdata(rows, "race", climb)
    result = None
    if screens:
        screen = screens[-1]
        if screen.get("dropped"):
            result = {"bytes_dropped": build_row.get("bytes_dropped", 0),
                      "newlines_dropped": build_row.get("newlines_dropped", 0)}
            result.update({"state": "dropped", "passes_A": screen.get("passes"),
                           "passes_B": screen.get("plain_passes"), "tokens_A": screen.get("tokens"),
                           "tokens_B": screen.get("plain_tokens"), "reason": screen.get("reason"),
                           "reserve": screen.get("settles"), "settled_usd": screen.get("settled_usd") or 0.0})
        elif races and any(key in screen for key in ("dropped", "tasks", "plans")):
            race = races[-1]
            result = {"bytes_dropped": build_row.get("bytes_dropped", 0),
                      "newlines_dropped": build_row.get("newlines_dropped", 0)}
            a_p, b_p = race.get("passes"), race.get("plain_passes")
            a_t, b_t = race.get("tokens"), race.get("plain_tokens")
            if race.get("stopped") or a_p is None or b_p is None or a_t is None or b_t is None:
                result.update({"state": "dropped", "passes_A": a_p, "passes_B": b_p,
                               "tokens_A": a_t, "tokens_B": b_t,
                               "reason": race.get("reason") or "missing count: race"})
            else:
                state, reason = keep_rule(a_p, b_p, a_t, b_t)
                result.update({"state": state, "passes_A": a_p, "passes_B": b_p,
                               "tokens_A": a_t, "tokens_B": b_t, "reason": reason})
            selected = candidate_run_entries(home, rows, climb)
            if selected is None:
                plans = set(race.get("plans") or [])
                selected = [r for r in kdata(yardrows, "run") if r.get("plan") in plans]
            result["reserve"] = block_reserve_n(rows, climb)
            result["settled_usd"] = round(sum(float(r.get("usd") or 0) for r in selected), 6)
    if result is None: result = pinned_decision(rows, yardrows, home, climb)
    return decision_scan(rows, yardrows, home, climb, result)

def write_new_decision(ledger, climb, result):
    data = row_decision(climb, result["state"], result["passes_A"], result["passes_B"], result["tokens_A"],
                        result["tokens_B"], result["bytes_dropped"], result["newlines_dropped"],
                        result["reason"], result.get("reserve"), result.get("settled_usd", 0.0))
    folder = candidate_folder(ledger.home, climb, ledger.rows)
    if result.get("findings"):
        ledger.add("refuse", row_refuse(climb, "check read"))
        out("refused: check read")
    wr(os.path.join(folder, "verdicts.md"), new_verdicts_text(ledger.home, ledger.rows, climb, result))
    ledger.add("keep" if result["state"] == "kept" else "drop", data)
    out("climb %d: %s" % (climb, result["state"]))
    out("passes: candidate %s plain %s; tokens_sent: candidate %s plain %s" % (
        result["passes_A"], result["passes_B"], result["tokens_A"], result["tokens_B"]))
    if result["reason"]: out("reason: " + result["reason"])
    if result.get("findings"):
        for item in result["findings"]:
            out("check read: " + item)
    out("running total: %.6f" % spent_usd(ledger.rows, yard_rows(ledger.home), ledger.home))
    return result

def run_task_pool(entries, workers, run_fn, stop_cb=None):
    results = {}
    if not entries or workers < 1: return results
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures, next_i, stopped = {}, 0, False
        while True:
            while not stopped and next_i < len(entries) and len(futures) < workers:
                entry = entries[next_i]; next_i += 1
                futures[pool.submit(run_fn, entry)] = entry
            if not futures: break
            done, _ = concurrent.futures.wait(futures, return_when=concurrent.futures.FIRST_COMPLETED)
            for future in done:
                entry = futures.pop(future)
                results[entry["k"]] = future.result()
            if stop_cb is not None and not stopped:
                stopped = bool(stop_cb(results))
    return results

def trial_workers(plan_data):
    value = plan_data.get("workers", 4)
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 32:
        raise Stop(2, "refused: plan.json workers is not a whole number from 1 to 32")
    return value

def run_entry_job(home, folder, entry, plan_data, config, build, split_sha):
    plan_file = plan_file_path(home, folder, entry["k"])
    plan_n, row, plan = run_task_plan(home, entry, plan_data, config, build, plan_file, os.path.join(build, "yard.py"))
    task_plan = task_plan_entry(home, entry["k"], entry["set"], entry["task"], plan_file, split_sha, plan_n, plan)
    return {"plan_n": plan_n, "row": row, "plan": plan, "task_plan": task_plan}

def run_new_trial(ledger, climb, start, plan_data, split, opts):
    home, plain = ledger.home, plain_of(start)
    folder = candidate_folder(home, climb, ledger.rows)
    build = os.path.join(folder, "build")
    config = trial_config(plain, start, plan_data)
    key = cache_key(plain, plan_data, split, config)
    split_sha = sha(rd(data_file("split.json", plain)))
    workers = trial_workers(plan_data)
    failed = check_test_build(ledger, climb, start)
    if failed is not None: return failed
    plain_map = fill_plain_cache(ledger, climb, start, plain, plan_data, split, config, key)
    plain_passes, plain_tokens, plain_missing = cache_totals(plain_map, split)
    order, screen, key, config = current_task_order(home, plain, start, plan_data, split)
    order_map = task_order_map(order)
    screen_entries = [dict(order_map[(item["set"], item["id"], bool(item["refresh"]))], screen_item=item)
                      for item in screen if (item["set"], item["id"], bool(item["refresh"])) in order_map]
    screen_reserve = reserve_runs(ledger, climb, plan_data, "screen", 4)
    run_one = lambda entry: run_entry_job(home, folder, entry, plan_data, config, build, split_sha)
    screen_results = run_task_pool(sorted(screen_entries, key=lambda item: item["k"]), workers, run_one)
    screen_tasks, screen_rows, screen_plans, task_plans, cut_reason = [], [], [], {}, None
    screen_split_results, screen_split_info = {}, {}
    for entry in screen_entries:
        item, result = entry["screen_item"], screen_results[entry["k"]]
        row, n = result["row"], result["plan_n"]
        task_plans[entry["k"]] = result["task_plan"]
        plain_pass, cut = plain_row_pass(plain_map.get((item["set"], item["id"], item["refresh"]))), row_cut(row)
        if cut and cut_reason is None: cut_reason = "cut: %s" % item["id"]
        cand_pass = None if cut else (row.get("pass_end") if isinstance(row.get("pass_end"), bool) else None)
        tokens = None if cut else (row.get("tokens_sent") if isinstance(row.get("tokens_sent"), int) else None)
        out = {"set": item["set"], "id": item["id"], "refresh": item["refresh"], "pass": cand_pass,
               "plain_pass": plain_pass, "tokens": tokens}
        if cut: out.update({"class": "cut", "cut": True})
        screen_rows.append(dict(out, flip=flip_word(cand_pass, plain_pass), plan=n, row=row))
        screen_tasks.append(out)
        screen_plans.append(n)
        if not item["refresh"]:
            screen_split_results[entry["k"]] = {"id": item["id"], "pass": cand_pass, "tokens": tokens, "cut": cut}
            screen_split_info[(item["set"], item["id"])] = out
    flips = [flip_word(x["pass"], x["plain_pass"]) + ("" if x["refresh"] else " " + x["id"]) for x in screen_tasks]
    split_screen = [x for x in screen_tasks if not x["refresh"]]
    s, p_s = len(split_screen), sum(1 for x in split_screen if x["pass"] is True)
    t_s = sum(x["tokens"] for x in split_screen if isinstance(x["tokens"], int))
    missing_screen = any(x["pass"] is None or x["tokens"] is None for x in screen_tasks)
    reason = cut_reason or ("missing count: " + plain_missing if plain_missing else (
        "missing count: screen row" if missing_screen else (
            screen_reason(p_s, t_s, plain_passes, plain_tokens, s) if plain_passes is not None else None)))
    dropped, screen_usd = reason is not None, round(sum(float((x.get("row") or {}).get("usd") or 0)
                                                        for x in screen_rows), 6)
    ledger.add("screen", row_screen(climb, screen_tasks, flips, p_s, t_s, plain_passes, plain_tokens,
                                    dropped, reason, screen_plans, screen_reserve["n"], screen_usd))
    wr(os.path.join(folder, "screen.json"), json.dumps(
        {"tasks": screen_rows, "flips": flips, "dropped": dropped, "reason": reason}, ensure_ascii=False,
        indent=1) + "\n")
    if dropped:
        settle_reserve(ledger, screen_reserve["n"], screen_usd)
        ledger.add("test", row_test(climb, [task_plans[k] for k in sorted(task_plans)]))
        write_new_decision(ledger, climb, decision_new(ledger.rows, yard_rows(home), home, climb))
        return 0
    settle_reserve(ledger, screen_reserve["n"], screen_usd)
    reserve_runs(ledger, climb, plan_data, "block", 32 - s)
    race_entries = [entry for entry in order if not entry["refresh"] and not entry["screen"]]
    race_entries.sort(key=lambda x: x["k"])
    stop_state = {"reason": None, "k": None}
    def prefix_state(results):
        combined = dict(screen_split_results)
        for k, result in results.items():
            row = result.get("row") or {}
            cut = row_cut(row)
            cand_pass = None if cut else (row.get("pass_end") if isinstance(row.get("pass_end"), bool) else None)
            tokens = None if cut else (row.get("tokens_sent") if isinstance(row.get("tokens_sent"), int) else None)
            entry = next((e for e in race_entries if e["k"] == k), {})
            combined[k] = {"id": entry.get("task"), "pass": cand_pass, "tokens": tokens, "cut": cut}
        p, t = 0, 0
        found = None
        for k in range(1, 33):
            info = combined.get(k)
            if info is None: break
            if info.get("cut"): found = "cut: %s" % info.get("id"); break
            if info.get("pass") is None or info.get("tokens") is None:
                found = "missing count: %s" % info.get("id"); break
            p += int(info["pass"] is True); t += int(info["tokens"])
            why = race_stop_reason(p, t, plain_passes, plain_tokens, 32 - k) if plain_passes is not None else None
            if why: found = why; break
        if found and stop_state["reason"] is None:
            stop_state["reason"], stop_state["k"] = found, k
        return found is not None
    race_results = run_task_pool(race_entries, workers, run_one, prefix_state)
    stopped, reason = stop_state["reason"] is not None, stop_state["reason"]
    race_lines = [{"set": x["set"], "id": x["id"], "screen": True, "pass": x["pass"], "tokens": x["tokens"],
                   "passes": p_s, "tokens_sum": t_s, "stop": False} for x in screen_tasks if not x["refresh"]]
    p_k, t_k, race_plans = p_s, t_s, []
    for entry in race_entries:
        if entry["k"] not in race_results: continue
        result = race_results[entry["k"]]
        row, n = result["row"], result["plan_n"]
        task_plans[entry["k"]] = result["task_plan"]
        race_plans.append(n)
        cut = row_cut(row)
        cand_pass = None if cut else (row.get("pass_end") if isinstance(row.get("pass_end"), bool) else None)
        tokens = None if cut else (row.get("tokens_sent") if isinstance(row.get("tokens_sent"), int) else None)
        if not cut and isinstance(cand_pass, bool) and isinstance(tokens, int):
            p_k += int(cand_pass); t_k += tokens
        item = {"set": entry["set"], "id": entry["task"], "screen": False, "pass": cand_pass, "tokens": tokens,
                "plan": n, "passes": p_k, "tokens_sum": t_k, "stop": bool(stopped and stop_state["k"] == entry["k"])}
        if cut: item.update({"class": "cut", "cut": True})
        if stopped and stop_state["k"] == entry["k"]: item["reason"] = reason
        race_lines.append(item)
    wr(os.path.join(folder, "race.jsonl"), "".join(dump(x) + "\n" for x in race_lines))
    ledger.add("race", row_race(climb, race_lines, p_k, t_k, plain_passes, plain_tokens,
                                stopped, reason, race_plans))
    ledger.add("test", row_test(climb, [task_plans[k] for k in sorted(task_plans)]))
    write_new_decision(ledger, climb, decision_new(ledger.rows, yard_rows(home), home, climb))
    return 0

def reserve_block(ledger, climb, start):
    plan_data = load_dict(data_file("plan.json", plain_of(start)), "plan.json is not readable")
    est_block = 64 * plan_data.get("estimate_run_usd", 0)
    current = spent_usd(ledger.rows, yard_rows(ledger.home), ledger.home)
    if current + est_block > plan_data.get("cap_usd", 0): raise Stop(4, "refused: cap")
    return ledger.add("reserve", row_reserve("block", est_block, climb=climb, spent_usd=current,
                                             cap_usd=plan_data.get("cap_usd")))

def test_row_for(climb, plan_path, plan, start, yard_plan):
    return row_test(climb, [{"k": 1, "home": task_home_rel(1), "plan_n": yard_plan, "plan_file": plan_path,
                             "split_sha": sha(rd(data_file("split.json", plain_of(start)))),
                             "cells": [cell_base_name(cell) for cell in plan.get("cells") or []],
                             "compare": plan.get("compare") or []}])

def folder_hash(path):
    if not isinstance(path, str): return None
    try:
        if not os.path.isdir(path): return None
        return tree_hash(path, path, BUILD_SKIP)
    except (ValueError, OSError, TypeError): return None

def build_hash_ok(folder, row):
    digest = folder_hash(folder)
    return digest is not None and digest == row.get("build_sha")

def check_test_build(ledger, climb, start):
    plain = plain_of(start)
    folder = candidate_folder(ledger.home, climb, ledger.rows)
    build_folder = os.path.join(folder, "build")
    problem = frozen_problem(plain, build_folder if os.path.isdir(build_folder) else None)[2]
    if problem: return build_fail(ledger, climb, problem)
    build_row = latest(ledger.rows, "build", climb)
    if build_row is not None and not build_hash_ok(build_folder, build_row):
        raise Stop(1, "evidence changed: climb %d" % climb)
    return None

def cmd_test(ledger, pos, opts):
    climb, home = pos[0], ledger.home
    start = start_of(ledger.rows, climb)
    plain = plain_of(start)
    plan_data = load_dict(data_file("plan.json", plain), "plan.json is not readable")
    split = load_dict(data_file("split.json", plain), "split.json is not readable")
    trial_workers(plan_data)
    if opts.get("--run"): return run_new_trial(ledger, climb, start, plan_data, split, opts)
    mapping = {}
    specs = opts.get("--yard-plan") or []
    if isinstance(specs, str): specs = [specs]
    for spec in specs:
        if not isinstance(spec, str) or ":" not in spec: refuse("--yard-plan takes K:N")
        left, right = spec.split(":", 1)
        need(all_digits(left) and all_digits(right) and 1 <= int(left) <= 36 and int(right) >= 1,
             "--yard-plan K:N is not two whole numbers with K 1 to 36")
        mapping[int(left)] = int(right)
    need(not kdata(ledger.rows, "test", climb), "climb %d already tested" % climb)
    failed = check_test_build(ledger, climb, start)
    if failed is not None: return failed
    order, screen, key, config = current_task_order(home, plain, start, plan_data, split)
    folder = candidate_folder(home, climb, ledger.rows)
    build = os.path.join(folder, "build")
    split_sha = sha(rd(data_file("split.json", plain)))
    reserve_block(ledger, climb, start)
    plans = []
    for entry in sorted(order, key=lambda x: x["k"]):
        plan_file = plan_file_path(home, folder, entry["k"])
        plan = make_single_plan(home, plan_data, config, build, entry["task"], entry["set"])
        wr(plan_file, dump(plan) + "\n")
        plans.append(task_plan_entry(home, entry["k"], entry["set"], entry["task"], plan_file,
                                     split_sha, mapping.get(entry["k"]), plan))
    ledger.add("test", row_test(climb, plans))
    result = decision_new(ledger.rows, yard_rows(home), home, climb)
    if result is not None: write_new_decision(ledger, climb, result)
    return 0

def block_reserve_n(rows, climb):
    reserve = None
    for row in rows:
        data = row.get("data") or {}
        if row.get("kind") == "reserve" and data.get("climb") == climb and data.get("what") == "block":
            reserve = row.get("n")
    return reserve

def cmd_decide(ledger, pos, opts):
    climb, home = pos[0], ledger.home
    result = decision_new(ledger.rows, yard_rows(home), home, climb)
    need(result is not None, "climb %d has no test row" % climb)
    decided = any(row.get("kind") in ("keep", "drop") and (row.get("data") or {}).get("climb") == climb
                  for row in ledger.rows)
    need(not decided, "climb %d already decided" % climb)
    write_new_decision(ledger, climb, result)
    return 0

def parse_reader_text(text):
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    if first.startswith("rule-clean"): return "rule-clean", None
    if first.startswith("breach:"): return "breach", first.split(":", 1)[1].strip()
    return None, None

def reader_file_finding(home, climb, who):
    raw = rd(os.path.join(home, "candidates", str(climb), "reader-%s.md" % who))
    return (None, None) if raw is None else parse_reader_text(raw.decode("utf-8", "replace"))

def cmd_reader(ledger, pos, opts):
    climb = pos[0]
    start_of(ledger.rows, climb)
    who, path = opts.get("--who"), opts.get("--file")
    raw = rd(path)
    need(raw is not None, "reader file is not readable")
    text = raw.decode("utf-8", "replace")
    finding, rule = parse_reader_text(text)
    need(finding is not None, "reader file first line is neither rule-clean nor breach")
    folder = os.path.join(ledger.home, "candidates", str(climb))
    os.makedirs(folder, exist_ok=True)
    if not text.endswith("\n"): text += "\n"
    text += "This is a rule and cap check, never a judgment of gain.\n"
    wr(os.path.join(folder, "reader-%s.md" % who), text)
    ledger.add("reader", row_reader(climb, who, finding, rule))
    out("reader %s: %s %s" % (who, finding, rule) if rule else "reader %s: %s" % (who, finding))
    return 0

def readers_of(rows, climb):
    result = {}
    for row in rows:
        data = row.get("data") or {}
        if row.get("kind") == "reader" and data.get("climb") == climb: result[data.get("who")] = data
    return result

def latest_refuse(rows, climb):
    found = None
    for row in rows:
        if row.get("kind") == "refuse" and (row.get("data") or {}).get("climb") == climb: found = row.get("data") or {}
    return found

def latest_decision(rows, climb):
    found = None
    for row in rows:
        data = row.get("data") or {}
        if data.get("climb") == climb and row.get("kind") in ("keep", "drop"): found = (row.get("kind"), data)
    return found if found is not None else (None, None)

def fold_rows(rows):
    climbs = []
    for row in rows:
        kind = row.get("kind")
        if kind not in ("start", "keep", "drop", "adopt", "propose", "refuse", "reader"): continue
        data = row.get("data") or {}
        climb = data.get("climb")
        item = next((entry for entry in climbs if entry["climb"] == climb), None)
        if item is None:
            item = {"climb": climb, "adopt": False, "decision": None, "decision_data": None,
                    "lost": False, "refused": False, "refuse": None, "readers": {}}
            climbs.append(item)
        if kind == "adopt": item["adopt"] = True
        elif kind in ("keep", "drop"): item["decision"], item["decision_data"] = kind, data
        elif kind == "propose": item["lost"] = data.get("outcome") == "lost"
        elif kind == "refuse": item["refused"], item["refuse"] = True, data
        elif kind == "reader": item["readers"][data.get("who")] = data
    return climbs

def state_from(item, home):
    if item["adopt"]: return "adopted"
    if item["decision"] == "keep":
        findings = item["readers"]
        for who in ("deepseek", "claude"):
            if findings.get(who, {}).get("finding") != "rule-clean": return "kept"
            if reader_file_finding(home, item["climb"], who)[0] != "rule-clean": return "kept"
        return "proposed"
    if item["decision"] == "drop": return "dropped"
    if item["lost"]: return "lost"
    if item["refused"]: return "refused"
    return "not run"

def fold_entry(fold, climb):
    return next((item for item in fold if item["climb"] == climb), None)

def state_in(fold, home, climb):
    item = fold_entry(fold, climb)
    return "not run" if item is None else state_from(item, home)

def state_of(rows, home, climb): return state_in(fold_rows(rows), home, climb)

def cmd_adopt(ledger, pos, opts):
    climb, target = pos[0], opts.get("--build")
    if not target or not os.path.isdir(target): raise Stop(2, "refused: adopt --build DIR names no folder")
    if state_of(ledger.rows, ledger.home, climb) != "proposed":
        raise Stop(2, "refused: climb %d is not proposed" % climb)
    build_row = latest(ledger.rows, "build", climb)
    folder = os.path.join(candidate_folder(ledger.home, climb, ledger.rows), "build")
    if build_row is None or not os.path.isdir(folder):
        raise Stop(2, "refused: climb %d has no candidate build" % climb)
    try: target_sha, folder_sha = tree_hash(target, target, BUILD_SKIP), tree_hash(folder, folder, BUILD_SKIP)
    except (ValueError, OSError): raise Stop(2, "refused: adopt --build DIR is not a plain folder")
    if target_sha != folder_sha or target_sha != build_row.get("build_sha"):
        raise Stop(2, "refused: adopt --build DIR does not hash to the candidate's build")
    ledger.add("adopt", row_adopt(climb, os.path.abspath(target), target_sha))
    out("adopt: climb %d build %s" % (climb, os.path.abspath(target)))
    return 0

FIRST_EXPECT = (
    "expectation: On 32 tasks at one rep, 16 from each set, the climb sample is a glimpse, not proof (M2); "
    "ε and ν for the end run are P12 14.10 and 14.14's [INFERENCE, not measured], not a bar on this one-rep "
    "sample. A removal is expected to lower total tokens sent by its bytes and keep passes level unless it "
    "hurts, so 8.1's rule is expected to keep most prefix entries and the tool provisionally and revert one "
    "that hurts; if it keeps none, each entry's words, bytes and sample counts are still the ablation's answer "
    "to GAPS 8, and the table of 12.7 is the result either way."
)

def cmd_first_job(ledger, pos, opts):
    out(FIRST_EXPECT)
    used = {d.get("climb") for d in kdata(ledger.rows, "start")}
    numbers, candidate = [], 1
    while len(numbers) < 7:
        if candidate not in used: numbers.append(candidate)
        candidate += 1
    plain = os.path.abspath(opts.get("--build") or HERE)
    plan_data = load_dict(data_file("plan.json", plain), "plan.json is not readable")
    split = load_dict(data_file("split.json", plain), "split.json is not readable")
    model = opts.get("--model") or "deepseek-flash"
    for climb, region in zip(numbers, surface_regions(plain)):
        if len({d.get("climb") for d in kdata(ledger.rows, "start")}) >= option_max_climbs(plan_data):
            raise Stop(4, "refused: cap")
        start = start_row(ledger, climb, plain, model, opts.get("--model-url", ""), opts.get("--key-file", ""),
                          "first-job", plan_data)
        if start is None: return 0
        edit = {"region": region["id"], "kind": "cost", "text": "", "why": "first job deletion"}
        response = {"choices": [{"message": {"role": "assistant", "content": dump(edit)}}]}
        folder = os.path.join(ledger.home, "candidates", str(climb))
        os.makedirs(folder, exist_ok=True)
        wr(os.path.join(folder, "call.json"), dump({"request": "", "answer": dump(response)}))
        if do_build(ledger, climb, start, plain) != 0: continue
        if opts.get("--plan-only"):
            config = trial_config(plain, start, plan_data)
            folder = os.path.join(ledger.home, "candidates", str(climb))
            build = os.path.join(folder, "build")
            for entry in trial_task_order(split, []):
                plan_file = plan_file_path(ledger.home, folder, entry["k"])
                wr(plan_file, dump(make_single_plan(ledger.home, plan_data, config, build,
                                                    entry["task"], entry["set"])) + "\n")
            continue
        run_new_trial(ledger, climb, start, plan_data, split, opts)
    return 0

def plain_mode(plain):
    try:
        plan_data, split = loadj(data_file("plan.json", plain), {}), loadj(data_file("split.json", plain), {})
    except (OSError, ValueError, TypeError):
        return {}, {}
    if not isinstance(plan_data, dict): plan_data = {}
    if not isinstance(split, dict): split = {}
    return plan_data, split

def trial_report_info(home, rows, yardrows, climb):
    screens = kdata(rows, "screen", climb)
    if not screens: return None
    result = decision_new(rows, yardrows, home, climb)
    if result is None: return None
    test = latest(rows, "test", climb)
    if isinstance(test, dict) and isinstance(test.get("task_plans"), list):
        runs = [row for _, row in candidate_task_rows(home, test.get("task_plans"))]
    else:
        plans = set(candidate_plans(rows, climb))
        runs = [r for r in kdata(yardrows, "run") if r.get("plan") in plans]
    seconds = sum(float(r.get("seconds") or 0) for r in runs)
    calls = sum(int(r.get("calls") or 0) for r in runs)
    return {"result": result, "screen": screens[-1], "race": (kdata(rows, "race", climb) or [None])[-1],
            "passes": result.get("passes_A"), "tokens": result.get("tokens_A"),
            "plain_passes": result.get("passes_B"), "plain_tokens": result.get("tokens_B"),
            "seconds": seconds, "calls": calls}

def first_job_table(home, rows, yardrows, fold=None):
    fold = fold_rows(rows) if fold is None else fold
    starts = [d for d in kdata(rows, "start") if d.get("group") == "first-job"]
    mapping = {}
    for start in starts:
        edit = call_edit(home, start.get("climb"))
        if edit and edit["region"] not in mapping: mapping[edit["region"]] = start.get("climb")
    regions = surface_regions(plain_of(starts[0]) if starts else HERE)
    for index, region in enumerate(regions):
        if region["id"] not in mapping and index < len(starts): mapping[region["id"]] = starts[index].get("climb")
    first_region = regions[0]["id"] if regions else None
    base_start = next((s for s in starts if s.get("climb") == mapping.get(first_region)), starts[0] if starts else {})
    base_prefix, base_tool = baseline_bytes(plain_of(base_start) if starts else HERE)
    lines, total = [], {"bytes": 0, "pa": 0, "ta": 0, "pb": 0, "tb": 0, "seconds": 0.0, "calls": 0, "worth": 0}
    kept_prefix = kept_tool = 0
    for region in regions:
        climb = mapping.get(region["id"])
        try: value = ast.literal_eval("(" + region.get("anchor", "") + ")")
        except (ValueError, SyntaxError): value = ""
        words = (value if isinstance(value, str) else "").encode("utf-8")[:40].decode("utf-8", "replace")
        build_row = latest(rows, "build", climb) if climb is not None else None
        summary = trial_report_info(home, rows, yardrows, climb) if climb is not None else None
        a = {"passes": 0, "tokens": 0, "seconds": 0.0, "calls": 0}
        b = {"passes": 0, "tokens": 0}
        if summary is not None:
            a = {"passes": summary["passes"], "tokens": summary["tokens"], "seconds": summary["seconds"],
                 "calls": summary["calls"]}
            b = {"passes": summary["plain_passes"], "tokens": summary["plain_tokens"]}
        entry = fold_entry(fold, climb) if climb is not None else None
        kept = entry is not None and entry["decision"] == "keep"
        status = "kept" if kept else "reverted"
        if summary is not None and summary["screen"].get("dropped"): status = "screen dropped"
        worth = build_row.get("bytes_dropped") if build_row is not None else None
        newlines = build_row.get("newlines_dropped") if build_row is not None else None
        if worth is None: worth, newlines = region["bytes"], 1 if region["kind"] == "line" else 0
        if kept and region["kind"] == "line": kept_prefix += worth + newlines
        elif kept and region["kind"] == "tool": kept_tool += worth
        lines.append("region %s: words=%s bytes=%s candidate passes=%s tokens_sent=%s plain passes=%s "
                     "tokens_sent=%s seconds=%s calls=%s worth=%s %s" % (
                         region["id"], words, region["bytes"], count_text(a["passes"]), count_text(a["tokens"]),
                         count_text(b["passes"]), count_text(b["tokens"]), time_text(a["seconds"]),
                         count_text(a["calls"]), worth, status))
        for key, value in (("bytes", region["bytes"]), ("pa", a["passes"]), ("ta", a["tokens"]),
                           ("pb", b["passes"]), ("tb", b["tokens"]), ("seconds", a["seconds"]),
                           ("calls", a["calls"]), ("worth", worth)):
            if value is None: total[key] = None
            elif total[key] is not None: total[key] += value
    lines.append("total: bytes=%s candidate passes=%s tokens_sent=%s plain passes=%s tokens_sent=%s "
                 "seconds=%s calls=%s worth=%s" % (
                     total["bytes"], count_text(total["pa"]), count_text(total["ta"]),
                     count_text(total["pb"]), count_text(total["tb"]),
                     time_text(total["seconds"]), count_text(total["calls"]), total["worth"]))
    lines.append("resulting: prefix %s bytes, tool %s bytes" % (
        (base_prefix or 0) - kept_prefix, (base_tool or 0) - kept_tool))
    return lines

def prompt_print_lines(home, rows):
    propose_rows = [row.get("data") or {} for row in rows if row.get("kind") == "propose"]
    if not propose_rows: return []
    data = propose_rows[-1]
    climb = data.get("climb")
    count = sum(1 for item in propose_rows if item.get("climb") == climb)
    base = os.path.join(home, "candidates", str(climb))
    retry_path = os.path.join(base, "retry", "call.json")
    path = retry_path if count > 1 and os.path.isfile(retry_path) else os.path.join(base, "call.json")
    lines = []
    if data.get("prompt_version") is not None: lines.append("prompt version: %s" % data.get("prompt_version"))
    if data.get("history_sha") is not None: lines.append("history sha256: %s" % data.get("history_sha"))
    raw = rd(path)
    if raw is None: return lines
    try:
        obj = json.loads(raw.decode("utf-8"))
        request = json.loads(obj.get("request"))
        messages = request.get("messages") if isinstance(request, dict) else []
        msgs = [item for item in messages or [] if isinstance(item, dict)]
        system = next((item.get("content") for item in msgs if item.get("role") == "system"), "")
        user = next((item.get("content") for item in msgs if item.get("role") == "user"), "")
    except (ValueError, UnicodeDecodeError, TypeError, AttributeError): return lines
    if not isinstance(system, str) or not isinstance(user, str): return lines
    history = user.rsplit(HISTORY_HEADER, 1)[1] if HISTORY_HEADER in user else ""
    lines += ["prompt bytes: %d" % (len(system.encode("utf-8")) + len(user.encode("utf-8"))),
              "history bytes: %d" % len(history.encode("utf-8")), "history:"]
    lines += history.splitlines() or ["(none)"]
    lines.append("prompt:")
    lines += (system + "\n" + user).splitlines()
    return lines

def _report_info(home, rows, yardrows, climb, start, state):
    plain = plain_of(start)
    plan_data = plain_mode(plain)[0]
    cand = candidate_folder(home, climb, rows)
    edit = call_edit_in(cand) or {}
    build_row, propose_row = latest(rows, "build", climb), latest(rows, "propose", climb)
    raw = rd(os.path.join(cand, "diff"), b"")
    diff_sha = (build_row or {}).get("diff_sha")
    if diff_sha is None and raw: diff_sha = sha(raw)
    info = ["date: %s" % start.get("date"), "trial_model: %s" % (plan_data.get("trial_model") or "qwen3.5-4b"),
            "model: %s" % start.get("model"), "kind: %s" % edit.get("kind", "none"),
            "region: %s" % edit.get("region", "none")]
    if diff_sha:
        info += ["diff sha256: %s" % diff_sha,
                 "diff: %s" % raw[:200].decode("utf-8", "replace").replace("\n", "\\n")]
    refused = latest_refuse(rows, climb)
    if refused is not None: info.append("refusal: %s" % refused.get("reason"))
    summary = trial_report_info(home, rows, yardrows, climb)
    if summary is not None:
        info.append("passes: candidate %s plain %s; tokens_sent: candidate %s plain %s" % (
            count_text(summary["passes"]), count_text(summary["plain_passes"]),
            count_text(summary["tokens"]), count_text(summary["plain_tokens"])))
        if summary["screen"].get("dropped"):
            info.append("screen dropped: %s; runs: 4" % summary["screen"].get("reason"))
        elif summary["result"].get("reason"): info.append("reason: %s" % summary["result"].get("reason"))
    proposes = kdata(rows, "propose", climb)
    sent_vals, usd_vals = [p.get("sent") for p in proposes], [p.get("usd") for p in proposes]
    sent = sum(sent_vals) if proposes and all(isinstance(x, int) for x in sent_vals) else None
    usd = round(sum(float(x) for x in usd_vals if num(x)), 6) if proposes and any(num(x) for x in usd_vals) else None
    info += ["calls: %d" % len(proposes), "sent: %s" % (str(sent) if isinstance(sent, int) else "not counted"),
             "usd: %s" % ("%.6f" % usd if num(usd) else "not counted")]
    if propose_row is not None:
        for key, label in (("prompt_version", "prompt_version"), ("history_sha", "history_sha256")):
            if propose_row.get(key) is not None: info.append("%s: %s" % (label, propose_row.get(key)))
    checks_path = os.path.join(cand, "checks.json")
    if build_row is not None and edit.get("text") == "":
        info += ["bytes_dropped: %s" % build_row.get("bytes_dropped", 0),
                 "newlines_dropped: %s" % build_row.get("newlines_dropped", 0)]
    if build_row is not None or os.path.isfile(checks_path):
        checks = loadj(checks_path, {})
        info += ["py_compile: %s" % ("ok" if checks.get("py_compile") else "fail"),
                 "tests: %s" % ("ok" if checks.get("tests") else "fail")]
    if state == "kept":
        findings = readers_of(rows, climb)
        for who in ("deepseek", "claude"):
            finding = findings.get(who, {})
            if finding.get("finding") == "breach":
                info.append("kept, not proposed: %s breach: %s" % (who, finding.get("rule") or "rule"))
            else:
                file_finding, file_rule = reader_file_finding(home, climb, who)
                if file_finding == "breach":
                    info.append("kept, not proposed: %s breach: %s" % (who, file_rule or "rule"))
    return ["climb %d: %s" % (climb, state), "  " + "  ".join(info)]

def report_lines(home, rows, yardrows):
    starts, fold, lines = kdata(rows, "start"), fold_rows(rows), []
    for start in starts:
        climb = start.get("climb")
        lines += _report_info(home, rows, yardrows, climb, start, state_in(fold, home, climb))
    proposed = [s.get("climb") for s in starts if state_in(fold, home, s.get("climb")) == "proposed"]
    lines.append("proposed: " + (", ".join(str(n) for n in proposed) if proposed else "none"))
    kept = []
    for start in starts:
        climb, build_row = start.get("climb"), latest(rows, "build", start.get("climb"))
        if state_in(fold, home, climb) in ("kept", "proposed", "adopted") and build_row is not None:
            bp, bt = baseline_bytes(plain_of(start))
            kept.append(f"kept climb {climb}: prefix {build_row.get('prefix_bytes')} bytes, "
                        f"tool {build_row.get('tool_bytes')} bytes; plain prefix {bp} bytes, tool {bt} bytes")
    lines.extend(kept or ["kept candidate bytes: none"])
    spend, adopted = spent_usd(rows, yardrows, home), kdata(rows, "adopt")
    lines.append(f"spend: {spend:.6f}")
    lines.append(f"cost per adopted change: {spend / len(adopted):.6f}" if adopted else "cost per adopted change: n/a")
    lines.extend(first_job_table(home, rows, yardrows, fold))
    proposer, lost = [], []
    for start in starts:
        if start.get("group") == "proposer":
            climb, row = start.get("climb"), latest(rows, "propose", start.get("climb"))
            (lost if row is not None and row.get("outcome") == "lost" else proposer).append(climb)
    lines.append("first ten:")
    lines += [f"  {i + 1}. climb {proposer[i]}: {state_in(fold, home, proposer[i])}" if i < len(proposer)
              else f"  {i + 1}. not run" for i in range(10)]
    lines += [f"lost: climb {climb}" for climb in lost]
    lines.append("readers:")
    reader_lines = []
    for start in starts:
        climb, findings = start.get("climb"), readers_of(rows, start.get("climb"))
        for who in ("deepseek", "claude"):
            if who in findings:
                data = findings[who]
                reader_lines.append(f"  climb {climb} {who}: {data.get('finding')}" +
                                    (" " + data["rule"] if data.get("rule") else ""))
    lines.extend(reader_lines or ["  none"])
    entries = loadj(os.path.join(home, "harnessmm.json"), [])
    our_model = starts[0].get("model") if starts else "deepseek-flash"
    for item in entries if isinstance(entries, list) else []:
        if isinstance(item, dict) and item.get("set") in ("he164", "mbpp427"):
            other = item.get("model")
            lines.append(f"harnessmm: set {item.get('set')} model {our_model} vs {other} pass {item.get('pass')}" +
                         (" models differ" if other != our_model else ""))
    lines += ["climb sha256 " + ledger_head(os.path.join(home, "ledger.jsonl")),
              "yard sha256 " + ordered_yard_sha(home)]
    plain = plain_of(starts[0]) if starts else HERE
    lines.extend(diagnostics_lines(home, plain, yardrows))
    lines.extend(prompt_print_lines(home, rows))
    return lines

def cmd_report(ledger, pos, opts):
    home = HOME
    rows, yardrows = json_rows(os.path.join(home, "ledger.jsonl")), yard_rows(home)
    lines = first_job_table(home, rows, yardrows) if opts.get("--first-job") else report_lines(home, rows, yardrows)
    OUT.extend(lines)
    return 0

def cmd_verify(ledger, pos, opts):
    home = HOME
    lines = lines_of(rd(os.path.join(home, "ledger.jsonl"), b""))
    code, message = verify_lines(lines, CHECK_EXPECT, "--last" in opts)
    out(message)
    if code: return code
    bad, rows = 0, check_rows(lines)[0]
    build_rows = kdata(rows, "build")
    for data in build_rows:
        base = os.path.join(home, "candidates", str(data.get("climb")))
        if not build_hash_ok(os.path.join(base, "build"), data) \
                and not build_hash_ok(os.path.join(base, "retry", "build"), data):
            out("evidence changed: climb %s" % data.get("climb"))
            bad = 1
    for data in kdata(rows, "adopt"):
        climb = data.get("climb")
        matching = [row for row in build_rows if row.get("climb") == climb]
        build_ok = bool(matching) and matching[-1].get("build_sha") == data.get("build_sha")
        digest = folder_hash(data.get("build"))
        if digest is None or digest != data.get("build_sha") or not build_ok:
            out("evidence changed: climb %s" % climb)
            bad = 1
    return bad

def one_file_ok(build, plain):
    try:
        cand = {r.replace(os.sep, "/"): sha(rd(os.path.join(build, r))) for r in walk(build)}
        base = {r.replace(os.sep, "/"): sha(rd(os.path.join(plain, r))) for r in walk(plain)}
    except (OSError, ValueError): return False
    return all(cand.get(rel) == base.get(rel) for rel in set(cand) | set(base) if rel != "arm.py")

def build_hashes(folder, model, prices, plan):
    files = {"mate_sha": "mate.py", "arm_sha": "arm.py", "yard_sha": "yard.py",
             "jobcheck_sha": "jobcheck/__init__.py", "redact_sha": "redact.py", "switches_sha": "switches.json"}
    if isinstance(model, str): files["model_file_sha"] = "models/%s.json" % model
    result = {}
    for key, rel in files.items():
        raw = rd(os.path.join(folder, rel))
        if raw is None: return None
        result[key] = sha(raw)
    prices_raw = rd(prices) if isinstance(prices, str) and os.path.isfile(prices) else None
    result["prices_sha"] = sha(prices_raw) if prices_raw is not None else None
    engine = plan.get("engine") if isinstance(plan, dict) else None
    engine_raw = rd(engine) if isinstance(engine, str) and os.path.isfile(engine) else None
    result["engine_sha"] = sha(engine_raw) if engine_raw is not None else None
    try:
        lines, tools = arm_parts(rd(os.path.join(folder, "arm.py")).decode("utf-8"))
        prefix, dumped = "\n".join(lines[:2] + lines[3:]), dump(tools)
        result.update(prefix_sha=sha(prefix), tool_sha=sha(dumped),
                      prefix_bytes=len(prefix.encode("utf-8")), tool_bytes=len(dumped.encode("utf-8")))
    except (AttributeError, KeyError, OSError, SyntaxError, UnicodeDecodeError, ValueError):
        pass
    return result

def add_diff(diffs, climb):
    if climb not in diffs: diffs.append(climb)

def yard_head_matches(home, recorded):
    return ordered_yard_head(home) == recorded

def ordered_head_for_plans(home, plan_map, order=None):
    lines = []
    if order is not None:
        for item in order:
            set_name = item.get("set")
            found = None
            for j in range(1, 37):
                raw = rd(os.path.join(task_home(home, j), "ledger.jsonl"), b"")
                for line in lines_of(raw):
                    try: row = json.loads(line.decode("utf-8"))
                    except (ValueError, UnicodeDecodeError): continue
                    if not isinstance(row, dict) or row.get("kind") != "declare": continue
                    data = row.get("data") or {}
                    if isinstance(data, dict) and data.get("name") == set_name:
                        found = line + b"\n"
                        break
                if found is not None: break
            if found is not None: lines.append(found)
        return "0:none" if not lines else "%d:%s" % (len(lines), sha(b"".join(lines))[:12])
    for k in range(1, 37):
        raw = rd(os.path.join(task_home(home, k), "ledger.jsonl"), b"")
        wanted = plan_map.get(k, set())
        for line in lines_of(raw):
            try: row = json.loads(line.decode("utf-8"))
            except (ValueError, UnicodeDecodeError): continue
            if not isinstance(row, dict): continue
            data = row.get("data") or {}
            if row.get("kind") == "declare" or (row.get("kind") == "plan" and row.get("n") in wanted) \
                    or (isinstance(data, dict) and data.get("plan") in wanted):
                lines.append(line + b"\n")
    return "0:none" if not lines else "%d:%s" % (len(lines), sha(b"".join(lines))[:12])

def canonical_decl_head(home, plain):
    try: split = load_dict(data_file("split.json", plain), "split.json is not readable")
    except Stop: return None
    return ordered_head_for_plans(home, {}, order=trial_task_order(split, []))

def replay_start_heads(home, rows):
    plain_plans = {}
    for k in range(1, 37):
        wanted = set()
        for row in json_rows(os.path.join(task_home(home, k), "ledger.jsonl")):
            data = row.get("data") or {}
            if row.get("kind") == "plan" and isinstance(data, dict):
                path = data.get("file")
                if isinstance(path, str) and "plain-plans/" in path:
                    wanted.add(row.get("n"))
        plain_plans[k] = wanted
    plan_map = {k: set() for k in range(1, 37)}
    heads = {}
    for row in rows:
        kind, data = row.get("kind"), row.get("data") or {}
        if kind == "start":
            current = ordered_head_for_plans(home, plan_map)
            allowed = [current]
            if not any(plan_map.values()):
                start = data if isinstance(data, dict) else {}
                canonical = canonical_decl_head(home, plain_of(start))
                if canonical is not None and canonical not in allowed: allowed.append(canonical)
            heads[row.get("n")] = allowed[0] if len(allowed) == 1 else allowed
        elif kind == "reserve" and data.get("what") == "cache":
            for k in range(1, 37): plan_map[k] |= plain_plans[k]
        elif kind == "test" and isinstance(data.get("task_plans"), list):
            for entry in data.get("task_plans") or []:
                if not isinstance(entry, dict) or not isinstance(entry.get("plan_n"), int): continue
                k = entry.get("k")
                rel = entry.get("home") if isinstance(entry.get("home"), str) else None
                if rel and not isinstance(k, int):
                    match = re.search(r"/(\d+)/?$", rel)
                    if match: k = int(match.group(1))
                if isinstance(k, int) and 1 <= k <= 36: plan_map[k].add(entry["plan_n"])
    return heads

def replay_start_bad(home, start, plain, expected_head=None):
    try:
        model_sha = sha(rd(os.path.join(plain, "models", str(start.get("model")) + ".json")))
        split_sha = sha(rd(data_file("split.json", plain)))
        build_sha = tree_hash(plain, plain, BUILD_SKIP)
    except (OSError, ValueError, TypeError): return True
    plan_data = loadj(data_file("plan.json", plain), None)
    if start.get("group") not in (None, "first-job", "proposer") or not isinstance(plan_data, dict): return True
    allowed = expected_head if isinstance(expected_head, (list, tuple)) else (
        [expected_head] if expected_head is not None else None)
    if allowed is not None:
        if start.get("yard_head") not in allowed: return True
    elif not yard_head_matches(home, start.get("yard_head")): return True
    expected = row_start(start.get("climb"), start.get("date"), start.get("model"), model_sha, split_sha,
                         start.get("yard_head"), build_sha, plan_data.get("cap_usd"), start.get("key_file"),
                         start.get("group"), start.get("model_url", NO_DEFAULT),
                         start.get("plain_build", NO_DEFAULT))
    return expected != start

def checks_fields_ok(checks, result):
    return all(checks.get(key) == result[key] for key in ("prefix_bytes", "tool_bytes"))

def checks_frozen_ok(plain, croot, frozen, folder, result, checks):
    if frozen is not None:
        try: before, after = frozen_pair(frozen, plain, os.path.join(folder, "build"), croot)
        except (ValueError, OSError): return False
        if checks.get("frozen_before") != before or checks.get("frozen_after") != after: return False
    return checks.get("baseline_regenerated_sha") == sha(baseline_copy(plain))

def replay_build_matches(home, plain, croot, frozen, folder, build_row, result):
    build_folder = os.path.join(folder, "build")
    raw_diff, raw_arm = rd(os.path.join(folder, "diff")), rd(os.path.join(build_folder, "arm.py"))
    checks = loadj(os.path.join(folder, "checks.json"), None)
    if raw_diff is None or sha(raw_diff) != result["diff_sha"]: return False
    if raw_arm is None or raw_arm.decode("utf-8", "replace") != result["source"]: return False
    if frozen is None or frozen_fail(frozen, build_folder, croot, plain) is not None: return False
    if not one_file_ok(build_folder, plain): return False
    if not isinstance(checks, dict) or checks.get("py_compile") is not True or checks.get("tests") is not True:
        return False
    if not checks_fields_ok(checks, result): return False
    test_copy_sha = build_row.get("test_copy_sha")
    if test_copy_sha is None or checks.get("test_copy_sha") != test_copy_sha: return False
    generated = regenerate_test(plain, result["source"])
    raw_test = rd(os.path.join(folder, "test_p6_arm.py"))
    if not generated or sha(generated) != test_copy_sha: return False
    if raw_test is None or sha(raw_test) != test_copy_sha: return False
    expected = row_build(build_row.get("climb"), folder_hash(build_folder),
                         sha(result["source"].encode("utf-8")), result["diff_sha"], test_copy_sha,
                         result["prefix_bytes"], result["tool_bytes"], result["bytes_dropped"],
                         result["newlines_dropped"])
    return expected == build_row and checks_frozen_ok(plain, croot, frozen, folder, result, checks)

def replay_refusal_checks(plain, croot, frozen, folder, reason, result):
    checks = loadj(os.path.join(folder, "checks.json"), None)
    if not isinstance(checks, dict): return False
    if reason == "py_compile failed":
        if checks.get("py_compile") is not False or checks.get("tests") is not False \
                or checks.get("test_copy_sha") is not None: return False
    elif reason == "tests failed":
        if checks.get("tests") is not False or checks.get("py_compile") is not True: return False
    if not checks_fields_ok(checks, result) or not checks_frozen_ok(plain, croot, frozen, folder, result, checks):
        return False
    if reason != "py_compile failed":
        if checks.get("test_copy_sha") != sha(regenerate_test(plain, result["source"])): return False
        raw_test = rd(os.path.join(folder, "test_p6_arm.py"))
        if raw_test is None or checks.get("test_copy_sha") != sha(raw_test): return False
    return True

def propose_row_bad(rows, home, climb):
    proposes = kdata(rows, "propose", climb)
    if not proposes: return False
    prices = loadj(os.path.join(home, "prices.json"), None)
    model = (latest(rows, "start", climb) or {}).get("model")
    entry = prices.get(model) if isinstance(prices, dict) else None
    positions = [index for index, row in enumerate(rows) if row.get("kind") == "propose"
                 and (row.get("data") or {}).get("climb") == climb]
    for index, propose in enumerate(proposes):
        folder = os.path.join(home, "candidates", str(climb), "retry" if index else "")
        raw = rd(os.path.join(folder, "call.json"))
        if raw is None or propose.get("call_sha") != sha(raw): return True
        try: obj = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError): return True
        if not isinstance(obj, dict) or set(obj) != {"request", "answer"}: return True
        request, answer = obj.get("request"), obj.get("answer")
        answer_sha = sha(answer.encode("utf-8")) if isinstance(answer, str) else None
        if not isinstance(request, str) or propose.get("request_sha") != sha(request.encode("utf-8")) \
                or propose.get("answer_sha") != answer_sha: return True
        before = rows[:positions[index]] if index < len(positions) else rows
        try: request_obj = json.loads(request)
        except ValueError: return True
        messages = request_obj.get("messages") if isinstance(request_obj, dict) else None
        user = next((m.get("content") for m in messages or [] if isinstance(m, dict)
                     and m.get("role") == "user" and isinstance(m.get("content"), str)), "")
        history = user.rsplit(HISTORY_HEADER, 1)[1] if HISTORY_HEADER in user else ""
        expected_entries = climb_history(before, home)
        answers = history_answers(rows, home) if expected_entries else []
        if any(history_answer(entry, answers) for entry in expected_entries): return True
        if propose.get("history_sha") is not None and propose.get("history_sha") != sha(history.encode("utf-8")):
            return True
        if propose.get("prompt_version") not in (None, "v1", "v2"): return True
        if history and any(line not in expected_entries for line in history.splitlines()): return True
        if index:
            screens = kdata(before, "screen", climb)
            if screens and screens[-1].get("dropped"):
                tasks = screens[-1].get("tasks") or []
                expected_lines = [flip_word(x.get("pass"), x.get("plain_pass")) + " " + str(x.get("id"))
                                  for x in tasks if not x.get("refresh")]
                if any(line not in user for line in expected_lines): return True
            else:
                refused = latest_refuse(before, climb)
                if refused is not None and refused.get("reason") not in (None, "report", "key") \
                        and str(refused.get("reason")) not in user: return True
        reserve = next((r.get("data") or {} for r in reversed(rows)
                        if r.get("kind") == "reserve" and r.get("n") == propose.get("settles")), None)
        if not isinstance(reserve, dict) or reserve.get("what") != "call" or not isinstance(entry, dict) \
                or not num(entry.get("cache_miss")) or not num(entry.get("output")): return True
        if isinstance(answer, str):
            edit, response = parse_chat(answer)
            natural = "edit" if edit is not None else "not an edit"
            outcome = propose.get("outcome")
            if outcome == "refused: key":
                refused = latest_refuse(rows, climb)
                if natural != "not an edit" or refused is None or refused.get("reason") != "key": return True
                sent = back = usd = None
            elif outcome in ("edit", "not an edit"):
                outcome = natural
                sent, back = usage_of(response)
                usd = round((sent * entry["cache_miss"] + back * entry["output"]) / 1e6, 6) \
                    if sent is not None and back is not None else None
            else: return True
        else: outcome, sent, back, usd = "lost", None, None, None
        settled = usd if usd is not None else reserve.get("amount_usd")
        request_sha = sha(request.encode("utf-8"))
        if row_propose(climb, sent, back, usd, settled, propose.get("settles"), request_sha, answer_sha,
                       sha(raw), outcome, propose.get("prompt_version"),
                       propose.get("history_sha")) != propose: return True
    return False

def reader_rows_bad(home, rows):
    bad = []
    for row in rows:
        if row.get("kind") != "reader": continue
        data = row.get("data") or {}
        climb, who = data.get("climb"), data.get("who")
        finding, rule = reader_file_finding(home, climb, who)
        if (finding is None or row_reader(climb, who, finding, rule) != data) and climb not in bad: bad.append(climb)
    return bad

def replay_adopt_bad(rows, climb):
    build_rows = [row for row in kdata(rows, "build") if row.get("climb") == climb]
    for data in kdata(rows, "adopt"):
        if data.get("climb") != climb: continue
        if not build_rows or build_rows[-1].get("build_sha") != data.get("build_sha"): return True
        digest = folder_hash(data.get("build"))
        if digest is None or row_adopt(climb, data.get("build"), digest) != data: return True
    return False

def replay_build_bad(home, plain, croot, frozen, folder, climb, edit, build_row, refused, rows, mismatch):
    result = validate_edit(plain, home, climb, edit, rows)
    arm_problem = arm_build_problem(plain, frozen, result["source"], edit.get("region")) \
        if isinstance(result, dict) else None
    computed = mismatch if mismatch else (result if isinstance(result, str) else arm_problem)
    if build_row is not None:
        if computed is not None or not isinstance(result, dict): return True
        return not replay_build_matches(home, plain, croot, frozen, folder, build_row, result)
    if computed is None and refused is not None and refused.get("reason") in ("py_compile failed", "tests failed"):
        return not isinstance(result, dict) or not replay_refusal_checks(
            plain, croot, frozen, folder, refused.get("reason"), result)
    return refused is None or refused != row_refuse(climb, computed)

def replay_refuse_bad(plain, home, rows, climb, refused, mismatch):
    reason = refused.get("reason")
    if mismatch: return refused != row_refuse(climb, mismatch)
    propose = latest(rows, "propose", climb)
    if reason == "history answer":
        answers = history_answers(rows, home, plain)
        return not any(history_answer(entry, answers) for entry in climb_history(rows, home))
    if reason == "report": return propose is not None
    if reason in ("key", "not an edit"):
        outcome = "refused: key" if reason == "key" else "not an edit"
        return propose is None or propose.get("outcome") != outcome
    computed = validate_edit(plain, home, climb, None, rows)
    return refused != row_refuse(climb, computed)

def replay_sequence_bad(rows, climb):
    tests, decisions, decision_rows, tested, retried = [], set(), [], False, False
    for row in rows:
        data = row.get("data") or {}
        if data.get("climb") != climb: continue
        kind = row.get("kind")
        if kind == "propose":
            retried = tested
        elif kind == "test":
            plan = data.get("yard_plan")
            if data in tests or (plan is not None and any(
                    t.get("yard_plan") == plan for t in tests if t.get("yard_plan") is not None)): return True
            tests.append(data)
            tested = True
            retried = False
        elif kind == "build" and tested:
            if not retried: return True
            retried = False
        elif kind in ("keep", "drop"):
            settles = data.get("settles")
            if settles is not None:
                if settles in decisions: return True
                decisions.add(settles)
            elif data in decision_rows: return True
            else: decision_rows.append(data)
    return False

def row_build_ok(home, folder, model, row):
    info = row.get("build")
    prices = os.path.join(home, "prices.json")
    if isinstance(info, dict):
        if "arm_sha" not in info: return False
        expected = build_hashes(folder, model, prices,
                                {"engine": os.path.join(os.path.abspath(folder), "room-docker")})
        if expected is None: return False
        for key, value in info.items():
            if key == "engine_sha" and value is None: continue
            if key in expected and expected[key] != value: return False
        return True
    if isinstance(info, str): return info == folder_hash(folder)
    return False

def candidate_task_rows(home, task_plans):
    rows = []
    for entry in task_plans or []:
        if not isinstance(entry, dict) or not isinstance(entry.get("plan_n"), int): continue
        rel = entry.get("home") if isinstance(entry.get("home"), str) else task_home_rel(entry.get("k", 0))
        yard_dir = rel if os.path.isabs(rel) else os.path.join(home, rel)
        for row in json_rows(os.path.join(yard_dir, "ledger.jsonl")):
            if row.get("kind") != "run": continue
            data = row.get("data") or {}
            if data.get("plan") == entry["plan_n"]: rows.append((entry, data))
    return rows

def _runs_build_ok(home, yardrows, plans, folder, model, task_plans=None):
    if task_plans is not None:
        return all(row_build_ok(home, folder, model, entry)
                   for _, entry in candidate_task_rows(home, task_plans))
    return all(row_build_ok(home, folder, model, entry) for plan_no in plans or []
               for entry in kdata(yardrows, "run") if entry.get("plan") == plan_no)

def _plain_cache_ok(home, key, plain, config):
    built = {}
    for line in plain_cache_rows(home):
        if not isinstance(line, dict) or line.get("key") != key \
                or line.get("cache_key") != sha(dump(line.get("key"))): return None
        row = line.get("row") or {}
        yard = None
        for k in range(1, 37):
            yard = task_home_run_row(task_home(home, k), line.get("plan"), line.get("task"))
            if yard is not None: break
        if yard is not None and any(row.get(name) != yard.get(name)
                                    for name in ("pass_end", "tokens_sent", "usd", "seconds", "ended")):
            return None
        if not row_build_ok(home, plain, config["model"], row): return None
        built[(line.get("set"), line.get("task"), line.get("refresh"))] = row
    return built

def _screen_result(split, home, key, built_map, screen):
    tasks = screen.get("tasks") or []
    split_tasks = [x for x in tasks if not x.get("refresh")]
    p_s = sum(1 for x in split_tasks if x.get("pass") is True)
    t_s = sum(x["tokens"] for x in split_tasks if isinstance(x.get("tokens"), int))
    plain_passes, plain_tokens, plain_missing = cache_totals(built_map, split)
    missing = any(x.get("pass") is None or x.get("tokens") is None for x in tasks)
    cut = next((x for x in tasks if x.get("cut") or x.get("class") == "cut"), None)
    if cut: reason = "cut: %s" % cut.get("id")
    elif plain_missing: reason = "missing count: " + plain_missing
    elif missing: reason = "missing count: screen row"
    elif plain_passes is not None: reason = screen_reason(p_s, t_s, plain_passes, plain_tokens, len(split_tasks))
    else: reason = None
    if (p_s, t_s, reason, reason is not None, plain_passes, plain_tokens) != (
            screen.get("passes"), screen.get("tokens"), screen.get("reason"), screen.get("dropped"),
            screen.get("plain_passes"), screen.get("plain_tokens")): return None
    for task in tasks:
        row = built_map.get((task.get("set"), task.get("id"), bool(task.get("refresh"))))
        if plain_row_pass(row) != task.get("plain_pass"): return None
    expected = screen_batch(split, home, key)
    if len(tasks) != len(expected) or len(tasks) != 4: return None
    if {(x.get("set"), x.get("id"), bool(x.get("refresh"))) for x in tasks} != {
            (x["set"], x["id"], bool(x["refresh"])) for x in expected}: return None
    if [(x.get("set"), x.get("id")) for x in split_tasks] != [(x["set"], x["id"]) for x in expected
                                                               if not x["refresh"]]: return None
    return p_s, t_s, plain_passes, plain_tokens, split_tasks

def _race_bad(split, split_tasks, p_s, t_s, plain_passes, plain_tokens, race, folder):
    raw = rd(os.path.join(folder, "race.jsonl"))
    if raw is None: return True
    try: lines = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    except (ValueError, UnicodeDecodeError): return True
    if lines != (race.get("tasks") or []): return True
    entries = race.get("tasks") or []
    screen_pairs = [(x.get("set"), x.get("id")) for x in split_tasks]
    remaining = [pair for pair in split_pairs(split) if pair not in set(screen_pairs)]
    expected = screen_pairs + remaining
    if [(e.get("set"), e.get("id")) for e in entries] != expected[:len(entries)]: return True
    if any(bool(e.get("screen")) != (i < len(screen_pairs)) for i, e in enumerate(entries)): return True
    p_k, t_k, stopped, stop_reason, trigger = p_s, t_s, False, None, None
    count = len(screen_pairs)
    for entry in entries:
        if entry.get("screen"): continue
        passed, tokens = entry.get("pass"), entry.get("tokens")
        if entry.get("cut") or entry.get("class") == "cut": why = "cut: %s" % entry.get("id")
        elif passed is None or tokens is None: why = "missing count: %s" % entry.get("id")
        else: why = None
        if not why:
            p_k += int(passed); t_k += int(tokens)
        count += 1
        why = why or (race_stop_reason(p_k, t_k, plain_passes, plain_tokens, 32 - count)
                      if plain_passes is not None else None)
        if why and not stopped:
            stopped, stop_reason, trigger = True, why, entry.get("id")
    if not stopped and len(entries) != len(expected): return True
    if (stopped, stop_reason, p_k, t_k, plain_passes, plain_tokens) != (
            race.get("stopped"), race.get("reason"), race.get("passes"), race.get("tokens"),
            race.get("plain_passes"), race.get("plain_tokens")): return True
    if stopped and not any(e.get("id") == trigger and e.get("stop") is True for e in entries if not e.get("screen")):
        return True
    return False

def replay_plan_rows_bad(home, rows, climb, test, plain, plan_data, start, config, screen, race, built_map):
    task_plans = test.get("task_plans")
    if not isinstance(task_plans, list): return True
    order, _, _, _ = current_task_order(home, plain, start, plan_data,
                                        load_dict(data_file("split.json", plain), "split.json is not readable"))
    order_by_k = {item["k"]: item for item in order}
    map_by_key = task_order_map(order)
    expected = {}
    screen_tasks = screen.get("tasks") or []
    screen_plans = screen.get("plans") or []
    if len(screen_plans) != len(screen_tasks): return True
    for index, item in enumerate(screen_tasks):
        if not isinstance(item, dict): return True
        entry = map_by_key.get((item.get("set"), item.get("id"), bool(item.get("refresh"))))
        plan_no = item.get("plan") if isinstance(item.get("plan"), int) else screen_plans[index]
        if entry is None or not isinstance(plan_no, int): return True
        expected[entry["k"]] = plan_no
    if not screen.get("dropped"):
        if not isinstance(race, dict): return True
        for item in race.get("tasks") or []:
            if not isinstance(item, dict): return True
            if item.get("screen"): continue
            entry = map_by_key.get((item.get("set"), item.get("id"), False))
            if entry is None or not isinstance(item.get("plan"), int): return True
            expected[entry["k"]] = item.get("plan")
    entries = {}
    for entry in task_plans:
        if not isinstance(entry, dict): return True
        k = entry.get("k")
        if not isinstance(k, int) or k in entries: return True
        entries[k] = entry
    if set(entries) != set(expected): return True
    split_sha = sha(rd(data_file("split.json", plain)))
    for k, entry in entries.items():
        if entry.get("plan_n") != expected[k]: return True
        if entry.get("home") != task_home_rel(k): return True
        if entry.get("split_sha") != split_sha or entry.get("compare") != []: return True
        if not isinstance(entry.get("cells"), list) or len(entry.get("cells")) != 1: return True
        if not isinstance(entry.get("plan_file"), str): return True
        item = order_by_k.get(k)
        if item is None: return True
        for _, row in candidate_task_rows(home, [entry]):
            if row.get("task") != item["task"] or row.get("set") != item["set"]: return True
            if row.get("rep") != 1 or row.get("run", 1) != 1: return True
            plain_row = built_map.get((item["set"], item["task"], bool(item["refresh"]))) or {}
            for field in ("model", "switches", "settings", "rep"):
                if row.get(field) != plain_row.get(field): return True
            if "model" in row and row.get("model") != config["model"]: return True
            if "switches" in row and row.get("switches") != config["switches"]: return True
            if "settings" in row and row.get("settings") != config["settings"]: return True
    return False

def replay_new_bad(home, rows, yardrows, plain, climb, folder):
    plan_data, split = plain_mode(plain)
    screens = kdata(rows, "screen", climb)
    if not screens: return False
    screen = screens[-1]
    try:
        screen_json = json.loads(rd(os.path.join(folder, "screen.json")).decode("utf-8"))
    except (AttributeError, ValueError, UnicodeDecodeError): return True
    if not isinstance(screen_json, dict): return True
    start = latest(rows, "start", climb) or {}
    config = trial_config(plain, start, plan_data)
    key = cache_key(plain, plan_data, split, config)
    if not cache_present(home, key, split): return True
    built_map = _plain_cache_ok(home, key, plain, config)
    if built_map is None: return True
    summary = _screen_result(split, home, key, built_map, screen)
    if summary is None: return True
    p_s, t_s, plain_passes, plain_tokens, split_tasks = summary
    test = latest(rows, "test", climb)
    if not isinstance(test, dict) or not isinstance(test.get("task_plans"), list): return True
    if not _runs_build_ok(home, yardrows, screen.get("plans"), os.path.join(folder, "build"),
                          config["model"], task_plans=test.get("task_plans")): return True
    flips = [flip_word(x.get("pass"), x.get("plain_pass")) + ("" if x.get("refresh") else " " + str(x.get("id")))
             for x in screen.get("tasks") or []]
    if flips != screen.get("flips") or flips != screen_json.get("flips"): return True
    if (screen_json.get("dropped"), screen_json.get("reason")) != (screen.get("dropped"), screen.get("reason")):
        return True
    if len(screen_json.get("tasks") or []) != len(screen.get("tasks") or []): return True
    race = None
    if not screen.get("dropped"):
        races = kdata(rows, "race", climb)
        if not races: return True
        race = races[-1]
        if _race_bad(split, split_tasks, p_s, t_s, plain_passes, plain_tokens, race, folder): return True
    if replay_plan_rows_bad(home, rows, climb, test, plain, plan_data, start, config, screen, race, built_map):
        return True
    kind, recorded = latest_decision(rows, climb)
    expected = decision_new(rows, yardrows, home, climb)
    if expected is None or recorded is None: return True
    expected_kind = "keep" if expected["state"] == "kept" else "drop"
    expected_row = row_decision(climb, expected["state"], expected["passes_A"], expected["passes_B"],
                                expected["tokens_A"], expected["tokens_B"], expected["bytes_dropped"],
                                expected["newlines_dropped"], expected["reason"], expected.get("reserve"),
                                expected.get("settled_usd", 0.0))
    if kind != expected_kind or recorded != expected_row: return True
    raw = rd(os.path.join(folder, "verdicts.md"))
    return raw is None or raw.decode("utf-8", "replace") != new_verdicts_text(home, rows, climb, expected)

def cmd_replay(ledger, pos, opts):
    home = HOME
    rows, bad = check_rows(lines_of(rd(os.path.join(home, "ledger.jsonl"), b"")))
    if bad:
        out(bad)
        return 1
    yardrows = yard_rows(home)
    OUT.extend(report_lines(home, rows, yardrows))
    diffs = []
    for k in range(1, 37):
        path = os.path.join(task_home(home, k), "ledger.jsonl")
        raw = rd(path)
        yard_bad = raw is None and os.path.isdir(os.path.dirname(path))
        if raw is not None:
            _, message = check_rows(lines_of(raw), YARD_KINDS)
            yard_bad = bool(message)
        if yard_bad:
            for start in kdata(rows, "start"): add_diff(diffs, start.get("climb"))
    for climb in reader_rows_bad(home, rows): add_diff(diffs, climb)
    start_heads = replay_start_heads(home, rows)
    for row in rows:
        if row.get("kind") != "start": continue
        start = row.get("data") or {}
        climb, plain = start.get("climb"), plain_of(start)
        build_row, refused = latest(rows, "build", climb), latest_refuse(rows, climb)
        folder = os.path.join(home, "candidates", str(climb))
        if replay_start_bad(home, start, plain, start_heads.get(row.get("n"))): add_diff(diffs, climb)
        if replay_sequence_bad(rows, climb): add_diff(diffs, climb)
        if replay_adopt_bad(rows, climb): add_diff(diffs, climb)
        if propose_row_bad(rows, home, climb): add_diff(diffs, climb)
        if build_row is None and refused is None: continue
        cand_folder = candidate_folder(home, climb, rows)
        edit = call_edit_in(cand_folder)
        frozen, croot, mismatch = frozen_problem(plain)
        if edit is None:
            if build_row is not None or (refused is not None and replay_refuse_bad(
                    plain, home, rows, climb, refused, mismatch)): add_diff(diffs, climb)
            continue
        if replay_build_bad(home, plain, croot, frozen, cand_folder, climb, edit, build_row, refused, rows,
                            mismatch):
            add_diff(diffs, climb)
            continue
        if replay_new_bad(home, rows, yardrows, plain, climb, cand_folder): add_diff(diffs, climb)
    for data in kdata(rows, "adopt"):
        if replay_adopt_bad(rows, data.get("climb")): add_diff(diffs, data.get("climb"))
    if diffs:
        for climb in sorted(diffs, key=lambda value: (isinstance(value, str), value)):
            out("replay differs: climb %s" % climb)
        return 1
    return 0

ARGS = {
    "start": (1, {"--model": 1, "--model-url": 1, "--key-file": 1, "--build": 1, "--group": 1}),
    "propose": (1, {"--report-dir": 1}), "build": (1, {}), "test": (1, {"--run": 0, "--yard-plan": 1}),
    "decide": (1, {}), "reader": (1, {"--who": 1, "--file": 1}), "adopt": (1, {"--build": 1}),
    "first-job": (0, {"--plan-only": 0, "--model": 1, "--model-url": 1, "--key-file": 1, "--build": 1}),
    "verify": (0, {"--last": 0}), "replay": (0, {}), "report": (0, {"--phase": 1, "--first-job": 0}),
}
WRITING = ("start", "propose", "build", "test", "decide", "reader", "adopt", "first-job")
HANDLERS = {"start": cmd_start, "propose": cmd_propose, "build": cmd_build, "test": cmd_test,
            "decide": cmd_decide, "reader": cmd_reader, "adopt": cmd_adopt, "first-job": cmd_first_job,
            "report": cmd_report, "replay": cmd_replay, "verify": cmd_verify}

def parse_opts(args, spec):
    pos, opts, index = [], {}, 0
    while index < len(args):
        word = args[index]
        if not word.startswith("--"):
            pos.append(word)
            index += 1
            continue
        if word not in spec: refuse("%s is no option here" % word)
        if word == "--yard-plan":
            if index + 1 >= len(args): refuse("%s has no value" % word)
            opts.setdefault(word, []).append(args[index + 1])
            index += 2
            continue
        if word in opts: refuse("%s given twice" % word)
        if spec[word]:
            if index + 1 >= len(args): refuse("%s has no value" % word)
            opts[word] = args[index + 1]
            index += 2
        else:
            opts[word] = True
            index += 1
    return pos, opts

def validate_args(command, pos, opts):
    if ARGS[command][0] == 1:
        need(len(pos) == 1, command + " takes one climb number")
        if not all_digits(pos[0]): refuse("climb number is not a number")
        pos[0] = int(pos[0])
    elif pos: refuse("%s takes no extra arguments" % command)
    if command == "reader":
        who, path = opts.get("--who"), opts.get("--file")
        need(who in ("deepseek", "claude") and bool(path), "reader needs --who deepseek|claude and --file FILE")
    elif command == "report":
        if opts.get("--first-job"):
            if "--phase" in opts: refuse("report takes --phase 3 or --first-job")
        elif opts.get("--phase") != "3": refuse("report takes --phase 3 or --first-job")
    return pos, opts

def main(argv):
    global HOME, CHECK_EXPECT
    try:
        rest, home, expect, filtered, seen, index = list(argv), None, None, [], set(), 0
        while index < len(rest):
            word = rest[index]
            if word not in ("--home", "--expect"):
                filtered.append(word)
                index += 1
                continue
            if word in seen: refuse("%s given twice" % word)
            seen.add(word)
            if index + 1 >= len(rest): refuse("%s has no value" % word)
            if word == "--home": home = rest[index + 1]
            else: expect = rest[index + 1]
            index += 2
        if not home or not os.path.isdir(home):
            sys.stderr.write("refused: no --home folder %s. Do: give --home DIR first\n" % (home or ""))
            return 2
        HOME = os.path.abspath(home)
        if not filtered or filtered[0] not in ARGS:
            refuse("no command" if not filtered else "no command %s" % filtered[0])
        command = filtered[0]
        pos, opts = parse_opts(filtered[1:], ARGS[command][1])
        if command == "propose" and not os.environ.get("CLIMB_ROOM") and pos:  # A.25: the proposer call in a room
            code = roomed(list(argv), validate_args(command, list(pos), opts)[0][0])  # the climb as a number
            if code is not None: return code
        if command not in WRITING: pos, opts = validate_args(command, pos, opts)
        CHECK_EXPECT = parse_expect(expect)
        if command in WRITING:
            ledger = Ledger(HOME, CHECK_EXPECT)
            pos, opts = validate_args(command, pos, opts)
            code = HANDLERS[command](ledger, pos, opts)
            if code == 0:
                lines = lines_of(rd(os.path.join(HOME, "ledger.jsonl"), b""))
                head = sha(lines[-1])[:12] if lines else "none"
                out("ledger: %d rows, head %s" % (len(lines), head))
        else:
            code = HANDLERS[command](None, pos, opts)
        if OUT: sys.stdout.write("\n".join(OUT) + "\n")
        return code
    except Stop as error:
        code = error.args[0]
        message = error.args[1] if len(error.args) > 1 else ""
        if code == 2:
            sys.stderr.write(message + "\n")
            return 2
        if message: OUT.append(message)
        if OUT: sys.stdout.write("\n".join(OUT) + "\n")
        return code

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
