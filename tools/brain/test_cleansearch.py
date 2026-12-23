"""cleansearch.py, the clean test (#752): a planted word of every kind is found, wherever it is; a search that cannot run says no.
The words here are made up; only WordListTest reads the real list."""
import base64
import bz2
import gzip
import io
import json
import lzma
import os
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
import zlib
from unittest import mock

import cleansearch
from cleansearch import Files, Repo, Text, search

KEY = 'Zq7' + 'b7d204e6' * 3 + '5a'  # a made-up indexer key
with open(os.path.join(cleansearch.LAIR, 'LICENSE')) as _f:
    CREDIT = next(line for line in _f if line.startswith('Copyright'))  # the original app's
WHO = ('OffbeatOrphan', 'x@example.org')


def stand_in_home(home):
    """A made-up owner in `home`: with HOME set to it, the search has all its sources. For the tests of those that call it, too."""
    for path, text in (('.gitconfig', '[user]\n\tname = Josephine Bloggs\n\temail = jo@bloggs.example\n'),
                       (cleansearch.PRIVATE_WORDS[2:], '# made up\njb@post.example\nok: Josephine Baker\n'),
                       (f'{cleansearch.TEST_DIR[2:]}/{cleansearch.KEY_FILE}', json.dumps({'indexers': {'one': {'url': 'https://indexer.example', 'apikey': KEY}}}))):
        os.makedirs(os.path.dirname(os.path.join(home, path)), exist_ok=True)
        with open(os.path.join(home, path), 'w') as f:
            f.write(text)


MADE_UP_LIST = '# made up\neverywhere | the old name | mothra~wing\nours | a short one | (?<![a-z0-9])mw[-_]\n'


def stand_in_search(repo):
    """The search in `repo`, a test's copy of the tools, with the made-up word list."""
    for path in (*(f'tools/brain/{n}.py' for n in ('cleansearch', 'testbed', 'brainreport', 'common', 'livefeed')), 'tests/integration/parity/steplines.py'):
        os.makedirs(os.path.dirname(os.path.join(repo, path)), exist_ok=True)
        shutil.copy(os.path.join(cleansearch.LAIR, path), os.path.join(repo, path))
    with open(os.path.join(repo, 'tools/brain/clean-words.txt'), 'w') as f:
        f.write(MADE_UP_LIST)


