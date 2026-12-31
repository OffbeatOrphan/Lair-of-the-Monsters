"""Tests for the preflight of brainrun.py (spec #72, ticket #74): one test per check, each asserting the exit code and the sentence.

Runs the real reader on fixture test copies in a temporary folder; only the Docker/git/port questions are faked.
The tests of ticket #113 (which commits ask for a new image) put those git questions to the real git, in a small temporary repository.
    python3 -I -m unittest discover -s tools/brain -p 'test_*.py'
"""
import contextlib
import io
import ipaddress
import json
import os
import re
import shutil
import subprocess
import unittest
from unittest import mock

import brainrun
from test_settings import HOST_IP, SECRET, make_copies, put_altmount_users, rules, tempdir

COMMIT = 'a' * 40
OLDER = 'b' * 40


class FakeWorld(brainrun.RealIO):
    """RealIO reading the fixture folder, with the questions that need Docker, git or a port answered by hand.

    `changed` is what its repository knows: {an earlier commit: whether a build input changed between it and `head`}. Asked
    about any other commit it has no answer, as git has none for a commit the repository does not have.
    """

    def __init__(self, cfg, label=COMMIT, head=COMMIT, dirty=False, free=True, changed=None, load=0.3,
                 machine=('127.0.0.1', '::1', HOST_IP, '172.17.0.1'), dns=('85.12.62.251', '85.12.62.214'), power='ac', probe=950,
                 policy=(('governor', 'powersave'), ('energy_preference', 'performance')), pings=None, allowance=None):
        super().__init__(cfg)
        # pings: {slug: (status, body) or None (no answer)} the preflight's search gets (#303); every other indexer of the
        # key file answers with NinjaCentral's captured search answer, and one the key file lacks gets the stand-in's 404
        self.pings, self.pinged = dict(pings or {}), []
        self.allowance = allowance  # {slug: {'search', 'download'}} left, given by hand; None reads the key file's limits
        self.power_, self.probe, self.policy = power, probe, dict(policy)
        self.asked = []  # the machine's readings in the order they were taken: 'load', 'probe'
        self.label, self.head, self.dirty, self.free, self.changed = label, head, dirty, free, dict(changed or {})
        # load: one reading, or the readings in turn (the last one stays); machine and dns: the addresses, or the
        # LookupFailed the real reader raises when it gets no answer
        self.loads = list(load) if isinstance(load, (list, tuple)) else [load]
        self.machine, self.dns = machine, dns
        self.asked_dns, self.slept = [], []
        self.repo = None  # no real repository behind this world
        self.rebuilt = []

    def git_info(self):
        return self.head, self.dirty

    def everyday_containers(self):  # no everyday KaijuFlow runs in this world (test_everyday.py has one, #560)
        return []

    def allowance_left(self):
        return (self.allowance, None) if self.allowance is not None else super().allowance_left()

    def build_inputs_changed(self, since):
        return self.changed.get(since)

    def image_label(self):
        return self.label

    def rebuild_image(self, commit):
        self.rebuilt.append(commit)
        self.label = commit

    def port_free(self, port):
        return self.free

    def sleep(self, s):
        self.slept.append(s)

    def load_average(self):
        self.asked.append('load')
        return self.loads.pop(0) if len(self.loads) > 1 else self.loads[0]

    def power(self):
        return self.power_

    def cpu_policy(self):
        return dict(self.policy)

    def cpu_probe_ms(self):
        self.asked.append('probe')
        return self.probe

    def machine_addresses(self):
        return answer(self.machine)

    def dns_answer(self, name, server):
        self.asked_dns.append((name, server))
        return answer(self.dns)

    def ping_answers(self, slugs):
        self.pinged.append(list(slugs))
        known = brainrun.key_file_names(brainrun._key_path(self.cfg))
        return {s: self.pings[s] if s in self.pings else (200, SEARCH_ANSWER) if s in known else (404, b'unknown indexer') for s in slugs}


with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'tests', 'fixtures', 'indexer-answers',
                       'ninjacentral-search-girlfriends-s04e04.xml'), 'rb') as _f:
    SEARCH_ANSWER = _f.read()  # a real indexer's search answer


def rewrite(path, change):
    with open(path) as f:
        text = f.read()
    with open(path, 'w') as f:
        f.write(change(text))


def answer(addresses):
    """What a reader of the machine's state gives: the addresses as ipaddress objects, or the LookupFailed it raises."""
    if isinstance(addresses, Exception):
        raise addresses
    return [ipaddress.ip_address(a) for a in addresses]


class RepoWorld(FakeWorld):
    """FakeWorld whose git questions go to the real git in a small repository of its own, so only the image is answered by hand."""

    def __init__(self, cfg, repo, label):
        super().__init__(cfg, label=label, allowance=PLENTY)
        self.repo = repo

    git_info = brainrun.RealIO.git_info
    build_inputs_changed = brainrun.RealIO.build_inputs_changed


def git(repo, *args):
    return subprocess.check_output(['git', '-C', repo, '-c', 'user.name=test', '-c', 'user.email=test@example.invalid',
                                    '-c', 'commit.gpgsign=false', *args], text=True, stderr=subprocess.STDOUT).strip()


def put(repo, rel, text):
    path = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text)


def commit(repo, files):
    """Commits {path: text} in the repository and returns the new commit."""
    for rel, text in files.items():
        put(repo, rel, text)
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'change ' + ', '.join(sorted(files)))
    return git(repo, 'rev-parse', 'HEAD')


def make_repo(case):
    """A git repository with one commit that holds something of everything: code that goes into the image, and files that do not."""
    repo = os.path.join(tempdir(case), 'repo')
    os.makedirs(repo)
    git(repo, 'init', '-q')
    first = commit(repo, {'src/server.ts': 'one', 'ui/src/App.tsx': 'one', 'ui/package.json': '{}', 'package.json': '{}',
                          'package-lock.json': '{}', 'tsconfig.json': '{}', 'tsconfig.test.json': '{}', 'Dockerfile': 'FROM scratch',
                          '.dockerignore': 'dist/', 'scripts/docker-entrypoint.sh': 'one', 'scripts/docker-clean.sh': 'one',
                          'docs/note.md': 'one', 'README.md': 'one', 'tools/brain/brainrun.py': 'one', 'tests/a.test.ts': 'one'})
    return repo, first


def write_expected(td, entries=None):
    """Writes the expected settings file of a fixture folder (by default: KaijuFlow holds rules()) and returns its path."""
    path = os.path.join(os.path.dirname(td), 'expected-settings.json')
    with open(path, 'w') as f:
        json.dump({'expected': [{'copies': ['kaijuflow'], 'settings': rules()}] if entries is None else entries}, f)
    return path


# What a check has left today in the tests of the other preflight checks (the allowance itself: test_quickcheck.py)
PLENTY = {slug: {'search': 2000, 'download': 500} for slug in ('ninjacentral', 'drunkenslug', 'althub')}


def make_cfg(td, **kw):
    cfg = dict(test_dir=td, store=os.path.join(os.path.dirname(td), 'store'), listname='l', limit=100, standin_port=1340,
               rebuild_image=False, expected_settings=write_expected(td))
    cfg.update(kw)
    return cfg


def run_command(cfg, world):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = brainrun.preflight_command(cfg, world)
    return code, out.getvalue()


