"""headstart_judge.py: the split of a recorded Head start's titles, the judging of the rules, and the report (#1035).

    python3 -I -m unittest discover -s tools/brain -p 'test_headstart_judge.py'
"""
import collections
import json
import os
import random
import shutil
import tempfile
import unittest
import unittest.mock

import headstart_judge as hj

hj.SWAPS = 1000  # enough for these gains, and ten times quicker


def results(gains, n=48, lower=(), half=hj.JUDGE, **extra):
    """Every rule's line for `n` titles whose times go from 2 s up, the slowest quarter far slower. `gains`: per rule, the
    ms it is sooner on the faster three quarters and on the slowest one."""
    rng = random.Random(7)
    out = []
    for i in range(n):
        slowest = i >= n * 3 // 4
        ms = (12000 if slowest else 2000) + rng.randrange(2000)
        for rule in hj.RULES:
            fast, slow = gains.get(rule, (0, 0))
            t = ms - (slow if slowest else fast) + rng.randrange(-40, 40)
            out.append({'id': f'tt{i}', 'kind': 'popular-film' if i % 2 else 'anime', 'type': 'movie', 'half': half, 'rule': rule, 'first_healthy_ms': t,
                        'handed_over_ms': t + 100, 'tried': 3, 'unknown_wanted': 0, 'unknown_maybes': 0, 'other_source_used': 0,
                        'pick': {'id': 'A/1', 'title': 'x', 'indexer': 'A', 'resolution': '1080p', 'resolution_rank': 3 if (rule, i) in lower else 2}, **extra})
    return out


