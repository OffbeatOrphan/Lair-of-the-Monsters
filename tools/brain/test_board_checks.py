"""Tests for board_checks.py, the status board's Checks part (#496, #501, #508): the running check read from its
folder's progress.log and the process list, the indexer allowance read from files alone, and the Checks section drawn
from them. No network, no Docker.

    python3 -I -m unittest discover -s tools/brain -p 'test_board_checks.py'
"""
import contextlib
import io
import os
import shutil
import signal
import tempfile
import unittest

import board_checks as bc
import board_samples as s
import brainrun
import everydayuse
import statusboard as sb
from board_words import clock, when
from test_everydayuse import EverydayDocker, download, line, search
from test_statusboard import section, text_of


def fake_proc(root, procs, btime=1764000000):
    """A /proc of `procs` ({pid: (argv, start epoch)}): each one's cmdline and the start time in its stat (clock ticks after
    boot, `btime` in /proc/stat), as Linux gives them."""
    proc = os.path.join(root, 'proc')
    os.makedirs(proc, exist_ok=True)
    with open(os.path.join(proc, 'stat'), 'w') as f:
        f.write(f'cpu  1 2 3 4\nbtime {btime}\nprocesses 9\n')
    for pid, (argv, start) in procs.items():
        os.makedirs(os.path.join(proc, str(pid)))
        with open(os.path.join(proc, str(pid), 'cmdline'), 'wb') as f:
            f.write(b'\0'.join(a.encode() for a in argv) + b'\0')
        with open(os.path.join(proc, str(pid), 'stat'), 'w') as f:
            f.write(f'{pid} (python3 x) S ' + ' '.join(['0'] * 18) + f' {int((start - btime) * bc.CLK_TCK)} 0 0\n')
    return proc


QUICK_CMD = ['/usr/bin/python3', '-I', 'tools/brain/brainrun.py', 'check', '--quick', '--rebuild-image']
FULL_CMD = ['/usr/bin/python3', '-I', 'tools/brain/brainrun.py', 'check', '--full', '--standing-go']


def epoch(iso):
    return when(iso).timestamp()


def write_progress(runs, folder, lines):
    os.makedirs(os.path.join(runs, folder), exist_ok=True)
    with open(os.path.join(runs, folder, 'progress.log'), 'w') as f:
        f.write(''.join(ln + '\n' for ln in lines))


