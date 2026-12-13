"""kf-wait-agent (#607): wait on a herdr agent until there is an answer, checked here and not taken from its word DONE.

    kf-wait-agent <agent> [report] [max-hours] [--part "To install"]...   wait (a background Bash), then print the answer
    kf-wait-agent <agent> [report] --now                                  one look, no waiting
    kf-wait-agent <agent> [report] --full                                 the whole report, not only its summary
    kf-wait-agent --check     a builder, in its worktree before it writes DONE: is this commit pushed, clean and tested?

The first line is what a lead may tell the owner. The report's path, summary and last line follow (#668): a report opens
with a summary of at most SUMMARY_LINES lines, above its first "##" heading or under "## Summary". One without it is cut,
and said to be. What it has for the owner (for_owner) is printed whole, never cut: the lead tells them, and kf-close-panes
(#674) sees in the lead's transcript that it was given. The report defaults to the agent's kf-agent record.

    exit 0  FINISHED AND CHECKED                      and what there was nothing to check
    exit 3  SAYS FINISHED, BUT SOMETHING IS MISSING   and what; a report left without its DONE line too
    exit 4  STOPPED           an error or usage limit, its pane gone, at a question, BLOCKED in its report, or "cannot tell"
    exit 5  QUIET TOO LONG    nothing for IDLE_LIMIT, or for BUSY_LIMIT while it works or its command runs
    exit 1  STILL WORKING     (--now, or the hours ran out)

What an agent says of itself is its report's last line (kf_agent_record.says), and only when the report is newer than the
agent's last prompt.
- DONE <branch> <sha>: the commit is the branch's newest on GitHub, its worktree is clean, and its tests did not fail. While
  the repo is public they are GitHub's on that very commit (#878, github_tests): failed, or no pull request to main that has it
  tested, is missing; still running is fine, and said. While it is private they are the runs here: `npm run check` and
  `npm run test:a4` passed on that commit, with no other test left red. Those runs are kf-suite-lock's record
  (suite-runs.log); one counts as a pass only when the test is alone on its line (PLAIN). Once it is merged on GitHub (into
  main or a spec's integration branch) its branch and worktree may be gone, and in main its tests are GitHub's (#651).
- DONE <name>: enough only when its brief asks for no commit, or with --review.
- Any report: no placeholder, and every part its brief lists as a line "- `## Part`" or the lead names with --part.
Its brief is its prompts since the last one with a "Report:" (else all), each with the first .md file it names and any
other called *brief* or *prompt*. That no commit is asked for is believed only from a prompt or a file so called.
"""
import argparse
import collections
import functools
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
import prwatch  # noqa: E402
import testguard  # noqa: E402

FINISHED, WORKING, MISSING, STOPPED, QUIET = 0, 1, 3, 4, 5
WORDS = {FINISHED: 'FINISHED AND CHECKED', WORKING: 'STILL WORKING', STOPPED: 'STOPPED', QUIET: 'QUIET TOO LONG',
         MISSING: 'SAYS FINISHED, BUT SOMETHING IS MISSING'}
IDLE_LIMIT = 10 * 60
BUSY_LIMIT = 60 * 60
SETTLE = 5 * 60  # after its DONE an agent may write its last message this long
UNCHANGED = 2 * 60  # a report without a DONE line counts as left behind once unchanged this long
POLL = float(os.environ.get('KF_WAIT_POLL', 15))  # an answer counts once two looks this far apart agree
RUNS = os.path.expanduser('~/.local/share/kf-run/suite-runs.log')
SUMMARY_LINES = 15  # the owner, 2026-12-06 (#664); blank lines and headings are not counted
SUMMARY_CHARS = 3000  # a line can be a whole paragraph: about 1,200 tokens at most
REQUIRED = ('check', 'test:a4')  # while the repo is private (rules.md, "The test commands"); which suites fit stays by hand
CLASH_WAIT = 3  # seconds between looks while GitHub works out whether a pull request clashes
STILL_TESTED = "GitHub's tests still run on it"
PLACEHOLDER = re.compile(r'\b(TBD|TODO|FIXME|PLACEHOLDER)\b|<(sha|branch|result)>|\((pending|still running)\)'
                         r'|: *([Pp]ending|([Ss]till )?[Rr]unning)\W*$')
