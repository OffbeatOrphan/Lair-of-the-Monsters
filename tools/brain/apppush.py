"""Door 1 of the app's public repo (#753): the check that the app's clone runs before every push, from its pre-push hook.

Nothing is pushed unless all of this holds for every branch and tag in the push:
- Old history: every first commit it goes back to is the public repo's own first commit (the one its main goes back to, and
  FIRST_COMMIT once that is filled in), so a history merged in is refused too. To an empty repo goes one commit, to main.
- Every new commit and tag is by the public stand-in author, so that an address on no list cannot go out with one.
- The clean test (cleansearch.py) finds nothing in the new commits, each one read whole, the tags and the branch's name.
Not able to tell is a no. Taking a branch or tag away sends nothing and passes.

cleancopy.py puts the hook in (`install`). The hook names this file in the main checkout, the clone and HOME, and starts it without
the shell's other variables: a HOME or a GIT_ name set for one push does not choose what is looked for. Git runs no hook for
`git push --no-verify`, `git send-pack` or another hooks path: appguard.py refuses agents those.
"""
import os
import re
import shlex
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for _folder in (HERE, os.path.join(os.path.dirname(os.path.dirname(HERE)), 'release')):
    if _folder not in sys.path:
        sys.path.insert(0, _folder)  # python3 -I leaves them off
import cleansearch  # noqa: E402
import versionfile  # noqa: E402
from cleansearch import CannotRun, git  # noqa: E402

APP = versionfile.REPO
FIRST_COMMIT = '24d5c6152a2a4cf69936796b10898ac4d40a6fea'  # the public repo's first commit, its whole number (first push, 2026-12-09)
TOOL = None  # tests name this checkout's file; None: the main checkout's, which no worktree takes away with it
KEPT = ('SSH_AUTH_SOCK', 'DBUS_SESSION_BUS_ADDRESS', 'XDG_RUNTIME_DIR')  # what a login may need


def hook(clone):
    """The text of the pre-push hook of the app's clone."""
    tool = TOOL or os.path.join(os.path.dirname(os.path.realpath(os.path.join(HERE, os.fsdecode(git(HERE, 'rev-parse', '--git-common-dir').rstrip(b'\n'))))),
                                'tools', 'brain', 'apppush.py')
    kept = ' '.join(f'{k}="${k}"' for k in KEPT)
    return ('#!/bin/sh\n# Door 1 (#753): nothing old or private is pushed. Made by tools/brain/cleancopy.py; the guard refuses a push when it was changed.\n'
            f"exec env -i HOME={shlex.quote(os.path.expanduser('~'))} PATH=/usr/local/bin:/usr/bin:/bin {kept} \\\n"
            f'  python3 -I {shlex.quote(tool)} {shlex.quote(os.path.realpath(clone))} "$2"\n')


def install(clone):
    """Puts the hook in the clone, in place of any other, for all its worktrees."""
    path = os.path.join(clone, '.git', 'hooks', 'pre-push')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.new', 'w') as f:
        f.write(hook(clone))
    os.chmod(path + '.new', 0o755)
    os.replace(path + '.new', path)


def public_main(clone, url):
    """The commit the repo at `url` has as its main; None when the repo is empty."""
    there = dict(reversed(line.split('\t')) for line in git(clone, 'ls-remote', '--', url).decode().splitlines())
    if there and 'refs/heads/main' not in there:
        raise CannotRun('the repo it goes to has no main, so its first commit is not known')
    return there.get('refs/heads/main')


def roots(clone, sha):
    return set(git(clone, 'rev-list', '--max-parents=0', sha, '--').decode().split())


def first_commit(clone, main, url):
    """The first commit of the public repo whose main is `main`; None when the repo is empty."""
    first = None
    if main:
        try:
            first, = roots(clone, main)
        except CannotRun:
            raise CannotRun('this clone does not have the newest commit of the repo it goes to: `git fetch` first') from None
        except ValueError:
            raise CannotRun('the repo it goes to has more than one first commit: old history may be in it, tell the owner') from None
    if FIRST_COMMIT and APP.lower() in url.lower() and first != FIRST_COMMIT:
        raise CannotRun("the public repo does not go back to its own first commit any more: tell the owner")
    return first


def strangers(clone, sha, main):
    """The new commits, and the tags on the way to them, that someone else than the stand-in made or committed."""
    who = '{} <{}>'.format(*cleansearch.STAND_IN)
    out = []
    while git(clone, 'cat-file', '-t', sha).strip() == b'tag':
        data = git(clone, 'cat-file', 'tag', sha).decode('utf-8', 'replace')
        if not re.search(rf'^tagger {re.escape(who)} \d+ [+-]\d+$', data.partition('\n\n')[0], re.M):
            out.append(f'the tag {sha[:10]} is not by the stand-in author')
        sha = data.split()[1]
    new = git(clone, 'log', '--no-mailmap', '--format=%H%x09%an <%ae>%x09%cn <%ce>', sha, *([f'^{main}'] if main else []), '--')
    return out + [f'the commit {line[:10]} is not by the stand-in author' for line in new.decode('utf-8', 'replace').splitlines()
                  if line.split('\t')[1:] != [who, who]]


def refusals(clone, url, lines):
    """Why this push is refused, one line each; [] when it may go. `lines`: what Git tells a pre-push hook."""
    sent = [line.split() for line in lines if line.strip()]
    sent = [(sha, to) for _, sha, to, _ in sent if sha.strip('0')]
    if not sent:
        return []
    main = public_main(clone, url)
    first = first_commit(clone, main, url)
    out = []
    if first is None:
        if len(sent) > 1 or sent[0][1] != 'refs/heads/main' or git(clone, 'rev-list', '--count', sent[0][0], '--').strip() != b'1':
            return ['to an empty repo goes one clean copy, one commit, to main, and nothing else']
    else:
        out += [f"{to} does not come from the public repo's own first commit, or not only from it: old history never goes there"
                for sha, to in sent if roots(clone, sha) != {first}]
    if out:
        return out  # not searched: an old history is thousands of finds
    for sha, _ in sent:
        out += strangers(clone, sha, main)
    look = [cleansearch.Text("a branch's or tag's name", to) for _, to in sent]
    return out + cleansearch.search(*look, cleansearch.Repo(clone, [*(sha for sha, _ in sent), *([f'^{main}'] if main else [])]))


def main(argv):
    try:
        clone, url = argv
        why = refusals(clone, url, sys.stdin.read().splitlines())
    except Exception as e:  # noqa: BLE001  whatever went wrong, nothing is pushed
        why = [f'The check could not run: {e if isinstance(e, CannotRun) else type(e).__name__}']
    if why:
        print('Nothing was pushed (door 1, tools/brain/apppush.py):', *why[:40], *([f'... and {len(why) - 40} more'] if len(why) > 40 else []),
              sep='\n  ', file=sys.stderr)
    return 1 if why else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
