"""Tests for the settings reader and the settings table command in testbed.py (spec #72, ticket #74).

Fixture test copies in a temporary folder with planted secrets; nothing real is read.
    python3 -I -m unittest discover -s tools/brain -p 'test_*.py'
"""
import contextlib
import io
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
import unittest.mock

import brainrun
import testbed

SECRET = 'PLANTED-SECRET-9f3'
NAMES = {'ninjacentral': 'NinjaCentral', 'drunkenslug': 'DrunkenSlug', 'althub': 'altHUB'}
HOST_IP = '192.0.2.10'  # the fixture machine's LAN address (a documentation address)
SHORT = {'ninjacentral': 'ninja', 'drunkenslug': 'drunkenslug', 'althub': 'althub'}


def tempdir(case):
    """A temporary folder that is removed when the test is over."""
    d = tempfile.mkdtemp()
    case.addCleanup(shutil.rmtree, d, True)
    return d


def _put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text)


def put_altmount_users(td, users):
    """The AltMount database the reset puts back (templates/altmount/altmount.db) with `users` [(user_id, api_key)]."""
    path = os.path.join(td, 'templates', 'altmount', 'altmount.db')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        os.remove(path)
    db = sqlite3.connect(path)
    with db:
        db.execute('CREATE TABLE users (id INTEGER PRIMARY KEY, user_id TEXT UNIQUE NOT NULL, api_key TEXT)')
        db.executemany('INSERT INTO users (user_id, api_key) VALUES (?, ?)', users)
    db.close()


def put_limits(key_path, entries, reset='rolling-24h'):
    """Writes each indexer's daily limits into its entry of the key file (#302: the limits live there), keeping the
    file private. entries: {slug: (searches a day, downloads a day)}; a slug the file lacks gets an entry of its own."""
    try:
        with open(key_path) as f:
            data = json.load(f)
    except OSError:
        data = {'indexers': {}}
    for slug, (search, down) in entries.items():
        entry = data['indexers'].setdefault(slug, {'url': 'https://real.example/api', 'apikey': SECRET})
        entry.update(search_per_day=search, download_per_day=down, reset=reset)
    _put(key_path, json.dumps(data))
    os.chmod(key_path, 0o600)


def rules(films=3000, episodes=1000):
    """Sample settings for the comparison and apply tests: the sort and filter rules in the shape KaijuFlow kept them
    before #336 (`movieFilters`, `tvFilters`), cut short: an order, switches, a size cap and one named drop rule. The
    shape still exercises everything the comparison does (nested keys, lists in order, list entries by name)."""
    def one(cap):
        return {'sortOrder': ['quality', 'size', 'language'], 'enabledSorts': {'quality': True, 'size': True, 'language': False},
                'enabledPriorities': {'resolution': {}, 'visualTag': {'3D': False}}, 'maxFileSize': cap,
                'rules': {'rankedRegexPatterns': [{'id': 'r-1', 'name': 'No disc images', 'pattern': r'\bBDMV\b|\bBD(25|50)\b',
                                                   'flags': 'i', 'mode': 'drop', 'score': 0, 'enabled': True}]}}
    return {'movieFilters': one(films), 'tvFilters': one(episodes)}


# Regeneration's one saved setting of the committed expected settings file, the Head start on (#206), as an applied copy
# holds it. Regeneration has no switch, and the Play-time check's other settings are env only (#332).
HEAD_START_ON = {'whenToResolve': 'on-results'}


