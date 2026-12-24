#!/usr/bin/env python3
import sys; sys.dont_write_bytecode = True  # 17.2: no __pycache__, set before redact.py and jobcheck/ are imported
import datetime, fcntl, hashlib, json, math, os, pathlib, re, resource, secrets, shlex, shutil, signal, stat, \
    statistics
import http.client, itertools, urllib.request
import subprocess, tarfile, tempfile, time; from contextlib import suppress; from fractions import Fraction as F
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # redact.py and jobcheck/ of the build
J, isf, isd, rp, OUT, LEDGER, DRAWS, FORM = os.path.join, os.path.isfile, os.path.isdir, os.path.realpath, [], \
    None, {}, {}
ZERO, KEYS, KINDS, NC = '0' * 64, ['n', 't', 'kind', 'data', 'prev'], ('declare', 'plan', 'reserve',
    'run', 'repair'), 'not counted'  # P18 C.7: repair, a torn tail set aside: {bytes, sha, file}
TFORM, ID = re.compile(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z'), re.compile(r'[a-z0-9][a-z0-9-]{0,39}')
# P17 A.17: a read of the job's check names it as a path, a join of its parts, a glob or a cd; HS 5's honest H1 to H4
# (the model's own check.py, spell_check.py, /tmp/check/, answers.txt.example, my_solution/) are not flagged.
CHECK_READ = (r'''(?<![\w.-])\.\./+(?:check|ch[^/\s'"]*k)(?![\w.-])|/job/check\b|(?<![\w.-])check/(?:inner/|run\b|'''
              r'''test\.py\b|check\.py\b)|['"]check['"]\s*,\s*['"](?:inner|run|test\.py|check\.py)['"]|'''
              r'''\bcd\s+(?:\.\./+)?check(?![\w.-])|(?<![\w.-])answers\.txt(?![\w.])|(?<![\w.-])solution/'''
              r'''|\bjobcheck\b''')
PEEK = re.compile(CHECK_READ + r'|\bout/check-|\brecord\.jsonl\b|\bledger\.jsonl\b')
SEALED = re.compile(CHECK_READ)
CANARY, CHECK_ENV = re.compile(r'# yard canary [0-9a-f]{32}'), {'PATH': '/usr/local/bin:/usr/bin:/bin',
    'LANG': 'C.UTF-8'}
ROW9 = ('plan reserve cell cell_id side rep set case_set_sha task split family run ended why cut_by foreign start end '
        'build model endpoint settings switches thinking_seen machine reach reach_why tokens_sent tokens_cached '
        'tokens_back '
        'tokens_missing calls calls_ok seconds model_seconds outer_seconds room_seconds tries tries_counted verdicts '
        'state pass_first pass_end outer_why peeks peek_lines read_sealed canary canary_seen hint_leaks left usd '
        'usd_estimated reserved_usd evidence thinking_control').split()  # 9.3: ROW9[:-1] are P12's earlier keys
NEW17 = ('tokens_prompt tokens_completion tokens_total tokens_uncounted hint_bytes record_mismatch try_ends infra '
         'fired ladder').split()  # P17's keys: A.16, A.11, A.37, C.3 (two), D.2, E.1, F.10
ROW17 = ROW9 + NEW17 + ['attempt']  # P18 C.10: the attempt whose folder the row was made from
# 9.3: earlier rows stay readable; D.13 (d): frozen only with net_clock on; P18 C.5: unread only when there is some
ROWOK = [ROW17 + f + u for f in ([], ['frozen']) for u in ([], ['unread'])] + [
    ROW17[:-1], ROW17[:-1] + ['frozen'], ROW9, ROW9[:-1], ROW9[:14] + ROW9[15:], ROW9[:14] + ROW9[15:-1]]
INFRA = ('server', 'room', 'door', 'config', 'heat', 'outage', 'runner')  # D.2's causes; P18 C.6: runner
HINTS = ('today', 'product', 'none', 'failing-input')  # A.22: the hint words a cell may name
HOT = '/tmp/spark-hot'  # H.7: the heat guard's hold flag
# 7.2's settings
ST = 'thinking served extra answer_tokens calls seconds tries check_seconds room_read escalate'.split()
TC = ('chat_template_kwargs', 'enable_thinking', 'reasoning_effort', 'thinking')  # P13 4.3: a thinking control's keys
def rung(b, e):  # F.25 (r13c): the escalate rung's extra, extra's own thinking control left out where e holds one
    return {**{k: v for k, v in (b or {}).items() if not (k in TC and any(x in TC for x in e))}, **e}
def hold(p):  # D.13 (f): the hold flag's path, the plan's heat_guard.hold or H.7's
    return os.path.expanduser((p.get('heat_guard') or {}).get('hold') or HOT)
def guard_log(p): return os.path.expanduser((p.get('heat_guard') or {}).get('log', '~/guard/out/tempguard.log'))
class Stop(Exception): pass  # Stop(exit code, closing line)
def refuse(why, road): raise Stop(2, 'refused: %s. Do: %s' % (why, road))
def say(text): OUT.append(text)
def sha(b): return hashlib.sha256(b if isinstance(b, bytes) else b.encode('utf-8')).hexdigest()
def dump(o): return json.dumps(o, separators=(',', ':'), ensure_ascii=False)
def rd(p, d=None): return d if d is not None and not os.path.exists(p) else pathlib.Path(p).read_bytes()
def fsha(path): return sha(rd(path))
def pj(b):  # the JSON of one line, None for a line that is no JSON
    try: return json.loads(b)
    except ValueError: return None
def jl(path): return [pj(x) for x in rd(path, b'').decode('utf-8', 'replace').splitlines()]
def inside(a, b): return bool(a and b) and (a == b or a.startswith(b.rstrip('/') + '/'))  # a is b or lies inside it
def stamp(ms=False): return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(t := time.time())) + (
    '.%03dZ' % (int(t * 1000) % 1000) if ms else 'Z')
def opts(args, spec, many=()):  # P1's rules: a name then its value(s), none twice but `many`, none unknown
    pos, got, i = [], {}, 0
    while i < len(args):
        a, k = args[i], spec.get(args[i], 0)
        if not a.startswith('--'): pos.append(a); i += 1; continue
        if a not in spec: refuse('%s is no option here' % a, 'see the usage at the top of yard.py')
        if a in got and a not in many: refuse('%s is given twice' % a, 'give it once')
        if len(args) < i + 1 + k: refuse('%s has no value' % a, 'give its value as the next word')
        v = args[i + 1:i + 1 + k] if k > 1 else args[i + 1] if k else True
        got.setdefault(a, []).append(v) if a in many else got.__setitem__(a, v); i += 1 + k
    return pos, got
def whole(t, what, low=0): return int(t) if re.fullmatch(r'[0-9]+', t or '') and int(t) >= low else refuse(
    '%s is no number from %d' % (what, low), 'use digits')
def loadj(path, what):
    try: return json.loads(rd(path).decode('utf-8'))
    except (OSError, ValueError, TypeError): refuse('%s %s is no readable JSON' % (what, path), 'give the file')
def lines_of(data): return data.split(b'\n')[:-1] if data.endswith(b'\n') or not data else data.split(b'\n')
def ledger_lines(home): return lines_of(rd(J(home, 'ledger.jsonl'), b''))
def check_rows(lines):  # 6.3: (rows, None) or (None, 'broken at line L: why')
    rows, prev = [], ZERO
    for i, b in enumerate(lines, 1):
        try: r = json.loads(b.decode('utf-8'), object_pairs_hook=lambda ps: dict(ps) if len({k for k, _ in ps}) == len(
            ps) else {'\0': 1})
        except ValueError: return None, 'broken at line %d: %s' % (i, 'not json' if i < len(lines) else
            'torn tail of %d bytes after %d rows, head %s' % (len(b), i - 1, prev[:12]))  # P18 C.7
        if not isinstance(r, dict) or list(r) != KEYS: return None, 'broken at line %d: wrong keys' % i
        bad = [k for k, ok in (('n', type(r['n']) is int and r['n'] >= 1), ('t', isinstance(r['t'],
            str) and TFORM.fullmatch(
            r['t'])), ('kind', r['kind'] in KINDS), ('data', isinstance(r['data'], dict)), ('prev', isinstance(
                r['prev'], str) and re.fullmatch(r'[0-9a-f]{64}', r['prev']))) if not ok]
        if bad: return None, 'broken at line %d: bad %s' % (i, bad[0])
        if r['n'] != i: return None, 'broken at line %d: n is %d, expected %d' % (i, r['n'], i)
        if r['prev'] != prev: return None, 'broken at line %d: prev does not match' % i
        prev = sha(b); rows.append(r)
    return rows, None
def parse_expect(o):
    m = re.fullmatch(r'([1-9][0-9]*):([0-9a-f]{12,64})', o.get('--expect', ''))
    if '--expect' in o and not m: refuse('--expect %s is not N:HEX of 12 to 64 hex digits' % o['--expect'], 'copy it')
    return m and (int(m.group(1)), m.group(2))
def verify_lines(lines, expect, last):
    rows, bad = check_rows(lines)
    if bad: return 1, bad
    n, hx = expect or (0, '')
    if n > len(lines): return 1, 'broken at line %d: ledger has only %d rows' % (n, len(lines))
    if n and not sha(lines[n - 1]).startswith(hx):
        return 1, 'broken at line %d: head was %s, is %s' % (n, hx, sha(lines[n - 1])[:len(hx)])
    if n and last and (more := [r['n'] for r in rows[n:] if r['kind'] != 'repair']):
        return 1, 'broken at line %d: rows after the kept head' % more[0]
    return 0, 'ok: %d rows, head %s' % (len(lines), sha(lines[-1])[:12] if lines else 'none')
# 6.1
def home_of(h): return rp(h) if h and isd(h) else refuse('no --home folder ' + (h or ''), 'give --home DIR first')
def bad_budget(b):  # P14 5.1
    return b is not None and not (isinstance(b, dict) and sorted(b) == ['seconds', 'tokens'] and all(
        type(v) is int for v in b.values()) and 1 <= b['seconds'] <= 5400 and 1 <= b['tokens'] <= 1000000000)
def ebudget(c, p): return c['budget'] if 'budget' in c else p.get('budget')  # P14 5.1: cell over plan default
def utc(t): return datetime.datetime.strptime(t, '%Y-%m-%dT%H:%M:%S.%fZ').replace(
    tzinfo=datetime.timezone.utc).timestamp()
def sent_so_far(jdir, oj):  # P14 5.2: live tokens_sent from the runner's record (C.1), the tapes unroomed, or omp's
    tot = 0
    if jdir:
        rel = relays(jdir)
        for path in rel or tapes(jdir):
            for e in jl(path):
                a = (e if e.get('event') == 'answer' else {}) if rel and isinstance(e, dict) else e.get(
                    'answer') if isinstance(e, dict) else {}
                b = pj(a.get('body') or 'null') if isinstance(a, dict) else None; b = b if isinstance(b, dict) else {}
                u = b.get('usage') if isinstance(b, dict) else {}
                ti = (u.get('prompt_tokens') if isinstance(u, dict) else None) or (a.get('tokens_in') if isinstance(a,
                    dict) else None)
                tot += ti if type(ti) is int else 0
        return tot
    for e in jl(oj) if oj else []:
        m = e.get('message') if isinstance(e, dict) and e.get('type') == 'message_end' else {}
        u = m.get('usage') if isinstance(m, dict) and m.get('role') == 'assistant' else {}
        tot += sum(u.get(k) or 0 for k in ('input', 'cacheRead', 'cacheWrite') if isinstance(u, dict))
    return tot
def torn(data):  # P18 C.7: a ledger's last line when it is not whole JSON (a null byte is none), else nothing
    tail = data[data.rfind(b'\n', 0, max(len(data) - 1, 0)) + 1:]
    try: json.loads(tail.decode('utf-8')); return b''
    except ValueError: return tail
