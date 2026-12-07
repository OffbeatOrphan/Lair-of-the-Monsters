"""The live docs describe real-use checks only (#273, ADR 0010): no live doc tells a session to record, top up, replay a
Recording, run a timed or grouped run, or use another retired command (retired.py; they live in tools/brain/archive/).
Upstream's old install pieces live in the archive of upstream pieces with a note, and nothing outside it points to where
they were (#572, the sort's answer 8).
    python3 -I -m unittest discover -s tools/brain -p 'test_live_docs.py'
"""
import os
import re
import subprocess
import unittest

import apprepo
import retired

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))


class RetiredWordsTest(unittest.TestCase):
    def test_a_retired_command_is_found_with_its_file_and_line(self):
        text = 'Intro.\nThen run `python3 -I tools/brain/brainrun.py record --name x --store s --list l`.\nDone.\n'
        self.assertEqual(retired.retired_lines('RUNBOOK.md', text),
                         ['RUNBOOK.md:2: brainrun.py record (a retired command)'])

    def test_each_retired_command_and_step_is_found(self):
        for line in ('brainrun.py run --name baseline', 'brainrun.py smoke --store x', 'preflight --for record',
                     'preflight --for run --store s', 'check --run <run folder>', 'pool.py draw --test t',
                     'pool.py check-ids', 'build_page.py <run folder>', 'Top it up with the record command',
                     'a top-up asks again', 'one grouped run', 'each halving run', 'run --no-wait'):
            with self.subTest(line=line):
                self.assertEqual(len(retired.retired_lines('d.md', line)), 1, line)

    def test_the_live_commands_and_the_archive_pointer_pass(self):
        text = ('Run `brainrun.py check --quick --rebuild-image`, `brainrun.py drill --title tt1`, `brainrun.py preflight`.\n'
                'The retired recording path is in tools/brain/archive/README.md (ADR 0010).\n'
                'A run of a quick check, the runs root and run folders stay.\n')
        self.assertEqual(retired.retired_lines('d.md', text), [])


class LiveDocsTest(unittest.TestCase):
    def test_no_live_doc_describes_a_retired_command(self):
        found = []
        for rel in retired.LIVE_DOCS:
            with open(os.path.join(REPO, rel)) as f:
                found += retired.retired_lines(rel, f.read())
        self.assertEqual(found, [], 'a live doc describes a retired command again (ADR 0010; the archive keeps them):\n'
                         + '\n'.join(found))


# upstream's install pieces, moved by #572 from the repo's root to the archive of upstream pieces, keeping their own paths
OLD_INSTALL = 'docs/upstream/install/'
MOVED = ('INSTALLATION.md', 'SETUP.md', 'auto-installers/README.md', 'auto-installers/auto-install-LAN-Mac-Linux.sh',
         'auto-installers/auto-install-LAN-Windows.ps1', 'auto-installers/auto-install-localhost-Mac-Linux.sh',
         'auto-installers/auto-install-localhost-Windows.ps1')
# where they were: the auto-installers' folder or a script's name, or a section of the old guides
WHERE_THEY_WERE = re.compile(r'auto-installers/|auto-install-(?:LAN|localhost)|(?:INSTALLATION|SETUP)\.md#')


def tracked():
    out = subprocess.run(['git', 'ls-files', '-z'], cwd=REPO, capture_output=True, text=True, check=True, timeout=30)
    return [p for p in out.stdout.split('\0') if p]


class OldInstallPiecesTest(unittest.TestCase):
    def test_each_old_install_piece_is_in_the_archive_and_the_note_names_it_and_why(self):
        files = set(tracked())
        with open(os.path.join(REPO, OLD_INSTALL, 'README.md')) as f:
            note = f.read()
        for rel in MOVED:
            with self.subTest(rel=rel):
                self.assertIn(OLD_INSTALL + rel, files)
                self.assertIn(f'`{rel}`', note)
        self.assertFalse([p for p in files if p.startswith('auto-installers/')], 'the auto-installers are archived')
        self.assertIn('Why they went', note)

    def test_no_tracked_file_outside_the_archive_points_to_the_old_install_pieces(self):
        found = []
        for rel in tracked():
            if rel.startswith('docs/upstream/') or rel == 'tools/brain/test_live_docs.py':  # the archive, and this test
                continue
            try:
                with open(os.path.join(REPO, rel), encoding='utf-8') as f:
                    text = f.read()
            except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
                continue
            for n, line in enumerate(text.splitlines(), 1):
                found += [f'{rel}:{n}: {m.group(0)}' for m in WHERE_THEY_WERE.finditer(line)]
        self.assertEqual(found, [], 'points to an old install piece where it was (#572: it is in '
                         + OLD_INSTALL + '):\n' + '\n'.join(found))

    def test_the_two_pointers_send_a_reader_to_the_release_page(self):
        for rel in ('INSTALLATION.md', 'SETUP.md'):
            with self.subTest(rel=rel):
                with open(os.path.join(apprepo.APP, rel)) as f:
                    text = f.read()
                for words in ('Release page', 'Linux', 'Docker already installed', 'install line', 'removal line'):
                    self.assertIn(words, text)
                self.assertLess(len(text.splitlines()), 40, 'a pointer is a few lines; the full guide is #522')


if __name__ == '__main__':
    unittest.main()
