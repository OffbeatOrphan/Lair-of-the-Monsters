"""Tests for `kf-suite-lock`'s remote slots (#773, point 0): a suite run goes to the test machine when it is free, else
here. The real command runs with stand-ins for systemd and for `kf-remote-test` (no ssh), in a real git repo.

    python3 -I -m unittest discover -s tools/brain -p 'test_kf_suite_lock.py'
"""
import glob
import os
import re
import signal
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
# Copy `systemd-run --user --scope` and `systemctl --user stop`: the command runs as this process, in a scope named by
# --unit (here its own process group, written to ~/scopes/<unit>); stopping the scope sends every process in it SIGTERM
# and returns once they are gone, and a scope that is not running is an error (5). Every systemctl call goes to
# ~/systemctl-asked.
SYSTEMD_RUN = '''#!/usr/bin/env bash
unit=
while [ "$1" != bash ]; do case $1 in --unit=*) unit=${1#--unit=};; esac; shift; done
mkdir -p "$HOME/scopes"
exec setsid -w bash -c 'echo $$ > "$HOME/scopes/$0"; exec "$@"' "$unit" "$@"
'''
SYSTEMCTL = '''#!/usr/bin/env bash
echo "$*" >> "$HOME/systemctl-asked"
[ "$1 $2" = "--user stop" ] && [ $# -eq 3 ] || exit 1
pg=$(cat "$HOME/scopes/$3" 2>/dev/null) && kill -TERM -- "-$pg" 2>/dev/null ||
  { echo "Failed to stop $3: Unit $3 not loaded." >&2; exit 5; }
while kill -0 -- "-$pg" 2>/dev/null; do sleep 0.1; done
'''
# Copies the real one (~/.local/bin/kf-remote-test). `--state`: one line of numbers (free slots, the VM's threads, load
# and memory available, the host's load and memory available), or 75 when the machine does not answer.
# `--if-free <commit> -- <command>`: 73 when all its slots are taken, 75 when it does not answer or the commit cannot be
# sent, 70 when its checkout or npm ci failed, 255 when the connection was lost mid-run, else the command's own code.
# ~/remote-state says which; ~/remote-numbers holds --state's line; every call is written to ~/remote-asked; a run there
# prints ~/remote-says after its line (the integration runner's own lines).
FREE = 'slots=3 vmcpus=6 vmload=0.20 vmmem=18500 hostload=1.10 hostmem=9000'
REMOTE = '''#!/usr/bin/env bash
echo "$*" >> "$HOME/remote-asked"
state=$(cat "$HOME/remote-state" 2>/dev/null || echo free)
if [ "$1" = --state ]; then
  case $state in
    down) echo "kf-remote-test: the test machine does not answer" >&2; exit 75;;
    slow) exec sleep 30;;
  esac
  cat "$HOME/remote-numbers" 2>/dev/null || echo '%s'
  exit 0
fi
[ "$1" = --if-free ] && shift
[ $# -ge 3 ] && [ "$2" = -- ] || exit 2
case $state in
  down|nosend) echo "kf-remote-test: could not send $1 to the VM" >&2; exit 75;;
  taken) echo "kf-remote-test: all the test machine's slots are taken" >&2; exit 73;;
  noci) echo "kf-remote-test: npm ci failed in the VM" >&2; exit 70;;
  lost) echo "ran there, then lost"; echo "kf-remote-test: the connection to the VM was lost (exit 255)" >&2; exit 255;;
esac
echo "ran there: $3"
cat "$HOME/remote-says" 2>/dev/null
exit "$(cat "$HOME/remote-code" 2>/dev/null || echo 0)"
''' % FREE


