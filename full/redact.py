#!/usr/bin/env python3
"""P12 section 11: the one redaction of a check's output. Standard library only.
usage: python3 redact.py ANSWERS CHECKDIR < output > redacted   (a missing ANSWERS file: no literals)"""
import os
import re
import sys

LINE, HELD = '[withheld: a line of the check]', '[withheld]'
_W = re.compile(r'\w')
_CHECK_PATH = re.compile(r'(?<![\w.-])check/')  # P17 A.3: a line that names a path under check/

def literals(path):
    """The lines of an answers file without their LF (11.3); none when there is no such file."""
    if not path or not os.path.isfile(path):
        return []
    with open(path, 'rb') as f:
        return [x for x in f.read().decode('utf-8', 'replace').split('\n') if x]

def check_lines(folder):
    """Every non-empty line of a file under the check folder, stripped (11.3(a); P17 A.3: of any length)."""
    found = set()
    for root, _, files in os.walk(folder):
        for p in (os.path.join(root, n) for n in files):
            if not os.path.islink(p) and os.path.isfile(p):
                with open(p, 'rb') as f:
                    found.update(s for s in (x.strip() for x in f.read().decode('utf-8', 'replace').split('\n')) if s)
    return sorted(found)

def _bounded(x):  # 11.3(c): a word character at an end of x asks for no word character beside it
    return ('(?<!\\w)' if _W.match(x[0]) else '') + re.escape(x) + ('(?!\\w)' if _W.match(x[-1]) else '')

def pattern(lits):
    """11.3(b): one pass, left to right, the longest literal first (ties by its UTF-8 bytes)."""
    order = sorted(set(x for x in lits if x), key=lambda x: (-len(x), x.encode('utf-8')))
    return re.compile('|'.join(_bounded(x) for x in order)) if order else None

def _line(s, pat, checks):  # a check line withholds the whole line; text a replacement wrote is not read again
    bare = s.strip()  # P17 A.3: a line of 16 or more characters inside it, any equal line, a check/ path
    held = _CHECK_PATH.search(s) or any(c in s if len(c) >= 16 else c == bare for c in checks)
    return LINE if held else pat.sub(HELD, s) if pat else s

def redact(text, lits=(), checks=()):
    pat = pattern(lits)
    return '\n'.join(_line(s, pat, checks) for s in text.split('\n'))

def redact_bytes(data, lits=(), checks=()):
    return redact(data.decode('utf-8', 'replace'), lits, checks)

def leaks(text, lits):
    """9.1's count: bounded occurrences of each literal alone, overlaps included."""
    return sum(len(re.findall('(?=' + _bounded(x) + ')', text)) for x in set(x for x in lits if x))

if __name__ == '__main__':
    lits, checks = literals(sys.argv[1]), check_lines(sys.argv[2])
    pat, out = pattern(lits), sys.stdout.buffer
    for raw in sys.stdin.buffer:  # line by line, so a check killed at its limit still shows what it printed
        s = raw.decode('utf-8', 'replace')
        end = '\n' if s.endswith('\n') else ''
        out.write((_line(s[:len(s) - len(end)], pat, checks) + end).encode('utf-8'))
        out.flush()
