"""The guard's part that lets an agent stop only its own work (#822): the programs its own session started, and nothing else
on the Dell (owner, 2026-12-09, after one builder's `pkill -f 'kf-suite-lock npm run check'` stopped every session's check;
asked to be foolproof: when the guard cannot tell whether a stop could reach another session's program, it refuses it).
guard.py gives it each simple command, in order, after appguard.py, whose reading of the line it shares: the line's
variables, the wrappers before a command (`sudo`, `timeout`, `xargs`, `env`, `eval`, ...), a shell's `-c` text.

As it reads each command, it also gives it to testguard.py, which refuses a full test run (#878).

Refused, through every wrapper and shell the guard reads (each wrapper's own options, read as getopt reads them: `time -p`,
`setsid -f`, `sudo -n`, `systemd-run --user`; and any stopping command among a wrapper's words is judged too), the programs
that run another (`nsenter`, `runuser`, `su -c`, `sg`, `pkexec`, `chroot`, `sshpass`, `flatpak-spawn`, ...), the package runners
(`npx`, `uv run`, `npm exec`, ..., the text of `npx -c '<cmd>'` too), a function's body (`f() { }`, `function f { }`), an alias's text and a `trap`'s:
- A stop by name, pattern or port: `pkill`, `killall`, `killall5`, `skill`, `snice`, `xkill`, `kill-port`, `fkill`.
- `kill` (bash's, `/bin/kill`) of a PID that is not the session's own: a descendant of the Claude process the hook runs for, or
  a process started with the session's id in its environment (`CLAUDE_CODE_SESSION_ID`: Claude Code gives it to every Bash
  call, and a program an earlier call left running with `&` keeps it once systemd takes it in), read from /proc at that moment
  (Own). A PID that cannot be read is not its own. Also `kill 0`, `kill -1`, any process group (`kill -- -<pgid>`), a kill
  with no PID, and a PID only known when it runs (`kill $(pgrep x)`, `kill $pid` set by a `$( )`, `pgrep x | xargs kill`, a
  name, a glob, a variable a loop, `read`, `mapfile`, `let` or `(( ))` binds again on the line). Its own without /proc: job
  specs (`kill %1`), the last background job (`$!`, a variable set to it on the line) and the shell itself (`$$`). `kill -l`
  lists signals, and `kill -0 <pid>` only asks whether a process is there: both pass. `prlimit --pid` that sets a limit is
  judged as a kill of that PID.
- `fuser -k`; `systemctl` (`--user` or not; grouped options read as getopt reads them: `-qs 9`) `stop`, `kill`, `restart`,
  `reload` and their like, `freeze`, `disable|mask --now`, of a unit that is not the session's own: one with processes, every
  one of them its own (a `kf-suite-...` scope its own `kf-suite-lock` started); a pattern, a unit only known when it runs, or
  one on another machine (`-H`, `-M`) is not. And what stops everything: `systemctl isolate|exit|poweroff|reboot|suspend|...`,
  `start|restart` of `exit.target`, `shutdown.target`, `poweroff.target` and their like, `--job-mode=isolate|flush|
  replace-irreversibly`, `shutdown`, `reboot`, `poweroff`, `halt`, `telinit`, `init <n>`, `loginctl kill-*|terminate-*`; the
  same asked of systemd or logind over D-Bus (`busctl`, `gdbus`, `dbus-send`: `StopUnit`, `KillUnit`, `Kill`, `TerminateUser`,
  `StartUnit` of such a target, ...); and a write to a cgroup's `cgroup.kill` or `cgroup.freeze`, or to /proc/sysrq-trigger
  (a redirect, `tee`, `dd of=`, ...). Reading a unit (`status`, `show`, `list-units`) passes.
- herdr: `pane close`, `tab close`, `agent send-keys` and `pane send-keys` (Escape or Ctrl-C stops an agent), and text typed by
  `pane run`, `pane send-text` or `agent prompt` that holds a control key (Ctrl-C, Ctrl-Z, Escape, ...) or a line that ends a
  shell or a Claude (`exit`, `/exit`, `/quit`, `logout`), aimed at a pane that is not the session's own: its own pane, or a
  helper's that it started (`kf-agent`'s record names the session as its lead; rules.md, "Finished agents' panes close at
  once"); a tab or a workspace (`worktree remove --workspace`), only when every pane in it is. herdr is read when such a
  command comes; a pane it does not list, or herdr not read, is not its own. Text `pane run` or `pane send-text` types into
  any pane is judged as a command line too. Always: `workspace close`, `session stop|delete`, `server stop`, `update
  --handoff`, and a command for another herdr session or machine (`--session`, `--remote`).
- On the ThinkPad's test machine (`ssh <host> '<cmd>'`, ssh's options before or after the host until `--`, `autossh`, `rsh`,
  `mosh`, a heredoc, here-string or pipe into ssh, `kf-remote-test <rev> -- <cmd>`): the same forms, judged as on a machine
  where no PID, unit or pane can be read, so only the shell's own (`kill %1`, `kill $!`) pass. A slot's own run there cannot
  be told from another's: an agent stops its run by stopping its own `kf-remote-test` here, which stops the run there too.
  Not judged for stops: the command of a diagnosing agent's probe (`kf-long-test --probe ... -- <cmd>`), which may stop what it
  started; only a full test run is looked for in it.
  Also `ssh -O exit|stop` in any place, which ends a connection other commands may share.
- A program's code (`python3 -c`, `-Ic`, `-c'...'`, `node -e|-pe|--eval=`, `perl -lne`, `php -r`, an awk program, `gdb -ex`;
  a heredoc, here-string, `<( )` or pipe it reads) that names a way to stop a process (`os.kill`, `process.kill`, `killpg`,
  `posix_kill`, `pkill`, `SIGTERM`, ...): the guard cannot read which PIDs it means.
Refused at once as cases to ask the owner about (owner, 2026-12-09; nothing waits): stopping a container (`docker|podman
stop|kill|restart|pause|rm -f`, as `container <verb>` too, `docker compose down|stop|kill|restart|rm|pause`,
`docker-compose`), closing a terminal session (`tmux kill-*`, `respawn-pane -k`, `screen -X quit|kill`), and, on any line, a
command whose name is only known when it runs: `$cmd args`, `"$PY" -m x`, `${k}ill`, `$(which x) ...`, `eval "$x"`, a shell
given text that is all one substitution or variable (`bash -c "$(cat x)"`, `bash -c "$x"`, `source <(...)`) or fed from a
pipe (`... | base64 -d | bash`, `curl ... | sh`, `... | ssh vm bash`), a program given code that is all one substitution
or variable, or a `<( )` file (`python3 -c "$code"`, `node -e "$(cat x.js)"`, `python3 <(curl x)`; refused when its code
names a stop), and `unbuffer $cmd` (`unbuffer` is read as a wrapper, appguard.py). A program whose own name is written out passes
whatever its folder (`"$(git rev-parse --show-toplevel)"/tools/brain/kf-wait-agent`), and a variable the line sets plainly
is read (`p=pkill; $p x` is a stop by name). The refusal (REFUSE_ASK) is given only when nothing else in the call is refused,
and names `kf-ask-allow "<why>" -- '<the whole call>'` (askallow.py), which asks the owner without waiting; their Allow lets
that exact call through once, from that session, within ALLOWED_MINUTES (ownerallow.py; guard.check_command). Reading
(`docker ps`, `docker logs`, `tmux ls`) asks nothing.
Reading processes always passes: `ps`, `pgrep` alone, `top`, `pidof`, /proc, `systemctl status`, `herdr pane read`, a search
for a stop's name (`git ls-files | xargs grep -n kill`). What the tools do in their own code (kf-merge, kf-pretest,
kf-suite-lock stopping their children, brainrun's stop of the everyday copy, testbed.py) is unchanged: the guard sees only
an agent's commands. A fault here refuses the call (guard.py).

Known limits (a guardrail against slips, not a sandbox); what cannot be judged from a command's text:
- a program or script run from a file that stops processes (`python3 x.py`, `bash x.sh`, `make`, `gdb -x file`), and a
  function or alias a shell's start-up file gives a harmless name;
- a name built at run time inside a program's code (`'kil' + 'l'`), a file only known when it runs given to a shell (`bash
  "$f"`), and a variable the hook's own environment holds read as the agent's shell would (`$SHELL -c '...'`);
- a stop run later or by another program's own setting: `crontab`, `at`, sed's `e` command, a git alias or pager (`git -c
  alias.x='!pkill x' x`, `GIT_PAGER`, `PAGER`), what `xargs` or `parallel` is given as its command on stdin;
- a PID that ends and is given to another program between the guard's look and the kill (a moment);
- a program the session started that left its family and does not hold the session's id in its environment (started with
  `env -i`, by `systemd-run --user` without `--scope`, a daemon, or before a change of the session's id) is not counted as its
  own: its stop is refused, the safe side;
- a helper whose `kf-agent` record names no lead (started outside herdr, or before #674) cannot be closed by its lead through
  herdr: `kf-close-panes` closes it, or the owner;
- not judged: a stop inside a container (`docker exec <c> kill 1`), `docker compose up` recreating a container, `zellij`,
  `tmux send-keys C-c` into another tmux session, `systemctl set-property` (a lower memory limit can stop a unit), and a
  prompt that asks another pane's agent in words to stop (`herdr agent prompt <pane> 'please stop'`);
- code given to a program through a pipe (`curl x | python3`) is judged only for a stop's name in it: it does not ask, as a
  shell fed a pipe does;
- the owner's window and its Allow: askallow.py's known limits;
- a program's inline code that only names a stop (a `python3 - <<EOF` that edits a file holding `kill`) is refused too: such
  an edit is made with the Edit tool;
- the Edit or Write tool changing the guard, and sessions started outside this repo, which have no guard.

    python3 -I -m unittest discover -s tools/brain -p 'test_stopguard.py'
"""
import functools
import json
import os
import re
import shlex
import subprocess

