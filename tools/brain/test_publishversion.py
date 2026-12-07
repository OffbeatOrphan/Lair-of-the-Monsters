"""Tests for the publishing workflow's script (#559, spec #554, ADR 0018): `publishversion.py tag|draft|publish`.

Driven as the workflow calls it (`main` with the workflow's env), with a fake GitHub standing in for `gh` (Releases)
and `docker buildx imagetools` (the registry), at the commands the script sends; `git` runs for real on a small made-up
repo. Every fingerprint, commit and pull request here is made up. The Release page's two lines (#571, spec #565) are run
as the owner's terminal runs them: the download against the draft's files, then the Installer's program with the
stand-in laptop of `installer/test_install.py`.
    python3 -I -m unittest discover -s tools/brain -p 'test_publishversion.py'
"""
import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import publishversion

REPO = 'ReyesPascal/KaijuFlow'
IMAGE = 'ghcr.io/reyespascal/kaijuflow'
DIGEST = 'sha256:' + 'a' * 64
OTHER_DIGEST = 'sha256:' + 'b' * 64
AM = 'ghcr.io/kipsilabs/altmount@sha256:' + 'e' * 64
HERE = os.path.dirname(os.path.abspath(__file__))
INSTALLER = os.path.normpath(os.path.join(HERE, '..', '..', 'installer'))  # the Installer's program and its tests
sys.path.insert(0, INSTALLER)
import kaijuflow  # noqa: E402  the Installer's program (spec #565), as the Release's lines run it
import test_install  # noqa: E402  its stand-in laptop
import test_signature  # noqa: E402  throwaway keys for the owner's signature (#703)

with open(os.path.join(INSTALLER, 'kaijuflow.py')) as _f:
    PROGRAM = _f.read()  # the repo's own program: the made-up checkout carries it as the tagged commit's
KEYS = [test_signature.ThrowawayKey().public for _ in range(2)]  # in the made-up checkout, as the owner's main and spare
# The Release page's two lines, as the owner copies them: each downloads that Version's program from its own Release
# with Python (already on Ubuntu, and all the program needs), then runs it with sudo, and with -I, so root imports nothing
# from the terminal's folder (#706).
LINE = ('python3 -I -c "import urllib.request; urllib.request.urlretrieve(\'https://github.com/ReyesPascal/KaijuFlow/releases/'
        'download/{tag}/kaijuflow.py\', \'kaijuflow.py\')" && sudo python3 -I kaijuflow.py {command}')

# The development compose file's lines the Version's compose file is made from (a cut-down docker-compose.yml)
DEV_COMPOSE = f"""# KaijuFlow with its built-in AltMount: `docker compose up -d`, then open http://<this machine>:1337.
# Settings live in ./config (KaijuFlow) and ./altmount (AltMount); keep both folders when you upgrade.
# This is the development copy, built from this folder: project kaijuflow-dev, image kaijuflow:dev, so it is never taken for
# the everyday KaijuFlow (project kaijuflow, ADR 0016), whose compose file comes with a Version (#557).
name: kaijuflow-dev

services:
  kaijuflow:
    build: .
    image: kaijuflow:dev
    ports: ["${{KAIJUFLOW_PORT:-1337}}:1337"]
    volumes: ["./config:/app/config"]
    restart: unless-stopped

  # AltMount's official image, pinned by tag and fingerprint
  altmount:
    image: ghcr.io/kipsilabs/altmount:v0.4.0@{AM.split('@')[1]}
    volumes: ["./altmount:/config"]
    restart: unless-stopped
"""


def done(code=0, out='', err=''):
    return subprocess.CompletedProcess([], code, out, err)


