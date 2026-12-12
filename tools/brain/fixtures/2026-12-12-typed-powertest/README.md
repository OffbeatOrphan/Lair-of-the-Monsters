# A typed `/powertest off`, Claude Code 2.1.346

What Claude Code hands a `UserPromptSubmit` hook on stdin when `/powertest off` is typed and a skill of that name is there (#885). Captured on 2026-12-12 in an empty trial folder with `claude -p "/powertest off"`; the hook ended with 2, so no model ran. The prompt arrives as typed, before the skill is put in its place. Not seen: the same from an open session, and `UserPromptExpansion`, which did not run as the first hook had stopped the prompt.

Scrubbed: `session_id`, `prompt_id`, `transcript_path` and `cwd` replaced, as in `2026-11-15-hook-payloads`. `test_powerswitch.py` feeds it to `powertest typed`.
