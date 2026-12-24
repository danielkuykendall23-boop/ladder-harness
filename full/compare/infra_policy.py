#!/usr/bin/env python3
"""compare/infra_policy.py [--plan N] HOME_OR_LEDGER: the infra rows of one plan (P16 23.12; P17 A.14, A.34, D.2, D.3).

It reads plan row N, or the last plan row, and only that plan's run rows; `reserve` rows are never read. A row is
infra when its `infra` field holds one of D.2's six causes, or when it ended `parked` with a reason the map below
sends to a cause. `refused` rows (a cap or a rule said no, P12 13.3) are neither infra nor a fail: counted apart.
A unit (cell, task, run) is run again at most `infra_reruns` times (the plan's, default 2): `rerun` counts infra rows
a later row of their unit followed, `excluded` the units whose last row is infra, which leave every denominator.
It prints one JSON line: the map, the reruns and, per arm, infra, rerun, excluded and refused.
"""
import json
import sys

from endrun import MAP, cause, cells, load  # one map, one plan rule, one pass count (D.12); never a reserve row


def main(argv):
    args, want = argv[1:], None
    if args[:1] == ['--plan'] and len(args) > 1 and args[1].isdigit():
        want, args = int(args[1]), args[2:]
    if len(args) != 1:
        sys.stderr.write('usage: infra_policy.py [--plan N] HOME_OR_LEDGER\n')
        return 2
    n, plan, rows = load(args[0], want)
    if n is None:
        sys.stderr.write('infra_policy.py: no plan row\n')
        return 2
    reruns = plan.get('infra_reruns', 2) if isinstance(plan.get('infra_reruns', 2), int) else 2
    arms, units = [], {}
    for row in rows:
        arm = str(row.get('cell'))
        if arm not in arms:
            arms.append(arm)
        units.setdefault((arm, str(row.get('task')), row.get('run')), []).append(row)
    out, passes = [], {c['arm']: c['pass_first'] for c in cells(plan, rows)}
    for arm in arms:
        mine = [(u, rs) for u, rs in units.items() if u[0] == arm]
        out.append({'arm': arm, 'infra': sum(1 for _, rs in mine for r in rs if cause(r)),
                    'rerun': sum(1 for _, rs in mine for r in rs[:-1] if cause(r)),
                    'excluded': sum(1 for _, rs in mine if cause(rs[-1])),
                    'refused': sum(1 for _, rs in mine for r in rs if r.get('ended') == 'refused'),
                    'pass_first': passes.get(arm, 0)})
    print(json.dumps({'plan': n, 'map': MAP, 'reruns': reruns, 'arms': out}, separators=(',', ':')))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
