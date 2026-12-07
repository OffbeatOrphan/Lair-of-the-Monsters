"""The status board (#479, rebuilt by #501): a page on this laptop, open in a browser tab, that is a quest log for the
current Milestone: the main quest (the current objective, Also going on and Waits on you side by side, then the
milestone's paths and barriers), then one row of Side quests and When you have a minute, then Agent activity and Checks. A plain script keeps it up to
date: it reads herdr, the processes and the notes folder every 10 s and the tracker every two minutes, and right after
milestone.py ran (#656) (one GraphQL call,
and at most two small ones: the tickets under the Road's specs, board_quest._specs, and the tickets its pieces wait on that are on no path, board_quest._extra); the open tab swaps in new
contents in place, keeping its scroll. Its only AI use: when a feed fails for a cause it does not know, it starts one
Sonnet fixing agent (`kf-agent`, a herdr pane) at most once a problem a day, recorded in
~/.local/state/kf-statusboard/fixes.json (board_feeds.py).

    python3 -I tools/brain/statusboard.py serve [--port 8479] [--open]   # serve on http://127.0.0.1:8479/
    python3 -I tools/brain/statusboard.py once [--out FILE]              # gather once and write the page (default: print)
    python3 -I tools/brain/statusboard.py install                        # start it at login (a systemd user service)

The board has two halves, the gatherer (every feed into one snapshot, board_snapshot.py its written shape) and the
page builder (snapshot in, page out, no I/O), and one part per section and feed, each a module with its own tests:

    board_now.py         the lead session's now-file and the current objective       (#505)
    board_quest.py       the milestone, its paths and barriers, each step's words    (#506)
    board_quest_page.py  the main quest drawn: icons, barriers, the treasure chest   (#507)
    board_checks.py      the running check, the allowance, the quick and full cards  (#496, #508)
    board_agents.py      Agent activity                                              (#509)
    board_asks.py        the strip, Waits on you, Side quests, the stuck PRs, When you have a minute (#510)
    board_feeds.py       a feed that cannot be read, and fixing it                   (#511)
    board_who.py         who is on a ticket or PR, the one answer every part asks     (#620)
    board_words.py       shared words: times (12-hour, US Central), escaping, what to say

This file is the shell: the Gatherer runs each part's `gather` (through board_feeds.Keeper: a part that fails keeps its
last facts and its section says since when), the GraphQL call every two minutes made of each part's `graphql` fields, the page made of each
part's `section` and `CSS`, the in-place update and the server. Served on 127.0.0.1 only; the page holds tracker titles
and the notes' lines, never a key or a login.
"""
import argparse
import hashlib
import http.server
import json
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import apprepo  # noqa: E402
import board_agents  # noqa: E402
import board_asks  # noqa: E402
import board_checks  # noqa: E402
import board_now  # noqa: E402
import board_quest  # noqa: E402
import board_quest_page  # noqa: E402
import board_snapshot as bs  # noqa: E402
import board_feeds  # noqa: E402
import everydayuse  # noqa: E402
from board_words import clock, e, iso  # noqa: E402
from common import DEFAULT_TEST_DIR  # noqa: E402

from kf_state import NOTES, REPO_DIR, board_asked  # noqa: E402
RUNS = os.path.join(NOTES, 'brain-runs')
PORT = 8479
TRACKER_EVERY = 120  # seconds between gh calls (#501: GitHub every 2 minutes)
SETTLE = 20  # seconds GitHub's answer may lag behind a write: after milestone.py or sidequest.py ran, gh is asked until a call began this long after it
LOCAL_EVERY = 10  # seconds between reads of herdr, processes and notes (#501: every 10 seconds)
SERVICE = os.path.expanduser('~/.config/systemd/user/kf-statusboard.service')

# the parts the gatherer runs, in order (a later part may read what an earlier one put in the snapshot), and what each
# is called when it cannot be read
PARTS = (board_now, board_agents, board_quest, board_asks, board_checks)  # the quest reads the now-file and agents
FEED = {board_now: 'the now-file', board_quest: 'the milestone', board_agents: 'herdr', board_asks: 'the PRs',
          board_checks: 'the checks'}
