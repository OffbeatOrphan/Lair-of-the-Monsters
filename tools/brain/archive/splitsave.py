"""Everything saved before the split, and the last look right before the day (#763; split-plan.md steps 5 and 7). A Lair tool:
it never goes into the app's clean copy, and it changes nothing on GitHub.

    python3 -I tools/brain/archive/splitsave.py save [--to DIR]       step 5: today's repo with all its branches, tickets and pull
                                                                     requests, the Releases' files, the image's tags, the everyday
                                                                     settings and the kept pull request as a patch, with fingerprints.
                                                                     DIR is ~/kaijuflow-saved/<UTC time> unless named
    python3 -I tools/brain/archive/splitsave.py verify DIR [--load]   the saved files against their fingerprints; --load also loads every
                                                                     saved image into Docker under a name of its own, and removes it
    python3 -I tools/brain/archive/splitsave.py lastlook DIR          step 7, right before the day

Exit 0: all saved and every fingerprint matches (verify: still matches; lastlook: nothing stops the day). 1: something does not
match or stops the day; each is said. 2: it could not run or GitHub did not answer: never "all is well".

How each thing comes back is in the README.md it writes in DIR. DIR holds the settings' keys: it is the owner's alone (mode 700),
on this laptop only, and in no Git repo.
"""
import argparse
import contextlib
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

BRAIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the live tools; this file is archived (#954)
LAIR = os.path.dirname(os.path.dirname(BRAIN))  # today's clone, its branches shared by every worktree
sys.path[:0] = [BRAIN, os.path.join(LAIR, 'release')]  # python3 -I leaves them off
import board_checks  # noqa: E402
import versionfile  # noqa: E402

REPO = 'ReyesPascal/KaijuFlow'  # today's repo, before the split
GIT = f'https://github.com/{REPO}.git'
API = 'https://api.github.com'
REGISTRY = 'https://ghcr.io'
IMAGE = 'reyespascal/kaijuflow'  # the image the old copy runs; going back needs it once it is deleted (step 9)
IMAGE_NAME = f'ghcr.io/{IMAGE}'  # what `docker load` names it, as the old copy's docker-compose.yml asks for it
OCI_MANIFEST = 'application/vnd.oci.image.manifest.v1+json'
OCI_INDEX = 'application/vnd.oci.image.index.v1+json'
MANIFESTS = (OCI_INDEX, OCI_MANIFEST, 'application/vnd.docker.distribution.manifest.list.v2+json',
             'application/vnd.docker.distribution.manifest.v2+json')
CHECK_NAME = 'docker.io/library/kf-saved-check'  # verify --load loads the saved images under it, and removes it: a full name, as
# Docker keeps a loaded name as written and finds only a full one again
KEPT_PR = 715  # stays open, untouched; saved as a patch
NEW_ACCOUNT = versionfile.REPO.partition('/')[0]  # must still be free right before the day
SETTINGS = '~/kaijuflow'  # the everyday copy's settings
RUNS = board_checks.RUNS


class CannotTell(Exception):
    """GitHub, git or Docker did not answer: never read as "all is well". `code`: the HTTP status GitHub gave, if any."""

    def __init__(self, text, code=None):
        super().__init__(text)
        self.code = code


def git(*args, cwd=None, env=None, raw=False):
    """git with none of this laptop's settings, logins or keys: what a stranger gets (the repo is public until go 1)."""
    clean = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'SSH_'))}
    clean |= {'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_TERMINAL_PROMPT': '0', 'LC_ALL': 'C', **(env or {})}
    r = subprocess.run(['git', *args], cwd=cwd, env=clean, stdin=subprocess.DEVNULL, capture_output=True, timeout=1800)
    if raw and not r.returncode:
        return r.stdout
    r.stdout, r.stderr = r.stdout.decode(errors='replace'), r.stderr.decode(errors='replace')
    if r.returncode:
        raise CannotTell(f"git {args[0]} failed: {(r.stderr.strip() or 'no reason given').splitlines()[-1]}")
    return r.stdout


_login = []


