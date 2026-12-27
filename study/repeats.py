"""How often the model repeats itself after a failure: the first repair and the first fresh answer of each of the 193 questions, against the first answer that had failed. From the saved talks of the first run, one line a question to standard output:
    repeats.py TALKS records/practice/worth.jsonl > records/practice/worth-repeats.jsonl
The talks themselves (runs/worth/ beside worth.py after a run, 26 MB) are not in this repository.
Same code: the same text once comments, docstrings and white space are taken out. Same result: what came out for the example that failed, word for word; null where the new answer passed."""
import json, re, sys  # noqa: E401


def code(text):
    m = re.search(r"```(?:python)?\n(.*?)(?:```|$)", text, re.S); text = m[1] if m else text
    return re.sub(r"\s+", " ", re.sub(r"#.*", "", re.sub(r'""".*?"""|\'\'\'.*?\'\'\'', "", text, flags=re.S))).strip()


def answers(file):
    """The checked answers of each way in the order they came: (code, verdict, what the check said)."""
    ways, way, reply = {"climb": [], "fresh": []}, "climb", None
    for line in map(json.loads, open(file)):
        if "arm" in line:
            way = line["arm"]
        elif "request" in line:
            reply = None
        elif "reply" in line and line["status"] == 200:
            reply = json.loads(line["reply"])["choices"][0]["message"].get("content") or ""; ways.setdefault(way, []).append(None)
        elif "check" in line and reply is not None:
            ways[way][-1] = (code(reply), line["check"], line["said"])  # the last block tried is the one that counts
    return {w: [a for a in some if a] for w, some in ways.items()}


for row in map(json.loads, open(sys.argv[2])):
    if row.get("ended") in ("repair", "agent"):
        got = answers("%s/%s.jsonl" % (sys.argv[1], row["question"].split("/")[1])); first = got["climb"][0]; line = {"question": row["question"]}
        for name, some in (("repair", got["climb"][1:]), ("fresh", got["fresh"])):
            line[name] = {"same_code": some[0][0] == first[0], "same_result": None if some[0][1] == "pass" else some[0][2] == first[2]} if some else None
        print(json.dumps(line))
