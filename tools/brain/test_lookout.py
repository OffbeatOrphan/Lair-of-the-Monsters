"""lookout.py, the lookout over everything public (#755): a planted word raises an alert, wherever it is; no answer is never "nothing
found". Real git against a folder that stands in for GitHub, a web server that answers as its API does, a made-up alert and
systemctl. The words are made up (test_cleansearch.py)."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import cleansearch
import lookout
import test_signversion
from test_signversion import test_signature
from test_cleansearch import SearchCase
from test_freshfolder import NOT_WHOLE, git, up_to_date

R = f'/repos/{lookout.REPO}'
OWNER = lookout.REPO.split('/')[0]
DAY = 24 * 3600


class GitHub(ThreadingHTTPServer):
    """The API and the Release files' downloads: {path: what it answers}. `down` is the status it gives instead, by path."""

    def __init__(self):
        super().__init__(('127.0.0.1', 0), Answer)
        self.url = f'http://127.0.0.1:{self.server_port}'
        self.down, self.asked, self.logins = {}, [], []
        self.pages = {R: {'private': False, 'description': 'An app.', 'homepage': '', 'topics': ['usenet'], 'has_issues': False, 'has_projects': False,
                          'has_wiki': False, 'has_pages': False, 'has_discussions': False, 'has_pull_requests': True},
                      f'/users/{OWNER}': {'login': OWNER, 'name': None, 'bio': None},
                      **{f'{R}/{what}': [] for what in ('pulls', 'issues', 'pulls/comments', 'issues/comments', 'comments', 'releases', 'labels', 'milestones')},
                      f'/users/{OWNER}/gists': [], f'/users/{OWNER}/repos': [{'full_name': lookout.REPO, 'name': lookout.REPO.split('/')[1], 'description': 'An app.'}]}


class Answer(BaseHTTPRequestHandler):
    def do_GET(self):
        path, _, query = self.path.partition('?')
        self.server.asked.append(path)
        self.server.logins += self.headers.get_all('Authorization', [])
        status = self.server.down.get(path, 200 if path in self.server.pages else 404)
        page = self.server.pages.get(path) if status == 200 else {'message': 'no'}
        self.send_response(status)
        if isinstance(page, list):  # one thing a page, as GitHub gives a long list
            at = int(dict(p.split('=') for p in query.split('&')).get('page', 1))
            if at < len(page):
                self.send_header('Link', f'<{self.server.url}{path}?{query.split("&page=")[0]}&page={at + 1}>; rel="next"')
            page = page[at - 1:at]
        data = page if isinstance(page, bytes) else json.dumps(page).encode()
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


