"""The status board's now-file part (#501; #505 builds it out): the lead session's now-file (written by `kf-now`,
rules.md "The lead session says what it is doing") and the current objective box it heads the main quest with.

Snapshot facts: `leads`, every live lead's NowFile, and `now`, the newest or None (board_snapshot.py): the newest now-file (`kf-now`, kf_now.py, one per
session in `<notes>/now/`) whose session herdr still lists. With none, the objective falls back to the paths' (the
quest's `objective`); the box does not say whether a session leads (review-owner-2-1).
"""
import datetime
import glob
import json
import os

import board_snapshot as bs
import board_who
import brain_state
from board_words import NEXT_SAY, e, in_words, say

FIELDS = ('session', 'at', 'doing', 'ticket', 'next', 'waits_on', 'story', 'how', 'paused')


def live_sessions(listing):
    """{its name, and its pane's id: the agent} of the sessions herdr lists: a named one's now-file is under the pane's id when it
    got its name later, or `kf-now` could not read herdr. herdr gives no closed pane's id out again; a new session in a pane
    still open has the now-file of the one before it until its own first `kf-now`."""
    return {key: a for a in (listing.get('result') or {}).get('agents', []) for key in (a.get('pane_id'), a.get('name')) if key}


def window_title(agent):
    """The title of the window of a session with no name, which board_who.called calls it by; '' when it has a name or no title."""
    title = (agent.get('terminal_title_stripped') or '').replace('`', '').strip()
    return f'"{title}"' if title and not agent.get('name') else ''


def read_leads(notes, live):
    """The now-files whose session is live (`live`: live_sessions), newest first, each under what the session goes by now; of
    one session's two only the newer. Returns (leads, errors): a now-file that cannot be read is skipped and said in one line."""
    found, errors = [], []
    try:
        names = sorted(os.listdir(brain_state.now_folder(notes)))
    except FileNotFoundError:
        return [], []
    for name in names:
        if not name.endswith('.json'):
            continue
        try:
            with open(os.path.join(brain_state.now_folder(notes), name)) as f:
                d = json.load(f)
            now = {k: d.get(k) for k in FIELDS}
            if not now['session'] or not now['at']:
                raise ValueError('no session or time in it')
        except (OSError, ValueError, AttributeError) as ex:
            errors.append(f'The now-file {name}: could not read ({ex})')
            continue
        if now['session'] in live:
            agent = live[now['session']]
            title = window_title(agent)
            found.append(dict(now, session=brain_state.session_of(agent), **({'called': title} if title else {})))
    leads = {}
    for now in sorted(found, key=lambda n: n['at'], reverse=True):
        leads.setdefault(now['session'], now)
    return list(leads.values()), errors


def read_left(notes):
    """What closed helpers left for the owner and they have not read yet, oldest first (kf-close-panes, #674)."""
    folder = os.path.join(notes, brain_state.FOR_OWNER)
    found = [brain_state.read(folder, os.path.basename(p)[:-len('.json')]) for p in glob.glob(os.path.join(glob.escape(folder), '*.json'))]
    return sorted((x for x in found if x and not x['read']), key=lambda x: x['at'])


def gather(ctx):
    """The lead's now-file. When herdr cannot be read, which sessions are live is not known: the last lead stays, and
    herdr's failure is said once, by Agent activity (board_agents)."""
    try:
        live = live_sessions(ctx.list_agents())
    except Exception:  # noqa: BLE001  (herdr unreadable, as board_agents reports it)
        leads, errors = ctx.kept.get('leads') or [], []
    else:
        leads, errors = read_leads(ctx.notes, live)
        ctx.kept['leads'] = leads
    return {'now': leads[0] if leads else None, 'leads': leads, 'left': read_left(ctx.notes), 'errors': errors}


def leads_of(snap):
    """Every live lead of a snapshot, the newest (its `now`) first."""
    now = snap.get('now')
    return ([now] if now else []) + [n for n in snap.get('leads') or [] if not now or n['session'] != now['session']]


def _tickets(snap):
    """The open tickets the leads and agents name (board_quest.named_tickets)."""
    return (snap.get('quest') or {}).get('tickets') or {}


