#!/usr/bin/env python3
"""loop.py, piece 9: the first mate as the job mate of P5's runner.

new makes the job, session is one try of it as a worker of P5, wake is the line the owner's timer runs.
It writes no event but loop.start and loop.end, answers no item, ends none and decides no state."""
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import time

NEEDED = ("MATE_HOME", "MATE_PY", "MATE_JOB", "MATE_JOB_DIR", "MATE_WORK", "MATE_TRY", "MATE_HINT")
WHOLE = re.compile(r"[1-9][0-9]*")  # digits only, no zero in front
TOKENS = re.compile(rb"(0|[1-9][0-9]{0,14})\n?")  # one line of 1 to 15 digits, no zero in front but 0 alone
TOKENS_MOST = 16  # bytes of the longest such line, its newline included
ITEM = re.compile(r"i([1-9][0-9]{0,14}) (\S+)")  # an item id as mate next prints it, bounded so int never refuses
# White space as P3 defines it: the 25 characters with Unicode's White_Space, nothing more.
WHITE = re.compile("[\t\n\x0b\x0c\r \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+")
FIRST_MOST = 500  # the longest text mate put takes
STALL = "stall: the last three checks failed in the same way"
PAGE_HEAD = [
    "You are the first mate. This session is one try of the job mate.",
    "Your start is in files: $MATE_PAGE, $MATE_BRIEF, $MATE_ITEM, $MATE_HINT, and $MATE_HANDOVER when it is set.",
    "Your memory is the record. Read it with mate brief, mate next and mate show. Act with the mate commands below;"
    " the walls stop what this page cannot.",
    "Work the items mate next prints. Before you exit, write what the next session needs with mate handover FILE.",
    "An outcome goes into the proof of the ask it answers, with mate ask proof. mate put --text TEXT is only for what"
    " the owner alone decides.",
    "A check that passes says nothing waits, not that the work is right. A wall that refuses names its road: take it.",
]
NO_WALL_ROAD = "mate wall add 40-sessions, then the owner writes his number into walls/sessions.max"
QUESTION_MOST, QUESTION_CUT = 500, 463
MORE = " [more in the job's work/QUESTION.md]"
GRACE = 30
FAILED = 9  # mate's exit when the machine failed: a command of the loop ends with it too
VERDICTS = (3, 4)  # the exits of mate check for a tampered and an unchecked verdict: no refusal
SIGNALLED = 1  # the loop's exit when a signal ended a command it ran, or it exited with a code its step does not name


class Refused(Exception):
    """Wrong use: exit 2 with the one line `refused: <why>. Do: <road>`."""


class Plain(Exception):
    """Something that is not a plain file stands at wake.lock: the page's one line, exit 2."""


class Stop(Exception):
    """A mate command was refused: its line is printed and the command ends with the code given."""


# ---- options, numbers, mate ----

def _options(args, names, command):
    """P1's form: a name and its value as the next argument, none twice, none unknown, no plain words."""
    given, i = {}, 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg not in names:
            if arg.startswith("-"):
                raise Refused("unknown option %s" % json.dumps(arg), "use only " + ", ".join(names))
            raise Refused("loop.py %s takes no plain words, got %s" % (command, json.dumps(arg)),
                          "give only options, each name with its value as the next argument")
        if i == len(args):
            raise Refused("%s needs a value" % arg, "give it as %s VALUE" % arg)
        if arg in given:
            raise Refused("%s given twice" % arg, "give %s once" % arg)
        given[arg] = args[i]
        i += 1
    return given


def _whole(given, name, low, high, default):
    value = given.get(name)
    if value is None:
        return default
    if not WHOLE.fullmatch(value) or len(value) > len(str(high)) or not low <= int(value) <= high:
        raise Refused("%s %s is not a whole number from %d to %d" % (name, json.dumps(value), low, high),
                      "give %s as digits with no zero in front, from %d to %d" % (name, low, high))
    return int(value)


def _beside():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "mate.py")


def _home():
    """The home as mate finds it with no --home."""
    return os.path.abspath(os.environ.get("MATE_HOME") or (".mate" if os.path.isdir(".mate")
                                                             else os.path.expanduser("~/.mate")))


