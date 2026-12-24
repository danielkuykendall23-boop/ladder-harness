#!/usr/bin/env python3
"""The ladder's reading of a task (P17 F.3, F.31, P18 A.0, A.4 to A.6): the names it needs, the examples its text shows,
and RUNNER, the code that runs an answer against them inside a room. Standard library only."""
import ast
import builtins
import contextlib
import doctest
import re

EXAMPLE_SECONDS = 10  # F.4
ARROW = r"\s*(?:#\s*)?(?:==>|==|=>|➞|→|->|returns)\s*(.+?)\s*$"  # F.3: between a call and its value

# Lane 1's runner, run inside the sealed room as `python3 -I -B /w/run.py TOKEN`: it loads /w/solution.py, runs
# each example of /w/examples.json beside it (10 seconds each) and prints one line, TOKEN then a JSON object.
RUNNER = r'''
import ast, contextlib, importlib.util, io, json, math, signal, sys
out = {"load": None, "names": [], "results": []}

def late(*a):
    raise TimeoutError("took more than %d seconds")

short = lambda e: (type(e).__name__ + ": " + str(e))[:600]
norm = lambda s: " ".join(str(s).split())
signal.signal(signal.SIGALRM, late)
ex = json.load(open("/w/examples.json"))
try:
    signal.alarm(%d)
    spec = importlib.util.spec_from_file_location("solution", "/w/solution.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["solution"] = mod
    with contextlib.redirect_stdout(io.StringIO()):
        spec.loader.exec_module(mod)
    g = dict(mod.__dict__)
    out["names"] = sorted(g)
    g.setdefault("math", math)
    g.setdefault("sys", sys)
except BaseException as e:
    out["load"], ex = short(e), []
for x in ex:
    r, buf = {"ok": False, "got": None}, io.StringIO()
    try:
        signal.alarm(%d)
        tree = ast.parse(x["src"])
        with contextlib.redirect_stdout(buf):
            if x["want"] is None:
                try:
                    exec(compile(tree, "example", "exec"), g)
                    r["ok"] = True
                except AssertionError:
                    t = tree.body[0].test
                    if isinstance(t, ast.Compare) and len(t.ops) == 1:
                        r["got"] = repr(eval(compile(ast.Expression(t.left), "example", "eval"), g))[:600]
                    else:
                        r["got"] = "AssertionError"
            else:
                last = tree.body.pop() if tree.body and isinstance(tree.body[-1], ast.Expr) else None
                exec(compile(tree, "example", "exec"), g)
                val = eval(compile(ast.Expression(last.value), "example", "eval"), g) if last else None
                got = buf.getvalue() + ("" if val is None else repr(val))
                r["ok"] = x["want"] == "" or norm(got) == norm(x["want"])
                if not r["ok"]:
                    with contextlib.suppress(Exception):
                        lit = ast.literal_eval(x["want"])
                        # P18 A.5: one value in brackets, ("a"), is "a" or the one item tuple ("a",)
                        one = (lit,) if x["want"][0] == "(" and not isinstance(lit, tuple) else lit
                        r["ok"] = bool(lit == val or one == val) and not buf.getvalue()
                r["got"] = got[:600]
    except BaseException as e:
        r["ok"] = bool(x["want"]) and x["want"].lstrip().startswith("Traceback") and not isinstance(e, TimeoutError)
        r["got"] = short(e)
    signal.alarm(0)
    out["results"].append(r)
print("\n" + sys.argv[1] + json.dumps(out))
''' % (EXAMPLE_SECONDS, EXAMPLE_SECONDS, EXAMPLE_SECONDS)

def _doc(text):
    """The task text's last docstring."""
    return (re.findall(r'("""|\'\'\')(.*?)\1', text, re.S) or [("", "")])[-1][1]

def _shown(text):
    """F.3: the task text's own examples as [{src, want}] (want None for an assert): top-level `assert` lines, else
    the last docstring's `>>>` examples, else its `entry(...)` lines with `==`, `=>`, `➞` or `returns`."""
    found = []
    for line in text.splitlines():
        if line.startswith("assert "):
            with contextlib.suppress(SyntaxError):
                ast.parse(line.strip())
                found.append({"src": line.strip(), "want": None})
    if found:
        return found
    doc, shown = _doc(text), []
    with contextlib.suppress(ValueError):
        shown = doctest.DocTestParser().get_examples(doc)
    for e in shown:
        want = e.want.strip()
        with contextlib.suppress(Exception):  # prose after the call: no clean example
            node = ast.parse(e.source).body[0]
            if want and not want.startswith("Traceback"):
                ast.literal_eval(want)
            if want or not isinstance(node, ast.Expr):
                found.append({"src": e.source.strip(), "want": want})
            elif isinstance(node.value, ast.Compare):
                found.append({"src": "assert " + e.source.strip(), "want": None})
    if any(x["want"] != "" for x in found):
        return found
    entry, found = re.findall(r"^def (\w+)\(", text, re.M)[-1:], []
    for line in doc.splitlines() if entry else []:
        m = re.search(r"\b(%s\(.*\))" % re.escape(entry[0]) + ARROW, line)
        with contextlib.suppress(Exception):
            ast.parse(m.group(1), mode="eval")
            ast.literal_eval(m.group(2))
            found.append({"src": m.group(1), "want": m.group(2)})
    return found