def _title(snap, number):
    quest = snap.get('quest') or {}
    for path in quest.get('paths') or []:
        for st in bs.steps(path['items']):
            if st['number'] == number:
                return st['title'], st['url']
    if number in _tickets(snap):
        return _tickets(snap)[number]['title'], _tickets(snap)[number]['url']
    return '', f"https://github.com/{snap['repo']}/issues/{number}" if snap.get('repo') else ''


def step_of(snap, number):
    """The step of the Road a ticket is, or is under; None when it is off the Road (or no ticket), or the Milestone is
    finished: what still runs then is also going on (#652)."""
    if bs.finished(snap):
        return None
    quest = snap.get('quest') or {}
    st = (_tickets(snap).get(number) or {}).get('step') or number
    return next((x for p in quest.get('paths') or [] for x in bs.steps(p['items']) if st and x['number'] == st), None)


def _next(snap, number):
    """The first step behind a step's barrier not done yet (what comes after it), or None (owner-2)."""
    for path in (snap.get('quest') or {}).get('paths') or []:
        for b in bs.barriers(path['items']):
            if number is not None and b['holder']['number'] == number:
                return next((st for st in bs.steps(b['items']) if st['state'] != bs.DONE), None)  # never a done one
    return None


def _and(words):
    return ' and '.join([', '.join(words[:-1]), words[-1]] if len(words) > 2 else words)


def _how(snap, number):
    """"How you got here" from what the paths show, for a step with no story of its own (review-all-2): the done
    steps on its path and what not done waits on it (owner-2), numbers ascending."""
    for path in (snap.get('quest') or {}).get('paths') or []:
        steps = list(bs.steps(path['items']))
        at = next((i for i, st in enumerate(steps) if st['number'] == number), None)
        if at is None:
            continue
        done = sorted(st['number'] for st in steps if st['state'] == bs.DONE and st['number'])
        waiting = [st for p in snap['quest']['paths'] for st in bs.steps(p['items'])
                   if st['state'] != bs.DONE and any(w['number'] == number for w in st['waits_on'])]
        names = [f'#{n}' for n in sorted(st['number'] for st in waiting if st['number'])] + [
            st['title'][:1].lower() + st['title'][1:] if st['title'].startswith('The ') else st['title']
            for st in waiting if not st['number']]
        said = ([f'{_and([f"#{n}" for n in done])} {"is" if len(done) == 1 else "are"} done'] if done else []) + (
            [f'{_and(names)} {"waits" if len(names) == 1 else "wait"} on it'] if names else [])
        return '; '.join(said) + '.' if said else ''
    return ''


def _waits_words(snap, now):
    """The lead's `--next` and `--waits-on` (#501 story 46): "Next: review it; it waits on you." ('' with no next)."""
    if not now.get('next'):
        return ''
    w = now.get('waits_on')
    who = ('you' if w == 'owner' else 'an agent' if w == 'agent' else
           f'#{w} {_title(snap, w)[0]}'.strip() if isinstance(w, int) else '')
    return f"Next: {now['next'].rstrip('.')}" + (f'; it waits on {who}.' if who else '.')


def _from_lead(snap, now, st):
    return {'number': st['number'], 'title': st['title'], 'url': st['url'], 'doing': now['doing'], 'next': _waits_words(snap, now),
            'story': now['story'], 'how': now['how'],
            'needs_owner': now.get('waits_on') == 'owner' or bool(now.get('paused')), 'lead': now}


