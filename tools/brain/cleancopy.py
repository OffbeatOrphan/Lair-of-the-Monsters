"""Makes the app's clean copy (#718, #752): the app's files at a commit of this repo, as one new commit in the folder that goes
to the public repo. It puts the check before every push in that folder (apppush.py) and searches it (cleansearch.py). It never
pushes and asks GitHub nothing.

    python3 -I tools/brain/cleancopy.py VERSION [--commit C] [--folder F]     0.2.0 or 0.2.0-test.1; the folder is
                                                                              ~/code/Codename-Kaiju unless F names another

Exit 0: made, nothing old or private and no broken link is in it, and it has the Version's number and its written notes
(release/notes/<X.Y.Z>.md). 1: made, with finds. 2: not made.

One commit per Version, by the public stand-in author, with the Version's name as its text and the time in UTC. It goes on top of
what was pushed (origin/main as the folder last saw it); a copy not pushed yet is replaced, so a copy with finds never stays in the
history. Before the first push each copy is a first commit.

What goes in is in the lists below. A tracked file in neither list stops it, and so does an EDIT that no longer fits.
"""
import argparse
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, 'tools', 'brain'))  # python3 -I leaves it off
import apppush  # noqa: E402
import cleansearch  # noqa: E402

FOLDER = '~/code/' + apppush.APP.partition('/')[2]  # the app's clone, by its repo's name
APP_NAME = 'Codename: Kaiju'

# A path ending in / is a whole folder. The longest entry that fits a file decides.
APP = ('src/', 'ui/', 'tests/', 'installer/', 'release/', 'scripts/', '.github/workflows/', 'docs/assets/', 'docs/upstream/UPSTREAM.md',
       'docs/upstream/icons/pwa-512x512.png',  # tests/unit/upstream-guard.test.ts reads its bytes
       '.dockerignore', '.env.example', '.gitignore', 'DEVELOPING.md', 'Dockerfile', 'INSTALLATION.md', 'LICENSE', 'README.md', 'SETUP.md',
       'docker-compose.yml', 'package.json', 'package-lock.json', 'tsconfig.json', 'tsconfig.test.json')
LAIR = ('tools/', 'docs/', '.claude/', 'CLAUDE.md', 'GLOSSARY.md',
        '.github/workflows/altmount-watch.yml')  # it makes tickets, which are the Lair's

# (file, what is there now, what the app has instead). In a Markdown file, DROP takes a whole `## ` section out.
DROP = object()
EDITS = (
    ('package.json', '    "check:brain": "bash tools/brain/check.sh",\n', ''),
    ('package.json', ' && npm run check:brain"', '"'),
    ('scripts/upstream-guard.mjs', re.compile(r"  \{ path: 'tools/brain/test_testbed\.py'.*?\n  \{ path: 'tools/brain/compose\.test\.yaml'.*?\n.*?\n", re.S),
     ''),  # the Lair's own files, which are not in the app
    ('README.md', ' The decisions behind it are in [docs/adr](docs/adr/).', ''),
    ('scripts/big-test.mjs', ' touches only docs, our own tools\n', ' touches only docs\n'),
    ('scripts/big-test.mjs', '/^(docs|release|tools)\\//', '/^(docs|release)\\//'),
    ('.gitignore', "# captured, scrubbed logs the brain tools' tests read\n!tools/brain/fixtures/**/*.log\n", ''),
    ('INSTALLATION.md', 'The full guide is #522. The old install guide and upstream\'s auto-installers are archived in '
                        '[docs/upstream/install/](docs/upstream/install/README.md).\n', ''),
    ('SETUP.md', 'The full guide is #522. The old setup walkthrough is archived in [docs/upstream/install/](docs/upstream/install/README.md).\n', ''),
    ('DEVELOPING.md', 'How Codename: Kaiju is built, tested and checked, the settings only development uses (the dev switch and the '
                      'tuning numbers), and how a Version is made.',
     'How Codename: Kaiju is built and tested, and the settings only development uses (the dev switch and the tuning numbers).'),
    ('DEVELOPING.md', 'typecheck of the tests, the Installer, the brain tools', 'typecheck of the tests, the Installer'),
    ('DEVELOPING.md', 'npm run check:brain        # the speed-check tools: the same\n', ''),
    ('DEVELOPING.md', ' The things the scripts don\'t tell you are in [docs/agents/testing.md](docs/agents/testing.md).', ''),
    ('DEVELOPING.md', ' (GLOSSARY: Dev switch)', ''),
    ('DEVELOPING.md', ' It is on in the test copies: [tools/brain/expected-settings.json](tools/brain/expected-settings.json) holds it, and a '
                      'check\'s preflight stops when a copy does not have it.', ''),
    ('DEVELOPING.md', 'The speed and real-use checks', DROP),
    ('DEVELOPING.md', 'How a Version is made', DROP),
    ('DEVELOPING.md', 'Working on it', DROP),
    ('docs/upstream/UPSTREAM.md', 'Import mapping and fidelity', DROP),
    ('docs/upstream/UPSTREAM.md', '## Attribution and rollback', '## Attribution'),
    ('docs/upstream/UPSTREAM.md', '\nThe previous root MIT license, Copyright (c) 2026 ReyesPascal, remains byte-for-byte at '
                                  '`docs/kaijuflow/LICENSE.ReyesPascal`, Git blob `e105fc9452829c8f8308ca1407626209ac892da9`.\n', ''),
    ('docs/upstream/UPSTREAM.md', re.compile(r'\nThe complete pre-import repository, .*\n'), ''),
    ('docs/upstream/UPSTREAM.md', 'Records from before #340\'s rename', DROP),
    ('docs/upstream/UPSTREAM.md', 'The old install pieces', DROP),
    # The fixture tables are shared with the brain tools' own copies of the rules; the copy has only Codename: Kaiju's.
    ('tests/fixtures/release-rule/README.md', ' A change to the rule changes this table and both copies.', ' A change to the rule changes this table.'),
    ('tests/fixtures/release-names/README.md', '# The shared release-name table', '# The release-name table'),
    ('tests/fixtures/release-names/README.md', ' `keep` or `drop`. Codename: Kaiju only. |', ' `keep` or `drop`. |'),
    ('tests/fixtures/name-spellings/README.md', '# The shared name-spellings table', '# The name-spellings table'),
    ('tests/fixtures/name-spellings/README.md', "Every title rule that decides such a match is tested on this one\ntable: the checks' title rule and Codename: Kaiju's strict rule (`src/parsers/searchFlow.ts`).",
     "A title rule that decides such a match, such as Codename: Kaiju's strict rule (`src/parsers/searchFlow.ts`), can be\ntested on it."),
    ('tests/fixtures/name-spellings/README.md', "the spellings both copies of a name's plain spellings (GLOSSARY: Plain spellings)\ngive it, `spellings` and `plain` (`plain_spellings`, `plainSpellings`). Both copies' tests read it, so a name on which\nthey differ goes red; a name off the list is not held.",
     "the spellings `src/parsers/nameFold.ts` gives it, `spellings` and\n`plain` (`plainSpellings`); its test reads it."),
    ('tests/fixtures/indexer-answers/README.md', "the Release rule's shared table", "the Release rule's table"),
    ('tests/unit/release-rule.test.ts', "// The Release rule's shared table (tests/fixtures/release-rule/table.tsv): the same table any copy of the rule\n// is tested against, so they cannot drift apart.\n",
     "// The Release rule's table (tests/fixtures/release-rule/table.tsv): the rule is tested against it, so they cannot drift\n// apart.\n"),
)


