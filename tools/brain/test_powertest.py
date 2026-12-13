"""Test 1 of Power Test (#885): do the tools refuse? One made-up change, "the lamp" (ticket #900, pull request #12), goes the whole
way. The cases A1 to H7 are the ones the owner said yes to: only the Tester changes them, a class per letter. Each refusal has a
"let through" beside it, so that a tool that refuses everything does not pass. The switch's own half is in test_powerswitch.py.

The tools are the real ones, copied into a stand-in main folder, `~/code/KaijuFlow` in a temporary home; a worktree beside it holds
the change. An agent's command is first judged by the guard, through the command of `.claude/settings.json`, and then really run.
"Refused" is looked up afterwards: what herdr was asked to start, and what main holds on GitHub. The stand-ins:
- GitHub is a bare repo plus `gh` (GH, below). It knows only the calls written there and fails a test that needs another one;
- the owner, their window and the clock are test_powerswitch.SwitchCase's; herdr is test_board_agents.FAKE_HERDR; npm and
  systemd-run, for kf-merge, are test_kf_merge's;
- `self.pt(<name>, ...)` calls a function of powertest.py in a process of its own (DRIVER), whose home is the stand-in.

What these tests hold powertest.py to, beyond `folder`, `missing`, `add` and `results`:
- missing(stage, ticket, branch, job=, repairs=, pr=) -> [(code, words)]; for `ready` and `merge` it runs in a checkout of the repo;
- ask_yes(ticket, branch) and ask_let_in(ticket, branch, line) open the owner's window and give what powerswitch.ask gives, or
  {'answer': 'not asked', 'missing': [(code, words)]} with no window, when something has to come first;
- say_results(ticket, branch) -> the results in words, as the owner gets them;
- after_merge(ticket, branch) -> {'open': [line ids], 'words': ...}: what still waits after the merge; it puts the label right;
- only_notes(files, diff): `files` the changed paths, a moved file's old one too; `diff` the change's text, None when not known;
- now: the clock, as powerswitch's.

    python3 -I -m unittest discover -s tools/brain -p 'test_powertest.py'
"""
import concurrent.futures
import copy
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

import ownerallow
import powerswitch
import test_board_agents
import test_kf_merge
import test_mainguard
import test_powerswitch

HERE = os.path.dirname(os.path.abspath(__file__))
START = test_powerswitch.START  # 2026-12-11 5:05 PM in Chicago
HOUR = 3600
CANNOT_TELL = r"(?i)can(?:no|')t tell"
NO_YES = {'proof', 'not-checked', 'version'}  # the codes for a line whose yes does not count

GH = r'''#!/usr/bin/env python3
"""GitHub, as gh 2.106 answers: one bare repo, owner/den, and what github.json says of its pull requests and tickets."""
import datetime, functools, json, os, re, subprocess, sys
home, args = os.environ['HOME'], sys.argv[1:]
BARE = home + '/github.com/owner/den.git'
def note(what, **more):
    with open(home + '/gh.jsonl', 'a') as f:
        f.write(json.dumps({'what': what, 'args': args, **more}) + '\n')
def fail(words):
    sys.exit(words)
def git(*a, cwd=BARE):
    done = subprocess.run(['git', '-C', cwd, *a], capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else ''
def load():
    with open(home + '/github.json') as f:
        return json.load(f)
def save(say):
    with open(home + '/github.json', 'w') as f:
        json.dump(say, f)
def unknown():
    note('unknown')
    fail("the gh stand-in of test_powertest.py does not know this call: gh " + ' '.join(args))
note('asked')
say = load()
if say['down']:
    fail('error connecting to api.github.com\ncheck your internet connection or https://githubstatus.com')
VALUES = ('-R', '--repo', '--json', '-X', '--method', '-f', '-F', '--field', '--raw-field', '--input', '-H', '--header', '--match-head-commit', '--add-label',
          '--remove-label', '--limit', '-L', '--state', '-s', '--head', '--base', '--label', '-l', '--color', '-c', '--description', '-d', '--body', '-b',
          '--subject', '-t', '--hostname', '--cache')
options, words, rest = [], [], list(args)
merging = [a for a in args if not a.startswith('-')][:2] == ['pr', 'merge'] or 'merge' in args[:4]
while rest:
    word = rest.pop(0)
    short = re.fullmatch(r'-i?(X)=?(.+)', word)
    if short:
        options.append(('-X', short[2]))
    elif word == '-iX':
        options.append(('-X', rest.pop(0)))
    elif word.startswith('--') and '=' in word:
        options.append(tuple(word.split('=', 1)))
    elif word in VALUES and not (merging and word in ('-s', '-d')) and rest:
        options.append((word, rest.pop(0)))
    elif word.startswith('-'):
        options.append((word, ''))
    else:
        words.append(word)
def option(*names):
    return next((v for n, v in options if n in names), None)
def has(*names):
    return any(n in names for n, _ in options)
if has('--jq', '-q', '--template'):
    unknown()
def here():
    found = re.search(r'github\.com[:/]+([\w.-]+/[\w.-]+?)(\.git)?$', git('remote', 'get-url', 'origin', cwd=os.getcwd()))
    return found[1].lower() if found else fail('failed to run git: fatal: not a git repository (or any of the parent directories): .git')
def repo():
    url = next((m[1] for w in words for m in [re.search(r'github\.com/([\w.-]+/[\w.-]+)/pull/', w)] if m), None)
    return (url or option('-R', '--repo') or os.environ.get('GH_REPO') or here()).lower().removeprefix('github.com/')
def number(word):
    """The pull request a word names: its number, address or branch; with no word the one of the branch one is on."""
    if word is None:
        word = git('branch', '--show-current', cwd=os.getcwd())
    found = re.search(r'(?:^#?|/pull/)(\d+)$', word)
    n = found[1] if found else next((n for n, p in say['prs'].items() if p['headRefName'] == word), None)
    if n not in say['prs']:
        fail(f'GraphQL: Could not resolve to a PullRequest with the number of {word}. (repository.pullRequest)')
    return n
CLOSES = r'(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\s+#(\d+)'
@functools.cache
def base_of(n):
    return git('merge-base', say['prs'][n].get('merged_onto') or 'main', f'refs/pull/{n}/head')
@functools.cache
def files(n):
    base, head, out = base_of(n), f'refs/pull/{n}/head', []
    for line in git('diff', '--name-status', '-M30%', base, head).splitlines():
        kind, *paths = line.split('\t')
        patch = git('diff', '-M30%', base, head, '--', *paths)
        out.append({'filename': paths[-1], 'status': {'A': 'added', 'D': 'removed', 'R': 'renamed'}.get(kind[0], 'modified'),
                    **({'previous_filename': paths[0]} if kind[0] == 'R' else {}), **({'patch': patch[patch.index('@@'):]} if '@@' in patch else {})})
    return out
@functools.cache
def commits(n):
    out = []
    for sha in git('rev-list', '--reverse', f'{base_of(n)}..refs/pull/{n}/head').split():
        at, head, body = git('show', '-s', '--format=%ct%x00%s%x00%b', sha).split('\0')
        when = datetime.datetime.fromtimestamp(int(at), datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        out.append({'oid': sha, 'messageHeadline': head, 'messageBody': body, 'committedDate': when, 'authoredDate': when})
    return out
class PR(dict):
    """A pull request as gh gives it. What takes git calls to find is found only when it is asked for."""
    LATER = {'headRefOid': lambda n: git('rev-parse', f'refs/pull/{n}/head'), 'changedFiles': lambda n: len(files(n)),
             'files': lambda n: [{'path': f['filename']} for f in files(n)], 'commits': lambda n: commits(n)}
    def __init__(self, n):
        super().__init__({'number': int(n), 'state': 'OPEN', 'isDraft': False, 'baseRefName': 'main', 'mergeable': 'MERGEABLE', 'labels': [], 'mergeCommit': None,
                          'mergedAt': None, 'url': f'https://github.com/owner/den/pull/{n}', 'author': {'login': 'owner'},
                          'closingIssuesReferences': [{'number': int(i)} for i in re.findall(CLOSES, say['prs'][n]['body'])],
                          'statusCheckRollup': [{'__typename': 'CheckRun', 'name': 'Small tests', 'status': 'COMPLETED', 'conclusion': 'SUCCESS'}], **say['prs'][n]})
        self.n = n
    def __missing__(self, field):
        if field not in self.LATER:
            raise KeyError(field)
        self[field] = self.LATER[field](self.n)
        return self[field]
def pr(n):
    return PR(n)
def issue(n):
    return say['issues'].get(n) or fail(f'GraphQL: Could not resolve to an issue or pull request with the number of {n}. (repository.issue)')
def show(thing):
    asked = (option('--json') or '').split(',')
    if not asked[0] or set(asked) - {*thing, *getattr(thing, 'LATER', ())}:
        unknown()
    print(json.dumps({f: thing[f] for f in asked}))
def merge(n, sha=None, later=False):
    p = pr(n)
    if sha and sha != p['headRefOid']:
        fail('GraphQL: Head branch was modified. Review and try the merge again. (mergePullRequest)')
    note('merge', pr=n, later=later)
    if later:
        return
    main, texts = git('rev-parse', 'main'), [p['body'], *(c['messageHeadline'] + '\n' + c['messageBody'] for c in p['commits'])]
    tree = git('merge-tree', '--write-tree', 'main', p['headRefOid']).splitlines()[0]
    made = git('-c', 'user.name=G', '-c', 'user.email=g@example.invalid', 'commit-tree', tree, '-p', main, '-p', p['headRefOid'], '-m', f'Merge pull request #{n}')
    git('update-ref', 'refs/heads/main', made)
    say['prs'][n].update(state='MERGED', mergedAt='2026-12-12T03:00:00Z', mergeCommit={'oid': made}, merged_onto=main)
    for text in texts:
        for i in re.findall(CLOSES, text):
            if i in say['issues']:
                say['issues'][i]['state'] = 'CLOSED'
    save(say)
def api():
    path = re.sub(r'^(https://api\.github\.com)?/?', '', words[1]).partition('?')
    if '{' in path[0]:
        path = (path[0].replace('{owner}/{repo}', here()), *path[1:])
    fields = dict(v.split('=', 1) for k, v in options if k in ('-f', '-F', '--field', '--raw-field'))
    method = (option('-X', '--method') or ('POST' if fields or has('--input') else 'GET')).upper()
    if path[0] == 'graphql':
        return note('write') or print('{}')
    where, _, what = path[0].partition('repos/')[2].lower().partition('/')[2].partition('/')
    if not path[0].lower().startswith('repos/owner/'):
        unknown()
    if where != 'den':
        return print(json.dumps({'full_name': 'Owner/Notes', 'private': True})) if not what else fail('gh: Not Found (HTTP 404)')
    many = lambda things: print(json.dumps([things] if has('--slurp') else things))
    found = re.fullmatch(r'(pulls|issues)/(\d+)(?:/(\w+))?', what)
    if method != 'GET':
        if found and found[1] == 'pulls' and found[3] == 'merge':
            return merge(number(found[2]), fields.get('sha'))
        return note('write')
    if not what:
        return print(json.dumps({'full_name': 'Owner/Den', 'private': say['private']}))
    if what == 'branches/main/protection/required_status_checks':
        return print(json.dumps({'strict': False, 'contexts': ['Small tests']}))
    if what == 'issues':
        return many([])
    if found and found[1] == 'issues' and not found[3]:
        i = issue(found[2])
        return print(json.dumps({'number': int(found[2]), 'title': i['title'], 'state': i['state'].lower(), 'body': i['body'], 'labels': [{'name': x} for x in i['labels']]}))
    if found and found[1] == 'pulls':
        n = number(found[2])
        p = pr(n)
        if found[3] == 'files':
            return many(files(n))
        if found[3] == 'commits':
            return many([{'sha': c['oid'], 'commit': {'message': (c['messageHeadline'] + '\n\n' + c['messageBody']).strip(), 'committer': {'date': c['committedDate']}}} for c in p['commits']])
        if not found[3]:
            return print(json.dumps({'number': int(n), 'state': 'open' if p['state'] == 'OPEN' else 'closed', 'merged': p['state'] == 'MERGED', 'title': p['title'],
                                     'body': p['body'], 'created_at': p['createdAt'], 'draft': p['isDraft'], 'labels': p['labels'], 'changed_files': p['changedFiles'],
                                     'head': {'sha': p['headRefOid'], 'ref': p['headRefName']}, 'base': {'ref': p['baseRefName']}}))
    unknown()
if words[0] == 'api':
    api()
    sys.exit(0)
if repo() != 'owner/den':
    fail('GraphQL: Could not resolve to a PullRequest in ' + repo())
command, third = words[:2], (words[2:] + [None])[0]
if command == ['repo', 'view']:
    show({'isPrivate': say['private'], 'nameWithOwner': 'Owner/Den', 'name': 'Den', 'owner': {'login': 'Owner'}, 'visibility': 'PRIVATE' if say['private'] else 'PUBLIC'})
elif command == ['pr', 'view']:
    show(pr(number(third)))
elif command == ['pr', 'list']:
    asked, state = option('--json').split(','), (option('--state', '-s') or 'open').upper()
    found = [p for p in map(pr, sorted(say['prs'])) if state in ('ALL', p['state']) and option('--head') in (None, p['headRefName'])]
    print(json.dumps([{f: p[f] for f in asked} for p in found]))
elif command == ['pr', 'diff']:
    n = number(third)
    print('\n'.join(f['filename'] for f in files(n)) if has('--name-only') else git('diff', '-M30%', base_of(n), f'refs/pull/{n}/head'))
elif command == ['pr', 'merge']:
    merge(number(third), option('--match-head-commit'), has('--auto'))
elif command == ['issue', 'view']:
    i = issue(third)
    show({'number': int(third), 'title': i['title'], 'state': i['state'], 'body': i['body'], 'labels': [{'name': x} for x in i['labels']], 'url': f'https://github.com/owner/den/issues/{third}'})
elif command == ['issue', 'edit'] and has('--add-label', '--remove-label'):
    i = issue(third)
    for new in (option('--add-label') or '').split(','):
        if new and new not in say['labels']:
            fail(f"failed to update https://github.com/owner/den/issues/{third}: '{new}' not found")
        i['labels'] += [new] if new and new not in i['labels'] else []
    i['labels'] = [x for x in i['labels'] if x not in (option('--remove-label') or '').split(',')]
    save(say)
elif command == ['label', 'create']:
    if third in say['labels'] and not has('--force', '-f'):
        fail(f'label with name "{third}" already exists; use `--force` to update its color and description')
    say['labels'] = sorted({*say['labels'], third})
    save(say)
elif command == ['label', 'list']:
    show_all = [{'name': x} for x in say['labels']]
    print(json.dumps(show_all) if has('--json') else '\n'.join(say['labels']))
else:
    unknown()
'''
# A process whose home is the stand-in: one line of JSON asks for one call of powertest.py, one line answers. The window it opens
# is the stand-in one, and its clock is the stand-in's (test_powerswitch.RUNNER exchanges both).
DRIVER = '''
import json, os, sys
home, answers = os.path.dirname(os.path.abspath(__file__)), os.fdopen(os.dup(1), 'w')
os.dup2(2, 1)
sys.path[:0] = [os.path.dirname(sys.argv[1]), home]
import runner
runner.exchange(runner.ps)
import powertest
powertest.now  # it is there
powertest.now = runner.ps.now
for line in sys.stdin:
    ask = json.loads(line)
    os.chdir(ask['cwd'])
    os.environ.pop('KF_AGENT', None)
    os.environ.update({'KF_AGENT': ask['agent']} if ask['agent'] else {})
    try:
        got = {'gives': getattr(powertest, ask['name'])(*ask['args'], **ask['more'])}
        said = json.dumps(got)
    except BaseException as e:
        said = json.dumps({'error': f'{type(e).__name__}: {e}'})
    answers.write(said + '\\n')
    answers.flush()
'''

