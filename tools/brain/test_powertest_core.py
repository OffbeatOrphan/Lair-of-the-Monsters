"""powertest.py, the core of Power Test (#885), beyond the Tester's cases in test_powertest.py, in the same stand-in world: what its
list, record and commands do with what a person or an agent gets wrong, and the question powergate.py asks it.

    python3 -I -m unittest discover -s tools/brain -p 'test_powertest_core.py'
"""
import concurrent.futures
import copy
import json
import os
import subprocess
import sys

import powertest
import test_powertest
from test_cleansearch import stand_in_home
from test_powertest import LIST, START, World, list_text

setUpModule = test_powertest.setUpModule


class Core(World):
    def command(self, *argv, agent=None, cwd=None):
        """(exit code, stdout + stderr) of powertest.py as an agent types it."""
        done = subprocess.run([sys.executable, '-I', f'{self.brain}/powertest.py', *argv], cwd=cwd or self.wt, env={**self.env, **({'KF_AGENT': agent} if agent else {})},
                              capture_output=True, text=True, timeout=60)
        return done.returncode, done.stdout + done.stderr

    def gate(self, **asked):
        code, said = self.command('gate', json.dumps(asked), cwd=self.notes)
        self.assertEqual((code, said.count('\n')), (0, 1), said)
        return json.loads(said)


class TheQuestion(Core):
    def test_what_the_tools_are_answered(self):
        start = {'stage': 'start', 'job': 'build', 'ticket': 900, 'branch': 'lamp-900', 'repairs': ''}
        refused = self.gate(**start)
        self.assertEqual((refused['code'], refused['mark']), (1, ''))
        self.assertIn('no list', refused['words'])
        self.everything()
        self.assertEqual(self.gate(**start), {'code': 0, 'words': '', 'mark': ''})
        self.assertEqual(self.gate(stage='pr', pr=12, sha=self.head())['code'], 0)
        self.assertEqual(self.gate(stage='pr', pr=12, sha='')['code'], 0)
        self.assertEqual(self.gate(stage='pr', pr=12, sha=self.git('rev-parse', 'HEAD~1'))['code'], 1)
        for asked in {'stage': 'pr', 'pr': 99, 'sha': ''}, {'stage': 'lunch'}:
            self.assertEqual(self.gate(**asked)['code'], 2, asked)

    def test_a_change_that_may_go_in_says_what_the_page_lacks(self):
        self.everything()
        asked = {'stage': 'pr', 'pr': 12, 'sha': self.head()}
        got = self.gate(**asked)  # no key to search the page for, so nothing is said of it but that
        self.assertEqual((got['code'], got['words'].split(':')[0]), (0, "can't tell whether the page has everything"))
        stand_in_home(self.home)
        self.assertEqual(self.gate(**asked), {'code': 0, 'words': 'the page does not show the newest yet', 'mark': ''})
        self.add('step', run=1, words='The lamp was lit', when=powertest.powerswitch.stamp(START))
        self.assertEqual(self.gate(**asked), {'code': 0, 'words': '1 step is not on the page yet', 'mark': ''})
        self.assertIn('; 1 step is not on the page yet', self.is_ready())

    def test_a_change_opened_while_it_was_off_is_marked(self):
        self.switch((START, False), (START + 3600, True))
        self.clock(START + 7200)
        self.side_pr(21, {'tools/a.py': 'x\n'}, at=START + 60)
        self.side_pr(22, {'docs/b.md': 'x\n'}, at=START + 60)
        self.assertEqual(self.gate(stage='pr', pr=21, sha=''), {'code': 0, 'words': '', 'mark': 'without Power Test'})
        self.assertEqual(self.gate(stage='pr', pr=22, sha=''), {'code': 0, 'words': '', 'mark': ''})


