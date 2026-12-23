"""The clean test (#752): the one search for anything old or private in what is, or will be, public. The clean copy, the
pre-push hook, the guard, the publishing step and the lookout all ask it.

    finds = cleansearch.search(Repo(folder), Files(path), Text('the notes', words))

`finds` is a list of lines to show, and `[]` means nothing was found. It never raises: a search that could not run, or could not
look inside something, is a find too. What can be searched, as many as you like in one call:

    Repo(folder)               every branch, tag and commit: their names, texts and authors, and every file name and file. A find in
                               a commit names a branch, tag or pull request that holds it
    Repo(folder, [sha, '^' + known])   only these commits (and tags) and not what `known` holds; give the branch's name as a Text
    Files(path, others=[...])  a file or a folder, such as a Release's files or a saved image (`docker save`). `others` are the
                               paths of other people's files ('usr/*', 'app/node_modules/*'): only unmistakable words count there
    Text(label, words)         a title, a pull request's text, notes, a branch's name

`search(..., about=d)`, with `d` an empty dict, also puts in it `fingerprint`: one line that stands for this very search, with its
word lists, private words and secrets, and shows none of them. The same things searched with the same fingerprint give the same
answer. It is left out when the search did not end, or met a 7z or rar, which another program opens.

The same from a shell; exit 0 only when nothing was found:

    python3 -I tools/brain/cleansearch.py repo FOLDER [SHA | ^SHA ...]
    python3 -I tools/brain/cleansearch.py files PATH ...
    python3 -I tools/brain/cleansearch.py text [LABEL] < words

What it looks for: the words in clean-words.txt; the owner's names and addresses (Git's settings and PRIVATE_WORDS, a list kept
outside every repo, in ~/.config/kf-private/); every key and login the test folder holds; anything shaped like a key; any email
address; the owner's words in quotes; and, in a repo's files, inside notes (#896): ticket numbers, the owner's decisions and their dates. Those
sources are read at each search, and one that is missing means it cannot run. A key, an address or a private name is never shown.

It opens tar, zip, gzip, bzip2, xz and zstd files, one inside the other, and a 7z or rar when 7z opens it (else it reads its bytes as
they are: a part of a set, a locked one). Of a picture it reads the bytes as they are, and the text a PNG or a PDF holds packed.
In a text of ours it also reads what is written in base64 (a run of 12 or more signs, not of letters alone).
"""
import argparse
import base64
import bz2
import dataclasses
import fnmatch
import functools
import gzip
import hashlib
import html
import io
import json
import lzma
import os
import re
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import tokenize
import unicodedata
import urllib.parse
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
LAIR = os.path.dirname(os.path.dirname(HERE))
WORDS = os.path.join(HERE, 'clean-words.txt')
PRIVATE_WORDS = '~/.config/kf-private/private-words.txt'  # a fixed place outside every repo and every build's folder (#718's review)
TEST_DIR = '~/kaijuflow-test'  # never another one: an agent's TEST_DIR must not choose which keys are looked for
KEY_FILE = 'indexers.json'
GITHUB = b'\ncommitter GitHub <noreply@github.com> '  # its line in a commit GitHub itself made
with open(os.path.abspath(__file__), 'rb') as _f:
    SOURCE = _f.read()  # now, as it was loaded: the file can change while a search runs
STAND_IN = ('OffbeatOrphan', '282180860+OffbeatOrphan@users.noreply.github.com')  # the public commits' author: no find

# Between a name's parts: up to six signs, each a run of spaces and line ends however long, a markup tag (<tspan x="0">), or another
# sign. Possessive, so that a long run of spaces is never tried in all its ways (#761).
GAP = r'(?:\s++|<[^<>]{0,100}+>|[^a-z0-9\s]){0,6}+'
SPACE = r'(?:\s++(?:(?://+|\*+(?!/)|#+|--|>)\s*+)?+)'  # or a comment that goes on in the next line
# Of a style's line only the colors that look like a ticket's number (#896); its value may hold nothing but what a style holds
COLORS = re.compile(rb'''(?:(?<![a-z])(?:[a-z]+-)*(?:colou?r|background|border|outline|fill|stroke|shadow|image)(?:-[a-z]+)*['"]?\s*[:=]\s*|-\[)'''
                    rb'''(?:[\s,()'"]|#[0-9a-f]{3,8}(?!\w)|-?[\d.]+(?:px|r?em|%|deg)?(?!\w)|(?:solid|dashed|dotted|double|inset|none|to|top|right|bottom|left|'''
                    rb'''(?:repeating-)?(?:linear|radial|conic)-gradient|rgba?|transparent|currentcolor|!important)(?!\w))*+''')