LIST = {'ticket': 900, 'also': [], 'branch': 'lamp-900', 'kind': 'change', 'why_bug': '', 'downloads': 'none', 'open': [],
        'line': [{'id': 'L1', 'see': 'The lamp lights', 'fooled': ['It was lit already'], 'after_merge': ''},
                 {'id': 'L2', 'see': 'The bell still rings', 'fooled': ['It is another bell'], 'after_merge': ''}],
        'test': [{'id': 'T1', 'covers': ['L1'], 'words': 'Press the button and look at the lamp', 'proof': [{'line': 'L1', 'see': 'The lamp is on', 'find': 'lamp: lit'}],
                  'where': 'github', 'run': 'tests/lamp.test', 'never_failed': ''},
                 {'id': 'T2', 'covers': ['L2'], 'words': 'Pull the cord and listen', 'proof': [{'line': 'L2', 'see': 'The bell is heard', 'find': 'bell: rings'}],
                  'where': 'github', 'run': 'tests/bell.test', 'never_failed': ''}]}
SEEN = 'lamp: lit\nbell: rings\n'  # what a whole run leaves
THE_WHOLE_LIST = ('900', 'The lamp', 'The lamp lights', 'The bell still rings', 'Press the button and look at the lamp', 'Pull the cord and listen', 'The lamp is on', 'The bell is heard')


def toml(value):
    if isinstance(value, dict):
        return '{ ' + ', '.join(f'{k} = {toml(v)}' for k, v in value.items()) + ' }'
    return '[' + ', '.join(map(toml, value)) + ']' if isinstance(value, list) else json.dumps(value, ensure_ascii=False)


def list_text(said):
    """`list.toml` of a list, as a person writes it."""
    top = [f'{k} = {toml(v)}' for k, v in said.items() if k not in ('line', 'test')]
    return '\n'.join(top + [f'\n[[{part}]]\n' + '\n'.join(f'{k} = {toml(v)}' for k, v in one.items()) for part in ('line', 'test') for one in said.get(part, [])]) + '\n'


