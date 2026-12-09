"""Tests for `kf_pretest.py` (#796): a builder's new commit is tested on the test machine before anyone asks, and its
answer is kept as kf-suite-lock's are. The real job runs against a stand-in test machine (`kf-remote-test` on PATH, no
ssh) and real git worktrees of a repo with a stand-in origin; the builder's real `kf-suite-lock` reads the answer.

    python3 -I -m unittest discover -s tools/brain -p 'test_kf_pretest.py'
"""
import fcntl
import os
import shutil
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
# systemd-run --user --scope [-q] [--unit=X]... <command>: runs the command, without a scope.
SYSTEMD_RUN = '''#!/usr/bin/env bash
while [ "${1#-}" != "$1" ]; do shift; done
exec "$@"
'''
# Copies the real one (tools/brain/kf-remote-test). `--state`: one line of numbers (free slots, the VM's threads, load and
# memory available, the host's load and memory available). `--if-free <commit> -- <command>`: 73 when all its slots are
# taken, 75 when it does not answer, 70 when its checkout or npm ci failed, 255 when the connection was lost mid-run, else
# the command's own code. ~/remote-state says which; ~/remote-numbers holds --state's line; ~/remote-code the command's
# code; ~/remote-wait makes a run wait until that file is gone. Every call is written to ~/remote-asked.
FREE = 'slots=3 vmcpus=6 vmload=0.20 vmmem=18500 hostload=1.10 hostmem=9000'
REMOTE = '''#!/usr/bin/env bash
echo "$*" >> "$HOME/remote-asked"
state=$(cat "$HOME/remote-state" 2>/dev/null || echo free)
if [ "$1" = --state ]; then
  [ "$state" = down ] && { echo "kf-remote-test: the test machine does not answer" >&2; exit 75; }
  cat "$HOME/remote-numbers" 2>/dev/null || echo '%s'
  exit 0
fi
[ "$1" = --if-free ] && shift
[ $# -ge 3 ] && [ "$2" = -- ] || exit 2
git rev-parse --verify -q "$1^{commit}" >/dev/null || { echo "kf-remote-test: no commit '$1'" >&2; exit 2; }
case $state in
  down) echo "kf-remote-test: could not send $1 to the VM" >&2; exit 75;;
  taken) echo "kf-remote-test: all the VM's slots are taken" >&2; exit 73;;
  noci) echo "kf-remote-test: npm ci failed in the VM" >&2; exit 70;;
  lost) echo "kf-remote-test: the connection to the VM was lost (exit 255)" >&2; exit 255;;
esac
echo "kf-remote-test: $(git log -1 --format=%%h "$1") on the stand-in" >&2
while [ -e "$HOME/remote-wait" ]; do sleep 0.1; done
echo "ran there: $3"
exit "$(cat "$HOME/remote-code" 2>/dev/null || echo 0)"
''' % FREE


