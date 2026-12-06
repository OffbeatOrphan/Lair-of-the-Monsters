"""Whether a pull request still needs a quick check before it merges (#666, spec #664): it changes playing, Health check or
search code, and no passed quick check held its newest commit. prwatch.py asks this before it says GREEN, and lists every
such PR with `prwatch.py --waiting`. Worked out fresh each time from GitHub and the check folders; nothing is kept.

When it cannot tell, the PR waits.
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import brainreport as br  # noqa: E402
import brainrun  # noqa: E402
import checkkinds  # noqa: E402
import quickcheck  # noqa: E402

RUNS, REPO = brainrun.DEFAULT_RUNS_ROOT, brainrun.REPO

# What can never change how KaijuFlow plays, checks or searches. Everything else counts, a new folder too: all of src/ (the
# parts lean on each other), the packages, the Dockerfile, and docker-compose.yml, which names the AltMount it plays through.
NEVER_DIRS = ('docs/', 'tests/', 'tools/', 'evidence/', 'ui/', 'installer/', '.github/', '.claude/', 'scripts/')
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
    outcomes = _read(folder, 'raw.json').get('outcomes') or []
    return meta if any(o.get('outcome') == quickcheck.PLAYED for o in outcomes) else None


def held(meta, sha, repo):
    """Whether the code a check played (its meta.json) contains the commit `sha`; False when git cannot say.

    On a Version that code is the Version's commit, and the checkout (`head`) says nothing. Otherwise it is the
    checkout's: the image may be named after another commit (`commit`), but must hold the same code. Not `commit` itself:
    the test copy's AltMount comes from the checkout, not from the image."""
    version, image, code = meta.get('version'), meta.get('commit'), meta.get('head')
    if version:
        code = version.get('commit')
    elif meta.get('dirty') is not False:
        return False
    if not (isinstance(code, str) and code):
        return False
    try:
        if subprocess.run(['git', '-C', repo, 'merge-base', '--is-ancestor', sha, code], capture_output=True, timeout=60).returncode:
            return False
        return bool(version) or image == code or brainrun.build_inputs_changed(repo, image, to=code) is False
    except (OSError, subprocess.TimeoutExpired):
        return False


def covered(sha, runs_root=RUNS, repo=REPO):
    """The newest check folder that clears the commit `sha` (a passed quick check that held it), or None."""
    for name in reversed(br.run_folders(runs_root)):
        meta = passed(os.path.join(runs_root, name))
        if meta and held(meta, sha, repo):
            return name
    return None


def needs(pr, sha, run_gh, runs_root=RUNS, repo=REPO):
    """Why PR `pr` at its newest commit `sha` needs a quick check first, as the end of a sentence; None when it does not."""
    files, whole = changed_files(pr, sha, run_gh)
    files = [f for f in files if counts(f)]
    if whole and not files or covered(sha, runs_root, repo):
        return None
    if not files:
        return 'GitHub did not list all its files, so it may change playing, Health checks or search'
    return f"it changes {files[0]}{f' and {len(files) - 1} more' if len(files) > 1 else ''}"
