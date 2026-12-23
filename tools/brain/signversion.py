"""signversion.py: the owner's two keys, and the owner's signature on a Version (#703, spec #574, ADR 0017).

    python3 -I ~/code/Lair-of-the-Monsters/tools/brain/signversion.py make main              make the main key (once)
    python3 -I ~/code/Lair-of-the-Monsters/tools/brain/signversion.py make spare             make the spare key (once)
    ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/signversion.py 0.1.1         sign Version 0.1.1, after GitHub built its draft and before it is published
    ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/signversion.py 0.1.1 spare   the same, with the spare key
    ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/signversion.py search 0.1.1  only look for anything old or private in it, as each signing does first;
                         with the signature on it, this is the last search before the publish
    python3 -I tools/brain/signversion.py public   show the keys' public lines, for KEYS in installer/rescue.py (not secret; the AI runs it)

The owner types the first five, in a terminal window of their own and in any folder. All but the search ask for a password, and
refuse inside Claude Code or without a terminal. `ck-owner`
gives the owner's passphrase-locked release key for the public app repo: a draft shows only to a key that can write there, which the agents' Lair-scoped key cannot. A signing key is a file in ~/kaijuflow-test/signing-keys, locked with its own password by openssl
(scrypt, AES-256), so a copy of it can be in the owner's own cloud; unlocked it is only ever in memory. Never on GitHub.

Signing and the search stop in an old or changed folder (freshfolder.py); the other lines need no network.

Before it asks for the password, signing looks through the whole draft with the clean test (#754): the title, the notes, every
file and the whole image, which Docker downloads. One find, or a search that could not run, and nothing is signed. Then it holds
the draft against the commit the owner tagged in the app's clone (~/code/Codename-Kaiju, where the tag line is typed): the
Version file must name that commit and its AltMount, the two programs must be that commit's installer/ files and the compose
file the one the publishing workflow makes from that commit's (#1254). One difference, or no such tag there, and nothing is signed.

The image is searched once (#1278). A whole, clean search leaves a receipt for it in ~/.local/share/kaijuflow-searched, which holds for
that exact image, search, word lists, private words and secrets: with any other, or one that cannot be read, the image is
searched again. The rest of the draft is searched, and held against the tagged commit, every time.

The last search (#1283) is the one made with the signature on the draft. A clean one leaves a receipt of exactly what it read, beside
those of the images, and the lookout holds the published Version against it (lastsearch.py). A search before the signature went on
leaves none, and any new search voids the one before. After a wanted edit of a published Version, `search` is typed again.

Signing reads the draft's Version file, signs exactly those bytes and checks the signature as a laptop will. Both files are
kept in ~/.local/share/kaijuflow-signed/<tag>, with the draft's exact files, title and notes as they were searched (`save`): the
blank machine's test (versiontest.py) reads those, so it needs no key (#1287). A Test Version's signature then goes on its draft at
once; a Version's stays on this computer until that test passed (#707): `attach` refuses before that, and the owner's `finish`
(release.py) calls it after. It searches the title, notes and files once more, as they can have changed since.
The owner's `sign` (release.py) is `sign_version` too, with the main key.
"""
import base64
import contextlib
import getpass
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, *(os.path.normpath(os.path.join(HERE, '..', '..', d)) for d in ('release', 'installer'))]  # python3 -I leaves them off
import cleansearch  # noqa: E402  the clean test
import freshfolder  # noqa: E402
import lastsearch  # noqa: E402  the last search's receipt, and how a receipt is read and written
import publishversion  # noqa: E402  the publishing workflow's own making of a Version's compose file
import rescue  # noqa: E402  the laptop's own check, with the keys it accepts
import versionfile  # noqa: E402

