"""Test for indexer_standin.py: record a fake indexer on loopback, replay it with the indexer gone, compare bytes.

Run: python3 -m unittest discover -s tools/brain -p 'test_*.py'  (CI runs it). No real indexer is contacted.
"""
import gc, http.server, json, os, re, shutil, sys, tempfile, threading, time, unittest, urllib.error, urllib.request, warnings
from unittest import mock
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import indexer_standin  # noqa: E402

REAL_KEY = 'REALSECRETKEY123'
PAGE = 7  # items per search page: all seven on the first one


def nzb_bytes(n):
    """Binary-ish NZB payload: CRLF, a NUL and high bytes, so any text re-encoding would show."""
    return b'<?xml version="1.0"?>\r\n<nzb id="%d">\x00\xff\xfe\r\n</nzb>\n' % n + bytes(range(256)) * 3


class FakeIndexer(http.server.BaseHTTPRequestHandler):
    hits = 0
    limit = False
    json_escaped = True  # for o=json answers: escape slashes like PHP does
    error_body = None  # when set, every request is answered with this body
    delay = 0.0  # seconds the fake indexer takes to answer
    seen = []  # query parameter names of every request received
    force_status = None  # when set, every request is answered with this HTTP status and a plain body

    def log_message(self, *a):
        pass

    def do_GET(self):
        cls = type(self)
        cls.hits += 1
        u = urlparse(self.path)
        cls.seen.append(sorted(parse_qs(u.query)))
        time.sleep(cls.delay)
        if cls.force_status:
            return self.send(cls.force_status, 'text/plain', b'trouble')
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if cls.error_body is not None:
            return self.send(200, 'application/json', cls.error_body)
        if q.get('apikey') != REAL_KEY:
            return self.send(200, 'text/xml', b'<error code="100" description="Incorrect user credentials"/>')
        if cls.limit:
            return self.send(200, 'text/xml', b'<error code="500" description="Request limit reached"/>')
        if q.get('t') == 'get':
            return self.send(200, 'application/x-nzb', nzb_bytes(int(q['id'])))
        off = int(q.get('offset', 0))
        base = f'http://127.0.0.1:{self.server.server_port}'
        if q.get('o') == 'json':
            links = [f'{base}/api?t=get&id={i}&apikey={REAL_KEY}' for i in range(off, min(off + PAGE, 7))]
            body = json.dumps({'item': [{'title': f'Rel {i}', 'link': u, 'enclosure': {'@attributes': {'url': u}}}
                                        for i, u in enumerate(links, off)]}).encode()
            if cls.json_escaped:
                body = body.replace(b'/', b'\\/')
            return self.send(200, 'application/json', body)
        items = ''.join(
            f'<item><title>Rel {i} &amp; co</title><link>{base}/api?t=get&amp;id={i}&amp;apikey={REAL_KEY}</link>'
            f'<enclosure url="{base}/api?t=get&amp;id={i}&amp;apikey={REAL_KEY}" length="5" type="application/x-nzb"/></item>'
            for i in range(off, min(off + PAGE, 7)))
        body = f'<?xml version="1.0"?>\n<rss><channel><newznab:response offset="{off}" total="7"/>{items}</channel></rss>\n'
        self.send(200, 'application/rss+xml', body.encode())

    def send(self, status, ctype, body):
        self.send_response(status)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve(server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def fetch(url):
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.read()


class StandinTest(unittest.TestCase):
    def assertBytes(self, a, b, msg=''):
        self.assertTrue(a == b, f'bytes differ ({len(a)} vs {len(b)} bytes) {msg}')

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        FakeIndexer.hits, FakeIndexer.limit, FakeIndexer.json_escaped, FakeIndexer.error_body = 0, False, True, None
        FakeIndexer.delay, FakeIndexer.seen, FakeIndexer.force_status = 0.0, [], None
        self.fake = serve(http.server.ThreadingHTTPServer(('127.0.0.1', 0), FakeIndexer))
        self.cfg = {'indexers': {'fake': {'url': f'http://127.0.0.1:{self.fake.server_port}', 'apikey': REAL_KEY}}}
        self.store = os.path.join(self.tmp, 'store')

    def standin(self, mode, listname='list-a', port=0, cfg=None, **kw):
        s = serve(indexer_standin.make_server(cfg or self.cfg, self.store, mode, listname, port=port, bind='127.0.0.1', **kw))
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.last = s
        return s, f'http://127.0.0.1:{s.server_port}'

    def crawl(self, base):
        """What a side does: the search with a dummy key, then every NZB link it was handed."""
        out = []
        for off in (0,):
            st, body = fetch(f'{base}/fake/api?t=search&q=inception&offset={off}&apikey=dummy')
            self.assertEqual(st, 200)
            out.append(body)
            for link in re.findall(rb'<link>([^<]*)</link>', body):
                url = link.decode().replace('&amp;', '&')
                self.assertTrue(url.startswith(base + '/'), 'NZB link must lead back to the stand-in: ' + url)
                out.append(fetch(url)[1])
        return out

    def test_record_then_replay_is_byte_identical_and_never_contacts_indexer(self):
        rec, rbase = self.standin('record')
        port = rec.server_port  # links carry the stand-in's address, so replay uses the same one (1340 in real runs)
        recorded = self.crawl(rbase)
        self.assertGreater(FakeIndexer.hits, 0)
        self.assertEqual(len(recorded), 1 + 7)  # 1 page + 7 NZBs
        rec.shutdown()
        rec.server_close()
        self.fake.shutdown()
        self.fake.server_close()
        hits = FakeIndexer.hits
        _, pbase = self.standin('replay', port=port)
        replayed = self.crawl(pbase)
        self.assertEqual(FakeIndexer.hits, hits)
        for i, (a, b) in enumerate(zip(recorded, replayed)):
            self.assertBytes(a, b, f'answer {i}')
        self.assertBytes(recorded[1], nzb_bytes(0))  # NZB passes through untouched

    def test_real_key_is_not_in_store_answers_or_logs(self):
        s, base = self.standin('record')
        blob = b''.join(self.crawl(base))
        for root, _, files in os.walk(self.store):
            for f in files:
                blob += indexer_standin.rd(os.path.join(root, f), 'rb')
        blob += '\n'.join(s.state.log_lines).encode()
        self.assertNotIn(REAL_KEY.encode(), blob)
        self.assertNotIn(b'dummy', blob)

    def test_title_lists_are_stored_apart(self):
        s, base = self.standin('record', 'list-a')
        fetch(f'{base}/fake/api?t=search&q=x&offset=0&apikey=d')
        fetch(f'{base}/_standin/list?name=list-b')
        before = FakeIndexer.hits
        fetch(f'{base}/fake/api?t=search&q=x&offset=0&apikey=d')
        self.assertEqual(FakeIndexer.hits, before + 1)  # list-b has no answer yet, so it asks the indexer
        self.assertTrue(os.path.isdir(os.path.join(self.store, 'list-a')))
        self.assertTrue(os.path.isdir(os.path.join(self.store, 'list-b')))

    def test_replay_miss_is_a_503_refusal_and_logged(self):
        # A refusal, not a 404: a gap in a Recording must never make KaijuFlow mark a Source dead (ADR 0004).
        s, base = self.standin('replay')
        st, body = fetch(f'{base}/fake/api?t=search&q=never&apikey=d')
        self.assertEqual((st, body), (503, b'not recorded'))
        self.assertEqual([line.split(' from=')[0] for line in s.state.log_lines if line.startswith('MISS ')],
                         ['MISS fake api q=never&t=search'])

    def test_a_search_and_an_nzb_that_hit_the_limit_are_counted_by_the_allowance(self):
        # #322: the LIMIT_REACHED line names the indexer, the kind and the time, as RECORD and ERROR lines do
        import allowance
        s, base = self.standin('record')
        links = [link.decode().replace('&amp;', '&')
                 for link in re.findall(rb'<link>([^<]*)</link>', fetch(f'{base}/fake/api?t=search&q=ok&apikey=d')[1])]
        FakeIndexer.limit = True
        self.addCleanup(setattr, FakeIndexer, 'limit', False)
        fetch(f'{base}/fake/api?t=search&q=limited&apikey=d')
        fetch(links[0])
        log = os.path.join(self.store, 'standin.log')
        with open(log, 'w') as f:
            f.write(''.join(line + '\n' for line in s.state.log_lines))
        kinds = [kind for slug, kind, _ in allowance.requests_in(log)]
        self.assertEqual(kinds.count('search'), 2, s.state.log_lines)  # the first search, then the limited one
        self.assertEqual(kinds.count('download'), 1, s.state.log_lines)

    def test_a_missed_nzb_is_named_by_its_own_key_and_release_title(self):
        for o, links in (('', lambda b: [x.decode().replace('&amp;', '&') for x in re.findall(rb'<link>([^<]*)</link>', b)]),
                         ('&o=json', self.json_links)):
            rec, rbase = self.standin('record', listname='list' + o[-4:])
            body = fetch(f'{rbase}/fake/api?t=search&q=x{o}&offset=0&apikey=d')[1]  # the search only: no NZB is stored
            rec.shutdown()
            rec.server_close()
            s, _ = self.standin('replay', listname='list' + o[-4:], port=rec.server_port)
            for url in links(body)[2:4]:
                self.assertEqual(fetch(url)[0], 503)
            missed = [line for line in s.state.log_lines if line.startswith('MISS ')]
            self.assertEqual(len(missed), 2, missed)
            names = [re.sub(r' from=.*', '', line) for line in missed]
            self.assertNotEqual(names[0].split()[3], names[1].split()[3])  # two NZBs, two names
            self.assertIn('Rel 2', names[0])
            self.assertIn('Rel 3', names[1])
            if not o:
                self.assertIn('Rel 2 & co', names[0])  # the XML entity is read

    def test_limit_reached_is_flagged_not_stored_and_passed_on(self):
        s, base = self.standin('record')
        fetch(f'{base}/fake/api?t=search&q=ok&apikey=d')
        FakeIndexer.limit = True
        st, body = fetch(f'{base}/fake/api?t=search&q=limited&apikey=d')
        self.assertIn(b'limit', body.lower())  # the side sees the indexer's own answer
        marker = os.path.join(self.store, 'LIMIT_REACHED.json')
        self.assertTrue(os.path.exists(marker))
        self.assertEqual(json.loads(indexer_standin.rd(marker))['indexer'], 'fake')
        self.assertNotIn(REAL_KEY.encode(), indexer_standin.rd(marker, 'rb'))
        self.assertTrue(any(line.startswith('LIMIT_REACHED indexer=fake ') for line in s.state.log_lines))
        self.assertTrue(s.state.limit_reached)
        status = json.loads(fetch(f'{base}/_standin/status')[1])
        self.assertEqual(status['limit_reached']['indexer'], 'fake')
        FakeIndexer.limit = False
        _, pbase = self.standin('replay')
        self.assertEqual(fetch(f'{pbase}/fake/api?t=search&q=limited&apikey=d')[0], 503)  # never stored

    def json_links(self, body):
        text = body.decode().replace('\\/', '/')
        return [i['link'] for i in json.loads(text)['item']]

    def json_crawl(self, base):
        out = []
        for off in (0,):
            st, body = fetch(f'{base}/fake/api?t=search&q=x&o=json&offset={off}&apikey=dummy')
            self.assertEqual(st, 200)
            out.append(body)
            for url in self.json_links(body):
                self.assertTrue(url.startswith(base + '/'), 'JSON NZB link must lead back to the stand-in: ' + url)
                out.append(fetch(url)[1])
        return out

    def test_json_answers_have_links_rewritten_escaped_and_unescaped(self):
        for escaped in (True, False):
            FakeIndexer.json_escaped = escaped
            self.tmp2 = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, self.tmp2, True)
            self.store = os.path.join(self.tmp2, 'store')
            s, base = self.standin('record')
            blob = b''.join(self.json_crawl(base))
            self.assertNotIn(REAL_KEY.encode(), blob)
            self.assertNotIn(b'127.0.0.1:%d' % self.fake.server_port, blob)

    def test_json_record_then_replay_is_byte_identical(self):
        rec, rbase = self.standin('record')
        port = rec.server_port
        recorded = self.json_crawl(rbase)
        rec.shutdown()
        rec.server_close()
        self.fake.shutdown()
        self.fake.server_close()
        _, pbase = self.standin('replay', port=port)
        for i, (a, b) in enumerate(zip(recorded, self.json_crawl(pbase))):
            self.assertBytes(a, b, f'answer {i}')

    def test_no_real_key_reaches_a_side_or_the_store_in_any_body(self):
        bodies = {
            'xml': b'<error code="100" description="bad key %s"/>' % REAL_KEY.encode(),
            'json-escaped': json.dumps({'error': {'@attributes': {'code': '100', 'description': 'k ' + REAL_KEY}}}).encode(),
            'json-plain': ('{"msg": "' + REAL_KEY + '", "u": "http://elsewhere.example/x?apikey=' + REAL_KEY + '"}').encode(),
            'urlencoded': b'key=' + REAL_KEY.encode(),
        }
        s, base = self.standin('record')
        for name, body in bodies.items():
            FakeIndexer.error_body = body
            st, got = fetch(f'{base}/fake/api?t=search&q={name}&apikey=dummy')
            self.assertNotIn(REAL_KEY.encode(), got, name)
        stored = b''
        for root, _, files in os.walk(self.store):
            for f in files:
                stored += indexer_standin.rd(os.path.join(root, f), 'rb')
        self.assertNotIn(REAL_KEY.encode(), stored)

    def test_json_limit_error_is_detected(self):
        for body in (b'{"error":{"@attributes":{"code":"500","description":"Request limit reached"}}}',
                     b'{"error":{"@attributes":{"code":"429","description":"x"}}}',
                     b'{"error":{"code":"100","description":"API limit exceeded"}}'):
            self.assertTrue(indexer_standin.is_limit(200, body), body)
        for body in (b'{"error":{"@attributes":{"code":"100","description":"Incorrect user credentials"}}}',
                     b'{"item":[]}', b'not json'):
            self.assertFalse(indexer_standin.is_limit(200, body), body)

    def test_json_limit_answer_writes_marker(self):
        s, base = self.standin('record')
        FakeIndexer.error_body = b'{"error":{"@attributes":{"code":"500","description":"Daily limit reached"}}}'
        fetch(f'{base}/fake/api?t=search&q=l&o=json&apikey=d')
        self.assertTrue(s.state.limit_reached)

    def test_record_nzb_token_for_another_host_is_refused(self):
        import base64
        other = http.server.ThreadingHTTPServer(('127.0.0.1', 0), FakeIndexer)
        serve(other)
        self.addCleanup(other.server_close)
        self.addCleanup(other.shutdown)
        s, base = self.standin('record')
        hits = FakeIndexer.hits
        for host in (f'127.0.0.1:{other.server_port}', f'127.0.0.1:{self.fake.server_port}@127.0.0.1:{other.server_port}'):
            url = f'http://{host}/api?t=get&id=1&apikey={{KEY}}'
            token = base64.urlsafe_b64encode(url.encode()).decode().rstrip('=')
            st, _ = fetch(f'{base}/fake/nzb/{token}')
            self.assertEqual(st, 403)
        self.assertEqual(FakeIndexer.hits, hits)  # nothing was sent anywhere

    def test_links_on_the_api_hosts_bare_sibling_are_the_indexers_own(self):
        # DrunkenSlug: the key file says https://api.drunkenslug.com, its answers link NZBs on https://drunkenslug.com
        # (Drill-down 2026-12-01T040000Z: those links went past the stand-in with the key scrubbed, code 100).
        ix = {'url': 'https://api.drunkenslug.com', 'apikey': REAL_KEY}
        body = (b'<item><link>https://drunkenslug.com/getnzb/abc.nzb&amp;i=20&amp;r=' + REAL_KEY.encode() + b'</link>'
                b'<enclosure url="https://evil.example/getnzb/x.nzb"/></item>')
        out = indexer_standin.rewrite_links(body, ix, 'drunkenslug')
        self.assertNotIn(b'https://drunkenslug.com', out)
        self.assertNotIn(REAL_KEY.encode(), out)
        self.assertIn(b'https://evil.example/getnzb/x.nzb', out)  # another host is left alone
        for url, own in (('https://drunkenslug.com/getnzb/a', True), ('https://api.drunkenslug.com/api?t=get', True),
                         ('http://drunkenslug.com/getnzb/a', False), ('https://drunkenslug.com.evil.example/a', False),
                         ('https://evil.example/a', False), ('https://x.drunkenslug.com/a', False)):
            self.assertEqual(indexer_standin.on_own_host(url, ix), own, url)

    def record_one_search(self, delay):
        """Record one search page and its NZBs against a fake indexer that takes `delay` seconds; returns the bytes."""
        FakeIndexer.delay = delay
        rec, rbase = self.standin('record')
        out = self.crawl(rbase)
        rec.shutdown()
        rec.server_close()
        FakeIndexer.delay = 0.0
        return rec.server_port, out

    def timed_crawl(self, base):
        t = time.monotonic()
        out = self.crawl(base)
        return time.monotonic() - t, out

    def test_replay_waits_as_long_as_the_real_indexer_took_and_bytes_match(self):
        port, recorded = self.record_one_search(0.15)
        took, replayed = self.timed_crawl(self.standin('replay', port=port, cfg={'indexers': {}})[1])
        self.assertGreaterEqual(took, 0.15 * 8 * 0.9)  # 1 search page + 7 NZB files, each waits
        for a, b in zip(recorded, replayed):
            self.assertBytes(a, b)
        self.assertEqual(len(recorded), len(replayed))

    def test_replay_wait_can_be_switched_off(self):
        port, recorded = self.record_one_search(0.15)
        took, replayed = self.timed_crawl(self.standin('replay', port=port, wait=False)[1])
        self.assertLess(took, 0.5)
        for a, b in zip(recorded, replayed):
            self.assertBytes(a, b)

    def test_replayed_log_line_shows_the_wait_in_milliseconds(self):
        port, _ = self.record_one_search(0.2)
        s, base = self.standin('replay', port=port)
        fetch(f'{base}/fake/api?t=search&q=inception&offset=0&apikey=dummy')
        line = [x for x in s.state.log_lines if x.startswith('HIT ')][0]
        m = re.match(r'^HIT fake api offset=0&q=inception&t=search wait_ms=(\d+) from=\S+ t=\d+$', line)
        self.assertTrue(m, line)
        self.assertGreaterEqual(int(m.group(1)), 190)

    def test_wait_off_logs_zero_wait(self):
        port, _ = self.record_one_search(0.2)
        s, base = self.standin('replay', port=port, wait=False)
        fetch(f'{base}/fake/api?t=search&q=inception&offset=0&apikey=dummy')
        self.assertIn(' wait_ms=0 from=', s.state.log_lines[-1])

    def test_recording_without_a_recorded_time_replays_without_waiting(self):
        port, recorded = self.record_one_search(0.0)
        for root, _, files in os.walk(self.store):
            for f in files:
                if f.endswith('.meta.json'):
                    path = os.path.join(root, f)
                    meta = json.loads(indexer_standin.rd(path))
                    meta.pop('ms', None)  # what a recording made before this change looks like
                    indexer_standin.wr(path, json.dumps(meta))
        shutil.rmtree(os.path.join(self.store, 'list-a', 'fake', 'indexer.json'), True)
        s, base = self.standin('replay', port=port)
        took, replayed = self.timed_crawl(base)
        self.assertLess(took, 0.5)
        for a, b in zip(recorded, replayed):
            self.assertBytes(a, b)
        self.assertIn(' wait_ms=0 from=', s.state.log_lines[-1])

    def drop_cfg(self):
        ix = dict(self.cfg['indexers']['fake'], drop_params=['o'])
        return {'indexers': {'fake': ix}}

    def test_dropped_parameter_never_reaches_the_indexer_and_hits_the_same_answer(self):
        s, base = self.standin('record', cfg=self.drop_cfg())
        a = fetch(f'{base}/fake/api?t=search&q=x&o=json&apikey=dummy')
        self.assertEqual(a[0], 200)
        hits = FakeIndexer.hits
        b = fetch(f'{base}/fake/api?t=search&q=x&apikey=dummy')
        self.assertEqual(FakeIndexer.hits, hits)  # same stored answer, no second request
        self.assertBytes(a[1], b[1])
        self.assertTrue(a[1].lstrip().startswith(b'<?xml'))  # the indexer answered XML, as the live proxy makes it
        self.assertTrue(all('o' not in names for names in FakeIndexer.seen))

    def test_other_indexers_keep_the_parameter(self):
        s, base = self.standin('record')
        self.assertEqual(fetch(f'{base}/fake/api?t=search&q=x&o=json&apikey=dummy')[0], 200)
        self.assertIn('o', FakeIndexer.seen[-1])

    def test_replay_honours_the_dropped_parameter_without_a_key_file(self):
        s, base = self.standin('record', cfg=self.drop_cfg())
        recorded = fetch(f'{base}/fake/api?t=search&q=x&o=json&apikey=dummy')[1]
        s.shutdown()
        s.server_close()
        p, pbase = self.standin('replay', port=s.server_port, cfg={'indexers': {}})
        for suffix in ('&o=json', ''):
            st, body = fetch(f'{pbase}/fake/api?t=search&q=x{suffix}&apikey=dummy')
            self.assertEqual(st, 200)
            self.assertBytes(body, recorded)
        self.assertFalse([x for x in p.state.log_lines if x.startswith('MISS')])

    def test_dropped_parameter_setting_holds_no_key(self):
        s, base = self.standin('record', cfg=self.drop_cfg())
        fetch(f'{base}/fake/api?t=search&q=x&o=json&apikey=dummy')
        saved = indexer_standin.rd(os.path.join(self.store, 'list-a', 'fake', 'indexer.json'))
        self.assertEqual(json.loads(saved), {'drop_params': ['o']})
        self.assertNotIn(REAL_KEY, saved)

    # ---- who asked and when (review fix 1)
    def test_every_request_line_carries_the_client_address_and_the_time_it_was_answered(self):
        s, base = self.standin('record')
        before = int(time.time() * 1000)
        fetch(f'{base}/fake/api?t=search&q=a&apikey=d')   # RECORD
        fetch(f'{base}/fake/api?t=search&q=a&apikey=d')   # HIT
        FakeIndexer.force_status = 503
        fetch(f'{base}/fake/api?t=search&q=b&apikey=d')   # ERROR
        after = int(time.time() * 1000)
        _, pbase = self.standin('replay', port=0, cfg={'indexers': {}})
        p = self.last
        fetch(f'{pbase}/fake/api?t=search&q=never&apikey=d')  # MISS
        lines = s.state.log_lines + p.state.log_lines
        kinds = {}
        for line in lines:
            m = re.match(r'^(HIT|MISS|RECORD|ERROR) .* from=(\S+) t=(\d+)$', line)
            if m:
                kinds[m.group(1)] = (m.group(2), int(m.group(3)))
        self.assertEqual(set(kinds), {'HIT', 'MISS', 'RECORD', 'ERROR'}, lines)
        for ip, t in kinds.values():
            self.assertEqual(ip, '127.0.0.1')
            self.assertTrue(before - 1000 <= t <= after + 1000)

    # ---- what is stored (review fix 5)
    def stored_bodies(self):
        out = []
        for root, _, files in os.walk(self.store):
            out += [f for f in files if f.endswith('.body')]
        return out

    def test_an_error_answer_from_the_indexer_leaves_no_connection_open(self):
        FakeIndexer.force_status = 503
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always', ResourceWarning)
            got = indexer_standin.fetch_real_timed(f'http://127.0.0.1:{self.fake.server_port}/api?t=search&q=a')
            gc.collect()
        self.assertEqual(got, (503, 'text/plain', b'trouble', False))
        self.assertEqual([str(w.message) for w in caught if w.category is ResourceWarning], [])

    def test_server_errors_are_passed_on_not_stored_and_asked_again_later(self):
        s, base = self.standin('record')
        FakeIndexer.force_status = 503
        st, _ = fetch(f'{base}/fake/api?t=search&q=a&apikey=d')
        self.assertEqual(st, 503)
        self.assertEqual(self.stored_bodies(), [])
        self.assertTrue(any(re.match(r'^ERROR fake api .* -> 503 from=\S+ t=\d+$', x) for x in s.state.log_lines), s.state.log_lines)
        self.assertEqual(s.state.errors, 1)
        FakeIndexer.force_status = None
        hits = FakeIndexer.hits
        self.assertEqual(fetch(f'{base}/fake/api?t=search&q=a&apikey=d')[0], 200)
        self.assertEqual(FakeIndexer.hits, hits + 1)  # the top-up asked again
        self.assertEqual(len(self.stored_bodies()), 1)

    def test_other_4xx_and_newznab_errors_are_not_stored_but_gone_is_kept(self):
        s, base = self.standin('record')
        FakeIndexer.force_status = 403
        fetch(f'{base}/fake/api?t=search&q=a&apikey=d')
        FakeIndexer.force_status = None
        FakeIndexer.error_body = b'{"error":{"@attributes":{"code":"100","description":"Incorrect user credentials"}}}'
        fetch(f'{base}/fake/api?t=search&q=b&apikey=d')
        FakeIndexer.error_body = None
        self.assertEqual(self.stored_bodies(), [])
        self.assertEqual(s.state.errors, 2)
        for code in (404, 410):
            FakeIndexer.force_status = code
            self.assertEqual(fetch(f'{base}/fake/api?t=search&q=gone{code}&apikey=d')[0], code)
        self.assertEqual(len(self.stored_bodies()), 2)  # an NZB that is gone stays gone

    def test_a_network_error_is_an_error_answer_not_a_crash(self):
        s, base = self.standin('record')
        self.fake.shutdown()
        self.fake.server_close()
        st, _ = fetch(f'{base}/fake/api?t=search&q=a&apikey=d')
        self.assertGreaterEqual(st, 500)
        self.assertEqual(self.stored_bodies(), [])
        self.assertTrue(any(x.startswith('ERROR fake ') for x in s.state.log_lines))

    # ---- two identical requests together (review fix 6)
    def test_two_identical_requests_together_reach_the_indexer_once(self):
        FakeIndexer.delay = 0.4
        s, base = self.standin('record')
        out = []
        ts = [threading.Thread(target=lambda: out.append(fetch(f'{base}/fake/api?t=search&q=same&apikey=d'))) for _ in range(2)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(FakeIndexer.hits, 1)
        self.assertEqual([o[0] for o in out], [200, 200])
        self.assertBytes(out[0][1], out[1][1])

    # ---- an indexer's pace: one request at a time, and a rest after each answer
    def paced(self, pace=4):
        """A recording stand-in on a stopped clock, `fake` with a pace and `other` without: (server, address, the rests)."""
        one = self.cfg['indexers']['fake']
        s, base = self.standin('record', cfg={'indexers': {'fake': dict(one, pace_s=pace), 'other': one}})
        now, rests = [100.0], []

        def sleep(seconds):
            rests.append(seconds)
            now[0] += seconds
        s.state.ticks, s.state.sleep = lambda: now[0], sleep
        return s, base, now, rests

    def test_a_paced_indexer_rests_after_each_answer_searches_and_nzbs_alike(self):
        s, base, now, rests = self.paced()
        body = fetch(f'{base}/fake/api?t=search&q=a&apikey=d')[1]
        self.assertEqual(rests, [])  # nothing asked before it
        now[0] += 1
        fetch(re.search(rb'<link>([^<]*)</link>', body).group(1).decode().replace('&amp;', '&'))
        self.assertEqual(rests, [3.0])  # what is left of the rest
        fetch(f'{base}/fake/api?t=search&q=b&apikey=d')
        self.assertEqual(rests, [3.0, 4.0])
        now[0] += 60
        fetch(f'{base}/fake/api?t=search&q=c&apikey=d')
        self.assertEqual(rests, [3.0, 4.0])  # rested long enough already
        self.assertEqual(FakeIndexer.hits, 4)

    def test_a_stored_answer_and_another_indexer_wait_for_nothing(self):
        s, base, now, rests = self.paced()
        for path in ('fake/api?t=search&q=a', 'fake/api?t=search&q=a', 'other/api?t=search&q=a', 'other/api?t=search&q=b'):
            self.assertEqual(fetch(f'{base}/{path}&apikey=d')[0], 200)
        self.assertEqual((rests, FakeIndexer.hits), ([], 3))

    def test_a_pace_that_is_no_number_from_0_to_60_is_no_pace(self):
        for n, pace in enumerate((0, -1, 60.5, 10 ** 400, float('inf'), float('nan'), '4', True, None, [4])):
            FakeIndexer.hits = 0
            s, base, now, rests = self.paced(pace)
            s.state.listname = f'list-{n}'  # nothing stored in it yet
            for q in 'ab':
                self.assertEqual(fetch(f'{base}/fake/api?t=search&q={q}&apikey=d')[0], 200, pace)
            self.assertEqual((rests, FakeIndexer.hits), ([], 2), pace)

    def test_a_paced_indexer_is_asked_one_request_at_a_time_in_the_order_they_came(self):
        s, base, now, rests = self.paced()
        turns, said, first_in, let_go = s.state, [], threading.Event(), threading.Event()

        def ask(n):
            with turns.turn('fake', 4):
                said.append(f'{n} in')
                if n == 0:
                    first_in.set()
                    let_go.wait(10)
                said.append(f'{n} out')
        ts = [threading.Thread(target=ask, args=(n,)) for n in range(4)]
        for t in ts:
            before = turns.turns.get('fake')
            t.start()
            while turns.turns.get('fake') is before:  # in the queue before the next one comes
                time.sleep(0.001)
        self.assertTrue(first_in.wait(10))
        self.assertEqual((said, rests), (['0 in'], []))
        let_go.set()
        for t in ts:
            t.join(10)
        self.assertEqual(said, [f'{n} {way}' for n in range(4) for way in ('in', 'out')])
        self.assertEqual(rests, [4.0] * 3)

    def test_two_requests_at_once_reach_a_paced_indexer_one_after_the_other(self):
        s, base, now, rests = self.paced()
        real, let_go, inside, most = indexer_standin.fetch_real_timed, threading.Event(), [], []
        first_in = threading.Event()

        def fetch_real_timed(url):
            inside.append(url)
            most.append(len(inside))
            first_in.set()
            let_go.wait(10)
            try:
                return real(url)
            finally:
                inside.remove(url)
        got = []
        ask = lambda q: threading.Thread(target=lambda: got.append(fetch(f'{base}/fake/api?t=search&q={q}&apikey=d')[0]))  # noqa: E731
        with mock.patch.object(indexer_standin, 'fetch_real_timed', fetch_real_timed):
            a, b = ask('a'), ask('b')
            a.start()
            self.assertTrue(first_in.wait(10))
            before, end = s.state.turns.get('fake'), time.monotonic() + 5
            b.start()
            while s.state.turns.get('fake') is before and time.monotonic() < end:  # until the second one waits its turn
                time.sleep(0.001)
            let_go.set()
            a.join(10)
            b.join(10)
        self.assertEqual((got, most, rests), ([200, 200], [1, 1], [4.0]))

    def test_a_request_that_failed_gives_its_turn_on(self):
        s, base, now, rests = self.paced()
        with self.assertRaises(RuntimeError):
            with s.state.turn('fake', 4):
                raise RuntimeError
        self.assertEqual(fetch(f'{base}/fake/api?t=search&q=a&apikey=d')[0], 200)
        self.assertEqual(rests, [4.0])

    # ---- the dropped-parameter setting is fixed once answers exist (review fix 7)
    def test_a_different_dropped_parameter_setting_stops_with_one_sentence(self):
        s, base = self.standin('record', cfg=self.drop_cfg())
        fetch(f'{base}/fake/api?t=search&q=x&o=json&apikey=dummy')
        for cfg in (self.cfg, {'indexers': {'fake': dict(self.cfg['indexers']['fake'], drop_params=['o', 'x'])}}):
            problems = indexer_standin.setting_conflicts(cfg, self.store, 'list-a')
            self.assertEqual(len(problems), 1, problems)
            self.assertIn('new list name', problems[0])
            with self.assertRaises(ValueError):
                indexer_standin.make_server(cfg, self.store, 'record', 'list-a', port=0, bind='127.0.0.1')
        self.assertEqual(indexer_standin.setting_conflicts(self.drop_cfg(), self.store, 'list-a'), [])
        self.assertEqual(indexer_standin.setting_conflicts(self.cfg, self.store, 'list-new'), [])
        saved = json.loads(indexer_standin.rd(os.path.join(self.store, 'list-a', 'fake', 'indexer.json')))
        self.assertEqual(saved, {'drop_params': ['o']})  # nothing deleted, nothing asked again


GB = 1024 ** 3


def posts(n, extra=()):
    """(title, size) of n ordinary 5 GB posts, plus the given ones up front."""
    return list(extra) + [(f'Film.2023.2160p.WEB-DL.DDP5.1.HEVC-G{i}', 5 * GB) for i in range(n)]


def xml_answer(items, base):
    """A search answer in NinjaCentral's XML layout (newznab size attribute and enclosure length, as captured on Brain)."""
    body = ''.join(
        f'<item>\n\t<title>{t.replace("&", "&amp;")}</title>\n\t<link>{base}/getnzb/{i}.nzb&amp;r={REAL_KEY}</link>\n'
        f'\t<enclosure url="{base}/getnzb/{i}.nzb&amp;r={REAL_KEY}" length="{s}" type="application/x-nzb" />\n'
        f'\t<newznab:attr name="category" value="2040" />\n\t\t<newznab:attr name="size" value="{s}" />\n</item>\n'
        for i, (t, s) in enumerate(items))
    return (f'<?xml version="1.0" encoding="utf-8" ?> \n<rss version="2.0" xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/">\n'
            f'<channel>\n<title>NinjaCentral</title>\n<newznab:response offset="0" total="{len(items)}" />\n{body}</channel>\n</rss>\n').encode()


def json_answer(items, base):
    """A search answer in NinjaCentral's o=json layout (channel.item, attr list of @attributes, as captured on Brain)."""
    return json.dumps({'@attributes': {'version': '2.0'}, 'channel': {'title': 'NinjaCentral', 'response': {
        '@attributes': {'offset': '0', 'total': str(len(items))}}, 'item': [
        {'title': t, 'link': f'{base}/getnzb/{i}.nzb&r={REAL_KEY}',
         'enclosure': {'@attributes': {'url': f'{base}/getnzb/{i}.nzb&r={REAL_KEY}', 'length': str(s), 'type': 'application/x-nzb'}},
         'attr': [{'@attributes': {'name': 'category', 'value': '2040'}}, {'@attributes': {'name': 'size', 'value': str(s)}}]}
        for i, (t, s) in enumerate(items)]}}, separators=(',', ':')).encode()


class ListIndexer(http.server.BaseHTTPRequestHandler):
    """A fake indexer that answers every search with `items` in the format asked for (o=json or XML)."""
    items = []
    hits = 0

    def log_message(self, *a):
        pass

    def do_GET(self):
        type(self).hits += 1
        base = f'http://127.0.0.1:{self.server.server_port}'
        q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        body = json_answer(self.items, base) if q.get('o') == 'json' else xml_answer(self.items, base)
        self.send_response(200)
        self.send_header('Content-Type', 'application/json' if q.get('o') == 'json' else 'text/xml')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def titles(fmt, body):
    if fmt == 'json':
        items = json.loads(body)['channel'].get('item', [])
        return [i['title'] for i in (items if isinstance(items, list) else [items])]
    return [t.decode() for t in re.findall(rb'<title>([^<]*)</title>', body) if t != b'NinjaCentral']


class UntouchedTest(unittest.TestCase):
    """#185: the stand-in passes every answer on as the indexer sent it (KaijuFlow's own filters do the rest, as at home),
    and a later page is asked of the indexer and recorded like any other request."""

    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.store = os.path.join(tmp, 'store')
        ListIndexer.items, ListIndexer.hits = [], 0
        self.fake = serve(http.server.ThreadingHTTPServer(('127.0.0.1', 0), ListIndexer))
        self.addCleanup(self.fake.server_close)
        self.addCleanup(self.fake.shutdown)
        self.cfg = {'indexers': {'fake': {'url': f'http://127.0.0.1:{self.fake.server_port}', 'apikey': REAL_KEY}}}

    def standin(self, mode, port=0, **kw):
        s = serve(indexer_standin.make_server(self.cfg, self.store, mode, 'l', port=port, bind='127.0.0.1', wait=False, **kw))
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        return s, f'http://127.0.0.1:{s.server_port}'

    def test_every_post_goes_out_as_the_indexer_sent_it_oversize_disc_images_and_past_the_first_100_included(self):
        ListIndexer.items = posts(118, [('Film.2023.2160p.BluRay.REMUX.HEVC-BIG', 40 * GB),
                                        ('Film.2023.COMPLETE.UHD.BLURAY-DISC', 20 * GB), ('Film 2023 BDMV 1080p', 20 * GB)])
        for fmt, ask in (('xml', 't=movie&imdbid=1&cat=2000'), ('json', 't=movie&imdbid=1&cat=2000&o=json&limit=100')):
            with self.subTest(fmt):
                _, base = self.standin('record')
                st, body = fetch(f'{base}/fake/api?{ask}&apikey=dummy')
                self.assertEqual(st, 200)
                self.assertEqual(len(titles(fmt, body)), 121)
                self.assertEqual(titles(fmt, body)[:3], ['Film.2023.2160p.BluRay.REMUX.HEVC-BIG',
                                                         'Film.2023.COMPLETE.UHD.BLURAY-DISC', 'Film 2023 BDMV 1080p'])
                self.assertNotIn(REAL_KEY.encode(), body)

    def test_a_later_page_is_recorded_from_the_indexer_and_replayed_byte_identical_without_it(self):
        ListIndexer.items = posts(5)
        rec, base = self.standin('record')
        ask = '/fake/api?t=search&q=Film%202023&cat=2000&offset=100&apikey=dummy'
        st, recorded = fetch(base + ask)
        self.assertEqual((st, len(titles('xml', recorded))), (200, 5))
        self.assertEqual(ListIndexer.hits, 1)  # asked of the indexer, not answered empty
        self.assertTrue(any(x.startswith('RECORD fake api cat=2000&offset=100&') for x in rec.state.log_lines), rec.state.log_lines)
        rec.shutdown()
        rec.server_close()
        self.fake.shutdown()  # replay never needs the indexer
        rep, rbase = self.standin('replay', port=rec.server_port)
        st, replayed = fetch(rbase + ask)
        self.assertEqual(st, 200)
        self.assertTrue(replayed == recorded, 'replay serves the later page as it was recorded')
        self.assertEqual(ListIndexer.hits, 1)
        self.assertTrue(rep.state.log_lines[-1].startswith('HIT fake api cat=2000&offset=100&'), rep.state.log_lines)


if __name__ == '__main__':
    unittest.main()
