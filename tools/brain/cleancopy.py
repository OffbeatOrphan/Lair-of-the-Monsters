"""Makes the app's clean copy (#718, #752): the app's files at a commit of this repo, as one new commit in the folder that goes
to the public repo. It puts the check before every push in that folder (apppush.py) and searches it (cleansearch.py). It never
pushes and asks GitHub nothing.

    python3 -I tools/brain/cleancopy.py VERSION [--commit C] [--folder F]     0.2.0 or 0.2.0-test.1; the folder is
                                                                              ~/code/Codename-Kaiju unless F names another
    python3 -I tools/brain/cleancopy.py VERSION --test                        then the copy's tests, when nothing was found
                                                                              (#824; in the background: up to half an hour)
    python3 -I tools/brain/cleancopy.py VERSION --allow-new PATH...           takes these files the public repo never had
    python3 -I tools/brain/cleancopy.py VERSION --allow-new-file FILE         the same, read one path a line from FILE
    python3 -I tools/brain/cleancopy.py VERSION --dry-run                     says what is new, ready and fits; changes nothing

Exit 0: made, nothing old or private, no broken link and no word of our own where users read (plainwords.py) is in it, and it has the Version's number and its written notes
(release/notes/<X.Y.Z>.md), and with --test its tests passed. 1: made, with finds, or a test did not pass. 2: not made, also from an old or changed folder (freshfolder.py), --dry-run too.

--test runs the copy's TESTS in its folder, one after another. A test named in READS whose files are all the same as at a commit
of main where it passed (its first parents, back from the copy's commit) takes that kept pass (kf_results.py) instead of
running, and says so; any other runs: npm ci, then npm run <test>. check always runs: the copy edits files it reads.

One commit per Version, by the public stand-in author, with the Version's name as its text and the time in UTC. It goes on top of
what was pushed (origin/main as the folder last saw it); a copy not pushed yet is replaced, so a copy with finds never stays in the
history. Before the first push each copy is a first commit.

A file that would reach the public repo for the first time (not in what was pushed) stops it, with nothing made, and is named:
it is taken only when the line names it with --allow-new, so nothing goes public unseen (#1254). Before the first push there is
nothing to hold the copy against.

What goes in is in the lists below. A tracked file in neither list stops it, and so does an EDIT that no longer fits.
"""
import argparse
import collections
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
import freshfolder  # noqa: E402
import plainwords  # noqa: E402

FOLDER = '~/code/' + apppush.APP.partition('/')[2]  # the app's clone, by its repo's name
APP_NAME = 'Codename: Kaiju'

# A path ending in / is a whole folder. The longest entry that fits a file decides.
APP = ('src/', 'ui/', 'distributor/', 'tests/', 'installer/', 'release/', 'scripts/', '.github/workflows/', 'docs/assets/', 'docs/upstream/UPSTREAM.md',
       'docs/upstream/icons/pwa-512x512.png',  # tests/unit/upstream-guard.test.ts reads its bytes
       '.dockerignore', '.env.example', '.gitignore', 'DEVELOPING.md', 'Dockerfile', 'INSTALLATION.md', 'LICENSE', 'README.md', 'SECURITY.md', 'SETUP.md',
       'docker-compose.yml', 'package.json', 'package-lock.json', 'tsconfig.json', 'tsconfig.test.json')
LAIR = ('tools/', 'docs/', '.claude/', '.agents/', '.githooks/', 'CLAUDE.md', 'GLOSSARY.md',
        '.github/workflows/altmount-watch.yml',  # it makes tickets, which are the Lair's
        '.github/workflows/measure-brain-reads.yml',  # measures tools/brain tests, which are the Lair's (#953)
        '.github/required-checks.txt')  # the checks a PR to main must pass; the app has main's lock instead (#939)

