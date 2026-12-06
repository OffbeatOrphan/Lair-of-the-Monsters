"""kf-wait-agent (#607): wait on a herdr agent until there is an answer, checked here and not taken from its word DONE.

    kf-wait-agent <agent> [report] [max-hours] [--part "To install"]...   wait (a background Bash), then print the answer
    kf-wait-agent <agent> [report] --now                                  one look, no waiting
    kf-wait-agent --check     a builder, in its worktree before it writes DONE: is this commit pushed, clean and tested?

The first line is what a lead may tell the owner; the report follows. The report defaults to the agent's kf-agent record.

    exit 0  FINISHED AND CHECKED
    exit 3  SAYS FINISHED, BUT SOMETHING IS MISSING   and what; a report left without its DONE line too
    exit 4  STOPPED           an error or usage limit, its pane gone, at a question, or BLOCKED in its report
    exit 5  QUIET TOO LONG    nothing for IDLE_LIMIT, or for BUSY_LIMIT while it works or its command runs
    exit 1  STILL WORKING     (--now, or the hours ran out)

A builder (its DONE names a commit, or its branch has work from after its start): the commit is the branch's newest on
GitHub, its worktree is clean, and `npm run check` and `npm run test:a4` passed on that very commit with nothing
uncommitted and no other recorded test left red. The runs are kf-suite-lock's record (suite-runs.log), never the report.
Any report: no placeholder, and every part its brief lists as a line "- `## Part`" or the lead names with --part.
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import kf_agent_record  # noqa: E402
import kf_state  # noqa: E402

FINISHED, WORKING, MISSING, STOPPED, QUIET = 0, 1, 3, 4, 5
WORDS = {FINISHED: 'FINISHED AND CHECKED', WORKING: 'STILL WORKING', STOPPED: 'STOPPED', QUIET: 'QUIET TOO LONG',
         MISSING: 'SAYS FINISHED, BUT SOMETHING IS MISSING'}
IDLE_LIMIT = 10 * 60
BUSY_LIMIT = 60 * 60
SETTLE = 5 * 60  # after its DONE an agent may write its last message this long
UNCHANGED = 2 * 60  # a report without a DONE line counts as left behind once unchanged this long
POLL = float(os.environ.get('KF_WAIT_POLL', 15))  # an answer counts once two looks this far apart agree
RUNS = os.path.expanduser('~/.local/share/kf-run/suite-runs.log')
REQUIRED = ('check', 'test:a4')  # rules.md, "The test commands"; which integration suites fit stays by hand
CLAIM = re.compile(r'^[`*]*((DONE|BLOCKED)(?=[ :`*]|$).*?)[`*]*\s*$', re.M)
NAMED = re.compile(r'DONE:?\s+`?([\w./-]+)`?\s+`?([0-9a-f]{7,40})\b')
PLACEHOLDER = re.compile(r'\b(TBD|TODO|FIXME|PLACEHOLDER)\b|<(sha|branch|result)>|\((pending|still running)\)')
TEST = re.compile(r'npm run ((?:check|test)(?::[\w-]+)?)(?![\w:-])((?: +-- +[\w -]+)?)')


def read(path):
    try:
        with open(os.path.expanduser(path), errors='replace') as f:
            return f.read()
    except (OSError, TypeError):
        return ''


def mins(seconds):
    return f'{int(seconds // 60)} min'


# --- the agent: herdr, its transcript, its processes

def herdr_agent(name):
    """What herdr knows of the agent; None when it knows no such agent. Another failure of herdr's raises."""
    done = subprocess.run(['herdr', 'agent', 'get', name], capture_output=True, text=True, timeout=30)
    if done.returncode == 0:
        return json.loads(done.stdout)['result']['agent']
    if 'agent_not_found' in done.stdout + done.stderr:
        return None
    raise OSError((done.stderr or done.stdout).strip()[:200] or 'herdr agent get failed')


def typed(entry):
    """The text of a prompt typed to the agent, or None (a tool's result, a notification, Claude Code's own lines)."""
    if entry.get('type') != 'user' or entry.get('isMeta') or entry.get('isSidechain') or entry.get('isCompactSummary'):
        return None
    text = (entry.get('message') or {}).get('content')
    if isinstance(text, list):
        text = ' '.join(p.get('text', '') for p in text if p.get('type') == 'text')
    return text if text and not text.startswith('<') else None


