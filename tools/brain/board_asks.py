"""The status board's Waits on you (beside the current objective, #649; and the magenta strip at the very top whenever
anything stops work), and its row under the main quest (#501, #510): Side quests, the stuck PRs (only while there is one, #711) and When
you have a minute; and the open PRs read from the tracker.

Snapshot facts: `side_quests`, `stuck_prs`, `chores` and `prs` (board_snapshot.py); Waits on you is worked out from `agents`,
`now`, the objective (board_now.objective) and `feeds` (a fix only the owner can make, #511). The tracker gives
the open PRs, the `side-quest` issues (done ones stay, gold, until the next
Milestone is set) and the open `chore` issues, each ending "Say: `<words>`". A saved side quest's ticket has no assignee
and a line `Saved: branch side-<n>, <what is left>` in its text (stands); picking it up assigns it again (#653). One the
owner picked to run after another has the line PICKED there (#656). The box's order, its two parts (Accepted, Available) and
its numbers are in_the_box's.
"""
import json
import re

import apprepo
import board_agents
import board_now
import board_quest
import board_quest_page as bqp
import board_snapshot as bs
import board_who
import kf_state
from board_words import NEXT_SAY, e, in_words, purpose, say

ISSUES = 'nodes{number title url body state}'
CHORES = f'chores: issues(labels:["chore"],states:OPEN,first:30,orderBy:{{field:CREATED_AT,direction:ASC}}){{{ISSUES}}}'
SAY = re.compile(r'Say:\s*`([^`]+)`')
# the tickets above one, six deep (a chain of single parents costs GitHub nothing; a nested list would)
ABOVE = 'parent{number ' * 6 + '}' * 6
# the open and the done side quests apart, so done ones never push open ones out
SIDE_QUESTS = ('sideQuests: issues(labels:["side-quest"],states:OPEN,first:100,orderBy:{field:CREATED_AT,direction:ASC}){nodes{number '
               'title url body assignees(first:1){nodes{login}} blockedBy(first:20){nodes{number title state ' + ABOVE + '}} ' + ABOVE + '}} '
               'doneSideQuests: issues(labels:["side-quest"],states:CLOSED,first:100,orderBy:{field:UPDATED_AT,direction:DESC})'
               '{nodes{number title url closedAt stateReason ' + ABOVE + '}}')
# every Milestone's map; its label events say when it was made the current one
MILESTONES = (f'milestones: issues(labels:{json.dumps(list(kf_state.MILESTONE_LABELS))},first:50,orderBy:{{field:CREATED_AT,'
              'direction:DESC}){nodes{number labels(first:20){nodes{name}} timelineItems(itemTypes:[LABELED_EVENT],last:20)'
              '{nodes{... on LabeledEvent{createdAt label{name}}}}}}')
PRS = ('pullRequests(states:OPEN,first:30,orderBy:{field:UPDATED_AT,direction:DESC}){nodes{number title body isDraft '
       'headRefName headRefOid baseRefName mergeable updatedAt url closingIssuesReferences(first:20){nodes{number title ' + ABOVE + '}} '
       'commits(last:1){nodes{commit{statusCheckRollup{state} checkSuites(first:10){nodes{checkRuns(first:50,'
       'filterBy:{checkType:ALL}){nodes{name status conclusion startedAt}}}}}}}}}')


def stands(number):
    """Finds where a side quest stands, the line sidequest.py keeps in its ticket's text: ('Saved' or, once it is claimed again,
    'Picked up'; the branch and what is left). Any other line starting so is the ticket's own words."""
    return re.compile(rf'^(Saved|Picked up): (branch side-{number}(?:-\S+)?, .*)$', re.M)


PICKED = 'In line: the owner picked it'  # the line sidequest.py keeps in the text of a picked side quest until it starts (#656)
IN_LINE = re.compile(rf'^{PICKED}[ \t]*\r?$', re.M)


def _repository(repo):
    owner, name = repo.split('/')
    return f'repository(owner:{json.dumps(owner)},name:{json.dumps(name)})'