SHORTEST_KEY = 10  # as backup.sh: a shorter value is a setting or a common word
SHORT, RUN = 6, 8  # in a binary file, a match under SHORT letters counts only in RUN readable ones: else it is there by chance
DEEPEST = 8
SEVEN = (b'Rar!\x1a\x07', b'7z\xbc\xaf\x27\x1c')  # how a file that 7z opens begins
BASE64 = re.compile(rb'[A-Za-z0-9+/]{12,}={0,2}|[A-Za-z0-9_-]{12,}={0,2}')  # a run long enough to hold the old name


@dataclasses.dataclass(frozen=True)
class Repo:
    folder: str
    revs: tuple | list | None = None
    test_merges: tuple | list = ()  # only the lookout gives them (#1279): commits whose committer's address is GitHub's own, and no find


@dataclasses.dataclass(frozen=True)
class Files:
    path: str
    others: tuple | list = ()


@dataclasses.dataclass(frozen=True)
class Text:
    label: str
    words: str


class CannotRun(Exception):
    """Said in one sentence, as a find."""


def search(*things, about=None):
    """Every find, one line each; [] when there is none. Never raises. `about`, a dict, gets the search's `fingerprint`."""
    finds = {}  # in order, each once
    try:
        if not things:
            raise CannotRun('it was given nothing to search')
        look = _Look(finds)
        for thing in things:
            {Repo: look.repo, Files: look.files, Text: look.text}[type(thing)](thing)
        if about is not None and look.alone:
            about['fingerprint'] = look.fingerprint()
    except Exception as e:  # noqa: BLE001  whatever went wrong, the answer is no
        why = e if isinstance(e, CannotRun) else type(e).__name__
        finds[f'The search could not run: {why}'] = None
    return list(finds)


def git(folder, *args, ok=(0,)):
    """Git's answer about `folder`, whatever repo a hook's environment names, and with no object swapped for another."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    r = subprocess.run(['git', '-C', folder, *args], capture_output=True, stdin=subprocess.DEVNULL, env={**env, 'GIT_NO_REPLACE_OBJECTS': '1'})
    if r.returncode not in ok:
        raise CannotRun(f'git {args[0]} failed in {folder}')
    return r.stdout


# --------------------------------------------------------------------------- what is looked for

def _spaced(words):
    return GAP.join(re.escape(w) for w in words.lower().split())


def _word_list():
    """[(where it counts, what, pattern)] of clean-words.txt: 'everywhere', 'ours', 'written' or 'files'."""
    try:
        with open(WORDS, encoding='utf-8') as f:
            lines = [line.strip() for line in f if line.strip() and not line.startswith('#')]
        rows = [[part.strip() for part in line.split('|', 2)] for line in lines]
        out = [(where, what, re.compile(pattern.replace('~', GAP).replace('¶', SPACE).encode())) for where, what, pattern in rows]
        if any(where not in ('everywhere', 'ours', 'written', 'files') for where, *_ in out):
            raise ValueError
    except (OSError, ValueError, re.error):
        out = []
    if not out:
        raise CannotRun('the word list (tools/brain/clean-words.txt) is missing, empty or cannot be read')
    return out


def _private_words():
    """(names, parts, fine): the owner's whole names and addresses; each part of a name of one or two words alone (a longer one is
    a project's, of ordinary words); and what holds such a part but is someone else (`ok:` lines, a film or an actor)."""
    names, fine = set(), []
    for key in ('user.name', 'user.email'):
        found = git(LAIR, 'config', '--get-all', key, ok=(0, 1)).decode().split('\n')
        if not any(found):
            raise CannotRun(f'Git has no {key} here, so the owner is not known')
        names.update(found)
    try:
        with open(os.path.expanduser(PRIVATE_WORDS), encoding='utf-8') as f:
            lines = [line.strip() for line in f if line.strip() and not line.startswith('#')]
    except (OSError, ValueError):
        lines = []
    fine = [line[3:].strip() for line in lines if line.startswith('ok:')]
    listed = [line for line in lines if not line.startswith('ok:')]
    if not listed:
        raise CannotRun(f'the list of private words ({PRIVATE_WORDS}) is missing or empty')
    names = {n.strip() for n in (*names, *listed)} - {'', *STAND_IN}
    parts = {p for n in names if '@' not in n and len(n.split()) < 3 for p in n.split() if p.isalpha() and len(p) > 2}
    whole = {n for n in names if n not in parts}
    whole |= {' '.join(reversed(n.split())) for n in whole if '@' not in n}
    return whole, parts, fine


