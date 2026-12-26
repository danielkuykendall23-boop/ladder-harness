"""When is an agent worth its tokens? The 547 questions of MBPP that no test of ours has met (those outside the sanitized 427),
one line each. Where the Ladder's first answer fails, the same question goes on in two ways that do not see each other:
  climb: up to two repairs, and where both fail the agent (at most 40,000 tokens, 40 calls, 600 seconds)
  fresh: the first request again with new seeds until the shown tests hold, inside the same three limits
Of the questions whose first answer holds, every eighth is also given to the agent alone: what it costs when none is needed.
    worth.py run [--only N] [--first N] [--jobs 3]     goes on after a stop, writes runs/worth.jsonl beside this file; --first keeps to the first N of the fixed order
    worth.py on FILE [--only N] [--jobs 3]     every way in FILE that the seconds ended, without that end: fresh answers go on where they stood, the agent starts anew
    worth.py again FILE --seed N [--only N] [--jobs 3]     every question of FILE whose first answer failed, those that two repairs did not solve first:
                                       fresh answers, two repairs and the agent, each from the start and with other seeds; no limit on the calls of fresh answers
    worth.py read [FILE] [--on FILE]       the counts of the first run that docs/PLAN.md asks for; --on lays the rows of `on` over it
Beside this file it wants mbpp-all.jsonl, the mbpp.jsonl of github.com/google-research/google-research (folder mbpp), and settings.json, which `python3 -m ladder --help`
explains. The first run had {"seconds": 600}, `on` had 3600 and `again` 7200. Its rows are in records/practice/."""
import argparse, collections, concurrent.futures, dataclasses, hashlib, json, math, os, pathlib, random, sys, threading  # noqa: E401

HERE = pathlib.Path(__file__).resolve().parent
RELEASE = pathlib.Path(os.environ.get("LADDER") or HERE.parent)
sys.dont_write_bytecode = True
sys.path[:0] = [str(RELEASE), str(RELEASE / "bench")]
import bench  # noqa: E402
from ladder import Fault, agent, ladder  # noqa: E402
from ladder.model import Clock, Model, OutOfTime  # noqa: E402
from ladder.room import Room  # noqa: E402
from ladder.solve import Settings, look  # noqa: E402

SUM, SEED, STEP, EASY = "ccf64ceae9c5403bf50a044cb6d505bfd2a2963ee58338ba268fd65beab92a9f", 101, 1000, 8


def wanted():
    """The questions outside the sanitized set, in an order that says nothing about them. Two need code that the task does not show and stay out."""
    raw = (HERE / "mbpp-all.jsonl").read_bytes()
    if hashlib.sha256(raw).hexdigest() != SUM:
        sys.exit("mbpp-all.jsonl is not the file this was planned with")
    clean = {entry["task_id"] for entry in bench.entries("mbpp")}
    rest = [entry for entry in map(json.loads, raw.splitlines()) if entry["task_id"] not in clean and not entry["test_setup_code"]]
    return sorted(rest, key=lambda entry: hashlib.sha256(b"worth %d" % entry["task_id"]).digest())


def spent(model):
    return model.counts["prompt_tokens"] + model.counts["completion_tokens"]


def said(model, clock, passed, **more):
    return {"passed": passed, "tokens": spent(model), "calls": model.counts["calls"], "uncounted": model.counts["uncounted"],
            "seconds": round(clock.now(), 2), "held": round(clock.held, 2), **more}


def text(answer):
    """The file a way ended with, kept in its row, so that other tests can be laid on it later."""
    return answer.decode(errors="replace") if isinstance(answer, bytes) else answer


def asked(entry):
    """An entry of the set as the question that every way gets."""
    return bench.mbpp_question({**entry, "prompt": entry["text"], "test_imports": []})


def sound(question, entry, settings):
    return right(question, entry["code"], settings)


def right(question, answer, settings):
    return answer is not None and bench.grade(question, answer if isinstance(answer, bytes) else answer.encode(), settings)


