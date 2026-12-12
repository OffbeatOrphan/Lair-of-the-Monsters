"""Tests for powerpage.py (#884): what Power Test's page is sent. The cases P1 to P7 are the ones the owner said yes to: only
the Tester changes them. P8 and P9, and the look of it all, are looked at on the real page.

Three runs of one made-up change (fixtures/2026-12-12-power-page): the first failed, the second was cut off, the third goes on
past 6 PM and past midnight in US Central. Everything is in a temporary home, and `Site` stands in for the page on claude.ai:
it keeps each piece at its place, `n`, as the real one does.

    python3 -I -m unittest discover -s tools/brain -p 'test_powerpage.py'

With POWERPAGE_RAW=<check folder>:<check folder> the same cases run once more with the real logs of these checks in the third
run (they are copied, never changed); without it those are skipped.

What these tests hold powerpage.py to, beyond the names of powertest.py (`folder`, `add`, `results`, `missing`):

- steps(check_folder) -> (shown, counted): shown is [{'when', 'words'}], counted {name: how many}. One line of the app's steps
  or of progress.log is one of either; a line still being written is none yet.
- take(folder, run, check_folder): puts what the check has done so far, and is not there yet, into the record as `step` events.
- page(folder) -> {'ticket', 'missing', 'lines', 'runs', 'talk'}. A line: id, see, was (its older words), answer, wanted, got,
  when. A run, oldest first: run, how, why, steps ([{'n', 'when', 'words'}] in the order they happened), counted ({name: how
  many}). A message: n, who, words, changed (True when it was changed after it was sent).
- unsent(folder) -> the pieces to send, each with its place `n` and the `what` of its event; a step also its run, when and
  words, or its name and count; a message its who, words and changed.
- sent(folder, read_back): the pieces as they were read back from the page.
"""
import contextlib
import copy
import datetime
import importlib.util
import json
import os
import re
import shutil
import tempfile
import threading
import time
import tomllib
import unittest
from unittest import mock

import powergate
import powerpage
import powertest
from test_cleansearch import KEY, stand_in_home
from test_prwatch import GREEN, FakeGh, run as watch

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', '2026-12-12-power-page')
FAILED, CUT, EVENING, NIGHT = '2026-12-11T215000Z-quick-check', '2026-12-11T222000Z-quick-check', '2026-12-11T235400Z-quick-check', '2026-12-12T055930Z-drill-down'
RAW = [p for p in os.environ.get('POWERPAGE_RAW', '').split(os.pathsep) if p]
RAW_COUNTS = {'2026-12-12T024127Z-quick-check': (131, 42), '2026-12-12T024241Z-drill-down': (31, 18)}  # (steps of the app, lines of progress)
COUNTS = {FAILED: (9, 13), CUT: (6, 8), EVENING: (22, 21), NIGHT: (13, 15)}
UNKNOWN = 'lamp_glow'
APP, PROGRESS = 'logs/kaijuflow-test.log', 'progress.log'

# Put together here: written out, the clean test would find them. KEY is the stand-in home's key, known by its value alone.
HOST = 'lampworks' + '.test'
PASSWORD = 'wick-and-' + 'oil-77'
LOGIN = 'keeper@' + HOST
SHAPED = '9c41' + 'e07ab25d' * 3 + '63f8'  # 32 letters and digits, the shape of an indexer's key
ADDRESS = f'https://keeper:{PASSWORD}@api.{HOST}/feed?apikey={SHAPED}'
SECRETS = {'the known key': KEY, 'the key by its shape': SHAPED, 'the password': PASSWORD, 'the login': LOGIN, 'the web address': HOST}

TALK = [('Questioner', 'How could "the lamp lights" look true & still be broken?\nOnly the <first> lamp may have been timed.'),
        ('Answerer', 'True. Every lamp is timed now; the crème lamp too.'),
        ('Fixer', 'The piece that was missing is asked for a second time.'),
        ('Improver', 'One question is enough here: it can be shorter.')]


def read(path):
    with open(path, encoding='utf-8', errors='replace', newline='') as f:
        return f.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='') as f:
        f.write(text)