def _secrets():
    """Every key and login in the test folder (testbed.secret_values), the key file's at the least."""
    folder = os.path.expanduser(TEST_DIR)
    try:
        with open(os.path.join(folder, KEY_FILE), encoding='utf-8') as f:
            keys = [i['apikey'] for i in json.load(f)['indexers'].values()]
        if not keys or not all(len(k) >= SHORTEST_KEY for k in keys):
            raise ValueError
        if HERE not in sys.path:
            sys.path.insert(0, HERE)  # python3 -I leaves it off
        import testbed
        values = {*keys, *testbed.secret_values(folder)}
    except Exception:  # noqa: BLE001  its message could hold a key
        raise CannotRun(f'the key file ({TEST_DIR}/{KEY_FILE}) is missing or cannot be read') from None
    return sorted(v.encode() for v in values - PUBLIC_LOGINS if len(v) >= SHORTEST_KEY)


# The login the app gives the AltMount it installs (USERNAME in src/backends/altmountSetup.ts): the same in every copy, and the
# app's own name in files, so no secret though a test copy's config holds it (#1155).
PUBLIC_LOGINS = {'codename-kaiju'}
KEYS = (('a private key', re.compile(rb'-----BEGIN [A-Z ]*PRIVATE KEY')),
        ('a GitHub token', re.compile(rb'\b(?:gh[opsru]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})')),
        ("another service's key", re.compile(rb'\b(?:sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|xox[abpr]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35})')),
        # hex (a Newznab key), a UUID (a TVDB key) or a random run of letters and digits (a key written in words is a test's)
        ('a key in an address or a setting', re.compile(rb'(?i)(?:api_?key|r|token|secret|passw(?:or)?d)["\']?\s*[=:]\s*["\']?([0-9a-f]{32}|[0-9a-f]{40}'
                                                         rb'|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
                                                         rb'|(?=[a-z0-9]*[0-9])(?=[a-z0-9]*[a-z])[a-z0-9]{24,})\b')),
        ('a login token', re.compile(rb'\beyJ[\w-]{15,}\.eyJ[\w-]{15,}\.[\w-]{20,}')))
KNOWN = {'tests/unit/fixtures/self-signed-key.pem': 'a private key'}  # made for that test, which starts a server with it
MADE_UP = re.compile(rb'(?i)(.)\1{7,}|0123456789|deadbeef')  # a test's own key: one character over and over, or a row of them


def made_up(key):
    """Whether a key is a test's own: such rows are half of it or more. A real key with a row added stays a key (#761)."""
    return 2 * sum(len(m[0]) for m in MADE_UP.finditer(key)) >= len(key)

# Anybody's email address. What comes before the @ is read apart (`emails`): a pattern for it would take forever on a long line.
EMAIL = re.compile(rb"(?<=[a-z0-9._%+'-])@((?:[a-z0-9](?:[a-z0-9-]{0,62}\.))+(?:xn--[a-z0-9-]{2,}|[a-z]{2,24}))(?![a-z0-9])([a-z0-9.-]*)")
NOBODYS = re.compile(rb'(?:^|\.)(?:example\.[a-z]+|example|invalid)$')  # names the internet keeps free for examples
FILE_NAME = re.compile(rb'\.(?:19|20)\d\d(?:\.|$)|\.(?:mkv|mp4|avi|nzb|nfo|rar|png|jpg|svg|webp|js|mjs|ts|css|json|html)$')  # L@byrinth.2012, logo@2x.png


CREDITED = (b'cryptogams by <appro', b'openssl.org', b'>')  # OpenSSL's credit line, in every program built with its fast code


def built_in(low, m, before):
    """Whether an address is one every built Distributor holds: OpenSSL's credit line, whole, or the made-up message id its login
    test asks for (nntp/src/pool.rs), which Rust stores with other texts right against it, so its end is not seen."""
    ahead, domain, behind = CREDITED
    return (m[1] == domain and low.endswith(ahead, 0, m.start()) and low.startswith(behind, m.end(1))
            or before.endswith(b'login-test') and m[1].startswith(b'kaiju.invalid'))


def emails(low):
    """(where it starts, its length) of each email address in `low` (small letters) that may be somebody's."""
    for m in EMAIL.finditer(low):
        before = re.search(rb"[a-z0-9._%+'-]+$", low[max(0, m.start() - 64):m.start()])[0]
        if not (NOBODYS.search(m[1]) or FILE_NAME.search(m[1] + m[2]) or before + b'@' + m[1] in (b'git@github.com', STAND_IN[1].lower().encode())
                or built_in(low, m, before)):
            yield m.start() - len(before), len(before) + 1 + len(m[1])


