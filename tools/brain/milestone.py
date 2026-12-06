"""A Milestone's writes in the tracker, all of them (#647, #648): its map, and the labels that say which one is current.

    python3 -I tools/brain/milestone.py start "<name>"       # make it and switch to it; the one before is paused

Only the owner sets or changes the Milestone (rules.md, "Only the owner sets the Milestone"): run `start` only on their word.

A Milestone is an issue, its map (label `spec`), with its steps as sub-issues and one of these labels: `milestone:current`
(one open map), `milestone:paused`, `milestone:finished` (kf_state.py).

A switch is one request to GitHub, so a run cut short leaves the old Milestone current or the new one, never two or none. Run
again, it carries on where it stopped; with nothing left to do it writes nothing. A paused Milestone keeps its tickets, and
their claims: whoever is on one finishes it.
Exits 0; 1 when GitHub cannot be asked or the tracker says no; 2 for wrong words on the command line.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import board_agents  # noqa: E402
import kf_state  # noqa: E402
from board_quest import milestone_name  # noqa: E402
from kf_state import CURRENT, FINISHED, PAUSED  # noqa: E402
from statusboard import GhError, gh  # noqa: E402

LABELS = {  # what each says on GitHub, and its colour
    CURRENT: ('The map the status board draws as the main quest (one at a time)', 'FBCA04'),
    PAUSED: ('A Milestone put aside with everything kept; /milestone goes back to it', 'c5def5'),
    FINISHED: ('A Milestone the owner said is finished', 'e8b923')}
MAPS = ('query($owner:String!,$name:String!){repository(owner:$owner,name:$name){'
        + ' '.join(f'l{i}:label(name:"{name}"){{id}}' for i, name in enumerate(LABELS))
        + f' issues(labels:{json.dumps(list(LABELS))},first:100,orderBy:{{field:CREATED_AT,direction:DESC}}){{'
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


def same(name):
    """What two ways of writing one Milestone's name share ("the Beta", "Beta")."""
    words = name.casefold().split()
    return words[1:] if words[:1] == ['the'] and len(words) > 1 else words


class Tracker:
    """The Milestones' maps as GitHub has them, newest first, and the writes."""

    def __init__(self, run_gh):
        self.run_gh = run_gh
        self.read()

    def read(self):
        got = json.loads(self.run_gh(['api', 'graphql', '-F', 'owner={owner}', '-F', 'name={repo}', '-f', 'query=' + MAPS]))
        repo = got['data']['repository']
        self.ids = {name: (repo[f'l{i}'] or {}).get('id') for i, name in enumerate(LABELS)}
        self.maps = [{'id': m['id'], 'number': m['number'], 'name': milestone_name(m['title']), 'open': m['state'] == 'OPEN',
                      'body': m['body'] or '', 'labels': {x['name'] for x in m['labels']['nodes']}} for m in repo['issues']['nodes']]

    def holding(self, label):
        return [m for m in self.maps if label in m['labels']]

    def _post(self, what, *fields):
        return json.loads(self.run_gh(['api', '--method', 'POST', f'repos/{{owner}}/{{repo}}/{what}',
                                       *(x for f in fields for x in ('-f', f))]))

    def _mutate(self, fields):
        """One request: GitHub runs its fields in order, (mutation, {input field: value})."""
        said = ' '.join(f'm{i}:{name}(input:{{{",".join(f"{k}:{json.dumps(v)}" for k, v in given.items())}}}){{clientMutationId}}'
                        for i, (name, given) in enumerate(fields))
        if fields:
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
        """Make one map the current Milestone and pause any other that is, in one request."""
        old = [m for m in self.holding(CURRENT) if m is not to]
        moves = [(to, CURRENT, PAUSED), *((m, PAUSED, CURRENT) for m in old)]
        fields = []
        for m, on, off in moves:
            if on not in m['labels']:
                fields.append(('addLabelsToLabelable', {'labelableId': m['id'], 'labelIds': [self.ids[on]]}))
            if off in m['labels']:
                fields.append(('removeLabelsFromLabelable', {'labelableId': m['id'], 'labelIds': [self.ids[off]]}))
        self._mutate(fields)
        for m, on, off in moves:
            m['labels'] = m['labels'] - {off} | {on}


def find(tracker, name):
    """The unfinished Milestone of that name, or None."""
    found = [m for m in tracker.maps if FINISHED not in m['labels'] and same(m['name']) == same(name)]
    return found[0] if found else None


def listing(tracker):
    """Every Milestone, one line each."""
    return [f"{word}: #{m['number']} {m['name']}" for word, label in (('Current', CURRENT), ('Paused', PAUSED))
            for m in tracker.holding(label)]


def start(tracker, name):
    tracker.make_labels()
    tracker.switch(find(tracker, name) or tracker.make_map(name))


def parser():
    ap = argparse.ArgumentParser(prog='milestone.py', description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest='do', required=True)
    sub.add_parser('start', help='make a Milestone and switch to it').add_argument('name', type=name_arg)
    return ap


def main(argv=None, run_gh=gh, list_agents=board_agents.herdr_agents, notes=kf_state.NOTES):
    a = parser().parse_args(argv)
    try:
        tracker = Tracker(run_gh)
        start(tracker, a.name)
        print('\n'.join(listing(tracker)))
    except (GhError, Refused) as ex:
        print(f'milestone.py: {ex}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
