#!/usr/bin/env python3
import atexit, json, os, shutil, signal, subprocess, sys, tempfile, time
home = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "."); mate = os.environ.get("MATE_PY") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mate.py")
tmp = tempfile.mkdtemp(prefix="recovery-"); atexit.register(shutil.rmtree, tmp,
    ignore_errors=True); task, check, worker, flag = [os.path.join(tmp, n) for n in ("task.md", "check.sh",
    "worker.sh", "ran")]
open(task, "w").write("recover\n"); open(check, "w").write("#!/bin/sh\nexit 0\n"); os.chmod(check, 0o755); open(worker,
    "w").write("#!/bin/sh\nif [ -e %s ]; then exit 0; fi\ntouch %s\nsleep 30\n" % (flag,
    flag)); os.chmod(worker, 0o755)
env = dict(os.environ, MATE_HOME=home, MATE_BY="recovery-check",
    PYTHONDONTWRITEBYTECODE="1"); run = lambda *a: subprocess.run([sys.executable, mate, "--home", home] + list(a),
    env=env, capture_output=True, text=True)
if run("job", "new", "recovery", "--title", "recovery", "--task", task, "--check", check, "--worker", worker,
    "--tries", "1", "--timeout", "60").returncode or run("spawn", "recovery").returncode: sys.exit(1)
record, pidfile = os.path.join(home, "record.jsonl"), os.path.join(home, "jobs", "recovery", "out",
    "runner.pid"); deadline = time.time() + 10
while time.time() < deadline and not (os.path.exists(flag) and os.path.exists(pidfile)): time.sleep(0.05)
pid = int(open(pidfile).read().split()[0])
os.killpg(os.getpgid(pid), signal.SIGKILL); time.sleep(0.2)
if run("spawn", "recovery").returncode: sys.exit(1)
deadline = time.time() + 20; rows = []
while time.time() < deadline:
    try: rows = [json.loads(line) for line in open(record) if line.strip()]
    except ValueError: sys.exit(1)
    if any(r.get("kind") == "job.verdict" and (r.get("data") or {}).get("verdict") == "pass" for r in rows): break
    time.sleep(0.05)
else: sys.exit(1)
if any(r.get("state") == "processing" or (r.get("data") or {}).get("state") == "processing" for r in rows): sys.exit(1)