# The owner named beside something in quotes, either way round, on one line or over two
# (not tar's --no-same-owner, which is in every Node image)
QUOTE = re.compile(r'\b(?<!-same-)owner\b[^"“”\n]{0,120}["“][^"“”]{3,}["”]|["“][^"“”\n]{3,}["”][^"“”\n]{0,40}\b(?<!-same-)owner\b', re.I)
# What it finds that is no quote of the owner: (file, the words in quotes). Looked at by hand, 2026-12-07.
NO_QUOTE = (('installer/test_signature.py', 'The signature'),  # a spec's heading
            ('scripts/ui-shots.mjs', 'Forgot your login?'), ('src/auth/recovery.ts', 'Forgot your login?'),  # the settings app's own words
            ('app/dist/auth/recovery.js', 'Forgot your login?'),  # the same, in the image
            ('ui/src/app/auth/Forgot.tsx', 'Forgot your login?'))


SERVICES = tuple(f'tests/fixtures/{name}/' for name in
                 ('anilist', 'anime-lists', 'backends', 'cinemeta', 'indexer-answers', 'indexer-caps', 'tmdb', 'tvdb'))


# Other people's source kept in the repo unmodified (distributor/VENDORED.md): searched as an image's own packages are, for our
# keys and private names, not for how we write.
VENDORED = tuple(f'distributor/{name}/' for name in
                 ('crates/core', 'crates/archive', 'crates/nntp', 'crates/stream', 'providers', 'vendor/simd-yenc'))


def captured(path):
    """Whether a file is what a service answered, kept for a test: no quote of the owner, and a cast can hold anyone's first name."""
    return path.startswith('tests/') and path.endswith(('.json', '.xml', '.tsv'))


def hand_written(path):
    """Whether inside notes are looked for in the file: not in a service's answer, where a show's plot can hold any number. A test's
    own table has the same ending and is searched."""
    return not (captured(path) and path.startswith(SERVICES))


def prose(path, text):
    """(line number, text) of what a person wrote: of a Python file its comments and long strings, since its code is full of
    quotes; of any other file every line."""
    everything = list(enumerate(text.split('\n'), 1))
    if not path.endswith('.py'):
        return everything
    out = []
    try:
        for t in tokenize.generate_tokens(io.StringIO(text).readline):
            if t.type == tokenize.COMMENT or t.type == tokenize.STRING and t.string.lstrip('rbfuRBFU').startswith('"""'):
                out += [(t.start[0] + i, line.replace('"""', '')) for i, line in enumerate(t.string.split('\n'))]
    except (tokenize.TokenError, SyntaxError):
        return everything
    return out


def quotes(path, text):
    """The lines where the owner may be quoted."""
    lines = prose(path, text)
    for i, (n, line) in enumerate(lines):
        after = re.sub(r'^\s*(?://|\*|#|--|>)?\s*', '', lines[i + 1][1]) if i + 1 < len(lines) and lines[i + 1][0] == n + 1 else ''
        found = QUOTE.search(f'{line} {after}')
        if found and found.start() < len(line) and not any(path == p and f'"{words}"' in found[0] for p, words in NO_QUOTE):
            yield n, f"maybe the owner's words: {found[0][:160]}"


# --------------------------------------------------------------------------- looking

# Letters of other alphabets that look like a Latin one (#761): Cyrillic, then Greek
LOOK_ALIKE = str.maketrans('АаВЕеКкМНОоРрСсТуХхІіЈјЅѕҮԁһӏԚԛԜԝ' 'ΑΒΕΖΗΙΚΜΝΟοΡΤΥΧαικνρυχ',
                           'AaBEeKkMHOoPpCcTyXxIiJjSsYdhlQqWw' 'ABEZHIKMNOoPTYXaikvpux')


ESCAPE = re.compile(r'\\u\{([0-9a-fA-F]{1,6})\}|\\u([0-9a-fA-F]{4})|\\x([0-9a-fA-F]{2})')  # \u0057, \u{57}, \x57


def _unescaped(text):
    """%20, %2520, &#45; and \\u0057 written out (#761: also twice packed, and code's escapes)."""
    for _ in range(3):
        before = text
        text = ESCAPE.sub(lambda m: chr(min(int(m[1] or m[2] or m[3], 16), 0x10FFFF)), html.unescape(urllib.parse.unquote(text)))
        if text == before:
            break
    return text


def _plain(text):
    """The text as a reader sees it: %20, &#45; and \\u0057 written out, look-alike letters and signs made plain, accents and unseen
    signs gone."""
    text = unicodedata.normalize('NFKC', _unescaped(text))
    if text.isascii():
        return text
    return ''.join(c for c in unicodedata.normalize('NFKD', text) if unicodedata.category(c) not in ('Cf', 'Mn')).translate(LOOK_ALIKE)