def login():
    """gh's login, asked once; it goes to GitHub's API and nowhere else (a stranger may ask 60 times an hour)."""
    if not _login:
        r = subprocess.run(['gh', 'auth', 'token'], capture_output=True, text=True, timeout=60)
        if r.returncode or not r.stdout.strip():
            raise CannotTell('gh gave no login (gh auth status)')
        _login.append(r.stdout.strip())
    return _login[0]


class _KeepLoginHome(urllib.request.HTTPRedirectHandler):
    """A redirect to another host goes there without the login (urllib would send it along)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            new.remove_header('Authorization')
        return new


_open = urllib.request.build_opener(_KeepLoginHome).open


def fetch(address, headers=None, with_login=False):
    """(bytes, the response's headers). The login goes only with the API's questions (`with_login`), never to another host."""
    headers = {'User-Agent': 'splitsave', **(headers or {})}
    if with_login:
        headers['Authorization'] = f'Bearer {login()}'
    try:
        with _open(urllib.request.Request(address, headers=headers), timeout=600) as r:
            return r.read(), r.headers
    except urllib.error.HTTPError as e:
        e.close()
        raise CannotTell(f'GitHub answered {e.code} for {address.split("?")[0]}', e.code) from None
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise CannotTell(f'GitHub did not answer for {address.split("?")[0]} ({type(e).__name__})') from None


def ask(path, kind=list):
    """The API's answer at `path`: a dict, or a list with all its pages."""
    out, address = kind(), f'{API}{path}' + ('?state=all&per_page=100' if kind is list else '')
    while address:
        data, headers = fetch(address, with_login=True)
        try:
            page = json.loads(data)
        except ValueError:
            page = None
        if not isinstance(page, kind):
            raise CannotTell(f'GitHub gave no real answer for {path}')
        out = out + page if kind is list else page
        more = re.search(r'<([^>]+)>; rel="next"', headers.get('Link') or '') if kind is list else None
        address = more and more[1]
    return out


def write_json(path, what):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        json.dump(what, f, indent=1, ensure_ascii=False)
        f.write('\n')


def save_texts(to, finds):
    """Tickets and pull requests with their comments and reviews, the labels and milestones, the repo's own page. Checked
    against GitHub's own counts: each ticket's number of comments, and the pull requests in the tickets' list."""
    r = f'/repos/{REPO}'
    saved = {'repo.json': ask(r, dict)}
    for name, path in (('issues', 'issues'), ('issue-comments', 'issues/comments'), ('pulls', 'pulls'),
                       ('pull-comments', 'pulls/comments'), ('labels', 'labels'), ('milestones', 'milestones')):
        saved[f'{name}.json'] = ask(f'{r}/{path}')
    pulls = saved['pulls.json']
    saved['pull-reviews.json'] = {str(p['number']): ask(f"{r}/pulls/{p['number']}/reviews") for p in pulls}
    for name, what in saved.items():
        write_json(os.path.join(to, 'github', name), what)
    counted = sum(i.get('comments') or 0 for i in saved['issues.json'])
    if counted != len(saved['issue-comments.json']):
        finds.append(f"GitHub counts {counted} comments on tickets and pull requests; {len(saved['issue-comments.json'])} were saved")
    listed = {i['number'] for i in saved['issues.json'] if 'pull_request' in i}
    for n in sorted(listed ^ {p['number'] for p in pulls}):
        finds.append(f'Pull request #{n} is in only one of GitHub\'s two lists: save again')
    return saved


def safe(name):
    if not name or name in ('.', '..') or '/' in name or '\0' in name:
        raise CannotTell(f'GitHub gave a name that is no file name: {name!r}')
    return name


def save_releases(to, finds):
    """Every Release's text, and its files, each checked against the fingerprint GitHub gives it. Downloaded as a stranger."""
    releases = ask(f'/repos/{REPO}/releases')
    write_json(os.path.join(to, 'github', 'releases.json'), releases)
    for rel in releases:
        tag = safe(rel['tag_name'])
        if rel.get('draft'):  # its files are not public, and a draft is not kept
            finds.append(f"The draft {tag}'s files are not saved: publish or delete the draft, then save again")
            continue
        for asset in rel.get('assets') or []:
            name = safe(asset['name'])
            data, _ = fetch(asset['browser_download_url'])
            path = os.path.join(to, 'releases', tag, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'wb') as f:
                f.write(data)
            if not asset.get('digest'):
                finds.append(f'{tag}/{name}: GitHub gives it no fingerprint to compare with')
            elif asset['digest'] != 'sha256:' + hashlib.sha256(data).hexdigest() or len(data) != asset.get('size'):
                finds.append(f"{tag}/{name} does not match GitHub's fingerprint")


def save_image(to, finds):
    """Every tag of the image, from the registry as a stranger, in an OCI image layout that `docker load` reads: each part named by
    its fingerprint, the manifests byte for byte, so the old copy's docker-compose.yml finds its image by the same fingerprint."""
    folder = os.path.join(to, 'image')
    blobs = os.path.join(folder, 'blobs', 'sha256')
    os.makedirs(blobs)
    data, _ = fetch(f'{REGISTRY}/token?scope=repository:{IMAGE}:pull&service=ghcr.io')
    try:
        auth = {'Authorization': f"Bearer {json.loads(data)['token']}"}  # a stranger's token: it may only read
        data, _ = fetch(f'{REGISTRY}/v2/{IMAGE}/tags/list', auth)
        tags = json.loads(data)['tags'] or []
    except (ValueError, KeyError, TypeError):
        raise CannotTell('The registry gave no real answer') from None
    if not tags:
        finds.append(f'The registry has no tag of {IMAGE}: nothing of the image is saved')

    def part(digest, data=None):
        """Saves the part named `digest` (asked for unless given); False when its bytes are not that fingerprint."""
        path = os.path.join(blobs, digest.removeprefix('sha256:'))
        if not os.path.exists(path):
            if data is None:
                data, _ = fetch(f'{REGISTRY}/v2/{IMAGE}/blobs/{digest}', auth)
            if 'sha256:' + hashlib.sha256(data).hexdigest() != digest:
                finds.append(f'A part of {IMAGE}, {digest}, does not match its fingerprint')
                return False
            with open(path, 'wb') as f:
                f.write(data)
        return True

    def manifest(ref):
        data, headers = fetch(f'{REGISTRY}/v2/{IMAGE}/manifests/{ref}', {**auth, 'Accept': ', '.join(MANIFESTS)})
        digest = headers.get('Docker-Content-Digest') or 'sha256:' + hashlib.sha256(data).hexdigest()
        kind = (headers.get('Content-Type') or '').split(';')[0]
        if part(digest, data):
            body = json.loads(data)
            for child in body.get('manifests') or []:
                manifest(child['digest'])
            for p in [body['config']] if body.get('config') else []:
                part(p['digest'])
            for p in body.get('layers') or []:
                part(p['digest'])
        return {'mediaType': kind, 'digest': digest, 'size': len(data)}

    index = []
    for tag in tags:
        m = manifest(tag)
        m['annotations'] = {'io.containerd.image.name': f'{IMAGE_NAME}:{tag}', 'org.opencontainers.image.ref.name': tag}
        index.append(m)
    write_json(os.path.join(folder, 'oci-layout'), {'imageLayoutVersion': '1.0.0'})
    write_json(os.path.join(folder, 'index.json'), {'schemaVersion': 2, 'mediaType': OCI_INDEX, 'manifests': index})


def check_image(to, finds, load=False):
    """Each saved part against its own name; with `load`, Docker loads them all under CHECK_NAME, and they are removed."""
    folder = os.path.join(to, 'image')
    blobs = os.path.join(folder, 'blobs', 'sha256')
    for name in sorted(os.listdir(blobs)) if os.path.isdir(blobs) else ():
        if hash_file(os.path.join(blobs, name)) != name:
            finds.append(f'image/blobs/sha256/{name} does not match its name')
    if not load:
        return
    try:
        with open(os.path.join(folder, 'index.json')) as f:
            index = json.load(f)
    except (OSError, ValueError):
        finds.append('image/index.json cannot be read: no image to load')
        return
    names = {}
    for m in index['manifests']:
        tag = m['annotations']['org.opencontainers.image.ref.name']
        names[tag] = f'{CHECK_NAME}:{tag}'
        m['annotations'] = {'io.containerd.image.name': names[tag], 'org.opencontainers.image.ref.name': tag}
    with tempfile.TemporaryFile() as tar:
        with tarfile.open(fileobj=tar, mode='w') as t:
            t.add(os.path.join(folder, 'oci-layout'), 'oci-layout')
            data = json.dumps(index).encode()
            info = tarfile.TarInfo('index.json')
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
            t.add(os.path.join(folder, 'blobs'), 'blobs')
        tar.seek(0)
        r = subprocess.run(['docker', 'load'], stdin=tar, capture_output=True, text=True, timeout=1800)
    said = r.stdout + r.stderr
    for tag, name in names.items():
        short = name.removeprefix('docker.io/library/')
        if r.returncode or not re.search(rf'^Loaded image: ({re.escape(name)}|{re.escape(short)})$', said, re.M):
            finds.append(f'The saved image {tag} did not load: {said.strip()[-200:] or "Docker said nothing"}')
    for name in names.values():
        rm = subprocess.run(['docker', 'image', 'rm', name], capture_output=True, text=True, timeout=300)
        if rm.returncode:
            finds.append(f'{name} was loaded and is still there ({(rm.stderr or rm.stdout).strip()[-200:]})')


def refs(where):
    """{ref: commit} of a repo, a bundle or an address."""
    if where.endswith('.bundle'):
        lines = git('bundle', 'list-heads', where)
    elif os.path.isdir(where) and not where.startswith(('http:', 'https:')):
        lines = git('for-each-ref', '--format=%(objectname) %(refname)', cwd=where)
    else:
        lines = git('ls-remote', where)
    return {ref: sha for sha, ref in (ln.split(None, 1) for ln in lines.splitlines()) if ref != 'HEAD' and not ref.endswith('^{}')}


def save_kept_patch(mirror, folder, finds):
    """The kept pull request's change on its base, as one patch; tried on that base, it must give the pull request's files."""
    head = f'refs/pull/{KEPT_PR}/head'
    base = git('merge-base', 'refs/heads/main', head, cwd=mirror).strip()
    patch = os.path.join(folder, f'pr-{KEPT_PR}.patch')
    with open(patch, 'wb') as f:
        f.write(git('diff', '--binary', '--full-index', base, head, cwd=mirror, raw=True))
    with tempfile.TemporaryDirectory(prefix='kf-splitsave-index-') as tmp:
        env = {'GIT_INDEX_FILE': os.path.join(tmp, 'index')}
        git('read-tree', base, cwd=mirror, env=env)
        git('apply', '--cached', patch, cwd=mirror, env=env)
        if git('write-tree', cwd=mirror, env=env).strip() != git('rev-parse', f'{head}^{{tree}}', cwd=mirror).strip():
            finds.append(f'pr-{KEPT_PR}.patch does not bring back the pull request\'s files')
    write_json(os.path.join(folder, f'pr-{KEPT_PR}.json'), {'base': base, 'head': git('rev-parse', head, cwd=mirror).strip()})


def save_settings(to, finds):
    """The everyday copy's settings folder, file by file, each copy's fingerprint the same as the file's before and after it was
    copied (the app may be on and writing); a database is opened from a copy of the saved one and checked."""
    home = os.path.expanduser(SETTINGS)
    into = os.path.join(to, 'settings')
    for root, dirs, names in os.walk(home):
        dirs.sort()
        here = os.path.join(into, os.path.relpath(root, home))
        os.makedirs(here, exist_ok=True)
        for n in sorted(names) + [d for d in dirs if os.path.islink(os.path.join(root, d))]:
            src, dst, rel = os.path.join(root, n), os.path.join(here, n), os.path.relpath(os.path.join(root, n), home)
            if os.path.islink(src):
                os.symlink(os.readlink(src), dst)
                continue
            for _ in range(3):
                try:
                    before = hash_file(src)
                    shutil.copy2(src, dst)
                    if before == hash_file(dst) == hash_file(src):
                        break
                except OSError as e:
                    finds.append(f'settings/{rel} could not be saved ({e.strerror or type(e).__name__})')
                    break
            else:
                finds.append(f'settings/{rel} kept changing while it was saved (the app writes it): save again with the app off')
                continue
            if n.endswith('.db'):
                check_database(dst, f'settings/{rel}', finds)


def check_database(path, rel, finds):
    with tempfile.TemporaryDirectory(prefix='kf-splitsave-db-') as tmp:
        for end in ('', '-wal'):  # opening it writes its log into it: a copy is opened, never the saved one
            if os.path.exists(path + end):
                shutil.copy2(path + end, os.path.join(tmp, 'x.db' + end))
        try:
            with contextlib.closing(sqlite3.connect(os.path.join(tmp, 'x.db'))) as db:
                said = db.execute('PRAGMA quick_check').fetchone()[0]
        except sqlite3.Error as e:
            said = str(e)
        if said != 'ok':
            finds.append(f'{rel} is no whole database: {said}')


def save_repo(to, finds):
    """GitHub's repo, every ref (pull requests' too), as a bundle; the laptop's branches and tags as another."""
    folder = os.path.join(to, 'repo')
    os.makedirs(folder)
    with tempfile.TemporaryDirectory(prefix='kf-splitsave-', dir=to) as tmp:
        mirror = os.path.join(tmp, 'mirror.git')
        git('clone', '-q', '--mirror', GIT, mirror)
        git('bundle', 'create', '-q', os.path.join(folder, 'github.bundle'), '--all', cwd=mirror)
        save_kept_patch(mirror, folder, finds)
        there, saved = refs(GIT), refs(os.path.join(folder, 'github.bundle'))
        if there != saved:
            finds.append(f'The saved repo is not what GitHub has now ({len(set(there.items()) ^ set(saved.items()))} refs differ): save again')
    laptop = os.path.join(folder, 'laptop.bundle')
    git('bundle', 'create', '-q', laptop, '--branches', '--tags', cwd=LAIR)
    mine = {r: s for r, s in refs(LAIR).items() if r.startswith(('refs/heads/', 'refs/tags/'))}
    if refs(laptop) != mine:
        finds.append("The saved laptop branches are not the laptop's: save again")


SUMS = 'SHA256SUMS'  # `sha256sum -c SHA256SUMS` in DIR reads it too


def hash_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def files(to):
    """Every file saved, by its path in DIR, but the fingerprints' own file."""
    for root, dirs, names in os.walk(to):
        dirs.sort()
        for n in sorted(names):
            rel = os.path.relpath(os.path.join(root, n), to)
            if rel != SUMS:
                yield rel


def write_sums(to):
    with open(os.path.join(to, SUMS), 'w') as f:
        for rel in files(to):
            f.write(f'{hash_file(os.path.join(to, rel))}  {rel}\n')


def check_sums(to, finds):
    try:
        with open(os.path.join(to, SUMS)) as f:
            sums = dict(reversed(ln.rstrip('\n').split('  ', 1)) for ln in f if ln.strip())
    except (OSError, ValueError) as e:
        raise CannotTell(f'{to} has no readable {SUMS} ({type(e).__name__})') from None
    there = set(files(to))
    for rel in sorted(set(sums) | there):
        if rel not in there:
            finds.append(f'{rel} is gone')
        elif rel not in sums:
            finds.append(f'{rel} was not saved: it has no fingerprint')
        elif hash_file(os.path.join(to, rel)) != sums[rel]:
            finds.append(f'{rel} has changed since it was saved')


def tell(finds, done):
    for f in finds:
        print(f)
    if not finds:
        print(done)
    return 1 if finds else 0


README = """# Saved before the split ({when})

Made by `tools/brain/archive/splitsave.py save` ({repo}, step 5 of the split's plan). On this laptop only: `settings/` holds the
everyday copy's keys. Check it first: `python3 -I tools/brain/archive/splitsave.py verify DIR [--load]`, or `sha256sum -c SHA256SUMS` here.

- `repo/github.bundle`: every ref GitHub had, pull requests' too. Back: `git clone --mirror repo/github.bundle repo.git`.
  `repo/laptop.bundle`: the laptop clone's branches and tags, the same way.
- `repo/pr-{pr}.patch`: pull request #{pr}'s change, on the base in `repo/pr-{pr}.json`: `git apply --index repo/pr-{pr}.patch`
  in a checkout of that base.
- `github/`: tickets, pull requests, their comments and reviews, labels, milestones, the Releases' texts and the repo's own page,
  as GitHub's API gave them.
- `releases/<tag>/`: each Release's files, matching GitHub's fingerprints when saved.
- `image/`: every tag of {image} as an OCI image layout, each part named by its fingerprint. Back, under the names the old copy
  asks for: `tar -C image -c oci-layout index.json blobs | docker load`.
- `settings/`: the folder {settings}, file by file. Back (both apps off): `cp -a settings/. {settings}/`.
"""


def save(to):
    finds = []
    os.makedirs(to)
    os.chmod(to, 0o700)
    save_repo(to, finds)
    save_texts(to, finds)
    save_releases(to, finds)
    save_image(to, finds)
    save_settings(to, finds)
    with open(os.path.join(to, 'README.md'), 'w') as f:
        f.write(README.format(when=time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime()), repo=REPO, pr=KEPT_PR, image=IMAGE_NAME,
                              settings=SETTINGS))
    write_sums(to)
    return tell(finds, f'Saved in {to}; every fingerprint matches.')


