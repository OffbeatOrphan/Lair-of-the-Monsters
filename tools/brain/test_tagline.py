"""DEVELOPING.md, "How a Version is made": the lines the owner types and the lead's steps between them (spec #554, #1288).
Every command of our own tools there is given to that tool's own command line, with its doings as stand-ins: a command
on the page that the tool does not take fails here.
    python3 -I -m unittest discover -s tools/brain -p 'test_tagline.py'
"""
import contextlib
import io
import os
import re
import shlex
import tempfile
import unittest
from unittest import mock

import appguard
import cleancopy
import copyproof
import freshfolder
import lookout
import prwatch
import release
import signversion
import versiontest
from test_appguard import AppGuardCase

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = re.compile(r'python3 -I (?:\S*/)?tools/brain/(\w+\.py)')
APP = release.REPO
OWNERS = f'ck-owner python3 -I {freshfolder.FOLDER}/tools/brain/'  # an owner's line of our own, whole: it works in any folder

# {a tool: (its module, {what it does once the line is read: what the stand-in gives})}. One of them is reached, or the line is wrong
DOINGS = {
    'release.py': (release, {'go': None}),
    'cleancopy.py': (cleancopy, {'freshfolder.refusal': 'read'}),  # asked right after the line is read
    'copyproof.py': (copyproof, {'tree_of': 'a' * 40, 'tree_at': 'a' * 40, 'ask': (copyproof.YES, '')}),
    'versiontest.py': (versiontest, {'test_version': None, 'rehearse_version': None, 'stand_in': None}),
    'signversion.py': (signversion, {'make': None, 'public': None, 'search_version': None, 'sign_version': None}),
    'lookout.py': (lookout, {'look_and_tell': 0, 'switch_on': 0, 'switch_off': 0}),
    'prwatch.py': (prwatch, {'watch': (0, '', ''), 'fail_log': 0})}


def section():
    with open(os.path.join(HERE, '..', '..', 'DEVELOPING.md'), encoding='utf-8') as f:
        return f.read().split('\n## How a Version is made\n')[1].split('\n## ')[0]


def part(title):
    return section().split(f'\n### {title}\n')[1].split('\n### ')[0]


def commands(text):
    """Each command in `text`, in a code box or in backticks, with a number for `<n>` and `<run>`."""
    boxes = re.findall(r'^ *```\w*\n(.*?)^ *```', text, re.S | re.M)
    lines = [line.strip() for box in boxes for line in box.splitlines()]
    spans = re.findall(r'`([^`\n]+)`', re.sub(r'^ *```\w*\n.*?^ *```', '', text, flags=re.S | re.M))
    return [re.sub(r'<(?:n|run)>', '12', c) for c in (*spans, *lines) if re.match(r'(?:cd |ck-owner |git |gh |python3 )', c)]


def takes(command):
    """Whether the tool in `command` takes the rest of that line. A tool that is not in DOINGS is no part of making a Version."""
    name, words = TOOL.search(command)[1], shlex.split(command[TOOL.search(command).end():])
    module, doings = DOINGS[name]
    with contextlib.ExitStack() as stack, tempfile.TemporaryDirectory(prefix='kf-tagline-') as home:
        stack.enter_context(mock.patch.dict(os.environ, {'HOME': home}))
        for what in ('os.umask', 'signal.signal'):  # of this process: versiontest.py and signversion.py set them
            stack.enter_context(mock.patch(what))
        stack.enter_context(mock.patch.object(freshfolder, 'refusal', return_value=None))
        done = [stack.enter_context(mock.patch(f'{module.__name__}.{what}', return_value=gives)) for what, gives in doings.items()]
        for stream in (contextlib.redirect_stdout, contextlib.redirect_stderr):
            stack.enter_context(stream(io.StringIO()))
        try:
            module.main(words)
        except SystemExit:
            return False
        return any(d.called for d in done)