def _opened(data):
    """[(name, bytes)] of what an archive holds, a name of None for one packed file; None when it is no archive."""
    if data.startswith(b'\x1f\x8b'):
        return [(None, gzip.decompress(data))]
    if re.match(rb'BZh[1-9]1AY&SY', data):
        return [(None, bz2.decompress(data))]
    if data.startswith(b'\xfd7zXZ\0'):
        return [(None, lzma.decompress(data))]
    if data.startswith(b'\x28\xb5\x2f\xfd'):
        from compression import zstd  # Python 3.14; without it the file cannot be looked into
        return [(None, zstd.decompress(data))]
    if data.startswith(SEVEN):
        return _seven(data)
    if data[257:262] == b'ustar':
        return _tar(io.BytesIO(data))
    if zipfile.is_zipfile(io.BytesIO(data)):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return [(i.filename, z.read(i)) for i in z.infolist()]
    return None


def _seven(data):
    """[(name, bytes)] of a 7z or rar, opened by 7z (#761); None when it does not open (a part of a set, a locked or broken one,
    no 7z here): then its bytes are read as they are."""
    with tempfile.TemporaryDirectory(prefix='cleansearch-7z-') as tmp:
        with open(os.path.join(tmp, 'packed'), 'wb') as f:
            f.write(data)
        out = os.path.join(tmp, 'out')
        try:
            done = subprocess.run(['7z', 'x', f'-o{out}', '-p-', '-y', '-bso0', '-bsp0', '--', os.path.join(tmp, 'packed')],
                                  capture_output=True, stdin=subprocess.DEVNULL, timeout=300)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if done.returncode:
            return None
        held = []
        for folder, _, names in os.walk(out):
            for name in names:
                path = os.path.join(folder, name)
                if stat.S_ISREG(os.lstat(path).st_mode):
                    with open(path, 'rb') as f:
                        held.append((os.path.relpath(path, out), f.read()))
                else:
                    held.append((os.path.relpath(path, out), os.fsencode(os.readlink(path)) if os.path.islink(path) else b''))
        return held


def _packed(data):
    """[bytes] of the text a picture or a PDF holds packed (#761): a PNG's zTXt and iTXt notes, a PDF's FlateDecode streams. A PNG
    note that does not unpack raises; a PDF stream that is no zlib is a picture or a font, and is left."""
    out = []
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        at = 8
        while at + 8 <= len(data):
            size, kind = struct.unpack('>I4s', data[at:at + 8])
            body, at = data[at + 8:at + 8 + size], at + 12 + size
            if kind == b'zTXt':
                out.append(zlib.decompress(body.split(b'\0', 1)[1][1:]))
            elif kind == b'iTXt' and body.split(b'\0', 1)[1][:1] == b'\1':
                out.append(zlib.decompress(body.split(b'\0', 1)[1][2:].split(b'\0', 2)[2]))
    elif data.startswith(b'%PDF'):
        for m in re.finditer(rb'(?<![a-z])stream\r?\n', data):
            try:
                out.append(zlib.decompressobj().decompress(data[m.end():], 1 << 26))
            except zlib.error:
                pass
    return out


def _tar(file):
    """As _opened, one file at a time: a saved image is big."""
    with tarfile.open(fileobj=file, mode='r:') as tar:
        for m in tar:
            about = '\n'.join(filter(None, (m.linkname, m.uname, m.gname, *m.pax_headers.values()))).encode('utf-8', 'surrogateescape')
            yield m.name, about
            if m.isfile():
                yield m.name, tar.extractfile(m).read()


HOLDERS = ((r'refs/heads/(main)', 'on the branch {}'), (r'refs/heads/(.+)', 'on the branch {}'), (r'refs/tags/(.+)', 'in the tag {}'),
           (r'refs/pull/(\d+)/head', 'in pull request #{}'), (r'refs/pull/(\d+)/merge', 'in the test merge of pull request #{}'), (r'(.+)', 'in {}'))


def held_by(folder, commit):
    """A branch, tag or pull request that holds the commit, the first of that order (#1279); '' when none does."""
    names = git(folder, 'for-each-ref', '--format=%(refname)', '--contains', commit).decode('utf-8', 'surrogateescape').splitlines()
    return next((words.format(m[1]) for rx, words in HOLDERS for m in (re.fullmatch(rx, name) for name in names) if m), '')


