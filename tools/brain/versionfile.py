"""The Version file's format, its one home (#558, #559, spec #554, ADR 0018): a JSON asset of a Version's GitHub Release,
draft or published, naming the Version's number, its commit and the fingerprints of KaijuFlow's and AltMount's images.

The publishing workflow writes it (`publishversion.py draft`) and reads it back to publish (`publishversion.py publish`);
a check on a Version reads it (`brainrun.py --version`), and so will the Updater (ADR 0017). Standard library only:
`publishversion.py` imports it on GitHub's runner as well as on `brain`.
"""
import json
import re

FILE = 'kaijuflow-version.json'
IMAGE = 'ghcr.io/reyespascal/kaijuflow'  # where a Version's KaijuFlow image is pushed (only by the publishing workflow)
NUMBER = re.compile(r'^(\d+\.\d+\.\d+)(-test\.\d+)?$')  # 0.1.0, or a Test Version's 0.1.0-test.1: (X.Y.Z, -test.N)
DIGEST = r'sha256:[0-9a-f]{64}'  # an image's fingerprint
# An image named by its fingerprint: repository, an optional tag, and the digest (`ghcr.io/x/y:v1@sha256:<64 hex>`)
FINGERPRINT = re.compile(rf'^([a-z0-9][a-z0-9._/-]*?)(?::[\w.-]+)?@({DIGEST})$')  # (repository, digest)


def tag(number):
    """The Git tag of Version `number` (spec #554, point b): v0.1.0, v0.1.0-test.1."""
    return 'v' + number


def number_of_tag(name):
    """The NUMBER match of the Version tag `name` (v0.1.0, v0.1.0-test.1), or None when it is not one."""
    return NUMBER.match(name[1:]) if name.startswith('v') else None


def fingerprint_of(ref):
    """The fingerprint (`sha256:<64 hex>`, the digest) of an image named by it, or None when `ref` names none."""
    m = FINGERPRINT.match(ref if isinstance(ref, str) else '')
    return m.group(2) if m else None


def text(number, commit, kaijuflow, altmount):
    """The Version file of Version `number`, made at `commit`, with both images named by fingerprint."""
    return json.dumps({'version': number, 'commit': commit, 'kaijuflow': kaijuflow, 'altmount': altmount}, indent=2) + '\n'


def fault(v, number):
    """Why the Version file `v` (its JSON, read) cannot be used for Version `number`, or None."""
    if not isinstance(v, dict):
        return 'it is not a JSON object'
    if v.get('version') != number:
        return f"it names Version {v.get('version')}"
    if not re.fullmatch(r'[0-9a-f]{40}', str(v.get('commit'))):
        return 'its commit is not a commit id'
    for key in ('kaijuflow', 'altmount'):
        if not fingerprint_of(v.get(key)):
            return f'its {key} does not name an image by its fingerprint'
    return None
