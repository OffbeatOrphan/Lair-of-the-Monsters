"""A side quest's writes in the tracker (#647, #655), for the skill /side-quest (tools/brain/skills/side-quest/SKILL.md).

    python3 -I tools/brain/sidequest.py look                         # what a clash with the Road is judged from; changes no ticket
    python3 -I tools/brain/sidequest.py take <n> [--anyway]          # claim it, to start it or pick it up again
    python3 -I tools/brain/sidequest.py pick <n> [<n> ...]           # the owner picked these to run after another: next in line
    python3 -I tools/brain/sidequest.py unpick <n> [<n> ...]         # the owner dropped these from the line
    python3 -I tools/brain/sidequest.py save <n> "<what is left>"    # in its worktree: push it, give up the claim

`look` prints the status board's facts, read afresh: the Road's open steps and what each needs, who is at work, the open PRs,
the stuck ones off the Road (an agent fixes those; they are no side quests, #711; an open PR whose check results this key may not
read says so, #810), the running check, the allowance and the side quests, a free one with the number the box shows beside it (`1. #850 ...`). What can be taken is what the status board's Side quests box offers,
read afresh: off the Road and off a paused Milestone, waiting on nothing open (a paused or finished Milestone's step does not
count), with no other live session on it. `--anyway`, only once the owner said to start it, takes one that waits too. `take` assigns it and says where a saved one stands, kept on the
ticket as `Picked up: branch ...` in place of `Saved: branch ...`, so a session cut short loses nothing.

`pick` writes the line `In line: the owner picked it` in each ticket's text and claims nothing. While such a quest waits (blocked-by
links) only on others that are picked or started, the board shows it with the hourglass, "Next in line, after #x". The line goes
when the quest is taken, saved or unpicked.

`save` pushes the branch (`side-<n>`, or `side-<n>-<words>`; everything committed), then writes the line
`Saved: branch side-<n>, <what is left>` in the ticket's text and takes off the assignee, in one request, then drops the
ticket from the now-files; the status board's Side quests box then shows the words that pick it up (board_asks.py). Run
again, it carries on where it stopped. Each command, `look` too, has the status board read GitHub again at once (#656): run
`look` after a label or a link put on with `gh`. Exits 0; 1 when it refuses or GitHub cannot be asked, with no ticket changed
(but `pick` and `unpick` write ticket by ticket: GitHub failing in between leaves the first ones written, and the same line again
does the rest); 2 for wrong words on the command line.
"""
import argparse
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import board_agents  # noqa: E402
import board_asks  # noqa: E402
import board_now  # noqa: E402
import board_snapshot as bs  # noqa: E402
import board_who  # noqa: E402
import everydayuse  # noqa: E402
import kf_now  # noqa: E402
import kf_state  # noqa: E402
from statusboard import Gatherer, GhError, gh  # noqa: E402

LABEL = 'side-quest'
CLAIMS = ('GitHub', 'herdr', 'the now-file', 'the milestone', 'the PRs')  # the board's feeds that say who is on what
ISSUE = ('query($owner:String!,$name:String!,$number:Int!){viewer{login} repository(owner:$owner,name:$name){issue(number:$number){'
         'state body labels(first:50){nodes{name}} assignees(first:10){nodes{login}}}}}')


class Refused(Exception):
    """Nothing is changed: one line saying why."""


def read(number, run_gh):
    """The open side quest: {'body', 'assignees' (logins)}."""
    try:
        data = json.loads(run_gh(['api', 'graphql', '-F', 'owner={owner}', '-F', 'name={repo}', '-F', f'number={number}',
                                  '-f', 'query=' + ISSUE]))['data']
    except GhError as ex:
        if 'Could not resolve to an Issue' in str(ex):
            raise Refused(f'there is no ticket #{number}') from ex
        raise
    i = data['repository']['issue']
    if not i:
        raise Refused(f'there is no ticket #{number}')
    if i['state'] != 'OPEN':
        raise Refused(f'#{number} is closed')
    if LABEL not in {x['name'] for x in i['labels']['nodes']}:
        raise Refused(f'#{number} is not labelled {LABEL}, so the board would not show it')
    return {'body': i['body'] or '', 'assignees': [a['login'] for a in i['assignees']['nodes']], 'me': data['viewer']['login']}


