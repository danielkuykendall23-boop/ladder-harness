"""The rules of the ladder and the agent, with a stand in for the model and one for the room. No docker, no
network but this machine's own. `python3 -m unittest discover tests`"""
import contextlib
import http.server
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ladder import Fault, __main__, agent, examples, ladder, model, room  # noqa: E402
from ladder.solve import Settings, look, own, solve  # noqa: E402

ADD = 'Write it.\n\n```\ndef add(a, b):\n    """Add.\n    >>> add(1, 2)\n    3\n    """\n```\n'
SILENT = 'Write it.\n\n```\ndef add(a, b):\n    """Add two numbers."""\n```\n'
RIGHT = "```python\ndef add(a, b):\n    return a + b\n```"
WRONG = "```python\ndef add(a, b):\n    return a - b\n```"


def reply(text="", command=None, finish="stop", tokens=(10, 5), calls=None):
    message = {"role": "assistant", "content": text}
    if command is not None:
        calls = [call(json.dumps({"command": command}))]
    if calls:
        message["tool_calls"] = calls
    usage = dict(zip(("prompt_tokens", "completion_tokens"), tokens))
    return json.dumps({"choices": [{"message": message, "finish_reason": finish}], "usage": usage})


def call(arguments, name="shell"):
    return {"id": "c1", "type": "function", "function": {"name": name, "arguments": arguments}}


class Scripted(model.Model):
    """Gives its replies one after the other and keeps the requests."""

    def __init__(self, settings, replies):
        super().__init__(settings)
        self.replies, self.bodies = list(replies), []

    def post(self, body, seconds):
        self.bodies.append(json.loads(json.dumps(body)))
        given = self.replies.pop(0)
        return given if isinstance(given, tuple) else (200, given)


class NearRoom(room.Room):
    """Runs the commands of these tests on this machine, with the room's folders found where they really
    are."""

    def __enter__(self):
        places = {there: here for here, there, _ in self.mounts}
        self.folder, self.work = str(places.get("/w", "")), places.get(agent.WORK)
        self.program = tempfile.NamedTemporaryFile("w", suffix=".py")
        self.program.write(pathlib.Path(room.INSIDE).read_text().replace("/w/", self.folder + "/"))
        self.program.flush()
        link = pathlib.Path(self.folder, "solution.py")
        if self.work and self.folder and link.is_symlink():
            link.unlink()
            link.symlink_to(self.work / "solution.py")
        return self

    def __exit__(self, *_):
        self.program.close()

    def run(self, argv, seconds, cwd="/", stdin=None):
        here = {"python3": sys.executable, "/inside.py": self.program.name}
        words = ["python3", "/inside.py", "run", str(seconds), *argv]
        ran = subprocess.run([here.get(word, word) for word in words], capture_output=True,
                             cwd=self.work or "/", input=(stdin or "").encode())
        end = ran.stderr.decode().split()[-1]
        return room.Ran(-9 if end == "late" else int(end), ran.stdout.decode(), end == "late")


class Case(unittest.TestCase):
    def solve(self, task, replies, start=None, **settings):
        with tempfile.TemporaryDirectory() as out:
            settings = Settings(**settings)
            self.model = Scripted(settings, replies)
            row = solve(task, settings, start, out, self.model, NearRoom)
            answer = pathlib.Path(out, "solution.py")
            self.answer = answer.read_text() if answer.exists() else None
        self.said = [body["messages"][-1]["content"] for body in self.model.bodies]
        return row

    def agent(self, replies, **settings):
        """The agent alone: the ladder gives up at its first wrong answer."""
        row = self.solve(ADD, [reply(WRONG), *replies], repairs=0, **settings)
        self.said = self.said[1:]
        return row