def entries(lines):
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get('type') in ('user', 'assistant') and entry.get('timestamp'):
            yield entry, datetime.fromisoformat(entry['timestamp'].replace('Z', '+00:00')).timestamp()


def transcript(sid):
    """{'first': its first prompt, 'prompted': time of its last, 'active': time of its last message (its subagents'
    too), 'error': the API error it ended on}."""
    got = {'first': '', 'prompted': 0, 'active': 0, 'error': None}
    paths = glob.glob(os.path.expanduser(f'~/.claude/projects/*/{sid}.jsonl')) if sid else []
    if not paths:
        return got
    with open(paths[0], errors='replace') as f:
        got['first'] = next((typed(entry) for entry, _ in entries(f) if typed(entry)), '')
    with open(paths[0], 'rb') as f:  # the end is enough for the rest, and this runs every POLL
        f.seek(max(0, os.path.getsize(paths[0]) - 4_000_000))
        tail = f.read().decode(errors='replace').splitlines()
    for entry, at in entries(tail):
        got['active'] = at
        if typed(entry):
            got['prompted'] = at
        failed = entry.get('isApiErrorMessage')
        got['error'] = ' '.join(p.get('text', '') for p in entry['message']['content']) if failed else None
    for sub in glob.glob(f'{paths[0][:-len(".jsonl")]}/subagents/**/*.jsonl', recursive=True):
        got['active'] = max(got['active'], os.path.getmtime(sub))
    return got


def background(sid):
    """(is a command the session started running, the test runs among them): Claude Code gives each its session id."""
    running, tests = False, set()
    for pid in filter(str.isdigit, os.listdir('/proc') if sid else []):
        try:
            with open(f'/proc/{pid}/environ', 'rb') as f:
                if f'CLAUDE_CODE_SESSION_ID={sid}'.encode() not in f.read().split(b'\0'):
                    continue
            argv = read(f'/proc/{pid}/cmdline').split('\0')
        except OSError:
            continue
        running = True
        if os.path.basename((argv + ['', ''])[1]) == 'kf-suite-lock':
            tests.add(' '.join(argv[2:]).strip())
    return running, sorted(tests)


# --- the work: git and the recorded test runs

def git(cwd, *argv):
    """(it worked, its output or error)"""
    try:
        done = subprocess.run(['git', '-C', cwd, *argv], capture_output=True, text=True, timeout=60,
                              env=dict(os.environ, GIT_TERMINAL_PROMPT='0'))
    except (OSError, subprocess.TimeoutExpired) as ex:
        return False, str(ex)
    return done.returncode == 0, (done.stdout if done.returncode == 0 else done.stderr).rstrip()


def results(sha):
    """{'check': 'passed' | 'failed' | 'hidden' | 'dirty', ...}: how each test last ended on a commit."""
    got = {}
    for row in (line.split('\t') for line in read(RUNS).splitlines()):
        if len(row) < 12 or not row[11].startswith(sha):
            continue
        # Redirects and ( ... ) groups say nothing about the result.
        command = re.sub(r'&>>?\s*\S+|\d*>>?\s*(&\d|\S+)|\([^()]*\)', '', row[9])
        if re.search(r'\bcd ', command):
            continue
        for m in TEST.finditer(command):
            test = ' '.join((m[1] + m[2]).split())
            if row[11] != sha:
                got.setdefault(test, 'dirty')
            elif '||' in command or re.search(r';|(?<!&)&(?!&)', command[m.end():]):
                got[test] = got[test] if got.get(test) in ('passed', 'failed') else 'hidden'
            elif row[4] != '0':
                got[test] = 'failed'
            else:
                got[test] = 'passed'
                for other in got:  # a pass of the whole covers its parts
                    if other.startswith(test + ' ') or test == 'check' and re.match(r'check:|test:unit', other):
                        got[other] = 'passed'
    return got


