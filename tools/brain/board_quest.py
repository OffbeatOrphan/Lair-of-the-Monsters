"""The status board's main quest facts (#501, #506): the map the owner labelled `milestone:current`, its steps
(sub-issues, the issues blocking them, its "Not yet specified" pieces), worked out into paths and barriers, each
step's state, "What to do" and "How you got here", and the objective when no session leads.

Snapshot fact: `quest`, a Quest or None (board_snapshot.py; samples board_samples.QUEST, FOUR_PATHS, NO_MILESTONE).
Its part of the tracker's one GraphQL call goes in graphql() (statusboard.tracker_query), read back from the answer
in gather (ctx.tracker).
"""
import datetime
import functools
import json
import re
import subprocess

import board_agents
import board_now
import board_snapshot as bs
import board_who
import brain_state as kf_state
import prwatch
from board_words import NEXT_SAY, in_words, purpose, section_of

# what the main quest says with no map labelled `milestone:current`, and with one that has no step yet (only the owner sets
# the Milestone, with /milestone: rules.md "Only the owner sets the Milestone"; commands in backticks, board_words.say)
NO_MILESTONE_SAY = f'No Milestone is set. {NEXT_SAY}'
PLANNED_SAY = ('You approved this Milestone, and its steps are being put in. Still empty in a few minutes? Type `/milestone`: '
               'it carries on.')
OWNER_LABELS = {'wayfinder:grilling', 'ready-for-human', 'needs-info'}  # a step the owner starts in a session
AGENT_LABELS = {'ready-for-agent'}  # a step an agent does
OWNERS_TURN = 'needs you when its turn comes'  # a held ticket for the owner, in a spec a session builds (#767)


def _order(key):
    """Tickets by number, then pieces (not a ticket yet) by name."""
    return (isinstance(key, str), key)


def _acyclic(links):
    """The links, less any that would close a loop (a loop in the tracker must not hang the board)."""
    held_by = {}

    def reaches(a, b):
        seen, todo = set(), [a]
        while todo:
            x = todo.pop()
            if x == b:
                return True
            if x not in seen:
                seen.add(x)
                todo += [h for h, held in kept if held == x]
        return False
    kept = []
    for h, held in sorted(set(links), key=lambda link: (_order(link[0]), _order(link[1]))):
        if h != held and not reaches(h, held):  # would held then (transitively) hold h?
            kept.append((h, held))
    for h, held in kept:
        held_by.setdefault(held, []).append(h)
    return kept, held_by


def keys_of(items):
    """Every step key of a path's items, barriers opened, in order."""
    for it in items:
        if it['kind'] == 'barrier':
            yield from keys_of(it['items'])
        else:
            yield it['key']


def _no_empty(items):
    """The items less any barrier left holding nothing (a step moved out of it, owner-2)."""
    out = []
    for it in items:
        if it['kind'] == 'barrier':
            it = dict(it, items=_no_empty(it['items']))
            if not it['items']:
                continue
        out.append(it)
    return out


def _where(items, key):
    """The list holding a step's item, and its index there."""
    for i, it in enumerate(items):
        if it['kind'] == 'step' and it['key'] == key:
            return items, i
        if it['kind'] == 'barrier':
            got = _where(it['items'], key)
            if got:
                return got
    return None


