# The Ladder

**Do small coding tasks need an AI agent? With one small model, on short Python tasks that show their tests, about 9 in 10 runs didn't.**

**[Read the paper (PDF)](docs/paper.pdf)** | [How it was built](docs/HOW.md) | [All results](docs/RESULTS.md) | [Every run](records/README.md)

The Ladder is a coding harness for small language models on your own computer. It starts with the cheapest step and climbs only when a test fails: one answer, then a repair, and an agent only for what is left.
Measured with Qwen3.5-4B on one NVIDIA DGX Spark, on 257 MBPP questions that show their tests:

- **A third of the tokens.** 3,549 tokens per question in the best run and 3,734 on average over three. The paper of [HarnessMM](https://github.com/microsoft/HarnessMinusMinus), by researchers at Microsoft and Tsinghua University, reports 10,610 for the same model, a number I did not reproduce.
- **More questions solved.** 96.1% in the best run, 95.8% on average and 94.0% within HarnessMM's limit of 300 seconds, where HarnessMM reports 91.8% in its main study and up to 95.3% in others. On 257 questions a gap of that size can be chance (p = 0.39), but the gap in tokens is not.
- **Few agents.** One answer and at most two repairs solve 88.8% of the runs, before any agent starts.
- **Fast.** Half of the runs end within 7 seconds.
- **Small.** 1,179 lines of Python, standard library only. The program it comes from had 17,630, most of them for keeping records and running jobs.

<img src="docs/tokens.png" width="560" alt="Tokens used per small coding problem, one dot for 100 tokens, all with Qwen 3.5 4B on 257 MBPP questions. Codex 129,550 tokens and 91.8% solved, DeepSeek Harness 53,980 and 90.3%, HarnessMM 10,610 and 91.8%, The Ladder 3,549 and 96.1%.">

*MBPP is a public set of short Python tasks. Token counts include prompts and completions. The picture shows the best run of the ladder, and the other three as HarnessMM's paper reports them. It looks different when the tests are hidden, see [where it ends](#what-it-is-made-for-and-where-it-ends).*

## How it works

1. The model answers once.
2. The ladder runs the answer on the tests that the task shows.
3. If one fails, the model sees the output and may repair its answer, at most twice.
4. If the tests still fail, an agent starts: the same model in a loop with a shell. Its last file is submitted without a check.

What each step costs and adds on MBPP, over all 771 runs (257 questions, three times each):

| step | runs that reach it | solved so far | tokens per solved run at this step |
| --- | --- | --- | --- |
| first answer | 771 | 79.0% | 528 |
| at most two repairs | 162 | 88.8% | 7,419 |
| agent | 86 | 95.8% | 36,915 |

The agent takes 69% of all tokens. Without it the ladder solves 87.9% within 300 seconds, for 1,148 tokens per question. DeepSeek Harness, an agent that runs the same model, is reported at 90.3% for 53,980.

What the model writes runs in a [locked container](docs/ROOM.md) without a network.

## When is an agent worth it?

Where the cheap steps have failed, I compared the agent with the simplest alternative: asking the model again until the tests pass. Three runs, on 124 MBPP questions outside the 257 above.

- **For the same tokens there is no significant difference.** With only about 2,000 tokens to spend on a question, asking again is ahead.
- **For the same price the agent leads**, once completion tokens cost about five times as much as prompt tokens (p = 0.030 over all three runs, at a limit of 10,000 tokens). I applied the prices after two runs and planned a third to test them. It shows the lead again, 55 against 46, but does not confirm it by itself (p = 0.22).
- **The agent keeps working after it is done.** When it solved a question, about 40% of its tokens came after its file had already passed the visible tests. `--stop-shown` ends it there.
- **Eight new samples solved more than the two repairs**, 91 and 86 of 193 against 69 and 68, for about 15% more tokens. On further tests, generated for the second run, they did not, 40 against 43.

[The paper](docs/paper.pdf) has every table. [docs/PLAN.md](docs/PLAN.md) has the predictions that were committed before and during the runs, also those that failed. `python3 study/count.py` counts nearly all of it again from [records/practice/](records/README.md), and the head of [study/worth.py](study/worth.py) says how to run it again.

## Beside HarnessMM

HarnessMM is made for many kinds of tasks and starts with an agent. The ladder is made for small ones and starts without. Every row uses the same model.

| set | program | tokens per question | model calls per question | solved | within 300 seconds | measured by |
| --- | --- | --- | --- | --- | --- | --- |
| MBPP, 257 questions, tests visible | the ladder, best run | 3,549 | 2.2 | 96.1% | 94.6% | me |
| | the ladder, mean of three runs | at least 3,734 | 2.3 | 95.8% | 94.0% | me |
| | HarnessMM on DeepSeek Harness | 10,610 | 4.2 | 91.8% | the same | its authors |
| | HarnessMM, second study | 13,170 | not given | 93.8% | the same | its authors |
| | HarnessMM, second study, decision graphs written but not executed | 16,190 | not given | 95.3% | the same | its authors |
| | HarnessMM on Codex | 49,220 | 5.4 | 90.7% | the same | its authors |
| HumanEval, 98 questions, tests hidden | an earlier version of the ladder, best of 17 runs | 2,849 | 1.9 | 89.8% | 88.8% | me |
| | the ladder, mean of three runs | 1,553 | 1.5 | 82.3% | 82.3% | me |
| | HarnessMM on DeepSeek Harness, mean of three runs | at least 6,231 | 4.9 | 89.5% | the same | me |
| | HarnessMM on DeepSeek Harness | 11,620 | 4.2 | 85.7% | the same | its authors |
| | HarnessMM on Codex | 47,020 | 5.1 | 90.8% | the same | its authors |

On MBPP the ladder uses 35% of the tokens of HarnessMM's main study and 28% of those of its second. Within 300 seconds no difference in accuracy there is significant.

How to read it:

- **On MBPP both programs see the tests that decide.** Solved means that the visible tests pass.
- **The ladder has no limit per question**, HarnessMM stops after 300 seconds. The column "within 300 seconds" counts my longer runs as failed.
- **Some questions may differ**, about 100 of the 257 and 40 of the 98. The draw depends on how the questions are named, which I did not find in HarnessMM's repository.
- **The 17 HumanEval runs were made with five versions**, and I knew the earlier totals each time. The program in `ladder/` is the last one, the row with 82.3%.

[docs/RESULTS.md](docs/RESULTS.md) has every run, the significance tests and how each number was measured.

## Try it

You need Linux, Docker, Python 3.10 or newer, and a server for the model. I used [vLLM](https://github.com/vllm-project/vllm)
([how to install it](https://docs.vllm.ai/en/latest/getting_started/installation.html)). It fetches the model at its first start, about 9 GB, and
needs a graphics card with room for that and some more:

```
vllm serve Qwen/Qwen3.5-4B \
  --max-model-len 32768 \
  --reasoning-parser qwen3 \
  --tool-call-parser qwen3_xml \
  --enable-auto-tool-choice
```

Without the two `tool` options the agent's commands may never arrive. When the server is up, in a second terminal, in this folder:

```
docker pull python:3.12-slim
python3 -m ladder "Write a function add(a, b) that adds two numbers.
assert add(1, 2) == 3"
```

The answer is in `out/solution.py`, and the whole conversation in `out/talk.jsonl`. The `assert` line is the visible test.
`python3 -m ladder --help` lists the settings, such as another server or model.

## What it is made for, and where it ends

- **Small tasks that show their tests.** There it solves 96.1% in its best run and 95.8% on average, for about a third of the tokens that HarnessMM reports. Large projects are not measured yet.
- **Measured on one small model.** The numbers are for Qwen3.5-4B. You can point the ladder at another model and [measure your own](docs/RESULTS.md#make-your-own-row).
- **It is as good as the tests it sees.** On the stricter tests of EvalPlus, which cover 224 of the MBPP questions, 77.8% of the runs still pass, 10 points more than after the first answer.
- **Hidden tests are the open problem.** The ladder only climbs when a test fails, so it cannot notice a fault that no test shows. Of the 52 HumanEval runs it did not solve, 31 had passed every visible test and 15 had none that the program can read. HarnessMM solves more there, 89.5% against 82.3% for the ladder, which uses about a quarter of the tokens.
- **Both sets are public and old.** The model may have seen their questions in training. That holds for every row in the table.

## Read more

- [The paper](docs/paper.pdf), *The Ladder: Do Small Coding Tasks Need an Agent?*
- [docs/RESULTS.md](docs/RESULTS.md): the tables, how to read them, and how to measure your own model
- [docs/HOW.md](docs/HOW.md): how it was made, and the mistakes on the way
- [docs/PLAN.md](docs/PLAN.md): the plan of the paper's main test, written before and during its runs
- [docs/ROOM.md](docs/ROOM.md): the locked container, and what it does not stop
- [CREDITS.md](CREDITS.md): whose work it stands on

Made by Daniel Kuykendall in December 2026. The idea of the ladder, the goal, the rules and the choice of design are mine. I developed further ideas together with AI agents and guided them through the work. They wrote the code and its tests, ran the measurements, reviewed the work and drafted much of the text.

The code is free to use under the [MIT license](LICENSE).
