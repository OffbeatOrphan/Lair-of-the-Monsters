"""A Milestone's writes in the tracker, all of them (#647, #648): its map, and the labels that say which one is current.

    python3 -I tools/brain/milestone.py list                 # every Milestone: current, paused, finished with the date
    python3 -I tools/brain/milestone.py start "<name>"       # make it and switch to it; the one before is paused
    python3 -I tools/brain/milestone.py back "<name>"|<n>    # go back to a paused one; the one before is paused
    python3 -I tools/brain/milestone.py done-list "<name>"|<n> "<line>" ["<line>" ...]   # write its whole Done list
    python3 -I tools/brain/milestone.py tick "<line>" --proof "<what proves it>"         # a line of it is met
    python3 -I tools/brain/milestone.py untick "<line>"      # a Critical problem proves the line is not met after all
    python3 -I tools/brain/milestone.py finish "<name>"|<n>  # the owner said it is finished

Only the owner sets or changes the Milestone (rules.md, "Only the owner sets the Milestone"): run `start`, `back`, `done-list` and
`finish` only on their word. A lead runs `tick`, with a check, a log, a test or the owner's own word as the proof, and `untick`.

A Milestone is an issue, its map (label `spec`), with its steps as sub-issues and one of these labels: `milestone:current`
(one open map), `milestone:paused`, `milestone:finished` (kf_state.py), the last with a line `Finished: 2026-12-06` in its text.

A switch is one request to GitHub, so a run cut short leaves the old Milestone current or the new one, never none. Should GitHub
do only part of a request, two can be current (the board then shows the lower number): the command looks again and says what is
current. Run again, it carries on where it stopped; with nothing left to do it writes nothing. A paused Milestone keeps its tickets, and
their claims: whoever is on one finishes it. Going back to it frees its open tickets to start (no assignee), but for those a
live session is on, or on the spec above or a ticket below: those are named. `start` with a paused one's name goes back to it.
`start` also takes the label `side-quest` off the side quests that are only offered (the board's Available) and names them; the
accepted ones keep it, a stopped one with its work on a branch too, and the tickets stay open (#767). When it cannot tell which those are, it changes nothing.
The Done list is the map's "Done list" section: checkbox lines, a met one ticked with a `Proof:` line under it (ticked by hand
with none, it is not met). With every line met nothing is finished yet: the owner is asked by name. `finish` refuses a list not
met, writes the date and the label, and leaves the map open and current, so the board draws it as finished. The next switch
archives it: no longer current, and closed, its open tickets left under it for the next sort.
Each command, `list` too, has the status board read GitHub again at once (#656).
Exits 0; 1 when GitHub cannot be asked or the tracker says no; 2 for wrong words on the command line.
"""
import argparse
import datetime
import difflib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import board_agents  # noqa: E402
import board_asks  # noqa: E402
import board_now  # noqa: E402
import board_who  # noqa: E402
import frontier  # noqa: E402
import kf_agent_record  # noqa: E402
import kf_state  # noqa: E402
import sidequest  # noqa: E402
from board_quest import DONE_HEAD, FINISHED_ON, done_list, done_matches, finished_question, milestone_name  # noqa: E402
from board_words import CENTRAL  # noqa: E402
from kf_state import CURRENT, FINISHED, PAUSED  # noqa: E402
from statusboard import GhError, gh  # noqa: E402

LABELS = {  # what each says on GitHub, and its colour
    CURRENT: ('The map the status board draws as the main quest (one at a time)', 'FBCA04'),
    PAUSED: ('A Milestone put aside with everything kept; /milestone goes back to it', 'c5def5'),
    FINISHED: ('A Milestone the owner said is finished', 'e8b923')}
MAPS = ('query($owner:String!,$name:String!){repository(owner:$owner,name:$name){'
        + ' '.join(f'l{i}:label(name:"{name}"){{id}}' for i, name in enumerate(LABELS))
        + f' side:label(name:"{sidequest.LABEL}"){{id}}'
        f' issues(labels:{json.dumps(list(LABELS))},first:100,orderBy:{{field:CREATED_AT,direction:DESC}}){{'
        'nodes{id number title state body labels(first:20){nodes{name}}}}}}')