class TheList(Core):
    def test_a_list_written_wrong_is_named_never_let_through_and_never_a_crash(self):
        def broken(change):
            said = copy.deepcopy(LIST)
            change(said)
            return said
        for what, said in (('text for a number', broken(lambda x: x.update(ticket='900'))), ('a line that is no line', 'ticket = 900\nbranch = "lamp-900"\nkind = "change"\nline = ["L1"]\n'),
                           ('two lines of one name', broken(lambda x: x['line'][1].update(id='L1'))), ('a test for no line', broken(lambda x: x['test'][0].update(covers=['L9']))),
                           ('proof for no line', broken(lambda x: x['test'][0]['proof'][0].update(line='L9'))), ('an unknown word in a proof', broken(lambda x: x['test'][0]['proof'][0].update(how='x'))),
                           ('another kind', broken(lambda x: x.update(kind='small'))), ('nowhere', broken(lambda x: x['test'][0].update(where='here'))),
                           ('yes for text', broken(lambda x: x.update(downloads=True)))):
            with self.subTest(what):
                self.write_list(said)
                for stage in 'start', 'ask-yes':
                    got = self.missing(stage)
                    self.assertTrue(set(got) & {'part', 'list-ticket'} and 'cannot-tell' not in got, got)

    def test_two_lines_of_one_name(self):
        self.list['line'].append({**self.list['line'][0]})
        self.write_list()
        self.assertRegex(self.missing('start')['part'], 'line has no id of its own .L1')

    def test_a_specs_list_holds_for_the_tickets_it_names(self):
        self.list['also'] = [901]
        self.write_list()
        self.clicked()
        self.make_tests()
        self.assertEqual(self.pt('missing', 'start', 901, 'lamp-901', job='build'), [])
        self.assertIn('list', dict(self.pt('missing', 'start', 902, 'lamp-901', job='build')))

    def test_something_unsolved_after_the_yes_asks_for_a_new_one(self):
        self.write_list()
        self.make_tests()
        self.clicked()
        self.list['open'] = ['The lamp may get warm']
        self.write_list()
        self.assertEqual(set(self.missing('start')), {'yes-changed'})
        _, (window,) = self.ask_yes()
        self.assertIn('The lamp may get warm', window['text'])
        self.assertNotIn('The lamp lights', window['text'])
        self.assertEqual(self.missing('start'), {})
        self.assertEqual(self.ask_yes()[0]['answer'], 'not asked')  # nothing is left to ask

    def test_the_owners_change_after_a_yes_takes_it_back(self):
        self.write_list()
        self.make_tests()
        self.clicked()
        self.list['line'][0]['see'] = 'The lamp glows'
        self.write_list()
        self.ask_yes('change', words='No, leave it as it was', lines='1')
        self.list['line'][0]['see'] = 'The lamp lights'
        self.write_list()
        self.assertTrue({'round', 'yes'} <= set(self.missing('start')))


class TheRecord(Core):
    def test_no_two_events_get_one_number(self):
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda n: powertest.add(self.folder, 'said', who='Lead', words=f'word {n}'), range(200)))
        self.assertEqual([e['n'] for e in powertest.record(self.folder)], list(range(1, 201)))

    def test_many_agents_at_once(self):
        self.write_list()
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            done = list(pool.map(lambda n: self.command('add', '900', 'said', json.dumps({'who': 'Questioner', 'words': f'word {n}'})), range(16)))
        self.assertEqual({code for code, _ in done}, {0}, done)
        with open(f'{self.folder}/record.jsonl') as f:
            events = [json.loads(line) for line in f]
        self.assertEqual([e['n'] for e in events], list(range(1, 18)))  # the copy of the list, then the sixteen
        self.assertEqual(len({e['words'] for e in events[1:]}), 16)

    def test_what_an_agent_types(self):
        self.assertIn('new 900', self.command('add', '900', 'said', '{"who": "Lead", "words": "x"}')[1])
        code, said = self.command('new', '900')
        self.assertEqual(code, 0, said)
        self.assertNotEqual(self.command('new', '900')[0], 0)  # it never writes over a list
        code, said = self.command('missing', 'start', '900')
        self.assertEqual(code, 1)
        self.assertNotIn('Traceback', said)
        self.assertIn('part: line L1 does not say how it could fool us', said)
        for event, fields in ('yes', {'parts': []}), ('asked', {'answer': 'yes'}), ('owner-let-in', {'line': 'L1'}), ('fail-seen', {'test': 'T1', 'commit': 'HEAD', 'how': 'before', 'saw': ''}), \
                ('tests-made', {'commit': 'nowhere', 'tests': ['T1']}):
            with self.subTest(event):
                self.assertNotEqual(self.command('add', '900', event, json.dumps(fields))[0], 0)
        code, said = self.command('add', '900', 'tests-made', '{"commit": "HEAD", "tests": ["T1"], "job": "build"}', agent='tester-900')
        self.assertEqual((json.loads(said)['commit'], json.loads(said)['job'], json.loads(said)['by']), (self.head(), 'test', 'tester-900'))

    def test_a_broken_record_is_never_nothing_missing(self):
        self.everything()
        with open(f'{self.folder}/record.jsonl', 'a') as f:
            f.write('{"n": 1')
        self.assertEqual(set(self.missing('ready')), {'cannot-tell'})


