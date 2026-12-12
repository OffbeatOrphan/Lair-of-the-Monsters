"""The lead's hook: past 60k tokens, tell it once to stop reading; past 100k, have it compact or hand off (#673).

A long KaijuFlow lead re-sends its whole history every turn (context-1203/context-base-report.md, Part 2). Claude Code's own
compacting is off (the owner's choice, #618: it hit a diagnosing agent mid-work), so a lead does it with `kf-compact`, its
notes saved first, or hands a finished job on with `kf-next`. One set of numbers:

- **PostToolUse, past READING (60k):** the lead is told, in the middle of its turn and once per session, to stop reading
  and send a helper (#668; the owner, 2026-12-06: "everything yes"). When no tool call comes first, the owner's next
  message brings it. A subagent's tool call (`agent_id`) is not the lead's.
- **Stop, past PAUSE (100k):** it blocks the stop once: at a good pause compact (the same job goes on) or hand off (the
  job is finished). What a good pause is, the lead judges.
- **Stop, past NOW (150k):** no good pause needed: it blocks every safe stop until the session is smaller (once only for
  a session with no lead file, which cannot compact).
- **Stop, past PAUSE with a question to the owner open:** no block; kf_compact.py waits, and once it has been open for 50
  minutes has the session save the question, compact and ask it again, also while the lead works on.
- **UserPromptSubmit, past PAUSE:** each message of the owner's reaches the lead with one line beside it. It costs no turn
  and the owner does not see it.

A stop is blocked only at a safe moment (kf_compact.at_stop): no live check, merge, open question, text in the input line
or compact on its way. When it cannot tell, it does nothing, and the next stop is looked at afresh. Background watchers do
not hold it back: a lead nearly always has one (#618).
Registered in the main checkout's .claude/settings.local.json only (owner's "ok", 2026-12-03). Only a lead: the session's
cwd is exactly ~/code/KaijuFlow (builder worktrees read that file too) and `kf-agent` did not start it (it sets KF_AGENT
in its agents' panes). Never a block when stop_hook_active is true (its own block just ran), and any error lets the
session go on.
State: ~/.cache/kf-ctx-nudge/<session_id>, the last of the two it asked at (-1 none, 0 PAUSE, 1 NOW; a compact re-arms
it), and <session_id>.reading, there once the 60k line was given.

    echo '<hook payload>' | python3 -I tools/brain/ctx_nudge.py
    python3 -I tools/brain/ctx_nudge.py size    the tokens of the session that runs it (an agent's own look, builder-brief.md)
"""
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path

READING = 60_000
PAUSE = 100_000
NOW = 150_000
STOP_READING = ("Context is {k}k tokens. Stop reading files, logs and long tickets yourself: from here on send a helper "
                "(`kf-agent <name> --job read ...`, its report opening with a summary of at most 15 lines) and read only "
                "the summary `kf-wait-agent` prints. Carry on with your task: this is no reason to hand off, and it needs "
                "no reply.")
HOW = ("the same job goes on: compact (docs/agents/resume.md \"Compacting a lead\": save your lead file, "
       "`kf-compact {ticket}`, end your turn). The job is finished and a plan already gives the go for the next: hand off "
       "(\"Fresh session\", `kf-next`). Finished and the next step needs the owner: put it to them with `kf-ask`. ")
QUESTION = ("Never with a question to the owner open: put it again in one line as the last thing they see, with `kf-ask` "
            "beside it, and this waits.")
AT_PAUSE = "Context is {k}k tokens. Is this a good pause (a step done, nothing half finished)? Then " + HOW + (
    "Not a good pause: carry on, and do it at the next one. ") + QUESTION
AT_ONCE = ("Context is {k}k tokens, and this is the first safe moment: no good pause is needed any more. Do it now: " + HOW
           + "No lead file, or it refuses: say so in one line and carry on. " + QUESTION)
AFTER_OWNER = ("Context is {k}k tokens. First do what this message asks. Then, {when}, compact with `kf-compact` (the same "
               "job goes on) or hand off with `kf-next` (it is finished, and a plan gives the go), unless docs/agents/resume.md "
               "\"Never at\" holds. This note needs no reply.")


