"""The status board's one answer to who is on a ticket or a PR (#620, in place of #538's and #588's patches). Every part
that says it asks `on` here: the main quest's steps (board_quest), the stuck PRs, the side quests and Waits on you
(board_asks).

Someone is on it when a live lead's now-file or an agent's kf-agent record names its ticket or an open ticket under it,
or, for a PR, when an agent's worktree is on its branch or a lead's now-file names the branch. An agent counts while it
works or asks; what "finished" means is kf_wait_agent.py's answer (board_agents.Checker), never the word DONE. An
assignee alone is a claim: "claimed, waiting", not "being worked on".

The tickets come from one flat list of the open issues, each with its parent: the same read nested under the map costs
over 100 of GitHub's 5,000 points an hour each time, and the board reads 30 times an hour.
"""
import json
import re

import brain_state as kf_state
from board_snapshot import AGENT_STATUS

ACTIVE = {'working', 'asking', 'checking', 'leading'}  # `checking`: idle, and its report not judged yet
MORE = 'More than 100 tickets are open: the board knows who is on the newest 100 only.'


def graphql(repo):
    """The open issues, newest first, under the alias `open` (part of board_quest.graphql)."""
    owner, name = repo.split('/')
    return (f'open: repository(owner:{json.dumps(owner)},name:{json.dumps(name)}){{issues(states:OPEN,first:100,'
            'orderBy:{field:CREATED_AT,direction:DESC}){pageInfo{hasNextPage} nodes{number title url parent{number} '
            'labels(first:20){nodes{name}} assignees(first:5){nodes{login}} blockedBy(first:20){nodes{number title state}} '
            'timelineItems(itemTypes:[ASSIGNED_EVENT],last:1){nodes{... on AssignedEvent{createdAt}}}}}}')


def open_issues(tracker):
    """{number: the open issue} of the tracker's answer, and whether there are more than it holds."""
    issues = ((tracker or {}).get('open') or {}).get('issues') or {'nodes': [], 'pageInfo': {}}
    return {i['number']: i for i in issues['nodes']}, bool(issues['pageInfo'].get('hasNextPage'))


def under(number, issues):
    """The open tickets under a ticket, at any depth."""
    found, todo = [], [number]
    while todo:
        n = todo.pop()
        new = [i for i, node in issues.items() if (node.get('parent') or {}).get('number') == n and i not in found]
        found += new
        todo += new
    return sorted(found)


def above(number, issues):
    """The tickets a ticket is part of, up to a map: whoever builds the spec is on its tickets, a lead on a map is not."""
    found, up = [], (issues.get(number) or {}).get('parent')
    while up and up['number'] not in (kf_state.OFF_ROAD, kf_state.LOOSE, *found) and not (
            {x['name'] for x in (issues.get(up['number']) or {'labels': {'nodes': []}})['labels']['nodes']}
            & {'wayfinder:map', *kf_state.MILESTONE_LABELS}):
        found.append(up['number'])
        up = (issues.get(up['number']) or {}).get('parent')
    return found


def claimed(numbers, issues):
    """Whether one of the open tickets is assigned (rules.md, "Ticket first, order in the tracker")."""
    return any((issues[n].get('assignees') or {}).get('nodes') for n in numbers if n in issues)


def since(number, issues):
    """When an open ticket was last assigned (ISO), or None."""
    events = ((issues.get(number) or {}).get('timelineItems') or {}).get('nodes') or []
    return events[-1].get('createdAt') if events else None


def on(numbers, leads=(), agents=(), branch=None):
    """Who is on the tickets `numbers` (and a PR's `branch`): {'leads': the live leads, 'agents': the agents at work,
    'left': the agents that were on it and are neither at work nor finished (stopped, quiet, something missing, idle)}."""
    # a branch called a plain word (`docs`) would be found in prose
    named = re.compile(rf'(?<![\w/.-]){re.escape(branch)}(?![\w/-])') if branch and re.search(r'[\d/_-]', branch) else None
    theirs = [a for a in agents or () if a.get('ticket') in numbers or branch and a.get('branch') == branch]
    lead = [n for n in leads or () if n.get('ticket') in numbers or named and named.search(f"{n.get('doing')} {n.get('next')}")]
    theirs = [a for a in theirs if a['name'] not in [n['session'] for n in lead]]  # a lead has a row of its own too
    return {'leads': lead,
            'agents': [a for a in theirs if a['status'] in ACTIVE],
            'left': [a for a in theirs if a['status'] not in ACTIVE and a['status'] != 'finished']}


def called(x):
    """What the owner is told a lead or an agent is called: its name, or the window's title of a session that has none."""
    return x.get('called') or x.get('session') or x['name']


def names(leads, agents, own):
    """"lead-7, b530-535 (#535) and b530-537 (#537)": an agent's ticket said when it is not one of `own`."""
    said = [called(n) for n in leads] + [
        called(a) + (f" (#{a['ticket']})" if a.get('ticket') and a['ticket'] not in own else '') for a in agents]
    return ' and '.join([', '.join(said[:-1]), said[-1]] if len(said) > 1 else said)


def left_words(a, number, command='work on'):
    """What became of an agent no longer at work on a ticket (for an idle one, what to do)."""
    if a['status'] == 'idle':
        return f"Say `go` in the `{a['name']}` session, or type `{command} #{number}` in a new one."
    return f"{a['name']} {AGENT_STATUS[a['status']]}" + (f": {a['why'].rstrip('.')}." if a.get('why') else '.')