def paths(steps, links, done=(), first=None):
    """The paths from blocking links alone: `steps` the keys (ticket numbers, or a piece's name), `links` (holder,
    held) pairs, `done` the keys that are done, `first` the objective's key (its path comes first). Steps linked
    together are a path, except that a step waiting on two or more paths of two steps or more joins none of them to
    the others: it sits on one path, behind its barrier (below). A path is a list of items: {'kind': 'step', 'key'}
    or {'kind': 'barrier', 'holder', 'lifted', 'items'}. Inside a path: done steps, then steps nothing in it holds, then a barrier for each step that holds
    another, with the steps behind it, nested. A step held by several sits behind an open holder's barrier (the
    deepest, then the highest), so a step never shows behind a lifted barrier while something open holds it."""
    done = set(done)
    keys = set(steps) | {k for link in links for k in link}
    links, held_by = _acyclic(links)

    depth = {}

    def deep(k):
        if k not in depth:
            depth[k] = 1 + max((deep(h) for h in held_by.get(k, [])), default=-1)
        return depth[k]

    parent = {}
    for k, holders in held_by.items():
        parent[k] = max(holders, key=lambda h: (h not in done, deep(h), _order(h)))

    def container(members):
        members = sorted(members, key=lambda k: (k not in done, _order(k)))
        items = [{'kind': 'step', 'key': k} for k in members]
        for k in members:
            behind = [m for m, p in parent.items() if p == k]
            if not behind:
                continue
            inner = container(behind)
            if k in done:
                items.append({'kind': 'barrier', 'holder': k, 'lifted': True, 'items': inner})
                continue
            # a closed barrier sits above the first step it still holds: the done ones it held stay above it, with
            # what they hold; one that holds nothing open is not drawn (owner-2)
            above = [it for it in inner if it['kind'] == 'step' and it['key'] in done]
            ks = {it['key'] for it in above}
            above += [it for it in inner if it['kind'] == 'barrier' and it['holder'] in ks]
            rest = [it for it in inner if it not in above]
            items += above
            if any(key not in done for key in keys_of(rest)):
                items.append({'kind': 'barrier', 'holder': k, 'lifted': False, 'items': rest})
            else:
                items += rest
        return items

    def after_its_holders(items):
        """A step whose holders on its path are all done comes after every one of them (owner-2): moved, with its own
        barrier, to just after the last of them drawn."""
        for k in list(keys_of(items)):
            hs = [h for h in held_by.get(k, []) if h in set(keys_of(items))]
            if len(hs) < 2 or any(h not in done for h in hs):
                continue
            order = list(keys_of(items))
            last = max(hs, key=order.index)
            if order.index(k) > order.index(last):
                continue
            home, at = _where(items, k)
            moved = [home.pop(at)]
            if at < len(home) and home[at]['kind'] == 'barrier' and home[at]['holder'] == k:
                moved.append(home.pop(at))
            there, i = _where(items, last)
            there[i + 1:i + 1] = moved
        return _no_empty(items)

    # the paths, grown holders first: a step joins its holders' paths, unless it waits on two or more paths that are
    # chains already (two steps or more): then it sits on its barrier's holder's path alone and merges nothing (#501,
    # story 19: no step "where the paths meet")
    group = {k: k for k in keys}

    def root(k):
        while group[k] != k:
            group[k] = group[group[k]]
            k = group[k]
        return k
    size = {k: 1 for k in keys}
    for k in sorted(keys, key=lambda k: (deep(k), _order(k))):
        roots = {root(h) for h in held_by.get(k, [])}
        if sum(size[r] > 1 for r in roots) > 1:
            roots = {root(parent[k])}
        for r in roots:
            a, b = root(k), r
            if a != b:
                group[a] = b
                size[b] += size[a]
    sets = {}
    for k in keys:
        sets.setdefault(root(k), set()).add(k)
    ordered = sorted(sets.values(), key=lambda ks: (first not in ks, min(_order(k) for k in ks)))
    return [after_its_holders(container([k for k in ks if k not in parent])) for ks in ordered]


def in_order(keys, waits):
    """The keys in the order to start them: each after the ones it waits on (`waits` {key: the keys}), a chain together; a
    loop of links as it comes."""
    out = []

    def add(k):
        if k not in out and all(x in out for x in keys if x in waits.get(k, ())):
            out.append(k)
            for x in keys:
                if k in waits.get(x, ()):
                    add(x)
    for k in keys:
        add(k)
    return out + [k for k in keys if k not in out]


def joined(keys, waits):
    """One path's keys as rows that show what is really linked (#656; the Accepted side quests): [(key,
    whether the next row waits on it, the others it waits on)], in_order."""
    rows = in_order(sorted(keys), waits)
    return [(k, k in waits.get(below, ()), sorted(x for x in waits.get(k, ()) if x != above))
            for above, k, below in zip([None, *rows], rows, [*rows[1:], None])]


def clean(title):
    """A title without its "(spec #n)" or "(map #n)" part (a step never seems held back by itself)."""
    return ' '.join(re.sub(r'\s*\((?:spec|map) #\d+\)', '', title or '', flags=re.I).split())


def milestone_name(title):
    """The milestone's name only: the map's title less "Map:", "the Road to" (the Road is the work, the Milestone
    its destination: GLOSSARY) and any part in brackets at its end, its first letter a capital."""
    name = re.sub(r'\s*\([^()]*\)\s*$', '', re.sub(r'^\s*map:\s*', '', clean(title), flags=re.I)).strip()
    name = re.sub(r'^the road to\s+', '', name, flags=re.I)
    return name[:1].upper() + name[1:]


