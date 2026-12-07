"""appsplit.py (#718): today's repo can be split at any commit, the search finds what must not go public, and 0.1.0's notes
keep the two lines people copy."""
import os
import shutil
import subprocess
import tempfile
import unittest

import appsplit

WHO = ('ReyesPascal', 'x@users.noreply.github.com')


class SplitCase(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp(prefix='kf-appsplit-')
        self.addCleanup(shutil.rmtree, self.top, True)
        self.app = os.path.join(self.top, 'app')

    def git(self, *args, cwd=None):
        return subprocess.run(['git', *args], cwd=cwd or self.app, capture_output=True, text=True, check=True).stdout


class ThisRepoTest(SplitCase):
    """The repo as it is committed: a new file in neither list, or an edit that no longer fits, fails here and not on the day."""

    def test_the_app_is_made_with_the_licence_first(self):
        first, whole = appsplit.make(self.app, 'HEAD', *WHO)
        self.assertEqual(self.git('ls-tree', '-r', '--name-only', first).split(),
                         ['LICENSE', 'README.md', 'docs/assets/readme/README.md', 'docs/assets/readme/banner-dark.png',
                          'docs/assets/readme/banner-light.png', 'docs/assets/readme/banner.html', 'docs/upstream/UPSTREAM.md'])
        self.assertEqual(set(self.git('log', '--format=%an <%ae> %cn <%ce>').splitlines()), {'{0} <{1}> {0} <{1}>'.format(*WHO)})
        files = self.git('ls-tree', '-r', '--name-only', whole).splitlines()
        for path in ('src/server.ts', 'release/publishversion.py', 'installer/rescue.py', '.github/workflows/publish-version.yml'):
            self.assertIn(path, files)
        self.assertEqual([f for f in files if f.startswith(('tools/', '.claude/', 'docs/adr/', 'docs/agents/')) or f in ('CLAUDE.md', 'GLOSSARY.md')], [])
        self.assertNotIn('.github/workflows/altmount-watch.yml', files)
        self.assertEqual(self.git('status', '--porcelain'), '')
        with open(os.path.join(self.app, 'package.json')) as f:
            self.assertNotIn('brain', f.read())
        self.assertEqual([x for x in appsplit.look(self.app, []) if 'which is not here' in x], [])

    def test_strangers_may_read_the_pages_when_the_owner_says_so(self):
        files = appsplit.app_files(appsplit.REPO, 'HEAD', agent_pages=True)
        self.assertLessEqual({'GLOSSARY.md', 'CLAUDE.md', 'docs/agents/testing.md'}, set(files))
        self.assertIn(b'[docs/adr](docs/adr/)', files['README.md'][1])

    def test_a_folder_that_is_there_or_in_a_repo_is_refused(self):
        os.makedirs(self.app)
        for folder in (self.app, os.path.join(appsplit.REPO, 'tools', 'app')):
            with self.assertRaises(appsplit.Stop):
                appsplit.make(folder, 'HEAD', *WHO)
        self.assertEqual(os.listdir(self.app), [])

    def test_the_workshop_is_left_without_the_app(self):
        there = os.path.join(self.top, 'workshop')
        self.git('clone', '-q', '--no-hardlinks', appsplit.REPO, there, cwd=self.top)
        appsplit.rest(there)
        left = self.git('ls-files', cwd=there).splitlines()
        self.assertEqual(sorted({f.split('/')[0] for f in left}), ['.claude', '.github', '.gitignore', 'CLAUDE.md', 'DEVELOPING.md', 'GLOSSARY.md',
                                                                  'LICENSE', 'docs', 'package.json', 'tools'])
        self.assertIn('tools/brain/guard.py', left)
        self.assertNotIn('tools/brain/appsplit.py', left)


class ListsTest(unittest.TestCase):
    def test_a_file_in_neither_list_is_refused(self):
        with self.assertRaisesRegex(appsplit.Stop, 'new-thing/x is in neither list'):
            appsplit.in_app('new-thing/x')

    def test_an_edit_that_no_longer_fits_is_refused(self):
        with self.assertRaisesRegex(appsplit.Stop, 'README.md no longer holds'):
            appsplit.edited('README.md', b'another page\n')


class SearchTest(SplitCase):
    def found(self, name, text):
        shutil.rmtree(self.app, True)
        os.makedirs(os.path.join(self.app, os.path.dirname(name)))
        with open(os.path.join(self.app, name), 'w') as f:
            f.write(text)
        self.git('init', '-q')
        self.git('add', '-A')
        return appsplit.look(self.app, ['Jo Bloggs', 'bloggs.example', 'Josephine'])

    def test_what_must_not_go_public_is_found(self):
        key = '3f9a1c' + 'b7d204e6' * 3 + '5a'
        for name, text, what in (('src/a.ts', '// 15 s (owner, 2026-12-06: "make it quick")', 'maybe the owner'),
                                 ('src/a.ts', ' * the owner said on #5\n * "make it quick"', 'maybe the owner'),
                                 ('src/a.py', '# "make it quick" (owner)\n', 'maybe the owner'),
                                 ('src/a.md', 'by jo bloggs', 'a private name'), ('src/a.png', '\0\0jo@bloggs.example', 'a private name'),
                                 ('src/a.ts', '// for Josephine', 'a private name'), ('src/a.json', '{"by": "Jo Bloggs"}', 'a private name'),
                                 ('src/a.json', f'{{"apikey": "{key}"}}', 'a key in'), ('src/a.xml', f'http://x/?t=get&amp;apikey={key}', 'a key in'),
                                 ('src/a.pem', '-----BEGIN PRIVATE KEY-----', 'a private key'), ('src/a.md', 'See [it](gone.md).', 'a link to gone.md')):
            with self.subTest(text):
                found = self.found(name, text)
                self.assertEqual(len(found), 1, found)
                self.assertIn(what, found[0])
                self.assertNotIn(key, found[0])

    def test_what_may_go_public_is_not(self):
        for name, text in (('src/a.py', 'say("the owner", "is in")\n'), ('src/a.ts', '// 15 s (the owner\'s decision of 2026-12-06)'),
                           ('src/a.json', '{"apikey": "' + 'a' * 32 + '"}'), ('src/a.json', '{"cast": ["Josephine Baker"]}'), ('src/a.md', '[a](a.md#x), [b](https://x.example/y), [c](#z)')):
            with self.subTest(text):
                self.assertEqual(self.found(name, text), [])


class NotesTest(unittest.TestCase):
    def test_the_copied_lines_stay_and_the_old_numbers_go(self):
        line = '```sh\npython3 -c "x (#5)" && sudo python3 kaijuflow.py install v0.1.0\n```'
        body = f'## KaijuFlow 0.1.0\r\n\r\n{line}\n\n- Its files belong to root (#593).\n\n<details><summary>Every pull request in this Version (2)</summary>\n\n- #1 One\n- #2 Two\n\n</details>\n'
        self.assertEqual(appsplit.clean_notes(body), f'## KaijuFlow 0.1.0\n\n{line}\n\n- Its files belong to root.\n')
