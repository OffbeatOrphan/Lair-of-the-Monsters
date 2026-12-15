"""The status board's Agent activity part (#501, #509): every KaijuFlow agent, what it is doing and its status
(working, asking you, finished), from herdr's agent list joined with `kf-agent`'s record (kf_agent_record.py). Whether an
agent has finished is kf_wait_agent.py's answer (#607), never the word DONE in its report (#620).

Only agents whose folder is the KaijuFlow repo, one of its worktrees or the notes show; every live lead too, the newest included,
with what its now-file says: without it the list said "No agents running" while the lead worked (owner, 2026-12-08). An
agent's progress is read beside the report its record names (`<report>-progress.md`) and those its later prompts ask for (repairs, #651), the newest; never matched by the agent's name.

Snapshot fact: `agents`, a list of Agent (board_snapshot.py).
"""
import datetime
import glob
import json
import os
import queue
import re
import subprocess
import threading
import time

import board_now
import board_snapshot as bs
import board_who
import brain_state
from brain_state import REPO_DIR
from board_words import ago, e, first_sentence, iso, plain

FINISHED, WORKING, MISSING, STOPPED, QUIET = 0, 1, 3, 4, 5
STILL_TESTED = "GitHub's tests still run on it"


def _read_text(path):
    try:
        with open(os.path.expanduser(path), errors='replace') as f:
            return f.read()
    except (OSError, TypeError):
        return ''


def _typed(entry):
    if entry.get('isMeta') or entry.get('isSidechain') or entry.get('isCompactSummary'):
        return None
    given = entry.get('attachment') or {}
    text = given.get('prompt') if given.get('type') == 'queued_command' else \
        (entry.get('message') or {}).get('content') if entry.get('type') == 'user' else None
    if isinstance(text, list):
        text = ' '.join(p.get('text', '') for p in text if p.get('type') == 'text')
    kind = (given.get('origin') or entry.get('origin') or {}).get('kind')
    own = kind in ('task-notification', 'auto-continuation') \
        or re.match(r'<(task-notification|local-command|command-name|bash-)|\[Request interrupted', text or '')
    return None if own else text or None


def default_look(name, report, cmds, wait, since, known):
    """Lightweight report status check used when no external checker is supplied."""
    verdict = brain_state.says(_read_text(report))
    if verdict and verdict[0] == 'DONE':
        return FINISHED, ['report ends with DONE']
    if verdict and verdict[0] == 'BLOCKED':
        return STOPPED, [verdict[1]]
    return MISSING, ['its report is not finished']


HERDR_STATUS = {'working': 'working', 'blocked': 'asking'}
CHECKED = {FINISHED: 'finished', WORKING: 'working', MISSING: 'missing',
           STOPPED: 'stopped', QUIET: 'quiet'}
CANNOT_TELL = 'the board cannot tell if all its work is done'
PLAIN = (  # the tool's reasons in plain words, the first that fits (`kf-wait-agent <name> --now` says them whole)
    (r'last sign of life', None),
    (r'^BLOCKED', 'it has a question for the lead'),
    (r'cannot|could not', CANNOT_TELL),
    (r'^its tests failed on GitHub', 'its tests failed on GitHub'),
    (r'GitHub does not test|^PR #', 'GitHub is not testing its last commit'),
    (r"not on GitHub|^GitHub's|there is no commit|names no commit", 'its work is not all on GitHub'),
    (r'^not committed|at another commit', 'some of its work is not committed'),
    (r'npm run', 'its tests have not passed on its last commit'),
    (r'its report', 'its report is not finished'),
    (r'still', 'something it started still runs'))
CHECK_EVERY = 120  # seconds before an answer other than "finished" (or one GitHub still tests) is asked again with nothing changed
START = 120  # seconds after its kf-agent record in which an agent gets its first prompt
TRANSCRIPTS = os.path.expanduser('~/.claude/projects')