class SuiteLock(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.realpath(tmp.name)
        # This computer's own kf-remote-test is never reached: only the stand-in's folder holds one.
        path = [d for d in os.environ['PATH'].split(':') if d and not os.path.exists(os.path.join(d, 'kf-remote-test'))]
        self.env = dict(os.environ, HOME=self.home, PATH=':'.join([f'{self.home}/bin', *path]), GIT_CONFIG_GLOBAL='/dev/null',
                        **{f'GIT_{who}_{what}': 'test@example.invalid' for who in ('AUTHOR', 'COMMITTER') for what in ('NAME', 'EMAIL')})
        self.env.pop('KF_REMOTE', None)
        self.env['KF_RESULTS'] = '0'  # the same files run again and again here; the kept answers' own tests turn it on
        for name, text in (('systemd-run', SYSTEMD_RUN), ('systemctl', SYSTEMCTL), ('journalctl', '#!/bin/sh\n'),
                           ('kf-remote-test', REMOTE)):
            os.chmod(self.write(f'bin/{name}', text), 0o755)
        self.wt = f'{self.home}/code/wt'
        # Each suite here says where it ran: `npm run <x>` runs the script below, on this computer.
        self.write('code/wt/package.json', '{"scripts": {%s}}' % ', '.join(
            f'"{s}": "echo ran here: {s}"' for s in ('check', 'check:brain', 'test:unit', 'test:a4', 'test:integration', 'live')))
        self.git('init', '-q', '-b', 'work')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'work')
        self.sha = self.git('rev-parse', 'HEAD')

    def write(self, path, text):
        path = os.path.join(self.home, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)
        return path

    def git(self, *argv):
        return subprocess.run(['git', *argv], cwd=self.wt, env=self.env, check=True, capture_output=True,
                              text=True).stdout.strip()

    def lock(self, command, env=None):
        """The run, its output through files: the lock's sampler leaves a `sleep` holding a pipe for a while."""
        with tempfile.TemporaryFile('w+') as out, tempfile.TemporaryFile('w+') as err:
            code = subprocess.run([f'{HERE}/kf-suite-lock', command], env={**self.env, **(env or {})}, cwd=self.wt, stdout=out,
                                  stderr=err).returncode
            out.seek(0), err.seek(0)
            return subprocess.CompletedProcess(command, code, out.read(), err.read())

    def log(self):
        with open(f'{self.home}/.local/share/kf-run/suite-runs.log') as f:
            return [line.rstrip('\n').split('\t') for line in f]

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

    def test_a_clean_commits_check_runs_on_the_free_test_machine(self):
        run = self.lock('npm run check')
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, 'ran there: npm run check\n', ''))
        self.assertEqual(self.asked(), ['--state', f'--if-free {self.sha} -- npm run check'])
        [row] = self.log()
        self.assertEqual(len(row), 13)
        self.assertEqual((row[1], row[4], row[9], row[-2], row[-1]), ('remote', '0', 'npm run check', 'remote', self.sha))

    def test_the_suites_that_need_only_the_commit_go_there(self):
        for command in ('npm run check', 'npm run check:brain', 'npm run test:unit', 'npm run test:a4', 'npm run test:integration',
                        'npm run test:integration -- parity-altmount ui-setup'):
            with self.subTest(command):
                self.assertEqual(self.lock(command).stdout, f'ran there: {command}\n')

    def test_a_red_run_there_is_red_and_not_run_again_here(self):
        self.write('remote-code', '1')
        run = self.lock('npm run test:a4')
        self.assertEqual((run.returncode, run.stdout), (1, 'ran there: npm run test:a4\n'))
        self.assertEqual([(r[4], r[-2]) for r in self.log()], [('1', 'remote')])

    def here(self, command='npm run check', env=None, said=None):
        """The run went to a local slot, logged so; `said`: the one line saying why, else none."""
        run = self.lock(command, env)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(f'ran here: {re.search(r"npm +run ([a-z0-9:]+)", command)[1]}', run.stdout)
        mine = [line for line in run.stderr.splitlines() if line.startswith('kf-suite-lock:')]
        if said:
            self.assertEqual(len(mine), 1, run.stderr)
            self.assertIn(said, mine[0])
        else:
            self.assertEqual(mine, [])
        row = self.log()[-1]
        self.assertEqual((row[1], row[-2]), ('suite.lock', 'local'))
        return row

    def test_a_run_stays_here_when_the_test_machine_must_not_have_it(self):
        with self.subTest('uncommitted changes: a remote run tests the commit only'):
            self.write('code/wt/new.ts', 'x')
            self.assertEqual(self.here()[-1], f'{self.sha}+dirty')
            os.remove(f'{self.wt}/new.ts')
        for command in ('npm run live', 'npm run check && touch ~/out.txt', 'npm run check; echo x', 'npm run check | tail -3',
                        'npm run check:brain 2> ~/out.txt', 'npm run test:integration -- $(cat ~/kaijuflow-notes/x)',
                        'cd . && npm run check', 'TEST_DIR=~/kaijuflow-test npm run test:a4', ' npm  run check'):
            with self.subTest(f'not known to need only the commit: {command}'):
                self.here(command)
        with self.subTest('turned off for this run: KF_REMOTE=0'):
            self.here(env={'KF_REMOTE': '0'})
        with self.subTest('turned off by the owner: a file'):
            off = self.write('.local/share/kf-run/remote.off', '')
            self.here()
            os.remove(off)
        with self.subTest('no kf-remote-test on this computer'):
            os.rename(f'{self.home}/bin/kf-remote-test', f'{self.home}/away')
            try:
                self.here()
            finally:
                os.rename(f'{self.home}/away', f'{self.home}/bin/kf-remote-test')
        self.assertEqual(self.asked(), [])
        with self.subTest('one known to need only the commit still goes'):
            self.assertEqual(self.lock('npm run check').stdout, 'ran there: npm run check\n')

    def test_a_busy_test_machine_sends_the_run_here(self):
        def numbers(**change):
            numbers = dict(item.split('=') for item in FREE.split())
            self.write('remote-numbers', ' '.join(f'{k}={v}' for k, v in {**numbers, **change}.items()) + '\n')

        for why, change, said in (
                ('all 3 slots taken', dict(slots=0), 'all its slots are taken'),
                ('other programs on the host: load 3.5', dict(hostload='4.50', vmload='1.00'), 'working hard'),
                ('the VM short of 6G for a run', dict(vmmem=6000), 'short of memory'),
                ('the host low on memory', dict(hostmem=1500), 'short of memory')):
            with self.subTest(why):
                numbers(**change)
                self.here(said=said)
                self.assertEqual(self.asked(), ['--state'])
        for why, change in (('load 3 from other programs is not too much', dict(hostload='3.95', vmload='0.95')),
                            ("the VM's own runs do not count", dict(hostload='8.50', vmload='5.60', vmmem=7000)),
                            ('nor do more threads waiting in the VM than it has', dict(hostload='7.00', vmload='14.00')),
                            ('one slot left', dict(slots=1))):
            with self.subTest(why):
                numbers(**change)
                self.assertEqual(self.lock('npm run check').stdout, 'ran there: npm run check\n')
                self.assertEqual(len(self.asked()), 2)
        os.remove(f'{self.home}/remote-numbers')
        with self.subTest('no answer'):
            self.write('remote-state', 'down')
            self.here(said='does not answer')
            self.assertEqual(self.asked(), ['--state'])
        with self.subTest('no answer within 5 s'):
            self.write('remote-state', 'slow')
            took = time.time()
            self.here(said='no answer within 5 s')
            self.assertLess(time.time() - took, 12)

    def test_a_run_that_cannot_start_there_runs_here(self):
        for state, said in (('taken', 'all its slots were taken'), ('nosend', 'could not start'), ('noci', 'could not start'),
                            ('lost', 'connection was lost')):
            with self.subTest(state):
                self.write('remote-state', state)
                self.here(said=said)
                self.assertEqual(self.asked(), ['--state', f'--if-free {self.sha} -- npm run check'])

    # Kept answers (#793): a pass is kept by the files it tested (the commit's tree) plus the command, and a later run
    # of the same files reads it instead of running again. Runs go to the test machine unless KF_REMOTE=0 says here.

    def read(self, command='npm run check', env=None):
        """The run answered from what was kept: one line, nothing run anywhere, a `read` line in the log."""
        run = self.lock(command, {'KF_RESULTS': '1', **(env or {})})
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn('ran ', run.stdout)
        self.assertEqual(self.asked(), [])
        [said] = run.stdout.splitlines()
        row = self.log()[-1]
        self.assertEqual((row[1], row[4], row[9], row[-2], row[-1]), ('read', '0', command, 'read', self.git('rev-parse', 'HEAD')))
        self.assertEqual(len(row), 13)
        return said

    def test_the_second_run_on_the_same_files_reads_the_first_ones_pass(self):
        for env, where in (({}, 'on the test machine'), ({'KF_REMOTE': '0'}, 'on this computer')):
            with self.subTest(where):
                self.write(f'code/wt/{where}.txt', where)  # new files
                self.git('add', '-A')
                self.git('commit', '-q', '-m', where)
                self.lock('npm run check', env)
                self.asked()
                said = self.read(env=env)
                self.assertIn(f"npm run check passed on {self.git('rev-parse', '--short', 'HEAD')}", said)
                self.assertIn(where, said)
                self.assertRegex(said, r' at \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ')
                out = re.search(r'its output: (\S+\.gz)', said)[1]
                self.assertIn(f"ran {'there' if env == {} else 'here'}: ", subprocess.run(['zcat', out], capture_output=True,
                                                                                          text=True).stdout)

    def test_a_pass_whose_output_copy_was_deleted_is_read_and_says_so(self):
        self.ran()
        gz = re.search(r'its output: (\S+\.gz)', self.read())[1]
        os.remove(gz)  # as kf_results.py prune does 30 days on (its own tests, test_kf_results.py)
        said = self.read()
        self.assertIn('npm run check passed on', said)
        self.assertIn('its output copy was deleted after 30 days', said)
        self.assertNotIn('.gz', said)

    def new_files(self, name, text='x'):
        self.write(f'code/wt/{name}', text)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', name)
        return self.git('rev-parse', 'HEAD')

    def ran(self, command='npm run check', env=None):
        """The run ran (here or there) instead of reading an answer."""
        run = self.lock(command, {'KF_RESULTS': '1', **(env or {})})
        self.assertIn('ran ', run.stdout)
        self.assertNotEqual(self.log()[-1][1], 'read')
        self.asked()
        return run

    def test_another_commit_with_the_same_files_reads_the_same_answer(self):
        first = self.new_files('a.txt')
        self.ran()
        self.git('commit', '-q', '--allow-empty', '-m', 'the same files')
        self.git('switch', '-q', '-c', 'merged', 'HEAD~1')
        self.git('merge', '-q', '--no-ff', '-m', 'a merge with the same files', 'work')
        self.assertIn(f'passed on {first[:7]}', self.read())

    def test_the_command_is_the_key_its_suites_in_any_order(self):
        self.ran('npm run test:integration -- ui-shell parity-altmount')
        self.read('npm run test:integration -- parity-altmount ui-shell')
        self.ran('npm run test:integration -- parity-altmount')
        self.ran('npm run test:a4')

    def test_a_fail_always_runs_again(self):
        self.write('remote-code', '1')
        self.assertEqual(self.ran().returncode, 1)
        self.assertEqual(self.ran().returncode, 1)
        os.remove(f'{self.home}/remote-code')
        self.assertEqual(self.ran().returncode, 0)
        self.read()
        with self.subTest('a fail after a pass on the same files: the newest answer counts'):
            self.write('remote-code', '1')
            self.assertEqual(self.ran(env={'KF_RESULTS': '0'}).returncode, 1)
            os.remove(f'{self.home}/remote-code')
            self.ran()
            self.read()

    def test_kf_results_0_runs_it_anyway(self):
        self.ran()
        self.ran(env={'KF_RESULTS': '0'})
        self.read()

    def test_uncommitted_changes_are_never_kept_nor_read(self):
        self.write('code/wt/new.ts', 'x')
        self.ran()
        self.ran()
        os.remove(f'{self.wt}/new.ts')
        self.ran()  # nothing of the dirty runs was kept
        self.write('code/wt/new.ts', 'x')
        self.ran()  # nor is the clean one's pass read
        os.remove(f'{self.wt}/new.ts')
        with self.subTest('changed while it ran'):
            self.write('code/wt/package.json', '{"scripts": {"test:unit": "echo ran here: test:unit; touch made.ts"}}')
            self.new_files('b.txt')
            self.ran('npm run test:unit', env={'KF_REMOTE': '0'})
            os.remove(f'{self.wt}/made.ts')
            self.ran('npm run test:unit', env={'KF_REMOTE': '0'})

    def test_only_a_suite_that_needs_only_the_commit_is_kept(self):
        for command in ('npm run check | tail -3', 'npm run check && echo more', 'npm run live'):
            with self.subTest(command):
                self.ran(command)
                self.ran(command)
        kept = f'{self.home}/.local/share/kf-run/results'
        self.assertEqual(os.listdir(kept) if os.path.exists(kept) else [], [])

    # A killed lock (#821): its run is stopped, waited for and logged, not left running unwatched in its slot.

    def gone(self, group, within):
        """True once no process of the process group is left, within `within` seconds."""
        end = time.time() + within
        while time.time() < end:
            try:
                os.killpg(group, 0)
            except ProcessLookupError:
                return True
            time.sleep(0.1)
        return False

    def killed(self, command, sig, env=None):
        """Starts the lock on `command`, sends it alone `sig` once its scope runs; its exit code once its run is gone."""
        for old in glob.glob(f'{self.home}/scopes/*'):
            os.remove(old)
        # Its own process group, so that whatever it leaves is found and ended here.
        lock = subprocess.Popen([f'{HERE}/kf-suite-lock', command], env={**self.env, 'KF_REMOTE': '0', **(env or {})},
                                cwd=self.wt, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
        self.addCleanup(self.end, lock.pid)
        scope, end = f'{self.home}/scopes/kf-suite-{lock.pid}-', time.time() + 10
        while not (run := self.scope(scope)):
            self.assertLess(time.time(), end, 'its scope did not start')
            time.sleep(0.1)
        self.addCleanup(self.end, run[1])
        lock.send_signal(sig)
        self.assertTrue(self.gone(run[1], 5), 'its run goes on')
        code = lock.wait(timeout=10)
        with open(f'{self.home}/systemctl-asked') as f:
            self.assertEqual(f.read().splitlines()[-1], f'--user stop {run[0]}')
        self.assertTrue(self.gone(lock.pid, 10), 'its sampler goes on')
        return code

    def scope(self, prefix):
        """(unit, process group) of the stand-in scope whose name starts so, once it runs; else None."""
        for path in glob.glob(f'{prefix}*'):
            with open(path) as f:
                group = f.read().strip()
            if group:
                return os.path.basename(path), int(group)
        return None

    def test_a_killed_lock_stops_its_run_and_logs_it(self):
        for name, sig, code in (('SIGTERM', signal.SIGTERM, 143), ('SIGINT', signal.SIGINT, 130), ('SIGHUP', signal.SIGHUP, 129)):
            with self.subTest(name):
                self.assertEqual(self.killed('sleep 300', sig), code)
                row = self.log()[-1]
                self.assertEqual((row[1], row[4], row[9], row[-2], row[-1]), ('suite.lock', str(code), 'sleep 300', 'local', self.sha))

    def test_a_killed_runs_result_is_not_kept(self):
        self.write('code/wt/package.json', '{"scripts": {"check": "sleep 300"}}')
        self.new_files('slow.txt')
        self.assertEqual(self.killed('npm run check', signal.SIGTERM, {'KF_RESULTS': '1'}), 143)
        self.assertEqual(self.log()[-1][4], '143')
        kept = f'{self.home}/.local/share/kf-run/results'
        self.assertEqual(os.listdir(kept), [])

    def end(self, group):
        """Ends what this test started and left: one process group."""
        try:
            os.killpg(group, signal.SIGKILL)
        except ProcessLookupError:
            pass

    # One big run split across both computers (#795): a whole `npm run test:integration` shares its suites between the
    # test machine and a slot here, both at once.

    def suites(self, *names):
        """The commit's integration suites (tests/integration/<name>.mjs)."""
        for name in names:
            self.write(f'code/wt/tests/integration/{name}.mjs', name)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'suites')
        self.sha = self.git('rev-parse', 'HEAD')

    def halves(self, run):
        """(the suites run on the test machine, those run here), as the two halves' own commands named them."""
        there = re.findall(r'(?m)^(?:[a-z ,]+ \| )?ran there: npm run test:integration -- (.+)$', run.stdout)
        here = re.findall(r'(?m)^(?:[a-z ,]+ \| )?ran here: test:integration (.+)$', run.stdout)
        self.assertEqual((len(there), len(here)), (1, 1), run.stdout + run.stderr)
        return there[0].split(), here[0].split()

    def test_a_whole_integration_run_is_split_between_the_test_machine_and_here(self):
        self.suites('alpha', 'beta', 'gamma', 'delta')
        run = self.lock('npm run test:integration')
        self.assertEqual(run.returncode, 0, run.stderr)
        there, here = self.halves(run)
        self.assertEqual(sorted(there + here), ['alpha', 'beta', 'delta', 'gamma'])
        self.assertEqual((len(there), len(here)), (2, 2))
        self.assertEqual(self.asked(), ['--state', f'--if-free {self.sha} -- npm run test:integration -- {" ".join(there)}'])
        rows = {(r[1], r[9], r[-2], r[4], r[-1]) for r in self.log()}
        self.assertEqual(rows, {('remote', f'npm run test:integration -- {" ".join(there)}', 'remote', '0', self.sha),
                                ('suite.lock', f'npm run test:integration -- {" ".join(here)}', 'local', '0', self.sha),
                                ('split', 'npm run test:integration', 'split', '0', self.sha)})
        self.assertEqual(self.log()[-1][9], 'npm run test:integration')  # the whole's line last

    def test_one_suite_is_not_split(self):
        self.suites('alpha')
        self.assertEqual(self.lock('npm run test:integration').stdout, 'ran there: npm run test:integration\n')

    def test_the_halves_are_shared_by_past_times(self):
        """Each suite's past seconds: the integration runner's own, in kept results' output, else the log's runs of that
        suite alone (less the build's 20 s); a suite never timed counts as the average of those timed."""
        self.suites('beta', 'gamma', 'delta')
        self.write('remote-says', 'INTEGRATION SCENARIO beta exit=0 took=50s\nINTEGRATION SCENARIO gamma exit=0 took=70s\n'
                                  'INTEGRATION SCENARIO delta exit=0 took=30s\n')
        self.lock('npm run test:integration -- beta delta gamma')  # kept, with its output
        os.remove(f'{self.home}/remote-says')
        with open(f'{self.home}/.local/share/kf-run/suite-runs.log', 'a') as f:
            for took, suite in ((140, 'alpha'), (100, 'beta'), (9, 'gamma'), (900, 'delta')):
                f.write(f'2026-12-01T10:00:00Z\tsuite.lock\t0\t{took}\t0\t1\t5000\t0\t/x\t'
                        f'npm run test:integration -- {suite}\t300M\tlocal\t{"0" * 40}\n')
            f.write(f'2026-12-01T10:00:00Z\tsuite.lock\t0\t2\t1\t1\t5000\t0\t/x\tnpm run test:integration -- epsilon\t300M\t'
                    f'local\t{"0" * 40}\n')  # a fail is no time
        self.suites('alpha', 'epsilon')
        self.asked()
        run = self.lock('npm run test:integration')
        self.assertEqual(run.returncode, 0, run.stderr)
        # alpha 120, beta 50, gamma 70, delta 30, epsilon 67.5: the longest first, each to the half with less so far.
        self.assertEqual(self.halves(run), (['alpha', 'beta'], ['delta', 'epsilon', 'gamma']))
        self.assertIn('the test machine runs alpha beta (about 170 s); this computer runs delta epsilon gamma (about 168 s)',
                      run.stderr)

    def test_the_whole_passes_only_when_both_halves_pass(self):
        self.suites('alpha', 'beta', 'gamma', 'delta')  # never timed: alpha delta there, beta gamma here
        for where, said in (('there', "the test machine's half FAILED (exit 1) in N s; its failed suites: alpha"),
                            ('here', "this computer's half FAILED (exit 1) in N s; its failed suites: gamma")):
            with self.subTest(where):
                if where == 'there':
                    self.write('remote-code', '1')
                    self.write('remote-says', 'INTEGRATION SCENARIO alpha exit=1 took=1s\nINTEGRATION SCENARIO delta exit=0 took=1s\n')
                else:
                    os.remove(f'{self.home}/remote-code')
                    os.remove(f'{self.home}/remote-says')
                    self.write('code/wt/red.sh', 'echo ran here: test:integration "$@"\necho INTEGRATION SCENARIO beta exit=0 took=1s\n'
                                                 'echo INTEGRATION SCENARIO gamma exit=1 took=1s\nexit 1\n')
                    self.write('code/wt/package.json', '{"scripts": {"test:integration": "bash red.sh"}}')
                    self.git('add', '-A')
                    self.git('commit', '-q', '-m', 'a red suite here')
                run = self.lock('npm run test:integration')
                self.assertEqual(run.returncode, 1, run.stderr)
                self.halves(run)
                self.assertIn(said, re.sub(r'in \d+ s', 'in N s', run.stderr))
                self.assertIn('npm run test:integration FAILED (exit 1)', run.stderr)
                whole = self.log()[-1]
                self.assertEqual((whole[1], whole[4], whole[9]), ('split', '1', 'npm run test:integration'))
                self.asked()

    def test_a_busy_test_machine_runs_the_whole_here(self):
        self.suites('alpha', 'beta', 'gamma', 'delta')
        self.write('remote-numbers', FREE.replace('slots=3', 'slots=0') + '\n')
        self.assertEqual(self.here('npm run test:integration', said='all its slots are taken')[9], 'npm run test:integration')
        self.assertEqual(self.asked(), ['--state'])
        self.assertEqual(len(self.log()), 1)

    def test_a_half_cut_off_on_the_test_machine_runs_here(self):
        self.suites('alpha', 'beta', 'gamma', 'delta')  # never timed: alpha delta there, beta gamma here
        for state, said in (('taken', 'all its slots were taken meanwhile, so its half runs here'),
                            ('nosend', 'could not start on the test machine (75), so its half runs here'),
                            ('noci', 'could not start on the test machine (70), so its half runs here'),
                            ('lost', 'the connection was lost mid-run, so its half runs here')):
            with self.subTest(state):
                self.write('remote-state', state)
                before = len(self.log()) if os.path.exists(f'{self.home}/.local/share/kf-run/suite-runs.log') else 0
                run = self.lock('npm run test:integration')
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertIn(said, run.stderr)
                here = re.findall(r'(?m)^[a-z ,]+ \| ran here: test:integration (.+)$', run.stdout)
                self.assertEqual(sorted(here), ['alpha delta', 'beta gamma'])
                self.assertEqual(self.asked(), ['--state', f'--if-free {self.sha} -- npm run test:integration -- alpha delta'])
                rows = sorted((r[-2], r[9], r[4]) for r in self.log()[before:])
                self.assertEqual(rows, [('local', 'npm run test:integration -- alpha delta', '0'),
                                        ('local', 'npm run test:integration -- beta gamma', '0'),
                                        ('split', 'npm run test:integration', '0')])

    def test_each_half_and_the_whole_are_kept(self):
        self.suites('alpha', 'beta', 'gamma', 'delta')  # never timed: alpha delta there, beta gamma here
        self.ran('npm run test:integration')
        said = self.read('npm run test:integration')
        self.assertIn('split between the test machine and this computer', said)
        whole = subprocess.run(['zcat', re.search(r'its output: (\S+\.gz)', said)[1]], capture_output=True, text=True).stdout
        self.assertIn('test machine | ran there: npm run test:integration -- alpha delta\n', whole)
        self.assertIn('here | ran here: test:integration beta gamma\n', whole)
        self.assertIn('kf-suite-lock: npm run test:integration passed: both halves', whole)
        for half, where in (('alpha delta', 'on the test machine'), ('beta gamma', 'on this computer')):
            said = self.read(f'npm run test:integration -- {half}')
            self.assertIn(where, said)
            alone = subprocess.run(['zcat', re.search(r'its output: (\S+\.gz)', said)[1]], capture_output=True, text=True).stdout
            self.assertNotIn(' | ', alone)  # a half's own output, as if it ran alone

if __name__ == '__main__':
    unittest.main()
