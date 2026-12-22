"""Tests for Case logs and the diagnosing agent (#287, spec #279), through Diagnosis: what a check leaves when a failure
has no proved cause (a Case log, the agent started, one line to the owner), and the commands the agent works the log
with (`diagnosis.py case ...`), each claim checked against the evidence it quotes. The evidence folders are the real
plays in fixtures/2026-11-24-diagnosis/ (README there).
    python3 -I -m unittest discover -s tools/brain -p 'test_caselog.py'
"""
import contextlib
import io
import json
import os
import re
import shutil
import threading
import unittest
from unittest import mock

import casebook
import caselog
import clues
import diagnosis
import drill
import quickcheck as qc
from test_diagnosis import (CTRLHD, DEAD_PACK, DOCTORS, INDEXER_DOWN, IVY, READ_ERROR, RENT_EXTRAS, SIC, STAR_WARS_ONE_FILE,
                            TRASH, TWO_REFUSALS, WIRE_S0407, casebook_copy, stored_check, variant)
from test_evidence import run_failed_check
from test_fixing import FakeTracker
from test_quickcheck import read, visit
from test_settings import tempdir

INCEPTION_PAGE = ('{"step": "indexer_page", "source": "NinjaCentral", "ms": 3, "ok": false, "t": '
                  '"2026-11-24T06:00:46.965Z", "ref": "tt1375666", "page": 1}')


def after(case, plays, cases=None, **kw):
    root, run_dir = stored_check(case, plays=plays)
    cases = cases or os.path.join(tempdir(case), 'cases')
    summary = diagnosis.after_check(run_dir, root, cases=cases, **kw)
    return root, run_dir, cases, summary


def case_cmd(cases, *args):
    """`diagnosis.py case <args> --cases <cases>`: (exit code, what it printed)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = diagnosis.main(['diagnosis.py', 'case', *args, '--cases', cases])
    return code, out.getvalue()


def logs(cases):
    return {name: caselog.load(os.path.join(cases, name)) for name in sorted(os.listdir(cases))}


class OpensACaseLogTest(unittest.TestCase):
    def test_an_unmatched_failure_opens_a_case_log_with_its_path_and_every_clue_run(self):
        root, run_dir, cases, summary = after(self, (INDEXER_DOWN,))

        [(name, log)] = logs(cases).items()
        self.assertEqual(log['id'], name)
        self.assertEqual(log['status'], 'open')
        self.assertEqual(log['fingerprint'], summary['plays'][0]['failures'][0]['fingerprint'])
        [occ] = log['occurrences']
        self.assertEqual((occ['n'], occ['check'], occ['label'], occ['release'], occ['how']),
                         (1, '2026-11-24T060037Z-grouped-265', 'Inception', None, 'check'))
        self.assertTrue(os.path.samefile(caselog.evidence_folder(os.path.join(cases, name), occ),
                                         os.path.join(run_dir, 'evidence', '01-265-inception-indexer-down')))
        path = log['observations'][0]
        self.assertEqual(path['by'], 'code')
        self.assertIn('the first step whose output is wrong: indexer_page not ok', path['says'])
        self.assertEqual(path['quotes'], [{'occurrence': 1, 'file': 'steps.jsonl', 'text': INCEPTION_PAGE}])
        self.assertEqual(sorted(r['clue'] for r in log['clue_runs']), sorted(clues.CLUES))  # the library, once
        self.assertEqual({r['occurrence'] for r in log['clue_runs']}, {1})
        self.assertTrue(os.path.exists(os.path.join(cases, name, caselog.READABLE)))
        self.assertEqual(summary['cases'], [{'id': name, 'status': 'open', 'occurrences': 1, 'new': True}])
        self.assertIn('open Case logs: 1', '\n'.join(diagnosis.report_section(summary)))

    def test_a_slow_title_lookup_is_not_the_step_that_went_wrong(self):
        # The title lookup's lines (#1037) say what the list waited for, the play's path none of them
        folder = os.path.join(tempdir(self), os.path.basename(INDEXER_DOWN))
        shutil.copytree(INDEXER_DOWN, folder)
        steps = os.path.join(folder, 'steps.jsonl')
        with open(steps) as f:
            lines = f.read()
        slow = [{'step': step, 'place': 'TVDB', 'ms': 2001, 'ok': False, 't': '2026-11-24T06:00:46.900Z', 'ref': 'tt1375666', 'dev': True}
                for step in ('title_request', 'title_lookup')]
        with open(steps, 'w') as f:
            f.write(''.join(json.dumps(s) + '\n' for s in slow) + lines)
        root, run_dir, cases, summary = after(self, (folder,))
        [log] = logs(cases).values()
        says = log['observations'][0]['says']
        self.assertIn('the first step whose output is wrong: indexer_page not ok', says)
        self.assertNotIn('title_', says)

    def test_a_hole_found_as_a_source_played_is_not_the_step_where_it_went_wrong(self):
        # The Source played before and had a big hole (051-05); now AltMount refuses it
        folder = os.path.join(tempdir(self), os.path.basename(TWO_REFUSALS))
        shutil.copytree(TWO_REFUSALS, folder)
        steps = os.path.join(folder, 'steps.jsonl')
        with open(steps) as f:
            lines = f.read()
        hole = {'step': 'check_ahead_hole', 'source': 'NinjaCentral', 'ms': 0, 'ok': False, 't': '2026-11-23T18:35:37.000Z',
                'title': SIC, 'result': 'big_hole', 'missing': 5, 'at': 40, 'of': 900}
        with open(steps, 'w') as f:
            f.write(json.dumps(hole) + '\n' + lines)
        root, run_dir, cases, summary = after(self, (folder,))
        [log] = logs(cases).values()
        says = log['observations'][0]['says']
        self.assertIn('the first step whose output is wrong: import_wait not ok', says)
        self.assertNotIn('check_ahead_hole', says)

    def test_a_proved_failure_opens_none_and_a_suspected_one_does(self):
        root, run_dir, cases, summary = after(self, (READ_ERROR, TWO_REFUSALS))
        [log] = logs(cases).values()  # HHWEB is found twice; SiC-AsRequested's look-alike has no confirming test
        self.assertEqual([o['release'] for o in log['occurrences']], [SIC])
        self.assertTrue(log['id'].startswith('check-miss-import-wait-'), log['id'])

    def test_what_code_observes_holds_the_same_claim_check_as_the_agent(self):
        root, run_dir, cases, summary = after(self, (INDEXER_DOWN, TWO_REFUSALS))
        for cid, log in logs(cases).items():
            self.assertTrue(log['observations'][0]['quotes'])  # the path, quoting its first wrong step
            for obs in log['observations']:
                if not obs['quotes']:
                    continue  # a lead with no confirming test: a fact about the Casebook, not the evidence
                with self.subTest(case=cid, says=obs['says']):
                    caselog.check_quotes(log, os.path.join(cases, cid), obs['quotes'], 'an observation')

    def test_the_same_failure_in_a_later_check_joins_its_case_log(self):
        root, run_dir, cases, _ = after(self, (INDEXER_DOWN,))
        _, later, _, summary = after(self, (INDEXER_DOWN, DEAD_PACK), cases=cases)
        [log] = logs(cases).values()
        self.assertEqual([o['n'] for o in log['occurrences']], [1, 2])
        self.assertEqual(summary['cases'], [{'id': log['id'], 'status': 'open', 'occurrences': 2, 'new': False}])
        again = diagnosis.after_check(later, os.path.dirname(later), cases=cases)  # the same check once more: no new occurrence
        self.assertEqual(len(logs(cases)[log['id']]['occurrences']), 2)
        self.assertEqual(again['cases'][0]['occurrences'], 2)


class OldNamesTest(unittest.TestCase):
    def test_a_case_log_fingerprinted_as_a_fallback_before_443_is_joined_by_the_same_regeneration(self):
        regenerated = variant(self, READ_ERROR, {'outcome': 'played', 'why': '', 'regenerations': 1})
        _, _, cases, _ = after(self, (regenerated,))
        [(cid, log)] = logs(cases).items()
        self.assertTrue(log['fingerprint'].startswith('regeneration | '), log['fingerprint'])
        caselog.save(os.path.join(cases, cid), dict(log, fingerprint='fallback' + log['fingerprint'][len('regeneration'):]))

        after(self, (regenerated,), cases=cases)

        [(again, log)] = logs(cases).items()
        self.assertEqual(again, cid)
        self.assertEqual([o['n'] for o in log['occurrences']], [1, 2])


class NewMaskingRulesTest(unittest.TestCase):
    def test_a_new_masking_version_fingerprints_the_case_logs_again_so_the_same_failure_joins_its_log(self):
        root, run_dir, cases, _ = after(self, (TWO_REFUSALS,))
        [(cid, log)] = logs(cases).items()
        rules = rules_v2()
        v = rules['version'] - 1

        _, later, _, summary = after(self, (TWO_REFUSALS,), cases=cases, rules=rules)

        [(again, log)] = logs(cases).items()  # one log still, under its first id
        self.assertEqual(again, cid)
        self.assertEqual([o['n'] for o in log['occurrences']], [1, 2])
        self.assertIn('"code":"<code>"', log['fingerprint'])
        self.assertEqual(log['rules'], v + 1)
        self.assertEqual([e['rules'] for e in log['earlier']], [v])
        self.assertEqual(summary['cases'], [{'id': cid, 'status': 'open', 'occurrences': 2, 'new': False}])


def rules_v2():
    """The masking rules of a next version: error codes masked too."""
    rules = diagnosis.load_rules()
    return dict(rules, version=rules['version'] + 1, masks=[{'name': 'error code', 'pattern': '[A-Z]+(_[A-Z]+)+', 'with': '<code>'}]
                + rules['masks'])


class NewMaskingRulesAndCaseLogsTest(unittest.TestCase):
    def setUp(self):
        _, self.run_dir, self.cases, _ = after(self, (TWO_REFUSALS,))
        [self.id] = logs(self.cases)

    def test_case_repeat_under_new_rules_fingerprints_the_log_again_first(self):
        _, again = stored_check(self, name='2026-11-25T090000Z-drill-down', plays=(TWO_REFUSALS,))
        with mock.patch.object(diagnosis, 'load_rules', return_value=rules_v2()):
            code, out = case_cmd(self.cases, 'repeat', self.id, os.path.join(again, 'evidence', '01-218-witcher-two-refusals'))
        self.assertEqual((code, out.strip()), (0, f'{self.id}: occurrence 2 added (repeat)'))
        log = logs(self.cases)[self.id]
        v = diagnosis.load_rules()['version']
        self.assertEqual((log['rules'], [e['rules'] for e in log['earlier']]), (v + 1, [v]))

    def test_a_log_whose_first_evidence_folder_is_gone_or_unreadable_is_fingerprinted_from_the_next(self):
        _, later, _, _ = after(self, (TWO_REFUSALS,), cases=self.cases)  # occurrence 2, another check's folder
        self.assertEqual(len(logs(self.cases)[self.id]['occurrences']), 2)
        first = os.path.join(self.run_dir, 'evidence', '01-218-witcher-two-refusals')
        with open(os.path.join(first, 'evidence.json')) as f:
            meta = json.load(f)
        put_json(os.path.join(first, 'evidence.json'), dict(meta, format=99))  # evidence.FormatUnknown

        self.assertEqual(caselog.refingerprint(self.cases, rules_v2()), [self.id])
        self.assertIn('"code":"<code>"', logs(self.cases)[self.id]['fingerprint'])

        shutil.rmtree(first)  # archived: gone
        rules = dict(rules_v2(), version=rules_v2()['version'] + 1)
        self.assertEqual(caselog.refingerprint(self.cases, rules), [self.id])
        self.assertEqual(logs(self.cases)[self.id]['rules'], rules['version'])


class TheAppsOldNameTest(unittest.TestCase):
    """#830: #718 renamed the app in the check's words. A Case log opened on a why that named it KaijuFlow is fingerprinted
    again under the masking rules that read both names as one (`<app>`), so a failure the check judges now joins it."""

    def test_a_log_of_the_old_name_is_joined_by_a_failure_told_with_the_new_one(self):
        rules = diagnosis.load_rules()
        before = dict(rules, version=rules['version'] - 1, masks=[m for m in rules['masks'] if m['name'] != 'the app'])
        _, _, cases, _ = after(self, (DOCTORS,), rules=before)  # its why: every Source KaijuFlow looked at failed its check
        [(cid, log)] = logs(cases).items()
        self.assertIn('every Source KaijuFlow looked at', log['fingerprint'])
        dead = [{'step': 'play_check', 'title': f'Rel.{i}.2026', 'ok': False, 'status': 'blocked'} for i in range(3)]
        now = qc.judge(visit(sources=3, plays=False, steps=dead))['why']
        self.assertIn('Codename: Kaiju', now)

        after(self, (variant(self, DOCTORS, {'why': now}, failed_sources=True),), cases=cases)

        self.assertEqual(list(logs(cases)), [cid])
        log = logs(cases)[cid]
        self.assertEqual((log['rules'], len(log['occurrences'])), (rules['version'], 2))
        self.assertIn('every Source <app> looked at', log['fingerprint'])
        self.assertEqual([e['rules'] for e in log['earlier']], [before['version']])


class NoFailureTest(unittest.TestCase):
    def test_a_check_with_no_failure_says_the_open_case_logs_too(self):
        root, run_dir, cases, _ = after(self, (INDEXER_DOWN,))  # one Case log left open
        quiet = os.path.join(root, '2026-11-25T070000Z-quick-check')
        os.makedirs(quiet)
        summary = diagnosis.after_check(quiet, root, cases=cases)
        lines = diagnosis.report_section(summary)
        self.assertEqual(lines[:3], ['## Diagnosis', '', 'None: no play failed or regenerated; open Case logs: 1.'])
        self.assertTrue(any(line.startswith('Clues: ') for line in lines))
        self.assertFalse(os.path.exists(os.path.join(quiet, diagnosis.STORED)))


class NeverRepeatsAClueTest(unittest.TestCase):
    def setUp(self):
        self.root, self.run_dir, self.cases, _ = after(self, (INDEXER_DOWN,))
        [self.id] = logs(self.cases)
        self.asked = []

        def counted(ev, failure):  # a Clue built after the case opened, counting how often it is asked
            self.asked.append(failure['fingerprint'])
            return clues.NO, ['the stand-in kept no answer for the search']
        clues.CLUES['search-answer-kept'] = clues.Clue('search-answer-kept', 'Did the stand-in keep an answer?', counted)
        self.addCleanup(clues.CLUES.pop, 'search-answer-kept')

    def test_a_second_attempt_skips_the_clues_already_run_and_runs_only_the_new_one(self):
        before = logs(self.cases)[self.id]['clue_runs']

        code, out = case_cmd(self.cases, 'run', self.id, 'unscramble-read-error', 'search-answer-kept')
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines(), [
            "occurrence 1: search-answer-kept: no: the stand-in kept no answer for the search",
            "occurrence 1: unscramble-read-error: already run (can't tell), not run again"])
        code, out = case_cmd(self.cases, 'run', self.id, 'search-answer-kept')  # a later attempt: nothing new to run
        self.assertEqual(out.splitlines(), ['occurrence 1: search-answer-kept: already run (no), not run again'])

        log = logs(self.cases)[self.id]
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(log['clue_runs'][:len(before)], before)
        self.assertEqual([r['clue'] for r in log['clue_runs'][len(before):]], ['search-answer-kept'])
        self.assertEqual([(a['by'], a['ran'], a['skipped']) for a in log['attempts'][1:]], [
            ('agent', ['search-answer-kept'], ['unscramble-read-error']), ('agent', [], ['search-answer-kept'])])

    def test_the_failure_seen_again_in_a_later_check_runs_the_library_on_its_own_evidence_only(self):
        after(self, (INDEXER_DOWN,), cases=self.cases)
        log = logs(self.cases)[self.id]
        self.assertEqual(sorted(r['clue'] for r in log['clue_runs'] if r['occurrence'] == 2), sorted(clues.CLUES))
        self.assertEqual(len(self.asked), 1)  # the new Clue ran once, on the new occurrence; the first one was opened before it

    def test_a_clue_the_library_does_not_hold_is_refused(self):
        code, out = case_cmd(self.cases, 'run', self.id, 'no-such-clue')
        self.assertEqual((code, out.strip()), (1, 'refused: no Clue named no-such-clue in the library'))


KF_LOG = 'logs/kaijuflow-test.log'
STATUS_503 = '2026-11-24T06:00:46.966105433Z    Status: 503'


class CaseWrites(unittest.TestCase):
    """A Case log opened for Inception's empty list (no Casebook entry matches it), and the agent's `case add`."""
    def setUp(self):
        self.root, self.run_dir, self.cases, _ = after(self, (INDEXER_DOWN,))
        [self.id] = logs(self.cases)

    def add(self, write):
        path = os.path.join(tempdir(self), 'write.json')
        with open(path, 'w') as f:
            json.dump(write, f)
        return case_cmd(self.cases, 'add', self.id, path)


class ClaimsCheckedTest(CaseWrites):

    def test_a_claim_whose_quote_the_evidence_holds_is_written(self):
        n = len(logs(self.cases)[self.id]['observations']) + 1
        code, out = self.add({'write': 'observation', 'says': 'the stand-in answered the search with a 503',
                              'quotes': [{'occurrence': 1, 'file': KF_LOG, 'text': STATUS_503},
                                         {'occurrence': 1, 'clue': 'altmount-refused-import',
                                          'text': 'the failure names no Source'}]})
        self.assertEqual((code, out.strip()), (0, f'{self.id}: observation {n} written'))
        obs = logs(self.cases)[self.id]['observations'][-1]
        self.assertEqual((obs['by'], obs['says']), ('agent', 'the stand-in answered the search with a 503'))

    def test_a_quoted_claim_the_evidence_does_not_hold_is_refused_and_nothing_is_written(self):
        before = logs(self.cases)[self.id]
        invented = '2026-11-24T06:00:46.966105433Z    Status: 429'
        code, out = self.add({'write': 'observation', 'says': 'the indexer was at its limit (429)',
                              'quotes': [{'occurrence': 1, 'file': KF_LOG, 'text': STATUS_503},
                                         {'occurrence': 1, 'file': KF_LOG, 'text': invented}]})
        self.assertEqual(code, 1)
        self.assertEqual(out.strip(), f'refused: quote 2 is not in occurrence 1\'s {KF_LOG}: "{invented}"')
        self.assertEqual(logs(self.cases)[self.id], before)

    def test_a_fact_a_clue_cut_short_is_quoted_as_it_was_written(self):
        # code quotes a Clue's fact whole, its "…" too (check-miss-import-wait-f98e6990, observation 9)
        log = logs(self.cases)[self.id]
        d = os.path.join(self.cases, self.id)
        log['clue_runs'].append({'clue': 'x', 'occurrence': 1, 'answer': 'yes', 'facts': ['the line AltMount wro…']})
        caselog.check_quotes(log, d, [{'occurrence': 1, 'clue': 'x', 'text': 'the line AltMount wro…'}], 'an observation')
        for text in ('the line AltMount wrote', '…' * 12):
            with self.subTest(text), self.assertRaises(caselog.Refused):
                caselog.check_quotes(log, d, [{'occurrence': 1, 'clue': 'x', 'text': text}], 'an observation')

    def test_every_claim_needs_a_quote_and_a_quote_is_read_only_from_the_evidence(self):
        for write, why in [
            ({'write': 'observation', 'says': 'the indexer is down', 'quotes': []},
             'an observation quotes the evidence it rests on: no quote given'),
            ({'write': 'observation', 'says': 'x', 'quotes': [{'occurrence': 1, 'file': KF_LOG, 'text': '503'}]},
             'quote 1 is too short to check (at least 10 characters that are not spaces)'),
            ({'write': 'observation', 'says': 'x', 'quotes': [{'occurrence': 1, 'file': '../../../meta.json',
                                                               'text': 'quick check here'}]},
             'quote 1 names ../../../meta.json, not a file in the evidence folder'),
            ({'write': 'observation', 'says': 'x', 'quotes': [{'occurrence': 3, 'file': KF_LOG, 'text': STATUS_503}]},
             'quote 1 names occurrence 3; this Case log has 1'),
            ({'write': 'observation', 'says': 'x', 'quotes': [{'occurrence': 1, 'clue': 'unscramble-read-error',
                                                               'text': 'read-error for HHWEB'}]},
             'quote 1 is not in what Clue unscramble-read-error said on occurrence 1: "read-error for HHWEB"'),
            ({'write': 'hypothesis', 'says': 'the stand-in lost its answer', 'refuted_if': '',
              'quotes': [{'occurrence': 1, 'file': KF_LOG, 'text': STATUS_503}]},
             'a hypothesis says what result would refute it (refuted_if)'),
            ({'write': 'guess', 'says': 'x'}, 'no write named guess (observation, hypothesis, result, research, ticket, ask, pause, conclude)'),
        ]:
            with self.subTest(why=why):
                code, out = self.add(write)
                self.assertEqual((code, out.strip()), (1, 'refused: ' + why))

    def test_a_hypothesis_is_kept_with_what_would_refute_it_and_its_result_is_checked_too(self):
        q = [{'occurrence': 1, 'file': KF_LOG, 'text': STATUS_503}]
        self.assertEqual(self.add({'write': 'hypothesis', 'says': 'the stand-in had no answer recorded for the search',
                                   'refuted_if': 'the answers kept for the play hold this search', 'quotes': q})[0], 0)
        code, out = self.add({'write': 'result', 'hypothesis': 1, 'now': 'holds', 'says': 'the store kept no answer',
                              'quotes': [{'occurrence': 1, 'file': KF_LOG, 'text': 'Data: not recorded'}]})
        self.assertEqual((code, out.strip()), (0, f'{self.id}: hypothesis 1 now holds'))
        [h] = logs(self.cases)[self.id]['hypotheses']
        self.assertEqual((h['status'], h['refuted_if'], h['result']['says']),
                         ('holds', 'the answers kept for the play hold this search', 'the store kept no answer'))
        self.assertEqual(self.add({'write': 'result', 'hypothesis': 2, 'now': 'refuted', 'says': 'x', 'quotes': q}),
                         (1, 'refused: this Case log has no hypothesis 2\n'))


class OneWriterAtATimeTest(CaseWrites):
    def test_a_write_waits_for_another_writer_of_the_same_log_and_neither_is_lost(self):
        d = os.path.join(self.cases, self.id)
        said = []
        write = {'write': 'research', 'question': 'Was the indexer down?', 'source': 'https://example.org/status',
                 'found': 'it was down that morning'}
        with caselog.locked(d):  # another writer (a second agent, or a check joining the log) holds it
            log = caselog.load(d)
            other = threading.Thread(target=lambda: said.append(self.add(write)))
            other.start()
            other.join(0.3)
            self.assertTrue(other.is_alive())  # it waits
            log['tickets'].append({'n': 1, 'ref': '#1', 'fact': 'x', 'by': 'agent', 't': 'now'})
            caselog.save(d, log)
        other.join(5)
        self.assertEqual(said, [(0, f'{self.id}: research 1 written\n')])
        log = caselog.load(d)
        self.assertEqual((len(log['tickets']), len(log['research'])), (1, 1))


class NeverGivesUpTest(CaseWrites):
    Q = [{'occurrence': 1, 'file': KF_LOG, 'text': STATUS_503}]

    def hypotheses(self, n):
        for i in range(n):
            self.assertEqual(self.add({'write': 'hypothesis', 'says': f'cause {i + 1}', 'refuted_if': 'a test says no',
                                       'quotes': self.Q})[0], 0)

    def test_research_and_a_ticket_for_a_new_fact_are_kept_and_counted(self):
        self.assertEqual(self.add({'write': 'research', 'question': 'When does the stand-in answer 503?',
                                   'source': 'tools/brain/indexer_standin.py', 'found': 'a miss in replay mode is a 503',
                                   'used': True}), (0, f'{self.id}: research 1 written\n'))
        self.assertEqual(self.add({'write': 'ticket', 'ref': '#999', 'fact': 'the stand-in names the missed request'}),
                         (0, f'{self.id}: ticket 1 written\n'))
        log = logs(self.cases)[self.id]
        self.assertEqual((log['research'][0]['used'], log['tickets'][0]['ref']), (True, '#999'))
        self.assertEqual(self.add({'write': 'ticket', 'ref': 'soon', 'fact': 'x'}),
                         (1, 'refused: a ticket is named by its number (#123) or its link\n'))

    def test_the_owner_is_asked_only_for_what_only_they_can_give(self):
        self.assertEqual(self.add({'write': 'ask', 'kind': 'live go', 'what': 'play Inception again live'})[0], 0)
        self.assertEqual(self.add({'write': 'ask', 'kind': 'login', 'what': 'the second provider'})[0], 0)
        self.assertEqual(self.add({'write': 'ask', 'kind': 'opinion', 'what': 'which cause do you think?'}),
                         (1, 'refused: a Case log comes to the owner only for what only they can give: a live go or a '
                             'login (kind)\n'))

    def test_a_pause_keeps_several_hypotheses_and_says_what_comes_next(self):
        nxt = {'do': 'research', 'what': "read the stand-in's replay code"}
        self.hypotheses(1)
        self.assertEqual(self.add({'write': 'pause', 'next': nxt}),
                         (1, 'refused: keep several hypotheses at once: this Case log has 1\n'))
        self.hypotheses(1)
        self.assertEqual(self.add({'write': 'pause'}),
                         (1, 'refused: a stuck case keeps going: say what comes next (next.do: research, clue, ticket, '
                             'owner, capture)\n'))
        self.assertEqual(self.add({'write': 'pause', 'next': {'do': 'owner', 'what': 'wait'}}),
                         (1, 'refused: the next step is the owner only after an ask (a live go or a login)\n'))
        self.assertEqual(self.add({'write': 'pause', 'next': nxt}), (0, f'{self.id}: attempt 2 paused; next: research\n'))
        self.assertEqual(logs(self.cases)[self.id]['attempts'][-1]['next'], nxt)


AM_LOG = 'logs/altmount-kf-test.log'
SIC_REFUSED = 'level=WARN msg="File does not match allowed extensions" filename=' + SIC
SIC_CHECKED = f'"title": "{SIC}", "status": "verified"'
RECIPE = [{'clue': 'check-passed-source', 'answer': 'yes'}, {'clue': 'altmount-extension-refused', 'answer': 'yes'}]
_SIC = [{'occurrence': 1, 'file': AM_LOG, 'text': SIC_REFUSED}]
HYPOTHESES = ({'says': 'AltMount refuses the file for its name, which ends in no video extension, although the health '
                       'check passed it', 'refuted_if': 'AltMount took the file', 'quotes': _SIC},
              {'says': "the Source's articles are gone", 'refuted_if': 'the health check passed it', 'quotes': _SIC})
REFUTE_2 = {'write': 'result', 'hypothesis': 2, 'now': 'refuted', 'says': 'its check verified it',
            'quotes': [{'occurrence': 1, 'file': 'steps.jsonl', 'text': SIC_CHECKED}]}


def drilled(case, name):
    """The evidence folder a Drill-down of #218's Witcher left (a copy of the capture, its kind a Drill-down's)."""
    _, run_dir = stored_check(case, name=name, plays=(TWO_REFUSALS,))
    folder = os.path.join(run_dir, 'evidence', '01-218-witcher-two-refusals')
    with open(os.path.join(folder, 'evidence.json')) as f:
        meta = json.load(f)
    put_json(os.path.join(folder, 'evidence.json'), dict(meta, kind=drill.KIND))
    return folder


