"""release.py's `sign` and `finish` (#1287, spec #1273): each line is run as the owner types it, in a terminal, with the stand-ins of
test_signversion.py around it: a throwaway home and keys, a folder for each Release, `gh` and `docker`. What the blank machine's test
writes between the two is put there by hand; that it writes just that: test_versiontest.py. Nothing leaves this machine.
    python3 -I -m unittest discover -s tools/brain -p 'test_release_sign.py'
"""
import hashlib
import json
import os
import shutil

from test_freshfolder import NOT_WHOLE
from test_signversion import BUILT, HERE, MAIN, VersionCase, versionfile

SIG = versionfile.FILE + '.sig'
OWNERS = 'ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/release.py'


class WordCase(VersionCase):
    def setUp(self):
        super().setUp()
        self.env.update(GH_TOKEN='the owners', NEEDS_KEY='1')  # GitHub shows a draft only to the owner's key

    def put_keys_in(self, *keys):
        """The rest of what release.py imports is there too, and it does not wait after its plan."""
        there = self.path('repo/tools/brain')
        for name in os.listdir(HERE):  # release.py brings in many of them; the stand-ins that are there stay
            if name.endswith('.py') and not name.startswith('test_') and (name == 'release.py' or not os.path.exists(os.path.join(there, name))):
                shutil.copy(os.path.join(HERE, name), there)
        with open(self.path('repo/tools/brain/release.py')) as f:
            text = f.read()
        self.assertEqual(text.count('\nPAUSE = 5 '), 1)
        with open(self.path('repo/tools/brain/release.py'), 'w') as f:
            f.write(text.replace('\nPAUSE = 5 ', '\nPAUSE = 0 '))
        super().put_keys_in(*keys)

    def type(self, *line, **more):
        code, said = self.sign(*line, tool='release.py', **more)
        if code != 2:
            self.assertRegex(said, r'Next: [^:]*(?:: [^:]*)?$')  # the last thing it says
        self.assertNotRegex(said, NOT_WHOLE)
        return code, said

    def does(self, *line, **more):
        code, said = self.type(*line, **more)
        self.assertEqual(code, 0, said)
        return said

    def stops(self, why, *line, **more):
        code, said = self.type(*line, **more)
        self.assertEqual(code, 1, said)
        self.assertRegex(said, why)
        return said

    def files(self):
        """{path: bytes} of all that is in the home folder and on the Releases, but for the receipts of searched images."""
        found = {}
        for top in (self.home, self.releases):
            for at, _, names in os.walk(top):
                for name in names:
                    if name not in ('calls', 'docker-calls') and not name.startswith('sha256-'):
                        with open(os.path.join(at, name), 'rb') as f:
                            found[os.path.join(at, name)] = f.read()
        return found

    def refuses(self, why, *line, **more):
        """It stops with this reason and says that nothing was changed, which is so."""
        before = self.files()
        said = self.stops(why, *line, **more)
        self.assertIn('Nothing was changed.', said)
        self.assertEqual(self.files(), before)
        return said

    def about(self, draft, **about):
        self.put(os.path.join(draft, '.about'), json.dumps({'name': 'App 0.9.0', 'body': 'What changed', **about}).encode())

    def passed(self, number='0.9.0', **other):
        """The record as the blank machine's test leaves it, but for `other`."""
        with open(os.path.join(self.kept(number), versionfile.FILE), 'rb') as f:
            fingerprint = 'sha256:' + hashlib.sha256(f.read()).hexdigest()
        self.put(os.path.join(self.kept(number), 'tested.json'), json.dumps({
            'versionFile': fingerprint, 'passed': ['the update from 0.8.0', 'the forced failure from 0.8.0'], 'done': True, 'rehearsal': False, **other}).encode())

    def receipt(self, number='0.9.0'):
        """The last search's receipt, or None."""
        path = os.path.join(self.home, '.local', 'share', 'kaijuflow-searched', f'last-v{number}.json')
        if not os.path.exists(path):
            return None
        with open(path) as f:
            return json.load(f)