class _Look:
    def __init__(self, finds):
        self.words = _word_list()
        whole, parts, fine = _private_words()
        self.names = [re.compile(_spaced(n).encode()) for n in sorted(whole)]
        self.names.append(re.compile(re.escape(os.path.expanduser('~').lower()).encode() + rb'(?![a-z0-9])'))
        self.parts = [re.compile(rb'(?<![a-z0-9])' + re.escape(p.lower()).encode() + rb'(?![a-z0-9])') for p in sorted(parts)]
        self.fine = [re.compile(_spaced(f).encode()) for f in fine]
        self.secrets = _secrets()
        self.finds = finds
        self.seen = set()
        self.written = True  # a repo's files and a text are what a person wrote; a Files search reads what was built
        self.in_repo = False  # inside notes (#896) are looked for only in a repo's files
        self.holder = lambda: ''  # what holds the commit being searched
        self.told = {}  # {a find: it with what holds it}
        self.alone = True  # no other program had a part in the answer: 7z can be missing, too slow or out of memory one time

    def fingerprint(self):
        """One line for all that decides what this search finds: its code, this Python, and every word and secret it looks for.
        The keys among them are long and random, so nothing can be guessed back from it."""
        lists = ([(where, what, rx.pattern) for where, what, rx in self.words],
                 *([rx.pattern for rx in some] for some in (self.names, self.parts, self.fine)), self.secrets)
        return hashlib.sha256(repr((SOURCE, sys.version, lists)).encode()).hexdigest()

    def found(self, place, what):
        find = f'{self.shown(place)}: {what}'
        if find not in self.told:  # in one more commit it is no other find
            held = self.holder()
            self.told[find] = f'{find} ({self.shown(held)})' if held else find
        self.finds[self.told[find]] = None

    def shown(self, place):
        """A private name, an address or a key can be in the place itself, a file's name: it is not shown."""
        shown = place.encode('utf-8', 'surrogateescape')
        for s in self.secrets:
            shown = shown.replace(s, b'***')
        for rx in (*self.names, *self.parts):
            shown = re.sub(rx.pattern, b'***', shown, flags=re.I)
        for at, length in reversed(list(emails(shown.lower()))):
            shown = shown[:at] + b'***' + shown[at + length:]
        return shown.decode('utf-8', 'replace')

    def bytes(self, place, path, data, others=False, packed=False):
        """Look through `data` as it is, as a reader sees it, and, of a binary file, without its empty bytes (two-byte text). Of a
        text, what is written in base64 in it too (`packed`: this is such a part already)."""
        try:
            text = None if b'\0' in data else data.decode()
        except UnicodeDecodeError:
            text = None
        views = [data]
        if text is None:
            views += [data.replace(b'\0', b'')] if b'\0' in data else []
        elif not text.isascii() or '%' in text or '&' in text or '\\' in text:
            views.append(_plain(text).encode('utf-8', 'surrogatepass'))
        for view in views:
            self.view(place, path, view, text is None, others, written=self.written and text is not None and not packed)
        if text and not packed and not others:  # other people's files: only theirs, and many
            self.base64(place, path, data, others)
        if text and not others and not captured(path):
            for n, what in quotes(path, text):
                self.found(f'{place}:{n}', what)

    def base64(self, place, path, data, others):
        """What runs of base64 in a text hold: a picture in a data: address, an address or a key packed so (#761). Read from each of
        the first four signs, as a run may start inside a longer one."""
        line, at = 1, 0
        for m in BASE64.finditer(data):
            if m[0].isalpha():
                continue  # a long word or name in code: base64 of text holds a sign or a number, and reading each costs much
            line, at = line + data.count(b'\n', at, m.start()), m.start()
            run, decode = m[0].rstrip(b'='), base64.urlsafe_b64decode if re.search(rb'[-_]', m[0]) else base64.b64decode
            for skip in range(4):
                part = run[skip:len(run) - ((len(run) - skip) % 4 == 1)]
                part += b'=' * (-len(part) % 4)
                try:
                    self.bytes(f'{place}:{line}, in base64', path, decode(part), others, packed=True)
                except ValueError:
                    pass

    def view(self, place, path, data, binary, others, written=False):
        low = data.lower()
        notes = self.in_repo and (path or place.startswith('a file name')) and hand_written(path)
        noted = COLORS.sub(lambda m: re.sub(rb'#\d{3,4}(?!\w)', lambda c: b' ' * len(c[0]), m[0]), low) if notes and written else low

        def where(at):
            if binary:
                return place
            line = data.count(b'\n', 0, at) + 1
            return f'{place}:{line}'

        def by_chance(m):
            if not binary or len(m[0]) >= SHORT:
                return False
            around = low[max(0, m.start() - RUN):m.end() + RUN]
            at = m.start() - max(0, m.start() - RUN)
            return not any(r.start() <= at and r.end() >= at + len(m[0]) for r in re.finditer(rb'[ -~]{%d,}' % RUN, around))
        for counts, what, rx in self.words:
            if counts == 'everywhere' or not others and (counts == 'ours' or written and (counts == 'written' or notes)):
                for m in rx.finditer(noted if counts == 'files' else low):
                    if not by_chance(m):
                        self.found(where(m.start()), f"{what}: {data[m.start():m.end()].decode('utf-8', 'replace')!r}")
        for rx in self.names:
            for m in rx.finditer(low):
                self.found(where(m.start()), 'a private name')
        for s in self.secrets:
            if s in data:
                self.found(where(data.index(s)), 'a key or a login of the test folder')
        if others:
            return
        for at, length in emails(low):
            if not binary or length >= RUN:  # a shorter one in a binary file is there by chance
                self.found(where(at), 'an email address')
        if not captured(path):
            for rx in self.fine:
                low = rx.sub(lambda m: b' ' * len(m[0]), low)
            for rx in self.parts:
                for m in rx.finditer(low):
                    if not by_chance(m):
                        self.found(where(m.start()), 'a part of a private name')
        for what, rx in KEYS:
            for m in rx.finditer(data):
                if not made_up(m[m.lastindex or 0]) and KNOWN.get(path) != what:  # the key itself, not the name before it
                    self.found(where(m.start()), what)

    def file(self, place, path, data, others=(), theirs=False, depth=0):
        """A file's bytes and, of an archive, what is in it."""
        theirs = theirs or path.startswith(VENDORED) or any(fnmatch.fnmatchcase(path, o) for o in others)
        mixed = False
        self.alone = self.alone and not data.startswith(SEVEN)
        try:
            inside = _opened(data)
            # An image's layer holds their files and ours: as a whole it is read as theirs, and then each file in it as what it is.
            # Not a zip, which can have anything before it.
            mixed = bool(others) and inside is not None and not zipfile.is_zipfile(io.BytesIO(data))
            if inside is not None and depth >= DEEPEST:
                raise ValueError
            for name, held in inside or ():
                self.member(place, path, name, held, others, theirs, depth + 1)
            for held in _packed(data):
                self.member(place, path, None, held, others, theirs, depth + 1)
        except Exception as e:  # noqa: BLE001  a broken or locked archive, or one this Python cannot open
            self.found(place, f'could not be looked into ({type(e).__name__})')
        self.bytes(place, path, data, theirs or mixed)

    def member(self, place, path, name, data, others, theirs, depth):
        if name is None:
            return self.file(f'{place} (unpacked)', path, data, others, theirs, depth)
        name = name.removeprefix('./')
        theirs = theirs or any(fnmatch.fnmatchcase(name, o) for o in others)
        self.bytes(f'{place}: a file name in it, {name}', '', name.encode('utf-8', 'surrogateescape'), theirs)
        self.file(f'{place}: {name}', name, data, others, theirs, depth)

    # ----------------------------------------------------------------------- the three things that can be searched

    def text(self, thing):
        if not isinstance(thing.words, str):
            raise CannotRun(f'{thing.label} is no text')
        self.written, self.in_repo = True, False
        self.bytes(thing.label, '', thing.words.encode('utf-8', 'surrogatepass'))

    def files(self, thing):
        self.written = self.in_repo = False
        top = os.path.abspath(os.path.expanduser(thing.path))
        if isinstance(thing.others, str) or not os.path.lexists(top):
            raise CannotRun(f'{thing.path} is not there')

        def stop(e):
            raise CannotRun(f'{thing.path} cannot be read')
        paths = [os.path.join(folder, n) for folder, dirs, names in os.walk(top, onerror=stop) for n in (*dirs, *names)] if os.path.isdir(top) else [top]
        if not any(os.path.isfile(p) for p in paths):
            raise CannotRun(f'{thing.path} holds no file')
        for path in sorted(paths):
            name = os.path.relpath(path, top) if path != top else os.path.basename(top)
            theirs = any(fnmatch.fnmatchcase(name, o) for o in thing.others)
            self.bytes(f'a file name, {name}', '', os.fsencode(name), theirs)
            mode = os.lstat(path).st_mode
            if stat.S_ISLNK(mode):
                self.bytes(f'{name} (a link)', '', os.fsencode(os.readlink(path)), theirs)
            elif stat.S_ISREG(mode):
                if self.plain_tar(path):
                    with open(path, 'rb') as f:
                        for inner, held in _tar(f):
                            self.member(name, name, inner, held, thing.others, theirs, 1)
                else:
                    with open(path, 'rb') as f:
                        self.file(name, name, f.read(), thing.others, theirs)
            elif not stat.S_ISDIR(mode):
                self.found(name, 'could not be looked into (no plain file)')

    @staticmethod
    def plain_tar(path):
        with open(path, 'rb') as f:
            return f.read(262)[257:] == b'ustar'

    def repo(self, thing):
        self.written = self.in_repo = True
        folder = thing.folder
        if git(folder, 'rev-parse', '--is-shallow-repository').strip() != b'false':
            raise CannotRun(f'{folder} does not hold its whole history')
        if thing.revs is None:
            refs = [line.split(' ', 1) for line in git(folder, 'for-each-ref', '--format=%(objectname) %(refname)').decode('utf-8', 'surrogateescape').splitlines()]
            for _, name in refs:
                self.bytes(f'a branch or tag, {name}', '', name.encode('utf-8', 'surrogateescape'))
            wanted = [sha for sha, _ in refs] + git(folder, 'rev-parse', '--verify', '-q', 'HEAD', ok=(0, 1)).decode().split()
            if not wanted:
                raise CannotRun(f'{folder} has no commit')
        else:
            wanted = list(thing.revs)
            if isinstance(thing.revs, str) or not all(re.fullmatch(r'\^?[0-9a-f]{40,64}', r) for r in wanted) or all(r.startswith('^') for r in wanted):
                raise CannotRun('a commit to search is named by its whole number')
        with _Objects(folder) as objects:
            starts = [r if r.startswith('^') else self.commit_of(objects, r) for r in dict.fromkeys(wanted)]
            for commit in git(folder, 'rev-list', *starts, '--').decode().split():
                if thing.revs is None:
                    self.holder = functools.cache(lambda commit=commit: held_by(folder, commit))
                self.commit(folder, objects, commit, commit in thing.test_merges)
        self.holder = lambda: ''

    def commit_of(self, objects, sha):
        """The commit a branch or tag points at; the tags on the way are searched."""
        kind, data = objects.read(sha)
        while kind == 'tag':
            self.bytes(f'the tag {sha[:10]}', '', data)
            sha = re.match(rb'object ([0-9a-f]+)\n', data)[1].decode()
            kind, data = objects.read(sha)
        if kind != 'commit':
            raise CannotRun(f'a branch or tag points at a {kind}, not at a commit')
        return sha

    def commit(self, folder, objects, commit, test_merge=False):
        about = objects.read(commit)[1]
        if test_merge:  # the first such line is the committer's own: all before it is Git's
            about = about.replace(GITHUB, b'\ncommitter GitHub ', 1)
        self.bytes(f'the commit {commit[:10]}, its author and text', '', about)
        for entry in git(folder, 'ls-tree', '-r', '-t', '-z', '--full-tree', commit).split(b'\0')[:-1]:
            about, _, raw = entry.partition(b'\t')
            _, kind, sha = about.decode().split()
            path = raw.decode('utf-8', 'surrogateescape')
            if (path, sha) in self.seen:
                continue
            self.seen.add((path, sha))
            if path not in self.seen:
                self.seen.add(path)
                self.bytes(f'a file name, {path}', '', raw)
            if kind == 'blob':
                self.file(path, path, objects.read(sha)[1])
            elif kind == 'commit':
                self.found(path, 'could not be looked into (another repo inside this one)')


