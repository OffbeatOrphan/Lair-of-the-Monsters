"""Tests for the Drill-down (#272, spec #279), through the evidence and Diagnosis seams: `brainrun.py drill` plays one
failed title again in the quick check's fake world (test_quickcheck.CheckWorld; test_evidence.FailedPlayWorld for the
captured failed play), saves the evidence folder a check saves, runs the suspected cause's confirming recipe of Clues on
it, and marks the Casebook entry proved fixed or reopened; `diagnosis.py record` writes the mark onto the entry. The
earlier check that proved the cause is the real play in fixtures/2026-11-24-diagnosis/219-witcher-read-error/; the
Casebook is a copy.
    python3 -I -m unittest discover -s tools/brain -p 'test_drill.py'
"""
import contextlib
import io
import json
import os
import subprocess
import unittest
from unittest import mock

import batchgo
import brainreport as br
import brainrun
import casebook
import diagnosis
import drill
import evidence
import indexer_standin
import pool
from test_diagnosis import HHWEB, READ_ERROR, casebook_copy, stored_check
from test_evidence import WITCHER, FailedPlayWorld, run_failed_check
from test_quickcheck import CheckWorld, check_cfg, read
from test_fixing import FakeTracker, set_field
from test_settings import make_copies, tempdir

EARLIER = '2026-11-24T070000Z-quick-check'  # the check that proved the cause on the Witcher (stored_check's name)
# the title as the earlier evidence folder names it (the captured run kept no draw, so no date)
TITLE = ['series', 'tt5180504:1:1', 'The Witcher S01E01', 'popular-episode', None]


def earlier_check(case, book, plays=(READ_ERROR,)):
    """A runs root holding one diagnosed check of the Witcher whose failure proved unscramble-read-error."""
    root, run_dir = stored_check(case, EARLIER, plays)
    diagnosis.diagnose_check(run_dir, diagnosis.load_index(book))
    return root


def drill_cfg(case, root, book, **kw):
    cfg = dict(check_cfg(case), runs_root=root, name='drill-down', casebook=book, tickets_dry_run=True,
               drill_title='tt5180504', drill_episode='S01E01', drill_entries=[])
    cfg.update(kw)
    return cfg


def run_drill(cfg, world):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = brainrun.drill_command(cfg, world)
    return code, out.getvalue()


def entry(book, entry_id):
    fields, sections = casebook.read_entry(os.path.join(book, entry_id + '.md'))
    return fields, sections


class ProvedFixedTest(unittest.TestCase):
    def setUp(self):
        self.book = casebook_copy(self)
        self.root = earlier_check(self, self.book)
        self.cfg = drill_cfg(self, self.root, self.book)
        self.world = CheckWorld(drawn=[WITCHER])  # the Witcher plays the right episode at once, no Source fails
        self.code, self.out = run_drill(self.cfg, self.world)
        self.folder = os.path.join(self.root, '2026-11-25T100000Z-drill-down')

    def test_it_plays_the_one_title_cold_and_live_with_the_quick_checks_verdict_and_draws_nothing(self):
        self.assertEqual(self.code, 0, self.out)
        self.assertIn('Pass: 0 fails in 1 title (1 gave the right video, 0 had nothing to show).', self.out)
        self.assertEqual(self.world.calls[:4], [('preflight',), ('reset', tuple(brainrun.testbed.check_sides())),
                                                ('open-store',), ('standin', 'record')])
        self.assertNotIn('draw', [c[0] for c in self.world.calls])
        self.assertEqual([c[1] for c in self.world.calls if c[0] == 'visit'], [WITCHER[1]])
        self.assertFalse(os.path.exists(self.cfg['ledger']))  # the title is not added to the draw ledger again
        meta = json.loads(read(self.folder, 'meta.json'))
        self.assertEqual((meta['kind'], meta['verdict'], meta['titles']), ('drill-down', 'pass', [TITLE]))
        self.assertIn('| drill-down | pass |', read(self.root, 'INDEX.md'))

    def test_it_saves_the_evidence_folder_a_check_saves_even_for_a_play_that_went_fine(self):
        ev = evidence.read(os.path.join(self.folder, evidence.DIR, '01-the-witcher-s01e01'))
        self.assertEqual((ev.meta['kind'], ev.meta['kept_because'], ev.meta['title']), ('drill-down', None, TITLE))
        self.assertEqual([s['step'] for s in ev.steps], ['indexer_page', 'list', 'search', 'play_check', 'played'])  # every step line of the play
        self.assertEqual(diagnosis.diagnose(ev.folder, diagnosis.load_index(self.book))['failures'], [])

    def test_the_suspected_cause_is_marked_proved_fixed_and_record_writes_it_on_the_entry(self):
        [mark] = json.loads(read(self.folder, diagnosis.STORED))['drill']['marks']
        self.assertEqual((mark['entry'], mark['before'], mark['result']),
                         ('unscramble-read-error', 'fixed awaiting proof', 'proved fixed'))
        self.assertEqual(mark['from'], [f'{EARLIER}/evidence/01-219-witcher-read-error'])
        self.assertIn('## Drill-down\n\n- unscramble-read-error: proved fixed: The Witcher S01E01 played with no '
                      'failure (evidence/01-the-witcher-s01e01).', read(self.folder, 'report.md'))

        diagnosis.record(self.folder, self.book)

        fields, sections = entry(self.book, 'unscramble-read-error')
        self.assertEqual(fields['status'], 'proved fixed')
        self.assertIn('- 2026-11-25: proved fixed by the Drill-down 2026-11-25T100000Z-drill-down: The Witcher S01E01 '
                      'played with no failure (evidence/01-the-witcher-s01e01). (Drill-down, #272)', sections['History'])
        self.assertEqual(casebook.problems(self.book), [])
        before = read(self.book, 'unscramble-read-error.md')
        diagnosis.record(self.folder, self.book)  # nothing is written twice
        self.assertEqual(read(self.book, 'unscramble-read-error.md'), before)

    def test_a_play_of_the_reactors_proves_nothing_of_a_cause_that_went_with_altmount(self):  # #1314
        path = os.path.join(self.book, 'unscramble-read-error.md')
        text = read(self.book, 'unscramble-read-error.md')
        with open(path, 'w') as f:
            f.write(text.replace('\nseen:\n', '\nsuperseded: 0.9.0\nseen:\n', 1))
        casebook.write_index(self.book)
        diagnosis.record(self.folder, self.book)
        fields, sections = entry(self.book, 'unscramble-read-error')
        self.assertEqual(fields['status'], 'fixed awaiting proof')
        self.assertIn('did not mark it proved fixed: The Witcher S01E01 played with no failure '
                      '(evidence/01-the-witcher-s01e01); its cause went with 0.9.0, and AltMount did not make this play',
                      sections['History'])



