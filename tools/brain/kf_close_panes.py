"""kf-close-panes (#674): close a finished helper's herdr pane at once (rules.md, "Finished agents' panes close at once").
One pass over every pane; a timer runs it every minute.

    kf-close-panes                    close what may close, and say of every other agent why it stays open
    kf-close-panes --dry              only say it
    kf-close-panes --for-owner NAME   what that helper has for the owner, whole (its lead runs it, and tells them)
    kf-close-panes --read NAME        the owner has read or answered what a closed helper left on the status board

A pane closes only when all of this is seen to be so; whatever cannot be told leaves it open:
- It is a helper's: `kf-agent` recorded it and made its pane (KF_AGENT), and it has no now-file. Never a lead's or the owner's.
- It has finished: what `kf-wait-agent` checks, on the last report asked of it, and no command of its own still runs.
- Its work is merged on GitHub: the commit of its DONE line, and its branch here and on GitHub, are in main or in its spec's
  integration branch (the branch of an open PR into main that closes its ticket). A helper with no commit of its own (a
  reviewer, research): the commit its folder was at when it started came in there since, or its lead handed off.
- The folders it worked in have nothing uncommitted or unpushed.
- Its lead, the session that started it, is done with it: it ended a turn after the last of that merge, the report and the
  helper's last message, so it could have sent the helper on; or it is gone from herdr (the handoff).
- What it has for the owner is passed on (below).
- The owner is not in the pane, and its input line is seen to be empty, twice. A pane too small to show it, when all else is
  so, first gets a tab of its own, without taking the focus; with text in it, it stays there.

No pane stays open to be read (the owner, 2026-12-06). What a helper has for the owner is its report's "For the owner"
(kf_wait_agent.for_owner), its last message when that asks something, and a red line (`kf-ask`) on its pane. Passed on means
each line of it stands in what its lead was given (`kf-wait-agent`'s answer, the report, --for-owner), and the lead ended a
turn after it. A lead that was not given it gets a short message to run --for-owner, typed only into a quiet session's empty
input line; never while a question to the owner is open there, the owner paused it or is in its pane, or a compact of it is on
its way (the helper's pane waits). With the lead gone, or its pane too small for that message, it goes on the status board,
with a `kf-alert` when it asks something.

What was passed on and where, and how to bring a closed one back, as commands to paste: ~/.local/share/kf-run/closed-panes.log,
written before it closes. Its record keeps its session, so that `kf-wait-agent` still finds its transcript.
"""
import argparse
import functools
import glob
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import apprepo  # noqa: E402
import board_agents  # noqa: E402
import kf_agent_record  # noqa: E402
import kf_compact  # noqa: E402
import kf_now  # noqa: E402
import kf_state  # noqa: E402
import kf_wait_agent  # noqa: E402
from kf_wait_agent import git  # noqa: E402

LOG = os.path.expanduser('~/.local/share/kf-run/closed-panes.log')
ALERT = os.path.expanduser('~/.local/bin/kf-alert')
BOARD = kf_state.FOR_OWNER
OURS = kf_compact.CLOSES  # how its message to a lead starts
AGAIN = 10 * 60  # seconds before a lead that ended a turn without doing what it says gets it again
PAUSE = float(os.environ.get('KF_CLOSE_PAUSE', 2))  # seconds between the two looks at the pane
ROWS = 10  # a pane of fewer may not show its input line


class Open(Exception):
    """Why a pane stays open."""


class TooSmall(Open):
    """Its input line does not show for lack of rows."""


class Branch:
    """A branch as it is on GitHub. A merge made there is fetched, moving no branch here."""

    def __init__(self, repo, name, tip):
        self.repo, self.tip = repo, tip
        if not git(repo, 'cat-file', '-e', f'{tip}^{{commit}}')[0] and not git(
                repo, 'fetch', '-q', '--no-tags', '--no-write-fetch-head', '--no-auto-maintenance', '--refmap=', 'origin', f'refs/heads/{name}')[0]:
            raise Open(f"GitHub's {name} could not be fetched")
        ok, said = git(repo, 'log', '--first-parent', '--format=%H %ct', tip)
        if not ok:
            raise Open(f"GitHub's {name} could not be read")
        self.line = {sha: int(at) for sha, at in (row.split() for row in said.splitlines())}  # newest first
        # a merge made here reaches GitHub only when it is pushed, after its tests
        said = git(repo, 'log', '-g', '--date=unix', '--format=%H %gd %gs', f'refs/remotes/origin/{name}')[1]
        self.pushed = [(int(at), sha) for sha, at in re.findall(r'^(\w+) \S+@\{(\d+)\} update by push$', said, re.M)]

    def since(self, commit):
        """When a commit came into the branch on GitHub; None when it is not in it."""
        ok, said = git(self.repo, 'rev-list', '--ancestry-path', self.tip, f'^{commit}')
        holds = {commit, *said.split()} if ok else set()
        merged = self.line.get(commit) or min((at for sha, at in self.line.items() if sha in holds), default=None)
        return merged and max(merged, min((at for at, sha in self.pushed if sha in holds), default=0))


