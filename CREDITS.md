# Credits

- **[HarnessMM](https://github.com/microsoft/HarnessMinusMinus)**, by researchers at Microsoft and Tsinghua University. Their paper and their open code are why this exists: we wanted to know how
  far a much cheaper way could go on the same kind of questions. No code of theirs is in here. The results of theirs that we show are
  those of their paper, and on HumanEval also those of our own runs of their code, marked as ours.
- **HumanEval** (OpenAI) and **MBPP** (Google Research), the two sets of questions. `bench/bench.py get` fetches them from their own pages and checks
  their sums. They are not kept in this repository.
- **[EvalPlus](https://github.com/evalplus/evalplus)**, by J. Liu and others. Its stricter tests judged the rows in `records/harder/`, and `study/harder.py` changes inputs in the way it describes.
- **Qwen3.5 4B**, by the Qwen team, the model used for every number here.
- **vLLM**, which served it.
- **pstack**, by Lauren Tan. In the last days we worked the way her skills do: a check on every step, and proof on the real thing.
- **The steps** are each an old idea by itself. [The paper](docs/paper.pdf) names whose, under "Related Work". The order of ours is closest to
  [AdaCoder](https://arxiv.org/abs/2504.04220), by Yueheng Zhu and others, of April 2025. We found it after the Ladder was built, and no code
  of it is in here.