FIX = {board_agents: 'read herdr again'}  # the board's own fix for a part, said on the page (else "read <it> again")


# ---------------------------------------------------------------------------------------------------------- gather

class GhError(Exception):
    pass


def gh(args, timeout=60, cwd=REPO_DIR):
    try:
        done = subprocess.run(['gh', *args], capture_output=True, text=True, timeout=timeout, cwd=cwd)
    except (OSError, subprocess.TimeoutExpired) as ex:
        raise GhError(str(ex)) from ex
    if done.returncode:
        raise GhError((done.stderr or done.stdout).strip()[:200] or f'gh exited {done.returncode}')
    return done.stdout


def repo_name(run_gh=gh):
    d = json.loads(run_gh(['repo', 'view', '--json', 'owner,name']))
    return f"{d['owner']['login']}/{d['name']}"


def app_name(repo):
    """The app's repo, which has the pull requests: `repo` itself while one repo holds both (apprepo.py)."""
    return repo_name(lambda args: gh(args, cwd=apprepo.APP)) if len(apprepo.REPOS) > 1 else repo


def tracker_query(repo, parts=PARTS, app=None):
    """The tracker's one GraphQL query: each part's top-level fields (`graphql(repo)`, each under its own alias)."""
    fields = ' '.join(f for p in parts if hasattr(p, 'graphql') for f in [p.graphql(repo, app) if p is board_asks else p.graphql(repo)] if f)
    return f'query{{ {fields} rateLimit{{cost remaining}} }}'


def read_tracker(repo, run_gh=gh, parts=PARTS, app=None):
    """The tracker's answer (its `data`), each part's fields under its alias, in one gh GraphQL call."""
    try:
        answer = json.loads(run_gh(['api', 'graphql', '-f', f'query={tracker_query(repo, parts, app)}']))
    except json.JSONDecodeError as ex:
        raise GhError(f'gh did not print JSON ({ex})') from ex
    if answer.get('errors') and not answer.get('data'):
        raise GhError('; '.join(x.get('message', '?') for x in answer['errors'])[:200])
    return board_asks.join_prs(answer['data'])


class Gatherer:
    """gather(): one snapshot (board_snapshot.py) of everything the board shows. gh is asked once every
    TRACKER_EVERY seconds, and right after milestone.py ran (SETTLE). Every read goes through `keep` (board_feeds.Keeper, #511): a feed that fails keeps its
    last good facts, is said with since when in the `feeds` fact, gets the board's own fix once, and an unknown
    cause a fixing agent (`start_agent`, its record in `fixes`; None: none). Each part's
    gather(ctx) reads this object: `tracker` (the last GraphQL answer, None before the first), `read_at` (when it
    was read), `clock`, `list_agents`,
    `list_worktrees` (the KaijuFlow repo's checkouts and their branches), `check_agent` (board_agents.Checker; None: no
    agent is called finished), `docker` (everydayuse.docker, reads only; None: Docker can't be read), `transcripts` (Claude Code's), `notes`, `runs`, `proc`, `test_dir`, `read` (a feed of its own,
    kept and said, board_checks) and `kept` (a dict a part may keep its own last facts in)."""

    def __init__(self, run_gh=gh, clock=time.time, list_agents=None, notes=NOTES, runs=RUNS, proc='/proc',
                 test_dir=DEFAULT_TEST_DIR, parts=PARTS, list_worktrees=None, fixes=None, start_agent=None, check_agent=None,
                 docker=None, transcripts=board_agents.TRANSCRIPTS):
        self.run_gh, self.clock, self.list_agents = run_gh, clock, list_agents or board_agents.herdr_agents
        self.name_app = app_name if run_gh is gh else lambda repo: repo  # a test's GitHub has one repo
        self.list_worktrees = list_worktrees or board_agents.worktrees
        self.check_agent, self.docker, self.transcripts = check_agent, docker, transcripts
        self.notes, self.runs, self.proc, self.test_dir, self.parts = notes, runs, proc, test_dir, parts
        self.repo, self.app, self.tracker, self.tried_at, self.read_at = None, None, None, None, None
        self.kept, self.last = {}, {}
        self.keep = board_feeds.Keeper(clock, state=fixes, start_agent=start_agent)

    def read(self, name, read):
        """For a part that reads more than one feed: read() through the Keeper under its own `name`, else the last
        it gave (None before the first). The part's section says it with board_feeds.said."""
        try:
            self.kept[name] = self.keep.read(name, read)
        except board_feeds.Unread:
            pass
        return self.kept.get(name)

    def _tracker(self):
        asked = board_asked(self.notes)
        if (self.tried_at is not None and self.clock() - self.tried_at < TRACKER_EVERY
                and (asked is None or asked > self.clock() or self.tried_at - asked >= SETTLE)):
            return
        self.tried_at = self.clock()

        def read():
            self.repo = self.repo or repo_name(self.run_gh)
            self.app = self.app or self.name_app(self.repo)
            return read_tracker(self.repo, self.run_gh, self.parts, self.app)

        def restart():  # the board's own GitHub reader, afresh: the repository asked again
            self.repo = self.app = None
        try:
            self.tracker = self.keep.read('GitHub', read, restart, fix='restarted its GitHub reader', plain=(GhError,))
            self.read_at = self.tried_at
        except board_feeds.Unread:
            pass  # the last answer stays

    def __call__(self):
        self._tracker()
        snap = bs.empty(iso(self.clock()), self.repo or '')
        errors = []
        for part in self.parts:
            name = FEED.get(part, part.__name__)
            try:
                got = self.keep.read(name, lambda: part.gather(self), fix=FIX.get(part))
                self.last[part] = (got, self.clock())
            except board_feeds.Unread:
                got = self.last.get(part, ({}, None))[0]
            errors += got.get('errors', [])
            snap.update({k: v for k, v in got.items() if k != 'errors'})
        snap['errors'], snap['feeds'] = errors, self.keep.fact()
        return snap


