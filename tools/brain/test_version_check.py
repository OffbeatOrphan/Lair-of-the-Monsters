"""Tests for a check on a Version's image (#558, spec #554, ADR 0018): `brainrun.py --version <number>`.

Through brainrun's preflight and check commands, with stand-ins for GitHub (`gh release view|download`) and Docker
(`docker pull|tag|image inspect|inspect`), at the commands RealIO sends: the Version file is read from the number's
Release, KaijuFlow's image is downloaded by its fingerprint and made the test image, and, for a Version up to 0.8.0, which
names an AltMount, AltMount's test copy is judged by its fingerprint. The sample fingerprints are made up.
    python3 -I -m unittest discover -s tools/brain -p 'test_version_check.py'
"""
import contextlib
import io
import json
import os
import re
import subprocess
import unittest
from unittest import mock

import brainrun
from test_preflight import PLENTY, FakeWorld, make_cfg, rewrite, run_command
from test_quickcheck import CheckWorld, check_cfg, read, run_check
from test_settings import HOST_IP, SECRET, make_copies, put_altmount_users, tempdir

NUMBER = '0.1.0-test.1'
TAG = 'v' + NUMBER
KF = 'ghcr.io/offbeatorphan/codename-kaiju@sha256:' + '1' * 64
OTHER_KF = 'ghcr.io/offbeatorphan/codename-kaiju@sha256:' + '3' * 64
AM = 'ghcr.io/kipsilabs/altmount@sha256:' + '2' * 64
OTHER_AM = 'ghcr.io/kipsilabs/altmount@sha256:' + '4' * 64
VERSION_COMMIT = 'c' * 40


def version_file(**kw):
    """The Version file's JSON as 0.1.0's is (#558 and #559): number, commit and both images' fingerprints."""
    return json.dumps({'version': NUMBER, 'commit': VERSION_COMMIT, 'codename_kaiju': KF, 'altmount': AM, **kw})


def done(code=0, out='', err=''):
    return subprocess.CompletedProcess([], code, out, err)


class FakeGitHub:
    """`gh release view <tag> --json ...` and `gh release download <tag> --pattern <name> --output -`, as gh answers them.

    `releases`: {tag: {'draft': bool, 'assets': {name: text}}}. A tag with no Release answers as gh does: "release not
    found", exit 1 (gh finds a draft by its tag too)."""

    def __init__(self, releases):
        self.releases = releases

    def __call__(self, argv):
        verb, tag = argv[2], argv[3]
        assert argv[argv.index('--repo') + 1] == 'OffbeatOrphan/Codename-Kaiju', argv  # the Releases are the public repo's (#757)
        rel = self.releases.get(tag)
        if rel is None:
            return done(1, err='release not found\n')
        if verb == 'view':
            return done(out=json.dumps({'tagName': tag, 'isDraft': rel.get('draft', False),
                                        'assets': [{'name': n} for n in rel['assets']]}))
        pattern = argv[argv.index('--pattern') + 1]
        if pattern not in rel['assets']:
            return done(1, err='no assets match the file pattern\n')
        return done(out=rel['assets'][pattern])


