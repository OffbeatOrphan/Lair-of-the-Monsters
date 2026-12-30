"""Tests for casebook.py: the Casebook's entry files, their format and the generated index (#281)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

import casebook
import clues
import diagnosis
import evidence
import quickcheck

HERE = os.path.dirname(os.path.abspath(__file__))

ENTRY = """---
id: unscramble-read-error
title: Unscramble could not read the set, so the scrambled original went up and AltMount refused it.
kind: regeneration
step: unscramble
whose: KaijuFlow
status: fixed awaiting proof
match:
  - rules: 1
    sign: "regeneration | import_wait not ok | *all files failed validation*"
confirm:
  - clue: unscramble-read-error
    answer: yes
  - clue: altmount-missing-volumes
    answer: yes
fix: "#245 (PR #252, 6efbc7c): a read-error is retried once, then the Source is not uploaded"
seen:
  - check: 2026-11-23T183239Z-baseline-218
    title: The Witcher S01E01
    play: cold 1
    date: 2026-11-23
  - check: 2026-11-23T190950Z-grouped-219
    title: Joker
    play: cold 2
    date: 2026-11-23
---

## What the viewer saw

A Regeneration: video from the next Source, 2 to 8 s late.

## Signs

KaijuFlow's `unscramble` step ends `read-error`.

## Cause

Unscramble could not read the first articles it needs.

## How it was proved

The logs of every case, step by step.

## Ruled out

