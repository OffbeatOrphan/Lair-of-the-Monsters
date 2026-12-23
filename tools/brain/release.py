"""The owner's commands (#1285, spec #1273): each word is one step of a Version on its way to the app's public repo. Only the owner
types them (rules.md, "Only the owner pushes to the app's public repo"):

    ck-owner python3 -I tools/brain/release.py open 0.9.0       the proven copy goes to a branch, with its pull request. Again on the same
                                                          copy: the failed tests start again. On a new one: it takes the old one's place
    ck-owner python3 -I tools/brain/release.py ship 0.9.0       the copy that passed GitHub's tests goes to main, its branch goes, and
                                                          it gets the tag v0.9.0, from which GitHub builds the draft
    ck-owner python3 -I tools/brain/release.py sign 0.9.0       in the owner's own terminal: searches the draft, asks the signing password,
                                                          signs, and saves the draft here for the blank machine's test
    ck-owner python3 -I tools/brain/release.py finish 0.9.0     once that test passed: puts the signature on the draft and searches it a last
                                                          time. Again after any change of the draft
    ck-owner python3 -I tools/brain/release.py withdraw 0.9.0   takes the branch and the pull request away, before the copy is in main
    python3 -I tools/brain/release.py open 0.9.0 --practice     needs no key and changes nothing: the checks and the plan. Agents may run it

Exit 0: all of it is done (in practice: could be). 1: stopped, and it says what was and was not done. 2: the line is wrong.

Each word makes its checks and stops at the first that says no, with nothing changed; prints its plan; does its steps in order,
passing over what is done already, so the same line typed again after a stop goes on where it was; and its last line, `Next:`,
says what comes next and who does it. "Cannot tell" is a no.

A new word is one Word in WORDS: `plan(job)` makes its checks (raising Stop) and returns its Steps, and each Step says how to see that
it is done already. All that changes something goes through `change`, which practice cannot pass. appguard.py refuses agents every word.
"""
import argparse
import contextlib
import dataclasses
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(os.path.dirname(HERE)), 'release')]  # python3 -I leaves them off
import appguard  # noqa: E402
import apppush  # noqa: E402
import cleancopy  # noqa: E402
import cleansearch  # noqa: E402
import copyproof  # noqa: E402
import freshfolder  # noqa: E402
import lookout  # noqa: E402
import prwatch  # noqa: E402
import signversion  # noqa: E402  the signature, the draft as it was signed, and the last search
import versionfile  # noqa: E402

REPO = versionfile.REPO
PAGE = f'https://github.com/{REPO}'
TOOL = 'python3 -I tools/brain/release.py'
NUMBER = re.compile(r'[0-9]+\.[0-9]+\.[0-9]+(-test\.[0-9]+)?')
KEYS = ('GH_TOKEN', 'GITHUB_TOKEN')
PAUSE = 5  # seconds between the plan and the first step, to stop it
LOOK = 15 * 60  # seconds that a kept look of the lookout counts for `ship`: a comment or a text can change without a push
LONGEST = 600  # seconds for one answer from git: the check before the push reads the whole copy
AGAIN = 'Next: the AI reads this and puts it right. Then you type the same line again; it goes on where it was.'


class Stop(Exception):
    """Why it goes no further, in plain words; `then`: the last line, what comes next and who does it."""

    def __init__(self, why, then=AGAIN):
        super().__init__(why)
        self.then = then


@dataclasses.dataclass
class Step:
    what: str  # as the plan says it
    done: Callable  # () -> whether it is done already, asked of GitHub at that moment
    do: Callable


@dataclasses.dataclass
class Word:
    title: str
    plan: Callable  # (job) -> its Steps, once every check said yes
    then: Callable  # (job) -> the lines after the last step
    unseen: str  # what practice cannot check
    where: str = ''  # where the owner types it, when not in the session