class SolvedTest(CaseWrites):
    """SiC-AsRequested in #218: its check passed it, AltMount refused its file for the extension; the Casebook's
    look-alike (no-extension-file-passed) has no confirming test, so the failure opens a Case log."""
    def setUp(self):
        self.root, self.run_dir, self.cases, _ = after(self, (TWO_REFUSALS,))
        [self.id] = logs(self.cases)
        for h in HYPOTHESES:
            self.assertEqual(self.add(dict(h, write='hypothesis'))[0], 0)
        self.assertEqual(self.add(REFUTE_2)[0], 0)

    def conclude(self, **kw):
        write = dict({'write': 'conclude', 'hypothesis': 1, 'title': 'AltMount refused a file the check passed, for '
                      'its extension.', 'saw': 'The play regenerated on the next Source after a wait.',
                      'cause': "The release's video file has no video extension in its name, so AltMount refuses it.",
                      'whose': 'AltMount', 'step': 'import_wait', 'recipe': RECIPE,
                      'quotes': [{'occurrence': 1, 'file': AM_LOG, 'text': SIC_REFUSED}]}, **kw)
        return self.add(write)

    def hold(self):
        self.assertEqual(self.add({'write': 'result', 'hypothesis': 1, 'now': 'holds', 'says': 'AltMount said so',
                                   'quotes': [{'occurrence': 1, 'file': AM_LOG, 'text': SIC_REFUSED}]})[0], 0)

    def test_a_conclusion_needs_its_hypothesis_held_the_others_settled_and_a_recipe_that_passes(self):
        self.assertEqual(self.conclude(), (1, 'refused: hypothesis 1 does not hold yet (open)\n'))
        self.hold()
        self.assertEqual(self.conclude(recipe=[{'clue': 'unscramble-read-error', 'answer': 'yes'}]),
                         (1, 'refused: the recipe says no on occurrence 1: unscramble-read-error answered no '
                             '(wanted yes)\n'))
        self.assertEqual(self.conclude(recipe=[{'clue': 'not-built', 'answer': 'yes'}]),
                         (1, 'refused: no Clue named not-built in the library\n'))
        self.assertEqual(self.conclude(whose='nobody'),
                         (1, 'refused: whose must be one of: KaijuFlow, AltMount, indexer, Usenet, test-only\n'))

    def test_a_case_seen_only_in_checks_is_probable_and_one_repeated_at_will_is_proved(self):
        self.hold()
        self.assertEqual(self.conclude(), (0, f'{self.id}: concluded: probable (the recipe passed on occurrence 1; '
                                              'not repeated at will)\n'))
        self.assertEqual(logs(self.cases)[self.id]['status'], 'probable')
        _, again = stored_check(self, plays=(TWO_REFUSALS,))  # the evidence folder a Drill-down of the title left
        code, out = case_cmd(self.cases, 'repeat', self.id, os.path.join(again, 'evidence', '01-218-witcher-two-refusals'))
        self.assertEqual((code, out.strip()), (0, f'{self.id}: occurrence 2 added (repeat); now proved'))
        log = logs(self.cases)[self.id]
        self.assertEqual((log['status'], log['conclusions'][0]['passed_on']), ('proved', [1, 2]))
        code, out = case_cmd(self.cases, 'repeat', self.id, os.path.join(self.run_dir, 'evidence', '01-218-witcher-two-refusals'))
        self.assertEqual((code, out.strip()), (1, 'refused: that evidence folder is occurrence 1 already (check)'))
        code, out = case_cmd(self.cases, 'repeat', self.id, INDEXER_DOWN)
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("refused: no failure in that evidence folder has this Case log's fingerprint"), out)

    def test_a_drill_down_that_repeats_the_failure_joins_as_a_repeat_and_proves_the_case(self):
        self.hold()
        self.conclude()
        folder = drilled(self, '2026-11-25T090000Z-drill-down')
        run_dir = os.path.dirname(os.path.dirname(folder))

        summary = diagnosis.after_check(run_dir, os.path.dirname(run_dir), cases=self.cases)

        log = logs(self.cases)[self.id]
        self.assertEqual([o['how'] for o in log['occurrences']], ['check', 'repeat'])
        self.assertEqual((log['status'], log['conclusions'][0]['passed_on']), ('proved', [1, 2]))
        self.assertEqual(summary['cases'], [{'id': self.id, 'status': 'proved', 'occurrences': 2, 'new': False}])
        code, out = case_cmd(self.cases, 'repeat', self.id, folder)
        self.assertEqual((code, out.strip()), (1, 'refused: that evidence folder is occurrence 2 already (repeat)'))

    def test_a_case_log_a_drill_down_opened_is_proved_by_a_later_drill_down(self):
        cases = os.path.join(tempdir(self), 'cases')
        run_dir = os.path.dirname(os.path.dirname(drilled(self, '2026-11-25T090000Z-drill-down')))
        diagnosis.after_check(run_dir, os.path.dirname(run_dir), cases=cases)
        [cid] = logs(cases)
        self.assertEqual([o['how'] for o in logs(cases)[cid]['occurrences']], ['check'])  # the first sighting
        self.id, self.cases = cid, cases
        for h in HYPOTHESES:
            self.assertEqual(self.add(dict(h, write='hypothesis'))[0], 0)
        self.assertEqual(self.add(REFUTE_2)[0], 0)
        self.hold()
        self.assertIn('probable', self.conclude()[1])
        again = drilled(self, '2026-11-26T090000Z-drill-down')
        self.assertEqual(case_cmd(cases, 'repeat', cid, again), (0, f'{cid}: occurrence 2 added (repeat); now proved\n'))

    def test_a_solved_case_written_up_as_an_entry_passes_the_casebook_format_and_index_test(self):
        self.hold()
        self.conclude()
        book = casebook_copy(self)
        code, out = case_cmd(self.cases, 'entry', self.id, 'altmount-extension-refused-file', '--casebook', book)
        self.assertEqual((code, out.strip()), (0, f'{self.id}: Casebook entry altmount-extension-refused-file written, index '
                                                  'written again: commit both through review'))

        self.assertEqual(casebook.problems(book), [])
        entries, _ = casebook.load(book)
        e = entries['altmount-extension-refused-file']
        self.assertEqual((e['kind'], e['step'], e['whose'], e['status'], e['confirm']),
                         ('check miss', 'import_wait', 'AltMount', 'open', RECIPE))
        self.assertEqual(e['seen'], [{'check': '2026-11-23T183239Z-baseline-218', 'title': 'The Witcher S01E01',
                                      'play': 'evidence/01-218-witcher-two-refusals', 'date': '2026-11-23',
                                      'rules': diagnosis.load_rules()['version']}])
        _, sections = casebook.read_entry(os.path.join(book, 'altmount-extension-refused-file.md'))
        self.assertIn("the Source's articles are gone", sections['Ruled out'])
        self.assertIn('Probable, not proved', sections['How it was proved'])
        self.assertIn(SIC_REFUSED, sections['Signs'])
        self.assertEqual(logs(self.cases)[self.id]['conclusions'][0]['entry'], 'altmount-extension-refused-file')
        self.assertEqual(caselog.count_open(self.cases), 0)

        [_, sic] = diagnosis.diagnose(TWO_REFUSALS, entries=diagnosis.load_index(book))['failures']  # the next one
        self.assertEqual((sic['release'], sic['verdict'], sic['cause']), (SIC, 'found', 'altmount-extension-refused-file'))
        self.assertEqual(case_cmd(self.cases, 'entry', self.id, 'unscramble-read-error', '--casebook', book),
                         (1, 'refused: cause 1 is written up already (Casebook entry altmount-extension-refused-file)\n'))

    def test_an_unconcluded_case_is_not_written_up(self):
        self.assertEqual(case_cmd(self.cases, 'entry', self.id, 'x-y', '--casebook', casebook_copy(self)),
                         (1, f'refused: {self.id} is not concluded yet (open)\n'))