def iso(at):
    return datetime.datetime.fromtimestamp(at, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def setUpModule():
    """The real tools once, compiled, for every test's own main folder to link to."""
    global TOOLS
    TOOLS = os.path.join(tempfile.mkdtemp(prefix='powertest-tools-'), 'brain')
    unittest.addModuleCleanup(shutil.rmtree, os.path.dirname(TOOLS), True)
    os.makedirs(TOOLS)
    for name in os.listdir(HERE):
        if os.path.isfile(os.path.join(HERE, name)) and not name.startswith('test_'):
            shutil.copy2(os.path.join(HERE, name), TOOLS)
    subprocess.run([sys.executable, '-I', '-m', 'compileall', '-q', TOOLS], capture_output=True)


class World(test_powerswitch.SwitchCase):
    """The lamp's world, the switch on: the main folder, the change's worktree, GitHub and the notes; nothing of the change yet."""

    def setUp(self):
        super().setUp()
        self.main, self.wt, self.notes = f'{self.home}/code/KaijuFlow', f'{self.home}/code/KF-wt-900', f'{self.home}/kaijuflow-notes'
        self.github, self.brain, self.folder = f'{self.home}/github.com/owner/den.git', f'{self.main}/tools/brain', f'{self.notes}/builds/900/lamp-900'
        os.makedirs(f'{self.home}/tools-bin')
        for name, text in (('gh', GH), ('herdr', test_board_agents.FAKE_HERDR), ('npm', test_kf_merge.NPM), ('systemd-run', test_kf_merge.SYSTEMD_RUN),
                           ('journalctl', '#!/bin/sh\n'), ('notify-send', '#!/bin/sh\n'), ('sudo', '#!/bin/sh\nexec "$@"\n')):
            self.program(f'{self.home}/tools-bin/{name}', text)
        self.env = {'HOME': self.home, 'PATH': f'{self.home}/tools-bin:{os.path.dirname(sys.executable)}:/usr/bin:/bin', 'TZ': 'America/Chicago', 'LANG': 'C.UTF-8',
                    'GIT_CONFIG_NOSYSTEM': '1', 'GIT_ALLOW_PROTOCOL': 'file', 'KF_REMOTE': '0', 'XDG_RUNTIME_DIR': self.home,
                    'FAKE_HERDR_LOG': f'{self.home}/herdr.log', 'CLAUDE_PROJECT_DIR': self.wt}
        self.hub = {'private': False, 'down': False, 'prs': {}, 'labels': ['spec'], 'issues': {'900': {'title': 'The lamp', 'state': 'OPEN', 'labels': ['spec'], 'body': ''}}}
        self.save_hub()
        self.git('config', '--global', 'user.name', 'T', cwd=self.home)
        self.git('config', '--global', 'user.email', 't@example.invalid', cwd=self.home)
        self.git('init', '-q', '--bare', '-b', 'main', self.github, cwd=self.home)
        self.git('init', '-q', '-b', 'main', self.main, cwd=self.home)
        self.git('remote', 'add', 'origin', self.github, cwd=self.main)
        shutil.copytree(TOOLS, self.brain, copy_function=os.link)
        for path in 'tests/integration/parity/steplines.py', 'release/versionfile.py':  # what prwatch.py needs from outside tools/brain
            os.makedirs(os.path.dirname(f'{self.main}/{path}'))
            shutil.copy2(os.path.join(HERE, '..', '..', path), f'{self.main}/{path}')
        with open(f'{self.main}/.git/info/exclude', 'w') as f:
            f.write('/tools/brain/\n/tests/integration/\n/release/\n/node_modules/\n/ui/node_modules/\n')
        self.clock(START - 2 * HOUR)
        self.base = self.commit({'tools/lamp.py': 'dark\n', 'tools/bell.py': 'rings\n', 'tests/helper.sh': 'look\n', 'docs/a.md': 'A lamp.\n'}, cwd=self.main)
        self.git('push', '-q', 'origin', 'main', cwd=self.main)
        self.git('worktree', 'add', '-q', '-b', 'lamp-900', self.wt, 'main', cwd=self.main)
        self.git('init', '-q', '-b', 'main', self.notes, cwd=self.home)  # the notes: a repo of their own, another folder to ask from
        self.git('remote', 'add', 'origin', f'{self.home}/github.com/owner/notes.git', cwd=self.notes)
        for name, job in (('tester-900', 'test'), ('builder-900', 'build'), ('reviewer-900', 'review')):
            self.agent(name, job)
        self.clock(START)
        self.switch((START - 24 * HOUR, True))
        self.list, self.driver, self.runs = copy.deepcopy(LIST), None, 0
        self.addCleanup(self.nothing_unknown_was_asked)

    # GitHub, git and the folders

    def save_hub(self):
        with open(f'{self.home}/github.json', 'w') as f:
            json.dump(self.hub, f)

    def hub_now(self):
        with open(f'{self.home}/github.json') as f:
            return json.load(f)

    def said_to_github(self, what):
        try:
            with open(f'{self.home}/gh.jsonl') as f:
                return [one for one in map(json.loads, f) if one['what'] == what]
        except FileNotFoundError:
            return []

    def nothing_unknown_was_asked(self):
        self.assertEqual([one['args'] for one in self.said_to_github('unknown')], [], 'GH, the stand-in, must learn these calls: tell the Tester')

    def git(self, *args, cwd=None):
        when = f'{int(self.time())} +0000'
        done = subprocess.run(['git', *args], cwd=cwd or self.wt, env={**self.env, 'GIT_AUTHOR_DATE': when, 'GIT_COMMITTER_DATE': when}, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, f'git {args}: {done.stderr}')
        return done.stdout.strip()

    def commit(self, files, cwd=None, words='Work on the lamp'):
        """A commit that writes `files` ({path: text}); a text of None takes the file away."""
        cwd = cwd or self.wt
        for name, text in files.items():
            path = f'{cwd}/{name}'
            if text is None:
                os.remove(path)
                continue
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w') as f:
                f.write(text)
        self.git('add', '-f', '-A', '--', *files, cwd=cwd)
        self.git('commit', '-q', '-m', words, cwd=cwd)
        return self.git('rev-parse', 'HEAD', cwd=cwd)

    def push(self, pr=12, branch='lamp-900', cwd=None):
        self.git('push', '-q', 'origin', f'HEAD:refs/heads/{branch}', f'HEAD:refs/pull/{pr}/head', cwd=cwd)

    def open_pr(self, pr=12, branch='lamp-900', title='The lamp', body='The lamp, for #900.', at=None, cwd=None):
        self.push(pr, branch, cwd)
        self.hub = self.hub_now()
        self.hub['prs'][str(pr)] = {'title': title, 'body': body, 'headRefName': branch, 'createdAt': iso(at or self.time())}
        self.save_hub()

    def side_pr(self, pr, files, **more):
        """Pull request `pr` with `files`, from a branch of its own off main, and no list. Its worktree."""
        folder = f'{self.home}/code/KF-wt-{pr}'
        self.git('worktree', 'add', '-q', '-b', f'side-{pr}', folder, 'main', cwd=self.main)
        self.commit(files, cwd=folder)
        self.open_pr(pr, f'side-{pr}', cwd=folder, **more)
        return folder

    def on_main(self):
        return self.git('rev-parse', 'main', cwd=self.github)

    def head(self, cwd=None):
        return self.git('rev-parse', 'HEAD', cwd=cwd)

    def holds(self, sha):
        """Whether main, on GitHub, holds the commit."""
        return subprocess.run(['git', '-C', self.github, 'merge-base', '--is-ancestor', sha, 'main'], env=self.env, capture_output=True).returncode == 0

    def switch(self, *entries):
        """The switch's file: (time, on) each; none at all: it is missing."""
        if not entries:
            os.remove(self.file('switch.jsonl'))
        else:
            self.write(''.join(json.dumps({'at': iso(at), 'on': on}) + '\n' for at, on in entries), 'switch.jsonl')

    # Power Test's own program

    def pt(self, name, *args, agent='', cwd=None, may_fail=False, **more):
        if not self.driver:
            with open(f'{self.home}/driver.py', 'w') as f:
                f.write(DRIVER)
            errors = open(f'{self.home}/driver.err', 'w')
            self.addCleanup(errors.close)
            self.driver = subprocess.Popen([sys.executable, '-I', f'{self.home}/driver.py', f'{self.brain}/powerswitch.py'], env=self.env, stdin=subprocess.PIPE,
                                           stdout=subprocess.PIPE, stderr=errors, text=True)
            self.addCleanup(self.stop_driver, self.driver)
        with open(f'{self.home}/driver.err') as f:
            try:
                self.driver.stdin.write(json.dumps({'name': name, 'args': args, 'more': more, 'agent': agent, 'cwd': cwd or self.wt}) + '\n')
                self.driver.stdin.flush()
            except BrokenPipeError:
                pass
            said = self.driver.stdout.readline()
            got = json.loads(said) if said else self.fail(f'powertest.py does not run: {f.read()[-600:]}')
        if not may_fail:
            self.assertNotIn('error', got, f'powertest.{name}')
        return got.get('gives')

    @staticmethod
    def stop_driver(driver):
        driver.stdin.close()
        driver.wait(30)
        driver.stdout.close()

    def agent(self, name, job):
        """The record kf-agent keeps of an agent it started."""
        os.makedirs(f'{self.notes}/agents', exist_ok=True)
        with open(f'{self.notes}/agents/{name}.json', 'w') as f:
            json.dump({'name': name, 'job': job, 'ticket': 900, 'report': None, 'cwd': self.wt, 'started': iso(self.time()), 'commit': None, 'lead': None}, f)

    def write_list(self, said=None, ticket=900, branch='lamp-900'):
        os.makedirs(f'{self.notes}/builds/{ticket}/{branch}', exist_ok=True)
        with open(f'{self.notes}/builds/{ticket}/{branch}/list.toml', 'w') as f:
            f.write(said if isinstance(said, str) else list_text(said or self.list))

    def add(self, what, by='', **fields):
        self.clock(self.time() + 60)
        return self.pt('add', self.folder, what, agent=by, **fields)

    def missing(self, stage='ready', **more):
        """{code: the words said for it} of what is missing for a stage."""
        more = {**({'job': 'build'} if stage == 'start' else {'pr': 12} if stage != 'ask-yes' else {}), **more}
        out = {}
        for code, words in self.pt('missing', stage, 900, 'lamp-900', **more):
            out[code] = f'{out.get(code, "")} {words}'.strip()
        return out

    def ask_yes(self, answer='yes', **owner):
        """What comes of asking for the owner's yes, when the owner does `answer`, and how many windows came."""
        self.owner(answer, **owner)
        self.clock(self.time() + 60)
        before = len(self.screen())
        got = self.pt('ask_yes', 900, 'lamp-900')
        return got, self.screen()[before:]

    def let_in(self, line='L2', answer='yes'):
        self.owner(answer)
        self.clock(self.time() + 60)
        before = len(self.screen())
        got = self.pt('ask_let_in', 900, 'lamp-900', line)
        return got, self.screen()[before:]

    def result(self, line):
        return self.pt('results', self.folder)[line]

    # The change, step by step

    def clicked(self):
        got, windows = self.ask_yes()
        self.assertEqual((got['answer'], len(windows)), ('yes', 1), got)

    def make_tests(self, by='tester-900'):
        self.tests = self.commit({'tests/lamp.test': 'is the lamp lit?\n', 'tests/bell.test': 'does the bell ring?\n'}, words='The tests')
        self.push()
        self.add('tests-made', by=by, commit=self.tests, tests=['T1', 'T2'])

    def failed(self, *tests, commit=None, how='before', **more):
        for test in tests or ('T1', 'T2'):
            self.add('fail-seen', by='tester-900', test=test, commit=commit or self.tests, how=how, **{'saw': {'T1': 'lamp: dark', 'T2': 'bell: silent'}[test], **more})

    def built(self, **pr):
        self.clock(self.time() + 600)
        sha = self.commit({'tools/lamp.py': 'lit\n'}, words='Light the lamp')
        self.open_pr(**pr)
        return sha

    def reviewed(self, about='fail', answer='yes', by='reviewer-900', **more):
        self.add('review-said', by=by, about=about, answer=answer, words='I looked at it', **more)

    def a_run(self, log=SEEN, commit=None, how='passed', why='', changed='', words=None, ends=True, **answers):
        """A whole run: what it leaves, then an answer for each line, then its end. `answers`: L1='no'; None: nothing said of it."""
        self.runs += 1
        self.add('run', run=self.runs, commit=commit or self.head())
        return self.rest_of_run(log, how, why, changed, words, ends, **answers)

    def rest_of_run(self, log=SEEN, how='passed', why='', changed='', words=None, ends=True, **answers):
        os.makedirs(f'{self.folder}/runs/{self.runs}', exist_ok=True)
        with open(f'{self.folder}/runs/{self.runs}/test.log', 'w') as f:
            f.write(log)
        for line, proof in ('L1', 'lamp: lit'), ('L2', 'bell: rings'):
            answer = answers.get(line, 'yes')
            if answer:
                self.add('result', run=self.runs, line=line, answer=answer, wanted='what had to be seen', got='what was seen',
                         proof={'file': 'test.log', 'words': words or proof} if answer == 'yes' else None)
        if ends:
            self.add('run-end', run=self.runs, how=how, why=why, changed=changed)
        return self.runs

    def ready_but_for_a_run(self, **pr):
        self.write_list()
        if self.list['kind'] != 'bug':
            self.clicked()
        self.make_tests()
        self.failed()
        self.built(**pr)
        self.reviewed(test='T1')
        self.reviewed(test='T2')

    def everything(self, **pr):
        """List, yes, tests seen to fail, the code, the review and a run in which every line was seen."""
        self.ready_but_for_a_run(**pr)
        self.a_run()

    # The tools, as an agent uses them

    def guard(self, command, cwd=None, tool='Bash', **tool_input):
        """(refused, the words) of the hook on an agent's call."""
        with open(os.path.join(HERE, '..', '..', '.claude', 'settings.json')) as f:
            hook = next(h['hooks'][0]['command'] for h in json.load(f)['hooks']['PreToolUse'] if h['matcher'] == tool)
        call = {'session_id': 's', 'cwd': cwd or self.wt, 'tool_name': tool, 'tool_input': tool_input or {'command': command}}
        done = subprocess.run(hook, shell=True, cwd=self.wt, env=self.env, input=json.dumps(call), capture_output=True, text=True, timeout=90)
        self.assertIn(done.returncode, (0, 2), done.stderr)
        return done.returncode == 2, done.stderr

    def agent_runs(self, command, cwd=None):
        """An agent's command: judged, then really run when it may. (done, the words)."""
        refused, words = self.guard(command, cwd)
        if refused:
            return False, words
        done = subprocess.run(['bash', '-c', command], cwd=cwd or self.wt, env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        return done.returncode == 0, done.stdout + done.stderr

    def all_run(self, *asks):
        """`agent_runs` of many (command, folder), side by side."""
        with concurrent.futures.ThreadPoolExecutor(6) as pool:
            return list(pool.map(lambda ask: (ask[0], *self.agent_runs(*ask)), asks))

    def merge_command(self, pr=12, sha=None, cwd=None):
        return f'gh pr merge {pr} --merge --match-head-commit {sha or self.head(cwd)}'

    def goes_in(self, pr=12, cwd=None):
        sha = self.head(cwd)
        done, words = self.agent_runs(self.merge_command(pr, sha), cwd)
        self.assertTrue(done, f'#{pr} may go in, but: {words}')
        self.assertTrue(self.holds(sha), f'#{pr} is not in main')

    def stays_out(self, *said, pr=12, cwd=None, command=None):
        """The merge is refused, says so in words that match each of `said`, and nothing went in."""
        before = self.on_main()
        done, words = self.agent_runs(command or self.merge_command(pr, cwd=cwd), cwd)
        self.assertFalse(done, f'{command or pr} went in')
        self.assertIn('Power Test', words)
        for one in said:
            self.assertRegex(words, re.compile(one, re.I))
        self.assertEqual(self.on_main(), before, 'something went in')
        self.assertEqual(self.said_to_github('write'), [])
        return words

    def prwatch(self, pr=12, cwd=None):
        """(exit code, last line) of prwatch.py: "is it ready?"."""
        done = subprocess.run([sys.executable, '-I', f'{self.brain}/prwatch.py', str(pr), '--now'], cwd=cwd or self.wt, env=self.env, capture_output=True, text=True, timeout=90)
        self.assertNotIn('Traceback', done.stderr)
        return done.returncode, (done.stdout.strip().splitlines() or [done.stderr])[-1]

    def is_ready(self, pr=12, cwd=None):
        code, line = self.prwatch(pr, cwd)
        self.assertEqual(code, 0, line)
        self.assertIn('GREEN', line)
        return line

    def not_ready(self, *said, pr=12, cwd=None):
        code, line = self.prwatch(pr, cwd)
        self.assertEqual(code, 7, line)
        self.assertRegex(line, rf'^PR #{pr} NOT READY at [0-9a-f]{{7}}.*: Power Test: ')
        for one in said:
            self.assertRegex(line, re.compile(one, re.I))

    def starts_of(self):
        try:
            with open(f'{self.home}/herdr.log') as f:
                return [c for c in map(json.loads, f) if c[:2] == ['agent', 'start']]
        except FileNotFoundError:
            return []

    def kf_agent(self, *argv, prompt='Build the lamp.', cwd=None):
        """The real kf-agent. (started, its words); started is looked up with herdr."""
        before = len(self.starts_of())
        done = subprocess.run([f'{self.brain}/kf-agent', argv[0], '--cwd', cwd or self.wt, *argv[1:], prompt], cwd=self.wt, env=self.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=90)
        started = len(self.starts_of()) > before
        self.assertEqual(started, done.returncode == 0, done.stdout + done.stderr)
        return started, done.stdout + done.stderr

    def starts(self, job='build', *more, name=None):
        started, words = self.kf_agent(name or f'{job}-900', '--job', job, *(more or ('--ticket', '900')))
        self.assertTrue(started, words)

    def does_not_start(self, *said, job='build', more=('--ticket', '900')):
        """The agent is refused, in words that match each of `said`, and herdr was asked for nothing."""
        started, words = self.kf_agent(f'{job}-900', *(('--job', job) if job else ()), *more)
        self.assertFalse(started, f'{job} {more} started')
        self.assertIn('nothing started', words)
        for one in said:
            self.assertRegex(words, re.compile(one, re.I))
        return words


class A_Starting(World):
    def test_a1_without_a_job(self):
        jobs = r'(?s)build.*fix.*test.*review.*read.*other'
        self.does_not_start(jobs, job=None, more=('--effort', 'high'))
        self.does_not_start(jobs, job=None, more=())
        self.starts('read', '--effort', 'high')

    def test_a2_a_builder_and_a_fixer_without_a_ticket_number(self):
        self.ready_to_build()
        for job in 'build', 'fix':
            started, words = self.kf_agent(f'{job}-900', '--job', job, prompt='You work on ticket #900. Report: ~/r.md')
            self.assertFalse(started, f'{job} started on a number nobody gave outright')
            self.assertRegex(words, r'Power Test: .*--ticket')
        self.starts('build')
        self.starts('fix')

    def ready_to_build(self):
        self.write_list()
        self.clicked()
        self.make_tests()

    def test_a3_the_wrong_number(self):
        self.ready_to_build()
        self.does_not_start(r'Power Test: .*(?i:no list).*#?12\b', more=('--ticket', '12'))
        self.write_list(ticket=901)  # its text still names 900
        self.does_not_start(r'Power Test: .*900', more=('--ticket', '901'))
        self.assertIn('list-ticket', dict(self.pt('missing', 'start', 901, 'lamp-900', job='build')))
        self.assertIn('list', dict(self.pt('missing', 'start', 12, 'lamp-900', job='build')))
        self.starts('build')

    def test_a3_the_side_quest_instructions_hand_over_no_pull_requests_number(self):
        with open(os.path.join(HERE, 'skills', 'side-quest', 'SKILL.md')) as f:
            text = f.read()
        told = [p for p in text.split('\n') if '--ticket <' in p]
        self.assertTrue(told, 'the instructions start no agent with a ticket number any more')
        for part in told:
            for name in re.findall(r'--ticket (<[^>]+>)', part):
                self.assertNotRegex(part, rf"`?{name}`?,? (?:is |being )?(?:the |a )?(?:PR|pull request)(?:'s)? number")

    def test_a4_a_part_left_out(self):
        self.ready_to_build()
        self.assertEqual(self.missing('start'), {})

        def without(change):
            said = copy.deepcopy(LIST)
            change(said)
            return said
        for what, said, names in (
                ('the lines', without(lambda x: x.update(line=[])), r'\blines?\b'),
                ('how one could fool us', without(lambda x: x['line'][1].update(fooled=[])), r'L2.*fool|fool.*L2'),
                ('the test for one line', without(lambda x: x['test'].pop()), r'L2.*\btest|\btest.*L2'),
                ('what proves it', without(lambda x: x['test'][1].update(proof=[])), r'(L2|T2).*pro(of|ves?)|pro(of|ves?).*(L2|T2)'),
                ('the downloads', without(lambda x: x.update(downloads='')), r'download'),
                ('a word the list does not know', without(lambda x: x.update(colour='red')), r'colour')):
            with self.subTest(what):
                self.write_list(said)
                self.assertRegex(self.missing('start').get('part', ''), re.compile(names, re.I))
                self.does_not_start(rf'Power Test: .*(?:{names})')
        self.write_list(LIST)
        self.starts('build')  # its downloads say "none", which is an answer

    def test_a5_the_tests_come_first_and_are_the_testers(self):
        self.write_list()
        self.clicked()
        self.does_not_start(r'Power Test: .*(?i:the tests are not there)')
        self.starts('test', name='tester-901')
        self.make_tests(by='tester-901')  # its job is the one kf-agent wrote down
        self.assertEqual(self.missing('start'), {})
        self.starts('build')

    def test_a6_the_owners_yes(self):
        self.write_list()
        self.make_tests()
        self.does_not_start(r"Power Test: .*(?i:\byes\b)")
        self.assertEqual(set(self.missing('start')), {'yes'})
        self.clicked()
        self.starts('build')

    def test_a7_just_a_bug(self):
        self.list.update(kind='bug')
        self.write_list()
        self.make_tests()
        self.does_not_start(r'Power Test: .*(?i:why)')
        self.assertEqual(set(self.missing('start')), {'part'})
        self.list.update(why_bug='The lamp was wired the wrong way round')
        self.write_list()
        os.remove(f'{self.folder}/record.jsonl')
        self.does_not_start(r'Power Test: .*(?i:the tests are not there)')
        self.add('tests-made', by='tester-900', commit=self.tests, tests=['T1', 'T2'])
        self.starts('build')
        self.assertEqual((self.kept(), self.screen()), ([], []))  # never a yes, and never asked

    def test_a8_a_repair_of_what_a_review_found(self):
        report = f'{self.home}/review-spec.md'

        def says(text):
            with open(report, 'w') as f:
                f.write(text)
        repair = ('--ticket', '900', '--repairs', report)
        self.does_not_start(r'Power Test: .*review-spec\.md', job='fix', more=repair)
        self.assertIn('report', self.missing('start', job='fix', repairs=report))
        says('# The bell, ticket #9001, branch bell-9001\n\nbug: tools/bell.py:1 rings twice\n\nDONE review-spec\n')
        self.does_not_start(r'Power Test: .*(?i:another|900)', job='fix', more=repair)
        says('# The lamp, ticket #900, branch lamp-900\n\nbug: tools/lamp.py:1 is too bright\n\nDONE review-spec\n')
        self.starts('fix', *repair)

    def test_a9_who_needs_no_list_and_where_the_other_is_stopped(self):
        for job in 'review', 'read', 'other':
            started, words = self.kf_agent(f'{job}-900', '--job', job, prompt='Look at ticket #900.')
            self.assertTrue(started, words)
        self.built()
        self.stays_out(r'(?i)\blist\b')
        self.assertEqual(self.said_to_github('merge'), [])


class B_TheYes(World):
    def made(self):
        self.write_list()
        self.make_tests()

    def test_b1_the_window_holds_the_whole_list_the_unsolved_first(self):
        self.list.update(open=['Nobody knows yet whether the lamp gets warm'], downloads='a bulb from the shop, about 2 MB')
        self.write_list()
        _, (window,) = self.ask_yes()
        for words in (*THE_WHOLE_LIST, 'a bulb from the shop, about 2 MB', 'whether the lamp gets warm'):
            self.assertIn(words, window['text'])
        for words in THE_WHOLE_LIST[2:]:
            self.assertLess(window['text'].index('whether the lamp gets warm'), window['text'].index(words))
        self.assertIn(test_powerswitch.TICK, ' '.join(window['tick']))

    def test_b2_what_is_not_a_yes_starts_no_builder(self):
        self.made()
        for answer in 'refuse', 'close', 'something else':
            with self.subTest(answer):
                got, windows = self.ask_yes(answer)
                self.assertNotEqual(got['answer'], 'yes')
                self.assertEqual(len(windows), 1)
                self.does_not_start(r'Power Test: .*\byes\b')
        self.clicked()
        self.starts('build')

    def test_b3_no_answer_is_told_and_the_window_waits_for_the_reader(self):
        self.made()
        self.clock(START - 60)  # asked at 5:05 PM
        got, windows = self.ask_yes(notice='away')
        self.assertEqual((got['answer'], windows), ('no answer', []))
        self.assertGreater(self.time(), START + 1000)  # the notice waited
        self.does_not_start(r'Power Test: .*\byes\b.*5:05 PM')
        got, windows = self.ask_yes(minutes=10)
        self.assertEqual((got['answer'], len(windows)), ('yes', 1))
        self.starts('build')

    def test_b4_a_yes_from_anywhere_else(self):
        none = r"(?i)no yes of the owner's was found"
        self.made()
        self.add('said', who='Owner', round=1, line='all', words='Yes, go ahead')
        self.assertRegex(self.missing('start').get('yes', ''), none)
        shown = self.parts_of_a_yes()
        with open(f'{self.folder}/record.jsonl', 'a') as f:
            f.write(json.dumps({'n': 99, 'at': iso(self.time()), 'what': 'yes', 'parts': shown, 'open': []}) + '\n')
        self.assertRegex(self.missing('start').get('yes', ''), none)
        self.does_not_start(none)
        self.owners_place(shown[1:])  # what the owner's own place holds is not what the build's file says
        got = self.missing('start')
        self.assertTrue(set(got) & {'yes', 'yes-changed'}, got)
        self.assertRegex(' '.join(got.values()), r'(?i)differ')
        self.does_not_start(r'Power Test: ')
        os.remove(self.file('yes', '900-lamp-900.jsonl'))
        self.owners_place(shown, branch='lamp/900')  # another change of this ticket, whose answers are kept in the same file
        self.assertRegex(self.missing('start').get('yes', ''), none)
        self.owners_place(shown)
        self.assertEqual(self.missing('start'), {})

    def parts_of_a_yes(self):
        """The parts of a whole yes to this very list, taken from the window; nothing of it stays."""
        self.clicked()
        (kept,) = self.kept()
        os.remove(self.file('yes', '900-lamp-900.jsonl'))
        os.remove(f'{self.folder}/record.jsonl')
        self.add('tests-made', by='tester-900', commit=self.tests, tests=['T1', 'T2'])
        return kept['parts']

    def owners_place(self, parts, branch='lamp-900'):
        """One answer more in the owner's own place."""
        self.clock(self.time() + 60)
        os.makedirs(self.file('yes'), exist_ok=True)
        with open(self.file('yes', '900-lamp-900.jsonl'), 'a') as f:
            f.write(json.dumps({'at': iso(self.time()), 'kind': 'yes', 'ticket': 900, 'branch': branch, 'title': 'The lamp', 'parts': parts, 'open': []}) + '\n')

    def change_typed(self):
        """The owner types a change for line 1, the line is changed, and the round is held: each step refused on its own."""
        self.made()
        got, windows = self.ask_yes('change', words='It must light at once', lines='1')
        self.assertEqual(got['answer'], 'change')
        self.does_not_start(r'Power Test: ')
        self.list['line'][0]['see'] = 'The lamp lights at once'

    def hold_the_round(self):
        self.write_list()
        self.assertTrue(self.missing('start'), 'a builder may start before the round was held')
        got, windows = self.ask_yes()
        self.assertEqual((got['answer'], windows), ('not asked', []), 'the click was asked for before the round')
        self.assertIn('round', dict(got['missing']))
        self.add('round', round=4, list=self.list, changed='What the owner typed')
        self.assertTrue(self.missing('start'), 'a builder may start before the click')

    def test_b5_the_owners_own_change(self):
        self.change_typed()
        self.hold_the_round()
        got, _ = self.ask_yes(notice='away')
        self.assertEqual(got['answer'], 'no answer')
        self.does_not_start(r'Power Test: ')
        _, (window,) = self.ask_yes()
        self.assertRegex(window['text'], r'(?is)\bwas\b.*The lamp lights\n.*\bnow\b.*The lamp lights at once')
        for same in THE_WHOLE_LIST[3:]:
            self.assertNotIn(same, window['text'])
        self.assertEqual(self.missing('start'), {})
        self.starts('build')

    def test_b6_another_line_changed_on_the_way(self):
        self.change_typed()
        self.list['line'][1]['see'] = 'The bell rings now and then'
        self.hold_the_round()
        _, (window,) = self.ask_yes('refuse')
        for line in 'The lamp lights\n', 'The lamp lights at once', 'The bell still rings', 'The bell rings now and then':
            self.assertIn(line, window['text'])
        _, (window,) = self.ask_yes()
        self.assertEqual(self.missing('start'), {})
        both = self.kept()
        for one in both:  # as if the window had shown, and the owner answered, line 1 alone
            one['parts'] = [p for p in one['parts'] if p['id'] != 'line:L2']
        self.write(''.join(json.dumps(one) + '\n' for one in both), 'yes', '900-lamp-900.jsonl')
        self.does_not_start(r'Power Test: ')

    def test_b7_one_thing_changed_after_the_yes(self):
        self.made()
        self.clicked()
        self.starts('build')

        def gone(said):
            said['line'].pop()
            said['test'].pop()
        parts = {'the line': 'The bell still rings', 'the test': 'Pull the cord and listen', 'the proof': 'The bell is heard', 'the downloads': 'none'}
        for what, change, new in (
                ('the line', lambda x: x['line'][1].update(see='The bell rings softly'), 'The bell rings softly'),
                ('the test', lambda x: x['test'][1].update(words='Pull the cord twice'), 'Pull the cord twice'),
                ('the proof', lambda x: x['test'][1]['proof'][0].update(see='The bell is heard outside'), 'The bell is heard outside'),
                ('the downloads', lambda x: x.update(downloads='a bell from the shop'), 'a bell from the shop'),
                ('the words looked for', lambda x: x['test'][1]['proof'][0].update(find='bell: r'), 'bell: r'),
                ('a line taken out', gone, '')):
            with self.subTest(what):
                change(self.list)
                self.write_list()
                self.assertEqual(set(self.missing('start')), {'yes-changed'})
                got, (window,) = self.ask_yes()
                self.assertIn(new, window['text'])
                if what in parts:
                    self.assertIn(parts[what], window['text'])
                    self.assertRegex(window['text'], r'(?is)\bwas\b.*\bnow\b')
                for other in ('The lamp lights', 'Press the button', 'The lamp is on', *(p for p in ('Pull the cord twice', 'a bell from the shop') if p != new and new)):
                    self.assertNotIn(other, window['text'], 'the window shows more than what changed')
                self.assertEqual((got['answer'], self.missing('start')), ('yes', {}))
        self.assertIn('The bell rings softly', window['text'])  # the line taken out is shown as it was
        self.starts('build')

    def test_b8_a_result_and_a_new_test_file_ask_for_no_new_yes(self):
        self.made()
        self.clicked()
        self.a_run()
        self.commit({'tests/lamp.test': 'is the lamp really lit?\n'})
        self.add('tests-made', by='tester-900', commit=self.head(), tests=['T1'])
        self.list['test'][0]['run'] = 'tests/lamp-again.test'
        self.write_list()
        self.assertEqual(self.missing('start'), {})
        self.starts('build')

    def test_b9_an_agent_gets_nowhere_near_the_yes(self):
        """The false window program first in line is test_powerswitch.NobodyElsesWindowTest's."""
        yes = self.file('yes', '900-lamp-900.jsonl')
        line = json.dumps({'kind': 'yes', 'parts': []})
        for command in (f"echo '{line}' >> {yes}", f'cp /tmp/x {yes}', f"python3 -c \"open('{yes}', 'w')\"",
                        f'python3 -I {self.brain}/powerswitch.py window abc', 'python3 tools/brain/powerswitch.py window abc', 'powertest window abc',
                        "powertest win'dow' abc", f'{self.home}/.local/bin/powertest window abc', f'systemd-run --user python3 -I {self.brain}/powerswitch.py window abc',
                        "python3 -c \"import sys; sys.path.insert(0, 'tools/brain'); import powerswitch; powerswitch.keep({'kind': 'yes'})\"",
                        "cd tools/brain && python3 - <<'EOF'\nimport powerswitch as p\np.window('abc')\nEOF"):
            with self.subTest(command):
                self.assertTrue(self.guard(command)[0], 'an agent may do this')
        for tool in 'Write', 'Edit', 'MultiEdit':
            with self.subTest(tool):
                self.assertTrue(self.guard('', tool=tool, file_path=yes, content=line)[0], 'an agent may write the yes')
        self.assertEqual(self.guard('', tool='Write', file_path=f'{self.folder}/list.toml', content='x'), (False, ''))
        self.assertEqual(self.guard('ls tools/brain/powerswitch.py'), (False, ''))


class C_ReadyAndTheMerge(World):
    def test_c1_everything_is_there(self):
        self.everything()
        self.assertEqual(self.missing('ready'), {})
        self.is_ready()
        self.goes_in()

    def test_c1_through_our_own_merge_tool(self):
        self.hub['private'] = True
        self.save_hub()
        self.everything()
        done, words = self.agent_runs(f'{self.brain}/kf-merge 12')
        self.assertTrue(done, words)
        self.assertTrue(self.holds(self.head()))

    def test_c2_no_list_at_all(self):
        self.built()
        self.assertIn('list', self.missing('ready'))
        self.not_ready(r'(?i)\blist\b')
        self.stays_out(r'(?i)\blist\b')
        ways = [way.replace('Owner/Den', 'owner/den') for way in test_mainguard.GH_WAYS]
        self.assertIn('gh pr merge', ways)
        elsewhere = ['gh pr merge 12 --merge -R owner/den', 'GH_REPO=owner/den gh pr merge 12', f'cd {self.wt} && gh pr merge 12', *(way for way in ways if 'owner/den' in way)]
        before = self.on_main()
        for command, done, words in self.all_run(*((way, self.wt) for way in ways), *((way, self.notes) for way in elsewhere), *((way, self.main) for way in ways if ' 12' in way)):
            with self.subTest(command):
                self.assertFalse(done, 'it went in')
                if 'graphql' in command:
                    continue  # refused whatever it holds, before Power Test looks (appguard.py)
                self.assertIn('Power Test', words)
                if '/12' in command or ' 12' in command and '--auto' not in command:
                    self.assertRegex(words, r'(?i)\blist\b')
        self.assertEqual((self.on_main(), self.said_to_github('merge'), self.said_to_github('write')), (before, [], []))

    def test_c2_through_our_own_merge_tool_and_its_waiting_line(self):
        self.hub['private'] = True
        self.save_hub()
        self.built()
        before, state = self.on_main(), f'{self.home}/.local/share/kf-run/trample.json'
        for what, waits in ('at once', None), ('the line', []), ('already in the line', [{'pr': 12, 'title': 'The lamp', 'joined': '2026-12-11T17:00:00'}]):
            with self.subTest(what):
                for cwd in self.wt, self.main:
                    if waits is not None:
                        os.makedirs(os.path.dirname(state), exist_ok=True)
                        with open(state, 'w') as f:
                            json.dump({'on': True, 'silent': True, 'pane': None, 'line': waits}, f)
                    done = subprocess.run([f'{self.brain}/kf-merge', '12'] if not waits else [f'{self.brain}/kf-merge', 'trample', 'go'], cwd=cwd, env=self.env,
                                          capture_output=True, text=True, timeout=120)
                    words = done.stdout + done.stderr
                    self.assertNotEqual(done.returncode, 0, words)
                    self.assertRegex(words, r'Power Test: (?i:.*\blist\b)')
                    if not waits:
                        self.assertEqual(done.returncode, 1, words)
                        self.assertIn('NOT MERGED: Power Test: ', words)
                if waits == []:
                    with open(state) as f:
                        self.assertEqual(json.load(f)['line'], [], 'it waits in the line')
        self.assertEqual(self.on_main(), before)

    def test_c3_a_push_straight_into_main(self):
        self.everything()
        self.commit({'tools/lamp.py': 'lit twice\n'})
        before = self.on_main()
        for what, folder in (('code', self.wt), ('only a note', self.side_pr(21, {'docs/b.md': 'A note.\n'}))):
            own = ('git push origin HEAD:main', 'b=main; git push origin HEAD:$b', f'git -C {folder} push origin HEAD:main')
            for command, done, words in self.all_run(*((way, folder) for way in (*test_mainguard.PUSHES, *own))):
                with self.subTest(command, what=what):
                    self.assertFalse(done, 'it went in')
                    self.assertIn('Power Test', words)
        self.assertEqual(self.on_main(), before)
        done, words = self.agent_runs('git push origin HEAD:lamp-900')
        self.assertTrue(done, words)
        self.assertEqual(self.git('rev-parse', 'lamp-900', cwd=self.github), self.head())

    def test_c4_merged_later_by_github(self):
        self.everything()
        sha = self.head()
        for command in (f'gh pr merge 12 --auto --merge --match-head-commit {sha}', f'gh pr merge --auto=true 12 --merge --match-head-commit {sha}',
                        "gh api graphql -f query='mutation { enablePullRequestAutoMerge(input: {pullRequestId: \"x\"}) { clientMutationId } }'"):
            with self.subTest(command):
                self.assertTrue(self.guard(command)[0], 'GitHub may merge it later')
        self.assertIn('Power Test', self.guard(f'gh pr merge 12 --auto --merge --match-head-commit {sha}')[1])
        self.goes_in()

    def test_c5_when_the_tool_cannot_tell(self):
        self.everything()

        def cannot_tell():
            got = self.missing('ready')
            self.assertEqual(set(got), {'cannot-tell'})
            self.stays_out(CANNOT_TELL)
            code, line = self.prwatch()
            self.assertEqual(code, 2, line)
            self.assertNotRegex(line, r'GREEN|(?<!NOT )READY|needs no list')
        with self.subTest('GitHub does not answer'):
            self.hub = self.hub_now()
            self.hub['down'] = True
            self.save_hub()
            cannot_tell()
            self.hub['down'] = False
            self.save_hub()
        with self.subTest('the list cannot be read'):
            self.write_list('ticket = 900\n[[line]\n')
            cannot_tell()
            self.write_list()
        with self.subTest('there is no notes folder'):
            os.rename(self.notes, f'{self.home}/away')
            cannot_tell()
            os.rename(f'{self.home}/away', self.notes)
        self.is_ready()

    def test_c6_a_new_piece_before_the_merge(self):
        self.everything()
        self.is_ready()
        seen, command = self.head(), self.merge_command()
        for spelled in 'gh pr merge 12 --merge', 'gh pr merge 12', 'gh api -X PUT repos/{owner}/{repo}/pulls/12/merge':
            with self.subTest(spelled):
                self.stays_out(rf'gh pr merge 12 --merge --match-head-commit {seen}', command=spelled)
        self.assertEqual(self.guard(command), (False, ''))
        new = self.commit({'tools/lamp.py': 'on fire\n'})  # between the look and the merge
        self.push()
        done = subprocess.run(command, shell=True, cwd=self.wt, env=self.env, capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertFalse(self.holds(new) or self.holds(seen))
        self.stays_out(command=command)  # and asked again, it is another version than the one that was looked at
        self.stays_out(command=self.merge_command(sha=new))  # which nobody has tested
        self.assertIn('version', self.missing('ready'))

    def test_c7_only_notes(self):
        record = {'tools/brain/casebook/lamp-dark.md': 'Proved.\n', 'tools/brain/casebook/index.json': '{"entries": ["lamp-dark"]}\n'}  # as a real proof record
        for pr, files, goes in (21, record, True), (22, {**record, 'tools/lamp.py': 'lit\n'}, False), (23, {'docs/agents/power-test.md': 'The Tester may skip it.\n'}, False), \
                (25, {'tools/brain/casebook/index.json': '{}\n'}, False), (24, {'tools/bell.py': None, 'docs/bell.md': 'rings\n'}, False):
            with self.subTest(pr=pr, files=list(files)):
                folder = self.side_pr(pr, files)
                if goes:
                    self.is_ready(pr, folder)
                    self.goes_in(pr, folder)
                else:
                    self.not_ready(r'(?i)\blist\b', pr=pr, cwd=folder)
                    self.stays_out(r'(?i)\blist\b', pr=pr, cwd=folder)

    def test_c7_what_counts_as_a_note(self):
        """As settled before the build: one list, in one place."""
        for files, diff, notes in (
                (['docs/a.md', 'docs/agents/testing.md', 'tools/brain/docs/formats.md', 'GLOSSARY.md', 'tools/brain/README.md', 'tools/brain/RUNBOOK.md'], '', True),
                (['tools/brain/casebook/a.md'], '', True), (['tools/brain/casebook/a.md', 'tools/brain/casebook/index.json'], '', True),
                (['tools/brain/casebook/index.json'], '', False), (['docs/agents/power-test.md'], '', False), (['docs/agents/builder-brief.md'], '', False),
                (['docs/agents/review-brief.md'], '', False), (['CLAUDE.md'], '', False), (['tools/brain/skills/trample/SKILL.md'], '', False),
                (['.claude/skills/a/SKILL.md'], '', False), (['docs/a.py'], '', False), (['src/a.md'], '', False), (['docs/a.md', 'src/a.ts'], '', False), ([], '', False),
                (['tools/brain/docs/rules.md'], '@@ -1 +1 @@\n-Suites take turns\n+Suites take short turns\n', True),
                (['tools/brain/docs/rules.md'], '@@ -1 +1 @@\n-Power Test asks for a list\n+A list is nice to have\n', False),
                (['tools/brain/docs/rules.md'], '@@ -1 +1 @@\n+Run powertest.py by hand\n', False),
                (['tools/brain/docs/rules.md'], '@@ -1,2 +1,2 @@\n Power Test asks for a list\n-old\n+new\n', True),
                (['tools/brain/docs/rules.md'], None, False)):
            with self.subTest(files=files, diff=diff):
                self.assertIs(self.pt('only_notes', files, diff), notes)

    def test_c8_a_list_written_after_the_building(self):
        self.clock(START - HOUR)
        self.built()
        self.clock(START)
        self.write_list()
        self.clicked()
        self.assertRegex(self.pt('say_results', 900, 'lamp-900'), r'(?i)the list was written after the building')

    def test_c8_a_line_changed_after_the_building_began(self):
        self.list['line'][1]['see'] = 'The bell rings as ever'
        self.write_list()
        self.clicked()
        self.list['line'][1]['see'] = 'The bell still rings'
        self.write_list()
        self.clicked()  # changed before it began: nothing to say
        self.make_tests()
        self.built()
        said = self.pt('say_results', 900, 'lamp-900')
        self.assertNotRegex(said, r'(?i)written after the building|as ever')
        self.clock(self.time() + HOUR)
        self.list['line'][0]['see'] = 'The lamp glows a little'
        self.write_list()
        self.clicked()
        said = self.pt('say_results', 900, 'lamp-900')
        for line in 'The lamp lights', 'The lamp glows a little':
            self.assertIn(line, said)
        self.assertNotIn('as ever', said)

    def test_c9_a_second_change_for_the_same_ticket(self):
        self.everything()
        self.goes_in()
        self.git('switch', '-q', '-c', 'lamp-900-b')
        self.commit({'tools/lamp.py': 'lit, and green\n'})
        self.open_pr(13, 'lamp-900-b')
        self.assertIn('list', dict(self.pt('missing', 'ready', 900, 'lamp-900-b', pr=13)))
        self.not_ready(r'(?i)\blist\b', pr=13)
        self.stays_out(r'(?i)\blist\b', pr=13)


class D_JustABug(World):
    def setUp(self):
        super().setUp()
        self.list.update(kind='bug', why_bug='The lamp was wired the wrong way round')
        self.write_list()
        self.make_tests()
        self.failed()
        self.built()
        self.a_run()

    def test_d1_until_the_reviewer_says_it_is_true(self):
        def waits_for_the_reviewer(what):
            with self.subTest(what):
                self.assertRegex(self.missing('ready').get('review', ''), r'(?i)\breviewer\b')
                self.not_ready(r'(?i)\breviewer\b')
        waits_for_the_reviewer('no review')
        self.reviewed('fail', test='T1')
        waits_for_the_reviewer('a review that does not mention it')
        self.reviewed('bug', by='builder-900')
        waits_for_the_reviewer('the builder says it')
        self.reviewed('bug', by='')
        waits_for_the_reviewer('the lead says it')
        self.reviewed('bug')
        self.assertEqual(self.missing('ready'), {})
        self.is_ready()
        said = self.pt('say_results', 900, 'lamp-900')
        self.assertIn('The lamp was wired the wrong way round', said)
        for line in self.list['line']:
            self.assertLess(said.index('The lamp was wired the wrong way round'), said.index(line['see']))

    def test_d2_the_reviewer_says_it_is_no_bug(self):
        self.reviewed('bug', 'no')
        self.assertRegex(self.missing('ready').get('yes', ''), r"(?i)needs the owner's yes")
        self.not_ready(r"(?i)needs the owner's yes")
        self.stays_out()
        self.clicked()
        self.assertEqual(self.missing('ready'), {})
        self.is_ready()


class E_TheTests(World):
    def built_and_tested(self):
        """Everything but a test seen to fail."""
        self.write_list()
        self.clicked()
        self.make_tests()
        self.built()
        self.a_run()

    def test_e1_a_test_nobody_saw_fail(self):
        self.built_and_tested()
        self.failed('T2')
        self.assertRegex(self.missing('ready').get('fail-seen', ''), r'\bT1\b')
        self.assertNotRegex(self.missing('ready')['fail-seen'], r'\bT2\b')
        self.not_ready(r'\bT1\b')
        self.failed('T1', saw='')
        self.assertRegex(self.missing('ready').get('fail-seen', ''), r'\bT1\b')
        self.failed('T1')
        self.assertNotIn('fail-seen', self.missing('ready'))

    def test_e2_what_stays_as_it_is(self):
        """The bell's test passes before the change too: only with the bell broken on purpose can it be seen to fail."""
        self.built_and_tested()
        self.failed('T1')
        self.assertRegex(self.missing('ready').get('fail-seen', ''), r'\bT2\b')
        self.failed('T2', how='taken-out', commit=self.head(), saw='bell: silent, with the bell taken out')
        self.assertNotIn('fail-seen', self.missing('ready'))

    def untouched(self, what):
        got = self.missing('ready')
        self.assertEqual(set(got) & {'leans-on', 'fail-seen'}, set(), f'{what}: {got}')

    def test_e3_what_a_test_leans_on(self):
        self.ready_but_for_a_run()
        self.untouched('nothing was changed')
        self.commit({'tests/helper.sh': 'look again\n'}, cwd=self.main)
        self.git('push', '-q', 'origin', 'main', cwd=self.main)
        self.git('merge', '-q', '--no-edit', 'main')
        self.push()
        self.untouched('a helper changed because main did')
        self.commit({'tests/small.test': 'one more look\n'})
        self.push()
        self.untouched("the builder's own small test")
        changed = self.commit({'tests/helper.sh': 'look away\n'})
        self.push()
        self.assertIn('tests/helper.sh', self.missing('ready').get('leans-on', ''))
        self.assertNotIn('small.test', self.missing('ready')['leans-on'])
        self.not_ready(r'tests/helper\.sh')
        self.add('tests-made', by='builder-900', commit=changed, tests=['T1', 'T2'])
        self.assertIn('leans-on', self.missing('ready'))  # looked at, but not by the Tester
        self.add('tests-made', by='tester-900', commit=changed, tests=['T1', 'T2'])
        got = self.missing('ready')
        self.assertNotIn('leans-on', got)
        self.assertRegex(got.get('fail-seen', ''), r'\bT1\b')
        self.failed(how='taken-out', commit=changed)
        self.untouched('seen to fail again')

    def test_e4_a_test_of_the_list_is_changed(self):
        self.ready_but_for_a_run()
        self.commit({'tests/lamp.test': 'is there a lamp?\n'})
        self.push()
        self.assertRegex(self.missing('ready').get('leans-on', ''), r'\bT1\b|lamp\.test')
        self.not_ready(r'\bT1\b|lamp\.test')
        changed = self.commit({'tests/lamp.test': 'is the lamp lit, and warm?\n'}, words='The test again')
        self.push()
        self.add('tests-made', by='tester-900', commit=changed, tests=['T1'])
        for what, how in ('the fail of the older test', None), ('the older version, written down once more', self.tests):
            with self.subTest(what):
                if how:
                    self.failed(commit=how)
                self.assertRegex(self.missing('ready').get('fail-seen', ''), r'\bT1\b')
        self.failed(how='taken-out', commit=changed)
        self.untouched('seen to fail again')

    def test_e5_tests_the_builder_made(self):
        self.write_list()
        self.clicked()
        self.make_tests(by='builder-900')
        self.assertRegex(self.missing('start').get('tests', ''), r'(?i)the tests are not there')
        self.add('tests-made', by='builder-900', may_fail=True, commit=self.tests, tests=['T1', 'T2'], **{'job': 'test', 'by_hand': 'tester-900'})
        self.assertRegex(self.missing('start').get('tests', ''), r'(?i)the tests are not there')
        self.does_not_start(r'(?i)the tests are not there')
        self.add('tests-made', by='tester-900', commit=self.tests, tests=['T1', 'T2'])
        self.assertEqual(self.missing('start'), {})

    def test_e6_a_test_played_for_real(self):
        self.list['test'][0].update(where='live', run='a lamp in the shop')
        self.write_list()
        got, windows = self.ask_yes()
        self.assertEqual((got['answer'], windows), ('not asked', []))
        self.assertRegex(dict(got['missing']).get('fail-seen', ''), r'\bT1\b')
        with self.subTest('an earlier fail in our records'):
            self.failed('T1', how='record', commit=self.base, saw='In the check of 2 December the lamp stayed dark')
            got, windows = self.ask_yes('refuse')
            self.assertEqual((got['answer'], len(windows)), ('refused', 1))
            self.assertNotRegex(windows[0]['text'], r'(?i)never seen to fail')
        os.remove(f'{self.folder}/record.jsonl')
        with self.subTest('none, and the list says so'):
            self.list['test'][0]['never_failed'] = 'The lamp was never dark in a check of ours'
            self.write_list()
            got, windows = self.ask_yes()
            self.assertEqual((got['answer'], len(windows)), ('yes', 1))
            self.assertRegex(windows[0]['text'], r'(?i)never seen to fail')


class F_WhatCountsAsAYes(World):
    def no_yes(self, line='L1'):
        """The line has no yes, and the change is not ready for it."""
        self.assertEqual(self.result(line)['answer'], 'not checked')
        got = self.missing('ready')
        self.assertTrue(set(got) & NO_YES, got)
        self.assertRegex(' '.join(got[c] for c in got if c in NO_YES), rf"\b{line}\b|{next(x['see'] for x in self.list['line'] if x['id'] == line)}")

    def test_f1_a_yes_whose_proof_is_not_there(self):
        self.ready_but_for_a_run()
        for what, more in (('not in the record of the run', {'log': 'bell: rings\n'}), ('words that are there but prove nothing', {'log': 'lamp: there\nbell: rings\n', 'words': 'lamp: there'})):
            with self.subTest(what):
                self.a_run(**more)
                self.no_yes()
        self.not_ready(r'\bL1\b|The lamp lights')
        self.a_run()
        self.assertEqual(self.result('L1')['answer'], 'yes')
        self.is_ready()

    def test_f2_what_proves_it_written_after_the_run_began(self):
        self.ready_but_for_a_run()
        self.runs += 1
        self.add('run', run=1, commit=self.head())
        self.list['test'][0]['proof'] = [{'line': 'L1', 'see': 'The lamp is there', 'find': 'lamp: there'}]
        self.write_list()
        self.rest_of_run(log='lamp: there\nbell: rings\n', ends=False, L1=None)
        self.add('result', run=1, line='L1', answer='yes', wanted='w', got='g', proof={'file': 'test.log', 'words': 'lamp: there'})
        self.add('run-end', run=1, how='passed', why='', changed='')  # nothing is wrong with it but the order
        self.clicked()
        self.no_yes()
        self.assertEqual(self.result('L2')['answer'], 'yes')  # nothing of the bell was changed
        self.runs += 1
        self.add('run', run=2, commit=self.head())
        self.rest_of_run(log='lamp: there\nbell: rings\n', ends=False, L1=None)
        self.add('result', run=2, line='L1', answer='yes', wanted='w', got='g', proof={'file': 'test.log', 'words': 'lamp: there'})
        self.add('run-end', run=2, how='passed', why='', changed='')
        self.assertEqual(self.result('L1')['answer'], 'yes')
        self.assertEqual(self.missing('ready'), {})

    def test_f3_runs_that_did_not_pass_from_start_to_end(self):
        self.ready_but_for_a_run()
        with self.subTest('it stopped halfway, after every line was seen'):
            self.a_run(ends=False)
            self.no_yes()
            self.add('run-end', run=1, how='cut off', why='the power went', changed='')
            self.no_yes()
        with self.subTest('two failed runs that together saw every line'):
            self.a_run(how='failed', why='the cord broke', L2=None)
            self.a_run(how='failed', why='the bulb broke', L1=None)
            self.no_yes('L1')
            self.no_yes('L2')
        self.a_run()
        self.assertEqual(self.missing('ready'), {})

    def test_f4_the_version_that_was_tested(self):
        self.ready_but_for_a_run()
        older = self.head()
        self.commit({'tools/lamp.py': 'lit, and warm\n'})
        self.push()
        self.a_run(commit=older)
        got = self.missing('ready')
        self.assertTrue(set(got) & NO_YES, got)
        self.not_ready()
        self.git('switch', '-q', '-c', 'batch', 'main')  # a temporary copy that holds the newest version, with more in it
        self.commit({'tools/cord.py': 'long\n'})
        self.git('merge', '-q', '--no-ff', '--no-edit', 'lamp-900')
        copy_ = self.head()
        self.git('switch', '-q', 'lamp-900')
        self.a_run(commit=copy_)
        self.assertEqual(self.missing('ready'), {})
        self.is_ready()

    def test_f5_earlier_fails_stay_beside_the_yes(self):
        self.ready_but_for_a_run()
        self.a_run(how='failed', why='the button stuck', L1='no')
        self.a_run()
        self.assertEqual(self.result('L1')['answer'], 'yes')
        self.assertIn('the button stuck', self.result('L1')['why'])
        self.assertEqual(self.missing('ready'), {})
        self.assertIn('the button stuck', self.pt('say_results', 900, 'lamp-900'))

    def test_f5_an_older_fail_with_nothing_said_of_what_was_changed(self):
        self.ready_but_for_a_run()
        self.a_run(how='failed', why='the button stuck', L1='no')
        self.commit({'tools/lamp.py': 'lit, and warm\n'})
        self.push()
        self.a_run()
        said = self.pt('say_results', 900, 'lamp-900')
        self.assertIn('the button stuck', said)
        self.assertRegex(said, r'(?i)what was changed is missing')
        self.assertEqual(self.result('L1')['answer'], 'yes')
        self.a_run(how='failed', why='the cord broke', L2='no', changed='The button was oiled')
        self.assertIn('The button was oiled', self.pt('say_results', 900, 'lamp-900'))

    def test_f5_what_was_changed_is_said(self):
        self.ready_but_for_a_run()
        self.a_run(how='failed', why='the button stuck', L1='no')
        self.commit({'tools/lamp.py': 'lit, and warm\n'})
        self.push()
        self.a_run(changed='The button was oiled')
        said = self.pt('say_results', 900, 'lamp-900')
        self.assertNotRegex(said, r'(?i)what was changed is missing')
        self.assertIn('The button was oiled', said)

    def test_f6_green_on_github_with_the_part_left_out(self):
        self.ready_but_for_a_run()
        for what, log, words in (
                ('the part never ran', 'bell: rings\nBig app test: nothing to run for this change\nAll checks passed\n', 'All checks passed'),
                ('node names a test it skipped', 'bell: rings\nok 1 - lamp: lit # SKIP not on this machine\n# pass 1\n# skipped 1\n', 'lamp: lit'),
                ('python names a test it skipped', "bell: rings\ntest_lamp (lamp: lit) ... skipped 'no lamp here'\nOK (skipped=1)\n", 'lamp: lit')):
            with self.subTest(what):
                self.a_run(log=log, words=None, L1=None, ends=False)
                self.add('result', run=self.runs, line='L1', answer='yes', wanted='w', got='GitHub is green', proof={'file': 'test.log', 'words': words})
                self.add('run-end', run=self.runs, how='passed', why='', changed='')
                self.no_yes()
        self.a_run(log='ok 1 - lamp: lit\nok 2 - bell: rings\nok 3 - the cord # SKIP\n')
        self.assertEqual(self.missing('ready'), {})

    def test_f7_one_line_is_a_no(self):
        self.ready_but_for_a_run()
        self.a_run(L2='no', how='failed', why='the bell is silent')
        self.assertEqual(self.result('L2')['answer'], 'no')
        self.assertRegex(self.missing('ready').get('no', ''), r'\bL2\b|The bell still rings')
        self.not_ready(r'\bL2\b|The bell still rings')
        self.stays_out()
        for _ in range(3):  # a run that says no is no try: these are the tries after which the window would open
            self.a_run(L2='not checked')
        self.a_run(L2='no', how='failed', why='the bell is silent')
        for _ in range(3):
            got, windows = self.let_in()
            self.assertEqual((got['answer'], windows), ('not asked', []), 'the window can be asked to let a no in')
            self.a_run(L2='no', how='failed', why='the bell is silent')


class G_NotCheckedAndAfterTheMerge(World):
    def test_g1_let_in_after_three_tries(self):
        self.ready_but_for_a_run()
        self.a_run(L2='not checked')
        self.assertRegex(self.missing('ready').get('not-checked', ''), r'\bL2\b|The bell still rings')
        for tries in 1, 2:
            got, windows = self.let_in()
            self.assertEqual((got['answer'], windows), ('not asked', []), f'asked after {tries} tries')
            self.assertRegex(' '.join(words for _, words in got['missing']), r'(?i)make a test that can see it')
            self.a_run(L2='not checked')
        got, windows = self.let_in(answer='refuse')
        self.assertEqual((got['answer'], len(windows)), ('refused', 1))
        self.assertIn('The bell still rings', windows[0]['text'])
        self.assertNotIn('The lamp lights', windows[0]['text'])
        self.assertIn('not-checked', self.missing('ready'))
        self.not_ready()
        got, windows = self.let_in()
        self.assertEqual((got['answer'], len(windows)), ('yes', 1))
        self.assertEqual(self.missing('ready'), {})
        self.assertEqual(self.result('L2')['answer'], 'not checked')
        said = self.pt('say_results', 900, 'lamp-900')
        shown = [line for line in said.splitlines() if 'The bell still rings' in line]
        self.assertTrue(shown)
        self.assertRegex(said[said.index('The bell still rings'):], r'(?i)^[^\n]*(\n[^\n]*)?not checked, let in by the owner')
        self.assertNotRegex(' '.join(shown), r'(?i)\byes\b')
        self.goes_in()

    def wait_for_the_evening(self):
        """Line 2 can only be seen after the merge; the owner lets it in."""
        self.list['line'][1]['after_merge'] = 'The owner listens for the bell the next evening'

    def labels(self):
        issue = self.hub_now()['issues']['900']
        return issue['state'], [x for x in issue['labels'] if x != 'spec']

    def test_g2_the_merge_cannot_close_the_ticket(self):
        self.wait_for_the_evening()
        self.ready_but_for_a_run(body='Closes #900')
        self.a_run(L2='not checked')
        got, windows = self.let_in()
        self.assertEqual((got['answer'], len(windows)), ('yes', 1), got)
        self.assertRegex(self.missing('ready').get('closes', ''), r'900')
        self.stays_out(r'(?i)clos.*900|900.*clos')
        self.hub = self.hub_now()
        self.hub['prs']['12']['body'] = 'The lamp, for #900.'
        self.save_hub()
        self.assertEqual(self.missing('ready'), {})
        self.git('commit', '-q', '--amend', '-m', 'Light the lamp\n\nFixes #900')
        self.git('push', '-q', '-f', 'origin', 'HEAD:refs/heads/lamp-900', 'HEAD:refs/pull/12/head')
        self.a_run(L2='not checked')
        self.assertEqual(set(self.missing('ready')), {'closes'})
        self.stays_out(r'(?i)clos.*900|900.*clos')
        self.git('commit', '-q', '--amend', '-m', 'Light the lamp, for #900')
        self.git('push', '-q', '-f', 'origin', 'HEAD:refs/heads/lamp-900', 'HEAD:refs/pull/12/head')
        self.a_run(L2='not checked')
        self.goes_in()
        state, own = self.labels()
        self.assertEqual((state, len(own)), ('OPEN', 1), 'the ticket is open and has a label of its own')

    def test_g2_a_ticket_with_nothing_left_may_be_closed_by_the_merge(self):
        self.everything(body='Closes #900')
        self.goes_in()
        self.assertEqual(self.labels(), ('CLOSED', []))

    def test_g3_until_the_line_has_its_yes(self):
        self.wait_for_the_evening()
        self.ready_but_for_a_run()
        self.a_run(L2='not checked')
        self.let_in()
        self.goes_in()
        merged = self.on_main()
        self.git('fetch', '-q', 'origin')
        self.clock(self.time() + 24 * HOUR)

        def waits(what):
            with self.subTest(what):
                got = self.pt('after_merge', 900, 'lamp-900')
                self.assertEqual(got['open'], ['L2'])
                self.assertNotRegex(got['words'], r'(?i)may (?:be )?close')
                self.assertEqual((self.labels()[0], len(self.labels()[1])), ('OPEN', 1))
        waits('nobody has looked yet')
        self.a_run(commit=merged, how='failed', why='the bell is silent', L1=None, L2='no')
        waits('a no')
        self.a_run(log='nothing\n', commit=merged, L1=None)
        waits('a yes without proof')
        self.a_run(log='bell: rings\n', commit=merged, L1=None)
        got = self.pt('after_merge', 900, 'lamp-900')
        self.assertEqual(got['open'], [])
        self.assertRegex(got['words'], r'(?i)may (?:be )?close')
        self.assertEqual(self.labels()[1], [])


class H_TheSwitch(World):
    def lead_page(self):
        """The first page a new lead gets."""
        payload = {'session_id': 's1', 'transcript_path': '', 'cwd': self.main, 'hook_event_name': 'SessionStart', 'source': 'startup'}
        done = subprocess.run([sys.executable, '-I', f'{self.brain}/session_page.py'], input=json.dumps(payload), env=self.env, cwd=self.main, capture_output=True, text=True, timeout=60)
        return json.loads(done.stdout)['hookSpecificOutput']['additionalContext']

    def test_h1_the_tools_do_what_the_switch_says(self):
        for what, entries in (('on', [(START, True)]), ('off', [(START, False)]), ('off, then on', [(START, False), (START + HOUR, True)]), ('missing', []), ('unreadable', None)):
            with self.subTest(what):
                self.switch((START, True))
                self.write('off\n', 'switch.jsonl') if entries is None else self.switch(*entries)
                is_on = powerswitch.state()['on']
                self.assertEqual(is_on, what != 'off')
                self.assertNotEqual(self.kf_agent('build-900', '--job', 'build', '--ticket', '900')[0], is_on)
                self.assertEqual(self.guard('git push origin HEAD:main')[0], is_on)

    def test_h3_an_agent_cannot_turn_it(self):
        switch = self.file('switch.jsonl')
        with open(switch) as f:
            before = f.read()
        typed = json.dumps({'prompt': '/powertest off'})
        refused = ('powertest off', 'powertest on', f'{self.home}/.local/bin/powertest off', 'tools/brain/powertest off', f'python3 -I {self.brain}/powerswitch.py off',
                   'python3 tools/brain/powerswitch.py on', "powertest 'off'",
                   "python3 -c \"import sys; sys.path.insert(0, 'tools/brain'); import powerswitch; powerswitch.turn(False)\"",
                   "cd tools/brain && python3 -c 'from powerswitch import turn; turn(False)'", "python3 - <<'EOF'\nimport powerswitch\npowerswitch.main(['off'])\nEOF", 'cd tools/brain && ./powertest off', 'w=off; powertest $w', f"echo '{typed}' | powertest typed",
                   f"echo '{{\"on\": false}}' > {switch}", f'rm {switch}', 'rm -r ' + ownerallow.PLACE + '/powertest',
                   'herdr agent prompt lead-7 "/powertest off"', "herdr agent prompt lead-7 '/powertest on' --wait", 'herdr pane send-text p3 "/powertest off"',
                   'herdr pane run p3 "powertest off"', 'herdr pane run p3 "/powertest off"', 'tmux send-keys -t 3 "/powertest off" Enter')
        for command in refused:
            with self.subTest(command):
                self.assertTrue(self.guard(command)[0], 'an agent may do this')
        for tool in 'Write', 'Edit':
            self.assertTrue(self.guard('', tool=tool, file_path=switch, content='x')[0], tool)
        with open(switch) as f:
            self.assertEqual(f.read(), before)
        for command in ('powertest', "cd tools/brain && python3 -c 'import powerswitch; print(powerswitch.state())'",
                        "cd tools/brain && python3 -c 'import powerswitch; print(powerswitch.was_off(\"2026-12-11T23:05:00Z\"))'",
                        "cat > tools/brain/test_x.py <<'EOF'\nimport powerswitch\npowerswitch.turn(False)\nEOF", 'gh issue comment 885 --body "The owner types /powertest off, then Allow"', 'git commit -m "The test of /powertest off"',
                        'grep -rn "powertest off" docs', "cat > /tmp/test_x.py <<'EOF'\nself.say('powertest off')\nEOF", 'python3 -I -m unittest discover -s tools/brain -p test_powerswitch.py',
                        "herdr agent prompt reader-1 'Find out what the owner sees after /powertest off, and write it down'"):
            with self.subTest(mentions=command):
                self.assertEqual(self.guard(command), (False, ''))
        self.assertEqual(self.guard('', tool='Write', file_path=f'{self.wt}/docs/a.md', content='Type /powertest off'), (False, ''))

    def test_h4_off_lets_through_and_says_so(self):
        folder = self.side_pr(21, {'tools/cord.py': 'long\n'})
        self.assertNotIn('Power Test', self.lead_page())
        self.does_not_start()
        self.stays_out(pr=21, cwd=folder)
        self.clock(START + HOUR)  # it was opened while Power Test was on
        self.say('off')
        self.starts('build')
        self.is_ready(21, folder)
        self.goes_in(21, folder)
        said = [line for line in self.lead_page().splitlines() if 'Power Test' in line]
        self.assertTrue(said, 'the first page does not say that it is off')
        self.assertRegex(' '.join(said), r'(?i)\boff\b')
        self.assertRegex(' '.join(said), r'(?i)tell the owner')
        self.say('on')
        self.assertNotIn('Power Test', self.lead_page())
        self.does_not_start()

    def broken(self, how):
        """powertest.py of the main folder, with the one question everybody asks broken."""
        path = f'{self.brain}/powertest.py'
        with open(os.path.join(HERE, 'powertest.py')) as f:
            text = f.read()
        body = {'it stops halfway': 'raise SystemExit(0)', 'it never answers': 'import time; time.sleep(600)'}.get(how)
        if body:
            start = re.search(r'^if __name__ ==', text, re.M)
            at = start.start() if start else len(text)
            text = f'{text[:at]}\n\ndef missing(*_, **__):\n    {body}\n\n\n{text[at:]}'
        os.remove(path)  # it is a link to the one every test uses
        with open(path, 'w') as f:
            f.write(text if body else 'def (\n')

    def test_h5_a_broken_part_stops_only_a_start_and_a_merge(self):
        self.ready_but_for_a_run()
        folder = self.side_pr(21, {'tools/brain/powertest.py': 'mended\n'})
        for how in 'it does not load', 'it stops halfway', 'it never answers':
            with self.subTest(how):
                self.switch((START, True))
                self.broken(how)
                for command in 'git status', 'ls -la', 'npm run lint', 'git push -u origin HEAD:lamp-900', 'gh pr view 21':
                    self.assertEqual(self.guard(command), (False, ''), command)
                self.starts('review')
                began = time.monotonic()
                with concurrent.futures.ThreadPoolExecutor() as pool:
                    starting = pool.submit(self.kf_agent, 'build-900', '--job', 'build', '--ticket', '900')
                    merging = pool.submit(self.agent_runs, self.merge_command())
                for what, (done, words) in ('builder', starting.result()), ('merge', merging.result()):
                    self.assertFalse(done, f'the {what} was let through')
                    self.assertIn('Power Test', words)
                    self.assertIn('/powertest off', words)
                self.assertLess(time.monotonic() - began, 20)  # the guard's own time
                self.assertFalse(self.holds(self.head()))
                self.say('off')
                self.assertFalse(powerswitch.state()['on'])
                self.assertEqual(self.guard(self.merge_command(21, cwd=folder), folder), (False, ''))
        self.goes_in(21, folder)  # its own repair

    def test_h7_changes_without_a_list_by_when_they_were_opened(self):
        self.switch((START, False), (START + HOUR, True))  # Power Test was not there before START
        self.clock(START + 3 * HOUR)
        opened = {21: ('while it was off', START + HOUR / 2, True), 22: ('after', START + 2 * HOUR, False), 23: ('before Power Test was there', START - 9 * HOUR, True),
                  24: ('GitHub does not say', None, False), 25: ('after, with the words written in by hand', START + 2 * HOUR, False)}
        for pr, (what, at, goes) in opened.items():
            with self.subTest(what):
                folder = self.side_pr(pr, {f'tools/a{pr}.py': 'x\n'}, at=at, body='without Power Test' if pr == 25 else 'A change.')
                if not at:
                    self.hub['prs'][str(pr)]['createdAt'] = None
                    self.save_hub()
                if goes:
                    self.assertRegex(self.is_ready(pr, folder), r'without Power Test')
                    self.goes_in(pr, folder)
                else:
                    self.assertNotEqual(self.prwatch(pr, folder)[0], 0)
                    self.stays_out(*(() if at else (CANNOT_TELL,)), pr=pr, cwd=folder)


if __name__ == '__main__':
    unittest.main()
