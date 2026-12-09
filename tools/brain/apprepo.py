"""Where the app is (#718): the one setting of the brain tools for it.

The workshop (this checkout: tickets, rules, `tools/brain`) and the app (KaijuFlow's code, the Installer, pull requests and
Releases) are one repo until the split, and two after it. So a tool never looks for the app's files in its own repo:

- `APP` is the app's checkout: the one KF_APP names, else this checkout while the app is in it, else APP_FOLDER.
- `gh` takes its repo from the folder it runs in, so a tool asks for tickets in `WORKSHOP`, and for pull requests, Releases
  and the lock on main in `APP`. No repo's name is needed, and a renamed repo changes nothing here.
"""
import os
import sys

APP_FOLDER = '~/code/KaijuFlow-app'  # the app's main checkout once it has a repo of its own
MARK = os.path.join('release', 'versionfile.py')  # a checkout that holds it holds the app

WORKSHOP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _app():
    if os.environ.get('KF_APP'):
        return os.path.abspath(os.path.expanduser(os.environ['KF_APP']))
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
