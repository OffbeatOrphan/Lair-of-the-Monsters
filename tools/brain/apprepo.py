"""Where the app is (#718): the one setting of the brain tools for it.

The workshop (this checkout: tickets, rules, `tools/brain`) and the app (KaijuFlow's code, the Installer, pull requests and
Releases) are one repo until the split, and two after it. So a tool never looks for the app's files in its own repo:

- `APP` is the app's checkout: the one KF_APP names, else this checkout while the app is in it, else APP_FOLDER.
- `gh` takes its repo from the folder it runs in, so a tool asks for tickets in `WORKSHOP`, and for pull requests, Releases
  and the lock on main in `APP`. No repo's name is needed, and a renamed repo changes nothing here.
- A pull request in the app's public repo cannot link a ticket of the private workshop ("Closes #575" would mean the app's
  own #575), so a line in its text names it: `Workshop ticket: 575` (TICKETS). Nothing closes that ticket by itself.
"""
import os
import re
import sys

APP_FOLDER = '~/code/KaijuFlow-app'  # the app's main checkout once it has a repo of its own
MARK = os.path.join('release', 'versionfile.py')  # a checkout that holds it holds the app

WORKSHOP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _app():
    if os.environ.get('KF_APP'):
        named = os.path.abspath(os.path.expanduser(os.environ['KF_APP']))
        return WORKSHOP if os.path.realpath(named) == os.path.realpath(WORKSHOP) else named  # one repo, however it is spelled
    return WORKSHOP if os.path.isfile(os.path.join(WORKSHOP, MARK)) else os.path.expanduser(APP_FOLDER)


APP = _app()
REPOS = list(dict.fromkeys((WORKSHOP, APP)))  # each checkout once: where a commit, a branch or a worktree can be


def use(*folders):
    """Let the Python files in these folders of the app be imported. Last on the path: a brain tool's own name wins."""
    for folder in folders:
        path = os.path.join(APP, folder)
        if not os.path.isdir(path):
            raise ImportError(f'no checkout of the app at {APP} (no {folder}/ there): clone it there, or name another one in KF_APP')
        if path not in sys.path:
            sys.path.append(path)


TICKETS = re.compile(r'^Workshop tickets?: *(\d+(?:, *\d+)*)[ \t]*\r?$', re.I | re.M)


def tickets_named(body):
    """The workshop's tickets a pull request's text names."""
    return [int(n) for line in TICKETS.findall(body or '') for n in line.split(',')]


def tickets_of(pr, repos=None):
    """The numbers of the tickets a pull request is for; `pr` as `gh --json body,closingIssuesReferences` gives it."""
    return tickets_named(pr['body']) if len(repos or REPOS) > 1 else [i['number'] for i in pr['closingIssuesReferences']]
