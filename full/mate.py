#!/usr/bin/env python3
"""mate: an append only record of events in one file, safe under many writers and crashes.
Piece 1: init, log, show, verify. Piece 2: jobs with sealed checks, mate job new, list, show and mate check.
Piece 3: the owner's messages kept whole and his asks tied to his words, mate hear, heard, ask and asks.
Piece 4: walls, small programs that can refuse a command and name the road, mate wall, allow, start, handover.
Piece 5: the runner, mate run, spawn and keep, mate job give and stop: a job is tried until its check passes.
Piece 7: attention, mate next, seen, board, brief, put and answer: what waits, computed from the record.
Piece 9: mate page, the page of the first mate, printed from the program's own table and the home's walls.
Later pieces add to COMMANDS and record events through append()."""
import builtins
import collections
import contextlib
import datetime
import fcntl
import hashlib
import io
import itertools
import json
import math
import os
import re
import runpy
import select
import shlex
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import termios
import time
import unicodedata

RECORD, TORN, LOCK = "record.jsonl", "torn", "lock"
KEYS = ("n", "t", "kind", "job", "by", "data", "prev")
ZERO = "0" * 64
MAX_LINE = 65536
CHUNK = 65536
COMPACT = (",", ":")
KIND_RE = re.compile(r"[a-z][a-z0-9]*(\.[a-z0-9]+)*")
JOB_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
BY_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,39}")
KEY_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
HASH_RE = re.compile(r"[0-9a-f]{64}")
TIME_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z")
WHOLE_RE = re.compile(r"[0-9]+")
EXPECT_RE = re.compile(r"([0-9]+):([0-9a-f]{12,64})")
if hasattr(sys, "set_int_max_str_digits"):
    sys.set_int_max_str_digits(0)  # numbers of any length, the same on every Python version


class Refused(Exception):
    """Wrong use: exit 2 with the one line `refused: <why>. Do: <what to do instead>`."""


def _q(value):
    return json.dumps(value, ensure_ascii=False)


def _sha(line):
    return hashlib.sha256(line).hexdigest()


def _whole(opts, name):
    """The option's value as a whole number of 0 or more, or None when it was not given."""
    if name not in opts:
        return None
    if not WHOLE_RE.fullmatch(opts[name]):
        raise Refused("%s takes a whole number of 0 or more, not %s" % (name, _q(opts[name])),
                      "give %s a number like 5" % name)
    return int(opts[name])


FORMS = {
    "n": lambda v: type(v) is int,  # not bool, not float
    "t": lambda v: isinstance(v, str) and TIME_RE.fullmatch(v) is not None,
    "kind": lambda v: isinstance(v, str) and len(v) <= 40 and KIND_RE.fullmatch(v) is not None,
    "job": lambda v: v is None or (isinstance(v, str) and JOB_RE.fullmatch(v) is not None),
    "by": lambda v: isinstance(v, str) and BY_RE.fullmatch(v) is not None,
    "data": lambda v: isinstance(v, dict),
    "prev": lambda v: isinstance(v, str) and HASH_RE.fullmatch(v) is not None,
}
NAME = "lowercase letters, digits, dots, dashes and underscores, at most "
HINTS = {"kind": ("lowercase words joined by dots, at most 40 characters", "give a kind like build.done"),
         "job": (NAME + "64", "give a job like fix-42"),
         "by": (NAME + "40", "give --by or MATE_BY a name like worker-1"),
         "data": ("a JSON object", "give the data as an object")}


class _Object(dict):
    """A JSON object that knows whether one of its keys was repeated."""

    def __init__(self, pairs):
        super().__init__(pairs)
        self.repeated = len(self) != len(pairs)


def _no_constant(name):
    raise ValueError("%s is not JSON" % name)


def parse(line):
    """Check one line (bytes, no newline): (event, None) when well formed, else (None, reason)."""
    try:
        ev = json.loads(line.decode("utf-8"), object_pairs_hook=_Object, parse_constant=_no_constant)
    except (ValueError, RecursionError):
        return None, "not json"
    if not isinstance(ev, _Object) or ev.repeated or tuple(ev) != KEYS:
        return None, "wrong keys"
    for key in KEYS:
        if not FORMS[key](ev[key]):
            return None, "bad " + key
    if ev["kind"] == "watch.end":
        ev.line = line  # P8 holds the writing of its seconds to a form, and the value alone does not keep it
    return ev, None