# --------------------------------------------------------------------------- several causes under one fingerprint (#471)

def repeated(case, folder, name):
    """The evidence folder a Drill-down of the captured play left: a copy of it, its kind a Drill-down's."""
    _, run_dir = stored_check(case, name=name, plays=(folder,))
    [copy] = [os.path.join(run_dir, 'evidence', n) for n in os.listdir(os.path.join(run_dir, 'evidence'))]
    with open(os.path.join(copy, 'evidence.json')) as f:
        meta = json.load(f)
    put_json(os.path.join(copy, 'evidence.json'), dict(meta, kind=drill.KIND))
    return copy


def fact(log, clue, n):
    """The first fact a Clue gave on one occurrence of the log, to quote."""
    return next(r['facts'][0] for r in log['clue_runs'] if r['clue'] == clue and r['occurrence'] == n).rstrip('…')


class CausesUnderOneFingerprint(unittest.TestCase):
    """A Case log whose fingerprint more than one cause shares (#471): each cause concluded for the occurrences it covers."""
    entries = ()  # the Casebook's entries a check diagnoses with: none yet

    def check(self, name, plays, **kw):
        _, run_dir = stored_check(self, name=name, plays=plays)
        return diagnosis.after_check(run_dir, os.path.dirname(run_dir), cases=self.cases, entries=list(self.entries), **kw)

    def add(self, write):
        path = os.path.join(tempdir(self), 'write.json')
        put_json(path, write)
        return case_cmd(self.cases, 'add', self.id, path)

    def ok(self, write):
        code, out = self.add(write)
        self.assertEqual(code, 0, out)
        return out.strip()

    def log(self):
        return caselog.load(os.path.join(self.cases, self.id))

    def held(self, says, *quotes, refuted=False):
        n = len(self.log()['hypotheses']) + 1
        self.ok({'write': 'hypothesis', 'says': says, 'refuted_if': 'its recipe says no on its occurrences',
                 'quotes': list(quotes)})
        self.ok({'write': 'result', 'hypothesis': n, 'now': 'refuted' if refuted else 'holds', 'says': says,
                 'quotes': list(quotes)})
        return n

    def conclude(self, hypothesis, recipe, occurrences=None, **kw):
        write = dict({'write': 'conclude', 'hypothesis': hypothesis, 'title': f'cause {hypothesis}',
                      'saw': 'Nothing played from this Source.', 'cause': f'the cause of hypothesis {hypothesis}',
                      'whose': 'KaijuFlow', 'step': 'play_check', 'recipe': recipe,
                      'quotes': self.log()['hypotheses'][hypothesis - 1]['quotes']}, **kw)
        if occurrences is not None:
            write['occurrences'] = occurrences
        return self.add(write)

    def entry(self, entry_id, *more):
        return case_cmd(self.cases, 'entry', self.id, entry_id, '--casebook', self.book, *more)


SSEE = [{'clue': 'altmount-episode-name-unread', 'answer': 'yes'}]
PASSED_NOT_IN_PACK = [{'clue': 'check-passed-episode-not-in-pack', 'answer': 'yes'}]


class TwoCauses(CausesUnderOneFingerprint):
    """Case log check-miss-import-wait-f98e6990: `AltMount returned no ready file for this Source` for The Wire's CtrlHD
    pack (AltMount cannot read S0407) and for Star Wars' one-video release and Rent-a-Girlfriend's extras-only 7z (the
    Play-time check passed a release no file of which is the episode), real captures in fixtures/2026-12-01-episode-match/
    and fixtures/2026-12-02-pass-rule-escapes/."""
    def setUp(self):
        self.cases = os.path.join(tempdir(self), 'cases')
        self.book = tempdir(self)
        self.check('2026-12-01T004045Z-quick-check', (WIRE_S0407,))
        self.check('2026-12-02T135955Z-full-check', (STAR_WARS_ONE_FILE, RENT_EXTRAS))
        [self.id] = [i for i in logs(self.cases) if i.startswith('check-miss-')]  # Rent-a-Girlfriend's wrong title has its own
        log = self.log()
        self.assertEqual([o['release'] for o in log['occurrences']], [CTRLHD, IVY, TRASH])
        self.ssee = self.held("AltMount v0.4.0 cannot read the CtrlHD pack's S0407", {
            'occurrence': 1, 'clue': 'altmount-episode-name-unread', 'text': fact(log, 'altmount-episode-name-unread', 1)})
        self.held('the Usenet articles of the episode were gone', {
            'occurrence': 1, 'clue': 'altmount-episode-name-unread', 'text': fact(log, 'altmount-episode-name-unread', 1)},
            refuted=True)
        self.passed = self.held('the Play-time check passed a release no video of which is the episode', *[
            {'occurrence': n, 'clue': 'check-passed-episode-not-in-pack',
             'text': fact(log, 'check-passed-episode-not-in-pack', n)} for n in (2, 3)])


class TwoCausesTest(TwoCauses):
    def test_each_cause_is_concluded_for_its_own_occurrences_and_the_log_closes_when_every_one_is_under_one(self):
        self.assertEqual(self.conclude(self.passed, PASSED_NOT_IN_PACK)[1].strip(),  # no occurrences named: all of them
                         'refused: the recipe says no on occurrence 1: check-passed-episode-not-in-pack answered no '
                         '(wanted yes); a cause that covers only some occurrences names them (occurrences)')

        self.assertEqual(self.conclude(self.ssee, SSEE, [1]), (0, f'{self.id}: concluded cause 1: probable (the recipe '
                                                                  'passed on occurrence 1; not repeated at will); '
                                                                  'occurrences 2, 3 are under no cause yet: still open\n'))
        self.assertEqual(self.log()['status'], 'open')
        self.assertEqual(self.conclude(self.passed, PASSED_NOT_IN_PACK, [2, 3]),
                         (0, f'{self.id}: concluded cause 2: probable (the recipe passed on occurrences 2, 3; not '
                             'repeated at will); every occurrence is under a cause\n'))

        log = self.log()
        self.assertEqual(log['status'], 'probable')
        self.assertEqual([(c['n'], c['hypothesis'], c['occurrences'], c['passed_on'], c['result']) for c in log['conclusions']],
                         [(1, self.ssee, [1], [1], 'probable'), (2, self.passed, [2, 3], [2, 3], 'probable')])
        self.assertIn('## Conclusions', caselog.show(self.cases, self.id))

    def test_a_cause_is_proved_by_its_own_repeat_and_the_log_by_every_cause_proved(self):
        self.conclude(self.ssee, SSEE, [1])
        self.conclude(self.passed, PASSED_NOT_IN_PACK, [2, 3])
        rent = repeated(self, RENT_EXTRAS, '2026-12-02T161012Z-drill-down')
        self.assertEqual(case_cmd(self.cases, 'repeat', self.id, rent),
                         (0, f'{self.id}: occurrence 4 added (repeat); under cause 2, now proved\n'))
        log = self.log()
        self.assertEqual([(c['occurrences'], c['result']) for c in log['conclusions']], [([1], 'probable'), ([2, 3, 4], 'proved')])
        self.assertEqual(log['status'], 'probable')  # cause 1 is not repeated yet
        wire = repeated(self, WIRE_S0407, '2026-12-01T021148Z-drill-down')
        self.assertEqual(case_cmd(self.cases, 'repeat', self.id, wire),
                         (0, f'{self.id}: occurrence 5 added (repeat); under cause 1, now proved\n'))
        self.assertEqual(self.log()['status'], 'proved')

    def test_a_recipe_that_does_not_tell_its_cause_from_another_is_refused(self):
        self.conclude(self.ssee, SSEE, [1])
        self.assertEqual(self.conclude(self.passed, PASSED_NOT_IN_PACK, [1, 2, 3]),
                         (1, 'refused: occurrence 1 is under cause 1 already\n'))
        both = [{'clue': 'check-passed-source', 'answer': 'yes'}]  # yes on all three: it tells no cause from another
        self.assertEqual(self.conclude(self.passed, both, [2, 3]),
                         (1, 'refused: the recipe passes on occurrence 1 too, which cause 1 covers: a recipe tells its '
                             'cause from the others\n'))
        self.assertEqual(self.conclude(self.ssee, SSEE, [2]), (1, f'refused: hypothesis {self.ssee} is concluded already '
                                                                  '(cause 1)\n'))
        self.assertEqual(self.conclude(self.passed, PASSED_NOT_IN_PACK, [4]),
                         (1, 'refused: this Case log has no occurrence 4\n'))

    def test_case_entry_writes_each_causes_entry_and_diagnosis_finds_each_on_its_own_capture(self):
        self.conclude(self.ssee, SSEE, [1])
        self.assertEqual(self.entry('wire-ssee'), (1, f'refused: {self.id} is not concluded yet (open): occurrences 2, 3 '
                                                      'are under no cause (--cause <n> writes up one cause alone)\n'))
        self.conclude(self.passed, PASSED_NOT_IN_PACK, [2, 3])
        self.assertEqual(self.entry('wire-ssee'), (1, f'refused: {self.id} has 2 causes: name the one to write up '
                                                      '(--cause 1 or 2)\n'))

        self.assertEqual(self.entry('wire-ssee', '--cause', '1'),
                         (0, f'{self.id}: Casebook entry wire-ssee written for cause 1, index written again: commit both '
                             'through review\n'))
        self.assertFalse(caselog.written_up(self.log()))  # cause 2 is not written up yet
        self.assertEqual(self.entry('wire-ssee', '--cause', '2'), (1, 'refused: the Casebook has an entry wire-ssee already\n'))
        self.assertEqual(self.entry('passed-not-in-pack', '--cause', '2')[0], 0)
        self.assertEqual(self.entry('again', '--cause', '2'),
                         (1, 'refused: cause 2 is written up already (Casebook entry passed-not-in-pack)\n'))

        self.assertEqual(casebook.problems(self.book), [])
        entries, _ = casebook.load(self.book)
        self.assertEqual([s['play'] for s in entries['wire-ssee']['seen']], ['evidence/01-04-the-wire-s04e07'])
        self.assertEqual([s['play'] for s in entries['passed-not-in-pack']['seen']],
                         ['evidence/01-04-star-wars-clone-wars-s01e04', 'evidence/02-08-rent-a-girlfriend-s01e41'])
        self.assertEqual(entries['passed-not-in-pack']['confirm'], PASSED_NOT_IN_PACK)
        ruled = {e: casebook.read_entry(os.path.join(self.book, e + '.md'))[1]['Ruled out']
                 for e in ('wire-ssee', 'passed-not-in-pack')}
        self.assertIn('the Usenet articles of the episode were gone', ruled['wire-ssee'])  # it quoted occurrence 1 only
        self.assertNotIn('the Usenet articles of the episode were gone', ruled['passed-not-in-pack'])
        index = diagnosis.load_index(self.book)
        for folder, release, cause in ((WIRE_S0407, CTRLHD, 'wire-ssee'), (STAR_WARS_ONE_FILE, IVY, 'passed-not-in-pack'),
                                       (RENT_EXTRAS, TRASH, 'passed-not-in-pack')):
            with self.subTest(capture=os.path.basename(folder)):
                [f] = [f for f in diagnosis.diagnose(folder, entries=index)['failures'] if f['release'] == release]
                self.assertEqual((f['verdict'], f['cause']), ('found', cause))
        log = self.log()
        self.assertTrue(caselog.written_up(log))
        self.assertEqual([c['entry'] for c in log['conclusions']], ['wire-ssee', 'passed-not-in-pack'])
        self.assertIn('wire-ssee', caselog.show(self.cases, self.id))

    def test_a_new_occurrence_of_either_cause_leaves_its_log_closed_and_starts_no_agent(self):
        self.conclude(self.ssee, SSEE, [1])
        self.conclude(self.passed, PASSED_NOT_IN_PACK, [2, 3])
        started = []

        summary = self.check('2026-12-04T060000Z-full-check', (WIRE_S0407, RENT_EXTRAS),
                             agent=lambda cases, ids, run_dir: started.append(ids))

        log = self.log()
        self.assertEqual([c['occurrences'] for c in log['conclusions']], [[1, 4], [2, 3, 5]])
        self.assertEqual(log['status'], 'probable')
        self.assertIn({'id': self.id, 'status': 'probable', 'occurrences': 5, 'new': False}, summary['cases'])
        self.assertFalse(any(self.id in ids for ids in started))  # only Rent-a-Girlfriend's wrong title, its own log


class LeadsRuledOutTest(TwoCauses):
    """The checks diagnose with the Casebook but the two causes' own entries (each would find its occurrences, which then
    join no Case log) and the two later causes of the same sign: yearless-pack-of-another-show, whose sign fits, is tried on each occurrence and ruled out."""
    def setUp(self):
        self.entries = [e for e in diagnosis.load_index(casebook_copy(self))
                        if e['id'] not in ('altmount-ssee-episode-names', 'check-passed-pack-lacking-episode',
                                           'check-passed-numbered-pack', 'check-passed-archive-pack-read-in-part')]
        super().setUp()

    def test_each_causes_entry_rules_out_the_lead_as_tried_on_its_own_occurrences(self):
        self.conclude(self.ssee, SSEE, [1])
        self.conclude(self.passed, PASSED_NOT_IN_PACK, [2, 3])
        tried = [o['occurrence'] for o in self.log()['observations'] if ': ruled out:' in o['says']]
        self.assertEqual(tried, [1, 2])  # can't tell on Rent-a-Girlfriend's 7z
        self.assertEqual(self.entry('wire-ssee', '--cause', '1')[0], 0)
        self.assertEqual(self.entry('passed-not-in-pack', '--cause', '2')[0], 0)
        lead = ('- looked like yearless-pack-of-another-show (`* | import_wait not ok | AltMount returned no ready file for '
                'this Source`); its confirming test: ruled out: pack-lacks-episode answered no (wanted yes), '
                f'check-passed-archive-pack-read-in-part answered no (wanted no) (Case log `{self.id}`).')
        for e in ('wire-ssee', 'passed-not-in-pack'):
            with self.subTest(entry=e):  # each tried once on the cause's own occurrences, not on the other's
                ruled = casebook.read_entry(os.path.join(self.book, e + '.md'))[1]['Ruled out'].split('\n')
                self.assertEqual(ruled.count(lead), 1)


class OpenAgainTest(CausesUnderOneFingerprint):
    def test_a_new_occurrence_no_causes_recipe_passes_on_opens_the_log_again(self):
        self.cases = os.path.join(tempdir(self), 'cases')
        self.check('2026-12-01T004045Z-quick-check', (WIRE_S0407,))
        [self.id] = logs(self.cases)
        q = {'occurrence': 1, 'clue': 'altmount-episode-name-unread',
             'text': fact(self.log(), 'altmount-episode-name-unread', 1)}
        self.held("AltMount v0.4.0 cannot read the CtrlHD pack's S0407", q)
        self.held('the Usenet articles of the episode were gone', q, refuted=True)
        self.assertEqual(self.conclude(1, SSEE)[0], 0)  # no occurrences named: every one, as before #471
        self.assertEqual(self.log()['status'], 'probable')

        _, run_dir = stored_check(self, name='2026-12-02T135955Z-full-check', plays=(STAR_WARS_ONE_FILE,))
        summary = diagnosis.after_check(run_dir, os.path.dirname(run_dir), cases=self.cases, entries=[])

        log = self.log()
        self.assertEqual((log['status'], [c['occurrences'] for c in log['conclusions']]), ('open', [[1]]))
        self.assertEqual(summary['cases'], [{'id': self.id, 'status': 'open', 'occurrences': 2, 'new': False}])
        shown = caselog.show(self.cases, self.id)  # one cause no longer over every occurrence: named, the rest said
        self.assertIn('Cause 1, occurrence 1: **probable**', shown)
        self.assertIn('Under no cause yet: occurrence 2.', shown)


