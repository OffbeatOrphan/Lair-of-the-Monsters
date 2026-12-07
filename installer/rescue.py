"""The rescue program (spec #574, ADR 0017): the second small program on the laptop, beside the Kaiju Version Helper. Root
runs it, it does no internet work, and it needs only Python 3's standard library and `openssl`, which every Ubuntu has.

    python3 -I rescue.py check <Version file> <signature file>

check (#703): ends 0 only when the signature is the owner's, over exactly that Version file; 1 when not, and it says so;
2 when asked in another form. The files are the caller's own: what comes from KaijuFlow's folder is read once, and those
bytes are given to `signed` and then used.
"""
import base64
import os
import subprocess
import sys
import tempfile

USAGE = 'usage: python3 -I rescue.py check <Version file> <signature file>'
# The owner's public keys, main and spare: either one's signature is accepted. Each is one line of text, as `kf-sign make`
# leaves it in a .public file (tools/brain/signversion.py). Not secret. No Version is tagged before both are in (#703).
KEYS = (
)
OPENSSL = '/usr/bin/openssl'
BIGGEST = 64 * 1024  # bytes: a Version file is under one thousand
SIGNATURE = 64  # bytes: an Ed25519 signature


def signed(version_file, signature, keys=KEYS):
    """Whether `signature` is right for exactly the bytes `version_file`, by one of `keys`. Both are bytes, so the caller
    uses what was checked, not a file that may have changed since. What cannot be checked is not signed: never an error."""
    if len(signature) != SIGNATURE or len(version_file) > BIGGEST:
        return False
    return any(signed_by(key, version_file, signature) for key in keys)


def signed_by(key, version_file, signature):
    try:
        with tempfile.TemporaryDirectory(prefix='kaijuflow-') as folder:  # its user's alone; openssl reads files
            for name, content in (('key', base64.b64decode(key)), ('version', version_file), ('signature', signature)):
                with open(os.path.join(folder, name), 'wb') as f:
                    f.write(content)
            return subprocess.run([OPENSSL, 'pkeyutl', '-verify', '-pubin', '-keyform', 'DER', '-inkey', 'key', '-rawin',
                                   '-in', 'version', '-sigfile', 'signature'], cwd=folder, env={}, timeout=30,
                                  stdin=subprocess.DEVNULL, capture_output=True).returncode == 0
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def check(version_path, signature_path):
    """The check command: its exit code."""
    try:
        contents = []
        for path in (version_path, signature_path):
            with open(path, 'rb') as f:
                contents.append(f.read(BIGGEST + 1))
    except OSError as e:
        print(f'Not signed: {e.filename} cannot be read ({e.strerror}).', file=sys.stderr)
        return 1
    if signed(*contents):
        return 0
    if not os.access(OPENSSL, os.X_OK):
        print(f'Not checked: this laptop has no {OPENSSL}, which checks the signature.', file=sys.stderr)
    else:
        print(f"Not signed: {signature_path} is not the owner's signature of {version_path}.", file=sys.stderr)
    return 1


def main(argv):
    if len(argv) == 3 and argv[0] == 'check':
        return check(argv[1], argv[2])
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
