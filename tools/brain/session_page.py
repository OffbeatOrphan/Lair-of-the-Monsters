"""The lead's SessionStart hook: one short page saying where KaijuFlow stands, handed to the session at its start (#663).

It replaced the `/kf` skill (owner, 2026-12-06: "i want to get rid of /kf now"), whose steps cost a session about 14k
tokens. Under LIMIT characters: the Milestone (GitHub; whether it is finished, or has no Done list yet) and the index's Goal;
each open lead's "Next command" line with its file; the names alone of those paused with their Milestone (#654); what waits
on the owner (live sessions' `kf-now`, the other "Next command" lines, `owner-todo.md`); how far the checkout is behind
origin/main; that Power Test is off, while it is (#885). What a session does with it: docs/agents/resume.md.

Registered in the main checkout's .claude/settings.local.json only, like ctx_nudge.py, and for the same sessions: the cwd
is exactly ~/code/KaijuFlow and `kf-agent` did not start it (KF_AGENT). Only a start or a /clear gets the page: a session
resumed or compacted has had it. One that `kf-compact` compacted gets its own notes back instead (kf_compact.hand_back, #672). It changes no file of the checkout or the notes (`git fetch` only moves origin/main).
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
import board_who  # noqa: E402
import ctx_nudge  # noqa: E402
import common  # noqa: E402
import kf_compact  # noqa: E402
import kf_state  # noqa: E402
from board_quest import done_list  # noqa: E402

LIMIT = 2900
NETWORK, LOCAL = 4, 1.5  # seconds a command gets; with the registered timeout of 10 s the page always gets out
MILESTONE = ['gh', 'api', 'repos/{owner}/{repo}/issues?labels=milestone:current&state=open&per_page=100']
HEAD = ('Where Codename: Kaiju stands, for this lead session (docs/agents/resume.md says what to do with it). This page is the '
        "handoff note's index in short: do not read NEXT_SESSION.md as well, only the lead file of your own task. "
        'Start nothing from this page without the owner or a plan that gives the go.')
LEAD_FILE = re.compile(r'leads/[\w.-]+\.md')
PAUSED = re.compile(r'Paused with [^:]*: *')  # how /milestone marks the lines of a paused Milestone (its SKILL.md)
CODE = re.compile(r'(`[^`]*`|leads/[\w.-]+\.md)')
# how long may be (a piece of prose in one of the index's lines, one of owner-todo.md's lines): the first pair that fits
WIDTHS = ((500, 300), (500, 160), (500, 90), (120, 90), (60, 90), (30, 60))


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
    """`text` in at most about `width` characters."""
    return text if len(text) <= width else text[:width].rsplit(' ', 1)[0] + ' …'


def shorten(text, width):
    """One of the index's lines with each piece of its prose in at most about `width` characters. What is in backticks (the
    command to type) and the lead's file are never cut; a line whose command is not in backticks stays as it is."""
    pieces = CODE.split(text)  # prose, code, prose, code ... prose
    if text.count('`') % 2 or all(LEAD_FILE.fullmatch(c.strip('`')) for c in pieces[1::2]):
        return text
    return ''.join(x if i % 2 or len(x) <= width else clip(x, width) + ' ' for i, x in enumerate(pieces)).strip()


def todo(text):
    """The open items of owner-todo.md: its lines that start in bold, numbered or not (a settled one is in italics)."""
    return [plain(m.group(1)) for m in re.finditer(r'^(?:\d+\. )?(\*\*.+)$', text, re.M)]


def milestone(answer):
    try:
        maps = json.loads(answer)
        first = min(maps, key=lambda m: m['number'], default=None)  # as frontier.py and the board take it
        if not first:
            return 'none is set (only the owner sets one, with `/milestone`)'
        finished = kf_state.FINISHED in [x['name'] for x in first['labels']]
        return clip(f"#{first['number']} {first['title']}", 120) + (
            ': finished, the owner sets the next one with `/milestone`' if finished else
            '' if done_list(first['body']) else ': no Done list yet (approved, being written; if that was cut off, the owner types `/milestone`)')
    except (TypeError, ValueError, KeyError):
        return 'GitHub did not answer (offline?)'


