"""Tests for prwatch.py (wait for a PR's CI, say once whether it is ready to merge). gh is faked; no network."""
import contextlib
import copy
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import needscheck
import prwatch

GREEN = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', '2026-11-23-prwatch',
                                    'pr-230-green.json')))  # PR #230 as gh 2.46 printed it, all three checks passed
GREEN['headRefName'] = 'retro-218-fixes-229'  # PR #230's branch; asked for since #392, after the capture
GREEN.update(baseRefName='main', mergeable='MERGEABLE', state='OPEN')  # asked for since #665
CONFLICT = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', '2026-12-06-prwatch',
                                       'pr-586-conflict.json')))  # PR #586 as gh 2.106 printed it, clashing with main
REFUSED = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', '2026-12-09-checks-refused',
                            'pr-715-view.err')).read().strip()  # gh 2.106 asked for PR #715's checks with the agents' key (#810)


def with_checks(answer, **changes):
    """The captured answer with the named checks changed, e.g. a4-isolated={'status': 'IN_PROGRESS', 'conclusion': ''}."""
    a = copy.deepcopy(answer)
    for c in a['statusCheckRollup']:
        c.update(changes.get(c['name'].split(' ')[0], {}))
    return a


RUNNING = with_checks(GREEN, **{'a4-isolated': {'status': 'IN_PROGRESS', 'conclusion': ''}})
RED = with_checks(GREEN, **{'discovery-stream': {'conclusion': 'FAILURE'}})


class FakeGh:
    """Answers `gh pr view` with the next answer in turn (the last one repeats); an Exception in the list is raised.
    Read on gh 2.106.0 (2026-12-22): `gh pr view --help`, `gh repo view --help`, `gh api --help`, and captured answers in `fixtures/`.
    `gh api .../contents/.github/required-checks.txt?ref=main` (the checks a PR to main must pass, #939) answers `lock`, one
    name a line: by default PR #230's three checks. The PR changes
    docs only, so it needs no quick check (#666; test_needscheck.py has those that do). `refused`: the agents' key may not
    read the checks (#810): a `gh pr view` that asks for them fails as gh did for PR #715; one without them gets the rest."""

    def __init__(self, *answers, lock=tuple(c['name'] for c in GREEN['statusCheckRollup']), private=False, refused=False):
        self.private, self.refused = private, refused
        self.answers, self.calls, self.lock, self.lock_calls = list(answers), [], lock, []

    def __call__(self, args):
        if args == ['repo', 'view', '--json', 'isPrivate']:
            if isinstance(self.private, Exception):
                raise self.private
            return json.dumps({'isPrivate': self.private})
        if args[0] == 'api' and '/files' in args[-1]:
            return json.dumps([[{'filename': 'docs/a.md'}]])
        if args[-1] == 'headRefOid,changedFiles':
            return json.dumps({'headRefOid': self.head, 'changedFiles': 1})
        if args[0] == 'api':
            self.lock_calls.append(args)
            if isinstance(self.lock, Exception):
                raise self.lock
            return ''.join(f'{n}\n' for n in self.lock)
        self.calls.append(args)
        if self.refused and 'statusCheckRollup' in args[-1].split(','):
            raise prwatch.GhError(REFUSED)
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        if self.refused and isinstance(a, dict):
            a = {k: v for k, v in a.items() if k in args[-1].split(',')}
        self.head = a['headRefOid'] if isinstance(a, dict) else None
        return a if isinstance(a, str) else json.dumps(a)


def no_git(args):
    """A folder that is not the PR's branch: git names another branch."""
    return {'rev-parse --abbrev-ref HEAD': 'main', 'rev-parse HEAD': 'f' * 40}[' '.join(args)]


def git_on(branch, sha):
    """The local checkout is `branch` at `sha`."""
    return lambda args: {'rev-parse --abbrev-ref HEAD': branch, 'rev-parse HEAD': sha}[' '.join(args)]


def run(argv, fake, slept=None, git=no_git, land=None):
    """main's exit code and lines; `slept`, when given, gets each wait main asks for; `land`: as the command passes it."""
    out, t = io.StringIO(), [0.0]

    def sleep(s):
        t[0] += s
        if slept is not None:
            slept.append(s)
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = prwatch.main(argv, run_gh=fake, sleep=sleep, clock=lambda: t[0], run_git=git, land=land)
    return code, out.getvalue().splitlines()


