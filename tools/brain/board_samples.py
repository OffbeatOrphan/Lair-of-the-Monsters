"""Sample facts for the status board's snapshot (board_snapshot.py), made up: no fact of this machine (paths, session
names, check folders) and no real ticket. The tests and each builder of #501 use them; each part keeps its own block.

    import board_samples as s
    snap = s.snapshot(now=None)          # the full sample, with any fact replaced
"""
import copy

import board_snapshot as bs
import checkkinds

TAKEN = '2026-12-03T02:14:00Z'  # 8:14 PM US Central, Dec 2
REPO = 'o/r'


def url(n):
    return f'https://github.com/{REPO}/issues/{n}'


# ------------------------------------------------------------------ #505: the lead session's now-file

NOW = {'session': 'lead-7', 'at': '2026-12-03T02:10:00Z', 'doing': 'Building the token bucket', 'ticket': 812,
       'next': 'review the token bucket', 'waits_on': 'agent', 'story': 'The cache layer merged this morning, so the '
       'token bucket could start.', 'how': 'Wait for the builder; then say `go` in the lead session.', 'paused': None}
NOW_WAITS = dict(NOW, waits_on='owner', how='Say `go` in the lead session to start the review.')
NOW_PAUSED = dict(NOW, paused='the review of #812')


# ------------------------------------------------------------------ #506: the main quest (map `milestone:current`)

def step(number, title, state, what_to_do='', story='', waits_on=(), purpose='', closed_at=None):
    return {'kind': 'step', 'number': number, 'title': title, 'purpose': purpose, 'url': url(number) if number else '',
            'state': state, 'what_to_do': what_to_do, 'story': story,
            'waits_on': [{'number': n, 'title': t} for n, t in waits_on], 'closed_at': closed_at}


def barrier(number, title, items, lifted=False, closed_at=None):
    return {'kind': 'barrier', 'holder': {'number': number, 'title': title}, 'lifted': lifted, 'closed_at': closed_at,
            'items': items}


MILESTONE = {'number': 800, 'title': 'The Lantern release', 'url': url(800), 'done': [], 'finished': None}
PATH_1 = {'n': 1, 'items': [
    step(801, 'A cache for the lookups', bs.DONE, story='Grilled on Monday.', closed_at='2026-12-01T15:00:00Z',
         purpose='Lookups are kept for a day.'),
    barrier(801, 'A cache for the lookups', lifted=True, closed_at='2026-12-01T15:00:00Z', items=[
        step(812, 'The token bucket', bs.WORKING, what_to_do='An agent does it.', story='The cache merged, so it could start.',
             waits_on=[(801, 'A cache for the lookups')], purpose='Requests wait their turn.'),
        barrier(812, 'The token bucket', items=[
            step(813, 'Retry on a busy answer', bs.HELD, what_to_do='An agent does it.',
                 waits_on=[(812, 'The token bucket')], purpose='A busy answer is asked again later.'),
        ]),
    ]),
]}
PATH_2 = {'n': 2, 'items': [
    step(820, 'Which lamps the release needs', bs.NEEDS_YOU, what_to_do='Type in a new session: `work on #820` (a grilling)',
         story='Opened from the map.', purpose='The lamps are sorted into must and later.'),
    step(821, 'Lamp colours read from the file', bs.FREE, what_to_do='Type in a new session: `work on #821`',
         purpose='Each lamp keeps its colour.'),
    barrier(820, 'Which lamps the release needs', items=[
        step(None, 'The lamp fixes the release needs', bs.NOT_A_TICKET, what_to_do='The map gets a ticket for it.',
             waits_on=[(820, 'Which lamps the release needs')]),
    ]),
]}
QUEST = {'milestone': MILESTONE, 'paths': [PATH_1, PATH_2],
         'objective': step(820, 'Which lamps the release needs', bs.NEEDS_YOU,
                           what_to_do='Type in a new session: `work on #820` (a grilling)', story='Opened from the map.')}