class RunningCheck(unittest.TestCase):
    """#496: while a check or a Drill-down runs, the board reads its progress file (brainrun.PROGRESS) and the process
    list: its kind and folder, titles done out of those planned, the title playing now and its step, its time so far
    and each finished title's line; when it ends, its result and exit."""

    def test_the_board_reads_a_check_folder_as_brainrun_writes_it(self):
        from test_quickcheck import CheckWorld, check_cfg, run_check
        cfg, seen = check_cfg(self), {}
        start = epoch('2026-11-25T09:59:00Z')  # the command started a minute before its folder: the preflight
        proc = fake_proc(tempfile.mkdtemp(dir=cfg['runs_root']), {4242: (QUICK_CMD, start)})

        class Watched(CheckWorld):
            def check_visit(self, kind, vid, pause_s, step=None):
                if vid == 'tt0000003':
                    seen['old film'] = bc.read_check(cfg['runs_root'], proc)
                return super().check_visit(kind, vid, pause_s, step)
        code, out = run_check(cfg, Watched())
        self.assertEqual(code, 0, out)
        now = seen['old film']
        self.assertEqual({k: now[k] for k in ('state', 'kind', 'folder', 'done', 'planned', 'titles_done', 'titles_drawn', 'title',
                                              'step', 'step_at', 'started')},
                         {'state': 'running', 'kind': 'quick check', 'folder': '2026-11-25T100000Z-quick-check', 'done': 2,
                          'planned': 5, 'titles_done': 2, 'titles_drawn': 5, 'title': 'Old Film', 'step': 'list',
                          'step_at': '2026-11-25T10:00:40Z', 'started': '2026-11-25T09:59:00Z'})
        self.assertEqual(now['lines'], ['10:00:40 [2/5] Second Film: video list 2.0 s start 3.0 s',
                                        '10:00:30 [1/5] First Film: video list 2.0 s start 3.0 s'])  # newest first
        shutil.rmtree(os.path.join(proc, '4242'))  # the command has ended
        ended = bc.read_check(cfg['runs_root'], proc, now=epoch('2026-11-25T10:05:00Z'))
        self.assertEqual({k: ended[k] for k in ('state', 'result', 'exit', 'ended', 'ended_at')},
                         {'state': 'ended', 'result': 'pass', 'exit': 0, 'ended': 'Pass: 0 fails in 5 titles (5 gave the right video, 0 had nothing to show).',
                          'ended_at': '2026-11-25T10:01:10Z'})
        self.assertEqual(len(ended['lines']), 5)

    def test_before_its_folder_the_check_is_in_its_preflight_or_building_the_image(self):
        with tempfile.TemporaryDirectory() as d:
            runs = os.path.join(d, 'runs')
            write_progress(runs, '2026-12-02T181851Z-quick-check', [  # the last check, ended before this one started
                '18:18:51 [0/?] quick check started', '18:19:59 [5/5] ended: pass, exit 0: Pass: 0 fails in 5 titles (5 gave the right video, 0 had nothing to show).'])
            proc = fake_proc(d, {4242: (FULL_CMD, epoch('2026-12-02T23:40:00Z'))})
            now = bc.read_check(runs, proc, now=epoch('2026-12-02T23:50:00Z'))
            self.assertEqual({k: now[k] for k in ('state', 'kind', 'folder', 'step', 'started', 'lines')},
                             {'state': 'starting', 'kind': 'full check', 'folder': None, 'step': 'preflight',
                              'started': '2026-12-02T23:40:00Z', 'lines': []})
            built = []

            class Archive:
                stdout = io.BytesIO()

                def wait(self):
                    pass
            brainrun.build_image('abc', '/repo', popen=lambda *a, **k: Archive(), run=lambda argv, **k: built.append(argv))
            os.makedirs(os.path.join(proc, '4250'))
            with open(os.path.join(proc, '4250', 'cmdline'), 'wb') as f:  # brainrun.build_image's own docker build
                f.write(b'\0'.join(a.encode() for a in built[0]) + b'\0')
            self.assertEqual(bc.read_check(runs, proc)['step'], 'image build')
            with open(os.path.join(proc, '4250', 'cmdline'), 'wb') as f:  # another image's build is not the check's
                f.write(b'docker\0build\0-t\0' + brainrun.IMAGE.encode() + b'-old\0-\0')
            self.assertEqual(bc.read_check(runs, proc)['step'], 'preflight')

    def test_a_folder_whose_start_time_cannot_be_read_is_the_running_checks_while_it_has_no_ending(self):
        with tempfile.TemporaryDirectory() as d:
            runs = os.path.join(d, 'runs')
            write_progress(runs, '2026-13-45T100000Z-full-check', [  # its name's time is no date
                '10:00:00 [0/?] full check started', '10:00:00 [0/?] > draw', '10:00:09 [0/25] > reset'])
            proc = fake_proc(d, {4242: (FULL_CMD, epoch('2026-12-02T23:40:00Z'))})
            now = bc.read_check(runs, proc, now=epoch('2026-12-02T23:50:00Z'))
            self.assertEqual({k: now[k] for k in ('state', 'folder', 'step', 'step_at', 'folder_started', 'started')},
                             {'state': 'running', 'folder': '2026-13-45T100000Z-full-check', 'step': 'reset', 'step_at': None,
                              'folder_started': None, 'started': '2026-12-02T23:40:00Z'})
            write_progress(runs, '2026-13-45T100000Z-full-check', [
                '10:00:00 [0/?] full check started', '10:00:05 [0/?] ' + brainrun.ended_line('failed', 1, 'The draw could not be made.')])
            self.assertEqual(bc.read_check(runs, proc)['state'], 'starting')  # one that ended is an earlier check's

    def test_the_ending_line_is_read_as_brainrun_writes_it(self):
        line = brainrun.ended_line('NULL', 2, 'No verdict: drunkenslug: limit reached at 10:00')
        self.assertEqual(brainrun.read_ended(line), ('NULL', 2, 'No verdict: drunkenslug: limit reached at 10:00'))
        self.assertIsNone(brainrun.read_ended('reset kaijuflow: up'))
        self.assertEqual(brainrun.read_ended(brainrun.ENDED + 'what'), ('?', None, 'what'))  # an ending it cannot read whole

    def test_a_full_check_past_midnight_and_a_check_cut_off_without_its_ending(self):
        with tempfile.TemporaryDirectory() as d:
            runs = os.path.join(d, 'runs')
            write_progress(runs, '2026-12-02T235000Z-full-check', [
                '23:50:00 [0/?] full check started', '23:50:00 [0/?] > draw', '23:50:09 [0/25] > reset',
                '23:50:09 [0/25] titles: 0 of 20 done',
                '23:50:30 [0/25] reset kaijuflow: up', '00:07:35 [3/25] Film 12: video list 2.0 s start 3.0 s; watched 120 s',
                '00:07:35 [3/25] titles: 2 of 20 done',
                '00:07:35 [3/25] > browse: Show 104 S01E02',
                '00:07:36 [3/25] opened Show 104 S01E02 and left it: its list had 2 Sources in 1.0 s',
                '00:07:36 [3/25] > list: Film 3', '00:07:39 [3/25] > Browse pause: Film 3',
                '00:07:44 [3/25] > press of Best: Film 3', '00:10:05 [3/25] > watch: Film 3',
                '00:12:05 [3/25] > log wait: Film 3'])
            proc = fake_proc(d, {4242: (FULL_CMD, epoch('2026-12-02T23:45:00Z'))})
            now = bc.read_check(runs, proc, now=epoch('2026-12-03T00:12:30Z'))
            self.assertEqual({k: now[k] for k in ('state', 'kind', 'done', 'planned', 'title', 'step', 'step_at')},
                             {'state': 'running', 'kind': 'full check', 'done': 3, 'planned': 25, 'title': 'Film 3',
                              'step': 'log wait', 'step_at': '2026-12-03T00:12:05Z'})
            self.assertEqual(now['lines'][:2], ['00:07:36 [3/25] opened Show 104 S01E02 and left it: its list had 2 Sources in 1.0 s',
                                                '00:07:35 [3/25] Film 12: video list 2.0 s start 3.0 s; watched 120 s'])
            page = sb.page(s.snapshot(taken='2026-12-03T00:12:30Z', check=now))
            words = text_of(section(page, 'checks'))
            for said in ('Full check playing Film 3 log wait', '2 of 20 titles done · 3 of 25 plays',
                         'Film 12: video list 2.0 s start 3.0 s; watched 120 s'):
                self.assertIn(said, words)
            self.assertIn('data-since="2026-12-03T00:12:05Z"', section(page, 'checks'))  # the step's time ticks in the page
            shutil.rmtree(os.path.join(proc, '4242'))  # killed: no ending was written
            gone = bc.read_check(runs, proc, now=epoch('2026-12-03T00:11:00Z'))
            self.assertEqual((gone['state'], gone['title']), ('cut off', 'Film 3'))
            self.assertIn("didn't finish", text_of(section(sb.page(s.snapshot(check=gone)), 'checks')))

    def test_a_running_check_shows_every_finished_titles_result_and_the_allowance_used_so_far(self):
        # #512 review, Spec 3 (#501 story 53): each finished title's result, not the newest five alone, and what the
        # check has used of each indexer so far (its own folder's stand-in log; a replay costs nothing)
        with tempfile.TemporaryDirectory() as d:
            runs = os.path.join(d, 'runs')
            folder = '2026-12-02T100000Z-full-check'
            write_progress(runs, folder, ['10:00:00 [0/?] full check started', '10:00:09 [0/7] titles: 0 of 7 done']
                           + [f'10:0{i}:30 [{i}/7] Film {i}: video list 2.0 s start 3.0 s' for i in range(1, 8)])
            t = int(epoch('2026-12-02T10:05:00Z') * 1000)
            standin_log(runs, folder, [f'RECORD drunkenslug api t=search&q=x -> 200 10 bytes from=1.2.3.4 t={t}'] * 2
                        + [f'RECORD drunkenslug nzb abc -> 200 10 bytes from=1.2.3.4 t={t}',
                           f'HIT drunkenslug api t=search&q=x -> 200 10 bytes t={t}',
                           f'RECORD ninjacentral api t=movie&imdbid=1 -> 200 10 bytes from=1.2.3.4 t={t}'])
            proc = fake_proc(d, {4242: (FULL_CMD, epoch('2026-12-02T09:59:00Z'))})
            now = bc.read_check(runs, proc, now=epoch('2026-12-02T10:08:00Z'))
            self.assertEqual(now['used'], {'drunkenslug': {'search': 2, 'download': 1},
                                           'ninjacentral': {'search': 1, 'download': 0}})
            words = text_of(section(sb.page(s.snapshot(taken='2026-12-02T10:08:00Z', check=now)), 'checks'))
            for i in range(1, 8):
                self.assertIn(f'Film {i}: video list 2.0 s start 3.0 s', words)
            self.assertIn('Used so far: drunkenslug 2 searches, 1 download; ninjacentral 1 search, 0 downloads', words)

    def test_an_ended_check_says_its_result_and_exit_and_links_the_checks(self):
        ended = {'state': 'ended', 'kind': 'quick check', 'folder': '2026-12-02T120000Z-quick-check', 'started': '2026-12-02T12:00:00Z',
                 'done': 1, 'planned': 1, 'title': None, 'step': None, 'step_at': None, 'result': 'FAIL', 'exit': 4,
                 'ended': 'Fail: 1 of 1 title failed (The Witcher S01E01).', 'ended_at': '2026-12-02T12:04:00Z',
                 'lines': ['12:03:00 [1/1] The Witcher S01E01: no video list 3.1 s start 9.0 s']}
        now = section(sb.page(s.snapshot(check=ended)), 'checks')
        self.assertIn('Quick check failed Fail: 1 of 1 title failed (The Witcher S01E01).', text_of(now))
        self.assertIn('exit 4', text_of(now))
        self.assertIn('its report is in its folder', text_of(now))
        self.assertNotIn('class="check"', section(sb.page(s.snapshot(check=None)), 'checks'))  # no check folder: nothing said


    def test_only_quick_and_full_checks_are_shown(self):
        # owner, grill opening: "drill-downs do not belong"; spec #501 Checks: only quick and full checks
        drill = {'state': 'ended', 'kind': 'drill-down', 'folder': '2026-12-02T120000Z-drill-down', 'started': '2026-12-02T12:00:00Z',
                 'done': 1, 'planned': 1, 'title': None, 'step': None, 'step_at': None, 'result': 'pass', 'exit': 0,
                 'ended': 'Pass: 0 fails in 1 title.', 'ended_at': '2026-12-02T12:04:00Z', 'lines': []}
        page = section(sb.page(s.snapshot(check=drill)), 'checks')
        self.assertNotIn('class="check"', page)
        self.assertNotIn('Drill-down', text_of(page))

    def test_the_card_says_what_is_left_currently_not_today(self):
        # owner, grill round 8: "today" -> "currently"
        a = dict(s.ALLOWANCE, needs=[dict(n, fits=False, why=['lampindexer has 800 searches left today, and the check '
                                                              'may need 902: wait for its reset.']) for n in s.ALLOWANCE['needs']])
        words = text_of(section(sb.page(s.snapshot(allowance=a)), 'checks'))
        self.assertIn('Needs 902 searches from lampindexer; 800 left, freeing up from 2:00 PM tomorrow', words)
        self.assertNotIn('today', words)

