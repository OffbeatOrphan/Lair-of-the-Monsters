"""livefeed.py: what a check writes for its live page (#1006)."""
import datetime
import itertools
import json
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import livefeed  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def line(**step):
    return '2026-12-17T03:08:38.844Z [KAIJU-STEP] ' + json.dumps({'ok': True, 'ms': 5, 'ref': 'tt1', **step})


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.live = livefeed.Live(tmp.name, lambda: datetime.datetime(2026, 12, 17, 12, 0, 0, 123456, datetime.timezone.utc))
        self.hunt = livefeed.Hunt(self.live, {'tt1': 's1', 'tt2': 's2'}.get)

    def events(self, type_=None):
        if not os.path.exists(self.live.path):
            return []
        with open(self.live.path, encoding='utf-8') as f:
            got = [json.loads(x) for x in f]
        return [e for e in got if type_ in (None, e['type'])]

    def steps(self):
        return [(e['copy'], e['step'], e['state']) for e in self.events('copy')]


class HuntTest(Base):
    def test_a_copy_goes_from_its_nzb_to_playing(self):
        for step in (dict(step='play_check', status='verified'), dict(step='gate', yes=750, ended='open'), dict(step='import_wait')):
            self.hunt.feed(line(title='A', source='x', **step))
        self.hunt.feed(line(title='A', source='x', step='played', ref=None))  # a played line names no title
        self.assertEqual([s[1:] for s in self.steps()], [
            ('nzb', 'ok'), ('health', 'ok'), ('gate', 'now'), ('gate', 'ok'), ('altmount', 'now'), ('altmount', 'ok'),
            ('playing', 'ok')])
        self.assertEqual([e['yes'] for e in self.events('copy') if e['step'] == 'gate' and e['state'] == 'ok'], [750])
        self.assertLessEqual({e['step'] for e in self.events('copy')}, set(livefeed.COPY_STEPS))

    def test_the_two_gate_lines_before_0_9_6_are_the_one_gate(self):
        for step in (dict(step='play_check', status='verified'), dict(step='gate_send', yes=300, ended='send'),
                     dict(step='import_wait'), dict(step='gate_open', yes=750, ended='open')):
            self.hunt.feed(line(title='A', source='x', **step))
        self.hunt.feed(line(title='A', source='x', step='played', ref=None))  # a played line names no title
        self.assertEqual([s[1:] for s in self.steps()], [
            ('nzb', 'ok'), ('health', 'ok'), ('gate', 'now'), ('altmount', 'now'), ('gate', 'now'), ('altmount', 'ok'),
            ('gate', 'ok'), ('playing', 'ok')])
        self.assertEqual([e.get('yes') for e in self.events('copy') if e['step'] == 'gate'], [None, 300, 750])
        self.hunt.feed(line(title='B', source='x', step='gate_send', ok=False, yes=12, ended='bad', reason='missing_430'))
        last = self.events('copy')[-1]
        self.assertEqual((last['step'], last['state'], last['why'], last['yes']), ('gate', 'no', 'missing_430', 12))

    def test_a_copy_the_yamata_reactor_prepares_goes_from_its_gate_to_playing(self):
        # Its prepare is the check: the gate's line (the program's own, with no ref) comes before play_check, and
        # import_wait is the library hit after it.
        hunt = livefeed.Hunt(self.live, {'tt1': 's1'}.get, hunting=lambda: 's1')
        for step in (dict(step='gate', ref=None, yes=750, ended='open'),
                     dict(step='play_check', status='verified_stored', archive_kind='rar', parse_ms=1, gate_ms=900, archive_ms=700,
                          duration_ms=40, ms=960),
                     dict(step='import_wait', includes_upload=True, job='j', archive_kind='rar', library_hit=True, ms=3),
                     dict(step='played', ref=None)):
            hunt.feed(line(title='A', source='x', **step))
        self.assertEqual({e['copy'] for e in self.events('copy')}, {'s1-1'})
        last = {e['step']: (e['state'], e.get('ms')) for e in self.events('copy')}
        self.assertEqual(last, {'nzb': ('ok', None), 'health': ('ok', 960), 'gate': ('ok', 5),
                                'altmount': ('ok', 3), 'playing': ('ok', None)})

    def test_a_refused_prepare_names_no_program(self):
        self.hunt.feed(line(title='A', source='x', step='import_wait', ok=False, job='j'))
        self.assertEqual(self.events('copy')[-1]['why'], 'its prepare was refused')

    def test_a_dropped_copy_says_why(self):
        self.hunt.feed(line(title='A', source='x', step='gate', ok=False, yes=12, ended='bad', reason='missing_430'))
        last = self.events('copy')[-1]
        self.assertEqual((last['state'], last['why'], last['yes']), ('no', 'missing_430', 12))

    def test_the_gate_ending_first_is_not_shown_as_still_going(self):
        self.hunt.feed(line(title='A', source='x', step='gate', yes=750, ended='open'))
        self.assertNotIn(('s1-1', 'altmount', 'now'), self.steps())
        self.hunt.feed(line(title='A', source='x', step='play_check'))
        self.assertNotIn(('s1-1', 'gate', 'now'), self.steps())
        self.assertIn(('s1-1', 'altmount', 'now'), self.steps())
        # Before 0.9.6: the first check's end is not the Gate's, and the Reactor went on from it
        self.hunt.feed(line(title='B', source='x', step='gate_send', yes=300, ended='send'))
        self.hunt.feed(line(title='B', source='x', step='play_check'))
        self.assertIn(('s1-2', 'altmount', 'now'), self.steps())
        self.assertNotIn(('s1-2', 'gate', 'ok'), self.steps())

    def test_health_dropped_copy_does_not_light_up_altmount_and_late_stop_does_not_clobber_winner(self):
        self.hunt.feed(line(title='Bad', source='x', step='play_check', ok=False, status='blocked'))
        self.hunt.feed(line(title='Bad', source='x', step='gate_send', ok=True, yes=300))
        self.assertNotIn(('s1-1', 'gate', 'now'), self.steps())
        self.hunt.feed(line(title='Bad', source='x', step='gate', ok=True, yes=750, ended='open'))
        self.assertNotIn(('s1-1', 'altmount', 'now'), self.steps())
        # The winning copy keeps its green Gate even if a duplicate handle writes a late `stopped` (before 0.9.6)
        for step in (dict(step='play_check', status='verified'), dict(step='gate', yes=750, ended='open'), dict(step='import_wait')):
            self.hunt.feed(line(title='Win', source='x', **step))
        self.hunt.feed(line(title='Win', source='x', step='played', ref=None))
        self.hunt.feed(line(title='Win', source='x', step='gate_open', ok=False, yes=300, ended='stopped', reason='stopped'))
        win_gates = [e['state'] for e in self.events('copy') if e['name'] == 'Win' and e['step'] == 'gate']
        self.assertEqual(win_gates[-1], 'ok')

    def test_two_videos_at_once_keep_their_own_copies(self):
        self.hunt.feed(line(title='A', source='x', step='play_check'))
        self.hunt.feed(line(title='B', source='x', step='play_check', ref='tt2'))
        self.hunt.feed(line(title='A', source='y', step='play_check'))
        self.assertEqual([(e['show'], e['rank']) for e in self.events('copy') if e['step'] == 'health'],
                         [('s1', 1), ('s2', 1), ('s1', 2)])

    def test_a_browsed_title_and_a_broken_line_are_left_out(self):
        self.hunt.feed(line(title='A', source='x', step='play_check', ref='tt9'))
        self.hunt.feed('[KAIJU-STEP] {"step": ')
        self.hunt.feed('anything else')
        self.assertEqual(self.events(), [])

    def test_copies_without_ref_use_hunting_fallback_for_no_head_start(self):
        hunt = livefeed.Hunt(self.live, {'tt1': 's1'}.get, hunting=lambda: 's1')
        for step in (dict(step='nzb_fetch', ref=None), dict(step='play_check', ref=None, status='verified'),
                     dict(step='gate', ref=None, yes=750, ended='open'), dict(step='import_wait', ref=None),
                     dict(step='played', ref=None)):
            hunt.feed(line(title='ColdCopy', source='altHUB', **step))
        self.assertEqual([s[1:] for s in self.steps()], [
            ('nzb', 'ok'), ('health', 'ok'), ('gate', 'now'), ('gate', 'ok'), ('altmount', 'now'), ('altmount', 'ok'),
            ('playing', 'ok')])
        self.assertEqual({e['show'] for e in self.events('copy')}, {'s1'})

    def test_the_distributor_stopping_by_itself_is_a_crash_and_by_the_check_is_not(self):
        said = '2026-12-17T12:00:00Z 🧭 Distributor: '
        t0 = datetime.datetime(2026, 12, 17, 12, 0, 0, tzinfo=datetime.timezone.utc)
        self.hunt.showing = lambda: ['A Film']
        self.hunt.feed(said + 'ready')
        self.hunt.mark_stopping(True, now=lambda: t0)
        self.hunt.feed(said + 'stopped by SIGKILL')
        self.hunt.feed(said + 'ready')
        self.hunt.mark_stopping(False, now=lambda: t0)
        # Late-arriving stop line inside the planned grace window is still not a crash
        self.hunt.feed('2026-12-17T12:00:02Z 🧭 Distributor: stopped by SIGTERM')
        self.assertEqual(self.hunt.crashes, [])
        self.hunt.feed('2026-12-17T12:01:00Z 🧭 Distributor: exited with code 2')
        self.assertEqual([e['state'] for e in self.events('distributor')],
                         ['running', 'stopped by the check', 'back', 'stopped by the check', 'crashed'])
        self.assertEqual(self.hunt.crashes, [{'t': '2026-12-17T12:00:00.123Z', 'said': 'exited with code 2', 'showing': ['A Film']}])
        self.assertIn('exited with code 2', self.events('fail')[0]['say'])
        self.assertIn('A Film', self.events('fail')[0]['say'])

    def test_the_distributors_words_are_the_apps(self):
        with open(os.path.join(REPO, 'src/distributor/program.ts'), encoding='utf-8') as f:
            program = f.read()
        for words in ("log('ready')", '`stopped by ${signal}`', '`exited with code ${code}`'):
            self.assertIn(words, program)
        with open(os.path.join(REPO, 'src/backends/kaiju.ts'), encoding='utf-8') as f:
            self.assertIn('🧭 Distributor: ${', f.read())

    def test_distributor_tuning_settings_match_the_apps_defaults(self):
        with open(os.path.join(REPO, 'src/config/distributorSettings.ts'), encoding='utf-8') as f:
            ts = f.read()
        defaults = re.search(r'DISTRIBUTOR_SETTINGS_DEFAULTS\b.*?\{\n(.*?)\n\}', ts, re.S)[1]
        self.assertEqual([key for key, *_ in livefeed.DISTRIBUTOR_SETTINGS], re.findall(r'(?m)^  (\w+):', defaults))
        for key, _label, default in livefeed.DISTRIBUTOR_SETTINGS:
            want = 'true' if default is True else 'false' if default is False else str(default)
            self.assertRegex(ts, rf'\b{key}:\s*{want}\b')
        rows = livefeed.distributor_settings_rows({'distributor.settings.gate_threshold': 900,
                                                   'distributor.settings.send_threshold': 400})
        by_key = {r['key']: r for r in rows}
        self.assertEqual((by_key['gate_threshold']['value'], by_key['gate_threshold']['default']), (900, 300))
        self.assertNotIn('send_threshold', by_key)  # gone since 0.9.6; a saved one is ignored

    def test_forewatch_has_one_name_on_the_page_in_the_servers_messages_and_on_the_live_check_page(self):
        def read(path):
            with open(os.path.join(REPO, path), encoding='utf-8') as f:
                return f.read()
        labels = {key: label for key, label, _default in livefeed.DISTRIBUTOR_SETTINGS}
        self.assertEqual(labels['check_ahead'], 'Forewatch')
        for key in ('check_ahead', 'check_ahead_inflight', 'big_hole_pieces'):
            self.assertIn(f"{key}: '{labels[key]}'", read('src/config/distributorSettings.ts'))
            self.assertIn(f"'{labels[key]}'", read('ui/src/app/usenet/yamataReactorModel.ts'))
            self.assertIn(f'"key": "{key}", "label": "{labels[key]}"', read('tools/brain/livepage/fake_check.py'))
        self.assertEqual(next(f['name'] for f in livefeed.FEATURES_040 if f['id'] == 'check_ahead'), 'Forewatch')