def service_gatherer(wait=False):
    """The Gatherer the service runs: fixing agents started through kf-agent, recorded in the board's own state, and
    agents judged by kf-wait-agent (`wait`: for a page drawn once)."""
    return Gatherer(fixes=board_feeds.FIXES, start_agent=board_feeds.kf_agent, check_agent=board_agents.Checker(wait=wait),
                    docker=everydayuse.docker)


# ---------------------------------------------------------------------------------------------------------- the page

# the one palette: the prototype's (page.html's :root), light only; no orange, no yellow, no purple; gold for what is
# done, the coin, the chest and the ribbon (#501, #512); --magenta is the prototype's --you, the older parts' name
PALETTE = {'bg': '#ffffff', 'ink': '#0f1419', 'muted': '#56606b', 'rule': '#d5dbe1', 'panel': '#f4f7f9',
           'gold': '#8a5a00', 'gold-bg': '#fbf1dc', 'green': '#1b7a3a', 'green-bg': '#e6f5ea', 'blue': '#1d4ed8',
           'blue-bg': '#e8eeff', 'you': '#b0168f', 'you-bg': '#fde6f5', 'red': '#c01f3e', 'red-bg': '#fde8ee',
           'held': '#7d8792', 'held-bg': '#eef1f4', 'magenta': '#b0168f', 'magenta-bg': '#fde6f5',
           'slate': '#2f3b4a',  # held back's skull (#512, item 11)
           'gold-deep': '#6b4500', 'gold-mid': '#d9a21b', 'gold-light': '#fbe7a1'}
# the gold and brown hues (orange-yellow hue): the done gold, the coin, the chest, the ribbon, the treasure map's paper
GOLDS = {'8a5a00', '6b4500', 'd9a21b', 'fbe7a1', 'fbf1dc', 'fff3b0', 'e8b923', '9c6b00', '7a5200', 'fff6c8', 'd9a62a',
         'fffaf0', '4a2c0f', '8b5a2b', 'a0692f', 'f6ecd2', '8a6a3a', 'd9c49a'}

