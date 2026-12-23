"""lastsearch.py: the receipt of a Version's last search, its one home (#1283, spec #1273).

`signversion.py` writes it when the last search of a Version, with the owner's signature on it, found nothing; the lookout holds
what a stranger sees of the published Version against it. It says what was searched: the title, the notes, each file's name, label
and fingerprint, and the image's fingerprint. The title and notes are in it as fingerprints too. It lies beside the receipts of
searched images (#1278), as a file that only this account can read.

    about = lastsearch.describe(number, title, notes, {name: (label, fingerprint)}, image)
    lastsearch.keep(about) · lastsearch.void(number)     OSError when that did not work
    lastsearch.differences(number, about)                what differs, in words; None when there is no receipt that can be read
"""
import contextlib
import json
import os
import stat
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.normpath(os.path.join(HERE, '..', '..', 'release'))]  # python3 -I leaves it off
import versionfile  # noqa: E402

FOLDER = '~/.local/share/kaijuflow-searched'
MOST = 1_000_000  # bytes of a receipt


def own_bytes(path, most=MOST):
    """The first `most` bytes of a file of this account that nobody else can open; None of any other, or when it cannot be read."""
    try:
        with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as f:
            about = os.fstat(f.fileno())
            return f.read(most) if stat.S_ISREG(about.st_mode) and about.st_uid == os.geteuid() and not about.st_mode & 0o077 else None
    except OSError:
        return None


def write_own(path, data):
    """Put `data` in the file `path`, whole or not at all, where only this account can read it."""
    folder = os.path.dirname(path)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    os.chmod(folder, 0o700)
    with tempfile.TemporaryDirectory(prefix='.new-', dir=folder) as new:
        new = os.path.join(new, 'receipt')
        with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(new, path)


def path_of(number):
    return os.path.join(os.path.expanduser(FOLDER), f'last-{versionfile.tag(number)}.json')


def _text(words):
    """The fingerprint of a text, the same in each form GitHub gives it back: with other line ends, or none for an empty one."""
    return versionfile.fingerprint((words or '').replace('\r\n', '\n').replace('\r', '\n').rstrip('\n').encode('utf-8', 'surrogatepass'))


def describe(number, title, notes, files, image):
    """What a receipt says of Version `number`. `files`: {name: (its label or None, its fingerprint)}."""
    return {'version': number, 'title': _text(title), 'notes': _text(notes),
            'files': {name: [label or '', fingerprint] for name, (label, fingerprint) in files.items()}, 'image': image}


def keep(about):
    write_own(path_of(about['version']), json.dumps(about).encode() + b'\n')


def void(number):
    with contextlib.suppress(FileNotFoundError):
        os.remove(path_of(number))


def differences(number, about):
    """What of `about`, a describe() of Version `number` as it is now, is not what was searched last: a list of words, [] when all of
    it is. None when there is no receipt, or none that can be read."""
    try:
        kept = json.loads(own_bytes(path_of(number)) or b'')
        if kept['version'] != number or set(kept) != set(about):
            return None
        out = [f'its {part}' for part in ('title', 'notes') if kept[part] != about[part]]
        was, now = kept['files'], about['files']
        for name in sorted({*was, *now}):
            if name not in was:
                out.append(f'the file {name}, which was not there')
            elif name not in now:
                out.append(f'the file {name}, which is gone')
            else:
                (label, fingerprint), (label_now, fingerprint_now) = was[name], now[name]
                out += [f'the file {name}'] * (fingerprint != fingerprint_now) + [f"the file {name}'s label"] * (label != label_now)
        return out + ['its image'] * (kept['image'] != about['image'])
    except (ValueError, KeyError, TypeError):
        return None