import appguard
import shellread
import testguard

REFUSE = ("This could stop another session's program as well as your own: an agent stops only its own work, the programs its "
          'own session started (#822). Stop your own run by its PID (`kill <pid>` of a process your session started, `kill %1`, '
          '`kill $!`) or by its background task; for anything else, ask the owner.')

# What needs the owner's yes (owner, 2026-12-09), by kind: refused at once; the agent may ask with kf-ask-allow (askallow.py).
ASKED = {'container': 'Stopping a container', 'terminal': 'Closing a terminal session',
         'unseen': "A command whose name is only known when it runs (the guard cannot see what it will run)"}
REFUSE_ASK = ("{what} needs the owner's yes (owner, 2026-12-09), so the guard refuses it at once. To ask the owner, run:\n"
              '  kf-ask-allow "<what you want to do and why, in plain words>" -- {command}\n'
              'Nothing waits for the answer: carry on with other work meanwhile. If the owner allows it, you are told in this '
              'pane; then run this exact command again, once, within {minutes} minutes.{plainly}')
PLAINLY = (' The other way named here: write the command out plainly. Writing it so, its program by its own name, so the guard can '
           'read it, is not a rewording.')
ALLOWED_MINUTES = 10  # an Allow lets the exact command through once, within this time (ownerallow.py)
CONTAINERS = {'docker', 'podman'}
COMPOSES = {'docker-compose', 'podman-compose'}
DOCKER_VALUES = {'-c', '--context', '-H', '--host', '--config', '-l', '--log-level', '--tlscacert', '--tlscert', '--tlskey', '--connection',
                 '--url', '--identity', '--root', '--runroot', '--storage-driver', '--cgroup-manager', '--events-backend', '--module'}
COMPOSE_VALUES = {'-f', '--file', '-p', '--project-name', '--profile', '--env-file', '--project-directory', '--ansi', '--parallel',
                  '--progress'}
CONTAINER_STOPS = {'stop', 'kill', 'restart', 'pause'}  # and `rm -f`
COMPOSE_STOPS = {'down', 'stop', 'kill', 'restart', 'rm', 'pause'}
BY_NAME = {'pkill', 'killall', 'killall5', 'skill', 'snice', 'xkill', 'kill-port', 'fkill'}  # each stops whatever its name, pattern or port matches
# Programs that run the command named after their own options (`nsenter -t 1 -m <cmd>`, `sshpass -p x ssh ...`): every word
# that names a command judged here is judged as the command, whatever options come before it.
RUN_ANOTHER = {'nsenter', 'runuser', 'pkexec', 'chroot', 'flatpak-spawn', 'sshpass', 'firejail', 'bwrap', 'schroot', 'su', 'sg',
               'cgexec', 'numactl', 'catchsegv', 'valgrind', 'faketime', 'proxychains', 'proxychains4', 'torsocks', 'ltrace'}
TEXT_RUNNERS = {'su', 'runuser', 'sg'}  # and a command line given with `-c` (sg's: its second word too)
# Programs that run a package's command or a program (`npx tsx -e ...`, `uv run python -c ...`): such a word is judged unless
# it is an option's value (`npm test -- --grep kill`).
RUNNERS = {'uv', 'uvx', 'npx', 'npm', 'pnpm', 'pnpx', 'yarn', 'bunx', 'poetry', 'pipx', 'pdm', 'hatch', 'rye', 'corepack'}
CALLERS = {'npx', 'npm'}  # these give the text of `-c` or `--call` to a shell (`npx -c '<cmd>'`)
KILL_LISTS = {'-l', '-L', '--list', '--table'}  # `kill -l`: the signals, nothing stopped
# What only the shell that runs the kill has, so is always its own: a job (`%1`, `%%`, `%vim`), the last background job, itself.
SHELLS_OWN = re.compile(r'%(?:[%+-]|\d+|\??[^\s$`*?\[{]+)?|\$!|\$\{!\}|\$\$|\$\{\$\}|\$\{?BASHPID\}?')
EVERYTHING = {'shutdown', 'reboot', 'poweroff', 'halt', 'telinit'}  # each stops every program on the Dell
SYSTEMCTL_STOPS = {'stop', 'kill', 'restart', 'try-restart', 'reload', 'reload-or-restart', 'try-reload-or-restart', 'force-reload',
                   'condrestart', 'condreload', 'condstop', 'freeze'}  # of the units named