class Reading(unittest.TestCase):
    def shown(self, docstring, head="def f(a, b):"):
        found = examples.shown('%s\n    """%s\n    """\n' % (head, docstring))
        return [(example["code"], example["expect"]) for example in found]

    def test_the_forms(self):
        found = examples.shown("Do it.\nassert f(1) == 2\n")
        self.assertEqual(found, [{"code": "assert f(1) == 2", "expect": None}])
        self.assertEqual(self.shown("\n    Input: 4\n    Output: 5", "def f(a):"), [("f(4)", "5")])
        arrows = ["\n    f(1, 2) %s 3" % arrow for arrow in ("==", "=>", "==>", "➞", "→", "->", "returns")]
        for docstring in (*arrows, "\n    >>> f(1, 2)\n    3", "\n    g(1, 2) ==> 3",
                          "For b = 2 and a = 1, the output should be 3.",
                          "\n    Input:\n    a = 1\n    b : 2\n    Output: 3"):
            self.assertEqual(self.shown(docstring), [("f(1, 2)", "3")], docstring)
        for docstring in ("\n    >>> f(1, 2)\n    is three", "\n    g(1) ==> 3",
                          "\n    a = 1\n    so:\n    b = 2\n    Output: 3"):
            self.assertEqual(self.shown(docstring), [], docstring)

    def test_an_example_no_answer_can_hold_is_left_out(self):
        docstring = "\n    >>> f(unknown, 2)\n    3\n    >>> f(1, 2)\n    3"
        self.assertEqual(self.shown(docstring), [("f(1, 2)", "3")])
        task = "assert f(x) == 1\nassert [f(n) for n in (1, 2)] == [1, 2]\n"
        self.assertEqual(len(examples.shown(task)), 1)

    def test_sys_is_a_name_like_any_other(self):
        reads_sys = "\n    >>> f(sys.maxsize, 2)\n    3"
        self.assertEqual(self.shown(reads_sys), [])
        self.assertEqual(self.shown(reads_sys, "import sys\ndef f(a, b):"), [("f(sys.maxsize, 2)", "3")])
        self.assertEqual(self.shown("\n    >>> f(math.pi, 2)\n    3"), [("f(math.pi, 2)", "3")])

    def test_names(self):
        self.assertEqual(examples.needed(ADD), ["add"])
        self.assertEqual(examples.needed("assert outer(inner(len([1]))) == math.pi\n"), ["inner", "outer"])
        self.assertEqual(examples.needed("Say hello.\n"), [])