class FakeGitHub:
    """GitHub's Releases (through `gh`) and the registry (through `docker buildx imagetools`), as they answer.

    `releases`: dicts {id, tag_name, name, draft, prerelease, body, assets: {name: text}}; `registry`: {image tag: digest}.
    Its `imagetools create` copies the image as it is only with `--prefer-index=false`, as buildx does (v0.39's help: the
    default wraps a single image in a new index, so the new tag would name another fingerprint).
    Every command is kept in `calls`; one it does not know fails the test (a build is one: a publish builds nothing).
    `git` runs for real."""

    def __init__(self, releases=(), registry=None):
        self.releases = [dict(r) for r in releases]
        self.registry = dict(registry or {})
        self.calls = []
        self.next_id = 1000

    def __call__(self, argv):
        argv = list(argv)
        self.calls.append(argv)
        if argv[0] == 'git':
            return subprocess.run(argv, capture_output=True, text=True)
        if argv[:2] == ['gh', 'api']:
            return self.api(argv[2:])
        if argv[:3] == ['gh', 'release', 'create']:
            return self.create(argv[3:])
        if argv[:3] == ['gh', 'release', 'download']:
            return self.download(argv[3:])
        if argv[:4] == ['docker', 'buildx', 'imagetools', 'inspect']:
            return self.inspect(argv[4:])
        if argv[:4] == ['docker', 'buildx', 'imagetools', 'create']:
            return self.retag(argv[4:])
        raise AssertionError(f'a command the fake GitHub does not know: {argv}')

    def api(self, args):
        method = args[args.index('-X') + 1] if '-X' in args else 'GET'
        path = [a for a in args if a.startswith('repos/')][0]
        if method == 'GET' and path == f'repos/{REPO}/releases':
            assert '--paginate' in args and '--slurp' in args, args
            public = [{k: r[k] for k in ('id', 'tag_name', 'name', 'draft', 'prerelease')} for r in self.releases]
            return done(out=json.dumps([public[:2], public[2:]]))  # two pages
        if method == 'DELETE' and path.startswith(f'repos/{REPO}/releases/'):
            rid = int(path.rsplit('/', 1)[1])
            self.releases = [r for r in self.releases if r['id'] != rid]
            return done()
        raise AssertionError(f'a gh api call the fake GitHub does not know: {args}')

    def create(self, args):
        tag, files, i = None, [], 0
        opts = {}
        while i < len(args):
            a = args[i]
            if a in ('--title', '--notes-file', '--target', '-R', '--repo'):
                opts[a] = args[i + 1]
                i += 2
                continue
            if a.startswith('-'):
                opts[a] = True
            elif tag is None:
                tag = a
            else:
                files.append(a)
            i += 1
        assert opts.get('--draft'), f'a Release made not as a draft: {args}'
        assert opts.get('--verify-tag'), f'a Release made without --verify-tag: {args}'
        with open(opts['--notes-file']) as f:
            body = f.read()
        assets = {}
        for path in files:
            with open(path) as f:
                assets[os.path.basename(path)] = f.read()
        self.next_id += 1
        self.releases.append({'id': self.next_id, 'tag_name': tag, 'name': opts.get('--title'), 'draft': True,
                              'prerelease': bool(opts.get('--prerelease')), 'body': body, 'assets': assets})
        return done(out=f'https://github.com/{REPO}/releases/tag/untagged-{self.next_id}\n')

    def download(self, args):
        tag = args[0]
        pattern = args[args.index('--pattern') + 1]
        assert args[args.index('--output') + 1] == '-', args
        found = [r for r in self.releases if r['tag_name'] == tag]
        if not found:
            return done(1, err='release not found\n')
        if pattern not in found[-1]['assets']:
            return done(1, err='no assets match the file pattern\n')
        return done(out=found[-1]['assets'][pattern])

    def inspect(self, args):
        ref = [a for a in args if not a.startswith('-') and not a.startswith('{')][0]
        image, _, tag = ref.rpartition(':')
        assert image == IMAGE, ref
        if tag not in self.registry:
            return done(1, err=f'ERROR: {ref}: not found\n')
        return done(out=json.dumps({'mediaType': 'application/vnd.oci.image.manifest.v1+json',
                                    'digest': self.registry[tag], 'size': 1234}) + '\n')

    def retag(self, args):
        new = args[args.index('--tag') + 1]
        source = [a for a in args if '@sha256:' in a][0]
        image, _, digest = source.partition('@')
        assert image == IMAGE and new.startswith(IMAGE + ':'), args
        assert digest in self.registry.values(), f'no image with {digest} in the registry'
        if '--prefer-index=false' not in args:  # buildx's default: a new image index around it, a new fingerprint
            digest = 'sha256:' + hashlib.sha256(digest.encode()).hexdigest()
        self.registry[new.split(':', 2)[-1]] = digest
        return done()

    def drafts(self, tag):
        return [r for r in self.releases if r['tag_name'] == tag and r['draft']]


def install_lines(notes):
    """The lines in the notes' Install section, as the Release page shows them in their own code boxes."""
    section = re.search(r'(?ms)^### Install\n(.*?)(?=^### |\Z)', notes)
    return re.findall(r'(?m)^```sh\n(.*)\n```$', section.group(1)) if section else []


def release(rid, tag, draft=False, prerelease=False, assets=None):
    return {'id': rid, 'tag_name': tag, 'name': tag, 'draft': draft, 'prerelease': prerelease, 'body': '',
            'assets': assets or {}}


class Repo:
    """A made-up checkout of KaijuFlow: package.json, the development compose file, and a Git history of merged pull
    requests on main (merge commits, as GitHub makes them), with Version tags where `tags` puts them."""

    def __init__(self, number='0.1.0'):
        self.root = tempfile.mkdtemp(prefix='publishversion-')
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.email', 'dev@example.invalid')
        self.git('config', 'user.name', 'Dev')
        self.write('package.json', json.dumps({'name': 'kaijuflow', 'version': number}, indent=2))
        self.write('docker-compose.yml', DEV_COMPOSE)
        os.makedirs(os.path.join(self.root, 'installer'))
        self.write('installer/kaijuflow.py', PROGRAM)
        self.write('installer/rescue.py', test_signature.rescue_program(*KEYS))
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'start')

    def write(self, name, text):
        with open(os.path.join(self.root, name), 'w') as f:
            f.write(text)

    def git(self, *args):
        return subprocess.run(['git', '-C', self.root, *args], check=True, capture_output=True, text=True).stdout.strip()

    def merge_pr(self, number, branch, title):
        """Pull request `number` merged into main by a merge commit, as GitHub's merge button makes it."""
        self.git('switch', '-q', '-c', branch)
        self.write(f'{branch}.txt', title)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', f'work on {title}')
        self.git('switch', '-q', 'main')
        self.git('merge', '-q', '--no-ff', branch, '-m', f'Merge pull request #{number} from ReyesPascal/{branch}\n\n{title}')

    def head(self):
        return self.git('rev-parse', 'HEAD')

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)