class PrWatchTest(unittest.TestCase):
    def test_green_says_ready_at_once_and_exits_0(self):
        code, lines = run(['230'], FakeGh(GREEN))
        self.assertEqual((code, lines), (0, ['PR #230 GREEN at b025f27']))

    # #757: in a private repo the workflows start by hand only.
    def test_a_private_repos_pr_waits_for_no_tests_and_is_ready_for_kf_merge(self):
        none = dict(GREEN, statusCheckRollup=[])
        no_lock = prwatch.GhError('Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)')
        for answer in (none, GREEN):  # GREEN: a run started by hand passed
            for argv in (['230'], ['230', '--now']):
                slept = []
                self.assertEqual(run(argv, FakeGh(answer, lock=no_lock, private=True), slept), (0, [
                    'PR #230 READY at b025f27: the repo is private, so GitHub runs no tests on its pull requests']))
                self.assertEqual(slept, [])
        self.assertEqual(run(['230'], FakeGh(RUNNING, RED, lock=no_lock, private=True))[0], 1)
        self.assertEqual(run(['230'], FakeGh(dict(none, mergeable='CONFLICTING'), private=True))[0], 4)
        code, lines = run(['230'], FakeGh(dict(none, mergeable='UNKNOWN'), none, private=True))
        self.assertEqual((code, len(lines)), (0, 2), lines)
        self.assertNotIn('0 ', lines[0])

    def test_a_repo_github_does_not_call_private_or_public_is_never_ready(self):
        self.assertEqual(run(['230'], FakeGh(dict(GREEN, statusCheckRollup=[]), private=prwatch.GhError('HTTP 502')))[0], 2)

    # #810: the agents' key is fine-grained, and GitHub lets no such key read check runs.
    def test_checks_the_key_may_not_read_are_cannot_tell_never_green(self):
        no_lock = prwatch.GhError('Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)')
        for private, then in ((False, ''), (True, '; the repo is private, so GitHub runs no tests on its pull requests')):
            for argv in (['230'], ['230', '--now']):
                with self.subTest(private=private, argv=argv):
                    slept = []
                    self.assertEqual(run(argv, FakeGh(GREEN, refused=True, private=private, lock=no_lock), slept),
                                     (6, [f'PR #230 CANNOT TELL at b025f27: this key may not read its check results on GitHub{then}']))
                    self.assertEqual(slept, [])
        self.assertEqual(run(['230'], FakeGh(dict(GREEN, isDraft=True), refused=True))[1],
                         ['PR #230 CANNOT TELL at b025f27 (draft): this key may not read its check results on GitHub'])

    def test_with_checks_it_may_not_read_the_rest_is_still_judged(self):
        self.assertEqual(run(['230'], FakeGh(dict(GREEN, mergeable='CONFLICTING'), refused=True))[0], 4)
        code, lines = run(['230', '--now', '--sha', 'c0ffee1'], FakeGh(GREEN, refused=True))
        self.assertEqual((code, lines[0][:22]), (0, 'PR #230 NOT JUDGED: Gi'))
        refused_else = prwatch.GhError('GraphQL: Resource not accessible by personal access token (repository.pullRequest)')
        self.assertEqual(run(['230'], FakeGh(refused_else))[0], 2)  # the PR itself, not its checks: a failure

    def test_reads_only_the_fields_it_needs(self):
        fake = FakeGh(GREEN)
        run(['230'], fake)
        self.assertEqual(fake.calls[0], ['pr', 'view', '230', '--json', 'baseRefName,headRefName,headRefOid,isDraft,mergeable,state,statusCheckRollup'])

    def test_running_prints_one_line_at_once_then_the_verdict_when_done(self):
        code, lines = run(['230'], FakeGh(RUNNING, RUNNING, RUNNING, GREEN))
        self.assertEqual(code, 0)
        self.assertEqual(lines, ['PR #230: watching 3 checks at b025f27, 1 still running', 'PR #230 GREEN at b025f27'])

    def test_now_is_one_look_and_running_is_no_error(self):  # #683: Claude Code shows any exit but 0 as an error
        for answer, git, said in (
                (RUNNING, no_git, 'PR #230 STILL RUNNING at b025f27: 2 of 3 checks passed, none failed; waiting for a4-isolated'),
                (dict(GREEN, statusCheckRollup=[]), no_git, 'PR #230 STILL RUNNING at b025f27: no check has started yet'),
                (GREEN, git_on('retro-218-fixes-229', 'c0ffee1' + '0' * 33),
                 'PR #230 NOT JUDGED: GitHub has b025f27, not c0ffee1'),
                (GREEN, no_git, 'PR #230 GREEN at b025f27')):
            slept = []
            code, lines = run(['230', '--now'], FakeGh(answer), slept, git)
            self.assertEqual((code, len(lines), slept), (0, 1, []), lines)
            self.assertTrue(lines[0].startswith(said), lines)
        self.assertEqual(run(['--now', '230'], FakeGh(RED)), (1, ['PR #230 RED at b025f27: discovery-stream']))

    def test_the_last_check_finishing_is_seen_within_5_s(self):
        slept = []
        self.assertEqual(run(['230'], FakeGh(RUNNING, GREEN), slept)[0], 0)
        self.assertEqual(slept, [5.0])

    def test_red_names_the_failed_checks_and_exits_1(self):
        code, lines = run(['230'], FakeGh(RUNNING, RED))
        self.assertEqual(code, 1)
        self.assertEqual(lines[-1], 'PR #230 RED at b025f27: discovery-stream')

    def test_a_failed_check_is_red_at_once_while_others_still_run(self):
        # 2026-11-24, indexers-298 at 19c40ba: KaijuFlow CI failed 81 s in, discovery-stream ran 4 more minutes
        failed_early = with_checks(RED, **{'a4-isolated': {'status': 'IN_PROGRESS', 'conclusion': ''}})
        fake = FakeGh(failed_early, GREEN)
        code, lines = run(['230'], fake)
        self.assertEqual((code, lines), (1, ['PR #230 RED at b025f27: discovery-stream (1 check still running)']))
        self.assertEqual(len(fake.calls), 1)

    def test_a_pr_that_clashes_with_main_is_conflict_at_once_with_its_own_exit_code(self):  # #665
        said = f"PR #586 CONFLICT at {CONFLICT['headRefOid'][:7]}"
        for answer in (CONFLICT, dict(CONFLICT, statusCheckRollup=[]),  # GitHub starts no checks on a clashing push
                       dict(CONFLICT, statusCheckRollup=RUNNING['statusCheckRollup']),
                       dict(CONFLICT, statusCheckRollup=RED['statusCheckRollup'])):
            for argv in (['586'], ['586', '--now']):
                slept = []
                code, lines = run(argv, FakeGh(answer), slept)
                self.assertEqual((code, len(lines), slept), (4, 1, []), lines)
                self.assertTrue(lines[0].startswith(said), lines)
                self.assertIn('clashes with main', lines[0])

    def test_a_clash_that_comes_while_watching_ends_the_watch(self):
        code, lines = run(['230'], FakeGh(RUNNING, dict(RUNNING, mergeable='CONFLICTING')))
        self.assertEqual((code, len(lines)), (4, 2), lines)

    # #590: on 2026-12-03 PR #584's failed discovery-stream was rerun; GitHub left it out of the rollup for a moment, and
    # prwatch said GREEN on the two checks it still listed.
    LEFT_OUT = dict(GREEN, statusCheckRollup=[c for c in GREEN['statusCheckRollup'] if c['name'] != 'discovery-stream'])

    def test_a_rerun_check_left_out_of_the_rollup_is_waited_for(self):
        fake = FakeGh(self.LEFT_OUT, self.LEFT_OUT, with_checks(GREEN, **{'discovery-stream': {'status': 'IN_PROGRESS', 'conclusion': ''}}), GREEN)
        self.assertEqual(run(['230'], fake), (0, ['PR #230: watching 3 checks at b025f27, 1 still running', 'PR #230 GREEN at b025f27']))
        self.assertEqual(len(fake.calls), 4)
        self.assertEqual(fake.lock_calls, [['api', 'repos/{owner}/{repo}/contents/.github/required-checks.txt?ref=main',
                                            '-H', 'Accept: application/vnd.github.raw']])  # once

    def test_a_check_left_out_is_named_by_now_and_by_the_timeout(self):
        self.assertEqual(run(['230', '--now'], FakeGh(self.LEFT_OUT)), (0, [
            'PR #230 STILL RUNNING at b025f27: 2 of 3 checks passed, none failed; waiting for discovery-stream (not listed by GitHub yet)']))
        code, lines = run(['230', '--timeout', '30'], FakeGh(self.LEFT_OUT))
        self.assertEqual((code, lines[-1]), (3, 'PR #230 TIMEOUT at b025f27: 1 of 3 checks still running after 30 s; '
                                                'not listed by GitHub: discovery-stream'))

    def test_a_failed_check_is_red_while_another_is_left_out(self):
        red = with_checks(self.LEFT_OUT, **{'a4-isolated': {'conclusion': 'FAILURE'}})
        for lock in (('a4-isolated', 'discovery-stream'), prwatch.GhError('HTTP 502')):
            code, lines = run(['230'], FakeGh(red, lock=lock))
            self.assertEqual((code, lines), (1, ['PR #230 RED at b025f27: a4-isolated']))

    # #939: the list in the repo says, not main's lock on GitHub: a key may not be allowed to read a lock (HTTP 403).
    def test_a_pr_to_another_base_is_judged_on_the_checks_listed(self):
        fake = FakeGh(dict(GREEN, baseRefName='retro-218'), lock=prwatch.GhError('gh: Not Found (HTTP 404)'))
        self.assertEqual(run(['230'], fake), (0, ['PR #230 GREEN at b025f27']))
        self.assertEqual(fake.lock_calls, [])  # GitHub tests only PRs to main

    def test_the_list_skips_blank_lines_and_comments(self):
        fake = FakeGh(self.LEFT_OUT, lock=('# what a PR must pass', '', 'a4-isolated', '  discovery-stream  ', 'retro'))
        self.assertEqual(run(['230', '--now'], fake), (0, ['PR #230 STILL RUNNING at b025f27: 2 of 4 checks passed, none failed; waiting for '
                                                            'discovery-stream (not listed by GitHub yet), retro (not listed by GitHub yet)']))

    def test_a_list_that_cannot_be_read_or_names_nothing_is_never_green(self):
        for lock, said in ((prwatch.GhError('gh: Bad gateway (HTTP 502)'), 'HTTP 502'), (prwatch.GhError('gh: Not Found (HTTP 404)'), 'HTTP 404'),
                           (('# none yet', ''), 'names no check')):
            with self.subTest(said=said):
                code, lines = run(['230'], FakeGh(GREEN, lock=lock))
                self.assertEqual(code, 2)
                self.assertIn(said, lines[0])

    # After each merge to main GitHub works out anew whether an open PR clashes, and says UNKNOWN until it has.
    UNKNOWN = dict(GREEN, mergeable='UNKNOWN')

    def test_not_green_until_github_knows_whether_it_clashes(self):
        for last, code in ((GREEN, 0), (dict(GREEN, mergeable='CONFLICTING'), 4)):
            got, lines = run(['230'], FakeGh(self.UNKNOWN, self.UNKNOWN, last))
            self.assertEqual(got, code, lines)
            self.assertEqual(lines[0], 'PR #230: 3 checks passed at b025f27, waiting for GitHub to say whether it clashes with main')
            self.assertEqual(len(lines), 2, lines)
        self.assertEqual(run(['230', '--now'], FakeGh(self.UNKNOWN)), (0, [
            'PR #230 STILL RUNNING at b025f27: 3 of 3 checks passed; GitHub has not said yet whether it clashes with main']))
        code, lines = run(['230', '--timeout', '30'], FakeGh(self.UNKNOWN))
        self.assertEqual((code, lines[-1]), (3, 'PR #230 TIMEOUT at b025f27: 3 of 3 checks passed, but GitHub did not say within 30 s whether it clashes with main'))

    def test_a_merged_pr_stays_unknown_and_is_judged_on_its_checks(self):  # as PR #686 answered, 2026-12-06
        self.assertEqual(run(['230'], FakeGh(dict(self.UNKNOWN, state='MERGED'))), (0, ['PR #230 GREEN at b025f27']))

    def test_a_draft_is_named_so(self):
        draft = dict(GREEN, isDraft=True)
        self.assertEqual(run(['230'], FakeGh(draft))[1], ['PR #230 GREEN at b025f27 (draft)'])

    def test_no_checks_yet_counts_as_running(self):
        none = dict(GREEN, statusCheckRollup=[])
        code, lines = run(['230'], FakeGh(none, GREEN))
        self.assertEqual(lines, ['PR #230: watching at b025f27, no check has started yet', 'PR #230 GREEN at b025f27'])

    def test_a_gh_failure_is_printed_and_exits_2_instead_of_waiting(self):
        code, lines = run(['230'], FakeGh(prwatch.GhError('unknown flag: --json')))
        self.assertEqual(code, 2)
        self.assertIn('unknown flag: --json', lines[0])

    def test_output_that_is_not_json_exits_2(self):
        self.assertEqual(run(['230'], FakeGh('not json'))[0], 2)

    def test_still_running_after_the_timeout_exits_3(self):
        code, lines = run(['230', '--interval', '10', '--timeout', '30'], FakeGh(RUNNING))
        self.assertEqual(code, 3)
        self.assertEqual(lines[-1], 'PR #230 TIMEOUT at b025f27: 1 of 3 checks still running after 30 s')

    def test_a_new_push_is_said_and_its_checks_are_waited_for(self):
        pushed = dict(RUNNING, headRefOid='c0ffee1' + GREEN['headRefOid'][7:])
        code, lines = run(['230'], FakeGh(RUNNING, pushed, dict(GREEN, headRefOid=pushed['headRefOid'])))
        self.assertEqual(code, 0)
        self.assertIn('PR #230: new push, now at c0ffee1; waiting for its checks again', lines)
        self.assertEqual(lines[-1], 'PR #230 GREEN at c0ffee1')

    def test_a_commit_status_counts_too(self):
        status = dict(GREEN, statusCheckRollup=GREEN['statusCheckRollup'] + [{'__typename': 'StatusContext', 'context': 'ext', 'state': 'PENDING'}])
        self.assertEqual(prwatch.verdict(status), ('running', 1, 4))
        status['statusCheckRollup'][-1]['state'] = 'ERROR'
        self.assertEqual(prwatch.verdict(status), ('red', ['ext'], 0))

    # #392: on 2026-12-01 8769132 was pushed to settings-ui-323 and `prwatch.py 343` run at once; GitHub still showed
    # the old head ae025e3, already green, and prwatch said GREEN for it. These answers replay that.
    PUSHED = 'c0ffee1' + GREEN['headRefOid'][7:]

    def test_with_sha_the_old_green_head_is_not_judged(self):
        fake = FakeGh(GREEN, GREEN, dict(RUNNING, headRefOid=self.PUSHED), dict(GREEN, headRefOid=self.PUSHED))
        code, lines = run(['230', '--sha', self.PUSHED], fake)
        self.assertEqual(code, 0)
        self.assertNotIn('PR #230 GREEN at b025f27', lines)
        self.assertEqual(lines[0], 'PR #230: head still at b025f27, waiting for c0ffee1 to arrive')
        self.assertEqual(lines[-1], 'PR #230 GREEN at c0ffee1')
        self.assertEqual(len(fake.calls), 4)

    def test_with_sha_a_short_sha_is_enough(self):
        code, lines = run(['230', '--sha', 'c0ffee1'], FakeGh(GREEN, dict(GREEN, headRefOid=self.PUSHED)))
        self.assertEqual((code, lines[-1]), (0, 'PR #230 GREEN at c0ffee1'))

    def test_with_sha_already_the_head_is_judged_at_once(self):
        code, lines = run(['230', '--sha', GREEN['headRefOid']], FakeGh(GREEN))
        self.assertEqual((code, lines), (0, ['PR #230 GREEN at b025f27']))

    def test_with_sha_that_never_arrives_times_out(self):
        code, lines = run(['230', '--sha', 'c0ffee1', '--interval', '10', '--timeout', '30'], FakeGh(GREEN))
        self.assertEqual(code, 3)
        self.assertEqual(lines[-1], 'PR #230 TIMEOUT at b025f27: c0ffee1 never became the head after 30 s')

    def test_without_sha_on_the_pr_branch_the_local_head_is_waited_for(self):
        fake = FakeGh(GREEN, dict(GREEN, headRefOid=self.PUSHED))
        code, lines = run(['230'], fake, git=git_on(GREEN['headRefName'], self.PUSHED))
        self.assertEqual((code, lines[-1]), (0, 'PR #230 GREEN at c0ffee1'))
        self.assertNotIn('PR #230 GREEN at b025f27', lines)

    def test_without_sha_on_another_branch_the_pr_head_is_judged(self):
        code, lines = run(['230'], FakeGh(GREEN), git=git_on('main', self.PUSHED))
        self.assertEqual((code, lines), (0, ['PR #230 GREEN at b025f27']))

    def test_without_sha_outside_git_the_pr_head_is_judged(self):
        def broken(args):
            raise prwatch.GitError('not a git repository')
        self.assertEqual(run(['230'], FakeGh(GREEN), git=broken), (0, ['PR #230 GREEN at b025f27']))

    def test_a_bad_argument_exits_2(self):
        for argv in ([], ['x'], ['230', '--interval'], ['230', '--sha'], ['230', '--sha', 'xyz']):
            self.assertEqual(run(argv, FakeGh(GREEN))[0], 2, argv)


