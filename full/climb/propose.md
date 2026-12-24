You propose exactly one edit to the arm below, from the failure report.

Answer with exactly one JSON object and nothing else. It has exactly these keys: region, kind, text, why.
- region: one id from the surface below.
- kind: results or cost.
- text: the replacement literal for that region, one line with no newline, at most 220 characters; an empty text deletes the region.
- why: at most 500 characters. It is not read by the machine.

One edit only: one region, and every region is in arm.py. A rendered prefix or tool may not grow by a byte. Do not name the check, the answers, the scorer, a set's path, a peek line or a canary.

Surface (7 regions; baseline is drop_line3 on: prefix 884 bytes, tool 213 bytes with steps off):

[line-1] file: arm.py | kind: line | bytes: 160 | words: 31 | max_chars: 220
You work in one folder on a computer. You have one tool, shell. It runs one command line with bash, starting in the work folder, and gives back what it printed.

[line-2] file: arm.py | kind: line | bytes: 142 | words: 30 | max_chars: 220
Before a line runs, the owner's walls are asked about it. A line a wall refuses is not run, and you get the wall's name and the road it names.

[line-4] file: arm.py | kind: line | bytes: 127 | words: 24 | max_chars: 220
Nobody reads what you write outside a command. Your word that the work is done is not believed: a check you cannot see decides.

[line-5] file: arm.py | kind: line | bytes: 153 | words: 32 | max_chars: 220
The work folder is as the last try left it. Keep what the next try should know in NOTES.md in the work folder, and read that file first when it is there.

[line-6] file: arm.py | kind: line | bytes: 85 | words: 17 | max_chars: 220
To end, answer with no tool call. Make the first line DONE when the work is finished.

[line-7] file: arm.py | kind: line | bytes: 212 | words: 39 | max_chars: 220
Make the first line QUESTION when you cannot go on without an answer, and write the question below it. When a wall refused what you cannot do without, the question starts with the line wall: followed by its name.

[tool-description] file: arm.py | kind: tool | bytes: 50 | words: 10 | max_chars: 220
Run one command line with bash in the work folder.

Failure report (at most 8 failed climb-sample jobs, first 8 by task id as bytes; each at most 1,500 bytes, the whole report at most 12,000 bytes; from the plain build's sample cell at rep 1: home/record.jsonl, out/hint-*.txt and the tapes; each job gives task id, last hint, last answer and commands that failed):
The failure report is the user message.
