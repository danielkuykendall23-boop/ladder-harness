# The results

`python3 bench/bench.py table` makes every table here from `records/`, which holds one line for each run. All rows were measured by us on one
DGX Spark, one question at a time, with Qwen3.5 4B: 257 test questions of MBPP and 98 of HumanEval.

The server: vLLM 0.1.dev26393+gf247de72b from the image `vllm/vllm-openai:qwen4`, with PyTorch 2.14.0. The weights: Qwen/Qwen3.5-4B, revision 851bf6e8, as published, in
bfloat16. At most 32,768 tokens of context.

## MBPP

257 test questions, three runs each, in the form HarnessMM uses: the task shows the tests that decide, and the ladder runs its answer on them.

| row | runs | passed | share passed | tokens per run | tokens per solved run | model calls per run | median seconds | time held | cut by time |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| the ladder | 257 | 248 | 96.5% (96.5%) | 3,746 | 3,882 | 2.26 | 8.9 | 2.2% | 0 |
| ladder, public | 771 | 739 | 95.8% (96.1%, 95.3%, 96.1%) | at least 3,734 | at least 3,895 | 2.26 | 6.1 | 42.8% | 1 |

`the ladder`, step by step, in full time:

| step | runs that reach it | solved there | share of all tokens | tokens there per run it solves | solved so far | tokens per solved run so far |
| --- | --- | --- | --- | --- | --- | --- |
| first | 257 | 185 | 13.8% | 717 | 72.0% | 717 |
| repair | 72 | 45 | 26.6% | 5,681 | 89.5% | 1,688 |
| agent | 27 | 18 | 59.7% | 31,914 | 96.5% | 3,882 |

`ladder, public`, step by step, in full time:

| step | runs that reach it | solved there | share of all tokens | tokens there per run it solves | solved so far | tokens per solved run so far |
| --- | --- | --- | --- | --- | --- | --- |
| first | 771 | 609 | 11.2% | at least 528 | 79.0% | at least 528 |
| repair | 162 | 76 | 19.6% | at least 7,419 | 88.8% | at least 1,292 |
| agent | 86 | 54 | 69.2% | at least 36,915 | 95.8% | at least 3,895 |

`ladder, public`, each repeat:

| row | runs | passed | share passed | tokens per run | tokens per solved run | model calls per run | median seconds | time held | cut by time |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ladder, public:101 | 257 | 247 | 96.1% | 3,549 | 3,693 | 2.24 | 6.2 | 45.3% | 0 |
| ladder, public:102 | 257 | 245 | 95.3% | 3,779 | 3,964 | 2.32 | 6.0 | 40.3% | 0 |
| ladder, public:103 | 257 | 247 | 96.1% | at least 3,873 | at least 4,030 | 2.23 | 6.0 | 42.7% | 1 |

The seconds in these tables leave out the pauses to cool the machine, although a reply already begun goes on in them. With the pauses, median and mean seconds are: `the ladder` 8.9 and 52.6, `ladder, public` 6.8 and 49.1.
Every other time on these pages has the pauses in it.

The best run of this code is run 1 with 96.1%. The mean of its three runs is 95.8% at 3,734 tokens per question, and all that follows uses it.
The row `the ladder` is the one run of the large program in [full/](../full/README.md), at temperature 1. It is not in the mean, and nothing we claim rests on it. We knew its result when we selected the sampling.
The first answer is drawn at temperature 0. On 203 of the 257 questions all three runs ended there with the same token counts, so the three are little more than one run.