class FakeDocker:
    """Docker's images and AltMount's test container, as `docker pull`, `docker tag`, `docker image inspect` and
    `docker inspect` answer them.

    `images`: {local name or id: [RepoDigests]}; `registry`: {reference: [RepoDigests the pulled image gets]};
    `altmount`: (the image the container was made from, its image id), or None for no container."""

    def __init__(self, images=None, registry=None, altmount=('ghcr.io/kipsilabs/altmount:v0.4.0', 'sha256:5e1f'),
                 altmount_digests=(AM,)):
        self.images = {k: list(v) for k, v in (images or {}).items()}
        self.registry = {k: list(v) for k, v in (registry or {}).items()}
        self.altmount = altmount
        if altmount:
            self.images[altmount[1]] = list(altmount_digests)

    def __call__(self, argv):
        if argv[1] == 'pull':
            if argv[2] not in self.registry:
                return done(1, err=f'Error response from daemon: manifest unknown: {argv[2]}\n')
            self.images[argv[2]] = self.registry[argv[2]]
            return done(out='Status: Downloaded newer image\n')
        if argv[1] == 'tag':
            if argv[2] not in self.images:
                return done(1, err=f'Error response from daemon: No such image: {argv[2]}\n')
            self.images[argv[3]] = list(self.images[argv[2]])
            return done()
        if argv[1:3] == ['image', 'inspect']:
            if argv[3] not in self.images:
                return done(1, err=f'Error: No such image: {argv[3]}\n')
            return done(out=json.dumps(self.images[argv[3]]) + '\n')
        if argv[1] == 'inspect' and argv[-1] == brainrun.ALTMOUNT_CONTAINER:
            if not self.altmount:
                return done(1, err=f'Error: No such object: {argv[-1]}\n')
            return done(out=' '.join(self.altmount) + '\n')
        raise AssertionError(f'a docker command the stand-in does not know: {argv}')


class VersionWorld(FakeWorld):
    """FakeWorld (the fixture test copies) whose GitHub and Docker commands go to the stand-ins; every command is kept."""

    def __init__(self, cfg, github=None, docker=None, **kw):
        super().__init__(cfg, **{'allowance': PLENTY, **kw})
        self.github = github or FakeGitHub({TAG: {'draft': True, 'assets': {'codename-kaiju-version.json': version_file()}}})
        self.docker = docker or FakeDocker(registry={KF: [KF]})
        self.commands = []

    def command(self, argv, timeout=60, env=None):
        self.commands.append(list(argv))
        return {'gh': self.github, 'docker': self.docker}[argv[0]](argv)