class PreflightTest(unittest.TestCase):
    def setUp(self):
        self.td = make_copies(self)
        self.cfg = make_cfg(self.td)

    def world(self, **kw):
        return FakeWorld(self.cfg, **{'allowance': PLENTY, **kw})

    def assert_stops(self, world, *fragments):
        code, text = run_command(self.cfg, world)
        self.assertEqual(code, 1, text)
        for f in fragments:
            self.assertIn(f, text)
        self.assertNotIn(SECRET, text)
        self.assertEqual(len([line for line in text.splitlines() if line.strip()]), 1, text)  # one sentence per failure here

    def test_a_correct_setup_passes(self):
        code, text = run_command(self.cfg, self.world())
        self.assertEqual(code, 0, text)
        self.assertIn('Setup is right', text)
        self.assertIn('connection caps, sort and filter settings', text)

    def test_a_check_that_passes_names_the_machine_checks_too(self):
        code, text = run_command(self.cfg, self.world())
        self.assertEqual(code, 0, text)
        self.assertIn('the machine is plugged in, HOST_IP is its address, news.newshosting.com resolves outside '
                      "10.x and the indexer allowance holds the check's requests, and every indexer answered its search", text)
        self.assertIn('CPU probe: 950 ms (governor powersave, energy preference performance).', text)

    def test_a_machine_on_battery_stops_a_check(self):
        self.assert_stops(self.world(power='battery'), 'The machine runs on battery', 'plug it in')

    def test_a_check_preflight_keeps_the_machine_it_judged_with_the_cpu_probe_taken_after_the_load_check(self):
        world, seen = self.world(probe=1234), {}
        self.assertEqual(brainrun.preflight(self.cfg, world, seen), [])
        self.assertEqual(seen, {'load': 0.3, 'machine': {'power': 'ac', 'governor': 'powersave', 'energy_preference': 'performance',
                                                         'cpu_probe_ms': 1234},
                                'tvdb': 'none'})  # the fixture's KaijuFlow has no TVDB key (#399)
        self.assertEqual(world.asked, ['load', 'probe'])

    def test_a_cpu_policy_that_cannot_be_read_is_left_out_of_the_machine(self):
        seen = {}
        brainrun.preflight(self.cfg, self.world(policy=()), seen)
        self.assertEqual(seen['machine'], {'power': 'ac', 'cpu_probe_ms': 950})
        code, text = run_command(self.cfg, self.world(policy=()))
        self.assertIn('CPU probe: 950 ms.', text)

    def test_a_busy_machine_neither_stops_nor_holds_up_a_full_check(self):
        # owner, 2026-12-06 (#612): the check runs, and its report says the machine was busy; an image build's own load too
        for build in ({}, {'rebuild_image': True}):
            cfg, seen = dict(self.cfg, full_check=True, **build), {}
            world = self.world(load=2.37, **({'label': OLDER} if build else {}))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(brainrun.preflight(cfg, world, seen), [])
            self.assertEqual((world.slept, seen['load']), ([], 2.37))

    def test_the_preflight_says_a_busy_machine_does_not_stop_the_check(self):
        code, text = run_command(dict(self.cfg, full_check=True), self.world(load=2.37))
        self.assertEqual(code, 0, text)
        self.assertIn('The machine is busy (1-minute load average 2.37): a check starts all the same, and its report says so.', text)
        self.assertNotIn('busy', run_command(dict(self.cfg, full_check=True), self.world(load=0.99))[1])

    def test_a_machine_just_under_the_load_limit_passes_a_check(self):
        code, text = run_command(self.cfg, self.world(load=0.99))
        self.assertEqual(code, 0, text)

    def test_a_build_that_leaves_the_machine_idle_takes_no_wait(self):
        self.cfg['rebuild_image'] = True
        world = self.world(label=OLDER, load=0.6)
        code, text = run_command(self.cfg, world)
        self.assertEqual((code, world.rebuilt, world.slept), (0, [COMMIT], []), text)
        self.assertNotIn('Waiting', text)

    def test_a_check_preflight_hands_back_the_load_it_judged(self):
        seen = {}
        self.assertEqual(brainrun.preflight(self.cfg, self.world(load=[0.42, 1.7]), seen), [])
        self.assertEqual(seen['load'], 0.42)

    def copies(self, **kw):
        """Another fixture test folder in place of setUp's (make_copies' options)."""
        self.td = make_copies(self, **kw)
        self.cfg = make_cfg(self.td)

    def test_a_host_ip_the_machine_does_not_have_stops_a_check(self):
        self.copies(host_ip='192.0.2.99')
        self.assert_stops(self.world(), 'HOST_IP', '192.0.2.99', os.path.join(self.td, '.env'),
                          'not an address this machine has', HOST_IP)

    def test_a_missing_host_ip_stops_a_check(self):
        self.copies(host_ip=None)
        self.assert_stops(self.world(), 'no HOST_IP', os.path.join(self.td, '.env'))

    def test_nothing_of_altmount_is_asked_of_a_check_that_runs_none(self):
        # #1314: Codename: Kaiju is one container from 0.9.0 on
        for spoil in (dict(altmount_url=None), dict(altmount_url='http://192.0.2.99:8087')):
            self.copies(**spoil)
            put_altmount_users(self.td, [('someone-else', 'another-key')])
            os.remove(os.path.join(self.td, 'altmount-kf', 'config', 'config.yaml'))
            for cfg in (self.cfg, dict(self.cfg, full_check=True)):
                code, text = run_command(cfg, self.world())
                self.assertEqual(code, 0, text)
                self.assertNotIn('AltMount', text)
                self.assertNotIn('altmount', text)

    def test_addresses_are_compared_as_addresses_not_as_text(self):
        self.copies(host_ip='2001:DB8:0::10', altmount_url='http://[2001:db8:0:0::10]:8087')
        code, text = run_command(self.cfg, self.world(machine=('127.0.0.1', '2001:db8::10')))
        self.assertEqual(code, 0, text)

    def test_a_machine_whose_addresses_cannot_be_read_stops_with_one_sentence(self):
        self.assert_stops(self.world(machine=brainrun.LookupFailed('ip is not installed')),
                          "This machine's addresses cannot be read (ip is not installed)", 'HOST_IP')

    def test_a_machine_with_only_loopback_addresses_says_so(self):
        self.copies(altmount_url='http://altmount-kf-test:8080')
        self.assert_stops(self.world(machine=('127.0.0.1', '::1')), 'not an address this machine has now (only loopback')

    def test_a_sinkholed_newshosting_dns_stops_a_check(self):
        world = self.world(dns=('10.10.10.1',))
        self.assert_stops(world, 'news.newshosting.com', '192.168.4.1', '10.10.10.1', 'sinkhole')
        self.assertEqual(world.asked_dns, [('news.newshosting.com', '192.168.4.1')])

    def test_one_10_x_address_among_good_ones_stops_a_check(self):
        self.assert_stops(self.world(dns=('85.12.62.251', '10.0.0.7')), '10.0.0.7')

    def test_no_dns_answer_stops_a_check(self):
        self.assert_stops(self.world(dns=()), 'The router (192.168.4.1) gives no address for news.newshosting.com')

    def test_a_failed_dns_lookup_says_how_it_failed_not_that_the_router_has_no_address(self):
        world = self.world(dns=brainrun.LookupFailed('dig is not installed'))
        self.assert_stops(world, 'The lookup of news.newshosting.com at the router (192.168.4.1) failed (dig is not installed)')
        self.assertNotIn('gives no address', run_command(self.cfg, world)[1])

    def test_image_from_an_earlier_commit_stops_when_a_build_input_changed_since(self):
        self.assert_stops(self.world(label=OLDER, changed={OLDER: True}),
                          'built from commit bbbbbbb', 'has changed since then', 'aaaaaaa', '--rebuild-image')

    def test_image_from_a_commit_the_repository_does_not_have_stops(self):
        self.assert_stops(self.world(label=OLDER), 'built from commit bbbbbbb, which this repository does not have',
                          'aaaaaaa', '--rebuild-image')

    def test_image_without_label_stops(self):
        self.assert_stops(self.world(label=None), 'does not say which commit', '--rebuild-image')

    def test_dirty_tree_stops(self):
        self.assert_stops(self.world(dirty=True), 'uncommitted changes')

    def test_rebuild_option_builds_with_the_commit_then_passes(self):
        self.cfg['rebuild_image'] = True
        w = self.world(label='b' * 40)
        code, text = run_command(self.cfg, w)
        self.assertEqual((code, w.rebuilt), (0, [COMMIT]), text)

    def test_rebuild_option_does_not_build_for_a_dirty_tree(self):
        self.cfg['rebuild_image'] = True
        w = self.world(label='b' * 40, dirty=True)
        self.assert_stops(w, 'uncommitted changes')
        self.assertEqual(w.rebuilt, [])

    def test_key_file_missing_stops_a_check(self):
        os.remove(os.path.join(self.td, 'indexers.json'))
        self.assert_stops(self.world(), 'key file', 'missing')

    def test_key_file_sentence_says_how_to_fix_it_in_plain_words(self):
        os.chmod(os.path.join(self.td, 'indexers.json'), 0o644)
        _code, text = run_command(self.cfg, self.world())
        path = os.path.join(self.td, 'indexers.json')
        self.assertIn(f'make the key file readable only by you (run: chmod 600 {path})', text)

    def test_the_indexer_stand_in_is_explained_once_by_that_name(self):
        td = make_copies(self, url=lambda s: 'https://real.example/api?x=1')
        self.cfg = make_cfg(td)
        _code, text = run_command(self.cfg, self.world())
        self.assertIn('indexer stand-in (the local program that replays recorded indexer answers', text)
        self.assertEqual(text.count('local program that replays'), 1)
        self.assertNotIn('the stand-in', text.replace('the indexer stand-in', ''))

    def test_key_file_readable_by_others_stops_a_check(self):
        os.chmod(os.path.join(self.td, 'indexers.json'), 0o644)
        self.assert_stops(self.world(), 'key file', 'only by you', 'chmod 600')

    def test_key_file_with_other_indexers_stops_a_check(self):
        td = make_copies(self, key_slugs=('ninjacentral', 'althub'))
        self.cfg = make_cfg(td)
        self.assert_stops(self.world(), 'althub', 'drunkenslug')

    def test_key_file_extra_per_indexer_setting_is_tolerated(self):
        with open(os.path.join(self.td, 'indexers.json'), 'w') as f:
            json.dump({'indexers': {'ninjacentral': {'url': 'u', 'apikey': SECRET},
                                    'drunkenslug': {'url': 'u', 'apikey': SECRET, 'drop_params': ['o']}}}, f)
        os.chmod(os.path.join(self.td, 'indexers.json'), 0o600)
        code, text = run_command(self.cfg, self.world())
        self.assertEqual(code, 0, text)

    def test_altmounts_indexers_are_ignored_switched_off(self):
        # #302: KaijuFlow searches and AltMount only streams, so its test copy has every indexer off, pointing anywhere
        self.cfg = make_cfg(make_copies(self, altkf_off=('ninjacentral', 'drunkenslug'),
                                        altkf_url=lambda s: 'https://api.real-indexer.example/api?apikey=' + SECRET))
        code, text = run_command(self.cfg, self.world())
        self.assertEqual(code, 0, text)
        self.assertNotIn(SECRET, text)

    def test_altmounts_indexers_are_ignored_switched_on_too(self):
        self.cfg = make_cfg(make_copies(self, altkf_off=('drunkenslug',), altkf_url=lambda s: 'https://elsewhere.example/api'))
        code, text = run_command(self.cfg, self.world())
        self.assertEqual(code, 0, text)

    def test_the_key_file_and_kaijuflow_must_agree_on_the_switched_on_indexers(self):
        self.cfg = make_cfg(make_copies(self, enabled=('ninjacentral',), disabled=('drunkenslug', 'althub'),
                                        key_slugs=('ninjacentral', 'drunkenslug')))
        self.assert_stops(self.world(), 'Codename: Kaiju', 'switches on ninjacentral', 'drunkenslug')

    def test_an_indexer_switched_off_in_both_the_key_file_and_kaijuflow_passes(self):
        td = make_copies(self, enabled=('ninjacentral',), disabled=('drunkenslug', 'althub'))
        path = os.path.join(td, 'indexers.json')
        with open(path, 'w') as f:
            json.dump({'indexers': {'ninjacentral': {'url': 'u', 'apikey': SECRET},
                                    'drunkenslug': {'url': 'u', 'apikey': SECRET, 'enabled': False}}}, f)
        os.chmod(path, 0o600)
        self.cfg = make_cfg(td)
        code, text = run_command(self.cfg, self.world())
        self.assertEqual(code, 0, text)

    def test_indexer_address_must_be_the_standins(self):
        td = make_copies(self, url=lambda s: 'https://api.real-indexer.example/api' if s == 'ninjacentral' else
                         'http://host.docker.internal:1340/%s/api' % s)
        self.cfg = make_cfg(td)
        code, text = run_command(self.cfg, self.world())
        self.assertEqual(code, 1)
        self.assertIn('NinjaCentral', text)
        self.assertIn('not the indexer stand-in', text)
        self.assertNotIn('real-indexer.example/api?', text)
        self.assertNotIn(SECRET, text)

    def test_an_address_with_a_key_in_it_is_never_printed(self):
        td = make_copies(self, url=lambda s: 'https://real.example/api?apikey=' + SECRET)
        self.cfg = make_cfg(td)
        code, text = run_command(self.cfg, self.world())
        self.assertEqual(code, 1)
        self.assertNotIn(SECRET, text)

    def test_caps_over_the_provider_limit_stop(self):
        td = make_copies(self, caps=(101, 25))
        self.cfg = make_cfg(td)
        self.assert_stops(self.world(), '101', 'limit of 100')

    def test_caps_exactly_at_the_limit_pass(self):
        td = make_copies(self, caps=(100, 88))
        self.cfg = make_cfg(td)
        code, text = run_command(self.cfg, self.world())
        self.assertEqual(code, 0, text)

    def test_limit_is_settable(self):
        self.cfg['limit'] = 30
        self.assert_stops(self.world(), '100', 'limit of 30')

    def test_port_in_use_stops(self):
        self.assert_stops(self.world(free=False), 'port 1340', 'in use')

    def _set_pace_and_limits(self, slug, pace_s=None, rate_limits=None, enabled=True):
        kp = os.path.join(self.td, 'indexers.json')
        with open(kp) as f:
            keys = json.load(f)
        entry = keys['indexers'][slug]
        entry['enabled'] = enabled
        if pace_s is None:
            entry.pop('pace_s', None)
        else:
            entry['pace_s'] = pace_s
        with open(kp, 'w') as f:
            json.dump(keys, f)
        os.chmod(kp, 0o600)
        kf_path = os.path.join(self.td, 'config', 'config.json')
        with open(kf_path) as f:
            kf = json.load(f)
        for ix in kf['indexers']:
            if ix['url'].endswith('/%s/api' % slug):
                ix['enabled'] = enabled
                if rate_limits is None:
                    ix.pop('rateLimits', None)
                else:
                    ix['rateLimits'] = rate_limits
        with open(kf_path, 'w') as f:
            json.dump(kf, f)

    def test_standin_pace_and_app_pacing_limits_together_stop_a_check(self):
        for limits, label in (({'burst': 5}, 'burst 5'),
                              ({'perMinute': 20}, 'requests per minute 20'),
                              ({'maxConcurrent': 2}, 'most at once 2'),
                              ({'burst': 5, 'perMinute': 20, 'maxConcurrent': 2}, 'burst 5, requests per minute 20, most at once 2')):
            with self.subTest(limits):
                self._set_pace_and_limits('drunkenslug', pace_s=4, rate_limits=limits)
                self.assert_stops(self.world(), 'drunkenslug', '4 s', label,
                                  'python3 -I tools/brain/testbed.py indexer pace drunkenslug 0', "Indexers page")

    def test_standin_pace_with_only_non_pacing_limits_or_disabled_indexer_passes(self):
        self._set_pace_and_limits('drunkenslug', pace_s=4,
                                  rate_limits={'cooldownMinutes': 30, 'searchesPerDay': 1000, 'grabsPerDay': 100, 'ambushGrabs': 3})
        code, text = run_command(self.cfg, self.world())
        self.assertEqual(code, 0, text)

        self._set_pace_and_limits('drunkenslug', pace_s=None, rate_limits={'burst': 5, 'perMinute': 20, 'maxConcurrent': 2})
        code, text = run_command(self.cfg, self.world())
        self.assertEqual(code, 0, text)

        self._set_pace_and_limits('drunkenslug', pace_s=4, rate_limits={'perMinute': 20}, enabled=False)
        code, text = run_command(self.cfg, self.world())
        self.assertEqual(code, 0, text)

    def test_problems_come_back_as_a_list(self):
        self.assertEqual(brainrun.preflight(self.cfg, self.world()), [])
        self.assertEqual(len(brainrun.preflight(self.cfg, self.world(free=False))), 1)

    # ---- the sort and filter settings of each copy against the expected settings file (ticket #109)
    def test_a_copy_whose_size_cap_differs_from_the_expected_file_stops(self):
        self.cfg = make_cfg(make_copies(self, kf_rules=rules(films=9000)))
        self.assert_stops(self.world(), 'Codename: Kaiju has movieFilters.maxFileSize set to 9000',
                          'the expected settings file', 'says 3000')

    def test_every_differing_setting_gets_its_own_sentence_and_the_fix_is_explained_once(self):
        theirs = rules(films=9000, episodes=50)
        theirs['tvFilters']['rules']['rankedRegexPatterns'][0]['mode'] = 'rank'
        self.cfg = make_cfg(make_copies(self, kf_rules=theirs))
        code, text = run_command(self.cfg, self.world())
        self.assertEqual(code, 1, text)
        self.assertEqual(text.splitlines(), [
            'Codename: Kaiju has movieFilters.maxFileSize set to 9000, but the expected settings file '
            f"({self.cfg['expected_settings']}) says 3000: change the test copy's config (python3 -I tools/brain/testbed.py apply "
            "kaijuflow writes the file's settings into it; --fix runs it), or the file if the copy's value is the intended one.",
            'Codename: Kaiju has tvFilters.maxFileSize set to 50, but the expected settings file says 1000.',
            'Codename: Kaiju has tvFilters.rules.rankedRegexPatterns[No disc images].mode set to "rank", '
            'but the expected settings file says "drop".'])

    def test_a_copy_without_any_sort_and_filter_rules_stops_with_one_sentence_per_missing_section(self):
        # the state found in the retro of the 2026-11-13 baseline: the copies had no filters, movieFilters or tvFilters
        self.cfg = make_cfg(make_copies(self, kf_rules={}))
        code, text = run_command(self.cfg, self.world())
        self.assertEqual(code, 1, text)
        self.assertEqual([line.split(', but')[0] for line in text.splitlines()],
                         ['Codename: Kaiju has no movieFilters setting', 'Codename: Kaiju has no tvFilters setting'])
        self.assertTrue(text.splitlines()[1].endswith(', but the expected settings file has one.'), text)

    def test_a_missing_rule_and_a_rule_of_the_copys_own_get_one_sentence_each(self):
        theirs = rules()
        theirs['movieFilters']['rules']['rankedRegexPatterns'] = [dict(theirs['movieFilters']['rules']['rankedRegexPatterns'][0], name='Mine')]
        theirs['tvFilters']['minFileSize'] = 5
        del theirs['tvFilters']['enabledSorts']['language']
        self.cfg = make_cfg(make_copies(self, kf_rules=theirs))
        code, text = run_command(self.cfg, self.world())
        self.assertEqual(code, 1, text)
        self.assertEqual([line.split(': change')[0].replace(f" ({self.cfg['expected_settings']})", '').rstrip('.') for line in text.splitlines()], [
            'Codename: Kaiju has no movieFilters.rules.rankedRegexPatterns[No disc images] setting, but the expected settings file has one',
            'Codename: Kaiju has a movieFilters.rules.rankedRegexPatterns[Mine] setting that the expected settings file does not have',
            'Codename: Kaiju has no tvFilters.enabledSorts.language setting, but the expected settings file has one',
            'Codename: Kaiju has a tvFilters.minFileSize setting that the expected settings file does not have'])

    def test_an_expected_settings_file_that_cannot_be_used_stops_with_one_sentence(self):
        write_expected(self.td, entries=[{'copies': ['kaijuflow', 'live'], 'settings': rules()}])
        self.assert_stops(self.world(), 'The expected settings file cannot be used (expected-settings.json, entry 1: '
                          '"live" is not a test copy (kaijuflow, altmount-kf)): fix the file.')
        os.remove(self.cfg['expected_settings'])
        self.assert_stops(self.world(), 'The expected settings file cannot be used (expected-settings.json cannot be read: '
                          'FileNotFoundError): fix the file.')

    def test_an_order_that_differs_is_one_setting_and_one_sentence(self):
        theirs = rules()
        theirs['movieFilters']['sortOrder'] = ['quality', 'language', 'size']  # two entries swapped
        theirs['tvFilters']['sortOrder'] = ['quality', 'size']  # one entry short
        self.cfg = make_cfg(make_copies(self, kf_rules=theirs))
        code, text = run_command(self.cfg, self.world())
        self.assertEqual(code, 1, text)
        self.assertEqual([line.split(': change')[0].replace(f" ({self.cfg['expected_settings']})", '').rstrip('.') for line in text.splitlines()], [
            'Codename: Kaiju has movieFilters.sortOrder entry 2 set to "language", but the expected settings file says "size" '
            '(the first entry that differs)',
            'Codename: Kaiju has no tvFilters.sortOrder entry 3, but the expected settings file says "language"'])