FIELDS = ('start', 'slot', 'waited', 'took', 'code', 'busy', 'memory', 'oom', 'folder', 'command', 'peak', 'where',
          'commit')  # a run; `where` (local or remote, #773; read: a kept pass of the same files, #793) is missing in a line
          # from before it was recorded
TEST = re.compile(r'npm run(?: +-\S+)* +((?:check|test)(?::[\w-]+)?)(?![\w:-])(?: +-- +([^;&|<>()]+))?')  # any mention
REDIRECT = re.compile(r'((?<!\S)\d|&)?>>? *(&\d|[^\s;&|<>()]+)')
PLAIN = re.compile(r'npm run (check|test)(:[\w-]+)?( +-- +[\w-]+( +[\w-]+)*)?'  # the test, its suites,
                   r'( *(2>&1|(\d|&)?>>? *[\w./~-]+))*'  # redirects,
                   r'( *\| *(tail|head|grep|tee|cat)( [^;&|<>()`$]*)?)* *')  # and pipes that only show its output
RUNS_A_TEST = re.compile(r'\bnpm (run (test|check)|test\b)|\brun-ci\.sh|--test\b|\bunittest\b|\bpytest\b')
ASKS_COMMIT = re.compile(r'\bDONE +\S+ +`?<')  # how a brief asks the report to end: `DONE <branch> <sha>`,
ASKS_NONE = re.compile(r'[`"\']DONE +[^\s`"\']+[`"\']')  # or `DONE review-spec`
ENDS_NONE = re.compile(r'(?:last line is|[Ee]nd with) ' + ASKS_NONE.pattern)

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
    """The text of a prompt given to the agent, or None (a tool's result, a notification, Claude Code's own lines)."""
    if entry.get('isMeta') or entry.get('isSidechain') or entry.get('isCompactSummary'):
        return None
    given = entry.get('attachment') or {}  # typed while it worked
    text = given.get('prompt') if given.get('type') == 'queued_command' else \
        (entry.get('message') or {}).get('content') if entry.get('type') == 'user' else None
    if isinstance(text, list):
        text = ' '.join(p.get('text', '') for p in text if p.get('type') == 'text')
    kind = (given.get('origin') or entry.get('origin') or {}).get('kind')
    own = kind in ('task-notification', 'auto-continuation') \
        or re.match(r'<(task-notification|local-command|command-name|bash-)|\[Request interrupted', text or '')
    return None if own else text or None


def transcript(sid):
    """{'prompts': those of its brief, 'prompted': time of its last prompt (0: no transcript), 'active': time of its
    last message (its subagents' too), 'error': the API error it ended on}."""
    got = {'prompts': [], 'prompted': 0, 'active': 0, 'error': None}
    for path in glob.glob(os.path.expanduser(f'~/.claude/projects/*/{sid}.jsonl')) if sid else []:
        for line in read(path).split('\n'):
            try:
                entry = json.loads(line)
                at = datetime.fromisoformat(entry['timestamp'].replace('Z', '+00:00')).timestamp()
            except (ValueError, KeyError):
                continue
            prompt = typed(entry)
            if prompt:
                got['prompted'] = at
                got['prompts'] = ([] if 'Report:' in prompt else got['prompts']) + [prompt]
            if prompt or entry.get('type') in ('user', 'assistant'):
                got['active'] = at
                got['error'] = entry['message']['content'][0]['text'] if entry.get('isApiErrorMessage') else None
        for sub in glob.glob(f'{path[:-len(".jsonl")]}/subagents/**/*.jsonl', recursive=True):
            got['active'] = max(got['active'], os.path.getmtime(sub))
    return got


Process = collections.namedtuple('Process', 'parent argv label')  # one process of a session; label: its KF_RUN_LABEL or ''