def write(number, quest, body, assignees, run_gh):
    """The ticket's text and who holds it (None: left as it is), in one request; none when nothing changes."""
    if body != quest['body'] or assignees not in (None, quest['assignees']):
        held = () if assignees is None else assignees or [None]
        run_gh(['api', '--method', 'PATCH', f'repos/{{owner}}/{{repo}}/issues/{number}', '-f', f'body={body}',
                *(x for a in held for x in ('-f', f'assignees[]={a}' if a else 'assignees[]'))])


def out_of_line(body):
    """The ticket's text without the line that says the owner picked it."""
    return re.sub(r'\s*' + board_asks.IN_LINE.pattern, '', body, flags=re.M)


def pick(numbers, run_gh):
    """Mark the quests the owner picked to run after another; it claims none."""
    quests = {n: read(n, run_gh) for n in numbers}  # all of them first: one refused, none is marked
    for n, quest in quests.items():
        if quest['assignees']:
            raise Refused(f'#{n} is started already')
    for n, quest in quests.items():
        if not board_asks.IN_LINE.search(quest['body']):
            write(n, quest, f"{quest['body'].rstrip()}\n\n{board_asks.PICKED}".lstrip(), None, run_gh)
    return f"In line: {', '.join(f'#{n}' for n in quests)}"


def unpick(numbers, run_gh):
    for n, quest in {n: read(n, run_gh) for n in numbers}.items():  # all of them read first, as in pick
        write(n, quest, out_of_line(quest['body']), None, run_gh)
    return f"Out of the line: {', '.join(f'#{n}' for n in numbers)}"


def git(cwd, *args):
    try:
        done = subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as ex:
        return 1, str(ex)
    return done.returncode, (done.stdout if done.returncode == 0 else done.stderr or done.stdout).strip()


def push(number, cwd):
    """Push the side quest's branch as committed; its name."""
    code, branch = git(cwd, 'symbolic-ref', '--short', 'HEAD')
    if code or not re.fullmatch(rf'side-{number}(-.+)?', branch):
        raise Refused(f"run it in #{number}'s worktree, on its branch side-{number}")
    code, changed = git(cwd, 'status', '--porcelain')
    if code or changed:
        raise Refused(f'{cwd} has work that is not committed: commit it first')
    code, said = git(cwd, 'push', '-q', '-u', 'origin', f'HEAD:refs/heads/{branch}')
    if code:
        raise Refused(f"could not push {branch}: {' '.join(said.split())[:200]}")
    return branch


def drop_now(number, notes):
    """No now-file names the ticket any more, so the board does not show it going on."""
    where = kf_now.folder(notes)
    for name in os.listdir(where) if os.path.isdir(where) else ():
        if name.endswith('.json') and (kf_state.read(where, name[:-len('.json')]) or {}).get('ticket') == number:
            os.remove(os.path.join(where, name))


def save(number, left, run_gh, notes, cwd):
    read(number, run_gh)  # refused before anything is pushed
    branch = push(number, cwd)
    quest = read(number, run_gh)  # again: a push can take minutes, and the ticket may be edited meanwhile
    text = re.sub(r'\s*' + board_asks.stands(number).pattern, '', out_of_line(quest['body']), flags=re.M).rstrip()
    write(number, quest, f'{text}\n\nSaved: branch {branch}, {left}'.lstrip(), [], run_gh)
    drop_now(number, notes)
    return f'Saved #{number}: branch {branch} is pushed and the claim is given up. Pick it up: /side-quest #{number}'


def board(run_gh=gh):
    """The status board's facts, read once, afresh; it starts no fixing agent."""
    return Gatherer(run_gh=run_gh, check_agent=board_agents.Checker(wait=True), docker=everydayuse.docker)()


