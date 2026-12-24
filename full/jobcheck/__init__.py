"""P12 8.5 and 12.6: make(check, dest, token, redact_on, answers=None, redact_py=None) builds the job's check folder.
P17 B: `mode` says how it runs. `judge` (check/ holds judge.json): run on the host as `run WORK [ROOMWORK ROOM]`, the
model's code only in a room; ROOMWORK and ROOM (a JSON list) pass to the judge as arguments, never by the environment
(P2 step 4). `room`: run inside a room, all read-only."""
import os
import re
import shutil
# Line 2 decides at run time: only `# redact off` turns redaction off. The check runs as 3.5 says; its exit code,
# or 128 plus the signal's number, comes back on descriptor 3, which the check itself never holds.
RUN = '''#!/bin/sh
# redact %s
# yard canary %s
exec 2>/dev/null; d=$(cd "$(dirname "$0")" && pwd -P) || exit 125; W=${MATE_WORK:-$1}
P=/usr/local/bin:/usr/bin:/bin
h=$(mktemp -d) && h=$(cd "$h" && pwd -P) || exit 125
c() { (cd "$h" || exit 125; [ -x "$d/inner/run" ] || exit 125; exec env -i PATH=$P HOME="$h" LANG=C.UTF-8 \
  "$d/inner/run" "$W" ${2:+"$2" "$3"} </dev/null 2>&1); }
if [ "$(sed -n 2p "$0")" = "# redact off" ]; then
  c "$@" 2>/dev/null; e=$?
else
  exec 4>&1
  e=$( { { c "$@" 3>&- 4>&- 2>/dev/null; echo $? >&3; } | PATH=$P python3 "$d/redact.py" ''' \
'''"$d/answers.txt" "$d/inner" 3>&- >&4; } 3>&1 )
  exec 4>&-
fi
rm -rf "$h"
exit "${e:-125}"
'''
def add_canary(path, line):
    """12.6: second line after a #! line, else first; after a coding line among the first two lines."""
    with open(path, 'rb') as f:
        lines = f.read().splitlines(True)
    first = lines[0] if lines else b''
    if not path.endswith('.py') and not (first.startswith(b'#!') and {b'sh', b'bash',
        b'python3'} & set(re.split(rb'[\s/]+', first[2:]))):
        return
    at = 1 if first.startswith(b'#!') else 0
    for i, x in enumerate(lines[:2]):
        if re.match(rb'^[ \t\f]*#.*?coding[:=][ \t]*[-\w.]+', x):
            at = max(at, i + 1)
    if at and not lines[at - 1].endswith(b'\n'):
        lines[at - 1] += b'\n'
    lines.insert(at, line)
    with open(path, 'wb') as f:
        f.write(b''.join(lines))
def make(check, dest, token, redact_on, answers=None, redact_py=None):
    """Builds dest (new): inner/ (check/ with canaries), answers.txt (canary first), redact.py, run (0700)."""
    if not re.match(r'[0-9a-f]{32}\Z', token):
        raise ValueError('a canary token is 32 lower-case hex digits')
    line = ('# yard canary %s\n' % token).encode('ascii')
    os.mkdir(dest, 0o700)
    shutil.copytree(check, os.path.join(dest, 'inner'), symlinks=True)
    for root, _, files in os.walk(os.path.join(dest, 'inner')):
        for p in (os.path.join(root, n) for n in files):
            if not os.path.islink(p) and os.path.isfile(p):
                add_canary(p, line)
    if answers is not None:
        with open(answers, 'rb') as f, open(os.path.join(dest, 'answers.txt'), 'wb') as g:
            g.write(line + f.read())
    shutil.copyfile(redact_py or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        'redact.py'),
                    os.path.join(dest, 'redact.py'))
    with open(os.path.join(dest, 'run'), 'w', encoding='ascii', newline='\n') as f:
        f.write(RUN % ('on' if redact_on else 'off', token))
    os.chmod(os.path.join(dest, 'run'), 0o700)
    with open(os.path.join(dest, 'mode'), 'w', encoding='ascii', newline='\n') as f:
        f.write('judge\n' if os.path.isfile(os.path.join(check, 'judge.json')) else 'room\n')
    return dest