class SettingDifferencesTest(unittest.TestCase):
    """Ticket #109: the comparison with the expected settings on its own, plain data in and sentences out."""

    EXPECTED = [{'copies': ['kaijuflow'], 'settings': {'movieFilters': {'maxFileSize': 30, 'sortOrder': ['a', 'b'], 'none': []}}},
                {'copies': ['altmount-kf'], 'settings': {'import.max_processor_workers': '2'}}]

    def settings(self, **changes):
        """What the settings reader gives for copies that match EXPECTED, then changed: settings(kaijuflow={name: value})."""
        rules_ = {'movieFilters.maxFileSize': 30, 'movieFilters.sortOrder[0]': 'a', 'movieFilters.sortOrder[1]': 'b',
                  'movieFilters.none': '[]', 'cacheTTL': 9000, 'healthChecks.maxTotalConnections': 12}
        got = {'kaijuflow': dict(rules_), 'altmount-kf': {'import.max_processor_workers': '2', 'streaming.max_prefetch': '3'}}
        for side, change in changes.items():
            got[side.replace('_', '-')].update(change)
        return got

    def test_copies_that_match_give_no_sentence(self):
        self.assertEqual(brainrun.setting_differences(self.EXPECTED, self.settings()), [])

    def test_only_the_named_settings_of_the_named_copies_are_compared(self):
        got = self.settings(kaijuflow={'cacheTTL': 1, 'tvFilters.maxFileSize': 5}, altmount_kf={'streaming.max_prefetch': '9'})
        self.assertEqual(brainrun.setting_differences(self.EXPECTED, got), [])

    def test_a_setting_can_be_named_by_its_dotted_name_for_any_copy(self):
        got = self.settings(altmount_kf={'import.max_processor_workers': '4'})
        self.assertEqual(brainrun.setting_differences(self.EXPECTED, got, 'F'), [
            "Codename: Kaiju's AltMount has import.max_processor_workers set to \"4\", but the expected settings file (F) says \"2\": "
            "change the test copy's config, or the file if the copy's value is the intended one."])

    def test_an_entry_too_many_in_an_order_and_an_order_that_should_be_empty(self):
        got = self.settings(kaijuflow={'movieFilters.sortOrder[2]': 'c', 'movieFilters.none[0]': 'x'})
        del got['kaijuflow']['movieFilters.none']  # the reader writes an empty list as '[]', a filled one entry by entry
        self.assertEqual(brainrun.setting_differences(self.EXPECTED, got)[1:], [
            'Codename: Kaiju has movieFilters.none entry 1 set to "x", but the expected settings file has no entry 1.'])
        self.assertIn('Codename: Kaiju has movieFilters.sortOrder entry 3 set to "c", but the expected settings file '
                      'has no entry 3: change', brainrun.setting_differences(self.EXPECTED, got)[0])

    def test_a_copy_whose_config_cannot_be_read_is_left_to_the_checks_that_say_so(self):
        got = self.settings()
        got['kaijuflow'] = {'(file missing)': 'config/config.json'}  # what the settings reader gives for a missing config
        self.assertEqual(brainrun.setting_differences(self.EXPECTED, got), [])


