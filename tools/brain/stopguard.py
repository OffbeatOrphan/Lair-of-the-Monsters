"""The guard's part that lets an agent stop only its own work (#822): the programs its own session started, and nothing else
on the Dell (owner, 2026-12-09, after one builder's `pkill -f 'kf-suite-lock npm run check'` stopped every session's check;
asked to be foolproof: when the guard cannot tell whether a stop could reach another session's program, it refuses it).
guard.py gives it each simple command, in order, after appguard.py, whose reading of the line it shares: the line's
variables, the wrappers before a command (`sudo`, `timeout`, `xargs`, `env`, `eval`, ...), a shell's `-c` text.

Refused, through every wrapper and shell the guard reads:
- A stop by name or pattern: `pkill`, `killall`, `killall5`, `skill`, `snice`, `xkill`.
"""
import os
import re

import appguard
import shellread

REFUSE = ("This could stop another session's program as well as your own: an agent stops only its own work, the programs its "
          'own session started (#822). Stop your own run by its PID (`kill <pid>` of a process your session started, `kill %1`, '
          '`kill $!`) or by its background task; for anything else, ask the owner.')

BY_NAME = {'pkill', 'killall', 'killall5', 'skill', 'snice', 'xkill'}  # each stops whatever its name or pattern matches
HELP = {'--help', '-h', '--version', '-V'}  # a stopping command's help page or version: it stops nothing
# A word on a line that may stop something: a shell fed from stdin, or a command only known when it runs, on such a line may be it.
STOP_WORD = re.compile(r'(?<![\w.-])(?:pkill|killall5?|skill|snice|xkill|kill|fuser|systemctl|herdr)(?![\w.-])')


class Own:
    """What is the session's own: `root`, the PID of the Claude process the hook runs for (what descends from it is the
    session's work; None: nothing is), and `session`, its session id. `proc` is where the processes are read."""

    def __init__(self, root=None, session=None, proc='/proc'):
        self.root, self.session, self.proc = root, session, proc


class Stop:
    """Judges the commands of one Bash call for a stop; `app` is appguard's reader of the same call (its variables)."""

    def __init__(self, app, own):
        self.app, self.own = app, own

    def refusal(self, command, cwd):
        """The sentence that refuses `command` (a shellread.Command) run from `cwd`, or None."""
        raw = command.reader.text[command.start:command.end]
        whole = command.reader.text
        call = appguard._Call(command.text, raw, cwd)
        written = appguard.raw_words(raw) if raw.strip() else []
        head = appguard.App.head(call)
        wrappers = [appguard.unquote(w) for w in written[:len(written) - len(head)]] if len(head) <= len(written) else []
        words = [self.app.expand(appguard.unquote(w)) for w in without_redirects(head)]
        if head and appguard.BLIND.search(head[0]) and STOP_WORD.search(whole):
            return REFUSE  # a command only known when it runs, on a line that may stop something
        for text in [w for w in wrappers if spaced(w)] + ([' '.join(words)] if words and spaced(words[0]) else []):
            refused = self.line(text, cwd)  # `env -S '<cmd>'`, `eval '<cmd>'`, `kf-suite-lock "<cmd>"`, `watch '<cmd>'`
            if refused:
                return refused
        return self.words(words, cwd, whole, bool(command.heredocs))

    def line(self, text, cwd):
        """The sentence that refuses the command line `text`, or None."""
        for command in shellread.commands(text)[0]:
            refused = self.refusal(command, cwd)
            if refused:
                return refused
        return None

    def words(self, words, cwd, whole, heredoc):
        """Judges a command from the word it runs, its wrappers gone."""
        name = os.path.basename(words[0]) if words else ''
        if name in appguard.SHELLS:
            kind, given = appguard.shell_input([name, *words[1:]])
            if kind == 'text' and given:
                return self.line(given, cwd)
            if kind == 'stdin' and not heredoc and STOP_WORD.search(whole):
                return REFUSE  # what it runs comes from a pipe or a here-string on a line that may stop something
            return None
        if words[1:] and set(words[1:]) <= HELP:
            return None
        if name in BY_NAME:
            return REFUSE
        return None


def without_redirects(written):
    """The words as written, without their redirects (`bash <<< 'x'`: `bash`)."""
    out, rest = [], list(written)
    while rest:
        word = rest.pop(0)
        redirect = appguard.REDIRECT.fullmatch(word)
        if not redirect:
            out.append(word)
        elif not redirect[2] and rest:
            rest.pop(0)
    return out


def spaced(word):
    """Whether `word` holds a command line of its own: blanks outside the `$( )` and backticks in it, which run as commands
    of their own."""
    out, i = '', 0
    while i < len(word):
        end = appguard._end(word, i) if word[i] == '`' or word[i:i + 2] in ('$(', '${') else None
        out, i = (out, end) if end else (out + word[i], i + 1)
    return bool(re.search(r'\s', out))
