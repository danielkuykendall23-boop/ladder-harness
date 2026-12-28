# The records

One line of JSON for each run, in `practice/` for each question. Tokens are prompt and completion together where nothing else is said.

| file | what it holds | where it is used |
| --- | --- | --- |
| `mbpp-public.jsonl` | this code on 257 MBPP questions, three times | the paper's Tables 1, 7 and 8, Figures 1, 3 and 5 |
| `mbpp-ladder.jsonl` | the large program in `full/` on the same questions, once | Table 7, first row |
| `humaneval-public.jsonl` | this code on 98 HumanEval questions, three times | Tables 1 and 4, Figure 5 |
| `humaneval-ladder.jsonl` | the large program on the same questions | Table 4 |
| `humaneval-december21-plain.jsonl`, `humaneval-december21-thinks.jsonl` | the build before it, which is not in this repository | Table 4, and the best run in Figure 5 |
| `theirs/humaneval-harnessmm.jsonl` | HarnessMM on the 98 questions, run by us | Section 5.3, Figure 5 |
| `harder/` | whether each run also passes the stricter tests of EvalPlus. The script that judged them is not here | Section 4.4, Table 1 |
| `practice/worth.jsonl` | the first run of the agent and resampling: 545 MBPP questions outside the 427, limits of 600 seconds and 40 calls | Section 4.3 |
| `practice/worth-on.jsonl` | the attempts of that run that time had ended, again with an hour | Section 4.3 |
| `practice/worth-again.jsonl` | the second run, on the 193 questions with a failed first answer | Section 4.3 |
| `practice/worth-stopped.jsonl` | every request of the agent in the first two runs, and where its file first passed the visible tests (`study/stopped.py`) | Section 4.3 |
| `practice/worth-third.jsonl` | the third run, planned to test the prices: the agent ended by the visible tests with a limit of 10,000 tokens, and fresh answers (`study/third.py`) | Section 4.3 |
| `practice/worth-split.jsonl` | prompt and completion tokens apart, for the 124 questions | Section 4.3 |
| `practice/worth-harder.jsonl` | the solutions of the second run on changed inputs (`study/harder.py`) | Section 4.3 |
| `practice/worth-repeats.jsonl` | how often a repair or a new sample returned the same code again (`study/repeats.py`) | not in the paper |
| `prices-qwen3.5-4b.tsv` | what the five sellers of the model that we found ask, dollars for a million tokens | Section 4.3 |
| `prices.tsv` | what 322 paid models cost on OpenRouter on 27 December 2026, dollars for a million tokens (openrouter.ai/api/v1/models), without the batch and enclave price lists and the names for the latest version, which would count a model twice | Section 4.3 |
| `practice/askagain.jsonl` | an earlier, smaller trial of resampling on 118 development questions | Appendix B |
| `practice/ladder.jsonl` | this code on the same 118 questions | Table 5 |

The fields most rows share: `passed` (the tests that grade it), `why` or `ended` (what ended the run), `tokens`, `calls` or `requests`, `seconds`, `held` (seconds paused to cool the machine),
`uncounted` (requests cut off before the server had counted them), `tries` (tokens and verdict of each sample), `file` (the submitted code).