# page.html's page styles, as they are (its top bar and switcher left out: the owner cut them, grill round 12)
CSS = (':root{color-scheme:light;' + ''.join(f'--{k}:{v};' for k, v in PALETTE.items()) + '}' + '''
*{box-sizing:border-box;min-width:0}html,body{margin:0;overflow-x:clip}
body{background:var(--bg);color:var(--ink);font:18px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
a{color:inherit;text-decoration:underline;text-decoration-color:var(--rule);text-decoration-thickness:2px;text-underline-offset:4px}
a:hover{text-decoration-color:var(--ink)}
code{font:14px ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;overflow-wrap:anywhere}
.wrap{max-width:1120px;margin:0 auto;padding:0 max(3vw,16px)}
.muted,.quiet{color:var(--muted)}
.kicker{font-size:14px;font-weight:800;letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}
h2{font-size:clamp(24px,3vw,30px);line-height:1.15;letter-spacing:-.01em;margin:0 0 12px}
section{margin-block:44px}
.log{display:grid;grid-template-columns:1fr;gap:28px;margin-top:28px;align-items:start}.log>section{margin:0}
#tip{position:fixed;z-index:30;max-width:360px;background:var(--ink);color:var(--bg);border-radius:10px;padding:12px 14px;
font-size:17px;line-height:1.45;box-shadow:0 8px 30px rgb(0 0 0 / .18);pointer-events:none;display:none}
#tip b{font-size:16px}#tip div+div{margin-top:6px}#tip code{color:var(--ink);background:var(--panel);border-radius:4px;padding:0 4px}
table{border-collapse:collapse;width:100%;font-size:17px}
th,td{text-align:left;padding:8px 14px 8px 0;border-bottom:1px solid var(--rule);vertical-align:top}
th{font-size:14px;color:var(--muted)}td.n{font-variant-numeric:tabular-nums}
.facts{font-size:14px;color:var(--muted);margin-top:30px}
''')
PART_CSS = ''.join(p.CSS for p in (board_quest_page, board_now, board_asks, board_agents, board_checks, board_feeds)) + '''
@media (max-width:600px){td,th{padding-right:8px}table.agents td:nth-child(2){overflow-wrap:anywhere}table.agents td:first-child,.after .nw{white-space:normal}}
'''  # a phone's width: no table is cut off (#649)

# the gradients the icons and barriers fill with (page.html's defs), once on the page, outside the swapped contents
DEFS = ('<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>'
        '<linearGradient id="steel" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#d6dbe2"/>'
        '<stop offset=".5" stop-color="#8b939e"/><stop offset="1" stop-color="#4b525c"/></linearGradient>'
        '<linearGradient id="iron" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#6f7c8c"/>'
        '<stop offset=".55" stop-color="#3a4554"/><stop offset="1" stop-color="#222a33"/></linearGradient>'
        '<linearGradient id="goldm" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff3b0"/>'
        '<stop offset=".5" stop-color="#e8b923"/><stop offset="1" stop-color="#9c6b00"/></linearGradient>'
        '<radialGradient id="coin" cx="35%" cy="30%" r="75%"><stop offset="0" stop-color="#fff3b0"/>'
        '<stop offset=".45" stop-color="#e8b923"/><stop offset="1" stop-color="#9c6b00"/></radialGradient></defs></svg>')

