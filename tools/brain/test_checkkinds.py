"""One list of check kinds (retro of 2026-11-30): a new kind reaches every tool that reads a check folder.

#271 added the full check while checkpage, fixing and caselog each kept their own copy of the kinds, so the Speed Check
page refused a full check and caselog never counted a full check's pass. These tests fail when a tool spells a kind itself
or when a reader of check folders leaves a kind out."""
import ast
import glob
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import caselog  # noqa: E402
import checkkinds  # noqa: E402
import checkpage  # noqa: E402


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        json.dump(data, f)


class OneHomeTest(unittest.TestCase):
    def test_no_tool_spells_a_kind_itself(self):
        found = []
        for path in sorted(glob.glob(os.path.join(HERE, '*.py'))):
            name = os.path.basename(path)
            if name.startswith('test_') or name == 'checkkinds.py':
                continue
            with open(path) as f:
                tree = ast.parse(f.read(), path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and node.value in checkkinds.NAMES:
                    found.append(f'{name}:{node.lineno} {node.value!r}')
        self.assertEqual(found, [], 'use checkkinds.QUICK / FULL / DRILL instead')


class ReadersTest(unittest.TestCase):
    def test_the_page_shows_every_kind(self):
        with tempfile.TemporaryDirectory() as root:
            for kind in checkkinds.NAMES:
                folder = os.path.join(root, kind.replace(' ', '-'))
                write_json(os.path.join(folder, 'meta.json'), {'kind': kind, 'started': '2026-11-30T00:00:00Z'})
                self.assertEqual(checkpage.load(folder)['meta']['kind'], kind)

    def test_a_passed_full_check_is_a_last_good_check(self):
        with tempfile.TemporaryDirectory() as root:
            write_json(os.path.join(root, '2026-11-29T000000Z-full-check', 'meta.json'),
                       {'kind': checkkinds.FULL, 'verdict': 'pass', 'started': '2026-11-29T00:00:00Z'})
            mine = os.path.join(root, '2026-11-30T000000Z-quick-check')
            write_json(os.path.join(mine, 'meta.json'), {'kind': checkkinds.QUICK, 'started': '2026-11-30T00:00:00Z'})
            folder = os.path.join(mine, 'evidence', '01-x')
            os.makedirs(folder)
            name, meta = caselog.last_good_check(folder)
            self.assertEqual(name, '2026-11-29T000000Z-full-check')

    def test_a_drill_down_is_never_a_last_good_check(self):
        with tempfile.TemporaryDirectory() as root:
            write_json(os.path.join(root, '2026-11-29T000000Z-drill-down', 'meta.json'),
                       {'kind': checkkinds.DRILL, 'verdict': 'pass', 'started': '2026-11-29T00:00:00Z'})
            mine = os.path.join(root, '2026-11-30T000000Z-quick-check')
            write_json(os.path.join(mine, 'meta.json'), {'kind': checkkinds.QUICK, 'started': '2026-11-30T00:00:00Z'})
            folder = os.path.join(mine, 'evidence', '01-x')
            os.makedirs(folder)
            self.assertEqual(caselog.last_good_check(folder), (None, None))


if __name__ == '__main__':
    unittest.main()