def plain_reason(answer):
    """Why an agent is not simply working or finished, short and without the tool's own talk."""
    words = next((w or answer[1][0] for p, w in PLAIN if re.search(p, answer[1][0])), None)
    return words or ('an error or a usage limit' if answer[0] == STOPPED else CANNOT_TELL)


class Checker:
    """What kf-wait-agent says of an agent herdr sees idle: (answer, reasons), or None until it is known. One look takes
    up to a second (git asks GitHub) and the board reads every 10 s, so an agent is looked at only when its state, report
    or transcript changed, or every CHECK_EVERY while it is not finished or GitHub still tests it (#878); and by one thread of its own, so the page never
    waits for it (`wait`: the caller does, for one page drawn once)."""

    def __init__(self, look=default_look, clock=time.time, transcripts=TRANSCRIPTS, wait=False):
        self.look, self.clock, self.transcripts, self.wait = look, clock, transcripts, wait
        self.kept, self.known, self.asked, self.queue, self.thread = {}, {}, set(), queue.Queue(), None

    def _key(self, a, report):
        sid = (a.get('agent_session') or {}).get('value')
        files = [report, *(glob.glob(f'{self.transcripts}/*/{sid}.jsonl') if sid else [])]
        return (a.get('agent_status'), sid, *(os.path.getmtime(f) for f in files if os.path.exists(f)))

    def _ask(self, name, report, key):
        since, known = self.known.setdefault(name, (self.clock(), {}))
        try:
            answer = self.look(name, report, [], False, since, known)
        except Exception as ex:  # noqa: BLE001  (herdr, git or a transcript: never taken as finished)
            answer = STOPPED, [f'cannot tell: {ex!r}']
        self.kept[name] = key, self.clock(), answer

    def _work(self):
        while True:
            job = self.queue.get()
            self._ask(*job)
            self.asked.discard(job[0])
            self.queue.task_done()

    def __call__(self, a, report):
        name, key = a['name'], self._key(a, report)
        kept = self.kept.get(name)
        settled = kept and kept[2][0] == FINISHED and not any(STILL_TESTED in why for why in kept[2][1])
        if not kept or kept[0] != key or (not settled and self.clock() - kept[1] > CHECK_EVERY):
            if self.wait:
                self._ask(name, report, key)
            elif name not in self.asked:
                self.asked.add(name)
                self.queue.put((name, report, key))
                if not self.thread:
                    self.thread = threading.Thread(target=self._work, daemon=True)
                    self.thread.start()
            kept = self.kept.get(name)
        return kept[2] if kept and kept[0] == key else None


def herdr_agents():
    done = subprocess.run(['herdr', 'agent', 'list'], capture_output=True, text=True, timeout=10)
    if done.returncode:
        raise OSError((done.stderr or done.stdout).strip()[:200] or 'herdr agent list failed')
    return json.loads(done.stdout)


def worktrees_from(porcelain):
    """The folders `git worktree list --porcelain` names, each with its branch (None: detached)."""
    out = {}
    for tree in porcelain.split('\n\n'):
        facts = dict(ln.partition(' ')[::2] for ln in tree.splitlines())
        if 'worktree' in facts:
            out[facts['worktree']] = facts['branch'].removeprefix('refs/heads/') if 'branch' in facts else None
    return out


def worktrees(repo=REPO_DIR):
    """The KaijuFlow repo's checkouts, the main one and every worktree, each with its branch."""
    done = subprocess.run(['git', '-C', repo, 'worktree', 'list', '--porcelain'], capture_output=True, text=True,
                          timeout=10)
    if done.returncode:
        raise OSError((done.stderr or done.stdout).strip()[:200] or 'git worktree list failed')
    return worktrees_from(done.stdout)


def is_kaijuflow(cwd, dirs):
    """Whether a folder is one of `dirs` or inside one."""
    return bool(cwd) and any(cwd == d or cwd.startswith(d.rstrip(os.sep) + os.sep) for d in dirs if d)