def graphql(repo, app=None):
    """This part's fields of the tracker's one GraphQL query (statusboard.tracker_query), under its alias `asks`; the app's
    PRs under `prs` when it has a repo of its own (apprepo.py)."""
    if app in (None, repo):
        return f'asks: {_repository(repo)}{{{PRS} {CHORES} {SIDE_QUESTS} {MILESTONES}}}'
    return f'asks: {_repository(repo)}{{{CHORES} {SIDE_QUESTS} {MILESTONES}}} prs: {_repository(app)}{{{PRS}}}'


def join_prs(data):
    """The tracker's answer with the app's PRs where one repo's would be, each holding the workshop's tickets its text names in
    place of the app's own. A ticket that is not open has no title here."""
    if data.get('prs') and data.get('asks'):
        issues = board_who.open_issues(data)[0]
        data['asks']['pullRequests'] = {'nodes': [
            dict(p, closingIssuesReferences={'nodes': [issues.get(n) or {'number': n, 'title': ''} for n in apprepo.tickets_named(p['body'])]})
            for p in data.pop('prs')['pullRequests']['nodes']]}
    return data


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


IDEAS = 'Type `/side-quest` to see what fits now, or put your own idea after it.'  # with no side quest to start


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


def milestones_of(repository, issues, road):
    """(is_on, holds), each asked of a ticket's number. is_on: the ticket is the Road's, a paused Milestone's or left over from
    a finished one (the next sort's, #652): it is, or is under, such a map or a step the main quest draws (a step's blocker is
    drawn and may be on no map). holds: waiting on it makes sense; a paused or finished Milestone's step may never close."""
    maps = {m['number']: {x['name'] for x in m['labels']['nodes']} for m in repository['milestones']['nodes']}
    steps = {st['number'] for p in (road or {}).get('paths') or [] for st in bs.steps(p['items']) if st['number']}
    over = ((road or {}).get('milestone') or {}).get('finished') is not None
    parent = {n: (i.get('parent') or {}).get('number') for n, i in (issues or {}).items()}
    closing = [c for p in repository['pullRequests']['nodes'] for c in p['closingIssuesReferences']['nodes']]
    blockers = [b for i in repository['sideQuests']['nodes'] for b in i['blockedBy']['nodes']]
    for t in closing + blockers + repository['sideQuests']['nodes'] + repository['doneSideQuests']['nodes']:
        while t and t.get('parent'):
            parent[t['number']] = t['parent']['number']
            t = t['parent']

    def found(number):
        """The nearest such step or map at or above a ticket, or None."""
        seen = set()
        while number and number not in seen:
            if number in maps or number in steps:
                return number
            seen.add(number)
            number = parent.get(number)
        return None

    def holds(number):
        at = found(number)
        return at is None or (not over if at in steps else kf_state.CURRENT in maps[at] and kf_state.FINISHED not in maps[at])
    return lambda number: found(number) is not None, holds


def read_done(repository):
    """The side quests done since a Milestone was last set, the newest first (they stay, gold, until the next is set); a
    dropped one is not done."""
    set_at = max((ev['createdAt'] for m in repository['milestones']['nodes'] for ev in m['timelineItems']['nodes']
                  if ev['label']['name'] == kf_state.CURRENT), default='')
    return sorted((i for i in repository['doneSideQuests']['nodes'] if i['closedAt'] >= set_at
                   and i['stateReason'] not in ('NOT_PLANNED', 'DUPLICATE')), key=lambda i: i['closedAt'], reverse=True)


def put_in_line(quests, waits, picked):
    """The quests the owner picked (`picked`, their numbers) that wait only on quests picked too, or started: next in line, with
    nothing to type (#656). One behind a quest that waits on other work, was saved or was never picked is only blocked."""
    def coming(n):
        q = next((q for q in quests if q['number'] == n), None)
        return q and (q['state'] in (bs.WORKING, bs.CLAIMED, bs.NEXT) or q['state'] == bs.FREE and n in picked)
    for _ in quests:  # one behind another: each round may put one more in line
        for q in quests:
            if q['number'] in picked and q['state'] == bs.HELD and all(map(coming, waits[q['number']])):
                q.update(state=bs.NEXT, on=f"Next in line, {board_quest.after(waits[q['number']])}.", say='')