FOUR_PATHS = dict(QUEST, paths=[PATH_1, PATH_2,
                                {'n': 3, 'items': [step(830, 'A stuck merge of the wicks', bs.STUCK,
                                                        what_to_do='Say: `fix PR #831`')]},
                                {'n': 4, 'items': [step(840, 'Old lamp notes', bs.DONE, closed_at='2026-11-20T10:00:00Z'),
                                                   dict(step(841, 'New lamp notes', bs.CLAIMED, what_to_do='Waits on #812 The token bucket.'),
                                                        since='2026-12-02T17:09:00Z')]}])
# a spec on the Road with its tickets in steps (#656, #767): two built, one being worked on and two held by it
SPEC_STEP = dict(step(830, 'Spec: the wicks', bs.WORKING, what_to_do='On it: build-834 (#834).', purpose='New wicks for every lamp.'),
                 tickets={'built': 2, 'of': 5, 'steps': [
                     {'n': 1, 'items': [dict(step(832, 'Cut the wicks', bs.DONE, purpose='Wicks come cut.'), after=[]),
                                        dict(step(833, 'Name the wicks', bs.DONE, purpose='Each wick has a name.'), after=[])]},
                     {'n': 2, 'items': [dict(step(834, 'Dip the wicks', bs.WORKING, what_to_do='On it: build-834.', purpose='Wicks come dipped.'), after=[832])]},
                     {'n': 3, 'items': [dict(step(n, title, bs.HELD, waits_on=[(834, 'Dip the wicks')]), after=[834], turn='starts by itself')
                                        for n, title in ((835, 'Pack the wicks'), (836, 'Weigh the wicks'))]}]})
SPEC_QUEST = dict(QUEST, paths=[PATH_1, PATH_2, {'n': 3, 'items': [SPEC_STEP]}])
NO_MILESTONE = {'milestone': None, 'paths': [], 'objective': None, 'tickets': {}}


def issue_node(number, title, state='OPEN', labels=(), body='', closed_at=None, blocked_by=(), assignees=()):
    """An issue as the tracker's GraphQL answer gives it (board_quest.read_quest reads it back)."""
    return {'number': number, 'title': title, 'url': url(number), 'state': state, 'closedAt': closed_at, 'body': body,
            'labels': {'nodes': [{'name': n} for n in labels]}, 'assignees': {'nodes': [{'login': a} for a in assignees]},
            'blockedBy': {'nodes': list(blocked_by)}}


def ticket_node(number, title, state='OPEN', blocked_by=(), comments=(), reason=None):
    """A spec's ticket as board_quest._specs' answer gives it; `comments` (body, authorAssociation[, login[, typename]]) each."""
    def comment_node(c):
        node = {'body': c[0], 'authorAssociation': c[1]}
        if len(c) > 2:
            node['author'] = None if c[2] is None else {'__typename': c[3] if len(c) > 3 else 'User', 'login': c[2]}
        return node
    return {'number': number, 'title': title, 'url': url(number), 'state': state, 'stateReason': reason, 'closedAt': None, 'body': '',
            'blockedBy': {'nodes': list(blocked_by)}, 'comments': {'nodes': [comment_node(c) for c in comments]}}


# the map labelled `milestone:current` as the tracker gives it: a done step and two held behind it; a grilling with a
# piece waiting on it; a free step with its own "What to do"; #870, off the map, blocks #821; a piece waits on #880,
# a ticket on no path (fetched apart, MAP_EXTRA)
MAP_NODE = issue_node(800, 'Map: The Lantern release (map #800)', labels=['wayfinder:map', 'milestone:current'], body=(
    '## Destination\n\nThe lamps are lit.\n\n## Not yet specified\n\n'
    '- **The lamp fixes the release needs:** they hang on what the grilling finds.\n  (waits on #820)\n'
    '- **The release notes:** written last. (waits on #880)\n\n## Out of scope\n\n- Candles.\n'))
