"""The lead's SessionStart hook: one short page saying where KaijuFlow stands, handed to the session at its start (#663).

It replaced the `/kf` skill (owner, 2026-12-06: "i want to get rid of /kf now"), whose steps cost a session about 14k
tokens. Under LIMIT characters: the Milestone (GitHub) and the index's Goal; each open lead's "Next command" line with its
file; what waits on the owner (live sessions' `kf-now`, the other "Next command" lines, `owner-todo.md`); how far the
checkout is behind origin/main. What a session does with it: docs/agents/resume.md.

Registered in the main checkout's .claude/settings.local.json only, like ctx_nudge.py, and for the same sessions: the cwd
is exactly ~/code/KaijuFlow and `kf-agent` did not start it (KF_AGENT). Only a start or a /clear gets the page: a session
resumed or compacted has had it. It changes no file of the checkout or the notes (`git fetch` only moves origin/main).
GitHub, git and herdr are asked side by side and each gets a few seconds; one that does not answer is said on the page
(offline), and any error prints nothing: a start is never held up or failed.

    echo '{"cwd": "'$HOME'/code/KaijuFlow", "source": "startup"}' | env -u KF_AGENT python3 -I tools/brain/session_page.py
"""
import concurrent.futures
import json
import os
import re
import signal
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import board_now  # noqa: E402
import ctx_nudge  # noqa: E402
import kf_state  # noqa: E402

LIMIT = 2900
NETWORK, LOCAL = 4, 1.5  # seconds a command gets; with the registered timeout of 10 s the page always gets out
MILESTONE = ['gh', 'api', 'repos/{owner}/{repo}/issues?labels=milestone:current&state=open&per_page=100']
HEAD = ('Where KaijuFlow stands, for this lead session (docs/agents/resume.md says what to do with it). Read only the lead '
        'file of your own task. Start nothing from this page without the owner or a plan that gives the go.')
LEAD_FILE = re.compile(r'leads/[\w.-]+\.md')
# how long one line may be: (one of the index's, one of owner-todo.md's), the first pair that fits
WIDTHS = ((500, 300), (500, 160), (500, 90), (300, 90), (180, 90), (120, 60))


def run(args, cwd, seconds):
    """stdout of a command, or None when it fails or takes too long. Its whole process group is ended then: git's own
    helper would hold the pipe open."""
    try:
        p = subprocess.Popen(args, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                             start_new_session=True, env={**os.environ, 'GIT_TERMINAL_PROMPT': '0', 'GIT_OPTIONAL_LOCKS': '0'})
    except OSError:
        return None
    for sig in (signal.SIGTERM, signal.SIGKILL):  # TERM first: git takes its lock files away
        try:
            out = p.communicate(timeout=seconds)[0]
            return out if p.returncode == 0 else None
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, sig)
            seconds = 0.5
    return None


def read(path):
    try:
        with open(path, encoding='utf-8') as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def section(text, name):
    """The body of the `## ` section whose heading starts with `name`."""
    m = re.search(rf'^## {re.escape(name)}[^\n]*\n(.*?)(?=^## |\Z)', text, re.M | re.S)
    return m.group(1).strip() if m else ''


def plain(text):
    return ' '.join(text.replace('**', '').split())


def clip(text, width):
    """`text` in at most about `width` characters; a lead's file stays on its line."""
    if len(text) <= width:
        return text
    files = LEAD_FILE.findall(text)
    return text[:width].rsplit(' ', 1)[0] + ' …' + (f' `{files[-1]}`' if files else '')


def todo(text):
    """The open items of owner-todo.md: its lines that start in bold, numbered or not (a settled one is in italics)."""
    return [plain(m.group(1)) for m in re.finditer(r'^(?:\d+\. )?(\*\*.+)$', text, re.M)]


def milestone(answer):
    try:
        maps = json.loads(answer)
        first = min(maps, key=lambda m: m['number'], default=None)  # as frontier.py and the board take it
        return f"#{first['number']} {first['title']}" if first else 'none is set (only the owner sets one)'
    except (TypeError, ValueError, KeyError):
        return 'GitHub did not answer (offline?)'