class GateGh(FakeGh):
    """FakeGh with what HELD and BEHIND ask for too (#1182): whose PR it is, the files it changes (a path, or (old path, new
    path) for a moved one) and how many commits of main it does not hold."""

    def __init__(self, *files, who='Owner', fork=False, behind=0, **more):
        super().__init__(dict(GREEN, **more))
        self.files, self.who, self.fork, self.behind = files or ('docs/a.md',), who, fork, behind

    def __call__(self, args):
        if args == ['repo', 'view', '--json', 'owner']:
            return json.dumps({'owner': {'id': 'U_1', 'login': 'Owner'}})
        if args[-1] == 'author,isCrossRepository':
            return json.dumps({'author': self.who and {'is_bot': False, 'login': self.who}, 'isCrossRepository': self.fork})
        if args[0] == 'api' and '/compare/' in args[-1]:
            assert args[-1].endswith(f"/compare/main...{GREEN['headRefOid']}"), args
            return json.dumps({'behind_by': self.behind})
        if args[0] == 'api' and '/files' in args[-1]:
            return json.dumps([[{'filename': f} if isinstance(f, str) else {'previous_filename': f[0], 'filename': f[1]} for f in self.files]])
        if args[-1] == 'headRefOid,changedFiles':
            return json.dumps({'headRefOid': GREEN['headRefOid'], 'changedFiles': len(self.files)})
        return super().__call__(args)


