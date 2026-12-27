"""Every count of Section 4.3 of the paper from the rows in records/practice/. No model, no container, nothing but Python:   python3 study/count.py
A way is a list of (solved, cost), one for each question."""
import json, math, pathlib  # noqa: E401

HERE = pathlib.Path(__file__).resolve().parent.parent / "records" / "practice"
rows = lambda name: {r["question"]: r for r in map(json.loads, open(HERE / name))}
FIRST, LONGER, SECOND, SPLIT, HARDER = map(rows, ("worth.jsonl", "worth-on.jsonl", "worth-again.jsonl", "worth-split.jsonl", "worth-harder.jsonl"))
STOPPED = {(r["question"], r["run"]): r for r in map(json.loads, open(HERE / "worth-stopped.jsonl"))}
FELL = sorted(SECOND); HARD = [q for q in FELL if SECOND[q]["was"] == "agent"]  # 193 with a failed first answer, 124 that two repairs had not solved
PRICES = {"all tokens alike": (1, 1, 1), "completion tokens twice": (1, 1, 2), "completion tokens three times": (1, 1, 3), "completion tokens four times": (1, 1, 4), "completion tokens 29 times": (1, 1, 29), "completion tokens five times": (1, 1, 5), "and prompt tokens sent again a tenth": (1, 0.1, 5)}; GAPS = {}
WAYS = {"as run": (math.inf, False), "ended": (math.inf, True), "limit of 10,000": (10000, False), "limit of 10,000, ended": (10000, True)}  # the agent: no new request after so many tokens; ended at the first file that passes the visible tests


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


def agent(q, run, price=(1, 1, 1), most=math.inf, ends=False):
    """The recorded run with no new request after `most` tokens, graded by the file that stands then. `ends`: also ended at the first file that passes the visible tests. A file that passed counts as still right, since none was spoiled later."""
    it = STOPPED[q, run]; tokens = cost = before = done = 0
    for prompt, completion in it["requests"][:it["at"]["requests"] if ends and it["at"] else None]:
        if tokens >= most:
            break
        old = min(prompt, before); cost += (prompt - old) * price[0] + old * price[1] + completion * price[2]; before = prompt + completion; tokens += before; done += 1
    return bool(it["at"]) and done >= it["at"]["requests"], cost


def agent_at(q, run, ends):
    """Tokens at which the file first passed, or never, and tokens of the whole run: for one limit that may fall inside a request."""
    it = STOPPED[q, run]; whole = sum(map(sum, it["requests"])); return (it["at"]["tokens"], it["at"]["tokens"] if ends else whole) if it["at"] else (math.inf, whole)


def graded_at_mean(way, spend):
    low, high = 0.0, 1e6
    for _ in range(60):
        middle = (low + high) / 2
        low, high = (middle, high) if sum(min(whole, middle) for _, whole in way) / len(way) <= spend else (low, middle)
    return [first <= low for first, _ in way]


def samples(q, run, price):
    """[(cost, passed), ...] of the samples of one question. All have the same prompt."""
    tries = row(q, run)["fresh"]["tries"]; prompt = SPLIT[q][run]["four"][0] // len(tries[:4]); return [(prompt * price[1 if n else 0] + (tokens - prompt) * price[2], how == "pass") for n, (tokens, how) in enumerate(tries)]


def same_rule(draws, spend):
    """Samples under the agent's rule: no new request after a limit, the last one counted whole and graded. The limit is the highest at which the mean cost is not above `spend`."""
    def upto(limit):
        some = []
        for tries in draws:
            total, won = 0, False
            for piece, passed in tries:
                if total >= limit or won:
                    break
                total += piece; won = passed
            some.append((won, total))
        return some
    low, high = 0.0, 1e7
    for _ in range(60):
        middle = (low + high) / 2
        low, high = (middle, high) if mean(upto(middle)) <= spend else (low, middle)
    return upto(low)


def sign_flip(gaps):
    """How often chance alone makes a sum as far from nought, when the difference of each question may turn its sign. Exact, two sided."""
    ways = {0: 1}
    for g in gaps:
        turned = {}
        for total, n in ways.items():
            for t in (total + g, total - g):
                turned[t] = turned.get(t, 0) + n
        ways = turned
    return sum(n for t, n in ways.items() if abs(t) >= abs(sum(gaps))) / sum(ways.values())


