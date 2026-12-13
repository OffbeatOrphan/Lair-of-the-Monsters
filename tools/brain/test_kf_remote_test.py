"""Tests for `kf-remote-test`'s runs in the test VM (#794: each slot keeps its checkout and its installed packages). The
real command runs against a stand-in VM: a stand-in `ssh` on PATH runs what it is asked in a folder standing for the VM's
home (no real ssh), with stand-ins for npm, npx, systemd-run and sudo there, and a real git repo here.

    python3 -I -m unittest discover -s tools/brain -p 'test_kf_remote_test.py'
"""
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
# ssh [options] brain@host <command>: the command runs in the stand-in VM's home, as the VM's login shell would run it;
# the VM's own paths (/home/brain/...) are that folder's. Every call's command is written to $VM/ssh-asked; each answer takes
# $VM/ssh-slow seconds when that file is there.
SSH = '''#!/usr/bin/env bash
while [ $# -gt 0 ]; do case $1 in -*) [ ${#1} -eq 2 ] && shift; shift;; *@*) shift; break;; *) shift;; esac; done
cmd="$*"; cmd=${cmd//\\/home\\/brain\\//$KF_TEST_VM/}
unset KF_RUN_LABEL  # ssh sends none of the caller's settings
echo "$cmd" | head -c 200 >> "$KF_TEST_VM/ssh-asked"; echo >> "$KF_TEST_VM/ssh-asked"
# $VM/push-refused holds n: the next n pushes are refused, as the VM's git refuses one of two pushes of a commit at once.
n=$(cat "$KF_TEST_VM/push-refused" 2>/dev/null || echo 0)
if [[ $cmd == git-receive-pack* ]] && [ "$n" -gt 0 ]; then
  echo $((n-1)) > "$KF_TEST_VM/push-refused"; echo "error: unable to migrate objects to permanent storage" >&2; exit 1
fi
[ -s "$KF_TEST_VM/ssh-slow" ] && sleep "$(cat "$KF_TEST_VM/ssh-slow")"
cd "$KF_TEST_VM" && HOME=$KF_TEST_VM exec bash -c "$cmd"
'''
# systemd-run --user --scope [-q] [-p X]... <command>: runs the command, without a scope; a description given goes to
# $HOME/scopes, a line each.
SYSTEMD_RUN = '''#!/usr/bin/env bash
while [ $# -gt 0 ]; do case $1 in -p) shift 2;; --description=*) echo "${1#*=}" >> "$HOME/scopes"; shift;; -*) shift;; *) break;; esac; done
exec "$@"
'''
SUDO = '''#!/usr/bin/env bash
[ "$1" = -n ] && shift
exec "$@"
'''
# npm ci, npm --prefix ui ci: writes each install to $HOME/installs and makes node_modules, holding a copy of the lock file it installed (with .bin/playwright for the
# root). $HOME/npm-fail: fails; $HOME/npm-cut: the run is cut off mid-install (its whole session killed).
NPM = '''#!/usr/bin/env bash
dir=.; [ "$1" = --prefix ] && { dir=$2; shift 2; }
[ "$1" = ci ] || { echo "stand-in npm: $*" >&2; exit 64; }
echo "npm ci in $dir" >> "$HOME/installs"
[ -e "$HOME/npm-fail" ] && { echo "npm ERR! stand-in failure" >&2; exit 1; }
rm -rf "$dir/node_modules"; mkdir -p "$dir/node_modules/.bin"
[ -e "$HOME/npm-cut" ] && { rm "$HOME/npm-cut"; kill -KILL 0; }
cp "$dir/package-lock.json" "$dir/node_modules/installed"
[ "$dir" = . ] && printf '#!/bin/sh\\n' > node_modules/.bin/playwright && chmod +x node_modules/.bin/playwright
exit 0
'''
NPX = '''#!/usr/bin/env bash
echo "npx $*" >> "$HOME/installs"
'''