@dataclasses.dataclass
class Job:
    """One word on one Version, and what its checks found."""
    word: str
    number: str
    practice: bool
    copy: str = ''  # the commit that goes out
    main: str = ''  # the public main's
    there: str = ''  # the branch's at the start; '' when there is none
    tests: str = ''  # of `copy`, on GitHub: '', 'running', 'failed' or 'passed'
    seen: set = dataclasses.field(default_factory=set)  # withdraw: the commits that were public
    pages: list = dataclasses.field(default_factory=list)  # withdraw: the numbers of their pull requests

    @property
    def folder(self):
        return os.path.expanduser(cleancopy.FOLDER)

    @property
    def branch(self):
        return f'version-{self.number}'  # never main, whatever the number: NUMBER

    @property
    def ref(self):
        return f'refs/heads/{self.branch}'

    @property
    def tag(self):
        return f'refs/tags/{versionfile.tag(self.number)}'

    @property
    def name(self):
        return f'{cleancopy.APP_NAME} {self.number}'

    def line(self, word=None):
        return f'ck-owner {TOOL} {word or self.word} {self.number}'


# --------------------------------------------------------------------------- git and GitHub

def git(job, *args):
    env = {**os.environ, 'GIT_TERMINAL_PROMPT': '0', 'GIT_OPTIONAL_LOCKS': '0', 'LC_ALL': 'C'}
    try:
        r = subprocess.run(['git', '-C', job.folder, *args], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors='replace',
                           timeout=LONGEST)
    except subprocess.TimeoutExpired:
        raise Stop(f'git {args[0]} gave no answer in {LONGEST // 60} minutes.') from None
    if r.returncode:
        raise Stop(f"git {args[0]} did not work: {r.stderr.strip() or 'it gave no reason'}")
    return r.stdout


def gh(*args):
    try:
        return prwatch.gh(list(args))
    except prwatch.GhError as e:
        raise Stop(f'GitHub did not do it, or gave no answer: {e}') from None


def ask(path):
    return json.loads(gh('api', f'repos/{REPO}/{path}'))


def change(job, tool, *args, may):
    """The one way to change anything. `may`: what the owner's key must be allowed to write for it, as GitHub's page of their keys names it."""
    if job.practice:
        raise AssertionError('practice changes nothing')
    try:
        tool(*args)
    except Stop as e:
        if re.search(r'resource not accessible|refusing to allow|permission.*denied|(?:HTTP|error:) 403\b|must have admin', str(e), re.I):
            needs = ' and '.join(f'"{name}: read and write"' for name in may)
            raise Stop(f'{e}\nYour key may not do this yet.', f"Next: you give your key {needs} on GitHub's page of your keys. Then you type the same line again.") from None
        raise


@contextlib.contextmanager
def without_key():
    """The Lair is asked as in a session: the owner's key is for the app's repo."""
    kept = {k: os.environ.pop(k) for k in KEYS if k in os.environ}
    try:
        yield
    finally:
        os.environ.update(kept)


def heads(job):
    """{'main' or the Version's branch: its commit} on GitHub now."""
    out = {}
    for row in git(job, 'ls-remote', 'origin', 'refs/heads/main', job.ref).splitlines():
        sha, ref = row.split('\t')
        out[ref.removeprefix('refs/heads/')] = sha
    if 'main' not in out:
        raise Stop("GitHub does not say what is in the public repo's main.")
    return out


def pulls(job):
    """The pull requests from the Version's branch, open and closed, newest first."""
    found = ask(f"pulls?head={REPO.partition('/')[0]}:{job.branch}&base=main&state=all&per_page=100")
    return sorted((p for p in found if p['head']['ref'] == job.branch), key=lambda p: p['number'], reverse=True)


def open_pulls(job):
    return [p for p in pulls(job) if p['state'] == 'open']


def runs(job):
    """The newest run of each of GitHub's tests on the copy: (still running, failed, all). Those of a pull request only."""
    answer = ask(f'actions/runs?head_sha={job.copy}&event=pull_request&per_page=100')
    if answer['total_count'] > len(answer['workflow_runs']):
        raise Stop('GitHub did not name all the tests of this copy.')
    newest = {}
    for run in sorted(answer['workflow_runs'], key=lambda r: r['id']):
        if run['head_sha'] == job.copy and run['event'] == 'pull_request':
            newest[run['workflow_id']] = run
    running = [r for r in newest.values() if r['status'] != 'completed']
    failed = [r for r in newest.values() if r['status'] == 'completed' and r['conclusion'] not in ('success', 'skipped', 'neutral')]
    return running, failed, list(newest.values())


