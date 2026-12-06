"""kf-close-panes (#674): close a finished helper's herdr pane 30 minutes after its work is merged (rules.md, "Finished
agents' panes close 30 minutes after the merge"). One pass over every pane; a timer runs it every 5 minutes.

    kf-close-panes          close what may close, and say of every other agent why it stays open
    kf-close-panes --dry    only say it

A pane closes only when all of this is seen to be so; whatever cannot be told leaves it open:
- It is a helper's: `kf-agent` recorded it and made its pane (KF_AGENT), and it has no now-file. Never a lead's or the owner's.
- It has finished: what `kf-wait-agent` checks, on the last report asked of it, and no command of its own still runs.
- Its work is in GitHub's main, not only in an integration branch: the commit of its DONE line, and its branch here and on
  GitHub. A helper with no commit of its own (a reviewer, research): the commit its folder was at when it started came into
  main since, or the session that started it is gone from herdr (the handoff).
- The folders it worked in have nothing uncommitted or unpushed.
- It is 30 minutes after the last of: that merge or handoff, its report, its last message.
- The owner is not in the pane, no question is open (herdr, `kf-ask`, its last message), and its input line is seen to be
  empty, twice. A pane too small to show it, when all else is so, first gets a tab of its own, without taking the focus; with
  text in it, it stays there.

How to bring a closed one back, as commands to paste: ~/.local/share/kf-run/closed-panes.log, written before it closes.
"""
import argparse
import functools
import glob
import json
import os
import re
import shlex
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

LOG = os.path.expanduser('~/.local/share/kf-run/closed-panes.log')
WAIT = 30 * 60  # seconds: the owner's time to read a pane (rules.md)
PAUSE = float(os.environ.get('KF_CLOSE_PAUSE', 2))  # seconds between the two looks at the pane
ROWS = 10  # a pane of fewer may not show its input line


class Open(Exception):
    """Why a pane stays open."""


class TooSmall(Open):
    """Its input line does not show for lack of rows."""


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


def merged_since(main, sha):
    """When a builder's work came into main."""
    ok, full = git(main.repo, 'rev-parse', '--verify', '--quiet', f'{sha}^{{commit}}')
    at = main.since(full) if ok else None
    if not at:
        raise Open('its work is not in main yet')
    return at


def belongs_since(main, record, agents):
    """When the work a helper without a commit of its own belongs to came into main, or its lead handed off: the first."""
    commit, lead, times = record.get('commit'), record.get('lead'), []
    merged = commit and commit not in dict(main.line) and main.since(commit)
    if merged and merged > board_agents.epoch(record['started']):  # else its folder was at main: it belongs to no merge
        times.append(merged)
    live = [(a.get('agent_session') or {}).get('value') for a in agents]
    said = glob.glob(os.path.expanduser(f'~/.claude/projects/*/{lead}.jsonl')) if lead else []
    if said and lead not in live and None not in live:  # gone from herdr: its last word was the handoff
        times.append(max(map(os.path.getmtime, said)))
    if not times:
        raise Open('the work it belongs to is not in main yet (or cannot be told), and the session that started it is not '
                   'known to have handed off')
    return min(times)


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
        small = (pane.get('scroll') or {}).get('viewport_rows', ROWS) < ROWS
        raise (TooSmall if small else Open)('its input line cannot be seen (a menu is open, or the pane is too small)')
    if rows != ['']:
        raise Open('something is typed in the input line')


def make_room(agent):
    """Give a pane of a few rows a tab of its own, the owner's focus and what is typed in it left as they are. herdr gives a
    pane that is not on screen its new size only at the next split or close, so one is made and closed."""
    herdr, pane = kf_compact.herdr, agent['pane_id']
    if json.loads(herdr('tab', 'get', agent['tab_id']))['result']['tab']['pane_count'] < 2:
        raise Open('its input line cannot be seen, and its tab has no more room')
    herdr('pane', 'move', pane, '--new-tab', '--label', agent['name'], '--no-focus')
    spare = json.loads(herdr('pane', 'split', '--pane', pane, '--direction', 'down', '--no-focus'))['result']['pane']['pane_id']
    herdr('pane', 'close', spare)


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


def note_down(agent, argv):
    """Log how to bring the pane back, before it closes."""
    argv = re.sub(r'\0(--resume|-r)\0[^\0]*|\0(--continue|-c)(?=\0|$)', '', '\0'.join(['', *argv])).split('\0')[1:]
    name, folder = agent['name'], shlex.quote(agent['cwd'].removesuffix(' (deleted)'))  # herdr's word for a folder that is gone
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, 'a') as f:
        f.write(f"{kf_state.iso(time.time())} closed {name}. To bring it back, in a herdr pane:\n"
                f"  mkdir -p {folder}; p=$(herdr pane split --current --direction down --cwd {folder} --env KF_AGENT={name} --no-focus"
                " | python3 -Ic 'import json,sys; print(json.load(sys.stdin)[\"result\"][\"pane\"][\"pane_id\"])')\n"
                f'  herdr agent start {name} --kind claude --pane "$p" -- {shlex.join([*argv, "--resume", agent["agent_session"]["value"]])}\n')


# --- the answer

def check(agent, main, agents, dry):
    """The claude arguments of a helper whose pane may close now; raises Open with why it stays open."""
    name, notes = agent.get('name'), kf_state.NOTES
    record = kf_agent_record.read(notes, name) if name else None
    if not record:
        raise Open('not a helper kf-agent started')
    if kf_now.read(notes, name):
        raise Open('not a helper only: it leads (it has a now-file)')
    argv, small = claude_of(agent), False
    try:
        pane_free(agent)
    except TooSmall:
        small = True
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
    if sha:
        ready = merged_since(main, sha)
        newer_work(main, what)
    else:
        ready = belongs_since(main, record, agents)
    active = kf_wait_agent.transcript(sid)['active']
    left = max(ready, active, os.path.getmtime(report)) + WAIT - time.time()
    if left > 0:
        raise Open(f'closes in {int(left // 60) + 1} min')
    if dry:
        return argv
    if small:
        make_room(agent)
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
    try:
        agents = json.loads(kf_compact.herdr('agent', 'list'))['result']['agents']
    except kf_compact.Refused as why:
        print(f'kf-close-panes: {why}', file=sys.stderr)
        return 1
    for agent in agents:
        name = agent.get('name') or agent.get('pane_id')
        try:
            argv = check(agent, github, agents, a.dry)
            if not a.dry:
                note_down(agent, argv)
                kf_compact.herdr('pane', 'close', agent['pane_id'])
            print(f"{name}: {'would close' if a.dry else 'closed'}")
        except (Open, kf_compact.Refused) as why:
            print(f'{name}: stays open: {why}')
        except Exception as ex:  # noqa: BLE001  (an unforeseen answer of herdr's, git's or a transcript's closes nothing)
            print(f'{name}: stays open: cannot tell: {ex!r}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
