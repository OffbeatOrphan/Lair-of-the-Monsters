"""The status board's Waits on you (beside the current objective, #649; and the magenta strip at the very top whenever
anything stops work), and its row under the main quest (#501, #510): Side quests and When you have a minute; and the
open PRs read from the tracker.

Snapshot facts: `side_quests`, `chores` and `prs` (board_snapshot.py); Waits on you is worked out from `agents`,
`now`, the objective (board_now.objective) and `feeds` (a fix only the owner can make, #511). The tracker gives
the open PRs (the stuck ones are side quests), the `side-quest` issues (closed ones stay, gold) and the open `chore`
issues, each ending "Say: `<words>`".
"""
import json
import re

import board_agents
import board_now
import board_quest
import board_quest_page as bqp
import board_snapshot as bs
import board_who
from board_words import NEXT_SAY, e, purpose, say

ISSUES = 'nodes{number title url body state}'
CHORES = f'chores: issues(labels:["chore"],states:OPEN,first:30,orderBy:{{field:CREATED_AT,direction:ASC}}){{{ISSUES}}}'
SIDE_QUESTS = ('sideQuests: issues(labels:["side-quest"],first:30,orderBy:{field:UPDATED_AT,direction:DESC})'
               f'{{{ISSUES}}}')
SAY = re.compile(r'Say:\s*`([^`]+)`')
PRS = ('pullRequests(states:OPEN,first:30,orderBy:{field:UPDATED_AT,direction:DESC}){nodes{number title body isDraft '
       'headRefName baseRefName mergeable updatedAt url closingIssuesReferences(first:5){nodes{number title}} '
       'commits(last:1){nodes{commit{statusCheckRollup{state} checkSuites(first:10){nodes{checkRuns(first:50,'
       'filterBy:{checkType:ALL}){nodes{name status conclusion startedAt}}}}}}}}}')


def graphql(repo):
    """This part's fields of the tracker's one GraphQL query (statusboard.tracker_query), under its alias `asks`."""
    owner, name = repo.split('/')
    return f'asks: repository(owner:{json.dumps(owner)},name:{json.dumps(name)}){{{PRS} {CHORES} {SIDE_QUESTS}}}'



FAILED = {'FAILURE', 'TIMED_OUT', 'STARTUP_FAILURE', 'CANCELLED', 'ACTION_REQUIRED'}


def rerunning(commit):
    """Whether every check of a PR's last commit that failed is running again (#588). A check suite lists every attempt of
    its checks; the rollup only the newest, so a rerun cannot be told there (fixtures/2026-12-03-rerun-check)."""
    open_ = []
    for suite in (commit.get('checkSuites') or {}).get('nodes', []):
        last, failed = {}, set()
        for c in sorted(suite['checkRuns']['nodes'], key=lambda c: c.get('startedAt') or '9'):  # a queued one: the newest
            if c['conclusion'] in FAILED:
                failed.add(c['name'])
            last[c['name']] = c
        open_ += [last[n] for n in failed if last[n]['status'] != 'COMPLETED' or last[n]['conclusion'] in FAILED]
    return bool(open_) and all(c['status'] != 'COMPLETED' for c in open_)


def read_prs(repository):
    """The open PRs of the tracker's answer (this part's `repository`)."""
    prs = []
    for p in repository['pullRequests']['nodes']:
        commits = p['commits']['nodes']
        rollup = commits[0]['commit']['statusCheckRollup'] if commits else None
        prs.append({'number': p['number'], 'title': p['title'], 'draft': p['isDraft'], 'head': p['headRefName'],
                    'base': p['baseRefName'], 'mergeable': p['mergeable'], 'ci': rollup['state'] if rollup else None,
                    'rerun': rerunning(commits[0]['commit']) if commits else False,
                    'updated': p['updatedAt'], 'purpose': purpose(p.get('body')), 'url': p['url'],
                    'closes': [{'number': c['number'], 'title': c['title']} for c in p['closingIssuesReferences']['nodes']]})
    return prs


# until the sort in #493 labels issues `side-quest` (#501, story 37; Part 2 lifts it)
SORT_493 = "More once the sort in #493 marks them. Ask 'any good side quests?'"
ASK = "Ask 'any good side quests?'"  # once #493 is done (owner-2)
SORT = 493


def _sort_done(snap):
    """Whether the sort (#493) shows done on the main quest."""
    quest = snap.get('quest') or {}
    return any(st['number'] == SORT and st['state'] == bs.DONE for p in quest.get('paths') or [] for st in bs.steps(p['items']))


def _say(body):
    """The words a body ends on: its last "Say: `<words>`"; '' when it has none."""
    found = SAY.findall(body or '')
    return found[-1] if found else ''