class ExpectedSettingsFileTest(unittest.TestCase):
    """Ticket #109: the expected settings file itself, the committed one and one that cannot be used."""

    def load(self, content):
        path = os.path.join(tempdir(self), 'expected-settings.json')
        with open(path, 'w') as f:
            f.write(content if isinstance(content, str) else json.dumps(content))
        return brainrun.load_expected_settings(path)

    def refused(self, content):
        with self.assertRaises(ValueError) as caught:
            self.load(content)
        return str(caught.exception)

    def test_a_usable_file_gives_its_entries(self):
        entries = [{'copies': ['kaijuflow'], 'settings': rules()}]
        self.assertEqual(self.load({'about': 'x', 'expected': entries}), entries)

    def test_a_file_that_cannot_be_used_says_why_in_plain_words(self):
        self.assertEqual(self.refused('{not json'), 'expected-settings.json cannot be read: JSONDecodeError')
        self.assertEqual(self.refused({'copies': []}), 'expected-settings.json cannot be read: it has no "expected" list')
        self.assertEqual(self.refused({'expected': [{'copies': ['kaijuflow', 'live'], 'settings': {'a': 1}}]}),
                         'expected-settings.json, entry 1: "live" is not a test copy (kaijuflow, altmount-kf)')
        self.assertEqual(self.refused({'expected': [{'copies': ['uu'], 'settings': {'a': 1}}]}),  # a stopped copy of before #185
                         'expected-settings.json, entry 1: "uu" is not a test copy (kaijuflow, altmount-kf)')
        self.assertEqual(self.refused({'expected': [{'copies': ['kaijuflow'], 'settings': {'a': 1}},
                                                    {'copies': ['kaijuflow'], 'settings': {}}]}),
                         'expected-settings.json, entry 2: it names no settings')
        self.assertEqual(self.refused({'expected': [{'copies': [], 'settings': {'a': 1}}]}),
                         'expected-settings.json, entry 1: it names no copies')
        with self.assertRaises(ValueError) as caught:
            brainrun.load_expected_settings(os.path.join(tempdir(self), 'none.json'))
        self.assertEqual(str(caught.exception), 'none.json cannot be read: FileNotFoundError')

    def test_a_key_a_login_or_a_password_is_refused_and_not_repeated(self):
        why = self.refused({'expected': [{'copies': ['kaijuflow'], 'settings': {
            'movieFilters': {'maxFileSize': 1}, 'healthChecks': {'providers': [{'name': 'p', 'password': SECRET}]}}}]})
        self.assertEqual(why, 'expected-settings.json, entry 1: healthChecks.providers[p].password is a key, a login or a password, '
                              'which does not belong in this file')
        self.assertIn('altmountApiKey', self.refused({'expected': [{'copies': ['kaijuflow'], 'settings': {'altmountApiKey': SECRET}}]}))
        self.assertNotIn(SECRET, why)

    # ---- the committed file: a Biome's answers (#1363, in place of the Results settings of #336)

    def committed(self):
        entries = brainrun.load_expected_settings()
        # the one setup (#187); the third entry is the dev switch (#280), the fourth Detailed log (#1127), the fifth
        # DrunkenSlug as the backup (#448), the sixth the plan the Distributor keeps to (#1006)
        self.assertEqual([e['copies'] for e in entries], [['kaijuflow']] * 6)
        return entries[0]['settings']

    def test_the_committed_file_makes_drunkenslug_the_backup(self):
        # owner's pick, 2026-12-02 (#448): #369's full check runs with DrunkenSlug as the backup indexer
        self.assertEqual(brainrun.load_expected_settings()[4]['settings'], {'indexers[DrunkenSlug].backup': True})

    def test_the_committed_file_holds_the_plan_the_distributor_keeps_to(self):
        self.assertEqual(brainrun.load_expected_settings()[5]['settings'],
                         {'healthChecks.providers[*].connections': brainrun.testbed.PROVIDER_LIMIT})

    def test_the_committed_file_holds_kaijuflows_head_start_on(self):
        entry = brainrun.load_expected_settings()[1]  # #185: a Regeneration counts as played, so KaijuFlow plays as at home
        self.assertEqual((entry['copies'], entry['settings']), (['kaijuflow'], {
            'play.whenToResolve': 'on-results',  # the Head start (#206, "On Search"); the attempts cap is gone (#228)
            # The Play entry has no switch, and the Sources checked at once and the wait times are env only: KaijuFlow
            # drops them from a config (#332). No search method: Kaiju Search has nothing to set (#285).
        }))

    def test_the_committed_file_holds_the_dev_switch_on_in_kaijuflows_test_copy(self):
        entry = brainrun.load_expected_settings()[2]  # #280: the test copies record what a release does not
        self.assertEqual((entry['copies'], entry['settings']), (['kaijuflow'], {'devDiagnostics': True}))

    def test_the_committed_file_holds_detailed_log_on_in_kaijuflows_test_copy(self):
        entry = brainrun.load_expected_settings()[3]  # #1127: without it the log names no title or release
        self.assertEqual((entry['copies'], entry['settings']), (['kaijuflow'], {'detailedLog': True}))

    def test_a_kaijuflow_copy_without_the_dev_switch_on_stops_with_one_sentence(self):
        td = make_copies(self)
        path = os.path.join(td, 'config', 'config.json')
        with open(path) as f:
            config = json.load(f)
        del config['devDiagnostics']
        with open(path, 'w') as f:
            json.dump(config, f)
        cfg = make_cfg(td)
        write_expected(td, [{'copies': ['kaijuflow'], 'settings': {'devDiagnostics': True}}])
        code, text = run_command(cfg, FakeWorld(cfg, allowance=PLENTY))
        self.assertEqual(code, 1, text)
        self.assertIn('Codename: Kaiju has no devDiagnostics setting, but the expected settings file', text)

    def test_a_kaijuflow_copy_with_its_head_start_off_stops_with_one_sentence(self):
        td = make_copies(self, kf_head_start=False)
        cfg = make_cfg(td)  # then the file of the fixture folder gets the Head start entry too
        write_expected(td, [{'copies': ['kaijuflow'], 'settings': rules()},
                            {'copies': ['kaijuflow'], 'settings': {'play.whenToResolve': 'on-results'}}])
        code, text = run_command(cfg, FakeWorld(cfg, allowance=PLENTY))
        self.assertEqual(code, 1, text)
        self.assertEqual([x.split(': change')[0] for x in text.splitlines() if x.strip()], [
            f"Codename: Kaiju has play.whenToResolve set to \"on-tile-selection\", but the expected settings file ({cfg['expected_settings']}) says \"on-results\""])
        cfg = make_cfg(make_copies(self), expected_settings=cfg['expected_settings'])  # the fixture copy as expected: on
        self.assertEqual(run_command(cfg, FakeWorld(cfg, allowance=PLENTY))[0], 0)

    def test_the_committed_file_holds_a_biomes_answers_and_none_of_the_three_old_settings(self):
        # #1363: the default Biome is set up in a test copy, so its lists go by the answers, never by the old three
        self.assertEqual(list(self.committed()), ['filters.picks'])
        expected = json.dumps([e['settings'] for e in brainrun.load_expected_settings()])
        for gone in ('sortOrder', 'enabledPriorities', 'maxStreamsPerResolution', 'movieFilters', 'tvFilters', 'maxFileSize'):
            self.assertNotIn(gone, expected)

    def test_the_committed_answers_are_a_full_set_the_app_takes(self):
        # the app reads a set with something wrong in it as a Biome that is not set up (src/config/deviceProfiles.ts)
        script = ("import { picksProblem } from './src/biome/picks.ts'; let s = ''; for await (const c of process.stdin) s += c; "
                  'console.log(JSON.stringify(JSON.parse(s).map(picksProblem)));')
        picks = self.committed()['filters.picks']
        r = subprocess.run(['node', '--import', 'tsx', '--input-type=module', '-e', script], cwd=brainrun.REPO, capture_output=True, text=True,
                           input=json.dumps([picks, {**picks, 'languages': []}]), timeout=120, check=False)
        self.assertEqual(r.returncode, 0, r.stderr[-600:])
        self.assertEqual(json.loads(r.stdout), [None, 'Language: pick at least one.'])

    def test_a_copy_whose_answers_differ_is_refused_and_the_old_three_beside_them_are_not_looked_at(self):
        old = {'sortOrder': ['size', 'quality', 'videoTag', 'visualTag', 'audioTag'], 'enabledPriorities': {'resolution': {'720p': False}}}
        picks = self.committed()['filters.picks']

        def sentences(filters):
            cfg = make_cfg(make_copies(self, kf_rules={'filters': filters}, backups=('drunkenslug',)), expected_settings=None)
            code, text = run_command(cfg, FakeWorld(cfg, allowance=PLENTY))
            return code, [line.split(': change')[0].replace(' (tools/brain/expected-settings.json)', '').rstrip('.') for line in text.splitlines()]
        self.assertEqual(sentences({**old, 'picks': picks})[0], 0)
        self.assertEqual(sentences(old), (1, ['Codename: Kaiju has no filters.picks setting, but the expected settings file has one']))
        self.assertEqual(sentences({**old, 'picks': {**picks, 'holdOn': 'color', 'service': [['nf']], 'sharpness': [['4k', '1080p'], ['720p']]}}), (1, [
            'Codename: Kaiju has filters.picks.sharpness entry 1 set to ["4k", "1080p"], but the expected settings file says ["4k"] '
            '(the first entry that differs)',
            'Codename: Kaiju has filters.picks.service entry 1 set to ["nf"], but the expected settings file has no entry 1',
            'Codename: Kaiju has filters.picks.holdOn set to "color", but the expected settings file says "sharpness"']))

    def test_the_committed_file_holds_no_host_address_login_or_key(self):
        with open(brainrun.EXPECTED_SETTINGS_FILE) as f:
            text = f.read()
        for pattern in (r'://', r'@', r'\b\d{1,3}(\.\d{1,3}){3}\b', r'(?i)"[^"]*(host|url|address|server|user|login|pass|key|token|secret)[^"]*"\s*:'):
            self.assertIsNone(re.search(pattern, text), pattern)

    def test_the_committed_file_is_the_one_the_preflight_uses_unless_another_is_named(self):
        cfg = make_cfg(make_copies(self, kf_rules={'filters': {'picks': self.committed()['filters.picks']}}, backups=('drunkenslug',)), expected_settings=None)
        code, text = run_command(cfg, FakeWorld(cfg, allowance=PLENTY))
        self.assertEqual(code, 0, text)
        cfg = make_cfg(make_copies(self, kf_rules={}), expected_settings=None)
        code, text = run_command(cfg, FakeWorld(cfg, allowance=PLENTY))
        self.assertEqual(code, 1, text)
        self.assertIn('Codename: Kaiju has no filters.picks setting, but the expected settings file (tools/brain/expected-settings.json) has one', text)