def in_main(sha):
    """Whether the public main holds this commit."""
    said = gh('api', f'repos/{REPO}/compare/main...{sha}', '--jq', '.status').strip()
    if said not in ('identical', 'behind', 'ahead', 'diverged'):
        raise Stop(f'GitHub does not say whether {sha[:10]} is in main.')
    return said in ('identical', 'behind')


def check_clone(job):
    """The folder pushes to the app's public repo alone, and the check before a push (door 1) will run."""
    if not os.path.isdir(os.path.join(job.folder, '.git')):
        raise Stop(f'There is no copy yet: {job.folder} is not there.')
    for way in ((), ('--push',)):
        if [appguard.is_app(to) for to in git(job, 'remote', 'get-url', '--all', *way, 'origin').splitlines()] != [True]:
            raise Stop(f'{job.folder} does not send to {REPO}, or not only there.')
    right, hook = os.path.join(job.folder, '.git', 'hooks', 'pre-push'), git(job, 'rev-parse', '--git-path', 'hooks/pre-push').rstrip('\n')
    try:
        with open(right, encoding='utf-8') as f:
            same = f.read() == apppush.hook(job.folder)
    except (OSError, ValueError):
        same = False
    if not same or not os.access(right, os.X_OK) or os.path.realpath(os.path.join(job.folder, hook)) != os.path.realpath(right):
        raise Stop(f'The check before every push is not in place in {job.folder}, or was changed. Making the copy again puts it back.')


# --------------------------------------------------------------------------- open

def check_copy(job):
    """The copy in the folder is one new commit on the public main, and is this Version."""
    cleancopy.base_of(job.folder)
    job.copy = git(job, 'rev-parse', 'refs/heads/main').strip()
    now = heads(job)
    job.main, job.there = now['main'], now.get(job.branch, '')
    said = git(job, 'log', '-1', '--format=%s', job.copy).strip()
    if said != job.name:
        raise Stop(f'The copy in {job.folder} is "{said}", not {job.name}.')
    if job.copy == job.main:
        raise Stop(f'{job.name} is in the public main already, so there is nothing to open.', 'Next: the AI says which line comes now.')
    if git(job, 'log', '-1', '--format=%P', job.copy).split() != [job.main]:
        raise Stop('The copy does not go on top of what is in the public main now: it has to be made again.')
    check_not_published(job)


def check_not_published(job):
    releases = ask('releases?per_page=100')
    if len(releases) >= 100:
        raise Stop('GitHub did not name all the Releases, so it cannot tell whether this Version is published.')
    if any(r['tag_name'] == versionfile.tag(job.number) and r['draft'] is not True for r in releases):
        raise Stop(f'{job.name} is published. A published number is never used again.', 'Next: the AI takes the next number and makes a new copy.')


def check_proven(job):
    with without_key():
        answer, why = copyproof.ask(copyproof.tree_of(job.folder, job.copy))
    if answer == copyproof.RUNNING:
        raise Stop(f'The tests of this copy in the Lair are still running: {why}', 'Next: the AI waits for them and tells you. Then you type the same line again.')
    if answer != copyproof.YES:
        said = 'This copy did not pass its tests in the Lair' if answer == copyproof.NO else 'It cannot tell whether this copy passed its tests in the Lair'
        raise Stop(f'{said}: {why}')


def check_clean(job):
    finds = cleancopy.more_finds(job.folder, job.number) + cleansearch.search(cleansearch.Repo(job.folder, [job.copy, f'^{job.main}']))
    if finds:
        more = [f'... and {len(finds) - 20} more'] if len(finds) > 20 else []
        raise Stop('\n  '.join(['The copy is not clean:', *finds[:20], *more]))


def door(job, ref=None):
    """In practice nothing is pushed, so the check before a push is asked by itself."""
    ref = ref or job.ref
    why = apppush.refusals(job.folder, git(job, 'remote', 'get-url', '--push', 'origin').strip(), [f'{ref} {job.copy} {ref} {job.there or "0" * 40}'])
    if why:
        raise Stop('\n  '.join(['The check before the push says no:', *why[:20]]))