def epoch(stamp):
    """An ISO time as an epoch."""
    return datetime.datetime.fromisoformat(stamp.replace('Z', '+00:00')).timestamp()


def _lines(path):
    try:
        with open(path, errors='replace') as f:
            return [ln for ln in f.read().splitlines() if ln.strip()]
    except OSError:
        return None


def read_progress(report):
    """The progress file beside a report (`<report>-progress.md`): {'updated': ISO, 'last': its last line} or None."""
    path = re.sub(r'\.md$', '', report) + '-progress.md'
    lines = _lines(path)
    if not lines:
        return None
    last = plain(re.sub(r'^\s*([-*]|\d+\.)\s+', '', lines[-1]))
    return {'updated': iso(os.path.getmtime(path)), 'last': first_sentence(last)}


class Asked:
    """The reports an agent's later prompts ask for ("Report: <path>.md"), read from its transcript: an agent sent back for
    repairs writes to another report than its kf-agent record names (#651). A transcript grows to many MB and the board
    reads every 10 s, so only what was added since the last look is read."""

    def __init__(self):
        self.seen = {}  # transcript: (bytes read, [(time of the prompt, report)])

    def __call__(self, a, record, transcripts):
        """Oldest first; the prompt it started with is left out, its report is the record's."""
        sid, out = (a.get('agent_session') or {}).get('value'), []
        for path in glob.glob(f'{transcripts}/*/{sid}.jsonl') if sid else []:
            at, found = self.seen.get(path, (0, []))
            with open(path, 'rb') as f:
                if os.fstat(f.fileno()).st_size < at:
                    at, found = 0, []
                f.seek(at)
                new = f.read()
            new = new[:new.rfind(b'\n') + 1]  # a line half written is read next time
            found = found + [x for line in new.splitlines() if b'Report:' in line for x in self._report(line)]
            self.seen[path] = at + len(new), found
            out += found
        start = epoch(record['started']) + START
        return [report for at, report in out if at > start]

    @staticmethod
    def _report(line):
        try:
            entry = json.loads(line)
            report = brain_state.from_prompt(_typed(entry) or '')['report']
            return [(epoch(entry['timestamp']), report)] if report and os.path.isabs(report) else []
        except (ValueError, KeyError):
            return []


asked = Asked()


def branch_of(cwd, trees):
    """The branch of the checkout a folder is in, or None."""
    return trees[max((d for d in trees if is_kaijuflow(cwd, [d])), key=len)] if is_kaijuflow(cwd, trees) else None


def agent(a, record, branch=None, check=None, later=()):
    """One herdr agent and its record (or None) as an Agent; `check` is the Checker, `later` the reports asked of it since
    its start (Asked): the last is the one it is judged by, and the newest progress file of them all is shown."""
    doing = a.get('terminal_title_stripped') or ''
    reports = [r for r in ((record or {}).get('report'), *later) if r]
    report = reports[-1] if reports else None
    ticket = (record or {}).get('ticket')  # from its kf-agent record only, never its title (#501 stories 43, 47)
    status, why = HERDR_STATUS.get(a.get('agent_status') or '', 'idle'), ''
    if status == 'idle' and report:
        answer = check(a, report) if check else None
        status = CHECKED[answer[0]] if answer else 'checking'
        why = plain_reason(answer) if status in ('missing', 'stopped', 'quiet') else ''
    return {'name': brain_state.session_of(a) or '', 'called': board_now.window_title(a), 'ticket': ticket, 'doing': doing, 'status': status, 'report': report,
            'progress': max(filter(None, map(read_progress, reports)), key=lambda p: p['updated'], default=None),
            'cwd': a.get('cwd') or '',
            'branch': branch, 'why': why,
            'commit': (brain_state.says(_read_text(report)) or (None,) * 3)[2] if status == 'finished' else None}