KaijuFlow going over its own connection cap (#245's first test).

## Fix

#245 (PR #252).

## History

- 2026-11-24: converted from the casebook sweep (draft A1).
"""


def casebook_with(entries, index=True):
    """A Casebook folder in a temp dir holding `entries` ({file name: text}), with its index written unless index=False."""
    folder = tempfile.mkdtemp()
    for name, text in entries.items():
        with open(os.path.join(folder, name), 'w') as f:
            f.write(text)
    if index:
        casebook.write_index(folder)
    return folder


class IndexTest(unittest.TestCase):
    def tearDown(self):
        shutil.rmtree(getattr(self, 'folder', ''), ignore_errors=True)

    def test_the_index_holds_what_programs_need_from_each_entry(self):
        self.folder = casebook_with({'unscramble-read-error.md': ENTRY})
        with open(os.path.join(self.folder, 'index.json')) as f:
            index = json.load(f)
        self.assertEqual(index['entries'], [{
            'id': 'unscramble-read-error',
            'file': 'unscramble-read-error.md',
            'title': 'Unscramble could not read the set, so the scrambled original went up and AltMount refused it.',
            'kind': 'regeneration', 'step': 'unscramble', 'whose': 'KaijuFlow', 'status': 'fixed awaiting proof',
            'match': [{'rules': 1, 'sign': 'regeneration | import_wait not ok | *all files failed validation*'}],
            'confirm': [{'clue': 'unscramble-read-error', 'answer': 'yes'},
                        {'clue': 'altmount-missing-volumes', 'answer': 'yes'}],
            'occurrences': 2, 'first_seen': '2026-11-23', 'last_seen': '2026-11-23',
        }])
        self.assertIn('casebook.py index', index['generated_by'])

    def test_a_casebook_whose_index_matches_its_files_has_no_problem(self):
        self.folder = casebook_with({'unscramble-read-error.md': ENTRY})
        self.assertEqual(casebook.problems(self.folder, clues=set()), [])

    def test_an_entry_changed_after_the_index_was_written_is_a_problem(self):
        self.folder = casebook_with({'unscramble-read-error.md': ENTRY})
        with open(os.path.join(self.folder, 'unscramble-read-error.md'), 'w') as f:
            f.write(ENTRY.replace('status: fixed awaiting proof', 'status: fix in progress'))
        self.assertEqual(casebook.problems(self.folder, clues=set()),
                         ['index.json: unscramble-read-error differs from its file (status); '
                          'run python3 -I tools/brain/casebook.py index'])

    def test_an_entry_missing_from_the_index_and_an_index_row_without_a_file_are_problems(self):
        self.folder = casebook_with({'unscramble-read-error.md': ENTRY})
        os.rename(os.path.join(self.folder, 'unscramble-read-error.md'), os.path.join(self.folder, 'other-cause.md'))
        with open(os.path.join(self.folder, 'other-cause.md'), 'w') as f:
            f.write(ENTRY.replace('id: unscramble-read-error', 'id: other-cause'))
        self.assertEqual(casebook.problems(self.folder, clues=set()), [
            'index.json: other-cause is not in the index; run python3 -I tools/brain/casebook.py index',
            'index.json: unscramble-read-error has no entry file; run python3 -I tools/brain/casebook.py index',
        ])

    def test_a_hand_edit_of_the_index_is_a_problem(self):
        self.folder = casebook_with({'unscramble-read-error.md': ENTRY})
        path = os.path.join(self.folder, 'index.json')
        with open(path) as f:
            text = f.read()
        with open(path, 'w') as f:
            f.write(text.replace('"occurrences": 2', '"occurrences": 3'))
        self.assertEqual(casebook.problems(self.folder, clues=set()),
                         ['index.json: unscramble-read-error differs from its file (occurrences); '
                          'run python3 -I tools/brain/casebook.py index'])

    def test_a_missing_index_is_a_problem(self):
        self.folder = casebook_with({'unscramble-read-error.md': ENTRY}, index=False)
        self.assertEqual(casebook.problems(self.folder, clues=set()),
                         ['index.json: missing; run python3 -I tools/brain/casebook.py index'])


BROKEN = {
    'a field left out': (ENTRY.replace('step: unscramble\n', ''),
                         'unscramble-read-error.md: the fields must be id, title, kind, step, whose, status, match, '
                         'confirm, fix, seen in that order (accepts, then superseded, may follow fix) (missing step)'),
    'an unknown field': (ENTRY.replace('fix: ', 'ticket: "#245"\nfix: '),
                         'unscramble-read-error.md: the fields must be id, title, kind, step, whose, status, match, '
                         'confirm, fix, seen in that order (accepts, then superseded, may follow fix) (unknown ticket)'),
    'fields out of order': (ENTRY.replace('kind: regeneration\nstep: unscramble\n', 'step: unscramble\nkind: regeneration\n'),
                            'unscramble-read-error.md: the fields must be id, title, kind, step, whose, status, match, '
                            'confirm, fix, seen in that order (accepts, then superseded, may follow fix)'),
    'accepts before fix': (ENTRY.replace('fix: ', 'accepts: nothing to play\nfix: '),
                           'unscramble-read-error.md: the fields must be id, title, kind, step, whose, status, match, '
                           'confirm, fix, seen in that order (accepts, then superseded, may follow fix)'),
    'accepts of anything else': (ENTRY.replace('seen:\n', 'accepts: a fail\nseen:\n'),
                                                "unscramble-read-error.md: accepts 'a fail' is not one of: nothing to play, no Source listed"),
    'superseded by no Version': (ENTRY.replace('seen:\n', 'superseded: AltMount\nseen:\n'),
                                 "unscramble-read-error.md: superseded 'AltMount' must be the Version that retired the cause, as 0.9.0"),
    'an id that is not the file name': (ENTRY.replace('id: unscramble-read-error', 'id: read-error'),
                                        'unscramble-read-error.md: id must be the file name without .md, '
                                        'in lower-case words joined by -'),
    'a status outside the five': (ENTRY.replace('status: fixed awaiting proof', 'status: proved'),
                                  "unscramble-read-error.md: status 'proved' is not one of: open, fix in progress, "
                                  'fixed awaiting proof, proved fixed, reopened'),
    'whose outside the list': (ENTRY.replace('whose: KaijuFlow', 'whose: Newshosting'),
                               "unscramble-read-error.md: whose 'Newshosting' is not one of: KaijuFlow, AltMount, "
                               'indexer, Usenet, test-only, unknown'),
    'whose unknown on a fixed entry': (ENTRY.replace('whose: KaijuFlow', 'whose: unknown'),
                                       'unscramble-read-error.md: whose unknown is only for an open entry'),
    'a kind outside the list': (ENTRY.replace('kind: regeneration', 'kind: crash'),
                                "unscramble-read-error.md: kind 'crash' is not one of: fail, regeneration, check miss, "
                                'slow play, wrong title, nothing to play'),
    'a step that is no step line': (ENTRY.replace('step: unscramble', 'step: unpack'),
                                    "unscramble-read-error.md: step 'unpack' is not one of: " + ', '.join(casebook.STEPS)),
    'a sign without three parts': (ENTRY.replace('regeneration | import_wait not ok | ', 'regeneration | '),
                                   "unscramble-read-error.md: sign 'regeneration | *all files failed validation*' must be "
                                   '`<kind> | <step> ok|not ok | <reason>`'),
    'a sign whose step says neither ok nor not ok': (ENTRY.replace('import_wait not ok', 'import_wait failed'),
                                                     "unscramble-read-error.md: sign step 'import_wait failed' must be "
                                                     '`<step> ok`, `<step> not ok` or *'),
    'a match without its rules version': (ENTRY.replace('  - rules: 1\n    sign:', '  - sign:'),
                                          'unscramble-read-error.md: match: an item takes rules, sign in that order'),
    'confirm as free text': (ENTRY.replace('confirm:\n  - clue: unscramble-read-error\n    answer: yes\n'
                                           '  - clue: altmount-missing-volumes\n    answer: yes\n',
                                           'confirm: read the logs\n'),
                             "unscramble-read-error.md: confirm must list Clues, or be 'none (no evidence kept)'"),
    'a Clue answer of maybe': (ENTRY.replace('    answer: yes\n  - clue: alt', '    answer: maybe\n  - clue: alt'),
                               'unscramble-read-error.md: confirm answer must be yes or no'),
    'a seen date that is no date': (ENTRY.replace('    date: 2026-11-23\n---', '    date: 23 Nov\n---'),
                                    "unscramble-read-error.md: seen date '23 Nov' must be YYYY-MM-DD"),
    'a value YAML would read otherwise': (ENTRY.replace('fix: "#245 (PR #252', 'fix: #245 (PR #252').replace(
        'then the Source is not uploaded"', 'then the Source is not uploaded'),
        "unscramble-read-error.md:16: put '#245 (PR #252, 6efbc7c): a read-error is retried once, then the Source is "
        "not uploaded' in double quotes"),
    'no front matter': (ENTRY.split('---\n', 2)[2],
                        'unscramble-read-error.md: must start with front matter between two --- lines'),
    'a section left out': (ENTRY.replace('## Ruled out\n\nKaijuFlow going over its own connection cap (#245\'s first test).\n\n', ''),
                           'unscramble-read-error.md: the sections must be What the viewer saw, Signs, Cause, How it was '
                           'proved, Ruled out, Fix, History in that order (found: What the viewer saw, Signs, Cause, '
                           'How it was proved, Fix, History)'),
    'an empty section': (ENTRY.replace('A Regeneration: video from the next Source, 2 to 8 s late.\n', ''),
                         "unscramble-read-error.md: section 'What the viewer saw' is empty"),
    'text before the first section': (ENTRY.replace('---\n\n## What', '---\n\nSome words.\n\n## What'),
                                      'unscramble-read-error.md: text before the first section'),
}


class FormatTest(unittest.TestCase):
    def test_an_entry_that_breaks_the_format_is_a_problem(self):
        for case, (text, problem) in BROKEN.items():
            with self.subTest(case):
                folder = casebook_with({'unscramble-read-error.md': ENTRY})
                self.addCleanup(shutil.rmtree, folder, True)
                with open(os.path.join(folder, 'unscramble-read-error.md'), 'w') as f:
                    f.write(text)
                self.assertEqual(casebook.problems(folder, clues=set()), [problem])

    def test_the_index_command_refuses_a_casebook_with_a_broken_entry(self):
        folder = casebook_with({'unscramble-read-error.md': ENTRY.replace('kind: regeneration', 'kind: crash')}, index=False)
        self.addCleanup(shutil.rmtree, folder, True)
        with self.assertRaises(casebook.FormatError):
            casebook.write_index(folder)
        self.assertFalse(os.path.exists(os.path.join(folder, 'index.json')))

    def test_an_entry_may_say_its_fixs_proof_accepts_nothing_to_play(self):
        # #362: the Drill-down marker reads it (drill.mark); the index leaves it out, as it leaves out `fix`
        folder = casebook_with({'unscramble-read-error.md': ENTRY.replace('seen:\n', 'accepts: nothing to play\nseen:\n')})
        self.addCleanup(shutil.rmtree, folder, True)
        self.assertEqual(casebook.problems(folder, clues=set()), [])
        entries, _ = casebook.load(folder)
        self.assertEqual(entries['unscramble-read-error']['accepts'], 'nothing to play')

    def test_an_entry_may_say_which_version_retired_its_cause_and_the_index_says_it_too(self):
        # #1314: Diagnosis reads it from the index (diagnosis.leads)
        folder = casebook_with({'unscramble-read-error.md': ENTRY.replace(
            'seen:\n', 'accepts: nothing to play\nsuperseded: 0.9.0\nseen:\n')})
        self.addCleanup(shutil.rmtree, folder, True)
        self.assertEqual(casebook.problems(folder, clues=set()), [])
        with open(os.path.join(folder, 'index.json')) as f:
            self.assertEqual(json.load(f)['entries'][0]['superseded'], '0.9.0')

    def test_a_sign_may_name_the_video_proxys_step_lines(self):
        # #770's stream_reconnect and stream_end are step lines (formats.md), and a play's last one since #770
        for step in ('stream_end ok', 'stream_end not ok', 'stream_reconnect ok'):
            with self.subTest(step):
                folder = casebook_with({'unscramble-read-error.md': ENTRY.replace('import_wait not ok', step)})
                self.addCleanup(shutil.rmtree, folder, True)
                self.assertEqual(casebook.problems(folder, clues=set()), [])

    def test_a_sign_may_name_the_distributors_gate_lines(self):
        # gate (gate_send and gate_open before 0.9.6) is a step line (formats.md, "The Distributor's gate line"), a play's last when
        # its check blocked every Source (Case log nothing-to-play-gate-send-9fc87a3a)
        for step in ('gate not ok', 'gate ok', 'gate_send not ok', 'gate_open not ok', 'gate_send ok'):
            with self.subTest(step):
                folder = casebook_with({'unscramble-read-error.md': ENTRY.replace('import_wait not ok', step)})
                self.addCleanup(shutil.rmtree, folder, True)
                self.assertEqual(casebook.problems(folder, clues=set()), [])

    def test_an_entry_without_evidence_says_so_in_confirm(self):
        text = ENTRY.replace('confirm:\n  - clue: unscramble-read-error\n    answer: yes\n'
                             '  - clue: altmount-missing-volumes\n    answer: yes\n',
                             'confirm: none (no evidence kept)\n')
        folder = casebook_with({'unscramble-read-error.md': text})
        self.addCleanup(shutil.rmtree, folder, True)
        self.assertEqual(casebook.problems(folder, clues=set()), [])


PROVED_FIXED = ENTRY.replace('status: fixed awaiting proof', 'status: proved fixed')


class ProvedTest(unittest.TestCase):
    def problems_of(self, text, clues):
        folder = casebook_with({'unscramble-read-error.md': text})
        self.addCleanup(shutil.rmtree, folder, True)
        return casebook.problems(folder, clues=clues)

    def test_proved_fixed_with_a_clue_not_yet_in_the_library_is_a_problem(self):
        self.assertEqual(self.problems_of(PROVED_FIXED, {'unscramble-read-error'}),
                         ['unscramble-read-error.md: status proved fixed needs a confirming test that runs; '
                          'not in the Clue library: altmount-missing-volumes'])

    def test_reopened_is_a_proved_claim_too(self):
        text = ENTRY.replace('status: fixed awaiting proof', 'status: reopened')
        self.assertEqual(self.problems_of(text, set()),
                         ['unscramble-read-error.md: status reopened needs a confirming test that runs; '
                          'not in the Clue library: unscramble-read-error, altmount-missing-volumes'])

    def test_proved_fixed_without_kept_evidence_is_a_problem(self):
        text = PROVED_FIXED.replace('confirm:\n  - clue: unscramble-read-error\n    answer: yes\n'
                                    '  - clue: altmount-missing-volumes\n    answer: yes\n',
                                    'confirm: none (no evidence kept)\n')
        self.assertEqual(self.problems_of(text, {'unscramble-read-error', 'altmount-missing-volumes'}),
                         ['unscramble-read-error.md: status proved fixed needs a confirming test that runs; '
                          'confirm is none (no evidence kept)'])

    def test_proved_fixed_whose_every_clue_is_in_the_library_is_no_problem(self):
        self.assertEqual(self.problems_of(PROVED_FIXED, {'unscramble-read-error', 'altmount-missing-volumes'}), [])

    def test_the_check_reads_the_clue_library_by_default(self):
        folder = casebook_with({'unscramble-read-error.md': PROVED_FIXED})
        self.addCleanup(shutil.rmtree, folder, True)
        with mock.patch.dict(casebook.clues.CLUES, clear=True):
            self.assertEqual(len(casebook.problems(folder)), 1)
        with mock.patch.dict(casebook.clues.CLUES, {'unscramble-read-error': None, 'altmount-missing-volumes': None}):
            self.assertEqual(casebook.problems(folder), [])


DRAFT = [f'A{n}' for n in range(1, 13)] + [f'B{n}' for n in range(1, 9)] + ['C1', 'C2'] + [f'D{n}' for n in range(1, 8)]


FREE = '\x00'  # free text in a why the check writes (a play's note, a freeze's why, AltMount's words): no sign of its own
FILM = ['movie', 'tt0000001', 'Some Film', 'film', '2020-05-01']
SHOW = ['series', 'tt0000002', 'Some Show S01E02', 'episode', '2020-01-01']
RELEASE_NAMES = os.path.join(HERE, '..', '..', 'tests', 'fixtures', 'release-names', 'table.tsv')


def ending(title=FILM, steps=(), sources=3, best=True, play=None, status=200, **more):
    """A visit the check saw (quickcheck.judge's `visit`)."""
    return dict({'title': list(title), 'list_status': status, 'list_s': 2.0, 'sources': sources, 'best': best,
                 'play': play, 'steps': list(steps), 'note': None}, **more)


def page(indexer, ok):
    return {'step': 'indexer_page', 'source': indexer, 'ok': ok, 't': '2026-12-01T00:00:00Z'}


def endings():
    """(visit, TMDB's other names) of every way quickcheck.judge ends a play with a why: each of its fails and nothing
    to plays, a wrong title for every why right_title gives (the shared release-name table's, and the two it holds
    none of), free text as FREE."""
    no_video = {'plays': False, 'first_byte_s': None, 'note': FREE}
    video = {'plays': True, 'first_byte_s': 4.0}
    right = [{'step': 'played', 'title': 'Some.Film.2020.1080p.WEB-DL-GRP'}]
    checks = [{'step': 'play_check', 'title': f'Rel.{i}.2020', 'ok': False, 'status': 'blocked'} for i in range(3)]
    kept = [{'step': 'list_filter', 'results': n, 'kept': 0} for n in (1, 12)]
    out = [ending(status=500), ending(status=None, note=FREE),
           ending(sources=0, steps=[page('NinjaCentral', False)]),
           ending(sources=0),
           *(ending(sources=0, steps=[page('NinjaCentral', True), f]) for f in kept),
           *(ending(sources=0, steps=[page('NinjaCentral', True), page('DrunkenSlug', False), f]) for f in kept),
           ending(best=False),
           ending(play=video),
           ending(play=dict(video, length_s=600), steps=right, runtime_min=120),
           ending(play=dict(video, size=10**9), steps=right + [{'step': 'nzb_fetch', 'title': right[0]['title'], 'ok': True,
                                                                  'size': 10**10}], runtime_min=120),
           *(ending(play=dict(video, watch={'freeze': {'phase': phase, 'at_s': at, 'offset': 0, 'why': FREE}}), steps=right)
             for phase, at in (('watch', 40), ('skip', 0), ('skip', 5))),
           ending(play=no_video, steps=[{'step': 'play_failed', 'title': 'Rel.0.2020', 'reason': FREE}]),
           ending(play=no_video, steps=[dict(checks[0], ok=True)]),
           ending(play=no_video, steps=checks),
           ending(play=no_video, steps=checks[:1])]
    out = [(v, ()) for v in out]
    with open(RELEASE_NAMES) as f:
        head, *rows = [dict(zip(head, line.rstrip('\n').split('\t'))) for head in [f.readline().rstrip('\n').split('\t')]
                       for line in f]
    plays = [(r['release'], [r['type'], 'tt0', r['label'], r['type'], r['date']], [n for n in r['other'].split('|') if n])
             for r in rows]
    plays += [('Some.Show.S01.1080p.WEB', [*SHOW[:2], 'Some Show', *SHOW[3:]], []),
              ('Some.Show.2021.01.01.1080p.WEB', SHOW, [])]
    for release, title, other in plays:
        for names in (other, None):  # None: TMDB's other names could not be read
            out.append((ending(title=title, play=video, steps=[{'step': 'played', 'title': release}]), names))
    return out


def check_whys():
    """{(kind, reason)} of the play's own failure for every ending quickcheck.judge writes a why for, as Diagnosis
    fingerprints it (diagnosis.failures, then its masks: a count `<n>`, the title `<title>`, ...)."""
    rules = diagnosis.load_rules()
    out = set()
    for visit, names in endings():
        judged = quickcheck.judge(visit, lambda names=names: names)
        if not judged['why']:
            continue
        ev = types.SimpleNamespace(steps=visit['steps'], kf_lines=[], meta={
            'title': visit['title'], 'label': visit['title'][2], 'outcome': judged, 'failed_sources': [],
            'kept_because': evidence.kept_because(judged)})
        [f] = [f for f in diagnosis.failures(ev) if f['release'] is None]
        kind, _, reason = diagnosis.fingerprint(f, ev, rules).split(' | ', 2)
        out.add((kind, reason))
    return out


SOURCE_STEPS = {f'{step} not ok' for step in clues.PREPARE}  # where a Source failed (diagnosis._failing_step)


def judged_by_the_check(sign):
    """Whether a sign's reason is the check's own why of a play (a fail, nothing to play, the wrong title), not a
    Source's failure: AltMount's or the app's words, at the step where the Source failed or naming AltMount."""
    kind, where, reason = sign.split(' | ', 2)
    return (kind in ('fail', 'nothing to play', 'wrong title') and reason != '*' and where not in SOURCE_STEPS
            and not reason.lstrip('*').startswith('AltMount'))


def could_say(sign, why):
    """Whether a sign's reason fits a why the check writes, both masked as a fingerprint. The sign's `*` stands for
    anything. The why's free text (FREE) stands for what the sign names in its place, between words both hold (or an
    end): never beside the sign's `*`, so the sign's own words never stand for the check's."""
    todo, seen = [(0, 0, True)], set()  # (in the sign, in the why, whether both held the last character)
    while todo:
        state = todo.pop()
        if state in seen:
            continue
        seen.add(state)
        i, j, both = state
        if i == len(sign) and j == len(why):
            return True
        if i < len(sign) and sign[i] == '*':
            todo.append((i + 1, j, False))
            if j < len(why):
                todo.append((i, j + 1, False))
        elif j < len(why) and why[j] == FREE:
            for k in range(i, len(sign) + 1) if both else ():  # the sign's sign[i:k] in the free text's place
                if k == len(sign) and j + 1 == len(why):
                    return True
                if k == len(sign) or sign[k] == '*':
                    break
                if j + 1 < len(why) and sign[k] == why[j + 1]:
                    todo.append((k + 1, j + 2, True))
        elif i < len(sign) and j < len(why) and sign[i] == why[j]:
            todo.append((i + 1, j + 1, True))
    return False


def stale_signs(entries):
    """The ids of the entries (casebook.load's) with a sign of what the check judged that fits no why it writes."""
    whys = check_whys()
    return [e['id'] for e in entries.values() for m in e['match'] if judged_by_the_check(m['sign'])
            and not any(kind == m['sign'].split(' | ', 1)[0] and could_say(m['sign'].split(' | ', 2)[2], why)
                        for kind, why in whys)]


def stand_in(*signs):
    """Casebook entries, one per sign (`<kind> | <step> ok|not ok | <reason>`), as casebook.load gives them."""
    return {f'stand-in-{n}': {'id': f'stand-in-{n}', 'match': [{'rules': 2, 'sign': sign}]} for n, sign in enumerate(signs)}


class StaleSignsTest(unittest.TestCase):
    """#830: a sign of a failure the check judged holds only words the check still writes (stale_signs), so a rename of
    the check's words, or a sign left behind by one, fails test_casebook."""

    def test_a_sign_holding_a_word_the_check_no_longer_writes_is_stale(self):
        signs = ["nothing to play | * | *KaijuFlow's search kept*",  # a `*` before the app's old name
                 'nothing to play | indexer_page ok | *KaijuFlow looked at failed its check (<n> of <n>)',
                 "nothing to play | * | *KaijuFlow's search kept <n> Sources and its filters kept none*",
                 'wrong title | first_byte ok | the wrong title played: <release> (the name "<title>" is not in it, KaijuFlow said)',
                 # the check's own fail (Case log fail-first-byte-b5a55130's fingerprint, written before #718)
                 "fail | first_byte ok | video came, but KaijuFlow's log names no release played, so the right title cannot be told",
                 # the check's words renamed under a sign: `looked at` to `tried`, `search kept` to `search found`
                 'nothing to play | indexer_page ok | every Source * tried failed its check (<n> of <n>)',
                 'nothing to play | * | the list held no Source: * search found <n> Source* and its filters kept none*',
                 'nothing to play | * | *search found <n> Source*']
        self.assertEqual(sorted(stale_signs(stand_in(*signs))), sorted(f'stand-in-{n}' for n in range(len(signs))))

    def test_a_sign_of_a_why_the_check_writes_is_not_stale(self):
        signs = [# a why the check builds from two strings: an indexer that did not answer
                 "nothing to play | indexer_page ok | the list held no Source: * search kept <n> Sources and its filters kept "
                 "none; <indexer> did not answer its search",
                 'nothing to play | * | the list held no Source: * search kept <n> Source* and its filters kept none*',
                 'nothing to play | none | indexers down: no switched-on indexer answered its search (<indexer>)',
                 'fail | play_check not ok | no video (failure video), and only <n> of <n> Sources were checked',  # a note named
                 'fail | play_check not ok | no video (*), and only <n> of <n> Sources were checked',
                 'fail | first_byte ok | *the video froze <timing> into the watch: *',
                 'fail | none | *list did not come: HTTP <n>',
                 'wrong title | first_byte ok | the wrong title played: <release> (the name "<title>" is not in it)',
                 'wrong title | first_byte ok | the wrong title played: <release> (it is a pack of season <n>, not season <n>)',
                 'wrong title | first_byte ok | *the label "<title>" names no episode*',
                 'fail | first_byte ok | too short for the title',
                 # a Source's failure: AltMount's or the app's words, not the check's
                 'fail | first_byte not ok | *400*',
                 'check miss | import_wait not ok | AltMount returned no ready file for this Source',
                 'nothing to play | import_wait not ok | *all files failed validation*',
                 'slow play | first_byte ok | *most time in import_wait*']
        self.assertEqual(stale_signs(stand_in(*signs)), [])

    def test_a_why_longer_than_the_recursion_limit_is_told(self):
        why = 'x' * (sys.getrecursionlimit() * 2)
        self.assertTrue(could_say(why, why))
        self.assertFalse(could_say(why + 'y', why))


class RepoCasebookTest(unittest.TestCase):
    """The Casebook in the repo (tools/brain/casebook/), converted from the casebook sweep's draft (2026-11-24)."""

    def test_the_repo_casebook_keeps_the_format_and_its_index_is_current(self):
        self.assertEqual(casebook.problems(), [])

    def test_a_sign_of_what_the_check_judged_holds_only_words_the_check_still_writes(self):
        # #830: #718 renamed the app in the check's words and two signs kept the old name, so they matched no new failure
        entries = casebook.load()[0]
        self.assertGreater(sum(judged_by_the_check(m['sign']) for e in entries.values() for m in e['match']), 3)
        self.assertEqual(stale_signs(entries), [], 'the check writes no why these entries\' signs fit')

    def test_every_cause_that_went_with_altmount_is_superseded_by_0_9_0(self):
        # #1314: a recipe that reads AltMount's log or Unscramble's step can prove nothing of a play the Yamata Reactor
        # made, so its entry would stand as suspected. The two that stay are our search's, which still runs.
        gone = re.compile(r'^(altmount-|unscramble|original-uploaded)')
        entries = casebook.load()[0]
        reads_it = {i for i, e in entries.items() if e['whose'] == 'AltMount' or (
            e['confirm'] != casebook.NO_EVIDENCE and any(gone.match(c['clue']) for c in e['confirm']))}
        self.assertLessEqual({'scrambled-rar4-set', 'altmount-ssee-episode-names', 'compressed-7z-passed'} | reads_it,
                             {i for i, e in entries.items() if e.get('superseded') == '0.9.0'})
        for i in ('yearless-pack-of-another-show', 'native-name-keeps-bare-episode', 'only-source-nzb-lacks-volumes'):
            self.assertNotIn('superseded', entries[i], i)

    def test_every_cause_of_the_draft_is_one_entry(self):
        labels = {}
        for name in casebook.entry_files(casebook.FOLDER):
            _, body = casebook.read_entry(os.path.join(casebook.FOLDER, name))
            for label in re.findall(r'\(draft ([A-E][0-9]+)\)', body['History']):
                labels.setdefault(label, []).append(name)
        self.assertEqual({label: len(labels.get(label, [])) for label in DRAFT}, {label: 1 for label in DRAFT})

    def test_causes_only_a_replayed_test_has_are_test_only_and_old_ones_without_evidence_say_so(self):
        entries, _ = casebook.load()
        by_label = {}
        for fields in entries.values():
            _, body = casebook.read_entry(os.path.join(casebook.FOLDER, fields['file']))
            for label in re.findall(r'\(draft ([A-E][0-9]+)\)', body['History']):
                by_label[label] = fields
        self.assertEqual({label for label, f in by_label.items() if f['whose'] == 'test-only'} & {'C1', 'C2'}, {'C1', 'C2'})
        # Logs before 2026-11-12 were lost with the old machine; Test 2's cancelled record was deleted (ADR 0008).
        self.assertEqual(sorted(label for label, f in by_label.items() if f['confirm'] == casebook.NO_EVIDENCE),
                         ['A10', 'A11', 'A4', 'A5', 'A6', 'A8', 'A9', 'D6'])
        # A cause is proved fixed only by a Drill-down (rules.md, "A fix is proved by a drill-down"): its History says so.
        for f in entries.values():
            if f['status'] == 'proved fixed':
                _, body = casebook.read_entry(os.path.join(casebook.FOLDER, f['file']))
                self.assertIn('by the Drill-down', body['History'], f['id'])


class CommandTest(unittest.TestCase):
    def run_tool(self, *args):
        return subprocess.run([sys.executable, '-I', os.path.join(HERE, 'casebook.py'), *args],
                              capture_output=True, text=True)

    def test_one_command_writes_the_index_and_check_then_passes_until_a_file_changes(self):
        folder = casebook_with({'unscramble-read-error.md': ENTRY}, index=False)
        self.addCleanup(shutil.rmtree, folder, True)
        self.assertEqual(self.run_tool('check', folder).returncode, 1)
        written = self.run_tool('index', folder)
        self.assertEqual((written.returncode, written.stdout), (0, f'wrote {folder}/index.json: 1 entries\n'))
        checked = self.run_tool('check', folder)
        self.assertEqual((checked.returncode, checked.stdout), (0, 'Casebook: 1 entries, no problems\n'))
        with open(os.path.join(folder, 'unscramble-read-error.md'), 'w') as f:
            f.write(ENTRY.replace('    date: 2026-11-23\n---', '    date: 2026-11-24\n---'))
        checked = self.run_tool('check', folder)
        self.assertEqual((checked.returncode, checked.stdout),
                         (1, 'index.json: unscramble-read-error differs from its file (last_seen); '
                             'run python3 -I tools/brain/casebook.py index\n'))


if __name__ == '__main__':
    unittest.main()