class JudgeTest(unittest.TestCase):
    def test_a_rule_faster_on_both_wins(self):
        said = hj.judge(results({'seat+clues': (900, 4000)}))
        self.assertEqual(said['winner'], 'seat+clues')
        self.assertEqual(len(said['titles']), 48)
        self.assertFalse(said['rules']['seat']['wins'])

    def test_rules_like_todays_do_not_win(self):
        self.assertIsNone(hj.judge(results({}))['winner'])

    def test_a_gain_on_one_of_the_two_only_does_not_win(self):
        for gains in ((900, 0), (0, 4000), (900, -4000)):
            with self.subTest(gains=gains):
                said = hj.judge(results({'seat': gains}))
                self.assertIsNone(said['winner'])

    def test_one_title_far_faster_is_chance(self):
        lines = results({})
        next(r for r in lines if r['id'] == 'tt47' and r['rule'] == 'seat')['first_healthy_ms'] = 100
        said = hj.judge(lines)['rules']['seat']['today']
        self.assertGreater(said['gain']['slow'], 500)
        self.assertGreater(said['chance']['slow'], hj.CHANCE)

    def test_of_two_alike_the_simpler_wins(self):
        said = hj.judge(results({'seat': (900, 4000), 'seat+record': (900, 4000), 'seat+record+clues': (900, 4000)}))
        self.assertEqual(said['winner'], 'seat')
        self.assertTrue(said['rules']['seat+record']['wins'])

    def test_a_less_simple_rule_that_beats_the_winner_takes_its_place(self):
        self.assertEqual(hj.judge(results({'seat': (500, 2000), 'seat+record': (500, 2000), 'seat+clues': (1500, 6000)}))['winner'], 'seat+clues')

    def test_a_lower_resolution_on_one_title_puts_a_rule_out(self):
        said = hj.judge(results({'seat': (900, 4000)}, lower={('seat', 5)}))
        self.assertIsNone(said['winner'])
        self.assertEqual(said['rules']['seat']['lower'], ['tt5'])

    def test_the_setting_up_half_is_never_judged(self):
        said = hj.judge(results({'seat': (900, 4000)}, half=hj.SETUP))
        self.assertEqual((said['winner'], said['titles']), (None, []))

    def test_a_title_without_a_clock_under_one_rule_is_left_out(self):
        lines = results({})
        next(r for r in lines if r['id'] == 'tt3' and r['rule'] == 'seat').update(first_healthy_ms=None, handed_over_ms=None, pick=None)
        said = hj.judge(lines)
        self.assertEqual((len(said['titles']), said['left_out']), (47, {'not_recorded': 0, 'no_healthy': 1}))

    def test_a_title_where_a_rule_wanted_a_copy_not_recorded_is_not_judged(self):
        lines = results({})
        for title, rule, count in (('tt3', 'seat', 'unknown_wanted'), ('tt4', hj.TODAY, 'unknown_maybes')):
            next(r for r in lines if r['id'] == title and r['rule'] == rule)[count] = 1
        next(r for r in lines if r['id'] == 'tt4' and r['rule'] == 'seat').update(first_healthy_ms=None, handed_over_ms=None, pick=None)
        said = hj.judge(lines)
        self.assertEqual((len(said['titles']), said['left_out']), (46, {'not_recorded': 2, 'no_healthy': 0}))
        self.assertNotIn('tt3', said['titles'])
        self.assertNotIn('tt4', said['titles'])
        self.assertEqual((len(hj.judge(lines, every=True)['titles']), hj.judge(lines, every=True)['left_out']['no_healthy']), (47, 1))

    def test_only_the_fairly_judged_titles_decide(self):
        lines = results({'seat': (900, 4000)})
        for r in lines:
            if r['rule'] == 'seat' and int(r['id'][2:]) % 2:  # its gain is on these alone
                r['unknown_maybes'] = 1
            elif r['rule'] == 'seat':
                r['first_healthy_ms'] = next(x for x in lines if x['id'] == r['id'] and x['rule'] == hj.TODAY)['first_healthy_ms']
        self.assertIsNone(hj.judge(lines)['winner'])

    def test_a_rule_the_replay_and_the_judging_name_differently_is_an_error(self):
        for lines in ([r for r in results({}) if r['rule'] != 'seat'], [{**r, 'rule': r['rule'].replace('seat+record', 'seat+past')} for r in results({})],
                      results({}) + [{**results({}, n=1)[0], 'rule': 'another'}]):
            with self.assertRaisesRegex(RuntimeError, 'rules'):
                hj.judge(lines)

    def test_the_slow_starts_are_the_mean_of_the_slowest_quarter(self):
        self.assertEqual(hj.slow_starts([1, 2, 3, 4, 5, 6, 10, 20]), 15)
        self.assertEqual(hj.typical([1, 2, 30]), 2)


class FolderTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix='kf-headstart-judge-')
        self.addCleanup(shutil.rmtree, self.folder, True)


def titles(**kinds):
    return [{'id': f'{kind}{i}', 'kind': kind} for kind, n in kinds.items() for i in range(n)]


class SplitTest(FolderTest):
    def halves(self, saved, some):
        return {k: collections.Counter(saved['half'][t['id']] for t in some if t['kind'] == k) for k in {t['kind'] for t in some}}

    def test_half_of_each_kind_the_odd_ones_in_turn(self):
        some = titles(a=20, b=15, c=15, d=5)
        saved = hj.split(some, self.folder, seed=1)
        halves = self.halves(saved, some)
        self.assertEqual(halves['a'], {hj.SETUP: 10, hj.JUDGE: 10})
        self.assertEqual((halves['b'][hj.SETUP], halves['c'][hj.SETUP], halves['d'][hj.SETUP]), (8, 7, 3))

    def test_it_is_random_and_saved_once(self):
        some = titles(a=20)
        first = hj.split(some, self.folder, seed=1)['half']
        self.assertEqual(hj.split(list(reversed(some)), self.folder, seed=2)['half'], first)
        self.assertEqual(hj.split(some, self.folder)['seed'], 1)
        other = tempfile.mkdtemp(dir=self.folder)
        self.assertNotEqual(hj.split(some, other, seed=2)['half'], first)

    def test_titles_recorded_later_join_and_none_moves(self):
        some = titles(a=5, b=4)
        first = dict(hj.split(some, self.folder, seed=1)['half'])
        more = titles(a=20, b=15)
        saved = hj.split(more, self.folder)
        self.assertEqual({i: saved['half'][i] for i in first}, first)
        for half in self.halves(saved, more).values():
            self.assertLessEqual(abs(half[hj.SETUP] - half[hj.JUDGE]), 1)
        self.assertEqual(saved['added_after_report'], [])