def verify(to, load=False):
    finds = []
    check_sums(to, finds)
    check_image(to, finds, load)
    return tell(finds, f'{to} still matches its fingerprints.')


def registry_tags():
    """{tag: the fingerprint of its manifest}, asked of the registry as a stranger."""
    data, _ = fetch(f'{REGISTRY}/token?scope=repository:{IMAGE}:pull&service=ghcr.io')
    try:
        auth = {'Authorization': f"Bearer {json.loads(data)['token']}"}
        data, _ = fetch(f'{REGISTRY}/v2/{IMAGE}/tags/list', auth)
        tags = json.loads(data)['tags'] or []
    except (ValueError, KeyError, TypeError):
        raise CannotTell('The registry gave no real answer') from None
    out = {}
    for tag in tags:
        data, headers = fetch(f'{REGISTRY}/v2/{IMAGE}/manifests/{tag}', {**auth, 'Accept': ', '.join(MANIFESTS)})
        out[tag] = headers.get('Docker-Content-Digest') or 'sha256:' + hashlib.sha256(data).hexdigest()
    return out


def read_saved(to, *path):
    try:
        with open(os.path.join(to, *path)) as f:
            return json.load(f)
    except (OSError, ValueError):
        raise CannotTell(f'{os.path.join(*path)} cannot be read in {to}') from None


