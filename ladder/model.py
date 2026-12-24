"""The model behind an OpenAI compatible endpoint. The only file that talks to it."""
from __future__ import annotations

import collections
import dataclasses
import http.client
import json
import math
import os
import socket
import sys
import threading
import time
import urllib.parse

from . import Fault

WAITS = (5, 20)  # seconds before a call that got no answer is sent again
THINKING = ("chat_template_kwargs", "enable_thinking", "reasoning_effort", "thinking")  # its switches
LONGEST = 4 << 20  # bytes of an answer that are read; a longer one cannot be read as a reply
REASONING = ("reasoning_content", "reasoning")  # where servers put the thoughts of a reply
HELP = {None: "Does it run there, and is its model loaded?", 401: "Is the key right?",
        403: "Is the key right?", 404: "Are the address and the model's name right?"}  # by status


class Refused(Exception):
    """The server will not take this request, say because the talk is longer than the model can read."""


class OutOfTime(Exception):
    """The run's own time ended before the reply came."""


@dataclasses.dataclass
class Reply:
    text: str | None  # what the model wrote; without the thoughts when it was asked to think
    calls: list | None  # its tool calls as they came
    finish: str | None  # "length" when it was cut at its token limit
    prompt_tokens: int | None  # None when the server did not say
    completion_tokens: int | None
    reasoning: dict = dataclasses.field(default_factory=dict)  # goes back to the server with the reply
    readable: bool = True  # False when the server's answer holds no message
    sent: int = 1  # requests it took


class Clock:
    """The seconds of a run. While `pause_file` stands (say, put there because the machine is hot) no call
    is started and the clock stands still."""

    def __init__(self, pause_file=None):
        self.began, self.held, self.end, self.pause_file = time.monotonic(), 0.0, math.inf, pause_file
        self.over = threading.Event()
        if pause_file:
            threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        last = time.monotonic()
        while not self.over.wait(0.5):
            now = time.monotonic()
            self.held += (now - last) * self.paused()
            last = now

    def paused(self):
        return bool(self.pause_file) and os.path.exists(self.pause_file)

    def now(self):
        return time.monotonic() - self.began - self.held

    def left(self):
        return self.end - self.now()


