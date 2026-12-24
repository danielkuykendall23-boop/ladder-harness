#!/usr/bin/env python3
"""The arm, piece 6: one short loop between a model and one shell, as a worker of mate's runner (P5).

Asks the walls before every line, keeps a tape of every word, and ends only with one of P5's exit codes."""
import time

START = time.monotonic()  # the arm's start: --seconds, every tape line's at and arm.end's seconds count from here

import calendar
import codecs
import contextlib
import fcntl
import hashlib
import http.client
import json
import os
import re
import select
import shutil
import signal
import socket
import ssl
import stat
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import urllib.parse

if hasattr(sys, "set_int_max_str_digits"):
    sys.set_int_max_str_digits(0)  # P1: a whole number of any length is taken as written, on every Python version

LINES = [  # the prefix's seven lines; --drop-line3 leaves the third out (P13 10.1)
    "You work in one folder on a computer. You have one tool, shell. It runs one command line with bash, starting in"
    " the work folder, and gives back what it printed.",
    "Before a line runs, the owner's walls are asked about it. A line a wall refuses is not run, and you get the"
    " wall's name and the road it names.",
    "Output longer than 16000 characters is cut in the middle, and the cut names the file that keeps it: all of it,"
    " or its first 1048576 bytes, and the cut says which.",
    "Nobody reads what you write outside a command. Your word that the work is done is not believed: a check you"
    " cannot see decides.",
    "The work folder is as the last try left it. Keep what the next try should know in NOTES.md in the work folder,"
    " and read that file first when it is there.",
    "To end, answer with no tool call. Make the first line DONE when the work is finished.",
    "Make the first line QUESTION when you cannot go on without an answer, and write the question below it. When a"
    " wall refused what you cannot do without, the question starts with the line wall: followed by its name.",
]
PREFIX = "\n".join(LINES)
LINE3_STEPS = ("Output longer than 16000 characters, or 4000 for a planned step, is cut in the middle, and the cut"
               " names the file that keeps it: all of it, or its first 1048576 bytes, and the cut says which.")  # A.28
