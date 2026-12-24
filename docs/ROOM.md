# The locked room

The model writes code, and somebody has to run it. Each answer is tried in a Docker container that is started for it and removed after it, and
the agent works in one of its own from its first command to its last. In the code the container is a `Room` (`ladder/room.py`), and the small program that works inside it is
`ladder/inside.py`.

## What the room does

| What | How |
|---|---|
| No internet, no local network | `--network none` |
| No special rights, and no way to get them | `--cap-drop ALL`, `--security-opt no-new-privileges` |
| Not root | it runs as your own user. Do not start the program as root or with `sudo`: then the room is root too |
| Limits | on processes, memory, the size of a file and of `/tmp`, and at most 4 processors |
| Cannot fill Docker's log | `--log-driver none`: no log is kept |
| Cannot change the answer it is checking | the folder with the answer is mounted read only (with `--stop-shown` the agent's own folder is not) |
| Never fetches an image by itself | `--pull never`: you pull the image once, on purpose |
| Leaves nothing running | when a command has ended, everything it started is ended too, even what moved into a session of its own |
| Does not excuse the model | if a command breaks its own room, or writes where the room says how it ended, that counts against the model. Only a failure of Docker itself does not |

What comes back from a room is cut to a fixed size and read as if the model had written it.

Ctrl C ends the room too. A closed terminal, or a program that is killed, leaves it behind. `python3 -m ladder.room --sweep` ends every such room. Its
folder, named `ladder-...`, stays in the folder for temporary files.

## What the room does not protect against

- A container shares the kernel of your machine. It is a strong wall and not a separate computer. If you test models you believe to be
  hostile, use a virtual machine.
- The hidden test of a benchmark runs in the same Python process as the answer it tests. An answer that was written to cheat can report a
  pass, and two lines are enough: it can replace what the test uses. We tried that, and it works. A pass means that the test ran to its end in a
  process that the answer controls. The scorer published with HumanEval has the same limit.
- One file cannot grow without limit, but many files can. In the agent's room a model that wants to fill your disk still can.
- If Docker is set up to use a proxy, it puts the proxy's address into every container, with its password if there is one. Code in the room can read
  that, and what the agent prints goes to the model's server.

## Try it

    python3 -m ladder "Write a function add(a, b) that adds two numbers.
    assert add(1, 2) == 3"
    docker ps            # while the answer is tried: one container, named ladder-room-...
    docker ps -a         # after it: gone