REFUSED = 'Resource not accessible by personal access token'  # GitHub, to a key that may not read what was asked


class Unread:
    """run_gh, noting the open PRs whose check results GitHub would not let this key read (`prs`, their numbers): it reads
    them only with `checks=read`, which the agents' fine-grained key cannot have (#810). Its GraphQL answer then has data
    beside errors, a null where a check suite was. A PR with no checks (no rollup) has such a suite too: it is not noted."""

    def __init__(self, run_gh):
        self.run_gh, self.prs = run_gh, set()

    def __call__(self, args):
        out = self.run_gh(args)
        try:
            answer = json.loads(out)
        except ValueError:
            return out
        for e in answer.get('errors') or [] if isinstance(answer, dict) else []:
            path = e.get('path') or []
            if REFUSED not in (e.get('message') or '') or 'pullRequests' not in path:
                continue
            node = answer.get('data')
            try:
                for key in path[:path.index('pullRequests') + 3]:  # to the PR's own node
                    node = node[key]
                rollup = [c['commit'].get('statusCheckRollup') for c in node['commits']['nodes']]
            except (KeyError, IndexError, TypeError):
                continue
            if 'statusCheckRollup' in path or any(rollup):
                self.prs.add(node['number'])
        return out


def look(snap, unread_checks=()):
    """The facts a clash with the Road is judged from, as text; `unread_checks`, the PRs whose checks this key may not read."""
    quest, check, allow = snap['quest'], snap['check'] or {}, snap['allowance']
    failed = [f"{f['name']} ({f['error']})" for f in snap['feeds'].values() if not f['ok']]
    out = ['Could not be read, so a clash there cannot be ruled out: ' + '; '.join(failed)] if failed else []
    out += snap['errors']

    def part(head, lines, none):
        out.extend([head, *(f'  {ln}' for ln in lines)] if lines else [none])

    def line(x, *said):
        return ' '.join([f"#{x['number']}" if x['number'] else '-', x['title'], f"[{bs.STATES[x['state']]}]", *(w for w in said if w)])
    if quest and quest['milestone']:
        m = quest['milestone']
        part(f"The Road to {m['title']} (#{m['number']}), open steps:", [
            line(st, 'Waits on ' + ', '.join(f"#{w['number']}" for w in st['waits_on']) + '.' if st['waits_on'] else '', st['what_to_do'])
            for p in quest['paths'] for st in bs.steps(p['items']) if st['state'] != bs.DONE], f"The Road to {m['title']} has no open step.")
    else:
        out.append('No Milestone is set.' if quest else 'The Road is not known.')

    def on(ticket):
        return f'#{ticket}' if ticket else 'no ticket'
    leads = board_now.leads_of(snap)
    part('At work:', [f"{n['session']} on {on(n['ticket'])}: {n['doing']}" for n in leads] + [
        f"{a['name']} on {on(a['ticket'])}: {a['doing']}" + (f" (branch {a['branch']})" if a['branch'] else '')
        for a in snap['agents'] if a['status'] in board_who.ACTIVE and a['name'] not in [n['session'] for n in leads]], 'No session is at work.')
    part('Open PRs:', [f"#{p['number']} {p['title']} ({p['head']} into {p['base']})"
                       + (', its checks cannot be read with this key' if p['number'] in unread_checks else '') for p in snap['prs']], 'No PR is open.')
    part('PRs off the Road that cannot merge yet:', [f"#{p['number']} {p['title']}. {p['words']}" for p in snap['stuck_prs']],
         'No PR off the Road is stuck.')
    out.append('A check is running.' if check.get('state') in ('starting', 'running') else 'No check is running.')
    if not allow or allow['problem']:
        out.append('The allowance is not known' + (f": {allow['problem']}" if allow else '.'))
    else:
        part('The allowance:', [f"{r['name']}: {r['search']['left']} of {r['search']['limit']} searches left, {r['download']['left']} of "
                                f"{r['download']['limit']} downloads left" for r in allow['rows']], 'No switched-on indexer has limits.')
        if allow['everyday']['why']:
            out.append(f"The everyday Codename: Kaiju's use is not counted: {allow['everyday']['why']}.")
    part('Side quests:', [(f"{q['place']}. " if q['place'] else '') + line(q, f"Saved: {q['saved']}" if q.get('saved') else '', q['on']) for q in snap['side_quests']],
         'There is no side quest yet.')
    return '\n'.join(out)