def _module(mate_py):
    """mate's own reader, for what it counts by P3, P4, P5 and P7."""
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("mate_read", mate_py)
    mate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mate)
    return mate


def _mate(mate_py, args, by=None):
    """Runs mate and returns (code, stdout text, stderr text)."""
    env = dict(os.environ)
    if by is not None:
        env["MATE_BY"] = by
    done = subprocess.run([sys.executable, mate_py] + list(args), env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return done.returncode, done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace")


def _must(mate_py, args, by=None, one=False, also=(), refused=1):
    """Runs mate and returns (exit, stdout) for 0, for 1 when its step names it, only mate next --wait 0 and mate
    check, and for one in also. A refusal (2) prints its line and stops with refused, 1 for session and 2 for wake; a
    failure (9) its failed: line and stops with 9. A signal, and any exit its step does not name, stop with 1 after
    what the command printed (P9 lines 87 and 107)."""
    rc, out, err = _mate(mate_py, args, by)
    _signalled(rc, out, err)
    if rc == 0 or (rc == 1 and one) or rc in also:
        return rc, out
    if rc in (2, FAILED):
        sys.stderr.write(err)
        raise Stop(refused if rc == 2 else FAILED)
    sys.stdout.write(out)
    sys.stderr.write(err)
    raise Stop(SIGNALLED)


def _signalled(rc, out, err):
    """A command a signal ended (subprocess gives it a negative exit) ends the loop with 1, after its own output."""
    if rc < 0:
        sys.stdout.write(out)
        sys.stderr.write(err)
        raise Stop(SIGNALLED)


def _has_wall(home):
    return os.path.lexists(os.path.join(home, "walls", "40-sessions"))


def _has_record(home):
    """P1: refused as every command but init is in a home that does not exist or has no record.jsonl."""
    if not (os.path.isdir(home) and os.path.lexists(os.path.join(home, "record.jsonl"))):
        raise Refused("there is no record at %s" % json.dumps(home, ensure_ascii=False), "run mate init first")


# ---- new ----

def cmd_new(args):
    given = _options(args, ("--ask", "--cmd", "--tries"), "new")
    if "--ask" not in given:
        raise Refused("no --ask given", "give --ask ID, the ask in which the owner asked for one agent; make it with"
                      " mate ask add")
    if "--cmd" not in given:
        raise Refused("no --cmd given", "give --cmd CMD, the session command")
    tries = _whole(given, "--tries", 1, 100, 3)
    mate_py, home = _beside(), _home()
    _has_record(home)
    if not _has_wall(home):
        raise Refused("walls/ holds no 40-sessions", NO_WALL_ROAD)
    _ask_known(mate_py, home, given["--ask"])
    me = os.path.abspath(__file__)
    worker = "exec python3 %s session --cmd %s" % (shlex.quote(me), shlex.quote(given["--cmd"]))
    check = "#!/bin/sh\n%s %s --home \"$MATE_JOB_DIR/../..\" next --wait 0\n[ $? -eq 1 ]\n" % (
        shlex.quote(sys.executable), shlex.quote(mate_py))
    scratch = tempfile.mkdtemp(prefix="loop-new-")
    try:
        task_file, check_file = os.path.join(scratch, "task.md"), os.path.join(scratch, "check.sh")
        with open(task_file, "w", encoding="utf-8") as f:
            f.write("".join(line + "\n" for line in PAGE_HEAD))
        with open(check_file, "w", encoding="utf-8") as f:
            f.write(check)
        os.chmod(check_file, 0o755)
        rc, out, err = _mate(mate_py, ["job", "new", "mate", "--title", "the first mate", "--task", task_file,
                                       "--check", check_file, "--worker", worker, "--tries", str(tries),
                                       "--try-seconds", "5400"])
    finally:
        for name in os.listdir(scratch):
            os.unlink(os.path.join(scratch, name))
        os.rmdir(scratch)
    _signalled(rc, out, err)
    sys.stdout.write(out)
    sys.stderr.write(err)
    if rc != 0:
        return rc
    rc, out, err = _mate(mate_py, ["ask", "link", given["--ask"], "--job", "mate"])
    _signalled(rc, out, err)
    sys.stdout.write(out)
    sys.stderr.write(err)
    return rc


def _ask_known(mate_py, home, aid):
    """Wrong use, as mate ask link refuses it: an unknown ask, or one told or dropped."""
    mate = _module(mate_py)
    try:
        mate._Asks(home).ask(aid, "link")
    except mate.Refused as refusal:
        raise Refused(*refusal.args)
    except OSError:  # the record cannot be read now: mate job new and mate ask link judge it themselves
        pass


# ---- session ----

def _variables():
    missing = [name for name in NEEDED if not os.environ.get(name)]
    if missing:
        raise Refused("%s not set" % ", ".join(missing),
                      "run loop.py session as the worker of the job mate, through mate spawn, which sets them")
    k = os.environ["MATE_TRY"]
    if not WHOLE.fullmatch(k):
        raise Refused("MATE_TRY %s is not a whole number of 1 or more" % json.dumps(k),
                      "run loop.py session through mate spawn, which sets MATE_TRY")
    return k


def _first(text):
    return text.split("\n", 1)[0]


def _put_text(item):
    """The text put at a stalled start: the item's first line word for word, or its first 500 characters."""
    return _first(item)[:FIRST_MOST]


def _open_question(mate, home, text):
    return any(item.get("text") == text for _, item in mate._Items(home).questions())


def _fail(what):
    """A step before CMD cannot go on: the session prints why, writes nothing more and exits 1."""
    sys.stderr.write("failed: %s\n" % what)
    raise Stop(1)


def _hint_stalled(path):
    try:
        with open(path, "rb") as f:
            lines = f.read().decode("utf-8", "replace").split("\n")
    except OSError:
        return False
    return STALL in lines


def _ask_him(mate_py, mate, home, text, n):
    """Puts text to him with --job mate unless an open question holds it, then marks item n seen.
    Returns False when the put was refused or exited with a code no step names; a refused seen, or an item with no
    id, is left as it is. A put or seen that failed (exit 9) stops the session with 9 after its line, and one a signal
    ended, or a seen that exited with a code no step names, with 1 after its output (P9 line 107)."""
    try:
        held = _open_question(mate, home, text)
    except (OSError, mate.Refused):  # the record cannot be read now: mate put judges it
        held = False
    if not held:
        rc, out, err = _mate(mate_py, ["put", "--text", text, "--job", "mate"], "mate")
        _signalled(rc, out, err)
        sys.stdout.write(out)
        if rc != 0:
            sys.stderr.write(err)
            if rc == FAILED:
                raise Stop(FAILED)
            return False
    if n is None:
        return True
    rc, out, err = _mate(mate_py, ["seen", "i%d" % n], "mate")
    _signalled(rc, out, err)
    sys.stdout.write(out)
    sys.stderr.write(err)
    if rc == FAILED:
        raise Stop(FAILED)
    if rc not in (0, 2):
        raise Stop(SIGNALLED)
    return True


def _question_text(mate, question):
    """The question as one line: each run of the characters P3 refuses in a note, with the white space around it,
    written as one space, the white space at either end dropped; cut to 463 characters and the marker when it is
    longer than 500."""
    breaks = "".join(re.escape(c) for c in mate.BREAKS)
    ws = "".join(re.escape(c) for c in mate.WS)
    text = re.sub("[%s]*[%s]+[%s%s]*" % (ws, breaks, ws, breaks), " ", question).strip(mate.WS)
    return text if len(text) <= QUESTION_MOST else text[:QUESTION_CUT] + MORE


def _handovers(mate, home, session=None):
    ends = [ev for ev in mate._stretches(mate._events(home)) if ev["kind"] == "stretch.end"]
    if session is not None:
        ends = [ev for ev in ends if ev["data"]["session"] == session]
    return ends


def _item(text):
    m = ITEM.match(_first(text))
    return (int(m.group(1)), m.group(2)) if m else (None, None)


def cmd_session(args):
    given = _options(args, ("--cmd", "--seconds"), "session")
    k = _variables()
    if "--cmd" not in given:
        raise Refused("no --cmd given", "give --cmd CMD, the session command")
    seconds = _whole(given, "--seconds", 60, 5340, 5280)
    mate_py, home, folder = os.environ["MATE_PY"], os.environ["MATE_HOME"], os.environ["MATE_JOB_DIR"]
    session = "mate-%s" % k
    rc, item = _must(mate_py, ["next", "--wait", "0"], one=True)  # step 1
    if rc == 1:
        return 0
    _must(mate_py, ["start", "--session", session], "mate")  # step 2
    mate = _module(mate_py)
    n, kind = _item(item)
    if kind != "answer" and _hint_stalled(os.environ["MATE_HINT"]):  # step 3
        if n is None:
            _fail("the item mate next printed has no id i<n>")
        try:
            held = _open_question(mate, home, _put_text(item))
        except (OSError, mate.Refused) as error:
            _fail("the record could not be read: %s" % error)
        if not held:
            _must(mate_py, ["put", "--text", _put_text(item), "--job", "mate"], "mate")
        _must(mate_py, ["seen", "i%d" % n], "mate")
        rc, item = _must(mate_py, ["next", "--wait", "0"], one=True)
        if rc == 1:
            return 0
    _, page = _must(mate_py, ["page"])  # step 4
    _, brief = _must(mate_py, ["brief"])
    start = os.path.join(os.path.abspath(folder), "out", "start-%s" % k)
    files = {}
    try:
        os.makedirs(start, exist_ok=True)
        for name, text in (("page.md", page), ("brief.txt", brief), ("item.txt", item)):
            files[name] = os.path.join(start, name)
            with open(files[name], "w", encoding="utf-8") as f:
                f.write(text)
    except OSError as error:
        _fail("out/start-%s could not be written: %s" % (k, error))
    raw = page.encode("utf-8")
    data = {"session": session, "page_sha": hashlib.sha256(raw).hexdigest(),
            "page_words": len([word for word in WHITE.split(page) if word]), "item": _first(item)}
    _must(mate_py, ["log", "loop.start", "--job", "mate", "--data", _json(data)])  # step 5
    env = dict(os.environ, MATE_BY="mate", MATE_SESSION=session, MATE_PAGE=files["page.md"],
               MATE_BRIEF=files["brief.txt"], MATE_ITEM=files["item.txt"], MATE_TOKENS=os.path.join(start, "tokens"))
    env.pop("MATE_HANDOVER", None)
    try:
        ends = _handovers(mate, home)
    except (OSError, mate.Refused):  # the record cannot be read now: no handover is named
        ends = []
    if ends:
        env["MATE_HANDOVER"] = os.path.join(os.path.abspath(home), ends[-1]["data"]["file"])
    began = time.monotonic()
    code = _run(given["--cmd"], env, seconds)  # steps 6 and 7
    tokens = _tokens(env["MATE_TOKENS"])
    try:
        handover = bool(_handovers(mate, home, session))
    except (OSError, mate.Refused):  # the record cannot be read now: mate log loop.end judges it
        handover = False
    end = {"session": session, "exit": code, "seconds": int(time.monotonic() - began), "tokens": tokens,
           "handover": handover}
    _must(mate_py, ["log", "loop.end", "--job", "mate", "--data", _json(end)])  # step 8
    if code is None:
        return 1
    if code == 76:
        question = mate._question(os.environ["MATE_WORK"])
        if question is not None:
            n, _ = _item(item)
            return 0 if _ask_him(mate_py, mate, home, _question_text(mate, question), n) else 1
    return code


def _json(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def _tokens(path):
    """The whole number the session wrote: one line of 1 to 15 digits, else None. Opened without waiting and read only
    as a regular file, at most one byte past the longest such line."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        with open(fd, "rb") as f:
            raw = f.read(TOKENS_MOST + 1) if stat.S_ISREG(os.fstat(fd).st_mode) else b""
    except OSError:
        return None
    m = TOKENS.fullmatch(raw)
    return int(m.group(1)) if m else None


def _run(command, env, seconds):
    """CMD with /bin/sh -c in work/, in this process group; SIGTERM to the group at seconds, then 30 seconds.
    Returns its exit code, or None when a signal ended it or it still lives."""
    try:
        proc = subprocess.Popen(["/bin/sh", "-c", command], cwd=env["MATE_WORK"], env=env,
                                stdin=subprocess.DEVNULL)
    except OSError as error:  # work/ or /bin/sh is not there: CMD never ran, and loop.end still follows
        sys.stderr.write("failed: the session command could not be started: %s\n" % error)
        return None
    try:
        return _code(proc.wait(timeout=seconds))
    except subprocess.TimeoutExpired:
        pass
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    try:
        os.killpg(os.getpgrp(), signal.SIGTERM)
    except OSError:
        pass
    try:
        return _code(proc.wait(timeout=GRACE))
    except subprocess.TimeoutExpired:
        return None


def _code(rc):
    return None if rc < 0 else rc


# ---- wake ----

def _jobs(mate_py):
    rc, out = _must(mate_py, ["job", "list"], "loop", refused=2)
    return dict(line.split("\t")[:2] for line in out.splitlines() if "\t" in line)


def _parked_not_now(mate_py):
    rc, out = _must(mate_py, ["show", "--job", "mate", "--kind", "job.park", "--last", "1", "--json"], "loop",
                    refused=2)
    try:
        lines = [json.loads(line) for line in out.splitlines() if line]
        return bool(lines) and lines[-1]["data"].get("why") == "not now for an hour"
    except (ValueError, RecursionError, KeyError, TypeError, AttributeError):  # not a park of mate's form
        return False


def _give_spawn(mate_py, tries):
    _must(mate_py, ["job", "give", "mate", "--tries", str(tries)], "loop", refused=2)
    _spawn(mate_py)


def _spawn(mate_py):
    rc, out = _must(mate_py, ["spawn", "mate"], "loop", refused=2)
    sys.stdout.write(out)
    print("woke mate")


def cmd_wake(args):
    tries = _whole(_options(args, ("--tries",), "wake"), "--tries", 1, 100, 3)
    mate_py, home = _beside(), _home()
    _has_record(home)
    if not _has_wall(home):
        raise Refused("walls/ holds no 40-sessions", NO_WALL_ROAD)
    held = _lock(home)
    if held is False:
        return 0
    rc, out = _must(mate_py, ["keep"], "loop", refused=2)  # step 1
    sys.stdout.write(out)
    state = _jobs(mate_py).get("mate")
    if state in ("new", "fail"):
        _spawn(mate_py)
    elif state == "spent" or (state == "parked" and _parked_not_now(mate_py)):
        _give_spawn(mate_py, tries)
    elif state == "pass":
        rc, _ = _must(mate_py, ["next", "--wait", "0"], "loop", one=True, refused=2)
        if rc == 0:
            rc, _ = _must(mate_py, ["check", "mate"], "loop", one=True, also=VERDICTS, refused=2)
            if rc in VERDICTS:  # a tampered or unchecked verdict is no refusal: nothing more happens
                return 0
            if _jobs(mate_py).get("mate") == "fail":
                _give_spawn(mate_py, tries)
    return 0


def _lock(home):
    """flock, exclusive and without waiting, on the plain file wake.lock in the home, made 0600 when missing and never
    removed: the fd, False when another wake holds it, None when the home is no folder (then mate keep refuses it).
    Anything at that path that is not a plain file is refused, and nothing is made."""
    if not os.path.isdir(home):
        return None
    path = os.path.join(home, "wake.lock")
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            raise Plain()
    except FileNotFoundError:
        pass
    except OSError:  # the path cannot be looked at, so it is not shown to be a plain file
        raise Plain()
    try:
        try:
            fd = os.open(path, os.O_RDONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            os.fchmod(fd, 0o600)
        except FileExistsError:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:  # a link put there since the look, or one that cannot be opened as a plain file
        raise Plain()
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise Plain()
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return False
    return fd


COMMANDS = {"new": cmd_new, "session": cmd_session, "wake": cmd_wake}


def main(argv):
    try:
        if not argv or argv[0] not in COMMANDS:
            why = "unknown command %s" % json.dumps(argv[0]) if argv else "no command given"
            raise Refused(why, "use one of: new, session, wake")
        return COMMANDS[argv[0]](argv[1:])
    except Refused as refusal:
        sys.stderr.write("refused: %s. Do: %s\n" % refusal.args)
        return 2
    except Plain:
        sys.stderr.write("refused: wake.lock is not a plain file. Do: take it away.\n")
        return 2
    except Stop as stop:
        return stop.args[0]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
