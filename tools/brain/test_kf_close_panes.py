"""Tests for `kf-close-panes` (#674): a finished helper's pane closes 30 minutes after its work is in main, and any other
pane stays open. The real command runs against a made-up herdr (its answers' layout: herdr on Brain, 2026-12-06), sample
transcripts, a real process for each pane and a real git repo whose "GitHub" is a folder. No herdr, no network.

    python3 -I -m unittest discover -s tools/brain -p 'test_kf_close_panes.py'
"""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

import kf_agent_record
import kf_state

HERE = os.path.dirname(os.path.abspath(__file__))
SID, LEAD = '00000674-aaaa-bbbb-cccc-000000000674', '00000674-aaaa-bbbb-cccc-00000000lead'
RULE = '─' * 60
MIN = 60
HERDR = '''#!/usr/bin/env python3
import json, os, sys
home = os.environ['HOME']
with open(home + '/herdr.json') as f:
    panes = json.load(f)
what, arg = sys.argv[1:3], sys.argv[3:]
def say(**result):
    print(json.dumps({'result': result}))
def fail(code):
    print(json.dumps({'error': {'code': code}}), file=sys.stderr)
    sys.exit(1)
if what == ['agent', 'list']:
    say(agents=panes)
elif what == ['agent', 'get']:
    found = [p for p in panes if p['name'] == arg[0]]
    say(agent=found[0]) if found else fail('agent_not_found')
else:
    pane = next((p for p in panes if p['pane_id'] in arg), None) or fail('pane_not_found')
    if what == ['pane', 'get']:
        say(pane={k: v for k, v in pane.items() if k != 'name'})
    elif what == ['pane', 'process-info']:
        say(process_info={'foreground_processes': [{'name': 'claude', 'pid': pane['pid'], 'argv': pane['argv']}]})
    elif what == ['pane', 'read']:
        looks = pane['screens']
        print(looks[0])
        if looks[1:]:
            looks.pop(0)
    elif what == ['pane', 'close']:
        panes.remove(pane)
    with open(home + '/herdr.json', 'w') as f:
        json.dump(panes, f)
'''


def screen(typed=''):
    return f'DONE\r\n{RULE}\r\n❯\xa0{typed}\r\n{RULE}\r\n  footer'


