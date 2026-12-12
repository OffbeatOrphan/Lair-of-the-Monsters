"""Tests for trample (#840): finished pull requests wait in a line until the owner's go, then the whole line is tested at
once on the test machine and every change that passed is merged. Through the real kf-merge, with real git against a
folder that stands in for GitHub, and made-up gh, herdr, notify-send and kf-remote-test.
    python3 -I -m unittest discover -s tools/brain -p 'test_kf_trample.py'
"""
import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

from test_kf_merge import NPM, SYSTEMD_RUN, switch_off
from test_kf_remote_test import SSH

HERE = os.path.dirname(os.path.abspath(__file__))
# Each pull request's newest commit is read from the stand-in GitHub at every look, as the real one would say it.
GH = '''#!/usr/bin/env python3
import json, os, re, subprocess, sys
home, args = os.environ['HOME'], sys.argv[1:]
say = json.load(open(home + '/prs.json'))
def head(n):
    return subprocess.run(['git', '-C', home + '/github.git', 'rev-parse', f'refs/pull/{n}/head'], capture_output=True, text=True).stdout.strip()
if args[:2] == ['repo', 'view']:
    print(json.dumps({'isPrivate': True}))
elif args[:2] == ['pr', 'view']:
    pr = say[args[2]]
    print(json.dumps(dict(pr, headRefOid=head(args[2]), changedFiles=1)))
elif args[0] == 'api' and re.search(r'/pulls/(\\d+)/files', args[-1]):
    print(json.dumps([[{'filename': 'docs/a.md'}]]))
else:
    sys.exit(f'gh stand-in: {args}')
'''
# kf-remote-test <commit> -- <command>: the test machine. Writes each run to remote.log; `npm run <test>` fails on a commit
# that holds red-<test>; $HOME/during runs while a test:a4 runs; $HOME/vm-down: it does not answer (75). `--slots`: as a copy
# older than #840 (the one ~/.local/bin links to, while trample is not yet on main), it knows no such word. Runs at once are
# counted in $HOME/running, the most seen in $HOME/most.
REMOTE = '''#!/usr/bin/env bash
[ -e "$HOME/vm-down" ] && { echo "kf-remote-test: the test VM does not answer" >&2; exit 75; }
[ "$1" = --slots ] && { echo "usage: kf-remote-test [--if-free] <commit-or-branch> -- <command>" >&2; exit 2; }
sha=$1; shift 2; cmd="$*"; test=${cmd#npm run }
echo "$sha $cmd ${KF_RUN_FOR:-}" >> "$HOME/remote.log"
mkdir -p "$HOME/running"; touch "$HOME/running/$$"
n=$(ls "$HOME/running" | wc -l); [ "$n" -gt "$(cat "$HOME/most" 2>/dev/null || echo 0)" ] && echo "$n" > "$HOME/most"
sleep 0.3
[ ! -f "$HOME/during" ] || [ "$test" != test:a4 ] || sh "$HOME/during"
rm -f "$HOME/running/$$"
if git cat-file -e "$sha:red-${test//:/-}" 2>/dev/null; then echo "not ok 3 - $test broke"; exit 1; fi
echo "ok $test"
'''
LOGGER = '#!/bin/sh\nprintf "%s\\n" "$*" >> "$HOME/{name}.log"\n'


class TrampleTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='kf-trample-')
        self.addCleanup(shutil.rmtree, self.home, True)
        switch_off(self.home)
        os.makedirs(f'{self.home}/bin')
        for name, text in (('gh', GH), ('npm', NPM), ('systemd-run', SYSTEMD_RUN), ('journalctl', '#!/bin/sh\n')):
            self.tool(name, text)
        self.tool('kf-remote-test', REMOTE)
        # The test VM, for the real kf-remote-test beside trample (test_kf_remote_test.py's stand-in ssh); vm-down: no answer.
        self.tool('ssh', SSH.replace('\n', '\n[ -e "$HOME/vm-down" ] && exit 255\n', 1))
        self.vm = f'{self.home}/vm'
        os.makedirs(f'{self.vm}/slots/waiting')
        for name in ('herdr', 'notify-send'):
            self.tool(name, LOGGER.format(name=name))
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'KF_', 'HERDR_'))}
        self.env.update(HOME=self.home, PATH=f'{self.home}/bin:{os.environ["PATH"]}', GIT_CONFIG_NOSYSTEM='1', KF_REMOTE='0', KF_TEST_VM=self.vm,
                        HERDR_PANE_ID='lead-pane')
        self.github, self.repo = f'{self.home}/github.git', f'{self.home}/code/app'
        self.git('config', '--global', 'user.name', 'T', cwd=self.home)
        self.git('config', '--global', 'user.email', 't@example.invalid', cwd=self.home)
        self.git('init', '-q', '--bare', '-b', 'main', self.github, cwd=self.home)
        self.git('init', '-q', '-b', 'main', self.repo, cwd=self.home)
        self.git('remote', 'add', 'origin', self.github)
        with open(f'{self.repo}/.gitignore', 'w') as f:
            f.write('node_modules/\nui/node_modules/\n')  # as the app's: kf-merge marks its installs there
        self.main = self.commit('app.txt')
        self.git('push', '-q', 'origin', 'main')
        self.prs = {}
        for n in (12, 13, 14):
            self.pr(n)

    def tool(self, name, text):
        with open(f'{self.home}/bin/{name}', 'w') as f:
            f.write(text)
        os.chmod(f'{self.home}/bin/{name}', 0o755)

    def git(self, *args, cwd=None):
        return subprocess.run(['git', *args], cwd=cwd or self.repo, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, name, text='x\n'):
        os.makedirs(os.path.dirname(f'{self.repo}/{name}'), exist_ok=True)
        with open(f'{self.repo}/{name}', 'w') as f:
            f.write(text)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', f'Add {name}')
        return self.git('rev-parse', 'HEAD')

    def pr(self, n, *names, draft=False):
        """Pull request `n`, a branch off main's newest with a file of its own (and `names`); its newest commit."""
        self.git('fetch', '-q', 'origin')
        self.git('switch', '-q', '-C', f'fix-{n}', 'origin/main')
        for name in (f'fix-{n}.txt', *names):
            sha = self.commit(name, f'{n}\n')
        self.git('push', '-qf', 'origin', f'HEAD:refs/heads/fix-{n}', f'HEAD:refs/pull/{n}/head')
        self.prs[str(n)] = {'state': 'OPEN', 'isDraft': draft, 'baseRefName': 'main', 'headRefName': f'fix-{n}', 'title': f'Fix {n}'}
        return sha

    def on_github(self, ref='refs/heads/main'):
        return self.git('rev-parse', ref, cwd=self.github)

    def kf_merge(self, *args):
        with open(f'{self.home}/prs.json', 'w') as f:
            json.dump(self.prs, f)
        done = subprocess.run([f'{HERE}/kf-merge', *map(str, args)], cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=120)
        self.out = done.stdout + done.stderr
        return done.returncode

    def said(self, name):
        try:
            with open(f'{self.home}/{name}.log') as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def sidebar(self):
        """The trample line in herdr's sidebar now, as the stand-in herdr was last told it; None when cleared."""
        last = [line for line in self.said('herdr') if 'kf-trample' in line][-1]
        self.assertIn('lead-pane', last)
        return None if '--clear-token trample' in last else last.split('--token trample=', 1)[1]

    def test_off_by_default_kf_merge_merges_at_once(self):
        self.assertEqual(self.kf_merge(12), 0, self.out)
        self.assertIn('PR #12 MERGED', self.out)
        self.assertEqual(self.said('herdr'), [])

    def test_while_it_is_on_kf_merge_puts_the_pull_request_in_the_line(self):
        self.assertEqual(self.kf_merge('trample'), 0, self.out)
        self.assertIn('Trample is on', self.out)
        self.assertEqual(self.kf_merge(12), 3, self.out)
        self.assertIn('PR #12 WAITING TO MERGE', self.out)
        self.assertEqual(self.on_github(), self.main)  # nothing merged
        self.assertEqual(self.sidebar(), '⏸ 1 waiting to merge')
        self.assertEqual(self.kf_merge(13), 3, self.out)
        self.assertEqual(self.sidebar(), '⏸ 2 waiting to merge')
        self.assertEqual(self.kf_merge(12), 3, self.out)  # once in the line is enough
        self.assertIn('already', self.out)
        self.assertEqual(self.sidebar(), '⏸ 2 waiting to merge')
        self.assertEqual(self.kf_merge('trample'), 0, self.out)  # typed while on: what is waiting
        self.assertRegex(self.out, r'(?s)#12 Fix 12.*#13 Fix 13')
        self.assertEqual(self.on_github(), self.main)

    def test_a_pull_request_not_ready_does_not_join(self):
        self.kf_merge('trample')
        self.prs['12']['isDraft'] = True
        self.assertEqual(self.kf_merge(12), 1, self.out)
        self.assertIn('PR #12 NOT MERGED: it is a draft', self.out)
        self.assertEqual(self.said('herdr'), [])

    def test_each_join_shows_a_quiet_pop_up_until_silent_and_again_after_stomp(self):
        self.kf_merge('trample')
        self.kf_merge(12)
        [pop] = self.said('notify-send')
        for quiet in ('-u low', '-e', 'boolean:suppress-sound:true', '#12', '1 waiting to merge'):
            self.assertIn(quiet, pop)
        self.assertRegex(pop, r'-t [1-9]\d{3,4}\b')  # it goes away by itself
        self.assertEqual(self.kf_merge('trample', 'silent'), 0, self.out)
        self.kf_merge(13)
        self.assertEqual(len(self.said('notify-send')), 1)  # no pop-up
        self.assertEqual(self.sidebar(), '⏸ 2 waiting to merge')  # the sidebar line stays
        self.assertEqual(self.kf_merge('trample', 'stomp'), 0, self.out)
        self.kf_merge(14)
        self.assertEqual(len(self.said('notify-send')), 2)
        self.assertIn('#14', self.said('notify-send')[-1])

    def line_up(self, *prs):
        self.assertEqual(self.kf_merge('trample'), 0, self.out)
        for pr in prs:
            self.assertEqual(self.kf_merge(pr), 3, self.out)

    def chain(self):
        """main's commits since the start, oldest first: (commit, the pull request's head it merged; itself if no merge)."""
        found = []
        for line in self.git('rev-list', '--first-parent', '--parents', f'{self.main}..{self.on_github()}', cwd=self.github).splitlines():
            commit, *parents = line.split()
            found.append((commit, parents[-1] if len(parents) > 1 else commit))
        return found[::-1]

    def heads(self, *prs):
        return [self.on_github(f'refs/pull/{n}/head') for n in prs]

    def test_go_with_all_passing_merges_the_whole_line_in_order_each_tested_on_main_plus_those_ahead(self):
        self.line_up(12, 13, 14)
        self.during(f'cd {self.repo} && {HERE}/kf-suite-lock "echo a builder ran" >> $HOME/builder.log 2>&1')
        self.assertEqual(self.kf_merge('trample', 'go'), 0, self.out)
        chain = self.chain()
        self.assertEqual([head for commit, head in chain], self.heads(12, 13, 14))
        self.assertEqual(self.git('rev-parse', f'{chain[0][0]}^1', cwd=self.github), self.main)
        runs = self.said('remote')
        for (commit, head), pr in zip(chain, (12, 13, 14)):
            self.assertEqual(sorted(r.split(' ')[3] for r in runs if r.startswith(commit)), ['check', 'test:a4', 'test:integration'])
            self.assertTrue(all(r.endswith(f'trample #{pr}') for r in runs if r.startswith(commit)))
            self.assertIn(f'PR #{pr} MERGED', self.out)
        self.assertEqual(len(runs), 9)
        self.assertEqual(self.said('npm'), [])  # nothing ran on this computer: the test machine only
        with open(f'{self.home}/most') as f:
            self.assertIn(int(f.read()), range(2, 6))  # at once, but never more than the test machine's five slots
        with open(f'{self.home}/builder.log') as f:
            self.assertIn('a builder ran', f.read())  # its own slot here was free
        self.assertIsNone(self.sidebar())  # the line is empty
        self.assertIn('merged', self.said('notify-send')[-1])
        self.assertEqual(self.kf_merge('trample'), 0, self.out)
        self.assertIn('(empty)', self.out)
        self.assertEqual(len(self.git('worktree', 'list').splitlines()), 1)  # its folder is gone again

    def test_each_machines_slots_are_the_ones_its_own_tool_names(self):  # #773's review, standards 5
        """Trample asks kf-suite-lock and kf-remote-test (beside it) for their slots, never reads them out of their text."""
        named = {}
        for tool in ('kf-suite-lock', 'kf-remote-test'):
            done = subprocess.run([f'{HERE}/{tool}', '--slot-names'], env=self.env, capture_output=True, text=True, timeout=30)
            self.assertEqual(done.returncode, 0, done.stderr)
            named[tool] = done.stdout.split()
            self.assertTrue(named[tool] and all(n.endswith('.lock') for n in named[tool]), named[tool])
        self.assertFalse(os.path.exists(f'{self.home}/.ssh'))  # the test machine's names are known without asking it
        self.line_up(12)
        self.assertEqual(self.kf_merge('trample'), 0, self.out)
        self.assertIn(f"This computer (the Dell), {len(named['kf-suite-lock'])} slots:", self.out)
        import sys
        sys.path.insert(0, HERE)
        import kf_trample
        self.assertEqual(kf_trample.remote_slots(), len(named['kf-remote-test']))

    def test_a_change_whose_tests_never_ran_is_not_a_pass(self):  # #773's review, standards 8
        """Each test of #13 is cancelled once #12's failed: #13 has no answer, and that is no pass."""
        import sys
        from unittest import mock
        sys.path.insert(0, HERE)
        import kf_merge
        import kf_trample
        with mock.patch.object(kf_trample, 'tested', return_value=(False, 'npm run check failed')), \
                mock.patch.object(kf_trample, 'remote_slots', return_value=1), \
                mock.patch.object(kf_trample, 'write_go'), \
                mock.patch.object(kf_merge, 'tests_for', return_value=('check',)):
            result = kf_trample.test_all([(12, 'h12', 'main', 'm12'), (13, 'h13', 'm12', 'm13')], self.repo)
        self.assertEqual(result[12], (False, 'npm run check failed'))
        self.assertIsNone(result[13][0], result[13])
        self.assertIn('none of its tests ran', result[13][1])

    def test_a_builders_pass_with_packages_not_proved_the_commits_is_tested_again(self):  # #773's review, spec 1
        """A pass run in the builder's own folder, whose packages nothing says were installed from the commit's lock files,
        is kept, but trample's merge with the same files is still tested on the test machine."""
        self.git('switch', '-q', 'fix-12')
        done = subprocess.run([f'{HERE}/kf-suite-lock', 'npm run check'], cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.line_up(12)
        self.assertEqual(self.kf_merge('trample', 'go'), 0, self.out)
        [(commit, head)] = self.chain()
        self.assertEqual(self.git('rev-parse', f'{commit}^{{tree}}'), self.git('rev-parse', 'fix-12^{tree}'))  # the same files
        self.assertEqual(sorted(r.split(' ')[3] for r in self.said('remote') if r.startswith(commit)), ['check', 'test:a4', 'test:integration'])

    def test_go_with_one_failing_in_the_middle_leaves_it_out_and_tests_again_only_those_behind_it(self):
        self.pr(13, 'red-check')
        self.line_up(12, 13, 14)
        self.assertEqual(self.kf_merge('trample', 'go'), 1, self.out)
        chain = self.chain()
        self.assertEqual([head for commit, head in chain], self.heads(12, 14))
        first, second = (commit for commit, head in chain)
        self.assertEqual(self.git('rev-parse', f'{second}^1', cwd=self.github), first)  # 14 tested again on main plus 12
        runs = self.said('remote')
        self.assertEqual(len([r for r in runs if r.startswith(first)]), 3)  # 12 is not tested again
        self.assertEqual(sorted(r.split(' ')[3] for r in runs if r.startswith(second)), ['check', 'test:a4', 'test:integration'])
        self.assertIn('PR #13 LEFT OUT: npm run check failed', self.out)
        self.assertIn('trample/13-check.log', self.out)
        self.assertNotIn(self.heads(13)[0], self.git('rev-list', self.on_github(), cwd=self.github))
        self.assertTrue(any('#13 left out' in pop for pop in self.said('notify-send')))
        self.assertIsNone(self.sidebar())

    def test_a_merge_without_trample_during_go_moves_main_so_the_line_is_tested_again(self):
        self.line_up(12, 13)
        self.git('fetch', '-q', 'origin')
        self.git('switch', '-q', '-C', 'other', 'origin/main')
        late = self.commit('late.txt')  # another change, merged on GitHub meanwhile
        self.during(f'mkdir $HOME/once 2>/dev/null && git -C {self.repo} push -q origin {late}:refs/heads/main')
        self.assertEqual(self.kf_merge('trample', 'go'), 0, self.out)
        self.assertIn('Main changed during the tests', self.out)
        chain = self.chain()
        self.assertEqual([head for commit, head in chain], [late] + self.heads(12, 13))
        runs = self.said('remote')
        for commit, head in chain[1:]:  # each tested on the commit main got, the late change in it
            self.assertEqual(sorted(r.split(' ')[3] for r in runs if r.startswith(commit)), ['check', 'test:a4', 'test:integration'])

    def test_off_with_a_line_waiting_merges_it_the_usual_way_one_at_a_time(self):
        self.line_up(12, 13)
        self.assertEqual(self.kf_merge('trample', 'off'), 0, self.out)
        self.assertRegex(self.out, r'(?s)Trample is off.*PR #12 MERGED.*PR #13 MERGED')
        self.assertEqual([head for commit, head in self.chain()], self.heads(12, 13))
        self.assertEqual(self.said('remote'), [])  # kf-merge's own way: kf-suite-lock, here (KF_REMOTE=0)
        self.assertEqual(len([r for r in self.said('npm') if ' run ' in r]), 6)
        self.assertIsNone(self.sidebar())
        self.assertEqual(self.kf_merge(14), 0, self.out)  # off: at once again
        self.assertIn('PR #14 MERGED', self.out)

    def test_a_test_machine_that_does_not_answer_stops_go_and_the_line_waits(self):
        self.line_up(12, 13)
        open(f'{self.home}/vm-down', 'w').close()
        self.assertEqual(self.kf_merge('trample', 'go'), 1, self.out)
        self.assertIn('did not run on the test machine', self.out)
        self.assertEqual(self.on_github(), self.main)
        self.assertEqual(self.said('npm'), [])  # never in a slot here
        self.assertEqual(self.sidebar(), '⏸ 2 waiting to merge')

    def suite_lock(self, command):
        """A run of the real kf-suite-lock in the background, as a builder's; stopped at the test's end, as a killed lock
        stops (SIGTERM to its group); one that has not ended 20 s later is a failure with its name, not a hang (#837)."""
        run = subprocess.Popen([f'{HERE}/kf-suite-lock', command], cwd=self.repo, env=self.env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(self.gone, run.pid)
        self.addCleanup(run.wait, 20)
        self.addCleanup(os.killpg, run.pid, signal.SIGTERM)

    @staticmethod
    def gone(group):
        """Whatever is left of a process group, ended (after a failed wait too)."""
        try:
            os.killpg(group, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def until(self, *words):
        deadline = time.time() + 30
        while True:
            self.kf_merge('trample')
            if all(w in self.out for w in words):
                return self.out
            self.assertLess(time.time(), deadline, self.out)
            time.sleep(0.3)

    def test_typed_while_on_it_shows_every_slot_on_both_machines_and_the_line(self):  # with an older kf-remote-test on PATH
        self.line_up(12)
        sha = self.git('rev-parse', 'HEAD')
        start = int(time.time()) - 125
        # In the test VM, as runs of the kf-remote-test beside trample leave them: slot 1 held by trample's run with its note,
        # slot 3 by a run that left none, and a run waiting for a slot (a process alive: this test's).
        with open(f'{self.vm}/slots/kf-remote.now', 'w') as f:
            f.write(f'{start}\t{sha}\ttrample #12\tnpm run check\n')
        with open(f'{self.vm}/slots/waiting/{os.getpid()}', 'w') as f:
            f.write(f'{start}\t{sha}\tKF-wt-lamp\tnpm run test:a4\n')
        os.makedirs(f'{self.home}/.ssh')
        with open(f'{self.home}/.ssh/kf_vm_ed25519', 'w') as f:  # a stand-in: the stand-in ssh reads none (#813: no key, no ask)
            f.write('stand-in key\n')
        for lock in ('.kf-remote.lock', '.kf-remote3.lock'):
            holder = subprocess.Popen(['flock', f'{self.vm}/{lock}', 'sleep', '60'])
            self.addCleanup(holder.wait)
            self.addCleanup(holder.kill)
        for n in (1, 2, 3):
            self.suite_lock(f'sleep 30 # {n}')
        self.until('sleep 30 # 1', 'sleep 30 # 2', 'sleep 30 # 3')
        self.suite_lock('sleep 31')
        out = self.until('sleep 31')
        thinkpad, dell = out.split('The test machine (the ThinkPad)')[1].split('This computer (the Dell)')
        self.assertRegex(thinkpad, rf'1\. trample #12: npm run check on {sha[:7]}, for 2 min\n')
        self.assertRegex(thinkpad, r'2\. free\n\s+3\. in use \(by a run that left no note\)\n\s+4\. free\n\s+5\. free\n')
        self.assertRegex(thinkpad, rf'waiting for a slot: KF-wt-lamp: npm run test:a4 on {sha[:7]}, for 2 min')
        for n in (1, 2, 3):
            self.assertRegex(dell, rf'\d\. app: sleep 30 # {n} on {sha[:7]}, for 0 min')
        self.assertRegex(dell, rf'waiting for a slot: app: sleep 31 on {sha[:7]}, for 0 min')
        self.assertRegex(out.split('The test machine')[0], r'1\. #12 Fix 12')
        open(f'{self.home}/vm-down', 'w').close()
        self.kf_merge('trample')
        self.assertIn('The test machine (the ThinkPad): it does not answer', self.out)

    def test_a_look_during_go_shows_its_tests_not_yet_sent_to_the_test_machine(self):
        self.line_up(12, 13, 14)  # 9 tests for the test machine's 5 slots
        self.during(f'cd {self.repo} && {HERE}/kf-merge trample >> $HOME/mid.txt 2>&1')
        self.assertEqual(self.kf_merge('trample', 'go'), 0, self.out)
        with open(f'{self.home}/mid.txt') as f:
            mid = f.read()
        self.assertRegex(mid, r'trample\'s go, not yet sent: #1[34] npm run ')
        self.kf_merge('trample')
        self.assertNotIn('not yet sent', self.out)  # go is over

    def test_a_trials_own_line_leaves_everyone_elses_kf_merge_as_it_was(self):
        trial = dict(self.env, KF_TRAMPLE_STATE=f'{self.home}/trial.json')
        self.env, everyone = trial, self.env
        self.line_up(12)
        self.env = everyone
        self.assertEqual(self.kf_merge(13), 0, self.out)  # trample is off for everyone else
        self.assertIn('PR #13 MERGED', self.out)
        self.env = trial
        self.assertEqual(self.kf_merge('trample', 'go'), 0, self.out)
        self.assertEqual([head for commit, head in self.chain()], self.heads(13, 12))

    def during(self, script):
        with open(f'{self.home}/during', 'w') as f:
            f.write(script)


if __name__ == '__main__':
    unittest.main()