class InABatchTest(unittest.TestCase):
    """(#667) The title played before its fix is merged, in the batch's temporary copy: that one play is the proof, once the
    fix is in main as it was played."""
    SHA, OTHER = 'a' * 40, 'b' * 40

    def setUp(self):
        self.book, self.batches = casebook_copy(self), tempdir(self)
        self.root = earlier_check(self, self.book)
        self.folder = os.path.join(self.root, '2026-11-25T100000Z-drill-down')
        self.pr, self.main_holds, self.asked = {'state': 'MERGED', 'headRefOid': self.SHA}, True, []

    def play(self, world=None, title=('--title', 'tt5180504', '--episode', 'S01E01')):
        world = world or CheckWorld(drawn=[WITCHER])
        batchgo.write({'id': 'abc', 'commit': world.git_info()[0], 'changes': [{'pr': 1, 'sha': self.SHA}, {'pr': 2, 'sha': self.OTHER}],
                       'titles': [{'argv': list(title), 'words': 'x', 'fixes': [{'pr': 1, 'sha': self.SHA}]}]}, self.batches)
        return run_drill(drill_cfg(self, self.root, self.book, batches=self.batches), world)

    def command(self, argv, **kw):
        """gh and git, as they answer about PR #1 and main."""
        self.asked.append(argv)
        if argv[0] == 'gh':
            return subprocess.CompletedProcess(argv, 0 if self.pr else 1, json.dumps(self.pr), 'no network')
        return subprocess.CompletedProcess(argv, 1 if 'merge-base' in argv and not self.main_holds else 0, '', '')

    def record(self):
        with mock.patch.object(batchgo.subprocess, 'run', self.command):
            return diagnosis.record(self.folder, self.book)

    def status(self):
        return entry(self.book, 'unscramble-read-error')[0]['status']

    def test_one_play_in_the_copy_proves_the_fix_once_it_is_in_main_as_played(self):
        code, out = self.play()
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(read(self.folder, batchgo.PLAYED))['fixes'], [{'pr': 1, 'sha': self.SHA}])
        self.assertIn('in main', read(self.folder, 'report.md').split('## Drill-down')[-1])
        self.record()
        self.assertEqual(self.status(), 'proved fixed')
        self.assertIn('proved fixed by the Drill-down 2026-11-25T100000Z-drill-down', entry(self.book, 'unscramble-read-error')[1]['History'])

    def test_before_the_fix_is_in_main_nothing_is_written(self):
        self.play()
        before = {f: read(self.book, f) for f in os.listdir(self.book)}
        for pr, main_holds in (({'state': 'OPEN', 'headRefOid': self.SHA}, False), ({'state': 'MERGED', 'headRefOid': self.SHA}, False), (None, True)):
            with self.subTest(pr=pr):
                self.pr, self.main_holds = pr, main_holds
                with self.assertRaises(batchgo.NotYet):
                    self.record()
                self.assertEqual({f: read(self.book, f) for f in os.listdir(self.book)}, before)
        out, record = io.StringIO(), diagnosis.record
        with mock.patch.object(batchgo.subprocess, 'run', self.command), contextlib.redirect_stdout(out), \
                mock.patch.object(diagnosis, 'record', lambda folder: record(folder, self.book)):
            self.assertEqual(diagnosis.main(['diagnosis.py', 'record', self.folder]), 1)  # the command says so, with no traceback
        self.assertIn('Nothing was written', out.getvalue())

    def test_a_fix_that_changed_after_its_play_is_not_proved_by_it(self):
        for state in ('OPEN', 'MERGED', 'CLOSED'):
            with self.subTest(state=state):
                self.setUp()
                self.play()
                self.pr = {'state': state, 'headRefOid': self.SHA if state == 'CLOSED' else self.OTHER}
                self.record()
                self.assertEqual(self.status(), 'fixed awaiting proof')
                self.assertIn('did not mark it proved fixed', entry(self.book, 'unscramble-read-error')[1]['History'])

    def test_a_failed_play_proves_nothing_and_reopens_nothing(self):
        world = FailedPlayWorld()
        world.case, world.cases = self, tempdir(self)
        self.assertEqual(self.play(world)[0], brainrun.EXIT_FAILS)
        self.folder = os.path.join(self.root, '2026-11-23T191000Z-drill-down')
        [mark] = json.loads(read(self.folder, diagnosis.STORED))['drill']['marks']
        self.assertEqual((mark['result'], mark['would']), ('not marked', 'reopened'))
        self.record()
        self.assertEqual(self.status(), 'fixed awaiting proof')
        self.assertEqual(self.asked, [])  # nothing to prove: GitHub is not asked

    def test_a_batch_file_that_cannot_be_read_proves_nothing(self):
        self.play()
        with open(os.path.join(self.folder, batchgo.PLAYED), 'w') as f:
            f.write('{')
        self.record()
        self.assertEqual(self.status(), 'fixed awaiting proof')

    def test_a_title_no_change_in_the_batch_fixes_proves_nothing(self):
        self.play(title=('--title', 'tt0111161'))
        self.record()
        self.assertEqual(self.status(), 'fixed awaiting proof')


