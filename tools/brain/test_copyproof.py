"""copyproof.py (#1282): the workflow that proves a clean copy runs what the copy's own workflows run on a pull request, and a copy
counts as proven only when GitHub says that every part passed on exactly its files."""
import json
import os
import re
import subprocess
import sys
import unittest

import cleancopy
import copyproof
import prwatch
from test_cleancopy import CopyCase, LairCase
from test_freshfolder import clone_of_this_repo, git
from test_prwatch import workflow_checks

TREE, OTHER = 'a' * 40, 'b' * 40
WORKFLOWS = os.path.join(cleancopy.REPO, '.github', 'workflows')


class MakeTest(CopyCase):
    """The command the workflow makes the copy with."""

    def command(self, *args):
        return subprocess.run([sys.executable, '-I', copyproof.__file__, 'make', self.app, *args], capture_output=True, text=True)

    def test_the_copy_is_made_in_an_empty_folder_and_its_tree_is_all_that_is_printed(self):
        os.makedirs(self.app)  # as GitHub's own work folder is there, empty
        r = self.command()
        self.assertEqual((r.returncode, r.stdout), (0, self.git('rev-parse', 'HEAD^{tree}') + '\n'), r.stderr)
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assertIn('package.json', os.listdir(self.app))
        self.assertNotIn('tools', os.listdir(self.app))

    def test_a_copy_with_another_tree_than_the_one_being_proven_stops(self):
        r = self.command('--tree', OTHER)
        self.assertEqual((r.returncode, r.stdout), (2, ''))
        self.assertIn(OTHER, r.stderr)

    def test_a_folder_that_holds_something_is_left_alone(self):
        os.makedirs(os.path.join(self.app, 'mine'))
        r = self.command()
        self.assertEqual((r.returncode, os.listdir(self.app)), (2, ['mine']), r.stderr)


class VersionsBranchTest(CopyCase):
    def test_the_proof_is_made_on_a_versions_branch_where_the_copy_to_send_is_refused(self):
        """A Version's branch differs from GitHub's main by its notes in release/ (#1275): the workflow makes the copy there all the
        same, and answers can be asked for there; the command that makes the copy to send still refuses that folder."""
        lair = os.path.join(self.top, 'lair')
        clone_of_this_repo(lair)
        with open(os.path.join(lair, 'release', 'notes', '9.9.9.md'), 'w') as f:
            f.write('New.\n')
        git(lair, 'add', '-A')
        git(lair, 'commit', '-q', '-m', 'notes')

        def command(tool, *args):
            return subprocess.run([sys.executable, '-I', os.path.join(lair, 'tools', 'brain', tool), *args], capture_output=True, text=True)
        r = command('cleancopy.py', '9.9.9', '--folder', self.app)
        self.assertEqual((r.returncode, os.path.exists(self.app)), (2, False), r.stderr)
        self.assertIn("not the ones on GitHub's main: release/notes/9.9.9.md", r.stderr)
        r = command('copyproof.py', 'make', self.app)
        self.assertEqual((r.returncode, r.stdout), (0, self.git('rev-parse', 'HEAD^{tree}') + '\n'), r.stderr)
        self.assertIn('release/notes/9.9.9.md', self.git('ls-files').splitlines())


class TreeTest(LairCase):
    def commit(self, text):
        os.makedirs(os.path.join(self.lair, 'src'), exist_ok=True)
        os.makedirs(os.path.join(self.lair, 'docs'), exist_ok=True)
        for name, words in (('src/a', text), ('docs/ours', os.urandom(4).hex())):
            with open(os.path.join(self.lair, name), 'w') as f:
                f.write(words)
        self.in_lair('add', '-A')
        self.in_lair('commit', '-q', '-m', 'x')

    def test_the_same_files_give_the_same_tree_at_another_time_and_on_another_parent(self):
        def made(version):
            commit = cleancopy.make(version, folder=self.app, repo=self.lair)
            return commit, self.git('rev-parse', f'{commit}^{{tree}}')
        self.commit('one')
        first, tree = made('0.2.0')
        self.git('update-ref', 'refs/remotes/origin/main', 'main')  # as after a push
        self.commit('two')
        self.assertNotEqual(made('0.2.1')[1], tree)
        self.commit('one')  # the Lair's own notes differ, the app does not
        again, same = made('0.2.2')
        self.assertEqual((same, self.git('rev-parse', f'{again}^')), (tree, first))
        self.assertNotEqual(again, first)