class Stop(Exception):
    """Said in one sentence; nothing more is made."""


def git(repo, *args, env=None):
    r = subprocess.run(['git', '-C', repo, *args], capture_output=True, env={**os.environ, **(env or {})})
    if r.returncode:
        raise Stop(f"git {args[0]}: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout


# --------------------------------------------------------------------------- what goes where

def listed(path, entries):
    """The length of the longest entry that names `path`; 0 when none does."""
    return max((len(e) for e in entries if path == e or e.endswith('/') and path.startswith(e)), default=0)


def in_app(path):
    """Whether a tracked file goes to the app; Stop when no list names it."""
    app, lair = listed(path, APP), listed(path, LAIR)
    if not app and not lair:
        raise Stop(f'{path} is in neither list: put it, or its folder, in APP or LAIR (tools/brain/cleancopy.py)')
    return app > lair


def edited(path, data):
    for name, old, new in EDITS:
        if name != path:
            continue
        text = data.decode()
        if new is DROP:
            changed = re.sub(rf'^## {re.escape(old)}\n.*?(?=^## |\Z)', '', text, count=1, flags=re.M | re.S)
        elif isinstance(old, str):
            changed = text.replace(old, new, 1)
        else:
            changed = old.sub(new, text, count=1)
        if changed == text:
            raise Stop(f'{path} no longer holds what an edit changes: {str(getattr(old, "pattern", old))[:80]!r} (EDITS, tools/brain/cleancopy.py)')
        data = (changed.rstrip('\n') + '\n').encode()
    return data


def app_files(commit, repo=REPO):
    """{path: (mode, bytes)} of the app at a commit."""
    files = {}
    with tarfile.open(fileobj=io.BytesIO(git(repo, 'archive', '--format=tar', commit))) as tar:
        for m in tar:
            if m.isdir() or not in_app(m.name):
                continue
            if not m.isfile():
                raise Stop(f'{m.name} is a link: the app takes plain files only')
            files[m.name] = (0o755 if m.mode & 0o100 else 0o644, edited(m.name, tar.extractfile(m).read()))
    missing = {name for name, *_ in EDITS} - set(files)
    if missing:
        raise Stop(f"an edit names a file that is not in the app: {', '.join(sorted(missing))}")
    return files


def base_of(folder):
    """The pushed commit a new copy goes on top of, None before the first push. Stop when the folder holds anything this script
    did not make: it is replaced."""
    if os.path.realpath(git(folder, 'rev-parse', '--show-toplevel').decode().strip()) != os.path.realpath(folder):
        raise Stop(f'{folder} is inside another Git repo: the copy goes outside every repo')
    if git(folder, 'status', '--porcelain').strip() or git(folder, 'symbolic-ref', '-q', 'HEAD').strip() != b'refs/heads/main':
        raise Stop(f'{folder} has changes of its own, or is not on main: look at it first')
    pushed = git(folder, 'for-each-ref', '--format=%(objectname)', 'refs/remotes/origin/main').decode().strip() or None
    mine = git(folder, 'log', '--format=%an <%ae> %s', *([f'{pushed}..main'] if pushed else ['main'])).decode().splitlines()
    author = '{} <{}> {} '.format(*cleansearch.STAND_IN, APP_NAME)
    if len(mine) > 1 or not all(line.startswith(author) for line in mine):
        raise Stop(f'{folder} has commits that are not pushed and not a copy made here: look at them first')
    return pushed


def make(version, commit='HEAD', folder=FOLDER, repo=REPO):
    """The app at `commit` as one commit in `folder`, a Git repo made here when it is not there. Returns that commit."""
    if not re.fullmatch(r'\d+\.\d+\.\d+(-test\.\d+)?', version):
        raise Stop(f'{version} is no Version: 0.2.0 or 0.2.0-test.1')
    folder = os.path.abspath(os.path.expanduser(folder))
    files = app_files(commit, repo)
    if os.path.lexists(folder):
        base = base_of(folder)
    else:
        if subprocess.run(['git', '-C', os.path.dirname(folder), 'rev-parse'], capture_output=True).returncode == 0:
            raise Stop(f'{folder} is inside a Git repo: the copy goes outside every repo')
        os.makedirs(folder)
        git(folder, 'init', '-q', '-b', 'main', '--template=')
        for key, value in zip(('user.name', 'user.email'), cleansearch.STAND_IN):
            git(folder, 'config', key, value)
        base = None
    with tempfile.TemporaryDirectory(prefix='kf-cleancopy-') as tmp:
        for name, (mode, data) in files.items():
            path = os.path.join(tmp, 'app', name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'wb') as f:
                f.write(data)
            os.chmod(path, mode)
        env = {f'GIT_{w}_{k}': v for w in ('AUTHOR', 'COMMITTER') for k, v in zip(('NAME', 'EMAIL'), cleansearch.STAND_IN)}
        env |= {'GIT_INDEX_FILE': os.path.join(tmp, 'index'), 'TZ': 'UTC'}
        git(folder, '-c', 'core.autocrlf=false', f'--work-tree={tmp}/app', 'add', '-A', '-f', f'{tmp}/app', env=env)
        tree = git(folder, 'write-tree', env=env).decode().strip()
        made = git(folder, 'commit-tree', tree, *(['-p', base] if base else []), '-m', f'{APP_NAME} {version}', env=env).decode().strip()
    apppush.install(folder)
    git(folder, 'update-ref', 'refs/heads/main', made)
    git(folder, 'reset', '-q', '--hard')
    return made


LINK = re.compile(r'\]\((?!\w+:|#)<?([^)#>\s]+)')


def broken_links(folder):
    """The links in the copy's pages to a file that is not in it."""
    out = []
    for page in git(folder, 'ls-files', '-z', '*.md').decode().split('\0')[:-1]:
        with open(os.path.join(folder, page), encoding='utf-8') as f:
            out += [f'{page}:{n}: a link to {to}, which is not here' for n, line in enumerate(f, 1) for to in LINK.findall(line)
                    if not os.path.exists(os.path.join(folder, os.path.dirname(page), to))]
    return out


def not_ready(folder, version):
    """What the publishing workflow (release/publishversion.py) would refuse this Version for: no written notes, another number."""
    number, out = version.split('-')[0], []
    notes = f'release/notes/{number}.md'
    try:
        with open(os.path.join(folder, notes), encoding='utf-8') as f:
            written = f.read().strip()
    except FileNotFoundError:
        written = ''
    if not written:
        out.append(f'{notes}: the notes of this Version are not written')
    with open(os.path.join(folder, 'package.json'), encoding='utf-8') as f:
        own = json.load(f)['version']
    return out + ([f'package.json: the number there is {own}, not {number}'] if own != number else [])


def main(argv=None):
    ap = argparse.ArgumentParser(prog='cleancopy.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('version')
    ap.add_argument('--commit', default='HEAD')
    ap.add_argument('--folder', default=FOLDER)
    a = ap.parse_args(argv)
    folder = os.path.abspath(os.path.expanduser(a.folder))
    try:
        made = make(a.version, a.commit, folder)
        more = broken_links(folder) + not_ready(folder, a.version)
    except (Stop, OSError) as e:
        print(f'cleancopy: {e}', file=sys.stderr)
        return 2
    print(f"Made {folder} from {git(REPO, 'rev-parse', a.commit).decode()[:10]}: {len(git(folder, 'ls-files').splitlines())} files, commit {made}.\n"
          f'  its tests, in {folder}: npm ci, npm --prefix ui ci, then kf-suite-lock "npm run check", "npm run test:a4" and "npm run test:integration"')
    return cleansearch.say(cleansearch.search(cleansearch.Repo(folder)) + more)


if __name__ == '__main__':
    sys.exit(main())