def kept_parts(releases):
    """What of a Release counts for the save (not its downloads' count, which changes every day)."""
    return [(r.get('tag_name'), r.get('name'), r.get('body'), r.get('draft'), r.get('prerelease'),
             [(a.get('name'), a.get('digest'), a.get('size')) for a in r.get('assets') or []]) for r in releases]


def newest(items):
    return max((i.get('updated_at') or '' for i in items), default='')


def look_name():
    try:
        fetch(f'{API}/users/{NEW_ACCOUNT}', with_login=True)
    except CannotTell as e:
        if e.code == 404:
            return None, f'{NEW_ACCOUNT} is still free'
        raise
    return f'{NEW_ACCOUNT} is taken: the rename (go 2) cannot happen as planned', None


def look_at_work():
    try:
        r = subprocess.run(['herdr', 'agent', 'list'], capture_output=True, text=True, timeout=30)
        agents = json.loads(r.stdout)['result']['agents'] if not r.returncode else None
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        agents = None
    if agents is None:
        raise CannotTell('herdr did not list the agents')
    me = os.environ.get('HERDR_PANE_ID')
    busy = [f"{a.get('name')} ({'asking' if a.get('agent_status') == 'blocked' else 'working'})" for a in agents
            if a.get('agent_status') in ('working', 'blocked') and a.get('pane_id') != me]
    check = board_checks.read_check(RUNS)
    if check and check.get('state') in ('starting', 'running'):
        busy.append(f"a {check.get('kind') or 'check'} ({check['state']})")
    if busy:
        return f"At work: {', '.join(busy)}", None
    return None, 'No other agent and no check at work'