class SignTest(WordCase):
    def test_it_searches_asks_the_password_signs_and_saves_the_draft(self):
        draft = self.release('0.9.0')
        said = self.does('sign', '0.9.0', typed=[MAIN])
        order = [said.index(w) for w in ('The plan:', 'is searched for anything old or private', "Your main key's password:", '1. Done:', 'Next: the AI runs')]
        self.assertEqual(order, sorted(order), said)
        self.assertIn('python3 -I ~/code/Lair-of-the-Monsters/tools/brain/versiontest.py 0.9.0', said)
        self.assertIn('about 7 minutes', said)
        self.assertTrue(said.endswith(f'{OWNERS} finish 0.9.0'), said)
        self.assertTrue(self.right(draft, self.kept('0.9.0')))
        self.assertEqual(sorted(os.listdir(os.path.join(self.kept('0.9.0'), 'files'))), BUILT)
        self.assertEqual(self.on(draft), BUILT)  # the signature stays here

    def test_typed_again_it_asks_nothing_until_the_draft_changed(self):
        draft = self.release('0.9.0')
        self.does('sign', '0.9.0', typed=[MAIN])
        before = self.files()
        self.assertIn('All of it is done already', self.does('sign', '0.9.0'))
        self.assertEqual(self.files(), before)
        self.about(draft, body='Other words')
        self.does('sign', '0.9.0', typed=[MAIN])
        with open(os.path.join(self.kept('0.9.0'), 'about.json')) as f:
            self.assertEqual(json.load(f)['body'], 'Other words')

    def test_a_test_versions_signature_goes_on_at_once_and_after_a_stop_without_the_password(self):
        draft = self.release('0.9.0-test.1')
        no = os.path.join(self.releases, 'no-upload')
        self.put(no, b'')
        self.assertRegex(self.stops('HTTP 502', 'sign', '0.9.0-test.1', typed=[MAIN]), r'Done: .*Not done: .*signature')
        self.assertEqual(self.on(draft), BUILT)
        os.remove(no)
        self.assertIn('1. Already so:', self.does('sign', '0.9.0-test.1'))
        self.assertTrue(self.right(draft, draft))

    def test_each_step_of_a_test_versions_line_says_what_that_step_did(self):
        no = os.path.join(self.releases, 'no-upload')
        self.release('0.9.0-test.1')
        self.put(no, b'')
        said = self.stops('HTTP 502', 'sign', '0.9.0-test.1', typed=[MAIN])
        self.assertRegex(said, r'1\. Done: .*Stopped: .*HTTP 502.*Not done: .*The signature goes on the draft')
        os.remove(no)
        self.release('0.9.0-test.2')
        self.assertRegex(self.does('sign', '0.9.0-test.2', typed=[MAIN]), r'1\. Done: .*2\. Done: The signature')

    def test_a_draft_that_is_not_what_the_tag_makes_is_not_done_already(self):
        self.release('0.9.0')
        self.does('sign', '0.9.0', typed=[MAIN])
        self.tag('0.9.0', {'installer/rescue.py': b'# better\n'})
        said = self.refuses('was built from commit', 'sign', '0.9.0')
        self.assertNotIn('done already', said)
        self.assertNotIn('password:', said)

    def test_inside_a_session_or_without_a_key_it_refuses(self):
        self.release('0.9.0')
        self.assertIn('Next: you type the same line in a terminal window of your own', self.refuses('terminal window of your own', 'sign', '0.9.0', CLAUDECODE='1'))
        self.refuses('It needs your key', 'sign', '0.9.0', GH_TOKEN='')
        os.remove(os.path.join(self.keys, 'kaijuflow-main.key'))
        self.refuses('main key is not on this computer', 'sign', '0.9.0')

    def test_a_find_a_wrong_password_and_a_stop_sign_nothing(self):
        draft = self.release('0.9.0')
        self.refuses('spare', 'sign', '0.9.0', typed=['wrong', 'wrong', 'wrong'])
        self.assertFalse(os.path.exists(self.kept('0.9.0')))
        self.refuses('You stopped it', 'sign', '0.9.0', typed=[None])
        self.about(draft, body='mothrawing')
        self.assertNotIn('password:', self.refuses('its notes:1: the old name', 'sign', '0.9.0'))

    def test_before_the_draft_is_built_it_says_so(self):
        for word in ('sign', 'finish'):
            self.refuses('GitHub has no draft of 0.9.0', word, '0.9.0')

    def test_a_published_version_is_not_signed(self):
        self.release('0.9.0', draft=False)
        self.refuses('already published', 'sign', '0.9.0')