def sessions_waiting(answer):
    """What the live sessions say waits on the owner (`kf-now`); herdr's silence is said."""
    try:
        live = board_now.live_sessions(json.loads(answer))
    except (TypeError, ValueError, AttributeError):
        return ['(herdr did not answer: which sessions wait is not known)']
    leads = board_now.read_leads(kf_state.NOTES, live)[0]
    return [plain(f"{board_who.called(n)}: " + (f"paused by the owner: {n['paused']}" if n['paused'] else f"{n['doing']}. {n['how'] or ''}"))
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


def paused(lines):
    """The index's lines of a paused Milestone, by name only: no command to type, nothing of theirs is started."""
    names = [re.split(r': |\(|`', PAUSED.sub('', x, count=1))[0].strip() for x in lines]
    return clip('Paused with their Milestone, start none of them (only the owner goes back, with `/milestone`): ' + '; '.join(names), 300)


def power_test():
    """The line that says Power Test is off (#885), or '' while it is on."""
    if common.power_test_on():
        return ''
    import powerswitch  # it has just answered
    return (f"Power Test is off since {powerswitch.state()['since']}: a build starts and a change goes in without its list, tests or yes. "
            'Tell the owner so in your first report; only they turn it on, with /powertest on.')


def fit(milestone_says, goal, checkout_says, leads, waits, todos, paused_says='', power_says=''):
    """The page, its lines shortened until it is under LIMIT; then the last of owner-todo.md are counted, not listed, and
    then the longest of the index's lines are left out, whole, and counted."""
    def page(wide, narrow, shown, leads_in, waits_in):
        def lines(every, kept, note):
            gone = len(every) - len(kept)
            return [f'- {shorten(x, wide)}' for x in kept] + ([f'- {gone} left out whole, no room: {note}'] if gone else [])
        more = len(todos) - shown
        waiting = lines(waits, waits_in, 'read ~/kaijuflow-notes/NEXT_SESSION.md and the status board') + [
            f'- {clip(x, narrow)}' for x in todos[:shown]] + ([f'- {more} more in ~/kaijuflow-notes/owner-todo.md'] if more else [])
        return '\n'.join([
            HEAD, '', *([power_says] if power_says else []), f'Milestone: {milestone_says}', f'Goal: {clip(goal, 160)}', f'Checkout: {checkout_says}', '',
            "Open leads, each with its Next command (the handoff note's index):",
            *(lines(leads, leads_in, 'read ~/kaijuflow-notes/NEXT_SESSION.md') or ['- none']), *([paused_says] if paused_says else []), '',
            'Waits on the owner (remind them in your first report):', *(waiting or ['- nothing written down'])])

    def without_longest(kept):
        longest = max(range(len(kept)), key=lambda i: len(shorten(kept[i], WIDTHS[-1][0])))
        return kept[:longest] + kept[longest + 1:]

    def pages():
        for widths in WIDTHS:
            yield page(*widths, len(todos), leads, waits)
        for shown in range(len(todos) - 1, -1, -1):
            yield page(*WIDTHS[-1], shown, leads, waits)
        leads_in, waits_in = leads, waits
        while leads_in or waits_in:  # a lead's line goes last
            leads_in, waits_in = (leads_in, without_longest(waits_in)) if waits_in else (without_longest(leads_in), waits_in)
            yield page(*WIDTHS[-1], 0, leads_in, waits_in)
    return next(text for text in pages() if len(text) <= LIMIT)


def build(repo):
    with concurrent.futures.ThreadPoolExecutor() as pool:
        gh, herdr, fetched = (pool.submit(run, args, repo, NETWORK) for args in (
            MILESTONE, ['herdr', 'agent', 'list'], ['git', 'fetch', '-q', '--no-auto-maintenance', 'origin', 'main']))
    index = read(os.path.join(kf_state.NOTES, 'NEXT_SESSION.md'))
    lines = [plain(x) for x in re.split(r'^- ', section(index or '', 'Next command'), flags=re.M)[1:]]
    held = [x for x in lines if PAUSED.match(x)]
    lines = [x for x in lines if x not in held]
    return fit(milestone(gh.result()),
               plain(section(index, 'Goal').split('\n\n')[0]) if index is not None else '~/kaijuflow-notes/NEXT_SESSION.md could not be read',
               checkout(repo, fetched.result() is not None),
               [x for x in lines if LEAD_FILE.search(x)],
               sessions_waiting(herdr.result()) + [x for x in lines if not LEAD_FILE.search(x)],
               todo(read(os.path.join(kf_state.NOTES, 'owner-todo.md')) or ''), paused(held) if held else '', power_test())


def main():
    try:
        payload = json.load(sys.stdin)
        if payload.get('source') == 'compact':
            page = kf_compact.hand_back(payload.get('session_id'))
        else:
            page = build(payload['cwd']) if ctx_nudge.is_lead(payload) and payload.get('source') != 'resume' else None
        if not page:
            return 0
    except Exception:  # a page is never worth a broken start
        return 0
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'SessionStart', 'additionalContext': page}}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