class GitHub:
    """What GitHub says, asked once a run."""

    def __init__(self, repo):
        self.repo = repo
        ok, said = git(repo, 'ls-remote', '--heads', 'origin')
        self.heads = {ref.removeprefix('refs/heads/'): sha for sha, ref in (row.split() for row in said.splitlines())} if ok else {}
        if 'main' not in self.heads:
            raise Open('GitHub did not say where main is')
        self.branch = functools.cache(lambda name: Branch(repo, name, self.heads[name]))

    @functools.cached_property
    def prs(self):
        done = subprocess.run(['gh', 'pr', 'list', '--state', 'open', '--base', 'main', '--limit', '100', '--json',
                               'headRefName,body,closingIssuesReferences'], cwd=self.repo, capture_output=True, text=True, timeout=30)
        if done.returncode:
            raise Open('GitHub did not say which PRs are open')
        return json.loads(done.stdout)

    def places(self, ticket, own=None):
        """Where a helper's work is merged: main, then its spec's integration branch, never its `own` branch."""
        yield self.branch('main')
        for pr in self.prs if ticket else ():
            name = pr['headRefName']
            if name != own and name in self.heads and ticket in apprepo.tickets_of(pr, kf_state.repos()):
                yield self.branch(name)


def merged_since(github, ticket, branch, sha):
    """When a builder's work was merged. Raises Open when it is not, or its branch, here or on GitHub, has gone on since."""
    def since(commit):
        return next(filter(None, (place.since(commit) for place in github.places(ticket, branch))), None)
    ok, full = git(github.repo, 'rev-parse', '--verify', '--quiet', f'{sha}^{{commit}}')
    at = since(full) if ok else None
    if not at:
        raise Open('its work is not merged yet')
    here = git(github.repo, 'rev-parse', '--verify', '--quiet', f'refs/heads/{branch}')[1]
    if not all(since(tip) for tip in {github.heads.get(branch), *here.split()} - {None, full}):
        raise Open(f'{branch} has newer work that is not merged')
    return at


def belongs_since(github, record, gone):
    """When the work a helper without a commit of its own belongs to was merged; 0 when its lead handed off before that."""
    commit, started = record.get('commit'), board_agents.epoch(record['started'])
    for place in github.places(record.get('ticket')) if commit else ():
        if commit in place.line:  # its folder was at that branch itself: it belongs to no merge into it
            break
        if (place.since(commit) or 0) > started:
            return place.since(commit)
    if not gone:
        raise Open('the work it belongs to is not merged yet (or cannot be told), and its lead is not known to have handed off')
    return 0


def folders_saved(github, folders):
    """Raises Open unless every checkout it worked in is clean and its commit is on GitHub. One that is gone holds nothing."""
    for folder in sorted({f for f in folders if f and os.path.isdir(f)}):
        ok, said = git(folder, '--no-optional-locks', 'status', '--porcelain')
        if not ok or said:
            raise Open(f'{folder} has work that is not committed' if ok else f'git cannot read {folder}')
        main = github(kf_state.repo_holding(git(folder, 'rev-parse', 'HEAD')[1])).branch('main')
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


def red_line(pane):
    """The question `kf-ask` shows on a pane, or None."""
    return (pane.get('tokens') or {}).get('ask')


def pane_free(agent):
    """Raises Open unless the pane still holds the same idle session, the owner is not in it and
    its input line is seen to be empty. Returns its red line (`kf-ask`), or None."""
    s = {'pane': agent['pane_id'], 'session': agent['agent_session']['value']}
    if not s['session']:
        raise Open('cannot tell which session is in it')
    pane, status = kf_compact.pane_of(s), kf_compact.status(s)
    if status not in ('idle', 'done'):
        raise Open(f'herdr says it is {status}')
    if pane.get('focused') is not False:
        raise Open('the owner is in it')
    screen = kf_compact.screen_of(s)
    rows, box = kf_compact.input_rows(screen), kf_compact.box_rows(screen)
    if rows is None or '↑' in box[0]:
        small = (pane.get('scroll') or {}).get('viewport_rows', ROWS) < ROWS
        raise (TooSmall if small else Open)('its input line cannot be seen (a menu is open, or the pane is too small)')
    if rows != ['']:
        raise Open('something is typed in the input line')
    return red_line(pane)