class DocsOnlyCommitTest(unittest.TestCase):
    """Ticket #113: the image is compared with the code that goes into it, asked of the real git in a small repository."""

    def setUp(self):
        self.cfg = make_cfg(make_copies(self))
        self.repo, self.built_from = make_repo(self)

    def world(self):
        return RepoWorld(self.cfg, self.repo, label=self.built_from)

    def test_a_commit_that_touches_only_docs_or_a_markdown_file_needs_no_rebuild(self):
        commit(self.repo, {'docs/note.md': 'two', 'README.md': 'two'})
        w = self.world()
        code, text = run_command(self.cfg, w)
        self.assertEqual(code, 0, text)
        self.assertIn('Setup is right', text)
        self.assertEqual(w.rebuilt, [])

    def test_a_commit_that_touches_src_stops_and_asks_for_a_rebuild(self):
        head = commit(self.repo, {'src/server.ts': 'two'})
        code, text = run_command(self.cfg, self.world())
        self.assertEqual(code, 1, text)
        self.assertIn(f'built from commit {self.built_from[:7]}', text)
        self.assertIn(f'the code that goes into the image has changed since then (the repository is at {head[:7]})', text)
        self.assertIn('--rebuild-image', text)
        self.assertEqual(len(text.strip().splitlines()), 1, text)

    def test_the_rebuild_option_leaves_an_image_alone_that_still_holds_the_code(self):
        commit(self.repo, {'docs/note.md': 'two'})
        self.cfg['rebuild_image'] = True
        w = self.world()
        code, text = run_command(self.cfg, w)
        self.assertEqual((code, w.rebuilt, w.label), (0, [], self.built_from), text)

    def test_the_rebuild_option_builds_from_the_new_commit_after_a_change_to_src(self):
        head = commit(self.repo, {'src/server.ts': 'two'})
        self.cfg['rebuild_image'] = True
        w = self.world()
        code, text = run_command(self.cfg, w)
        self.assertEqual((code, w.rebuilt, w.label), (0, [head], head), text)

    def test_an_image_from_a_commit_the_repository_does_not_have_stops(self):
        code, text = run_command(self.cfg, RepoWorld(self.cfg, self.repo, label=OLDER))
        self.assertEqual(code, 1, text)
        self.assertIn('built from commit bbbbbbb, which this repository does not have', text)

    def test_a_label_that_is_not_a_commit_id_is_never_handed_to_git(self):
        def run(argv, **kw):
            self.fail('git was asked about ' + argv[-1])

        for label in ('--output=/tmp/x', 'latest', 'HEAD', '', None):
            self.assertIsNone(brainrun.build_inputs_changed(self.repo, label, run=run))


