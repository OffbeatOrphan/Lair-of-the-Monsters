"""The ThinkPad, where every live check runs (#1180): `ThinkPad` starts one there and reads how it went (batchrun.py), over SSH or,
on the ThinkPad itself, without; `freshen` and `backup` keep the notes the same on both machines: they say what was played, how much
of the allowance is left and what each check showed. `ThinkPad.open` starts another program there, to talk with (versiontest.py, #1301).

Where it is stands in ~/.config/codename-kaiju/thinkpad.json (mode 600) and nowhere in this repo, which is public, or in the notes:

    {"login": "<user>@<address>", "key": "~/.ssh/<key>", "hostname": "<its hostname>", "checkout": "<its checkout, from its home folder>"}

A lost connection is NoAnswer, never a result: the check goes on there by itself, and its record is asked for again.
"""
import json
import os
import shlex
import socket
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import brain_state as kf_state  # noqa: E402

BACKUP = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'backup.sh')

SETTINGS = os.path.expanduser('~/.config/codename-kaiju/thinkpad.json')
FORM = '{"login": "<user>@<address>", "key": "~/.ssh/<key>", "hostname": "<its hostname>", "checkout": "<its checkout, from its home folder>"}'
NO_CONNECTION = 255  # ssh's own exit code; a command's is passed on as it is


class NoAnswer(Exception):
    """The ThinkPad could not be reached, or stopped answering: nobody knows whether the command ran."""


class Trouble(Exception):
    """The ThinkPad answered, and not with what was asked for; the words say why."""


class NotStarted(Trouble):
    """batchrun.py there refused, so no live check was started."""


class ThinkPad:
    """Its settings are read at the first use. `hostname` is this machine's name, `run` starts a program here."""

    def __init__(self, settings=SETTINGS, hostname=socket.gethostname, run=subprocess.run):
        try:
            with open(settings, encoding='utf-8') as f:
                if os.fstat(f.fileno()).st_mode & 0o077:
                    raise ValueError('others can read it')
                got = json.load(f)
            self.login, self.key, name, self.checkout = (got[k] for k in ('login', 'key', 'hostname', 'checkout'))
            self.here = hostname().lower() == name.lower()
            if not all((self.login, self.key, name, self.checkout)):
                raise ValueError('an empty value')
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            why = str(e) if type(e) is ValueError else kf_state.in_words(e)  # the two sentences above
            raise Trouble(f'{settings} does not say how to reach the ThinkPad ({why}): write {FORM} there, '
                          'then chmod 600 it, and never in the notes or a repo') from e
        self.run = run

    def ssh(self):
        return ['ssh', '-i', os.path.expanduser(self.key), '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15',
                '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=4']

    def ask(self, *argv, timeout):
        """batchrun.py there with `argv`: the finished process. NoAnswer when the connection or the time ran out."""
        line = f'cd {shlex.quote(self.checkout)} && python3 -I tools/brain/batchrun.py {shlex.join(argv)}'
        command = ['sh', '-c', line] if self.here else [*self.ssh(), self.login, line]
        try:
            r = self.run(command, cwd=os.path.expanduser('~'), capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise NoAnswer(kf_state.in_words(e)) from e
        if r.returncode == NO_CONNECTION and not self.here:
            raise NoAnswer(self.nameless((r.stderr.strip().splitlines() or ['the connection was lost'])[-1]))
        return r

    def open(self, line, stderr):
        """The shell line `line` started there, to talk with: its stdin and stdout are pipes, unbuffered. Ctrl+C here does not reach it. No
        key or setting of this computer goes along: ssh gets only what it needs itself of the environment, and passes on no key agent."""
        env = {k: os.environ[k] for k in ('HOME', 'PATH', 'USER', 'LANG', 'SSH_AUTH_SOCK') if k in os.environ}
        alone = ['-o', 'ForwardAgent=no', '-o', 'ForwardX11=no', '-o', 'ClearAllForwardings=yes', '-o', 'ControlPath=none']
        return subprocess.Popen(['sh', '-c', line] if self.here else [*self.ssh(), *alone, self.login, line], env=env, cwd=os.path.expanduser('~'),
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr, bufsize=0, start_new_session=True)

    def nameless(self, text):
        """`text` without the ThinkPad's login and address."""
        return text.replace(self.login, 'the ThinkPad').replace(self.login.split('@')[-1], 'the ThinkPad')

    @staticmethod
    def _words(r):
        return ' '.join((r.stdout.strip() or (r.stderr.strip().splitlines() or [f'exit {r.returncode}'])[-1]).split())

    def _said(self, r, job=None):
        """The record in an answer, checked to be about `job`; Trouble when it is none."""
        try:
            got = json.loads(r.stdout)
            if isinstance(got['job'], str) and got['job'] and job in (None, got['job']):
                return got
        except (ValueError, KeyError, TypeError):
            pass
        raise Trouble(self._words(r))

    def start(self, pr):
        """Starts the one live check PR `pr` waits for, cut loose from this connection: its job. Asking twice is harmless."""
        r = self.ask('start', '--pr', str(pr), timeout=900)
        if r.returncode:
            raise (NotStarted if r.returncode in (1, 2) else Trouble)(self._words(r))
        return self._said(r)['job']

    def job(self, job):
        """How that run stands: its record (batchrun.py says what is in it)."""
        return self._said(self.ask('job', job, timeout=300), job)

    def fetch_copies(self, repo):
        """Brings the batches' temporary copies into `repo`, for needscheck.py to see what a check held: None, or why not."""
        where = os.path.join(os.path.expanduser('~'), self.checkout) if self.here else f'{self.login}:{self.checkout}'
        error = _run(['git', '-C', repo, 'fetch', '-q', '--no-tags', '--no-write-fetch-head', where, 'refs/kf-batch/*:refs/kf-batch/*'], 600,
                     {} if self.here else {'GIT_SSH_COMMAND': shlex.join(self.ssh())})
        return error and self.nameless(error)


def _run(argv, timeout, env=None):
    """None when the command passed, else why not, in one line."""
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                           env={**os.environ, 'GIT_TERMINAL_PROMPT': '0', **(env or {})})
    except (OSError, subprocess.TimeoutExpired) as e:
        return kf_state.in_words(e)
    return ' '.join((r.stderr.strip() or r.stdout.strip() or f'exit {r.returncode}').split()) if r.returncode else None


def backup(notes=kf_state.NOTES, script=BACKUP):
    """Saves what checks wrote in the notes to GitHub, and merges what came from there: None, or why not."""
    return _run([script], 1900, {'KF_NOTES': notes})


def freshen(notes=kf_state.NOTES, script=BACKUP):
    """Brings the notes up to GitHub's: None, or why they are not. Notes that cannot simply move forward are merged by backup.sh."""
    try:
        on = subprocess.run(['git', '-C', notes, 'symbolic-ref', '--short', '-q', 'HEAD'], capture_output=True, text=True, timeout=60).stdout.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return kf_state.in_words(e)
    if on != 'main':
        return f"{notes} is on {on or 'no branch'}, not main"
    error = _run(['git', '-C', notes, 'fetch', '-q', 'origin', 'refs/heads/main'], 300)
    if error:
        return error
    return _run(['git', '-C', notes, 'merge', '-q', '--ff-only', 'FETCH_HEAD'], 300) and backup(notes, script)
