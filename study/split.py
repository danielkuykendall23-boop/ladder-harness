"""How many of the tokens were read by the model (prompt) and how many it wrote (completion), for the 124 questions that two repairs had not solved, in both runs. From the saved talks, one line a question to standard output:
    split.py RECORDS TALKS ON_TALKS AGAIN_TALKS > records/practice/worth-split.jsonl
RECORDS is records/practice/, the talks are those of the first run, of its attempts that went on for an hour, and of the second run. They are not in this repository.
Each pair is [prompt, completion]: the first four fresh answers, all of them, and the agent. The sums have to be those of the records, or nothing is written."""
import json, pathlib, sys  # noqa: E401


def used(folder, question):
    """The usage that the server gave for every answered request, by way, in the order they came."""
    ways, way = {}, None
    for line in map(json.loads, open("%s/%s.jsonl" % (folder, question.split("/")[1]))):
        if "arm" in line:
            way = line["arm"]
        elif "reply" in line and line["status"] == 200:
            usage = json.loads(line["reply"])["usage"]; ways.setdefault(way, []).append((usage["prompt_tokens"], usage["completion_tokens"]))
    return ways


records, talks, on_talks, again_talks = sys.argv[1:]
rows = lambda name: {r["question"]: r for r in map(json.loads, open(pathlib.Path(records) / name))}
first, on, again = rows("worth.jsonl"), rows("worth-on.jsonl"), rows("worth-again.jsonl"); total = lambda some: [sum(x) for x in zip(*some)]
for question in [q for q, r in again.items() if r["was"] == "agent"]:
    had, more, second = used(talks, question), used(on_talks, question) if question in on else {}, used(again_talks, question); longer = on.get(question, {}); line = {"question": question}
    fresh = had["fresh"] + more["fresh"] if "fresh" in longer else had["fresh"]  # it went on where it had stopped, the agent started over
    for run, answers, agent, row in (("first", fresh, more["agent"] if "agent" in longer else had["agent"], {**first[question], **longer}), ("second", second["fresh"], second["agent"], again[question])):
        line[run] = {"four": total(answers[:4]), "fresh": total(answers), "agent": total(agent)}
        assert sum(line[run]["fresh"]) == row["fresh"]["tokens"] and sum(line[run]["agent"]) == row["agent"]["tokens"] and sum(line[run]["four"]) == sum(t for t, _ in row["fresh"]["tries"][:4]), (question, run)
    print(json.dumps(line))