SYSTEMCTL_NOW = {'disable', 'mask'}  # with --now they stop the units too
SYSTEMCTL_ALL = {'isolate', 'exit', 'poweroff', 'reboot', 'halt', 'kexec', 'soft-reboot', 'suspend', 'hibernate', 'hybrid-sleep',
                 'suspend-then-hibernate', 'sleep', 'emergency', 'rescue', 'default', 'switch-root'}  # every unit, or the machine
SYSTEMCTL_VALUES = {'-s', '--signal', '-H', '--host', '-M', '--machine', '-t', '--type', '-p', '--property', '--kill-whom',
                    '--kill-value', '--what', '--root', '--image', '-n', '--lines', '-o', '--output', '--job-mode', '--state',
                    '--preset-mode', '--message', '--when', '--drop-in', '--timestamp', '--check-inhibitors'}
ELSEWHERE = re.compile(r'(?:-[HM]|--(?:host|machine))(?:=.*)?', re.S)  # a unit on another machine or container (as options are kept: `-H=x`)
SYSTEMCTL_STARTS = {'start', 'restart', 'try-restart', 'reload-or-restart', 'try-reload-or-restart', 'condrestart', 'enqueue-marked-jobs'}
# Targets whose start stops every unit, or the machine: `start exit.target` is `systemctl exit`.
ALL_TARGETS = {'exit', 'poweroff', 'reboot', 'halt', 'kexec', 'soft-reboot', 'shutdown', 'final', 'rescue', 'emergency', 'sleep',
               'suspend', 'hibernate', 'hybrid-sleep', 'suspend-then-hibernate', 'ctrl-alt-del', 'initrd-switch-root', 'umount'}
UNIT_TYPES = ('.service', '.scope', '.socket', '.timer', '.target', '.slice', '.mount', '.automount', '.swap', '.path', '.device')
HERDR_CLOSES = {('pane', 'close'), ('tab', 'close'), ('agent', 'send-keys'), ('pane', 'send-keys')}
HERDR_TYPES = {('pane', 'run'), ('pane', 'send-text'), ('agent', 'prompt')}  # text typed into a pane: judged, and its control keys
ENDS = re.compile(r'(?m)^\s*/?(?:exit|quit|logout)\b')  # a line that ends a pane's shell or its Claude
HERDR_ALL = {('workspace', 'close'), ('session', 'stop'), ('session', 'delete'), ('server', 'stop')}  # every session's panes
RECORDS = '~/kaijuflow-notes/agents'  # kf_agent_record.py's folder, written out: a guard that cannot start refuses every call
SESSION_VARIABLE = 'CLAUDE_CODE_SESSION_ID'  # Claude Code puts the session's id in every Bash call's environment
SECONDS = 5  # for one answer of herdr; the guard has 20 in all
REMOTES = {'ssh', 'autossh', 'rsh', 'mosh', 'kf-remote-test'}  # what they run is run on another machine
SSH_VALUES = set('-B -b -c -D -E -e -F -I -i -J -L -l -m -O -o -p -Q -R -S -W -w'.split())  # ssh's options that take a value
# A program given its code on the line, by each program's letters read as getopt reads them (`python3 -Ic`, `perl -lne`,
# `node -pe`, `-c'...'`): (the letters whose value is code, the letters whose value is something else). Its value is the rest
# of the word, else the next word.
CODE_LETTERS = {'python': ('c', 'WXQ'), 'pypy': ('c', 'WXQ'), 'node': ('ep', 'rC'), 'nodejs': ('ep', 'rC'), 'tsx': ('ep', 'rC'),
                'ts-node': ('ep', 'rC'), 'bun': ('e', 'r'), 'deno': ('', ''), 'perl': ('eE', 'FIMmx'), 'ruby': ('e', 'rICF'),
                'php': ('rBRE', 'dcz'), 'lua': ('e', 'l'), 'tclsh': ('', ''), 'pwsh': ('c', 'f')}
CODE_LONG = {'--eval', '--print', '--command', '-Command', '-command', '--source'}  # `node --eval=...`, `pwsh -Command ...`
LONG_VALUES = {'--require', '--import', '--loader', '--experimental-loader', '--conditions', '--input-type', '--title', '-File', '-file'}
NO_STDIN = {'--test', '--version', '--help', '-V', '-h'}  # a program with no file still reads no code from stdin
STDIN_FILES = {'-', '/dev/stdin', '/dev/fd/0', '/proc/self/fd/0'}
AWKS = {'awk', 'gawk', 'mawk', 'nawk'}  # their first word that is no option is the program
AWK_VALUES = set('-v -F -f -i -l -E -e --assign --field-separator --file --include --load --exec --source'.split())
KILL_FILES = {'cgroup.kill', 'cgroup.freeze', 'sysrq-trigger'}  # writing them stops every process of a cgroup, or the machine
WRITERS = {'tee', 'dd', 'cp', 'install', 'sponge', 'truncate', 'mv', 'ln'}  # what writes a file named in its words
DBUS = {'busctl', 'gdbus', 'dbus-send', 'qdbus', 'qdbus6', 'dbus'}
DBUS_STOPS = re.compile(r'(?:^|\.)(?:Stop|Kill|Restart|TryRestart|ReloadOrRestart|ReloadOrTryRestart|Freeze|QueueSignal|Enqueue|Exit'
                        r'|Reboot|PowerOff|Halt|KExec|SoftReboot|SwitchRoot|Suspend|Hibernate|HybridSleep|Sleep|Terminate)\w*$')
DEBUGGERS = {'gdb', 'lldb'}  # what they run is in their own words (`-ex 'call kill(...)'`)
KILL_CODE = re.compile(r'(?<![A-Za-z0-9])(?:kill\w*|pkill|killall5?|send_signal|terminate|pidfd_send_signal'
                       r'|SIG(?:TERM|KILL|INT|HUP|QUIT|STOP|ABRT))\b', re.I)  # `posix_kill`, `pthread_kill` too
HELP = {'--help', '-h', '--version', '-V'}  # a stopping command's help page or version: it stops nothing
# Words on a line that may stop something (may_stop): a shell fed from stdin, or a command only known when it runs, on such a line
# may be it. The stopping commands anywhere; the verbs that stop only where a command they stop through is named on the line
# (`gh issue close 5` and `echo stop` are no stop; `S=systemctl; $S stop x` is). Their mere names are no stop: `herdr agent list`.
STOP_WORD = re.compile(r'(?<![\w.-])(?:pkill|killall5?|skill|snice|xkill|kill-port|fkill|kill|fuser|shutdown|reboot|poweroff|halt'
                       r'|telinit)(?![\w.-])')