class CommandsTest(unittest.TestCase):
    def test_every_command_on_the_page_is_one_its_tool_takes(self):
        ours = [c for c in commands(section()) if TOOL.search(c)]
        self.assertEqual({TOOL.search(c)[1] for c in ours}, set(DOINGS))
        for command in ours:
            with self.subTest(command):
                self.assertTrue(takes(command))

    def test_a_command_a_tool_does_not_take_is_seen(self):
        run = 'python3 -I tools/brain/'
        for wrong in ('release.py publish 0.9.0', 'release.py open', 'release.py open 0.9', 'release.py open 0.9.0 --dry-run', 'cleancopy.py 0.9.0 --test',
                      'copyproof.py ask', 'copyproof.py 0.9.0', 'versiontest.py', 'versiontest.py 0.9.0 --practice', 'signversion.py sign 0.9.0', 'signversion.py 0.9.0 other',
                      'lookout.py now', f'prwatch.py --repo {APP} --watch', f'prwatch.py 12 --repo {APP} --look'):
            with self.subTest(wrong):
                self.assertFalse(takes(run + wrong))

    def test_the_guards_messages_hand_over_a_line_the_tool_takes(self):
        for said in (appguard.ONE_WAY, appguard.REFUSE_OWNER):
            lines = [c for c in commands(said.replace('X.Y.Z', '0.9.0')) if 'ck-owner' in c]
            self.assertEqual(lines, [f'{OWNERS}release.py open 0.9.0'])
            self.assertTrue(takes(lines[0]))


class WhoTypesItTest(AppGuardCase):
    def test_a_line_with_the_owners_key_is_refused_an_agent_and_any_other_is_not(self):
        every = commands(section())
        self.assertTrue([c for c in every if 'ck-owner' in c])
        for command in every:
            if 'signversion.py make' in command:  # the owner's by the password it asks, not by the key
                continue
            with self.subTest(command):
                said = self.judge(command)
                if 'ck-owner' in command:
                    self.assertIn('Only the owner types `ck-owner`', said)
                else:
                    self.assertIsNone(said)

    def test_what_changes_the_public_repo_or_reads_a_draft_has_the_owners_key_and_nothing_else_has(self):
        """The blank machine's test neither: the key is not open meanwhile (#1287)."""
        needs = re.compile(r'release\.py \w+ \S+$|signversion\.py (?:search )?\d|gh release |gh run rerun .*' + re.escape(APP))
        for command in commands(section()):
            with self.subTest(command):
                self.assertEqual('ck-owner' in command, bool(needs.search(command)))


