"""kf-compact (#672): compact a lead session without losing what matters. The owner types nothing.

    kf-compact <ticket>                a lead runs it, with its lead file saved and pushed, and then ends its turn
    kf-compact <ticket> --ask-again    the same with a question to the owner open, only when kf-compact told it to
    kf-compact --check                 changes nothing: is this a safe moment (14 to 19 below)? `kf-next` asks it first, and
                                       with --since <epoch>, before it closes the pane, waits for the turn's
                                       end: nothing typed, or said or queued since then

1. The notes: `leads/<ticket>.md` has a filled-in part for each of PARTS, was written after the last message typed to this
   session (nothing new to write? look it through and `touch` it), and is the same on the notes' origin/main.
2. It refuses (below), or leaves a worker behind that waits for the turn's end and checks everything once more.
3. The worker keeps a full copy in KEEP/<session>/<time>/ (folders 700, files 600, on this laptop, never in a repo):
   conversation.jsonl, conversation/ (long outputs, subagents), owner.md (every message typed to the session, word for
   word), state.json (how it went).
4. It types /compact. It looks at the input line before the text and again before Enter: whatever the owner types there is
   never sent and never wiped, and its own text is taken out again.
5. session_page.py (the SessionStart hook) hands the lead file back with the copy's path, before anything else is answered;
   then the worker tells the session to carry on. No compact: it tells the session why, and the session says so. Both
   messages start with "kf-compact:", are short (a small pane shows no long text) and wait until the input line is free.

The wait for the owner (#673): a lead over 100k tokens that ends its turn with a question open (ctx_nudge.py, the Stop
hook) gets a waiter. Once the question has been open for AWAY_AFTER, whether the lead waits or works on, it tells the session
at a safe moment to save the question and run `--ask-again`; again only when the lead has worked on for as long since. That
needs the question in the lead file, written after that message, and no word of the owner's since; after the compact the session gets the question back word for word and puts it again. A question box on
the screen or a pause of the owner's (`kf-now pause`) is left alone.

Exit 0: on its way, end your turn. Any other exit: nothing was done, and one line says why (CODES):
10 no session of its own in a herdr pane, 11 a helper, 12 the notes are not written, 13 not pushed, 14 a live check,
15 a merge, 16 an open question to the owner, 17 text in the input line, 18 the input line cannot be seen,
19 something could not be read, so it cannot tell, 20 a compact of this session is already on its way.
"""
import argparse
import contextlib
import datetime
import fcntl
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import kf_now  # noqa: E402
import kf_state  # noqa: E402
import kf_wait_agent  # noqa: E402

KEEP = os.path.expanduser('~/.local/share/kf-run/compacts')
REPO, PROC = kf_state.REPO_DIR, os.environ.get('KF_PROC', '/proc')  # KF_PROC: for test_kf_next.py
CODES = {'session': 10, 'helper': 11, 'notes': 12, 'pushed': 13, 'check': 14, 'merge': 15, 'question': 16, 'typing': 17,
         'unseen': 18, 'unknown': 19, 'already': 20}
