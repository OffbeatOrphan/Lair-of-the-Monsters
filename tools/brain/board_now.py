"""The status board's now-file part (#501; #505 builds it out): the lead session's now-file (written by `kf-now`,
rules.md "The lead session says what it is doing") and the current objective box it heads the main quest with.

Snapshot facts: `leads`, every live lead's NowFile, and `now`, the newest or None (board_snapshot.py): the newest now-file (`kf-now`, kf_now.py, one per
session in `<notes>/now/`) whose session herdr still lists. With none, the objective falls back to the paths' (the
quest's `objective`); the box does not say whether a session leads (review-owner-2-1).
"""
import json
import os

import board_snapshot as bs
import kf_now
from board_words import e, say

FIELDS = ('session', 'at', 'doing', 'ticket', 'next', 'waits_on', 'story', 'how', 'paused')


def live_sessions(listing):
    """The names of the sessions herdr lists (its agent list)."""
    return {a.get('name') for a in (listing.get('result') or {}).get('agents', []) if a.get('name')}


def read_leads(notes, live):
    """The now-files whose session is live, newest first. Returns (leads, errors): a now-file that cannot be read is
    skipped and said in one line."""
    found, errors = [], []
    try:
        names = sorted(os.listdir(kf_now.folder(notes)))
    except FileNotFoundError:
        return [], []
    for name in names:
        if not name.endswith('.json'):
            continue
        try:
            with open(os.path.join(kf_now.folder(notes), name)) as f:
                d = json.load(f)
            now = {k: d.get(k) for k in FIELDS}
            if not now['session'] or not now['at']:
                raise ValueError('no session or time in it')
        except (OSError, ValueError, AttributeError) as ex:
            errors.append(f'The now-file {name}: could not read ({ex})')
            continue
        if now['session'] in live:
            found.append(now)
    return sorted(found, key=lambda n: n['at'], reverse=True), errors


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
    return {'now': leads[0] if leads else None, 'leads': leads, 'errors': errors}


def leads_of(snap):
    """Every live lead of a snapshot, the newest (its `now`) first."""
    now = snap.get('now')
    return ([now] if now else []) + [n for n in snap.get('leads') or [] if not now or n['session'] != now['session']]


def _title(snap, number):
    quest = snap.get('quest') or {}
    for path in quest.get('paths') or []:
        for st in bs.steps(path['items']):
            if st['number'] == number:
                return st['title'], st['url']
    return '', f"https://github.com/{snap['repo']}/issues/{number}" if snap.get('repo') else ''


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


def _from_lead(snap, now):
    title, url = _title(snap, now['ticket']) if now.get('ticket') else ('', '')
    return {'number': now.get('ticket'), 'title': title, 'url': url, 'doing': now['doing'], 'next': _waits_words(snap, now),
            'story': now['story'], 'how': now['how'],
            'needs_owner': now.get('waits_on') == 'owner' or bool(now.get('paused')), 'lead': now, 'session': now}


def objective(snap):
    """The current objective: the lead's now-file when one leads on a ticket (a now-file naming none names no
    objective: review-all-1), else the paths' first step that needs the owner or
    an agent can do; None when neither. {'number', 'title', 'url', 'doing', 'next' (what comes next and who it waits
    on, the lead's), 'story', 'how', 'needs_owner', 'lead' (the now-file when the objective is the lead's), 'session'
    (the lead's now-file whenever a session leads)}"""
    now = snap.get('now')
    st = (snap.get('quest') or {}).get('objective')
    if now and (now.get('ticket') or not st):  # nothing on the paths: a lead on no ticket is still said, by its doing
        return _from_lead(snap, now)
    if not st:
        return None
    after = _next(snap, st['number'])
    doing = bs.STATES.get(st['state'], st['state']).capitalize() + '.' + (
        f" Next: #{after['number']} {after['title']}." if after and after['number'] else
        f" Next: {after['title']}." if after else '')
    return {'number': st['number'], 'title': st['title'], 'url': st['url'], 'doing': doing, 'next': '',
            'story': st['story'] or _how(snap, st['number']),
            'how': st['what_to_do'], 'needs_owner': st['state'] == bs.NEEDS_YOU, 'lead': None, 'session': now}


def objective_html(snap):
    """The current objective box (the prototype's page.js `quest`): its ticket, one line under it, How you got here,
    What to do; magenta when it needs the owner."""
    o = objective(snap)
    if not o:
        return ('<div class="objective" data-state="objective"><div class="kicker">Current objective</div>'
                '<div class="muted">No step is open.</div></div>')
    name = (f'#{o["number"]} {o["title"]}'.strip() if o['number'] else o['title']) or o['doing']  # never an empty title
    head = f'<a href="{e(o["url"])}" target="_blank" rel="noopener">{e(name)}</a>' if o['url'] else e(name)
    lead = o.get('session')
    # whether a session leads is the board's, not the owner's (review-owner-2-1)
    sub = ' '.join(w for w in (o['doing'] if name != o['doing'] else '', o['next']) if w)
    return (f'<div class="objective{" you" if o["needs_owner"] else ""}" data-state="objective"{" data-you" if o["needs_owner"] else ""}>'
            f'<div class="kicker">Current objective</div><div class="big">{head}</div>'
            + (f'<div class="muted">{e(sub)}</div>' if sub else '')
            + (f'<div class="story paused"><b>Paused by you:</b> {e(lead["paused"])}. Say <code>go</code> to carry on.</div>'
               if lead and lead.get('paused') else '')
            + (f'<div class="story"><b>How you got here:</b> {e(o["story"])}</div>' if o['story'] else '')
            + (f'<div class="story"><b>What to do:</b> {say(o["how"])}</div>' if o['how'] else '') + '</div>')


# page.html's objective box, as it is
CSS = '''
.objective{margin:16px 0 6px;border-left:6px solid var(--blue);padding:10px 14px 10px 16px;background:var(--panel);border-radius:0 10px 10px 0}
.objective.you{border-color:var(--you);background:var(--you-bg)}
.objective .big{font-size:24px;font-weight:800;line-height:1.25}
.story{font-size:17px;margin-top:6px}.story code{background:var(--bg);border:1px solid var(--rule);border-radius:5px;padding:0 5px;font-size:14px;display:inline-block;max-width:100%}
.objective .paused{color:var(--you);font-weight:600}
'''
