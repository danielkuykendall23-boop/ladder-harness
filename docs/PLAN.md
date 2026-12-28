# The plan of the main test, written before and during its runs

The test asks when an agent is worth its tokens (Section 4.3 of the paper). This page holds what was written down before each run and what was
changed later, with the time in UTC. It came to GitHub on 26 December 2026, after the first run had been read and before the second run started at 21:58.
The repository was still private then, so nobody else could read the plan. What vouches for its date is GitHub's own check of each push, under Actions: the
one of the last change to the plan of the second run before that run started (commit 757858f) began at 21:22. The plan of the third run was committed on 27 December at 20:41:29, seven seconds before its program started, and each addition to it carries its time. For the plan of the first run there is only our word.

What this page calls fresh answers is resampling in the paper, and shown tests are visible tests. The program is [study/worth.py](../study/worth.py). The runs are in `records/practice/`, one line for each question.

## The first run, planned on 26 December before 06:15, when it started

**Why.** The paper showed what the agent costs and what it adds, and not what the same tokens would have added as fresh answers.

**Questions.** The 547 questions of the full MBPP that are not in the sanitized 427. None of our programs had met them. Two that need code the task does
not show are out, and so is every question whose own reference answer fails its own tests. 545 are left.

**Program.** The code of this repository as it made the paper's numbers, with the same model and settings, seed 101, up to three questions at a time, one run each.

**What runs.** The first answer as in the paper. If a shown test fails, two ways go on, and neither sees the other. *Climb* is up to two repairs and then
the agent. *Fresh* is the first request again, with new seeds and the sampling of the later requests, until the tests hold. The agent and the fresh
answers have the same limits of 40 calls, 600 seconds and about 40,000 tokens.

**What is asked, in this order.** Two repairs against two fresh answers, on every question whose first answer failed. The agent against fresh answers, on
every question where both repairs failed. What the agent uses where the first answer was right, on every eighth of those. Each pair by McNemar's exact test, two sided.

**What the paper then says.** If one way is ahead with p under 0.05, that. If not, that the two cannot be told apart, with both prices.

**Prediction.** The first answer is right on 60 to 65 percent. Repairs and two fresh answers are level. The agent solves about 45 percent of what is left,
fresh answers about 38, and the two cannot be told apart.

**Added at 06:23, with 4 questions done and none of them at the agent.** A third count: of the questions that fresh answers did not solve, how many the
agent solved, and for how many tokens each. The two programs as a whole. The interval of the gap beside every p. A p between 0.025 and 0.05 is called weak.

**Added at 13:40, with 340 questions done and no result read.** The run was to stop at 15:00 and goes on until every question is done.

## What the first run showed, read at 16:55

The agent solved 71 of 124 and fresh answers 56 (p = 0.014). Two repairs solved 69 of 193 and two fresh answers 50 (p = 0.025). The first prediction was
wrong in part: there was a gap where none was expected.

The limits were the same and did not bind the same. The 600 seconds ended fresh answers on 40 of the 124 questions and the agent on 11.

**Decided after seeing this, at 17:15:** every way that the 600 seconds had ended goes on with 3,600 seconds. Fresh answers go on where they had stopped,
the agent starts over. The paper says that the agent solves more only if that holds with the longer time too.

**Found after seeing it, at 20:10, by a reader who was asked to attack the paper.** The 24,000 tokens at which the agent passes fresh answers come from the
limits of time and calls: 66 of the 68 fresh ways that failed had been stopped by then, none by its tokens. And three fresh answers solve about as many
as two repairs, for less than half the tokens. Both were found in one run, after it was read, so the second run tests them.

## The second run, planned at 20:11 on 26 December, before its first question

**What runs.** All 193 questions whose first answer failed in the first run, with seed 102, the 124 that two repairs did not solve first. On each, three
ways that do not see each other: fresh answers until they pass or about 40,000 tokens are spent, with no limit on calls; two repairs of a first answer; the
agent with its limits of 40 calls and about 40,000 tokens. Each has 7,200 seconds, so that tokens decide. Three questions run at a time.

**What is counted.**

1. *The agent against fresh answers at the same tokens*, on the 124 and on all 193: solved, McNemar's exact test, tokens and seconds for each solved question.
2. *The price of the next solved question* on the 124, for the fresh answers 1 to 4, 5 to 10, 11 to 40 and from 41 on: the tokens used in the group, divided by
   the questions solved in it. Beside it the agent on what is left after 4, 10 and 40 fresh answers.