def _written(line):
    """The data of a line with each number that is not whole kept as the text it is written as."""
    return json.loads(line.decode("utf-8"), object_pairs_hook=_Object, parse_float=_SideRaw,
                      parse_constant=_no_constant)["data"]


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _line(n, now, kind, job, by, data, prev):
    """The event as record bytes with its newline; refuses what cannot be written or is too long."""
    t = now.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (now.microsecond // 1000)
    ev = dict(zip(KEYS, (n, t, kind, job, by, data, prev)))
    try:
        line = (json.dumps(ev, ensure_ascii=False, separators=COMPACT, allow_nan=False) + "\n").encode("utf-8")
    except ValueError:  # also catches UnicodeEncodeError
        raise Refused("the event holds text that is not valid UTF-8 or a number JSON cannot hold",
                      "log valid text and finite numbers") from None
    if len(line) > MAX_LINE:
        raise Refused("the event would be %d bytes, over the limit of %d" % (len(line), MAX_LINE),
                      "put the content in a file and log the path")
    return line


def _sync(fd):
    try:
        fcntl.fcntl(fd, fcntl.F_FULLFSYNC)  # on macOS plain fsync stops at the drive's cache
    except (AttributeError, OSError):
        os.fsync(fd)


def _sync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        _sync(fd)
    finally:
        os.close(fd)


def _write_at(fd, data, offset):
    """Write all of data at offset, then sync. Never O_APPEND: on Linux it makes pwrite ignore the offset."""
    done = 0
    while done < len(data):
        done += os.pwrite(fd, data[done:], offset + done)
    _sync(fd)


_HELD = {}  # home: the fd of the record lock this process holds for a while, taken by _locked


@contextlib.contextmanager
def _locked(home):
    """Hold the record lock across several reads and appends of this process; inside it _lock takes nothing anew."""
    fd = _lock(home)
    _HELD[home] = fd
    try:
        yield
    finally:
        del _HELD[home]
        os.close(fd)


def _lock(home, shared=False):
    """Take the record lock, a lock of the home folder itself, and return its fd; the kernel drops it when the
    process dies. The file lock is only its mark (P1): a hand that removes it lets no second writer in, and no step
    of a writer opens it. Inside _locked a writer gets a second fd of the lock already held, and a reader None: no
    lock of this process waits on its own."""
    if home in _HELD:
        return None if shared else os.dup(_HELD[home])
    fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY)
    fcntl.flock(fd, fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
    return fd


def _mark(home):
    """Make the file lock again, empty and mode 0600 whatever the umask, when it is missing: by a command that
    writes an event, under the lock and once its line is known to fit (P1). show and verify never make it."""
    try:
        fd = os.open(os.path.join(home, LOCK), os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        return
    try:
        os.fchmod(fd, 0o600)
    finally:
        os.close(fd)


def _back(fd, size):
    """Walk file[0:size] backwards: first yield (offset, bytes after the last newline), which may
    be empty, then (offset, line without its newline) for each complete line, last line first."""
    buf, pos = b"", size  # buf holds the unread part of file[pos:]
    while True:
        j = buf.rfind(b"\n")
        if j < 0 and pos > 0:
            k = min(CHUNK, pos)
            pos -= k
            buf = os.pread(fd, k, pos) + buf
            continue
        yield pos + j + 1, buf[j + 1:]
        if j < 0:
            return
        buf = buf[:j]


def _forward(fd, end):
    """Yield each line of file[0:end] without its newline, first line first; end follows a newline."""
    with open(fd, "rb", closefd=False) as f:
        for raw in f:
            end -= len(raw)
            if end < 0:
                return
            yield raw[:-1]


def _tail(fd, size):
    """Return (offset just after the last well formed line, that line or None).
    Everything from the offset on is fragment and junk."""
    back = _back(fd, size)
    end = size - len(next(back)[1])
    for start, line in back:
        if parse(line)[0]:
            return end, line
        end = start
    return end, None


def _snapshot(home):
    """Open the record for reading and return (fd, end, bytes from end on), end as in _tail.
    Writers never change the bytes before end, so they can be read after the lock is let go."""
    fd = os.open(os.path.join(home, RECORD), os.O_RDONLY | os.O_NOFOLLOW)
    lock = _lock(home, shared=True)
    try:
        size = os.fstat(fd).st_size
        end = _tail(fd, size)[0]
        return fd, end, os.pread(fd, size - end, end)
    finally:
        if lock is not None:
            os.close(lock)


def _set_aside(home, stem, data):
    """Write data to a new file torn/<stem>.frag, then <stem>-2.frag and so on when the name is
    taken, never over an existing file. Return the name, once file and folder are on disk."""
    if _mkdir(os.path.join(home, TORN)):
        _sync_dir(home)
    folder = os.open(os.path.join(home, TORN), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for i in itertools.count(1):
            name = stem + ("-%d" % i if i > 1 else "") + ".frag"
            try:
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=folder)
                os.fchmod(fd, 0o600)
                break
            except FileExistsError:
                pass
        try:
            _write_at(fd, data, 0)
        finally:
            os.close(fd)
        _sync(folder)
    finally:
        os.close(folder)
    return name


def _ready(kind, job, by, data):
    """Refuse an event that cannot be written, before anything is touched."""
    for key, value in (("kind", kind), ("job", job), ("by", by), ("data", data)):
        if not FORMS[key](value):
            raise Refused("%s %s is not %s" % (key, _q(value), HINTS[key][0]), HINTS[key][1])
    _line(1, _now(), kind, job, by, data, ZERO)


def append(home, kind, job=None, by="mate", data=None, before=None):
    """Append one event to the record of `home` and return its n.
    Bad input is refused before anything is written. A bad tail is set aside first.
    With before, before(n) is called under the lock once the event's n is known and returns its data.
    The signal mate job stop sends waits until the line is whole, so a runner never leaves half an event."""
    old = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
    try:
        return _append(home, kind, job, by, data, before)
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, old)


def _append(home, kind, job, by, data, before):
    data = {} if data is None else data
    rec = os.open(os.path.join(home, RECORD), os.O_RDWR | os.O_NOFOLLOW)
    lock = None
    try:  # a missing file lock is made again only once the line is known to fit: a refused line makes none (P1)
        lock = _lock(home)
        size = os.fstat(rec).st_size
        end, last = _tail(rec, size)
        n, prev = (parse(last)[0]["n"], _sha(last)) if last is not None else (0, ZERO)
        now = _now()
        if end < size:
            _line(n + 2, now, kind, job, by, data, ZERO)  # the exact size check, before the tail is touched
            _mark(home)
            stem = "%s-%d" % (now.strftime("%Y%m%dT%H%M%SZ"), n + 1)
            name = _set_aside(home, stem, os.pread(rec, size - end, end))
            repair = _line(n + 1, now, "record.repair", None, "mate", {"bytes": size - end, "file": name}, prev)
            # The repair event goes over the start of the bad tail, so no byte leaves the record before
            # the event naming where it went is on disk. A crash here leaves an ordinary bad tail.
            _write_at(rec, repair, end)
            end += len(repair)
            if end < size:
                os.ftruncate(rec, end)
                _sync(rec)
            n, prev = n + 1, _sha(repair[:-1])
        if before is not None:
            data = before(n + 1)
        line = _line(n + 1, now, kind, job, by, data, prev)
        _mark(home)
        _write_at(rec, line, end)
        return n + 1
    finally:
        os.close(rec)
        if lock is not None:
            os.close(lock)


def _opts(args, valued=(), flags=(), stop=False, many=()):
    """Split arguments into options and plain words; refuse unknown or repeated options.
    With stop, the words are all the arguments from the first plain word on. Options in many may be
    given again and again: their (name, value) pairs are kept in the order given under opts["many"]."""
    opts, words, i = {}, [], 0
    while i < len(args):
        arg = args[i]
        i += 1
        if len(arg) < 2 or not arg.startswith("-"):
            if stop:
                return opts, args[i - 1:]
            words.append(arg)
            continue
        if arg in flags:
            value = True
        elif arg in valued or arg in many:
            if i == len(args):
                raise Refused("%s needs a value" % arg, "give it as %s VALUE" % arg)
            value, i = args[i], i + 1
        else:
            known = ", ".join(valued + flags + many)
            raise Refused("unknown option %s" % _q(arg), "use only " + known if known else "give no options")
        if arg in many:
            opts.setdefault("many", []).append((arg, value))
            continue
        if arg in opts:
            raise Refused("%s given twice" % arg, "give %s once" % arg)
        opts[arg] = value
    return opts, words


def _no_words(command, words):
    if words:
        raise Refused("mate %s takes no plain words, got %s" % (command, _q(words[0])),
                      "give only the options of mate %s" % command)


def _check_parts(home):
    """Refuse when record.jsonl, lock or torn is a link or anything but a regular file or a real folder."""
    for name, ok, what in ((RECORD, stat.S_ISREG, "a regular file"), (LOCK, stat.S_ISREG, "a regular file"),
                           (TORN, stat.S_ISDIR, "a real folder")):
        path = os.path.join(home, name)
        try:
            mode = os.lstat(path).st_mode
        except FileNotFoundError:
            continue
        if not ok(mode):
            raise Refused("%s is not %s" % (_q(path), what), "move it out of the home, then run mate init")


def cmd_init(home, args):
    _no_words("init", _opts(args)[1])
    parent = os.path.dirname(home)
    if os.path.isdir(home):
        _check_parts(home)
    elif os.path.lexists(home):
        raise Refused("%s exists but is not a folder" % _q(home), "remove it or choose another --home")
    elif not os.path.isdir(parent):
        raise Refused("%s, the folder above the home, is missing or not a folder" % _q(parent),
                      "create it first, mate init makes one folder and not a path")
    if _mkdir(home):
        _sync_dir(parent)
    made = [_mkdir(os.path.join(home, TORN)), _touch(os.path.join(home, RECORD)),
            _touch(os.path.join(home, LOCK))]
    if any(made):
        _sync_dir(home)  # the new names reach the disk; the files themselves are empty
    _say("ready: ", _Name(home))  # the name's bytes as the system gave them (P1)


def _touch(path):
    """Create an empty file with mode 0600 whatever the umask; False when the name is already taken."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    os.fchmod(fd, 0o600)
    os.close(fd)
    return True


def _mkdir(path):
    """Make a folder with mode 0700; False when it is already there."""
    try:
        os.mkdir(path, 0o700)
    except FileExistsError:
        return False
    os.chmod(path, 0o700)  # mkdir applies the umask
    return True


def _no_repeats(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise Refused("key %s given twice in --data" % _q(key), "give each key once")
        obj[key] = value
    return obj


def cmd_log(home, args):
    opts, words = _opts(args, ("--job", "--by", "--data"))
    if not words:
        raise Refused("no kind given", "run mate log KIND [key=value ...]")
    if words[0] in WRITTEN:
        raise Refused("kind %s is not mate log's to write" % words[0],
                      "%s is written only by %s; log another kind" % (words[0], WRITTEN[words[0]]))
    data = {}
    if "--data" in opts:
        try:
            data = json.loads(opts["--data"], object_pairs_hook=_no_repeats, parse_constant=_no_constant)
        except (ValueError, RecursionError):
            data = None
        if not isinstance(data, dict):
            raise Refused("--data is not a JSON object", "give --data an object like {\"key\":\"value\"}")
    for pair in words[1:]:
        key, eq, value = pair.partition("=")
        if not eq or not KEY_RE.fullmatch(key):
            raise Refused("%s is not key=value with a key like name_1" % _q(pair), "write each pair as key=value")
        if key in data:
            raise Refused("key %s given twice" % _q(key), "give each key once")
        data[key] = value
    by = opts.get("--by", os.environ.get("MATE_BY") or "mate")
    _guard(home, ["log"] + args, by, words[0], opts.get("--job"), data)
    print("n=%d" % append(home, words[0], opts.get("--job"), by, data))


def cmd_show(home, args):
    opts, words = _opts(args, ("--job", "--kind", "--since", "--last"), ("--json",))
    _no_words("show", words)
    since, last = _whole(opts, "--since"), _whole(opts, "--last")
    job, kind = opts.get("--job"), opts.get("--kind")

    def matching(lines):  # only well formed lines are events; others are never shown
        for line in lines:
            ev = parse(line)[0]
            if ev and (job is None or ev["job"] == job) and (since is None or ev["n"] > since) and (
                    kind is None or ev["kind"] == kind or (kind.endswith(".") and ev["kind"].startswith(kind))):
                yield line, ev

    fd, end, _ = _snapshot(home)
    try:
        if last is None:
            rows = matching(_forward(fd, end))
        else:
            back = _back(fd, end)
            next(back)  # file[end-1] is a newline, so this is empty
            rows = list(itertools.islice(matching(line for _, line in back), last))[::-1]
        out = sys.stdout.buffer
        for line, ev in rows:
            if "--json" in opts:
                out.write(line + b"\n")
            else:
                fields = (str(ev["n"]), ev["t"], ev["kind"], ev["job"] or "-", ev["by"],
                          json.dumps(ev["data"], ensure_ascii=False, separators=COMPACT))
                out.write(("\t".join(fields) + "\n").encode("utf-8", "backslashreplace"))
    finally:
        os.close(fd)


def cmd_verify(home, args):
    opts, words = _opts(args, ("--expect",))
    _no_words("verify", words)
    expect = None
    if "--expect" in opts:
        m = EXPECT_RE.fullmatch(opts["--expect"])
        if not m or int(m.group(1)) < 1:
            raise Refused("--expect %s is not N:HEX with N a line number from 1 and HEX 12 to 64 lowercase hex"
                          % _q(opts["--expect"]), "give it as N:HEX, like 42:0123456789ab")
        expect = (int(m.group(1)), m.group(2))
    fd, end, tail = _snapshot(home)
    *junk, fragment = tail.split(b"\n")
    count, last_n, head, held = 0, 0, ZERO, None
    try:
        for line in itertools.chain(_forward(fd, end), junk):
            count += 1
            ev, why = parse(line)
            if ev and ev["n"] != last_n + 1:
                why = "n is %d, expected %d" % (ev["n"], last_n + 1)
            elif ev and ev["prev"] != head:
                why = "prev does not match"
            if why:
                print("broken at line %d: %s" % (count, why))
                return 1
            last_n, head = ev["n"], _sha(line)
            if expect and count == expect[0]:
                held = head
    finally:
        os.close(fd)
    if expect and count < expect[0]:
        print("broken at line %d: record has only %d events" % (expect[0], count))
        return 1
    if expect and not held.startswith(expect[1]):
        print("broken at line %d: head was %s, is %s" % (expect[0], expect[1], held[:len(expect[1])]))
        return 1
    ok = "ok: %d events, head %s" % (count, head[:12] if count else "none")
    print(ok + (", torn tail of %d bytes" % len(fragment) if fragment else ""))
    return 0


# Piece 2: a job is a folder, its check is sealed before the work starts, and only the check's exit
# code can make it pass.

JOBS = "jobs"
OUT_MAX = 1048576
EXITS = {"pass": 0, "fail": 1, "tampered": 3, "unchecked": 4}


class _Name(str):
    """A name the system gave, a path: printed with each of its bytes as the system gave it (P1)."""


def _say(*parts):
    """Print one line of the parts. A _Name comes out with its bytes as the system gave them; in any other text a
    character UTF-8 cannot write, a lone surrogate, comes out as its \\uXXXX escape, six characters and no quotes
    (P1), so no line ends in a traceback."""
    sys.stdout.buffer.write(b"".join(part.encode("utf-8", "surrogateescape" if isinstance(part, _Name) else
                                                 "backslashreplace") for part in parts) + b"\n")


def _utf8(text):
    """True when text can be written as UTF-8, as every text a command of mate writes can: no lone surrogate."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _text(value):
    """A value from an event's data as text: a string as it is, anything else as JSON."""
    return value if isinstance(value, str) else _q(value)


def _hold(home):
    """Lock the record file itself and return the fd: one job new, or one choice of a check number, at a time. It
    is not the home folder's lock, the record lock (P1), so it is held while walls run, and a wall, a check or a
    worker that reads or writes the record through mate never waits on it. The kernel drops it when the process
    dies."""
    fd = os.open(os.path.join(home, RECORD), os.O_RDONLY | os.O_NOFOLLOW)
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


def _events(home):
    """Every well formed event of the record, first first. A fragment or junk at the tail is not read."""
    fd, end, _ = _snapshot(home)
    try:
        return [ev for ev in (parse(line)[0] for line in _forward(fd, end)) if ev]
    finally:
        os.close(fd)


NEW_KEYS = ("title", "seal", "task_sha", "words_sha", "timeout", "path", "unchecked")
ASK_KEYS = ("ask",)


def _keys(data, form):
    """True when data holds exactly the keys of form, in that order, each once."""
    return tuple(data) == form and not getattr(data, "repeated", False)


def _one_line(value):
    """A title or an unchecked reason: text of 1 to 200 characters with no newline."""
    return isinstance(value, str) and 1 <= len(value) <= 200 and "\n" not in value


def _path_ok(path):
    """A PATH that --path takes: absolute folders joined by :, no part empty, and no NUL, which no argument holds."""
    return isinstance(path, str) and "\0" not in path and all(part.startswith("/") for part in path.split(":"))


def _made(data):
    """True when job.new data has the form mate job new writes; a line of any other form is no job.new. Piece 5 adds
    five keys after the seven: a line holds the seven alone or all twelve."""
    def sha(v):
        return isinstance(v, str) and HASH_RE.fullmatch(v) is not None
    forms = (NEW_KEYS, NEW_KEYS + ASK_KEYS, NEW_KEYS + RUN_KEYS, NEW_KEYS + RUN_KEYS + ASK_KEYS) + ROOM_FORMS
    if getattr(data, "repeated", False) or tuple(data) not in forms:
        return False
    if "ask" in data and data["ask"] not in (None, "specified", "open"):
        return False
    if not _utf8(_q(data)):  # a lone surrogate in any text: no line the command could have written (P2)
        return False
    return (_one_line(data["title"]) and (data["seal"] is None or sha(data["seal"]))
            and sha(data["task_sha"]) and (data["words_sha"] is None or sha(data["words_sha"]))
            and type(data["timeout"]) is int and 1 <= data["timeout"] <= 86400 and _path_ok(data["path"])
            and (data["unchecked"] is None or _one_line(data["unchecked"]))
            and (data["seal"] is None) != (data["unchecked"] is None)
            and (len(data) in (len(NEW_KEYS), len(NEW_KEYS) + 1)
                 or _run_form(data) and _room_form(data)))


# Piece 11: a job of sixteen keys runs in rooms. Its job.new holds four keys after P5's twelve, in this order.
ROOM_KEYS = ("room", "room_sha", "room_read", "room_door")
DOOR_RE = re.compile(r"[a-z0-9.-]{1,253}:[0-9]+")


def _roomed(new):
    """P11: True for a job whose job.new holds sixteen keys, P5's twelve and the four of a room."""
    return tuple(new) in ROOM_FORMS


def _absolute(value):
    """A path as --room and --room-read take it: an absolute text that a command line can hold."""
    return isinstance(value, str) and value.startswith("/") and "\0" not in value


def _door_ok(value):
    """HOST:PORT as --room-door takes it: 1 to 253 of a-z, 0-9, . and -, then a whole number from 1 to 65,535."""
    return (isinstance(value, str) and DOOR_RE.fullmatch(value) is not None
            and 1 <= int(value.rsplit(":", 1)[1]) <= 65535)


def _room_form(data):
    """P11: True when a job.new of P5's twelve keys holds no more, or holds the four of a room in the forms mate job
    new writes them: room a path as --room takes it, room_sha 64 hex digits in lower case, room_read a list of absolute
    texts, room_door null or HOST:PORT as --room-door takes it."""
    if tuple(data) in (NEW_KEYS + RUN_KEYS, NEW_KEYS + RUN_KEYS + ASK_KEYS):
        return True
    return (_absolute(data["room"]) and isinstance(data["room_sha"], str) and HASH_RE.fullmatch(data["room_sha"])
            is not None and type(data["room_read"]) is list and all(_absolute(path) for path in data["room_read"])
            and (data["room_door"] is None or _door_ok(data["room_door"]))
            and ("probed" not in data or _probed_form(data["probed"])))


def _probed_form(value):
    """P18 C.8: `probed` as _probe_new writes it: the engine's checksum, the boot id or null, whole seconds."""
    return (isinstance(value, dict) and tuple(value) == ("engine_sha", "boot", "at")
            and isinstance(value["engine_sha"], str) and HASH_RE.fullmatch(value["engine_sha"]) is not None
            and isinstance(value["boot"], (str, type(None))) and _number_in(value["at"], 0))


def _counted(ev, jobs, verdicts, runs=None, said=None):
    """Take one event into jobs and verdicts when it is a job.new that counts or a job.verdict of a job made before
    it: only these two kinds count for a job, and both name it in the event's own job field. The first job.new that
    counts for an id makes the job, and a job.verdict that stands before it is no verdict of that job. With runs, the
    job's verdict events and the events of piece 5 that stand after its job.new are kept there whole, in order, a
    job.give only when it counts by P5 (_gives, with said for the owner's words). True when the event was taken."""
    if ev["job"] and ev["kind"] == "job.new" and ev["job"] not in jobs and _made(ev["data"]):
        jobs[ev["job"]] = ev["data"]
    elif ev["job"] and ev["kind"] == "job.verdict" and ev["job"] in jobs:  # a verdict before its job.new is none
        verdicts.setdefault(ev["job"], []).append(ev["data"])
        if runs is not None:
            runs.setdefault(ev["job"], []).append(ev)
    elif runs is not None and ev["job"] in jobs and ev["kind"] in RUN_KINDS and (
            ev["kind"] != "job.give" or _gives(ev["data"], jobs[ev["job"]], runs.get(ev["job"], []), said)):
        runs.setdefault(ev["job"], []).append(ev)
    else:
        return False
    return True


GIVE_KEYS = ("tries", "deadline_seconds", "worker")
ANSWER_KEYS = {"mate": ("from", "text"), "owner": ("from", "msg", "span", "words")}


def _gives(d, new, story, said):
    """P5: a job.give counts when its data holds one or more of the keys mate job give writes and no other, in that
    order, each as the command writes it: tries and deadline_seconds whole numbers from 1, a worker a text of 1
    character or more and only for a job.new of twelve keys, an answer from mate with a text or from the owner with
    words of a message that said holds to P3's rule. A job parked by a wall takes only the owner's words."""
    if getattr(d, "repeated", False) or not d:
        return False
    keys = tuple(d)
    head = tuple(key for key in GIVE_KEYS if key in d)
    who = d.get("from") if isinstance(d.get("from"), str) else None
    if keys[:len(head)] != head or (keys[len(head):] and keys[len(head):] != ANSWER_KEYS.get(who)):
        return False
    if any(key in d and not (type(d[key]) is int and d[key] >= 1) for key in ("tries", "deadline_seconds")):
        return False
    if "worker" in d and not (isinstance(d["worker"], str) and d["worker"] and len(new) > len(NEW_KEYS)):
        return False
    if "from" in d and who == "mate" and not (isinstance(d["text"], str) and d["text"]):
        return False
    if "from" in d and who == "owner" and not (said is not None and said(d["msg"], d["span"], d["words"])):
        return False
    return "from" in d and who == "owner" or _walled(story) is None


def _said(found, heard):
    """For _counted: True when msg, span and words name words of a message as P3 asks of a line written by hand: the
    message is in heard, those heard before the line, and is not damaged, the span lies in it, the words are its
    text there. found is called for the _Asks that reads the messages, only when one is asked."""
    def said(msg, span, words):
        if type(msg) is not int or msg not in heard:
            return False
        text = found().text(msg)
        return text is not None and _at(span, words, text)
    return said


def _jobs(home, events=None):
    """Return ({id: data of its job.new that counts}, in order of creation, {id: [data of each job.verdict]},
    {id: [its job.verdict events and those of piece 5]})."""
    jobs, verdicts, runs, heard, found = {}, {}, {}, set(), []
    events = _events(home) if events is None else events

    def asks():
        if not found:
            found.append(_Asks(home, events))
        return found[0]
    said = _said(asks, heard)
    for ev in events:
        if ev["kind"] == "owner.msg":
            heard.add(ev["n"])
        _counted(ev, jobs, verdicts, runs, said)
    return jobs, verdicts, runs


def _real(path):
    """True when path is there and is a real folder, not a link."""
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def _jobs_real(home):
    """Refuse every command of piece 2 when <home>/jobs is a link or anything but a folder."""
    path = os.path.join(home, JOBS)
    if os.path.lexists(path) and not _real(path):
        raise Refused("%s is not a real folder" % _q(path), "move it out of the home, mate job new makes it again")


def _folders(folder):
    """Refuse mate check when the job's folder is gone, or it, its work or its out is a link or not a folder.
    A work or an out that is simply gone is no refusal."""
    if not _real(folder):
        raise Refused("the job folder %s is gone, or is a link or not a folder" % _q(folder),
                      "put the job's folder back as mate job new made it, or make a new job")
    for name in ("work", "out"):
        path = os.path.join(folder, name)
        if os.path.lexists(path) and not _real(path):
            raise Refused("%s is a link or not a folder" % _q(path), "move it out of the job's folder")


def _known(home, command, words):
    """Return (id, its job.new data, its verdicts' data, its verdict and piece 5 events) for `mate <command> ID`;
    refuse an unknown job."""
    if len(words) != 1:
        raise Refused("mate %s takes one job id, got %d words" % (command, len(words)), "run mate %s ID" % command)
    jobs, verdicts, runs = _jobs(home)
    if words[0] not in jobs:
        raise Refused("there is no job %s in the record" % _q(words[0]),
                      "see mate job list, or make it with mate job new")
    return words[0], jobs[words[0]], verdicts.get(words[0], []), runs.get(words[0], [])


def _tree(top):
    """Every entry under the folder top, each folder before what it holds, as (path from top joined by /, lstat).
    The walk keeps its own stack, one place per level, and holds no folder open while it reads the next: a folder
    as deep as the system lets it be is walked, with no call of Python per level."""
    def listing(rel):
        with os.scandir(os.path.join(top, rel)) as entries:
            return rel, iter(list(entries))
    found, stack = [], [listing("")]
    while stack:
        rel, entries = stack[-1]
        entry = next(entries, None)
        if entry is None:
            stack.pop()
            continue
        path = rel + "/" + entry.name if rel else entry.name
        found.append((path, entry.stat(follow_symlinks=False)))
        if entry.is_dir(follow_symlinks=False):
            stack.append(listing(path))
    return found


def _file_sha(path, follow=False):
    """The SHA-256 of a regular file, or None. A symbolic link is followed only with follow."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | (0 if follow else os.O_NOFOLLOW))
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        h = hashlib.sha256()
        for chunk in iter(lambda: os.read(fd, CHUNK), b""):
            h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None
    finally:
        os.close(fd)


def _seal(top):
    """The seal of a check folder, or None when it is missing, not a folder, or holds a symbolic link."""
    lines = []
    try:
        if not stat.S_ISDIR(os.lstat(top).st_mode):
            return None
        for rel, st in _tree(top):
            if stat.S_ISLNK(st.st_mode):
                return None
            if stat.S_ISREG(st.st_mode):
                sha = _file_sha(os.path.join(top, rel)) or "unreadable"
                lines.append(b"%s\0%s\0%s\n" % (os.fsencode(rel), b"x" if st.st_mode & stat.S_IXUSR else b"-",
                                                 sha.encode()))
    except OSError:
        return None
    return hashlib.sha256(b"".join(sorted(lines))).hexdigest()


def _broken(folder, new):
    """`seal: <part>` for the first sealed part that is not as job.new recorded it, else None.
    What was recorded as absent must stay absent."""
    check = None if new.get("unchecked") is not None else new.get("seal")
    for part, name, want, sha in (("check", "check", check, _seal),
                                  ("task", "task.md", new.get("task_sha"), _file_sha),
                                  ("words", "words.txt", new.get("words_sha"), _file_sha)):
        path = os.path.join(folder, name)
        if (os.path.lexists(path) if want is None else sha(path) != want):
            return "seal: " + part
    return None


def _put(path, mode, source):
    """Make the file path with mode, from bytes or an open binary file, on disk before it returns."""
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as f:
        os.fchmod(f.fileno(), mode)
        if isinstance(source, bytes):
            f.write(source)
        else:
            shutil.copyfileobj(source, f)
        f.flush()
        _sync(f.fileno())


def _given(option, path):
    """The bytes of the file an option names; refuses one that is missing or not a file."""
    try:
        with open(path, "rb") as f:
            return f.read()
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
        raise Refused("%s %s does not exist or is not a file" % (option, _q(path)),
                      "give the path of a file") from None


def _check_source(path):
    """What --check names: None for one file, else the entries of its folder. Refuses what the page refuses."""
    try:
        st = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        raise Refused("--check %s does not exist" % _q(path), "give the path of the check program or folder") from None
    if stat.S_ISREG(st.st_mode):
        return None
    tree = _tree(path) if stat.S_ISDIR(st.st_mode) else [("", st)]
    for rel, st in tree:
        if not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
            raise Refused("%s in the check is a symbolic link or not a plain file or folder"
                          % _q(path + "/" + rel if rel else path), "give a check made only of files and folders")
    run = dict(tree).get("run")
    if not (run and stat.S_ISREG(run.st_mode) and run.st_mode & stat.S_IXUSR):
        raise Refused("the check folder %s has no executable file run" % _q(path), "add an executable file named run")
    return tree


def _aside(home, path, name, ext=""):
    """Move path, unchanged, to torn/<stamp>-<name><ext>, with -2, -3 and so on before ext when that name
    is taken. Nothing is deleted or written over. Return the torn folder, whose names must reach the disk."""
    torn = os.path.join(home, TORN)
    if _mkdir(torn):
        _sync_dir(home)
    stem = os.path.join(torn, "%s-%s" % (_now().strftime("%Y%m%dT%H%M%SZ"), name))
    for i in itertools.count(1):
        dest = stem + ("-%d" % i if i > 1 else "") + ext
        if not os.path.lexists(dest):
            break
    os.rename(path, dest)
    return torn


def _job_new(home, args):
    opts, words = _opts(args, ("--title", "--task", "--check", "--unchecked", "--words", "--timeout", "--path",
                               "--tries", "--try-seconds", "--deadline-seconds", "--wait-seconds", "--room",
                               "--room-door", "--ask", "--ladder-tokens", "--think-extra",
                               "--think-tokens") + MODEL_OPTS,
                         tuple(SWITCH_FLAGS),
                         many=("--worker", "--room-read"))
    if len(words) != 1:
        raise Refused("mate job new takes one job id, got %d words" % len(words), "run mate job new ID --title ...")
    jid, title, reason, src = words[0], opts.get("--title"), opts.get("--unchecked"), opts.get("--check")
    for option, text in (("--title", title), ("--unchecked", reason)):
        if text is not None and not (1 <= len(text) <= 200 and "\n" not in text):
            raise Refused("%s must be 1 to 200 characters with no newline" % option, "give it on one shorter line")
    if title is None:
        raise Refused("no --title given", "give --title TEXT")
    if (src is None) == (reason is None):
        raise Refused("give exactly one of --check and --unchecked",
                      "give --check PATH, or --unchecked REASON for a job that can never pass")
    timeout, path = opts.get("--timeout", "600"), opts.get("--path", "/usr/bin:/bin")
    if not (WHOLE_RE.fullmatch(timeout) and 1 <= int(timeout) <= 86400):
        raise Refused("--timeout %s is not a whole number from 1 to 86400" % _q(timeout), "give the seconds, like 600")
    if not _path_ok(path):
        raise Refused("--path %s is not absolute folders joined by :" % _q(path), "give it like /usr/bin:/bin")
    run, model = _run_options(opts), _model_options(opts)
    ask = opts.get("--ask")
    if ask is not None and ask not in ("specified", "open"):
        raise Refused("--ask %s is no mark" % _q(ask), "give --ask specified or --ask open")
    route_on = _route_on()
    if route_on and ask is None:
        raise Refused("the route switch is on and no --ask mark is given", "give --ask specified or --ask open")
    if (route_on or ask is not None) and model and _route_for(model.get("model")):  # P17 A.21: the mark routes
        route = _route_for(model.get("model"))
        if ask not in route:
            raise Refused("the model file has no route for %s" % _q(ask), "give a mark the model file routes")
        model["model"] = route[ask]
    if "--task" not in opts:
        raise Refused("no --task given", "give --task FILE, or --task - to read standard input")
    task = sys.stdin.buffer.read() if opts["--task"] == "-" else _given("--task", opts["--task"])
    if not task:
        raise Refused("the task is empty", "write what is to be done")
    said = _given("--words", opts["--words"]) if "--words" in opts else None
    tree = _check_source(src) if src is not None else None
    by = os.environ.get("MATE_BY") or "mate"
    data = {"title": title, "seal": None if src is None else ZERO, "task_sha": ZERO,
            "words_sha": None if said is None else ZERO, "timeout": int(timeout), "path": path, "unchecked": reason}
    data.update(run)  # piece 5's five keys, after the seven and in their order, only when one of them was given
    data.update(_room_options(home, opts, run))  # P11's four keys, after the twelve, only when --room was given
    data["ask"] = ask
    switches = _switch_options(opts)
    _ready("job.new", jid, by, data)  # a bad id, or what cannot be logged, is refused before anything is made
    if model:
        _ready("job.model", jid, by, model)
    _hold(home)
    if jid in _jobs(home)[0]:
        raise Refused("job %s already exists" % _q(jid), "give the new job another id")
    _guard(home, ["job", "new"] + args, by, "job.new", jid, data)
    _probe_new(home, jid, data)  # P11: after the walls, before anything is made
    with _locked(home):  # one writing step: the fit check, the move of a leftover, the folders, the append (P2)
        _made_job(home, jid, by, data, task, said, src, tree, model)
        if switches:  # P17: the job's switches that act in mate, right after its job.new and job.model
            append(home, "job.switches", jid, by, switches)
    _say("job %s ready: " % jid, _Name(os.path.join(home, JOBS, jid)))


def _made_job(home, jid, by, data, task, said, src, tree, model):
    """The writing step of mate job new, under the record lock: no other line comes between its checks and its
    appends."""
    _room(home, "job.new", jid, by, data)  # the line must fit at its real n, before anything is made or moved
    if model:  # and its job.model, one n later
        _room(home, "job.model", jid, by, model, 1)
    jobs = os.path.join(home, JOBS)
    folder = os.path.join(jobs, jid)
    made = [home, jobs, folder]  # the folders whose new names must reach the disk
    if os.path.lexists(folder):  # left by a creation that never finished: kept in torn, never deleted
        made.append(_aside(home, folder, "job-" + jid))
    _mkdir(jobs)
    _mkdir(folder)
    _put(os.path.join(folder, "task.md"), 0o600, task)
    if said is not None:
        _put(os.path.join(folder, "words.txt"), 0o600, said)
    check = os.path.join(folder, "check")
    if src is not None:
        _mkdir(check)
        made.append(check)
        for rel, st in tree or [("run", None)]:  # one file becomes check/run
            to = os.path.join(check, rel)
            if st and stat.S_ISDIR(st.st_mode):
                _mkdir(to)
                made.append(to)
                continue
            with open(os.open(os.path.join(src, rel) if st else src, os.O_RDONLY | os.O_NOFOLLOW), "rb") as f:
                _put(to, 0o700 if not st or st.st_mode & stat.S_IXUSR else 0o600, f)
    _mkdir(os.path.join(folder, "work"))
    _mkdir(os.path.join(folder, "out"))
    for name in made:
        _sync_dir(name)
    data.update(seal=None if src is None else _seal(check), task_sha=_sha(task),
                words_sha=None if said is None else _sha(said))
    append(home, "job.new", jid, by, data)
    if model:  # P5: right after its job.new, in the same writing step
        append(home, "job.model", jid, by, model)


# P17: the switches that act in mate itself, given to mate job new and kept in the job's job.switches.
SWITCH_FLAGS = {"--ladder": "ladder", "--handover": "handover", "--edit-tool": "edit_tool", "--measured": "measured",
                "--keep-no-public": "keep_no_public", "--prose-examples": "prose_examples",  # F.22, F.31
                "--think-no-public": "think_no_public", "--keep-given": "keep_given",  # F.26, F.27
                "--short-repair": "short_repair", "--think-repair": "think_repair"}  # P18 A.7, A.8


def _switch_options(opts):
    """job.switches' data, {} when no switch was given: the names on, in the table's order, and --ladder-tokens."""
    on = [name for flag, name in SWITCH_FLAGS.items() if opts.get(flag)]
    tokens = _digits(opts, "--ladder-tokens", 1, 100000000) if "--ladder-tokens" in opts else None
    thinks = [flag for flag in ("--think-no-public", "--think-repair") if opts.get(flag)]
    if thinks:  # F.26, P18 A.8: --think-extra is the model file's escalate.extra; alone it is unused
        try:
            think = json.loads(opts.get("--think-extra") or "")
        except ValueError:
            think = None
        if not isinstance(think, dict):
            raise Refused("--think-extra is not a JSON object", "give the model file's escalate.extra")
        if "--think-tokens" not in opts:  # F.32: a thinking call's max_tokens, the model file's think_tokens
            raise Refused("%s is given without --think-tokens" % thinks[0], "give escalate.think_tokens")
        return {"on": on, "ladder_tokens": tokens, "think_extra": think,
                "think_tokens": _digits(opts, "--think-tokens", 1, 1000000)}
    return {"on": on, "ladder_tokens": tokens} if on or tokens is not None else {}


def _switches(home, jid):
    """The data of the job's job.switches, or none on: what mate job new was given of SWITCH_FLAGS."""
    found = [ev["data"] for ev in _events(home) if ev["job"] == jid and ev["kind"] == "job.switches"]
    d = found[0] if found and type(found[0].get("on")) is list else {"on": [], "ladder_tokens": None}
    return {"on": set(d["on"]), "ladder_tokens": d.get("ladder_tokens") if type(d.get("ladder_tokens")) is int
            else None, "think_extra": d.get("think_extra"), "think_tokens": d.get("think_tokens")}


# Phase 1 (P13 1.4, P5): what the model call runs with stands in job.model, after job.new, whose keys stay as they are.
MODEL_KEYS = ("url", "key_file", "hint", "model", "answer_tokens", "extra")
MODEL_OPTS = ("--model-url", "--key-file", "--hint", "--model", "--answer-tokens", "--extra")
HINT_WORDS = (None, "today", "product", "none", "failing-input")


def _build_dir(): return os.path.dirname(os.path.abspath(__file__))
def _route_on():
    try: sw = json.load(open(os.path.join(_build_dir(), "switches.json"), encoding="utf-8"))
    except (OSError, ValueError): return False
    return any(isinstance(s, dict) and s.get("name") == "route" and s.get("default") == "on" for s in sw)
def _route_for(model):
    try:
        data = json.load(open(os.path.join(_build_dir(), "models", model + ".json"), encoding="utf-8")) if isinstance(
            model, str) and model else {}
    except (OSError, ValueError): data = {}
    return data.get("route") if isinstance(data.get("route"), dict) else {}


def _model_options(opts):
    """job.model's data, each key null when its option was not given, the texts as given; {} when none was given."""
    if not any(name in opts for name in MODEL_OPTS):
        return {}
    data = {key: opts.get(name) for key, name in zip(MODEL_KEYS, MODEL_OPTS)}
    if data["hint"] not in HINT_WORDS:
        raise Refused("--hint %s is no hint shape" % _q(data["hint"]),
                      "give --hint today, product, none or failing-input")
    if data["answer_tokens"] is not None:
        data["answer_tokens"] = _digits(opts, "--answer-tokens", 1, 1000000)
    if data["extra"] is not None:
        try:
            data["extra"] = json.loads(data["extra"], object_pairs_hook=_no_repeats, parse_constant=_no_constant)
        except (ValueError, RecursionError, Refused):
            data["extra"] = None
        if not isinstance(data["extra"], dict):
            raise Refused("--extra is not a JSON object with each key once", "give it like {\"temperature\":0.7}")
    return data


def _job_model(home, jid):
    """P5's Kinds: the data of the first job.model that counts after the job.new that counts, as hint.py reads it."""
    new = False
    for ev in (ev for ev in _events(home) if ev["job"] == jid):
        d, n, x = ev["data"], ev["data"].get("answer_tokens"), ev["data"].get("extra")
        new = new or ev["kind"] == "job.new" and _made(d)
        texts = all(d.get(key) is None or type(d[key]) is str and _utf8(d[key])
                    for key in ("url", "key_file", "model"))
        if ev["kind"] == "job.model" and new and _keys(d, MODEL_KEYS) and texts and d["hint"] in HINT_WORDS and (
                n is None or type(n) is int and 0 < n <= 1000000) and (
                x is None or type(x) is _Object and not x.repeated):
            return d


# Piece 11: the options of a room, the engine, its words, the name of a room and the probe.
NO_ENGINE = "rooms are made on the Spark, with its engine; make the job without --room here"
ROOM_PROCS, ROOM_MEM, PROBE_PROCS, PROBE_MEM = "256", "2048", "16", "64"
ENGINE_SECONDS = 60  # line 20: start, end, alive and the probe's run are killed with their group this long after
KILLED = "killed"  # the exit _engine gives a word it killed at its limit: never 0 or 1, and no process's own exit


def _room_options(home, opts, run):
    """The four keys of a room for job.new, in order, or {} when --room was not given. Refuses, before anything is
    made, what P11 refuses: no engine at the path, --room-read or --room-door without --room, --room without a worker,
    a door that is no HOST:PORT, and a --room-read that is not there, or is, holds or lies inside the home."""
    reads = [value for name, value in opts.get("many", []) if name == "--room-read"]
    engine, door = opts.get("--room"), opts.get("--room-door")
    if engine is None:
        if reads or door is not None:
            raise Refused("%s is given without --room" % ("--room-read" if reads else "--room-door"),
                          "give --room ENGINE as well, or make the job without them")
        return {}
    sha = _file_sha(engine, follow=True) if os.path.isabs(engine) and os.access(engine, os.X_OK) else None
    if sha is None:  # no absolute path to an executable regular file
        raise Refused("no engine at %s" % engine, NO_ENGINE)
    if not run.get("workers"):
        raise Refused("--room is given without a --worker, and a room runs a try's worker",
                      "give the job its worker with --worker COMMAND")
    if door is not None and not _door_ok(door):
        raise Refused("--room-door %s is not HOST:PORT, HOST 1 to 253 of a-z, 0-9, . and -, PORT from 1 to 65535"
                      % _q(door), "give it like --room-door 10.0.0.2:8000")
    home_real = os.path.realpath(home)
    for path in reads:
        _room_read(path, home_real)
    return {"room": engine, "room_sha": sha, "room_read": reads, "room_door": door}


def _room_read(path, home_real):
    """Refuse a --room-read that is no absolute path of a file or a folder that exists, links followed, or whose real
    path is the home's, lies inside it, or holds it inside it."""
    if not _absolute(path):
        raise Refused("--room-read %s is not an absolute path" % _q(path),
                      "give the absolute path of a file or folder")
    try:
        mode = os.stat(path).st_mode
    except OSError:
        mode = 0
    if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
        raise Refused("--room-read %s is no file or folder that exists" % _q(path),
                      "give the path of a file or folder that is there")
    real = os.path.realpath(path)
    if real == home_real or (home_real + "/").startswith(real.rstrip("/") + "/") or real.startswith(home_real + "/"):
        raise Refused("--room-read %s is the home, lies inside it or holds it" % _q(path),
                      "give a path outside the home that does not hold it")


def _probe_new(home, jid, data):
    """mate job new --room: the probe runs after the walls, and a probe that does not hold refuses the job."""
    if "room" in data:
        word = _probe(home, jid, data["room"])
        if word is not None:
            raise Refused("the room of %s does not hold: %s" % (data["room"], word),
                          "mend the engine, then make the job again")
        data["probed"] = {"engine_sha": data["room_sha"], "boot": _boot(), "at": int(time.time())}


BOOT, PROBE_KEPT = "/proc/sys/kernel/random/boot_id", 600  # P18 C.8: how long a probe that passed is kept


def _boot():
    """The machine's boot id, None where it has none to read."""
    return (_bytes(BOOT) or b"").decode("ascii", "replace").strip() or None


def _room_name(home, jid, f, k):
    """mate-<h>-<job>-<f><k>: h the first 12 hex digits of the SHA-256 of the home's absolute path, f t for a try's
    room, c for a check's, p for a probe's."""
    return "mate-%s-%s-%s%d" % (_sha(os.fsencode(home))[:12], jid, f, k)


def _engine(engine, words, out=False, probe=False):
    """Run the engine with these words, as mate's own child with no shell between, its standard input open on an
    empty stream, the caller's environment, and nothing else on its command line. Return (its exit, what it printed,
    standard output and error together, when out, else b""). An engine that cannot be run at all exits None, with what
    the system said. A try's or a check's run is waited for and never signalled here. start, end, alive and, with
    probe, the probe's run of steps 3 to 5 lead a group of their own (lines 20 and 26): one that runs ENGINE_SECONDS
    is killed with its group and exits KILLED, what it printed before kept and what its pipe holds at the kill read
    too, up to OUT_MAX, never waiting for a process that holds the pipe on. One that ends before has ended when its
    own process ends, whoever else holds its output: that output is read up to that end, and what is left of its
    group is killed, but after a start that exits 0, whose group is the room and is ended by ENGINE end alone."""
    bound = probe or words[0] in ("start", "end", "alive")
    limit = time.monotonic() + ENGINE_SECONDS
    try:
        proc = subprocess.Popen([engine] + words, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE if out else subprocess.DEVNULL,
                                stderr=subprocess.STDOUT if out else subprocess.DEVNULL, start_new_session=bound)
    except OSError as error:
        return None, ("%s\n" % error).encode("utf-8", "surrogateescape")
    if not bound:
        said = proc.communicate()[0]
        return proc.returncode, said or b""
    said, pipe, killed = [], proc.stdout, False
    try:
        while proc.poll() is None:  # until its own process ends
            left = limit - time.monotonic()
            if left <= 0:  # its leader is mate's child, not reaped yet, so the group is still the word's
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:  # nothing of the group lives any more
                    pass
                proc.wait()
                killed = True
                break
            if pipe is None or pipe.closed:
                try:
                    proc.wait(min(left, 0.05))
                except subprocess.TimeoutExpired:
                    pass
            elif select.select([pipe], [], [], min(left, 0.05))[0]:
                chunk = os.read(pipe.fileno(), CHUNK)
                if chunk:
                    said.append(chunk)
                else:
                    pipe.close()  # it closed its output and runs on
        if not killed and (words[0] != "start" or proc.returncode != 0):  # what is left of its group, its number
            _kill(proc.pid)  # kept while it lives
        drained = 0  # what stood in the pipe at its end or its kill; a process that writes on is not waited for
        while pipe is not None and not pipe.closed and drained < OUT_MAX and select.select([pipe], [], [], 0)[0]:
            chunk = os.read(pipe.fileno(), CHUNK)
            if not chunk:
                break
            said.append(chunk)
            drained += len(chunk)
    finally:
        if pipe is not None:
            pipe.close()
    return KILLED if killed else proc.returncode, b"".join(said)


def _lives(bystander):
    """True when the bystander, a child not yet reaped, is still alive half a second on. One that died is reaped."""
    try:
        bystander.wait(0.5)
        return False
    except subprocess.TimeoutExpired:
        return True


def _probe(home, jid, engine):
    """P11's probe, seven steps that try and do not believe: a signal from inside the room to a bystander outside it,
    the room's process table, and the home seen from inside, then the room ended. Return None when it holds, else its
    failing word. It writes no event, and the one signal to a process id it sends is to its own bystander, while it is
    not reaped; its engine words' groups are killed as line 20 says, and a run killed at its limit leaves its step's
    word not tried."""
    s = 100001 + int.from_bytes(os.urandom(4), "big") % 899999
    name, said = _room_name(home, jid, "p", os.getpid()), {"signal": "not tried", "table": "not tried",
                                                           "home": "not tried", "end": "lives"}
    place = tempfile.mkdtemp(prefix="mate-probe-")
    try:
        bystander = subprocess.Popen(["sleep", str(s)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, start_new_session=True)
        try:
            inside = ["run", name, "--cwd", "/job/work", "--", "/bin/sh", "-c"]
            try:
                if _engine(engine, ["start", name, "--procs", PROBE_PROCS, "--mem", PROBE_MEM, "--door", "none",
                                    "--rw", place, "/job/work"])[0] == 0:
                    if _engine(engine, inside + ["kill -9 %d" % bystander.pid], probe=True)[0] != KILLED:
                        said["signal"] = "held" if _lives(bystander) else "leaked"
                    if said["signal"] == "held":  # line 40: after a step whose word does not hold, no later one runs
                        code, table = _engine(engine, inside + ["cat /proc/[0-9]*/cmdline"], True, probe=True)
                        if code != KILLED:
                            said["table"] = ("shared" if str(s).encode() in table else "own" if code == 0 and table
                                             else "unread")
                    if said["table"] == "own":
                        code = _engine(engine, inside + ["test -e " + shlex.quote(os.path.join(home, RECORD))],
                                       probe=True)[0]
                        if code != KILLED:
                            said["home"] = "hidden" if code == 1 else "seen"
            finally:
                _engine(engine, ["end", name])
                said["end"] = "gone" if _engine(engine, ["alive", name])[0] == 1 else "lives"
        finally:
            if bystander.poll() is None:  # its own child that it has not reaped: one signal to that one process
                os.kill(bystander.pid, signal.SIGKILL)
            bystander.wait()
    finally:
        shutil.rmtree(place, ignore_errors=True)
    for step, good in (("signal", "held"), ("table", "own"), ("home", "hidden"), ("end", "gone")):
        if said[step] != good:
            return "%s: %s" % (step, said[step])
    return None


def _number(out, done, claim):
    """The check number k: the lowest above every k of the job's verdicts that has no output file. With
    claim its output file is made at once and returned open, so no other run can take it."""
    ks = [v["k"] for v in done if type(v.get("k")) is int and v["k"] >= 1]  # 2.0 and true are no whole number
    for k in itertools.count(max([0] + ks) + 1):
        name = os.path.join(out, "check-%d.txt" % k)
        if os.path.lexists(name):
            continue
        if not claim:
            return k, None
        try:
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            continue
        os.fchmod(fd, 0o600)
        return k, fd


def _kill(group):
    try:
        os.killpg(group, signal.SIGKILL)
    except OSError:  # nothing is left in it
        pass


def _run(program, env, timeout, saved, args=(), cwd=None, errors=subprocess.STDOUT):
    """Run program as the check, keeping the first OUT_MAX bytes of its output in saved and reading the
    rest so it never blocks. Return (exit code or None, seconds, why: None, start, timeout or signal).
    A wall is run the same way, with its arguments, its own current folder and its errors left out."""
    live, killed, start = True, False, time.monotonic()
    try:
        proc = subprocess.Popen([program, *args], cwd=cwd or env["MATE_WORK"], env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=errors, start_new_session=True)
    except OSError as error:  # the system will not run the file, or work/ is gone
        saved.write(("%s\n" % error).encode("utf-8", "surrogateescape"))
        return None, 0, "start"
    pipe = proc.stdout.fileno()

    def take(most=CHUNK):
        nonlocal live
        chunk = os.read(pipe, most)
        live = bool(chunk)
        saved.write(chunk[:OUT_MAX - saved.tell()])
        return len(chunk)

    try:
        while proc.poll() is None:
            left = start + timeout - time.monotonic()
            if left <= 0:
                _kill(proc.pid)
                killed = True
                proc.wait()
            elif not live:  # it closed its output and runs on
                try:
                    proc.wait(left)
                except subprocess.TimeoutExpired:
                    pass
            elif select.select([pipe], [], [], min(left, 0.05))[0]:
                take()
        seconds = time.monotonic() - start
    finally:
        _kill(proc.pid)  # whatever is left of its group, also when mate itself is stopped
    rest = min(_waiting(pipe), OUT_MAX - saved.tell()) if live else 0  # the group is dead: what the pipe holds at
    while live and rest > 0:  # this moment is read, up to the cap, and nothing written after it (P2)
        rest -= take(min(CHUNK, rest))
    proc.stdout.close()
    code = proc.returncode
    return (None if killed or code < 0 else code), seconds, ("timeout" if killed else "signal" if code < 0 else None)


def _waiting(fd):
    """How many bytes the pipe fd holds unread at this moment, as the system counts them."""
    return int.from_bytes(fcntl.ioctl(fd, termios.FIONREAD, b"\0\0\0\0"), sys.byteorder, signed=True)


def _verdict_line(jid, v, path=True):
    """The verdict line of a job.verdict event, built from the event's own data as it stands: a value that is not
    of the type mate check writes is shown as its JSON text. A hint's line names no output file, which no room
    holds (P17 A.27)."""
    verdict, k = v.get("verdict"), v.get("k")
    k = str(k) if type(k) is int else _q(k)
    line = "%s: %s check %s" % (verdict if type(verdict) is str and _utf8(verdict) else _q(verdict), jid, k)
    if v.get("out") is not None:
        s, code = v.get("seconds"), v.get("exit")
        s = "%d.0" % s if type(s) is int else "%.1f" % s if type(s) is float else _q(s)
        code = "none" if code is None else str(code) if type(code) is int else _q(code)
        line += " exit %s in %ss" % (code, s) + (", out/check-%s.txt" % k) * path
    return line


JUDGE_LINE = re.compile(r"(PASS|FAIL) \S+(?:: ([0-9]+) of ([0-9]+) cases failed \(([A-Za-z_][A-Za-z0-9_]{0,63})\))?")


def _summary(raw):
    """P17 B.6: what a hint may say of a check's output, the judge's fixed summary: the count of failed cases and
    an exception class name only when Python names it among its builtin exceptions, otherwise Exception. None when
    the output holds no line of the judge's form: then the verdict word alone is said. No other byte is kept."""
    for line in reversed(raw.decode("utf-8", "replace").split("\n")):
        m = JUDGE_LINE.fullmatch(line.strip())
        if m and m.group(2):
            kind = getattr(builtins, m.group(4), None)
            name = m.group(4) if isinstance(kind, type) and issubclass(kind, BaseException) else "Exception"
            return "check: %d of %d cases failed (%s)" % (int(m.group(2)), int(m.group(3)), name)
        if m:
            return None
    return None


def cmd_check(home, args):
    words, by = _opts(args)[1], os.environ.get("MATE_BY") or "mate"
    _ready("job.verdict", None, by, {})  # a bad MATE_BY is refused before anything runs
    _jobs_real(home)
    try:
        return _judging(home, words, by)
    except Infra as error:  # P17 A.12: no verdict is written for a check that could not run
        _say("infra: %s: %s" % (error.args[0], _clean(" ".join(str(x) for x in error.args[1:]))))
        return INFRA_EXIT


def _judge(home, words, by):
    """The check of `mate check`, also run by the runner of piece 5: its exit code, or Refused."""
    lock = _hold(home)
    try:
        jid, new, done, _ = _known(home, "check", words)
        folder = os.path.join(home, JOBS, jid)
        out = os.path.join(folder, "out")
        _folders(folder)  # after step 1, before any file of the job is read
        why = _broken(folder, new)
        verdict = "tampered" if why else "unchecked" if new.get("unchecked") is not None else None
        if verdict:  # the check is not run
            data = {"verdict": verdict, "k": _number(out, done, False)[0], "exit": None, "seconds": 0,
                    "why": why or new["unchecked"], "out": None, "out_sha": None}
            append(home, "job.verdict", jid, by, data)
            _say(_verdict_line(jid, data))
            return EXITS[verdict]
        _mkdir(out)
        gate = _check_take(folder, new)  # P11: after the look that passed step 3, before k; or _Busy, holding none
        k, fd = _number(out, done, True)
    finally:
        os.close(lock)
    if gate is not None or _roomed(new):  # P11: the check of a job with sixteen keys runs in a room of its own
        return _judge_room(home, jid, by, new, k, fd, gate)
    name = os.path.join(out, "check-%d.txt" % k)
    bare = tempfile.mkdtemp(prefix="mate-home-")
    os.chmod(bare, 0o700)
    env = {"PATH": _text(new.get("path")), "HOME": bare, "LANG": "C.UTF-8", "PYTHONNOUSERSITE": "1",
           "PYTHONDONTWRITEBYTECODE": "1", "MATE_JOB": jid, "MATE_JOB_DIR": folder,
           "MATE_WORK": os.path.join(folder, "work")}
    timeout = new.get("timeout") if type(new.get("timeout")) is int else 600
    try:
        with open(fd, "wb") as saved:
            code, seconds, why = _run(os.path.join(folder, "check", "run"), env, timeout, saved)
            saved.flush()
            _sync(saved.fileno())
    finally:
        shutil.rmtree(bare, ignore_errors=True)
    _sync_dir(out)
    broken = _broken(folder, new)  # a run that broke the seal proves nothing else
    verdict = "tampered" if broken else "pass" if code == 0 else "fail"
    data = {"verdict": verdict, "k": k, "exit": code, "seconds": round(seconds, 3), "why": broken or why,
            "out": "out/check-%d.txt" % k, "out_sha": _file_sha(name)}
    append(home, "job.verdict", jid, by, data)
    return _told(jid, data, name)


def _told(jid, data, name):
    """The verdict line and, on fail, the last 20 lines of the saved output at name under the header of P2 line 75
    (P13 8.11), its cut named as hint.py names it. The exit of mate check."""
    _say(_verdict_line(jid, data))
    if data["verdict"] == "fail":
        with open(name, "rb") as f:
            raw = f.read()
        lines = (raw[:-1] if raw.endswith(b"\n") else raw).split(b"\n") if raw else []  # no line after the last break
        head = "last %d of %d lines%s:\n" % (min(20, len(lines)), len(lines), ", cut at 1048576 bytes" * (
            len(raw) >= OUT_MAX))
        sys.stdout.buffer.write(head.encode("ascii") + b"".join(line + b"\n" for line in lines[-20:]))
    return EXITS[data["verdict"]]


# Piece 11: a check of a job with sixteen keys runs in a room of its own, and two of one job never run at once.

class _Busy(Exception):
    """Another check of the same job with sixteen keys holds check/: this one holds no lock and looks again."""


def _judging(home, words, by):
    """P2's check as mate check and the runner run it. While another check of the same job with sixteen keys holds
    check/, the check holds no lock, waits a moment and looks again from step 1, each look under the home lock, so a
    check that ends at step 2 or 3 never holds check/ and a check of another job goes on meanwhile."""
    pause = 0.05
    while True:
        try:
            return _judge(home, words, by)
        except _Busy:
            time.sleep(pause)
            pause = min(pause * 2, 1.0)


def _check_take(folder, new):
    """Under the home lock, once the look found no step 2 or 3 and before k is chosen: for a job with sixteen keys
    the lock on the folder check/ itself, taken exclusive without waiting, as an open handle; _Busy, with nothing
    held, when another holds it. None for a job of seven or twelve keys, or when check/ is not there as a folder."""
    if not _roomed(new):
        return None
    fd = _folder_fd(os.path.join(folder, "check"))
    if fd is None or _take(fd):
        return fd
    os.close(fd)
    raise _Busy()


def _judge_room(home, jid, by, new, k, fd, gate):
    """P2's steps 4 to 8 for a job with sixteen keys, k chosen: check/run in its room, then job.verdict. The lock on
    check/ is held exclusive until the verdict stands, never shared. Return the exit of mate check."""
    folder = os.path.join(home, JOBS, jid)
    out = os.path.join(folder, "out")
    name = os.path.join(out, "check-%d.txt" % k)
    try:
        with open(fd, "wb") as saved:
            code, seconds, why = _room_check(home, jid, by, folder, new, k, gate, saved)
            saved.flush()
            _sync(saved.fileno())
        _sync_dir(out)
        broken = _broken(folder, new)  # a run that broke the seal proves nothing else
        if not broken and (why == "start" or code == JUDGE_INFRA or why and _judge_mode(folder)):  # A.12, p17-2
            with open(name, "rb") as f:
                raise Infra("room", f.read(2000).decode("utf-8", "replace"))
        verdict = "tampered" if broken else "pass" if code == 0 else "fail"
        data = {"verdict": verdict, "k": k, "exit": code, "seconds": round(seconds, 3), "why": broken or why,
                "out": "out/check-%d.txt" % k, "out_sha": _file_sha(name)}
        append(home, "job.verdict", jid, by, data)
    finally:
        if gate is not None:
            os.close(gate)
    return _told(jid, data, name)


INFRA_EXIT, JUDGE_INFRA = 5, 125  # P17: mate check's exit for an infra fault; the judge's exit when a case cannot run


def _judge_mode(folder):
    """P17 B.1: True when the job's check is a judge (check/mode says judge): it runs on the host and runs each case
    of the model's code in the check room by the prefix given as its third argument, which holds the work folder
    alone, read-only."""
    try:
        with open(os.path.join(folder, "check", "mode"), encoding="utf-8") as f:
            return f.read().strip() == "judge"
    except OSError:
        return os.path.isfile(os.path.join(folder, "check", "judge.json"))  # a judge's check folder, as the yard's


def _room_check(home, jid, by, folder, new, k, gate, saved):
    """room.start, the room made, check/run run in it, the room ended and room.end, its output kept in saved. Return
    (exit or None, seconds, why) as P2's run gives them: why start when the engine changed or is gone, which runs no
    engine word, when the first alive cannot tell, which starts no room and writes no room.start, and when the room
    is not made; the last two keep the engine's output."""
    engine, room = new["room"], _room_name(home, jid, "c", k)
    sha = _file_sha(engine, follow=True)
    start = {"name": room, "k": k, "for": "check", "engine_sha": sha}
    if sha != new["room_sha"]:
        append(home, "room.start", jid, by, start)
        append(home, "room.end", jid, by, {"name": room, "k": k, "gone": True})
        saved.write(b"engine changed\n")
        return None, 0, "start"
    alive, said = _engine(engine, ["alive", room], True)  # under the exclusive hold
    if alive not in (0, 1):  # killed at its 60 seconds, another exit, or not run: it cannot tell (line 82)
        saved.write(said[:OUT_MAX])
        return None, 0, "start"
    if alive == 0:  # a room of this name left before
        _engine(engine, ["end", room])
    append(home, "room.start", jid, by, start)
    judge = _judge_mode(folder)  # P17 B.7: the work folder is read-only in every check room
    words = ["start", room, "--procs", ROOM_PROCS, "--mem", ROOM_MEM, "--door", "none",
             "--ro", os.path.join(folder, "work"), "/job/work"]
    if not judge:
        words += ["--ro", os.path.join(folder, "check"), "/job/check", "--ro", os.path.join(folder, "task.md"),
                  "/job/task.md"]
    if new.get("words_sha") is not None and not judge:
        words += ["--ro", os.path.join(folder, "words.txt"), "/job/words.txt"]
    made, said = _engine(engine, words, True)
    if made != 0:
        gone = _engine(engine, ["alive", room])[0] == 1
        append(home, "room.end", jid, by, {"name": room, "k": k, "gone": gone})
        saved.write(said[:OUT_MAX])
        return None, 0, "start"
    try:
        timeout = new.get("timeout") if type(new.get("timeout")) is int else 600
        if judge:
            return _host_judge(engine, room, folder, new, jid, timeout, saved)
        run = [engine, "run", room, "--cwd", "/job/work"]
        for pair in ("PATH=" + _text(new.get("path")), "HOME=/tmp", "LANG=C.UTF-8", "PYTHONNOUSERSITE=1",
                     "PYTHONDONTWRITEBYTECODE=1", "MATE_JOB=" + jid, "MATE_JOB_DIR=/job", "MATE_WORK=/job/work"):
            run += ["--env", pair]
        run += ["--", "/job/check/run", "/job/work"]  # P17 B.7: the check sees the work folder, as P12 3.5's WORK
        return _room_run_check(run, timeout, saved, os.path.join(folder, "work"))
    finally:
        _engine(engine, ["end", room])  # at the timeout and when it ends, in place of P2's kill of a group
        gone = _engine(engine, ["alive", room])[0] == 1
        append(home, "room.end", jid, by, {"name": room, "k": k, "gone": gone})


def _host_judge(engine, room, folder, new, jid, timeout, saved):
    """P17 B.1, B.2: check/run WORK on the host, as the judge, never loading the model's code; it runs each case in
    the started room: check/run WORK ROOMWORK ROOMPREFIX, ROOMPREFIX the JSON list of words that runs a command
    there, ROOMWORK the work folder in it; its environment is P2's list alone. Return (exit or None, seconds, why)
    as _run gives them."""
    work, bare = os.path.join(folder, "work"), tempfile.mkdtemp(prefix="mate-home-")
    prefix = [engine, "run", room, "--cwd", "/tmp", "--env", "HOME=/tmp", "--env",
              "PATH=/usr/local/bin:/usr/bin:/bin", "--env", "LANG=C.UTF-8", "--"]
    env = {"PATH": _text(new.get("path")), "HOME": bare, "LANG": "C.UTF-8", "PYTHONNOUSERSITE": "1",
           "PYTHONDONTWRITEBYTECODE": "1", "MATE_JOB": jid, "MATE_JOB_DIR": folder, "MATE_WORK": work}
    try:
        return _run(os.path.join(folder, "check", "run"), env, timeout, saved, (work, "/job/work", json.dumps(prefix)))
    finally:
        shutil.rmtree(bare, ignore_errors=True)


def _room_run_check(words, timeout, saved, cwd):
    """Run the engine's run of a check, keeping the first OUT_MAX bytes of its output in saved. At the timeout it
    returns at once: the caller ends the room by the engine's end, and the run is neither waited for nor signalled.
    Return (exit or None, seconds, why: None, start, timeout or signal)."""
    live, start = True, time.monotonic()
    try:
        proc = subprocess.Popen(words, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as error:  # the system will not run the engine, or work/ is gone
        saved.write(("%s\n" % error).encode("utf-8", "surrogateescape"))
        return None, 0, "start"
    pipe, limit = proc.stdout.fileno(), start + timeout

    def take():
        nonlocal live
        chunk = os.read(pipe, CHUNK)
        live = bool(chunk)
        saved.write(chunk[:OUT_MAX - saved.tell()])

    while proc.poll() is None:
        left = limit - time.monotonic()
        if left <= 0:
            proc.stdout.close()
            return None, time.monotonic() - start, "timeout"
        if not live:  # it closed its output and runs on
            try:
                proc.wait(min(left, 0.05))
            except subprocess.TimeoutExpired:
                pass
        elif select.select([pipe], [], [], min(left, 0.05))[0]:
            take()
    seconds = time.monotonic() - start
    while live and select.select([pipe], [], [], 0)[0]:
        take()
    proc.stdout.close()
    code = proc.returncode
    return (None if code < 0 else code), seconds, ("signal" if code < 0 else None)


def _state(folder, done):
    """new, unproven, or the latest verdict when it counts. An output file reached through a link at the
    jobs folder, the job's folder or its out does not count."""
    if not done:
        return "new"
    v = done[-1]
    verdict, k, want = v.get("verdict"), v.get("k"), v.get("out_sha")
    if verdict in ("tampered", "unchecked") or (
            verdict in ("pass", "fail") and type(k) is int and k >= 1 and v.get("out") == "out/check-%d.txt" % k
            and want is not None and all(_real(path) for path in (os.path.dirname(folder), folder,
                                                                   os.path.join(folder, "out")))
            and _file_sha(os.path.join(folder, v["out"])) == want):
        return verdict
    return "unproven"


def _row(home, jid, new, done, story):
    return "\t".join((jid, _job_state(home, jid, done, story), _text(new.get("title"))))


def _job_list(home, args):
    _no_words("job list", _opts(args)[1])
    jobs, verdicts, runs = _jobs(home)
    for jid, new in jobs.items():
        _say(_row(home, jid, new, verdicts.get(jid, []), runs.get(jid, [])))


def _job_show(home, args):
    jid, new, done, story = _known(home, "job show", _opts(args)[1])
    _say(_row(home, jid, new, done, story))
    _say(_Name(os.path.join(home, JOBS, jid)))
    if done:
        _say(_verdict_line(jid, done[-1]))


def cmd_job(home, args):
    commands = _subs("job")
    if not args or args[0] not in commands:
        raise Refused("mate job needs one of new, list, show, give, stop" + (", not %s" % _q(args[0]) if args else ""),
                      "run mate job new, mate job list, mate job show ID, mate job give ID or mate job stop ID")
    _jobs_real(home)
    return commands[args[0]](home, args[1:])


# Piece 3: every message of the owner is kept whole, each thing he asks is a line that carries his exact
# words, code shows which of his words no line covers, and an ask is done only when a check has passed.

HEARD = "heard"
WS = ("\t\n\x0b\x0c\r \x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
      "\u2028\u2029\u202f\u205f\u3000")  # what Unicode calls white space, and nothing more
WS_RUN = re.compile("[%s]+" % WS)
BREAKS = "\n\x0b\x0c\r\x85\u2028\u2029"  # every character that ends a line
LIMIT = 300
SHOWN = 80
STATES = ("done", "shown", "started", "open", "told", "dropped")
NUMBER_RE = re.compile(r"[1-9][0-9]*")  # a number in a command: digits with no zero in front
FORM = {"owner.msg": ("file", "sha", "chars"), "ask.new": ("msg", "spans", "words", "told", "note"),
        "ask.link": ("ask", "job"), "ask.proof": ("ask", "path", "sha", "note"),
        "ask.drop": ("ask", "msg", "span", "words")}


def _plain(text):
    """Text with every run of white space as one space and none at either end: two texts are the same
    words when this is equal for both."""
    return WS_RUN.sub(" ", text).strip(WS)


def _note(value):
    """True for a fitting note: text of 1 to 300 characters with no line break."""
    return isinstance(value, str) and 1 <= len(value) <= LIMIT and not any(c in BREAKS for c in value)


def _fits(text, quote):
    """Each stretch of text that is the same words as quote, as (start, end), in order of start."""
    words = _plain(quote)
    if words:
        pattern = re.compile("(?=(%s))" % WS_RUN.pattern.join(re.escape(w) for w in words.split(" ")))
        for m in pattern.finditer(text):
            yield m.start(1), m.end(1)


def _quoted(found, n, quote):
    """The first stretch of message n with the same words as quote, as (its span, its words); refused when none is."""
    text = found.readable(n)
    span = next(_fits(text, quote), None)
    if span is None:
        raise _absent(quote, n)
    return span, text[span[0]:span[1]]


def _pick(text, quote, covered):
    """The first stretch that fits quote and is not yet wholly covered, else the first that fits, else None."""
    first = None
    for span in _fits(text, quote):
        if 0 in covered[span[0]:span[1]]:
            return span
        first = first or span
    return first


def _ends(text, first, last, n):
    """The span of --from first --to last in message n: from the first stretch that fits first to the end
    of the first stretch that fits last and starts at or after its end. None when first is not in it."""
    start = next(_fits(text, first), None)
    if start is None:
        return None
    end = next((span for span in _fits(text, last) if span[0] >= start[1]), None)
    if end is None and next(_fits(text, last), None) is None:
        raise _absent(last, n)
    if end is None:
        raise Refused("the --to words %s do not come after the --from words %s in message %d"
                      % (_q(last), _q(first), n), "give --to words that stand after the --from words")
    return start[0], end[1]


def _absent(words, n):
    return Refused("the words %s are not in message %d" % (_q(words), n), "copy them exactly from mate heard %d" % n)


def _at(span, said, text):
    """True when span is [start, end] with 0 <= start < end and said is text. Unless text is None (a damaged
    message, where nothing that needs the text is asked) the span lies in text, starts and ends on a character
    that is not white space, and said is exactly the text there."""
    if not (type(span) is list and len(span) == 2 and all(type(x) is int for x in span) and type(said) is str):
        return False
    start, end = span
    return 0 <= start < end and (text is None or (end <= len(text) and text[start:end] == said and
                                                  said[0] not in WS and said[-1] not in WS))


def _uncovered(text, covered):
    """Each uncovered stretch as (start, end), in order: every longest run of places not covered that
    holds a letter or digit of any script, without the white space at its ends."""
    found, i = [], covered.find(0)
    while i >= 0:
        j = covered.find(1, i)
        j = len(text) if j < 0 else j
        run = text[i:j]
        if any(unicodedata.category(c)[0] in "LN" for c in run):
            found.append((i + len(run) - len(run.lstrip(WS)), i + len(run.rstrip(WS))))
        i = covered.find(0, j)
    return found


def _told_only(spans):
    """How many places lie in a span whose told is true and in no span whose told is false, for spans
    given as (start, end, told). Counted from the ends of the spans, so a span far out costs nothing."""
    marks = sorted(itertools.chain.from_iterable(((s, told, 1), (e, told, -1)) for s, e, told in spans))
    total, inside, last = 0, {True: 0, False: 0}, 0
    for place, told, step in marks:
        if inside[True] and not inside[False]:
            total += place - last
        inside[told] += step
        last = place
    return total


def _stored(home, n):
    """The bytes of heard/<n>.txt when it is a regular file in a real folder of the home, else None."""
    try:
        folder = os.open(os.path.join(home, HEARD), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        fd = os.open("%d.txt" % n, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except OSError:
        return None
    finally:
        os.close(folder)
    try:
        with open(fd, "rb") as f:
            return f.read() if stat.S_ISREG(os.fstat(fd).st_mode) else None
    except OSError:
        return None


class _Asks:
    """What the record says of the owner's messages and his asks, read in record order. A line of an ask
    counts only in the form the commands write and after the lines it names: any other is passed over.
    A message whose line or file is not as mate hear left it is damaged."""

    def __init__(self, home, events=None):
        self.home, self.texts, self.msgs, self.jobs, self.verdicts, self.states = home, {}, {}, {}, {}, {}
        self.runs = {}  # id: its verdict and piece 5 events, for its state
        self.asks, self.order, self.spans = {}, [], {}  # id: its data; (id, data) in order; msg: [(s, e, told)]
        self.links, self.proofs, self.drops, self.linked = {}, set(), set(), set()
        self.took = {}  # msg: [(s, e)], the words a drop, an allow, a give or an answer took from it as his own
        self.taken = {}  # msg: [(place, n, kind, s, e)], the events of those words, as mate heard N --taken lists them
        self.proved, self.dropped = {}, {}  # ask: [(path, sha)] of its proofs; ask: the message that dropped it
        events = _events(home) if events is None else events
        self.shared = {n for n, c in collections.Counter(ev["n"] for ev in events).items() if c > 1}
        self.place = {id(ev): i for i, ev in enumerate(events)}  # a line's place in the record, whatever its n
        moves = {"ask.new": self._new, "ask.link": self._link, "ask.proof": self._proof, "ask.drop": self._drop}
        said = _said(lambda: self, self.msgs)
        for ev in events:
            kind, d = ev["kind"], ev["data"]
            self.at = ev  # the event whose words take() records, for mate heard --taken
            if kind in ("job.new", "job.verdict") or kind in RUN_KINDS:
                if _counted(ev, self.jobs, self.verdicts, self.runs, said) and kind == "job.give" and d.get(
                        "from") == "owner":  # a give covers when it counts by P5
                    self.take(d.get("msg"), d.get("span"), d.get("words"))
            elif kind == "owner.msg":
                self.msgs.setdefault(ev["n"], ev)
            elif kind in moves and ev["job"] is None and _keys(d, FORM[kind]):
                moves[kind](ev["n"], *d.values())
            elif kind == "wall.allow" and ev["job"] is None and _keys(d, ALLOW_FORM):
                self._allow(*d.values())

    def text(self, n):
        """The text of message n, or None when it is damaged."""
        if n not in self.texts:
            self.texts[n] = self._read(n)
        return self.texts[n]

    def _read(self, n):
        ev = self.msgs[n]
        d = ev["data"]
        if n in self.shared or ev["job"] is not None or not _keys(d, FORM["owner.msg"]) or d["file"] != "%s/%d.txt" % (
                HEARD, n):
            return None
        raw = _stored(self.home, n)
        if raw is None or _sha(raw) != d["sha"]:  # only 64 lowercase hex digits can be equal to it
            return None
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return None
        return text if type(d["chars"]) is int and d["chars"] == len(text) else None

    def _new(self, n, msg, spans, words, told, note):
        if "a%d" % n in self.asks:  # of two ask.new lines of one n, the first that counts is the ask (P3)
            return
        if type(msg) is not int or msg not in self.msgs or type(told) is not bool or not (note is None or _note(note)):
            return
        if type(spans) is not list or type(words) is not list or not spans or len(spans) != len(words):
            return
        text = self.text(msg)
        if all(_at(span, said, text) and (told or span[1] - span[0] <= LIMIT) for span, said in zip(spans, words)):
            d = {"msg": msg, "spans": spans, "words": words, "told": told, "note": note}
            self.asks["a%d" % n] = d
            self.order.append(("a%d" % n, d))
            self.spans.setdefault(msg, []).extend((s, e, told) for s, e in spans)

    def _live(self, ask):
        return isinstance(ask, str) and ask in self.asks and not self.asks[ask]["told"] and ask not in self.drops

    def _link(self, n, ask, job):
        if self._live(ask) and isinstance(job, str) and job in self.jobs and job not in self.links.get(ask, ()):
            self.links.setdefault(ask, []).append(job)
            self.linked.add(job)

    def _proof(self, n, ask, path, sha, note):
        if self._live(ask) and isinstance(path, str) and os.path.isabs(path) and isinstance(sha, str) and (
                HASH_RE.fullmatch(sha) and (note is None or _note(note))):
            self.proofs.add(ask)
            self.proved.setdefault(ask, []).append((path, sha))

    def _drop(self, n, ask, msg, span, said):
        if isinstance(ask, str) and ask in self.asks and not self.asks[ask]["told"] and type(msg) is int and (
                msg in self.msgs and msg > self.asks[ask]["msg"] and self.text(msg) is not None and _at(
                    span, said, self.text(msg))):
            self.drops.add(ask)
            self.dropped[ask] = msg
            self.take(msg, span, said)

    def _allow(self, wall, act, msg, span, said):
        """A wall.allow covers as P4's rule for a hand line holds, as far as the record alone decides it."""
        if isinstance(wall, str) and WALL_RE.fullmatch(wall) and isinstance(act, str) and 1 <= len(act) <= LIMIT:
            self.take(msg, span, said)

    def take(self, msg, span, said):
        """Words an event took from a message that stands before it, not damaged, as his own: they cover."""
        if type(msg) is int and msg in self.msgs and self.text(msg) is not None and _at(span, said, self.text(msg)):
            self.took.setdefault(msg, []).append((span[0], span[1]))
            ev = getattr(self, "at", None)
            if ev is not None and (ev["kind"] != "job.give" or ev["job"] in self.jobs):
                self.taken.setdefault(msg, []).append((self.place[id(ev)], ev["n"], ev["kind"], span[0], span[1]))

    def state(self, aid, d):
        """The state of an ask: the first rule of the page that fits."""
        if d["told"]:
            return "told"
        if aid in self.drops:
            return "dropped"
        jobs = self.links.get(aid)
        if jobs:
            for job in jobs:
                if job not in self.states:
                    self.states[job] = _job_state(self.home, job, self.verdicts.get(job, []), self.runs.get(job, []))
            others = [job for job in jobs if job != LOOP_JOB]  # P9: a link to the job mate makes no ask done
            return "done" if others and all(self.states[job] == "pass" for job in others) else "started"
        return "shown" if aid in self.proofs else "open"

    def covered(self, n):
        """For each place of message n, 1 when it lies in a span of any ask of it or in words an event took from it
        as his own, else 0. An owner.answer covers once _Items has read it."""
        covered = bytearray(len(self.texts[n]))
        for start, end, _ in self.spans.get(n, ()):
            covered[start:end] = b"\1" * (end - start)
        for start, end in self.took.get(n, ()):
            covered[start:end] = b"\1" * (end - start)
        return covered

    def message(self, value):
        """The number of a known message, from an argument; refuses any other."""
        if not NUMBER_RE.fullmatch(value):
            raise Refused("%s is not a message number" % _q(value), "give it as digits with no zero in front, like 3")
        n = int(value)
        if n not in self.msgs:
            raise Refused("there is no message %s in the record" % _q(value),
                          "see the messages with mate show --kind owner.msg, or store one with mate hear FILE")
        return n

    def readable(self, n):
        """The text of message n; refuses a damaged one."""
        text = self.text(n)
        if text is None:
            raise Refused("message %d is damaged: heard/%d.txt or its owner.msg line is not as mate hear left them"
                          % (n, n),
                          "put heard/%d.txt back as it was stored, or store the message again with mate hear" % n)
        return text

    def ask(self, aid, verb=None):
        """The data of a known ask; refuses any other. With verb, also refuses one that is told or dropped."""
        if aid not in self.asks:
            raise Refused("there is no ask %s in the record" % _q(aid), "see the asks with mate asks")
        d = self.asks[aid]
        if verb and (d["told"] or aid in self.drops):
            raise Refused("ask %s is %s, so nothing is to be done for it" % (aid, "told" if d["told"] else "dropped"),
                          "%s an ask that is to be done, see mate asks" % verb)
        return d


def _by():
    """The caller's name as in mate log, refused before anything is read when it does not fit."""
    by = os.environ.get("MATE_BY") or "mate"
    if not BY_RE.fullmatch(by):
        raise Refused("MATE_BY %s is not %s" % (_q(by), HINTS["by"][0]), "set MATE_BY to a fitting name, or unset it")
    return by


def _restated(opts):
    note = opts.get("--note")
    if note is not None and not _note(note):
        raise Refused("--note must be 1 to 300 characters with no line break", "restate it on one shorter line")
    return note


def cmd_hear(home, args):
    words = _opts(args)[1]
    if len(words) != 1:
        raise Refused("mate hear takes one file, got %d words" % len(words),
                      "run mate hear FILE, or mate hear - to read standard input")
    raw = sys.stdin.buffer.read() if words[0] == "-" else _given("the message file", words[0])
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise Refused("the message is not valid UTF-8 at byte %d" % error.start, "save the message as UTF-8") from None
    if not text.strip(WS):
        raise Refused("the message has no character that is not white space",
                      "give a file that holds the owner's message")
    by = _by()
    heard = os.path.join(home, HEARD)
    if os.path.lexists(heard) and not stat.S_ISDIR(os.lstat(heard).st_mode):
        raise Refused("%s is not a real folder" % _q(heard), "move it out of the home")
    data = {"file": "%s/0.txt" % HEARD, "sha": _sha(raw), "chars": len(text)}

    def store(n):  # under the record lock, once n is known: the file is on disk before its event
        if _mkdir(heard):
            _sync_dir(home)
        path = os.path.join(heard, "%d.txt" % n)
        if os.path.lexists(path):  # left by a mate hear that died before its event: kept in torn, never deleted
            _sync_dir(_aside(home, path, "heard-%d" % n, ".txt"))
        _put(path, 0o600, raw)
        _sync_dir(heard)
        return dict(data, file="%s/%d.txt" % (HEARD, n))
    _say("heard %d: %d characters" % (append(home, "owner.msg", None, by, data, store), len(text)))


def cmd_heard(home, args):
    opts, words = _opts(args, (), ("--uncovered", "--taken"))
    if len(words) != 1:
        raise Refused("mate heard takes one message number, got %d words" % len(words), "run mate heard N")
    if "--uncovered" in opts and "--taken" in opts:
        raise Refused("--uncovered and --taken are given together", "give one of them")
    found = _Items(home).found  # an owner.answer covers only as piece 7 reads it
    n = found.message(words[0])
    text = found.readable(n)
    if "--taken" in opts:
        for _, e, kind, start, end in sorted(found.taken.get(n, ())):  # in the order of the record: its place
            _say("e%d\t%s\t%d\t%d" % (e, kind, start, end))
        return 0
    if "--uncovered" not in opts:
        sys.stdout.buffer.write(text.encode("utf-8"))  # the stored bytes: they were valid UTF-8
        return 0
    stretches = _uncovered(text, found.covered(n))
    for start, end in stretches:
        _say("%d-%d\t%s" % (start, end, _plain(text[start:end])))
    return 1 if stretches else 0


def _ask_add(home, args):
    opts, words = _opts(args, ("--msg", "--note"), ("--told",), many=("--quote", "--from", "--to"))
    _no_words("ask add", words)
    told, given = "--told" in opts, opts.get("many", [])
    if "--msg" not in opts:
        raise Refused("no --msg given", "give --msg N, the number of the message the ask comes from")
    if not given:
        raise Refused("no --quote given", "give the owner's words with --quote TEXT")
    pairs, i = [], 0
    while i < len(given):
        name, first = given[i]
        if name != "--quote" and not told:
            raise Refused("%s needs --told" % name, "give --quote TEXT, or add --told when nothing is to be done")
        if name == "--to":
            raise Refused("--to without a --from before it", "give --from TEXT --to TEXT as a pair")
        if name == "--from" and (i + 1 == len(given) or given[i + 1][0] != "--to"):
            raise Refused("--from without its --to", "give --to TEXT right after --from TEXT")
        pairs.append((first, given[i + 1][1] if name == "--from" else None))
        i += 2 if name == "--from" else 1
    note, by = _restated(opts), _by()
    _hold(home)
    found = _Items(home).found  # an owner.answer covers only as piece 7 reads it
    n = found.message(opts["--msg"])
    text = found.readable(n)
    covered, spans = found.covered(n), []
    for first, last in pairs:  # each span sees the ones before it as covered
        span = _pick(text, first, covered) if last is None else _ends(text, first, last, n)
        if span is None:
            raise _absent(first, n)
        if last is None and not told and span[1] - span[0] > LIMIT:
            raise Refused("a --quote covers %d characters of message %d, over the limit of %d"
                          % (span[1] - span[0], n, LIMIT),
                          "quote the words of the one thing asked, and give other things their own asks")
        covered[span[0]:span[1]] = b"\1" * (span[1] - span[0])
        spans.append(span)
    said = [text[start:end] for start, end in spans]
    data = {"msg": n, "spans": [list(span) for span in spans], "words": said, "told": told, "note": note}
    _guard(home, ["ask", "add"] + args, by, "ask.new", None, data)
    _say("ask a%d: %s" % (append(home, "ask.new", None, by, data), _plain(said[0])[:SHOWN]))


def _ask_link(home, args):
    opts, words = _opts(args, ("--job",))
    if len(words) != 1:
        raise Refused("mate ask link takes one ask id, got %d words" % len(words), "run mate ask link ID --job JOB")
    if "--job" not in opts:
        raise Refused("no --job given", "give --job JOB, the job that works on the ask")
    by = _by()
    _hold(home)
    found = _Asks(home)
    aid, job = words[0], opts["--job"]
    found.ask(aid, "link")
    if job not in found.jobs:
        raise Refused("there is no job %s in the record" % _q(job), "see mate job list, or make it with mate job new")
    if job in found.links.get(aid, ()):
        raise Refused("ask %s is linked to job %s already" % (aid, _q(job)), "leave it, or link another job")
    data = {"ask": aid, "job": job}
    _guard(home, ["ask", "link"] + args, by, "ask.link", None, data)
    append(home, "ask.link", None, by, data)
    _say("ask %s linked to %s" % (aid, job))


def _as_recorded(given):
    """The path of a proof as recorded: joined to the current folder as the system gives it, not as PWD names it,
    with . and .. worked out as text so that a link inside it is not followed, and no doubled slash, at the start
    too, and no slash at the end."""
    path = os.path.normpath(os.path.join(os.getcwd(), given))
    return "/" + path.lstrip("/")  # normpath keeps a doubled slash at the start


def _ask_proof(home, args):
    opts, words = _opts(args, ("--note",))
    if len(words) != 2:
        raise Refused("mate ask proof takes an ask id and a path, got %d words" % len(words),
                      "run mate ask proof ID PATH")
    note, by = _restated(opts), _by()
    _hold(home)
    _Asks(home).ask(words[0], "give a proof for")
    path = _as_recorded(words[1])
    sha = _file_sha(path, follow=True)
    if sha is None:
        raise Refused("%s does not exist or is not a readable file" % _q(path),
                      "give the path of a file that shows the work")
    data = {"ask": words[0], "path": path, "sha": sha, "note": note}
    _guard(home, ["ask", "proof"] + args, by, "ask.proof", None, data)
    append(home, "ask.proof", None, by, data)
    _say("ask %s shown: %s" % (words[0], path))


def _ask_drop(home, args):
    opts, words = _opts(args, ("--msg", "--quote"))
    if len(words) != 1:
        raise Refused("mate ask drop takes one ask id, got %d words" % len(words),
                      "run mate ask drop ID --msg M --quote TEXT")
    for option in ("--msg", "--quote"):
        if option not in opts:
            raise Refused("no %s given" % option, "run mate ask drop ID --msg M --quote TEXT with the owner's words")
    by = _by()
    _hold(home)
    found = _Asks(home)
    aid = words[0]
    d = found.ask(aid)
    if d["told"]:
        raise Refused("ask %s is told: nothing was to be done, so there is nothing to take back" % aid,
                      "leave it as it stands")
    m = found.message(opts["--msg"])
    if m <= d["msg"]:
        raise Refused("message %d is not later than message %d of ask %s" % (m, d["msg"], aid),
                      "give the later message in which the owner took the ask back")
    span, quoted = _quoted(found, m, opts["--quote"])
    data = {"ask": aid, "msg": m, "span": list(span), "words": quoted}
    _guard(home, ["ask", "drop"] + args, by, "ask.drop", None, data)
    append(home, "ask.drop", None, by, data)
    _say("ask %s dropped by message %d" % (aid, m))


def _ask_show(home, args):
    words = _opts(args)[1]
    if len(words) != 1:
        raise Refused("mate ask show takes one ask id, got %d words" % len(words), "run mate ask show ID")
    found = _Asks(home)
    aid = words[0]
    d = found.ask(aid)
    _say("ask %s %s" % (aid, found.state(aid, d)))
    for n in [d["msg"]] + ([found.dropped[aid]] if aid in found.dropped else []):
        _say("msg %d%s" % (n, " damaged" if found.text(n) is None else ""))
    for (start, end), said in zip(d["spans"], d["words"]):
        _say("%d-%d\t%s" % (start, end, _plain(said)))
    for job in found.links.get(aid, ()):
        _say("job %s %s" % (job, _job_state(home, job, found.verdicts.get(job, []), found.runs.get(job, []))))
    for path, sha in found.proved.get(aid, ()):
        _say("proof %s %s" % (_text(path), sha))
    if d["note"] is not None:
        _say("note: %s" % _text(d["note"]))


def cmd_ask(home, args):
    commands = _subs("ask")
    if not args or args[0] not in commands:
        raise Refused("mate ask needs one of add, link, proof, drop, show"
                      + (", not %s" % _q(args[0]) if args else ""),
                      "run mate ask add, mate ask link, mate ask proof, mate ask drop or mate ask show")
    return commands[args[0]](home, args[1:])


def cmd_asks(home, args):
    opts, words = _opts(args, ("--msg", "--state"), ("--check",))
    _no_words("asks", words)
    want = opts.get("--state")
    if want is not None and want not in STATES:
        raise Refused("--state %s is not a state of an ask" % _q(want), "give one of " + ", ".join(STATES))
    found = _Items(home).found  # an owner.answer covers only as piece 7 reads it
    msg = found.message(opts["--msg"]) if "--msg" in opts else None
    counts = dict.fromkeys(STATES, 0)
    for aid, d in found.order:
        state = found.state(aid, d)
        counts[state] += 1
        if (msg is None or d["msg"] == msg) and (want is None or state == want):
            _say("\t".join((aid, state, str(d["msg"]), _plain(d["words"][0])[:SHOWN])))
    over = sum(_told_only(spans) for n, spans in found.spans.items() if found.text(n) is not None)
    words, messages, damaged = 0, 0, []
    for n in found.msgs:
        text = found.text(n)
        if text is None:  # cannot be read: its words count for nothing
            damaged.append(n)
            continue
        stretches = _uncovered(text, found.covered(n))
        messages += 1 if stretches else 0
        words += sum(len(WS_RUN.split(text[start:end])) for start, end in stretches)
    unasked = [job for job in found.jobs if job not in found.linked]
    _say("asks: %d, done %d, shown %d, started %d, open %d, told %d over %d characters, dropped %d, "
         "uncovered %d words in %d messages" % (len(found.order), counts["done"], counts["shown"], counts["started"],
                                                 counts["open"], counts["told"], over, counts["dropped"], words,
                                                 messages))
    for job in unasked:
        _say("unasked\t%s\t%s" % (job, _text(found.jobs[job].get("title"))))
    for n in damaged:
        _say("damaged\t%d" % n)
    left = counts["open"] + counts["started"] + counts["shown"]
    return 1 if "--check" in opts and (left or words or unasked or damaged) else 0


# Piece 4: walls. A rule is a small program that can refuse a command and must name the road, the owner's rules
# live as such programs, and with every wall removed everything still runs.

WALLS, PROVED, HANDOVER = "walls", ".proved", "handover"
WALL_RE = re.compile(r"(?:[0-9][0-9]-[a-z0-9-]+|shell-quote)")
PARTS = ("", ".plant", ".plant.d")  # a wall's file, its plant and its plant home
WALL_SECONDS = 5
ALLOW_SECONDS = 86400
ALLOW_FORM = ("wall", "act", "msg", "span", "words")
MATE_PY = os.path.abspath(__file__)
AVAILABLE = os.path.join(os.path.dirname(MATE_PY), "walls-available")
NOT_UTF8 = re.compile("[\udc80-\udcff]")  # how Python keeps a byte of an argument that is not UTF-8


def _clean(text):
    """Text for the record: U+FFFD in place of each byte of an argument that was not UTF-8."""
    return NOT_UTF8.sub("\ufffd", text)


def _act(words):
    """The act as the record keeps it: its words joined by single spaces, of which the first 300 characters, and
    the SHA-256 of all of them joined, as bytes as they were given."""
    return _clean(" ".join(words))[:LIMIT], _sha(b" ".join(os.fsencode(word) for word in words))


def _when(t):
    """The time of an event as a moment in UTC, or None when its digits are no real date."""
    try:
        return datetime.datetime.strptime(t, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


def _bytes(path):
    """The bytes of a regular file that is not a link, else None."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        with open(fd, "rb") as f:
            return f.read() if stat.S_ISREG(os.fstat(fd).st_mode) else None
    except OSError:
        return None


def _wall_names(home):
    """Every name of wall form in <home>/walls/, in order of name as bytes; none when there is no walls/.
    A walls/ that is a link or not a folder is refused: no wall is led out of the home."""
    walls = os.path.join(home, WALLS)
    try:
        if not stat.S_ISDIR(os.lstat(walls).st_mode):
            raise Refused("%s is not a real folder" % _q(walls), "move it out of the home")
    except FileNotFoundError:
        return []
    return sorted((name for name in os.listdir(walls) if WALL_RE.fullmatch(name)), key=os.fsencode)


def _runnable(path):
    """True for a regular file, not a link, that may be run."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode) and os.access(path, os.X_OK)
    except OSError:
        return False


def _shut(name):
    return ("wall %s is not executable" % name,
            "make it a file that can be run, or take it out with mate wall drop %s" % name)


def _unsound(name):
    return ("wall %s is broken" % name,
            "fix it, prove it again with mate wall list, or take it out with mate wall drop %s" % name)


def _put_to(home, name, args, place, by, cwd):
    """Run one wall about one act, args being the kind and the act's words, with place as its MATE_HOME and its
    current folder. Return (exit code or None, first line of its standard output, whether it ran out of time)."""
    env = {"MATE_HOME": place, "MATE_PY": MATE_PY, "MATE_BY": by, "MATE_CWD": cwd}
    if "PATH" in os.environ:
        env["PATH"] = os.environ["PATH"]
    saved = io.BytesIO()
    code, _, why = _run(os.path.join(home, WALLS, name), env, WALL_SECONDS, saved, args, place, subprocess.DEVNULL)
    return code, saved.getvalue().split(b"\n", 1)[0], why == "timeout"


def _refusal(line):
    """(why, road) of a proper refusal line `<why>. Do: <road>`, with text on both sides, else None. A line that is
    not UTF-8 is read with U+FFFD for each byte that does not fit, never as broken (P4)."""
    why, sep, road = _clean(line.decode("utf-8", "surrogateescape")).partition(". Do: ")
    return (why, road) if sep and why.strip(WS) and road.strip(WS) else None


def _prove(home, name, by, cwd):
    """Put each plant of the wall to it alone, and once more at once when that try fails. Return (proved itself,
    plants refused, plants or None without a plant file, whether a run ran out of time)."""
    walls = os.path.join(home, WALLS)
    plant = os.path.join(walls, name + ".plant")
    if not os.path.lexists(plant):
        return True, 0, None, False
    raw = _bytes(plant)
    if raw is None:  # a plant that cannot be read is failed
        return False, 0, 0, False
    lines = [line for line in raw.split(b"\n") if line]
    place = os.path.join(walls, name + ".plant.d")
    place = place if os.path.lexists(place) else home
    late = False
    for _ in range(2):
        refused = 0
        for line in lines:
            kind, tab, act = line.partition(b"\t")
            if tab and kind in (b"mate", b"shell"):  # any other line is a plant that no wall passes
                args = [kind] + (act.split(b" ") if kind == b"mate" else [act])
                code, first, slow = _put_to(home, name, args, place, by, cwd)
                late = late or slow
                refused += code == 3 and _refusal(first) is not None
        if refused == len(lines):
            return True, refused, len(lines), late
    return False, refused, len(lines), late


def _version(walls, name):
    """What a proof is remembered by: the checksums of the wall's file, its plant and every file in its plant home.
    Times are not in it, so a file whose bytes are the same is no change."""
    h = hashlib.sha256()
    for path in (os.path.join(walls, name), os.path.join(walls, name + ".plant")):
        h.update(("%s\n" % (_file_sha(path) or os.path.lexists(path))).encode())
    place = os.path.join(walls, name + ".plant.d")
    if os.path.lexists(place):
        try:
            for rel, st in sorted(_tree(place), key=lambda entry: os.fsencode(entry[0])):
                path = os.path.join(place, rel)
                what = (_file_sha(path) if stat.S_ISREG(st.st_mode) else
                        os.readlink(path) if stat.S_ISLNK(st.st_mode) else "%o" % stat.S_IFMT(st.st_mode))
                if what is None:  # a file of it that cannot be checksummed
                    raise OSError
                h.update(os.fsencode("%s\0%s\n" % (rel, what)))
        except OSError:  # a plant home that cannot be read or checksummed counts as changed: no version repeats
            h.update(os.urandom(16))
    return h.hexdigest()


def _memory(walls):
    """What walls/.proved remembers, {name: {version, ok, refused, total}}; nothing when it is gone or unreadable."""
    raw = _bytes(os.path.join(walls, PROVED))
    try:
        seen = json.loads(raw.decode("utf-8")) if raw is not None else {}
    except (ValueError, RecursionError):
        return {}
    return seen if isinstance(seen, dict) else {}


def _remember(walls, name, entry):
    """Keep entry as what walls/.proved holds for the wall, or with None forget it. The file is written whole and
    put in place under a lock of the walls folder, and it is never made only to forget."""
    fd = os.open(walls, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        seen = _memory(walls)
        if entry is None and name not in seen:
            return
        if entry is None:
            del seen[name]
        else:
            seen[name] = entry
        tmp, path = tempfile.mkstemp(prefix=PROVED + "-", dir=walls)
        try:
            os.fchmod(tmp, 0o600)
            _write_at(tmp, json.dumps(seen, sort_keys=True).encode("utf-8"), 0)
        finally:
            os.close(tmp)
        os.replace(path, os.path.join(walls, PROVED))
        _sync(fd)
    finally:
        os.close(fd)


def _proof(home, name, by, cwd):
    """Prove the wall now and remember the result, unless a run of the proof ran out of time: then nothing is
    remembered, and the wall proves itself again before the next act. Return (ok, refused, total)."""
    walls = os.path.join(home, WALLS)
    version = _version(walls, name)  # taken before the runs, so a change during them is seen next time
    ok, refused, total, late = _prove(home, name, by, cwd)
    _remember(walls, name, None if late else {"version": version, "ok": ok, "refused": refused, "total": total})
    return ok, refused, total


def _proven(home, name, by, cwd):
    """Whether the wall proves itself: as remembered for its present version, else by a proof now."""
    walls = os.path.join(home, WALLS)
    seen = _memory(walls).get(name)
    if isinstance(seen, dict) and seen.get("version") == _version(walls, name) and type(seen.get("ok")) is bool:
        return seen["ok"]
    return _proof(home, name, by, cwd)[0]


def _answer(home, name, kind, words, by, cwd):
    """One wall's answer about one act: (None, its note or None, False) when it has no objection, else
    ((why, road), None, whether an allow can let the act past it)."""
    if not _runnable(os.path.join(home, WALLS, name)):
        return _shut(name), None, False
    if not _proven(home, name, by, cwd):
        return _unsound(name), None, False
    code, line, _ = _put_to(home, name, [kind] + words, home, by, cwd)
    if code == 0:
        return None, (line if line.startswith(b"note: ") else None), False
    refusal = _refusal(line) if code == 3 else None
    return refusal or _unsound(name), None, refusal is not None


def _spent(events):
    """The allows a wall.pass has spent: their n."""
    return {ev["data"].get("allow") for ev in events
            if ev["kind"] == "wall.pass" and type(ev["data"].get("allow")) is int}


def _allowed(home, name, words):
    """The n of the oldest allow that lets this act past this wall: its act is the act's words joined by single
    spaces, cleaned, character for character, it is not spent by a wall.pass, not more than 86,400 seconds old, and
    its line has the form mate allow writes, each key once, with the owner's words where it says they are. Else
    None. The record is read under the home lock, which is let go before the next wall runs."""
    text = _clean(" ".join(words))  # U+FFFD for each byte that does not fit (P4)
    if not 1 <= len(text) <= LIMIT:  # empty or too long to be allowed
        return None
    events = _events(home)
    found, now = _Asks(home, events), _now()
    spent = _spent(events)
    place = found.place
    for i, ev in enumerate(events):
        d = ev["data"]
        if ev["kind"] != "wall.allow" or ev["job"] is not None or not _keys(d, ALLOW_FORM) or ev["n"] in spent:
            continue  # a line that repeats a key opens nothing, as it covers nothing (P4, P1)
        msg, began = d["msg"], _when(ev["t"])  # the message heard before this line, by place in the record
        said = found.text(msg) if type(msg) is int and msg in found.msgs and place[id(found.msgs[msg])] < i else None
        if (d["wall"] == name and d["act"] == text and said is not None and _at(d["span"], d["words"], said)
                and _young(began, now)):
            return ev["n"]
    return None


def _young(began, now):
    """True for an allow whose event is no more than 86,400 seconds old by its t, in whole seconds (P4)."""
    return began is not None and math.floor((now - began).total_seconds()) <= ALLOW_SECONDS


def _still(events, n):
    """True while the allow n is unspent and young, as the second look of the wall ask finds it (P4)."""
    now = _now()
    return n not in _spent(events) and any(ev["kind"] == "wall.allow" and ev["n"] == n and _young(_when(ev["t"]), now)
                                           for ev in events)


def _room(home, kind, job, by, data, ahead=0):
    """Refuse, before any wall is asked, an event the record would refuse as too long at its next n plus ahead."""
    fd = os.open(os.path.join(home, RECORD), os.O_RDONLY | os.O_NOFOLLOW)
    try:
        size = os.fstat(fd).st_size
        end, last = _tail(fd, size)
    finally:
        os.close(fd)
    n = parse(last)[0]["n"] if last is not None else 0
    _line(n + (2 if end < size else 1) + ahead, _now(), kind, job, by, data, ZERO)


def _refuse(home, name, kind, words, why, road):
    """Write wall.refuse past the walls and return (wall, why, road). A why too long for the record is no proper
    answer: the wall is broken for this act."""
    act, sha = _act(words)
    data = {"wall": name, "kind": kind, "act": act, "sha": sha, "why": why}
    try:
        _room(home, "wall.refuse", None, "mate", data)
    except Refused:
        why, road = _unsound(name)
        data["why"] = why
    append(home, "wall.refuse", None, "mate", data)
    return name, why, road


def _pass(home, kind, words, by):
    """Ask every wall of the home about one act, in order of name: the first that refuses ends the asking. Return
    None when the act may go on, its allows spent and its notes printed, else (wall, why, road), with the event
    wall.refuse written past the walls."""
    cwd, passed, notes = os.getcwd(), [], []
    for name in _wall_names(home):
        if not os.path.lexists(os.path.join(home, WALLS, name)):  # taken out since the ask began: gone, not asked
            continue
        refusal, note, allowable = _answer(home, name, kind, words, by, cwd)  # no lock of the home held meanwhile
        allow = _allowed(home, name, words) if allowable else None
        if refusal is not None and allow is None:
            return _refuse(home, name, kind, words, *refusal)
        if refusal is not None:
            passed.append((name, allow, refusal))
        elif note is not None:
            notes.append(note)
    if passed:
        with _locked(home):  # the allows still unspent, and their wall.pass written, under one hold of the lock
            events, chosen = _events(home), []
            for name, allow, refusal in passed:
                if not _still(events, allow):  # spent or run out meanwhile: the first other allow that still counts
                    allow = _allowed(home, name, words)
                    if allow is None:  # none: refused as that wall refuses any other act
                        return _refuse(home, name, kind, words, *refusal)
                chosen.append((name, allow))
            for name, allow in chosen:
                append(home, "wall.pass", None, by, {"wall": name, "kind": kind, "act": _clean(" ".join(words)),
                                                     "allow": allow})
    sys.stderr.flush()
    for note in notes:
        sys.stderr.buffer.write(note + b"\n")
    sys.stderr.buffer.flush()
    return None


def _guard(home, words, by, kind, job, data):
    """Ask the walls about the mate command `words`, which is to append this event, once its own page has nothing
    against it and before it changes anything. With no wall in the home nothing is asked and nothing is made."""
    _ready(kind, job, by, data)
    if not _wall_names(home):
        return
    _room(home, kind, job, by, data)
    refusal = _pass(home, "mate", words, by)
    if refusal is not None:
        raise Refused(*refusal[1:])


def _wall_list(home, args):
    _no_words("wall list", _opts(args)[1])
    names, by, broken = _wall_names(home), os.environ.get("MATE_BY") or "mate", False
    cwd = os.getcwd() if names else None
    for name in names:
        if not _runnable(os.path.join(home, WALLS, name)):
            ok, row = False, "broken\tnot executable"
        else:
            ok, refused, total = _proof(home, name, by, cwd)
            plants = "no plant" if total is None else "plants %d/%d" % (refused, total)
            row = "%s\t%s" % ("ok" if ok else "broken", plants)
        _say("%s\t%s" % (name, row))
        broken = broken or not ok
    return 1 if broken else 0


def _shipped(name):
    """A wall of walls-available as (its bytes, its plant's bytes or None, its plant home or None as a list of
    (path, bytes or None for a folder), each folder first). Refuses a name that is not there, and anything in
    what would be copied that is a link or not a plain file or folder."""
    source = os.path.join(AVAILABLE, name)
    wall = _bytes(source) if WALL_RE.fullmatch(name) else None
    if wall is None:
        there = sorted(n for n in os.listdir(AVAILABLE) if WALL_RE.fullmatch(n)) if os.path.isdir(AVAILABLE) else []
        raise Refused("there is no wall %s in %s" % (_q(name), _q(AVAILABLE)),
                      "add one of the walls there: " + ", ".join(there) if there else "put the wall there first")
    plant, place = _bytes(source + ".plant"), None
    bad = Refused("%s holds a link or something that is not a plain file or folder" % _q(source + ".plant*"),
                  "fix the wall in walls-available, or add another")
    if plant is None and os.path.lexists(source + ".plant"):
        raise bad
    top = source + ".plant.d"
    if os.path.lexists(top):
        if not stat.S_ISDIR(os.lstat(top).st_mode):
            raise bad
        place = []
        for rel, st in _tree(top):
            content = None if stat.S_ISDIR(st.st_mode) else _bytes(os.path.join(top, rel))
            if content is None and not stat.S_ISDIR(st.st_mode):
                raise bad
            place.append((rel, content))
    return wall, plant, place


def _wall_add(home, args):
    words = _opts(args)[1]
    if len(words) != 1:
        raise Refused("mate wall add takes one wall name, got %d words" % len(words), "run mate wall add NAME")
    name, by = words[0], _by()
    wall, plant, place = _shipped(name)
    walls = os.path.join(home, WALLS)
    _hold(home)
    _wall_names(home)  # refuses a walls/ that is not a real folder
    if os.path.lexists(os.path.join(walls, name)):
        raise Refused("a wall %s is in the home already" % name,
                      "leave it, or take it out first with mate wall drop %s" % name)
    for path in (os.path.join(walls, name + suffix) for suffix in PARTS[1:]):
        if os.path.lexists(path):
            raise Refused("%s is in the home without its wall" % _q(path), "move it out of the home's walls folder")
    data = {"wall": name, "sha": _sha(wall)}
    _guard(home, ["wall", "add"] + args, by, "wall.add", None, data)
    made = [home, walls] if _mkdir(walls) else [walls]  # the folders whose new names must reach the disk
    if place is not None:
        top = os.path.join(walls, name + ".plant.d")
        _mkdir(top)
        made.append(top)
        for rel, content in place:
            if content is None:
                _mkdir(os.path.join(top, rel))
                made.append(os.path.join(top, rel))
            else:
                _put(os.path.join(top, rel), 0o600, content)
    if plant is not None:
        _put(os.path.join(walls, name + ".plant"), 0o600, plant)
    _put(os.path.join(walls, name), 0o700, wall)  # last, so the wall stands only with its plant beside it
    for folder in made:
        _sync_dir(folder)
    append(home, "wall.add", None, by, data)
    _say("wall %s added" % name)


def _tear(home, walls, name):
    """Move the wall, its plant and its plant home, unchanged, to torn/<stamp>-wall-<name>, the same with .plant
    and with .plant.d, and -2, -3 and so on after the name when one of those names is taken."""
    torn = os.path.join(home, TORN)
    if _mkdir(torn):
        _sync_dir(home)
    stem = os.path.join(torn, "%s-wall-%s" % (_now().strftime("%Y%m%dT%H%M%SZ"), name))
    for i in itertools.count(1):
        base = stem + ("-%d" % i if i > 1 else "")
        if not any(os.path.lexists(base + suffix) for suffix in PARTS):
            break
    for suffix in PARTS:  # the wall first, so it stops refusing before anything else moves
        if os.path.lexists(os.path.join(walls, name + suffix)):
            os.rename(os.path.join(walls, name + suffix), base + suffix)
    _sync_dir(walls)
    _sync_dir(torn)


def _wall_drop(home, args):
    words = _opts(args)[1]
    if len(words) != 1:
        raise Refused("mate wall drop takes one wall name, got %d words" % len(words), "run mate wall drop NAME")
    name, by = words[0], _by()
    if by.startswith("worker-"):  # P17 A.26: a try's worker never takes an owner's wall down
        raise Refused("a worker cannot drop a wall", "ask the owner with a question")
    walls = os.path.join(home, WALLS)
    _hold(home)
    if name not in _wall_names(home):
        raise Refused("there is no wall %s in %s" % (_q(name), _q(walls)), "see the walls with mate wall list")
    path = os.path.join(walls, name)
    if not _runnable(path):
        broken = True
    elif not os.path.lexists(path + ".plant"):
        broken = None
    else:  # proved at this moment, whatever was remembered
        broken = not _prove(home, name, by, os.getcwd())[0]
    data = {"wall": name, "sha": _file_sha(path), "broken": broken}
    _tear(home, walls, name)
    _remember(walls, name, None)
    append(home, "wall.drop", None, by, data)
    _say("wall %s dropped" % name)


def _wall_ask(home, args):
    words = _opts(args)[1]
    if len(words) != 2 or words[0] != "shell":
        raise Refused("mate wall ask takes the word shell and one command line as one argument",
                      "run mate wall ask shell LINE, with the line in quotes")
    by, line, cwd = _by(), words[1], os.getcwd()
    if line.startswith("-"):  # read as an option, as P1 reads every argument: such a line is not run
        raise Refused("the line %s starts with - and is read as an option" % _q(_clean(line)[:LIMIT]),
                      "do not run that line; ask about a line that does not start with -")
    data = {"line": _clean(line)[:LIMIT], "sha": _sha(os.fsencode(line)), "cwd": _clean(cwd)}
    refusal = _pass(home, "shell", [line], by) if _wall_names(home) else None
    if refusal is not None:
        sys.stderr.write("refused: %s. Do: %s\nwall: %s\n" % (refusal[1], refusal[2], refusal[0]))
        return 2
    append(home, "shell.line", None, by, data)


def cmd_wall(home, args):
    commands = _subs("wall")
    if not args or args[0] not in commands:
        raise Refused("mate wall needs one of list, add, drop, ask" + (", not %s" % _q(args[0]) if args else ""),
                      "run mate wall list, mate wall add NAME, mate wall drop NAME or mate wall ask shell LINE")
    return commands[args[0]](home, args[1:])


def cmd_allow(home, args):
    opts, words = _opts(args, ("--act", "--msg", "--quote"))
    if len(words) != 1:
        raise Refused("mate allow takes one wall name, got %d words" % len(words),
                      "run mate allow WALL --act TEXT --msg N --quote TEXT")
    for option in ("--act", "--msg", "--quote"):
        if option not in opts:
            raise Refused("no %s given" % option, "run mate allow WALL --act TEXT --msg N --quote TEXT")
    name, act, by = words[0], opts["--act"], _by()
    if not 1 <= len(act) <= LIMIT or _clean(act) != act:
        raise Refused("--act must be 1 to 300 characters of text", "give the act's words joined by single spaces")
    _hold(home)
    if name not in _wall_names(home):
        raise Refused("there is no wall %s in the home" % _q(name), "see the walls with mate wall list")
    found = _Asks(home)
    n = found.message(opts["--msg"])
    span, quoted = _quoted(found, n, opts["--quote"])
    data = {"wall": name, "act": act, "msg": n, "span": list(span), "words": quoted}
    _ready("wall.allow", None, by, data)
    _room(home, "wall.allow", None, by, data)  # its own refusals first: a refused allow runs no wall
    if not _runnable(os.path.join(home, WALLS, name)):  # proved first, as before an act
        broken = _shut(name)
    else:
        broken = None if _proven(home, name, by, os.getcwd()) else _unsound(name)
    append(home, "wall.allow", None, by, data)
    if broken is not None:
        sys.stderr.write("note: %s, so this allow opens nothing yet. Do: %s\n" % broken)


STRETCH_KEYS = {"stretch.start": ("session",), "stretch.end": ("session", "file", "sha", "minutes")}


def _stretches(events):
    """The stretch.start and stretch.end lines that count by P4, in record order: the keys the command writes in its
    order, null as job, a real date as t; a start's session a job id; an end's session that of the latest start
    that counts with no end that counts after it, its file handover/<n>.md, its sha 64 lowercase hex digits, its
    minutes a whole number from 0. Any other line starts and ends nothing."""
    found, start = [], None
    for ev in events:
        kind, d = ev["kind"], ev["data"]
        if kind not in STRETCH_KEYS or ev["job"] is not None or not _keys(d, STRETCH_KEYS[kind]) or not isinstance(
                ev["t"], str) or _when(ev["t"]) is None:
            continue
        if kind == "stretch.start" and isinstance(d["session"], str) and JOB_RE.fullmatch(d["session"]):
            found.append(ev)
            start = ev
        elif kind == "stretch.end" and start is not None and d["session"] == start["data"]["session"] and (
                d["file"] == "%s/%d.md" % (HANDOVER, ev["n"]) and isinstance(d["sha"], str) and HASH_RE.fullmatch(
                    d["sha"]) and type(d["minutes"]) is int and d["minutes"] >= 0):
            found.append(ev)
            start = None
    return found


def _stretch(events):
    """The latest stretch.start that counts, or None, and whether a stretch.end that counts stands after it."""
    start, ended = None, False
    for ev in _stretches(events):
        if ev["kind"] == "stretch.start":
            start, ended = ev, False
        else:
            ended = True
    return start, ended


def cmd_start(home, args):
    opts, words = _opts(args, ("--session",))
    _no_words("start", words)
    if "--session" not in opts:
        raise Refused("no --session given", "give --session ID, the id of this session")
    sid, by = opts["--session"], _by()
    if not JOB_RE.fullmatch(sid):
        raise Refused("--session %s is not %s" % (_q(sid), HINTS["job"][0]), "give a session id like s-1210-1")
    _hold(home)
    if any(ev["kind"] == "stretch.start" and ev["data"]["session"] == sid for ev in _stretches(_events(home))):
        raise Refused("session %s started a stretch already" % sid,
                      "hand over with mate handover FILE and go on in a fresh session with mate start --session ID")
    append(home, "stretch.start", None, by, {"session": sid})
    _say("stretch started: %s" % sid)


def cmd_handover(home, args):
    words = _opts(args)[1]
    if len(words) != 1:
        raise Refused("mate handover takes one file, got %d words" % len(words), "run mate handover FILE")
    raw, by = _given("the handover file", words[0]), _by()
    if not raw:
        raise Refused("the handover file %s is empty" % _q(words[0]), "write the handover into it first")
    folder = os.path.join(home, HANDOVER)
    if os.path.lexists(folder) and not stat.S_ISDIR(os.lstat(folder).st_mode):
        raise Refused("%s is not a real folder" % _q(folder), "move it out of the home")
    _hold(home)
    start, ended = _stretch(_events(home))
    if start is None:
        raise Refused("no stretch was started", "start one with mate start --session ID")
    if ended:
        raise Refused("the current stretch has ended already", "go on in a fresh session with mate start --session ID")
    began = _when(start["t"])
    if began is None:
        raise Refused("the time of the current stretch is no real date",
                      "go on in a fresh session with mate start --session ID")
    minutes = math.floor((_now() - began).total_seconds()) // 60
    data = {"session": start["data"].get("session"), "file": "%s/0.md" % HANDOVER, "sha": _sha(raw),
            "minutes": minutes}

    def store(n):  # under the record lock, once n is known: the file is on disk before its event
        if _mkdir(folder):
            _sync_dir(home)
        path = os.path.join(folder, "%d.md" % n)
        if os.path.lexists(path):  # left by a handover that died before its event: kept in torn, never deleted
            _sync_dir(_aside(home, path, "handover-%d" % n, ".md"))
        _put(path, 0o600, raw)
        _sync_dir(folder)
        return dict(data, file="%s/%d.md" % (HANDOVER, n))
    n = append(home, "stretch.end", None, by, data, store)
    _say("handed over at %d minutes: %s/%d.md" % (minutes, HANDOVER, n))

# Piece 5: the runner. A job has no way to die quietly: it is tried until its check passes, and everything that can
# stop it short of that has a name, a record line and a road on.

RUN_KEYS = ("workers", "tries", "try_seconds", "deadline_seconds", "wait_seconds")
# P18 C.8: with or without `probed`, the probe of mate job new that passed: {engine_sha, boot, at}, the last key.
ROOM_FORMS = tuple(NEW_KEYS + RUN_KEYS + ROOM_KEYS + ask + probed for ask in ((), ASK_KEYS)
                   for probed in ((), ("probed",)))
RUN_KINDS = ("job.try", "job.exit", "job.wait", "job.park", "job.stall", "job.spent", "job.start", "job.stop",
             "job.give")
COUNTED = ("done", "broke", "timeout", "lost")  # the ends of a try that count against the budget
RESTS = {"pass": 0, "spent": 1, "tampered": 3, "parked": 5, "stopped": 6}  # a rest and the exit of mate run
ID_MAX, QUESTION_MAX, QUESTIONS = 26, 4000, 3
BY_MOST = 40  # P1: a by, worker-<job>-<k> among them, is 40 characters at most
WAIT_TOP, HOUR, STOP_SECONDS = 900, 3600, 10
NOT_NOW, ASKING = 75, 76
DIGIT_RUN = re.compile(rb"[0-9]+")
OUT_FILE = re.compile(r"out/check-([1-9][0-9]*)\.txt")
STALL = "stall: the last three checks failed in the same way"
PIDFILE = "runner.pid"


class Stopped(BaseException):
    """The signal of mate job stop reached the runner: it kills its worker's group and ends with 6."""


_STOPPING = []  # set by the first signal of mate job stop: Stopped is raised once, never a second time


def _on_stop(signum, frame):
    if not _STOPPING:
        _STOPPING.append(signum)
        raise Stopped()


def _number_in(v, low, high=None):
    """True for a whole number from low, up to high when given: an int, not a bool."""
    return type(v) is int and v >= low and (high is None or v <= high)


def _run_form(data):
    """True when the five keys of piece 5 in a job.new hold what mate job new could write."""
    return (type(data["workers"]) is list and all(isinstance(w, str) and w for w in data["workers"])
            and _number_in(data["tries"], 1) and _number_in(data["try_seconds"], 1, 5400)
            and _number_in(data["deadline_seconds"], 1) and _number_in(data["wait_seconds"], 1, WAIT_TOP))


def _digits(opts, name, low, high=None):
    """The value of a number option, digits only, from low and up to high; refuses anything else."""
    value = opts[name]
    if not (WHOLE_RE.fullmatch(value) and int(value) >= low and (high is None or int(value) <= high)):
        top = "" if high is None else " to %d" % high
        raise Refused("%s %s is not a whole number from %d%s" % (name, _q(value), low, top),
                      "give %s digits only, from %d%s" % (name, low, top))
    return int(value)


def _run_options(opts):
    """The five keys of piece 5 for job.new, in order, or {} when none of the five options was given."""
    workers = [value for name, value in opts.get("many", []) if name == "--worker"]
    named = ("--tries", "--try-seconds", "--deadline-seconds", "--wait-seconds")
    if not workers and not any(name in opts for name in named):
        return {}
    if not all(workers):
        raise Refused("a --worker is empty", "give each --worker a command to run")
    given = dict({"--tries": "5", "--try-seconds": "1800", "--deadline-seconds": "86400", "--wait-seconds": "5"},
                 **{name: opts[name] for name in named if name in opts})
    return {"workers": workers, "tries": _digits(given, "--tries", 1),
            "try_seconds": _digits(given, "--try-seconds", 1, 5400),
            "deadline_seconds": _digits(given, "--deadline-seconds", 1),
            "wait_seconds": _digits(given, "--wait-seconds", 1, WAIT_TOP)}


def _folder_fd(folder):
    """An open handle on the folder itself, not through a link, or None when it is not there as a folder."""
    try:
        return os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return None


def _take(fd):
    """Take the lock on an open folder without waiting; False when another holds it."""
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


def _run_lock(folder):
    """The job's run lock, taken, as an open handle on the job folder; None when another holds it."""
    fd = _folder_fd(folder)
    if fd is None:
        raise Refused("the job folder %s is gone, or is a link or not a folder" % _q(folder),
                      "put the job's folder back as mate job new made it, or make a new job")
    if _take(fd):
        return fd
    os.close(fd)
    return None


def _running(folder):
    """True while a runner holds the job's run lock. Asked with a shared lock, let go at once."""
    fd = _folder_fd(folder)
    if fd is None:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(fd)


def _stop_held(folder):
    """True while a mate job stop holds the job's stop lock, the lock on out/. Asked with a shared lock, let go at
    once. No out/ there as a folder: no stop holds it."""
    return _running(os.path.join(folder, "out"))


def _no_stop(jid, folder):
    """Refuse a start of a job whose stop lock is held; asked under the run lock, before anything is written."""
    if _stop_held(folder):
        raise Refused("a stop is ending job %s" % jid, "wait for that stop to end, then mate spawn %s" % jid)


def _stop_lock(jid, folder):
    """Take the job's stop lock, the lock on the folder out/, made first when it is gone, and return its handle. A
    stop holds it from before its first signal until its job.stop stands or it ends refused. Another stop that holds
    it refuses this one. A keeper, a spawn or a run asks it for a moment only, so a take that fails is tried again
    for a fifth of a second before it counts as held. When out/ is not a folder or cannot be made, the stop goes on
    without it, says so on standard error, and None is returned."""
    out = os.path.join(folder, "out")
    try:
        if _mkdir(out):
            _sync_dir(folder)
    except OSError:
        pass  # cannot be made: found below as not a folder
    fd = _folder_fd(out)
    if fd is None:
        sys.stderr.write("stop lock not held: out/ cannot be locked, %s\n" % jid)
        return None
    end = time.monotonic() + 0.2
    while not _take(fd):
        if time.monotonic() >= end:
            os.close(fd)
            raise Refused("a stop of %s is under way" % jid, "wait for the stop that is under way to end")
        time.sleep(0.01)
    return fd


def _latest(story, kinds):
    """The index of the latest event of story whose kind is one of kinds, or -1."""
    for i in range(len(story) - 1, -1, -1):
        if story[i]["kind"] in kinds:
            return i
    return -1


def _after(story, i, kind):
    """True when an event of this kind stands in story after index i."""
    return any(ev["kind"] == kind for ev in story[i + 1:])


def _rest(story):
    """spent, parked or stopped by the latest of the job's job.spent, job.park and job.stop, when no job.start stands
    after it and, for spent and parked, no job.give either; else None."""
    i = _latest(story, ("job.spent", "job.park", "job.stop"))
    if i < 0 or _after(story, i, "job.start"):
        return None
    kind = story[i]["kind"]
    if kind != "job.stop" and _after(story, i, "job.give"):
        return None
    return {"job.spent": "spent", "job.park": "parked", "job.stop": "stopped"}[kind]


def _job_state(home, jid, done, story, held=True):
    """A job's state with piece 5, the first rule that fits. Without held the run lock is not looked at."""
    folder = os.path.join(home, JOBS, jid)
    state = _state(folder, done)
    if not any(ev["kind"] == "job.try" for ev in story):  # stopped before it ever tried, until started again
        stopped = _latest(story, ("job.stop",))
        return "stopped" if stopped >= 0 and not _after(story, stopped, "job.start") else _parked(story) or state
    if held and _running(folder):
        return "running"
    if state in ("pass", "tampered", "unproven", "unchecked"):
        return state
    return _rest(story) or state


def _parked(story):
    """P5's park rule, after the stop rule, for a job that never tried: parked while no job.give and no job.start of
    the job stands after its last job.park; else None."""
    i = _latest(story, ("job.park",))
    return "parked" if i >= 0 and not (_after(story, i, "job.give") or _after(story, i, "job.start")) else None


def _workers(new, story):
    """The job's list of workers: those of its job.new, then each one a job.give added."""
    found = list(new.get("workers") or [])
    for ev in story:
        if ev["kind"] == "job.give" and isinstance(ev["data"].get("worker"), str) and ev["data"]["worker"]:
            found.append(ev["data"]["worker"])
    return found


def _fit_to_run(home, command, words):
    """Return (id, job.new data, job folder) of a job that mate run or mate spawn may start; refuse any other."""
    _jobs_real(home)
    jid, new, _, story = _known(home, command, words)
    if len(new) in (len(NEW_KEYS), len(NEW_KEYS) + 1):
        raise Refused("job %s has no worker: its job.new holds the seven keys of piece 2" % jid,
                      "make the job again with mate job new ID ... --worker COMMAND")
    if _route_on() and new.get("ask") is None:
        raise Refused("job %s has no --ask mark while the route switch is on" % jid,
                      "make the job again with --ask specified or --ask open")
    if not _workers(new, story):
        raise Refused("job %s has no worker" % jid, "give it one with mate job give %s --worker COMMAND" % jid)
    if len(jid) > ID_MAX:
        raise Refused("job id %s is %d characters, over %d, so worker-<job>-<k> cannot be a by"
                      % (jid, len(jid), ID_MAX),
                      "make the job again with a shorter id")
    k = _next_k(story)  # the same holds for k as for the id (P5)
    if _name_long(jid, k):
        raise _name_refused(jid, k)
    return jid, new, os.path.join(home, JOBS, jid)


def _next_k(story):
    """The number of the job's next try: one more than the highest k of its job.try events, as _Book counts it."""
    return 1 + max([ev["data"]["k"] for ev in story if ev["kind"] == "job.try" and type(ev["data"].get("k")) is int]
                   + [0])


def _name_long(jid, k):
    """True when try k of the job would make worker-<job>-<k> longer than a by may be (P5)."""
    return len("worker-%s-%d" % (jid, k)) > BY_MOST


def _name_refused(jid, k):
    """The refusal of mate run and mate spawn when the next try's worker name would be too long (P5)."""
    return Refused("try %d of job %s would make its worker's name longer than %d characters" % (k, jid, BY_MOST),
                   "make the job again with mate job new")


def _lock_held(jid):
    """The refusal of mate run and mate spawn of a job whose run lock is held, whoever holds it (P5)."""
    return Refused("the run lock of job %s is held" % jid, "wait for the run lock of job %s to be free" % jid)


def _no_unchecked(jid, new):
    """Refuse a job made with --unchecked: asked only after the look at the rest, so one that rests ends with its
    rest's code (P5)."""
    if new.get("unchecked") is not None:
        raise Refused("job %s was made with --unchecked and can never pass, so there is nothing to try for" % jid,
                      "make a job with --check PATH to run it")


def _out_real(folder):
    """False when the job's out/ is there as a link or anything but a folder; an out/ that is gone is made again."""
    try:
        return stat.S_ISDIR(os.lstat(os.path.join(folder, "out")).st_mode)
    except FileNotFoundError:
        return True


def _out_refused(folder):
    """The refusal of mate run and mate spawn for a job whose out/ is a link or not a folder (P5)."""
    out = os.path.join(folder, "out")
    return Refused("%s is a link or not a folder" % _q(out), "put a real folder at %s and start it again" % _q(out))


def _ask_walls(home, words, by):
    """Ask the walls once, as the caller, about the mate command words; refuse as P4 says when one refuses."""
    if _wall_names(home):
        refusal = _pass(home, "mate", words, by)
        if refusal is not None:
            raise Refused(*refusal[1:])


def _out_dir(folder):
    """An open handle on the job's out/ itself, made when it is gone; None when out/ is a link or no folder at this
    moment: then nothing of the job is written there, and no link is followed (P2)."""
    if _mkdir(os.path.join(folder, "out")):
        _sync_dir(folder)
    return _folder_fd(os.path.join(folder, "out"))


def _out_file(folder, name):
    """Make out/<name> anew, mode 0600, and return its handle. Whatever stands there is taken away first, a link
    never followed and a folder with what it holds (P5, the hint), so a worker cannot keep the job from running.
    None when out/ is not a real folder at this moment: the file is left out."""
    out = _out_dir(folder)
    if out is None:
        return None
    try:
        _take_away(out, name)
        fd = _open_at(out, name, os.O_EXCL, folder)
    finally:
        os.close(out)
    os.fchmod(fd, 0o600)
    return fd


def _take_away(at, name):
    """Take away whatever stands at name in the open folder at: a file or a link at once, never followed, and a folder
    with all it holds, emptied one level at a time, holding two handles at most and calling nothing per level, so no
    depth stops it. A folder its owner cannot write is made writable on the way."""
    try:
        st = os.stat(name, dir_fd=at, follow_symlinks=False)
    except FileNotFoundError:
        return
    if not stat.S_ISDIR(st.st_mode):
        os.unlink(name, dir_fd=at)
        return
    trail, fd = [(name, st)], _into(at, name, st)  # the folders from name down to the one being emptied
    try:
        while True:
            down, unlinked = None, False
            with os.scandir(fd) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):
                        down = down or entry.name
                    else:
                        os.unlink(entry.name, dir_fd=fd)
                        unlinked = True
            if unlinked and down is None:
                continue  # a folder read while names go from it may pass some by: read it again
            if down is not None:
                sub = os.stat(down, dir_fd=fd, follow_symlinks=False)
                child = _into(fd, down, sub)
                os.close(fd)
                fd = child
                trail.append((down, sub))
                continue
            gone = trail.pop()[0]
            if not trail:
                os.close(fd)
                fd = None
                os.rmdir(name, dir_fd=at)
                return
            up = os.open("..", os.O_RDONLY | os.O_DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = up
            there = os.fstat(fd)
            if (there.st_dev, there.st_ino) != (trail[-1][1].st_dev, trail[-1][1].st_ino):
                raise OSError("a folder under out/%s moved while it was taken away" % name)
            os.rmdir(gone, dir_fd=fd)
    finally:
        if fd is not None:
            os.close(fd)


def _into(at, name, st):
    """An open handle on the folder name in at, the very one st describes, never through a link, writable by its
    owner."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=at)
    except PermissionError:
        os.chmod(name, 0o700, dir_fd=at, follow_symlinks=False)
        fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=at)
    there = os.fstat(fd)
    if (there.st_dev, there.st_ino) != (st.st_dev, st.st_ino):
        os.close(fd)
        raise OSError("out/%s changed while it was taken away" % name)
    if there.st_mode & 0o700 != 0o700:
        os.fchmod(fd, 0o700)
    return fd


def _pid_put(folder, line):
    """Put the line into out/runner.pid, mode 0600. A plain file that stands is replaced whole: the line goes into a
    temporary file in out/, synced, and renamed over it, so a reader sees the old line or the new one, never no file.
    When none is there it is made anew, never through a link: a link there is taken away, a link to a folder left
    in place, so the write fails. Left out when out/ is not a real folder at this moment."""
    out = _out_dir(folder)
    if out is None:
        return
    try:
        try:
            st = os.stat(PIDFILE, dir_fd=out, follow_symlinks=False)
        except FileNotFoundError:
            st = None
        plain = st is not None and stat.S_ISREG(st.st_mode)
        name = ".%s.%d.%s" % (PIDFILE, os.getpid(), os.urandom(4).hex()) if plain else PIDFILE
        if st is not None and stat.S_ISLNK(st.st_mode) and not _link_to_folder(out, PIDFILE):
            os.unlink(PIDFILE, dir_fd=out)
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=out)
        try:
            os.fchmod(fd, 0o600)
            _write_at(fd, line, 0)
            if plain:
                _sync(fd)
            os.close(fd)
            fd = None
            if plain:
                os.rename(name, PIDFILE, src_dir_fd=out, dst_dir_fd=out)
        except BaseException:
            if fd is not None:
                os.close(fd)
            if plain:  # the temporary file is never left behind
                try:
                    os.unlink(name, dir_fd=out)
                except OSError:
                    pass
            raise
    finally:
        os.close(out)


def _link_to_folder(at, name):
    try:
        return stat.S_ISDIR(os.stat(name, dir_fd=at).st_mode)
    except OSError:
        return False


def _runner_log(folder):
    """out/runner.log opened to append, mode 0600: a link there is taken away first, never followed. Raises OSError
    when it still cannot be opened, before mate spawn or mate keep writes a job.start for the job. None when out/ is
    not a real folder at this moment: nothing is opened."""
    out = _out_dir(folder)
    if out is None:
        return None
    try:
        try:
            if stat.S_ISLNK(os.stat("runner.log", dir_fd=out, follow_symlinks=False).st_mode):
                os.unlink("runner.log", dir_fd=out)
        except FileNotFoundError:
            pass
        log = _open_at(out, "runner.log", os.O_APPEND, folder)
    finally:
        os.close(out)
    os.fchmod(log, 0o600)
    return log


def _open_at(out, name, flags, folder):
    """Open name in the open out/ to write, mode 0600, never through a link; its error names the whole path, as an
    open by path would."""
    try:
        return os.open(name, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | flags, 0o600, dir_fd=out)
    except OSError as error:
        raise OSError(error.errno, error.strerror, os.path.join(folder, "out", name)) from None


_MINE = []  # this runner's own process id, group and start, as runner.pid holds them, once read
_KEPT = []  # the file a runner found at its start, in the form of line 122, or None: read once, at its start


def _pid_write(folder, worker=None):
    """Write out/runner.pid anew, mode 0600, never through a link: this runner's process id, its group and its
    start, then the process id of the last worker started and that worker's start. At the runner's start, worker
    None, those two are kept from the file the write replaces, read then, and are 0 and - where that file is
    missing, not in the form of line 122, or names no worker. When it cannot be written the runner goes on."""
    if worker is None:
        _KEPT[:] = [_pid_read(folder)[0]]
    try:
        if not _MINE:
            row = _proc(os.getpid())
            if row is None:
                return
            _MINE.extend((os.getpid(), os.getpgrp(), row[2]))
        start = "-"
        if worker is None:
            worker, start = (_KEPT[0][3], _KEPT[0][4]) if _KEPT[0] is not None else (0, "-")
        elif worker:
            row = _proc(worker)
            if row is None:
                return
            start = row[2]
        _pid_put(folder, ("%d %d %s %d %s\n" % (_MINE[0], _MINE[1], _MINE[2], worker, start)).encode("ascii"))
    except OSError:
        pass


def _launch(home, jid, lock, log):
    """Start the job's runner as a process of its own that outlives the caller, its output in log, out/runner.log
    opened before the job.start, and hand it the run lock the caller holds."""
    env = dict(os.environ, MATE_RUN_FD=str(lock))
    subprocess.Popen([sys.executable, MATE_PY, "--home", home, "run", jid], cwd=home, env=env,
                     stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, pass_fds=(lock,))


def _handed(folder, value):
    """The run lock handed over by mate spawn or mate keep: a handle on this job's folder whose lock is held."""
    try:
        fd = int(value)
        mine, there = os.fstat(fd), os.stat(folder, follow_symlinks=False)
        if (mine.st_dev, mine.st_ino) == (there.st_dev, there.st_ino) and _take(fd):
            return fd
    except (ValueError, OSError):
        pass
    raise Refused("the run lock handed to this runner is not the lock of the job's folder",
                  "start the job with mate spawn ID or mate run ID")


def cmd_run(home, args):
    handed = os.environ.pop("MATE_RUN_FD", None)  # never reaches a worker
    words, by = _opts(args)[1], _by()
    jid, new, folder = _fit_to_run(home, "run", words)
    lock = _handed(folder, handed) if handed is not None else _run_lock(folder)
    if lock is None:  # whoever holds it: a runner, or a keep, stop or spawn for a moment (P5)
        raise _lock_held(jid)
    try:
        _, _, done, story = _known(home, "run", words)
        state = _job_state(home, jid, done, story, held=False)
        if state in RESTS:  # it rests: nothing is tried and nothing is written
            return RESTS[state]
        _no_unchecked(jid, new)
        if not _out_real(folder):  # after the look at the rest, before anything is written (P5)
            raise _out_refused(folder)
        _no_stop(jid, folder)  # under the run lock, before anything is written
        start = _latest(story, ("job.start",))
        if handed is None or start < 0 or any(ev["kind"] in ("job.try", "job.exit", "job.verdict", "job.stop")
                                              for ev in story[start + 1:]):
            _ask_walls(home, ["run"] + args, by)  # no wall only for the runner of a job.start nothing followed yet
        return _runner(home, jid, by, folder)
    finally:
        os.close(lock)


def _runner(home, jid, by, folder):
    """Run the job until it rests and return the exit of mate run. The signal of mate job stop ends it with 6, on
    every road from the moment the handler is set: the handler is set, and everything after it runs, inside the try
    that turns Stopped into 6; Stopped is raised once only; and the handler is taken away with the signal held in
    the kernel, where one that came meanwhile is found and ends the run with 6 as well."""
    try:
        signal.signal(signal.SIGTERM, _on_stop)
        try:
            _mate_sha()  # read once, when the runner starts: the mate_sha of its job.try events (P10)
            _pid_write(folder)
            code = _rounds(home, jid, by, folder)
        finally:
            signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})  # from here a signal waits in the kernel
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
    except Stopped:
        signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        return RESTS["stopped"]
    return RESTS["stopped"] if signal.SIGTERM in signal.sigpending() else code


def _story(home, jid):
    """(job.new data, the job's verdict and piece 5 events, every event of the record) as the record holds them."""
    events = _events(home)
    jobs, _, runs = _jobs(home, events)
    return jobs[jid], runs.get(jid, []), events


def _t(ev):
    """The time of an event in seconds since the epoch, or None when it is no real date."""
    when = _when(ev["t"])
    return None if when is None else when.timestamp()


class _Book:
    """What the record says of a job's budget: the worker in use, the tries counted for each, the deadline."""

    def __init__(self, new, story):
        self.workers = list(new.get("workers") or [])
        per = new.get("tries") if type(new.get("tries")) is int else 5
        self.seconds = new.get("try_seconds") if type(new.get("try_seconds")) is int else 1800
        self.allowed, self.counted = [per] * len(self.workers), [0] * len(self.workers)
        self.w, self.total, self.waits, self.max_k, self.last = 0, 0, 0, 0, None
        span = new.get("deadline_seconds") if type(new.get("deadline_seconds")) is int else 86400
        self.deadline, parked = None, None  # parked: when the last park for a question or a wall began
        for ev in story:
            d = ev["data"]
            if parked is not None and ev["kind"] in ("job.give", "job.start") and _t(ev) is not None:  # P13 15.2, 74
                self.deadline, parked = None if self.deadline is None else self.deadline + _t(ev) - parked, None
            if ev["kind"] == "job.try":
                if self.deadline is None and _t(ev) is not None:
                    self.deadline = _t(ev) + span
                if type(d.get("k")) is int and d["k"] > self.max_k:
                    self.max_k = d["k"]
            elif ev["kind"] == "job.exit" and d.get("why") in COUNTED and self.workers:
                self.counted[self.w] += 1
                self.total += 1
            elif ev["kind"] == "job.exit" and d.get("why") == "not now":
                self.waits += 1
            elif ev["kind"] == "job.stall" and self.w < len(self.workers) - 1:
                self.w += 1
            elif ev["kind"] == "job.verdict":
                self.last = d.get("verdict")
            elif ev["kind"] == "job.park":  # his wait moves the deadline on; a not now wait stays counted
                parked = _t(ev) if d.get("why") in ("question", "wall") else None
            elif ev["kind"] == "job.give":
                self._give(ev, d, per)
            while self.w < len(self.workers) - 1 and self.counted[self.w] >= self.allowed[self.w]:
                self.w += 1

    def _give(self, ev, d, per):
        if type(d.get("tries")) is int and self.workers:  # more tries for the worker in use
            self.allowed[self.w] += d["tries"]
        if type(d.get("deadline_seconds")) is int and _t(ev) is not None:  # more time, counted from the give
            until = _t(ev) + d["deadline_seconds"]
            self.deadline = until if self.deadline is None else max(self.deadline, until)
        if isinstance(d.get("worker"), str) and d["worker"]:
            self.workers.append(d["worker"])
            self.allowed.append(per)
            self.counted.append(0)

    def spent(self):
        used = not self.workers or (self.w == len(self.workers) - 1 and self.counted[self.w] >= self.allowed[self.w])
        return used or (self.deadline is not None and time.time() > self.deadline)


def _rounds(home, jid, by, folder):
    """Go on from where the record says the job stands, then round after round until it rests."""
    work = os.path.join(folder, "work")
    new, story, _ = _story(home, jid)
    if _roomed(new):  # P11: before a lost try is closed, its lost rooms ended, the engine compared, the probe run
        end = _room_begin(home, jid, by, new)
        if end is not None:
            return end
    tried, exited = _latest(story, ("job.try",)), _latest(story, ("job.exit",))
    if tried >= 0 and exited < tried:  # the try was lost with its runner: closed, counted and checked
        # Before the try is closed: the group the stop's group sentence allows, by the file this runner read at its
        # start, the table and the record, and by nothing else; none when it allows none.
        group = _worker_group(jid, _KEPT[0] if _KEPT else None, story, None)
        if group is not None and _guarded((), (group,)) is None:
            _kill(group)
        lock = _clear(home, jid, folder, story)
        if lock is False:
            return _park(home, jid, by, {"why": "an old try will not die"})
        if lock is not None:
            os.close(lock)
        began = _t(story[tried])
        _write(home, "job.exit", jid, by, {"k": story[tried]["data"].get("k"), "exit": None,
                                           "seconds": 0 if began is None else round(max(0, time.time() - began), 3),
                                           "why": "lost"})
        end = _checked(home, jid, by, folder)
        if end is not None:
            return end
    elif exited >= 0 and story[exited]["data"].get("why") in COUNTED and not _after(story, exited, "job.verdict"):
        end = _checked(home, jid, by, folder)
        if end is not None:
            return end
    while True:
        new, story, _ = _story(home, jid)
        book = _Book(new, story)
        if book.spent():
            _write(home, "job.spent", jid, by, {"counted": book.total, "waits": book.waits, "last": book.last})
            return RESTS["spent"]
        end = _one_try(home, jid, by, folder, new, story, book)
        if end is not None:
            return end


def _room_begin(home, jid, by, new):
    """P11, when a runner of a job with sixteen keys starts: the job's lost rooms of tries ended as mate keep ends
    them, its own run lock aside. Then an engine that is gone or not of the job's room_sha runs no word and parks the
    job, engine changed; otherwise the probe runs, unless job.new's own still holds (P18 C.8), and one that does not
    hold parks it, room does not hold, with its failing word. No try is counted. Return the exit of mate run when it
    parks, else None."""
    for line in _rooms_end(home, by, jid, new, _events(home), own=True, checks=False):
        sys.stderr.write(line + "\n")  # line 54: standard output is the room's, passed through mate run
    if _file_sha(new["room"], follow=True) != new["room_sha"]:
        return _park(home, jid, by, {"why": "engine changed"})
    old = new.get("probed")
    if (old and old["engine_sha"] == new["room_sha"] and old["boot"] and old["boot"] == _boot()
            and 0 <= time.time() - old["at"] <= PROBE_KEPT):
        return None
    word = _probe(home, jid, new["room"])
    return None if word is None else _park(home, jid, by, {"why": "room does not hold", "text": word})


def _write(home, kind, jid, by, data):
    """An event the runner writes itself, past the walls."""
    return append(home, kind, jid, by, data)


PARK_INFRA = {"no door": "door", "engine changed": "room", "room not made": "room", "room does not answer": "room",
              "a room will not end": "room", "room does not hold": "room", "an old try will not die": "room"}


def _park(home, jid, by, data):
    if data.get("why") in PARK_INFRA:  # P17 D.2: a park that is no fault of the model's names its cause
        data = dict(data, infra=PARK_INFRA[data["why"]])
    _write(home, "job.park", jid, by, data)
    return RESTS["parked"]


def _infra(home, jid, by, error):
    """P17 D.1: park the job for an infra fault, with its cause and text: no try counted, no hint, no verdict."""
    return _park(home, jid, by, {"why": "infra", "infra": error.args[0],
                                 "text": _clean(" ".join(str(x) for x in error.args[1:]))[:2000]})


def _clear(home, jid, folder, story):
    """Take the try lock on work/ before a try and return its handle, None when work/ is not there to lock, or False
    when an old try still holds it ten seconds on. A held lock: the group the stop's group sentence allows, read from
    out/runner.pid, the table and the record, is killed, unless it holds this runner, process 1 or an ancestor."""
    fd = _folder_fd(os.path.join(folder, "work"))
    if fd is None:
        return None
    if _take(fd):
        return fd
    group = _worker_group(jid, _pid_read(folder)[0], story, None)
    if group is not None and _guarded((), (group,)) is None:
        _kill(group)
    end = time.monotonic() + STOP_SECONDS
    while time.monotonic() < end:
        time.sleep(0.05)
        if _take(fd):
            return fd
    os.close(fd)
    return False


def _copy_start(folder, story):
    if any(ev["kind"] == "job.try" for ev in story): return
    src = os.path.join(folder, "start")
    if os.path.isdir(src) and not os.path.islink(src):
        shutil.copytree(src, os.path.join(folder, "work"), dirs_exist_ok=True)

def _one_try(home, jid, by, folder, new, story, book):
    """Steps 2 to 8 of one round. Return the exit of mate run when the job comes to rest, else None."""
    sw, lad = _switches(home, jid), None
    if "ladder" in sw["on"] and book.max_k == 0:  # P17 F.1: the ladder is the start of try 1
        try:
            lad = _ladder(home, jid, by, folder, new, sw)
        except Infra as error:
            return _infra(home, jid, by, error)
        if not lad[0].get("escalated"):
            return _ladder_try(home, jid, by, folder, story, book, lad[1])
    if _roomed(new):  # P11: a room's steps 1 to 6 in place of steps 2 to 4
        return _room_try(home, jid, by, folder, new, story, book, sw, lad)
    lock = _clear(home, jid, folder, story)
    if lock is False:
        return _park(home, jid, by, {"why": "an old try will not die"})
    k, command = book.max_k + 1, _command(book, sw, lad)
    try:
        _copy_start(folder, story)
        hint = _handover_hint(folder, k, _hinted(home, folder, jid, story, k), sw, lad)
        code, seconds, timed_out, try_n = _work(home, jid, by, folder, k, book, lock, hint, command)
    finally:
        if lock is not None:
            os.close(lock)
    end = _exited(home, jid, by, folder, story, k, (code, seconds, timed_out), hint, sw)
    return _after_exit(home, jid, by, folder, end, try_n)


def _command(book, sw, lad):
    """The worker of this try: with an escalated ladder and ladder_agent_tokens, its tokens capped (P17 F.8)."""
    command = book.workers[book.w]
    return command + " --tokens %d" % sw["ladder_tokens"] if lad and sw["ladder_tokens"] else command


ARM_ENDS = {0: "done", 3: "limit", 4: "no move", 5: "no wall answer", 6: "bad answer", 75: "not now", 76: "question"}
HARNESS = {9: "door", 2: "config", 1: "config"}  # P17 A.10: the arm's failed, wrong use and crash, and their cause


def _exited(home, jid, by, folder, story, k, ran, hint, sw):
    """P17 C.3, D: job.exit of try k, its end set from the worker's exit and the runner's own record of its calls;
    return (why, the question that counts or None, infra cause or None)."""
    code, seconds, timed_out = ran
    said = [ev["data"] for ev in _events(home) if ev["job"] == jid and ev["kind"] == "arm.end"
            and ev["data"].get("k") == k]
    armed = _armed(folder, k, code, said)
    measured = "measured" in sw["on"] and not _key_refused(folder, k)  # P13 9.3: a refused key parks, uncounted
    why, question = _exit_why(os.path.join(folder, "work"), story, code, timed_out, measured, armed)
    relay = _relay_read(folder, k)
    infra = (relay or {}).get("infra") or (HARNESS[code] if why == "infra" else "server" if why == "not now" and armed
                                           else None)  # D.5: the arm's not now only; a plain worker's waits (P5)
    why = "infra" if infra and why != "not now" else why
    data = {"k": k, "exit": code, "seconds": seconds, "why": why, "ended": "infra" if why == "infra" else
            ARM_ENDS.get(code, why), "infra": infra}
    data.update({key: relay[key] if relay else None for key in ("calls", "tokens_prompt", "tokens_completion",
                                                                 "tokens_uncounted")})
    data["hint_bytes"] = os.path.getsize(hint) if hint and os.path.isfile(hint) else 0  # P17 A.37
    data["mismatch"] = bool(said) and infra is None and _mismatch(said[-1], code, relay)  # an infra try is not counted
    if (folder, k) in _FROZEN:  # P17 D.13 (d): the try's frozen seconds, only with net_clock
        data["frozen"] = round(_FROZEN.pop((folder, k)), 1)
    _write(home, "job.exit", jid, by, data)
    return why, question, infra


def _key_refused(folder, k):
    """P13 9.3: True when try k's last model answer is status 401 or 403, read from the runner's record when it has
    one, else from the arm's tape (a try with no door)."""
    for path, kind in (("relay/try-%d.jsonl", "event"), ("arm/tape-%d.jsonl", "answer")):
        try:
            with open(os.path.join(folder, path % k), encoding="utf-8") as f:
                said = [d for d in map(json.loads, f) if isinstance(d, dict)]
        except (OSError, ValueError):
            continue
        said = [d.get("status") if kind == "event" else d["answer"].get("status") for d in said
                if (d.get("event") == "answer" if kind == "event" else isinstance(d.get("answer"), dict))]
        return bool(said) and said[-1] in (401, 403)
    return False


ARM_SAID = {9: "failed: ", 2: "refused: ", 1: "crashed: "}  # P6: the arm's one line on standard error at these exits


def _armed(folder, k, code, said):
    """P17 A.10, D.5: True when try k's end is the arm's, the harness's own worker, under whatever name: its exit 75
    with the arm's arm.end ended not now, or its exit 9, 2 or 1 with the arm's own last line in out/try-<k>.log
    (failed:, refused: ... Do:, crashed:). A plain worker's end is P5's."""
    if code == NOT_NOW:
        return bool(said) and said[-1].get("ended") == "not now"
    if code not in ARM_SAID:
        return False
    last = ((_bytes(os.path.join(folder, "out", "try-%d.log" % k)) or b"")[-4096:].decode("utf-8", "replace")
            .strip().split("\n")[-1])
    return last.startswith(ARM_SAID[code]) and (code != 2 or ". Do: " in last)


def _mismatch(said, code, relay):
    """P17 C.3: True when the room's arm.end names an end whose exit is not the worker's, or counts calls or tokens
    the runner's record does not hold."""
    ends = {"done": 0, "question": 76, "not now": 75, "bad answer": 6, "limit": 3, "no move": 4, "no wall answer": 5,
            "no question": 5}  # the arm's EXITS
    pairs = [(said.get("calls"), relay["arm_calls"]),
             (said.get("tokens_prompt", said.get("tokens_in")), relay["arm_prompt"]),
             (said.get("tokens_completion", said.get("tokens_out")), relay["arm_completion"])] if relay else []
    return ends.get(said.get("ended")) != code or any(type(a) is int and a != b for a, b in pairs)


def _after_exit(home, jid, by, folder, end, try_n):
    """After job.exit: an infra end parks the job, a question parks it for its answer, else the check runs."""
    why, question, infra = end
    if infra is not None:
        return _park(home, jid, by, {"why": "infra", "infra": infra})
    if why == "not now":  # P5 step 5: a plain worker's not now waits (D.5 is the arm's call only)
        return _not_now(home, jid, by)
    if why == "question":
        return _park(home, jid, by, _asked(home, jid, question, try_n))
    return _checked(home, jid, by, folder)


def _not_now(home, jid, by):
    """Step 5: park after an hour of nothing but not now, else wait, longer each time, and go on."""
    new, story = _story(home, jid)[:2]
    row, place = None, 0
    for ev in story:
        if ev["kind"] == "job.exit":
            if ev["data"].get("why") == "not now":
                row, place = (ev, 1) if row is None else (row, place + 1)
            else:
                row, place = None, 0
    began = _t(row) if row is not None else None
    if began is not None and time.time() - began >= HOUR:
        return _park(home, jid, by, {"why": "not now for an hour"})
    wait = new.get("wait_seconds") if type(new.get("wait_seconds")) is int else 5
    for _ in range(place - 1):
        wait = min(wait * 2, WAIT_TOP)
    if place == 1:
        _write(home, "job.wait", jid, by, {"seconds": wait})
    time.sleep(wait)
    return None


def _ladder(home, jid, by, folder, new, sw):
    """P17 F.1: run ladder.py beside this file on the job's task, its model calls posted and recorded by the runner
    (C.1, F.9) and its lane-1 rooms under one name mate ends after it. Return (record, answer, hand-over text);
    write ladder.end. Raise Infra for a fault that is not the model's."""
    m, place, engine = _job_model(home, jid), os.path.join(os.path.dirname(MATE_PY), "ladder.py"), new.get("room")
    if m is None or not os.path.isfile(place) or engine is None:
        raise Infra("config", "the ladder needs ladder.py, a job.model and a room engine")
    try:
        arm, since, holds = _load_arm(), time.time(), []
        key, posts, name = arm["_key"](m["key_file"], folder), [0], _room_name(home, jid, "l", 1)
        net = _net((new.get("workers") or [""])[0])  # P17 D.13: the ladder's calls on the unfrozen clock too
    except (Exception, SystemExit) as error:  # no arm to post with, or no key: the configuration's fault
        raise Infra("config", repr(error)) from None

    def call(body, lane):
        raw = arm["_json"](body).encode("utf-8")
        for wait in RELAY_WAITS + (None,):  # P13 9.1: a call that ends not now is sent again, at most twice
            posts[0] += 1
            try:
                status, _, text = _relay(folder, 1, {"n": posts[0], "by": "ladder", "lane": lane}, arm, m, key, raw,
                                         LADDER_CALL_SECONDS, time.monotonic() + LADDER_CALL_SECONDS, {
                                             "since": time.time(), "seconds": LADDER_CALL_SECONDS, "holds": holds}
                                         if net else None)
                if status not in (408, 429) and status < 500:
                    return status, text
                said = "status %d" % status
            except arm["End"] as end:
                said = " ".join(str(x) for x in end.args[:2])
            if wait is None:
                raise Infra("heat" if said.startswith("not now heat:") else "server", said)
            time.sleep(wait)

    s = {"answer": "solution.py", "agent_tokens": sw["ladder_tokens"], "room_name": name, "job": jid, "k": 1,
         "handover": "handover" in sw["on"], "model": m["model"], "answer_tokens": m["answer_tokens"],
         "extra": m["extra"], "prose_examples": "prose_examples" in sw["on"],
         "keep_no_public": "keep_no_public" in sw["on"], "think_no_public": "think_no_public" in sw["on"],
         "think_extra": sw["think_extra"], "think_tokens": sw["think_tokens"], "keep_given": "keep_given" in sw["on"],
         "short_repair": "short_repair" in sw["on"], "think_repair": "think_repair" in sw["on"]}
    _write(home, "room.start", jid, by, {"name": name, "k": 1, "for": "ladder", "engine_sha": new["room_sha"]})
    try:
        with open(os.path.join(folder, "task.md"), encoding="utf-8", errors="replace") as f:
            record, answer, handover = runpy.run_path(place)["run"](f.read(), call, engine, s)
    except Exception as error:  # the ladder's Infra keeps its cause; any other fault is the configuration's
        raise Infra(*error.args) if type(error).__name__ == "Infra" else Infra("config", repr(error)) from None
    finally:
        frozen = {"frozen": round(arm["_frozen"](since, holds), 1)} if net else {}  # P18 C.2: the ladder's own
        _engine(engine, ["end", name])
        _write(home, "room.end", jid, by, dict({"name": name, "k": 1, "gone": _engine(engine, ["alive", name])[0]
                                                == 1}, **frozen))
    record = record if isinstance(record, dict) else {"record": record}
    _write(home, "ladder.end", jid, by, record)
    return record, answer, handover


def _ladder_try(home, jid, by, folder, story, book, answer):
    """P17 F.6, F.12: the ladder's last answer is try 1's answer: no agent runs, and the check judges it."""
    lock = _clear(home, jid, folder, story)
    if lock is False:
        return _park(home, jid, by, {"why": "an old try will not die"})
    try:
        _copy_start(folder, story)
        _put_answer(folder, answer)
        _write(home, "job.try", jid, by, {"k": 1, "worker": book.w + 1, "counted": book.counted[book.w],
                                          "group": None, "mate_sha": _mate_sha(), "ladder": True})
    finally:
        if lock is not None:
            os.close(lock)
    relay = _relay_read(folder, 1) or {}
    data = {"k": 1, "exit": 0, "seconds": 0, "why": "done", "ended": "done", "infra": None}
    data.update({key: relay.get(key) for key in ("calls", "tokens_prompt", "tokens_completion", "tokens_uncounted")})
    _write(home, "job.exit", jid, by, dict(data, hint_bytes=0, mismatch=False))
    return _checked(home, jid, by, folder)


def _put_answer(folder, answer):
    """The ladder's answer as work/solution.py, the file a function set's check reads."""
    with open(os.path.join(folder, "work", "solution.py"), "w", encoding="utf-8") as f:
        f.write(answer or "")


def _handover_hint(folder, k, hint, sw, lad):
    """P17 F.7: with handover on, an escalated ladder's answer stands in work/ and its hand-over text is the hint of
    try 1, its .meta naming the shape handover. Return the hint's path."""
    if not (lad and "handover" in sw["on"]):
        return hint
    _put_answer(folder, lad[1])
    raw = (lad[2] or "").encode("utf-8", "surrogateescape")
    meta = json.dumps({"shape": "handover", "sha": _sha(raw), "nonce": None}, separators=COMPACT).encode("ascii")
    for name, body in (("txt", raw), ("meta", meta)):
        fd = _out_file(folder, "hint-%d.%s" % (k, name))
        if fd is None:
            raise _out_refused(folder)
        try:
            _write_at(fd, body, 0)
        finally:
            os.close(fd)
    return hint


def _exit_why(work, story, code, timed_out, measured=False, armed=False):
    """Step 4: the why of a try that ended with code, and the question that counts when it asked one. P17: the
    arm's failed, wrong use or crash is infra whatever its name, a plain worker's is broke (A.10); in a measured cell
    a question ends the try as DONE does (A.18)."""
    if code in (0, NOT_NOW) or code == ASKING and measured:
        return "done" if code != NOT_NOW else "not now", None
    if code in HARNESS and armed:
        return "infra", None
    asked = sum(1 for ev in story if ev["kind"] == "job.exit" and ev["data"].get("why") == "question")
    question = _question(work) if code == ASKING and asked < QUESTIONS else None
    return "question" if question is not None else "timeout" if timed_out else "broke", question


# Piece 11: a try of a job with sixteen keys runs in a room made for it alone, and reaches the record through a door.
_ROOM = []  # the words of the engine's run while a room's try is under way: _work starts them as the worker
DOOR_SOCK, DOOR_MAX, DOOR_FILE = "mate.sock", 65536, 8388608  # the socket, a line, a model call's file (P13 7.2)
DOOR_STEP = ("plan_sha", "step", "command", "guard", "landed", "exit", "out_sha", "out_bytes", "skipped_call", "key")
DOOR_REFUSED = {"exit": 2, "out": "", "err": "refused: the door takes wall ask shell, log arm.end, log step.run and "
                                             "the model call of this try. Do: end the try with a question\n"}
DOOR_CLIENT = """import json,os,socket,sys
def main(a):
 if a[:1]==["log"]: a=a+[sys.stdin.readline().rstrip("\\n")]
 try:
  with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
   s.connect(os.environ["MATE_DOOR"])
   s.sendall(json.dumps(a,ensure_ascii=True,separators=(",",":")).encode()+b"\\n")
   b=b""
   while not b.endswith(b"\\n"):
    c=s.recv(65536)
    if not c: break
    b+=c
  d=json.loads(b.decode()); code,out,err=d["exit"],d["out"],d["err"]
  if not (type(code) is int and 0<=code<=255 and isinstance(out,str) and isinstance(err,str)): raise ValueError
  sys.stdout.buffer.write(out.encode()); sys.stdout.flush()
  sys.stderr.buffer.write(err.encode()); sys.stderr.flush(); return code
 except Exception:
  sys.stderr.write("failed: the door does not answer\\n"); return 9
sys.exit(main(sys.argv[1:]))
"""


def _room_try(home, jid, by, folder, new, story, book, sw, lad):
    """P11's steps 1 to 6 of a round, in place of P5's steps 2 to 4, then P5 from its step 5. Return the exit of mate
    run when the job comes to rest, else None."""
    lock = _clear(home, jid, folder, story)
    if lock is False:
        return _park(home, jid, by, {"why": "an old try will not die"})
    k, engine, command = book.max_k + 1, new["room"], _command(book, sw, lad)
    name, door = _room_name(home, jid, "t", k), _Door(home, jid, k, os.path.join(folder, "work"))
    started = closed = room_end_done = gone = False
    try:  # line 63: the door goes with every way the runner leaves the try but being killed outright
        try:
            _copy_start(folder, story)
            hint = _handover_hint(folder, k, _hinted(home, folder, jid, story, k, True), sw, lad)
            try:
                door.open()
            except OSError as error:  # no door: its folder removed when made, no room.start, no try counted
                return _park(home, jid, by, {"why": "no door", "text": _clean(str(error))})
            sha = _file_sha(engine, follow=True)
            _write(home, "room.start", jid, by, {"name": name, "k": k, "for": "try", "engine_sha": sha,
                                                 "door": door.place})  # P17 A.29: the door folder a sweep removes
            if sha != new["room_sha"]:  # step 2: no engine word
                return _room_ended(home, jid, by, name, k, True, door, "engine changed")
            if _mkdir(os.path.join(folder, "arm")):
                _sync_dir(folder)
            words = _room_words(folder, new, name, k, door.place, command, "edit_tool" in sw["on"],
                                "prose_examples" in sw["on"])
            if _engine(engine, words)[0] != 0:  # step 3
                gone = _engine(engine, ["alive", name])[0] == 1
                return _room_ended(home, jid, by, name, k, gone, door, "room not made")
            started = True
            try:
                if _engine(engine, ["run", name, "--cwd", "/job/work", "--", "true"], probe=True)[0] != 0:
                    _engine(engine, ["end", name]); gone = _engine(engine, ["alive", name])[0] == 1
                    closed = room_end_done = True
                    return _room_ended(home, jid, by, name, k, gone, door, "room does not answer")
                door.serve()
                _ROOM[:] = [_room_run(engine, name, command, jid, k), door.secret]
                try:
                    code, seconds, timed_out, try_n = _work(home, jid, by, folder, k, book, lock, hint)  # step 4
                finally:
                    del _ROOM[:]
                _engine(engine, ["end", name])  # step 5
                gone = _engine(engine, ["alive", name])[0] == 1
                closed = True
                door.shut()
                ended = _exited(home, jid, by, folder, story, k, (code, seconds, timed_out), hint, sw)
                room_end_done = True
                end = _room_ended(home, jid, by, name, k, gone, door,
                                  None if gone else "a room will not end")  # step 6
            finally:
                if not closed:
                    try:
                        _engine(engine, ["end", name])
                        gone = _engine(engine, ["alive", name])[0] == 1
                        closed = True
                    except BaseException:
                        pass
                if not room_end_done:
                    try:
                        _write(home, "room.end", jid, by, {"name": name, "k": k, "gone": gone})
                        room_end_done = True
                    except BaseException:
                        pass
        finally:
            if lock is not None:
                os.close(lock)
    finally:  # a stop that lands as a line is written, a write that fails: a room.end not written is a lost room
        door.drop()
    return end if end is not None else _after_exit(home, jid, by, folder, ended, try_n)


def _room_ended(home, jid, by, name, k, gone, door, why):
    """room.end of the try's room, the door folder removed with it, then job.park with why when one is given: the exit
    of mate run then, else None."""
    _write(home, "room.end", jid, by, {"name": name, "k": k, "gone": gone})
    door.drop()
    return None if why is None else _park(home, jid, by, {"why": why})


def _room_words(folder, new, name, k, place, worker, edit=False, prose=False):
    """The words of step 3: the room of try k, every folder it writes, then every file and folder it reads. The door
    folder is read-only, so its socket is used and never renamed or replaced (P17 A.4, A.6); with the switch
    edit_tool the edit command stands on the room's PATH (A.24); prose: the switch prose_examples."""
    build, stage = os.path.dirname(MATE_PY), os.path.join(place, "mate")
    os.makedirs(os.path.join(stage, "client"), exist_ok=True); os.makedirs(os.path.join(stage, "pages"), exist_ok=True)
    with open(os.path.join(stage, "client", "__main__.py"), "w") as handle: handle.write(DOOR_CLIENT)
    shutil.copyfile(os.path.join(build, "arm.py"), os.path.join(stage, "arm.py"))
    words = ["start", name, "--procs", ROOM_PROCS, "--mem", ROOM_MEM, "--door", new["room_door"] or "none",
             "--rw", os.path.join(folder, "work"), "/job/work", "--rw", os.path.join(folder, "arm"), "/job/arm",
             "--ro", place, "/door", "--ro", os.path.join(folder, "task.md"), "/job/task.md"]
    if edit and os.path.isfile(os.path.join(build, "edit-block")):
        words += ["--ro", os.path.join(build, "edit-block"), "/usr/local/bin/edit-block"]
    if new.get("words_sha") is not None:
        words += ["--ro", os.path.join(folder, "words.txt"), "/job/words.txt"]
    words += ["--ro", os.path.join(folder, "out", "hint-%d.txt" % k), "/job/out/hint-%d.txt" % k,
              "--ro", os.path.join(stage, "client"), "/mate/mate.py",
              "--ro", os.path.join(stage, "arm.py"), "/mate/arm.py"]
    page = os.path.join(build, "pages", "small.md")
    if os.path.isfile(page):
        shutil.copyfile(page, os.path.join(stage, "pages", "small.md"))
        words += ["--ro", os.path.join(stage, "pages", "small.md"), "/mate/pages/small.md"]
    for path in new["room_read"]:
        if path == build or path.startswith(build + os.sep): continue
        words += ["--ro", path, path]
    steps = [os.path.join(build, name) for name in ("steps.py", "steps.json")]
    if "--steps" in shlex.split(worker) and all(os.path.isfile(path) for path in steps):
        for path in steps:
            shutil.copyfile(path, os.path.join(stage, os.path.basename(path)))
            words += ["--ro", os.path.join(stage, os.path.basename(path)), "/mate/" + os.path.basename(path)]
    if "--stop-shown" in shlex.split(worker):
        words += _shown_words(folder, build, os.path.join(stage, "shown"), prose)
    return words


def _shown_words(folder, build, stage, prose):
    """P18 B.6: the task's shown examples, as the ladder reads them, and the ladder's runner, read-only at /w, where
    solution.py is a link to the try's own; nothing when the task shows no example."""
    reader = runpy.run_path(os.path.join(build, "examples.py"))
    with open(os.path.join(folder, "task.md"), encoding="utf-8", errors="replace") as handle:
        shown = reader["read"](handle.read(), prose)
    if not shown:
        return []
    os.makedirs(stage, exist_ok=True)
    for name, body in (("run.py", reader["RUNNER"]), ("examples.json", json.dumps(shown))):
        with open(os.path.join(stage, name), "w", encoding="utf-8") as handle:
            handle.write(body)
    os.symlink("/job/work/solution.py", os.path.join(stage, "solution.py"))
    return ["--ro", stage, "/w"]


def _room_run(engine, name, command, jid, k):
    """The words of step 4: the engine's run of the worker's command in the room, with exactly the room's variables."""
    command = command.replace(os.path.join(os.path.dirname(MATE_PY), "arm.py"), "/mate/arm.py")
    words = [engine, "run", name, "--cwd", "/job/work"]
    for pair in ("PATH=/usr/local/bin:/usr/bin:/bin", "HOME=/tmp", "LANG=C.UTF-8", "MATE_HOME=/door",
                 "MATE_PY=/mate/mate.py", "MATE_DOOR=/door/" + DOOR_SOCK, "MATE_JOB=" + jid, "MATE_JOB_DIR=/job",
                 "MATE_WORK=/job/work", "MATE_TRY=%d" % k, "MATE_HINT=/job/out/hint-%d.txt" % k,
                 "MATE_BY=worker-%s-%d" % (jid, k)):
        words += ["--env", pair]
    return words + ["--", "/bin/sh", "-c", command]


class _Door:
    """The door of one try: a new folder made the system's way, mode 0700, and the socket mate.sock in it, on which
    the runner listens while the room lives. A child of the runner answers its requests, one at a time, in the order
    they came, and ends when the runner lets go of it or dies: it is never signalled."""

    def __init__(self, home, jid, k, work):
        self.home, self.jid, self.k, self.work, self.pid, self.go, self.sock = home, jid, k, work, None, None, None
        self.place, self.model, self.limits, self.posts, self.arm = None, None, None, 0, None  # model: P13 7.2, 7.5
        self.worker_extra = None  # P13 7.2: the --extra of the worker entry this try runs
        self.net = None  # P17 D.13: with net_clock, {since, seconds, holds} of the try's clock

    def open(self):
        """Make the folder and the socket in it; on any failure the folder made is removed. The signal of mate job
        stop and an interrupt wait while the folder is made, so its name is kept before either can land."""
        old = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM, signal.SIGINT})
        try:
            self.place, self.secret = tempfile.mkdtemp(prefix="mate-door-"), os.urandom(32).hex()
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, old)
        try:
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            os.chmod(self.place, 0o700)
            self.sock.bind(os.path.join(self.place, DOOR_SOCK))
            self.sock.listen(16)
        except BaseException:
            self.drop()
            raise

    def serve(self):
        """Hand the socket to the child that answers; the runner keeps no handle on it."""
        stay, self.go = os.pipe()
        self.pid = os.fork()
        if self.pid == 0:
            try:
                signal.signal(signal.SIGTERM, signal.SIG_DFL)
                signal.pthread_sigmask(signal.SIG_SETMASK, set())
                _close_but({0, 1, 2, stay, self.sock.fileno()})
                _door_loop(self, stay)
            finally:
                os._exit(0)
        os.close(stay)
        self.sock.close()
        self.sock = None

    def shut(self):
        """The room is ended: the child answers what it holds, then ends, and is reaped."""
        if self.go is not None:
            os.close(self.go)
            self.go = None
        if self.pid is not None:
            os.waitpid(self.pid, 0)
            self.pid = None

    def drop(self):
        """The door is gone: the child is let go without waiting, and the folder is removed. The signal of mate job
        stop and an interrupt wait until it is, so neither leaves the folder half removed."""
        old = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM, signal.SIGINT})
        try:
            if self.go is not None:
                os.close(self.go)
                self.go = None
            if self.sock is not None:
                self.sock.close()
                self.sock = None
            if self.place is not None:
                shutil.rmtree(self.place, ignore_errors=True)
                self.place = None
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, old)


