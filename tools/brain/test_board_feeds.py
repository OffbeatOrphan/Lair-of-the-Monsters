"""Tests for board_feeds.py, the status board's freshness part (#501, #511): a feed that cannot be read keeps its
last facts and says since when; the board's own fix (read again) is tried once and noted; a gh login running out goes
to the strip; an unknown cause starts one fixing agent per problem per day, recorded in the board's own state. The
Gatherer's tests (test_statusboard.py) run this through the real readers.

    python3 -I -m unittest discover -s tools/brain -p 'test_board_feeds.py'
"""
import json
import os
import tempfile
import unittest

import board_samples as s
import board_feeds as bf

T0 = 1796264040.0  # 2026-12-03T02:14:00Z, 8:14 PM US Central


class Fake:
    """A feed that fails while `fail` holds an error (an exception) or a list of them, one per read."""

    def __init__(self, value='facts'):
        self.value, self.fail, self.reads = value, None, 0

    def __call__(self):
        self.reads += 1
        err = (self.fail.pop(0) if self.fail else None) if isinstance(self.fail, list) else self.fail
        if err:
            raise err
        return self.value


class Keeping(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.dir.name, 'state', 'fixes.json')
        self.now = [T0]
        self.started = []
        self.keep = bf.Keeper(clock=lambda: self.now[0], state=self.state, start_agent=self.start)

    def tearDown(self):
        self.dir.cleanup()

    def start(self, problem):
        self.started.append(problem)
        return 'started it'

    def read(self, name, src, **kw):
        try:
            return self.keep.read(name, src, **kw)
        except bf.Unread:
            return None

    def test_a_good_read_is_said_ok_with_its_time(self):
        self.assertEqual(self.read('herdr', Fake()), 'facts')
        self.assertEqual(self.keep.fact()['herdr'], {'name': 'herdr', 'ok': True, 'read_at': '2026-12-03T02:14:00Z',
                                                     'since': None, 'error': '', 'owner_fix': None, 'fixed': None,
                                                     'agent': None})

    def test_a_failing_source_says_since_when_and_the_time_stays_its_last_good_read(self):
        src = Fake()
        self.read('GitHub', src)
        src.fail = OSError('HTTP 502')
        self.now[0] += 120
        self.assertIsNone(self.read('GitHub', src, plain=(OSError,)))
        self.now[0] += 120
        self.read('GitHub', src, plain=(OSError,))
        got = self.keep.fact()['GitHub']
        self.assertEqual((got['ok'], got['read_at'], got['since'], got['error']),
                         (False, '2026-12-03T02:14:00Z', '2026-12-03T02:16:00Z', 'HTTP 502'))
        self.assertEqual(self.started, [])  # GitHub's own trouble: nothing the board's reading can fix

    def test_its_own_fix_is_tried_once_per_failure_and_noted(self):
        src, restarted = Fake(), []
        src.fail = [ValueError('half a file'), None]
        self.assertEqual(self.read('herdr', src, restart=lambda: restarted.append(1), fix='read herdr again'), 'facts')
        got = self.keep.fact()['herdr']
        self.assertTrue(got['ok'])
        self.assertEqual(got['fixed'], 'read herdr again at 8:14 PM (it had said: ValueError: half a file)')
        self.assertEqual((src.reads, restarted), (2, [1]))
        src.fail = ValueError('still bad')  # the fix is tried once for one run of failures, not on every read
        for _ in range(3):
            self.now[0] += 10
            self.read('herdr', src, fix='read herdr again')
        self.assertEqual(src.reads, 2 + 2 + 1 + 1)
        self.assertIsNone(self.keep.fact()['herdr']['fixed'])

    def test_a_fix_is_noted_for_an_hour(self):
        src = Fake()
        src.fail = [ValueError('x'), None]
        self.read('herdr', src, fix='read herdr again')
        self.now[0] += bf.FIXED_SHOWN - 1
        self.read('herdr', src)
        self.assertTrue(self.keep.fact()['herdr']['fixed'])
        self.now[0] += 2
        self.read('herdr', src)
        self.assertIsNone(self.keep.fact()['herdr']['fixed'])

    def test_a_gh_login_running_out_goes_to_the_owner_and_starts_no_agent(self):
        src = Fake()
        src.fail = OSError('HTTP 401: Bad credentials (https://api.github.com/graphql)\nTry authenticating with:  gh auth login')
        for _ in range(5):
            self.read('GitHub', src, plain=(OSError,))
            self.now[0] += 120
        got = self.keep.fact()['GitHub']
        self.assertEqual(got['owner_fix'], 'Type `! gh auth login` in a session.')
        self.assertEqual((src.reads, self.started), (5, []))  # no read again, no agent: only the owner can
        src.fail = None
        self.read('GitHub', src)
        self.assertIsNone(self.keep.fact()['GitHub']['owner_fix'])

    def test_gh_not_reaching_github_is_an_outside_cause_and_starts_no_agent(self):
        src = Fake()
        src.fail = OSError('error connecting to api.github.com\ncheck your internet connection or https://githubstatus.com')
        for _ in range(5):
            self.read('GitHub', src, plain=(OSError,))
            self.now[0] += bf.AGENT_AFTER
        got = self.keep.fact()['GitHub']
        self.assertEqual((src.reads, self.started, got['agent']), (5, [], None))  # no read again either: not the board's
        self.assertFalse(got['ok'])

    def test_an_unknown_cause_starts_one_agent_once_it_lasts(self):
        src = Fake()
        src.fail = KeyError('nodes')
        self.read('the milestone', src)
        self.now[0] += bf.AGENT_AFTER - 1
        self.read('the milestone', src)
        self.assertEqual(self.started, [])  # a passing glitch spends no usage
        self.now[0] += 1
        self.read('the milestone', src)
        self.assertEqual(len(self.started), 1)
        p = self.started[0]
        self.assertEqual((p['feed'], p['error'], p['since']), ('the milestone', "KeyError: 'nodes'", '2026-12-03T02:14:00Z'))
        self.assertEqual(p['agent'], 'board-fix-the-milestone-1202')  # its US Central day
        self.assertEqual(self.keep.fact()['the milestone']['agent'],
                         {'name': 'board-fix-the-milestone-1202', 'at': '2026-12-03T02:19:00Z', 'said': 'started it',
                          'started': True})

    def test_at_most_one_agent_per_problem_per_day_even_across_restarts(self):
        src = Fake()
        src.fail = KeyError('nodes')
        for _ in range(40):  # 40 reads over 400 minutes
            self.read('the milestone', src)
            self.now[0] += 600
        self.assertEqual(len(self.started), 1)
        with open(self.state) as f:
            self.assertEqual(len(json.load(f)), 1)  # recorded in the board's own state
        again = bf.Keeper(clock=lambda: self.now[0], state=self.state, start_agent=self.start)  # the board restarted
        for _ in range(3):
            try:
                again.read('the milestone', src)
            except bf.Unread:
                pass
            self.now[0] += 600
        self.assertEqual(len(self.started), 1)
        self.assertEqual(again.fact()['the milestone']['agent']['name'], 'board-fix-the-milestone-1202')
        other = Fake()
        other.fail = ValueError('a different problem')
        for _ in range(3):
            self.read('herdr', other)
            self.now[0] += 300
        self.assertEqual(len(self.started), 2)  # another problem gets its own
        self.now[0] = T0 + 600 + bf.AGENT_EVERY + 1  # a day after it started, the first problem may start one again
        for _ in range(2):
            self.read('the milestone', src)
            self.now[0] += 600
        self.assertEqual([p['feed'] for p in self.started], ['the milestone', 'herdr', 'the milestone'])

    def test_a_starter_that_fails_is_recorded_and_not_retried_that_day(self):
        def broken(problem):
            raise OSError('kf-agent: herdr workspace list failed')
        keep = bf.Keeper(clock=lambda: self.now[0], state=self.state, start_agent=broken)
        src = Fake()
        src.fail = KeyError('nodes')
        for _ in range(4):
            try:
                keep.read('the PRs', src)
            except bf.Unread:
                pass
            self.now[0] += 300
        got = keep.fact()['the PRs']['agent']
        self.assertEqual((got['said'], got['started']), ('OSError: kf-agent: herdr workspace list failed', False))
        with open(self.state) as f:
            self.assertEqual(len(json.load(f)), 1)

    def test_no_starter_starts_nothing(self):
        keep = bf.Keeper(clock=lambda: self.now[0])
        src = Fake()
        src.fail = KeyError('nodes')
        for _ in range(3):
            with self.assertRaises(bf.Unread):
                keep.read('the PRs', src)
            self.now[0] += 300
        self.assertIsNone(keep.fact()['the PRs']['agent'])


