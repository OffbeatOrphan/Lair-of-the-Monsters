"""Tests for what every check keeps of its searches (#426, spec #425): every search answer, compressed, in the check
folder's answers/, a log of every request the stand-in sent, and the search record of each title (search-record.json).
A fake check (test_quickcheck's CheckWorld) plays one title through the real stand-in in record mode, which asks two
fake indexers on loopback; nothing here reaches a real indexer.
    python3 -I -m unittest discover -s tools/brain -p 'test_searchrecord.py'
"""
import contextlib
import gzip
import http.server
import io
import json
import os
import shutil
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

import brainrun
import indexer_standin
import searchrecord
from test_quickcheck import BEST, CheckWorld, check_cfg
from test_settings import tempdir

MATRIX = ['movie', 'tt0133093', 'The Matrix', 'popular-film', '1999-03-31']
GRP = 'The.Matrix.1999.1080p.BluRay.x264-GRP'
WEB = 'The.Matrix.1999.720p.WEB-x'
UHD = 'Matrix.1999.2160p.UHD-y'
PAGE2 = 'The.Matrix.1999.REMASTERED.2160p-z'
SLOW_S = 1.0  # how long drunkenslug takes to answer the search the stand-in gives up on


def items(base, *names):
    return ''.join(f'<item><title>{n}</title><link>{base}/api?t=get&amp;id={i}&amp;apikey=REALKEY</link></item>'
                   for i, n in enumerate(names))


class FakeIndexers(http.server.BaseHTTPRequestHandler):
    """Two indexers on one loopback port (/<slug>/api): NinjaCentral answers every way (one found nothing), DrunkenSlug
    errs every way: a newznab error, an HTTP 503, and an answer too slow for the stand-in."""

    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        slug = u.path.strip('/').split('/')[0]
        q = dict(urllib.parse.parse_qsl(u.query))
        base = f'http://127.0.0.1:{self.server.server_port}/{slug}'
        if q.get('t') == 'get':
            return self.send(200, 'application/x-nzb', b'<nzb>' + q['id'].encode() + b'</nzb>')
        if slug == 'drunkenslug':
            if q.get('imdbid'):
                return self.send(200, 'text/xml', b'<error code="201" description="Incorrect parameter"/>')
            if q.get('q') == 'The Matrix':
                return self.send(503, 'text/plain', b'down for maintenance')
            time.sleep(SLOW_S)
            return self.send(200, 'text/xml', b'<rss><channel></channel></rss>')
        found = {('imdbid', '0133093'): [GRP, WEB], ('q', 'The Matrix'): [GRP] if q.get('offset', '0') == '0' else [PAGE2],
                 ('q', 'Matrix'): [UHD], ('q', 'Mátrix'): []}
        names = found.get(('imdbid', q['imdbid']) if 'imdbid' in q else ('q', q.get('q')), [])
        body = (f'<?xml version="1.0"?>\n<rss><channel><newznab:response offset="{q.get("offset", 0)}" total="101"/>'
                f'{items(base, *names)}</channel></rss>\n')
        self.send(200, 'application/rss+xml', body.encode())

    def send(self, status, ctype, body):
        try:
            self.send_response(status)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:  # the stand-in gave up waiting
            pass


