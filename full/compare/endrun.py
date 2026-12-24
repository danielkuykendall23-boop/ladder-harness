#!/usr/bin/env python3
"""compare/endrun.py [--harnessmm | --tables] [--plan N] HOME_OR_LEDGER: end-run task-level statistics (P16 23.7,
23.14; P17 A.8, H.1 to H.4).

It reads one plan: plan row N, or the last plan row of the ledger, and only the run rows of that plan. Of each cell
(rep kept: `...#1` and `...#2` are two arms), task and run it keeps the last row, so a lost run and its rerun count
once. A kept row is `refused` (ended refused: in no numerator or denominator, counted apart), `infra` (its `infra`
field holds a cause, it ended `parked` for a reason MAP sends to a cause, or it ended `crashed` or `lost`: out of
every denominator, counted apart) or counted. `attempts` is the most counted runs of one task. `reserve` rows
are never read. Without a flag it prints one JSON line; --harnessmm the HarnessMM lines; --tables the H.1 to H.4
tables.
"""
import json
import os
import random
import sys

HMM = {  # their paper (arXiv 2610.32813 v3, Table 1): Codex CLI and DeepSeek Harness, each alone and with HarnessMM
    'he164': ('HumanEval', 98, '89 of 98 alone, 89 of 98', '70 of 98 alone, 84 of 98'),
    'mbpp427': ('MBPP-sanitized', 257, '236 of 257 alone, 233 of 257', '232 of 257 alone, 236 of 257')}


def load(path, want=None):
    """(plan n, plan file, the plan's run rows in ledger order)."""
    ledger = path if os.path.isfile(path) else os.path.join(path, 'ledger.jsonl')
    items = []
    try:
        with open(ledger, encoding='utf-8', errors='replace') as handle:
            for line in handle:
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if isinstance(item, dict) and isinstance(item.get('data'), dict):
                    items.append(item)
    except OSError:
        pass
    plans = [i for i in items if i.get('kind') == 'plan' and (want is None or i.get('n') == want)]
    if not plans:
        return None, {}, []
    n, data = plans[-1].get('n'), plans[-1]['data']
    plan = data['file'] if isinstance(data.get('file'), dict) else data
    return n, plan, [i['data'] for i in items if i.get('kind') == 'run' and i['data'].get('plan') == n]


CAUSES = ('server', 'room', 'door', 'config', 'heat', 'outage')  # D.2
MAP = {  # A.14: each parked reason of HC 7 and of mate's park whys, to a cause of D.2 or to null
    'room not made': 'room', 'room does not answer': 'room', 'a room will not end': 'room', 'engine changed': 'room',
    'room does not hold': 'room', 'an old try will not die': 'room', 'no door': 'door',
    'not now for an hour': 'server', 'not now': 'server', 'question': None, 'stopped': None, 'refused key': None}


def cause(row):
    """D.2's cause of a row: its `infra` field, or for a parked row the map's cause of its reason; else None."""
    if row.get('infra') in CAUSES:
        return row['infra']
    if row.get('ended') == 'parked':
        why = str(row.get('why') or '')
        return next((c for reason, c in MAP.items() if why.startswith(reason) and c), None)
    return None


def kind(row):
    if row.get('ended') == 'refused':
        return 'refused'
    if cause(row) or row.get('ended') in ('crashed', 'lost'):
        return 'infra'
    return 'counted'


def last_rows(rows):
    last = {}
    for row in rows:
        last[(str(row.get('cell')), str(row.get('task')), row.get('run'))] = row
    return last


