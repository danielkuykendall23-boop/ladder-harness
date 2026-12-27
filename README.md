# Ladder Harness

A light program that lets an AI model on your own computer write short Python functions, fast and for few tokens. Where the task shows
examples, it tries the first answer and each repair on them, but the agent's answer is handed in untried.

<!-- lead -->
**With Qwen3.5-4B, a small model, in its best run of three it solves 96.1 percent of 257 MBPP test questions. The average of the three is 95.8 percent at 3,734 tokens a question. The paper of
[HarnessMM](https://github.com/microsoft/HarnessMinusMinus), by researchers at Microsoft and Tsinghua University, reports 91.8 percent at 10,610 with
the same small model. In a second study it reports 93.8 at 13,170, and 95.3 at 16,190 with its decision graphs off. On these questions both programs see the tests that decide, but our runs had
more time: at HarnessMM's limit of 300 seconds ours stands at 94.0 percent.** So we claim a lower cost, not a higher share solved. Half of the MBPP runs ended within 7 seconds
on one NVIDIA DGX Spark, a computer that stands on a desk. On the 224 questions that MBPP+ also covers, 77.8 percent of our runs pass its harder tests too, with no limit of 300 seconds.
<!-- end -->

<img src="docs/price.svg" width="560" alt="Tokens for a question and share solved, on MBPP and on HumanEval: the ladder, HarnessMM and the two programs HarnessMM is built on.">

*MBPP and HumanEval are public sets of short programming tasks. Token counts include prompts and completions.*

<!-- model -->
**The model does much of the work.** Without any harness, but thinking first, others report 89.6 and 91.5 percent of HumanEval for it
([Florenzano](https://ericflo.github.io/small-model-experimentation/experiments/qwen35_4b_coding_fitness_harness),
[Rose](https://andrewroseit.com/posts/e23g-humaneval-thinking-budgets-4b/), whose copy of it is cut to 4 bits). The ladder stands at 82.3 percent. On practice questions we tried a first
answer that thinks. On HumanEval it solved as many at more than twice the tokens, and on MBPP one more of 85 for one and a half times the tokens. We will test it again with other sampling.
<!-- end -->

## How it works

1. It asks the model once.
2. It runs the answer on the examples the task shows.
3. If one fails, the model sees what came out and may repair its answer, at most twice.
4. Only then does it start an agent: the same model in a loop with a shell. The agent's last file is handed in unchecked.

<!-- steps -->
On MBPP, averaged over the three runs, the first answer solves 79.0 percent. With the repairs it is 88.8 percent, or 87.9 within 300 seconds, for 1,148 tokens a question. The agent brings it to 95.8,
and takes 69 percent of all tokens. DeepSeek Harness, an agent with the same model, is reported at 90.3 percent for 53,980.
<!-- end -->

What the model writes runs in a [locked container](docs/ROOM.md) without a network. The program and the code that measures it are about 1,500
lines of Python, tests not counted, standard library only.

## Beside HarnessMM

HarnessMM is made for many kinds of tasks and starts with an agent. [Its paper](https://arxiv.org/abs/2610.32813) gives two versions with our model,
Qwen3.5 4B, and in a second study HarnessMM with its decision graphs off. Of the three, that one solves the most MBPP questions.

<!-- beside -->
| set | program | tokens per question | model calls per question | share passed | within 300 seconds | measured by |
| --- | --- | --- | --- | --- | --- | --- |
| MBPP, 257 questions, tests shown | the ladder, average of three runs | at least 3,734 | 2.3 | 95.8% | 94.0% | us |
| | the ladder, best run | 3,549 | | 96.1% | 94.6% | us |
| | HarnessMM on DeepSeek Harness | 10,610 | 4.2 | 91.8% | the same | its authors |
| | HarnessMM, second study | 13,170 | not given | 93.8% | the same | its authors |
| | HarnessMM with its decision graphs off, second study | 16,190 | not given | 95.3% | the same | its authors |
| | HarnessMM on Codex | 49,220 | 5.4 | 90.7% | the same | its authors |
| | HarnessMM, slow steps only | 15,040 | not given | 93.4% | the same | its authors |
| HumanEval, 98 questions, tests hidden | the ladder, average of three runs | 1,553 | 1.5 | 82.3% | 82.3% | us |
| | HarnessMM on DeepSeek Harness | 11,620 | 4.2 | 85.7% | the same | its authors |
| | the same, average of three runs | at least 6,231 | 4.9 | 89.5% | the same | us |
| | HarnessMM on Codex | 47,020 | 5.1 | 90.8% | the same | its authors |

On MBPP the ladder spends about a third of the main version's tokens in the main study, and about a quarter of what its second study reports. Cut at 300 seconds on our
machine, a gap as large as the one to 91.8 percent would still turn up about 39 times in 100 if two programs were equally good, and one as large as that to 95.3 percent about 69 times in 100. So we cannot tell our share from theirs, and we do not claim a higher one.

On the harder tests of HumanEval+, 76.6 percent of our runs hold, on 97 questions.
<!-- end -->

Before you quote it:

- **The numbers of HarnessMM are from its paper, except one row, and we measured ours.** For HumanEval its authors publish the setup, so we ran that too, and it
  solved more than the ladder ([docs/RESULTS.md](docs/RESULTS.md)). In the other rows the model, the public sets, the number of questions, the published
  seed and the way tokens are counted are the same. How the names of the set and of the questions are written enters HarnessMM's shuffle, and that is
  not published, so about 100 of the 257 may differ. On HumanEval its model thinks, and ours mostly does not.
- **On MBPP the task shows the tests that decide**, to both programs. A pass there means that the shown tests hold. On HumanEval they are hidden.
- **We gave our runs more time.** HarnessMM stops a question after 300 seconds. The column "within 300 seconds" shows ours at that limit, on our machine.
- **Asking again did as well as our repairs, for less.** On 545 other questions of MBPP, one run each, the first answer failed 193 times. Two repairs then
  solved 69 for 6,190 tokens a question, and three fresh answers 69 for 3,703. Two studies of others disagree on repair:
  [one](https://arxiv.org/abs/2607.26117) finds that models with weak first answers do better when simply asked again, [the other](https://arxiv.org/abs/2604.10508) that repair does as
  well or better for three larger models and worse for one of 8 billion.
- **The agent earned its tokens only after several failures.** On the 124 questions that two repairs had not solved, the agent and fresh answers cannot be told apart
  (72 and 67 solved, with an hour for each way). Where four fresh answers had failed, the agent solved 40 of 84 and further fresh answers 27, for about 63,000 and
  51,000 tokens each. This was found after the run. A second run tests it: its plan, committed before it started, is in [docs/PLAN.md](docs/PLAN.md), the program in
  [study/](study/worth.py), the rows in [records/practice/](records/practice/).
<!-- made -->
- **This code made our rows.** It was rewritten from a larger program, in [full/](full/README.md), whose own rows are in [docs/RESULTS.md](docs/RESULTS.md).
  On HumanEval the larger one solved more, 86.4 percent at 2,026 tokens a question. The build before that one averaged 86.0 percent at 2,374 over four runs, with 89.8 in the best, and is
  not here.
- **This code drew its replies** at temperature 0 for the first answer, and at temperature 0.7, top-p 0.8, top-k 20 for every later request.
- **Three runs, one set of questions.** The first answer is drawn without luck. On 203 of the 257 questions all three runs ended at the first answer with the same token counts, so read the three as little more than one run. We count chance over 257 questions.
- **We asked HumanEval more than once**, and knew the earlier totals each time. [docs/RESULTS.md](docs/RESULTS.md) names every time.
<!-- end -->

[docs/RESULTS.md](docs/RESULTS.md) has the rest: the repeats, the earlier rows, and the one command that makes each table there from the records.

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

The answer is in `out/solution.py`, and all that was said on the way in `out/talk.jsonl`. The `assert` line is the example the answer is
tried on. `python3 -m ladder --help` lists the settings, such as another server or model.

## What it cannot do

- It was built for short functions with examples in the task. We do not know how it does on large projects.
- Our numbers are from one small model on old benchmarks. The model may have seen their questions in its training, and that holds for every row.
<!-- blind -->
- It does not see a fault that no example shows. Of the 52 HumanEval runs it did not solve, 31 had held every example and 15 showed none that the
  program can read.
<!-- end -->
- An answer written to cheat a benchmark's own test would count as solved. [docs/ROOM.md](docs/ROOM.md) says how.

## Read more

- [The paper](docs/paper.pdf), *The Ladder: When Is an Agent Worth Its Tokens?*: what each step earns, why it needs so few tokens, what did not work, how the work was done
- [docs/RESULTS.md](docs/RESULTS.md): every table, how to read it, and how to measure your own model
- [docs/HOW.md](docs/HOW.md): how it was made, and our mistakes
- [docs/ROOM.md](docs/ROOM.md): the locked container, and what it does not stop
- [CREDITS.md](CREDITS.md): whose work it stands on

Made by Daniel Kuykendall in December 2026. AI agents wrote the code under his direction.

The code is free to use under the [MIT license](LICENSE).