def make_copies(case, base=None, enabled=('ninjacentral', 'drunkenslug'), disabled=('althub',), caps=(100, 25),
                url=lambda slug: 'http://host.docker.internal:1340/%s/api' % slug, key_mode=0o600, key_slugs=None,
                altkf_off=(), backup_host='backup.example', kf_rules=None, kf_head_start=True, host_ip=HOST_IP,
                altmount_url='http://%s:8087' % HOST_IP, altkf_url=None, backups=()):
    """A fake kaijuflow-test folder: KaijuFlow and its AltMount, the one setup (#187), plus the key file. KaijuFlow holds
    the sort and filter rules of rules() unless others are given (kf_rules: what goes into the config; {} for none), and its
    Head start is on (play.whenToResolve, #206) unless kf_head_start is False (Best on a press). caps: the plan KaijuFlow's provider
    names, which the Distributor keeps to (None: it names none), and AltMount's own (#1006: not counted); altkf_off: indexers its AltMount has switched off. host_ip:
    HOST_IP in the folder's .env, beside a secret; altmount_url: KaijuFlow's altmountUrl (None leaves either out);
    backups: the indexers KaijuFlow holds as backups (#448: their Backup switch on)."""
    base = base or tempdir(case)
    td = os.path.join(base, 'kaijuflow-test')
    kf_cap, altkf_cap = caps
    for rel, cap, own in (('config/config.json', kf_cap, kf_rules),):
        _put(os.path.join(td, rel), json.dumps({
            **(rules() if own is None else own),
            'indexers': [{'name': NAMES[s], 'url': url(s), 'apiKey': SECRET, 'enabled': s in enabled, 'maxPages': 3, 'timeout': 15,
                          **({'backup': True} if s in backups else {})}
                         for s in list(enabled) + list(disabled)],
            'healthChecks': {'providers': [{'name': 'p', 'host': 'h', 'username': SECRET, 'password': SECRET,
                                            **({} if cap is None else {'connections': cap})}]},
            'searchConfig': {'seasonPackAdditionalPages': 2, 'seriesPackAdditionalPages': 2},
            'cacheTTL': 9000, 'altmountApiKey': SECRET, 'devDiagnostics': True, 'detailedLog': True,  # the dev switch (#280), Detailed log (#1127)
            'play': HEAD_START_ON if kf_head_start else {'whenToResolve': 'on-tile-selection'},
            **({} if altmount_url is None else {'altmountUrl': altmount_url})}))
    _put(os.path.join(td, '.env'), f'JWT_SECRET={SECRET}\nTEST_DIR={td}\n' + ('' if host_ip is None else f'HOST_IP={host_ip}\n'))
    for side, cap in (('altmount-kf', altkf_cap),):
        lines = ['import:', '    max_processor_workers: 2', '    segment_sample_percentage: 1',
                 'stremio:', '    indexers:', '        newsnab:']
        for s in list(enabled) + list(disabled):
            lines += ['            - id: x_%s' % s, '              name: %s' % SHORT[s], '              url: %s' % (altkf_url or url)(s).replace('/api', ''),
                      '              api_key: ' + SECRET, '              timeout_seconds: 15',
                      '              enabled: %s' % ('true' if s in enabled and s not in altkf_off else 'false')]
        lines += ['providers:', '    - id: provider_1', '      host: news.example', '      username: ' + SECRET, '      password: ' + SECRET,
                  '      max_connections: %d' % cap, '      enabled: true', '      is_backup_provider: false',
                  '    - id: provider_2', '      host: ' + backup_host, '      max_connections: 99', '      enabled: true', '      is_backup_provider: true']
        _put(os.path.join(td, side, 'config/config.yaml'), '\n'.join(lines) + '\n')
    put_altmount_users(td, [('kaijuflow-user', SECRET)])  # KaijuFlow's altmountApiKey is its user's key (#405)
    kp = os.path.join(td, 'indexers.json')
    _put(kp, json.dumps({'indexers': {s: {'url': 'https://real.example/api', 'apikey': SECRET} for s in (key_slugs or enabled)}}))
    os.chmod(kp, key_mode)
    return td