solved = lambda way: [bool(s) for s, _ in way]
mean = lambda way: sum(c for _, c in way) / len(way)
line = lambda name, way: print("  %-44s solved %3d, %6s tokens a question, %6s for each solved" % (name, sum(solved(way)), format(round(mean(way)), ","), format(round(mean(way) * len(way) / sum(solved(way))), ",")))


def beside(name, some, draws, sharp=False):
    """The samples for the same mean cost as `some`, and the difference for each question. `sharp`: also as the plan first counted, a sample that crosses the limit is lost."""
    other = same_rule(draws, mean(some)); print("  %s: agent %d, samples for the same cost %d, p = %.2g" % (name, sum(solved(some)), sum(solved(other)), p_value(solved(some), solved(other))), end="")
    if sharp:
        lost = at_mean([(any(x for _, x in t), sum(y for y, _ in t)) for t in draws], mean(some)); print("; a sample that crosses the limit lost: %d, p = %.2g" % (sum(lost), p_value(solved(some), lost)), end="")
    print(); return [a - b for a, b in zip(solved(some), solved(other))]


def main():
    ended_by = {}
    for run in ("first", "second"):
        fresh = [(bool(row(q, run)["fresh"]["passed"]), row(q, run)["fresh"]["tokens"]) for q in HARD]; early = [row(q, run)["fresh"]["tries"][:4] for q in HARD]; print("\n%s run, %d questions" % (run, len(HARD)))
        for name, way in WAYS.items():
            line("agent, " + name, [agent(q, run, (1, 1, 1), *way) for q in HARD])
        line("samples, limit of 40,000", fresh); line("samples, the first four", [(any(w == "pass" for _, w in t), sum(n for n, _ in t)) for t in early])
        after = [(whole - first, whole) for first, whole in (agent_at(q, run, False) for q in HARD) if first < math.inf]; print("  tokens after the first passing file, in solved runs: %.0f%%" % (100 * sum(x for x, _ in after) / sum(x for _, x in after)))
        finished = [(bool(row(q, run)["agent"]["passed"]), row(q, run)["agent"]["tokens"]) for q in HARD]
        for spend in (3000, 5000, 10000):
            new = at_mean(fresh, spend); done = at_mean(finished, spend); graded, ended = (graded_at_mean([agent_at(q, run, ends) for q in HARD], spend) for ends in (False, True))
            print("  at a mean of %6s tokens, as the plan counted first: samples %d; agent once finished %d (p = %.2g), graded at the limit %d (%.2g), also ended by the tests %d (%.2g)" % (format(spend, ","), sum(new), sum(done), p_value(done, new), sum(graded), p_value(graded, new), sum(ended), p_value(ended, new)))
        news = [samples(q, run, (1, 1, 1)) for q in HARD]; talks = [[(sum(r), bool(STOPPED[q, run]["at"]) and n + 1 == STOPPED[q, run]["at"]["requests"]) for n, r in enumerate(STOPPED[q, run]["requests"])] for q in HARD]
        for spend in (2000, 3000, 5000):
            one, two = solved(same_rule(talks, spend)), solved(same_rule(news, spend)); print("  at a mean of %6s tokens, one rule: ended agent %d, samples %d, p = %.2g" % (format(spend, ","), sum(one), sum(two), p_value(one, two))); GAPS.setdefault("at a mean of %s tokens" % format(spend, ","), []).append([a - b for a, b in zip(one, two)])
        for most in (5000, 7500, 15000, 20000, 40000):
            beside("ended by the tests, limit of %s, all tokens alike" % format(most, ","), [agent(q, run, most=most, ends=True) for q in HARD], [samples(q, run, (1, 1, 1)) for q in HARD])
        for way, (most, ends) in WAYS.items():
            for name, price in PRICES.items():
                key = "agent %s, %s" % (way, name); GAPS.setdefault(key, []).append(beside(key, [agent(q, run, price, most, ends) for q in HARD], [samples(q, run, price) for q in HARD], way == "limit of 10,000, ended"))
        key = "agent limit of 5,000, ended, completion tokens five times"; GAPS.setdefault(key, []).append(beside(key, [agent(q, run, (1, 1, 5), 5000, True) for q in HARD], [samples(q, run, (1, 1, 5)) for q in HARD]))
        if run == "second":
            holds = lambda q, way: q in HARDER and HARDER[q]["inputs"] >= 10 and HARDER[q]["agrees"].get(way) == HARDER[q]["inputs"]; short = [agent(q, run, most=10000, ends=True) for q in HARD]
            one = [w and holds(q, "ended") for q, w in zip(HARD, solved(short))]; two = [w and holds(q, "fresh") for q, w in zip(HARD, solved(same_rule(news, mean(short))))]; print("  by the further tests, limit of 10,000, ended, all tokens alike: agent %d, samples for the same cost %d, p = %.2g" % (sum(one), sum(two), p_value(one, two)))
            long = [agent(q, run, (1, 1, 5)) for q in HARD]; one = [w and holds(q, "agent") for q, w in zip(HARD, solved(long))]; two = [w and holds(q, "fresh") for q, w in zip(HARD, solved(same_rule([samples(q, run, (1, 1, 5)) for q in HARD], mean(long))))]; print("  by the further tests, as run, completion tokens five times: agent %d, samples for the same cost %d, p = %.2g" % (sum(one), sum(two), p_value(one, two)))
            line("all 193: agent at once", [(r["agent"]["passed"], r["agent"]["tokens"]) for r in SECOND.values()]); line("all 193: repairs, then the agent", [(r["ended"] != "agent" or r["agent"]["passed"], r["repair_tokens"] + (r["agent"]["tokens"] if r["ended"] == "agent" else 0)) for r in SECOND.values()])
        whole = [agent(q, run, ends=True) for q in HARD]; ended_by[run] = solved(whole), solved(fresh); soon = [any(w == "pass" for _, w in t) for t in early]
        both = [(s or e, sum(n for n, _ in t) + (0 if s else c)) for s, t, (e, c) in zip(soon, early, whole)]; print("  four samples, then the ended agent: solved %d at %s tokens a question, p against samples alone %.2g" % (sum(solved(both)), format(round(mean(both)), ","), p_value(solved(both), solved(fresh))))
        mended = [row(q, run)["ended"] != "agent" for q in FELL]; print("  %d questions with a failed first answer: repairs solve %d" % (len(FELL), sum(mended)), end="")
        for k in (2, 3, 8):
            new = [any(w == "pass" for _, w in row(q, run)["fresh"]["tries"][:k]) for q in FELL]; print(", %d samples %d (p = %.2g)" % (k, sum(new), p_value(mended, new)), end="")
        print()
    (a, b), (c, d) = ended_by["first"], ended_by["second"]
    print("\nsolved in both runs by the agent and never by samples: %d, the other way round: %d" % (sum(w and y and not (x or z) for w, x, y, z in zip(a, b, c, d)), sum(x and z and not (w or y) for w, x, y, z in zip(a, b, c, d))))
    for way in ("climb", "fresh", "agent"):
        some = [r for r in HARDER.values() if r["inputs"] >= 10 and way in r["agrees"]]; print("further tests, %s: %d of %d solutions pass all" % (way, sum(r["agrees"][way] == r["inputs"] for r in some), len(some)))
    if (HERE / "worth-third.jsonl").exists():
        third()
    for name, gaps in GAPS.items():
        print("all %d runs, each question once, %s: agent %+d questions, p = %.2g" % (len(gaps), name, sum(map(sum, gaps)), sign_flip([sum(g) for g in zip(*gaps)])))