def percentile(values, p):
    values = sorted(values)
    at = (len(values) - 1) * p
    lo, hi = int(at), min(int(at) + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (at - lo)


def rule_of(set_name):  # H.2, H.4: the rule a row's numbers are under
    s = str(set_name)
    if 'ms' in s.split('-')[1:]:  # no set records its rule (set.json holds the nine keys of 3.6): its name's part
        return "Microsoft's (every released assert shown and scored)"
    if s.startswith('mbpp'):
        return 'strict (one assert shown, hidden tests scored)'
    return 'hidden tests scored'


def cells(plan, rows, key='pass_end'):
    last = last_rows(rows)
    arms, by = [], {}
    for (cell, task, run), row in last.items():
        if cell not in arms:
            arms.append(cell)
        by.setdefault(cell, {}).setdefault(task, []).append(row)
    bases = [b + '#1' for b in plan.get('baselines') or [] if b + '#1' in by]
    base = bases[0] if bases else (arms[0] if arms else None)

    def counted(arm, task):
        return [r for r in by.get(arm, {}).get(task, []) if kind(r) == 'counted']

    def score(arm, task):
        c = counted(arm, task)
        return sum(1.0 for r in c if r.get(key)) / len(c)

    out = []
    for arm in arms:
        tasks = sorted(t for t in by[arm] if counted(arm, t))
        diffs = [score(arm, t) - score(base, t) for t in tasks if counted(base, t)]
        rng, boots = random.Random(0), []
        for _ in range(1000 if diffs else 0):
            pick = [diffs[rng.randrange(len(diffs))] for _ in diffs]
            boots.append(sum(pick) / len(pick))
        lo, hi = (percentile(boots, 0.025), percentile(boots, 0.975)) if boots else (0.0, 0.0)
        rows_of = [r for g in by[arm].values() for r in g]
        attempts = max([len(counted(arm, t)) for t in tasks] + [0])
        sets = sorted({str(r.get('set') or (arm.split('/')[3:4] or ['?'])[0].split(':')[0]) for r in rows_of})
        out.append({'arm': arm, 'set': sets[0] if len(sets) == 1 else 'mixed', 'tasks': len(tasks),
                    'attempts': attempts, 'all3': sum(1 for t in tasks if all(r.get(key) for r in counted(arm, t))),
                    'any3': sum(1 for t in tasks if any(r.get(key) for r in counted(arm, t))),
                    'pass_first': sum(1 for t in tasks if any(r.get('pass_first') and r.get('run') == 1
                                                              for r in counted(arm, t))),
                    'infra': sum(1 for r in rows_of if kind(r) == 'infra'),
                    'refused': sum(1 for r in rows_of if kind(r) == 'refused'),
                    'ci_low': round(lo, 6), 'ci_high': round(hi, 6), 'tie': attempts < 3 or lo <= 0 <= hi,
                    'reach': '+'.join(sorted({str(r.get('reach')) for r in rows_of})),
                    'task_list': tasks})
    return out


THEIRS = 'no, their test split as published'  # H.4: a number from their paper never ran our task ids


def same(c, result):  # H.4: whether this arm ran the first arm's questions
    return 'yes' if result and c['task_list'] == result[0]['task_list'] else 'no'


def harness_lines(result):
    lines = []
    for c in result:
        name = c['set'].split('-')[0]
        if name not in HMM:
            continue
        h = HMM[name]
        lines.append("HarnessMM (their paper, %s, %d tasks, rule Microsoft's, same questions %s): Codex CLI %s with "
                     'HarnessMM; DeepSeek Harness %s with HarnessMM | Ours (us, rule %s, same questions as the first '
                     'arm %s) %s: all3 %d/%d, any3 %d/%d, pass at try 1 of run 1 %d/%d; infra %d, refused %d; %s' % (
                         h[0], h[1], THEIRS, h[2], h[3], rule_of(c['set']), same(c, result), c['arm'], c['all3'],
                         c['tasks'], c['any3'], c['tasks'], c['pass_first'], c['tasks'], c['infra'], c['refused'],
                         'not separated' if c['tie'] else 'separated'))
    return lines or ['HarnessMM not compared: no cell of he164 or mbpp427']


def tables(result):
    """H.1 headline (one try per task), H.1 retries apart, H.2 to H.4 named rule, measurer and questions."""
    out = ['headline: arm | set | rule | same questions as the first arm | measured by | tasks | pass at try 1 '
           '(tries 1) | infra | refused | reach']
    for c in result:
        out.append('%s | %s | %s | %s | us | %d | %d/%d | %d | %d | %s' % (
            c['arm'], c['set'], rule_of(c['set']), same(c, result), c['tasks'],
            c['pass_first'], c['tasks'], c['infra'], c['refused'], c['reach']))
    for c in result:
        name = c['set'].split('-')[0]
        if name in HMM:
            h = HMM[name]
            out.append('HarnessMM with Codex CLI, Qwen3.5-4B | %s | %s | %s | their paper | %d | %s | n/a | '
                       'n/a | n/a' % (h[0], "Microsoft's", THEIRS, h[1], h[2].split(', ')[1]))
    out.append('retries (with hint; never a win over a one-attempt arm): arm | set | rule | same questions as the '
               'first arm | measured by | tasks | pass in the end, all runs | pass in the end, any run')
    for c in result:
        out.append('%s | %s | %s | %s | us | %d | %d/%d | %d/%d' % (c['arm'], c['set'], rule_of(c['set']),
                                                                   same(c, result), c['tasks'], c['all3'], c['tasks'],
                                                                   c['any3'], c['tasks']))
    return out


def main(argv):
    args, mode, want = argv[1:], None, None
    while args and args[0] in ('--harnessmm', '--tables', '--plan'):
        if args[0] == '--plan':
            if len(args) < 2 or not args[1].isdigit():
                break
            want, args = int(args[1]), args[2:]
        else:
            mode, args = args[0], args[1:]
    if len(args) != 1:
        sys.stderr.write('usage: endrun.py [--harnessmm | --tables] [--plan N] HOME_OR_LEDGER\n')
        return 2
    n, plan, rows = load(args[0], want)
    if n is None:
        sys.stderr.write('endrun.py: no plan row%s\n' % ('' if want is None else ' %d' % want))
        return 2
    result = cells(plan, rows)
    if mode == '--harnessmm':
        print('\n'.join(harness_lines(result)))
    elif mode == '--tables':
        print('\n'.join(tables(result)))
    else:
        print(json.dumps({'plan': n, 'cells': [{k: v for k, v in c.items() if k != 'task_list'} for c in result]},
                         separators=(',', ':')))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