class OneConclusionBefore471Test(CausesUnderOneFingerprint):
    """A Case log written before #471 has one `conclusion` and the log's `entry`, its recipe's `against` the occurrences
    that opened it again (as check-miss-import-wait-f98e6990 has): read as one cause over the occurrences it passed on."""
    def test_its_other_occurrences_can_be_concluded_as_a_second_cause(self):
        self.cases = os.path.join(tempdir(self), 'cases')
        self.check('2026-12-01T004045Z-quick-check', (WIRE_S0407,))
        [self.id] = logs(self.cases)
        log = self.log()
        q = {'occurrence': 1, 'clue': 'altmount-episode-name-unread', 'text': fact(log, 'altmount-episode-name-unread', 1)}
        self.held("AltMount v0.4.0 cannot read the CtrlHD pack's S0407", q)
        self.held('the Usenet articles of the episode were gone', q, refuted=True)
        self.assertEqual(self.conclude(1, SSEE)[0], 0)
        d = os.path.join(self.cases, self.id)
        old = caselog.load(d)
        [c] = old.pop('conclusions')
        for k in ('n', 'occurrences', 'entry'):
            c.pop(k)
        put_json(os.path.join(d, caselog.CASE), dict(old, format=1, conclusion=c, entry='altmount-ssee-episode-names'))
        self.check('2026-12-02T135955Z-full-check', (STAR_WARS_ONE_FILE, RENT_EXTRAS))
        log = self.log()
        self.assertEqual(log['status'], 'open')
        self.assertEqual([(c['occurrences'], c['entry']) for c in log['conclusions']], [([1], 'altmount-ssee-episode-names')])
        self.assertFalse(caselog.written_up(log))  # its entry covers cause 1 only

        n = self.held('the Play-time check passed a release no video of which is the episode', *[
            {'occurrence': n, 'clue': 'check-passed-episode-not-in-pack',
             'text': fact(log, 'check-passed-episode-not-in-pack', n)} for n in (2, 3)])
        self.assertEqual(self.conclude(n, PASSED_NOT_IN_PACK, [2, 3])[0], 0)
        self.assertEqual(self.log()['status'], 'probable')


F_NOTHING = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', '2026-12-03-nothing-to-play-causes')
SOUL_MATE_71 = os.path.join(F_NOTHING, '01-soul-mate-s01e71')
ROCKY = os.path.join(F_NOTHING, '03-i-play-rocky')
ROCK_LEE = os.path.join(F_NOTHING, '25-naruto-spin-off-rock-lee-his-ninja-pals-s01e34')
GODDESS = os.path.join(F_NOTHING, '18-ah-my-goddess-s01e18')


def _blocks(ev):
    return [line.split('Blocked: ', 1)[1] for line in ev.kf_lines if 'Blocked: ' in line]


def _other_episodes(ev, failure):
    b = _blocks(ev)
    if not b:
        return clues.CANT, ['no Source was blocked']
    return (clues.YES if all(x.startswith('No file of the pack is') for x in b) else clues.NO), b[:1]


def _rar4(ev, failure):
    b = _blocks(ev)
    rar4 = any(x.startswith('RAR4 archive') for x in b) and not any(x.startswith('No file of the pack is') for x in b)
    return (clues.YES if rar4 else clues.NO), b[:1] or ['no Source was blocked']


def _backup(ev, failure):
    said = next((s.get('backup') for s in ev.steps if s.get('step') == 'list' and 'backup' in s), None)
    if said is None:
        return clues.CANT, ['the list line says nothing of the backup']
    return (clues.YES if said == 'not needed' else clues.NO), [f'the backup indexer: {said}']


STAND_INS = {  # stand-ins for the Clues the diagnosing agent plans for this log (its attempt 8): they read real lines
    'every-block-names-other-episodes': _other_episodes, 'pass-rule-blocked-rar4': _rar4,
    'backup-not-asked': _backup}


class ThreeCausesTest(CausesUnderOneFingerprint):
    """Case log nothing-to-play-play-check-05259b79: `every Source KaijuFlow looked at failed its check` for four
    plays (fixtures/2026-12-03-nothing-to-play-causes/), three causes: nothing exists (Soul Mate), the pass rule blocks
    a stored RAR4 set AltMount streams (I Play Rocky, Rock Lee), the backup indexer never asked (Ah! My Goddess)."""
    def setUp(self):
        for name, run in STAND_INS.items():
            clues.CLUES[name] = clues.Clue(name, name, run)
            self.addCleanup(clues.CLUES.pop, name)
        self.cases = os.path.join(tempdir(self), 'cases')
        self.book = tempdir(self)
        self.check('2026-12-01T045653Z-drill-down', (SOUL_MATE_71,))
        self.check('2026-12-02T135955Z-full-check', (ROCKY, ROCK_LEE))
        self.check('2026-12-03T061151Z-full-check', (GODDESS,))
        [self.id] = logs(self.cases)
        self.assertEqual([o['label'] for o in self.log()['occurrences']],
                         ['Soul Mate S01E71', 'I Play Rocky', 'NARUTO Spin-Off: Rock Lee & His Ninja Pals S01E34',
                          'Ah! My Goddess S01E18'])

        def kf(n, text):
            return {'occurrence': n, 'file': KF_LOG, 'text': text}
        self.nothing = self.held('nothing of the episode exists', kf(1, 'Blocked: No file of the pack is S01E71'))
        self.rar4 = self.held('the pass rule blocks a stored RAR4 set AltMount streams', kf(2, 'Blocked: RAR4 archive'),
                              kf(3, 'Blocked: RAR4 archive'))
        self.held('AltMount cannot stream a RAR4 set', kf(2, 'Blocked: RAR4 archive'), refuted=True)
        self.backup = self.held('the backup indexer was never asked',
                                {'occurrence': 4, 'file': 'steps.jsonl', 'text': '"backup": "not needed"'})

    def test_each_of_three_causes_is_concluded_and_written_up_on_its_own(self):
        self.assertEqual(self.conclude(self.nothing, [{'clue': 'every-block-names-other-episodes', 'answer': 'yes'}], [1],
                                       whose='indexer', step='search')[0], 0)
        self.assertEqual(self.conclude(self.rar4, [{'clue': 'pass-rule-blocked-rar4', 'answer': 'yes'}], [2, 3])[0], 0)
        self.assertEqual(self.log()['status'], 'open')
        code, out = self.conclude(self.backup, [{'clue': 'backup-not-asked', 'answer': 'yes'},
                                                {'clue': 'pass-rule-blocked-rar4', 'answer': 'no'}], [4], step='search')
        self.assertEqual((code, out), (0, f'{self.id}: concluded cause 3: probable (the recipe passed on occurrence 4; '
                                          'not repeated at will); every occurrence is under a cause\n'))
        log = self.log()
        self.assertEqual(log['status'], 'probable')
        self.assertEqual([(c['hypothesis'], c['occurrences']) for c in log['conclusions']],
                         [(self.nothing, [1]), (self.rar4, [2, 3]), (self.backup, [4])])

        for n, entry in ((1, 'nothing-of-the-episode'), (2, 'pass-rule-blocks-stored-rar4'), (3, 'backup-never-asked')):
            self.assertEqual(self.entry(entry, '--cause', str(n))[0], 0)
        self.assertEqual(casebook.problems(self.book), [])
        self.assertEqual(caselog.count_open(self.cases), 0)
        summary = self.check('2026-12-06T060000Z-full-check', (ROCKY,))  # the RAR4 cause again
        self.assertEqual(summary['open_cases'], 0)  # the number the check's report shows
        log = self.log()
        self.assertEqual(([c['occurrences'] for c in log['conclusions']], log['status']),
                         ([[1], [2, 3, 5], [4]], 'probable'))

    def test_a_new_occurrence_the_only_causes_recipe_cannot_tell_is_under_no_cause_while_others_are_left(self):
        backup = [{'clue': 'backup-not-asked', 'answer': 'yes'}, {'clue': 'pass-rule-blocked-rar4', 'answer': 'no'}]
        self.assertEqual(self.conclude(self.backup, backup, [4], step='search')[0], 0)  # 1-3 under no cause yet

        summary = self.check('2026-12-06T060000Z-full-check', (SOUL_MATE_71,))  # no list line: the backup Clue can't tell

        log = self.log()
        self.assertEqual([c['occurrences'] for c in log['conclusions']], [[4]])
        self.assertIn({'id': self.id, 'status': 'open', 'occurrences': 5, 'new': False}, summary['cases'])
        self.assertIn('Under no cause yet: occurrences 1, 2, 3, 5.', caselog.show(self.cases, self.id))


class TwoRecipesPassTest(CausesUnderOneFingerprint):
    """Three causes told apart on Soul Mate, I Play Rocky and Ah! My Goddess; Rock Lee then comes in, on which the
    backup cause's recipe and the RAR4 cause's both pass."""
    def test_a_new_occurrence_two_causes_recipes_pass_on_is_under_neither_and_opens_the_log_again(self):
        for name, run in STAND_INS.items():
            clues.CLUES[name] = clues.Clue(name, name, run)
            self.addCleanup(clues.CLUES.pop, name)
        self.cases = os.path.join(tempdir(self), 'cases')
        self.check('2026-12-01T045653Z-drill-down', (SOUL_MATE_71,))
        self.check('2026-12-02T135955Z-full-check', (ROCKY,))
        self.check('2026-12-03T061151Z-full-check', (GODDESS,))
        [self.id] = logs(self.cases)
        backup = self.held('the backup indexer was never asked',
                           {'occurrence': 3, 'file': 'steps.jsonl', 'text': '"backup": "not needed"'})
        rar4 = self.held('the pass rule blocks a stored RAR4 set AltMount streams',
                         {'occurrence': 2, 'file': KF_LOG, 'text': 'Blocked: RAR4 archive'})
        nothing = self.held('nothing of the episode exists',
                            {'occurrence': 1, 'file': KF_LOG, 'text': 'Blocked: No file of the pack is S01E71'})
        self.assertEqual(self.conclude(backup, [{'clue': 'backup-not-asked', 'answer': 'yes'}], [3], step='search')[0], 0)
        self.assertEqual(self.conclude(rar4, [{'clue': 'pass-rule-blocked-rar4', 'answer': 'yes'}], [2])[0], 0)
        self.assertEqual(self.conclude(nothing, [{'clue': 'every-block-names-other-episodes', 'answer': 'yes'}], [1],
                                       whose='indexer', step='search')[0], 0)
        self.assertEqual(self.log()['status'], 'probable')

        rock_lee = repeated(self, ROCK_LEE, '2026-12-04T060000Z-drill-down')
        self.assertEqual(case_cmd(self.cases, 'repeat', self.id, rock_lee),
                         (0, f"{self.id}: occurrence 4 added (repeat); the recipes of causes 1 and 2 both pass on it: "
                             'open again\n'))
        log = self.log()
        self.assertEqual(([c['occurrences'] for c in log['conclusions']], log['status']), ([[3], [2], [1]], 'open'))


FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures')
HEAVENS = os.path.join(FIXTURES, '2026-12-01-yearless', '02-battle-through-the-heavens')
MINUTES = os.path.join(FIXTURES, '2026-12-10-quick-check-case', '05-this-hour-has-22-minutes-s01e04')
FILM = [{'clue': 'search-missed-yearless-release', 'answer': 'yes'}]


class EmptyLists(CausesUnderOneFingerprint):
    """Case log nothing-to-play-indexer-page-1ee0d82c: an empty list has one fingerprint for a film and for an episode.
    Its one cause is a film's (posted with no year), and its recipe's Clue asks only about films: can't tell on an
    episode (#870). Real captures: the film (fixtures/2026-12-01-yearless/) and an episode (2026-12-10-quick-check-case/)."""
    def setUp(self):
        self.cases = os.path.join(tempdir(self), 'cases')
        self.check('2026-12-01T004045Z-quick-check', (HEAVENS,))
        [self.id] = caselog.logs(self.cases)

    def film_hypotheses(self):
        q = {'occurrence': 1, 'clue': FILM[0]['clue'], 'text': fact(self.log(), FILM[0]['clue'], 1)}
        self.held('the film was posted with no year, so the search by its year missed it', q)
        self.held('no indexer holds the film', q, refuted=True)

    def film_cause(self, **kw):
        self.film_hypotheses()
        code, out = self.conclude(1, FILM, **kw)
        self.assertEqual(code, 0, out)

    def causes(self):
        return [(c['occurrences'], c['passed_on'], c['result']) for c in self.log()['conclusions']]


class CantTellTest(EmptyLists):
    def test_an_episode_does_not_go_under_the_film_cause_and_opens_the_log_again(self):
        self.film_cause()
        self.assertEqual(self.log()['status'], 'probable')

        summary = self.check('2026-12-10T011439Z-quick-check', (MINUTES,))

        self.assertEqual((self.causes(), self.log()['status']), ([([1], [1], 'probable')], 'open'))
        self.assertEqual(summary['cases'], [{'id': self.id, 'status': 'open', 'occurrences': 2, 'new': False}])
        self.assertIn('Under no cause yet: occurrence 2.', caselog.show(self.cases, self.id))

    def test_case_repeat_says_so_and_a_later_film_still_goes_under_its_cause(self):
        self.film_cause()
        self.assertEqual(case_cmd(self.cases, 'repeat', self.id, repeated(self, MINUTES, '2026-12-11T234427Z-drill-down')),
                         (0, f'{self.id}: occurrence 2 added (repeat); the recipe could not tell on it '
                             "(search-missed-yearless-release answered can't tell, wanted yes): open again\n"))
        self.assertEqual(case_cmd(self.cases, 'repeat', self.id, repeated(self, HEAVENS, '2026-12-01T021320Z-drill-down')),
                         (0, f'{self.id}: occurrence 3 added (repeat); under cause 1, now proved\n'))
        self.assertEqual((self.causes(), self.log()['status']), ([([1, 3], [1, 3], 'proved')], 'open'))

    def test_a_log_from_before_471_is_read_with_its_cause_over_the_occurrences_its_recipe_passed_on(self):
        self.film_cause()
        self.check('2026-12-10T011439Z-quick-check', (MINUTES,))
        d = os.path.join(self.cases, self.id)
        old = caselog.load(d)
        [c] = old.pop('conclusions')
        for k in ('n', 'occurrences', 'entry'):
            c.pop(k)
        put_json(os.path.join(d, caselog.CASE), dict(old, format=1, status='probable', conclusion=c, entry='film-posted-yearless-as-anime'))

        self.assertEqual((self.causes(), self.log()['status']), ([([1], [1], 'probable')], 'open'))

    def test_a_conclusion_with_no_occurrences_named_covers_only_those_its_recipe_passes_on(self):
        self.check('2026-12-10T011439Z-quick-check', (MINUTES,))
        self.film_hypotheses()
        self.assertEqual(self.conclude(1, FILM),
                         (0, f'{self.id}: concluded cause 1: probable (the recipe passed on occurrence 1; not repeated at '
                             'will); occurrence 2 is under no cause yet: still open\n'))
        self.assertEqual((self.causes(), self.log()['status']), ([([1], [1], 'probable')], 'open'))

    def test_a_conclusion_naming_an_occurrence_its_recipe_cannot_tell_on_is_refused(self):
        self.check('2026-12-10T011439Z-quick-check', (MINUTES,))
        self.film_hypotheses()
        before = self.log()
        self.assertEqual(self.conclude(1, FILM, [1, 2]),
                         (1, "refused: the recipe can't tell on occurrence 2: search-missed-yearless-release answered "
                             "can't tell, wanted yes; a cause covers only the occurrences its recipe passes on\n"))
        self.assertEqual(self.log(), before)


def files_of(folder):
    """{file: (its bytes, when it was written)} of a folder and everything under it: what a dry run must leave alone."""
    out = {}
    for root, _, names in os.walk(folder):
        for n in names:
            path = os.path.join(root, n)
            with open(path, 'rb') as f:
                out[os.path.relpath(path, folder)] = (f.read(), os.stat(path).st_mtime_ns)
    return out


WHY = "search-missed-yearless-release answered can't tell, wanted yes"