def open_plan(job):
    check_clone(job)
    check_copy(job)
    print(f'The copy is {job.name}, commit {job.copy[:10]}.', flush=True)
    check_proven(job)
    print('It passed every test in the Lair.', flush=True)
    print('Looking for anything old or private in it. This can take a minute.', flush=True)
    check_clean(job)
    if job.practice:
        door(job)
    print('Nothing old or private was found.', flush=True)
    again = job.there == job.copy and bool(open_pulls(job))  # else GitHub starts the tests by itself

    def push():
        # The lease: only in the place of the commit it saw there. No tags, no other branch
        change(job, git, job, 'push', '--no-follow-tags', '--recurse-submodules=no', f'--force-with-lease={job.ref}:{job.there}', 'origin', f'{job.copy}:{job.ref}',
               may=('Contents', 'Workflows'))

    def pull():
        change(job, gh, 'pr', 'create', '-R', REPO, '--base', 'main', '--head', job.branch, '--title', job.name, '--body', job.name, may=('Pull requests',))

    def tested():
        running, failed, every = runs(job)
        job.tests = 'failed' if failed else 'running' if running or not every else 'passed'
        return not failed

    def rerun():
        for run in runs(job)[1]:
            change(job, gh, 'run', 'rerun', str(run['id']), '--failed', '-R', REPO, may=('Actions',))
        job.tests = 'running'

    sends = f"takes the place of the old one ({job.there[:10]}) on" if job.there and job.there != job.copy else 'goes to'
    return [Step(f'The copy {sends} the branch {job.branch}. From then on it is public.', lambda: heads(job).get(job.branch) == job.copy, push),
            Step('Its pull request is opened, which starts GitHub\'s tests.', lambda: bool(open_pulls(job)), pull),
            *([Step('The tests that failed start again.', tested, rerun)] if again else [])]


def open_then(job):
    if job.tests == 'passed':
        return ['GitHub\'s tests all passed on this copy.', f'Next: the AI looks at the public repo, then gives you this line, which puts {job.number} in main: {job.line("ship")}']
    return [f'Should it be gone again, you type: {job.line("withdraw")}',
            f'Next: GitHub tests it, about 8 minutes. The AI watches that and looks at the public repo, then gives you this line, which puts {job.number} in main: {job.line("ship")}']


# --------------------------------------------------------------------------- ship

def check_open(job):
    """The copy in the folder is this Version, and is what the branch holds; or it is in main already, after a stop half-way."""
    cleancopy.base_of(job.folder)
    job.copy = git(job, 'rev-parse', 'refs/heads/main').strip()
    now = heads(job)
    job.main, job.there = now['main'], now.get(job.branch, '')
    said = git(job, 'log', '-1', '--format=%s', job.copy).strip()
    if said != job.name:
        raise Stop(f'The copy in {job.folder} is "{said}", not {job.name}.')
    if job.there and job.there != job.copy:
        raise Stop(f'The branch {job.branch} holds another copy ({job.there[:10]}) than {job.folder} ({job.copy[:10]}).')
    if job.copy == job.main:
        return
    if not job.there:
        raise Stop(f'{job.name} is not open: there is no branch {job.branch}.', f'Next: you type this first: {job.line("open")}')
    if git(job, 'log', '-1', '--format=%P', job.copy).split() != [job.main]:
        raise Stop('The copy does not go on top of what is in the public main now: it has to be made again.')


