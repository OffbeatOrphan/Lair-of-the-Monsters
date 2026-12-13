"""splitsave.py, everything saved before the split and the last look (#763; split-plan.md steps 5 to 7). Real git against a folder
that stands in for GitHub, a web server that answers as its API, its image registry and its downloads do, made-up gh, docker and
herdr, and a made-up settings folder.
    cd tools/brain/archive && PYTHONPATH=..:. python3 -m unittest discover -s . -t . -p 'test_splitsave.py'
"""
import contextlib
import hashlib
import io
import json
import os
import sqlite3
import tarfile
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import splitsave

R = f'/repos/{splitsave.REPO}'
IMG = f'/v2/{splitsave.IMAGE}'
TOKEN = 'gho_standin0123456789'
GIT_ID = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
          'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}


tarfile_open = tarfile.open


def sha(data):
    return 'sha256:' + hashlib.sha256(data).hexdigest()


class GitHub(ThreadingHTTPServer):
    """The API, the registry and the downloads at one address: {path: (bytes or JSON, headers)}; `down`: {path: status}."""

    def __init__(self):
        super().__init__(('127.0.0.1', 0), Answer)
        self.url = f'http://127.0.0.1:{self.server_port}'
        self.pages, self.down, self.asked, self.moved = {}, {}, [], {}

    def page(self, path, what, **headers):
        self.pages[path] = (what, headers)


class Answer(BaseHTTPRequestHandler):
    def do_GET(self):
        path, _, query = self.path.partition('?')
        self.server.asked.append((path, self.headers.get('Authorization')))
        if path in self.server.moved:
            self.send_response(302)
            self.send_header('Location', self.server.moved[path])
            self.send_header('Content-Length', '0')
            return self.end_headers()
        status = self.server.down.get(path, 200 if path in self.server.pages else 404)
        what, headers = self.server.pages.get(path, ({'message': 'Not Found'}, {})) if status == 200 else ({'message': 'no'}, {})
        self.send_response(status)
        if isinstance(what, list):  # two things a page, as GitHub gives a long list
            at = int(dict(p.split('=') for p in query.split('&') if '=' in p).get('page', 1))
            if at * 2 < len(what):
                self.send_header('Link', f'<{self.server.url}{path}?per_page=100&page={at + 1}>; rel="next"')
            what = what[(at - 1) * 2:at * 2]
        data = what if isinstance(what, bytes) else json.dumps(what).encode()
        for k, v in headers.items():
            self.send_header(k.replace('_', '-'), v)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


