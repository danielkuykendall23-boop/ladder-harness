import json, os, re, runpy, stat, time, types  # noqa: E401

ANSWERS, ANSWER_MOST, PATH_MOST, LINES, BLOCK, HALF = 3, 2000, 200, 60, 16000, 8000  # 8.3, 8.4, 8.5, 8.7
ENTRIES, WALK_MOST, WALK_SECONDS = 40, 4000, 10  # 8.8: the list, the walk and its time
HINT_MOST, ACT_MOST = 31000, 300  # 8.7, 8.15: the product ceiling and the act bound
ROOM = "room: new for this try; /job/work and /job/arm are as the last try left them"  # P17 A.27
TAPE = re.compile(rb'\{"at":[0-9.]+,"(run|line)":\{"i":([0-9]+)[,}]')  # P6: a tape's run and line, by their i
SHAPES, TEXTS = (None, "today", "product", "none", "failing-input"), ("url", "key_file", "model")
def write(g, home, folder, jid, story, k):
    m = types.SimpleNamespace(**g)
    new, shape = _model(m, home, jid)
    if shape not in ("product", "failing-input", "none") or m._name_long(jid, k) or not m._out_real(folder):
        return None
    tree = _walk(os.path.join(folder, "work")) if shape in ("product", "failing-input") else None
    raw, nonce = (b"", None) if tree is None else build(m, home, folder, jid, story, k, new, tree, shape)
    files = [] if tree is None else [("tree-%d.txt" % k, _listed(tree))]  # written before the hint
    meta = json.dumps({"shape": shape, "sha": m._sha(raw), "nonce": nonce}, separators=m.COMPACT).encode("ascii")
    for name, body in files + [("hint-%d.txt" % k, raw), ("hint-%d.meta" % k, meta)]:
        fd = m._out_file(folder, name)  # whatever stood there taken away, no link followed (P5)
        if fd is None:  # out/ turned into a link or no folder since the look; _hint's refusals came before
            raise m._out_refused(folder)
        with open(fd, "wb") as f:  # closed however the write ends
            m._write_at(f.fileno(), body, 0)
    return os.path.join(folder, "out", "hint-%d.txt" % k)
def _model(m, home, jid):
    new = None
    for ev in (ev for ev in m._events(home) if ev["job"] == jid):
        d, n = ev["data"], ev["data"].get("answer_tokens")
        if ev["kind"] == "job.new" and new is None and m._made(d):
            new = d
        elif (ev["kind"] == "job.model" and new is not None and m._keys(d, m.MODEL_KEYS) and d["hint"] in SHAPES
              and all(d[key] is None or type(d[key]) is str and m._utf8(d[key]) for key in TEXTS)
              and (n is None or type(n) is int and 0 < n <= 1000000)
              and (d["extra"] is None or type(d["extra"]) is m._Object and not d["extra"].repeated)):
            return new, d["hint"]
    return new, None
