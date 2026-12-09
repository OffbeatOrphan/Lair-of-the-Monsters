"""The lookout (#755): looks, as a stranger without a login, at everything public in the app's repo, and alerts the owner when the
clean test (cleansearch.py) finds anything old or private there.

    kf-lookout          look now
    kf-lookout on       look, then switch on the timer that runs `kf-lookout due` every 15 minutes. Only when the repo is public
    kf-lookout due      look when something was pushed since the last whole look, or that is a day old
    kf-lookout off      switch the timer off

Exit 0: all of it was looked at, and nothing was found. 1: finds; the owner is alerted (kf-alert), about the same finds once a day.
2: cannot tell: GitHub did not answer, or there is no public repo. That is never "nothing found". It is tried again at the next
`due`, and the owner is alerted when a day has gone by without a whole look. Until it is switched on it never alerts.

It looks at every branch, tag and pull request with all their commits and files; the texts and comments of the repo, its pull
requests, tickets, commits and Releases; the Releases' files; and the account's own page. Not at the image (searched before a
Version is published), the logs of GitHub's tests, or a commit no branch holds any more. A wiki, discussions, projects or a website
it cannot read: that one is on is a find.
"""
import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I leaves it off
import cleansearch  # noqa: E402

REPO = 'OffbeatOrphan/Codename-Kaiju'
API = 'https://api.github.com'
GIT = f'https://github.com/{REPO}.git'
TIMER = '~/.config/systemd/user/kf-lookout.timer'  # it is there: the lookout is switched on


class CannotTell(Exception):
    """Why, as one sentence's end."""


def git(*args):
    """What git says to someone without a login: none of this laptop's settings, saved logins or keys."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'SSH_'))}
    with tempfile.TemporaryDirectory(prefix='kf-lookout-home-') as home:
        env |= {'HOME': home, 'XDG_CONFIG_HOME': home, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_TERMINAL_PROMPT': '0', 'LC_ALL': 'C'}
        try:
            r = subprocess.run(['git', *args], cwd=home, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors='replace', timeout=600)
        except subprocess.TimeoutExpired:
            raise CannotTell(f'GitHub did not answer git {args[0]} in 10 minutes') from None
    if r.returncode:
        raise CannotTell(f"GitHub did not answer git {args[0]}: {(r.stderr.strip() or 'no reason given').splitlines()[-1]}")
    return r.stdout


def fetch(address):
    """(bytes, the next page's address or None), asked without a login."""
    try:
        with urllib.request.urlopen(urllib.request.Request(address, headers={'User-Agent': 'lookout'}), timeout=60) as r:
            more = re.search(r'<([^>]+)>; rel="next"', r.headers.get('Link') or '')
            return r.read(), more and more[1]
    except urllib.error.HTTPError as e:
        e.close()
        raise CannotTell(f'GitHub answered {e.code} for {address}') from None
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise CannotTell(f'GitHub did not answer for {address} ({type(e).__name__})') from None


def ask(path, kind):
    """The API's answer, which must be a `kind`: a dict, or a list with all its pages."""
    out, address = kind(), f'{API}{path}' + ('?state=all&per_page=100' if kind is list else '')
    while address:
        data, address = fetch(address)
        try:
            page = json.loads(data)
        except ValueError:
            page = None
        if not isinstance(page, kind):
            raise CannotTell(f'GitHub gave no real answer for {path}')
        out = out + page if kind is list else page
    return out


def texts(whose, what, path=''):
    """Each text in one of the API's answers, named by its place. Not GitHub's own numbers and addresses: they hold a short word
    by chance, and the names in them stand in fields of their own."""
    if isinstance(what, str):
        yield cleansearch.Text(f"{whose}'s{path}", what)
    for key, value in what.items() if isinstance(what, dict) else ():
        if key not in ('node_id', 'url') and not key.endswith('_url'):
            yield from texts(whose, value, f"{path} {key.replace('_', ' ')}")
    for value in what if isinstance(what, list) else ():
        yield from texts(whose, value, path)


def code(tmp):
    folder = os.path.join(tmp, 'code.git')
    git('clone', '-q', '--mirror', GIT, folder)
    yield cleansearch.Repo(folder)


def pages(tmp):
    """The repo's and the account's own texts, and everyone's on pull requests, tickets and commits."""
    repo = ask(f'/repos/{REPO}', dict)
    yield from texts('the repo', repo)
    yield from (f"the repo's {part}: switched on, and the lookout cannot read it" for part in ('wiki', 'discussions', 'projects', 'pages') if repo.get(f'has_{part}'))
    yield from texts('the account', ask(f"/users/{REPO.split('/')[0]}", dict))
    comments = ['comments']
    if repo.get('has_pull_requests', True):  # GitHub answers 404 for them when they are off
        for pull in ask(f'/repos/{REPO}/pulls', list):
            yield from texts(f"pull request #{pull['number']}", pull)
            yield from texts(f"a review of pull request #{pull['number']}", ask(f"/repos/{REPO}/pulls/{pull['number']}/reviews", list))
        comments.append('pulls/comments')
    if repo.get('has_pull_requests', True) or repo.get('has_issues'):
        comments.append('issues/comments')
    for ticket in ask(f'/repos/{REPO}/issues', list):
        if 'pull_request' not in ticket:
            yield from texts(f"ticket #{ticket['number']}", ticket)
    for where in comments:
        for comment in ask(f'/repos/{REPO}/{where}', list):
            yield from texts(f"a comment at {'/'.join(comment['html_url'].split('/')[5:])}", comment)


def releases(tmp):
    top = os.path.join(tmp, 'releases')
    for release in ask(f'/repos/{REPO}/releases', list):
        tag = release['tag_name']
        yield from texts(f'the Release {tag}', release)
        for file in release['assets']:
            data, _ = fetch(file['browser_download_url'])
            if len(data) != file['size']:
                raise CannotTell(f"GitHub gave only a part of {file['name']} of the Release {tag}")
            folder = os.path.join(top, f"Release {tag.replace('/', '_')}")
            if not os.path.isdir(top):
                yield cleansearch.Files(top)  # searched later, with all that is in it by then
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, file['name'].replace('/', '_')), 'xb') as f:
                f.write(data)


def look():
    """(every find in what is public, why a part of it could not be read). What could be read is searched either way."""
    things, finds, why = [], [], []
    with tempfile.TemporaryDirectory(prefix='kf-lookout-') as tmp:
        for part in (code, pages, releases):
            try:
                for thing in part(tmp):
                    (finds if isinstance(thing, str) else things).append(thing)
            except CannotTell as e:
                why.append(str(e))
            except (OSError, LookupError, TypeError, AttributeError) as e:  # an answer unlike GitHub's
                why.append(f"the {part.__name__} could not be read ({type(e).__name__})")
        return finds + (cleansearch.search(*things) if things else []), why


def alert(text):
    subprocess.run([os.path.expanduser('~/.local/bin/kf-alert'), text], timeout=30, check=True)


def look_and_tell():
    finds, _ = look()
    if finds and os.path.exists(os.path.expanduser(TIMER)):
        alert(f"The lookout found something old or private in the app's public repo. {finds[0]}")
    return cleansearch.say(finds)


def switch_on():
    look()
    timer = os.path.expanduser(TIMER)
    os.makedirs(os.path.dirname(timer), exist_ok=True)
    with open(timer, 'w'):
        pass
    return 0


def main(argv):
    return switch_on() if argv == ['on'] else look_and_tell()


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