class World(unittest.TestCase):
    """GitHub with two branches, a tag, two pull requests (one of them the kept one), a ticket with a comment, a Release with one
    file and an image with two tags; the laptop's clone with a branch of its own; the everyday settings folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='kf-splitsave-')
        self.addCleanup(tmp.cleanup)
        self.top = tmp.name
        self.home = os.path.join(self.top, 'home')
        self.github = GitHub()
        threading.Thread(target=self.github.serve_forever, daemon=True).start()
        self.addCleanup(self.github.server_close)
        self.addCleanup(self.github.shutdown)
        self.make_repos()
        self.make_api()
        self.make_image()
        self.make_settings()
        os.makedirs(os.path.join(self.top, 'bin'))
        self.program('gh', f'[ "$1 $2" = "auth token" ] && echo {TOKEN}')
        self.program('docker', 'echo "$@" >> "$HOME/docker"; if [ "$1" = load ]; then cat > "$HOME/loaded.tar"; '
                               'python3 -I "$HOME/../names.py" "$HOME/loaded.tar"; fi')
        with open(os.path.join(self.top, 'names.py'), 'w') as f:  # what docker load says: each name in the archive's index
            f.write('import json, sys, tarfile\nt = tarfile.open(sys.argv[1])\n'
                    "for m in json.load(t.extractfile('index.json'))['manifests']:\n"
                    "    print('Loaded image:', m['annotations']['io.containerd.image.name'])\n")
        self.herdr([])
        self.program('herdr', 'cat "$HOME/herdr.json"')
        for patch in (mock.patch.object(splitsave, 'API', self.github.url), mock.patch.object(splitsave, 'REGISTRY', self.github.url),
                      mock.patch.object(splitsave, 'GIT', self.public), mock.patch.object(splitsave, 'LAIR', self.lair),
                      mock.patch.object(splitsave, 'RUNS', os.path.join(self.top, 'runs')),
                      mock.patch.dict(os.environ, {'PATH': f"{self.top}/bin:{os.environ['PATH']}", 'HOME': self.home, **GIT_ID})):
            patch.start()
            self.addCleanup(patch.stop)
        self.saved = os.path.join(self.top, 'saved')

    # ---- the world

    def git(self, *args, cwd=None):
        return subprocess.run(['git', *args], cwd=cwd or self.lair, check=True, capture_output=True, text=True,
                              env=dict(os.environ, **GIT_ID)).stdout

    def commit(self, name, text, cwd=None):
        with open(os.path.join(cwd or self.lair, name), 'w') as f:
            f.write(text)
        self.git('add', name, cwd=cwd)
        self.git('commit', '-qm', f'{name} changed', cwd=cwd)
        return self.git('rev-parse', 'HEAD', cwd=cwd).strip()

    def make_repos(self):
        self.public = os.path.join(self.top, 'github.git')
        self.lair = os.path.join(self.top, 'lair')
        self.git('init', '-q', '--bare', '-b', 'main', self.public, cwd=self.top)
        self.git('init', '-q', '-b', 'main', self.lair, cwd=self.top)
        self.commit('a.txt', 'one\n')
        self.git('tag', 'v0.1.0')
        self.base = self.commit('a.txt', 'two\n')
        self.git('switch', '-qc', 'feature')
        self.commit('b.txt', 'feature\n')
        self.git('switch', '-qc', 'kept')
        self.commit('a.txt', 'kept one\n')
        self.git('rm', '-q', 'b.txt')
        self.kept = self.commit('c.bin', '\x00\x01binary\n')
        self.git('switch', '-q', 'main')
        self.commit('a.txt', 'three\n')
        self.git('push', '-q', self.public, 'main', 'feature', 'v0.1.0', 'feature:refs/pull/1/head', f'kept:refs/pull/{splitsave.KEPT_PR}/head')
        self.git('switch', '-qc', 'only-here')
        self.commit('d.txt', 'not on GitHub\n')
        self.git('switch', '-q', 'main')

    def make_api(self):
        g, u = self.github, self.github.url
        self.asset = b'the installer\n'
        g.page(R, {'full_name': splitsave.REPO, 'private': False})
        g.page(f'{R}/issues', [{'number': 1, 'title': 'A pull request', 'comments': 0, 'pull_request': {}, 'updated_at': '2026-12-01T00:00:00Z'},
                               {'number': 2, 'title': 'A ticket', 'comments': 1, 'updated_at': '2026-12-02T00:00:00Z'},
                               {'number': splitsave.KEPT_PR, 'title': 'Kept open', 'comments': 0, 'pull_request': {},
                                'updated_at': '2026-11-01T00:00:00Z'}])
        g.page(f'{R}/issues/comments', [{'id': 9, 'body': 'A comment', 'issue_url': f'{u}{R}/issues/2'}])
        g.page(f'{R}/pulls', [{'number': 1, 'state': 'closed', 'base': {'ref': 'main'}},
                              {'number': splitsave.KEPT_PR, 'state': 'open', 'base': {'ref': 'main'}}])
        g.page(f'{R}/pulls/comments', [{'id': 7, 'body': 'A line comment', 'pull_request_url': f'{u}{R}/pulls/1'}])
        g.page(f'{R}/pulls/1/reviews', [{'id': 5, 'body': 'Looks fine', 'state': 'APPROVED'}])
        g.page(f'{R}/pulls/{splitsave.KEPT_PR}/reviews', [])
        for what in ('labels', 'milestones'):
            g.page(f'{R}/{what}', [{'name': f'one of the {what}'}])
        g.page(f'{R}/releases', [{'id': 3, 'tag_name': 'v0.1.0', 'draft': False, 'body': 'The notes',
                                  'assets': [{'name': 'install.sh', 'size': len(self.asset), 'digest': sha(self.asset),
                                              'browser_download_url': f'{u}/dl/v0.1.0/install.sh'}]}])
        g.page('/dl/v0.1.0/install.sh', self.asset)
        g.page(f'/users/{splitsave.NEW_ACCOUNT}', {'message': 'Not Found'})
        g.down[f'/users/{splitsave.NEW_ACCOUNT}'] = 404

    def blob(self, data):
        self.github.page(f'{IMG}/blobs/{sha(data)}', data)
        return {'mediaType': 'application/octet-stream', 'digest': sha(data), 'size': len(data)}

    def make_image(self, tags=('0.1.0', '0.1.1')):
        g = self.github
        g.page('/token', {'token': 'anonymous'})
        g.page(f'{IMG}/tags/list', {'name': splitsave.IMAGE, 'tags': list(tags)})
        self.manifests = {}
        for tag in tags:
            config, layer = self.blob(json.dumps({'tag': tag}).encode()), self.blob(b'layer of ' + tag.encode())
            manifest = json.dumps({'schemaVersion': 2, 'mediaType': splitsave.OCI_MANIFEST, 'config': config, 'layers': [layer]}).encode()
            for ref in (tag, sha(manifest)):
                g.page(f'{IMG}/manifests/{ref}', manifest, Content_Type=splitsave.OCI_MANIFEST, Docker_Content_Digest=sha(manifest))
            self.manifests[tag] = sha(manifest)

    def make_settings(self):
        self.settings = os.path.join(self.home, 'kaijuflow')
        for rel, text in (('config/config.json', '{"key": "made-up"}\n'), ('.env', 'A=b\n'), ('docker-compose.yml', 'services: {}\n')):
            self.write(os.path.join(self.settings, rel), text)
        os.makedirs(os.path.join(self.settings, 'altmount'))
        with contextlib.closing(sqlite3.connect(os.path.join(self.settings, 'altmount', 'altmount.db'))) as db:
            db.execute('create table t (x)')
            db.execute("insert into t values ('a row')")
            db.commit()

    def write(self, path, text, mode='w'):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, mode) as f:
            f.write(text)

    def program(self, name, text):
        self.write(os.path.join(self.top, 'bin', name), f'#!/bin/sh\n{text}\n')
        os.chmod(os.path.join(self.top, 'bin', name), 0o755)

    def herdr(self, agents):
        self.write(os.path.join(self.home, 'herdr.json'), json.dumps({'result': {'agents': agents}}))

    # ---- the tool

    def run_it(self, *args):
        """(exit code, what it printed)"""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = splitsave.main(list(args))
        return code, out.getvalue()

    def save(self):
        code, said = self.run_it('save', '--to', self.saved)
        self.assertEqual(code, 0, said)
        return said

    def at(self, *parts):
        return os.path.join(self.saved, *parts)


class SaveTest(World):
    def test_every_ref_on_github_comes_back_from_the_saved_repo_with_the_laptops_own_branches(self):
        self.save()
        back = os.path.join(self.top, 'back')
        self.git('clone', '-q', '--mirror', self.at('repo', 'github.bundle'), back, cwd=self.top)
        self.assertEqual(self.git('for-each-ref', '--format=%(objectname) %(refname)', cwd=back),
                         self.git('for-each-ref', '--format=%(objectname) %(refname)', cwd=self.public))
        heads = self.git('bundle', 'list-heads', self.at('repo', 'laptop.bundle'))
        self.assertIn('refs/heads/only-here', heads)
        self.assertIn('refs/tags/v0.1.0', heads)

    def saved_json(self, name):
        with open(self.at('github', name)) as f:
            return json.load(f)

    def test_every_ticket_pull_request_comment_and_review_is_saved_over_all_pages(self):
        self.save()
        self.assertEqual([i['number'] for i in self.saved_json('issues.json')], [1, 2, splitsave.KEPT_PR])
        self.assertEqual([c['body'] for c in self.saved_json('issue-comments.json')], ['A comment'])
        self.assertEqual([p['number'] for p in self.saved_json('pulls.json')], [1, splitsave.KEPT_PR])
        self.assertEqual([c['body'] for c in self.saved_json('pull-comments.json')], ['A line comment'])
        self.assertEqual(self.saved_json('pull-reviews.json'), {'1': [{'id': 5, 'body': 'Looks fine', 'state': 'APPROVED'}],
                                                                 str(splitsave.KEPT_PR): []})
        self.assertEqual(self.saved_json('repo.json')['full_name'], splitsave.REPO)
        self.assertEqual(self.saved_json('labels.json'), [{'name': 'one of the labels'}])
        self.assertEqual(self.saved_json('milestones.json'), [{'name': 'one of the milestones'}])

    def test_fewer_comments_than_github_counts_is_said(self):
        self.github.pages[f'{R}/issues'][0][1]['comments'] = 2
        code, said = self.run_it('save', '--to', self.saved)
        self.assertEqual(code, 1)
        self.assertIn('comments', said)

    def test_a_pull_request_missing_from_the_list_is_said(self):
        del self.github.pages[f'{R}/pulls'][0][0]
        code, said = self.run_it('save', '--to', self.saved)
        self.assertEqual(code, 1)
        self.assertIn('#1', said)

    def test_github_not_answering_is_never_saved(self):
        self.github.down[f'{R}/issues/comments'] = 502
        code, said = self.run_it('save', '--to', self.saved)
        self.assertEqual(code, 2)
        self.assertIn('issues/comments', said)

    def test_the_login_goes_only_to_githubs_api(self):
        self.save()
        sent = {path for path, auth in self.github.asked if auth and TOKEN in auth}
        self.assertTrue(sent)
        self.assertTrue(all(p.startswith(('/repos/', '/users/')) for p in sent), sent)

    def test_each_releases_files_are_saved_and_match_githubs_fingerprints(self):
        self.save()
        with open(self.at('releases', 'v0.1.0', 'install.sh'), 'rb') as f:
            self.assertEqual(f.read(), self.asset)
        self.assertEqual(self.saved_json('releases.json')[0]['body'], 'The notes')
        self.assertNotIn(('/dl/v0.1.0/install.sh', f'Bearer {TOKEN}'), self.github.asked)

    def test_a_release_file_unlike_githubs_fingerprint_or_without_one_is_said(self):
        assets = self.github.pages[f'{R}/releases'][0][0]['assets']
        assets[0]['digest'] = sha(b'something else')
        assets.append({'name': 'notes.txt', 'size': 3, 'digest': None, 'browser_download_url': f'{self.github.url}/dl/v0.1.0/notes.txt'})
        self.github.page('/dl/v0.1.0/notes.txt', b'abc')
        code, said = self.run_it('save', '--to', self.saved)
        self.assertEqual(code, 1)
        self.assertIn('install.sh', said)
        self.assertIn('notes.txt', said)

    def test_a_drafts_files_are_said_not_saved(self):
        self.github.pages[f'{R}/releases'][0][0]['draft'] = True
        code, said = self.run_it('save', '--to', self.saved)
        self.assertEqual(code, 1)
        self.assertIn('draft', said)

    def test_the_login_does_not_follow_a_redirect_to_another_host(self):
        self.github.moved[f'{R}/labels'] = f'http://localhost:{self.github.server_port}/elsewhere'
        self.github.page('/elsewhere', [])
        self.save()
        self.assertIn(('/elsewhere', None), self.github.asked)

    def test_the_folder_says_how_each_thing_comes_back(self):
        self.save()
        with open(self.at('README.md')) as f:
            text = f.read()
        for words in ('git clone --mirror repo/github.bundle', 'docker load', f'pr-{splitsave.KEPT_PR}.patch', 'settings/', 'sha256sum -c'):
            self.assertIn(words, text)

    def test_the_saved_folder_is_the_owners_alone(self):
        self.save()
        self.assertEqual(os.stat(self.saved).st_mode & 0o777, 0o700)


class SettingsTest(World):
    def test_the_settings_folder_comes_back_byte_for_byte_with_its_hidden_files(self):
        self.save()
        for rel in ('config/config.json', '.env', 'docker-compose.yml', 'altmount/altmount.db'):
            with open(os.path.join(self.settings, rel), 'rb') as a, open(self.at('settings', rel), 'rb') as b:
                self.assertEqual(a.read(), b.read(), rel)

    def test_a_file_that_keeps_changing_while_it_is_saved_is_said(self):
        real = splitsave.hash_file
        busy = os.path.join(self.settings, 'config', 'config.json')

        def changing(path):  # the app writes it between each copy and its check
            if path == busy:
                with open(busy, 'a') as f:
                    f.write(' ')
            return real(path)
        with mock.patch.object(splitsave, 'hash_file', changing):
            code, said = self.run_it('save', '--to', self.saved)
        self.assertEqual(code, 1)
        self.assertIn('config/config.json', said)

    def test_a_broken_database_in_the_saved_settings_is_said(self):
        self.write(os.path.join(self.settings, 'altmount', 'altmount.db'), b'SQLite format 3\x00' + b'\x07' * 200, 'wb')
        code, said = self.run_it('save', '--to', self.saved)
        self.assertEqual(code, 1)
        self.assertIn('altmount/altmount.db', said)

    def test_a_file_it_cannot_read_is_said(self):
        os.chmod(os.path.join(self.settings, '.env'), 0)
        if os.access(os.path.join(self.settings, '.env'), os.R_OK):
            self.skipTest('root reads every file')
        code, said = self.run_it('save', '--to', self.saved)
        self.assertEqual(code, 1)
        self.assertIn('.env', said)


class KeptPullRequestTest(World):
    def test_the_patch_brings_the_kept_pull_requests_files_back_on_its_base(self):
        self.save()
        back = os.path.join(self.top, 'back')
        self.git('clone', '-q', self.public, back, cwd=self.top)
        self.git('checkout', '-q', self.base, cwd=back)
        self.git('apply', '--index', self.at('repo', f'pr-{splitsave.KEPT_PR}.patch'), cwd=back)
        self.assertEqual(self.git('write-tree', cwd=back), self.git('rev-parse', f'{self.kept}^{{tree}}'))


class ImageTest(World):
    def layout(self, name):
        with open(self.at('image', name)) as f:
            return json.load(f)

    def test_every_tag_is_saved_with_the_registrys_own_fingerprint(self):
        self.save()
        self.assertEqual(self.layout('oci-layout'), {'imageLayoutVersion': '1.0.0'})
        index = self.layout('index.json')
        self.assertEqual({m['annotations']['io.containerd.image.name']: m['digest'] for m in index['manifests']},
                         {f'{splitsave.IMAGE_NAME}:{t}': d for t, d in self.manifests.items()})
        for path, _ in self.github.asked:
            if path.startswith(f'{IMG}/blobs/'):
                digest = path.rsplit('/', 1)[1]
                with open(self.at('image', 'blobs', 'sha256', digest.split(':')[1]), 'rb') as f:
                    self.assertEqual(sha(f.read()), digest)

    def test_the_registry_is_asked_without_the_login(self):
        self.save()
        self.assertFalse([p for p, auth in self.github.asked if p.startswith(('/v2/', '/token')) and auth and TOKEN in auth])

    def test_a_part_unlike_its_fingerprint_is_said(self):
        digest = self.manifests['0.1.1']
        manifest = json.loads(self.github.pages[f'{IMG}/manifests/{digest}'][0])
        self.github.page(f"{IMG}/blobs/{manifest['layers'][0]['digest']}", b'other bytes')
        code, said = self.run_it('save', '--to', self.saved)
        self.assertEqual(code, 1)
        self.assertIn(manifest['layers'][0]['digest'], said)

    def test_a_registry_with_no_tags_is_said(self):
        self.github.page(f'{IMG}/tags/list', {'name': splitsave.IMAGE, 'tags': []})
        code, said = self.run_it('save', '--to', self.saved)
        self.assertEqual(code, 1)
        self.assertIn('no tag', said)

    def test_the_saved_images_load_under_names_of_their_own_which_are_removed_after(self):
        self.save()
        code, said = self.run_it('verify', self.saved, '--load')
        self.assertEqual(code, 0, said)
        with open(os.path.join(self.home, 'docker')) as f:
            calls = f.read().splitlines()
        names = [f'{splitsave.CHECK_NAME}:{t}' for t in ('0.1.0', '0.1.1')]
        self.assertEqual(calls, ['load', *(f'image rm {n}' for n in names)])
        with tarfile_open(os.path.join(self.home, 'loaded.tar')) as t:
            index = json.load(t.extractfile('index.json'))
            self.assertEqual([m['annotations']['io.containerd.image.name'] for m in index['manifests']], names)
            self.assertIn(f"blobs/sha256/{self.manifests['0.1.1'].split(':')[1]}", t.getnames())
        for name in names:  # Docker keeps the name as written and finds only a full one again (`docker image rm` said No such image)
            self.assertRegex(name, r'^[a-z0-9.-]+\.[a-z]+/')

    def test_a_name_docker_does_not_remove_is_said(self):
        self.save()
        self.program('docker', 'if [ "$1" = load ]; then cat > "$HOME/loaded.tar"; python3 -I "$HOME/../names.py" "$HOME/loaded.tar"; '
                               'else echo "No such image: $3" >&2; exit 1; fi')
        code, said = self.run_it('verify', self.saved, '--load')
        self.assertEqual(code, 1)
        self.assertIn(f'{splitsave.CHECK_NAME}:0.1.1', said)

    def test_an_image_docker_does_not_load_is_said(self):
        self.save()
        self.program('docker', 'echo "$@" >> "$HOME/docker"; [ "$1" = load ] && cat > /dev/null && echo nothing loaded; true')
        code, said = self.run_it('verify', self.saved, '--load')
        self.assertEqual(code, 1)
        self.assertIn('0.1.1', said)

    def test_a_saved_part_unlike_its_name_is_said_without_the_fingerprints_file(self):
        self.save()
        blobs = self.at('image', 'blobs', 'sha256')
        name = sorted(os.listdir(blobs))[0]
        with open(os.path.join(blobs, name), 'ab') as f:
            f.write(b'x')
        os.remove(self.at(splitsave.SUMS))
        splitsave.write_sums(self.saved)
        code, said = self.run_it('verify', self.saved)
        self.assertEqual(code, 1)
        self.assertIn(name, said)


class LastLookTest(World):
    def setUp(self):
        super().setUp()
        self.save()
        self.github.asked.clear()

    def look(self):
        return self.run_it('lastlook', self.saved)

    def stops(self, *words):
        code, said = self.look()
        self.assertEqual(code, 1, said)
        for w in words:
            self.assertIn(w, said)
        return said

    def test_nothing_in_the_way_says_so(self):
        code, said = self.look()
        self.assertEqual(code, 0, said)
        self.assertIn(f'{splitsave.NEW_ACCOUNT} is still free', said)

    def test_the_new_name_taken_stops_the_day(self):
        del self.github.down[f'/users/{splitsave.NEW_ACCOUNT}']
        self.github.page(f'/users/{splitsave.NEW_ACCOUNT}', {'login': splitsave.NEW_ACCOUNT})
        self.stops(splitsave.NEW_ACCOUNT, 'taken')

    def test_another_agent_at_work_stops_the_day_but_not_the_one_looking(self):
        me = {'name': 'lead', 'agent_status': 'working', 'pane_id': 'p1', 'cwd': self.lair}
        with mock.patch.dict(os.environ, {'HERDR_PANE_ID': 'p1'}):
            self.herdr([me, {'name': 'old-one', 'agent_status': 'done', 'pane_id': 'p2'}])
            self.assertEqual(self.look()[0], 0)
            self.herdr([me, {'name': 'fix-1', 'agent_status': 'working', 'pane_id': 'p3'},
                        {'name': 'asks', 'agent_status': 'blocked', 'pane_id': 'p4'}])
            said = self.stops('fix-1', 'asks')
        self.assertNotIn('lead', said)

    def test_agents_that_cannot_be_listed_cannot_be_told(self):
        self.program('herdr', 'exit 3')
        self.assertEqual(self.look()[0], 2)

    def test_a_check_at_work_stops_the_day(self):
        with mock.patch.object(splitsave.board_checks, 'read_check', return_value={'state': 'running', 'kind': 'full check'}):
            self.stops('full check')

    def test_another_open_pull_request_stops_the_day_and_the_kept_one_does_not(self):
        self.github.pages[f'{R}/pulls'][0].append({'number': 9, 'state': 'open', 'base': {'ref': 'main'}, 'title': 'A fix'})
        said = self.stops('#9')
        self.assertNotIn(f'#{splitsave.KEPT_PR} ', said)

    def test_an_uncommitted_file_in_the_main_checkout_stops_the_day(self):
        self.write(os.path.join(self.lair, 'a.txt'), 'changed\n')
        self.stops('a.txt')

    def test_github_changed_since_the_save_says_save_again(self):
        self.commit('e.txt', 'later\n')
        self.git('push', '-q', self.public, 'main')
        self.stops('save again')

    def test_a_ticket_changed_since_the_save_says_save_again(self):
        self.github.pages[f'{R}/issues'][0][1]['updated_at'] = '2026-12-09T00:00:00Z'
        self.stops('save again')

    def test_a_release_or_an_image_tag_since_the_save_says_save_again(self):
        self.github.pages[f'{R}/releases'][0][0]['body'] = 'Changed notes'
        self.stops('save again', 'Releases')
        self.github.pages[f'{R}/releases'][0][0]['body'] = 'The notes'
        self.github.page(f'{IMG}/tags/list', {'name': splitsave.IMAGE, 'tags': ['0.1.0', '0.1.1', '0.1.2']})
        self.github.pages[f'{IMG}/manifests/0.1.2'] = self.github.pages[f'{IMG}/manifests/0.1.1']
        self.stops('save again', 'image')

    def test_a_save_that_no_longer_matches_stops_the_day(self):
        with open(self.at('releases', 'v0.1.0', 'install.sh'), 'a') as f:
            f.write('x')
        self.stops('install.sh')

    def test_github_not_answering_cannot_be_told(self):
        self.github.down[f'/users/{splitsave.NEW_ACCOUNT}'] = 502
        code, said = self.look()
        self.assertEqual(code, 2)
        self.assertNotIn('free', said)

    def test_the_email_setting_is_said_as_far_as_it_can_be_read(self):
        self.assertIn('email setting cannot be read', self.look()[1])
        self.github.page('/user/emails', [{'email': 'x@example.com', 'primary': True, 'visibility': 'private'}])
        said = self.look()[1]
        self.assertIn('Keep my email addresses private: on', said)
        self.assertNotIn('x@example.com', said)


class VerifyTest(World):
    def test_a_fresh_save_matches_its_fingerprints(self):
        self.save()
        self.assertEqual(self.run_it('verify', self.saved)[0], 0)

    def test_a_changed_missing_or_added_file_is_said_by_name(self):
        self.save()
        with open(self.at('repo', 'laptop.bundle'), 'r+b') as f:
            f.seek(-5, 2)
            f.write(b'xxxxx')
        os.remove(self.at('repo', 'github.bundle'))
        self.write(self.at('repo', 'stray.txt'), 'put here later\n')
        code, said = self.run_it('verify', self.saved)
        self.assertEqual(code, 1)
        for name in ('repo/laptop.bundle', 'repo/github.bundle', 'repo/stray.txt'):
            self.assertIn(name, said)

    def test_a_folder_with_no_fingerprints_cannot_be_told(self):
        os.makedirs(self.saved)
        self.assertEqual(self.run_it('verify', self.saved)[0], 2)


if __name__ == '__main__':
    unittest.main()
