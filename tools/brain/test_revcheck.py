"""revcheck.py: a merge into an integration branch that undoes an earlier ticket's merge (#323's "Never squash" incidents).

    python3 -I -m unittest discover -s tools/brain -p 'test_revcheck.py'
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import revcheck  # noqa: E402


def git(repo, *args):
    return subprocess.run(['git', '-C', repo, *args], check=True, capture_output=True, text=True).stdout.strip()


def write(repo, name, lines):
    with open(os.path.join(repo, name), 'w') as f:
        f.write(''.join(line + '\n' for line in lines))


class RevcheckTest(unittest.TestCase):
    """An integration branch with ticket A merged, then ticket B's branch made from a tree older than A's merge."""

    BASE = ['export const one = 1;', 'export const removedByA = 0;', 'export function legacyRemovedByA() { return 0; }']

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = self.repo = self.tmp.name
        git(r, 'init', '-q', '-b', 'main')
        git(r, 'config', 'user.email', 't@example.invalid')
        git(r, 'config', 'user.name', 't')
        write(r, 'a.ts', self.BASE)
        git(r, 'add', '.')
        git(r, 'commit', '-qm', 'base')
        git(r, 'checkout', '-qb', 'ticket-b')  # B starts here, before A's merge
        git(r, 'checkout', '-q', 'main')
        git(r, 'checkout', '-qb', 'ticket-a')
        write(r, 'a.ts', ['export const one = 1;', 'export const addedByA = true;', 'export function fromA() { return 2; }'])
        git(r, 'commit', '-qam', 'A')
        git(r, 'checkout', '-q', 'main')
        git(r, 'merge', '-q', '--no-ff', 'ticket-a', '-m', 'merge A')
        self.merge_a = git(r, 'rev-parse', 'HEAD')

    def tearDown(self):
        self.tmp.cleanup()

    def merge_b(self, lines):
        r = self.repo
        git(r, 'checkout', '-q', 'ticket-b')
        write(r, 'b.ts', ['export const b = 3;'])
        git(r, 'add', '.')
        git(r, 'commit', '-qm', 'B')
        git(r, 'checkout', '-q', 'main')
        git(r, 'merge', '-q', '--no-ff', 'ticket-b', '-m', 'merge B')
        if lines is not None:  # a squash from an old tree: A's lines go missing in the merge
            write(r, 'a.ts', lines)
            git(r, 'commit', '-q', '--amend', '-am', 'merge B')
        return git(r, 'rev-parse', 'HEAD')

    def test_flags_a_merge_that_removes_an_earlier_tickets_lines(self):
        new = self.merge_b(['export const one = 1;'])
        out = revcheck.undone(self.repo, new + '^1', new, [(self.merge_a, '326')])
        self.assertEqual(out, ['#326 a.ts: 2 of its added lines removed, 0 of its removed lines back'])

    def test_a_clean_merge_flags_nothing(self):
        new = self.merge_b(None)
        self.assertEqual(revcheck.undone(self.repo, new + '^1', new, [(self.merge_a, '326')]), [])

    def test_command_line_exits_1_on_a_finding(self):
        new = self.merge_b(['export const one = 1;'])
        run = subprocess.run([sys.executable, '-I', os.path.join(HERE, 'revcheck.py'), new + '^1', new, f'{self.merge_a}:326'],
                             cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(run.returncode, 1)
        self.assertIn('#326 a.ts', run.stdout)

    def main(self, *argv):
        """revcheck.main(argv) run from the repo, as the command line runs it: (exit code, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.repo), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = revcheck.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_the_lines_a_merge_brings_back_are_printed_under_their_ticket_and_file(self):
        new = self.merge_b(self.BASE)  # B's squash from the old tree restores what A removed
        code, out, _ = self.main(new + '^1', new, f'{self.merge_a}:326')
        self.assertEqual(code, 1)
        self.assertEqual(out, '#326 a.ts: 2 of its added lines removed, 2 of its removed lines back\n'
                              '    back: export const removedByA = 0;\n'
                              '    back: export function legacyRemovedByA() { return 0; }\n')

    def test_help_prints_the_docstring(self):
        for flag in ('--help', '-h'):
            code, out, err = self.main(flag)
            self.assertEqual((code, err), (0, ''), flag)
            self.assertEqual(out, revcheck.__doc__.strip() + '\n', flag)

    def test_an_unknown_flag_prints_one_usage_line(self):
        new = self.merge_b(None)
        code, out, err = self.main('--verbose', new + '^1', new, f'{self.merge_a}:326')
        self.assertEqual((code, out), (2, ''))
        self.assertEqual(err.count('\n'), 1, err)
        self.assertIn('--verbose', err)
        self.assertIn('usage: revcheck.py <before> <merge> <merge-sha:ticket>...', err)


if __name__ == '__main__':
    unittest.main()