PARTS = {"Owner's decisions": r"(the )?owner['’]s decisions", 'Done': r'done', 'Next': r'next', 'Open questions': r'open questions?'}
TURN_LIMIT, COMPACT_LIMIT, TELL_LIMIT = 10 * 60, 15 * 60, 60 * 60  # seconds
TURN_LOOK = float(os.environ.get('KF_TURN_LOOK', 2))  # seconds between the looks at a turn's end; KF_TURN_LOOK: for test_kf_next.py
OURS = 'kf-compact: '  # how its messages to the session start
CLOSES = 'kf-close-panes: '  # how that tool's start (#674)
TOOLS = OURS, CLOSES
SENT = 'sent'  # in a session's folder: each message a tool typed to it, without its spaces
COMMAND = '/compact'
HINTED = COMMAND + '  <optional'  # a cancelled /compact comes back as "/compact " with a hint after it (2.1.337)
MERGING = re.compile(r'(\S*/)?(gh pr merge|git( -[cC] \S+)* (merge|rebase|cherry-pick|am)|python3? -I \S*/kf_merge\.py)( |$)')
BATCH = re.compile(r'\S*python3?\S* .*batchcheck\.py check\b')  # it runs on between its plays (#667)
HALF_MERGED = ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'rebase-merge', 'rebase-apply')
WORDS_LIMIT = 4000  # characters of what it last said to the owner, handed back with an open question
NOTE_LIMIT = 8000  # characters of the lead file handed back; a longer one is named, to be read
SGR = re.compile(r'\x1b\[([0-9;]*)m')
RULE = re.compile(r'─{3}.*─{2}$')  # also the one over a text too long for a small pane: ─── ↑ 1 more ───
AWAY = OURS + '50 minutes without an answer. Save your open question word for word in your lead file, then run: kf-compact <ticket> --ask-again'
ASKING = re.compile(r'(?:^|[;&|(])\s*(?:\S*/)?(kf-ask|kf-now)\s+((?:"[^"]*"|\'[^\']*\'|[^;&|\n"\'])*)', re.M)  # the commands that put a question
AWAY_AFTER, WAIT_LIMIT = 50 * 60, 24 * 60 * 60  # the session's cache lasts an hour
sleep, clock, now = time.sleep, time.monotonic, time.time
TYPE_PAUSE = float(os.environ.get('KF_TYPE_PAUSE', 1.5))  # seconds between writing down a message and typing it; KF_TYPE_PAUSE: for test_kf_close_panes.py


class Refused(Exception):
    def __init__(self, kind, why):
        super().__init__(why)
        self.code = CODES[kind]


class TooSmall(Refused):
    """The pane cannot show kf-compact's whole message, so it was taken out again: trying once more is no use."""