# (file, what is there now, what the app has instead). In a Markdown file, DROP takes a whole `## ` section out.
DROP = object()
EDITS = (
    ('package.json', '    "check:brain": "bash tools/brain/check.sh",\n', ''),
    ('package.json', '    "check:fast": "python3 -I tools/brain/fast_guard.py",\n', ''),
    ('package.json', ' && npm run check:brain"', '"'),
    # The public app has no brain tools or rules-only short path: app and release run side by side, then Small tests (#945, #953)
    ('package.json', '    "check:rules": "python3 -I tools/brain/rules_only.py test",\n', ''),
    ('.github/workflows/ci.yml', '# Six jobs side by side (app, release, four brain lanes) plus Small tests, which passes only when all six do (#945).\n',
     '# Two jobs side by side (app, release) plus Small tests, which passes only when both do.\n'),
    ('.github/workflows/ci.yml', '# .github/required-checks.txt names each job: change the lanes or a name there too (#939, #945).\n', ''),
    ('.github/workflows/ci.yml', re.compile(r'\n  brain:\n.*?(?=\n  small-tests:\n)', re.S), ''),
    ('.github/workflows/ci.yml', '    needs: [app, release, brain]\n', '    needs: [app, release]\n'),
    ('.github/workflows/ci.yml', '      - name: All six Small-tests jobs passed\n', '      - name: Both Small-tests jobs passed\n'),
    ('.github/workflows/ci.yml', '          echo "app=${{ needs.app.result }} release=${{ needs.release.result }} brain=${{ needs.brain.result }}"\n',
     '          echo "app=${{ needs.app.result }} release=${{ needs.release.result }}"\n'),
    ('.github/workflows/ci.yml', '          test "${{ needs.brain.result }}" = success\n', ''),
    ('scripts/small-test.mjs', '//                                                               or our own tools changed, else "yes"\n',
     '//                                                               changed, else "yes"\n'),
    ('scripts/small-test.mjs', re.compile(r'//   node scripts/small-test\.mjs needed brain .*?lane n of <of> runs\n', re.S), ''),
    ('scripts/small-test.mjs', '|docs|tools|\\.claude)\\/', '|docs)\\/'),
    ('scripts/small-test.mjs', '/^(docs|release|installer|tools)\\//', '/^(docs|release|installer)\\//'),
    ('scripts/small-test.mjs', re.compile(r'// Lair only: brain tools\n.*?// End Lair only\n', re.S), ''),
    ('scripts/small-test.mjs', 'needed <app|release|brain|brain-lint> <base> <head> | needed docker [<base> <head>] | lane <n> <of> [<base> <head>]',
     'needed <app|release> <base> <head> | needed docker [<base> <head>]'),
    ('.github/workflows/a4-isolated.yml', re.compile(r'      # A pull request that changes only rule pages passes without running.*?GITHUB_OUTPUT"\n', re.S), ''),
    ('.github/workflows/a4-isolated.yml', "        if: steps.scope.outputs.rules_only != 'yes'\n", ''),
    ('.github/workflows/a4-isolated.yml', "        if: steps.scope.outputs.rules_only != 'yes'\n", ''),
    ('.github/workflows/a4-isolated.yml', "        if: steps.scope.outputs.rules_only != 'yes'\n", ''),
    ('.github/workflows/a4-isolated.yml', "        if: steps.scope.outputs.rules_only != 'yes'\n", ''),
    ('.github/workflows/a4-isolated.yml', "        if: always() && steps.scope.outputs.rules_only != 'yes'\n", '        if: always()\n'),
    ('.github/workflows/a4-isolated.yml', "steps.scope.outputs.rules_only != 'yes' && steps.a4.outcome", 'steps.a4.outcome'),
    ('.github/workflows/integration-isolated.yml', re.compile(r'          # A pull request that changes only rule pages.*?needed=no; fi\n', re.S), ''),
    # The list is the Lair's: the app has main's lock instead
    ('.github/workflows/integration-isolated.yml', '# .github/required-checks.txt names each lane: change the lanes or the name there too (#939).\n', ''),
    ('scripts/upstream-guard.mjs', re.compile(r"  \{ path: 'tools/brain/test_testbed\.py'.*?\n  \{ path: 'tools/brain/compose\.test\.yaml'.*?\n.*?\n", re.S),
     ''),  # the Lair's own files, which are not in the app
    ('README.md', ' The decisions behind it are in [docs/adr](docs/adr/).', ''),
    ('scripts/big-test.mjs', ' touches only docs, our own tools\n', ' touches only docs\n'),
    ('scripts/big-test.mjs', '/^(docs|release|tools)\\//', '/^(docs|release)\\//'),
    ('.gitignore', "# captured, scrubbed logs the brain tools' tests read\n!tools/brain/fixtures/**/*.log\n", ''),
    ('INSTALLATION.md', 'The full guide is #1022. The old install guide and upstream\'s auto-installers are archived in '
                        '[docs/upstream/install/](docs/upstream/install/README.md).\n', ''),
    ('SETUP.md', 'The full guide is #1022. The old setup walkthrough is archived in [docs/upstream/install/](docs/upstream/install/README.md).\n', ''),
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


# The copy's tests (#824), run one after another in its folder: `npm run <test>`, after npm ci.
TESTS = ('check', 'test:a4', 'test:integration')
# What a test reads of the copy, where it is known: (its files, a path ending in / a whole folder; package.json's scripts it
# runs). A test that reads only files the same as at the Lair's commit, and package.json but for its other scripts, takes
# that commit's kept pass instead of running. A test not named here always runs:
# check reads the edited files and its script differs, test:integration reads too much to name.
# What npm ci reads at the root besides package.json: node_modules is made from them.
NPM_CI = ('package-lock.json', 'npm-shrinkwrap.json', '.npmrc')
Reads = collections.namedtuple('Reads', 'paths scripts')
READS = {
    # run-ci.sh, in-namespace.sh and the scenarios; dist, which build makes from src with tsconfig.json; node_modules, which
    # npm ci makes from package-lock.json (or npm-shrinkwrap.json, in its place) and .npmrc's settings; ui/public and package.json,
    # copied into the sandbox; the hashes of src and ui/src. A file that is on neither side compares the same.
    'test:a4': Reads(('tests/a4/', 'src/', 'ui/src/', 'ui/public/', 'tsconfig.json', *NPM_CI), ('build', 'test:a4')),
    # run-ci.sh, in-namespace.sh, the suites and their worlds; the fixture folders in-namespace.sh copies (not the others, whose
    # READMEs the copy edits) and the unit tests' throwaway certificate; tests/a4's isolation probe; dist and node_modules as
    # above; ui/dist, which build:ui makes from ui/ with its own package files, and .gitignore, which Tailwind reads there. The
    # suites run as nobody in the sandbox, which cannot read the folder (test_cleancopy.py's ReadsTest holds this list to what
    # the runners copy).
    'test:integration': Reads(('tests/integration/', 'tests/a4/', *(f'tests/fixtures/{name}/' for name in
                                                              ('archives', 'cinemeta', 'nzbs', 'tmdb', 'anilist', 'anime-lists', 'tvdb')),
                          'tests/unit/fixtures/', 'src/', 'ui/', 'tsconfig.json', *NPM_CI, '.gitignore'),
                              ('build', 'build:ui', 'test:integration')),
}
# The scripts of package.json that npm ci runs by itself: its list in npm's docs (using-npm/scripts.md), and `dependencies`,
# which runs once node_modules changed.
INSTALL_SCRIPTS = ('preinstall', 'install', 'postinstall', 'prepublish', 'preprepare', 'prepare', 'postprepare', 'dependencies')
# How many commits of main, back from the Version's, are looked at for a kept pass of the same files: a merge that changes only
# what a test does not read (notes, the Lair's tools) runs fewer tests, so main's newest commit often has no pass of its own.
LOOK_BACK = 200
# A file in READS that the copy edits where no test looks, compared without those lines: in .gitignore, its comments and the
# lines on the Lair's tools/, those with a / before their end (`/tools/`, `tools/brain/x`): such a pattern holds only under the
# folder it names. `tools/` alone is any folder of that name at any depth (in ui/src too, which Tailwind reads), so it is compared.
UNREAD_LINES = {'.gitignore': lambda line: not line.strip() or line.startswith('#') or re.fullmatch(r'!?(/tools/.*|tools/.+)', line.rstrip())}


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


def app_files(commit, repo=None):
    """{path: (mode, bytes)} of the app at a commit."""
    repo = repo or REPO  # as it is when asked: a test points REPO at its stand-in Lair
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


def new_files(folder, base, files):
    """The paths of `files` that are not in the pushed commit `base`: they would reach the public repo for the first time."""
    if base is None:
        return []
    there = set(git(folder, 'ls-tree', '-r', '-z', '--name-only', base).decode().split('\0')[:-1])
    return sorted(set(files) - there)


WILDCARD = re.compile(r'[*?\[]')


def read_allow_new_file(path):
    """Reads one allowed new-file path per line, ignoring blank lines and # comments."""
    try:
        with open(os.path.expanduser(path), encoding='utf-8') as f:
            lines = f.read().splitlines()
    except OSError as e:
        raise Stop(f'--allow-new-file {path}: {e.strerror or e}') from e
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith('#')]


