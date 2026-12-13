"""Tests for `kf-nights` (#797): quiet hours, main's tests run again and again on the test machine at night. The real
command runs, with the real `kf-remote-test`, against stand-ins: a stand-in `ssh` on PATH plays the ThinkPad (as root:
kf-remote-test --state's read of its load) and the test VM (as brain: what it is asked runs in a folder standing for the VM's
home, in a session of its own as a remote command would), a stand-in `busctl` the Dell's own idle time, read
from a file: the clock of these tests, and a stand-in `kf-alert` writes what it would say. main is a bare repo here, `origin` of ~/code/KaijuFlow.

    python3 -I -m unittest discover -s tools/brain -p 'test_kf_nights.py'
"""
import os
import re
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
# root@<ThinkPad>: off when $KF_TEST_TP/off is there, else the command (kf-remote-test --state's load) runs here. brain@<VM>: off when $KF_TEST_VM/off is there, else
# the command runs in the VM's home, its own session. Every call is written to $KF_TEST_TP/asked or $KF_TEST_VM/asked.
SSH = '''#!/usr/bin/env bash
while [ $# -gt 0 ]; do case $1 in -*) [ ${#1} -eq 2 ] && shift; shift;; *@*) who=${1%@*}; shift; break;; *) shift;; esac; done
cmd="$*"
if [ "$who" = root ]; then
  printf '%s\\n' "$cmd" >> "$KF_TEST_TP/asked"
  [ -e "$KF_TEST_TP/off" ] && { echo "ssh: connect to host: No route to host" >&2; exit 255; }
  exec bash -c "$cmd"
fi
printf '%s\\n' "$cmd" | head -c 200 >> "$KF_TEST_VM/asked"; echo >> "$KF_TEST_VM/asked"
[ -e "$KF_TEST_VM/off" ] && { echo "ssh: connect to host port 2222: Connection refused" >&2; exit 255; }
cmd=${cmd//\\/home\\/brain\\//$KF_TEST_VM/}
cd "$KF_TEST_VM" && HOME=$KF_TEST_VM exec setsid -w bash -c "$cmd"
'''
SYSTEMD_RUN = '''#!/usr/bin/env bash
while [ $# -gt 0 ]; do case $1 in -p) shift 2;; -*) shift;; *) break;; esac; done
exec "$@"
'''
SUDO = '''#!/usr/bin/env bash
[ "$1" = -n ] && shift
exec "$@"
'''
# npm ci: makes node_modules. npm run <script>: writes "<script> <commit>" to $HOME/ran; exits with the first
# line of $HOME/outcomes/<script> (taken), else 0; waits while $HOME/hold-<script> is there, writing $HOME/held-<script>.
NPM = '''#!/usr/bin/env bash
dir=.; [ "$1" = --prefix ] && { dir=$2; shift 2; }
case $1 in
  ci) mkdir -p "$dir/node_modules"; exit 0;;
  run) script=$2;;
  *) echo "stand-in npm: $*" >&2; exit 64;;
esac
echo "$script $(git rev-parse HEAD)" >> "$HOME/ran"
if [ -e "$HOME/hold-$script" ]; then
  echo $$ > "$HOME/held-$script"
  while [ -e "$HOME/hold-$script" ]; do sleep 0.1; done
fi
code=0
if [ -s "$HOME/outcomes/$script" ]; then code=$(head -1 "$HOME/outcomes/$script"); sed -i 1d "$HOME/outcomes/$script"; fi
echo "output of $script, exit $code"
exit "$code"
'''
NPX = '#!/usr/bin/env bash\nexit 0\n'
# busctl --user call org.gnome.Mutter.IdleMonitor ...: the Dell's idle time, from $HOME/here-idle-s (none: no answer).
# Every call is written to $HOME/busctl-asked.
BUSCTL = '''#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$HOME/busctl-asked"
[ -f "$HOME/here-idle-s" ] || { echo "Failed to connect to bus" >&2; exit 1; }
echo "t $(( $(cat "$HOME/here-idle-s") * 1000 ))"
'''
KF_ALERT = '#!/usr/bin/env bash\nprintf "%s\\n" "$*" >> "$HOME/alerts"\n'

HOURS = 3600
TESTS = ('check', 'test:a4', 'test:integration')