def herdr(*args):
    try:
        done = subprocess.run([os.environ.get('HERDR_BIN_PATH') or 'herdr', *args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as e:
        raise Refused('unknown', f'herdr did not answer ({type(e).__name__})') from e
    if '"pane_not_found"' in done.stdout + done.stderr:
        raise Refused('session', 'the pane is gone')
    if done.returncode or done.stdout.startswith('{"error"'):
        raise Refused('unknown', f'herdr {args[0]} {args[1]} failed: {(done.stderr or done.stdout).strip()[:120]}')
    return done.stdout


def git(cwd, *args):
    try:
        done = subprocess.run(['git', *args], cwd=cwd, capture_output=True, timeout=60, env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'})
    except (OSError, subprocess.SubprocessError) as e:
        raise Refused('unknown', f'git {args[0]} in {cwd} failed ({type(e).__name__})') from e
    return done.returncode, done.stdout


# --- the pane

def pane_of(s):
    try:
        return json.loads(herdr('pane', 'get', s['pane']))['result']['pane']
    except (ValueError, KeyError, TypeError) as e:
        raise Refused('unknown', 'herdr gave an answer that cannot be read') from e


def status(s):
    """The session's state as herdr tells it; refuses when the pane is another session's by now."""
    pane = pane_of(s)
    if (pane.get('agent_session') or {}).get('value') != s['session']:
        raise Refused('session', f"herdr's pane {s['pane']} does not hold this session")
    return pane.get('agent_status')


def typed_part(row):
    """A screen row without its colour codes and without its dim text (Claude Code's grey suggestion)."""
    out, dim, at = '', False, 0
    for code in [*SGR.finditer(row), None]:
        piece = row[at:code.start() if code else len(row)]
        out += '' if dim else piece
        if code:
            at = code.end()
            params = code[1].split(';')
            if params[0] in ('', '0', '22'):
                dim = False
            if params == ['2'] or params[:2] == ['0', '2']:
                dim = True
    return out


def box_rows(screen):
    """What stands between the screen's last two rules, the upper rule first; None without them."""
    rows = [row.rstrip('\r') for row in screen.split('\n')]
    rules = [i for i, row in enumerate(rows) if RULE.match(SGR.sub('', row).strip())]
    if len(rules) < 2 or rules[-1] - rules[-2] < 2:
        return None
    return [SGR.sub('', rows[rules[-2]]), *(typed_part(row) for row in rows[rules[-2] + 1:rules[-1]])]


def input_rows(screen):
    """The rows of text in Claude Code's input line on a pane's screen (`--ansi`): [''] when nothing is typed, None when
    there is no input line to see (a menu, a question, a pane of a few rows). Shell mode keeps its `!`."""
    box = (box_rows(screen) or [])[1:]
    mark = box and re.match(r'([❯!])[ \xa0]?', box[0])
    if not mark:
        return None
    first = ('!' if mark[1] == '!' else '') + box[0][mark.end():]
    return [first.rstrip(), *(row[2:].rstrip() for row in box[1:])]


def squeezed(words):
    return ''.join(words.split())


def screen_of(s):
    if (pane_of(s).get('scroll') or {}).get('offset_from_bottom') != 0:
        raise Refused('unseen', 'the pane is scrolled up, so its input line cannot be seen')
    return herdr('pane', 'read', s['pane'], '--source', 'visible', '--ansi')


def typed_now(s):
    """input_rows of the session's pane; refuses when they cannot be seen."""
    rows = input_rows(screen_of(s))
    if rows is None:
        raise Refused('unseen', 'the input line cannot be seen (a menu is open, or the pane is too small)')
    return rows


def line_free(s):
    if typed_now(s) != ['']:
        raise Refused('typing', 'something is typed in the input line')


def keys(s, *names):
    herdr('pane', 'send-keys', s['pane'], *names)  # all in one call, so no key of the owner's gets in between


def type_in(s, text, ready=lambda: None):
    """Type `text` into the session and press Enter, only if the line holds that text and nothing else. `ready` is asked right
    before, and raises when this is no moment for it."""
    line_free(s)
    if text != COMMAND:
        with open(os.open(os.path.join(home_of(s), SENT), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), 'a') as f:
            f.write(squeezed(text) + '\n')
    sleep(TYPE_PAUSE)
    if status(s) not in ('idle', 'done'):
        raise Refused('typing', 'the session started on something else')
    ready()
    line_free(s)
    herdr('pane', 'send-text', s['pane'], text)
    for _ in range(20):
        sleep(0.2)
        box = box_rows(screen_of(s))
        if box and '↑' in box[0]:  # only the end of it shows; that end is kf-compact's, so the cursor is behind its text
            if squeezed(text).endswith(squeezed(''.join(box[1:]))):
                keys(s, *['backspace'] * len(text))
            raise TooSmall('unseen', "the pane is too small to show kf-compact's message")
        rows = typed_now(s)
        if squeezed(''.join(rows)) == squeezed(text):
            return keys(s, 'enter')
        if rows != ['']:
            sleep(0.4)  # half drawn? then the next look has it whole
            if squeezed(''.join(typed_now(s))) != squeezed(text):
                break
    take_out(s, text)
    raise Refused('typing', 'something was typed in the input line at the same moment')


def take_out(s, text):
    """Take kf-compact's own `text` out of the line, the owner's words around it left as they are. A line of several rows
    is left: the keys would land somewhere else."""
    rows = typed_now(s)
    if ''.join(rows).startswith(HINTED) and text == COMMAND:
        keys(s, 'ctrl+e', *['backspace'] * (len(text) + 1))
    elif len(rows) == 1 and rows[0].count(text) == 1:
        keys(s, 'ctrl+a', *['right'] * (rows[0].index(text) + len(text)), *['backspace'] * len(text), 'ctrl+e')


# --- what it refuses for

def entries(path):
    """(time, entry) of each line of a conversation that has a time."""
    for line in kf_wait_agent.read(path).split('\n'):
        try:
            entry = json.loads(line)
            yield datetime.datetime.fromisoformat(entry['timestamp'].replace('Z', '+00:00')).timestamp(), entry
        except (ValueError, KeyError, AttributeError, TypeError):
            continue


def prompts(path):
    """[(time, text)] of what was typed to the session, the tools' messages too."""
    return [(at, text) for at, text in ((at, kf_wait_agent.typed(entry)) for at, entry in entries(path)) if text]


def home(session):
    return os.path.join(KEEP, re.sub(r'[^\w-]', '', session))


def by_tools(path):
    """Whether a text in the conversation at `path` is a tool's message: letter for letter one that type_in sent there. A tool's
    line with anything of the owner's in it is the owner's."""
    sent = kf_wait_agent.read(os.path.join(home(os.path.basename(path)[:-len('.jsonl')]), SENT)).split('\n')
    return lambda text: text.startswith(TOOLS) and squeezed(text) in sent


def messages(path):
    """[(time, text)] of what was typed to the session, the tools' messages left out."""
    tools = by_tools(path)
    return [(at, text) for at, text in prompts(path) if not tools(text)]


def last_turn(path):
    """When the session last did or was given something; 0 when that cannot be read."""
    return max((at for at, entry in entries(path) if entry.get('type') in ('user', 'assistant') and not entry.get('isSidechain')), default=0)


def told_away(path):
    """When the session was last told of the 50 minutes since the owner last spoke; 0 when it was not."""
    told, tools = 0, by_tools(path)
    for at, text in prompts(path):
        told = at if text == AWAY else told if tools(text) else 0
    return told


def asked_at(path):
    """When the question now open was put: the first kf-ask or `kf-now --waits-on owner` the session ran since the owner last
    spoke and did not take back; when the owner last spoke, if it ran none since."""
    spoke, red, waits, tools = 0, 0, 0, by_tools(path)
    for at, entry in entries(path):
        text = kf_wait_agent.typed(entry)
        if text and not tools(text):
            spoke, red, waits = at, 0, 0
        content = (entry.get('message') or {}).get('content') if entry.get('type') == 'assistant' and not entry.get('isSidechain') else None
        for part in content if isinstance(content, list) else ():
            for tool, rest in ASKING.findall(str((part.get('input') or {}).get('command') or '') if part.get('type') == 'tool_use' else ''):
                if tool == 'kf-ask':
                    red = 0 if rest.startswith('clear') else red or at
                elif not rest.startswith('pause'):
                    waits = (waits or at) if re.search(r'--waits-on[ =]owner', rest) else 0
    return min(filter(None, (red, waits)), default=spoke)


def due(path):
    """Whether the question now open has waited AWAY_AFTER, and the session was not told so, or has worked on as long since."""
    told = told_away(path)
    return now() - asked_at(path) >= AWAY_AFTER and (not told or last_turn(path) - told >= AWAY_AFTER)


def last_words(path):
    """What the session said to the owner, word for word, between their last message and the last 50 minutes: its end."""
    said, words, tools = [], [], by_tools(path)
    for _, entry in entries(path):
        text = kf_wait_agent.typed(entry)
        if text == AWAY:
            words = list(said)
        elif text and not tools(text):
            said = []
        if entry.get('type') == 'assistant' and not entry.get('isSidechain'):
            said += [p['text'] for p in (entry.get('message') or {}).get('content') or [] if isinstance(p, dict) and p.get('type') == 'text']
    return '\n\n'.join(words)[-WORDS_LIMIT:]


def parts_of(text):
    """{part: what a lead file has under its heading}, for each of PARTS that has anything there."""
    heads = list(re.finditer(r'^(#+) +(.*)$', text, re.M))
    filled = {}
    for i, head in enumerate(heads):
        end = next((h.start() for h in heads[i + 1:] if len(h[1]) <= len(head[1])), len(text))
        body = text[head.end():end].strip()
        if body:
            filled.update({name: body for name, words in PARTS.items() if re.match(words + r'\b', head[2], re.I)})
    return filled


def notes_saved(s):
    name = f"leads/{s['ticket']}.md"
    path = os.path.join(s['notes'], name)
    try:
        written = os.path.getmtime(path)
        with open(path, 'rb') as f:
            data = f.read()
    except OSError as e:
        raise Refused('notes', f'there is no lead file {path}') from e
    parts = parts_of(data.decode(errors='replace'))
    missing = [part for part in PARTS if part not in parts]
    if missing:
        raise Refused('notes', f"{name} has nothing under a heading {', '.join(missing)}")
    if s.get('ask_again') and re.fullmatch(r'\W*none\W*', parts['Open questions'], re.I):
        raise Refused('notes', f'{name} says there is no open question')
    said = messages(s['transcript'])
    if not said:
        raise Refused('unknown', "this session's conversation cannot be read")
    if written < max(said[-1][0], told_away(s['transcript']) if s.get('ask_again') else 0):
        raise Refused('notes', f'{name} is older than the last message typed to this session (nothing new in it? touch the file)')
    if git(s['notes'], 'fetch', '-q', 'origin', 'main')[0]:
        raise Refused('unknown', "git fetch of the notes failed, so it cannot tell whether they are pushed")
    if git(s['notes'], 'show', f'origin/main:{name}') != (0, data):
        raise Refused('pushed', f"{name} is not pushed to the notes' origin/main")


def nothing_live(s):
    import checkwatch  # here: the hook imports this file too, and has no use for it
    running = [command for _, command in checkwatch.processes(PROC)]
    if not running:
        raise Refused('unknown', 'the running processes cannot be read')
    for command in running:
        check = checkwatch.CHECK_CMD.match(command)
        if check:
            raise Refused('check', f'a live {check[1]} is running')
        if BATCH.match(command):
            raise Refused('check', "a batch's live check is running")
        if MERGING.match(command):
            raise Refused('merge', f'a merge is running: {command[:60]}')
    for repo in (s.get('repo') or REPO, s['notes']):
        code, common = git(repo, 'rev-parse', '--path-format=absolute', '--git-common-dir')
        if code:
            raise Refused('unknown', f'git cannot read {repo}')
        common = common.decode().strip()
        for where in (common, *glob.glob(os.path.join(glob.escape(common), 'worktrees', '*'))):
            if any(os.path.exists(os.path.join(where, name)) for name in HALF_MERGED):
                raise Refused('merge', f"a merge is half done in {os.path.basename(where) if where != common else repo}")


def waits(s):
    """Whether the session waits on the owner's answer; refuses for a question box on the screen and for a pause."""
    pane = pane_of(s)
    said = kf_now.read(s['notes'], s['name']) or {}
    if pane.get('agent_status') == 'blocked':
        raise Refused('question', 'a question box is open')
    if said.get('paused'):
        raise Refused('question', 'the owner paused this session (kf-now)')
    return 'a question to the owner is open' if (pane.get('tokens') or {}).get('ask') else \
        'this session waits on the owner (kf-now)' if said.get('waits_on') == 'owner' else None


def no_question(s):
    why = waits(s)
    if s.get('ask_again'):
        if not told_away(s['transcript']):
            raise Refused('question', '--ask-again is only for a question left 50 minutes without an answer, when kf-compact says so')
    elif why:
        raise Refused('question', why)


def safe(s):
    """Refuses unless this is a safe moment for a compact or a handoff."""
    status(s)
    nothing_live(s)
    no_question(s)
    line_free(s)


def unspoken(s, since):
    """Waits for the turn's end; refuses when the owner has typed or said anything in the session since then. What they send
    during a turn is only queued at first, and keeps that time when the session is given it later: the order counts too."""
    wait_for_turn_end(s)
    line_free(s)
    tools, later = by_tools(s['transcript']), False
    for at, entry in entries(s['transcript']):
        later = later or at >= since
        queued = entry.get('operation') == 'enqueue'
        text = kf_wait_agent.typed({'type': 'user', 'message': entry} if queued else entry)
        if later and text and not tools(text):
            raise Refused('typing', 'the owner has spoken since')


def check(s):
    status(s)
    notes_saved(s)
    safe(s)


# --- the copy

def note_state(folder, /, **changes):
    """Read a compact's state.json, with `changes` written into it."""
    path = os.path.join(folder, 'state.json')
    try:
        with open(path) as f:
            state = json.load(f)
    except FileNotFoundError:
        state = {}
    if changes:
        state.update(changes)
        with open(os.open(path + '.new', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as f:
            json.dump(state, f, indent=1)
        os.replace(path + '.new', path)
    return state


def private(folder):
    """Make `folder`, readable by the owner only, and never inside a git repo."""
    real = os.path.realpath(folder)
    above = real
    while above != os.path.dirname(above):
        if os.path.exists(os.path.join(above, '.git')):
            raise Refused('unknown', f'the copy would land in the git repo {above}')
        above = os.path.dirname(above)
    os.makedirs(real, mode=0o700, exist_ok=True)
    os.chmod(real, 0o700)
    return real


def keep_copy(s):
    folder, source = s['folder'], s['transcript']
    shutil.copyfile(source, os.path.join(folder, 'conversation.jsonl'))
    beside = source[:-len('.jsonl')]
    if os.path.isdir(beside):
        shutil.copytree(beside, os.path.join(folder, 'conversation'), symlinks=True, copy_function=shutil.copyfile)
    with open(os.path.join(folder, 'owner.md'), 'w') as f:
        f.write('# Every message typed to this session, word for word\n')
        f.writelines(f'\n## {kf_state.iso(at)}\n\n{text}\n' for at, text in messages(source))
    for where, _, files in os.walk(folder):
        os.chmod(where, 0o700)
        for name in files:
            path = os.path.join(where, name)
            if not os.path.islink(path):
                os.chmod(path, 0o600)


# --- the worker

def wait_for_turn_end(s):
    end, quiet = clock() + TURN_LIMIT, 0
    while quiet < 2:  # two looks: a turn can end and another start at once
        if clock() > end:
            raise Refused('unknown', f'the turn did not end within {TURN_LIMIT // 60} minutes')
        quiet = quiet + 1 if status(s) in ('idle', 'done', 'blocked') else 0
        sleep(TURN_LOOK)


def wait_compacted(s, offset):
    """Returns once the transcript, read from `offset`, says the session was compacted; refuses when it was not."""
    end, quiet = clock() + COMPACT_LIMIT, 0
    while clock() < end and quiet < 8:
        sleep(2)
        quiet = quiet + 1 if status(s) != 'working' else 0  # read before the transcript: its line comes first
        with open(s['transcript'], 'rb') as f:
            f.seek(offset)
            new = f.read().decode(errors='replace')
        for line in new.split('\n'):
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get('subtype') == 'compact_boundary':
                return
            if entry.get('subtype') == 'local_command' and (entry.get('commandRun') or {}).get('command') == 'compact':
                raise Refused('unknown', 'Claude Code said: ' + re.sub(r'<[^>]*>|\x1b\[[0-9;]*m', '', entry.get('content') or '')[:120])
    raise Refused('unknown', 'the compact was stopped' if quiet else f'no compact within {COMPACT_LIMIT // 60} minutes')


def tell(s, text, unless_spoken=False):
    """Give the session a message once it is quiet and its input line is free. `unless_spoken`: not when the owner has
    spoken meanwhile (the session is at work again, with its notes)."""
    end, before = clock() + TELL_LIMIT, len(messages(s['transcript']))
    while clock() < end:
        if unless_spoken and len(messages(s['transcript'])) > before:
            return True
        try:
            if status(s) in ('idle', 'done'):
                type_in(s, OURS + text)
                return True
        except TooSmall:
            return False
        except Refused:
            pass  # the owner is typing, or a menu is open: later
        sleep(10)
    return False


def worker(folder):
    s = note_state(folder)
    entered = False
    try:
        wait_for_turn_end(s)
        keep_copy(s)
        check(s)
        offset = os.path.getsize(s['transcript'])
        note_state(folder, state='compacting')
        type_in(s, COMMAND)
        entered = True
        wait_compacted(s, offset)
    except Exception as e:  # noqa: BLE001  (whatever it is, the session is told and carries on)
        why = str(e) or type(e).__name__
        note_state(folder, state='failed', why=why)
        if entered:
            try:
                if ''.join(typed_now(s)).startswith(HINTED) or typed_now(s) == [COMMAND]:
                    take_out(s, COMMAND)
            except Refused:
                pass
        then = 'Put your question again, start nothing that waits on it.' if s.get('ask_again') else 'Say so, ask any open question again, carry on.'
        told = tell(s, f'no compact: {why[:85]}. {then}')
    else:
        note_state(folder, state='compacted')
        then = 'put the open question to the owner again, start nothing that waits on it' if s.get('ask_again') else 'carry on'
        told = tell(s, f"compacted, {then}. Your notes: leads/{s['ticket']}.md", unless_spoken=True)
    note_state(folder, told=told)


def hand_back(session):
    """What the SessionStart hook gives a session kf-compact has just compacted, once; None for any other."""
    folders = sorted(glob.glob(os.path.join(glob.escape(KEEP), re.sub(r'[^\w-]', '', session or '') or '-', '2*')))
    s = note_state(folders[-1]) if folders else {}
    if s.get('state') not in ('compacting', 'compacted') or s.get('handed'):
        return None
    path = os.path.join(s['notes'], 'leads', f"{s['ticket']}.md")
    note = kf_wait_agent.read(path)
    words = last_words(s['transcript']) if s.get('ask_again') else ''
    room = NOTE_LIMIT - len(words)
    note = note if len(note) <= room else note[:room] + f'\n[cut here: read the rest in {path}]'
    if words:
        note += ('\n\nYour question to the owner is not answered yet: put the same question again (Open questions, above), start nothing that waits on it. '
                 f'What you last said to them, word for word:\n\n{words}')
    note_state(folders[-1], handed=True)
    return (f"This session was just compacted by kf-compact. Below is your lead file as you saved it ({path}); where the "
            f"summary differs, the file wins. Every message typed to you, word for word: {folders[-1]}/owner.md. The whole "
            f"conversation: {folders[-1]}/conversation.jsonl (search it, do not read it through; it never goes into a repo)."
            f"\n\n{note}")


# --- the command

def launch(folder, lock):
    """Leave the worker behind; it holds the lock until it ends."""
    with open(os.open(os.path.join(folder, 'worker.log'), os.O_WRONLY | os.O_CREAT, 0o600), 'w') as log:
        subprocess.Popen([sys.executable, '-I', os.path.abspath(__file__), '--worker', folder], stdin=subprocess.DEVNULL,
                         stdout=log, stderr=log, start_new_session=True, pass_fds=(lock,), cwd='/')


@contextlib.contextmanager
def locked(home, name):
    """Hold the lock file `name` in a session's folder; refuses when another process holds it."""
    lock = os.open(os.path.join(home, name), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise Refused('already', 'a compact of this session is already on its way') from e
        yield lock
    finally:
        os.close(lock)


def home_of(s):
    private(KEEP)
    return private(home(s['session']))


def this_session(notes, session=None, transcript=None):
    """The session this runs in: its pane, its conversation, its kf-now name. A hook knows the last two from its payload."""
    pane, session = os.environ.get('HERDR_PANE_ID'), session or os.environ.get('CLAUDE_CODE_SESSION_ID')
    if not pane or not session:
        raise Refused('session', 'run it inside a Claude Code session in herdr')
    s = {'notes': notes, 'pane': pane, 'session': session}
    status(s)
    found = [transcript] if transcript else glob.glob(os.path.expanduser(f'~/.claude/projects/*/{glob.escape(session)}.jsonl'))
    if len(found) != 1:
        raise Refused('unknown', "this session's conversation cannot be found")
    return {**s, 'transcript': found[0], 'name': kf_now.herdr_session()}


def start(ticket, notes, ask_again=False):
    if os.environ.get('KF_AGENT'):
        raise Refused('helper', 'this is a helper (kf-agent started it): only a lead is compacted')
    s = {**this_session(notes), 'ticket': ticket, 'ask_again': ask_again, 'state': 'waiting'}
    home = home_of(s)
    with locked(home, 'lock') as lock:
        check(s)
        s['folder'] = private(os.path.join(home, datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H%M%S.%fZ')))
        note_state(s['folder'], **s)
        launch(s['folder'], lock)
    return s['folder']


# --- what the Stop hook asks (ctx_nudge.py, #673)

def launch_waiter(s):
    """Leave the wait for the owner behind; it ends at once when the session has one."""
    subprocess.Popen([sys.executable, '-I', os.path.abspath(__file__), '--wait', json.dumps(s)], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, cwd='/')


def waiter(s):
    """Tell the session once its question has waited AWAY_AFTER, between two turns when it works on. It looks on through
    answered questions, and ends when the session is small again or gone from its pane."""
    import ctx_nudge
    end, pause = clock() + WAIT_LIMIT, 60
    try:
        with locked(home_of(s), 'wait.lock'):
            while clock() < end:
                sleep(pause)
                pause = 60
                try:
                    status(s)
                    if ctx_nudge.context_size(s['transcript']) < ctx_nudge.PAUSE:
                        return
                    if not due(s['transcript']) or not waits(s):
                        continue
                    nothing_live(s)
                    pause = 10  # a session at work is between two turns only for a moment
                    return type_in(s, AWAY)
                except TooSmall:
                    return
                except Refused as e:
                    if e.code == CODES['session']:
                        return
    except Refused:
        return  # it has one


def at_stop(session, transcript):
    """A big lead is ending its turn. None: leave it alone (not a safe moment, or it cannot tell). Else {'ticket': its own,
    None without a lead file}. Waiting on the owner, it leaves the 50-minute wait behind."""
    try:
        s = this_session(kf_state.NOTES, session, transcript)
        with locked(home_of(s), 'lock'):
            pass  # no compact of it is on its way
        try:
            no_question(s)
        except Refused as e:
            if e.code == CODES['question']:
                launch_waiter(s)
            return None
        safe(s)
    except Refused:
        return None
    ticket = (kf_now.read(s['notes'], s['name']) or {}).get('ticket')
    return {'ticket': ticket if os.path.exists(os.path.join(s['notes'], 'leads', f'{ticket}.md')) else None}


def main(argv=None):
    ap = argparse.ArgumentParser(prog='kf-compact', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('ticket', type=kf_state.ticket, nargs='?', help='your lead file is leads/<ticket>.md')
    ap.add_argument('--notes', default=kf_state.NOTES, help='another notes repo (for a trial)')
    ap.add_argument('--ask-again', action='store_true', help='with a question left 50 minutes without an answer')
    ap.add_argument('--check', action='store_true', help='only say whether this is a safe moment')
    ap.add_argument('--since', type=float, help='with --check: only whether the owner typed or said anything since this epoch')
    ap.add_argument('--repo', default=REPO, help='with --check: the repo whose half-done merges count')
    ap.add_argument('--worker', help=argparse.SUPPRESS)
    ap.add_argument('--wait', type=json.loads, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.worker:
        worker(a.worker)
        return 0
    if a.wait:
        waiter(a.wait)
        return 0
    if a.check:
        try:
            s = {**this_session(os.path.abspath(a.notes)), 'repo': a.repo}
            unspoken(s, a.since) if a.since else safe(s)
        except Refused as e:
            print(f'kf-compact: not a safe moment: {e}', file=sys.stderr)
            return e.code
        return 0
    if not a.ticket:
        ap.error('which ticket is your lead file named after?')
    try:
        folder = start(a.ticket, os.path.abspath(a.notes), a.ask_again)
    except Refused as e:
        print(f'kf-compact: no compact: {e}', file=sys.stderr)
        return e.code
    print(f'kf-compact: on its way. End your turn now, with no question to the owner; the session compacts, gets its notes '
          f'back and carries on. The full copy: {folder}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