MAP_NODE['subIssues'] = {'nodes': [
    issue_node(801, 'A cache for the lookups (spec #800)', 'CLOSED', closed_at='2026-12-01T15:00:00Z',
               body='## What to build\n\nLookups are kept for a day.'),
    issue_node(812, 'The token bucket', labels=['ready-for-agent'], body='Requests wait their turn.',
               blocked_by=[issue_node(801, 'A cache for the lookups (spec #800)', 'CLOSED', closed_at='2026-12-01T15:00:00Z')]),
    issue_node(813, 'Retry on a busy answer', labels=['ready-for-agent'], body='A busy answer is asked again later.',
               blocked_by=[issue_node(812, 'The token bucket', labels=['ready-for-agent'])]),
    issue_node(820, 'Which lamps the release needs', labels=['wayfinder:grilling'], body='The lamps are sorted into must and later.'),
    issue_node(821, 'Lamp colours read from the file', body='Each lamp keeps its colour.\n\n## What to do\n\n'
               'Say `go` in the lamp session once the file is in.\n', blocked_by=[issue_node(870, 'The lamp file')]),
]}
MAP_EXTRA = {880: issue_node(880, 'The release date', labels=['ready-for-human'], body='The release has a date.')}


# ------------------------------------------------------------------ #509: agent activity

AGENTS = [
    {'name': 'build-812', 'ticket': 812, 'doing': 'Building #812: the token bucket', 'status': 'working',
     'report': '/notes/build-800/report-812.md', 'progress': {'updated': '2026-12-03T02:12:00Z',
                                                             'last': 'Slice 2 of 4: the refill test passes'},
     'cwd': '/code/wt-812', 'branch': 'bucket-812', 'why': ''},
    {'name': 'review-831', 'ticket': 831, 'doing': 'Reviewing PR #831 a second time', 'status': 'asking',
     'report': None, 'progress': None, 'cwd': '/code/wt-831', 'branch': None, 'why': ''},
    {'name': 'build-801', 'ticket': 801, 'doing': 'Building #801: a cache for the lookups', 'status': 'finished',
     'report': '/notes/build-800/report-801.md', 'progress': {'updated': '2026-12-01T14:50:00Z', 'last': 'DONE board-801 abc1234'},
     'cwd': '/code/wt-801', 'branch': 'board-801', 'why': ''},
]


# ------------------------------------------------------------------ #510: side quests, chores and PRs

PRS = [
    {'number': 831, 'title': 'Wicks: merge the two lists', 'draft': False, 'head': 'wicks-830', 'base': 'main',
     'mergeable': 'CONFLICTING', 'ci': 'FAILURE', 'rerun': False, 'updated': '2026-12-02T22:00:00Z', 'purpose': 'One list of wicks.',
     'closes': [{'number': 830, 'title': 'A stuck merge of the wicks'}], 'url': f'https://github.com/{REPO}/pull/831'},
    {'number': 832, 'title': 'Lamp colours', 'draft': True, 'head': 'colours-821', 'base': 'main', 'mergeable': 'MERGEABLE',
     'ci': 'PENDING', 'rerun': False, 'updated': '2026-12-03T01:00:00Z', 'purpose': '', 'closes': [],
     'url': f'https://github.com/{REPO}/pull/832'},
]
def side_quest(number, title, state, on='', say='', **more):
    return {'number': number, 'title': title, 'url': url(number), 'on': on, 'saved': '', 'state': state,
            'say': say, 'accepted': False, 'linked': False, 'place': None, **more}


STUCK_PRS = [{'number': 831, 'title': 'Wicks: merge the two lists', 'url': PRS[0]['url'], 'state': bs.STUCK, 'say': 'fix PR #831',
              'words': 'Stuck: it conflicts with main and its checks failed. No one is on it.'}]
SIDE_QUESTS = [
    side_quest(850, 'Tidy the lamp test names', bs.FREE, say='/side-quest #850', place=1),
    side_quest(851, 'Spell the wick sizes one way', bs.DONE),
]
# the box with every kind (#656): two accepted in order, one beside them, one saved; two free to start and one that waits
ALL_SIDE_QUESTS = [
    side_quest(852, 'Lamp sizes in the list', bs.WORKING, 'Being worked on: lead-7.', accepted=True, linked=True),
    side_quest(853, 'Lamp sizes on the box', bs.NEXT, 'Next in line, after #852.', accepted=True),
    side_quest(854, 'A hook for the ladder', bs.WORKING, 'Being worked on: build-854.', accepted=True),
    side_quest(855, 'A map of the shop', bs.FREE, say='/side-quest #855', saved='branch side-855, the drawing is left.', accepted=True),
    SIDE_QUESTS[0],
    side_quest(857, 'Count the hooks', bs.FREE, say='/side-quest #857', place=2),
    side_quest(856, 'Sort the old wicks', bs.HELD, 'Waits on #812 The token bucket.'),
    SIDE_QUESTS[1],
]
CHORES = [
    {'number': 860, 'title': 'Delete the merged branches', 'url': url(860), 'say': 'delete the 37 merged branches (#860)'},
    {'number': 861, 'title': 'Answer the lamp shop check-in', 'url': url(861), 'say': 'the lamp shop check-in is fine (#861)'},
]


