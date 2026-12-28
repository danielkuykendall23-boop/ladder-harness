# How it was made

This started as a much larger program, which is in [full/](../full/README.md): 17,630 lines of Python and 36 switches. What you see in `ladder/` and
`bench/` is the part worth keeping, rewritten from scratch in about 1,500 lines. We checked it against the large program on recorded practice runs. In those runs
the agent of the large program had a limit that the measured runs did not have, and we have not repeated the check without it.
Three of its switches are off: `--short-repair` is not measured, thinking before a repair (`--think-repair`) did not pay, and `--stop-shown`, which ends the agent as soon as its file
passes the visible tests, was measured only by replaying old runs ([PLAN.md](PLAN.md), added at 20:40). There it saves about 40% of the agent's tokens in the runs it solves, 15% over all.

## The idea

Most questions do not need an agent, so the cheap way comes first, and each further step is taken only when the one before it fails:

1. Ask the model once, with no tools.
2. Run its answer on the examples the question itself shows, in a [locked container](ROOM.md).
3. If one fails, show the model that example and what came out, and let it repair, at most twice.
4. Only if that fails too, start an agent with a command line.

The agent gets no new request once 40,000 tokens are spent. The last one may go past that.

Sometimes the server refuses a request with status 400, 413 or 422, mostly because the conversation has grown longer than the model can read. In the first
three steps that ends the run as `refused`: there is no answer, and it counts as a miss. Once the agent works, it ends the agent, and the file as it
stands is the answer. Any other failure of the server stops the program and is not counted.

It reads examples as `assert` lines, as `>>>` lines or `call == value` in the docstring of a function, and in a few forms of plain text. In a
question without any, nothing can be tried, so the model thinks first.

Trying an answer on the examples of the question is not new, and others do it in other ways. What we add is the order by cost and
a measurement of every step. [RESULTS.md](RESULTS.md) shows what each step costs.

## The rules we worked by

- **One change at a time.** Every new idea was a switch. We ran practice questions with it on and with it off. Most of the ones we kept had
  won, and a few stayed because they changed nothing. The faults we fixed in the last build were not switches. They went in together, and we
  ran that build against the one before it, on 217 practice runs with the same random seeds: 193 solved became 198, and tokens for each solved run went from
  4,111 to 3,513. Six runs were gained and one lost, which luck alone would give about one time in eight.
- **Luck is measured first.** The same setting run twice differs by several passes, and we measured that before we believed any gain. Later we gave
  every request a fixed seed. The same seed gave the same reply in 6 of 6 tries, so two versions could be compared on the same draws.
- **Claims before results.** Which row would be the headline, and which words we could use for which gap, was written down before the
  final run of December 21 was read. That does not hold for today's headline: MBPP was put first after its result was known.
- **An early program had met test questions.** This program had no ladder yet. It ran all of HumanEval with another model, including these 98, and we
  counted in those records how often a reply was cut or refused, to plan the limits of that time. It had met some of the MBPP test
  questions too. While the large program's MBPP run went on, a look at whether it was still alive showed us the names of four of its questions, three of
  them with whether they had passed. Nothing was changed after that run had begun.
- **One line came from a test question.** An agent that planned the large program's last build had seen one MBPP test question, and one line
  of that build, which let an example use `sys`, came from it. That program solved 248 of 257, 247 without that question. The line is
  not in this code.
- **The large program's tests and code were written apart.** In the last build of the large program, whoever wrote the tests had not seen the new code, and whoever wrote the code had not seen the tests.
  The short program was then attacked by agents that had not built it.
- **No copied code.** No code of HarnessMM is in here. The agents that wrote the short program did not open it. One agent that built parts of the
  large one had read two of its files, on how it splits the questions, so that ours could be split the same way. Others read the rest and wrote
  down in plain words what it does. A command compares every line of ours with that code and finds no copied piece.

## What did not work

These are practice runs, 33 questions three times each unless it says otherwise. Two runs of the same setting can differ by about 7.
On MBPP they showed the model one test of each question and hid the others. `bench.py` now shows them all, as HarnessMM does.

| Tried | What happened |
|---|---|
| Think before every first answer | no more passes, more than twice the tokens. In the last build, on 85 MBPP questions: 75 passed against 74, at half again the tokens and twice the time. We stopped it there, before the 98 were asked again |
| Think only where the question shows no example (7 questions, 6 times each) | gains on the two questions a plain answer almost always missed, nothing on the three it mostly passed. Kept, for that |
| Let the model turn examples told in words into tests | 91 of 99 at 5,602 tokens per solved run. Without it, run twice: 89 and 87 at 3,814 and 4,377 |
| Give the agent 80,000 tokens in place of 40,000 | no more passes; twice the tokens on HumanEval, about the same on MBPP |
| Hand the agent the failed first answer | 90 of 99 at 20,051 tokens per solved run. The setting beside it, run twice: 88 and 89 at 11,903 and 6,589 |
| Pack old output away to save tokens | 87 of 99 at 13,750, against the same two runs |
| A special tool for small edits | 89 of 99 at 8,801, against the same two runs |
| Repair a question whose shown example is wrong | no general rule helped. One such question cost 23 percent of all practice tokens |

## Our mistakes

- **A program that ran on.** One run was stopped at its time limit, but a program it had started went on. It kept a processor core
  busy for ten hours and heated the machine, over five of them while we measured. We saw the heat and did not look for the
  cause. Now our own runs look for such leftovers before they start.
- **Answers that were never loaded.** The version that ran on December 21 handed in answers without loading them when the question had no example.
  Eight practice runs had handed in an empty or broken file. We saw it only after that run, when we counted one by one how runs ended.
- **A model that ended its own run.** We tested the large program with a bigger model. It got stuck, read our program inside its room, found the message
  that means "this run ended well", and sent it. It could not have caused a false pass, because a pass comes only from the test at the end. But the
  record would have held a false ending. It was caught: a real ending names its recording, and this one named none. Now each run has a secret that the model's room never sees.
- **A rule for one word.** We had fixed a rule for the word "level": the gap had to be smaller than the spread between repeats. Then we saw
  that the word changed with how we grouped our own repeats, so we dropped the rule, and later the word. Now we say how often luck alone would give the gap.
- **A claim we could not hold.** We believed for a day that our 98 test questions were the same 98 as in the HarnessMM paper. The method, the
  sizes and the seed of that split are published. But the shuffle also depends on how the set and the questions are named, and that is not published. So we cannot know, and we do not claim it.

## The limits

[The front page](../README.md#what-it-is-made-for-and-where-it-ends) names the main limits. Three more:

- We measured on one machine. Seconds depend on it, and tokens do too where a time limit ends the work.
- Two of the ways it reads examples were written after we saw how practice questions show them: one serves 5 of our 236 practice
  questions, the other 2.
- The idea of the ladder is Daniel Kuykendall's. He set the goal and the rules, developed further ideas together with AI agents, decided what to test and what to give up, and guided them through the work. The agents wrote the code and its tests, ran the measurements, checked each other and drafted much of the text.