HEAD = '  sl  local_address rem_address   st\n'


LOCAL_PORTS = itertools.count(0x8000)


def tcp(port, state='01'):
    """One connection's row: each has its own local port, as the kernel gives it."""
    return f'   0: 0100007F:{next(LOCAL_PORTS):04X} 01020304:{port:04X} {state} 00000000:00000000\n'


class ConnectionsTest(Base):
    def test_only_open_connections_to_a_provider_count(self):
        table = HEAD + tcp(563) + tcp(563) + tcp(563, '06') + tcp(1190) + tcp(8080) + tcp(443)
        self.assertEqual(livefeed.provider_connections([table, HEAD + tcp(119)]), 3)

    def test_a_connection_the_kernel_lists_twice_counts_once(self):
        """The table comes in pieces: while others open, one already listed can come again (113 rows of 100, #1059's check)."""
        rows = [tcp(563) for _ in range(100)]

        def count(*lines):
            files = {'/proc/11/net/tcp': HEAD + ''.join(lines), '/proc/11/net/tcp6': HEAD}
            return livefeed.ContainerConnections({'kaiju': 'kf'}, inspect_pid={'kf': 11}.get, read_file=files.__getitem__)()
        self.assertEqual(count(*rows, *rows[40:53]), {'kaiju': 100})
        self.assertEqual(count(*rows, *rows[40:53], tcp(563)), {'kaiju': 101})  # one really over the plan still counts

    def test_one_over_the_plan_is_noted_with_by_how_much_and_during_what(self):
        seen = iter([{'kaiju': 100, 'altmount': 0}, {'kaiju': 100, 'altmount': 1}, None])
        counted = livefeed.Connections(self.live, lambda: next(seen), 100, showing=lambda: ['A Film'])
        for _ in range(3):
            counted.sample()
        self.assertEqual(counted.over, [{'t': '2026-12-17T12:00:00.123Z', 'total': 101, 'by': 1, 'showing': ['A Film']}])
        self.assertEqual((counted.peak, counted.unread), (101, 1))
        self.assertIn('1 over the plan of 100, during A Film', self.events('fail')[0]['say'])

    def test_container_connections_reads_proc_and_falls_back_to_docker_exec_on_permission_error(self):
        files = {'/proc/11/net/tcp': HEAD + tcp(563) + tcp(563), '/proc/11/net/tcp6': HEAD,
                 '/proc/22/net/tcp': HEAD + tcp(119), '/proc/22/net/tcp6': HEAD}
        reader = livefeed.ContainerConnections({'kaiju': 'kf', 'altmount': 'am'},
                                               inspect_pid={'kf': 11, 'am': 22}.get,
                                               read_file=files.__getitem__,
                                               exec_cat=lambda c, p: None)
        self.assertEqual(reader(), {'kaiju': 2, 'altmount': 1})

        # PermissionError switches permanently to docker exec cat
        exec_calls = []

        def deny(path):
            raise PermissionError(path)

        def exec_cat(container, path):
            exec_calls.append((container, path))
            return HEAD + tcp(563) if container == 'kf' and path.endswith(('tcp', 'tcp+tcp6')) else HEAD
        fallback = livefeed.ContainerConnections({'kaiju': 'kf', 'altmount': 'am'},
                                                 inspect_pid={'kf': 11, 'am': 22}.get,
                                                 read_file=deny, exec_cat=exec_cat)
        self.assertEqual(fallback(), {'kaiju': 1, 'altmount': 0})
        self.assertTrue(exec_calls)