def finished_question(name):
    """What the owner is asked once every line of the Done list is met; only their yes finishes the Milestone (#652)."""
    return f'Is {in_words(name)} finished?'


def pieces(body):
    """The map body's "Not yet specified" pieces: [{'title', 'waits': [n], 'line'}], each waiting on the tickets its
    "(waits on #n)" names, `line` its words after the name (the one line the page shows, #512)."""
    out = []
    for item in re.split(r'^[-*]\s+', section_of(body, 'Not yet specified'), flags=re.M)[1:]:
        text = ' '.join(item.split())
        bold = re.match(r'\*\*(.+?)\*\*', text)
        title = (bold.group(1) if bold else re.split(r'(?<=[.:])\s', text)[0]).strip().rstrip(':.').strip()
        waits = [int(n) for w in re.findall(r'\(waits on ([^)]*)\)', text, re.I) for n in re.findall(r'#(\d+)', w)]
        rest = text[bold.end():] if bold else text[len(title):]
        line = ' '.join(re.sub(r'\(waits on [^)]*\)', '', rest, flags=re.I).lstrip(' :.').split())
        if title:
            out.append({'title': title, 'waits': waits, 'line': line[:1].upper() + line[1:]})
    return out


DONE_HEAD = re.compile(r'^##[ \t]+Done list[ \t]*(?=\r?$)', re.M | re.I)  # its section ends at the next `# ` or `## `
_MORE = r'\r?\n[ \t]+(?![-*+][ \t]|\d+[.)][ \t]%s)\S[^\r\n]*'  # a line that goes on; a bullet of its own (a note) does not
DONE_LINE = re.compile(rf'^(?P<box>[-*] \[)(?P<tick>[ xX])\] (?P<line>[^\r\n]*(?:{_MORE % "|Proof:"})*)'
                       rf'(?P<proof>\r?\n[ \t]+Proof:[^\r\n]*(?:{_MORE % ""})*)?', re.M)


def done_matches(body):
    """The checkbox lines of a map's "Done list" section, each with its proof: DONE_LINE's matches in the whole text."""
    head = DONE_HEAD.search(body or '')
    end = head and re.compile(r'^##?[ \t]', re.M).search(body, head.end())
    return list(DONE_LINE.finditer(body, head.end(), end.start() if end else len(body))) if head else []


def done_list(body):
    """A Milestone's Done list, the checkbox lines of its map's "Done list" section (milestone.py writes them):
    [{'line', 'proof', 'met'}]. A line is met when it is ticked and its proof stands under it: a tick alone is not."""
    out = []
    for m in done_matches(body):
        proof = ' '.join((m['proof'] or '').split()).removeprefix('Proof:').strip()
        out.append({'line': ' '.join(m['line'].split()), 'proof': proof, 'met': m['tick'] != ' ' and bool(proof)})
    return out


FINISHED_ON = re.compile(r'^Finished: (\d{4}-\d\d-\d\d)\s*$', re.M)  # in a finished map's text (milestone.py writes it)


def finished_on(node):
    """The day a map marked finished was finished (ISO; '' when its text does not say); None when it is not finished."""
    if kf_state.FINISHED not in _labels(node):
        return None
    day = FINISHED_ON.search(node.get('body') or '')
    try:
        return datetime.date.fromisoformat(day[1]).isoformat() if day else ''
    except ValueError:  # typed by hand
        return ''


def piece_numbers(maps):
    """The tickets the current map's pieces wait on (some may be on no path: fetched apart, gather)."""
    return sorted({n for m in maps[:1] for p in pieces(m.get('body')) for n in p['waits']})


def _labels(node):
    return {x['name'] for x in (node.get('labels') or {}).get('nodes', [])}


def _what_to_do(node, tickets=(), claimed=False):
    """A step's own "What to do": its body's `## What to do`, else from its labels. A spec with open `tickets` is built
    by a skill only the owner can start."""
    own = ' '.join(re.sub(r'^\s*([-*]|\d+\.)\s+', '', ln) for ln in section_of(node.get('body'), 'What to do').splitlines()
                   if ln.strip())
    if own:
        return ' '.join(own.split())
    labels = _labels(node)
    if 'spec' in labels and tickets:
        return (f"Type in a new session: `/mattpocock-skills:implement-spec #{node['number']}"
                + (' (resume from the handoff note)`' if claimed else '`'))
    if labels & AGENT_LABELS:
        return 'An agent does it.'
    return f"Type in a new session: `work on #{node['number']}`" + (' (a grilling)' if 'wayfinder:grilling' in labels else '')