def in_the_box(quests, waits, picked):
    """The open side quests in the box's order (#656). Accepted first: what is started, next in line, saved, or
    picked with its turn come, what is linked together (board_quest.paths), a line joining two rows only when the lower one waits
    on the upper one (`linked`); the path being worked on first, then one in line. Then
    Available: the free ones, each with its number (`place`) to accept it by, then those that only wait."""
    mine = {}
    for q in quests:
        q['accepted'] = q['accepted'] or q['state'] in (bs.WORKING, bs.CLAIMED, bs.NEXT) or bool(q['saved']) or q['state'] == bs.FREE and q['number'] in picked
        if q['accepted']:
            mine[q['number']] = q

    def turn(path):
        return min(0 if q['state'] == bs.WORKING else 1 if q['state'] == bs.NEXT or q['number'] in picked else 2 for q in path)
    links = [(b, n) for n in mine for b in waits.get(n, ()) if b in mine]
    behind = {n: {b for b, held in links if held == n} for n in mine}
    lines = []
    for path in board_quest.paths(mine, links):
        rows = board_quest.joined(list(board_quest.keys_of(path)), behind)
        lines.append([mine[n] for n, _, _ in rows])
        for n, linked, others in rows:
            unsaid = [x for x in others if not re.search(rf'#{x}\b', mine[n]['on'])]
            mine[n].update(linked=linked, on=' '.join(w for w in (mine[n]['on'], f'A{board_quest.after(unsaid)[1:]}.' if unsaid else '') if w))
    lines.sort(key=turn)
    rest = [q for q in quests if not q['accepted']]
    free = [q for q in rest if q['state'] == bs.FREE]
    for place, q in enumerate(free, 1):
        q['place'] = place
    return [q for line in lines for q in line] + free + [q for q in rest if q['state'] != bs.FREE]


def who_is_on(own, issues, leads, agents, branch=None):
    """Who is on the tickets `own`, one under or over them, or a PR's `branch` (board_who.on's answer)."""
    near = {t for n in own for t in board_who.under(n, issues) + board_who.above(n, issues)}
    return board_who.on({*own, *near}, leads, agents, branch)


REVIEWER = re.compile(r'rev(iew)?[\d-]')  # how a reviewer's name starts (docs/agents/review-brief.md): it may change nothing


def _how_it_stands(pr, tickets, issues, leads, agents):
    """(state, words) of a PR that cannot merge (#711). "Being fixed" only with someone at work on it: not a reviewer, nor
    one that waits on the owner. "No one is on it" only when the sessions and agents were read."""
    own = {*tickets, pr['number']}
    who = who_is_on(own, issues, leads, [a for a in agents or () if not REVIEWER.match(a['name'])], pr['head'])
    at_work = ([n for n in who['leads'] if n.get('waits_on') != 'owner' and not n.get('paused')],
               [a for a in who['agents'] if a['status'] != 'asking'])
    if any(at_work):
        return bs.WORKING, f'Being fixed by {board_who.names(*at_work, own)}.'
    if pr['rerun'] and pr['mergeable'] != 'CONFLICTING':
        return bs.WORKING, 'GitHub is running its checks again.'
    stuck = f'Stuck: {_stuck(pr)}.'
    if who['leads'] or who['agents']:
        return bs.NEEDS_YOU, f"{stuck} On it, but waiting on you: {board_who.names(who['leads'], who['agents'], own)}."
    if leads is None or agents is None:
        return bs.STUCK, f'{stuck} Who is on it could not be read.'
    left = [f"{a['name']} was on it and is idle." if a['status'] == 'idle' else board_who.left_words(a, pr['number'])
            for a in who['left'] if a['status'] != 'stopped']
    return bs.STUCK, ' '.join([stuck, *(left or ['No one is on it.'])])