def background(sid):
    """(the commands the session started that still run, the test runs among them): Claude Code gives each process its
    session id. A test run's label (KF_RUN_LABEL: kf-merge's `merging #<pr>`) goes before it."""
    found = {}
    for pid in filter(str.isdigit, os.listdir('/proc') if sid else []):
        try:
            with open(f'/proc/{pid}/environ', 'rb') as f:
                env = f.read().split(b'\0')
            if f'CLAUDE_CODE_SESSION_ID={sid}'.encode() in env:
                variables = dict(e.split(b'=', 1) for e in env if b'=' in e)
                found[pid] = Process(parent=read(f'/proc/{pid}/stat').rsplit(')', 1)[-1].split()[1],
                                     argv=read(f'/proc/{pid}/cmdline').strip('\0').split('\0'),
                                     label=variables.get(b'KF_RUN_LABEL', b'').decode(errors='replace'))
        except (OSError, IndexError):
            continue  # it ended meanwhile

    def words(argv):  # of a Claude Code Bash call, only the command itself
        line = ' '.join(argv)
        return (line.split(" eval '", 1)[-1] if 'shell-snapshots' in line else line).replace('\n', ' ')[:80]
    parents = {p.parent for p in found.values()}
    running = sorted({words(p.argv) for pid, p in found.items() if pid not in parents})
    locked = {(f'{p.label}: ' if p.label else '') + ' '.join(p.argv[2:]) for p in found.values()
              if os.path.basename((p.argv + [''])[1]) == 'kf-suite-lock'}
    tests = locked or {words(p.argv) for p in found.values() if RUNS_A_TEST.search(' '.join(p.argv))}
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
    """{'check': 'passed' | 'failed' | 'unclear' | 'dirty', 'test:integration -- ui-setup': ...}: how each test last
    ended on a commit. A line that is not PLAIN can fail a test but not pass it."""
    got = {}
    for line in read(RUNS).splitlines():
        parts = line.split('\t')
        run = dict(zip(FIELDS, parts[:-1] if len(parts) == len(FIELDS) else parts[:-1] + ['local']), commit=parts[-1])
        if not run.get('commit', '').startswith(sha):
            continue
        for test, suites in TEST.findall(REDIRECT.sub('', run['command'])):
            for name in [f'{test} -- {suite}' for suite in re.sub('["\']', ' ', suites).split()] or [test]:
                if run['commit'] != sha:
                    got.setdefault(name, 'dirty')
                elif run['code'] not in ('0', '141'):  # 141: cut short by `| head`
                    got[name] = 'failed'
                elif run['code'] == '141' or not PLAIN.fullmatch(run['command']):
                    if got.get(name) not in ('passed', 'failed'):  # it proves nothing, so what was proved stays
                        got[name] = 'unclear'
                else:  # a pass of the whole covers its parts
                    got.update({n: 'passed' for n in [name, *got] if n == name or n.startswith(name + ' -- ')
                                or name == 'check' and re.match('check:|test:unit', n)})
    return got


def merged(cwd, branch, commit):
    """Where on GitHub, outside its own branch, a commit is merged: 'main', 'branch' (a spec's integration branch), or None
    (nowhere, or GitHub did not answer). A merge made on GitHub is fetched, moving no branch here. An integration branch takes
    work in by a merge commit (rules.md, "Merging into an integration branch"); a branch started from the commit has it in its
    own line of first parents, and is no merge."""
    ok, said = git(cwd, 'ls-remote', '--heads', 'origin')
    heads = {ref.removeprefix('refs/heads/'): sha for sha, ref in (line.split() for line in said.splitlines())} if ok else {}
    have = git(cwd, 'rev-list', '--no-walk', '--ignore-missing', *heads.values())[1].split() if heads else []
    new = [f'refs/heads/{name}' for name, sha in heads.items() if sha not in have]
    if not heads or new and not git(cwd, 'fetch', '-q', '--no-tags', '--no-write-fetch-head', '--no-auto-maintenance', '--refmap=',
                                    'origin', *new)[0]:
        return None
    main = heads.get('main')
    if main and git(cwd, 'rev-list', '--count', commit, '--not', main) == (True, '0'):
        return 'main'
    others = [sha for name, sha in heads.items() if name != branch]
    ok, said = git(cwd, 'rev-list', '--parents', '--ancestry-path', *others, f'^{commit}') if others else (False, '')
    after = {sha: first for sha, first, *_ in (line.split() for line in said.splitlines())} if ok else {}  # what holds the commit
    for at in others:
        start = at
        while at in after:
            at = after[at]
        if at not in (start, commit):
            return 'branch'
    return None