def after(numbers):
    """"after #1, #2 and #3": finished prerequisites by number only (the tooltip stays short, review-all-1)."""
    refs = [f'#{n}' for n in sorted(numbers)]
    return 'after ' + (', '.join(refs[:-1]) + ' and ' + refs[-1] if len(refs) > 1 else refs[0])


def plain_title(title):
    """A title in plain words, for work off the Road: no "Spec:" before it, no "(#n)" or date in brackets after it."""
    words = re.sub(r'(\s*\((#\d+|\d{4}-\d\d-\d\d)\))+$', '', re.sub(r'^\s*spec:\s*', '', clean(title), flags=re.I))
    return words[:1].upper() + words[1:]


def named_tickets(issues, leads, agents, step_of=lambda n: None):
    """The open tickets the leads and agents name, on the Road or off it: {n: {'title', 'url', 'step' (the Road's step it
    is or is under, or None), 'part_of' (the open ticket over it, a spec, at the top; itself with none), 'side' (a side
    quest)}}, those tops with them (#649)."""
    named = {n for d in (*(leads or ()), *(agents or ())) for n in (d.get('ticket'), d.get('waits_on')) if n in issues}
    top = {n: ([n] + [a for a in board_who.above(n, issues) if a in issues])[-1] for n in named}
    return {n: {'title': plain_title(issues[n]['title']), 'url': issues[n]['url'], 'step': step_of(n),
                'part_of': top.get(n, n), 'side': 'side-quest' in _labels(issues[n])} for n in sorted(named.union(top.values()))}


# the lead's comment on a ticket once its work is merged and pushed (rules.md, "Merging into an integration branch")
MERGED = re.compile(r'(?!.*\bnot\b).*?\bmerged into `([^`\s]+)` at [0-9a-f]{7,40}\b', re.I)


