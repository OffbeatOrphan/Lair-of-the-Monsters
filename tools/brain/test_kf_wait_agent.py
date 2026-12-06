"""Tests for `kf-wait-agent` (#607): waiting on an agent ends in an answer the tool checked itself. The real command runs
against a made-up herdr, sample transcripts and a real git repo whose "GitHub" is a folder; `kf-suite-lock` runs for real
with a stand-in for systemd. No herdr, no network.

    python3 -I -m unittest discover -s tools/brain -p 'test_kf_wait_agent.py'
"""
import json
import os
import subprocess
import tempfile
import time
import unittest

import kf_agent_record
import kf_state

HERE = os.path.dirname(os.path.abspath(__file__))
SID = '00000607-aaaa-bbbb-cccc-000000000607'
HERDR = '''#!/usr/bin/env python3
import os, sys
state = os.path.join(os.environ['HOME'], 'herdr.json')
if sys.argv[1:3] == ['agent', 'get'] and os.path.exists(state):
    print(open(state).read())
elif sys.argv[1:3] == ['agent', 'get']:
    print('{"error":{"code":"agent_not_found","message":"agent target not found"}}')
    sys.exit(1)
'''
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
        for name, text in (('herdr', HERDR), ('systemd-run', SYSTEMD_RUN), ('journalctl', '#!/bin/sh\n')):
            os.chmod(self.write(f'bin/{name}', text), 0o755)
        self.notes = f'{self.home}/kaijuflow-notes'
        self.report = f'{self.notes}/fix-812/report.md'
        self.wt = f'{self.home}/code/wt-812'
        self.agent('idle')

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

    def talk(self, *entries, prompt='Fix it.', started=7200):
        """The agent's transcript: its first prompt `started` s ago, then (seconds ago, who, text) entries."""
        lines = []
        for ago, who, text in [(started, 'user', prompt), *entries]:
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

    def background(self, *argv):
        p = subprocess.Popen(argv, env=dict(self.env, CLAUDE_CODE_SESSION_ID=SID), start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(p.wait)
        self.addCleanup(os.killpg, p.pid, 9)
        time.sleep(0.5)


class Builder(Case):
    """A builder's DONE counts only when git and the recorded test runs say so too."""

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

    def ran(self, command, code=0, on=None):
        """A run as kf-suite-lock logs it."""
        os.makedirs(f'{self.home}/.local/share/kf-run', exist_ok=True)
        with open(f'{self.home}/.local/share/kf-run/suite-runs.log', 'a') as f:
            f.write('\t'.join(['2026-12-06T17:08:27Z', 'suite.lock', '0', '20', str(code), '1', '6974', '0', self.wt, command,
                               '403.8M', on or self.sha]) + '\n')

    def done(self):
        self.say(f'Built it.\n\nDONE fix-812 {self.sha}\n')

    def green(self):
        self.ran('npm run check')
        self.ran('npm run test:a4')

    def test_pushed_clean_and_tested_is_finished_and_checked(self):
        self.green()
        self.done()
        self.assertEqual(self.wait(), FINISHED, self.out)
        self.assertTrue(self.out.startswith('FINISHED AND CHECKED: fix-812'), self.out)
        self.assertIn('Built it.', self.out)  # the report follows, as before

    def missing(self, *words):
        self.assertEqual(self.wait(), MISSING, self.out)
        self.assertTrue(self.out.startswith('SAYS FINISHED, BUT SOMETHING IS MISSING: fix-812'), self.out)
        for w in words:
            self.assertIn(w, self.out)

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
        self.ran('npm run check', code=1)
        self.ran('npm run test:integration -- ui-setup  ui-try', code=1)
        self.ran('npm ci && (cd ui && npm ci) && npm run check > /x/check.log 2>&1 && npm run test:a4 2>&1 | tail -5')
        self.ran('npm run test:integration')
        self.done()
        self.assertEqual(self.wait(), FINISHED, self.out)

    def test_a_result_the_command_line_hides_is_no_pass(self):  # review-461, review-471: `npm run check; echo EXIT $?`
        self.ran('npm run check > /x/check.log 2>&1; echo EXIT $?')
        self.ran('npm run test:a4')
        self.done()
        self.missing("npm run check's result is hidden")

    def test_a_run_in_another_folder_does_not_count(self):
        self.ran('cd /elsewhere && npm run check')
        self.ran('npm run test:a4')
        self.done()
        self.missing('no recorded run of npm run check')

    def test_a_builder_whose_done_names_no_commit_is_still_checked(self):
        self.say('Built it.\n\nDONE fix-812\n')
        self.missing('names no commit', 'no recorded run of npm run check')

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

    def test_the_suite_lock_records_the_commit_it_tested(self):
        def lock(command):
            return subprocess.run([f'{HERE}/kf-suite-lock', command], env=self.env, cwd=self.wt, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL).returncode
        self.assertEqual([lock('npm run check'), lock('npm run test:a4')], [0, 0])
        self.done()
        self.assertEqual(self.wait(), FINISHED, self.out)
        self.assertNotEqual(lock('npm run nothing 2>&1 | tail -1'), 0)  # a pipe no longer hides a failure
        self.commit()
        self.assertEqual([lock('npm run check && touch left.ts'), lock('npm run test:a4')], [0, 0])
        os.remove(f'{self.wt}/left.ts')
        self.done()
        self.missing('npm run check ran only with uncommitted changes', 'npm run test:a4 ran only with uncommitted changes')


class Review(Case):
    """A review or write-up is finished when its report is whole."""

    BRIEF = 'Write it:\n- `# <code>: <what>`\n- `## Went well`\n- `## Change`: numbered\nRead `## Other` in rules.md.\n'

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
        self.assertIn('no DONE line', self.out)
        self.assertIn('## Went well', self.out)

    def test_a_report_just_written_may_still_grow(self):
        self.say(self.WHOLE, ago=20)
        self.assertEqual(self.wait('fix-812', '--now'), WORKING, self.out)

    def test_a_finished_agent_whose_pane_is_closed(self):
        self.say(self.WHOLE + 'DONE B1\n')
        self.agent(None)
        self.assertEqual(self.wait(), FINISHED, self.out)

    def test_a_done_from_before_the_agents_last_prompt_is_not_this_rounds(self):
        self.say(self.WHOLE + 'DONE B1\n', ago=900)
        self.talk((300, 'user', 'Now the second round.'), (30, 'claude', 'On it.'))
        self.agent('working')
        self.assertEqual(self.wait('fix-812', '--now'), WORKING, self.out)
        self.agent('idle')
        self.assertEqual(self.wait(), MISSING, self.out)
        self.assertIn('older than its last prompt', self.out)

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

    def test_blocked_in_its_report(self):
        self.talk((90, 'claude', 'I need an answer.'))
        self.say('Half built.\n\nBLOCKED: which colour?\n')
        self.stopped('BLOCKED: which colour?', 'Half built.')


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

    def test_a_background_command_that_hangs(self):  # 2026-11-20: three builders hung on a CI watch
        self.talk((3700, 'claude', 'Watching CI.'))
        self.background('sleep', '30')
        self.assertEqual(self.wait(), QUIET, self.out)

    def test_the_hours_run_out(self):
        self.talk((5, 'claude', 'Reading.'))
        self.agent('working')
        self.assertEqual(self.wait('fix-812', self.report, '0'), WORKING, self.out)
        self.assertIn('STILL WORKING', self.out)


if __name__ == '__main__':
    unittest.main()