def counted(runs, gh):
    """Of a commit's check runs, the one that counts for each test: the last, but one a pull request started before one started
    by hand, which tests the branch without main. Runs of one workflow run are the same job run again. What started a run is
    asked only of a test with several; when GitHub does not say it, a failed run counts."""
    tests, started_by = {}, {}

    def started(run):
        return run['started_at'] or '', run['id']
    for run in runs:
        tests.setdefault(run['name'], []).append(run)
    out = []
    for same in tests.values():
        by_workflow = {(re.search(r'/actions/runs/(\d+)', run.get('details_url') or '') or [None, None])[1]: run
                       for run in sorted(same, key=started)}
        if len(by_workflow) > 1:
            for at in by_workflow:
                if at not in started_by:
                    try:
                        started_by[at] = json.loads(gh(['api', f'repos/{{owner}}/{{repo}}/actions/runs/{at}']))['event'] if at else None
                    except (prwatch.GhError, ValueError, KeyError, TypeError):
                        started_by[at] = None
            failed = [run for run in by_workflow.values() if prwatch.outcome(run) == 'failed']
            asked_for = [run for at, run in by_workflow.items() if started_by[at] == 'pull_request']
            same = failed if failed and None in [started_by[at] for at in by_workflow] else asked_for or same
        out.append(max(same, key=started))
    return out


def github_tests(cwd, branch, commit):
    """GitHub's tests on `commit`, which it runs for a pull request to main: (what is missing, a list of lines; STILL_TESTED and
    how far they are while they run, else ''). They are read by the commit, so they count too once its pull request is closed or
    has moved on; which run of a test counts: `counted`."""
    short, gh = commit[:7], functools.partial(prwatch.gh, cwd=cwd)
    try:
        runs = json.loads(gh(['api', f'repos/{{owner}}/{{repo}}/commits/{commit}/check-runs?per_page=100']))['check_runs']
        last = counted(runs, gh)
        verdict, _, never = prwatch.judge({'baseRefName': 'main', 'statusCheckRollup': last}, {prwatch.PRIVATE: False}, gh)
        if verdict[0] == 'red':
            return [f"its tests failed on GitHub on {short}: {', '.join(verdict[1])}"], ''
        if verdict[0] == 'green':
            return [], ''
        unsaid = ''
        if never or not last:  # tests not started: they will only for an open pull request
            for left in (2, 1, 0):  # GitHub works out a clash once asked, in some seconds
                prs = json.loads(gh(['pr', 'list', '--head', branch, '--base', 'main', '--state', 'open', '--json', 'number,headRefOid,mergeable']))
                if not left or not prs or prs[0]['mergeable'] != 'UNKNOWN':
                    break
                time.sleep(min(POLL, CLASH_WAIT))
            if not prs:
                return [f'no pull request to main has {short}, so GitHub does not test it: open a draft one '
                        '(`gh pr create --draft --base main`)'], ''
            pr = prs[0]
            if pr['headRefOid'] != commit:
                return [f"PR #{pr['number']} is at {pr['headRefOid'][:7]} on GitHub, not {short} (just pushed? look again in a moment)"], ''
            if pr['mergeable'] == 'CONFLICTING':
                return [f"PR #{pr['number']} clashes with main, so GitHub does not test {short}: merge main in and push"], ''
            if pr['mergeable'] == 'UNKNOWN':
                unsaid = f"; GitHub has not said yet whether PR #{pr['number']} clashes with main, and tests none that does"
        done = f'{verdict[2] - verdict[1]} of {verdict[2]} passed, none failed' if last else 'none has started yet'
        return [], f'{STILL_TESTED} ({done}{unsaid})'
    except (prwatch.GhError, ValueError, KeyError, TypeError) as ex:
        return [f"could not ask GitHub whether its tests passed on {short} ({(str(ex).splitlines() or ['no answer'])[0]})"], ''


