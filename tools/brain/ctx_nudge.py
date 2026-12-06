"""The lead's hook: past 60k tokens, tell it once to stop reading; past 120k, nudge it to hand off at the next stopping point.

A long KaijuFlow lead re-sends its whole history every turn (context-1203/context-base-report.md, Part 2). No hook can
clear or restart an open session, and automatic compaction is off (the owner's choice, #618), so this one asks the lead:

- **Stop:** past FIRST tokens it blocks the stop once per STEP tokens, with a reason that sends the lead to
  docs/agents/resume.md "Fresh session". Watchers running in the background do not hold it back: a lead nearly always has
  one (#618: the 0.1.0 lead got its first nudge at 229k). An open question to the owner does: while the pane shows one
  (`kf-ask`), the nudge waits until it is cleared.
- **UserPromptSubmit:** past FIRST, each message of the owner's reaches the lead with one line beside it, so an answer
  that ends a "Never at" brings the reminder again. It costs no turn and the owner does not see it.
- **PostToolUse:** past READING tokens the lead is told, in the middle of its turn and once per session, to stop reading
  and send a helper (#668; the owner, 2026-12-06: "everything yes"). When no tool call comes first, the owner's next
  message brings it. A subagent's tool call (`agent_id`) is not the lead's.

It never overrides "Never at". All are registered in the main checkout's .claude/settings.local.json only (owner's "ok",
2026-12-03). Only a lead is nudged: the session's cwd is exactly ~/code/KaijuFlow (builder worktrees read that file too)
and `kf-agent` did not start it (it sets KF_AGENT in its agents' panes). Never when stop_hook_active is true (its own
block just ran), and any error lets the session go on.
State: ~/.cache/kf-ctx-nudge/<session_id>, the last step it nudged at (-1 below FIRST, so a compaction re-arms it), and
<session_id>.reading, there once the 60k line was given.

    echo '<hook payload>' | python3 -I tools/brain/ctx_nudge.py
"""
import json
import os
import re
import subprocess
import sys

READING = 60_000
FIRST = 120_000
STEP = 40_000
STOP_READING = ("Context is {k}k tokens. Stop reading files, logs and long tickets yourself: from here on send a helper "
                "(`kf-agent <name> --job read ...`, its report opening with a summary of at most 15 lines) and read only "
                "the summary `kf-wait-agent` prints. Carry on with your task: this is no reason to hand off, and it needs "
                "no reply.")
REASON = ("Context is {k}k tokens. If this is a stopping point in docs/agents/resume.md \"Fresh session\", hand off now "
          "(lead file and Next command line, push the note, kf-next). If it is not, carry on and hand off at the next "
          "one. This nudge never overrides \"Never at\": with a question to the owner open, do not hand off; put the "
          "question again in one line, so it is the last thing they see.")
AFTER_OWNER = ("Context is {k}k tokens. First do what this message asks. Then, if that brings you to a stopping point in "
               "docs/agents/resume.md \"Fresh session\" and nothing in \"Never at\" holds, hand off (kf-next). This "
               "note needs no reply.")


def context_size(transcript_path):
    """The context of the session's last reply: input + cache read + cache creation tokens (0 if none can be read)."""
    tokens = 0
    try:
        with open(transcript_path) as f:
            for line in f:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if entry.get('type') != 'assistant' or entry.get('isSidechain'):
                    continue
                u = (entry.get('message') or {}).get('usage') or {}
                if u:
                    tokens = (u.get('input_tokens', 0) + u.get('cache_read_input_tokens', 0)
                              + u.get('cache_creation_input_tokens', 0))
    except OSError:
        return 0
    return tokens


def step_of(tokens):
    """-1 below FIRST, then 0, 1, 2 ... per STEP above it."""
    return -1 if tokens < FIRST else (tokens - FIRST) // STEP


def is_lead(payload):
    """A session in the main checkout that kf-agent did not start."""
    return (not os.environ.get('KF_AGENT')
            and payload.get('cwd') == os.path.join(os.path.expanduser('~'), 'code', 'KaijuFlow'))


def question_open():
    """Whether the session's pane shows a question to the owner (`kf-ask`); False when herdr cannot say."""
    try:
        out = subprocess.run([os.environ.get('HERDR_BIN_PATH') or 'herdr', 'pane', 'get', os.environ['HERDR_PANE_ID']],
                             capture_output=True, text=True, timeout=3).stdout
        return bool((json.loads(out)['result']['pane'].get('tokens') or {}).get('ask'))
    except (KeyError, OSError, ValueError, subprocess.SubprocessError):
        return False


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
    tokens = context_size(payload.get('transcript_path') or '')
    return stop_reading(payload) if step_of(tokens) < 0 else AFTER_OWNER.format(k=tokens // 1000)


def reason(payload):
    """The block reason for this stop, or None to let the session stop. Updates the session's state file."""
    state = state_file(payload)
    if payload.get('stop_hook_active') or not state:
        return None
    tokens = context_size(payload.get('transcript_path') or '')
    step = step_of(tokens)
    try:
        with open(state) as f:
            last = int(f.read().strip())
    except (OSError, ValueError):
        last = -1
    if step == last or (step > last and question_open()):  # nothing written: the nudge still comes
        return None
    with open(state, 'w') as f:
        f.write(str(step))
    return REASON.format(k=tokens // 1000) if step > last else None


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
    try:
        out = answer(json.load(sys.stdin))
    except Exception:  # a nudge is never worth a broken stop or a lost message
        return 0
    if out:
        print(json.dumps(out))
    return 0


if __name__ == '__main__':
    sys.exit(main())
