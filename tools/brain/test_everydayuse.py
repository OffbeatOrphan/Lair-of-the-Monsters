"""Tests for everydayuse.py (#650, spec #647): what the everyday KaijuFlow used of the indexers, read from its log in Docker.

    python3 -I -m unittest discover -s tools/brain -p 'test_everydayuse.py'
"""
import datetime
import json
import subprocess
import unittest

import everydayuse as eu

SECRET = 'k3y-that-must-not-show'
SINCE = datetime.datetime(2026, 12, 2, 0, 0, tzinfo=datetime.timezone.utc)
SLUGS = ('ninjacentral', 'drunkenslug')


def line(at, text):
    return f'{at}.002328112Z {text}\n'


def search(at, name='NinjaCentral', ok=True, tag='[KF-STEP] '):
    return line(at, tag + json.dumps({'step': 'indexer_page', 'source': name, 'ms': 40, 'ok': ok, 't': at + '.002Z', 'page': 1}))


def download(at, host='ninjacentral.co.za'):
    return line(at, f'▶️ Play entry [movie:tt1::] [grab #1]   📥 Downloading NZB from indexer: https://{host}/api?t=get&id=1&apikey={SECRET}...')


START = line('2026-12-01T09:00:00', '✅ Created default config.json')


class EverydayDocker:
    """Docker with the everyday KaijuFlow in it, answering only commands that read. `state`: its containers' state, or
    None when it has none. What the real ones print was seen on 2026-12-06 (Docker's `ps -a` and `logs --timestamps`):
    one line per container, and each log line after its UTC time with nine decimals, the app's stdout and stderr apart.
    `fail` maps a verb to its error; `gone`: no docker command at all. `new`: the log of the one with the new name, which
    stands beside it once the app moved."""

    def __init__(self, state='running', log=START, err='', fail=None, gone=False, new=None):
        self.state, self.log, self.err, self.fail, self.gone, self.new, self.commands = state, log, err, fail or {}, gone, new, []

    def __call__(self, argv, timeout=60):
        self.commands.append(list(argv))
        if self.gone:
            raise FileNotFoundError(2, 'No such file or directory', 'docker')
        verb = argv[1]
        assert argv[0] == 'docker' and verb in ('ps', 'logs'), f'not a command that only reads: {argv}'
        if verb in self.fail:
            return subprocess.CompletedProcess(argv, 1, '', self.fail[verb] + '\n')
        if verb == 'logs':
            assert '--timestamps' in argv and '-f' not in argv, argv
            if argv[-1] == 'codename-kaiju-codename-kaiju-1':
                return subprocess.CompletedProcess(argv, 0, self.new, '')
            assert argv[-1] == 'kaijuflow-kaijuflow-1', argv
            return subprocess.CompletedProcess(argv, 0, self.log, self.err)
        rows = [('kaijuflow-altmount-1', 'kaijuflow', 'altmount'), ('kaijuflow-kaijuflow-1', 'kaijuflow', 'kaijuflow')]
        if self.state is None or (self.state != 'running' and '-a' not in argv):
            rows = []
        if self.new is not None:
            rows += [('codename-kaiju-altmount-1', 'codename-kaiju', 'altmount'), ('codename-kaiju-codename-kaiju-1', 'codename-kaiju', 'codename-kaiju')]
        rows = [r for r in rows if f'label=com.docker.compose.project={r[1]}' in argv]
        fmt = argv[argv.index('--format') + 1].replace('\\t', '\t')
        return subprocess.CompletedProcess(argv, 0, ''.join(
            fmt.replace('{{.Names}}', n).replace('{{.Label "com.docker.compose.project"}}', p)
            .replace('{{.Label "com.docker.compose.service"}}', s) + '\n' for n, p, s in rows), '')


class EverydayUse(unittest.TestCase):
    def read(self, **kw):
        self.docker = EverydayDocker(**kw)
        return eu.read_use(self.docker, SINCE, SLUGS)

    def test_every_search_and_download_since_the_reset_is_counted_by_indexer(self):
        requests, why = self.read(log=START + search('2026-12-01T23:59:59') + search('2026-12-02T10:00:00')
                                  + search('2026-12-02T10:00:01', 'DrunkenSlug', ok=False)  # it was sent all the same
                                  + download('2026-12-02T10:00:02') + download('2026-12-02T10:00:03', 'api.drunkenslug.com')
                                  + line('2026-12-02T10:00:04', '[KF-STEP] {"step":"nzb_fetch","source":"NinjaCentral","ms":1,"ok":true}'))
        self.assertIsNone(why)
        self.assertEqual([(s, k, w.strftime('%d %H:%M:%S')) for s, k, w in requests], [
            ('ninjacentral', 'search', '02 10:00:00'), ('drunkenslug', 'search', '02 10:00:01'),
            ('ninjacentral', 'download', '02 10:00:02'), ('drunkenslug', 'download', '02 10:00:03')])

    def test_one_that_is_stopped_now_still_counts_what_it_used(self):
        requests, why = self.read(state='exited', log=START + search('2026-12-02T10:00:00'))
        self.assertEqual((len(requests), why), (1, None))

    def test_it_is_read_under_its_new_name_and_with_the_old_one_still_there(self):
        new = search('2026-12-02T11:00:00', tag='[KAIJU-STEP] ')
        for kw, count in (({'state': None, 'new': START + new}, 1),
                          ({'state': 'exited', 'log': START + search('2026-12-02T10:00:00'), 'new': START + new}, 2)):
            requests, why = self.read(**kw)
            self.assertEqual((len(requests or ()), why), (count, None))
        # the new one was made today: what it dropped, if anything, is not known
        self.assertEqual(self.read(state='exited', new=new), (None, "its log doesn't go back far enough"))

    def test_a_log_that_starts_after_the_reset_is_not_known(self):
        # the container was made anew (an update), or Docker dropped the oldest lines
        requests, why = self.read(log=search('2026-12-02T10:00:00'))
        self.assertEqual((requests, why), (None, "its log doesn't go back far enough"))
        self.assertEqual(self.read(log='')[0], None)
        self.assertEqual(self.read(log=search('2026-12-02T10:00:00'), err=START)[1], None)  # its oldest line is on stderr

    def test_a_request_of_an_indexer_the_key_file_does_not_know_is_not_known(self):
        for log in (search('2026-12-02T10:00:00', 'My best one'), download('2026-12-02T10:00:00', 'cdn.example')):
            requests, why = self.read(log=START + log)
            self.assertEqual((requests, why), (None, 'it used an indexer the key file has no limits for'))

    def test_a_search_line_that_cannot_be_read_is_not_known(self):
        requests, why = self.read(log=START + line('2026-12-02T10:00:00', '[KF-STEP] {"step":"indexer_page","sou'))
        self.assertEqual((requests, why), (None, "its log can't be read"))

    def test_docker_that_cannot_be_read_or_has_no_everyday_kaijuflow_is_not_known(self):
        for kw, said in (({'state': None}, 'Docker has no log of it'), ({'gone': True}, "Docker can't be read"),
                         ({'fail': {'ps': 'Cannot connect to the Docker daemon'}}, "Docker can't be read"),
                         ({'fail': {'logs': SECRET}}, "its log can't be read")):
            self.assertEqual(self.read(**kw), (None, said))


if __name__ == '__main__':
    unittest.main()
