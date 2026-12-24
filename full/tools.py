#!/usr/bin/env python3
"""tools.py START: write START/TOOLS.md from the executable commands in START/tools/."""
import os
import sys


def refuse(why, road):
    sys.stderr.write("refused: %s. Do: %s\n" % (why, road))
    return 2


def main(argv):
    if len(argv) != 2:
        return refuse("tools.py takes START", "run tools.py START")
    start = argv[1]
    tools = os.path.join(start, "tools")
    if not os.path.isdir(tools):
        return refuse("no tools folder in %s" % start, "make %s/tools first" % start)
    rows = []
    for name in sorted(os.listdir(tools)):
        if any(ch.isspace() for ch in name):
            return refuse("tool name %r has white space" % name, "rename it without white space")
        path = os.path.join(tools, name)
        if name.startswith(".") or not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as handle:
                first = handle.readline().rstrip("\r\n")
        except (OSError, UnicodeError):
            return refuse("tool %s cannot be read" % name, "make each tool a plain UTF-8 file")
        if not first.startswith("# what:"):
            return refuse("tool %s has no # what: line" % name, "put # what: <one sentence> on its first line")
        what = first[len("# what:"):].strip()
        if not what:
            return refuse("tool %s has an empty # what: line" % name, "write what the tool does")
        rows.append("%s - %s - ./tools/%s" % (name, what, name))
    with open(os.path.join(start, "TOOLS.md"), "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(row + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