class WhatCounts(Core):
    def test_a_log_line_proves_only_a_test_that_ran_and_passed(self):
        for line, counts in (('ok 1 - the bad copy is skipped', True), ('the bad copy is skipped: a piece is missing', True), ('not ok 1 - the bad copy is skipped', False),
                             ('✖ the bad copy is skipped (3ms)', False), ('﹣ the bad copy is skipped # SKIP', False), ('test_a (the bad copy is skipped) ... FAIL', False),
                             ('tests/test_a.py::the bad copy is skipped SKIPPED', False)):
            with self.subTest(line):
                self.assertEqual(not powertest.NOT_RUN.search(line.replace('the bad copy is skipped', '')), counts)

    def test_a_half_filled_list_gives_no_yes_and_no_crash(self):
        self.ready_but_for_a_run()
        whole = copy.deepcopy(self.list)
        for what, change in (('no words to find', lambda x: x['test'][0]['proof'][0].update(find=' ')), ('none at all', lambda x: x['test'][0]['proof'][0].pop('find')),
                             ('no proof', lambda x: x['test'][0].pop('proof')), ('no test', lambda x: x.pop('test')), ('a line without words', lambda x: x['line'][0].pop('see'))):
            with self.subTest(what):
                self.list = copy.deepcopy(whole)
                change(self.list)
                self.write_list()
                self.a_run()
                self.assertEqual(self.result('L1')['answer'], 'yes' if what == 'a line without words' else 'not checked')
                self.assertEqual(self.pt('ask_let_in', 900, 'lamp-900', 'L1')['answer'], 'not asked')
                self.pt('say_results', 900, 'lamp-900')

    def test_proof_from_outside_the_run_is_none(self):
        self.ready_but_for_a_run()
        self.a_run(L1=None, ends=False)
        with open(f'{self.folder}/mine.log', 'w') as f:
            f.write('lamp: lit\n')
        for file in '../../mine.log', f'{self.folder}/mine.log', '.', 'gone.log':
            with self.subTest(file):
                self.add('result', run=1, line='L1', answer='yes', wanted='w', got='g', proof={'file': file, 'words': 'lamp: lit'})
                self.add('run-end', run=1, how='passed', why='', changed='')
                self.assertEqual(self.result('L1')['answer'], 'not checked')

    def test_the_testers_own_change_taken_back_is_seen(self):
        """The helper is as main has it again, but the Tester had changed it for this test."""
        self.write_list()
        self.clicked()
        self.commit({'tests/helper.sh': 'look twice\n'}, words='The helper')
        self.make_tests()
        self.failed()
        self.built()
        self.assertNotIn('leans-on', self.missing('ready'))
        self.commit({'tests/helper.sh': 'look\n'})
        self.push()
        self.assertIn('tests/helper.sh', self.missing('ready').get('leans-on', ''))

    def test_a_fail_the_reviewer_does_not_believe(self):
        self.everything()
        self.reviewed(test='T1', answer='no')
        self.assertIn('T1', self.missing('ready').get('fail-seen', ''))
        self.failed('T1', how='taken-out', commit=self.head())
        self.assertEqual(self.missing('ready'), {})

    def test_every_way_the_merge_closes_the_ticket(self):
        self.list['line'][1]['after_merge'] = 'The owner listens the next evening'
        self.ready_but_for_a_run()
        self.a_run(L2='not checked')
        self.let_in()
        self.assertEqual(self.missing('ready'), {})
        for field, text in (('title', 'Light the lamp, fixes #900'), ('body', 'Resolves: owner/den#900'), ('body', 'closes https://github.com/owner/den/issues/900')):
            with self.subTest(text):
                self.hub = self.hub_now()
                old = dict(self.hub['prs']['12'])
                self.hub['prs']['12'][field] = text
                self.save_hub()
                self.assertEqual(set(self.missing('ready')), {'closes'})
                self.hub['prs']['12'] = old
                self.save_hub()
        self.assertEqual(self.missing('ready'), {})


class AReviewsReport(Core):
    def test_whose_review_it_is(self):
        report = f'{self.home}/review-spec.md'
        for what, text, ticket, fine in (('its summary names nothing, its reviewer was started for this ticket', 'No bug.\n', 900, True), ('its reviewer was started for another', 'For #900 too.\n', 901, False),
                                         ('only a finding names this ticket', '# The bell, #901\n\n## Findings\n\nAs in #900.\n', None, False), ('empty', '', None, False),
                                         ('it names the branch', '# lamp-900 at 1234567\n', None, True), ('a longer branch', '# lamp-900-b at 1234567\n', None, False)):
            with self.subTest(what):
                with open(report, 'w') as f:
                    f.write(text)
                self.agent('rev-1', 'review')
                with open(f'{self.notes}/agents/rev-1.json', 'w') as f:
                    json.dump({'name': 'rev-1', 'job': 'review', 'ticket': ticket, 'report': report if ticket else None}, f)
                self.assertEqual('report' not in self.missing('start', job='fix', repairs=report), fine)


class AfterTheMerge(Core):
    def test_the_label_stays_while_another_change_of_the_ticket_waits(self):
        self.list['line'][1]['after_merge'] = 'The owner listens the next evening'
        self.ready_but_for_a_run()
        self.a_run(L2='not checked')
        self.let_in()
        self.goes_in()
        self.git('fetch', '-q', 'origin')
        self.a_run(commit=self.on_main(), L1=None)
        other = f'{self.notes}/builds/900/cord-900'
        os.makedirs(other)
        with open(f'{other}/list.toml', 'w') as f:
            f.write(list_text({**self.list, 'branch': 'cord-900'}))
        got = self.pt('after_merge', 900, 'lamp-900')
        self.assertEqual(got['open'], [])
        self.assertIn('cord-900', got['words'])
        self.assertIn(powertest.LABEL, self.hub_now()['issues']['900']['labels'])
        os.remove(f'{other}/list.toml')
        self.assertIn('may be closed', self.pt('after_merge', 900, 'lamp-900')['words'])
        self.assertNotIn(powertest.LABEL, self.hub_now()['issues']['900']['labels'])


if __name__ == '__main__':
    import unittest
    unittest.main()
