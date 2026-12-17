"""powerpage.py's own tests (#884), beside the Tester's test_powerpage.py, whose made-up build they use: the search for keys and
addresses word by word, a check followed while it runs, the batches a session sends, and a list that is empty or half filled in."""
import contextlib
import io
import json
import os
import re
import shutil
import tomllib
import unittest
from unittest import mock

import brainrun
import cleansearch
import powerpage
import powertest
import test_powerpage
import test_powerpage_html as html
from test_powerpage import APP, EVENING, FAILED, FIXTURE, KEY, NIGHT, PROGRESS, read, write

STAMP = '2026-12-12T12:00:00.000Z'


class Case(test_powerpage.Case):
    def command(self, *args, given=''):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch('sys.stdin', io.StringIO(given)):
            code = powerpage.main([str(a) for a in args])
        return code, out.getvalue()


class SearchTest(Case):
    def clean(self, words):
        return powerpage._search()(words)

    def test_what_is_private_is_left_out_and_the_sentence_stays(self):
        key = 'a7' + 'c19e04f2' * 3 + '55'
        for words, want in (
                ('See https://films.example/x?y=1.', 'See [left out: a web address].'),
                ('It is at (http://10.0.0.7:8080/up), I think', 'It is at ([left out: a web address]), I think'),
                ('The box at 10.0.0.7:8080 answered', 'The box at [left out: a web address] answered'),
                ('It asked www.films.example twice', 'It asked [left out: a web address] twice'),
                ('It asked films' + '.com/api, then stopped', 'It asked [left out: a web address], then stopped'),
                (f'The key {key} was refused', 'The key [left out: a key] was refused'),
                (f'({KEY.upper()})', '([left out: a key])'),
                ('password: hunter22, then in', '[left out: a key], then in'),
                ('jo@films.example wrote', '[left out: a login] wrote')):
            with self.subTest(words=words):
                self.assertEqual(self.clean(words), want)
                self.assertEqual(self.clean(want), want)

    def test_names_of_files_films_and_changes_stay(self):
        for words in ('The.Quiet.Lamp.2031.1080p.WEB-DL.DDP5.1.H264-NOBODY', 'Talk.To.Me.2032.2160p.UHD.BluRay.x265-NOBODY', 'powerpage.py:12 and list.toml',
                      'at commit c0ffee1', 'the page on claude.ai', 'version 1.2.3', 'a token: the small one', 'It passed 12:30:00.5, i.e. at once', 'L@mp.2031.mkv'):
            with self.subTest(words=words):
                self.assertEqual(self.clean(words), words)

    def test_what_looks_like_an_address_a_login_or_a_key_goes_whatever_its_shape(self):
        """In {} stands what must go, with nothing of it left; · is a dot, so that no address stands in this file. The rest stays."""
        for words in (
                # addresses without https://, and other ways to write one
                'It asked {api·lampnews·su} for it', '{news·harbour·nl:563} refused', 'Both {news·lamp·eu}, {lampindex·ws} and {lamp·me}.', '{lamp·com·au/api} is down',
                '{api·lampindex·life} timed out', 'So did {lamps·ninja:443}; {lamps·cc} did not', '({lamps·app})', 'See {LAMPS·DE}', 'See {Lamps·de}', '{lamp-server·internal}',
                '{my_box·lamp·nl} answered', 'It said ...{news·lamp·nl}', '{news·lamp·sh} and {api·lamp·md}', '{films·lamp·weird:8443} answered', '{films·lamp·weird/api?t=1}',
                '{github·com/someone/lamps} has it', '{claude·ai/artifact/abc} shows it', 'In "{https:\\/\\/films·lamp·nl\\/api}" it says', 'Got {https%3A%2F%2Ffilms·lamp·nl%2Fapi} back',
                '{lampbox:8080} answered', 'The {lamp-server:8080/up} page', 'At {2001:db8::7} it is', '{[2001:db8::17]:8080} answered', '{fe80::1ff:fe23:4567:890a}', 'card {0a:1b:2c:3d:4e:5f}',
                # logins
                '{keeper@lampbox} came in', '{jo:hunter22@news·lamp·nl}', 'with {password: correcthorse}', 'the {password is hunter22}.', '{Password = correcthorse}, then', '{pass: hunter22}',
                '{pw=hunter22}', '{passwd hunter22}', '{username=joharbour}', '{username: keeper77}', '{user=keeper77} {pass=hunter22x}', 'the {login jo / hunter22} works', 'as {user keeper77}',
                '{"password":"correcthorse"}', 'the {passphrase is correcthorse}', '{login: jo}',
                # keys
                '{access_token=abc123def456}', '{nzbkey=abc123def456}&t=search', 'sent {Bearer abc123def456ghi789}', 'the {key is abc123def456ghi7}', '{Authorization: Basic a2VlcGVyOndpY2s=}',
                '{X-Api-Key: abcdefabcdefabcd}', 'an {apikey abcdef0123456789} here', '{key=0123abcd0123abcd}', 't=search&{apikey%3D0123abcd0123abcd9}', '{Basic a2VlcGVyOndpY2s=}',
                '{"api_key": "0123abcd"}', 'the {secret: lamp2031x}'):
            words = words.replace('·', '.')
            private = re.findall(r'{(.+?)}', words)
            with self.subTest(words=words):
                got = self.clean(re.sub(r'{(.+?)}', r'\1', words))
                rest = [re.escape(part) for part in re.split(r'{.+?}', words)]
                self.assertRegex(got, r'["\']?\[left out: a (?:key|login|web address)\]["\']?'.join(rest) + r'\Z', f'{private} did not go, or more than that')
                self.assertEqual(self.clean(got), got, 'a second time it says something else')

    def test_a_sentence_a_release_and_a_file_stay_readable(self):
        for words in (
                # releases
                'Skipped: The.Quiet.Lamp.2031.1080p.WEB-DL.DDP5.1.H264-NOBODY. Why: a piece of it is missing', 'the.quiet.lamp.2031.2160p.web.h265-nobody', 'The.Quiet.Lamp.S01E02.1080p.HEVC.x265-NOBODY',
                'Talk.To.Me', 'The.Office.US', 'Love.Is.Blind.UK.S03E01.720p.WEB.h264-NOBODY', 'The.Quiet.Lamp.2031.MULTi.1080p.BluRay.x264.nl', '[Nobody] The Quiet Lamp - 07 (1080p) [0A1B2C3D].mkv',
                'The_Quiet_Lamp_2031_1080p', 'Th3.L@mp.2031.1080p.WEB-NOBODY', 'The.Lamp.2031.S05E10.A.Light!.Lamp.17.vs..Bell!!.1080p.BDRip.x265.10bit.AC3.5.1.NOBODY', 'L@mp.2031.mkv', 'Lamp.2031/Lamp.2031.mkv', 'Blade.Lamp.2049.UHD', 'the key The.Quiet.Lamp.2031.1080p.WEB-DL was it',
                # what the page says of a film with such a name
                'Password: asks for the list of copies', 'The Password: waits, as a person reading the page does', 'Username: presses play', 'Basic Instinct: the video came 2.9 s after the press',
                'Secret: searches for it by name', 'Blade Runner:2049', 'The test ended. Pass: 5 of 5 gave the right video', 'Fail: 1 of 1 title failed',
                # files, code and times
                'powerpage.py:12, index.html:196 and list.toml', 'docs/agents/power-page.md', 'in tools/brain/powerpage/index.html', 'test_powerpage.py', 'runs/1/2026-12-11T215000Z-quick-check/progress.log',
                'record.jsonl, log.gz, a.sh and main.ts:1200', 'actions/checkout@v4', 'at 12:30:00, 5:54:00 PM and 2026-12-12T06:00:00+00:00', 'version 1.2.3', 'i.e. at once, e.g. now', 'Wait...then go',
                # sentences
                'the page on claude.ai, and github.com too', 'the password is missing', 'a password: the small one', 'the login works', 'the login is broken', 'user 2 and user 3', 'the key is in the folder',
                'a token: the small one', 'The key fits. The token is gone', 'no login, no key', 'the page: it is there', 'Three keys: one fits', 'commit c0ffee1 is the key', 'at commit c0ffee1', 'the session key was refused'):
            with self.subTest(words=words):
                self.assertEqual(self.clean(words), words)

    def test_a_step_named_by_hand_is_searched_in_the_page_too(self):
        self.add('run', run=1, commit='c' * 40)
        for _ in range(2):
            self.add('step', run=1, name='https://lamps.test/x', count=2)
        self.assertEqual(self.page()['runs'][0]['counted'], {'[left out: a web address]': 4})

    def test_when_the_search_cannot_run_nothing_is_given_out(self):
        self.add('said', who='Fixer', round=1, line='L1', words='The bell rang at the harbour.')
        os.remove(f'{self.home}/kaijuflow-test/indexers.json')
        for give in (powerpage.page, powerpage.unsent, powerpage.waiting):
            with self.subTest(give=give.__name__), self.assertRaises(cleansearch.CannotRun):
                give(self.folder)
        code, said = self.command('unsent', 900, 'side-900')
        self.assertEqual(code, 2)
        self.assertIn('Nothing is given out', said)
        self.assertNotIn('harbour', said)


