"""The three programs that run inside the locked room, with the room's own Python and nothing else.

    inside.py run SECONDS COMMAND...   run a command and say on standard error how it ended
    inside.py check                    load /w/solution.py and try each example of /w/examples.json on it
    inside.py grade                    load it and run the test that stands on the input

The last two mark their result with a token from their input, which they read when the answer is loaded, not
before. An answer that just prints a result does not have it; one that changes the process it runs in can cheat."""
import ast
import contextlib
import importlib.util
import io
import json
import math
import os
import select
import signal
import subprocess
import sys
import time

EXAMPLE_SECONDS = 10
PIPE_BYTES = 65536  # the most a pipe holds


def run(seconds, command):
    """Pass on what the command prints until it ends or its time is up. Then its process group is killed, and
    only what the pipe holds at that moment is still read."""
    print("began", file=sys.stderr, flush=True)  # without this line docker never ran the command
    end = time.monotonic() + seconds
    child = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             start_new_session=True)
    pipe, is_open = child.stdout.fileno(), True
    while child.poll() is None and time.monotonic() < end:
        if not is_open:
            time.sleep(0.02)
        elif select.select([pipe], [], [], 0.05)[0]:
            is_open = _pass_on(pipe) > 0
    late = child.returncode is None
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(child.pid, signal.SIGKILL)
    held = PIPE_BYTES
    while is_open and held > 0 and select.select([pipe], [], [], 0)[0]:
        count = _pass_on(pipe)
        is_open, held = count > 0, held - count
    child.wait()
    print("late" if late else child.returncode, file=sys.stderr)


def _pass_on(pipe):
    piece = os.read(pipe, PIPE_BYTES)
    sys.stdout.buffer.write(piece)
    sys.stdout.flush()
    return len(piece)


def check():
    """Print one line: the token, then what loading the answer and each example gave."""
    given = _own_input()
    with open("/w/examples.json", encoding="utf-8") as file:
        examples = json.load(file)
    result = {"error": None, "names": [], "examples": []}
    try:
        names = _load()
    except BaseException as error:  # an answer may raise anything, SystemExit too
        result["error"] = _short(error)
    else:
        result["names"] = sorted(names)
        names.setdefault("math", math)
        result["examples"] = [_attempt(example, names) for example in examples]
    print("\n" + given.readline().strip() + json.dumps(result))


def grade():
    """Run the test, a JSON text on the input's first line, and print the token of the second line after its
    last one: the answer did not end the program early."""
    given = _own_input()
    names = _load()
    exec(compile(json.loads(given.readline()), "test", "exec"), names)
    print("\n" + given.readline().strip(), flush=True)
    os._exit(0)  # whatever the answer left running


def _own_input():
    """This program's input; the answer finds an empty one in its place."""
    given = os.fdopen(os.dup(0), encoding="utf-8")
    os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
    return given


def _load():
    signal.signal(signal.SIGALRM, _too_late)
    signal.alarm(EXAMPLE_SECONDS)
    spec = importlib.util.spec_from_file_location("solution", "/w/solution.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["solution"] = module
    with contextlib.redirect_stdout(io.StringIO()):
        spec.loader.exec_module(module)
    signal.alarm(0)
    return dict(module.__dict__)


def _attempt(example, names):
    """Whether one example holds, and what it gave."""
    expect = example["expect"]
    try:
        signal.alarm(EXAMPLE_SECONDS)
        tree = ast.parse(example["code"])
        holds, got = _assert(tree, names) if expect is None else _compare(tree, names, expect)
    except BaseException as error:
        wanted = bool(expect) and expect.lstrip().startswith("Traceback")
        holds, got = wanted and not isinstance(error, TimeoutError), _short(error)
    signal.alarm(0)
    return {"holds": holds, "got": got}


def _assert(tree, names):
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            exec(compile(tree, "example", "exec"), names)
            return True, None
    except AssertionError:
        test = tree.body[0].test
        if isinstance(test, ast.Compare) and len(test.ops) == 1:  # show the value that was compared
            with contextlib.redirect_stdout(io.StringIO()):
                return False, repr(_value(test.left, names))[:600]
        return False, "AssertionError"


def _compare(tree, names, expect):
    """Compare what the example prints and returns with what the task shows, as text and then as a value."""
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        last = tree.body.pop() if tree.body and isinstance(tree.body[-1], ast.Expr) else None
        exec(compile(tree, "example", "exec"), names)
        value = _value(last.value, names) if last else None
        got = printed.getvalue() + ("" if value is None else repr(value))
    holds = expect == "" or got.split() == expect.split()
    if not holds and not printed.getvalue():
        with contextlib.suppress(Exception):
            wanted = ast.literal_eval(expect)
            holds = bool(wanted == value)
            if expect[0] == "(" and not isinstance(wanted, tuple):  # by ("a") a task may mean ("a",)
                holds = holds or bool((wanted,) == value)
    return holds, got[:600]


def _value(node, names):
    return eval(compile(ast.Expression(node), "example", "eval"), names)


def _short(error):
    return ("%s: %s" % (type(error).__name__, error))[:600]


def _too_late(*_):
    raise TimeoutError("took more than %d seconds" % EXAMPLE_SECONDS)


if __name__ == "__main__":
    if sys.argv[1] == "run":
        run(float(sys.argv[2]), sys.argv[3:])
    else:
        {"check": check, "grade": grade}[sys.argv[1]]()