def by_agent(question, settings, log):
    clock = Clock(settings.pause_file); model = Model(settings, clock, log)
    made, why = agent.work_on(question.task, settings, model, clock, question.start, Room, log)
    clock.over.set()
    return said(model, clock, right(question, made, settings), why=why, file=text(made))


def by_fresh(question, settings, log, old=None):
    """New answers to the first request, none sees another; `tries` holds tokens and verdict of each. With `old` it goes on behind the tries of that row."""
    clock = Clock(settings.pause_file); model = Model(settings, clock, log); clock.end = settings.seconds; tries, answer, why = [], None, None
    if old:
        tries = list(old["tries"]); model.counts.update(calls=old["calls"], prompt_tokens=old["tokens"])
    try:
        while why is None:
            before = spent(model); luck = {**settings.extra, **settings.later}
            model.settings = dataclasses.replace(settings, seed=settings.seed + STEP * (len(tries) + 1), repairs=0, extra=luck)
            answer, _, checks = ladder.climb(question.task, model.settings, model, Room, log)
            tries.append([spent(model) - before, checks[-1]])
            ends = [("pass", checks[-1] == "pass"), ("tokens", spent(model) >= settings.agent_tokens), ("calls", model.counts["calls"] >= settings.agent_calls), ("seconds", clock.left() <= 0)]
            why = next((end for end, reached in ends if reached), None)
    except OutOfTime:
        why = "seconds"
    clock.over.set()
    return said(model, clock, why == "pass" and right(question, answer, settings), why=why, tries=tries, file=text(answer))


def one(number, entry, settings, folder):
    question = asked(entry); line = {"question": question.name, "seed": SEED, "sound": sound(question, entry, settings)}
    if not line["sound"]:  # its own reference answer fails its own tests: nothing can be learned there
        return line
    with open(folder / (question.name.split("/")[1] + ".jsonl"), "w", encoding="utf-8") as talk:
        def log(**words):
            print(json.dumps(words), file=talk, flush=True)
        clock = Clock(settings.pause_file); model = Model(settings, clock, log)
        answer, ended, checks = ladder.climb(question.task, settings, model, Room, log)
        clock.over.set()
        line.update(ended=ended, checks=checks, first_tokens=model.counts["first_tokens"], repair_tokens=model.counts["repair_tokens"],
                    climb=said(model, clock, right(question, answer, settings), file=text(answer)))
        if ended != "first":
            log(arm="fresh"); line["fresh"] = by_fresh(question, settings, log)
        if ended == "agent":
            log(arm="agent"); line["agent"] = by_agent(question, settings, log)
        elif ended == "first" and number % EASY == 0:
            log(arm="easy"); line["easy"] = by_agent(question, settings, log)
    return line


def further(old, entry, settings, folder):
    """The ways of the row `old` that the seconds ended, with the seconds of these settings."""
    question = asked(entry); line = {"question": question.name, "seed": SEED}
    with open(folder / (question.name.split("/")[1] + ".jsonl"), "w", encoding="utf-8") as talk:
        def log(**words):
            print(json.dumps(words), file=talk, flush=True)
        if old["fresh"]["why"] == "seconds":
            log(arm="fresh"); line["fresh"] = by_fresh(question, settings, log, old["fresh"])
        if old.get("agent", {}).get("why") == "seconds":
            log(arm="agent"); line["agent"] = by_agent(question, settings, log)
    return line