def line(i, kind='popular-film', healthy=True):
    """A recorded title: the first answerer's three copies are bad, the fourth try or the kept seat finds B's good one."""
    copies, listed = {}, []
    for n, (indexer, good) in enumerate([('altHUB', False), ('altHUB', False), ('altHUB', False), ('NZBGeek', healthy)], 1):
        cid = f'{indexer}/{n}'
        release = f'Film.{i}.2026.1080p.WEB-DL-G{n}'
        listed.append({'nzbUrl': cid, 'title': release, 'indexerName': indexer, 'size': 10 ** 10 // 2 ** n, 'flow': 'sure',
                       'sources': [{'nzbUrl': cid, 'title': release, 'indexerName': indexer}]})
        copies[cid] = {'indexer': indexer, 'title': release, 'clues': {'age_days': 100 * n, 'group': f'G{n}', 'files': 50, 'size': 10 ** 10 // 2 ** n, 'also_on': []},
                       'grab': {'ms': 500 + i, 'ok': True}, 'check': {'ms': 1000 + i, 'verdict': 'healthy' if good else 'blocked'}}
    return {'v': 1, 'id': f'tt{i}', 'type': 'movie', 'label': f'Film {i}', 'kind': kind, 'indexers': ['altHUB', 'NZBGeek'], 'first_answerer': 'altHUB', 'download_ms': {},
            'in_flight': 3, 'length': None, 'lists': [{'what': 'list', 'at': 0, 'candidates': listed}], 'copies': copies}


class ReportTest(FolderTest):
    def record(self, lines, others=(), tail='', of=None):
        """A recording with these lines. `others`: titles.json's titles beside theirs; `of`: how many titles there are to be."""
        with open(os.path.join(self.folder, 'recording.jsonl'), 'w', encoding='utf-8') as f:
            f.write(''.join(json.dumps(x) + '\n' for x in lines) + tail)
        with open(os.path.join(self.folder, 'titles.json'), 'w', encoding='utf-8') as f:
            json.dump({'v': 1, 'kinds': {'popular-film': (len(lines) if of is None else of)}, 'depths': {},
                       'titles': [{'id': x['id'], 'label': x['label'], 'state': 'done'} for x in lines] + list(others)}, f)

    def test_the_report_of_a_recording_names_the_winner_first(self):
        self.record([line(i) for i in range(24)] + [line(99, 'daily', healthy=False)], tail='{"id": "tt100", "cut',
                    others=[{'id': 'tt7x', 'label': 'Gone Film', 'state': 'swapped', 'why': 'only altHUB has a sure copy'}])
        text = hj.report(self.folder)
        answer = text.split('\n')[2]
        self.assertTrue(answer.startswith('**Saved seat wins.** On 12 titles'), answer)
        self.assertRegex(answer, r'came 1\.5\d s sooner on a typical start and 1\.5\d s sooner on the slow ones')
        for part in ('It also hands a copy over to be played sooner', '25 titles recorded', 'No healthy copy among the recorded ones: 1 (tt99)',
                     'Swapped for another of their kind: 1.', 'only altHUB has a sure copy: 1 (Gone Film)',
                     '| popular film | 12 |', '| altHUB |', '| NZBGeek |', 'The replay is an estimate', 'Only big differences show'):
            self.assertIn(part, text)
        self.assertNotIn('came after a report', text)
        self.assertNotIn('end of the list', text)
        self.assertNotIn('unfinished', text)
        self.assertNotIn('A guide', text)  # no title was left out for a copy not recorded
        self.assertEqual(hj.report(self.folder), text, 'the same recording, the same report')
        self.record([line(i) for i in range(26)] + [line(99, 'daily', healthy=False)])
        with open(os.path.join(self.folder, 'split.json'), encoding='utf-8') as f:
            saved = json.load(f)
        with open(os.path.join(self.folder, 'split.json'), 'w', encoding='utf-8') as f:
            json.dump({**saved, 'reported': '2026-12-19T02:14:05+00:00'}, f)
        self.assertIn('**2 titles came after a report had already been made from this split** (Dec 18, 8:14 PM US Central)', hj.report(self.folder))

    def test_an_unfinished_recording_says_so_first_and_names_no_winner(self):
        self.record([line(i) for i in range(24)], of=100)
        text = hj.report(self.folder)
        self.assertTrue(text.split('\n')[2].startswith('**This recording is unfinished: 24 of 100 titles.**'), text[:300])
        self.assertIn("| Today's | 3.0", text)  # the numbers are there
        self.assertIn('The rules are timed on 12 of the 12 titles of the judging half', text)
        self.assertNotRegex(text, r"(?i)\bwins?\b|\bwon\b|\bwinner\b|beats|the two disagree")

    def test_the_titles_put_at_the_end_of_the_list_are_counted_apart(self):
        done = line(1)
        self.record([done, line(2)], of=4, others=[
            {'id': 'tt7', 'label': 'Twice Film', 'state': 'swapped', 'put_last': 'NZBGeek: HTTP 500', 'why': 'refused 3 times, twice over: NZBGeek: HTTP 500'},
            {'id': 'tt8', 'label': 'Lone Film', 'state': 'swapped', 'put_last': 'NZBGeek: HTTP 500', 'why': 'only altHUB has a sure copy'},
            {'id': 'tt9', 'label': 'Later Film', 'state': 'waiting', 'put_last': 'NZBGeek: HTTP 502'},
            {'id': 'tt10', 'label': 'Gone Film', 'state': 'swapped', 'why': 'only altHUB has a sure copy'}])
        with open(os.path.join(self.folder, 'titles.json'), encoding='utf-8') as f:
            place = json.load(f)
        place['titles'][0]['put_last'] = 'NZBGeek: HTTP 500'
        with open(os.path.join(self.folder, 'titles.json'), 'w', encoding='utf-8') as f:
            json.dump(place, f)
        text = hj.report(self.folder)
        for part in ('Put at the end of the list for one more turn, after three refusals: 4. Of those, 1 was recorded after all, 2 were swapped and 1 is still to come.',
                     '- refused 3 times, twice over: NZBGeek: HTTP 500: 1 (Twice Film)', 'Swapped for another of their kind, beside those: 1.', '- only altHUB has a sure copy: 1 (Gone Film)',
                     '- only altHUB has a sure copy: 1 (Lone Film)'):
            self.assertIn(part, text)

    def test_a_report_leaves_no_file_of_the_apps_in_the_checkout(self):
        checkout = tempfile.mkdtemp(dir=self.folder)  # its own, so no other test's files are counted
        for part in ('src', 'tools/brain/headstart'):
            shutil.copytree(os.path.join(hj.REPO, part), os.path.join(checkout, part))
        shutil.copy(os.path.join(hj.REPO, 'package.json'), checkout)
        os.symlink(os.path.join(hj.REPO, 'node_modules'), os.path.join(checkout, 'node_modules'))
        before = sorted(os.listdir(checkout))
        self.record([line(i) for i in range(2)])
        with unittest.mock.patch.object(hj, 'REPO', checkout):
            self.assertIn('2 titles recorded', hj.report(self.folder))
        self.assertEqual(sorted(os.listdir(checkout)), before)

    def test_a_small_recording_says_none_won(self):
        self.record([line(i) for i in range(2)])
        self.assertIn('**None won: the Head start stays as it is.**', hj.report(self.folder))
        self.record([])
        os.remove(os.path.join(self.folder, 'split.json'))
        self.assertIn('**Nothing to judge yet:**', hj.report(self.folder))

    def test_a_broken_line_inside_the_recording_is_no_title_to_drop_in_silence(self):
        self.record([line(1)], tail='{"id": "tt2", "cut\n' + json.dumps(line(3)) + '\n')
        with self.assertRaisesRegex(ValueError, 'line 2'):
            hj.read_recording(self.folder)

    def write_up(self, lines):
        saved = {'seed': 1, 'reported': None, 'added_after_report': [], 'half': {}}
        n = len({r['id'] for r in lines})
        return hj.write_up('demo', lines, {'titles': 0, 'copies': 0, 'try_ms': 0, 'ms': {}}, saved, {'kinds': {'popular-film': n}, 'titles': []})

    def test_a_winner_that_hands_no_copy_over_sooner_is_a_warning(self):
        lines = results({'seat': (900, 4000)})
        for r in lines:
            r['handed_over_ms'] = 20000
        self.assertIn('**Warning: it does not hand a copy over to be played sooner.**', self.write_up(lines))

    def test_a_rule_out_for_its_resolution_is_named(self):
        text = self.write_up(results({'seat': (900, 4000)}, lower={('seat', 5)}))
        self.assertIn('out because a title got a lower resolution than today: Saved seat.', text)

    def test_the_verdict_is_on_the_fairly_judged_titles_and_every_title_is_a_guide(self):
        lines = results({'seat': (900, 4000)})
        for r in lines:
            if r['rule'] == 'seat' and int(r['id'][2:]) % 2:
                r['unknown_wanted'] = 1
            if r['rule'] == 'seat+clues' and int(r['id'][2:]) % 4 == 1:
                r['unknown_maybes'] = 1
            if r['rule'] == hj.TODAY and r['id'] == 'tt4':
                r['other_source_used'] = 1
            if r['id'] == 'tt6':
                r.update(first_healthy_ms=None, handed_over_ms=None, pick=None)
        text = self.write_up(lines)
        self.assertIn('| Saved seat | 24 of 48 | 0 of 48 | 0 of 48 |', text)
        self.assertIn("| Saved seat and the copy's clues | 0 of 48 | 12 of 48 | 0 of 48 |", text)
        self.assertIn("| Today's | 0 of 48 | 0 of 48 | 1 of 48 |", text)
        self.assertTrue(text.split('\n')[2].startswith('**Saved seat wins.** On 23 titles'), text[:200])
        near_the_top = '\n'.join(text.split('\n')[:6])
        self.assertIn('Judged on 23 of the 48 titles of the judging half, the half that set no rule up. Left out: 24 titles where a rule wanted a copy that was '
                      'not recorded', near_the_top)
        self.assertIn('and 1 title without a healthy copy under every rule.', near_the_top)
        self.assertIn('**A guide, no verdict:** over all 47 titles with a healthy copy under every rule, those left out above too, Saved seat comes out best.', text)
        self.assertNotIn('The two disagree', text)

    def test_a_guide_that_says_otherwise_is_said_plainly(self):
        lines = results({'seat': (900, 4000)})
        for r in lines:
            if r['rule'] == 'seat' and int(r['id'][2:]) >= 2:
                r['unknown_maybes'] = 1
        text = self.write_up(lines)
        self.assertIn('**None won: the Head start stays as it is.**', text.split('\n')[2])
        self.assertIn('those left out above too, Saved seat comes out best.', text)
        self.assertIn('**The two disagree.** The verdict above stands', text)

    def test_no_title_judged_fairly_is_no_verdict(self):
        lines = results({'seat': (900, 4000)}, unknown_maybes=1)
        text = self.write_up(lines)
        self.assertIn('**Nothing to judge yet:**', text.split('\n')[2])
        self.assertIn('**A guide, no verdict:** over all 48 titles', text)


if __name__ == '__main__':
    unittest.main()