class StoppedByOwner(unittest.TestCase):
    """#508: `brainrun.py stop --by-owner` stops the running check and writes "stopped by the owner" into its folder; the
    board leaves such a check out, and shows any other end without a verdict as didn't finish, with a magenta ⚠ and why."""

    def world(self, d):
        runs = os.path.join(d, 'runs')
        write_progress(runs, '2026-12-02T181851Z-quick-check', [  # an earlier check, passed
            '18:18:51 [0/?] quick check started', '18:19:59 [5/5] ended: pass, exit 0: Pass: 0 fails in 5 titles (5 gave the right video, 0 had nothing to show).'])
        write_progress(runs, '2026-12-02T234100Z-full-check', [
            '23:41:00 [0/?] full check started', '23:41:00 [0/?] > draw', '23:41:09 [0/25] titles: 0 of 20 done',
            '23:41:10 [0/25] > list: Film 1'])
        proc = fake_proc(d, {4242: (FULL_CMD, epoch('2026-12-02T23:40:00Z')),
                             4300: (['/usr/bin/python3', 'other.py'], epoch('2026-12-02T23:00:00Z'))})
        return runs, proc

    def test_stop_by_owner_marks_the_running_checks_folder_and_stops_it(self):
        with tempfile.TemporaryDirectory() as d:
            runs, proc = self.world(d)
            sent, out = [], io.StringIO()
            with contextlib.redirect_stdout(out):
                code = brainrun.stop_command(runs, proc=proc, kill=lambda pid, sig: sent.append((pid, sig)),
                                             now=lambda: epoch('2026-12-02T23:50:00Z'))
            self.assertEqual((code, sent), (0, [(4242, signal.SIGTERM)]))  # the check only, stopped as `timeout` stops it
            with open(os.path.join(runs, '2026-12-02T234100Z-full-check', brainrun.OWNER_STOP)) as f:
                self.assertEqual(f.read(), 'stopped by the owner at 2026-12-02T23:50:00Z\n')
            self.assertFalse(os.path.exists(os.path.join(runs, '2026-12-02T181851Z-quick-check', brainrun.OWNER_STOP)))
            self.assertIn('2026-12-02T234100Z-full-check', out.getvalue())
            # while it finishes its record, and after it wrote its ending as stopped, the board leaves it out
            self.assertIsNone(bc.read_check(runs, proc, now=epoch('2026-12-02T23:50:01Z')))
            write_progress(runs, '2026-12-02T234100Z-full-check', [
                '23:41:00 [0/?] full check started', '23:50:02 [0/25] ' + brainrun.ended_line('stopped', 130, 'Stopped by SIGTERM.')])
            shutil.rmtree(os.path.join(proc, '4242'))
            self.assertIsNone(bc.read_check(runs, proc, now=epoch('2026-12-02T23:51:00Z')))
            self.assertNotIn('class="check"', section(sb.page(s.snapshot(check=None)), 'checks'))
            # a new check's start is shown again
            fake_proc(d, {4400: (QUICK_CMD, epoch('2026-12-02T23:55:00Z'))})
            self.assertEqual(bc.read_check(runs, proc, now=epoch('2026-12-02T23:55:10Z'))['state'], 'starting')

    def test_stop_in_the_preflight_marks_nothing_and_no_check_says_so(self):
        with tempfile.TemporaryDirectory() as d:
            runs, proc = self.world(d)
            shutil.rmtree(os.path.join(proc, '4242'))
            fake_proc(d, {4500: (QUICK_CMD, epoch('2026-12-02T23:59:00Z'))})  # after the newest folder: in its preflight
            sent, out = [], io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(brainrun.stop_command(runs, proc=proc, kill=lambda pid, sig: sent.append(pid)), 0)
            self.assertEqual(sent, [4500])
            self.assertEqual([n for n in os.listdir(os.path.join(runs, '2026-12-02T234100Z-full-check'))], ['progress.log'])
            shutil.rmtree(os.path.join(proc, '4500'))
            with contextlib.redirect_stdout(out):
                self.assertEqual(brainrun.stop_command(runs, proc=proc, kill=lambda pid, sig: sent.append(pid)), 1)
            self.assertIn('No check is running', out.getvalue())

    def test_stop_needs_by_owner(self):
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            brainrun.main(['stop'])
        self.assertIn('--by-owner', err.getvalue())


