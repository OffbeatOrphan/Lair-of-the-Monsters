"""Makes the public app's folder, and the workshop without the app, out of today's one repo (#718). Nothing here asks
GitHub to change anything, and nothing is pushed.

    python3 -I tools/brain/appsplit.py make FOLDER [--commit C] [settings]   the app's files at a commit, in a new Git repo of
                                                                             two commits, then searched
    python3 -I tools/brain/appsplit.py look FOLDER [--names FILE]            only the search: quotes of the owner, keys, private
                                                                             names and broken links; exit 1 when it finds any
    python3 -I tools/brain/appsplit.py release FOLDER                        0.1.0's Release saved: its files, its notes as they
                                                                             are and cleaned, and SHA256SUMS
    python3 -I tools/brain/appsplit.py rest CHECKOUT                         takes the app out of a clean workshop checkout
                                                                             (`git rm`, not committed)

What goes where is in the lists below; a tracked file in neither list stops `make`, and so does an EDIT that no longer fits.
The owner's undecided points are `make`'s settings, each with the suggested answer as its default. The first commit holds only
FIRST (the licence, the credit and the README): 0.1.0's tag goes on it, at the owner's go, so no workflow starts and its
"Source code" download holds only those. This script makes no tag.

It is used up by the split: `rest` takes it out too.
"""
import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tokenize

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# A path ending in / is a whole folder. The longest entry that fits a file decides.
APP = ('src/', 'ui/', 'tests/', 'installer/', 'release/', 'scripts/', '.github/workflows/', 'docs/assets/', 'docs/upstream/UPSTREAM.md',
       'docs/upstream/icons/pwa-512x512.png',  # tests/unit/upstream-guard.test.ts reads its bytes
       '.dockerignore', '.env.example', '.gitignore', 'DEVELOPING.md', 'Dockerfile', 'INSTALLATION.md', 'LICENSE', 'README.md', 'SETUP.md',
       'docker-compose.yml', 'package.json', 'package-lock.json', 'tsconfig.json', 'tsconfig.test.json')
WORKSHOP = ('tools/', 'docs/', '.claude/', 'CLAUDE.md', 'GLOSSARY.md',
            '.github/workflows/altmount-watch.yml')  # it makes tickets, which are the workshop's
# In the app too when strangers may read the decisions, the GLOSSARY and the agents' pages (--agent-pages)
PAGES = ('docs/adr/', 'docs/agents/', 'GLOSSARY.md', 'CLAUDE.md')
# The app's files the workshop keeps a copy of, because it uses them itself
BOTH = ('LICENSE', '.gitignore', 'DEVELOPING.md', 'docs/upstream/')
FIRST = ('LICENSE', 'README.md', 'docs/upstream/UPSTREAM.md', 'docs/assets/')
USED_UP = ('tools/brain/appsplit.py', 'tools/brain/test_appsplit.py')

