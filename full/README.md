# The large program

This is the program that ran the test questions for the row `the ladder` on December 22, 2026. Its build is named p17-18s. The two rows of
December 21 (`ladder, ...` in [the results](../docs/RESULTS.md)) came from the build before it, which is not here.

[The short program](../README.md) is the same idea, written again. If you want to use the ladder or read how it works, take that one. This folder
is here so that you can look at the code behind the numbers. It is 17,630 lines of Python, and most of them are not the ladder: they keep
records, run many jobs, watch agents and measure.

**Never leave out `--room`: without it this program runs the model's commands on your own machine, with your rights.**

| part | what it does |
| --- | --- |
| `mate.py` | the door: makes a job, runs it until its check passes, writes each step into a record in which every line holds the sum of the one before |
| `ladder.py`, `examples.py` | the cheap steps: ask once, try the examples the task shows, repair at most twice |
| `arm.py` | the agent: a model with one tool, a command line. `steps.py` and `hint.py` help it |
| `room-docker`, `room-python` | the locked container that model code runs in |
| `yard.py`, `jobcheck/`, `redact.py` | the runner for measured runs: a plan, a list of runs chained like the record, tables |
| `watch.py` | the watcher: marks what looks wrong in an agent's work |
| `climb.py`, `climb/` | the tuning: tries one small change to the agent's instructions at a time |
| `proof/` | the setup check that has to pass before a measured run |
| `switches.json`, `models/` | the 36 switches, and the settings for each model |
| `loop.py`, `walls-available/` | the long running session of a lead agent, and small programs that can refuse a command |
| `compare/`, `workers/`, `pages/`, `bin/`, the rest | reports, starters for other agents, and small helpers |

## Start it

You need Linux, Docker, Python 3.10 or newer, and the model server of [the front page](../README.md#try-it). The container uses the image
`vllm/vllm-openai:qwen4`. It has to be on your machine already, since a start never fetches one, and we have not checked that it can still be
had. For another image, change the line `IMAGE` in `room-docker`. It needs Python at `/usr/bin/python3.12`. Then, in this folder:

```
F=$PWD; H=/tmp/ladder-home; URL=http://127.0.0.1:8000/v1/chat/completions; M=Qwen/Qwen3.5-4B
PLAIN='{"chat_template_kwargs":{"enable_thinking":false}}'; THINK='{"chat_template_kwargs":{"enable_thinking":true}}'
printf 'Write a function add(a, b) that adds two numbers.\nassert add(1, 2) == 3\n' > /tmp/task.md
printf '#!/bin/sh\npython3 -c "from solution import add; assert add(20, 3) == 23"\n' > /tmp/check.sh; chmod +x /tmp/check.sh
python3 mate.py --home $H init
python3 mate.py --home $H job new add --title "add two numbers" --task /tmp/task.md --check /tmp/check.sh \
  --path /usr/local/bin:/usr/bin:/bin --tries 1 --model-url $URL --model $M --answer-tokens 8000 --extra "$PLAIN" \
  --worker "python3 $F/arm.py --url $URL --model $M --seconds 600 --answer-tokens 8000 --extra '$PLAIN' --drop-line3" \
  --ladder --ladder-tokens 40000 --keep-no-public --prose-examples --keep-given \
  --think-no-public --think-extra "$THINK" --think-tokens 2500 --room $F/room-docker
python3 mate.py --home $H run add
```

The answer is then in `/tmp/ladder-home/jobs/add/work/solution.py`. `python3 mate.py --home $H page` lists every command.

**What was tried from this folder:** every file compiles, and `init`, `page` and `job new` without its last option, `--room`, work. The room and
`run` were not tried from here. We put these lines together from the code.

## What it cannot do

- **Repeat our measured runs from this folder alone.** `yard.py` wants a passed setup check. That check, and `climb.py`, want the question sets, the
  tests, the plan pages and a script that guards the heat of our machine. None of them is here.
- It is no ready product. It was built for one machine, and `install.sh` was not tried from here.
- What the front page says of the short program's limits holds here too, and so does [what the container does not stop](../docs/ROOM.md).

`SUMS` holds the sum of each file. It names the four files we edited, in 11 lines, to take out folder names of ours and a benchmark's test lines, and
the five we left out. That these are the files that ran is our word: the published records do not hold the sums.

Comments point to rules like `P17 F.4`. Those are plan pages of ours, not here. `first mate` is the lead agent, `owner` the person,
`he164` HumanEval and `mbpp427` MBPP. AI agents wrote this code. Some texts inside are older than
the final run and were wrong by then: `yard.py` prints that HarnessMM's model is not ours, and `compare/endrun.py` that the split is the published
one. It is the same model, and HarnessMM's list of questions is not published.