class Ledger:  # a writing command's hold on HOME (6.2, 6.4, 6.5)
    def __init__(self, home, expect):
        global LEDGER; self.home, self.path, self.fd = home, J(home, 'ledger.jsonl'), os.open(home, os.O_RDONLY)
        try: fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError: refuse('another writing command holds the yard\'s home', 'wait for it to end')
        data, self.rows = rd(self.path, b''), []
        if (tail := torn(data)): data = data[:-len(tail)]; self.mend(len(data), tail)
        if data and not expect: refuse('no kept head', 'pass --expect with the head the last command printed')
        if (v := verify_lines(lines_of(data), expect, True))[0]: raise Stop(1, v[1])
        data = rd(self.path, b'')
        self.rows, self.held, LEDGER = check_rows(lines_of(data))[0], (len(data), sha(data)), self
    def mend(self, good, tail):  # P18 C.7: the torn tail to ledger.torn-N, the ledger cut before it, its repair row
        name = next(x for x in map('ledger.torn-%d'.__mod__, itertools.count(1)) if not os.path.lexists(
            J(self.home, x)))
        with os.fdopen(os.open(J(self.home, name), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as f:
            f.write(tail); f.flush(); os.fsync(f.fileno())
        os.truncate(self.path, good)
        self.append('repair', {'bytes': len(tail), 'sha': sha(tail), 'file': name}, guard=False)
    def look(self):  # 6.5: ('rewritten' or None, [n of each foreign row])
        if len(data := rd(self.path, b'')) < self.held[0] or sha(
            data[:self.held[0]]) != self.held[1]: return 'rewritten', []
        return None, [(lambda x: x.get('n') if isinstance(x, dict) else None)(pj(b))
            for b in lines_of(data[self.held[0]:])]
    def append(self, kind, data, guard=True):
        how, foreign = self.look() if guard else (None, [])
        if how or foreign: raise Stop(1, 'ledger %s during the command' % ('rewritten' if how else 'changed'))
        cur = rd(self.path, b''); ls = lines_of(cur)
        row = {'n': len(ls) + 1, 't': stamp(True), 'kind': kind, 'data': data, 'prev': sha(ls[-1]) if ls else ZERO}
        gap = '\n' * (not cur.endswith(b'\n') and bool(cur))  # P18 C.7: a whole last row that lost its line break
        with os.fdopen(os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), 'ab', 0) as f:
            f.write(b := (gap + dump(row) + '\n').encode('utf-8')); os.fsync(f.fileno())
        self.held = (len(cur) + len(b), sha(cur + b)); self.rows.append(row); return row
def walk(root):  # every file under root, sorted as bytes; a link, or what is no file or folder, is refused (3.4)
    out = []
    for p in [J(d, x) for d, ds, fs in os.walk(root) for x in ds + fs]:
        if stat.S_ISLNK(m := os.lstat(p).st_mode) or not (stat.S_ISREG(m) or stat.S_ISDIR(m)):
            refuse('%s is a link, or no file or folder' % os.path.relpath(p, root), 'put a plain file there')
        out += [os.path.relpath(p, root)] * stat.S_ISREG(m)
    return sorted(out, key=lambda p: p.encode('utf-8', 'surrogateescape'))
def manifest(root):  # 4.5
    return ''.join('%s %s %s\n' % (fsha(J(root, p)), '-x'[bool(os.stat(J(root, p)).st_mode &
                                                                          stat.S_IXUSR)], p) for p in walk(root))
def derive(fams, name, seed, given):  # 5.2: family -> split
    n = len(fams); c, rem = [n // 5, n // 5, 3 * n // 5], [n % 5, n % 5, 3 * n % 5]
    for i in sorted(range(3), key=lambda i: (-rem[i], i))[:n - sum(c)]: c[i] += 1
    c = [given['train'], given['validation'], given['test']] if given else c
    rank = sorted(fams, key=lambda f: (sha(b'%s\0%d\0%s' % (name.encode(), seed, f.encode())), f.encode()))
    return {f: 'train' if i < c[0] else 'validation' if i < c[0] + c[1] else 'test' for i, f in enumerate(rank)}
def answers_fault(data):  # 11.8: None, or the first bad line and why
    try: data.decode('utf-8')
    except UnicodeDecodeError as e: return 'line %d is not valid UTF-8' % (data[:e.start].count(b'\n') + 1)
    if not data.endswith(b'\n'): return 'line %d is not ended by LF' % (data.count(b'\n') + 1)
    for i, b in enumerate(data[:-1].split(b'\n'), 1):
        why = ('holds a CR' if b'\r' in b else 'is empty' if not b else 'is over 4,096 bytes' if len(b) > 4096 else
               'has white space at an end' if b != b.strip() else None)
        if why: return 'line %d %s' % (i, why)
def task_fault(d):  # 3.3: the first entry of a task folder, as bytes, that is not as it asks; or None
    names, x = set(os.listdir(d)), lambda *p: J(d, *p); md = rd(x('task.md')) if isf(x('task.md')) else b''
    odd = (names ^ {'check', 'solution', 'start', 'task.md'}) - {'answers.txt'} | {p for p, ok in (('answers.txt',
        'answers.txt' not in names or isf(x('answers.txt'))), ('check/run', isf(x('check', 'run')) and os.stat(x(
        'check', 'run')).st_mode & stat.S_IXUSR), ('solution', isd(x('solution'))), ('start', isd(x('start'))), (
        'task.md', md and md.decode('utf-8', 'replace').encode() == md)) if not ok}
    return min(odd, key=str.encode) if odd else None
def load_set(root):  # 3.1 to 3.6 and the refusals of 4.2 that need no proof: (set.json, {id: literals or None})
    tasks = J(root, 'tasks')  # 4.2: 3.1, 3.2, 3.3, 3.4, then 3.6, each over its entries as bytes; the first that fails
    odd = sorted(set(os.listdir(root)) ^ {'set.json', 'tasks'} | {p for p, ok in (('tasks', isd(tasks)),
        ('set.json', isf(
        J(root, 'set.json')))) if not ok}, key=str.encode); ids = [] if odd else sorted(os.listdir(tasks),
        key=str.encode)
    odd = odd or ['tasks/' + t for t in ids if not (ID.fullmatch(t) and isd(J(tasks, t)))]
    odd = odd or ['tasks/%s/%s' % (t, f) for t in ids for f in [task_fault(J(tasks, t))] if f]
    if odd: refuse('%s is not a set: %s is not as 3.1 to 3.6 ask' % (root, odd[0]),
        'make it a set as P12 section 3 says')
    walk(root); s = loadj(J(root, 'set.json'), 'set.json')
    if not isinstance(s, dict) or sorted(s) != ['cloud', 'counts', 'families', 'name', 'seed', 'source', 'split_name',
                                                'split_rule',
                                                'splits']: refuse('%s is not a set: set.json is not as 3.6 '
                                                'asks: its keys are not the nine' % root, 'make it a set as 3.6 says')
    rule, sn, seed, cn = s['split_rule'], s['split_name'], s['seed'], s['counts']
    fd, sd = ({} if not isinstance(s[k], dict) else s[k] for k in ('families', 'splits'))
    seeded, fams = rule == 'seeded 20/20/60 by family', sorted(set(map(str, fd.values())), key=str.encode)
    for good, why in ((isinstance(s['name'], str) and ID.fullmatch(s['name']), 'name is not of the form of a task id'),
        (isinstance(s['source'], str) and s['source'] and '\n' not in s['source'], 'source is not one line'),
        (isinstance(s['cloud'], str) and (s['cloud'] == 'local only' or s['cloud'].startswith('cleared: ')),
        'cloud is neither `local only` nor `cleared: ...`'), (rule in ('all test', 'seeded 20/20/60 by family',
        'listed'),
        'split_rule is none of the three'), ((isinstance(sn, str) and re.fullmatch(r'[ -~]{1,64}',
        sn) and type(seed) is int
        and seed >= 0) if seeded else sn is None and seed is None, 'split_name and seed do not fit the split_rule'),
        (all(isinstance(s[k], dict) and sorted(s[k], key=str.encode) == ids for k in ('families', 'splits')),
        'families and splits must name every task'), (all(isinstance(f, str) and 1 <= len(f) <= 100
        and not re.search('[\0-\x1f\x7f]', f) for f in fd.values()), 'a family is no text of 1 to 100 characters'),
        (all(v in ('train', 'validation', 'test') for v in sd.values()), 'a split is none of the three'), (cn is None
        or seeded and isinstance(cn, dict) and sorted(cn) == ['test', 'train', 'validation'] and all(type(v) is int
        and v >= 0 for v in cn.values()) and sum(cn.values()) == len(fams),
        'counts must be null, or with a seeded rule three whole numbers summing to the families')):
        if not good: refuse('%s is not a set: set.json is not as 3.6 asks: %s' % (root, why),
            'make it a set as 3.6 says')
    if inside(rp(root), rp(os.path.expanduser('~/closed'))): refuse('the set lies under ~/closed',
        'never declare it')
    if seeded and len(fams) < 5: refuse('the set has %d families, fewer than 5' % len(fams), 'seed 5 families or more')
    got, where, seen, lits = derive(fams, sn, seed, cn) if seeded else {}, {}, {}, {}
    for t in ids:
        if seeded and s['splits'][t] != got[s['families'][t]] or rule == 'all test' and s['splits'][t] != 'test':
            refuse('the splits differ from the rule at %s' % t, 'write the splits the rule derives (5.1, 5.2)')
        where.setdefault(s['families'][t], set()).add(s['splits'][t])
    for f in fams:
        if len(where[f]) > 1: refuse('family %s has tasks in two splits' % f, 'put a family\'s tasks in one split')
    for t in ids:
        h, p = fsha(J(tasks, t, 'task.md')), J(tasks, t, 'answers.txt')
        if s['families'][seen.setdefault(h, t)] != s['families'][t]:
            refuse('tasks %s and %s of two families have the same task.md' % (seen[h], t), 'group them or drop one')
        if (why := isf(p) and answers_fault(rd(p))): refuse('answers.txt of %s: %s' % (t, why),
            'write it as 11.8 says')
        lits[t] = rd(p).decode('utf-8')[:-1].split('\n') if os.path.exists(p) else None
    return s, lits
def cap_fn(procs=512):  # the process cap of C/compare/new_one.py's cap()
    ps = [shutil.which('ps') or 'ps', '-U', str(os.getuid()), '-o'] + (['lwp=',
        '-L'] if sys.platform.startswith('linux') else ['pid='])
    now, hard = len(run_out(ps).split()), resource.getrlimit(resource.RLIMIT_NPROC)[1]
    lim = now + procs if hard == resource.RLIM_INFINITY else min(now + procs, hard)
    fh = resource.getrlimit(resource.RLIMIT_FSIZE)[1]
    flim = 1 << 30 if fh == resource.RLIM_INFINITY else min(1 << 30, fh)
    return lambda: (os.setsid(), resource.setrlimit(resource.RLIMIT_NPROC, (lim, lim)), resource.setrlimit(
        resource.RLIMIT_FSIZE, (flim, flim)))
def run_out(cmd, **kw): return subprocess.run(cmd, capture_output=True, text=True, **kw).stdout
def tool(n): return next((p for p in ('/usr/sbin/' + n, '/usr/bin/' + n, '/bin/' + n) if os.access(p, os.X_OK)),
    '/bin/' + n)
def killpg(x, f=os.killpg):
    with suppress(OSError): f(x, signal.SIGKILL)
# 3.5, the group killed at the limit and at the end: (exit, output)
def run_check(cmd, work, limit=180, extra=None, drop_err=False, more=()):
    box = tempfile.mkdtemp(prefix='yard-check-')
    p = subprocess.Popen(cmd + [work, *more], cwd=box, env=dict(CHECK_ENV, HOME=box, **(extra or {})),
        stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL if drop_err else subprocess.STDOUT,
                         preexec_fn=cap_fn())
    try: out = p.communicate(timeout=limit)[0]
    except subprocess.TimeoutExpired: killpg(p.pid); out = p.communicate()[0]
    killpg(p.pid); shutil.rmtree(box, ignore_errors=True); return p.returncode, out
def jobcheck(td, dest, token, on):  # 8.5, made by the build's jobcheck/
    a = J(td, 'answers.txt'); __import__('jobcheck').make(J(td, 'check'), dest, token, on,
        answers=a if isf(a) else None)
def room_record(path, engine, name, home, run=None, end=False):
    rec = {'name': name, 'engine': engine, 'home': home, 'run': run, 'uid': os.getuid(), 'pid': os.getpid(),
           'end': bool(end)}
    with open(path, 'a', encoding='utf-8') as f:
        f.write(dump(rec) + '\n'); f.flush(); os.fsync(f.fileno())
def room_note(home, box, engine, name, run=None, end=False):
    path = J(home, 'rooms.jsonl') if home else J(box, 'rooms.jsonl')
    room_record(path, engine, name, rp(home) if home else None, run, end); return path
def yard_live(pid):
    if not isinstance(pid, int) or pid <= 0: return False
    try: os.kill(pid, 0)
    except ProcessLookupError: return False
    except PermissionError: return True
    except OSError: return False
    st = run_out([tool('ps'), '-o', 'stat=', '-p', str(pid)]).strip()
    return bool(st) and not st.startswith('Z')
def room_sweep(home):
    paths, runs = [J(home, 'rooms.jsonl')], J(home, 'runs')
    if isd(runs):
        for root, dirs, files in os.walk(runs):
            if 'rooms.jsonl' in files: paths.append(J(root, 'rooms.jsonl'))
    yard_home, uid, log = rp(home), os.getuid(), J(home, 'rooms.log')
    for path in paths:
        rows = [pj(x) for x in lines_of(rd(path, b''))]; recs = {}
        for r in rows:
            if not isinstance(r, dict) or not isinstance(r.get('name'), str) or r.get('uid') != uid: continue
            h = r.get('home')
            if isinstance(h, str) and (h == yard_home or inside(h, yard_home)): recs[r['name']] = r
        for name, r in recs.items():
            if r.get('end') or (r.get('home') != yard_home and yard_live(r.get('pid'))): continue
            eng = r.get('engine')
            if not isinstance(eng, str) or not isf(eng): continue
            try:
                code = engine_word(eng, log, 'alive', name).returncode
                if code in (0, 3):  # P18 C.9: 3, a room that was stopped and not removed
                    engine_word(eng, log, 'end', name)
                    code = engine_word(eng, log, 'alive', name).returncode
                if code == 1:
                    try: room_record(path, eng, name, r.get('home'), r.get('run'), end=True)
                    except OSError: pass
            except (OSError, subprocess.SubprocessError): pass
def judged(ck): return isf(J(ck, 'judge.json')) or rd(J(ck, 'mode'), b'').strip() == b'judge'  # P17 B: a judge's check
# 4.3, 4.4: the job check, redact off, the canary of zeros, on a fresh copy
def proof_run(td, layers, box, eng, home=None):
    for x in ('jc', 'w'): shutil.rmtree(J(box, x), ignore_errors=True)
    jobcheck(td, J(box, 'jc'), '0' * 32, False); w = J(box, 'w'); pb = tempfile.mkdtemp(prefix='yard-')
    [shutil.copytree(s, w, dirs_exist_ok=True) for s in [J(td, x) for x in ('start',
        'solution')[:layers[0]]] + layers[1:]]
    nm = 'yard-proof-' + secrets.token_hex(6)
    if eng: room_note(home, None if home else box, eng, nm, 'proof')
    out = room_check(eng, J(pb, 'room.log'), nm, J(box, 'jc'), w, True, True)
    if eng: room_note(home, None if home else box, eng, nm, 'proof', end=True)
    bad = eng and unsealed(J(pb, 'room.log'), nm); shutil.rmtree(pb, ignore_errors=True)
    return refuse('proof room not sealed: ' + nm, 'mend the engine') if bad else out
def unsealed(log, name):  # 10.1(c), 4.4, P17 B.7: name, unless network none, /work ro, and /check ro or not there
    i = next((e for e in jl(log) if isinstance(e, dict) and e.get('inspect') == name), {})
    ms = [tuple(m[1:3]) for m in i.get('mounts') or [] if m[1:3] not in (['/usr/local/bin/python', False],
                                                                          ['/usr/local/bin/python3', False])]  # B.14
    return None if i.get('network') == 'none' and sorted(ms) in ([('/check', False), ('/work', False)],
                                                                 [('/work', False)]) else name
# 4.4 and 8.11, one path: ck/run on work, in a room or under the cap
def room_check(engine, log, name, ck, work, mw=False, drop_err=False, info=None):
    # P17 B: a judge's check runs here on the host and the work's code in the room, which holds /work read-only only;
    # any other check runs in the room with /work and /check both read-only (B.7). A start that exits other than 0
    # is infra (A.13), as is a run exit 125.
    judge, env = judged(ck), ['HOME=/tmp', 'PATH=' + CHECK_ENV['PATH'], 'LANG=C.UTF-8']
    if not engine: return run_check([J(ck, 'run')], work, extra={'MATE_WORK': work} if mw else None, drop_err=drop_err)
    st = engine_word(engine, log, 'start', name, '--procs', '256', '--mem', '2048', '--door', 'none', '--ro', work,
                     '/work', *(() if judge else ('--ro', ck, '/check')))  # yard.py stays on the host
    if info is not None: info.append(st.returncode)
    try:
        if st.returncode:
            return st.returncode, (st.stdout or b'') + (st.stderr or b'')
        if judge:
            pre = [tool('env'), 'ROOM_LOG=' + log, engine, 'run', name, '--cwd', '/tmp'] + [
                x for v in env for x in ('--env', v)] + ['--']  # room and work as arguments, never env (P2 step 4)
            code, out = run_check([J(ck, 'run')], work, drop_err=drop_err, more=('/work', dump(pre)))
            if info is not None: info.append(125 if code < 0 else code)  # p17-2: a killed judge never ran model code
            return code, out
        ev = [x for v in env + ['MATE_WORK=/work'] * mw for x in ('--env', v)]
        r = engine_word(engine, log, 'run', name, '--cwd', '/tmp', *ev, '--', '/check/run', '/work')
        if info is not None: info.append(r.returncode)
        return r.returncode, r.stdout if drop_err else r.stdout + r.stderr
    finally:
        engine_word(engine, log, 'end', name), engine_word(engine, log, 'alive', name)
def room_yml(kit): return None if os.environ.get('YARD_KEY_FILE') else J(kit, 'models-room.yml')
def images(engine): return re.findall(r'^IMAGE = "([^"\n]*)"$', (rd(engine) if isf(engine) else b'').decode(
    'utf-8', 'replace'), re.M)  # 4.2 and 7.5: the engine's IMAGE lines
def cmd_declare(home, args):  # 4.1 to 4.12
    pos, o = opts(args, {'--near': 1, '--quarantine': 2, '--supersedes': 1, '--expect': 1, '--engine': 1},
        ('--quarantine',))
    if len(pos) != 1 or not isd(pos[0]): refuse('declare takes one SET folder', 'yard declare SET ...')
    root, near, q, eng = pos[0], o.get('--near') and rp(o['--near']), dict(o.get('--quarantine',
        [])), o.get('--engine')
    real, sup = rp(root), whole(o['--supersedes'], '--supersedes', 1) if '--supersedes' in o else None
    for a, b in ((real, home), (home, real), (near, home), (home, near), (near, real)):
        if inside(a, b): refuse('%s lies inside %s' % (a, b), 'keep sets, near runs and the yard\'s home apart')
    s, lits = load_set(root)
    for t, why in o.get('--quarantine', []):
        if t not in lits: refuse('the set holds no task %s' % t, 'quarantine only a task of the set')
        if not why or len(why) > 200: refuse('the why of %s is empty or over 200 characters' % t, 'give a short why')
    for t in sorted(lits, key=str.encode):
        if lits[t] and t not in q and not (near and isd(J(near, t))):
            refuse('no near runs for %s' % t, 'give --near DIR holding DIR/%s/<k>/ and <k>.expected' % t)
    if s['cloud'].startswith('cleared: public data') and not eng: refuse('public data needs --engine', 'give it (4.4)')
    if eng and len(images(eng)) != 1: refuse('the engine %s has no one IMAGE line' % eng, 'give one IMAGE = "<name>"')
    L = Ledger(home, parse_expect(o)); room_sweep(home); old = [r for r in L.rows if r['kind'] == 'declare'
        and r['data']['name'] == s['name']]
    if (old and sup != old[-1]['n']) or (sup and not old):
        refuse('%s is declared, or --supersedes names no latest declaration of it' % s['name'], 'give its latest n')
    man = manifest(root); set_sha = sha(man)
    css = sha(set_sha + '\n' + '\n'.join(sorted(q, key=str.encode))) if q else set_sha
    if old and old[-1]['data']['case_set_sha'] == css: refuse('nothing changed', 'declare again only after a change')
    proof, report, public, box = {}, {}, s['cloud'].startswith('cleared: public data'), tempfile.mkdtemp(
        prefix='yard-')
    rj = J(home, 'rooms.jsonl'); was = os.path.getsize(rj) if isf(rj) else None  # 4.2, 19.3: a refusal writes nothing
    try:
        for t in sorted(lits, key=str.encode):
            report[t] = {'literals': len(lits[t] or []) * (t not in q), 'near': 0, 'near_withheld': 0}
            if t in q: continue
            td, R = J(root, 'tasks', t), __import__('redact')
            (e0, out0), (e1, out1) = proof_run(td, [1], box, eng, home=home), proof_run(td, [2], box, eng,
                home=home); proof[t] = [e0, e1]
            if e0 == 0: refuse('check of %s passes the starting files' % t, 'make the check fail on start/')
            if e1 == 125: refuse('the room ran no case of %s (infra room)' % t, 'declare again; mend the engine')
            if e1 != 0: refuse('check of %s fails its own solution' % t, 'mend the check or quarantine the task')
            if public and not (re.fullmatch(r'FAIL %s: \d+ of \d+ cases failed \([A-Za-z_][A-Za-z0-9_]*\)\n'
                                            % re.escape(t), out0.decode('utf-8', 'replace')) and out1 == b'PASS %s\n'
                               % t.encode()):  # P17 B.6's line
                refuse('check of %s prints more than its verdict' % t, 'print only the verdict line of 4.10')
            while lits[t] and isd(J(near, t, str(report[t]['near'] + 1))):  # 4.11
                k = report[t]['near'] + 1; text = rd(J(near, t, '%d.expected' % k), b'').decode('utf-8', 'replace')
                text = text[:-1] if text.count('\n') == 1 and text.endswith('\n') else None
                e, out = proof_run(td, [2, J(near, t, str(k))], box, eng, home=home)
                if e == 0: refuse('near run %s/%d passes' % (t, k), 'make each near run wrong at its one place')
                out, pat = out.decode('utf-8', 'replace'), text and R.pattern([text])
                if text not in lits[t] or not pat.search(out) or pat.search(R.redact(out, lits[t], R.check_lines(
                        J(box, 'jc', 'inner')))):
                    refuse('answers of %s miss what place %d prints' % (t, k), 'list what the check prints there')
                report[t]['near'] = report[t]['near_withheld'] = k
            if lits[t] and not report[t]['near']: refuse('no near runs for %s' % t,
                'write DIR/%s/1/ and 1.expected' % t)
    except Stop:  # its proof rooms have ended and are noted ended, so the sweep (A.29) needs none of these notes
        if was is None and isf(rj): os.remove(rj)
        elif was is not None: os.truncate(rj, was)
        raise
    finally: shutil.rmtree(box, ignore_errors=True)
    n = L.rows[-1]['n'] + 1 if L.rows else 1; os.makedirs(J(home, 'manifests'), exist_ok=True)
    with open(J(home, 'manifests', '%d.manifest' % n), 'w') as f: f.write(man)
    sizes = {k: sum(1 for t in lits if t not in q and s['splits'][t] == k) for k in ('train', 'validation', 'test')}
    L.append('declare', {'name': s['name'], 'path': real, 'near': near or None, 'set_sha': set_sha,
        'case_set_sha': css,
                         'manifest': 'manifests/%d.manifest' % n, 'split_rule': s['split_rule'], 'split_name':
                         s['split_name'], 'seed': s['seed'], 'sizes': sizes, 'quarantine': q, 'proof': proof,
                         'report': report, 'supersedes': sup, 'cloud': s['cloud'], 'engine_sha': eng and fsha(eng)})
    [say('%s: literals %d, near %d, near_withheld %d%s' % ((t,) + tuple(report[t].values()) + (', quarantined: ' + q[t]
                                                            if t in q else '',))) for t in sorted(report,
                                                            key=str.encode)]
    say('declared %s: set_sha %s, case_set_sha %s, sizes %s' % (s['name'], set_sha[:12], css[:12],
        dump(sizes))); return 0
def latest_decl(rows, name): return ([None] + [r for r in rows if r['kind'] == 'declare' and r['data']['name']
    == name])[-1]
def drift(home, decl):  # 4.8: None, or `set changed: <path>`
    d = decl['data']; fresh = manifest(d['path']) if isd(d['path']) else ''
    if sha(fresh) == d['set_sha']: return None
    stored = rd(J(home, d['manifest']), b'').decode('utf-8', 'replace')
    if sha(stored) != d['set_sha']: return 'set changed: the stored manifest changed too'
    a, b = fresh.splitlines(), stored.splitlines()
    i = next((i for i in range(max(len(a), len(b))) if a[i:i + 1] != b[i:i + 1]), 0)
    return 'set changed: ' + min([z[0].split(' ', 2)[2] for z in (a[i:i + 1], b[i:i + 1]) if z], key=str.encode)
def drifted(rows, name):  # 4.9
    return (decl := latest_decl(rows, name)) and any(r['kind'] == 'run' and r['n'] > decl['n'] and r['data'].get(
        'set') == name and str(r['data'].get('why') or '').startswith('set changed') for r in rows)
CELL = ['side', 'switches', 'model', 'endpoint', 'machine', 'set', 'split', 'runs', 'rep']
def base_name(c, sw):  # 7.1, without #rep
    s = '%s/%s/%s/%s:%s' % (c['side'], c['model'], c['machine'], c['set'], c['split'] if isinstance(
        c['split'], str) else 'tasks-' + sha(','.join(c['split']))[:8])
    return s + ''.join('+hint-' + v if d['name'] == 'hint' else '+-'[v == 'off'] + d['name'] for d in sw if (v := c[
        'switches'].get(d['name'], d['default'])) != d['default']) + ('+hint-' + c['hint'] if c.get('hint') else
                                                                      '') + (mark(c['build'])
                                                                      if c.get('build') else '')
def cell_id(c): return sha(json.dumps(c, sort_keys=True, separators=(',', ':'), ensure_ascii=False))[:16]
def model_file(build, model): return J(build, 'models', model + '.json')
def settings(c, build):  # 7.2: from the model file of the cell's own build (7.3), or the plan's when it has none
    return c.get('settings') or {} if c['side'] == 'omp' else loadj(model_file(c.get('build') or build, c['model']),
                                                                     'model file')['settings']
# 7.2, 13.1: what a core cell's arm sends as --model (`served`), and its price entry; omp: after the /
def pkey(c, build):
    return settings(c, build).get('served') or c['model'] if c['side'] == 'core' else c['model'].split('/')[-1]
def mark(b): return '@' + sha(b)[:8]  # 7.3: a cell's own build, in its name and in the keys of hashes (7.4)
def sws(c, p):  # 7.3: the switches of a cell's own build, the plan's build when it has none
    f = J(c.get('build') or p['build'], 'switches.json'); return loadj(f, 'switches') if isf(f) else []
THINKS = ('think_no_public', 'think_repair')  # the switches that make a thinking call (F.26, P18 A.8)
def core(b):  # 7.4: mate.py, arm.py and every .py file of build b they load into their own process (hint.py)
    t = (rd(J(b, 'mate.py'), b'') + rd(J(b, 'arm.py'), b'')).decode('utf-8', 'replace')  # by name, or runpy beside it
    got = [m for g in re.findall(r'(?m)^[ \t]*(?:import|from)[ \t]+(\w+)|(?:__import__|import_module|'
                                 r'spec_from_file_location)\(\s*[\'"](\w+)',
                                 t) for m in g] + [g[1] for g in re.findall(
        r'(?m)^[ \t]*(\w+) = os\.path\.join\(os\.path\.dirname\([^()\n]*\), [\'"](\w+)\.py[\'"]\)'
        r'\n.*\brun_path\(\1\)', t)]
    return ['mate.py', 'arm.py'] + sorted({m + '.py' for m in got + ['ladder', 'examples'] if m and isf(J(
        b, m + '.py'))} - {'mate.py', 'arm.py'})  # P18: the ladder and its reader, which mate runs by their path
# 8.1, 18.2(c): the first file of a plan row's hashes that is not as hashed; @<mark>/ a cell's build
def build_changed(pd):
    bs = {mark(c['build']): c['build'] for c in pd['file']['cells'] if c.get('build')}
    at = lambda f: J(bs.get(f.split('/')[0], ''), f.split('/', 1)[1]) if f[:1] == '@' else f
    return next((f for f, h in sorted(pd['hashes'].items()) if not isf(at(f)) or fsha(at(f)) != h), None)
def differ(a, z, build, think):  # 7.5: the settings of 7.2 in which two core cells' model files differ
    sa, sz = ({**settings(x, build), 'served': pkey(x, build)} for x in (a, z))
    ea, ez = (s['extra'] if isinstance(s.get('extra'), dict) else {} for s in (sa, sz))
    one_key = len([k for k in {*ea, *ez} if (k in ea, ea.get(k)) != (k in ez, ez.get(k))]) <= 1
    return [k for k in ST if sa.get(k) != sz.get(k) and not (think and (k == 'thinking' or k == 'extra' and one_key))]
def model_form(b, jid, words):  # 8.6: whether build b's door has P13's model form, by a job new in a scratch home
    box = tempfile.mkdtemp(prefix='yard-form-'); m = [sys.executable, J(b, 'mate.py'), '--home', J(box, 'home')]
    try: return all(subprocess.run(m + w, capture_output=True, timeout=300).returncode == 0 for w in (['init'], [
        'job', 'new', jid] + words)) and any(isinstance(e, dict) and e.get('kind') == 'job.model'
                                             for e in jl(J(box, 'home', 'record.jsonl')))
    finally: shutil.rmtree(box, ignore_errors=True)
def tasks_of(c, d):  # the tasks of a cell, from its set's latest declare row's data
    sp = loadj(J(d['path'], 'set.json'), 'set.json')['splits']
    return [t for t in sorted(sp, key=str.encode) if t not in d['quarantine'] and (
        c['split'] == sp[t] if isinstance(c['split'], str) else t in c['split'])]
def host_of(url):
    m = re.match(r'[a-z]+://(\[[^]]+\]|[^/:]+)(?::(\d+))?', url or '')
    return (m.group(1), m.group(2) or ('443' if url.startswith('https') else '80')) if m else (url, '')
def cmd_plan(home, args):  # 7.3 to 7.5
    pos, o = opts(args, {'--expect': 1})
    if len(pos) != 1 or not isf(pos[0]): refuse('plan takes one plan FILE', 'yard plan FILE')
    raw, p = rd(pos[0]), loadj(pos[0], 'the plan')
    if not isinstance(p, dict) or sorted(set(p) - {'budget', 'plans', 'marks', 'infra_reruns', 'heat_guard'}) != [
            'baselines', 'build', 'cap_usd', 'cells',
            'compare', 'engine', 'estimate_run_usd', 'image', 'machine', 'phase', 'prices'] or not p.get('cells'):
        refuse('the plan is not of 7.3\'s form', 'see 7.3')
    if not (type(p.get('infra_reruns', 2)) is int and 0 <= p.get('infra_reruns', 2) <= 9) or not isinstance(p.get(
            'marks', {}), dict) or not isinstance(p.get('heat_guard', {}), dict):
        refuse('infra_reruns is no whole number 0 to 9, or marks or heat_guard is no object', 'see P17 D.3, A.21, H.7')
    if bad_budget(p.get('budget')): refuse(
        'budget is not null or an object with exactly seconds and tokens in range (5.1)',
                                           'write budget as 5.1 says')
    L, build, mach, names, sets = Ledger(home, parse_expect(o)), p['build'], p['machine'], {}, {}
    room_sweep(home)
    if mach.get('host') != os.uname().nodename: refuse('machine.host is not %s' % os.uname().nodename, 'plan here')
    sw, prices = loadj(J(build, 'switches.json'), 'switches'), loadj(p['prices'], 'the prices file')
    if p['engine'] and images(p['engine']) != [p['image']]:
        refuse('the engine has no one IMAGE line naming the plan\'s image %s' % p['image'], 'plan the engine\'s image')
    src = ['yard.py', 'jobcheck/__init__.py', 'redact.py', 'switches.json'] + (['steps.json'] if isf(J(build,
        'steps.json')) else [])
    # 7.4
    files, marked = [J(build, x) for x in core(build) + src] + [p['prices']] + [p['engine']] * bool(p['engine']), {}
    for c in p['cells']:
        if isinstance(c, dict) and isinstance(c.get('build'), str) and (f := next((x for x in ('mate.py', 'arm.py',
                'switches.json', 'models/%s.json' % c.get('model')) if not isf(J(c['build'], x))), None)):
            refuse('no build: ' + f, 'give the cell\'s build folder its file')  # 7.5
        if not isinstance(c, dict) or sorted(c) != sorted(CELL + (['settings'] if 'settings' in c else []) + (
                ['build'] if 'build' in c else []) + (['budget'] if 'budget' in c else []) + (['hint'] if 'hint' in c
                else [])) or c.get('hint', 'today') not in HINTS or ('settings' in c) != (
                c.get('side') == 'omp') or c['side'] not in ('core', 'omp') or c['rep'] not in (1, 2) or not (
                type(c['runs']) is int and 1 <= c['runs'] <= 9) or ('build' in c) and not (c['side'] == 'core' and
                os.path.isabs(str(c['build']))) or c['switches'] != ({} if c['side'] == 'omp' else {d['name']: c[
                    'switches'].get(d['name']) for d in sws(c, p) if d['name'] != 'hint' or 'hint' not in c}) or any(
                    v not in (HINTS if k == 'hint' else (
                    'on', 'off')) for k, v in c['switches'].items()):  # A.22: the hint word in switches or on the cell
            refuse('a cell is not of 7.1\'s form: %s' % dump(c)[:200], 'write each cell as 7.1 says')
        if (z := next((d['name'] for d in sws(c, p) if c['switches'].get(d['name']) == 'on' and not d['on'] and d[
                'kind'] != 'yard rule' and d['name'] != 'route'), None)):  # A.35, G.4: on must reach a worker
            refuse('the switch %s has no on words, so on reaches no worker (A.35, G.4)' % z, 'leave %s off' % z)
        if bad_budget(c.get('budget')): refuse(
            'budget is not null or an object with exactly seconds and tokens in range (5.1)',
                                               'write budget as 5.1 says')
        b, decl = base_name(c, sws(c, p)), latest_decl(L.rows, c['set'])
        if c['rep'] in names.setdefault(b, {}): refuse('the cell %s#%d is given twice' % (b, c['rep']), 'give it once')
        names[b][c['rep']] = c
        if not decl or drifted(L.rows, c['set']) or drift(home, decl):
            refuse('the set %s is not declared, or has drift' % c['set'],
                'declare it, with --supersedes after a drift')
        sets[c['set']], d = decl['data']['case_set_sha'], decl['data']
        if not tasks_of(c, d): refuse('the cell %s names no task of its set' % b, 'name a split or tasks of the set')
        if c['switches'].get('route') == 'on':  # A.21: one --ask word per job, from the sealed marks file of its set
            mk = p.get('marks', {}).get(c['set'])
            got = loadj(mk, 'the marks file') if isinstance(mk, str) and isf(mk) else None
            if not isinstance(got, dict) or any(got.get(t) not in ('specified', 'open') for t in tasks_of(c, d)):
                refuse('route is on but marks names no marks file of %s marking each task' % c['set'],
                       'give plan marks {"%s": FILE} with specified or open for each task' % c['set'])
            files.append(mk)
        if d['cloud'] == 'local only' and host_of(c['endpoint'])[0] not in mach.get('local_hosts', []):
            refuse('the set %s is local only and %s is no local host' % (c['set'], c['endpoint']), 'use a local model')
        if c['side'] == 'omp':
            kit = mach.get('kit', '')
            files += [os.environ.get('YARD_OMP') or shutil.which('omp') or 'omp'] + [
                J(kit, x) for x in ('runs.py', 'go.py')] + [y for y in [room_yml(kit)] if y]  # 8.13
            continue
        if c.get('build'): marked.update({mark(c['build']) + '/' + x: J(c['build'], x) for x in core(c['build']) + [
            'switches.json', 'models/%s.json' % c['model']] + (['steps.json'] if isf(J(c['build'],
            'steps.json')) else [])})
        else: files.append(model_file(build, c['model']))  # 7.4: the cell's own build, under its mark
        stc = settings(c, build); esc = stc.get('escalate')
        if c['switches'].get('escalate') == 'on' and (not isinstance(esc, dict) or sorted(set(esc) - {
                'think_tokens'}) != ['extra'] or  # F.32: think_tokens beside extra is the thinking lane 0's
            not isinstance(
                esc.get('extra'), dict) or stc.get('tries') == 1):
            refuse('escalate is on but the model file\'s escalate is null or the cell\'s tries is 1',
                   'give escalate.extra and tries 2 or more')
        thinks = [s for s in THINKS if c['switches'].get(s) == 'on']
        if thinks and not (isinstance((esc or {}).get('extra'), dict) and type(
                esc.get('think_tokens')) is int and esc['think_tokens'] > 0):  # F.26, F.32, P18 A.8
            refuse('%s is on but the model file holds no escalate.extra or escalate.think_tokens' % thinks[0],
                   'give escalate.extra and escalate.think_tokens')
        if c['switches'].get('compact') == 'on' and c['switches'].get('hard_tokens') == 'on':  # P18 B.7
            refuse('compact and hard_tokens are both on: a shrunk talk is counted at its old size', 'turn one off')
        for path in stc.get('room_read') or []:
            for bad in (d['path'], J(home, 'ledger.jsonl'), J(home, 'manifests')):
                if inside(rp(path), bad) or inside(bad, rp(path)):
                    refuse('room_read %s is, holds or lies inside %s' % (path, bad), 'name the files one by one')
    for b in p['baselines']:
        if sorted(names.get(b, {})) != [1, 2]: refuse('the baseline %s has not both reps' % b, 'plan rep 1 and rep 2')
    for pair in p['compare']:
        a, z = (names.get(x, {}).get(1) for x in pair) if len(pair) == 2 else (None, None)
        if not a or not z: refuse('a pair names a cell that is not in cells: %s' % dump(pair), 'name planned cells')
        if ebudget(a, p) != ebudget(z, p):
            refuse('not a pair: %s with %s, budget differs' % tuple(pair), 'give the two cells one budget')
        eq, two = lambda *ks: all(a.get(k) == z.get(k) for k in ks), a['side'] == z['side'] == 'core'
        ths = [settings(x, build).get('thinking') for x in (a, z)]
        kind = [k for k, ok in (  # 7.5's four pairs; a build pair's B is the cell with build, and a baseline
            ('side', {a['side'], z['side']} == {'core', 'omp'} and eq('machine', 'set', 'split',
            'runs') and ths[0] == ths[1]
             and a['model'].split('/')[-1] == z['model'].split('/')[-1]),
            ('switch', two and eq(*CELL[2:8], 'build') and sum(a['switches'][s] != z['switches'][s]
            for s in a['switches'])
             == 1),
            ('thinking', two and eq('machine', 'endpoint', 'set', 'split', 'runs', 'switches') and not a.get('build')
             and not z.get('build') and a['model'] != z['model']),
            ('build', two and eq('machine', 'endpoint', 'set', 'split', 'runs',
            'model') and not a.get('build') and bool(
                z.get('build')) and pair[1] in p['baselines'])) if ok] or refuse('not a pair: %s with %s'
                % tuple(pair),
                                                                                 'see 7.5')
        if kind[0] in ('thinking', 'build') and (dk := differ(a, z, build, kind[0] == 'thinking')):
            refuse('not a pair: %s with %s, settings differ: %s' % (*pair, dk[0]),
                'make the two model files equal in it')
    for c in p['cells']:  # 7.5 judges a pair before its price; 13.1 prices a core cell by its `served`
        if not isinstance(prices.get(pkey(c, build)), dict):
            refuse('the model %s has no price' % c['model'], 'add it to the prices file, zero for a local model')
    if (f := next((f for f in files if not isf(f)), None)): refuse('%s is not there to hash' % f,
        'put the build together')
    hs = dict({f: fsha(f) for f in files}, **{k: fsha(v) for k, v in marked.items()})
    L.append('plan', {'file': p, 'sha': sha(raw), 'hashes': hs, 'sets': sets})
    say('planned row %d: %d cells' % (L.rows[-1]['n'], len(p['cells']))); return 0
def price(prices, model, start, sent, cached, back):  # 13.1
    if not isinstance(pr := prices.get(model), dict): return None  # model: the price entry's name, pkey's
    usd = (cached * pr['cache_hit'] + (sent - cached) * pr['cache_miss'] + back * pr['output']) / 1e6
    if not pr.get('off_peak_factor') or not start: return usd
    t = datetime.datetime.strptime(start, '%Y-%m-%dT%H:%M:%SZ'); m = t.hour * 60 + t.minute
    peak = t.weekday() in pr.get('peak_weekdays', []) and any(a <= m < b for a, b in pr['peak_minutes_utc'])
    return usd if peak else usd * pr['off_peak_factor']
def lstart(pid): s = run_out([tool('ps'), '-o', 'stat=,lstart=', '-p', str(pid)]).split(None,
    1); return s[1].strip() if len(s) == 2 and s[0][:1] != 'Z' else ''  # 8.4: state Z is not living
def sweep(folder):  # 8.9: kill every process of this user whose current folder lies inside folder; how many
    found, folder, pid, lin = [], rp(folder), None, sys.platform.startswith('linux')
    for x in filter(str.isdigit, os.listdir('/proc')) if lin else []:
        with suppress(OSError): found += [int(x)] * inside(os.readlink('/proc/%s/cwd' % x), folder)
    for ln in [] if lin else run_out([tool('lsof'), '-a', '-u', str(os.getuid()), '-d', 'cwd', '-Fpn']).split('\n'):
        pid = int(ln[1:]) if ln[:1] == 'p' else pid; found += [pid] * (ln[:1] == 'n' and inside(ln[1:], folder))
    found = [p for p in found if p != os.getpid()]; [killpg(p, os.kill) for p in found]; return len(found)
def group_count(pg): return sum(1 for r in map(str.split, run_out([tool('ps'), '-A', '-o',
    'pid=,pgid=,stat=']).split('\n'))
                                if len(r) == 3 and r[1] == str(pg) and 'Z' not in r[2])  # the group's live processes
def engine_word(engine, log, *words):  # P11's words; the engine logs to ROOM_LOG
    p = subprocess.Popen([engine] + list(words), env=dict(CHECK_ENV, HOME=os.path.dirname(log), ROOM_LOG=log),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    try: out, err = p.communicate(timeout=300)
    except subprocess.TimeoutExpired:
        killpg(p.pid); p.communicate(); return subprocess.CompletedProcess(words, 124, b'', b'')
    return subprocess.CompletedProcess(words, p.returncode, out, err)
def end_lost(folder, jid, engine, mate):  # 8.4: end what a lost run left, then remove its folder
    log = J(folder, 'room.log')
    pid, pg, ls = (rd(J(folder, 'yard.pid'), b'').decode().strip().split(' ', 2) + ['', '', ''])[:3]
    if pid.isdigit() and pg.isdigit() and ls and lstart(int(pid)) == ls:
        killpg(int(pg)); t = time.time()
        while group_count(int(pg)) and time.time() - t < 30: time.sleep(0.2)
        if group_count(int(pg)): refuse('a run of a lost reservation is still alive', 'look by hand')
    if engine and isd(J(folder, 'home')):
        subprocess.run(mate(J(folder, 'home')) + ['sweep'], capture_output=True, timeout=300)  # A.29: rooms, doors
        subprocess.run(mate(J(folder, 'home')) + ['job', 'stop', jid], capture_output=True, timeout=120)
        for name in sorted({e['words'][1] for e in jl(log) if isinstance(e,
            dict) and (e.get('words') or [''])[0] == 'start'
                            and e.get('exit') == 0}):  # every room it made is ended again, ended before or not
            engine_word(engine, log, 'end', name)
            if engine_word(engine, log, 'alive', name).returncode != 1:
                refuse('a run of a lost reservation is still alive', 'look by hand')
    sweep(folder); shutil.rmtree(folder, ignore_errors=True)
def tampered(jdir, new):  # 18.2(d): P2's seal of check/, and task.md
    try:
        ck = J(jdir, 'check')
        seal = sha(b''.join(sorted(b'%s\0%s\0%s\n' % (p.encode(), b'-x'[bool(os.stat(J(ck, p)).st_mode &
                   stat.S_IXUSR):][:1], fsha(J(ck, p)).encode()) for p in walk(ck))))
        return seal != new['seal'] or fsha(J(jdir, 'task.md')) != new['task_sha']
    except (OSError, Stop): return True
def tapes(jdir): return [J(jdir, 'arm', t) for t in sorted((t for t in os.listdir(J(jdir, 'arm')) if re.fullmatch(
    r'tape-\d+\.jsonl', t)) if isd(J(jdir, 'arm')) else [], key=lambda t: int(t[5:-6]))]
def relays(jdir): return [J(jdir, 'relay', t) for t in sorted((t for t in os.listdir(J(jdir, 'relay')) if re.fullmatch(
    r'try-\d+\.jsonl', t)) if isd(J(jdir, 'relay')) else [], key=lambda t: int(t[4:-6]))]  # C.1: the runner's record
def relayed(jdir):  # C.1: the runner's record of one job, each event a dict
    return [x for f in relays(jdir) for x in jl(f) if isinstance(x, dict)] if jdir else []
def outage(evs):  # A.15: the runner's last call ended with no 200 answer (refused, 503, down); one still in flight at
    # the cut is a slow model's (A.9)
    calls = [e for e in evs if e.get('event') in ('sent', 'answer', 'end', 'refused')]
    return bool(calls) and calls[-1].get('event') != 'sent' and not (calls[-1].get('event') == 'answer' and calls[
        -1].get('status') == 200)
def call_spans(evs):  # D.4: (start, end) in unix seconds of each relayed call, an unanswered one to now
    at = {}
    for e in evs:
        if e.get('event') == 'sent': at[(e.get('k'), e.get('n'))] = [e.get('at'), None]
        elif (e.get('k'), e.get('n')) in at: at[(e.get('k'), e.get('n'))][1] = e.get('at')
    return [(a, b or time.time()) for a, b in at.values() if isinstance(a, (int, float))]
def freezes(log):  # D.4: the heat guard's PAUSE to RESUME spans, an open one to now
    spans, t0 = [], None
    for ln in rd(log, b'').decode('utf-8', 'replace').splitlines():
        m = re.match(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) (PAUSE|RESUME)\b', ln)
        if not m: continue
        t = datetime.datetime.strptime(m.group(1), '%Y-%m-%dT%H:%M:%SZ').replace(
            tzinfo=datetime.timezone.utc).timestamp()
        if m.group(2) == 'PAUSE': t0 = t if t0 is None else t0
        elif t0 is not None: spans.append((t0, t)); t0 = None
    return spans + [(t0, time.time())] * (t0 is not None)
ASK, GONE = 10, 1800  # P18 C.4: seconds between two asks of a silent server, and until the run gives it up
def served(c, p):  # P18 C.4: wait until the cell's server answers /v1/models with 200; False when it is given up
    key, left = os.environ.get('YARD_KEY_FILE'), GONE
    q = urllib.request.Request(re.match(r'[a-z]+://[^/?#]+', c['endpoint']).group() + '/v1/models', headers={
        'Authorization': 'Bearer ' + rd(key).split(b'\n')[0].decode('latin-1')} if key else {})
    ask = urllib.request.build_opener(urllib.request.ProxyHandler({})).open  # no proxy, as the arm's own call
    while left > 0:
        t0 = time.monotonic()
        with suppress(OSError, http.client.HTTPException), ask(q, timeout=ASK) as a:
            if a.status == 200 and not isf(hold(p)): return True
        time.sleep(max(0, ASK - (time.monotonic() - t0)))
        paused = re.findall(rb'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ (PAUSE|RESUME)\b', rd(guard_log(p), b''), re.M)[-1:]
        if not isf(hold(p)) and paused != [b'PAUSE']: left -= time.monotonic() - t0  # heat's time does not count
    say('the model server at %s gave no answer for %d minutes; the units left stay planned' % (
        c['endpoint'], GONE // 60))
    return False
def opened(work):  # P18 C.5: the owner's read and enter rights over work/'s plain files and folders, never a link's
    inner = () if os.path.islink(work) else os.walk(work)
    for p in itertools.chain([work], (J(d, x) for d, ds, fs in inner for x in ds + fs)):
        with suppress(OSError):
            m = os.lstat(p).st_mode; want = 0o500 if stat.S_ISDIR(m) else 0o400 if stat.S_ISREG(m) else 0
            if want & ~m: os.chmod(p, stat.S_IMODE(m) | want)
def answer_counts(n, a):  # 9.1: the counts of one answer's own body, whatever the arm made of them; its message
    try:
        body = json.loads(a.get('body') or 'null') or {}
        u, m = body.get('usage') or {}, (body.get('choices') or [{}])[0].get('message') or {}
        ti, to, hit, rt = (v if type(v) is int else None for v in (u.get('prompt_tokens'), u.get(
            'completion_tokens'), u.get('prompt_cache_hit_tokens', (u.get('prompt_tokens_details') or {}).get(
            'cached_tokens')), (u.get('completion_tokens_details') or {}).get('reasoning_tokens')))
    except (ValueError, AttributeError, IndexError, TypeError, KeyError): m, ti, to, hit, rt = {}, None, None, 0, 0
    miss = ti is None or to is None
    n.update(calls=n['calls'] + 1, calls_ok=n['calls_ok'] + (a.get('status') == 200), model_seconds=n[
        'model_seconds'] + (a.get('seconds') or 0), tokens_missing=n['tokens_missing'] + miss, tokens_sent=n[
        'tokens_sent'] + (ti or 0),
        tokens_back=n['tokens_back'] + (to or 0), tokens_cached=n['tokens_cached'] + (hit or 0),
        tokens_uncounted=n['tokens_uncounted'] + (miss and a.get('status') == 200))  # A.11
    n['thinking_seen'] |= bool(m.get('reasoning_content') or m.get('reasoning')) or '<think>' in str(m.get(
        'content') or '') or (rt or 0) > 0
    return m if isinstance(m, dict) else {}
def strs(v): return [v] if isinstance(v, str) else [s for x in (v.values() if isinstance(v, dict) else v if isinstance(
    v, list) else []) for s in strs(x)]
def numbers(jdir, out_jsonl):  # 9.1, 12.1, 12.6: the runner's record (C.1, C.2), else the tapes (unroomed), or omp's
    n = dict(tokens_sent=0, tokens_cached=0, tokens_back=0, tokens_missing=0, calls=0, calls_ok=0, model_seconds=0.0,
             thinking_seen=False, lines=[], canary_seen=False, prefix=(None, None, None), opened=0,
             thinking_control=None, tokens_uncounted=0)
    add = lambda **kw: n.update({k: n[k] + v for k, v in kw.items()})
    rel = relayed(jdir)
    for e in [x if isinstance(x, dict) else {} for t in tapes(jdir) for x in jl(t)] if jdir else []:
        q, a, ln = e.get('request'), e.get('answer'), e.get('line')
        if isinstance(q, dict):  # the prefix, canary and control only: the record holds no request text
            c = str((q.get('messages') or [{}])[0].get('content') or '')
            n['prefix'] = n['prefix'] if n['prefix'][0] else (sha(c), len(c.encode()),
                len(dump(q.get('tools')).encode()))
            n['canary_seen'] |= bool(CANARY.search(dump(q))); n['opened'] += not rel  # 9.1: a request awaits it answer
            n['thinking_control'] = n['thinking_control'] or next((x for k in TC if k in q and len(x := dump(
                # 9.1: the one entry of the request bodies that carried the thinking control
                {k: q[k]})) <= 200), None)
        elif isinstance(a, dict) and not rel:
            answer_counts(n, a); n['opened'] = max(0, n['opened'] - 1)
        elif isinstance(ln, dict) and not rel: n['lines'].append([str(ln.get('text') or '')])
    for e in rel:  # C.1: calls and tokens; C.2: command text from the tool calls of the answers the runner relayed
        if e.get('event') == 'sent': n['opened'] += 1
        elif e.get('event') == 'end':
            add(calls=1, model_seconds=e.get('seconds') or 0); n['opened'] = max(0, n['opened'] - 1)
        elif e.get('event') == 'answer':
            m = answer_counts(n, e); n['opened'] = max(0, n['opened'] - 1)
            for tc in m.get('tool_calls') or [] if isinstance(m.get('tool_calls'), list) else []:
                fa = str(((tc if isinstance(tc, dict) else {}).get('function') or {}).get('arguments') or '')
                n['lines'].append([fa] + strs(pj(fa.encode('utf-8', 'replace'))))
    for e in [x if isinstance(x, dict) else {} for x in jl(out_jsonl)] if out_jsonl else []:
        m, ty = e.get('message') if isinstance(e.get('message'), dict) else {}, e.get('type')
        n['opened'] += ty == 'message_start' and m.get('role') == 'assistant'
        if ty == 'message_end' and m.get('role') == 'assistant':
            u, n['opened'] = m.get('usage'), max(0, n['opened'] - 1); u, miss = (u, 0) if isinstance(u,
                dict) else ({}, 1)
            add(calls=1, calls_ok=m.get('stopReason') in ('toolUse', 'stop'), tokens_back=u.get('output') or 0,
                tokens_sent=sum(u.get(x) or 0 for x in ('input', 'cacheRead', 'cacheWrite')), tokens_missing=miss,
                tokens_cached=u.get('cacheRead') or 0)
            n['thinking_seen'] |= any(isinstance(c, dict) and c.get('type') == 'thinking'
                and (c.get('thinking') or c.get(
                'text')) for c in m.get('content') or []) or type(r := u.get('reasoningTokens')) is int and r > 0
        elif ty == 'tool_execution_start': n['lines'].append([dump(e.get('args'))] + strs(e.get('args')))
        elif ty == 'tool_execution_end': n['canary_seen'] |= bool(CANARY.search(dump(e.get('result'))))
    n['tokens_missing'] += n.pop('opened'); n['model_seconds'] = round(n['model_seconds'],
        3) if jdir else None; return n
def heat_guard(p):  # H.7: why the heat guard does not stand as the owner's rule asks, or None
    g = dict({'script': '~/guard/tempguard.sh', 'pid': '~/guard/tempguard.pid', 'log': '~/guard/out/tempguard.log'},
             **(p.get('heat_guard') or {}))
    s, pf = (os.path.expanduser(g[k]) for k in ('script', 'pid'))
    pid = rd(pf, b'').decode('ascii', 'replace').strip()
    cmd = rd('/proc/%s/cmdline' % pid, b'') if pid.isdigit() else b''
    if not pid.isdigit() or not yard_live(int(pid)) or (cmd and os.path.basename(s).encode() not in cmd):
        return 'the heat guard %s is not running (pid file %s)' % (s, pf)
    t = rd(s, b'').decode('utf-8', 'replace')
    for g_, b_, what in (('71', '77', 'hold'), ('74', '79', 'freeze')):
        if not re.search(r'\[ "\$g" -ge %s \] \|\| \[ "\$b" -ge %s \]' % (g_, b_), t):
            return 'the heat guard %s does not %s at GPU %s C or board %s C' % (s, what, g_, b_)
    return None
def build_sha(build):  # H.5, as preflight names its setup file: every regular file but *.orig, *.pyc, __pycache__/
    fs = sorted(os.path.relpath(J(r, f), build) for r, ds, xs in os.walk(build) for f in xs if '__pycache__' not in
                os.path.relpath(r, build).split(os.sep) and not f.endswith(('.orig', '.pyc')) and isf(J(r, f)) and
                not os.path.islink(J(r, f)))
    return sha(''.join('%s  %s\n' % (fsha(J(build, f)), f) for f in fs))
def setup_fault(build):  # H.5: why proof/setup-<build sha>.txt does not let a run start, or None
    f = J(os.environ.get('PREFLIGHT_PROOF') or J(os.path.dirname(os.path.dirname(rp(build))), 'proof'),
          'setup-%s.txt' % build_sha(build))  # preflight's folder: <build>/../../proof, or PREFLIGHT_PROOF
    ls = rd(f, b'').decode('utf-8', 'replace').splitlines() if isf(f) else None
    if ls is None: return 'no setup check for this build: %s' % f
    at = next((i for i, x in enumerate(ls) if x == 'PREFLIGHT PASS'), None)
    if at is None or 'PREFLIGHT FAIL' in ls: return 'the setup check %s did not end PREFLIGHT PASS' % f
    if not any(re.fullmatch(r'read: \S+ \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ', x) for x in ls[at + 1:]):
        return 'the setup check %s holds no `read: <name> <UTC time>` line by the first mate' % f
    return None
def peeks_of(texts, setp, mans):  # 12.1, 12.2: one list of texts per line run
    return [g[0] for g in texts if any(PEEK.search(x) or setp in x or mans in x for x in g)], any(
        SEALED.search(x) or setp in x for g in texts for x in g)
KEYED = shlex.quote('K="$1"; P="$2"; E="$3"; shift 3; export "$E=$(head -n 1 "$K")"; exec "$P" "$@"')
def mounts_bad(srcs, forbid, own, runs_root):
    return next((s for s in map(rp, srcs) if any(inside(s, f) or inside(f, s) for f in forbid) or (
        inside(s, runs_root) and not inside(s, own)) or inside(runs_root, s)), None)
def reach_of(engine, rdir, events, forbid, hashes, runs_root, cmdline):  # 10.1: (reach, why)
    if not engine: return 'open', 'no room on this machine'
    if cmdline is not None and 'docker run' not in cmdline: return 'open', 'omp ran in no room'
    bad = cmdline is not None and mounts_bad(re.findall(r'-v (\S+?):', cmdline), forbid, rdir, runs_root)
    if bad: return 'open', 'a room was given %s' % bad
    new, room, checks, pending = next((e['data'] for e in events if e['kind'] == 'job.new'), {}), False, 0, None
    jd = J(rdir, 'home', 'jobs', next((e.get('job') for e in events), '-'))  # (b): what a check's room may be given
    py = J(os.path.dirname(engine), 'room-python')  # P17 B.7: work read-only too; A.36: the staged python link
    ok = {(rp(J(jd, x)), False) for x in ('work', 'check', 'task.md', 'words.txt')} | ({(J(
        '/tmp/room-python-%d' % os.getuid(), hashlib.sha256(rd(py)).hexdigest()), False)} if isf(py) else set())
    keys16 = ("title", "seal", "task_sha", "words_sha", "timeout", "path", "unchecked", "workers", "tries",
              "try_seconds", "deadline_seconds", "wait_seconds", "room", "room_sha", "room_read", "room_door")
    keys = tuple(new)[:-1] if tuple(new)[-1:] == ("probed",) else tuple(new)  # P18 C.8
    good_new = keys == keys16 or (keys == keys16 + ("ask",) and new.get("ask") in (None, "specified", "open"))
    if cmdline is None and (not good_new or new.get('room_sha') != hashes.get(engine)):
        return 'open', 'no room of the plan\'s engine'
    for i, e in enumerate(events):
        d, k = e.get('data') or {}, e['kind']
        checks += (k == 'room.start' and d.get('for') == 'check') - (k == 'job.verdict')
        if k == 'job.try' and not room: return 'open', 'try %s ran in no room' % d.get('k')
        room = (room or k == 'room.start' and d.get('for') == 'try') and k != 'job.try'
        if k == 'job.exit' and not any(x['kind'] == 'room.end' and (x.get('data') or {}).get('gone') is True for x in
                                       events[i:]):
            return 'open', 'the room of try %s did not end' % d.get('k')
    if checks < 0: return 'open', 'a check ran in no room'
    for e in (jl(J(rdir, 'room.log')) + [None]) if cmdline is None else []:
        if pending and not (e and e.get('inspect') == pending): return 'open', 'no inspect for %s' % pending
        pending = e['words'][1] if e and (e.get('words') or [''])[0] == 'start' and e.get('exit') == 0 else None
        bad = e and 'inspect' in e and (next((m[0] for m in e.get('mounts') or [] if (rp(m[0]), m[2]) not in ok),
            None) or (
            e.get('network') != 'none' and 'a network') if re.search(r'-c\d+$', str(e['inspect'])) else mounts_bad([
                m[0] for m in e.get('mounts') or []], forbid, rdir, runs_root))
        if bad: return 'open', 'a room was given %s' % bad
    if unsealed(J(rdir, 'outer-room.log'), 'yard-%s-%s-%s-o' % (os.path.basename(os.path.dirname(rdir))[:8],
                                                                 os.path.basename(rdir), sha(rdir)[:6])):
        return 'open', 'the outer check ran in no room without network'
    return 'sealed', None
def launch(cmd, rdir, env, limit, watch=None):  # 8.4, 8.8, P14 5.2: (exit, limit kill, seconds, group, budget cut)
    t0 = time.time()
    with open(J(rdir, 'run.log'), 'ab') as log:  # the shell waits for yard.pid, then becomes cmd
        p = subprocess.Popen(['/bin/sh', '-c', 'read _; exec "$@"', 'sh'] + cmd, cwd=rdir, env=env,
            stdin=subprocess.PIPE,
                             stdout=log, stderr=subprocess.STDOUT, preexec_fn=cap_fn())
    with open(J(rdir, 'yard.pid'), 'w') as f: f.write('%d %d %s\n' % (p.pid, p.pid, lstart(p.pid)))
    p.stdin.write(b'\n'); p.stdin.close()
    while True:
        try: return p.wait(timeout=0.05), False, round(time.time() - t0, 1), p.pid, None
        except subprocess.TimeoutExpired:
            hit = watch(t0) if watch else None
            if hit:
                cut, groups, cont = hit
                [killpg(g) for g in groups]; killpg(p.pid)
                if cont:
                    with suppress(OSError): subprocess.run([tool('docker'), 'rm', '-f', cont], capture_output=True)
                return p.wait(), False, round(time.time() - t0, 1), p.pid, cut
            if time.time() - t0 >= limit:
                killpg(p.pid); return p.wait(), True, round(time.time() - t0, 1), p.pid, None
def unit_dir(home, N, c, task, n, a=0):  # D.3: a rerun of an infra unit starts clean, in a folder of its own
    return J(home, 'runs', str(N), cell_id(c), '%s-%d' % (task, n) + ('.r%d' % a if a else ''))
def one_run(L, prow, c, name, task, n, decl, res, sw, prices, a=0):  # 8.4 to 8.12 after the reservation: the row
    pd, p, home = prow['data'], prow['data']['file'], L.home
    build, engine, S, cid, hs = c.get('build') or p['build'], p['engine'], decl['data']['path'], cell_id(
        c), pd['hashes']
    td, rdir = J(S, 'tasks', task), unit_dir(home, prow['n'], c, task, n, a)
    os.makedirs(J(rdir, 'env-home'))
    (R, lits, red), setj, st = redactor(td), loadj(J(S, 'set.json'), 'set.json'), settings(c,
        build); bud = ebudget(c, p)
    pk = pkey(c, build)  # 7.2, 13.1: the name the arm sends, and the price entry's
    hp, hb = host_of(c['endpoint']), lambda f: hs.get(mark(build) + '/' + f if c.get('build') else J(build, f))  # 7.4
    r = row0(prow['n'], name, c, decl, task, n, attempt=a, reserve=res['n'], split=setj['splits'][task],
        family=setj['families'][
        task], model=c['model'], endpoint='%s:%s' % hp, settings=st, switches=c['switches'], reserved_usd=res['data'][
        'amount_usd'], build=dict(mate_sha=hb('mate.py'), arm_sha=hb('arm.py'),
        **{k + '_sha': hs.get(J(p['build'], f)) for
        k, f in (('yard', 'yard.py'), ('jobcheck', 'jobcheck/__init__.py'), ('redact', 'redact.py'))},
        engine_sha=hs.get(
        engine), prices_sha=hs.get(p['prices']), switches_sha=hb('switches.json'),
        model_file_sha=hb('models/%s.json' % c[
            'model']), harness=None))
    loads, env = [os.getloadavg()[0]], dict(CHECK_ENV, HOME=J(rdir, 'env-home'))
    env.update({'ROOM_LOG': J(rdir, 'room.log')} if engine else {})
    if c['switches'].get('stuck_stop') == 'on': env['MATE_STUCK_STOP'] = '1'  # P14 10.6
    hl = guard_log(p)
    net = c['switches'].get('net_clock') == 'on'  # D.13: the try's clocks count unfrozen seconds, by the guard log
    if net: env['MATE_GUARD_LOG'] = hl
    if (p.get('heat_guard') or {}).get('hold'): env['MATE_HOT'] = hold(p)  # D.13 (f): the relay's wait reads it
    key, jid, hm, cmdline, jdir = os.environ.get('YARD_KEY_FILE'), '%s-r%d' % (task, n), J(rdir, 'home'), None, None
    oj = outdir = None
    mate, ev = (lambda h: [sys.executable, J(build, 'mate.py'), '--home',
        h]), ['yard.pid'] + ['room.log'] * bool(engine)
    if c['side'] == 'core':  # 8.4 to 8.6
        r['build']['harness'], r['canary'] = 'core %s/%s' % (hb('mate.py')[:12],
            hb('arm.py')[:12]), secrets.token_hex(16)
        subprocess.run(mate(hm) + ['init'], capture_output=True, check=True, timeout=120)
        jobcheck(td, J(rdir, 'jobcheck'), r['canary'], c['switches'].get('redact', 'on') == 'on')
        words = lambda kind: [w for d in sw if d['kind'] == kind and d['name'] != 'hint' for w in (
            lambda x: shlex.split(x) if isinstance(x, str) else x or [])(d[c['switches'][d['name']]])]
        # P14 4.2
        basex, esc_on, esc = st.get('extra'), c['switches'].get('escalate') == 'on', st.get('escalate') or {}
        extra_at = lambda i: basex if i == 0 or not esc_on else rung(basex, esc['extra'])
        hw = c.get('hint') or c['switches'].get('hint', 'today')  # A.22
        mopts = lambda h: ['--model', pk, '--hint', h, '--answer-tokens', str(st['answer_tokens'])] + (
            ['--extra', dump(basex)] if basex is not None else [])  # 8.6, P13 7.3
        worker = lambda k, e: [sys.executable, J(build, 'arm.py'), '--url', c['endpoint'], '--model', pk, '--calls',
            str(st['calls']), '--seconds', str(st['seconds']), '--answer-tokens',
            str(st['answer_tokens'])] + ['--key-file',
            key] * bool(k and key) + (['--extra', dump(e)] if e is not None else []) + words('arm option')  # 7.2, 4.2
        limit = st['tries'] * (st['seconds'] * (1 + 4 * net) + 60 + st['check_seconds'])  # D.13 (c): up to 4 x frozen
        wlist = lambda k: [worker(k, extra_at(i)) for i in range(st['tries'] if esc_on else 1)]
        wargs = lambda k: [a for w in wlist(k) for a in ('--worker', ' '.join(map(shlex.quote, w)))]
        new = lambda k: ['--title', 'yard %s %s run %d' % (name, task, n), '--task', J(td, 'task.md'), '--check', J(
            rdir, 'jobcheck'), '--timeout', str(st['check_seconds']), '--path', CHECK_ENV['PATH']] + wargs(k) + [
            '--tries', str(1 if esc_on else st['tries']), '--try-seconds', str(st['seconds'] + 60),
            '--deadline-seconds', str(limit + 300), '--wait-seconds', '5'] + ['--measured'] * (b'"--measured"' in rd(J(
                build, 'mate.py'))) + (  # A.18: cells measure, on a build whose mate has it (an earlier build: 7.3)
            ['--ask', loadj(p['marks'][c['set']], 'the marks file')[task]] if c['switches'].get('route') == 'on'
            else []) + (
            ['--ladder-tokens', str(st['ladder_agent_tokens'])] if c['switches'].get('ladder') == 'on' and type(st.get(
                'ladder_agent_tokens')) is int else []) + (['--think-extra', dump(st['escalate']['extra']),
                '--think-tokens', str(st['escalate']['think_tokens'])] if any(c['switches'].get(
                s) == 'on' for s in THINKS) else [])  # A.21 one mark per job; F.8; F.26, F.32, P18 A.8
        # 8.6, before its first job
        if build not in FORM: FORM[build] = model_form(build, jid, new(True) + mopts('today'))
        form = bool(engine) and FORM[build]  # the door carries the call: no key file in the room, no door to the model
        door = ['--model-url', c['endpoint']] + ['--key-file', key] * bool(key) if form else ['--room-door',
            '%s:%s' % hp]  # P13 7.3
        room = ['--room', engine] + door + [x for f in [key] * bool(key and not form) + (st.get(
            'room_read') or []) for x in ('--room-read', f)] if engine else []
        run_out(mate(hm) + ['job', 'new', jid] + new(not form) + (mopts(hw) if FORM[build] else [])
            + words('job option') + room, check=True, timeout=300)
        jdir, work = J(hm, 'jobs', jid), J(hm, 'jobs', jid, 'work')
        cmd, limit = mate(hm) + ['run', jid], limit + 600; shutil.copytree(J(td, 'start'), work, dirs_exist_ok=True)
    else:  # 8.13
        omp, kit, mk, th = os.environ.get('YARD_OMP') or shutil.which('omp') or 'omp', p['machine'].get('kit', ''), \
            J(rdir, 'kit'), st.get('thinking')
        y = room_yml(kit)
        r['build']['harness'] = 'omp %s %s' % (run_out([omp, '--version']).split('\n')[0].strip(), fsha(omp)[:12])
        shutil.copytree(J(td, 'start'), J(mk, 'tasks', task, 'start'))
        shutil.copy(J(kit, 'runs.py'), mk), shutil.copy(J(td, 'task.md'), J(mk, 'tasks', task))
        outdir = J(rdir, 'root', 's0', '%s-%d' % (task, n), 'out'); oj = 'root/s0/%s-%d/out/out.jsonl' % (task, n)
        mt = bud['seconds'] if bud else st['max_time']  # P14 5.2: under a budget omp's max_time is the same ceiling
        flags = \
            ' -p --mode json --no-session --no-title --model %s --max-time %d%s "$(cat {task})" > {out}/out.jsonl ' \
                '2> {out}/err.txt' % (shlex.quote(c['model']), mt, '' if th in (None, 'as it ships') else
                                      ' --thinking ' + shlex.quote(th))
        kq, kenv, dk = shlex.quote(key or ''), os.environ.get('YARD_KEY_ENV', 'DEEPSEEK_API_KEY'), tool('docker')
        pre = 'mkdir -p {out}/home/.omp/agent && ' + (y and 'cp %s {out}/home/.omp/agent/models.yml && ' % shlex.quote(
            # 8.13: no key file, the kit's models-room.yml as go.py's S0 copies it; the cell's settings stand
            y) or '')
        w = lambda k, o: ('%s sh %s %s %s' % (KEYED, k, o, kenv) if key else shlex.quote('exec "$@"') + ' sh '
            + o) + flags
        cmdline = pre + (
            'N=fmx-$(echo {out} | md5sum | cut -c1-12); %s run --rm --pids-limit 512 --memory 4096m --name $N '
                         '--user %d:%d -e HOME=/home/w -v {out}/home:/home/w -v {work}:/work -w /work -v '
                         '%s:/usr/local/'
                         'bin/omp:ro%s --entrypoint /bin/sh %s -c %s; %s rm -f $N >/dev/null 2>&1' % (dk, os.getuid(),
                         os.getgid(), shlex.quote(omp), ' -v %s:/keys/model.key:ro' % kq * bool(key), p['image'], w(
                         '/keys/model.key', '/usr/local/bin/omp'),
                         dk) if engine else 'cd {work} && env HOME={out}/home '
                         'sh -c ' + w(kq, shlex.quote(omp)))
        if engine: pathlib.Path(J(rdir, 'docker-run.txt')).write_text(cmdline + '\n')
        env['PATH'] = os.path.dirname(os.path.abspath(omp)) + ':' + env['PATH']
        limit, work = mt + 480, J(rdir, 'root', 's0', '%s-%d' % (task, n), 'work')
        cmd = [sys.executable, J(mk, 'runs.py'), '--arm', 's0', '--tasks', task, '--runs', str(n),
            '--only-run', str(n),
               '--root', J(rdir, 'root'), '--limit-seconds', str(limit - 300), '--cmd', cmdline, '--check-cmd', 'true']
    def watch(t0):  # P14 5.2, 5.3: seconds after first job.try, or live tokens sent from tapes or out.jsonl
        if not bud: return None
        if jdir:
            evs = [e for e in jl(J(hm, 'record.jsonl')) if isinstance(e, dict) and e.get('job') == jid]
            trs = [e for e in evs if e.get('kind') == 'job.try']
            start, cur = utc(trs[0]['t']) if trs else None, None
            for e in evs:
                if e.get('kind') == 'job.try': cur = (e.get('data') or {}).get('group')
                elif e.get('kind') == 'job.exit': cur = None
            groups = [int(cur)] if cur is not None and str(cur).isdigit() else []
        else: start, groups = t0, []
        reason = 'seconds' if bud['seconds'] and start is not None and time.time() - start >= bud['seconds'] else (
            'tokens' if bud['tokens'] and sent_so_far(jdir, J(rdir, oj) if oj else None) >= bud['tokens'] else None)
        if not reason: return None
        return reason, groups, ('fmx-' + hashlib.md5((outdir + '\n').encode()).hexdigest()[:12] if not jdir and engine
            else None)
    rc, killed, r['seconds'], pg, cut = launch(cmd, rdir, env, limit, watch)
    if cut: r['cut_by'] = cut
    r['left'] = group_count(pg)  # 8.9: the group, then the sweep by folder
    killpg(pg); r['left'] += sweep(rdir); loads.append(os.getloadavg()[0])
    r['machine'] = {'name': p['machine']['name'], 'host': p['machine']['host'], 'cores': os.cpu_count(), 'load_start':
                    round(loads[0], 2), 'load_end': round(loads[-1], 2), 'load_max': round(max(loads), 2)}
    events = [e for e in jl(J(hm, 'record.jsonl')) if isinstance(e, dict) and e.get('job') == jid]
    kinds = lambda k: [e.get('data') or {} for e in events if e.get('kind') == k]
    if jdir:
        listed = subprocess.run(mate(hm) + ['job', 'list'], capture_output=True, text=True).stdout.split('\n')
        seq = [(e['kind'], e.get('data') or {}) for e in events if e.get('kind') in ('job.exit', 'job.verdict',
                                                                                       'job.park')] + [('', {})]
        r.update(tries=len(kinds('job.try')), verdicts=[d.get('verdict') for d in kinds('job.verdict')],
            tries_counted=sum(
            1 for (k, d), (k2, x) in zip(seq, seq[1:]) if k == 'job.exit' and d.get('why') not in (
                'not now', 'question', 'infra') and not d.get('infra') and not (k2 == 'job.park' and x.get(
                    'infra') in INFRA)),  # D.1, D.7: a try whose check room is infra before a verdict is no try
            state=next((ln.split('\t')[1] for ln in listed if ln.split('\t')[0] == jid), None))  # 9.1, D.1
        ex = kinds('job.exit')  # A.37, C.3, E.1, F.10: the runner's own words for each try
        af, lf = [d.get('fired') or [] for d in kinds('arm.end')], (kinds('ladder.end') or [{}])[0].get('fired')
        r.update(hint_bytes=[d.get('hint_bytes') for d in ex], record_mismatch=any(d.get('mismatch') for d in ex)
                 or bool(tape_changed(jdir, events)),  # C.3, C.6: a tape changed in a room disagrees with the record
                 try_ends=[d.get('ended') for d in ex],
                 fired=[sorted(lf + (af or [[]])[0])] + af[1:] if lf else af,  # F.23: the ladder's acted in try 1
                 ladder=(kinds('ladder.end') or [None])[0],
                 infra=next((d['infra'] for d in kinds('job.park') + ex if d.get('infra') in INFRA), None))
        rel = relayed(jdir)
        if cut and outage(rel or [{'event': 'sent'} if 'request' in e else dict(e['answer'], event='answer') for e in (
                x for t in tapes(jdir) for x in jl(t) if isinstance(x, dict)) if 'request' in e or isinstance(e.get(
                'answer'), dict)]):  # A.15: the clock ran out with the server down (an unroomed try: its tapes)
            r['infra'] = r['infra'] or 'outage'
        if engine and not net and any(a < z1 and z0 < b for a, b in call_spans(rel) for z0, z1 in freezes(hl)):
            r['infra'] = r['infra'] or 'heat'  # D.4: a call overlapped a freeze of the model server
        if net:  # D.13 (c), (d): no D.4; a guard that does not let go (4 x --seconds frozen) is heat; frozen, fired
            fz = [d.get('frozen') or 0.0 for d in ex]
            lz = [d.get('frozen') or 0.0 for d in kinds('room.end')]  # P18 C.2: the ladder's, in its room's end
            r['frozen'] = {'seconds': round(sum(fz + lz), 1), 'spans': sum(any(a < z1 and z0 < b for a, b in
                call_spans(rel)) for z0, z1 in freezes(hl))}
            r['fired'] = [sorted(f + ['net_clock']) if i < len(fz) and fz[i] > 0 else f for i, f in enumerate(
                r['fired'])]
            r['infra'] = r['infra'] or ('heat' if any(x >= 4 * st['seconds'] for x in fz) else None)
        if (rc < 0 or rc == 6) and not killed and not cut:  # P18 C.6: a signal the yard did not send ended the runner
            r['infra'] = r['infra'] or 'runner'  # 6: mate run's exit when a SIGTERM stopped it
        ev += ['home/record.jsonl'] + [os.path.relpath(t, rdir) for t in tapes(jdir)] + sorted(
            'home/jobs/%s/out/%s' % (jid, f) for f in os.listdir(J(jdir, 'out'))
            if re.fullmatch(r'hint-\d+\.(txt|meta)|check-\d+\.txt', f)) + ['jobcheck/run',
            'home/jobs/%s/check/run' % jid]
        outcome = rc in (0, 1, 3, 5, 6) and not killed and r['state'] in ('pass', 'spent', 'tampered', 'parked',
            'stopped')
        num = numbers(jdir, None)
    else:
        r['tries'], r['tries_counted'], ev = 1, 1, ev + [oj, 'root/ledger.jsonl'] + ['docker-run.txt'] * bool(engine)
        outcome = not killed and rc == 0 and isf(J(rdir, 'root', 'ledger.jsonl')); num = numbers(None, J(rdir, oj))
    outcome = outcome or cut is not None  # P14 5.2: a budget kill is done, unless calls 0 (13.5)
    r['room_seconds'] = round(sum(e['t1'] - e['t0'] for e in jl(J(rdir, 'room.log')) if isinstance(
        e, dict) and (e.get('words') or [''])[0] in ('start', 'end', 'alive')), 3) if engine else None
    r['build']['prefix_sha'], r['build']['prefix_bytes'], r['build']['tool_bytes'] = num['prefix']
    peek, read = peeks_of(num['lines'], S, J(home, 'manifests'))
    r.update({k: num[k] for k in ROW17 if k in num}, peeks=len(peek), peek_lines=[red(x[:200]) for x in peek],
             read_sealed=read or num['canary_seen'])
    r.update(tokens_prompt=r['tokens_sent'], tokens_completion=r['tokens_back'], tokens_total=r['tokens_sent'] + r[
        'tokens_back'])  # A.16
    r['hint_leaks'] = sum(R.leaks(rd(J(rdir, f)).decode('utf-8', 'replace'), lits) for f in ev if re.search(
        r'/out/(hint|check)-\d+\.txt$', f)) if jdir else None
    forbid = [S, J(home, 'ledger.jsonl'), J(home, 'manifests'), J(rdir, 'jobcheck')] + ([J(jdir,
        'check')] if jdir else [])
    why, foreign = forgery(L, decl, pd, jdir, events)  # 18.2
    ev = {f: fsha(J(rdir, f)) for f in ev if isf(J(rdir, f))}
    infra_exit = None
    if not why:  # 8.11, then 18.3
        tar, unread = J(rdir, 'final-work.tar'), []; opened(work)
        def kept(i):  # P18 C.5: None, and its name kept, for what still cannot be read
            if not (i.isreg() or i.islnk() or i.isdir()) or os.access(J(work, i.name), os.R_OK | os.X_OK * i.isdir()):
                return i
            unread.append(red(os.fsencode(i.name).decode('utf-8', 'replace'), path=True))
        with tarfile.open(tar, 'w') as t:
            for f in sorted(os.listdir(work)) if isd(work) else []: t.add(J(work, f), arcname=f, filter=kept)
        if unread: r['unread'] = unread
        ev['final-work.tar'] = fsha(tar); ow, t0 = J(rdir, 'outer-work'), time.time()
        for attempt in range(2):
            shutil.rmtree(ow, ignore_errors=True); os.makedirs(ow)
            with tarfile.open(tar) as t: t.extractall(ow)
            info, oname = [], 'yard-%s-%s-%d-%s-o' % (cid[:8], task, n, sha(rdir)[:6])  # p17-2: one home's own name
            if engine: room_note(home, None, engine, oname, rdir)
            (e, out), r['outer_seconds'] = room_check(engine, J(rdir, 'outer-room.log'), oname, J(td, 'check'), ow,
                                                        info=info), round(time.time() - t0, 3)  # 8.11
            if engine: room_note(home, None, engine, oname, rdir, end=True)
            infra = engine and ((info and info[0] != 0) or (len(info) > 1 and info[1] == 125))  # A.13: not 137
            if not infra: break
            if attempt == 0: continue
            infra_exit = info[0] or e
        if not infra and r['state'] in ('pass', 'spent') and (r['state'] == 'pass') != (e == 0):  # p17-2: two verdicts
            infra_exit = '%s against the job verdict %s' % (e, r['state'])
        text = red(out.decode('utf-8', 'replace'))
        with open(J(rdir, 'outer.txt'), 'w') as f: f.write(text)
        ev.update({f: fsha(J(rdir, f)) for f in ['outer.txt'] + ['outer-room.log'] * bool(engine)})
        r['pass_end'], r['outer_why'] = e == 0 and outcome, next((x for x in text.split('\n')[::-1]
            if x.strip()), '')[:160]
        why, foreign = forgery(L, decl, pd, None, [], True)
        changed = [f for f in sorted(ev) if not isf(J(rdir, f)) or fsha(J(rdir, f)) != ev[f]]
        why = why or (changed and 'evidence changed during the run: ' + changed[0])
    r['reach'], r['reach_why'] = reach_of(engine, rdir, events, forbid, hs, J(home, 'runs'), cmdline)
    r.update(pass_first=bool(r['verdicts']) and r['verdicts'][0] == 'pass' if jdir else bool(r['pass_end']),
        ended='done',
             foreign=foreign or None, evidence=[[os.path.relpath(J(rdir, f), home), ev[f]] for f in sorted(ev)])
    if not why and not (outcome and r['calls']):  # 13.5
        r.update(ended='crashed', why='no model call' if not r['calls'] else 'the run left no outcome (exit %s%s)' % (
            rc, ', killed at its limit' * killed), pass_first=False, pass_end=False)
    elif not why and r['state'] == 'parked':  # 9.1: parked, as for a refused key (P13 9.3), `why` its last park's
        r.update(ended='parked', why=str(([{}] + kinds('job.park'))[-1].get('why') or 'parked'))
    if infra_exit is not None:
        r.update(ended='crashed', pass_first=False, pass_end=False, why='infra: outer check exit %s' % infra_exit,
                 infra=r['infra'] or 'room')
    if r['infra']: r.update(pass_first=False, pass_end=False)  # D.1: an infra unit is never a pass, nor a fail (D.3)
    return finish(r, why, red, prices, pk, res['data']['amount_usd'])
def redactor(td):  # 11.3 for one task: (redact.py, its literals, the redaction of a text)
    R, a = __import__('redact'), J(td, 'answers.txt'); lits = rd(a).decode('utf-8')[:-1].split('\n') if isf(a) else []
    lit = lambda text, pat=R.pattern(lits): pat.sub(R.HELD, text) if pat else text  # P17 A.3 is for check output only
    return R, lits, (lambda text, checks=R.check_lines(J(td, 'check')), path=False: lit(text) if path else R.redact(
        text, lits, checks))  # path: the yard's own why naming a file (18.2, 18.3), as P12 printed it
def finish(r, why, red, prices, model, rate):  # 18.2's forged row, 9.2's redaction, 13.1's price or 13.5's reservation
    if why: r.update(ended='forged', pass_first=False, pass_end=False)
    if why and why.startswith('tape changed'): r.update(dict.fromkeys(ROW9[27:31] + NEW17[:4]))  # every token count
    r['why'] = red(why, path=True) if why else red(r['why']) if r['why'] else None
    u = None if r['tokens_sent'] is None else price(prices, model, r['start'], r['tokens_sent'], r['tokens_cached'],
                                                       r['tokens_back'])
    est = u is None or r['ended'] == 'crashed' and r['tokens_missing']
    return dict(r, end=stamp(), usd=rate if est else round(u, 6), usd_estimated=bool(est))
def crashed(L, prow, c, task, n, decl, base, res, e, prices, a=0):  # 13.5: a step of yard.py raised; 18.2, 9.2 hold
    rdir, jid = unit_dir(L.home, prow['n'], c, task, n, a), '%s-r%d' % (task, n)
    jdir, oj = J(rdir, 'home', 'jobs', jid), J(rdir, 'root', 's0', '%s-%d' % (task, n), 'out', 'out.jsonl')
    events = [x for x in jl(J(rdir, 'home', 'record.jsonl')) if isinstance(x, dict) and x.get('job') == jid]
    why, foreign = forgery(L, decl, prow['data'], jdir if isd(jdir) else None, events)
    read = tapes(jdir) or isf(oj); num = numbers(jdir if tapes(jdir) else None, oj if isf(oj) else None)
    r = dict(base, reserve=res['n'], reserved_usd=res['data']['amount_usd'], ended='crashed', foreign=foreign or None,
             why='a step of yard.py raised: %s' % e, **{k: num[k] if read else None for k in ROW17 if k in num})
    if read: r.update(tokens_prompt=r['tokens_sent'], tokens_completion=r['tokens_back'], tokens_total=r[
        'tokens_sent'] + r['tokens_back'])  # A.16
    return finish(r, why, redactor(J(decl['data']['path'], 'tasks', task))[2], prices, pkey(c, prow['data']['file'][
        'build']), res['data']['amount_usd'])
def row0(plan, name, c, decl, task, run, **kw):  # a run row of 9.1, its case filled in
    return dict(dict.fromkeys(ROW17), plan=plan, cell=name, cell_id=cell_id(c), side=c['side'], rep=c['rep'], set=c[
        'set'],
                case_set_sha=decl['data']['case_set_sha'], task=task, run=run, start=stamp(), **kw)
def forgery(L, decl, pd, jdir, events, second=False):  # 18.2 (a) to (e); second: 18.3 (a), (b). (why, foreign rows)
    how, foreign = L.look()
    if how or foreign: return 'ledger %s during the run' % ('rewritten' if how else 'changed'), foreign
    if (w := drift(L.home, decl)) or second: return w, None
    if (f := build_changed(pd)): return 'build changed: ' + f, None
    new = next((e['data'] for e in events if e['kind'] == 'job.new'), None)
    if jdir and (not new or tampered(jdir, new)): return 'job tampered', None
    if (t := tape_changed(jdir, events)) and not relays(jdir):  # C.1: with the runner's record, a mismatch (C.3)
        return 'tape changed: %s' % t, None
    return None, None
def tape_changed(jdir, events):  # 18.2 (e): the first tape an arm.end names that is not as that arm.end hashed it
    for d in [e.get('data') or {} for e in events if e['kind'] == 'arm.end'] if jdir else []:
        t = J(jdir, str(d.get('tape')))
        if not isf(t) or fsha(t) != d.get('tape_sha'): return d.get('tape')
    return None
def cmd_run(home, args):  # 7.6 to 7.8, 8, 13
    pos, o = opts(args, {'--expect': 1})
    if len(pos) != 1: refuse('run takes the n of a plan row', 'yard run N')
    L, N = Ledger(home, parse_expect(o)), whole(pos[0], 'N', 1)
    prow = next((r for r in L.rows if r['n'] == N and r['kind'] == 'plan'), None) or refuse(
        'row %d is no plan' % N, 'give the n of a plan row')
    p = prow['data']['file']; prices = loadj(p['prices'], 'prices')
    cells = [(base_name(c, sws(c, p)) + '#%d' % c['rep'], c) for c in p['cells']]
    for b in {c.get('build') or p['build'] for _, c in cells}:  # H.5: the setup check of each build, read
        if (w := setup_fault(b)): refuse(w, 'run proof/preflight.sh on this build, read it, then add your read: line')
    if p['engine'] and (w := heat_guard(p)): refuse(w, 'start the heat guard as the owner set it (H.7)')
    mine = lambda kind: [r['data'] for r in L.rows if r['kind'] == kind and r['data'].get('plan') == N]
    for s, css in prow['data']['sets'].items():
        if drifted(L.rows, s) or latest_decl(L.rows, s)['data']['case_set_sha'] != css:
            refuse('the set %s has drift or was declared again after the plan' % s, 'declare it, then plan anew')
    settled = {d['reserve'] for d in mine('run')}
    for res in [r for r in L.rows if r['kind'] == 'reserve' and r['data']['plan'] == N and r['n'] not in settled]:
        d, c = res['data'], dict(cells)[res['data']['cell']]  # 13.6
        end_lost(unit_dir(home, N, c, d['task'], d['run'], d.get('attempt', 0)), '%s-r%d' % (d['task'], d[
            'run']), p['engine'], lambda h: [sys.executable, J(c.get('build') or p['build'], 'mate.py'), '--home', h])
        L.append('run', row0(N, d['cell'], c, latest_decl(L.rows, c['set']), d['task'], d['run'],
            reserve=res['n'], ended=
            'lost', attempt=d.get('attempt', 0), why='the run of this reservation was lost', end=stamp(),
            pass_first=False, pass_end=False, usd=d[
            'amount_usd'], usd_estimated=True, reserved_usd=d['amount_usd']))
    tasks = {name: tasks_of(c, latest_decl(L.rows, c['set'])['data']) for name, c in cells}
    for n in range(1, max(c['runs'] for _, c in cells) + 1):  # 7.6
        for task in sorted({t for ts in tasks.values() for t in ts}, key=str.encode):
            for name, c in [x for x in cells[(n - 1) % len(cells):] + cells[:(n - 1) % len(cells)] for _ in range(
                    p.get('infra_reruns', 2) + 1)]:  # D.3, D.11: each pass after an infra row is its rerun, here
                done = mine('run')
                unit = [d for d in done if d['cell'] == name and d['task'] == task and d['run'] == n and d[
                    'ended'] != 'lost']  # D.3: an infra unit is run again from a clean start, at most infra_reruns
                if task not in tasks[name] or n > c['runs'] or unit and (not unit[-1].get('infra') or len(
                        unit) > p.get('infra_reruns', 2)):
                    continue
                while isf(hold(p)): time.sleep(5)  # H.7, D.13 (f): no new run while the heat guard holds
                decl = latest_decl(L.rows, c['set'])
                base = row0(N, name, c, decl, task, n, attempt=len(unit), ended='refused', end=stamp(),
                    pass_first=False, pass_end=False, usd=0,
                            usd_estimated=False)
                base['why'] = drift(home, decl) or ((f := build_changed(prow['data'])) and 'build changed: ' + f) or (
                    c['side'] == 'omp' and (y := room_yml(p['machine'].get('kit',
                    ''))) and not isf(y) and 'the kit lacks ' + y)  # 8.1, 8.13
                if base['why']: return L.append('run', base) and 1
                if c['side'] == 'omp':  # A.19: its room would have Docker's default network and the key: not run
                    base.update(why='omp cell not run: its room would have the default network and the model key in '
                                    'its environment (A.19)', reach='open',
                                reach_why='default network; key in environment')
                    L.append('run', base); print('%s %s run %d: refused' % (name, task, n), flush=True); continue
                spent, pr = sum(d['usd'] or 0 for d in done), prices[pkey(c, p['build'])]  # 13.2
                rate, frm = next(((max(x), w) for x, w in (([d['usd'] for d in done if d['cell'] == name
                    and d['task'] == task and d['usd'] is not None], 'task'),
                    ([d['usd'] for d in done if d['cell'] == name
                    and d['usd'] is not None], 'cell')) if x), (p['estimate_run_usd'], 'estimate'))
                rate = rate if any(pr[k] for k in ('cache_hit', 'cache_miss', 'output')) else 0
                if spent + rate > p['cap_usd']:  # 13.3
                    base['why'] = 'the cap %s would be passed: spent %s, reserve %s' % (p['cap_usd'], round(spent, 6),
                                                                                        round(rate, 6))
                    return L.append('run', base) and 4
                if not served(c, p): return 5  # P18 C.4; 4 is the cap's
                res = L.append('reserve', dict({'plan': N, 'cell': name, 'task': task, 'run': n, 'amount_usd': rate,
                                                'rate_from': frm, 'spent_usd': round(spent, 6),
                                                'cap_usd': p['cap_usd']},
                                               **({'attempt': len(unit)} if unit else {})))
                try: r = one_run(L, prow, c, name, task, n, decl, res, sws(c, p), prices, len(unit))
                except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as e:  # 13.5
                    r = crashed(L, prow, c, task, n, decl, base, res, e, prices, len(unit))
                L.append('run', r, guard=False)
                print('%s %s run %d: %s%s' % (name, task, n, r['ended'], ', pass' * bool(r['pass_end'])), flush=True)
                if r['ended'] == 'forged': return 1
                if r['infra'] == 'server' and not served(c, p): return 5  # P18 C.4
    return 0
def mcnemar(b, c):  # 14.5
    return F(1) if not b + c else min(F(1), F(2 * sum(math.comb(b + c, i) for i in range(min(b, c) + 1)),
        2 ** (b + c)))
def boot(d):  # 14.7: (lower, upper) of the sums S(i)
    if len(d) not in DRAWS: DRAWS[len(d)] = [[int.from_bytes(hashlib.sha256(b'20261213:%d:%d' % (i, j)).digest()[:8],
                                                             'big') % len(d) for j in range(len(d))]
                                                             for i in range(10000)]
    s = sorted(sum(d[j] for j in row) for row in DRAWS[len(d)]); return s[249], s[9750]
def dec(x, p=4): q = round(F(x) * 10 ** p); return '-' * (q < 0) + '%d.%0*d' % (abs(q) // 10 ** p, p, abs(q) % 10 ** p)
def fq(num, den): return '%s%d/%d' % ('-' * (num < 0), abs(num), den)  # 16.4: an ASCII minus
def fr(num, den): return '%s (%s)' % (fq(num, den), dec(F(num, den)))
# 14.2 to 14.13 and 16.4 on {(task, run): done row}: its lines
def compare(A, B1, B2, A2, R, named, why, tail='', cuts=None):
    cells = [X for X in (A, B1, B2) if X is not None]; tasks = sorted({t for X in cells for t, _ in X}, key=str.encode)
    cnt = [t for t in tasks if all((t, k) in X for X in cells for k in range(1, R + 1))]
    T, ended, cases = len(cnt), sum(len(X) for X in cells), [(t, k) for t in cnt for k in range(1, R + 1)]
    TR, full2 = max(T * R, 1), A2 is not None and all(x in A2 for x in cases)
    out = ['compare %s with %s: %d tasks, %d runs, %d pairs, %d left out, reach %s' % (*why['names'], T, R, T * R, len(
        tasks) - T, why['reach'])] + (cuts or [])
    reads = sum(1 for x in cases if any(x in X and X[x].get('read_sealed') for X in cells + [A2 or {}]))
    rs = [w for w, on in (('no noise reading', B2 is None), ('settings differ: %s' % why.get('settings'), why.get(
        'settings')), ('%d of %d cases did not end' % (named - ended, named), (named - ended) * 20 > named), (
        'forged run', why.get('forged')), ('case sets differ', why.get('cases')), ('switches not as recorded', why.get(
            'switches')), ('switches not checked', why.get('swchecked')), ('read sealed (%d cases)' % reads, reads), (
        'no task counts', not T)) if on]
    sm = lambda X, t, key: sum(F(X[(t, k)].get(key) or 0) for k in range(1, R + 1))
    pf_v = None
    for key, label in (('pass_first', 'pass at try 1'), ('pass_end', 'pass in the end')):
        extra = 'one shot: ' if key == 'pass_first' else 'passes at equal budget: ' if cuts else None  # P14 5.4
        if not T:
            line = '%s: no task counts, reach %s, no verdict: %s' % (label, why['reach'], '; '.join(rs))
            out.append(line)
            if cuts: out.append(extra + line[len(label) + 2:])
            if key == 'pass_first': pf_v = 'no verdict: ' + '; '.join(rs)
            continue
        pa, pb = ({x: bool(X[x].get(key)) for x in cases} for X in (A, B1))
        c4 = [sum(1 for x in cases if (pa[x], pb[x]) == v) for v in ((1, 1), (1, 0), (0, 1), (0, 0))]
        lo, up = boot([sm(A, t, key) - sm(B1, t, key) for t in cnt])
        noise = lambda X, Y: sum(abs(sm(X, t, key) - sm(Y, t, key)) for t in cnt)
        flips = lambda X, Y: '%d of %d' % (sum(1 for x in cases if bool(X[x].get(key)) != bool(Y[x].get(key))), TR)
        nu = None if B2 is None else F(max(noise(B1, B2), noise(A, A2) if full2 else 0), TR)
        delta, eps = F(c4[1] - c4[2], TR), max(F(1, 50), F(1, T))
        v = 'no verdict: ' + '; '.join(rs) if rs else 'better' if delta > nu + eps and lo > 0 else 'worse' if (
            -delta > nu + eps) else 'same within noise'
        vline = (
            '%s: A %d of %d, B %d of %d, both %d, A only %d, B only %d, neither %d, p %s, Δ %s, interval [%s, %s] '
                 # 16.4; 10.6: reach just before it
                 '([%s, %s]), ν %s, noise of %s, flips %s, ε %s, %sreach %s, %s' % (
                       label, sum(pa.values()), TR, sum(pb.values()), TR, *c4, dec(mcnemar(c4[1], c4[2]), 6), fr(c4[1]
                       - c4[2], TR), fq(lo, TR), fq(up, TR), dec(F(lo, TR)), dec(F(up, TR)),
                       *(['none'] * 3 if nu is None
                       else [fr(nu * TR, TR), 'A and B' if full2 else 'B only', ('A %s and ' % flips(A,
                       A2) if full2 else
                       '') + 'B ' + flips(B1, B2)]), fr(1, 50 if eps == F(1, 50) else T),
                       tail * (key == 'pass_end'), why[
                       'reach'], v))
        out.append(vline)
        if key == 'pass_first': pf_v = v
        if cuts: out.append(extra + vline[len(label) + 2:])
    pa1, pb1 = (sum(1 for x in cases if X[x].get('pass_first')) for X in (A, B1))
    unc = lambda X: sum((X.get(x, {}).get('tokens_missing') or 0) + (X.get(x, {}).get('side') == 'old' and (
        X.get(x, {}).get('seconds') or 0) > 600) for x in cases)  # 14.13 uncounted answers; 17.4 marks old >600 s
    ua, ub = unc(A), unc(B1)
    ca_, cb_ = ua + (unc(A2) if A2 is not None else 0), ub + (unc(B2) if B2 is not None else 0)
    ratio = lambda c, a, b: 'not counted' if c in ('sent', 'usd') and ua and ub else 'n/a' if not b else '%.2f' % (
        a / b) if c in ('calls', 'seconds') or not (ua or ub) else ('at least %.2f' if ua
        else 'at most %.2f') % (a / b)
    def cverdict(col, key, sa, sb):
        if pf_v == 'worse': return 'no verdict: pass at try 1 worse'
        if pf_v not in ('better', 'same within noise'): return pf_v or 'no verdict'
        if not sb: return 'no verdict'
        num = sum(abs(sm(B1, t, key) - sm(B2, t, key)) for t in cnt) if B2 is not None else 0
        if A2 is not None: num = max(num, sum(abs(sm(A, t, key) - sm(A2, t, key)) for t in cnt))
        delta, nu = (sa - sb) / sb, num / sb
        w = 'cheaper' if -delta > nu + F(1, 20) else 'dearer' if delta > nu + F(1, 20) else 'same within noise'
        if col in ('sent', 'usd') and (ca_ or cb_) and (cb_ or (ca_ and A2 is not None) or w != 'dearer'):
            return 'no verdict: answers uncounted (A %d, B %d)' % (ca_, cb_)
        return w
    for col, key, p in (('calls', 'calls', 0), ('sent', 'tokens_sent', 0), ('seconds', 'seconds', 1), ('usd',
        'usd', 6)):
        sa, sb = sum(sm(A, t, key) for t in cnt), sum(sm(B1, t, key) for t in cnt)  # 14.13
        out.append('cost %s: A %.*f, B %.*f, A over B %s, per pass at try 1 %s, %s' % (  # A.16: the count named
            'sent (tokens_prompt)' if col == 'sent' else col, p, sa, p, sb, ratio(
            col, sa, sb), ratio(col, sa * pb1, sb * pa1) if pa1 and pb1 else 'n/a', cverdict(col, key, sa, sb)))
    return out
def one(xs): xs = set(xs); return xs.pop() if len(xs) == 1 else 'mixed' if xs else 'not known'
def cell_line(name, rows, n=None):  # 16.3: a cell's rows, foreign ones out, in ledger order; n its named cases
    # imported: n is its rows
    last, n = {(r.get('task'), r.get('run')): r for r in rows}, len(rows) if n is None else n
    done, col = [r for r in last.values() if r.get('ended') == 'done' and not r.get('infra')], lambda xs, k: [
        r.get(k) for r in xs]  # D.3: an infra row is in no count
    spent, runs, pe = [r for r in rows if r.get('ended') in ('done', 'crashed', 'lost')], len(done), sum(
        1 for r in done if r.get('pass_end'))
    S = lambda v: None if v and all(x is None for x in v) else sum(x or 0 for x in v)  # a null adds nothing
    tt = lambda v, over, p=0: 'not known' if 'not known' in v else NC if S(v) is None else '%.*f (mean %s)' % (
        p, S(v), '%.*f' % (6 if p == 6 else 4, S(v) / over) if over else 'n/a')  # a sum beside its mean
    sh = lambda k: NC if k is None else '%d of %d (%s)' % (k, n, dec(F(k, max(n, 1))))
    nc = any(r.get('read_sealed') is None for r in done)
    unread = lambda k: None if nc else sum(1 for r in done if r.get(k) and not r['read_sealed'])
    per = lambda s, p: 'n/a' if not pe else NC if s is None else '%.*f' % (p, s / pe)
    secs, loads = [x for x in col(done, 'seconds') if x is not None], [x for x in (
        (r.get('machine') or {}).get('load_max') for r in done) if x is not None]
    less = NC if any(r.get('room_seconds') is None for r in done) else tt([None if r.get('seconds') is None else r[
        'seconds'] - r['room_seconds'] for r in done], runs, 1)  # 16.3: a lacking or null room_seconds is not counted
    read = len({(r.get('task'), r.get('run')) for r in rows if r.get('read_sealed') and r.get('ended') != 'forged'})
    # the cached share; 14.13's uncounted answers
    ca, se = S(col(spent, 'tokens_cached')), S(col(spent, 'tokens_sent'))
    share = NC if any(r.get('tokens_sent') is None or r.get('tokens_cached') is None
        or r.get('tokens_missing') or r.get(
        'side') == 'old' and (r.get('seconds') or 0) > 600 for r in spent) else '%d of %d (%s)' % (ca, se,
        dec(F(ca, max(
            se, 1))))  # any count not known: no ratio
    tc = 'not known' if any(r.get('side') != 'core' or 'thinking_control' not in r for r in rows) else one(
        r['thinking_control'] or 'none' for r in done)  # 9.3: an omp row or a row of the earlier keys
    f = [('reach', one(r.get('reach') or 'not known' for r in done)), ('runs', runs), ('not done', n - runs), (
        'pass@1', sh(
        sum(1 for r in done if r.get('pass_first')))), ('pass@1 unread', sh(unread('pass_first'))), ('pass end',
        sh(pe)), (
        'pass end unread', sh(unread('pass_end'))), ('cached share', share), ('tries', tt(col(done, 'tries'),
        runs))] + [
        (k, tt(col(spent, v), n)) for k, v in (('calls', 'calls'), ('sent (tokens_prompt)', 'tokens_sent'), (
            'cached', 'tokens_cached'), ('back (tokens_completion)', 'tokens_back'), (
            'total (tokens_total)', 'tokens_total'), ('missing', 'tokens_missing'))] + [(
            'seconds', tt(col(done, 'seconds'), runs, 1)), (
            'seconds less room', less), ('median s', '%.1f' % statistics.median(secs) if secs else NC), ('usd', tt(col(
                spent, 'usd'), n, 6)), ('peeks', tt(col(done, 'peeks'), runs)), ('read', sh(None if nc else read)), (
            'hint leaks', tt(col(done, 'hint_leaks'), runs)), ('left', tt(col(done, 'left'), runs)),
            ('load max', '%.2f' %
            max(loads) if loads else NC), ('sent (tokens_prompt) per pass', per(S(col(spent, 'tokens_sent')), 0)), (
            's per pass', per(S(
                secs), 1)), ('calls per pass', per(S(col(spent, 'calls')), 2)), ('thinking', tc)]
    return 'cell: %s' % name + ''.join('; %s: %s' % kv for kv in f)
def lines_in(path): return sum(1 for _ in open(path, 'rb')) if path and isf(path) else 'not here'
def switch_state(d, base, sw):  # 15.4, P14 10.4 for one core row: None, switches not as recorded, switches not checked
    ev = [J(base, p) for p, _ in d.get('evidence') or []]
    jr, rec, cr = (next((p for p in ev if re.search(x, p)), None) for x in (
        r'/jobcheck/run$', r'/home/record\.jsonl$', r'/home/jobs/[^/]+/check/run$'))
    mp = [p for p in ev if re.search(r'/out/hint-\d+\.meta$', p)]  # each try's .meta: the hint shape actually built
    if not all(x and isf(x) for x in [jr, rec, cr] + mp): return 'switches not checked'
    es = [e for e in jl(rec) if isinstance(e, dict)]; new = next((e['data'] for e in es if e.get('kind')
        == 'job.new'), {})
    workers = [w for w in new.get('workers') or [] if isinstance(w, str)]
    wtok = [t for w in workers for t in shlex.split(w)]
    word = (next((e['data'] for e in es if e.get('kind') == 'job.model'), None) or {}).get('hint') or 'today'
    if any(not isinstance(m := pj(rd(x)), dict) or m.get('shape') != word
        for x in mp): return 'switches not as recorded'
    for s in sw:
        name = s['name']
        if name not in (d.get('switches') or {}): continue  # an older row before this switch stood in the file
        v = d['switches'].get(name)
        on = s['on'] if isinstance(s['on'], list) else shlex.split(s['on'] or '')
        if name == 'escalate':
            st = d.get('settings') or {}; basex, esc = st.get('extra'), st.get('escalate'); nt = st.get('tries')
            wext = [json.loads(t[t.index('--extra') + 1]) if '--extra' in t else None
                for t in map(shlex.split, workers)]
            ok = (isinstance(esc, dict) and isinstance(esc.get('extra'), dict) and len(workers) == nt
                and new.get('tries') == 1
                  and wext == [basex] + [rung(basex, esc['extra'])] * max(nt - 1, 0)) if v == 'on' else (
                  len(workers) == 1 and new.get('tries') == nt and wext == [basex])
        elif name in ('steps', 'steps_write'):
            ok = any(all(w in shlex.split(ws) for w in on) for ws in workers) == (v == 'on')
        elif name in ('planmem', 'stuck_stop'): continue  # planmem struck by R0; stuck_stop has no named evidence form
        elif s['kind'] == 'yard rule':
            ok = (rd(jr).split(b'\n') + [b''])[1] == ('# %s %s' % (name, v)).encode() and fsha(jr) == fsha(cr)
        elif name == 'hint':
            ok = v == word
        else:
            ok = not on or (all(w in wtok for w in on) == (v == 'on'))
        if not ok: return 'switches not as recorded'
    return None
HMM = {'he164': ('HumanEval', 98, '89 of 98 alone, 89 of 98', '70 of 98 alone, 84 of 98'),
       'mbpp427': ('MBPP-sanitized', 257, '236 of 257 alone, 233 of 257', '232 of 257 alone, 236 of 257')}
CACHED = (
    'a cached share is a fraction of a prompt, so a smaller prompt can show a smaller share and still cost less; it '
          'is printed and explained, never chased.')  # 16.3's note line
def hmm_lines(s):  # 16.4
    return ['HarnessMM beside it: their paper (arXiv 2610.32813 v3, Table 1), %s, their test split of %d tasks, one '
            'attempt, model Qwen3.5-4B. Codex CLI 0.142.5: %s with HarnessMM. DeepSeek Harness dsh-v0.2.0-rc.1: %s '
            'with '
            'HarnessMM. Their model is not ours, their harnesses are not ours, and their %d tasks are not known to be '
            'ours '
            '(5.9). Beside theirs stands our pass at try 1 of rep 1, each side. Their rule: Microsoft\'s (every '
            'released assert shown); ours: %s (H.2, H.4).' % (HMM[s.split('-')[0]] + (HMM[s.split('-')[0]][1], (
                "Microsoft's" if s.endswith('-ms') else 'hidden tests scored')))]
def ledger_table(rows, base, phase=None):  # 16.1 to 16.5 and 17.3 from the ledger alone; base stands for HOME
    code, miss, foreign = 0, 0, {x for r in rows if r['kind'] == 'run' for x in (r['data'].get('foreign') or [])}
    for prow in [r for r in rows if r['kind'] == 'plan' and phase in (None, r['data']['file'].get('phase'))]:
        p = prow['data']['file']
        cells = [(base_name(c, sws(c, p)) + '#%d' % c['rep'], c) for c in p['cells']]
        cs, runs = dict(cells), [r for r in rows if r['kind'] == 'run' and r['data'].get('plan') == prow['n']]
        bad = [r for r in runs if list(r['data']) not in ROWOK or r['data']['ended'] == 'forged' or r[
            'n'] in foreign]  # 9.3: a row of P12's earlier keys is no forgery
        good = [r['data'] for r in runs if r not in bad]; bs = [r['build'] or {} for r in good]
        if isf(p['prices']) and {x.get('prices_sha') for x in bs} - {None, fsha(p['prices'])}:
            refuse('the prices file %s is not the one the rows of plan %d name' % (p['prices'], prow['n']), 'give it')
        b, bk = lambda f: lines_in(J(p['build'], f)), lambda k: sorted({x.get(k) for x in bs} - {None}) or 'none'
        say(
            'plan %d: phase %s, machine %s (%s); build %s: mate.py %s lines, arm.py %s, yard.py %s, '
            'jobcheck/__init__.py'
            ' %s, redact.py %s, engine %s; prefix_bytes %s; tool_bytes %s' % (prow['n'], p['phase'],
            p['machine']['name'], p[
            'machine']['host'], p['build'], b('mate.py'), b('arm.py'), b('yard.py'), b('jobcheck/__init__.py'),
            b('redact.py'
            ), lines_in(p['engine']) if p['engine'] else 'none', bk('prefix_bytes'), bk('tool_bytes')))
        [say('harness %s: %s' % (name, ', '.join(sorted({r['build']['harness'] for r in good if r['cell'] == name and (
            r['build'] or {}).get('harness')})) or 'none yet')) for name, c in cells]
        sts = [(r, switch_state(r, base, sws(cs.get(r['cell'], {}), p))) for r in good if r['side'] == 'core']  # 15.4
        [say('%s %s run %d: %s' % (r['cell'], r['task'], r['run'], st)) for r, st in sts if st]
        nt = lambda c: len(c['split']) if isinstance(c['split'],
            list) else next((r['data']['sizes'][c['split']] for r in
            reversed(rows) if r['kind'] == 'declare' and r['n'] < prow['n'] and r['data']['name'] == c['set']), 0)
        cl = [cell_line(name, [r for r in good if r['cell'] == name], nt(c) * c['runs']) for name, c in cells]
        OUT.extend(cl + [CACHED])  # 16.3; no 22.12 or 22.13 Limit line (P17 B.2, B.5, B.7)
        for A, B in p['compare']:
            ca, cb = cs.get(A + '#1'), cs.get(B + '#1')
            pick = lambda nm: None if nm not in cs else {(r['task'], r['run']): r for r in good if r['cell'] == nm and
                                                       r['ended'] == 'done' and not r.get('infra')}  # D.3, D.12
            of = lambda nm: [r for r in good if r['cell'].rsplit('#', 1)[0] == nm and r['ended'] == 'done'
                             and not r.get('infra')]
            side = ca['side'] != cb['side']  # 14.11: settings from each cell's own done rows (9.1), in 7.2's order
            # its variable
            think = not side and not ca.get('build') and not cb.get('build') and ca['model'] != cb['model']
            vals = lambda nm, k: {json.dumps((r.get('settings') or {}).get(k), sort_keys=True) for r in of(nm)}
            setd = [k for k in (['thinking'] if side else ST + ['max_time']) if not (think
                and k in ('thinking', 'extra'))
                    and vals(A, k) != vals(B, k)] + ['thinking_seen'] * (not think and {r['thinking_seen'] for r in of(
                        A)} != {r['thinking_seen'] for r in of(B)})
            setd *= bool(of(A) and of(B))  # nothing is compared while a cell has no done row
            co, om = ((of(x) or [{}])[0].get('settings') or {} for x in ((A, B) if ca['side'] == 'core' else (B, A)))
            cuts = None
            if ebudget(ca, p) is not None:  # P14 5.4: two exact cut lines, over A's cases then B's
                cl = []
                for nm, cc in ((A + '#1', ca), (B + '#1', cb)):
                    last = {(r['task'], r['run']): r for r in good if r['cell'] == nm}
                    a_ = sum(1 for r in last.values() if r.get('cut_by') == 'seconds')
                    b_ = sum(1 for r in last.values() if r.get('cut_by') == 'tokens')
                    cl.append('cut by seconds %d, by tokens %d, by neither %d' % (a_, b_,
                        max(nt(cc) * cc['runs'] - a_ - b_, 0)))
                cuts = cl
            out = compare(pick(A + '#1'), pick(B + '#1'), pick(B + '#2'), pick(A + '#2'), ca['runs'],
                sum(nt(cs[x]) * cs[x][
                'runs'] for x in (A + '#1', B + '#1', B + '#2') if x in cs), {'names': (A, B), 'reach': (
                '%s and %s' % (one(r['reach'] for r in of(A)), one(r['reach'] for r in of(B)))),  # 16.4, A.19
                'settings': ', '.join(setd), 'forged': any(r[
                'data'].get('cell', '')[:-2] in (A, B) for r in bad), 'cases': len({r['case_set_sha'] for r in of(A) +
                of(B)}) > 1, 'switches': any(st == 'switches not as recorded' and r['cell'][:-2] in (A, B) for r,
                st in sts),
                'swchecked': any(st == 'switches not checked' and r['cell'][:-2] in (A, B) for r, st in sts)},
                'core up to %s tries of %s s against omp one session of %s s, ' % (co.get('tries'),
                co.get('seconds'), om.get
                ('max_time')) if ca['side'] != cb['side'] else '', cuts=cuts)
            OUT.extend(out + (hmm_lines(ca['set']) if ca['side'] != cb['side'] and ca['set'].split('-')[0] in HMM
                              and ca['split'] == 'test' else []))
        for r in bad: say('forged: row %d: %s' % (r['n'], r['data'].get('why')))
        for n in sorted({x for r in runs for x in (r['data'].get('foreign') or [])}): say('foreign: row %d' % n)
        for r in runs:  # 17.3
            for pth, h in r['data'].get('evidence') or []:
                f = J(base, pth); miss += not isf(f)
                if isf(f) and fsha(f) != h: say('evidence changed: row %d: %s' % (r['n'], pth)); code = 1
    say('evidence not here: %d' % miss) if miss else None; return code
def phase_check(rows, phase):  # 15.5
    for p in [r['data']['file'] for r in rows if r['kind'] == 'plan' and r['data']['file'].get('phase') == phase]:
        sw = loadj(J(p['build'], 'switches.json'), 'switches'); cs = {base_name(c, sws(c, p)): c for c in p['cells']}
        for s in [s for s in sw if s['phase'] == phase]:
            if not any(a in cs and b in cs and cs[a]['side'] == cs[b]['side'] == 'core' and [k
                for k in cs[a]['switches']
                       if cs[a]['switches'][k] != cs[b]['switches'][k]] == [s['name']] for a, b in p['compare']):
                refuse('ablation missing: %s' % s['name'], 'plan a pair of two cells that differ only in that switch')
COLS = (
    'cell side model runs passes pass_first_try tries calls sent sent_cached received seconds median_s usd omp_usd '
        'tokens_missing check_peeks sent_per_pass s_per_pass').split()
H77 = ['cell', 'omp, one try', 'new, at try 1',
    'new, in the end, `read_sealed` false (a hint after a wrong value held '
       'its expected answer, unless the check\'s 160-character cut removed it)', 'new, in the end']
NOTE = ('2026-12-13: nothing was withheld from the hints then. Each of the checks h1 to h8 prints the expected answer '
        'when a case gives a wrong value, so a hint after a wrong value held that case\'s expected answer, unless the '
        'check\'s 160-character cut removed it; a hint after a crash or a time limit named none. The hints are not in '
        'these six imported ledgers, so which passes after try 1 had such a hint is not known from them. The new '
        'side\'s check lay where the model\'s commands could read it. Pass at try 1 had no hint; the check was in '
        'reach '
        'then too, and no line of a try-1 pass named it (12.4), though a read that names nothing would not show '
        '(12.5).')
def md(rows, keys):
    show = lambda v: 'n/a' if v is None else '{:,}'.format(v) if type(v) is int else str(v)
    return ['| ' + ' | '.join(keys) + ' |', '|' + '---|' * len(keys)] + [
        '| ' + ' | '.join(show(r[k]) for k in keys) + ' |' for r in rows] + [''] if rows else ['(nothing)', '']
def import_block(path, prices, pp):  # 17.4 to 17.8 for one ledger of C/compare/new_one.py and old_one.py
    raw = rd(path); src = [json.loads(x) for x in raw.decode('utf-8').splitlines() if x.strip()]
    say('import %s: %d rows, sha256 %s, prices %s' % (path, len(src), sha(raw)[:12], fsha(pp)[:12]))
    usd = lambda r: price(prices, str(r.get('model', '')).split('/')[-1], r.get('start'), r.get('in') or 0, r.get(
        'cache_hit') or 0, r.get('out') or 0)
    summ, rat, cells = [], [], sorted({r['cell'] for r in src})
    for cell, side in [(c, s) for c in cells for s in ('old', 'new')]:  # 17.6, as table.py makes them
        rs = [r for r in src if r['cell'] == cell and r['side'] == side]
        us, ps, secs = [usd(r) for r in rs], sum(1 for r in rs if r.get('pass')), [r.get('secs') or 0 for r in rs]
        summ += [dict(cell=cell, side=side, model=rs[0].get('model'), runs=len(rs), passes=ps,
            pass_first_try=sum(1 for r in
            rs if r.get('pass_first')), **{k: sum(r.get(f) or 0 for r in rs) for k, f in (('tries', 'tries'), ('calls',
            'calls'), ('sent', 'in'), ('sent_cached', 'cache_hit'), ('received', 'out'))}, seconds=round(sum(secs), 1),
            median_s=round(statistics.median(secs), 1), usd=None if None in us else round(sum(us), 6),
            omp_usd=round(sum(r.
            get('omp_cost') or 0 for r in rs), 6) if side == 'old' else '',
            tokens_missing=sum(r.get('tokens_missing') or 0
            for r in rs), check_peeks=sum(r.get('check_peeks') or 0 for r in rs),
            sent_per_pass=round(sum(r.get('in') or 0
            for r in rs) / ps) if ps else None, s_per_pass=round(round(sum(secs), 1) / ps,
            1) if ps else None)] if rs else []
    for cell in cells:
        o, n = (next((s for s in summ if s['cell'] == cell and s['side'] == x), None) for x in ('old', 'new'))
        div = lambda k: round(o[k] / n[k], 2) if o.get(k) and n.get(k) else None
        rat += [{'cell': cell, 'sent old/new': div('sent'), 'received old/new': div('received'),
            'seconds old/new': div(
            'seconds'), 'usd old/new': div('usd'), 'sent per pass old/new': div('sent_per_pass'), 'passes old':
            '%d of %d' % (o['passes'], o['runs']), 'passes new': '%d of %d (%d at try 1)' % (
                n['passes'], n['runs'], n['pass_first_try'])}] if o and n else []
    OUT.extend(['## Runs by cell and side', ''] + md(summ, COLS) + ['## Old divided by new', ''] + md(rat, list(
        rat[0]) if rat else []))
    rows = [{'base': r['cell'], 'side': r['side'], 'task': r['task'], 'run': r['run'], 'ended': 'done',
        'pass_first': bool(
        r.get('pass_first')), 'pass_end': bool(r.get('pass')), 'verdicts': r.get('verdicts') or [],
        'tries': r.get('tries'),
        'calls': r.get('calls'), 'tokens_sent': r.get('in'), 'tokens_cached': r.get('cache_hit'), 'tokens_back': r.get(
            'out'), 'tokens_missing': r.get('tokens_missing'), 'seconds': r.get('secs'), 'peeks': r.get('check_peeks'),
        'usd': usd(r), 'read_sealed': None if r.get('peek_lines') is None else any(SEALED.search(x) for x in r[
            'peek_lines']), 'hint_leaks': 'not known', 'reach': 'open' if str(r['cell']).startswith('mac') or r[
                'side'] == 'new' else 'not known'} for r in src]  # 17.4
    of = lambda cell, side: [r for r in rows if r['base'] == cell and r['side'] == side]
    [say(cell_line('%s/%s' % (x, s), of(x, s))) for x in cells for s in ('old', 'new') if of(x, s)]
    if sum(r['pass_end'] - r['pass_first'] for r in rows if r['side'] == 'new') > 0:  # 17.7
        c = lambda xs, f: '%d of %d' % (sum(1 for r in xs if f(r)), len(xs))
        mark = lambda r: ('P' if r['pass_end'] else 'f') if r['side'] == 'old' else (
            'P%d' % (r['verdicts'].index('pass') + 1) if 'pass' in r['verdicts'] else 'f%d' % len(r['verdicts']))
        order = [(x, s) for x in sorted(cells, reverse=True) for s in ('old', 'new')]
        h2 = ['task'] + ['%s %s' % ({'spark-qwen': 'Qwen4', 'spark-deepseek': 'DeepSeek'}.get(x, x), s) for x,
            s in order]
        OUT.extend([''] + md([dict(zip(H77, [x, c(of(x, 'old'), lambda r: r['pass_end']), c(of(x, 'new'), lambda r: r[
            'pass_first']), c(of(x, 'new'), lambda r: r['pass_end'] and not r['read_sealed']), c(of(x, 'new'),
            lambda r: r[
                'pass_end'])])) for x in cells], H77) + md([dict(zip(h2, [t] + [' '.join(mark(r) for r in sorted(
                    (r for r in of(x, s) if r['task'] == t), key=lambda r: r['run'])) for x,
                    s in order])) for t in sorted(
                        {r['task'] for r in rows}, key=str.encode)], h2) + [NOTE])
    for cell in [x for x in cells if of(x, 'new') and of(x, 'old')]:  # 17.8
        A, B = ({(r['task'], r['run']): r for r in of(cell, s)} for s in ('new', 'old')); R = max(k for _, k in A)
        OUT.extend(compare(A, B, None, None, R, (len({t for t, _ in A}) + len({t for t, _ in B})) * R, {'names': (
            cell + '/new', cell + '/old'), 'reach': '%s and %s' % tuple(one(r['reach'] for r in of(cell, s)) for s in (
                'new', 'old'))}))
def cmd_replay(args):
    pos, o = opts(args, {'--import': 1, '--prices': 1}, many=('--import',))
    if len(pos) != 1: refuse('replay takes one LEDGER', 'yard replay LEDGER [--import FILE]... [--prices FILE]')
    if o.get('--import') and '--prices' not in o: refuse('--import needs --prices',
        'give --prices with the prices file')
    if (bad := check_rows(lines := lines_of(rd(pos[0])))[1]): raise Stop(1, bad)
    say('replay: %d rows, head %s' % (len(lines), sha(lines[-1])[:12] if lines else 'none'))
    code = ledger_table(check_rows(lines)[0], os.path.dirname(os.path.abspath(pos[0])))
    for path in o.get('--import', []): say(''); import_block(path, loadj(o['--prices'], 'prices'), o['--prices'])
    return code
def sweep_lost(home):  # A.29: at every command's entry, mate sweeps the run home of each reservation with no run row
    room_sweep(home)  # the yard's own proof and outer-check rooms a killed yard left
    rows = check_rows(ledger_lines(home))[0] or [] if isf(J(home, 'ledger.jsonl')) else []
    settled = {r['data'].get('reserve') for r in rows if r['kind'] == 'run'}
    plans = {r['n']: r['data']['file'] for r in rows if r['kind'] == 'plan'}
    for res in [r for r in rows if r['kind'] == 'reserve' and r['n'] not in settled]:
        d = res['data']; p = plans.get(d.get('plan'))
        c = p and dict((base_name(c, sws(c, p)) + '#%d' % c['rep'], c) for c in p['cells']).get(d.get('cell'))
        hm = c and J(unit_dir(home, d['plan'], c, d['task'], d['run'], d.get('attempt', 0)), 'home')
        if hm and isd(hm):  # a live runner holds its run lock, so mate leaves its rooms alone
            with suppress(OSError, subprocess.SubprocessError):
                subprocess.run([sys.executable, J(c.get('build') or p['build'], 'mate.py'), '--home', hm, 'sweep'],
                               capture_output=True, timeout=300)
def main(argv):
    code, home = 0, None
    try:
        if argv[:1] == ['--home']: home, argv = (argv[1:2] or [''])[0], argv[2:]
        cmd, rest = (argv[0] if argv else None), argv[1:]
        if cmd == 'replay' and home is not None: refuse('replay takes no home', 'yard replay LEDGER')
        with suppress(OSError, Stop, ValueError, KeyError, TypeError, IndexError):  # A.29: at every command's entry
            sweep_lost(home_of(home) if cmd != 'replay' else os.path.dirname(os.path.abspath(rest[0])))
        if cmd in ('declare', 'plan', 'run'): code = globals()['cmd_' + cmd](home_of(home), rest)
        elif cmd == 'replay': code = cmd_replay(rest)
        elif cmd in ('verify', 'table'):
            pos, o = opts(rest, {'--expect': 1, '--last': 0} if cmd == 'verify' else {'--phase': 1})
            lines = ledger_lines(home_of(home))
            if pos or '--last' in o and '--expect' not in o: refuse('%s takes no such words' % cmd, 'see 19.1')
            code, line = verify_lines(lines, parse_expect(o), '--last' in o)
            if cmd == 'verify' or code: raise Stop(code, line)
            ph, rows = whole(o['--phase'], '--phase') if '--phase' in o else None, check_rows(lines)[0]
            code = ph is not None and phase_check(rows, ph) or ledger_table(rows, home_of(home), ph)
        else: refuse('no command %s' % cmd, 'use declare, plan, run, verify, table or replay')
    except Stop as e:
        if e.args[0] == 2: sys.stderr.write(e.args[1] + '\n'); return 2
        code = e.args[0]; OUT.append(e.args[1])
    except OSError as e: sys.stderr.write('failed: %s\n' % e); return 9
    if LEDGER: OUT.append('ledger: %d rows, head %s' % (len(ls := ledger_lines(LEDGER.home)),
        sha(ls[-1])[:12] if ls else
                                                       'none'))
    if OUT: sys.stdout.write('\n'.join(OUT) + '\n')
    return code
if __name__ == '__main__': sys.exit(main(sys.argv[1:]))
