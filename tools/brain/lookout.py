"""The lookout (#755): looks, as a stranger without a login, at everything public in the app's repo, and alerts the owner when the
clean test (cleansearch.py) finds anything old or private there.

    python3 -I tools/brain/lookout.py          look now
    python3 -I tools/brain/lookout.py on       look, then switch on the timer that runs `lookout.py due` every 15 minutes. Only when the repo is public
    python3 -I tools/brain/lookout.py due      look when something was pushed since the last whole look, or that is a day old
    python3 -I tools/brain/lookout.py off      switch the timer off

Exit 0: all of it was looked at, and nothing was found. 1: finds; the owner is alerted (notify-send), about the same finds once a day.
2: cannot tell: GitHub did not answer, or there is no public repo. That is never "nothing found". It is tried again at the next
`due`, and the owner is alerted when a day has gone by without a whole look. Until it is switched on it never alerts.
Started from an old or changed folder (freshfolder.py) it says so and looks all the same.

It looks at every branch, tag and pull request with all their commits and files; the texts and comments of the repo, its pull
requests, tickets, commits and Releases; its labels and milestones; the Releases' files; and the account's own page and gists with
their files. Another public repo of the account is a find: it cannot read them all, and anything old there leads to the app (#761).
Each published Version above 0.8.0 is held against the receipt of its last search on this computer (lastsearch.py, #1283): title, notes,
files and the image its Version file names. No receipt, or any difference, is a find that says what differs.
It does not look at the image itself (searched before a Version is published), the logs of GitHub's tests, or a commit no branch holds any
more. A wiki, discussions, projects or a website it cannot read: that one is on is a find.

Known, told as such, and no find (#1279): the public working repos (`OffbeatOrphan/Lair-of-the-Monsters` and `OffbeatOrphan/Orochi-Player-Dev`),
by their full names, and the committer's address of GitHub's own test merge of a pull request, by its exact form (`test_merges`). Here alone,
never at door 1 or in the clean copy's search.
"""
import fcntl
import hashlib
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
sys.path[:0] = [HERE, os.path.join(os.path.dirname(os.path.dirname(HERE)), 'release')]  # python3 -I leaves them off
import cleansearch  # noqa: E402
import freshfolder  # noqa: E402
import lastsearch  # noqa: E402
import versionfile  # noqa: E402

REPO = versionfile.REPO
LAIR = 'OffbeatOrphan/Lair-of-the-Monsters'  # public on purpose (#1279)
KNOWN_PUBLIC = (LAIR, 'OffbeatOrphan/Orochi-Player-Dev')  # public working repos on purpose, by full name only
API = 'https://api.github.com'
GIT = f'https://github.com/{REPO}.git'
COMMAND = f'{freshfolder.FOLDER}/tools/brain/lookout.py'  # the timer's: the main folder's, wherever `on` was typed
FOLDER = HERE  # the folder that is held against GitHub's main; tests name a stand-in
ALERT = 'notify-send'
STATE = '~/.local/share/kf-run/lookout.json'
UNITS = '~/.config/systemd/user'
DAY = 24 * 3600
SEARCHED_FROM = (0, 8, 0)  # each published Version above it has a receipt of its last search (#1283)
FEW = 4  # tries, an hour of them: a laptop that just woke up has no wifi yet
CUT_OFF = 'the look was cut off before its end'

# 15 minutes: a look asks GitHub about a dozen things, and without a login it answers 60 an hour
TIMER = '''[Unit]
Description=Run lookout every 15 minutes

[Timer]
OnBootSec=5min
OnUnitActiveSec=15min

[Install]
WantedBy=timers.target
'''
SERVICE = '''[Unit]
Description=lookout: look for anything old or private in the app's public repo after a push and once a day (#755)

[Service]
Type=oneshot
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=/usr/bin/python3 -I {command} due
Nice=19
TimeoutStartSec=30min
MemoryMax=4G
MemorySwapMax=0
KillMode=process
'''


class CannotTell(Exception):
    """Why, in one sentence."""


class Known(str):
    """Something accepted: told in one line, and no find."""