def under(*numbers):
    """A ticket's `parent` in that answer: the tickets above it, the nearest first."""
    return {'number': numbers[0], 'parent': under(*numbers[1:])} if numbers else None


def issue_answer(number, title, body, state='OPEN', blocked_by=(), assignees=(), above=(), closed_at=None, reason=None):
    """A `chore` or `side-quest` issue as the tracker's GraphQL answer gives it (board_asks reads it back); `blocked_by`
    (number, title, state, then the tickets above it) each, `above` the tickets above it."""
    return {'number': number, 'title': title, 'url': url(number), 'body': body, 'state': state, 'parent': under(*above),
            'assignees': {'nodes': [{'login': a} for a in assignees]}, 'closedAt': closed_at, 'stateReason': reason,
            'blockedBy': {'nodes': [{'number': n, 'title': t, 'state': st, 'parent': under(*up)} for n, t, st, *up in blocked_by]}}


CHORE_NODES = [
    issue_answer(860, 'Delete the merged branches', 'There are 37 remote branches already merged.\n\n'
                 'Say: `delete the 37 merged branches`\n'),
    issue_answer(861, 'Answer the lamp shop check-in', 'The lamp shop asks whether its check-in is meant.\n\n'
                 'Say (example): `the lamp shop has it wrong`. Say: `the lamp shop check-in is fine`'),
]
SIDE_QUEST_NODES = [
    issue_answer(850, 'Tidy the lamp test names', 'Free work.'),
]
DONE_SIDE_QUEST_NODES = [
    issue_answer(851, 'Spell the wick sizes one way', 'Done already.', state='CLOSED', closed_at='2026-12-02T18:00:00Z', reason='COMPLETED'),
    issue_answer(849, 'Dust the old lamps', 'Done before this Milestone.', state='CLOSED', closed_at='2026-11-20T18:00:00Z', reason='COMPLETED'),
]


def milestone_node(number, *labels, set_at=()):
    """A Milestone's map as board_asks' query gives it: its labels, and each time it was made the current one."""
    return {'number': number, 'labels': {'nodes': [{'name': n} for n in labels]}, 'timelineItems': {'nodes': [
        {'createdAt': at, 'label': {'name': 'milestone:current'}} for at in set_at]}}


MILESTONE_NODES = [milestone_node(800, 'wayfinder:map', 'milestone:current', set_at=['2026-12-01T09:00:00Z'])]


def pr_node(p):
    """A PR as the tracker's GraphQL answer gives it (board_asks.read_prs reads it back)."""
    return {'number': p['number'], 'title': p['title'], 'body': p['purpose'], 'isDraft': p['draft'], 'headRefName': p['head'],
            'baseRefName': p['base'], 'mergeable': p['mergeable'], 'updatedAt': p['updated'], 'url': p['url'],
            'closingIssuesReferences': {'nodes': p['closes']},
            'commits': {'nodes': [{'commit': {'statusCheckRollup': {'state': p['ci']} if p['ci'] else None}}]}}


# ------------------------------------------------------------------ the tracker's answer, each part's alias

GRAPHQL = {'data': {'asks': {'pullRequests': {'nodes': [pr_node(p) for p in PRS]},
                             'chores': {'nodes': CHORE_NODES}, 'sideQuests': {'nodes': SIDE_QUEST_NODES},
                             'doneSideQuests': {'nodes': DONE_SIDE_QUEST_NODES},
                             'milestones': {'nodes': MILESTONE_NODES}},
                    'quest': {'issues': {'nodes': [MAP_NODE]}},
                    'rateLimit': {'cost': 1, 'remaining': 4999}}}


