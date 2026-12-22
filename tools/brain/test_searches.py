"""Tests for each title's searches in a check's report (#420, spec #425; closes #418): its distinct sure Sources and the
queries asked, read from a check folder as recorded (fixtures/2026-12-01-title-searches/, cut from Your Name's before
and after runs) and written by a check's ending.
    python3 -I -m unittest discover -s tools/brain -p 'test_searches.py'
"""
import contextlib
import io
import json
import os
import unittest

import brainreport as br
import indexer_standin
import searches
from test_quickcheck import DRAWN, CheckWorld, check_cfg, run_check

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, 'fixtures', '2026-12-01-title-searches')
AFTER = os.path.join(FIXTURES, '2026-12-01T221600Z-after-389-your-name')
BEFORE = os.path.join(FIXTURES, '2026-12-01T133757Z-before-381-your-name')
ONE_PIECE = os.path.join(FIXTURES, '2026-12-01T221216Z-after-389-one-piece')
AMELIE = os.path.join(FIXTURES, '2026-12-01T222223Z-after-389-amelie')


def section(folder):
    return '\n'.join(searches.report_lines(searches.read_check(folder)))


class AfterRunTest(unittest.TestCase):
    """Your Name's after run (#389): every search line was read whole, so the count is exact (#418: 168, not 159)."""

    def test_counts_each_distinct_sure_source_once_across_every_way(self):
        self.assertIn('Sure Sources: 168 (NinjaCentral 104, DrunkenSlug 64); maybe: 18 (NinjaCentral 14, DrunkenSlug 4).',
                      section(AFTER))

    def test_lists_every_query_asked_with_its_pages_answers_and_way_even_one_that_answered_nothing(self):
        # A query that answered 0 has no search line (kaijuSearch.ts): its way's origin is not known, only its name.
        self.assertIn('\n'.join([
            '| Indexer | Query | Pages | Answered | Way |',
            '|---|---|---|---|---|',
            '| DrunkenSlug | imdbid=5311514 | 1 | 57 | id:imdb |',
            '| DrunkenSlug | q=Your Name. 2016 | 1 | 63 | name:main |',
            '| DrunkenSlug | q=Twoje imie. 2016 | 1 | 0 | name "Twoje imie." |',
            '| DrunkenSlug | q=Kimi no Na wa. 2016 | 1 | 5 | name:anilist "Kimi no Na wa." |',
            '| DrunkenSlug | q=Numele tau e ... 2016 | 1 | 0 | name "Numele tau e ..." |',
            '| NinjaCentral | q=Numele tau e ... 2016 | 1 | 0 | name "Numele tau e ..." |',
            '| NinjaCentral | q=Twoje imie. 2016 | 1 | 0 | name "Twoje imie." |',
            '| NinjaCentral | q=Kimi no Na wa. 2016 | 1 | 18 | name:anilist "Kimi no Na wa." |',
            '| NinjaCentral | imdbid=5311514 | 1 | 68 | id:imdb |',
            '| NinjaCentral | q=Your Name. 2016 | 2 | 97 | name:main |']), section(AFTER))


class BeforeRunTest(unittest.TestCase):
    def test_counts_the_search_line_docker_split_from_the_run_s_own_log(self):
        # #419: NinjaCentral's name:main line (122 sure) is missing from the evidence folder's steps.jsonl; the run's
        # logs/kaijuflow-test.log holds it split, and read whole it brings NinjaCentral from 53 to 174
        self.assertIn('Sure Sources: 295 (NinjaCentral 174, DrunkenSlug 121); maybe: 18 (NinjaCentral 14, DrunkenSlug 4).',
                      section(BEFORE))

    def test_shows_the_whole_query_with_its_year(self):
        # a grep cut at the space read `q=Your` in both runs and called them the same search (#420)
        self.assertIn('| NinjaCentral | q=Your Name. 2017 | 2 | 128 | name:main |', section(BEFORE))