REPO = versionfile.REPO
PLACE = f'https://api.github.com/repos/{REPO}/releases'  # the `place` the publishing workflow writes for a draft in REPO
APP_FOLDER = os.path.expanduser('~/code/' + REPO.partition('/')[2])  # the app's clone, where the owner tags a Version
KEY_FOLDER = os.path.expanduser('~/kaijuflow-test/signing-keys')  # rules.md, "Secrets stay out of both repos"
SIGNED_FOLDER = os.path.expanduser('~/.local/share/kaijuflow-signed')
SEARCHED_FOLDER = os.path.expanduser(lastsearch.FOLDER)  # the receipts of searched images (#1278), and of the last searches (#1283)
SIGNATURE_FILE = versionfile.FILE + '.sig'
TESTED_FILE = 'tested.json'  # beside the signature: what the blank machine's test passed (#707)
SAVED_FILES, SAVED_ABOUT = 'files', 'about.json'  # beside it too: the draft's files, and its title and notes, as they were signed (#1287)
UPDATE, FAILURE = 'the update from ', 'the forced failure from '  # the two steps of that test, each with the older Version's number
OTHER = {'main': 'spare', 'spare': 'main'}
SHORTEST = 16  # letters in a password: the locked file will be in a cloud, where a short one could be guessed
# In the image, the folders of Node's and Linux's files and the packages: any other folder is ours
OTHERS = (*(f'{top}/*' for top in ('bin', 'etc', 'home', 'lib', 'opt', 'root', 'sbin', 'tmp', 'usr', 'var')), 'app/node_modules/*')
SHOWN = 20  # finds
with open(os.path.abspath(__file__), 'rb') as _f:
    SOURCE = _f.read()  # now, as it was loaded: the file can change while a search runs
TOOL = freshfolder.owners_line('signversion.py')  # as the owner types it
SIGN = f"ck-owner {freshfolder.owners_line('release.py')} sign"
FINISH = SIGN.removesuffix('sign') + 'finish'
USAGE = __doc__.split('\n\n')[1]


class Stop(Exception):
    """signversion.py stops here; the message says why, and `after` what that leaves."""

    def __init__(self, message, after='Nothing was changed.'):
        super().__init__(message)
        self.after = after


def fresh_folder():
    """Stop when these tools are in an old or changed folder (freshfolder.py)."""
    if why := freshfolder.refusal(HERE):
        raise Stop(why)


def key_path(which, kind='key'):
    return os.path.join(KEY_FOLDER, f'kaijuflow-{which}.{kind}')


def openssl(*args, password=None, data=None):
    """openssl's answer. The password goes through a pipe, where no list of running programs shows it (`fd:PASSWORD`)."""
    read, write = os.pipe()
    try:
        with os.fdopen(write, 'wb') as f:
            f.write((password or '').encode('utf-8', 'surrogateescape') + b'\n')
        return subprocess.run([rescue.OPENSSL, *(a.replace('fd:PASSWORD', f'fd:{read}') for a in args)], env={},
                              input=data or b'', capture_output=True, pass_fds=[read])
    finally:
        os.close(read)


def sign(path, password, data):
    """The signature of `data` by the locked key file `path`, or None when the password does not open it."""
    with tempfile.NamedTemporaryFile(prefix='kf-sign-') as f:
        f.write(data)
        f.flush()
        r = openssl('pkeyutl', '-sign', '-rawin', '-inkey', path, '-passin', 'fd:PASSWORD', '-in', f.name, password=password)
    return r.stdout if r.returncode == 0 else None


def own_terminal():
    """Stop unless the owner is at a terminal of their own: a password typed in a chat would be kept and sent."""
    try:
        os.close(os.open('/dev/tty', os.O_RDWR))
        own = 'CLAUDECODE' not in os.environ
    except OSError:
        own = False
    if not own:
        raise Stop('This asks for your password, so it only runs in a terminal window of your own, never in a chat.\n'
                   'Open a new terminal window and type the same line there.')


def ask(question):
    with warnings.catch_warnings():
        warnings.simplefilter('error', getpass.GetPassWarning)  # rather stop than show what is typed
        return getpass.getpass(question)


def new_password(which):
    other = OTHER[which]
    while True:
        password = ask('New password: ')
        if len(password) < SHORTEST:
            print(f'That is too short: at least {SHORTEST} letters, please. Four or five words will do.')
        elif ask('The same password: ') != password:
            print('The two were not the same. Once more, from the start.')
        elif os.path.exists(key_path(other)) and sign(key_path(other), password, b'a try') is not None:
            print(f"That is your {other} key's password. Choose another, so that forgetting one leaves you the other.")
        else:
            return password


