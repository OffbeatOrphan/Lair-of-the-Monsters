"""The guard's part that lets an agent stop only its own work (#822): the programs its own session started, and nothing else
on the Dell (owner, 2026-12-09, after one builder's `pkill -f 'kf-suite-lock npm run check'` stopped every session's check;
asked to be foolproof: when the guard cannot tell whether a stop could reach another session's program, it refuses it).
guard.py gives it each simple command, in order, after appguard.py, whose reading of the line it shares: the line's
variables, the wrappers before a command (`sudo`, `timeout`, `xargs`, `env`, `eval`, ...), a shell's `-c` text.

Refused, through every wrapper and shell the guard reads:
- A stop by name or pattern: `pkill`, `killall`, `killall5`, `skill`, `snice`, `xkill`.
"""
import os

import appguard

REFUSE = ("This could stop another session's program as well as your own: an agent stops only its own work, the programs its "
          'own session started (#822). Stop your own run by its PID (`kill <pid>` of a process your session started, `kill %1`, '
          '`kill $!`) or by its background task; for anything else, ask the owner.')

BY_NAME = {'pkill', 'killall', 'killall5', 'skill', 'snice', 'xkill'}  # each stops whatever its name or pattern matches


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
        call = appguard._Call(command.text, raw, cwd)
        head = [self.app.expand(appguard.unquote(w)) for w in appguard.App.head(call)]
        return self.words(head)

    def words(self, words):
        name = os.path.basename(words[0]) if words else ''
        if name in BY_NAME:
            return REFUSE
        return None