class Ladder(Case):
    def test_the_right_block(self):
        long = "```python\nimport os\n# only a use of it, and a long one\nprint(add(1, 2))\n```"
        wrong, right = WRONG[10:-3], RIGHT[10:-3]
        self.assertEqual(ladder.candidates(long + "\n" + RIGHT, ["add"], [1]), [right])
        self.assertEqual(ladder.candidates(WRONG + "\n" + RIGHT, ["add"], [1]), [wrong, right])
        self.assertEqual(ladder.candidates(WRONG + "\n" + RIGHT, ["add"], []), [wrong])
        self.assertEqual(ladder.candidates(RIGHT[:-3], ["add"], [1]), [right])
        self.assertEqual(ladder.candidates("no code", ["add"], [1]), ["no code"])

    def test_given_functions_are_put_back(self):
        task = "```\ndef helper(x):\n    return x\n\ndef todo(x):\n    \"\"\"Do.\"\"\"\n```"
        answer = "def todo(x):\n    return helper(x)\n"
        self.assertEqual(ladder.with_given(task, answer), "def helper(x):\n    return x\n\n\n" + answer)

    def test_first_answer(self):
        row = self.solve(ADD, [reply(RIGHT)], seed=7)
        self.assertEqual((row["ended"], row["checks"], row["calls"]), ("first", ["pass"], 1))
        spent = [row[name + "_tokens"] for name in ("prompt", "completion", "first", "repair", "agent")]
        self.assertEqual((spent, row["uncounted"]), ([10, 5, 15, 0, 0], 0))
        self.assertEqual(self.answer, RIGHT[10:-3])
        self.assertEqual(self.model.bodies[0], {
            "model": Settings.model, "max_tokens": 8000, "seed": 7, **Settings().extra,
            "messages": [{"role": "system", "content": ladder.SYSTEM}, {"role": "user", "content": ADD}]})

    def test_repair_is_told_the_example(self):
        row = self.solve(ADD, [reply(WRONG), reply(RIGHT)])
        self.assertEqual((row["ended"], row["checks"]), ("repair", ["fail", "pass"]))
        self.assertIn("Example:\nadd(1, 2)\nExpected: 3\nActual: -1\n\nReply with the", self.said[1])
        self.assertEqual(self.model.bodies[1]["messages"][2]["content"], WRONG)
        self.solve(ADD, [reply(WRONG.replace("a - b", "'x' * 700")), reply(RIGHT)])
        self.assertIn("Actual: '" + "x" * 599 + "\n\nReply", self.said[1])

    def test_an_answer_over_1_mb_is_none(self):
        self.solve(ADD, [reply(RIGHT[:-3] + "# " + "x" * ladder.LARGEST + "\n```"), reply(RIGHT)])
        self.assertIn("name 'add' is not defined", self.said[1])

    def test_a_result_the_answer_makes_up_is_none(self):
        for lie in ("{}", "[" * 100000):
            liar = mock.Mock(run=lambda *_, stdin: room.Ran(0, stdin + lie + "\n", False))
            self.assertEqual(ladder.check(liar, [], []).verdict, "error")

    def test_a_refusal_ends_the_run_as_a_miss(self):
        for replies, ended, checks in (([], "first", ["refused"]), ([reply(WRONG)], "repair", ["fail", "refused"])):
            with contextlib.redirect_stderr(io.StringIO()) as said:
                row = self.solve(ADD, [*replies, (400, "the talk is too long")])
            self.assertEqual((row["ended"], row["checks"], row["why"], row["error"]), (ended, checks, "refused", None))
            self.assertEqual((self.answer, row["calls"]), (None, len(replies)))
            self.assertIn("400: the talk is too long", said.getvalue())

    def test_two_repairs_then_a_fresh_agent(self):
        row = self.solve(ADD, [reply(WRONG)] * 3 + [reply("DONE")], {"solution.py": "x = 1\n"})
        self.assertEqual((row["ended"], row["why"], row["checks"]), ("agent", "done", ["fail"] * 3))
        self.assertEqual((row["first_tokens"], row["repair_tokens"], row["agent_tokens"]), (15, 30, 15))
        body = self.model.bodies[3]
        self.assertEqual([message["content"] for message in body["messages"]], [agent.SYSTEM, ADD + agent.WHERE])
        self.assertEqual((body["tools"], self.answer), (agent.TOOLS, "x = 1\n"))
        self.solve("In solution.py. " + ADD, [reply(WRONG), reply("DONE")], repairs=0)
        self.assertEqual(self.said[1], "In solution.py. " + ADD)

    def test_without_an_example_it_thinks_and_loads(self):
        row = self.solve(SILENT, [reply("so </think>" + RIGHT)])
        self.assertEqual((row["ended"], row["why"]), ("first", "no example"))
        self.assertEqual(self.model.bodies[0]["max_tokens"], 2500)
        self.assertEqual(self.model.bodies[0]["chat_template_kwargs"], {"enable_thinking": True})
        for lost in (reply(RIGHT, finish="length"), reply("no code")):
            row = self.solve(SILENT, [lost, reply(RIGHT)])
            self.assertEqual((row["calls"], row["first_tokens"]), (2, 30))
            self.assertEqual(self.model.bodies[1]["chat_template_kwargs"], {"enable_thinking": False})
        other = reply(RIGHT.replace("add", "sub"))
        self.solve(SILENT, [other, other, reply(RIGHT)])
        self.assertIn("did not load or run:\nthe file does not define add\n", self.said[2])

    def test_sampling_goes_into_every_request_and_thinking_may_have_its_own(self):
        off, on = [{"chat_template_kwargs": {"enable_thinking": thinks}} for thinks in (False, True)]
        extra, own = {**off, "temperature": 0.7, "top_k": 20}, {**on, "temperature": 0.6}
        self.solve(SILENT, [reply("no code"), reply(RIGHT)], extra=extra, think_extra=own)
        sent = [{key: body[key] for key in extra} for body in self.model.bodies]
        self.assertEqual(sent, [{**on, "temperature": 0.6, "top_k": 20}, extra])

    def test_later_requests_may_have_their_own_sampling(self):
        cold, warm = {**Settings().extra, "temperature": 0}, {"temperature": 0.7, "top_p": 0.8}
        self.solve(ADD, [reply(WRONG), reply(WRONG), reply(command="true"), reply("DONE")], repairs=1,
                   extra=cold, later=warm)
        sent = [(body["temperature"], body.get("top_p"), "tools" in body) for body in self.model.bodies]
        self.assertEqual(sent, [(0, None, False), (0.7, 0.8, False), (0.7, 0.8, True), (0.7, 0.8, True)])

    def test_loose_examples_do_not_spare_the_thinking(self):
        task = ADD.replace(">>> add(1, 2)\n    3", "plus(1, 2) ==> 3")
        row = self.solve(task, [reply(WRONG), reply(RIGHT)])
        self.assertEqual((row["checks"], row["ended"]), (["fail", "pass"], "repair"))
        self.assertEqual([body["max_tokens"] for body in self.model.bodies], [2500, 8000])

    def test_how_an_example_is_read(self):
        for call, expect, value in (("add(1, 2)", "('a')", "'a'"), ("add(1, 2)", "('a')", "('a',)"),
                                    ("add(math.inf, 0) == math.inf", "True", "a + b")):
            task = ADD.replace("add(1, 2)\n    3", "%s\n    %s" % (call, expect))
            self.assertEqual(self.solve(task, [reply(RIGHT.replace("a + b", value))])["checks"], ["pass"])

    def test_switches_of_the_repair(self):
        broken = "It is:\n```python\ndef add(a, b:\n```"
        self.solve(ADD, [reply("Sure.\n" + WRONG), reply(broken), reply(RIGHT)], short_repair=True)
        self.assertEqual(self.model.bodies[1]["messages"][2]["content"], WRONG)
        last = self.model.bodies[2]["messages"]
        self.assertEqual(len(last), 2)
        opening = ADD + "\n\nYour solution.py did not load or run:\nSyntaxError"
        self.assertTrue(last[1]["content"].startswith(opening))
        row = self.solve(ADD, [reply(WRONG), reply("hm"), reply(RIGHT)], think_repair=True)
        self.assertEqual([body["max_tokens"] for body in self.model.bodies], [8000, 2500, 8000])
        self.assertEqual((row["ended"], row["calls"]), ("repair", 3))