class RunningTest(Case):
    """A check followed while it runs: its folder has no log of the app until it ends."""

    def setUp(self):
        super().setUp()
        self.folders = f'{self.home}/brain-runs'
        os.makedirs(f'{self.folders}/2026-12-10T101010Z-quick-check')
        self.add('run', run=1, commit='c' * 40)

    def test_each_step_is_taken_once_live_and_at_the_end(self):
        whole = self.check(None, f'{FIXTURE}/{NIGHT}')
        app, progress = read(f'{whole}/{APP}'), read(f'{whole}/{PROGRESS}')
        check, clock, said = f'{self.folders}/{NIGHT}', [0.0], []
        skipped = app.index('▶️')  # between the copy that was skipped and the line that says why

        def sleep(seconds):
            clock[0] += seconds
            turn = round(clock[0] / powerpage.EVERY)
            if turn == 2:
                write(f'{check}/{PROGRESS}', progress[:len(progress) // 2])
            if turn == 12:
                write(f'{check}/{PROGRESS}', progress)
                write(f'{check}/{APP}', app)
        asked = []

        def log(since):
            asked.append(since)
            return app[:skipped] if clock[0] < 20 else app[:-400]
        self.assertTrue(powerpage.follow(self.folder, 1, runs=self.folders, log=log, now=lambda: clock[0], sleep=sleep, say=said.append))
        self.assertEqual(set(asked), {'2026-12-12T05:59:30Z'}, 'the log is read from the time the check began')
        shown, counted = powerpage.steps(check)
        run = self.page()['runs'][0]
        self.assertEqual(sorted((s['when'][:19], s['words']) for s in run['steps']), sorted((s['when'][:19], s['words']) for s in shown))
        self.assertIn('. Why: ', ' '.join(s['words'] for s in shown), 'no copy was skipped: this shows nothing of the reason')
        self.assertIn(NIGHT, said[0], 'it does not say which check it follows')
        self.assertEqual(run['counted'], counted)
        self.assertEqual(sum(int(w.split()[0]) for w in said if 'new steps' in w), len(shown) + sum(counted.values()), 'it did not say everything there is to send')
        self.assertIn('the check has ended', said[-1])

    def test_it_stops_when_nothing_comes(self):
        clock, said = [0.0], []
        self.assertFalse(powerpage.follow(self.folder, 1, runs=self.folders, log=self.fail, now=lambda: clock[0],
                                          sleep=lambda s: clock.__setitem__(0, clock[0] + 60), say=said.append))
        self.assertIn('no check began', said[-1])

    def test_a_check_followed_before_its_run_began_is_waited_for(self):
        check, clock = self.check(None, f'{FIXTURE}/{FAILED}'), [0.0]

        def sleep(seconds):
            clock[0] += seconds
            if 30 <= clock[0] < 30 + powerpage.EVERY:
                self.add('run', run=2, commit='c' * 40)
        self.assertTrue(powerpage.follow(self.folder, 2, check, now=lambda: clock[0], sleep=sleep, say=lambda words: None))
        self.assertEqual(len(self.page()['runs'][1]['steps']) + sum(self.page()['runs'][1]['counted'].values()), 22)

    def test_two_checks_in_one_run_do_not_hide_each_other(self):
        """The same check twice, an hour apart, has the same steps to count by name."""
        for name in (EVENING, FAILED):
            powerpage.take(self.folder, 1, self.check(1, f'{FIXTURE}/{name}'))
        first, second = (powerpage.steps(f'{self.folder}/runs/1/{name}')[1] for name in (EVENING, FAILED))
        self.assertEqual(self.page()['runs'][0]['counted'], {n: first.get(n, 0) + second.get(n, 0) for n in {**first, **second}})

    def test_a_clock_put_right_is_no_new_day(self):
        check = f'{self.home}/alone/2026-12-11T235950Z-quick-check'
        write(f'{check}/{PROGRESS}', ''.join(f'{t} [0/1] > list: The Quiet Lamp\n' for t in ('23:59:58', '23:59:56', '00:00:01', '23:59:59', '00:00:02')))
        self.assertEqual([s['when'] for s in powerpage.steps(check)[0]], [f'2026-12-{t}Z' for t in ('11T23:59:58', '11T23:59:56', '12T00:00:01', '11T23:59:59', '12T00:00:02')])

    def test_an_odd_step_is_counted_and_never_stops_the_rest(self):
        check = f'{self.home}/alone/{NIGHT}'
        tag = '2026-12-12T06:00:00.123456789Z [KAIJU-STEP] '
        write(f'{check}/{APP}', ''.join(f'{tag}{body}\n' for body in ('{"step":"list","ms":"long","ok":true}', '{"step":"played","title":', '[1]', '{"step":"played","ok":true,"title":"The.Quiet.Lamp"}')))
        shown, counted = powerpage.steps(check)
        self.assertEqual([s['words'] for s in shown], ['Playing: The.Quiet.Lamp'])
        self.assertEqual(counted, {'list': 1, 'played': 1, powerpage.NO_NAME: 1})


class Documents:
    """The page's documents on claude.ai, as db_write and db_query treat them: one that is there is written over only by naming its version."""

    def __init__(self):
        self.at = {}

    def write(self, ops):
        for op in ops:
            there = self.at.get(op['path'])
            if (there or {}).get('version') != op.get('ifVersion'):
                raise AssertionError(f"{op['path']}: the version does not fit")
        for op in ops:
            self.at[op['path']] = {'id': op['path'].split('/')[1], 'data': json.loads(json.dumps(op['data'])), 'version': op.get('ifVersion', 0) + 1}

    def query(self, sent=None, where=None):
        where = where or {'sent': sent}
        found = [json.dumps(d, ensure_ascii=False) for d in self.at.values() if where.items() <= d['data'].items()]
        return '\n'.join(['{"count": %d}' % len(found), '<untrusted-document-1>', *found, '</untrusted-document-1>'])


class SendingTest(Case):
    def setUp(self):
        super().setUp()
        self.documents = Documents()

    def send_batch(self, stamp, change=lambda text: text):
        ops, left = powerpage.batch(self.folder, stamp)
        if ops:
            self.documents.write(ops)
            powerpage.sent(self.folder, powerpage.read_documents(change(self.documents.query(stamp))))
        return ops, left

    def test_in_batches_until_nothing_is_left(self):
        self.play()
        stamps, left = [], 1
        while left:
            stamps.append(f'2026-12-12T12:00:{len(stamps):02}.000Z')
            ops, left = self.send_batch(stamps[-1])
            self.assertLess(len(json.dumps(ops, ensure_ascii=False)), powerpage.AT_ONCE + 2000)
        self.assertGreater(len(stamps), 1, 'all in one batch: this shows nothing')
        self.assertEqual(powerpage.unsent(self.folder), [])
        places = [p['n'] for d in self.documents.at.values() for p in d['data']['pieces']]
        self.assertEqual(len(places), len(set(places)), 'a piece was sent twice')
        self.add('run', run=4, commit='c' * 40)  # what stands at place 0 changes, and is written over
        self.send_batch(STAMP)
        self.assertEqual(self.documents.at['page/now']['version'], 2)
        self.assertEqual(powerpage.batch(self.folder, STAMP), ([], 0))

    def test_a_piece_that_came_out_wrong_is_sent_again(self):
        self.add('said', who='Fixer', round=1, line='L1', words='The bell rang twice.')
        self.add('run', run=1, commit='c' * 40)
        self.add('step', run=1, when='2026-12-12T06:30:00Z', words='The lamp was lit early')
        self.send_batch('2026-12-12T12:00:00.000Z', lambda text: text.replace('rang twice', 'sang twice').replace('was lit early', 'was hit early'))
        self.assertEqual([p['what'] for p in powerpage.unsent(self.folder)], ['said', 'step'])
        self.send_batch('2026-12-12T12:00:01.000Z')
        self.assertEqual(powerpage.unsent(self.folder), [])
        self.assertEqual([(m['words'], m['changed']) for m in self.page()['talk']], [('The bell rang twice.', False)], 'what came out wrong is taken for the first words')

    def send_everything(self, day=12):
        for minute in range(60):
            if not self.send_batch(f'2026-12-{day}T12:{minute:02}:00.000Z')[0]:
                return
        self.fail('after sixty batches there is still something to send')

    def on_the_page(self):
        """What the page shows at place 0, without how it travelled."""
        return powerpage._mark(self.documents.at['page/now']['data']['pieces'][0])

    def test_what_stands_on_the_page_is_known_when_it_changed_back_meanwhile(self):
        """Sent and counted; then something else is written; then the build is as it was before. The page must not keep the other."""
        def flip(folder, real=powertest.results):
            answers = real(folder)
            answers['L2'].update(answer='yes', got='The bell rang', why='')
            return answers

        def words(text):
            return lambda: write(f'{self.folder}/list.toml', text)
        answer = mock.patch.object(powertest, 'results', flip)
        self.play()
        self.send_everything()
        for what, change, undo in (('a line', words(self.list_toml.replace('The bell still rings', 'The bell rings twice')), words(self.list_toml)),
                                   ('a list half saved', words(self.list_toml[:200]), words(self.list_toml)), ('an answer', answer.start, answer.stop)):
            for read_it in (True, False):  # the session may also stop before it reads back
                with self.subTest(what=what, read_back=read_it):
                    change()
                    ops, _ = powerpage.batch(self.folder, STAMP)
                    self.documents.write(ops)
                    undo()
                    if read_it:
                        powerpage.sent(self.folder, powerpage.read_documents(self.documents.query(STAMP)))
                    self.assertNotEqual(self.on_the_page(), powerpage._mark(powerpage._pieces(self.folder)[0]), 'nothing else was written: this shows nothing')
                    self.assertEqual([p['n'] for p in powerpage.unsent(self.folder)], [0], 'the page shows something else, and nothing is to be sent')
                    self.assertNotEqual(powerpage.waiting(self.folder), '')
                    self.recover()
                    self.send_everything(13)
                    self.assertEqual(self.on_the_page(), powerpage._mark(powerpage._pieces(self.folder)[0]))

    def recover(self):
        """The way out that `unsent` names when db_write refuses: what stands at `now` is read, and given to `sent`."""
        said = self.command('unsent', 900, 'side-900')[1]
        where = json.loads(next(line for line in said.splitlines() if 'refuses' in line).split('where ')[1].split('}')[0] + '}')
        return self.command('sent', 900, 'side-900', given=self.documents.query(where=where))

    def test_a_session_that_stopped_before_reading_back_blocks_nobody(self):
        for first in (True, False):  # the first time there is no version at all yet
            with self.subTest(first=first):
                self.add('work', part='now', words=f'The lamp {first}')
                self.documents.write(powerpage.batch(self.folder, STAMP)[0])  # and here the session ends
                self.add('work', part='now', words=f'The bell {first}')
                with self.assertRaises(AssertionError):
                    self.documents.write(powerpage.batch(self.folder, '2026-12-12T12:30:00.000Z')[0])
                self.assertEqual(self.recover()[0], 0)
                self.send_everything(13)
                self.assertEqual(powerpage.unsent(self.folder), [])
                self.assertEqual(self.on_the_page(), powerpage._mark(powerpage._pieces(self.folder)[0]))

    def test_an_older_read_back_given_late_is_not_what_the_page_shows(self):
        self.send_everything()
        self.add('work', part='now', words='The lamp')
        self.documents.write(powerpage.batch(self.folder, STAMP)[0])
        late = powerpage.read_documents(self.documents.query(STAMP))
        good = read(f'{self.folder}/list.toml')
        write(f'{self.folder}/list.toml', good.replace('still rings', 'rings twice'))
        powerpage.sent(self.folder, late)
        self.send_everything(13)
        write(f'{self.folder}/list.toml', good)  # as it was in the older one
        powerpage.sent(self.folder, late)
        self.assertEqual([p['n'] for p in powerpage.unsent(self.folder)], [0])
        self.recover()
        self.send_everything(14)
        self.assertEqual(self.on_the_page(), powerpage._mark(powerpage._pieces(self.folder)[0]))

    def test_a_new_page_has_nothing_yet(self):
        self.command('link', 900, 'side-900', 'the page')
        self.add('run', run=1, commit='c' * 40)
        self.add('step', run=1, when='2026-12-12T06:30:00Z', words='The lamp was lit')
        self.send_everything()
        self.assertEqual(powerpage.waiting(self.folder), '')
        self.command('link', 900, 'side-900', 'another page')
        self.documents = Documents()
        self.assertEqual(powerpage.waiting(self.folder), '1 step is not on the page yet')
        self.send_everything()
        self.assertEqual((powerpage.unsent(self.folder), len(self.documents.at)), ([], 2))

    def test_steps_that_never_reached_the_record_are_missed(self):
        whole = self.check(None, f'{FIXTURE}/{FAILED}')
        app, progress = read(f'{whole}/{APP}'), read(f'{whole}/{PROGRESS}')
        check = f'{self.folder}/runs/1/{FAILED}'
        for taken in ('some of it', 'nothing'):
            with self.subTest(taken=taken):
                os.remove(f'{self.folder}/record.jsonl')
                self.documents, left = Documents(), 22
                self.add('run', run=1, commit='c' * 40)
                if taken != 'nothing':
                    write(f'{check}/{APP}', ''.join(app.splitlines(True)[:3]))
                    write(f'{check}/{PROGRESS}', ''.join(progress.splitlines(True)[:2]))
                    left -= powerpage.take(self.folder, 1, check)
                    self.assertLess(left, 22)
                write(f'{check}/{APP}', app)
                write(f'{check}/{PROGRESS}', progress)
                self.send_everything()
                self.assertEqual(powerpage.waiting(self.folder), '', 'the run goes on: its steps still come')
                self.add('run-end', run=1, how='passed', why='', changed='')
                self.send_everything(13)
                self.assertEqual(powerpage.waiting(self.folder), f'{left} steps are not on the page yet')
                said = self.command('unsent', 900, 'side-900')[1]
                self.assertIn(f'take 900 side-900 1 {check}', said)
                self.assertNotIn('the page has everything', said)
                self.assertEqual(self.command('take', 900, 'side-900', 1, check), (0, f'{left} new steps\n'))
                self.send_everything(14)
                self.assertEqual(powerpage.waiting(self.folder), '')

    def test_a_slip_in_the_run_or_the_folder_is_said(self):
        check = self.check(1, f'{FIXTURE}/{FAILED}')
        self.add('run', run=1, commit='c' * 40)
        self.add('run', run=2, commit='c' * 40)
        self.command('take', 900, 'side-900', 1, check)
        before = read(f'{self.folder}/record.jsonl')
        for run, folder, why in ((7, check, 'run 7'), (2, check, 'run 1'), (1, '/nowhere/2026-12-11T215000Z-quick-check', 'not there'), (1, self.home, "not a check's folder")):
            for do in ('take', 'follow'):
                with self.subTest(do=do, why=why), mock.patch.object(powerpage, 'GIVE_UP', -1):
                    code, said = self.command(do, 900, 'side-900', run, folder)
                    self.assertNotEqual(code, 0)
                    self.assertIn(why, said.lower())
                    self.assertEqual(read(f'{self.folder}/record.jsonl'), before)

    def test_what_is_waiting_in_words(self):
        self.assertEqual(powerpage.waiting(self.folder), 'the page does not show the newest yet')
        self.send_batch('2026-12-12T12:00:00.000Z')
        self.assertEqual(powerpage.waiting(self.folder), '')
        self.add('run', run=1, commit='c' * 40)
        self.add('step', run=1, when='2026-12-12T06:30:00Z', words='The lamp was lit')
        self.assertEqual(powerpage.waiting(self.folder), '1 step is not on the page yet')
        self.add('step', run=1, name='list_sort', count=4)
        self.assertEqual(powerpage.waiting(self.folder), '5 steps are not on the page yet')

    def test_the_commands_take_a_session_through_it(self):
        self.assertEqual(self.command('link', 900, 'side-900', 'the page'), (0, ''))
        self.assertEqual(self.command('work', 900, 'side-900', 'now', 'The lamp is wired')[0], 0)
        check = self.check(1, f'{FIXTURE}/{FAILED}')
        self.add('run', run=1, commit='c' * 40)
        self.assertEqual(self.command('take', 900, 'side-900', 1, check), (0, '22 new steps\n'))
        code, said = self.command('unsent', 900, 'side-900')
        self.assertEqual(code, 0)
        self.assertIn('Page: the page', said)
        ops = json.loads(next(line for line in said.splitlines() if line.startswith('[')))
        self.documents.write(ops)
        self.assertEqual(self.command('sent', 900, 'side-900', given='it went well')[0], 2)
        self.assertNotEqual(powerpage.unsent(self.folder), [], '"sent" is said though nothing was read back')
        code, said = self.command('sent', 900, 'side-900', given=self.documents.query(ops[0]['data']['sent']))
        self.assertEqual((code, said.endswith('Nothing is missing.\n')), (0, True), said)
        self.assertIn('Nothing to send', self.command('unsent', 900, 'side-900')[1])
        self.assertEqual(self.command('unsent', 901, 'side-901')[0], 2)


class ScriptWordsTest(Case):
    """The page's script knows some things by powerpage.py's words: when one is said otherwise there, these fail."""

    def documents(self):
        return [{'sent': STAMP, 'pieces': [p for _, p in sorted(powerpage._pieces(self.folder).items())]}]

    def test_only_what_was_skipped_or_failed(self):
        app = [json.dumps({'step': step, 'ok': ok, 'ms': 900, 'title': f'A.Lamp.{step}.{ok}', 'streams': 3}) for step, oks in
               (('list', (True, False)), ('play_check', (True, False)), ('import_wait', (True, False)), ('play_failed', (False,)), ('played', (True,))) for ok in oks]
        progress = ['quick check started', 'A Lamp: video list 1.0 s start 2.9 s', 'A Lamp: no video list 1.0 s start None s', 'A Lamp: failed list 1.0 s',
                    'ended: pass, exit 0: Pass: 0 fails in 2 titles.', 'ended: FAIL, exit 1: Fail: 1 of 1 title failed (A Lamp)', 'ended: cancelled, exit 2: Stopped by hand',
                    'The everyday Codename: Kaiju was started again (docker)', 'The everyday Codename: Kaiju could not be started again (docker: no)']
        check = f'{self.home}/alone/{NIGHT}'
        write(f'{check}/{APP}', ''.join(f'2026-12-12T06:00:{i:02}.000Z [KAIJU-STEP] {body}\n' for i, body in enumerate(app)))
        write(f'{check}/{PROGRESS}', ''.join(f'06:01:{i:02} [0/1] {text}\n' for i, text in enumerate(progress)))
        self.add('run', run=1, commit='c' * 40)
        powerpage.take(self.folder, 1, check)
        steps = [s['words'] for s in self.page()['runs'][0]['steps']]
        self.assertEqual(len(steps), len(app) + len(progress), 'a step is only counted: this shows nothing of it')
        few = [s for s in steps if any(sign in s for sign in ('Skipped', 'not ready', 'Could not play', 'list failed', 'no video', 'Fail:', 'Stopped', 'could not be started again'))]
        self.assertEqual(len(few), 9)
        page = html.shown(self.documents(), press='few')['testing-in']
        self.assertEqual([next(s for s in steps if row.endswith(s)) for row in html.words(page, cls='step')], few)
        self.assertEqual(len(html.words(page, cls='bad')), 9)
        self.assertEqual(sorted(w[w.index('M') + 1:] for w in html.words(html.shown(self.documents())['testing-in'], cls='good')),
                         ['A Lamp: the video came 2.9 s after the press', 'Playing: A.Lamp.played.True'])

    def test_each_part_of_the_list_that_is_missing_stands_where_it_belongs(self):
        whole = self.list_toml
        for take_out, put, part, strip in (
                ('see = "The bell still rings"', 'see = ""', 'list', 'parts missing'), ('["Only the first lamp was timed"]', '[]', 'list', 'parts missing'), ('"none"', '""', 'list', '3 lines'),
                ('covers = ["L1", "L2", "L3"]', 'covers = ["L1", "L2"]', 'tests', '3 lines'), ('see = "The log says that the bell rang"', 'see = ""', 'tests', '3 lines')):
            with self.subTest(put_out=take_out):
                self.assertIn(take_out, whole)
                write(f'{self.folder}/list.toml', whole.replace(take_out, put))
                missing = self.page()['missing']
                self.assertEqual(len(missing), 1)
                page = html.shown(self.documents())
                for where in ('list', 'tests'):
                    self.assertEqual(any(missing[0] in w for w in html.words(page[f'{where}-in'], cls='miss')), where == part, where)
                self.assertIn(strip, page['track'][0]['words'])

    def test_every_step_a_check_names_has_words_of_its_own(self):
        """brainrun.py writes progress.log and owns its steps: one that is new or named anew there would only be counted."""
        for step in brainrun.PROGRESS_STEPS:
            with self.subTest(step=step):  # some stand alone, the others are always written with a title
                lines = (f'{brainrun.STEP}{step}', f'{brainrun.STEP}{step}: The Quiet Lamp')
                self.assertTrue(any(rx.match(line) for rx, _, _ in powerpage.PROGRESS_WORDS for line in lines))
        for text in (brainrun.STARTED, brainrun.ENDED, brainrun.TITLES):
            self.assertTrue(any(text.strip() in rx.pattern for rx, _, _ in powerpage.PROGRESS_WORDS), text)

    def test_every_app_step_is_shown_or_described_in_about(self):
        """stepTiming.ts owns the app's step names: each one is either shown in words or described in powerpage.ABOUT."""
        step_timing = os.path.join(powerpage.HERE, '..', '..', 'src', 'utils', 'stepTiming.ts')
        block = re.search(r'export const STEP_NAMES = \[(.*?)\] as const;', read(step_timing), re.S)
        self.assertIsNotNone(block)
        names = re.findall(r"'(\w+)'", block[1])
        self.assertIn('gate_send', names)
        self.assertIn('gate_open', names)
        for name in names:
            with self.subTest(step=name):
                shown = powerpage._app_words({'step': name, 'ok': True, 'ms': 100, 'title': 'A.Film', 'streams': 2, 'way': 'id:imdb'})
                about = powerpage.ABOUT.get(name, '')
                self.assertTrue(shown or about, f'{name} has no words in _app_words or ABOUT')
        self.assertTrue(powerpage.ABOUT['gate_send'])
        self.assertTrue(powerpage.ABOUT['gate_open'])


class ListTest(Case):
    def test_a_list_of_the_wrong_shape_is_one_that_cannot_be_read(self):
        head = 'ticket = 900\n'
        for text in ('line = "x"', 'test = ["x"]', '[[line]]\nid = "L1"\nfooled = "one reason"', '[[test]]\nid = "T1"\nproof = ["x"]', '[[test]]\nid = "T1"\ncovers = "L1"', 'open = "one"'):
            with self.subTest(text=text):
                self.lists(head + text)
                page = self.page()
                self.assertEqual((len(page['lines']), "can't be read" in page['wrong']), (3, True))

    def test_after_a_change_of_the_owners_the_page_does_not_wait_for_their_yes(self):
        self.add('asked', kind='yes', answer='change', parts={})
        self.add('owner-change', words='Every lamp, not only the first', lines=['L3'])
        page = self.page()
        self.assertEqual([c['words'] for c in page['yes']['changes']], ['Every lamp, not only the first'])
        self.assertEqual((page['built'], page['waits']), ([], []))
        self.add('list-changed', list=tomllib.loads(self.list_toml))  # what they asked for is in: now it is their turn again
        self.assertEqual(self.page()['waits'], ['Your yes to the list and its tests'])

    def lists(self, text):
        write(f'{self.folder}/list.toml', text)

    def test_an_empty_part_is_missing(self):
        self.assertEqual(self.page()['missing'], [])
        head, tests = self.list_toml.split('[[test]]')
        self.lists(head)
        self.assertEqual(self.page()['missing'], ['the tests'])
        self.lists(f'{head}[[test]]\nid = "T1"\ncovers = []\nwords = ""\nproof = []\n')
        self.assertEqual(self.page()['missing'], ['the tests'])
        self.lists(f'{head}[[test]]\n{tests}'.replace('covers = ["L1", "L2", "L3"]', 'covers = ["L1", "L2"]').replace('["Only the first lamp was timed"]', '[]').replace('"none"', '""'))
        self.assertEqual(self.page()['missing'], ['how line 3 could look true and still be broken', 'a test for line 3', 'what has to be downloaded'])

    def test_without_a_list_the_page_says_so_and_names_the_ticket(self):
        shutil.rmtree(self.folder)
        os.makedirs(self.folder)
        page = self.page()
        self.assertEqual((page['ticket'], page['lines'], page['wrong']), (900, [], 'The list is not there yet'))
        self.assertEqual(page['missing'], ['what you should see when it works', 'the tests', 'what has to be downloaded'])

    def test_a_list_that_cannot_be_read_stands_as_it_was_last(self):
        self.lists('ticket = ')
        page = self.page()
        self.assertEqual(len(page['lines']), 3)
        self.assertIn("can't be read", page['wrong'])
        self.assertEqual({x['answer'] for x in page['lines']}, {'not checked'})

    def test_a_line_taken_out_is_still_said(self):
        head, rest = self.list_toml.split('[[line]]\nid = "L3"')
        self.lists(f"{head}[[test]]{rest.split('[[test]]')[1]}".replace(', "L3"', ''))
        self.assertEqual(self.page()['gone'], [{'id': 'L3', 'see': 'The lamp lights within five seconds'}])

    def test_the_yes_is_what_power_test_says_of_it(self):
        self.assertEqual(self.page()['yes']['state'], 'missing')
        self.assertEqual(self.page()['waits'], ['Your yes to the list and its tests'])
        self.add('yes', parts=[])  # in the build's own file only: no click of the owner's is kept for it
        self.assertEqual(self.page()['yes']['state'], 'missing')
        with mock.patch.object(powertest, 'missing', lambda *a, **k: [('tests', 'words')]):
            self.assertEqual((self.page()['yes']['state'], self.page()['waits']), ('given', []))
        for code, state in (('yes-changed', 'changed'), ('yes', 'missing'), ('cannot-tell', 'cannot tell'), ('part', 'changed'), ('list', 'cannot tell'), ('list-ticket', 'cannot tell')):
            with self.subTest(code=code), mock.patch.object(powertest, 'missing', lambda *a, **k: [(code, 'words')]):  # noqa: B023
                self.assertEqual(self.page()['yes']['state'], state)

    def test_just_a_bug_needs_no_yes_unless_a_reviewer_says_it_is_none(self):
        self.lists(self.list_toml.replace('kind = "change"', 'kind = "bug"').replace('why_bug = ""', 'why_bug = "The lamp stays dark"'))
        self.assertEqual(self.page()['yes']['state'], 'not needed')
        with mock.patch.object(powertest, 'missing', lambda *a, **k: [('yes', 'words')]):
            self.assertEqual(self.page()['yes']['state'], 'missing')

    def test_a_list_changed_by_hand_twice_shows_what_was_sent_in_between(self):
        words = 'The lamp lights within five seconds'
        for now in ('The lamp lights within nine seconds', 'The lamp lights at once'):
            self.lists(self.list_toml.replace(words, now))
            with contextlib.redirect_stdout(io.StringIO()):
                powerpage.main(['unsent', '900', 'side-900'])
        self.assertEqual(self.page()['lines'][2]['was'], [words, 'The lamp lights within nine seconds'])

    def test_answers_that_cannot_be_worked_out_are_no_yes(self):
        self.play()
        with mock.patch.object(powertest, 'results', side_effect=OSError):
            self.assertEqual({x['answer'] for x in self.page()['lines']}, {'not checked'})

    def test_a_run_nobody_ended_was_cut_off_once_the_next_began(self):
        self.add('run', run=1, commit='c' * 40)
        self.assertEqual((self.page()['runs'][0]['how'], self.page()['stage']), ('', 'Run 1 of the test is under way'))
        self.add('run', run=2, commit='c' * 40)
        self.assertEqual([r['how'] for r in self.page()['runs']], ['cut off', ''])


if __name__ == '__main__':
    unittest.main()