class WatchedDrillTest(unittest.TestCase):
    def test_a_full_drill_down_watches_its_play_and_a_freeze_reopens_the_cause(self):
        from test_fullcheck import FullWorld  # the full check's world: its watch, the freeze it is given
        import fullcheck
        book = casebook_copy(self)
        root = earlier_check(self, book)
        world = FullWorld(watches={WITCHER[1]: {'watched_s': 30, 'after_skip_s': None, 'freeze': {
            'phase': 'watch', 'at_s': 30, 'offset': 1, 'why': 'no bytes in 10 s'}}})
        world.plays[WITCHER[1]] = 'The.Witcher.S01E01.1080p.WEB'
        code, out = run_drill(drill_cfg(self, root, book, drill_full=True), world)
        self.assertEqual(code, brainrun.EXIT_FAILS, out)
        self.assertIn(('watch', WITCHER[1], fullcheck.WATCHED), world.calls)
        report = read(root, '2026-11-25T100000Z-drill-down', 'report.md')
        self.assertIn('- The Witcher S01E01: the video froze 30 s into the watch: no bytes in 10 s.', report)
        self.assertIn('unscramble-read-error: reopened', report)
        self.assertIn('## Check misses (a Source the health check passed that the Yamata Reactor refused or that froze)', report)
        # #496: its progress file, as a check's
        from test_quickcheck import progress_lines
        lines = progress_lines(os.path.join(root, '2026-11-25T100000Z-drill-down'))
        self.assertEqual(lines[0], '10:00:00 [0/?] drill-down started')
        self.assertIn('> watch: The Witcher S01E01', '\n'.join(lines))
        self.assertRegex(lines[-1], r'^\S+ \[1/1\] ended: FAIL, exit 4: ')


class FrozenBeforeTest(unittest.TestCase):
    """The cause was proved on a play that froze while watched: only a watched Drill-down (--full) can prove it fixed."""

    def setUp(self):
        from test_fixing import froze
        self.book = casebook_copy(self)
        self.root, run_dir = stored_check(self, EARLIER, (READ_ERROR,))
        froze(run_dir)
        diagnosis.diagnose_check(run_dir, diagnosis.load_index(self.book))

    def mark(self, **kw):
        from test_fullcheck import FullWorld
        world = FullWorld()
        world.plays[WITCHER[1]] = 'The.Witcher.S01E01.1080p.WEB'
        code, out = run_drill(drill_cfg(self, self.root, self.book, **kw), world)
        self.assertEqual(code, 0, out)
        folder = os.path.join(self.root, '2026-11-25T100000Z-drill-down')
        [mark] = json.loads(read(folder, diagnosis.STORED))['drill']['marks']
        return mark, read(folder, 'report.md')

    def test_a_drill_down_that_did_not_watch_the_play_does_not_prove_a_freeze_fixed(self):
        mark, report = self.mark()
        self.assertEqual((mark['result'], mark['would']), ('not marked', 'proved fixed'))
        self.assertIn('its failure was a freeze and this Drill-down did not watch the play (run it with --full)', report)

    def test_a_watched_drill_down_proves_it_fixed(self):
        mark, _ = self.mark(drill_full=True)
        self.assertEqual(mark['result'], 'proved fixed')


class ReopenedTest(unittest.TestCase):
    def setUp(self):
        self.book = casebook_copy(self)
        self.root = earlier_check(self, self.book)
        self.cfg = drill_cfg(self, self.root, self.book)

    def test_the_cause_proved_again_on_the_drills_own_evidence_reopens_the_entry(self):
        world = FailedPlayWorld()  # the Witcher's captured play: HHWEB's read-error again, a Regeneration on playWEB
        world.case, world.cases = self, self.cfg['cases']
        code, out = run_drill(self.cfg, world)
        folder = os.path.join(self.root, '2026-11-23T191000Z-drill-down')
        # the quick check's verdict: the captured build predates the `played` line, so the right episode cannot be told
        self.assertEqual(code, brainrun.EXIT_FAILS, out)
        self.assertIn('Fail: 1 of 1 title failed (The Witcher S01E01); 0 gave the right video, 0 had nothing to show.', out)

        [mark] = json.loads(read(folder, diagnosis.STORED))['drill']['marks']
        self.assertEqual((mark['entry'], mark['result']), ('unscramble-read-error', 'reopened'))
        [ran] = mark['recipe']
        self.assertEqual((ran['release'], ran['result']), (HHWEB, 'proved'))
        self.assertEqual([(c['clue'], c['answer']) for c in ran['clues']],
                         [('unscramble-read-error', 'yes'), ('original-uploaded-after-unscramble', 'yes'),
                          ('altmount-missing-volumes', 'yes')])
        why = (f'its cause was proved again on {HHWEB} by Clues unscramble-read-error, original-uploaded-after-unscramble, '
               'altmount-missing-volumes (evidence/01-the-witcher-s01e01)')
        self.assertIn(f'- unscramble-read-error: reopened: {why}.', read(folder, 'report.md'))

        diagnosis.record(folder, self.book)

        fields, sections = entry(self.book, 'unscramble-read-error')
        self.assertEqual(fields['status'], 'reopened')
        self.assertIn(f'- 2026-11-23: reopened by the Drill-down 2026-11-23T191000Z-drill-down: {why}. (Drill-down, #272)',
                      sections['History'])
        self.assertIn('2026-11-23T191000Z-drill-down', [s['check'] for s in fields['seen']])  # the occurrence, as a check's
        self.assertEqual(casebook.problems(self.book), [])

        # the fix did not hold: the report says how its new fix ticket is filed, and that files it
        self.assertIn('`python3 -I tools/brain/diagnosis.py fix <this folder>` files the new fix ticket of a Codename: Kaiju '
                      'cause reopened here', read(folder, 'report.md'))
        tracker = FakeTracker()
        [fix] = diagnosis.fix(folder, self.book, tracker)
        self.assertEqual((fix['entry'], fix['action'], fix['ticket']['filed']), ('unscramble-read-error', 'ticket', '#301'))
        self.assertIn('brainrun.py drill --title tt5180504 --episode S01E01', tracker.filed[0][2])

    def test_a_new_failure_reopens_it_too_since_a_fix_that_moved_the_problem_does_not_count(self):
        world = CheckWorld(drawn=[WITCHER], plays={WITCHER[1]: None})  # every Source's check failed: nothing to play
        code, out = run_drill(self.cfg, world)
        folder = os.path.join(self.root, '2026-11-25T100000Z-drill-down')

        [mark] = json.loads(read(folder, diagnosis.STORED))['drill']['marks']
        self.assertEqual(mark['result'], 'reopened')
        self.assertEqual([r['result'] for r in mark['recipe']], ["can't tell"])  # not this cause, and not a clean play
        # the play, as no proved entry: a new one, or suspected (posted-under-native-name, #477, matches any nothing to play
        # and cannot tell on a capture that predates the other names' step line)
        self.assertRegex(mark['why'], r'^a new failure appeared: the play: (new: no Casebook entry matches|suspected: )')
        diagnosis.record(folder, self.book)
        self.assertEqual(entry(self.book, 'unscramble-read-error')[0]['status'], 'reopened')