STOP_VERB = re.compile(r'(?<![\w.-])(?:stop|close|restart|send-keys|send-text|isolate|freeze|exit|down|rm|pause|quit|kill'
                       r'|(?:kill|terminate)-\w+|killp|killw|-X)(?![\w.-])')
VERB_OF = re.compile(r'(?<![\w.-])(?:systemctl|herdr|loginctl|docker|podman|docker-compose|podman-compose|tmux|screen)(?![\w.-])')


class Own:
    """What is the session's own: `root`, the PID of the Claude process the hook runs for (what descends from it is the
    session's work; None: nothing is), and `session`, its session id. `proc` is where the processes are read."""

    @classmethod
    def of_hook(cls, session=None):
        """The session's own as the hook sees it: its Claude process found among the hook's own parents, and its session id
        (the call's, else Claude Code's own variable)."""
        return cls(root=claude_process(os.getppid()), session=session or os.environ.get(SESSION_VARIABLE),
                   pane=os.environ.get('HERDR_PANE_ID'))

    @classmethod
    def elsewhere(cls):
        """Another machine's: no PID, unit or pane of it can be read from here, so none is the session's own."""
        return cls(root=None, session=None, proc=os.devnull, panes=[], leads={})

    def __init__(self, root=None, session=None, proc='/proc', panes=None, leads=None, pane=None):
        """`panes` (herdr's, as herdr() gives them) and `leads` ({a helper's name: its lead's session}) are read when needed
        unless given."""
        self.root, self.session, self.proc = root, session, proc
        self.read_panes, self.leads, self.pane = panes, leads, pane  # pane: the session's own herdr pane, when known

    @staticmethod
    def herdr():
        """herdr's panes now: [{'pane_id', 'tab_id', 'session': its agent's session id, 'name': its agent's name}]; None
        when herdr cannot be read."""
        def ask(*command):
            done = subprocess.run(['herdr', *command], capture_output=True, text=True, timeout=SECONDS, stdin=subprocess.DEVNULL)
            return json.loads(done.stdout)['result'] if done.returncode == 0 else None
        try:
            panes, agents = ask('pane', 'list'), ask('agent', 'list')
            names = {a['pane_id']: a.get('name') for a in agents['agents']}
            return [{'pane_id': p['pane_id'], 'tab_id': p.get('tab_id'), 'session': (p.get('agent_session') or {}).get('value'),
                     'name': names.get(p['pane_id']), 'workspace_id': p.get('workspace_id')} for p in panes['panes']]
        except TimeoutError:  # the guard's own clock (an OSError too): it refuses the call
            raise
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            return None

    def panes(self):
        if self.read_panes is None:
            self.read_panes = self.herdr() or []
        return self.read_panes

    def lead_of(self, name):
        """The session that started the helper `name` with `kf-agent` (its record's lead), or None."""
        if self.leads is not None:
            return self.leads.get(name)
        try:
            with open(os.path.join(os.path.expanduser(RECORDS), re.sub(r'[^A-Za-z0-9._-]', '_', name) + '.json'), encoding='utf-8') as f:
                return json.load(f).get('lead')
        except (OSError, ValueError, AttributeError):
            return None

    def pane_is_own(self, target):
        """Whether the herdr pane `target` (its id, or its agent's name) is the session's own or a helper's it started."""
        found = [p for p in self.panes() if target in (p['pane_id'], p['name'])]
        return bool(self.session and found) and all(
            p['session'] == self.session or p['name'] and self.lead_of(p['name']) == self.session for p in found)

    def tab_is_own(self, tab):
        panes = [p['pane_id'] for p in self.panes() if p['tab_id'] == tab]
        return bool(panes) and all(self.pane_is_own(p) for p in panes)

    def where(self):
        """The session's herdr pane and its agent's name, as the owner's box names it."""
        pane = self.pane or next((p['pane_id'] for p in self.panes() if self.session and p['session'] == self.session), None)
        name = next((p['name'] for p in self.panes() if p['pane_id'] == pane and p['name']), None) if pane else None
        return (f'pane {pane}' + (f' ({name})' if name else '')) if pane else 'a pane herdr does not list'

    def workspace_is_own(self, workspace):
        """Whether herdr's workspace has panes, every one of them the session's own or a helper's it started."""
        panes = [p['pane_id'] for p in self.panes() if (p.get('workspace_id') or p['pane_id'].partition(':')[0]) == workspace]
        return bool(panes) and all(self.pane_is_own(p) for p in panes)

    def started_by_session(self, pid):
        """Whether the process `pid` was started with this session's id (`CLAUDE_CODE_SESSION_ID`) in its environment, read now
        from /proc (only the same user's processes can be read)."""
        if not self.session:
            return False
        try:
            with open(os.path.join(self.proc, str(pid), 'environ'), 'rb') as f:
                return f'{SESSION_VARIABLE}={self.session}'.encode() in f.read().split(b'\0')
        except OSError:
            return False

    def parent(self, pid):
        """The PID of `pid`'s parent, read now; None when it cannot be read."""
        try:
            with open(os.path.join(self.proc, str(pid), 'stat'), encoding='utf-8', errors='replace') as f:
                return int(f.read().rpartition(')')[2].split()[1])  # the name, in ( ), may hold blanks and ')'
        except (OSError, ValueError, IndexError):
            return None

    def unit_is_own(self, unit):
        """Whether the systemd unit `unit` has processes now, every one of them the session's own (read from /proc)."""
        if not re.fullmatch(r'[\w:.@-]+', unit):
            return False  # a pattern, or a name only known when it runs
        unit = unit if unit.endswith(UNIT_TYPES) else unit + '.service'
        pids = []
        try:
            entries = [e for e in os.listdir(self.proc) if e.isdigit()]
        except OSError:
            return False
        for pid in entries:
            try:
                with open(os.path.join(self.proc, pid, 'cgroup'), encoding='utf-8', errors='replace') as f:
                    groups = f.read()
            except OSError:
                continue  # gone since
            if any(unit in (line.split(':', 2) + ['', ''])[2].split('/') for line in groups.splitlines()):  # id:controllers:path
                pids.append(int(pid))
        return bool(pids) and all(self.is_own(pid) for pid in pids)

    def is_own(self, pid):
        """Whether the process `pid` descends from the session's Claude process (the Claude process itself does not), or was
        started with the session's id in its environment: Claude Code starts each Bash call so, and a program one call left
        running (`sleep 600 &`) keeps it when its shell ends and systemd takes it in."""
        if pid <= 1 or pid == self.root:
            return False
        if self.started_by_session(pid):
            return True
        if not self.root:
            return False
        seen = set()
        while pid > 1 and pid not in seen:
            seen.add(pid)
            pid = self.parent(pid)
            if pid is None:
                return False
            if pid == self.root:
                return True
        return False