def second(when):
    """A time with its day and zone, as world time to the second."""
    t = datetime.datetime.fromisoformat(when)
    if t.tzinfo is None:
        raise AssertionError(f'a time without its zone: {when}')
    return t.astimezone(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')


def app_lines(check):
    return [line for line in read(f'{check}/{APP}').split('\n')[:-1] if '[KAIJU-STEP] ' in line]


def progress_lines(check):
    return [line for line in read(f'{check}/{PROGRESS}').split('\n')[:-1] if line]


def happened(check):
    """Every time the check's two files hold, to the second. progress.log has no date: it is the folder's, or the day after."""
    day, hour = datetime.date.fromisoformat(os.path.basename(check)[:10]), os.path.basename(check)[11:13]
    times = {line[:19] for line in app_lines(check)}
    for line in progress_lines(check):
        times.add(f'{day + datetime.timedelta(days=line[:2] < hour)}T{line[:8]}')
    return times


def total(check):
    return len(app_lines(check)) + len(progress_lines(check))


def new_session():
    """powerpage.py loaded anew: a session that knows nothing of the one before."""
    spec = importlib.util.spec_from_file_location('powerpage_of_another_session', powerpage.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Site:
    """The page on claude.ai: one piece at each place. `lose` are the places whose piece fails on the way."""

    def __init__(self):
        self.at = {}

    def put(self, pieces, lose=()):
        for piece in json.loads(json.dumps(pieces)):
            if piece['n'] not in lose:
                self.at[piece['n']] = piece

    def read(self):
        return [copy.deepcopy(self.at[n]) for n in sorted(self.at)]

    def steps(self):
        """[(run, time, words)] of the steps shown, by their places, and how many were only counted."""
        steps = [p for p in self.read() if p['what'] == 'step']
        return [(p['run'], second(p['when']), p['words']) for p in steps if p.get('words')], sum(p['count'] for p in steps if not p.get('words'))


class Case(unittest.TestCase):
    raw = ()

    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix='kf-powerpage-'))
        self.addCleanup(shutil.rmtree, self.home, True)
        stand_in_home(self.home)
        self.addCleanup(time.tzset)  # runs last, with the real TZ back
        patch = mock.patch.dict(os.environ, {'HOME': self.home, 'TZ': 'America/Chicago'})
        patch.start()
        self.addCleanup(patch.stop)
        time.tzset()
        self.folder = os.path.realpath(powertest.folder(900, 'side-900'))
        self.assertTrue(self.folder.startswith(self.home + '/'), 'the record would not be in the temporary home')
        self.site = Site()
        self.list_toml = read(f'{FIXTURE}/list.toml')
        write(f'{self.folder}/list.toml', self.list_toml)
        self.add('list-changed', list=tomllib.loads(self.list_toml))

    def add(self, what, **fields):
        return powertest.add(self.folder, what, **fields)

    def check(self, run, source):
        """A check's two files, kept with its run, with the made-up key, login and address put in. `run` None: in no run."""
        to = f"{f'{self.folder}/runs/{run}' if run else f'{self.home}/alone'}/{os.path.basename(source)}"
        for name in (APP, PROGRESS):
            text = read(f'{source}/{name}')
            for mark, value in (('@KEY@', KEY), ('@LOGIN@', LOGIN), ('@ADDRESS@', ADDRESS)):
                text = text.replace(mark, value)
            write(f'{to}/{name}', text)
        return to

    def third(self):
        """The checks of the third run, in the order they were held: the real ones, when given, lie between the made-up two."""
        return [self.check(3, source) for source in (f'{FIXTURE}/{EVENING}', *self.raw, f'{FIXTURE}/{NIGHT}')]

    def play(self):
        """The three runs, taken into the record: {run: its checks}."""
        checks = {1: [self.check(1, f'{FIXTURE}/{FAILED}')], 2: [self.check(2, f'{FIXTURE}/{CUT}')], 3: self.third()}
        ends = {1: ('failed', 'The Quiet Lamp did not play'), 2: ('cut off', 'the laptop went to sleep'), 3: ('passed', '')}
        for run, folders in checks.items():
            self.add('run', run=run, commit='c' * 40)
            for folder in folders:
                powerpage.take(self.folder, run, folder)
            if run == 3:
                self.results()
            how, why = ends[run]
            self.add('run-end', run=run, how=how, why=why, changed='')
        return checks

    def results(self):
        """Line 1 is a yes with proof, and line 2 one without; nobody said anything of line 3."""
        proof = next(line for line in app_lines(f'{self.folder}/runs/3/{NIGHT}') if '"status":"blocked"' in line)
        self.add('result', run=3, line='L1', answer='yes', wanted='The log says that the cut copy was skipped', got='The cut copy was skipped',
                 proof={'file': f'{NIGHT}/{APP}', 'words': proof})
        self.add('result', run=3, line='L2', answer='yes', wanted='The log says that the bell rang', got='The bell rang', proof=None)

    def send(self, by=powerpage, lose=()):
        by_places = by.unsent(self.folder)
        self.site.put(by_places, lose)
        by.sent(self.folder, self.site.read())
        return by_places

    def send_all(self):
        everything = []
        for _ in range(5):
            pieces = self.send()
            if not pieces:
                return everything
            everything += pieces
        self.fail(f'after five times there is still something to send: {powerpage.unsent(self.folder)}')

    def page(self):
        return json.loads(json.dumps(powerpage.page(self.folder)))

    def runs(self):
        return {run['run']: run for run in self.page()['runs']}