def check_allow_new(allow_new, added, require_all=True):
    """Refuses wildcards, paths that are not new, and (when `require_all`) any new file not named."""
    wild = [p for p in allow_new if WILDCARD.search(p)]
    if wild:
        raise Stop(f"wildcards are not allowed in --allow-new / --allow-new-file: {', '.join(wild)}. Name each new file one by one")
    allowed = set(allow_new)
    if require_all:
        unseen = [p for p in added if p not in allowed]
        if unseen:
            raise Stop(f"{len(unseen)} file(s) would go to the app's public repo for the first time: {', '.join(unseen)}. Nothing was made. "
                       'Look at each: once it belongs there, make the copy again with --allow-new (or --allow-new-file) and every path it names')
    not_new = sorted({p for p in allow_new if p not in set(added)})
    if not_new:
        raise Stop(f"path(s) in --allow-new / --allow-new-file are not new: {', '.join(not_new)}. Nothing was made")


def make(version, commit='HEAD', folder=FOLDER, repo=None, allow_new=()):
    """The app at `commit` as one commit in `folder`, a Git repo made here when it is not there. Returns that commit. A file the
    pushed copy does not have stops it unless `allow_new` names it."""
    repo = repo or REPO
    if not re.fullmatch(r'\d+\.\d+\.\d+(-test\.\d+)?', version):
        raise Stop(f'{version} is no Version: 0.2.0 or 0.2.0-test.1')
    folder = os.path.abspath(os.path.expanduser(folder))
    files = app_files(commit, repo)
    if os.path.lexists(folder):
        base = base_of(folder)
        check_allow_new(allow_new, new_files(folder, base, files))
    else:
        if subprocess.run(['git', '-C', os.path.dirname(folder), 'rev-parse'], capture_output=True).returncode == 0:
            raise Stop(f'{folder} is inside a Git repo: the copy goes outside every repo')
        check_allow_new(allow_new, [])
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