def work_missing(cwd, branch, sha):
    """What keeps the commit `sha` of `branch` from being finished work: a list of lines, empty when nothing does."""
    ok, full = git(cwd, 'rev-parse', '--verify', '--quiet', f'{sha}^{{commit}}')
    if not ok:
        return [f'there is no commit {sha} in {cwd}']
    short, out = full[:7], []
    ok, said = git(cwd, 'ls-remote', 'origin', f'refs/heads/{branch}')
    if not ok:
        out.append(f'could not ask GitHub where {branch} is ({said.splitlines()[0] if said else "no answer"})')
    elif not said:
        out.append(f'{branch} is not on GitHub')
    elif said.split()[0] != full:
        out.append(f"GitHub's {branch} is at {said[:7]}, not {short}")

    trees = [t.splitlines() for t in git(cwd, 'worktree', 'list', '--porcelain')[1].split('\n\n')]
    tree = next((t for t in trees if f'branch refs/heads/{branch}' in t), None)
    if not tree:
        out.append(f'no worktree has {branch} checked out, so uncommitted work cannot be ruled out')
    else:
        where = tree[0][len('worktree '):]
        if f'HEAD {full}' not in tree:
            out.append(f'{where} is at another commit than {short}')
        ok, changed = git(where, 'status', '--porcelain')
        files = [line[3:] for line in changed.splitlines()]
        if not ok:
            out.append(f'could not read {where}: {changed}')
        elif files:
            out.append('not committed: ' + ', '.join(files[:3]) + (f' and {len(files) - 3} more' if files[3:] else ''))

    ok, package = git(cwd, 'show', f'{full}:package.json')
    scripts = json.loads(package).get('scripts', {}) if ok else {}
    got = results(full)
    say = {None: 'no recorded run of npm run {} on {}', 'dirty': 'npm run {} ran only with uncommitted changes on {}',
           'hidden': "npm run {}'s result is hidden by what follows it on its command line ({})",
           'failed': 'npm run {} failed on {} and has not passed since'}
    for test in [t for t in REQUIRED if t in scripts] + sorted(t for t in got if t not in REQUIRED and got[t] == 'failed'):
        if got.get(test) != 'passed':
            out.append(say[got.get(test)].format(test, short))
    return out


def built(cwd, started):
    """(branch, commit) when the agent's folder is on a branch of its own with work from after `started`; else None."""
    ok, branch = git(cwd, 'symbolic-ref', '--short', 'HEAD')
    if not ok or branch in ('main', 'master'):
        return None
    ok, head = git(cwd, 'log', '-1', '--format=%ct %H')
    if ok and (int(head.split()[0]) >= started or git(cwd, 'status', '--porcelain', '--untracked-files=no')[1]):
        return branch, head.split()[1]
    return None


# --- the report

def parts_of(prompt):
    """The parts an agent's brief (its prompt, and the briefs that names) lists for its report: "- `## Part`" lines."""
    briefs = [p for p in re.findall(r'~?/[^\s`\'"()]+\.md', prompt) if re.search('brief|prompt', os.path.basename(p))]
    text = '\n'.join([prompt, *map(read, briefs)])
    return re.findall(r'^\s*(?:[-*]|\d+\.)\s+`##+ ([^`<]+)`', text, re.M)


def report_missing(text, parts):
    heads = [h.lower() for h in re.findall(r'^#+ +(.*)', text, re.M)]
    out = [f'its report has no part "{p}"' for p in parts if not any(h.startswith(p.strip().lower()) for h in heads)]
    for line in text.splitlines():
        if PLACEHOLDER.search(re.sub(r'`[^`]*`|"[^"]*"', '', line)):
            out.append(f'its report has a placeholder: {line.strip()[:100]}')
    return out


# --- the answer