def never(*args):
    raise AssertionError('only a look was asked for')


class GateTest(unittest.TestCase):
    """HELD and BEHIND (#1182, #1186): a PR that passed every check and that no agent may merge, or not yet, is never GREEN."""

    def assert_says(self, code, word, fake, *parts):
        for argv in (['230', '--watch'], ['230', '--now']):
            got, lines = run(argv, fake, land=never)
            self.assertEqual((got, len(lines)), (code, 1), lines)
            self.assertTrue(lines[0].startswith(f'PR #230 {word} at b025f27'), lines)
            for part in parts:
                self.assertIn(part, lines[0])

    def test_the_owners_own_up_to_date_pr_is_green(self):
        self.assert_says(0, 'GREEN', GateGh())
        self.assert_says(0, 'GREEN', GateGh(who='owner'))  # a login has no case

    def test_a_pr_of_another_account_or_from_a_fork_is_held(self):
        for more in (dict(who='someone'), dict(who=None), dict(fork=True), dict(fork=None)):
            with self.subTest(**more):
                self.assert_says(7, 'HELD', GateGh(**more), 'leave it alone and tell the owner')
        self.assert_says(7, 'HELD', GateGh('src/a.ts', who='someone'))  # not "needs a quick check first": nothing of it is played

    def test_an_approved_account_is_held_to_the_same_as_the_owner(self):
        self.assert_says(7, 'HELD', GateGh(who='an-agent'))
        with mock.patch.object(prwatch, 'APPROVED', ('An-Agent',)):
            self.assert_says(0, 'GREEN', GateGh(who='an-agent'))
            self.assert_says(7, 'HELD', GateGh(who='an-agent', fork=True))
            self.assert_says(7, 'HELD', GateGh('CLAUDE.md', who='an-agent'))

    def test_agents_account_pr_is_approved_and_still_held_on_fork_or_owners_click(self):
        self.assertIn('offbeatorphan-bot', prwatch.APPROVED)
        self.assertEqual(len(prwatch.APPROVED), 1)
        for login in ('offbeatorphan-bot', 'OffbeatOrphan-Bot'):
            with self.subTest(login=login):
                self.assert_says(0, 'GREEN', GateGh(who=login))
                self.assert_says(7, 'HELD', GateGh(who=login, fork=True))
                for path in ('.github/workflows/ci.yml', '.claude/settings.json', '.agents/hooks.json', '.githooks/pre-push', 'CLAUDE.md'):
                    self.assert_says(7, 'HELD', GateGh(path, who=login), "only the owner's own click")
        self.assert_says(7, 'HELD', GateGh(who='offbeatorphan-bot2'))
        self.assert_says(7, 'HELD', GateGh(who='app/offbeatorphan-bot'))
        self.assertFalse(prwatch.is_owners({'isCrossRepository': False, 'author': {'is_bot': True, 'login': 'offbeatorphan-bot'}}, 'Owner'))
        self.assertFalse(prwatch.is_owners({'isCrossRepository': False, 'author': {'__typename': 'Bot', 'login': 'offbeatorphan-bot'}}, 'Owner'))
        self.assertFalse(prwatch.is_owners({'isCrossRepository': False, 'author': {'login': 'offbeatorphan-bot[bot]'}}, 'Owner'))
        self.assertFalse(prwatch.approved_author(None))
        self.assertFalse(prwatch.approved_author({}))

    def test_the_workflows_and_the_agents_settings_and_instructions_wait_for_the_owners_click(self):
        for path in ('.github/workflows/ci.yml', '.claude/settings.json', '.agents/hooks.json', '.githooks/pre-push', 'CLAUDE.md', 'ui/CLAUDE.md', 'tools/.claude/a.json',
                     'tools/.claude', ('CLAUDE.md', 'docs/old.md')):  # a link named .claude; one moved away
            with self.subTest(path=path):
                self.assert_says(7, 'HELD', GateGh('docs/a.md', path), path if isinstance(path, str) else path[0], "only the owner's own click")
        self.assert_says(7, 'HELD', GateGh('CLAUDE.md', isDraft=True), '(draft)')
        for path in ('.github/required-checks.txt', 'docs/claude.md', 'docs/NOTCLAUDE.md', 'docs/my.claude/a.md'):
            with self.subTest(path=path):
                self.assert_says(0, 'GREEN', GateGh(path))

    def test_a_pr_tested_on_an_older_main_is_behind_before_it_is_held(self):
        self.assert_says(8, 'BEHIND', GateGh(behind=1), 'main has 1 commit ', 'python3 -I tools/brain/prwatch.py 230 ')
        self.assert_says(8, 'BEHIND', GateGh('CLAUDE.md', behind=2), 'main has 2 commits ')
        self.assert_says(0, 'GREEN', GateGh(behind=2, baseRefName='retro-218'))  # main's lock asks it of PRs to main only

    def test_what_else_stops_a_pr_is_said_as_before(self):
        self.assertEqual(run(['230', '--watch'], GateGh('CLAUDE.md', statusCheckRollup=RED['statusCheckRollup']), land=never)[0], 1)
        self.assertEqual(run(['230', '--watch'], GateGh('CLAUDE.md', mergeable='CONFLICTING'), land=never)[0], 4)
        with mock.patch.object(needscheck, 'covered', return_value=None):  # no check folder is read
            for more in ({}, {'behind': 1}):
                self.assertEqual(run(['230', '--watch'], GateGh('src/a.ts', 'CLAUDE.md', **more), land=never)[0], 5)
        self.assert_says(0, 'GREEN', GateGh('CLAUDE.md', who='someone', behind=1, state='MERGED'))  # nothing left to merge

    def test_no_quick_check_skips_only_the_quick_check_gate(self):
        """`--no-quick-check`, for a run the owner waived the quick check of: a PR that changes playing is GREEN with no quick check, and
        says so; RED, CONFLICT, BEHIND and HELD stand as before. Without the flag the quick check is still asked for."""
        with mock.patch.object(needscheck, 'covered', return_value=None):  # no check folder is read
            self.assertEqual(run(['230', '--watch'], GateGh('src/a.ts'), land=never)[0], 5)
        with mock.patch.object(needscheck, 'needs', side_effect=AssertionError('the quick check gate was asked')):
            for argv in (['230', '--watch', '--no-quick-check'], ['230', '--no-quick-check', '--now']):
                with self.subTest(argv):
                    code, lines = run(argv, GateGh('src/a.ts'), land=never)
                    self.assertEqual((code, len(lines)), (0, 1), lines)
                    self.assertEqual(lines[0], 'PR #230 GREEN at b025f27 (quick check skipped: --no-quick-check)')
            for fake, code, word in ((GateGh('src/a.ts', statusCheckRollup=RED['statusCheckRollup']), 1, 'RED'),
                                     (GateGh('src/a.ts', mergeable='CONFLICTING'), 4, 'CONFLICT'),
                                     (GateGh('src/a.ts', behind=1), 8, 'BEHIND'),
                                     (GateGh('src/a.ts', 'CLAUDE.md'), 7, 'HELD'),
                                     (GateGh('src/a.ts', who='someone'), 7, 'HELD')):
                with self.subTest(word, files=fake.files):
                    got, lines = run(['230', '--watch', '--no-quick-check'], fake, land=never)
                    self.assertEqual(got, code, lines)
                    self.assertTrue(lines[0].startswith(f'PR #230 {word} at b025f27'), lines)
            code, lines = run(['230', '--now', '--no-quick-check'], GateGh('src/a.ts', statusCheckRollup=RUNNING['statusCheckRollup']), land=never)
            self.assertTrue(lines[0].startswith('PR #230 STILL RUNNING'), lines)
        self.assertEqual(run(['--no-quick-check'], GateGh())[0], 2)
        with mock.patch.object(needscheck, 'needs', side_effect=AssertionError('the quick check gate was asked')):
            code, lines = run(['230', '--now', '--no-quick-check'], FakeGh(GREEN, private=True))
        self.assertEqual((code, lines), (0, ['PR #230 READY at b025f27: the repo is private, so GitHub runs no tests on its pull requests '
                                             '(quick check skipped: --no-quick-check)']))

    def test_what_cannot_be_read_is_never_green(self):
        for asked in ('owner', 'author,isCrossRepository', f"repos/{{owner}}/{{repo}}/compare/main...{GREEN['headRefOid']}"):
            fake = GateGh()

            def broken(args):
                if args[-1] == asked:
                    raise prwatch.GhError('HTTP 502')
                return fake(args)
            with self.subTest(asked=asked):
                code, lines = run(['230', '--watch'], broken, land=never)
                self.assertEqual(code, 2)
                self.assertIn('HTTP 502', lines[0])

    def test_the_command_itself_asks_for_both(self):
        """The command as an agent types it, with a stand-in `gh` first on PATH that answers as GateGh does."""
        here = os.path.dirname(os.path.abspath(__file__))
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, 'gh'), 'w') as f:
                f.write(f'#!{sys.executable}\nimport json, os, sys\nsys.path.insert(0, {here!r})\nimport test_prwatch\n'
                        "print(test_prwatch.GateGh(**json.loads(os.environ['GATE']))(sys.argv[1:]))\n")
            os.chmod(f.name, 0o755)
            for more, code, word in (({}, 0, 'GREEN'), ({'who': 'someone'}, 7, 'HELD'), ({'behind': 1}, 8, 'BEHIND')):
                env = {**os.environ, 'PATH': folder + os.pathsep + os.environ['PATH'], 'GATE': json.dumps(more)}
                with self.subTest(word=word):
                    r = subprocess.run([sys.executable, '-I', os.path.join(here, 'prwatch.py'), '230', '--now', '--sha', 'b025f27'],
                                       capture_output=True, text=True, timeout=60, cwd=folder, env=env)
                    self.assertEqual(r.returncode, code, r.stdout + r.stderr)
                    self.assertTrue(r.stdout.startswith(f'PR #230 {word} at b025f27'), r.stdout)