class LogFollowerTest(unittest.TestCase):
    def test_follower_streams_and_deduplicates_on_reconnect(self):
        import io
        runs = [
            ['2026-12-17T12:00:01.000Z line1\n', '2026-12-17T12:00:02.000Z line2\n'],
            ['2026-12-17T12:00:02.000Z line2\n', '2026-12-17T12:00:03.000Z line3\n'],
        ]
        got = []

        class FakeProc:
            def __init__(self, lines):
                self.stdout = io.StringIO(''.join(lines))

            def terminate(self):
                pass

            def wait(self, timeout=None):
                return 0

            def kill(self):
                pass

        idx = [0]

        def popen(cmd, **kw):
            i = idx[0]
            idx[0] += 1
            if i < len(runs):
                return FakeProc(runs[i])
            follower._stop.set()
            return FakeProc([])

        follower = livefeed.LogFollower('kaijuflow-test', '2026-12-17T12:00:00Z', got.append, popen=popen, retry_s=0.01)
        follower.start()
        follower._thread.join(timeout=2)
        self.assertEqual([x.strip().split(' ', 1)[1] for x in got], ['line1', 'line2', 'line3'])


class PlayCheckWiringTest(unittest.TestCase):
    def test_play_check_writes_live_jsonl_connections_and_distributor_tuning(self):
        from test_quickcheck import CheckWorld, check_cfg, run_check
        cfg = dict(check_cfg(self), conn_poll_s=0.01)
        world = CheckWorld()
        world.conn_counts = lambda: {'kaiju': 12, 'altmount': 0}
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        folder = os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check')
        with open(os.path.join(folder, livefeed.LIVE_FILE), encoding='utf-8') as f:
            events = [json.loads(ln) for ln in f]
        types = [e['type'] for e in events]
        for want in ('check', 'stage', 'distributor', 'show', 'show_step', 'copy', 'show_end', 'feature', 'indexers', 'end'):
            self.assertIn(want, types)
        check_ev = next(e for e in events if e['type'] == 'check')
        self.assertEqual(len(check_ev['distributor_settings']), len(livefeed.DISTRIBUTOR_SETTINGS))
        self.assertNotIn('send_threshold', check_ev)  # with one, the page draws the two gates of before 0.9.6
        self.assertEqual(check_ev['gate_threshold'], 300)
        show_kinds = {e['kind'] for e in events if e['type'] == 'show'}
        self.assertEqual(show_kinds, {'film', 'episode'})
        self.assertEqual(events[-1]['type'], 'end')
        self.assertEqual(events[-1]['verdict'], 'pass')
        with open(os.path.join(folder, 'raw.json'), encoding='utf-8') as f:
            raw = json.load(f)
        self.assertIsNotNone(raw['connections'])
        self.assertEqual(len(raw['distributor_settings']), len(livefeed.DISTRIBUTOR_SETTINGS))
        self.assertEqual(len(raw['features']), len(livefeed.FEATURES_040))
        report = open_read(os.path.join(folder, 'report.md'))
        self.assertIn('## Provider connections', report)
        self.assertIn('## Distributor', report)
        self.assertIn('## Distributor tuning', report)
        self.assertIn('## Features', report)
        self.assertIn('Gate threshold (pieces)', report)

    def test_evaluate_features_marks_worked_failed_and_never_came_up(self):
        check = {
            'status': 'ok',
            'connections': {'plan': 100, 'peak': 40, 'reads': 10, 'unread': 0, 'over': []},
            'distributor_crashes': [],
            'scenes': [
                {'id': 'long_film', 'ok': True, 'summary': 'watched 1200 s'},
                {'id': 'distributor_stopped', 'ok': False, 'why': 'did not resume within 30 s'},
                {'id': 'old_list', 'ok': True, 'summary': 're-searched'},
            ],
            'visits': [],
        }
        steps = [
            {'step': 'gate', 'ok': True, 'yes': 750, 'ended': 'open'},
            {'step': 'list', 'not_waited_for': ['DrunkenSlug']},
        ]
        feats = {f['id']: f for f in livefeed.evaluate_features(check, [{'outcome': 'played'}], steps, '')}
        self.assertEqual(feats['distributor']['result'], 'worked')
        self.assertEqual(feats['connection_plan']['result'], 'worked')
        self.assertEqual(feats['gate']['result'], 'worked')
        self.assertEqual(feats['check_ahead']['result'], 'never came up')
        self.assertEqual(feats['priority_share']['result'], 'worked')
        self.assertEqual(feats['distributor_recovery']['result'], 'failed')
        self.assertEqual(feats['faster_lists']['result'], 'worked')
        self.assertEqual(feats['old_list']['result'], 'worked')

    def test_the_gates_feature_reads_the_one_line_and_the_two_before_it(self):
        def gate(*steps):
            feats = livefeed.evaluate_features({'status': 'ok'}, [], [dict(step=s, ok=ok, ended=e) for s, ok, e in steps], '')
            return next((f['result'], f['say']) for f in feats if f['id'] == 'gate')
        for steps, want in (
                ([('gate', True, 'open'), ('gate', False, 'bad')], ('worked', 'Opened for 1 copy/copies, 1 refused.')),
                ([('gate', False, 'bad')], ('worked', 'Refused 1 copy/copies, opened for none.')),
                ([('gate', False, 'slow')], ('failed', 'Opened for none of 1 copy/copies, and none was missing pieces.')),
                ([('gate_send', True, 'send'), ('gate_open', True, 'open'), ('gate_send', False, 'bad')],
                 ('worked', 'Opened for 1 copy/copies, 1 refused.')),
                ([('gate_send', True, 'send'), ('gate_open', False, 'timeout')],
                 ('failed', 'Opened for none of 1 copy/copies, and none was missing pieces.')),
                ([('gate_send', True, 'send')], ('never came up', "No line of the Gate's end appeared in this check."))):
            with self.subTest(steps):
                self.assertEqual(gate(*steps), want)

    def test_evaluate_features_priority_share_includes_stress_summary_and_warnings(self):
        check = {
            'status': 'ok',
            'scenes': [{
                'id': 'long_film', 'ok': True,
                'summary': 'Lowest buffer: 4.1 s of 30 s · Seek (quiet vs. busy): 0.40 s vs. 4.50 s · Peak: 80 / 100 connections',
                'lag_warnings': ['player buffer dipped to 4.1 s (below 5 s)'],
            }],
            'visits': [],
        }
        feats = {f['id']: f for f in livefeed.evaluate_features(check, [{'outcome': 'played'}], [], '')}
        self.assertEqual(feats['priority_share']['result'], 'worked')
        self.assertIn('Lowest buffer: 4.1 s of 30 s', feats['priority_share']['say'])
        self.assertIn('Warning: player buffer dipped to 4.1 s', feats['priority_share']['say'])
        none_feats = {f['id']: f for f in livefeed.evaluate_features({'status': 'ok', 'scenes': [], 'visits': []}, [], [], '')}
        self.assertIn('10-minute stress & lag scene', none_feats['priority_share']['say'])

    def test_no_head_start_emits_head_start_false_and_zero_ms_pause_steps(self):
        from test_quickcheck import CheckWorld, check_cfg, run_check
        cfg = dict(check_cfg(self), no_head_start=True, conn_poll_s=10.0)
        world = CheckWorld()
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        folder = os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check')
        with open(os.path.join(folder, livefeed.LIVE_FILE), encoding='utf-8') as f:
            events = [json.loads(ln) for ln in f]
        check_ev = next(e for e in events if e['type'] == 'check')
        self.assertIs(check_ev['head_start'], False)
        pauses = [e for e in events if e['type'] == 'show_step' and e['step'] == 'pause']
        self.assertEqual(len(pauses), 5)
        self.assertTrue(all(e['ms'] == 0 for e in pauses))
        # No sleep(5) occurred, and set_head_start(False) ran before reset and restored True after stop_all
        self.assertEqual([c for c in world.calls if c[0] == 'sleep'], [])
        set_off = world.calls.index(('set-head-start', False))
        reset_i = world.calls.index(('reset', ('kaijuflow',)))
        stop_i = world.calls.index(('stop-all',))
        set_on = world.calls.index(('set-head-start', True))
        self.assertLess(set_off, reset_i)
        self.assertLess(stop_i, set_on)
        meta = json.loads(open_read(os.path.join(folder, 'meta.json')))
        raw = json.loads(open_read(os.path.join(folder, 'raw.json')))
        self.assertIs(meta['head_start'], False)
        self.assertIs(raw['head_start'], False)
        self.assertIn('# Quick check (no Head start) ', open_read(os.path.join(folder, 'report.md')))

    def test_over_plan_connections_fails_check_even_with_every_film_right(self):
        import brainrun
        import quickcheck as qc
        from test_quickcheck import CheckWorld, check_cfg, run_check
        cfg = dict(check_cfg(self), limit=100, conn_poll_s=0.005)
        world = CheckWorld()
        called = [0]

        def spike():
            called[0] += 1
            return {'kaiju': 100, 'altmount': 2 if called[0] == 1 else 0}
        world.conn_counts = spike
        # Make one visit sleep slightly so the poller fires during a real title
        orig_visit = world.check_visit

        def slow_visit(kind, vid, pause_s, step=None):
            import time
            time.sleep(0.02)
            return orig_visit(kind, vid, pause_s, step)
        world.check_visit = slow_visit
        code, out = run_check(cfg, world)
        self.assertEqual(code, brainrun.EXIT_FAILS, out)
        self.assertIn('Fail: provider connections went over the plan (peak 102 of 100, +2', out)
        self.assertIn('5 gave the right video', out)
        folder = os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check')
        report = open_read(os.path.join(folder, 'report.md'))
        self.assertIn('## Fails', report)
        self.assertIn('Provider connections went over the plan at ', report)
        self.assertIn('102 of 100 (+2)', report)
        self.assertIn('### Quick check fail: provider connections went over the plan (+2)', report)
        raw = json.loads(open_read(os.path.join(folder, 'raw.json')))
        self.assertEqual(qc.verdict(raw, raw['outcomes']), 'fail')

    def test_distributor_crash_fails_check_even_with_every_film_right(self):
        import brainrun
        from test_quickcheck import CheckWorld, check_cfg, run_check
        cfg = dict(check_cfg(self), conn_poll_s=10.0)
        world = CheckWorld()
        orig_visit = world.check_visit

        def crashing_visit(kind, vid, pause_s, step=None):
            if vid == 'tt0000002':
                world.emit_log('2026-11-25T10:00:35.000Z 🧭 Distributor: exited with code 2')
            return orig_visit(kind, vid, pause_s, step)
        world.check_visit = crashing_visit
        code, out = run_check(cfg, world)
        self.assertEqual(code, brainrun.EXIT_FAILS, out)
        self.assertIn('Fail: the Distributor stopped on its own (exited with code 2 during Second Film)', out)
        self.assertIn('5 gave the right video', out)
        folder = os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check')
        report = open_read(os.path.join(folder, 'report.md'))
        self.assertIn('Distributor stopped on its own at ', report)
        self.assertIn('exited with code 2, during Second Film', report)
        self.assertIn('### Quick check fail: Distributor stopped on its own (exited with code 2)', report)

    def test_survive_disconnect_swallows_broken_pipe_and_keeps_writing_progress(self):
        import brainrun
        import signal
        with tempfile.TemporaryDirectory() as td:
            class BrokenOut:
                def write(self, data):
                    raise BrokenPipeError('ssh disconnected')

                def flush(self):
                    raise BrokenPipeError('ssh disconnected')

            orig = sys.stdout
            sys.stdout = BrokenOut()
            try:
                with brainrun.survive_disconnect():
                    if hasattr(signal, 'SIGHUP'):
                        self.assertEqual(signal.getsignal(signal.SIGHUP), signal.SIG_IGN)
                    print('should not raise on broken pipe', flush=True)
                    io = type('IO', (), {'now': lambda self: datetime.datetime(2026, 12, 17, 12, 0, tzinfo=datetime.timezone.utc)})()
                    say = brainrun.check_say(io, {'dir': td, 'visits': [], 'planned': 5})
                    say('still running after disconnect')
            finally:
                sys.stdout = orig
            with open(os.path.join(td, brainrun.PROGRESS), encoding='utf-8') as f:
                self.assertIn('still running after disconnect', f.read())