class BuildInputsTest(unittest.TestCase):
    def test_what_counts_as_a_change_to_the_code_in_the_image(self):
        repo, before = make_repo(self)
        cases = [('src/server.ts', True), ('src/deep/new.ts', True), ('ui/src/App.tsx', True), ('ui/package.json', True),
                 ('distributor/cmd/kaiju-distributor/main.go', True), ('distributor/go.mod', True),
                 ('package.json', True), ('package-lock.json', True), ('tsconfig.json', True), ('Dockerfile', True),
                 ('.dockerignore', True), ('.gitattributes', True), ('scripts/docker-entrypoint.sh', True),
                 ('docs/note.md', False), ('README.md', False), ('docs/src/note.md', False), ('tools/brain/brainrun.py', False),
                 ('tests/a.test.ts', False), ('tsconfig.test.json', False), ('scripts/docker-clean.sh', False)]
        for path, expected in cases:
            after = commit(repo, {path: 'changed'})
            self.assertIs(brainrun.build_inputs_changed(repo, before), expected, path)
            before = after

    def test_a_change_that_was_taken_back_leaves_the_image_current(self):
        repo, before = make_repo(self)
        commit(repo, {'src/server.ts': 'two'})
        commit(repo, {'src/server.ts': 'one', 'docs/note.md': 'two'})
        self.assertIs(brainrun.build_inputs_changed(repo, before), False)

    def test_a_removed_source_file_is_a_change(self):
        repo, before = make_repo(self)
        git(repo, 'rm', '-q', 'ui/src/App.tsx')
        git(repo, 'commit', '-q', '-m', 'remove')
        self.assertIs(brainrun.build_inputs_changed(repo, before), True)

    def test_the_build_inputs_are_what_the_dockerfile_copies_into_the_image(self):
        with open(os.path.join(brainrun.REPO, 'Dockerfile')) as f:
            copies = [line.split()[1:-1] for line in f if line.startswith('COPY ') and '--from=' not in line]
        copied = {src.rstrip('*').rstrip('/') for sources in copies for src in sources}
        self.assertIn('src', copied)  # the Dockerfile was read
        inputs = set(brainrun.BUILD_INPUTS)
        not_covered = sorted(c for c in copied if not any(c == i or c.startswith(i + '/') for i in inputs))
        self.assertEqual(not_covered, [], 'the Dockerfile copies these, but BUILD_INPUTS does not name them')
        not_copied = sorted(i for i in inputs - {'Dockerfile', '.dockerignore', '.gitattributes'}
                            if not any(c == i or c.startswith(i + '/') for c in copied))
        self.assertEqual(not_copied, [], 'BUILD_INPUTS names these, but the Dockerfile does not copy them')

    def test_the_image_state_is_decided_from_the_label_the_commit_and_git(self):
        def never(commit):
            self.fail('git is not asked when the commits are the same or there is no label')

        self.assertEqual(brainrun.image_state(None, COMMIT, never), 'missing')
        self.assertEqual(brainrun.image_state(COMMIT, COMMIT, never), 'current')
        self.assertEqual(brainrun.image_state(OLDER, COMMIT, {OLDER: False}.get), 'current')
        self.assertEqual(brainrun.image_state(OLDER, COMMIT, {OLDER: True}.get), 'stale')
        self.assertEqual(brainrun.image_state(OLDER, COMMIT, {}.get), 'unknown')


