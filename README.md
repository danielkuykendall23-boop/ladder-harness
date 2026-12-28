# The Ladder

**Do small coding tasks need an AI agent?** The paper, the code and every run.

**[Read the paper (PDF)](docs/paper.pdf)** | [How it was built](docs/HOW.md) | [All results](docs/RESULTS.md) | [Every run](records/README.md)

Ladder Harness lets a small language model on your own computer solve short Python tasks, fast and for few tokens. It asks the model once, lets it repair the answer if a visible test fails, and starts an agent only if the tests still fail.
Measured with Qwen3.5-4B on one NVIDIA DGX Spark:

- **About a third of the tokens.** On 257 MBPP questions the ladder uses 3,549 tokens per question in its best run and 3,734 on average over three. That is about a third of the 10,610 that the paper of [HarnessMM](https://github.com/microsoft/HarnessMinusMinus), by researchers at Microsoft and Tsinghua University, reports for the same model, a number we did not reproduce.
- **Accuracy holds up.** The ladder solves 96.1% in its best run, 95.8% on average and 94.0% within HarnessMM's limit of 300 seconds, where HarnessMM reports 91.8%. On 257 questions a gap of that size can be chance (p = 0.39). The gap in tokens is not.
- **Fast.** Half of the runs end within 7 seconds.
- **It needs visible tests.** On HumanEval, where the tests that decide are hidden, HarnessMM solves more: 89.5% in our own runs of it, against 82.3% for the ladder, which uses about a quarter of the tokens. The best of our 17 runs there solved 89.8%, with an earlier version of the program.

<img src="docs/tokens.png" width="560" alt="Tokens used per small coding problem, one dot for 100 tokens, all with Qwen 3.5 4B on 257 MBPP questions. Codex 129,550 tokens and 91.8% solved, DeepSeek Harness 53,980 and 90.3%, HarnessMM 10,610 and 91.8%, The Ladder 3,549 and 96.1%.">

*MBPP is a public set of short programming tasks. Token counts include prompts and completions. The picture shows the ladder's best run and the other three as HarnessMM's paper reports them.*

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

The agent takes 69% of all tokens. Without it the ladder solves 87.9% within 300 seconds, for 1,148 tokens per question. DeepSeek Harness, an agent
that runs the same model, is reported at 90.3% for 53,980.

What the model writes runs in a [locked container](docs/ROOM.md) without a network. The program is 1,179 lines of Python and its benchmark runner about
320, tests not counted, standard library only.

## When is an agent worth its tokens?

[The paper](docs/paper.pdf) asks if small coding tasks need an agent. Its answer for small tasks with visible tests: most don't. This section is about the rest. Where the cheap steps have failed and about 10,000 tokens can be spent, the agent beats asking again significantly for the same price once completion tokens cost about five times as much as prompt tokens. That holds over all three runs (p = 0.030), but the third, planned to test it, does not confirm it by itself (p = 0.22).
We compared the agent with resampling, which asks the model the same question again until the tests pass. Three runs, on 124 MBPP questions outside the 257 above that one answer and two repairs had left unsolved. One rule holds for both sides: no new request after
the limit, and what stands then is graded.

| | solved | tokens for each solved | resampling for the same tokens | resampling for the same price, completion tokens five times as dear |
| --- | --- | --- | --- | --- |
| runs one and two: agent as run, limit of 40,000 tokens | 72 and 72 | 44,515 and 44,617 | 67 and 70, which had ended with fewer tokens (p = 0.56) | 61 and 56 (p = 0.011) |
| runs one and two: agent, limit of 10,000, ended by the visible tests | 57 and 56 | 19,344 and 18,728 | 55 and 49 (p = 0.41) | 49 and 40 (p = 0.026) |
| run three, planned to test this: the same | 55 | 19,558 | 53 (p = 0.89) | 46 (p = 0.22) |

- **For the same tokens we found no significant difference** at any limit from 5,000 to 15,000, nor at 40,000, where resampling had ended with fewer tokens. With only about 2,000 tokens to spend on a question, resampling is ahead.
- **For the same price the agent leads**, because about 80% of its tokens are prompt tokens. We applied the prices after the first two runs, so we planned a third to test them. It shows the lead again, 55 against 46, but does not confirm it by itself (p = 0.22). Three of its four predictions held, and the one on prompt tokens that are sent again at a tenth failed (p = 0.081). Over all three runs with the limit of 10,000 it is
  p = 0.030 at five to one, p = 0.050 at four to one and p = 0.13 at two to one. With only 5,000 tokens to spend there is no significant lead. Four to one is the median of 322 paid models on OpenRouter ([records/prices.tsv](records/prices.tsv)), but three of the five sellers of Qwen3.5-4B that we found ask at most two to one.
- **It works on after it is done.** In the runs that it solved, 43% and 39% of its tokens came after its file had already passed the visible tests. Others have shown the same for other agents. Ending it there loses no question here.
- **A low limit makes each solved question cheaper**, and loses about a fifth of them. Resampling gets cheaper with a low limit too.
- **Each solves questions that the other does not.** The agent solved 11 in both of the first two runs that resampling never solved, and resampling 7 the other way round.
- **Eight samples also beat our own repairs, but not on further tests.** On the 193 questions with a failed first answer the two repairs solved 69 and 68, and eight new samples 91 and 86 (p = 0.014 and p = 0.036) for about 15% more tokens. On
  further tests, generated from the visible ones for the second run, it is 43 for the repairs and 40 for the samples. The repairs also save no tokens against starting the agent at once. They only add solved questions.

The common limits and the end by the tests were applied after the first two runs too, the last by replaying the recorded commands without the model. In the numbers of the ladder on this page the limit is 40,000 tokens and the tests do not end the agent.
`--stop-shown` ends it there, and `--agent-tokens 10000` sets the low limit.

Seven of the ten predictions for the second run were committed before it started and three while it ran, each marked with its time. Three of the ten failed: [docs/PLAN.md](docs/PLAN.md) tells every count. `python3 study/count.py` counts nearly all of this again from
[records/practice/](records/README.md). To run it again, see the head of [study/worth.py](study/worth.py). The replay ([study/stopped.py](study/stopped.py)) needs the saved talks, which are not here. The further tests come from [study/harder.py](study/harder.py).

## Beside HarnessMM

HarnessMM is made for many kinds of tasks and starts with an agent. [Its paper](https://arxiv.org/abs/2610.32813) reports two versions with our model
and, in two further studies, HarnessMM with parts of it switched off.

| set | program | tokens per question | model calls per question | solved | within 300 seconds | measured by |
| --- | --- | --- | --- | --- | --- | --- |
| MBPP, 257 questions, tests visible | the ladder, mean of three runs | at least 3,734 | 2.3 | 95.8% | 94.0% | us |
| | the ladder, best run | 3,549 | 2.2 | 96.1% | 94.6% | us |
| | HarnessMM on DeepSeek Harness | 10,610 | 4.2 | 91.8% | the same | its authors |
| | HarnessMM with its slow steps only, its own control | 15,040 | not given | 93.4% | the same | its authors |
| | HarnessMM, second study | 13,170 | not given | 93.8% | the same | its authors |
| | HarnessMM, decision graphs written but not executed, second study | 16,190 | not given | 95.3% | the same | its authors |
| | HarnessMM, earlier study | 16,150 | not given | 90.3% | the same | its authors |
| | HarnessMM on Codex | 49,220 | 5.4 | 90.7% | the same | its authors |
| HumanEval, 98 questions, tests hidden | the ladder, mean of three runs | 1,553 | 1.5 | 82.3% | 82.3% | us |
| | an earlier version, best of 17 runs over five versions | 2,849 | 1.9 | 89.8% | 88.8% | us |
| | HarnessMM on DeepSeek Harness, mean of three runs | at least 6,231 | 4.9 | 89.5% | the same | us |
| | HarnessMM on DeepSeek Harness | 11,620 | 4.2 | 85.7% | the same | its authors |
| | HarnessMM on Codex | 47,020 | 5.1 | 90.8% | the same | its authors |

On MBPP the ladder uses 35% of the tokens of HarnessMM's main study and 28% of those of its second. Within 300 seconds no difference in accuracy is significant (p = 0.39
against 91.8%, p = 0.14 against 90.3%, p = 0.69 against 95.3%, Fisher's exact test). On the stricter tests of EvalPlus the ladder still solves 77.8% of the 224 MBPP questions they cover, with no limit of
time, and 76.6% of 97 HumanEval questions.

Before you quote a number:

- **HarnessMM's numbers are from its paper, except one row.** For HumanEval its authors publish the setup, so we ran that too, with a driver of our own ([docs/RESULTS.md](docs/RESULTS.md)). In the
  other rows the model, the sets, the number of questions, the published seed and the way tokens are counted are the same. The draw of the
  questions also depends on how they are named, which we did not find in their repository, so about 100 of the 257 and 40 of the 98 may differ. On HumanEval its model reasons first, and ours mostly does not.
- **On MBPP both programs see the tests that decide.** Solved means there that the visible tests pass.
- **The ladder has no limit per question.** HarnessMM stops after 300 seconds. The column "within 300 seconds" counts our longer runs as failed.
- **The model does well on HumanEval without a harness too.** With reasoning, others report 89.6% ([Florenzano](https://ericflo.github.io/small-model-experimentation/experiments/qwen35_4b_coding_fitness_harness))
  and 91.5% ([Rose](https://andrewroseit.com/posts/e23g-humaneval-thinking-budgets-4b/), with the model cut to 4 bits) on all 164 questions. The ladder stands at 82.3%.
- **The three runs are not independent.** The first answer is drawn at temperature 0, and on 203 of the 257 questions all three runs ended there with the same token
  counts. Our tests of significance count them as one run. Every later request uses temperature 0.7, top-p 0.8 and top-k 20.
- **This code is a rewrite.** It made the rows above. The larger program it comes from is in [full/](full/README.md) and solved more of HumanEval: 86.4% at 2,026 tokens per question, and a
  version before it, which is not here, 86.0% at 2,374 over four runs, with 89.8% in the best.
- **HumanEval was run more than once**, and we knew the earlier totals each time. [docs/RESULTS.md](docs/RESULTS.md) names every time.

## Try it

You need Linux, Docker, Python 3.10 or newer, and a server for the model. We used [vLLM](https://github.com/vllm-project/vllm)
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

## What it cannot do

- It was built for short functions with tests in the task. We do not know how it does on large projects.
- Our numbers are from one small model on old benchmarks. The model may have seen their questions in training, and that holds for every row.
- It does not see a fault that no visible test shows. Of the 52 HumanEval runs it did not solve, 31 had passed every visible test and 15 had none that the
  program can read.
- An answer written to cheat a benchmark's own test would count as solved. [docs/ROOM.md](docs/ROOM.md) says how.

## Read more

- [The paper](docs/paper.pdf), *The Ladder: Do Small Coding Tasks Need an Agent?*
- [docs/RESULTS.md](docs/RESULTS.md): the ladder's tables, how to read them, and how to measure your own model
- [docs/HOW.md](docs/HOW.md): how it was made, and our mistakes
- [docs/PLAN.md](docs/PLAN.md): the plan of the paper's main test, written before and during its runs
- [docs/ROOM.md](docs/ROOM.md): the locked container, and what it does not stop
- [CREDITS.md](CREDITS.md): whose work it stands on

Made by Daniel Kuykendall in December 2026. The idea of the ladder, the goal, the rules and the choice of design are his. He developed further ideas together with AI agents and guided them through the work. They wrote the code and its tests, ran the measurements, reviewed the work and drafted much of the text.

The code is free to use under the [MIT license](LICENSE).