TOOLS = [{"type": "function", "function": {
    "name": "shell", "description": "Run one command line with bash in the work folder.",
    "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}}]
STEPS_TOOL = [{"type": "function", "function": {
    "name": "shell",
    "description": "Run one command line with bash in the work folder. Optional next: a JSON text holding a"
    " list of 1 to 4 steps, each an object with a literal command, a guard object holding exactly one of"
    " exit, contains or equals, and for a write a landed line.",
    "parameters": {"type": "object", "properties": {"command": {"type": "string"}, "next": {
        "type": "string"}}, "required": ["command"]}}}]
OWN_KEYS = ("model", "messages", "tools", "max_tokens", "stream")
NEEDED = ("MATE_HOME", "MATE_PY", "MATE_JOB", "MATE_JOB_DIR", "MATE_WORK", "MATE_TRY", "MATE_HINT")
LISTED = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "TZ") + NEEDED + ("MATE_BY", "MATE_DOOR")  # a line's, P13 6.2
DIGITS = re.compile(r"[0-9]+")
BASH_SECONDS, BASH_KEPT = 10, 65536  # /bin/bash --version: its time, then the first bytes of its output kept
# --url (P6 line 20): the scheme, then a name of ASCII letters, digits, - and dots or an IPv6 address in square
# brackets, then an optional : and 1 to 5 digits, the port, then the path, the query or the fragment, or nothing
URL_HOST = re.compile(r"https?://(?:([A-Za-z0-9.-]+)|\[([0-9A-Fa-f:.]+)\])(?::([0-9]{1,5}))?(?=[/?#]|\Z)")
TRY = re.compile(r"[1-9][0-9]*")  # MATE_TRY as the runner writes it: digits, no leading zero, 1 or more
# option: (name in the tape, default, low, high); None for low marks a text option
OPTIONS = {
    "--url": ("url", None, None, None),
    "--model": ("model", None, None, None),
    "--key-file": ("key_file", None, None, None),
    "--calls": ("calls", 40, 1, 1000),
    "--tokens": ("tokens", None, 1, None),
    "--seconds": ("seconds", 1500, 1, 5400),
    "--answer-tokens": ("answer_tokens", 8000, 1, 1000000),
    "--drop-line3": ("drop_line3", False, None, None),  # given or not, with no value after it
    "--call-seconds": ("call_seconds", None, 1, 3600),  # P17 A.9: not given, the try's --seconds
    "--line-seconds": ("line_seconds", 120, 1, 3600),
    "--pushes": ("pushes", 3, 0, 100),
    "--context": ("context", None, 1000, 10000000),
    "--extra": ("extra", None, None, None),
    "--steps": ("steps", False, None, None),  # given or not, with no value after it (P14 6.1)
    "--steps-write": ("steps_write", False, None, None),  # given or not, with no value after it (P14 6.1)
    "--page": ("page", None, None, None),  # P16 7.1: only pages/small.md
    "--compact": ("compact", False, None, None),  # P16 28.1: no value
    "--try1-lines": ("try1_lines", True, None, None),  # P17 E.2, on by default
    "--no-try1-lines": ("try1_lines", True, None, None),
    "--prune": ("prune", True, None, None),  # P17 E.4, on by default
    "--no-prune": ("prune", True, None, None),
    "--no-line4": ("no_line4", False, None, None),  # P17 E.9
    "--loop-stop": ("loop_stop", False, None, None),  # P17 E.3
    "--keep-jobs": ("keep_jobs", False, None, None),  # P17 L.1, Linux only
    "--limit-named": ("limit_named", False, None, None),  # P17 L.3
    "--line-timeout": ("line_timeout", False, None, None),  # P17 L.3
    "--shown": ("shown", 16000, 1000, 16000),  # P17 L.4
    "--slice-tail": ("slice_tail", False, None, None),  # P17 L.4
    "--bars": ("bars", False, None, None),  # P17 L.5
    "--facts-line": ("facts_line", False, None, None),  # P17 L.6
    "--server-line": ("server_line", False, None, None),  # P17 L.6
    "--hard-tokens": ("hard_tokens", False, None, None),  # P17 L.7
    "--net-clock": ("net_clock", False, None, None),  # P17 D.13
    "--stop-shown": ("stop_shown", False, None, None),  # P18 B.6
}
PART_L = ("keep_jobs", "limit_named", "line_timeout", "shown", "slice_tail", "bars", "facts_line", "server_line",
          "hard_tokens", "net_clock", "stop_shown")  # on the tape only when not as their default: all off is as before
# the options given with no value after them, and the setting each gives (P14 6.1, P17 part E)
FLAGS = {"--drop-line3": ("drop_line3", True), "--steps": ("steps", True), "--steps-write": ("steps_write", True),
         "--compact": ("compact", True), "--try1-lines": ("try1_lines", True),
         "--no-try1-lines": ("try1_lines", False),
         "--prune": ("prune", True), "--no-prune": ("prune", False), "--no-line4": ("no_line4", True),
         "--loop-stop": ("loop_stop", True)}
FLAGS.update({"--" + n.replace("_", "-"): (n, True) for n in PART_L if n != "shown"})
FACTS = ("Where the task or its files state a fact (a date, a version, a path, a number), use it, not what you"
         " assume.")  # P17 L.6, table T
SERVER = ("A server or a long job goes in the background with its output in a file: nohup CMD > /tmp/NAME.log"
          " 2>&1 &")  # P17 L.6, table T, only with keep_jobs
NOT_RUN_TIMEOUT = "[not run: timeout must be a whole number of seconds from 1 to 3600]"  # P17 L.3, table T
KEEP = [False]  # P17 L.1: keep_jobs, as the signal handler and _run_line read it
PAGE_QUESTION = "If you cannot finish, use QUESTION with what you tried."  # pages/small.md line 10, follows line 7
COMPACT_AT, COMPACT_LEAST, COMPACT_SIDE = 24000, 1024, 200  # P16 28.1: talk bytes, reply bytes, head and tail kept
SHOWN = 16000
HALF = 8000
KEPT = 1048576
QUESTION_MOST = 4000
LINE_MOST = 65536  # the most bytes one door line may hold, its line break among them (P11)
DOOR_WRAP = len('["wall","ask","shell",""]\n')  # the compact list around a line, with its one line break
DOOR_COST = bytes(2 if b in b'\b\t\n\f\r"\\' else 6 if b < 32 else 1 for b in range(256))  # P13 10.2
WHITE = ("\t\n\x0b\x0c\r \x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
         "\u2028\u2029\u202f\u205f\u3000")  # P3's white space, the 25 with White_Space, and nothing more
SURROGATE = re.compile("[\ud800-\udfff]")  # a text a UTF-8 JSON text cannot hold as itself
EXITS = {"done": 0, "question": 76, "not now": 75, "bad answer": 6, "limit": 3, "no move": 4, "no wall answer": 5,
         "no question": 5}
NO_MOVE = "[no tool call and no ending] Go on with the shell tool, or end with the first line DONE or QUESTION."
NOT_ARRIVED = ("[not run] your command %s and never arrived. Nothing ran and no file changed. Send a shorter"
               " command.")  # P18 B.2
SHOWN_RUN, SHOWN_SECONDS = "/w/run.py", 60  # P18 B.6: the ladder's runner as mate puts it into the room, F.4's time
BAD_QUESTION = "[not ended] a question is 1 to 4000 characters"
CUT_ANSWER = "the answer was cut at its %d token limit; write long text into a file in parts"  # P13 5.2
LONG_LINE = ("[not run] the line is %d bytes, and %d bytes once the door encodes it, over the most a line may be,"
             " 65536. Write long text into a file in parts")  # P13 10.2
REASONING = ("reasoning_content", "reasoning")  # an answer's reasoning, under the name the endpoint gave it (P13 4.1)
THINKING = ("chat_template_kwargs", "enable_thinking", "reasoning_effort", "thinking")  # the control's keys (4.3)
REFUSED_KEY = "the model's endpoint refused the key, status %d. The owner puts a working key in %s"  # P13 9.3
DOOR_GRACE = 15  # P17 A.9: seconds the door's answer is waited for past the call's own deadline
SIGNAL = [None, None]  # the first SIGTERM or SIGINT, and the group of the line in hand, as _hold says (P13 11)


class Refused(Exception):
    """Wrong use: exit 2 with the one line `refused: <why>. Do: <road>`."""


class End(Exception):
    """The try ends with one of the table's names."""


class Failed(Exception):
    """The machine failed (P1): exit 9 with the one line `failed: <what the system said>`. The tape keeps its lines
    as written, with no end, and no arm.end follows."""


@contextlib.contextmanager
def _machine():
    """A write, a sync or a folder of the arm's own that fails, or its tape that cannot be read back: the machine
    failed, exit 9."""
    try:
        yield
    except OSError as error:
        raise Failed(str(error))


def _said(error):
    """What the system said of a failure; memory that ran out says nothing itself."""
    return str(error) or ("out of memory" if isinstance(error, MemoryError) else type(error).__name__)


def _q(value):
    return json.dumps(value, ensure_ascii=False)


def _now():
    return time.monotonic() - START


_GUARD = {}  # P18 C.1: a guard log's (path, inode, device) to (bytes read, their last line, spans, open PAUSE)


def _frozen(since, holds=()):
    """P17 D.13 (a): the seconds from wall time `since` to now inside a PAUSE to RESUME span of the heat guard's log
    (MATE_GUARD_LOG; an open PAUSE runs to now) or a hold wait (t0, t1) of `holds`, a second in both counted once.
    P18 C.1: only what was added since the last call is read, and a last line without its line break each time."""
    now, spans, t0 = time.time(), [], None
    path = os.path.expanduser(os.environ.get("MATE_GUARD_LOG") or "~/guard/out/tempguard.log")
    try:
        with open(path, "rb") as f:
            key = (path,) + os.fstat(f.fileno())[1:3]
            at, last, spans, t0 = _GUARD.get(key, (0, b"", [], None))
            f.seek(at - len(last))
            if f.read(len(last)) != last:  # it shrank, or another log stands in its place: read whole again
                at, spans, t0 = f.seek(0), [], None
            for raw in f:
                for line in raw.decode("utf-8", "replace").splitlines():
                    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) (PAUSE|RESUME)\b", line)
                    t = m and calendar.timegm(time.strptime(m.group(1), "%Y-%m-%dT%H:%M:%SZ"))
                    if m and m.group(2) == "PAUSE":
                        t0 = t if t0 is None else t0
                    elif m and t0 is not None:
                        spans, t0 = spans + [(t0, t)], None
                if raw.endswith(b"\n"):
                    at += len(raw)
                    _GUARD[key] = at, raw, spans, t0
    except OSError:
        pass
    total, edge, spans = 0.0, since, spans + list(holds)
    for a, b in sorted(spans + [(t0, now)] * (t0 is not None)):
        a, b = max(a, edge), min(b, now)
        if b > a:
            total, edge = total + b - a, b
    return total


def _sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _json(value):
    """Compact JSON for the tape, a request and arm.end: a lone surrogate is written as its JSON escape, as \\ud800,
    so the text is UTF-8 whatever the value holds."""
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return SURROGATE.sub(lambda m: "\\u%04x" % ord(m.group()), text)


# ---- wrong use: options, variables, key, folders ----

def _no_repeats(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError("key %s given twice" % key)
        seen[key] = value
    return seen


def _no_constant(name):
    raise ValueError("%s is not JSON" % name)


def _options(args):
    """P1's form: a name and its value as the next argument, none twice, none unknown, no --name=value."""
    given, i = {}, 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg not in OPTIONS:
            if arg.startswith("-"):
                raise Refused("unknown option %s" % _q(arg), "use only " + ", ".join(OPTIONS) + ", each name"
                              " with its value as the next argument")
            raise Refused("the arm takes no plain words, got %s" % _q(arg), "give only options, each name with its"
                          " value as the next argument")
        if arg in FLAGS:
            if arg in given:
                raise Refused("%s given twice" % arg, "give %s once" % arg)
            given[arg] = True
            continue
        if i == len(args):
            raise Refused("%s needs a value" % arg, "give it as %s VALUE" % arg)
        if arg in given:
            raise Refused("%s given twice" % arg, "give %s once" % arg)
        given[arg] = args[i]
        i += 1
    for name in ("--url", "--model"):
        if name not in given:
            raise Refused("%s is needed" % name, "give %s" % ("--url URL" if name == "--url" else "--model NAME"))
    settings = {}
    for name, (field, default, low, high) in OPTIONS.items():
        if name in FLAGS:
            settings[field] = default
            continue
        value = given.get(name)
        if value is not None and low is not None:
            value = _whole(name, value, low, high)
        settings[field] = default if value is None else value
    settings["call_seconds"] = settings["call_seconds"] or settings["seconds"]
    for field in ("try1_lines", "prune"):
        if "--" + field.replace("_", "-") in given and "--no-" + field.replace("_", "-") in given:
            raise Refused("--%s and --no-%s are both given" % ((field.replace("_", "-"),) * 2), "give one of them")
    for name in given:
        if name in FLAGS:
            settings[FLAGS[name][0]] = FLAGS[name][1]
    url = settings["url"]
    if not (url.startswith("http://") or url.startswith("https://")):
        raise Refused("--url %s does not start with http:// or https://" % _q(url),
                      "give the full address of the endpoint's /v1/chat/completions")
    host = URL_HOST.match(url)
    if host is None:
        raise Refused("--url %s has no host of ASCII letters, digits, - and dots, or IPv6 address in square brackets, "
                      "then an optional : and 1 to 5 digits" % _q(url),
                      "give the full address of /v1/chat/completions, an international name as its punycode")
    if host.group(1) is not None and not all(1 <= len(part) <= 63 for part in host.group(1).split(".")):
        raise Refused("--url %s names a host with a part that is empty or over 63 characters" % _q(url),
                      "give a host whose every part between dots is 1 to 63 characters")
    if host.group(2) is not None:
        try:
            socket.inet_pton(socket.AF_INET6, host.group(2))
        except OSError:
            raise Refused("--url %s holds no IPv6 address in its square brackets" % _q(url),
                          "give the address of the endpoint as [IPv6]:PORT or a name") from None
    try:  # a port past 65535 is 1 to 5 digits and passes: its call cannot be made, which is not now (line 91)
        urllib.parse.urlsplit(url)
    except ValueError:
        raise Refused("--url %s is not an address" % _q(url), "give the full address of /v1/chat/completions")
    if not url[host.end():].isascii():  # the path, the query and the fragment after # (P6 line 20)
        raise Refused("--url %s holds a byte outside plain ASCII in its path, query or fragment" % _q(url),
                      "write each such byte as its %XX")
    try:  # a byte that is not UTF-8 stands in an argument as a lone surrogate, which strict UTF-8 cannot encode
        settings["model"].encode("utf-8")
    except UnicodeEncodeError:
        raise Refused("--model %s holds a byte that is not UTF-8" % _q(settings["model"]),
                      "give a model name of UTF-8 text") from None
    if not 1 <= len(settings["model"]) <= 200:
        raise Refused("--model is %d characters" % len(settings["model"]), "give a model name of 1 to 200 characters")
    if settings["extra"] is not None:
        settings["extra"] = _extra(settings["extra"])
    if settings["steps_write"] and not settings["steps"]:
        raise Refused("--steps-write needs --steps", "give --steps when --steps-write is given")
    if settings["page"] not in (None, "pages/small.md"):
        raise Refused("--page %s is no page of this build" % _q(settings["page"]), "give --page pages/small.md")
    if settings["keep_jobs"] and not sys.platform.startswith("linux"):  # P17 L.1
        raise Refused("--keep-jobs reads the line's processes from /proc, which only Linux has, and this is %s"
                      % sys.platform, "leave --keep-jobs off here")
    return settings

def _page_text():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pages", "small.md")
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
    except OSError:
        raise Refused("--page pages/small.md is missing", "put pages/small.md beside arm.py") from None
    if len(raw) > 1200 or b"\x00" in raw:
        raise Refused("--page pages/small.md is over 1200 bytes or holds a NUL",
                      "give a plain page of at most 1200 bytes")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Refused("--page pages/small.md is not UTF-8", "give a plain UTF-8 page") from None
    if len(text.splitlines()) > 12:
        raise Refused("--page pages/small.md is over 12 lines", "give a page of at most 12 lines")
    return text
def _load_steps(settings):
    if not settings["steps"]:
        return None, None
    import steps
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "steps.json")
    try:
        return steps, steps.load(path)
    except steps.WrongUse as error:
        raise Refused(str(error), "put a valid steps.json beside arm.py")


def _whole(name, value, low, high):
    if not DIGITS.fullmatch(value):
        raise Refused("%s %s is not a whole number written with digits only" % (name, _q(value)),
                      "give %s as digits, like %s %d" % (name, name, low if low else 1))
    number = int(value)
    if number < low or (high is not None and number > high):
        span = "%d to %d" % (low, high) if high is not None else "%d or more" % low
        raise Refused("%s %d is out of its range" % (name, number), "give %s from %s" % (name, span))
    return number


def _extra(text):
    try:
        extra = json.loads(text, object_pairs_hook=_no_repeats, parse_constant=_no_constant)
    except (ValueError, RecursionError):
        extra = None
    if not isinstance(extra, dict):
        raise Refused("--extra is not a JSON object", "give --extra an object like {\"temperature\":0.7}")
    own = [key for key in OWN_KEYS if key in extra]
    if own:
        raise Refused("--extra holds the arm's own key %s" % _q(own[0]),
                      "leave model, messages, tools, max_tokens and stream out of --extra")
    return extra


def _variables():
    missing = [name for name in NEEDED if not os.environ.get(name)]
    if missing:
        raise Refused("%s not set" % ", ".join(missing),
                      "run the arm as a worker of a job, through mate run or mate spawn, which set them")
    k = os.environ["MATE_TRY"]
    if not TRY.fullmatch(k):
        raise Refused("MATE_TRY %s is not a whole number of 1 or more" % _q(k),
                      "run the arm through mate run, which sets MATE_TRY")
    return int(k)


def _key(path, job_dir):
    if path is None:
        return None
    try:
        real = os.path.realpath(path)
        top = os.path.realpath(job_dir)
    except (OSError, ValueError):
        raise Refused("the key file %s cannot be found" % _q(path), "give --key-file the path of a file the owner"
                      " put in place")
    if real == top or real.startswith(top.rstrip(os.sep) + os.sep):
        raise Refused("the key file %s lies inside the job folder" % _q(path),
                      "keep the key file outside the job folder and give its path")
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except (OSError, ValueError):
        raise Refused("the key file %s cannot be read" % _q(path), "give --key-file the path of a readable file")
    first = data.split(b"\n", 1)[0]
    if not first:
        raise Refused("the key file %s has an empty first line" % _q(path), "put the key on the file's first line")
    if any(b < 0x20 or b == 0x7f for b in first):
        raise Refused("the key file's first line holds a control character", "put the key alone on the first line")
    return first.decode("latin-1")


def _task_text(job_dir):
    """task.md, its links followed: a plain file that can be read, bytes that are not UTF-8 read with U+FFFD. It is
    looked at before it is opened, and opened without waiting, so nothing standing there makes the arm wait. Anything
    else is wrong use."""
    path = os.path.join(job_dir, "task.md")
    no_plain = ("the job's task.md is no plain file", "put the task back as the plain file mate job new wrote")
    try:
        mode = os.stat(path).st_mode
    except FileNotFoundError:  # nothing there, or a link to nothing
        raise Refused("the job has no task.md", "make the job with mate job new, which writes task.md")
    except (OSError, ValueError) as error:
        raise Refused("the job's task.md cannot be read: %s" % error, "make task.md a file the arm may read")
    if not stat.S_ISREG(mode):
        raise Refused(*no_plain)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):  # changed since it was looked at
                raise Refused(*no_plain)
            chunks = []
            while True:
                piece = os.read(fd, 1 << 20)
                if not piece:
                    return b"".join(chunks).decode("utf-8", "replace")
                chunks.append(piece)
        finally:
            os.close(fd)
    except OSError as error:
        raise Refused("the job's task.md cannot be read: %s" % error, "make task.md a file the arm may read")