def tar(files, mode='w'):
    """A tar file holding {name: bytes}."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode=mode) as t:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return out.getvalue()


class SearchCase(unittest.TestCase):
    made_up_list = True

    def setUp(self):
        self.top = tempfile.mkdtemp(prefix='kf-cleansearch-')
        self.addCleanup(shutil.rmtree, self.top, True)
        self.home, self.app, self.list = (os.path.join(self.top, n) for n in ('home', 'app', 'words.txt'))
        stand_in_home(self.home)
        with open(self.list, 'w') as f:
            f.write(MADE_UP_LIST)
        for patch in (mock.patch.dict(os.environ, {'HOME': self.home}), mock.patch.object(cleansearch, 'WORDS', self.list if self.made_up_list else cleansearch.WORDS)):
            patch.start()
            self.addCleanup(patch.stop)

    def git(self, *args, who=WHO, **more):
        env = {**os.environ, **{f'GIT_{w}_{k}': v for w in ('AUTHOR', 'COMMITTER') for k, v in zip(('NAME', 'EMAIL'), who)}}
        return subprocess.run(['git', '-C', self.app, *args], capture_output=True, text=True, check=True, env=env, **more).stdout.strip()

    def write(self, name, data):
        path = os.path.join(self.app, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(data if isinstance(data, bytes) else data.encode())

    def commit(self, text='One', **more):
        self.git('add', '-A', '-f')
        self.git('commit', '-q', '--allow-empty', '-m', text, **more)
        return self.git('rev-parse', 'HEAD')

    def new_repo(self):
        shutil.rmtree(self.app, True)
        os.makedirs(self.app)
        self.git('init', '-q', '-b', 'main')
        self.write('README.md', 'An app.\n')
        return self.commit()

    def one(self, finds, *parts):
        self.assertEqual(len(finds), 1, finds)
        for part in parts:
            self.assertIn(part, finds[0])


class RepoTest(SearchCase):
    def setUp(self):
        super().setUp()
        self.first = self.new_repo()

    def test_a_clean_repo_gives_nothing(self):
        self.git('tag', '-a', 'v1', '-m', 'One')
        self.assertEqual(search(Repo(self.app)), [])

    def test_a_word_of_every_kind_is_found(self):
        def file(name, data):
            return lambda: (self.write(name, data), self.commit())
        for kind, plant, *parts in (
                ('text', file('src/a.ts', 'one\ntwo Mothra-Wing\n'), 'src/a.ts:2', 'the old name'),
                ('a file name', file('src/mothra_wing.ts', ''), 'a file name, src/mothra_wing.ts'),
                ('a folder and a file', file('mothra/wing.ts', ''), 'a file name, mothra/wing.ts'),
                ('a binary file', file('a.png', b'\x89PNG\0\0\xffMothraWing\0'), 'a.png: the old name'),
                ('a binary file, two bytes a letter', file('a.bin', b'\xff\xfe' + 'MothraWing'.encode('utf-16-le')), 'a.bin: the old name'),
                ('a commit text', lambda: self.commit('Two\n\nfrom MothraWing'), 'its author and text', 'the old name'),
                ('an author', lambda: self.commit(who=('Mothra Wing', 'x@example.org')), 'its author and text', 'the old name'),
                ("an author's address", lambda: self.commit(who=('x', 'jo@bloggs.example')), 'its author and text', 'a private name'),
                ('a branch', lambda: self.git('branch', 'mothrawing-2'), 'a branch or tag, refs/heads/mothrawing-2'),
                ('a tag', lambda: self.git('tag', 'mothrawing-2'), 'a branch or tag, refs/tags/mothrawing-2'),
                ("a tag's text", lambda: self.git('tag', '-a', 'v1', '-m', 'mothrawing'), 'the tag ', 'the old name'),
                ('a link', lambda: (os.symlink('/x/mothrawing', os.path.join(self.app, 'l')), self.commit()), 'l:1: the old name')):
            with self.subTest(kind):
                self.new_repo()
                plant()
                finds = search(Repo(self.app))
                self.assertTrue(finds)
                for part in parts:
                    self.assertTrue(all(part in f for f in finds), finds)

    def test_a_word_taken_out_again_is_found_in_the_older_commit(self):
        self.write('a.txt', 'mothrawing')
        self.commit()
        self.write('a.txt', 'clean')
        last = self.commit()
        self.one(search(Repo(self.app)), 'a.txt:1')
        self.one(search(Repo(self.app, [last, '^' + self.first])), 'a.txt:1')

    def test_a_word_on_another_branch_is_found(self):
        self.git('switch', '-q', '-c', 'side')
        self.write('a.txt', 'mothrawing')
        self.commit()
        self.git('switch', '-q', 'main')
        self.one(search(Repo(self.app)), 'a.txt:1')

    def test_a_find_in_a_commit_names_a_branch_first_and_main_before_any_other(self):
        self.write('a.txt', 'mothrawing')
        self.commit()
        for ref in ('refs/pull/1/head', 'refs/tags/a', 'refs/heads/a'):
            self.git('update-ref', ref, 'HEAD')
        self.one(search(Repo(self.app)), 'a.txt:1', '(on the branch main)')
        self.write('a.txt', 'mothrawing\nmore')  # the same find in another commit is one find
        self.commit()
        self.one(search(Repo(self.app)), 'a.txt:1', '(on the branch main)')

    def test_a_private_name_in_the_name_of_what_holds_it_is_not_shown(self):
        self.git('switch', '-q', '-c', 'jo@bloggs.example')
        self.write('a.txt', 'mothrawing')
        self.commit()
        finds = search(Repo(self.app))
        self.assertTrue(any('a.txt:1' in f and '***' in f for f in finds), finds)
        self.assertNotIn('bloggs', ' '.join(finds))

    def test_only_the_commits_asked_for_are_searched(self):
        self.write('a.txt', 'mothrawing')
        old = self.commit()
        os.remove(os.path.join(self.app, 'a.txt'))
        new = self.commit()
        self.assertEqual(search(Repo(self.app, [new, '^' + old])), [])
        self.git('tag', '-a', 'v1', '-m', 'mothrawing')
        self.one(search(Repo(self.app, [self.git('rev-parse', 'refs/tags/v1'), '^' + new])), 'the tag ')

    def test_a_hooks_own_settings_do_not_send_it_to_another_repo(self):
        other, self.app = self.app, os.path.join(self.top, 'two')
        self.new_repo()
        self.write('a.txt', 'mothrawing')
        self.commit()
        with mock.patch.dict(os.environ, {'GIT_DIR': os.path.join(other, '.git')}):
            self.one(search(Repo(self.app)), 'a.txt:1')

    def test_a_history_it_cannot_read_whole_is_a_find(self):
        self.commit('Two')
        blob = self.git('rev-parse', 'HEAD:README.md')
        short = os.path.join(self.top, 'short')
        self.git('clone', '-q', '--depth', '1', 'file://' + self.app, short)
        self.one(search(Repo(short)), 'could not run', 'whole history')
        self.git('update-index', '--add', '--cacheinfo', f'160000,{self.first},sub')
        self.git('commit', '-q', '-m', 'Three')
        self.one(search(Repo(self.app)), 'sub: could not be looked into')
        os.remove(os.path.join(self.app, '.git', 'objects', blob[:2], blob[2:]))
        self.one(search(Repo(self.app)), 'could not run', 'does not have')


class FilesAndTextTest(SearchCase):
    def found(self, name, data, others=()):
        shutil.rmtree(self.app, True)
        self.write(name, data)
        return search(Files(self.app, others))

    def test_the_owners_names_keys_and_quotes_are_found_and_never_shown(self):
        made = '3f9a1c' + 'b7d204e6' * 3 + '5a'
        for name, text, what in (('src/a.ts', '// 15 s (owner, 2026-12-06: "make it quick")', "maybe the owner's words"),
                                 ('src/a.ts', ' * the owner said on #5\n * "make it quick"', "maybe the owner's words"),
                                 ('src/a.py', '# "make it quick" (owner)\n', "maybe the owner's words"),
                                 ('src/a.ts', f'fetch("{KEY}")', 'a key or a login of the test folder'),
                                 ('src/a.json', f'{{"apikey": "{made}"}}', 'a key in'), ('tests/a.xml', f'http://x/?t=get&amp;apikey={made}', 'a key in'),
                                 ('src/a.pem', '-----BEGIN PRIVATE KEY-----', 'a private key'),
                                 ('src/a.ts', '// for Josephine', 'a part of a private name'), ('src/a.ts', 'jb@post.example', 'a private name'),
                                 ('src/a.ts', f'open("{self.home}/x")', 'a private name')):
            with self.subTest(text):
                finds = self.found(name, text)
                self.one(finds, what)
                for secret in (KEY, made, 'Josephine', 'post.example', self.home):
                    self.assertNotIn(secret, finds[0])
        for name in ('Josephine Bloggs', 'josephine_bloggs', 'BloggsJosephine', 'jo@bloggs.example'):
            with self.subTest(name):
                finds = self.found('tests/a.json', json.dumps({'cast': name}))
                self.one(finds, 'a private name')
        self.assertNotIn(KEY, ''.join(self.found(f'src/{KEY}.ts', 'mothrawing')))

    def test_any_email_address_is_found_and_never_shown(self):  # the owner's decision of 2026-12-08: nobody's address goes public
        for name, data in (('src/a.ts', '// mail kim.lee@gojira.net.'), ('tests/a.xml', '<attr name="poster" value="Kim &lt;kim@163.com&gt;"/>'),
                           ('tests/a.json', '{"from": "KIM@GOJIRA.CO.UK"}'), ('a.md', 'kim%40gojira.net'), ('a.md', 'kim&#64;gojira.net'),
                           ('a.bin', b'\0\xff\x01kim@gojira.net\0'), ('a.bin', b'\xff\xfe' + 'kim@gojira.net'.encode('utf-16-le')),
                           ('a.gz', gzip.compress(b'kim@gojira.net')), ('a.ts', 'git@gojira.net'), ('a.ts', 'xgit@github.com'), ('a.ts', 'kim@notexample.net'),
                           ('a.ts', 'kim@example.org.gojira.net'), ('kim@gojira.net', 'x')):
            with self.subTest(data):
                finds = self.found(name, data)
                self.assertTrue(finds)
                for find in finds:
                    self.assertIn('an email address', find)
                    self.assertNotIn('gojira', find.lower())
        self.new_repo()
        self.commit(who=('x', 'kim@gojira.net'))
        self.assertTrue(all('its author and text' in f and f.endswith('an email address (on the branch main)') for f in search(Repo(self.app)) or ['']))
        for text in ('a@example.com b@mail.example.org poster@example.invalid x@y.invalid', 'git@github.com:a/b.git', cleansearch.STAND_IN[1],
                     'L@byrinth', 'L@byrinth.2012.DVDRip.x264', 'L@byrinth.mkv', 'logo@2x.png', 'x/y:v1@sha256:abc', 'npm i tsx@4.7.0', 't@t', '@media.x'):
            with self.subTest(text):
                self.assertEqual(self.found('src/a.ts', text), [])
        self.assertEqual(self.found('app/node_modules/x/a.js', 'kim@gojira.net', ['app/node_modules/*']), [])
        self.assertEqual(self.found('a.bin', b'\0\xff\x01k@g.ne\0\xff'), [])  # there by chance

    def test_the_two_addresses_every_built_distributor_holds_are_not_found(self):
        """The Rust program holds OpenSSL's credit line, and its own made-up message id with the next text right behind it."""
        credit = b'\0\0AES for x86_64, CRYPTOGAMS by <appro@openssl.org>\0\x90\xff'
        glued = b"\0\xfflimiting poollogin-test@kaiju.invalidThe provider's previous connections\0"
        for data in (credit, glued, credit + glued):
            with self.subTest(data):
                self.assertEqual(self.found('app/kaiju-distributor', data), [])
        for words in (b'someone@example-real.org', b'appro@other.org', b'login-test@kaiju.org', b'user@kaiju.com', b'someone@kaiju.invalidthe.org',
                      b'appro@openssl.org', b'<appro@openssl.org>', b'mail by <appro@openssl.org>', b'CRYPTOGAMS by appro@openssl.org',
                      b'CRYPTOGAMS by <kim@openssl.org>', b'CRYPTOGAMS by <appro@openssl.org.gojira.net>', b'CRYPTOGAMS by <appro@openssl.org',
                      b'login-test@kaiju.invalidkim@gojira.net'):
            with self.subTest(words):
                self.one(self.found('app/kaiju-distributor', credit + glued + b'\0' + words + b'\0\xff'), 'an email address')

    def test_what_may_go_public_is_not_found(self):
        for name, text in (('src/a.py', 'say("the owner", "is in")\n'), ('src/a.ts', "// 15 s (the owner's decision of 2026-12-06)"),
                           ('src/a.json', '{"apikey": "' + 'a' * 32 + '"}'), ('tests/a.json', '{"cast": ["Josephine Tey"]}'),
                           ('src/a.ts', '// Josephine Baker'), ('LICENSE', CREDIT),
                           ('src/a.ts', 'mothra has a wing; amw-x'), ('config.json', 'tar --no-same-owner && rm "a.tar.xz"'), ('a.bin', b'\0\x01mw-\x02\0')):
            with self.subTest(text):
                self.assertEqual(self.found(name, text), [])

    def test_a_real_key_with_a_made_up_row_beside_it_is_found(self):
        """#761: a test's own key is one sign over and over or a row of them; a real key with such a row added is still a key."""
        real = 'Ab3dE6gH9jK2mN5pQ8sT1vW4yZ7bC0eF3hJ6'
        for text, what in (('ghp_' + real + 'deadbeef', 'a GitHub token'), ('sk-' + real[:24] + '0123456789', "another service's key"),
                           ('apikey=' + '3f9a1cb7d204e6b7d204e6aaaaaaaa5a', 'a key in')):
            with self.subTest(text):
                self.assertIn(what, ''.join(search(Text('the notes', text))))
        for text in ('ghp_' + 'x' * 36, 'sk-0123456789' + 'a' * 14, 'apikey=' + 'deadbeef' * 4, 'token: ' + '0' * 40):
            with self.subTest(text):
                self.assertEqual(search(Text('the notes', text)), [])

    def test_a_key_shaped_as_a_uuid_or_a_random_run_is_found_but_not_a_key_written_in_words(self):
        """A TVDB key is a UUID, and other services' keys are random runs of letters and digits, not hex alone."""
        for text in ("apikey=3f2504e0-4f89-41d3-9a0c-0305e82c3301", "token: 'Xk29aLm4Qp7Rt2Vw9Yz3Bc8D'", 'API_KEY="Rt2Vw9Yz3Bc8DXk29aLm4Qp7f"'):
            with self.subTest(text):
                self.assertIn('a key in', ''.join(search(Text('the notes', text))))
        for text in ("apiKey: 'synthetic-indexer-key'", 'API_KEY=your-altmount-api-key', 'apikey=abc123', "token: 'abcdefghijklmnopqrstuvwxyz'",
                     "token: '" + 'a' * 23 + "1'", 'apikey=00000000-0000-0000-0000-000000000000'):
            with self.subTest(text):
                self.assertEqual(search(Text('the notes', text)), [])

    def test_the_login_every_copy_gets_is_no_secret(self):  # #1155: it is the app's own name in files
        kept = os.path.join(self.home, cleansearch.TEST_DIR[2:], 'copy.json')
        with open(kept, 'w') as f:
            json.dump({'login': 'codename-kaiju', 'password': 'made-up-password-of-a-copy'}, f)
        self.addCleanup(os.remove, kept)
        self.assertEqual(self.found('a.txt', 'cd ~/codename-kaiju'), [])
        self.one(self.found('a.txt', 'made-up-password-of-a-copy'), 'a key or a login of the test folder')

    def test_the_private_list_is_read_from_its_fixed_place_outside_every_repo(self):
        """#718's review: not from a build's work folder, which is pruned."""
        with open(os.path.join(self.home, '.config/kf-private/private-words.txt'), 'a') as f:
            f.write('Gigan Hale\n')
        self.assertIn('the notes:1: a private name', search(Text('the notes', 'for Gigan Hale')))
        self.assertNotIn('kaijuflow-notes', cleansearch.PRIVATE_WORDS)

    def test_a_private_name_of_three_words_is_looked_for_only_whole(self):
        """A project's name, of ordinary words that are on every page (#754). A person's, of two words, is looked for word by word."""
        with open(os.path.join(self.home, cleansearch.PRIVATE_WORDS[2:]), 'a') as f:
            f.write('The Humming Zorb\nGigan Hale\n')
        self.assertEqual(search(Text('the notes', 'The play starts, humming')), [])
        self.one(search(Text('the notes', 'the-humming-zorb')), 'the notes:1: a private name')
        self.one(search(Text('the notes', 'for Hale')), 'a part of a private name')

    def test_a_word_written_another_way_is_found(self):
        for text in ('mothra%20wing', 'mothra&#45;wing', 'mothra​wing', 'ｍｏｔｈｒａwing', 'mothra\n// wing', "'mothra' + 'wing'",
                     'mothra%2520wing', 'Mothra\\u0057ing', 'Mothra\\x57ing', 'Mothra\\u{57}ing', '\\u004dothra\\u0020\\u0057ing'):  # #761: escapes
            with self.subTest(text):
                self.assertIn('the notes:1: the old name', ''.join(search(Text('the notes', text))))

    def test_a_word_split_by_a_long_space_or_by_markup_is_found(self):
        """#761: a wordmark in a picture's text parts, a table's padding, a list over indented lines."""
        for text in ('Mothra        Wing', '["Mothra",\n            "Wing"]'):
            with self.subTest(text):
                self.assertIn('the notes:1: the old name', ''.join(search(Text('the notes', text))))
        for name, data in (('a.svg', '<text><tspan x="0">Mothra</tspan><tspan class="b">Wing</tspan></text>'), ('a.html', 'Mothra<b>Wing</b>')):
            with self.subTest(data):
                self.assertIn('the old name', ''.join(self.found(name, data)))
        self.assertEqual(self.found('a.html', '<h1>Mothra</h1>\n<p>The wing is</p>'), [])

    def test_a_word_with_accents_or_letters_of_another_alphabet_is_found(self):
        """#761: ä for a, a Cyrillic о or a Greek α for o and a: they look the same to a reader."""
        for text in ('Mothrä Wing', 'Mоthra Wing', 'Mothrα Wіng', 'MOTHRA WΙNG'):
            with self.subTest(text):
                self.assertIn('the notes:1: the old name', ''.join(search(Text('the notes', text))))
        self.assertIn('the notes:1: a private name', search(Text('the notes', 'Joséphine Blöggs')))
        self.assertEqual(search(Text('the notes', 'Città, Ведьма, Ελλάδα, naïve')), [])

    def test_a_word_in_base64_is_found(self):
        """#761: a picture written into a style sheet as a data: address, an address or a key packed the same way."""
        svg = base64.b64encode(b'<svg><text>MothraWing</text></svg>').decode()
        self.assertIn('the old name', ''.join(self.found('src/a.css', f'a {{ background: url("data:image/svg+xml;base64,{svg}") }}')))
        for words, what in (('kim@gojira.net', 'an email address'), (KEY, 'a key or a login of the test folder'),
                            ('for Josephine Bloggs', 'a private name'), ('MothraWing', 'the old name')):
            with self.subTest(words):
                for packed in (base64.b64encode(words.encode()), base64.urlsafe_b64encode(b'..' + words.encode()), base64.b64encode(b'.' + words.encode())):
                    finds = search(Text('the notes', f'x = "{packed.decode()}";'))
                    self.assertIn(what, ''.join(finds))
                    self.assertNotIn('gojira', ''.join(finds))
        lock = '"integrity": "sha512-' + base64.b64encode(bytes(range(7, 71))).decode() + '"\n'
        self.assertEqual(search(Text('package-lock.json', lock * 3 + 'aGVsbG8gd29ybGQsIGhlbGxvIHRoZXJl')), [])

    def test_a_word_inside_an_archive_is_found(self):
        zipped = io.BytesIO()
        with zipfile.ZipFile(zipped, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('a/b.txt', 'mothrawing ' * 9)
        word = b'mothrawing ' * 9
        for name, data in (('a.gz', gzip.compress(word)), ('a.bz2', bz2.compress(word)), ('a.xz', lzma.compress(word)), ('a.zip', zipped.getvalue()),
                           ('image.tar', tar({'blobs/1': tar({'app/a.js': word}, 'w:gz')})), ('layer', gzip.compress(tar({'app/mothrawing': b'x'})))):
            with self.subTest(name):
                self.assertTrue(any('the old name' in f for f in self.found(name, data)))
        self.one(self.found('a.gz', gzip.compress(word)[:-12]), 'a.gz: could not be looked into')

    @unittest.skipUnless(shutil.which('7z'), '7z is not on this computer')
    def test_a_word_inside_a_7z_or_rar_that_opens_is_found(self):
        """#761: a 7z or rar is opened with 7z when it opens; one that does not (a part of a set, a locked one) is read as bytes, as before."""
        os.makedirs(f'{self.top}/in')
        with open(f'{self.top}/in/notes.txt', 'w') as f:
            f.write('MothraWing ' * 50)
        subprocess.run(['7z', 'a', '-mx=9', f'{self.top}/a.7z', f'{self.top}/in/notes.txt'], check=True, capture_output=True)
        with open(f'{self.top}/a.7z', 'rb') as f:
            packed = f.read()
        self.assertNotIn(b'Mothra', packed)
        self.assertIn("a.7z: notes.txt:1: the old name", ''.join(self.found('a.7z', packed)))
        self.assertEqual(self.found('a.7z', packed[:len(packed) // 2]), [])

    def test_text_packed_in_a_picture_or_a_pdf_is_found(self):
        """#761: a picture's packed notes (zTXt, iTXt), as a drawing program writes the author or a comment, and a PDF's pages."""
        def chunk(kind, body):
            return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))

        def png(*chunks):
            return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 0, 0, 0, 0)) + b''.join(chunks) + chunk(b'IEND', b'')
        for name, data, what in (('a.png', png(chunk(b'zTXt', b'Comment\0\0' + zlib.compress(b'MothraWing'))), 'the old name'),
                                 ('a.png', png(chunk(b'iTXt', b'Author\0\1\0en\0Author\0' + zlib.compress(b'kim@gojira.net'))), 'an email address'),
                                 ('a.pdf', b'%PDF-1.4\n1 0 obj <</Filter /FlateDecode /Length 29>> stream\n' + zlib.compress(b'BT (MothraWing) Tj ET')
                                  + b'\nendstream\nendobj\n', 'the old name')):
            with self.subTest(name):
                self.assertIn(what, ''.join(self.found(name, data)))
        self.assertEqual(self.found('a.png', png(chunk(b'iTXt', b'Title\0\0\0\0\0An app'), chunk(b'IDAT', zlib.compress(b'\0\0')))), [])
        self.one(self.found('a.png', png(chunk(b'zTXt', b'Comment\0\0' + zlib.compress(b'MothraWing')[:-3]))), 'could not be looked into')

    def test_vendored_source_is_other_peoples_and_ours_beside_it_is_not(self):
        words = 'fn main() {} // the owner said "make it quick", mw-x'
        self.assertEqual(self.found('distributor/crates/nntp/src/pool.rs', words), [])
        self.assertNotEqual(self.found('distributor/crates/reactor/src/main.rs', words), [])

    def test_in_other_peoples_files_only_unmistakable_words_count(self):
        theirs = '// the owner said "make it quick", Josephine, mw-x -----BEGIN PRIVATE KEY'
        self.assertEqual(len(self.found('app/node_modules/x/a.js', theirs)), 4)
        self.assertEqual(self.found('app/node_modules/x/a.js', theirs, ['app/node_modules/*']), [])
        for text in ('mothrawing', 'Josephine Bloggs', KEY):
            self.assertEqual(len(self.found('app/node_modules/x/a.js', text, ['app/node_modules/*'])), 1)
        for mode in ('w', 'w:gz'):  # a saved image's layer holds theirs and ours: the files in it decide, not its bytes as a whole (#754)
            with self.subTest(mode):
                self.assertEqual(self.found('blobs/1', tar({'usr/bin/x': theirs.encode()}, mode), ['usr/*']), [])
                self.assertEqual(len(self.found('blobs/1', tar({'app/dist/a.js': theirs.encode()}, mode), ['usr/*'])), 4)