def _proc_stat(pid, comm, utime, stime, cutime=0, cstime=0):
    """Minimal Linux /proc/<pid>/stat line with exact field positions (14=utime, 15=stime, 16=cutime, 17=cstime)."""
    # Fields 3..13 before utime (11 fields): state ppid pgrp session tty tpgid flags minflt cminflt majflt cmajflt
    prefix = 'S 1 1 1 0 -1 0 0 0 0 0'
    # Fields 18..24 after cstime: priority nice threads itrealvalue starttime vsize rss
    suffix = '20 0 1 0 100 0 0'
    return f'{pid} ({comm}) {prefix} {utime} {stime} {cutime} {cstime} {suffix}\n'


class ContainerResourcesTest(unittest.TestCase):
    def test_reads_container_ram_and_cpu_across_all_cgroup_v2_processes(self):
        files = {
            '/proc/11/status': 'Name:\tnode\nVmRSS:\t  102400 kB\n',
            '/proc/11/cgroup': '0::/system.slice/docker-kaiju.scope\n',
            '/sys/fs/cgroup/system.slice/docker-kaiju.scope/cgroup.procs': '11\n12\n',
            '/proc/12/status': 'Name:\tkaiju-dist\nVmRSS:\t   51200 kB\n',
            '/sys/fs/cgroup/system.slice/docker-kaiju.scope/cpu.stat': 'usage_usec 2500000\nuser_usec 2000000\nsystem_usec 500000\n',
            '/proc/22/status': 'Name:\taltmount\nVmRSS:\t   25600 kB\n',
            '/proc/22/cgroup': '0::/system.slice/docker-altmount.scope\n',
            '/sys/fs/cgroup/system.slice/docker-altmount.scope/cgroup.procs': '22\n',
            '/sys/fs/cgroup/system.slice/docker-altmount.scope/cpu.stat': 'usage_usec 1250000\n',
        }
        reader = livefeed.ContainerResources(
            {'kaiju': 'kaijuflow-test', 'altmount': 'altmount-test'},
            inspect_pid={'kaijuflow-test': 11, 'altmount-test': 22}.get,
            read_file=files.__getitem__,
            exec_read=lambda c: None,
        )
        got = reader.read()
        self.assertEqual(got, {
            'kaiju': {'rss_mb': 150.0, 'cpu_s': 2.5},
            'altmount': {'rss_mb': 25.0, 'cpu_s': 1.25},
        })
        # Also callable like ContainerConnections
        self.assertEqual(reader(), got)

    def test_reads_proc_stat_and_status_when_cgroup_is_absent_and_comm_has_spaces_and_parens(self):
        files = {
            '/proc/11/status': 'Name:\tnode\nVmRSS:\t   65536 kB\n',
            '/proc/11/stat': _proc_stat(11, 'node (main) worker', utime=250, stime=75, cutime=25, cstime=50),
        }
        reader = livefeed.ContainerResources(
            {'kaiju': 'kaijuflow-test'},
            inspect_pid={'kaijuflow-test': 11}.get,
            read_file=files.__getitem__,
            exec_read=lambda c: None,
            clk_tck=100,
        )
        self.assertEqual(reader.read(), {'kaiju': {'rss_mb': 64.0, 'cpu_s': 4.0}})

    def test_reads_cgroup_v1_memory_procs_and_cpuacct_usage(self):
        files = {
            '/proc/33/status': 'Name:\tnode\nVmRSS:\t   30720 kB\n',
            '/proc/33/cgroup': '8:memory:/docker/abc\n4:cpu,cpuacct:/docker/abc\n',
            '/sys/fs/cgroup/memory/docker/abc/cgroup.procs': '33\n34\n',
            '/proc/34/status': 'Name:\tdist\nVmRSS:\t   10240 kB\n',
            '/sys/fs/cgroup/cpu,cpuacct/docker/abc/cpuacct.usage': '3500000000\n',
        }
        reader = livefeed.ContainerResources(
            {'kaiju': 'kaijuflow-test'},
            inspect_pid={'kaijuflow-test': 33}.get,
            read_file=files.__getitem__,
            exec_read=lambda c: None,
        )
        self.assertEqual(reader.read(), {'kaiju': {'rss_mb': 40.0, 'cpu_s': 3.5}})

    def test_omits_stopped_or_missing_containers_and_refreshes_restarted_pid(self):
        pids = {'kaijuflow-test': 11, 'altmount-test': None}
        files = {
            '/proc/11/status': 'VmRSS:\t  20480 kB\n',
            '/proc/11/stat': _proc_stat(11, 'node', utime=100, stime=50),
        }
        reader = livefeed.ContainerResources(
            {'kaiju': 'kaijuflow-test', 'altmount': 'altmount-test'},
            inspect_pid=pids.get,
            read_file=files.__getitem__,
            exec_read=lambda c: None,
            clk_tck=100,
        )
        self.assertEqual(reader.read(), {'kaiju': {'rss_mb': 20.0, 'cpu_s': 1.5}})

        # Container restarts with a new PID; old PID disappears
        del files['/proc/11/status']
        del files['/proc/11/stat']
        pids['kaijuflow-test'] = 99
        files['/proc/99/status'] = 'VmRSS:\t  30720 kB\n'
        files['/proc/99/stat'] = _proc_stat(99, 'node', utime=40, stime=10)
        self.assertEqual(reader.read(), {'kaiju': {'rss_mb': 30.0, 'cpu_s': 0.5}})

        # Container stops completely -> returns empty dict without raising
        del files['/proc/99/status']
        del files['/proc/99/stat']
        pids['kaijuflow-test'] = None
        self.assertEqual(reader.read(), {})

    def test_falls_back_to_docker_exec_on_permission_error(self):
        exec_calls = []

        def deny(path):
            raise PermissionError(path)

        def exec_read(container):
            exec_calls.append(container)
            if container == 'kaijuflow-test':
                return 'VmRSS:\t  40960 kB\nVmRSS:\t  10240 kB\nCGV2 usage_usec 7250000\n'
            if container == 'altmount-test':
                return f'VmRSS:\t  15360 kB\nSTAT {_proc_stat(1, "altmount", utime=150, stime=50)}'
            return None

        reader = livefeed.ContainerResources(
            {'kaiju': 'kaijuflow-test', 'altmount': 'altmount-test'},
            inspect_pid={'kaijuflow-test': 11, 'altmount-test': 22}.get,
            read_file=deny,
            exec_read=exec_read,
            clk_tck=100,
        )
        self.assertEqual(reader.read(), {
            'kaiju': {'rss_mb': 50.0, 'cpu_s': 7.25},
            'altmount': {'rss_mb': 15.0, 'cpu_s': 2.0},
        })
        self.assertEqual(exec_calls, ['kaijuflow-test', 'altmount-test'])

        # Stopped container on exec path returns None -> omitted cleanly
        stopped = livefeed.ContainerResources(
            {'kaiju': 'kaijuflow-test', 'altmount': 'stopped-box'},
            inspect_pid={'kaijuflow-test': 11, 'stopped-box': 22}.get,
            read_file=deny,
            exec_read=exec_read,
            clk_tck=100,
        )
        self.assertEqual(stopped.read(), {'kaiju': {'rss_mb': 50.0, 'cpu_s': 7.25}})

    def test_reads_hybrid_cgroup_v1_v2_falls_back_to_memory_procs_for_child_pids(self):
        # Hybrid cgroup v1+v2 host: /proc/<pid>/cgroup has both 0:: (v2 path absent under /sys/fs/cgroup)
        # and v1 memory/cpuacct hierarchies listing both node (33) and child kaiju-distributor (34).
        files = {
            '/proc/33/status': 'Name:\tnode\nVmRSS:\t   30720 kB\n',
            '/proc/33/cgroup': '0::/system.slice/docker.service\n8:memory:/docker/abc\n4:cpu,cpuacct:/docker/abc\n',
            '/sys/fs/cgroup/memory/docker/abc/cgroup.procs': '33\n34\n',
            '/proc/34/status': 'Name:\tkaiju-distributor\nVmRSS:\t   20480 kB\n',
            '/sys/fs/cgroup/cpu,cpuacct/docker/abc/cpuacct.usage': '4500000000\n',
        }
        reader = livefeed.ContainerResources(
            {'kaiju': 'kaijuflow-test'},
            inspect_pid={'kaijuflow-test': 33}.get,
            read_file=files.__getitem__,
            exec_read=lambda c: None,
        )
        self.assertEqual(reader.read(), {'kaiju': {'rss_mb': 50.0, 'cpu_s': 4.5}})

        # When cgroup CPU is also unavailable on hybrid host, /proc/<pid>/stat sums ticks across both PIDs.
        del files['/sys/fs/cgroup/cpu,cpuacct/docker/abc/cpuacct.usage']
        files['/proc/33/stat'] = _proc_stat(33, 'node', utime=100, stime=50)
        files['/proc/34/stat'] = _proc_stat(34, 'kaiju-distributor', utime=200, stime=50)
        reader_stat = livefeed.ContainerResources(
            {'kaiju': 'kaijuflow-test'},
            inspect_pid={'kaijuflow-test': 33}.get,
            read_file=files.__getitem__,
            exec_read=lambda c: None,
            clk_tck=100,
        )
        self.assertEqual(reader_stat.read(), {'kaiju': {'rss_mb': 50.0, 'cpu_s': 4.0}})

    def test_exec_resources_shell_exits_zero_on_cgroup_v2_and_default_exec_resources_works(self):
        import subprocess
        from unittest import mock

        # Running _EXEC_RESOURCES_SH directly under sh must exit 0 even when cgroup v1 cpuacct.usage is absent
        # (standard cgroup v2 Linux hosts like Ubuntu 24.04).
        real_run = subprocess.run
        res = real_run(['sh', '-c', livefeed._EXEC_RESOURCES_SH], capture_output=True, text=True, timeout=5)
        self.assertEqual(res.returncode, 0, res.stderr)
        parsed = livefeed.parse_exec_resources(res.stdout)
        self.assertIsNotNone(parsed)
        self.assertGreaterEqual(parsed['rss_mb'], 0.0)
        self.assertGreaterEqual(parsed['cpu_s'], 0.0)

        # Exercising _default_exec_resources through ContainerResources.read() when /proc raises PermissionError:
        # mock docker exec to run the exact shell snippet locally via sh -c.
        def fake_docker_exec(cmd, **kw):
            self.assertEqual(cmd[:4], ['docker', 'exec', 'kaijuflow-test', 'sh'])
            return real_run(['sh', '-c', cmd[5]], **kw)

        def deny(path):
            raise PermissionError(path)

        with mock.patch.object(livefeed.subprocess, 'run', side_effect=fake_docker_exec):
            reader = livefeed.ContainerResources(
                {'kaiju': 'kaijuflow-test'},
                inspect_pid={'kaijuflow-test': 11}.get,
                read_file=deny,
            )
            got = reader.read()
        self.assertIn('kaiju', got)
        self.assertGreaterEqual(got['kaiju']['rss_mb'], 0.0)
        self.assertGreaterEqual(got['kaiju']['cpu_s'], 0.0)

    def test_rss_kb_to_mb_four_point_boundaries(self):
        # 4-point numeric boundary around 1 MiB = 1024 kB: 0, limit-1 (1023), limit (1024), limit+1 (1025)
        self.assertEqual(livefeed.kb_to_mb(0), 0.0)
        self.assertLess(livefeed.kb_to_mb(1023), 1.0)
        self.assertEqual(livefeed.kb_to_mb(1024), 1.0)
        self.assertGreater(livefeed.kb_to_mb(1025), 1.0)

        def read_kb(kb):
            files = {
                '/proc/11/status': f'VmRSS:\t{kb} kB\n',
                '/proc/11/stat': _proc_stat(11, 'node', utime=0, stime=0),
            }
            return livefeed.ContainerResources(
                {'kaiju': 'kf'}, inspect_pid={'kf': 11}.get, read_file=files.__getitem__, clk_tck=100,
            ).read()['kaiju']['rss_mb']

        self.assertEqual(read_kb(0), 0.0)
        self.assertLess(read_kb(1023), 1.0)
        self.assertEqual(read_kb(1024), 1.0)
        self.assertGreater(read_kb(1025), 1.0)

    def test_rss_bytes_to_mb_four_point_boundaries(self):
        # 4-point numeric boundary around 1 MiB = 1048576 bytes: 0, limit-1, limit, limit+1
        mib = 1024 * 1024
        self.assertEqual(livefeed.bytes_to_mb(0), 0.0)
        self.assertLess(livefeed.bytes_to_mb(mib - 1), 1.0)
        self.assertEqual(livefeed.bytes_to_mb(mib), 1.0)
        self.assertGreater(livefeed.bytes_to_mb(mib + 1), 1.0)

        # Exercised through ContainerResources.read() via cgroup memory.current - inactive_file fallback
        def read_bytes(active_bytes):
            inactive = 4096
            files = {
                '/proc/11/status': 'Name:\tnode\n',  # no VmRSS line -> falls back to cgroup memory
                '/proc/11/cgroup': '0::/docker-kf\n',
                '/sys/fs/cgroup/docker-kf/memory.current': f'{active_bytes + inactive}\n',
                '/sys/fs/cgroup/docker-kf/memory.stat': f'inactive_file {inactive}\n',
                '/sys/fs/cgroup/docker-kf/cpu.stat': 'usage_usec 0\n',
            }
            return livefeed.ContainerResources(
                {'kaiju': 'kf'}, inspect_pid={'kf': 11}.get, read_file=files.__getitem__,
            ).read()['kaiju']['rss_mb']

        self.assertEqual(read_bytes(0), 0.0)
        self.assertLess(read_bytes(mib - 1), 1.0)
        self.assertEqual(read_bytes(mib), 1.0)
        self.assertGreater(read_bytes(mib + 1), 1.0)

    def test_cpu_ticks_to_seconds_four_point_boundaries(self):
        # 4-point numeric boundary around 1.0 s at 100 Hz: 0, limit-1 (99), limit (100), limit+1 (101)
        self.assertEqual(livefeed.ticks_to_seconds(0, 100), 0.0)
        self.assertLess(livefeed.ticks_to_seconds(99, 100), 1.0)
        self.assertEqual(livefeed.ticks_to_seconds(100, 100), 1.0)
        self.assertGreater(livefeed.ticks_to_seconds(101, 100), 1.0)

        def read_ticks(ticks):
            files = {
                '/proc/11/status': 'VmRSS:\t1024 kB\n',
                '/proc/11/stat': _proc_stat(11, 'node', utime=ticks, stime=0),
            }
            return livefeed.ContainerResources(
                {'kaiju': 'kf'}, inspect_pid={'kf': 11}.get, read_file=files.__getitem__, clk_tck=100,
            ).read()['kaiju']['cpu_s']

        self.assertEqual(read_ticks(0), 0.0)
        self.assertLess(read_ticks(99), 1.0)
        self.assertEqual(read_ticks(100), 1.0)
        self.assertGreater(read_ticks(101), 1.0)

    def test_cpu_usec_to_seconds_four_point_boundaries(self):
        # 4-point numeric boundary around 1.0 s = 1_000_000 usec: 0, limit-1, limit, limit+1
        one_s = 1_000_000
        self.assertEqual(livefeed.usec_to_seconds(0), 0.0)
        self.assertLess(livefeed.usec_to_seconds(one_s - 1), 1.0)
        self.assertEqual(livefeed.usec_to_seconds(one_s), 1.0)
        self.assertGreater(livefeed.usec_to_seconds(one_s + 1), 1.0)

        def read_usec(usec):
            files = {
                '/proc/11/status': 'VmRSS:\t1024 kB\n',
                '/proc/11/cgroup': '0::/docker-kf\n',
                '/sys/fs/cgroup/docker-kf/cgroup.procs': '11\n',
                '/sys/fs/cgroup/docker-kf/cpu.stat': f'usage_usec {usec}\n',
            }
            return livefeed.ContainerResources(
                {'kaiju': 'kf'}, inspect_pid={'kf': 11}.get, read_file=files.__getitem__,
            ).read()['kaiju']['cpu_s']

        self.assertEqual(read_usec(0), 0.0)
        self.assertLess(read_usec(one_s - 1), 1.0)
        self.assertEqual(read_usec(one_s), 1.0)
        self.assertGreater(read_usec(one_s + 1), 1.0)

    def test_cpu_nsec_to_seconds_four_point_boundaries(self):
        # 4-point numeric boundary around 1.0 s = 1_000_000_000 nsec: 0, limit-1, limit, limit+1
        one_s = 1_000_000_000
        self.assertEqual(livefeed.nsec_to_seconds(0), 0.0)
        self.assertLess(livefeed.nsec_to_seconds(one_s - 1), 1.0)
        self.assertEqual(livefeed.nsec_to_seconds(one_s), 1.0)
        self.assertGreater(livefeed.nsec_to_seconds(one_s + 1), 1.0)


def open_read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


if __name__ == '__main__':
    unittest.main()
