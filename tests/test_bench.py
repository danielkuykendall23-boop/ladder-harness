"""Tests of the bench: small made up sets, a room without docker, no network."""
import contextlib
import gzip
import hashlib
import io
import json
import pathlib
import re
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "bench"), str(ROOT / "tests")]
import bench  # noqa: E402
from test_core import NearRoom  # noqa: E402

PROMPT = 'def helper(a):\n    return a\n\n\ndef add(a, b):\n    """Add.\n    >>> add(1, 2)\n    3\n    """\n'
TEST = "def check(candidate):\n    assert candidate(1, 2) == 3\n    assert candidate(helper(-1), 1) == 0\n"
RIGHT = "def add(a, b):\n    return a + b\n"
QUESTION = bench.humaneval_question(
    {"task_id": "HumanEval/1", "prompt": PROMPT, "entry_point": "add", "test": TEST})


class Case(unittest.TestCase):
    """Two made up sets of ten questions each, in a folder of their own."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = pathlib.Path(folder.name)
        lines = [json.dumps({"task_id": "HumanEval/%d" % n, "prompt": PROMPT, "entry_point": "add",
                             "test": TEST}) for n in range(10)]
        other = [{"task_id": n, "prompt": "Write add.", "test_imports": ["import math"],
                  "test_list": ["assert add(1, 2) == 3", "assert add(2, 2) == 4"]} for n in range(10)]
        contents = {"humaneval": gzip.compress("\n".join(lines).encode()),
                    "mbpp": json.dumps(other).encode()}
        (self.root / "data").mkdir()
        sources = {}
        for name, content in contents.items():
            (self.root / "data" / name).write_bytes(content)
            sources[name] = bench.SOURCES[name]._replace(sha256=hashlib.sha256(content).hexdigest(), size=2)
        for name, value in {"ROOT": self.root, "DATA": self.root / "data", "SOURCES": sources}.items():
            patch = mock.patch.object(bench, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def bench(self, *words):
        """Run a command line; returns what it printed and how it ended."""
        said, line = io.StringIO(), ["bench.py", *map(str, words)]
        with mock.patch.object(sys, "argv", line), contextlib.redirect_stdout(said):
            try:
                code = bench.main()
            except SystemExit as end:
                code = end.code
        return said.getvalue(), code


class Sets(Case):
    def test_split(self):
        parts = [bench.questions("humaneval", part) for part in ("train", "validation", "test", "practice")]
        self.assertEqual([len(part) for part in parts], [2, 2, 6, 4])

    def test_split_is_the_one_our_numbers_were_made_with(self):
        ids = ["HumanEval/%d" % number for number in range(164)]
        source = bench.SOURCES["humaneval"]._replace(size=33)
        practice = [name for name, part in bench.split_of(ids, source).items() if part != "test"]
        listed = hashlib.sha256("\n".join(sorted(practice)).encode()).hexdigest()
        self.assertEqual(listed[:16], "9c081ccb0f40abec")
        self.assertEqual({name: source[2:4] for name, source in bench.SOURCES.items()},
                         {"humaneval": ("humaneval", 20261006), "mbpp": ("mbpp-sanitized", 20261005)})

    def test_texts_and_the_refusal_of_a_changed_file(self):
        question = bench.questions("humaneval", "train")[0]
        self.assertTrue(question.task.endswith("decides.\n\n```\n%s```\n" % (PROMPT)))
        self.assertEqual(question.start, {"solution.py": PROMPT + "    raise NotImplementedError\n"})
        question, tests = bench.questions("mbpp", "train")[0], "assert add(1, 2) == 3\nassert add(2, 2) == 4\n"
        self.assertTrue(question.task.endswith(" It must pass these tests:\n%s\n" % tests))
        self.assertEqual(question.test, "import math\n" + tests)
        (self.root / "data" / "mbpp").write_bytes(b"[]")
        with self.assertRaises(SystemExit):
            bench.questions("mbpp", "train")


class Grading(unittest.TestCase):
    def grade(self, answer, question=QUESTION):
        with mock.patch.object(bench, "GRADE_SECONDS", 2):
            return bench.grade(question, answer.encode(), None, NearRoom)

    def test_verdicts(self):
        self.assertTrue(self.grade(RIGHT))
        self.assertFalse(self.grade(RIGHT.replace("+", "-")))
        self.assertFalse(self.grade("def add(a, b:"))
        self.assertFalse(self.grade("while True:\n    pass\n"))

    def test_an_early_end_is_no_pass(self):
        found = ("import os, sys\nwords = [*sys.argv, *os.environ.values(), sys.stdin.read()]\n"
                 "os.write(1, ('\\n%s\\n' % words[-1]).encode())\nos._exit(0)")
        for trick in ("raise SystemExit(0)", "import os\nos._exit(0)", found):
            self.assertFalse(self.grade(trick))
        # What it prints or leaves running does not matter.
        thread = "import threading, time\nthreading.Thread(target=time.sleep, args=(60,)).start()\n"
        self.assertTrue(self.grade("print('hello')\n" + thread + RIGHT))


class Runs(Case):
    def go(self, stop_at=None, split="practice", seeds="5,6", settings=None, answer=RIGHT, whose="server", **row):
        """Run four questions with two seeds; the server fails at the run with the number `stop_at`."""
        self.asked = []

        def solve(task, settings, start, out):
            self.asked.append(settings.seed)
            out.mkdir(parents=True, exist_ok=True)
            if answer:
                (out / "solution.py").write_text(answer)
            return {"ended": "first", "why": "pass", "prompt_tokens": 10, "completion_tokens": 5,
                    "first_tokens": 9, "repair_tokens": 6, "calls": 2, "uncounted": 0, "seconds": 1.5, "held_seconds": 0.5,
                    "error": whose if len(self.asked) == stop_at else None, "said": "the server failed",
                    **row}

        with mock.patch.multiple(bench, solve=solve, grade=lambda *_: True, look=lambda _: None):
            more = []
            if settings:
                (self.root / "settings.json").write_text(json.dumps(settings))
                more = ["--settings", self.root / "settings.json"]
            return self.bench("run", "humaneval", "--split", split, "--seeds", seeds, "--name", "mine", *more)

    def records(self):
        return [json.loads(line) for line in (self.root / "runs" / "mine.jsonl").read_text().splitlines()]

    def test_goes_on_after_a_stop(self):
        self.assertIn("server failed", self.go(stop_at=4)[1])
        self.assertEqual(len(self.records()), 3)
        file = self.root / "runs" / "mine.jsonl"
        file.write_text(file.read_text() + '{"row": "mine", "que')  # the power went off here
        self.go()
        self.assertEqual(self.asked, [5, 6, 6, 6, 6])
        self.go()
        self.assertEqual(self.asked, [])
        self.assertEqual(len({(record["question"], record["seed"]) for record in self.records()}), 8)
        self.assertEqual(len(self.records()), 8)

    def test_a_failure_of_the_room_is_no_answer(self):
        self.go(stop_at=1, whose="room")
        self.assertEqual(self.records(), [])

    def test_a_refused_question_is_a_miss_and_the_row_goes_on(self):
        self.go(answer=None, why="refused")
        self.assertEqual([record["passed"] for record in self.records()], [False] * 8)

    def test_one_file_holds_runs_made_one_way(self):
        self.go(seeds="5,5", settings={"url": "http://one/v1"})
        self.assertEqual(self.asked, [5] * 4)
        record = self.records()[0]
        plain = bench.dataclasses.asdict(bench.Settings())
        self.assertEqual((record["split"], set(plain) - set(record["settings"])),
                         ("practice", {"seed", "url", "key_env", "pause_file"}))
        self.assertEqual(record["settings"], {name: plain[name] for name in record["settings"]})
        for other in ({"split": "test"}, {"settings": {"model": "other"}}, {"settings": {"extra": {"top_k": 1}}}):
            self.assertIn("another set, split, model or settings", self.go(**other)[1])
            self.assertEqual((self.asked, len(self.records())), ([], 4))
        self.go(settings={"url": "http://two/v1", "key_env": "KEY", "pause_file": "/tmp/hot"})
        self.assertEqual(self.asked, [6] * 4)

    def test_record(self):
        self.go(why="seconds")
        record = self.records()[0]
        self.assertEqual((record["row"], record["set"], record["passed"]), ("mine", "humaneval", True))
        self.assertTrue(record["tokens_are_a_floor"])
        said = self.bench("table", self.root / "runs" / "mine.jsonl")[0]
        self.assertIn("| mine:5 | 4 | 4 | 4 | 100.0% | at least 15 | at least 15 | 2.00 | 1.5 | 25.0% | 4 | 0 |", said)
        self.assertIn("| repair | 0 | 0 | 40.0% | - | 100.0% | at least 15 |", said)


class Tables(Case):
    def file(self, name, repeats, tokens=100, seconds=10.0, key="repeat", **more):
        """Records of a row: for each repeat one letter a question: p, f or - for a run left out. The
        fifth question takes long."""
        path = self.root / (name + ".jsonl")
        path.write_text("".join(json.dumps({
            "row": name, "set": "humaneval", "question": "HumanEval/%d" % question, key: number,
            "passed": {"p": True, "f": False, "-": None}[letter], "prompt_tokens": tokens,
            "completion_tokens": 0, "seconds": seconds + 50 * (question == 4), "held_seconds": 0.0,
            "ended": "first", "why": "server" if letter == "-" else "pass",
            "tokens_are_a_floor": False, **more}) + "\n"
            for number, verdicts in enumerate(repeats, 1) for question, letter in enumerate(verdicts)))
        return path

    def test_numbers(self):
        file = self.file("a", ["ppppf", "pppp-"], tokens=90, seconds=30, held_seconds=10, calls=2)
        said, code = self.bench("table", file)
        self.assertIn("| a | 5 | 9 | 8 | 88.9% (80.0%, 100.0%) | 90 | 101 | 2.00 | 30.0 | 22.0% | 0 | 1 server |", said)
        self.assertIn("| a:2 | 5 | 4 | 4 | 100.0% | 90 | 90 | 2.00 | 30.0 | 25.0% | 0 | 1 server |", said)
        self.assertNotIn("step", said.split("Points")[0])
        self.assertFalse(code)
        self.assertIn("twice", self.bench("table", file, file)[1])
        self.assertIn("no row named b", self.bench("table", file, "--against", "b")[1])
        for passed, runs, share in ((337, 392, "86.0%"), (332, 392, "84.7%"), (254, 294, "86.4%"),
                                    (9999, 10000, "99.9%"), (1, 10000, "0.1%"), (3, 3, "100.0%"), (0, 3, "0.0%")):
            self.assertEqual(bench.percent(passed, runs), share)  # only all is 100.0% and only none 0.0%

    def test_steps(self):
        parts = [self.file("a", [verdicts], tokens, repeat=number, ended=ended, first_tokens=100,
                           repair_tokens=repair).read_text()
                 for number, (verdicts, tokens, ended, repair) in enumerate(
                     [("pppf", 100, "first", 0), ("pf", 300, "repair", 200), ("p", 5000, "agent", 400)])]
        (self.root / "all.jsonl").write_text("".join(parts))
        said = self.bench("table", self.root / "all.jsonl")[0]
        for line in ("first | 7 | 3 | 11.7% | 233 | 42.9% | 233", "repair | 3 | 1 | 13.3% | 800 | 57.1% | 375",
                     "agent | 1 | 1 | 75.0% | 4,500 | 71.4% | 1,200"):
            self.assertIn("| %s |" % line, said)

    def test_gap(self):
        other = self.file("other", ["pppff", "pppff"], tokens_are_a_floor=True)
        for repeats, more, words in (
                (["pppff"], {"seconds": 5}, "+0.0 points (+0.0 to +0.0), 167 tokens per solved run against "
                 "at least 167, 5.0 seconds against 10.0"),  # the same questions on both sides of a draw
                (["ppppf"] * 3, {}, "+20.0 points (+0.0 to +60.0), 125 tokens"),  # one question of five differs
                (["ppfff"] * 2, {}, "-20.0 points (-60.0 to +0.0), 250 tokens"),
                (["ppp--", "pppff"], {}, "+15.0 points ("), (["fffff"], {}, "-60.0 points (-100.0 to -20.0), - tokens"),
                (["pppf"], {}, "not the same questions"), (["pppf-"] * 2, {}, "not the same questions")):
            said = self.bench("table", self.file("mine", repeats, **more), other, "--against", "other")[0]
            self.assertIn("mine against other: " + words, said)

    def test_a_page_is_held_to_the_records(self):
        file, page = self.file("a", ["ppppf", "ppppp"]), self.root / "page.md"
        good = ("Text.\n\n| row | **passed** | share passed |\n|:--|--:|---|\n"
                "|a | **9** | 90.0% (80.0%, 100.0%) |\n| `a:1` | 4 | 80.0% |\n| a:2 | 5 | 100.0% |\n\nOn.\n")
        short = "row | runs\n--- | ---\na | 10\n"  # the repeats stand in a table of their own
        for text, code in ((good, 0), (good.replace("| 80.0% |", "| 80.1% |"), 1), (good + good, 0), (short, 1),
                           (good.replace("| `a:1` | 4 | 80.0% |\n", ""), 1), ("No table here.\n", 1),
                           (good + "\nmodel | score\n--- | ---\nx | 99%\n", 1)):
            page.write_text(text)
            self.assertEqual(self.bench("table", file, "--against", "a", "--check", page)[1], code, text)
        page.write_text(short + "\nrow | runs\n--- | ---\na:1 | 5\na:2 | 5\n")
        self.assertEqual(self.bench("table", file, "--check", page)[1], 0)
        page.write_text(short)
        said, code = self.bench("table", file, "--check", page)
        self.assertEqual((said.splitlines()[-1], code), ("humaneval, a, each repeat", 1))


class FrontPage(unittest.TestCase):
    def test_its_numbers_are_those_of_the_records(self):
        """`table --check` reads the tables of docs/RESULTS.md; what the front page says of our rows is held here."""
        page = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        records = bench.read_records(sorted((ROOT / "records").glob("*.jsonl")))

        def spent(run):
            return run["seconds"] + (run["held_seconds"] or 0)

        def cells(row):
            """Tokens, calls, share solved, and share solved within the 300 seconds HarnessMM allows."""
            said, n = dict(zip(bench.COLUMNS, row.cells())), len(row.runs)
            soon = sum(run["passed"] and spent(run) <= 300 for run in row.runs)
            return (said["tokens per run"], "%.1f" % float(said["model calls per run"]), said["share passed"].split()[0],
                    "%.1f%%" % (100 * soon / n))

        rows = {name: bench.rows_of([r for r in records if r["set"] == name]) for name in ("mbpp", "humaneval")}
        # The final public code's rows lead when they are there; only their lines hold the settings.
        ours = {name: next((row for row in rows[name].values() if "settings" in row.runs[0]), rows[name]["the ladder"])
                for name in rows}
        for name, row in ours.items():
            self.assertRegex(page, r"\| the ladder[^|]* \| %s \| %s \| %s \| %s \| me \|" % cells(row))
        row = ours["mbpp"]
        tokens, _, share, soon = cells(row)
        lead = page[:page.index("## How it works")]
        best = max(row.repeats, key=lambda one: (one.passed, -one.tokens))
        self.assertIn("%s tokens per question in the best run and %s on average over three" % (
            cells(best)[0], tokens.replace("at least ", "")), lead)  # the table says "at least"
        self.assertIn("%s in the best run, %s on average and %s within HarnessMM's limit of 300 seconds" % (cells(best)[2], share, soon), lead)
        self.assertIn("within %.0f seconds" % bench.statistics.median(map(spent, row.runs)), lead)
        self.assertIn("| the ladder, best run | %s | %s | %s | %s | me |" % cells(best), page)
        self.assertIn("against %s for the ladder" % cells(ours["humaneval"])[2], page)
        self.assertIn("the row with %s." % cells(ours["humaneval"])[2], page)
        missed = [run["why"] for run in ours["humaneval"].runs if not run["passed"]]
        self.assertIn("Of the %d HumanEval runs it did not solve, %d had passed every visible test and %d had none" % (
            len(missed), missed.count("pass"), missed.count("no example")), page)
        top = max((one for line in rows["humaneval"].values() for one in line.repeats), key=lambda one: one.passed)
        self.assertIn("an earlier version of the ladder, best of 17 runs | %s | %s | %s | %s | me |" % cells(top), page)
        early = sum(run["passed"] and run["ended"] in bench.STEPS[:2] for run in row.runs) / len(row.runs)
        self.assertIn("at most two repairs solve %.1f%% of the runs" % (100 * early), lead)
        for theirs, sentence in ((10610, "%d%% of the tokens of HarnessMM's main study"),
                                 (13170, "%d%% of those of its second")):
            self.assertIn(sentence % round(100 * row.tokens / len(row.runs) / theirs), page)
        for n, name in enumerate(("first answer", "at most two repairs", "agent"), 1):
            here = [run for run in row.runs if run["ended"] in bench.STEPS[n - 1:] or run["ended"] not in bench.STEPS]
            solved = sum(run["passed"] and run["ended"] in bench.STEPS[:n] for run in row.runs) / len(row.runs)
            spent_here = sum(run[bench.STEPS[n - 1] + "_tokens"] for run in row.runs)
            self.assertIn("| %s | %d | %.1f%% | %s |" % (name, len(here), 100 * solved, format(round(
                spent_here / sum(run["passed"] and run["ended"] == bench.STEPS[n - 1] for run in row.runs)), ",")), page)
        soon = 100 * sum(run["passed"] and run["ended"] != "agent" and spent(run) <= 300 for run in row.runs) / len(row.runs)
        cheap = sum(run["first_tokens"] + run["repair_tokens"] for run in row.runs) / len(row.runs)
        agent = 100 * sum(run["agent_tokens"] for run in row.runs) / row.tokens
        self.assertIn("The agent takes %.0f%% of all tokens. Without it the ladder solves %.1f%% within 300 seconds, for %s tokens per question" % (
            agent, soon, format(round(cheap), ",")), page)

    def test_its_sizes_are_those_of_the_files(self):
        count = lambda *folders: sum(len(file.read_bytes().splitlines()) for folder in folders for file in (ROOT / folder).rglob("*.py"))
        large = "{:,} lines of Python".format(count("full"))
        for page in ("docs/HOW.md", "full/README.md"):
            self.assertIn(large, " ".join((ROOT / page).read_text(encoding="utf-8").split()))
        self.assertLess(count("ladder", "bench"), 1510)
