"""What the agent would have used if the program had ended it as soon as its file passes the visible tests, as it ends resampling. No model is asked: every saved talk of the 124 questions
goes through the agent's own code again, with the recorded replies in the place of the server, and after each command that changes solution.py the visible tests run.
    stopped.py RECORDS TALKS ON_TALKS AGAIN_TALKS OUT [--only N]      goes on after a stop; one line a question and run
RECORDS is records/practice/, the talks are those of split.py and are not in this repository, OUT is records/practice/worth-stopped.jsonl.
`requests` holds [prompt, completion] tokens of every request, `at` the tokens, requests and file at the first pass, or null. `same` tells of how many commands printed what they had printed in the run, and whether the last file is the one of the run."""
import argparse, collections, json, pathlib, subprocess  # noqa: E401

import worth  # noqa: E402  beside this file
from ladder import agent, ladder
from ladder.model import Clock, Model
from ladder.room import Room

SHORT = 10  # seconds for a command that ran into its time limit in the run


class Slow(Room):
    """The locked room on the slow cores of the DGX Spark, one core's worth, so that it does not heat a run beside it."""
    def __enter__(self):
        super().__enter__(); subprocess.run(["docker", "update", "--cpuset-cpus", "0-4,10-14", "--cpus", "1", self.name], check=True, stdout=subprocess.DEVNULL)
        return self


class Recorded(Model):
    def __init__(self, settings, clock, replies):
        super().__init__(settings, clock); self.replies = collections.deque(replies)

    def post(self, body, seconds):
        if not self.replies:
            raise agent.OutOfTime
        return self.replies.popleft()


class Watched(agent.Agent):
    """The agent as it is. It only notes when its file first passes the visible tests, and goes on."""
    at, commands_then, equal, ran = None, (), 0, 0

    def run(self, command):
        then = self.commands_then[self.ran] if self.ran < len(self.commands_then) else None; self.ran += 1; before = agent.read_plain(self.solution); most = self.settings.line_seconds
        if then and then["timed_out"]:
            self.settings = worth.dataclasses.replace(self.settings, line_seconds=SHORT)
        lines = []; self.log = lambda **line: lines.append(line)
        try:
            return super().run(command)
        finally:
            self.settings = worth.dataclasses.replace(self.settings, line_seconds=most); self.equal += bool(then and lines and then["command"] == command and (then["timed_out"] or (then["output"], then["code"]) == (lines[0]["output"], lines[0]["code"])))
            file = agent.read_plain(self.solution)
            if self.at is None and file is not None and file != before and ladder.check(self.room, [], self.shown, ladder.CHECK_SECONDS).verdict == "pass":
                self.at = {"tokens": self.model.counts["agent_tokens"], "requests": self.requests, "file": worth.text(file)}


def told(folder, question):
    """What the server and the commands said to the agent, in their order."""
    replies, commands, way = [], [], None
    for line in map(json.loads, open("%s/%s.jsonl" % (folder, question.split("/")[1]))):
        if "arm" in line:
            way = line["arm"]
        elif way == "agent" and "reply" in line:
            replies.append((line["status"], line["reply"]))
        elif way == "agent" and "command" in line:
            commands.append(line)
    return replies, commands


def again(question, replies, commands, settings, row):
    """work_on() of the agent with these replies, up to its own end."""
    made = {}

    class Kept(Watched):
        commands_then = commands

        def work(self):
            made["agent"] = self; self.settings = worth.dataclasses.replace(self.settings, stop_shown=False); return super().work()
    old, agent.Agent = agent.Agent, Kept
    try:
        clock = Clock(); model = Recorded(settings, clock, replies); answer, _ = agent.work_on(question.task, worth.dataclasses.replace(settings, stop_shown=True), model, clock, question.start, Slow)
    finally:
        agent.Agent = old
    it = made["agent"]; assert model.counts["agent_tokens"] == row["tokens"], (question.name, model.counts["agent_tokens"], row["tokens"])
    if it.at:
        it.at["passed"] = worth.right(question, it.at["file"], settings)
    sent = [json.loads(reply)["usage"] for status, reply in replies if status == 200]
    return {"requests": [[u["prompt_tokens"], u["completion_tokens"]] for u in sent], "at": it.at, "same": [it.equal, len(commands), worth.text(answer) == row["file"] if "file" in row else None, worth.right(question, answer, settings) == row["passed"]]}


if __name__ == "__main__":
    ask = argparse.ArgumentParser(); [ask.add_argument(x) for x in ("records", "talks", "on_talks", "again_talks", "out")]; ask.add_argument("--only", type=int); given = ask.parse_args()
    rows = lambda name: {r["question"]: r for r in map(json.loads, open(pathlib.Path(given.records) / name))}
    first, on, second = rows("worth.jsonl"), rows("worth-on.jsonl"), rows("worth-again.jsonl"); out = pathlib.Path(given.out); done = {(r["question"], r["run"]) for r in map(json.loads, out.read_text().splitlines())} if out.exists() else set()
    entries = {worth.asked(e).name: e for e in worth.wanted()}; settings = worth.dataclasses.replace(worth.Settings(**json.loads((worth.HERE / "settings.json").read_text())), seconds=10 ** 6, pause_file=None)
    jobs = [(q, run) for q, r in second.items() if r["was"] == "agent" for run in ("first", "second") if (q, run) not in done]
    for q, run in jobs[:given.only]:
        folder, row = (given.again_talks, second[q]["agent"]) if run == "second" else (given.on_talks, on[q]["agent"]) if "agent" in on.get(q, {}) else (given.talks, first[q]["agent"])
        line = {"question": q, "run": run, **again(worth.asked(entries[q]), *told(folder, q), settings, row)}
        with open(out, "a", encoding="utf-8") as file:
            file.write(json.dumps(line) + "\n")
        print(q, run, row["passed"], row["tokens"], line["at"] and (line["at"]["tokens"], line["at"]["passed"]), line["same"], flush=True)
