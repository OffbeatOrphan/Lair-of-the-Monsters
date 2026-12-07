"""Tests for statusboard.py, the status board's shell (#479, #501): the page from a fixed snapshot (board_samples.py,
made up), the gatherer running the real readers into a snapshot and the page builder on it, the in-place update and
the server. Each part has its own tests (test_board_*.py).

    python3 -I -m unittest discover -s tools/brain -p 'test_statusboard.py'
"""
import colorsys
import contextlib
import copy
import html
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

import board_checks
import board_quest
import board_samples as s
import board_snapshot as bs
import board_feeds
import kf_agent_record
import kf_state
import milestone
import statusboard as sb


def text_of(fragment):
    """The visible words of an HTML fragment, tags, styles and scripts dropped and spaces folded."""
    fragment = re.sub(r'<(style|script)\b.*?</\1>', ' ', fragment, flags=re.S)
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', fragment)).split())


def section(page, sid):
    m = re.search(rf'<section[^>]*\bid="{sid}"[^>]*>(.*?)</section><!--{sid}-->', page, re.S)
    if not m:
        raise AssertionError(f'no section {sid!r} on the page')
    return m.group(1)


class PageFromSnapshot(unittest.TestCase):
    """#504: the page from the sample snapshot holds each new fact in its part, in the owner's order, and nothing the
    owner cut."""

    @classmethod
    def setUpClass(cls):
        cls.page = sb.page(s.snapshot())

    def test_sections_in_order(self):
        order = [m.group(1) for m in re.finditer(r'<section[^>]*\bid="([a-z-]+)"', self.page)]
        self.assertEqual(order, ['quest', 'waits', 'side', 'fixes', 'chores', 'agents', 'checks'])

    def test_each_new_fact_is_in_its_section(self):
        quest = text_of(section(self.page, 'quest'))
        for said in ('Main quest', 'The Lantern release', 'Path 1', 'Path 2', 'The token bucket', 'Retry on a busy answer',
                     'Barrier · lifts when #812 The token bucket is done',
                     'Barrier lifted · #801 A cache for the lookups is done', 'The lamp fixes the release needs',
                     'Then: an agent does it.', 'work on #821',
                     'Building the token bucket',  # the now-file's objective
                     'The cache layer merged this morning, so the token bucket could start.'):
            self.assertIn(said, quest)
        self.assertIn('<code>work on #821</code>', section(self.page, 'quest'))
        agents = text_of(section(self.page, 'agents'))
        for said in ('build-812', 'Building #812: the token bucket', 'working', 'review-831', 'asking you', 'build-801',
                     'finished', 'Slice 2 of 4: the refill test passes'):
            self.assertIn(said, agents)
        side = text_of(section(self.page, 'side'))
        self.assertIn('Stuck: it conflicts with main and its checks failed. No one is on it. An agent does it. Say: fix PR #831',
                      text_of(section(self.page, 'fixes')))
        for said in ('#850 Tidy the lamp test names',
                     '#851 Spell the wick sizes one way'):
            self.assertIn(said, side)
        chores = text_of(section(self.page, 'chores'))
        self.assertIn('Delete the merged branches Say in any session: delete the 37 merged branches (#860)', chores)
        checks = text_of(section(self.page, 'checks'))
        for said in ('Full check', '2 of 20 titles done', 'Film 3', 'lampindexer', "Quick check ✕ Can't start now A check is running.",
                     'lampindexer 127 searches, up to 100 downloads 673 searches, 0 downloads', '102 searches short'):
            self.assertIn(said, checks)

    def test_waits_on_you_and_the_strip(self):
        waits = text_of(section(self.page, 'waits'))
        self.assertIn('review-831', waits)  # an agent asking
        self.assertNotIn('#820', waits)  # a lead session is on #812: the objective is #812, which needs nobody's go
        no_lead = text_of(section(sb.page(s.snapshot(now=None)), 'waits'))
        self.assertIn('#820 Which lamps the release needs', no_lead)  # no lead: the paths' objective, which needs the owner
        self.assertIn('work on #820', no_lead)
        strip = re.search(r'<div class="strip"[^>]*>(.*?)</div><!--strip-->', self.page, re.S)
        self.assertIsNotNone(strip)
        self.assertLess(self.page.index('class="strip"'), self.page.index('id="quest"'))  # at the very top
        quiet = sb.page(s.snapshot(agents=[a for a in s.AGENTS if a['status'] != 'asking'], quest=s.NO_MILESTONE))
        self.assertNotIn('class="strip"', quiet)
        self.assertIn('Nothing right now.', text_of(section(quiet, 'waits')))
        waiting = sb.page(s.snapshot(now=s.NOW_WAITS, agents=[], quest=s.NO_MILESTONE))
        self.assertIn('Say go in the lead session to start the review.', text_of(waiting.split('id="quest"')[0]))
        paused = sb.page(s.snapshot(now=s.NOW_PAUSED, agents=[], quest=s.NO_MILESTONE))
        self.assertIn('paused by you: say go to carry on', text_of(paused.split('id="quest"')[0]))

    def test_the_owner_cut_sections_are_gone(self):
        words = text_of(self.page)
        for gone in ('What to type next', 'Held back, and free to go', 'The pipeline of work', 'The specs and their tickets',
                     'The road to the Beta', 'What happened today', 'Right now', 'wait on you', 'tickets held back',
                     'free for an agent', 'open PRs', 'from another map', 'The handoff note says'):
            self.assertNotIn(gone, words)
        for gone in ('class="nav"', 'class="key"', 'class="figs"', 'id="held"', 'id="pipeline"', 'id="specs"', 'id="road"',
                     'id="today"', 'class="dag'):
            self.assertNotIn(gone, self.page)
        self.assertNotIn('frontier', self.page.lower())

    def test_light_only_about_18_px_no_sideways_scroll(self):
        self.assertIn('color-scheme:light', self.page)
        self.assertNotIn('light-dark(', self.page)
        self.assertNotIn('prefers-color-scheme', self.page)
        self.assertRegex(self.page, r'body\{[^}]*font:18px')
        self.assertRegex(self.page, r'(html|body)[^{]*\{[^}]*overflow-x:clip')
        self.assertNotIn('…', self.page)  # nothing cut off
        self.assertNotIn('line-clamp', self.page)

    def test_no_orange_yellow_or_purple(self):
        self.assertNotIn('orange', self.page.lower())
        for hexa in set(re.findall(r'#([0-9a-fA-F]{6})\b', self.page)):
            r, g, b = (int(hexa[i:i + 2], 16) / 255 for i in (0, 2, 4))
            h, lum, sat = colorsys.rgb_to_hls(r, g, b)
            if sat < .25 or lum > .9 or lum < .1:
                continue  # greys, near white and near black
            deg = h * 360
            if 15 <= deg <= 70:  # orange and yellow hues: only the done gold, which is the coin's (#501)
                self.assertIn(hexa.lower(), sb.GOLDS, f'#{hexa} is orange or yellow')
            self.assertFalse(260 <= deg <= 300, f'#{hexa} is purple')

    def test_times_are_12_hour_us_central(self):
        self.assertIn('8:14 PM', text_of(self.page))  # taken 02:14 UTC

    def test_everything_is_escaped(self):
        snap = s.snapshot()
        snap['agents'][0]['doing'] = '<script>alert(1)</script>'
        snap['quest']['paths'][0]['items'][0]['title'] = '<img src=x onerror=alert(2)>'
        snap['chores'][0]['say'] = '<b>x</b>'
        page = sb.page(snap)
        for raw in ('<script>alert', '<img src=x', '<b>x</b>'):
            self.assertNotIn(raw, page)

    def test_a_source_not_read_is_said_where_its_facts_are_shown(self):
        page = sb.page(s.snapshot())  # the sample: GitHub not read since 8:02 PM
        said = "Couldn't read GitHub since 8:02 PM: HTTP 502. Showing what it said at 8:00 PM."
        self.assertIn(said, text_of(section(page, 'quest')))
        self.assertIn(said, text_of(section(page, 'side')))
        self.assertNotIn(said, text_of(section(page, 'agents')))
        self.assertNotIn("Couldn't read", text_of(sb.page(s.snapshot(feeds={}))))
        self.assertIn('could not read (x)', text_of(sb.page(s.snapshot(errors=['Running check: could not read (x)']))))

    def test_no_milestone_and_a_quest_not_read_yet(self):
        self.assertIn('No Milestone is set', text_of(section(sb.page(s.snapshot(quest=s.NO_MILESTONE, now=None)), 'quest')))
        self.assertIn('not read yet', text_of(section(sb.page(s.snapshot(quest=None, now=None)), 'quest')))

    def test_four_paths_and_every_state(self):
        quest = section(sb.page(s.snapshot(quest=s.FOUR_PATHS)), 'quest')
        self.assertEqual(re.findall(r'data-path="(\d+)"', quest), ['1', '2', '3', '4'])
        self.assertEqual(set(re.findall(r'data-state="([a-z-]+)"', quest)) - {'objective'}, set(bs.STATES) - {bs.NEXT})  # a side quest's only