def gather(ctx):
    trees = ctx.list_worktrees()
    dirs = [*trees, ctx.notes]
    got = (getattr(ctx, 'last', {}) or {}).get(board_now)
    leads = {n['session']: n for n in (got[0].get('leads') if got else None) or ()}
    out = []
    for a in (ctx.list_agents().get('result') or {}).get('agents', []):
        now = leads.get(brain_state.session_of(a))
        record = brain_state.read_agent_record(ctx.notes, a['name']) if a.get('name') and not now else None
        # a worktree removed after its merge is no checkout any more: its agent stays, known by its record (#651)
        tidied = record and not os.path.isdir(record['cwd'])
        if not (tidied or is_kaijuflow(a.get('cwd') or '', dirs)):
            continue
        row = agent(a, record, branch_of(a.get('cwd') or '', trees), ctx.check_agent,
                    asked(a, record, ctx.transcripts) if record else ())
        if now:  # a lead: its ticket is its now-file's, which board_who reads
            row.update(doing=now['doing'], said=now['at'], status='leading' if row['status'] == 'idle' else row['status'])
        out.append(row)
    return {'agents': out}


# the prototype's table colours (page.html's .st-working, .st-you, .st-done) and each status's icon
ST = {'working': ('st-working', bs.WORKING), 'asking': ('st-you', bs.NEEDS_YOU), 'finished': ('st-done', bs.DONE),
      'idle': ('st-idle', bs.NOT_A_TICKET), 'leading': ('st-working', bs.WORKING), 'checking': ('st-idle', bs.CLAIMED),
      'missing': ('st-bad', bs.STUCK), 'stopped': ('st-bad', bs.STUCK), 'quiet': ('st-bad', bs.STUCK)}


def shown(a):
    """Whether Agent activity lists an agent: working, asking or finished; idle only while building (it has a report
    to write, from its kf-agent record) (#512, item 8). The snapshot keeps every agent: the main quest reads which
    session sits on a step."""
    return a['status'] != 'idle' or bool(a.get('report'))


CSS = '''
table.agents td{vertical-align:middle}table.agents td:first-child{white-space:nowrap}.st-working{color:var(--blue);font-weight:700}.st-you{color:var(--you);font-weight:700}
.st-done{color:var(--gold);font-weight:700}.st-idle{color:var(--muted)}.st-bad{color:var(--red);font-weight:700}
.seat.sm{position:static;display:inline-grid;width:24px;height:24px;vertical-align:middle;margin-right:8px;place-items:center}
.seat.sm .ic{width:20px;height:20px}
.agents .hint{display:block;font-size:15px;color:var(--muted)}
'''


def section(snap):
    """Agent activity (the prototype's page.js `rightNow`): agent, doing, status."""
    import board_quest_page as bqp  # here: board_quest_page reaches this part through board_quest
    rows = ''
    for a in (a for a in snap['agents'] if shown(a)):
        cls, state = ST.get(a['status'], ('st-idle', bs.NOT_A_TICKET))
        rows += (f'<tr data-status="{e(a["status"])}"><td><span class="seat sm">{bqp.icon(state, "sm")}</span>'
                 f'<b>{e(board_who.called(a))}</b></td><td>{e(a["doing"]) or "no task title yet"}'
                 + (f'<span class="hint">Said {e(ago(a["said"], snap["taken"]))}</span>' if a.get('said') else '')
                 + (f'<span class="hint">{e(a["why"])}</span>' if a.get('why') else '')
                 + (f'<span class="hint">Progress {e(ago(a["progress"]["updated"], snap["taken"]))}: '
                    f'{e(a["progress"]["last"])}</span>' if a.get('progress') else '')
                 + f'</td><td class="{cls}">{e(bs.AGENT_STATUS.get(a["status"], a["status"]))}</td></tr>')
    rows = rows or '<tr><td colspan="3" class="muted">No agents running.</td></tr>'
    return (f'<section id="agents"><h2>Agent activity</h2><table class="agents"><tr><th>Agent</th><th>Doing</th>'
            f'<th>Status</th></tr>{rows}</table></section><!--agents-->')