def check_passed(job):
    """Every check that the public main requires: its newest run passed, on exactly this commit."""
    with without_key():  # anyone may read them
        try:
            names = prwatch.expected_checks('main', prwatch.gh, REPO)
        except prwatch.GhError as e:
            raise Stop(f'It cannot tell which tests the public main requires: {e}') from None
        answer = ask(f'commits/{job.copy}/check-runs?per_page=100')
    if answer['total_count'] > len(answer['check_runs']):
        raise Stop('GitHub did not name all the tests of this copy.')
    newest = {run['name']: run for run in sorted(answer['check_runs'], key=lambda r: r['id'])
              if run['head_sha'] == job.copy and run['app']['slug'] == 'github-actions'}
    missing = [n for n in names if n not in newest]
    running = [n for n in names if n in newest and newest[n]['status'] != 'completed']
    failed = [n for n in names if n in newest and newest[n]['status'] == 'completed' and newest[n]['conclusion'] != 'success']
    why = [f'{said}: {", ".join(which)}.' for said, which in (("GitHub's tests that did not pass on this copy", failed), ('Tests that are still running', running),
                                                               ('Tests that main requires and that are not there for this copy', missing)) if which]
    if failed:
        raise Stop('\n'.join(why), f'Next: the AI looks why. If it was chance, you type this, and the failed tests start again: {job.line("open")}')
    if why:
        raise Stop('\n'.join(why), 'Next: the AI looks at them and tells you when they have passed. Then you type the same line again.')


def check_looked(job):
    """A whole look by the lookout, of the public repo as it is now, found nothing. It looks itself when the kept answer is not of now."""
    unsure = 'The lookout cannot tell whether the public repo is clean'
    with without_key():  # it looks as a stranger
        finds = lookout.kept(LOOK)
        if finds is None:
            print('The lookout looks at everything public now. This can take some minutes.', flush=True)
            if job.practice:  # keeps no answer and raises no alert
                finds, _, why = lookout.look()
                if why and not finds:
                    raise Stop(f"{unsure}: {'; '.join(why)}.")
            else:
                code = lookout.main([])
                if code == 1:
                    raise Stop('The lookout found something in the public repo, named above.')
                finds = lookout.kept(LOOK) if code == 0 else None
                if finds is None:
                    raise Stop(f"{unsure}: {'something was pushed while it looked' if code == 0 else 'the reason is above'}.")
    if finds:
        more = [f'... and {len(finds) - 20} more'] if len(finds) > 20 else []
        raise Stop('\n  '.join(['The lookout found something in the public repo:', *finds[:20], *more]))


def tags(job):
    """The commit that the Version's tag names: (in the owner's clone, on GitHub), '' where there is none."""
    there = dict(reversed(row.split('\t')) for row in git(job, 'ls-remote', 'origin', job.tag).splitlines())
    return git(job, 'for-each-ref', '--format=%(objectname)', job.tag).strip(), there.get(job.tag, '')


def ship_plan(job):
    check_clone(job)
    check_open(job)
    check_not_published(job)
    print(f'The copy is {job.name}, commit {job.copy[:10]}.', flush=True)
    mine, old = tags(job)
    if job.copy != job.main:
        check_passed(job)
        print('Every test that the public main requires passed on it.', flush=True)
    else:
        print('It is in main already. Its tests had to pass for that, so they are not asked again: GitHub runs them anew there.', flush=True)
    if job.copy != job.main or job.there or (mine, old) != (job.copy, job.copy):  # with nothing left to do, no look
        check_looked(job)
        print('The lookout found nothing in the public repo.', flush=True)
        if job.practice:
            door(job, 'refs/heads/main')

    def move():
        # Plain: GitHub refuses it when main is not what the copy goes on top of, or its lock says no
        change(job, git, job, 'push', '--no-follow-tags', '--recurse-submodules=no', 'origin', f'{job.copy}:refs/heads/main', may=('Contents', 'Workflows'))

    def remove():
        change(job, git, job, 'push', '--no-follow-tags', f'--force-with-lease={job.ref}:{job.copy}', 'origin', f':{job.ref}', may=('Contents',))

    def name():
        check_not_published(job)  # asked again: minutes may have gone by
        # The lease: only in the place of the tag it saw there
        change(job, git, job, 'push', '--no-follow-tags', '--recurse-submodules=no', f'--force-with-lease={job.tag}:{old}', 'origin', f'{job.copy}:{job.tag}',
               may=('Contents', 'Workflows'))
        change(job, git, job, 'update-ref', job.tag, job.copy, may=())  # `sign` holds the draft against it

    tag = versionfile.tag(job.number)
    moves = ('is put on this commit in your folder too' if old == job.copy else
             f"{f'moves from {old[:10]} to' if old else 'is put on'} this commit, which starts the build of the draft")
    return [Step('This very commit goes to the public main.', lambda: heads(job)['main'] == job.copy, move),
            Step(f'The branch {job.branch} is taken away.', lambda: job.branch not in heads(job), remove),
            Step(f'The tag {tag} {moves}.', lambda: tags(job) == (job.copy, job.copy), name)]


