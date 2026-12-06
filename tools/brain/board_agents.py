"""The status board's Agent activity part (#501, #509): every KaijuFlow agent, what it is doing and its status
(working, asking you, finished), from herdr's agent list joined with `kf-agent`'s record (kf_agent_record.py).

Only agents whose folder is the KaijuFlow repo, one of its worktrees or the notes show; the lead session does not (its
now-file is the objective). An agent's progress and its DONE are read from the report path its record names (the
progress file `<report>-progress.md` beside it), never matched by the agent's name.

Snapshot fact: `agents`, a list of Agent (board_snapshot.py).
"""
import json
import os
import re
import subprocess

import board_now
import board_snapshot as bs
import kf_agent_record
from kf_state import REPO_DIR
from board_words import ago, e, first_sentence, iso, plain

HERDR_STATUS = {'working': 'working', 'blocked': 'asking'}  # any other, without a DONE: idle


def herdr_agents():
    done = subprocess.run(['herdr', 'agent', 'list'], capture_output=True, text=True, timeout=10)
    if done.returncode:
        raise OSError((done.stderr or done.stdout).strip()[:200] or 'herdr agent list failed')
    return json.loads(done.stdout)


def worktrees_from(porcelain):
    """The folders `git worktree list --porcelain` names."""
    return [ln[len('worktree '):] for ln in porcelain.splitlines() if ln.startswith('worktree ')]


def worktrees(repo=REPO_DIR):
    """The KaijuFlow repo's checkouts: the main one and every worktree."""
    done = subprocess.run(['git', '-C', repo, 'worktree', 'list', '--porcelain'], capture_output=True, text=True,
                          timeout=10)
    if done.returncode:
        raise OSError((done.stderr or done.stdout).strip()[:200] or 'git worktree list failed')
    return worktrees_from(done.stdout)


def is_kaijuflow(cwd, dirs):
    """Whether a folder is one of `dirs` or inside one."""
    return bool(cwd) and any(cwd == d or cwd.startswith(d.rstrip(os.sep) + os.sep) for d in dirs if d)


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


def says_done(report):
    """Whether a report ends with its DONE line (`DONE <branch> <sha>`, or a name alone: `DONE review-spec`)."""
    return (kf_agent_record.says('\n'.join(_lines(report) or [])) or [''])[0] == 'DONE'


def agent(a, record):
    """One herdr agent and its record (or None) as an Agent."""
    doing = a.get('terminal_title_stripped') or ''
    report = (record or {}).get('report')
    ticket = (record or {}).get('ticket')  # from its kf-agent record only, never its title (#501 stories 43, 47)
    status = 'finished' if report and says_done(report) else HERDR_STATUS.get(a.get('agent_status') or '', 'idle')
    return {'name': a.get('name') or '', 'ticket': ticket, 'doing': doing, 'status': status, 'report': report,
            'progress': read_progress(report) if report else None, 'cwd': a.get('cwd') or ''}


def gather(ctx):
    dirs = [*ctx.list_worktrees(), ctx.notes]
    got = (getattr(ctx, 'last', {}) or {}).get(board_now)
    lead = ((got[0].get('now') if got else None) or {}).get('session')
    out = []
    for a in (ctx.list_agents().get('result') or {}).get('agents', []):
        if not is_kaijuflow(a.get('cwd') or '', dirs) or (lead and a.get('name') == lead):
            continue
        out.append(agent(a, kf_agent_record.read(ctx.notes, a.get('name') or '') if a.get('name') else None))
    return {'agents': out}


# the prototype's table colours (page.html's .st-working, .st-you, .st-done) and each status's icon
ST = {'working': ('st-working', bs.WORKING), 'asking': ('st-you', bs.NEEDS_YOU), 'finished': ('st-done', bs.DONE),
      'idle': ('st-idle', bs.NOT_A_TICKET)}


def shown(a):
    """Whether Agent activity lists an agent: working, asking or finished; idle only while building (it has a report
    to write, from its kf-agent record) (#512, item 8). The snapshot keeps every agent: the main quest reads which
    session sits on a step."""
    return a['status'] != 'idle' or bool(a.get('report'))


CSS = '''
table.agents td{vertical-align:middle}.st-working{color:var(--blue);font-weight:700}.st-you{color:var(--you);font-weight:700}
.st-done{color:var(--gold);font-weight:700}.st-idle{color:var(--muted)}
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
                 f'<b>{e(a["name"])}</b></td><td>{e(a["doing"]) or "no task title yet"}'
                 + (f'<span class="hint">Progress {e(ago(a["progress"]["updated"], snap["taken"]))}: '
                    f'{e(a["progress"]["last"])}</span>' if a.get('progress') else '')
                 + f'</td><td class="{cls}">{e(bs.AGENT_STATUS.get(a["status"], a["status"]))}</td></tr>')
    rows = rows or '<tr><td colspan="3" class="muted">No agents running.</td></tr>'
    return (f'<section id="agents"><h2>Agent activity</h2><table class="agents"><tr><th>Agent</th><th>Doing</th>'
            f'<th>Status</th></tr>{rows}</table></section><!--agents-->')
