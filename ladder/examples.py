"""What a task's text gives away: the names an answer has to define and the examples it can be held to.

An example is {"code": Python to run, "expect": the text it should give}. `expect` is None when the code is
an assert and empty when it is a step on the way to a later example."""
import ast
import builtins
import contextlib
import doctest
import re

ARROW = r"\s*(?:#\s*)?(?:==>|==|=>|➞|→|->|returns)\s*(.+?)\s*$"  # between a call and its value


def needed(task):
    """The names an answer has to define: the last function, then what its examples call and nothing gives."""
    entry = re.findall(r"^def (\w+)\(", task, re.M)[-1:]
    calls = {node.func.id for example in _written(task) for node in ast.walk(ast.parse(example["code"]))
             if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    return entry + sorted(calls - {"math", *dir(builtins), *_defined(task), *entry})


def shown(task):
    """The examples an answer is held to: those written as code, else as sentences, else as labelled lines."""
    return _possible(task) or _sentences(task) or labelled(task)


def _written(task):
    """Examples in code: `assert` lines, else the docstring's `>>>` examples, else its `call == value` lines."""
    return _asserts(task) or _doctests(task) or _arrows(task)


def _asserts(task):
    found = []
    for line in task.splitlines():
        with contextlib.suppress(SyntaxError):
            if line.startswith("assert ") and ast.parse(line.strip()):
                found.append({"code": line.strip(), "expect": None})
    return found


def _doctests(task):
    found, examples = [], []
    with contextlib.suppress(ValueError):
        examples = doctest.DocTestParser().get_examples(_docstring(task))
    for example in examples:
        code, expect = example.source.strip(), example.want.strip()
        with contextlib.suppress(Exception):  # a sentence after the call is not a value: no example
            first = ast.parse(example.source).body[0]
            if expect and not expect.startswith("Traceback"):
                ast.literal_eval(expect)
            if expect or not isinstance(first, ast.Expr):
                found.append({"code": code, "expect": expect})
            elif isinstance(first.value, ast.Compare):  # `>>> f(1) == 2` with nothing under it
                found.append({"code": "assert " + code, "expect": None})
    return found if any(example["expect"] != "" for example in found) else []


def _arrows(task):
    entry, found = re.findall(r"^def (\w+)\(", task, re.M)[-1:], []
    for line in _docstring(task).splitlines() if entry else []:
        match = re.search(r"\b(%s\(.*\))" % re.escape(entry[0]) + ARROW, line)
        with contextlib.suppress(Exception):  # no match, or a side that is not Python: no example
            ast.parse(match.group(1), mode="eval")
            ast.literal_eval(match.group(2))
            found.append({"code": match.group(1), "expect": match.group(2)})
    return found


def _possible(task):
    """The written examples without those no answer can hold, because they read a name that nothing defines.
    They run one after the other in one place, so a later one may use what an earlier one set."""
    given, kept = {"math", *dir(builtins), *needed(task), *_defined(task)}, []
    for example in _written(task):
        nodes = list(ast.walk(ast.parse(example["code"])))
        names = [node for node in nodes if isinstance(node, ast.Name)]
        given |= _defined(example["code"]) | {name.id for name in names if isinstance(name.ctx, ast.Store)}
        given |= {node.arg for node in nodes if isinstance(node, ast.arg)}
        given |= {node.name for node in nodes if isinstance(node, ast.ExceptHandler)}
        if all(name.id in given for name in names):
            kept.append(example)
    return kept


def _sentences(task):
    """`For a = 1 and b = 2 the output should be 3`, and for one parameter `Input: 1`, then `Output: 3`."""
    name, inside = (re.findall(r"^def (\w+)\((.*?)\)", task, re.M) or [("", "")])[-1]
    params = [part.split(":")[0].split("=")[0].strip() for part in inside.split(",") if part.strip()]
    found, given = [], None
    for line in _docstring(task).splitlines():
        sentence = re.match(r"\s*[Ff]or\s+(.+?)\s+the\s+(?:output|result)\s+should\s+be\s+(.+?)\s*$", line)
        label = re.match(r"\s*(Input|Output)\s*:\s*(\S.*?)\s*$", line) if len(params) == 1 else None
        if sentence:
            places = [re.search(r"\b%s\s*=\s*" % re.escape(param), sentence.group(1)) for param in params]
            values = [_literal(sentence.group(1)[place.end():]) if place else None for place in places]
            expect = _literal(sentence.group(2))
            if params and None not in values and expect is not None:
                found.append(_call(name, values, expect))
        elif label and label.group(1) == "Input":
            given = _literal(label.group(2))
        elif label and given is not None and _literal(label.group(2)) is not None:
            found.append(_call(name, [given], _literal(label.group(2))))
            given = None
    return found


def labelled(task):
    """One `name : value` or `name = value` line for each parameter, then `Output: value`; and, where the
    task defines one function only, `another_name(values) ==> value`, read as a call of that function."""
    heads = re.findall(r"^def \w+\(.*?\)\s*(?:->[^:\n]+)?:", task, re.M | re.S)
    try:
        entry = ast.parse(heads[-1] + " pass").body[0]
    except (IndexError, SyntaxError):
        return []
    most = len(entry.args.posonlyargs + entry.args.args)
    least = most - len(entry.args.defaults)
    alone = len(re.findall(r"^\s*(?:async +)?def +\w+", task, re.M)) == 1
    found, given = [], []
    for line in _docstring(task).splitlines():
        if not line.strip() or re.match(r"\s*Example\s+\d+\s*:\s*$", line):
            continue
        label = re.match(r"\s*(\w+)\s*[:=]\s*(\S.*)", line)
        value = _literal(label.group(2)) if label else None
        if value is not None and label.group(1) not in ("Input", "Output"):
            given.append(value)
            continue
        if value is not None and label.group(1) == "Output" and given and len(given) == most:
            found.append(_call(entry.name, given, value))
        given = []
        call = re.match(r"\s*(\w+)\((.*)\)" + ARROW, line)
        if call and alone and call.group(1) not in _defined(task) and _literal(call.group(3)) is not None:
            with contextlib.suppress(Exception):  # the values are not literals: no example
                count = len(ast.literal_eval("[%s]" % call.group(2)))
                if least <= count and (count <= most or entry.args.vararg):
                    found.append(_call(entry.name, [call.group(2)], _literal(call.group(3))))
    return found


def _call(name, values, expect):
    return {"code": "%s(%s)" % (name, ", ".join(values)), "expect": expect}


def _literal(text):
    """The longest start of the text that is one Python value, without a comma or full stop after it."""
    longest = None
    for end in range(1, len(text) + 1):
        part = text[:end].strip().rstrip(",.").strip()
        with contextlib.suppress(Exception):
            ast.literal_eval(part)
            longest = part
    return longest


def _docstring(task):
    return (re.findall(r'("""|\'\'\')(.*?)\1', task, re.S) or [("", "")])[-1][1]


def _defined(text):
    """The names a text defines or imports."""
    names = set(re.findall(r"^\s*(?:(?:async +)?def|class) +(\w+)", text, re.M))
    names.update(re.findall(r"^(\w+) *=(?!=)", text, re.M))
    for imported in re.findall(r"^\s*(?:from +\S+ +)?import +(\([^)]*\)|.+)", text, re.M):
        names.update(re.findall(r"(\w+)(?:\.\S+)?\s*(?:[,;#)]|$)", imported))
    return names
