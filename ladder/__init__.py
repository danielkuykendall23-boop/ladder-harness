"""Solve one small programming task with a local model: answer once, check against the task's own examples,
repair at most twice, and only then let an agent work on it."""
import signal
import sys


class Fault(Exception):
    """Something other than the model went wrong, and the run is not counted; `whose` is "server", "room" or
    "folder". The text is one line for the user."""

    def __init__(self, whose, text):
        super().__init__(" ".join(text.split())[:500])
        self.whose = whose


def command_line(main):
    """Run a program's `main`; Ctrl C and TERM end it and its room, and what ended it early is said in one line."""
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("stopped")
    except (Fault, OSError, UnicodeError) as fault:  # a file named on the command line is not there, or no text
        sys.exit(str(fault))
