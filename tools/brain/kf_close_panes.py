"""kf-close-panes (#674)"""
import argparse
import functools
import glob
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import board_agents  # noqa: E402
import kf_agent_record  # noqa: E402
import kf_compact  # noqa: E402
import kf_now  # noqa: E402
import kf_state  # noqa: E402
import kf_wait_agent  # noqa: E402
from kf_wait_agent import git  # noqa: E402

WAIT = 30 * 60  # seconds: the owner's time to read a pane (rules.md)
PAUSE = float(os.environ.get('KF_CLOSE_PAUSE', 2))  # seconds between the two looks at the pane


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


def newer_work(main, branch):
    """Raises Open when the branch, here or on GitHub, has gone on past what is in main."""
    ok, said = git(main.repo, 'ls-remote', 'origin', f'refs/heads/{branch}')
    if not ok:
        raise Open('GitHub did not say where its branch is')
    here = git(main.repo, 'rev-parse', '--verify', '--quiet', f'refs/heads/{branch}')[1]
    if not all(main.since(tip) for tip in (*said.split()[:1], *here.split())):
        raise Open(f'{branch} has newer work that is not in main')


def folders_saved(main, folders):
    """Raises Open unless every checkout it worked in is clean and its commit is on GitHub. One that is gone holds nothing."""
    for folder in sorted({f for f in folders if f and os.path.isdir(f)}):
        ok, said = git(folder, '--no-optional-locks', 'status', '--porcelain')
        if not ok or said:
            raise Open(f'{folder} has work that is not committed' if ok else f'git cannot read {folder}')
        if git(folder, 'rev-list', '--count', 'HEAD', '--not', '--remotes=origin', main.tip) != (True, '0'):
            raise Open(f'{folder} has a commit that is not pushed')


# --- the pane

def claude_of(agent):
    """The arguments of the claude running in a pane `kf-agent` made for this agent (it sets KF_AGENT there)."""
    info = json.loads(kf_compact.herdr('pane', 'process-info', '--pane', agent['pane_id']))['result']['process_info']
    found = [p for p in info['foreground_processes'] if p['name'] == 'claude']
    if len(found) != 1:
        raise Open('cannot tell: no claude runs in front in its pane')
    with open(f"/proc/{found[0]['pid']}/environ", 'rb') as f:
        if f"KF_AGENT={agent['name']}".encode() not in f.read().split(b'\0'):
            raise Open('not a helper: kf-agent did not make this pane')
    return found[0]['argv'][1:]


def pane_free(agent):
    """Raises Open unless the pane still holds the same idle session, the owner is not in it, nothing is asked of them and
    its input line is seen to be empty."""
    s = {'pane': agent['pane_id'], 'session': agent['agent_session']['value']}
    if not s['session']:
        raise Open('cannot tell which session is in it')
    pane, status = kf_compact.pane_of(s), kf_compact.status(s)
    if status not in ('idle', 'done'):
        raise Open(f'herdr says it is {status}')
    if pane.get('focused') is not False:
        raise Open('the owner is in it')
    if (pane.get('tokens') or {}).get('ask'):
        raise Open('it shows a question to the owner')
    screen = kf_compact.screen_of(s)
    rows, box = kf_compact.input_rows(screen), kf_compact.box_rows(screen)
    if rows is None or '↑' in box[0]:
        raise Open('its input line cannot be seen (a menu is open, or the pane is too small)')
    if rows != ['']:
        raise Open('something is typed in the input line')


def last_words(sid):
    """The last message the session wrote."""
    words = ''
    for path in glob.glob(os.path.expanduser(f'~/.claude/projects/*/{sid}.jsonl')):
        for line in kf_wait_agent.read(path).split('\n'):
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get('type') == 'assistant' and not entry.get('isSidechain'):
                words = '\n'.join(p['text'] for p in entry['message']['content'] if p.get('type') == 'text') or words
    return words


# --- the answer

def check(agent, main):
    """The claude arguments of a helper whose pane may close now; raises Open with why it stays open."""
    name, notes = agent.get('name'), kf_state.NOTES
    record = kf_agent_record.read(notes, name) if name else None
    if not record:
        raise Open('not a helper kf-agent started')
    if kf_now.read(notes, name):
        raise Open('not a helper only: it leads (it has a now-file)')
    argv = claude_of(agent)
    pane_free(agent)
    sid = agent['agent_session']['value']
    report = ([record['report']] + board_agents.asked(agent, record, board_agents.TRANSCRIPTS))[-1]
    if not report:
        raise Open('it has no report')
    answer, reasons = kf_wait_agent.look(name, report, [], False, time.time(), {})
    if answer != kf_wait_agent.FINISHED:
        raise Open(f"{'; '.join(reasons)} ({report})")
    running, _ = kf_wait_agent.background(sid)
    if running:
        raise Open(f'a command it started is still running: {running[0]}')
    if re.search(r'\?[\s*_`)"]*$', last_words(sid), re.M):
        raise Open('its last message asks something')
    _, what, sha = kf_agent_record.says(kf_wait_agent.read(report))
    main = main()
    folders_saved(main, (record['cwd'], agent.get('cwd'), agent.get('foreground_cwd')))
    ready = merged_since(main, what, sha)
    newer_work(main, what)
    active = kf_wait_agent.transcript(sid)['active']
    left = max(ready, active, os.path.getmtime(report)) + WAIT - time.time()
    if left > 0:
        raise Open(f'closes in {int(left // 60) + 1} min')
    time.sleep(PAUSE)
    pane_free(agent)  # the last thing before it closes
    return argv


def main(argv=None):
    ap = argparse.ArgumentParser(prog='kf-close-panes', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dry', action='store_true', help='close nothing, say what it would do')
    ap.add_argument('--repo', default=kf_state.REPO_DIR, help='another checkout (for a test)')
    a = ap.parse_args(argv)
    kf_state.REPO_DIR = a.repo
    github = functools.cache(lambda: Main(a.repo))
    for agent in json.loads(kf_compact.herdr('agent', 'list'))['result']['agents']:
        name = agent.get('name') or agent.get('pane_id')
        try:
            check(agent, github)
            if not a.dry:
                kf_compact.herdr('pane', 'close', agent['pane_id'])
            print(f"{name}: {'would close' if a.dry else 'closed'}")
        except (Open, kf_compact.Refused) as why:
            print(f'{name}: stays open: {why}')
        except Exception as ex:  # noqa: BLE001  (an unforeseen answer of herdr's, git's or a transcript's closes nothing)
            print(f'{name}: stays open: cannot tell: {ex!r}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