def _plain_text(path):
    """The text of the plain file at path, bytes that are not UTF-8 read with U+FFFD; None when no plain file that can
    be read stands there: nothing, a link, a folder, a named pipe, or a file that cannot be read."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except (OSError, ValueError):
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        chunks = []
        while True:
            piece = os.read(fd, 1 << 20)
            if not piece:
                return b"".join(chunks).decode("utf-8", "replace")
            chunks.append(piece)
    except OSError:
        return None
    finally:
        os.close(fd)


def _first_messages(job_dir, k, hint, prefix):
    messages = [{"role": "system", "content": prefix}, {"role": "user", "content": _task_text(job_dir)}]
    text = _plain_text(os.path.join(job_dir, "words.txt"))  # not a plain file or not readable: no words.txt
    if text is not None:
        messages.append({"role": "user", "content": "The owner's words, exactly as he wrote them:\n\n" + text})
    given = _plain_text(hint) or ""  # not there, not a plain file or not readable: an empty hint
    this = "This is try %d." % k
    if given:
        this += "\n\nThe hint for this try:\n\n" + given
    if k > 1 or given or text:  # P18 B.5: alone on try 1 it says nothing
        messages.append({"role": "user", "content": this})
    return messages


def _arm_folder(job_dir, k):
    folder = os.path.join(job_dir, "arm")
    if os.path.lexists(folder) and (os.path.islink(folder) or not os.path.isdir(folder)):
        raise _not_folder(folder)
    tape = os.path.join(folder, "tape-%d.jsonl" % k)
    if os.path.lexists(tape):
        raise _tape_stands(k, tape)
    return folder, tape


def _not_folder(folder):
    return Refused("%s is a link or not a folder" % _q(folder), "move it out of the job folder")


def _tape_stands(k, tape):
    return Refused("a tape for try %d stands already at %s" % (k, _q(tape)), "one try has one tape: run the arm"
                   " through mate run, which gives each try a new number")


def _sync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _make_folder(folder):
    """Make arm/ when it is not there; True when this arm made it. A real folder another process made since the arm
    looked is used, brought to 0700, as one that stood there; a link or anything else there then is wrong use."""
    if os.path.lexists(folder):
        return False
    try:
        os.mkdir(folder, 0o700)
    except FileExistsError:
        if os.path.islink(folder) or not os.path.isdir(folder):
            raise _not_folder(folder)
        os.chmod(folder, 0o700)
        return False
    os.chmod(folder, 0o700)
    _sync_dir(os.path.dirname(folder))
    return True


def _new_file(path):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    os.fchmod(fd, 0o600)
    return fd


# ---- the tape ----

class Tape:
    def __init__(self, path):
        self.path = path
        try:
            self.fd = _new_file(path)
        except FileExistsError:  # another process made this try's tape since the arm looked: wrong use, for main
            raise
        except OSError as error:
            raise Failed(str(error))
        with _machine():
            _sync_dir(os.path.dirname(path))

    def put(self, kind, value):
        # line 103: at is written with exactly three decimals, as 0.340 and 2.000; the rest as _json writes it
        data = ('{"at":%.3f,%s:%s}\n' % (_now(), _json(kind), _json(value))).encode("utf-8")
        with _machine():
            while data:
                data = data[os.write(self.fd, data):]
            os.fsync(self.fd)

    def close(self):
        with _machine():
            os.close(self.fd)

    def sha(self):
        with _machine(), open(self.path, "rb") as handle:
            return _sha_bytes(handle.read())


# ---- the model's endpoint ----

def _call(settings, key, body, left_try):
    """One request. Returns (status, content_type, text). Raises End for what the table names."""
    parts = urllib.parse.urlsplit(settings["url"])
    port = URL_HOST.match(settings["url"]).group(3)  # read here: urlsplit raises for a port past 65535
    port = (443 if parts.scheme == "https" else 80) if port is None else int(port)
    deadline = time.monotonic() + min(settings["call_seconds"], left_try)
    more = settings.get("frozen") or (lambda: 0)  # P17 D.13 (b): a heat freeze in the call moves its end later
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    data = _json(body).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if key is not None:
        headers["Authorization"] = "Bearer " + key
    late = "limit" if left_try <= settings["call_seconds"] else "not now"  # P17 A.9: cut by --seconds, the try's
    conn, status, timer, fired = None, None, None, []  # status: kept for the tape when the answer is no whole one

    def cut(sock):  # at the deadline the socket is shut, so a read that would pass it ends there
        if "frozen" in settings and time.monotonic() < deadline + more() - 0.01:  # D.13: wait out frozen seconds
            later = threading.Timer(deadline + more() - time.monotonic(), cut, (sock,))
            later.daemon = True
            return later.start()
        fired.append(True)
        try:
            socket.socket.shutdown(sock, socket.SHUT_RDWR)
        except OSError:
            pass

    try:
        left = deadline - time.monotonic()
        if left <= 0:
            raise End(late, "no time left for the call")
        if port > 65535:  # no connection can be made to it, and none is tried: a system may wrap it to another port
            raise End("not now", "no connection: port %d is past 65535, the last port there is" % port)
        if parts.scheme == "https":
            conn = http.client.HTTPSConnection(parts.hostname, port, timeout=left,
                                               context=ssl.create_default_context())
        else:  # the port always given, so an IPv6 host's last group is never read as one
            conn = http.client.HTTPConnection(parts.hostname, port, timeout=left)
        conn.connect()
        sock = conn.sock  # kept: http.client drops conn.sock once the answer says the connection will close
        timer = threading.Timer(max(deadline - time.monotonic(), 0), cut, (sock,))
        timer.daemon = True
        try:
            timer.start()  # one deadline for the whole call: sending, status line, headers and every read of the body
        except RuntimeError as error:  # a timer that cannot be made: the machine failed
            raise Failed(str(error))
        net = "frozen" in settings  # P17 D.13: the timer alone ends the call, at its unfrozen end
        sock.settimeout(None if net else max(deadline - time.monotonic(), 0.001))
        conn.request("POST", path, body=data, headers=headers)
        sock.settimeout(None if net else max(deadline - time.monotonic(), 0.001))
        response = conn.getresponse()
        status = response.status
        sock = getattr(getattr(response.fp, "raw", None), "_sock", sock)  # the socket the answer is read from
        chunks = []
        while not response.isclosed():  # http.client closes the answer at its last byte
            left = deadline + more() - time.monotonic()
            if left <= 0:
                raise socket.timeout("no whole answer in time")
            sock.settimeout(None if net else left)
            piece = response.read(65536)
            if not piece:
                break
            chunks.append(piece)
        timer.cancel()
        if fired:
            raise socket.timeout("no whole answer in time")
        if response.length:  # bytes the Content-Length named and never came: http.client gives a short body, no error
            raise http.client.IncompleteRead(b"".join(chunks), response.length)
        return response.status, response.getheader("Content-Type") or "", b"".join(chunks).decode("utf-8", "replace")
    except socket.timeout as error:
        raise End(late if fired or time.monotonic() >= deadline + more() - 0.05 else "not now",
                  "no whole answer: %s" % error, status)
    except (http.client.HTTPException, OSError) as error:
        if fired:
            raise End(late, "no whole answer in time: %s: %s" % (type(error).__name__, error), status)
        closed = " (the server closed the connection)" * isinstance(error, (  # P17 A.9, D.10: the true cause, said
            BrokenPipeError, ConnectionResetError, http.client.IncompleteRead))  # alike (RemoteDisconnected a reset)
        raise End("not now", "%s: %s%s" % (type(error).__name__, error, closed), status)
    finally:
        if timer is not None:
            timer.cancel()
        if conn is not None:
            conn.close()


def _door(settings, env, body, left_try, name, secret=None):
    """P13 7.1: the body to arm/req-<k>-<n>.json, the door sent one line naming it, the answer read from P11's file."""
    late = "limit" if left_try <= settings["call_seconds"] else "not now"  # as _call (P17 A.9)
    deadline, got, piece = time.monotonic() + min(settings["call_seconds"], left_try) + DOOR_GRACE + 4 * settings[
        "seconds"] * settings["net_clock"], b"", b"-"  # P17 D.13: the door cuts the call on the unfrozen clock
    with _machine():
        _keep_output(os.path.join(env["MATE_JOB_DIR"], "arm", "req-%s.json" % name), _json(body).encode("utf-8"))
    try:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(max(deadline - time.monotonic(), 0.001))
            sock.connect(env["MATE_DOOR"])
            sock.sendall(_json(["model", "arm/req-%s.json" % name, secret or ""]).encode("utf-8") + b"\n")
            while piece and not got.endswith(b"\n"):  # the door answers one line; every read within the call's time
                sock.settimeout(max(deadline - time.monotonic(), 0.001))
                piece = sock.recv(65536)
                got += piece
        said = json.loads(got)
        if said == {"exit": 0, "out": "arm/ans-%s.json" % name, "err": ""}:
            ans = os.path.join(env["MATE_JOB_DIR"], said["out"])
            with open(ans, "rb") as handle: data = handle.read()
            try: os.unlink(ans)
            except OSError: pass
            said = json.loads(data)
            if settings["net_clock"]:  # P17 D.13: the try's frozen seconds so far, the door's count
                settings["held"] = said.get("frozen", 0)
            status, kind, text = said["status"], said["content_type"], said["body"]  # P11's three, in its order
            if type(status) is int and isinstance(text, str) and isinstance(kind, (str, type(None))):
                return status, kind or "", text
        end = said.get("end")  # P17 A.9: the runner's own _call ended it; its End, as on the direct path
        if said.get("exit") == 2 and isinstance(end, list) and len(end) == 4 and end[0] in ("not now", "limit"):
            raise End(end[0], end[1], end[2])
        err = said["err"].rstrip("\n") if said.get("exit") == 2 else ""
    except socket.timeout:
        raise End(late, "no whole answer from the door in time")
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:  # no answer, or none of P11's forms
        raise Failed("the door does not answer: %s" % _said(error))
    if err.startswith("refused: "):  # P17 A.10: a door refusal is no counted end: P6's failed, exit 9, no arm.end
        raise Failed(err)
    ends = {"too big": ("not now", err, None, "at once"), "killed": (late, err)}
    if err.split(": ")[0] in ends:  # P6 line 102: too big ends not now at once;
        raise End(*ends[err.split(": ")[0]])  # killed is a call with no whole answer in its time
    raise Failed("the door does not answer")