class PublishCase(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.close)
        self.out_dir = tempfile.mkdtemp(prefix='publishversion-out-')
        self.addCleanup(shutil.rmtree, self.out_dir, True)

    def run_step(self, step, tag, github, actor='ReyesPascal', event='push'):
        """The script's step as the workflow runs it: (exit code, what it printed, its step outputs)."""
        output = os.path.join(self.out_dir, 'github_output')
        open(output, 'w').close()
        env = {'GITHUB_REPOSITORY': REPO, 'GITHUB_REPOSITORY_OWNER': 'ReyesPascal', 'GITHUB_ACTOR': actor,
               'GITHUB_TRIGGERING_ACTOR': actor, 'GITHUB_EVENT_NAME': event, 'GITHUB_REF_NAME': tag,
               'GITHUB_REF': 'refs/tags/' + tag, 'GITHUB_SHA': self.repo.head(), 'GITHUB_OUTPUT': output,
               'RUNNER_TEMP': self.out_dir}
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
            code = publishversion.main([step, '--root', self.repo.root], env=env, command=github)
        with open(output) as f:
            outputs = dict(line.split('=', 1) for line in f.read().splitlines() if '=' in line)
        return code, printed.getvalue(), outputs


class TagTest(PublishCase):
    """`tag`, the step before the build: it refuses a tag that must not make a Version, else says what to build."""

    def test_a_tag_of_the_wrong_form_is_refused(self):
        for tag in ('v0.1', 'v0.1.0-rc1', '0.1.0', 'vnext', 'v0.1.0-test', 'v0.1.0-test.x', 'v0.1.0-test.1-candidate'):
            code, said, outputs = self.run_step('tag', tag, FakeGitHub())
            self.assertEqual(code, 1, tag)
            self.assertIn(f'{tag} is not a Version tag', said)
            self.assertIn('vX.Y.Z or vX.Y.Z-test.N', said)
            self.assertEqual(outputs, {}, tag)

    def test_a_tag_with_another_number_than_the_package_is_refused(self):
        for tag in ('v0.2.0', 'v0.1.1-test.1', 'v1.0.0'):
            code, said, outputs = self.run_step('tag', tag, FakeGitHub())
            self.assertEqual(code, 1, tag)
            self.assertIn("KaijuFlow's own number (package.json) is 0.1.0", said)
            self.assertEqual(outputs, {}, tag)

    def test_a_number_with_a_published_release_is_refused(self):
        """A number is spent once published: a Release of it, published, refuses the tag (a Test Version's too)."""
        for tag, releases in (('v0.1.0', [release(1, 'v0.1.0')]),
                              ('v0.1.0-test.1', [release(1, 'v0.1.0-test.1', prerelease=True)]),
                              ('v0.1.0', [release(1, 'v0.0.9'), release(2, 'v0.1.0-test.1', prerelease=True),
                                          release(3, 'v0.1.0')])):
            code, said, outputs = self.run_step('tag', tag, FakeGitHub(releases))
            self.assertEqual(code, 1, tag)
            self.assertIn(f'Version {tag[1:]} is already published, and a published number is never built again', said)
            self.assertEqual(outputs, {}, tag)

    def test_a_tag_without_the_owners_two_keys_is_refused(self):
        """A Version whose rescue program lacks them would leave its laptops taking no update ever again (#703)."""
        rsa = test_signature.ThrowawayKey('RSA').public
        for keys in ((), KEYS[:1], (KEYS[0], KEYS[0]), (KEYS[0], ''), (KEYS[0], KEYS[1][:-4]), (KEYS[0], 'é'), (KEYS[0], rsa),
                     (*KEYS, 'x')):
            self.repo.write('installer/rescue.py', test_signature.rescue_program(*keys))
            code, said, outputs = self.run_step('tag', 'v0.1.0', FakeGitHub())
            self.assertEqual(code, 1, keys)
            self.assertIn("the owner's main and spare key are not both in installer/rescue.py", said)
            self.assertEqual(outputs, {}, keys)
        os.remove(os.path.join(self.repo.root, 'installer', 'rescue.py'))
        code, said, outputs = self.run_step('tag', 'v0.1.0', FakeGitHub())
        self.assertEqual((code, outputs), (1, {}), said)
        self.assertIn('installer/rescue.py', said)

    def test_drafts_and_other_numbers_do_not_refuse_a_tag(self):
        releases = [release(1, 'v0.1.0', draft=True), release(2, 'v0.1.0-test.1', prerelease=True),
                    release(3, 'v0.0.9')]
        code, said, _ = self.run_step('tag', 'v0.1.0', FakeGitHub(releases))
        self.assertEqual(code, 0, said)

    def test_anyone_but_the_owner_is_refused(self):
        """A second line behind GitHub's tag rule: the workflow runs only for the repo's owner, a re-run's too."""
        for actor, triggering in (('someone-else', 'someone-else'), ('ReyesPascal', 'someone-else')):
            github = FakeGitHub()
            output = os.path.join(self.out_dir, 'github_output')
            open(output, 'w').close()
            env = {'GITHUB_REPOSITORY': REPO, 'GITHUB_REPOSITORY_OWNER': 'ReyesPascal', 'GITHUB_ACTOR': actor,
                   'GITHUB_TRIGGERING_ACTOR': triggering, 'GITHUB_REF_NAME': 'v0.1.0', 'GITHUB_SHA': self.repo.head(),
                   'GITHUB_OUTPUT': output}
            for step in ('tag', 'draft', 'publish'):
                printed = io.StringIO()
                with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
                    code = publishversion.main([step, '--root', self.repo.root], env=env, command=github)
                self.assertEqual(code, 1, (actor, triggering, step))
                self.assertIn('Only the owner publishes a Version', printed.getvalue())
            self.assertEqual(github.calls, [])
            with open(output) as f:
                self.assertEqual(f.read(), '')

    def test_a_version_tag_says_what_to_build(self):
        code, said, outputs = self.run_step('tag', 'v0.1.0', FakeGitHub())
        self.assertEqual(code, 0, said)
        self.assertEqual(outputs, {'number': '0.1.0', 'candidate': IMAGE + ':0.1.0-candidate'})

    def test_a_test_tag_builds_its_own_number(self):
        code, said, outputs = self.run_step('tag', 'v0.1.0-test.2', FakeGitHub())
        self.assertEqual(code, 0, said)
        self.assertEqual(outputs, {'number': '0.1.0-test.2', 'candidate': IMAGE + ':0.1.0-test.2-candidate'})