def _close_but(keep):
    """In a child that was forked and runs no new program: close every descriptor but those in keep."""
    for name in ("/proc/self/fd", "/dev/fd"):
        if os.path.isdir(name):
            for fd in [int(x) for x in os.listdir(name) if x.isdigit()]:
                if fd not in keep:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            break


def _door_loop(door, stay):
    """In the door's child: one connection at a time, in the order they came, until the runner lets go."""
    while stay not in select.select([door.sock, stay], [], [])[0]:
        try:
            conn = door.sock.accept()[0]
        except OSError:
            continue
        with conn:
            try:
                line = _door_read(conn, stay)
                if line is False:
                    return
                conn.sendall(_door_answer(door, line))
            except OSError:
                pass


def _door_read(conn, stay):
    """One request: its line without the newline, None when the line with its newline is over 65,536 bytes, False
    when the runner let go meanwhile. A line too long is read to its end, so that its sender hears the answer."""
    got, size = [], 0
    while True:
        if stay in select.select([conn, stay], [], [])[0]:
            return False
        chunk = conn.recv(CHUNK)
        if not chunk:
            break
        cut = chunk.find(b"\n")
        if cut >= 0:
            chunk = chunk[:cut + 1]
        size += len(chunk)
        if size <= DOOR_MAX:
            got.append(chunk)
        if cut >= 0:
            break
    if size > DOOR_MAX:
        return None
    line = b"".join(got)
    return line[:-1] if line.endswith(b"\n") else line