def make_room(agent):
    """Give a pane of a few rows a tab of its own, the owner's focus and what is typed in it left as they are. herdr gives a
    pane that is not on screen its new size only at the next split or close, so one is made and closed."""
    herdr, pane = kf_compact.herdr, agent['pane_id']
    if json.loads(herdr('tab', 'get', agent['tab_id']))['result']['tab']['pane_count'] < 2:
        raise Open('its input line cannot be seen, and its tab has no more room')
    herdr('pane', 'move', pane, '--new-tab', '--label', agent['name'], '--no-focus')
    spare = json.loads(herdr('pane', 'split', '--pane', pane, '--direction', 'down', '--no-focus'))['result']['pane']['pane_id']
    herdr('pane', 'close', spare)


# --- its lead, and what it has for the owner

def entries(sid, since=0):
    """(time, entry) of a session's own transcript."""
    for path in glob.glob(os.path.expanduser(f'~/.claude/projects/*/{sid}.jsonl')) if sid else ():
        yield from ((at, entry) for at, entry in kf_compact.entries(path) if at >= since and not entry.get('isSidechain'))


def texts(entry):
    """What a session was given or said in one entry: messages and tools' answers, never what it asked of a tool."""
    content = (entry.get('message') or {}).get('content') or []
    for part in [{'text': content}] if isinstance(content, str) else content:
        inner = part.get('content')
        yield part.get('text') or (inner if isinstance(inner, str) else '\n'.join(p.get('text', '') for p in inner or ()))


def ended(sid):
    """When a session last ended a turn (0: never)."""
    return max((at for at, entry in entries(sid) if entry.get('subtype') == 'turn_duration'), default=0)


def is_gone(record, agents):
    """Whether a helper has no lead any more: its session is gone from herdr, or none started it."""
    if 'lead' not in record:
        raise Open('cannot tell who its lead is: it started before #674')
    live = [(a.get('agent_session') or {}).get('value') for a in agents]
    return not record['lead'] or record['lead'] not in live and None not in live and bool(
        glob.glob(os.path.expanduser(f"~/.claude/projects/*/{record['lead']}.jsonl")))


def words_for_owner(sid, report, red):
    """What a helper has for the owner, '' when nothing; `red` is its pane's red line."""
    part, last = kf_wait_agent.for_owner(kf_wait_agent.read(report)), ''
    for _, entry in entries(sid):
        if entry.get('type') == 'assistant':
            last = '\n'.join(filter(None, texts(entry))) or last
    asks = [row for row in last.split('\n') if re.search(r'\?[\s*_`)"]*$', row)]
    if all(kf_compact.squeezed(row) in kf_compact.squeezed(part) for row in asks):
        last = ''
    return '\n\n'.join(filter(None, [part, last, red if red and kf_compact.squeezed(red.strip('❓ …')) not in kf_compact.squeezed(part + last) else '']))


def was_given(sid, words, since):
    """Whether a session was given every line of `words` and has ended a turn after."""
    left = {kf_compact.squeezed(row) for row in words.split('\n')} - {''}
    for at, entry in entries(sid, since):
        text = kf_compact.squeezed('\n'.join(filter(None, texts(entry)))) if left and entry.get('type') in ('user', 'assistant') else ''
        left = {row for row in left if row not in text}
        if not left and entry.get('subtype') == 'turn_duration':
            return True
    return False


def undisturbed(lead):
    """Raises unless a lead may be typed to: nothing of the owner's is open there, and they are not in its pane."""
    for key in (lead.get('name'), lead['pane_id']):  # kf-now files it under either
        why = kf_compact.waits({'pane': lead['pane_id'], 'notes': kf_state.NOTES, 'name': key}) if key else None
        if why:
            raise Open(f'its lead is told later: {why}')
    if kf_compact.pane_of({'pane': lead['pane_id']}).get('focused') is not False:
        raise Open('its lead is told later: the owner is in its lead\'s pane')