def accept(book, entry_id, what='nothing to play'):
    """Gives a Casebook entry (copy) the field that says what its fix's proof accepts (#362, #469), after `fix`."""
    path = os.path.join(book, entry_id + '.md')
    with open(path) as f:
        lines = f.read().split('\n')
    at = next(n for n, line in enumerate(lines) if line.startswith('fix: '))
    lines.insert(at + 1, f'accepts: {what}')
    with open(path, 'w') as f:
        f.write('\n'.join(lines))
    casebook.write_index(book)


class AcceptsNothingToPlayTest(unittest.TestCase):
    """A fix whose ticket's acceptance counts nothing to play as a pass (#362, seen on #346): the drill's only failure is
    nothing to play, every Source blocked by its check, so an entry that accepts it is proved fixed; one that does not
    is reopened as before, and nothing to play with any other failure still reopens it."""
    OTHER = 'unchecked-dead-season-pack'  # a fix and a confirming test that runs, no `accepts`

    def setUp(self):
        self.book = casebook_copy(self)
        self.root = earlier_check(self, self.book)
        accept(self.book, 'unscramble-read-error')
        self.cfg = drill_cfg(self, self.root, self.book, drill_entries=[self.OTHER])
        self.folder = os.path.join(self.root, '2026-11-25T100000Z-drill-down')
        world = CheckWorld(drawn=[WITCHER], plays={WITCHER[1]: None})  # every Source's check failed: nothing to play
        run_drill(self.cfg, world)
        self.suspected = json.loads(read(self.folder, diagnosis.STORED))['drill']['suspects']

    def marks(self):
        return {m['entry']: m for m in json.loads(read(self.folder, diagnosis.STORED))['drill']['marks']}

    def test_nothing_to_play_alone_proves_fixed_an_entry_that_accepts_it_and_reopens_one_that_does_not(self):
        marks = self.marks()
        why = ('The Witcher S01E01 had nothing to play (every Source Codename: Kaiju looked at failed its check (2 of 2)), '
               "accepted by unscramble-read-error's acceptance (evidence/01-the-witcher-s01e01)")
        self.assertEqual((marks['unscramble-read-error']['result'], marks['unscramble-read-error']['why']),
                         ('proved fixed', why))
        self.assertEqual(marks[self.OTHER]['result'], 'reopened')  # today's behaviour, for an entry without the field
        self.assertRegex(marks[self.OTHER]['why'], r'^a new failure appeared: the play: (new: no Casebook entry matches|suspected: )')
        self.assertIn(f'- unscramble-read-error: proved fixed: {why}.', read(self.folder, 'report.md'))

        diagnosis.record(self.folder, self.book)

        fields, sections = entry(self.book, 'unscramble-read-error')
        self.assertEqual((fields['status'], fields['accepts']), ('proved fixed', 'nothing to play'))
        self.assertIn(f'- 2026-11-25: proved fixed by the Drill-down 2026-11-25T100000Z-drill-down: {why}. (Drill-down, #272)',
                      sections['History'])
        self.assertEqual(entry(self.book, self.OTHER)[0]['status'], 'reopened')
        self.assertEqual(casebook.problems(self.book), [])

    def test_nothing_to_play_with_any_other_failure_still_reopens_it(self):
        ev_path = os.path.join(self.folder, 'evidence', '01-the-witcher-s01e01', 'evidence.json')
        with open(ev_path) as f:
            clean = json.load(f)
        import_failed = {'release': 'A', 'failed': 'import', 'status': 'verified', 'nzb': None}
        others = {
            'a failed AltMount import': lambda ev: ev['failed_sources'].append(import_failed),
            'a Regeneration': lambda ev: ev['outcome'].update(regenerations=1),
            'a fallback, as judged before #443': lambda ev: ev.update(outcome={
                **{k: v for k, v in ev['outcome'].items() if k != 'regenerations'}, 'fallbacks': 1}),
            'a check miss': lambda ev: ev['outcome'].update(check_misses=[{'release': 'A', 'reason': 'refused'}]),
            'a slow play': lambda ev: ev['outcome'].update(slow=True),
            'indexers down, nothing searched': lambda ev: ev['outcome'].update(
                checked=[], why='indexers down: no switched-on indexer answered its search (NinjaCentral)'),
        }
        for other, add in others.items():
            with self.subTest(other):
                ev = json.loads(json.dumps(clean))
                ev['failed_sources'] = list(ev.get('failed_sources') or [])
                add(ev)
                with open(ev_path, 'w') as f:
                    json.dump(ev, f)
                drill.mark(self.folder, self.suspected, self.book)
                self.assertEqual(self.marks()['unscramble-read-error']['result'], 'reopened')


NO_HITS = b'<rss><channel><newznab:response offset="0" total="0"/></channel></rss>'


class EmptyListWorld(CheckWorld):
    """The Witcher's list comes back empty: `searches` are (indexer, whether KaijuFlow's page line is ok, the answer's
    status and body), logged by KaijuFlow and in the stand-in's request log; `kept` is what KaijuFlow's filters kept."""

    def __init__(self, case, searches, kept=0, request_log=True):
        super().__init__(drawn=[WITCHER])
        self.root, self.searches, self.kept, self.request_log = tempdir(case), searches, kept, request_log

    def open_check_store(self, run_dir):
        self.store = self.root

    def check_answers(self):
        return os.path.join(self.root, 'check') if self.store else None

    def check_visit(self, kind, vid, pause_s, step=None):
        self.takes(2.0)
        t, ms = br.iso(self.clock), int(self.clock.timestamp() * 1000)
        lines = [{'step': 'indexer_page', 'source': name, 'ok': ok, 'page': 1} for name, ok, *_ in self.searches]
        for line in [*lines, {'step': 'list_filter', 'ok': True, 'results': self.kept, 'kept': self.kept}]:
            self.log.append(f'{t} [KAIJU-STEP] ' + json.dumps({**line, 'ms': 1, 'ref': vid, 't': t}))
        with open(os.path.join(self.root, indexer_standin.REQUEST_LOG), 'w') as f:
            for name, _, status, body in self.searches if self.request_log else ():
                f.write(json.dumps(indexer_standin.request_line(name.lower(), [('t', 'search'), ('q', 'x')], 'api q=x&t=search',
                                                                status, body, True, False, False, ms, ms, '172.18.0.3')) + '\n')
        return brainrun.check_visit_answer((200, {}, b'{"streams": []}', {'ready': 2.0, 'total': 2.0}), None, pause_s,
                                           self.sleep, step)


