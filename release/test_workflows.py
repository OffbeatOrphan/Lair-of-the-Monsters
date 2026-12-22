"""Tests that hold the workflows to their safety rules: every job a pull request starts runs only in the owner's repo,
never in a fork's; every action from elsewhere runs by a full commit, every Go tool by an exact version, and no npm
install runs a package's own scripts (#1255). Package flaws also scans the published image once a day, and Package
staleness runs once a month. The publishing workflow's own: test_publishversion.py.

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


def npm_installs(text):
    """Every `npm ci` command in a workflow, up to the end of its line or the next command."""
    return [m.strip() for m in re.findall(r'\bnpm (?:--prefix \S+ )?ci\b[^\n&;|]*', text)]


class WorkflowTest(unittest.TestCase):
    def test_every_job_a_pull_request_starts_runs_only_in_the_owners_repo(self):
        for name in sorted(os.listdir(WORKFLOWS)):
            text = read(name)
            if not re.search(r'^  pull_request:', text, re.M):
                continue
            for job in jobs(text):
                with self.subTest(f'{name}: {job.splitlines()[0].strip()}'):
                    self.assertRegex(job, r"(?m)^    if: (?:always\(\) && )?github\.repository_owner == 'OffbeatOrphan'$")

    def test_every_action_from_elsewhere_runs_by_a_full_commit_with_its_tag_beside_it(self):
        """A tag can be moved upstream to other code; a commit cannot. The comment says which Version the commit is."""
        seen = 0
        for name in sorted(os.listdir(WORKFLOWS)):
            for line in re.findall(r'(?m)^\s+(?:- )?uses: (.+)$', read(name)):
                if line.startswith('./'):
                    continue  # this repo's own, pinned by the commit that runs
                seen += 1
                with self.subTest(f'{name}: {line}'):
                    self.assertRegex(line, r'^[\w.-]+/[\w.-]+(?:/[\w./-]+)?@[0-9a-f]{40} # v\d+\.\d+\.\d+$')
        self.assertGreater(seen, 20)

    def test_every_go_tool_runs_by_an_exact_version(self):
        seen = 0
        for name in sorted(os.listdir(WORKFLOWS)):
            for tool in re.findall(r'\bgo run (\S+)', read(name)):
                seen += 1
                with self.subTest(f'{name}: {tool}'):
                    self.assertRegex(tool, r'^[\w./-]+@v\d+\.\d+\.\d+$')
        self.assertGreater(seen, 1)

    def test_no_npm_install_runs_a_packages_own_scripts(self):
        """`npm ci`, also as `npm ci --prefix ui` or `npm --prefix ui ci`, always with --ignore-scripts."""
        seen = 0
        for name in sorted(os.listdir(WORKFLOWS)):
            for command in npm_installs(read(name)):
                seen += 1
                with self.subTest(f'{name}: {command}'):
                    self.assertIn('--ignore-scripts', command.split())
        self.assertGreater(seen, 5)

    def test_the_npm_install_reader_sees_each_form(self):
        text = 'run: npm ci --no-audit\n  run: |\n    npm --prefix ui ci --x && npm run build\n    npm ci --prefix ui; ls\n'
        self.assertEqual(npm_installs(text), ['npm ci --no-audit', 'npm --prefix ui ci --x', 'npm ci --prefix ui'])

    def test_package_flaws_scans_the_published_image_once_a_day_and_never_on_a_pull_request(self):
        """The image people install, named by the newest published Release's Version file, is scanned with Grype: red on
        a high or critical flaw an update can cure. Pull requests keep only the package checks."""
        text = read('package-flaws.yml')
        self.assertRegex(text, r"(?m)^  schedule:\n    - cron: '\d+ \d+ \* \* \*'$")
        steps = [s for s in re.split(r'(?m)^(?=      - )', jobs(text)[0]) if 'grype' in s]
        self.assertEqual(len(steps), 1, steps)
        step = steps[0]
        self.assertRegex(step, r"(?m)^        if: always\(\) && github\.event_name != 'pull_request'$")
        self.assertIn('gh release download --repo OffbeatOrphan/Codename-Kaiju --pattern codename-kaiju-version.json', step)
        self.assertIn(r'^ghcr\.io/offbeatorphan/codename-kaiju@sha256:[0-9a-f]{64}$', step)  # only Codename: Kaiju's, by fingerprint
        self.assertRegex(step, r'go run github\.com/anchore/grype/cmd/grype@v\d+\.\d+\.\d+ "registry:\$image" --fail-on high --only-fixed')
        self.assertIn('GH_TOKEN: ${{ github.token }}', step)
        self.assertEqual(re.findall(r'(?m)^    name: (.+)$', text), ['Package flaws'])  # .github/required-checks.txt names it

    def test_package_staleness_runs_once_a_month_and_never_on_a_pull_request(self):
        text = read('package-staleness.yml')
        self.assertEqual(re.search(r'(?m)^on:\n((?:  .*\n)*)', text)[1],
                         "  schedule:\n    - cron: '0 9 1 * *'\n  workflow_dispatch:\n")
        self.assertRegex(text, r'(?m)^permissions:\n  contents: read\n')
        self.assertIn('run: node scripts/package-staleness.mjs\n', text)
        self.assertRegex(jobs(text)[0], r"(?m)^    if: github\.repository_owner == 'OffbeatOrphan'$")

    def test_the_job_reader_sees_each_job(self):
        text = 'on:\n  pull_request:\njobs:\n  a:\n    if: x\n    steps: []\n  b-c:\n    runs-on: y\n'
        self.assertEqual(jobs(text), ['  a:\n    if: x\n    steps: []\n', '  b-c:\n    runs-on: y\n'])


if __name__ == '__main__':
    unittest.main()