[The paper of HarnessMM](https://arxiv.org/abs/2610.32813) reports 91.8% at 10,610 tokens per question on DeepSeek Harness, 90.7%
at 49,220 on Codex, and 93.4% at 15,040 for a control with its slow steps only. In a second study it reports 93.8% at 13,170 for the full HarnessMM and 95.3% at 16,190 with its
decision graphs written but not executed, and in an earlier one (its appendix E.1) 90.3% at 16,150 for the full HarnessMM.

33 of 771 runs took longer than 300 seconds, where HarnessMM stops, and 14 of those were solved. With its limit the ladder solves 94.0%. The tables above do not
print that share: the script that makes our paper counts it, and a test of the front page counts it again.
No difference in accuracy is significant then: p = 0.39 against 91.8%, p = 0.14 against 90.3% and p = 0.69 against 95.3%. Without the limit p is 0.10 and 1.0
(Fisher's exact test, two sided, one pair at a time, over 257 questions). So the gap in accuracy can be chance.

A few runs cost most of the tokens: 30 of 771 hold 57% of them. The 95% interval of the mean, from a bootstrap over questions, is 2,500 to
5,200. The ladder uses 2,768 prompt and 965 completion tokens per question, HarnessMM on DeepSeek Harness 6,840 and 3,770.

With one test shown and the rest hidden, the large program solved 74 of 85 practice questions.
On the 224 questions that MBPP+ also holds, 97.6% of our runs pass the tests of MBPP and 77.8% the stricter ones too, with no limit of 300 seconds.
[records/harder/mbpp-public.jsonl](../records/harder/mbpp-public.jsonl) has a line for each. We judged them with the file of EvalPlus and a judge of our own that is not in this repository. An early
program of ours had met about 33 of these questions, with another model.

## HumanEval

98 test questions, three runs each in the row that leads. The tests that decide are hidden from the model. The tokens of a step are those of all runs that got there, solved or not. The last two
columns show the ladder as if it had ended with that step.

| row | runs | passed | share passed | tokens per run | tokens per solved run | model calls per run | median seconds | time held | cut by time |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ladder, never thinks | 392 | 332 | 84.7% (84.7%, 83.7%, 86.7%, 83.7%) | 2,060 | 2,432 | 1.63 | 14.2 | at least 1.3% | 0 |
| ladder, thinks if no example | 392 | 337 | 86.0% (89.8%, 83.7%, 85.7%, 84.7%) | 2,374 | 2,761 | 1.72 | 15.4 | at least 0.4% | 0 |
| the ladder | 294 | 254 | 86.4% (86.7%, 86.7%, 85.7%) | 2,026 | 2,345 | 1.59 | 14.1 | 1.3% | 0 |
| ladder, public | 294 | 242 | 82.3% (81.6%, 82.7%, 82.7%) | 1,553 | 1,887 | 1.50 | 10.5 | 35.3% | 0 |

`ladder, never thinks`, step by step, in full time:

| step | runs that reach it | solved there | share of all tokens | tokens there per run it solves | solved so far | tokens per solved run so far |
| --- | --- | --- | --- | --- | --- | --- |
| first | 392 | 290 | 22.5% | 626 | 74.0% | 626 |
| repair | 53 | 32 | 13.8% | 3,473 | 82.1% | 909 |
| agent | 16 | 10 | 63.8% | 51,480 | 84.7% | 2,432 |

`ladder, never thinks`, each repeat:

| row | runs | passed | share passed | tokens per run | tokens per solved run | model calls per run | median seconds | time held | cut by time |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ladder, never thinks:1 | 98 | 83 | 84.7% | 1,748 | 2,064 | 1.49 | 14.2 | at least 2.2% | 0 |
| ladder, never thinks:2 | 98 | 82 | 83.7% | 1,806 | 2,159 | 1.56 | 14.4 | 0.2% | 0 |
| ladder, never thinks:3 | 98 | 85 | 86.7% | 2,891 | 3,333 | 1.83 | 14.1 | at least 2.1% | 0 |
| ladder, never thinks:4 | 98 | 82 | 83.7% | 1,793 | 2,143 | 1.64 | 14.1 | 0.2% | 0 |

`ladder, thinks if no example`, step by step, in full time:

| step | runs that reach it | solved there | share of all tokens | tokens there per run it solves | solved so far | tokens per solved run so far |
| --- | --- | --- | --- | --- | --- | --- |
| first | 392 | 287 | 32.1% | 1,040 | 73.2% | 1,040 |
| repair | 63 | 39 | 16.0% | 3,808 | 83.2% | 1,371 |
| agent | 18 | 11 | 52.0% | 43,969 | 86.0% | 2,761 |

`ladder, thinks if no example`, each repeat:

| row | runs | passed | share passed | tokens per run | tokens per solved run | model calls per run | median seconds | time held | cut by time |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ladder, thinks if no example:1 | 98 | 88 | 89.8% | 2,849 | 3,172 | 1.94 | 14.2 | 0.4% | 0 |
| ladder, thinks if no example:2 | 98 | 82 | 83.7% | 2,114 | 2,526 | 1.58 | 14.6 | at least 0.4% | 0 |
| ladder, thinks if no example:3 | 98 | 84 | 85.7% | 2,608 | 3,042 | 1.67 | 15.9 | at least 0.4% | 0 |
| ladder, thinks if no example:4 | 98 | 83 | 84.7% | 1,925 | 2,273 | 1.70 | 16.5 | at least 0.2% | 0 |

`the ladder`, step by step, in full time:

| step | runs that reach it | solved there | share of all tokens | tokens there per run it solves | solved so far | tokens per solved run so far |
| --- | --- | --- | --- | --- | --- | --- |
| first | 294 | 225 | 36.8% | 973 | 76.5% | 973 |
| repair | 42 | 22 | 13.7% | 3,698 | 84.0% | 1,216 |
| agent | 11 | 7 | 49.6% | 42,180 | 86.4% | 2,345 |

`the ladder`, each repeat:

| row | runs | passed | share passed | tokens per run | tokens per solved run | model calls per run | median seconds | time held | cut by time |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| the ladder:101 | 98 | 85 | 86.7% | 1,418 | 1,634 | 1.40 | 13.3 | 0.7% | 0 |
| the ladder:102 | 98 | 85 | 86.7% | 1,673 | 1,929 | 1.44 | 14.7 | 1.0% | 0 |
| the ladder:103 | 98 | 84 | 85.7% | 2,986 | 3,484 | 1.93 | 13.8 | 1.9% | 0 |

`ladder, public`, step by step, in full time:

| step | runs that reach it | solved there | share of all tokens | tokens there per run it solves | solved so far | tokens per solved run so far |
| --- | --- | --- | --- | --- | --- | --- |
| first | 294 | 225 | 41.9% | 849 | 76.5% | 849 |
| repair | 30 | 7 | 12.1% | 7,911 | 78.9% | 1,062 |
| agent | 16 | 10 | 46.0% | 21,005 | 82.3% | 1,887 |

`ladder, public`, each repeat:

| row | runs | passed | share passed | tokens per run | tokens per solved run | model calls per run | median seconds | time held | cut by time |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ladder, public:101 | 98 | 80 | 81.6% | 1,475 | 1,807 | 1.53 | 11.0 | 26.9% | 0 |
| ladder, public:102 | 98 | 81 | 82.7% | 1,553 | 1,879 | 1.49 | 10.7 | 34.0% | 0 |
| ladder, public:103 | 98 | 81 | 82.7% | 1,631 | 1,973 | 1.48 | 8.7 | 43.7% | 0 |

Here too the seconds leave out the pauses. With them, median and mean are: `ladder, never thinks` at least 14.2 and 30.0, `ladder, thinks if no example` at least 15.4 and 42.4, `the ladder` 14.1 and 38.4, `ladder, public` 11.8 and 30.1. "At least": a pause was seen and not measured.

The row that leads solves 82.3% of 294 runs. 2 of them took longer than 300 seconds, where HarnessMM stops, and neither was solved, so its limit changes
nothing. With 98 questions chance alone can move the difference between two scores by about 11 points.

On HumanEval+, which adds many tests to the same questions, 76.6% of those runs pass on 97 questions, where 83.2% pass the set's own tests. An earlier state passed them in 78.8% on 96 questions, by a judge that we have since repaired. [records/harder/humaneval-public.jsonl](../records/harder/humaneval-public.jsonl) has a line for each run. The question left out, HumanEval/32, fails in our judge with its own reference answer too, and the ladder missed it all three times.

How to read it:

- The shares in brackets are those of the repeats. Each has a line of its own.
- **Tokens per run** are what a question costs on average, **tokens per solved run** those of all runs, failed ones too, over the runs that passed.
- **Time held** is the share of the clock in which the machine was held to cool. It is not in the seconds. "At least" stands where a hold was
  seen and not measured.
- **Cut by time** counts the runs whose record says that the agent's limit of 600 seconds ended them. The records of these rows say only `limit`
  where one of the agent's limits ended a run, not which one, so a 0 does not show that time never did.

HarnessMM's paper reports two versions with the same model on 98 questions of HumanEval: built on DeepSeek Harness 85.7%
at 11,620 tokens per question, built on Codex 90.8% at 47,020. These are its authors' numbers, from their machines. The method, the sizes and
the seed of the split are the same as ours. The draw also depends on how the questions are named, which we did not find in their repository, so about 40 of the 98 may differ, and
about 100 of the 257 of MBPP. On HumanEval its model reasons and may write 32,768 tokens a reply, ours mostly does not reason and may write 8,000. Hold them beside the column
`tokens per run`.

We also ran HarnessMM ourselves, with the setup that its authors publish for HumanEval, three times on the same 98 questions, machine and model server. The code is commit e6d4f52 of its first author's repository,
[YuhuaJiang2002/HarnessMM](https://github.com/YuhuaJiang2002/HarnessMM), with reasoning. Its runner needs files that are not released. So its published modules ran, unchanged, under a driver, a task prompt and a scorer of ours, and a relay in front of our server
switched reasoning on with a budget of 32,767 tokens, because the server refused the requests otherwise.
It solved 89, 89 and 85 of them within its limit of 300 seconds, 89.5% of 294 runs, for at least 6,231 tokens per question. This code solved 80, 81 and 81. The difference is significant (p = 0.018, exact sign-flip test
over questions) but sensitive to one rule: HarnessMM is graded on whatever file exists when the limit is reached, and 9 of the 28 runs that were cut off there passed. Counted as failures, they leave p = 0.19.
So with the tests hidden HarnessMM solves more, and the ladder costs about a quarter as much. The tokens are "at least" because the limit cut off 28 runs, and what those were still writing is not counted.
They are about half of what its paper reports, and we do not know the whole reason. Pauses to cool the machine did not count toward its limit. In its third run a leftover process slowed the machine, which may have cost it a few questions.
For MBPP the final version of its policy is not published, so there is no run of ours. Against the numbers its paper reports there, no difference in accuracy within 300 seconds is significant: 94.0% against 91.8% (p = 0.39),
90.3% (p = 0.14, its earlier study) and 95.3% (p = 0.69, decision graphs written but not executed), by Fisher's exact test with our three runs counted as one. The paper's control with the slow steps only stands at 93.4% for 15,040 tokens. [records/theirs/humaneval-harnessmm.jsonl](../records/theirs/humaneval-harnessmm.jsonl) has a line for each run.

The model does well on HumanEval without a harness too. With reasoning, others report 89.6% ([Florenzano](https://ericflo.github.io/small-model-experimentation/experiments/qwen35_4b_coding_fitness_harness))
and 91.5% ([Rose](https://andrewroseit.com/posts/e23g-humaneval-thinking-budgets-4b/), with the model cut to 4 bits) on all 164 questions.

The visible examples of a HumanEval task are often cases of the hidden test too: in 51 of the 62 development questions whose examples the program can read.
HarnessMM sees the same examples.

## What stands behind the rows

- **HumanEval was run more than once.** First on December 21, in two settings, which solved 84.7% and 86.0%. After reading that, we fixed faults and
  ran the 98 again, with the large program and with this code. The last row came after its sampling had been fixed. Each time we knew the earlier totals.
- **MBPP leads by choice, made after its result was known.** Before that, HumanEval led these pages.
- **Two programs made these rows.** The rows named `the ladder` and `ladder, ...` are those of the large program in [full/](../full/README.md). The code here is its short rewrite, with
  the same steps, words and limits, except that it cannot read the tests of one of the 257 MBPP questions. That answer is loaded and submitted without being tested. It made the other rows.
- **The sampling.** For the rows of the large program no request named a setting, so the server drew every reply at temperature 1. The runs of this code were drawn at
  temperature 0 for the first answer, and at temperature 0.7, top-p 0.8, top-k 20 for every later request.
- **An earlier state of this code** ran the 98 three times at temperature 1 and solved 85.7% at 1,720 tokens per question. Those runs are not in these tables.
- `the ladder` and `ladder, thinks if no example` let the model reason first when a task shows no example. So does this code, and like `the
  ladder` also when the only examples are bare lines with a label. `ladder, never thinks` never does.
- An earlier build of the large program made the two rows named `ladder, ...` on December 21, 2026, and the last build the row `the ladder` a day later.
- Before its run of December 21, the ladder had not run these 98 questions. An early program of ours had, with another model:
  [HOW.md](HOW.md) says what we took from that.

## Check the tables

```
python3 bench/bench.py table --check docs/RESULTS.md
```

It fails as long as one table differs from the records. When records are added, run `table` and copy what it prints. Columns may be left out, lines
may not. The ladder's own numbers on the front page are held to the records by a test.

## Make your own row

On the 66 practice questions, never the 98:

```
python3 bench/bench.py get
python3 bench/bench.py run humaneval --split practice --seeds 101,102 --name mine --settings mine.json
python3 bench/bench.py table runs/mine.jsonl runs/other.jsonl --against other
```

`mine.json` names your server and model: `{"url": "http://127.0.0.1:8000/v1/chat/completions", "model": "your model"}`. Every setting of
`ladder/solve.py` can stand in it. A run that was stopped goes on where it was when you give the same command again.

With `mbpp` in place of `humaneval` it runs the 170 practice questions of MBPP, in the form HarnessMM uses: the model sees every test of the
question, and the same tests decide.