class AcceptsNoSourceListedTest(unittest.TestCase):
    """A fix meant to leave the list empty (#469, seen on #409): the drill's only failure is a list that held no Source,
    so an entry that accepts it is proved fixed; one that accepts nothing, or only every Source failing its check, is
    reopened, and so is an empty list that a search with no real answer may have caused."""
    OTHER = 'unchecked-dead-season-pack'  # a fix and a confirming test that runs, no `accepts`
    ANSWERED = [('NinjaCentral', True, 200, NO_HITS), ('DrunkenSlug', True, 200, NO_HITS)]

    def drill(self, searches=None, accepts='no Source listed', world=None, **kw):
        book = casebook_copy(self)
        root = earlier_check(self, book)
        accept(book, 'unscramble-read-error', accepts)
        cfg = drill_cfg(self, root, book, drill_entries=[self.OTHER], indexers=['ninjacentral', 'drunkenslug'])
        run_drill(cfg, world or EmptyListWorld(self, searches or self.ANSWERED, **kw))
        folder = os.path.join(root, '2026-11-25T100000Z-drill-down')
        return book, folder, {m['entry']: m for m in json.loads(read(folder, diagnosis.STORED))['drill']['marks']}

    def result(self, *args, **kw):
        return self.drill(*args, **kw)[2]['unscramble-read-error']['result']

    def test_an_empty_list_proves_fixed_an_entry_that_accepts_it_and_reopens_one_that_does_not(self):
        book, folder, marks = self.drill()
        why = ("The Witcher S01E01 had nothing to play (the list held no Source: Codename: Kaiju's search kept 0 Sources and its "
               "filters kept none), accepted by unscramble-read-error's acceptance (evidence/01-the-witcher-s01e01)")
        self.assertEqual((marks['unscramble-read-error']['result'], marks['unscramble-read-error']['why']), ('proved fixed', why))
        self.assertEqual(marks[self.OTHER]['result'], 'reopened')

        diagnosis.record(folder, book)

        fields, sections = entry(book, 'unscramble-read-error')
        self.assertEqual((fields['status'], fields['accepts']), ('proved fixed', 'no Source listed'))
        self.assertIn(why, sections['History'])
        self.assertEqual(entry(book, self.OTHER)[0]['status'], 'reopened')
        self.assertEqual(casebook.problems(book), [])

    def test_each_acceptance_counts_only_its_own_case(self):
        self.assertEqual(self.result(accepts='nothing to play'), 'reopened')
        every_check_failed = CheckWorld(drawn=[WITCHER], plays={WITCHER[1]: None})
        self.assertEqual(self.result(world=every_check_failed), 'reopened')

    def test_an_empty_list_after_a_search_with_no_real_answer_proves_no_fix(self):
        ninja, slug = self.ANSWERED
        refused = b'<?xml version="1.0"?><error code="100" description="Incorrect user credentials"/>'
        for case, searches, kw in (
                ('an indexer down', [ninja, ('DrunkenSlug', False, 503, b'')], {}),
                ('an indexer never asked', [ninja], {}),
                ('one search of an indexer failed', [ninja, slug, ('DrunkenSlug', False, 503, b'')], {}),
                ('KaijuFlow gave up on an answer that came', [ninja, slug, ('DrunkenSlug', False, 200, NO_HITS)], {}),
                ('an error sent as HTTP 200', [ninja, ('DrunkenSlug', True, 200, refused)], {}),
                ('a maintenance page sent as HTTP 200', [ninja, ('DrunkenSlug', True, 200, b'<html>Back soon</html>')], {}),
                ('no request log', self.ANSWERED, {'request_log': False}),
                ('the filters kept Sources the list lost', self.ANSWERED, {'kept': 3})):
            with self.subTest(case):
                self.assertEqual(self.result(searches, **kw), 'reopened')

    def test_an_empty_list_with_any_other_failure_still_reopens_it(self):
        book, folder, _ = self.drill()
        ev_path = os.path.join(folder, 'evidence', '01-the-witcher-s01e01', 'evidence.json')
        with open(ev_path) as f:
            clean = json.load(f)
        others = {
            'a failed AltMount import': {'failed_sources': [{'release': 'A', 'failed': 'import', 'status': 'verified', 'nzb': None}]},
            'a Regeneration': {'outcome': {**clean['outcome'], 'regenerations': 1}},
            'a check miss': {'outcome': {**clean['outcome'], 'check_misses': [{'release': 'A', 'reason': 'refused'}]}},
            'a slow play': {'outcome': {**clean['outcome'], 'slow': True}},
        }
        for other, change in others.items():
            with self.subTest(other):
                with open(ev_path, 'w') as f:
                    json.dump({**clean, **change}, f)
                again = drill.mark(folder, [{'entry': 'unscramble-read-error', 'from': 'named'}], book)
                self.assertEqual(again['marks'][0]['result'], 'reopened')

    def test_another_kaijuflow_cause_proved_on_the_empty_list_reopens_it_and_an_indexers_does_not(self):
        book, folder, _ = self.drill()
        said_path = os.path.join(folder, 'evidence', '01-the-witcher-s01e01', diagnosis.STORED)
        with open(said_path) as f:
            said = json.load(f)
        for whose, want in (('KaijuFlow', 'reopened'), ('indexer', 'proved fixed')):
            with self.subTest(whose):
                said['failures'][0]['leads'] = [{'id': 'posted-under-native-name', 'whose': whose, 'result': 'proved', 'clues': []}]
                with open(said_path, 'w') as f:
                    json.dump(said, f)
                again = drill.mark(folder, [{'entry': 'unscramble-read-error', 'from': 'named'}], book)
                self.assertEqual(again['marks'][0]['result'], want)