def read_stuck_prs(repository, prs, leads=(), agents=(), issues=None, road=None):
    """The open PRs that cannot merge, off the Road and off a paused Milestone (#653), each with how it stands: never side
    quests, which the owner asks for (#711). `leads` or `agents` None: not read."""
    issues, out = issues or {}, []
    is_on, _ = milestones_of(repository, issues, road)
    for p in prs:
        tickets = [c['number'] for c in p['closes']] or [int(n) for n in re.findall(r'#(\d+)', p['title'])]
        if _stuck(p) and not any(is_on(n) for n in tickets):
            state, words = _how_it_stands(p, tickets, issues, leads, agents)
            to_say = state == bs.STUCK and leads is not None and agents is not None
            out.append({'number': p['number'], 'title': p['title'], 'url': p['url'], 'state': state, 'words': words,
                        'say': f"fix PR #{p['number']}" if to_say else ''})
    return out


def read_side_quests(repository, leads=(), agents=(), issues=None, road=None):
    """Side quests, only what is off the Road and off a paused Milestone (#653; `road` the Quest): the open `side-quest`
    issues as the box shows them (in_the_box), then the done ones (read_done). What someone is on (board_who.on), or waits
    on another, has nothing to say. A step of a paused or finished Milestone is not waited on."""
    issues = issues or {}
    is_on, holds = milestones_of(repository, issues, road)

    def quest_of(i):
        return {'number': i['number'], 'title': i['title'], 'url': i['url'], 'on': '', 'saved': '',
                'state': bs.DONE, 'say': '', 'accepted': False, 'linked': False, 'place': None}
    quests, waits, picked = [], {}, set()
    for i in repository['sideQuests']['nodes']:
        n, q = i['number'], quest_of(i)
        if is_on(n):
            continue
        quests.append(q)
        blockers = [b for b in i['blockedBy']['nodes'] if b['state'] != 'CLOSED' and holds(b['number'])]
        waits[n] = {b['number'] for b in blockers}
        waiting = 'Waits on ' + '; '.join(f"#{b['number']} {board_quest.clean(b['title'])}" for b in blockers) + '.' if blockers else ''
        words, claimed, saved = f'/side-quest #{n}', bool(i['assignees']['nodes']), [
            where for word, where in stands(n).findall(i['body'] or '') if word == 'Saved']
        if IN_LINE.search(i['body'] or '') and not claimed:
            picked.add(n)
        q['accepted'] = claimed
        who = who_is_on([n], issues, leads, agents)
        busy = board_who.names(who['leads'], who['agents'], [n])
        idle = next((a for a in who['left'] if a['status'] == 'idle'), None)
        if saved and not claimed:  # saving gives up the claim, while the session that did it may still be open
            q.update(state=bs.HELD if waiting else bs.FREE, saved=' '.join(saved[-1].replace('`', '').split()).rstrip('.') + '.', on=waiting, say=words)
        elif busy:
            q.update(state=bs.WORKING, on=f'Being worked on: {busy}.')
        elif waiting:
            q.update(state=bs.HELD, on=waiting)
        elif claimed and idle:
            q.update(state=bs.CLAIMED, on='Claimed, waiting. ' + board_who.left_words(idle, n, '/side-quest'))
        elif claimed:
            q.update(state=bs.CLAIMED, on='Claimed, but no session is on it now.', say=words)
        else:
            q.update(state=bs.FREE, say=words)
    put_in_line(quests, waits, picked)
    ordered = board_quest.in_order([q['number'] for q in quests], waits)
    quests.sort(key=lambda q: ordered.index(q['number']))
    return in_the_box(quests, waits, picked) + [quest_of(i) for i in read_done(repository) if not is_on(i['number'])]


