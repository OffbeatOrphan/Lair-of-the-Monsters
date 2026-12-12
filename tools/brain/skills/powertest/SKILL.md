---
name: powertest
description: Says whether Power Test is on; `/powertest off` turns it off once you press Allow in the window; `/powertest on` turns it on again.
disable-model-invocation: true
---

# /powertest

The switch of Power Test (#885). Only the owner turns it, and no agent takes part: a hook (`UserPromptSubmit` in `.claude/settings.json`) answers what they typed before it reaches you.

So when you read this, **the hook did not answer**, or something else stood behind `/powertest` than `on`, `off` or nothing. Run nothing, change nothing, and don't look for another way to turn it. Tell the owner, in plain words:

- The switch did not answer here, so you can't say whether Power Test is on or off.
- What to type: `! powertest` shows which it is, `! powertest off` and `! powertest on` turn it. In a terminal window of their own it is the same without the `! `.
- If a notice or a window from `/powertest off` is still on their screen, Allow there still counts.

If that doesn't answer either, `powertest` itself is broken. Give them this line to copy, whole, into a terminal window of their own; it runs a version known to be good, and the notice and window come as always:

`d=$(mktemp -d) && git -C ~/code/KaijuFlow show 2c99ef7d15f7:tools/brain/powerswitch.py > "$d/powerswitch.py" && python3 -I "$d/powerswitch.py" off`