def third():
    """The third run by the plan of docs/PLAN.md: the agent with a limit of 10,000 tokens, ended by the tests, and samples with a limit of 15,000."""
    runs = {r["question"]: r for r in map(json.loads, open(HERE / "worth-third.jsonl"))}; assert sorted(runs) == HARD, "the third run is not whole"; print("\nthird run, %d questions" % len(runs))
    for name, price in PRICES.items():
        one, draws = [], []
        for q in HARD:
            cost = before = 0; r = runs[q]
            for prompt, completion in r["agent"]["requests"]:
                old = min(prompt, before); cost += (prompt - old) * price[0] + old * price[1] + completion * price[2]; before = prompt + completion
            one.append((bool(r["agent"]["passed"]), cost)); assert len(r["fresh"]["requests"]) == len(r["fresh"]["tries"])
            draws.append([(p * price[1 if n else 0] + o * price[2], how == "pass") for n, ((p, o), (_, how)) in enumerate(zip(r["fresh"]["requests"], r["fresh"]["tries"]))])
        if name == "all tokens alike":
            line("agent, limit of 10,000, ended by the tests", one); line("samples, limit of 15,000", [(any(x for _, x in t), sum(y for y, _ in t)) for t in draws])
        key = "agent limit of 10,000, ended, " + name; GAPS[key].append(beside(key, one, draws, True))


if __name__ == "__main__":
    main()
