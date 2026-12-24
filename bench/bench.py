"""HumanEval and MBPP: fetch them, run the ladder on them, count the results.

    python3 bench/bench.py get
    python3 bench/bench.py run humaneval --split practice --seeds 101,102 --name mine [--settings JSONFILE]
    python3 bench/bench.py table [FILE...] [--against ROW] [--check PAGE]

`run` writes runs/NAME.jsonl and goes on after a stop. `table` counts such files, by default records/. When
records are added, copy the tables it prints into the page; with --check it fails while one of them differs."""
import argparse
import collections
import dataclasses
import gzip
import hashlib
import itertools
import json
import math
import pathlib
import random
import re
import statistics
import sys
import urllib.request
import uuid

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "bench" / "data"
sys.path.insert(0, str(ROOT))
from ladder import command_line  # noqa: E402
from ladder.room import Room, scratch  # noqa: E402
from ladder.solve import Settings, look, own, solve  # noqa: E402

# Where a set comes from, its checksum, its split: salt, seed, and the size of train and of validation.
Source = collections.namedtuple("Source", "url sha256 salt seed size")
SOURCES = {
    "humaneval": Source(
        "https://raw.githubusercontent.com/openai/human-eval/master/data/HumanEval.jsonl.gz",
        "b796127e635a67f93fb35c04f4cb03cf06f38c8072ee7cee8833d7bee06979ef", "humaneval", 20261006, 33),
    "mbpp": Source(
        "https://raw.githubusercontent.com/google-research/google-research/master/mbpp/sanitized-mbpp.json",
        "ca95deaa9a01ef0a6f439f88bcf0dd3db3563d22f22aad6cae04ebb9a8d8c8e9", "mbpp-sanitized", 20261005, 85)}
# The task the model sees, the files an agent starts from, and the set's own test, which decides.
Question = collections.namedtuple("Question", "name task start test")
GRADE_SECONDS = 20


def get():
    DATA.mkdir(exist_ok=True)
    for name, source in SOURCES.items():
        with urllib.request.urlopen(source.url, timeout=60) as answer:
            (DATA / name).write_bytes(answer.read())
        print("%s: %d questions, checksum right" % (name, len(entries(name))))


def entries(name):
    content = (DATA / name).read_bytes()
    if hashlib.sha256(content).hexdigest() != SOURCES[name].sha256:
        sys.exit("%s is not the file these numbers were made with" % (DATA / name))
    if name == "mbpp":
        return json.loads(content)
    return [json.loads(line) for line in gzip.decompress(content).splitlines()]


def questions(name, split):
    part = split_of([str(entry["task_id"]) for entry in entries(name)], SOURCES[name])
    wanted = ("train", "validation") if split == "practice" else (split,)
    read = mbpp_question if name == "mbpp" else humaneval_question
    return [read(entry) for entry in entries(name) if part[str(entry["task_id"])] in wanted]


def split_of(ids, source):
    """The part of each question: checksums order the ids, the order is cut in three. HarnessMM's method."""
    ranked = sorted(ids, key=lambda name: hashlib.sha256(
        ("%s\0%d\0%s" % (source.salt, source.seed, name)).encode()).digest())
    parts = ["train"] * source.size + ["validation"] * source.size + ["test"] * (len(ids) - 2 * source.size)
    return dict(zip(ranked, parts))


def humaneval_question(entry):
    prompt, function = entry["prompt"], entry["entry_point"]
    task = "Write the function below in `solution.py`. Its docstring is the contract. A hidden test decides."
    task += "\n\n```\n%s```\n" % (prompt if prompt.endswith("\n") else prompt + "\n")
    body = prompt[prompt.rindex("def %s(" % function):]
    indent = re.search(r":[ \t]*\n(?:[ \t]*\n)*([ \t]*)\S", body).group(1)
    return Question(entry["task_id"], task, {"solution.py": prompt + indent + "raise NotImplementedError\n"},
                    "%s\n%s\nimport solution\ncheck(solution.%s)" % (prompt, entry["test"], function))


