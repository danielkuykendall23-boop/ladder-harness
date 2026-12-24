#!/usr/bin/env python3
"""The ladder (P17 part F): the cheapest lane first, as the start of try 1 when the switch `ladder` is on.

Lane 0 is one model call with no tools; lane 1 runs the answer against the task text's own examples in a sealed room
(no network, no check folder, the answer read-only); lane 2 is at most two repairs in the same talk, each followed by
lane 1. A last verdict of fail, error or no_public escalates to the full agent. The ladder never reads the check
folder, sees a hidden result, runs model code on the host or selects a task. Standard library only.
mate calls run(task_text, call, engine, s): call(body, lane) -> (status, body_text) carries each model call through
the runner's own record (F.9); engine is the room engine's path; s holds answer, agent_tokens, room_name, handover,
model, answer_tokens, extra, the switches, think_extra and think_tokens. Returns (record, answer, handover or None).
examples.py beside this file reads the task.
"""
import ast
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import arm  # noqa: E402  the arm's own reading of an answer and its counts
from examples import RUNNER, examples, listed, literal, needed, prose, read  # noqa: E402,F401  the task's examples

SYSTEM = ("You are a Python programmer. Reply with the complete contents of solution.py in a single ```python code"
          " block and nothing else.")  # table T: ladder system line (F.2)
REPAIR = "\n\nReply with the corrected, complete solution.py in a single ```python code block and nothing else."
REPAIRS, ROOM_SECONDS = 2, 60  # F.5, F.4
ESCALATE = ("fail", "error", "no_public")  # F.6: policy P2 of EXP-WHY; keep_no_public takes no_public out (F.22)
ROOM = ["--procs", "64", "--mem", "1024", "--door", "none"]  # F.4: pid and memory limits, no network

class Infra(Exception):
    """Not the model's fault (P17 part D): args are the cause, one of D.2's words, and the text."""

def _parsed(text):
    """The text as a Python tree, None when it does not parse."""
    with contextlib.suppress(Exception):
        return ast.parse(text)
    return None

def _good(piece, names):
    """P18 A.1: the piece parses and defines, at its top level, a name of names, or any name when names is empty."""
    tree = _parsed(piece)
    kinds = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    return tree is not None and any(isinstance(n, kinds) and (not names or n.name in names) for n in tree.body)

def pieces(reply, names):
    """P18 A.1: the good ones of the texts between one fence line and the next, or the end of the reply."""
    return [p for p in re.split(r"^[^\S\n]*```.*\n?", reply, flags=re.M)[1:] if _good(p, names)]

def extract(reply, names):
    """P18 A.1: the longest block when it is good, else the last good piece, else the longest block. Where examples
    are shown and the longest block does not hold them all, run() goes on to the last good piece."""
    first, good = longest(reply), pieces(reply, names)
    return good[-1] if good and not _good(first, names) else first

def longest(reply):
    """F.2: the longest fenced block holding def, class, import or from, else the longest block, else the reply."""
    blocks = re.findall(r"```[ \t]*(?:python|py)?[ \t]*\n(.*?)```", reply, re.S)
    good = [b for b in blocks if re.search(r"^\s*(def|class|import|from) ", b, re.M)] or blocks
    return max(good, key=len) if good else reply