class Pretest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.realpath(tmp.name)
        self.addCleanup(self.settle)  # before the folder goes
        # This computer's own kf-remote-test is never reached: only the stand-in's folder holds one.
        path = [d for d in os.environ['PATH'].split(':') if d and not os.path.exists(os.path.join(d, 'kf-remote-test'))]
        self.env = dict(os.environ, HOME=self.home, PATH=':'.join([f'{self.home}/bin', *path]), GIT_CONFIG_GLOBAL='/dev/null',
                        **{f'GIT_{who}_{what}': 'test@example.invalid' for who in ('AUTHOR', 'COMMITTER') for what in ('NAME', 'EMAIL')})
        for name in ('KF_REMOTE', 'KF_RESULTS', 'KF_PRETEST'):
            self.env.pop(name, None)
        for name, text in (('systemd-run', SYSTEMD_RUN), ('journalctl', '#!/bin/sh\n'), ('kf-remote-test', REMOTE)):
            os.chmod(self.write(f'bin/{name}', text), 0o755)
        self.main = f'{self.home}/code/KaijuFlow'
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', f'{self.home}/origin.git'], env=self.env, check=True)
        self.write('code/KaijuFlow/package.json', '{"scripts": {%s}}' % ', '.join(
            f'"{s}": "echo ran here: {s}"' for s in ('check', 'test:a4', 'test:integration')))
        os.makedirs(f'{self.main}/scripts')
        shutil.copy(f'{REPO}/scripts/big-test.mjs', f'{self.main}/scripts/big-test.mjs')
        self.write('code/KaijuFlow/src/app.txt', 'app\n')
        self.write('code/KaijuFlow/tools/tool.txt', 'tool\n')
        self.git(self.main, 'init', '-q', '-b', 'main')
        self.git(self.main, 'add', '-A')
        self.git(self.main, 'commit', '-q', '-m', 'main')
        self.git(self.main, 'remote', 'add', 'origin', f'{self.home}/origin.git')
        self.git(self.main, 'push', '-q', 'origin', 'main')
        self.git(self.main, 'fetch', '-q', 'origin')
        self.wt = self.worktree('KF-wt-work', 'work')

    def settle(self):
        """Waits until every run the job started has ended (its lock let go)."""
        runs = f'{self.home}/.local/share/kf-run/pretest/runs'
        end = time.time() + 30
        for name in os.listdir(runs) if os.path.isdir(runs) else []:
            if not name.endswith('.lock'):
                continue
            try:
                with open(os.path.join(runs, name)) as f:
                    while time.time() < end:
                        try:
                            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            break
                        except BlockingIOError:
                            time.sleep(0.1)
            except FileNotFoundError:
                pass

    def write(self, path, text):
        path = os.path.join(self.home, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)
        return path

    def git(self, folder, *argv):
        return subprocess.run(['git', *argv], cwd=folder, env=self.env, check=True, capture_output=True,
                              text=True).stdout.strip()

    def worktree(self, name, branch, start='main'):
        folder = f'{self.home}/code/{name}'
        self.git(self.main, 'worktree', 'add', '-q', '-b', branch, folder, start)
        return folder

    def commit(self, folder, path, text):
        """A new commit in `folder` that writes `path`; its sha."""
        with open(os.path.join(folder, path), 'w') as f:
            f.write(text)
        self.git(folder, 'add', '-A')
        self.git(folder, 'commit', '-q', '-m', f'change {path}')
        return self.git(folder, 'rev-parse', 'HEAD')

    def tick(self, env=None):
        done = subprocess.run(['python3', '-I', f'{HERE}/kf_pretest.py', 'tick'], env={**self.env, **(env or {})},
                              cwd=self.home, capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stderr), (0, ''), done.stdout)
        return done

    def logged(self):
        try:
            with open(f'{self.home}/.local/share/kf-run/pretest.log') as f:
                return f.read()
        except FileNotFoundError:
            return ''

    def wait_log(self, words, times=1):
        """Waits until the job's log says `words` `times` times (its runs go on in the background)."""
        end = time.time() + 30
        while self.logged().count(words) < times:
            self.assertLess(time.time(), end, f'never logged {words!r}:\n{self.logged()}')
            time.sleep(0.1)

    def asked(self):
        """What the test machine was asked since the last look."""
        try:
            with open(f'{self.home}/remote-asked') as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []
        finally:
            if os.path.exists(f'{self.home}/remote-asked'):
                os.remove(f'{self.home}/remote-asked')

    def lock(self, command, folder):
        """The builder's own kf-suite-lock in `folder`."""
        with tempfile.TemporaryFile('w+') as out, tempfile.TemporaryFile('w+') as err:
            code = subprocess.run([f'{HERE}/kf-suite-lock', command], env=self.env, cwd=folder, stdout=out,
                                  stderr=err).returncode
            out.seek(0), err.seek(0)
            return subprocess.CompletedProcess(command, code, out.read(), err.read())

    def test_a_new_commits_check_is_tested_there_and_read_by_the_builders_own_run(self):
        self.tick()  # the first look
        sha = self.commit(self.wt, 'src/app.txt', 'new\n')
        self.tick()
        self.wait_log('passed')
        self.assertEqual(self.asked(), ['--state', f'--if-free {sha} -- npm run check'])
        run = self.lock('npm run check', self.wt)
        self.assertEqual(run.returncode, 0, run)
        self.assertIn(f'npm run check passed on {sha[:7]} at ', run.stdout)
        self.assertIn('on the test machine', run.stdout)
        self.assertEqual(self.asked(), [])

    def test_each_of_kf_merges_tests_goes_there_one_a_minute(self):
        self.tick()
        sha = self.commit(self.wt, 'src/app.txt', 'new\n')
        for n in (1, 2, 3):
            self.tick()
            self.wait_log('passed', n)
        self.tick()
        self.assertEqual(self.asked(), ['--state', f'--if-free {sha} -- npm run check', '--state',
                                        f'--if-free {sha} -- npm run test:a4', '--state',
                                        f'--if-free {sha} -- npm run test:integration'])

    def test_a_change_to_only_our_tools_skips_test_integration_as_kf_merge_does(self):
        self.tick()
        sha = self.commit(self.wt, 'tools/tool.txt', 'new\n')
        for n in (1, 2):
            self.tick()
            self.wait_log('passed', n)
        self.tick()
        self.assertEqual(self.asked(), ['--state', f'--if-free {sha} -- npm run check', '--state',
                                        f'--if-free {sha} -- npm run test:a4'])

    def main_moves(self, path, text):
        """main gets a commit on GitHub (the stand-in origin), as kf-merge's push does; its sha."""
        sha = self.commit(self.main, path, text)
        self.git(self.main, 'push', '-q', 'origin', 'main')
        return sha

    def test_a_branch_behind_main_is_tested_merged_with_mains_newest_and_the_merge_reads_the_answer(self):
        self.tick()
        sha = self.commit(self.wt, 'src/app.txt', 'new\n')
        base = self.main_moves('tools/tool.txt', 'main moved\n')
        self.tick()
        self.wait_log('passed')
        [_, sent] = self.asked()
        tested = sent.split()[1]
        self.assertEqual(sent, f'--if-free {tested} -- npm run check')
        self.assertEqual(self.git(self.wt, 'rev-parse', f'{tested}^1', f'{tested}^2').split(), [base, sha])
        # The builder merges main in, as their brief says, and pushes: the same files, so their own run reads the answer.
        self.git(self.wt, 'fetch', '-q', 'origin')
        self.git(self.wt, 'merge', '-q', '--no-edit', 'origin/main')
        self.assertEqual(self.git(self.wt, 'rev-parse', 'HEAD^{tree}'), self.git(self.wt, 'rev-parse', f'{tested}^{{tree}}'))
        run = self.lock('npm run check', self.wt)
        self.assertEqual(run.returncode, 0, run)
        self.assertIn(f'npm run check passed on {tested[:7]} at ', run.stdout)
        self.tick()  # its merge commit is the same files: the next test, not the check again
        self.wait_log('passed', 2)
        self.assertEqual(self.asked(), ['--state', f'--if-free {self.git(self.wt, "rev-parse", "HEAD")} -- npm run test:a4'])

    def test_a_branch_that_clashes_with_main_is_tested_as_it_is(self):
        self.tick()
        sha = self.commit(self.wt, 'src/app.txt', 'mine\n')
        self.main_moves('src/app.txt', 'theirs\n')
        self.tick()
        self.wait_log('passed')
        self.assertEqual(self.asked(), ['--state', f'--if-free {sha} -- npm run check'])
        self.assertIn('does not merge with main', self.logged())

    def test_only_a_clean_branch_is_tested_and_never_mains_checkout_kf_merges_folders_or_a_detached_one(self):
        merging = self.worktree('KF-merge/check', 'merging')
        detached = self.worktree('KF-wt-detached', 'gone')
        self.git(detached, 'switch', '-q', '--detach')
        self.tick()
        self.commit(self.main, 'src/app.txt', 'main, not pushed\n')
        self.commit(merging, 'src/app.txt', 'merging\n')
        self.commit(detached, 'src/app.txt', 'detached\n')
        sha = self.commit(self.wt, 'src/app.txt', 'new\n')
        self.write('code/KF-wt-work/notes.txt', 'not committed\n')
        self.tick()
        self.assertEqual(self.asked(), [])  # nothing to test: the machine was not even asked how busy it is
        os.remove(f'{self.wt}/notes.txt')
        self.tick()
        self.wait_log('passed')
        self.tick()
        self.wait_log('passed', 2)
        self.assertEqual(self.asked(), ['--state', f'--if-free {sha} -- npm run check', '--state',
                                        f'--if-free {sha} -- npm run test:a4'])

    def test_one_slot_stays_free_and_a_busy_test_machine_gets_nothing_as_kf_suite_lock_judges_it(self):
        self.tick()
        sha = self.commit(self.wt, 'src/app.txt', 'new\n')
        for numbers, why in (('slots=1 vmcpus=6 vmload=0.20 vmmem=18500 hostload=1.10 hostmem=9000', 'only 1 of its slots are free'),
                             ('slots=3 vmcpus=6 vmload=0.20 vmmem=18500 hostload=9.50 hostmem=9000', 'working hard'),
                             ('slots=3 vmcpus=6 vmload=0.20 vmmem=4000 hostload=1.10 hostmem=9000', 'short of memory')):
            with self.subTest(why):
                self.write('remote-numbers', numbers + '\n')
                self.tick()
                self.tick()
                self.assertEqual(self.asked(), ['--state', '--state'])
                self.assertEqual(self.logged().count(why), 1)  # said once, not each minute
        self.write('remote-state', 'down')
        self.tick()
        self.assertEqual(self.asked(), ['--state'])
        self.assertIn('it does not answer', self.logged())
        self.assertNotIn('ran here', self.logged())
        os.remove(f'{self.home}/remote-state')
        self.write('remote-numbers', 'slots=2 vmcpus=6 vmload=0.20 vmmem=18500 hostload=1.10 hostmem=9000\n')
        self.tick()
        self.wait_log('passed')
        self.assertEqual(self.asked(), ['--state', f'--if-free {sha} -- npm run check'])

    def kept_trees(self):
        return sorted(os.listdir(f'{self.home}/.local/share/kf-run/results')) if os.path.isdir(
            f'{self.home}/.local/share/kf-run/results') else []

    def test_a_newer_commit_stops_the_run_going_on_the_older_one(self):
        self.tick()
        self.write('remote-wait', '')
        old = self.commit(self.wt, 'src/app.txt', 'old\n')
        self.tick()
        self.wait_log('sent to the test machine')
        new = self.commit(self.wt, 'src/app.txt', 'new\n')
        self.tick()
        self.wait_log('stopped')
        os.remove(f'{self.home}/remote-wait')
        self.wait_log('passed')
        self.assertEqual([a for a in self.asked() if a != '--state'],
                         [f'--if-free {old} -- npm run check', f'--if-free {new} -- npm run check'])
        self.assertEqual(self.kept_trees(), [self.git(self.wt, 'rev-parse', 'HEAD^{tree}')])  # nothing kept of the old one
        self.assertIn(f'npm run check on {old[:7]} stopped', self.logged())

    def test_a_newer_commit_replaces_an_older_one_waiting(self):
        self.tick()
        self.write('remote-numbers', 'slots=1 vmcpus=6 vmload=0.20 vmmem=18500 hostload=1.10 hostmem=9000\n')
        self.commit(self.wt, 'src/app.txt', 'old\n')
        self.tick()
        new = self.commit(self.wt, 'src/app.txt', 'new\n')
        os.remove(f'{self.home}/remote-numbers')
        self.tick()
        self.wait_log('passed')
        self.tick()
        self.wait_log('passed', 2)
        self.assertEqual([a for a in self.asked() if a != '--state'],
                         [f'--if-free {new} -- npm run check', f'--if-free {new} -- npm run test:a4'])

    def test_merging_main_in_while_its_merge_is_tested_stops_nothing_as_the_files_are_the_same(self):
        self.tick()
        self.write('remote-wait', '')
        self.commit(self.wt, 'src/app.txt', 'new\n')
        self.main_moves('tools/tool.txt', 'main moved\n')
        self.tick()
        self.wait_log('sent to the test machine')
        self.git(self.wt, 'fetch', '-q', 'origin')
        self.git(self.wt, 'merge', '-q', '--no-edit', 'origin/main')
        self.tick()
        os.remove(f'{self.home}/remote-wait')
        self.wait_log('passed', 2)  # the check, and test:a4 that the look after the merge started
        self.assertNotIn('stopped', self.logged())
        self.assertEqual(len([a for a in self.asked() if a.endswith('npm run check')]), 1)

    def test_a_run_that_could_not_start_there_is_not_kept_and_is_tried_again_three_times(self):
        self.tick()
        sha = self.commit(self.wt, 'src/app.txt', 'new\n')
        self.write('remote-state', 'taken')  # all its slots taken meanwhile: tried again, as often as it takes
        for n in (1, 2, 3, 4):
            self.tick()
            self.wait_log('did not run there (73)', n)
        self.write('remote-state', 'noci')
        for n in (1, 2, 3):
            self.tick()
            self.wait_log('did not run there (70)', n)
        os.remove(f'{self.home}/remote-state')
        self.tick()  # the third try's end: given up, and the next test goes
        self.wait_log('given up')
        self.wait_log('passed')
        self.assertEqual([a for a in self.asked() if a != '--state'], [f'--if-free {sha} -- npm run check'] * 7
                         + [f'--if-free {sha} -- npm run test:a4'])
        [tree] = self.kept_trees()
        self.assertEqual(len([f for f in os.listdir(f'{self.home}/.local/share/kf-run/results/{tree}') if f.endswith('.tsv')]),
                         1)  # test:a4's; of the check nothing

    def test_a_failing_test_is_kept_too_and_not_tried_again_by_the_job(self):
        self.tick()
        sha = self.commit(self.wt, 'src/app.txt', 'new\n')
        self.write('remote-code', '1')
        self.tick()
        self.wait_log('failed (1)')
        os.remove(f'{self.home}/remote-code')
        self.tick()
        self.wait_log('passed')
        self.assertEqual([a for a in self.asked() if a != '--state'],
                         [f'--if-free {sha} -- npm run check', f'--if-free {sha} -- npm run test:a4'])
        run = self.lock('npm run check', self.wt)  # a fail is never read: the builder's own run runs it
        self.assertEqual(run.stdout, 'ran there: npm run check\n')

    def test_kf_pretest_0_or_a_file_pretest_off_turns_it_off_as_remote_off_does(self):
        self.tick()
        self.commit(self.wt, 'src/app.txt', 'new\n')
        self.tick({'KF_PRETEST': '0'})
        for off in ('pretest.off', 'remote.off'):
            self.write(f'.local/share/kf-run/{off}', '')
            self.tick()
            os.remove(f'{self.home}/.local/share/kf-run/{off}')
        self.assertEqual(self.asked(), [])
        self.tick()
        self.wait_log('passed')

    def test_the_first_look_takes_the_commits_already_there_as_seen(self):
        self.commit(self.wt, 'src/app.txt', 'old\n')
        self.tick()
        self.assertEqual(self.asked(), [])
        self.assertIn('first look', self.logged())
        sha = self.commit(self.wt, 'src/app.txt', 'new\n')
        self.tick()
        self.wait_log('passed')
        self.assertEqual(self.asked(), ['--state', f'--if-free {sha} -- npm run check'])

    def test_one_look_at_a_time(self):
        self.tick()
        self.commit(self.wt, 'src/app.txt', 'new\n')
        with open(f'{self.home}/.local/share/kf-run/pretest/tick.lock', 'w') as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.tick()
        self.assertEqual(self.asked(), [])
        self.tick()
        self.wait_log('passed')


if __name__ == '__main__':
    unittest.main()