class FakeGh:
    """Answers the board's gh calls with the sample tracker answer (board_samples.GRAPHQL, made up); `fail` makes every
    call fail as gh does when GitHub answers 502. `queries` keeps each GraphQL query asked."""

    def __init__(self):
        self.calls, self.fail, self.queries, self.answer = 0, False, [], s.GRAPHQL

    def __call__(self, args):
        self.calls += 1
        if self.fail:
            raise sb.GhError(self.fail if isinstance(self.fail, str) else 'HTTP 502')
        if args[:2] == ['repo', 'view']:
            return json.dumps({'owner': {'login': 'o'}, 'name': 'r'})
        assert args[:2] == ['api', 'graphql'], args
        self.queries.append(next(a[len('query='):] for a in args if a.startswith('query=')))
        if 'i880: ' in self.queries[-1]:  # the ticket a map piece waits on, off every path (board_quest)
            return json.dumps({'data': {'i880': {'issue': s.MAP_EXTRA[880]}}})
        return json.dumps(self.answer)


class GatherTheWholeBoard(unittest.TestCase):
    """The gatherer the server runs, with the real readers, on a fake gh, a fake herdr, a notes folder and a fake /proc:
    the page drawn from its snapshot holds their facts, and a failed read keeps them with the time they were read."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        d = self.dir.name
        os.makedirs(os.path.join(d, 'runs'))
        proc = os.path.join(d, 'proc', '4242')
        os.makedirs(proc)
        with open(os.path.join(proc, 'cmdline'), 'wb') as f:
            f.write(b'/usr/bin/python3\0-I\0tools/brain/brainrun.py\0check\0--full\0')
        os.makedirs(os.path.join(d, 'proc', '4243'))
        with open(os.path.join(d, 'proc', '4243', 'cmdline'), 'wb') as f:
            f.write(b'vim\0tools/brain/brainrun.py\0')  # an editor on the file is not a check
        os.makedirs(os.path.join(d, 'build', 'wt-1'))
        with open(os.path.join(d, 'build', 'review-1-progress.md'), 'w') as f:
            f.write('- read the PR\n- second pass: two findings\n')
        kf_agent_record.write(d, {'name': 'review-1', 'ticket': 831, 'report': os.path.join(d, 'build', 'review-1.md'),
                                  'cwd': os.path.join(d, 'build', 'wt-1'), 'started': '2026-12-03T02:00:00Z'})
        self.clock = [1796264040.0]  # 2026-12-03T02:14:00Z, 8:14 PM US Central
        self.gh = FakeGh()
        wt = os.path.join(d, 'build', 'wt-1')
        self.listing = {'result': {'agents': [{'name': 'review-1', 'agent_status': 'blocked', 'cwd': wt,
                                               'terminal_title_stripped': 'Reviewing PR #831'}]}}
        self.herdr_fails = 0  # herdr's next answers that fail
        self.started = []  # the fixing agents started (#511)
        self.gather = sb.Gatherer(run_gh=self.gh, clock=lambda: self.clock[0], list_agents=self.herdr,
                                  list_worktrees=lambda: {wt: 'review-1'},
                                  test_dir=os.path.join(d, 'td'), notes=d, runs=os.path.join(d, 'runs'),
                                  proc=os.path.join(d, 'proc'), fixes=os.path.join(d, 'state', 'fixes.json'),
                                  start_agent=lambda p: self.started.append(p) or 'started it')

    def herdr(self):
        if self.herdr_fails:
            self.herdr_fails -= 1
            raise OSError('herdr: connection refused')
        return self.listing

    def tearDown(self):
        self.dir.cleanup()

    def test_the_page_from_the_real_readers(self):
        snap = self.gather()
        self.assertEqual(snap['errors'], [])
        self.assertEqual(set(snap), set(bs.empty()))  # the written shape, every fact and nothing else
        self.assertEqual(snap['taken'], '2026-12-03T02:14:00Z')
        self.assertEqual([p['number'] for p in snap['prs']], [831, 832])
        self.assertEqual(snap['prs'][0]['ci'], 'FAILURE')
        self.assertIn('asks: repository(owner:"o",name:"r")', self.gh.queries[0])
        page = sb.page(snap)
        self.assertIn('Agent review-1 is asking you: Reviewing PR #831', text_of(section(page, 'waits')))
        self.assertIn('class="strip"', page)
        agents = text_of(section(page, 'agents'))
        self.assertIn('review-1 Reviewing PR #831 Progress just now: second pass: two findings asking you', agents)
        checks = text_of(section(page, 'checks'))
        self.assertIn('Full check starting Now: the preflight', checks)  # #496: no folder yet, so in its preflight
        self.assertIn('There is no key file yet', checks)  # this world has no test folder
        self.assertIn('quest: repository(owner:"o",name:"r"){issues(labels:["milestone:current"]', self.gh.queries[0])
        quest = section(page, 'quest')
        self.assertEqual(re.findall(r'data-path="(\d+)"', quest), ['1', '2', '3', '4'])
        for said in ('The Lantern release', '#820 Which lamps the release needs', 'Barrier lifted · #801 A cache for the '
                     'lookups is done', 'Barrier · lifts when #812 The token bucket is done', 'Then: an agent does it.',
                     '#880 The release date', 'The lamp fixes the release needs They hang on what the grilling finds.'):
            self.assertIn(said, text_of(quest))
        self.assertNotIn('(spec #800)', quest)
        self.assertIn('Reviewing PR #831', text_of(section(page, 'agents')))
        self.assertIn('Facts as of 8:14 PM', text_of(page))
        # #512 review, Standards 3: the footer says what AI the board may use, never "no AI usage"
        self.assertIn('Its only AI use: one Sonnet fixing agent at most once a problem a day, when a feed fails for a '
                      'cause it does not know.', text_of(page))
        self.assertNotIn('no AI usage', page)
        self.assertEqual((snap['side_quests'], snap['stuck_prs']), (s.SIDE_QUESTS, s.STUCK_PRS))
        self.assertEqual(snap['chores'], s.CHORES)
        self.assertIn('Available 1 #850 Tidy the lamp test names Type /side-quest 1 in a new session to accept it. #851 Spell the wick sizes one way', text_of(section(page, 'side')))
        self.assertIn('Delete the merged branches Say in any session: delete the 37 merged branches (#860) Answer the lamp shop '
                      'check-in Say in any session: the lamp shop check-in is fine (#861)', text_of(section(page, 'chores')))

    def test_gh_is_asked_once_every_two_minutes_and_a_failure_keeps_the_last_facts(self):
        first = self.gather()
        calls = self.gh.calls
        self.clock[0] += 60
        self.gather()
        self.assertEqual(self.gh.calls, calls)  # within TRACKER_EVERY: no new call
        self.gh.fail = True
        for _ in range(2):  # two failed tries: the time shown stays the time the facts were read
            self.clock[0] += sb.TRACKER_EVERY
            snap = self.gather()
        self.assertEqual(snap['errors'], [])
        github = snap['feeds']['GitHub']
        self.assertEqual((github['ok'], github['since'], github['read_at']),
                         (False, '2026-12-03T02:17:00Z', '2026-12-03T02:14:00Z'))
        self.assertEqual(snap['prs'], first['prs'])
        page = sb.page(snap)
        said = "Couldn't read GitHub since 8:17 PM: HTTP 502. Showing what it said at 8:14 PM."
        self.assertIn(said, text_of(section(page, 'quest')))
        self.assertIn(said, text_of(section(page, 'side')))
        self.assertEqual(self.started, [])  # GitHub's own trouble: waited out, no agent

    def test_a_milestone_command_makes_the_board_read_github_again_at_once(self):
        # #656 (the owner: "there is no path"): milestone.py itself run, then the board's next reads, 10 s apart
        def asked(after):
            self.clock[0] += after
            before = len(self.gh.queries)
            self.gather()
            return len(self.gh.queries) > before

        def no_maps(args):
            return json.dumps({'data': {'repository': {'l0': None, 'l1': None, 'l2': None, 'issues': {'nodes': []}}}})
        self.gather()
        self.assertFalse(asked(10))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(milestone.main(['list'], run_gh=no_maps, notes=self.gather.notes), 0)
        wrote = self.clock[0] + 5
        os.utime(kf_state.path_of(os.path.join(self.gather.notes, 'board'), 'read-again'), (wrote, wrote))
        # read at once, and again until a read began 20 s after it: GitHub's answer can lag behind a write
        self.assertEqual([asked(10) for _ in range(5)], [True, True, True, False, False])
        self.assertTrue(asked(sb.TRACKER_EVERY))
        ahead = self.clock[0] + 3600  # written while the clock was wrong: never a reason to ask without end (#656 review)
        os.utime(kf_state.path_of(os.path.join(self.gather.notes, 'board'), 'read-again'), (ahead, ahead))
        self.assertEqual([asked(10) for _ in range(5)], [False] * 5)

    def test_a_pr_whose_conflicts_github_does_not_know_yet_keeps_what_the_board_last_knew(self):
        # #653 (the audit's PR #586 came and went): after a merge to main GitHub says UNKNOWN until it has worked it out
        box = 'Stuck: it conflicts with main'

        def read(mergeable, after=sb.TRACKER_EVERY, head='a1'):
            self.clock[0] += after
            answer = copy.deepcopy(s.GRAPHQL)
            answer['data']['asks']['pullRequests']['nodes'][0].update(mergeable=mergeable, headRefOid=head)
            answer['data']['asks']['pullRequests']['nodes'][0]['commits']['nodes'][0]['commit']['statusCheckRollup']['state'] = 'SUCCESS'
            self.gh.answer = answer
            page = sb.page(self.gather())
            return text_of(section(page, 'fixes')) if 'id="fixes"' in page else ''
        self.assertNotIn(box, read('UNKNOWN'))  # nothing known yet
        self.assertIn(box, read('CONFLICTING'))
        self.assertIn(box, read('UNKNOWN'))
        self.assertIn(box, read('UNKNOWN', after=10))  # the same answer read again
        self.assertIn(box, read('UNKNOWN'))
        self.assertNotIn(box, read('UNKNOWN', head='b2'))  # a push may have fixed it (#647 review)
        self.assertNotIn(box, read('UNKNOWN', head='b2'))
        self.assertIn(box, read('CONFLICTING', head='b2'))
        self.assertNotIn(box, read('MERGEABLE'))
        self.assertNotIn(box, read('UNKNOWN'))

    def test_a_gh_login_running_out_goes_to_the_strip(self):
        self.gather()
        self.gh.fail = 'HTTP 401: Bad credentials\nTry authenticating with:  gh auth login'
        self.clock[0] += sb.TRACKER_EVERY
        calls = self.gh.calls
        snap = self.gather()
        self.assertEqual(self.gh.calls, calls + 1)  # not read again: only the owner can fix it
        strip = re.search(r'<div class="strip".*?</div>', sb.page(snap), re.S).group(0)
        self.assertIn('Waits on you: GitHub cannot be read: HTTP 401: Bad credentials', text_of(strip))
        self.assertIn('<code>! gh auth login</code>', strip)
        self.gh.fail = False
        self.clock[0] += sb.TRACKER_EVERY
        self.assertNotIn('gh auth login', sb.page(self.gather()))

    def test_github_timing_out_restarts_the_boards_reader_and_says_so(self):
        self.gather()
        answers = iter(['gh: Post "https://api.github.com/graphql": net/http: TLS handshake timeout'])
        self.gh.fail = True
        real = self.gh.__call__

        def once(args):  # the first try times out, the restarted reader's try works
            self.gh.fail = next(answers, False)
            return real(args)
        self.gather.run_gh = once
        self.gather.repo = None
        self.clock[0] += sb.TRACKER_EVERY
        snap = self.gather()
        self.assertTrue(snap['feeds']['GitHub']['ok'])
        self.assertIn('Fixed by the board: restarted its GitHub reader at 8:16 PM (it had said: gh: Post',
                      text_of(section(sb.page(snap), 'quest')))

    def test_a_check_folder_that_cannot_be_read_keeps_the_last_check_read(self):
        first = self.gather()
        self.assertEqual(first['check']['state'], 'starting')
        self.clock[0] += 60
        with mock.patch.object(board_checks, 'read_check', side_effect=ValueError("time data '2026-13-45T100000Z' does not match")):
            snap = self.gather()
        self.assertEqual(snap['check'], first['check'])
        self.assertEqual(snap['errors'], [])  # said in the Checks section, with since when (#501 story 49)
        checks = text_of(section(sb.page(snap), 'checks'))
        self.assertIn("Couldn't read the running check since 8:15 PM: ValueError: time data '2026-13-45T100000Z' does "
                      'not match. Showing what it said at 8:14 PM.', checks)
        self.assertIn('Full check starting', checks)

    def test_an_allowance_that_cannot_be_read_keeps_the_last_one_read_and_says_since_when(self):
        # #512 review, Spec 2 (#501 story 49): its facts kept, said in one line in the section showing them
        first = self.gather()
        self.clock[0] += 60
        with mock.patch.object(board_checks, 'read_allowance', side_effect=OSError('the key file is half written')):
            snap = self.gather()
        self.assertEqual(snap['allowance'], first['allowance'])
        self.assertEqual(snap['errors'], [])
        checks = text_of(section(sb.page(snap), 'checks'))
        self.assertIn("Couldn't read the allowance since 8:15 PM: OSError: the key file is half written. Showing what it "
                      'said at 8:14 PM.', checks)
        self.assertIn('There is no key file yet', checks)  # the last one read

    def test_a_part_that_fails_keeps_its_last_facts(self):
        first = self.gather()
        self.clock[0] += 60
        self.listing = None  # herdr answers nothing readable
        snap = self.gather()
        self.assertEqual(snap['agents'], first['agents'])
        self.assertEqual(snap['errors'], [])
        self.assertEqual(snap['feeds']['herdr']['since'], '2026-12-03T02:15:00Z')
        self.assertIn("Couldn't read herdr since 8:15 PM: AttributeError: 'NoneType' object has no attribute 'get'. "
                      'Showing what it said at 8:14 PM.', text_of(section(sb.page(snap), 'agents')))

    def test_herdr_not_answering_once_is_read_again_and_noted(self):
        self.gather()
        self.clock[0] += 60
        self.herdr_fails = 2  # the now-file's reader and Agent activity's first read
        snap = self.gather()
        self.assertTrue(snap['feeds']['herdr']['ok'])
        self.assertIn('Fixed by the board: read herdr again at 8:15 PM (it had said: OSError: herdr: connection refused).',
                      text_of(section(sb.page(snap), 'agents')))

    def test_an_unknown_cause_starts_one_fixing_agent_and_the_page_says_so(self):
        self.gather()
        with mock.patch.object(board_quest, 'gather', side_effect=KeyError('nodes')):
            for _ in range(30):  # half an hour of reads
                self.clock[0] += 60
                snap = self.gather()
        self.assertEqual([(p['feed'], p['error']) for p in self.started], [('the milestone', "KeyError: 'nodes'")])
        quest = text_of(section(sb.page(snap), 'quest'))
        self.assertIn("Couldn't read the milestone since 8:15 PM: KeyError: 'nodes'. Showing what it said at 8:14 PM. "
                      'Its cause is not one the board knows: a fixing agent, board-fix-the-milestone-1202, was started '
                      'at 8:20 PM (started it).', quest)

    def test_the_service_starts_fixing_agents_and_keeps_its_own_state(self):
        g = sb.service_gatherer()
        self.assertEqual((g.keep.state, g.keep.start_agent), (board_feeds.FIXES, board_feeds.kf_agent))


class Serve(unittest.TestCase):
    def test_serves_the_page_and_its_contents_on_loopback_only(self):
        state = sb.LivePage(gather=lambda: s.snapshot())
        state.refresh()
        server = sb.make_server(state, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            host, port = server.server_address
            self.assertEqual(host, '127.0.0.1')
            body = urllib.request.urlopen(f'http://127.0.0.1:{port}/').read().decode()
            self.assertIn('id="quest"', body)
            contents = urllib.request.urlopen(f'http://127.0.0.1:{port}/board').read().decode()
            self.assertEqual(contents, sb.board_html(s.snapshot()))  # what the page swaps in
            self.assertIn(f'<div id="board">{contents}</div>', body)
            stamp = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{port}/stamp').read())
            self.assertEqual(stamp, {'stamp': state.stamp, 'taken': '8:14 PM'})
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(f'http://127.0.0.1:{port}/etc/passwd')
            caught.exception.close()
            other = urllib.request.Request(f'http://127.0.0.1:{port}/', headers={'Host': 'evil.example:8479'})
            with self.assertRaises(urllib.error.HTTPError) as caught:  # a page of another site through a renamed address
                urllib.request.urlopen(other)
            self.assertEqual(caught.exception.code, 403)
            caught.exception.close()
        finally:
            server.shutdown()
            server.server_close()

    def test_the_stamp_changes_with_the_facts_not_the_time(self):
        snaps = [s.snapshot(), s.snapshot(taken='2026-12-03T02:15:00Z'), s.snapshot(chores=[])]
        live = sb.LivePage(gather=lambda: snaps.pop(0))
        stamps = []
        for _ in range(3):
            live.refresh()
            stamps.append(live.stamp)
        self.assertEqual(stamps[0], stamps[1])
        self.assertNotEqual(stamps[1], stamps[2])


# the page's script run in node with a stand-in browser: the board element, the scroll, fetch and the timers
HOOK = r"""
const vm = require('vm'), fs = require('fs');
const {script, answers} = JSON.parse(fs.readFileSync(0, 'utf8'));
const asked = [], scrolls = [], board = {innerHTML: 'old contents'};
let reloaded = false;
const win = {scrollX: 0, scrollY: 1234, scrollTo: (x, y) => scrolls.push([x, y]),
  location: {reload: () => { reloaded = true; }}};
