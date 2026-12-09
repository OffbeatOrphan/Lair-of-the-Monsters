"""Everything saved before the split, and the last look right before the day (#763; split-plan.md steps 5 and 7). A Lair tool:
it never goes into the app's clean copy, and it changes nothing on GitHub.

    python3 -I tools/brain/splitsave.py save [--to DIR]       step 5: today's repo with all its branches, tickets and pull
                                                             requests, the Releases' files, the image's tags, the everyday
                                                             settings and the kept pull request as a patch, with fingerprints.
                                                             DIR is ~/kaijuflow-saved/<UTC time> unless named
    python3 -I tools/brain/splitsave.py verify DIR [--load]   the saved files against their fingerprints; --load also loads every
                                                             saved image into Docker under a name of its own, and removes it
    python3 -I tools/brain/splitsave.py lastlook DIR          step 7, right before the day

Exit 0: all saved and every fingerprint matches (verify: still matches; lastlook: nothing stops the day). 1: something does not
match or stops the day; each is said. 2: it could not run or GitHub did not answer: never "all is well".

How each thing comes back is in the README.md it writes in DIR. DIR holds the settings' keys: it is the owner's alone (mode 700),
on this laptop only, and in no Git repo.
"""
import argparse
import hashlib
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LAIR = os.path.dirname(os.path.dirname(HERE))  # today's clone, its branches shared by every worktree
sys.path[:0] = [HERE, os.path.join(LAIR, 'release')]  # python3 -I leaves them off
import board_checks  # noqa: E402
import versionfile  # noqa: E402

REPO = 'ReyesPascal/KaijuFlow'  # today's repo, before the split
GIT = f'https://github.com/{REPO}.git'
API = 'https://api.github.com'
REGISTRY = 'https://ghcr.io'
IMAGE = 'reyespascal/kaijuflow'  # the image the old copy runs; going back needs it once it is deleted (step 9)
OCI_MANIFEST = 'application/vnd.oci.image.manifest.v1+json'
KEPT_PR = 715  # stays open, untouched; saved as a patch
NEW_ACCOUNT = versionfile.REPO.partition('/')[0]  # must still be free right before the day
SETTINGS = '~/kaijuflow'  # the everyday copy's settings
RUNS = board_checks.RUNS


class CannotTell(Exception):
    """GitHub, git or Docker did not answer: never read as "all is well"."""


def git(*args, cwd=None):
    """git with none of this laptop's settings, logins or keys: what a stranger gets (the repo is public until go 1)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'SSH_'))}
    env |= {'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_TERMINAL_PROMPT': '0', 'LC_ALL': 'C'}
    r = subprocess.run(['git', *args], cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors='replace',
                       timeout=1800)
    if r.returncode:
        raise CannotTell(f"git {args[0]} failed: {(r.stderr.strip() or 'no reason given').splitlines()[-1]}")
    return r.stdout


def refs(where):
    """{ref: commit} of a repo, a bundle or an address."""
    if where.endswith('.bundle'):
        lines = git('bundle', 'list-heads', where)
    elif os.path.isdir(where) and not where.startswith(('http:', 'https:')):
        lines = git('for-each-ref', '--format=%(objectname) %(refname)', cwd=where)
    else:
        lines = git('ls-remote', where)
    return {ref: sha for sha, ref in (ln.split(None, 1) for ln in lines.splitlines()) if ref != 'HEAD' and not ref.endswith('^{}')}


def save_repo(to, finds):
    """GitHub's repo, every ref (pull requests' too), as a bundle; the laptop's branches and tags as another."""
    folder = os.path.join(to, 'repo')
    os.makedirs(folder)
    with tempfile.TemporaryDirectory(prefix='kf-splitsave-', dir=to) as tmp:
        mirror = os.path.join(tmp, 'mirror.git')
        git('clone', '-q', '--mirror', GIT, mirror)
        git('bundle', 'create', '-q', os.path.join(folder, 'github.bundle'), '--all', cwd=mirror)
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


def save(to):
    finds = []
    os.makedirs(to)
    os.chmod(to, 0o700)
    save_repo(to, finds)
    write_sums(to)
    return tell(finds, f'Saved in {to}; every fingerprint matches.')


def verify(to):
    finds = []
    check_sums(to, finds)
    return tell(finds, f'{to} still matches its fingerprints.')


def main(argv=None):
    p = argparse.ArgumentParser(prog='splitsave.py', description=__doc__.split('\n\n')[0])
    sub = p.add_subparsers(dest='what', required=True)
    s = sub.add_parser('save')
    s.add_argument('--to', default=os.path.join('~', 'kaijuflow-saved', time.strftime('%Y-%m-%dT%H%MZ', time.gmtime())))
    v = sub.add_parser('verify')
    v.add_argument('dir')
    a = p.parse_args(argv)
    try:
        if a.what == 'save':
            return save(os.path.abspath(os.path.expanduser(a.to)))
        if a.what == 'verify':
            return verify(os.path.abspath(a.dir))
    except CannotTell as e:
        print(f'Cannot tell: {e}', file=sys.stderr)
        return 2
    return 2


if __name__ == '__main__':
    sys.exit(main())