def _own(text):
    """The names a text defines or imports."""
    own = set(re.findall(r"^\s*(?:(?:async +)?def|class) +(\w+)", text, re.M))
    own.update(re.findall(r"^(\w+) *=(?!=)", text, re.M))
    for names in re.findall(r"^\s*(?:from +\S+ +)?import +(\([^)]*\)|.+)", text, re.M):
        own.update(re.findall(r"(\w+)(?:\.\S+)?\s*(?:[,;#)]|$)", names))
    return own

def needed(task):
    """P18 A.0: the names the task needs: its last top level def, then in sorted order the names its examples call."""
    entry = re.findall(r"^def (\w+)\(", task, re.M)[-1:]
    called = {n.func.id for x in _shown(task) for n in ast.walk(ast.parse(x["src"]))
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    return entry + sorted(called - {"math", *dir(builtins), *_own(task), *entry})

def examples(text):
    """F.3's examples but those no answer can hold (P18 A.4): one that reads a name nothing gives it. The examples run
    one after the other in one place, so a name an earlier one binds is given."""
    given, kept = {"math", "sys", *dir(builtins), *needed(text), *_own(text)}, []
    for x in _shown(text):
        nodes = list(ast.walk(ast.parse(x["src"])))
        given |= {n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        given |= {n.arg for n in nodes if isinstance(n, ast.arg)}
        given |= {n.name for n in nodes if isinstance(n, ast.ExceptHandler)} | _own(x["src"])
        if all(n.id in given for n in nodes if isinstance(n, ast.Name)):
            kept.append(x)
    return kept

def read(text, more):
    """The examples the ladder holds an answer to: F.3's, else, with more (the switch prose_examples), prose's."""
    return examples(text) or (prose(text) if more else [])

def literal(text):
    """F.31: the longest start of text that is one Python literal, a comma or a full stop at its end left out."""
    best = None
    for end in range(1, len(text) + 1):
        part = text[:end].strip().rstrip(",.").strip()
        with contextlib.suppress(Exception):
            ast.literal_eval(part)
            best = part
    return best

def prose(text):
    """F.31: the last docstring's 'For <name> = <value> ... the output|result should be <value>' lines (every
    parameter of the entry named, in its order) and, for one parameter, 'Input: <value>' then 'Output: <value>';
    where there are none, the two forms of listed()."""
    sig, found, held = re.findall(r"^def (\w+)\((.*?)\)", text, re.M) or [("", "")], [], None  # no def: no params
    entry, params = sig[-1][0], [p.split(":")[0].split("=")[0].strip() for p in sig[-1][1].split(",") if p.strip()]
    for line in _doc(text).splitlines():
        m = re.match(r"\s*[Ff]or\s+(.+?)\s+the\s+(?:output|result)\s+should\s+be\s+(.+?)\s*$", line)
        io = re.match(r"\s*(Input|Output)\s*:\s*(\S.*?)\s*$", line) if len(params) == 1 else None
        if m:
            named = [re.search(r"\b%s\s*=\s*" % re.escape(p), m.group(1)) for p in params]
            args = [literal(m.group(1)[at.end():]) if at else None for at in named]
            want = literal(m.group(2))
            if params and None not in args and want is not None:
                found.append({"src": "%s(%s)" % (entry, ", ".join(args)), "want": want})
        elif io and io.group(1) == "Input":
            held = literal(io.group(2))
        elif io and held is not None and literal(io.group(2)) is not None:
            found.append({"src": "%s(%s)" % (entry, held), "want": literal(io.group(2))})
            held = None
    return found or listed(text)

def listed(text):
    """P18 A.6: (a) as many `<name> : <value>` or `<name> = <value>` lines as the function has parameters, then
    `Output: <value>`; (b) where the text defines one function, `<other name>(<values>) ==> <value>` as its call."""
    head = re.findall(r"^def \w+\(.*?\)\s*(?:->[^:\n]+)?:", text, re.M | re.S)
    try:
        entry = ast.parse(head[-1] + " pass").body[0]
    except (IndexError, SyntaxError):
        return []
    most = len(entry.args.posonlyargs + entry.args.args)
    least = most - len(entry.args.defaults)
    alone = len(re.findall(r"^\s*(?:async +)?def +\w+", text, re.M)) == 1
    found, held = [], []
    for line in _doc(text).splitlines():
        if not line.strip() or re.match(r"\s*Example\s+\d+\s*:\s*$", line):
            continue
        m = re.match(r"\s*(\w+)\s*[:=]\s*(\S.*)", line)
        name, value = (m.group(1), literal(m.group(2))) if m else (None, None)
        if value is not None and name not in ("Input", "Output"):
            held.append(value)
            continue
        if value is not None and name == "Output" and held and len(held) == most:
            found.append({"src": "%s(%s)" % (entry.name, ", ".join(held)), "want": value})
        held = []
        m = re.match(r"\s*(\w+)\((.*)\)" + ARROW, line)
        if m and alone and m.group(1) not in _own(text) and literal(m.group(3)) is not None:
            with contextlib.suppress(Exception):  # values that are no literals: no example
                count = len(ast.literal_eval("[%s]" % m.group(2)))
                if least <= count and (count <= most or entry.args.vararg):
                    found.append({"src": "%s(%s)" % (entry.name, m.group(2)), "want": literal(m.group(3))})
    return found