class DraftTest(PublishCase):
    """`draft`, after the image is pushed under its candidate tag: a hidden draft Release of the Version."""

    def draft(self, tag='v0.1.0', releases=(), registry=None):
        number = tag[1:]
        github = FakeGitHub(releases, registry if registry is not None else {number + '-candidate': DIGEST})
        code, said, _ = self.run_step('draft', tag, github)
        self.assertEqual(code, 0, said)
        drafts = github.drafts(tag)
        self.assertEqual(len(drafts), 1, github.releases)
        return drafts[0], github

    def test_a_version_tag_makes_a_draft(self):
        made, _ = self.draft('v0.1.0')
        self.assertEqual(made['name'], 'KaijuFlow 0.1.0')
        self.assertFalse(made['prerelease'])
        self.assertEqual(sorted(made['assets']), ['docker-compose.yml', 'kaijuflow-version.json', 'kaijuflow.py',
                                                  'rescue.py'])

    def test_a_test_tag_makes_a_pre_release_draft(self):
        made, _ = self.draft('v0.1.0-test.1')
        self.assertTrue(made['prerelease'])
        self.assertEqual(made['name'], 'KaijuFlow 0.1.0-test.1 (Test Version)')

    def test_the_version_file_holds_number_commit_and_both_images_fingerprints(self):
        """The candidate's fingerprint as the registry gives it back, AltMount's from the development compose file's pin."""
        made, _ = self.draft('v0.1.0-test.1', registry={'0.1.0-test.1-candidate': DIGEST, '0.1.0-candidate': OTHER_DIGEST})
        v = json.loads(made['assets']['kaijuflow-version.json'])
        self.assertEqual({k: v[k] for k in ('version', 'commit', 'kaijuflow', 'altmount')},
                         {'version': '0.1.0-test.1', 'commit': self.repo.head(), 'kaijuflow': f'{IMAGE}@{DIGEST}',
                          'altmount': AM})

    def test_the_version_file_names_every_file_of_the_release_by_fingerprint_and_where_to_look_for_versions(self):
        """#575: the fingerprints are of the files as they are on the draft, byte for byte."""
        made, _ = self.draft('v0.1.0')
        v = json.loads(made['assets']['kaijuflow-version.json'])
        for part, name in (('compose', 'docker-compose.yml'), ('helper', 'kaijuflow.py'), ('rescue', 'rescue.py')):
            self.assertEqual(v[part], 'sha256:' + hashlib.sha256(made['assets'][name].encode()).hexdigest(), part)
        self.assertEqual(made['assets']['rescue.py'], test_signature.rescue_program(*KEYS))  # the tagged commit's
        self.assertEqual(v['place'], 'https://api.github.com/repos/ReyesPascal/KaijuFlow/releases')

    def test_a_commit_without_one_of_the_two_programs_makes_no_draft(self):
        for name in ('kaijuflow.py', 'rescue.py'):
            with self.subTest(name=name):
                os.rename(os.path.join(self.repo.root, 'installer', name), os.path.join(self.repo.root, name))
                github = FakeGitHub([release(7, 'v0.1.0', draft=True)], {'0.1.0-candidate': DIGEST})
                code, said, _ = self.run_step('draft', 'v0.1.0', github)
                os.rename(os.path.join(self.repo.root, name), os.path.join(self.repo.root, 'installer', name))
                self.assertEqual(code, 1)
                self.assertIn(f'the tagged commit has no installer/{name}', said)
                self.assertEqual([r['id'] for r in github.releases], [7])

    def test_the_compose_file_is_project_kaijuflow_with_both_images_by_fingerprint(self):
        made, _ = self.draft('v0.1.0')
        compose = made['assets']['docker-compose.yml']
        lines = compose.splitlines()
        self.assertIn('name: kaijuflow', lines)
        self.assertNotIn('kaijuflow-dev', compose)
        self.assertNotIn('build:', compose)
        self.assertNotIn('kaijuflow:dev', compose)
        self.assertNotIn('development copy', compose)
        images = [line.strip() for line in lines if line.strip().startswith('image:')]
        self.assertEqual(images, [f'image: {IMAGE}@{DIGEST}', f"image: ghcr.io/kipsilabs/altmount:v0.4.0@{AM.split('@')[1]}"])
        self.assertIn('    volumes: ["./config:/app/config"]', lines)  # the rest kept as it is
        self.assertIn('KaijuFlow 0.1.0', lines[0])

    def test_the_repos_own_compose_file_makes_one_with_the_test_copys_altmount(self):
        """The real docker-compose.yml: a change the script cannot follow fails here, not in the owner's run; its AltMount
        is the one the test copy runs (tools/brain/compose.test.yaml), so a check on the Version passes AltMount's step."""
        with open(os.path.join(HERE, '..', '..', 'docker-compose.yml')) as f:
            self.repo.write('docker-compose.yml', f.read())
        with open(os.path.join(HERE, 'compose.test.yaml')) as f:
            pin = re.search(r'image: (ghcr\.io/kipsilabs/altmount):[\w.-]+@(sha256:[0-9a-f]{64})', f.read())
        made, _ = self.draft('v0.1.0')
        compose = made['assets']['docker-compose.yml']
        self.assertIn('\nname: kaijuflow\n', compose)
        self.assertNotRegex(compose, r'(?m)^\s+build:')
        self.assertEqual(re.findall(r'(?m)^\s+image: (\S+)$', compose), [f'{IMAGE}@{DIGEST}', pin[0][len('image: '):]])
        self.assertEqual(json.loads(made['assets']['kaijuflow-version.json'])['altmount'], f'{pin[1]}@{pin[2]}')
        # no development comment reaches a user (#554 second review, r2max 17): the dev line's marker, test files, tickets
        self.assertNotRegex(compose, r'# dev:|tools/brain|compose\.test\.yaml|#\d{3}')
        self.assertIn("# AltMount's official image", compose)  # the user's comments stay

    def test_the_notes_list_the_pull_requests_merged_since_the_last_published_version(self):
        self.repo.merge_pr(10, 'fix-10', 'The play starts sooner')
        self.repo.git('tag', 'v0.0.9')
        self.repo.merge_pr(11, 'fix-11', 'Search memory keeps a week')
        self.repo.git('tag', 'v0.1.0-test.1')  # a Test Version is not the last published Version
        self.repo.merge_pr(12, 'fix-12', 'The settings app says the number')
        self.repo.git('tag', 'v0.1.0')
        releases = [release(1, 'v0.0.9'), release(2, 'v0.1.0-test.1', prerelease=True)]
        made, _ = self.draft('v0.1.0', releases)
        notes = made['body']
        self.assertIn('- #11 Search memory keeps a week', notes)
        self.assertIn('- #12 The settings app says the number', notes)
        self.assertNotIn('#10', notes)
        self.assertIn('since 0.0.9', notes)
        self.assertIn('DRAFT NOTES', notes)
        self.assertIn('the lead rewrites them in plain words', notes)
        self.assertNotIn(publishversion.INSTALLER_PLACE, notes)  # filled: the Install section holds the two lines
        self.assertEqual(install_lines(notes), [LINE.format(tag='v0.1.0', command='install v0.1.0'),
                                                LINE.format(tag='v0.1.0', command='remove')])

    def test_a_version_tag_carries_the_tagged_commits_program_and_both_lines(self):
        made, _ = self.draft('v0.1.0')
        self.assertEqual(made['assets']['kaijuflow.py'], PROGRAM)
        self.assertEqual(install_lines(made['body']), [
            'python3 -I -c "import urllib.request; urllib.request.urlretrieve(\'https://github.com/ReyesPascal/KaijuFlow/'
            'releases/download/v0.1.0/kaijuflow.py\', \'kaijuflow.py\')" && sudo python3 -I kaijuflow.py install v0.1.0',
            'python3 -I -c "import urllib.request; urllib.request.urlretrieve(\'https://github.com/ReyesPascal/KaijuFlow/'
            'releases/download/v0.1.0/kaijuflow.py\', \'kaijuflow.py\')" && sudo python3 -I kaijuflow.py remove'])
        self.assertNotIn(publishversion.INSTALLER_PLACE, made['body'])

    def test_a_test_versions_lines_carry_its_test_tag(self):
        made, _ = self.draft('v0.1.0-test.2')
        self.assertEqual(install_lines(made['body']), [LINE.format(tag='v0.1.0-test.2', command='install v0.1.0-test.2'),
                                                       LINE.format(tag='v0.1.0-test.2', command='remove')])
        self.assertEqual(made['assets']['kaijuflow.py'], PROGRAM)

    def test_tagging_the_same_number_again_replaces_the_lines_and_the_program_with_the_new_commits(self):
        made, _ = self.draft('v0.1.0-test.1')
        newer = PROGRAM + '\n# a fix of the Installer, merged after the first tag\n'
        self.repo.write('installer/kaijuflow.py', newer)
        self.repo.git('commit', '-q', '-am', 'fix the Installer')
        again, github = self.draft('v0.1.0-test.1', [dict(made, id=7)])  # the first tag's draft, still on GitHub
        self.assertNotEqual(again['id'], 7)
        self.assertEqual([r['id'] for r in github.releases], [again['id']])
        self.assertEqual(again['assets']['kaijuflow.py'], newer)
        self.assertEqual(install_lines(again['body']), [LINE.format(tag='v0.1.0-test.1', command='install v0.1.0-test.1'),
                                                        LINE.format(tag='v0.1.0-test.1', command='remove')])
        self.assertEqual(again['body'].count('sudo python3 -I kaijuflow.py'), 2)

    def test_the_lines_install_and_remove_this_version_from_its_own_release(self):
        """The owner's terminal: the line's download, run against the draft's files, then the program it fetched, run on
        the stand-in laptop, finds everything it downloads on the same Release and installs; the second line removes."""
        with open(os.path.join(HERE, '..', '..', 'docker-compose.yml')) as f:
            self.repo.write('docker-compose.yml', f.read())
        self.repo.git('commit', '-q', '-am', 'the real compose file')
        tag = 'v0.1.0-test.1'
        made, _ = self.draft(tag)
        release_files = {f'https://github.com/{REPO}/releases/download/{tag}/{name}': text.encode()
                         for name, text in made['assets'].items()}
        install, remove = install_lines(made['body'])
        home = tempfile.mkdtemp(prefix='publishversion-home-')
        self.addCleanup(shutil.rmtree, home, True)
        laptop = test_install.FakeLaptop(home)
        self.addCleanup(shutil.rmtree, laptop.root, True)
        laptop.downloads = dict(release_files)
        for line, command in ((install, ['install', tag]), (remove, ['remove'])):
            words = shlex.split(line)
            self.assertEqual(words[:3] + words[4:], ['python3', '-I', '-c', '&&', 'sudo', 'python3', '-I', 'kaijuflow.py', *command])
            terminal = tempfile.mkdtemp(prefix='publishversion-terminal-')
            self.addCleanup(shutil.rmtree, terminal, True)

            def fetch(url, name):
                with open(os.path.join(terminal, name), 'wb') as f:
                    f.write(release_files[url])
            with mock.patch('urllib.request.urlretrieve', fetch):
                exec(words[3], {})
            with open(os.path.join(terminal, 'kaijuflow.py')) as f:
                self.assertEqual(f.read(), PROGRAM)  # the Installer's program is this one: `kaijuflow` below
            said = io.StringIO()
            with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
                code = kaijuflow.main(words[9:], laptop)
            self.assertEqual(code, 0, said.getvalue())
            if command[0] == 'install':
                with open(os.path.join(home, 'kaijuflow', 'docker-compose.yml')) as f:
                    self.assertEqual(f.read(), made['assets']['docker-compose.yml'])
        self.assertEqual(sorted(os.listdir(os.path.join(home, 'kaijuflow'))),
                         ['.env', 'altmount', 'config', 'docker-compose.yml', 'kaijuflow-version.json'])

    def test_the_first_version_lists_every_merged_pull_request(self):
        self.repo.merge_pr(1, 'first', 'The first change')
        self.repo.merge_pr(2, 'second', 'The second change')
        made, _ = self.draft('v0.1.0', [release(1, 'v0.1.0-test.1', prerelease=True)])
        self.assertIn('- #1 The first change', made['body'])
        self.assertIn('- #2 The second change', made['body'])
        self.assertIn('since the start', made['body'])

    def test_tagging_the_same_number_again_replaces_the_draft(self):
        old = release(7, 'v0.1.0', draft=True, assets={'kaijuflow-version.json': '{"version": "0.1.0"}'})
        twin = release(8, 'v0.1.0', draft=True)
        kept = [release(1, 'v0.0.9'), release(2, 'v0.1.0-test.1', draft=True, prerelease=True)]
        self.repo.git('tag', 'v0.0.9')
        made, github = self.draft('v0.1.0', [old, twin] + kept)
        self.assertNotIn(made['id'], (7, 8))
        self.assertEqual(sorted(r['id'] for r in github.releases), [1, 2, made['id']])
        deletes = [c for c in github.calls if '-X' in c]
        self.assertEqual(sorted(c[-1] for c in deletes), [f'repos/{REPO}/releases/7', f'repos/{REPO}/releases/8'])

    def test_a_published_number_is_refused_and_nothing_is_made(self):
        github = FakeGitHub([release(1, 'v0.1.0')], {'0.1.0-candidate': DIGEST})
        code, said, _ = self.run_step('draft', 'v0.1.0', github)
        self.assertEqual(code, 1)
        self.assertIn('already published', said)
        self.assertEqual([r['id'] for r in github.releases], [1])

    def test_a_candidate_missing_from_the_registry_makes_no_draft(self):
        github = FakeGitHub([release(7, 'v0.1.0', draft=True)], {})
        code, said, _ = self.run_step('draft', 'v0.1.0', github)
        self.assertEqual(code, 1)
        self.assertIn(f'{IMAGE}:0.1.0-candidate', said)
        self.assertEqual([r['id'] for r in github.releases], [7])  # the old draft stays


