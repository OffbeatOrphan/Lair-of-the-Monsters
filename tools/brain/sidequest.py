"""A side quest's writes in the tracker (#647, #655), for the skill /side-quest (tools/brain/skills/side-quest/SKILL.md).

    python3 -I tools/brain/sidequest.py save <n> "<what is left>"    # in its worktree: push it, give up the claim

`save` pushes the branch (`side-<n>`, or `side-<n>-<words>`; everything committed), then writes the line
`Saved: branch side-<n>, <what is left>` in the ticket's text and takes off the assignee, in one request, then drops the
ticket from the now-files; the status board's Side quests box then shows the words that pick it up (board_asks.py). Run
again, it carries on where it stopped. Exits 0; 1 when it refuses or GitHub cannot be asked, with no ticket changed; 2 for
wrong words on the command line.
"""
import argparse
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import kf_now  # noqa: E402
import kf_state  # noqa: E402
from statusboard import GhError, gh  # noqa: E402

LABEL = 'side-quest'
STANDS = re.compile(r'\s*^Saved:.*$', re.M)  # where a saved one stands (board_asks.SAVED reads it)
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
    """The ticket's text and who holds it, in one request; none when nothing changes."""
    if (body, assignees) != (quest['body'], quest['assignees']):
        run_gh(['api', '--method', 'PATCH', f'repos/{{owner}}/{{repo}}/issues/{number}', '-f', f'body={body}',
                *(x for a in assignees or [None] for x in ('-f', f'assignees[]={a}' if a else 'assignees[]'))])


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
    quest = read(number, run_gh)
    branch = push(number, cwd)
    text = STANDS.sub('', quest['body']).rstrip()
    write(number, quest, f'{text}\n\nSaved: branch {branch}, {left}'.lstrip(), [], run_gh)
    drop_now(number, notes)
    return f'Saved #{number}: branch {branch} is pushed and the claim is given up. Pick it up: /side-quest #{number}'


def words(text):
    said = ' '.join(text.split())
    if not said:
        raise argparse.ArgumentTypeError('say what is left')
    return said


def parser():
    ap = argparse.ArgumentParser(prog='sidequest.py', description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest='do', required=True)
    sv = sub.add_parser('save', help='push it and give it up, with where it stands on its ticket')
    sv.add_argument('number', type=kf_state.ticket)
    sv.add_argument('left', type=words, help='what is left, in plain words')
    return ap


def main(argv=None, run_gh=gh, gather=None, notes=kf_state.NOTES, cwd=None, session=kf_now.herdr_session):
    a = parser().parse_args(argv)
    try:
        print(save(a.number, a.left, run_gh, notes, cwd or os.getcwd()))
    except (GhError, Refused, ValueError) as ex:  # ValueError: gh printed no JSON
        print(f'sidequest.py: {ex}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