3. *Repairs against fresh answers* on the 193: two repairs against two, three and eight fresh answers: solved, tokens a question, McNemar's exact test.
4. *Two orders of a ladder* on the 193, put together from ways that all start anew: two repairs and then the agent, as the program does now, against four fresh
   answers and then the agent.
5. *Time*: seconds for each solved question by each way. Three questions share the machine, so seconds are compared only with each other.

**Predictions.**

1. Close: the agent about 70 and fresh answers about 68 of the 124, not to be told apart, with fresh answers ahead over most of the range.
2. The price goes up from group to group. The first is far below the agent's price and the third near it.
3. Three fresh answers solve as many as two repairs, within 8 questions, for at most 60 percent of the tokens.
4. Four fresh answers and the agent solve at least as many as two repairs and the agent, for fewer tokens.
5. The agent needs fewer seconds for each solved question.

**Made exact at 20:24, still before its first question.** Far below, in prediction 2, means less than half of the agent's price on what four fresh answers
left. Near means within a factor of two of its price on what ten left.

**A sixth count, added at 20:33, still before its first question.** A second reader found in the first run that "what ten fresh answers have left" also counted
questions on which the clock had stopped the fresh answers sooner. Left now means that so many answers were really given and all failed. On the questions
where four, and where ten, had really failed, the agent is set against the fresh answers that came after them: solved, McNemar's exact test, tokens for each
solved question. In the first run the agent solved 34 of the 72 questions where four had failed, for 56,335 tokens each, and further fresh answers 17, for
41,043 each. Where ten had failed it was 26 against 10 of 57, for 57,746 and 50,838 each. There the clock and the 40 calls still held the fresh answers back.
*Prediction 6:* the agent solves more of these questions than further fresh answers in the second run too, after four and after ten, at a price for each
within a factor of two. This becomes the paper's answer only if p is under 0.05 in the second run by itself.

**A seventh count, added at 21:21, still before its first question.** There are no harder tests for these questions, so the program now keeps every file a way
ends with, and nothing else about the run changes. After the run new inputs are made from those of the shown tests by small fixed changes, the way EvalPlus does it.
The question's own reference answer says what should come out, and an input on which it fails or does not give the same result twice is left out. Told is the share of
solved files of each way that agree with the reference on every input. The references of these questions were never checked by hand, so the shares are compared
with each other and are no scores. *Prediction 7:* repaired files agree least often, as on the harder tests of the 257.

**An eighth and a ninth count, added at 03:33 on 27 December, with 44 of the 193 questions done.** Seen by then were the outcomes of the three questions with which the
program was tried at its start, and of six more whether the repairs had solved them. Nothing else of this run had been read. A reader who was asked to attack the paper found that the sixth
count is not fair on tokens: in the first run the agent spent 1.8 times as much on the 84 questions as the further fresh answers did (29,906 against 16,233 tokens a question), and
the limit of 40 calls had ended 37 of the 57 fresh ways that failed.

*Count eight, the same tokens.* On the questions where four fresh answers had really failed, and on those where ten had: for a limit of 5,000, 10,000, 15,000 and so on up to 40,000 tokens a question,
how many the agent and how many further fresh answers solved within it. Then the agent is given the limit at which its mean spend equals the mean spend of the further fresh answers, or the other way round
if those spent more, and the two are set against each other by McNemar's exact test. In the first run that was 23 for the agent and 27 for fresh answers (p = 0.54).
*Prediction 8:* they cannot be told apart at equal mean spend in the second run either.

*Count nine, where to change over.* The price of the next solved question by the fresh answers 5 to 10, 11 to 20, 21 to 40 and from 41 on, and beside each the price of the agent on the
questions that were left before it. The change comes before the first group that costs more than the agent does there. In the first run the groups cost 44,000, 37,000 and 91,000, and the agent 63,000, 76,000 and
78,000, so the change came after 20. How firm that is, is told by redrawing the questions 10,000 times. *Prediction 9:* the change comes after 10, 20 or 40 fresh answers, not after 4.

*What the paper then says.* That the agent solves more at the same tokens, only if count eight gives p under 0.05 for it in the second run by itself. If not, that the two cannot be told apart
at the same tokens, and that the agent solves more only by spending more, if count six holds. Where to change over is told from count nine for both runs, with how firm it is.