def objective(snap):
    """The current objective, always a step of the Road (#649): the one a live lead is on (its ticket, or one under it;
    the newest lead first), else the paths' first step that needs the owner or an agent can do; None when neither.
    {'number', 'title', 'url', 'doing', 'next' (what comes next and who it waits on, the lead's), 'story', 'how',
    'needs_owner', 'lead' (the now-file when the objective is a lead's)}"""
    for now in leads_of(snap):
        st = step_of(snap, now.get('ticket'))
        if st:
            return _from_lead(snap, now, st)
    st = (snap.get('quest') or {}).get('objective')
    if not st:
        return None
    after = _next(snap, st['number'])
    doing = bs.STATES.get(st['state'], st['state']).capitalize() + '.' + (
        f" After it: #{after['number']} {after['title']}." if after and after['number'] else
        f" After it: {after['title']}." if after else '')
    return {'number': st['number'], 'title': st['title'], 'url': st['url'], 'doing': doing, 'next': '',
            'story': st['story'] or _how(snap, st['number']),
            'how': st['what_to_do'], 'needs_owner': st['state'] == bs.NEEDS_YOU, 'lead': None}


def _paused_html(now):
    return (f'<div class="story paused"><b>Paused by you:</b> {e(now["paused"])}. Say <code>go</code> to carry on.</div>'
            if now and now.get('paused') else '')


def _finished_html(snap):
    """The box of a finished Milestone, in gold (the prototype's `.objective.gold`; #652)."""
    m = bs.milestone_of(snap)
    steps = [st for p in snap['quest']['paths'] for st in bs.steps(p['items'])]
    done = sum(st['state'] == bs.DONE for st in steps)
    day = datetime.date.fromisoformat(m['finished']) if m['finished'] else None
    said = ([] if not steps else [f'{done} of its {len(steps)} steps are done; what is left is for a side quest or a later Milestone.'] if done < len(steps)
            else ['Its one step is done.' if done == 1 else f'All {done} steps are done.']) + (
        [f'Finished {day:%B} {day.day}.'] if day else [])
    return ('<div class="objective gold" data-state="objective"><div class="kicker">Milestone finished</div>'
            f'<div class="big">{e(m["title"])} is finished</div><div class="muted">{e(" ".join(said))}</div>'
            f'<div class="story"><b>What to do:</b> {say(NEXT_SAY)}</div></div><!--objective-->')


def _no_step_html(snap):
    """What the box says with no step open: what the Done list still waits for, or that it is met (#652)."""
    missing = [d['line'].rstrip('.') for d in (bs.milestone_of(snap) or {'done': []})['done'] if not d['met']]
    if bs.all_met(snap):
        return ('<div class="big">Every line of the Done list is met</div><div class="story"><b>What to do:</b> Say whether '
                f'{e(in_words(bs.milestone_of(snap)["title"]))} is finished: see Waits on you.</div>')
    if missing:
        head, how = f"No step is open. Not met yet: {'; '.join(missing)}.", 'Type `/milestone` to plan what is missing.'
    elif bs.milestone_of(snap) and snap['quest']['paths']:
        head, how = 'No step is open, and no Done list says when it is finished.', 'Type `/milestone` to write one.'
    else:
        head, how = 'No step is open.' if snap.get('quest') else 'Not known yet.', ''
    return f'<div class="muted">{e(head)}</div>' + (f'<div class="story"><b>What to do:</b> {say(how)}</div>' if how else '')


def objective_html(snap):
    """The current objective box (the prototype's page.js `quest`): its ticket, one line under it, How you got here,
    What to do; magenta when it needs the owner."""
    if bs.finished(snap):
        return _finished_html(snap)
    o = objective(snap)
    if not o:
        return ('<div class="objective" data-state="objective"><div class="kicker">Current objective</div>'
                f'{_no_step_html(snap)}</div><!--objective-->')
    name = f'#{o["number"]} {o["title"]}' if o['number'] else o['title']
    head = f'<a href="{e(o["url"])}" target="_blank" rel="noopener">{e(name)}</a>' if o['url'] else e(name)
    # whether a session leads is the board's, not the owner's (review-owner-2-1)
    sub = f"{o['doing'].rstrip('.')}. {o['next']}" if o['next'] else o['doing']
    return (f'<div class="objective{" you" if o["needs_owner"] else ""}" data-state="objective"{" data-you" if o["needs_owner"] else ""}>'
            f'<div class="kicker">Current objective</div><div class="big">{head}</div>'
            + (f'<div class="muted">{e(sub)}</div>' if sub else '')
            + _paused_html(o['lead'])
            + (f'<div class="story"><b>How you got here:</b> {e(o["story"])}</div>' if o['story'] else '')
            + (f'<div class="story"><b>What to do:</b> {say(o["how"])}</div>' if o['how'] else '') + '</div><!--objective-->')


