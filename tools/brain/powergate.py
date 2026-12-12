"""How the tools ask Power Test whether something may start or go in (#885): kf-agent before a build or a fix, the guard
(mainguard.py) before a merge, prwatch.py before it says ready, kf_merge.py before it tests and before it merges.

What is missing is worked out by powertest.py, run as a program of its own (`powertest.py gate '<JSON>'`) with SECONDS at most and
never imported, so a broken one can break no tool: it counts as "can't tell", which refuses. Every tool reads the switch first
(common.power_test_on()) and loads this file only when Power Test is on.

    powergate.py start --job build --cwd DIR [--ticket N] [--repairs REPORT]     for kf-agent: exit 0, 1 (refused) or 2 (can't tell)

Asked and answered, one line of JSON each: `{"stage": "start", "job", "ticket", "branch", "repairs"}` or `{"stage": "pr", "pr",
"sha"}`; `{"code": 0, "words": "", "mark": ""}`, code 1 for refused and 2 for can't tell.
"""
import argparse
import collections
import json
import os
import signal
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAM = os.path.join(HERE, 'powertest.py')
SECONDS = 8  # with the calls of git and gh before it, it stays under the guard's 20
JOBS = ('build', 'fix')  # the jobs that need a list; every other starts freely
HOW_OFF = 'If Power Test itself is broken, the owner can turn it off: they type /powertest off'
ELSEWHERE = ('GH_REPO', 'GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE')  # would turn its questions to another repo

# code 0: nothing missing, 1: refused, 2: can't tell. `words`: one line that starts with "Power Test: ", or empty. `mark`: what is
# said of a change that goes in without a list ("without Power Test"), else empty.
Answer = collections.namedtuple('Answer', 'code words mark')


def said(words):
    words = ' '.join(words.split())
    return words if words.startswith('Power Test: ') else f'Power Test: {words}'


def cannot_tell(why):
    return Answer(2, said(f"can't tell, so it is refused: {why}. {HOW_OFF}"), '')


def ask(question):
    """powertest.py's answer. Anything but a whole answer in time is "can't tell"."""
    env = {k: v for k, v in os.environ.items() if k not in ELSEWHERE}
    try:
        asked = subprocess.Popen([sys.executable, '-I', PROGRAM, 'gate', json.dumps(question)], cwd=HERE, env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors='replace', start_new_session=True)
    except (OSError, ValueError) as e:
        return cannot_tell(f'powertest.py does not start ({e})')
    try:
        out, errors = asked.communicate(timeout=SECONDS)
    except subprocess.TimeoutExpired:
        return cannot_tell(f'powertest.py gave no answer in {SECONDS} seconds')
    finally:  # what it started too, also when the guard's own clock ends this
        try:
            os.killpg(asked.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        asked.wait()
        asked.stdout.close()
        asked.stderr.close()
    try:
        got = json.loads(out.strip().splitlines()[-1])
        code, words, mark = got['code'], got['words'], got['mark']
        if asked.returncode or type(code) is not int or code not in (0, 1, 2) or not isinstance(words, str) or not isinstance(mark, str):
            raise ValueError
    except (ValueError, KeyError, TypeError, IndexError):
        last = (errors.strip().splitlines() or ['it gave no answer'])[-1]
        return cannot_tell(f'powertest.py is broken ({last[:200]})')
    if code == 2:
        return cannot_tell(words.strip().removeprefix('Power Test: ').rstrip('.') or 'powertest.py does not say why')
    if code:
        return Answer(code, said(words or 'something is missing, and powertest.py does not say what'), mark.strip())
    return Answer(0, ' '.join(words.split()), mark.strip())  # what the page still lacks: said, and refuses nothing


def start(job, ticket, cwd, repairs=''):
    """Whether an agent may start on `job` in the folder `cwd`."""
    if job not in JOBS:
        return Answer(0, '', '')
    if not ticket:
        return Answer(1, said(f'a {job} needs its ticket number given outright, with --ticket <n>; it is never guessed from the prompt'), '')
    try:
        done = subprocess.run(['git', '-C', cwd, 'symbolic-ref', '--short', 'HEAD'], capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
        branch = done.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        branch = ''
    if not branch:
        return cannot_tell(f'{cwd} is on no branch, and the list is kept by ticket and branch')
    return ask({'stage': 'start', 'job': job, 'ticket': ticket, 'branch': branch, 'repairs': os.path.abspath(os.path.expanduser(repairs)) if repairs else ''})


def pull_request(pr, sha=''):
    """Whether pull request `pr` may be called ready, or merged, at `sha` (empty: its newest commit)."""
    return ask({'stage': 'pr', 'pr': int(pr), 'sha': sha or ''})


def main(argv=None):
    ap = argparse.ArgumentParser(prog='powergate.py', description=__doc__.splitlines()[0])
    ap.add_argument('stage', choices=['start'])
    ap.add_argument('--job', required=True)
    ap.add_argument('--cwd', required=True)
    ap.add_argument('--ticket', type=int)
    ap.add_argument('--repairs', default='')
    a = ap.parse_args(argv)
    answer = start(a.job, a.ticket, a.cwd, a.repairs)
    print(answer.words)
    return answer.code


if __name__ == '__main__':
    sys.exit(main())
