"""kf-agent's record (#501, #509): when `kf-agent` starts an agent it writes one small JSON file in the notes (never in
the KaijuFlow repo), `~/kaijuflow-notes/agents/<name>.json`, naming the agent, its ticket and the report path its brief
gave it. The status board's Agent activity (board_agents.py) reads the agent's progress (`<report>-progress.md`, beside
the report) from that path, never by guessing from the agent's name, and asks kf_wait_agent.py whether it has finished.

    kf_agent_record.py <name> --cwd DIR [--job JOB] [--ticket N] [--report PATH] [--watch PATH] < prompt

The ticket and report come from --ticket and --report when given, else --watch for the report, else the brief itself:
its "Report: <path>.md" and its "ticket #n" (or "Ticket: #n"). For kf-close-panes (#674) it also keeps the commit DIR is
at and, inside herdr, the Claude Code session that started the agent. Its job is what Power Test goes by (#885): only a `test`
agent's tests and a `review` agent's answers count (powertest.py).
"""
import argparse
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import kf_state  # noqa: E402

NOTES = kf_state.NOTES
FOLDER = 'agents'  # under the notes
DONE = re.compile(r'DONE(?: ([\w./-]+)(?: ([0-9a-f]{7,40}))?)?$')  # `DONE <branch> <sha>`; a review's `DONE review-spec`


def folder(notes=NOTES):
    return os.path.join(notes, FOLDER)


def read(notes, name):
    """The record of the agent called `name`, or None."""
    return kf_state.read(folder(notes), name)


def write(notes, record):
    """Write the record whole (kf_state.write)."""
    kf_state.write(folder(notes), record['name'], record)


def says(text):
    """What a report says of itself at its end: ('DONE', name or None, commit or None) from its last non-empty line
    alone; ('BLOCKED', the line, None), where the question's choices may follow a `BLOCKED:` line; or None. The one
    reader of it, for kf-wait-agent (which the status board asks)."""
    text = text.strip()
    done = DONE.match((text.splitlines() or [''])[-1].strip())
    blocked = re.search(r'^(BLOCKED:.*)(\n(?!#).*)*\Z|^(BLOCKED .*)\Z', text, re.M)
    return ('DONE', *done.groups()) if done else ('BLOCKED', blocked[1] or blocked[3], None) if blocked else None


def from_prompt(prompt, watch=None):
    """The ticket and report path a brief names: {'ticket': int or None, 'report': path or None}."""
    ticket = re.search(r'\bticket:?\s+#(\d+)', prompt, re.IGNORECASE)
    report = re.search(r'\bReport:\s*`?(\S+?\.md)\b', prompt)
    path = watch or (report.group(1) if report else None)
    return {'ticket': int(ticket.group(1)) if ticket else None, 'report': os.path.expanduser(path) if path else None}


def commit_of(cwd):
    """The commit a folder is at, or None."""
    try:
        done = subprocess.run(['git', '-C', cwd, 'rev-parse', '--verify', '--quiet', 'HEAD'], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() or None


def main(argv=None, notes=NOTES, prompt=None, clock=time.time):
    ap = argparse.ArgumentParser(prog='kf_agent_record.py', description=__doc__.splitlines()[0])
    ap.add_argument('name')
    ap.add_argument('--cwd', required=True)
    ap.add_argument('--job')
    ap.add_argument('--ticket', type=kf_state.ticket)
    ap.add_argument('--report')
    ap.add_argument('--watch')
    a = ap.parse_args(argv)
    found = from_prompt(sys.stdin.read() if prompt is None else prompt, watch=a.watch)
    record = {'name': a.name, 'job': a.job, 'ticket': a.ticket or found['ticket'],
              'report': os.path.expanduser(a.report) if a.report else found['report'], 'cwd': a.cwd,
              'started': kf_state.iso(clock()), 'commit': commit_of(a.cwd),
              'lead': os.environ.get('CLAUDE_CODE_SESSION_ID') if os.environ.get('HERDR_ENV') == '1' else None}
    write(notes, record)
    return 0


if __name__ == '__main__':
    sys.exit(main())