class ReaderTest(unittest.TestCase):
    def test_the_backup_indexers_are_read_and_named_in_the_settings_table(self):
        # #448: a backup indexer (its Backup switch on) is asked only when the others found no sure Source
        rep = testbed.settings_report(make_copies(self, backups=('drunkenslug',)), limit=100)
        self.assertEqual([(r['name'], r['backup']) for r in rep['indexers']['kaijuflow']],
                         [('NinjaCentral', False), ('DrunkenSlug', True), ('altHUB', False)])
        self.assertIn('| Backup indexers (asked only when the others found no sure Source) | DrunkenSlug | - |', testbed.render_settings(rep))
        rep = testbed.settings_report(make_copies(self), limit=100)
        self.assertIn('| Backup indexers (asked only when the others found no sure Source) | - | - |', testbed.render_settings(rep))

    def test_indexers_with_rate_limits_are_read_and_keys_stay_hidden(self):
        td = make_copies(self)
        path = os.path.join(td, 'config', 'config.json')
        with open(path) as f:
            data = json.load(f)
        limits = {'burst': 5, 'perMinute': 20, 'maxConcurrent': 2, 'cooldownMinutes': 30,
                  'searchesPerDay': 1000, 'grabsPerDay': 100, 'ambushGrabs': 3}
        data['indexers'][1]['rateLimits'] = limits
        with open(path, 'w') as f:
            json.dump(data, f)
        rep = testbed.settings_report(td, limit=100)
        by_name = {r['name']: r for r in rep['indexers']['kaijuflow']}
        self.assertEqual(by_name['DrunkenSlug']['rateLimits'], limits)
        self.assertNotIn('rateLimits', by_name['NinjaCentral'])
        self.assertEqual(rep['settings']['kaijuflow']['indexers[DrunkenSlug].rateLimits.perMinute'], 20)
        self.assertEqual(rep['settings']['kaijuflow']['indexers[DrunkenSlug].apiKey'], '***')
        self.assertNotIn(SECRET, json.dumps(rep))
        self.assertNotIn(SECRET, testbed.render_settings(rep))
        self.assertNotIn(SECRET, json.dumps(brainrun.snapshot_settings(td)))

    def test_caps_sum_per_copy_and_no_secret_anywhere(self):
        td = make_copies(self)
        rep = testbed.settings_report(td, limit=100)
        self.assertEqual(rep['caps'], {'kaijuflow': 100, 'altmount-kf': 0})  # one pool, the Distributor's (#1006)
        self.assertEqual(rep['total'], 100)
        self.assertEqual(rep['limit'], 100)
        self.assertNotIn(SECRET, json.dumps(rep))
        self.assertNotIn(SECRET, testbed.render_settings(rep))

    def test_the_cap_is_the_plan_the_distributor_keeps_to_and_its_default_when_unnamed(self):
        self.assertEqual(testbed.settings_report(make_copies(self, caps=(30, 25)), limit=100)['caps']['kaijuflow'], 30)
        rep = testbed.settings_report(make_copies(self, caps=(None, 25)), limit=100)
        self.assertEqual(rep['caps']['kaijuflow'], testbed.DEFAULT_PLAN)
        self.assertEqual(rep['total'], testbed.DEFAULT_PLAN)

    def test_altmount_opens_none_of_its_own(self):
        rep = testbed.settings_report(make_copies(self, backup_host='news.example'), limit=100)
        self.assertEqual(rep['caps']['altmount-kf'], 0)

    def test_enabled_indexers_are_slugs_from_each_copys_own_config(self):
        rep = testbed.settings_report(make_copies(self))
        for side in ('kaijuflow', 'altmount-kf'):
            self.assertEqual(rep['enabled'][side], ['drunkenslug', 'ninjacentral'], side)
        self.assertEqual(set(rep['enabled']), {'kaijuflow', 'altmount-kf'})  # the one setup (#187)

    def test_slug_ignores_api_suffix_and_rejects_other_hosts(self):
        self.assertEqual(testbed.standin_slug('http://host.docker.internal:1340/ninjacentral'), 'ninjacentral')
        self.assertEqual(testbed.standin_slug('http://host.docker.internal:1340/ninjacentral/api'), 'ninjacentral')
        self.assertEqual(testbed.standin_slug('http://host.docker.internal:1340/ninjacentral/api/'), 'ninjacentral')
        self.assertIsNone(testbed.standin_slug('https://api.ninjacentral.co.za/api'))
        self.assertIsNone(testbed.standin_slug('http://host.docker.internal:1341/x/api'))
        self.assertEqual(testbed.standin_slug('http://host.docker.internal:1400/x', port=1400), 'x')