class WaysTest(unittest.TestCase):
    def test_an_episode_s_queries_take_the_way_of_their_name_and_numbering(self):
        text = section(ONE_PIECE)
        for row in ('| NinjaCentral | q=One Piece 1179 | 1 | 3 | name:main:absolute |',
                    '| DrunkenSlug | q=One Piece S23E24 | 1 | 8 | name:main:season |',
                    '| DrunkenSlug | q=One Piece S23 | 2 | 200 | name |',  # a season pack: what it found nothing tagged
                    '| NinjaCentral | ep=24&imdbid=0388629&season=23 | 1 | 0 | id:imdb |',
                    '| DrunkenSlug | q=Allarrembaggio 1179 | 1 | 0 | name "Allarrembaggio" |'):
            self.assertIn(row, text)

    def test_a_name_query_matches_its_way_whatever_its_accents_and_apostrophes(self):
        text = section(AMELIE)
        self.assertIn('| DrunkenSlug | q=Amelie 2001 | 1 | 89 | name:main |', text)
        self.assertIn('| NinjaCentral | q=Le Fabuleux Destin dAmelie Poulain 2001 | 1 | 7 | '
                      'name:tmdb-original "Le Fabuleux Destin d\'Amelie Poulain" |', text)


class AnswersWorld(CheckWorld):
    """CheckWorld whose check store keeps each search answer the stand-in logs: two results for every title's IMDb query."""

    def check_answers(self):
        return os.path.join(self.store, 'check') if self.store else None

    def check_visit(self, kind, vid, pause_s, step=None):
        d = os.path.join(self.store, 'check', 'ninjacentral')
        os.makedirs(d, exist_ok=True)
        request = f'extended=1&imdbid={vid}&t=movie'
        key = indexer_standin.cache_key('api', [tuple(p.split('=', 1)) for p in request.split('&')])
        with open(os.path.join(d, key + '.body'), 'w') as f:
            f.write('<rss><channel><item><title>A</title></item><item><title>B</title></item></channel></rss>')
        with open(os.path.join(d, key + '.meta.json'), 'w') as f:
            json.dump({'status': 200, 'content_type': 'text/xml', 'request': 'api ' + request, 'ms': 5}, f)
        return super().check_visit(kind, vid, pause_s, step)


