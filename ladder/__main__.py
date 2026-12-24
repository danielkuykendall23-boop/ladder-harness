"""python3 -m ladder "task text" --url ... --model ...   solves one task and says how it ended."""
import argparse
import dataclasses
import json
import pathlib
import typing

from . import command_line
from .solve import Settings, look, solve


def main():
    parser = argparse.ArgumentParser(prog="ladder", description="Solve one task with a local model.")
    tasks = parser.add_mutually_exclusive_group(required=True)
    tasks.add_argument("task", nargs="?", help="the task's text")
    tasks.add_argument("--file", type=pathlib.Path, help="a file that holds the task's text")
    parser.add_argument("--out", default="out", help="folder for solution.py and talk.jsonl (default: out)")
    words = typing.get_type_hints(Settings, include_extras=True)
    for name, default in dataclasses.asdict(Settings()).items():
        option = {"default": default, "help": words[name].__metadata__[0]}
        if isinstance(default, bool):
            option["action"] = "store_true"
        else:
            option["type"] = int if name == "seed" else json.loads if isinstance(default, dict) else type(default or "")
            option["help"] += "" if default is None else " (default: %s)" % json.dumps(default)
        parser.add_argument("--" + name.replace("_", "-"), **option)
    given = vars(parser.parse_args())
    task, file, out = (given.pop(name) for name in ("task", "file", "out"))
    settings = Settings(**given)
    task = file.read_text(encoding="utf-8") if file else task
    look(settings)
    row = solve(task, settings, out=out)
    print(json.dumps(row, indent=1))
    print(row["said"] or "ended: %s (%s)" % (row["ended"], row["why"]))
    made = pathlib.Path(out, "solution.py").exists()
    if not made:
        print("no solution.py was made")
    elif row["ended"] == "agent" and row["why"] != "shown":
        print("solution.py was not seen to hold the task's examples")
    print("all that was said: %s/talk.jsonl" % out)
    return 1 if row["error"] or not made else 0


if __name__ == "__main__":
    command_line(main)