class DidNotFinish(unittest.TestCase):
    """#508: a check that ended without a verdict and was not stopped by the owner (the cap rule, a failure, a stop by
    Ctrl-C or `timeout`, or killed before its ending) shows as didn't finish, with a magenta ⚠ and why; a pass a gold
    coin, a fail a red ✕."""

    def ended(self, result, code, headline):
        with tempfile.TemporaryDirectory() as d:
            runs = os.path.join(d, 'runs')
            write_progress(runs, '2026-12-02T234100Z-full-check', [
                '23:41:00 [0/?] full check started', '23:41:10 [0/25] > list: Film 1',
                '23:50:02 [1/25] ' + brainrun.ended_line(result, code, headline)])
            got = bc.read_check(runs, fake_proc(d, {}), now=epoch('2026-12-02T23:55:00Z'))
            return section(sb.page(s.snapshot(taken='2026-12-02T23:55:00Z', check=got)), 'checks')

    def test_an_end_without_a_verdict_did_not_finish_and_says_why(self):
        for result, code, headline in (('NULL', 2, 'No verdict: drunkenslug: limit reached at 23:50.'),
                                       ('stopped', 130, 'Stopped by SIGTERM in the plays after 1 of 25 plays.'),
                                       ('failed', 1, 'The check failed: the stand-in did not start.')):
            page = self.ended(result, code, headline)
            self.assertIn('<span class="ico broke" aria-hidden="true"><svg', page)
            self.assertIn(f"Full check didn't finish {headline}", text_of(page))
            self.assertNotIn('class="ico coin"', page)

    def test_a_check_cut_off_did_not_finish_and_says_why(self):
        cut = dict(s.CHECK, state='cut off')
        page = section(sb.page(s.snapshot(check=cut)), 'checks')
        self.assertIn('class="ico broke"', page)
        self.assertIn("Full check didn't finish Its command is gone and it wrote no ending: no report, no verdict "
                      '(killed, or the machine stopped).', text_of(page))

    def test_a_pass_is_a_gold_coin_and_a_fail_a_red_cross(self):
        passed = self.ended('pass', 0, 'Pass: 0 fails in 20 titles.')
        self.assertIn('class="ico coin"', passed)
        self.assertIn('Full check passed Pass: 0 fails in 20 titles.', text_of(passed))
        failed = self.ended('FAIL', 4, 'Fail: 1 of 20 titles failed (Film 1).')
        self.assertIn('class="ico cross"', failed)
        self.assertIn('Full check failed Fail: 1 of 20 titles failed (Film 1).', text_of(failed))
        css = sb.page(s.snapshot())
        self.assertIn('.ico.broke{color:var(--magenta)', css)
        self.assertIn('.ico.cross{color:var(--red)', css)


