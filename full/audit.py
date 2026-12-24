#!/usr/bin/env python3
"""audit.py TASK_DIR: pre-audit a task, its check and its hint shape (P16 25.1, P17 A.23).

A task in P12 layout (task.md, start/, check/run, answers.txt or none) needs no `hint_shape` file; one that is there
must name a shape the build knows. The expected values are `expected` and the lines of answers.txt: none may appear in
task.md, start/ or the check's output, start/ must fail the check and solution/ must pass it."""
import os
import shutil
import subprocess
import sys
import tempfile


def files(top):
    found = []
    for root, dirs, names in os.walk(top):
        dirs.sort()
        for name in sorted(names):
            found.append(os.path.join(root, name))
    return found


def read(path, default=""):
    try:
        with open(path, "rb") as handle:
            return handle.read().decode("utf-8", "replace")
    except OSError:
        return default


def overlay(src, work):
    if not os.path.isdir(src):
        return
    shutil.copytree(src, work, dirs_exist_ok=True)


def run_check(check, work):
    if not check or not os.path.isfile(check):
        return 127, "check/run is missing"
    box = tempfile.mkdtemp(prefix="audit-box-")
    try:
        env = dict(os.environ, HOME=box, PYTHONDONTWRITEBYTECODE="1", LANG="C.UTF-8")
        try:
            proc = subprocess.run([check, work], cwd=box, env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
            return proc.returncode, proc.stdout.decode("utf-8", "replace")
        except (OSError, subprocess.SubprocessError) as error:
            return 126, str(error)
    finally:
        shutil.rmtree(box, ignore_errors=True)


def candidate(start, solution, with_solution):
    work = tempfile.mkdtemp(prefix="audit-work-")
    overlay(start, work)
    if with_solution:
        overlay(solution, work)
    return work


def audit(task_dir):
    task_id = os.path.basename(os.path.abspath(task_dir))
    task_md = os.path.join(task_dir, "task.md")
    start = os.path.join(task_dir, "start")
    solution = os.path.join(task_dir, "solution")
    check = os.path.join(task_dir, "check", "run")
    shapes = ("clean", "today", "product", "none", "failing-input")
    if os.path.exists(os.path.join(task_dir, "hint_shape")):
        shape = read(os.path.join(task_dir, "hint_shape")).strip()
        if shape not in shapes:
            return False, "hint shape %r is none of %s" % (shape, ", ".join(shapes))
    needles = [x for x in [read(os.path.join(task_dir, "expected")).rstrip("\n")] + read(
        os.path.join(task_dir, "answers.txt")).split("\n") if x.strip()]
    texts = [("task.md", read(task_md))] + [(os.path.relpath(p, task_dir), read(p)) for p in files(start)]
    for where, text in texts:
        if any(n in text for n in needles):
            return False, "expected value appears in %s" % where
    if not os.path.isfile(task_md) or not os.path.isdir(start):
        return False, "task.md or start/ is missing"
    null_work = candidate(start, solution, False)
    try:
        code, out = run_check(check, null_work)
        if code == 0:
            return False, "null solution passed"
        if any(n in out for n in needles):
            return False, "expected value appears in the check output"
    finally:
        shutil.rmtree(null_work, ignore_errors=True)
    if os.path.isdir(solution):
        ref_work = candidate(start, solution, True)
        try:
            code, out = run_check(check, ref_work)
            if code != 0:
                return False, "reference solution failed"
            if any(n in out for n in needles):
                return False, "expected value appears in the check output"
        finally:
            shutil.rmtree(ref_work, ignore_errors=True)
    return True, None


def main(argv):
    if len(argv) != 2:
        sys.stderr.write("usage: audit.py TASK_DIR\n")
        return 2
    task = argv[1]
    task_id = os.path.basename(os.path.abspath(task))
    try:
        ok, why = audit(task)
    except (OSError, ValueError) as error:
        ok, why = False, str(error)
    if ok:
        print("accepted %s" % task_id)
        return 0
    print("rejected %s %s" % (task_id, why))
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