def mbpp_question(entry):
    """In HarnessMM's form: the model sees every test, and the same tests decide."""
    tests = "\n".join(entry["test_list"]) + "\n"
    task = "%s\n\nWrite it in `solution.py`. It must pass these tests:\n%s\n" % (entry["prompt"], tests)
    start = {"solution.py": "# Write the solution in this file.\n"}
    return Question("MBPP/%d" % entry["task_id"], task, start, "\n".join([*entry["test_imports"], tests]))


def grade(question, answer, settings, room=Room):
    """Whether the answer passes the set's own test, in a locked room. The token shows that the test ran to its end."""
    token = uuid.uuid4().hex
    with scratch() as folder:
        (folder / "solution.py").write_bytes(answer)
        with room(settings, [(folder, "/w", False)]) as locked:
            ran = locked.run(["python3", "-I", "-B", "/inside.py", "grade"], GRADE_SECONDS,
                             stdin=json.dumps(question.test) + "\n" + token)
    return ran.code == 0 and ran.output.endswith("\n" + token + "\n")


def run(given):
    folder = ROOT / "runs" / given.name
    folder.mkdir(parents=True, exist_ok=True)
    settings = Settings(**json.loads(pathlib.Path(given.settings).read_text()) if given.settings else {})
    told = {name: value for name, value in dataclasses.asdict(settings).items()
            if name not in ("seed", "url", "key_env", "pause_file")}
    made = {"row": given.name, "set": given.questions, "split": given.split, "settings": told}
    with open(str(folder) + ".jsonl", "a+b", buffering=0) as file:
        own(file)
        done = finished(file, made)
        wanted = itertools.product(given.seeds, questions(given.questions, given.split))
        left = [(seed, question) for seed, question in wanted if (question.name, seed) not in done]
        if left:
            look(settings)
        for seed, question in left:
            out = folder / ("%s-%d" % (question.name.replace("/", "-"), seed))
            record = {**made, **one_run(question, dataclasses.replace(settings, seed=seed), out)}
            file.write(json.dumps(record).encode() + b"\n")
            print(question.name, "seed", seed, "passed" if record["passed"] else "failed", flush=True)


def finished(file, made):
    """The runs a file holds, all `made` the same way. A last line that a stop left half written is cut off."""
    file.seek(0)
    whole = file.read().rpartition(b"\n")[0].splitlines(keepends=True)
    file.truncate(sum(map(len, whole)) + bool(whole))
    records = [json.loads(line) for line in whole]
    if any({name: record.get(name) for name in made} != made for record in records):
        sys.exit("%s holds runs of another set, split, model or settings; give this one another name" % file.name)
    return {(record["question"], record["seed"]) for record in records}


def one_run(question, settings, out):
    """One run as a record; nothing is recorded when the server or the room fails."""
    row, answer = solve(question.task, settings, question.start, out), out / "solution.py"
    if row["error"]:
        sys.exit("%s\nall that was said: %s/talk.jsonl; the same command goes on here" % (row["said"], out))
    passed = answer.exists() and grade(question, answer.read_bytes(), settings)
    floor = row["uncounted"] > 0 or row["why"] == "seconds"  # what the clock ended was never counted
    kept = ("prompt_tokens", "completion_tokens", "first_tokens", "repair_tokens", "calls", "seconds",
            "held_seconds", "ended", "why")
    return {"question": question.name, "seed": settings.seed, "passed": passed,
            **{key: row[key] for key in kept}, "tokens_are_a_floor": floor}


COLUMNS = ["row", "questions", "runs", "passed", "share passed", "tokens per run", "tokens per solved run",
           "model calls per run", "median seconds", "time held", "cut by time", "left out"]
STEPS = ["first", "repair", "agent"]  # as `ended` names them
STEP_COLUMNS = ["step", "runs that reach it", "solved there", "share of all tokens",
                "tokens there per run it solves", "solved so far", "tokens per solved run so far"]
RULE = """
Points: the difference between the shares passed, and where it lies in 95 of 100 draws when the questions are
drawn again, each with all its runs. A range that holds 0 means that these runs cannot tell the two apart, not
that they are equal. Tokens per solved run: those of all runs over the runs that passed. A step's tokens are
those of all runs that got there. Seconds leave out the time the machine was held to cool. "At least": a part
was never reported or measured. Left out: runs the machine itself ended."""
DRAWS = 4000