def job(name, conclusion='success', status='completed'):
    return {'name': name, 'status': status, 'conclusion': conclusion}


def proof_run(n, tree=TREE, conclusion='success', status='completed', jobs=None, **more):
    """One run as GitHub's REST API answers it (the fields read here), with its jobs."""
    if jobs is None:
        ended = conclusion if status == 'completed' else None
        jobs = [job('Make the copy'), job(f'The copy is {tree}'), job('Copy: A4 test', ended, status)]
        jobs += [job(f'Proven copy {tree}', ended)] if status == 'completed' else []
    return {'id': n, 'event': 'push', 'status': status, 'conclusion': conclusion if status == 'completed' else None, 'head_sha': f'{n:040x}',
            'run_started_at': f'2026-12-22T{n:02}:00:00Z', 'html_url': f'https://github.com/x/runs/{n}',
            'head_repository': {'full_name': copyproof.LAIR}, 'jobs': jobs, **more}


BASE = 'c' * 40  # where the run's branch left main


def of_main(commit, tools='1' * 40, workflow='2' * 40):
    """What GitHub's REST API says of the tools and the workflow of a run's commit, and of where its branch left main. Read of the
    real one on 2026-12-22: `compare/main...<commit>` has `merge_base_commit`; `contents` lists a folder, each entry with its Git
    `sha`, a folder's too."""
    lair = f'repos/{copyproof.LAIR}'
    out = {f'{lair}/compare/main...{commit}?per_page=1': {'status': 'diverged', 'merge_base_commit': {'sha': BASE}}}
    for at, t, w in ((BASE, '1' * 40, '2' * 40), (commit, tools, workflow)):
        out[f'{lair}/contents?ref={at}'] = [{'name': 'src', 'sha': at}, *([{'name': 'tools', 'sha': t}] if t else [])]
        out[f'{lair}/contents/.github/workflows?ref={at}'] = [{'name': 'ci.yml', 'sha': at}, {'name': 'clean-copy-proof.yml', 'sha': w}]
    return out


class AskCase(CopyCase):
    """The command, with a stand-in `gh` before the real one. Read on gh 2.106.0 (2026-12-22): `gh api --help` and read-only
    `gh api` calls print GitHub's JSON on stdout, or its error on stderr and exit 1."""

    def ask(self, *runs, args=('--tree', TREE), total=None, broken=None, jobs_answer=True, more=None):
        answers = {f'repos/{copyproof.LAIR}/actions/workflows/clean-copy-proof.yml/runs?per_page=100':
                   {'total_count': len(runs) if total is None else total, 'workflow_runs': [{k: v for k, v in r.items() if k not in ('jobs', 'own')} for r in runs]}}
        for r in runs if jobs_answer else ():
            answers[f"repos/{copyproof.LAIR}/actions/runs/{r['id']}/jobs?per_page=100"] = {'total_count': r.get('job_count', len(r['jobs'])), 'jobs': r['jobs']}
        for r in runs:
            answers.update(of_main(r['head_sha'], **r.get('own', {})))
        answers.update(more or {})
        folder = os.path.join(self.top, 'bin')
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, 'answers.json'), 'w') as f:
            json.dump(answers, f)
        with open(os.path.join(folder, 'gh'), 'w') as f:
            f.write(f'''#!{sys.executable}
import json, sys
answers = json.load(open({os.path.join(folder, 'answers.json')!r}))
broken = {broken!r}
if broken is not None:
    print(broken)
    sys.exit(0)
if len(sys.argv) != 3 or sys.argv[1] != 'api' or sys.argv[2] not in answers:
    print('gh: Not Found (HTTP 404)', file=sys.stderr)
    sys.exit(1)
print(json.dumps(answers[sys.argv[2]]))
''')
        os.chmod(os.path.join(folder, 'gh'), 0o755)
        r = subprocess.run([sys.executable, '-I', copyproof.__file__, 'ask', *args], capture_output=True, text=True,
                           env={**os.environ, 'PATH': f"{folder}:{os.environ['PATH']}"})
        return r.returncode, r.stdout + r.stderr

    def answers(self, code, word, *runs, **more):
        got, said = self.ask(*runs, **more)
        self.assertEqual(got, code, said)
        self.assertTrue(said.startswith(word), said)
        return said