def tell(lead, name):
    """Have a live lead read what a helper has for the owner: one short message (a small pane shows no long one)."""
    sid = lead['agent_session']['value']
    told = max((at for at, entry in entries(sid) if (kf_wait_agent.typed(entry) or '').startswith(f'{OURS}{name} ')), default=0)
    if told and (time.time() - told < AGAIN or ended(sid) < told):
        raise Open('its lead has been told to pass on what it has for the owner')
    undisturbed(lead)
    s = {'pane': lead['pane_id'], 'session': sid}
    with kf_compact.locked(kf_compact.home_of(s), 'lock'):  # no compact of it is on its way
        kf_compact.type_in(s, f'{OURS}{name} has words for the owner. Run `kf-close-panes --for-owner {name}` and tell the owner in full.',
                           ready=lambda: undisturbed(lead))
    raise Open('told its lead to pass on what it has for the owner')


def board_key(name, words):
    return f'{name}-{hashlib.sha256(words.encode()).hexdigest()[:8]}'


def put_on_board(name, record, words, asking):
    """Leave a helper's words on the status board; one that asks something joins `asking`, for the voice alert."""
    kf_state.write(os.path.join(kf_state.NOTES, BOARD), board_key(name, words), {
        'name': name, 'ticket': record.get('ticket'), 'at': kf_state.iso(time.time()), 'text': words, 'read': None})
    asking += [name] if '?' in words else []


def mark_read(name):
    """Take what a closed helper left off the status board; its file stays."""
    folder, found = os.path.join(kf_state.NOTES, BOARD), 0
    for path in glob.glob(os.path.join(glob.escape(folder), '*.json')):
        key = os.path.basename(path)[:-len('.json')]
        left = kf_state.read(folder, key)
        if left and left['name'] == name and not left['read']:
            kf_state.write(folder, key, dict(left, read=kf_state.iso(time.time())))
            found += 1
    print(f'kf-close-panes: {name} is off the status board' if found else f'kf-close-panes: {name} has nothing on the status board')
    return 0 if found else 1


def note_down(agent, argv, passed):
    """Log what was passed on and how to bring the pane back, before it closes."""
    argv = re.sub(r'\0(--resume|-r)\0[^\0]*|\0(--continue|-c)(?=\0|$)', '', '\0'.join(['', *argv])).split('\0')[1:]
    name, folder = agent['name'], shlex.quote(agent['cwd'].removesuffix(' (deleted)'))  # herdr's word for a folder that is gone
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, 'a') as f:
        f.write(f"{kf_state.iso(time.time())} closed {name}. {passed}. To bring it back, in a tab of its own:\n"
                f"  mkdir -p {folder}; get() {{ python3 -Ic \"import json,sys; d=json.load(sys.stdin)['result']; print($1)\"; }}\n"
                "  ws=$(herdr workspace list | get \"next((w['workspace_id'] for w in d['workspaces'] if w['label'] == 'agents'), '')\")\n"
                f'  if [ -n "$ws" ]; then set -- tab create --workspace "$ws" --label {name}; else set -- workspace create --label agents; fi\n'
                f"""  p=$(herdr "$@" --cwd {folder} --env KF_AGENT={name} --no-focus | get "d['root_pane']['pane_id']")\n"""
                f'  herdr agent start {name} --kind claude --pane "$p" -- {shlex.join([*argv, "--resume", agent["agent_session"]["value"]])}\n')


# --- the answer

def report_of(agent, record):
    """The last report asked of a helper."""
    return ([record['report']] + board_agents.asked(agent, record, board_agents.TRANSCRIPTS))[-1]


