#!/usr/bin/env python3
"""Print next/P14-phase2.md 21.2's per-cell quick columns for one plan row.
usage: quick.py HOME PLAN (or --home HOME PLAN); reads the ledger and door.log files; writes nothing."""
import hashlib, json, os, statistics, sys
def sha(text): return hashlib.sha256(text.encode('utf-8')).hexdigest()
def cell_id(cell): return sha(json.dumps(cell, sort_keys=True, separators=(',', ':'), ensure_ascii=False))[:16]
def base_name(cell):
    split = cell['split'] if isinstance(cell['split'], str) else 'tasks-' + sha(','.join(cell['split']))[:8]
    return '%s/%s/%s/%s:%s' % (cell['side'], cell['model'], cell['machine'], cell['set'], split)
def door_refused(home, rows):
    count = 0
    for row in rows:
        evidence = (row.get('data') or {}).get('evidence') or []
        first = evidence[0] if evidence and isinstance(evidence[0], (list, tuple)) and evidence[0] else None
        if not first or not isinstance(first[0], str):
            continue
        parts = first[0].split('/')
        try:
            with open(os.path.join(home, *parts[:4], 'door.log'), encoding='utf-8', errors='replace') as handle:
                count += sum(1 for line in handle if line.startswith('refused: not the arm'))
        except OSError:
            continue
    return count
def friction(home, rows):
    hints = walls = 0
    seen = set()
    for row in rows:
        evidence = (row.get('data') or {}).get('evidence') or []
        for item in evidence:
            rel = item[0] if isinstance(item, (list, tuple)) and item else item if isinstance(item, str) else None
            if not isinstance(rel, str):
                continue
            path = rel if os.path.isabs(rel) else os.path.join(home, rel)
            if path in seen:
                continue
            seen.add(path)
            base = os.path.basename(rel)
            if base.startswith('hint-') and base.endswith('.txt'):
                try:
                    if os.path.getsize(path) > 0:
                        hints += 1
                except OSError:
                    pass
            elif base == 'record.jsonl':
                try:
                    with open(path, encoding='utf-8', errors='replace') as handle:
                        for line in handle:
                            try: event = json.loads(line)
                            except ValueError: continue
                            if isinstance(event, dict) and event.get('kind') == 'wall.refuse':
                                walls += 1
                except OSError:
                    pass
    return hints, walls
def fmt(value, places=0):
    if value is None:
        return 'n/a'
    return '%.*f' % (places, value) if places else ('%d' % value if float(value).is_integer() else '%g' % value)
def summary(home, raw, foreign):
    rows = [row['data'] for row in raw if row.get('n') not in foreign]
    last = {(data.get('task'), data.get('run')): data for data in rows}
    done = [data for data in last.values() if data.get('ended') == 'done']
    spent = [data for data in rows if data.get('ended') in ('done', 'crashed', 'lost')]
    passes = sum(1 for data in done if data.get('pass_end'))
    def values(group, key):
        return [data[key] for data in group if isinstance(data.get(key), (int, float))
                and not isinstance(data.get(key), bool)]
    sent, secs, calls, usds = (values(spent, 'tokens_sent'), values(done, 'seconds'),
                               values(spent, 'calls'), values(spent, 'usd'))
    tries = sum(data.get('tries') or 0 for data in done)
    forged = sum(1 for data in rows if data.get('ended') == 'forged')
    hints, walls = friction(home, raw)
    return ('passes: %d; median tokens sent: %s; total tokens sent: %s; median seconds: %s; median calls: %s; '
            'tries used per pass: %s; dollars: %s; forged: %d; door-refused: %d; '
            'hints read: %d; wall refusals: %d') % (
        passes, fmt(statistics.median(sent) if sent else None), fmt(sum(sent) if sent else None),
        fmt(statistics.median(secs) if secs else None, 1), fmt(statistics.median(calls) if calls else None),
        fmt(tries / passes, 2) if passes else 'n/a', fmt(sum(usds) if usds else None, 6),
        forged, door_refused(home, raw), hints, walls)
def main(argv):
    args = argv[1:]
    if args and args[0] == '--home':
        args = args[1:]
    if len(args) != 2:
        sys.stderr.write('usage: quick.py [--home] HOME PLAN\n')
        return 2
    home, number = args[0], args[1]
    try:
        with open(os.path.join(home, 'ledger.jsonl'), encoding='utf-8') as handle:
            ledger = [json.loads(line) for line in handle if line.strip()]
        plan_n = int(number)
    except (OSError, ValueError) as exc:
        sys.stderr.write('quick: %s\n' % exc)
        return 2
    plan_row = next((row for row in ledger if row.get('kind') == 'plan' and row.get('n') == plan_n), None)
    if plan_row is None:
        sys.stderr.write('quick: row %s is no plan row\n' % number)
        return 2
    plan = plan_row['data']['file']
    plan_rows = [row for row in ledger if row.get('kind') == 'run' and (row.get('data') or {}).get('plan') == plan_n]
    foreign = {n for row in plan_rows for n in ((row.get('data') or {}).get('foreign') or [])}
    for cell in plan.get('cells') or []:
        cid = cell_id(cell)
        raw = [row for row in plan_rows if (row.get('data') or {}).get('cell_id') == cid]
        if not raw:
            print('cell: %s#%d: missing from ledger' % (base_name(cell), cell['rep']))
        else:
            print('cell: %s; %s' % (raw[0]['data'].get('cell'), summary(home, raw, foreign)))
    return 0
if __name__ == '__main__':
    sys.exit(main(sys.argv))
