"""kf-close-panes (#674)"""
import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import kf_agent_record  # noqa: E402
import kf_compact  # noqa: E402
import kf_state  # noqa: E402
import kf_wait_agent  # noqa: E402
from kf_wait_agent import git  # noqa: E402

WAIT = 30 * 60  # seconds: the owner's time to read a pane (rules.md)


class Open(Exception):
    """Why a pane stays open."""


class Main:
    """GitHub's main, asked once a run; a merge made there is fetched, moving no branch here."""

    def __init__(self, repo):
        self.repo = repo
        ok, said = git(repo, 'ls-remote', 'origin', 'refs/heads/main')
        self.tip = said.split()[0] if ok and said else None
        if not self.tip:
            raise Open('GitHub did not say where main is')
        if not git(repo, 'cat-file', '-e', f'{self.tip}^{{commit}}')[0] and not git(
                repo, 'fetch', '-q', '--no-tags', '--no-write-fetch-head', '--no-auto-maintenance', '--refmap=', 'origin', 'refs/heads/main')[0]:
            raise Open("GitHub's main could not be fetched")
        ok, said = git(repo, 'log', '--first-parent', '--format=%H %ct', self.tip)
        if not ok:
            raise Open("GitHub's main could not be read")
        self.line = [(sha, int(at)) for sha, at in (row.split() for row in said.splitlines())]  # newest first

    def since(self, commit):
        """When a commit came into main: the time of the first merge there that holds it; None when it is not in main."""
        if commit in dict(self.line):
            return dict(self.line)[commit]
        ok, said = git(self.repo, 'rev-list', '--ancestry-path', self.tip, f'^{commit}')
        holds = set(said.split()) if ok else ()
        return min((at for sha, at in self.line if sha in holds), default=None)


def merged_since(main, branch, sha):
    """When a builder's work came into main."""
    ok, full = git(main.repo, 'rev-parse', '--verify', '--quiet', f'{sha}^{{commit}}')
    at = main.since(full) if ok else None
    if not at:
        raise Open('its work is not in main yet')
    return at


def check(agent, notes, main):
    """Raises Open when the agent's pane has to stay open."""
    name, sid = agent['name'], agent['agent_session']['value']
    record = kf_agent_record.read(notes, name)
    report = record['report']
    answer, reasons = kf_wait_agent.look(name, report, [], False, time.time(), {})
    if answer != kf_wait_agent.FINISHED:
        raise Open('; '.join(reasons))
    _, what, sha = kf_agent_record.says(kf_wait_agent.read(report))
    ready = merged_since(main(), what, sha)
    left = ready + WAIT - time.time()
    if left > 0:
        raise Open(f'closes in {int(left // 60) + 1} min')


def main(argv=None):
    ap = argparse.ArgumentParser(prog='kf-close-panes', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--repo', default=kf_state.REPO_DIR, help='another checkout (for a test)')
    a = ap.parse_args(argv)
    kf_state.REPO_DIR = a.repo
    agents = json.loads(kf_compact.herdr('agent', 'list'))['result']['agents']
    for agent in agents:
        try:
            check(agent, kf_state.NOTES, lambda: Main(a.repo))
            kf_compact.herdr('pane', 'close', agent['pane_id'])
            print(f"{agent['name']}: closed")
        except Open as why:
            print(f"{agent['name']}: stays open: {why}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