SEARCH_LINES = [  # what KaijuFlow's dev switch writes of the title's search (formats.md, "Kaiju Search's lines")
    {'step': 'indexer_page', 'source': 'NinjaCentral', 'ok': True, 'page': 1, 'ms': 300},
    {'step': 'indexer_page', 'source': 'DrunkenSlug', 'ok': False, 'page': 1, 'ms': 300},
    {'step': 'search', 'source': 'NinjaCentral', 'title': 'The Matrix', 'way': 'id:imdb', 'asked': ['imdb'], 'count': 2, 'kept': 2, 'sure': 2, 'maybe': 0,
     'results': [{'release': GRP, 'size': 8000000000, 'flow': 'sure', 'why': 'strict'},
                 {'release': WEB, 'size': 3000000000, 'flow': 'sure', 'proof': 'id', 'why': 'the ID search found it'}]},
    {'step': 'search', 'source': 'NinjaCentral', 'title': 'The Matrix', 'way': 'name:main', 'asked': ['name'], 'count': 2, 'kept': 2, 'sure': 2, 'maybe': 0,
     'results': [{'release': GRP, 'size': 8000000000, 'flow': 'sure', 'why': 'strict'},
                 {'release': PAGE2, 'size': 30000000000, 'flow': 'sure', 'why': 'strict'}]},
    {'step': 'search', 'source': 'NinjaCentral', 'title': 'The Matrix', 'way': 'name:tmdb-alternative "Matrix"', 'asked': ['name'], 'count': 1, 'kept': 1,
     'sure': 0, 'maybe': 1, 'results': [{'release': UHD, 'size': 20000000000, 'flow': 'maybe', 'why': 'loose only'}]},
    {'step': 'search', 'source': 'NinjaCentral', 'title': 'The Matrix', 'way': 'name', 'asked': ['name'], 'count': 1, 'kept': 0, 'sure': 0, 'maybe': 0,
     'results': [{'release': 'Matrix.Resurrections.2021', 'flow': 'dropped', 'why': 'another title'}]},
    {'step': 'list', 'ok': True, 'cache': 'miss', 'ms': 2000, 'not_waited_for': ['DrunkenSlug']},
]
FACTS = {'type': 'movie', 'tmdb': 603, 'original_language': 'en', 'origin_country': ['US'], 'genres': ['Action', 'Science Fiction'],
         'runtime': 136, 'tmdb_type': None}
MEMORY = {'tt0388629': {'way': 'memory:tvdb:absolute "One Piece"'}}