def ship_then(job):
    return [f'GitHub builds the draft of {job.number} now, about a minute and a half.',
            f'Next: the AI waits for it, then gives you this line, for a terminal window of your own: {job.line("sign")}']


# --------------------------------------------------------------------------- withdraw

def withdraw_plan(job):
    check_clone(job)
    job.there = heads(job).get(job.branch, '')
    every = pulls(job)
    still = [p for p in every if p['state'] == 'open']
    # A number may come twice, when its first draft failed: only what is there now counts, or the newest when nothing is
    now = still or ([] if job.there else every[:1])
    job.seen = {p['head']['sha'] for p in now} | ({job.there} if job.there else set())
    if not job.seen:
        raise Stop(f'There is no branch and no pull request of {job.number}, so there is nothing to take back.', 'Next: nothing. The AI says which line comes now.')
    if any(p.get('merged_at') for p in now) or any(in_main(sha) for sha in sorted(job.seen)):
        raise Stop(f'{job.number} is in the public main already. It cannot be taken back this way.',
                   'Next: the AI looks at what is public and tells you what can be done.')
    print(f'{job.number} is not in the public main, so it can be taken back.', flush=True)
    job.pages = [p['number'] for p in every if p in now]

    def remove():
        change(job, git, job, 'push', '--no-follow-tags', f'--force-with-lease={job.ref}:{job.there}', 'origin', f':{job.ref}', may=('Contents',))

    def close():
        for p in open_pulls(job):
            change(job, gh, 'pr', 'close', str(p['number']), '-R', REPO, may=('Pull requests',))

    return [Step(f'The branch {job.branch} is taken away.', lambda: job.branch not in heads(job), remove),
            Step('Its pull request is closed.', lambda: not open_pulls(job), close)]


def withdraw_then(job):
    return ['Whoever has a link can still read:',
            *(f'  {PAGE}/pull/{n}   (also every older copy that was on it)' for n in job.pages),
            *(f'  {PAGE}/commit/{sha}' for sha in sorted(job.seen)),
            f'  {PAGE}/actions?query=branch%3A{job.branch}   (what its tests wrote)',
            'Only GitHub\'s support can take the pull request and the commits away: https://support.github.com/request',
            'Next: the AI looks at the public repo. If something private was in the copy, you ask GitHub\'s support to remove those pages; the AI writes the text for you.']


# --------------------------------------------------------------------------- sign and finish: signversion.py's own checks and doings

def signing(tool, *args):
    """What a function of signversion.py gives; its Stop as one of these."""
    try:
        return tool(*args)
    except signversion.Stop as e:
        raise Stop(str(e)) from None
    except EOFError:
        raise KeyboardInterrupt from None


def seen(job, look, *args):
    """What `look` gives of the draft; None when practice cannot see it."""
    try:
        return signing(look, job.number, *args)
    except Stop as e:
        if not job.practice or 'release not found' not in str(e):
            raise
        print('Practice did not see the draft: GitHub shows it only with your key.', flush=True)


def check_draft(job):
    """Whether the draft could be looked at: it is there, not published, and its Version file is this Version's."""
    try:
        return seen(job, signversion.draft_version_file) is not None
    except Stop as e:
        if 'already published' in str(e):
            raise Stop(str(e), 'Next: nothing. After a wanted change of a published Version, the AI gives you the line of its new last search.') from None
        if 'release not found' in str(e):
            raise Stop(f'GitHub has no draft of {job.number}.', 'Next: the AI looks whether it is still being built, or was not started yet. Then it gives you the line that comes now.') from None
        raise