def _door_words(line, jid, k, secret):
    """The words of a request when it is one of the door's four forms, wall ask shell LINE, log arm.end of this job
    with data whose k is this try's, or model and this try's request file arm/req-<k>-<n>.json; else None."""
    try:
        words = json.loads(line.decode("utf-8"), parse_constant=_no_constant)
        if type(words) is list and words[-1:] != [secret] and (
                words[:2] in (["log", "arm.end"], ["log", "step.run"]) or words[:1] == ["model"]):
            return words
        if type(words) is not list or not all(isinstance(word, str) and "\0" not in word for word in words):
            return None
        [os.fsencode(word) for word in words]  # a text that cannot be an argument is no request
        if len(words) == 4 and words[:3] == ["wall", "ask", "shell"] or len(words) in (2, 3) and (
                words[0] == "model" and re.fullmatch(r"arm/req-%d-[1-9][0-9]*\.json" % k, words[1])):
            return words
        if words[:2] not in (["log", "arm.end"], ["log", "step.run"]) or words[2:5] != ["--job", jid, "--data"]:
            return None
        data = json.loads(words[5], object_pairs_hook=_Object, parse_constant=_no_constant)
        return words if isinstance(data, _Object) and not data.repeated and (
            tuple(data) == DOOR_STEP if words[1] == "step.run" else
            type(data.get("k")) is int and data["k"] == k) else None
    except (ValueError, RecursionError, IndexError):
        return None