class _Signed(int):
    """A whole number written with a sign: no count, since a count is written with digits only."""


def _int(text):
    return _Signed(text) if text.startswith("-") else int(text)


def _count(value):
    """A count is a whole number of 0 or more written with digits only; anything else is a missing count."""
    if isinstance(value, int) and not isinstance(value, (bool, _Signed)) and value >= 0:
        return value
    return None


def _usage(answer):
    usage = answer.get("usage") if isinstance(answer, dict) else None
    if not isinstance(usage, dict):
        return None, None
    return _count(usage.get("prompt_tokens")), _count(usage.get("completion_tokens"))


def _writable(value):
    """True when every text in value, keys too, can be written as UTF-8: half of a surrogate pair cannot."""
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            try:
                item.encode("utf-8")
            except UnicodeEncodeError:
                return False
        elif isinstance(item, dict):
            stack.extend(item.keys())
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return True


def _message(text):
    """The answer's first choice, or None when the body is not of the form the table names."""
    try:
        answer = json.loads(text, parse_constant=_no_constant, parse_int=_int)
    except (ValueError, RecursionError):
        return None, None
    if not _writable(answer):
        return None, answer
    if not isinstance(answer, dict) or not isinstance(answer.get("choices"), list) or not answer["choices"]:
        return None, answer
    choice = answer["choices"][0]
    if not isinstance(choice, dict) or not isinstance(choice.get("message"), dict):
        return None, answer
    message = choice["message"]
    if "content" not in message or not (message["content"] is None or isinstance(message["content"], str)):
        return None, answer
    calls = message.get("tool_calls")  # missing or null is no call, a list is the calls, anything else is bad
    if calls is not None:
        if not isinstance(calls, list) or not all(isinstance(call, dict) for call in calls):
            return None, answer
    return choice, answer


# ---- the one tool ----

def _door_bytes(line):
    """P13 10.2: compact list and line break once; a short escape 2, other control and non-UTF-8 6, else 1."""
    return DOOR_WRAP + sum(SURROGATE.sub("XXXXXX", line).encode("utf-8").translate(DOOR_COST))