def work_missing(cwd, branch, sha):
    """(what keeps the commit `sha` of `branch` from being finished work: a list of lines, empty when nothing does; whether
    it counts only because it is merged; what to say of GitHub's tests while they run, else ''). Merged work needs its branch
    and worktree no more (#651), and what is in main was tested on GitHub before it merged."""
    gone = not os.path.isdir(cwd)
    if gone:
        cwd, folder = kf_state.REPO_DIR, cwd
    ok, full = git(cwd, 'rev-parse', '--verify', '--quiet', f'{sha}^{{commit}}')
    where = functools.cache(lambda commit: merged(cwd, branch, commit))  # asks GitHub: only when something is missing
    if gone and not (ok and where(full)):
        return [f'{folder} is gone, so its work could not be checked'], False, ''
    if not ok:
        return [f'there is no commit {sha} in {cwd}'], False, ''
    short, out = full[:7], []
    ok, said = git(cwd, 'ls-remote', 'origin', f'refs/heads/{branch}')
    if not ok:
        out.append(f'could not ask GitHub where {branch} is ({said.splitlines()[0] if said else "no answer"})')
    elif not said:
        if not where(full):
            out.append(f'{branch} is not on GitHub')
    elif said.split()[0] != full and not (where(full) and where(said.split()[0])):
        out.append(f"GitHub's {branch} is at {said[:7]}, not {short}")

    trees = [t.splitlines() for t in git(cwd, 'worktree', 'list', '--porcelain')[1].split('\n\n')]
    tree = next((t for t in trees if f'branch refs/heads/{branch}' in t and os.path.isdir(t[0][len('worktree '):])), None)
    if not tree:
        if not where(full):
            out.append(f'no worktree has {branch} checked out, so uncommitted work cannot be ruled out')
    else:
        place = tree[0][len('worktree '):]
        head = next((line[len('HEAD '):] for line in tree if line.startswith('HEAD ')), '')
        if head != full and not (where(full) and where(head)):
            out.append(f'{place} is at another commit than {short}')
        ok, changed = git(place, '--no-optional-locks', 'status', '--porcelain')
        files = [line[3:] for line in changed.splitlines()]
        if not ok:
            out.append(f'could not read {place}: {changed}')
        elif files:
            out.append('not committed: ' + ', '.join(files[:3]) + (f' and {len(files) - 3} more' if files[3:] else ''))

    ok, package = git(cwd, 'show', f'{full}:package.json')
    try:
        scripts = json.loads(package).get('scripts', {}) if ok else {}
    except ValueError:
        return [*out, f'package.json cannot be read at {short}, so its tests are unknown'], False, ''
    private, running = testguard.private(now=True) if set(REQUIRED) & set(scripts) else True, ''
    if private:
        tests = runs_missing(full, scripts)
    elif private is None:
        tests = [f'could not ask GitHub whether its tests passed on {short} (it did not say whether the repo is private)']
    else:
        tests, running = github_tests(cwd, branch, full)
    out += tests if tests and where(full) != 'main' else []
    return out, not out and where.cache_info().currsize > 0, running  # it was asked: something would have been missing


def runs_missing(commit, scripts):
    """What the runs recorded here leave missing on `commit`, whose package.json has these `scripts`."""
    got, short = results(commit), commit[:7]
    say = {None: 'no recorded run of npm run {} on {}', 'dirty': 'npm run {} ran only with uncommitted changes on {}',
           'unclear': 'cannot tell whether npm run {} passed on {}: run it again alone on its line',
           'failed': 'npm run {} failed on {} and has not passed since'}
    others = sorted(t for t in got if t not in REQUIRED and got[t] in ('failed', 'unclear'))
    return [say[got.get(t)].format(t, short) for t in [t for t in REQUIRED if t in scripts] + others if got.get(t) != 'passed']


# --- the report

def asked(prompts):
    """(the parts a brief lists for the report, whether it asks for a commit: True, False, or None when it does not say
    how the report ends)"""
    own = text = '\n'.join(prompts)
    for prompt in prompts:
        for i, path in enumerate(re.findall(r'~?/[^\s`\'"()]+\.md', re.sub(r'Report: *\S+', '', prompt))):
            brief = re.search('brief|prompt', os.path.basename(path))
            text += '\n' + read(path) if brief or i == 0 else ''
            own += '\n' + read(path) if brief else ''  # another file may quote another agent's DONE line
    commit = True if ASKS_COMMIT.search(text) else False if ASKS_NONE.search(own) else None
    if prompts and ENDS_NONE.search(prompts[0]) and not ASKS_COMMIT.search(prompts[0]):
        commit = False  # a reviewer's prompt may name the builder's brief
    return re.findall(r'^\s*(?:[-*]|\d+\.)\s+`##+ ([^`<]+)`', text, re.M), commit


def report_missing(text, parts):
    heads = [h.lower() for h in re.findall(r'^#+ +(.*)', text, re.M)]
    out = [f'its report has no part "{p}"' for p in parts if not any(h.startswith(p.strip().lower()) for h in heads)]
    for line in text.splitlines():
        if PLACEHOLDER.search(re.sub(r'`[^`]*`|"[^"]*"', '', line)):
            out.append(f'its report has a placeholder: {line.strip()[:100]}')
    return out