class JudgeAgainTest(EmptyLists):
    """`case judge`: the failures filed under a cause on a can't tell before #870 come out of it."""
    def setUp(self):
        super().setUp()
        self.film_cause()

    def folder(self, n):
        return caselog.evidence_folder(os.path.join(self.cases, self.id), self.log()['occurrences'][n - 1])

    def filed(self, *plays, under=None):
        """Plays joined, then filed under the log's cause as the rule before #870 did (`under`: the occurrences it has)."""
        for i, p in enumerate(plays):
            self.check(f'2026-12-{10 + i}T011439Z-quick-check', (p,))
        log = self.log()
        log['conclusions'][0]['occurrences'] = under or [o['n'] for o in log['occurrences']]
        caselog.save(os.path.join(self.cases, self.id), dict(log, status='probable'))

    def judge(self, *args):
        return case_cmd(self.cases, 'judge', *args)

    def test_a_dry_run_lists_what_would_change_and_writes_nothing(self):
        self.filed(MINUTES, MINUTES)
        before = files_of(self.cases)
        self.assertEqual(self.judge('--dry-run'),
                         (0, f'{self.id}: would take occurrences 2, 3 out of cause 1 ({WHY}); cause 1 keeps occurrence 1; '
                             'the log would go from probable to open\nDry run: nothing was written.\n'))
        self.assertEqual(files_of(self.cases), before)

    def test_the_failures_come_out_the_log_opens_again_and_its_history_says_so(self):
        self.filed(MINUTES, MINUTES)
        said = f'took occurrences 2, 3 out of cause 1 ({WHY}); cause 1 keeps occurrence 1; the log went from probable to open'
        self.assertEqual(self.judge(), (0, f'{self.id}: {said}\n'))
        log = self.log()
        self.assertEqual((self.causes(), log['status']), ([([1], [1], 'probable')], 'open'))
        [row] = log['history']
        self.assertEqual((row['n'], row['by'], row['what'], row['says']), (1, 'code', 'judged', said))
        shown = caselog.show(self.cases, self.id)
        self.assertIn('## History', shown)
        self.assertIn(said, shown)
        self.assertEqual(caselog.count_open(self.cases), 1)

        before = files_of(os.path.join(self.cases, self.id))['case.json']
        self.assertEqual(self.judge(), (0, 'Nothing to change: the recipe passed on every failure under a cause.\n'))
        self.assertEqual(files_of(os.path.join(self.cases, self.id))['case.json'], before)

    def test_it_judges_from_the_answers_recorded_when_the_evidence_is_archived(self):
        self.filed(MINUTES)
        shutil.rmtree(self.folder(1))
        shutil.rmtree(self.folder(2))
        self.assertEqual(self.judge(self.id)[0], 0)
        self.assertEqual((self.causes(), self.log()['status']), ([([1], [1], 'probable')], 'open'))

    def unrecorded(self, n):
        """The log with no answer of the film recipe's Clue on occurrence `n`."""
        log = self.log()
        log['clue_runs'] = [r for r in log['clue_runs'] if (r['clue'], r['occurrence']) != (FILM[0]['clue'], n)]
        caselog.save(os.path.join(self.cases, self.id), log)

    def test_an_answer_never_recorded_is_asked_of_the_evidence_and_counts_as_no_pass_when_that_is_gone(self):
        self.filed(HEAVENS, HEAVENS)
        self.unrecorded(2)
        self.unrecorded(3)
        shutil.rmtree(self.folder(3))
        code, out = self.judge()
        self.assertEqual(code, 0)
        self.assertIn('took occurrence 3 out of cause 1 (search-missed-yearless-release never ran on it and cannot now: ', out)
        self.assertEqual((self.causes(), self.log()['status']), ([([1, 2], [1, 2], 'probable')], 'open'))

    def test_an_answer_asked_for_is_kept_when_nothing_comes_out_so_it_is_asked_once(self):
        self.filed(HEAVENS)
        self.unrecorded(2)
        log = self.log()
        log['occurrences'][1]['how'] = 'repeat'
        log['conclusions'][0]['passed_on'] = [1]
        caselog.save(os.path.join(self.cases, self.id), log)
        said = "cause 1's recipe passes on occurrence 2, not recorded before; cause 1 {} from probable to proved; the log {} from probable to proved"
        before = files_of(self.cases)
        self.assertEqual(self.judge('--dry-run'), (0, f"{self.id}: {said.format('would go', 'would go')}\nDry run: nothing was written.\n"))
        self.assertEqual(files_of(self.cases), before)
        self.assertEqual(self.judge(), (0, f"{self.id}: {said.format('went', 'went')}\n"))
        self.assertEqual((self.causes(), self.log()['status']), ([([1, 2], [1, 2], 'proved')], 'proved'))
        self.assertEqual(self.log()['history'][0]['says'], said.format('went', 'went'))
        shutil.rmtree(self.folder(2))  # not asked again
        self.assertEqual(self.judge(), (0, 'Nothing to change: the recipe passed on every failure under a cause.\n'))

    def test_a_cause_that_would_keep_none_is_reported_and_its_log_left_while_the_next_is_judged(self):
        self.filed(MINUTES, under=[2])
        other = 'nothing-to-play-indexer-page-zz'
        shutil.copytree(os.path.join(self.cases, self.id), os.path.join(self.cases, other))
        log = caselog.load(os.path.join(self.cases, other))
        log['conclusions'][0]['occurrences'] = [1, 2]
        caselog.save(os.path.join(self.cases, other), dict(log, id=other))
        before = files_of(os.path.join(self.cases, self.id))

        code, out = self.judge()

        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[0], f'{self.id}: left as it is, for the lead to settle: cause 1 would keep no '
                                              f'occurrence (occurrence 2: {WHY})')
        self.assertIn(f'{other}: took occurrence 2 out of cause 1', out)
        self.assertEqual({k: v[0] for k, v in files_of(os.path.join(self.cases, self.id)).items()}, {k: v[0] for k, v in before.items()})

    def test_one_log_named_is_judged_alone_and_a_log_that_cannot_be_read_stops_nothing(self):
        self.filed(MINUTES)
        put_json(os.path.join(self.cases, 'broken', 'case.json'), {'format': 99})
        code, out = self.judge()
        self.assertEqual(code, 0)
        self.assertIn('broken: not judged: ', out)
        self.assertIn(f'{self.id}: took occurrence 2 out', out)
        self.assertEqual(self.judge('broken')[0], 1)
        self.assertEqual(self.judge('no-such-log'), (1, f'refused: no Case log no-such-log under {self.cases}\n'))


OTHER = 'nothing-to-play-indexer-page-690a4354'


class TwoLogs(EmptyLists):
    """Two Case logs of one fingerprint that share one failure, as 1ee0d82c and 690a4354 are (#870). The older: the film,
    under the film cause, and a Drill-down's episode. The other, OTHER: the episode in a check, then that same Drill-down."""
    def setUp(self):
        super().setUp()
        self.film_cause()
        self.drill = repeated(self, MINUTES, '2026-12-11T234427Z-drill-down')
        meta = os.path.join(self.drill, 'evidence.json')
        put_json(meta, dict(br_json(meta), check='2026-12-11T234427Z-drill-down'))
        self.assertEqual(case_cmd(self.cases, 'repeat', self.id, self.drill)[0], 0)
        self.older, mine = self.id, self.cases
        self.cases = mine + '-2'  # as deep as the first, so the evidence paths hold when the log is moved beside it
        _, self.their_check = stored_check(self, name='2026-12-10T011439Z-quick-check', plays=(MINUTES,))
        diagnosis.after_check(self.their_check, os.path.dirname(self.their_check), cases=self.cases, entries=[])
        self.assertEqual(case_cmd(self.cases, 'repeat', self.older, self.drill)[0], 0)
        os.rename(os.path.join(self.cases, self.older), os.path.join(mine, OTHER))
        self.cases, self.id = mine, OTHER
        self.write(OTHER, id=OTHER, opened='2026-12-10T01:15:43.712Z')
        self.write(self.older, opened='2026-12-01T00:42:56.324Z')
        self.no_copy = self.held('no indexer holds the episode', self.quote(1), self.quote(2))
        self.id = self.older

    def write(self, cid, **fields):
        d = os.path.join(self.cases, cid)
        caselog.save(d, dict(caselog.load(d), **fields))

    def quote(self, n):
        return {'occurrence': n, 'clue': 'search-missed-yearless-release',
                'text': 'This Hour Has 22 Minutes S01E04 is not a film: only a film is asked about'}

    def merge(self, *args):
        return case_cmd(self.cases, 'merge', *(args or (OTHER, self.older)))


class MergeTest(TwoLogs):
    def test_two_logs_of_one_fingerprint_become_the_older_one_with_every_failure_once(self):
        theirs = caselog.load(os.path.join(self.cases, OTHER))
        mine = self.log()

        code, out = self.merge()

        self.assertEqual(code, 0, out)
        self.assertEqual(list(caselog.logs(self.cases)), [self.older])
        log = self.log()
        d = os.path.join(self.cases, self.older)
        self.assertEqual([(o['n'], o['check'], o['how']) for o in log['occurrences']], [
            (1, '2026-12-01T004045Z-quick-check', 'check'), (2, '2026-12-11T234427Z-drill-down', 'repeat'),
            (3, '2026-12-10T011439Z-quick-check', 'check')])
        self.assertTrue(os.path.samefile(os.path.dirname(caselog.evidence_folder(d, log['occurrences'][2])),
                                         os.path.join(self.their_check, 'evidence')))
        # only the film is under the film cause, and the log is open
        self.assertEqual((self.causes(), log['status']), ([([1], [1], 'probable')], 'open'))
        # the other log's hypothesis 1 is 3 here; its occurrence 1 is 3, its 2 is 2
        self.assertEqual([h['n'] for h in log['hypotheses']], [1, 2, 3])
        h = log['hypotheses'][2]
        self.assertEqual((h['says'], h['was']), ('no indexer holds the episode', {'log': OTHER, 'n': 1}))
        self.assertEqual([q['occurrence'] for q in h['quotes'] + h['result']['quotes']], [3, 2, 3, 2])
        # each Clue once on each failure, every attempt kept, each list numbered in order
        self.assertEqual(sorted((r['occurrence'], r['clue']) for r in log['clue_runs']),
                         sorted((n, c) for n in (1, 2, 3) for c in clues.CLUES))
        self.assertEqual(len(log['attempts']), len(mine['attempts']) + len(theirs['attempts']))
        self.assertEqual([a['occurrence'] for a in log['attempts']], [1, 2, 3, 2])
        for kind in ('occurrences', 'observations', 'attempts', 'hypotheses'):
            self.assertEqual([r['n'] for r in log[kind]], list(range(1, len(log[kind]) + 1)), kind)
        said = {(o['occurrence'], o['says']) for o in log['observations']}
        self.assertEqual(said, {(o['occurrence'], o['says']) for o in mine['observations']}
                         | {({1: 3, 2: 2}[o['occurrence']], o['says']) for o in theirs['observations']})
        for kind in ('observations', 'hypotheses', 'conclusions'):
            for row in log[kind]:
                for quotes in (row['quotes'], ((row.get('result') if kind == 'hypotheses' else None) or {}).get('quotes')):
                    if quotes:
                        caselog.check_quotes(log, d, quotes, kind)
        [row] = log['history']
        self.assertEqual((row['what'], row['log']), ('merged', OTHER))
        self.assertIn('occurrence 1 is now 3, 2 is now 2', row['says'])
        self.assertIn('hypothesis 1 is now 3', row['says'])
        self.assertIn(f'{self.older}: ', out)
        self.assertIn(row['says'], out)
        # the other id leads to the log kept, and takes no write
        shown = caselog.show(self.cases, OTHER)
        self.assertTrue(shown.startswith(f'{OTHER} was merged into {self.older} on '), shown[:200])
        self.assertIn(f'# Case log {self.older}', shown)
        with open(os.path.join(self.cases, OTHER, 'CASE.md')) as f:
            self.assertIn(f'merged into `{self.older}`', f.read())
        code, out = case_cmd(self.cases, 'run', OTHER, 'unscramble-read-error')
        self.assertEqual(code, 1)
        self.assertIn(f'refused: {OTHER} was merged into {self.older} on ', out)
        self.assertEqual(br_json(self.cases, OTHER, 'case-before-merge.json'), theirs)  # the log as it was


    def test_every_kind_of_row_the_other_log_has_comes_along(self):
        self.id = OTHER
        self.ok({'write': 'observation', 'says': 'the agent saw it twice', 'quotes': [self.quote(2), self.quote(1)]})
        self.ok({'write': 'research', 'question': 'is it posted?', 'source': 'the forum', 'found': 'no', 'used': True})
        self.ok({'write': 'ticket', 'ref': '#868', 'fact': 'the search it asked'})
        self.ok({'write': 'ask', 'kind': 'login', 'what': 'the forum'})
        log = self.log()
        seen_differently = next(r for r in log['clue_runs'] if (r['clue'], r['occurrence']) == ('unscramble-read-error', 2))
        seen_differently['facts'] = ['the same answer, seen another way']
        self.write(OTHER, clue_runs=log['clue_runs'],
                   history=[{'what': 'judged', 'says': 'took occurrence 1 out', 'n': 1, 'by': 'code', 't': '2026-12-11T00:00:00.000Z'}])
        self.id = self.older
        self.ok({'write': 'ticket', 'ref': '#1', 'fact': 'one of its own'})

        code, out = self.merge()

        self.assertEqual(code, 0, out)
        log, was = self.log(), {'log': OTHER, 'n': 1}

        def told(kind, *fields):
            return [[row.get(f) for f in ('n', *fields, 'was')] for row in log[kind]]
        self.assertEqual(told('research', 'question', 'source', 'found', 'used'), [[1, 'is it posted?', 'the forum', 'no', True, was]])
        self.assertEqual(told('tickets', 'ref', 'fact'), [[1, '#1', 'one of its own', None], [2, '#868', 'the search it asked', was]])
        self.assertEqual(told('asks', 'kind', 'what'), [[1, 'login', 'the forum', was]])
        self.assertEqual([h[1:] for h in told('history', 'what')][0], ['judged', was])
        self.assertEqual([(o['says'], [q['occurrence'] for q in o['quotes']]) for o in log['observations'] if o['by'] == 'agent'],
                         [('the agent saw it twice', [2, 3])])
        self.assertIn(['the same answer, seen another way'],
                      [r['facts'] for r in log['clue_runs'] if (r['clue'], r['occurrence']) == ('unscramble-read-error', 2)])

    def waits_for(self, cid):
        """A merge started while a check joins one of the two logs, or an agent works it, takes what that wrote."""
        d, said = os.path.join(self.cases, cid), []
        t = threading.Thread(target=lambda: said.append(merge_said(self.cases, OTHER, self.older)), daemon=True)
        with caselog.locked(d):
            log = caselog.load(d)
            t.start()
            t.join(0.5)
            self.assertTrue(t.is_alive(), 'the merge did not wait')
            caselog.save(d, dict(log, research=[{'n': 1, 'question': 'q', 'source': 's', 'found': cid, 'used': False,
                                                 'by': 'agent', 't': log['opened']}]))
        t.join(30)
        self.assertEqual([s[:7] for s in said], ['merged '])
        self.assertEqual([r['found'] for r in self.log()['research']], [cid])

    def test_it_waits_for_a_writer_of_the_log_kept(self):
        self.waits_for(self.older)

    def test_it_waits_for_a_writer_of_the_other_log(self):
        self.waits_for(OTHER)


def br_json(*path):
    with open(os.path.join(*path)) as f:
        return json.load(f)