// two specs' folds: the owner clicks #830's shut, then new contents come with both open again
const clicks = [], fold = (n, open) => ({dataset: {fold: n}, open});
let folds = [fold('830', true), fold('840', true)];
const ctx = {window: win, addEventListener: (kind, f) => clicks.push(f), location: win.location, scrollTo: win.scrollTo, setInterval: () => 0, Date, isNaN, String, Math, JSON,
  document: {getElementById: id => id === 'board' ? board : null, querySelectorAll: q => q.startsWith('details') ? folds : []},
  fetch: async url => { asked.push(url); const a = answers[url]; return {ok: true, json: async () => a, text: async () => a}; }};
vm.createContext(ctx);
vm.runInContext(script, ctx);
(async () => {
  clicks.forEach(f => f({target: {closest: q => q === 'details.mini>summary' ? {parentElement: folds[0]} : null}}));
  folds = [fold('830', true), fold('840', true)];
  const first = await win.kfNews();
  const html1 = board.innerHTML;
  const second = await win.kfNews();
  process.stdout.write(JSON.stringify({first, second, html1, asked, scrolls, reloaded, open: folds.map(f => f.open)}));
})();
"""


class InPlaceUpdate(unittest.TestCase):
    """#501, story 24: the page swaps in new contents without a reload, keeping where the owner is scrolled."""

    def test_new_facts_are_swapped_in_keeping_the_scroll(self):
        if not shutil.which('node'):
            self.fail('node is needed to run the page script (npm run check installs it)')
        script = re.search(r'<script>(.*?)</script>', sb.page(s.snapshot(), stamp='old'), re.S).group(1)
        answers = {'/stamp': {'stamp': 'new', 'taken': '8:15 PM'}, '/board': '<p>new contents</p>'}
        done = subprocess.run(['node', '-e', HOOK], input=json.dumps({'script': script, 'answers': answers}),
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout)
        self.assertEqual(got['first'], True)
        self.assertEqual(got['html1'], '<p>new contents</p>')
        self.assertEqual(got['scrolls'], [[0, 1234]])  # the scroll kept
        self.assertEqual(got['open'], [False, True])  # a spec's fold the owner clicked stays so (#656)
        self.assertFalse(got['reloaded'])
        self.assertEqual(got['second'], False)  # the same stamp again: nothing swapped
        self.assertEqual(got['asked'], ['/stamp', '/board', '/stamp'])

    def test_clicking_a_specs_fold_puts_no_tip_over_it(self):  # #656: the click focuses the summary
        script = re.findall(r'<script>(.*?)</script>', sb.page(s.snapshot()), re.S)[1]
        hook = r"""
const vm = require('vm'), on = {}, T = {style: {}}, step = {querySelector: () => ({innerHTML: 'tip'}), getBoundingClientRect: () => ({left: 0, top: 0})};
vm.runInNewContext(require('fs').readFileSync(0, 'utf8'), {document: {getElementById: () => T}, addEventListener: (k, f) => on[k] = f, innerWidth: 9, innerHeight: 9});
const focus = summary => { on.focusin({target: {closest: q => q === 'summary' ? summary : step}}); return T.style.display; };
console.log(focus(null), focus({}));"""
        done = subprocess.run(['node', '-e', hook], input=script, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.stdout.split(), ['block', 'none'], done.stderr)