# the page asks for news every 10 s and, when the facts changed, swaps the board's contents in place, keeping the
# scroll (#501, story 24) and each spec's fold as the owner clicked it (#656); window.kfNews is the hook the tests call. Nothing animates (#512, item 12)
SCRIPT = '''<script>
let stamp=%s;
window.kfNews=async function(){try{const r=await fetch('/stamp',{cache:'no-store'});const s=await r.json();
if(s.stamp===stamp)return false;const b=await fetch('/board',{cache:'no-store'});if(!b.ok)return false;const t=await b.text();
const x=window.scrollX,y=window.scrollY;document.getElementById('board').innerHTML=t;refold();window.scrollTo(x,y);stamp=s.stamp;tick();
return true}catch(e){return false}};
setInterval(window.kfNews,10000);
const folds={};
addEventListener('click',ev=>{const s=ev.target.closest('details.mini>summary');if(s)folds[s.parentElement.dataset.fold]=!s.parentElement.open});
function refold(){document.querySelectorAll('details.mini').forEach(d=>{if(d.dataset.fold in folds)d.open=folds[d.dataset.fold]})}
function dur(s){const p=n=>String(n).padStart(2,'0');return s<60?s+' s':s<3600?Math.floor(s/60)+' min '+p(s%%60)+' s':
Math.floor(s/3600)+' h '+p(Math.floor(s%%3600/60))+' min'}
function tick(){document.querySelectorAll('[data-since]').forEach(e=>{const t=Date.parse(e.dataset.since);
if(!isNaN(t))e.textContent=dur(Math.max(0,Math.floor((Date.now()-t)/1000)))});
document.querySelectorAll('[data-until]').forEach(e=>{const t=Date.parse(e.dataset.until);
if(!isNaN(t))e.textContent=dur(Math.max(0,Math.floor((t-Date.now())/1000)))})}
setInterval(tick,1000);
</script>'''

# the tooltip by the pointer (page.js's #tip): a step's hidden .tip shown in #tip, small, beside the pointer (or by the
# step focused from the keyboard), never across the steps (#512, item 5)
TIP_SCRIPT = '''<script>
const T=document.getElementById('tip');
function show(el){const s=el&&el.querySelector(':scope>.tip');if(!s){T.style.display='none';return false}
T.innerHTML=s.innerHTML;T.style.display='block';return true}
function place(x,y){const w=T.offsetWidth,h=T.offsetHeight;let a=x+16,b=y+16;if(a+w>innerWidth-8)a=x-w-16;
if(b+h>innerHeight-8)b=y-h-16;T.style.left=Math.max(8,a)+'px';T.style.top=Math.max(8,b)+'px'}
addEventListener('mouseover',ev=>show(ev.target.closest('.step,.reward')));
addEventListener('mousemove',ev=>{if(T.style.display==='block')place(ev.clientX,ev.clientY)});
addEventListener('focusin',ev=>{const el=ev.target.closest('summary')?null:ev.target.closest('.step,.reward');if(show(el)){const r=el.getBoundingClientRect();place(r.left+30,r.top+20)}});
addEventListener('focusout',()=>{T.style.display='none'});
</script>'''


def board_html(snap):
    """The board's contents (what the page swaps in): the strip, any feed not read, the main quest and the row under
    it, Agent activity, Checks, the facts' time (the prototype's page.js `render`); each section says its feeds not
    read, with since when (#511)."""
    said = board_feeds.said
    return (board_asks.strip_html(snap) + '<main class="wrap">' + board_feeds.errors_html(snap)
            + '<div class="log">' + said(snap, ('GitHub', 'the now-file', 'the milestone'), board_quest_page.section(snap, board_asks.waits_html(snap)))
            + said(snap, ('GitHub', 'the PRs'), board_asks.section(snap)) + '</div>'
            + said(snap, ('herdr',), board_agents.section(snap)) + said(snap, ('the checks', *board_checks.FEEDS), board_checks.section(snap))
            + f'<p class="facts">Facts as of {e(clock(snap["taken"]))}: GitHub every 2 minutes; sessions, agents and checks '
            'every 10 s. Drawn by tools/brain/statusboard.py, a plain script. Its only AI use: one Sonnet fixing agent at '
            'most once a problem a day, when a feed fails for a cause it does not know. Served on this laptop only.'
            '</p></main>')


def page(snap, stamp=''):
    """The whole page from one snapshot: one HTML document, no outside files; no I/O."""
    return ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1"><title>KaijuFlow status board</title>'
            f'<style>{CSS}{PART_CSS}</style></head><body>{DEFS}<div id="board">{board_html(snap)}</div><div id="tip"></div>'
            + SCRIPT % json.dumps(stamp) + TIP_SCRIPT + '</body></html>')


# ---------------------------------------------------------------------------------------------------------- serving