class PublishTest(PublishCase):
    """`publish`, on the owner's publish of a draft: the Version's own number as a tag on the same image, nothing built."""

    def published(self, tag, version_file, registry):
        assets = {'kaijuflow-version.json': json.dumps(version_file), 'docker-compose.yml': 'name: kaijuflow\n'}
        return FakeGitHub([release(5, tag, prerelease='-test.' in tag, assets=assets)], registry)

    def version_file(self, number, digest=DIGEST):
        return {'version': number, 'commit': self.repo.head(), 'kaijuflow': f'{IMAGE}@{digest}', 'altmount': AM}

    def test_a_publish_tags_the_same_fingerprint_with_the_number_and_builds_nothing(self):
        github = self.published('v0.1.0', self.version_file('0.1.0'),
                                {'0.1.0-candidate': DIGEST, '0.1.0-test.1-candidate': OTHER_DIGEST})
        code, said, _ = self.run_step('publish', 'v0.1.0', github, event='release')
        self.assertEqual(code, 0, said)
        self.assertEqual(github.registry, {'0.1.0-candidate': DIGEST, '0.1.0-test.1-candidate': OTHER_DIGEST,
                                           '0.1.0': DIGEST})
        self.assertEqual([c[:4] for c in github.calls], [['gh', 'release', 'download', 'v0.1.0'],
                                                         ['docker', 'buildx', 'imagetools', 'create']])
        self.assertNotIn('latest', json.dumps(github.calls))

    def test_a_test_version_is_tagged_with_its_own_number(self):
        github = self.published('v0.1.0-test.1', self.version_file('0.1.0-test.1', OTHER_DIGEST),
                                {'0.1.0-test.1-candidate': OTHER_DIGEST})
        code, said, _ = self.run_step('publish', 'v0.1.0-test.1', github, event='release')
        self.assertEqual(code, 0, said)
        self.assertEqual(github.registry['0.1.0-test.1'], OTHER_DIGEST)

    def test_the_fingerprint_is_the_version_files_not_the_candidate_tags(self):
        """The candidate tag may have moved since (a later tag of the number): the published Release names the image."""
        github = self.published('v0.1.0', self.version_file('0.1.0', DIGEST),
                                {'0.1.0-candidate': OTHER_DIGEST, 'older': DIGEST})
        code, said, _ = self.run_step('publish', 'v0.1.0', github, event='release')
        self.assertEqual(code, 0, said)
        self.assertEqual(github.registry['0.1.0'], DIGEST)

    def test_0_1_0s_version_file_and_one_naming_every_part_are_both_accepted(self):
        part = 'sha256:' + 'c' * 64
        for more in ({}, {'compose': part, 'helper': part, 'rescue': part, 'place': 'https://example.invalid/releases'}):
            github = self.published('v0.1.0', {**self.version_file('0.1.0'), **more}, {'0.1.0-candidate': DIGEST})
            code, said, _ = self.run_step('publish', 'v0.1.0', github, event='release')
            self.assertEqual(code, 0, said)
            self.assertEqual(github.registry['0.1.0'], DIGEST)

    def test_a_release_without_a_usable_version_file_tags_nothing(self):
        for assets, words in (({}, 'holds no kaijuflow-version.json'),
                              ({'kaijuflow-version.json': json.dumps(self.version_file('0.1.0-test.1'))},
                               'names Version 0.1.0-test.1'),
                              ({'kaijuflow-version.json': 'not json'}, 'is not JSON'),
                              ({'kaijuflow-version.json': json.dumps({**self.version_file('0.1.0'), 'kaijuflow': 'x:1'})},
                               'its kaijuflow does not name an image by its fingerprint'),
                              ({'kaijuflow-version.json': json.dumps({**self.version_file('0.1.0'), 'commit': 'main'})},
                               'its commit is not a commit id'),
                              ({'kaijuflow-version.json': json.dumps({**self.version_file('0.1.0'), 'rescue': 'x'})},
                               'its rescue is not a fingerprint'),
                              ({'kaijuflow-version.json': json.dumps({**self.version_file('0.1.0'),
                                                                      'kaijuflow': 'ghcr.io/someone/kaijuflow@' + DIGEST})},
                               "is not KaijuFlow's image in " + IMAGE)):
            github = FakeGitHub([release(5, 'v0.1.0', assets=assets)], {'0.1.0-candidate': DIGEST})
            code, said, _ = self.run_step('publish', 'v0.1.0', github, event='release')
            self.assertEqual(code, 1, assets)
            self.assertIn(words, said)
            self.assertEqual(github.registry, {'0.1.0-candidate': DIGEST})

    def test_a_release_of_no_version_tag_tags_nothing(self):
        github = FakeGitHub([release(5, 'notes-2026', assets={})], {})
        code, said, _ = self.run_step('publish', 'notes-2026', github, event='release')
        self.assertEqual(code, 1)
        self.assertIn('notes-2026 is not a Version tag', said)
        self.assertEqual(github.calls, [])