def cut(text):
    """The text's first SUMMARY_LINES lines, SUMMARY_CHARS characters at most."""
    kept, count = [], 0
    for line in text.strip().splitlines():
        count += bool(line.strip()) and not line.startswith('#')
        if count > SUMMARY_LINES:
            break
        kept.append(line)
    return '\n'.join(kept)[:SUMMARY_CHARS].strip()


def in_short(text):
    """What a lead reads of a report: (its summary, its last line or its BLOCKED question with the choices, whether it has
    no short summary and is cut instead)."""
    text = text.strip()
    says = kf_agent_record.says(text)
    end = text.rfind(says[1]) if says and says[0] == 'BLOCKED' else text.rfind('\n') + 1
    body, last = text[:end].strip(), cut(text[end:])
    if cut(body) == body:
        return body, last, False
    top = re.match(r'(?:# .*\n\s*)?(?:##+ *(?:Summary|In short)\b.*\n)?((?:(?!##).*(?:\n|\Z))*)', body, re.I)
    short = top[0].strip()
    if top[1].strip() and cut(short) == short:
        return short, last, False
    return cut(body), last, True


def for_owner(text):
    """What a report has for the owner: each part under a heading that says "for the owner" and each paragraph that starts
    with a bold one; '' when there is none, or it says "nothing"."""
    says = kf_agent_record.says(text)
    rows = (text[:text.rfind(says[1] if says[0] == 'BLOCKED' else 'DONE')] if says else text).splitlines()
    parts, level, fence = [], None, False
    for row in rows:
        fence ^= row.lstrip().startswith('```')
        head = None if fence else re.match(r'(#+) +(.*)', row)
        if head and (not level or len(head[1]) <= level):
            level = len(head[1]) if re.search(r'\bfor the owner\b', head[2], re.I) else None
            parts += [[]] if level else []
        elif level:
            parts[-1].append(row)
    bold = re.findall(r'^[-* ]*\*\*For the owner\b.*(?:\n(?!\s*$|#).+)*', re.sub(r'^```.*?^```', '', '\n'.join(rows), flags=re.M | re.S), re.M | re.I)
    parts = ['\n'.join(p).strip() for p in parts]
    parts += [b for b in bold if not any(b in p for p in parts)]
    return '\n\n'.join(p for p in parts if not re.fullmatch(r'(\W*\**for the owner\W*)?\W*((nothing|none|n/a)\b[^.,;:?!\n]{0,40})?\W*', p, re.I))


# --- the answer

def look(name, report, parts, review, since, known):
    """One look: (answer, its reasons). `since` is when the waiting began, for an agent that has said nothing yet;
    `known` keeps the agent's session and folder for when its pane closes during the wait."""
    agent = herdr_agent(name)
    if agent:
        known.update(sid=(agent.get('agent_session') or {}).get('value'), cwd=agent.get('cwd'))
    record = kf_agent_record.read(kf_state.NOTES, name) or {}
    known.setdefault('sid', record.get('session'))  # kept when kf-close-panes closed its pane
    status = (agent or {}).get('agent_status')
    talk, now = transcript(known.get('sid')), time.time()
    running, tests = background(known.get('sid'))
    cwd = record.get('cwd') or known.get('cwd') or kf_state.REPO_DIR

    text = read(report)
    written = os.path.getmtime(report) if text else 0
    stale = bool(text) and written < talk['prompted']  # it answers an earlier prompt, so it says nothing of this one
    says = None if stale else kf_agent_record.says(text)
    busy = ['it is still working'] if status == 'working' else []
    busy += [f'its own test run is still going: {t}' for t in tests]
    left = [f'a command it started is still running: {c}' for c in running if not tests]

    if says and says[0] == 'BLOCKED' and not (busy and now - written < SETTLE):
        return STOPPED, [says[1]]
    if says and not (busy and now - written < SETTLE):
        listed, commit = asked(talk['prompts'])
        out = busy + report_missing(text, parts + listed)
        if not talk['prompted']:
            out.append('no transcript of it is at hand (its pane is gone?), so I cannot tell whether its report answers its '
                       'last prompt')
        is_merged, running_there = False, ''
        if says[2]:
            missing, is_merged, running_there = work_missing(cwd, *says[1:])
            out += missing
        elif commit and not review:
            out.append('its DONE line names no commit, so none of its work could be checked')
        elif commit is None and not review and talk['prompted']:
            out.append('its brief does not say how to end, so I cannot tell whether it had work to commit (--review: it '
                       'had none)')
        if out:
            return MISSING, out + left
        return FINISHED, ['; '.join(filter(None, [f'{says[1]} {says[2][:7]} is merged', running_there])) if is_merged else
                          f'{says[1]} {says[2][:7]} is on GitHub, nothing is left uncommitted, and '
                          + (running_there or 'its tests passed on it')
                          if says[2] else 'its report is whole, with no commit to check',
                          *([] if parts + listed else ['its brief lists no parts, so only its last line and placeholders '
                                                       'were checked in the report']), *left]

    quiet = now - max(talk['active'] or since, 0 if stale else written)
    last = f'last sign of life {mins(quiet)} ago'
    if not agent:
        return STOPPED, ['its pane is gone, and its report is not finished']
    if status == 'blocked':
        return STOPPED, ['it is waiting at a question in its pane']
    if talk['error'] and status != 'working':
        return STOPPED, [f'{talk["error"]} ({mins(now - talk["active"])} ago)']
    if text and not says and not busy and quiet >= (IDLE_LIMIT if left else UNCHANGED):
        older = f'its report is older than its last prompt ({datetime.fromtimestamp(talk["prompted"]):%H:%M})'
        return MISSING, [older if stale else 'its report does not end with a DONE line (`DONE <name>` or '
                         '`DONE <branch> <sha>`)', *left]
    if quiet >= (BUSY_LIMIT if busy or left else IDLE_LIMIT):
        return QUIET, [last, *(busy + left or ['idle, nothing running in the background, no finished report'])]
    return WORKING, [last, *([f'test run: {t}' for t in tests] or busy or left or ['between turns'])]


