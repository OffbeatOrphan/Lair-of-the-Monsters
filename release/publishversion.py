"""The publishing workflow's script (#559, spec #554, ADR 0018): everything `.github/workflows/publish-version.yml` does
but check out, build and push the image. The workflow runs on the owner's Version tag and on a Release being published.

    python3 release/publishversion.py tag       # on a tag, before the build: refuse it, or say what to build
    python3 release/publishversion.py draft     # on a tag, after the push: the draft Release, with the Installer's
                                                    # program, its two lines and the rescue program (DEVELOPING.md)
    python3 release/publishversion.py publish   # on a Release published: the Version's number on the same image

It reads the workflow's own env (GITHUB_REF_NAME, GITHUB_SHA, GITHUB_ACTOR, ...), talks to GitHub through `gh` and to
the registry through `docker buildx imagetools`, and writes step outputs to GITHUB_OUTPUT. Standard library only: it
runs on GitHub's runner as well as on `brain`, where `test_publishversion.py` drives it with a fake GitHub.
Only the owner publishes a Version (tools/brain/docs/rules.md): no agent runs this script or the workflow.
"""
import argparse
import base64
import json
import os
import re
import runpy
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import versionfile  # noqa: E402  (the Version file's format, its one home; brainrun.py's too)

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
IMAGE = versionfile.IMAGE  # where a Version's KaijuFlow image is pushed
COMPOSE_FILE = versionfile.PARTS['compose']  # the Version's compose file, made from the development one (the repo's own)
# The marked place in a Version's draft notes for the Installer's two lines, the install line and the removal line: filled
# by `installer_lines` in the same run, before the draft is made, so no Release ever shows it (spec #565, #571).
INSTALLER_PLACE = "<!-- INSTALLER LINES: the install line and the removal line go here (ADR 0016) -->"
# The Installer's program, also the Kaiju Version Helper (spec #565, ADR 0016), and the rescue program (ADR 0017): shipped on
# each Version's Release from the tagged commit's installer/
PROGRAM_FILE, RESCUE_FILE = versionfile.PARTS['helper'], versionfile.PARTS['rescue']

RESCUE = os.path.join('installer', 'rescue.py')  # the rescue program, with the owner's public keys (spec #574, ADR 0017)
ED25519 = bytes.fromhex('302a300506032b6570032100')  # how a public key of the signature's kind starts; 32 bytes follow


class Refused(Exception):
    """A tag or Release that must not make or publish a Version: the sentence says why and what to do."""


class Failed(Exception):
    """GitHub, the registry or the checkout did not give what a Version needs: nothing more is changed."""


def run(argv):
    return subprocess.run(argv, capture_output=True, text=True)


def package_number(root):
    with open(os.path.join(root, 'package.json')) as f:
        return json.load(f)['version']


def version_of_tag(tag, root):
    """(the Version's number, whether it is a Test Version) of the Version tag `tag`, or Refused."""
    m = versionfile.number_of_tag(tag)
    if not m:
        raise Refused(f'{tag} is not a Version tag: a Version is tagged vX.Y.Z or vX.Y.Z-test.N for a Test Version '
                      '(DEVELOPING.md, "How a Version is made"). Delete the tag and tag the Version again.')
    number, own = m.group(1), package_number(root)
    if number != own:
        raise Refused(f"{tag} names {number}, but KaijuFlow's own number (package.json) is {own}, so the image would say "
                      f"one number and run another. Raise the number in a pull request first, or tag v{own}.")
    return tag[1:], bool(m.group(2))


def github_releases(env, command):
    """Every Release of the repo, drafts too: [{id, tag_name, draft, prerelease, ...}] (GitHub's REST answer)."""
    r = command(['gh', 'api', '--paginate', '--slurp', f"repos/{env['GITHUB_REPOSITORY']}/releases"])
    if r.returncode != 0:
        raise Failed(f'gh could not list the Releases: {r.stderr.strip()}')
    return [rel for page in json.loads(r.stdout) for rel in page]


def refuse_published(number, releases):
    """Refused when Version `number` has a published Release: a number is spent once published (ADR 0018)."""
    if any(r['tag_name'] == 'v' + number and not r['draft'] for r in releases):
        raise Refused(f'Version {number} is already published, and a published number is never built again, so a '
                      'Version always means one image. Raise the number in a pull request and tag the new one.')


def is_public_key(line):
    try:
        key = base64.b64decode(line, validate=True)
    except ValueError:
        return False
    return len(key) == len(ED25519) + 32 and key.startswith(ED25519)