class MarkedBeforeTheFieldTest(unittest.TestCase):
    """#346's Drill-down 2026-12-01T045653Z-drill-down was marked before its entry said it accepts nothing to play:
    `diagnosis.py record` marks a drill folder again with the Casebook it writes into, so it writes proved fixed."""

    def test_record_marks_the_drill_again_with_the_casebook_as_it_is_now(self):
        book = casebook_copy(self)
        root = earlier_check(self, book)
        run_drill(drill_cfg(self, root, book), CheckWorld(drawn=[WITCHER], plays={WITCHER[1]: None}))
        folder = os.path.join(root, '2026-11-25T100000Z-drill-down')
        [mark] = json.loads(read(folder, diagnosis.STORED))['drill']['marks']
        self.assertEqual(mark['result'], 'reopened')  # marked as the drill ran: the entry did not accept it yet

        accept(book, 'unscramble-read-error')
        diagnosis.record(folder, book)

        fields, sections = entry(book, 'unscramble-read-error')
        self.assertEqual(fields['status'], 'proved fixed')
        self.assertIn("accepted by unscramble-read-error's acceptance (evidence/01-the-witcher-s01e01). (Drill-down, #272)",
                      sections['History'])
        self.assertNotIn('reopened by the Drill-down', sections['History'])
        [mark] = json.loads(read(folder, diagnosis.STORED))['drill']['marks']  # the folder keeps the marks written
        self.assertEqual(mark['result'], 'proved fixed')


class NotMarkedTest(unittest.TestCase):
    def setUp(self):
        self.book = casebook_copy(self)
        self.root = earlier_check(self, self.book)

    def test_an_entry_with_no_runnable_confirming_test_or_no_fix_is_not_marked_but_gets_its_history_line(self):
        named = ['grab-429-dead-mark', 'eeaao-slow-start', 'no-such-entry']  # confirm none; fix none yet; not an entry
        cfg = drill_cfg(self, self.root, self.book, drill_entries=named)
        code, out = run_drill(cfg, CheckWorld(drawn=[WITCHER]))
        folder = os.path.join(self.root, '2026-11-25T100000Z-drill-down')

        marks = {m['entry']: m for m in json.loads(read(folder, diagnosis.STORED))['drill']['marks']}
        self.assertEqual(list(marks), named + ['unscramble-read-error'])  # the named ones first, then the proved one
        self.assertEqual({i: (m['result'], m['would']) for i, m in marks.items()},
                         {'grab-429-dead-mark': ('not marked', 'proved fixed'), 'eeaao-slow-start': ('not marked', 'proved fixed'),
                          'no-such-entry': ('not marked', None), 'unscramble-read-error': ('proved fixed', None)})
        played = 'The Witcher S01E01 played with no failure (evidence/01-the-witcher-s01e01)'
        self.assertEqual(marks['grab-429-dead-mark']['why'],
                         f'{played}; proved fixed claims proof, and it has no confirming test that runs')
        self.assertEqual(marks['eeaao-slow-start']['why'], f'{played}; it has no fix to prove (fix: none yet)')
        self.assertIn('- no-such-entry: not marked: no such Casebook entry.', read(folder, 'report.md'))

        diagnosis.record(folder, self.book)

        fields, sections = entry(self.book, 'grab-429-dead-mark')
        self.assertEqual(fields['status'], 'fixed awaiting proof')
        self.assertIn('- 2026-11-25: the Drill-down 2026-11-25T100000Z-drill-down did not mark it proved fixed: '
                      f'{played}; proved fixed claims proof, and it has no confirming test that runs. (Drill-down, #272)',
                      sections['History'])
        self.assertEqual(entry(self.book, 'eeaao-slow-start')[0]['status'], 'open')
        self.assertEqual(casebook.problems(self.book), [])

    def test_a_drill_whose_play_kept_no_evidence_folder_says_so(self):
        class Unwritable(CheckWorld):
            def secret_values(self):  # the evidence folder cannot be written (its scrubbing needs these)
                if any(c[0] == 'visit' for c in self.calls):
                    raise OSError('no room left on the disk')
                return []
        cfg = drill_cfg(self, self.root, self.book)
        code, out = run_drill(cfg, Unwritable(drawn=[WITCHER]))
        folder = os.path.join(self.root, '2026-11-25T100000Z-drill-down')
        self.assertEqual(code, 0, out)
        self.assertIn('## Drill-down\n\nNo entry marked: the play left no evidence folder.', read(folder, 'report.md'))

    def test_a_drill_with_no_verdict_marks_nothing(self):
        cfg = drill_cfg(self, self.root, self.book)
        code, out = run_drill(cfg, CheckWorld(drawn=[WITCHER], plays={WITCHER[1]: 'limit'}))
        folder = os.path.join(self.root, '2026-11-25T100000Z-drill-down')
        self.assertEqual(code, brainrun.EXIT_NO_VERDICT, out)
        self.assertIn('## Drill-down\n\nNo entry marked: the Drill-down has no verdict.', read(folder, 'report.md'))
        before = read(self.book, 'unscramble-read-error.md')
        diagnosis.record(folder, self.book)
        self.assertEqual(read(self.book, 'unscramble-read-error.md'), before)