def standin_log(runs, folder, lines):
    os.makedirs(os.path.join(runs, folder, 'logs'), exist_ok=True)
    with open(os.path.join(runs, folder, 'logs', 'standin.log'), 'w') as f:
        f.write('stand-in record list=check on 0.0.0.0:1340\n' + ''.join(ln + '\n' for ln in lines))


class AllowanceWorld(unittest.TestCase):
    """The test copies, the key file's limits and the checks' requests the allowance is read from."""

    def setUp(self):
        from test_settings import make_copies, put_limits
        self.td = make_copies(self, enabled=('ninjacentral', 'drunkenslug'), disabled=('althub',))
        put_limits(os.path.join(self.td, 'indexers.json'), {'ninjacentral': (2000, 450), 'drunkenslug': (1000, 100),
                                                             'althub': (500, 50)})
        self.runs = os.path.join(os.path.dirname(self.td), 'runs')
        t = int(epoch('2026-12-02T20:00:00Z') * 1000)
        early = int(epoch('2026-12-02T01:30:00Z') * 1000)  # the oldest search still in the last 24 hours at 23:50
        standin_log(self.runs, '2026-12-02T013000Z-quick-check',
                    [f'RECORD ninjacentral api t=movie&imdbid=1 -> 200 10 bytes from=1.2.3.4 t={early}',
                     f'RECORD ninjacentral api t=movie&imdbid=1 -> 200 10 bytes from=1.2.3.4 t={early - 2 * 3600 * 1000}'])
        standin_log(self.runs, '2026-12-02T200000Z-quick-check',
                    [f'RECORD drunkenslug api t=search&q=x -> 200 10 bytes from=1.2.3.4 t={t}'] * 200
                    + [f'RECORD ninjacentral api t=movie&imdbid=1 -> 200 10 bytes from=1.2.3.4 t={t}'] * 3
                    + [f'RECORD ninjacentral nzb abc -> 200 10 bytes from=1.2.3.4 t={t}',
                       f'HIT ninjacentral api t=movie&imdbid=1 -> 200 10 bytes t={t}',  # a replay costs nothing
                       f'RECORD althub api t=search&q=x -> 200 10 bytes from=1.2.3.4 t={t}'])

    def read(self, docker=None):
        import socket
        from unittest import mock
        with mock.patch.object(socket, 'socket', side_effect=AssertionError('the allowance asked the network')):
            return bc.read_allowance(self.td, self.runs, now=epoch('2026-12-02T23:50:00Z'),
                                     docker=docker or EverydayDocker(state='exited'))