def refuse_without_keys(root):
    """Refused unless the tagged rescue program holds the owner's main and spare key, each one that can be used: without
    them a laptop with this Version would take no later one (#703)."""
    path = os.path.join(root, RESCUE)
    keys = runpy.run_path(path)['KEYS'] if os.path.isfile(path) else ()
    if len(set(keys)) < 2 or not all(map(is_public_key, keys)):
        raise Refused(f"the owner's main and spare key are not both in {RESCUE} (KEYS), so a laptop with this Version could "
                      'never check the next one. The owner makes them with kf-sign (DEVELOPING.md, "The owner\'s '
                      'signature"); put their public lines in with a pull request first.')


def refuse_all_but_the_owner(env):
    """Refused unless the repo's owner pushed the tag or published the Release, and started this run (a re-run too)."""
    owner = env.get('GITHUB_REPOSITORY_OWNER')
    actors = {env.get('GITHUB_ACTOR'), env.get('GITHUB_TRIGGERING_ACTOR') or env.get('GITHUB_ACTOR')}
    if not owner or actors != {owner}:
        raise Refused(f"Only the owner publishes a Version (tools/brain/docs/rules.md; ADR 0018): this run is "
                      f"{' and '.join(sorted(a or 'nobody' for a in actors))}'s, not the repo owner's ({owner}).")


def write_outputs(env, **outputs):
    with open(env['GITHUB_OUTPUT'], 'a') as f:
        for key, value in outputs.items():
            f.write(f'{key}={value}\n')


def candidate(number):
    """The candidate tag the workflow pushes Version `number`'s image under, before its draft is made."""
    return f'{IMAGE}:{number}-candidate'


def version_title(number, test):
    """A Version's name, in its Release's title and at the head of its notes: `KaijuFlow 0.1.0-test.1 (Test Version)`."""
    return f"KaijuFlow {number}{' (Test Version)' if test else ''}"


def step_tag(env, root, command):
    number, _ = version_of_tag(env['GITHUB_REF_NAME'], root)
    refuse_without_keys(root)
    refuse_published(number, github_releases(env, command))
    write_outputs(env, number=number, candidate=candidate(number))
    print(f'Version {number}: build {candidate(number)}')


def candidate_fingerprint(number, command):
    """KaijuFlow's image as the registry gives back its candidate tag: `ghcr.io/reyespascal/kaijuflow@sha256:...`."""
    ref = candidate(number)
    r = command(['docker', 'buildx', 'imagetools', 'inspect', ref, '--format', '{{json .Manifest}}'])
    digest = json.loads(r.stdout).get('digest', '') if r.returncode == 0 and r.stdout.strip() else ''
    if not re.fullmatch(versionfile.DIGEST, digest):
        raise Failed(f'the registry gives no fingerprint for {ref}: {r.stderr.strip() or r.stdout.strip()}')
    return f'{IMAGE}@{digest}'


def _one(pattern, text, what):
    """The one match of `pattern` in the development compose file, or Failed: a changed file is not guessed at."""
    found = list(re.finditer(pattern, text, re.M))
    if len(found) != 1:
        raise Failed(f'the development compose file ({COMPOSE_FILE}) has {len(found)} {what}, not one: teach '
                     'release/publishversion.py its new form')
    return found[0]


def version_compose(dev, number, kaijuflow):
    """(the Version's compose file, AltMount's image by fingerprint), made from the development compose file `dev`:
    project `codename-kaiju` (the everyday Codename Kaiju, ADR 0016), no build line, its own image and AltMount's by
    fingerprint (AltMount's pin copied: the AltMount the test copy runs), its development header and its development-only
    comment lines (`# dev: ...`) left out, and the rest as it is."""
    name = _one(r'^name: codename-kaiju-dev$', dev, 'lines `name: codename-kaiju-dev`')
    header = dev[:name.start()].splitlines(keepends=True)
    cut = next((i for i, line in enumerate(header) if line.startswith('# This is the development copy')), len(header))
    head = (f"# Codename Kaiju {number}'s compose file, made by the publishing workflow from the development one:\n"
            "# Codename Kaiju's and AltMount's images named by fingerprint, exactly the ones this Version's check ran on (ADR 0018).\n")
    body = 'name: codename-kaiju' + re.sub(r'(?m)^[ \t]*# dev:.*\n', '', dev[name.end():])
    build = _one(r'^[ \t]+build:.*\n', body, 'build lines')
    body = body[:build.start()] + body[build.end():]
    image = _one(r'^([ \t]+image: )codename-kaiju:dev$', body, 'lines `image: codename-kaiju:dev`')
    body = body[:image.start()] + image.group(1) + kaijuflow + body[image.end():]
    pin = _one(r'^[ \t]+image: (ghcr\.io/kipsilabs/altmount)(?::[\w.-]+)?@(sha256:[0-9a-f]{64})$', body,
               "AltMount images pinned by fingerprint")  # kept as it is: the pin is already by fingerprint
    return head + ''.join(header[:cut]) + body, f'{pin.group(1)}@{pin.group(2)}'