class FromTheFixTicketTest(unittest.TestCase):
    def test_the_command_a_filed_fix_ticket_names_proves_the_fix_and_record_writes_its_status_and_history(self):
        book = casebook_copy(self)
        set_field(book, 'unscramble-read-error', 'status', 'open')
        # a quick check proves the cause on the Witcher and files its fix ticket (#288), and record puts it on the entry
        _, _, check, world = run_failed_check(self, cfg={'casebook': book})
        root = os.path.dirname(check)
        self.assertIn(('file ticket', 'Fix: Unscramble could not read a Scrambled RAR set, so the scrambled original went '
                                      'up and AltMount refused it (Casebook unscramble-read-error)'), world.calls)
        ticket = read(check, 'fix-tickets', 'unscramble-read-error.md')
        [command] = [line.strip() for line in ticket.splitlines() if 'brainrun.py drill' in line]
        self.assertEqual(command, 'python3 -I tools/brain/brainrun.py drill --title tt5180504 --episode S01E01')
        diagnosis.record(check, book)
        self.assertEqual(entry(book, 'unscramble-read-error')[0]['status'], 'fix in progress')

        # the fix merged, the ticket's own command plays the title again, in this world
        drilled = CheckWorld(drawn=[WITCHER])
        argv = command.split()[3:] + ['--test-dir', make_copies(self), '--runs-root', root, '--casebook', book,
                                      '--cases', os.path.join(tempdir(self), 'cases'), '--tickets-dry-run']
        out = io.StringIO()
        with mock.patch.object(brainrun, 'RealIO', lambda cfg: drilled), contextlib.redirect_stdout(out):
            code = brainrun.main(argv)
        self.assertEqual(code, 0, out.getvalue())
        folder = os.path.join(root, '2026-11-25T100000Z-drill-down')
        [mark] = json.loads(read(folder, diagnosis.STORED))['drill']['marks']
        self.assertEqual((mark['entry'], mark['before'], mark['result'], mark['from']),
                         ('unscramble-read-error', 'fix in progress', 'proved fixed',
                          [f'{os.path.basename(check)}/evidence/01-the-witcher-s01e01']))

        diagnosis.record(folder, book)

        fields, sections = entry(book, 'unscramble-read-error')
        self.assertEqual(fields['status'], 'proved fixed')
        self.assertTrue(fields['fix'].startswith('#401 (fix ticket filed by Diagnosis)'), fields['fix'])
        history = sections['History']
        self.assertLess(history.index('fix ticket #401 filed by Diagnosis'), history.index('proved fixed by the Drill-down'))
        self.assertEqual(casebook.problems(book), [])


class CommandTest(unittest.TestCase):
    def parsed(self, argv):
        seen = {}
        with mock.patch.object(brainrun, 'drill_command', side_effect=lambda cfg, world: seen.update(cfg) or 0):
            brainrun.main(['drill', '--test-dir', make_copies(self), '--runs-root', tempdir(self)] + argv)
        return seen

    def bad(self, argv):
        err = io.StringIO()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(err):
            self.parsed(argv)
        return err.getvalue()

    def test_drill_takes_the_title_its_episode_and_the_entries_to_mark(self):
        cfg = self.parsed(['--title', 'tt5180504', '--episode', 'S01E01', '--entry', 'a-cause', '--entry', 'b-cause'])
        self.assertEqual((cfg['name'], cfg['drill_title'], cfg['drill_episode'], cfg['drill_entries'], cfg['check_titles']),
                         ('drill-down', 'tt5180504', 'S01E01', ['a-cause', 'b-cause'], 1))
        self.assertEqual(cfg['indexers'], ['drunkenslug', 'ninjacentral'])  # the key file's, as a quick check's
        self.assertEqual(self.parsed(['--title', 'tt0133093'])['drill_episode'], None)

    def test_a_title_or_episode_written_otherwise_is_refused(self):
        self.assertIn('--title is needed', self.bad([]))
        self.assertIn('--title must be an IMDb id', self.bad(['--title', '5180504']))
        self.assertIn('--episode must be written S01E02', self.bad(['--title', 'tt5180504', '--episode', '1x01']))

    def test_full_watches_the_play_as_the_full_check_does(self):
        self.assertTrue(self.parsed(['--title', 'tt5180504', '--full'])['drill_full'])
        self.assertFalse(self.parsed(['--title', 'tt5180504'])['drill_full'])



def tmdb(answers):
    """TMDB as pool.tmdb_getter gives it: get(path) -> (status, JSON), from {path without its query: (status, JSON)};
    a path it was not given is a 404, as TMDB answers one."""
    def get(path):
        return answers.get(path.split('?')[0], (404, {'status_message': 'The resource you requested could not be found.'}))
    return get


class NoEarlierEvidenceTest(unittest.TestCase):
    def test_a_title_no_evidence_folder_names_is_named_by_tmdb_as_the_draw_names_it(self):
        get = tmdb({'/find/tt0133093': (200, {'movie_results': [{'id': 603, 'title': 'The Matrix', 'release_date': '1999-03-30'}],
                                              'tv_results': []}),
                    '/find/tt0944947': (200, {'movie_results': [], 'tv_results': [{'id': 1399, 'name': 'Game of Thrones'}]}),
                    '/tv/1399/season/1/episode/2': (200, {'air_date': '2011-04-24', 'name': 'The Kingsroad'})})
        self.assertEqual(drill.tmdb_title(get, 'tt0133093'), ['movie', 'tt0133093', 'The Matrix', 'drill-down', '1999-03-30'])
        self.assertEqual(drill.tmdb_title(get, 'tt0944947', 'S01E02'),
                         ['series', 'tt0944947:1:2', 'Game of Thrones S01E02', 'drill-down', '2011-04-24'])
        with self.assertRaisesRegex(pool.TmdbError, 'name the episode with --episode'):
            drill.tmdb_title(get, 'tt0944947')
        with self.assertRaisesRegex(pool.TmdbError, 'HTTP 404'):
            drill.tmdb_title(get, 'tt0944947', 'S09E09')

    def test_a_drill_with_nothing_proved_before_plays_and_says_it_has_no_entry_to_mark(self):
        world = CheckWorld(drawn=[['movie', 'tt0133093', 'The Matrix', 'drill-down', '1999-03-30']])
        world.drill_title = lambda imdb, episode: (['movie', imdb, 'The Matrix', 'drill-down', '1999-03-30'], 'tmdb')
        book = casebook_copy(self)
        root = tempdir(self)
        code, out = run_drill(drill_cfg(self, root, book, drill_title='tt0133093', drill_episode=None), world)
        self.assertEqual(code, 0, out)
        folder = os.path.join(root, '2026-11-25T100000Z-drill-down')
        self.assertTrue(os.path.exists(os.path.join(folder, evidence.DIR, '01-the-matrix', 'evidence.json')))
        self.assertIn('No Casebook entry to mark: no earlier evidence folder of this title has a proved cause (name one '
                      'with --entry).', read(folder, 'report.md'))

    def test_tmdb_not_knowing_the_title_fails_the_drill_in_one_sentence(self):
        world = CheckWorld(drawn=[])

        def unknown(imdb, episode):
            raise pool.TmdbError('TMDB knows no film tt0000009')
        world.drill_title = unknown
        root = tempdir(self)
        code, out = run_drill(drill_cfg(self, root, casebook_copy(self), drill_title='tt0000009', drill_episode=None), world)
        self.assertEqual(code, 1, out)
        self.assertIn('No verdict: the check failed: TMDB knows no film tt0000009', out)
        self.assertNotIn('visit', [c[0] for c in world.calls])


