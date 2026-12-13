"""Tests for `kf-suite-lock`'s remote slots (#773, point 0): a suite run goes to the test machine when it is free, else
here. The real command runs with stand-ins for systemd and for `kf-remote-test` (no ssh), in a real git repo.

    python3 -I -m unittest discover -s tools/brain -p 'test_kf_suite_lock.py'
"""
import fcntl
import glob
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
# Copy `systemd-run --user --scope` and `systemctl --user stop`: the command runs as this process, in a scope named by
# --unit (here its own process group, written to ~/scopes/<unit>); stopping the scope sends every process in it SIGTERM
# and returns once they are gone (an error after 10 s, never a wait without end), `systemctl --user kill --signal=X`
# sends X, and a scope that is not running is an error (5). Every systemctl call goes to ~/systemctl-asked. With
# ~/scope-late, a scope starts 2 s late (~/scope-asked says it was asked for).
SYSTEMD_RUN = '''#!/usr/bin/env bash
unit=
while [ "$1" != bash ]; do case $1 in --unit=*) unit=${1#--unit=};; esac; shift; done
mkdir -p "$HOME/scopes"
[ -e "$HOME/scope-late" ] && { touch "$HOME/scope-asked"; sleep 2; }
exec setsid -w bash -c 'echo $$ > "$HOME/scopes/$0"; exec "$@"' "$unit" "$@"
'''
SYSTEMCTL = '''#!/usr/bin/env bash
echo "$*" >> "$HOME/systemctl-asked"
case "$1 $2 $#" in
  '--user stop 3') unit=$3 sig=TERM;;
  '--user kill 4') unit=$4 sig=${3#--signal=};;
  *) exit 1;;
esac
pg=$(cat "$HOME/scopes/$unit" 2>/dev/null) && kill -"$sig" -- "-$pg" 2>/dev/null ||
  { echo "Failed to stop $unit: Unit $unit not loaded." >&2; exit 5; }
[ "$2" = stop ] || exit 0
for _ in $(seq 100); do kill -0 -- "-$pg" 2>/dev/null || exit 0; sleep 0.1; done
echo "Job for $unit timed out." >&2; exit 1
'''
# systemctl where there is no user systemd (GitHub's runner, #837): every call fails, and is written to ~/systemctl-asked.
NO_SYSTEMD = '''#!/bin/sh
echo "$*" >> "$HOME/systemctl-asked"
echo "Failed to connect to user scope bus via local transport: No medium found" >&2
exit 1
'''
# Nothing in the journal; with ~/journal-late, it answers 2 s late (~/journal-asked says it was asked).
JOURNALCTL = '''#!/bin/sh
[ -e "$HOME/journal-late" ] && { touch "$HOME/journal-asked"; sleep 2; }
exit 0
'''
# Copies the real one (~/.local/bin/kf-remote-test). `--state`: one line of numbers (free slots, the VM's threads, load
# and memory available, the host's load and memory available), or 75 when the machine does not answer.
# `--if-free <commit> -- <command>`: 73 when all its slots are taken, 75 when it does not answer or the commit cannot be
# sent, 70 when its checkout or npm ci failed, 255 when the connection was lost mid-run, else the command's own code.
# ~/remote-state says which (second-taken: 73 for any run after the first; hang: a run there that goes on, its PID in
# ~/remote-pids); ~/remote-numbers holds --state's line; every call is written to ~/remote-asked; a run there
# prints ~/remote-says after its line (the integration runner's own lines; those of the suites it names, if any), its label (KF_RUN_LABEL) before it,
# and with ~/remote-together only once another run there has started too (else it fails: it ran alone).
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
  second-taken) exec 9>>"$HOME/remote-runs"; flock 9; [ -s "$HOME/remote-runs" ] && { echo "kf-remote-test: all the VM's slots are taken" >&2; exit 73; }
                echo run >&9; exec 9>&-;;
  hang) echo $$ >> "$HOME/remote-pids"; exec sleep 300;;
  noci) echo "kf-remote-test: npm ci failed in the VM" >&2; exit 70;;
  lost) echo "ran there, then lost"; echo "kf-remote-test: the connection to the VM was lost (exit 255)" >&2; exit 255;;
  long) # A run that goes on while its ssh channel is open: the real one's keeper feeds the channel, and its EXIT trap
        # ends the keeper; the stand-in ssh ends once the channel's input ends, as the VM then stops the run.
    exec 3< <(exec sleep 2147483647)
    keeper=$!
    trap 'kill "$keeper" 2>/dev/null' EXIT
    echo $$ > "$HOME/remote-pid"
    sh -c 'echo $$ > "$HOME/ssh-pid"; exec cat > /dev/null' <&3
    exit $?;;
