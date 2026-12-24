"""The cheap way first: ask once, try the answer on the examples the task itself shows, and send it back
with the first example that failed, at most twice. The hidden tests of a benchmark are never seen here."""
from __future__ import annotations

import ast
import contextlib
import dataclasses
import json
import re
import uuid

from . import examples
from .model import Refused
from .room import Room, scratch

# Every text the model sees on the ladder.
SYSTEM = ("You are a Python programmer. Reply with the complete contents of solution.py in a single"
          " ```python code block and nothing else.")  # opens the talk; the task follows from the user
FAILED = "Your solution.py failed a public example from the task.\n\nExample:\n%s\nExpected: %s\nActual: %s"
AN_ASSERT = "the assert to hold"  # stands after "Expected:" when the example is an assert
BROKEN = "Your solution.py did not load or run:\n%s"
REPAIR = ("\n\nReply with the corrected, complete solution.py in a single ```python code block and nothing"
          " else.")

LARGEST = 1 << 20  # bytes of a solution.py; more is no answer
CHECK_SECONDS = 60  # for all examples of one answer together
DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


@dataclasses.dataclass
class Check:
    verdict: str  # "pass", "fail", "error", or "no example" when the task shows none and the answer loads
    said: str = ""  # what the model is told about it


def climb(task, settings, model, room=Room, log=lambda **line: None):
    """Go up the ladder. Returns the first answer that holds the task's examples, or the last one tried; where
    it held, "first" or "repair", or "agent" when none did; and all verdicts. When the server refuses a request
    there is no answer, and the last verdict is "refused"."""
    names, shown = examples.needed(task), examples.shown(task)
    opening = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": task}]
    talk, checks, step = opening, [], "first"
    # Without an example it thinks first, and also with only the loosest forms: a wrong answer can hold those.
    think = shown in ([], examples.labelled(task))
    while True:
        try:
            reply = _ask(model, talk, names, step, think)
        except Refused:
            return None, step, [*checks, "refused"]
        for block in candidates(reply, names, shown):
            answer = with_given(task, block)
            check = _check_in_new_room(answer, names, shown, settings, room)
            log(check=check.verdict, said=check.said)
            if check.verdict == "pass":
                break
        checks.append(check.verdict)
        if check.verdict in ("pass", "no example"):
            return answer, step, checks
        if len(checks) > settings.repairs:
            return answer, "agent", checks
        if settings.short_repair:  # the talk keeps the answer without the words around it
            reply = "```python\n%s\n```" % answer.rstrip("\n")
        if settings.short_repair and parse(answer) is None:
            talk = [opening[0], {"role": "user", "content": task + "\n\n" + check.said + REPAIR}]
        else:
            talk = talk + [{"role": "assistant", "content": reply},
                           {"role": "user", "content": check.said + REPAIR}]
        step, think = "repair", settings.think_repair


def _ask(model, talk, names, step, think):
    """The text of a reply. Thinking that was cut off or came to no code is followed by a plain call."""
    if think:
        reply = model.ask(talk, step=step, think=True)
        if reply.finish != "length" and good_blocks(_text(reply), names):
            return reply.text
    return _text(model.ask(talk, step=step))


def _text(reply):
    text = reply.readable and reply.text or ""
    return text if len(text.encode()) <= LARGEST else ""


# From a reply to a file.

def candidates(reply, names, shown):
    """The blocks of a reply that may be the answer, in the order they are tried: the longest; the last good
    one in its place when the longest is not good, and after it when the task shows examples that can tell
    the two apart."""
    longest, good = _longest_block(reply), good_blocks(reply, names)
    if good and not _is_good(longest, names):
        return good[-1:]
    return [longest] + [block for block in good[-1:] if shown and block != longest]


def good_blocks(reply, names):
    """The good texts between one ``` line and the next, or the end of the reply."""
    return [part for part in re.split(r"^[^\S\n]*```.*\n?", reply, flags=re.M)[1:] if _is_good(part, names)]


def _is_good(text, names):
    """It is Python and defines one of the names at its top level, or anything when no name is known."""
    tree = parse(text)
    return tree is not None and any(isinstance(node, DEFINITIONS) and (not names or node.name in names)
                                    for node in tree.body)


def _longest_block(reply):
    """The longest ``` block that looks like code, else the longest of any, else the whole reply."""
    found = re.findall(r"```[ \t]*(?:(?:python|py)[ \t]*)?\n(.*?)```", reply, re.S)
    code = [block for block in found if re.search(r"^[^\S\n]*(def|class|import|from) ", block, re.M)]
    return max(code or found or [reply], key=len)


def with_given(task, answer):
    """The answer, with the helper functions put back that the task gives in full and it leaves out."""
    given = max(re.findall(r"```[^\n]*\n(.*?)```", task, re.S) or [""], key=len)
    task_tree, tree = parse(given), parse(answer)
    if task_tree is None or tree is None:
        return answer
    have = {node.name for node in tree.body if isinstance(node, DEFINITIONS)}
    missing = [ast.get_source_segment(given, node) + "\n\n\n" for node in task_tree.body
               if isinstance(node, ast.FunctionDef) and node.name not in have and _has_a_body(node)]
    return "".join(missing) + answer


def _has_a_body(function):
    after_docstring = function.body[ast.get_docstring(function, clean=False) is not None:]
    return any(not isinstance(node, ast.Pass) for node in after_docstring)


def parse(text):
    with contextlib.suppress(Exception):
        return ast.parse(text)
    return None


# From a file to a verdict.

def _check_in_new_room(answer, names, shown, settings, room):
    with scratch() as folder:
        (folder / "solution.py").write_bytes(answer.encode())
        (folder / "examples.json").write_text(json.dumps(shown), encoding="utf-8")
        with room(settings, [(folder, "/w", False)], processes=64, megabytes=1024) as locked:
            return check(locked, names, shown)


def check(room, names, shown, seconds=CHECK_SECONDS):
    """Try /w/solution.py on the examples. With none it still has to load and define one of the names."""
    token = uuid.uuid4().hex
    ran = room.run(["python3", "-I", "-B", "/inside.py", "check"], seconds, stdin=token)
    lines = [line for line in ran.output.splitlines() if line.startswith(token)]
    if not ran.timed_out:  # there may be no result, or one the answer made up
        with contextlib.suppress(LookupError, ValueError, TypeError, RecursionError):
            return _verdict(json.loads(lines[-1][len(token):]), names, shown)
    code = ran.code if ran.code >= 0 else 128 - ran.code
    why = "over %d seconds" % CHECK_SECONDS if ran.timed_out else "exit %d" % code
    return Check("error", BROKEN % ("no result: " + why))


def _verdict(result, names, shown):
    if result["error"] is not None:
        return Check("error", BROKEN % result["error"])
    if not shown and names and not set(names) & set(result["names"]):
        return Check("error", BROKEN % ("the file does not define " + names[0]))
    if not shown:
        return Check("no example")
    for example, tried in zip(shown, result["examples"]):
        if not tried["holds"]:
            expect = AN_ASSERT if example["expect"] is None else example["expect"]
            return Check("fail", FAILED % (example["code"], expect, tried["got"]))
    return Check("pass")
