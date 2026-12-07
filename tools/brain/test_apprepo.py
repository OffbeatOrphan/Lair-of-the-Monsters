"""apprepo.py: where the app is (#718). One repo holds both until the split; after it the app is a checkout of its own."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import apprepo

HERE = os.path.dirname(os.path.abspath(__file__))


class WhereTheAppIsTest(unittest.TestCase):
    """Run as a brain tool runs: apprepo.py in a made-up workshop, with and without the app in it."""

    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix='kf-apprepo-'))
        self.addCleanup(shutil.rmtree, self.top, True)
        os.makedirs(self.path('workshop/tools/brain'))
        shutil.copy(os.path.join(HERE, 'apprepo.py'), self.path('workshop/tools/brain'))

    def path(self, name):
        return os.path.join(self.top, name)

    def app(self, name):
        os.makedirs(self.path(f'{name}/release'))
        with open(self.path(f'{name}/release/versionfile.py'), 'w') as f:
            f.write(f'WHERE = {name!r}\n')

    def run_code(self, code, **env):
        return subprocess.run([sys.executable, '-I', '-c', f'import sys; sys.path.insert(0, {self.path("workshop/tools/brain")!r})\n'
                               f'import apprepo\n{code}'], env={'HOME': self.path('home'), 'PATH': os.environ['PATH'], **env},
                              capture_output=True, text=True, cwd=self.top)

    def where(self, **env):
        r = self.run_code('print(apprepo.APP); print(*apprepo.REPOS)', **env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.split('\n')[:2]

    def test_one_repo_with_both_is_its_own_app(self):
        self.app('workshop')
        self.assertEqual(self.where(), [self.path('workshop')] * 2)

    def test_a_workshop_without_the_app_finds_it_in_its_own_folder(self):
        self.assertEqual(self.where(), [self.path('home/code/KaijuFlow-app'), f"{self.path('workshop')} {self.path('home/code/KaijuFlow-app')}"])

    def test_kf_app_names_another_checkout(self):
        self.app('workshop')
        self.assertEqual(self.where(KF_APP='elsewhere'), [self.path('elsewhere'), f"{self.path('workshop')} {self.path('elsewhere')}"])

    def test_this_checkout_named_through_a_link_is_still_one_repo(self):
        os.symlink(self.path('workshop'), self.path('link'))
        self.assertEqual(self.where(KF_APP=self.path('link')), [self.path('workshop')] * 2)

    def test_the_apps_python_files_are_imported_from_it(self):
        self.app('workshop')
        self.app('elsewhere')
        code = "apprepo.use('release')\nimport versionfile\nprint(versionfile.WHERE)"
        self.assertEqual(self.run_code(code).stdout, 'workshop\n')
        self.assertEqual(self.run_code(code, KF_APP=self.path('elsewhere')).stdout, 'elsewhere\n')

    def test_a_missing_app_is_said_in_one_sentence(self):
        r = self.run_code("apprepo.use('release')")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr.splitlines()[-1], f"ImportError: no checkout of the app at {self.path('home/code/KaijuFlow-app')} "
                         '(no release/ there): clone it there, or name another one in KF_APP')


class ThisCheckoutTest(unittest.TestCase):
    def test_the_app_is_there(self):
        for folder in ('src', 'release', 'installer', 'tests/fixtures'):
            self.assertTrue(os.path.isdir(os.path.join(apprepo.APP, folder)), folder)