class CheckEndingTest(unittest.TestCase):
    """A check's ending writes each title's sure Sources and queries into raw.json and report.md (brainrun, quickcheck)."""

    def test_the_report_gives_each_title_its_sure_sources_and_queries(self):
        cfg, world = check_cfg(self), AnswersWorld()
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        folder = os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check')
        with open(os.path.join(folder, 'report.md')) as f:
            report = f.read()
        self.assertIn('\n'.join(['## Sources and queries', '', '### First Film', '',
                                 'Sure Sources: 1 (NinjaCentral 1); maybe: 0.', '',
                                 '| Indexer | Query | Pages | Answered | Way |', '|---|---|---|---|---|',
                                 '| NinjaCentral | imdbid=tt0000001 | 1 | 2 | id:imdb |', '', '### Second Film']), report)
        with open(os.path.join(folder, 'raw.json')) as f:
            visit = json.load(f)['visits'][0]
        self.assertEqual(visit['sure_sources'], {'NinjaCentral': {'sure': 1, 'maybe': 0}})
        self.assertEqual(visit['queries'], [{'indexer': 'NinjaCentral', 'query': 'imdbid=tt0000001', 'pages': 1,
                                             'answered': 2, 'way': 'id:imdb'}])
        self.assertEqual(len(DRAWN), report.count('Sure Sources: 1 (NinjaCentral 1)'))  # every title, read from raw.json


    def test_a_title_whose_step_line_could_not_be_read_says_its_count_may_be_short(self):
        # #419: a search line cut short is lost, so the count misses what it found
        class CutLineWorld(CheckWorld):
            def check_visit(self, kind, vid, pause_s, step=None):
                answer = super().check_visit(kind, vid, pause_s, step)
                if vid == 'tt0000003':
                    self.log.append(f'{br.iso(self.clock)} [KAIJU-STEP] ' + '{"step":"search","source":"NinjaCentral","ref":"'
                                    + vid + '","way":"name:main","results":[{"release":"Cut.Sho')
                return answer
        cfg = check_cfg(self)
        code, out = run_check(cfg, CutLineWorld())
        self.assertEqual(code, 0, out)
        with open(os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check', 'report.md')) as f:
            section = f.read().split('## Sources and queries', 1)[1]
        self.assertIn('### Old Film\n\nSure Sources: 1 (NinjaCentral 1); maybe: 0. 1 step line could not be read, so the '
                      'count may be short (#419).\n', section)
        self.assertEqual(section.count('could not be read'), 1)  # only the title whose line was cut


class RequestLogTest(unittest.TestCase):
    """A check that kept its request log (#426, answers/requests.jsonl) reads each title's queries from it: what each page
    got back, an error told apart from nothing found. The real stand-in asks fake indexers (test_searchrecord)."""

    def test_the_queries_table_reads_the_request_log(self):
        import test_searchrecord as sr
        case = sr.KeptAnswersTest('test_every_request_is_logged_with_its_way_and_an_error_is_told_apart_from_nothing_found')
        case.setUp()
        try:
            _, run_dir = case.check()
            with open(os.path.join(run_dir, 'report.md')) as f:
                report = f.read()
        finally:
            case.doCleanups()
        self.assertIn('\n'.join([
            '### The Matrix', '',
            'Sure Sources: 3 (NinjaCentral 3); maybe: 1 (NinjaCentral 1).', '',
            '| Indexer | Query | Pages | Answered | Way |', '|---|---|---|---|---|',
            '| DrunkenSlug | imdbid=0133093 | 1 | newznab error 201 | id:imdb |',
            '| DrunkenSlug | q=The Matrix | 1 | error HTTP 503 | name:main |',
            '| DrunkenSlug | q=Matrix | 1 | timed out | name:tmdb-alternative "Matrix" |',
            '| NinjaCentral | imdbid=0133093 | 1 | 2 | id:imdb |',
            '| NinjaCentral | q=The Matrix | 2 | 2 | name:main |',  # asked twice at offset 0: one page
            '| NinjaCentral | q=Matrix | 1 | 1 | name:tmdb-alternative "Matrix" |',
            # KaijuFlow's queries leave accents out (Amélie is asked as `Amelie`), so a name is matched without them
            '| NinjaCentral | q=Mátrix | 1 | 0 | name:tmdb-alternative "Matrix" |']), report)


class CommandTest(unittest.TestCase):
    """`searches.py <folder>`: the section for a folder from before #420, whose report has none; --json for the summaries."""

    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = searches.main(list(argv))
        return code, out.getvalue()

    def test_prints_each_folder_s_section(self):
        code, out = self.run_main(AFTER, BEFORE)
        self.assertEqual(code, 0)
        self.assertIn(f'# {os.path.basename(AFTER)}', out)
        self.assertIn('Sure Sources: 168 (NinjaCentral 104, DrunkenSlug 64)', out)
        self.assertIn('| NinjaCentral | q=Your Name. 2017 | 2 | 128 | name:main |', out)

    def test_json_gives_each_title_its_counts_and_queries(self):
        code, out = self.run_main('--json', AFTER)
        self.assertEqual(code, 0)
        [title] = json.loads(out)[os.path.basename(AFTER)]
        self.assertEqual((title['label'], title['sure'], title['maybe']), ('Your Name.', 168, 18))
        self.assertEqual(title['sure_sources']['NinjaCentral'], {'sure': 104, 'maybe': 14})
        self.assertIn({'indexer': 'DrunkenSlug', 'query': 'q=Twoje imie. 2016', 'pages': 1, 'answered': 0,
                       'way': 'name "Twoje imie."'}, title['queries'])

    def test_a_folder_that_is_not_a_check_is_refused_in_one_sentence(self):
        code, out = self.run_main(FIXTURES)
        self.assertEqual(code, 2)
        self.assertIn('is not a check folder', out)


if __name__ == '__main__':
    unittest.main()