BODY = 'The map of a Milestone: its sub-issues are the steps. Made by `tools/brain/milestone.py`, which moves its labels.\n'


class Refused(Exception):
    """The tracker's state says no: one line for the owner."""


def title_of(name):
    """The title of the map of a Milestone called `name`."""
    return f'Map: the Road to {name}'


def name_arg(text):
    """argparse's type for a new Milestone's name: one the board shows as it is written."""
    name = ' '.join(text.split())
    shown = milestone_name(title_of(name))
    if not name or shown != name[:1].upper() + name[1:]:
        raise argparse.ArgumentTypeError(f'the board would show {name!r} as {shown!r}: give a plain name, with nothing in brackets')
    return name


def words_arg(text):
    """argparse's type for a line of the Done list, or its proof: one line of words."""
    words = ' '.join(text.split())
    if not words:
        raise argparse.ArgumentTypeError('it says nothing')
    return words


def same(name):
    """What two ways of writing one Milestone's name share ("the Beta", "Beta")."""
    words = name.casefold().split()
    return words[1:] if words[:1] == ['the'] and len(words) > 1 else words


class Tracker:
    """The Milestones' maps as GitHub has them, newest first, and the writes."""

    def __init__(self, run_gh):
        self.run_gh, self.wrote = run_gh, False  # wrote: a write was sent, whatever came back
        self.read()

    def read(self):
        got = json.loads(self.run_gh(['api', 'graphql', '-F', 'owner={owner}', '-F', 'name={repo}', '-f', 'query=' + MAPS]))
        repo = got['data']['repository']
        self.ids = {name: (repo[f'l{i}'] or {}).get('id') for i, name in enumerate(LABELS)}
        self.side = (repo.get('side') or {}).get('id')
        self.maps = [{'id': m['id'], 'number': m['number'], 'name': milestone_name(m['title']), 'open': m['state'] == 'OPEN',
                      'body': m['body'] or '', 'labels': {x['name'] for x in m['labels']['nodes']}} for m in repo['issues']['nodes']]

    def _post(self, what, *fields):
        self.wrote = True
        return json.loads(self.run_gh(['api', '--method', 'POST', f'repos/{{owner}}/{{repo}}/{what}',
                                       *(x for f in fields for x in ('-f', f))]))

    def _mutate(self, fields):
        """One request: GitHub runs its fields in order, (mutation, {input field: value})."""
        said = ' '.join(f'm{i}:{name}(input:{{{",".join(f"{k}:{json.dumps(v, ensure_ascii=False)}" for k, v in given.items())}}}){{clientMutationId}}'
                        for i, (name, given) in enumerate(fields))
        if fields:
            self.wrote = True
            self.run_gh(['api', 'graphql', '-f', f'query=mutation{{{said}}}'])

    def make_labels(self):
        for name, (words, colour) in LABELS.items():
            if not self.ids[name]:
                self.ids[name] = self._post('labels', f'name={name}', f'description={words}', f'color={colour}')['node_id']

    def make_map(self, name):
        """A new Milestone's map. It starts paused, so a run cut short here leaves the old one current."""
        made = self._post('issues', f'title={title_of(name)}', f'body={BODY}', 'labels[]=spec', f'labels[]={PAUSED}')
        self.maps.insert(0, {'id': made['node_id'], 'number': made['number'], 'name': milestone_name(title_of(name)),
                             'open': True, 'body': BODY, 'labels': {'spec', PAUSED}})  # its answer: a read may lag
        return self.maps[0]

    def switch(self, to):
        """Make one map the current Milestone and pause any other that is, in one request; a finished one is archived instead:
        no longer current, and closed."""
        old = [m for m in self.maps if CURRENT in m['labels'] and m is not to]
        moves = [(to, CURRENT, PAUSED), *((m, FINISHED if FINISHED in m['labels'] else PAUSED, CURRENT) for m in old)]
        fields = [] if to['open'] else [('reopenIssue', {'issueId': to['id']})]  # the board draws open maps only
        for m, on, off in moves:
            if on not in m['labels']:
                fields.append(('addLabelsToLabelable', {'labelableId': m['id'], 'labelIds': [self.ids[on]]}))
            if off in m['labels']:
                fields.append(('removeLabelsFromLabelable', {'labelableId': m['id'], 'labelIds': [self.ids[off]]}))
        archived = [m for m in self.maps if FINISHED in m['labels'] and m['open'] and m is not to]
        self._mutate(fields + [('closeIssue', {'issueId': m['id']}) for m in archived])
        for m in archived:
            m['open'] = False
        for m, on, off in moves:
            m['labels'] = m['labels'] - {off} | {on}
        to['open'] = True

    def write_body(self, m, body):
        """The map's text, written only when it changes."""
        if body != m['body']:
            self._mutate([('updateIssue', {'id': m['id'], 'body': body})])
            m['body'] = body

    def finish(self, m, body):
        self._mutate([*([('updateIssue', {'id': m['id'], 'body': body})] if body != m['body'] else []),
                      ('addLabelsToLabelable', {'labelableId': m['id'], 'labelIds': [self.ids[FINISHED]]})])
        m.update(body=body, labels=m['labels'] | {FINISHED})

    def free(self, issues):
        """Take the assignees off these tickets, in one request."""
        self._mutate([('removeAssigneesFromAssignable', {'assignableId': i['id'], 'assigneeIds': [a['id'] for a in i['assignees']['nodes']]})
                      for i in issues])

    def side_quest_label(self, issues, on):
        """Put the side quests' label on these tickets, or take it off, in one request."""
        self._mutate([('addLabelsToLabelable' if on else 'removeLabelsFromLabelable', {'labelableId': i['id'], 'labelIds': [self.side]})
                      for i in issues])