class CannotRunTest(SearchCase):
    def no(self, *things, why='could not run'):
        self.one(search(*(things or (Text('a', 'clean'),))), why, 'could not run')

    def test_a_source_that_is_missing_or_empty_says_no(self):
        self.assertEqual(search(Text('a', 'clean')), [])
        for path, broken, why in ((self.list, 'mothrawing\n', 'the word list'), (self.list, '# none\n', 'the word list'),
                                  (os.path.join(self.home, cleansearch.PRIVATE_WORDS[2:]), '# none\nok: Josephine Baker\n', 'the list of private words'),
                                  (os.path.join(self.home, cleansearch.TEST_DIR[2:], cleansearch.KEY_FILE), '{"indexers": {}}', 'the key file')):
            with open(path) as f:
                good = f.read()
            with self.subTest(why):
                with open(path, 'w') as f:
                    f.write(broken)
                self.no(why=why)
                os.remove(path)
                self.no(why=why)
            with open(path, 'w') as f:
                f.write(good)

    def test_git_not_knowing_the_owner_says_no(self):
        with mock.patch.object(cleansearch, 'LAIR', self.top):  # outside this repo, whose own settings name them too
            os.remove(os.path.join(self.home, '.gitconfig'))
            self.no(why='Git has no user.name')

    def test_nothing_to_search_says_no(self):
        self.one(search(), 'could not run')
        os.makedirs(os.path.join(self.app, 'empty'))
        for thing in (Files(os.path.join(self.top, 'gone')), Files(self.app), Repo(os.path.join(self.top, 'gone')), Text('a', None), 'mothrawing'):
            with self.subTest(thing):
                self.no(thing)
        self.git('init', '-q')
        self.no(Repo(self.app), why='has no commit')
        first = self.new_repo()
        for revs in ([], ['main'], ['--all'], ['^' + first], ['f' * 40], first):
            with self.subTest(revs):
                self.no(Repo(self.app, revs))

    def test_the_command_exits_0_only_when_nothing_was_found(self):
        self.new_repo()

        def run(*args, **more):
            return subprocess.run([sys.executable, '-I', os.path.join(cleansearch.HERE, 'cleansearch.py'), *args], capture_output=True, text=True, **more)
        for args, words in ((('repo', self.app), ''), (('files', self.app + '/README.md'), ''), (('text', 'notes'), 'An app.')):
            r = run(*args, input=words)
            self.assertEqual((r.returncode, r.stdout), (0, 'Nothing old or private was found.\n'), r.stderr)
        r = run('text', 'the notes', input='Kaiju Flow')
        self.assertEqual((r.returncode, r.stdout), (1, "the notes:1: the old app name: 'Kaiju Flow'\n1 found\n"))
        self.assertEqual(run('files', '/no/where').returncode, 1)
        self.assertNotEqual(run().returncode, 0)