def _kill(group):
    try:
        os.killpg(group, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _hold(group, number=None):
    """P13 11.1, 11.2: group, the line's in hand, is 0 from its run to its line while none can be killed, None outside;
    number is the first SIGTERM or SIGINT, after which both are ignored. A signal kills that group, or ends the arm."""
    if number:
        if SIGNAL[0]:
            return
        SIGNAL[0] = number
    SIGNAL[1] = group
    if SIGNAL[0] and group:
        (_fore if KEEP[0] else _kill)(group)  # P17 L.1: with keep_jobs only the line's foreground
    elif SIGNAL[0] and group is None:
        raise Failed("ended by a signal")


class _Output:
    """What the arm keeps of a line's output, however much the line writes: its first 1,048,576 bytes for the file,
    its count of bytes, and of its text as UTF-8 with U+FFFD all of it while that is 16,000 characters or fewer, else
    the first and the last 8,000, with the counts of characters and newlines."""

    def __init__(self, keep=False, shown=SHOWN, half=HALF, side=None, bars=False):
        self.head, self.size = bytearray(), 0
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.text, self.tail, self.chars, self.newlines = "", None, 0, 0
        self.shown, self.half, self.parts = shown, half, [] if keep else None
        self.side, self.bars, self.changed, self.left = side or half, "" if bars else None, False, False

    def take(self, piece, final=False):
        if len(self.head) < KEPT:
            self.head += piece[:KEPT - len(self.head)]
        self.size += len(piece)
        part = self.decoder.decode(piece, final)
        if self.bars is not None:  # P17 L.5: \r\n as \n, then each line's last piece between \r that is not empty
            joined = self.bars + part
            at = len(joined) if final else joined.rfind("\n") + 1
            done, self.bars = joined[:at], joined[at:]
            part = "\n".join(next((p for p in reversed(x.split("\r")) if p), "")
                             for x in done.replace("\r\n", "\n").split("\n"))
            self.changed = self.changed or part != done
        if self.parts is not None:
            self.parts.append(part)
        self.chars += len(part)
        self.newlines += part.count("\n")
        if self.tail is not None:
            self.tail = (self.tail + part)[-self.side:]
        else:
            self.text += part
            if len(self.text) > self.shown:  # from here only the first and the last 8,000 characters are kept
                self.text, self.tail = self.text[:self.half], self.text[-self.side:]


def _fore(group):
    """P17 L.1: kill the line's foreground, every process of its group whose SIGINT is not ignored; True when a
    process the line started is left: one of the group that ignores SIGINT, or a child of the group in another one."""
    procs = {}
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open("/proc/%s/stat" % pid) as handle:
                fields = handle.read().rsplit(")", 1)[1].split()
            procs[int(pid)] = (fields[0], int(fields[1]), int(fields[2]))  # state, parent, group
        except (OSError, ValueError, IndexError):
            continue
    members, left = [p for p, (_, _, g) in procs.items() if g == group], False
    for pid in members:
        try:
            with open("/proc/%d/status" % pid) as handle:
                ignored = int(re.search(r"SigIgn:\s*([0-9a-fA-F]+)", handle.read()).group(1), 16) & 2
        except (OSError, AttributeError):
            continue
        if ignored and procs[pid][0] != "Z":
            left = True
        else:
            _kill_pid(pid)
    return left or any(s != "Z" and p in members and g != group for s, p, g in procs.values())


def _kill_pid(pid):
    try:
        os.kill(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _run_kept(command, work, limit, env, out):
    """P17 L.1: the line with its output in a file, not a pipe. When it has ended or its time is up only its
    foreground is ended, and the output is what the file held then. Returns (code or None, killed)."""
    began, sink, child, ending, read, killed = time.monotonic(), tempfile.TemporaryFile(), None, None, 0, False
    try:
        child = subprocess.Popen(command, cwd=work, stdin=subprocess.DEVNULL, stdout=sink, stderr=subprocess.STDOUT,
                                 start_new_session=True, env=env)
        _hold(child.pid)  # a signal ends the foreground from here
        ending = _Ending(child.pid)
        while not ending.ended(0):
            if time.monotonic() >= began + limit:
                killed = True
                break
            read = _drain(sink, read, out, os.fstat(sink.fileno()).st_size)
            ending.ended(min(0.05, max(began + limit - time.monotonic(), 0)))
        out.left = _fore(child.pid)
        _drain(sink, read, out, os.fstat(sink.fileno()).st_size)  # what the file holds now, and no more
        out.take(b"", True)
    except (OSError, MemoryError) as error:
        if child is None:
            raise Failed(_said(error))
        raise Failed(_said(error), out, time.monotonic() - began)
    finally:
        if child is not None:
            _fore(child.pid)
            _hold(0)
            code = child.wait()
        if ending is not None:
            ending.close()
        sink.close()
    return (None if killed else code), killed


def _drain(sink, read, out, upto):
    while read < upto:
        piece = os.pread(sink.fileno(), min(upto - read, 1048576), read)
        if not piece:
            break
        out.take(piece)
        read += len(piece)
    return read


def _run_line(line, work, limit, env, argv=None, keep=False, shown=SHOWN, half=HALF, side=None, bars=False):
    """Run one line in its own process group. Returns (_Output, returncode or None, killed, seconds). When the line
    has ended, or its time is up, its group is killed and only the bytes its pipe holds at that moment are read: what
    a process that left the group writes later is never taken and never waited for."""
    began = time.monotonic()
    deadline = began + limit
    child, ending, out, killed, closed = None, None, _Output(keep, shown, half, side, bars), False, False
    if KEEP[0]:  # P17 L.1
        code, killed = _run_kept(argv if argv is not None else ["/bin/bash", "-c", line], work, limit, env, out)
        return out, code, killed, time.monotonic() - began
    try:
        command = argv if argv is not None else ["/bin/bash", "-c", line]
        child = subprocess.Popen(command, cwd=work, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True, env=env)
        group, fd = child.pid, child.stdout.fileno()
        _hold(group)  # a signal kills the group from here, and one that came while it was started kills it now
        ending = _Ending(group)
        while not ending.ended(0):
            left = deadline - time.monotonic()
            if left <= 0:
                killed = True
                break
            if closed:  # every writer let go of the pipe: the line is waited for, up to its limit
                ending.ended(min(left, 0.1))
            elif select.select([fd], [], [], min(left, 0.1))[0]:
                piece = os.read(fd, 65536)
                if piece:
                    out.take(piece)
                else:
                    closed = True
        _kill(group)  # the line ended by itself, or its time is up: the whole group goes, before it is reaped
        held = 0 if closed else struct.unpack("i", fcntl.ioctl(fd, termios.FIONREAD, b"\0\0\0\0"))[0]
        while held > 0:  # the bytes the pipe holds now, each there already, so no read waits
            piece = os.read(fd, min(held, 65536))
            if not piece:
                break
            out.take(piece)
            held -= len(piece)
        out.take(b"", True)
    except (OSError, MemoryError) as error:  # the machine failed: the line was not started, or its group goes below
        if child is None:
            raise Failed(_said(error))
        raise Failed(_said(error), out, time.monotonic() - began)
    finally:
        if child is not None:  # a line that was started is never left running, whatever ends this
            child.stdout.close()
            _kill(child.pid)  # before the line is reaped, while its group still holds its number
            _hold(0)  # reaped below, after which its number may be another group's
            code = child.wait()
        if ending is not None:
            ending.close()
    return out, (None if killed else code), killed, time.monotonic() - began


class _Ending:
    """Tells that a child has ended without reaping it, so that its group keeps its number until what is left of it
    is killed: waitid with WNOWAIT where the system has it, a kqueue on the Mac."""

    def __init__(self, pid):
        self.pid, self.kq = pid, None
        if not hasattr(os, "waitid"):
            self.kq = select.kqueue()
            try:
                if self.kq.control([select.kevent(pid, select.KQ_FILTER_PROC, select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                                                  select.KQ_NOTE_EXIT)], 1, 0):
                    self.close()  # its exit, or the error of a child that has ended already
            except OSError:  # it has ended already
                self.close()

    def ended(self, wait):
        """True once the child has ended, waiting up to wait seconds, None for as long as it takes."""
        if self.kq is False:
            return True
        if self.kq is None:
            flags = os.WEXITED | os.WNOWAIT
            if wait is None:
                os.waitid(os.P_PID, self.pid, flags)
                return True
            end = time.monotonic() + wait
            while os.waitid(os.P_PID, self.pid, flags | os.WNOHANG) is None:
                left = end - time.monotonic()
                if left <= 0:
                    return False
                time.sleep(min(left, 0.05))
            return True
        if self.kq.control(None, 1, wait):
            self.close()
            return True
        return False

    def close(self):
        if self.kq:
            self.kq.close()
        self.kq = False


def _reply_output(out, code, killed, limit, path, half=HALF, sliced=False, stopped=False):
    """The text the model gets for a line that ran, the file to keep, and the tape's numbers."""
    text, chars, kept = out.text, out.chars, None
    if out.tail is not None:  # more than 16,000 characters: the middle is not shown
        if out.size > KEPT:
            where = "First %d bytes of %d: %s" % (KEPT, out.size, path)
        else:
            where = "All of it: %s" % path
        head, tail, search = text, out.tail, ""
        if sliced:  # P17 L.4: whole lines at each end where one fits; the tail kept one character more to tell
            head, at = head[:head.rfind("\n") + 1] or head, tail.find("\n", 0, len(tail) - 1)
            tail, search = tail[at + 1:] if at >= 0 else tail[1:], " Search it: grep -n PATTERN " + path  # r10d
        lines = out.newlines - head.count("\n") - tail.count("\n")
        cut = "[cut: %d lines and %d characters not shown. %s]%s" % (lines, chars - len(head) - len(tail), where,
                                                                     search)
        text = head + ("" if head.endswith("\n") else "\n") + cut + "\n" + tail
        kept = path
    if text and not text.endswith("\n"):
        text += "\n"
    if killed and stopped:  # P17 L.1, table T
        text += "[stopped after %d seconds; background jobs it started still run]" % limit
    elif killed:
        text += "[killed after %d seconds]" % limit
    elif code < 0:
        text += "[signal %d%s]" % (-code, ", likely out of memory" if code == -signal.SIGKILL else "")  # P18 B.3
    else:
        text += "[exit %d]" % code
    return text, chars, kept


def _cut_reply(text, path):
    if len(text) <= SHOWN:
        return text
    data = text.encode("utf-8")
    where = ("First %d bytes of %d: %s" % (KEPT, len(data), path) if len(data) > KEPT
             else "All of it: %s" % path)
    top, tail = text[:HALF], text[-HALF:]
    lines = text.count("\n") - top.count("\n") - tail.count("\n")
    cut = "[cut: %d lines and %d characters not shown. %s]" % (lines, len(text) - 2 * HALF, where)
    return top + ("" if top.endswith("\n") else "\n") + cut + "\n" + tail


def _log_step(data, secret):
    words = [sys.executable, os.environ["MATE_PY"], "log", "step.run", "--job",
             os.environ["MATE_JOB"], "--data", _json(data)]
    try:
        logged = subprocess.run(words, input=(secret + "\n").encode() if secret else b"",
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except (OSError, ValueError) as error:
        sys.stderr.write("mate log step.run could not be started: %s\n" % error)
        return
    if logged.returncode != 0:
        sys.stderr.write(logged.stderr.decode("utf-8", "replace"))
        sys.stderr.flush()


def _keep_output(path, head):
    """The file of a cut output, its first 1,048,576 bytes, or a door's request. What stands there is taken away, never
    through a link: a file or a link by itself, a folder with what it holds."""
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        mode = None
    if mode is not None and stat.S_ISDIR(mode):
        shutil.rmtree(path)
    elif mode is not None:
        os.unlink(path)
    fd = _new_file(path)
    try:
        data = head
        while data:
            data = data[os.write(fd, data):]
        os.fsync(fd)
    finally:
        os.close(fd)
    _sync_dir(os.path.dirname(path))


# ---- the loop ----

class Arm:
    def __init__(self, settings, key, k, env, tape, folder, secret, cfg, steps_mod):
        self.s, self.key, self.k, self.env, self.tape, self.folder = settings, key, k, env, tape, folder
        self.secret, self.cfg, self.steps_mod = secret, cfg, steps_mod
        self.step_count, self.last, self.in_place, self.prompt = 0, None, False, None
        self.calls, self.lines, self.pushed, self.cuts, self.resent = 0, 0, 0, 0, 0  # resent: of the call in hand
        self.talk, self.told, self.since = [], None, 0  # P13 10.4: the talk, the last answer's tokens, where it ends
        self.tin, self.tout = 0, 0  # the counts that were not missing, each summed alone
        self.in_ok, self.out_ok = True, True  # no answer so far was missing that count
        self.answered = True  # every call so far got an answer
        self.uncounted = 0  # P17 A.11: the 200 answers that missed a count
        self.seen, self.repeats, self.looped = set(), 0, False  # P17 E.3: the commands so far, their exact repeats
        self.compacted = set()  # P16 28.1: the tool replies compacted, by place in the talk
        self.hard_at, self.hard = None, False  # P17 L.7: (tokens, talk index) of the last answer with usage; ended
        self.kept_jobs, self.sliced, self.barred, self.timed = False, False, False, False  # P17 L.1, L.4, L.5, L.3

    def left(self):  # P17 D.13 (b): with net_clock the frozen seconds, the door's count or the guard log's
        held = 0 if not self.s["net_clock"] else self.s.get("held", 0) if self.env.get("MATE_DOOR") else _frozen(
            time.time() - _now())
        return self.s["seconds"] + held - _now()

    def tokens(self):
        """The sum of tokens_in and tokens_out for the answers so far: a missing count is not summed."""
        return self.tin + self.tout

    def sums(self):
        """tokens_in and tokens_out of the try, each null when any answer missed that count, both when a call
        got no answer."""
        if not self.answered:
            return None, None
        return (self.tin if self.in_ok else None), (self.tout if self.out_ok else None)

    def context(self):
        """P13 10.4: the last answer's prompt_tokens + completion_tokens, the UTF-8 bytes of the messages added since
        (a token is at least one byte) and answer_tokens; the bytes of the whole talk when it reported no usage."""
        since = 0 if self.told is None else self.since
        return ((self.told or 0) + sum(len(_json(message).encode("utf-8")) for message in self.talk[since:])
                + self.s["answer_tokens"])

    def limits(self):
        tokens = "" if self.s["tokens"] is None else ", tokens %d of %d" % (self.tokens(), self.s["tokens"])
        context = "" if self.s["context"] is None else ", context %d of %d" % (self.estimate, self.s["context"])
        return "[calls %d of %d%s, seconds %d of %d%s]" % (self.calls, self.s["calls"], tokens, int(_now()),
                                                         self.s["seconds"], context)

    def tail(self):
        """What ends a reply: a line break and the limits, or nothing under `prune` (P17 E.4)."""
        return "" if self.s["prune"] else "\n" + self.limits()

    def check_limits(self, before_request):
        """Calls and tokens before each request, seconds before each line (and before a request: no call starts
        with no time left). A limit is reached at equal."""
        if before_request and self.calls >= self.s["calls"]:
            raise End("limit", "calls")
        if before_request and self.s["tokens"] is not None and self.tokens() >= self.s["tokens"]:
            raise End("limit", "tokens")  # P17 A.11: the counted tokens only; a missing count does not end the try
        if before_request and self.s["hard_tokens"] and self.s["tokens"] is not None and self.hard_at is not None:
            told, at = self.hard_at  # P17 L.7: the call about to be made, estimated; over the limit it is not made
            est = told + sum(len(m.get("content") or "") // 3 for m in self.talk[at:] if isinstance(m, dict))
            if self.tokens() + est > self.s["tokens"]:
                self.hard = True
                raise End("limit", "tokens")
        if before_request and self.s["context"] is not None:
            self.estimate = self.context()  # P13 10.7: the estimate the replies to this request print
        if before_request and self.s["context"] is not None and self.since and self.estimate >= self.s["context"]:
            raise End("limit", "context")  # never before the try's first request is answered, nor before its resend
        if self.left() <= 0:
            raise End("limit", "seconds")

    def _compact(self, messages):
        """P16 28.1: while the talk after the prefix is over 24,000 bytes, the oldest tool reply of 1,024 bytes or
        more, but the last two, is kept whole in work/.compact/<its sha256> and replaced by a receipt to recall it."""
        while self.calls and sum(len(_json(m).encode("utf-8")) for m in messages[1:]) > COMPACT_AT:
            tools = [i for i, m in enumerate(messages) if m.get("role") == "tool"]
            pick = next((i for i in tools[:-2] if i not in self.compacted
                         and isinstance(messages[i].get("content"), str)
                         and len(messages[i]["content"].encode("utf-8")) >= COMPACT_LEAST), None)
            if pick is None:
                return
            old = messages[pick]["content"]
            data = old.encode("utf-8")
            sha = _sha_bytes(data)
            lines = 0 if not old else old.count("\n") + (not old.endswith("\n"))
            head, tail = old[:COMPACT_SIDE], old[-COMPACT_SIDE:]
            cut = "[cut]" if len(old) > COMPACT_SIDE else ""
            new = ("[compacted %s %d bytes, %d lines; head: %s%s; tail: %s%s; recall lines <A> to <B> exactly: "
                   "sed -n '<A>,<B>p' .compact/%s]" % (sha, len(data), lines, head, cut, tail, cut, sha))
            if len(new.encode("utf-8")) >= len(data):
                return
            path = os.path.join(self.env["MATE_WORK"], ".compact", sha)
            try:
                with open(path, "rb") as handle:
                    existing = handle.read()
            except FileNotFoundError:
                existing = None
            except OSError:
                return
            if existing is not None and _sha_bytes(existing) != sha:
                return
            if existing is None:
                try:
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    with open(path, "wb") as handle:
                        handle.write(data)
                except OSError:
                    return
            messages[pick]["content"] = new
            self.compacted.add(pick)

    def run(self, messages):
        self.talk = messages
        while True:
            self.check_limits(True)
            if self.s["compact"] and self.calls:
                self._compact(messages)
            body = {"model": self.s["model"], "messages": messages,
                    "tools": _tools(self.s),
                    "max_tokens": self.s["answer_tokens"]}
            if self.s["extra"]:
                body.update(self.s["extra"])
            self.tape.put("request", body)
            self.calls += 1
            began = time.monotonic()
            try:
                try:
                    status, kind, text = (
                        _door(self.s, self.env, body, self.left(), "%d-%d" % (self.k, self.calls),
                              self.secret) if self.env.get("MATE_DOOR")
                        else _call(dict(self.s, frozen=lambda t=time.time(): _frozen(t)) if self.s["net_clock"]
                                   else self.s, self.key, body, self.left()))
                except End as end:
                    self.answered = False  # a call with no answer gave no numbers: the try's sums are null
                    self.tape.put("answer", {"body": None, "status": end.args[2] if len(end.args) > 2 else None,
                                             "seconds": round(time.monotonic() - began, 3), "tokens_in": None,
                                             "tokens_out": None, "error": end.args[1]})
                    raise
                choice, answer = _message(text) if status == 200 else (None, None)
                tin, tout = _usage(answer)
                self.tape.put("answer", {"body": text, "status": status, "seconds": round(time.monotonic() - began, 3),
                                         "tokens_in": tin, "tokens_out": tout})
                # the try's sums are over every 200 answer the tape shows, a bad one too, each count alone; an answer
                # of another status is billed nothing and leaves them as they are (P17 A.11)
                if status == 200:
                    self.uncounted += tin is None or tout is None
                    self.in_ok, self.out_ok = self.in_ok and tin is not None, self.out_ok and tout is not None
                    self.tin, self.tout = self.tin + (tin or 0), self.tout + (tout or 0)
                if status in (408, 429) or 500 <= status <= 599:
                    raise End("not now", "status %d" % status)
            except End as end:  # P13 9.1: a call that ended not now is sent again, at most twice, after 5 then 20
                wait = None if end.args[3:] else (5, 20, None)[self.resent]  # within --seconds, against --calls
                if end.args[0] != "not now" or wait is None or self.calls >= self.s["calls"] or self.left() <= wait:
                    raise  # no resend: the call's own end, not now at once when no room is left for one
                self.resent += 1
                time.sleep(wait)
                continue
            if status in (401, 403):  # P13 9.3: the endpoint refused the key, a question for the owner
                self.ask(REFUSED_KEY % (status, self.s["key_file"] or "a key file given to the arm as --key-file"))
            if status != 200:
                raise End("bad answer", "status %d" % status)
            if kind.split(";")[0].strip().lower() == "text/event-stream":
                raise End("bad answer", "a stream")
            if choice is None:
                raise End("bad answer", "no message of the form named")
            self.told = None if tin is None or tout is None else tin + tout
            self.hard_at = self.hard_at if self.told is None else (self.told, len(messages) + 1)  # P17 L.7
            self.since, self.resent = len(messages) + 1, 0  # after the answer's message, which completion_tokens count
            self.prompt = tin
            self.answer(messages, choice)

    def answer(self, messages, choice):
        message = choice["message"]
        content, calls = message["content"], message.get("tool_calls")
        role = message.get("role")  # no role, or a null one, is sent back as assistant
        back = {"role": "assistant" if role is None else role,  # then the reasoning it carried (P13 4.2), then content
                **{n: v for n, v in message.items() if n in REASONING and v not in (None, "")}, "content": content}
        if calls is not None:  # null is sent back as no key, as an answer that came without it
            back["tool_calls"] = calls
        messages.append(back)
        cut = choice.get("finish_reason") == "length"
        self.cuts += cut  # P13 5.3: counted, and the try goes on
        if calls:
            for call in calls:
                if not isinstance(call.get("id"), str):
                    raise End("bad answer", "a tool call with no id")
                if not _writable(_arguments(call)):
                    raise End("bad answer", "a call's arguments hold a text that cannot be written as UTF-8")
            self.pushed = 0
            for call in calls:
                before = self.solution()
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": self.tool(call, cut)})
                if self.solution() != before and self.holds():
                    raise End("done", "shown")
            return
        if cut:
            messages.append({"role": "user", "content": "[not ended] " + CUT_ANSWER % self.s["answer_tokens"]
                             + self.tail()})
            return
        text = (content or "").strip(WHITE)  # P3's white space, and no other
        first, _, rest = text.partition("\n")
        ends = [line.strip(WHITE + "*.`") for line in (first, text.rpartition("\n")[2])]  # P18 B.1
        first = first.rstrip(WHITE)
        if "DONE" in ends and first != "QUESTION":
            raise End("done", "the model's word")
        handed = NO_MOVE.replace(" or QUESTION", "") if self.s["prune"] else NO_MOVE  # line 7 not sent: no QUESTION
        if first == "QUESTION":
            question = rest.strip(WHITE)
            if 1 <= len(question) <= QUESTION_MOST:
                self.ask(question)
            handed = BAD_QUESTION + (", this one is %d" % len(question) if question else "")  # P13 10.3
        self.pushed += 1
        if self.pushed > self.s["pushes"]:
            raise End("no move", "answers with no move")
        messages.append({"role": "user", "content": handed + self.tail()})

    def ask(self, question):
        """Takes away whatever stands at work/QUESTION.md but a folder, never following a link, then writes the
        question, syncs the folder and ends the try `question`. A folder there ends the try `no question`."""
        path = os.path.join(self.env["MATE_WORK"], "QUESTION.md")
        try:
            try:
                mode = os.lstat(path).st_mode
            except FileNotFoundError:
                mode = None
            if mode is not None and stat.S_ISDIR(mode):
                raise End("no question", "a folder stands at work/QUESTION.md")
            if mode is not None:
                os.unlink(path)  # a plain file, a link, a named pipe or a socket: taken away, never followed
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            try:
                data = question.encode("utf-8")
                while data:
                    data = data[os.write(fd, data):]
                os.fsync(fd)
            finally:
                os.close(fd)
            _sync_dir(self.env["MATE_WORK"])
        except (OSError, ValueError) as error:  # the one attempt failed, for whatever reason
            raise End("no question", "the question cannot be written: %s" % error)
        raise End("question", "a question for the owner")

    def solution(self):
        """P18 B.6: the text of work/solution.py, None when no plain file is there or stop_shown is off."""
        return _plain_text(os.path.join(self.env["MATE_WORK"], "solution.py")) if self.s["stop_shown"] else None

    def holds(self):
        """P18 B.6: True when work/solution.py holds every example the task shows, by the ladder's own runner."""
        if not os.path.isfile(SHOWN_RUN):  # mate puts it there only when the task shows an example
            return False
        token = os.urandom(16).hex()
        _hold(0)
        out = _run_line("", os.path.dirname(SHOWN_RUN), min(SHOWN_SECONDS, self.left()), self.env, argv=[
            "python3", "-I", "-B", SHOWN_RUN, token], keep=True)[0]
        _hold(None)
        said = [line for line in "".join(out.parts).splitlines() if line.startswith(token)]
        results = json.loads(said[-1][len(token):])["results"] if said else []  # none when the file does not load
        return bool(results) and all(result["ok"] for result in results)

    def tool(self, call, cut):
        if cut:
            return NOT_ARRIVED % ("was cut at the %d token limit" % self.s["answer_tokens"]) + self.tail()
        function = call.get("function")
        name = function.get("name") if isinstance(function, dict) else None
        if name != "shell":
            return "[not run] there is one tool, shell" + self.tail()
        arguments = _arguments(call)
        if not isinstance(arguments, dict) or not isinstance(arguments.get("command"), str):
            return NOT_ARRIVED % "could not be read" + self.tail()
        command = arguments["command"]
        door = _door_bytes(command)
        if door > LINE_MOST:  # P13 10.2: not asked and not run, in a room and outside one
            return LONG_LINE % (len(command.encode("utf-8")), door) + self.tail()
        if self.s["loop_stop"]:  # P17 E.3: the third exact repeat of an earlier command ends the try
            self.repeats += command in self.seen
            self.seen.add(command)
            if self.repeats >= 3:
                self.looped = True
                raise End("limit", "loop: the third exact repeat of an earlier command")
        if self.s["steps"] and "next" in arguments:
            return self._tool_steps(command, arguments)
        timeout = arguments.get("timeout") if self.s["line_timeout"] else None  # P17 L.3
        self.timed = self.timed or "timeout" in arguments and self.s["line_timeout"]
        if timeout is not None and (type(timeout) is not int or not 1 <= timeout <= 3600):
            return NOT_RUN_TIMEOUT + self.tail()
        return self.line(command, timeout=timeout)

    def _tool_steps(self, command, arguments):
        command_i = self.lines + 1
        reply = self.line(command, tail=False)
        try:
            taken = self.steps_mod.parse_next(arguments["next"], self.cfg, self.s["steps_write"])
        except self.steps_mod.NotTaken as why:
            return reply + "\n[next not taken: %s]" % why + self.tail()
        if self.last is None or not self.steps_mod.saving_ok(self.cfg, self.prompt):
            return reply + self.tail()
        plan_sha = self.steps_mod.sha(arguments["next"])
        todo = list(range(len(taken)))
        exit_code, output = self.last
        while todo:
            pos, why = self.steps_mod.next_step([taken[i] for i in todo], exit_code, output)
            if pos is None:
                reply += "\n[next not taken: %s]" % why
                break
            if self.step_count >= self.steps_mod.MAX_TRY_STEPS:
                reply += "\n[next not taken: %s]" % self.steps_mod.TRY_FULL
                break
            index = todo.pop(pos)
            self.step_count += 1
            step = dict(taken[index], plan_sha=plan_sha, n=self.step_count,
                        skipped_call=self.calls + 1)
            text = self.line(step["command"], tail=False, step=step)
            if self.in_place:
                reply += "\n" + text
                exit_code, output = None, ""
            elif self.last is None:  # wall refused the step: no [step] block, and the loop stops
                reply += "\n" + text
                break
            else:
                reply += "\n[step %d]\n%s" % (self.step_count, text)
                exit_code, output = self.last
        if len(reply) > SHOWN:
            path = os.path.join(self.folder, "line-%d-%d.txt" % (self.k, command_i))
            with _machine():
                _keep_output(path, reply.encode("utf-8")[:KEPT])
            reply = _cut_reply(reply, path)
        return reply + self.tail()

    def _ask(self, text, record):
        try:
            asked = subprocess.run([sys.executable, self.env["MATE_PY"], "wall", "ask", "shell", text],
                                   cwd=self.env["MATE_WORK"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, timeout=max(self.left(), 0.001), env=self.env)
        except subprocess.TimeoutExpired:
            self.tape.put("line", record)
            raise End("limit", "seconds ran out while the walls were asked")
        except (OSError, ValueError):
            self.tape.put("line", record)
            raise End("no wall answer", "mate cannot be started")
        record["asked"] = asked.returncode if asked.returncode >= 0 else None  # killed by a signal: it gave none
        refusal = asked.stderr.decode("utf-8", "replace")
        if asked.returncode == 2:
            record["refusal"] = refusal
            self.tape.put("line", record)
            return refusal
        if asked.returncode != 0:
            record["refusal"] = refusal or None
            self.tape.put("line", record)
            raise End("no wall answer", "mate wall ask shell exited %d" % asked.returncode)
        return None

    def line(self, text, tail=True, step=None, timeout=None):
        self.check_limits(False)
        self.lines += 1
        self.last, self.in_place = None, False
        record = {"i": self.lines, "text": text, "asked": None, "refusal": None, "exit": None, "signal": None,
                  "killed": False, "seconds": 0, "chars": 0, "file": None}  # as it stands for a line not run
        if self.s["steps"]:
            record["step"] = step["n"] if step is not None else None
        landed = None
        if step is not None and step["write"]:
            refusal = self._ask(step["landed"], record)
            if refusal is not None:
                return refusal.rstrip("\n")
            try:
                self.check_limits(False)
            except End:
                self.tape.put("line", record)
                raise
            left = self.left()
            _hold(0)
            _, lcode, _, _ = _run_line(
                step["landed"], self.env["MATE_WORK"], min(self.s["line_seconds"], left),
                self.env, argv=step["landed_argv"])
            _hold(None)
            if lcode == 0:
                record["out_sha"], record["out_bytes"] = self.steps_mod.EMPTY_SHA, 0
                self.tape.put("line", record)
                receipt = self.steps_mod.make_receipt(
                    step["plan_sha"], step["n"], text, step["guard_json"], 0, None,
                    self.steps_mod.EMPTY_SHA, 0, step["skipped_call"])
                _log_step(receipt, self.secret)
                self.in_place = True
                reply = "[step %d already in place]" % step["n"]
                return reply + (self.tail() if tail else "")
            landed = lcode if lcode is not None and lcode >= 0 else None
        refusal = self._ask(text, record)
        if refusal is not None:
            if step is not None:
                return refusal.rstrip("\n")
            return "[not run] " + refusal.rstrip("\n") + (self.tail() if tail else "")
        try:
            self.check_limits(False)
        except End:
            self.tape.put("line", record)  # asked and not run: it still has its line
            raise
        left = self.left()
        own = timeout or self.s["line_seconds"]  # P17 L.3: a given timeout in place of line_seconds
        limit = min(own, left)
        _hold(0)  # P13 11.1: from its run to its line a signal kills the line, and the arm ends once its line stands
        self.tape.put("run", {"i": self.lines, "text": text})  # the line a cut-off line of the next try's hint names
        shown = 4000 if step is not None else self.s["shown"]  # P17 L.4
        sliced = self.s["slice_tail"] and step is None
        half = shown // 3 if sliced else shown // 2
        try:
            out, code, killed, seconds = _run_line(
                text, self.env["MATE_WORK"], limit, self.env,
                argv=step["argv"] if step is not None else None,
                keep=bool(self.s["steps"]), shown=shown, half=half, side=shown - half + 1 if sliced else None,
                bars=self.s["bars"])
        except Failed as failed:  # the machine failed: the line has its line, not run or killed, then exit 9
            if len(failed.args) > 1:  # it had started: its group was killed
                record.update({"killed": True, "seconds": round(failed.args[2], 3), "chars": failed.args[1].chars})
            self.tape.put("line", record)
            raise Failed(failed.args[0])
        if SIGNAL[0]:  # a signal killed its group: its line is that of a line the failed machine killed (P6 line 99)
            code, killed = None, True
        path = os.path.join(self.folder, "line-%d-%d.txt" % (self.k, self.lines))
        reply, chars, kept = _reply_output(out, code, killed, own, path, half, sliced, self.s["keep_jobs"])
        self.kept_jobs, self.barred = self.kept_jobs or out.left, self.barred or out.changed  # P17 L.1, L.5
        self.sliced = self.sliced or sliced and kept is not None  # P17 L.4
        failed = None
        if kept is not None:
            try:
                _keep_output(path, out.head)
            except OSError as error:  # taking away what stood there, or writing the file, failed: the machine failed
                failed, kept = str(error), None
        record.update({"exit": code if code is not None and code >= 0 else None,
                       "signal": -code if code is not None and code < 0 else None, "killed": killed,
                       "seconds": round(seconds, 3), "chars": chars, "file": kept})
        if step is not None:
            out_sha, out_bytes = _sha_bytes(out.head), len(out.head)
            record["out_sha"], record["out_bytes"] = out_sha, out_bytes
        self.tape.put("line", record)  # the line has its line on the tape, with file null when the file failed
        _hold(None)  # a signal that came while the line was in hand ends the arm here: exit 9, and no end
        if failed is not None:
            raise Failed(failed)
        if step is not None:
            receipt = self.steps_mod.make_receipt(
                step["plan_sha"], step["n"], text, step["guard_json"], landed,
                record["exit"], out_sha, out_bytes, step["skipped_call"])
            _log_step(receipt, self.secret)
        if out.parts is not None:
            self.last = (record["exit"], "".join(out.parts))
        if killed and left < own:
            raise End("limit", "seconds ran out while a line ran")
        return reply + (self.tail() if tail else "")


def _arguments(call):
    """A call's arguments as the JSON object its text holds, or None when they are no JSON text."""
    function = call.get("function")
    arguments = function.get("arguments") if isinstance(function, dict) else None
    try:
        return json.loads(arguments, parse_constant=_no_constant) if isinstance(arguments, str) else None
    except (ValueError, RecursionError):
        return None


def _bash_version():
    """The first line /bin/bash --version prints, for the settings line (line 105), never null. It leads a group of its
    own and is waited for until its own process ends, at most BASH_SECONDS, then killed with that group; a line it
    printed before stands. No line, because it cannot be started, ends printing nothing, or is killed before it
    printed one, is the machine failing (line 99): Failed, the tape left empty."""
    limit = time.monotonic() + BASH_SECONDS
    try:
        proc = subprocess.Popen(["/bin/bash", "--version"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as error:
        raise Failed(_said(error))
    first, live, late = b"", True, False

    def take():  # the first line is kept, up to BASH_KEPT bytes; the rest is read and let go
        nonlocal first, live
        chunk = os.read(pipe, 65536)
        live = bool(chunk)
        if b"\n" not in first and len(first) < BASH_KEPT:
            first = (first + chunk)[:BASH_KEPT]
        return len(chunk)

    try:
        with _machine(), proc.stdout:
            pipe = proc.stdout.fileno()
            while proc.poll() is None:
                left = limit - time.monotonic()
                if left <= 0:
                    late = True
                    break
                if not live:  # it closed its output and runs on
                    try:
                        proc.wait(min(left, 0.05))
                    except subprocess.TimeoutExpired:
                        pass
                elif select.select([pipe], [], [], min(left, 0.05))[0]:
                    take()
            if late:
                _bash_kill(proc)
            drained = 0  # what stood in the pipe at its end; another process holding the output is not waited for
            while live and drained < BASH_KEPT and select.select([pipe], [], [], 0)[0]:
                drained += take()
    finally:  # on every way out the version is ended: none runs on past the arm
        if proc.returncode is None:
            _bash_kill(proc)
    if not first:
        raise Failed("/bin/bash --version printed no line within %d seconds and was killed with its group"
                     % BASH_SECONDS if late else "/bin/bash --version ended printing nothing")
    return first.split(b"\n", 1)[0].decode("utf-8", "replace")


def _bash_kill(proc):
    """Kill /bin/bash --version with its group, while it is the arm's own child not yet reaped, then reap it."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait()


def _prefix(settings, k):
    """The system message for try k, and the switches of part E that took a line out of it (P17 E.1, table T): the
    built-in prefix, or the page, with line 2 and line 7 out under `prune`, line 4 out under `no_line4` and line 5 out
    of try 1 under `try1_lines`. Line 3 is out under `drop_line3`, and names the step cut under `steps`. The page's
    QUESTION line follows line 7."""
    lines = LINES[:2] + [LINE3_STEPS if settings["steps"] else LINES[2]] + LINES[3:]
    if settings["drop_line3"]:
        lines.pop(2)
    if settings["page"] is not None:
        lines = _page_text().split("\n")
    gone = {LINES[1]: "prune", LINES[6]: "prune", PAGE_QUESTION: "prune", LINES[3]: "no_line4",
            LINES[4]: "try1_lines"}
    out = [line for line in lines if not (line in gone and settings[gone[line]] and (line != LINES[4] or k == 1))]
    fired = {gone[line] for line in set(lines) - set(out)} | ({"prune"} if settings["prune"] else set())
    added = [] if settings["page"] is not None else [  # P17 L.6: after the last built-in line, never with a page
        (FACTS, "facts_line")] * settings["facts_line"] + [(SERVER, "server_line")] * (
        settings["server_line"] and settings["keep_jobs"])
    return "\n".join(out + [line for line, _ in added]), sorted(fired) + [name for _, name in added]


def _tools(s):
    """The tool as sent: P17 L.3 adds table T's sentence to its description and, with line_timeout, `timeout`."""
    tools = STEPS_TOOL if s["steps"] else TOOLS
    if not (s["limit_named"] or s["line_timeout"]):
        return tools
    function = json.loads(json.dumps(tools[0]["function"]))
    if s["limit_named"]:
        function["description"] += " A command is stopped after %d seconds%s." % (
            s["line_seconds"], " unless you pass timeout (seconds)" if s["line_timeout"] else "")
    if s["line_timeout"]:
        function["parameters"]["properties"]["timeout"] = {"type": "integer"}
    return [{"type": "function", "function": function}]


def _arm_sha():
    with open(os.path.abspath(__file__), "rb") as handle:
        return _sha_bytes(handle.read())


def main(args):
    raw = sys.stdin.buffer.readline() if sys.stdin is not None else b""
    secret = raw.rstrip(b"\n").decode("ascii", "replace")
    os.close(0)
    settings = _options(args)
    KEEP[0] = settings["keep_jobs"]
    steps_mod, cfg = _load_steps(settings)
    control = [_json({name: value}) for name, value in (settings["extra"] or {}).items() if name in THINKING]
    if len(control) > 1 or (control and len(control[0]) > 200):  # P13 4.3: one thinking control, at most 200
        raise Refused("--extra holds more than one thinking control, or one over 200 characters as compact JSON",
                      "give at most one of %s, of at most 200 characters" % ", ".join(THINKING))
    k = _variables()
    env = os.environ
    lines = {"PATH": env.get("PATH") or "/usr/local/bin:/usr/bin:/bin"}  # P13 6.2: a line gets these, and no other
    lines.update((name, env[name]) for name in LISTED[1:] if env.get(name))  # MATE_DOOR in a room, in P11's list
    if settings["key_file"] is not None and env.get("MATE_DOOR"):  # P6:34: the door carries the call
        raise Refused("--key-file is given while MATE_DOOR is set", "give no --key-file in a room")
    key = _key(settings["key_file"], env["MATE_JOB_DIR"])
    prefix, fired = _prefix(settings, k)
    messages = _first_messages(env["MATE_JOB_DIR"], k, env["MATE_HINT"], prefix)
    folder, path = _arm_folder(env["MATE_JOB_DIR"], k)
    with _machine():
        made = _make_folder(folder)
    try:
        tape = Tape(path)
    except FileExistsError:  # line 34: that tape and arm/ stay; arm/ goes only when this arm made it and it is empty
        if made:
            try:
                os.rmdir(folder)
            except OSError:
                pass
        raise _tape_stands(k, path)
    with _machine():  # line 99: the tape is made first, so a machine failure before its first line leaves it empty
        arm_sha = _arm_sha()
    prefix_sha = _sha_bytes(prefix.encode("utf-8"))
    shown = dict(settings)
    if not settings["steps"]:
        shown.pop("steps", None)
        shown.pop("steps_write", None)
    for name in PART_L:  # P17 L: a setting as its default is not on the tape, which stays as p17-12 wrote it
        if shown[name] == next(d for f, d, _, _ in OPTIONS.values() if f == name):
            shown.pop(name)
    shown.update({"key": key is not None, "job": env["MATE_JOB"], "try": k, "bash": _bash_version(),
                  "arm_sha": arm_sha, "prefix_sha": prefix_sha})
    tape.put("settings", shown)
    arm = Arm(settings, key, k, lines, tape, folder, secret, cfg, steps_mod)
    try:
        arm.run(messages)
    except End as end:
        ended, why = end.args[0], end.args[1].split(":")[0]  # P18 B.4: a limit of no other name is the seconds
    why = why if why in ("calls", "context", "loop", "shown", "tokens") else "seconds" if ended == "limit" else None
    code = EXITS[ended]
    seconds = round(min(_now(), settings["seconds"]) if ended == "limit" else _now(), 3)  # P17 A.9
    tin, tout = arm.sums()
    fired += ["compact"] * bool(arm.compacted) + ["loop_stop"] * arm.looped + ["token_cap"] * (why == "tokens")
    fired += [name for name, on in (("keep_jobs", arm.kept_jobs), ("limit_named", settings["limit_named"]), (
        "line_timeout", arm.timed), ("slice_tail", arm.sliced), ("bars", arm.barred), ("hard_tokens", arm.hard), (
            "stop_shown", why == "shown")) if on]
    end = {"ended": ended, "exit": code, "calls": arm.calls, "cuts": arm.cuts, "tokens_in": tin, "tokens_out": tout,
           "tokens_uncounted": arm.uncounted, "seconds": seconds, "why": why, "fired": fired}
    _hold(0)  # the end is written: a signal from here leaves the end and the exit it names as they are
    tape.put("end", end)
    tape.close()
    data = {"k": k, "ended": ended, "exit": code, "calls": arm.calls, "cuts": arm.cuts, "tokens_in": tin,
            "tokens_out": tout, "thinking_control": control[0] if control and arm.calls else None,
            "seconds": seconds, "model": settings["model"], "url": settings["url"], "arm_sha": arm_sha,
            "prefix_sha": prefix_sha, "tape": "arm/tape-%d.jsonl" % k, "tape_sha": tape.sha(), "why": why,
            "tokens_uncounted": arm.uncounted, "fired": fired}
    try:
        logged = subprocess.run([sys.executable, env["MATE_PY"], "log", "arm.end", "--job", env["MATE_JOB"],
                                 "--data", _json(data)],
                                input=(secret + "\n").encode() if secret else b"",
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except (OSError, ValueError) as error:
        sys.stderr.write("mate log arm.end could not be started: %s\n" % error)
        return code
    if logged.returncode != 0:
        sys.stderr.write(logged.stderr.decode("utf-8", "replace"))
        sys.stderr.flush()
    return code


if __name__ == "__main__":
    try:
        for name in (signal.SIGINT, signal.SIGTERM):  # P13 11.1, 11.2: each ends the arm as _hold says
            signal.signal(name, lambda number, frame: _hold(SIGNAL[1], number))
        sys.exit(main(sys.argv[1:]))
    except Refused as refused:
        sys.stderr.write("refused: %s. Do: %s\n" % refused.args)
        sys.exit(2)
    except Failed as failed:
        sys.stderr.write("failed: %s\n" % failed.args[0])
        sys.exit(9)
    except MemoryError as error:  # memory ran out: the machine failed
        sys.stderr.write("failed: %s\n" % _said(error))
        sys.exit(9)
    except Exception as error:  # what no page names: the arm crashed, exit 1, one line and no traceback
        sys.stderr.write("crashed: %s: %s\n" % (type(error).__name__, error))
        sys.exit(1)