class LivePage:
    """The latest page, its contents alone (for the in-place swap) and its stamp (a hash of the facts, the time left
    out), redrawn by refresh()."""

    def __init__(self, gather):
        self.gather, self.lock = gather, threading.Lock()
        self.html, self.board, self.stamp, self.taken = '', '', '', ''

    def refresh(self):
        snap = self.gather()
        facts = json.dumps({k: v for k, v in snap.items() if k != 'taken'}, sort_keys=True, default=str)
        stamp = hashlib.sha1(facts.encode()).hexdigest()[:16]
        doc, contents = page(snap, stamp), board_html(snap)
        with self.lock:
            self.html, self.board, self.stamp, self.taken = doc, contents, stamp, clock(snap['taken'])

    def loop(self, every=LOCAL_EVERY):
        while True:
            time.sleep(every)
            try:
                self.refresh()
            except Exception as ex:  # a bad minute must not stop the board; the next refresh tries again
                print(f'statusboard: refresh failed: {ex!r}', file=sys.stderr)


def make_server(live, port=PORT):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            host = (self.headers.get('Host') or '').rsplit(':', 1)[0]
            if host not in ('127.0.0.1', 'localhost'):  # another site's page reaching it through a renamed address
                self.send_error(403)
                return
            with live.lock:
                if self.path in ('/', '/index.html'):
                    body, kind = live.html.encode(), 'text/html; charset=utf-8'
                elif self.path == '/board':
                    body, kind = live.board.encode(), 'text/html; charset=utf-8'
                elif self.path == '/stamp':
                    body, kind = json.dumps({'stamp': live.stamp, 'taken': live.taken}).encode(), 'application/json'
                else:
                    self.send_error(404)
                    return
            self.send_response(200)
            self.send_header('Content-Type', kind)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass
    return http.server.ThreadingHTTPServer(('127.0.0.1', port), Handler)


UNIT = '''[Unit]
Description=KaijuFlow status board (#479), http://127.0.0.1:{port}/

[Service]
ExecStart={python} -I {script} serve --port {port}
WorkingDirectory={repo}
Environment=PATH={path}
Restart=on-failure
RestartSec=30

[Install]
WantedBy=default.target
'''


def install(port):
    """Write and start a systemd user service that serves the board from this checkout at login."""
    os.makedirs(os.path.dirname(SERVICE), exist_ok=True)
    with open(SERVICE, 'w') as f:
        f.write(UNIT.format(port=port, python=sys.executable, script=os.path.abspath(__file__), repo=REPO_DIR,
                            path=os.environ.get('PATH', '/usr/bin:/bin')))
    for args in (['daemon-reload'], ['enable', '--now', 'kf-statusboard.service'], ['restart', 'kf-statusboard.service']):
        subprocess.run(['systemctl', '--user', *args], check=True)
    print(f'statusboard: installed {SERVICE}; serving http://127.0.0.1:{port}/ from {REPO_DIR}')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('serve', help='serve the board on 127.0.0.1 and keep it up to date')
    s.add_argument('--port', type=int, default=PORT)
    s.add_argument('--open', action='store_true', help='open it in the browser too')
    o = sub.add_parser('once', help='gather once and write the page')
    o.add_argument('--out', help='file to write (default: print it)')
    i = sub.add_parser('install', help='start it at login (systemd user service)')
    i.add_argument('--port', type=int, default=PORT)
    a = ap.parse_args(argv)
    if a.cmd == 'install':
        install(a.port)
        return 0
    live = LivePage(service_gatherer(wait=a.cmd == 'once'))
    live.refresh()
    if a.cmd == 'once':
        if a.out:
            with open(a.out, 'w') as f:
                f.write(live.html)
        else:
            sys.stdout.write(live.html)
        return 0
    try:
        server = make_server(live, a.port)
    except OSError as e:
        print(f'statusboard: cannot listen on 127.0.0.1:{a.port} ({e}); is it already running? '
              f'(systemctl --user status kf-statusboard)', file=sys.stderr)
        return 1
    threading.Thread(target=live.loop, daemon=True).start()
    url = f'http://127.0.0.1:{a.port}/'
    print(f'statusboard: serving {url}', flush=True)
    if a.open:
        subprocess.Popen(['xdg-open', url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    server.serve_forever()


if __name__ == '__main__':
    sys.exit(main())