def sign_plan(job):
    if not job.practice:
        try:
            signing(signversion.own_terminal)
        except Stop as e:
            raise Stop(str(e), f'Next: you type the same line in a terminal window of your own: {job.line()}') from None
    signing(signversion.locked_key)
    there = check_draft(job)

    def sign():
        change(job, signing, signversion.sign_version, job.number, may=('Contents',))

    def attach():
        change(job, signing, signversion.attach, job.number, may=('Contents',))

    return [Step('The whole draft is searched and held against the tagged commit, and with your signing password it is signed and saved here.',
                 lambda: there and signing(signversion.is_signed, job.number), sign),
            *([Step('The signature goes on the draft.', lambda: there and signing(signversion.is_attached, job.number), attach)] if signversion.is_test(job.number) else [])]


def sign_then(job):
    return [f'The test on the blank machine needs no key: python3 -I tools/brain/versiontest.py {job.number}',
            f'Next: the AI runs that test, about 7 minutes, and then gives you this line: {job.line("finish")}']


@contextlib.contextmanager
def not_yet(job):
    """Whatever stops `finish` also says that the draft must not be published: the signature may be on it already."""
    try:
        yield
    except (Exception, KeyboardInterrupt) as e:  # noqa: BLE001
        why = 'You stopped it.' if isinstance(e, KeyboardInterrupt) else in_words(e)
        raise Stop(f'Do not publish {job.name} yet.\n{why}', e.then if isinstance(e, Stop) else AGAIN) from None


def check_tested(job, data):
    try:
        signing(signversion.refuse_untested, job.number, data)
    except Stop as e:
        raise Stop(str(e), f'Next: the AI runs that test, about 7 minutes. Then you type the same line again: {job.line()}') from None


def finish_plan(job):
    there = check_draft(job)
    with not_yet(job):
        # In practice the draft may not be seen, so what was saved of it is held against the signature and the record
        data = signing(signversion.signed_draft, job.number, True)[0] if there else signing(signversion.saved, job.number)[0]
        check_tested(job, data)
    print(f'{job.name} is signed, and exactly that passed on the blank machine.', flush=True)

    def attach():
        with not_yet(job):
            change(job, signing, signversion.attach, job.number, may=('Contents',))

    def search():
        with not_yet(job):
            change(job, signing, signversion.last_search, job.number, may=('Contents',))

    return [Step('The signature goes on the draft, after one more look at its title, notes and files.', lambda: there and signing(signversion.is_attached, job.number), attach),
            Step('The last search: all of the draft, as it is then. It leaves the receipt that the lookout asks for.', lambda: False, search)]  # each time: the notes may be new


def finish_then(job):
    try:
        link = json.loads(signing(signversion.gh, 'release', 'view', versionfile.tag(job.number), '--json', 'url'))['url']
    except (Stop, ValueError, KeyError, TypeError):
        link = f'{PAGE}/releases'  # it is done; only the link is not known
    return ['Nothing old or private was found.',
            f'The draft: {link}',
            f'If anything on it is changed after this, one letter too, you type this once more before you publish: {job.line()}',
            'Next: you open the draft, read the notes, then press Publish release. After that the AI looks at the public repo.']


WORDS = {'open': Word('the proven copy goes to a branch of the public repo', open_plan, open_then,
                      'whether your key may send the branch, open the pull request and start tests again'),
         'ship': Word('the tested copy goes to the public main and gets its tag', ship_plan, ship_then,
                      'whether your key may change main, take the branch away and set the tag, and whether GitHub\'s lock on main lets it'),
         'sign': Word('the draft is searched and you sign it', sign_plan, sign_then,
                      'whether the draft is clean and what the tagged commit makes, and your signing password', where=' in a terminal window of your own'),
         'finish': Word('the signature goes on the draft, and it is searched a last time', finish_plan, finish_then,
                        'whether the draft is still the one you signed, whether it is clean, and whether your key may put the signature on'),
         'withdraw': Word('the copy is taken back from the public repo', withdraw_plan, withdraw_then,
                          'whether your key may take the branch away and close the pull request')}


# --------------------------------------------------------------------------- every word

def is_done(step):
    try:
        return step.done()
    except (Stop, ValueError, KeyError, TypeError):
        return None