class AskTest(AskCase):
    def test_yes_when_every_part_passed_on_these_files(self):
        self.assertIn('/runs/3', self.answers(0, 'Yes', proof_run(4, OTHER, 'failure'), proof_run(3)))

    def test_no_when_a_part_did_not_pass_and_it_is_named(self):
        self.assertIn('not passed: Copy: A4 test (', self.answers(1, 'No', proof_run(3, conclusion='failure')))

    def test_no_when_only_other_files_were_proven_or_none(self):
        self.answers(1, 'No', proof_run(3, OTHER))
        self.answers(1, 'No')

    def test_still_running(self):
        for status in ('in_progress', 'queued', 'waiting'):
            with self.subTest(status):
                self.answers(3, 'Still running', proof_run(3, status=status))

    def test_the_newest_run_on_these_files_decides(self):
        self.answers(0, 'Yes', proof_run(3, conclusion='failure'), proof_run(4))
        self.answers(1, 'No', proof_run(3), proof_run(4, conclusion='failure'))
        self.answers(3, 'Still running', proof_run(3), proof_run(4, status='in_progress'))
        self.answers(0, 'Yes', proof_run(4, conclusion='cancelled'), proof_run(3))  # a run that was stopped says nothing
        self.answers(1, 'No', proof_run(4, conclusion='cancelled'))

    def test_a_run_that_has_not_said_its_copy_yet_may_be_this_one(self):
        young = proof_run(4, status='in_progress', jobs=[job('Make the copy', None, 'in_progress')])
        self.answers(2, 'Cannot tell', young)
        self.answers(2, 'Cannot tell', young, proof_run(3, conclusion='failure'))
        self.answers(0, 'Yes', young, proof_run(3))

    def test_a_run_whose_workflow_or_tools_were_not_mains_own_does_not_count(self):
        for own in ({'workflow': '9' * 40}, {'tools': '9' * 40}, {'tools': None}):
            for more in ({}, {'event': 'workflow_dispatch'}, {'status': 'in_progress'}, {'conclusion': 'failure'}):
                with self.subTest(own=own, more=more):
                    self.answers(1, 'No', proof_run(3, own=own, **more))
                    self.answers(0, 'Yes', proof_run(3, own=own, **more), proof_run(2))
        self.assertIn("were not main's own", self.ask(proof_run(3, own={'workflow': '9' * 40}))[1])

    def test_whether_they_were_mains_own_must_be_read(self):
        run = proof_run(3)
        for path in of_main(run['head_sha']):
            for answer in ({'message': 'busy'}, [], {'merge_base_commit': None}):
                with self.subTest(path=path, answer=answer):
                    self.answers(2, 'Cannot tell', run, more={path: answer})

    def test_a_run_still_waiting_hides_no_proof(self):
        waiting = proof_run(4, OTHER, status='queued', jobs=[], run_started_at=None, created_at='2026-12-22T04:00:00Z')
        self.answers(0, 'Yes', waiting, proof_run(3))

    def test_the_last_job_must_name_these_very_files(self):
        for last in (f'Proven copy {OTHER}', 'Proven copy '):
            self.answers(2, 'Cannot tell', proof_run(3, jobs=[job(f'The copy is {TREE}'), job('Copy: A4 test'), job(last)]))

    def test_cannot_tell_is_never_yes(self):
        self.answers(2, 'Cannot tell', broken='<html>busy</html>')
        self.answers(2, 'Cannot tell', broken='[]')
        self.answers(2, 'Cannot tell', broken='{"message": "x"}')
        self.answers(2, 'Cannot tell', proof_run(3, OTHER), total=101)  # more runs than were read
        self.answers(2, 'Cannot tell', proof_run(3, job_count=101))  # more jobs than were read
        self.answers(2, 'Cannot tell', proof_run(3), jobs_answer=False)

    def test_a_pass_that_does_not_hold_together_is_not_yes(self):
        for jobs in ([job(f'The copy is {TREE}'), job('Copy: A4 test')],  # no last word
                     [job('Copy: A4 test', 'skipped'), job(f'Proven copy {TREE}')],
                     [job('Copy: A4 test', 'failure'), job(f'Proven copy {TREE}')],
                     [job('Copy: A4 test'), job(f'Proven copy {TREE}', 'failure')]):
            with self.subTest(jobs):
                self.answers(2, 'Cannot tell', proof_run(3, jobs=jobs))

    def test_a_run_of_a_pull_request_or_of_another_repo_proves_nothing(self):
        self.answers(1, 'No', proof_run(3, event='pull_request'))
        self.answers(1, 'No', proof_run(3, head_repository={'full_name': 'someone/else'}))
        self.answers(0, 'Yes', proof_run(3, event='workflow_dispatch'))

    def test_what_is_no_tree_cannot_be_told(self):
        self.answers(2, 'Cannot tell', proof_run(3), args=('--tree', 'aaaa'))


