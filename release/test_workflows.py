"""Tests that hold the workflows to two safety rules (#944, from the GitHub tests audit #933): the one workflow that may write
(publish-version.yml) runs each action by a full commit, never by a tag a stranger could move, and every job a pull request
starts runs only in the owner's repo, never in a fork's.

    python3 -I -m unittest discover -s release -p 'test_workflows.py'
"""
import os
import re
import unittest

WORKFLOWS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '.github', 'workflows')


def read(name):
    with open(os.path.join(WORKFLOWS, name)) as f:
        return f.read()


def jobs(text):
    """Each job's lines, from its id to the next job's."""
    return [job for job in re.split(r'^(?=  [\w-]+:\n)', text[re.search(r'^jobs:\n', text, re.M).end():], flags=re.M) if job.strip()]


class WorkflowTest(unittest.TestCase):
    def test_the_publishing_workflow_runs_each_action_by_a_full_commit_with_its_tag_beside_it(self):
        used = re.findall(r'^\s*(?:- )?uses: (.+)$', read('publish-version.yml'), re.M)
        self.assertTrue(used)
        for line in used:
            with self.subTest(line):
                self.assertRegex(line, r'^[\w.-]+/[\w.-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+$')

    def test_every_job_a_pull_request_starts_runs_only_in_the_owners_repo(self):
        for name in sorted(os.listdir(WORKFLOWS)):
            text = read(name)
            if not re.search(r'^  pull_request:', text, re.M):
                continue
            for job in jobs(text):
                with self.subTest(f'{name}: {job.splitlines()[0].strip()}'):
                    self.assertRegex(job, r"(?m)^    if: github\.repository_owner == 'OffbeatOrphan'$")

    def test_the_job_reader_sees_each_job(self):
        text = 'on:\n  pull_request:\njobs:\n  a:\n    if: x\n    steps: []\n  b-c:\n    runs-on: y\n'
        self.assertEqual(jobs(text), ['  a:\n    if: x\n    steps: []\n', '  b-c:\n    runs-on: y\n'])


if __name__ == '__main__':
    unittest.main()