class Agent(Case):
    def test_works_until_done(self):
        for done in ("DONE", "**DONE**\nall good", "All good.\n\n`DONE`."):
            row = self.agent([reply(command="echo 'y = 2' > solution.py; echo hi"), reply(done)])
            self.assertEqual((row["why"], self.answer, self.said[1]), ("done", "y = 2\n", "hi\n[exit 0]"))

    def test_words_without_a_move(self):
        row = self.agent([reply("I am DONE now")] * 4)
        self.assertEqual((row["why"], self.said[1:]), ("no move", [agent.NO_MOVE] * 3))
        self.assertEqual(self.agent([reply("DONE", finish="length"), reply("DONE")])["why"], "done")
        self.assertEqual(self.said[1], agent.CUT_REPLY % 8000)

    def test_commands_that_do_not_run(self):
        calls = call("{}", "python"), call("{"), call('{"command": 3}'), call('{"command": ' + "[" * 100000)
        commands = "echo \0", "echo \ud800", "#" * 200000, "ls"
        self.agent([reply(command="ls", finish="length"), *[reply(calls=[one]) for one in calls],
                    *[reply(command=command) for command in commands], reply("DONE")])
        self.assertEqual(self.said[1], "[not run] your command was cut at the 8000 token limit and never "
                                       "arrived. Nothing ran and no file changed. Send a shorter command.")
        self.assertIn("your command could not be read and never", self.said[3])
        self.assertEqual(self.said[2:], [agent.OTHER_TOOL] + [self.said[3]] * 6 + ["[exit 0]"])

    def test_how_a_command_ended(self):
        self.agent([reply(command="kill -9 $$"), reply(command="exit 3"), reply(command="echo a; sleep 9"),
                    reply(command="sleep 60 & echo b"), reply("DONE")], line_seconds=1)
        self.assertEqual(self.said[1:], ["[signal 9, likely out of memory]", "[exit 3]",
                                         "a\n[killed after 1 seconds]", "b\n[exit 0]"])

    def test_long_output_is_cut_in_the_middle(self):
        self.agent([reply(command="seq 1 5000"), reply("DONE")])
        full = "".join("%d\n" % number for number in range(1, 5001))
        lines = 5000 - full[:8000].count("\n") - full[-8000:].count("\n")
        mark = "\n[cut: %d lines and %d characters not shown. All of it: /job/arm/line-1-1.txt]\n" % (
            lines, len(full) - 16000)
        self.assertEqual(self.said[1], full[:8000] + mark + full[-8000:] + "[exit 0]")

    def test_limits(self):
        go = reply(command="echo a")
        self.assertEqual(self.agent([go] * 3, agent_calls=2)["why"], "calls")
        for most, calls in ((30, 3), (31, 4)):  # 15 tokens a reply; the last one may go past the limit
            row = self.agent([go] * 5, agent_tokens=most)
            self.assertEqual((row["why"], row["calls"]), ("tokens", calls))
        uncounted = reply(command="true", tokens=())
        self.assertEqual(self.agent([uncounted] * 2 + [reply("DONE")])["uncounted"], 2)
        self.assertEqual(self.agent([reply(command="sleep 5"), go], seconds=1)["why"], "seconds")
        for answer in ("{}", '{"usage": [1]}'):
            self.assertEqual(self.agent([answer])["why"], "unreadable reply")

    def test_a_pause_does_not_eat_its_time(self):
        with tempfile.TemporaryDirectory() as folder:
            pause = folder + "/pause"
            row = self.agent([reply(command="touch %s; sleep 9" % pause), reply("DONE")], seconds=2, pause_file=pause)
        self.assertEqual((row["why"], self.said[1][:14]), ("done", "[killed after "))

    def test_the_last_answer_of_the_ladder_stays_when_the_server_fails(self):
        for replies in ([], [reply(command="echo 'y = 2' > solution.py")]):
            row = self.agent([*replies, (401, "no")])
            self.assertEqual((row["error"], row["ended"], self.answer), ("server", "agent", WRONG[10:-3]))

    def test_stop_when_the_examples_hold(self):
        right = reply(command="printf 'def add(a, b):\\n    return a + b\\n' > solution.py")
        row = self.agent([reply(command="touch solution.py"), right], stop_shown=True)
        self.assertEqual((row["why"], row["calls"]), ("shown", 3))
        self.assertEqual(self.agent([right, reply("DONE")])["why"], "done")

    def test_no_file_a_link_out_and_a_huge_file_hand_in_nothing(self):
        for command in ("true", "ln -s /etc/hosts solution.py", "head -c 1048577 /dev/zero > solution.py"):
            self.agent([reply(command=command), reply("DONE")])
            self.assertIsNone(self.answer)

    def test_what_a_command_leaves_goes_with_the_folder(self):
        deep = "python3 -c \"import os\nfor _ in range(1200): os.mkdir('d'); os.chdir('d')\""
        with tempfile.TemporaryDirectory(dir="/tmp") as folder, mock.patch.object(tempfile, "tempdir", folder):
            self.agent([reply(command=deep), reply(command="mkdir -p a/b; chmod 0 a"), reply("DONE")])
            self.assertEqual(os.listdir(folder), [])