class FinishTest(WordCase):
    def setUp(self):
        super().setUp()
        self.release('0.8.0', draft=False)
        self.draft = self.release('0.9.0')
        self.assertEqual(self.sign('0.9.0', typed=[MAIN])[0], 0)

    def test_the_signature_goes_on_after_the_blank_machine_then_the_last_search_and_the_link(self):
        self.passed()
        said = self.does('finish', '0.9.0')
        self.assertTrue(self.right(self.draft, self.draft))
        got = self.receipt()
        self.assertEqual((got['notes'], sorted(got['files'])), ('sha256:' + hashlib.sha256(b'What changed').hexdigest(), sorted([*BUILT, SIG])))
        order = [said.index(w) for w in ('The plan:', '1. Done:', '2. Done:', 'https://github.com/x/releases/tag/untagged-1', f'{OWNERS} finish 0.9.0', 'Next: ')]
        self.assertEqual(order, sorted(order), said)
        self.assertRegex(said, r'Next: [^:]*read the notes, then press Publish release')

    def test_no_signature_goes_on_a_draft_that_is_not_what_the_tag_makes(self):
        self.passed()
        self.tag('0.9.0', {'installer/rescue.py': b'# better\n'})  # a new copy was shipped; its draft is not there yet
        self.assertIn('Do not publish', self.refuses('was built from commit', 'finish', '0.9.0'))
        self.assertEqual(self.on(self.draft), BUILT)

    def test_a_pass_from_a_version_that_is_not_the_newest_any_more_does_not_count(self):
        self.passed()
        self.release('0.8.1', draft=False)
        said = self.refuses('0.8.1 is the newest published Version', 'finish', '0.9.0')
        self.assertIn('Do not publish', said)
        self.assertIn('versiontest.py 0.9.0', said)
        self.passed(passed=[f'the {what} from {old}' for old in ('0.8.0', '0.8.1') for what in ('update', 'forced failure')])
        self.does('finish', '0.9.0')

    def test_a_wrong_signature_on_the_draft_is_replaced(self):
        self.passed()
        self.put(os.path.join(self.draft, SIG), b'x' * 64)
        self.assertIn('1. Done:', self.does('finish', '0.9.0'))
        self.assertTrue(self.right(self.draft, self.draft))

    def test_after_changed_notes_it_works_again_and_the_receipt_fits(self):
        self.passed()
        self.does('finish', '0.9.0')
        self.about(self.draft, body='Better words')
        said = self.does('finish', '0.9.0')
        self.assertIn('1. Already so:', said)
        self.assertEqual(self.receipt()['notes'], 'sha256:' + hashlib.sha256(b'Better words').hexdigest())
        self.assertTrue(self.right(self.draft, self.draft))

    def test_with_a_find_it_says_not_to_publish_and_why(self):
        self.passed()
        self.about(self.draft, body='mothrawing')
        said = self.refuses('Do not publish Codename: Kaiju 0.9.0', 'finish', '0.9.0')
        self.assertIn('its notes:1: the old name', said)
        self.assertNotIn('is not signed', said)
        self.assertIn('the signature does not go on it', said)
        self.about(self.draft)
        self.does('finish', '0.9.0')
        self.about(self.draft, body='mothrawing')  # now with the signature on it
        said = self.stops('Do not publish Codename: Kaiju 0.9.0', 'finish', '0.9.0')
        self.assertIn('its notes:1: the old name', said)
        self.assertNotIn('Publish release', said)
        self.assertIsNone(self.receipt())

    def test_a_find_on_line_403_is_not_taken_for_githubs_no(self):
        self.passed()
        self.about(self.draft, body='x\n' * 402 + 'mothrawing')
        self.assertNotIn('Your key may not', self.refuses('its notes:403: the old name', 'finish', '0.9.0'))

    def test_a_stop_half_way_goes_on_where_it_was(self):
        self.passed()
        images = os.path.join(self.releases, 'images')
        os.rename(images, images + '-away')
        shutil.rmtree(os.path.join(self.home, '.local', 'share', 'kaijuflow-searched'))  # else the image is not asked for
        self.assertRegex(self.stops('Do not publish', 'finish', '0.9.0'), r'not found.*Done: The signature.*Not done: The last search')
        self.assertTrue(self.right(self.draft, self.draft))
        os.rename(images + '-away', images)
        self.assertRegex(self.does('finish', '0.9.0'), r'1\. Already so.*2\. Done')
        self.assertIsNotNone(self.receipt())

    def test_without_a_whole_record_of_this_file_it_refuses(self):
        self.refuses('has not passed its test on the blank machine', 'finish', '0.9.0')
        for other in ({'done': False}, {'passed': ['the update from 0.8.0']}, {'versionFile': 'sha256:' + 'd' * 64}, {'rehearsal': True}):
            with self.subTest(other):
                self.passed(**other)
                said = self.refuses('has not passed its test on the blank machine', 'finish', '0.9.0')
                self.assertIn('Do not publish', said)
                self.assertIn('Next: the AI runs that test', said)
        self.assertEqual(self.on(self.draft), BUILT)

    def test_a_test_version_needs_its_record_too(self):
        self.release('0.8.0-test.1', draft=False)
        self.release('0.9.0-test.1')
        self.does('sign', '0.9.0-test.1', typed=[MAIN])
        self.refuses('has not passed its test on the blank machine', 'finish', '0.9.0-test.1')
        self.passed('0.9.0-test.1', passed=['the update from 0.8.0-test.1', 'the forced failure from 0.8.0-test.1'])
        self.assertIn('1. Already so:', self.does('finish', '0.9.0-test.1'))
        self.assertIsNotNone(self.receipt('0.9.0-test.1'))

    def test_a_draft_that_is_not_the_one_signed_is_refused(self):
        self.passed()
        shutil.rmtree(self.draft)
        self.release('0.9.0', image={'app/dist/a.js': b'// built again'})
        said = self.refuses('changed since it was signed', 'finish', '0.9.0')
        self.assertIn('Do not publish', said)
        self.assertIn(f'{OWNERS} sign 0.9.0', said)
        shutil.rmtree(self.kept('0.9.0'))
        self.refuses('not signed yet', 'finish', '0.9.0')

    def test_a_published_version_is_not_finished(self):
        self.passed()
        os.remove(os.path.join(self.draft, '.draft'))
        self.assertNotIn('Do not publish', self.refuses('already published', 'finish', '0.9.0'))