def not_ready_in_files(files, version):
    """What the publishing workflow (release/publishversion.py) would refuse this Version for, checked from in-memory files."""
    number, out = version.split('-')[0], []
    notes = f'release/notes/{number}.md'
    written = files[notes][1].decode('utf-8').strip() if notes in files else ''
    if not written:
        out.append(f'{notes}: the notes of this Version are not written')
    if 'package.json' not in files:
        return out + ['package.json: missing from the copy']
    own = json.loads(files['package.json'][1].decode('utf-8'))['version']
    return out + ([f'package.json: the number there is {own}, not {number}'] if own != number else [])


def dry_run(version, commit='HEAD', folder=FOLDER, repo=None):
    """Checks edits, new files and readiness for `version` without creating or changing `folder`."""
    repo = repo or REPO
    if not re.fullmatch(r'\d+\.\d+\.\d+(-test\.\d+)?', version):
        raise Stop(f'{version} is no Version: 0.2.0 or 0.2.0-test.1')
    folder = os.path.abspath(os.path.expanduser(folder))
    files = app_files(commit, repo)
    if os.path.lexists(folder):
        base = base_of(folder)
        added = new_files(folder, base, files)
    else:
        parent = os.path.dirname(folder)
        if os.path.isdir(parent) and subprocess.run(['git', '-C', parent, 'rev-parse'], capture_output=True).returncode == 0:
            raise Stop(f'{folder} is inside a Git repo: the copy goes outside every repo')
        base, added = None, []
    return files, base, added, not_ready_in_files(files, version)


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


