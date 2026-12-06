"""The owner's go for one batch of waiting changes (#667). batchcheck.py writes each batch it asks about to
`~/kaijuflow-notes/batches/<the copy's commit>.json` and opens its go only while it runs the check; brainrun.py asks here
(`use`) right before it stops the everyday KaijuFlow, so a check of a batch's copy never stops it on any other word.
"""
import json
import os

import kf_state

BATCHES = os.path.join(kf_state.NOTES, 'batches')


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


def use(commit, where=BATCHES):
    """Right before a check of the code at `commit` stops the everyday KaijuFlow: None when it may (no batch's copy, or one
    with an open go, which this stop uses up), else why not."""
    try:
        batch = read(commit, where)
        if batch is None:
            return None
        go = batch.get('go')
        if not go or go['stops'] < 1:
            return (f"This is the temporary copy of batch {batch['id']}, and there is no go from the owner for this stop of the everyday "
                    'KaijuFlow: run it only through batchcheck.py (tools/brain/RUNBOOK.md, "The waiting batch").')
        write(dict(batch, used=True, go=dict(go, stops=go['stops'] - 1)), where)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return (f"The batch file {path(commit, where)} cannot be used ({type(e).__name__}), so nothing shows the owner's go to stop the "
                'everyday KaijuFlow: ask again with batchcheck.py ask.')
    return None
