"""Whether a pull request still needs a quick check before it merges (#666, spec #664): it changes playing, Health check or
search code, and no passed quick check held its newest commit. prwatch.py asks this before it says GREEN, and lists every
such PR with `prwatch.py --waiting`. So does a fix whose own title failed in the batch that played it (#667), or was not played to its end there,
until the fix changes or that title passes with it. A commit that only brings main into a cleared one stays cleared, as long as what main
brought and counts was in the very copy the check played (#1180, `lineage`). Worked out fresh each time from GitHub and the check folders; nothing is kept.

When it cannot tell, the PR waits.
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import brainreport as br  # noqa: E402
import batchgo  # noqa: E402
import checkkinds  # noqa: E402
import checkwatch  # noqa: E402
import quickcheck  # noqa: E402

TITLE_FAILED = 'the title it fixes failed with it'
TITLE_UNPLAYED = 'the title it fixes was not played to its end'
UNCHECKED = 'no passed quick check held this commit'
RUNS = checkwatch.DEFAULT_RUNS_ROOT
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # this checkout, as brainrun.REPO

# What can never change how KaijuFlow plays, checks or searches. Everything else counts, a new folder too: all of src/ (the
# parts lean on each other), the packages, the Dockerfile, and docker-compose.yml, which names the AltMount it plays through.
NEVER_DIRS = ('docs/', 'tests/', 'tools/', 'evidence/', 'ui/', 'installer/', 'release/', '.github/', '.claude/', '.agents/', '.githooks/', 'scripts/')
NEVER_FILES = ('LICENSE', '.gitignore', '.env.example', 'tsconfig.test.json')
COUNTS = ('scripts/docker-entrypoint.sh',)  # the one script in the image


def counts(path):
    """Whether a change to `path` needs a quick check."""
    return path in COUNTS or not (path.startswith(NEVER_DIRS) or path in NEVER_FILES or path.endswith('.md'))


class Moved(Exception):
    """The PR got a new commit while its files were read, so they may be another commit's: look again."""


def changed_files(pr, sha, run_gh):
    """(the paths PR `pr` changes at its newest commit `sha`, a moved file's old path too; whether that is all of them).
    Not `gh pr view --json files`, which stops at 100 files. Moved when `sha` is no longer the newest commit."""
    pages = json.loads(run_gh(['api', '--paginate', '--slurp', f'repos/{{owner}}/{{repo}}/pulls/{pr}/files?per_page=100']))
    files = [f for page in pages for f in page]
    now = json.loads(run_gh(['pr', 'view', str(pr), '--json', 'headRefOid,changedFiles']))
    if now['headRefOid'] != sha:
        raise Moved(now['headRefOid'])
    return [f[k] for f in files for k in ('previous_filename', 'filename') if f.get(k)], len(files) == now['changedFiles']


def _read(folder, name):
    """The JSON object in folder/name; {} when it cannot be read."""
    try:
        with open(os.path.join(folder, name), encoding='utf-8') as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def passed(folder):
    """The meta.json of a quick check that finished, passed and got at least one video (five titles with nothing to play
    is a pass too, and shows nothing of the code); else None."""
    meta = _read(folder, 'meta.json')
    if (meta.get('kind'), meta.get('status'), meta.get('verdict')) != (checkkinds.QUICK, 'ok', 'pass'):
        return None
    return meta if got_video(folder) else None


def got_video(folder):
    return any(o.get('outcome') == quickcheck.PLAYED for o in _read(folder, 'raw.json').get('outcomes') or [])


def held(meta, shas, repo):
    """Whether the code a check played (its meta.json) contains every commit of `shas`; False when git cannot say.

    On a Version that code is the Version's commit, and the checkout (`head`) says nothing. Otherwise it is the
    checkout's: the image may be named after another commit (`commit`), but must hold the same code. Not `commit` itself:
    the test copy's AltMount comes from the checkout, not from the image."""
    version, image, code = meta.get('version'), meta.get('commit'), meta.get('head')
    if version:
        code = version.get('commit')
    elif meta.get('dirty') is not False:
        return False
    if not (isinstance(code, str) and code) or not holds(repo, code, shas):
        return False
    try:
        return bool(version) or image == code or checkwatch.build_inputs_changed(repo, image, to=code) is False
    except (OSError, subprocess.TimeoutExpired):
        return False


def holds(repo, code, shas):
    """Whether the commit `code` contains every commit of `shas`; False when git cannot say."""
    return _git(repo, 'rev-list', '--max-count=1', *shas, '--not', code) == (0, '')


def covered(shas, runs_root=RUNS, repo=REPO):
    """The newest check folder of a passed quick check that held every commit of `shas`, or None. One whose batch could not be
    read shows nothing: a title it should have played may be missing."""
    for name in reversed(br.run_folders(runs_root)):
        folder = os.path.join(runs_root, name)
        meta = passed(folder)
        if meta and _read(folder, batchgo.PLAYED).get('titles', ()) is not None and held(meta, shas, repo):
            return name
    return None


def _git(repo, *args):
    """(exit code, stdout) of a git command in `repo`; (None, '') when it gave no answer."""
    try:
        r = subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None, ''
    return r.returncode, r.stdout


def _has(repo, sha):
    """Whether `repo` holds the commit `sha`, fetched from GitHub when it does not."""
    def here():
        return _git(repo, 'cat-file', '-e', sha + '^{commit}')[0] == 0
    return here() or _git(repo, 'fetch', '-q', '--no-tags', '--no-write-fetch-head', 'origin', sha)[0] == 0 and here()