def last_published_version(number, releases):
    """The highest published Version (not a Test Version) below `number`'s X.Y.Z, or None."""
    def key(n):
        return tuple(int(p) for p in n.split('.'))
    base = key(number.split('-')[0])
    published = [r['tag_name'][1:] for r in releases if not r['draft'] and not r['prerelease']
                 and re.fullmatch(r'v\d+\.\d+\.\d+', r['tag_name']) and key(r['tag_name'][1:]) < base]
    return max(published, key=key, default=None)


def merged_pull_requests(root, since, commit, command):
    """[(number, title)] of the pull requests merged into the tagged line after Version `since` (its tag), oldest first:
    the merge commits GitHub's merge button makes on the first-parent line."""
    span = f'v{since}..{commit}' if since else commit
    r = command(['git', '-C', root, 'log', '--first-parent', '--merges', '--reverse', '--format=%s%x1f%b%x1e', span])
    if r.returncode != 0:
        raise Failed(f'git could not list the merges {span} (is the checkout whole, with its tags?): {r.stderr.strip()}')
    prs = []
    for entry in r.stdout.split('\x1e'):
        subject, _, body = entry.strip().partition('\x1f')
        m = re.match(r'Merge pull request #(\d+) from (\S+)', subject)
        if m:
            prs.append((int(m.group(1)), (body.strip().splitlines() or [m.group(2)])[0]))
    return prs


def draft_notes(number, test, since, prs):
    """The draft's notes: the merged pull requests, marked as a draft for the lead to rewrite, and the Installer's place."""
    lines = ['<!-- DRAFT NOTES, made by the publishing workflow: the lead rewrites them before the owner publishes. -->',
             f'## {version_title(number, test)}', '',
             '> **DRAFT NOTES:** a first list of the work merged, made by the publishing workflow; the lead rewrites them in '
             'plain words, and the owner reads them before publishing.', '',
             '### Install', '', INSTALLER_PLACE, '',
             f"### Pull requests merged since {since or 'the start'}", '']
    lines += [f'- #{n} {title}' for n, title in prs] or ['- (none)']
    return '\n'.join(lines) + '\n'


def installer_lines(repo, tag):
    """The install line and the removal line of Version tag `tag`, for its notes' marked place: each downloads that
    Version's program from its own Release with Python (on every Ubuntu, and all the program needs) and runs it with
    sudo, so a line installs exactly its Version (spec #565, "The two lines"). -I, as in the helper's service: neither
    part imports anything from the terminal's folder, whatever lies there (#706)."""
    url = f'https://github.com/{repo}/releases/download/{tag}/{PROGRAM_FILE}'
    fetch = f'python3 -I -c "import urllib.request; urllib.request.urlretrieve(\'{url}\', \'{PROGRAM_FILE}\')"'
    return '\n'.join([
        "<!-- INSTALLER LINES (spec #565): keep both lines as they are when rewriting the notes. -->",
        'On Linux with Docker already installed, copy this line into a terminal and type your password when asked:', '',
        '```sh', f'{fetch} && sudo python3 -I {PROGRAM_FILE} install {tag}', '```', '',
        'To remove KaijuFlow, copy this line. It keeps `~/kaijuflow` with your settings, so the install line puts '
        'KaijuFlow back as it was:', '',
        '```sh', f'{fetch} && sudo python3 -I {PROGRAM_FILE} remove', '```'])