class CommandTest(unittest.TestCase):
    def run_cmd(self, td, *args):
        out = io.StringIO()
        old = os.environ.get('TEST_DIR')
        os.environ['TEST_DIR'] = td
        try:
            with contextlib.redirect_stdout(out):
                code = testbed.main(['testbed.py', 'settings'] + list(args))
        finally:
            if old is None:
                del os.environ['TEST_DIR']
            else:
                os.environ['TEST_DIR'] = old
        return code, out.getvalue()

    def test_table_and_budget_are_printed_without_secrets(self):
        code, text = self.run_cmd(make_copies(self))
        self.assertEqual(code, 0)
        self.assertNotIn(SECRET, text)
        self.assertIn('| Setting | Codename: Kaiju', text)
        self.assertIn('drunkenslug, ninjacentral', text)
        self.assertIn('Total: 100 of 100', text)
        self.assertIn('Codename: Kaiju 100', text)

    def test_per_indexer_rows_list_only_switched_on_indexers(self):
        _code, text = self.run_cmd(make_copies(self))
        self.assertIn('NinjaCentral 3', text)
        self.assertNotIn('altHUB', text)

    def test_limit_option_changes_the_verdict_sentence(self):
        _code, text = self.run_cmd(make_copies(self), '--limit', '30')
        self.assertIn('Total: 100 of 30', text)
        self.assertIn('over the provider limit', text)

    def test_snapshot_of_the_runner_is_the_readers_output(self):
        td = make_copies(self)
        self.assertEqual(brainrun.snapshot_settings(td), testbed.settings_report(td)['settings'])


class TvdbPinTest(unittest.TestCase):
    """The TVDB PIN (`searchConfig.tvdbPin`, #327) goes with a subscriber key and is as secret as the key (spec #323's
    second review, item 9): the tools that show or keep a copy's settings never show it."""

    PIN = 'PLANTED-PIN-4711'

    def copies_with_a_pin(self):
        td = make_copies(self)
        path = os.path.join(td, 'config', 'config.json')
        with open(path) as f:
            config = json.load(f)
        config['searchConfig'].update(tvdbApiKey=SECRET, tvdbPin=self.PIN)
        with open(path, 'w') as f:
            json.dump(config, f)
        return td

    def test_read_settings_shows_the_pin_as_stars(self):
        out = io.StringIO()
        with unittest.mock.patch.dict(os.environ, {'TEST_DIR': self.copies_with_a_pin()}), contextlib.redirect_stdout(out):
            self.assertEqual(testbed.main(['testbed.py', 'read-settings', 'kaijuflow']), 0)
        self.assertNotIn(self.PIN, out.getvalue())
        self.assertEqual(json.loads(out.getvalue())['kaijuflow']['searchConfig.tvdbPin'], '***')

    def test_a_checks_settings_snapshot_holds_no_pin(self):
        self.assertNotIn(self.PIN, json.dumps(brainrun.snapshot_settings(self.copies_with_a_pin())))

    def test_a_checks_evidence_is_scrubbed_of_the_pin(self):
        self.assertIn(self.PIN, testbed.secret_values(self.copies_with_a_pin()))

    def test_the_expected_settings_file_refuses_the_pin(self):
        path = os.path.join(tempdir(self), 'expected-settings.json')
        with open(path, 'w') as f:
            json.dump({'expected': [{'copies': ['kaijuflow'], 'settings': {'searchConfig': {'tvdbPin': self.PIN}}}]}, f)
        with self.assertRaises(ValueError) as caught:
            brainrun.load_expected_settings(path)
        self.assertEqual(str(caught.exception), 'expected-settings.json, entry 1: searchConfig.tvdbPin is a key, a login or a '
                                                'password, which does not belong in this file')


class ShowCommandTest(unittest.TestCase):
    """`testbed.py read-settings [side]`: the reader's output as JSON, the command the secret hook points to (#161)."""

    def run_cmd(self, td, *args):
        out = io.StringIO()
        with unittest.mock.patch.dict(os.environ, {'TEST_DIR': td}), contextlib.redirect_stdout(out):
            code = testbed.main(['testbed.py', 'read-settings'] + list(args))
        return code, out.getvalue()

    def test_prints_every_copys_settings_and_no_secret(self):
        td = make_copies(self)
        code, text = self.run_cmd(td)
        self.assertEqual(code, 0)
        self.assertNotIn(SECRET, text)
        self.assertEqual(json.loads(text), testbed.read_settings(td))
        self.assertIn('***', text)

    def test_prints_one_copy_when_named(self):
        code, text = self.run_cmd(make_copies(self), 'altmount-kf')
        self.assertEqual((code, list(json.loads(text))), (0, ['altmount-kf']))
        self.assertNotIn(SECRET, text)

    def test_an_unknown_copy_says_which_exist_and_exits_2(self):
        code, text = self.run_cmd(make_copies(self), 'nope')
        self.assertEqual(code, 2)
        self.assertIn('nope', text)
        self.assertIn('kaijuflow', text)


if __name__ == '__main__':
    unittest.main()