class WordListTest(SearchCase):
    made_up_list = False

    def test_the_old_name_is_found_in_every_spelling_and_the_new_one_is_fine(self):
        for text in ('kaijuflow', 'KaijuFlow', 'Kaiju Flow', 'kaiju-flow', 'KAIJU_FLOW', '~/kaijuflow-test', 'com.kaijuflow.addon', 'kf-wait-agent',
                     'KF_IMAGE', '[KF-STEP]', 'x-kf-tag'):
            with self.subTest(text):
                self.assertTrue(search(Text('a', text)))
        self.assertEqual(search(Text('a', 'Codename Kaiju, Codename: Kaiju, codename-kaiju, codename_kaiju, CODENAME_KAIJU_PORT, com.codenamekaiju.addon, '
                                          f'github.com/OffbeatOrphan/Codename-Kaiju, {" ".join(cleansearch.STAND_IN)}\n{CREDIT}')), [])

    def test_the_old_name_is_found_written_the_japanese_way(self):
        for text in ('Kaijuu Flow no Yaiba', 'KAIJŪ FLOW', 'Kaijû-Flow', 'kaizyuu flow', 'Kaijū Furō', 'カイジュウフローの刃', 'カイジュー・フロー',
                     'ｶｲｼﾞｭｳﾌﾛｰ', 'native: "\\u30ab\\u30a4\\u30b8\\u30e5\\u30a6\\u30d5\\u30ed\\u30fc"'):
            with self.subTest(text):
                self.assertTrue(search(Text('a', text)))
        self.assertEqual(search(Text('a', 'Kaiju no Yaiba, カイジュウの刃, フロー, a flow of kaiju')), [])

    def test_kf_alone_is_found_where_people_write_it_and_not_in_base64_or_a_built_file(self):
        for text in ('the KF app', "username: 'kf'", 'https://kf.example.org', 'Film.2023.1080p.x264-KF', 'const kf = 1;', '(Kf)'):
            with self.subTest(text):
                self.assertTrue(search(Text('a', text)))
        self.assertEqual(search(Text('a', '"integrity": "sha512-Ab+kf/Zz9q==", Ab/kf=, pkf, 4kf')), [])

    def test_kf_glued_to_a_word_is_found_but_not_the_7z_formats_own_names(self):
        for text in ("addMovie('kfgone', t)", 'synthetic try-it bytes kfslow', "startsWith('kfdead')", 'KFTop', 'x264-KFSM11'):
            with self.subTest(text):
                self.assertTrue(search(Text('a', text)))
        self.assertEqual(search(Text('a', 'kFilesInfo = 0x05, kFolder = 0x0B, kFilesInfoPropertyIds, Ab+kfZz9, ckfoo, 4kfx')), [])

    def test_a_review_rounds_label_a_story_a_seam_or_a_spec_review_is_found_where_people_write_it(self):
        for text in ('(r2 nit 10)', '(r2: it did nothing)', 'R2 #3', 'a failed setup, r2)', '(story 37, ', '// Story 24: the backup',
                     'over HTTP (seam 2)', "'seam 2: the setup state'", '// Spec review a1: the verdict'):
            with self.subTest(text):
                self.assertTrue(search(Text('a', text)))
        self.assertEqual(search(Text('a', "{ id: 'r2', name: 'Small first' }, ar2, r22, the story of a seam, a review of the spec, "
                                          'x264-R2D2')), [])
        os.makedirs(self.app)
        self.write('dist/app.js', 'var kf=1,b=kf(2);\n')
        self.assertEqual(search(Files(self.app)), [])

    def test_an_indexer_account_number_in_a_link_is_found_but_not_its_stand_in(self):
        for text in ('<link>https://indexer.example/getnzb/ab12.nzb&amp;i=123456&amp;r=***</link>', '/getnzb/ab12.nzb&i=4521&r=x',
                     'https://indexer.example/api?i=98765&t=get'):
            with self.subTest(text):
                self.assertTrue(search(Text('a', text)))
        self.assertEqual(search(Text('a', '/getnzb/ab12.nzb&amp;i={USER}&amp;r={KEY}, ?id=123456, &t=search, pi=3.14, x=1&ii=22')), [])

    def test_a_clock_time_with_a_zone_offset_is_found_but_not_one_in_utc(self):
        """An offset other than UTC tells the computer's time zone: a capture's times are written in UTC."""
        for text in ('time=2026-11-30T18:41:51.584-06:00 level=WARN', 'at 2026-12-01 09:00:00+0530', '"2026-12-01T07:13:00-05:00"'):
            with self.subTest(text):
                self.assertTrue(search(Text('a', text)))
        self.assertEqual(search(Text('a', '2026-12-01T00:41:51.584Z, 00:41:51+00:00, 00:41:51-0000, 12:00:00, v1.2.3-06, 2026-12-01')), [])

    def test_an_account_number_inside_a_base64_link_is_found(self):
        """The recording proxy's links hold the indexer's link in base64: the barrier reads inside them."""
        packed = base64.urlsafe_b64encode(b'https://indexer.example/getnzb/ab12.nzb&i=123456&r={KEY}').decode().rstrip('=')
        self.assertIn('in base64: an indexer account number', ''.join(search(Text('a', f'<link>@@STANDIN@@/nzb/{packed}</link>'))))
        clean = base64.urlsafe_b64encode(b'https://indexer.example/getnzb/ab12.nzb&i={USER}&r={KEY}').decode().rstrip('=')
        self.assertEqual(search(Text('a', f'<link>@@STANDIN@@/nzb/{clean}</link>')), [])