class Case(unittest.TestCase):
    """A builder, fix-812, whose work was merged into main 40 minutes ago, 50 minutes after it finished."""

    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix='kf-close-panes-'))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.env = dict(os.environ, HOME=self.home, PATH=f'{self.home}/bin:{os.environ["PATH"]}', KF_CLOSE_PAUSE='0',
                        GIT_CONFIG_GLOBAL='/dev/null', **{f'GIT_{who}_{what}': 'test@example.invalid'
                                                          for who in ('AUTHOR', 'COMMITTER') for what in ('NAME', 'EMAIL')})
        for name in ('CLAUDE_CODE_SESSION_ID', 'HERDR_BIN_PATH', 'KF_AGENT'):
            self.env.pop(name, None)
        os.chmod(self.write('bin/herdr', HERDR), 0o755)
        self.notes = f'{self.home}/kaijuflow-notes'
        self.report = f'{self.notes}/fix-812/report.md'
        self.wt, self.lantern = f'{self.home}/code/wt-812', f'{self.home}/code/lantern'
        self.github()
        self.panes = []
        self.pane('fix-812', SID, self.wt)
        self.talk()
        self.record()
        self.say(f'Built it.\n\nDONE fix-812 {self.sha}\n')

    def write(self, path, text, ago=0):
        path = os.path.join(self.home, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)
        os.utime(path, (time.time() - ago,) * 2)
        return path

    # --- git and its GitHub

    def git(self, *argv, cwd=None, ago=90 * MIN):
        at = f'{int(time.time() - ago)} +0000'
        return subprocess.run(['git', *argv], cwd=cwd or self.wt, check=True, capture_output=True, text=True,
                              env=dict(self.env, GIT_COMMITTER_DATE=at, GIT_AUTHOR_DATE=at)).stdout.strip()

    def github(self):
        self.git('init', '-q', '--bare', '-b', 'main', f'{self.home}/github.git', cwd=self.home)
        self.git('init', '-q', '-b', 'main', self.lantern, cwd=self.home)
        self.git('remote', 'add', 'origin', f'{self.home}/github.git', cwd=self.lantern)
        self.write(f'{self.lantern}/package.json', '{"scripts": {}}')
        self.git('add', '-A', cwd=self.lantern)
        self.git('commit', '-q', '-m', 'start', cwd=self.lantern, ago=300 * MIN)
        self.git('push', '-q', 'origin', 'main', cwd=self.lantern)
        self.git('worktree', 'add', '-q', '-b', 'fix-812', self.wt, cwd=self.lantern)
        self.sha = self.commit()
        self.merge(ago=40 * MIN)

    def commit(self, push=True):
        self.git('commit', '-q', '--allow-empty', '-m', 'work')
        if push:
            self.git('push', '-q', 'origin', 'HEAD')
        return self.git('rev-parse', 'HEAD')

    def merge(self, branch='fix-812', into='main', ago=40 * MIN):
        """What a merge on GitHub does: only GitHub's side moves."""
        there = tempfile.mkdtemp(dir=self.home)
        self.git('clone', '-q', f'{self.home}/github.git', there, cwd=self.home)
        self.git('switch', '-q', *([into] if into == 'main' else ['-c', into]), cwd=there)
        self.git('merge', '-q', '--no-ff', '-m', f'Merge {branch}', f'origin/{branch}', cwd=there, ago=ago)
        self.git('push', '-q', 'origin', into, cwd=there)

    def unmerge(self):
        """GitHub's main as it was before the work came in."""
        self.git('push', '-q', '-f', 'origin', 'main', cwd=self.lantern)

    # --- herdr and the session

    def pane(self, name, sid, cwd, kf_agent=True, **facts):
        p = subprocess.Popen(['sleep', '60'], env={'PATH': os.environ['PATH'], **({'KF_AGENT': name} if kf_agent else {})})
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.panes.append({'name': name, 'agent': 'claude', 'pane_id': f'w7:p{len(self.panes)}', 'agent_status': 'done',
                           'agent_session': {'value': sid}, 'cwd': cwd, 'focused': False, 'scroll': {'offset_from_bottom': 0},
                           'pid': p.pid, 'argv': ['claude', '--model', 'opus', '--effort', 'high'], 'screens': [screen()], **facts})

    def talk(self, *entries, prompt='Fix it. End with `DONE <branch> <sha>`.', sid=SID):
        """The session's transcript: its prompt 120 minutes ago, its last message 90 minutes ago, then `entries`."""
        lines = [{'type': who, 'timestamp': kf_state.iso(time.time() - ago * MIN),
                  'message': {'content': text if who == 'user' else [{'type': 'text', 'text': text}]}}
                 for ago, who, text in [(120, 'user', prompt), (90, 'assistant', 'All done.'), *entries]]
        self.write(f'.claude/projects/-wt/{sid}.jsonl', ''.join(json.dumps(x) + '\n' for x in lines), ago=50 * MIN)

    def record(self, name='fix-812', **facts):
        kf_agent_record.write(self.notes, {'name': name, 'ticket': 812, 'report': self.report, 'cwd': self.wt,
                                           'started': kf_state.iso(time.time() - 120 * MIN), **facts})

    def say(self, text, ago=90 * MIN):
        self.write(self.report, text, ago)

    # --- the command

    def run_it(self, *argv):
        """The panes it closed."""
        with open(f'{self.home}/herdr.json', 'w') as f:
            json.dump(self.panes, f)
        done = subprocess.run([f'{HERE}/kf-close-panes', '--repo', self.lantern, *argv], env=self.env, cwd=self.home,
                              capture_output=True, text=True, timeout=30)
        self.out = done.stdout + done.stderr
        self.assertEqual(done.returncode, 0, self.out)
        with open(f'{self.home}/herdr.json') as f:
            left = [p['name'] for p in json.load(f)]
        return [p['name'] for p in self.panes if p['name'] not in left]

    def closes(self):
        self.assertEqual(self.run_it(), ['fix-812'], self.out)

    def stays(self, why):
        self.assertEqual(self.run_it(), [], self.out)
        self.assertIn(why, self.out)


class Builder(Case):
    def test_its_pane_closes_30_minutes_after_the_merge(self):
        self.closes()

    def test_not_sooner(self):
        self.unmerge()
        self.merge(ago=28 * MIN)
        self.stays('closes in 2 min')

    def test_the_time_is_the_merges_also_when_main_moves_on(self):
        self.git('switch', '-q', '-c', 'next-813', 'origin/main')
        self.commit()
        self.git('switch', '-q', 'fix-812')
        self.merge('next-813', ago=5 * MIN)
        self.closes()

    def test_merged_into_an_integration_branch_is_not_merged(self):
        self.unmerge()
        self.merge(into='lamps-800')
        self.stays('not in main yet')
        self.merge('lamps-800', ago=10 * MIN)
        self.stays('closes in 20 min')

    def test_its_branch_and_worktree_tidied_after_the_merge(self):
        self.git('worktree', 'remove', self.wt, cwd=self.lantern)
        self.git('branch', '-D', 'fix-812', cwd=self.lantern)
        self.git('push', '-q', 'origin', ':fix-812', cwd=self.lantern)
        self.closes()


if __name__ == '__main__':
    unittest.main()