def look_main():
    stops = []
    trees = git('worktree', 'list', '--porcelain', cwd=LAIR)
    main_tree = trees.split('\n', 1)[0].removeprefix('worktree ')
    changed = [ln[3:] for ln in git('status', '--porcelain', cwd=main_tree).splitlines()]
    if changed:
        stops.append(f"The main checkout {main_tree} has uncommitted files: {', '.join(changed[:10])}")
    pulls = [p for p in ask(f'/repos/{REPO}/pulls') if p.get('state') == 'open' and p['number'] != KEPT_PR]
    if pulls:
        stops.append('Open pull requests: ' + ', '.join(f"#{p['number']} {p.get('title') or ''}".strip() for p in pulls))
    return stops, (None if stops else f'Nothing open on main (#{KEPT_PR} stays open, saved as a patch)')


def look_saved(to):
    """The save still whole, and nothing on GitHub newer than it."""
    stops = []
    check_sums(to, stops)
    check_image(to, stops)
    if refs(GIT) != refs(os.path.join(to, 'repo', 'github.bundle')):
        stops.append('The repo on GitHub has changed since the save: save again')
    if newest(ask(f'/repos/{REPO}/issues')) != newest(read_saved(to, 'github', 'issues.json')):
        stops.append('A ticket or pull request has changed since the save: save again')
    if kept_parts(ask(f'/repos/{REPO}/releases')) != kept_parts(read_saved(to, 'github', 'releases.json')):
        stops.append('The Releases have changed since the save: save again')
    saved = {m['annotations']['org.opencontainers.image.ref.name']: m['digest'] for m in read_saved(to, 'image', 'index.json')['manifests']}
    if registry_tags() != saved:
        stops.append(f'The image {IMAGE} has changed since the save: save again')
    return stops, (None if stops else f'The save in {to} is whole and nothing on GitHub is newer')