**A tenth count, added at 03:35 on 27 December, with 45 of the 193 questions done and still nothing more read.** Counts eight and nine look at what four or ten fresh answers have left. This one looks at the 124
questions as a whole, because a reader wants to know what a given number of tokens buys. Each way gets one limit of tokens for every question, and for each limit it is told how many questions were solved within it and how many
tokens a question were used on average. That makes three lines: fresh answers alone, the agent alone, and four fresh answers with the agent behind them.
In the first run, with an hour for each, fresh answers solved more than the agent at the same mean spend wherever both can be compared: 55 against 35 at 10,000 tokens a question (p = 0.002, McNemar's exact test; the limits went in steps of 250 tokens there, and set exactly it is 55 against 36, p = 0.003) and 67 against 53
at 15,929, where the limit of 40 answers ended the line. Beyond that, four fresh answers and the agent solved 80 at 25,191, so each of the 13 further questions cost about 88,000 tokens.
*Prediction 10:* fresh answers alone solve more than the agent alone at a mean spend of 10,000 tokens a question in the second run too, with p under 0.05. That one spend is the test, the others are only drawn.
*What the paper then says.* If it holds, that at the same tokens fresh answers solve more, up to the spend at which the lines meet in the second run, and that the agent earns its tokens only beyond it, at the price that the further solved
questions have there. If it does not hold, both runs are told and the paper does not say which way is ahead at the same tokens.

**Changed at 05:17 on 27 December, with 65 of the 193 questions done.** From here on two questions run at a time and not three, because the machine got too hot. The three that were running were let finish, so none
was cut off or asked twice. The three ways on a question run one after the other, so each question still has the same conditions for all of them. Tokens do not depend on it, seconds may. By now the outcomes of five
questions had been seen on the screen, and still nothing had been counted.

**Read before the end, at 15:15 on 27 December, with 146 of the 193 questions done.** All 124 questions that two repairs had not solved are among them, so counts two, six, eight, nine and ten and the first count on
the 124 stand on their full number of questions and are read now. The 47 questions still open belong only to the counts on all 193. The run goes on to its end whatever the reading shows, and nothing in the plan changes after it.

**What the paper may say.** A statement found in the first run is told as confirmed only if its prediction holds in this run by itself. If not, the paper
gives both runs and drops the statement. "The agent solves more", or "fresh answers solve more", only if both runs with the longer time point the same way
and an exact test over the questions, each question counted once, gives p under 0.05 for both together.

**If a first answer passes this time**, the question counts as solved by the repairs with no repair tokens, and the number of such questions is told.

**Said beforehand.** All these questions were picked by a failed first answer, for all ways alike. There are no harder tests for them, so solved means
that the shown tests pass. The second run has to have the 124 whole by 17:00 on 27 December, or it is told as unfinished.

## What the second run showed on the 124, read at 15:16 on 27 December

The counts on all 193 questions stand in the next part.

| count | result | prediction |
| --- | --- | --- |
| 1. Agent against fresh answers | 72 and 70 solved (p = 0.87), 44,617 and 41,393 tokens for each | held |
| 2. Price of the next solved question | fresh answers 1 to 4: 19,356, 5 to 10: 31,083, 11 to 40: 44,476, from 41 on: 190,197. The agent on what 4, 10 and 40 had left: 56,036, 53,070 and 53,851 | held |
| 5. Seconds for each solved question | agent 337, fresh answers 1,146 | held |
| 6. What fresh answers had left | after four: agent 49 and further fresh answers 42 of 96 (p = 0.30). After ten: 35 and 24 of 67 (p = 0.043) | held in the numbers, beyond chance only after ten |
| 8. The same, at equal mean spend | after four: 42 and 42 (p = 1). After ten: 32 and 24 (p = 0.17) | held |
| 9. Where to change over | after 20, as in the first run. Fresh answers 5 to 10, 11 to 20, 21 to 40 and from 41 on cost 31,083, 30,216, 68,920 and 190,197, the agent on the questions before each 56,036, 53,070, 54,840 and 53,851 | held |
| 10. The whole 124 at a mean of 10,000 tokens a question | fresh answers 53, agent 41 (p = 0.088) | **failed**, it asked for p under 0.05 |

Count eight also asked for the solved questions within each limit of tokens:

| on what was left after | way | 5,000 | 10,000 | 15,000 | 20,000 | 25,000 | 30,000 | 35,000 | 40,000 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| four, 96 questions | agent | 9 | 26 | 29 | 33 | 36 | 38 | 42 | 42 |
| | fresh answers | 14 | 22 | 29 | 32 | 36 | 39 | 39 | 41 |
| ten, 67 questions | agent | 5 | 17 | 20 | 24 | 25 | 26 | 29 | 29 |
| | fresh answers | 8 | 13 | 17 | 18 | 21 | 21 | 21 | 23 |

**How firm the 20 is.** With the questions redrawn 10,000 times the change comes after 20 in 54 percent of the draws in the first run and 68 in the second, after 40 in 31 and 25, after 4 in 12 and 2 and after 10 in 3 and 5.

**What the paper says from this.** Count ten failed, so both runs are told and the paper does not say which way is ahead at the same tokens. An earlier draft had said so from the first run alone. The answer to
the title stays that an agent is worth its tokens only after resampling. It rests on count two, planned before the first question of this run: the first four fresh answers cost less than half of what the agent costs
for each solved question, 15,290 against 44,515 tokens in the first run and 19,356 against 44,617 in the second, and redrawing the questions 10,000 times keeps them cheaper in 100 and 99.9 percent of the draws.

(Withdrawn at 20:40, see below.)

**Changed at 15:40 on 27 December.** For a few minutes this page had said that the answer rests on count nine, the change after 20. That place stands on 5 and 7 solved questions only, so it is told as uncertain and nothing leans on it.

**Counted afterwards and not planned.** Both runs together at the mean of 10,000 tokens, each question counted once: p = 0.005 for fresh answers. The first run is the one in which this was found. On the 51 questions that 20 fresh
answers had left, the agent solved 25 and further fresh answers 12, for 0.96 times the tokens (p = 0.007). Put together from both ways, four fresh answers and then the agent solve 80 of the 124 at 25,191 tokens a question in the first run
and 77 at 26,514 in the second. Fresh answers alone solve 67 at 15,929 and 70 at 23,367, so each further question costs about 88,000 and 56,000 tokens.

## What the second run showed on all 193, read at 18:54 on 27 December

The run ended at 18:51 with every question whole. The two hours ended none of the three ways on any question. On 6 questions the first answer passed this time, and they count as solved by the repairs with no repair tokens.

| count | result | prediction |
| --- | --- | --- |
| 1. Agent against fresh answers | 132 and 129 solved (p = 0.78), 31,691 and 28,345 tokens for each | the plan's numbers were for the 124 |
| 3. Two repairs against fresh answers | repairs 68 solved for 5,822 tokens a question. Two fresh answers 47 for 2,015 (p = 0.0075), three 54 for 3,057 (p = 0.087), eight 86 for 6,625 (p = 0.036) | **failed**, three were to come within 8 questions of the repairs and are 14 behind. Their tokens, 53 percent, are as predicted |
| 4. Two orders of a ladder | two repairs and then the agent 141 for 22,432 tokens a question, four fresh answers and then the agent 142 for 20,317 | held |
| 5. Seconds for each solved question | agent 238, fresh answers 771 | held |

**Count seven, the harder tests, read at 19:08.** `study/harder.py` made up to 50 inputs for each question. 159 questions with a solved file have ten or more, one solved question has none and is left out, and on 33 no way solved anything. Of the solved files
that can be judged, 43 of 67 repaired ones agree with the reference on every input (64 percent), 62 of 128 fresh ones (48 percent) and 66 of 131 of the agent (50 percent). *Prediction 7* **failed**: repaired files agree most often, not least. On questions that both
solved, fresh answers and repairs differ on 10 of 56 (p = 0.75), the agent and repairs on 7 of 58, all seven for the repairs (p = 0.016), the agent and fresh answers on 20 of 104 (p = 0.82).
The first 76 questions had run on fast cores of the machine and heated it, so all 193 were run again on the slow ones. 75 of the 76 came out the same, and one lost 2 of its 22 inputs.

**What the paper says from this.** An earlier draft had said from the first run that three fresh answers do as well as two repairs. That is dropped. What both runs show is that eight fresh answers solve more than two repairs, 91 against 69
in the first run with the hour (p = 0.014) and 86 against 68 in the second, for about 15 percent more tokens. Within the 600 seconds first planned it was 84 against 69 (p = 0.10). The paper also says that this lead is gone when only files count that pass the harder tests.

**Counted afterwards and not planned.** With one limit of tokens for every question, set so that fresh answers use as many tokens on average as the repairs did, they solve 98 against 69 in the first run (p = 0.001) and 88 against 68 in the second (p = 0.021).
When only files count that pass the harder tests, on the 192 questions that can be judged: eight fresh answers 40, two repairs 43 (p = 0.74). On the 124, the first four fresh answers cost 41,690 tokens for each solved question
and the agent 76,487, and they are cheaper in 96 percent of 10,000 redraws. At a mean of 10,000 tokens
a question the agent solves 29 and fresh answers 24 there (p = 0.40), so that lead is gone as well. As whole orders on the 192, two repairs and then the agent solve 80
and four fresh answers and then the agent 70 (p = 0.041), where the shown tests had them level at 141 and 142 of 193.

With only as many tokens as the first four fresh answers used, the agent solves 12 against their 40 in the first run (p < 0.001) and 14 against 28 in the second (p = 0.013). Four fresh answers and then the agent against fresh answers alone:
80 to 67 (p = 0.015) and 77 to 70 (p = 0.30), both runs together p = 0.039.

*Read and written tokens.* All counts above take every token alike. `study/split.py` reads from the saved talks how many the model read and how many it wrote (`records/practice/worth-split.jsonl`). Of the agent's tokens 80 and 81 percent were read, of the first four fresh
answers' 15 and 17. With a written token at five times the price of a read one, the first four fresh answers cost 85 percent of the agent for each solved question in the first run and 106 in the second. They are cheaper up to a ratio of about 8 in the first run and 4 in the second.

## Added at 20:40 on 27 December, after both runs: how the agent had been counted, and how long it had been let run

Reviews of the paper found two things that all counts above carry where they lay the agent beside fresh answers at the same tokens.

1. A question counted as solved by the agent within a limit only when the agent had *finished* within it. But the program submits the file whatever ends the agent, so a file that was right when the limit fell would have been solved.
2. The program ends fresh answers at the first one that passes the visible tests. It let the agent decide for itself when it was done.

`study/stopped.py` replays every agent run on the 124 questions from the saved talks: the agent's own code, the recorded replies in the place of the model, and the visible tests after each change to the file. 1,835 of 1,842 commands printed what they had printed
before, and all 248 runs ended with the same verdict. No passing file was spoiled later (`records/practice/worth-stopped.jsonl`). No model was asked. **None of this was planned or predicted**, and the limit of 10,000 tokens was chosen after reading.

| | first run | second run |
| --- | --- | --- |
| agent as run, limit of 40,000 tokens | 72 for 44,515 each | 72 for 44,617 each |
| the same, ended by the visible tests | 72 for 37,593 each | 72 for 38,320 each |
| no new request after 10,000 tokens, graded by the file it has then | 57 for 21,992 each | 56 for 21,548 each |
| the same, ended by the visible tests too | 57 for 19,344 each | 56 for 18,728 each |
| fresh answers for the tokens of the last row | 54 (p = 0.73) | 50 (p = 0.43) |
| for the same price, completion tokens five times as dear | 45 (p = 0.065) | 39 (p = 0.012) |
| the same, and prompt tokens that are sent again at a tenth | 42 (p = 0.020) | 38 (p = 0.0079) |
| at a mean of 3,000 tokens: agent finished, graded at the limit, ended by the tests, fresh answers | 9, 19, 22, 37 | 9, 20, 22, 35 |
| at 5,000 | 12, 29, 33, 44 | 16, 39, 42, 39 |
| at 10,000 | 36, 50, 59, 55 | 41, 56, 58, 53 |

The rows on fresh answers use the first rule. The paper uses the rule that was added at 20:48, below.

In the runs that it solved, 43 and 39 percent of the agent's tokens came after its file had first passed, nearly all of them prompt tokens.

**What this does to the answer.** The paper had said that an agent is worth its tokens only after resampling. That does not stand. From about 5,000 tokens a question on, no limit that we tried separates the agent from fresh answers at the same tokens, and at the same price the agent is ahead.

## The third run, planned at 20:40 on 27 December and committed at 20:41, before it started

*It ended at 04:30 on 28 December, whole. What came of it stands at the end of this page.*

The rule above was found afterwards. This run tries it. Program: `study/third.py`. The 124 questions again, seed 103, the settings of the released code, two questions at a time, each way from the start and without seeing the other.

- *Agent*: `--stop-shown` on, no new request after 10,000 tokens, 40 calls.
- *Fresh answers*: as before, no new request after 15,000 tokens, which is more than the same cost needs in the first two runs.

Counted as in the table above by `study/count.py`: one limit for every question, set so that the mean cost of fresh answers is that of the agent, McNemar's exact test, level 0.05. Predictions:

1. The agent solves 48 to 65 questions for less than 22,300 tokens each, half of what it cost as run.
2. For the same tokens fresh answers do not differ from it beyond chance, and by 12 questions at most.
3. For the same price with completion tokens five times as dear, the agent solves at least 5 more.
4. With prompt tokens that are sent again at a tenth as well, it solves more beyond chance.

All four are told in the paper, whatever they are. If 1 or 2 fails, the answer to the title says so. Nothing is read before the run is whole. If it is not whole at 09:00 on 28 December, the questions done by then are told as that, in the order fixed before the start.

**Added to this plan at 20:48, while the run was going and before any of its rows had been read.** The counts above give the agent a softer limit than the fresh answers: the agent may finish the request that crosses the limit, while a fresh answer that crosses it is lost.
So the main count now holds both to one rule: no new request after the limit, and the last one is counted whole and graded. The limit of fresh answers is the highest at which their mean cost is not above the agent's. In the first two runs that gives fresh answers 55 and 49
questions for the same tokens (agent 57 and 56), 49 and 40 for the price with completion tokens five times as dear, and 43 and 38 with repeated prompt tokens at a tenth. The four predictions are read both ways, and where the two ways differ, that is told.
As one test over all three runs, each question counts once: the exact sign flip test on its three differences, for each of the three prices.

**Added at 20:57, after a second round of reviews, again before any row of the third run had been read.**

- *The limit is not what makes the agent worth it.* Counted by the same rule, the agent as run with its limit of 40,000 tokens is ahead of fresh answers for the same price too: 72 and 72 against 61 and 56 with completion tokens five times as dear (p = 0.011 over both runs).
  For the same tokens no limit from 5,000 to 40,000 separates the two. So the answer to the title is the price: the agent is worth its tokens when completion tokens cost several times as much as prompt tokens. A low limit makes each solved question cheaper, for fresh answers as well.
- *What the paper says if the predictions fail.* It says that the third run confirms the lead at the same price only if McNemar's test gives p < 0.05 in this run by itself, by the rule of 20:48. Otherwise it gives the gap and says that this run did not confirm it. The test over all three runs holds the two runs in which the
  lead was found, and is told as that. One run of this size finds an effect as large as in the first two runs in only about 42 percent of rehearsals.
- *What "as many" needs.* If prediction 2 holds, the paper says that no difference was found for the same tokens. It says "as many" only if the 95 percent interval of the gap over all three runs (bootstrap over questions) lies within 12 of the 124 questions.
- *What this run cannot show.* It has no agent with a high limit, so it says nothing on short against long.
- *What the title says* (added at 21:16, still before any row was read). If prediction 3 fails, the paper keeps the lead at the same price as seen in the first two runs only, and says in the abstract that the third did not show it.

### What came of it, 28 December

All 124 questions were done at 04:30, before the time limit. The rows were read after that for the first time, and counted once by `study/count.py` (`records/practice/worth-third.jsonl`).

| the agent, limit of 10,000 tokens, ended by the tests: 55 solved, 19,558 tokens each | fresh answers for the same cost | by the first rule, an answer that crosses the limit is lost |
| --- | --- | --- |
| the same tokens | 53 (p = 0.89) | 51 (p = 0.66) |
| completion tokens twice as dear | 49 (p = 0.46) | 48 (p = 0.37) |
| four times | 48 (p = 0.37) | 46 (p = 0.23) |
| five times | 46 (p = 0.22) | 46 (p = 0.23) |
| five times, and prompt tokens that are sent again at a tenth | 43 (p = 0.081) | 44 (p = 0.13) |

1. *Held.* 55 lies within 48 to 65, and 19,558 is below 22,300.
2. *Held.* 2 more for the agent, p = 0.89.
3. *Held.* 9 more for the agent, at least 5 were predicted.
4. **Failed.** 12 more for the agent, but p = 0.081. That is within chance.

Both rules say the same on all four. By the rule fixed at 20:57 this run does **not** confirm the lead at the same price, since p = 0.22 is not below 0.05. The paper gives the gap and says so, in its abstract too.

Over all three runs, each question counted once: p = 0.49 for the same tokens, 0.13 at two to one, 0.050 at four to one, 0.030 at five to one and 0.0030 with repeated prompt tokens at a tenth. In the first two runs alone it was 0.026 at five to one and 0.033 at four to one.
Until then the paper had said that the lead is significant from about four to one on. It now says five. The 95 percent interval of the gap for the same tokens goes from 5 fewer to 13 more for the agent in a run. That is wider than 12, so the paper does not say "as many".