def workflow_checks(text):
    """The checks a workflow file makes for a pull request to main, by the name GitHub gives each job: its `name:` (a
    matrix's `${{ matrix.x }}` filled in from its `x: [...]` line), else its id; none when it does not run for one."""
    on = re.search(r'^on:\n((?:[ #].*\n|\n)*)', text, re.M)
    pr = on and re.search(r'^  pull_request:.*\n((?:    .*\n)*)', on[1], re.M)
    branches = pr and re.search(r'^    branches: \[([^\]]*)\]', pr[1], re.M)
    if not pr or branches and 'main' not in [b.strip() for b in branches[1].split(',')]:
        return []
    out = []
    for job in re.split(r'^(?=  [\w-]+:\n)', text[re.search(r'^jobs:\n', text, re.M).end():], flags=re.M):
        if not job.strip():
            continue
        named = re.search(r'^    name: (.+)$', job, re.M)
        names = [named[1].strip().strip("'\"") if named else re.match(r'  ([\w-]+):', job)[1]]
        for key in re.findall(r'\$\{\{ matrix\.(\w+) \}\}', names[0]):
            values = [v.strip() for v in re.search(rf'^ +{key}: \[([^\]]*)\]', job, re.M)[1].split(',')]
            names = [n.replace(f'${{{{ matrix.{key} }}}}', v) for n in names for v in values]
        out += names
    return out


class RequiredChecksTest(unittest.TestCase):
    """The list of the checks a PR to main must pass is what prwatch.py's GREEN goes by (#939): it
    names exactly the jobs the workflows run for such a PR, so a renamed or added job fails here, not every PR's wait."""
    GITHUB = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '.github')

    def test_the_list_names_every_check_a_pr_to_main_makes_and_no_other(self):
        def read(*path):
            with open(os.path.join(self.GITHUB, *path)) as f:
                return f.read()
        listed = prwatch.required(read('required-checks.txt'))
        made = [n for f in sorted(os.listdir(os.path.join(self.GITHUB, 'workflows'))) if f.endswith(('.yml', '.yaml'))
                for n in workflow_checks(read('workflows', f))]
        self.assertEqual(sorted(listed), sorted(made))
        self.assertEqual(len(set(listed)), len(listed))

    def test_the_workflow_reader_sees_what_github_would(self):
        ci = ("name: CI\non:\n  pull_request:\n    branches: [main]\n  push:\n    branches: [main]\n\njobs:\n"
              "  small:\n    name: Small tests\n    runs-on: x\n  bare-id:\n    runs-on: x\n"
              "  big:\n    name: 'Big (${{ matrix.lane }} of 2)'\n    strategy:\n      matrix:\n        lane: [1, 2]\n")
        self.assertEqual(workflow_checks(ci), ['Small tests', 'bare-id', 'Big (1 of 2)', 'Big (2 of 2)'])
        self.assertEqual(workflow_checks(ci.replace('[main]', '[release]')), [])
        self.assertEqual(workflow_checks(ci.replace('  pull_request:\n    branches: [main]\n', '')), [])
        self.assertEqual(workflow_checks(ci.replace('  pull_request:\n    branches: [main]\n', '  pull_request:\n')), workflow_checks(ci))


    def test_queue_lands_prs_strictly_in_order_and_stops_on_failure(self):
        landed = []

        def fake_land(pr, seen, again, run_gh, sleep, clock, repo, runs_root, quick_check=True):
            landed.append(pr)
            checks.append(quick_check)
            return 0 if pr != 231 else 1
        checks = []

        code, out = run(['--queue', '230', '231', '232'], GateGh(), land=fake_land)
        self.assertEqual(code, 1)
        self.assertEqual(landed, [230, 231])
        self.assertIn('Queue stopped at PR #231 (exit 1); remaining PRs held back: #232', out)

        landed.clear()
        code2, out2 = run(['--queue', '230', '232'], GateGh(), land=fake_land)
        self.assertEqual(code2, 0)
        self.assertEqual(landed, [230, 232])
        self.assertIn('Queue finished: all 2 PR(s) landed (#230, #232).', out2)
        self.assertEqual(checks, [True] * 4)

    def test_queue_passes_no_quick_check_to_every_pr(self):
        got = []

        def fake_land(pr, seen, again, run_gh, sleep, clock, repo, runs_root, quick_check=True):
            got.append((pr, seen[0], quick_check))
            return 0
        with mock.patch.object(needscheck, 'needs', side_effect=AssertionError('the quick check gate was asked')):
            code, out = run(['--queue', '230', '--no-quick-check', '231'], GateGh('src/a.ts'), land=fake_land)
        self.assertEqual((code, got), (0, [(230, 0, False), (231, 0, False)]), out)


class FailLogGh(FakeGh):
    """Stand-in `gh` for `--fail-log` tests. Mirrors `gh 2.106.0` (observed 2026-12-22 on `gh api .../actions/jobs/<id>/logs`):
    when a job log contains terminal escape sequences, `gh api` exits 1 unless `--allow-escape-sequences` is passed."""

    def __init__(self, answer, logs=None, who='Owner', fork=False, **more):
        super().__init__(answer, **more)
        self.logs = dict(logs or {})
        self.who, self.fork = who, fork
        self.log_calls = []

    def __call__(self, args):
        if args == ['repo', 'view', '--json', 'owner']:
            return json.dumps({'owner': {'id': 'U_1', 'login': 'Owner'}})
        if args[-1] == 'author,isCrossRepository':
            return json.dumps({'author': self.who and {'is_bot': False, 'login': self.who}, 'isCrossRepository': self.fork})
        if args[:1] == ['api'] and any('/actions/jobs/' in a and a.endswith('/logs') for a in args):
            self.log_calls.append(list(args))
            endpoint = next(a for a in args if '/actions/jobs/' in a)
            jid = re.search(r'/actions/jobs/(\d+)/logs$', endpoint)[1]
            got = self.logs.get(jid)
            if isinstance(got, Exception):
                raise got
            if got is None:
                raise prwatch.GhError('gh: Not Found (HTTP 404)')
            if '\x1b' in got and '--allow-escape-sequences' not in args:
                raise prwatch.GhError('the response contains terminal escape sequences; pass --allow-escape-sequences to output it anyway')
            return got
        return super().__call__(args)