class MergeRefusedTest(TwoLogs):
    def test_a_dry_run_says_what_it_would_do_and_writes_nothing(self):
        before = files_of(self.cases)
        code, out = self.merge(self.older, OTHER, '--dry-run')  # the older stays, whichever is named first
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith(f'{self.older}: would hold both: {OTHER} merged into this log: occurrence 1 is now 3'), out)
        self.assertTrue(out.endswith('Dry run: nothing was written.\n'), out)
        self.assertEqual(files_of(self.cases), before)

    def refused(self, why, *args):
        before = {k: v[0] for k, v in files_of(self.cases).items()}
        for more in ((), ('--dry-run',)):
            code, out = self.merge(*(args or (OTHER, self.older)), *more)
            self.assertEqual((code, out[:len(why) + 9]), (1, f'refused: {why}'))
        self.assertEqual({k: v[0] for k, v in files_of(self.cases).items()}, before)
        return out

    def test_two_fingerprints_are_not_merged(self):
        log = caselog.load(os.path.join(self.cases, OTHER))
        self.write(OTHER, fingerprint=log['fingerprint'] + ' and more')
        self.refused('their fingerprints differ, so they are two failures: `')

    def test_a_log_is_not_merged_into_itself_and_waits_for_no_lock_of_its_own(self):
        self.refused(f'{OTHER} and {OTHER}/ are one Case log: name two', OTHER, OTHER + '/')
        self.refused(f'no Case log nope under {self.cases}', OTHER, 'nope')

    def test_a_quote_its_evidence_no_longer_holds_stops_the_merge_before_anything_is_written(self):
        log = caselog.load(os.path.join(self.cases, OTHER))
        log['hypotheses'][0]['quotes'][0]['text'] = 'a line no evidence of it holds'
        caselog.save(os.path.join(self.cases, OTHER), log)
        self.refused(f'1 row would quote what the evidence does not hold: hypothesis 3 (hypothesis 1 of {OTHER}): quote 1 is '
                     'not in what Clue search-missed-yearless-release said on occurrence 3: "a line no evidence of it holds"')

    def test_a_quote_of_a_result_is_checked_too(self):
        log = caselog.load(os.path.join(self.cases, OTHER))
        log['hypotheses'][0]['result']['quotes'][1]['text'] = 'a line no evidence of it holds'
        caselog.save(os.path.join(self.cases, OTHER), log)
        self.refused(f'1 row would quote what the evidence does not hold: hypothesis 3 (hypothesis 1 of {OTHER}): quote 2 ')

    def test_a_cause_that_would_keep_no_failure_stops_the_merge(self):
        log = self.log()
        log['conclusions'][0]['occurrences'] = [2]  # only the episode, on a can't tell
        caselog.save(os.path.join(self.cases, self.older), log)
        self.refused(f'{self.older}: cause 1 would keep no occurrence (occurrence 2: {WHY}): settle that first')

    def test_logs_already_merged_are_not_merged_again(self):
        self.assertEqual(self.merge()[0], 0)
        self.refused(f'{OTHER} was merged into {self.older} on ')