def given(task, answer):
    """F.27: the functions the task text's longest fenced block gives in full that the answer lacks, put in front."""
    blocks = re.findall(r"```[^\n]*\n(.*?)```", task, re.S)
    block = max(blocks, key=len) if blocks else ""
    tree, have = _parsed(block), _parsed(answer)
    if tree is None or have is None:
        return answer
    have = {n.name for n in have.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
    back = [ast.get_source_segment(block, n) + "\n\n\n" for n in tree.body if isinstance(n, ast.FunctionDef)
            and n.name not in have and any(not isinstance(b, ast.Pass) for b in n.body[
                ast.get_docstring(n, clean=False) is not None:])]
    return "".join(back) + answer

def self_check(answer, shown, engine, name, names=()):
    """Lane 1 (F.3, F.4): pass, fail, error or no_public, with the first failing example and what it gave. With no
    example shown the answer is loaded all the same, and has to define one of names (P18 A.2)."""
    token, folder = uuid.uuid4().hex, tempfile.mkdtemp(prefix="ladder-")
    os.chmod(folder, 0o755)
    try:
        for file, body in (("solution.py", answer), ("examples.json", json.dumps(shown)), ("run.py", RUNNER)):
            with open(os.path.join(folder, file), "w", encoding="utf-8") as handle:
                handle.write(body)
            os.chmod(os.path.join(folder, file), 0o644)
        started = subprocess.run([engine, "start", name] + ROOM + ["--ro", folder, "/w"], stdin=subprocess.DEVNULL,
                                 capture_output=True, timeout=120)
        if started.returncode != 0:
            raise Infra("room", "the lane 1 room did not start: exit %d %s" % (
                started.returncode, started.stderr.decode("utf-8", "replace").strip()[:300]))
        try:
            ran = subprocess.run([engine, "run", name, "--cwd", "/w", "--", "python3", "-I", "-B", "/w/run.py",
                                  token], stdin=subprocess.DEVNULL, capture_output=True, timeout=ROOM_SECONDS)
            out = ran.stdout.decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            out = None
    finally:
        subprocess.run([engine, "end", name], stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
        shutil.rmtree(folder, ignore_errors=True)
    line = [x for x in (out or "").splitlines() if x.startswith(token)]
    if not line:
        why = "no result: over %d seconds" % ROOM_SECONDS if out is None else "no result: exit %d" % ran.returncode
        return {"verdict": "error", "error": why}
    got = json.loads(line[-1][len(token):])
    if got["load"] is not None:
        return {"verdict": "error", "error": got["load"]}
    if not shown and names and not set(names) & set(got["names"]):
        return {"verdict": "error", "error": "the file does not define " + names[0]}
    if not shown:
        return {"verdict": "no_public"}
    bad = [dict(shown[i], got=r["got"]) for i, r in enumerate(got["results"]) if not r["ok"]]
    return {"verdict": "fail", "failing": bad[0]} if bad else {"verdict": "pass"}

def _said(check):
    """F.5: what a repair call is told: the first failing example, what it should give and what it gave."""
    if check["verdict"] == "error":
        return "Your solution.py did not load or run:\n" + check["error"]
    f = check["failing"]
    return ("Your solution.py failed a public example from the task.\n\nExample:\n%s\nExpected: %s\nActual: %s"
            % (f["src"], "the assert to hold" if f["want"] is None else f["want"], f["got"]))

def _chat(call, messages, s, lane, record, think=False):
    """One model call with no tools key, counted in the lane's record; (content, finish_reason). With think (F.32):
    extra less its thinking control, then think_extra, max_tokens think_tokens, content after any </think>."""
    extra = dict({k: v for k, v in (s.get("extra") or {}).items() if not (think and k in arm.THINKING and any(
        x in arm.THINKING for x in s["think_extra"]))}, **(s["think_extra"] if think else {}))
    body = dict({"model": s["model"], "messages": messages, "max_tokens": s["think_tokens"] if think else s[
        "answer_tokens"]}, **extra)
    status, text = call(body, int(lane))
    if status in (401, 403):
        raise Infra("config", "the endpoint refused the key, status %d" % status)
    if status != 200:
        raise Infra("server", "status %d" % status)
    choice, answer = arm._message(text)
    tin, tout = arm._usage(answer)
    part = record["lanes"][lane]
    part["calls"] += 1
    part["tokens_prompt"] += tin or 0
    part["tokens_completion"] += tout or 0
    record["tokens_uncounted"] += tin is None or tout is None
    content = (choice["message"]["content"] or "") if choice is not None else ""
    return content.split("</think>")[-1] if think else content, (choice or {}).get("finish_reason")

def _asked(call, messages, s, lane, record, names, think):
    """The model's reply, and whether a thinking call cut by its max_tokens or with no good piece in its reply was
    followed by the plain call (F.32 (c), P18 A.3)."""
    reply, finish = _chat(call, messages, s, lane, record, think)
    if think and (finish == "length" or not pieces(reply, names)):
        return _chat(call, messages, s, lane, record)[0], True
    return reply, False

def _fire(record, name):
    """F.23: name a switch that acted, once."""
    if name not in record.setdefault("fired", []):
        record["fired"].append(name)

def run(task, call, engine, s):
    """F.1 to F.8: the record of F.10, the last answer, and the hand-over text when escalated with `handover` on."""
    names, shown = needed(task), read(task, s.get("prose_examples"))
    record = {"lanes": {"0": {"calls": 0, "tokens_prompt": 0, "tokens_completion": 0}, "1": {"checks": []},
                        "2": {"calls": 0, "tokens_prompt": 0, "tokens_completion": 0}},
              "public": len(shown), "ended": None, "escalated": False, "cause": None, "tokens_uncounted": 0,
              "agent_tokens": None}
    if shown and not examples(task):  # F.31
        _fire(record, "prose_examples")
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": task}]
    # F.26, F.32: no example shown, lane 0 thinks; so it does where only the two looser forms of P18 A.6 show one
    think = bool(s.get("think_no_public") and (not shown or shown == listed(task)))
    if think:
        _fire(record, "think_no_public")
    reply, fell_back = _asked(call, messages, s, "0", record, names, think)
    if think:
        record["lanes"]["0"]["fell_back"] = fell_back
    lane, repairs = "0", 0
    while True:  # lane 1 on each answer; lane 2 repairs a fail or an error, at most REPAIRS times
        texts = [extract(reply, names)]
        if shown:  # A.1: with no example shown the first is the answer
            texts += pieces(reply, names)[-1:]
        for text in dict.fromkeys(texts):
            answer = given(task, text) if s.get("keep_given") else text
            check = self_check(answer, shown, engine, s["room_name"], names)
            if check["verdict"] == "pass":
                break
        if answer != text:
            _fire(record, "keep_given")
        record["lanes"]["1"]["checks"].append(check["verdict"])
        if check["verdict"] not in ("fail", "error") or repairs >= REPAIRS:
            break
        said = _said(check) + REPAIR
        if s.get("short_repair"):  # P18 A.7: the talk keeps the checked answers, not the replies
            _fire(record, "short_repair")
            reply = "```python\n%s\n```" % answer.rstrip("\n")
        if s.get("short_repair") and _parsed(answer) is None:
            messages = messages[:1] + [{"role": "user", "content": task + "\n\n" + said}]
        else:
            messages += [{"role": "assistant", "content": reply}, {"role": "user", "content": said}]
        lane, repairs, think = "2", repairs + 1, bool(s.get("think_repair"))
        reply, fell_back = _asked(call, messages, s, "2", record, names, think)
        if think:  # P18 A.8: the plain calls made after a thinking one are counted
            _fire(record, "think_repair")
            record["lanes"]["2"]["fell_back"] = record["lanes"]["2"].get("fell_back", 0) + fell_back
    if check["verdict"] not in ESCALATE or check["verdict"] == "no_public" and s.get("keep_no_public"):
        record["ended"] = lane
        if check["verdict"] == "no_public":  # F.22, F.23
            _fire(record, "keep_no_public")
        return record, answer, None
    record.update(ended="agent", escalated=True, cause=check["verdict"], agent_tokens=s.get("agent_tokens"))
    if not s.get("handover"):
        return record, answer, None
    said = ("The task shows no example, so it was not run." if check["verdict"] == "no_public"
            else _said(check).replace("Your solution.py", "It", 1))
    return record, answer, "A first answer is already in %s. %s\n" % (s.get("answer") or "solution.py", said)