def context_size(transcript_path):
    """The context of the session's last reply: input + cache read + cache creation tokens (0 if none can be read, or
    none since a compact)."""
    tokens = 0
    try:
        with open(transcript_path) as f:
            for line in f:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if entry.get('subtype') == 'compact_boundary':
                    tokens = 0  # the file goes on after a compact; its next reply says how big the session is now
                if entry.get('type') != 'assistant' or entry.get('isSidechain'):
                    continue
                u = (entry.get('message') or {}).get('usage') or {}
                if u:
                    tokens = (u.get('input_tokens', 0) + u.get('cache_read_input_tokens', 0)
                              + u.get('cache_creation_input_tokens', 0))
    except OSError:
        return 0
    return tokens


def own_size():
    """The tokens of the session this runs in, or 'unknown'."""
    session = os.environ.get('CLAUDE_CODE_SESSION_ID')
    found = glob.glob(os.path.expanduser(f'~/.claude/projects/*/{glob.escape(session)}.jsonl')) if session else []
    return max(map(context_size, found), default=0) or 'unknown'


def step_of(tokens):
    """-1 below PAUSE, 0 from there, 1 from NOW."""
    return (tokens >= PAUSE) + (tokens >= NOW) - 1


def is_lead(payload):
    """A session in the main checkout that kf-agent did not start."""
    return (not os.environ.get('KF_AGENT')
            and payload.get('cwd') == os.path.join(os.path.expanduser('~'), 'code', 'KaijuFlow'))


def state_file(payload):
    """The session's state file, its folder made; None without a session id."""
    session = re.sub(r'[^A-Za-z0-9_-]', '', str(payload.get('session_id') or ''))
    folder = os.path.join(os.path.expanduser('~'), '.cache', 'kf-ctx-nudge')
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, session) if session else None


def stop_reading(payload):
    """The 60k line, the first time this session is past READING; else None."""
    state = state_file(payload)
    if not state or payload.get('agent_id') or os.path.exists(f'{state}.reading'):  # looked at before the transcript
        return None
    tokens = context_size(payload.get('transcript_path') or '')
    if tokens < READING:
        return None
    try:
        open(f'{state}.reading', 'x').close()  # two tool calls can end at once: one of them gives it
    except FileExistsError:
        return None
    return STOP_READING.format(k=tokens // 1000)


def after_owner(payload):
    """The line the lead gets beside the owner's message, or None."""
    prompt = str(payload.get('prompt'))
    if prompt.startswith('kf-'):  # may be a tool's own message
        import kf_compact
        if kf_compact.by_tools(payload.get('transcript_path') or '')(prompt):
            return None
    tokens = context_size(payload.get('transcript_path') or '')
    step = step_of(tokens)
    when = 'at the first safe moment' if step else 'at the next good pause'
    return stop_reading(payload) if step < 0 else AFTER_OWNER.format(k=tokens // 1000, when=when)


def reason(payload):
    """The block reason for this stop, or None to let the session stop. Updates the session's state file."""
    state = state_file(payload)
    if not state:
        return None
    tokens = context_size(payload.get('transcript_path') or '')
    step = step_of(tokens)
    try:
        with open(state) as f:
            last = int(f.read().strip())
    except (OSError, ValueError):
        last = -1
    if step >= 0:
        import kf_compact  # here: the hook runs after every tool call, and only a big lead's stop needs it
        moment = kf_compact.at_stop(payload['session_id'], payload['transcript_path'])
        if not moment or payload.get('stop_hook_active') or (step <= last and not (step == 1 and moment['ticket'])):
            return None  # nothing written: the ask still comes
    if step != last:
        with open(state, 'w') as f:
            f.write(str(step))
    return None if step < 0 else (AT_ONCE if step else AT_PAUSE).format(k=tokens // 1000, ticket=moment['ticket'] or '<ticket>')


def answer(payload):
    """What the hook prints for this payload, or None."""
    if not is_lead(payload):
        return None
    event = payload.get('hook_event_name')
    if event in ('UserPromptSubmit', 'PostToolUse'):
        note = after_owner(payload) if event == 'UserPromptSubmit' else stop_reading(payload)
        return note and {'hookSpecificOutput': {'hookEventName': event, 'additionalContext': note}}
    why = reason(payload)
    return why and {'decision': 'block', 'reason': why}


def main():
    if sys.argv[1:] == ['size']:
        print(own_size())
        return 0
    try:
        out = answer(json.load(sys.stdin))
    except Exception:  # a nudge is never worth a broken stop or a lost message
        return 0
    if out:
        print(json.dumps(out))
    return 0


if __name__ == '__main__':
    sys.exit(main())
