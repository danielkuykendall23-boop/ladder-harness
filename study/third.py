"""The third run of docs/PLAN.md: the agent kept short (ended by the visible tests, no new request after 10,000 tokens) and new samples (no new request after 15,000), on the 124 questions that one answer and two repairs had left.
    third.py ROWS_OF_THE_SECOND_RUN [--only N] [--jobs 2]      goes on after a stop, writes runs/third.jsonl beside this file; its rows are in records/practice/worth-third.jsonl
`requests` holds [prompt, completion] tokens of every answered request. Beside this file it wants what worth.py wants."""
import argparse, concurrent.futures, dataclasses, hashlib, json, threading  # noqa: E401

import worth  # beside this file

SEED, AGENT, FRESH = 103, 10000, 15000


def both(entry, settings, folder):
    question = worth.asked(entry); line = {"question": question.name, "seed": SEED}
    with open(folder / (question.name.split("/")[1] + ".jsonl"), "w", encoding="utf-8") as talk:
        for way, by, own in (("agent", worth.by_agent, {"stop_shown": True, "agent_tokens": AGENT}), ("fresh", worth.by_fresh, {"agent_calls": 10 ** 6, "agent_tokens": FRESH})):
            used = []

            def log(**words):
                print(json.dumps(words), file=talk, flush=True)
                if words.get("status") == 200:
                    usage = json.loads(words["reply"])["usage"]; used.append([usage["prompt_tokens"], usage["completion_tokens"]])
            log(arm=way); line[way] = {**by(question, dataclasses.replace(settings, **own), log), "requests": used}
    return line


if __name__ == "__main__":
    ask = argparse.ArgumentParser(); ask.add_argument("file"); ask.add_argument("--only", type=int); ask.add_argument("--jobs", type=int, default=2); given = ask.parse_args()
    folder = worth.HERE / "runs" / "third"; folder.mkdir(parents=True, exist_ok=True); out = worth.HERE / "runs" / "third.jsonl"; done = {json.loads(x)["question"] for x in out.read_text().splitlines()} if out.exists() else set()
    settings = dataclasses.replace(worth.Settings(**json.loads((worth.HERE / "settings.json").read_text())), seed=SEED); entries = {worth.asked(e).name: e for e in worth.wanted()}
    order = sorted((r["question"] for r in map(json.loads, open(given.file)) if r["was"] == "agent"), key=lambda q: hashlib.sha256(b"third " + q.encode()).digest()); left = [q for q in order if q not in done][:given.only]
    worth.look(settings); pen, stop = threading.Lock(), threading.Event(); print(len(left), "to do,", len(done), "stand", flush=True)

    def work(q):
        if stop.is_set():
            return
        try:
            line = both(entries[q], settings, folder)
        except worth.Fault as fault:
            stop.set(); print("STOPPED", fault, flush=True); return
        with pen, open(out, "a", encoding="utf-8") as rows:
            rows.write(json.dumps(line) + "\n")
        print(q, "whole", flush=True)
    with concurrent.futures.ThreadPoolExecutor(given.jobs) as pool:
        list(pool.map(work, left))
    print("ENDED" if not stop.is_set() else "NOT WHOLE", flush=True)