class Nights(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.realpath(tmp.name)
        self.vm, self.tp = f'{self.home}/vm', f'{self.home}/thinkpad'
        path = [d for d in os.environ['PATH'].split(':') if d]
        self.env = dict(os.environ, HOME=self.home, KF_TEST_VM=self.vm, KF_TEST_TP=self.tp, KF_NIGHTS_POLL_S='0.2',
                        PATH=':'.join([f'{self.home}/bin', *path]), GIT_CONFIG_GLOBAL='/dev/null',
                        **{f'GIT_{who}_{what}': 'test@example.invalid' for who in ('AUTHOR', 'COMMITTER') for what in ('NAME', 'EMAIL')})
        for name in ('KF_VM_HOST', 'KF_VM_PORT', 'GIT_SSH_COMMAND', 'GIT_SSH', 'KF_NIGHTS', 'KF_NIGHTS_IDLE_H', 'KF_RESULTS'):
            self.env.pop(name, None)
        for name, text in (('ssh', SSH), ('systemd-run', SYSTEMD_RUN), ('sudo', SUDO), ('npm', NPM), ('npx', NPX),
                           ('busctl', BUSCTL), ('kf-alert', KF_ALERT)):
            os.chmod(self.write(f'bin/{name}', text), 0o755)
        os.symlink(f'{HERE}/kf-remote-test', f'{self.home}/bin/kf-remote-test')
        for key in ('kf_vm_ed25519', 'thinkpad_ed25519'):  # stand-ins: the stand-in ssh reads none
            self.write(f'.ssh/{key}', 'stand-in key\n')
        self.write('vm/.nvm/nvm.sh', '')
        os.makedirs(self.tp)
        subprocess.run(['git', 'init', '-q', '--bare', f'{self.vm}/kf.git'], env=self.env, check=True)
        self.origin = f'{self.home}/origin.git'
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', self.origin], env=self.env, check=True)
        self.wt = f'{self.home}/author'  # where main's commits are made and pushed from
        self.write('author/package-lock.json', '{}\n')
        self.write('author/.gitignore', 'node_modules/\n')
        self.git('init', '-q', '-b', 'main')
        self.git('remote', 'add', 'origin', self.origin)
        self.first = self.push_commit('first')
        subprocess.run(['git', 'clone', '-q', self.origin, f'{self.home}/code/KaijuFlow'], env=self.env, check=True,
                       capture_output=True)
        self.nights = f'{self.home}/.local/share/kf-run/nights'

    def write(self, path, text):
        path = os.path.join(self.home, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)
        return path

    def read(self, path, default=''):
        try:
            with open(path) as f:
                return f.read()
        except FileNotFoundError:
            return default

    def git(self, *argv):
        return subprocess.run(['git', *argv], cwd=self.wt, env=self.env, check=True, capture_output=True,
                              text=True).stdout.strip()

    def push_commit(self, message):
        self.write('author/app.txt', f'{message}\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', message)
        self.git('push', '-q', 'origin', 'main')
        return self.git('rev-parse', 'HEAD')

    def idle(self, seconds):
        """The Dell's keyboard and mouse were last used `seconds` ago."""
        self.write('here-idle-s', f'{seconds}\n')

    def looks(self):
        """How many times the Dell's idle time has been asked for."""
        try:
            return len(self.read(f'{self.home}/busctl-asked').splitlines())
        except FileNotFoundError:
            return 0

    def start(self, *argv, **env):
        out = tempfile.TemporaryFile('w+')
        self.addCleanup(out.close)
        proc = subprocess.Popen([f'{HERE}/kf-nights', *argv], env={**self.env, **env}, cwd=self.home, stdout=out,
                                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(lambda: proc.poll() is None and (os.killpg(proc.pid, 9), proc.wait()))
        return proc, out

    def nights_run(self, *argv, **env):
        proc, out = self.start(*argv, **env)
        code = proc.wait(timeout=120)
        out.seek(0)
        return subprocess.CompletedProcess(argv, code, out.read())

    def ran(self):
        """What the stand-in VM ran: (script, commit) in order."""
        return [tuple(line.split()) for line in self.read(f'{self.vm}/ran').splitlines()]

    def wait_for(self, what, timeout=60):
        end = time.time() + timeout
        while not what():
            if time.time() > end:
                self.fail('waited in vain')
            time.sleep(0.05)

    def log_lines(self):
        logs = sorted(f for f in os.listdir(self.nights) if f.endswith('.log'))
        return {f: self.read(f'{self.nights}/{f}').splitlines() for f in logs}

    def test_no_night_runs_nothing(self):
        cases = (('the Dell used a minute under 4 hours ago', lambda: self.idle(4 * HOURS - 60), {}),
                 ("the Dell's idle time not read", lambda: os.remove(f'{self.home}/here-idle-s'), {}),
                 ('the ThinkPad off', lambda: (self.idle(7 * HOURS), self.write('thinkpad/off', '')), {}),
                 ('the test VM off', lambda: (self.idle(7 * HOURS), self.write('vm/off', '')), {}),
                 ('turned off by KF_NIGHTS=0', lambda: self.idle(7 * HOURS), {'KF_NIGHTS': '0'}),
                 ('turned off by nights.off', lambda: (self.idle(7 * HOURS), self.write('.local/share/kf-run/nights.off', '')), {}))
        for name, setup, env in cases:
            with self.subTest(name):
                setup()
                run = self.nights_run('--rounds', '1', **env)
                self.assertEqual(run.returncode, 0, run.stdout)
                self.assertEqual(self.ran(), [])
                for off in ('thinkpad/off', 'vm/off', '.local/share/kf-run/nights.off'):
                    if os.path.exists(f'{self.home}/{off}'):
                        os.remove(f'{self.home}/{off}')

    def test_night_is_read_from_the_dells_own_idle_time_and_never_from_the_thinkpad(self):
        self.idle(4 * HOURS)
        self.nights_run('--rounds', '1')
        self.assertEqual(len(self.ran()), 3, 'night')
        asked = self.read(f'{self.home}/busctl-asked').splitlines()
        self.assertTrue(asked)
        self.assertEqual(set(asked), {'--user call org.gnome.Mutter.IdleMonitor /org/gnome/Mutter/IdleMonitor/Core '
                                      'org.gnome.Mutter.IdleMonitor GetIdletime'})
        self.assertNotIn('Idle', self.read(f'{self.tp}/asked'))

    def test_a_night_runs_mains_three_tests_round_and_round_on_the_test_machine(self):
        self.idle(4 * HOURS)
        run = self.nights_run('--rounds', '2')
        self.assertEqual(run.returncode, 0, run.stdout)
        ran = self.ran()
        self.assertEqual(sorted(ran), sorted([(t, self.first) for t in TESTS] * 2), run.stdout)
        [(name, lines)] = self.log_lines().items()
        self.assertEqual(len(lines), 6)
        for line in lines:
            start, seconds, code, sha, command, kept = line.split('\t')
            self.assertRegex(start, r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
            self.assertEqual((code, sha, kept), ('0', self.first, '-'))
            self.assertIn(command, [f'npm run {t}' for t in TESTS])
        self.assertEqual(self.read(f'{self.home}/alerts'), '', 'a night with no fail says nothing')
        self.idle(5)
        self.nights_run()
        self.assertEqual(self.read(f'{self.home}/alerts'), '', 'a night with no fail says nothing')

    def test_a_night_runs_the_tests_kf_merge_runs_from_its_one_list(self):  # #773's review, standards 6
        import importlib
        import sys
        from unittest import mock
        sys.path.insert(0, HERE)
        import kf_merge
        import kf_nights
        self.addCleanup(importlib.reload, kf_nights)
        with mock.patch.object(kf_merge, 'TESTS', kf_merge.TESTS + ('test:new',)):
            self.assertEqual(importlib.reload(kf_nights).TESTS, tuple(f'npm run {t}' for t in kf_merge.TESTS))

    def test_at_most_two_run_at_once(self):
        self.idle(7 * HOURS)
        for t in TESTS:
            self.write(f'vm/hold-{t}', '')
        proc, out = self.start()
        self.wait_for(lambda: len(self.ran()) == 2)
        time.sleep(1)
        self.assertEqual(len(self.ran()), 2)
        held = [t for t in TESTS if os.path.exists(f'{self.vm}/held-{t}')]
        self.assertEqual(held, list(TESTS[:2]))
        os.remove(f'{self.vm}/hold-check')
        self.wait_for(lambda: len(self.ran()) == 3)
        self.assertEqual(self.ran()[2][0], 'test:integration')
        self.idle(10)
        proc.wait(timeout=30)

    def test_the_night_ends_when_the_dell_is_used_and_its_runs_stop(self):
        self.idle(7 * HOURS)
        self.write('vm/hold-check', '')
        proc, out = self.start()
        self.wait_for(lambda: os.path.exists(f'{self.vm}/held-check'))
        pid = int(self.read(f'{self.vm}/held-check'))
        self.idle(30)  # someone used it
        self.assertEqual(proc.wait(timeout=30), 0)
        self.wait_for(lambda: not os.path.exists(f'/proc/{pid}'), timeout=20)  # the run in the VM was stopped
        before = len(self.ran())
        time.sleep(1)
        self.assertEqual(len(self.ran()), before, 'nothing more starts')
        [(name, lines)] = self.log_lines().items()
        self.assertNotIn('npm run check', [line.split('\t')[4] for line in lines], 'a stopped run is no result')
        self.assertFalse(os.path.exists(f'{self.nights}/current.json'))
        out.seek(0)
        said = out.read()
        self.assertIn('the night is over', said)
        self.assertIn('begins: the Dell unused for 7.0 hours', said)  # it names the machine (rules.md "The Dell and the ThinkPad")
        self.assertIn('someone used the Dell', said)

    def clock(self, at):
        """The clock kf-nights counts a silence on (KF_NIGHTS_CLOCK): it stands still until the test moves it."""
        self.now = at
        os.replace(self.write('clock.new', f'{at}\n'), f'{self.home}/clock')

    def test_a_night_outlasts_a_short_gap_in_the_dells_idle_time_and_ends_on_a_long_one(self):
        self.idle(7 * HOURS)
        self.write('vm/hold-check', '')
        # The gap is short by count (two looks that found no answer, then two that did), on a clock that stands still (#585's
        # rule, testing.md: by count, not by the clock); the long one is the 5 minutes, the clock moved on by them.
        self.clock(1000)
        proc, out = self.start(KF_NIGHTS_CLOCK=f'{self.home}/clock')
        self.wait_for(lambda: os.path.exists(f'{self.vm}/held-check'))
        pid = int(self.read(f'{self.vm}/held-check'))
        looks = self.looks()
        os.remove(f'{self.home}/here-idle-s')
        self.wait_for(lambda: self.looks() >= looks + 2)
        looks = self.looks()
        self.idle(7 * HOURS)
        self.wait_for(lambda: self.looks() >= looks + 2)
        self.assertIsNone(proc.poll(), 'a short gap: the night goes on')
        self.assertTrue(os.path.exists(f'/proc/{pid}'), 'and its run')
        os.remove(f'{self.home}/here-idle-s')
        looks = self.looks()
        self.wait_for(lambda: self.looks() >= looks + 2)  # a look that still read it has taken its time by now
        self.assertIsNone(proc.poll(), 'the gap is not long yet')
        self.clock(self.now + 300)
        self.assertEqual(proc.wait(timeout=30), 0)
        self.wait_for(lambda: not os.path.exists(f'/proc/{pid}'), timeout=20)
        out.seek(0)
        self.assertIn("stopped: the Dell's idle time cannot be read", out.read())
        self.assertTrue(os.path.exists(f'{self.nights}/current.json'), 'not known to be used: the same night when it answers')

    def test_a_night_outlasts_a_short_silence_of_the_test_machine_and_ends_on_a_long_one(self):
        """The ThinkPad's SSH refuses the Dell for a while after others' bursts of connections (OpenSSH's penalties)."""
        self.idle(7 * HOURS)
        self.write('vm/hold-check', '')
        self.write('vm/hold-test:a4', '')
        # Each silence is short by count (two tries that found no answer), on a clock that stands still (#585's rule,
        # testing.md: by count, not by the clock); between the two silences' starts the clock moves on by more than the 5 minutes.
        self.clock(1000)
        proc, out = self.start(KF_NIGHTS_CLOCK=f'{self.home}/clock')
        self.wait_for(lambda: os.path.exists(f'{self.vm}/held-test:a4') and os.path.exists(f'{self.vm}/held-check'))
        pid = int(self.read(f'{self.vm}/held-test:a4'))
        tries = self.read(f'{self.vm}/asked').count('\ntrue\n')
        self.write('vm/off', '')
        os.remove(f'{self.vm}/hold-check')  # check ends; integration's start finds the test machine silent
        self.wait_for(lambda: self.read(f'{self.vm}/asked').count('\ntrue\n') >= tries + 2)
        os.remove(f'{self.vm}/off')
        self.wait_for(lambda: ('test:integration', self.first) in self.ran())
        self.assertIsNone(proc.poll(), 'a short silence: the night goes on')
        self.assertTrue(os.path.exists(f'/proc/{pid}'), 'and its run')
        self.clock(self.now + 301)  # answered since: a new silence counts from its own start
        tries = self.read(f'{self.vm}/asked').count('\ntrue\n')
        self.write('vm/off', '')
        self.wait_for(lambda: self.read(f'{self.vm}/asked').count('\ntrue\n') >= tries + 2)
        self.assertIsNone(proc.poll(), 'another short silence: the night goes on')
        self.clock(self.now + 300)
        self.assertEqual(proc.wait(timeout=30), 0)
        self.wait_for(lambda: not os.path.exists(f'/proc/{pid}'), timeout=20)
        out.seek(0)
        self.assertIn('stopped: the test machine does not answer', out.read())
        self.assertTrue(os.path.exists(f'{self.nights}/current.json'), 'not known to be used: the same night when it answers')

    def test_the_same_night_goes_on_in_one_log_and_a_new_night_gets_its_own(self):
        self.idle(7 * HOURS)
        self.nights_run('--rounds', '1')
        self.nights_run('--rounds', '1')
        self.assertEqual([len(lines) for lines in self.log_lines().values()], [6])
        self.idle(60)
        self.nights_run('--rounds', '1')
        self.assertEqual(len(self.ran()), 6, 'a day: nothing runs')
        time.sleep(1.1)
        self.idle(4 * HOURS)
        self.nights_run('--rounds', '1')
        self.assertEqual([len(lines) for lines in self.log_lines().values()], [6, 3])

    def test_a_flaky_test_is_kept_and_told_once_someone_is_here(self):
        self.idle(7 * HOURS)
        self.write('vm/outcomes/test:a4', '1\n0\n')  # fails, then passes on the same commit: flaky
        self.write('vm/outcomes/check', '2\n2\n')  # fails every time on this commit
        run = self.nights_run('--rounds', '2')
        self.assertEqual(run.returncode, 0, run.stdout)
        [(name, lines)] = self.log_lines().items()
        night = name[:-len('.log')]
        failed = [line.split('\t') for line in lines if line.split('\t')[2] != '0']
        self.assertEqual(sorted((f[2], f[4]) for f in failed), [('1', 'npm run test:a4'), ('2', 'npm run check'), ('2', 'npm run check')])
        for f in failed:
            self.assertTrue(f[5].startswith(f'{self.nights}/{night}/'), f[5])
            self.assertIn(f'output of {f[4][len("npm run "):]}, exit {f[2]}', self.read(f[5]))
        summary = self.read(f'{self.nights}/{night}-summary.md')
        flaky = summary.split('## Flaky')[1].split('##')[0]
        a4_out = [f[5] for f in failed if f[4] == 'npm run test:a4'][0]
        self.assertIn('`npm run test:a4`', flaky)
        self.assertIn(self.first[:9], flaky)
        self.assertIn(a4_out, flaky)
        self.assertNotIn('npm run check', flaky)
        self.assertIn('`npm run check`', summary.split('## Failed every time')[1].split('##')[0])
        self.assertEqual(self.read(f'{self.home}/alerts'), '', 'told only once someone is here')

        self.idle(3 * HOURS)  # not night, but nobody here now
        self.nights_run()
        self.assertEqual(self.read(f'{self.home}/alerts'), '')
        self.idle(4)  # someone sits down here
        self.nights_run()
        alerts = self.read(f'{self.home}/alerts').splitlines()
        self.assertEqual(len(alerts), 1)
        self.assertIn(f'{self.nights}/{night}-summary.md', alerts[0])
        self.assertRegex(alerts[0], r'1 flaky')
        self.nights_run()
        self.assertEqual(len(self.read(f'{self.home}/alerts').splitlines()), 1, 'told once')

    def test_a_commit_moving_on_main_mid_night_is_tested_from_then_on(self):
        self.idle(7 * HOURS)
        self.write('vm/hold-check', '')
        proc, out = self.start('--rounds', '2')
        self.wait_for(lambda: [r[0] for r in self.ran()].count('test:a4') == 2
                      and [r[0] for r in self.ran()].count('test:integration') == 2)
        second = self.push_commit('second')
        os.remove(f'{self.vm}/hold-check')
        self.assertEqual(proc.wait(timeout=60), 0)
        checks = [sha for script, sha in self.ran() if script == 'check']
        self.assertEqual(checks, [self.first, second])
        [(name, lines)] = self.log_lines().items()
        self.assertEqual(sorted(line.split('\t')[3] for line in lines if line.split('\t')[4] == 'npm run check'),
                         sorted([self.first, second]))
        summary = self.read(f'{self.nights}/{name[:-4]}-summary.md')
        self.assertTrue(re.search(second[:9], summary), summary)


if __name__ == '__main__':
    unittest.main()
