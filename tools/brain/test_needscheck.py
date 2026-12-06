"""Tests for needscheck.py (#666), through prwatch.py, which uses it: a change to playing, Health checks or search is not
ready until a passed quick check held its newest commit. GitHub is faked; the repository is a real throwaway one, and the
check folders are written as brainrun.py writes them (meta.json and raw.json, formats.md "Check folder")."""
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest

import brainrun
import checkkinds
import needscheck
import prwatch

PASSED = [{'__typename': 'CheckRun', 'name': 'Small tests', 'status': 'COMPLETED', 'conclusion': 'SUCCESS'}]
RUNNING = [{'__typename': 'CheckRun', 'name': 'Small tests', 'status': 'IN_PROGRESS', 'conclusion': ''}]
FAILED = [{'__typename': 'CheckRun', 'name': 'Small tests', 'status': 'COMPLETED', 'conclusion': 'FAILURE'}]
NEEDS = 'needs a quick check first'


class Hub:
    """GitHub as gh 2.106 answered on 2026-12-06 (PR #586): `prs` is {number: {sha, files, ...}}. A file is a path, or
    (old path, new path) for a rename."""

    def __init__(self):
        self.prs, self.files_error, self.after_files = {}, None, None

    def pr(self, n, sha, *files, checks=PASSED, **more):
        self.prs[n] = {'headRefOid': sha, 'files': files, 'statusCheckRollup': checks, 'baseRefName': 'main', 'isDraft': False,
                       'headRefName': f'b{n}', 'mergeable': 'MERGEABLE', 'state': 'OPEN', 'title': f'Change {n}', **more}

    def __call__(self, args):
        if args[0] == 'api' and args[-1].endswith('/required_status_checks'):
            return json.dumps({'contexts': ['Small tests']})
        if args[0] == 'api':
            self.assert_whole_list(args)
            if self.files_error:
                raise self.files_error
            n = int(args[-1].split('/pulls/')[1].split('/')[0])
            got = [{'filename': f, 'status': 'modified'} if isinstance(f, str)
                   else {'filename': f[1], 'previous_filename': f[0], 'status': 'renamed'} for f in self.prs[n]['files']]
            if self.after_files:
                self.after_files()
            return json.dumps([got[i:i + 100] for i in range(0, len(got), 100)] or [[]])
        fields = args[args.index('--json') + 1].split(',')
        if args[:2] == ['pr', 'list']:
            limit = int(args[args.index('--limit') + 1]) if '--limit' in args else 30  # gh's own
            return json.dumps([{f: p.get(f, n) for f in fields} for n, p in sorted(self.prs.items(), reverse=True)][:limit])
        p = self.prs[int(args[2])]
        return json.dumps({f: p.get(f, len(p['files'])) if f == 'changedFiles' else p[f] for f in fields})

    def assert_whole_list(self, args):
        assert '--paginate' in args and '--slurp' in args, args  # without them gh gives the first page only


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo, self.runs = os.path.join(tmp.name, 'repo'), os.path.join(tmp.name, 'runs')
        os.makedirs(self.repo)
        os.makedirs(self.runs)
        self.git('init', '-q', '-b', 'main')
        self.main = self.commit('src/server.ts', 'one')
        self.hub = Hub()

    def git(self, *args):
        return subprocess.run(['git', '-C', self.repo, '-c', 'user.name=t', '-c', 'user.email=t@t', *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, path, text):
        """A commit on the branch checked out that writes `path`; its full sha."""
        full = os.path.join(self.repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'w') as f:
            f.write(text)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', path)
        return self.git('rev-parse', 'HEAD')

    def branch(self, name, path, text='changed', base='main'):
        """A new branch from `base` with one commit that writes `path`; its full sha."""
        self.git('switch', '-q', '-c', name, base)
        return self.commit(path, text)

    def check(self, head, stamp='2026-12-06T194733Z', outcomes=('played',) * 5, **meta):
        """A check's folder; by default a quick check that passed on the code of `head`."""
        kind = meta.get('kind', checkkinds.QUICK)
        folder = os.path.join(self.runs, f"{stamp}-{kind.replace(' ', '-')}")
        os.makedirs(folder)
        meta = {'kind': kind, 'status': 'ok', 'verdict': 'pass', 'commit': head, 'head': head, 'dirty': False, 'stopped': None, **meta}
        for name, data in (('meta.json', meta), ('raw.json', {'status': meta['status'], 'visits': [], 'outcomes': [{'outcome': o} for o in outcomes]})):
            with open(os.path.join(folder, name), 'w') as f:
                json.dump(data, f)
        return folder

    def watch(self, *argv):
        """prwatch.py's exit code and its last line."""
        out, t = io.StringIO(), [0.0]

        def sleep(s):
            t[0] += s
        with contextlib.redirect_stdout(out):
            code = prwatch.main([str(a) for a in argv], run_gh=self.hub, sleep=sleep, clock=lambda: t[0],
                                run_git=lambda args: 'elsewhere', runs_root=self.runs, repo=self.repo)
        self.out = out.getvalue()
        return code, self.out.splitlines()[-1]

    def assert_waits(self, n, msg=None):
        for argv in ((n,), (n, '--now')):
            code, line = self.watch(*argv)
            self.assertEqual(code, 5, (msg, line))
            self.assertIn(NEEDS, line, msg)
            self.assertNotIn('GREEN', self.out, msg)

    def assert_green(self, n, msg=None):
        self.assertEqual(self.watch(n), (0, f"PR #{n} GREEN at {self.hub.prs[n]['headRefOid'][:7]}"), msg)


class WaitsTest(Case):
    def test_a_change_to_playing_that_no_check_held_is_never_green(self):
        sha = self.branch('b1', 'src/play/walk.ts')
        self.hub.pr(1, sha, 'src/play/walk.ts', 'docs/a.md')
        self.assert_waits(1)
        self.assertEqual(self.watch(1)[1], f'PR #1 {NEEDS} at {sha[:7]}: its tests passed, but no passed quick check held '
                                           'this commit (it changes src/play/walk.ts)')


if __name__ == '__main__':
    unittest.main()
