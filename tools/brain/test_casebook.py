"""Tests for casebook.py: the Casebook's entry files, their format and the generated index (#281)."""
import ast
import functools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import casebook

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
                         'confirm, fix, seen in that order (accepts may follow fix) (missing step)'),
    'an unknown field': (ENTRY.replace('fix: ', 'ticket: "#245"\nfix: '),
                         'unscramble-read-error.md: the fields must be id, title, kind, step, whose, status, match, '
                         'confirm, fix, seen in that order (accepts may follow fix) (unknown ticket)'),
    'fields out of order': (ENTRY.replace('kind: regeneration\nstep: unscramble\n', 'step: unscramble\nkind: regeneration\n'),
                            'unscramble-read-error.md: the fields must be id, title, kind, step, whose, status, match, '
                            'confirm, fix, seen in that order (accepts may follow fix)'),
    'accepts before fix': (ENTRY.replace('fix: ', 'accepts: nothing to play\nfix: '),
                           'unscramble-read-error.md: the fields must be id, title, kind, step, whose, status, match, '
                           'confirm, fix, seen in that order (accepts may follow fix)'),
    'accepts of anything else': (ENTRY.replace('seen:\n', 'accepts: a fail\nseen:\n'),
                                                "unscramble-read-error.md: accepts 'a fail' is not one of: nothing to play, no Source listed"),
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

    def test_a_sign_may_name_the_video_proxys_step_lines(self):
        # #770's stream_reconnect and stream_end are step lines (formats.md), and a play's last one since #770
        for step in ('stream_end ok', 'stream_end not ok', 'stream_reconnect ok'):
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


def check_whys():
    """The whys quickcheck.py writes, as patterns: every string of its code (docstrings left out) that holds two words
    in a row of its own, an f-string's holes as `*`; a hole in brackets may hold another of them (the wrong title's
    reason: `the wrong title played: <release> (the name "<title>" is not in it)`)."""
    with open(os.path.join(HERE, 'quickcheck.py')) as f:
        tree = ast.parse(f.read())
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body
            and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.JoinedStr):
            out.append(''.join(v.value if isinstance(v, ast.Constant) else '*' for v in n.values))
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
            out.append(n.value)
    whys = [t for t in out if re.search(r'[A-Za-z]+ [A-Za-z]+', t)]
    return whys + [t.replace('(*)', f'({inner})', 1) for t in whys if '(*)' in t for inner in whys]


def judged_by_the_check(sign):
    """Whether a sign's reason is the check's own why: what it judged of the play, not a Source's failure."""
    kind, where, reason = sign.split(' | ', 2)
    return reason != '*' and (kind in ('nothing to play', 'wrong title') or where == 'play_check not ok')


def could_say(sign, why):
    """Whether a sign's reason (`*` for anything) fits a why the check writes, an f-string's holes as `*`. A hole holds
    one value (a count, a name, a note: at most four words, no `:` or `;`), so it never stands for the check's own
    words, while the sign's `*` stands for anything."""
    @functools.lru_cache(maxsize=None)
    def fit(i, j, held):
        if i == len(sign) and j == len(why):
            return True
        if i < len(sign) and sign[i] == '*' and (fit(i + 1, j, 0) or (j < len(why) and fit(i, j + 1, 0))):
            return True
        if j < len(why) and why[j] == '*':
            if fit(i, j + 1, 0):
                return True
            c = sign[i] if i < len(sign) else None
            if c is not None and c not in ':;' and held + (c == ' ') < 4 and fit(i + 1, j, held + (c == ' ')):
                return True
        return i < len(sign) and j < len(why) and sign[i] == why[j] and sign[i] != '*' and fit(i + 1, j + 1, 0)
    return fit(0, 0, 0)


class RepoCasebookTest(unittest.TestCase):
    """The Casebook in the repo (tools/brain/casebook/), converted from the casebook sweep's draft (2026-11-24)."""

    def test_the_repo_casebook_keeps_the_format_and_its_index_is_current(self):
        self.assertEqual(casebook.problems(), [])

    def test_a_sign_of_what_the_check_judged_holds_only_words_the_check_still_writes(self):
        # #830: #718 renamed the app in the check's words and two signs kept the old name, so they matched no new failure
        whys = check_whys()
        signs = [(e['id'], m['sign'].split(' | ', 2)[2]) for e in casebook.load()[0].values() for m in e['match']
                 if judged_by_the_check(m['sign'])]
        self.assertGreater(len(signs), 3)
        for name, reason in signs:
            pattern = re.sub(r'<[a-z ]+>', '*', reason)  # a masked part was written by the check as any value
            with self.subTest(entry=name):
                self.assertTrue(any(could_say(pattern, why) for why in whys),
                                f'{name}: the check writes no why its sign fits: {reason}')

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
