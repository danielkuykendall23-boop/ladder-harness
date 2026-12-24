"""The locked room: a container without a network in which everything the model wrote runs. The only file
that starts docker. `python3 -m ladder.room --sweep` ends the rooms that a stopped run left behind."""
from __future__ import annotations

import contextlib
import dataclasses
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from . import Fault, command_line

INSIDE = str(pathlib.Path(__file__).resolve().with_name("inside.py"))
ENVIRONMENT = ["-e", "PATH=/usr/local/bin:/usr/bin:/bin", "-e", "HOME=/tmp", "-e", "LANG=C.UTF-8"]
LABEL = "ladder-room"
KEPT = 1048576  # bytes of an output that are kept whole
TAIL = 32000  # and of a longer one's end: 8,000 characters of any kind
GRACE = 30  # seconds docker may take on top of a command's own
FILE = 64 << 20  # bytes a file may grow to in the room
# The room's first process waits for ever. It is bash, since bash collects ended children nobody waits for.
FIRST = "while :; do sleep 1000; done 2>/dev/null"
# Around every command: when it is over, all that still runs in the room is killed, whatever session it is in.
AROUND = 'python3 -I -B /inside.py run "$@"; code=$?; kill -KILL -- -1 2>/dev/null; exit $code'


@dataclasses.dataclass
class Ran:
    code: int  # below zero: the signal that ended it
    output: str  # all it printed, errors too; of a long one the first KEPT and the last TAIL bytes
    timed_out: bool
    size: int = 0  # bytes it printed when that was more than KEPT
    lost: tuple = (0, 0)  # the lines and characters left out of the output


class Room:
    """`with Room(settings, mounts) as room`: mounts are (path here, path in the room, may it be written
    to). Nothing else in it can be written to but /tmp and /dev/shm, which lie in the room's own memory."""

    def __init__(self, settings, mounts, processes=256, megabytes=2048):
        self.settings, self.mounts = settings, mounts
        self.processes, self.memory = str(processes), "%dm" % megabytes
        self.name = "%s-%d-%s" % (LABEL, os.getpid(), uuid.uuid4().hex[:12])

    def __enter__(self):
        mounts = ["--volume=%s:%s:%s" % (here, there, "rw" if writable else "ro")
                  for here, there, writable in [(INSIDE, "/inside.py", False), *self.mounts]]
        words = [
            "run", "-d", "--name", self.name, "--label", LABEL, "--network", "none", "--log-driver", "none",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--read-only", "--tmpfs", "/tmp:size=256m,mode=1777,exec", "--ulimit", "fsize=%d" % FILE,
            "--user", "%d:%d" % (os.getuid(), os.getgid()),
            "--pids-limit", self.processes, "--memory", self.memory, "--memory-swap", self.memory,
            "--cpus", str(min(4, os.cpu_count() or 1)), *mounts, *ENVIRONMENT,
            "--pull", "never", "--entrypoint", "/bin/bash", self.settings.image, "-c", FIRST]
        try:
            started = _docker(*words)
            if started.returncode != 0:
                raise Fault("room", "the room did not start: %s Is the image there? If not: docker pull %s"
                            % (started.stderr, self.settings.image))
        except BaseException:  # Ctrl C too: the room may stand already
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        _docker("rm", "-f", self.name)

    def run(self, argv, seconds, cwd="/", stdin=None):
        """Run a command in the room. When it ends or its time is up, all that it started is ended with it.
        Whatever it does to the room or to what `inside.py` says is its own doing; only docker can be at fault."""
        words = ["docker", "exec", "-w", cwd] + ["-i"] * (stdin is not None)
        words += [self.name, "/bin/bash", "-c", AROUND, "room", str(seconds), *argv]
        with tempfile.TemporaryFile() as given, ThreadPoolExecutor() as beside:
            given.write((stdin or "").encode())
            given.seek(0)
            with subprocess.Popen(words, stdin=given, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
                guard = threading.Timer(seconds + GRACE, process.kill)
                guard.start()
                try:
                    errors = beside.submit(_collect, process.stderr)
                    output, size, lost = _collect(process.stdout)
                    said = errors.result()[0].splitlines()
                    code = process.wait()
                finally:
                    guard.cancel()
                    process.kill()  # after Ctrl C too, or the reader beside would wait for the command
        end = said[-1] if said else ""
        if code == 0 and re.fullmatch(r"late|-?\d{1,3}", end):
            return Ran(-9 if end == "late" else int(end), output, end == "late", size, lost)
        # The command ended or stopped the program that watches over it, or the room; or docker ran nothing.
        if "began" not in said or _docker("restart", "-t", "0", self.name).returncode != 0:
            raise Fault("room", "the room does not answer: %s Does the image have bash and python3?" % end)
        return Ran(128 - code if code > 128 else -9, output, code == -9, size, lost)


def _collect(stream):
    """An output of any length in little memory: (text, its bytes when it was cut, (lines, characters) left out)."""
    head, tail, size, lines, characters = stream.read(KEPT), b"", 0, 0, 0
    while piece := stream.read(65536):
        size += len(piece)
        tail += piece
        gone, tail = tail[:-TAIL], tail[-TAIL:]
        lines += gone.count(b"\n")
        characters += len(gone.decode("utf-8", "replace"))
    size = size and size + len(head)
    return (head + tail).decode("utf-8", "replace"), size, (lines, characters)


def _docker(*words):
    try:
        return subprocess.run(["docker", *words], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=120)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Fault("room", "docker does not answer, is it installed and running? %s" % error)


@contextlib.contextmanager
def scratch():
    """A folder that is gone afterwards, whatever a command left in it: folders locked, or thousands deep."""
    folder = tempfile.mkdtemp(prefix="ladder-")
    try:
        yield pathlib.Path(folder)
    finally:
        subprocess.run(["/bin/sh", "-c", 'chmod -R u+rwX "$0"; rm -rf "$0"', folder], stderr=subprocess.DEVNULL)


def sweep():
    """End every room whose run is no longer there; returns their names."""
    found = _docker("ps", "-a", "--filter", "label=" + LABEL, "--format", "{{.Names}}").stdout.split()
    lost = [name for name in found if not os.path.exists("/proc/" + name.split("-")[2])]
    if lost:
        _docker("rm", "-f", *lost)
    return lost


if __name__ == "__main__":
    if sys.argv[1:] != ["--sweep"]:
        sys.exit("usage: python3 -m ladder.room --sweep")
    command_line(lambda: print("rooms ended: %d" % len(sweep())))