def step_draft(env, root, command):
    number, test = version_of_tag(env['GITHUB_REF_NAME'], root)
    releases = github_releases(env, command)
    refuse_published(number, releases)
    kaijuflow = candidate_fingerprint(number, command)
    with open(os.path.join(root, COMPOSE_FILE), encoding='utf-8') as f:
        compose, altmount = version_compose(f.read(), number, kaijuflow)
    commit = env['GITHUB_SHA']
    since = last_published_version(number, releases)
    repo, tag = env['GITHUB_REPOSITORY'], 'v' + number
    notes = draft_notes(number, test, since, merged_pull_requests(root, since, commit, command))
    notes = notes.replace(INSTALLER_PLACE, installer_lines(repo, tag))
    files = {COMPOSE_FILE: compose.encode()}  # the Release's files: the bytes fingerprinted are the bytes attached
    for name in (PROGRAM_FILE, RESCUE_FILE):
        try:
            with open(os.path.join(root, 'installer', name), 'rb') as f:
                files[name] = f.read()
        except FileNotFoundError:
            raise Failed(f'the tagged commit has no installer/{name}, a program its Release must carry') from None
    place = f'https://api.github.com/repos/{repo}/releases'
    files[versionfile.FILE] = versionfile.text(number, commit, kaijuflow, altmount, files, place).encode()
    folder = tempfile.mkdtemp(prefix='version-', dir=env.get('RUNNER_TEMP'))
    for name, data in {**files, 'notes.md': notes.encode()}.items():
        with open(os.path.join(folder, name), 'wb') as f:
            f.write(data)
    for old in [r for r in releases if r['tag_name'] == tag and r['draft']]:  # tagging a number again replaces its draft
        r = command(['gh', 'api', '-X', 'DELETE', f"repos/{repo}/releases/{old['id']}"])
        if r.returncode != 0:
            raise Failed(f"gh could not delete the earlier draft of {tag} ({old['id']}): {r.stderr.strip()}")
    r = command(['gh', 'release', 'create', tag, '--repo', repo, '--draft', *(['--prerelease'] if test else []),
                 '--verify-tag', '--title', version_title(number, test), '--notes-file', os.path.join(folder, 'notes.md'),
                 *(os.path.join(folder, name) for name in files)])
    if r.returncode != 0:
        raise Failed(f'gh could not make the draft Release of {tag}: {r.stderr.strip()}')
    print(f'Version {number}: draft Release made ({kaijuflow}); the lead rewrites its notes, the owner publishes it.')


def published_image(number, env, command):
    """KaijuFlow's image named by the published Release's Version file: `ghcr.io/reyespascal/kaijuflow@sha256:...`."""
    tag, name = versionfile.tag(number), versionfile.FILE
    r = command(['gh', 'release', 'download', tag, '--repo', env['GITHUB_REPOSITORY'], '--pattern', name, '--output', '-'])
    if r.returncode != 0:
        raise Failed(f'the Release of {tag} holds no {name} gh can download: {r.stderr.strip()}')
    try:
        v = json.loads(r.stdout)
    except ValueError:
        raise Failed(f'the Release of {tag} holds a {name} that is not JSON') from None
    why = versionfile.fault(v, number)
    if why:
        raise Failed(f'the Release of {tag} holds a {name} that cannot be used: {why}')
    image = v['kaijuflow']
    if versionfile.FINGERPRINT.match(image).group(1) != IMAGE:
        raise Failed(f"the Release of {tag} holds a {name} whose kaijuflow ({image}) is not KaijuFlow's image in {IMAGE}")
    return image


def step_publish(env, root, command):
    number, _ = version_of_tag(env['GITHUB_REF_NAME'], root)
    image = published_image(number, env, command)
    # --prefer-index=false: a carbon copy, so the number tag names the checked fingerprint itself; buildx's default
    # would wrap the single image in a new index with another fingerprint (spec #554: "the same fingerprint")
    r = command(['docker', 'buildx', 'imagetools', 'create', '--prefer-index=false', '--tag', f'{IMAGE}:{number}', image])
    if r.returncode != 0:
        raise Failed(f'the registry could not tag {image} as {IMAGE}:{number}: {r.stderr.strip()}')
    print(f'Version {number} published: {IMAGE}:{number} is {image}, the image its draft named; nothing was built.')


STEPS = {'tag': step_tag, 'draft': step_draft, 'publish': step_publish}


def main(argv=None, env=None, command=run):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('step', choices=sorted(STEPS))
    parser.add_argument('--root', default=ROOT, help='the checkout (default: this repo)')
    args = parser.parse_args(argv)
    env = os.environ if env is None else env
    try:
        refuse_all_but_the_owner(env)
        STEPS[args.step](env, args.root, command)
    except Refused as e:
        print(f'Refused: {e}', file=sys.stderr)
        return 1
    except Failed as e:
        print(f'Failed: {e}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