def look_email():
    """The owner's email setting (step 6), as far as this login may read it; never a stop, never an address shown."""
    try:
        data, _ = fetch(f'{API}/user/emails', with_login=True)
        primary = next(e for e in json.loads(data) if e.get('primary'))
    except (CannotTell, ValueError, StopIteration, TypeError, AttributeError):
        return "The owner's email setting cannot be read with this login: it is the owner's to look at (GitHub, Settings, Emails)"
    on = 'on' if primary.get('visibility') == 'private' else 'off'
    return (f'Keep my email addresses private: {on}. "Block command line pushes that expose my email" cannot be read by any login: '
            'the owner looks')


def last_look(to):
    stops, cannot = [], []
    for look in (look_name, look_at_work, look_main, lambda: look_saved(to)):
        try:
            stop, fine = look()
        except CannotTell as e:
            cannot.append(str(e))
            continue
        stops += [stop] if isinstance(stop, str) else stop or []
        if fine:
            print(f'Fine: {fine}')
    print(look_email())
    for s in stops:
        print(f'Stops the day: {s}')
    for c in cannot:
        print(f'Cannot tell: {c}')
    if not stops and not cannot:
        print('Nothing stops the day.')
    return 1 if stops else 2 if cannot else 0


def main(argv=None):
    p = argparse.ArgumentParser(prog='splitsave.py', description=__doc__.split('\n\n')[0])
    sub = p.add_subparsers(dest='what', required=True)
    s = sub.add_parser('save')
    s.add_argument('--to', default=os.path.join('~', 'kaijuflow-saved', time.strftime('%Y-%m-%dT%H%MZ', time.gmtime())))
    v = sub.add_parser('verify')
    v.add_argument('dir')
    v.add_argument('--load', action='store_true')
    k = sub.add_parser('lastlook')
    k.add_argument('dir')
    a = p.parse_args(argv)
    try:
        if a.what == 'save':
            return save(os.path.abspath(os.path.expanduser(a.to)))
        if a.what == 'verify':
            return verify(os.path.abspath(a.dir), a.load)
        if a.what == 'lastlook':
            return last_look(os.path.abspath(a.dir))
    except CannotTell as e:
        print(f'Cannot tell: {e}', file=sys.stderr)
        return 2
    return 2


if __name__ == '__main__':
    sys.exit(main())
