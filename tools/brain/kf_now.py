"""kf-now: the lead session says what it is doing (rules.md, "The lead session says what it is doing"; #501, #505).
It writes one small JSON file per session in the notes (never in the KaijuFlow repo), `~/kaijuflow-notes/now/<session>.json`,
with the session's name (its herdr agent name, else its pane's id) and the time; the status board shows the newest one on a step of the
Road as the current objective, one on other work in Also going on, and the magenta strip when it waits on the owner or the owner paused something.

    kf-now "<doing>" --ticket <n> --next "<next>" --waits-on owner|agent|<n> --story "<how you got here>" --how "<what to type>"
    kf-now pause "<what the owner paused>"     # "paused by you: say go to carry on", until the next kf-now "<doing>"
    kf-now clear                               # this session leads no more

Each `kf-now "<doing>"` says the whole state: what it leaves out is empty, and a pause ends (the owner said go).
A `--ticket` is claimed for this session (assigned to its GitHub login) when it is open and nobody holds it; not while it
waits on the owner, who starts it. GitHub is asked once a ticket; when it cannot be, the now-file is written all the same.
Write commands in backticks in --how ("Type in a new session: `work on #812`"); the board shows them as code.
Run it at each step: before starting one, when waiting on the owner or an agent, and when the owner pauses or says go.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import kf_state  # noqa: E402

NOTES = kf_state.NOTES
FOLDER = 'now'  # under the notes


def folder(notes=NOTES):
    return os.path.join(notes, FOLDER)


def session_of(agent):
    """What an agent of herdr's list files its now-file under: its name, or with none (a session opened by hand) its pane's id."""
    return agent.get('name') or agent.get('pane_id')


def herdr_session():
    """This session's name: the herdr agent in this pane (HERDR_PANE_ID), else the pane's id; None outside herdr."""
    pane = os.environ.get('HERDR_PANE_ID')
    if not pane:
        return None
    try:
        done = subprocess.run(['herdr', 'agent', 'list'], capture_output=True, text=True, timeout=10)
        agents = json.loads(done.stdout)['result']['agents'] if done.returncode == 0 else []
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        agents = []
    return next((session_of(a) for a in agents if a.get('pane_id') == pane), pane)


def _waits_on(text):
    t = text.strip().lower()
    if t in ('owner', 'agent'):
        return t
    m = re.fullmatch(r'#?(\d+)', t)
    if not m:
        raise argparse.ArgumentTypeError(f'--waits-on is owner, agent or a ticket number, not {text!r}')
    return int(m.group(1))


def path_of(notes, session):
    return kf_state.path_of(folder(notes), session)


def read(notes, session):
    return kf_state.read(folder(notes), session)


def write(notes, session, now):
    """Write the now-file whole (kf_state.write)."""
    return kf_state.write(folder(notes), session, now)


def one_file(notes, session, pane):
    """A session filed under its pane's id that has a name now: its newer now-file goes on under the name, the other is gone."""
    old, now = read(notes, pane), read(notes, session)
    if old and (not now or old.get('at', '') > now.get('at', '')):
        write(notes, session, dict(old, session=session))
    if old:
        os.remove(path_of(notes, pane))


def parser():
    ap = argparse.ArgumentParser(prog='kf-now', description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog='\n'.join(__doc__.splitlines()[4:]))
    ap.add_argument('doing', help='what the session is doing now; or `pause "<what>"`, or `clear`')
    ap.add_argument('what', nargs='?', help='with pause: what the owner paused')
    ap.add_argument('--ticket', type=kf_state.ticket, help='the ticket (or spec) it is on')
    ap.add_argument('--next', default='', help='what comes next')
    ap.add_argument('--waits-on', type=_waits_on, help='owner, agent or a ticket number')
    ap.add_argument('--story', default='', help='"How you got here", one plain sentence')
    ap.add_argument('--how', default='', help='"What to do": the words or command to type, commands in backticks')
    ap.add_argument('--session', help="this session's name (default: its herdr agent name)")
    return ap


def gh(*args):
    done = subprocess.run(['gh', *args], capture_output=True, text=True, timeout=15, cwd=kf_state.REPO_DIR)
    if done.returncode:
        raise OSError((done.stderr or done.stdout).strip()[:200] or f'gh exited {done.returncode}')
    return done.stdout


def claim(number, run_gh):
    """Assign an open ticket nobody holds to this login (rules.md, "Ticket first, order in the tracker"). (Whether it is
    settled, a line to say or '')."""
    try:
        issue = json.loads(run_gh('issue', 'view', str(number), '--json', 'state,assignees'))
        if issue['state'] != 'OPEN':
            return True, f'#{number} is closed, so it is not claimed'
        if issue['assignees']:
            return True, ''
        run_gh('issue', 'edit', str(number), '--add-assignee', '@me')
        return True, f'claimed #{number}'
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as ex:
        return False, f'could not claim #{number}: {ex}'


def main(argv=None, notes=NOTES, session=None, clock=time.time, run_gh=gh):
    ap = parser()
    a = ap.parse_args(argv)
    given, pane = a.session or session, os.environ.get('HERDR_PANE_ID')
    session = given or herdr_session()
    if not session:
        ap.error('no session name: run it inside herdr, or give --session NAME')
    if not given and session != pane:
        one_file(notes, session, pane)
    at = kf_state.iso(clock())
    if a.doing == 'clear' and a.what is None:
        try:
            os.remove(path_of(notes, session))
        except FileNotFoundError:
            pass
        print(f'kf-now: {session} leads no more')
        return 0
    if a.doing == 'pause':
        if not a.what:
            ap.error('pause needs what the owner paused: kf-now pause "<what>"')
        now = read(notes, session) or {'session': session, 'doing': '', 'ticket': None, 'next': '', 'waits_on': None,
                                       'story': '', 'how': ''}
        now.update(session=session, at=at, paused=a.what)
        write(notes, session, now)
        print(f'kf-now: {session}: {a.what}: paused by you: say go to carry on')
        return 0
    if a.what is not None:
        ap.error(f'one "<doing>" only (quote it); got also {a.what!r}')
    if not a.doing.strip():
        ap.error('say what the session is doing')
    settled = (read(notes, session) or {}).get('claimed')  # the ticket GitHub was asked about
    now = {'session': session, 'at': at, 'doing': a.doing.strip(), 'ticket': a.ticket, 'next': a.next,
           'waits_on': a.waits_on, 'story': a.story, 'how': a.how, 'paused': None, 'claimed': settled}
    write(notes, session, now)  # first: the claim waits on GitHub
    print(f'kf-now: {session}: {a.doing.strip()}')
    if a.ticket and a.ticket != settled and a.waits_on != 'owner':
        done, said = claim(a.ticket, run_gh)
        if done:
            write(notes, session, dict(now, claimed=a.ticket))
        if said:
            print(f'kf-now: {said}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