class NoRepo(CannotTell):
    """GitHub answers a stranger 404 for a private repo too."""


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
        if e.code == 404 and address == f'{API}/repos/{REPO}':
            raise NoRepo(f'There is no public repo {REPO} on GitHub') from None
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


def test_merges(folder):
    """{commit: its pull request's number} of GitHub's own test merges (#1279): where GitHub alone writes (refs/pull/<number>/merge),
    made by the public stand-in, committed by GitHub, with exactly two parents, the first on the public main, the second a pull
    request's newest commit. Only GitHub's address as their committer is no find: their text and files are searched as any other's."""
    refs = {name: sha for sha, kind, name in (line.split(' ', 2) for line in cleansearch.git(
        folder, 'for-each-ref', '--format=%(objectname) %(objecttype) %(refname)').decode('utf-8', 'replace').splitlines()) if kind == 'commit'}
    heads = {sha for name, sha in refs.items() if re.fullmatch(r'refs/pull/\d+/head', name)}
    form = re.compile(rb'tree [0-9a-f]+\nparent ([0-9a-f]+)\nparent ([0-9a-f]+)\nauthor %s <%s> \d+ [+-]\d{4}%s\d+ [+-]\d{4}\n'
                      % (*(re.escape(w.encode()) for w in cleansearch.STAND_IN), re.escape(cleansearch.GITHUB)))
    out = {}
    for name, sha in refs.items():
        pull = re.fullmatch(r'refs/pull/(\d+)/merge', name)
        made = pull and form.match(cleansearch.git(folder, 'cat-file', 'commit', sha))
        if not made or 'refs/heads/main' not in refs:
            continue
        first, second = (p.decode() for p in made.groups())
        if second in heads and cleansearch.git(folder, 'rev-list', '--max-count=1', first, '^refs/heads/main', '--') == b'':
            out[sha] = pull[1]
    return out


def code(tmp):
    folder = os.path.join(tmp, 'code.git')
    git('clone', '-q', '--mirror', GIT, folder)
    try:
        merges = test_merges(folder)
    except cleansearch.CannotRun:
        merges = {}  # nothing is accepted then, and it is searched all the same
    yield from (Known(f"GitHub's own test merge of pull request #{pull} ({sha[:10]})") for sha, pull in merges.items())
    yield cleansearch.Repo(folder, test_merges=tuple(merges))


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
    for label in ask(f'/repos/{REPO}/labels', list):
        yield from texts(f"the label {label.get('name')}", label)
    for milestone in ask(f'/repos/{REPO}/milestones', list):
        yield from texts(f"the milestone {milestone.get('number')}", milestone)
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
        contents = {}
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
            contents[file['name']] = (file.get('label'), data)
        yield from unlike_searched(release, contents)


def unlike_searched(release, contents):
    """A find when a published Version above SEARCHED_FROM is not what was searched last, by the receipt of that search
    (lastsearch.py), or has none. `contents`: {file name: (its label, its bytes)}, as a stranger gets them."""
    tag = release['tag_name']
    number = versionfile.number_of_tag(tag)
    if not number or tuple(map(int, number.group(1).split('.'))) <= SEARCHED_FROM:
        return
    number = number.group(0)
    try:
        image = versionfile.fingerprint_of(json.loads(contents[versionfile.FILE][1])['codename_kaiju'])
    except (KeyError, TypeError, ValueError):
        image = None  # no Version file, or none that names an image: that differs from any receipt
    differs = lastsearch.differences(number, lastsearch.describe(number, release.get('name'), release.get('body'), {
        name: (label, versionfile.fingerprint(data)) for name, (label, data) in contents.items()}, image))
    again = f"If that is as it should be, the owner makes the last search again: ck-owner {freshfolder.owners_line('signversion.py')} search {number}"
    if differs is None:
        yield f'the Release {tag}: there is no receipt of its last search on this computer, so nobody knows whether this is what was searched. {again}'
    elif differs:
        yield f"the Release {tag} is not what was searched last: {'; '.join(differs)}. {again}"


