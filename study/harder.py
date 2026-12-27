"""Do the solved files of `worth.py again` do more than fit the shown tests? MBPP has no harder tests for these questions, so they are made here, the way EvalPlus makes its own:
the inputs of the shown tests are changed a little (numbers by one or doubled, texts and lists with one thing dropped, doubled, swapped or none left), and the question's own
reference answer says what should come out. An input on which the reference fails, takes over two seconds or gives something else the second time is left out.
Nobody checked these references by hand, and a changed input can be one that the question never meant. So the shares are for comparing ways with each other, they are no scores.
    harder.py try ROWS OUT [--only N]     for every question of ROWS its inputs, and for every solved way of it the number of inputs it agrees on
    harder.py read OUT                    the share of files of each way that agree on every input, and the ways side by side on the questions that both solved
Beside it: worth.py, mbpp-all.jsonl, settings.json. Files run in the locked room of the program, without a network."""
import argparse, ast, copy, json, math, pathlib, random, uuid  # noqa: E401

import worth  # noqa: E402  (it puts the program on the path)
from ladder.room import Room, scratch
from ladder.solve import Settings

HERE, MOST, WAYS = pathlib.Path(__file__).resolve().parent, 50, ("fresh", "climb", "agent")
RUNNER = r'''
import copy, importlib.util, io, json, math, contextlib, signal, sys
token, name, times = sys.argv[1], sys.argv[2], int(sys.argv[4])
def plain(x):
    if isinstance(x, bool): return ["n", int(x)]
    if isinstance(x, int): return ["n", x]
    if isinstance(x, float): return ["n", "nan" if x != x else x if x in (math.inf, -math.inf) else int(x) if x == int(x) else float("%.6g" % x)]
    if isinstance(x, str): return ["s", x]
    if x is None: return ["0"]
    if isinstance(x, (list, tuple)): return ["l" if isinstance(x, list) else "t", [plain(y) for y in x]]
    if isinstance(x, (set, frozenset)): return ["e", sorted((plain(y) for y in x), key=json.dumps)]
    if isinstance(x, dict): return ["d", sorted(([plain(k), plain(v)] for k, v in x.items()), key=json.dumps)]
    return ["other"]
def late(*_): raise TimeoutError
signal.signal(signal.SIGALRM, late); out = []
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    try:
        signal.alarm(10); spec = importlib.util.spec_from_file_location("solution", sys.argv[3]); module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module); function = getattr(module, name)
        for args in map(eval, json.load(open("/w/inputs.json"))):
            said = []
            for _ in range(times):
                try: signal.alarm(2); said.append(plain(function(*copy.deepcopy(args))))
                except BaseException as fault: said.append(["fault", type(fault).__name__])
                finally: signal.alarm(0)
            out.append(said)
    except BaseException as fault: out = repr(fault)
print("\n" + token + json.dumps(out), flush=True)
'''


def calls(entry):
    """The name that the shown tests call and the inputs they give it, when each is `assert name(plain values) == something`."""
    names, inputs = set(), []
    for test in entry["test_list"]:
        node = ast.parse(test.strip()).body[0].test; call = node.left if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], ast.Eq) else None
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and not call.keywords):
            return None, []
        try:
            inputs.append(tuple(ast.literal_eval(arg) for arg in call.args))
        except ValueError:
            return None, []
        names.add(call.func.id)
    return (names.pop(), inputs) if len(names) == 1 else (None, [])


def changed(value, dice):
    """One small change of a value that keeps its kind."""
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return dice.choice([value + 1, value - 1, value * 2, 0, value + 10])
    if isinstance(value, float):
        return dice.choice([value + 1, value / 2, value * 2])
    if isinstance(value, str):
        at = dice.randrange(len(value)) if value else 0
        return dice.choice([value[:at] + value[at + 1:], value[:at] + value[at:at + 1] * 2 + value[at + 1:], value[::-1], value + value[:1], value.swapcase()])
    if isinstance(value, (list, tuple)):
        some = list(value); at = dice.randrange(len(some)) if some else 0; way = dice.randrange(5) if some else 9
        if way == 0:
            del some[at]
        elif way == 1:
            some.insert(at, copy.deepcopy(some[at]))
        elif way == 2:
            dice.shuffle(some)
        elif way in (3, 4):
            some[at] = changed(some[at], dice)
        return type(value)(some)
    if isinstance(value, dict) and value:
        some = dict(value); key = dice.choice(list(some)); some[key] = changed(some[key], dice); return some
    if isinstance(value, (set, frozenset)) and value:
        return type(value)(changed(list(value), dice))
    return value