class SearchingWorld(CheckWorld):
    """A check of one film whose list asks the real stand-in, in record mode on the check's own store, as KaijuFlow does
    (every way of each indexer, a second page, a search asked twice, one NZB grab), then plays its sure Source."""

    def __init__(self, case, indexers_port):
        super().__init__(drawn=[MATRIX])
        self.case, self.port, self.srv, self.root = case, indexers_port, None, tempdir(case)
        self.asked = []  # (slug, query, status): what the list's searches got back

    def snapshot(self):  # the test copies' settings: KaijuFlow's saved caps among them
        return {'kaijuflow': {'indexers[NinjaCentral].caps.movieSearchParams[0]': 'q',
                              'indexers[NinjaCentral].caps.movieSearchParams[1]': 'imdbid',
                              'indexers[NinjaCentral].apiKey': '***'}}

    def open_check_store(self, run_dir):
        self.store = os.path.join(self.root, 'check-answers', os.path.basename(run_dir))
        os.makedirs(self.store)

    def check_answers(self):
        return os.path.join(self.store, 'check') if self.store else None

    def close_check_store(self):  # as RealIO's: the store is deleted
        shutil.rmtree(self.store)
        self.closed, self.store = self.store, None

    def start_standin(self, logpath, mode='replay', wait=True):
        base = f'http://127.0.0.1:{self.port}'
        cfg = {'indexers': {s: {'url': f'{base}/{s}', 'apikey': 'REALKEY'} for s in ('ninjacentral', 'drunkenslug')}}
        self.srv = indexer_standin.make_server(cfg, self.store, mode, 'check', port=0, bind='127.0.0.1')
        self.srv.state.clock = lambda: self.clock.timestamp()  # the stand-in's times on the check's clock
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.standin_log = logpath
        open(logpath, 'w').close()
        srv = self.srv

        class Handle:
            def stop(self):
                srv.shutdown()
                srv.server_close()
        return Handle()

    def ask(self, slug, query):
        return self.get(slug, query, f'http://127.0.0.1:{self.srv.server_address[1]}/{slug}/api?'
                        f"{urllib.parse.quote(query, safe='=&')}&apikey=standin")

    def get(self, slug, query, url):
        self.takes(0.2)
        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                status, body = r.status, r.read()
        except urllib.error.HTTPError as e:
            with e:
                status, body = e.code, e.read()
        self.asked.append((slug, query, status))
        return body

    def title_facts(self, title):
        return dict(FACTS)

    def search_flow_version(self, commit):
        return 'searchflow-blob-1' if commit == 'img1' else None

    def search_memory(self):
        return dict(MEMORY)

    def check_visit(self, kind, vid, pause_s, step=None):
        self.calls.append(('visit', vid))
        self.takes(0.01)
        t_list = self.clock.isoformat().replace('+00:00', 'Z')
        first = self.ask('ninjacentral', 't=movie&imdbid=0133093&extended=1')
        self.ask('ninjacentral', 't=search&q=The Matrix')
        self.ask('ninjacentral', 't=search&q=The Matrix&offset=100')
        self.ask('ninjacentral', 't=search&q=Matrix')
        self.ask('ninjacentral', 't=search&q=Mátrix')
        self.ask('ninjacentral', 't=search&q=The Matrix')  # asked twice: the stand-in serves what it stored
        self.ask('drunkenslug', 't=movie&imdbid=0133093&extended=1')
        self.ask('drunkenslug', 't=search&q=The Matrix')
        self.ask('drunkenslug', 't=search&q=Matrix')
        link = first.split(b'<link>')[1].split(b'</link>')[0].decode()
        self.get('ninjacentral', 'nzb', link)  # the press's grab, by the link the stand-in gave
        for line in SEARCH_LINES:
            self.log.append(f'{t_list} [KAIJU-STEP] ' + json.dumps({'ms': 0, **line, 'ref': vid, 't': t_list}))
        body = json.dumps({'streams': [BEST, {'name': 'KaijuFlow', 'title': GRP}]}).encode()

        def press(stream):
            self.takes(3.0)
            t = self.clock.isoformat().replace('+00:00', 'Z')
            self.log.append(f'{t} [KAIJU-STEP] ' + json.dumps({'step': 'play_check', 'ref': vid, 'title': GRP, 'source': 'NinjaCentral',
                                                            'ok': True, 'status': 'verified', 'ms': 900, 't': t}))
            self.log.append(f'{t} [KAIJU-STEP] ' + json.dumps({'step': 'played', 'title': GRP, 'flow': 'sure', 'ms': 0, 't': t}))
            return {'plays': True, 'first_byte_s': 3.0, 'note': None}
        return brainrun.check_visit_answer((200, {}, body, {'ready': 2.0, 'total': 2.0}), press, pause_s, self.sleep, step)