# ------------------------------------------------------------------ #508: the running check and the allowance (#496)

CHECK = {'state': 'running', 'kind': checkkinds.FULL, 'folder': '2026-12-03T013000Z-full-check', 'started': '2026-12-03T01:29:00Z',
         'folder_started': '2026-12-03T01:30:00Z', 'done': 3, 'planned': 25, 'titles_done': 2, 'titles_drawn': 20,
         'title': 'Film 3', 'step': 'watch', 'step_at': '2026-12-03T02:12:00Z', 'result': None, 'exit': None,
         'ended': None, 'ended_at': None, 'by_owner': False,
         'lines': ['02:05:00 [3/25] Film 12: video list 2.0 s start 3.0 s; watched 120 s']}
ALLOWANCE = {'switched': True, 'problem': None, 'everyday': {'why': None, 'search': 0, 'download': 0}, 'rows': [
    {'slug': 'lampindexer', 'name': 'lampindexer', 'reset': 'rolling: the last 24 hours',
     'frees': {'search': '2026-12-03T20:00:00Z', 'download': None}, 'backup': False,
     'search': {'used': 200, 'limit': 1000, 'left': 800}, 'download': {'used': 0, 'limit': 100, 'left': 100}}],
    'needs': [{'kind': checkkinds.QUICK, 'search': 127, 'download': 150, 'backup': {'search': 26, 'download': 30},
               'fits': True, 'why': [], 'use': [
                   {'slug': 'lampindexer', 'name': 'lampindexer', 'backup': False, 'search': {'use': 127, 'left': 800, 'after': 673},
                    'download': {'use': 100, 'left': 100, 'after': 0}}]},
              {'kind': checkkinds.FULL, 'search': 902, 'download': 180, 'backup': {'search': 182, 'download': 36},
               'fits': False, 'why': ['lampindexer has 800 searches left today, and the check may need 902: wait for its '
                                      'reset (brainrun.py usage shows the allowance).'], 'use': [
                   {'slug': 'lampindexer', 'name': 'lampindexer', 'backup': False, 'search': {'use': 902, 'left': 800, 'after': -102},
                    'download': {'use': 100, 'left': 100, 'after': 0}}]}]}


# ------------------------------------------------------------------ #511: feeds

FEEDS = {'GitHub': {'name': 'GitHub', 'ok': False, 'read_at': '2026-12-03T02:00:00Z', 'since': '2026-12-03T02:02:00Z',
                      'error': 'HTTP 502', 'owner_fix': None, 'fixed': None, 'agent': None},
           'herdr': {'name': 'herdr', 'ok': True, 'read_at': TAKEN, 'since': None, 'error': '', 'owner_fix': None,
                     'fixed': None, 'agent': None}}


# ------------------------------------------------------------------ the whole sample

SNAPSHOT = dict(bs.empty(TAKEN, REPO), now=NOW, quest=QUEST, agents=AGENTS, side_quests=SIDE_QUESTS, stuck_prs=STUCK_PRS, chores=CHORES,
                prs=PRS, check=CHECK, allowance=ALLOWANCE, feeds=FEEDS)


def herdr_agent(pane, name=None, title='Work on the lamps', cwd='/x', status='working'):
    """One agent as `herdr agent list` gives it (herdr 0.9.5, read 2026-12-06): a session opened by hand has no `name` key."""
    return {'agent': 'claude', 'agent_session': {'agent': 'claude', 'kind': 'id', 'source': 'herdr:claude', 'value': f'id-{pane}'},
            'agent_status': status, 'completion_seq': 1222, 'cwd': cwd, 'focused': False, 'foreground_cwd': cwd, **({'name': name} if name else {}),
            'pane_id': pane, 'revision': 9, 'state_change_seq': 1222, 'tab_id': 'w7:t1F', 'terminal_id': f'term_{pane}',
            'terminal_title': f'\u2733 {title}', 'terminal_title_stripped': title, 'workspace_id': 'w7'}


def snapshot(**facts):
    """A deep copy of the full sample snapshot, with the given facts replaced."""
    return dict(copy.deepcopy(SNAPSHOT), **copy.deepcopy(facts))