def landed(commit, branch, repo=kf_state.REPO_DIR):
    """Whether a commit is in a branch on GitHub, as this checkout last saw it; False when git cannot tell."""
    try:
        return subprocess.run(['git', '-C', repo, 'merge-base', '--is-ancestor', commit, f'refs/remotes/origin/{branch}'],
                              capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _trusted_comment(c):
    """Whether a comment was written by the repo's owner or a real user account in `prwatch.APPROVED`."""
    assoc = c.get('authorAssociation')
    if assoc == 'OWNER':
        return True
    return assoc in ('COLLABORATOR', 'MEMBER') and prwatch.approved_author(c.get('author'), require_user_type=True)


def in_branch(specs, agents, landed=landed):
    """The specs' tickets whose work is in their integration branch (#656; they stay open on GitHub until the whole spec
    merges): the lead's own comment says so, and the commit of every finished agent on it is in that branch too (a second
    part may be finished and not merged)."""
    out = set()
    for t in (t for tickets in specs.values() for t in tickets):
        said = [m[1] for c in t['comments']['nodes'] if _trusted_comment(c) for m in [MERGED.match(c['body'].strip())] if m]
        if said and all(landed(a['commit'], said[-1]) for a in agents if a['ticket'] == t['number'] and a['status'] == 'finished' and a.get('commit')):
            out.add(t['number'])
    return out


def read_tickets(step, nodes, road, finished, agents, leads, issues, built):
    """A spec's tickets in steps (#656, #767), read as a small map by read_quest: {'built', 'of', 'steps'}; None when it has
    none. A ticket's step is one more than the highest of the spec's tickets it waits on; closed and dropped ones count, and a
    ticket outside the spec does not, so a step keeps its number. `step` its step, `nodes` its
    tickets, `road` the Road's steps, `finished` whether the Milestone is, `built` in_branch's."""
    known = {t['number'] for t in nodes}
    _, held_by = _acyclic((b['number'], t['number']) for t in nodes for b in t['blockedBy']['nodes'] if b['number'] in known)

    @functools.cache
    def at(n):
        return 1 + max(map(at, held_by.get(n, ())), default=0)
    nodes = [t for t in nodes if t.get('stateReason') not in ('NOT_PLANNED', 'DUPLICATE')]  # a dropped one is no part of it
    if not nodes:
        return None
    own = {t['number'] for t in nodes}
    small = {'number': step['number'], 'title': step['title'], 'url': step['url'], 'subIssues': {'nodes': nodes},
             'labels': {'nodes': [{'name': kf_state.FINISHED}] if finished else []}}
    got = read_quest([small], agents=agents, leads=leads, issues=issues, road=road, built=built, building=step['state'] == bs.WORKING)['paths']
    steps = {st['number']: st for p in got for st in bs.steps(p['items'])}
    for st in steps.values():  # nothing under a step that waits is free to start
        if st['state'] == bs.FREE and step['waits_on'] and not st['turn']:  # `turn`: a session is on the spec and starts it
            st.update(state=bs.HELD, waits_on=step['waits_on'], **({'turn': OWNERS_TURN, 'what_to_do': ''} if step['state'] == bs.WORKING else {}))
    rows = {}
    for t in nodes:
        after = sorted(b['number'] for b in t['blockedBy']['nodes'] if b['number'] in own)
        rows.setdefault(at(t['number']), []).append(dict(steps[t['number']], after=after))
    return {'built': sum(st['state'] == bs.DONE for items in rows.values() for st in items), 'of': len(nodes),
            'steps': [{'n': n, 'items': sorted(rows[n], key=lambda st: st['number'])} for n in sorted(rows)]}


def read_quest(maps, extra=None, now=None, agents=(), leads=None, issues=None, specs=None, road=None, built=(), building=False):
    """The Quest from the tracker's answer: `maps` the open issues labelled `milestone:current` (the lowest number is
    the milestone), `extra` {n: issue} the tickets its pieces wait on that are on no path, `now` the lead's now-file,
    `leads` every live lead's (default: `now` alone), `agents` the agents, `issues` the open issues by number
    (board_who.open_issues). A step is being worked on while someone is on it or on an open ticket under it
    (board_who.on); assigned, or left by an agent, with no one on it, it is claimed. `specs` {n: its tickets} of the open
    steps with tickets under them, `built` those in their integration branch (in_branch). `road` (the Road's steps) only when
    the map is such a spec (read_tickets): a built ticket is done, unless someone is on it again or left it, and read_tickets
    draws only the spec's own tickets; `building` while a session is on that spec: it starts the tickets, not the owner (#767), who
    is told what to type only for one labelled for them, at its turn."""
    leads, issues = ([now] if now else []) if leads is None else leads, issues or {}
    if not maps:
        return {'milestone': None, 'paths': [], 'objective': None, 'tickets': named_tickets(issues, leads, agents)}
    m = sorted(maps, key=lambda x: x['number'])[0]
    name = milestone_name(m['title'])
    on_map = f"On {in_words(name)}'s map (#{m['number']})" if road is None else f"Part of #{m['number']}"
    finished = finished_on(m)  # then what is left of it is the next sort's: nobody's to start (#652)
    nodes, links = {}, set()
    for sub in m['subIssues']['nodes']:
        nodes[sub['number']] = sub
    for sub in m['subIssues']['nodes']:
        for b in sub['blockedBy']['nodes']:
            if road is None or b['state'] != 'CLOSED' and b['number'] not in road:
                nodes.setdefault(b['number'], b)
            links.add((b['number'], sub['number']))
    parts = pieces(m.get('body'))
    for p in parts:
        for n in p['waits']:
            if n not in nodes and n in (extra or {}):
                nodes[n] = extra[n]
            links.add((n, p['title']))
    for n, node in nodes.items():  # a blocker comes without these; an open one's are in the flat list
        nodes[n] = {**{k: (issues.get(n) or {}).get(k) or {'nodes': []} for k in ('labels', 'assignees', 'blockedBy')}, **node}
    for n, node in nodes.items():  # links between steps through a blocker's own blockers
        for b in (node.get('blockedBy') or {}).get('nodes', []):
            if b['number'] in nodes:
                links.add((b['number'], n))
    links = {(h, held) for h, held in links if h in nodes}
    done = {n for n, node in nodes.items() if node['state'] == 'CLOSED'}

    def title(n):
        return clean(nodes[n]['title'])

    def blockers(key):
        """Every blocker of a step, as {'number', 'title', 'open'}."""
        if isinstance(key, str):
            p = next(p for p in parts if p['title'] == key)
            return [{'number': n, 'title': title(n) if n in nodes else '', 'open': n not in done} for n in p['waits']]
        return [{'number': b['number'], 'title': clean(b['title']), 'open': b['state'] != 'CLOSED' and b['number'] not in done}
                for b in (nodes[key].get('blockedBy') or {}).get('nodes', [])]

    below = {n: board_who.under(n, issues) for n in nodes}  # its open tickets (a spec's: #538)
    who = {n: board_who.on({n, *below[n]}, leads, agents) for n in nodes}
    merged = {n for n in nodes if road is not None and n not in done and n in built and not any(who[n].values())}
    done |= merged
    # claimed (assigned: rules.md "Ticket first, order in the tracker") with no one on it now (#540, #620)
    claimed = {n for n, node in nodes.items() if node['assignees']['nodes'] or board_who.claimed(below[n], issues)}

    def state(key):
        if isinstance(key, str):
            return bs.NOT_A_TICKET
        if key in done:
            return bs.DONE
        if who[key]['leads'] or who[key]['agents']:
            return bs.WORKING
        if key in claimed or who[key]['left']:
            return bs.CLAIMED
        return bs.HELD if any(b['open'] for b in blockers(key)) else bs.FREE

    def claimed_words(key, own, waits):
        """What a claimed step waits on: the agent that left it, a blocker, or a session."""
        to_type = f'Type in a new session: `work on #{key}`' if own == 'An agent does it.' else own
        theirs = building and not _labels(nodes[key]) & OWNER_LABELS
        if theirs:
            to_type = f"The session on #{m['number']} carries on with it."
        left = [a for a in who[key]['left'] if not (theirs and a['status'] == 'idle')]  # the session on the spec sees to an idle one
        if left and not (building and waits):
            idle = any(a['status'] == 'idle' for a in left)  # its words say what to do
            return ' '.join([*(board_who.left_words(a, key) for a in left), *([] if idle or waits else [to_type])])
        if waits:
            return 'Waits on ' + '; '.join(f"#{w['number']} {w['title']}" for w in waits) + '.'
        return to_type if theirs else 'No session is on it now. ' + to_type

    def make(key):
        st = state(key)
        bl = blockers(key)
        waits = [{'number': b['number'], 'title': b['title']} for b in bl if b['open']]  # not done only (owner-2)
        if isinstance(key, str):
            own = f"Type in a new session: `work on #{m['number']}` to make it a ticket."
            line = next(p['line'] for p in parts if p['title'] == key)
            return {'kind': 'step', 'number': None, 'title': key, 'purpose': line, 'url': '', 'state': st,
                    'what_to_do': own,
                    'story': f'{on_map}, not a ticket yet.', 'waits_on': waits, 'closed_at': None}
        node = nodes[key]
        own = _what_to_do(node, below[key], key in claimed)
        todo = '' if st == bs.DONE else own
        if st == bs.WORKING:
            how = next((n['how'] for n in who[key]['leads'] if n.get('how')), '')
            team = who[key]['agents'] if how else []
            todo = ' '.join(x for x in (how, f"On it: {board_who.names([], team, {key})}." if team else '') if x) or (
                f"On it: {board_who.names(who[key]['leads'], who[key]['agents'], {key})}.")
        elif st == bs.CLAIMED:
            todo = claimed_words(key, own, waits)
        turn = ''
        if building and st in (bs.FREE, bs.HELD):
            needs_owner = _labels(node) & OWNER_LABELS
            turn = 'starts by itself' if not needs_owner else OWNERS_TURN if st == bs.HELD else ''
            todo = '' if turn else todo
        done_bl = [b['number'] for b in bl if not b['open']]
        on = any(sub['number'] == key for sub in m['subIssues']['nodes'])
        story = (on_map + (f', {after(done_bl)}' if done_bl else '') + '.') if on else ''
        if key in merged:
            story = f"Built: it goes into Codename: Kaiju with the rest of #{m['number']}."
        return {'kind': 'step', 'number': key, 'title': title(key), 'purpose': purpose(node.get('body')),
                'url': node.get('url') or '', 'state': st, 'what_to_do': todo, 'story': story, 'waits_on': waits, 'turn': turn,
                'closed_at': node.get('closedAt'), 'since': board_who.since(key, issues) if st == bs.CLAIMED else None}

    keys = list(nodes) + [p['title'] for p in parts]
    steps = {k: make(k) for k in keys}
    for st in steps.values() if finished is not None else ():
        if st['state'] not in (bs.DONE, bs.WORKING):
            st.update(state=bs.HELD if st['number'] else bs.NOT_A_TICKET, what_to_do='', waits_on=[], left_over=True)

    order = [k for path in paths(keys, links, done) for k in keys_of(path)]
    def labelled(ks, labels):
        return [k for k in ks if _labels(nodes[k]) & labels]
    free = [k for k in order if steps[k]['state'] == bs.FREE]
    working = [k for k in order if steps[k]['state'] == bs.WORKING]
    claims = [k for k in order if steps[k]['state'] == bs.CLAIMED]
    owner = labelled(free, OWNER_LABELS)
    # the first free step labelled for the owner, else the first an agent can do, else the first free one, else the
    # first being worked on, the owner's first, else the first claimed (the box is never empty while work exists, #501 story 7)
    pick = None if finished is not None else (owner or labelled(free, AGENT_LABELS) or free or labelled(working, OWNER_LABELS) or working or claims
            or [None])[0]
    def step_of(n):
        """The step a ticket is, or is under (the nearest); None off the Road."""
        return n if n in nodes else min((k for k in nodes if n in below[k]), key=lambda k: len(below[k]), default=None)
    if road is None and pick in owner and not any(step_of(n.get('ticket')) for n in leads):  # a lead off the Road does not move it on
        steps[pick]['state'] = bs.NEEDS_YOU

    def owner_starts():
        """What only the owner can start, nothing open holds and nobody works on, in path order. An agent that left it
        (stopped, quiet, something missing) starts nothing; a session idle on it is where the owner says go."""
        out = {}

        def add(n, title, say, left):
            idle = next((a for a in left if a['status'] == 'idle'), None)
            out.setdefault(n, {'what': f'#{n} {title}', 'say': board_who.left_words(idle, n) if idle else say})
        for k in order if finished is None else ():
            st = steps[k]
            if isinstance(k, str):
                if not st['waits_on']:
                    out[k] = {'what': st['title'], 'say': st['what_to_do']}
                continue
            if st['state'] in (bs.FREE, bs.NEEDS_YOU, bs.CLAIMED) and not st['waits_on'] and (
                    _labels(nodes[k]) & (OWNER_LABELS | {'spec'})):
                add(k, st['title'], _what_to_do(nodes[k], below[k], k in claimed), who[k]['left'])
            for n in below[k] if st['state'] not in (bs.DONE, bs.HELD) else ():
                t, on = issues[n], board_who.on({n}, leads, agents)
                if n not in nodes and _labels(t) & OWNER_LABELS and not (on['leads'] or on['agents']) and (
                        not any(b['state'] != 'CLOSED' for b in t['blockedBy']['nodes'])):
                    add(n, clean(t['title']), _what_to_do(t), on['left'])
        return list(out.values())

    def build(items):
        out = []
        for it in items:
            if it['kind'] == 'barrier':
                h = it['holder']
                out.append({'kind': 'barrier', 'holder': {'number': h, 'title': title(h)}, 'lifted': it['lifted'],
                            'closed_at': nodes[h].get('closedAt') if it['lifted'] else None, 'items': build(it['items'])})
            else:
                out.append(steps[it['key']])
        return out
    first = None if road is not None else next((st for n in leads for st in [step_of(n.get('ticket'))] if st), pick)
    for n in specs or {}:
        tickets = n in steps and n not in done and read_tickets(steps[n], specs[n], nodes, finished is not None, agents, leads, issues, built)
        if tickets:
            steps[n]['tickets'] = tickets
    return {'milestone': {'number': m['number'], 'title': name, 'url': m['url'], 'done': done_list(m.get('body')), 'finished': finished},
            'paths': [{'n': i, 'items': build(p)} for i, p in enumerate(paths(keys, links, done, first), 1)],
            'objective': steps[pick] if pick is not None else None, 'owner_starts': owner_starts(),
            'tickets': named_tickets(issues, leads, agents, step_of)}


ISSUE = 'number title url state closedAt body subIssuesSummary{total} labels(first:20){nodes{name}} assignees(first:5){nodes{login}}'
BLOCKER = 'number title url state closedAt body subIssuesSummary{total}'  # an open one's labels, claim and blockers: board_who's flat list
MAP = f'{ISSUE} subIssues(first:100){{nodes{{{ISSUE} blockedBy(first:20){{nodes{{{BLOCKER}}}}}}}}}'


def _repository(repo):
    owner, name = repo.split('/')
    return f'repository(owner:{json.dumps(owner)},name:{json.dumps(name)})'


def graphql(repo):
    """This part's fields of the tracker's one GraphQL query (statusboard.tracker_query), under its alias `quest`: the
    open maps labelled `milestone:current`, their sub-issues and the issues blocking them; and the open issues, under `open` (board_who)."""
    return (f'quest: {_repository(repo)}{{issues(labels:["milestone:current"],states:OPEN,first:2){{nodes{{{MAP}}}}}}} '
            + board_who.graphql(repo))


def _extra(ctx, maps):
    """The tickets the pieces wait on that are on no path: one small gh call per tracker read (kept between)."""
    steps = {sub['number'] for m in maps[:1] for sub in m['subIssues']['nodes']} | {
        b['number'] for m in maps[:1] for sub in m['subIssues']['nodes'] for b in sub['blockedBy']['nodes']}
    wanted = [n for n in piece_numbers(maps) if n not in steps]
    kept = ctx.kept.get('quest-extra')
    if not wanted:
        return {}
    if kept and kept[0] == (ctx.read_at, wanted):
        return kept[1]
    fields = ' '.join(f'i{n}: {_repository(ctx.repo)}{{issue(number:{n}){{{ISSUE} blockedBy(first:20){{nodes{{number title '
                      f'state}}}}}}}}' for n in wanted)
    answer = json.loads(ctx.run_gh(['api', 'graphql', '-f', f'query=query{{ {fields} }}']))['data']
    got = {n: (answer.get(f'i{n}') or {}).get('issue') for n in wanted}
    got = {n: v for n, v in got.items() if v}
    ctx.kept['quest-extra'] = ((ctx.read_at, wanted), got)
    return got


def _specs(ctx, maps, extra):
    """The tickets under each open step that has some, closed ones too: {step: [ticket]}, one small gh call for all of them per
    tracker read (kept between). One that cannot be read is left out: its step shows with no path. An open ticket's labels
    and claim are in board_who's flat list."""
    subs = [sub for m in maps[:1] for sub in m['subIssues']['nodes']]
    steps = {i['number']: i for i in [*subs, *(b for sub in subs for b in sub['blockedBy']['nodes']), *extra.values()]}
    wanted = sorted(n for n, i in steps.items() if i['state'] != 'CLOSED' and (i.get('subIssuesSummary') or {}).get('total')
                    and n not in (kf_state.OFF_ROAD, kf_state.LOOSE))
    kept = ctx.kept.get('quest-specs')
    if not wanted:
        return {}
    if kept and kept[0] == (ctx.read_at, wanted):
        return kept[1]
    fields = ' '.join(f'i{n}: {_repository(ctx.repo)}{{issue(number:{n}){{subIssues(first:100){{nodes{{{BLOCKER} stateReason '
                      f'blockedBy(first:20){{nodes{{{BLOCKER}}}}} comments(last:20){{nodes{{body authorAssociation author{{__typename login}}}}}}}}}}}}' for n in wanted)
    try:
        answer = json.loads(ctx.run_gh(['api', 'graphql', '-f', f'query=query{{ {fields} }}']))['data'] or {}
    except Exception:  # whatever went wrong, the Road itself is read: it shows without its specs' paths
        answer = {}
    got = {n: (answer.get(f'i{n}') or {}).get('issue') for n in wanted}
    got = {n: v['subIssues']['nodes'] for n, v in got.items() if v}
    ctx.kept['quest-specs'] = ((ctx.read_at, wanted), got)
    return got


def read_before(ctx, part, fact):
    """A fact a part read before this one (statusboard.PARTS order), as the snapshot shows it."""
    got = (getattr(ctx, 'last', {}) or {}).get(part)
    return got[0].get(fact) if got else None


def gather(ctx):
    if ctx.tracker is None:
        return {}  # not read yet: keep what the snapshot has
    maps = sorted(ctx.tracker['quest']['issues']['nodes'], key=lambda m: m['number'])
    issues, more = board_who.open_issues(ctx.tracker)
    now = read_before(ctx, board_now, 'now')
    extra, agents = _extra(ctx, maps), read_before(ctx, board_agents, 'agents') or ()
    specs = _specs(ctx, maps, extra)
    out = {'quest': read_quest(maps, extra, specs=specs, built=in_branch(specs, agents, getattr(ctx, 'landed', landed)), now=now, agents=agents,
                               leads=read_before(ctx, board_now, 'leads'), issues=issues),
           'errors': [board_who.MORE] if more else []}
    if len(maps) > 1:
        out['errors'] += [f'Two maps are labelled milestone:current ({", ".join(f"#{m["number"]}" for m in maps)}): '
                         f'showing #{maps[0]["number"]}; only the owner moves the label.']
    return out