class VersionPreflightTest(unittest.TestCase):
    def setUp(self):
        self.td = make_copies(self)
        self.cfg = make_cfg(self.td, version=NUMBER)

    def test_the_versions_image_is_downloaded_by_its_fingerprint_and_made_the_test_image(self):
        world = VersionWorld(self.cfg)
        code, text = run_command(self.cfg, world)
        self.assertEqual(code, 0, text)
        self.assertIn(['docker', 'pull', KF], world.commands)
        self.assertIn(['docker', 'tag', KF, 'kaijuflow:test'], world.commands)
        self.assertEqual(world.docker.images['kaijuflow:test'], [KF])
        self.assertEqual(world.rebuilt, [])  # never built on brain
        self.assertIn(f'The test image is Version {NUMBER}', text)

    def test_a_version_file_naming_every_part_is_accepted_like_0_1_0s(self):
        part = 'sha256:' + 'c' * 64
        text = version_file(compose=part, helper=part, rescue=part, place='https://example.invalid/releases')
        world = VersionWorld(self.cfg, github=FakeGitHub({TAG: {'draft': True, 'assets': {'codename-kaiju-version.json': text}}}))
        code, said = run_command(self.cfg, world)
        self.assertEqual(code, 0, said)
        self.assertIn(f'The test image is Version {NUMBER}', said)

    def test_a_version_that_is_one_container_asks_for_no_altmount_test_copy(self):
        """From 0.9.0 on the Version file names no AltMount: whatever runs beside the test image, or nothing, is no reason to refuse."""
        text = json.dumps({'version': NUMBER, 'commit': VERSION_COMMIT, 'codename_kaiju': KF})
        for docker in ({'altmount': None}, {'altmount_digests': (OTHER_AM,)}):
            with self.subTest(docker):
                world = VersionWorld(self.cfg, github=FakeGitHub({TAG: {'draft': True, 'assets': {'codename-kaiju-version.json': text}}}),
                                     docker=FakeDocker(registry={KF: [KF]}, **docker))
                code, said = run_command(self.cfg, world)
                self.assertEqual(code, 0, said)
                line, = (x for x in said.splitlines() if x.startswith('The test image is Version'))
                self.assertEqual(line, f'The test image is Version {NUMBER}\'s (commit ccccccc): Codename: Kaiju {KF}.')

    def assert_refused(self, world, *fragments):
        code, text = run_command(self.cfg, world)
        self.assertEqual(code, 1, text)
        for f in fragments:
            self.assertIn(f, text)
        self.assertNotIn('The test image is Version', text)
        return text

    def test_a_number_with_no_release_is_refused(self):
        world = VersionWorld(self.cfg, github=FakeGitHub({}))
        self.assert_refused(world, f'GitHub has no Release of Version {NUMBER} (tag {TAG}), draft or published',
                            'check the number', "A draft shows only with the owner's key")
        self.assertEqual([c for c in world.commands if c[0] == 'docker'], [])

    def test_a_release_with_no_version_file_is_refused(self):
        for draft, said in ((True, 'draft'), (False, 'published')):
            with self.subTest(said):
                world = VersionWorld(self.cfg, github=FakeGitHub({TAG: {'draft': draft, 'assets': {'notes.md': 'x'}}}))
                self.assert_refused(world, f"Version {NUMBER}'s Release ({said}) holds no codename-kaiju-version.json",
                                    'the publishing workflow')

    def test_gh_that_cannot_be_asked_is_refused_with_its_own_words(self):
        class Down(FakeGitHub):
            def __call__(self, argv):
                return done(1, err='error connecting to api.github.com\ncheck your internet connection\n')
        text = self.assert_refused(VersionWorld(self.cfg, github=Down({})),
                                   f"GitHub could not be asked for Version {NUMBER}'s Release (gh: error connecting to "
                                   'api.github.com)', 'gh auth status')
        self.assertNotIn('has no Release', text)
    def test_a_version_file_that_cannot_be_used_is_refused_saying_why(self):
        for text, why in (('{not json', 'it is not JSON'),
                          (version_file(version='0.1.0-test.2'), 'it names Version 0.1.0-test.2'),
                          (version_file(commit='abc'), 'its commit is not a commit id'),
                          (version_file(codename_kaiju='ghcr.io/offbeatorphan/codename-kaiju:0.1.0'),
                           "its codename_kaiju does not name an image by its fingerprint"),
                          (version_file(altmount='ghcr.io/kipsilabs/altmount:v0.4.0'),
                           "its altmount does not name an image by its fingerprint")):
            with self.subTest(why):
                world = VersionWorld(self.cfg, github=FakeGitHub({TAG: {'assets': {'codename-kaiju-version.json': text}}}))
                self.assert_refused(world, f"Version {NUMBER}'s codename-kaiju-version.json cannot be used: {why}")
                self.assertEqual([c for c in world.commands if c[0] == 'docker'], [])
    def test_an_image_that_cannot_be_downloaded_is_refused_with_dockers_words(self):
        world = VersionWorld(self.cfg, docker=FakeDocker(images={'kaijuflow:test': []}))
        self.assert_refused(world, f"Codename: Kaiju's image of Version {NUMBER} ({KF}) could not be downloaded (docker: Error "
                                   'response from daemon: manifest unknown', 'docker login ghcr.io')
        self.assertEqual(world.docker.images['kaijuflow:test'], [])  # the image built here is left as it was

    def test_a_downloaded_image_with_another_fingerprint_is_refused(self):
        world = VersionWorld(self.cfg, docker=FakeDocker(registry={KF: [OTHER_KF]}))
        self.assert_refused(world, f'The test image kaijuflow:test has the fingerprint {OTHER_KF}, not Version {NUMBER}\'s '
                                   f'{KF}', 'docker image rm kaijuflow:test')

    def test_a_test_image_that_is_the_versions_already_is_not_downloaded_again(self):
        world = VersionWorld(self.cfg, docker=FakeDocker(images={'kaijuflow:test': [KF]}))
        code, text = run_command(self.cfg, world)
        self.assertEqual(code, 0, text)
        self.assertEqual([c for c in world.commands if c[1] in ('pull', 'tag')], [])
    def test_a_test_copy_whose_altmount_has_another_fingerprint_is_refused(self):
        world = VersionWorld(self.cfg, docker=FakeDocker(registry={KF: [KF]}, altmount_digests=(OTHER_AM,)))
        self.assert_refused(world, "The test copy's AltMount (ghcr.io/kipsilabs/altmount:v0.4.0) has the fingerprint "
                                   f"{OTHER_AM}, not Version {NUMBER}'s {AM}",
                            'tools/brain/compose.test.yaml', 'testbed.py reset altmount-kf')

    def test_a_test_copy_with_no_altmount_container_is_refused(self):
        world = VersionWorld(self.cfg, docker=FakeDocker(registry={KF: [KF]}, altmount=None))
        self.assert_refused(world, "AltMount's test copy (altmount-kf-test) has no container, so nothing says which AltMount "
                                   'the check would run', 'testbed.py reset altmount-kf')

    def test_an_altmount_named_with_its_tag_and_fingerprint_is_the_one_with_that_fingerprint(self):
        tagged = 'ghcr.io/kipsilabs/altmount:v0.4.0@sha256:' + '2' * 64  # as the compose files name it (spec #554)
        world = VersionWorld(self.cfg, github=FakeGitHub({TAG: {'assets': {'codename-kaiju-version.json':
                                                                           version_file(altmount=tagged)}}}))
        code, text = run_command(self.cfg, world)
        self.assertEqual(code, 0, text)
    def test_without_a_version_github_and_the_registry_are_never_asked_and_the_image_is_judged_by_its_commit(self):
        cfg = make_cfg(self.td)
        world = VersionWorld(cfg, label='b' * 40)  # an image built from a commit this repository does not have
        code, text = run_command(cfg, world)
        self.assertEqual(code, 1, text)
        self.assertIn('The test image was built from commit bbbbbbb, which this repository does not have', text)
        self.assertEqual(world.commands, [])

    def test_with_a_version_the_image_is_not_judged_by_the_repositorys_commit_nor_its_uncommitted_changes(self):
        world = VersionWorld(self.cfg, label='b' * 40, dirty=True)
        code, text = run_command(self.cfg, world)
        self.assertEqual(code, 0, text)
        self.assertNotIn('commit', text.split('The test image is Version')[0])

    def test_fix_never_builds_a_versions_image(self):
        self.cfg['fix'] = True
        world = VersionWorld(self.cfg, label='b' * 40)
        code, text = run_command(self.cfg, world)
        self.assertEqual((code, world.rebuilt), (0, []), text)