# --------------------------------------------------------------------------- the copy's tests (#824)

def tested_files(repo, commit, paths):
    """{path: 'mode type blob'} of the files under `paths` at `commit`."""
    out = {}
    for entry in git(repo, 'ls-tree', '-r', '-z', '--full-tree', commit).decode().split('\0')[:-1]:
        meta, path = entry.split('\t', 1)
        if listed(path, paths):
            out[path] = meta  # its mode, type and blob: the same blob is the same bytes
    return out


def read_lines(repo, commit, path):
    """The lines of `path` at `commit` that a test reads: UNREAD_LINES's left out."""
    return [line for line in git(repo, 'show', f'{commit}:{path}').decode().splitlines() if not UNREAD_LINES[path](line)]


def package_as_run(repo, commit, scripts):
    """package.json at `commit` with only the `scripts` named, the ones npm runs before and after each, and the ones npm ci runs;
    None when it is not there or not JSON."""
    scripts = {*INSTALL_SCRIPTS, *(f'{when}{s}' for s in scripts for when in ('', 'pre', 'post'))}
    try:
        data = json.loads(git(repo, 'show', f'{commit}:package.json'))
    except (Stop, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get('scripts', {}), dict):
        return None
    return {**data, 'scripts': {k: v for k, v in data.get('scripts', {}).items() if k in scripts}}


def differs(test, lair, folder, repo=None):
    """Why the copy's `npm run <test>` cannot take a pass of the Lair's commit `lair`; None when every file it reads is the same."""
    repo = repo or REPO
    if test not in READS:
        return 'what it reads is not known (READS, tools/brain/cleancopy.py)'
    reads = READS[test]
    there, here = tested_files(repo, lair, reads.paths), tested_files(folder, 'HEAD', reads.paths)
    for path in sorted(there.keys() | here.keys()):
        if path in UNREAD_LINES and path in there and path in here:
            if read_lines(repo, lair, path) == read_lines(folder, 'HEAD', path):
                continue
        if there.get(path) != here.get(path):
            return f"{path} is not the same as at the Lair's {lair[:7]}"
    was = package_as_run(repo, lair, reads.scripts)
    if was is None or was != package_as_run(folder, 'HEAD', reads.scripts):
        return f"package.json is not the same as at the Lair's {lair[:7]}, the scripts {test} does not run left out"
    return None


def taken(test, lair, folder, repo=None):
    """Kept-pass reuse is disabled; every test runs directly in the clean copy."""
    return None, 'runs directly in clean copy'


def run(argv, folder):
    """One command in the copy's folder, what it prints shown as it comes; its exit code."""
    return subprocess.run(argv, cwd=folder, stdin=subprocess.DEVNULL, env={**os.environ}).returncode