class InsideNotesTest(SearchCase):
    """Ticket numbers and the owner's decisions (#896), with the real word list: only in a repo's own files."""
    made_up_list = False

    def finds(self, text, name='src/a.ts'):
        self.new_repo()
        self.write(name, text)
        self.commit()
        return search(Repo(self.app))

    def found(self, what, *texts):
        for text in texts:
            with self.subTest(text):
                finds = self.finds(f'const a = 1;\n{text}\n')
                self.assertTrue(finds and all(f.startswith(f'src/a.ts:2: {what}') for f in finds), finds)

    def test_a_ticket_number_is_found(self):
        self.found('a ticket number', '/** The name lookup (#746): what TMDB says */', '// #745 point 5: no extra wait', '# see #58, then', "test('#777: a name', f)",
                   '// as before #803.', '// spec #323; the rest', '[#587](x.md)', '// ticket 896 has it', '// Spec 718, the split', '// merged in pull request #893',
                   '// see ticket 896.', '// spec 896.', '// as ticket\n// 896 says', '/* the spec\n * #7 */', '// PR 901', '// PR#901', '// pull request 901', '// issue 896',
                   '// GH-896', '// ticket no. 896', '// nr#896', '// ticket #7', '// why: #896; more', '// see "#896"', '// color: as in #896;')
        self.assertTrue(self.finds('a', 'tests/unit/ticket-896.test.ts'))

    def test_a_decision_of_the_owners_is_found(self):
        self.found("the owner's decision", "// 2 s, the owner's decision", '// 1.8 s, as the owner set it', "// (the owner's choice)", "// The owner's rules:", "// the owner's 2 s",
                   '// as the owner decided', '// The Owner wants it so', '// the owner\u2019s numbers', '// decided by the owner', '// a decision of the owner',
                   '/* a minute, as the owner\n * decided */',
                   "// a minute (the owner's, 2026-12-09)", "// (owner's decision)", "// owner's pick of 2026-11-30", "// (the owner's later choice)", '// the owner has decided',
                   '// the owner now wants it', '// the owner also said so', "// the owner's final decision", "// the owner's call", "// at the owner's request",
                   "// the owner's preference", "// the owner's OK", '// the owner confirmed it', '// the owner told us', '// the owner does not want it', '// picked by the owner',
                   '// confirmed by the owner', '// per the owner', '// (owner, 2026-12-09)', '// 2026-12-09, the owner')
        self.found('a note of the decisions', '// never marked dead (ADR 0004)', '// see docs/adr/0015-x.md', '// GLOSSARY: Plain spellings', '// see GLOSSARY.md',
                   '// dead (ADR\n// 0004)', '// (GLOSSARY Try it)')
        self.found("an inside review's label", '// Review spec 1: each has 2 s', '// (review standards 1: a rule)', "test('not both answered (Spec 3)', f)", '// Review\n// spec 2')

    def test_the_date_of_a_decision_is_found(self):
        self.found("a decision's date", '// Decided 2026-12-12: it goes', '// 30 s each (set 2026-12-09)', '// agreed on 2026-12-09', '// the rules (2026-12-09)',
                   '// as it is (2026-12-09, after a trial)', '// the full check of 2026-12-09', '// the diagnosis 2026-12-08: slow',
                   '// (set\n// 2026-12-09)', '// decided\n// 2026-12-09', '// decided: 2026-12-09', '// the decision, 2026-12-09', '// 2026-12-09: decided', '// (2026-12-09: the rule)',
                   '// (on 2026-12-09)', '// the trial of 2026-12-09', '// so since 2026-12-09', '// measured 2026-12-09', '// measured on 2026-12-09', '// decided on Dec 9')

    def test_the_lairs_own_tests_are_found(self):
        self.found("the Lair's own tools", '# includes check:brain', '# see tools/brain/x.py')

    def test_what_looks_like_an_inside_note_is_not_found(self):
        for text in ('color: #333;', "const grey = '#111', red = \"#1234\";", '// altmount names it so (kipsilabs/altmount#1096)',
                     '// https://github.com/kipsilabs/altmount/issues/1096', '<a href="https://example.org/a#123">', 'secr&#101;t', '- #1 A made-up change',
                     "git('commit', '-m', 'Merge pull request #12 from x')", "for word in ('#12', 'x'):", '// #2 still checked, #3 still grabbed', 'const n = a#b;',
                     "// the owner's signature, the owner's main and spare key", '// only the repo owner publishes a Version', '// not signed by the owner',
                     'const owner = settings.owner; owner.set(1);', 'users_folder(laptop, owner, 2)', "// the old file's owner is kept", "assert.equal(owner, 'x')",
                     '// captured on 2026-12-01 from TMDB', "firstAired: '2026-12-09', set: 1", '// downloaded on 2026-11-24', "// the version of curl's answer (2023-10-20)", 'a 2026-01-01-120000-0.1.1 b',
                     'border: 1px solid #333;', 'background: linear-gradient(#111, #222 40%);', 'color:#333;', 'color: #999 !important;', '<p class="bg-[#123]">',
                     "border: '1px solid #333',", '// source #12 in the list', "'prepare #12'", '// replies captured (2026-12-01)', '// aired (2026-01-01)', '// the 7z spec 7.1',
                     '// review the spec: 12 parts', '<input class="pr-16 text-sm">'):
            with self.subTest(text):
                self.assertEqual(self.finds(text + '\n'), [])

    def test_a_services_captured_answer_and_a_text_are_not_searched_for_them(self):
        """A show's plot can hold any number; in a pull request's text a number is the app's own."""
        self.assertEqual(self.finds('{"plot": "Agent #746"}', 'tests/fixtures/tmdb/a.json'), [])
        self.assertEqual(search(Text('a pull request', 'As #123 says')), [])
        self.assertTrue(self.finds('{"plot": "Agent #746"}', 'src/a.json'))
        for path in ('tests/fixtures/mine.json', 'tests/fixtures/release-rule/table.tsv', 'tests/a4/cases.json'):  # written by hand
            self.assertTrue(self.finds('{"why": "as #746 says"}', path), path)