class Model:
    def __init__(self, settings, clock=None, log=lambda **line: None):
        self.settings, self.clock, self.log = settings, clock or Clock(settings.pause_file), log
        self.counts = collections.Counter(calls=0, uncounted=0, prompt_tokens=0, completion_tokens=0,
                                          first_tokens=0, repair_tokens=0, agent_tokens=0)

    def ask(self, messages, tools=None, max_tokens=None, think=False, step="agent"):
        """The model's reply, counted for the step. A call that got none is sent again, at most twice."""
        body = {**self.body(messages, tools, max_tokens, think), **({} if step == "first" else self.settings.later)}
        for sent, wait in enumerate(WAITS + (None,), 1):
            self.log(request=body)
            status, raw = self.post(body, min(self.settings.seconds, self.clock.left()))
            self.log(status=status, reply=raw)
            if status == 200:
                reply = read(raw, think, sent)
                prompt, completion = reply.prompt_tokens or 0, reply.completion_tokens or 0
                lost = sent > 1 or None in (reply.prompt_tokens, reply.completion_tokens)
                self.counts.update({"calls": sent, "uncounted": lost, step + "_tokens": prompt + completion,
                                    "prompt_tokens": prompt, "completion_tokens": completion})  # it adds them
                return reply
            if status in (400, 413, 422):
                print(self.trouble(status, raw), file=sys.stderr)
                raise Refused
            if status is not None and status < 500 and status not in (408, 429):
                raise Fault("server", self.trouble(status, raw))
            if self.clock.left() <= 0:
                raise OutOfTime
            if wait is None or self.clock.left() <= wait:
                raise Fault("server", self.trouble(status, raw))
            print(self.trouble(status, raw), "Asking again.", file=sys.stderr)
            time.sleep(wait)

    def trouble(self, status, raw):
        """What went wrong, in one line for the user."""
        what = "gave no answer" if status is None else "answered with status %d" % status
        said = "".join(filter(str.isprintable, " ".join(raw.split())[:200]))
        return ("the server %s %s: %s. %s" % (self.settings.url, what, said, HELP.get(status, ""))).strip()

    def body(self, messages, tools=None, max_tokens=None, think=False):
        """The request as a dict. A call that thinks swaps the settings' thinking keys for its own."""
        settings, extra = self.settings, dict(self.settings.extra)
        if settings.seed is not None:
            extra["seed"] = settings.seed
        if think:
            extra = {key: value for key, value in extra.items() if key not in THINKING}
            extra.update(settings.think_extra)
        limit = max_tokens or (settings.think_tokens if think else settings.answer_tokens)
        body = {"model": settings.model, "messages": messages, "max_tokens": limit, **extra}
        return {**body, "tools": tools} if tools else body

    def post(self, body, seconds):
        """Send one request, after a pause: (status, text), or (None, why) when no whole answer came within the
        seconds. They are the clock's, so a watcher ends the call, not the socket's own time limit."""
        while self.clock.paused():
            time.sleep(1)
        url, end = urllib.parse.urlsplit(self.settings.url), self.clock.now() + seconds
        if url.scheme not in ("http", "https") or not url.hostname:
            raise Fault("server", "%s is not an address that begins with http://" % self.settings.url)
        headers = {"Content-Type": "application/json"}
        if self.settings.key_env:
            if self.settings.key_env not in os.environ:
                raise Fault("server", "%s, the variable for the server's key, is not set" % self.settings.key_env)
            headers["Authorization"] = "Bearer " + os.environ[self.settings.key_env].strip()
        kind = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        link, done = kind(url.hostname, url.port, timeout=max(seconds, 0.001)), threading.Event()

        def watch(line):
            while not done.wait(0.1):
                if self.clock.now() >= end:
                    return socket.socket.shutdown(line, socket.SHUT_RDWR)

        try:
            link.connect()
            link.sock.settimeout(None)
            threading.Thread(target=watch, args=(link.sock,), daemon=True).start()
            link.request("POST", url._replace(scheme="", netloc="").geturl(), json.dumps(body).encode(), headers)
            answer = link.getresponse()
            status, raw = answer.status, answer.read(LONGEST)
            if answer.length and len(raw) < LONGEST:
                raise http.client.IncompleteRead(raw)
            text = raw.decode("utf-8", "replace")
        except (OSError, http.client.HTTPException) as error:
            status, text = None, "%s: %s" % (type(error).__name__, error)
        finally:
            done.set()
            link.close()
        return (status, text) if self.clock.now() < end else (None, "nothing whole in %d seconds" % seconds)


def read(raw, think=False, sent=1):
    """The reply in a server's answer; one that is not readable has no text, but its tokens count."""
    usage, reply = {}, Reply(None, None, None, None, None, readable=False, sent=sent)
    try:
        answer = json.loads(raw)
        usage = answer.get("usage") or {}
        choice = answer["choices"][0]
        message = choice["message"]
        text, reply.finish = message["content"], choice.get("finish_reason")
        json.dumps(message, ensure_ascii=False).encode()  # half a character cannot be written to a file
        reply.reasoning = {key: message[key] for key in REASONING if message.get(key)}
        reply.text = text.split("</think>")[-1] if think and text else text
        reply.calls = message.get("tool_calls")
        reply.readable = (isinstance(text, (str, type(None)))
                          and all(isinstance(call, dict) for call in reply.calls or []))
    except (ValueError, LookupError, TypeError, AttributeError, RecursionError):
        pass
    for name in ("prompt_tokens", "completion_tokens"):
        number = usage.get(name) if isinstance(usage, dict) else None
        setattr(reply, name, number if type(number) is int and number >= 0 else None)
    return reply