def _by_itself(repo, commit, ours, theirs):
    """Whether `commit` merges `theirs` into `ours` just as git does by itself: nothing in it was decided or added by hand."""
    (clean, merged), (known, tree) = _git(repo, 'merge-tree', '--write-tree', ours, theirs), _git(repo, 'rev-parse', commit + '^{tree}')
    return clean == 0 == known and merged.strip() == tree.strip()


def _brought(repo, ours, theirs):
    """The commits merging `theirs` brings to `ours` that change a file that `counts`, or that merge something by hand; None
    when git cannot say."""
    span = f'{ours}..{theirs}'
    code, log = _git(repo, '-c', 'core.quotePath=true', '-c', 'log.showRoot=true', 'log', '--no-merges', '--no-renames', '--name-only', '--format=%x00%H', span)
    also, merges = _git(repo, 'rev-list', '--min-parents=2', '--parents', span)
    if code != 0 or also != 0:
        return None
    changes = [block.split('\n') for block in log.split('\0')[1:]]
    return ([sha for sha, *files in changes if any(counts(f) for f in files if f)]
            + [sha for sha, *parents in map(str.split, merges.splitlines()) if len(parents) != 2 or not _by_itself(repo, sha, *parents)])


def lineage(sha, repo=REPO):
    """`sha`, then each earlier commit of its branch to which only GitHub's main was added since, merged in as git does it by
    itself (#1180), newest first: [(commit, what main brought since that counts)]. With nothing brought it is the same code
    to a quick check; else only a check that played those commits too says anything of `sha`. When git cannot say, the list
    ends there."""
    out, main = [(sha, ())], None
    while _has(repo, out[-1][0]):
        now, brought = out[-1]
        code, parents = _git(repo, 'rev-parse', now + '^@')
        parents = parents.split()
        if code or len(parents) != 2:
            break
        ours, theirs = parents
        main = main or (_git(repo, 'ls-remote', 'origin', 'refs/heads/main')[1].split() or [None])[0]
        if not main or not _has(repo, main) or _git(repo, 'merge-base', '--is-ancestor', theirs, main)[0] != 0 or not _by_itself(repo, now, ours, theirs):
            break
        code, files = _git(repo, 'diff', '--name-only', '--no-renames', '-z', ours, now)
        if code != 0:
            break
        if any(counts(f) for f in files.split('\0') if f):
            new = _brought(repo, ours, theirs)
            if not new:
                break
            brought = (*brought, *new)
        out.append((ours, brought))
    return out


def open_title(sha, runs_root=RUNS, repo=REPO):
    """Why a title the commit `sha` fixes holds it back: its Drill-down failed in the batch that played it, or never came to
    its end there, and it has not passed since on code that holds the commit. None when there is none."""
    failed, unplayed, done = {}, {}, set()  # {a title as a check's record names it: the check folder}
    for name in br.run_folders(runs_root):
        folder = os.path.join(runs_root, name)
        meta, batch = _read(folder, 'meta.json'), _read(folder, batchgo.PLAYED)
        if meta.get('kind') == checkkinds.QUICK and passed(folder):
            unplayed.update({t['title']: name for t in batch.get('titles') or [] if t['title'] not in done and any(f['sha'] == sha for f in t['fixes'])})
        if (meta.get('kind'), meta.get('status')) != (checkkinds.DRILL, 'ok') or not meta.get('titles'):
            continue
        title = meta['titles'][0][1]
        if meta.get('verdict') == 'fail' and any(f['sha'] == sha for f in batch.get('fixes') or []):
            failed[title] = name
        elif meta.get('verdict') == 'pass' and held(meta, [sha], repo):
            if got_video(folder) or proved(folder):
                failed.pop(title, None)
            for t in (title, title.split(':')[0]):  # a ticket may name only the series
                unplayed.pop(t, None)
                done.add(t)
    for why, titles in ((TITLE_FAILED, failed), (TITLE_UNPLAYED, unplayed)):
        for title, name in titles.items():
            return f'{why}: {title} ({name})'
    return None


def standing(sha, runs_root=RUNS, repo=REPO):
    """Whether the commit `sha` is cleared, decided here and nowhere else (#1180): (the check folder that clears it, None), or
    (None, why not: UNCHECKED, or a title's words)."""
    line = lineage(sha, repo)
    folder = next(filter(None, (covered([c, *brought], runs_root, repo) for c, brought in line)), None)
    if not folder:
        return None, UNCHECKED
    why = next(filter(None, (open_title(c, runs_root, repo) for c, _ in line)), None)  # also one from before main came in
    return (None, why) if why else (folder, None)


def proved(folder):
    """Whether a Drill-down with nothing to play is a pass all the same: its cause's entry accepts that (drill.mark)."""
    marks = (_read(folder, 'diagnosis.json').get('drill') or {}).get('marks') or []
    return any('proved fixed' in (m.get('result'), m.get('would')) for m in marks)


def needs(pr, sha, run_gh, runs_root=RUNS, repo=REPO):
    """Why PR `pr` at its newest commit `sha` needs a quick check first, as the end of a sentence; None when it does not."""
    files, whole = changed_files(pr, sha, run_gh)
    files = [f for f in files if counts(f)]
    if whole and not files:
        return None
    why = standing(sha, runs_root, repo)[1]
    if why != UNCHECKED:
        return why
    if not files:
        return 'GitHub did not list all its files, so it may change playing, Health checks or search'
    return f"it changes {files[0]}{f' and {len(files) - 1} more' if len(files) > 1 else ''}"