def sessions_waiting(answer):
    """What the live sessions say waits on the owner (`kf-now`); herdr's silence is said."""
    try:
        live = board_now.live_sessions(json.loads(answer))
    except (TypeError, ValueError, AttributeError):
        return ['(herdr did not answer: which sessions wait is not known)']
    leads = board_now.read_leads(kf_state.NOTES, live)[0]
    return [plain(f"{n['session']}: " + (f"paused by the owner: {n['paused']}" if n['paused'] else f"{n['doing']}. {n['how'] or ''}"))
            for n in leads if n['paused'] or n['waits_on'] == 'owner']


def checkout(repo, fetched):
    with concurrent.futures.ThreadPoolExecutor() as pool:
        status, branch, behind = pool.map(lambda args: run(['git', *args], repo, LOCAL), (
            ['status', '--porcelain', '--untracked-files=no'], ['branch', '--show-current'], ['rev-list', '--count', 'HEAD..origin/main']))
    if None in (status, branch, behind):
        return 'git could not say'
    n, changed = int(behind), len(status.splitlines())
    return (f"on {branch.strip() or 'no branch'}, " + (f"{n} commit{'s' * (n != 1)} behind origin/main" if n else 'up to date with origin/main')
            + (f", {changed} uncommitted file{'s' * (changed != 1)}" if changed else '')
            + ('' if fetched else ' (as of the last fetch: origin did not answer)'))


def fit(milestone_says, goal, checkout_says, leads, waits, todos):
    """The page, its lines cut until it is under LIMIT; then the last of owner-todo.md are counted, not listed."""
    def page(wide, narrow, shown):
        listed = [clip(x, wide) for x in waits] + [clip(x, narrow) for x in todos[:shown]]
        more = len(todos) - shown
        return '\n'.join([
            HEAD, '', f'Milestone: {clip(milestone_says, 120)}', f'Goal: {clip(goal, 160)}', f'Checkout: {checkout_says}', '',
            "Open leads, each with its Next command (the handoff note's index):", *[f'- {clip(x, wide)}' for x in leads or ['none']], '',
            'Waits on the owner (remind them in your first report):', *[f'- {x}' for x in listed or ['nothing written down']],
            *([f'- {more} more in ~/kaijuflow-notes/owner-todo.md'] if more else [])])
    for widths in WIDTHS:
        text = page(*widths, len(todos))
        if len(text) <= LIMIT:
            return text
    for shown in range(len(todos) - 1, -1, -1):
        text = page(*WIDTHS[-1], shown)
        if len(text) <= LIMIT:
            return text
    return text[:LIMIT] + ' … (cut: prune the note)'


def build(repo):
    with concurrent.futures.ThreadPoolExecutor() as pool:
        gh, herdr, fetched = (pool.submit(run, args, repo, NETWORK) for args in (
            MILESTONE, ['herdr', 'agent', 'list'], ['git', 'fetch', '-q', '--no-auto-maintenance', 'origin', 'main']))
    index = read(os.path.join(kf_state.NOTES, 'NEXT_SESSION.md'))
    lines = [plain(x) for x in re.split(r'^- ', section(index or '', 'Next command'), flags=re.M)[1:]]
    return fit(milestone(gh.result()),
               plain(section(index, 'Goal').split('\n\n')[0]) if index is not None else '~/kaijuflow-notes/NEXT_SESSION.md could not be read',
               checkout(repo, fetched.result() is not None),
               [x for x in lines if LEAD_FILE.search(x)],
               sessions_waiting(herdr.result()) + [x for x in lines if not LEAD_FILE.search(x)],
               todo(read(os.path.join(kf_state.NOTES, 'owner-todo.md')) or ''))


def main():
    try:
        payload = json.load(sys.stdin)
        if not ctx_nudge.is_lead(payload) or payload.get('source') in ('resume', 'compact'):
            return 0
        page = build(payload['cwd'])
    except Exception:  # a page is never worth a broken start
        return 0
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'SessionStart', 'additionalContext': page}}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