class _Objects:
    """`git cat-file --batch`: one Git for all the files of a history."""

    def __init__(self, folder):
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        self.git = subprocess.Popen(['git', '-C', folder, 'cat-file', '--batch'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, env={**env, 'GIT_NO_REPLACE_OBJECTS': '1', 'GIT_NO_LAZY_FETCH': '1'})

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.git.kill()
        self.git.communicate()

    def read(self, sha):
        self.git.stdin.write(sha.encode() + b'\n')
        self.git.stdin.flush()
        head = self.git.stdout.readline().split()
        if len(head) != 3:
            raise CannotRun(f'Git does not have {sha[:10]}')
        size = int(head[2])
        data = self.git.stdout.read(size + 1)[:-1]
        if len(data) != size:
            raise CannotRun(f'Git stopped while reading {sha[:10]}')
        return head[1].decode(), data


def say(finds):
    """The answer for a person; the exit code."""
    print(*finds, f'{len(finds)} found' if finds else 'Nothing old or private was found.', sep='\n')
    return 1 if finds else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog='cleansearch.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    do = ap.add_subparsers(dest='do', required=True)
    repo = do.add_parser('repo')
    repo.add_argument('folder')
    repo.add_argument('revs', nargs='*')
    do.add_parser('files').add_argument('paths', nargs='+')
    do.add_parser('text').add_argument('label', nargs='?', default='the text')
    a = ap.parse_args(argv)
    if a.do == 'repo':
        return say(search(Repo(a.folder, a.revs or None)))
    if a.do == 'files':
        return say(search(*map(Files, a.paths)))
    return say(search(Text(a.label, sys.stdin.buffer.read().decode('utf-8', 'surrogateescape'))))


if __name__ == '__main__':
    sys.exit(main())
