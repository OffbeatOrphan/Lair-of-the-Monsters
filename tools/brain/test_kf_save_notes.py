"""Tests for kf-save-notes (#665): it commits and pushes only the notes files a session names. Real git on throwaway repos.
    python3 -I -m unittest discover -s tools/brain -p 'test_kf_save_notes.py'
"""
import os
import re
import shutil
import subprocess
import unittest

from test_backup import GIT_ID, git
from test_settings import tempdir

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'kf-save-notes')


class SaveNotesTest(unittest.TestCase):
    def setUp(self):
        self.home = tempdir(self)
        self.origin = os.path.join(self.home, 'origin.git')
        self.notes = os.path.join(self.home, 'kaijuflow-notes')
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', self.origin], check=True)
        subprocess.run(['git', 'clone', '-q', self.origin, self.notes], check=True, capture_output=True)
        git(self.notes, 'checkout', '-q', '-B', 'main')
        self.env = dict(os.environ, HOME=self.home, KF_NOTES=self.notes, GIT_CONFIG_GLOBAL=os.devnull, **GIT_ID)
        for rel in ('NEXT_SESSION.md', 'leads/1.md', 'leads/2.md', 'leads/3.md'):
            self.write(rel, f'{rel} at the start\n')
        git(self.notes, 'add', '-A')
        git(self.notes, 'commit', '-qm', 'start')
        git(self.notes, 'push', '-q', 'origin', 'main')

    def write(self, rel, text, root=None):
        path = os.path.join(root or self.notes, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)

    def read(self, rel):
        with open(os.path.join(self.notes, rel)) as f:
            return f.read()

    def save(self, *args, cwd=None):
        return subprocess.run([SCRIPT, *args], env=self.env, cwd=cwd or self.home, capture_output=True, text=True, timeout=60)

    def status(self):
        return git(self.notes, 'status', '--porcelain', '--untracked-files=all').splitlines()

    def pushed(self, rel):
        return git(self.origin, 'show', f'main:{rel}')

    def in_last_commit(self):
        return sorted(git(self.origin, 'show', '--format=', '--name-only', '--no-renames', 'main').split())

    def others_at_work(self):
        """Another session's edits: one staged, one not, one new file. Returns what git status says of them."""
        self.write('leads/2.md', 'another lead, staged\n')
        git(self.notes, 'add', 'leads/2.md')
        self.write('leads/3.md', 'another lead, half written\n')
        self.write('build-9/report.md', 'another session, new\n')
        return ['M  leads/2.md', ' M leads/3.md', '?? build-9/report.md']

    def from_another_machine(self, rel, text):
        other = os.path.join(self.home, 'other')
        subprocess.run(['git', 'clone', '-q', self.origin, other], check=True, capture_output=True)
        self.write(rel, text, other)
        git(other, 'add', '-A')
        git(other, 'commit', '-qm', 'from another machine')
        git(other, 'push', '-q', 'origin', 'main')

    def test_only_the_named_files_are_pushed_and_other_edits_stay_as_they_were(self):
        others = self.others_at_work()
        self.write('leads/1.md', 'mine\n')
        self.write('build-1/a report.md', 'mine, new\n')
        r = self.save('#1: a step done', 'leads/1.md', os.path.join(self.notes, 'build-1/a report.md'))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.pushed('leads/1.md'), self.pushed('build-1/a report.md')), ('mine\n', 'mine, new\n'))
        self.assertEqual(git(self.origin, 'log', '-1', '--format=%s', 'main').strip(), '#1: a step done')
        self.assertEqual(self.pushed('leads/2.md'), 'leads/2.md at the start\n')
        self.assertEqual(self.status(), others)
        self.assertEqual(self.read('leads/3.md'), 'another lead, half written\n')

    def test_a_finished_leads_removed_file_is_saved_as_removed(self):
        others = self.others_at_work()
        for how in ('rm', 'git rm'):
            self.write('leads/1.md', 'x\n')
            self.assertEqual(self.save('again', 'leads/1.md').returncode, 0)
            if how == 'rm':
                os.remove(os.path.join(self.notes, 'leads/1.md'))
            else:
                git(self.notes, 'rm', '-q', 'leads/1.md')
            r = self.save('#1 done', 'leads/1.md')
            self.assertEqual((r.returncode, self.in_last_commit()), (0, ['leads/1.md']), r.stderr)
            self.assertEqual(self.status(), others)

    def test_a_failed_push_says_why_and_that_nothing_is_lost_and_the_next_run_pushes_it(self):
        others = self.others_at_work()
        self.write('leads/1.md', 'mine\n')
        away = self.origin + '.away'
        shutil.move(self.origin, away)
        r = self.save('#1: saved', 'leads/1.md')
        self.assertEqual(r.returncode, 1)
        for words in ('not pushed', 'Nothing was lost', 'origin.git'):
            self.assertIn(words, r.stderr)
        self.assertEqual((self.read('leads/1.md'), self.status()), ('mine\n', others))
        shutil.move(away, self.origin)
        r = self.save('#1: saved', 'leads/1.md')  # nothing new to commit, one commit to push
        self.assertEqual((r.returncode, self.pushed('leads/1.md')), (0, 'mine\n'), r.stderr)

    def test_a_removal_that_could_not_be_pushed_is_pushed_by_the_same_line(self):
        os.remove(os.path.join(self.notes, 'leads/1.md'))
        self.write('NEXT_SESSION.md', 'without #1\n')
        away = self.origin + '.away'
        shutil.move(self.origin, away)
        self.assertEqual(self.save('#1 done', 'leads/1.md', 'NEXT_SESSION.md').returncode, 1)
        shutil.move(away, self.origin)
        self.write('NEXT_SESSION.md', 'without #1, again\n')
        r = self.save('#1 done', 'leads/1.md', 'NEXT_SESSION.md')
        self.assertEqual((r.returncode, self.pushed('NEXT_SESSION.md')), (0, 'without #1, again\n'), r.stderr)
        self.assertEqual(git(self.origin, 'ls-tree', '--name-only', 'main', '--', 'leads/1.md'), '')

    def test_a_push_github_refuses_says_nothing_is_lost(self):
        hook = os.path.join(self.origin, 'hooks', 'pre-receive')
        self.write('hooks/pre-receive', '#!/bin/sh\necho "file too big" >&2\nexit 1\n', self.origin)
        os.chmod(hook, 0o755)
        self.write('leads/1.md', 'mine\n')
        r = self.save('#1', 'leads/1.md')
        self.assertEqual(r.returncode, 1)
        self.assertIn('file too big', r.stderr)
        self.assertIn('Nothing was lost', r.stderr)

    def test_a_push_from_another_machine_is_taken_in_first(self):
        self.from_another_machine('leads/4.md', 'theirs\n')
        self.write('leads/3.md', 'another lead, half written\n')
        self.write('leads/1.md', 'mine\n')
        r = self.save('#1', 'leads/1.md')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.pushed('leads/1.md'), self.pushed('leads/4.md')), ('mine\n', 'theirs\n'))
        self.assertEqual((self.status(), self.read('leads/3.md')), ([' M leads/3.md'], 'another lead, half written\n'))

    def test_another_machines_push_is_taken_in_with_files_staged_and_they_stay_staged(self):
        others = self.others_at_work()
        git(self.notes, 'rm', '-q', '--cached', 'NEXT_SESSION.md')  # a staged removal
        self.write('leads/5.md', 'another lead, staged new\n')
        git(self.notes, 'add', 'leads/5.md')
        self.from_another_machine('leads/4.md', 'theirs\n')
        self.write('leads/1.md', 'mine\n')
        before, staged = self.status(), git(self.notes, 'diff', '--cached', '--', 'NEXT_SESSION.md', 'leads/2.md', 'leads/5.md')
        self.assertTrue(set(others) < set(before))
        r = self.save('#1', 'leads/1.md')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.pushed('leads/1.md'), self.pushed('leads/4.md'), self.read('leads/4.md')), ('mine\n', 'theirs\n', 'theirs\n'))
        self.assertEqual(self.pushed('leads/2.md'), 'leads/2.md at the start\n')
        self.assertEqual(self.status(), [line for line in before if line != ' M leads/1.md'])
        self.assertEqual(git(self.notes, 'diff', '--cached'), staged)

    def test_another_machines_change_to_a_staged_file_is_refused_and_it_stays_staged(self):
        self.from_another_machine('leads/2.md', 'theirs\n')
        others = self.others_at_work()
        self.write('leads/1.md', 'mine\n')
        r = self.save('#1', 'leads/1.md')
        self.assertEqual(r.returncode, 1)
        self.assertIn('Nothing was lost', r.stderr)
        self.assertEqual((self.read('leads/2.md'), self.status()), ('another lead, staged\n', others))

    def test_another_machines_file_named_as_a_folder_with_a_new_file_here_is_refused(self):
        self.from_another_machine('q', 'theirs\n')
        for add in (['add'], ['add', '--intent-to-add']):
            for mine in (True, False):  # a merge, then a plain fast-forward
                with self.subTest(add=add, mine=mine):
                    git(self.notes, 'reset', '-q', '--hard', 'HEAD' if mine else 'origin/main~1')
                    self.write('q/r/a', 'another lead, new\n')
                    git(self.notes, *add, 'q/r/a')
                    if mine:
                        self.write('leads/1.md', f'mine {add}\n')
                    before = git(self.notes, 'ls-files', '-s')
                    r = self.save('#1', 'leads/1.md')
                    self.assertEqual(r.returncode, 1, r.stdout)
                    for words in ('q/r/a', 'Nothing was lost'):
                        self.assertIn(words, r.stderr)
                    self.assertEqual(self.read('q/r/a'), 'another lead, new\n')
                    self.assertEqual(git(self.notes, 'ls-files', '-s', 'q'), ''.join(x + '\n' for x in before.splitlines() if x.endswith('q/r/a')))

    def test_a_file_name_that_is_not_utf8_does_not_stop_a_save(self):
        self.from_another_machine('leads/4.md', 'theirs\n')
        with open(os.fsencode(self.notes) + b'/odd-\xff', 'w') as f:
            f.write('another lead, new\n')
        git(self.notes, 'add', '-A')
        self.write('leads/1.md', 'mine\n')
        r = self.save('#1', 'leads/1.md')
        self.assertEqual((r.returncode, self.pushed('leads/1.md')), (0, 'mine\n'), r.stderr)

    def right_after_the_trial_merge(self, do):
        """A git that, the first time a trial merge ends, runs the shell line `do`: what another session does in that moment."""
        real = shutil.which('git')
        self.write('bin/git', f'''#!/bin/sh
{real} "$@"; code=$?
case " $* " in *" merge-tree "*) if mkdir "{self.home}/moved" 2>/dev/null; then ({do}) >/dev/null 2>&1 || touch "{self.home}/failed"; fi;; esac
exit $code
''', self.home)
        os.chmod(os.path.join(self.home, 'bin/git'), 0o755)
        self.env['PATH'] = os.path.join(self.home, 'bin') + os.pathsep + self.env['PATH']

    def test_a_commit_made_here_during_the_save_is_never_undone(self):
        self.from_another_machine('leads/4.md', 'theirs\n')
        self.write('leads/1.md', 'mine\n')
        self.right_after_the_trial_merge(f'cd {self.notes} && echo by hand > leads/3.md && git commit -qm hand leads/3.md')
        r = self.save('#1', 'leads/1.md')
        self.assertEqual((os.path.exists(self.home + '/moved'), os.path.exists(self.home + '/failed')), (True, False))
        self.assertEqual((r.returncode, self.read('leads/3.md')), (1, 'by hand\n'), r.stdout)
        self.assertIn('Nothing was lost', r.stderr)
        self.assertEqual(self.save('#1', 'leads/1.md').returncode, 0)  # the same line again
        self.assertEqual([self.pushed(f'leads/{n}.md') for n in (1, 3, 4)], ['mine\n', 'by hand\n', 'theirs\n'])

    def test_a_second_push_fetched_during_the_save_is_never_undone(self):
        self.from_another_machine('leads/4.md', 'theirs\n')
        self.write('leads/1.md', 'mine\n')
        self.right_after_the_trial_merge(f'cd {self.home}/other && echo second > leads/3.md && git commit -qm second leads/3.md'
                                         f' && git push -q origin main && git -C {self.notes} fetch -q origin main')
        r = self.save('#1', 'leads/1.md')
        self.assertEqual((os.path.exists(self.home + '/moved'), os.path.exists(self.home + '/failed')), (True, False))
        self.assertEqual((r.returncode, self.pushed('leads/3.md')), (1, 'second\n'), r.stdout)
        self.assertIn('Nothing was lost', r.stderr)
        self.assertEqual(self.save('#1', 'leads/1.md').returncode, 0)
        self.assertEqual([self.pushed(f'leads/{n}.md') for n in (1, 3, 4)], ['mine\n', 'second\n', 'theirs\n'])

    def test_a_clash_with_another_machine_touches_no_file_and_says_so(self):
        self.from_another_machine('leads/1.md', 'theirs\n')
        others = self.others_at_work()
        self.write('leads/1.md', 'mine\n')
        r = self.save('#1', 'leads/1.md')
        self.assertEqual(r.returncode, 1)
        for words in ('leads/1.md', 'Nothing was lost'):
            self.assertIn(words, r.stderr)
        self.assertEqual((self.read('leads/1.md'), self.status(), self.pushed('leads/1.md')), ('mine\n', others, 'theirs\n'))

    def test_another_machines_change_to_a_file_being_edited_here_is_refused(self):
        self.from_another_machine('leads/3.md', 'theirs\n')
        self.write('leads/3.md', 'another lead, half written\n')
        self.write('leads/1.md', 'mine\n')
        r = self.save('#1', 'leads/1.md')
        self.assertEqual(r.returncode, 1)
        self.assertIn('Nothing was lost', r.stderr)
        self.assertEqual((self.read('leads/3.md'), self.status()), ('another lead, half written\n', [' M leads/3.md']))

    def test_what_it_refuses_changes_nothing(self):
        others = self.others_at_work()
        self.write('brain-runs/x/report.md', 'a check\n')
        self.write('diagnosis/cases/x/case.json', 'a Case log\n')
        self.write('outside.md', 'x\n', self.home)
        before = git(self.notes, 'rev-parse', 'HEAD')
        for args, why in ((('msg', 'leads'), 'a folder'), (('msg', '.'), 'a folder'), (('msg', 'leads/none.md'), 'no such file'),
                          (('msg', 'leads/*.md'), 'no such file'), (('msg', '../outside.md'), 'not in'),
                          (('msg', 'brain-runs/x/report.md'), 'backup.sh'), (('msg', 'diagnosis/cases/x/case.json'), 'backup.sh'),
                          (('msg',), 'Usage'), ((), 'Usage'),
                          (('leads/2.md', 'leads/3.md'), 'message')):  # the message forgotten
            r = self.save(*args)
            self.assertEqual(r.returncode, 2, args)
            self.assertIn(why, r.stderr, args)
        git(self.notes, 'checkout', '-q', '-b', 'side')
        self.assertEqual(self.save('msg', 'leads/3.md').returncode, 2)
        git(self.notes, 'checkout', '-q', 'main')
        self.assertEqual(git(self.notes, 'rev-parse', 'HEAD'), before)
        self.assertEqual(self.status(), others[:2] + ['?? brain-runs/x/report.md'] + others[2:] + ['?? diagnosis/cases/x/case.json'])

    def test_every_folder_backup_sh_looks_for_keys_in_is_refused(self):
        with open(os.path.join(os.path.dirname(SCRIPT), 'backup.sh')) as f:
            dirs = re.search(r'^dirs=\((.+)\)$', f.read(), re.M).group(1).split()
        self.assertIn('brain-runs', dirs)
        for d in dirs:
            self.write(f'{d}/x/file.json', 'a check\n')
            r = self.save('msg', f'{d}/x/file.json')
            self.assertEqual(r.returncode, 2, d)
            self.assertIn('backup.sh', r.stderr, d)

    def test_two_sessions_saving_at_once_both_get_in(self):
        rels = [f'build-{i}/report.md' for i in range(6)]
        for rel in rels:
            self.write(rel, rel)
        runs = [subprocess.Popen([SCRIPT, rel + ' saved', rel], env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                for rel in rels]
        for p in runs:
            _, err = p.communicate(timeout=60)
            self.assertEqual(p.returncode, 0, err)
        for rel in rels:
            self.assertEqual(self.pushed(rel), rel)


if __name__ == '__main__':
    unittest.main()
