"""Tests for unreported.py: INDEX.md rows newer than the handoff note."""
import os
import subprocess
import tempfile
import unittest

import unreported

INDEX = """# Brain runs

| Date (UTC) | Name | Result | What changed from the previous run | Headline numbers | Folder |
|---|---|---|---|---|---|
| 2026-11-20T22:38:14.219Z | baseline-189 | ok | No earlier run to compare with: this is the first one. | fails 0 | [2026-11-20T223814Z-baseline-189](2026-11-20T223814Z-baseline-189/) |
| 2026-11-21T05:09:27.546Z | baseline-218-wifi | stopped | No earlier run. | stopped by SIGTERM | [2026-11-21T050927Z-baseline-218-wifi](2026-11-21T050927Z-baseline-218-wifi/) |
"""


def write(path, text, mode='w'):
    with open(path, mode) as f:
        f.write(text)


class RowsAfterTest(unittest.TestCase):
    def test_only_rows_after_the_note_are_given(self):
        self.assertEqual(unreported.rows_after(INDEX, '2026-11-21T03:00:00Z'),
                         [('2026-11-21T05:09:27.546Z', 'baseline-218-wifi', 'stopped', '2026-11-21T050927Z-baseline-218-wifi')])

    def test_no_row_after_the_note_gives_none(self):
        self.assertEqual(unreported.rows_after(INDEX, '2026-11-22T00:00:00Z'), [])

    def test_the_header_and_other_lines_are_not_rows(self):
        self.assertEqual(len(unreported.rows_after(INDEX, '2000-01-01T00:00:00Z')), 2)


class NoteTimeTest(unittest.TestCase):
    def test_the_note_is_dated_by_its_last_commit_in_utc_like_the_index(self):
        with tempfile.TemporaryDirectory() as repo:
            note = os.path.join(repo, 'NEXT_SESSION.md')
            write(note, '# Handoff\n')
            env = {**os.environ, 'GIT_COMMITTER_DATE': '2026-11-24T01:02:03-06:00', 'GIT_AUTHOR_NAME': 't',
                   'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
            for cmd in (['init', '-q'], ['add', 'NEXT_SESSION.md'], ['commit', '-qm', 'note']):
                subprocess.run(['git', '-C', repo, *cmd], check=True, env=env)
            self.assertEqual(unreported.note_time(note), '2026-11-24T07:02:03Z')

    def test_a_lead_file_committed_after_the_index_dates_the_note(self):
        # The note is the index NEXT_SESSION.md plus one file per open lead in leads/ (2026-12-03): a lead
        # writing its own file updates the note, so the note's time is the last commit to either.
        with tempfile.TemporaryDirectory() as repo:
            note = os.path.join(repo, 'NEXT_SESSION.md')
            os.mkdir(os.path.join(repo, 'leads'))
            write(note, '# Handoff\n')
            base = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't',
                    'GIT_COMMITTER_EMAIL': 't@t'}
            subprocess.run(['git', '-C', repo, 'init', '-q'], check=True, env=base)
            for path, when in (('NEXT_SESSION.md', '2026-11-24T01:02:03-06:00'), ('leads/587.md', '2026-11-25T01:02:03-06:00')):
                write(os.path.join(repo, path), 'state\n', 'a')
                env = {**base, 'GIT_COMMITTER_DATE': when}
                subprocess.run(['git', '-C', repo, 'add', path], check=True, env=env)
                subprocess.run(['git', '-C', repo, 'commit', '-qm', path], check=True, env=env)
            write(os.path.join(repo, 'other.md'), 'not the note\n')
            env = {**base, 'GIT_COMMITTER_DATE': '2026-11-26T01:02:03-06:00'}
            subprocess.run(['git', '-C', repo, 'add', 'other.md'], check=True, env=env)
            subprocess.run(['git', '-C', repo, 'commit', '-qm', 'other'], check=True, env=env)
            self.assertEqual(unreported.note_time(note), '2026-11-25T07:02:03Z')

    def test_a_note_git_cannot_date_gives_none(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(unreported.note_time(os.path.join(folder, 'NEXT_SESSION.md')))


if __name__ == '__main__':
    unittest.main()