class StandInVM(unittest.TestCase):
    """A stand-in VM and a repo here (`self.wt`), for the tests of `kf-remote-test` and of the tools that call it."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.realpath(tmp.name)
        self.vm = f'{self.home}/vm'
        path = [d for d in os.environ['PATH'].split(':') if d]
        self.env = dict(os.environ, HOME=self.home, KF_TEST_VM=self.vm, PATH=':'.join([f'{self.home}/bin', *path]),
                        GIT_CONFIG_GLOBAL='/dev/null',
                        **{f'GIT_{who}_{what}': 'test@example.invalid' for who in ('AUTHOR', 'COMMITTER') for what in ('NAME', 'EMAIL')})
        for name in ('KF_VM_HOST', 'KF_VM_PORT', 'GIT_SSH_COMMAND', 'GIT_SSH', 'KF_RUN_LABEL'):
            self.env.pop(name, None)
        for name, text in (('ssh', SSH), ('systemd-run', SYSTEMD_RUN), ('sudo', SUDO), ('npm', NPM), ('npx', NPX)):
            os.chmod(self.write(f'bin/{name}', text), 0o755)
        for key in ('kf_vm_ed25519', 'thinkpad_ed25519'):  # stand-ins: the stand-in ssh reads none
            self.write(f'.ssh/{key}', 'stand-in key\n')
        self.write('vm/.nvm/nvm.sh', '')
        subprocess.run(['git', 'init', '-q', '--bare', f'{self.vm}/kf.git'], env=self.env, check=True)
        self.wt = f'{self.home}/code/wt'
        self.write('code/wt/package-lock.json', '{"root": 1}\n')
        self.write('code/wt/ui/package-lock.json', '{"ui": 1}\n')
        self.write('code/wt/app.txt', 'one\n')
        self.write('code/wt/.gitignore', 'node_modules/\ndist/\n')  # as the repo's own
        self.git('init', '-q', '-b', 'work')
        self.commit('first')

    def write(self, path, text):
        path = os.path.join(self.home, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)
        return path

    def git(self, *argv):
        return subprocess.run(['git', *argv], cwd=self.wt, env=self.env, check=True, capture_output=True,
                              text=True).stdout.strip()

    def commit(self, message):
        self.git('add', '-A')
        self.git('commit', '-q', '-m', message)
        return self.git('rev-parse', 'HEAD')

    def run_there(self, command, rev='HEAD', env=None):
        with tempfile.TemporaryFile('w+') as out, tempfile.TemporaryFile('w+') as err:
            code = subprocess.run([f'{HERE}/kf-remote-test', rev, '--', command], env={**self.env, **(env or {})}, cwd=self.wt, stdout=out,
                                  stderr=err, stdin=subprocess.DEVNULL, timeout=60).returncode
            out.seek(0), err.seek(0)
            return subprocess.CompletedProcess(command, code, out.read(), err.read())


    def hold_slots(self, *names):
        """Holds the stand-in VM's slot locks, as other runs would."""
        for name in names:
            holder = subprocess.Popen(['flock', f'{self.vm}/{name}', 'sleep', '60'])
            self.addCleanup(holder.wait)
            self.addCleanup(holder.kill)
        deadline = time.time() + 10
        for name in names:
            while subprocess.run(['flock', '-n', f'{self.vm}/{name}', 'true']).returncode == 0:
                self.assertLess(time.time(), deadline, f'{name} never held')
                time.sleep(0.05)

