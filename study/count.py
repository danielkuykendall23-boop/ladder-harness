"""Every count of Section 4.3 of the paper from the rows in records/practice/. No model, no container, nothing but Python:   python3 study/count.py
Ways: `run` the agent as it ran, `ended` the same runs ended at the first file that passes the visible tests, `fresh` new samples. A way is a list of (solved, cost), one for each question."""
import json, math, pathlib  # noqa: E401

HERE = pathlib.Path(__file__).resolve().parent.parent / "records" / "practice"
rows = lambda name: {r["question"]: r for r in map(json.loads, open(HERE / name))}
FIRST, LONGER, SECOND, SPLIT, HARDER = map(rows, ("worth.jsonl", "worth-on.jsonl", "worth-again.jsonl", "worth-split.jsonl", "worth-harder.jsonl"))
STOPPED = {(r["question"], r["run"]): r for r in map(json.loads, open(HERE / "worth-stopped.jsonl"))}
FELL = sorted(SECOND); HARD = [q for q in FELL if SECOND[q]["was"] == "agent"]  # 193 with a failed first answer, 124 that two repairs had not solved
PRICES = {"all tokens alike": (1, 1, 1), "completion tokens five times": (1, 1, 5), "and prompt tokens sent again a tenth": (1, 0.1, 5)}


def row(q, run):
    return SECOND[q] if run == "second" else {**FIRST[q], **{k: x for k, x in LONGER.get(q, {}).items() if k in ("agent", "fresh")}}


def p_value(one, two):
    """McNemar's exact test, two sided."""
    x = sum(a and not b for a, b in zip(one, two)); y = sum(b and not a for a, b in zip(one, two))
    return min(1.0, 2 * sum(math.comb(x + y, k) for k in range(min(x, y) + 1)) / 2 ** (x + y))


def at_mean(way, spend):
    """Who is solved when every question gets the same limit, set so that the mean used is `spend`."""
    low, high = 0.0, float(max(cost for _, cost in way))
    if sum(min(cost, high) for _, cost in way) / len(way) > spend:
        for _ in range(60):
            middle = (low + high) / 2
            low, high = (middle, high) if sum(min(cost, middle) for _, cost in way) / len(way) <= spend else (low, middle)
        high = low
    return [solved and cost <= high for solved, cost in way]


def limited(q, run, price, most=10000):
    """The ended agent with no new request after `most` tokens."""
    it = STOPPED[q, run]; requests = it["requests"][:it["at"]["requests"]] if it["at"] else it["requests"]; tokens = cost = before = done = 0
    for prompt, completion in requests:
        if tokens >= most:
            break
        old = min(prompt, before); cost += (prompt - old) * price[0] + old * price[1] + completion * price[2]; before = prompt + completion; tokens += before; done += 1
    return bool(it["at"]) and done == len(requests), cost


def samples(q, run, price):
    tries = row(q, run)["fresh"]["tries"]; prompt = SPLIT[q][run]["four"][0] // len(tries[:4])
    return bool(row(q, run)["fresh"]["passed"]), sum(prompt * price[1 if n else 0] + (tokens - prompt) * price[2] for n, (tokens, _) in enumerate(tries))


def main():
    solved = lambda way: [bool(s) for s, _ in way]; mean = lambda way: sum(c for _, c in way) / len(way); ended_by = {}
    for run in ("first", "second"):
        ways = {k: [(bool(row(q, run)[w]["passed"]), row(q, run)[w]["tokens"]) for q in HARD] for k, w in (("run", "agent"), ("fresh", "fresh"))}
        ways["ended"] = [(True, at["tokens"]) if (at := STOPPED[q, run]["at"]) else way for q, way in zip(HARD, ways["run"])]; ended_by[run] = solved(ways["ended"]), solved(ways["fresh"])
        print("\n%s run, %d questions" % (run, len(HARD)))
        for name, way in ways.items():
            print("  %-6s solved %d, %s tokens a question, %s for each solved" % (name, sum(solved(way)), format(round(mean(way)), ","), format(round(mean(way) * len(way) / sum(solved(way))), ",")))
        after = [(cost - at["tokens"], cost) for (_, cost), q in zip(ways["run"], HARD) if (at := STOPPED[q, run]["at"])]
        print("  tokens after the first passing file, in solved runs: %.0f%%" % (100 * sum(x for x, _ in after) / sum(x for _, x in after)))
        for spend in (3000, 5000, 10000):
            at = {name: at_mean(way, spend) for name, way in ways.items()}
            print("  at a mean of %6s tokens: run %d, ended %d, fresh %d; p against fresh %.2g and %.2g" % (format(spend, ","), *(sum(at[k]) for k in ("run", "ended", "fresh")), p_value(at["run"], at["fresh"]), p_value(at["ended"], at["fresh"])))
        for name, price in PRICES.items():
            some = [limited(q, run, price) for q in HARD]; other = at_mean([samples(q, run, price) for q in HARD], mean(some))
            print("  ended, limit of 10,000 tokens, %s: solved %d at %s for each, fresh for the same cost %d, p = %.2g" % (name, sum(solved(some)), format(round(mean(some) * len(some) / sum(solved(some))), ","), sum(other), p_value(solved(some), other)))
        early = [row(q, run)["fresh"]["tries"][:4] for q in HARD]; soon = [any(w == "pass" for _, w in t) for t in early]
        both = [(s or e, sum(n for n, _ in t) + (0 if s else c)) for s, t, (e, c) in zip(soon, early, ways["ended"])]
        print("  four samples, then the ended agent: solved %d at %s tokens a question, p against samples alone %.2g" % (sum(solved(both)), format(round(mean(both)), ","), p_value(solved(both), solved(ways["fresh"]))))
        mended = [row(q, run)["ended"] != "agent" for q in FELL]; print("  %d questions with a failed first answer: repairs solve %d" % (len(FELL), sum(mended)), end="")
        for k in (2, 3, 8):
            fresh = [any(w == "pass" for _, w in row(q, run)["fresh"]["tries"][:k]) for q in FELL]; print(", %d samples %d (p = %.2g)" % (k, sum(fresh), p_value(mended, fresh)), end="")
        print()
    (a, b), (c, d) = ended_by["first"], ended_by["second"]
    print("\nsolved in both runs by the agent and never by samples: %d, the other way round: %d" % (sum(w and y and not (x or z) for w, x, y, z in zip(a, b, c, d)), sum(x and z and not (w or y) for w, x, y, z in zip(a, b, c, d))))
    for way in ("climb", "fresh", "agent"):
        some = [r for r in HARDER.values() if r["inputs"] >= 10 and way in r["agrees"]]; print("further tests, %s: %d of %d solutions pass all" % (way, sum(r["agrees"][way] == r["inputs"] for r in some), len(some)))


if __name__ == "__main__":
    main()