class FailLogTest(unittest.TestCase):
    JOB_DISCOVERY = '137905557840'  # discovery-stream's job id in fixtures/2026-11-23-prwatch/pr-230-green.json
    JOB_A4 = '137905557969'  # a4-isolated's job id in the same fixture

    def test_fail_log_strips_ansi_and_tails_failed_jobs_while_siblings_still_run(self):
        failed_early = with_checks(RED, **{'a4-isolated': {'status': 'IN_PROGRESS', 'conclusion': ''}})
        raw = '\ufeff' + '\r\n'.join(
            f'2026-12-22T06:26:{i:02d}Z \x1b[31;1mline {i}\x1b[0m \x1b]8;;https://example.com\x07link\x1b]8;;\x07'
            for i in range(1, 121)
        ) + '\r\n'
        fake = FailLogGh(failed_early, logs={self.JOB_DISCOVERY: raw})
        slept = []
        code, lines = run(['230', '--fail-log'], fake, slept=slept, land=never)
        self.assertEqual((code, slept), (0, []), lines)
        self.assertEqual(lines[0], 'PR #230 at b025f27: 1 failed check(s) (1 still running)')
        self.assertIn('discovery-stream', lines[1])
        self.assertIn(self.JOB_DISCOVERY, lines[1])
        body = lines[2:]
        self.assertEqual(len(body), 80)
        self.assertTrue(body[0].endswith('line 41 link'), body[0])
        self.assertTrue(body[-1].endswith('line 120 link'), body[-1])
        self.assertFalse(any('\x1b' in ln or '\ufeff' in ln or '\r' in ln for ln in lines))
        self.assertEqual(fake.log_calls, [['api', f'repos/{{owner}}/{{repo}}/actions/jobs/{self.JOB_DISCOVERY}/logs', '--allow-escape-sequences']])

        code5, lines5 = run(['--fail-log', '230', '--lines', '5'], FailLogGh(failed_early, logs={self.JOB_DISCOVERY: raw}), land=never)
        self.assertEqual(code5, 0)
        self.assertEqual(len(lines5[2:]), 5)
        self.assertTrue(lines5[2].endswith('line 116 link'), lines5[2])
        self.assertTrue(lines5[-1].endswith('line 120 link'), lines5[-1])

    def test_fail_log_handles_multiple_failed_jobs_non_actions_and_unavailable_logs(self):
        mixed = with_checks(RED, **{'a4-isolated': {'conclusion': 'FAILURE'}})
        mixed['statusCheckRollup'].append({
            '__typename': 'CheckRun',
            'name': 'external-lint',
            'status': 'COMPLETED',
            'conclusion': 'FAILURE',
            'detailsUrl': 'https://ci.example.com/builds/999',
        })
        mixed['statusCheckRollup'].append({
            '__typename': 'StatusContext',
            'context': 'legacy-status',
            'state': 'ERROR',
            'targetUrl': 'https://status.example.com/1',
        })
        fake = FailLogGh(mixed, logs={
            self.JOB_A4: prwatch.GhError('gh: Gone (HTTP 410)'),
            self.JOB_DISCOVERY: '\x1b[31mAssertionError: boom\x1b[0m\n',
        })
        code, lines = run(['230', '--fail-log'], fake, land=never)
        joined = '\n'.join(lines)
        self.assertEqual(code, 0, joined)
        self.assertIn('PR #230 at b025f27: 4 failed check(s)', lines[0])
        self.assertIn('a4-isolated', joined)
        self.assertIn('logs unavailable: gh: Gone (HTTP 410)', joined)
        self.assertIn('discovery-stream', joined)
        self.assertIn('AssertionError: boom', joined)
        self.assertIn('external-lint', joined)
        self.assertIn('no GitHub Actions job ID', joined)
        self.assertIn('https://ci.example.com/builds/999', joined)
        self.assertIn('legacy-status', joined)
        self.assertIn('https://status.example.com/1', joined)

    def test_fail_log_with_no_failed_jobs_exits_0_cleanly(self):
        for answer, expected in (
            (GREEN, 'PR #230 at b025f27: no failed checks'),
            (RUNNING, 'PR #230 at b025f27: no failed checks (1 still running)'),
        ):
            fake = FailLogGh(answer)
            code, lines = run(['230', '--fail-log'], fake, land=never)
            self.assertEqual((code, lines, fake.log_calls), (0, [expected], []))

    def test_fail_log_respects_sha_and_error_cases(self):
        fake = FailLogGh(RED, logs={self.JOB_DISCOVERY: 'boom\n'})
        code, lines = run(['230', '--fail-log', '--sha', 'c0ffee1'], fake, land=never)
        self.assertEqual((code, fake.log_calls), (0, []))
        self.assertTrue(lines[0].startswith('PR #230 NOT JUDGED: GitHub has b025f27, not c0ffee1'), lines)

        code_ok, lines_ok = run(['230', '--fail-log', '--sha', 'b025f27'], fake, land=never)
        self.assertEqual(code_ok, 0)
        self.assertIn('boom', '\n'.join(lines_ok))

        code_unr, lines_unr = run(['230', '--fail-log'], FailLogGh(RED, refused=True), land=never)
        self.assertEqual(code_unr, 6)
        self.assertIn('CANNOT TELL', lines_unr[0])

        code_err, lines_err = run(['230', '--fail-log'], FailLogGh(prwatch.GhError('HTTP 502')), land=never)
        self.assertEqual(code_err, 2)
        self.assertIn('HTTP 502', lines_err[0])

        for bad in (['230', '--fail-log', '--lines', '0'], ['230', '--fail-log', '--lines', '-3'],
                    ['230', '--fail-log', '--lines', 'abc'], ['230', '--fail-log', '--lines'],
                    ['--fail-log']):
            self.assertEqual(run(bad, FailLogGh(RED))[0], 2, bad)

    def test_fail_log_refuses_untrusted_pr_without_fetching_logs(self):
        for more in (dict(who='stranger'), dict(who=None), dict(fork=True)):
            with self.subTest(**more):
                fake = FailLogGh(RED, logs={self.JOB_DISCOVERY: 'secret-or-prompt-injection\n'}, **more)
                code, lines = run(['230', '--fail-log'], fake, land=never)
                self.assertEqual((code, fake.log_calls), (7, []), lines)
                self.assertTrue(lines[0].startswith('PR #230 HELD at b025f27:'), lines)

    def test_gh_replaces_invalid_utf8_bytes_instead_of_crashing(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, 'gh'), 'w') as f:
                f.write(f'#!{sys.executable}\nimport sys\nsys.stdout.buffer.write(b"ok \\xff\\xfe end\\n")\n')
            os.chmod(f.name, 0o755)
            with mock.patch.dict(os.environ, {'PATH': folder + os.pathsep + os.environ['PATH']}):
                got = prwatch.gh(['api', 'repos/o/r/actions/jobs/1/logs'])
        self.assertEqual(got, 'ok \ufffd\ufffd end\n')

    def test_fail_log_cli_subprocess_reaches_caller(self):
        here = os.path.dirname(os.path.abspath(__file__))
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, 'gh'), 'w') as f:
                f.write(
                    f'#!{sys.executable}\nimport os, sys\nsys.path.insert(0, {here!r})\nimport test_prwatch\n'
                    "fake = test_prwatch.FailLogGh(test_prwatch.RED, logs={test_prwatch.FailLogTest.JOB_DISCOVERY: "
                    "'line 1\\n\\x1b[31mline 2\\x1b[0m\\nline 3\\n'})\n"
                    "print(fake(sys.argv[1:]), end='')\n"
                )
            os.chmod(f.name, 0o755)
            env = {**os.environ, 'PATH': folder + os.pathsep + os.environ['PATH']}
            r = subprocess.run([sys.executable, '-I', os.path.join(here, 'prwatch.py'), '230', '--fail-log', '--lines', '2'],
                               capture_output=True, text=True, timeout=60, cwd=folder, env=env)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn('discovery-stream', r.stdout)
            self.assertNotIn('line 1', r.stdout)
            self.assertIn('line 2', r.stdout)
            self.assertIn('line 3', r.stdout)
            self.assertNotIn('\x1b', r.stdout)