class FromTheService(unittest.TestCase):
    """When no external fixing-agent launcher is configured, board_feeds reports NotStarted cleanly."""

    PROBLEM = {'feed': 'the PRs', 'error': "KeyError: 'nodes'", 'since': '2026-12-03T02:14:00Z',
               'agent': 'board-fix-the-prs-1202'}

    def test_disabled_by_default_without_launcher(self):
        with self.assertRaises(bf.NotStarted) as got:
            bf.kf_agent(self.PROBLEM)
        self.assertIn('disabled', str(got.exception))
        now = [T0]
        keep = bf.Keeper(clock=lambda: now[0], start_agent=bf.kf_agent)
        src = Fake()
        src.fail = KeyError('nodes')
        for _ in range(2):
            with self.assertRaises(bf.Unread):
                keep.read('the PRs', src)
            now[0] += 600
        html = bf.said(s.snapshot(feeds=keep.fact()), ('the PRs',), '<div></div>')
        self.assertIn('The board could not start a fixing agent', html)
        self.assertNotIn('started', html)


class SaidInItsSection(unittest.TestCase):
    def test_a_section_says_each_of_its_sources_not_read_since_when(self):
        html = bf.said(s.snapshot(), ('GitHub', 'herdr'), '<section id="x" class="sec"><h2>X</h2><p>facts</p></section>')
        self.assertEqual(html, '<section id="x" class="sec"><h2>X</h2><p class="stale" data-feed="GitHub">'
                               "Couldn't read GitHub since 8:02 PM: HTTP 502. Showing what it said at 8:00 PM.</p>"
                               '<p>facts</p></section>')

    def test_with_no_heading_the_line_goes_first_inside(self):
        html = bf.said(s.snapshot(), ('GitHub',), '<section id="q" class="sec"><span>Main quest</span></section>')
        self.assertTrue(html.startswith('<section id="q" class="sec"><p class="stale"'), html)
        self.assertTrue(bf.said(s.snapshot(), ('GitHub',), '<div class="row"></div>').startswith('<div class="row"><p class="stale"'))

    def test_never_read_a_fix_an_agent_and_the_owners_fix_are_said_escaped(self):
        src = {'GitHub': {'name': 'GitHub', 'ok': False, 'read_at': None, 'since': '2026-12-03T02:14:00Z',
                          'error': 'HTTP 401 <Bad credentials>', 'owner_fix': 'Type `! gh auth login` in a session.',
                          'fixed': None, 'agent': None},
               'herdr': {'name': 'herdr', 'ok': True, 'read_at': '2026-12-03T02:14:00Z', 'since': None, 'error': '',
                         'owner_fix': None, 'fixed': 'read herdr again at 8:14 PM', 'agent': None},
               'the PRs': {'name': 'the PRs', 'ok': False, 'read_at': '2026-12-03T02:00:00Z', 'since': '2026-12-03T02:02:00Z',
                           'error': 'KeyError', 'owner_fix': None, 'fixed': None,
                           'agent': {'name': 'board-fix-the-prs-1202', 'at': '2026-12-03T02:07:00Z', 'said': 'started it',
                                     'started': True}}}
        html = bf.said(s.snapshot(feeds=src), ('GitHub', 'herdr', 'the PRs', 'nobody'), '<div></div>')
        self.assertIn("Couldn't read GitHub since 8:14 PM: HTTP 401 &lt;Bad credentials&gt;. Nothing read yet. "
                      'Type <code>! gh auth login</code> in a session.</p>', html)
        self.assertIn('<p class="fixed" data-feed="herdr">Fixed by the board: read herdr again at 8:14 PM.</p>', html)
        self.assertIn('Its cause is not one the board knows: a fixing agent, board-fix-the-prs-1202, was started at '
                      '8:07 PM (started it).', html)
        self.assertNotIn('nobody', html)

    def test_all_read_says_nothing(self):
        fine = {'herdr': dict(s.FEEDS['herdr'], agent=None)}
        self.assertEqual(bf.said(s.snapshot(feeds=fine), ('herdr', 'GitHub'), '<div></div>'), '<div></div>')


class Errors(unittest.TestCase):
    def test_each_other_problem_is_said_once_and_escaped(self):
        html = bf.errors_html(s.snapshot(errors=['Running check: could not read (<x>)', 'Two maps are labelled']))
        self.assertEqual(html, '<div class="errors"><p>Running check: could not read (&lt;x&gt;)</p>'
                               '<p>Two maps are labelled</p></div>')
        self.assertEqual(bf.errors_html(s.snapshot()), '')


if __name__ == '__main__':
    unittest.main()
