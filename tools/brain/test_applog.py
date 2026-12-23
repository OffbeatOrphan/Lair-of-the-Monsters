"""The app's log (src/utils/appLog.ts, #1127) as these tools read it. With Detailed log on, as in every test copy, the app
takes only keys, what follows an address's `?` and the archive password in a release name's `{{...}}` out of its lines:
every captured log is put through the app's own cleaning here, and the tools must read the same from it, with `{{***}}`
where a password was. With it off, as the everyday app comes, its requests can still be counted.

    python3 -I -m unittest discover -s tools/brain -p 'test_applog.py'
"""
import datetime
import glob
import json
import os
import re
import subprocess
import unittest

import brainreport as br
import clues
import diagnosis
import everydayuse
import fullcheck
import livefeed
from test_everydayuse import START, EverydayDocker, download, search

HERE = os.path.dirname(os.path.abspath(__file__))
LOGS = sorted(glob.glob(os.path.join(HERE, 'fixtures', '**', 'logs', 'kaijuflow-test.log'), recursive=True))
INSTALL_KEY = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?=:(?:movie|series):)')
BRACED = re.compile(r'\{\{([^{}\n]+)\}\}')  # an archive password in a release name
CAPTURED_PASSWORDS = {'AWz5gQtSzA', 'px10ucgTNnSKmOJtq'}  # the ones in the captured logs
SCRIPT = """
import { bindDetailedLog, cleanLog, keepOutOfLog } from './src/utils/appLog.ts';
let s = ''; for await (const c of process.stdin) s += c;
const { detailed, installKeys, texts } = JSON.parse(s);
keepOutOfLog(() => ({ settings: { indexers: [{ apiKey: 'stand-in' }] }, installKeys }));
bindDetailedLog(() => detailed);
console.log(JSON.stringify(texts.map(cleanLog)));
"""


def as_the_app_writes(texts, detailed):
    """`texts` as the app's log gets them, by the app's own code; the install keys in them are its saved ones."""
    keys = sorted({k for t in texts for k in INSTALL_KEY.findall(t)})
    r = subprocess.run(['node', '--import', 'tsx', '--input-type=module', '-e', SCRIPT], cwd=os.path.dirname(os.path.dirname(HERE)),
                       input=json.dumps({'detailed': detailed, 'installKeys': keys, 'texts': texts}), capture_output=True, text=True, timeout=120, check=False)
    if r.returncode != 0:
        raise RuntimeError(f"the app's cleaning could not run (npm ci at the root first): {r.stderr.strip()[-600:]}")
    return json.loads(r.stdout)


def braced_masked(text):
    """`text` with each archive password as the app writes it, and nothing else changed."""
    return BRACED.sub('{{***}}', text)


def what_is_read(text):
    """What each tool takes from a log's lines, one entry per reader."""
    lines = text.splitlines()

    def found(pattern, *groups):
        return [tuple(m.group(*groups) if len(groups) > 1 else (m.group(*groups),)) for line in lines for m in [pattern.search(line)] if m]
    grabs = [line for line in lines if clues.GRAB.search(line)]
    keys = [m.group(1).split(':', 1)[1] for line in lines for m in [clues.SESSION_KEY.search(line)] if m]
    return {
        'brainreport: the step lines': br.parse_step_lines(text),
        'clues: each grab, to the stand-in or past it': [bool(clues.STANDIN_LINK.match(clues.GRAB.search(line).group(1))) for line in grabs],
        'clues: whose play a line is': keys,
        "clues: a title's own lines": [len(clues.own_lines(lines, ':' + k)) for k in sorted(set(keys))],
        'clues: the press of a list entry': [k.split(':', 1)[-1] for (k,) in found(clues.USER_PICK_KEY, 1)],
        'clues: why a check blocked a Source': found(clues.BLOCK_LINE, 1, 2),
        'clues: releases cut from a search': found(clues.CUT_RELEASE, 1),
        "clues: the Walk's rows": found(clues.WALK_ROW, 1),
        "clues: AltMount's answers": found(clues.KF_ANSWER, 1),
        'clues: the refused key': [clues.BAD_KEY in line for line in lines],
        'diagnosis: why a play failed': found(diagnosis.FAILED_LINE, 'a', 'b'),
        'fullcheck: the Head start': found(fullcheck.HEAD_LINE, 2, 3),
        'livefeed: the step lines and the Distributor': found(livefeed.STEP_LINE, 1) + found(livefeed.DISTRIBUTOR_LINE, 1),
    }


class DetailedLogOn(unittest.TestCase):
    def test_every_captured_log_reads_the_same_once_the_app_cleans_it(self):
        texts = []
        for path in LOGS:
            with open(path, errors='replace') as f:
                texts.append(f.read())
        self.assertGreater(len(texts), 30)
        self.assertEqual({p for t in texts for p in BRACED.findall(t)}, CAPTURED_PASSWORDS)
        for path, before, after in zip(LOGS, texts, as_the_app_writes(texts, True)):
            self.assertIsNone(INSTALL_KEY.search(after), path)
            self.assertEqual(BRACED.findall(after), ['***'] * len(BRACED.findall(before)), path)
            for password in CAPTURED_PASSWORDS:
                self.assertFalse(password in after, f'{path} still holds {password}')
            was, now = what_is_read(braced_masked(before)), what_is_read(after)
            for reader in was:
                with self.subTest(log=os.path.relpath(path, HERE), reader=reader):
                    self.assertEqual(now[reader], was[reader])
        self.assertTrue(any(what_is_read(t)['brainreport: the step lines'] for t in texts))


class DetailedLogOff(unittest.TestCase):
    def test_the_everyday_apps_requests_are_counted_the_same(self):
        since = datetime.datetime(2026, 12, 2, 0, 0, tzinfo=datetime.timezone.utc)
        log = START + search('2026-12-02T10:00:00', tag='[KAIJU-STEP] ') + download('2026-12-02T10:00:02') + download('2026-12-02T10:00:03', 'api.drunkenslug.com')
        [cleaned] = as_the_app_writes([log], False)
        self.assertNotIn('apikey', cleaned)
        self.assertNotIn('tt1', cleaned)
        got = [everydayuse.read_use(EverydayDocker(log=text), since, ('ninjacentral', 'drunkenslug')) for text in (log, cleaned)]
        self.assertEqual([r[:2] for r in got[0][0]], [('ninjacentral', 'search'), ('ninjacentral', 'download'), ('drunkenslug', 'download')])
        self.assertEqual(got[1], got[0])


if __name__ == '__main__':
    unittest.main()
