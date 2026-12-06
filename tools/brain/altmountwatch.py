"""Tells the owner when AltMount has a new version (#640): `.github/workflows/altmount-watch.yml` runs it once a day.

    python3 tools/brain/altmountwatch.py

It holds AltMount's highest published version against the one `docker-compose.yml` pins. A higher one gets one `chore`
issue, which the status board shows under "When you have a minute" and GitHub sends to the owner. A version is told
once, also after its issue is closed. It only tells: the pin moves after a check passes on the new version (ADR 0011).
Of AltMount's release only its number goes in the issue, never its text. Standard library only, as on GitHub's runner.
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
ALTMOUNT = 'kipsilabs/altmount'
VERSION = r'v\d+\.\d+\.\d+'


class Failed(Exception):
    """GitHub or the checkout did not give what is needed: the run fails, so GitHub says so."""


def run(argv):
    return subprocess.run(argv, capture_output=True, text=True)


def gh(command, *args):
    r = command(['gh', *args])
    if r.returncode != 0:
        raise Failed(f"gh {' '.join(args[:2])} failed: {r.stderr.strip()}")
    return r.stdout


def order(version):
    return [int(n) for n in version[1:].split('.')]


def pinned(root):
    """The AltMount version KaijuFlow's compose file pins: `v0.4.0`."""
    with open(os.path.join(root, 'docker-compose.yml')) as f:
        pins = re.findall(rf'^\s+image: ghcr\.io/{ALTMOUNT}:({VERSION})(?:@\S+)?\s*$', f.read(), re.M)
    if len(pins) != 1:
        raise Failed(f'docker-compose.yml names {len(pins)} AltMount versions, not one')
    return pins[0]


def newest(command):
    """AltMount's highest published version. Not GitHub's "latest": an old line's fix can come out last (v0.2.1 did)."""
    pages = json.loads(gh(command, 'api', '--paginate', '--slurp', f'repos/{ALTMOUNT}/releases'))
    versions = [r['tag_name'] for page in pages for r in page
                if not r['draft'] and not r['prerelease'] and re.fullmatch(VERSION, r['tag_name'])]
    if not versions:
        raise Failed(f'{ALTMOUNT} has no published version')
    return max(versions, key=order)


def watch(env, root, command):
    ours, new = pinned(root), newest(command)
    if order(new) <= order(ours):
        return f'Nothing new: KaijuFlow uses AltMount {ours}, and the newest is {new}.'
    mark = f'<!-- altmount-version: {new} -->'
    chores = ('--repo', env['GITHUB_REPOSITORY'], '--label', 'chore')
    told = json.loads(gh(command, 'issue', 'list', *chores, '--state', 'all', '--limit', '1000', '--json', 'body'))
    if any(mark in i['body'] for i in told):
        return f'AltMount {new} was told before.'
    body = (f"@{env['GITHUB_REPOSITORY_OWNER']} AltMount {new} is out. KaijuFlow uses {ours} and stays on it: nothing "
            f'has changed by itself.\n\nWhat is new in it: https://github.com/{ALTMOUNT}/releases/tag/{new}\n\n'
            'Say the words below in any KaijuFlow session when you want it tried. The session first asks your go for '
            'the full check; KaijuFlow moves to the new AltMount only after that check passes (ADR 0011). To skip this '
            f'version, close this issue: it is not told again.\n\nSay: `test KaijuFlow with AltMount {new}`\n\n{mark}\n')
    url = gh(command, 'issue', 'create', *chores, '--title', f'AltMount {new} is out (KaijuFlow uses {ours})', '--body', body)
    return f'AltMount {new} is out: told in {url.strip()}'


def main(env=os.environ, root=ROOT, command=run):
    try:
        print(watch(env, root, command))
    except Failed as e:
        print(f'::error::{e}')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
