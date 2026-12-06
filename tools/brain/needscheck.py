"""Whether a pull request still needs a quick check before it merges (#666, spec #664): it changes playing, Health check or
search code, and no passed quick check held its newest commit. prwatch.py asks this before it says GREEN, and lists every
such PR with `prwatch.py --waiting`. Worked out fresh each time from GitHub and the check folders; nothing is kept.

When it cannot tell, the PR waits.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import brainrun  # noqa: E402

RUNS, REPO = brainrun.DEFAULT_RUNS_ROOT, brainrun.REPO

# What can never change how KaijuFlow plays, checks or searches. Everything else counts, a new folder too: all of src/ (the
# parts lean on each other), the packages, the Dockerfile, and docker-compose.yml, which names the AltMount it plays through.
NEVER_DIRS = ('docs/', 'tests/', 'tools/', 'evidence/', 'ui/', 'installer/', '.github/', '.claude/', 'scripts/')
NEVER_FILES = ('LICENSE', '.gitignore', '.env.example', 'tsconfig.test.json')
COUNTS = ('scripts/docker-entrypoint.sh',)  # the one script in the image


def counts(path):
    """Whether a change to `path` needs a quick check."""
    return path in COUNTS or not (path.startswith(NEVER_DIRS) or path in NEVER_FILES or path.endswith('.md'))


def changed_files(pr, run_gh):
    """The paths PR `pr` changes."""
    pages = json.loads(run_gh(['api', '--paginate', '--slurp', f'repos/{{owner}}/{{repo}}/pulls/{pr}/files?per_page=100']))
    return [f['filename'] for page in pages for f in page]


def needs(pr, sha, run_gh, runs_root=RUNS, repo=REPO):
    """Why PR `pr` at its newest commit `sha` needs a quick check first, as the end of a sentence; None when it does not."""
    files = [f for f in changed_files(pr, run_gh) if counts(f)]
    if not files:
        return None
    return f"it changes {files[0]}{f' and {len(files) - 1} more' if len(files) > 1 else ''}"