def anew(old, entry, settings, folder):
    """Three ways on the question of the row `old`, none sees another, all with the seed of these settings: fresh answers until the tokens of the agent are spent, two repairs of a first answer, and the agent."""
    question = asked(entry); line = {"question": question.name, "seed": settings.seed, "was": old["ended"]}
    with open(folder / (question.name.split("/")[1] + ".jsonl"), "w", encoding="utf-8") as talk:
        def log(**words):
            print(json.dumps(words), file=talk, flush=True)
        log(arm="fresh"); line["fresh"] = by_fresh(question, dataclasses.replace(settings, agent_calls=10 ** 6), log)
        log(arm="climb"); clock = Clock(settings.pause_file); model = Model(settings, clock, log)
        answer, ended, checks = ladder.climb(question.task, settings, model, Room, log); clock.over.set()
        line.update(ended=ended, checks=checks, first_tokens=model.counts["first_tokens"], repair_tokens=model.counts["repair_tokens"], climb=said(model, clock, right(question, answer, settings), file=text(answer)))
        log(arm="agent"); line["agent"] = by_agent(question, settings, log)
    return line


def run(given):
    folder = HERE / "runs" / "worth"; folder.mkdir(parents=True, exist_ok=True); file = HERE / "runs" / "worth.jsonl"
    settings = dataclasses.replace(Settings(**json.loads((HERE / "settings.json").read_text())), seed=getattr(given, "seed", SEED))
    done = {json.loads(line)["question"] for line in file.read_text().splitlines()} if file.exists() else set()
    if given.command == "on":
        make, by = further, {asked(entry).name: entry for entry in wanted()}
        todo = [(old, by[old["question"]]) for old in map(json.loads, open(given.file)) if "fresh" in old and "seconds" in (old["fresh"]["why"], old.get("agent", {}).get("why"))]
    elif given.command == "again":
        make, by = anew, {asked(entry).name: entry for entry in wanted()}
        todo = [(old, by[old["question"]]) for old in map(json.loads, open(given.file)) if old.get("ended") in ("agent", "repair")]; todo.sort(key=lambda pair: pair[0]["ended"] != "agent")
    else:
        make, todo = one, list(enumerate(wanted()[:given.first]))
    left = [(at, entry) for at, entry in todo if asked(entry).name not in done][:given.only]
    look(settings); pen, stop = threading.Lock(), threading.Event(); print(len(left), "to do,", len(done), "stand", flush=True)

    def work(job):
        if stop.is_set():
            return
        try:
            line = make(*job, settings, folder)
        except Fault as fault:  # the server or the room, not the model: nothing is written, the same command goes on here
            stop.set(); print("STOPPED", fault, flush=True); return
        with pen, open(file, "a", encoding="utf-8") as rows:
            rows.write(json.dumps(line) + "\n")
        print(line["question"], *["%s:%s" % (k, line[k]["passed"]) for k in ("climb", "agent", "fresh", "easy") if k in line], flush=True)
    with concurrent.futures.ThreadPoolExecutor(given.jobs) as pool:
        list(pool.map(work, left))
    print("ENDED" if not stop.is_set() else "NOT WHOLE", flush=True)


def paired(rows, a, b):
    """Solved by each, by one alone, and how often chance alone makes a gap like that (McNemar, exact, two sided)."""
    x = sum(a(r) and not b(r) for r in rows); y = sum(b(r) and not a(r) for r in rows)
    p = min(1.0, 2 * sum(math.comb(x + y, k) for k in range(min(x, y) + 1)) / 2 ** (x + y))
    return "%d against %d of %d, only the first %d, only the second %d, p = %.3g" % (sum(map(a, rows)), sum(map(b, rows)), len(rows), x, y, p)