def copy_tests(folder, commit='HEAD', repo=None):
    """The copy's TESTS: each runs directly in the clean copy. Returns what did not pass."""
    failed, installed = [], False
    for test in TESTS:
        print(f'  npm run {test} runs here', flush=True)
        if not installed:
            for argv in (['npm', 'ci'], ['npm', '--prefix', 'ui', 'ci']):
                code = run(argv, folder)
                if code:
                    return failed + [f"{' '.join(argv)} failed (exit {code})"]
            installed = True
        code = run(['npm', 'run', test], folder)
        if code:
            failed.append(f'npm run {test} failed (exit {code})')
    return failed


def main(argv=None):
    ap = argparse.ArgumentParser(prog='cleancopy.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('version')
    ap.add_argument('--commit', default='HEAD')
    ap.add_argument('--folder', default=FOLDER)
    ap.add_argument('--test', action='store_true', help="then the copy's tests, when nothing was found")
    ap.add_argument('--allow-new', action='extend', nargs='+', default=[], metavar='PATH', help='files the public repo never had, taken by name')
    ap.add_argument('--allow-new-file', action='append', default=[], metavar='FILE', help='file listing allowed new paths, one per line')
    ap.add_argument('--dry-run', action='store_true', help='report new files, readiness and edits without changing anything')
    a = ap.parse_args(argv)
    if why := freshfolder.refusal(REPO):
        print(f'cleancopy: {why}\nNothing was made.', file=sys.stderr)
        return 2
    folder = os.path.abspath(os.path.expanduser(a.folder))
    try:
        allow_new = list(a.allow_new)
        for path in a.allow_new_file:
            allow_new.extend(read_allow_new_file(path))
    except (Stop, OSError) as e:
        print(f'cleancopy: {e}', file=sys.stderr)
        return 2
    if a.dry_run:
        try:
            files, base, added, issues = dry_run(a.version, a.commit, folder, REPO)
            if allow_new:
                check_allow_new(allow_new, added, require_all=False)
        except (Stop, OSError) as e:
            print(f'cleancopy: {e}', file=sys.stderr)
            return 2
        print(f"Dry run: {folder} from {git(REPO, 'rev-parse', a.commit).decode()[:10]} ({len(files)} files); nothing changed.")
        print(f'Edits: all {len(EDITS)} fit.')
        if added:
            print(f'New files ({len(added)}):')
            for path in added:
                print(f'  {path}')
        elif base is None:
            print('New files: none (no pushed commit yet).')
        else:
            print('New files: none.')
        if issues:
            print('Not ready:')
            for issue in issues:
                print(f'  {issue}')
        else:
            print(f"Ready: notes and version number ({a.version.split('-')[0]}) are ready.")
        return 0
    try:
        made = make(a.version, a.commit, folder, REPO, allow_new)
        more = broken_links(folder) + not_ready(folder, a.version) + plainwords.finds(folder, a.version)
    except (Stop, OSError) as e:
        print(f'cleancopy: {e}', file=sys.stderr)
        return 2
    print(f"Made {folder} from {git(REPO, 'rev-parse', a.commit).decode()[:10]}: {len(git(folder, 'ls-files').splitlines())} files, commit {made}.")
    if not a.test:
        print(f"  its tests: the same line with --test, in the background ({', '.join(TESTS)}; one that reads only files the same as "
              "at this commit takes a kept pass of it)")
    code = cleansearch.say(cleansearch.search(cleansearch.Repo(folder)) + more)
    if not a.test:
        return code
    if code:
        print('Its tests are not run: the copy is made again once nothing is found.')
        return code
    print(f'Its tests, in {folder}:', flush=True)
    try:
        failed = copy_tests(folder, a.commit, REPO)
    except (Stop, OSError) as e:
        failed = [f'its tests could not run: {e}']
    print(*failed, f'{len(failed)} not passed' if failed else 'Its tests passed.', sep='\n')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