class OtherRepoGh:
    """Stand-in `gh` for watching a PR of another repo (#1280). Read on gh 2.106.0 (2026-12-22): `gh pr view --help`,
    `gh repo view --help`, `gh api --help`, and read-only `gh api repos/.../branches/main`. Mirrors `gh` with `--repo <owner/repo>`,
    `gh repo view <owner/repo> --json isPrivate`, and `gh api repos/<owner>/<repo>/branches/main` (readable
    without admin rights). Refuses any call targeting the local repo, `.github/required-checks.txt`, `/files`,
    `/compare/`, or any write command."""

    def __init__(self, repo, *answers, contexts=tuple(c['name'] for c in GREEN['statusCheckRollup']),
                 branch_response=None, private=False, refused=False, logs=None, who='Owner', fork=False):
        self.repo, self.answers = repo, list(answers)
        self.contexts, self.branch_response = contexts, branch_response
        self.private, self.refused = private, refused
        self.logs, self.who, self.fork = dict(logs or {}), who, fork
        self.calls, self.branch_calls, self.log_calls = [], [], []

    def __call__(self, args):
        if args == ['repo', 'view', self.repo, '--json', 'isPrivate']:
            if isinstance(self.private, Exception):
                raise self.private
            return json.dumps({'isPrivate': self.private})
        if args == ['repo', 'view', self.repo, '--json', 'owner']:
            return json.dumps({'owner': {'id': 'U_1', 'login': 'Owner'}})
        if args == ['api', f'repos/{self.repo}/branches/main']:
            self.branch_calls.append(list(args))
            if isinstance(self.branch_response, Exception):
                raise self.branch_response
            if self.branch_response is not None:
                return self.branch_response if isinstance(self.branch_response, str) else json.dumps(self.branch_response)
            return json.dumps({
                'name': 'main',
                'protection': {
                    'enabled': True,
                    'required_status_checks': {
                        'enforcement_level': 'everyone',
                        'contexts': list(self.contexts),
                        'checks': [{'context': c, 'app_id': 15368} for c in self.contexts],
                    },
                },
            })
        if args[:1] == ['api'] and any(f'repos/{self.repo}/actions/jobs/' in a and a.endswith('/logs') for a in args):
            self.log_calls.append(list(args))
            endpoint = next(a for a in args if '/actions/jobs/' in a)
            jid = re.search(r'/actions/jobs/(\d+)/logs$', endpoint)[1]
            got = self.logs.get(jid)
            if isinstance(got, Exception):
                raise got
            if got is None:
                raise prwatch.GhError('gh: Not Found (HTTP 404)')
            if '\x1b' in got and '--allow-escape-sequences' not in args:
                raise prwatch.GhError('the response contains terminal escape sequences; pass --allow-escape-sequences to output it anyway')
            return got
        if args[:2] == ['pr', 'view'] and '--repo' in args:
            i = args.index('--repo')
            assert args[i + 1] == self.repo, args
            if args[-1] == 'author,isCrossRepository':
                return json.dumps({'author': self.who and {'is_bot': False, 'login': self.who}, 'isCrossRepository': self.fork})
            self.calls.append(list(args))
            if self.refused and 'statusCheckRollup' in args[-1].split(','):
                raise prwatch.GhError(REFUSED)
            a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
            if isinstance(a, Exception):
                raise a
            if self.refused and isinstance(a, dict):
                a = {k: v for k, v in a.items() if k in args[-1].split(',')}
            return a if isinstance(a, str) else json.dumps(a)
        raise AssertionError(f'unexpected gh call for {self.repo}: {args!r}')


