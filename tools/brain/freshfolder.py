"""freshfolder.py (#1275): may a release tool run from this folder? The one check that all of them ask before they do anything:
making the clean copy, searching and signing a draft, the blank machine's test. The lookout asks it too, and only warns.

    why = freshfolder.refusal(HERE)     None: go on. Else why not, and which folder to use, in plain words. It never raises

A folder may be used when it has no changes of its own and its TOOLS are the same as on GitHub's main, asked at that moment.
Another commit alone is no reason, so an unrelated merge does not stop a Version. Not able to tell is a no.
It moves no branch: it only fetches what main holds.
"""
import os
import subprocess

FOLDER = '~/code/Lair-of-the-Monsters'  # the Lair's main folder, the one to use
TOOLS = ('tools', 'release', 'installer')
MAIN = 'refs/heads/main'
LONGEST = 120  # seconds for one answer from GitHub


def owners_line(tool):
    """`tool` as the owner is handed it: whole, so that it works in any terminal window, whatever folder that is in (#1288)."""
    return f'python3 -I {FOLDER}/tools/brain/{tool}'


class No(Exception):
    """Why the folder may not be used."""


def git(folder, *args, no):
    """Git's answer, as a session without `ck-owner` gets it: the owner's key and settings are for the app's repo. `no` is what it
    means when git gives none."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_') and k not in ('GH_TOKEN', 'GITHUB_TOKEN')}
    try:
        r = subprocess.run(['git', '--no-optional-locks', '-C', folder, *args], env={**env, 'GIT_TERMINAL_PROMPT': '0', 'LC_ALL': 'C'},
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, errors='replace', timeout=LONGEST)
    except subprocess.TimeoutExpired:
        raise No(f'{no} (git {args[0]} took more than {LONGEST} seconds)') from None
    except OSError as e:
        raise No(f'{no} ({e})') from None
    if r.returncode:
        raise No(f"{no} ({(r.stderr.strip() or 'git gave no reason').splitlines()[-1]})")
    return r.stdout


def some(names):
    return ', '.join(names[:3]) + (f' and {len(names) - 3} more' if len(names) > 3 else '')


def folder_of(here):
    """The whole folder that holds `here`, to be named; `here` itself when it is in no Git folder."""
    at = here = os.path.realpath(here)
    while not os.path.exists(os.path.join(at, '.git')):
        if at == os.path.dirname(at):
            return here
        at = os.path.dirname(at)
    return at


def look(here):
    unsure = 'It cannot tell whether this folder is up to date: '
    top = git(here, 'rev-parse', '--show-toplevel', no=unsure + 'it is no Git folder').rstrip('\n')
    own = git(top, 'status', '--porcelain', '-z', '--no-renames', '--untracked-files=all', no=unsure + 'Git could not look for changes').split('\0')[:-1]
    if own:
        raise No(f'This folder has changes of its own: {some([line[3:] for line in own])}')
    silent = unsure + 'GitHub did not answer'
    there = git(top, 'ls-remote', 'origin', MAIN, no=silent).split()
    if not there:
        raise No(unsure + 'GitHub has no main')
    # Into no branch and no FETCH_HEAD: other sessions fetch in the same repo at the same time
    git(top, 'fetch', '--quiet', '--no-tags', '--no-write-fetch-head', '--refmap=', 'origin', MAIN, no=silent)
    other = git(top, 'diff-tree', '-r', '-z', '--name-only', '--no-renames', there[0], 'HEAD', '--', *TOOLS,
                no=unsure + "Git could not compare it with GitHub's main").split('\0')[:-1]
    if other:
        raise No(f"This folder's tools are not the ones on GitHub's main: {some(other)}")


def refusal(here):
    """Why no release tool may run from the folder that holds `here`, with the folder to use; None when it may."""
    try:
        look(here)
    except No as e:
        use, here = os.path.expanduser(FOLDER), folder_of(here)
        if (here + os.sep).startswith(os.path.realpath(use) + os.sep):
            return f'{e}.\nThis is the right folder, {use}, but it must be as GitHub\'s main is: git -C {use} pull'
        return f'{e}.\nThis folder: {here}\nUse this one: {use}'
    return None
