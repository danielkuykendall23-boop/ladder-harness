"""The slow way, for tasks the ladder could not solve: a fresh talk in which the model works on the files
itself, with one tool that runs a shell command in a locked room."""
from __future__ import annotations

import contextlib
import json
import os
import string

from . import examples, ladder
from .model import OutOfTime, Refused
from .room import KEPT, Room, scratch

# Every text the model sees from the agent.
SYSTEM = "\n".join([
    "You work in one folder on a computer. You have one tool, shell. It runs one command line with bash,"
    " starting in the work folder, and gives back what it printed.",
    "Nobody reads what you write outside a command. Your word that the work is done is not believed: a check"
    " you cannot see decides.",
    "To end, answer with no tool call. Make the first line DONE when the work is finished.",
])  # opens the talk; the task follows from the user
WHERE = "\n\nWrite it in `solution.py`."  # after a task that does not name the file
TOOLS = [{"type": "function", "function": {
    "name": "shell", "description": "Run one command line with bash in the work folder.",
    "parameters": {
        "type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}}]
NO_MOVE = "[no tool call and no ending] Go on with the shell tool, or end with the first line DONE."
CUT_REPLY = "[not ended] the answer was cut at its %d token limit; write long text into a file in parts"
NOT_ARRIVED = ("[not run] your command %s and never arrived. Nothing ran and no file changed. Send a shorter"
               " command.")
CUT_CALL, UNREADABLE = "was cut at the %d token limit", "could not be read"  # these fill NOT_ARRIVED
OTHER_TOOL = "[not run] there is one tool, shell"
CUT_OUTPUT = "[cut: %d lines and %d characters not shown. %s: %s]"  # stands for the middle of an output
WHOLE, PART = "All of it", "First %d bytes of %d"  # what the file named in CUT_OUTPUT holds
ENDED, SIGNALLED, KILLED = "[exit %d]", "[signal %d%s]", "[killed after %d seconds]"  # its last line
MEMORY = ", likely out of memory"  # after signal 9 that did not come from us

HALF = 8000  # characters shown of each end of a long output
LONGEST = 100000  # bytes of a command; no system takes many more in one piece
SILENT = 3  # replies in a row with neither a command nor an ending that are answered with NO_MOVE
WORK, KEPT_AT = "/job/work", "/job/arm"  # in the room: the work folder, and the kept outputs


def work_on(task, settings, model, clock, start, room=Room, log=lambda **line: None):
    """Let the agent work on a copy of the start files; returns (solution.py or None, why the work ended)."""
    shown = examples.shown(task)
    with scratch() as folder:
        work, kept, trial = (folder / name for name in ("work", "kept", "trial"))
        for path in (work, kept, trial):
            path.mkdir()
        for name, text in (start or {}).items():
            (work / name).write_bytes(text.encode())
        mounts = [(work, WORK, True), (kept, KEPT_AT, False)]
        if settings.stop_shown:
            (trial / "examples.json").write_text(json.dumps(shown), encoding="utf-8")
            (trial / "solution.py").symlink_to(WORK + "/solution.py")
            mounts.append((trial, "/w", False))
        with room(settings, mounts) as locked:
            told = task if "solution.py" in task else task + WHERE
            agent = Agent(told, shown, settings, model, clock, locked, log, work, kept)
            why = agent.work()
        return read_plain(work / "solution.py"), why


class Agent:
    def __init__(self, task, shown, settings, model, clock, room, log, work, kept):
        self.settings, self.model, self.clock, self.room, self.log = settings, model, clock, room, log
        self.shown, self.solution, self.kept = shown, work / "solution.py", kept
        self.talk = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": task}]
        self.requests, self.commands, self.silent = 0, 0, 0

    def work(self):
        """Go on until something ends it; returns what did."""
        self.clock.end = self.clock.now() + self.settings.seconds
        try:
            while not (end := self.limit_reached() or self.turn()):
                pass
            return end
        except OutOfTime:
            return "seconds"
        except Refused:
            return "refused"

    def limit_reached(self):
        """The limit that forbids another request."""
        if self.requests >= self.settings.agent_calls:
            return "calls"
        if self.model.counts["agent_tokens"] >= self.settings.agent_tokens:
            return "tokens"
        return "seconds" if self.clock.left() <= 0 else None

    def turn(self):
        """One request and all that its reply asks for; returns why the work is over, or None."""
        reply = self.model.ask(self.talk, tools=TOOLS)
        self.requests += reply.sent
        if not reply.readable or any(not isinstance(call.get("id"), str) for call in reply.calls or []):
            return "unreadable reply"
        back = {"role": "assistant", **reply.reasoning, "content": reply.text}
        self.talk.append(back if reply.calls is None else {**back, "tool_calls": reply.calls})
        cut = reply.finish == "length"
        if reply.calls:
            self.silent = 0
            return self.answer_calls(reply.calls, cut)
        end, told = (None, CUT_REPLY % self.settings.answer_tokens) if cut else ending(reply.text or "")
        self.silent += not cut
        if end or self.silent > SILENT:
            return end or "no move"
        self.talk.append({"role": "user", "content": told})
        return None

    def answer_calls(self, calls, cut):
        may_stop = self.settings.stop_shown and self.shown
        for call in calls:
            before = may_stop and read_plain(self.solution)
            told = self.answer_call(call, cut)
            self.talk.append({"role": "tool", "tool_call_id": call["id"], "content": told})
            if may_stop and read_plain(self.solution) != before:
                seconds = min(ladder.CHECK_SECONDS, self.clock.left())
                if ladder.check(self.room, [], self.shown, seconds).verdict == "pass":
                    return "shown"
        return None

    def answer_call(self, call, cut):
        """What the model is told about one tool call."""
        if cut:
            return NOT_ARRIVED % (CUT_CALL % self.settings.answer_tokens)
        function = call.get("function")
        if not isinstance(function, dict) or function.get("name") != "shell":
            return OTHER_TOOL
        can_run = False
        with contextlib.suppress(ValueError, TypeError, LookupError, AttributeError, RecursionError):
            command = json.loads(function["arguments"])["command"]
            can_run = "\0" not in command and len(command.encode()) <= LONGEST
        return self.run(command) if can_run else NOT_ARRIVED % UNREADABLE

    def run(self, command):
        left, most = self.clock.left(), self.settings.line_seconds
        if left <= 0:
            raise OutOfTime
        self.commands += 1
        ran = self.room.run(["/bin/bash", "-c", command], min(most, left), cwd=WORK)
        self.log(command=command, code=ran.code, output=ran.output, timed_out=ran.timed_out, size=ran.size,
                 lost=ran.lost)
        if ran.timed_out and self.clock.left() <= 0:  # a pause holds the clock and not the command
            raise OutOfTime
        text = self.shortened(ran)
        text += "\n" if text and not text.endswith("\n") else ""
        if ran.timed_out:
            return text + KILLED % min(most, left)
        if ran.code < 0:
            return text + SIGNALLED % (-ran.code, MEMORY if ran.code == -9 else "")
        return text + ENDED % ran.code

    def shortened(self, ran):
        """An output; of a long one both ends, and between them the name of the file that keeps it."""
        text = ran.output
        if len(text) <= 2 * HALF:
            return text
        name = "line-1-%d.txt" % self.commands
        (self.kept / name).write_bytes(text.encode()[:KEPT])
        top, tail = text[:HALF], text[-HALF:]
        lines = text.count("\n") - top.count("\n") - tail.count("\n") + ran.lost[0]
        characters = len(text) - 2 * HALF + ran.lost[1]
        holds = PART % (KEPT, ran.size) if ran.size else WHOLE
        cut = CUT_OUTPUT % (lines, characters, holds, KEPT_AT + "/" + name)
        return top + ("" if top.endswith("\n") else "\n") + cut + "\n" + tail


def ending(text):
    """How a reply without a command ends the work, by DONE as first or last line; or None and what it is told."""
    lines = [line.strip(string.whitespace + "*.`") for line in text.strip().split("\n")]
    return ("done", None) if "DONE" in (lines[0], lines[-1]) else (None, NO_MOVE)


def read_plain(path):
    """The bytes of a plain file, locked or not; None for one too large, and for a link, which could lead out."""
    with contextlib.suppress(OSError):
        if not os.access(path.parent, os.R_OK | os.W_OK | os.X_OK):
            os.chmod(path.parent, 0o700)
        if path.is_file() and not path.is_symlink() and path.stat().st_size <= ladder.LARGEST:
            if not os.access(path, os.R_OK):
                os.chmod(path, 0o600)
            return path.read_bytes()
    return None