class OwnersTagLineTest(unittest.TestCase):
    """DEVELOPING.md's line the owner pastes to tag a Version (#554 second review, r2max 10): run in bash with stand-ins
    for `git` and `gh`, it tags and pushes only when GitHub has no Release of the number or only a draft, so it never
    moves a published Version's tag."""

    def setUp(self):
        with open(os.path.join(HERE, '..', '..', 'DEVELOPING.md')) as f:
            text = f.read()
        block = re.search(r'\*\*The owner tags it\.\*\*.*?```sh\n(.*?)\n\s*```', text, re.S)
        self.assertIsNotNone(block)
        self.line = block.group(1).strip()
        self.assertEqual(len(self.line.splitlines()), 1, 'one line the owner can paste')
        self.bin = tempfile.mkdtemp(prefix='tagline-')
        self.addCleanup(shutil.rmtree, self.bin, True)
        self.log = os.path.join(self.bin, 'calls')
        for name in ('git', 'gh'):
            with open(os.path.join(self.bin, name), 'w') as f:
                f.write(f'#!/bin/sh\necho "{name} $*" >> "{self.log}"\n'
                        + ('[ -n "$GH_ERR" ] && { echo "$GH_ERR" >&2; exit 1; }\n[ -n "$GH_OUT" ] && echo "$GH_OUT"\n'
                           if name == 'gh' else '') + 'exit 0\n')
            os.chmod(os.path.join(self.bin, name), 0o755)

    def run_line(self, out='', err=''):
        env = {'PATH': f"{self.bin}:{os.environ['PATH']}", 'GH_OUT': out, 'GH_ERR': err}
        r = subprocess.run(['bash', '-c', self.line], capture_output=True, text=True, env=env)
        with open(self.log) as f:
            return [c for c in f.read().splitlines() if c.startswith('git ') and c != 'git fetch origin'], r.stdout + r.stderr

    def test_no_release_or_a_draft_is_tagged_and_pushed(self):
        for out, err in (('true', ''), ('', 'release not found')):
            open(self.log, 'w').close()
            calls, said = self.run_line(out, err)
            self.assertEqual(calls, ['git tag -f v0.1.0 origin/main', 'git push -f origin refs/tags/v0.1.0'], (out, err, said))

    def test_a_published_number_or_an_unknown_answer_tags_nothing(self):
        for out, err in (('false', ''), ('', 'HTTP 401: Bad credentials'), ('', 'error connecting to api.github.com')):
            open(self.log, 'w').close()
            calls, said = self.run_line(out, err)
            self.assertEqual(calls, [], (out, err))
            self.assertIn('Not tagged', said)