class AltMountPreflightTest(unittest.TestCase):
    """The preflight of a check on a Version that ships AltMount (up to 0.8.0) judges AltMount's test copy too."""

    def setUp(self):
        self.copies()

    def copies(self, **kw):
        self.td = make_copies(self, **kw)
        self.cfg = make_cfg(self.td, version=NUMBER)

    def world(self):
        return VersionWorld(self.cfg)

    def assert_stops(self, world, *fragments):
        code, text = run_command(self.cfg, world)
        self.assertEqual(code, 1, text)
        for f in fragments:
            self.assertIn(f, text)
        self.assertNotIn(SECRET, text)
        self.assertEqual(len([line for line in text.splitlines() if line.strip()]), 1, text)  # one sentence per failure here

    def test_a_missing_altmount_url_stops_a_check(self):
        self.copies(altmount_url=None)
        self.assert_stops(self.world(), 'no altmountUrl')

    def test_a_setup_that_is_right_names_both_addresses(self):
        code, text = run_command(self.cfg, self.world())
        self.assertEqual(code, 0, text)
        self.assertIn('HOST_IP and altmountUrl are its addresses', text)

    def test_a_copy_reaching_altmount_with_an_api_key_records_its_peaks_without_a_warning(self):
        code, text = run_command(self.cfg, self.world())  # the fixture: altmountApiKey (#405)
        self.assertEqual(code, 0, text)
        self.assertNotIn('connection peaks', text)

    def test_an_altmount_that_cannot_be_read_is_a_warning_naming_its_fix(self):
        for name, spoil, fix in (
                ('no JWT_SECRET', lambda: rewrite(os.path.join(self.td, '.env'), lambda t: re.sub(r'(?m)^JWT_SECRET=.*\n', '', t)),
                 "the test folder's .env holds no JWT_SECRET, the secret AltMount's test copy signs its logins with: put AltMount's "
                 'JWT_SECRET back in .env'),
                ('no user', lambda: put_altmount_users(self.td, [('someone-else', 'another-key')]),
                 'templates/altmount/altmount.db, the AltMount database the reset puts back, holds no user with Codename: Kaiju\'s '
                 "AltMount API key (altmountApiKey): set Codename: Kaiju's altmountApiKey to its user's API key")):
            with self.subTest(name):
                self.td = make_copies(self)
                self.cfg = make_cfg(self.td, version=NUMBER)
                spoil()
                code, text = run_command(self.cfg, self.world())
                self.assertEqual(code, 0, text)  # a warning: the check may go
                self.assertIn("AltMount's connection peaks will not be recorded: " + fix, text)
                self.assertIn('Setup is right', text)
                self.assertNotIn(SECRET, text)
                seen = {}
                self.assertEqual(brainrun.preflight(self.cfg, self.world(), seen), [])
                self.assertIn(fix, seen['altmount_peaks'])

    def test_an_altmount_that_cannot_be_read_stops_a_full_check(self):
        self.cfg['full_check'] = True
        put_altmount_users(self.td, [('someone-else', 'another-key')])
        self.assert_stops(self.world(), "AltMount's connection peaks will not be recorded", "set Codename: Kaiju's altmountApiKey")

    def test_an_altmount_url_on_an_address_the_machine_does_not_have_stops_a_check(self):
        self.copies(altmount_url='http://192.0.2.99:8087')
        self.assert_stops(self.world(), 'altmountUrl', '192.0.2.99', 'not an address this machine has', HOST_IP)

    def test_a_login_in_the_altmount_url_is_never_printed(self):
        self.copies(altmount_url=f'http://kf:{SECRET}@192.0.2.99:8087')
        self.assert_stops(self.world(), 'altmountUrl', '192.0.2.99')

    def test_an_altmount_url_without_a_scheme_is_named_for_what_it_is(self):
        self.copies(altmount_url=f'kf:{SECRET}@{HOST_IP}:8087')
        self.assert_stops(self.world(), 'altmountUrl names no host', 'http://<address>:<port>')

    def test_an_altmount_url_on_a_host_name_is_left_to_docker(self):
        self.copies(altmount_url='http://altmount-kf-test:8080')
        code, text = run_command(self.cfg, self.world())
        self.assertEqual(code, 0, text)


