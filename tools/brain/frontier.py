"""The frontier: the tickets that can start now, and the loose ends no list shows, read from the tracker (#126, #619).

    python3 -I tools/brain/frontier.py [parent]

Prints the open sub-issues with no open blocker and no assignee of the current Milestone (the map the owner labelled
`milestone:current`, read and never moved; nothing of a paused one), then of #183 and #646 (the work off the Road); with a parent, that parent's alone. In
the parent's sub-issue order, one line each: number, all its labels (e.g. `[bug, ready-for-agent]`), title; a
`ready-for-human` ticket gets one more line (run in this session by the runbook, the owner's go per live step, never a
parallel build). Issues labelled `spec` are maps, not tickets: left out, and one warning on stderr names any open one that
carries a triage label.
When none qualifies it prints one line saying so. An open sub-issue whose body repeats its blockers (a "Blocked by"
heading or line) gets a warning on stderr: the tracker's blocked-by links are the only source. So does a parent near
GitHub's limit of 100 sub-issues.
Without a parent it also warns on stderr about loose ends: open tickets no map leads to (no parent, or a closed one; not
`idea`, `chore`, `side-quest` or `wontfix`, nor a paused or finished Milestone's map), and paused Case logs (caselog.py) no open ticket names.
A finished Milestone's open tickets are offered to nobody and are no loose ends: they are named as left over, for a side quest or a later Milestone.
Exits 0; 1 when gh fails or prints something that is not JSON;
2 when the parent is not an issue number. Every failure is one line on stderr.
The repo is the clone's own: gh fills `{owner}/{repo}` from the current directory's git remote.
The frontier query is in docs/agents/issue-tracker.md; `issue_dependencies_summary.blocked_by` counts open blockers only.
"""
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import brainreport as br  # noqa: E402
import caselog  # noqa: E402
import brain_state as kf_state  # noqa: E402
from board_quest import milestone_name  # noqa: E402
from board_words import in_words  # noqa: E402

DEFAULT_PARENT, LOOSE = kf_state.OFF_ROAD, kf_state.LOOSE
NO_MILESTONE = f'No Milestone is set (only the owner sets one). Off the Road (#{DEFAULT_PARENT}):'
NEAR_FULL = 95  # of the 100 sub-issues GitHub takes
# on no map on purpose: ideas, the board's own lists, not done, a paused or finished Milestone's map (#648, #652)
ELSEWHERE = {'idea', 'chore', 'side-quest', 'wontfix', kf_state.PAUSED, kf_state.FINISHED}
UP = 'number title state labels(first:20){nodes{name}}'
OPEN_ISSUES = ('query($owner:String!,$name:String!){repository(owner:$owner,name:$name){issues(states:OPEN,first:100%s){'
               'pageInfo{hasNextPage endCursor} nodes{id number title body labels(first:20){nodes{name}} assignees(first:10){nodes{id}} '
               'comments(last:100){nodes{body}} parent{' + UP + ' parent{' + UP + ' parent{' + UP + '}}}}}}}')
# One page is the whole list: GitHub allows at most 100 sub-issues per parent.
BLOCKED_BY_IN_BODY = re.compile(r'^\s*(#+\s*Blocked by\s*$|Blocked by\s*:)', re.IGNORECASE | re.MULTILINE)
TRIAGE_LABELS = ('needs-triage', 'needs-info', 'ready-for-agent', 'ready-for-human', 'wontfix')
HUMAN_LINE = ("  Run in this session by the runbook (tools/brain/RUNBOOK.md); the owner's go for each live step; "
              'never a parallel build.')


class GhError(Exception):
    pass


