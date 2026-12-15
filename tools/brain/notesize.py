"""Whether the handoff note is saved and small enough to hand over (#669): `kf-next` runs it, the notes fetched, and starts
nothing when it says no.

    notesize.py "<task>"

LIMIT characters for the index (~/kaijuflow-notes/NEXT_SESSION.md) and for a lead file (leads/<ticket>.md): the index's is
the context review's advice (owner, 2026-12-06: "yes to all"), and the two together are the 8,000 the owner agreed to on
2026-12-03. A file over the limit is named with how much to cut and its biggest parts. A file is saved when the notes'
origin/main has it as it is here. The index failing either exits 1, and so does the task's own lead file; another lead's file
only warns, since only its own lead may trim or save it.

The task's own lead file: the `leads/<n>.md` it names; else, for each #n in it, `leads/<n>.md` and the file of the index's
"Next command" line with that #n in its bold name or its command. A task with neither is held to every lead file.
"""
import glob
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import brain_state as kf_state  # noqa: E402
from session_page import LEAD_FILE, section  # noqa: E402

INDEX = 'NEXT_SESSION.md'
LIMIT = 4000
NAME_YOURS = '. Not your lead\'s file? Then leave it, and name your own in the task: "... (leads/<ticket>.md)"'
TICKET = re.compile(r'#(\d+)\b')


def own(task, index):
    """The lead files the task's session reads, or None when the task does not say."""
    named, tickets = set(LEAD_FILE.findall(task)), set(TICKET.findall(task))
    if named or not tickets:
        return named or None
    files = {f'leads/{n}.md' for n in tickets}
    for line in re.split(r'^- ', section(index, 'Next command'), flags=re.M)[1:]:
        if tickets & set(TICKET.findall(' '.join(re.findall(r'\*\*.*?\*\*|`[^`]*`', line, re.S)))):
            files |= set(LEAD_FILE.findall(line))
    return files


def biggest(text):
    """The three biggest `## ` parts, by name and size."""
    parts = [(len(x), x.split('\n', 1)[0].split(' (')[0].strip()) for x in re.split(r'^## ', text, flags=re.M)[1:]]
    return ', '.join(f'{name} ({size:,})' for size, name in sorted(parts, reverse=True)[:3])


def unsaved():
    """The index and lead files that are not on the notes' origin/main as they are here, a removed one too."""
    out = [subprocess.run(['git', *args, '-z', *end, '--', INDEX, 'leads'], cwd=kf_state.NOTES, check=True, capture_output=True, text=True).stdout
           for args, end in ((['diff', '--no-renames', '--name-only'], ['origin/main']), (['ls-files', '--others', '--exclude-standard'], []))]
    return sorted({name for name in ''.join(out).split('\0') if name})


def main(task):
    notes = {}
    for path in [os.path.join(kf_state.NOTES, INDEX), *sorted(glob.glob(os.path.join(kf_state.NOTES, 'leads', '*.md')))]:
        with open(path, encoding='utf-8', errors='replace') as f:
            notes[os.path.relpath(path, kf_state.NOTES)] = f.read()
    mine = own(task, notes[INDEX])
    stops = False
    for name in unsaved():
        if name != INDEX and mine is not None and name not in mine:
            print(f"kf-next: warning: {name} is not committed and pushed; it is another lead's to save", file=sys.stderr)
            continue
        stops = True
        print(f'kf-next: {name} is not committed and pushed to origin/main: save it with kf-save-notes' + (
            '' if name == INDEX or mine is not None else NAME_YOURS), file=sys.stderr)
    for name, text in notes.items():
        size = len(text)
        if size <= LIMIT:
            continue
        if name != INDEX and mine is not None and name not in mine:
            print(f"kf-next: warning: {name} is {size:,} characters (over {LIMIT:,}); it is another lead's to trim", file=sys.stderr)
            continue
        stops = True
        parts = biggest(text)
        print(f'kf-next: {name} is {size:,} characters, over its limit of {LIMIT:,}: cut {size - LIMIT:,}.'
              + (f' Biggest parts: {parts}.' if parts else ''), file=sys.stderr)
        if name != INDEX and mine is None:
            print(f'kf-next: {name}{NAME_YOURS}', file=sys.stderr)
    return int(stops)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