def table(given):
    records = read_records(given.files or sorted((ROOT / "records").glob("*.jsonl")))
    if given.against and given.against not in {record["row"] for record in records}:
        sys.exit("there is no row named " + given.against)
    tables = []
    for name in sorted({record["set"] for record in records}):
        in_set = [record for record in records if record["set"] == name]
        rows = rows_of(in_set)
        other = rows.get(given.against)
        lines = [line.cells() for row in rows.values() for line in [row] + row.repeats * (row is other)]
        gaps = [gap(row, other) for row in rows.values() if other and row is not other]
        tables.append((name + ", all repeats", COLUMNS, lines, gaps))
        for row in rows.values():
            title = "%s, %s, " % (name, row.label)
            if row.label != given.against and len(row.repeats) > 1:
                tables.append((title + "each repeat", COLUMNS, [line.cells() for line in row.repeats], []))
            if all("first_tokens" in run for run in row.runs):
                tables.append((title + "step by step", STEP_COLUMNS, row.steps(), []))
    for title, columns, lines, gaps in tables:
        print("\n%s\n" % title)
        for line in [columns, ["---"] * len(columns), *lines]:
            print("| %s |" % " | ".join(line))
        print("".join("\n%s\n" % line for line in gaps), end="")
    print(RULE)
    return check(given.check, tables) if given.check else 0


def read_records(files):
    records = [json.loads(line) for file in files for line in pathlib.Path(file).read_text().splitlines()]
    for record in records:  # a row is repeated by seed or, where a harness takes none, by number
        record["row:repeat"] = "%s:%d" % (record["row"], record["seed" if "seed" in record else "repeat"])
        record["tokens"] = (record["prompt_tokens"] or 0) + (record["completion_tokens"] or 0)
        if "first_tokens" in record:
            record["agent_tokens"] = record["tokens"] - record["first_tokens"] - record["repair_tokens"]
    counted = [(r["set"], r["row:repeat"], r["question"]) for r in records if r["passed"] is not None]
    if not records or len(set(counted)) < len(counted):
        sys.exit("a run is there twice" if records else "there are no records")
    return records


def rows_of(records):
    return {label: Row(label, [record for record in records if record["row"] == label])
            for label in dict.fromkeys(record["row"] for record in records)}


class Row:
    """The numbers of a row of the table, or of one repeat of it."""

    def __init__(self, label, records):
        self.label, self.records = label, records
        self.runs = [record for record in records if record["passed"] is not None]
        self.questions = {record["question"]: [0, 0] for record in records}  # runs passed, runs
        for run in self.runs:
            self.questions[run["question"]][0] += run["passed"]
            self.questions[run["question"]][1] += 1
        self.passed = sum(run["passed"] for run in self.runs)
        self.tokens = sum(run["tokens"] for run in self.runs)
        names = sorted({record["row:repeat"] for record in records} - {label})
        self.repeats = [Row(name, [run for run in records if run["row:repeat"] == name]) for name in names]

    def cells(self):
        held = sum(run["held_seconds"] or 0 for run in self.runs)
        clock = sum(run["seconds"] for run in self.runs) + held
        calls = [run.get("calls") for run in self.runs]
        left_out = collections.Counter(r["why"] for r in self.records if r["passed"] is None)
        shares = ", ".join(percent(repeat.passed, len(repeat.runs)) for repeat in self.repeats)
        return [self.label, str(len(self.questions)), str(len(self.runs)), str(self.passed),
                percent(self.passed, len(self.runs)) + (" (%s)" % shares if shares else ""),
                self.price(self.tokens, len(self.runs)), self.price(self.tokens, self.passed),
                "%.2f" % statistics.mean(calls) if calls and None not in calls else "-",
                "%.1f" % statistics.median([run["seconds"] for run in self.runs] or [math.inf]),
                "at least " * any(run["held_seconds"] is None for run in self.runs) + percent(held, clock),
                str(sum(run["why"] == "seconds" for run in self.runs)),
                ", ".join("%d %s" % (n, why) for why, n in sorted(left_out.items())) or "0"]

    def steps(self):
        """A line for each step: what it took and gave, then what the ladder gives when it ends there."""
        lines, spent, solved = [], 0, 0
        for number, step in enumerate(STEPS):
            reached = sum(run["ended"] in STEPS[number:] for run in self.runs)
            there = sum(run["passed"] for run in self.runs if run["ended"] == step)
            tokens = sum(run[step + "_tokens"] for run in self.runs)
            spent, solved = spent + tokens, solved + there
            lines.append([step, str(reached), str(there), percent(tokens, self.tokens), self.price(tokens, there),
                          percent(solved, len(self.runs)), self.price(spent, solved)])
        return lines

    def price(self, tokens, runs):
        floor = any(run["tokens_are_a_floor"] for run in self.runs)
        return "at least " * floor + "{:,.0f}".format(tokens / runs) if runs else "-"