WORK_KEPT = re.compile(r'^(Saved|Picked up): branch ', re.M)  # in its text (sidequest.py) or a comment (resume.md, "Give up the claims")


def accepted(issue):
    """Whether a side quest's ticket itself says the owner accepted it: claimed, picked, or stopped with its work on a branch."""
    texts = [issue['body'] or '', *(c['body'] for c in issue['comments']['nodes'])]
    return bool(issue['assignees']['nodes'] or board_asks.IN_LINE.search(texts[0]) or any(map(WORK_KEPT.search, texts)))


def only_offered(tracker, gather):
    """The numbers of the open side quests the owner has not accepted, as the status board has them (who is at work too). Their
    tickets are looked at again at the write (clear_offered)."""
    if not any(sidequest.LABEL in frontier.labels_of(i) for i in frontier.open_issues(tracker.run_gh)):
        return []
    snap = gather()
    unread = sidequest.unread(snap)
    if unread:
        raise Refused(f"cannot tell which side quests are only offered, so nothing is changed: could not read {'; '.join(unread)}")
    return [q['number'] for q in snap['side_quests'] if not q['accepted']]


def clear_offered(tracker, numbers):
    """Take the label off the side quests only offered. Their tickets are read just before, and again after: one accepted
    meanwhile keeps the label or gets it back. The names are printed before the write: a run cut short after it has said them,
    and the next one finds no label to name."""
    def read(numbers):
        return [i for i in frontier.open_issues(tracker.run_gh) if i['number'] in numbers]

    def names(issues):
        return '; '.join(f"#{i['number']} {i['title']}" for i in issues)
    off = [i for i in read(numbers) if sidequest.LABEL in frontier.labels_of(i) and not accepted(i)] if numbers else []
    if off:
        print(f'No longer offered as side quests (the tickets stay open): {names(off)}', flush=True)
        tracker.side_quest_label(off, on=False)
        back = [i for i in read([i['number'] for i in off]) if accepted(i)]
        tracker.side_quest_label(back, on=True)
        if back:
            print(f'Accepted just now, so still side quests: {names(back)}', flush=True)


def unfinished(tracker, name):
    """The one unfinished Milestone of that name, or None."""
    found = [m for m in tracker.maps if FINISHED not in m['labels'] and same(m['name']) == same(name)]
    if len(found) > 1:
        raise Refused(f"{' and '.join('#%d' % m['number'] for m in found)} are both called that: give the number (`back <n>`)")
    return found[0] if found else None