class Allowance(AllowanceWorld):
    """#496: each switched-on indexer's searches and downloads (Used, Limit, Left, its reset), read as `brainrun.py usage`
    reads them, and what a quick and a full check need with whether each fits, as the preflight judges it; no request."""

    def test_each_switched_on_indexers_used_limit_and_left_and_what_each_check_needs(self):
        got = self.read()
        self.assertIsNone(got['problem'])
        self.assertEqual([(r['name'], r['backup'], r['search'], r['download'], r['reset'], r['frees']) for r in got['rows']], [
            ('ninjacentral', False, {'used': 4, 'limit': 2000, 'left': 1996}, {'used': 1, 'limit': 450, 'left': 449},
             'rolling: the last 24 hours', {'search': '2026-12-03T01:30:00Z', 'download': '2026-12-03T20:00:00Z'}),
            ('drunkenslug', False, {'used': 200, 'limit': 1000, 'left': 800}, {'used': 0, 'limit': 100, 'left': 100},
             'rolling: the last 24 hours', {'search': '2026-12-03T20:00:00Z', 'download': None})])
        # in the key file's order; althub is switched off: left out. A rolling allowance frees up as the oldest
        # request it counts turns 24 hours old (the one at 23:30 the day before is not counted)
        quick, full = got['needs']
        self.assertEqual((quick['kind'], quick['search'], quick['download'], quick['fits'], quick['why']),
                         ('quick check', 127, 150, True, []))
        self.assertEqual((full['kind'], full['search'], full['download'], full['backup'], full['fits']),
                         ('full check', 902, 180, {'search': 182, 'download': 36}, False))
        self.assertEqual(full['why'], ['drunkenslug has 800 searches left today, and the check may need 902: wait for its '
                                       'reset (brainrun.py usage shows the allowance).'])
        page = sb.page(s.snapshot(taken='2026-12-02T23:50:00Z', allowance=got, check=None))
        words = text_of(section(page, 'checks'))
        early, late = clock('2026-12-03T01:30:00Z'), clock('2026-12-03T20:00:00Z') + ' tomorrow'  # the day, US Central (look of #656)
        for said in ('Indexer Searches left Downloads left Frees up',  # the prototype's words (#512, item 7)
                     f'drunkenslug 800 of 1,000 100 of 100 from {late}, bit by bit (the last 24 hours count)',
                     f'ninjacentral 1,996 of 2,000 449 of 450 from {early}, bit by bit (the last 24 hours count)',
                     'Quick check ✓ Fits now Indexer May use Left after',
                     f'Full check ✕ Does not fit now Needs 902 searches from drunkenslug; 800 left, freeing up from {late}'):
            self.assertIn(said, words)
        for gone in ('counts this machine only', 'brainrun.py usage counts it', 'The indexers switched on'):
            self.assertNotIn(gone, words)  # no explanation (owner, grill round 8; #512, item 7)
        self.assertNotIn('meter', section(page, 'checks').split('id="allowance"')[1])  # no bars by the indexers (owner, round 8)
        self.assertEqual(bc._frees_words({'frees': {'search': None, 'download': None}}, '2026-12-02T23:50:00Z'), 'nothing counted: all of it is free')

    def test_each_card_says_what_the_check_may_use_of_each_indexer_and_what_would_be_left_after(self):
        """#508: left after = left minus what the check may use; searches of each indexer, downloads up to the check's
        need from any one of them (they are shared), a backup indexer its own part."""
        quick, full = self.read()['needs']
        self.assertEqual([(u['name'], u['backup'], u['search'], u['download']) for u in quick['use']], [
            ('ninjacentral', False, {'use': 127, 'left': 1996, 'after': 1869}, {'use': 150, 'left': 449, 'after': 299}),
            ('drunkenslug', False, {'use': 127, 'left': 800, 'after': 673}, {'use': 100, 'left': 100, 'after': 0})])
        self.assertEqual([(u['name'], u['search'], u['download']) for u in full['use']], [
            ('ninjacentral', {'use': 902, 'left': 1996, 'after': 1094}, {'use': 180, 'left': 449, 'after': 269}),
            ('drunkenslug', {'use': 902, 'left': 800, 'after': -102}, {'use': 100, 'left': 100, 'after': 0})])
        cards = section(sb.page(s.snapshot(taken='2026-12-02T23:50:00Z', allowance=self.read(), check=None)), 'checks')
        quick_card, full_card = cards.split('data-card="quick check"')[1].split('data-card="full check"')
        self.assertIn('Fits now', text_of(quick_card))
        for said in ('Indexer May use Left after', 'ninjacentral 127 searches, up to 150 downloads 1,869 searches, 299 downloads',
                     'drunkenslug 127 searches, up to 100 downloads 673 searches, 0 downloads'):
            self.assertIn(said, text_of(quick_card))
        self.assertIn('Does not fit now', text_of(full_card))
        self.assertIn('drunkenslug 902 searches, up to 100 downloads 102 searches short',
                      text_of(full_card))
        self.assertIn('<span class="nw">1,869 searches,</span> <span class="nw">299 downloads</span>', quick_card)  # a number never wraps from its unit
        for gone in ('of each indexer', 'brainrun.py'):  # review-all-1 fix 4: said once, no note for agents
            self.assertNotIn(gone, text_of(cards))

    def test_a_backup_indexers_card_row_is_its_own_part(self):
        from test_settings import make_copies, put_limits
        self.td = make_copies(self, enabled=('ninjacentral', 'drunkenslug'), backups=('drunkenslug',))
        put_limits(os.path.join(self.td, 'indexers.json'), {'ninjacentral': (2000, 450), 'drunkenslug': (1000, 100)})
        quick, _ = self.read()['needs']
        self.assertEqual([(u['name'], u['backup'], u['search']['use'], u['download']['use']) for u in quick['use']],
                         [('ninjacentral', False, 127, 150), ('drunkenslug', True, 27, 30)])
        words = text_of(section(sb.page(s.snapshot(allowance=self.read())), 'checks'))
        self.assertIn('drunkenslug (backup) 27 searches, 30 downloads 773 searches, 70 downloads', words)

    def test_a_clock_reset_says_when_it_last_reset_and_a_backup_its_part(self):
        from test_settings import make_copies, put_limits
        self.td = make_copies(self, enabled=('ninjacentral', 'drunkenslug'), backups=('drunkenslug',))
        put_limits(os.path.join(self.td, 'indexers.json'), {'ninjacentral': (2000, 450)}, reset='04:00')
        put_limits(os.path.join(self.td, 'indexers.json'), {'drunkenslug': (1000, 100)})
        got = self.read()
        rows = {r['name']: r for r in got['rows']}
        self.assertEqual((rows['ninjacentral']['reset'], rows['ninjacentral']['frees']),
                         ('daily at 04:00 UTC, last at 2026-12-02T04:00:00Z', None))  # it all frees up at its reset
        self.assertTrue(rows['drunkenslug']['backup'])
        words = text_of(section(sb.page(s.snapshot(allowance=got)), 'checks'))
        self.assertIn('drunkenslug (backup)', words)
        self.assertIn('ninjacentral 1,997 of 2,000 449 of 450 all of it at 10:00 PM, every day', words)  # its 04:00 UTC reset
        self.assertIn('drunkenslug (backup) 182 searches, 36 downloads', words)

    def test_limits_that_cannot_be_read_are_said_in_one_sentence(self):
        os.remove(os.path.join(self.td, 'indexers.json'))
        got = self.read()
        self.assertIn('There is no key file yet', got['problem'])
        self.assertIn('There is no key file yet', text_of(section(sb.page(s.snapshot(allowance=got)), 'checks')))


