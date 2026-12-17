"""livefeed.py: what a check writes for its live page (#1006)."""
import datetime
import json
import os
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
        for step in (dict(step='play_check', status='verified'), dict(step='gate_send', yes=300, ended='send'),
                     dict(step='import_wait'), dict(step='gate_open', yes=750, ended='open')):
            self.hunt.feed(line(title='A', source='x', **step))
        self.hunt.feed(line(title='A', source='x', step='played', ref=None))  # a played line names no title
        self.assertEqual([s[1:] for s in self.steps()], [
            ('nzb', 'ok'), ('health', 'ok'), ('gate_send', 'now'), ('gate_send', 'ok'), ('gate_open', 'now'),
            ('altmount', 'ok'), ('gate_open', 'ok'), ('playing', 'ok')])
        self.assertEqual([e.get('yes') for e in self.events('copy') if e['state'] == 'ok' and 'gate' in e['step']], [300, 750])

    def test_a_dropped_copy_says_why(self):
        self.hunt.feed(line(title='A', source='x', step='gate_send', ok=False, yes=12, ended='bad', reason='missing_430'))
        last = self.events('copy')[-1]
        self.assertEqual((last['state'], last['why'], last['yes']), ('no', 'missing_430', 12))

    def test_the_gate_ending_first_is_not_shown_as_still_going(self):
        self.hunt.feed(line(title='A', source='x', step='gate_send', yes=300))
        self.hunt.feed(line(title='A', source='x', step='play_check'))
        self.assertNotIn(('s1-1', 'gate_send', 'now'), self.steps())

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

    def test_the_distributor_stopping_by_itself_is_a_crash_and_by_the_check_is_not(self):
        said = '2026-12-17T12:00:00Z 🧭 Distributor: '
        self.hunt.feed(said + 'ready')
        self.hunt.stopping = True
        self.hunt.feed(said + 'stopped by SIGKILL')
        self.hunt.feed(said + 'ready')
        self.hunt.stopping = False
        self.assertEqual(self.hunt.crashes, [])
        self.hunt.feed(said + 'exited with code 2')
        self.assertEqual([e['state'] for e in self.events('distributor')], ['running', 'stopped by the check', 'back', 'crashed'])
        self.assertEqual(self.hunt.crashes, ['exited with code 2'])

    def test_the_distributors_words_are_the_apps(self):
        with open(os.path.join(REPO, 'src/distributor/program.ts'), encoding='utf-8') as f:
            program = f.read()
        for words in ("log('ready')", '`stopped by ${signal}`', '`exited with code ${code}`'):
            self.assertIn(words, program)
        with open(os.path.join(REPO, 'src/distributor/index.ts'), encoding='utf-8') as f:
            self.assertIn('🧭 Distributor: ${', f.read())


HEAD = '  sl  local_address rem_address   st\n'


def tcp(port, state='01'):
    return f'   0: 0100007F:9DC9 01020304:{port:04X} {state} 00000000:00000000\n'


class ConnectionsTest(Base):
    def test_only_open_connections_to_a_provider_count(self):
        table = HEAD + tcp(563) + tcp(563) + tcp(563, '06') + tcp(1190) + tcp(8080) + tcp(443)
        self.assertEqual(livefeed.provider_connections([table, HEAD + tcp(119)]), 3)

    def test_one_over_the_plan_is_noted_with_by_how_much_and_during_what(self):
        seen = iter([{'kaiju': 100, 'altmount': 0}, {'kaiju': 100, 'altmount': 1}, None])
        counted = livefeed.Connections(self.live, lambda: next(seen), 100, showing=lambda: ['A Film'])
        for _ in range(3):
            counted.sample()
        self.assertEqual(counted.over, [{'total': 101, 'by': 1, 'showing': ['A Film']}])
        self.assertEqual((counted.peak, counted.unread), (101, 1))
        self.assertIn('1 over the plan of 100, during A Film', self.events('fail')[0]['say'])


if __name__ == '__main__':
    unittest.main()
