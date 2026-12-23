"""kaijuflow_code.call, KaijuFlow's own code run for a brain tool: in a checkout with no `node_modules` it says what is
missing (retro of #394: in a fresh worktree 7 brain tests failed with "can't tell" and only node's version line).

    python3 -I -m unittest discover -s tools/brain -p 'test_kaijuflow_code.py'
"""
import os
import shutil
import tempfile
import unittest
import unittest.mock

import kaijuflow_code

MODULE = 'tools/brain/retired/altmountPassRule'


class NoNodeModulesTest(unittest.TestCase):
    def test_a_checkout_without_node_modules_names_npm_ci(self):
        repo = tempfile.mkdtemp(prefix='kf-no-node-modules-')
        self.addCleanup(shutil.rmtree, repo, True)
        os.makedirs(os.path.join(repo, os.path.dirname(MODULE)))
        shutil.copy(os.path.join(kaijuflow_code.REPO, MODULE + '.ts'), os.path.join(repo, os.path.dirname(MODULE)))
        with unittest.mock.patch.object(kaijuflow_code, 'REPO', repo):
            with self.assertRaises(RuntimeError) as caught:
                kaijuflow_code.call(MODULE, 'altMountReadsEpisode', [['Show.S01E02.1080p.mkv', 1, 2]])
        self.assertEqual(str(caught.exception), "Codename: Kaiju's altMountReadsEpisode could not run: tsx could not load; "
                                                f"run `npm ci` in {repo} first (tsx is a dev dependency)")


if __name__ == '__main__':
    unittest.main()