def _door_answer(door, line):
    """The one line that answers a request: mate --home <home> run with its words in work/, as worker-<job>-<k>, the
    model call, or the door's refusal, with nothing run. A writer without the try's secret gets no run."""
    words = None if line is None else _door_words(line, door.jid, door.k, door.secret)
    if words and words[0] in ("log", "model") and (words[-1] != door.secret or len(words) not in (3, 7)):
        with open(os.path.join(os.path.dirname(door.home), "door.log"), "a") as log:
            log.write("refused: not the arm %s\n" % (" ".join(words[:2]) if words[0] == "log" else "model"))
        said = {"exit": 2, "out": "", "err": "refused: not the arm\n"}
    elif words is None:
        said = DOOR_REFUSED
    elif words[0] == "model":  # P13 7.1: the call is posted by the runner, outside the room, and never from in it
        said = _door_model(door, words[1])
    else:
        try:
            proc = subprocess.Popen([sys.executable, MATE_PY, "--home", door.home] + words[:6], cwd=door.work,
                                    env=dict(os.environ, MATE_BY="worker-%s-%d" % (door.jid, door.k)),
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            out, err = proc.communicate()
            said = {"exit": proc.returncode, "out": out.decode("utf-8", "replace"),
                    "err": err.decode("utf-8", "replace")}
        except OSError as error:  # work/ is gone, or mate cannot be started
            said = {"exit": 9, "out": "", "err": "failed: %s\n" % error}
    return (json.dumps(said, ensure_ascii=False, separators=COMPACT) + "\n").encode("utf-8")


# P17 C.1: the runner's own record of every model call it posts, jobs/<id>/relay/try-<k>.jsonl, never in a room.
RELAY_WAITS = (5, 20)  # P13 9.1: the waits before the two resends of a call that ended not now
LADDER_CALL_SECONDS = 600  # a ladder call's bound, the arm's own --call-seconds
HOT = os.environ.get("MATE_HOT") or "/tmp/spark-hot"  # P17 H.7: while it is there no model call starts
_FROZEN = {}  # P17 D.13 (d): (folder, k) to a net_clock try's frozen seconds, from its run to its job.exit
_CLOCK = {}  # P18 C.1: the one _frozen of this process


class Infra(Exception):
    """P17 part D: a fault that is not the model's, with its cause (server, room, door, config, heat) and text."""


def _relay_line(folder, k, data):
    """One line of the runner's record of try k's model calls, appended whole."""
    place = os.path.join(folder, "relay")
    os.makedirs(place, exist_ok=True)
    line = json.dumps(dict({"at": round(time.time(), 3), "k": k}, **data), ensure_ascii=False, separators=COMPACT)
    with open(os.path.join(place, "try-%d.jsonl" % k), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def _load_arm():
    """arm.py's names, a copy of the caller's own (_relay swaps its _json for a call), but for _frozen: the first
    copy's stays the process's one, so the guard log is read once (P18 C.1)."""
    arm = runpy.run_path(os.path.join(os.path.dirname(MATE_PY), "arm.py"))
    arm["_frozen"] = _CLOCK.setdefault("frozen", arm["_frozen"])
    return arm


def _net(command):
    """P17 D.13: whether a worker command runs with net_clock (the arm's --net-clock)."""
    return "--net-clock" in shlex.split(command or "")


def _relay(folder, k, who, arm, m, key, raw, call_seconds, end_at, net=None):
    """Post the request bytes raw outside every room, as the arm's _call posts them with the arm's own try time and
    call seconds, and record it: who is {"n", "by", "lane"}. Return (status, content type, body); an End of P6 is
    recorded and raised. No call starts while HOT is there; one still hot at the try's end ends not now. With net
    (P17 D.13: {since, seconds, holds}) the try's end and the call's end are later by the frozen seconds, a hold wait
    is frozen time, and a hold ends not now only when the try's frozen seconds reach 4 times its seconds. A flag that
    comes up after the wait, before the call is sent, is waited for again (P18 C.3)."""
    frozen = (lambda since, *now: arm["_frozen"](since, net["holds"] + list(now))) if net else None
    waits = lambda wall: (time.monotonic() < end_at if net is None else frozen(
        net["since"], (wall, time.time())) < 4 * net["seconds"])
    while True:
        began, wall = time.monotonic(), time.time()
        while os.path.exists(HOT) and waits(wall):
            time.sleep(1)
        if time.monotonic() - began >= 1:
            _relay_line(folder, k, dict(who, event="hot", seconds=round(time.monotonic() - began, 3)))
            if net is not None:
                net["holds"].append((wall, time.time()))
        late = 0 if net is None else frozen(net["since"])
        if not os.path.exists(HOT):
            break
        if not waits(wall):
            _relay_line(folder, k, dict(who, event="end", end="not now", cause="heat: %s" % HOT, status=None,
                                        seconds=0))
            raise arm["End"]("not now", "heat: %s is there" % HOT)
    end_at += late
    _relay_line(folder, k, dict(who, event="sent", bytes=len(raw), sha=_sha(raw)))
    glob, start = arm["_call"].__globals__, time.monotonic()
    saved, glob["_json"] = glob["_json"], lambda _: raw.decode("utf-8")
    try:
        status, kind, text = arm["_call"](dict({"url": m["url"], "call_seconds": call_seconds}, **({} if net is None
            else {"frozen": lambda t=time.time(): frozen(t)})), key, None, end_at - time.monotonic())
    except arm["End"] as end:
        cause, status = end.args[1] if len(end.args) > 1 else "", end.args[2] if len(end.args) > 2 else None
        end.seconds = round(time.monotonic() - start, 3)  # what the call really took, for the door's answer
        _relay_line(folder, k, dict(who, event="end", end=end.args[0], cause=cause, status=status,
                                    seconds=end.seconds))
        raise
    finally:
        glob["_json"] = saved
    _relay_line(folder, k, dict(who, event="answer", status=status, seconds=round(time.monotonic() - start, 3),
                                body=text))
    return status, kind, text


def _hold_waits(folder, k):
    """P17 D.13 (a): the hold waits of try k's calls, (start, end) in wall time, from the runner's record."""
    try:
        with open(os.path.join(folder, "relay", "try-%d.jsonl" % k), encoding="utf-8") as f:
            lines = [json.loads(line) for line in f if line.strip()]
    except (OSError, ValueError):
        return []
    return [(d["at"] - d["seconds"], d["at"]) for d in lines if d.get("event") == "hot"]


def _relay_read(folder, k):
    """What the runner's record of try k says, None when it has none: calls, tokens_prompt, tokens_completion,
    tokens_uncounted over every call, the arm's own calls and token sums apart, and the infra cause it shows:
    config or door for a refusal, heat for a call held by heat."""
    try:
        with open(os.path.join(folder, "relay", "try-%d.jsonl" % k), encoding="utf-8") as f:
            lines = [json.loads(line) for line in f if line.strip()]
    except (OSError, ValueError):
        return None
    got = dict.fromkeys(("calls", "tokens_prompt", "tokens_completion", "tokens_uncounted",
                         "arm_calls", "arm_prompt", "arm_completion"), 0)
    got["infra"] = None
    for d in lines:
        arm, event = d.get("by") == "arm", d.get("event")
        if event == "sent":
            got["calls"] += 1
            got["arm_calls"] += arm
        elif event == "refused":
            got["infra"] = got["infra"] or d.get("infra")
        elif event == "end" and str(d.get("cause", "")).startswith("heat:"):
            got["infra"] = got["infra"] or "heat"
        elif event == "answer" and d.get("status") == 200:
            try:
                usage = json.loads(d.get("body") or "").get("usage") or {}
                p, c = usage.get("prompt_tokens"), usage.get("completion_tokens")
            except (ValueError, AttributeError):
                p = c = None
            if not all(type(x) is int and x >= 0 for x in (p, c)):
                got["tokens_uncounted"] += 1
                continue
            got["tokens_prompt"], got["tokens_completion"] = got["tokens_prompt"] + p, got["tokens_completion"] + c
            got["arm_prompt"], got["arm_completion"] = got["arm_prompt"] + p * arm, got["arm_completion"] + c * arm
    return got


def _door_model(door, name):
    """P13 7.1, 7.2, 7.5: this try's request file checked against job.model and --calls, posted with the key
    outside."""
    folder, road, step, cause = os.path.dirname(door.work), "end the try with a question", None, "door"
    try:  # step: the refusal of the step under way; a fault outside every step is the door's own failure
        arm = door.arm = door.arm or _load_arm()
        m = door.model = door.model or _job_model(door.home, door.jid) or dict.fromkeys(MODEL_KEYS)
        raw = (_bytes(p) if os.path.isfile(p := os.path.join(folder, name)) and os.path.getsize(p) <= DOOR_FILE
               else None)
        try: os.unlink(p)
        except OSError: pass
        if not raw or len(raw) > DOOR_FILE:  # a link, a folder, nothing there, no byte, or more than the most
            raise Refused("%s is no plain file of 1 to %d bytes" % (name, DOOR_FILE), road)
        if door.limits is None:  # P11 line 73: --calls, --call-seconds and --seconds are the tape's, read once
            step = ("arm/tape-%d.jsonl holds no settings line and request line" % door.k, road)
            tape = [json.loads(x) for x in _bytes(os.path.join(folder, "arm", "tape-%d.jsonl" % door.k)).splitlines()]
            s, at = next(x["settings"] for x in tape if "settings" in x), [x["at"] for x in tape if "request" in x][-1]
            door.limits = s["calls"], s["call_seconds"], time.monotonic() - at + s["seconds"], s["seconds"]  # its end
        step = ("%s holds no JSON object" % name, road)
        body = json.loads(raw, object_pairs_hook=_Object, parse_constant=_no_constant)
        if door.worker_extra is None:  # G19: more than one worker in job.new picks the try's entry's --extra
            new, story, _ = _story(door.home, door.jid)
            workers = new.get("workers") or []
            worker = next((ev["data"].get("worker") for ev in reversed(story)
                           if ev["kind"] == "job.try" and ev["data"].get("k") == door.k), None)
            extra = m["extra"] or {}
            if len(workers) > 1:
                extra = {}
                if type(worker) is int and 1 <= worker <= len(workers):
                    words = shlex.split(workers[worker - 1])
                    if "--extra" in words and words.index("--extra") + 1 < len(words):
                        try:
                            value = json.loads(words[words.index("--extra") + 1])
                        except ValueError:
                            value = None
                        extra = value if isinstance(value, dict) else {}
            door.worker_extra = extra
            if _net(workers[worker - 1] if type(worker) is int and 1 <= worker <= len(workers) else
                    (workers or [""])[0]):  # P17 D.13: the try's start in wall time and its --seconds
                door.net = {"since": time.time() - (time.monotonic() - door.limits[2] + door.limits[3]),
                            "seconds": door.limits[3], "holds": []}
        own, extra = {"model": m["model"], "max_tokens": m["answer_tokens"]}, door.worker_extra
        for key in list(own) + [key for key in body if key not in own]:  # each check alone, in this order
            step, got, want = None, body.get(key), own[key] if key in own else extra.get(key, body.get(key))
            cause = "config"  # P17 A.10: a body job.model does not allow is the configuration's fault
            if body.repeated or key not in own and key not in extra and key not in ("messages", "tools"):
                raise Refused("key twice" if body.repeated else "body has %s, job.model has none for it" % key, road)
            if not (type(got) is type(want) is int and got <= want if key == "max_tokens" else (type(got) is str or
                    key != "model") and json.dumps(got, sort_keys=True) == json.dumps(want, sort_keys=True)):
                raise Refused("body %s, job.model %s" % (arm["_json"](got), arm["_json"](want)), road)
        cause = "door"
        if door.posts + 1 > door.limits[0]:  # each post is counted against the try's --calls
            raise Refused("post %d of a try of --calls %d" % (door.posts + 1, door.limits[0]), road)
        cause = "config"
        arm["_options"](["--url", m["url"] or "", "--model", m["model"]]); door.posts += 1  # P6's url and model forms
        key, step = arm["_key"](m["key_file"], folder), None
        status, kind, text = _relay(folder, door.k, {"n": door.posts, "by": "arm", "lane": None}, arm, m, key, raw,
                                    door.limits[1], door.limits[2], door.net)
        if len(text.encode("utf-8")) > DOOR_FILE:  # written as no file
            return {"exit": 2, "out": "", "err": "too big: %d bytes\n" % len(text.encode("utf-8"))}
        said = arm["_json"](dict({"status": status, "content_type": kind or None, "body": text}, **({} if door.net is
            None else {"frozen": round(arm["_frozen"](door.net["since"], door.net["holds"]), 3)}))).encode("utf-8")
        arm["_keep_output"](os.path.join(folder, "arm", "ans" + name[7:]), said)  # what stood there taken away
        return {"exit": 0, "out": "arm/ans" + name[7:], "err": ""}
    except Exception as error:  # mate's and P6's refusals, a step's refusal, P6's End, and the door's own failure
        if type(error).__name__ == "End":  # P17 A.9: the call's own end, as the arm's _call gives it without a door
            kind, said, status = (list(error.args) + ["", None])[:3]
            seconds = getattr(error, "seconds", 0)
            return {"exit": 2, "out": "", "err": "%s: %s after %.1f seconds\n" % (kind, said, seconds),
                    "end": [kind, said, status, seconds]}
        why = error.args if type(error).__name__ == "Refused" else step
        try:  # P17 A.10: the runner's own record holds the refusal and whose fault it is
            _relay_line(folder, door.k, {"n": door.posts, "by": "arm", "lane": None, "event": "refused",
                                         "infra": cause if why else "door",
                                         "text": _clean("%s. Do: %s" % why if why else str(error))})
        except OSError:
            pass
        return ({"exit": 2, "out": "", "err": "refused: %s. Do: %s\n" % why} if why else  # P11's words; the record
                {"exit": 9, "out": "", "err": "failed: %s\n" % _clean(str(error))})  # above makes it infra (A.10)


def _work(home, jid, by, folder, k, book, lock, hint, command=None):
    """Write job.try and run the worker in work/ as the leader of its own group until it ends or its time is up.
    The worker waits, before it runs anything, until its job.try is in the record. Return (exit or None, seconds,
    whether its time ran out, the n of the job.try)."""
    work = os.path.join(folder, "work")
    command = command or book.workers[book.w]
    net = _net(command) and _load_arm()["_frozen"]  # P17 D.13
    kept = {x: os.environ[x] for x in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "TZ", "MATE_GUARD_LOG")
            if os.environ.get(x)}  # 6.1; P17 D.13: the guard log, where the yard gives one
    env = dict({"PATH": "/usr/local/bin:/usr/bin:/bin"}, **kept, MATE_HOME=home, MATE_PY=MATE_PY, MATE_JOB=jid,
               MATE_JOB_DIR=folder, MATE_WORK=work, MATE_TRY=str(k), MATE_HINT=hint, MATE_BY="worker-%s-%d" % (jid, k))
    if _ROOM:  # P11 step 4: the worker is the engine's run, with the runner's environment
        command, env = _ROOM[0], dict(os.environ)
    log = _out_file(folder, "try-%d.log" % k)
    if log is None:  # out/ is no real folder now: the try log is left out (P2)
        log = os.open(os.devnull, os.O_WRONLY)
    gate, go = os.pipe()
    try:
        pid = os.fork()
        if pid == 0:
            _worker(gate, go, log, lock, work, command, env)
    finally:
        for fd in (gate, log):
            os.close(fd)
    status, timed_out, ending = None, False, None
    try:
        ending = _Ending(pid)
        _pid_write(folder, pid)  # the worker, alive and held at its gate, before its job.try
        start = time.monotonic()
        try_n = _write(home, "job.try", jid, by, {"k": k, "worker": book.w + 1, "counted": book.counted[book.w],
                                                  "group": pid, "mate_sha": _mate_sha()})
        os.write(go, b"g" + ((_ROOM[1] if _ROOM else os.urandom(32).hex()) + "\n").encode("ascii"))
        os.close(go)
        go = None
        limit, wall, held = start + book.seconds, time.time(), [0.0, 0.0]
        while not ending.ended(0.05):
            if net and time.monotonic() - held[1] >= 1:  # P17 D.13 (b): the try's end later by its frozen seconds
                held[:] = [min(net(wall, _hold_waits(folder, k)), 4 * book.seconds), time.monotonic()]
            if time.monotonic() >= limit + held[0]:
                timed_out = True
                break
        seconds = round(time.monotonic() - start, 3)
        if net:
            _FROZEN[folder, k] = net(wall, _hold_waits(folder, k))
    finally:
        if go is not None:
            os.close(go)
        _kill(pid)  # the whole group, also what it left behind, also when the runner is stopped, before the reap
        status = os.waitpid(pid, 0)[1]
        if ending is not None:
            ending.close()
    code = None if timed_out or not os.WIFEXITED(status) else os.WEXITSTATUS(status)
    return code, seconds, timed_out, try_n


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


def _worker(gate, go, log, lock, work, command, env):
    """In the forked child: lead a group of its own, wait for the runner's word, then become /bin/sh -c COMMAND in
    work/, holding the try lock. Never returns."""
    try:
        os.setsid()
        os.close(go)
        if os.read(gate, 1) != b"g":  # the runner died before the try was recorded: nothing runs unseen
            os._exit(0)
        os.dup2(gate, 0)
        os.dup2(log, 1)
        os.dup2(log, 2)
        keep = {0, 1, 2}
        if lock is not None:
            os.set_inheritable(lock, True)
            keep.add(lock)
        _close_but(keep)
        os.chdir(work)
        if isinstance(command, list):  # P11: the engine's run, the runner's own child with no shell between
            os.execve(command[0], command, env)
        os.execve("/bin/sh", ["/bin/sh", "-c", command], env)
    except BaseException:
        pass
    os._exit(127)


def _question(work):
    """The worker's question: work/QUESTION.md as UTF-8 text of 1 to 4,000 characters, a plain file not reached
    through a link, work/ itself included."""
    raw = None if os.path.islink(work) else _bytes(os.path.join(work, "QUESTION.md"))
    try:
        text = raw.decode("utf-8") if raw is not None else ""
    except UnicodeDecodeError:
        return None
    return text if 1 <= len(text) <= QUESTION_MAX else None


def _asked(home, jid, question, try_n):
    """The data of job.park for a question: why wall when its first line names a wall that a wall.refuse by mate
    standing after this try's job.try, by place in the record, stands for, else an ordinary question."""
    first = question.split("\n", 1)[0]
    name = first[len("wall: "):] if first.startswith("wall: ") else None
    if name is None or not WALL_RE.fullmatch(name):
        return {"why": "question", "text": question}
    events = _events(home)
    at = next((i for i, ev in enumerate(events) if ev["kind"] == "job.try" and ev["job"] == jid and ev["n"] == try_n),
              len(events))
    found = [ev for ev in events[at + 1:] if ev["kind"] == "wall.refuse" and ev["by"] == "mate"
             and ev["data"].get("wall") == name]
    if not found:
        return {"why": "question", "text": question}
    act = found[0]["data"].get("act") if len(found) == 1 else None
    return {"why": "wall", "text": question, "wall": name, "act": act}


def _output(folder, v):
    """The check's saved output of verdict v while its bytes still have the verdict's out_sha; None when they do
    not or the file is not there: then the output is lost (P5)."""
    out = v.get("out")
    raw = _bytes(os.path.join(folder, out)) if isinstance(out, str) and OUT_FILE.fullmatch(out) else None
    return raw if raw is not None and _sha(raw) == v.get("out_sha") else None


def _look(folder, v):
    """A fail's look: the check's exit code and its saved output with every run of digits as #; its exit code alone
    when the output is lost."""
    raw = _output(folder, v)
    return (_q(v.get("exit")),) if raw is None else (_q(v.get("exit")), DIGIT_RUN.sub(b"#", raw))


def _stalled(folder, story, stick=False, seen={}):
    """True when the job's last three verdicts are fails with the same look, or no progress."""
    last = [ev["data"] for ev in story if ev["kind"] == "job.verdict"][-3:]
    was, seen[folder] = seen.get(folder), ((last[-1].get("out_sha") if last else None), _seal(folder + "/work"))
    if stick and os.environ.get("MATE_STUCK_STOP") == "1" and last and was == seen[folder] and was[1] is not None:
        return {"why": "no progress"}
    return len(last) == 3 and all(v.get("verdict") == "fail" for v in last) and len(
        {_look(folder, v) for v in last}) == 1


def _checked(home, jid, by, folder):
    """Step 7 and 8: the check runs as mate check does. Return the exit of mate run at a rest, else None. An out/ that
    is a link or no folder before the check ends the runner with mate run's refusal of it, nothing more written
    (P5)."""
    if not _out_real(folder):
        raise _out_refused(folder)
    try:
        code = _judging(home, [jid], by)
    except Infra as error:  # P17 A.12, D.7: a check room that could not run: no verdict, no hint, the job parks
        return _infra(home, jid, by, error)
    except Refused as refusal:
        if not _out_real(folder):  # it turned so since the look above: the check refused it
            raise _out_refused(folder) from None
        return _park(home, jid, by, {"why": "check refused", "text": "refused: %s. Do: %s" % refusal.args})
    finally:
        sys.stdout.flush()
    if code == EXITS["pass"]:
        return RESTS["pass"]
    if code == EXITS["tampered"]:
        return RESTS["tampered"]
    if code == EXITS["fail"]:
        new, story, _ = _story(home, jid)
        if stall := _stalled(folder, story, True):
            _write(home, "job.stall", jid, by, stall if isinstance(stall, dict) else {})
            if isinstance(stall, dict):  # G20: no progress ends the job as spent, as budget step 1 writes it
                book = _Book(new, story)
                _write(home, "job.spent", jid, by,
                       {"counted": book.total, "waits": book.waits, "last": book.last})
                return RESTS["spent"]
    return None


def _hint(folder, jid, story, k, room=False):
    """Write out/hint-<k>.txt, what try k's worker is told, then out/hint-<k>.meta, the shape built; return the first's
    path. Refused, nothing written, when worker-<job>-<k> would be too long, or out/ is a link or no folder (P5)."""
    if _name_long(jid, k):
        raise _name_refused(jid, k)
    if not _out_real(folder):
        raise _out_refused(folder)
    lines = []
    verdicts = [ev["data"] for ev in story if ev["kind"] == "job.verdict"]
    if verdicts:
        v = verdicts[-1]
        judge = _judge_mode(folder)  # P17 B.6 changes only a judge's hint, A.27 only a room's
        lines.append(_verdict_line(jid, v, not room))
        raw = _output(folder, v) if v.get("out") is not None else b""
        if raw is None:
            lines.append("output: lost")  # where the output would stand
        elif raw and judge:  # P17 B.6: the judge's summary in place of the check's output
            lines += [_summary(raw)] if _summary(raw) else []
        elif raw:
            said = raw.decode("utf-8", "replace").split("\n")
            if said[-1] == "":
                said.pop()
            lines.extend(said[-60:])
        if _stalled(folder, story):
            lines.append(STALL)
    park = _latest(story, ("job.park",))
    if park >= 0 and story[park]["data"].get("why") == "wall":
        lines.append("wall: %s" % _text(story[park]["data"].get("wall")))
        if story[park]["data"].get("act") is not None:
            lines.append("act: %s" % _text(story[park]["data"]["act"]))
    answers = [ev["data"] for ev in story if ev["kind"] == "job.give" and ev["data"].get("from") in ("owner", "mate")]
    if answers:
        lines.append("answer:")
        lines.append(_text(answers[-1].get("words") if answers[-1]["from"] == "owner" else answers[-1].get("text")))
    if room and k > 1:  # P17 A.27, L.8: a try room's room line, the today hint's last line (try 1 holds nothing, P5)
        lines.append("room: new for this try; /job/work and /job/arm are as the last try left them")
    raw = "".join(line + "\n" for line in lines).encode("utf-8", "surrogateescape")
    meta = json.dumps({"shape": "today", "sha": _sha(raw), "nonce": None}, separators=COMPACT).encode("ascii")
    for name, body in (("txt", raw), ("meta", meta)):  # P5: the hint, then the shape built and its SHA-256
        fd = _out_file(folder, "hint-%d.%s" % (k, name))
        if fd is None:  # out/ turned into a link or no folder since the look above
            raise _out_refused(folder)
        try:
            _write_at(fd, body, 0)
        finally:
            os.close(fd)
    return os.path.join(folder, "out", "hint-%d.txt" % k)


def _hinted(home, folder, jid, story, k, room=False):
    """P13 8.1: hint.py beside this file writes a product or none hint, with its .meta, and returns its path; _hint
    writes today's, and every hint when hint.py is absent or the job's job.model names no other shape. A room's
    hint names no out/ file, which no room holds (P17 A.27)."""
    place = os.path.join(os.path.dirname(MATE_PY), "hint.py")
    made = os.path.isfile(place) and runpy.run_path(place)["write"](globals(), home, folder, jid, story, k)
    return made or _hint(folder, jid, story, k, room)


def _unroomed_running(home, except_jid=None):
    return next((jid for jid, new in _jobs(home)[0].items() if jid not in (except_jid, "mate") and not _roomed(new)
                 and _running(os.path.join(home, JOBS, jid))), None)

def cmd_spawn(home, args):
    words, by = _opts(args)[1], _by()
    jid, new, folder = _fit_to_run(home, "spawn", words)
    other = _unroomed_running(home, jid) if not _roomed(new) and jid != "mate" else None
    if other is not None:
        raise Refused("another job without a room runs: %s" % other,
                      "wait for %s, or make the job with --room" % other)
    lock = _run_lock(folder)
    if lock is None:
        raise _lock_held(jid)
    try:
        _, _, done, story = _known(home, "spawn", words)
        state = _job_state(home, jid, done, story, held=False)
        if state in ("pass", "tampered"):
            raise Refused("job %s rests as %s" % (jid, state),
                          "see it with mate job show %s, nothing is to be tried" % jid)
        if state in ("spent", "parked"):
            raise Refused("job %s rests as %s" % (jid, state),
                          "give it what it needs first with mate job give %s, then spawn it" % jid)
        _no_unchecked(jid, new)
        if not _out_real(folder):  # after the look at the rest, before anything is written (P5)
            raise _out_refused(folder)
        _no_stop(jid, folder)  # under the run lock, before anything is written
        _ask_walls(home, ["spawn"] + args, by)
        log = _runner_log(folder)  # when it cannot be opened no job.start is written
        if log is None:  # out/ turned into a link or no folder since the look above
            raise _out_refused(folder)
        try:
            append(home, "job.start", jid, by, {})
            _launch(home, jid, lock, log)
        finally:
            os.close(log)
    finally:
        os.close(lock)
    _say("spawned %s" % jid)


def _to_keep(jid, new, story):
    """True when mate keep starts this job's runner again: its last job.start is later than its last rest, or it
    rested as spent or parked and was given something since, with no job.start after that give."""
    if new.get("unchecked") is not None or not _workers(new, story):
        return False
    rests = [i for i, ev in enumerate(story) if ev["kind"] in ("job.spent", "job.park", "job.stop") or (
        ev["kind"] == "job.verdict" and ev["data"].get("verdict") in ("pass", "tampered"))]
    started = _latest(story, ("job.start",))
    if started >= 0 and started > (rests[-1] if rests else -1):
        return True
    i = _latest(story, ("job.spent", "job.park", "job.stop"))
    if i < 0 or story[i]["kind"] == "job.stop":
        return False
    gives = [j for j in range(i + 1, len(story)) if story[j]["kind"] == "job.give"]
    return bool(gives) and not _after(story, gives[0], "job.start")


def _keep_once(home, by):
    """Start every runner that should be alive and is not, each written as a job.start by the caller; return the
    lines to print, revived or skipped, and the first failure or None. Whether a job is to be started is asked again
    under its run lock, so no start follows a rest. A job whose id is too long to run is passed over and named. A
    job whose out/runner.log cannot be opened gets no job.start, and the other jobs are started all the same."""
    jobs, _, runs = _jobs(home)
    said, failed = [], None
    if _route_on():
        for jid, new in jobs.items():
            if _to_keep(jid, new, runs.get(jid, [])) and new.get("ask") is None:
                raise Refused("job %s has no --ask mark while the route switch is on" % jid,
                              "make the job again with --ask specified or --ask open")
    _rooms_kept(home, by, jobs)  # P11: lost rooms are ended before a runner is started
    unroomed = [_unroomed_running(home)] if _unroomed_running(home) else []
    for jid, new in jobs.items():
        if not _to_keep(jid, new, runs.get(jid, [])):
            continue
        folder = os.path.join(home, JOBS, jid)
        if len(jid) > ID_MAX:
            if not _running(folder):
                said.append("skipped %s: its id is longer than %d characters" % (jid, ID_MAX))
            continue
        k = _next_k(runs.get(jid, []))
        if _name_long(jid, k):
            if not _running(folder):
                said.append("skipped %s: try %d would make its worker's name longer than %d characters"
                            % (jid, k, BY_MOST))
            continue
        lock = _folder_fd(folder)
        if lock is None:
            continue
        try:
            if _take(lock) and _to_keep(jid, new, _jobs(home)[2].get(jid, [])):
                if _stop_held(folder):  # a stop is ending it: no job.start
                    said.append("skipped %s: a stop is ending it" % jid)
                    continue
                if not _roomed(new) and jid != "mate":
                    if unroomed: said.append("skipped %s: another job without a room runs" % jid); continue
                    unroomed.append(jid)
                try:
                    log = _runner_log(folder)
                except OSError as error:
                    failed = failed or error
                    continue
                if log is None:  # no job.start, and its other jobs are started (P5)
                    said.append("skipped %s: out/ is not a folder" % jid)
                    continue
                try:
                    append(home, "job.start", jid, by, {})
                    _launch(home, jid, lock, log)
                finally:
                    os.close(log)
                said.append("revived %s" % jid)
        finally:
            os.close(lock)
    return said, failed


# Piece 11: a lost room is ended by the engine's word and by a name mate computes, never by a signal.

def _rooms_kept(home, by, jobs):
    """mate keep: the lost rooms of every job with sixteen keys, each printed as it is ended or left."""
    roomed = [(jid, new) for jid, new in jobs.items() if _roomed(new)]
    if roomed:
        events = _events(home)
        for jid, new in roomed:
            for line in _rooms_end(home, by, jid, new, events):
                _say(line)


def _rooms_stopped(home, by, jid):
    """mate job stop of a job with sixteen keys, after P5's stop and before its job.stop: the job's lost rooms ended as
    mate keep ends them, its own run lock aside, a check's only with the lock on check/ taken without waiting. A stop
    prints none of their lines: its one line is P5's stopped <id>."""
    events = _events(home)
    new = _jobs(home, events)[0].get(jid)
    if new is not None and _roomed(new):
        _rooms_end(home, by, jid, new, events, own=True)


def _lost(home, jid, events):
    """The lost rooms of a job, [(name, k, letter, door folder or None)], each name once, in the order of its latest
    room.start: a name of a room.start of the job, after its job.new, that equals the name mate computes from the
    event's job, k and for, with no room.end of the job of that name with gone true after it, and the door folder
    its room.start names (P17 A.29)."""
    made, found = False, collections.OrderedDict()
    for ev in events:
        if ev["job"] != jid:
            continue
        if not made:
            made = ev["kind"] == "job.new" and _made(ev["data"])
            continue
        d = ev["data"]
        if ev["kind"] == "room.start" and isinstance(d.get("for"), str):
            f, k = {"try": "t", "check": "c", "ladder": "l"}.get(d["for"]), d.get("k")
            if f is not None and type(k) is int and d.get("name") == _room_name(home, jid, f, k):  # k 0 too (line 84)
                found.pop(d["name"], None)
                found[d["name"]] = (k, f, d.get("door") if isinstance(d.get("door"), str) else None)
        elif ev["kind"] == "room.end" and d.get("gone") is True and isinstance(d.get("name"), str):
            found.pop(d["name"], None)
    return [(name, k, f, door) for name, (k, f, door) in found.items()]


def _rooms_end(home, by, jid, new, events, own=False, checks=True):
    """End the job's lost rooms: a try's when the job's run lock is free, taken without waiting and held meanwhile, or
    with own when the caller holds it; a check's, with checks, when the lock on check/ is taken without waiting.
    Return the line of each room, for the caller to print or not."""
    folder, held, fds, said = os.path.join(home, JOBS, jid), {}, [], []
    try:
        for name, k, f, door in _lost(home, jid, events):
            f = "t" if f == "l" else f  # a ladder's room is the runner's, as a try's is
            if f == "c" and not checks:
                continue
            if not (own and f == "t"):
                if f not in held:
                    fd = _folder_fd(folder if f == "t" else os.path.join(folder, "check"))
                    held[f] = fd is not None and _take(fd)
                    if fd is not None:
                        fds.append(fd)
                if not held[f]:
                    continue
            said.append(_end_room(home, by, jid, new, name, k))
            if door and os.path.basename(door).startswith("mate-door-") and not os.path.islink(door):
                shutil.rmtree(door, ignore_errors=True)  # P17 A.29: a killed runner's door folder goes with its room
    finally:
        for fd in fds:
            os.close(fd)
    return said


def _end_room(home, by, jid, new, name, k):
    """One lost room, with the engine of the job's job.new: none of its words when its checksum is not the job's
    room_sha; else alive, and on 0, or 3 for one that was stopped and not removed (P18 C.9), end and alive again.
    room.end as P11 gives it; return the room's line."""
    engine = new["room"]
    if _file_sha(engine, follow=True) != new["room_sha"]:
        return "room left %s: its engine changed" % name
    first = _engine(engine, ["alive", name])[0]
    if first not in (0, 1, 3):
        return "room left %s: the engine cannot tell" % name
    if first != 1:
        _engine(engine, ["end", name])
    gone = first == 1 or _engine(engine, ["alive", name])[0] == 1
    append(home, "room.end", jid, by, {"name": name, "k": k, "gone": gone})
    return "ended room %s" % name if gone else "room left %s: it will not end" % name


def cmd_sweep(home, args):
    """P17 A.29: end the lost rooms of every job whose runner is gone, and remove their door folders."""
    _no_words("sweep", _opts(args)[1])
    for line in _swept(home):
        _say(line)
    return 0


def _swept(home, skip=()):
    """P17 A.29, at the entry of a command that had no pass of its own: the lost rooms of each job with a room whose
    runner is dead, but the jobs in skip, ended with their door folders. A live runner holds its job's run lock, so
    its rooms are left alone."""
    try:  # no job folder: _rooms_end could take no lock, so it ends nothing; P1's time limits, no record read
        if not os.path.isdir(os.path.join(home, JOBS)) or not os.listdir(os.path.join(home, JOBS)):
            return []
    except OSError:
        pass
    events = _events(home)
    roomed = [(jid, new) for jid, new in _jobs(home, events)[0].items() if _roomed(new) and jid not in skip]
    return [line for jid, new in roomed for line in _rooms_end(home, "mate", jid, new, events)]


def cmd_keep(home, args):
    opts, words = _opts(args, ("--every",))
    _no_words("keep", words)
    every = _digits(opts, "--every", 1) if "--every" in opts else None
    by = _by()  # the job.start of each runner it starts is written as the caller's
    _jobs_real(home)
    while True:
        try:
            _home_real(home)  # each round as a fresh mate keep: the home and its jobs folder are looked at again
            _jobs_real(home)
            said, failed = _keep_once(home, by)
        except (OSError, Refused) as error:  # a round that fails as a whole
            if every is None:
                raise
            said, failed = [], error
        for line in said:
            _say(line)
        if failed is not None:  # its line after the lines of its other jobs
            sys.stdout.flush()
            if every is None:
                raise failed
            sys.stderr.write("refused: %s. Do: %s\n" % failed.args if isinstance(failed, Refused) else
                             "failed: %s\n" % failed)  # with --every the rounds go on (P5)
            sys.stderr.flush()
        elif not said:  # it started nothing and passed nothing over
            _say("all running")
        sys.stdout.flush()
        if every is None:
            return 0
        time.sleep(every)


_START = "%Y-%m-%dT%H:%M:%S.000Z"
_PID_RE = re.compile(r"([1-9][0-9]*) ([1-9][0-9]*) ([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.000Z) "
                     r"(0|[1-9][0-9]*) (-|[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.000Z)\n")


def _proc(pid):
    """What the process table shows of the one process pid: (parent, group, start, argv, working folder or None,
    MATE_HOME or None), the start as P1 writes a t, to the second, its fraction 000; None when the table shows no
    living process of that id. Read from /proc on Linux and with ps on the Mac, by these words alone, so the start
    in runner.pid and the start the stop compares are read the same way."""
    if type(pid) is not int or pid < 1:
        return None
    if sys.platform.startswith("linux"):
        return _proc_linux(pid)
    try:
        out = subprocess.run(["ps", "-ww", "-o", "ppid=", "-o", "pgid=", "-o", "stat=", "-o", "lstart=", "-o",
                              "command=", "-p", str(pid)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, env=dict(os.environ, LC_ALL="C", TZ="UTC0")).stdout
    except OSError:
        return None
    rows = out.decode("utf-8", "surrogateescape").splitlines()
    parts = rows[0].split(None, 8) if len(rows) == 1 else []
    if len(parts) < 8 or not (parts[0].isdigit() and parts[1].isdigit()) or parts[2].startswith("Z"):
        return None
    try:
        when = datetime.datetime.strptime(" ".join(parts[3:8]), "%a %b %d %H:%M:%S %Y")
    except ValueError:
        return None
    argv = parts[8].split() if len(parts) == 9 else []
    return int(parts[0]), int(parts[1]), when.strftime(_START), argv, None, None


def _proc_linux(pid):
    base = "/proc/%d" % pid
    try:
        with open(base + "/stat", "rb") as f:
            st = f.read()
        with open(base + "/cmdline", "rb") as f:
            raw = f.read()
        fields = st[st.rindex(b")") + 2:].split()  # after the name: state, parent, group, ... start at 22
        state, parent, group, ticks = fields[0], int(fields[1]), int(fields[2]), int(fields[19])
        with open("/proc/stat", "rb") as f:
            boot = [int(row.split()[1]) for row in f if row.startswith(b"btime ")][0]
    except (OSError, ValueError, IndexError):
        return None
    if state in (b"Z", b"X", b"x"):
        return None
    when = datetime.datetime.fromtimestamp(boot + ticks // os.sysconf("SC_CLK_TCK"), datetime.timezone.utc)
    argv = [part.decode("utf-8", "surrogateescape") for part in raw.split(b"\0")]
    if argv and argv[-1] == "":
        argv.pop()
    cwd, env_home = None, None
    try:
        cwd = os.readlink(base + "/cwd")
        with open(base + "/environ", "rb") as f:
            for pair in f.read().split(b"\0"):
                if pair.startswith(b"MATE_HOME="):
                    env_home = pair[len(b"MATE_HOME="):].decode("utf-8", "surrogateescape")
    except OSError:
        pass
    return parent, group, when.strftime(_START), argv, cwd, env_home


def _pid_read(folder):
    """(the five values of out/runner.pid, None), (None, why it cannot be used), or (None, None) with no file."""
    path = os.path.join(folder, "out", PIDFILE)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None, "%s is not a plain file" % path
            raw = os.read(fd, 256)
        finally:
            os.close(fd)
    except FileNotFoundError:
        return None, None
    except OSError as error:
        return None, "%s cannot be read: %s" % (path, error.strerror)
    found = _PID_RE.fullmatch(raw.decode("ascii", "replace"))
    if found is None or (found.group(4) == "0") != (found.group(5) == "-"):
        return None, "%s does not hold the five values of a runner" % path
    return (int(found.group(1)), int(found.group(2)), found.group(3), int(found.group(4)), found.group(5)), None


def _seen_path(path, cwd):
    """The real path of a path as a process sees it, or None when it is relative and its folder is not known."""
    if not os.path.isabs(path):
        if cwd is None:
            return None
        path = os.path.join(cwd, path)
    return os.path.realpath(path)


def _runs_job(argv, cwd, env_home, home, jid):
    """True when argv is this program's mate run of this job in this home: its first or second word this program's
    path, then, before run ID, one --home HOME or the MATE_HOME the table shows, and nothing else. A home that cannot
    be told is no match."""
    me = os.path.realpath(MATE_PY)
    for i, arg in enumerate(argv[:2]):
        if _seen_path(arg, cwd) != me:
            continue
        rest, there = argv[i + 1:], env_home
        if len(rest) == 4 and rest[0] == "--home":
            there, rest = rest[1], rest[2:]
        if rest != ["run", jid]:
            return False
        seen = _seen_path(there, cwd) if there else None
        return seen is not None and seen == os.path.realpath(home)
    return False


def _the_runner(home, jid, rec):
    """(process id, its group as the table shows it) of the runner out/runner.pid names, when the table shows that
    process as this program's run of this job in this home with the start the file holds; else None."""
    row = _proc(rec[0]) if rec is not None else None
    if row is None or row[2] != rec[2] or not _runs_job(row[3], row[4], row[5], home, jid):
        return None
    return rec[0], row[1]


def _worker_group(jid, rec, story, said):
    """The one group a stop, or a runner that finds the try lock held, may kill as the worker: the fourth value of
    out/runner.pid, when the table shows that process alive with the start of the fifth value, leading a group of
    its own id, and the job's latest job.try with no job.exit after it holds that same number as its group. Else
    None. A group whose leader the table does not show is named once on standard error when said is a set."""
    if rec is None or rec[3] == 0:
        return None
    g, tried = rec[3], _latest(story, ("job.try",))
    if tried < 0 or _after(story, tried, "job.exit") or story[tried]["data"].get("group") != g or type(
            story[tried]["data"].get("group")) is not int:
        return None  # the record refuses: a try that has ended, or another group, is no candidate, and is not named
    row = _proc(g)
    if row is None or row[2] != rec[4]:
        if said is not None and g not in said:
            said.add(g)
            sys.stderr.write("not killed: the group %d of %s has no leader the table shows\n" % (g, jid))
        return None
    return g if row[1] == g else None


def _guarded(pids, groups):
    """None when no process of pids and no group of groups is this process, process 1, or a process this one
    descends from, nor a group that holds one of these, by the table's parent numbers; else the number that is."""
    mine, held, pid = set(), set(), os.getpid()
    while pid >= 1 and pid not in mine:
        mine.add(pid)
        row = _proc(pid)
        if row is None:
            break
        held.add(row[1])
        pid = row[0]
    mine.add(1)
    held.update((1, os.getpgrp()))
    for pid in pids:
        if pid <= 1 or pid in mine:
            return pid
    for group in groups:
        if group <= 1 or group in mine or group in held:
            return group
    return None


def _refuse_guarded(jid, pids, groups):
    """Refuse the stop, exit 2 and one line, before a signal that would reach itself, process 1 or an ancestor."""
    hit = _guarded(pids, groups)
    if hit is not None:
        raise Refused("job %s: the stop would signal %d, which is the stop itself, process 1, a process it descends "
                      "from, or a group that holds one of these" % (jid, hit),
                      "look at out/runner.pid of job %s and the record by hand" % jid)


def _job_stop(home, args):
    """End the job's runner and its worker. out/runner.pid decides the target, the process table only confirms that
    one process, and the record can only refuse: no process found by searching is ever signalled."""
    words, by = _opts(args)[1], _by()
    jid = _known(home, "job stop", words)[0]
    folder = os.path.join(home, JOBS, jid)
    for path in (os.path.join(home, JOBS), folder):  # before the stop lock, before anything is made or signalled
        try:
            real = stat.S_ISDIR(os.lstat(path).st_mode)
        except OSError:
            real = False
        if not real:
            raise Refused("the folder %s is gone, a link or not a folder" % _q(path),
                          "put that folder back, then stop again with mate job stop %s" % jid)
    lock, began, said = _folder_fd(folder), time.monotonic(), set()
    if lock is None:  # it went or changed between the look and the open
        raise Refused("the folder %s is gone, a link or not a folder" % _q(folder),
                      "put that folder back, then stop again with mate job stop %s" % jid)
    runner, told, at, grouped, hard, looked, why = None, None, None, False, False, None, None
    stop = None
    try:
        stop = _stop_lock(jid, folder)  # before its first signal; held until its job.stop stands
        while True:
            now = time.monotonic()
            if looked is None or (now - looked >= 0.5 and runner is None):
                looked = now
                rec, why = _pid_read(folder)
                if runner is None:
                    runner = _the_runner(home, jid, rec)
                    if runner is not None:
                        _refuse_guarded(jid, (runner[0],), (runner[0],) if runner[1] == runner[0] else ())
                        told, at = rec, time.monotonic()  # the file as read at the signal, for the ten second kill
                        _signal(runner[0], signal.SIGTERM)  # the one process the file names and the table shows
                    elif rec is not None and _proc(rec[0]) is not None:  # no process of that id: passed over
                        why = "%s names no runner of job %s with its start" % (os.path.join(folder, "out", PIDFILE),
                                                                              jid)
                if runner is None and not grouped:  # a group with no leader the table shows is named, lock or not
                    group = _worker_group(jid, rec, _story(home, jid)[1], said)
                    if group is not None and not _take(lock):  # killed only while the run lock is still held
                        _refuse_guarded(jid, (), (group,))
                        _kill(group)
                        grouped = True
            if _take(lock):
                break
            if runner is not None and not hard and now - began >= STOP_SECONDS:
                hard = True
                _end_hard(home, jid, told, grouped, said)
                grouped = True
            if runner is not None and now - at >= 3 * STOP_SECONDS:  # no stop waits without end
                raise Refused("the run lock of %s is still held thirty seconds after the stop's signal" % jid,
                              "look for a runner of the job by hand, with ps, end it, then mate job stop %s" % jid)
            if runner is None and now - began >= 3 * STOP_SECONDS:
                raise Refused("job %s: its run lock is still held %d seconds on, and out/runner.pid names no runner "
                              "of it that the process table shows" % (jid, 3 * STOP_SECONDS),
                              "look for a runner of the job by hand, with ps, end it, then mate job stop %s" % jid)
            time.sleep(0.05)
        _rooms_stopped(home, by, jid)  # P11: after P5's stop, before its job.stop
        append(home, "job.stop", jid, by, {})
    finally:
        if lock is not None:
            os.close(lock)
        if stop is not None:
            os.close(stop)
    if runner is None and why is not None:
        sys.stderr.write("not used: %s\n" % why)
    _say("stopped %s" % jid)


def _signal(pid, sig):
    try:
        os.kill(pid, sig)
    except OSError:
        pass


def _end_hard(home, jid, rec, grouped, said):
    """Ten seconds on: kill the runner the stop signalled, with its group only when the table shows it leads one,
    and the group the group sentence allows, outright. out/runner.pid is not read again: both are taken from the
    file as the stop read it at its signal, and each is confirmed by the table, and the group by the record, again."""
    found = _the_runner(home, jid, rec)
    if found is not None:
        pid = found[0]
        if found[1] == pid:
            _refuse_guarded(jid, (pid,), (pid,))
            _kill(pid)
        else:
            _refuse_guarded(jid, (pid,), ())
            _signal(pid, signal.SIGKILL)
    if not grouped:
        group = _worker_group(jid, rec, _story(home, jid)[1], said)
        if group is not None:
            _refuse_guarded(jid, (), (group,))
            _kill(group)


def _walled(story):
    """The data of the job's latest job.park when its why is wall and no try stands after it, else None."""
    i = _latest(story, ("job.park", "job.try"))
    return story[i]["data"] if i >= 0 and story[i]["kind"] == "job.park" and story[i]["data"].get(
        "why") == "wall" else None


def _job_give(home, args):
    opts, words = _opts(args, ("--tries", "--deadline-seconds", "--worker", "--text", "--msg", "--quote"))
    if len(words) != 1:
        raise Refused("mate job give takes one job id, got %d words" % len(words),
                      "run mate job give ID --tries N ...")
    by = _by()
    gifts = [name for name in ("--tries", "--deadline-seconds", "--worker", "--text", "--msg") if name in opts]
    if not gifts and "--quote" not in opts:
        raise Refused("nothing to give", "give at least one of --tries N, --deadline-seconds S, --worker COMMAND, "
                                         "--text TEXT or --msg N --quote TEXT")
    if ("--msg" in opts) != ("--quote" in opts):
        raise Refused("--msg and --quote go together", "give the owner's words as --msg N --quote TEXT")
    if "--text" in opts and "--msg" in opts:
        raise Refused("one answer at a time: --text and --msg both given",
                      "give --text TEXT, or the owner's words with --msg N --quote TEXT")
    data = {}
    if "--tries" in opts:
        data["tries"] = _digits(opts, "--tries", 1)
    if "--deadline-seconds" in opts:
        data["deadline_seconds"] = _digits(opts, "--deadline-seconds", 1)
    for name in ("--worker", "--text"):
        if opts.get(name) == "":
            raise Refused("%s is empty" % name, "give %s some text" % name)
    _hold(home)
    jid, new, _, story = _known(home, "job give", words)
    if "--worker" in opts and len(new) in (len(NEW_KEYS), len(NEW_KEYS) + 1):
        raise Refused("job %s holds the seven keys of piece 2 in its job.new, and a job's numbers are fixed there"
                      % jid,
                      "make the job again with mate job new ID ... --worker COMMAND")
    walled = _walled(story)
    if walled is not None and "--msg" not in opts:
        act = walled.get("act")
        raise Refused("job %s was parked by wall %s and takes only the owner's words"
                      % (jid, _text(walled.get("wall"))),
                      "mate allow %s --act %s --msg N --quote TEXT, then mate job give %s --msg N --quote TEXT"
                      % (_text(walled.get("wall")), "TEXT" if act is None else shlex.quote(_text(act)), jid))
    if "--worker" in opts:
        data["worker"] = opts["--worker"]
    if "--text" in opts:
        data.update({"from": "mate", "text": opts["--text"]})
    if "--msg" in opts:
        found = _Asks(home)
        n = found.message(opts["--msg"])
        span, quoted = _quoted(found, n, opts["--quote"])
        data.update({"from": "owner", "msg": n, "span": list(span), "words": quoted})
    if gifts == ["--msg"]:  # the owner's own words alone are always taken
        _ready("job.give", jid, by, data)
    else:
        _guard(home, ["job", "give"] + args, by, "job.give", jid, data)
    append(home, "job.give", jid, by, data)
    _say("given to %s" % jid)


# Piece 7: attention. Nothing is stored: every item is computed from the record at the moment of looking, and mate
# next, board and brief are three views of one set. A seen only quiets mate next: an act or the owner's words end an
# item.

ORDER = ("answer", "words", "tampered", "parked", "spent", "stuck", "stopped", "unproven", "pass", "ask")
TAKES = ("question", "words", "tampered", "unproven", "parked", "stopped", "mark")  # the kinds an owner.answer ends
# P8's order of every list of marks
MARKS = ("asleep", "pass", "proof", "seen", "unasked", "stretch", "unread", "find")
WATCH_FORM = {"watch.mark": ("mark", "key", "on", "text", "asleep"),
              "watch.end": ("k", "ask", "plant", "marks", "shown", "dropped", "read", "unread", "model", "url",
                            "seconds", "tokens_in", "tokens_out", "watch_sha", "tape", "tape_sha", "report",
                            "report_sha")}
ITEM_FORM = {"item.seen": ("item", "kind", "note"), "owner.question": ("text",),
             "owner.answer": ("item", "kind", "msg", "words")}
ITEM_RE = re.compile(r"i([1-9][0-9]*)")
WAIT_RE = re.compile(r"0|[1-9][0-9]*")
PUT_MAX, WAIT_MAX, BOARD_LINES, BRIEF_LINES, CUT = 500, 3600, 14, 12, 60


def _asked_text(value):
    """A question's text: 1 to 500 characters with none of the line breaks a note may not hold."""
    return isinstance(value, str) and 1 <= len(value) <= PUT_MAX and not any(c in BREAKS for c in value)


def _job_kind(home, jid, done, story, held):
    """The kind of item a job raises by its last job event, or None."""
    state = _job_state(home, jid, done, story, held)
    if state == "pass" and jid == LOOP_JOB:  # P9: the job mate raises no pass item
        return None
    if state in ("tampered", "unproven", "parked", "spent", "stopped", "pass"):
        return state
    if state in ("fail", "new") and any(ev["kind"] in ("job.try", "job.start", "job.verdict") for ev in story):
        return "stuck"
    return None


class _Items:
    """The open items of the record, read once in record order. A line of item.seen, owner.question or owner.answer
    counts only in the form its command writes and while the item it names is open: any other is passed over."""

    def __init__(self, home):
        self.home = home
        events = _events(home)
        self.found = found = _Asks(home, events)
        self.items, self.seen, self.answered = {}, {}, {}  # answered: item n: the kind an owner.answer ended it as
        self.ended, self.end = set(), None  # the tries whose watch.end counted, and the latest that counts
        self.keys = set()  # the keys of the watch.mark lines that count: of several with one key the first counts
        first = {}  # n: the first line of the record that holds it, the one that stands for the items (P7)
        for ev in events:
            first.setdefault(ev["n"], ev)
        self.first, self.place = first, found.place  # before and after: by place
        self._static(found, first)
        jobs, verdicts, runs, last, heard = {}, {}, {}, {}, set()
        said = _said(lambda: found, heard)
        for ev in events:
            if ev["kind"] == "owner.msg":
                heard.add(ev["n"])
            if first[ev["n"]] is not ev:  # a later line with that n raises no item, ends none and takes none over
                if ev["kind"] == "owner.answer" and _keys(ev["data"], ITEM_FORM["owner.answer"]):
                    self._answer(ev, jobs, False)  # its cover is read from its line all the same (P3)
                elif ev["kind"] in ("job.new", "job.verdict") or ev["kind"] in RUN_KINDS:  # read as its kind, as
                    self._job_line(ev, jobs, verdicts, runs, said, last, False)  # every reader does, raising none
                elif ev["kind"] == "watch.end":  # read as any watch.end: it may give the watcher line (P7, P8)
                    self._watch(ev, jobs, runs)
                elif ev["kind"] == "owner.msg" and found.msgs.get(ev["n"]) is ev and ev["n"] not in self.items:
                    self.items[ev["n"]] = {"kind": "words", "subject": "msg %d" % ev["n"], "job": None,
                                           "damaged": True, "stretches": []}  # damaged by the shared n (P7)
                continue
            kind, jid = ev["kind"], ev["job"]
            if kind in ("job.new", "job.verdict") or kind in RUN_KINDS:
                self._job_line(ev, jobs, verdicts, runs, said, last, True)
            elif kind in ITEM_FORM and _keys(ev["data"], ITEM_FORM[kind]):
                getattr(self, "_" + kind.split(".")[1])(ev, jobs)
            elif kind in WATCH_FORM:
                self._watch(ev, jobs, runs)
        for jid, n in last.items():  # the job items as they stand now, with the run lock looked at
            k = _job_kind(home, jid, verdicts.get(jid, []), runs.get(jid, []), True)
            if k is None or self.answered.get(n) == k:  # an answer of another kind leaves it open under the new kind
                self._end(n, jid)
            else:
                self.items[n] = dict(self.items.get(n, {}), kind=k, subject=jid, job=jid)
        for n, item in list(self.items.items()):
            if item["kind"] == "pass" and self._passed(item["job"]):
                del self.items[n]
            elif item["kind"] == "words" and not item["damaged"]:  # the words of an answer read above cover too
                item["stretches"] = _uncovered(found.text(n), found.covered(n))
                if not item["stretches"]:
                    del self.items[n]

    def _static(self, found, first):
        """The items of messages and asks, as they stand now, each raised only by the first line of its n."""
        for n in found.msgs:
            if first[n] is not found.msgs[n]:  # its words item is raised at its own line, in the loop
                continue
            text = found.text(n)
            stretches = None if text is None else _uncovered(text, found.covered(n))
            if text is None or stretches:
                self.items[n] = {"kind": "words", "subject": "msg %d" % n, "job": None, "damaged": text is None,
                                 "stretches": stretches or []}
        for aid, d in found.order:
            at = first[int(aid[1:])]  # an ask whose n a line before its own holds, or a second ask of one n: no item
            if d is not found.asks[aid] or (at["kind"], at["job"]) != ("ask.new", None) or list(
                    at["data"].values()) != list(d.values()):
                continue
            if not d["told"] and found.state(aid, d) == "open":
                line = "\t".join((aid, "open", str(d["msg"]), _plain(d["words"][0])[:SHOWN]))
                self.items[int(aid[1:])] = {"kind": "ask", "subject": aid, "job": None, "line": line}

    def _job_line(self, ev, jobs, verdicts, runs, said, last, raises):
        """Take a job line into the jobs; one that counts is a newer job event of its job (P7)."""
        jid = ev["job"]
        was = len(runs.get(jid, ())) if jid in jobs else None
        _counted(ev, jobs, verdicts, runs, said)
        if jid in jobs and (was is None or len(runs.get(jid, ())) > was):  # a job event that counts
            self._job_event(ev, jid, last, verdicts.get(jid, []), runs.get(jid, []), raises)

    def _job_event(self, ev, jid, last, done, story, raises=True):
        """A newer job event ends the job's item, may raise one under its own n, and ends an answer it carries out.
        A later line of a shared n raises none: the job has no item until a newer job event raises one (P7)."""
        if jid in last:
            self._end(last.pop(jid), jid)
        k = _job_kind(self.home, jid, done, story, False) if raises else None
        if raises:
            last[jid] = ev["n"]
        if k is not None:
            self.items[ev["n"]] = {"kind": k, "subject": jid, "job": jid}
        d = ev["data"]
        for n, item in list(self.items.items()):
            if item["kind"] == "answer" and item["job"] == jid and (
                    (ev["kind"] == "job.start" and jid != LOOP_JOB) or (
                    ev["kind"] == "job.give" and d.get("from") == "owner" and type(d.get("msg")) is int
                    and d.get("msg") == item["msg"] and d.get("words") == item["words"])):
                del self.items[n]

    def _end(self, n, jid):
        """End the job's own item under n. The words item of a message damaged by a shared n, raised at the
        message's own line under that n, is no item of the job and stays (P7)."""
        item = self.items.get(n)
        if item is not None and item["job"] == jid and item["subject"] == jid:
            del self.items[n]

    def _open(self, n, ev):
        """The item n when it is open at the line ev, else None: raised by a line that stands before ev in the record,
        by place whatever the n, and not ended up to ev."""
        if type(n) is not int or n not in self.first or self.place[id(self.first[n])] >= self.place[id(ev)]:
            return None
        return self.items.get(n)

    def _question(self, ev, jobs):
        text = ev["data"]["text"]
        if _asked_text(text) and (ev["job"] is None or ev["job"] in jobs):
            self.items[ev["n"]] = {"kind": "question", "subject": None, "job": ev["job"], "text": text}

    def _seen(self, ev, jobs):
        d = ev["data"]
        item = self._open(d["item"], ev)
        if item and item["kind"] not in ("question", "mark") and d["kind"] == item["kind"] and ev["job"] is None and (
                d["note"] is None or _note(d["note"])):
            kinds = self.seen.setdefault(d["item"], {})
            kinds[item["kind"]] = min(kinds.get(item["kind"], ev["n"]), ev["n"])  # the lowest n of its kind (P7)

    def _watch(self, ev, jobs, runs):
        """A watch.mark or watch.end line counts as P8 says of lines written by hand: a mark raises an item of kind
        mark, and of the watch.end lines of one try the first that fits counts."""
        d, jid, kind = ev["data"], ev["job"], ev["kind"]
        if jid not in jobs or not isinstance(d, dict) or not _keys(d, WATCH_FORM[kind]) or not _watch_form(
                kind, d, getattr(ev, "line", None)):
            return
        by, head = ev["by"], "worker-%s-" % jid
        if not (isinstance(by, str) and by.startswith(head) and ITEM_RE.fullmatch("i" + by[len(head):])):
            return
        k = int(by[len(head):])
        story = runs.get(jid, [])
        if not any(e["kind"] == "job.try" and isinstance(e["data"], dict) and type(e["data"].get("k")) is int
                   and e["data"]["k"] == k for e in story):
            return
        if any(e["kind"] == "job.exit" and isinstance(e["data"], dict) and type(e["data"].get("k")) is int
               and e["data"]["k"] == k for e in story):
            return
        tape = os.path.join(self.home, JOBS, jid, "watch", "tape-%d.jsonl" % k)
        try:
            if not stat.S_ISREG(os.lstat(tape).st_mode):
                return
        except OSError:
            return
        if kind == "watch.mark":
            if d["key"] not in self.keys:  # of several with one key that would count, the first counts
                self.keys.add(d["key"])
                self.items[ev["n"]] = {"kind": "mark", "subject": d["key"], "job": None, "mark": d["mark"],
                                       "asleep": d["asleep"]}
        elif d["k"] == k and (jid, k) not in self.ended:
            self.ended.add((jid, k))
            self.end = ev

    def _answer(self, ev, jobs, ends=True):
        """A line counts as P7 asks of a hand line. Its words cover what they stand on in the message (P3) when its
        kind is one mate answer takes, and it ends the item only while the item's kind is its kind. Without ends, a
        line whose n an earlier line holds, it covers as it would and raises and ends no item."""
        d = ev["data"]
        n, kind, m, words = d["item"], d["kind"], d["msg"], d["words"]
        item = self._open(n, ev)
        if not item or not self.takes(item) or ev["job"] != item["job"] or not isinstance(words, str):
            return
        if kind not in TAKES:
            return
        ok = type(m) is int and m in self.found.msgs and n < m and self.place[id(self.found.msgs[m])] < self.place[
            id(ev)]  # a message greater than the item that stands before this line, by place (P7)
        text = self.found.text(m) if ok else None
        span = next(_fits(text, words), None) if text is not None else None
        if span is None or text[span[0]:span[1]] != words:
            return
        self.found.at = ev
        self.found.take(m, list(span), words)
        if not ends or kind != item["kind"]:  # the limit of line 123 is on the ending, not the cover
            return
        self.answered[n] = kind
        del self.items[n]
        if item["job"] is not None:
            self.items[ev["n"]] = {"kind": "answer", "subject": "i%d" % n, "job": item["job"], "msg": m,
                                   "words": words, "about": item}

    def _passed(self, jid):
        """True when at least one ask is linked to the job and every ask linked to it is done."""
        linked = [(aid, d) for aid, d in self.found.order if jid in self.found.links.get(aid, ())]
        return bool(linked) and all(self.found.state(aid, d) == "done" for aid, d in linked)

    def takes(self, item):
        """True for an item that an owner.answer ends."""
        return item["kind"] in TAKES and (item["kind"] != "words" or item["damaged"])

    def mate(self):
        """The first mate's open items as (n, item), in the fixed order."""
        return sorted(((n, i) for n, i in self.items.items() if i["kind"] not in ("question", "mark")),
                      key=lambda pair: (ORDER.index(pair[1]["kind"]), pair[0]))

    def questions(self):
        """The owner's open questions as (n, item), lowest id first."""
        return sorted(((n, i) for n, i in self.items.items() if i["kind"] == "question"), key=lambda pair: pair[0])

    def marks(self):
        """The open marks as (n, item): asleep first, then in P8's order of marks, lowest id first within a kind."""
        return sorted(((n, i) for n, i in self.items.items() if i["kind"] == "mark"),
                      key=lambda pair: (MARKS.index(pair[1]["mark"]), pair[0]))

    def is_seen(self, n):
        return self.items[n]["kind"] in self.seen.get(n, ())

    def running(self):
        """The ids of running jobs, in order of creation."""
        found = self.found
        return [jid for jid in found.jobs if _job_state(self.home, jid, found.verdicts.get(jid, []),
                                                         found.runs.get(jid, [])) == "running"]


def _job_evidence(items, jid, kind):
    found, home = items.found, items.home
    new, done, story = found.jobs[jid], found.verdicts.get(jid, []), found.runs.get(jid, [])
    lines = [_row(home, jid, new, done, story), os.path.join(home, JOBS, jid)]
    if done:
        lines.append(_verdict_line(jid, done[-1]))
    lines += ["ask %s %s" % (aid, found.state(aid, d)) for aid, d in found.order if jid in found.links.get(aid, ())]
    roads = {"spent": ["mate job give %s --tries N" % jid], "stuck": ["mate spawn %s" % jid],
             "stopped": ["mate spawn %s" % jid], "pass": ["mate ask link ASK --job %s" % jid],
             "tampered": ["mate put --job %s --text TEXT" % jid], "unproven": ["mate put --job %s --text TEXT" % jid]}
    if kind == "parked":
        i = _latest(story, ("job.park",))
        park = story[i]["data"] if i >= 0 else {}
        lines.append("why: %s" % _text(park.get("why")))
        if park.get("text") is not None:
            lines.append("text: %s" % _text(park.get("text")))
        roads["parked"] = ["mate put --job %s --text TEXT" % jid]
        if park.get("why") != "wall":
            roads["parked"].insert(0, "mate job give %s --text TEXT" % jid)
    return lines, roads[kind]


def _evidence(items, n, item):
    """The evidence lines and the roads of an item, as mate next prints them."""
    kind = item["kind"]
    if kind == "answer":
        about = item["about"]
        lines = ["asked: %s" % about["text"] if about["kind"] == "question" else
                 "about: %s %s" % (about["kind"], about["subject"]), "his words: %s" % item["words"]]
        roads = ["mate job give %s --msg %d --quote %s" % (item["job"], item["msg"], shlex.quote(item["words"])),
                 "mate spawn %s" % item["job"]]
    elif kind == "words" and item["damaged"]:
        lines, roads = ["damaged"], []
    elif kind == "words":
        text = items.found.text(n)
        lines = ["%d-%d\t%s" % (s, e, _plain(text[s:e])) for s, e in item["stretches"]]
        roads = ["mate ask add --msg %d --quote TEXT" % n]
    elif kind == "ask":
        lines = [item["line"]]
        roads = ["mate ask link %s --job JOB" % item["subject"], "mate ask proof %s PATH" % item["subject"]]
    else:
        lines, roads = _job_evidence(items, item["job"], kind)
    if items.takes(item):
        roads.append("mate answer i%d --msg N --quote TEXT" % n)
    return lines, roads + ["mate seen i%d --note TEXT" % n]


def cmd_next(home, args):
    opts, words = _opts(args, ("--wait",))
    _no_words("next", words)
    wait = opts.get("--wait", "600")
    if not WAIT_RE.fullmatch(wait) or int(wait) > WAIT_MAX:
        raise Refused("--wait %s is not a number of seconds from 0 to %d" % (_q(wait), WAIT_MAX),
                      "give --wait S as digits with no zero in front, like 60, or 0 to look once")
    start = time.monotonic()
    while True:
        items = _Items(home)
        for n, item in items.mate():
            if not items.is_seen(n) and not (item.get("job") == LOOP_JOB and item["subject"] == LOOP_JOB):
                lines, roads = _evidence(items, n, item)
                _say("i%d %s %s" % (n, item["kind"], item["subject"]))
                for line in lines:
                    _say("  " + line)
                for road in roads:
                    _say("do: " + road)
                return 0
        left = start + int(wait) - time.monotonic()
        if left <= 0:
            _say("nothing waits")
            return 1
        time.sleep(min(2, left))


def _item_id(command, words):
    """The n of `mate <command> ID`; refuses a word that is not i and a number."""
    if len(words) != 1:
        raise Refused("mate %s takes one item id, got %d words" % (command, len(words)),
                      "run mate %s ID with an id from mate next" % command)
    m = ITEM_RE.fullmatch(words[0])
    if not m:
        raise Refused("%s is not an item id, i and a number" % _q(words[0]), "take the id from mate next")
    return int(m.group(1))


def cmd_seen(home, args):
    opts, words = _opts(args, ("--note",))
    n = _item_id("seen", words)
    note, by = _restated(opts), _by()
    _hold(home)
    items = _Items(home)
    item = items.items.get(n)
    if item is None:
        raise Refused("there is no open item i%d" % n, "see what waits with mate next")
    if item["kind"] in ("question", "mark"):
        raise Refused("i%d is a %s for the owner, and only his answer takes it" % (n, item["kind"]),
                      "mate answer i%d --msg N --quote TEXT with his words" % n)
    if items.is_seen(n):
        raise Refused("i%d has a seen of its kind %s already" % (n, item["kind"]),
                      "see what else waits with mate next")
    data = {"item": n, "kind": item["kind"], "note": note}
    _guard(home, ["seen"] + args, by, "item.seen", None, data)
    append(home, "item.seen", None, by, data)
    _say("seen i%d" % n)


def cmd_put(home, args):
    opts, words = _opts(args, ("--text", "--job"))
    _no_words("put", words)
    if "--text" not in opts:
        raise Refused("no --text given", "give the question as --text TEXT")
    text, job = opts["--text"], opts.get("--job")
    if not _asked_text(text):
        raise Refused("--text must be 1 to %d characters with no line break" % PUT_MAX,
                      "put the question on one shorter line")
    by = _by()
    _hold(home)
    if job is not None and job not in _jobs(home)[0]:
        raise Refused("there is no job %s in the record" % _q(job), "see mate job list, or put it with no --job")
    data = {"text": text}
    _guard(home, ["put"] + args, by, "owner.question", job, data)
    _say("put i%d" % append(home, "owner.question", job, by, data))


def cmd_answer(home, args):
    opts, words = _opts(args, ("--msg", "--quote"))
    n = _item_id("answer", words)
    for option in ("--msg", "--quote"):
        if option not in opts:
            raise Refused("no %s given" % option, "run mate answer ID --msg N --quote TEXT with the owner's words")
    by = _by()
    _hold(home)
    items = _Items(home)
    item = items.items.get(n)
    if item is None or not items.takes(item):
        raise Refused("there is no open item i%d that his answer takes" % n,
                      "answer a question, a damaged words, a mark or a tampered, unproven, parked or stopped item, "
                      "see mate board")
    found = items.found
    m = found.message(opts["--msg"])
    if m <= n:
        raise Refused("message %d is not later than item i%d" % (m, n),
                      "store his answer with mate hear FILE and give its number")
    span, quoted = _quoted(found, m, opts["--quote"])
    data = {"item": n, "kind": item["kind"], "msg": m, "words": quoted}
    _ready("owner.answer", item["job"], by, data)  # his words are always taken: no wall is asked
    append(home, "owner.answer", item["job"], by, data)
    _say("answered i%d by message %d" % (n, m))


def _stamp():
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime())


def _kinds(mine, marks=()):
    """The sixth line of mate board: mark first when marks are open, then each kind with open items, in the fixed
    order, with its count."""
    counts = collections.Counter(item["kind"] for _, item in mine)
    kinds = ["mark %d" % len(marks)] if marks else []
    return ", ".join(kinds + ["%s %d" % (kind, counts[kind]) for kind in ORDER if counts[kind]]) or "none"


def _mark_line(n, item):
    """A mark's line on the board and in the brief, with (asleep) when its run missed its plant."""
    return "i%d mark %s%s" % (n, item["subject"], " (asleep)" if item["asleep"] else "")


def _watch_form(kind, d, line):
    """True when the data of a watch.mark or watch.end has the forms P8 gives its keys; line, the watch.end's own,
    for how its seconds are written."""
    def whole(v):
        return type(v) is int and v >= 0

    def sha(v):
        return isinstance(v, str) and HASH_RE.fullmatch(v) is not None
    if kind == "watch.mark":
        return (d["mark"] in MARKS and isinstance(d["key"], str) and d["key"].startswith(d["mark"] + " ")
                and isinstance(d["on"], list) and all(whole(x) for x in d["on"]) and isinstance(d["text"], str)
                and type(d["asleep"]) is bool)
    return (type(d["k"]) is int and d["k"] >= 1 and isinstance(d["ask"], str)
            and d["plant"] in ("caught", "missed", "none") and all(whole(d[x]) for x in ("marks", "shown", "dropped",
                                                                                        "unread"))
            and isinstance(d["read"], list) and all(whole(x) for x in d["read"]) and isinstance(d["model"], str)
            and isinstance(d["url"], str) and type(d["seconds"]) in (int, float) and d["seconds"] >= 0
            and (type(d["seconds"]) is int or math.isfinite(d["seconds"]))  # 1e999 reads as no number of seconds
            and _side_value(_written(line)["seconds"]) is not None  # at most three decimals as written, no exponent
            and all(d[x] is None or whole(d[x]) for x in ("tokens_in", "tokens_out"))
            and all(sha(d[x]) for x in ("watch_sha", "tape_sha", "report_sha"))
            and isinstance(d["tape"], str) and isinstance(d["report"], str))


def _watcher(items):
    """The line watcher: of mate board and mate brief, from the latest watch.end that counts, by P8's four words."""
    end = items.end
    if end is None:
        return "watcher: none"
    d, t = end["data"], end["t"]
    if d["plant"] == "missed":
        word = "asleep"
    else:
        word = ("awake" if d["plant"] == "caught" else "nothing to read") if _holds(items, end) else "stale"
    return "watcher: %s %s %s unread %d" % (word, t[:10], t[11:16], d["unread"])


def _holds(items, end):
    """The rest that awake and nothing to read need: younger than 24 hours, watch.py beside mate.py unchanged, tape
    and report plain files in the job's watch/ with their checksums, and the job pass on a job.verdict after it."""
    d, jid, home = end["data"], end["job"], items.home
    when = _when(end["t"]) if isinstance(end["t"], str) else None
    if when is None or not (_now() - when).total_seconds() < 24 * 3600:
        return False
    if d["watch_sha"] != _file_sha(os.path.join(os.path.dirname(os.path.abspath(__file__)), "watch.py"), True):
        return False
    folder = os.path.join(home, JOBS, jid, "watch")
    for name, sha in (("tape", "tape_sha"), ("report", "report_sha")):
        path = os.path.normpath(os.path.join(home, JOBS, jid, d[name]))
        if os.path.dirname(path) != folder or _file_sha(path) != d[sha]:
            return False
    done, story = items.found.verdicts.get(jid, []), items.found.runs.get(jid, [])
    i = _latest(story, ("job.verdict",))
    return (i >= 0 and items.place[id(story[i])] > items.place[id(end)] and isinstance(story[i]["data"], dict)
            and story[i]["data"].get("verdict") == "pass" and _job_state(home, jid, done, story) == "pass")


def _fold(lines, most):
    """At most `most` lines; when there are more, the last is and <x> more."""
    if len(lines) <= most:
        return lines
    return lines[:most - 1] + ["and %d more" % (len(lines) - most + 1)]


def cmd_board(home, args):
    _no_words("board", _opts(args)[1])
    items = _Items(home)
    found, mine, asked, marks = items.found, items.mate(), items.questions(), items.marks()
    states = collections.Counter(found.state(aid, d) for aid, d in found.order)
    lines = ["i%d %s" % (n, item["text"]) for n, item in asked]
    for n, item in marks:  # a mark written with asleep true keeps (asleep) whole when it is cut
        line = _mark_line(n, item)
        lines.append(line if not item["asleep"] or len(line) <= CUT else
                     line[:CUT - 1 - len(" (asleep)")] + "\u2026" + " (asleep)")
    lines += ["i%d %s %s" % (n, item["kind"], item["subject"]) for n, item in mine]
    lines = [line if len(line) <= CUT else line[:CUT - 1] + "\u2026" for line in lines]
    head = ["board %s UTC" % _stamp(),
            "your asks: %d done, %d shown, %d started, %d open" % tuple(states[s] for s in STATES[:4]),
            "jobs running: %d" % len(items.running()), "for you: %d" % (len(asked) + len(marks)),
            "the mate: %d open, %d only seen" % (len(mine), sum(1 for n, _ in mine if items.is_seen(n))),
            _kinds(mine, marks), _watcher(items)]
    for line in head + _fold(lines, BOARD_LINES):
        _say(line)


def _captured(command, home):
    """The lines a read command prints, kept from standard output."""
    out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", errors="surrogateescape")
    try:
        with contextlib.redirect_stdout(out):
            command(home, [])
    except Refused as refusal:
        return ["refused: %s. Do: %s" % refusal.args]
    out.flush()
    return out.buffer.getvalue().decode("utf-8", "surrogateescape").splitlines()


def cmd_brief(home, args):
    _no_words("brief", _opts(args)[1])
    record = _captured(cmd_verify, home)
    asks = [line for line in _captured(cmd_asks, home) if line.startswith("asks:")]
    items = _Items(home)
    mine, asked, marks = items.mate(), items.questions(), items.marks()
    lines = ["i%d %s %s" % (n, item["kind"], item["subject"]) for n, item in mine]
    lines += ["i%d question %s" % (n, item["text"]) for n, item in asked]
    lines += [_mark_line(n, item) for n, item in marks]
    head = ["brief %s UTC" % _stamp(), "record: " + (record[0] if record else ""),
            "running: " + (" ".join(items.running()) or "none")] + asks[:1] + [_kinds(mine, marks), _watcher(items)]
    for line in head + _fold(lines, BRIEF_LINES):
        _say(line)


def cmd_items(home, args):
    """Every open item, with no fold: his questions, the marks, the first mate's, each in the order of the board."""
    _no_words("items", _opts(args)[1])
    items = _Items(home)
    for n, item in items.questions() + items.marks() + items.mate():
        m = items.seen.get(n, {}).get(item["kind"])
        _say("\t".join(("i%d" % n, item["kind"], "-" if item["subject"] is None else item["subject"],
                        "-" if m is None else "seen %d" % m)))



# The kinds that a command of mate writes, each with the command that writes it: not mate log's to write.
WRITTEN = {"record.repair": "mate itself, when it sets a bad tail aside",
           "job.new": "mate job new", "job.model": "mate job new", "job.verdict": "mate check",
           "owner.msg": "mate hear", "ask.new": "mate ask add", "ask.link": "mate ask link",
           "ask.proof": "mate ask proof", "ask.drop": "mate ask drop",
           "wall.refuse": "mate itself, when a wall refuses", "wall.pass": "mate itself, when an allow is spent",
           "wall.add": "mate wall add", "wall.drop": "mate wall drop", "wall.allow": "mate allow",
           "stretch.start": "mate start", "stretch.end": "mate handover", "shell.line": "mate wall ask shell",
           "job.try": "the runner of mate run", "job.exit": "the runner of mate run",
           "job.wait": "the runner of mate run", "job.park": "the runner of mate run",
           "job.stall": "the runner of mate run", "job.spent": "the runner of mate run",
           "job.start": "mate spawn and mate keep",
           "job.stop": "mate job stop", "job.give": "mate job give",
           "item.seen": "mate seen", "owner.question": "mate put", "owner.answer": "mate answer"}

# Piece 11's kinds, each written by the commands that make or end a room.
WRITTEN.update(dict.fromkeys(("room.start", "room.end"), "mate run and mate spawn for a try's room, mate check for a "
                             "check's room, and mate keep and mate job stop for a lost room"))

# Piece 10: side by side, with the numbers. A sealed set of jobs, run through the old first mate and through the new
# core, printed as one table: every new number is computed from the record, every old one names the file it is read
# from. Nothing of the old first mate is run, read or written but the one file --old and the files its lines name.
WRITTEN["side.set"] = "mate side seal"
WRITTEN.update({"job.switches": "mate job new", "ladder.end": "the runner of mate run"})  # P17
SIDE_FORM = ("set", "jobs")  # the data of side.set, in its order
SIDE_RUN = ("job", "run", "task", "check", "verdict", "seconds", "tries", "tokens", "model", "harness")
SIDE_NUMBER = ("v", "from", "sha")  # a number of the old side, and its verdict, in this order
SIDE_AIMS = ("lines", "words", "tokens")
SIDE_VERDICTS = ("pass", "fail", "not finished")
SIDE_NOT = "not known"
SIDE_DECIMALS = re.compile(r"[0-9]+(?:\.([0-9]+))?")  # a number of 0 or more with no exponent: its decimals
SIDE_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')  # a JSON string, escapes and all
SIDE_WHITE = " \t\n\r"  # the white space JSON allows between its parts
SIDE_SET_ROAD = "make DIR a folder of job folders, each holding task.md and check/ with an executable run, and no link"
SIDE_FILE_ROAD = "write the old file as mate side reads it: one compact JSON object per line, its keys in their order"
SIDE_FORM_WHY = {"v": "not a whole number of 0 or more or a number of 0 or more with at most three decimals and no"
                      " exponent",
                 "verdict": "its v is not one of pass, fail and not finished"}
_MATE_SHA = []  # the checksum of the mate.py that runs a runner, read once when the runner starts


def _mate_sha():
    """The SHA-256 of the bytes of the mate.py that runs the runner, read once, when the runner starts: the mate_sha
    of every job.try it writes (P5, step 2 of a round)."""
    if not _MATE_SHA:
        with open(MATE_PY, "rb") as f:
            _MATE_SHA.append(_sha(f.read()))
    return _MATE_SHA[0]


def _side_read(top):
    """(the jobs of the set at top, each [name, task, check], sorted by name as bytes, None), or (None, the why that
    names the first entry, in order of name as bytes, that is not as a set asks). top itself may not be a link,
    written with a slash at its end or without."""
    try:
        mode = os.lstat(top.rstrip("/") or top).st_mode
    except FileNotFoundError:
        return None, "it does not exist"
    except (OSError, ValueError) as error:
        return None, "it cannot be read: %s" % error
    if not stat.S_ISDIR(mode):
        return None, "it is a link" if stat.S_ISLNK(mode) else "it is not a folder"
    jobs = []
    try:
        for name in sorted(os.listdir(top), key=os.fsencode):
            job = _side_job(os.path.join(top, name), name)
            if isinstance(job, str):
                return None, job
            jobs.append(job)
    except OSError as error:
        return None, "it cannot be read: %s" % error
    return jobs, None


def _side_job(folder, name):
    """[name, task, check] of one entry of a set, or the why naming its first part that is not as a set asks: a
    folder of the job pattern that holds task.md, a file that is not empty, and check/ as P2's --check takes a folder,
    and nothing else. Its task is the SHA-256 of task.md, its check the seal of check/ as P2 computes it."""
    if not JOB_RE.fullmatch(name):
        return "entry %s is not of the job pattern" % _q(name)
    mode = os.lstat(folder).st_mode
    if not stat.S_ISDIR(mode):
        return "entry %s is %s" % (_q(name), "a link" if stat.S_ISLNK(mode) else "not a folder")
    task = check = None
    for part in sorted(os.listdir(folder), key=os.fsencode):
        path, rel = os.path.join(folder, part), name + "/" + part
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode):
            return "%s is a link" % _q(rel)
        if part == "task.md":
            if not stat.S_ISREG(st.st_mode) or not st.st_size:
                return "%s is not a file, or is empty" % _q(rel)
            task = _file_sha(path)
            if task is None:
                return "%s cannot be read" % _q(rel)
        elif part == "check":
            why = _side_check(path, rel) if stat.S_ISDIR(st.st_mode) else "%s is not a folder" % _q(rel)
            if why is not None:
                return why
            check = _seal(path)
            if check is None:
                return "%s cannot be sealed" % _q(rel)
        else:
            return "%s stands in the set, where a job folder holds task.md and check/ alone" % _q(rel)
    if task is None:
        return "entry %s has no task.md" % _q(name)
    if check is None:
        return "entry %s has no check/" % _q(name)
    return [name, task, check]


def _side_check(top, rel):
    """None when the folder top is a check as P2's --check takes a folder: files and folders alone, each file one that
    can be read, and an executable regular file run; else the why naming its first entry that is not."""
    tree = sorted(_tree(top), key=lambda entry: os.fsencode(entry[0]))
    for sub, st in tree:
        name = _q(rel + "/" + sub)
        if stat.S_ISLNK(st.st_mode):
            return "%s is a link" % name
        if not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
            return "%s is not a plain file or folder" % name
        if stat.S_ISREG(st.st_mode) and not os.access(os.path.join(top, sub), os.R_OK):
            return "%s cannot be read" % name
    run = dict(tree).get("run")
    if not (run and stat.S_ISREG(run.st_mode) and run.st_mode & stat.S_IXUSR):
        return "%s has no executable file run" % _q(rel)
    return None


def _side_counts(data):
    """True when side.set data has the form mate side seal writes: exactly set, an absolute path, and jobs, a list of
    one or more [name, task, check], names of the job pattern sorted as bytes and each once, task and check 64 hex
    digits in lower case."""
    if not _keys(data, SIDE_FORM):
        return False
    path, jobs = data["set"], data["jobs"]
    if type(path) is not str or not path.startswith("/") or os.path.normpath(path) != path or type(jobs) is not list:
        return False
    if not jobs or not all(type(job) is list and len(job) == 3 and type(job[0]) is str and JOB_RE.fullmatch(job[0])
                           and all(type(sha) is str and HASH_RE.fullmatch(sha) for sha in job[1:]) for job in jobs):
        return False
    # names of the job pattern sort as text as they do as bytes
    return all(a[0] < b[0] for a, b in zip(jobs, jobs[1:]))


def _side_set(events, path):
    """The place in events of the side.set that counts for the set at path, or None: the first line of kind side.set
    that names this set, by place in the record, counts when its data has the form the command writes; after it no
    side.set of the same set counts."""
    for place, ev in enumerate(events):
        if ev["kind"] == "side.set" and ev["data"].get("set") == path:
            return place if _side_counts(ev["data"]) else None
    return None


def _side_path(given):
    """The absolute path of DIR with every link in it resolved; refused when its links run deeper than the resolving
    can follow."""
    try:
        return os.path.realpath(given)
    except RecursionError:
        raise Refused("the links in %s run too deep to resolve" % _q(given),
                      "give DIR by a path of fewer links") from None


def cmd_side(home, args):
    """mate side seal DIR and mate side DIR --old FILE, by the program's own table: a first word that is a second
    word of side in the table runs that command, and any other is the DIR of mate side."""
    for words, run, _ in TABLE:
        if words[0] == "side" and len(words) > 1 and args[:1] == [words[1]]:
            return run(home, args[1:])
    return next(run for words, run, _ in TABLE if words == ("side",))(home, args)


def _side_seal(home, args):
    """Appends side.set: the set's absolute path, with no link in it, and its jobs. Asks the walls as P4 says."""
    words = _opts(args)[1]
    if len(words) != 1:
        raise Refused("mate side seal takes one folder, got %d words" % len(words), "run mate side seal DIR")
    jobs, why = _side_read(words[0])
    if why is not None:
        raise Refused("%s is no set: %s" % (_q(words[0]), why), SIDE_SET_ROAD)
    if not jobs:
        raise Refused("the set %s holds no job" % _q(words[0]), "put a job folder with task.md and check/ in it")
    path = _side_path(words[0])
    by, data = os.environ.get("MATE_BY") or "mate", {"set": path, "jobs": jobs}
    _ready("side.set", None, by, data)  # a bad MATE_BY, or a set too long for the record, before anything else
    lock = _hold(home)
    try:
        if any(ev["kind"] == "side.set" and ev["data"].get("set") == path for ev in _events(home)):
            raise Refused("a side.set of the set %s stands in the record already" % _q(path), "make a new set folder")
        _guard(home, ["side", "seal"] + args, by, "side.set", None, data)
        n = append(home, "side.set", None, by, data)
    finally:
        os.close(lock)
    _say("sealed %d jobs of " % len(jobs), _Name(path), ", n=%d" % n)


class _SideObject(dict):
    """A JSON object of the old side's file that knows the first key it holds twice."""

    def __init__(self, pairs):
        super().__init__(pairs)
        seen = set()
        self.twice = next((key for key, _ in pairs if key in seen or seen.add(key)), None)


class _SideRaw(str):
    """A number of the old side's file that is no whole number, kept as it is written."""


def _side_refuse(name, i, key, why, road=SIDE_FILE_ROAD):
    raise Refused("line %d of %s, %s: %s" % (i, _q(name), key, why), road)


def _side_line(name, i, line):
    """One line of the old side's file as its object; refused when it is not one compact JSON object."""
    try:
        text = line.decode("utf-8")
        obj = json.loads(text, object_pairs_hook=_SideObject, parse_float=_SideRaw, parse_constant=_no_constant)
    except (ValueError, RecursionError):
        raise Refused("line %d of %s is not JSON" % (i, _q(name)), SIDE_FILE_ROAD) from None
    if type(obj) is not _SideObject:
        raise Refused("line %d of %s is not a JSON object" % (i, _q(name)), SIDE_FILE_ROAD)
    if any(c in SIDE_WHITE for c in SIDE_STRING.sub("", text)):
        raise Refused("line %d of %s is not compact: white space stands between its parts" % (i, _q(name)),
                      SIDE_FILE_ROAD)
    return obj


def _side_keys(obj, keys):
    """None when obj holds exactly keys, each once, in this order; else (the key, what is wrong with it)."""
    if obj.twice is not None:
        return obj.twice, "given twice"
    for key in obj:
        if key not in keys:
            return key, "no key of this line"
    for key in keys:
        if key not in obj:
            return key, "missing"
    for key, want in zip(obj, keys):
        if key != want:
            return key, "out of order, where %s belongs" % want
    return None


def _side_value(v):
    """The text of v as it stands, when it is a whole number of 0 or more or a number of 0 or more with at most three
    decimals and no exponent as it is written; else None."""
    if type(v) is int:
        return str(v) if v >= 0 else None
    m = SIDE_DECIMALS.fullmatch(v) if type(v) is _SideRaw else None
    return None if m is None or len(m.group(1) or "") > 3 else str(v)


def _side_exact(text):
    """The value of a number written with a decimal point, of any size: a whole number when its decimals are all 0,
    so it sums as the whole number of that size does; else a float, or an exact decimal where no float holds it."""
    whole, _, decimals = text.partition(".")
    if not decimals.strip("0"):
        return int(whole)
    value = float(text)
    if math.isfinite(value):
        return value
    import decimal
    return decimal.Decimal(text)


def _side_sound(path, sha, seen):
    """Why the file a number names does not back it, or None: from is the absolute path of a regular file whose
    SHA-256 as it stands now is sha. seen keeps what each file was found to be, so it is read once."""
    if not path.startswith("/"):
        return "from %s is not absolute" % _q(path)
    if path not in seen:
        try:
            regular = stat.S_ISREG(os.lstat(path).st_mode)
        except (OSError, ValueError):
            regular = False
        seen[path] = _file_sha(path) if regular else False
    if seen[path] is False:
        return "from %s is no regular file" % _q(path)
    if seen[path] is None:
        return "from %s cannot be read" % _q(path)
    return None if seen[path] == sha else "sha differs from the SHA-256 of %s as it stands" % _q(path)


def _side_backed(name, i, key, value, ok, notes, seen):
    """The text of a value backed by a file, its keys v, from and sha in this order, as ok reads its v; None when its
    file does not back it, which one line of notes says. Refused when it is not of this form."""
    if type(value) is not _SideObject:
        _side_refuse(name, i, key, "not an object of v, from and sha")
    where = _side_keys(value, SIDE_NUMBER)
    if where is not None:
        _side_refuse(name, i, key, "its key %s: %s" % where)
    text = ok(value["v"])
    if text is None:
        _side_refuse(name, i, key, SIDE_FORM_WHY["verdict" if key == "verdict" else "v"])
    if type(value["from"]) is not str or type(value["sha"]) is not str:
        _side_refuse(name, i, key, "its from and its sha are not both texts")
    why = _side_sound(value["from"], value["sha"], seen)
    if why is not None:
        notes.append("not known: line %d, %s: %s" % (i, key, why))
        return None
    return text


def _side_number(name, i, key, value, notes, seen):
    """A number of the old side as (its text as it stands, its value), or (not known, None): {"v":null} alone, or one
    whose file does not back it. Refused when it is of neither form."""
    if type(value) is _SideObject and value.twice is None and list(value) == ["v"] and value["v"] is None:
        return SIDE_NOT, None
    text = _side_backed(name, i, key, value, _side_value, notes, seen)
    if text is None:
        return SIDE_NOT, None
    return text, value["v"] if type(value["v"]) is int else _side_exact(value["v"])


def _side_old(name, raw, tasks):
    """The old side's file read: ({aim: (text, value)}, [(line, job, run, its cells)] in order of line, the lines of
    standard error for what prints not known). Refused at the first line that is not as P10 gives it, by its number
    and its key."""
    lines = raw.split(b"\n")
    if lines[-1] == b"":
        lines.pop()
    aims, runs, notes, seen, taken = {}, [], [], {}, {}
    for i, line in enumerate(lines, 1):
        obj = _side_line(name, i, line)
        if "aim" in obj:
            where = _side_keys(obj, ("aim", "v"))
            if where is not None:
                _side_refuse(name, i, *where)
            aim = obj["aim"]
            if type(aim) is not str or aim not in SIDE_AIMS:
                _side_refuse(name, i, "aim", "%s is not one of lines, words and tokens" % _q(aim))
            if aim in aims:
                _side_refuse(name, i, "aim", "%s stands twice in the file" % aim)
            aims[aim] = _side_number(name, i, "v", obj["v"], notes, seen)
            continue
        where = _side_keys(obj, SIDE_RUN)
        if where is not None:
            _side_refuse(name, i, *where)
        job, run = obj["job"], obj["run"]
        if type(job) is not str or job not in tasks:
            _side_refuse(name, i, "job", "%s is no job of the set" % _q(job))
        if type(run) is not int or run < 1:
            _side_refuse(name, i, "run", "%s is not a whole number from 1" % _q(run))
        if (job, run) in taken:
            _side_refuse(name, i, "run", "run %d of %s stands twice, first on line %d" % (run, job, taken[job, run]))
        taken[job, run] = i
        for key, want in zip(("task", "check"), tasks[job]):
            if obj[key] != want:
                _side_refuse(name, i, key, "not the %s the set sealed for %s" % (key, job),
                             "run the set's own task and check on both sides")
        verdict = _side_backed(name, i, "verdict", obj["verdict"],
                               lambda v: v if type(v) is str and v in SIDE_VERDICTS else None, notes, seen)
        cells = {"verdict": SIDE_NOT if verdict is None else verdict}
        for key in ("seconds", "tries", "tokens"):
            cells[key] = _side_number(name, i, key, obj[key], notes, seen)
        for key in ("model", "harness"):
            if not (obj[key] is None or type(obj[key]) is str and 1 <= len(obj[key]) <= 200
                    and not any(c == "\t" or c in BREAKS for c in obj[key])):
                _side_refuse(name, i, key, "not a text of 1 to 200 characters with no tab and no line break, or null")
            cells[key] = SIDE_NOT if obj[key] is None else obj[key]
        cells["named"] = obj["model"]
        runs.append((i, job, run, cells))
    return aims, runs, notes


def _side_file(name):
    """The bytes of the old side's file, which is read and never written; refused when it is missing or cannot be
    read."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK)
    except (OSError, ValueError) as error:
        raise Refused("--old %s is missing or cannot be read: %s" % (_q(name), error),
                      "give --old the file of the old side") from None
    try:
        with open(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise Refused("--old %s is not a regular file" % _q(name), "give --old the file of the old side")
            return f.read()
    except OSError as error:
        raise Refused("--old %s cannot be read: %s" % (_q(name), error),
                      "give --old the file of the old side") from None


def _side_exactly(v):
    """A number of the record as an exact fraction, or None for anything else: a text, true, null or an infinity. A
    whole number of any length is a number (P10); a float stands for the decimal it is written as."""
    import fractions
    if type(v) is int:
        return fractions.Fraction(v)
    return fractions.Fraction(repr(v)) if type(v) is float and math.isfinite(v) else None


def _side_tenths(value):
    """An exact value to one decimal, a half to the even tenth as %.1f rounds, with no float between."""
    tenths = round(value * 10)
    return "%s%d.%d" % ("-" if tenths < 0 else "", abs(tenths) // 10, abs(tenths) % 10)


def _side_whole(v):
    return type(v) is int and v >= 0


def _side_same(values):
    """The model of a new run: the one text all of values are; mixed when two of them differ; not known when there is
    none, or it is no text."""
    if not values:
        return SIDE_NOT
    if any(_q(v) != _q(values[0]) for v in values[1:]):
        return "mixed"
    return values[0] if type(values[0]) is str else SIDE_NOT


def _side_sha(values):
    """One part of harness, by the first event: the first 12 hex digits of its checksum when it holds one, 64 hex
    digits in lower case, else not known; mixed when two events that both hold one differ. An event that holds none
    never makes mixed."""
    held = {v for v in values if type(v) is str and HASH_RE.fullmatch(v)}
    if len(held) > 1:
        return "mixed"
    return values[0][:12] if values and type(values[0]) is str and values[0] in held else SIDE_NOT


def _side_tokens(found, ends):
    """The sum of tokens_in and tokens_out of the one arm.end of each job.exit, by its k; not known when one is
    missing or holds a count that is no whole number, or when two of the job's arm.end events hold one k, whatever
    k that is, one that no job.exit names too."""
    held = [_q(e["k"]) for e in ends if "k" in e]
    if len(set(held)) != len(held):
        return SIDE_NOT, None
    total = 0
    for each in found:
        if len(each) != 1:
            return SIDE_NOT, None
        for key in ("tokens_in", "tokens_out"):
            if not _side_whole(each[0].get(key)):
                return SIDE_NOT, None
            total += each[0][key]
    return str(total), total


def _side_cells(home, jid, done, story, ends):
    """The cells of one new run, from the record and P2's out/ files alone. ends: the data of the job's arm.end
    events. A lost try's seconds hold the time to its close, so they are not summed."""
    state = _job_state(home, jid, done, story, held=False)
    exits = [ev["data"] for ev in story if ev["kind"] == "job.exit"]
    tried = any(ev["kind"] == "job.try" for ev in story)
    timed = [_side_exactly(d.get("seconds")) for d in exits if d.get("why") != "lost"]
    seconds = None if not timed or None in timed else _side_tenths(sum(timed))  # exact, to one decimal (P10)
    tries = sum(1 for d in exits if d.get("why") != "not now")
    found = [[e for e in ends if _side_whole(d.get("k")) and type(e.get("k")) is int and e["k"] == d["k"]]
             for d in exits]
    models = [e.get("model") for each in found for e in each]
    harness = (_side_sha([ev["data"].get("mate_sha") for ev in story if ev["kind"] == "job.try"]),
               _side_sha([e.get("arm_sha") for e in ends]))
    tokens = ("0", 0) if not tried and not exits else (SIDE_NOT, None) if not exits else _side_tokens(found, ends)
    return {"verdict": "pass" if state == "pass" else "not finished (%s)" % state,
            "seconds": (SIDE_NOT, None) if seconds is None else (seconds, _side_exact(seconds)),
            "tries": (str(tries), tries), "model": _side_same(models),
            "tokens": tokens,  # a job with no job.try and no job.exit has used no tokens (P10)
            "harness": "%s/%s" % harness, "named": {m for m in models if type(m) is str}}


def _side_new(home, events, after, tasks):
    """The new runs of each set job, in order of creation: the jobs whose job.new counts, stands after the set's
    side.set, whose place in events is after, and holds the set job's task_sha and seal. A line stands after another
    by its place in the record, whatever its n."""
    jobs, verdicts, runs = _jobs(home, events)
    made = {ev["job"]: place for place, ev in enumerate(events)
            if ev["kind"] == "job.new" and jobs.get(ev["job"]) is ev["data"]}
    ends = {}
    for place, ev in enumerate(events):
        if ev["kind"] == "arm.end" and ev["job"] in made and place > made[ev["job"]]:
            ends.setdefault(ev["job"], []).append(ev["data"])
    found = {name: [] for name in tasks}
    for jid, new in jobs.items():
        for name, sealed in tasks.items():
            if made[jid] > after and (new.get("task_sha"), new.get("seal")) == sealed:
                found[name].append(_side_cells(home, jid, verdicts.get(jid, []), runs.get(jid, []), ends.get(jid, [])))
    return found


def _side_models(name, old, new):
    """Refused when an old and a new run of one job both name a model, and not the same one."""
    for i, job, run, cells in old:
        for number, mine in enumerate(new[job], 1):
            other = sorted(text for text in mine["named"] if text != cells["named"])
            if cells["named"] is not None and other:
                _side_refuse(name, i, "model", "run %d of %s names %s, its new run %d %s" % (
                    run, job, _q(cells["named"]), number, ", ".join(_q(text) for text in other)),
                             "run both sides on the same model")


def _side_aims(events):
    """The new side's aims: the lines of the mate.py that prints, with the first 12 hex digits of its SHA-256, the
    page_words of the latest loop.start, the tokens of the latest loop.end that holds a whole number."""
    with open(MATE_PY, "rb") as f:
        own = f.read()
    lines = own.count(b"\n") + (1 if own and not own.endswith(b"\n") else 0)
    starts = [ev["data"].get("page_words") for ev in events if ev["kind"] == "loop.start"]
    tokens = [ev["data"]["tokens"] for ev in events
              if ev["kind"] == "loop.end" and _side_whole(ev["data"].get("tokens"))]
    return ("%d (%s)" % (lines, _sha(own)[:12]), str(starts[-1]) if starts and _side_whole(starts[-1]) else SIDE_NOT,
            str(tokens[-1]) if tokens else SIDE_NOT)


def _side_row(name, run, side, cells):
    """The line of one run, or with no cells the line of a side that has no run of the job."""
    if cells is None:
        return "\t".join((name, "-", side, "not run") + ("-",) * 5)
    return "\t".join((name, str(run), side, cells["verdict"], cells["seconds"][0], cells["tries"][0],
                      cells["tokens"][0], cells["model"], cells["harness"]))


def _side_mean(known):
    """The mean of the known numbers of a column with one decimal, and how many it is the mean of."""
    if not known:
        return "%s (0)" % SIDE_NOT
    import fractions
    exact = [fractions.Fraction(text) for text in known]  # each from its text: the mean is exact (P10)
    return "%s (%d)" % (_side_tenths(sum(exact) / len(exact)), len(exact))


def _side_sum(side, rows):
    """The line of a side's sums: its runs that passed of all its runs, and the mean of each column."""
    passed = sum(1 for cells in rows if cells["verdict"] == "pass")
    means = [_side_mean([cells[key][0] for cells in rows if cells[key][1] is not None])
             for key in ("seconds", "tries", "tokens")]
    return "\t".join(["all", "-", side, "%d/%d pass" % (passed, len(rows))] + means + ["-", "-"])


def _side_table(home, args):
    """Prints the sealed set side by side: the old side from --old, the new side computed from the record. It
    writes nothing and asks no wall."""
    opts, words = _opts(args, ("--old",))
    if len(words) != 1:
        raise Refused("mate side takes one folder, got %d words" % len(words), "run mate side DIR --old FILE")
    if "--old" not in opts:
        raise Refused("no --old given", "run mate side DIR --old FILE")
    path, events = _side_path(words[0]), _events(home)
    place = _side_set(events, path)
    if place is None:
        raise Refused("no side.set of %s stands in the record" % _q(path), "mate side seal DIR")
    sealed = events[place]
    jobs, why = _side_read(path)
    if jobs != sealed["data"]["jobs"]:
        raise Refused("the set %s is no longer as side.set n=%d sealed it: %s" % (
            _q(path), sealed["n"], why or "its jobs, tasks or checks changed"), "make a new set folder and seal it")
    tasks = {name: (task, check) for name, task, check in jobs}
    aims, old, notes = _side_old(opts["--old"], _side_file(opts["--old"]), tasks)
    new = _side_new(home, events, place, tasks)
    _side_models(opts["--old"], old, new)
    lines = ["side by side: %s, sealed n=%d, %d jobs" % (path, sealed["n"], len(jobs)), "aim\told\tnew"]
    lines += ["\t".join((aim, aims.get(aim, (SIDE_NOT,))[0], mine))
              for aim, mine in zip(SIDE_AIMS, _side_aims(events))]
    lines.append("\t".join(("job", "run", "side") + SIDE_RUN[4:]))
    sides = {"old": [], "new": []}
    for name, _, _ in jobs:
        for side, runs in (("old", sorted((run, cells) for _, job, run, cells in old if job == name)),
                           ("new", list(enumerate(new[name], 1)))):
            lines += [_side_row(name, run, side, cells) for run, cells in runs] or [_side_row(name, 0, side, None)]
            sides[side] += [cells for _, cells in runs]
    lines += [_side_sum("old", sides["old"]), _side_sum("new", sides["new"])]
    sys.stderr.buffer.write("".join(note + "\n" for note in notes).encode("utf-8", "backslashreplace"))
    sys.stderr.buffer.flush()
    for line in lines:  # texts of the record and the file, no name: a lone surrogate prints as its escape (P1)
        sys.stdout.buffer.write(line.encode("utf-8", "backslashreplace") + b"\n")


# Piece 9: mate page prints the page of the first mate from the program's own table and the home's walls.
LOOP_JOB = "mate"  # the first mate's job, whoever made it
PAGE_HEAD = (
    "You are the first mate. This session is one try of the job mate.",
    "Your start is in files: $MATE_PAGE, $MATE_BRIEF, $MATE_ITEM, $MATE_HINT, and $MATE_HANDOVER when it is set.",
    "Your memory is the record. Read it with mate brief, mate next and mate show. Act with the mate commands below;"
    " the walls stop what this page cannot.",
    "Work the items mate next prints. Before you exit, write what the next session needs with mate handover FILE.",
    "An outcome goes into the proof of the ask it answers, with mate ask proof. mate put --text TEXT is only for what"
    " the owner alone decides.",
    "A check that passes says nothing waits, not that the work is right. A wall that refuses names its road: take it.")
PAGE_MARK = b"# page: "
PAGE_SCAN = 20  # a wall says its line among the first 20 lines of its file
PAGE_MOST = 200
PAGE_SILENT = "says nothing of itself; it refuses with its own road"


def _page_line(path):
    """The line a wall says of itself for mate page, or None: the first of its file's first 20 lines that starts with
    the 8 bytes '# page: ', the rest of that line without its newline, when that rest is UTF-8 of 1 to 200 characters
    and breaks no line. A file that is not a regular file mate can read says none. The wall is never run."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        with open(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return None
            for _ in range(PAGE_SCAN):
                raw = f.readline()
                if not raw:
                    return None
                if raw.startswith(PAGE_MARK):
                    rest = raw[len(PAGE_MARK):]
                    rest = rest[:-1] if rest.endswith(b"\n") else rest
                    try:
                        text = rest.decode("utf-8")
                    except UnicodeDecodeError:
                        return None
                    return text if 1 <= len(text) <= PAGE_MOST and not any(c in BREAKS for c in text) else None
    except OSError:
        return None
    return None


ROOM_IMAGE = "vllm/vllm-openai:qwen4"
def _short_sha(path):
    raw = open(path, "rb").read() if os.path.isfile(path) else None
    return _sha(raw)[:12] if raw is not None else "not there"
def cmd_room_check(home, args):
    if len(words := _opts(args)[1]) != 1:
        raise Refused("mate room check takes one engine path", "run mate room check ENGINE")
    engine = words[0]
    ok = os.path.isabs(engine) and os.path.exists(engine) and not os.path.isdir(engine)
    raw = open(engine, "rb").read() if ok else None
    eline = "engine %s %s" % (engine, _sha(raw)[:12]) if ok else "engine %s %s" % (
        engine, "relative" if not os.path.isabs(engine) else "missing" if not os.path.exists(engine) else "folder")
    def run(*cmd):
        try:
            p = subprocess.run(list(cmd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            return p.returncode, p.stdout
        except OSError as error: return None, str(error).encode()
    icode, _ = run("docker", "image", "inspect", ROOM_IMAGE); dcode, dout = run("docker", "version")
    why = (dout.decode("utf-8", "replace").strip().splitlines() or ["cannot tell"])[-1][:200]
    word = _probe(home, "check", engine) if ok and os.access(engine, os.X_OK) else None
    probe = "signal: not tried" if not (ok and os.access(engine, os.X_OK)) else ("holds" if word is None else word)
    socket = "named in the engine" if raw is not None and b"/var/run/docker.sock" in raw else "none named"
    good = (ok and os.access(engine, os.X_OK) and icode == 0 and dcode == 0 and probe == "holds"
            and socket == "none named")
    for line in (eline, "image %s %s" % (ROOM_IMAGE, "present" if icode == 0 else "missing"),
                 "docker %s" % ("ok" if dcode == 0 else why), "probe %s" % probe, "socket %s" % socket,
                 "rooms %s" % ("ready" if good else "open")): _say(line)
    return 0 if good else 1
def cmd_room(home, args):
    return cmd_room_check(home, args[1:]) if args and args[0] == "check" else (_ for _ in ()).throw(
        Refused("mate room takes check ENGINE", "run mate room check ENGINE"))
def cmd_workshop(home, args):
    _no_words("workshop", _opts(args)[1])
    bdir = os.path.dirname(MATE_PY)
    walls = [n for n in os.listdir(os.path.join(bdir, "walls-available")) if WALL_RE.fullmatch(n)] if os.path.isdir(
        os.path.join(bdir, "walls-available")) else []
    pages = [n for n in os.listdir(os.path.join(bdir, "pages")) if n.endswith(".md")] if os.path.isdir(
        os.path.join(bdir, "pages")) else []
    _say("build %s mate.py %s arm.py %s walls %d pages %d" % (bdir, _short_sha(os.path.join(bdir, "mate.py")),
                                                               _short_sha(os.path.join(bdir, "arm.py")), len(walls),
                                                               len(pages)))
    eng = os.path.join(bdir, "room-docker")
    model = os.path.join(bdir, "models", "qwen4-base.json")
    _say(("engine %s %s image %s" % (eng, _short_sha(eng), ROOM_IMAGE)) if os.path.isfile(eng)
         else "engine not there image %s" % ROOM_IMAGE)
    _say("model localhost local models/qwen4-base.json" if os.path.isfile(model) else "model not there")
    events = _events(home)
    jobs, verdicts, runs = _jobs(home, events)
    states = [_job_state(home, jid, verdicts.get(jid, []), runs.get(jid, []), held=True) for jid in jobs]
    _say("home %s record %d jobs %d running, %d parked, %d done" % (
        home, len(events), states.count("running"), states.count("parked"), states.count("pass")))
    p = os.path.join(home, WALLS, "runners.max")
    r = open(p, "rb").read() if os.path.isfile(p) else None
    wall = int(r.decode().strip()) if r and r.decode().strip().isdigit() else None
    s = os.environ.get("MATE_SERVER_ANSWERS", ""); server = int(s) if s.isdigit() else None
    cap = min(wall, server) if wall is not None and server is not None else None
    _say("sprint %s at once (min of wall %s and server %s)" % (
        cap if cap is not None else "not counted", wall if wall is not None else "not there",
        server if server is not None else "not there"))
    spath = os.path.join(home, "sprints.md")
    last = ([line.strip() for line in open(spath, errors="replace") if line.strip()] or ["not there"])[-1] if (
        os.path.isfile(spath)) else "not there"
    _say("last sprint %s" % last)
    start = next((os.path.join(home, JOBS, jid, "start") for jid in jobs
                  if os.path.isdir(os.path.join(home, JOBS, jid, "start"))), None)
    _say("tools not there" if start is None else "tools %d in %s (catalogue TOOLS.md)" % (
        len(os.listdir(os.path.join(start, "tools"))) if os.path.isdir(os.path.join(start, "tools")) else 0, start))
    p = os.path.join(bdir, "pages", "small.md")
    small = open(p, "rb").read() if os.path.isfile(p) else None
    sw = json.load(open(os.path.join(bdir, "switches.json"), encoding="utf-8")) if os.path.isfile(
        os.path.join(bdir, "switches.json")) else []
    pon = any(isinstance(x, dict) and x.get("name") == "page" and x.get("default") == "on" for x in sw)
    _say("page 884 bytes, 173 words; small page %d bytes, %s" % (len(small) if small is not None else 0,
                                                                 "on" if pon else "off"))
    cached, sent = 0, 0
    files = [os.path.join(home, JOBS, jid, "arm", n) for jid in list(jobs)[-1:] for n in (
        sorted(os.listdir(os.path.join(home, JOBS, jid, "arm"))) if os.path.isdir(os.path.join(home, JOBS, jid, "arm"))
        else [])]
    for path in files:
        text = (open(path, "rb").read() if os.path.isfile(path) else b"").decode("utf-8", "replace")
        cached += sum(map(int, re.findall(r'"prompt_cache_hit_tokens"\s*:\s*(\d+)', text)))
        sent += sum(map(int, re.findall(r'"prompt_tokens"\s*:\s*(\d+)', text)))
    _say("cached %d of %d (%.1f%%)" % (cached, sent, 100.0 * cached / sent) if sent else "cached not counted")
    _say("rooms %s" % ("check: mate room check" if sys.platform.startswith("linux") and os.path.isfile(eng)
                       else "open"))
    _say("check: mate room check")
def cmd_page(home, args):
    """Prints the page of the first mate. Reads the program and the home's walls/ alone: not the record, no
    MATE_BY. Asks no wall and writes nothing, so its bytes stay the same while mate.py and walls/ do."""
    _no_words("page", _opts(args)[1])
    walls = os.path.join(home, WALLS)
    lines = list(PAGE_HEAD) + ["walls:"]
    lines += ["%s: %s" % (name, _page_line(os.path.join(walls, name)) or PAGE_SILENT)
              for name in _wall_names(home)] or ["none"]
    lines.append("commands:")
    lines += ["mate %s: %s" % (" ".join(words), text) for words, _, text in TABLE]
    lines += ["workshop command: sprint --id BASE --starts N ... starts N one-try jobs and takes the first pass."]
    for line in lines:
        _say(line)


# The program's own table: every command mate takes, by its words, in order, with what runs it and its line on the
# page. The dispatcher reads it, and so do mate job, mate ask and mate wall, so every command it takes has one line
# and every line names a command it takes.
TABLE = (
    (("init",), cmd_init, "make the home and its empty record"),
    (("log",), cmd_log, "KIND [--job ID] [--by NAME] [--data JSON]: append one event of a kind no command writes"),
    (("show",), cmd_show, "[--job ID] [--kind KIND] [--since N] [--last N] [--json]: print events of the record"),
    (("verify",), cmd_verify, "[--expect N:SHA]: check the chain of the record"),
    (("job", "new"), _job_new, "ID --title TEXT --task FILE --check FILE and the options of P2: make a job"),
    (("job", "list"), _job_list, "print every job and its state"),
    (("job", "show"), _job_show, "ID: print one job and its state"),
    (("job", "give"), _job_give, "ID [--tries N] [--deadline-seconds S] [--worker COMMAND] [--text TEXT]"
                                 " [--msg N --quote TEXT]: give a job what it needs to be tried again"),
    (("job", "stop"), _job_stop, "ID: stop a job's runner and its worker"),
    (("check",), cmd_check, "ID: run a job's check and write its verdict"),
    (("hear",), cmd_hear, "FILE: keep one message of the owner whole; - reads standard input"),
    (("heard",), cmd_heard, "N [--uncovered | --taken]: print his message N, the stretches of it no ask covers,"
                            " or the events that took its words"),
    (("ask", "add"), _ask_add, "--msg N --quote TEXT [--note TEXT] [--told]: make an ask of his exact words"),
    (("ask", "link"), _ask_link, "ASK --job ID: link an ask to the job that works on it"),
    (("ask", "proof"), _ask_proof, "ASK PATH [--note TEXT]: put an outcome into the proof of an ask"),
    (("ask", "drop"), _ask_drop, "ASK --msg N --quote TEXT: drop an ask on his words"),
    (("ask", "show"), _ask_show, "ASK: print one ask"),
    (("asks",), cmd_asks, "[--msg N] [--state STATE] [--check]: print the asks and their states"),
    (("wall", "list"), _wall_list, "print the walls of the home, each proven"),
    (("wall", "add"), _wall_add, "NAME: add a wall that ships in walls-available"),
    (("wall", "drop"), _wall_drop, "NAME: take a wall out of the home"),
    (("wall", "ask"), _wall_ask, "shell LINE: ask the walls about one shell line, which it does not run"),
    (("allow",), cmd_allow, "--act ACT --msg N --quote TEXT: let one act a wall refuses through once, on his words"),
    (("start",), cmd_start, "--session NAME: start a stretch of a session"),
    (("handover",), cmd_handover, "FILE: end the stretch with what the next session needs"),
    (("run",), cmd_run, "ID: run a job's runner until the job rests"),
    (("spawn",), cmd_spawn, "ID: start a job's runner in the background"),
    (("keep",), cmd_keep, "[--every S]: start again every runner that should be alive and is not"),
    (("sweep",), cmd_sweep, "end the rooms and door folders that killed runners left"),
    (("next",), cmd_next, "[--wait S]: print the first item that waits, or nothing waits"),
    (("seen",), cmd_seen, "ID [--note TEXT]: mark an item seen"),
    (("board",), cmd_board, "print his board: his questions, the marks and the first mate's items"),
    (("brief",), cmd_brief, "print the short state of the home"),
    (("items",), cmd_items, "print every open item, with no fold"),
    (("put",), cmd_put, "--text TEXT [--job ID]: put a question to the owner"),
    (("answer",), cmd_answer, "ID --msg N --quote TEXT: his word on an item, in his exact words"),
    (("side", "seal"), _side_seal, "DIR: seal a set of jobs, each a folder of task.md and check/, for mate side"),
    (("side",), _side_table, "DIR --old FILE: print the runs of a sealed set on the old first mate and on the new "
                             "core, side by side"),
    (("room", "check"), cmd_room_check, "ENGINE: check the room engine and probe"),
    (("workshop",), cmd_workshop, "print the workshop screen"),
    (("page",), cmd_page, "print this page"),
)
GROUPS = {"job": cmd_job, "ask": cmd_ask, "wall": cmd_wall, "side": cmd_side, "room": cmd_room}


def _subs(group):
    """The second words of a command that takes one, in the order of the table, with what runs each."""
    return {words[1]: run for words, run, _ in TABLE if words[0] == group}


def _top():
    """The first words of the table, in its order, each with what runs it: for a command that takes a second word,
    the command that reads that word."""
    top = {}
    for words, run, _ in TABLE:
        top.setdefault(words[0], GROUPS[words[0]] if len(words) > 1 else run)
    return top


COMMANDS = _top()


def _home_real(home):
    """Refuse, as every command but init is refused, a home with no record or with a part that is not as P1 asks."""
    if not (os.path.isdir(home) and os.path.lexists(os.path.join(home, RECORD))):
        raise Refused("there is no record at %s" % _q(home), "run mate init first")
    _check_parts(home)


def _behind_door(path, argv):
    """P11: mate.py behind a door, before it looks for a home: its words as one request on the socket at path, then
    the answer's out on standard output, its err on standard error, and its exit. No answer: exit 9."""
    request = NOT_UTF8.sub(lambda m: "\\u%04x" % ord(m.group()),
                           json.dumps(argv, ensure_ascii=False, separators=COMPACT))
    got = b""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as door:
            door.connect(path)
            door.sendall(request.encode("utf-8") + b"\n")
            while not got.endswith(b"\n"):
                chunk = door.recv(CHUNK)
                if not chunk:
                    break
                got += chunk
        said = json.loads(got.decode("utf-8"), parse_constant=_no_constant)
        code, out, err = said["exit"], said["out"], said["err"]
        ok = type(code) is int and 0 <= code <= 255 and isinstance(out, str) and isinstance(err, str)
    except (OSError, ValueError, RecursionError, TypeError, KeyError):
        ok = False
    if not ok:
        sys.stderr.write("failed: the door does not answer\n")
        return 9
    sys.stdout.buffer.write(out.encode("utf-8"))
    sys.stdout.flush()
    sys.stderr.buffer.write(err.encode("utf-8"))
    sys.stderr.flush()
    return code


def main(argv):
    if os.environ.get("MATE_DOOR"):  # P11: behind a door no home is looked for
        args = argv + ([sys.stdin.readline().rstrip("\n")] if argv[:1] == ["log"] else [])
        return _behind_door(os.environ["MATE_DOOR"], args)
    try:
        opts, words = _opts(argv, ("--home",), stop=True)  # --home counts only before the command
        if not words or words[0] not in COMMANDS:
            why = "unknown command %s" % _q(words[0]) if words else "no command given"
            raise Refused(why, "use one of: " + ", ".join(COMMANDS))
        if opts.get("--home") == "":
            raise Refused("--home is empty", "give it as --home DIR")
        home = os.path.abspath(opts.get("--home") or os.environ.get("MATE_HOME")
                               or (".mate" if os.path.isdir(".mate") else os.path.expanduser("~/.mate")))
        if words[0] != "init":
            _home_real(home)
            if words[0] not in ("sweep", "keep", "run", "spawn"):  # P17 A.29: they keep their own one pass
                try:  # what a killed runner left goes first; job stop keeps its own pass of its job
                    for line in _swept(home, _opts(words[2:])[1][:1] if words[:2] == ["job", "stop"] else ()):
                        sys.stderr.write(line + "\n")
                except (OSError, Refused):  # a sweep that fails stops no command
                    pass
        return COMMANDS[words[0]](home, words[1:]) or 0
    except Refused as refusal:
        sys.stderr.write("refused: %s. Do: %s\n" % refusal.args)
        return 2
    except OSError as error:  # the machine failed: a full disk, a file that cannot be written
        sys.stderr.write("failed: %s\n" % error)
        return 9


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