def do(job, steps):
    """Each step in order, but what is done. A Stop says what was done and what was not."""
    done = []
    for i, step in enumerate(steps):
        try:
            if step.done():
                print(f'{i + 1}. Already so: {step.what}', flush=True)
            else:
                step.do()
                print(f'{i + 1}. Done: {step.what}', flush=True)
        except (Exception, KeyboardInterrupt) as e:  # noqa: BLE001  whatever it was, the owner is told how far it came
            now = is_done(step)  # an answer that was lost on its way: it may have worked
            if now:
                done.append(step.what)
            left = [s.what for s in steps[i + bool(now):]]
            unsure = ['Not known whether this was done:', f'  {left.pop(0)}'] if now is None else []
            parts = [*(['Done:', *(f'  {w}' for w in done)] if done else [] if unsure else ['Nothing was changed.']), *unsure,
                     *(['Not done:', *(f'  {w}' for w in left)] if left else [])]
            why = 'You stopped it.' if isinstance(e, KeyboardInterrupt) else in_words(e)
            raise Stop('\n'.join([why, *parts]), e.then if isinstance(e, Stop) else AGAIN) from None
        done.append(step.what)


def in_words(e):
    if isinstance(e, (ValueError, KeyError, TypeError, AttributeError)):
        return f'GitHub answered something else than was asked ({type(e).__name__}).'
    return str(e) or type(e).__name__


def pause():
    """The owner reads the plan, and can stop it."""
    print(f'It starts in {PAUSE} seconds. Ctrl+C stops it.', flush=True)
    time.sleep(PAUSE)


def go(job):
    word = WORDS[job.word]
    print(f"{'PRACTICE, nothing is sent. ' if job.practice else ''}{job.word} {job.number}: {word.title}.", flush=True)
    why = freshfolder.refusal(HERE)
    if why and not job.practice:
        raise Stop(why, 'Next: the AI gives you the line for the right folder, once that folder is up to date.')
    if why:
        print(f'Warning: for real it would stop here. {why}', flush=True)
    if not job.practice and not os.environ.get('GH_TOKEN'):
        raise Stop('It needs your key.', f'Next: you type it with ck-owner before it: {job.line()}')
    steps = word.plan(job)
    left = [not step.done() for step in steps]
    print('The plan:' if any(left) else 'All of it is done already:', *(f"  {i}. {'' if todo else '(done already) '}{step.what}" for i, (step, todo) in enumerate(zip(steps, left), 1)),
          sep='\n', flush=True)
    if job.practice:
        print('Practice: nothing was sent and nothing was changed.', f'Practice could not check: {word.unseen}.', f'Next: for real, you type{word.where}: {job.line()}', sep='\n')
        return
    if any(left):
        try:
            pause()
        except KeyboardInterrupt:
            raise Stop('You stopped it.\nNothing was changed.', 'Next: nothing, until you type a line again.') from None
        do(job, steps)
    print(*word.then(job), sep='\n')


def main(argv=None):
    ap = argparse.ArgumentParser(prog='release.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument('word', choices=WORDS)
    ap.add_argument('number', help='0.9.0, or 0.9.0-test.1')
    ap.add_argument('--practice', action='store_true', help='needs no key and changes nothing')
    a = ap.parse_args(argv)
    if not NUMBER.fullmatch(a.number):
        ap.error(f'{a.number} is no Version: 0.9.0 or 0.9.0-test.1')
    if a.practice:
        for name in [k for k in os.environ if k in KEYS or k.startswith('GIT_')]:  # ck-owner's
            del os.environ[name]
    try:
        go(Job(a.word, a.number, a.practice))
    except KeyboardInterrupt:
        print('Stopped: You stopped it.', 'Nothing was changed.', 'Next: nothing, until you type a line again.', sep='\n')
    except Exception as e:  # noqa: BLE001  the owner gets a sentence, never a traceback
        print(f'Stopped: {in_words(e)}', *([] if re.search(r'^(?:Done|Nothing was changed|Not known)', str(e), re.M) else ['Nothing was changed.']),
              e.then if isinstance(e, Stop) else AGAIN, sep='\n')
    else:
        return 0
    return 1


if __name__ == '__main__':
    sys.exit(main())