with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', '2026-12-01-cinemeta',
                       'one-piece-tt0388629.json')) as _f:
    ONE_PIECE = json.load(_f)  # Cinemeta's reply, trimmed (its README)
TMDB_ONE_PIECE = {'/find/tt0388629': (200, {'movie_results': [], 'tv_results': [{'id': 37854, 'name': 'One Piece'}]}),
                  '/tv/37854/season/1/episode/1': (200, {'air_date': '1999-10-20', 'name': "I'm Luffy!"})}


def cinemeta(answers):
    """Cinemeta as drill.cinemeta_getter gives it: get(imdb) -> (status, JSON); an id it was not given is a 404."""
    return lambda imdb: answers.get(imdb, (404, None))


class CinemetaTest(unittest.TestCase):
    """#401: an episode TMDB does not know is named from Cinemeta, as a Stremio viewer numbers it."""
    def test_an_episode_tmdb_answers_404_for_is_named_from_cinemeta(self):
        title, by = drill.name_title(tmdb(TMDB_ONE_PIECE), cinemeta({'tt0388629': (200, ONE_PIECE)}), 'tt0388629', 'S23E24')
        self.assertEqual(title, ['series', 'tt0388629:23:24', 'One Piece S23E24', 'drill-down', '2026-09-20'])
        self.assertEqual(by, 'cinemeta')

    def test_a_show_tmdb_does_not_know_at_all_is_named_from_cinemeta(self):
        title, by = drill.name_title(tmdb({}), cinemeta({'tt0388629': (200, ONE_PIECE)}), 'tt0388629', 'S23E23')
        self.assertEqual((title, by), (['series', 'tt0388629:23:23', 'One Piece S23E23', 'drill-down', '2026-09-13'], 'cinemeta'))

    def test_an_episode_tmdb_knows_is_still_named_by_tmdb(self):
        asked = []
        title, by = drill.name_title(tmdb(TMDB_ONE_PIECE), lambda imdb: asked.append(imdb), 'tt0388629', 'S01E01')
        self.assertEqual((title, by), (['series', 'tt0388629:1:1', 'One Piece S01E01', 'drill-down', '1999-10-20'], 'tmdb'))
        self.assertEqual(asked, [])  # Cinemeta is not asked

    def test_a_film_is_named_by_tmdb_alone(self):
        get = tmdb({'/find/tt0133093': (200, {'movie_results': [{'id': 603, 'title': 'The Matrix', 'release_date': '1999-03-30'}]})})
        self.assertEqual(drill.name_title(get, lambda imdb: self.fail('Cinemeta asked'), 'tt0133093', None),
                         (['movie', 'tt0133093', 'The Matrix', 'drill-down', '1999-03-30'], 'tmdb'))

    def test_an_episode_neither_knows_is_refused_naming_both(self):
        for answers in ({'tt0388629': (200, ONE_PIECE)}, {}):
            with self.assertRaises(pool.TmdbError) as e:
                drill.name_title(tmdb(TMDB_ONE_PIECE), cinemeta(answers), 'tt0388629', 'S23E99')
            self.assertIn('TMDB answered HTTP 404 to /tv/37854/season/23/episode/99', str(e.exception))
            self.assertIn('Cinemeta', str(e.exception))
            self.assertIn('S23E99', str(e.exception))

    def test_tmdb_failing_otherwise_refuses_as_now_without_asking_cinemeta(self):
        get = tmdb({'/find/tt0388629': (503, None)})
        with self.assertRaisesRegex(pool.TmdbError, 'TMDB answered HTTP 503'):
            drill.name_title(get, lambda imdb: self.fail('Cinemeta asked'), 'tt0388629', 'S23E24')

    def test_the_drill_plays_the_request_as_given_and_its_meta_and_report_say_cinemeta_named_it(self):
        named = ['series', 'tt0388629:23:24', 'One Piece S23E24', 'drill-down', '2026-09-20']
        world = CheckWorld(drawn=[named])
        world.drill_title = lambda imdb, episode: drill.name_title(
            tmdb(TMDB_ONE_PIECE), cinemeta({'tt0388629': (200, ONE_PIECE)}), imdb, episode)
        root = tempdir(self)
        code, out = run_drill(drill_cfg(self, root, casebook_copy(self), drill_title='tt0388629', drill_episode='S23E24'), world)
        folder = os.path.join(root, '2026-11-25T100000Z-drill-down')
        self.assertEqual([c[1] for c in world.calls if c[0] == 'visit'], ['tt0388629:23:24'], out)
        meta = json.loads(read(folder, 'meta.json'))
        self.assertEqual((meta['titles'], meta['named_by']), ([named], 'cinemeta'))
        self.assertIn('Cinemeta named this title (One Piece S23E24): TMDB does not know the episode as a Stremio viewer '
                      'numbers it.', read(folder, 'report.md'))

    def test_a_drill_tmdb_named_says_so_in_its_meta_and_nothing_in_its_report(self):
        world = CheckWorld(drawn=[['movie', 'tt0133093', 'The Matrix', 'drill-down', '1999-03-30']])
        world.drill_title = lambda imdb, episode: (['movie', imdb, 'The Matrix', 'drill-down', '1999-03-30'], 'tmdb')
        root = tempdir(self)
        run_drill(drill_cfg(self, root, casebook_copy(self), drill_title='tt0133093', drill_episode=None), world)
        folder = os.path.join(root, '2026-11-25T100000Z-drill-down')
        self.assertEqual(json.loads(read(folder, 'meta.json'))['named_by'], 'tmdb')
        self.assertNotIn('Cinemeta', read(folder, 'report.md'))


if __name__ == '__main__':
    unittest.main()