class ReplayTest(Case):
    def test_p1_every_step_is_shown_or_counted_by_name(self):
        for source in (*(f'{FIXTURE}/{name}' for name in COUNTS), *self.raw):
            name = os.path.basename(source)
            app, progress = {**COUNTS, **RAW_COUNTS}[name]
            for what, keep, want in (('steps of the app', APP, app), ('lines of progress', PROGRESS, progress)):
                with self.subTest(check=name, what=what):
                    alone = self.check(None, source)
                    write(f'{alone}/{PROGRESS if keep == APP else APP}', '')
                    shown, counted = powerpage.steps(alone)
                    self.assertEqual(len(shown) + sum(counted.values()), want, f'{name}: shown and counted are not the {want} {what}')
                    if keep == APP:
                        named = set(re.findall(r'\[KAIJU-STEP\] \{"step":"(\w+)"', read(f'{alone}/{APP}')))
                        self.assertEqual(set(counted) - named, set(), 'counted under a name the log does not hold')
        checks = self.play()
        for run, on_page in self.runs().items():
            self.assertEqual(len(on_page['steps']) + sum(on_page['counted'].values()), sum(map(total, checks[run])), f'Run {run}: steps are missing on the page')
        third = self.runs()[3]
        self.assertEqual(third['counted'].get(UNKNOWN), 1, 'the step nobody knows is not counted by its name')
        self.assertNotIn('a glow nobody named', json.dumps(self.page()), 'more than the name of the step nobody knows')

    def test_p1_the_steps_a_person_follows_are_shown_in_words(self):
        """Counting everything would be true too, and tell nothing."""
        checks = self.play()
        for run, on_page in self.runs().items():
            for check in checks[run]:
                for line in app_lines(check):
                    if not re.search(r'"step":"(list|import_wait|played|play_failed)"', line):
                        continue
                    title = re.search(r'"title":"([^"]+)"', line)
                    self.assertTrue(any(second(s['when']) == line[:19] and (not title or title[1] in s['words']) for s in on_page['steps']),
                                    f'Run {run} does not show: {line[:400]}')

    def test_p2_no_key_login_or_address_is_sent_or_shown(self):
        self.play()
        self.add('said', who='Fixer', round=1, line='L1', words=(f'I looked at {ADDRESS} with the key {KEY}, at https://{HOST}/lamps with {SHAPED}, '
                                                              f'signed in as {LOGIN}, and the bell rang twice.'))
        pieces = self.send_all()
        page = self.page()
        for where, held in (('what is sent', pieces), ('what is shown', page), ('the steps', powerpage.steps(f'{self.folder}/runs/3/{NIGHT}'))):
            for what, secret in SECRETS.items():
                with self.subTest(where=where, what=what):
                    self.assertFalse(secret.lower() in json.dumps(held, ensure_ascii=False).lower(), f'{what} is in {where}')
        for words in (page['talk'][-1]['words'], next(p for p in pieces if p['what'] == 'said')['words']):
            self.assertIn('left out', words, 'the message does not say that something was left out')
            self.assertTrue(words.startswith('I looked at ') and words.endswith(', and the bell rang twice.'), f'the rest of the message is not there: {words}')
        line = page['lines'][0]
        self.assertEqual(line['answer'], 'yes', 'the line whose proof held a key lost its answer')
        self.assertTrue(line['got'])

    def test_p2_a_message_with_nothing_to_hide_says_nothing_of_it(self):
        self.add('said', who='Fixer', round=1, line='L1', words='The bell rang twice at commit c0ffee1.')
        self.assertEqual(self.page()['talk'][0]['words'], 'The bell rang twice at commit c0ffee1.')

    def test_p3_an_answer_comes_from_the_tools_with_its_proof_beside_it(self):
        self.play()
        before = self.page()['lines']
        self.add('said', who='Fixer', round=1, line='all', words='All lines are yes.')
        lines = self.page()['lines']
        self.assertEqual([line['id'] for line in lines], ['L1', 'L2', 'L3'])
        one, two, three = lines
        self.assertEqual(one['answer'], 'yes', 'the line with proof is not a yes')
        self.assertEqual(one['wanted'], 'The log says that the cut copy was skipped', 'what had to be seen is not beside the yes')
        self.assertEqual(one['got'], 'The cut copy was skipped', 'what was seen is not beside the yes')
        self.assertTrue(one['when'], 'when it was seen is not beside the yes')
        second(one['when'])
        self.assertNotEqual(two['answer'], 'yes', 'the line without proof is a yes')
        self.assertNotEqual(three['answer'], 'yes', 'the line nobody looked at is a yes')
        self.assertEqual(lines, before, 'an agent\'s message changed an answer')
        self.assertEqual({line['id']: line['answer'] for line in lines}, {i: r['answer'] for i, r in powertest.results(self.folder).items()})

    def test_p4_every_run_has_its_place_with_what_stopped_it(self):
        self.play()
        runs = self.page()['runs']
        self.assertEqual([(r['run'], r['how']) for r in runs], [(1, 'failed'), (2, 'cut off'), (3, 'passed')], 'the runs are not all there, one under the other')
        self.assertIn('The Quiet Lamp did not play', runs[0]['why'], 'what stopped Run 1 is not there')
        self.assertIn('the laptop went to sleep', runs[1]['why'], 'what stopped Run 2 is not there')
        for run in runs[:2]:
            self.assertTrue(run['steps'], f"Run {run['run']} lost its steps")
            self.assertTrue(all(second(s['when']) < '2026-12-11T23:00:00' for s in run['steps']), f"Run {run['run']} holds another run's steps")

    def test_p5_every_step_has_the_time_and_the_day_it_happened(self):
        checks = self.play()[3]
        steps = self.runs()[3]['steps']
        times = [second(s['when']) for s in steps]
        self.assertEqual(times, sorted(times), 'the steps are not in the order they happened')
        self.assertEqual(set(times) - set().union(*map(happened, checks)), set(), 'a step has a time, or a day, at which nothing happened')
        for title, when in (('The.Quiet.Lamp', '2026-12-11T23:54:19'), ('The.Last.Bell', '2026-12-12T00:00:04'), ('A.Door.Ajar', '2026-12-12T06:00:03')):
            self.assertTrue(any(title in s['words'] and t == when for s, t in zip(steps, times)), f'{title} did not play at {when}')
        evening = self.check(None, f'{FIXTURE}/{EVENING}')  # only the file that has no dates
        write(f'{evening}/{APP}', '')
        times = [second(s['when']) for s in powerpage.steps(evening)[0]]
        self.assertTrue(any(t < '2026-12-12' for t in times) and any(t > '2026-12-12' for t in times), f'the steps before and after 6 PM are not both there: {times}')
        self.assertEqual(set(times) - happened(evening), set(), 'a step from the file without dates has the wrong day')
        self.assertEqual(times, sorted(times))

    def expected(self, checks):
        """What the page must hold of these checks in the third run: every step shown, and how many are only counted."""
        shown, counted = [], 0
        for check in checks:
            here, by_name = powerpage.steps(check)
            shown += [(3, second(s['when']), s['words']) for s in here]
            counted += sum(by_name.values())
        return sorted(shown), counted

    def halfway(self, check):
        """The check as it was halfway: both files end in the middle of a line. Gives back how to let it go on."""
        whole = {name: read(f'{check}/{name}') for name in (APP, PROGRESS)}
        for name, text in whole.items():
            starts = [m.start() for m in re.finditer(r'^.*\[KAIJU-STEP\] |^\d\d:', text, re.M)]
            write(f'{check}/{name}', text[:starts[len(starts) // 2] + 70 if name == APP else starts[len(starts) // 2] + 20])
        return lambda: [write(f'{check}/{name}', text) for name, text in whole.items()]

    def assert_on_the_site(self, checks):
        shown, counted = self.site.steps()
        want, want_counted = self.expected(checks)
        self.assertEqual(sorted(shown), want, 'a step is missing on the page, or there twice')
        self.assertEqual(counted, want_counted, 'the steps counted by name are missing, or counted twice')
        self.assertEqual(sum(map(total, checks)), len(shown) + counted)

    def test_p6_a_second_session_finishes_what_the_first_began(self):
        checks = self.third()
        go_on = self.halfway(checks[0])
        self.add('run', run=3, commit='c' * 40)
        powerpage.take(self.folder, 3, checks[0])
        self.send_all()
        self.assert_on_the_site(checks[:1])  # the half that was there, without the two lines still being written
        go_on()
        powerpage.take(self.folder, 3, checks[0])
        pieces = powerpage.unsent(self.folder)
        lost = pieces[len(pieces) // 2]['n']
        self.send(lose=[lost])
        self.assertIn(lost, [p['n'] for p in powerpage.unsent(self.folder)], 'a piece that failed on the way counts as sent')
        said = [json.loads(line) for line in read(f'{self.folder}/record.jsonl').splitlines()]
        self.assertTrue(all(e['upto'] < lost for e in said if e['what'] == 'sent'), '"sent" is said of a piece that was not read back')
        second_session = new_session()
        for check in checks:
            second_session.take(self.folder, 3, check)
        for _ in range(3):
            self.send(by=second_session)
        self.assertEqual(second_session.unsent(self.folder), [])
        self.assertEqual(powerpage.unsent(self.folder), [])
        self.assert_on_the_site(checks)
        in_order = [(second(s['when']), s['words']) for s in self.runs()[3]['steps']]
        self.assertEqual([t for t, _ in in_order], sorted(t for t, _ in in_order))
        self.assertEqual(sorted((3, *s) for s in in_order), self.expected(checks)[0])

    def test_p6_nothing_read_back_is_nothing_sent(self):
        self.add('run', run=3, commit='c' * 40)
        powerpage.take(self.folder, 3, self.third()[0])
        before = powerpage.unsent(self.folder)
        powerpage.sent(self.folder, [])
        self.assertEqual(powerpage.unsent(self.folder), before, '"sent" is said of what was not read back from the page')

    def test_p6_two_may_send_at_once(self):
        checks, other = self.third(), new_session()
        self.add('run', run=3, commit='c' * 40)
        both, failed = threading.Barrier(2, timeout=1), []

        def slow(steps):
            """Both read the check before either writes, unless they take turns: then nobody waits for long."""
            def read_together(check):
                got = steps(check)
                with contextlib.suppress(threading.BrokenBarrierError):
                    both.wait()
                return got
            return read_together

        def take(session):
            try:
                for check in checks:
                    session.take(self.folder, 3, check)
            except Exception as e:  # noqa: BLE001  said in the test, not in the thread
                failed.append(e)
        with mock.patch.object(powerpage, 'steps', slow(powerpage.steps)), mock.patch.object(other, 'steps', slow(other.steps)):
            two = [threading.Thread(target=take, args=(session,)) for session in (powerpage, other)]
            for t in two:
                t.start()
            for t in two:
                t.join(60)
        self.assertEqual(failed, [])
        mine, theirs = powerpage.unsent(self.folder), other.unsent(self.folder)
        self.site.put(mine[:len(mine) // 2])
        self.site.put(theirs)
        other.sent(self.folder, self.site.read())
        self.site.put(mine[len(mine) // 2:])
        powerpage.sent(self.folder, self.site.read())
        self.send_all()
        self.assert_on_the_site(checks)

    def test_p7_the_conversation_is_there_as_it_was_said(self):
        for number, (who, words) in enumerate(TALK):
            self.add('said', who=who, round=number // 2 + 1, line='L3', words=words)
        self.send_all()
        self.assertEqual([(m['who'], m['words']) for m in self.page()['talk']], TALK, 'a message is missing or reads otherwise')
        self.assertFalse(any(m['changed'] for m in self.page()['talk']), 'a message nobody changed is said to be changed')
        record = f'{self.folder}/record.jsonl'
        events = [json.loads(line) for line in read(record).splitlines()]
        first = next(e for e in events if e['what'] == 'said')
        first['words'] = 'Nothing could go wrong here.'
        write(record, ''.join(json.dumps(e, ensure_ascii=False) + '\n' for e in events))
        self.add('said', who='Questioner', round=3, line='L3', words='I found nothing new.')
        self.send_all()
        want = [*TALK, ('Questioner', 'I found nothing new.')]
        on_site = [p for p in self.site.read() if p['what'] == 'said']
        for where, talk in (('the page', self.page()['talk']), ('what was sent', on_site)):
            self.assertEqual([(m['who'], m['words']) for m in talk], want, f'{where}: the first message does not read as it did, or one is missing')
            self.assertEqual([bool(m['changed']) for m in talk], [True, False, False, False, False], f'{where} does not say which message was changed afterwards')

    def test_p7_a_changed_line_stands_as_it_was_and_as_it_is(self):
        old, new = 'The lamp lights within five seconds', 'Every lamp lights within five seconds'
        self.assertEqual(self.page()['lines'][2]['was'], [])
        text = self.list_toml.replace(old, new)
        write(f'{self.folder}/list.toml', text)
        self.add('list-changed', list=tomllib.loads(text))
        lines = self.page()['lines']
        self.assertEqual((lines[2]['see'], lines[2]['was']), (new, [old]), 'the line does not stand as it was and as it is now')
        self.assertEqual([line['was'] for line in lines[:2]], [[], []], 'a line nobody changed is said to be changed')


@unittest.skipUnless(RAW, 'POWERPAGE_RAW is not set: the cases with the real logs are skipped')
class RawReplayTest(ReplayTest):
    """The same cases, with the real logs in the third run."""
    raw = RAW

    def test_the_real_checks_are_the_two_that_were_counted(self):
        self.assertEqual({os.path.basename(p): (len(app_lines(p)), len(progress_lines(p))) for p in RAW}, RAW_COUNTS)


class ReadyTest(Case):
    """P6's last words, through the tool that says them: prwatch.py. It needs #885's part in prwatch.py too."""

    def ready(self):
        """prwatch's last line for pull request 230, the change of ticket 900, with nothing missing but steps on the page."""
        answer = dict(GREEN, headRefName='side-900', title='The lamp', body='Closes #900', createdAt='2026-12-11T21:00:00Z',
                      closingIssuesReferences=[{'number': 900}], labels=[], commits=[{'oid': GREEN['headRefOid'], 'messageHeadline': 'The lamp'}])

        class Gh(FakeGh):
            def __call__(self, args):
                if args[0] == 'api' and '/files' in args[-1]:
                    return json.dumps([[{'filename': 'tools/brain/lamp.py', 'status': 'modified', 'patch': '+light()'}]])
                return super().__call__(args)
        asked = f'{self.home}/powertest.py'  # the real one, which is asked as a program of its own, with the same stand-ins in it
        write(asked, f"""import json, sys
sys.path.insert(0, {os.path.dirname(powertest.__file__)!r})
import powertest
powertest.pull, powertest.needs_none, powertest.missing = (lambda pr: json.loads({json.dumps(answer)!r})), (lambda pr: ''), (lambda *a, **k: [])
sys.exit(powertest.main())
""")
        with mock.patch.object(powergate, 'PROGRAM', asked):
            code, lines = watch(['230'], Gh(answer))
        self.assertEqual(code, 0, lines)
        return '\n'.join(lines)

    def test_p6_ready_to_merge_says_how_many_steps_are_missing(self):
        self.add('run', run=3, commit='c' * 40)
        powerpage.take(self.folder, 3, self.third()[0])
        self.send_all()
        self.assertNotRegex(self.ready(), r'\bsteps?\b')
        for number in range(3):
            self.add('step', run=3, when=f'2026-12-12T06:30:0{number}Z', words=f'The lamp was lit {number + 1} times')
        self.assertRegex(self.ready(), r'\b3 steps\b', '"ready to merge" does not say how many steps are missing on the page')
        self.send_all()
        self.assertNotRegex(self.ready(), r'\bsteps?\b')


if __name__ == '__main__':
    unittest.main()