def account(tmp):
    """The account's other public repos, a find each but the Lair as it cannot read them, and its gists with their files (#761)."""
    owner = REPO.split('/')[0]
    for repo in ask(f'/users/{owner}/repos', list):
        if repo['full_name'] in KNOWN_PUBLIC:
            yield Known(f"{repo['full_name']}, public on purpose")
        elif repo['full_name'].lower() != REPO.lower():
            yield f"{repo['full_name']}: another public repo of the account. The lookout does not read it, and anything old there leads to the app"
    top = os.path.join(tmp, 'gists')
    for gist in ask(f'/users/{owner}/gists', list):
        yield from texts(f"the gist {gist['id']}", gist)
        for file in gist['files'].values():
            data, _ = fetch(file['raw_url'])
            if 'size' in file and len(data) != file['size']:
                raise CannotTell(f"GitHub gave only a part of {file['filename']} of the gist {gist['id']}")
            folder = os.path.join(top, f"gist {gist['id']}")
            if not os.path.isdir(top):
                yield cleansearch.Files(top)  # searched later, with all that is in it by then
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, file['filename'].replace('/', '_')), 'xb') as f:
                f.write(data)


def look():
    """(every find in what is public, what is known and accepted there, why a part of it could not be read). What could be read is
    searched either way."""
    things, finds, known, why = [], [], [], []
    with tempfile.TemporaryDirectory(prefix='kf-lookout-') as tmp:
        for part in (code, pages, releases, account):
            try:
                for thing in part(tmp):
                    (known if isinstance(thing, Known) else finds if isinstance(thing, str) else things).append(thing)
            except NoRepo as e:
                why = [str(e)]
                break
            except CannotTell as e:
                why.append(str(e))
            except (OSError, LookupError, TypeError, AttributeError) as e:  # an answer unlike GitHub's
                why.append(f"the {part.__name__} could not be read ({type(e).__name__})")
        return finds + (cleansearch.search(*things) if things else []), known, why


# --------------------------------------------------------------------------- what is known, and telling the owner

def load():
    try:
        with open(os.path.expanduser(STATE), encoding='utf-8') as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = None
    return state if isinstance(state, dict) else {}


def save(state):
    path = os.path.expanduser(STATE)
    with open(path + '.new', 'w', encoding='utf-8') as f:
        json.dump(state, f)
    os.replace(path + '.new', path)


def unit(name):
    return os.path.expanduser(f'{UNITS}/lookout.{name}')


def is_on():
    return os.path.exists(unit('timer'))