def read(given):
    rows = [json.loads(line) for line in open(given.file)]; over = {r["question"]: r for r in map(json.loads, open(given.on))} if given.on else {}
    rows = [{**r, **{k: v for k, v in over.get(r["question"], {}).items() if k in ("fresh", "agent")}} for r in rows]; sound = [r for r in rows if r["sound"]]; mean = lambda some: sum(some) / max(1, len(some))
    print("questions %d, sound %d; first answer right %d; ended by a repair %d; to the agent %d" % (len(rows), len(sound), sum(r["ended"] == "first" and r["climb"]["passed"] for r in sound), sum(r["ended"] == "repair" for r in sound), sum(r["ended"] == "agent" for r in sound)))
    fell = [r for r in sound if r["ended"] != "first"]; two = lambda r: any(v == "pass" for _, v in r["fresh"]["tries"][:2])
    upto = lambda r: sum(t for t, _ in r["fresh"]["tries"][:2])
    print("1 two repairs against two fresh answers:", paired(fell, lambda r: r["ended"] == "repair" and r["climb"]["passed"], two))
    print("  tokens for each such question: repairs %.0f, fresh %.0f" % (mean([r["repair_tokens"] for r in fell]), mean([upto(r) for r in fell])))
    hard = [r for r in fell if r["ended"] == "agent"]
    print("2 the agent against fresh answers, same limits:", paired(hard, lambda r: r["agent"]["passed"], lambda r: r["fresh"]["passed"]))
    for k in ("agent", "fresh"):
        print("  %s: %.0f tokens a question, %.0f for each solved one, %.0f seconds" % (k, mean([r[k]["tokens"] for r in hard]), sum(r[k]["tokens"] for r in hard) / max(1, sum(r[k]["passed"] for r in hard)), mean([r[k]["seconds"] for r in hard])))
    left = [r for r in hard if not r["fresh"]["passed"]]; won = [r for r in left if r["agent"]["passed"]]
    print("  behind asking again: %d left, the agent solves %d, %.0f tokens for each" % (len(left), len(won), sum(r["agent"]["tokens"] for r in left) / max(1, len(won))))
    dice = random.Random(1); gaps = sorted(sum(r["agent"]["passed"] - r["fresh"]["passed"] for r in dice.choices(hard, k=len(hard))) / len(hard) for _ in range(10000)) if hard else [0] * 10000
    print("  gap, agent less fresh: %.1f to %.1f points" % (100 * gaps[250], 100 * gaps[-251]))
    print("  ended by: agent", dict(collections.Counter(r["agent"]["why"] for r in hard)), "fresh", dict(collections.Counter(r["fresh"]["why"] for r in hard)), "said done and failed", sum(r["agent"]["why"] == "done" and not r["agent"]["passed"] for r in hard))
    easy = [r for r in sound if "easy" in r and r["climb"]["passed"]]
    print("3 the agent where the first answer holds: %d of %d right, %.0f tokens a question against %.0f" % (sum(r["easy"]["passed"] for r in easy), len(easy), mean([r["easy"]["tokens"] for r in easy]), mean([r["first_tokens"] for r in easy])))
    n = len(sound); won = lambda f: sum(map(f, sound)); base = sum(r["first_tokens"] for r in sound)
    print("whole: the Ladder %d of %d at %.0f tokens a question; asking again %d at %.0f" % (
        won(lambda r: r["agent"]["passed"] if "agent" in r else r["climb"]["passed"]), n, (base + sum(r["repair_tokens"] + r.get("agent", {}).get("tokens", 0) for r in sound)) / n,
        won(lambda r: r["fresh"]["passed"] if "fresh" in r else r["climb"]["passed"]), (base + sum(r.get("fresh", {}).get("tokens", 0) for r in sound)) / n))


def main():
    parser = argparse.ArgumentParser(usage=__doc__); commands = parser.add_subparsers(dest="command", required=True)
    runs = commands.add_parser("run"); runs.add_argument("--only", type=int); runs.add_argument("--first", type=int); runs.add_argument("--jobs", type=int, default=3)
    more = commands.add_parser("on"); more.add_argument("file"); more.add_argument("--only", type=int); more.add_argument("--jobs", type=int, default=3)
    twice = commands.add_parser("again"); twice.add_argument("file"); twice.add_argument("--seed", type=int, required=True); twice.add_argument("--only", type=int); twice.add_argument("--jobs", type=int, default=3)
    reads = commands.add_parser("read"); reads.add_argument("file", nargs="?", default=str(HERE / "runs" / "worth.jsonl")); reads.add_argument("--on")
    given = parser.parse_args(); (read if given.command == "read" else run)(given)


if __name__ == "__main__":
    main()