def inputs(entry):
    """The name, and up to MOST inputs near those of the shown tests, always the same ones for a question."""
    name, given = calls(entry); dice = random.Random(entry["task_id"]); seen = {repr(args) for args in given}; made = []
    for _ in range(40 * MOST if name else 0):
        args = list(dice.choice(given))
        for _ in range(dice.choice([1, 1, 2])):
            at = dice.randrange(len(args)) if args else 0
            if args:
                args[at] = changed(args[at], dice)
        if repr(tuple(args)) not in seen and len(made) < MOST:
            seen.add(repr(tuple(args))); made.append(repr(tuple(args)))
    return name, made


def tried(name, made, files, settings):
    """What every file gives on every input, in one room; the first file is the reference and runs twice."""
    with scratch() as folder:
        (folder / "inputs.json").write_text(json.dumps(made)); (folder / "runner.py").write_text(RUNNER)
        for number, text in enumerate(files):
            (folder / ("f%d.py" % number)).write_text(text)
        out = []
        with Room(settings, [(folder, "/w", False)], processes=64, megabytes=1024) as room:
            for number in range(len(files)):
                token = uuid.uuid4().hex; ran = room.run(["python3", "-I", "-B", "/w/runner.py", token, name, "/w/f%d.py" % number, "1" if number else "2"], 240)
                lines = [line for line in ran.output.splitlines() if line.startswith(token)]; got = json.loads(lines[-1][len(token):]) if lines else "nothing"; out.append(got if isinstance(got, list) else None)
        return out


def lay(given):
    settings = Settings(**json.loads((HERE / "settings.json").read_text())); by = {worth.asked(e).name: e for e in worth.wanted()}; done = {json.loads(line)["question"] for line in open(given.out)} if pathlib.Path(given.out).exists() else set()
    with open(given.out, "a", encoding="utf-8") as rows:
        for row in [r for r in map(json.loads, open(given.rows)) if r["question"] not in done][:given.only]:
            entry = by[row["question"]]; name, made = inputs(entry); ways = [w for w in WAYS if row.get(w, {}).get("passed") and row[w].get("file")]; line = {"question": row["question"], "was": row["was"], "inputs": 0, "agrees": {}}
            if name and made and ways:
                first, *others = tried(name, made, [entry["code"], *(row[w]["file"] for w in ways)], settings)
                good = [i for i, said in enumerate(first or []) if said[0] == said[1] and said[0][0] not in ("fault", "other")]; line.update(inputs=len(good), agrees={w: sum(bool(o) and o[i][0] == first[i][0] for i in good) for w, o in zip(ways, others)})
            rows.write(json.dumps(line) + "\n"); rows.flush(); print(line, flush=True)


def read(given):
    rows = [r for r in map(json.loads, open(given.out)) if r["inputs"] >= 10]; print(len(rows), "questions with ten inputs or more")
    whole = lambda r, w: r["agrees"][w] == r["inputs"]
    for w in WAYS:
        some = [r for r in rows if w in r["agrees"]]; print(w, "solved", len(some), "agree on every input", sum(whole(r, w) for r in some), "or %.0f percent" % (100 * sum(whole(r, w) for r in some) / max(1, len(some))))
    for a, b in (("fresh", "climb"), ("agent", "fresh"), ("agent", "climb")):
        both = [r for r in rows if a in r["agrees"] and b in r["agrees"]]; x, y = sum(whole(r, a) and not whole(r, b) for r in both), sum(whole(r, b) and not whole(r, a) for r in both)
        print("%s and %s both solved %d: only the first agrees on %d, only the second on %d, p = %.3g" % (a, b, len(both), x, y, min(1, 2 * sum(math.comb(x + y, i) for i in range(min(x, y) + 1)) / 2 ** (x + y))))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("try"); p.add_argument("rows"); p.add_argument("out"); p.add_argument("--only", type=int)
    p = sub.add_parser("read"); p.add_argument("out")
    given = parser.parse_args(); (read if given.command == "read" else lay)(given)


if __name__ == "__main__":
    main()
