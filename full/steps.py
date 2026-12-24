#!/usr/bin/env python3
"""The arm's planned steps (P14 sections 6 to 8). No shell, network or record write.
API:
  load(path) -> cfg from steps.json (keys read, write, min_save);
      raises WrongUse (arm wrong use, exit 2, no tape).
  parse_next(text, cfg, write_open=False) -> steps; raises NotTaken(<why>).
      A step: {"command", "argv", "guard", "guard_json", "write", "landed", "landed_argv"}.
  next_step(steps, exit_code, output) -> (index, None) or (None, <why>), the guard round.
  saving_ok(cfg, prompt_tokens) -> bool, the min_save check (7.3).
  make_receipt(plan_sha, step, command, guard_json, landed, exit_code, out_sha, out_bytes,
      skipped_call) -> 8.1's data in key order, key included.
  sha(data); EMPTY_SHA; MAX_NEXT; MAX_TRY_STEPS; TRY_FULL.
"""
import hashlib
import json
import shlex
import unicodedata

MAX_LINE = 4096
MAX_NEXT = 4
MAX_TRY_STEPS = 12
TRY_FULL = "12 steps in one try"
FORBIDDEN = ";&|<>()$`*?[]{}~#!\n"
FIND_REFUSED = ("-exec", "-execdir", "-delete", "-ok", "-fprint", "-fprintf", "-fls")


class WrongUse(Exception):
    """steps.json that cannot be used (6.1)."""


class NotTaken(Exception):
    """A `next` list not taken whole (6.2); str is the <why> line."""


def sha(data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


EMPTY_SHA = sha(b"")


def load(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise WrongUse("steps.json: %s" % e)
    if not isinstance(data, dict): raise WrongUse("steps.json is not a JSON object")
    if set(data) != {"read", "write", "min_save"}:
        raise WrongUse("steps.json keys must be read, write and min_save")
    for key in ("read", "write"):
        names = data[key]
        if not isinstance(names, list) or any(not isinstance(n, str) or not n for n in names):
            raise WrongUse("steps.json %s is not a list of program names" % key)
    min_save = data["min_save"]
    if type(min_save) is not int or not 1 <= min_save <= 100000:
        raise WrongUse("steps.json min_save is not a whole number 1 to 100000")
    return {"read": list(data["read"]), "write": list(data["write"]), "min_save": min_save}


def _check_line(line, cfg, write_open):
    if len(line.encode("utf-8")) > MAX_LINE: raise NotTaken("command over 4096 bytes")
    for ch in line:
        if ch in FORBIDDEN: raise NotTaken("forbidden character %r" % ch)
    try:
        argv = shlex.split(line, posix=True)
    except ValueError as e:
        raise NotTaken("unbalanced quote: %s" % e)
    if not argv: raise NotTaken("no command")
    word = argv[0]
    if word == "find" and any(a in FIND_REFUSED for a in argv[1:]):
        raise NotTaken("find word refused")
    if word in cfg["read"]: return argv, False
    if write_open and word in cfg["write"]: return argv, True
    raise NotTaken("program not allowed: %s" % word)


def _guard(guard):
    if not isinstance(guard, dict) or len(guard) != 1:
        raise NotTaken("guard must be exactly one of exit, contains, equals")
    key, value = next(iter(guard.items()))
    if key == "exit":
        if type(value) is not int or not 0 <= value <= 255:
            raise NotTaken("exit guard is not a whole number 0 to 255")
    elif key in ("contains", "equals"):
        if not isinstance(value, str) or not 1 <= len(value) <= 200 or any(
                unicodedata.category(ch) == "Cc" for ch in value):
            raise NotTaken("%s guard is not 1 to 200 characters with no control character" % key)
    else:
        raise NotTaken("guard key %r is not exit, contains or equals" % key)
    return guard, json.dumps(guard, ensure_ascii=False, separators=(",", ":"))


def _parse_step(raw, cfg, write_open):
    if not isinstance(raw, dict): raise NotTaken("step is not an object")
    if any(k not in ("command", "guard", "landed") for k in raw):
        raise NotTaken("step has an unknown key")
    if "command" not in raw: raise NotTaken("step has no command")
    command = raw["command"]
    if not isinstance(command, str): raise NotTaken("command is not a string")
    argv, is_write = _check_line(command, cfg, write_open)
    if "guard" not in raw: raise NotTaken("step has no guard")
    guard, guard_json = _guard(raw["guard"])
    landed, landed_argv = None, None
    if is_write:
        if "landed" not in raw: raise NotTaken("write step has no landed")
        landed = raw["landed"]
        if not isinstance(landed, str): raise NotTaken("landed is not a string")
        try:
            landed_argv, _ = _check_line(landed, cfg, False)
        except NotTaken as e:
            raise NotTaken("landed: %s" % e)
    elif "landed" in raw:
        raise NotTaken("read step has landed")
    return {"command": command, "argv": argv, "guard": guard, "guard_json": guard_json,
            "write": is_write, "landed": landed, "landed_argv": landed_argv}


def parse_next(text, cfg, write_open=False):
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        raise NotTaken("not a JSON list")
    if not isinstance(data, list): raise NotTaken("not a JSON list")
    if not data: raise NotTaken("no steps")
    if len(data) > MAX_NEXT: raise NotTaken("more than 4 steps")
    steps = []
    for number, raw in enumerate(data, 1):
        try:
            steps.append(_parse_step(raw, cfg, write_open))
        except NotTaken as e:
            raise NotTaken("step %d: %s" % (number, e))
    return steps


def guard_holds(guard, exit_code, output):
    key, value = next(iter(guard.items()))
    if key == "exit": return exit_code == value
    if key == "contains": return value in output
    return output.strip() == value


def next_step(steps, exit_code, output):
    held = [(i, next(iter(s["guard"]))) for i, s in enumerate(steps)
            if guard_holds(s["guard"], exit_code, output)]
    if len(held) == 1: return held[0][0], None
    if not held: return None, "no guard held"
    return None, "two guards held: " + ", ".join(k for _, k in held)


def saving_ok(cfg, prompt_tokens):
    return type(prompt_tokens) is int and prompt_tokens >= cfg["min_save"]


def key(plan_sha, step):
    return sha(plan_sha + ":" + str(step))


def make_receipt(plan_sha, step, command, guard_json, landed, exit_code, out_sha,
                 out_bytes, skipped_call):
    return {"plan_sha": plan_sha, "step": step, "command": command, "guard": guard_json,
            "landed": landed, "exit": exit_code, "out_sha": out_sha, "out_bytes": out_bytes,
            "skipped_call": skipped_call, "key": key(plan_sha, step)}