class MergeStoppedHalfwayTest(TwoLogs):
    """A merge stopped between two of its writes loses nothing, and the same command finishes it."""
    def stopped(self, at):
        """The merge with caselog's `at` failing: the writes before it are done, it and the ones after are not."""
        with mock.patch.object(caselog, at, side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.merge()

    def whole(self):
        """The log kept, less when the merge was."""
        log = self.log()
        return dict(log, history=[{k: v for k, v in h.items() if k != 't'} for h in log['history']])

    def merged_at_once(self):
        shutil.copytree(self.cases, self.cases + '-3')
        self.assertEqual(case_cmd(self.cases + '-3', 'merge', OTHER, self.older)[0], 0)
        cases, self.cases = self.cases, self.cases + '-3'
        self.addCleanup(shutil.rmtree, self.cases)
        whole, self.cases = self.whole(), cases
        return whole

    def test_stopped_before_the_kept_log_is_written(self):
        whole, theirs = self.merged_at_once(), caselog.load(os.path.join(self.cases, OTHER))
        self.stopped('save')
        self.assertEqual(set(caselog.logs(self.cases)), {OTHER, self.older})  # its failures are in no other log yet
        self.assertEqual(br_json(self.cases, OTHER, 'case.json'), theirs)
        for args in (('run', OTHER, 'unscramble-read-error'), ('repeat', OTHER, self.drill)):
            code, out = case_cmd(self.cases, *args)  # what is written now would be missed: refused, with what to do
            self.assertEqual((code, out), (1, f"refused: {OTHER} was merged into {self.older} on {br_json(self.cases, OTHER, 'merged.json')['t'][:10]} "
                                              'and the merge stopped halfway: run `case merge` on the two again\n'))
        self.assertIn(OTHER + ': not judged: ', case_cmd(self.cases, 'judge')[1])
        self.assertEqual(caselog.refingerprint(self.cases, rules_v2()), [self.older])  # a check goes on
        self.write(self.older, fingerprint=theirs['fingerprint'], rules=theirs['rules'], earlier=[])
        self.assertEqual(self.merge()[0], 0)
        self.assertEqual(self.whole(), whole)
        self.assertEqual(list(caselog.logs(self.cases)), [self.older])

    def test_stopped_before_the_other_log_is_put_away(self):
        whole, theirs = self.merged_at_once(), caselog.load(os.path.join(self.cases, OTHER))
        self.stopped('_put_away')
        self.assertEqual(list(caselog.logs(self.cases)), [self.older])  # no failure is counted twice
        self.assertEqual(self.whole(), whole)
        before = files_of(self.cases)
        self.assertEqual(self.merge('--dry-run', OTHER, self.older),
                         (0, f'{self.older}: holds {OTHER} already; the merge that stopped halfway would be finished\n'
                             'Dry run: nothing was written.\n'))
        self.assertEqual(files_of(self.cases), before)
        self.assertEqual(self.merge(), (0, f'{self.older}: holds {OTHER} already; the merge that stopped halfway is finished\n'))
        self.assertEqual(self.whole(), whole)
        self.assertEqual(br_json(self.cases, OTHER, 'case-before-merge.json'), theirs)
        self.assertEqual(self.merge()[0], 1)

    def files(self):
        return {k: v[0] for k, v in files_of(self.cases).items() if not k.endswith('.lock')}

    def test_stopped_at_any_write_and_run_again_it_ends_in_the_same_files(self):
        """The merge dies at each point where it opens a file to write, has emptied one, or moves one into place."""
        cases, real_open, real_replace = self.cases, open, os.replace

        class Died(BaseException):
            pass

        def dies_at(k):
            """Patches that count those points and stop the merge at the k-th."""
            seen = []

            def point():
                seen.append(1)
                if len(seen) == k:
                    raise Died

            def opened(path, mode='r', **kw):
                if 'w' not in mode or path.endswith('.lock'):
                    return real_open(path, mode, **kw)
                point()
                f = real_open(path, mode, **kw)
                try:
                    point()
                except Died:
                    f.close()
                    raise
                return f

            def replaced(a, b):
                point()
                real_replace(a, b)
                point()
            return mock.patch.object(caselog, 'open', opened, create=True), mock.patch.object(caselog.os, 'replace', replaced)

        ends, k, died = [], 0, True
        with mock.patch.object(caselog, '_now', return_value='2026-12-12T00:00:00.000Z'):
            while died:
                k += 1
                self.cases = f'{cases}-stopped-{k}'
                shutil.copytree(cases, self.cases)
                self.addCleanup(shutil.rmtree, self.cases)
                opening, replacing = dies_at(k)
                try:
                    with opening, replacing:
                        self.assertEqual(self.merge()[0], 0)
                    died = False
                except Died:
                    code, out = self.merge()
                    if code:  # it died after its last write
                        self.assertIn(f'refused: {OTHER} was merged into {self.older} on ', out)
                ends.append(self.files())
        self.assertGreater(len(ends), 10)
        for k, files in enumerate(ends[:-1], 1):
            for name in sorted(files | ends[-1]):
                self.assertEqual(files.get(name), ends[-1].get(name), f'{name} after a stop at point {k}')

    def test_a_log_another_merge_stopped_halfway_goes_into_is_not_merged_away(self):
        """Its other log would lead to one that is gone, its failures in neither."""
        third = 'nothing-to-play-indexer-page-cccccccc'
        shutil.copytree(os.path.join(self.cases, OTHER), os.path.join(self.cases, third))
        self.write(third, id=third, opened='2026-12-11T00:00:00.000Z')
        with mock.patch.object(caselog, 'save', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.merge(third, OTHER)
        before = self.files()
        for more in ((), ('--dry-run',)):
            self.assertEqual(self.merge(OTHER, self.older, *more),
                             (1, f'refused: the merge of {third} into {OTHER} stopped halfway: run `case merge {third} {OTHER}` first\n'))
        self.assertEqual(self.files(), before)
        self.assertEqual(self.merge(third, OTHER)[0], 0)
        self.assertEqual(self.merge()[0], 0)
        self.assertEqual(list(caselog.logs(self.cases)), [self.older])

    def test_two_merges_at_once_do_not_wait_for_each_other(self):
        said = []
        ts = [threading.Thread(target=lambda a=a: said.append(merge_said(self.cases, *a)), daemon=True)
              for a in ((OTHER, self.older), (self.older, OTHER)) * 4]
        for t in ts:
            t.start()
        for t in ts:
            t.join(30)
        self.assertFalse(any(t.is_alive() for t in ts), 'two merges wait for each other')
        self.assertEqual(sorted(s[:7] for s in said), ['merged '] + ['refused'] * 7)
        self.assertEqual(len(self.log()['occurrences']), 3)


def merge_said(cases, a, b):
    try:
        return 'merged ' + caselog.merge(cases, a, b)
    except caselog.Refused as e:
        return f'refused: {e}'


class SeenInBothTest(TwoLogs):
    """A Drill-down's failure that opened one log is its first sighting (a check's), and a repeat in the log that knew it."""
    def how(self, cid, n, how, under=False):
        log = caselog.load(os.path.join(self.cases, cid))
        log['occurrences'][n - 1]['how'] = how
        if under:  # under a cause whose recipe passes on it
            log['conclusions'][0].update(occurrences=[1, 2], passed_on=[1, 2])
            for r in log['clue_runs']:
                if r['clue'] == 'search-missed-yearless-release':
                    r['answer'] = 'yes'
        caselog.save(os.path.join(self.cases, cid), log)

    def test_it_is_a_repeat_in_the_log_that_holds_both(self):
        self.how(self.older, 2, 'check')
        code, out = self.merge()
        self.assertEqual((code, self.log()['occurrences'][1]['how']), (0, 'repeat'))
        self.assertIn("occurrence 2 was a check's in one log and a repeat in the other: kept as a repeat", out)

    def test_it_stays_what_its_cause_was_proved_by(self):
        self.how(self.older, 2, 'check', under=True)
        self.how(self.older, 1, 'repeat')
        for r in (log := caselog.load(os.path.join(self.cases, OTHER)))['clue_runs']:
            if r['clue'] == 'search-missed-yearless-release' and r['occurrence'] == 2:
                r['answer'] = 'yes'
        caselog.save(os.path.join(self.cases, OTHER), log)
        code, out = self.merge()
        self.assertEqual((code, self.log()['occurrences'][1]['how']), (0, 'check'), out)
        self.assertIn('kept as a check', out)


class OneFailureOrTwoTest(TwoLogs):
    def test_another_release_failing_in_the_same_play_is_another_failure(self):
        log = caselog.load(os.path.join(self.cases, OTHER))
        log['occurrences'][1]['release'] = 'Another.Release'
        caselog.save(os.path.join(self.cases, OTHER), log)
        self.assertEqual(self.merge()[0], 0)
        self.assertEqual([o['release'] for o in self.log()['occurrences']], [None, None, None, 'Another.Release'])

    def test_a_log_of_older_masking_rules_is_fingerprinted_again_before_the_two_are_compared(self):
        mine = self.log()
        self.write(OTHER, fingerprint='as older rules wrote it', rules=mine['rules'] - 1)
        self.assertEqual(self.merge()[0], 0)
        log = self.log()
        self.assertEqual(log['fingerprint'], mine['fingerprint'])
        self.assertIn({'rules': mine['rules'] - 1, 'fingerprint': 'as older rules wrote it'}, log['earlier'])


class AfterAMergeTest(TwoLogs):
    def test_the_same_failure_later_joins_the_log_kept_even_under_the_other_logs_id(self):
        self.assertEqual(self.merge()[0], 0)
        summary = self.check('2026-12-12T060000Z-quick-check', (MINUTES,))
        self.assertEqual(summary['cases'], [{'id': self.older, 'status': 'open', 'occurrences': 4, 'new': False}])
        self.assertEqual(summary['open_cases'], 1)

        self.write(self.older, fingerprint='one no failure has')  # so the next is looked for under its own fingerprint's id
        with mock.patch.object(caselog, 'case_id', return_value=OTHER):
            summary = self.check('2026-12-13T060000Z-quick-check', (MINUTES,))
        self.assertEqual(summary['cases'], [{'id': self.older, 'status': 'open', 'occurrences': 5, 'new': False}])
        self.assertFalse(os.path.exists(os.path.join(self.cases, OTHER, 'case.json')))

    def test_the_log_kept_shows_where_each_row_of_the_other_was(self):
        self.assertEqual(self.merge()[0], 0)
        shown = caselog.show(self.cases, self.older)
        self.assertIn(f'Merged into this log: `{OTHER}`', shown)
        self.assertIn(f'*Now:* holds (no indexer holds the episode) [was 1 of {OTHER}]', shown)
        self.assertIn('## History', shown)

    def test_a_result_written_after_the_merge_uses_the_new_numbers_and_is_not_marked_as_the_old_ones(self):
        self.id = OTHER
        self.ok({'write': 'hypothesis', 'says': 'occurrence 1 was posted late', 'refuted_if': 'occurrence 1 says no',
                 'quotes': [self.quote(1)]})
        self.id = self.older
        self.assertEqual(self.merge()[0], 0)
        self.ok({'write': 'result', 'hypothesis': 4, 'now': 'refuted', 'says': 'the Clue says no on occurrence 3',
                 'quotes': [self.quote(3)]})
        self.assertIn(f'4. (agent) occurrence 1 was posted late *Refuted if:* occurrence 1 says no [was 2 of {OTHER}] '
                      '*Now:* refuted (the Clue says no on occurrence 3)\n', caselog.show(self.cases, self.older))

    def test_after_a_merge_of_a_merge_the_log_kept_has_every_older_logs_numbers_as_its_own(self):
        third, oldest = 'nothing-to-play-indexer-page-cccccccc', 'nothing-to-play-indexer-page-aaaaaaaa'
        for cid, like, opened in ((third, OTHER, '2026-12-11T00:00:00.000Z'), (oldest, self.older, '2026-11-01T00:00:00.000Z')):
            shutil.copytree(os.path.join(self.cases, like), os.path.join(self.cases, cid))
            log = caselog.load(os.path.join(self.cases, cid))
            log['occurrences'][0]['release'] = f'A.Release.Of.{cid[-4:]}'  # so it is a failure of its own
            self.write(cid, id=cid, opened=opened, occurrences=log['occurrences'], conclusions=[])
        self.assertEqual(self.merge(third, OTHER)[0], 0)
        self.assertIn('occurrence 1 is now 3, 2 is now 2', caselog.load(os.path.join(self.cases, OTHER))['history'][0]['says'])

        code, out = self.merge()

        self.assertEqual(code, 0, out)
        now = f'{third}, merged into {OTHER} before: occurrence 1 is now 4, 2 is now 2; hypothesis 1 is now 4'
        self.assertIn(now, out)
        shown = caselog.show(self.cases, self.older)
        self.assertIn(now, shown)
        self.assertIn(f'4. (agent) no indexer holds the episode *Refuted if:* its recipe says no on its occurrences [was 1 of {third}] '
                      f'*Now:* holds (no indexer holds the episode) [was 1 of {third}]\n', shown)
        self.assertRegex(shown, rf'1\. \S+: merged, told in the numbers of `{OTHER}`: {third} merged into this log: occurrence 1 is now 3')
        self.assertEqual(self.merge(self.older, oldest)[0], 0)
        shown = caselog.show(self.cases, oldest)
        self.assertIn(f'{OTHER}, merged into {self.older} before: occurrence 1 is now 4, 2 is now 2, 3 is now 5; ', shown)
        self.assertIn(f'{third}, merged into {self.older} before: occurrence 1 is now 5, 2 is now 2; ', shown)


class TwoAnswersTest(TwoLogs):
    """The two logs got different answers of one Clue on the failure both hold."""
    def setUp(self):
        super().setUp()
        self.answer('yes')

    def answer(self, answer, cid=OTHER, n=2):
        log = caselog.load(os.path.join(self.cases, cid))
        [r] = [r for r in log['clue_runs'] if (r['clue'], r['occurrence']) == ('search-missed-yearless-release', n)]
        r.update(answer=answer)
        caselog.save(os.path.join(self.cases, cid), log)

    def test_both_stay_to_be_seen_and_neither_counts(self):
        code, out = self.merge()
        self.assertEqual(code, 0)
        two = "search-missed-yearless-release has two answers on occurrence 2 (can't tell and yes): neither counts"
        self.assertIn(two, out)
        self.assertEqual([(r['answer'], (r.get('was') or {}).get('log')) for r in self.log()['clue_runs']
                          if (r['clue'], r['occurrence']) == ('search-missed-yearless-release', 2)],
                         [("can't tell", None), ('yes', OTHER)])
        self.assertEqual(self.causes(), [([1], [1], 'probable')])  # not under the film cause for the other log's yes
        shown = caselog.show(self.cases, self.older)
        self.assertEqual(shown.count('(**two answers on this occurrence: neither counts**)'), 2)
        self.assertIn(two, shown)
        self.assertEqual(case_cmd(self.cases, 'run', self.older, 'search-missed-yearless-release', '--occurrence', '2'),
                         (0, "occurrence 2: search-missed-yearless-release: already run (can't tell and yes), not run again\n"))

    def test_a_failure_under_a_cause_comes_out_of_it_when_the_other_log_had_another_answer(self):
        self.answer('yes', self.older, 2)
        log = self.log()
        log['conclusions'][0].update(occurrences=[1, 2], passed_on=[1, 2])
        caselog.save(os.path.join(self.cases, self.older), log)
        self.answer('no')
        self.assertEqual(self.merge()[0], 0)
        self.assertEqual((self.causes(), self.log()['status']), ([([1], [1], 'probable')], 'open'))
        self.assertIn('took occurrence 2 out of cause 1 (search-missed-yearless-release answered yes and no, wanted yes)',
                      self.log()['history'][0]['says'])


EPISODE = [{'clue': 'an-episode', 'answer': 'yes'}]


class CausesOfBothTest(TwoLogs):
    """Both logs hold causes; a stand-in Clue tells an episode from a film."""
    def setUp(self):
        clues.CLUES['an-episode'] = clues.Clue('an-episode', 'An episode?', lambda ev, failure: (
            clues.NO if ev.title_type == 'movie' else clues.YES, [f"{ev.meta['label']} is a {ev.title_type}"]))
        self.addCleanup(clues.CLUES.pop, 'an-episode')
        super().setUp()

    def episode_cause(self, cid, *quotes, **kw):
        self.id = cid
        n = len(self.log()['hypotheses'])
        if not quotes:
            n, quotes = n + 1, [self.quote(2)]
            self.held('no indexer holds the episode', *quotes)
        if len(self.log()['hypotheses']) < 2:
            self.held('the episode was posted with no year', *quotes, refuted=True)
        code, out = self.conclude(n, EPISODE, **kw)
        self.assertEqual(code, 0, out)
        self.id = self.older

    def test_the_other_logs_cause_comes_with_its_failures_under_the_next_number(self):
        self.episode_cause(OTHER, self.quote(1))
        code, out = self.merge()
        self.assertEqual(code, 0, out)
        self.assertIn('cause 1 is now 2', out)
        log = self.log()
        self.assertEqual([(c['n'], c['hypothesis'], c['occurrences'], c['passed_on'], c['result']) for c in log['conclusions']],
                         [(1, 1, [1], [1], 'probable'), (2, 3, [2, 3], [2, 3], 'proved')])
        self.assertEqual([q['occurrence'] for q in log['conclusions'][1]['quotes']], [3, 2])
        self.assertEqual(log['status'], 'probable')
        self.assertIn(f'the cause of hypothesis 1 [was 1 of {OTHER}]', caselog.show(self.cases, self.older))

    def test_a_casebook_entry_written_after_a_merge_marks_the_old_logs_numbers_and_names_the_old_log(self):
        self.book = casebook_copy(self)
        self.id = OTHER
        for says in ('occurrence 1 was posted late', 'occurrences 1 and 2 were never posted'):
            self.held(says, self.quote(1), refuted=says.startswith('occurrence 1 '))
        self.ok({'write': 'hypothesis', 'says': 'hypothesis 2 holds for occurrence 1', 'refuted_if': 'not', 'quotes': [self.quote(1)]})
        code, out = self.conclude(1, EPISODE, title='x', saw='x', cause='x')
        self.assertIn('still open', out)  # so the result is written after the merge
        self.id = self.older
        self.assertEqual(self.merge()[0], 0)
        self.ok({'write': 'result', 'hypothesis': 6, 'now': 'refuted', 'says': 'no on occurrence 3', 'quotes': [self.quote(3)]})
        code, out = self.conclude(3, EPISODE)
        self.assertEqual(code, 0, out)
        code, out = self.entry('an-episode-not-posted', '--cause', '2')
        self.assertEqual(code, 0, out)

        _, sections = casebook.read_entry(os.path.join(self.book, 'an-episode-not-posted.md'))
        old = f'[numbers as in Case log `{OTHER}`]'
        self.assertEqual(sections['Ruled out'].splitlines(), [
            f'- occurrence 1 was posted late {old}: refuted (occurrence 1 was posted late {old}; Case log `{self.older}`, hypothesis 4).',
            f'- hypothesis 2 holds for occurrence 1 {old}: refuted (no on occurrence 3; Case log `{self.older}`, hypothesis 6).'])
        self.assertNotIn(old, sections['Cause'])  # written after the merge
        self.assertIn(f'Written up from Case log `{OTHER}` too, merged into that one: the History of `{self.older}` has its '
                      'numbers and the new ones.', sections['How it was proved'])
        self.assertEqual(casebook.problems(self.book), [])

    def test_a_ticket_filed_by_hand_that_names_only_the_old_log_is_found(self):
        """No second ticket is filed for the cause, though the entry is written up from the log kept."""
        self.book = casebook_copy(self)
        self.episode_cause(OTHER, self.quote(1))
        self.assertEqual(self.merge()[0], 0)
        self.assertEqual(self.entry('an-episode-not-posted', '--cause', '2')[0], 0)
        tracker = FakeTracker()
        tracker.texts['#868'] = f'Found on Case log `{OTHER}`.'
        _, run_dir = stored_check(self, name='2026-12-13T060000Z-quick-check', plays=(MINUTES,))
        summary = diagnosis.after_check(run_dir, os.path.dirname(run_dir), book=self.book, tracker=tracker, cases=self.cases)
        [fix] = [f for f in summary['fixes'] if f['entry'] == 'an-episode-not-posted']
        self.assertEqual((tracker.filed, fix['ticket']['twin']), ([], {'ref': '#868', 'name': OTHER}))

    def test_the_entry_of_a_cause_concluded_before_the_merge_marks_its_words(self):
        self.book = casebook_copy(self)
        self.episode_cause(OTHER, self.quote(1), title='Occurrence 1 was never posted', saw='Nothing on occurrence 1.',
                           cause='Hypothesis 1: nobody posted occurrence 1')
        self.assertEqual(self.merge()[0], 0)
        self.assertEqual(self.entry('an-episode-not-posted', '--cause', '2')[0], 0)
        fields, sections = casebook.read_entry(os.path.join(self.book, 'an-episode-not-posted.md'))
        old = f'[numbers as in Case log `{OTHER}`]'
        self.assertEqual((fields['title'], sections['What the viewer saw'], sections['Cause']), (
            f'Occurrence 1 was never posted {old}', f'Nothing on occurrence 1. {old}', f'Hypothesis 1: nobody posted occurrence 1 {old}'))
        self.assertEqual(self.entry('a-film-posted-yearless', '--cause', '1')[0], 0)
        _, sections = casebook.read_entry(os.path.join(self.book, 'a-film-posted-yearless.md'))
        self.assertIn(f'Occurrence 1 was never posted {old} (occurrences 2, 3, Casebook entry', sections['How it was proved'])

    def test_a_cause_comes_with_the_entry_it_is_written_up_as(self):
        """Else it would be asked to be written up again, and its failures would count as not solved."""
        self.episode_cause(OTHER, self.quote(1))
        log = caselog.load(os.path.join(self.cases, OTHER))
        log['conclusions'][0]['entry'] = 'an-episode-not-posted'
        caselog.save(os.path.join(self.cases, OTHER), log)
        self.assertEqual(self.merge()[0], 0)
        self.assertEqual(self.entry_refused('2'), 'refused: cause 2 is written up already (Casebook entry an-episode-not-posted)\n')
        self.assertEqual(set(caselog.solved(self.cases, {'an-episode-not-posted'}).values()), {'an-episode-not-posted'})
        self.assertEqual(len(caselog.solved(self.cases, {'an-episode-not-posted'})), 2)

    def entry_refused(self, cause):
        self.book = casebook_copy(self)
        code, out = self.entry('once-more', '--cause', cause)
        self.assertEqual(code, 1)
        return out

    def test_a_quote_of_a_cause_its_evidence_no_longer_holds_stops_the_merge(self):
        self.episode_cause(OTHER, self.quote(1))
        log = caselog.load(os.path.join(self.cases, OTHER))
        log['conclusions'][0]['quotes'][0]['text'] = 'a line no evidence of it holds'
        caselog.save(os.path.join(self.cases, OTHER), log)
        code, out = self.merge()
        self.assertEqual(code, 1)
        self.assertIn(f'1 row would quote what the evidence does not hold: cause 2 (cause 1 of {OTHER}): quote 1 ', out)
        self.assertIn(f'(the numbers are those the one log would have; of {OTHER}, occurrence 1 is now 3, 2 is now 2 ', out)

    def test_a_failure_of_the_other_log_goes_under_the_only_cause_whose_recipe_passes_on_it(self):
        self.episode_cause(self.older, occurrences=[2])
        code, out = self.merge()
        self.assertEqual(code, 0, out)
        self.assertIn('occurrence 3 goes under cause 2, whose recipe passes on it', out)
        self.assertEqual((self.causes(), self.log()['status']),
                         ([([1], [1], 'probable'), ([2, 3], [2, 3], 'proved')], 'probable'))

    def test_a_cause_both_logs_proved_for_the_same_failures_stops_the_merge(self):
        """Its recipe, held by two causes of the one log, would tell neither's failures from the other's."""
        self.episode_cause(self.older, occurrences=[2])
        self.episode_cause(OTHER, self.quote(1))
        before = {k: v[0] for k, v in files_of(self.cases).items()}
        both = 'the recipes of causes 2 and 3 both pass on it'
        self.assertEqual(self.merge(), (1, f'refused: cause 2 would keep no occurrence (occurrence 2: {both}); cause 3 would keep '
                                           f'no occurrence (occurrences 2, 3: {both}): settle that first (the numbers are those '
                                           f'the one log would have; of {OTHER}, occurrence 1 is now 3, 2 is now 2 (occurrence 2 '
                                           'was in both logs); hypotheses 1 to 2 are now 4 to 5; cause 1 is now 3)\n'))
        self.assertEqual({k: v[0] for k, v in files_of(self.cases).items()}, before)

    def both_orders(self):
        """The log a merge leaves, and the one it leaves when `case judge` ran first; less the history and the times."""
        out, cases = [], self.cases
        for first in (False, True):
            self.cases = f'{cases}-{first}'
            shutil.copytree(cases, self.cases)
            self.addCleanup(shutil.rmtree, self.cases)
            if first:
                self.assertEqual(case_cmd(self.cases, 'judge')[0], 0)
            code, said = self.merge()
            self.assertEqual(code, 0, said)
            log = self.log()
            self.assertIn('Nothing to change', case_cmd(self.cases, 'judge')[1])
            log.pop('history')
            log['clue_runs'] = sorted(({k: v for k, v in r.items() if k != 't'} for r in log['clue_runs']), key=json.dumps)
            out.append(log)
        self.cases = cases
        return out

    def filed_before_870(self):
        """The shared failure, first seen by the older log (a check's there), filed under its film cause on a can't tell."""
        log = self.log()
        log['occurrences'][1]['how'] = 'check'
        log['conclusions'][0]['occurrences'] = [1, 2]
        caselog.save(os.path.join(self.cases, self.older), dict(log, status='probable'))

    def test_a_merge_gives_the_same_log_whether_or_not_it_was_judged_first(self):
        self.episode_cause(OTHER, self.quote(1))
        self.filed_before_870()
        at_once, judged = self.both_orders()
        self.assertEqual(at_once, judged)
        self.assertEqual(at_once['occurrences'][1]['how'], 'repeat')  # what proved the cause it is under
        self.assertEqual([(c['occurrences'], c['result']) for c in at_once['conclusions']], [([1], 'probable'), ([2, 3], 'proved')])

    def test_an_answer_judging_asks_for_is_the_same_in_either_order(self):
        self.filed_before_870()
        log = self.log()
        log['clue_runs'] = [r for r in log['clue_runs'] if (r['clue'], r['occurrence']) != (FILM[0]['clue'], 2)]
        caselog.save(os.path.join(self.cases, self.older), log)
        at_once, judged = self.both_orders()
        self.assertEqual(at_once, judged)

    def test_no_cause_stays_proved_by_a_failure_that_came_out_of_it(self):
        """Two different answers on the shared failure take it out of the older log's cause, and the other log's cause
        keeps it as it knew it: the repeat that proved it."""
        self.episode_cause(OTHER, self.quote(1))
        self.filed_before_870()
        log = self.log()
        for r in log['clue_runs']:  # the older log's film recipe passed on it, the other log's answer differs
            if (r['clue'], r['occurrence']) == (FILM[0]['clue'], 2):
                r['answer'] = 'yes'
        log['conclusions'][0]['passed_on'] = [1, 2]
        caselog.save(os.path.join(self.cases, self.older), log)
        code, out = self.merge()
        self.assertEqual(code, 0, out)
        log = self.log()
        self.assertEqual(log['occurrences'][1]['how'], 'repeat')
        self.assertEqual(self.causes(), [([1], [1], 'probable'), ([2, 3], [2, 3], 'proved')])

    def test_a_failure_two_causes_recipes_pass_on_is_under_neither_and_the_log_is_open(self):
        """As a new one is. Both logs hold it under a cause of their own, the older proved by it; each cause keeps the
        failure only its own recipe passes on."""
        def seen_in(*checks):
            return lambda ev, failure: (clues.YES if ev.meta['check'] in checks else clues.NO, [f"it was {ev.meta['check']}"])
        early, late = '2026-12-05T011439Z-quick-check', '2026-12-10T011439Z-quick-check'
        for name, check in (('seen-early', early), ('seen-late', late)):
            clues.CLUES[name] = clues.Clue(name, name, seen_in(check, '2026-12-11T234427Z-drill-down'))
            self.addCleanup(clues.CLUES.pop, name)
        _, run_dir = stored_check(self, name=early, plays=(MINUTES,))
        for folder, check in ((self.their_check, late), (run_dir, early)):
            [play] = os.listdir(os.path.join(folder, 'evidence'))
            meta = os.path.join(folder, 'evidence', play, 'evidence.json')
            put_json(meta, dict(br_json(meta), check=check))
        os.rename(os.path.join(self.cases, OTHER), self.cases + '-aside')  # so the check joins the older log
        diagnosis.after_check(run_dir, os.path.dirname(run_dir), cases=self.cases, entries=[])
        os.rename(self.cases + '-aside', os.path.join(self.cases, OTHER))
        self.assertEqual(len(self.log()['occurrences']), 3)
        self.held('it was posted late', self.quote(2))
        code, out = self.conclude(3, [{'clue': 'seen-early', 'answer': 'yes'}], occurrences=[2, 3])
        self.assertEqual((code, self.causes()[1]), (0, ([2, 3], [2, 3], 'proved')), out)
        self.id = OTHER
        self.held('the episode was posted with no year', self.quote(1), refuted=True)
        code, out = self.conclude(1, [{'clue': 'seen-late', 'answer': 'yes'}])
        self.assertEqual((code, self.causes()), (0, [([1, 2], [1, 2], 'proved')]), out)
        self.id = self.older

        code, out = self.merge()

        self.assertEqual(code, 0, out)
        self.assertEqual((self.causes(), self.log()['status']),
                         ([([1], [1], 'probable'), ([3], [3], 'probable'), ([4], [4], 'probable')], 'open'))
        self.assertIn('took occurrence 2 out of cause 2 (the recipes of causes 2 and 3 both pass on it); cause 2 keeps occurrence 3; '
                      'cause 2 went from proved to probable; ', out)
        self.assertIn('took occurrence 2 out of cause 3 (the recipes of causes 2 and 3 both pass on it); cause 3 keeps occurrence 4', out)
        self.assertIn('the recipes of causes 2 and 3 both pass on occurrence 2: they do not tell those causes apart', out)
        self.assertIn('Under no cause yet: occurrence 2.', caselog.show(self.cases, self.older))


class EntrySignsTest(unittest.TestCase):
    def test_a_sign_quoted_from_another_checks_folder_names_that_check_not_the_occurrences(self):
        log = {'occurrences': [{'n': 1, 'check': '2026-12-02T135955Z-full-check'}]}
        own = {'occurrence': 1, 'file': 'steps.jsonl', 'text': 'did not finish preparing'}
        other = dict(own, check='2026-12-02T161903Z-drill-down', file='peaks.json')
        self.assertEqual(caselog._quote_line(log, own),
                         '- `steps.jsonl`, 2026-12-02T135955Z-full-check: "did not finish preparing"')
        self.assertEqual(caselog._quote_line(log, other),
                         '- `peaks.json`, 2026-12-02T161903Z-drill-down: "did not finish preparing"')

def put_json(path, data, **kw):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(json.dumps(data, indent=1, **kw))


class WhatChangedTest(unittest.TestCase):
    """Story 42: what changed since the last check that passed: the image's commit, the settings, AltMount's version."""
    AM_OLD = {'image': 'ghcr.io/kipsilabs/altmount:v0.3.9', 'id': 'sha256:0ld'}
    AM_NEW = {'image': 'ghcr.io/kipsilabs/altmount:v0.4.0', 'id': 'sha256:feed'}

    def failing_check(self, good=True, altmount=True):
        root, run_dir = stored_check(self, name='2026-11-24T070000Z-quick-check', plays=(INDEXER_DOWN,))
        ev = os.path.join(run_dir, 'evidence', '01-265-inception-indexer-down')
        with open(os.path.join(ev, 'evidence.json')) as f:
            meta = json.load(f)
        if altmount:
            meta['altmount'] = self.AM_NEW
        put_json(os.path.join(ev, 'evidence.json'), meta)
        put_json(os.path.join(ev, 'settings.json'), {'kaijuflow': {'healthCheck.sampleCount': 3, 'devDiagnostics': True}},
                 sort_keys=True)
        put_json(os.path.join(run_dir, 'meta.json'), {'kind': 'quick check', 'started': '2026-11-24T07:00:00Z',
                                                      'verdict': 'fail'}, sort_keys=True)
        if good:
            for name, verdict, commit in (('2026-11-22T080000Z-quick-check', 'pass', 'a1b2c3'),
                                          ('2026-11-23T080000Z-quick-check', 'fail', 'ffffff'),
                                          ('2026-11-25T080000Z-quick-check', 'pass', 'later')):
                put_json(os.path.join(root, name, 'meta.json'), {'kind': 'quick check', 'verdict': verdict, 'commit': commit,
                                                                 'started': name[:4] + '-' + name[5:7] + '-' + name[8:10],
                                                                 'altmount': self.AM_OLD}, sort_keys=True)
                put_json(os.path.join(root, name, 'settings.json'),
                         {'kaijuflow': {'healthCheck.sampleCount': 5, 'devDiagnostics': True}}, sort_keys=True)
        cases = os.path.join(tempdir(self), 'cases')
        diagnosis.after_check(run_dir, root, cases=cases)
        [(cid, log)] = logs(cases).items()
        return cid, log, cases

    def changed(self, log):
        return next(o for o in log['observations'] if o['says'].startswith('since the last check that passed')
                    or o['says'].startswith('no check passed'))

    def test_the_commit_the_settings_and_altmount_are_compared_with_the_last_check_that_passed(self):
        cid, log, cases = self.failing_check()
        obs = self.changed(log)
        self.assertEqual(obs['says'], 'since the last check that passed (2026-11-22T080000Z-quick-check): the commit '
                                      'changed (a1b2c3 to fd19e62c5a1a0de5b9758db9d8584518c321d995); AltMount changed '
                                      '(ghcr.io/kipsilabs/altmount:v0.3.9 to ghcr.io/kipsilabs/altmount:v0.4.0); 1 setting '
                                      'changed: kaijuflow.healthCheck.sampleCount 5 to 3')
        caselog.check_quotes(log, os.path.join(cases, cid), obs['quotes'], 'an observation')
        self.assertEqual({q.get('check') for q in obs['quotes']}, {None, '2026-11-22T080000Z-quick-check'})

    def test_what_was_not_recorded_is_said_so(self):
        _, log, _ = self.failing_check(altmount=False)
        self.assertIn("AltMount's version is not recorded in this play's evidence", self.changed(log)['says'])
        _, log, _ = self.failing_check(good=False)
        self.assertEqual(self.changed(log)['says'], 'no check passed before this one: nothing to compare with')


class AgentStartsByItselfTest(unittest.TestCase):
    def test_a_check_whose_failure_has_no_proved_cause_starts_the_agent_and_tells_the_owner_in_one_line(self):
        with mock.patch.object(diagnosis, 'load_index', return_value=[]):  # a Casebook that knows nothing yet
            code, out, folder, world = run_failed_check(self)
        [cid] = os.listdir(world.cases)
        self.assertIn(('diagnosing agent', [cid]), world.calls)
        [line] = [c[1] for c in world.calls if c[0] == 'alert']
        self.assertEqual(line, f'Diagnosis: 1 failure in {os.path.basename(folder)} has no proved cause; the diagnosing '
                               f'agent is on Case log {cid} (herdr agent diag-test).')
        report = read(folder, 'report.md')
        self.assertIn('open Case logs: 1.', report)
        self.assertIn(f'- Case log `{cid}`: opened (1 occurrence, open).', report)
        self.assertIn('The diagnosing agent started: herdr agent diag-test.', report)

    def test_a_check_whose_failures_are_all_proved_starts_no_agent(self):
        code, out, folder, world = run_failed_check(self)
        self.assertEqual([c for c in world.calls if c[0] in ('diagnosing agent', 'alert')], [])

    def test_an_agent_that_cannot_start_is_said_in_the_line(self):
        def refuse(cases, ids, run_dir):
            raise OSError('herdr is not running')
        alerts = []
        root, run_dir, cases, summary = after(self, (INDEXER_DOWN,), agent=refuse, alert=alerts.append)
        [cid] = logs(cases)
        self.assertEqual(alerts, [f'Diagnosis: 1 failure in 2026-11-24T070000Z-quick-check has no proved cause; the '
                                  f'diagnosing agent could not start (OSError: herdr is not running): Case log {cid} '
                                  'waits for it.'])
        self.assertEqual(summary['agent'], {'started': None, 'error': 'OSError: herdr is not running', 'cases': [cid]})


# What herdr answered on Brain, 2026-12-06 (workspace list; workspace create and tab create, both cut to what they share).
SPACES = ('{"id":"cli:workspace:list","result":{"type":"workspace_list","workspaces":[{"active_tab_id":"w7:t1J",'
          '"agent_status":"done","focused":true,"label":"KaijuFlow","number":1,"pane_count":4,"tab_count":4,"workspace_id":'
          '"w7"},{"active_tab_id":"w8:t2","agent_status":"done","focused":false,"label":"agents","number":2,"pane_count":20,'
          '"tab_count":20,"workspace_id":"w8"}]}}')
MADE = ('{"result":{"root_pane":{"agent_status":"unknown","focused":false,"pane_id":"w5:p12","tab_id":"w5:t12"},'
        '"tab":{"focused":false,"label":"1","pane_count":1,"tab_id":"w5:t12"}}}')
# What herdr answered on Brain, 2026-11-24, to the rest (fixtures/2026-11-24-herdr/README.md): a claude agent started
# in a new pane, prompted without --wait, waited on, sent Enter; and the errors of a wait that timed out, of an agent
# that exited (Claude Code refused a folder it does not trust), of a name not found or taken.
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', '2026-11-24-herdr', 'answers.json')) as f:
    HERDR = json.load(f)
CAPTURED_NAMES = ('kfcap-1124b', 'kfcap-nosuch', 'kfcap-1124')  # longest first


def herdr_answer(what, name=None, pane='w5:p12', status=None):
    a = HERDR[what]
    out, err = a['stdout'], a['stderr']
    for captured in CAPTURED_NAMES:
        out, err = out.replace(captured, name or captured), err.replace(captured, name or captured)
    out = out.replace('w5:p1M', pane)
    if status:
        out = re.sub(r'"agent_status":"\w+"', f'"agent_status":"{status}"', out, count=1)
    return mock.Mock(returncode=a['code'], stdout=out, stderr=err)


class FakeHerdr:
    """herdr as the launcher meets it, every answer one it gave on Brain: its list and create answers, and an agent with
    a state. A started agent is idle; a prompt makes it working, unless it sits in the input box until Enter (`stall`)
    or the agent exits (`exits`: Claude Code refused the folder). `--wait` without `--until` waits for the turn's end,
    which a diagnosing agent's turn never reaches within the timeout; `wait --until` answers when the agent is in one of
    those states, else times out."""
    def __init__(self, spaces=SPACES, stall=False, never_works=False, exits=False):
        self.calls, self.spaces, self.stall, self.never_works, self.exits = [], spaces, stall, never_works, exits
        self.status, self.names = None, set()

    def __call__(self, cmd, capture_output=True, text=True, timeout=None, check=False):
        self.calls.append(cmd)
        what = tuple(cmd[1:3])
        if what == ('agent', 'start'):
            if cmd[3] in self.names:
                return herdr_answer('agent start, the name is taken', cmd[3])
            self.names.add(cmd[3])
            self.status = 'idle'
            return herdr_answer('agent start', cmd[3])
        if what == ('agent', 'prompt'):
            if cmd[3] not in self.names:
                return herdr_answer('agent prompt, no such agent', cmd[3])
            if self.exits:
                self.status = 'gone'
            elif not self.stall and not self.never_works:
                self.status = 'working'
            if '--wait' in cmd and self.status != 'idle':  # the turn goes on past the timeout
                t = herdr_answer('agent wait, timeout', cmd[3])
                return mock.Mock(returncode=1, stdout='', stderr=t.stderr.replace('agent:wait', 'agent:prompt'))
            return herdr_answer('agent prompt', cmd[3])
        if what == ('agent', 'send-keys'):
            if self.status == 'gone':
                return herdr_answer('agent send-keys, the agent exited', cmd[3])
            if self.stall and not self.never_works:
                self.status, self.stall = 'working', False
            return herdr_answer('agent send-keys', cmd[3])
        if what == ('agent', 'wait'):
            if self.status == 'gone':
                return herdr_answer('agent wait, the agent exited', cmd[3])
            until = [cmd[i + 1] for i, a in enumerate(cmd) if a == '--until'] or ['idle', 'done', 'blocked']
            if self.status not in until:
                return herdr_answer('agent wait, timeout', cmd[3])
            return herdr_answer('agent wait, working', cmd[3], status=self.status)
        out = {('workspace', 'list'): self.spaces, ('workspace', 'create'): MADE,
               ('tab', 'create'): MADE}.get(what, '{"result":{}}')
        return mock.Mock(returncode=0, stdout=out, stderr='')


class LauncherTest(unittest.TestCase):
    def test_inside_herdr_the_agent_starts_in_a_tab_of_its_own_in_the_agents_space(self):
        herdr = FakeHerdr()
        said = caselog.start_agent('/n/cases', ['fail-indexer-page-e5f2211b'], '/n/runs/check', run=herdr,
                                   env={'HERDR_ENV': '1'}, name='diag-1124')
        self.assertEqual(said, 'herdr agent diag-1124 in pane w5:p12')
        tab = herdr.calls[1]
        self.assertEqual(tab[:7], ['herdr', 'tab', 'create', '--workspace', 'w8', '--label', 'diag-1124'])
        self.assertIn('--no-focus', tab)
        self.assertEqual(tab[tab.index('--env') + 1], 'KF_AGENT=diag-1124')  # no lead: no start page, no nudge (#663)
        self.assertEqual(herdr.calls[2][:8], ['herdr', 'agent', 'start', 'diag-1124', '--kind', 'claude', '--pane', 'w5:p12'])
        prompt = herdr.calls[3]
        self.assertEqual(prompt[:4], ['herdr', 'agent', 'prompt', 'diag-1124'])
        self.assertIn('fail-indexer-page-e5f2211b', prompt[4])
        self.assertIn('tools/brain/docs/diagnosing-agent.md', prompt[4])
        self.assertIn('--cases /n/cases', prompt[4])
        self.assertEqual(herdr.status, 'working')

    def test_a_started_agent_that_takes_the_prompt_is_started_though_its_turn_goes_on(self):
        herdr = FakeHerdr()
        said = caselog.start_agent('/n/cases', ['x'], '/n/runs/check', run=herdr, env={'HERDR_ENV': '1'}, name='diag-1124')
        self.assertEqual(said, 'herdr agent diag-1124 in pane w5:p12')
        self.assertEqual([c for c in herdr.calls if c[1:3] == ['agent', 'send-keys']], [])

    def test_a_prompt_that_sat_in_the_input_box_is_sent_with_enter(self):
        herdr = FakeHerdr(stall=True)
        said = caselog.start_agent('/n/cases', ['x'], '/n/runs/check', run=herdr, env={'HERDR_ENV': '1'}, name='diag-1124')
        self.assertEqual(said, 'herdr agent diag-1124 in pane w5:p12')
        self.assertIn(['herdr', 'agent', 'send-keys', 'diag-1124', 'enter'], herdr.calls)
        self.assertEqual(herdr.status, 'working')

    def test_an_agent_that_never_takes_the_prompt_could_not_start(self):
        herdr = FakeHerdr(stall=True, never_works=True)
        with self.assertRaisesRegex(OSError, 'did not take the prompt'):
            caselog.start_agent('/n/cases', ['x'], '/n/runs/check', run=herdr, env={'HERDR_ENV': '1'}, name='diag-1124')

    def test_an_agent_that_exits_after_its_prompt_could_not_start(self):
        herdr = FakeHerdr(exits=True)  # Claude Code asked whether to trust the folder; the prompt's Enter said no
        with self.assertRaisesRegex(OSError, 'agent_not_ready'):
            caselog.start_agent('/n/cases', ['x'], '/n/runs/check', run=herdr, env={'HERDR_ENV': '1'}, name='diag-1124')

    def test_the_routine_the_prompt_names_is_there_and_names_every_write(self):
        with open(os.path.join(caselog.REPO, caselog.ROUTINE)) as f:
            routine = f.read()
        for write in caselog.WRITES:
            self.assertIn(f'| `{write}` |', routine)

    def test_with_no_agents_space_it_makes_one(self):
        herdr = FakeHerdr(spaces=SPACES.replace('"agents"', '"other"'))
        caselog.start_agent('/n/cases', ['x'], '/n/runs/check', run=herdr, env={'HERDR_ENV': '1'}, name='diag-1124')
        space = herdr.calls[1]
        self.assertEqual(space[:5], ['herdr', 'workspace', 'create', '--label', 'agents'])
        self.assertIn('--no-focus', space)
        self.assertEqual(space[space.index('--env') + 1], 'KF_AGENT=diag-1124')
        self.assertEqual(herdr.calls[2], ['herdr', 'tab', 'rename', 'w5:t12', 'diag-1124'])

    def test_a_tab_that_keeps_its_old_name_does_not_stop_the_agent(self):
        herdr = FakeHerdr(spaces=SPACES.replace('"agents"', '"other"'))

        def run(cmd, **kw):
            if cmd[1:3] == ['tab', 'rename']:
                return mock.Mock(returncode=1, stdout='', stderr='no such tab')
            return herdr(cmd, **kw)
        said = caselog.start_agent('/n/cases', ['x'], '/n/runs/check', run=run, env={'HERDR_ENV': '1'}, name='diag-1124')
        self.assertEqual(said, 'herdr agent diag-1124 in pane w5:p12')

    def test_outside_herdr_it_defaults_to_gemini_and_supports_claude_or_disabled(self):
        cases = tempdir(self)
        started = []
        missing_cfg = os.path.join(cases, 'no-diag.json')
        said = caselog.start_agent(cases, ['x'], '/n/runs/check', env={'PATH': '/bin'}, name='diag-1124', settings=missing_cfg,
                                   popen=lambda cmd, **kw: started.append((cmd, kw)) or mock.Mock(pid=42))
        [(cmd, kw)] = started
        self.assertEqual(cmd[:2], ['gemini', '-p'])
        self.assertIn('--yolo', cmd)
        self.assertIn('--skip-trust', cmd)
        self.assertTrue(kw['start_new_session'])
        self.assertEqual(kw['env'], {'PATH': '/bin', 'KF_AGENT': 'diag-1124'})
        self.assertEqual(said, f"gemini -p (pid 42), its output in {os.path.join(cases, 'diag-1124.log')}")

        started.clear()
        said_claude = caselog.start_agent(cases, ['x'], '/n/runs/check', env={'PATH': '/bin', 'KF_DIAG_RUNNER': 'claude'},
                                          name='diag-1125', settings=missing_cfg,
                                          popen=lambda cmd, **kw: started.append((cmd, kw)) or mock.Mock(pid=43))
        self.assertEqual(started[0][0][:2], ['claude', '-p'])
        self.assertEqual(said_claude, f"claude -p (pid 43), its output in {os.path.join(cases, 'diag-1125.log')}")

        started.clear()
        said_off = caselog.start_agent(cases, ['x'], '/n/runs/check', env={'PATH': '/bin', 'KF_DIAG_RUNNER': 'disabled'},
                                       name='diag-1126', settings=missing_cfg,
                                       popen=lambda cmd, **kw: started.append((cmd, kw)) or mock.Mock(pid=44))
        self.assertEqual(started, [])
        self.assertIn('disabled', said_off)

    def test_paused_on_ticket_detects_latest_agent_attempt(self):
        log = {'attempts': [
            {'by': 'agent', 't': '2026-12-20T10:00:00Z', 'next': {'do': 'ticket', 'what': 'waiting on #1174'}},
            {'by': 'code', 't': '2026-12-20T11:00:00Z', 'next': None},
        ]}
        self.assertTrue(caselog.paused_on_ticket(log))
        log['attempts'].append({'by': 'agent', 't': '2026-12-20T12:00:00Z', 'next': {'do': 'clue', 'what': 'run next'}})
        self.assertFalse(caselog.paused_on_ticket(log))


if __name__ == '__main__':
    unittest.main()