def gh(args):
    """stdout of `gh <args>`; GhError with gh's message when it fails."""
    try:
        done = subprocess.run(['gh', *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GhError(str(e)) from e
    if done.returncode:
        raise GhError((done.stderr or done.stdout).strip() or f'gh exited {done.returncode}')
    return done.stdout


def can_start(issue):
    """The frontier rule: open, no open blocker, no assignee."""
    return issue['state'] == 'open' and not issue['issue_dependencies_summary']['blocked_by'] and not issue['assignees']


def is_spec(issue):
    return any(lb['name'] == 'spec' for lb in issue['labels'])


def repeats_blockers(issue):
    """An open sub-issue whose body lists blockers that the tracker's links already hold (and that go stale)."""
    return issue['state'] == 'open' and bool(BLOCKED_BY_IN_BODY.search(issue.get('body') or ''))


def sub_issues(parent, run_gh):
    return json.loads(run_gh(['api', f'repos/{{owner}}/{{repo}}/issues/{parent}/sub_issues?per_page=100']))


def milestone(run_gh):
    """The current Milestone's map (the lowest, as the status board takes it), or None."""
    maps = json.loads(run_gh(['api', 'repos/{owner}/{repo}/issues?labels=milestone:current&state=open&per_page=100']))
    return min(maps, key=lambda m: m['number'], default=None)


def open_issues(run_gh):
    """Every open issue with its body, comments and parents."""
    found, after = [], ''
    while True:
        page = json.loads(run_gh(['api', 'graphql', '-F', 'owner={owner}', '-F', 'name={repo}', '-f',
                                  'query=' + OPEN_ISSUES % after]))['data']['repository']['issues']
        found += page['nodes']
        if not page['pageInfo']['hasNextPage']:
            return found
        after = f',after:"{page["pageInfo"]["endCursor"]}"'


def labels_of(issue):
    return {lb['name'] for lb in issue['labels']['nodes']}


def no_map(issue, maps):
    """Why no map leads to an open issue ('' or the closed parent it was left under); None when one does, or when a
    parent above it is the one to name."""
    if issue['number'] in maps or labels_of(issue) & ELSEWHERE:
        return None
    up = issue['parent']
    while up:
        if up['state'] == 'CLOSED':
            return f" (under #{up['number']}, which is closed)"
        up = up.get('parent')
    return None if issue['parent'] else ''


def left_over(issue):
    """(whether it is left over from a finished Milestone, that map's title when this is the ticket to name): one under an
    open ticket that is left over too comes with it."""
    up, name = issue['parent'], True
    while up:
        if kf_state.FINISHED in labels_of(up):
            return True, up['title'] if name and not labels_of(issue) & (ELSEWHERE - {'side-quest'}) else None
        name = name and up['state'] == 'CLOSED'
        up = up.get('parent')
    return False, None


def show_left_over(issues):
    """The open tickets of a finished Milestone (archived or not): the next sort's; no session starts or moves one by itself, only
    the owner's /side-quest or /milestone does (#652, #656)."""
    found = {}
    for i in sorted(issues, key=lambda i: i['number']):
        title = left_over(i)[1]
        if title:
            found.setdefault(title, []).append(f"  #{i['number']} {i['title']}")
    for title, lines in found.items():
        print('\n'.join([f'Left over from {in_words(milestone_name(title))}, which is finished: for a side quest or a later Milestone '
                         "(only the owner's /side-quest or /milestone moves or starts one):", *lines]))


def paused_cases(cases, issues):
    """The Case logs not written up that nobody works on (paused, or left a day) and no open ticket holds: a ticket
    holds one when the log names it or it names the log (its id, or the 8 hex the id ends on; also those of a log merged
    into it). An `idea` holds none."""
    issues = [i for i in issues if 'idea' not in labels_of(i)]
    refs = {f"#{i['number']}" for i in issues}
    text = '\n'.join(t or '' for i in issues for t in (i['title'], i['body'], *(c['body'] for c in i['comments']['nodes'])))
    out, yesterday = [], kf_state.iso(time.time() - 86400)
    for cid, log in caselog.logs(cases).items():
        last = (sorted(log['attempts'], key=lambda a: a.get('t') or '') or [{}])[-1]  # a merge puts older ones after newer
        held = any(i.rsplit('-', 1)[-1] in text for i in (cid, *caselog.merged_ids(log))) or \
            any('#' + t['ref'].rstrip('/').rsplit('/', 1)[-1].lstrip('#') in refs for t in log['tickets'])
        if caselog.written_up(log) or held or last.get('by') != 'agent' and last.get('t', '') > yesterday:
            continue
        then = (last.get('next') or {}).get('do')
        left = len(caselog.under_no_cause(log)) if log['conclusions'] else 0
        out.append(f"{cid} (" + (f'next: {then}' if then else f"{br.plural(left, 'failure')} under no cause" if left else
                                 'concluded, not written up' if log['conclusions'] else 'no next step written') + ')')
    return out


def warn_loose(maps, run_gh, cases):
    """The loose ends, on stderr: what no list shows (#619); before them, what is left over from a finished Milestone."""
    def warn(head, lines):
        if lines:
            print('\n  '.join([f'Warning: {head}:', *lines]), file=sys.stderr)
    try:
        issues = open_issues(run_gh)
    except (GhError, ValueError, KeyError, TypeError) as e:
        print(f'Cannot look for loose ends: {e}', file=sys.stderr)
        return
    show_left_over(issues)
    warn(f"open tickets no map leads to, so no list shows them (put each under {', '.join(f'#{m}' for m in maps[:-1])} or #{maps[-1]})",
         [f"#{i['number']} {i['title']}{why}" for i in issues for why in [no_map(i, maps)] if why is not None and not left_over(i)[0]])
    try:
        warn('paused Case logs no open ticket holds (file one, or finish the case; `diagnosis.py case show <id>`)', paused_cases(cases, issues))
    except (OSError, ValueError, KeyError, TypeError, caselog.Refused) as e:
        print(f'Cannot look for paused Case logs: {e!r}', file=sys.stderr)


def show(parent, issues):
    """One parent's tickets that can start, and the warnings about its sub-issues."""
    ready = [i for i in issues if can_start(i) and not is_spec(i)]
    for i in ready:
        names = [lb['name'] for lb in i['labels']]
        print(f"#{i['number']} [{', '.join(names)}] {i['title']}")
        if 'ready-for-human' in names:
            print(HUMAN_LINE)
    specs = [i for i in issues if i['state'] == 'open' and is_spec(i)]
    if not ready:
        to_build = [i for i in specs if not any(lb['name'] in (kf_state.PAUSED, kf_state.FINISHED) for lb in i['labels'])]
        print(f'Nothing can start: #{parent} has no open sub-issue without a blocker or an assignee.'
              + (f" Its open specs: {', '.join('#%d' % i['number'] for i in to_build)}." if to_build else ''))
    if len(issues) >= NEAR_FULL:
        print(f'Warning: #{parent} has {len(issues)} sub-issues and GitHub takes 100 at most: put new tickets under another map '
              '(docs/agents/issue-tracker.md).', file=sys.stderr)
    labelled = [i['number'] for i in specs if any(lb['name'] in TRIAGE_LABELS for lb in i['labels'])]
    if labelled:
        print(f"Warning: spec issues {', '.join('#%d' % n for n in labelled)} carry a triage label "
              '(docs/agents/triage-labels.md); a spec is a map, not a ticket: remove the label.', file=sys.stderr)
    for i in issues:
        if repeats_blockers(i):
            print(f'Warning: #{i["number"]}\'s body has a "Blocked by" section. The tracker\'s blocked-by links are the '
                  'only source (docs/agents/issue-tracker.md); remove the section.', file=sys.stderr)


def main(argv, run_gh=gh, cases=caselog.CASES):
    try:
        given = int(argv[0]) if argv else None
    except ValueError:
        print(f'Usage: frontier.py [parent]: the parent is an issue number, not {argv[0]!r}.', file=sys.stderr)
        return 2
    what = 'the current Milestone'
    try:
        road = None if given else milestone(run_gh)
        parents = [given] if given else [*([road['number']] if road else []), DEFAULT_PARENT, LOOSE]
        found = []
        for parent in dict.fromkeys(parents):
            what = f'the sub-issues of #{parent}'
            found.append((parent, sub_issues(parent, run_gh)))
    except GhError as e:
        print(f'Cannot read {what}: {e}', file=sys.stderr)
        return 1
    except json.JSONDecodeError as e:
        print(f'Cannot read {what}: gh did not print JSON ({e}).', file=sys.stderr)
        return 1
    for parent, issues in found:
        if road and parent == road['number'] and any(lb['name'] == kf_state.FINISHED for lb in road['labels']):
            print(f"{milestone_name(road['title'])} is finished (#{parent}), and no next Milestone is set (only the owner sets one).")
            continue
        if parent == LOOSE and not given and len(issues) < NEAR_FULL and not any(can_start(i) for i in issues):
            continue  # nothing to list and nothing to warn about
        if not given:
            print(f"On the Road to the Milestone (#{parent} {road['title']}):" if road and parent == road['number'] else
                  NO_MILESTONE if not road and parent == DEFAULT_PARENT else f'Off the Road (#{parent}):')
        show(parent, issues)
    if not given:
        warn_loose([parent for parent, _ in found], run_gh, cases)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
