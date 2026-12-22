"""Small tests on GitHub (scripts/small-test.mjs, tools/brain/brain_scope.py, tools/brain/measure_reads.py, #945, #953):
- the four brain lanes together run every tools/brain/test_*.py file exactly once
- PR scoping uses the Python import graph and the measured read-map (running everything when no map exists or in doubt)
- the staleness check fails when test-reads.json is missing a test file, has a deleted one, or holds invalid paths
- the strace parser turns openat/stat calls into clean repo-relative paths and detects whole-repo git reads."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SCRIPT = os.path.join(REPO, 'scripts', 'small-test.mjs')
WORKFLOW = os.path.join(REPO, '.github', 'workflows', 'ci.yml')

sys.path.insert(0, HERE)
import brain_scope  # noqa: E402
import measure_reads  # noqa: E402


def run(*args):
    r = subprocess.run(['node', SCRIPT, *args], cwd=REPO, capture_output=True, text=True)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


class BrainLanesTest(unittest.TestCase):
    def test_the_workflows_lanes_together_run_every_brain_test_file_once(self):
        with open(WORKFLOW) as f:
            ci = f.read()
        lanes = json.loads(re.search(r'lane: (\[.*\])', ci)[1])
        of = int(re.search(r'small-test\.mjs lane \$\{\{ matrix\.lane \}\} (\d+)', ci)[1])
        self.assertIn(f"name: 'Small tests: brain (${{{{ matrix.lane }}}} of {of})'", ci)
        self.assertEqual(lanes, list(range(1, of + 1)))

        per_lane = []
        for n in lanes:
            code, out, err = run('lane', str(n), str(of))
            self.assertEqual(code, 0, err)
            files = out.split()
            self.assertTrue(files, f'lane {n} is empty')
            per_lane.append(files)

        all_ran = [f for files in per_lane for f in files]
        actual = sorted(f for f in os.listdir(HERE) if re.fullmatch(r'test_.*\.py', f))
        self.assertEqual(len(all_ran), len(set(all_ran)), 'a test file ran in more than one lane')
        self.assertEqual(sorted(all_ran), actual)

        # The slowest committed files sit in different lanes so they run side by side.
        lane_of = {f: i for i, files in enumerate(per_lane) for f in files}
        slow = [f for f in ('test_versiontest.py', 'test_cleancopy.py') if f in lane_of]
        self.assertEqual(len({lane_of[f] for f in slow}), len(slow))

    def test_a_lane_that_does_not_exist_is_refused(self):
        for args in (('5', '4'), ('0', '4'), ('x', '4'), ('1',), ()):
            with self.subTest(args):
                code, _, _ = run('lane', *args)
                self.assertNotEqual(code, 0)

    def test_check_sh_runs_named_files_and_refuses_unknown_flags(self):
        r = subprocess.run(['bash', os.path.join(HERE, 'check.sh'), '--files', 'test_retired.py'],
                           cwd=REPO, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Ran 4 tests', r.stderr)
        bad = subprocess.run(['bash', os.path.join(HERE, 'check.sh'), '--bogus'],
                             cwd=REPO, capture_output=True, text=True)
        self.assertEqual(bad.returncode, 2)


class BrainScopeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='kf-brain-scope-')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        # Mini tools/brain folder with transitive imports: test_a -> tool_a -> helper; test_b -> tool_b; test_c (unmeasured)
        self.write('helper.py', 'X = 1\n')
        self.write('tool_a.py', 'import helper\n')
        self.write('tool_b.py', 'Y = 2\n')
        self.write('test_a.py', 'import tool_a\n')
        self.write('test_b.py', 'from tool_b import Y\n')
        self.write('test_docs.py', 'pass\n')
        self.write('test_repo.py', 'pass\n')
        self.reads_path = os.path.join(self.tmp, 'test-reads.json')

    def write(self, name, text):
        with open(os.path.join(self.tmp, name), 'w', encoding='utf-8') as f:
            f.write(text)

    def write_reads(self, tests_map):
        with open(self.reads_path, 'w', encoding='utf-8') as f:
            json.dump({'version': 1, 'tests': tests_map}, f)

    def test_without_measured_list_every_brain_test_runs(self):
        selected = brain_scope.select_tests(['docs/agents/testing.md'], folder=self.tmp, reads_path=self.reads_path)
        self.assertEqual(selected, {'test_a.py', 'test_b.py', 'test_docs.py', 'test_repo.py'})

    def test_selects_by_direct_change_transitive_imports_and_reads(self):
        self.write_reads({
            'test_a.py': ['tools/brain/tool_a.py', 'tools/brain/helper.py'],
            'test_b.py': ['tools/brain/tool_b.py'],
            'test_docs.py': ['docs/agents/', 'Dockerfile'],
            'test_repo.py': ['*'],
        })
        # Changing helper.py reaches test_a.py transitively + test_repo.py ('*')
        self.assertEqual(
            brain_scope.select_tests(['tools/brain/helper.py'], folder=self.tmp, reads_path=self.reads_path),
            {'test_a.py', 'test_repo.py'},
        )
        # Changing tool_b.py runs only test_b.py + test_repo.py
        self.assertEqual(
            brain_scope.select_tests(['tools/brain/tool_b.py'], folder=self.tmp, reads_path=self.reads_path),
            {'test_b.py', 'test_repo.py'},
        )
        # Changing a new file inside docs/agents/ matches directory read 'docs/agents/'
        self.assertEqual(
            brain_scope.select_tests(['docs/agents/new-page.md'], folder=self.tmp, reads_path=self.reads_path),
            {'test_docs.py', 'test_repo.py'},
        )
        # Changing Dockerfile matches exact file read
        self.assertEqual(
            brain_scope.select_tests(['Dockerfile'], folder=self.tmp, reads_path=self.reads_path),
            {'test_docs.py', 'test_repo.py'},
        )
        # Changing an unrelated src/ file runs only test_repo.py ('*')
        self.assertEqual(
            brain_scope.select_tests(['src/server.ts'], folder=self.tmp, reads_path=self.reads_path),
            {'test_repo.py'},
        )

    def test_unmeasured_test_file_always_runs(self):
        self.write_reads({
            'test_a.py': [],
            'test_b.py': [],
            'test_docs.py': [],
            # test_repo.py intentionally omitted
        })
        self.assertEqual(
            brain_scope.select_tests(['src/server.ts'], folder=self.tmp, reads_path=self.reads_path),
            {'test_repo.py'},
        )

    def test_in_doubt_runs_every_brain_test(self):
        self.write_reads({'test_a.py': [], 'test_b.py': [], 'test_docs.py': [], 'test_repo.py': []})
        all_four = {'test_a.py', 'test_b.py', 'test_docs.py', 'test_repo.py'}
        for changed in (None, [], ['somewhere/unplaced.txt'], ['.github/workflows/ci.yml'], ['package.json']):
            with self.subTest(changed):
                self.assertEqual(brain_scope.select_tests(changed, folder=self.tmp, reads_path=self.reads_path), all_four)

    def test_lint_needed_only_for_brain_python_or_in_doubt(self):
        self.assertTrue(brain_scope.lint_needed(['tools/brain/foo.py']))
        self.assertTrue(brain_scope.lint_needed(['somewhere/unplaced.txt']))
        self.assertTrue(brain_scope.lint_needed(None))
        self.assertFalse(brain_scope.lint_needed(['src/server.ts', 'docs/agents/testing.md']))

    def test_stale_reasons_catches_missing_extra_and_invalid_entries(self):
        files = ['test_a.py', 'test_b.py']
        self.assertEqual(brain_scope.stale_reasons({'test_a.py': ['src/a.ts'], 'test_b.py': ['*']}, files), [])
        missing = brain_scope.stale_reasons({'test_a.py': []}, files)
        self.assertTrue(any('test_b.py is not in test-reads.json' in r for r in missing), missing)
        extra = brain_scope.stale_reasons({'test_a.py': [], 'test_b.py': [], 'test_gone.py': []}, files)
        self.assertTrue(any('test_gone.py' in r for r in extra), extra)
        bad = brain_scope.stale_reasons({'test_a.py': ['/etc/passwd', '../x', 'node_modules/a'], 'test_b.py': []}, files)
        self.assertEqual(len(bad), 3, bad)

    def test_committed_reads_map_is_not_stale_when_present(self):
        if not os.path.isfile(brain_scope.READS_FILE):
            return  # Not measured on GitHub yet; until then every brain test runs.
        reads = brain_scope.load_reads()
        self.assertEqual(brain_scope.stale_reasons(reads, brain_scope.brain_test_files()), [])


class MeasureReadsParserTest(unittest.TestCase):
    def test_parses_repo_files_dirs_and_git_index_while_ignoring_noise(self):
        repo = tempfile.mkdtemp(prefix='kf-measure-')
        self.addCleanup(shutil.rmtree, repo, True)
        os.makedirs(os.path.join(repo, 'docs', 'agents'))
        os.makedirs(os.path.join(repo, 'tools', 'brain'))
        for rel in ('Dockerfile', 'DEVELOPING.md', 'tools/brain/rules_only.py'):
            with open(os.path.join(repo, rel), 'w', encoding='utf-8') as f:
                f.write('x\n')
        lines = [
            f'100 openat(AT_FDCWD<{repo}>, "{repo}/Dockerfile", O_RDONLY|O_CLOEXEC) = 3',
            f'100 openat(AT_FDCWD<{repo}>, "{repo}/tools/brain/../../DEVELOPING.md", O_RDONLY) = 3',
            f'100 openat(AT_FDCWD<{repo}>, "{repo}/docs/agents", O_RDONLY|O_DIRECTORY) = 4',
            f'100 openat(AT_FDCWD<{repo}>, "tools/brain/rules_only.py", O_RDONLY) = 4',
            f'100 openat(AT_FDCWD<{repo}>, "{repo}/missing.txt", O_RDONLY) = -1 ENOENT (No such file or directory)',
            f'100 openat(AT_FDCWD<{repo}>, "{repo}/node_modules", O_RDONLY|O_DIRECTORY) = 5',
            f'100 openat(AT_FDCWD<{repo}>, "{repo}/tools/brain/__pycache__", O_RDONLY|O_DIRECTORY) = 6',
            '100 openat(AT_FDCWD</tmp/standin>, ".git/index", O_RDONLY) = 7',
            f'100 openat(AT_FDCWD<{repo}>, "{repo}", O_RDONLY|O_DIRECTORY) = 8',
        ]
        got = measure_reads.parse_strace_lines(lines, repo=repo)
        self.assertEqual(got, ['DEVELOPING.md', 'Dockerfile', 'docs/agents/', 'tools/brain/rules_only.py'])

        # Reading the real repo's .git/index collapses to ['*'].
        whole = measure_reads.parse_strace_lines([*lines, f'100 openat(AT_FDCWD<{repo}>, ".git/index", O_RDONLY) = 9'], repo=repo)
        self.assertEqual(whole, ['*'])


class DockerScopeTest(unittest.TestCase):
    """needed app and needed docker on container-build inputs vs unrelated Lair/app files."""

    CONTAINER_INPUTS = (
        'Dockerfile',
        '.dockerignore',
        'tsconfig.json',
        'ui/vite.config.ts',
        'scripts/docker-entrypoint.sh',
        'scripts/verify-container.sh',
    )

    def needed_after(self, part, relpath):
        repo = tempfile.mkdtemp(prefix='kf-small-docker-')
        self.addCleanup(shutil.rmtree, repo, True)
        # Strip GIT_* so running under a git hook (e.g. pre-push) never writes into the parent repo.
        clean_env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        git = lambda *a: subprocess.run(
            ['git', '-c', 'user.email=t@t', '-c', 'user.name=t', *a],
            cwd=repo, env=clean_env, check=True, capture_output=True, text=True,
        )
        os.makedirs(os.path.join(repo, 'src'), exist_ok=True)
        with open(os.path.join(repo, 'src', 'a.ts'), 'w', encoding='utf-8') as f:
            f.write('export const a = 1;\n')
        git('init', '-q')
        git('add', '-A')
        git('commit', '-qm', 'base')
        target = os.path.join(repo, relpath)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, 'w', encoding='utf-8') as f:
            f.write('changed\n')
        git('add', '-A')
        git('commit', '-qm', 'change')
        r = subprocess.run(['node', SCRIPT, 'needed', part, 'HEAD^1', 'HEAD'], cwd=repo, env=clean_env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_container_build_inputs_trigger_app_and_docker(self):
        for relpath in self.CONTAINER_INPUTS:
            with self.subTest(relpath=relpath):
                self.assertEqual(self.needed_after('app', relpath), 'yes')
                self.assertEqual(self.needed_after('docker', relpath), 'yes')

    def test_unrelated_files_skip_docker_and_lair_files_skip_app(self):
        for relpath, expected_app in (
            ('src/types.ts', 'yes'),
            ('GLOSSARY.md', 'no'),
            ('tools/brain/prwatch.py', 'no'),
        ):
            with self.subTest(relpath=relpath):
                self.assertEqual(self.needed_after('docker', relpath), 'no')
                self.assertEqual(self.needed_after('app', relpath), expected_app)

    def test_needed_docker_without_refs_returns_yes(self):
        code, out, err = run('needed', 'docker')
        self.assertEqual(code, 0, err)
        self.assertEqual(out, 'yes')


if __name__ == '__main__':
    unittest.main()
