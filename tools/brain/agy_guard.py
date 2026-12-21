"""Antigravity PreToolUse hook adapter for tools/brain/guard.py.

Antigravity invokes `.agents/hooks.json` hooks with camelCase JSON on stdin:
    {"toolCall": {"name": "run_command", "args": {"CommandLine": "..."}}, "cwd": "...", "conversationId": "..."}
and expects exit 0 with JSON on stdout: `{"decision": "deny", "reason": "..."}` to block or `{}` to allow.

This adapter translates Antigravity tool names and argument keys into guard.py's `refusal(tool, tool_input, cwd, own)`
so Gemini/Antigravity agents get the exact same secret-file, force-push, Version-publish, public-repo, stopguard,
testguard, and question-box protections as Claude Code's `.claude/settings.json`.

    python3 -I -m unittest discover -s tools/brain -p 'test_agy_guard.py'
"""
import json
import os
import signal
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import guard  # noqa: E402
import stopguard  # noqa: E402

TOOL_MAP = {
    'run_command': ('Bash', lambda a: {'command': a.get('CommandLine') or a.get('command') or ''}),
    'read_file': ('Read', lambda a: {'file_path': a.get('Path') or a.get('path') or a.get('AbsolutePath') or ''}),
    'view_file': ('Read', lambda a: {'file_path': a.get('AbsolutePath') or a.get('Path') or ''}),
    'edit_file': ('Edit', lambda a: {'file_path': a.get('Path') or a.get('TargetFile') or ''}),
    'write_file': ('Write', lambda a: {'file_path': a.get('Path') or a.get('TargetFile') or ''}),
    'replace_file_content': ('Edit', lambda a: {'file_path': a.get('TargetFile') or a.get('Path') or ''}),
    'multi_replace_file_content': ('MultiEdit', lambda a: {'file_path': a.get('TargetFile') or a.get('Path') or ''}),
    'write_to_file': ('Write', lambda a: {'file_path': a.get('TargetFile') or a.get('Path') or ''}),
    'grep_search': ('Grep', lambda a: {'path': a.get('SearchPath') or a.get('path') or ''}),
    'find_by_name': ('Grep', lambda a: {'path': a.get('SearchDirectory') or a.get('path') or ''}),
    'ask_question': ('AskUserQuestion', lambda a: a),
}


def decide(payload):
    """Returns {'decision': 'deny', 'reason': ...} when guard.py refuses the call, else {}."""
    call = payload.get('toolCall') or {}
    raw_name = (call.get('name') or '').strip()
    mapped = TOOL_MAP.get(raw_name)
    if not mapped:
        return {}
    tool, convert = mapped
    args = call.get('args') or {}
    if not isinstance(args, dict):
        args = {}
    cwd = payload.get('cwd') or (payload.get('workspacePaths') or [None])[0] or os.getcwd()
    session_id = payload.get('conversationId') or payload.get('session_id')
    message = guard.refusal(tool, convert(args), cwd, stopguard.Own.of_hook(session_id))
    if message:
        return {'decision': 'deny', 'reason': f'{message} {guard.DO_NOT_REWORD}'}
    return {}


def main():
    try:
        payload = json.load(sys.stdin)
    except (ValueError, AttributeError):
        print('{}')
        return 0
    signal.signal(signal.SIGALRM, guard._out_of_time)
    signal.alarm(guard.SECONDS)
    try:
        out = decide(payload if isinstance(payload, dict) else {})
    except Exception as e:  # noqa: BLE001
        out = {'decision': 'deny', 'reason': f'{guard.REFUSE_FAILED.format(type(e).__name__)} {guard.DO_NOT_REWORD}'}
    finally:
        signal.alarm(0)
    print(json.dumps(out))
    return 0


if __name__ == '__main__':
    sys.exit(main())