OLD = line('2026-12-01T09:00:00', 'up')  # the everyday KaijuFlow's log goes back past the last 24 hours


class EverydayKaijuFlow(AllowanceWorld):
    """#650 (spec #647, stories 53 and 54): the allowance counts the everyday KaijuFlow's use or says it is not counted,
    and a check's card says what is in the way."""

    def setUp(self):
        super().setUp()
        shutil.rmtree(self.runs)  # no check asked anything: only the everyday KaijuFlow did

    def page(self, docker, check=None):
        self.got = self.read(docker)
        self.assertEqual({c[1] for c in docker.commands} - {'ps', 'logs'}, set())  # it only reads
        part = section(sb.page(s.snapshot(taken='2026-12-02T23:50:00Z', allowance=self.got, check=check)), 'checks')
        return text_of(part.split('id="allowance"')[1])

    def test_running_and_counted(self):
        words = self.page(EverydayDocker(log=OLD + search('2026-12-02T10:00:00') * 3 + download('2026-12-02T11:00:00')))
        for said in (f"ninjacentral 1,997 of 2,000 449 of 450 from {clock('2026-12-03T10:00:00Z')} tomorrow, bit by bit",
                     'drunkenslug 1,000 of 1,000 100 of 100 nothing counted: all of it is free',
                     'Your everyday KaijuFlow is counted too: 3 searches, 1 download.',
                     "Quick check ✕ Can't start now Your everyday KaijuFlow is running: a check needs it stopped first"):
            self.assertIn(said, words)
        self.assertNotIn('Fits now', words)
        self.assertEqual(self.got['needs'][0]['use'][0]['search'], {'use': 127, 'left': 1997, 'after': 1870})

    def test_not_known_is_never_all_free(self):
        words = self.page(EverydayDocker(log=search('2026-12-02T10:00:00')))
        self.assertIn('ninjacentral up to 2,000 of 2,000 up to 450 of 450 not known', words)
        self.assertIn("Your everyday KaijuFlow is not counted: its log doesn't go back far enough.", words)
        self.assertNotIn('free', words)

    def test_not_running_still_counts_what_it_used_and_a_check_fits(self):
        words = self.page(EverydayDocker(state='exited', log=OLD + search('2026-12-02T10:00:00')))
        self.assertIn('Your everyday KaijuFlow is counted too: 1 search, 0 downloads.', words)
        self.assertIn('Quick check ✓ Fits now', words)
        self.assertNotIn('is running', words)

    def test_not_running_and_not_known_fits_by_what_is_counted(self):
        words = self.page(EverydayDocker(state=None))
        self.assertIn('Your everyday KaijuFlow is not counted: Docker has no log of it.', words)
        self.assertIn('Quick check ✓ Fits now, going by what is counted', words)
        self.assertNotIn('free', words)

    def test_not_counted_the_cards_give_no_number_as_sure(self):  # the look of #647's review
        a = s.snapshot()['allowance']
        a['everyday']['why'] = 'Docker has no log of it'
        words = text_of(section(sb.page(s.snapshot(check=None, allowance=a)), 'checks'))
        self.assertIn('lampindexer 127 searches, up to 100 downloads up to 673 searches, 0 downloads', words)
        self.assertIn('Needs 902 searches from lampindexer; up to 800 left, freeing up from 2:00 PM tomorrow', words)
        self.assertIn('up to 100 downloads at least 102 searches short , 0 downloads', words)
        a['needs'][1]['why'] = ['The indexers have 100 downloads left today between them (lampindexer 100), and the check may need 180: wait.']
        self.assertIn('The indexers have up to 100 downloads left now between them (lampindexer up to 100), and the check may need 180',
                      text_of(section(sb.page(s.snapshot(check=None, allowance=a)), 'checks')))

    def test_docker_that_cannot_be_read_is_in_the_way_as_the_preflight_says(self):
        for docker in (EverydayDocker(gone=True), EverydayDocker(fail={'ps': 'Cannot connect'})):
            words = self.page(docker)
            self.assertIn("Quick check ✕ Can't start now Docker can't be read, so nothing says whether your everyday "
                          'KaijuFlow is running', words)
            self.assertNotIn('Fits now', words)
            self.assertNotIn('free', words)

    def test_a_check_that_is_running_is_in_the_way_of_the_next(self):
        words = self.page(EverydayDocker(state='exited'), check=dict(s.CHECK, state='running'))
        self.assertIn("Quick check ✕ Can't start now A check is running.", words)
        self.assertIn('Quick check ✓ Fits now', self.page(EverydayDocker(state='exited'), check=dict(s.CHECK, state='cut off')))

    def test_what_is_in_the_way_comes_before_what_does_not_fit(self):
        words = self.page(EverydayDocker(log=OLD + search('2026-12-02T10:00:00', 'DrunkenSlug') * 200))
        full = words.split('Full check')[1]
        self.assertIn("✕ Can't start now Your everyday KaijuFlow is running", full)
        self.assertIn('Needs 902 searches from drunkenslug; 800 left', full)

    def test_the_board_itself_reads_it(self):
        docker = EverydayDocker(log=OLD + search('2026-12-02T10:00:00'))
        gather = sb.Gatherer(run_gh=None, clock=lambda: epoch('2026-12-02T23:50:00Z'), test_dir=self.td, runs=self.runs,
                             proc=self.runs, docker=docker)
        self.assertTrue(bc.gather(gather)['allowance']['everyday']['running'])
        self.assertIs(sb.service_gatherer().docker, everydayuse.docker)


if __name__ == '__main__':
    unittest.main()