class LookoutCase(SearchCase):
    on = True

    def setUp(self):
        super().setUp()
        self.new_repo()
        self.main_folder = os.path.join(self.home, 'code/Lair-of-the-Monsters')
        os.makedirs(os.path.join(self.main_folder, 'tools/brain'))
        open(os.path.join(self.main_folder, 'tools/brain/lookout.py'), 'w').close()
        self.public = os.path.join(self.top, 'github.git')
        self.git('init', '-q', '--bare', '-b', 'main', self.public)
        self.push()
        self.github = GitHub()
        threading.Thread(target=self.github.serve_forever, daemon=True).start()
        self.addCleanup(self.github.server_close)
        self.addCleanup(self.github.shutdown)
        self.now = 1_800_000_000
        os.makedirs(os.path.join(self.top, 'bin'))
        self.program('bin/notify-send', 'shift; echo "$@" >> ~/alerts')
        self.program('bin/systemctl', 'echo "$@" >> ~/systemctl; [ ! -e ~/systemctl-fails ]')
        self.lair = os.path.join(self.top, 'lair')  # the folder it runs from, with a stand-in for its GitHub
        self.program('lair/tools/brain/lookout.py', 'true')
        up_to_date(self.lair)
        for patch in (mock.patch.object(lookout, 'FOLDER', self.lair), mock.patch.object(lookout, 'API', self.github.url), mock.patch.object(lookout, 'GIT', self.public),
                      mock.patch.object(lookout.time, 'time', lambda: self.now),
                      mock.patch.dict(os.environ, {'PATH': f"{self.top}/bin:{os.environ['PATH']}"})):
            patch.start()
            self.addCleanup(patch.stop)
        if self.on:
            self.run_it('on')
            self.github.asked.clear()

    def program(self, name, text):
        path = os.path.join(self.top, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(f'#!/bin/sh\n{text}\n')
        os.chmod(path, 0o755)

    def push(self, *refs):
        self.git('push', '-q', '--force', self.public, *(refs or ['main']))

    def run_it(self, *args):
        """(exit code, what it printed)"""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = lookout.main(list(args))
        return code, out.getvalue()

    def lines(self, name):
        path = os.path.join(self.home, name)
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return f.read().splitlines()

    @property
    def alerts(self):
        return self.lines('alerts')


class LookTest(LookoutCase):
    def test_nothing_old_is_said_and_raises_no_alert(self):
        code, said = self.run_it()
        self.assertEqual((code, self.alerts), (0, []), said)
        self.assertIn('Nothing old or private was found', said)

    def test_an_old_or_changed_folder_is_said_and_it_still_looks(self):
        """#1275: an alarm must not go silent, so what stops the release tools is only a warning here."""
        self.assertNotIn('Warning', self.run_it()[1])
        self.write('src/a.ts', 'MothraWing\n')
        self.commit()
        self.push()
        def changed():
            self.program('lair/tools/brain/lookout.py', 'false')
        def older():
            up_to_date(self.lair)
            git(self.lair, 'reset', '-q', '--hard', 'HEAD^')
        def no_answer():
            shutil.rmtree(self.lair + '.github')
        for make_it_so, why in ((changed, 'changes of its own'), (older, "not the ones on GitHub's main"), (no_answer, 'GitHub did not answer')):
            for how in ((), ('due',)):
                with self.subTest(why, how=how):
                    if how == ():
                        make_it_so()
                    code, said = self.run_it(*how)
                    self.assertEqual(code, 1, said)
                    self.assertIn('src/a.ts:1: the old name', said)
                    self.assertIn('Warning', said)
                    self.assertIn(why, said)
                    self.assertIn('code/Lair-of-the-Monsters', said)
        self.assertEqual(self.run_it('off')[0], 0)

    def test_a_planted_word_in_the_code_raises_an_alert_that_names_the_place_and_the_kind(self):
        self.write('src/a.ts', 'one\ntwo MothraWing\n')
        self.commit()
        self.push()
        code, said = self.run_it()
        self.assertEqual(code, 1)
        self.assertIn('src/a.ts:2: the old name', said)
        self.assertEqual(len(self.alerts), 1)
        self.assertIn('src/a.ts:2: the old name', self.alerts[0])

    def test_every_branch_tag_and_pull_request_is_searched(self):
        for ref in ('refs/heads/other', 'refs/tags/v1', 'refs/pull/3/head'):
            with self.subTest(ref):
                self.new_repo()
                self.write('b.txt', 'mothrawing')
                self.commit()
                self.push(f'HEAD:{ref}')
                code, said = self.run_it()
                self.assertEqual(code, 1, said)
                self.assertIn('b.txt:1: the old name', said)
                self.push(f':{ref}')

    def test_a_find_in_a_commit_names_what_holds_it(self):
        """#1279: the commit's number alone does not say where to look."""
        for ref, holder in (('refs/heads/other', 'on the branch other'), ('refs/tags/v1', 'in the tag v1'), ('refs/pull/3/head', 'in pull request #3'),
                            ('refs/pull/3/merge', 'in the test merge of pull request #3')):
            with self.subTest(ref):
                self.new_repo()
                self.write('b.txt', 'mothrawing')
                planted = self.commit('From MothraWing')
                self.commit('Later')
                self.push(f'HEAD:{ref}')
                code, said = self.run_it()
                self.assertEqual(code, 1, said)
                self.assertIn(f"the commit {planted[:10]}, its author and text:6: the old name: 'MothraWing' ({holder})\n", said)
                self.assertIn(f"b.txt:1: the old name: 'mothrawing' ({holder})\n", said)
                self.assertIn('2 found', said)
                self.push(f':{ref}')

    def test_a_planted_word_in_every_text_and_release_file_is_found(self):
        someone = {'login': 'someone'}
        pull = {'number': 3, 'title': 'Fix', 'body': 'x', 'user': someone, 'head': {'ref': 'fix'}}
        release = {'id': 7, 'tag_name': 'v1', 'name': 'One', 'body': 'New.', 'assets': []}
        file = {'name': 'app.py', 'size': 10, 'browser_download_url': f'{self.github.url}/files/app.py'}
        word = 'MothraWing'
        for path, page, place in (
                (R, {**self.github.pages[R], 'description': word}, "the repo's description"),
                (R, {**self.github.pages[R], 'topics': ['usenet', 'mothra-wing']}, "the repo's topics"),
                (f'/users/{OWNER}', {'login': OWNER, 'bio': f'I made {word}'}, "the account's bio"),
                (f'{R}/pulls', [{**pull, 'number': 2}, {**pull, 'title': word}], "pull request #3's title"),
                (f'{R}/pulls', [{**pull, 'body': f'x\n{word}'}], "pull request #3's body:2"),
                (f'{R}/pulls', [{**pull, 'head': {'ref': 'mothra-wing'}}], "pull request #3's head ref"),
                (f'{R}/pulls/3/reviews', [{'user': someone, 'body': word}], "a review of pull request #3's body"),
                (f'{R}/pulls/comments', [{'body': word, 'html_url': 'https://github.com/x/y/pull/3#r1'}], "a comment at pull/3#r1's body"),
                (f'{R}/issues/comments', [{'body': word, 'html_url': 'https://github.com/x/y/pull/3#c1'}], "a comment at pull/3#c1's body"),
                (f'{R}/comments', [{'body': word, 'html_url': 'https://github.com/x/y/commit/ab#c1'}], "a comment at commit/ab#c1's body"),
                (f'{R}/issues', [{'number': 4, 'title': word}], "ticket #4's title"),
                (f'{R}/releases', [{**release, 'body': f'New.\n\nFrom {word}'}], "the Release v1's body:3"),
                (f'{R}/releases', [{**release, 'assets': [{**file, 'label': word, 'browser_download_url': f'{self.github.url}/files/clean'}]}], "the Release v1's assets label"),
                (f'{R}/releases', [{**release, 'tag_name': 'v2'}, {**release, 'assets': [file]}], 'Release v1/app.py:1')):
            with self.subTest(place), mock.patch.dict(self.github.pages, {f'{R}/pulls': [pull], f'{R}/pulls/2/reviews': [], f'{R}/pulls/3/reviews': [],
                                                                          '/files/app.py': word.encode(), '/files/clean': b'print(1)\n\n', path: page}):
                code, said = self.run_it()
                self.assertEqual(code, 1, said)
                self.assertIn(place, said)
                self.assertIn('1 found', said)
                self.assertIn(place, self.alerts[-1])

    def test_a_planted_word_in_a_label_a_milestone_or_the_accounts_gists_is_found(self):
        """#761: a label or milestone shows on its own page, and the account's gists beside the app."""
        word = 'MothraWing'
        gist = {'id': 'abc', 'description': 'Notes', 'files': {'a.md': {'filename': 'a.md', 'raw_url': f'{self.github.url}/gist/a.md', 'size': 10}}}
        for path, page, place in (
                (f'{R}/labels', [{'name': 'bug'}, {'name': 'ok', 'description': f'from {word}'}], "the label ok's description"),
                (f'{R}/milestones', [{'number': 1, 'title': word}], "the milestone 1's title"),
                (f'/users/{OWNER}/gists', [{**gist, 'description': word}], "the gist abc's description"),
                (f'/users/{OWNER}/gists', [{**gist, 'files': {'b.md': {**gist['files']['a.md'], 'filename': f'{word}.md'}}}], "the gist abc's files b.md filename"),
                (f'/users/{OWNER}/gists', [gist], 'gist abc/a.md:1')):
            with self.subTest(place), mock.patch.dict(self.github.pages, {'/gist/a.md': word.encode(), path: page}):
                code, said = self.run_it()
                self.assertEqual(code, 1, said)
                self.assertIn(place, said)
                self.assertIn(place, self.alerts[-1])

    def test_another_public_repo_of_the_account_is_a_find(self):
        """#761: the Lair made public, or a new repo with old history, leads to the app; the lookout cannot read it all, so it says so."""
        self.github.pages[f'/users/{OWNER}/repos'] = [*self.github.pages[f'/users/{OWNER}/repos'], {'full_name': f'{OWNER}/Spare', 'name': 'Spare'}]
        code, said = self.run_it()
        self.assertEqual(code, 1, said)
        self.assertIn(f'{OWNER}/Spare', said)
        self.assertIn('another public repo of the account', self.alerts[-1])

    def test_the_lair_is_told_as_known_and_only_by_its_full_name(self):
        """#1279: the public working repos are public on purpose; every other repo is a find, however near its name."""
        repos = self.github.pages[f'/users/{OWNER}/repos']
        lair = 'OffbeatOrphan/Lair-of-the-Monsters'
        player = 'OffbeatOrphan/Orochi-Player-Dev'
        self.github.pages[f'/users/{OWNER}/repos'] = [
            *repos,
            {'full_name': lair, 'name': 'Lair-of-the-Monsters'},
            {'full_name': player, 'name': 'Orochi-Player-Dev'},
        ]
        for args in ((), ('due',)):  # `due` says again what the last look found
            code, said = self.run_it(*args)
            self.assertEqual((code, self.alerts), (0, []), said)
            self.assertIn(f'Known: {lair}', said)
            self.assertIn(f'Known: {player}', said)
        for name in (f'{lair}-2', f'{OWNER}/Lair', 'Someone/Lair-of-the-Monsters', f'{player}-2', 'Someone/Orochi-Player-Dev'):
            with self.subTest(name), mock.patch.dict(self.github.pages, {f'/users/{OWNER}/repos': [*repos, {'full_name': lair}, {'full_name': player}, {'full_name': name}]}):
                code, said = self.run_it()
                self.assertEqual(code, 1, said)
                self.assertIn(f'{name}: another public repo', said)
                self.assertIn('1 found', said)

    def test_what_github_itself_writes_is_no_find(self):
        comment = {'node_id': 'IC_a-mw-b', 'url': f'{self.github.url}/mw-1', 'author_association': 'OWNER', 'body': '"A line from a film"', 'html_url': 'https://github.com/x/y/pull/3#c1'}
        self.github.pages[f'{R}/issues/comments'] = [comment]
        self.assertEqual(self.run_it()[0], 0)

    def test_a_part_of_the_site_it_cannot_read_is_a_find(self):
        for part in ('wiki', 'discussions', 'projects', 'pages'):
            with self.subTest(part), mock.patch.dict(self.github.pages[R], {f'has_{part}': True}):
                code, said = self.run_it()
                self.assertEqual(code, 1)
                self.assertIn(part, said)

    def test_it_never_uses_a_login(self):
        with open(os.path.join(self.home, '.netrc'), 'w') as f:
            f.write('machine 127.0.0.1 login jo password made-up\n')
        with mock.patch.dict(os.environ, {'GH_TOKEN': 'made-up', 'GITHUB_TOKEN': 'made-up'}):
            self.run_it()
        self.assertTrue(self.github.asked)
        self.assertEqual(self.github.logins, [])


class LastSearchTest(LookoutCase):
    """#1283: each published Version above 0.8.0 is held against the receipt of its last search. The receipt is written by
    `signversion.py search` itself, on the draft as GitHub's command shows it, and compared with what the API gives a stranger."""

    def setUp(self):
        super().setUp()
        self.maker = test_signversion.VersionCase()
        self.maker.setUp()
        self.key = test_signature.ThrowawayKey()
        self.maker.put_keys_in(self.key.public)
        self.addCleanup(self.maker.doCleanups)
        self.receipts = os.path.join(self.home, lookout.lastsearch.FOLDER[2:])
        self.about = {}

    def make(self, number, signed=True):
        """A draft of `number`, with the owner's signature on it, searched a last time; then published."""
        folder = self.maker.release(number)
        if signed:
            with open(os.path.join(folder, lookout.versionfile.FILE), 'rb') as f:
                signature = self.key.sign(f.read())
            self.maker.put(os.path.join(folder, lookout.versionfile.FILE + '.sig'), signature)
        self.search(number)
        os.remove(os.path.join(folder, '.draft'))
        self.publish(number)
        return folder

    def search(self, number):
        r = subprocess.run([sys.executable, '-I', self.maker.path('repo/tools/brain/signversion.py'), 'search', number], env=self.maker.env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r)
        shutil.copytree(os.path.join(self.maker.home, lookout.lastsearch.FOLDER[2:]), self.receipts, dirs_exist_ok=True)

    def publish(self, *numbers, **changes):
        """What GitHub's API answers of the Releases of `numbers` as they are now, but for `changes`."""
        self.github.pages[f'{R}/releases'] = out = []
        for number in numbers:
            folder = os.path.join(self.maker.releases, 'v' + number)
            with open(os.path.join(folder, '.about')) as f:
                about = json.load(f)
            assets = []
            for name in sorted(n for n in os.listdir(folder) if n[0] != '.'):
                with open(os.path.join(folder, name), 'rb') as f:
                    data = f.read()
                self.github.pages[f'/files/{number}/{name}'] = data
                assets.append({'name': name, 'label': None, 'size': len(data), 'browser_download_url': f'{self.github.url}/files/{number}/{name}'})
            out.append({'tag_name': 'v' + number, 'draft': False, **about, 'assets': assets, **changes})

    def differs(self, *parts):
        """The one find there is names each of `parts`."""
        code, said = self.run_it()
        self.assertEqual(code, 1, said)
        self.assertIn('1 found', said)
        self.assertIn('is not what was searched last', said)
        for part in parts:
            self.assertIn(part, said)
        return said

    def no_proof(self, number='0.9.0'):
        code, said = self.run_it()
        self.assertEqual(code, 1, said)
        self.assertIn('1 found', said)
        self.assertIn(f'the Release v{number}: there is no receipt', said)

    def test_what_was_searched_last_is_no_find(self):
        self.make('0.9.0')
        self.assertEqual(self.run_it()[0], 0)
        for title, notes in (('App 0.9.0', 'What changed\r\n'), ('App 0.9.0', 'What changed\n')):
            self.publish('0.9.0', name=title, body=notes)
            code, said = self.run_it()
            self.assertEqual((code, self.alerts), (0, []), said)

    def test_other_line_ends_are_no_difference(self):
        folder = self.make('0.9.0')
        with open(os.path.join(folder, '.about'), 'w') as f:
            json.dump({'name': 'App 0.9.0', 'body': '## New\n\nOne\n  two\n'}, f)
        self.search('0.9.0')
        for notes in ('## New\r\n\r\nOne\r\n  two\r\n', '## New\n\nOne\n  two'):
            self.publish('0.9.0', body=notes)
            code, said = self.run_it()
            self.assertEqual(code, 0, said)
        for notes in ('## New\nOne\n  two\n', '## New\n\nOne\ntwo\n', '## New\n\nOne  two\n', '', None):
            with self.subTest(notes):
                self.publish('0.9.0', body=notes)
                self.differs('its notes')

    def test_any_difference_is_a_find_that_says_what_differs(self):
        folder = self.make('0.9.0')
        self.publish('0.9.0', name='App 0.9')
        said = self.differs('the Release v0.9.0', 'its title')
        self.assertNotIn('its notes', said)
        self.assertIn('its title', self.alerts[-1])
        self.publish('0.9.0')
        self.github.pages[f'{R}/releases'][0]['assets'][0]['label'] = 'Another name'
        self.differs("'s label")

        def swap(name, data):
            with open(os.path.join(folder, name), 'wb') as f:
                f.write(data)
            self.publish('0.9.0')
        swap('more.txt', b'more')
        self.differs('the file more.txt, which was not there')
        os.remove(os.path.join(folder, 'more.txt'))
        with open(os.path.join(folder, 'rescue.py'), 'rb') as f:
            right = f.read()
        swap('rescue.py', b'# other\n')
        self.differs('the file rescue.py')
        os.remove(os.path.join(folder, 'rescue.py'))
        self.publish('0.9.0')
        self.differs('the file rescue.py, which is gone')
        swap('rescue.py', right)
        self.assertEqual(self.run_it()[0], 0)
        name = lookout.versionfile.FILE
        with open(os.path.join(folder, name), 'rb') as f:
            version = json.loads(f.read())
        for image in (version['codename_kaiju'].split(':')[0] + ':' + 'e' * 64, 7):
            swap(name, json.dumps({**version, 'codename_kaiju': image}).encode())
            self.differs(f'the file {name}', 'its image')
        swap(name, b'no json')
        self.differs(f'the file {name}', 'its image')

    def test_a_find_prints_the_owners_whole_line_for_the_last_search(self):
        self.make('0.9.0')
        self.publish('0.9.0', name='App 0.9')
        whole = 'ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/signversion.py search 0.9.0'
        said = self.differs('its title', whole)
        self.assertIsNone(NOT_WHOLE.search(said), said)
        os.remove(os.path.join(self.receipts, 'last-v0.9.0.json'))
        code, said = self.run_it()
        self.assertEqual(code, 1, said)
        self.assertIn(whole, said)
        self.assertIsNone(NOT_WHOLE.search(said), said)

    def test_without_a_receipt_it_is_a_find(self):
        self.make('0.9.0')
        path = os.path.join(self.receipts, 'last-v0.9.0.json')
        with open(path) as f:
            whole = f.read()
        for what, text in (('empty', ''), ('cut short', whole[:-9]), ('another form', '[]'), ('a part missing', '{"version": "0.9.0"}'),
                           ("another Version's", whole.replace('"0.9.0"', '"0.9.1"')), ('odd files', whole.replace('"files": {', '"files": 7, "x": {'))):
            with self.subTest(what):
                with open(path, 'w') as f:
                    f.write(text)
                self.no_proof()
        with open(path, 'w') as f:
            f.write(whole)
        self.assertEqual(self.run_it()[0], 0)
        os.chmod(path, 0o644)
        self.no_proof()
        os.remove(path)
        self.no_proof()

    def test_a_search_before_the_signature_went_on_is_no_proof(self):
        self.make('0.9.0', signed=False)
        self.no_proof()

    def test_a_published_version_searched_again_after_a_wanted_edit_fits(self):
        folder = self.make('0.9.0')
        with open(os.path.join(folder, '.about'), 'w') as f:
            json.dump({'name': 'App 0.9.0', 'body': 'Better words'}, f)
        self.publish('0.9.0')
        self.differs('its notes')
        self.search('0.9.0')
        code, said = self.run_it()
        self.assertEqual(code, 0, said)

    def test_0_8_0_and_older_ones_are_left_alone(self):
        for number in ('0.8.0', '0.6.0', '0.8.0-test.3', '0.7.12'):
            self.maker.release(number)
        self.publish('0.8.0', '0.6.0', '0.8.0-test.3', '0.7.12')
        code, said = self.run_it()
        self.assertEqual(code, 0, said)
        for number in ('0.8.1', '0.10.0', '1.0.0', '0.8.1-test.1'):
            with self.subTest(number):
                self.maker.release(number)
                self.publish('0.8.0', number)
                self.no_proof(number)

    def test_a_file_github_does_not_give_is_cannot_tell(self):
        self.make('0.9.0')
        self.github.down['/files/0.9.0/rescue.py'] = 500
        code, said = self.run_it()
        self.assertEqual(code, 2, said)
        self.assertNotIn('searched last', said)


GITHUB = ('GitHub', 'noreply@github.com')


class TestMergeTest(LookoutCase):
    """#1279: GitHub's own test merge of a pull request, by its exact form. Its form is that of a real one (2026-12-22)."""

    def setUp(self):
        super().setUp()
        self.first = self.git('rev-parse', 'HEAD')
        self.git('switch', '-q', '-c', 'fix')
        self.older = self.commit('Older', who=cleansearch.STAND_IN)
        self.write('fix.txt', 'fixed')
        self.head = self.commit('Fix', who=cleansearch.STAND_IN)
        self.git('switch', '-q', 'main')
        self.write('main.txt', 'more')
        self.main = self.commit('More', who=cleansearch.STAND_IN)
        self.push('main', f'{self.head}:refs/pull/7/head')

    def merge(self, *parents, author=cleansearch.STAND_IN, committer=GITHUB, text=None, tree=None, to='refs/pull/7/merge'):
        """A merge commit, pushed to `to`; its number."""
        parents = parents or (self.main, self.head)
        who = {f'GIT_{w}_{k}': v for w, name in (('AUTHOR', author), ('COMMITTER', committer)) for k, v in zip(('NAME', 'EMAIL'), name)}
        sha = subprocess.run(['git', '-C', self.app, 'commit-tree', tree or self.head + '^{tree}', *(a for p in parents for a in ('-p', p)),
                              '-m', text or f'Merge {parents[1]} into {parents[0]}'],
                             env={**os.environ, **who}, capture_output=True, text=True, check=True).stdout.strip()
        self.push(f'{sha}:{to}')
        return sha

    def test_githubs_own_test_merge_is_told_as_known(self):
        for first in (self.main, self.first):  # main may have gone on since
            with self.subTest(first):
                sha = self.merge(first, self.head)
                for args in ((), ('due',)):
                    code, said = self.run_it(*args)
                    self.assertEqual((code, self.alerts), (0, []), said)
                    self.assertIn(f"Known: GitHub's own test merge of pull request #7 ({sha[:10]})", said)

    def test_a_near_miss_of_it_is_a_find(self):
        name, address = cleansearch.STAND_IN
        for what, parents, more in (
                ('three parents', (self.main, self.head, self.older), {}),
                ("another author's name", (), {'author': ('Someone', address)}),
                ("another author's address", (), {'author': (name, 'x@example.org')}),
                ("another committer's name", (), {'committer': ('Someone', GITHUB[1])}),
                ("another committer's address", (), {'committer': ('GitHub', 'someone@github.com')}),
                ('a first parent not on main', (self.older, self.head), {}),
                ("a second parent that is not a pull request's newest", (self.main, self.older), {}),
                ('the parents the other way round', (self.head, self.main), {}),
                ('on a branch', (), {'to': 'refs/heads/side'}),
                ('a tag', (), {'to': 'refs/tags/v9'})):
            with self.subTest(what):
                sha = self.merge(*parents, **more)
                code, said = self.run_it()
                self.assertEqual(code, 1, said)
                self.assertIn(f'the commit {sha[:10]}, its author and text', said)
                self.assertIn('an email address', said)
                self.assertNotIn('Known', said)
                self.push(f":{more.get('to', 'refs/pull/7/merge')}")

    def test_its_text_and_files_are_searched_as_any_others(self):
        self.write('b.txt', 'mothrawing')
        self.git('add', '-A')
        planted = self.git('write-tree')
        for more, find in (({'text': 'Merge MothraWing'}, 'its author and text:7: the old name'), ({'tree': planted}, 'b.txt:1: the old name'),
                           ({'text': f'Merge\n\n{GITHUB[1]}'}, 'its author and text:9: an email address'),
                           ({'text': f'committer {GITHUB[0]} <{GITHUB[1]}> 1 +0000'}, 'its author and text:7: an email address'),
                           ({'text': 'jo@bloggs.example'}, 'a private name')):
            with self.subTest(find):
                self.merge(**more)
                code, said = self.run_it()
                self.assertEqual(code, 1, said)
                self.assertIn(find, said)
                self.assertNotIn('its author and text:5', said)

    def test_no_other_search_accepts_it(self):
        """Door 1 names the commits, and the clean copy gives the whole folder."""
        sha = self.merge()
        for repo in (cleansearch.Repo(self.public), cleansearch.Repo(self.app, [sha, '^' + self.main])):
            finds = cleansearch.search(repo)
            self.assertEqual(len(finds), 1, finds)
            self.assertIn(f'the commit {sha[:10]}, its author and text:5: an email address', finds[0])


class NoAnswerTest(LookoutCase):
    def cannot_tell(self, *args):
        code, said = self.run_it(*args)
        self.assertEqual(code, 2, said)
        self.assertIn('Cannot tell', said)
        self.assertNotIn('Nothing old', said)
        return said

    def test_no_answer_is_said_and_never_nothing_found(self):
        self.github.pages[f'{R}/releases'] = [{'tag_name': 'v1', 'assets': [{'name': 'a', 'size': 1, 'browser_download_url': f'{self.github.url}/files/a'}]}]
        self.github.pages['/files/a'] = b'x'
        self.assertEqual(self.run_it()[0], 0)
        for path in (R, f'/users/{OWNER}', *(f'{R}/{what}' for what in ('pulls', 'issues', 'pulls/comments', 'issues/comments', 'comments', 'releases')), '/files/a'):
            for status in (403, 500):
                with self.subTest(path, status=status), mock.patch.dict(self.github.down, {path: status}):
                    self.assertIn(str(status), self.cannot_tell())
        for path, page in ((f'{R}/releases', {'message': 'odd'}), (f'{R}/pulls', b'<html>'), (f'{R}/issues', [7]), ('/files/a', b'')):
            with self.subTest(path, page=page), mock.patch.dict(self.github.pages, {path: page}):
                self.cannot_tell()
        with self.subTest('git'):
            os.rename(self.public, self.public + '-gone')
            self.assertIn('git', self.cannot_tell())
            os.rename(self.public + '-gone', self.public)
        with self.subTest('nobody there'), mock.patch.object(lookout, 'API', 'http://127.0.0.1:1'):
            self.cannot_tell()
        self.assertEqual(self.alerts, [])

    def test_what_could_be_read_is_searched_all_the_same(self):
        self.write('b.txt', 'mothrawing')
        self.commit()
        self.push()
        self.github.down[f'{R}/releases'] = 500
        code, said = self.run_it()
        self.assertEqual(code, 1)
        self.assertIn('b.txt:1: the old name', said)
        self.assertIn('Cannot tell about the rest', said)
        self.assertEqual(len(self.alerts), 1)

    def test_a_search_that_cannot_run_raises_an_alert(self):
        os.remove(self.list)
        code, said = self.run_it()
        self.assertEqual(code, 1)
        self.assertIn('The search could not run', self.alerts[0])

    def test_an_alert_that_did_not_go_out_is_said_and_tried_again(self):
        self.write('b.txt', 'mothrawing')
        self.commit()
        self.push()
        self.program('bin/notify-send', 'exit 3')
        code, said = self.run_it('due')
        self.assertEqual(code, 2)
        self.assertIn('b.txt:1', said)
        self.assertIn('The alert did not go out', said)
        self.program('bin/notify-send', 'shift; echo "$@" >> ~/alerts')
        self.assertEqual(self.run_it('due')[0], 1)
        self.assertEqual(len(self.alerts), 1)

    def test_a_day_without_a_whole_look_raises_one_alert_a_day(self):
        self.github.down[R] = 500
        self.now += DAY + 60
        for _ in range(3):  # just awake: the wifi may not be there yet
            self.cannot_tell('due')
            self.now += 900
        self.assertEqual(self.alerts, [])
        self.cannot_tell('due')
        self.assertEqual(len(self.alerts), 1)
        self.assertIn('could not look', self.alerts[0])
        self.assertIn('500', self.alerts[0])
        self.now += 900
        self.cannot_tell('due')
        self.assertEqual(len(self.alerts), 1)
        self.now += DAY
        self.cannot_tell('due')
        self.assertEqual(len(self.alerts), 2)
        self.github.down.clear()
        self.assertEqual(self.run_it('due')[0], 0)
        self.github.down[R] = 500
        self.now += DAY + 60
        self.cannot_tell('due')
        self.assertEqual(len(self.alerts), 2)

    def test_a_look_that_is_killed_each_time_raises_an_alert_too(self):
        self.now += DAY + 60
        for _ in range(5):
            with mock.patch.object(lookout, 'look', side_effect=KeyboardInterrupt), contextlib.suppress(KeyboardInterrupt):
                self.run_it('due')
        self.assertEqual(len(self.alerts), 1)
        self.assertIn('cut off', self.alerts[0])


class DueTest(LookoutCase):
    def due(self):
        """(exit code, whether it looked)"""
        self.github.asked.clear()
        code, _ = self.run_it('due')
        return code, bool(self.github.asked)

    def test_it_looks_after_a_push_and_once_a_day(self):
        self.assertEqual(self.due(), (0, False))
        self.commit('Two')
        self.push()
        self.assertEqual(self.due(), (0, True))
        self.assertEqual(self.due(), (0, False))
        self.push('HEAD:refs/heads/other')
        self.assertEqual(self.due(), (0, True))
        self.now += DAY - 60
        self.assertEqual(self.due(), (0, False))
        self.now += 60
        self.assertEqual(self.due(), (0, True))

    def test_the_same_finds_raise_an_alert_once_a_day_and_new_ones_at_once(self):
        self.write('b.txt', 'mothrawing')
        self.commit()
        self.push()
        self.assertEqual(self.due(), (1, True))
        self.assertEqual(self.due(), (1, False))  # still not "nothing found"
        self.run_it()
        self.assertEqual(len(self.alerts), 1)
        self.write('c.txt', 'mothrawing')
        self.commit()
        self.push()
        self.assertEqual(self.due(), (1, True))
        self.assertEqual(len(self.alerts), 2)
        self.now += DAY
        self.assertEqual(self.due(), (1, True))
        self.assertEqual(len(self.alerts), 3)

    def test_a_look_that_was_not_whole_is_done_again(self):
        self.commit('Two')
        self.push()
        self.github.down[R] = 500
        self.assertEqual(self.due(), (2, True))
        self.assertEqual(self.due(), (2, True))
        self.github.down.clear()
        self.assertEqual(self.due(), (0, True))

    def test_its_notes_unreadable_it_looks(self):
        with open(os.path.join(self.home, '.local/share/kf-run/lookout.json'), 'w') as f:
            f.write('{"refs"')
        self.assertEqual(self.due(), (0, True))


class SwitchTest(LookoutCase):
    on = False

    def timer(self):
        return os.path.exists(os.path.join(self.home, '.config/systemd/user/lookout.timer'))

    def test_before_the_repo_is_public_it_says_so_and_raises_no_alert(self):
        del self.github.pages[R]
        shutil.rmtree(self.public)
        for args in ((), ('due',), ('on',)):
            for _ in range(6):
                with self.subTest(args):
                    code, said = self.run_it(*args)
                    self.assertEqual(code, 2)
                    self.assertIn('There is no public repo', said)
                    self.assertIn('not switched on', said)
                    self.assertNotIn('Nothing old', said)
                    self.now += DAY
        self.assertEqual((self.alerts, self.timer(), self.lines('systemctl')), ([], False, []))

    def test_off_it_looks_but_raises_no_alert(self):
        self.write('b.txt', 'mothrawing')
        self.commit()
        self.push()
        code, said = self.run_it()
        self.assertEqual((code, self.alerts), (1, []))
        self.assertIn('not switched on', said)
        self.assertEqual(self.run_it('on')[0], 1)
        self.assertEqual(len(self.alerts), 1)

    def test_on_and_off(self):
        code, said = self.run_it('on')
        self.assertEqual(code, 0, said)
        self.assertIn('switched on', said)
        self.assertEqual(self.lines('systemctl'), ['--user daemon-reload', '--user enable --now lookout.timer'])
        self.assertTrue(self.timer())
        service = '\n'.join(self.lines('.config/systemd/user/lookout.service'))
        self.assertIn(f'{self.main_folder}/tools/brain/lookout.py due', service)  # not the folder it was started from
        self.assertIn('KillMode=process', service)
        self.run_it('off')
        self.assertFalse(self.timer())
        self.assertEqual(self.lines('systemctl')[2:], ['--user disable --now lookout.timer', '--user daemon-reload'])

    def test_a_look_from_a_wrong_folder_is_no_answer_for_ship(self):
        with mock.patch.object(lookout.freshfolder, 'refusal', return_value='an old folder'):
            self.assertEqual(self.run_it()[0], 0)
            self.assertIsNone(lookout.kept(900))
        with mock.patch.object(lookout.freshfolder, 'refusal', return_value=None):
            self.assertEqual(self.run_it()[0], 0)
        self.assertEqual(lookout.kept(900), [])

    def test_the_page_on_the_tools_names_the_timer_as_the_code_does(self):
        self.run_it('on')
        name = self.lines('systemctl')[-1].split()[-1]
        with open(os.path.join(lookout.HERE, 'README.md')) as f:
            line = next(li for li in f if li.startswith('- `lookout.py`'))
        self.assertIn(f'`{name}`', line)
        self.assertNotIn(f'-{name}', line)

    def test_it_is_not_on_when_the_timer_does_not_start_or_the_command_is_not_there(self):
        open(os.path.join(self.home, 'systemctl-fails'), 'w').close()
        code, said = self.run_it('on')
        self.assertEqual((code, self.timer()), (2, False), said)
        os.remove(os.path.join(self.home, 'systemctl-fails'))
        with mock.patch.object(lookout, 'COMMAND', os.path.join(self.home, 'missing-lookout.py')):
            code, said = self.run_it('on')
        self.assertEqual((code, self.timer()), (2, False), said)
        self.assertIn('is not there', said)

    def test_the_repo_gone_once_it_is_on_is_no_clean_answer(self):
        self.run_it('on')
        del self.github.pages[R]
        code, said = self.run_it()
        self.assertEqual(code, 2)
        self.assertIn('There is no public repo', said)

    def test_an_unknown_word_does_nothing(self):
        self.assertEqual(self.run_it('help-me')[0], 2)
        self.assertEqual(self.github.asked, [])


if __name__ == '__main__':
    unittest.main()
