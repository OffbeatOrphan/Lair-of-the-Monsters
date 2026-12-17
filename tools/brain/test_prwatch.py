"""Tests for prwatch.py (wait for a PR's CI, say once whether it is ready to merge). gh is faked; no network."""
import contextlib
import copy
import io
import json
import os
import re
import tempfile
import unittest
import unittest.mock

import prwatch
from brain_state import switch_off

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


def run(argv, fake, slept=None, git=no_git):
    """main's exit code and lines; `slept`, when given, gets each wait main asks for."""
    out, t = io.StringIO(), [0.0]

    def sleep(s):
        t[0] += s
        if slept is not None:
            slept.append(s)
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = prwatch.main(argv, run_gh=fake, sleep=sleep, clock=lambda: t[0], run_git=git)
    return code, out.getvalue().splitlines()


class PrWatchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        switch_off(tmp.name)  # with Power Test on, a change asks for its list too: test_powertest.py
        home = unittest.mock.patch.dict(os.environ, HOME=tmp.name)
        home.start()
        self.addCleanup(home.stop)

    def test_green_says_ready_at_once_and_exits_0(self):
        code, lines = run(['230'], FakeGh(GREEN))
        self.assertEqual((code, lines), (0, ['PR #230 GREEN at b025f27']))

    # #757: in a private repo the workflows start by hand only, and GitHub keeps its free lock for public ones.
    def test_a_private_repos_pr_waits_for_no_tests_and_is_ready_for_kf_merge(self):
        none = dict(GREEN, statusCheckRollup=[])
        no_lock = prwatch.GhError('Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)')
        for answer in (none, GREEN):  # GREEN: a run started by hand passed
            for argv in (['230'], ['230', '--now']):
                slept = []
                self.assertEqual(run(argv, FakeGh(answer, lock=no_lock, private=True), slept), (0, [
                    'PR #230 READY at b025f27: the repo is private, so kf-merge runs its tests and merges it (tools/brain/kf-merge 230)']))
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
        for private, then in ((False, ''), (True, '; kf-merge runs its tests before it merges it (tools/brain/kf-merge 230)')):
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

    # #939: main has no lock on GitHub, and the agents' key may not read one anyway (HTTP 403): the list in the repo says.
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


def workflow_checks(text):
    """The checks a workflow file makes for a pull request to main, by the name GitHub gives each job: its `name:` (a
    matrix's `${{ matrix.x }}` filled in from its `x: [...]` line), else its id; none when it does not run for one."""
    on = re.search(r'^on:\n((?:[ #].*\n|\n)*)', text, re.M)
    pr = on and re.search(r'^  pull_request:.*\n((?:    .*\n)*)', on[1], re.M)
    branches = pr and re.search(r'^    branches: \[([^\]]*)\]', pr[1], re.M)
    if not pr or branches and 'main' not in [b.strip() for b in branches[1].split(',')] or re.search(r'^    paths:', pr[1], re.M):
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
    """The list of the checks a PR to main must pass is the only gate before a merge while main has no lock (#939): it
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
        self.assertEqual(workflow_checks(ci.replace('    branches: [main]\n', '    branches: [main]\n    paths: [distributor/**]\n')), [])


if __name__ == '__main__':
    unittest.main()