class PracticeTest(WordCase):
    def practise(self, word):
        """An agent's own line: in a session, with the owner's key or not. Nothing is changed."""
        before = self.files()
        out = [self.does(word, '0.9.0', '--practice', CLAUDECODE='1', GH_TOKEN=key) for key in ('', 'the owners')]
        self.assertEqual(self.files(), before)
        for said in out:
            self.assertIn('The plan:', said)
            self.assertIn('Practice did not see the draft', said)
            self.assertIn('Practice could not check: ', said)
            self.assertTrue(said.endswith(f'{OWNERS} {word} 0.9.0'), said)

    def test_it_changes_nothing_and_says_what_it_could_not_check(self):
        self.release('0.8.0', draft=False)
        self.release('0.9.0')
        self.practise('sign')
        self.assertEqual(self.sign('0.9.0', typed=[MAIN])[0], 0)
        self.practise('sign')
        self.passed()
        self.practise('finish')

    def test_what_it_can_see_stops_it_too(self):
        self.release('0.8.0', draft=False)
        self.release('0.9.0')
        self.refuses('not signed yet', 'finish', '0.9.0', '--practice')
        self.assertEqual(self.sign('0.9.0', typed=[MAIN])[0], 0)
        self.refuses('has not passed its test', 'finish', '0.9.0', '--practice')
        self.passed()
        self.put(os.path.join(self.kept('0.9.0'), 'files', 'rescue.py'), b'# another')
        self.refuses('The saved rescue.py', 'finish', '0.9.0', '--practice')
        os.remove(os.path.join(self.keys, 'kaijuflow-main.key'))
        self.refuses('main key is not on this computer', 'sign', '0.9.0', '--practice')