def named(tracker, words):
    """The Milestone the words name, by its number or its name (an unfinished one first)."""
    number = next((m for m in tracker.maps if words.strip().lstrip('#') == str(m['number'])), None)
    found = number or unfinished(tracker, words) or next((m for m in tracker.maps if same(m['name']) == same(words)), None)
    if not found:
        raise Refused(f'no Milestone is called "{words}"')
    return found


def find(tracker, words):
    """The Milestone to go back to."""
    found = named(tracker, words)
    if FINISHED in found['labels'] and CURRENT not in found['labels']:
        raise Refused(f"#{found['number']} {found['name']} is finished: there is nothing to go back to")
    return found


def current(tracker, words):
    """The current Milestone, not finished, which the words must name: nothing is written into another one's map."""
    m = named(tracker, words)
    if FINISHED in m['labels']:
        raise Refused(f"#{m['number']} {m['name']} is finished: its Done list stays as it is")
    if CURRENT not in m['labels']:
        raise Refused(f"#{m['number']} {m['name']} is paused: go back to it first (`back {m['number']}`)")
    return m


def newline(body):
    """How the map's text ends its lines (a text typed on GitHub: \\r\\n)."""
    return '\r\n' if '\r\n' in body else '\n'


def with_done_list(body, lines):
    """The map's text with these lines as its Done list. Only checkbox lines and their proofs change: a line that stays keeps
    its place, and every other character of the text is kept. With no such section, it goes at the end."""
    nl = newline(body)
    said = [f"- [{'x' if d['met'] else ' '}] {d['line']}" + (f"{nl}  Proof: {d['proof']}" if d['met'] else '') for d in lines]
    had, head = done_matches(body), DONE_HEAD.search(body)
    if not head:
        gap = 2 - min(2, len(re.search(r'(?:\r?\n)*\Z', body)[0].replace('\r', ''))) if body.strip() else 0
        return body + nl * gap + f'## Done list{nl}{nl}' + nl.join(said) + nl
    if not had:
        rest = body[head.end():]
        return body[:head.end()] + nl * 2 + nl.join(said) + ('' if re.match(r'\r?\n[ \t]*\r?\n', rest) else nl) + rest
    new, edits = [d['line'] for d in lines], []  # edits: (from, to, the text there now)
    old = [d['line'] for d in done_list(body)]
    for _, i, i2, j, j2 in difflib.SequenceMatcher(None, [x.casefold() for x in old], [x.casefold() for x in new], False).get_opcodes():
        both = min(i2 - i, j2 - j)
        edits += [(had[i + k].start(), had[i + k].end(), said[j + k]) for k in range(both) if old[i + k] != new[j + k]]
        for m in had[i + both:i2]:
            edits.append((m.start(), m.end() + len(re.compile(r'(?:\r?\n)?').match(body, m.end())[0]), ''))
        if j + both < j2:
            more = said[j + both:j2]
            if i + both:  # after the line before it and the notes under that one
                at = re.compile(r'(?:\r?\n[ \t]+\S[^\r\n]*)*').match(body, had[i + both - 1].end()).end()
                edits.append((at, at, ''.join(nl + x for x in more)))
            else:
                edits.append((had[0].start(), had[0].start(), ''.join(x + nl for x in more)))
    for start, end, text in sorted(edits, reverse=True):
        body = body[:start] + text + body[end:]
    return body


def write_done_list(tracker, name, lines):
    """The whole Done list of the current Milestone; a line it had keeps its proof."""
    m = current(tracker, name)
    had = {d['line'].casefold(): d for d in done_list(m['body'])}
    if len({ln.casefold() for ln in lines}) < len(lines):
        raise Refused('a line is there twice')
    tracker.write_body(m, with_done_list(m['body'], [dict(had.get(ln.casefold(), {'proof': '', 'met': False}), line=ln) for ln in lines]))