class Stop:
    """Judges the commands of one Bash call for a stop; `app` is appguard's reader of the same call (its variables)."""

    def __init__(self, app, own, around='', asks=None, tests_only=False):
        """`around`: the lines a command line judged here stands in (`echo 'x' | ssh vm bash`: what that bash reads).
        `tests_only`: only a full test run is refused (line)."""
        self.app, self.own, self.around, self.tests_only = app, own, around, tests_only
        self.strings = []  # the here-strings of the command being judged
        self.asks = [] if asks is None else asks  # [(kind, its words, on another machine)]: what needs the owner's yes (ASKED)

    def refusal(self, command, cwd):
        """The sentence that refuses `command` (a shellread.Command) run from `cwd`, or None."""
        raw = command.reader.text[command.start:command.end]
        whole = f'{command.reader.text}\n{self.around}'
        unknown = dict.fromkeys(rebound(whole))  # set again by a loop or `read`: only known when it runs, whatever it was before
        call = appguard._Call(command.text, raw, cwd)
        written = appguard.raw_words(raw) if raw.strip() else []
        head = appguard.App.head(call)
        wrappers = [appguard.unquote(w) for w in written[:len(written) - len(head)]] if len(head) <= len(written) else []
        words = [self.app.expand(appguard.unquote(w), unknown) for w in without_redirects(head)]
        around = {os.path.basename(w) for w in wrappers}
        for option, to in zip(wrappers, wrappers[1:] + ['']):  # `env -C <folder> <cmd>`, `sudo -D <folder> <cmd>`: it runs there
            if option == '-C' and 'env' in around or option == '-D' and 'sudo' in around or option.partition('=')[0] == '--chdir':
                cwd = os.path.normpath(os.path.join(cwd, os.path.expanduser(self.app.expand(option.partition('=')[2] or to))))
        if words and unseen_name(words[0]):
            return self.ask('unseen', [raw.strip()])  # a command only known when it runs: the owner's yes (owner, 2026-12-09)
        self.strings = here_strings(written)  # its here-strings: a heredoc's body guard.py judges itself
        heredocs = [h.body for h in command.heredocs] + self.strings  # what it reads on stdin, as written
        if any(os.path.basename(self.app.expand(to)) in KILL_FILES for to in written_to(written)):
            return REFUSE  # `echo 1 > .../cgroup.kill`: every process in that cgroup
        for at in hidden(wrappers):  # `time -p pkill x`: a stop a wrapper's option the guard misreads would hide
            refused = self.words([self.app.expand(appguard.unquote(w), unknown) for w in without_redirects(written[at:])], cwd, whole, heredocs)
            if refused:
                return refused
        for text in [w for w in wrappers if spaced(w)] + ([' '.join(words)] if words and spaced(words[0]) else []):
            refused = self.line(text, cwd, whole)  # `env -S '<cmd>'`, `eval '<cmd>'`, `kf-suite-lock "<cmd>"`, `watch '<cmd>'`
            if refused:
                return refused
        return self.words(words, cwd, whole, heredocs)

    def line(self, text, cwd, around, own=None, tests_only=False):
        """The sentence that refuses the command line `text`, which stands in the lines `around`, or None. `own`: another
        machine's (Own.elsewhere), else the session's. `tests_only`: only a full test run in it is refused, no stop."""
        tests_only = tests_only or self.tests_only
        inner = Stop(self.app, own or self.own, around, [] if tests_only else self.asks, tests_only)
        for command in shellread.commands(text)[0]:
            refused = inner.refusal(command, cwd)
            if refused and (refused.startswith(testguard.REFUSE) or not tests_only):
                return refused
            written = [appguard.unquote(w) for w in appguard.raw_words(command.text)]
            if written[:1] == ['cd'] and written[1:2] not in ([], ['-']):  # what follows runs there
                cwd = os.path.normpath(os.path.join(cwd, os.path.expanduser(self.app.expand(written[1]))))
        return None

    def words(self, words, cwd, whole, heredocs):
        """Judges a command from the word it runs, its wrappers gone; `heredocs`: the text of those it reads."""
        name = os.path.basename(words[0]) if words else ''
        refused = testguard.refusal(words, self.app.folder(cwd))  # a full test run, which is GitHub's (#878)
        if refused:
            return refused
        if name in RUN_ANOTHER or name in RUNNERS:
            for at in range(1, len(words)):
                if judged(words[at]) and not (name in RUNNERS and words[at - 1].startswith('-') and words[at - 1] != '--'):
                    refused = self.words(words[at:], cwd, whole, heredocs)
                    if refused:
                        return refused
            if name in CALLERS:
                given = [w for o, w in zip(words, words[1:]) if o in ('-c', '--call')]
                for text in given + [w.partition('=')[2] for w in words if w.startswith('--call=')]:
                    refused = self.line(text, cwd, whole)
                    if refused:
                        return refused
            if name in TEXT_RUNNERS:
                given = [w for o, w in zip(words, words[1:]) if re.fullmatch(r'-[a-zA-Z]*c|--(?:session-)?command', o)]
                given += [w.partition('=')[2] for w in words if w.startswith(('--command=', '--session-command='))]
                given += [w for w in words[2:] if not w.startswith('-')] if name == 'sg' else []
                for text in given:
                    refused = self.line(text, cwd, whole)
                    if refused:
                        return refused
            return None
        if name in appguard.SOURCES:
            kind, given = appguard.shell_input([name, *words[1:]]) if name in appguard.SHELLS else ('file', (words[1:] or [''])[0])
            if kind in ('text', 'file') and given and (given.startswith('<(') or kind == 'text' and RUN_TIME.fullmatch(given)):
                return self.ask('unseen', words)  # what it runs is only known when it runs: `bash -c "$(cat x)"`, `source <(...)`
            kind = 'stdin' if kind == 'file' and given in STDIN_FILES else kind
            if kind == 'text' and given:
                return self.line(given, cwd, whole)
            for text in self.strings if kind == 'stdin' else []:
                refused = self.line(text, cwd, whole)
                if refused:
                    return refused
            if kind == 'stdin' and not heredocs:
                return self.ask('unseen', words)  # what it runs comes from a pipe: `... | base64 -d | bash`, `curl ... | sh`
            return None
        if name == 'kf-long-test' and '--' in words:  # a diagnosing agent's probe: it may stop what it started, on the test machine
            return self.line(' '.join(words[words.index('--') + 1:]), cwd, whole, tests_only=True)
        if name in REMOTES:
            return self.remote(name, words[1:], cwd, whole, heredocs)
        if name in WRITERS and any(os.path.basename(w.partition('=')[2] if w.startswith('of=') else w) in KILL_FILES for w in words[1:]):
            return REFUSE  # `tee .../cgroup.kill`: every process in that cgroup
        if name in DBUS and (any(DBUS_STOPS.search(w) for w in words[1:]) or any(re.match(r'(?:.*\.)?Start', w) for w in words[1:])
                             and any(re.sub(r'\.target$', '', w) in ALL_TARGETS for w in words[1:])):
            return REFUSE  # systemd or logind told to stop a unit, a session or the machine
        if name == 'prlimit':
            return self.prlimit(words[1:])
        if name == 'alias':
            for value in [w.partition('=')[2] for w in words[1:] if '=' in w]:
                refused = self.line(value, cwd, whole)
                if refused:
                    return refused
            return None
        if re.sub(r'[\d.]+$', '', name) in appguard.PROGRAMS or name in DEBUGGERS:
            code, stdin = program_code(name, words[1:])
            given = code
            code = code + (heredocs if stdin else [])
            if any(KILL_CODE.search(c) for c in code) or stdin and not heredocs and KILL_CODE.search(whole):
                return REFUSE  # its code, or what a pipe gives it on a line that names a stop
            if any(c.startswith('<(') or RUN_TIME.fullmatch(c) for c in given):
                return self.ask('unseen', words)  # its code is only known when it runs: `python3 -c "$code"`, `node -e "$(cat x)"`
            return None
        if name == 'trap' and words[1:] and not words[1].startswith('-'):
            return self.line(words[1], cwd, whole)
        if words[1:] and set(words[1:]) <= HELP:
            return None
        if name in BY_NAME:
            return REFUSE
        if name == 'kill':
            return self.kill(words[1:])
        if name == 'fuser' and any(re.fullmatch(r'-[a-zA-Z]*k[a-zA-Z]*|--kill', w) for w in words[1:]):
            return REFUSE
        if name == 'systemctl':
            return self.systemctl(words[1:])
        if name == 'herdr':
            return self.herdr(words[1:], cwd)
        if name == 'tmux':
            for text in [v for o, v in zip(words, words[1:]) if o == '-c']:  # `tmux -c '<cmd>'` runs it in a shell
                refused = self.line(text, cwd, whole)
                if refused:
                    return refused
        if name in CONTAINERS and stops_container(words[1:]) or name in COMPOSES and stops_compose(words[1:]):
            return self.ask('container', words)
        if name == 'tmux' and closes_tmux(words[1:]) or name == 'screen' and closes_screen(words[1:]):
            return self.ask('terminal', words)
        if name in EVERYTHING or name == 'init' and words[1:]:
            return REFUSE
        if name == 'loginctl' and any(re.match(r'(?:kill|terminate)-|poweroff|reboot|halt|suspend|hibernate', w) for w in words[1:]):
            return REFUSE
        return None

    def remote(self, name, args, cwd, whole, heredocs):
        """`ssh <host> [<cmd>]` or `kf-remote-test <rev> -- <cmd>`: what runs on the other machine, judged as there."""
        if name == 'kf-remote-test':
            texts = [' '.join(args[args.index('--') + 1:])] if '--' in args else []
        else:
            host, rest, ended, i = None, [], False, 0
            while i < len(args):  # ssh reads its options after the host too, until a `--` (ssh.c: `goto again`)
                arg = args[i]
                if not ended and arg == '--':
                    ended, i = True, i + 1
                elif not ended and re.match(r'-.', arg):
                    value, i = ssh_value(name, arg, args[i + 1:i + 2]), i + 1
                    if value is not None and value[1]:
                        i += 1  # the value is the next word
                    if value is not None and value[0] == '-O' and value[2] in ('exit', 'stop'):
                        return REFUSE  # ends the shared connection under every command that uses it
                elif host is None:
                    host, i = arg, i + 1
                else:
                    rest = args[i:]
                    break
            texts = [' '.join(rest)] if rest else heredocs
            if not rest and not heredocs and may_stop(whole):
                return REFUSE  # a shell there fed from a pipe, on a line that may stop something
        for text in texts:
            refused = self.line(text, cwd, whole, Own.elsewhere())
            if refused:
                return refused
        return None

    def herdr(self, args, cwd):
        """`herdr <args>`: closing or interrupting a pane refused unless it is the session's own (or its helper's)."""
        elsewhere, rest = False, list(args)
        while rest and rest[0].startswith('-'):
            option = rest.pop(0)
            if re.fullmatch(r'--(?:session|machine|remote)(?:=.*)?', option, re.S):
                elsewhere = True
                rest = rest[1:] if '=' not in option else rest
        command = tuple(rest[:2])
        if {'--help', '-h'} & set(rest):
            return None
        if command in HERDR_ALL or rest[:1] == ['update'] and '--handoff' in rest:
            return REFUSE  # every session's panes; a handoff restarts the server under them
        if command == ('worktree', 'remove'):
            given = [w.partition('=')[2] for w in rest if w.startswith('--workspace=')]
            given += [v for o, v in zip(rest, rest[1:]) if o == '--workspace']
            return None if given and not elsewhere and self.own.workspace_is_own(given[0]) else REFUSE  # it closes its panes
        if command not in HERDR_CLOSES and command not in HERDR_TYPES:
            return None
        positionals = [w for w in rest[2:] if not w.startswith('-')]
        target, text = (positionals or [''])[0], ' '.join(positionals[1:])
        own = target and not elsewhere and not appguard.BLIND.search(target) and (
            self.own.tab_is_own(target) if command == ('tab', 'close') else self.own.pane_is_own(target))
        if command in HERDR_TYPES:
            if not own and (re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', text) or ENDS.search(text)):
                return REFUSE  # Ctrl-C, Ctrl-Z, Escape, `/exit`: it interrupts or ends what runs there
            return self.line(text, cwd, '') if command != ('agent', 'prompt') else None  # a stop typed into a shell runs there
        return None if own else REFUSE

    def systemctl(self, args):
        """`systemctl <args>`: a stop refused unless every unit it names is the session's own."""
        options, words, i = [], [], 0
        while i < len(args):
            arg = args[i]
            if arg == '--':
                words += args[i + 1:]
                break
            if re.match(r'--.', arg):
                value = arg.partition('=')[2] if '=' in arg else args[i + 1] if arg in SYSTEMCTL_VALUES and i + 1 < len(args) else ''
                options.append(f"{arg.partition('=')[0]}={value}")
                i += 1 if arg in SYSTEMCTL_VALUES else 0
            elif re.match(r'-.', arg):
                for at, letter in enumerate(arg[1:], 2):  # a group, as getopt reads it: `-qs 9` is `-q -s 9`
                    if '-' + letter in SYSTEMCTL_VALUES:
                        options.append(f"-{letter}={arg[at:] or (args[i + 1] if i + 1 < len(args) else '')}")
                        i += 0 if arg[at:] else 1
                        break
                    options.append('-' + letter)
            else:
                words.append(arg)
            i += 1
        verb, units = (words[0], words[1:]) if words else ('', [])
        if verb in SYSTEMCTL_ALL or any(re.fullmatch(r'--job-mode=(?:isolate|flush|replace-irreversibly)', o) for o in options):
            return REFUSE
        if verb in SYSTEMCTL_STARTS and any(re.sub(r'\.target$', '', u) in ALL_TARGETS for u in units):
            return REFUSE  # `start exit.target` is `systemctl exit`
        if verb in SYSTEMCTL_STOPS or verb in SYSTEMCTL_NOW and '--now=' in options:
            if not units or any(ELSEWHERE.fullmatch(o) for o in options) or not all(self.own.unit_is_own(u) for u in units):
                return REFUSE
        return None

    def ask(self, kind, words):
        """Notes a command that needs the owner's yes (ASKED); whether it has it is known once the whole call is judged."""
        self.asks.append((kind, list(words), self.own.proc == os.devnull))
        return None

    def permission(self, command):
        """Once the whole Bash call `command` is judged and nothing in it refused: the sentence that refuses it for the
        owner's yes, or None. Nothing waits: the agent asks with kf-ask-allow, and an Allow passes it once (ownerallow.py)."""
        if not self.asks:
            return None
        kinds = list(dict.fromkeys(kind for kind, _, _ in self.asks))
        what = ' and '.join([ASKED[kinds[0]]] + [ASKED[k][0].lower() + ASKED[k][1:] for k in kinds[1:]])
        return REFUSE_ASK.format(what=what, command=shlex.quote(command), minutes=ALLOWED_MINUTES,
                                 plainly=PLAINLY if 'unseen' in kinds else '')

    def prlimit(self, args):
        """`prlimit --pid <pid> --cpu=0`: a limit set on a running process can stop it, so it is judged as a kill of it."""
        pids = [v for o, v in zip(args, args[1:]) if o in ('-p', '--pid')]
        pids += [a.partition('=')[2] if a.startswith('--') else a[2:] for a in args if re.match(r'--pid=|-p.', a)]
        sets = any(re.match(r'--(?!pid\b|output\b)[\w-]+=|-[cdefilmnqrstuvxy]\S', a) for a in args)
        if not pids or not sets:
            return None
        return None if all(re.fullmatch(r'\d+', p) and self.own.is_own(int(p)) for p in pids) else REFUSE

    def kill(self, args):
        """`kill <args>`: refused unless every PID it names is the session's own."""
        named = kill_targets(args)
        if named is None:
            return None  # a list of the signals
        signal, pids = named
        if not pids:
            return REFUSE
        if re.fullmatch(r'0+', signal) and not any(p.startswith('-') for p in pids):
            return None  # signal 0 only asks whether the processes are there
        for pid in pids:
            if SHELLS_OWN.fullmatch(pid):
                continue
            if not (re.fullmatch(r'\d+', pid) and self.own.is_own(int(pid))):
                return REFUSE
        return None


def claude_process(pid, proc='/proc'):
    """The first of `pid` and its parents that is a Claude Code process, or None: its name is `claude`, or its file is
    `claude` or one of Claude Code's versions (`~/.local/share/claude/versions/2.1.340`, which a session resumed under a
    pty host runs as; that host, also `claude`, is above it)."""
    seen = set()
    while pid and pid > 1 and pid not in seen:
        seen.add(pid)
        try:
            with open(os.path.join(proc, str(pid), 'comm'), encoding='utf-8', errors='replace') as f:
                name = f.read().strip()
        except OSError:
            return None
        try:
            exe = os.readlink(os.path.join(proc, str(pid), 'exe'))
        except OSError:
            exe = ''
        if name == 'claude' or os.path.basename(exe) == 'claude' or re.search(r'/claude/versions/[^/]+$', exe):
            return pid
        pid = Own(proc=proc).parent(pid)
    return None


JUDGED = {'kill', 'fuser', 'systemctl', 'herdr', 'loginctl', 'init', 'trap', 'prlimit', 'alias', 'source', '.', *REMOTES, *DBUS, *WRITERS,
          *DEBUGGERS, *CONTAINERS, *COMPOSES, 'tmux', 'screen'}  # with BY_NAME and the sets above


def judged(word):
    """Whether `word` names a command this part judges: a stop, a shell, a program given its code, one that runs another."""
    name = os.path.basename(word)
    return bool(name in BY_NAME or name in JUDGED or name in EVERYTHING or name in appguard.SHELLS or name in RUN_ANOTHER
                or name in RUNNERS or re.sub(r'[\d.]+$', '', name) in appguard.PROGRAMS)


RUN_TIME = re.compile(r'\s*(?:\$\w+|\$[@*#?$!]|\$\{[^}]*\}|\$\(.*\)|`.*`)\s*', re.S)  # a text that is all one substitution or variable


def unseen_name(word):
    """Whether the program the word `word` (unquoted, its known variables put in) runs is only known when it runs: its name,
    after the last `/` outside a `$( )`, `${ }` or backticks, holds one (`$cmd`, `${k}ill`, `$(which x)`). A folder only known
    when it runs (`"$(git rev-parse --show-toplevel)"/tools/brain/kf-wait-agent`) leaves the name known."""
    slashes = [i for i in outside(word) if word[i] == '/']
    return bool(appguard.BLIND.search(word[slashes[-1] + 1 if slashes else 0:]))


def outside(word):
    """Where in `word` its characters are outside every `$( )`, `${ }` and backticks: those run, or are put in, when it runs."""
    i = 0
    while i < len(word):
        end = appguard._end(word, i) if word[i] == '`' or word[i:i + 2] in ('$(', '${') else None
        if end:
            i = end
            continue
        yield i
        i += 1


def hidden(wrappers):
    """Where in the wrapper words before a command (as given) one names a command judged here: a wrapper's option the guard
    reads as taking a value would hide it. Not find's own words (`-name kill`), nor a signal's name (`timeout -s kill`)."""
    out, finding = [], False
    for at, word in enumerate(wrappers):
        if os.path.basename(word) == 'command' and wrappers[at + 1:at + 2] in (['-v'], ['-V']):
            break  # `command -v pkill` only says where it is
        if os.path.basename(word) == 'find':
            finding = True
        elif word in ('-exec', '-execdir', '-ok', '-okdir'):
            finding = False
        elif at and not finding and judged(word) and wrappers[at - 1] not in ('-s', '--signal'):
            out.append(at)
    return out


REBINDS = [re.compile(p) for p in (
    r'\b(?:for|select)\s+(\w+)', r'\bgetopts\s+\S+\s+(\w+)', r'\bprintf\s+(?:-\w+\s+)*-v\s*(\w+)', r'\$\{(\w+):?=',
    r'\b(?:declare|typeset|local)\s+(?:-\w+\s+)*-\w*n\w*\s+(\w+)')]
REBINDS_ALL = re.compile(r'\b(?:read|mapfile|readarray|let)\b([^;|&\n]*)|\(\((.*?)\)\)', re.S)  # every name in their words


@functools.lru_cache(maxsize=256)
def rebound(text):
    """The names the line `text` sets in a way other than `name=value`, to what is only known when it runs: `for pid in`,
    `read pid`, `mapfile`, `getopts`, `printf -v`, `let`, `(( ))`, `${pid:=x}`, a name reference."""
    names = {m[1] for pattern in REBINDS for m in pattern.finditer(text)}
    for m in REBINDS_ALL.finditer(text):
        names.update(re.findall(r'(?<![\w$-])[A-Za-z_]\w*', m[1] or m[2] or ''))
    return names


def stops_container(args):
    """Whether `docker|podman <args>` stops a container: `stop`, `kill`, `restart`, `pause`, `rm -f`, as `container <verb>`
    too, and `compose <verb>`."""
    rest = after_options(args, DOCKER_VALUES)
    if rest[:1] == ['compose']:
        return stops_compose(rest[1:])
    rest = rest[1:] if rest[:1] == ['container'] else rest
    verb, more = (rest[0], rest[1:]) if rest else ('', [])
    if {'--help', '-h'} & set(more):
        return False
    return verb in CONTAINER_STOPS or verb in ('rm', 'remove') and any(re.fullmatch(r'-[a-zA-Z]*f[a-zA-Z]*|--force', w) for w in more)


def stops_compose(args):
    """Whether `docker compose <args>` stops its containers: `down`, `stop`, `kill`, `restart`, `rm`, `pause`."""
    rest = after_options(args, COMPOSE_VALUES)
    return bool(rest) and rest[0] in COMPOSE_STOPS and not {'--help', '-h'} & set(rest)


def closes_tmux(args):
    """Whether `tmux <args>` closes a session, window or pane (`kill-*`, `killp`, `respawn-pane -k`), in any of its commands."""
    rest = after_options(args, {'-L', '-S', '-f', '-c', '-T'})
    return (any(re.fullmatch(r'kill(?:-[\w-]+|p|w)', w) for w in rest)
            or any(re.fullmatch(r'respawn(?:-pane|-window|p|w)', w) for w in rest) and '-k' in rest)


def closes_screen(args):
    """Whether `screen <args>` tells a session to quit or kill a window (`screen -S x -X quit`)."""
    at = next((i for i, a in enumerate(args) if re.fullmatch(r'-[A-Za-z]*X[A-Za-z]*', a)), None)
    return at is not None and any(a in ('quit', 'kill') for a in args[at + 1:])


def after_options(args, values):
    """`args` from the first word that is no option on (`values`: the options that take the next word)."""
    i = 0
    while i < len(args) and re.match(r'-.', args[i]) and args[i] != '--':
        i += 2 if args[i] in values else 1
    return args[i + 1:] if args[i:i + 1] == ['--'] else args[i:]


def may_stop(text):
    """Whether the line `text` names a way to stop something (STOP_WORD, or STOP_VERB with what it stops through), a default
    value too (`${X-pkill}`, `${K:-kill}`)."""
    text = re.sub(r'\$\{#?\w+:?[-=+?]', ' ', text)
    return bool(STOP_WORD.search(text) or VERB_OF.search(text) and STOP_VERB.search(text))


def program_code(name, args):
    """(the code a program `name` is given in its words `args`, whether it reads code from stdin): `python3 -Ic '<code>'`,
    `node --eval=<code>`, `perl -lne '<code>'`, `python3 <(...)`; stdin when no file is named (or `-`, `/dev/stdin`)."""
    if name in DEBUGGERS:
        return list(args), False
    if name in AWKS:
        code, file, i = [], None, 0
        while i < len(args) and re.match(r'-.', args[i]) and args[i] != '--':
            option, value = (args[i], args[i + 1] if i + 1 < len(args) else '') if args[i] in AWK_VALUES else (args[i][:2], args[i][2:])
            code += [value] if option in ('-e', '--source') else []
            file = value if option in ('-f', '-E', '--file', '--exec') else file
            i += 2 if args[i] in AWK_VALUES else 1
        rest = args[i + 1:] if args[i:i + 1] == ['--'] else args[i:]
        if file is None:
            return code + rest[:1], False
        return code + ([file] if file.startswith('<(') else []), file in STDIN_FILES
    letters, values = CODE_LETTERS.get(re.sub(r'[\d.]+$', '', name), ('', ''))
    code, i, given = [], 0, False
    while i < len(args):
        arg = args[i]
        if arg == '--':
            i += 1
            break
        if not re.match(r'-.', arg):
            break
        option, eq, value = arg.partition('=')
        if option in CODE_LONG or option in LONG_VALUES:
            taken = value if eq else (args[i + 1] if i + 1 < len(args) else '')
            code += [taken] if option in CODE_LONG else []
            given = given or option in CODE_LONG
            i += 1 if eq else 2
            continue
        if arg in NO_STDIN or name.startswith(('python', 'pypy')) and arg.startswith('-m'):
            return code, False  # a module, a test run, a version: no code from stdin
        for at, letter in enumerate(arg[1:], 2) if not arg.startswith('--') else ():
            if letter in letters or letter in values:
                attached = arg[at:] if arg[at:].strip(letters) or letter not in letters else ''  # `node -pe`: both take the next
                taken = attached or (args[i + 1] if i + 1 < len(args) else '')
                code += [taken] if letter in letters else []
                given = given or letter in letters
                i += 0 if attached else 1
                break
        i += 1
    file = args[i] if i < len(args) else None
    if file and file.startswith('<('):
        return code + [file], False
    return code, not given and (file is None or file in STDIN_FILES)


def written_to(written):
    """The files a command's redirects write to (`> f`, `>>f`, `&> f`), as written."""
    out = []
    for at, word in enumerate(written):
        redirect = appguard.REDIRECT.fullmatch(word)
        if redirect and '>' in redirect[1] and not redirect[1].endswith('&'):
            out.append(appguard.unquote(redirect[2] or (written[at + 1] if at + 1 < len(written) else '')))
    return out


def here_strings(written):
    """The text of each here-string (`<<< 'text'`) in the words of a command as written."""
    out = []
    for at, word in enumerate(written):
        redirect = appguard.REDIRECT.fullmatch(word)
        if redirect and redirect[1].endswith('<<<'):
            out.append(appguard.unquote(redirect[2] or (written[at + 1] if at + 1 < len(written) else '')))
    return out


def ssh_value(name, option, after):
    """The value an ssh option (`name`: ssh, autossh, rsh or mosh) takes, as getopt reads it: (the option that takes it, whether
    it is the next word, the value), or None when it takes none (`-tt`, `--ssh=...`)."""
    if option.startswith('--'):
        return None
    for at, letter in enumerate(option[1:], 2):
        if '-' + letter in SSH_VALUES or name == 'autossh' and letter == 'M':
            return ('-' + letter, True, (after or [''])[0]) if at == len(option) else ('-' + letter, False, option[at:])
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
    return any(word[i].isspace() for i in outside(word))


def kill_targets(args):
    """(the signal or '', the PIDs and job specs) `kill <args>` names, as written (a process group as `-<n>`); None for
    `kill -l`."""
    if not args:
        return '', []
    first = args[0]
    if first in KILL_LISTS or first.startswith('--list='):
        return None
    if first == '--':
        return '', args[1:]
    if first in ('-s', '-n', '--signal', '-q', '--queue'):
        signal, rest = (args[1:2] or [''])[0], args[2:]
    elif first.startswith('-'):
        signal, rest = re.sub(r'^(?:-[sn]|--signal=|-)', '', first), args[1:]
    else:
        signal, rest = '', args
    return signal, rest[1:] if rest[:1] == ['--'] else rest