def read_chores(repository):
    """The open `chore` issues, oldest first, each with the words to say: its body's last Say line, with its number, so
    the session that hears them does that chore and no other (#651)."""
    def words(c):
        said = _say(c['body'])
        return f"{said} (#{c['number']})" if said and not re.search(rf"#{c['number']}\b", said) else said
    return [{'number': c['number'], 'title': c['title'], 'url': c['url'], 'say': words(c)} for c in repository['chores']['nodes']]


def _stuck(pr):
    """Why an open PR is stuck ('it conflicts with main', 'its checks failed', or both); '' when it is not."""
    why = ([f"it conflicts with {pr['base']}"] if pr['mergeable'] == 'CONFLICTING' else []) + (
        ['its checks are running again'] if pr['rerun'] else ['its checks failed'] if pr['ci'] in ('FAILURE', 'ERROR') else [])
    return ' and '.join(why)


def read_side_quests(repository, prs, leads=(), agents=(), issues=None):
    """Side quests (#501, Part 1): the stuck open PRs, then the open `side-quest` issues, then the closed ones (they
    stay, gold). Until the sort in #493 labels some, there are no side-quest issues. What someone is on (board_who.on), or
    GitHub (a failed check running again), has nothing to say."""
    issues = issues or {}

    def on(own, branch=None):
        own = set(own)
        near = (t for n in own for t in board_who.under(n, issues) + board_who.above(n, issues))
        who = board_who.on(own.union(near), leads, agents, branch)
        said = board_who.names(who['leads'], who['agents'], own)
        return f'Being worked on: {said}.' if said else ''
    stuck = []
    for p in prs:
        why = _stuck(p)
        if why:
            who = on([c['number'] for c in p['closes']], p['head'])
            busy = who or p['rerun'] and p['mergeable'] != 'CONFLICTING'
            stuck.append({'kind': 'pr', 'number': p['number'], 'title': p['title'], 'url': p['url'], 'why': why, 'on': who,
                          'say': '' if busy else f"fix PR #{p['number']}", 'done': False})
    quests = []
    for i in repository['sideQuests']['nodes']:
        n, done = i['number'], i['state'] == 'CLOSED'
        busy = '' if done else on([n])
        claimed = not busy and not done and board_who.claimed([n], issues)
        who = 'Claimed, waiting.' if claimed else busy
        quests.append({'kind': 'issue', 'number': n, 'title': i['title'], 'url': i['url'], 'why': '', 'on': who, 'claimed': claimed,
                       'say': '' if done or who else _say(i['body']) or f'/kf #{n}', 'done': done})
    return stuck + [q for q in quests if not q['done']] + [q for q in quests if q['done']]


def gather(ctx):
    if ctx.tracker is None:
        return {}  # not read yet: keep what the snapshot has
    answer = ctx.tracker['asks']
    prs = read_prs(answer)
    side = read_side_quests(answer, prs, board_quest.read_before(ctx, board_now, 'leads'),
                            board_quest.read_before(ctx, board_agents, 'agents'), board_who.open_issues(ctx.tracker)[0])
    return {'prs': prs, 'side_quests': side, 'chores': read_chores(answer)}


def waits(snap):
    """What stops work until the owner acts, first first: [{'what', 'say'}] (`say` with commands in backticks)."""
    out = []
    for s in (snap.get('feeds') or {}).values():
        if s.get('owner_fix'):
            out.append({'what': f"{s['name']} cannot be read: {s.get('error') or 'it needs you'}", 'say': s['owner_fix']})
    leads = board_now.leads_of(snap)
    for now in leads:
        which = f" {now['session']}" if len(leads) > 1 else ''
        if now.get('paused'):
            out.append({'what': f"{now['paused']}: paused by you: say go to carry on", 'say': f'Say `go` in the lead session{which}.'})
        if now.get('waits_on') == 'owner':
            out.append({'what': f"The lead session{which} waits on you: {now['doing']}", 'say': now['how']})
    for a in snap.get('agents') or []:
        if a['status'] == 'asking':
            out.append({'what': f"Agent {a['name']} is asking you: {a['doing']}",
                        'say': f"Type `herdr agent focus {a['name']}` in a terminal to open its pane, and answer it there."})
    o = board_now.objective(snap)
    if o and o['needs_owner'] and not o['lead']:
        out.append({'what': f"#{o['number']} {o['title']}" if o['number'] else o['title'], 'say': o['how']})
    return out


def strip_html(snap):
    """The magenta strip across the very top: the first thing that waits on the owner; nothing when nothing does."""
    w = waits(snap)
    if not w:
        return ''
    more = f' <span class="more">(and {len(w) - 1} more below)</span>' if len(w) > 1 else ''
    return (f'<div class="strip" role="alert"><b>Waits on you:</b> {e(w[0]["what"])}. {say(w[0]["say"])}{more}</div>'
            '<!--strip-->')