class WorkflowFileTest(unittest.TestCase):
    """`.github/workflows/publish-version.yml`: run only by a Version tag or a Release published, only checkout, build,
    push and this script, and only the permissions it needs (read as text: the brain tools use no YAML library)."""

    def setUp(self):
        with open(os.path.join(HERE, '..', '..', '.github', 'workflows', 'publish-version.yml')) as f:
            self.text = f.read()

    def block(self, key):
        """The lines of the top-level block `key:` (its indented lines, comments dropped)."""
        m = re.search(rf'(?m)^{key}:\n((?:[ \t]+.*\n|\n)*)', self.text)
        self.assertIsNotNone(m, key)
        return [re.sub(r'\s+#.*', '', line).rstrip() for line in m.group(1).splitlines() if line.strip()]

    def test_it_runs_on_a_version_tag_and_a_release_published_only(self):
        on = self.block('on')
        self.assertEqual([on[0], on[2:]], ['  push:', ['  release:', '    types: [published]']])
        self.assertIn('\nname: Publish a Version\n', self.text)

    def test_its_tag_filter_takes_the_two_version_tag_forms_only(self):
        """GitHub's filter patterns (`[0-9]` a character of the range, `+` one or more of what is before it, `*` any run
        but `/`, `?` one or none; the rest literal), read as GitHub reads them (#554 second review, r2max 12)."""
        line = self.block('on')[1]
        self.assertTrue(line.startswith('    tags: ['), line)
        patterns = [p.strip().strip("'\"") for p in line.split('[', 1)[1].rsplit(']', 1)[0].split(',')]

        def regex(pattern):
            out, i = '', 0
            while i < len(pattern):
                c = pattern[i]
                if c == '[':
                    j = pattern.index(']', i)
                    out, i = out + pattern[i:j + 1], j + 1
                    continue
                out += {'*': '[^/]*', '+': '+', '?': '?'}.get(c, re.escape(c))
                i += 1
            return re.compile(out + r'\Z')
        runs = lambda tag: any(regex(p).match(tag) for p in patterns)  # noqa: E731
        for tag in ('v0.1.0', 'v10.20.30', 'v0.1.0-test.1', 'v0.1.0-test.12'):
            self.assertTrue(runs(tag), tag)
        for tag in ('v0.1', 'vnext', 'v0.1.0-rc1', 'v0.1.0-test', 'v0.1.0-test.x', 'v0.1.0-candidate', 'v0.1.0-test.1-x',
                    'voice-test-next', 'v1.2.3.4', '0.1.0'):
            self.assertFalse(runs(tag), tag)

    def test_its_permissions_are_contents_and_packages_write_only(self):
        self.assertEqual(self.block('permissions'), ['  contents: write', '  packages: write'])
        self.assertEqual(self.text.count('permissions:'), 1)

    def test_it_holds_only_checkout_build_push_and_the_script(self):
        uses = re.findall(r'(?m)^\s+(?:- )?uses: (\S+)', self.text)
        self.assertEqual(sorted({u.split('@')[0] for u in uses}),
                         ['actions/checkout', 'docker/build-push-action', 'docker/login-action', 'docker/setup-buildx-action'])
        runs = re.findall(r'(?m)^\s+(?:- )?run: ?(.*)', self.text)
        self.assertEqual(runs, ['python3 tools/brain/publishversion.py tag', 'python3 tools/brain/publishversion.py draft',
                                'python3 tools/brain/publishversion.py publish'])

    def test_it_builds_once_for_amd64_with_the_tags_number_and_pushes_the_candidate(self):
        self.assertEqual(self.text.count('docker/build-push-action'), 1)
        for line in ('platforms: linux/amd64', 'build-args: VERSION=${{ steps.version.outputs.number }}',
                     'tags: ${{ steps.version.outputs.candidate }}', 'org.opencontainers.image.revision=${{ github.sha }}',
                     'org.opencontainers.image.version=${{ steps.version.outputs.number }}', 'push: true'):
            self.assertIn(line, self.text)
        self.assertNotIn(':latest', self.text)  # no latest tag: installs name fingerprints


if __name__ == '__main__':
    unittest.main()