def mark(tracker, line, proof):
    """Mark a line of the current Milestone's Done list met, its proof under it (one already met keeps the proof it has), or
    with no proof not met. Nothing else of the map's text changes."""
    for m in (m for m in tracker.maps if CURRENT in m['labels']):
        body = m['body']
        d, at = next(((d, at) for d, at in zip(done_list(body), done_matches(body)) if d['line'].casefold() == line.casefold()), (None, None))
        if d:
            if not proof:
                current(tracker, str(m['number']))  # a finished one stays as it is
            if not (proof and d['met']):
                said = f"{at['box']}{'x' if proof else ' '}] {at['line']}" + (f'{newline(body)}  Proof: {proof}' if proof else '')
                tracker.write_body(m, body[:at.start()] + said + body[at.end():])
            return
    raise Refused(f'the current Milestone\'s Done list has no line "{line}" (`list` shows it)')


def finish(tracker, name, today):
    """Mark the current Milestone finished, on the owner's yes: its date first, then its label, in one request. It stays open
    and current, so the board draws it as finished, until a switch archives it."""
    if FINISHED in named(tracker, name)['labels']:
        return
    m = current(tracker, name)
    lines = done_list(m['body'])
    if not lines:
        raise Refused(f"#{m['number']} {m['name']} has no Done list: write it first (`done-list`)")
    if not all(d['met'] for d in lines):
        raise Refused(f"#{m['number']} {m['name']} has lines not met yet: {'; '.join(d['line'] for d in lines if not d['met'])} "
                      "(`tick` each with its proof; the owner's own word is one)")
    tracker.make_labels()
    tracker.finish(m, m['body'] if FINISHED_ON.search(m['body']) else f"Finished: {today}\n\n{m['body']}")


def done_words(m):
    """A Milestone's Done list as `list` prints it."""
    lines = done_list(m['body'])
    said = [f"Done when ({sum(d['met'] for d in lines)} of {len(lines)}):",
            *(f"  [x] {d['line']} (proof: {d['proof']})" if d['met'] else f"  [ ] {d['line']}" for d in lines)] if lines else []
    if lines and all(d['met'] for d in lines) and FINISHED not in m['labels']:
        said.append(f'Every line is met. Ask the owner: "{finished_question(m["name"])}" Only their yes finishes it.')
    return said


def live(list_agents, notes):
    """(the live leads' now-files, the live agents with their tickets), as board_who.on takes them."""
    try:
        names = board_now.live_sessions(list_agents())
    except Exception as ex:  # noqa: BLE001  (herdr unreadable: a ticket in hand must not be offered to another)
        raise Refused(f'cannot tell which tickets a live session is on, so nothing is changed ({ex})') from ex
    records = [kf_agent_record.read(notes, n) for n in sorted(names)]
    return board_now.read_leads(notes, names)[0], [dict(r, status='working') for r in records if r]


def listing(tracker):
    """Every Milestone, one line each: current, paused, finished with the date its map holds."""
    lines = {'Current': [], 'Paused': [], 'Finished': []}
    for m in tracker.maps:
        kind = 'Current' if CURRENT in m['labels'] else 'Finished' if FINISHED in m['labels'] else 'Paused'
        day = FINISHED_ON.search(m['body']) if FINISHED in m['labels'] else None
        lines[kind].append((kind + ', finished' * (kind == 'Current' and FINISHED in m['labels'])) + f": #{m['number']} {m['name']}"
                           + (f' ({day[1]})' if day else '')
                           + (f" (its map is closed, so the board does not show it: `back {m['number']}` opens it)"
                              if kind == 'Current' and not m['open'] else ''))
    head = {0: ['No Milestone is current.'], 1: []}.get(len(lines['Current']), [
        'Two Milestones are current: `back <n>` with the right one pauses the other.'])
    return head + [ln for kind in lines.values() for ln in kind] + [
        ln for m in tracker.maps if CURRENT in m['labels'] for ln in done_words(m)]


def half_done(tracker):
    """What to say after a write GitHub answered with an error: what is current, looked at again."""
    said = 'GitHub may have done only part of it'
    try:
        tracker.read()
    except (GhError, ValueError):
        return f'{said}, and what is current cannot be read. Run it again.'
    now = ' and '.join(f"#{m['number']} {m['name']}" for m in tracker.maps if CURRENT in m['labels'])
    return f"{said}. Current now: {now or 'none'}. Run it again."


