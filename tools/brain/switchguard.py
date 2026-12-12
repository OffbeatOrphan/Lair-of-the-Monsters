"""The guard's part that keeps agents off Power Test's switch and its window (#885): only the owner's typed `/powertest on` or
`/powertest off` changes it, and only their own window says yes. appguard.py gives it each command as it reads it: the line's
variables in, the wrapper around it gone. Where the switch is kept is ownerallow.py's (names_it).

Refused: `powertest` or `powerswitch.py` with any word after it; Python code that uses powerswitch for more than asking which it
is (READS); and the owner's words typed into another session (herdr, tmux, an agent started with them). `powertest` alone, a file
written with the words in it, and a text that only mentions them pass.

Known limits, with appguard.py's: a script written to a file and then run, and the words put together when it runs.
"""
import os
import re

REFUSE = ("Only the owner turns Power Test on or off, with /powertest on or /powertest off typed by themselves, and only they answer its "
          'window. `powertest` alone says which it is. Is it in the way? Say so to the owner in the chat.')
PROGRAMS = ('powertest', 'powerswitch.py')
SHELLS = {'bash', 'sh', 'zsh', 'dash', 'ksh', 'fish', 'source', '.'}
WRAPPERS = {'env', 'command', 'exec', 'time', 'nohup', 'sudo', 'doas', 'timeout', 'nice', 'ionice', 'setsid', 'stdbuf', 'systemd-run', 'xargs', 'script'}
PYTHON = re.compile(r'(?:python|pypy)[\d.]*')
TYPERS = {'herdr', 'tmux', 'screen', 'claude', 'kf-agent', 'xdotool', 'ydotool', 'wtype'}  # what can type into a session, or start one with a prompt
# What code may use of powerswitch: the two questions. Taken out of the code, its name may not be left.
READS = re.compile(r'\bimport\s+powerswitch\b(?!\s*(?:as\b|,))|\bfrom\s+powerswitch\s+import\s+(?:state|was_off)(?:\s*,\s*(?:state|was_off))*\s*(?=$|[;\n])'
                   r'|\bpowerswitch\.(?:state|was_off)\b')
SWITCH = re.compile(r'\bpowerswitch\b')
KEYS = ('Space', 'Enter', 'C-m')  # tmux's names of keys
TYPED = re.compile(r'!?\s*(?:\S*/)?powertest\s+[\'"]?(?:on|off|typed|window)\b\S*(?:\s+\S+)?')  # the whole of what is typed, or of one command in it


def turns(words):
    """Whether `words` run the switch's program with something after it."""
    return len(words) > 1 and os.path.basename(words[0]) in PROGRAMS


def refusal(words, stdin=''):
    """REFUSE when the command `words`, which reads the heredoc `stdin`, turns the switch or opens its window; else None."""
    if not words:
        return None
    name = os.path.basename(words[0])
    if turns(words):
        return REFUSE
    for at, word in enumerate(words[1:], 1):  # `python3 -I powerswitch.py off`, `sh powertest off`, `systemd-run --user python3 ...`
        if os.path.basename(word) in PROGRAMS and turns(words[at:]) and runs(words[at - 1::-1]):
            return REFUSE
    if PYTHON.fullmatch(name):
        code = [words[i + 1] for i, word in enumerate(words[:-1]) if re.fullmatch(r'-[A-Za-z]*c', word)][:1]
        if any(SWITCH.search(READS.sub('', text)) for text in [*code, stdin]):
            return REFUSE
    if name in TYPERS:
        plain = [word for word in words[1:] if word not in KEYS]
        if any(first in ('powertest', '/powertest') and then in ('on', 'off') for first, then in zip(plain, plain[1:])):
            return REFUSE  # as words of their own: `tmux send-keys -t 3 /powertest Space off Enter`
        shell = words[1:3] == ['pane', 'run'] or name in ('tmux', 'screen')  # it may type at a shell's prompt: each command in it
        if any(TYPED.fullmatch(part.strip()) for text in plain for part in (re.split(r'[;&|\n]+', text) if shell else [text])):
            return REFUSE
    return None


def runs(before):
    """Whether the words before a program, the nearest first, run it: a shell, Python or a wrapper, with its
    options, settings (`A=1`) and numbers between (`timeout 9`)."""
    for word in before:
        if word.startswith('-') or re.fullmatch(r'\w+=.*|[\d.]+[smhd]?', word, re.S):
            continue
        return os.path.basename(word) in SHELLS | WRAPPERS or bool(PYTHON.fullmatch(os.path.basename(word)))
    return False