def also(snap):
    """The work off the Road (#649), one piece each: every live lead on no step of it, then the agents at work on an open
    ticket off it, those of one spec together (and with the lead on it): [{'number', 'lead', 'agents'}]. An agent whose
    ticket is not known to be off the Road is in Agent activity only."""
    tickets = _tickets(snap)
    leads = leads_of(snap)

    def part_of(n):
        return (tickets.get(n) or {}).get('part_of', n)
    out = [{'number': n.get('ticket'), 'lead': n, 'agents': []} for n in leads if not step_of(snap, n.get('ticket'))]
    for a in snap.get('agents') or []:
        n = a.get('ticket')
        if a['status'] not in board_who.ACTIVE or n not in tickets or step_of(snap, n) or a['name'] in [x['session'] for x in leads]:
            continue
        work = next((w for w in out if w['number'] and part_of(w['number']) == part_of(n)), None)
        if not work:
            out.append({'number': n, 'lead': None, 'agents': [a]})
            continue
        work['agents'].append(a)
        if not work['lead'] and work['number'] != n:
            work['number'] = part_of(n)
    return out


def _also_html(snap, work):
    """One piece of work off the Road: its title and number, then what is done on it and what to type."""
    now, n = work['lead'], work['number']
    ticket = _tickets(snap).get(n)
    doing = now['doing'] if now else ''
    title = ('A side quest: ' if ticket['side'] else '') + ticket['title'] if ticket else doing
    name = title + (f' (#{n})' if n else '')
    url = _title(snap, n)[1] if n else ''
    if now:
        how = 'It waits on you: see Waits on you.' if now.get('waits_on') == 'owner' else now['how'] or 'Nothing to type.'
        sub = (f"{doing.rstrip('.')}. " if ticket else '') + how
    else:
        count = len(work['agents'])
        who = 'An agent is on it' if count == 1 else f'{count} agents are on it'
        asks = [a for a in work['agents'] if a['status'] == 'asking']
        sub = who + ((' and asks you' if count == 1 else ' and one asks you' if len(asks) == 1 else f' and {len(asks)} ask you')
                     + ': see Waits on you.' if asks else '; nothing to type.')
    head = f'<a href="{e(url)}" target="_blank" rel="noopener">{e(name)}</a>' if url else e(name)
    return f'<div class="work"><div class="big">{head}</div><div class="muted">{say(sub)}</div>{_paused_html(now)}</div>'


def also_html(snap):
    """Also going on (the prototype's second objective box); nothing with no work off the Road."""
    works = ''.join(_also_html(snap, w) for w in also(snap))
    return f'<div class="objective second"><div class="kicker">Also going on</div>{works}</div><!--also-->' if works else ''


# page.html's objective box, as it is; `.duo` and `.second` are the prototype of #647's (board-prototype-1206, proto.css)
CSS = '''
.duo{display:grid;gap:16px;margin:16px 0 6px;grid-template-columns:repeat(auto-fit,minmax(min(100%,280px),1fr));align-items:stretch}.duo>*{margin:0!important}
.objective{margin:16px 0 6px;border-left:6px solid var(--blue);padding:10px 14px 10px 16px;background:var(--panel);border-radius:0 10px 10px 0;overflow-wrap:anywhere}
.objective.you{border-color:var(--you);background:var(--you-bg)}
.objective .big{font-size:24px;font-weight:800;line-height:1.25}
.objective.gold{border-color:#d9a62a;background:var(--gold-bg)}
.objective.second{border-color:var(--held)}.objective.second .big{font-size:20px}.work+.work{margin-top:12px}
.story{font-size:17px;margin-top:6px}.story code,.work code{background:var(--bg);border:1px solid var(--rule);border-radius:5px;padding:0 5px;font-size:14px;display:inline-block;max-width:100%}
.objective .paused{color:var(--you);font-weight:600}
'''