esac
echo "${KF_RUN_LABEL:+$KF_RUN_LABEL: }ran there: $3"
if [ -e "$HOME/remote-together" ]; then
  echo started >> "$HOME/remote-started"
  for i in $(seq 600); do [ "$(wc -l < "$HOME/remote-started")" -ge 2 ] && break; sleep 0.1; done
  [ "$(wc -l < "$HOME/remote-started")" -ge 2 ] || { echo "ran alone"; exit 1; }
fi
named=$(sed -n 's/^npm run test:integration -- //p' <<<"$3" | tr ' ' '|')
if [ -n "$named" ]; then grep -E "SCENARIO ($named) " "$HOME/remote-says" 2>/dev/null; else cat "$HOME/remote-says" 2>/dev/null; fi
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
        self.env.pop('KF_RUN_LABEL', None)
        self.env['KF_RESULTS'] = '0'  # the same files run again and again here; the kept answers' own tests turn it on
        for name, text in (('systemd-run', SYSTEMD_RUN), ('systemctl', SYSTEMCTL), ('journalctl', JOURNALCTL),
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

    def lock(self, command, env=None, cwd=None):
        """The run, its output through files: the lock's sampler leaves a `sleep` holding a pipe for a while."""
        with tempfile.TemporaryFile('w+') as out, tempfile.TemporaryFile('w+') as err:
            code = subprocess.run([f'{HERE}/kf-suite-lock', command], env={**self.env, **(env or {})}, cwd=cwd or self.wt, stdout=out,
                                  stderr=err, timeout=90).returncode  # a run that waits forever fails
            out.seek(0), err.seek(0)
            return subprocess.CompletedProcess(command, code, out.read(), err.read())

    def start(self, command, env=None):
        """The run started, not waited for; .finish() waits for it and gives what lock() gives."""
        out, err = tempfile.TemporaryFile('w+'), tempfile.TemporaryFile('w+')
        proc = subprocess.Popen([f'{HERE}/kf-suite-lock', command], env={**self.env, **(env or {})}, cwd=self.wt, stdout=out,
                                stderr=err)
        self.addCleanup(lambda: proc.poll() is None and (proc.kill(), proc.wait()))  # this test's own run only

        def finish():
            code = proc.wait(timeout=90)
            out.seek(0), err.seek(0)
            done = subprocess.CompletedProcess(command, code, out.read(), err.read())
            out.close(), err.close()
            return done
        proc.finish = finish
        return proc

    def until(self, happened, what):
        """Waits for an event of the run (not for a time): a run that never gets there fails after 60 s."""
        deadline = time.time() + 60
        while not happened():
            self.assertLess(time.time(), deadline, f'never: {what}')
            time.sleep(0.05)

    def waiting(self):
        """The runs waiting for a slot here: each leaves a note while it waits (#840)."""
        try:
            return os.listdir(f'{self.home}/.local/share/kf-run/waiting')
        except FileNotFoundError:
            return []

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

    def test_a_labelled_run_says_its_label(self):
        """kf-merge's runs (KF_RUN_LABEL): after the folder in the log, in the scope's description here, and to the test
        machine; a run without one looks as before."""
        label = {'KF_RUN_LABEL': 'merging #12'}
        # Each scope's description goes to ~/descriptions.
        unit = '--unit=*) unit=${1#--unit=};;'
        self.assertIn(unit, SYSTEMD_RUN)  # else the stand-in below would be the plain one, silently
        self.write('bin/systemd-run', SYSTEMD_RUN.replace(unit, unit + ' --description=*) echo "${1#*=}" >> "$HOME/descriptions";;'))
        run = self.lock('npm run check', label)
        self.assertEqual((run.returncode, run.stdout), (0, 'merging #12: ran there: npm run check\n'), run.stderr)
        self.assertEqual(self.log()[-1][8], f'{self.wt} (merging #12)')
        self.assertEqual(self.here(env={**label, 'KF_REMOTE': '0'})[8], f'{self.wt} (merging #12)')
        self.assertEqual(self.here(env={'KF_REMOTE': '0'})[8], self.wt)
        self.assertEqual(self.lock('npm run check').stdout, 'ran there: npm run check\n')
        self.assertEqual(self.log()[-1][8], self.wt)
        with open(f'{self.home}/descriptions') as f:
            self.assertEqual(f.read(), 'merging #12: npm run check\n')

    def test_a_label_with_a_tab_or_new_line_keeps_the_log_in_its_columns(self):
        """Cleaned as the command is, in a run's line and in a kept answer's `read` line alike."""
        label = {'KF_RUN_LABEL': 'merging\t#12\nnow', 'KF_REMOTE': '0', 'KF_RESULTS': '1'}
        row = self.here(env=label)
        self.assertEqual((len(row), row[8]), (13, f'{self.wt} (merging #12; now)'))
        self.read(env=label)
        self.assertEqual(self.log()[-1][8], f'{self.wt} (merging #12; now)')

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
                            ('one slot left', dict(slots=1)),
                            ("a taken slot's label is no number", dict(slots='1\nkf-remote.lock: merging #12 x=0'))):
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

    def test_a_run_started_below_the_repos_top_folder_is_neither_kept_nor_read_nor_sent_away(self):  # #773's review, spec 3
        """The test machine runs a command at the repo's top folder, and a kept answer is keyed by the files and the
        command only: `npm run check` in ui/ runs ui/'s own script, so it runs here and nothing of it is kept or read."""
        self.write('code/wt/ui/package.json', '{"scripts": {"check": "echo ran here: ui check"}}')
        self.new_files('ui.txt')
        for _ in range(2):
            run = self.lock('npm run check', {'KF_RESULTS': '1'}, cwd=f'{self.wt}/ui')
            self.assertIn('ran here: ui check', run.stdout)
            self.assertEqual(self.asked(), [])
            self.assertNotEqual(self.log()[-1][1], 'read')
        kept = f'{self.home}/.local/share/kf-run/results'
        self.assertEqual([n for n in os.listdir(kept) if not n.startswith('.')] if os.path.exists(kept) else [], [])
        self.ran()  # at the top folder: the root's own script, sent away and kept
        self.read()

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

    def killed(self, command, sig, env=None, by_name=False):
        """Starts the lock on `command`, sends `sig` once its scope runs: to the lock alone, or `by_name` to every process
        with its command line, as `pkill -f` does; its exit code once its run is gone."""
        for old in glob.glob(f'{self.home}/scopes/*'):
            os.remove(old)
        lock = self.started(command, {'KF_REMOTE': '0', **(env or {})})
        scope, end = f'{self.home}/scopes/kf-suite-{lock.pid}-', time.time() + 10
        while not (run := self.scope(scope)):
            self.assertLess(time.time(), end, 'its scope did not start')
            time.sleep(0.1)
        self.addCleanup(self.end, run[1])
        self.send(lock, sig, by_name)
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

    def send(self, lock, sig, by_name=False):
        """`sig` to the lock alone, or to every process of its group with its command line (its own subshells too)."""
        if not by_name:
            return lock.send_signal(sig)
        with open(f'/proc/{lock.pid}/cmdline', 'rb') as f:
            line = f.read()
        for pid in (int(p) for p in os.listdir('/proc') if p.isdigit()):
            try:
                with open(f'/proc/{pid}/cmdline', 'rb') as f:
                    if f.read() == line and os.getpgid(pid) == lock.pid:
                        os.kill(pid, sig)
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                pass

    def test_a_killed_lock_stops_its_run_and_logs_it(self):
        for name, sig, code, by_name in (('SIGTERM', signal.SIGTERM, 143, False), ('SIGINT', signal.SIGINT, 130, False),
                                         ('SIGHUP', signal.SIGHUP, 129, False),
                                         ('SIGTERM to every process with its command line, as pkill -f', signal.SIGTERM, 143, True)):
            with self.subTest(name):
                self.assertEqual(self.killed('sleep 300', sig, by_name=by_name), code)
                row = self.log()[-1]
                self.assertEqual((row[1], row[4], row[9], row[-2], row[-1]), ('suite.lock', str(code), 'sleep 300', 'local', self.sha))

    def test_a_lock_killed_before_its_scope_started_stops_it_before_it_runs(self):
        """systemd cannot stop a scope not started yet; the lock stops the run's own processes, so it never runs (#837)."""
        self.write('scope-late', '')
        lock = self.started('sleep 300', {'KF_REMOTE': '0'})
        self.appears('scope-asked')
        lock.send_signal(signal.SIGTERM)
        self.assertEqual(lock.wait(timeout=10), 143)
        time.sleep(2.5)  # past the moment its scope would have started
        run = self.scope(f'{self.home}/scopes/kf-suite-{lock.pid}-')
        if run:
            self.addCleanup(self.end, run[1])
        self.assertIsNone(run, 'its run started after all')
        self.assertEqual(self.log()[-1][4], '143')

    def test_a_killed_lock_stops_its_run_where_systemd_cannot(self):
        """GitHub's runner has no user systemd (#837): `systemctl --user stop` fails there, so the lock stops its run's own
        processes, and ends at once instead of when the run ends."""
        os.chmod(self.write('bin/systemctl', NO_SYSTEMD), 0o755)
        for name, sig, code in (('SIGTERM', signal.SIGTERM, 143), ('SIGINT', signal.SIGINT, 130), ('SIGHUP', signal.SIGHUP, 129)):
            with self.subTest(name):
                lock = self.started('sleep 300', {'KF_REMOTE': '0'})
                run = self.running(lock)
                lock.send_signal(sig)
                self.assertTrue(self.gone(run[1], 5), 'its run goes on')
                self.assertEqual(self.ending(lock, 10), code)
                self.assertEqual(self.log()[-1][4], str(code))

    def test_a_lock_killed_with_its_whole_group_always_ends(self):
        """#837, as on GitHub's runner under test_kf_trample's clean-up: no user systemd, a systemd-run that starts no scope
        (the run stays in the lock's group), and SIGTERM to the lock's whole group, which kills the run in the same instant.
        Bash can then lose the run's end (heard while `wait -n` takes it): the run is gone but shown as running, and the lock
        waited for ever (about 1 lock in 15 here, before #837's fix). That moment is inside bash, where no stand-in reaches, so the signal
        comes at 25 moments of 25 runs; every lock must end."""
        os.chmod(self.write('bin/systemctl', NO_SYSTEMD), 0o755)
        os.chmod(self.write('bin/systemd-run', '#!/bin/sh\nwhile [ "$1" != bash ]; do shift; done\nexec "$@"\n'), 0o755)
        for n in range(25):
            with self.subTest(n):
                if os.path.exists(f'{self.home}/run-pid'):
                    os.remove(f'{self.home}/run-pid')
                lock = self.started('echo $$ > "$HOME/run-pid"; exec sleep 300', {'KF_REMOTE': '0'})
                run = self.pid('run-pid')
                time.sleep(n / 20)
                os.killpg(lock.pid, signal.SIGTERM)
                self.assertEqual(self.ending(lock, 15), 143, f'SIGTERM to its group {n / 20} s into its run')
                self.assertTrue(self.ended(run, 5), 'its run goes on')

    def running(self, lock):
        """(unit, process group) of the lock's run here, once its stand-in scope runs."""
        scope, end = f'{self.home}/scopes/kf-suite-{lock.pid}-', time.time() + 10
        while not (run := self.scope(scope)):
            self.assertLess(time.time(), end, 'its scope did not start')
            time.sleep(0.1)
        self.addCleanup(self.end, run[1])
        return run

    def ending(self, lock, within):
        """The lock's exit code, once it has ended; a failure, not a hang, when it has not within `within` seconds."""
        try:
            return lock.wait(timeout=within)
        except subprocess.TimeoutExpired:
            self.fail(f'the lock did not end within {within} s')

    def test_a_lock_killed_before_its_run_started_starts_none_and_logs_it(self):
        # The last look at the commit before the run, slowed down: a stand-in git, the real one behind it.
        real = shutil.which('git', path=os.environ['PATH'])
        os.chmod(self.write('bin/git', f'''#!/bin/sh
if [ "$1" = --no-optional-locks ] && [ -e "$HOME/git-late" ]; then
  echo >> "$HOME/git-looks"
  [ "$(wc -l < "$HOME/git-looks")" -eq 2 ] && {{ touch "$HOME/git-asked"; sleep 2; }}
fi
exec {real} "$@"
'''), 0o755)
        self.write('git-late', '')
        lock = self.started('sleep 300', {'KF_REMOTE': '0'})
        self.appears('git-asked')
        lock.send_signal(signal.SIGTERM)
        self.assertEqual(lock.wait(timeout=10), 143)
        self.assertEqual(glob.glob(f'{self.home}/scopes/*'), [], 'its run started')
        row = self.log()[-1]
        self.assertEqual((row[1], row[4], row[9]), ('suite.lock', '143', 'sleep 300'))

    def test_a_lock_killed_after_its_run_still_logs_it(self):
        self.write('journal-late', '')
        lock = self.started('true', {'KF_REMOTE': '0'})
        self.appears('journal-asked')
        lock.send_signal(signal.SIGTERM)
        lock.wait(timeout=10)
        row = self.log()[-1]
        self.assertEqual((row[1], row[4], row[9]), ('suite.lock', '0', 'true'))

    def test_the_command_starts_with_sigint_and_sigquit_as_the_lock_did(self):
        """A run here goes in the background, where bash ignores SIGINT and SIGQUIT; the command must not."""
        run = subprocess.run([f'{HERE}/kf-suite-lock', "grep '^SigIgn' /proc/self/status"], env={**self.env, 'KF_REMOTE': '0'},
                             cwd=self.wt, capture_output=True, text=True, preexec_fn=self.default_signals)
        ignored = int(run.stdout.split()[1], 16)
        self.assertEqual(ignored & (1 << signal.SIGINT - 1 | 1 << signal.SIGQUIT - 1), 0, run.stdout)

    @staticmethod
    def default_signals():
        """SIGINT and SIGQUIT as a terminal's shell leaves them, whatever this test runs under."""
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        signal.signal(signal.SIGQUIT, signal.SIG_DFL)

    def test_a_killed_runs_result_is_not_kept(self):
        self.write('code/wt/package.json', '{"scripts": {"check": "sleep 300"}}')
        self.new_files('slow.txt')
        self.assertEqual(self.killed('npm run check', signal.SIGTERM, {'KF_RESULTS': '1'}), 143)
        self.assertEqual(self.log()[-1][4], '143')
        kept = f'{self.home}/.local/share/kf-run/results'
        self.assertEqual(os.listdir(kept), [])

    def started(self, command, env=None):
        """The lock on `command`, started in its own process group, so that whatever it leaves is found and ended here."""
        lock = subprocess.Popen([f'{HERE}/kf-suite-lock', command], env={**self.env, **(env or {})}, cwd=self.wt,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True, preexec_fn=self.default_signals)
        self.addCleanup(self.end, lock.pid)
        return lock

    def appears(self, name, within=10):
        """Waits for a stand-in to write ~/<name>."""
        end = time.time() + within
        while not os.path.exists(f'{self.home}/{name}'):
            self.assertLess(time.time(), end, f'no {name}')
            time.sleep(0.05)

    def pid(self, name, within=10):
        """The pid a stand-in wrote to ~/<name>, once it has."""
        end = time.time() + within
        while time.time() < end:
            try:
                with open(f'{self.home}/{name}') as f:
                    if (pid := f.read().strip()):
                        return int(pid)
            except FileNotFoundError:
                pass
            time.sleep(0.1)
        self.fail(f'no {name}')

    def ended(self, pid, within):
        """True once the process is gone (or a zombie nobody reaps yet), within `within` seconds."""
        end = time.time() + within
        while time.time() < end:
            try:
                with open(f'/proc/{pid}/stat') as f:
                    if f.read().rsplit(')', 1)[1].split()[0] == 'Z':
                        return True
            except FileNotFoundError:
                return True
            time.sleep(0.1)
        return False

    def test_a_killed_lock_stops_both_halves_of_a_split_run(self):
        self.write('code/wt/package.json', '{"scripts": {"test:integration": "sleep 300"}}')
        self.suites('alpha', 'beta', 'gamma', 'delta')
        self.write('remote-state', 'long')
        lock = self.started('npm run test:integration', {'KF_RESULTS': '1'})
        ssh = self.pid('ssh-pid')
        scope, end = f'{self.home}/scopes/kf-suite-{lock.pid}-', time.time() + 10
        while not (run := self.scope(scope)):
            self.assertLess(time.time(), end, 'its scope did not start')
            time.sleep(0.1)
        self.addCleanup(self.end, run[1])
        lock.send_signal(signal.SIGTERM)
        self.assertTrue(self.ended(ssh, 5), "the test machine's half goes on")
        self.assertTrue(self.gone(run[1], 5), "this computer's half goes on")
        self.assertEqual(lock.wait(timeout=10), 143)
        self.assertEqual(sorted((r[-2], r[4]) for r in self.log()), [('local', '143'), ('remote', '143'), ('split', '143')])
        self.assertEqual([f for f in os.listdir(f'{self.home}/.local/share/kf-run/results') if not f.startswith('.')], [])

    def test_a_killed_lock_stops_its_run_on_the_test_machine(self):
        """#838: killed during a run there, the lock stops its kf-remote-test, whose end closes the ssh channel."""
        self.write('code/wt/package.json', '{"scripts": {"check": "sleep 300"}}')
        self.new_files('slow.txt')
        self.write('remote-state', 'long')
        sha = self.git('rev-parse', 'HEAD')
        for name, sig, code, by_name in (('SIGTERM', signal.SIGTERM, 143, False), ('SIGINT', signal.SIGINT, 130, False),
                                         ('SIGTERM to every process with its command line, as pkill -f', signal.SIGTERM, 143, True)):
            with self.subTest(name):
                for old in ('remote-pid', 'ssh-pid'):
                    if os.path.exists(f'{self.home}/{old}'):
                        os.remove(f'{self.home}/{old}')
                lock = self.started('npm run check', {'KF_RESULTS': '1'})
                remote, ssh = self.pid('remote-pid'), self.pid('ssh-pid')
                self.send(lock, sig, by_name)
                self.assertTrue(self.ended(ssh, 5), 'its ssh channel stays open')
                self.assertTrue(self.ended(remote, 5), 'its kf-remote-test goes on')
                self.assertEqual(lock.wait(timeout=10), code)
                row = self.log()[-1]
                self.assertEqual((row[1], row[4], row[9], row[-2], row[-1]), ('remote', str(code), 'npm run check', 'remote', sha))
                self.assertEqual(os.listdir(f'{self.home}/.local/share/kf-run/results'), [])
                self.assertTrue(self.gone(lock.pid, 10), 'something of the lock goes on')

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

    # Both halves on the test machine (#826): when no slot is free here and the test machine has two free, the half that
    # would wait here runs there too, at once, in a slot of its own.

    def hold(self, n, first=0):
        """n of this computer's slots, from slot first + 1, taken by other runs until the test ends; the files, to let one go."""
        os.makedirs(f'{self.home}/.local/share/kf-run', exist_ok=True)
        held = []
        for name in ('suite.lock', 'suite2.lock', 'suite3.lock')[first:first + n]:
            f = open(f'{self.home}/.local/share/kf-run/{name}', 'w')
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.addCleanup(f.close)
            held.append(f)
        return held

    def test_with_no_slot_free_here_both_halves_run_on_the_test_machine(self):
        self.suites('alpha', 'beta', 'gamma', 'delta')  # never timed: alpha delta first, beta gamma second
        held = self.hold(3)
        self.write('remote-together', '')  # each half there goes on only once the other has started: at once
        run = self.lock('npm run test:integration')
        self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
        there = re.findall(r'(?m)^test machine, (first|second) half \| ran there: npm run test:integration -- (.+)$', run.stdout)
        self.assertEqual(sorted(there), [('first', 'alpha delta'), ('second', 'beta gamma')], run.stdout)
        self.assertNotIn('ran here', run.stdout)
        self.assertIn('split in two, both halves on the test machine (no slot is free here)', run.stderr)
        self.assertIn('npm run test:integration passed: both halves on the test machine, in', run.stderr)
        asked = self.asked()
        self.assertEqual(asked[0], '--state')  # read once, for both halves
        self.assertEqual(sorted(asked[1:]), [f'--if-free {self.sha} -- npm run test:integration -- alpha delta',
                                             f'--if-free {self.sha} -- npm run test:integration -- beta gamma'])
        rows = {(r[1], r[9], r[-2], r[4], r[-1]) for r in self.log()}
        self.assertEqual(rows, {('remote', 'npm run test:integration -- alpha delta', 'remote', '0', self.sha),
                                ('remote', 'npm run test:integration -- beta gamma', 'remote', '0', self.sha),
                                ('split', 'npm run test:integration', 'split', '0', self.sha)})
        os.remove(f'{self.home}/remote-together')
        with self.subTest('one slot free here: half there, half here, as before'):
            held[2].close()
            run = self.lock('npm run test:integration')
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(self.halves(run), (['alpha', 'delta'], ['beta', 'gamma']))
            self.assertNotIn('both halves on the test machine', run.stderr)

    # #940: on GitHub this test's first half's line was once missing from what the run printed. Both halves write to the
    # caller's output at once; tee and cat write a pipe's lines through splice, which keeps no shared place in a file
    # opened without O_APPEND (a `> file` redirect, the tests' own temporary files), so one half wrote over the other.
    def test_both_halves_there_lose_no_line_of_a_file_they_print_to(self):
        self.suites('alpha', 'beta', 'gamma', 'delta')
        held = self.hold(3)  # noqa: F841 (the slots stay held while it is kept)
        self.write('remote-together', '')
        self.write('remote-says', ''.join(f'INTEGRATION SCENARIO {n} exit=0 took=1s, line {i}\n'
                                          for i in range(2000) for n in ('alpha', 'beta', 'gamma', 'delta')))
        run = self.lock('npm run test:integration')
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('both halves on the test machine (no slot is free here)', run.stderr)
        lines = run.stdout.splitlines()
        for label, suites in (('test machine, first half', ('alpha', 'delta')), ('test machine, second half', ('beta', 'gamma'))):
            self.assertEqual(sorted(x for x in lines if x.startswith(f'{label} | ')),
                             sorted([f'{label} | ran there: npm run test:integration -- {" ".join(suites)}'] +
                                    [f'{label} | INTEGRATION SCENARIO {n} exit=0 took=1s, line {i}' for i in range(2000) for n in suites]))
        self.assertEqual(len(lines), 2 + 8000)

    def test_with_one_free_there_and_none_here_the_half_here_waits_for_a_slot(self):
        self.suites('alpha', 'beta', 'gamma', 'delta')
        held = self.hold(3)
        self.write('remote-numbers', FREE.replace('slots=3', 'slots=1') + '\n')
        run = self.start('npm run test:integration')
        self.until(lambda: len(self.waiting()) == 1, 'the half here waits for a slot')
        held[1].close()
        run = run.finish()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.halves(run), (['alpha', 'delta'], ['beta', 'gamma']))
        self.assertIn('all 3 slots busy, waiting', run.stderr)
        self.assertNotIn('both halves on the test machine', run.stderr)
        self.assertEqual(self.asked(), ['--state', f'--if-free {self.sha} -- npm run test:integration -- alpha delta'])
        self.assertEqual(sorted((r[1], r[-2]) for r in self.log()), [('remote', 'remote'), ('split', 'split'),
                                                                     ('suite2.lock', 'local')])

    def test_two_free_there_is_read_by_the_one_judge_of_its_answer(self):
        """Its free slots come from the numbers line only: a taken slot's label after it is no number."""
        self.suites('alpha', 'beta', 'gamma', 'delta')
        held = self.hold(3)
        self.write('remote-numbers', FREE.replace('slots=3', 'slots=1') + '\nkf-remote.lock: merging slots=9\n')
        run = self.start('npm run test:integration')
        self.until(lambda: len(self.waiting()) == 1, 'the half here waits for a slot')
        held[1].close()
        run = run.finish()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn('both halves on the test machine', run.stderr)
        self.assertEqual(self.halves(run), (['alpha', 'delta'], ['beta', 'gamma']))

    def test_both_halves_there_need_memory_for_two_runs_there(self):
        """Owner, 2026-12-10: both halves at once on the test machine need room for two runs in its VM, twice one run's
        6G (REMOTE_RUN_MB); with room for one only, one half runs there and the other waits here."""
        self.suites('alpha', 'beta', 'gamma', 'delta')
        held = self.hold(3)
        self.write('remote-numbers', FREE.replace('vmmem=18500', 'vmmem=10000') + '\n')  # one run's 6144 MB, not two
        run = self.start('npm run test:integration')
        self.until(lambda: len(self.waiting()) == 1, 'the half here waits for a slot')
        held[1].close()
        run = run.finish()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn('both halves on the test machine', run.stderr)
        self.assertEqual(self.halves(run), (['alpha', 'delta'], ['beta', 'gamma']))
        with self.subTest('room for two: 2 x 6144 MB'):
            self.new_files('two.txt')
            self.hold(1, first=1)  # suite2.lock, with held[0] and held[2]: all three again
            self.write('remote-numbers', FREE.replace('vmmem=18500', 'vmmem=12288') + '\n')
            run = self.lock('npm run test:integration')
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn('both halves on the test machine (no slot is free here)', run.stderr)

    def test_a_half_cut_off_when_both_went_to_the_test_machine_runs_here(self):
        self.suites('alpha', 'beta', 'gamma', 'delta')
        held = self.hold(3)
        self.write('remote-state', 'second-taken')  # the other half took its last free slot meanwhile
        run = self.start('npm run test:integration')
        self.until(lambda: len(self.waiting()) == 1, 'the half cut off there waits for a slot here')
        held[0].close()
        run = run.finish()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('both halves on the test machine (no slot is free here)', run.stderr)
        self.assertIn('all its slots were taken meanwhile, so its half runs here', run.stderr, run.stdout)
        self.assertIn('all 3 slots busy, waiting', run.stderr)
        there = re.findall(r'(?m)^test machine, (?:first|second) half \| ran there: npm run test:integration -- (.+)$', run.stdout)
        here = re.findall(r'(?m)^test machine, (?:first|second) half, run here \| ran here: test:integration (.+)$', run.stdout)
        self.assertEqual(sorted(there + here), ['alpha delta', 'beta gamma'])
        self.assertEqual((len(there), len(here)), (1, 1), run.stdout)
        self.assertIn('npm run test:integration passed: both halves, in', run.stderr)  # not both on the test machine
        self.assertEqual(sorted((r[1], r[9], r[-2]) for r in self.log()),
                         [('remote', f'npm run test:integration -- {there[0]}', 'remote'),
                          ('split', 'npm run test:integration', 'split'),
                          ('suite.lock', f'npm run test:integration -- {here[0]}', 'local')])

    def test_both_halves_on_the_test_machine_are_kept_and_said_so(self):
        self.suites('alpha', 'beta', 'gamma', 'delta')
        self.write('remote-says', ''.join(f'INTEGRATION SCENARIO {n} exit=0 took=100s\n' for n in ('alpha', 'beta', 'gamma', 'delta')))
        self.ran('npm run test:integration -- alpha beta delta gamma')  # each suite's first time: 100 s
        self.write('remote-says', ''.join(f'INTEGRATION SCENARIO {n} exit=0 took=10s\n' for n in ('alpha', 'beta', 'gamma', 'delta')))
        held = self.hold(3)
        self.ran('npm run test:integration')  # then 10 s, both halves there
        said = self.read('npm run test:integration')
        self.assertIn('split in two, both halves on the test machine', said)
        whole = subprocess.run(['zcat', re.search(r'its output: (\S+\.gz)', said)[1]], capture_output=True, text=True).stdout
        self.assertIn('test machine, first half | ran there: npm run test:integration -- alpha delta\n', whole)
        self.assertIn('test machine, second half | ran there: npm run test:integration -- beta gamma\n', whole)
        self.assertIn('kf-suite-lock: npm run test:integration passed: both halves on the test machine', whole)
        for half in ('alpha delta', 'beta gamma'):
            said = self.read(f'npm run test:integration -- {half}')
            self.assertIn('on the test machine', said)
            alone = subprocess.run(['zcat', re.search(r'its output: (\S+\.gz)', said)[1]], capture_output=True, text=True).stdout
            self.assertNotIn(' | ', alone)
        with self.subTest("the whole's output is not counted again in the past times"):
            for f in held:
                f.close()
            run = self.lock('npm run test:integration')  # each suite: the median of 100 and 10 s
            self.assertIn('the test machine runs alpha delta (about 110 s); this computer runs beta gamma (about 110 s)', run.stderr)

    def test_a_half_run_here_on_changed_files_makes_the_whole_no_pass_of_the_commit(self):
        """A half cut off there waits for a slot here; files changed meanwhile are what it tests, so the whole is no pass
        of the commit (`+dirty`) and is not read as one later."""
        self.suites('alpha', 'beta', 'gamma', 'delta')
        for held, said, waits in ((3, 'split in two, both halves on the test machine', 2), (2, 'split in two: the test machine runs', 1)):
            with self.subTest(said):
                self.sha = self.new_files(f'{held}.txt')  # files of its own: nothing kept for them yet
                holders = self.hold(held)
                self.write('remote-state', 'lost')
                run = self.start('npm run test:integration')
                self.until(lambda: len(self.waiting()) == waits, 'the cut-off halves wait for a slot here')
                self.write('code/wt/tests/integration/alpha.mjs', 'changed meanwhile')
                for f in holders:
                    f.close()
                run = run.finish()
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertIn(said, run.stderr)
                whole = self.log()[-1]
                self.assertEqual((whole[9], whole[-1]), ('npm run test:integration', f'{self.sha}+dirty'))
                self.git('checkout', '--', '.')
                os.remove(f'{self.home}/remote-state')
                again = self.lock('npm run test:integration', {'KF_RESULTS': '1'})
                self.assertIn('ran there', again.stdout)  # run again, not read
                self.assertNotEqual(self.log()[-1][1], 'read')

    def test_a_lock_stopped_mid_split_stops_its_halves_on_the_test_machine(self):
        """Stopped (SIGTERM: an agent's own timeout, `kill <pid>`), the lock stops its halves' runs there too: they would
        hold the test machine's slots to their end, with nobody to read their results. With both halves there it still
        ends within #837's 10 s, 143, each half and the whole logged so."""
        def there():
            try:
                with open(f'{self.home}/remote-pids') as f:
                    return [int(line) for line in f]
            except FileNotFoundError:
                return []

        def alive(pid):
            try:
                with open(f'/proc/{pid}/stat') as f:
                    return f.read().rsplit(')', 1)[1].split()[0] != 'Z'
            except FileNotFoundError:
                return False

        self.suites('alpha', 'beta', 'gamma', 'delta')
        self.write('remote-state', 'hang')
        seen = []  # every stand-in run there this test started: none outlives it, red or green
        self.addCleanup(lambda: [os.kill(pid, signal.SIGKILL) for pid in seen if alive(pid)])
        for held, runs in ((3, 2), (0, 1)):  # both halves there; half there, half here
            with self.subTest(f'{runs} there'):
                if os.path.exists(f'{self.home}/remote-pids'):
                    os.remove(f'{self.home}/remote-pids')
                holders = self.hold(held)
                before = len(self.log()) if os.path.exists(f'{self.home}/.local/share/kf-run/suite-runs.log') else 0
                try:
                    run = self.start('npm run test:integration')
                    self.until(lambda: len(there()) >= runs, 'its halves started there')
                    seen.extend(there())
                    self.assertEqual(len(there()), runs)
                    if runs == 1:  # this computer's half (an echo) has ended and is logged: only the half there goes on
                        self.until(lambda: any(r[-2] == 'local' for r in self.log()[before:]), "this computer's half ended")
                    run.send_signal(signal.SIGTERM)  # this test's own run
                    self.assertEqual(run.wait(timeout=10), 143)
                    run.finish()
                    self.until(lambda: not any(alive(pid) for pid in there()), 'its runs there stopped')
                    rows = sorted((r[-2], r[4]) for r in self.log()[before:])
                    self.assertEqual(rows, [('remote', '143'), ('remote', '143'), ('split', '143')] if runs == 2 else
                                     [('local', '0'), ('remote', '143'), ('split', '143')])
                finally:
                    for f in holders:
                        f.close()


if __name__ == '__main__':
    unittest.main()
