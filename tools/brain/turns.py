"""Whose turn it is (#1180): locks that end with the process that holds them, however it ends, so a killed run never blocks the next.

The one lock of every check and Drill-down on this machine is the file LIVE in ~/kaijuflow-notes/batches, and `take` is the only way
to it. batchcheck.py and batchrun.py wait for it (batchcheck.turn) and hand it down to the brainrun.py they start (`hand_down`), which
plays under it. A brainrun.py started by hand takes it itself, or refuses (`live_play`). A lock is free once no process has its file open any more: a check whose
batchrun.py was killed still holds it until that check has ended.
"""
import fcntl
import os
import time

import checkwatch

LIVE = 'live-check.lock'  # in the batches' folder
HANDED = 'KF_LIVE_LOCK_FD'  # the open lock's number, in the environment of the check it is handed down to
A_MOMENT = 5  # seconds for one who holds the lock only to look (batchrun.py's `start` and `job`)
LEAVING = 15  # seconds for a brainrun.py that is about to refuse: longer than A_MOMENT


def grab(path, wait=False, who=''):
    """The file `path` open and locked, until it is closed or its process ends; None when another holds it (`wait`: waits).
    `who` is kept in it, for `holder`."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    f = open(path, 'a')
    try:
        fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
    except BlockingIOError:
        f.close()
        return None
    f.truncate(0)
    f.write(f"{who}, process {os.getpid()}, since {time.strftime('%H:%M', time.gmtime())} UTC" if who else '')
    f.flush()
    return f


def holder(path):
    """Who holds the lock at `path`, in its own words ('' when it does not say). Only for a lock `grab` did not get."""
    try:
        with open(path, errors='replace') as f:
            return f.read().strip()
    except OSError:
        return ''


def hand_down(lock):
    """What to add to a child's environment so that it plays under `lock`; the child needs `pass_fds=handed(env)` too."""
    return {HANDED: str(lock.fileno())}


def handed(env):
    return (int(env[HANDED]),) if env.get(HANDED) else ()


def inherited(path, env):
    """The lock at `path` that this process was handed down; None when it was not, whatever the environment says."""
    try:
        fd = int(env.pop(HANDED, ''))
        if not os.path.samestat(os.fstat(fd), os.stat(path)):
            return None
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)  # refused when it is another's, changes nothing when it is the one handed down
    except (ValueError, OSError):
        return None
    os.set_inheritable(fd, False)  # nothing this check starts, an agent say, keeps it any longer
    return os.fdopen(fd, 'a')


def live_play(folder, who, env, processes, sleep=time.sleep, clock=time.monotonic):
    """The lock for one live play: (lock, None), or (None, who plays now). A brainrun.py from before this lock is seen by its process."""
    lock = inherited(os.path.join(folder, LIVE), env)
    return (lock, None) if lock else take(folder, who, processes, A_MOMENT, LEAVING, lambda: sleep(0.5), clock)


def take(folder, who, processes, for_lock=0, for_checks=0, pause=None, clock=time.monotonic):
    """The lock LIVE in `folder` once nobody holds it and no check or Drill-down runs on this machine: (lock, None), or (None, who plays
    now) after `for_lock` seconds of waiting for the lock, `for_checks` for the rest (0: one look). `pause()` waits between two looks."""
    path, began = os.path.join(folder, LIVE), clock()
    while not (lock := grab(path, who=who)):
        if clock() - began >= for_lock:
            return None, holder(path) or 'it does not say which'
        pause()
    try:
        while others := [cmd for _, cmd in processes() if checkwatch.CHECK_CMD.match(cmd)]:
            if clock() - began >= for_checks:
                lock.close()
                return None, others[0]
            pause()
    except BaseException:
        lock.close()
        raise
    return lock, None