def unread(snap):
    """The feeds that say who is on what and could not be read, each with its error."""
    return [f"{f['name']} ({f['error']})" for f in snap['feeds'].values() if not f['ok'] and f['name'] in CLAIMS]


def take(number, snap, run_gh, session, anyway=False):
    if unread(snap):
        raise Refused(f"cannot tell who is on #{number}: could not read {'; '.join(unread(snap))}")
    q = next((q for q in snap['side_quests'] if q['number'] == number and q['state'] != bs.DONE), None)
    if not q:
        raise Refused(f'#{number} is not in the Side quests box: it needs the label {LABEL}, open, off the Road and off a paused '
                      'Milestone (made just now: try again in a few seconds)')
    if q['state'] == bs.WORKING and (session(), number) not in [(n['session'], n['ticket']) for n in board_now.leads_of(snap)]:
        raise Refused(f"#{number} {q['title']}: {q['on']}")
    if q['state'] in (bs.HELD, bs.NEXT) and not anyway:
        raise Refused(f"#{number} {q['title']}: {q['on']} Start it only on the owner's word: take {number} --anyway")
    quest = read(number, run_gh)
    where = board_asks.stands(number)
    write(number, quest, where.sub(r'Picked up: \2', out_of_line(quest['body'])), quest['assignees'] or [quest['me']], run_gh)
    stands = where.findall(quest['body'])
    return f"#{number} {q['title']} is yours." + (f' It stands at: {stands[-1][1].strip()}' if stands else '')


def words(text):
    said = ' '.join(text.split())
    if not said:
        raise argparse.ArgumentTypeError('say what is left')
    return said


def parser():
    ap = argparse.ArgumentParser(prog='sidequest.py', description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest='do', required=True)
    sub.add_parser('look', help='what a clash with the Road is judged from; changes no ticket')
    tk = sub.add_parser('take', help='claim it, to start it or pick it up again')
    tk.add_argument('number', type=kf_state.ticket)
    tk.add_argument('--anyway', action='store_true', help='one that waits on another too: only once the owner said to start it')
    for name, said in (('pick', 'the owner picked these to run after another: the board shows them next in line'),
                       ('unpick', 'the owner dropped these from the line')):
        sub.add_parser(name, help=said).add_argument('number', nargs='+', type=kf_state.ticket)
    sv = sub.add_parser('save', help='push it and give it up, with where it stands on its ticket')
    sv.add_argument('number', type=kf_state.ticket)
    sv.add_argument('left', type=words, help='what is left, in plain words')
    return ap


def main(argv=None, run_gh=gh, gather=board, notes=kf_state.NOTES, cwd=None, session=kf_now.herdr_session):
    a = parser().parse_args(argv)
    seen = Unread(run_gh)
    try:
        print(save(a.number, a.left, run_gh, notes, cwd or os.getcwd()) if a.do == 'save' else
              pick(a.number, run_gh) if a.do == 'pick' else unpick(a.number, run_gh) if a.do == 'unpick' else
              look(gather(seen), seen.prs) if a.do == 'look' else take(a.number, gather(seen), run_gh, session, a.anyway))
    except (GhError, Refused, ValueError) as ex:  # ValueError: gh printed no JSON
        print(f'sidequest.py: {ex}', file=sys.stderr)
        return 1
    finally:  # after the last write, also when the run is cut short
        try:
            kf_state.ask_board(notes)
        except OSError as ex:
            print(f'sidequest.py: the board shows it within 2 minutes, not at once ({ex})', file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