def look(name, report, parts, since):
    """One look: (answer, its reasons). `since` is when the waiting began, for an agent that has said nothing yet."""
    record = kf_agent_record.read(kf_state.NOTES, name) or {}
    try:
        agent = herdr_agent(name)
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as ex:
        return STOPPED, [f'cannot tell: herdr does not answer ({ex})']
    status = (agent or {}).get('agent_status')
    sid = ((agent or {}).get('agent_session') or {}).get('value')
    talk, now = transcript(sid), time.time()
    running, tests = background(sid)
    cwd = record.get('cwd') or (agent or {}).get('cwd') or ''
    started = datetime.fromisoformat(record['started'].replace('Z', '+00:00')).timestamp() if record.get('started') else now

    text = read(report)
    written = os.path.getmtime(report) if text else 0
    stale = written < talk['prompted']  # it answers an earlier prompt
    claims = [m[1] for m in CLAIM.finditer(text)]
    claim = claims[-1] if claims else ''
    busy = ['it is still working'] if status == 'working' else []
    busy += [f'its own test run is still going: {t}' for t in tests]
    doing = busy or (['its turn ended, but a command it started in the background is still running'] if running else [])

    def missing():
        named = NAMED.match(claim)
        here = os.path.isdir(cwd)  # its worktree may be removed already; a named commit is then looked up in this repo
        work = named.groups() if named else built(cwd, started) if here else None
        out = [] if claim else ['its report has no DONE line']
        out += report_missing(text, parts + parts_of(talk['first']))
        if stale:
            out.append(f'its report is older than its last prompt ({datetime.fromtimestamp(talk["prompted"]):%H:%M})')
        if work and claim and not named:
            out.append('its DONE line names no commit')
        return out + (work_missing(cwd if here else kf_state.REPO_DIR, *work) if work else []), work

    if claim and not (busy and (stale or now - written < SETTLE)):
        if claim.startswith('BLOCKED'):
            return STOPPED, [claim]
        out, work = missing()
        if busy or out:
            return MISSING, busy + out
        return FINISHED, [f'{work[0]} {work[1][:7]} is on GitHub, nothing is left uncommitted, and its tests passed on it'
                          if work else 'its report is whole']
    quiet = now - max(talk['active'] or since, 0 if stale else written)
    last = f'last sign of life {mins(quiet)} ago'
    if not agent:
        return STOPPED, ['its pane is gone and its report has no DONE line']
    if status == 'blocked':
        return STOPPED, ['it is waiting at a question in its pane']
    if talk['error'] and status != 'working':
        return STOPPED, [f'{talk["error"]} ({mins(now - talk["active"])} ago)']
    if text and not stale and not doing and not claim and now - written >= UNCHANGED:
        return MISSING, missing()[0]
    if quiet >= (BUSY_LIMIT if doing else IDLE_LIMIT):
        return QUIET, [last, *(doing or ['idle, nothing running in the background, no finished report'])]
    return WORKING, [last, *([f'test run: {t}' for t in tests] or doing or ['between turns'])]


def show(name, answer, reasons, report=None):
    print(f'{WORDS[answer]}: {name}: ' + '; '.join(reasons))
    if report and answer != WORKING and read(report):
        print(f'\n--- {report}\n{read(report)}')
    return answer


def check():
    """--check: this worktree's branch and commit, as a lead's wait will judge them."""
    ok, branch = git('.', 'symbolic-ref', '--short', 'HEAD')
    if not ok:
        return show('this worktree', MISSING, ['no branch is checked out here'])
    sha = git('.', 'rev-parse', 'HEAD')[1]
    out = work_missing('.', branch, sha)
    if out:
        return show(branch, MISSING, out)
    print(f'DONE {branch} {sha}')
    return FINISHED


def main(argv=None):
    ap = argparse.ArgumentParser(prog='kf-wait-agent', description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('agent', nargs='?')
    ap.add_argument('report', nargs='?')
    ap.add_argument('hours', nargs='?', type=float, default=4)
    ap.add_argument('--now', action='store_true')
    ap.add_argument('--part', action='append', default=[])
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args(argv)
    if a.check:
        return check()
    if not a.agent:
        ap.error('name the agent')
    report = os.path.expanduser(a.report or (kf_agent_record.read(kf_state.NOTES, a.agent) or {}).get('report') or '')
    since, before = time.time(), None
    while True:
        answer, reasons = look(a.agent, report, a.part, since)
        seen = answer, os.path.getmtime(report) if os.path.exists(report) else 0
        if a.now or answer != WORKING and seen == before:
            break
        if answer == WORKING and time.time() - since >= a.hours * 3600:
            reasons.append(f'waited {a.hours:g} h')
            break
        before = seen
        time.sleep(POLL)
    return show(a.agent, answer, reasons, report)


if __name__ == '__main__':
    sys.exit(main())