class AskWhichCopyTest(AskCase):
    def test_a_made_copy_and_the_commit_it_is_made_from_are_the_same_question(self):
        cleancopy.make('0.2.0', folder=self.app)
        tree = self.git('rev-parse', 'HEAD^{tree}')
        for args in (('--folder', self.app), ('--commit', 'HEAD')):
            with self.subTest(args):
                self.answers(0, 'Yes', proof_run(3, tree), args=args)
                self.answers(1, 'No', proof_run(3), args=args)

    def test_a_copy_that_cannot_be_read_cannot_be_told(self):
        for args in (('--folder', os.path.join(self.top, 'none')), ('--commit', 'no-such-commit')):
            with self.subTest(args):
                self.answers(2, 'Cannot tell', proof_run(3), args=args)


def jobs_of(text):
    """{id: the job's lines} of a workflow file."""
    body = text[re.search(r'^jobs:\n', text, re.M).end():]
    return {re.match(r'  ([\w-]+):', j)[1]: j.rstrip() + '\n' for j in re.split(r'^(?=  [\w-]+:\n)', body, flags=re.M) if j.strip()}


class WorkflowTest(unittest.TestCase):
    """The workflow holds the jobs of the copy's own workflows, word for word but for what `as_proof` changes."""

    CHECKOUT = re.compile(r'      - uses: (actions/checkout@.*)\n        with:\n(?:          .*\n)+')

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(WORKFLOWS, copyproof.WORKFLOW), encoding='utf-8') as f:
            cls.text = f.read()
        cls.jobs = jobs_of(cls.text)
        names = [n for n in cleancopy.git(cleancopy.REPO, 'ls-files', '.github/workflows').decode().split() if cleancopy.in_app(n)]
        cls.copied = {}
        for name in names:
            with open(os.path.join(cleancopy.REPO, name), 'rb') as f:
                cls.copied[name] = cleancopy.edited(name, f.read()).decode()

    def as_proof(self, job):
        """A job of the copy as the proof runs it: under a name of its own, so that it is never taken for a check main's lock asks
        for; after the copy's tree is known; the copy made in the checkout's place; without the steps no pull request runs."""
        job = re.sub(r"(?m)^    name: '?(.+?)'?$", r"    name: 'Copy: \1'\n    needs: copy", job, count=1)
        job, checkouts = self.CHECKOUT.subn(
            lambda m: f"      - uses: {m[1]}\n        with:\n          persist-credentials: false\n          path: .lair\n"
                      "      - name: The clean copy in the checkout's place\n        working-directory: ${{ github.workspace }}\n"
                      "        env:\n          TREE: ${{ needs.copy.outputs.tree }}\n        run: |\n"
                      '          mv .lair "$RUNNER_TEMP/lair"\n'
                      '          python3 -I "$RUNNER_TEMP/lair/tools/brain/copyproof.py" make . --tree "$TREE"\n', job)
        self.assertEqual(checkouts, 1, job)
        steps = re.split(r'(?m)^(?=      (?:- |# ))', job)
        return ''.join(s for s in steps if "github.event_name != 'pull_request'" not in s).rstrip() + '\n'

    def test_the_proof_runs_what_the_copys_own_workflows_run_on_a_pull_request(self):
        expected = {}
        for name, text in self.copied.items():
            if not re.search(r'^  pull_request:', text, re.M):
                continue
            for key, job in jobs_of(text).items():
                if 'actions/checkout@' not in job:  # Small tests only looks at the others' ends, as the job `proof` does here
                    self.assertRegex(job, r'(?m)^    needs: ')
                    continue
                self.assertNotIn(key, expected)
                expected[key] = self.as_proof(job)
        self.assertGreaterEqual(len(expected), 7)
        for key, job in expected.items():
            with self.subTest(key):
                self.assertEqual(self.jobs.get(key), job, f'the job {key} of {copyproof.WORKFLOW} must read:\n{job}')
        self.assertEqual(set(self.jobs) - set(expected), {'copy', 'named', 'proof'})

    def test_the_last_job_waits_for_every_other_and_takes_only_passes(self):
        proof = self.jobs['proof']
        needs = re.search(r'(?m)^    needs: \[(.+)\]$', proof)[1].split(', ')
        self.assertEqual(sorted(needs), sorted(set(self.jobs) - {'proof'}))
        self.assertRegex(proof, r'(?m)^    if: always\(\) && ')
        self.assertIn("RESULTS: ${{ join(needs.*.result, ' ') }}", proof)
        script = re.search(r'(?m)^        run: \|\n((?:          .*\n?)+)', proof)[1]
        for results, code in (('success success', 0), ('success skipped', 1), ('failure success', 1), ('cancelled', 1), ('', 1)):
            with self.subTest(results):
                r = subprocess.run(['bash', '-e', '-c', script], env={**os.environ, 'RESULTS': results, 'TREE': TREE}, capture_output=True)
                self.assertEqual(r.returncode, code)

    def test_the_jobs_names_say_the_tree_as_it_is_read_back(self):
        for key in ('named', 'proof'):
            name = re.search(r"(?m)^    name: '?(.+?)'?$", self.jobs[key])[1]
            self.assertTrue(copyproof.SAID.fullmatch(name.replace('${{ needs.copy.outputs.tree }}', TREE)), name)

    def test_it_starts_on_a_versions_branch_or_by_hand_and_adds_no_check_to_a_pull_request(self):
        self.assertEqual(re.search(r'(?m)^on:\n((?:  .*\n)*)', self.text)[1],
                         "  push:\n    branches: ['release-[0-9]+.[0-9]+.[0-9]+']\n  workflow_dispatch:\n")
        self.assertEqual(workflow_checks(self.text), [])
        with open(os.path.join(WORKFLOWS, '..', 'required-checks.txt'), encoding='utf-8') as f:
            required = prwatch.required(f.read())
        # A commit's checks are told apart by name alone: a pull request of the same commit must not take one of these for its own
        made = workflow_checks(self.text.replace('  workflow_dispatch:\n', '  workflow_dispatch:\n  pull_request:\n'))
        self.assertIn('Copy: Big app test (1 of 4)', made)
        self.assertEqual(set(made) & set(required), set())

    def test_it_reads_only_and_stays_out_of_the_copy(self):
        self.assertEqual(re.findall(r'(?m)^ *permissions:.*\n(?: +[\w-]+: \w+\n)*', self.text), ['permissions:\n  contents: read\n'])
        self.assertNotIn('secrets', self.text)
        self.assertFalse(cleancopy.in_app(f'.github/workflows/{copyproof.WORKFLOW}'))


if __name__ == '__main__':
    unittest.main()