def gather(ctx):
    if ctx.tracker is None:
        return {}  # not read yet: keep what the snapshot has
    answer = ctx.tracker['asks']
    prs = read_prs(answer)
    # GitHub says UNKNOWN while it works out a PR's conflicts, as after each merge: what was known of the same commit stands
    known, head = ctx.kept.get('mergeable', {}), {p['number']: p.get('headRefOid') for p in answer['pullRequests']['nodes']}
    for p in prs:
        p['mergeable'] = known.get((p['number'], head[p['number']]), 'UNKNOWN') if p['mergeable'] == 'UNKNOWN' else p['mergeable']
    ctx.kept['mergeable'] = {(p['number'], head[p['number']]): p['mergeable'] for p in prs}
    known_so_far = (board_quest.read_before(ctx, board_now, 'leads'), board_quest.read_before(ctx, board_agents, 'agents'),
                    board_who.open_issues(ctx.tracker)[0], board_quest.read_before(ctx, board_quest, 'quest'))
    return {'prs': prs, 'side_quests': read_side_quests(answer, *known_so_far),
            'stuck_prs': read_stuck_prs(answer, prs, *known_so_far), 'chores': read_chores(answer)}


def waits(snap):
    """What stops work until the owner acts, first first: [{'what', 'say'}] (`say` with commands in backticks)."""
    out = []
    for s in (snap.get('feeds') or {}).values():
        if s.get('owner_fix'):
            out.append({'what': f"{s['name']} cannot be read: {s.get('error') or 'it needs you'}", 'say': s['owner_fix']})
    leads = board_now.leads_of(snap)
    for now in leads:
        which = f" {board_who.called(now)}" if len(leads) > 1 else ''
        if now.get('paused'):
            out.append({'what': f"{now['paused']}: paused by you: say go to carry on", 'say': f'Say `go` in the lead session{which}.'})
        if now.get('waits_on') == 'owner':
            out.append({'what': f"The lead session{which} waits on you: {now['doing']}", 'say': now['how']})
    waiting = [n['session'] for n in leads if n.get('waits_on') == 'owner']  # said above already
    for a in snap.get('agents') or []:
        if a['status'] == 'asking' and a['name'] not in waiting:
            out.append({'what': f"Agent {board_who.called(a)} is asking you: {a['doing']}",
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
             f"`yes, {in_words(m['title'])} is finished` in any session, or say what is missing."}] if bs.all_met(snap) else []


def waits_html(snap):
    """The Waits on you box, drawn beside the current objective (board_quest_page.section, #649)."""
    stopped = waits(snap)  # then what only the owner can start: it stops no work, so no strip and no magenta (#620)
    w = stopped + _about_the_milestone(snap) + [x for x in (snap.get('quest') or {}).get('owner_starts') or [] if x['what'] not in [i['what'] for i in stopped]]
    items = ''.join(f'<li><b>{e(i["what"])}</b><span class="say">{say(i["say"])}</span></li>' for i in w)
    for x in snap.get('left') or []:  # the words of a closed helper whose lead is gone (kf-close-panes, #674)
        which = f"{x['name']} (#{x['ticket']})" if x['ticket'] else x['name']
        done = f"Once read, say in any session, with your answer if it asks something: `kf-close-panes --read {x['name']}`"
        items += f'<li><b>From {e(which)}, a helper that has finished</b><div class="left">{e(x["text"])}</div><span class="say">{say(done)}</span></li>'
    body = f'<ul class="compact">{items}</ul>' if items else '<div class="muted">Nothing right now.</div>'
    return (f'<section id="waits" class="box{" you" if stopped else ""}"><div class="kicker">Waits on you</div>{body}</section>'
            '<!--waits-->')


def _quest_html(q):
    """A side quest's row: its icon, the number to accept it by when it is free, what it is, and who is on it or what to type."""
    head = f'<a href="{e(q["url"])}" target="_blank" rel="noopener">#{q["number"]} {e(q["title"])}</a>'
    place = f'<b class="place">{q["place"]}</b> ' if q['place'] else ''
    how = 'Say' if not q['saved'] else 'Then pick it up' if q['state'] == bs.HELD else 'Pick it up'
    to_type = q['say'] and not place  # its number says it, with the line under Available
    words = ' '.join(w for w in (f"Saved: {q['saved']}" if q['saved'] else '', q['on'], f"{how}: `{q['say']}`" if to_type else '') if w)
    return (f'<li class="q{" linked" if q["linked"] else ""}"{" data-done" if q["state"] == bs.DONE else ""}>{bqp.icon(q["state"])}<div>{place}{head}'
            + (f' <span class="say">{say(words)}</span>' if words else '') + '</div></li>')