class StepsTest(unittest.TestCase):
    def test_the_owner_has_four_lines_then_the_click(self):
        rows = [row.split(' | ') for row in re.findall(r'^\| (\d \| .*) \|$', part("The owner's lines"), re.M)]
        self.assertEqual([row[0] for row in rows], ['1', '2', '3', '4', '5'])
        self.assertEqual([re.search(r'release\.py (\w+) 0\.9\.0`', row[1])[1] for row in rows[:4]], ['open', 'ship', 'sign', 'finish'])
        self.assertTrue(all(row[1].startswith(f'`{OWNERS}release.py ') for row in rows[:4]), rows)
        self.assertIn('Publish release', rows[4][1])

    def test_every_line_of_the_owners_is_whole_and_for_one_place(self):
        """#1288: a terminal window of their own, said once above the table; never `!`, a `cd` or a folder it must be typed in."""
        self.assertIn('a terminal window of your own, in any folder', part("The owner's lines").split('| You type')[0])
        self.assertNotRegex(section(), r'! ?ck-owner|cd \S+ &&|in the session')
        ours = [c for c in commands(section()) if TOOL.search(c) and ('ck-owner' in c or 'signversion.py make' in c)]
        self.assertGreater(len(ours), 7)
        for command in ours:
            with self.subTest(command):
                self.assertTrue(command.removeprefix('ck-owner ').startswith(OWNERS.removeprefix('ck-owner ')))

    def test_the_owner_tells_the_lead_how_a_line_ended(self):
        said, lead = part("The owner's lines"), part("The lead's steps, in order").split('\n1. ')[0]
        for word in ('`Stopped:`', 'Next'):
            self.assertIn(word, said.split('tell the lead how it ended')[1])
            self.assertIn(word, lead)

    def test_each_step_ends_in_something_to_check(self):
        steps = self.steps()
        self.assertEqual(len(steps), 7)
        for step in steps:
            self.assertEqual(step.count('**Done when**'), 1, step[:80])

    def test_the_lead_practises_each_line_before_handing_it_over(self):
        handed = [(n, step) for step in self.steps() for n in re.findall(r'[Hh]and over line (\d)', step)]
        self.assertEqual([n for n, _ in handed], ['1', '2', '3', '4'])
        for (n, step), word in zip(handed, ('open', 'ship', 'sign', 'finish')):
            done = step.split('**Done when**')[1]
            self.assertIn(f'release.py {word} 0.9.0 --practice` ends well', done)
            self.assertLess(done.index('--practice'), done.index(f'over line {n}'))

    def test_what_the_lead_does_before_each_line_is_in_order(self):
        want = ('clean-copy-proof.yml', 'copyproof.py ask', 'cleancopy.py 0.9.0`', 'over line 1', 'prwatch.py <n>', 'lookout.py', 'over line 2', 'publish-version.yml',
                'over line 3', 'versiontest.py 0.9.0', 'over line 4', 'clicks "Publish release"', 'lookout.py')
        text, at = part("The lead's steps, in order"), 0
        for what in want:
            self.assertIn(what, text[at:])
            at = text.index(what, at) + len(what)

    def test_each_way_to_stop_has_its_way_on(self):
        rows = dict(re.findall(r'^\| (\*\*.*?) \| (.*) \|$', part('When a step stops'), re.M))

        def way(*words):
            found = [on for what, on in rows.items() if all(w in what for w in words)]
            self.assertEqual(len(found), 1, words)
            return found[0]
        self.assertIn('origin/main:refs/heads/release-0.9.0', way('late merge'))
        self.assertIn('types line 1 again', way('test failed on GitHub', 'by chance'))
        self.assertIn('A new copy', way('test failed on GitHub', 'real bug'))
        self.assertIn('`withdraw`', way('lookout finds', 'before `ship`'))
        self.assertIn('`withdraw` refuses', way('lookout finds', 'after `ship`'))
        rerun = way("draft's build failed", 'by chance')  # `ship` again starts nothing (#1286)
        self.assertIn(f'`ck-owner gh run rerun <run> --failed -R {APP}', rerun)
        self.assertIn('Typing `ship` again starts nothing', rerun)
        self.assertIn('goes on where it was', way('blank machine', 'by chance'))
        self.assertIn('the whole test again', way('blank machine', 'real bug'))
        self.assertIn('line 4 again', way('changed after `finish`'))

    def test_the_words_on_the_draft_are_changed_in_its_own_text(self):
        """release/notes/ can hold two marks where the draft has its install and removal lines, so that file never goes on it."""
        view, edit = [c for c in commands(part('The notes')) if 'gh release' in c]
        self.assertRegex(view, rf'^ck-owner gh release view v0\.9\.0 -R {APP} --json body --jq \.body > \S+$')
        self.assertEqual(edit, f'ck-owner gh release edit v0.9.0 -R {APP} --notes-file {view.split()[-1]}')

    def test_the_old_way_is_gone(self):
        self.assertNotRegex(section(), r'six tests|[Nn]ot proved yet|push origin main|push -f|git tag|--draft=false|gh pr create|gh pr merge')

    def steps(self):
        return re.split(r'^\d\. ', part("The lead's steps, in order"), flags=re.M)[1:]


if __name__ == '__main__':
    unittest.main()