def show(name, answer, reasons, report=None, full=False):
    print(f'{WORDS[answer]}: {name}: ' + '; '.join(reasons))
    text = read(report) if report and answer != WORKING else ''
    if text.strip() and full:
        print(f'\n--- {report}\n{text}')
    elif text.strip():
        summary, last, is_cut = in_short(text)
        print(f'\n--- {report} ({len(text.splitlines())} lines; '
              + ('NO SHORT SUMMARY at its top, so it is cut here)' if is_cut else 'its summary and last line)'))
        owner = for_owner(text)
        print('\n\n'.join(filter(None, [summary, '[cut]' if is_cut else '', owner and owner not in summary and
                                        f'FOR THE OWNER, tell them:\n{owner}', last])))
    return answer


def check():
    """--check: this worktree's branch and commit, as a lead's wait will judge them."""
    ok, branch = git('.', 'symbolic-ref', '--short', 'HEAD')
    if not ok:
        return show('this worktree', MISSING, ['no branch is checked out here'])
    sha = git('.', 'rev-parse', 'HEAD')[1]
    out, _, running = work_missing('.', branch, sha)
    if out:
        return show(branch, MISSING, out)
    if running:
        print(f'{running}; report without waiting for them')
    print(f'DONE {branch} {sha}')
    return FINISHED


def main(argv=None):
    ap = argparse.ArgumentParser(prog='kf-wait-agent', description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('agent', nargs='?')
    ap.add_argument('report', nargs='?')
    ap.add_argument('hours', nargs='?', type=float, default=4)
    ap.add_argument('--now', action='store_true')
    ap.add_argument('--review', action='store_true', help='it had nothing to commit')
    ap.add_argument('--full', action='store_true', help='print the whole report')
    ap.add_argument('--part', action='append', default=[])
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args(argv)
    if a.check:
        return check()
    if not a.agent:
        ap.error('name the agent')
    report = os.path.expanduser(a.report or (kf_agent_record.read(kf_state.NOTES, a.agent) or {}).get('report') or '')
    since, before, known = time.time(), None, {}
    while True:
        try:
            answer, reasons = look(a.agent, report, a.part, a.review, since, known)
        except Exception as ex:  # never silent: an unforeseen answer of herdr's, git's or a transcript's is said
            answer, reasons = STOPPED, [f'cannot tell: {ex!r}']
        seen = answer, os.path.getmtime(report) if os.path.exists(report) else 0
        if a.now or answer != WORKING and seen == before:
            break
        if answer == WORKING and time.time() - since >= a.hours * 3600:
            reasons.append(f'waited {a.hours:g} h')
            break
        before = seen
        time.sleep(POLL)
    return show(a.agent, answer, reasons, report, a.full)


if __name__ == '__main__':
    sys.exit(main())