class VersionCheckWorld(CheckWorld):
    """CheckWorld (a quick check's world) whose preflight runs the real image step, with GitHub and Docker stood in."""

    def __init__(self, cfg, github=None, docker=None, after_reset_altmount=None, **kw):
        super().__init__(**kw)
        self.cfg = cfg
        self.github = github or FakeGitHub({TAG: {'draft': True, 'assets': {'codename-kaiju-version.json': version_file()}}})
        self.docker = docker or FakeDocker(registry={KF: [KF]})
        self.after_reset_altmount = after_reset_altmount  # AltMount's fingerprints once the reset has started it again
        self.commands = []

    command = VersionWorld.command
    version_file = brainrun.RealIO.version_file
    test_image_fingerprints = brainrun.RealIO.test_image_fingerprints
    download_image = brainrun.RealIO.download_image
    altmount_fingerprints = brainrun.RealIO.altmount_fingerprints

    def preflight(self, seen=None, stop_everyday=None):
        problems = super().preflight(seen)
        return brainrun.image_problems(self.cfg, self, seen)[0] + problems

    def reset(self, sides, log=print):
        super().reset(sides, log)
        if self.after_reset_altmount:
            self.docker.images[self.docker.altmount[1]] = list(self.after_reset_altmount)


class VersionCheckTest(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(check_cfg(self), version=NUMBER)
        self.folder = os.path.join(self.cfg['runs_root'], '2026-11-25T100000Z-quick-check')

    def test_the_checks_record_and_report_name_the_version_its_commit_and_both_fingerprints(self):
        world = VersionCheckWorld(self.cfg)
        code, out = run_check(self.cfg, world)
        self.assertEqual(code, 0, out)
        self.assertIn(['docker', 'tag', KF, 'kaijuflow:test'], world.commands)
        meta = json.loads(read(os.path.join(self.folder, 'meta.json')))
        self.assertEqual(meta['version'], {'version': NUMBER, 'commit': VERSION_COMMIT, 'codename_kaiju': KF, 'altmount': AM})
        self.assertEqual(meta['commit'], VERSION_COMMIT)  # the Version's commit, not a label of an image built here
        report = read(os.path.join(self.folder, 'report.md'))
        self.assertIn(f'Version {NUMBER}, commit {VERSION_COMMIT}: Codename: Kaiju {KF}, AltMount {AM}.', report)

    def test_only_a_version_that_names_an_altmount_has_its_test_copy_reset(self):
        one = json.dumps({'version': NUMBER, 'commit': VERSION_COMMIT, 'codename_kaiju': KF})
        for text, sides in ((version_file(), ('altmount-kf', 'kaijuflow')), (one, ('kaijuflow',))):
            cfg = dict(check_cfg(self), version=NUMBER)
            world = VersionCheckWorld(cfg, github=FakeGitHub({TAG: {'draft': True, 'assets': {'codename-kaiju-version.json': text}}}))
            code, out = run_check(cfg, world)
            self.assertEqual(code, 0, out)
            self.assertEqual([c for c in world.calls if c[0] == 'reset'], [('reset', sides)])

    def test_a_check_without_a_version_records_none(self):
        cfg = check_cfg(self)
        code, out = run_check(cfg, CheckWorld())
        self.assertEqual(code, 0, out)
        folder = os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check')
        meta = json.loads(read(os.path.join(folder, 'meta.json')))
        self.assertNotIn('version', meta)
        self.assertEqual(meta['commit'], 'img1')  # the test image's label, as today
        self.assertNotIn('Version', read(os.path.join(folder, 'report.md')).split('\n## ')[0])

    def test_a_refused_version_starts_no_check(self):
        world = VersionCheckWorld(self.cfg, github=FakeGitHub({}))
        code, out = run_check(self.cfg, world)
        self.assertEqual(code, 1, out)
        self.assertIn(f'GitHub has no Release of Version {NUMBER}', out)
        self.assertFalse(os.path.exists(self.folder))
    def test_a_fails_ticket_names_the_version_it_failed_on(self):
        world = VersionCheckWorld(self.cfg, plays={'tt0000002': 'Wrong.Film.1999.1080p'})
        code, out = run_check(self.cfg, world)
        self.assertEqual(code, brainrun.EXIT_FAILS, out)
        report = read(os.path.join(self.folder, 'report.md'))
        self.assertIn(f'Quick check `2026-11-25T100000Z-quick-check` (Version {NUMBER}, commit ccccccc, ', report)

    def test_an_altmount_that_the_reset_starts_with_another_fingerprint_ends_the_check_with_no_verdict(self):
        world = VersionCheckWorld(self.cfg, after_reset_altmount=(OTHER_AM,))
        code, out = run_check(self.cfg, world)
        self.assertEqual(code, 1, out)
        self.assertNotIn('Traceback', out)
        self.assertIn(f"has the fingerprint {OTHER_AM}, not Version {NUMBER}'s {AM}", out)  # said to whoever runs it
        self.assertEqual([c for c in world.calls if c[0] == 'visit'], [])  # nothing played on another AltMount
        meta = json.loads(read(os.path.join(self.folder, 'meta.json')))
        self.assertEqual((meta['status'], meta['verdict']), ('failed', None))
        self.assertIn(f"has the fingerprint {OTHER_AM}, not Version {NUMBER}'s {AM}", meta['error'])

    def test_a_check_that_breaks_before_its_draw_still_names_the_version_it_ran_on(self):
        class Broken(VersionCheckWorld):
            def secret_values(self):
                raise OSError('the test folder cannot be read')
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(OSError):
            run_check(self.cfg, Broken(self.cfg))
        meta = json.loads(read(os.path.join(self.folder, 'meta.json')))
        self.assertEqual((meta['status'], meta['version']['version']), ('failed', NUMBER))


class VersionCommandTest(unittest.TestCase):
    """`--version <number>` on every check command and the preflight."""

    def parsed(self, argv):
        seen = {}
        root, td = tempdir(self), make_copies(self)

        def took(cfg, world, run=None):
            seen.update(cfg, run=run)
            return 0
        with mock.patch.object(brainrun, 'quick_check_command', side_effect=took), \
                mock.patch.object(brainrun, 'preflight_command', side_effect=took):
            brainrun.main([argv[0], '--test-dir', td, '--runs-root', root] + argv[1:])
        return seen

    def refused(self, argv):
        err = io.StringIO()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(err):
            self.parsed(argv)
        return err.getvalue()

    def test_every_check_command_and_the_preflight_take_the_version(self):
        for argv in (['check', '--quick'], ['check', '--full'], ['drill', '--title', 'tt5180504'], ['preflight'],
                     ['preflight', '--full']):
            with self.subTest(argv):
                self.assertEqual(self.parsed(argv + ['--version', NUMBER])['version'], NUMBER)
                self.assertIsNone(self.parsed(argv)['version'])

    def test_the_version_may_be_named_by_its_tag(self):
        self.assertEqual(self.parsed(['check', '--quick', '--version', 'v0.1.0'])['version'], '0.1.0')

    def test_a_number_that_is_not_a_versions_is_refused(self):
        for bad in ('0.1', 'latest', '0.1.0-rc.1', '0.1.0-test'):
            with self.subTest(bad):
                self.assertIn("--version takes a Version's number, 0.1.0 or 0.1.0-test.1", self.refused(
                    ['check', '--quick', '--version', bad]))

    def test_a_version_is_never_built_so_rebuild_image_is_refused_with_it(self):
        self.assertIn('--rebuild-image builds the test image from a commit, and --version downloads a Version', self.refused(
            ['check', '--quick', '--version', NUMBER, '--rebuild-image']))


class OwnersKeyTest(unittest.TestCase):
    """A check started with `ck-owner` has the owner's key around it: only its questions about the Version's Release get it,
    and nothing else the check starts (an agent, `docker`, the Lair's tickets)."""

    KEY = {'GH_TOKEN': 'made-up-owner-key', 'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'credential.https://github.com.helper',
           'GIT_CONFIG_VALUE_0': 'made-up'}

    def test_only_the_versions_release_is_asked_with_the_owners_key(self):
        started = []

        def run(argv, env=None, **kw):
            started.append((argv[:3], {k: v for k, v in (os.environ if env is None else env).items() if k in self.KEY}))
            return done(1, err='release not found')

        def took(cfg, world, run=None):
            world.version_file(NUMBER)
            world.version_file(NUMBER)  # the preflight runs twice with --fix
            world.command(['docker', 'pull', KF])
            world.command(['gh', 'issue', 'create'])
            started.append((['agent'], {k: v for k, v in os.environ.items() if k in self.KEY}))
            return 0
        with mock.patch.dict(os.environ, self.KEY), mock.patch.object(brainrun, 'OWNER_KEY', {}, create=True), \
                mock.patch.object(brainrun, 'quick_check_command', side_effect=took), \
                mock.patch.object(brainrun.subprocess, 'run', side_effect=run):
            brainrun.main(['check', '--quick', '--test-dir', make_copies(self), '--runs-root', tempdir(self), '--version', NUMBER])
        key = {'GH_TOKEN': 'made-up-owner-key'}
        self.assertEqual(started, [(['gh', 'release', 'view'], key), (['gh', 'release', 'view'], key), (['docker', 'pull', KF], {}),
                                   (['gh', 'issue', 'create'], {}), (['agent'], {})])


if __name__ == '__main__':
    unittest.main()