def _side_html(snap):
    """The Side quests box (#656): Accepted, Available, then the done ones, in the facts' order (in_the_box)."""
    quests = snap.get('side_quests') or []
    accepted, done = [q for q in quests if q['accepted']], [q for q in quests if q['state'] == bs.DONE]
    available = [q for q in quests if q not in accepted + done]
    free = sum(bool(q['place']) for q in available)

    def part(name, part_of, more=''):
        return f'<div class="kicker part">{name}</div><ul class="compact">{"".join(map(_quest_html, part_of))}{more}</ul>' if part_of else ''
    words = 'Type `/side-quest 1` in a new session to accept it.' if free == 1 else (
        f'Type `/side-quest 1 {min(free, 3)}` in a new session to accept some.')
    accept = f'<li class="muted later">{say(words)}</li>' if free else ''
    rows = ''.join(map(_quest_html, done))
    if not any(q['say'] for q in quests):
        rows += f'<li class="muted later">{say(IDEAS)}</li>'
    return (f'<section id="side" class="box"><div class="kicker">Side quests</div>{part("Accepted", accepted)}{part("Available", available, accept)}'
            + (f'<ul class="compact">{rows}</ul>' if rows else '') + '</section><!--side-->')


def _stuck_html(snap):
    """The stuck PRs' box (#711), drawn only while there is one; its heading fits one that is being fixed too."""
    def row(p):
        words = p['words'] + (f" An agent does it. Say: `{p['say']}`" if p['say'] else '')
        return (f'<li class="q">{bqp.icon(p["state"])}<div><a href="{e(p["url"])}" target="_blank" rel="noopener">PR #{p["number"]} '
                f'{e(p["title"])}</a> <span class="say">{say(words)}</span></div></li>')
    rows = ''.join(map(row, snap.get('stuck_prs') or []))
    return f'<section id="fixes" class="box"><div class="kicker">Fixes not in yet</div><ul class="compact">{rows}</ul></section><!--fixes-->' if rows else ''


def _chores_html(snap):
    rows = ''.join(f'<li><a href="{e(c["url"])}" target="_blank" rel="noopener">{e(c["title"])}</a>'
                   + (f'<span class="say">Say in any session: <code>{e(c["say"])}</code></span>' if c['say'] else '')
                   + '</li>' for c in snap.get('chores') or [])
    body = f'<ul class="compact">{rows}</ul>' if rows else '<div class="muted">No chore right now.</div>'
    return (f'<section id="chores" class="box"><div class="kicker">When you have a minute</div>{body}</section>'
            '<!--chores-->')


def section(snap):
    """The row under the main quest (the prototype's page.js `side`): framed cards, small headings."""
    return f'<div class="side">{_side_html(snap)}{_stuck_html(snap)}{_chores_html(snap)}</div>'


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
.left{white-space:pre-wrap;font-size:16px;margin-top:4px}
.part{margin-top:14px}.place{border:1.5px solid var(--rule);border-radius:6px;padding:0 6px;font-size:15px}
.compact li.linked{position:relative}.compact li.linked+li{border-top-color:transparent}.compact li.q>.ic{position:relative;background:var(--bg);border-radius:50%}
.compact li.linked::before{content:"";position:absolute;left:12px;top:22px;bottom:-22px;width:4px;background:var(--rule)}
.compact li[data-done]{color:var(--gold)}
.say{display:block;font-size:15px;color:var(--muted);margin-top:2px}
.say code{display:inline-block;max-width:100%;background:var(--panel);border-radius:5px;padding:0 5px;color:var(--ink);font-size:14px;white-space:normal;overflow-wrap:anywhere}
'''