def go_to(tracker, m, list_agents, notes, offered=()):
    """Switch to a Milestone. A paused one's tickets are freed first: cut short between the two, it is still paused and the
    next run carries on; once it is current its claims are never touched. So with the side quests only
    `offered`, which a new one clears (#767). Returns what to say of the claims."""
    said = []
    if CURRENT not in m['labels']:
        issues = {i['number']: i for i in frontier.open_issues(tracker.run_gh)}
        claimed = [n for n in board_who.under(m['number'], issues) if issues[n]['assignees']['nodes']]
        leads, agents = live(list_agents, notes) if claimed else ([], [])
        on = {n: board_who.on({n, *board_who.under(n, issues), *board_who.above(n, issues)}, leads, agents) for n in claimed}
        kept = [n for n in claimed if on[n]['leads'] or on[n]['agents']]
        free = [n for n in claimed if n not in kept]
        tracker.free([issues[n] for n in free])
        if free:
            said.append(f"Free to start again: {', '.join(f'#{n}' for n in free)}")
        if kept:
            who = sorted({x for n in kept for x in map(board_who.called, (*on[n]['leads'], *on[n]['agents']))})
            said.append(f"Still claimed, a live session is on it: {', '.join(f'#{n}' for n in kept)} ({', '.join(who)})")
    clear_offered(tracker, offered)
    tracker.switch(m)
    return said


def parser():
    ap = argparse.ArgumentParser(prog='milestone.py', description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest='do', required=True)
    sub.add_parser('list', help='every Milestone: current, paused, finished')
    sub.add_parser('start', help='make a Milestone and switch to it').add_argument('name', type=name_arg)
    sub.add_parser('back', help='go back to a paused Milestone').add_argument('name', help='its name or its number')
    dl = sub.add_parser('done-list', help="write the current Milestone's Done list, all its lines")
    dl.add_argument('name', help='its name or its number')
    dl.add_argument('line', nargs='+', type=words_arg)
    ti = sub.add_parser('tick', help="mark a line of the current Milestone's Done list met")
    ti.add_argument('line', type=words_arg, help='the line, word for word')
    ti.add_argument('--proof', required=True, type=words_arg, help="what proves it: a check, a log, a test or the owner's own word")
    sub.add_parser('untick', help='mark a line not met after all').add_argument('line', type=words_arg, help='the line, word for word')
    sub.add_parser('finish', help="mark the current Milestone finished, on the owner's yes").add_argument('name', help='its name or its number')
    return ap


def main(argv=None, run_gh=gh, list_agents=board_agents.herdr_agents, notes=kf_state.NOTES, today=None, gather=sidequest.board):
    a, tracker = parser().parse_args(argv), None
    try:
        tracker = Tracker(run_gh)
        said = []
        if a.do == 'done-list':
            write_done_list(tracker, a.name, a.line)
        elif a.do in ('tick', 'untick'):
            mark(tracker, a.line, a.proof if a.do == 'tick' else '')
        elif a.do == 'finish':
            finish(tracker, a.name, today or datetime.datetime.now(CENTRAL).date().isoformat())
        elif a.do != 'list':
            m = find(tracker, a.name) if a.do == 'back' else unfinished(tracker, a.name)
            offered = only_offered(tracker, gather) if a.do == 'start' and not (m and CURRENT in m['labels']) else ()
            tracker.make_labels()
            said = go_to(tracker, m or tracker.make_map(a.name), list_agents, notes, offered)
        print('\n'.join(listing(tracker) + said))
    except (GhError, Refused, ValueError) as ex:  # ValueError: gh printed no JSON
        half = tracker and tracker.wrote and not isinstance(ex, Refused)
        print(f'milestone.py: {ex}' + (f'. {half_done(tracker)}' if half else ''), file=sys.stderr)
        return 1
    finally:  # after the last write, also when the run is cut short
        try:
            kf_state.ask_board(notes)
        except OSError as ex:
            print(f'milestone.py: the board shows it within 2 minutes, not at once ({ex})', file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