class KeptAnswersTest(unittest.TestCase):
    def setUp(self):
        self.indexers = http.server.ThreadingHTTPServer(('127.0.0.1', 0), FakeIndexers)
        threading.Thread(target=self.indexers.serve_forever, daemon=True).start()
        self.addCleanup(self.indexers.server_close)
        self.addCleanup(self.indexers.shutdown)

    def check(self):
        cfg, world = check_cfg(self), SearchingWorld(self, self.indexers.server_address[1])
        cfg['indexers'] = ['ninjacentral', 'drunkenslug']
        with mock.patch.object(indexer_standin, 'INDEXER_TIMEOUT_S', SLOW_S / 4), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            code = brainrun.quick_check_command(cfg, world)
        self.assertEqual(code, 0)
        run_dir = os.path.join(cfg['runs_root'], [d for d in os.listdir(cfg['runs_root']) if d.endswith('quick-check')][0])
        return world, run_dir

    def test_a_play_that_went_fine_keeps_every_search_answer_compressed_and_no_nzb(self):
        world, run_dir = self.check()
        self.assertFalse(os.path.exists(os.path.join(run_dir, 'evidence')))  # the play went fine
        kept = {}
        for root, _, files in os.walk(os.path.join(run_dir, 'answers')):
            for name in files:
                if name.endswith('.meta.json'):
                    with open(os.path.join(root, name)) as f:
                        meta = json.load(f)
                    with gzip.open(os.path.join(root, name[:-len('.meta.json')] + '.body.gz')) as f:
                        kept[(os.path.basename(root), meta['request'])] = f.read()
        self.assertEqual(sorted(kept), [
            ('ninjacentral', 'api extended=1&imdbid=0133093&t=movie'),
            ('ninjacentral', 'api offset=100&q=The Matrix&t=search'),
            ('ninjacentral', 'api q=Matrix&t=search'),
            ('ninjacentral', 'api q=Mátrix&t=search'),
            ('ninjacentral', 'api q=The Matrix&t=search')])
        self.assertIn(GRP.encode(), kept[('ninjacentral', 'api extended=1&imdbid=0133093&t=movie')])
        self.assertNotIn(b'REALKEY', b''.join(kept.values()))
        self.assertFalse(os.path.exists(world.closed))  # the store itself is still deleted

    def test_every_request_is_logged_with_its_way_and_an_error_is_told_apart_from_nothing_found(self):
        world, run_dir = self.check()
        with open(os.path.join(run_dir, 'answers', 'requests.jsonl')) as f:
            log = [json.loads(line) for line in f]
        self.assertEqual(len(log), 10)  # every request the list and the press sent, in order
        fields = ('indexer', 'kind', 'way', 'query', 'offset', 'status', 'newznab_error', 'timeout', 'limit', 'counted',
                  'results', 'title')
        got = [{k: r[k] for k in fields} for r in log]

        def row(indexer, query, way, status=200, results=None, kind='search', offset=0, counted=True, error=None, timeout=False):
            return {'indexer': indexer, 'kind': kind, 'way': way, 'query': query, 'offset': offset, 'status': status,
                    'newznab_error': error, 'timeout': timeout, 'limit': False, 'counted': counted, 'results': results,
                    'title': 'tt0133093'}
        self.assertEqual(got[:9], [
            row('ninjacentral', 'extended=1&imdbid=0133093&t=movie', 'id:imdb', results=2),
            row('ninjacentral', 'q=The Matrix&t=search', 'name:main', results=1),
            row('ninjacentral', 'offset=100&q=The Matrix&t=search', 'name:main', results=1, offset=100),
            row('ninjacentral', 'q=Matrix&t=search', 'name:tmdb-alternative "Matrix"', results=1),
            row('ninjacentral', 'q=Mátrix&t=search', None, results=0),  # found nothing; no search line names its way
            row('ninjacentral', 'q=The Matrix&t=search', 'name:main', results=1, counted=False),  # served stored
            row('drunkenslug', 'extended=1&imdbid=0133093&t=movie', 'id:imdb',
                error={'code': '201', 'description': 'Incorrect parameter'}),
            row('drunkenslug', 'q=The Matrix&t=search', 'name:main', status=503),
            row('drunkenslug', 'q=Matrix&t=search', 'name:tmdb-alternative "Matrix"', status=502, timeout=True)])
        self.assertEqual((got[9]['kind'], got[9]['indexer'], got[9]['way'], got[9]['title']), ('nzb', 'ninjacentral', None, 'tt0133093'))
        for r in log:
            self.assertLessEqual(r['asked_ms'], r['answered_ms'])
        self.assertEqual([s for _, _, s in world.asked], [r['status'] for r in log])  # what KaijuFlow got is what is logged

    def test_the_check_records_each_titles_search_and_the_versions(self):
        world, run_dir = self.check()
        with open(os.path.join(run_dir, 'search-record.json')) as f:
            record = json.load(f)
        self.assertEqual(record['versions'], {
            'commit': 'img1', 'head': 'head1', 'search_flow': 'searchflow-blob-1', 'search_memory': MEMORY,
            'indexers': {'NinjaCentral': {'caps': {'movieSearchParams': ['q', 'imdbid']}}}})
        [title] = record['titles']
        self.assertEqual({k: title[k] for k in ('label', 'id', 'soup', 'candidate', 'facts', 'ids', 'names', 'numbering',
                                                'not_waited_for')}, {
            'label': 'The Matrix', 'id': 'tt0133093', 'soup': 'film', 'candidate': None, 'facts': FACTS,
            'ids': {'imdb': ['0133093']},
            'names': [{'name': 'The Matrix', 'from': 'main'}, {'name': 'Matrix', 'from': 'tmdb-alternative'},
                      {'name': 'Mátrix', 'from': None}],
            'numbering': [], 'not_waited_for': ['DrunkenSlug']})
        nc = 'NinjaCentral'
        self.assertEqual(title['sources'], [
            {'release': GRP, 'size': 8000000000, 'flow': 'sure', 'proof': None,
             'found_by': [{'indexer': nc, 'way': 'id:imdb'}, {'indexer': nc, 'way': 'name:main'}]},
            {'release': WEB, 'size': 3000000000, 'flow': 'sure', 'proof': 'id', 'found_by': [{'indexer': nc, 'way': 'id:imdb'}]},
            {'release': PAGE2, 'size': 30000000000, 'flow': 'sure', 'proof': None, 'found_by': [{'indexer': nc, 'way': 'name:main'}]},
            {'release': UHD, 'size': 20000000000, 'flow': 'maybe', 'proof': None,
             'found_by': [{'indexer': nc, 'way': 'name:tmdb-alternative "Matrix"'}]}])
        self.assertEqual(title['tried'], [{'step': 'play_check', 'release': GRP, 'source': nc, 'ok': True, 'status': 'verified'},
                                          {'step': 'played', 'release': GRP, 'source': None, 'ok': None, 'status': None}])

    def test_the_checks_size_is_reported(self):
        world, run_dir = self.check()
        sizes = {}
        for sub in ('answers', ''):
            sizes[sub] = sum(os.path.getsize(os.path.join(r, n)) for r, _, fs in os.walk(os.path.join(run_dir, sub)) for n in fs)
        with open(os.path.join(run_dir, 'meta.json')) as f:
            meta = json.load(f)
        self.assertEqual(meta['size']['answers'], sizes['answers'])
        self.assertGreater(meta['size']['folder'], sizes['answers'])
        with open(os.path.join(run_dir, 'report.md')) as f:
            report = f.read()
        self.assertIn('Search answers kept: 5 (10 requests logged)', report)