class RemoteTest(StandInVM):
    def installs(self):
        """What the stand-in VM installed since the last look."""
        path = f'{self.vm}/installs'
        if not os.path.exists(path):
            return []
        with open(path) as f:
            lines = f.read().splitlines()
        os.remove(path)
        return lines

    INSTALL = ['npm ci in .', 'npm ci in ui', 'npx playwright install chromium-headless-shell']

    def test_the_vm_has_five_slots(self):
        """Owner, 2026-12-09: five slots on the test machine; a sixth run finds none."""
        self.hold_slots(*[f'.kf-remote{n}.lock' for n in ('', 2, 3, 4)])
        run = self.run_there('true')
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('(kf-remote5.lock)', run.stderr)
        self.hold_slots('.kf-remote5.lock')
        code = subprocess.run([f'{HERE}/kf-remote-test', '--if-free', 'HEAD', '--', 'true'], env=self.env, cwd=self.wt,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=60).returncode
        self.assertEqual(code, 73)

    def test_a_second_run_of_the_same_commit_installs_nothing(self):
        first = self.run_there('cat app.txt node_modules/installed')
        self.assertEqual((first.returncode, first.stdout), (0, 'one\n{"root": 1}\n'), first.stderr)
        self.assertEqual(self.installs(), self.INSTALL)
        second = self.run_there('cat app.txt node_modules/installed ui/node_modules/installed')
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(second.stdout.splitlines()[0], 'one')
        self.assertEqual(self.installs(), [])

    def test_a_run_finds_its_commit_clean_but_for_the_installed_packages(self):
        self.run_there('echo changed > app.txt; mkdir -p dist; touch dist/server.js left.txt node_modules/kept ui/node_modules/kept')
        self.installs()
        self.write('code/wt/app.txt', 'two\n')
        self.commit('second')
        run = self.run_there('cat app.txt; git status --porcelain --ignored; ls node_modules/kept ui/node_modules/kept')
        self.assertEqual((run.returncode, run.stdout), (0, 'two\n!! node_modules/\n!! ui/node_modules/\nnode_modules/kept\nui/node_modules/kept\n'),
                         run.stderr)
        self.assertEqual(self.installs(), [])

    def test_a_changed_lock_file_installs_again(self):
        self.run_there('true')
        self.installs()
        for lock in ('package-lock.json', 'ui/package-lock.json'):
            with self.subTest(lock):
                self.write(f'code/wt/{lock}', f'{{"changed": "{lock}"}}\n')
                self.commit(f'{lock} changed')
                run = self.run_there(f'cat {os.path.dirname(lock) or "."}/node_modules/installed')
                self.assertEqual((run.returncode, run.stdout), (0, f'{{"changed": "{lock}"}}\n'), run.stderr)
                self.assertEqual(self.installs(), self.INSTALL)
        with self.subTest('back to an older commit: its packages again'):
            run = self.run_there('cat node_modules/installed ui/node_modules/installed', 'HEAD~2')
            self.assertEqual((run.returncode, run.stdout), (0, '{"root": 1}\n{"ui": 1}\n'), run.stderr)
            self.assertEqual(self.installs(), self.INSTALL)

    def test_an_install_that_failed_or_was_cut_off_is_done_again(self):
        self.run_there('true')
        self.installs()
        self.write('code/wt/package-lock.json', '{"root": 2}\n')
        self.commit('second')
        for how, failed in (('failed', ('npm-fail', 70, 'npm ci failed in the VM')), ('cut off', ('npm-cut', 137, ''))):
            with self.subTest(how):
                self.write(f'vm/{failed[0]}', '')
                run = self.run_there('echo ran')
                self.assertEqual((run.returncode, run.stdout), (failed[1], ''), run.stderr)
                self.assertIn(failed[2], run.stderr)
                self.assertEqual(self.installs()[0], 'npm ci in .')
                if os.path.exists(f'{self.vm}/npm-fail'):
                    os.remove(f'{self.vm}/npm-fail')
                # The commit whose packages were there before: the cut-off install changed them, so they come again.
                run = self.run_there('cat node_modules/installed', 'HEAD~1')
                self.assertEqual((run.returncode, run.stdout), (0, '{"root": 1}\n'), run.stderr)
                self.assertEqual(self.installs(), self.INSTALL)

    def test_packages_a_run_removed_are_installed_again(self):
        for gone in ('node_modules', 'ui/node_modules'):
            with self.subTest(gone):
                self.run_there(f'rm -rf {gone}')
                self.installs()
                run = self.run_there('cat node_modules/installed ui/node_modules/installed')
                self.assertEqual((run.returncode, run.stdout), (0, '{"root": 1}\n{"ui": 1}\n'), run.stderr)
                self.assertEqual(self.installs(), self.INSTALL)

    def test_the_runs_line_says_whether_the_packages_were_kept(self):
        def line(run):
            [said] = [x for x in run.stderr.splitlines() if x.startswith('kf-remote-test:')]
            return said
        first = line(self.run_there('true'))
        self.assertRegex(first, r'^kf-remote-test: [0-9a-f]{7,} first on \S+ \(kf-remote\.lock\), \d+ threads, packages installed again$')
        self.assertTrue(line(self.run_there('true')).endswith(', packages kept'))

    def kf_remote_test_in_the_vm(self):
        """A copy of kf-remote-test outside /home/brain (the stand-in ssh takes that for the VM's home), for --state."""
        copy = f'{self.home}/bin/kf-remote-test'
        shutil.copy(f'{HERE}/kf-remote-test', copy)
        for key in ('kf_vm_ed25519', 'thinkpad_ed25519'):  # it runs in the stand-in VM, whose HOME is there
            self.write(f'vm/.ssh/{key}', 'stand-in key\n')
        return copy

    def test_a_labelled_run_says_its_label_in_the_vm(self):
        """kf-merge's runs say which pull request they merge (KF_RUN_LABEL): in the run's line, its scope there and --state."""
        inside = self.kf_remote_test_in_the_vm()
        run = self.run_there(f'{inside} --state', env={'KF_RUN_LABEL': 'merging #12'})
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertRegex(run.stderr, r'(?m)^kf-remote-test: merging #12: [0-9a-f]{7,} first on \S+ \(kf-remote\.lock\), ')
        state = run.stdout.splitlines()
        self.assertRegex(state[0], r'^slots=4 vmcpus=\d+ vmload=\S+ vmmem=\d+ hostload=\S+ hostmem=\d+$')
        self.assertEqual(state[1:], ['kf-remote.lock: merging #12'])
        with open(f'{self.vm}/scopes') as f:
            self.assertEqual(f.read(), f'merging #12: {inside} --state\n')

    def test_a_run_with_no_label_looks_as_before(self):
        self.run_there('true', env={'KF_RUN_LABEL': 'merging #12'})
        run = self.run_there(f'{self.kf_remote_test_in_the_vm()} --state')
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(len(run.stdout.splitlines()), 1, run.stdout)
        self.assertNotIn('merging', run.stderr)
        with open(f'{self.vm}/scopes') as f:
            self.assertEqual(f.read().splitlines(), ['merging #12: true'])

    def test_reads_at_once_share_the_slots_labels(self):
        """A taken slot's label is in every --state reader's answer, one that shared another's read (#813) too."""
        self.write('vm/slots/kf-remote.label', 'merging #12\n')
        self.hold_slots('.kf-remote.lock')
        self.write('vm/ssh-slow', '1')
        readers = [subprocess.Popen([f'{HERE}/kf-remote-test', '--state'], env=self.env, cwd=self.wt, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True) for _ in range(4)]
        said = [(r.wait(timeout=60), *r.communicate()) for r in readers]
        self.assertEqual({(code, *out.splitlines()[1:]) for code, out, _ in said}, {(0, 'kf-remote.lock: merging #12')}, said)
        with open(f'{self.vm}/ssh-asked') as f:
            self.assertLess(f.read().count("printf 'hostload="), 4)  # some shared a read

    def test_a_slots_checkout_outlives_a_cleanup_of_the_vms_repo(self):
        """The slot's last commit is reachable from no ref there once its run ends, so a gc of the VM's repo may remove it."""
        self.run_there('true')
        self.git('checkout', '-q', '--orphan', 'other')
        self.write('code/wt/app.txt', 'two\n')
        self.commit('unrelated')
        kf = ['git', '--git-dir', f'{self.vm}/kf.git']
        subprocess.run([*kf, 'gc', '-q', '--prune=now'], env=self.env, check=True)
        self.assertEqual(subprocess.run([*kf, 'count-objects', '-v'], env=self.env, capture_output=True, text=True).stdout
                         .splitlines()[:3:2], ['count: 0', 'in-pack: 0'])
        run = self.run_there('cat app.txt')
        self.assertEqual((run.returncode, run.stdout), (0, 'two\n'), run.stderr)
        self.assertEqual(subprocess.run(['git', '--git-dir', f'{self.vm}/kf.git', 'for-each-ref', '--format=%(refname)',
                                         'refs/runs'], env=self.env, capture_output=True, text=True).stdout, '')

    def test_a_refused_push_is_sent_again(self):
        """Both halves of a split sent at once (#826): the VM's git may refuse one of two pushes of the same commit (it
        failed to store the same pack the other push stored); sent again, the commit is there."""
        self.write('vm/push-refused', '2')
        run = self.run_there('cat app.txt')
        self.assertEqual((run.returncode, run.stdout), (0, 'one\n'), run.stderr)
        with self.subTest('refused each time: it could not be sent'):
            self.write('vm/push-refused', '9')
            run = self.run_there('cat app.txt')
            self.assertEqual(run.returncode, 75, run.stderr)
            self.assertIn('could not send', run.stderr)

    def started(self, command, **env):
        """A run started in the background, as another caller's; its process, in a process group of its own that holds
        its side in the stand-in VM too. After the test, once every other clean-up has stopped what it holds, `ended`
        waits for all of them (#940)."""
        if not getattr(self, 'groups', None):
            self.groups = []
            self.addCleanup(self.ended)
        run = subprocess.Popen([f'{HERE}/kf-remote-test', 'HEAD', '--', command], env={**self.env, **env}, cwd=self.wt,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               start_new_session=True)
        self.groups.append(run.pid)
        self.addCleanup(run.wait)
        self.addCleanup(run.terminate)
        return run

    def ended(self):
        """Waits until nothing a run of `started` began goes on, here or in the stand-in VM, whose EXIT trap takes the
        run's ref away once its caller is gone: a test's folder deleted meanwhile failed with "Directory not empty" (#940).
        Its run ended here first: the VM's side stops when its channel closes."""
        deadline = time.time() + 60
        for group in getattr(self, 'groups', []):
            while True:
                try:
                    os.killpg(group, 0)
                except ProcessLookupError:
                    break
                if time.time() > deadline:
                    os.killpg(group, signal.SIGKILL)  # this test's own run only
                    self.fail(f'the run of process group {group} never ended in the stand-in VM')
                time.sleep(0.05)

    def slots(self):
        done = subprocess.run([f'{HERE}/kf-remote-test', '--slots'], env=self.env, cwd=self.wt, capture_output=True,
                              text=True, stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return [line.split('\t') for line in done.stdout.splitlines()]

    def test_slots_says_what_runs_in_each_of_its_slots_and_what_waits(self):  # #840
        sha = self.git('rev-parse', 'HEAD')
        self.assertEqual(self.slots(), [['slot', f'kf-remote{n}.lock', 'free'] for n in ('', 2, 3, 4, 5)])
        self.started('sleep 30', KF_RUN_FOR='trample #12')
        deadline = time.time() + 20
        while self.slots()[0][2] != 'busy':
            self.assertLess(time.time(), deadline, 'the run never took its slot')
            time.sleep(0.1)
        self.hold_slots(*[f'.kf-remote{n}.lock' for n in (2, 3, 4, 5)])  # held by a run with no note (an older one)
        self.started('sleep 31')  # waits for a slot
        while len(self.slots()) < 6:
            self.assertLess(time.time(), deadline, 'the second run never waited')
            time.sleep(0.1)
        first, *others, waiting = self.slots()
        self.assertEqual(first[:3] + first[4:], ['slot', 'kf-remote.lock', 'busy', sha, 'trample #12', 'sleep 30'])
        self.assertLessEqual(abs(int(first[3]) - time.time()), 20)
        self.assertEqual(others, [['slot', f'kf-remote{n}.lock', 'busy'] for n in (2, 3, 4, 5)])
        self.assertEqual(waiting[:1] + waiting[2:], ['waiting', sha, 'wt', 'sleep 31'])  # for: the caller's folder
        os.remove(f'{self.vm}/ssh-asked')  # what the stand-in ssh was asked so far
        os.remove(f'{self.home}/.ssh/kf_vm_ed25519')  # #813: with no key here, nothing is asked
        done = subprocess.run([f'{HERE}/kf-remote-test', '--slots'], env=self.env, cwd=self.wt, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual((done.returncode, done.stdout), (75, ''))
        self.assertIn(f'no key {self.home}/.ssh/kf_vm_ed25519 here', done.stderr)
        self.assertFalse(os.path.exists(f'{self.vm}/ssh-asked'))

    # #940: on GitHub this file's folder once failed to go ("Directory not empty: .../vm/kf.git/refs/runs"): a run stopped
    # here was still taking its ref away in the stand-in VM.
    def test_a_run_stopped_here_has_ended_in_the_vm_once_its_end_is_waited_for(self):
        run = self.started('sleep 30')
        deadline = time.time() + 20
        while self.slots()[0][2] != 'busy':
            self.assertLess(time.time(), deadline, 'the run never took its slot')
            time.sleep(0.1)
        run.terminate()
        run.wait(timeout=60)
        self.ended()
        refs = subprocess.run(['git', '--git-dir', f'{self.vm}/kf.git', 'for-each-ref', 'refs/runs'], env=self.env,
                              capture_output=True, text=True, check=True).stdout
        self.assertEqual(refs, '')
        self.assertEqual(self.slots()[0][:3], ['slot', 'kf-remote.lock', 'free'])


class StateTest(StandInVM):
    """kf-remote-test --state (#773), read by kf-suite-lock, kf-nights and the ThinkPad's memory watch, and the run's first
    connection: each opens SSH connections to the ThinkPad, whose sshd shuts this laptop out for a while after a few dozen
    that close before logging in (#813)."""
    def state(self):
        return subprocess.run([f'{HERE}/kf-remote-test', '--state'], env=self.env, cwd=self.wt, capture_output=True,
                              text=True, stdin=subprocess.DEVNULL, timeout=60)

    def asked(self):
        """The commands the stand-in ssh was asked since the last look."""
        path = f'{self.vm}/ssh-asked'
        if not os.path.exists(path):
            return []
        with open(path) as f:
            lines = [x for x in f.read().splitlines() if x]
        os.remove(path)
        return lines

    def test_with_no_key_here_nothing_is_asked(self):
        """#813: a test's own HOME holds no keys, yet the real ssh still connected without one and closed before logging in;
        kf-merge's tests made about 50 of those in half a minute, and the ThinkPad then refused this laptop."""
        said = self.state()
        self.assertEqual(said.returncode, 0, said.stderr)
        self.assertRegex(said.stdout, r'^slots=5 vmcpus=\d+ vmload=\S+ vmmem=\d+ hostload=\S+ hostmem=\d+\n$')
        self.asked()
        for key in ('kf_vm_ed25519', 'thinkpad_ed25519'):
            with self.subTest(f'--state with no {key}'):
                os.rename(f'{self.home}/.ssh/{key}', f'{self.home}/{key}')
                try:
                    said = self.state()
                    self.assertEqual((said.returncode, said.stdout), (75, ''))
                    self.assertEqual(said.stderr, f'kf-remote-test: no key {self.home}/.ssh/{key} here, so the ThinkPad is not asked\n')
                    self.assertEqual(self.asked(), [])
                finally:
                    os.rename(f'{self.home}/{key}', f'{self.home}/.ssh/{key}')
        with self.subTest('a run with no key for the VM'):
            os.remove(f'{self.home}/.ssh/kf_vm_ed25519')
            run = self.run_there('echo ran')
            self.assertEqual((run.returncode, run.stdout), (75, ''))
            self.assertIn(f'no key {self.home}/.ssh/kf_vm_ed25519 here', run.stderr)
            self.assertEqual(self.asked(), [])

    def test_reads_at_once_share_one_connection(self):
        """#813: suites starting in several worktrees, kf-pretest and the memory watch each read the state; reads at once
        open one connection to the ThinkPad between them, not one each. kf-suite-lock reaches the real kf-remote-test."""
        os.symlink(f'{HERE}/kf-remote-test', f'{self.home}/bin/kf-remote-test')
        self.write('vm/ssh-slow', '1')
        asks = [[f'{HERE}/kf-suite-lock', '--remote-busy', '1'], [f'{HERE}/kf-remote-test', '--state']] * 4
        readers = [subprocess.Popen(ask, env=self.env, cwd=self.wt, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    stdin=subprocess.DEVNULL, text=True) for ask in asks]
        said = [(r.wait(timeout=60), *r.communicate()) for r in readers]
        # kf-suite-lock judged an answer (free, or busy by this computer's own load and memory, which the stand-in reads).
        self.assertTrue(all(code in (0, 1) and 'answer' not in out for code, out, _ in said[0::2]), said)
        self.assertEqual({code for code, _, _ in said[1::2]}, {0}, said)
        self.assertEqual(len({out for _, out, _ in said[1::2]}), 1, said)  # --state: the one answer
        asked = '\n'.join(self.asked())  # the stand-in's lines may interleave: what was asked is counted, not the lines
        host, vm = asked.count("printf 'hostload="), asked.count('n=0; for l in')
        self.assertLessEqual(host, 2, asked)  # one; two when one reader came just as the first answer was in
        self.assertEqual(vm, host, asked)
        with self.subTest('a read after them asks again: an answer is never kept for later'):
            self.write('vm/ssh-slow', '')
            self.hold_slots('.kf-remote.lock')
            said = self.state()
            self.assertEqual(said.returncode, 0, said.stderr)
            self.assertTrue(said.stdout.startswith('slots=4 '), said.stdout)
            asked = '\n'.join(self.asked())
            self.assertEqual((asked.count("printf 'hostload="), asked.count('n=0; for l in')), (1, 1), asked)


if __name__ == '__main__':
    unittest.main()