def check(agent, github, agents, dry, asking):
    """(the claude arguments of a helper whose pane may close now, what of it was passed on, the words that go on the status
    board first); raises Open with why it stays open."""
    name, notes = agent.get('name'), kf_state.NOTES
    record = kf_agent_record.read(notes, name) if name else None
    if not record:
        raise Open('not a helper kf-agent started')
    if any(kf_now.read(notes, key) for key in (name, agent['pane_id'])):  # kf-now files it under either
        raise Open('not a helper only: it leads (it has a now-file)')
    argv, small = claude_of(agent), False
    try:
        red = pane_free(agent)
    except TooSmall:
        small, red = True, red_line(kf_compact.pane_of({'pane': agent['pane_id']}))
    sid, report = agent['agent_session']['value'], report_of(agent, record)
    if not report:
        raise Open('it has no report')
    answer, reasons = kf_wait_agent.look(name, report, [], False, time.time(), {})
    if answer != kf_wait_agent.FINISHED:
        raise Open(f"{'; '.join(reasons)} ({report})")
    running, _ = kf_wait_agent.background(sid)
    if running:
        raise Open(f'a command it started is still running: {running[0]}')
    _, branch, sha = kf_agent_record.says(kf_wait_agent.read(report))
    gone = is_gone(record, agents)
    folders_saved(github, (record['cwd'], agent.get('cwd'), agent.get('foreground_cwd')))
    github = github(kf_state.repo_holding(sha or record.get('commit')))
    merged = merged_since(github, record.get('ticket'), branch, sha) if sha else belongs_since(github, record, gone)
    if not gone and ended(record['lead']) < max(merged, kf_wait_agent.transcript(sid)['active'], os.path.getmtime(report)):
        raise Open('its lead has not ended a turn since')

    words, passed, post = words_for_owner(sid, report, red), 'It had nothing for the owner', None
    if words:
        started = board_agents.epoch(record['started'])
        others = [a for a in agents if gone and not kf_agent_record.read(notes, a.get('name') or '')]  # a lead that took over
        if any(was_given(s, words, started) for s in [record['lead'], *(a['agent_session']['value'] for a in others)]):
            passed = 'What it had for the owner was given to its lead'
        elif kf_state.read(os.path.join(notes, BOARD), board_key(name, words)):
            passed = 'What it had for the owner is on the status board'
        elif gone:
            passed, post = 'What it had for the owner is on the status board (its lead is gone)', words
        elif dry:
            raise Open('its lead is first told to pass on what it has for the owner')
        else:
            try:
                tell(next(a for a in agents if (a.get('agent_session') or {}).get('value') == record['lead']), name)
            except kf_compact.TooSmall as why:  # it would be typed and taken out again every minute
                put_on_board(name, record, words, asking)
                raise Open("its lead's pane is too small to be told, so what it has for the owner is on the status board") from why
    if not dry:
        if small:
            make_room(agent)
        time.sleep(PAUSE)
        if pane_free(agent) != red:  # the last thing before it closes
            raise Open('its red line has just changed')
    return argv, passed, post and (record, post)


def main(argv=None):
    ap = argparse.ArgumentParser(prog='kf-close-panes', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dry', action='store_true', help='close nothing, say what it would do')
    ap.add_argument('--for-owner', metavar='NAME', help='print what a helper has for the owner')
    ap.add_argument('--read', metavar='NAME', help='take what a closed helper left off the status board')
    ap.add_argument('--repo', default=kf_state.REPO_DIR, help='another checkout (for a test)')
    a = ap.parse_args(argv)
    kf_state.REPO_DIR = a.repo
    if a.read:
        return mark_read(a.read)
    github = functools.cache(GitHub)
    try:
        agents = json.loads(kf_compact.herdr('agent', 'list'))['result']['agents']
    except kf_compact.Refused as why:
        print(f'kf-close-panes: {why}', file=sys.stderr)
        return 1
    if a.for_owner:
        agent, record = next((x for x in agents if x.get('name') == a.for_owner), None), kf_agent_record.read(kf_state.NOTES, a.for_owner)
        if not agent or not record:
            print(f'kf-close-panes: no helper {a.for_owner} is open', file=sys.stderr)
            return 1
        red = red_line(kf_compact.pane_of({'pane': agent['pane_id']}))
        print(words_for_owner(agent['agent_session']['value'], report_of(agent, record), red) or 'nothing')
        return 0
    asking = []
    for agent in agents:
        name = agent.get('name') or agent.get('pane_id')
        try:
            argv, passed, post = check(agent, github, agents, a.dry, asking)
            if not a.dry:
                if post:
                    put_on_board(name, *post, asking)
                note_down(agent, argv, passed)
                kf_agent_record.write(kf_state.NOTES, {**kf_agent_record.read(kf_state.NOTES, name), 'session': agent['agent_session']['value']})
                kf_compact.herdr('pane', 'close', agent['pane_id'])
            print(f"{name}: {'would close' if a.dry else 'closed'}. {passed}")
        except (Open, kf_compact.Refused) as why:
            print(f'{name}: stays open: {why}')
        except Exception as ex:  # noqa: BLE001  (an unforeseen answer of herdr's, git's or a transcript's closes nothing)
            print(f'{name}: stays open: cannot tell: {ex!r}')
    if asking:
        try:
            subprocess.run([ALERT, f"A finished helper left you a question on the status board: {', '.join(asking)}."], timeout=30, check=True)
        except (OSError, subprocess.SubprocessError) as ex:
            print(f'kf-close-panes: no voice alert: {ex}', file=sys.stderr)  # the question is on the board
    return 0


if __name__ == '__main__':
    sys.exit(main())