class SoupTest(unittest.TestCase):
    """Spec #425's seven soups and the candidate soups inside them, from the title's TMDB facts."""

    def soup(self, **facts):
        return searchrecord.soup_of({'type': 'movie', 'original_language': 'en', 'origin_country': ['US'], 'genres': [],
                                     'runtime': 100, 'tmdb_type': None, **facts})

    def test_the_seven_soups(self):
        self.assertEqual(self.soup(), ('film', None))
        self.assertEqual(self.soup(type='series', tmdb_type='Scripted'), ('series', None))
        self.assertEqual(self.soup(original_language='ko'), ('foreign film', None))
        self.assertEqual(self.soup(type='series', original_language='es', tmdb_type='Scripted'), ('foreign series', None))
        self.assertEqual(self.soup(original_language='ja', genres=['Animation']), ('anime film', None))
        self.assertEqual(self.soup(type='series', original_language='ja', genres=['Animation', 'Action']), ('anime series', None))
        self.assertEqual(self.soup(type='series', genres=['Talk'], tmdb_type='Talk Show'), ('daily soup', None))
        self.assertEqual(self.soup(type='series', tmdb_type='News'), ('daily soup', None))

    def test_candidate_soups_sit_inside_their_parent(self):
        self.assertEqual(self.soup(type='series', tmdb_type='Miniseries'), ('series', 'mini-series'))
        self.assertEqual(self.soup(type='series', original_language='de', tmdb_type='Miniseries'), ('foreign series', 'mini-series'))
        self.assertEqual(self.soup(genres=['Animation', 'Family']), ('film', 'animated film'))
        self.assertEqual(self.soup(original_language='fr', genres=['Animation']), ('foreign film', 'animated film'))
        self.assertEqual(self.soup(runtime=40), ('film', 'short film'))
        self.assertEqual(self.soup(runtime=41), ('film', None))
        self.assertEqual(self.soup(runtime=None), ('film', None))

    def test_no_facts_no_soup(self):
        self.assertIsNone(searchrecord.soup_of(None))


if __name__ == '__main__':
    unittest.main()