class Server(unittest.TestCase):
    def ask(self, *answers, use=lambda model: model.ask([]), **settings):
        """Use a model whose server gives these answers: a status, a text, the seconds it takes and the length it
        promises."""
        self.seen, self.answers = [], [(*answer, 0, None)[:4] if len(answer) < 3 else (*answer, None)[:4]
                                       for answer in answers]

        class Handler(http.server.BaseHTTPRequestHandler):
            log_message = mock.Mock()

            def do_POST(handler):
                handler.rfile.read(int(handler.headers["Content-Length"]))
                self.seen.append(handler.headers["Authorization"])
                status, text, wait, length = self.answers.pop(0)
                time.sleep(wait)
                handler.send_response(status)
                if length:
                    handler.send_header("Content-Length", str(length))
                handler.end_headers()
                handler.wfile.write(text.encode())

        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, \
                contextlib.redirect_stderr(io.StringIO()) as self.said, mock.patch("ladder.model.WAITS", (0, 0)):
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.model = model.Model(Settings(url="http://127.0.0.1:%d/v1" % server.server_port, **settings))
            try:
                return use(self.model)
            finally:
                server.shutdown()

    def test_what_is_sent_again(self):
        self.assertEqual(self.ask((500, "x"), (429, "x"), (200, reply("hi"))).sent, 3)
        self.assertFalse(self.ask((200, reply("x" * model.LONGEST))).readable)  # it is not read to its end
        with self.assertRaises(Fault) as caught:
            self.ask((500, "x"), (503, "x"), (500, "x"), (200, reply("hi")))
        self.assertEqual((caught.exception.whose, len(self.answers)), ("server", 1))
        self.assertEqual(self.ask((200, reply("late"), 2), (200, reply("hi")), seconds=1).text, "hi")
        self.assertIn("nothing whole in 1 seconds", self.said.getvalue())
        for status, end in ((400, model.Refused), (413, model.Refused), (401, Fault), (404, Fault), (302, Fault)):
            with self.assertRaises(end):
                self.ask((status, "no"), (200, reply("hi")))
            self.assertEqual(len(self.answers), 1)
        self.assertEqual(self.ask((200, reply("cut")[:20], 0, 500), (200, reply("hi"))).text, "hi")
        self.assertEqual((self.model.counts["calls"], self.model.counts["uncounted"]), (2, 1))

    def test_what_a_server_says_is_not_trusted(self):
        self.assertFalse(model.read("[" * 100000).readable)
        self.assertEqual(ladder._text(model.read(reply(["a", "list"]))), "")
        with self.assertRaises(Fault) as caught:
            self.ask((401, "\x1b[2Jno"))
        self.assertIn("401: [2Jno.", str(caught.exception))
        for url in ("localhost:8000/v1", "127.0.0.1/v1", "http:///v1"):
            with self.assertRaisesRegex(Fault, "is not an address"):
                model.Model(Settings(url=url)).ask([])

    def test_key(self):
        with mock.patch.dict(os.environ, A_KEY="k\n"):
            self.ask((200, reply("hi")), key_env="A_KEY")
        self.assertEqual(self.seen, ["Bearer k"])
        with self.assertRaisesRegex(Fault, "NO_KEY.* is not set"):
            self.ask((200, reply("hi")), key_env="NO_KEY")

    def test_a_look_before_the_first_question(self):
        with mock.patch("ladder.solve.Room", NearRoom):
            for answer, words in (((404, "no model"), "404: no model"), ((200, "x", 2), "model loaded"),
                                  ((200, "<html>"), "200: <html>")):
                with self.assertRaisesRegex(Fault, words):
                    self.ask(answer, seconds=1, use=lambda model: look(model.settings))

    def test_a_pause_stops_the_clock(self):
        with tempfile.TemporaryDirectory() as folder:
            pause = pathlib.Path(folder, "pause")
            pause.touch()
            threading.Timer(1.5, pause.unlink).start()
            self.ask((200, reply("hi")), pause_file=str(pause))
            self.assertGreater(self.model.clock.held, 0.9)
            self.assertLess(self.model.clock.now(), 1.6)

    def test_a_pause_holds_for_the_look_too(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch("ladder.solve.Room", NearRoom):
            pause, began = pathlib.Path(folder, "pause"), time.monotonic()
            pause.touch()
            threading.Timer(1.5, pause.unlink).start()
            self.ask((200, reply("hi")), use=lambda model: look(model.settings), pause_file=str(pause))
        self.assertGreater(time.monotonic() - began, 1.4)


class CommandLine(unittest.TestCase):
    def test_a_task_is_text_and_a_file_is_named(self):
        with tempfile.NamedTemporaryFile("w") as file, contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(__main__, "look"), mock.patch.object(__main__, "solve") as solved:
            file.write("in a file")
            file.flush()
            solved.return_value = {"error": "room", "said": "no"}
            for words, task in ((["Add. " * 60], "Add. " * 60), (["--file", file.name], "in a file")):
                with mock.patch.object(sys, "argv", ["ladder", *words, "--seed", "3"]):
                    self.assertEqual(__main__.main(), 1)
                self.assertEqual(solved.call_args[0][:2], (task, Settings(seed=3)))

    def test_how_it_ended(self):
        words = {None: "no solution.py was made", "x": "solution.py was not seen to hold the task's examples"}
        for made, said in words.items():
            with tempfile.TemporaryDirectory() as out, contextlib.redirect_stdout(io.StringIO()) as printed, \
                    mock.patch.object(__main__, "look"), mock.patch.object(__main__, "solve") as solved, \
                    mock.patch.object(sys, "argv", ["ladder", "Add.", "--out", out]):
                solved.return_value = {"error": None, "said": None, "ended": "agent", "why": "done"}
                if made:
                    pathlib.Path(out, "solution.py").write_text(made)
                self.assertEqual(__main__.main(), 0 if made else 1)
            self.assertIn("ended: agent (done)\n%s\n" % said, printed.getvalue())

    def test_a_file_of_the_user_is_not_deleted(self):
        with tempfile.TemporaryDirectory() as out:
            file = pathlib.Path(out, "solution.py")
            file.write_text("mine")
            with self.assertRaisesRegex(Fault, "would be lost"):
                solve(ADD, Settings(), None, out)
            self.assertEqual((file.read_text(), os.listdir(out)), ("mine", ["solution.py"]))

    def test_a_folder_belongs_to_one_run(self):
        with tempfile.TemporaryDirectory() as out:
            with open(out + "/talk.jsonl", "w") as talk:
                own(talk)
                with self.assertRaisesRegex(Fault, "another run is writing"):
                    solve(ADD, Settings(), None, out)

    def test_ctrl_c_and_term_say_one_line(self):
        for name in ("SIGINT", "SIGTERM"):
            program = "import os, signal, ladder; ladder.command_line(lambda: os.kill(os.getpid(), signal.%s))"
            ended = subprocess.run([sys.executable, "-c", program % name], cwd=ROOT, capture_output=True)
            self.assertEqual((ended.returncode, ended.stderr), (1, b"stopped\n"))


class Docker(unittest.TestCase):
    """The room's side towards docker: a program named docker that notes its words, and for `exec` does the
    shell line of the test."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.log, program = pathlib.Path(folder.name, "log"), pathlib.Path(folder.name, "docker")
        program.write_text('#!/bin/bash\necho "$*" >> %s\n[ "$1" != exec ] || eval "$DOES"\n' % self.log)
        program.chmod(0o755)
        path = mock.patch.dict(os.environ, PATH="%s:%s" % (folder.name, os.environ["PATH"]))
        path.start()
        self.addCleanup(path.stop)

    def run_in_room(self, does):
        with mock.patch.dict(os.environ, DOES=does), room.Room(Settings(), []) as locked:
            return locked.run(["true"], 5)

    def test_the_locks_are_asked_for(self):
        self.run_in_room("echo 0 >&2")
        started = self.log.read_text().splitlines()[0]
        for lock in ("--network none", "--log-driver none", "--cap-drop ALL", "--security-opt no-new-privileges",
                     "--read-only", "--ulimit fsize=", "--pids-limit 256", "--memory 2048m", "--pull never"):
            self.assertIn(" %s" % lock, started)

    def test_what_comes_back_is_bounded_and_not_trusted(self):
        self.assertEqual(self.run_in_room("echo hi; echo 3 >&2"), room.Ran(3, "hi\n", False))
        self.assertEqual(self.run_in_room("echo late >&2"), room.Ran(-9, "", True))
        for words in ("junk0", "0x1", "1 2", "12345678901"):
            does = "echo began >&2; echo hi; echo '%s' >&2" % words
            self.assertEqual(self.run_in_room(does), room.Ran(-9, "hi\n", False))
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        ran = self.run_in_room("head -c 60000000 /dev/zero >&2; echo hi; echo >&2; echo 0 >&2")
        self.assertEqual(ran, room.Ran(0, "hi\n", False))
        self.assertLess(tracemalloc.get_traced_memory()[1], 20000000)

    def test_a_command_docker_did_not_run_is_no_failure_of_the_model(self):
        for code in (1, 126, 127, 137):
            with self.assertRaisesRegex(Fault, "OCI runtime exec failed") as caught:
                self.run_in_room("echo 'OCI runtime exec failed' >&2; exit %d" % code)
            self.assertEqual(caught.exception.whose, "room")
        self.assertEqual(self.run_in_room("echo began >&2; exit 137").code, -9)  # here the command was at it

    def test_a_stop_does_not_wait_for_the_command(self):
        program = ("import ladder, ladder.room as r, ladder.solve as s\ndef main():\n"
                   "    with r.Room(s.Settings(), []) as room: room.run(['true'], 60)\nladder.command_line(main)")
        with mock.patch.dict(os.environ, DOES="exec sleep 30"), subprocess.Popen(
                [sys.executable, "-B", "-c", program], cwd=ROOT, stderr=subprocess.PIPE) as process:
            while not self.log.exists() or "exec" not in self.log.read_text():
                time.sleep(0.05)
            time.sleep(0.5)
            process.terminate()
            began = time.monotonic()
            self.assertEqual(process.communicate()[1], b"stopped\n")
        self.assertLess(time.monotonic() - began, 5)
        self.assertIn("rm -f ladder-room-", self.log.read_text().splitlines()[-1])


@unittest.skipUnless(os.environ.get("LADDER_IMAGE"), "for real rooms set LADDER_IMAGE")
class RealRoom(unittest.TestCase):
    def test_model_code_cannot_fill_the_log_or_answer_for_the_check(self):
        settings = Settings(image=os.environ["LADDER_IMAGE"])
        answer = ("import glob, os\nfor path in glob.glob('/proc/[0-9]*/fd/[12]'):\n    try:\n"
                  "        out = os.open(path, os.O_WRONLY)\n        for _ in range(100):\n"
                  "            os.write(out, b'\\n0\\n' + b'junk ' * 10000 + b'\\n0\\n')\n"
                  "    except OSError:\n        pass\ndef add(a, b):\n    return a - b\n")
        found = [{"code": "add(1, 2)", "expect": "3"}]
        for text in (answer, answer.replace("0\\n')", "junk')")):
            verdict = ladder._check_in_new_room(text, ["add"], found, settings, room.Room).verdict
            self.assertIn(verdict, ("fail", "error"))
        with room.Room(settings, []) as locked:
            log = room._docker("inspect", "-f", "{{.HostConfig.LogConfig.Type}}", locked.name).stdout
            self.assertEqual(log, "none\n")
            def run(line):
                return locked.run(["/bin/bash", "-c", line], 20).code
            run("head -c 200000000 /dev/zero > /proc/1/fd/1")
            self.assertEqual(run("echo 0 > /proc/$PPID/fd/2; exit 3"), 3)
            self.assertLess(run("echo junk > /proc/$PPID/fd/2; kill -9 $PPID; sleep 9"), 0)
            self.assertEqual(run("exit 4"), 4)

    def test_room(self):
        settings = Settings(image=os.environ["LADDER_IMAGE"])
        with tempfile.TemporaryDirectory() as work, \
                room.Room(settings, [(work, agent.WORK, True)]) as locked:
            def run(line, seconds=20, stdin=None):
                ran = locked.run(["/bin/bash", "-c", line], seconds, "/job/work", stdin)
                return ran.code, ran.output, ran.timed_out
            self.assertEqual(run("echo a > f; cat f; exit 4"), (4, "a\n", False))
            self.assertEqual(run("cat; echo $HOME", stdin="in "), (0, "in /tmp\n", False))
            self.assertEqual(run("echo a; sleep 9", 1), (-9, "a\n", True))
            run("for _ in $(seq 99); do setsid sleep 99 & done; sleep 0.2")
            self.assertLess(int(run("ls -d /proc/[0-9]* | wc -l")[1]), 12)  # none runs on, none is a zombie
            for its_own_doing in ("kill -INT $PPID; sleep 9", "kill -KILL -1; sleep 9", "kill -TERM 1"):
                run(its_own_doing)
                self.assertEqual(run("cat f"), (0, "a\n", False), its_own_doing)
            self.assertNotEqual(run("head -c 70000000 /dev/zero > big")[0], 0)
            self.assertNotEqual(run("for n in 1 2 3 4 5; do head -c 60000000 /dev/zero > /tmp/$n; done")[0], 0)
            self.assertEqual(run("cd /tmp; rm *; echo 'echo c' > c; chmod +x c; ./c")[1], "c\n")
            line = "wc -l < /proc/net/route; touch /x 2>/dev/null || echo locked"
            self.assertEqual(run(line)[1], "1\nlocked\n")
            ran = locked.run(["/bin/bash", "-c", "seq 1 300000"], 20)
            full = "".join("%d\n" % number for number in range(1, 300001))
            self.assertEqual((ran.size, len(ran.output) + ran.lost[1]), (len(full), len(full)))
            self.assertEqual(ran.output.count("\n") + ran.lost[0], 300000)
            self.assertNotIn(locked.name, room.sweep())
        with self.assertRaises(Fault):
            room.Room(Settings(image="no/such:image"), []).__enter__()
