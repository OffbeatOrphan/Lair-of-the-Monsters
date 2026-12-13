"""Tests for `kf-wait-agent` (#607): waiting on an agent ends in an answer the tool checked itself. The real command runs
against a made-up herdr, sample transcripts and a real git repo whose "GitHub" is a folder; `kf-suite-lock` runs for real
with a stand-in for systemd. No herdr, no network.

    python3 -I -m unittest discover -s tools/brain -p 'test_kf_wait_agent.py'
"""
import json
import os
import subprocess
import tempfile
import textwrap
import time
import unittest
import uuid

import kf_agent_record
import kf_state

HERE = os.path.dirname(os.path.abspath(__file__))
SID = str(uuid.uuid4())  # its own each run: kf-wait-agent finds processes by it, another suite's running at the same time too
HERDR = '''#!/usr/bin/env python3
import os, sys
state = os.path.join(os.environ['HOME'], 'herdr.json')
if sys.argv[1:3] == ['agent', 'get'] and os.path.exists(state):
    print(open(state).read(), flush=True)
    open(os.path.join(os.environ['HOME'], 'herdr-asked'), 'w').close()
elif sys.argv[1:3] == ['agent', 'get']:
    print('{"error":{"code":"agent_not_found","message":"agent target not found"}}')
    sys.exit(1)
'''
# gh as 2.106 answered for PR #880 on 2026-12-11: `gh api` a repo, a commit's check runs, main's list of required checks
# (#939); `gh pr list`.
GH = '''#!/usr/bin/env python3
import json, os, sys
say, args = json.load(open(os.path.join(os.environ['HOME'], 'github.json'))), sys.argv[1:]
if say is None:
    sys.exit('error connecting to api.github.com')
if args[:2] == ['pr', 'list']:
    assert args[args.index('--base') + 1] == 'main' and args[args.index('--state') + 1] == 'open', args
    print(json.dumps([p for p in say['prs'] if p['headRefName'] == args[args.index('--head') + 1]]))
    for p in say['prs']:
        p['mergeable'] = p.pop('then', p['mergeable'])
    json.dump(say, open(os.path.join(os.environ['HOME'], 'github.json'), 'w'))
elif '/contents/.github/required-checks.txt' in args[1]:
    print(''.join(f'{n}\\n' for n in say['lock']))
elif '/check-runs' in args[1]:
    runs = say['checks'].get(args[1].split('/commits/')[1].split('/')[0], [])
    if runs == 'refused':
        sys.exit('gh: Resource not accessible by personal access token (HTTP 403)')
    print(json.dumps({'total_count': len(runs), 'check_runs': runs}))
elif '/actions/runs/' in args[1]:
    print(json.dumps({'event': say['events'][args[1].split('/')[-1]]}))
else:
    print(json.dumps({'full_name': 'Owner/Den', 'private': say['private']}))
'''
LOCK = ['Small tests', 'A4 test', 'Big app test (1 of 4)']
SYSTEMD_RUN = '''#!/usr/bin/env bash
while [ "$1" != bash ]; do shift; done
exec "$@"
'''
FINISHED, WORKING, MISSING, STOPPED, QUIET = 0, 1, 3, 4, 5


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.realpath(tmp.name)
        self.env = dict(os.environ, HOME=self.home, PATH=f'{self.home}/bin:{os.environ["PATH"]}', KF_WAIT_POLL='0.1',
                        GIT_CONFIG_GLOBAL='/dev/null', **{f'GIT_{who}_{what}': 'test@example.invalid'
                                                          for who in ('AUTHOR', 'COMMITTER') for what in ('NAME', 'EMAIL')})
        self.env.pop('CLAUDE_CODE_SESSION_ID', None)
        self.env.pop('KF_RUN_LABEL', None)
        self.env['KF_REMOTE'] = '0'  # kf-suite-lock runs here only: never on this computer's own test machine
        self.env['KF_TEST_REPO'] = 'https://github.com/Owner/Den'  # never this checkout's origin: a slot has none (#941)
        for name, text in (('herdr', HERDR), ('gh', GH), ('systemd-run', SYSTEMD_RUN), ('journalctl', '#!/bin/sh\n')):
            os.chmod(self.write(f'bin/{name}', text), 0o755)
        self.notes = f'{self.home}/kaijuflow-notes'
        self.report = f'{self.notes}/fix-812/report.md'
        self.wt = f'{self.home}/code/wt-812'
        self.agent('idle')
        self.github(private=True)  # GitHub runs no tests: the recorded runs count

    def github(self, private=False, checks=None, prs=(), events=None):
        """What GitHub says: whether the repo is private, {commit: its check runs} and the open pull requests to main."""
        self.write('github.json', json.dumps({'private': private, 'lock': LOCK, 'checks': checks or {}, 'prs': list(prs),
                                              'events': events or {}}))

    def write(self, path, text, ago=0):
        path = os.path.join(self.home, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)
        os.utime(path, (time.time() - ago,) * 2)
        return path

    def agent(self, status):
        """What herdr says of the agent; None: herdr does not know it."""
        if status is None:
            os.remove(f'{self.home}/herdr.json')
        else:
            self.write('herdr.json', json.dumps({'result': {'agent': {
                'name': 'fix-812', 'agent_status': status, 'cwd': self.wt, 'agent_session': {'value': SID}}}}))

    def talk(self, *entries, prompt='Fix it. End with `DONE <branch> <sha>`.', started=7200):
        """The agent's transcript: its first prompt `started` s ago, then (seconds ago, who, text) entries."""
        lines = []
        for ago, who, text in [(started, 'user', prompt), *entries]:
            if who in ('queued', 'filler'):
                lines.append({'type': 'attachment', 'timestamp': kf_state.iso(time.time() - ago), 'attachment': {
                    'type': 'queued_command' if who == 'queued' else 'file', 'origin': {'kind': 'human'}, 'prompt': text}})
                continue
            lines.append({'type': 'user' if who == 'user' else 'assistant', 'timestamp': kf_state.iso(time.time() - ago),
                          'message': {'content': text if who == 'user' else [{'type': 'text', 'text': text}]},
                          **({'isApiErrorMessage': True, 'error': 'server_error'} if who == 'error' else {})})
        lines.append({'type': 'atis-latch', 'atis': ''})  # Claude Code ends a transcript with lines that are no talk
        self.write(f'.claude/projects/-wt/{SID}.jsonl', ''.join(json.dumps(x) + '\n' for x in lines))
        kf_agent_record.write(self.notes, {'name': 'fix-812', 'ticket': 812, 'report': self.report, 'cwd': self.wt,
                                           'started': kf_state.iso(time.time() - started)})

    def say(self, text, ago=0):
        self.write(self.report, text, ago)

    def wait(self, *argv):
        done = subprocess.run([f'{HERE}/kf-wait-agent', *(argv or ('fix-812', self.report))], env=self.env, cwd=self.home,
                              capture_output=True, text=True, timeout=15)
        self.out = done.stdout + done.stderr
        return done.returncode

    def git(self, *argv, cwd=None):
        return subprocess.run(['git', *argv], cwd=cwd or self.wt, env=self.env, check=True, capture_output=True,
                              text=True).stdout.strip()

    def background(self, *argv, env=None):
        p = subprocess.Popen(argv, env=dict(self.env, CLAUDE_CODE_SESSION_ID=SID, **(env or {})), start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(p.wait, 10)  # a failure with its name, never a hang (#837)
        self.addCleanup(os.killpg, p.pid, 9)
        time.sleep(0.5)


class WorkCase(Case):
    """A builder's branch, worktree and pushed commit, and its report."""

    def setUp(self):
        super().setUp()
        self.talk((60, 'claude', 'All done.'))
        self.git('init', '-q', '--bare', f'{self.home}/github.git', cwd=self.home)
        self.git('init', '-q', '-b', 'fix-812', self.wt, cwd=self.home)
        self.git('remote', 'add', 'origin', f'{self.home}/github.git')
        self.write(f'{self.wt}/package.json', '{"scripts": {"check": "true", "test:a4": "true"}}')
        self.commit()

    def commit(self, push=True):
        self.git('add', '-A')
        self.git('commit', '-q', '--allow-empty', '-m', 'work')
        self.sha = self.git('rev-parse', 'HEAD')
        if push:
            self.git('push', '-q', 'origin', 'fix-812')

    def ran(self, command, code=0, on=None, where='local'):
        """A run as kf-suite-lock logs it: where it ran last but one (#773), or nothing in a line from before."""
        os.makedirs(f'{self.home}/.local/share/kf-run', exist_ok=True)
        slot = 'remote' if where == 'remote' else 'suite.lock'
        with open(f'{self.home}/.local/share/kf-run/suite-runs.log', 'a') as f:
            f.write('\t'.join(['2026-12-06T17:08:27Z', slot, '0', '20', str(code), '1', '6974', '0', self.wt, command,
                               '403.8M', *([where] if where else []), on or self.sha]) + '\n')

    def done(self):
        self.say(f'Built it.\n\nDONE fix-812 {self.sha}\n')

    def green(self):
        self.ran('npm run check')
        self.ran('npm run test:a4')

    def missing(self, *words):
        self.assertEqual(self.wait(), MISSING, self.out)
        self.assertTrue(self.out.startswith('SAYS FINISHED, BUT SOMETHING IS MISSING: fix-812'), self.out)
        for w in words:
            self.assertIn(w, self.out)


class Builder(WorkCase):
    """A builder's DONE counts only when git and the recorded test runs say so too."""

    def test_pushed_clean_and_tested_is_finished_and_checked(self):
        self.green()
        self.done()
        self.assertEqual(self.wait(), FINISHED, self.out)
        self.assertTrue(self.out.startswith('FINISHED AND CHECKED: fix-812'), self.out)
        self.assertIn('Built it.', self.out)  # the report follows, as before

    def test_a_commit_not_pushed(self):
        self.commit(push=False)
        self.green()
        self.done()
        self.missing("GitHub's fix-812 is at")

    def test_a_branch_never_pushed(self):
        self.git('push', '-q', 'origin', ':fix-812')
        self.green()
        self.done()
        self.missing('fix-812 is not on GitHub')

    def test_github_not_answering_is_not_a_pass(self):
        self.green()
        self.done()
        self.git('remote', 'set-url', 'origin', f'{self.home}/gone.git')
        self.missing('could not ask GitHub')

    def test_uncommitted_work(self):
        self.green()
        self.done()
        self.write(f'{self.wt}/new.ts', 'x')
        self.missing('not committed: new.ts')

    def test_tests_that_ran_only_on_an_earlier_commit(self):  # #569: DONE c66ba13, npm run check had run before it
        self.green()
        self.commit()
        self.done()
        self.missing(f'no recorded run of npm run check on {self.sha[:7]}', 'npm run test:a4')

    def test_tests_that_ran_with_uncommitted_changes(self):
        self.ran('npm run check', on=self.sha + '+dirty')
        self.ran('npm run test:a4')
        self.done()
        self.missing('npm run check ran only with uncommitted changes')

    def test_a_red_run_not_run_again_green(self):  # #569 again: "integration pass", the recorded run was red
        self.green()
        self.ran('npm run test:integration', code=1)
        self.ran('npm run test:integration -- ui-setup')
        self.done()
        self.missing('npm run test:integration failed')

    def test_a_red_run_green_the_next_time(self):
        self.ran('npm run check:brain', code=1)
        self.ran('npm ci && npm run check && npm run test:a4', code=1)
        self.ran('npm run test:integration -- ui-setup  ui-try', code=1)
        self.ran('npm run test:integration -- title-lookup', code=1)
        self.ran('npm run check > /x/check.log 2>&1')
        self.ran("npm run test:a4 2>&1 | grep -v '^#' | tail -5")
        self.ran('npm run test:integration -- ui-try ui-setup')
        self.ran('npm run test:integration -- title-lookup &> ~/x.log')
        self.done()
        self.assertEqual(self.wait(), FINISHED, self.out)

    def test_only_a_plain_line_is_a_pass(self):
        """Whatever else is on the line may decide its exit code (review-461, review-471: `npm run check; echo EXIT $?`)."""
        for line in ('npm run check > /x/check.log 2>&1; echo EXIT $?', 'npm run check > /x/check.log; echo EXIT $?',
                     'npm run check &> /x/a.log; tail -1 /x/a.log', 'npm run check || true', 'npm run check & wait',
                     'npm run check | tail -1; true', 'npm run check > $(true;echo /x)', '! npm run check',
                     'cd /elsewhere && npm run check', 'npm ci && npm run check', 'if npm run check; then :; fi',
                     "npm run check | bash -c 'exit 0'", 'echo npm run check', 'npm run -s check; true'):
            with self.subTest(line):
                self.commit()
                self.ran(line)
                self.ran('npm run test:a4')
                self.done()
                self.missing(f'cannot tell whether npm run check passed on {self.sha[:7]}')

    def test_a_red_line_that_is_not_plain_still_counts_as_red(self):
        self.green()
        self.ran('npm ci && npm run test:integration', code=1)
        self.done()
        self.missing('npm run test:integration failed')

    def test_a_proved_pass_stays_when_a_line_that_proves_nothing_follows(self):
        self.green()
        self.ran('npm ci && npm run check && npm run test:a4')
        self.done()
        self.assertEqual(self.wait(), FINISHED, self.out)

    def test_a_redirect_after_a_suites_name_is_no_suite(self):
        self.green()
        self.ran('npm run test:integration -- ui-setup 2>&1 | tail -5', code=1)
        self.ran('npm run test:integration -- ui-setup > /x/a.log')
        self.done()
        self.assertEqual(self.wait(), FINISHED, self.out)

    def test_a_quoted_suite_does_not_pass_for_the_whole_run(self):
        self.green()
        self.ran('npm run test:integration', code=1)
        self.ran('npm run test:integration -- "ui-setup"')
        self.done()
        self.missing('npm run test:integration failed')

    def test_a_run_cut_short_by_head_is_no_pass_and_no_fail(self):
        self.ran('npm run check | head -5', code=141)
        self.ran('npm run test:a4')
        self.done()
        self.missing('cannot tell whether npm run check passed')

    def test_a_red_run_after_a_green_one(self):
        self.green()
        self.ran('npm run check', code=1)
        self.done()
        self.missing('npm run check failed')

    def test_a_builder_whose_done_names_no_commit_is_not_finished(self):
        self.green()
        self.say('Built it.\n\nDONE fix-812\n')
        self.missing('its DONE line names no commit')
        self.git('switch', '-q', '--detach')  # the brief's mutation testing
        self.missing('its DONE line names no commit')
        self.git('switch', '-q', '-c', 'main')
        self.missing('its DONE line names no commit')
        os.remove(f'{self.notes}/agents/fix-812.json')  # an agent kf-agent did not start
        self.missing('its DONE line names no commit')

    def test_a_folder_that_is_gone_cannot_be_checked(self):
        self.green()
        self.done()
        subprocess.run(['rm', '-r', self.wt], check=True)
        self.missing(f'{self.wt} is gone')

    def test_a_package_json_that_cannot_be_read_is_not_a_pass(self):
        self.write(f'{self.wt}/package.json', '{')
        self.commit()
        self.done()
        self.missing('package.json cannot be read')

    def test_words_after_the_done_line(self):
        self.green()
        self.say(f'Built it.\n\nDONE fix-812 {self.sha}\n\nNot finished: suite X still to run.\n', ago=180)
        self.talk((170, 'claude', 'Done.'))
        self.missing('does not end with a DONE line')

    def test_a_test_run_outside_the_suite_lock(self):
        self.green()
        self.done()
        os.utime(self.report, (time.time() - 400,) * 2)
        self.background('bash', '-c', 'sleep 30; : npm run test:unit')
        self.missing('its own test run is still going')

    def test_a_server_left_running_is_named_beside_the_answer(self):
        self.green()
        self.done()
        self.background('sleep', '31')
        self.assertEqual(self.wait(), FINISHED, self.out)
        self.assertIn('still running: sleep 31', self.out)

    def test_a_branch_built_in_another_worktree_than_the_agents_folder(self):
        self.green()
        self.done()
        self.git('switch', '-q', '--detach')
        self.git('worktree', 'add', '-q', f'{self.home}/code/other', 'fix-812')
        self.write('code/other/new.ts', 'x')
        self.missing('not committed: new.ts')

    def test_its_own_tests_still_running(self):
        self.green()
        self.done()
        os.utime(self.report, (time.time() - 400,) * 2)
        self.background('bash', f'{HERE}/kf-suite-lock', 'sleep 30')
        self.missing('its own test run is still going: sleep 30')

    # --- merged work (#651), as the status board shows it after a restart: each look is a new process

    def lantern(self):
        """The KaijuFlow checkout the agent's worktree came from, cloned before anything was merged."""
        main = f'{self.home}/code/lantern'
        if not os.path.exists(main):
            self.git('push', '-q', 'origin', 'fix-812:main')  # where the work starts from
            self.commit()
            self.git('clone', '-q', '-b', 'main', f'{self.home}/github.git', main, cwd=self.home)
        return main

    def merge(self, branch='fix-812', into='main'):
        """What a merge on GitHub does: only GitHub's side moves."""
        there = f'{self.home}/merge-{time.time_ns()}'
        self.git('clone', '-q', f'{self.home}/github.git', there, cwd=self.home)
        self.git('switch', '-q', *([into] if into in ('main', 'fix-812', 'next-813') else ['-c', into, 'origin/main']), cwd=there)
        self.git('merge', '-q', '--no-ff', '-m', f'Merge {branch}', f'origin/{branch}', cwd=there)
        self.git('push', '-q', 'origin', into, cwd=there)

    def board(self):
        """(status, why) of the agent on a status board just started, or None when it is not shown."""
        code = textwrap.dedent('''
            import json, sys
            sys.path.insert(0, sys.argv[1])
            import kf_state
            kf_state.REPO_DIR = sys.argv[2]
            import board_agents, statusboard
            def no_gh(*a, **k): raise statusboard.GhError('no GitHub here')
            agents = {'result': {'agents': [json.load(open(sys.argv[3]))['result']['agent']]}}
            snap = statusboard.Gatherer(run_gh=no_gh, list_agents=lambda: agents, parts=[board_agents],
                                        list_worktrees=lambda: {**board_agents.worktrees(sys.argv[2]), **dict.fromkeys(sys.argv[4:])},
                                        check_agent=board_agents.Checker(wait=True))()
            print(json.dumps([[a['status'], a['why']] for a in snap['agents']]))''')
        done = subprocess.run(['python3', '-I', '-c', code, HERE, self.lantern(), f'{self.home}/herdr.json',
                               *([self.wt] if os.path.exists(self.wt) else [])], env=self.env, cwd=self.home,
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        rows = json.loads(done.stdout)
        return tuple(rows[0]) if rows else None

    def test_a_merged_agent_is_finished_with_its_branch_and_worktree_gone(self):
        for into in ('main', 'lamps-800'):  # a ticket's own PR, and a spec's integration branch
            with self.subTest(into):
                self.setUp()
                self.lantern()
                self.green()
                self.done()
                self.merge(into=into)
                self.git('push', '-q', 'origin', ':fix-812')
                subprocess.run(['rm', '-r', self.wt], check=True)
                self.assertEqual(self.board(), ('finished', ''))

    def test_a_branch_started_from_the_work_is_no_merge(self):  # #647 review: another builder's branch
        self.lantern()
        self.green()
        self.done()
        self.git('switch', '-q', '-c', 'next-813')
        self.git('commit', '-q', '--allow-empty', '-m', 'the next ticket')
        self.git('push', '-q', 'origin', 'next-813')
        self.git('switch', '-q', 'fix-812')
        self.merge('main', into='next-813')
        self.git('push', '-q', 'origin', ':fix-812')
        self.assertEqual(self.board(), ('missing', 'its work is not all on GitHub'))
        subprocess.run(['rm', '-r', self.wt], check=True)
        self.assertEqual(self.board(), ('missing', 'the board cannot tell if all its work is done'))
        self.merge('next-813', into='lamps-800')  # the next ticket's merge brings this one's work in
        self.assertEqual(self.board(), ('finished', ''))

    def test_a_merged_branch_updated_on_github_first(self):
        self.lantern()
        self.green()
        self.done()
        self.git('push', '-q', 'origin', 'fix-812:other-813')
        self.merge('other-813')  # main moves on
        self.git('push', '-q', 'origin', ':other-813')
        self.merge('main', into='fix-812')  # GitHub's "Update branch": its tip is no longer the agent's commit
        self.assertEqual(self.board(), ('missing', 'its work is not all on GitHub'))  # that tip is in no other branch yet
        self.merge()
        self.assertEqual(self.board(), ('finished', ''))
        self.assertEqual(self.wait(), FINISHED, self.out)
        self.assertIn(f'fix-812 {self.sha[:7]} is merged', self.out)  # not "nothing is left uncommitted": a worktree may be gone

    def test_mains_lock_has_tested_what_is_in_main(self):
        self.lantern()
        self.ran('npm run check')
        self.ran('npm run test:integration', code=1)
        self.done()
        self.merge(into='lamps-800')
        self.assertEqual(self.board(), ('missing', 'its tests have not passed on its last commit'))
        self.merge('lamps-800')
        self.assertEqual(self.board(), ('finished', ''))

    def test_work_left_in_a_merged_agents_worktree_is_still_missing(self):
        self.lantern()
        self.green()
        self.done()
        self.merge()
        self.write(f'{self.wt}/new.ts', 'x')
        self.assertEqual(self.board(), ('missing', 'some of its work is not committed'))
        os.remove(f'{self.wt}/new.ts')
        self.git('commit', '-q', '--allow-empty', '-m', 'one more, not pushed')
        self.assertEqual(self.board(), ('missing', 'some of its work is not committed'))

    def test_a_worktree_gone_before_the_merge_cannot_be_checked(self):
        self.lantern()
        self.green()
        self.done()
        subprocess.run(['rm', '-r', self.wt], check=True)
        self.assertEqual(self.board(), ('missing', 'the board cannot tell if all its work is done'))

    def run_check(self):
        return subprocess.run([f'{HERE}/kf-wait-agent', '--check'], env=self.env, cwd=self.wt, capture_output=True,
                              text=True, timeout=15)

    def test_check_asks_the_same_before_the_builder_says_done(self):
        self.ran('npm run check')
        done = self.run_check()
        self.assertEqual(done.returncode, MISSING, done.stdout + done.stderr)
        self.assertIn('no recorded run of npm run test:a4', done.stdout)
        self.ran('npm run test:a4')
        done = self.run_check()
        self.assertEqual((done.returncode, done.stdout.splitlines()[-1]), (FINISHED, f'DONE fix-812 {self.sha}'))

    def test_a_run_on_the_test_machine_counts_and_so_does_one_logged_before_the_place_was(self):
        self.ran('npm run check', where='remote')
        self.ran('npm run test:a4', where=None)
        self.done()
        self.assertEqual(self.wait(), FINISHED, self.out)

    def test_the_suite_lock_records_the_commit_it_tested(self):
        def lock(command):
            return subprocess.run([f'{HERE}/kf-suite-lock', command], env=self.env, cwd=self.wt, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL).returncode
        self.assertEqual([lock('npm run check'), lock('npm run test:a4')], [0, 0])
        self.done()
        self.assertEqual(self.wait(), FINISHED, self.out)
        self.assertEqual(lock('(exit 7) | cat'), 7)  # a pipe no longer hides a failure
        self.assertEqual(lock('yes | head -1'), 141)  # cut short: never finished, so no 0
        self.commit()
        self.done()
        self.assertEqual(lock('npm run check\nfalse\n\ttrue'), 0)  # one line in the log, and not a plain one
        self.missing('cannot tell whether npm run check passed')
        self.commit()
        self.assertEqual([lock('npm run check && touch left.ts'), lock('npm run test:a4')], [0, 0])
        os.remove(f'{self.wt}/left.ts')
        self.done()
        self.missing('npm run check ran only with uncommitted changes', 'npm run test:a4 ran only with uncommitted changes')

    def test_tests_answered_from_a_kept_pass_count_on_a_commit_with_the_same_files(self):  # #793
        def lock(command):
            return subprocess.run([f'{HERE}/kf-suite-lock', command], env=self.env, cwd=self.wt, capture_output=True,
                                  text=True)
        self.assertEqual([lock('npm run check').returncode, lock('npm run test:a4').returncode], [0, 0])
        first = self.sha
        self.commit()  # the same files
        said = [lock('npm run check'), lock('npm run test:a4')]
        self.assertEqual([(r.returncode, f'passed on {first[:7]}' in r.stdout) for r in said], [(0, True), (0, True)])
        with open(f'{self.home}/.local/share/kf-run/suite-runs.log') as f:
            self.assertEqual([line.split('\t')[1] for line in f], ['suite.lock', 'suite.lock', 'read', 'read'])
        self.done()
        self.assertEqual(self.wait(), FINISHED, self.out)


class GitHubTests(WorkCase):
    """While the repo is public, GitHub's tests on the commit count, not the runs recorded here (#878)."""

    def setUp(self):
        super().setUp()
        self.done()
        self.says()

    def says(self, *outcomes, pr=True, on=None, pr_at=None, mergeable='MERGEABLE'):
        """GitHub's check runs on the commit, (name, conclusion or None while it runs) each, the later ones started later, and
        the branch's open pull request to main. A third word says what started the workflow run it is in: 'again' (another run
        for the pull request: closed and opened again), 'hand'; else the pull request's first."""
        started = {'pr': '100', 'again': '101', 'hand': '102'}
        checks = [{'id': i, 'name': name, 'status': 'completed' if end else 'in_progress', 'conclusion': end,
                   'details_url': f'https://github.com/Owner/Den/actions/runs/{started[(by or ["pr"])[0]]}/job/{i}',
                   'started_at': f'2026-12-12T01:{i:02}:00Z'} for i, (name, end, *by) in enumerate(outcomes)]
        self.events = {'100': 'pull_request', '101': 'pull_request', '102': 'workflow_dispatch'}
        self.github(checks={on or self.sha: checks}, events=self.events, prs=[{'number': 77, 'headRefName': 'fix-812', 'headRefOid': pr_at or self.sha,
                                                           'mergeable': mergeable}] if pr else [])

    GREEN = [(name, 'success') for name in LOCK]

    def test_passed_on_github_with_no_run_here_is_finished(self):
        self.says(*self.GREEN)
        self.assertEqual(self.wait(), FINISHED, self.out)
        self.assertIn('its tests passed on it', self.out)

    def test_a_failed_test_on_github_is_missing_whatever_passed_here(self):
        self.green()
        for rest in ('success', None):  # said as soon as one fails
            with self.subTest(rest):
                self.says(('Small tests', 'failure'), ('A4 test', 'success'), ('Big app test (1 of 4)', rest))
                self.missing(f'its tests failed on GitHub on {self.sha[:7]}: Small tests')

    def test_tests_still_running_are_fine_and_said(self):
        for outcomes in ([('Small tests', None), ('A4 test', 'success'), ('Big app test (1 of 4)', 'success')], self.GREEN[:2], []):
            with self.subTest(outcomes):
                self.says(*outcomes)
                self.assertEqual(self.wait(), FINISHED, self.out)
                self.assertIn("GitHub's tests still run on it", self.out)
                self.assertNotIn('tests passed', self.out)

    def test_no_pull_request_to_test_it(self):
        self.green()
        self.says(pr=False)
        self.missing(f'no pull request to main has {self.sha[:7]}', 'gh pr create --draft --base main')
        self.says(*self.GREEN[:1], pr=False)  # one run started by hand: the others never come
        self.missing('no pull request to main has')

    def test_a_pull_request_closed_once_its_tests_passed(self):
        """A spec's ticket: its draft pull request to main is closed when the ticket is in the integration branch."""
        self.says(*self.GREEN, pr=False)
        self.assertEqual(self.wait(), FINISHED, self.out)

    def test_merged_into_an_integration_branch_while_its_tests_run(self):
        self.git('push', '-q', 'origin', 'fix-812:main')
        self.commit()
        self.done()
        self.git('switch', '-q', '-c', 'lamps-800', 'origin/main')
        self.git('merge', '-q', '--no-ff', '-m', 'Merge fix-812', 'fix-812')
        self.git('push', '-q', 'origin', 'lamps-800', ':fix-812')
        self.git('switch', '-q', 'fix-812')
        self.says(*self.GREEN[1:], ('Small tests', None))
        self.assertEqual(self.wait(), FINISHED, self.out)
        self.assertIn(f"fix-812 {self.sha[:7]} is merged; GitHub's tests still run on it (2 of 3 passed, none failed)", self.out)
        self.says(('Small tests', 'failure'))
        self.missing('its tests failed on GitHub')

    def test_a_pull_request_at_another_commit(self):
        self.says(pr_at='c0ffee1' + '0' * 33)
        self.missing(f'PR #77 is at c0ffee1 on GitHub, not {self.sha[:7]}')

    def test_a_pull_request_that_clashes_gets_no_tests(self):
        self.says(mergeable='CONFLICTING')
        self.missing('PR #77 clashes with main')
        self.says(*self.GREEN, mergeable='CONFLICTING')  # main moved after its tests
        self.assertEqual(self.wait(), FINISHED, self.out)

    def test_a_test_run_again_counts_by_its_last_run(self):
        self.says(('Small tests', 'failure'), *self.GREEN)
        self.assertEqual(self.wait(), FINISHED, self.out)
        self.says(*self.GREEN, ('Small tests', 'cancelled'))
        self.missing('its tests failed on GitHub')

    def test_a_run_started_by_hand_does_not_hide_the_pull_requests(self):
        """It tests the branch alone, the pull request's run the branch merged with main."""
        hand = ('Small tests', 'success', 'hand')
        self.says(('Small tests', 'failure'), *self.GREEN[1:], hand)
        self.missing('its tests failed on GitHub')
        self.says(*self.GREEN, ('Small tests', 'failure', 'hand'))
        self.assertEqual(self.wait(), FINISHED, self.out)
        self.says(('Small tests', 'cancelled'), *self.GREEN[1:], ('Small tests', 'success', 'again'))  # closed and opened again
        self.assertEqual(self.wait(), FINISHED, self.out)

    def test_the_first_run_run_again_after_the_second_counts(self):
        self.says(('Small tests', 'failure'), *self.GREEN[1:], ('Small tests', 'success', 'again'), ('Small tests', 'failure'))
        self.missing('its tests failed on GitHub')

    def test_two_runs_github_does_not_explain_count_by_the_failed_one(self):
        self.says(('Small tests', 'failure'), *self.GREEN[1:], ('Small tests', 'success', 'hand'))
        with open(f'{self.home}/github.json') as f:
            say = json.load(f)
        self.write('github.json', json.dumps({**say, 'events': {}}))
        self.assertEqual(self.wait(), MISSING, self.out)

    def test_a_clash_github_has_not_worked_out_yet_is_waited_for_and_said(self):
        self.says(mergeable='UNKNOWN')
        self.assertEqual(self.wait(), FINISHED, self.out)
        self.assertIn('GitHub has not said yet whether PR #77 clashes with main', self.out)
        with open(f'{self.home}/github.json') as f:
            say = json.load(f)
        say['prs'][0]['then'] = 'CONFLICTING'  # GitHub works it out once asked
        self.write('github.json', json.dumps(say))
        self.assertEqual(self.check()[0], MISSING)

    def test_github_silent_or_refusing_is_not_a_pass(self):
        self.green()
        self.write('github.json', 'null')
        self.missing('could not ask GitHub')
        self.github(checks={self.sha: 'refused'})
        self.missing('could not ask GitHub', 'Resource not accessible')

    def test_private_again_is_asked_each_time(self):
        """The guard's remembered answer is hours old: a commit is never judged by it."""
        self.write('.local/share/kf-run/repo-private.json', json.dumps({'repo': 'owner/den', 'private': True, 'asked': time.time()}))
        self.green()
        self.says(('Small tests', 'failure'))
        self.missing('its tests failed on GitHub')

    def test_a_red_run_here_is_githubs_to_judge(self):
        self.ran('npm run test:integration -- ui-setup', code=1)
        self.says(*self.GREEN)
        self.assertEqual(self.wait(), FINISHED, self.out)

    def check(self):
        done = subprocess.run([f'{HERE}/kf-wait-agent', '--check'], env=self.env, cwd=self.wt, capture_output=True, text=True, timeout=15)
        return done.returncode, done.stdout

    def test_check_gives_a_builder_the_done_line_while_github_tests(self):
        self.says(('Small tests', None))
        code, out = self.check()
        self.assertEqual((code, out.splitlines()[-1]), (FINISHED, f'DONE fix-812 {self.sha}'), out)
        self.assertIn("GitHub's tests still run on it", out)
        self.says(('Small tests', 'failure'))
        code, out = self.check()
        self.assertEqual(code, MISSING, out)
        self.assertNotIn('DONE fix-812', out)


class Review(Case):
    """A review or write-up is finished when its report is whole."""

    BRIEF = ('Write it:\n- `# <code>: <what>`\n- `## Went well`\n- `## Change`: numbered\nRead `## Other` in rules.md.\n'
             'Its last line: `DONE <code>`.\n')

    def setUp(self):
        super().setUp()
        self.write(f'{self.notes}/fix-812/brief.md', self.BRIEF)
        self.talk((200, 'claude', 'Report written.'), prompt='Read ~/kaijuflow-notes/fix-812/brief.md and follow it.')

    WHOLE = '# B1\n## Went well\nyes\n## Change\n1. `TODO` lines\n'

    def test_a_whole_report_is_finished(self):
        self.say(self.WHOLE + 'DONE B1\n')
        self.assertEqual(self.wait(), FINISHED, self.out)

    def test_a_part_its_brief_names_is_missing(self):
        self.say('# B1\n## Went well\nyes\nDONE B1\n')
        self.assertEqual(self.wait(), MISSING, self.out)
        self.assertIn('no part "Change"', self.out)
        self.assertNotIn('"Other"', self.out)

    def test_a_part_the_lead_names_is_missing(self):
        self.say(self.WHOLE + 'DONE B1\n')
        self.assertEqual(self.wait('fix-812', self.report, '--part', 'To install'), MISSING, self.out)
        self.assertIn('no part "To install"', self.out)

    def test_a_placeholder(self):  # fix323-ui, 2026-12-01
        self.say(self.WHOLE + 'Integration: TBD\nDONE B1\n')
        self.assertEqual(self.wait(), MISSING, self.out)
        self.assertIn('Integration: TBD', self.out)

    def test_a_finished_report_without_its_done_line_wakes_the_lead(self):  # #479 (29 min), #496 (16 min)
        self.say(self.WHOLE, ago=180)
        self.assertEqual(self.wait(), MISSING, self.out)
        self.assertIn('does not end with a DONE line', self.out)
        self.assertIn('## Went well', self.out)

    def test_a_report_just_written_may_still_grow(self):
        self.say(self.WHOLE, ago=20)
        self.assertEqual(self.wait('fix-812', '--now'), WORKING, self.out)

    def test_a_finished_agent_whose_pane_is_closed(self):
        self.say(self.WHOLE + 'DONE B1\n')
        self.agent(None)
        self.assertEqual(self.wait(), MISSING, self.out)  # perhaps an earlier round's report: nothing here can tell
        self.assertIn('cannot tell whether its report answers its last prompt', self.out)

    def test_a_pane_closed_during_the_wait(self):
        self.agent('working')
        self.env['KF_WAIT_POLL'] = '1'
        p = subprocess.Popen([f'{HERE}/kf-wait-agent', 'fix-812', self.report], env=self.env, stdout=subprocess.PIPE, text=True)
        while not os.path.exists(f'{self.home}/herdr-asked') and p.poll() is None:  # its first look
            time.sleep(0.05)
        self.say(self.WHOLE + 'DONE B1\n')
        self.agent(None)
        out = p.communicate(timeout=15)[0]
        self.assertEqual(p.returncode, FINISHED, out)

    def test_a_done_that_is_not_the_last_line(self):
        for text in ('# B1\n## Went well\nDONE with part 1, part 2 next.\n## Change\nnot looked at yet\n',
                     self.WHOLE + 'DONE B1\nStill to do: the second file.\n', self.WHOLE + 'DONE: part 1, went well\n'):
            with self.subTest(text):
                self.say(text, ago=180)
                self.assertEqual(self.wait(), MISSING, self.out)
                self.assertIn('does not end with a DONE line', self.out)

    def test_a_result_still_pending(self):
        for line in ('Integration: pending', '- A4: still running.'):
            with self.subTest(line):
                self.say(f'{self.WHOLE}{line}\nDONE B1\n')
                self.assertEqual(self.wait(), MISSING, self.out)

    def test_the_answer_says_what_was_not_checked(self):
        self.say('It is fine.\nDONE B1\n')
        self.talk((200, 'claude', 'Done.'), prompt='Review it. Last line: `DONE B1`.')
        self.assertEqual(self.wait(), FINISHED, self.out)
        self.assertIn('no commit to check', self.out)
        self.assertIn('its brief lists no parts', self.out)

    def test_an_agent_whose_brief_does_not_say_how_to_end(self):
        self.say('It is fine.\nDONE B1\n')
        self.talk((200, 'claude', 'Done.'), prompt='Look at it.')
        self.assertEqual(self.wait(), MISSING, self.out)
        self.assertIn('--review', self.out)
        self.assertEqual(self.wait('fix-812', '--review'), FINISHED, self.out)

    def test_a_reviewer_in_a_builders_worktree_is_no_builder(self):
        self.git('init', '-q', '-b', 'fix-9', self.wt, cwd=self.home)
        self.git('commit', '-q', '--allow-empty', '-m', 'the builder goes on')
        self.say(self.WHOLE + 'DONE B1\n')
        self.assertEqual(self.wait(), FINISHED, self.out)

    def test_a_server_left_running_does_not_hide_a_report_without_done(self):
        self.say(self.WHOLE, ago=660)
        self.talk((650, 'claude', 'Done.'), prompt='Read ~/kaijuflow-notes/fix-812/brief.md.')
        self.background('sleep', '31')
        self.assertEqual(self.wait(), MISSING, self.out)
        self.assertIn('still running: sleep 31', self.out)

    def second_round(self, *entries, how='user', last='DONE B1'):
        self.say(f'{self.WHOLE}{last}\n', ago=900)
        self.talk((600, how, 'Now the second round.'), *entries, prompt='Read ~/kaijuflow-notes/fix-812/brief.md.')

    def test_a_done_from_before_the_agents_last_prompt_is_not_this_rounds(self):
        for how, filler in (('user', ''), ('queued', ''), ('user', 'x' * 5_000_000)):  # far back in a long transcript
            with self.subTest(how, filler=len(filler)):
                self.second_round((590, 'filler', filler), (30, 'claude', 'On it.'), how=how)
                self.agent('working')
                self.assertEqual(self.wait('fix-812', '--now'), WORKING, self.out)
                self.agent('idle')
                self.assertEqual(self.wait('fix-812', '--now'), WORKING, self.out)
                self.second_round((590, 'filler', filler), (180, 'claude', 'Hm.'), how=how)
                self.assertEqual(self.wait(), MISSING, self.out)
                self.assertIn('older than its last prompt', self.out)

    def test_a_second_round_that_died_names_the_error(self):
        self.second_round((90, 'error', 'API Error: 500'))
        self.assertEqual(self.wait(), STOPPED, self.out)
        self.assertIn('API Error: 500', self.out)

    def test_a_second_round_whose_command_runs_is_working(self):
        for last in ('DONE B1', 'BLOCKED: which colour?'):
            with self.subTest(last):
                self.second_round((300, 'claude', 'Waiting for my script.'), last=last)
                self.background('sleep', '31')
                self.assertEqual(self.wait('fix-812', '--now'), WORKING, self.out)

    def test_a_second_rounds_brief_replaces_the_first(self):
        self.write(f'{self.notes}/fix-812/fixup-brief.md', 'Last line `DONE fix-812 <sha>`.')
        self.talk((600, 'user', f'Read ~/kaijuflow-notes/fix-812/fixup-brief.md. Report: {self.report}'), (200, 'claude', 'Done.'),
                  prompt='Read ~/kaijuflow-notes/fix-812/brief.md and follow it.')
        self.say('Fixed.\nDONE fix-812\n')
        self.assertEqual(self.wait(), MISSING, self.out)
        self.assertIn('names no commit', self.out)
        self.assertNotIn('no part', self.out)

    def test_a_note_from_the_lead_does_not_replace_the_brief(self):
        self.write(f'{self.notes}/fix-812/other.md', 'The review ended in `DONE review-spec`.')
        self.talk((600, 'user', 'Lead note: read ~/kaijuflow-notes/fix-812/other.md too.'), (200, 'claude', 'Done.'))
        self.say('Built.\nDONE fix-812\n')
        self.assertEqual(self.wait(), MISSING, self.out)
        self.assertIn('names no commit', self.out)

    def test_a_review_the_fixer_reads_does_not_say_how_the_fixer_ends(self):
        review = self.write(f'{self.notes}/fix-812/review-spec.md', 'Two bugs. It ended in `DONE review-spec`.')
        self.talk((200, 'claude', 'Done.'), prompt=f'Fix the findings in {review}. Report: {self.report}')
        self.say('Fixed.\nDONE fix-812\n')
        self.assertEqual(self.wait(), MISSING, self.out)
        self.assertIn('does not say how to end', self.out)

    def test_a_reviewers_own_prompt_wins_over_the_builders_brief_it_names(self):  # rev656b-spec, 2026-12-06
        brief = self.write(f'{self.notes}/fix-812/brief-2.md', 'Build it. Last line `DONE <branch> <sha>`.')
        self.say('All good.\nDONE review-spec\n')
        self.talk((200, 'claude', 'Done.'), prompt=f'Review it; the spec is {brief}. Report: {self.report}. Its last line is `DONE review-spec`.')
        self.assertEqual(self.wait(), FINISHED, self.out)
        self.talk((200, 'claude', 'Done.'), prompt=f'Follow {brief}; the review said `DONE review-spec`. Report: {self.report}.')
        self.assertEqual(self.wait(), MISSING, self.out)

    def test_a_bare_done_is_a_claim(self):
        self.say(self.WHOLE + 'DONE\n')
        self.assertEqual(self.wait(), FINISHED, self.out)
        self.talk((60, 'claude', 'Done.'))  # a builder
        self.assertEqual(self.wait(), MISSING, self.out)
        self.assertIn('names no commit', self.out)

    def test_a_local_command_or_an_interrupt_is_no_prompt(self):
        self.say(self.WHOLE + 'DONE B1\n', ago=300)
        self.talk((200, 'user', '<command-name>/compact</command-name>'), (190, 'user', '[Request interrupted by user]'),
                  prompt='Read ~/kaijuflow-notes/fix-812/brief.md and follow it.')
        self.assertEqual(self.wait(), FINISHED, self.out)

    def test_talk_of_a_done_line_does_not_say_how_to_end(self):
        self.talk((200, 'claude', 'Done.'), prompt='Build it and write the DONE line last.')
        self.say('Built.\nDONE fix-812\n')
        self.assertEqual(self.wait(), MISSING, self.out)
        self.assertIn('does not say how to end', self.out)

    def test_done_while_the_agent_works_on(self):
        self.say(self.WHOLE + 'DONE B1\n', ago=20)
        self.agent('working')
        self.assertEqual(self.wait('fix-812', '--now'), WORKING, self.out)  # it may be writing its last message
        self.say(self.WHOLE + 'DONE B1\n', ago=400)
        self.assertEqual(self.wait(), MISSING, self.out)
        self.assertIn('still working', self.out)


class Stopped(Case):
    def stopped(self, *words):
        self.assertEqual(self.wait(), STOPPED, self.out)
        self.assertTrue(self.out.startswith('STOPPED: fix-812'), self.out)
        for w in words:
            self.assertIn(w, self.out)

    def test_an_agent_that_died_on_an_error(self):  # #511's builder: dead for 83 minutes, "still building"
        self.talk((90, 'error', 'API Error: Connection lost mid-response.'))
        self.stopped('API Error: Connection lost mid-response.')

    def test_an_agent_told_to_carry_on_after_an_error(self):
        self.talk((90, 'error', 'API Error: Connection lost mid-response.'), (5, 'user', 'Carry on.'))
        self.assertEqual(self.wait('fix-812', '--now'), WORKING, self.out)

    def test_an_agent_that_is_gone(self):
        self.talk((90, 'claude', 'Reading.'))
        self.agent(None)
        self.stopped('its pane is gone')

    def test_an_agent_waiting_at_a_question(self):
        self.talk((90, 'claude', 'Which one?'))
        self.agent('blocked')
        self.stopped('waiting at a question')

    def test_something_unexpected_is_said_not_swallowed(self):
        self.talk((90, 'claude', 'Reading.'))
        self.write('herdr.json', '{"result": {"agent": "?"}}')
        self.stopped('cannot tell')

    def test_blocked_in_its_report(self):
        self.talk((90, 'claude', 'I need an answer.'))
        self.say('Half built.\n\nBLOCKED: which colour?\n')
        self.stopped('BLOCKED: which colour?', 'Half built.')

    def test_blocked_with_its_choices_below(self):
        self.talk((90, 'claude', 'I need an answer.'))
        self.say('Half built.\n\nBLOCKED: which colour?\n- red\n- blue\n')
        self.stopped('BLOCKED: which colour?')


class Quiet(Case):
    """Idle, nothing in the background, no report."""

    def test_idle_too_long(self):
        self.talk((660, 'claude', 'I will look later.'))
        self.assertEqual(self.wait(), QUIET, self.out)
        self.assertTrue(self.out.startswith('QUIET TOO LONG: fix-812'), self.out)
        self.assertIn('11 min', self.out)

    def test_idle_while_its_command_runs_is_working(self):  # build-1130: idle three times while its tests ran
        self.talk((660, 'claude', 'Waiting for the tests.'))
        self.background('bash', f'{HERE}/kf-suite-lock', 'sleep 30')
        self.assertEqual(self.wait('fix-812', '--now'), WORKING, self.out)
        self.assertTrue(self.out.startswith('STILL WORKING: fix-812'), self.out)
        self.assertIn('test run: sleep 30', self.out)

    def test_a_labelled_test_run_says_its_label(self):  # kf-merge's runs: which pull request they merge
        self.talk((660, 'claude', 'Merging.'))
        self.background('bash', f'{HERE}/kf-suite-lock', 'sleep 30', env={'KF_RUN_LABEL': 'merging #12'})
        self.assertEqual(self.wait('fix-812', '--now'), WORKING, self.out)
        self.assertIn('test run: merging #12: sleep 30', self.out)

    def test_a_background_command_that_hangs(self):  # 2026-11-20: three builders hung on a CI watch
        self.talk((3700, 'claude', 'Watching CI.'))
        self.background('sleep', '30')
        self.assertEqual(self.wait(), QUIET, self.out)

    def test_the_hours_run_out(self):
        self.talk((5, 'claude', 'Reading.'))
        self.agent('working')
        self.assertEqual(self.wait('fix-812', self.report, '0'), WORKING, self.out)
        self.assertIn('STILL WORKING', self.out)


class ForTheOwner(Case):
    """What a report has for the owner reaches its lead whole, however short the rest is cut (#674)."""

    def shown(self, report):
        self.talk((60, 'claude', 'Done.'), prompt='Review it. End with `DONE review-spec`.')
        self.say(report + '\n\nDONE review-spec\n')
        self.assertEqual(self.wait('fix-812', self.report, '--now'), FINISHED, self.out)
        return self.out

    def test_its_part_is_printed_whole(self):
        part = '\n'.join(f'- Question {i}: teal or blue?' for i in range(40))
        out = self.shown(f'All good.\n\n## Findings\nlong story\n\n## For the owner\nTwo kinds.\n\n### Lamps\n{part}\n```\n# a comment\n```\nend of it\n\n## Log\nmore')
        self.assertIn(f'Two kinds.\n\n### Lamps\n{part}\n```\n# a comment\n```\nend of it', out)
        self.assertNotIn('long story', out)
        self.assertNotIn('more', out.split('end of it')[1])
        self.assertEqual(out.count('DONE review-spec'), 1)

    def test_printed_once_when_the_summary_has_it(self):
        self.assertEqual(self.shown('All good.\n\n**For the owner:** the lamp is teal now.').count('the lamp is teal now'), 1)

    def test_nothing_for_the_owner(self):
        for words in ('Nothing.', '- None', 'Nothing to choose.', '(nothing)', ''):
            with self.subTest(words):
                self.assertNotIn('FOR THE OWNER', self.shown(f'All good.\n\n## Log\n{"x " * 2000}\n\n## For the owner\n{words}'))
        self.assertIn('FOR THE OWNER', self.shown(f'All good.\n\n## Log\n{"x " * 2000}\n\n## For the owner\nNothing to choose, but your sign-in ends Tuesday.'))


if __name__ == '__main__':
    unittest.main()