class BuildImageTest(unittest.TestCase):
    def test_the_image_is_built_from_an_archive_of_the_commit_not_from_the_working_folder(self):
        calls = []

        class Out:
            def close(self):
                calls.append(('closed',))

        class Archive:
            stdout = Out()

            def wait(self):
                calls.append(('waited',))

        def popen(argv, **kw):
            calls.append(('popen', argv, kw))
            return Archive()

        def run(argv, **kw):
            calls.append(('run', argv, kw))

        brainrun.build_image(COMMIT, '/repo', popen=popen, run=run)
        (_, archive_argv, _), (_, build_argv, build_kw) = calls[0], calls[1]
        self.assertEqual(archive_argv, ['git', '-C', '/repo', 'archive', 'HEAD'])
        self.assertEqual(build_argv, ['docker', 'build', '--label', f'kaijuflow.commit={COMMIT}', '-t', 'kaijuflow:test', '-'])
        self.assertIs(build_kw['stdin'], Archive.stdout)  # the archive is the build context
        self.assertNotIn('/repo', build_argv)  # no folder is handed to docker, so nothing untracked can get in


class R:
    """A finished subprocess.run."""
    def __init__(self, out, code=0, err=''):
        self.stdout, self.returncode, self.stderr = out, code, err


MACHINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', '2026-11-20-machine')


def sample(name):
    with open(os.path.join(MACHINE, name)) as f:
        return f.read()


def raises(error, *args):
    """A subprocess.run that raises error(*args), as the real one does when the command is missing, cannot start or hangs."""
    def run(argv, **kw):
        raise error(*args)
    return run


class MachineReadersTest(unittest.TestCase):
    """The readers of the machine's own state (#217), on output captured on Brain (fixtures/2026-11-20-machine/)."""

    def test_the_machines_addresses_are_every_address_ip_shows_on_every_interface(self):
        asked = []
        got = brainrun.read_machine_addresses(run=lambda argv, **kw: asked.append(argv) or R(sample('ip-addr.json')))
        self.assertEqual(asked, [['ip', '-j', 'addr', 'show']])
        for address in ('127.0.0.1', '192.168.4.48', '172.17.0.1', '172.18.0.1', 'fd64:30da:fe2c:1:dd7c:c27:aa34:8c70'):
            self.assertIn(ipaddress.ip_address(address), got)
        self.assertEqual(len(got), 10)

    def test_ip_that_fails_lists_nothing_or_cannot_start_says_how(self):
        for run, how in ((lambda argv, **kw: R('', 1, 'Cannot open netlink socket'), 'ip stopped with exit code 1: "Cannot open netlink socket"'),
                         (lambda argv, **kw: R('not json'), 'printed nothing readable'),
                         (lambda argv, **kw: R('[]'), 'lists no address'),
                         (raises(FileNotFoundError, 2, 'No such file or directory'), 'ip is not installed'),
                         (raises(PermissionError, 13, 'Permission denied'), 'ip could not start: Permission denied'),
                         (raises(subprocess.TimeoutExpired, ['x'], 30), 'ip gave no answer within 30 s')):
            with self.assertRaises(brainrun.LookupFailed) as e:
                brainrun.read_machine_addresses(run=run)
            self.assertIn(how, str(e.exception))

    def test_the_dns_answer_is_the_addresses_dig_gives_after_the_cnames(self):
        asked = []
        got = brainrun.read_dns('news.newshosting.com', '192.168.4.1', run=lambda argv, **kw: asked.append(argv) or R(sample('dig-newshosting.txt')))
        self.assertEqual(sorted(map(str, got)), ['85.12.62.214', '85.12.62.225', '85.12.62.250', '85.12.62.251'])
        self.assertEqual(asked, [['dig', '+short', '+time=3', '+tries=2', 'news.newshosting.com', '@192.168.4.1']])  # as captured

    def test_a_dig_that_reaches_no_server_times_out_or_is_missing_says_how(self):
        unreachable = sample('dig-unreachable.txt')  # captured: dig exits 9 when no server answers
        for run, how in ((lambda argv, **kw: R(unreachable, 9), 'dig stopped with exit code 9: ";; no servers could be reached"'),
                         (raises(subprocess.TimeoutExpired, ['x'], 30), 'dig gave no answer within 30 s'),
                         (raises(FileNotFoundError, 2, 'No such file or directory'), 'dig is not installed')):
            with self.assertRaises(brainrun.LookupFailed) as e:
                brainrun.read_dns('news.newshosting.com', '192.0.2.1', run=run)
            self.assertIn(how, str(e.exception))

    def test_a_name_the_server_does_not_know_is_no_address_not_a_failure(self):
        self.assertEqual(brainrun.read_dns('no-such.example', '192.168.4.1', run=lambda argv, **kw: R('')), [])

    def test_only_host_ip_and_the_altmount_host_are_read_from_the_test_folder(self):
        td = make_copies(self, altmount_url=f'http://kf:{SECRET}@192.0.2.10:8087/api')
        self.assertEqual(brainrun.read_pinned(td), {'HOST_IP': HOST_IP, 'altmount_host': '192.0.2.10', 'altmount_url': 'set'})

    def test_an_altmount_url_that_is_missing_or_names_no_host_is_told_apart(self):
        self.assertEqual(brainrun.read_pinned(make_copies(self, altmount_url=None))['altmount_url'], 'missing')
        pinned = brainrun.read_pinned(make_copies(self, altmount_url=f'{HOST_IP}:8087'))
        self.assertEqual((pinned['altmount_url'], pinned['altmount_host']), ('no host', None))

    def test_host_ip_in_quotes_or_after_export_is_read_and_a_folder_without_env_has_none(self):
        td = make_copies(self)
        for line in ('HOST_IP="192.0.2.10"', "export HOST_IP='192.0.2.10'", '  HOST_IP = 192.0.2.10'):
            with open(os.path.join(td, '.env'), 'w') as f:
                f.write(f'# the LAN address\nJWT_SECRET={SECRET}\n{line}\n')
            self.assertEqual(brainrun.read_pinned(td)['HOST_IP'], HOST_IP, line)
        os.remove(os.path.join(td, '.env'))
        self.assertIsNone(brainrun.read_pinned(td)['HOST_IP'])


