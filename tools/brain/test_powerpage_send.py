"""powerpage.py's own tests (#884), beside the Tester's test_powerpage.py, whose made-up build they use: the search for keys and
addresses word by word, a check followed while it runs, the batches a session sends, and a list that is empty or half filled in."""
import contextlib
import io
import json
import os
import shutil
import unittest
from unittest import mock

import cleansearch
import powerpage
import powertest
import test_powerpage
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
        self.assertEqual(sorted((s['when'][:19], powerpage._bare(s['words'])) for s in run['steps']), sorted((s['when'][:19], powerpage._bare(s['words'])) for s in shown))
        self.assertEqual(run['counted'], counted)
        self.assertEqual(sum(int(w.split()[0]) for w in said if 'new steps' in w), len(shown) + sum(counted.values()), 'it did not say everything there is to send')
        self.assertIn('the check has ended', said[-1])

    def test_it_stops_when_nothing_comes(self):
        clock, said = [0.0], []
        self.assertFalse(powerpage.follow(self.folder, 1, runs=self.folders, log=self.fail, now=lambda: clock[0],
                                          sleep=lambda s: clock.__setitem__(0, clock[0] + 60), say=said.append))
        self.assertIn('no check began', said[-1])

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

    def query(self, sent):
        found = [json.dumps(d, ensure_ascii=False) for d in self.at.values() if d['data']['sent'] == sent]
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


class ListTest(Case):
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
        self.add('yes', parts={})
        self.assertEqual((self.page()['yes']['state'], self.page()['waits']), ('given', []))
        for code, state in (('yes-changed', 'changed'), ('yes', 'missing'), ('cannot-tell', 'cannot tell')):
            with self.subTest(code=code), mock.patch.object(powertest, 'missing', lambda *a, **k: [(code, 'words')]):  # noqa: B023
                self.assertEqual(self.page()['yes']['state'], state)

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