def _about_the_milestone(snap):
    """What the Milestone itself asks of the owner (#652): whether it is finished once its Done list is met, by name; then
    the next one. It stops no work."""
    m = bs.milestone_of(snap)
    if bs.finished(snap):
        return [{'what': 'Pick your next Milestone', 'say': NEXT_SAY}]
    return [{'what': board_quest.finished_question(m['title']), 'say': 'Every line of its Done list is met. Say '
             f"`yes, {board_quest.in_words(m['title'])} is finished` in any session, or say what is missing."}] if bs.all_met(snap) else []


def waits_html(snap):
    """The Waits on you box, drawn beside the current objective (board_quest_page.section, #649)."""
    stopped = waits(snap)  # then what only the owner can start: it stops no work, so no strip and no magenta (#620)
    w = stopped + _about_the_milestone(snap) + [x for x in (snap.get('quest') or {}).get('owner_starts') or [] if x['what'] not in [i['what'] for i in stopped]]
    items = ''.join(f'<li><b>{e(i["what"])}</b><span class="say">{say(i["say"])}</span></li>' for i in w)
    body = f'<ul class="compact">{items}</ul>' if items else '<div class="muted">Nothing right now.</div>'
    return (f'<section id="waits" class="box{" you" if stopped else ""}"><div class="kicker">Waits on you</div>{body}</section>'
            '<!--waits-->')


def _side_html(snap):
    rows = []
    for q in snap.get('side_quests') or []:
        link = f'<a href="{e(q["url"])}" target="_blank" rel="noopener">'
        if q['kind'] == 'pr':
            head = f'<b>{link}Fix PR #{q["number"]}</a></b>: {e(q["why"])}' + (", so it can't merge." if q['say'] else '.')
        else:
            head = f'{link}#{q["number"]} {e(q["title"])}</a>'
        say_it = ('An agent does it. ' if q['kind'] == 'pr' else '') + f'Say: <code>{e(q["say"])}</code>'
        icon = (bs.DONE if q['done'] else bs.FREE if q['say'] else bs.CLAIMED if q.get('claimed') else bs.WORKING)
        rows.append(f'<li class="q"{" data-done" if q["done"] else ""}>'
                    f'{bqp.icon(icon)}<div>{head}'
                    + (f' <span class="say">{say_it}</span>' if q['say'] and not q['done'] else
                       f' <span class="say">{e(q["on"])}</span>' if q['on'] else '') + '</div></li>')
    if not any(q['kind'] == 'issue' for q in snap.get('side_quests') or []):
        rows.append(f'<li class="muted later">{e(ASK if _sort_done(snap) else SORT_493)}</li>')
    return (f'<section id="side" class="box"><div class="kicker">Side quests</div><ul class="compact">{"".join(rows)}</ul>'
            '</section><!--side-->')


def _chores_html(snap):
    rows = ''.join(f'<li><a href="{e(c["url"])}" target="_blank" rel="noopener">{e(c["title"])}</a>'
                   + (f'<span class="say">Say in any session: <code>{e(c["say"])}</code></span>' if c['say'] else '')
                   + '</li>' for c in snap.get('chores') or [])
    body = f'<ul class="compact">{rows}</ul>' if rows else '<div class="muted">No chore right now.</div>'
    return (f'<section id="chores" class="box"><div class="kicker">When you have a minute</div>{body}</section>'
            '<!--chores-->')


def section(snap):
    """The row under the main quest (the prototype's page.js `side`): two framed cards, small headings."""
    return f'<div class="side">{_side_html(snap)}{_chores_html(snap)}</div>'


# page.html's side cards and the strip, as they are
CSS = '''
.strip{background:var(--you-bg);border-bottom:3px solid var(--you);padding:10px max(3vw,16px);font-weight:700}
.strip .more{font-weight:400;color:var(--muted)}
.side{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:18px;align-items:start}
.side>section{margin:0}
.box{border:1.5px solid var(--rule);border-radius:12px;padding:14px 16px;overflow-wrap:anywhere}
.box.you{border-color:var(--you);border-width:2.5px;background:var(--you-bg)}
.box.you .kicker{color:var(--you)}
.compact{list-style:none;padding:0;margin:8px 0 0}
.compact li{padding:8px 0;border-top:1px solid var(--rule)}
.compact li.q{display:grid;grid-template-columns:28px 1fr;gap:10px}
.compact li.later{font-size:16px}
.compact li[data-done]{color:var(--gold)}
.say{display:block;font-size:15px;color:var(--muted);margin-top:2px}
.say code{background:var(--panel);border-radius:5px;padding:0 5px;color:var(--ink);font-size:14px;white-space:normal;overflow-wrap:anywhere}
'''