def alert(text):
    try:
        subprocess.run([os.path.expanduser(ALERT), 'Codename: Kaiju', text], timeout=30, check=True, stdout=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        raise CannotTell(f'The alert did not go out ({type(e).__name__})') from None


def tell_finds(state, finds):
    """Alerts the owner, about the same finds once a day."""
    if finds and is_on() and (state.get('told') != finds or time.time() - state.get('told_at', 0) >= DAY):
        more = f', and {len(finds) - 1} more' if len(finds) > 1 else ''
        alert(f"The lookout found something in the app's public repo: {finds[0][:200]}{more}. Ask the AI to run the public-repo check to see all of it.")
        state.update(told=finds, told_at=time.time())


def tell_overdue(state):
    """Alerts the owner, once a day, when there was no whole look for a day."""
    now = time.time()
    if is_on() and state['tries'] >= FEW and now - state.get('looked', 0) >= DAY and now - state.get('overdue_told', 0) >= DAY:
        alert(f"The lookout could not look at all of the app's public repo for more than a day, so nobody knows whether it is clean. {state['why'][:200]}")
        state['overdue_told'] = now


def say_known(known):
    for what in known:
        print(f'Known: {what}. That is no find.')


def refs():
    """What every branch, tag and pull request points at now, as one short text; None when GitHub did not answer."""
    try:
        return hashlib.sha256(git('ls-remote', GIT).encode()).hexdigest()
    except CannotTell:
        return None


def kept(longest):
    """The finds of the last look, [] when it was clean; None when that answer does not count: not whole, a later try that broke off,
    older than `longest` seconds, or something was pushed since, or it was made from an old or
    changed folder, whose word lists may be old. The owner's `ship` (release.py, #1286) goes by it."""
    state, now_there = load(), refs()
    looked, finds = state.get('looked'), state.get('finds')
    of_now = now_there and state.get('refs') == now_there and isinstance(looked, (int, float)) and 0 <= time.time() - looked <= longest
    return finds if of_now and state.get('right_folder') is True and state.get('tries') == 0 and isinstance(finds, list) else None


def look_and_tell(only_due=False, right_folder=False):
    """The exit code; everything is said on the way."""
    state, now_there = load(), refs()  # asked before the look: a push during it is seen by the next one
    if only_due and now_there and state.get('refs') == now_there and time.time() - state.get('looked', 0) < DAY:
        print(f"No push since the last look ({time.strftime('%Y-%m-%d %H:%M', time.localtime(state['looked']))}), which found this:")
        say_known(state.get('known', []))
        return cleansearch.say(state['finds'])
    state.setdefault('tries', 0)
    if state['tries'] and state['why'] == CUT_OFF:
        tell_overdue(state)
    state.update(tries=state['tries'] + 1, why=CUT_OFF)
    save(state)
    finds, known, why = look()
    state['why'] = '; '.join(why)
    say_known(known)
    if finds or not why:
        cleansearch.say(finds)
    if why:
        print(f"Cannot tell{' about the rest' if finds else ''}: {state['why']}. That is no clean answer.")
    if not is_on():
        print('The lookout is not switched on: it raises no alert and does not look by itself (python3 -I tools/brain/lookout.py on).')
    try:
        tell_finds(state, finds)
        if why:
            tell_overdue(state)
        else:
            state.update(refs=now_there, looked=time.time(), finds=finds, known=known, tries=0, right_folder=right_folder)
    finally:
        save(state)
    return 1 if finds else 2 if why else 0


# --------------------------------------------------------------------------- the switch

def systemctl(*args):
    try:
        subprocess.run(['systemctl', '--user', *args], check=True)
    except (OSError, subprocess.SubprocessError):
        raise CannotTell(f"systemctl --user {' '.join(args)} failed") from None


def remove_units():
    for name in ('timer', 'service'):
        if os.path.exists(unit(name)):
            os.remove(unit(name))


def switch_on(right_folder=False):
    cmd = os.path.expanduser(COMMAND)
    if not os.path.exists(cmd):
        raise CannotTell(f'Not switched on: {COMMAND} is not there')
    was_on = is_on()
    code = look_and_tell(right_folder=right_folder)
    if load()['tries']:
        print('Not switched on: the first look must be a whole one.' if not was_on else 'It was switched on already, and stays so.')
        return 2
    os.makedirs(os.path.dirname(unit('timer')), exist_ok=True)
    for name, text in (('service', SERVICE.format(command=cmd)), ('timer', TIMER)):
        with open(unit(name), 'w') as f:
            f.write(text)
    try:
        systemctl('daemon-reload')
        systemctl('enable', '--now', 'lookout.timer')
    except CannotTell as e:
        remove_units()
        raise CannotTell(f'Not switched on: {e}') from None
    print('The lookout is switched on: it looks within 15 minutes of a push, and once a day.')
    state = load()
    try:
        tell_finds(state, state['finds'])
    finally:
        save(state)
    return code


def switch_off():
    if is_on():
        systemctl('disable', '--now', 'lookout.timer')
        remove_units()
        systemctl('daemon-reload')
    print('The lookout is switched off.')
    return 0


def main(argv):
    why = None
    do = {(): lambda: look_and_tell(right_folder=not why), ('due',): lambda: look_and_tell(only_due=True, right_folder=not why), ('on',): lambda: switch_on(not why), ('off',): switch_off}.get(tuple(argv))
    if not do:
        print(__doc__)
        return 2
    if do is not switch_off and (why := freshfolder.refusal(FOLDER)):  # only said: an alarm must not go silent
        print(f'Warning, the look goes on all the same: {why}')
    os.makedirs(os.path.dirname(os.path.expanduser(STATE)), exist_ok=True)
    with open(os.path.expanduser(STATE) + '.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            return do()
        except CannotTell as e:
            print(f'{e}.')
        except OSError as e:
            print(f'Cannot tell: {e}.')
        return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