def build(m, home, folder, jid, story, k, new, tree, shape=None):
    verdicts, nonce = [ev["data"] for ev in story if ev["kind"] == "job.verdict"], os.urandom(8).hex()
    judge = m._judge_mode(folder)  # P17 B.6 changes only a judge's hint, A.27 only a room's
    lines = [m._verdict_line(jid, verdicts[-1], not m._roomed(new))] if verdicts else []
    lines = [re.sub(r", out/check-[^,]*", "", x) for x in lines] if shape == "failing-input" else lines
    if k > 1:  # P5: a job's first try holds the verdict line alone, or nothing
        lines += [m.STALL] if m._stalled(folder, story) else []
        park = story[m._latest(story, ("job.park",))]["data"] if m._latest(story, ("job.park",)) >= 0 else {}
        lines += ["wall: %s" % m._text(park.get("wall"))] if park.get("why") == "wall" else []
        if park.get("why") == "wall" and park.get("act") is not None:
            line = "act: %s" % m._text(park["act"])
            cut = "[cut: %d characters not shown]" % (len(line) - ACT_MOST) if len(line) > ACT_MOST else ""
            lines += [line[:ACT_MOST] + cut]
        for ev in [ev for ev in story[m._latest(story, ("job.try",)) + 1:] if ev["kind"] == "job.give" and ev[
                "data"].get("from") in ("owner", "mate")][-ANSWERS:]:
            text = m._text(ev["data"].get("words" if ev["data"]["from"] == "owner" else "text"))
            cut = "\n[cut: %d characters not shown]" % (len(text) - ANSWER_MOST) if len(text) > ANSWER_MOST else ""
            lines += ["answer:", text[:ANSWER_MOST] + cut]
        steps = _steps(m, home, folder, jid)
        seen = "/job" if m._roomed(new) else None  # P17 A.27: the tape as the next try's room holds it
        rest = ([ROOM] if m._roomed(new) else []) + _cut_off(folder, k, seen) + steps
        if verdicts and verdicts[-1].get("out") is not None:
            rest += _block(m, folder, verdicts[-1], nonce, len(steps), shape, judge, m._roomed(new))
        for cap in (ENTRIES, ENTRIES // 2, 0):
            text = "".join(line + "\n" for line in lines + _diff(folder, k, tree, cap) + rest)
            if len(text) < HINT_MOST:
                break
        return text.encode("utf-8", "surrogateescape"), nonce
    return "".join(line + "\n" for line in lines).encode("utf-8", "surrogateescape"), nonce
def _block(m, folder, v, nonce, lost=0, shape=None, judge=False, room=False):
    raw = m._output(folder, v)
    if raw is None:  # P5: its bytes no longer have the verdict's out_sha, or the file is not there
        return ["output: lost"]
    if judge:  # P17 B.6: the judge's fixed summary in place of the quoted check output of P13 8.3 and 8.7
        said = m._summary(raw) if raw else None
        return [said] if said else []
    said = raw.decode("utf-8", "replace")[:-1 if raw.endswith(b"\n") else None].split("\n") if raw else []
    kept, frame, cap = said[-LINES:], "---- mate %s ----" % nonce, ", cut at 1048576 bytes" * (len(raw) >= m.OUT_MAX)
    text = "".join(line + "\n" for line in kept)
    block, half = BLOCK - min(200 * lost, 3200), (BLOCK - min(200 * lost, 3200)) // 2
    if len(text) > block:
        top = text[:half] if text[half - 1] == "\n" else text[:half] + "\n"
        cut = "[cut: %d characters not shown%s%s]\n" % (  # P17 A.27: no out/ file named in a room
            len(text) - block, "" if shape == "failing-input" or room else "; all of it %s" % v["out"],
            "; block %d characters" % block if block != BLOCK and shape != "failing-input" else "")
        text = top + cut + text[-half:]
    head = "check output, last %d of %d lines%s:" % (len(kept), len(said), cap)
    return [head, frame, text[:-1], frame] if kept else [head]  # P5: no output, the header and no line after it
def _walk(work):
    top, found, end, folders = os.fsencode(work), {}, time.monotonic() + WALK_SECONDS, [b""]
    try:
        if not stat.S_ISDIR(os.lstat(top).st_mode):
            return "work/ is not a folder"
        for rel in folders:  # a folder found is appended, and walked in its turn
            with os.scandir(os.path.join(top, rel)) as entries:
                for entry in entries:
                    path, st = os.path.join(rel, entry.name), entry.stat(follow_symlinks=False)  # never followed
                    found[path] = (stat.S_IFMT(st.st_mode), st.st_size, st.st_mtime_ns)
                    folders += [path] if stat.S_ISDIR(st.st_mode) else []
                    if len(found) > WALK_MOST or time.monotonic() > end:
                        return "more than %d entries" % WALK_MOST if len(found) > WALK_MOST else "more than 10 seconds"
    except OSError as error:
        return error.strerror or type(error).__name__
    return found
def _listed(tree):
    return ("not measured, %s\n" % tree).encode("utf-8") if isinstance(tree, str) else "".join(
        "%d %d %d %s\n" % (*tree[path], path.hex()) for path in sorted(tree)).encode("ascii")
def _diff(folder, k, tree, cap):
    try:
        with open(os.open(os.path.join(folder, "out", "tree-%d.txt" % (k - 1)), os.O_RDONLY | os.O_NOFOLLOW)) as f:
            old = {bytes.fromhex(p): (int(t), int(s), int(n)) for t, s, n, p in (line.split() for line in f)}
    except (OSError, ValueError):
        old = "no list of try %d" % (k - 1)
    if isinstance(tree, str) or isinstance(old, str):
        return ["tree: not measured, %s" % (tree if isinstance(tree, str) else old)]
    changed = [("+" if p not in old else "-" if p not in tree else "~", p) for p in sorted(old.keys() | tree.keys())
               if old.get(p) != tree.get(p)]
    more = " and %d more" % (len(changed) - cap) if len(changed) > cap else ""
    head = "since the last try: %d files changed%s" % (min(len(changed), cap), more)
    return [head] + ["%s %s" % (sign, _path(p)) for sign, p in changed[:cap]]
def _path(p):
    text, shown, used = p.decode("utf-8", "surrogateescape"), "", 0  # a bad byte is one surrogate, one byte wide
    if len(p) <= PATH_MOST and min(p) >= 0x20 and not re.search("[\udc80-\udcff]", text):
        return text  # 200 bytes or fewer of UTF-8 with no byte below 0x20
    for ch in text:
        width = 1 if "\udc80" <= ch <= "\udcff" else len(ch.encode("utf-8"))
        if used + width > PATH_MOST:  # cut at the last whole character within the first 200 bytes
            break
        shown, used = shown + (ch if width > 1 or ch < "\x80" else "\ufffd"), used + width
    return json.dumps(shown) + ("[cut: %d bytes not shown]" % (len(p) - used) if used < len(p) else "")
def _steps(m, home, folder, jid):
    runs = [ev for ev in m._events(home) if ev["job"] == jid and ev["kind"] == "step.run"]
    if not runs:
        return []
    red = runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "redact.py"))
    redact, lits = red["redact"], red["literals"](os.path.join(folder, "check", "answers.txt"))
    more, out = [], []
    if len(runs) > 8:
        more, runs = [redact("and %d more" % (len(runs) - 7), lits)], runs[-7:]
    for ev in runs:
        d, try_k = ev["data"], ev.get("by", "").rsplit("-", 1)[-1]
        head = redact("step %s: " % str(d.get("key", ""))[:12], lits).encode("utf-8")
        mid = redact(" ran in try %s, " % try_k, lits).encode("utf-8")
        text, guard = [redact(str(d.get(k, "")), lits).encode("utf-8", "surrogateescape")
                       for k in ("command", "guard")]
        cmd_b = text[:120].decode("utf-8", "ignore").encode("utf-8")
        omitted_cmd, fixed = len(text) - len(cmd_b), len(head) + len(cmd_b) + len(mid)
        if not omitted_cmd and fixed + len(guard) <= 200:
            out.append((head + cmd_b + mid + guard).decode("utf-8", "surrogateescape"))
            continue
        g = len(guard)
        while g >= 0:
            shown = guard[:g].decode("utf-8", "ignore").encode("utf-8")
            marker = redact("[cut: %d bytes not shown]" % (omitted_cmd + len(guard) - len(shown)), lits)
            marker = marker.encode("utf-8")
            if fixed + len(shown) + len(marker) <= 200:
                break
            g = len(shown) - 1
        out.append((head + cmd_b + mid + shown + marker).decode("utf-8", "surrogateescape"))
    return out + more
def _cut_off(folder, k, seen=None):
    tape = "arm/tape-%d.jsonl" % (k - 1)
    try:
        with open(os.open(os.path.join(folder, tape), os.O_RDONLY | os.O_NOFOLLOW), "rb") as f:
            last = dict(hit.groups()[::-1] for hit in map(TAPE.match, f) if hit)  # i: the kind of its last line
    except OSError:
        return []
    left = [i for i, kind in last.items() if kind == b"run"]
    tape = os.path.join(seen or "", tape)
    return ["cut off in try %d: line %s, see %s" % (k - 1, left[-1].decode(), tape)] if left else []