class OtherRepoTest(unittest.TestCase):
    PUBLIC = 'OffbeatOrphan/Codename-Kaiju'

    def test_watches_and_looks_at_another_repo_read_only_without_landing_or_local_head(self):
        """With `--repo` / `-R`, plain `<pr>`, `--watch`, and `--now` all read the other repo's PR and branch
        protection, never call `land`, never consult `needscheck`, and never use the local checkout's git HEAD."""
        for flag in ('--repo', '-R'):
            for argv in (['230', flag, self.PUBLIC], ['230', '--watch', flag, self.PUBLIC],
                         ['230', '--now', flag, self.PUBLIC], [f'{flag}={self.PUBLIC}', '230', '--now']):
                with self.subTest(argv=argv):
                    fake = OtherRepoGh(self.PUBLIC, GREEN)
                    with mock.patch.object(needscheck, 'needs', side_effect=AssertionError('needscheck was called')):
                        code, lines = run(argv, fake, git=git_on(GREEN['headRefName'], 'c0ffee1' + '0' * 33), land=never)
                    self.assertEqual((code, lines), (0, ['PR #230 GREEN at b025f27']))
                    self.assertEqual(fake.branch_calls, [['api', f'repos/{self.PUBLIC}/branches/main']])

    def test_refuses_queue_waiting_and_malformed_repo_without_calling_gh_or_land(self):
        """With another repo named, `--queue` and `--waiting` are refused (exit 2) regardless of flag position,
        and malformed/duplicate `--repo` values exit 2 without touching GitHub or landing."""
        def boom(args):
            raise AssertionError(f'gh should not be called: {args!r}')
        bad_argvs = (
            ['--queue', '230', '--repo', self.PUBLIC],
            ['--repo', self.PUBLIC, '--queue', '230'],
            ['--queue', '230', '231', '-R', self.PUBLIC],
            ['--queue', '--repo=' + self.PUBLIC, '230', '--no-quick-check'],
            ['--waiting', '--repo', self.PUBLIC],
            ['--repo', self.PUBLIC, '--waiting'],
            ['230', '--repo'],
            ['230', '-R'],
            ['230', '--repo='],
            ['230', '--repo', 'no-slash'],
            ['230', '--repo', 'a/b/c'],
            ['230', '--repo', '../evil'],
            ['230', '--repo', 'owner/..'],
            ['230', '--repo', self.PUBLIC, '-R', self.PUBLIC],
        )
        for argv in bad_argvs:
            with self.subTest(argv=argv):
                self.assertEqual(run(argv, boom, land=never)[0], 2)

    def test_no_quick_check_with_another_repo_still_never_acts_or_prints_skipped(self):
        fake = OtherRepoGh(self.PUBLIC, GREEN)
        with mock.patch.object(needscheck, 'needs', side_effect=AssertionError('needscheck was called')):
            code, lines = run(['230', '--repo', self.PUBLIC, '--no-quick-check'], fake, land=never)
        self.assertEqual((code, lines), (0, ['PR #230 GREEN at b025f27']))

    def test_required_check_not_listed_yet_counts_as_running_until_it_passes(self):
        """Checks required by the other repo's `main` branch protection that GitHub has not listed yet count as running."""
        missing_one = dict(GREEN, statusCheckRollup=[c for c in GREEN['statusCheckRollup'] if c['name'] != 'discovery-stream'])
        expected = tuple(c['name'] for c in GREEN['statusCheckRollup'])
        code, lines = run(['230', '--repo', self.PUBLIC, '--now'], OtherRepoGh(self.PUBLIC, missing_one, contexts=expected), land=never)
        self.assertEqual((code, lines), (0, [
            'PR #230 STILL RUNNING at b025f27: 2 of 3 checks passed, none failed; waiting for discovery-stream (not listed by GitHub yet)']))

        fake = OtherRepoGh(self.PUBLIC, missing_one, missing_one, GREEN, contexts=expected)
        code, lines = run(['230', '--repo', self.PUBLIC], fake, land=never)
        self.assertEqual((code, lines), (0, ['PR #230: watching 3 checks at b025f27, 1 still running', 'PR #230 GREEN at b025f27']))
        self.assertEqual(len(fake.calls), 3)
        self.assertEqual(len(fake.branch_calls), 1)  # protection read once

        code, lines = run(['230', '--repo', self.PUBLIC, '--timeout', '30'],
                          OtherRepoGh(self.PUBLIC, missing_one, contexts=expected), land=never)
        self.assertEqual((code, lines[-1]), (3, 'PR #230 TIMEOUT at b025f27: 1 of 3 checks still running after 30 s; '
                                                'not listed by GitHub: discovery-stream'))

    def test_failed_check_on_another_repo_is_told_at_once_by_name(self):
        failed_early = with_checks(RED, **{'a4-isolated': {'status': 'IN_PROGRESS', 'conclusion': ''}})
        fake = OtherRepoGh(self.PUBLIC, failed_early, GREEN, branch_response=prwatch.GhError('HTTP 502'))
        code, lines = run(['230', '--repo', self.PUBLIC], fake, land=never)
        self.assertEqual((code, lines), (1, ['PR #230 RED at b025f27: discovery-stream (1 check still running)']))
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(fake.branch_calls, [])

    def test_unreadable_or_empty_branch_protection_is_never_green(self):
        bad_responses = (
            (prwatch.GhError('gh: Bad Gateway (HTTP 502)'), 'HTTP 502'),
            (prwatch.GhError('gh: Not Found (HTTP 404)'), 'HTTP 404'),
            ('not json', ''),
            ({'name': 'main', 'protection': {'enabled': False}}, 'no protection enabled'),
            ({'name': 'main', 'protection': {'enabled': True}}, 'no required_status_checks'),
            ({'name': 'main', 'protection': {'enabled': True, 'required_status_checks': {'contexts': [], 'checks': []}}}, 'names no required check'),
        )
        for resp, expected_msg in bad_responses:
            with self.subTest(resp=resp):
                code, lines = run(['230', '--repo', self.PUBLIC, '--now'], OtherRepoGh(self.PUBLIC, GREEN, branch_response=resp), land=never)
                self.assertEqual(code, 2, lines)
                if expected_msg:
                    self.assertIn(expected_msg, lines[0])

    def test_checks_fallback_and_non_main_base_and_sha_and_fail_log_on_another_repo(self):
        # When `contexts` is absent/empty, falls back to `required_status_checks.checks[].context`.
        checks_only = {
            'name': 'main',
            'protection': {
                'enabled': True,
                'required_status_checks': {
                    'contexts': [],
                    'checks': [{'context': c['name'], 'app_id': 15368} for c in GREEN['statusCheckRollup']],
                },
            },
        }
        self.assertEqual(run(['230', '--repo', self.PUBLIC, '--now'],
                             OtherRepoGh(self.PUBLIC, GREEN, branch_response=checks_only), land=never),
                         (0, ['PR #230 GREEN at b025f27']))

        # Non-main base does not read main's protection.
        fake_dev = OtherRepoGh(self.PUBLIC, dict(GREEN, baseRefName='dev'), branch_response=prwatch.GhError('HTTP 404'))
        self.assertEqual(run(['230', '--repo', self.PUBLIC, '--now'], fake_dev, land=never), (0, ['PR #230 GREEN at b025f27']))
        self.assertEqual(fake_dev.branch_calls, [])

        # Explicit --sha is still honored.
        pushed = 'c0ffee1' + GREEN['headRefOid'][7:]
        code, lines = run(['230', '--repo', self.PUBLIC, '--sha', 'c0ffee1'],
                          OtherRepoGh(self.PUBLIC, GREEN, dict(GREEN, headRefOid=pushed)), land=never)
        self.assertEqual((code, lines[-1]), (0, 'PR #230 GREEN at c0ffee1'))

        # --fail-log works read-only on another repo.
        jid = FailLogTest.JOB_DISCOVERY
        fake_log = OtherRepoGh(self.PUBLIC, RED, logs={jid: 'line 1\n\x1b[31mline 2\x1b[0m\n'})
        code, lines = run(['230', '--repo', self.PUBLIC, '--fail-log', '--lines', '2'], fake_log, land=never)
        self.assertEqual(code, 0, lines)
        self.assertIn('line 2', '\n'.join(lines))
        self.assertEqual(fake_log.log_calls, [['api', f'repos/{self.PUBLIC}/actions/jobs/{jid}/logs', '--allow-escape-sequences']])

    def test_cli_subprocess_reaches_caller_and_never_acts_on_another_repo(self):
        """End-to-end CLI invocation (`prwatch.py` as `__main__`, with `landing.land` wired in) against a stand-in `gh`:
        plain `<pr> --repo`, `--now --repo`, RED, missing required check, and refused `--queue --repo`."""
        here = os.path.dirname(os.path.abspath(__file__))
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, 'gh'), 'w') as f:
                f.write(
                    f'#!{sys.executable}\nimport json, os, sys\nsys.path.insert(0, {here!r})\nimport test_prwatch\n'
                    "cfg = json.loads(os.environ['OTHER_REPO_CFG'])\n"
                    "fake = test_prwatch.OtherRepoGh(cfg['repo'], cfg['answer'], contexts=cfg['contexts'])\n"
                    "print(fake(sys.argv[1:]))\n"
                )
            os.chmod(f.name, 0o755)
            all_names = [c['name'] for c in GREEN['statusCheckRollup']]
            missing_one = dict(GREEN, statusCheckRollup=[c for c in GREEN['statusCheckRollup'] if c['name'] != 'discovery-stream'])
            cases = (
                (['230', '--repo', self.PUBLIC], GREEN, 0, 'PR #230 GREEN at b025f27'),
                (['230', '--repo', self.PUBLIC, '--now'], missing_one, 0,
                 'PR #230 STILL RUNNING at b025f27: 2 of 3 checks passed, none failed; waiting for discovery-stream (not listed by GitHub yet)'),
                (['230', '--repo', self.PUBLIC], RED, 1, 'PR #230 RED at b025f27: discovery-stream'),
                (['--queue', '230', '--repo', self.PUBLIC], GREEN, 2, ''),
            )
            for argv, answer, want_code, want_line in cases:
                with self.subTest(argv=argv):
                    env = {**os.environ, 'PATH': folder + os.pathsep + os.environ['PATH'],
                           'OTHER_REPO_CFG': json.dumps({'repo': self.PUBLIC, 'answer': answer, 'contexts': all_names})}
                    r = subprocess.run([sys.executable, '-I', os.path.join(here, 'prwatch.py'), *argv],
                                       capture_output=True, text=True, timeout=60, cwd=folder, env=env)
                    self.assertEqual(r.returncode, want_code, r.stdout + r.stderr)
                    if want_line:
                        self.assertEqual(r.stdout.strip(), want_line)
                    else:
                        self.assertIn('read-only', r.stderr)


if __name__ == '__main__':
    unittest.main()
