#!/usr/bin/env bash
# Back up what checks write in ~/kaijuflow-notes, the check folders with the ledger
# (brain-runs/) and the Case logs (diagnosis/cases/), to the private notes repo
# OffbeatOrphan/Lair-Notes (#114; the folder keeps its old name). Last step of every real-use check. Every other note
# is its own session's to save (kf-save-notes, whose lock this takes; #664). It needs no
# recording store and touches no recording (#312: the old recordings were deleted).
# Secrets (~/kaijuflow-test/*.json) never go in; they live in the owner's
# password manager. A check's kept search answers (answers/*.gz, #426) are
# read uncompressed for them, and no file over GitHub's 100 MB goes in.
set -euo pipefail

notes="${KF_NOTES:-$HOME/kaijuflow-notes}"

[ -d "$notes/.git" ] || { echo "No git repo at $notes: clone the notes there first: git clone https://github.com/OffbeatOrphan/Lair-Notes $notes" >&2; exit 1; }

dirs=(brain-runs diagnosis/cases)
exec 9>"$notes/.git/kf-save-notes.lock"
flock 9

# The stand-in stores no keys; refuse anyway if a key file's value shows up.
for f in "$HOME"/kaijuflow-test/*.json; do
  [ -f "$f" ] || continue
  python3 -I - "$f" "${dirs[@]/#/$notes/}" <<'PY'
import gzip, json, os, sys, zlib
src, *dirs = sys.argv[1:]
skip = {"name", "host", "port", "ssl", "url", "connections", "slug", "reset", "timezone", "drop_params"}
def walk(o, k=""):
    if isinstance(o, dict):
        for kk, v in o.items(): yield from walk(v, kk)
    elif isinstance(o, list):
        for v in o: yield from walk(v, k)
    elif isinstance(o, str) and len(o) >= 10 and k.lower() not in skip:
        yield o
vals = [v.encode() for v in set(walk(json.load(open(src))))]
for d in dirs:
    for root, _, files in os.walk(d):
        for n in files:
            p = os.path.join(root, n)
            data = open(p, "rb").read()
            if n.endswith(".gz"):  # a check's kept answers (#426): look inside
                try:
                    data = gzip.decompress(data)
                except (OSError, EOFError, zlib.error):
                    pass
            if any(v in data for v in vals):
                sys.exit(f"A value from {os.path.basename(src)} is in {p}; not backing up.")
PY
done

# GitHub refuses a file over 100 MB, even in a free private repo (#426: a check keeps its search answers).
python3 -I - "$notes" "${KF_BACKUP_MAX_FILE_BYTES:-100000000}" "${dirs[@]}" <<'PY'
import os, sys
notes, most = sys.argv[1], int(sys.argv[2])
for root, _, files in (x for d in sys.argv[3:] for x in os.walk(os.path.join(notes, d))):
    for n in files:
        p = os.path.join(root, n)
        size = os.path.getsize(p)
        if size > most:
            sys.exit(f"{os.path.relpath(p, notes)} is {size} bytes, over the {most} a file may have in the private repo; not backing up.")
PY

# Committed alone, like kf-save-notes' files: whatever else is changed or staged in the notes stays as it was.
python3 -I - "$(dirname "$(readlink -f "$0")")" "$notes" "${dirs[@]}" <<'PY'
import os, sys, time
here, notes, *dirs = sys.argv[1:]
sys.path.insert(0, here)
import kf_save_notes as save
save.TIMEOUT = 1800  # a check's answers take a while to push
try:
    branch = save.git(notes, 'rev-parse', '--abbrev-ref', 'HEAD').strip()
    if branch != 'main':
        sys.exit(f'{notes} is on {branch}, not main (someone may be in the middle of a merge); not backing up.')
    dirs = [d for d in dirs if os.path.isdir(os.path.join(notes, d)) or save.git(notes, 'ls-files', '--', d)]
    if dirs:
        save.git(notes, 'add', '-A', '--', *dirs)
    dirs = [d for d in dirs if save.git(notes, 'diff', '--cached', '--name-only', 'HEAD', '--', d)]
    if dirs:
        save.git(notes, 'commit', '-q', '--only', '-m', time.strftime('Backup %Y-%m-%dT%H%MZ', time.gmtime()), '--', *dirs)
    else:
        print('Nothing new to back up.')
    save.push(notes)
except save.GitError as e:
    sys.exit(f'Not backed up: {e}')
PY
echo "Backed up to $(git -C "$notes" remote get-url origin) at $(git -C "$notes" rev-parse --short HEAD)."
