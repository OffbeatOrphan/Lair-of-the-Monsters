"""The tools that watch a check from outside take its shared names from checkwatch.py and the expected settings from
expected_settings.py, not from brainrun.py (#952): an import of brainrun puts its whole live-check cluster under their
tests."""
import ast
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import brainrun  # noqa: E402
import checkwatch  # noqa: E402
import expected_settings  # noqa: E402


def imports(name):
    """The modules of this folder that `name` imports, at the top or inside a function."""
    with open(os.path.join(HERE, name + '.py')) as f:
        tree = ast.parse(f.read())
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name.split('.')[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module.split('.')[0])
    return {m for m in out if os.path.exists(os.path.join(HERE, m + '.py'))}


def reached(name):
    seen, todo = set(), [name]
    while todo:
        for m in imports(todo.pop()) - seen:
            seen.add(m)
            todo.append(m)
    return seen


class NoBrainrunTest(unittest.TestCase):
    def test_the_watchers_reach_no_brainrun(self):
        for name in ('askallow', 'kf_compact', 'testbed', 'cleansearch', 'needscheck', 'prwatch', 'checkwatch', 'expected_settings'):
            with self.subTest(name):
                self.assertNotIn('brainrun', reached(name))

    def test_the_board_asks_brainrun_only_for_the_allowance(self):
        with open(os.path.join(HERE, 'board_checks.py')) as f:
            tree = ast.parse(f.read())
        allowed = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'read_allowance')
        inside = {id(n) for n in ast.walk(allowed)}
        used = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
                and n.value.id == 'brainrun' and id(n) not in inside]
        self.assertEqual(used, [], 'take the name from checkwatch')


class OneHomeTest(unittest.TestCase):
    def test_brainrun_writes_with_the_names_the_watchers_read(self):
        for name in ('PROGRESS', 'STARTED', 'STEP', 'ENDED', 'TITLES', 'PROGRESS_STEPS', 'CHECK_CMD', 'FOLDER_START', 'CLK_TCK',
                     'IMAGE', 'EVERYDAY_PROJECTS', 'OWNER_STOP', 'processes', 'started_at', 'folder_start', 'owner_stopped',
                     'read_ended', 'read_titles', 'titles_line', 'ended_line', 'DEFAULT_RUNS_ROOT', 'BUILD_INPUTS',
                     'build_inputs_changed'):
            with self.subTest(name):
                self.assertIs(getattr(brainrun, name), getattr(checkwatch, name))
        for name in ('EXPECTED_SETTINGS_FILE', 'EMPTY', 'load_expected_settings', 'expand_names', '_settings_at', '_whole_gap',
                     '_show'):
            with self.subTest(name):
                self.assertIs(getattr(brainrun, name), getattr(expected_settings, name))


if __name__ == '__main__':
    unittest.main()
