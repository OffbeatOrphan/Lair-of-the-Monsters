"""The lead's Stop hook: once its context is big, nudge it to hand off at the next stopping point.

A long KaijuFlow lead re-sends its whole history every turn (context-1203/context-base-report.md, Part 2). No hook can
clear or restart an open session, so this one asks the lead to: past FIRST tokens it blocks the stop once per STEP
tokens, with a reason that sends it to docs/agents/resume.md "Fresh session". The lead then hands off with kf-next at a
stopping point, or carries on when this is not one. It never overrides "Never at".

Registered as a Stop hook in the main checkout's .claude/settings.local.json only (owner's "ok", 2026-12-03). Builder
worktrees read that file too, so it acts only when the session's cwd is exactly ~/code/KaijuFlow. It never acts when
stop_hook_active is true (its own block just ran) or while background tasks run, and any error lets the session stop.
State: ~/.cache/kf-ctx-nudge/<session_id>, the last step it nudged at (-1 below FIRST, so a compaction re-arms it).

    echo '<Stop payload>' | python3 -I tools/brain/ctx_nudge.py
"""
import json
import os
import re
import sys

FIRST = 120_000
STEP = 40_000
REASON = ("Context is {k}k tokens. If this is a stopping point in docs/agents/resume.md \"Fresh session\", hand off now "
          "(lead file and Next command line, push the note, kf-next). If it is not, carry on and hand off at the next "
          "one. This nudge never overrides \"Never at\".")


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


def reason(payload):
    """The block reason for this stop, or None to let the session stop. Updates the session's state file."""
    if payload.get('stop_hook_active') or payload.get('background_tasks'):
        return None
    if payload.get('cwd') != os.path.join(os.path.expanduser('~'), 'code', 'KaijuFlow'):
        return None
    session = re.sub(r'[^A-Za-z0-9_-]', '', str(payload.get('session_id') or ''))
    if not session:
        return None
    tokens = context_size(payload.get('transcript_path') or '')
    step = step_of(tokens)
    folder = os.path.join(os.path.expanduser('~'), '.cache', 'kf-ctx-nudge')
    state = os.path.join(folder, session)
    try:
        with open(state) as f:
            last = int(f.read().strip())
    except (OSError, ValueError):
        last = -1
    if step == last:
        return None
    os.makedirs(folder, exist_ok=True)
    with open(state, 'w') as f:
        f.write(str(step))
    return REASON.format(k=tokens // 1000) if step > last else None


def main():
    try:
        why = reason(json.load(sys.stdin))
    except Exception:  # a nudge is never worth a broken stop
        return 0
    if why:
        print(json.dumps({'decision': 'block', 'reason': why}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