class MachineWiringTest(unittest.TestCase):
    """The preflight through RealIO's own readers of the machine (#217): only os.getloadavg and subprocess.run are stubbed,
    answering with the samples captured on Brain."""

    class World(FakeWorld):
        load_average = brainrun.RealIO.load_average
        machine_addresses = brainrun.RealIO.machine_addresses
        dns_answer = brainrun.RealIO.dns_answer

    def setUp(self):
        self.td = make_copies(self, host_ip='192.168.4.48', altmount_url='http://192.168.4.48:8087')
        self.cfg = make_cfg(self.td)
        self.asked = []

    def run_(self, argv, **kw):
        self.asked.append(argv[0])
        return {'ip': R(sample('ip-addr.json')), 'dig': R(sample('dig-newshosting.txt'))}[argv[0]]

    def preflight(self, load):
        with mock.patch.object(subprocess, 'run', self.run_), mock.patch.object(os, 'getloadavg', lambda: (load, 0.2, 0.1)):
            return run_command(self.cfg, self.World(self.cfg, allowance=PLENTY))

    def test_a_full_check_reads_the_load_the_addresses_and_the_dns_from_the_machine(self):
        self.cfg['full_check'] = True
        code, text = self.preflight(0.31)
        self.assertEqual(code, 0, text)
        self.assertEqual(self.asked, ['ip', 'dig'])
        code, text = self.preflight(1.52)
        self.assertEqual(code, 0, text)
        self.assertIn('load average 1.52', text)


POWER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', '2026-11-24-power')


def power_tree(case, mains_online='1', mains=True):
    """A copy of the power supplies captured on Brain (plugged in) in a temporary folder: with the AC adapter's `online` set
    to `mains_online`, or without the adapter (a desktop's tree) when `mains` is false."""
    root = os.path.join(tempdir(case), 'power_supply')
    shutil.copytree(os.path.join(POWER, 'power_supply'), root)
    if not mains:
        shutil.rmtree(os.path.join(root, 'AC'))
    else:
        with open(os.path.join(root, 'AC', 'online'), 'w') as f:
            f.write(mains_online + '\n')
    return root


class PowerReadersTest(unittest.TestCase):
    """The readers of the machine's power and CPU policy (#262), on the /sys files captured on Brain (fixtures/2026-11-24-power/)."""

    def test_plugged_in_is_ac(self):
        self.assertEqual(brainrun.read_power(os.path.join(POWER, 'power_supply')), 'ac')

    def test_a_mains_supply_that_is_not_online_is_battery(self):
        self.assertEqual(brainrun.read_power(power_tree(self, mains_online='0')), 'battery')

    def test_a_mains_supply_whose_online_cannot_be_read_is_battery(self):
        root = power_tree(self)
        os.remove(os.path.join(root, 'AC', 'online'))
        self.assertEqual(brainrun.read_power(root), 'battery')

    def test_an_online_usb_supply_is_not_mains(self):
        self.assertEqual(brainrun.read_power(power_tree(self, mains_online='0')), 'battery')  # the captured USB-C port is online

    def test_a_machine_without_a_mains_supply_or_any_supply_is_ac(self):
        self.assertEqual(brainrun.read_power(power_tree(self, mains=False)), 'ac')
        self.assertEqual(brainrun.read_power(os.path.join(tempdir(self), 'no-such-folder')), 'ac')

    def test_the_cpu_policy_is_the_governor_and_the_energy_preference(self):
        self.assertEqual(brainrun.read_cpu_policy(os.path.join(POWER, 'cpufreq')),
                         {'governor': 'powersave', 'energy_preference': 'performance'})

    def test_a_cpu_policy_file_that_cannot_be_read_is_left_out(self):
        root = os.path.join(tempdir(self), 'cpufreq')
        shutil.copytree(os.path.join(POWER, 'cpufreq'), root)
        os.remove(os.path.join(root, 'energy_performance_preference'))
        self.assertEqual(brainrun.read_cpu_policy(root), {'governor': 'powersave'})
        self.assertEqual(brainrun.read_cpu_policy(os.path.join(tempdir(self), 'none')), {})

    def test_the_cpu_probe_does_the_same_work_every_time_and_says_how_long_it_took(self):
        ticks, done = iter([10.0, 10.8126, 20.0, 21.2]), []
        probe = lambda: brainrun.cpu_probe_ms(clock=lambda: next(ticks), work=done.append)  # noqa: E731
        self.assertEqual((probe(), probe()), (813, 1200))
        self.assertEqual(done, [brainrun.PROBE_ROUNDS] * 2)
        self.assertEqual(brainrun.probe_work(1000), brainrun.probe_work(1000))


class PowerWiringTest(unittest.TestCase):
    """The preflight through RealIO's own readers of the power supply, the CPU policy and the CPU probe (#262), on fake /sys
    trees made from the files captured on Brain; the probe's work is cut short so the test takes no second."""

    class World(FakeWorld):
        power = brainrun.RealIO.power
        cpu_policy = brainrun.RealIO.cpu_policy
        cpu_probe_ms = brainrun.RealIO.cpu_probe_ms

    def setUp(self):
        self.td = make_copies(self)
        self.cfg = make_cfg(self.td)

    def preflight(self, supplies, seen=None):
        with mock.patch.object(brainrun, 'POWER_SUPPLY_ROOT', supplies), \
                mock.patch.object(brainrun, 'CPUFREQ_ROOT', os.path.join(POWER, 'cpufreq')), \
                mock.patch.object(brainrun, 'PROBE_ROUNDS', 1000):
            return brainrun.preflight(self.cfg, self.World(self.cfg, allowance=PLENTY), seen)

    def test_on_battery_a_check_stops(self):
        problems = self.preflight(power_tree(self, mains_online='0'))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn('The machine runs on battery', problems[0])

    def test_plugged_in_or_without_a_mains_supply_a_check_passes_and_keeps_the_machine(self):
        for supplies in (os.path.join(POWER, 'power_supply'), power_tree(self, mains=False)):
            seen = {}
            self.assertEqual(self.preflight(supplies, seen), [])
            machine = seen['machine']
            self.assertEqual({k: v for k, v in machine.items() if k != 'cpu_probe_ms'},
                             {'power': 'ac', 'governor': 'powersave', 'energy_preference': 'performance'})
            self.assertIsInstance(machine['cpu_probe_ms'], int)


if __name__ == '__main__':
    unittest.main()