def write_new(path, data):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def make(which):
    own_terminal()
    if os.path.lexists(key_path(which)) or os.path.lexists(key_path(which, 'public')):
        raise Stop(f'Your {which} key was already made, and it is never replaced. Its file is {key_path(which)},\n'
                   'and the copy is in your cloud.')
    print(f'This makes your {which} key: one small file, locked with a password you choose now.\n\n'
          'Choose a long password: four or five words that have nothing to do with each other.\n'
          'Write it down first, and not in the cloud where the file will be.\n'
          'Nothing shows while you type. That is normal.\n')
    password = new_password(which)
    print('One moment...')
    private = openssl('genpkey', '-algorithm', 'ED25519')
    public = openssl('pkey', '-pubout', '-outform', 'DER', data=private.stdout)
    # 16 rounds of scrypt: over a second for each guess at the password
    locked = openssl('pkcs8', '-topk8', '-scrypt', '-scrypt_N', '16384', '-scrypt_r', '8', '-scrypt_p', '16', '-passout',
                     'fd:PASSWORD', password=password, data=private.stdout)
    for r in (private, public, locked):
        if r.returncode != 0:
            raise Stop(f'openssl could not make the key: {r.stderr.decode(errors="replace").strip()}')
    line = base64.b64encode(public.stdout).decode()
    os.makedirs(KEY_FOLDER, mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.new-', dir=KEY_FOLDER) as folder:  # tried first, then put in place whole
        new = os.path.join(folder, 'key')
        write_new(new, locked.stdout)
        if not rescue.signed(b'a try', sign(new, password, b'a try') or b'', [line]):
            raise Stop('The new key did not work when it was tried.')
        signal.signal(signal.SIGINT, signal.SIG_IGN)  # from here the key is made: Ctrl+C is too late to stop it
        os.link(new, key_path(which))  # never over another
    write_new(key_path(which, 'public'), line.encode() + b'\n')
    print(f'\nDone. Your {which} key is made, and it works. It is this file:\n\n    {key_path(which)}\n\n'
          'Next: copy that file into your own cloud (not GitHub).\n'
          f'Then tell the AI: "the {which} key is made". Never type the password there.')


def public():
    for which in OTHER:
        if os.path.exists(key_path(which, 'public')):
            with open(key_path(which, 'public')) as f:
                print(f'{which}: {f.read().strip()}')
        else:
            print(f'The {which} key is not made yet ({TOOL} make {which}).', file=sys.stderr)


def gh(*args):
    r = subprocess.run(['gh', *args, '--repo', REPO], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        unseen = "\nA draft shows only with the owner's key: the owner types the same line with `ck-owner` before it."
        raise Stop(f'GitHub says: {r.stderr.strip() or "nothing"}' + (unseen if 'release not found' in r.stderr else ''))
    return r.stdout


def release_file(number, name):
    """The bytes of a file on Version `number`'s Release."""
    with tempfile.TemporaryDirectory(prefix='kf-sign-') as folder:
        gh('release', 'download', versionfile.tag(number), '--pattern', name, '--dir', folder)
        with open(os.path.join(folder, name), 'rb') as f:
            return f.read()


def version_file(number):
    """The exact bytes of the Version file on the Release of Version `number`, draft or published, and what it says."""
    data = release_file(number, versionfile.FILE)
    return data, read_version_file(number, data)


def read_version_file(number, data):
    """What `data`, the Version file of Version `number`, says; Stop when it cannot be used."""
    try:
        says = json.loads(data)
    except ValueError:
        raise Stop(f"Codename: Kaiju {number}'s {versionfile.FILE} is not JSON.") from None
    why = versionfile.fault(says, number)
    if why:
        raise Stop(f"Codename: Kaiju {number}'s {versionfile.FILE} cannot be used: {why}.")
    return says


def draft_version_file(number):
    """The same, of a Version that is still a draft."""
    if not json.loads(gh('release', 'view', versionfile.tag(number), '--json', 'isDraft'))['isDraft']:
        raise Stop(f'Codename: Kaiju {number} is already published, and a Version is signed before that.')
    return version_file(number)


def save_image(ref, path):
    """The image `ref` names by its fingerprint, as `docker save` writes it, in the file `path`; Stop unless all of it is there."""
    for argv in (['pull', '--quiet', ref], ['save', '--output', path, ref]):
        r = subprocess.run(['docker', *argv], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise Stop(f'Docker could not get the image: {r.stderr.strip() or "it does not say why"}')

    def blob(digest):
        return 'blobs/' + digest.replace(':', '/')
    try:
        with tarfile.open(path) as tar:
            about = json.load(tar.extractfile(blob(versionfile.fingerprint_of(ref))))
            for part in (about['config'], *about['layers']):  # a list of several images has neither
                tar.getmember(blob(part['digest']))
    except (KeyError, TypeError, ValueError, tarfile.TarError):
        raise Stop(f'What Docker saved is not the whole image {ref}.') from None


def receipt(ref, about):
    """(its path, its exact bytes) of the receipt for the image `ref` names, searched as `about` says (cleansearch.search); None
    when that search cannot have one. It shows no word or secret: two fingerprints."""
    if 'fingerprint' not in about:
        return None
    image = versionfile.fingerprint_of(ref)
    how = hashlib.sha256(about['fingerprint'].encode() + SOURCE).hexdigest()  # with this file: which image it gets, and OTHERS
    return os.path.join(SEARCHED_FOLDER, image.replace(':', '-') + '.json'), json.dumps({'image': image, 'search': how}).encode() + b'\n'


def searched_before(right):
    """Whether `right`, a receipt(), is on this computer: a file of this account that nobody else can open, byte for byte. In any
    doubt it is not, and the image is searched again."""
    return right is not None and lastsearch.own_bytes(right[0], len(right[1]) + 1) == right[1]


def keep_receipt(right):
    """Write the receipt(), whole or not at all. One that cannot be kept only costs the next search its time."""
    path, data = right
    try:
        lastsearch.write_own(path, data)
    except OSError as e:
        print(f'No receipt could be kept of this search, so the image is searched again next time: {e.strerror}')


def search_image(ref, saved):
    """(the clean test's finds in the image `ref` names, its receipt()), once it is saved in the file `saved`."""
    with contextlib.suppress(OSError):
        os.remove(os.path.join(SEARCHED_FOLDER, versionfile.fingerprint_of(ref).replace(':', '-') + '.json'))  # it did not hold
    save_image(ref, saved)
    about = {}
    return cleansearch.search(cleansearch.Files(saved, OTHERS), about=about), receipt(ref, about)


def refuse_finds(number, data, says, image=True, source=False, last=False, so='it is not signed and must not be published'):
    """Stop when the clean test finds anything in Version `number`'s draft (or, for `last`, on its published Release), or cannot look at all of it: its title, its notes,
    its files, which must be the ones the Version file (`data`, and what it `says`) names, and with `image` the whole image, unless
    a receipt says that this same search found nothing in it before.
    `so` says what a find in a draft stops.
    With `source`, then also when the draft is not what the commit the owner tagged makes (refuse_unlike_source).
    Returns the Release's title and notes, {'name', 'body'}, and {name: bytes} of all its files, exactly as they were searched.
    Any search voids the receipt of an earlier last search; with `last` (last_search) a clean one writes a new one, of exactly
    what it read, and Stop when the owner's signature is not on it or not right."""
    release = json.loads(gh('release', 'view', versionfile.tag(number), '--json', 'isDraft,name,body,assets'))
    try:
        lastsearch.void(number)
    except OSError as e:
        raise Stop(f'The receipt of an earlier last search could not be removed ({e.strerror}): {e.filename}') from None
    with tempfile.TemporaryDirectory(prefix='kf-sign-') as top:
        files, saved = os.path.join(top, 'files'), os.path.join(top, 'image.tar')
        os.mkdir(files)
        gh('release', 'download', versionfile.tag(number), '--dir', files)
        for name, right in ((versionfile.FILE, versionfile.fingerprint(data)), *((name, says.get(part)) for part, name in versionfile.PARTS.items())):
            try:
                with open(os.path.join(files, name), 'rb') as f:
                    same = versionfile.fingerprint(f.read()) == right
            except FileNotFoundError:
                same = False
            if not same:
                raise Stop(f"Codename: Kaiju {number}'s {name} is not the one its Version file names.")
        there = {}
        for name in os.listdir(files):
            with open(os.path.join(files, name), 'rb') as f:
                there[name] = f.read()
        if last:
            if SIGNATURE_FILE not in there:
                raise Stop(f"The owner's signature is not on Codename: Kaiju {number} yet, so this cannot be its last search.")
            if not rescue.signed(data, there[SIGNATURE_FILE]):
                raise Stop(f'The signature on Codename: Kaiju {number} is not right for its Version file. Tell the AI.')
        things = [cleansearch.Text('its title', release['name']), cleansearch.Text('its notes', release['body']), cleansearch.Files(files),
                  cleansearch.Text("the files' names", '\n'.join(f"{a['name']} {a['label']}" for a in release['assets']))]
        about, new = {}, None
        finds = cleansearch.search(*things, about=about)
        if image and searched_before(receipt(says['codename_kaiju'], about)):
            print('Its image was searched before and nothing was found. Neither the image nor the search changed since, so it is not searched again.')
        elif image:
            more, new = search_image(says['codename_kaiju'], saved)
            finds = list(dict.fromkeys([*finds, *more]))  # why a search could not run is said once
        if finds:
            more = [f'and {len(finds) - SHOWN} more'] if len(finds) > SHOWN else []
            said = [f'Something old or private is in the draft of Codename: Kaiju {number}, or it could not be searched, so',
                    f"{'it must not be published' if last else so}. Tell the AI:"] if release['isDraft'] else [
                    f'Something old or private is in Codename: Kaiju {number}, which is published, or it could not be searched.', 'Tell the AI at once:']
            raise Stop('\n'.join([*said, *finds[:SHOWN], *more]))
        if new:
            keep_receipt(new)
        if source:
            refuse_unlike_source(number, says, files)
        if last:
            labels = {a['name']: a['label'] for a in release['assets']}
            if set(labels) != set(there):
                raise Stop(f'The files of Codename: Kaiju {number} changed while they were searched. Type the same line again.')
            try:
                lastsearch.keep(lastsearch.describe(number, release['name'], release['body'], {
                    name: (labels[name], versionfile.fingerprint(content)) for name, content in there.items()}, versionfile.fingerprint_of(says['codename_kaiju'])))
            except OSError as e:
                raise Stop(f'Nothing was found, but the receipt of this search could not be written ({e.strerror}), so it does not count as the\n'
                           'last one. Tell the AI.') from None
    return {'name': release['name'], 'body': release['body']}, there


def refuse_unlike_source(number, says, files):
    """Stop unless the draft of Version `number`, its files in the folder `files` and its Version file saying `says`, is what
    the commit the owner tagged v<number> in the app's clone makes: that commit named, its installer/ programs byte for byte,
    and its development compose file made into the Version's as the publishing workflow makes it, AltMount's pin with it;
    Codename: Kaiju's image in its own repository, and the place the workflow writes, where computers look from then on."""
    image = versionfile.FINGERPRINT.match(says['codename_kaiju']).group(1)  # its form was checked (versionfile.fault)
    if image != versionfile.IMAGE:
        raise Stop(f"The draft of Codename: Kaiju {number} names the image {says['codename_kaiju']}, which is not Codename: Kaiju's image\n"
                   f'in {versionfile.IMAGE}. Tell the AI: it must not be published.')
    if says.get('place') != PLACE:
        raise Stop(f"The draft of Codename: Kaiju {number} tells computers to look for Versions at {says.get('place')!r}, not at\n"
                   f'{PLACE}. Tell the AI: it must not be published.')
    tag = versionfile.tag(number)
    commit = tagged(number)
    if commit is None:
        raise Stop(f'There is no tag {tag} in {APP_FOLDER}, where you tag a Version, so its draft cannot be held against what\n'
                   f'you tagged. Fetch the tags there first: git -C {APP_FOLDER} fetch origin --tags --force')
    if says['commit'] != commit:
        raise Stop(f"The draft of Codename: Kaiju {number} was built from commit {says['commit'][:7]}, but {tag} in {APP_FOLDER} is\n"
                   f'commit {commit[:7]}. Tell the AI: it must not be published until the two are the same.')
    right = {name: app_git('show', f'{commit}:installer/{name}') for name in (publishversion.PROGRAM_FILE, publishversion.RESCUE_FILE)}
    dev, altmount = app_git('show', f'{commit}:{publishversion.COMPOSE_FILE}'), None
    right[publishversion.COMPOSE_FILE] = None  # when the commit has none, or one the workflow could not make a Version's from
    if dev is not None:
        try:
            compose, altmount = publishversion.version_compose(dev.decode('utf-8'), number, says['codename_kaiju'])
            right[publishversion.COMPOSE_FILE] = compose.encode()
        except (UnicodeDecodeError, publishversion.Failed, publishversion.Refused):
            pass
    for name, data in right.items():
        with open(os.path.join(files, name), 'rb') as f:
            if data is None or f.read() != data:
                raise Stop(f"The draft of Codename: Kaiju {number}'s {name} is not the one commit {commit[:7]} ({tag} in {APP_FOLDER})\n"
                           'makes. Tell the AI: it must not be published until the draft is built again from that commit.')
    if says['altmount'] != altmount:
        raise Stop(f"The draft of Codename: Kaiju {number} names AltMount {says['altmount']}, but commit {commit[:7]} pins\n"
                   f'{altmount}. Tell the AI: it must not be published until the draft is built again from that commit.')


def tagged(number):
    """The commit the owner tagged v<number> in the app's clone; None when there is none."""
    commit = app_git('rev-parse', '--verify', '--quiet', f'refs/tags/{versionfile.tag(number)}^{{commit}}')
    return commit and commit.decode().strip()


def app_git(*args):
    """The bytes git writes for `args` in the app's clone, or None when it fails (no clone, no such tag or file)."""
    try:
        r = subprocess.run(['git', '-C', APP_FOLDER, *args], capture_output=True, stdin=subprocess.DEVNULL)
    except OSError:
        return None
    return r.stdout if r.returncode == 0 else None


def last_search(number):
    """The last search of Version `number`, the one way in for another tool (`finish`, #1287); `search` makes the same one: all of it is searched and held against
    the tagged commit with the owner's signature on it, and the receipt the lookout asks for is written (lastsearch.py). Stop, and
    no receipt, on a find, on any difference, without the right signature and from an old or changed folder (#1275). A draft, or a
    published one after a wanted edit."""
    fresh_folder()
    refuse_finds(number, *version_file(number), source=True, last=True)


def search_version(number):
    files = json.loads(gh('release', 'view', versionfile.tag(number), '--json', 'assets'))['assets']
    last = SIGNATURE_FILE in [f['name'] for f in files]
    refuse_finds(number, *version_file(number), source=True, last=last)
    print(f'Codename: Kaiju {number}: Nothing old or private was found in its title, its notes, its files or its image, and it is what\n'
          f'the commit tagged {versionfile.tag(number)} makes.')
    print('This was the last search, and its receipt is kept: after any change on the Release, type the same line again.' if last else
          "This was not the last search: the owner's signature is not on it yet.")


def kept(number, name):
    """The path of a file kept on this computer with Version `number`'s signature."""
    return os.path.join(SIGNED_FOLDER, versionfile.tag(number), name)


def kept_signature(number, data):
    """The signature kept for Version `number`, when it is right for `data`, the Version file on its Release now."""
    try:
        with open(kept(number, SIGNATURE_FILE), 'rb') as f:
            signature = f.read()
    except FileNotFoundError:
        raise Stop(f'Codename: Kaiju {number} is not signed yet. The owner signs it: {SIGN} {number}') from None
    if not rescue.signed(data, signature):
        raise Stop(f'The draft of Codename: Kaiju {number} changed since it was signed. Sign it again: {SIGN} {number}')
    return signature


def save(number, data, signature, about, files):
    """Keep what was signed on this computer: the Version file `data`, its signature, and the draft's title and notes (`about`) and
    `files` as refuse_finds gave them. The signature goes first and comes last: with it there, all of the rest is."""
    with contextlib.suppress(FileNotFoundError):
        os.remove(kept(number, SIGNATURE_FILE))
    with contextlib.suppress(FileNotFoundError):
        shutil.rmtree(kept(number, SAVED_FILES))
    for name, content in files.items():
        if name != SIGNATURE_FILE:  # of an earlier signing
            lastsearch.write_own(os.path.join(kept(number, SAVED_FILES), name), content)
    for name, content in ((SAVED_ABOUT, json.dumps(about).encode()), (versionfile.FILE, data), (SIGNATURE_FILE, signature)):
        lastsearch.write_own(kept(number, name), content)


def saved(number):
    """What `save` kept of Version `number`: (its Version file's bytes, what that says, its signature, the draft's title and notes, and
    {name: bytes} of the draft's files). Stop unless the signature is right for that Version file and each file it names is the one it names."""
    again = f'So it is signed again: {SIGN} {number}'
    try:
        with open(kept(number, SIGNATURE_FILE), 'rb') as f:
            signature = f.read()
    except FileNotFoundError:
        raise Stop(f'Codename: Kaiju {number} is not signed yet. The owner signs it: {SIGN} {number}') from None
    files = {}
    try:
        with open(kept(number, versionfile.FILE), 'rb') as f:
            data = f.read()
        with open(kept(number, SAVED_ABOUT), encoding='utf-8') as f:
            about = json.load(f)
        for name in os.listdir(kept(number, SAVED_FILES)):
            with open(os.path.join(kept(number, SAVED_FILES), name), 'rb') as f:
                files[name] = f.read()
        whole = isinstance(about, dict) and set(about) == {'name', 'body'}
    except (OSError, ValueError):
        whole = False
    if not whole:
        raise Stop(f"What was saved of Codename: Kaiju {number}'s draft when it was signed is not whole. {again}")
    if not rescue.signed(data, signature):
        raise Stop(f'The Version file saved of Codename: Kaiju {number} is not the one that was signed. {again}')
    says = read_version_file(number, data)
    for name, right in ((versionfile.FILE, versionfile.fingerprint(data)), *((name, says.get(part)) for part, name in versionfile.PARTS.items())):
        if name not in files or versionfile.fingerprint(files[name]) != right:
            raise Stop(f"The saved {name} of Codename: Kaiju {number} is not the one its signed Version file names. {again}")
    return data, says, signature, about, files


def tested(number, data):
    """What the blank machine's test (versiontest.py, #707) passed with exactly this Version file: {'versionFile', 'passed':
    [the steps], 'done': whether that was all of them, 'rehearsal': False}. A draft built again starts from nothing."""
    fresh = {'versionFile': versionfile.fingerprint(data), 'passed': [], 'done': False, 'rehearsal': False}
    try:
        with open(kept(number, TESTED_FILE), encoding='utf-8') as f:
            record = json.load(f)
    except (FileNotFoundError, ValueError):
        return fresh
    ours = isinstance(record, dict) and record.get('versionFile') == fresh['versionFile'] and record.get('rehearsal') is False
    return {**fresh, **record} if ours and isinstance(record.get('passed'), list) else fresh


def order(number):
    """A number to sort by: a Test Version comes before its Version."""
    base, test = versionfile.NUMBER.match(number).groups()
    return [int(p) for p in base.split('.')], int(test.rpartition('.')[2]) if test else float('inf')


def older_versions(number):
    """{number: its Version file, read} of the newest published Version to update from."""
    releases = json.loads(gh('release', 'list', '--limit', '1000', '--json', 'tagName,isDraft'))
    numbers = [r['tagName'][1:] for r in releases if not r['isDraft'] and versionfile.number_of_tag(r['tagName'])]
    numbers = sorted((n for n in numbers if order(n) < order(number)), key=order)

    def newest_with_updater(some):
        for n in reversed(some):
            v = version_file(n)[1]
            if 'rescue' in v:
                return {n: v}
        return {}
    found = {} if is_test(number) else newest_with_updater([n for n in numbers if not is_test(n)])
    found = found or newest_with_updater([n for n in numbers if is_test(n)])
    if not found:
        raise Stop(f'There is no published Version or Test Version with the Updater before {number}, so nothing to update from.')
    return found


def refuse_untested(number, data):
    """Stop unless the blank machine's test passed whole with exactly this Version file: both steps, from the Version that is the
    newest published one to update from now."""
    record, line = tested(number, data), f'{freshfolder.owners_line("versiontest.py")} {number}'
    if record['done'] is not True or not any(UPDATE + str(step).removeprefix(FAILURE) in record['passed'] for step in record['passed'] if str(step).startswith(FAILURE)):
        raise Stop(f'Codename: Kaiju {number} has not passed its test on the blank machine, so its signature stays here.\n'
                   f'The AI runs it, without your key: {line}')
    for old in older_versions(number):
        if not {UPDATE + old, FAILURE + old} <= set(record['passed']):
            raise Stop(f'Codename: Kaiju {number} passed on the blank machine, but {old} is the newest published Version to update from now, and it\n'
                       f'was not tried from that one. So its signature stays here. The AI runs the test again, without your key: {line}')


def signed_draft(number, untested=False):
    """The Version file on the draft of Version `number` and what it says, when that is the one the owner signed and, but for
    `untested`, the one the blank machine's test passed with."""
    data, says = draft_version_file(number)
    kept_signature(number, data)
    if not untested:
        refuse_untested(number, data)
    return data, says


def attach(number):
    """Put the kept signature of Version `number` on its draft, if it is right for the Version file there now and, but for
    a Test Version, the blank machine's test passed with that file: the hold before a publish (#707). Before the upload the draft is
    searched again and held against the tagged commit."""
    data, says = signed_draft(number, untested=is_test(number))
    # Without the image: that is the one searched before it was signed. The tag may have moved since, to a copy made later
    refuse_finds(number, data, says, image=False, source=True, so='the signature does not go on it and it must not be published')
    gh('release', 'upload', versionfile.tag(number), kept(number, SIGNATURE_FILE), '--clobber')


def is_signed(number):
    """Whether what `save` kept is the draft of Version `number` as it is now: its Version file, which names its files, its title and its notes,
    built from the commit that is tagged now."""
    about = json.loads(gh('release', 'view', versionfile.tag(number), '--json', 'name,body'))
    data = draft_version_file(number)[0]
    try:
        kept_data, says, _, kept_about, _ = saved(number)
    except Stop:
        return False
    return (kept_data, kept_about, says['commit']) == (data, about, tagged(number))


def is_attached(number):
    """Whether the owner's signature, right for its Version file, is on the draft of Version `number`."""
    files = json.loads(gh('release', 'view', versionfile.tag(number), '--json', 'assets'))['assets']
    return SIGNATURE_FILE in [f['name'] for f in files] and rescue.signed(draft_version_file(number)[0], release_file(number, SIGNATURE_FILE))


def is_test(number):
    return bool(versionfile.NUMBER.match(number).group(2))


def locked_key(which='main'):
    """The path of the owner's locked key file; Stop when it is not here."""
    path = key_path(which)
    if not os.path.exists(path):
        raise Stop(f'Your {which} key is not on this computer. Copy its file from your cloud to this place:\n    {path}')
    return path


def sign_version(number, which='main', put_on=True):
    """Search the draft of Version `number`, hold it against the tagged commit, ask the owner's password and sign it: kept here with all of
    the draft (`save`), and on the draft at once for a Test Version, unless not `put_on`: `sign` of release.py (#1287) does that as a step of its own."""
    own_terminal()
    path = locked_key(which)
    data, says = draft_version_file(number)
    print(f'One or two minutes, please: Codename: Kaiju {number} is searched for anything old or private first.', flush=True)
    about, files = refuse_finds(number, data, says, source=True)
    print(f"Codename: Kaiju {number} is ready to sign. GitHub built it from commit {says['commit'][:7]}.\n"
          'Nothing shows while you type. That is normal.\n')
    for left in (2, 1, 0):
        signature = sign(path, ask(f"Your {which} key's password: "), data)
        if signature is not None:
            break
        print('That password does not open this key.' + (' Try again, or press Ctrl+C to stop.' if left else ''))
    else:
        raise Stop(f'To use your {OTHER[which]} key instead: ck-owner {TOOL} {number}{" spare" if which == "main" else ""}')
    if not rescue.signed(data, signature):
        raise Stop(f'Codename: Kaiju does not know this key: the public line of your {which} key is not in installer/rescue.py\n'
                   'here. Tell the AI.')
    save(number, data, signature, about, files)
    if is_test(number) and put_on:
        try:
            attach(number)
        except Stop as e:
            raise Stop(str(e), after='It is signed, but the signature is not on GitHub yet. Type the same line again.') from None


def say_signed(number):
    if is_test(number):
        print(f'\nDone. Codename: Kaiju {number} is signed, and the signature is on its draft. Tell the AI: "signed".')
    else:
        print(f'\nDone. Codename: Kaiju {number} is signed. The signature stays on this computer until the blank machine has tried\n'
              'this Version. Do not publish it yet. Tell the AI: "signed".')


def main(argv):
    os.umask(0o077)
    number = argv[0].removeprefix('v') if argv else ''
    try:
        if len(argv) == 2 and argv[0] == 'make' and argv[1] in OTHER:
            make(argv[1])
        elif argv == ['public']:
            public()
        elif len(argv) == 2 and argv[0] == 'search' and versionfile.NUMBER.match(argv[1].removeprefix('v')):
            fresh_folder()
            search_version(argv[1].removeprefix('v'))
        elif versionfile.NUMBER.match(number) and (len(argv) == 1 or len(argv) == 2 and argv[1] in OTHER):
            fresh_folder()
            sign_version(number, *argv[1:])
            say_signed(number)
        else:
            print(USAGE, file=sys.stderr)
            return 2
    except (KeyboardInterrupt, EOFError):
        print('\nStopped. Nothing was changed.', file=sys.stderr)
        return 1
    except Stop as e:
        print(f'\n{e}\n{e.after}', file=sys.stderr)
        return 1
    except (OSError, getpass.GetPassWarning) as e:
        print(f'\nIt did not work: {e}\nTell the AI what this says.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
