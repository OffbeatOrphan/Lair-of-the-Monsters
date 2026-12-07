"""Tells the owner when AltMount has a new version (#640): `.github/workflows/altmount-watch.yml` runs it once a day.

    python3 tools/brain/altmountwatch.py

It holds AltMount's published versions against the one KaijuFlow uses, as the test copy's
compose file (`compose.test.yaml`) pins it: test_image.py holds that to the app's `docker-compose.yml`, and it is here on
GitHub's runner when the app has a repo of its own (#718). Each higher one gets one `chore`
issue, which the status board shows under "When you have a minute" and GitHub sends to the owner. A version is told
once, also after its issue is closed or has another label: the issues the workflow's account made carry its mark. It only tells: the pin moves after a check passes on the new version (ADR 0011).
Of AltMount's release only its number goes in the issue, never its text. Standard library only, as on GitHub's runner.
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
ALTMOUNT = 'kipsilabs/altmount'
VERSION = r'v?[0-9]+(?:\.[0-9]+)+'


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
    return [int(n) for n in version.lstrip('v').split('.')]


def pinned(root):
    """The AltMount version the test copy's compose file pins: `v0.4.0`."""
    with open(os.path.join(root, 'compose.test.yaml')) as f:
        pins = re.findall(rf'^\s+image: ghcr\.io/{ALTMOUNT}:({VERSION})(?:@\S+)?\s*$', f.read(), re.M)
    if len(pins) != 1:
        raise Failed(f'compose.test.yaml names {len(pins)} AltMount versions, not one')
    return pins[0]


def pages(command, path):
    return [row for page in json.loads(gh(command, 'api', '--paginate', '--slurp', path)) for row in page]


def published(command):
    """AltMount's published versions, lowest first. All of them: an old line's fix can come out last (v0.2.1 did)."""
    versions = [r['tag_name'] for r in pages(command, f'repos/{ALTMOUNT}/releases?per_page=100')
                if not r['draft'] and not r['prerelease'] and re.fullmatch(VERSION, r['tag_name'])]
    if not versions:
        raise Failed(f'{ALTMOUNT} has no published version')
    return sorted(versions, key=order)


def mark(version):
    return f'<!-- altmount-version: {version} -->'


def tell(env, command, new, ours):
    body = (f"@{env['GITHUB_REPOSITORY_OWNER']} AltMount {new} is out. KaijuFlow uses {ours} and stays on it: nothing "
            f'has changed by itself.\n\nWhat is new in it: https://github.com/{ALTMOUNT}/releases/tag/{new}\n\n'
            'Say the words below in any KaijuFlow session when you want it tried. The session first asks your go for '
            'the full check; KaijuFlow moves to the new AltMount only after that check passes (ADR 0011). To skip this '
            f'version, close this issue: it is not told again.\n\nSay: `test KaijuFlow with AltMount {new}`\n\n{mark(new)}\n')
    url = gh(command, 'issue', 'create', '--repo', env['GITHUB_REPOSITORY'], '--label', 'chore',
             '--title', f'AltMount {new} is out (KaijuFlow uses {ours})', '--body', body)
    print(f'AltMount {new} is out: told in {url.strip()}')


def watch(env, root, command):
    ours, versions = pinned(root), published(command)
    print(f'KaijuFlow uses AltMount {ours}; the newest is {versions[-1]}.')
    # Not `gh issue list --label`: it asks GitHub's search, which can miss an issue made just now
    told = [i['body'] or '' for i in
            pages(command, f"repos/{env['GITHUB_REPOSITORY']}/issues?state=all&per_page=100&creator=github-actions%5Bbot%5D")]
    for new in versions:
        if order(new) > order(ours) and not any(mark(new) in body for body in told):
            tell(env, command, new, ours)


def main(env=os.environ, root=ROOT, command=run):
    try:
        watch(env, root, command)
    except Failed as e:
        print(f'::error::{e}')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
