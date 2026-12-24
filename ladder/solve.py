"""One task from its text to `solution.py`, with a record of all that was said and one row of numbers."""
from __future__ import annotations

import dataclasses
import fcntl
import json
import pathlib
from typing import Annotated as Is

from . import Fault, agent, ladder
from .model import Clock, Model, read
from .room import Room

LOOK_SECONDS = 60


def _fixed(**value):
    return dataclasses.field(default_factory=lambda: value)


@dataclasses.dataclass(frozen=True)
class Settings:  # its words are what `python3 -m ladder --help` prints
    url: Is[str, "the model server's address"] = "http://127.0.0.1:8000/v1/chat/completions"
    model: Is[str, "the model's name on that server"] = "Qwen/Qwen3.5-4B"
    key_env: Is[str | None, "the environment variable that holds the server's key"] = None
    image: Is[str, "the room's docker image: any with python3 and bash, not pulled for you"] = "python:3.12-slim"
    seed: Is[int | None, "a fixed seed for every request"] = None
    extra: Is[dict, "JSON that goes into every request"] = _fixed(
        chat_template_kwargs={"enable_thinking": False}, temperature=0)
    think_extra: Is[dict, "the same with thinking on"] = _fixed(chat_template_kwargs={"enable_thinking": True})
    later: Is[dict, "JSON that goes over it in every request after the first answer"] = _fixed(
        temperature=0.7, top_p=0.8, top_k=20)
    answer_tokens: Is[int, "the most tokens of a reply"] = 8000
    think_tokens: Is[int, "the most tokens of a reply that thinks"] = 2500
    repairs: Is[int, "the most repairs"] = 2
    seconds: Is[int, "the most for one request, and for all of the agent's work; not for the whole task"] = 600
    agent_tokens: Is[int, "no new request of the agent once this many are spent; the last may go past it"] = 40000
    agent_calls: Is[int, "the most requests of the agent, not counting one sent again"] = 40
    line_seconds: Is[int, "the most seconds for one command of the agent"] = 120
    short_repair: Is[bool, "show a repair the answer that was checked, not the reply it came from"] = False
    think_repair: Is[bool, "think before each repair"] = False
    stop_shown: Is[bool, "end the agent as soon as its file holds the task's examples"] = False
    pause_file: Is[str | None, "while this file exists no request starts and the clock stands still"] = None


def look(settings):
    """One empty command in a room and one word from the model, before any question. A Fault says what fails."""
    with Room(settings, []) as room:
        room.run(["/bin/bash", "-c", ":"], LOOK_SECONDS)
    model = Model(settings)
    hello = model.body([{"role": "user", "content": "Say hello."}], max_tokens=1)
    status, raw = model.post(hello, min(LOOK_SECONDS, settings.seconds))
    if status != 200 or not read(raw).readable:
        raise Fault("server", model.trouble(status, raw))


def own(file):
    """Keep every other process from writing to an open file, as long as this one has it open."""
    try:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise Fault("folder", "another run is writing %s; give this one another name" % file.name)


def solve(task, settings, start=None, out=".", model=None, room=Room):
    """Solve the task; leaves `talk.jsonl` and, where an answer was made, `solution.py` in the folder `out`. `start`
    holds the files the agent finds, text by name. A row with an `error` says nothing about the model."""
    out = pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    file = out / "solution.py"
    if file.exists() and not (out / "talk.jsonl").exists():
        raise Fault("folder", "%s is not from an earlier run and would be lost; name another folder" % file)
    ended, why, checks, error, said = None, None, [], None, None
    with open(out / "talk.jsonl", "a", encoding="utf-8") as talk:
        own(talk)
        talk.truncate(0)
        file.unlink(missing_ok=True)

        def log(**line):
            talk.write(json.dumps(line) + "\n")
            talk.flush()

        clock = Clock(settings.pause_file)
        model = model or Model(settings, clock, log)
        try:
            answer, ended, checks = ladder.climb(task, settings, model, room, log)
            why = checks[-1]
            if answer is not None:
                file.write_bytes(answer.encode())  # it stays when the server fails in the agent's work
            if ended == "agent":
                made, why = agent.work_on(task, settings, model, clock, start, room, log)
                file.unlink() if made is None else file.write_bytes(made)
        except Fault as fault:
            error, said = fault.whose, str(fault)
            log(error=error, said=said)
        finally:
            clock.over.set()
    return {"ended": ended, "why": why, "checks": checks, **model.counts, "seconds": round(clock.now(), 3),
            "held_seconds": round(clock.held, 3), "error": error, "said": said}
