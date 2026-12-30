"""The go for one batch of waiting changes (#667), the owner's standing one (#1180). batchcheck.py writes each batch it puts together to
`~/kaijuflow-notes/batches/<the copy's commit>.json` and opens its go only while it runs the check; brainrun.py asks here
before it plays beside the everyday Codename: Kaiju (`refusal`, #1442) or stops it (`use`), so a check of a batch's copy
never does so on any other word.

A check played from a batch's copy keeps what it played in its folder (`batch.json`, `played`). A fix's title played there is
the fix's proof (rules.md, "A fix is proved by a drill-down"), once the fix is in main as it was played (`went_in`).
"""
import json
import os
import re
import subprocess
import time

import brain_state as kf_state

BATCHES = os.path.join(kf_state.NOTES, 'batches')
PLAYED = 'batch.json'  # in the check's folder
GO_LASTS = 60 * 60  # seconds an unused go counts (the owner, 2026-12-06)


class NotYet(Exception):
    """A batch's play cannot be recorded as a proof yet: its fix is not in main, or nobody could tell."""


def path(commit, where=BATCHES):
    return os.path.join(where, f'{commit}.json')


def read(commit, where=BATCHES):
    """The batch whose copy is `commit`, None when it is no batch's; a file that cannot be read raises."""
    try:
        with open(path(commit, where), encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def write(batch, where=BATCHES):
    kf_state.write(where, batch['commit'], batch)


def ran_out(batch, now):
    """Whether a batch that was never used is too old to be played: GO_LASTS went by since its first try."""
    return not batch.get('used') and bool(batch.get('said_at')) and now - batch['said_at'] > GO_LASTS


def refusal(commit, where=BATCHES):
    """Why a check of the code at `commit` may not play: None when it may (no batch's copy, or one with an open go). Uses nothing up."""
    try:
        batch = read(commit, where)
        if batch is None:
            return None
        go = batch.get('go')
        if not go or go['stops'] < 1:
            return (f"This is the temporary copy of batch {batch['id']}, and the standing go opens it only through batchcheck.py "
                    '(tools/brain/RUNBOOK.md, "The waiting batch"), so nothing was played.')
        if ran_out(batch, time.time()):
            return f"Batch {batch['id']} is too old, unused for over an hour: put a new one together with batchcheck.py ask."
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return _unusable(commit, where, e)
    return None


def use(commit, where=BATCHES):
    """Right before a full check of the code at `commit` stops the everyday Codename: Kaiju: None when it may, and the stop uses the
    batch's open go up; else why not (`refusal`)."""
    refused = refusal(commit, where)
    if refused:
        return refused
    try:
        batch = read(commit, where)
        if batch is not None:
            write(dict(batch, used=True, go=dict(batch['go'], stops=batch['go']['stops'] - 1)), where)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return _unusable(commit, where, e)
    return None


def _unusable(commit, where, e):
    return (f"The batch file {path(commit, where)} cannot be used ({type(e).__name__}), so nothing shows that this play of the "
            'copy was asked for: put a new batch together with batchcheck.py ask.')


def played(commit, title=None, where=BATCHES):
    """What a check of the code at `commit` keeps as batch.json; None when it is no batch's copy. `fixes`: the changes (PR and
    commit) that fix `title`, the Drill-down's (IMDb id, episode or None); none when the batch cannot be read. `titles`: every title
    the batch owes a play, as a check's record names it, with its fixes; None when the batch cannot be read."""
    try:
        batch = read(commit, where)
        if batch is None:
            return None
        fixes = {f['pr']: f for t in batch['titles'] if title and (t['argv'][1], _episode(t['argv'])) == (title[0], (title[1] or '').upper())
                 for f in t['fixes']}
        return {'batch': batch['id'], 'commit': commit, 'changes': [{'pr': c['pr'], 'sha': c['sha']} for c in batch['changes']],
                'fixes': list(fixes.values()), 'titles': [{'title': _recorded(t['argv']), 'fixes': t['fixes']} for t in batch['titles'] + batch.get('left', [])]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
        return {'batch': None, 'commit': commit, 'changes': [], 'fixes': [], 'titles': None}


def _recorded(argv):
    """The title a Drill-down's `argv` asks for, as its meta.json names it: tt1, or tt1:2:3 for S02E03."""
    return ':'.join([argv[1], *(str(int(n)) for n in re.findall(r'\d+', _episode(argv)))])


def _episode(argv):
    return argv[argv.index('--episode') + 1].upper() if '--episode' in argv else ''


def went_in(fixes, repo=kf_state.REPO_DIR, copy=None):
    """None when each change of `fixes` is in main at the very commit that was played, or at one that only brought main in since,
    with nothing that counts which the played `copy` did not hold (needscheck.lineage, #1180); why not when that can no longer be; NotYet while it still can, or when GitHub or git gave no answer."""
    import needscheck  # it imports this module

    def run(*argv):
        try:
            return subprocess.run(argv, cwd=repo, capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise NotYet(f'{argv[0]} gave no answer ({e})') from e
    later = None
    for f in fixes:
        r = run('gh', 'pr', 'view', str(f['pr']), '--json', 'state,headRefOid')
        if r.returncode:
            raise NotYet(f"GitHub could not be asked about PR #{f['pr']} ({r.stderr.strip()[:200]})")
        pr = json.loads(r.stdout)
        if pr['headRefOid'] != f['sha'] and run('git', 'fetch', '-q', '--no-tags', 'origin', 'refs/heads/main', pr['headRefOid']).returncode:
            raise NotYet(f"the newest commit of PR #{f['pr']} could not be fetched")
        if not any(c == f['sha'] and (not brought or copy and needscheck.holds(repo, copy, brought)) for c, brought in needscheck.lineage(pr['headRefOid'], repo)):
            return f"PR #{f['pr']} changed after this play"
        if pr['state'] == 'CLOSED':
            return f"PR #{f['pr']} was closed and never went in"
        if pr['state'] != 'MERGED':
            later = later or f"PR #{f['pr']} is not merged yet"
        elif run('git', 'fetch', '-q', '--no-tags', 'origin', 'refs/heads/main').returncode:
            raise NotYet('main could not be fetched')
        elif run('git', 'merge-base', '--is-ancestor', f['sha'], 'FETCH_HEAD').returncode:
            later = later or f"PR #{f['pr']} is not in main yet"
    if later:
        raise NotYet(later)
    return None