# (file, what is there now, what the app has instead). In a Markdown file, DROP takes a whole `## ` section out.
DROP = object()
EDITS = (
    ('package.json', '    "check:brain": "bash tools/brain/check.sh",\n', ''),
    ('package.json', ' && npm run check:brain"', '"'),
    ('README.md', ' The decisions behind it are in [docs/adr](docs/adr/).', ''),
    ('INSTALLATION.md', 'The full guide is #522. The old install guide and upstream\'s auto-installers are archived in '
                        '[docs/upstream/install/](docs/upstream/install/README.md).\n', ''),
    ('SETUP.md', 'The full guide is #522. The old setup walkthrough is archived in [docs/upstream/install/](docs/upstream/install/README.md).\n', ''),
    ('DEVELOPING.md', 'How KaijuFlow is built, tested and checked, the settings only development uses (the dev switch and the owner\'s '
                      'tuning numbers), and how a Version is made.',
     'How KaijuFlow is built and tested, and the settings only development uses (the dev switch and the owner\'s tuning numbers).'),
    ('DEVELOPING.md', 'typecheck of the tests, the brain tools', 'typecheck of the tests, the Installer'),
    ('DEVELOPING.md', 'npm run check:brain        # the speed-check tools: compile, lint, tests', 'npm run check:release      # the Installer and '
                      'what publishes a Version: compile, lint, tests'),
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


def in_app(path, agent_pages=False):
    """Whether a tracked file goes to the app; Stop when no list names it."""
    app, workshop = listed(path, APP), listed(path, WORKSHOP)
    if not app and not workshop:
        raise Stop(f'{path} is in neither list: put it, or its folder, in APP or WORKSHOP (tools/brain/appsplit.py)')
    return app > workshop or agent_pages and bool(listed(path, PAGES))


def edited(path, data, agent_pages=False):
    for name, old, new in EDITS:
        if name != path or agent_pages and isinstance(new, str) and isinstance(old, str) and any(p in old for p in ('docs/adr', 'docs/agents', 'GLOSSARY')):
            continue
        text = data.decode()
        if new is DROP:
            changed = re.sub(rf'^## {re.escape(old)}\n.*?(?=^## |\Z)', '', text, count=1, flags=re.M | re.S)
        elif isinstance(old, str):
            changed = text.replace(old, new, 1)
        else:
            changed = old.sub(new, text, count=1)
        if changed == text:
            raise Stop(f'{path} no longer holds what an edit changes: {str(getattr(old, "pattern", old))[:80]!r} (EDITS, tools/brain/appsplit.py)')
        data = (changed.rstrip('\n') + '\n').encode()
    return data


def app_files(repo, commit, agent_pages=False):
    """{path: (mode, bytes)} of the app at a commit."""
    files = {}
    with tarfile.open(fileobj=io.BytesIO(git(repo, 'archive', '--format=tar', commit))) as tar:
        for m in tar:
            if m.isdir() or not in_app(m.name, agent_pages):
                continue
            if not m.isfile():
                raise Stop(f'{m.name} is a link: the app takes plain files only')
            files[m.name] = (0o755 if m.mode & 0o100 else 0o644, edited(m.name, tar.extractfile(m).read(), agent_pages))
    missing = {name for name, *_ in EDITS} - set(files)
    if missing:
        raise Stop(f"an edit names a file that is not in the app: {', '.join(sorted(missing))}")
    return files


def make(folder, commit, author, email, agent_pages=False, repo=REPO):
    """The app in a new Git repo at `folder`: FIRST in its first commit, everything in its second. Returns both commits."""
    if os.path.lexists(folder):
        raise Stop(f'{folder} is there already: name a new folder, or take that one away first')
    if subprocess.run(['git', '-C', os.path.dirname(os.path.abspath(folder)), 'rev-parse'], capture_output=True).returncode == 0:
        raise Stop(f'{folder} is inside a Git repo: the app goes outside every repo')
    files = app_files(repo, commit, agent_pages)
    os.makedirs(folder)
    git(folder, 'init', '-q', '-b', 'main')
    who = {f'GIT_{w}_{k}': v for w in ('AUTHOR', 'COMMITTER') for k, v in (('NAME', author), ('EMAIL', email))}
    commits = []
    for names, words in (([f for f in files if listed(f, FIRST)], 'KaijuFlow: its licence, its credit and its README'), (files, 'KaijuFlow')):
        for name in names:
            mode, data = files[name]
            path = os.path.join(folder, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'wb') as f:
                f.write(data)
            os.chmod(path, mode)
        git(folder, 'add', '-f', '-A')
        git(folder, '-c', 'commit.gpgsign=false', 'commit', '-q', '--no-verify', '-m', words, env=who)
        commits.append(git(folder, 'rev-parse', 'HEAD').decode().strip())
    return commits


# --------------------------------------------------------------------------- the search

# The owner named beside something in quotes, either way round, on one line or over two
QUOTE = re.compile(r'\bowner\b[^"“”\n]{0,120}["“][^"“”]{3,}["”]|["“][^"“”\n]{3,}["”][^"“”\n]{0,40}\bowner\b', re.I)
# What it finds that is no quote of the owner: (file, the words in quotes). Looked at by hand, 2026-12-07.
NO_QUOTE = (('.github/workflows/publish-version.yml', 'How a Version is made'),  # a page's heading
            ('installer/test_signature.py', 'The signature'),  # a spec's heading
            ('scripts/ui-shots.mjs', 'Forgot your login?'), ('src/auth/recovery.ts', 'Forgot your login?'),  # the settings app's own words
            ('ui/src/app/auth/Forgot.tsx', 'Forgot your login?'), ('ui/src/app/setup/CreateLogin.tsx', 'No sign-in'))
KEYS = (('a private key', re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY')),
        ('a GitHub token', re.compile(r'\b(?:gh[opsru]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})')),
        ('another service\'s key', re.compile(r'\b(?:sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|xox[abpr]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35})')),
        ('a key in an address or a setting', re.compile(r'(?i)(?:api_?key|r|token|secret|passw(?:or)?d)["\']?\s*[=:]\s*["\']?([0-9a-f]{32}|[0-9a-f]{40})\b')),
        ('a login token', re.compile(r'\beyJ[\w-]{15,}\.eyJ[\w-]{15,}\.[\w-]{20,}')))
KNOWN = {'tests/unit/fixtures/self-signed-key.pem': 'a private key'}  # made for that test, which starts a server with it
CAPTURED = ('.json', '.xml', '.tsv')  # what services answered: no quote of the owner, and a cast can hold anyone's first name
MADE_UP = re.compile(r'(.)\1{7}|0123456789|deadbeef', re.I)  # a test's own key: one character over and over, or a row of them
LINK = re.compile(r'\]\((?!\w+:|#)<?([^)#>\s]+)')


def private_names(names_file=None):
    """The owner's name, address and folders, from Git's settings and this machine, and one a line from `names_file`:
    never written in this repo. GitHub's public account name is no secret, so a part of it is not looked for alone."""
    def config(key):
        return subprocess.run(['git', '-C', REPO, 'config', key], capture_output=True, text=True).stdout.strip()
    name, email, home = config('user.name'), config('user.email'), os.path.expanduser('~')
    public = 'reyespascal'
    names = {name, email, email.partition('@')[2], home, *(part for part in name.split() if part.lower() not in public)}
    if names_file:
        with open(names_file, encoding='utf-8') as f:
            names |= {line.strip() for line in f if line.strip() and not line.startswith('#')}
    return sorted(n for n in names if len(n) > 2 and n != 'users.noreply.github.com')


def prose(path, text):
    """(line number, text) of what a person wrote: of a Python file its comments and long strings, since its code is full of
    quotes; of any other file every line."""
    if not path.endswith('.py'):
        return list(enumerate(text.split('\n'), 1))
    out = []
    for t in tokenize.generate_tokens(io.StringIO(text).readline):
        if t.type == tokenize.COMMENT or t.type == tokenize.STRING and t.string.lstrip('rbfuRBFU').startswith('"""'):
            out += [(t.start[0] + i, line.replace('"""', '')) for i, line in enumerate(t.string.split('\n'))]
    return out


def quotes(path, text):
    lines = prose(path, text)
    for i, (n, line) in enumerate(lines):
        after = re.sub(r'^\s*(?://|\*|#|--|>)?\s*', '', lines[i + 1][1]) if i + 1 < len(lines) and lines[i + 1][0] == n + 1 else ''
        found = QUOTE.search(f'{line} {after}')
        if found and found.start() < len(line) and not any(path == p and f'"{words}"' in found[0] for p, words in NO_QUOTE):
            yield n, f'maybe the owner\'s words: {found[0][:160]}'


def look(folder, names):
    """Every finding in a folder's tracked files, one line each. A key is named, never shown."""
    tracked = [p for p in git(folder, 'ls-files', '-z').decode().split('\0') if p]
    out = []
    named = [(n, re.compile(rf'(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])', re.I)) for n in names]
    for path in tracked:
        with open(os.path.join(folder, path), 'rb') as f:
            data = f.read()
        raw = data.decode('latin-1')
        for n, line in enumerate(f'{path}\n{raw}'.split('\n')):
            out += [f'{path}:{n}: a private name ({i + 1} of {len(named)})' for i, (name, rx) in enumerate(named)
                    if rx.search(line) and not (name.isalpha() and path.endswith(CAPTURED))]
            out += [f'{path}:{n}: {what}' for what, rx in KEYS for m in rx.finditer(line)
                    if not MADE_UP.search(m[0]) and KNOWN.get(path) != what]
        if b'\0' in data[:8000]:
            continue
        text = data.decode('utf-8', 'replace')
        if not path.endswith(CAPTURED):
            out += [f'{path}:{n}: {what}' for n, what in quotes(path, text)]
        if path.endswith('.md'):
            for n, line in enumerate(text.split('\n'), 1):
                out += [f'{path}:{n}: a link to {to}, which is not here' for to in LINK.findall(line)
                        if not os.path.exists(os.path.join(folder, os.path.dirname(path), to))]
    return out


# --------------------------------------------------------------------------- 0.1.0's Release, and the workshop's rest

def clean_notes(body):
    """A Release's notes for the new repo: without the fold of old pull requests and the tickets' numbers, which would mean
    others there. What is between ``` lines, the two lines people copy, stays to the letter."""
    body = re.sub(r'\n*<details><summary>Every pull request.*?</details>', '', body.replace('\r\n', '\n'), flags=re.S)
    parts = re.split(r'(^```.*?^```$)', body, flags=re.M | re.S)
    return ''.join(p if i % 2 else re.sub(r' \((?:spec )?#\d+\)', '', p) for i, p in enumerate(parts)).strip() + '\n'


def save_release(folder, tag='v0.1.0', repo='ReyesPascal/KaijuFlow', run=subprocess.run):
    """The Release's files as GitHub has them, each held to GitHub's own fingerprint. Only reads."""
    def gh(*args):
        r = run(['gh', 'release', *args, '--repo', repo], capture_output=True, text=True)
        if r.returncode:
            raise Stop(f'gh release {args[0]}: {r.stderr.strip()}')
        return r.stdout
    os.makedirs(os.path.join(folder, 'files'))
    about = json.loads(gh('view', tag, '--json', 'tagName,name,body,assets,isPrerelease,publishedAt,targetCommitish'))
    gh('download', tag, '--dir', os.path.join(folder, 'files'))
    sums = {}
    for a in about['assets']:
        with open(os.path.join(folder, 'files', a['name']), 'rb') as f:
            sums[a['name']] = hashlib.sha256(f.read()).hexdigest()
        if a.get('digest') != 'sha256:' + sums[a['name']]:
            raise Stop(f"{a['name']} is not the file GitHub lists (its fingerprint differs)")
    if sorted(sums) != sorted(os.listdir(os.path.join(folder, 'files'))):
        raise Stop('the files saved are not the ones the Release lists')
    for name, text in (('release.json', json.dumps(about, indent=1) + '\n'), ('notes-as-published.md', about['body']), ('notes-clean.md', clean_notes(about['body'])),
                       ('SHA256SUMS', ''.join(f'{s}  files/{n}\n' for n, s in sorted(sums.items())))):
        with open(os.path.join(folder, name), 'w', encoding='utf-8', newline='') as f:
            f.write(text)
    return sums


def rest(checkout):
    """Take the app out of a clean checkout, not committed: what is left is the workshop, with a package.json for its check."""
    if git(checkout, 'status', '--porcelain').strip():
        raise Stop(f'{checkout} has work that is not committed')
    tracked = [p for p in git(checkout, 'ls-files', '-z').decode().split('\0') if p]
    gone = [p for p in tracked if p in USED_UP or in_app(p) and not listed(p, BOTH)]
    for i in range(0, len(gone), 500):
        git(checkout, 'rm', '-q', '--', *gone[i:i + 500])
    with open(os.path.join(checkout, 'package.json'), 'w') as f:
        json.dump({'name': 'kaijuflow-workshop', 'private': True, 'scripts': {'check': 'bash tools/brain/check.sh', 'check:brain': 'bash tools/brain/check.sh'}}, f, indent=2)
        f.write('\n')
    git(checkout, 'add', 'package.json')
    return len(gone)


def main(argv=None):
    ap = argparse.ArgumentParser(prog='appsplit.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    do = ap.add_subparsers(dest='do', required=True)
    m = do.add_parser('make')
    m.add_argument('folder')
    m.add_argument('--commit', default='HEAD')
    m.add_argument('--agent-pages', action='store_true', help="strangers may read the decisions, the GLOSSARY and the agents' pages (suggested: no)")
    m.add_argument('--author', default='ReyesPascal', help='the name on the public commits')
    m.add_argument('--email', default='282180860+ReyesPascal@users.noreply.github.com', help="the address on them (default: GitHub's hidden one)")
    m.add_argument('--workshop-name', default='KaijuFlow-workshop', help="what today's repo will be called")
    m.add_argument('--public-tickets', action='store_true', help='strangers can open tickets on the public repo (suggested: no)')
    look_ = do.add_parser('look')
    look_.add_argument('folder')
    for p in (m, look_):
        p.add_argument('--names', metavar='FILE', help='more private names to look for, one a line; keep it out of both repos')
    do.add_parser('release').add_argument('folder')
    do.add_parser('rest').add_argument('checkout')
    a = ap.parse_args(argv)
    try:
        if a.do == 'release':
            sums = save_release(a.folder)
            print(f'Saved in {a.folder}:', *(f'  {s}  {n}' for n, s in sorted(sums.items())), sep='\n')
            return 0
        if a.do == 'rest':
            print(f'Took {rest(a.checkout)} files out of {a.checkout}: look at it, then commit.')
            return 0
        if a.do == 'make':
            first, whole = make(a.folder, a.commit, a.author, a.email, a.agent_pages)
            print(f"Made {a.folder} from {git(REPO, 'rev-parse', a.commit).decode()[:10]}: {len(git(a.folder, 'ls-files').splitlines())} files.\n"
                  f'  first commit (for the tag v0.1.0): {first}\n  the app: {whole}, by {a.author} <{a.email}>\n'
                  f"  for GitHub, at the owner's go: today's repo becomes {a.workshop_name}; tickets on the public repo: {'on' if a.public_tickets else 'off'}\n"
                  f'  its tests, in {a.folder}: npm ci, npm --prefix ui ci, then kf-suite-lock "npm run check", "npm run test:a4" and "npm run test:integration"')
        found = look(a.folder, private_names(a.names))
    except (Stop, OSError) as e:
        print(f'appsplit: {e}', file=sys.stderr)
        return 2
    print(*found, f'{len(found)} found' if found else 'The search found no quote, key, private name or broken link.', sep='\n')
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main())