def percent(part, whole):
    """Rounded to one decimal, but never to all or to nothing."""
    share = 100.0 * part / whole if whole else 0.0
    return "%.1f%%" % (min(max(share, 0.1), 99.9) if 0 < part < whole else share)


def gap(row, other):
    """A row against another, in numbers. Both sides of a draw get the same questions: some are hard for both."""
    title = "%s against %s: " % (row.label, other.label)
    names, theirs = [sorted(name for name, (_, runs) in side.questions.items() if runs) for side in (row, other)]
    if names != theirs or not names:
        return title + "not the same questions"

    def points(names):
        passed, runs = zip(*[map(sum, zip(*[side.questions[name] for name in names])) for side in (row, other)])
        return 100.0 * (passed[0] / runs[0] - passed[1] / runs[1])

    chance = random.Random(0)
    draws = sorted(points(chance.choices(names, k=len(names))) for _ in range(DRAWS))
    mine, theirs = [dict(zip(COLUMNS, side.cells())) for side in (row, other)]
    spent, clock = "tokens per solved run", "median seconds"
    return title + "%+.1f points (%+.1f to %+.1f), %s tokens per solved run against %s, %s seconds against %s" % (
        points(names), draws[DRAWS // 40], draws[-DRAWS // 40], mine[spent], theirs[spent], mine[clock], theirs[clock])


def check(page, tables):
    """Compare each table of a page with the computed ones. A page may leave out columns, never a line or a table."""
    lines, wrong, seen = pathlib.Path(page).read_text(encoding="utf-8").splitlines(), 0, set()
    for number, line in enumerate(lines):
        if number == 0 or not {"|", "-"} <= set(line) <= set("|-: >"):
            continue  # not the line between a table's head and its body
        below = itertools.takewhile(lambda row: "|" in row, lines[number + 1:])
        head, *body = [[cell.strip(" *`") for cell in row.strip(" >|").split("|")]
                       for row in [lines[number - 1], *below]]
        right = {title: [[row[columns.index(name)] for name in head] for row in rows]
                 for title, columns, rows, _ in tables if {columns[0]} <= set(head) <= set(columns)}
        seen |= {title for title in right if right[title] == body}
        if body not in right.values():
            wrong += 1
            print("%s, line %d: not as in the records:" % (page, number),
                  [row for row in body if not any(row in rows for rows in right.values())] or "a line is missing")
    missing = [title for title, *_ in tables if title not in seen]
    print("%s: %d tables wrong, %d missing" % (page, wrong, len(missing)), *missing, sep="\n")
    return 1 if wrong or missing else 0


def main():
    parser = argparse.ArgumentParser(usage=__doc__)
    commands = parser.add_subparsers(prog="bench.py", dest="command", required=True)
    commands.add_parser("get", help="fetch the two sets")
    runs = commands.add_parser("run", help="run each question once with each seed")
    runs.add_argument("questions", choices=SOURCES)
    runs.add_argument("--split", choices=["train", "validation", "practice", "test"], required=True)
    runs.add_argument("--seeds", type=lambda text: list(dict.fromkeys(map(int, text.split(",")))), required=True)
    runs.add_argument("--name", required=True, help="of the row, and of its file in runs/")
    runs.add_argument("--settings", metavar="FILE")
    tables = commands.add_parser("table", help="count runs")
    tables.add_argument("files", nargs="*")
    tables.add_argument("--against", metavar="ROW", help="compare the other rows with it")
    tables.add_argument("--check", metavar="PAGE", help="fail when a table of this page differs")
    given = parser.parse_args()
    return {"get": lambda _: get(), "run": run, "table": table}[given.command](given)


if __name__ == "__main__":
    command_line(main)
