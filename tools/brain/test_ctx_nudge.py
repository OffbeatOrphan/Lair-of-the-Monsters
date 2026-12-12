"""Tests for ctx_nudge.py, the lead's hook that tells it to stop reading at 60k, and to compact or hand off from 100k (#673).

Each test writes a fake transcript and feeds the hook the Stop payload Claude Code sends (fields seen in a live run of
2.1.335: session_id, transcript_path, cwd, stop_hook_active, background_tasks), a UserPromptSubmit one or a PostToolUse one, with HOME in a
temporary folder and a made-up herdr that answers `pane get` and `pane read` as herdr does (captured 2026-12-06).

    python3 -I -m unittest discover -s tools/brain -p 'test_ctx_nudge.py'
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

import ctx_nudge
import kf_compact
import kf_state


def usage(total, sidechain=False):
    """One assistant transcript line whose context is `total` tokens (split as Claude Code splits it)."""
    return {'type': 'assistant', 'isSidechain': sidechain,
            'message': {'usage': {'input_tokens': 2, 'cache_read_input_tokens': total - 1002,
                                  'cache_creation_input_tokens': 1000, 'output_tokens': 50}}}


FAKE_HERDR = '''#!/usr/bin/env python3
import json, os, sys
if sys.argv[1:] == ['pane', 'read', 'w7:p6B', '--source', 'visible', '--ansi']:
    typed = open(os.environ['FAKE_TYPED']).read() if os.path.exists(os.environ['FAKE_TYPED']) else ''
    sys.exit(print('output', '\u2500' * 40, '\u276f\xa0' + typed, '\u2500' * 40, '  footer', sep='\\r\\n'))
if sys.argv[1:] == ['agent', 'list']:
    sys.exit(print(json.dumps({'result': {'agents': []}})))
if sys.argv[1:] != ['pane', 'get', 'w7:p6B']:
    sys.exit(2)
pane = {'agent': 'claude', 'pane_id': 'w7:p6B', 'agent_status': 'working', 'agent_session': {'value': 's1'},
        'scroll': {'offset_from_bottom': 0}}
if os.path.exists(os.environ['FAKE_QUESTION']):  # kf-ask's token; a pane without one has no "tokens"
    pane['tokens'] = {'ask': open(os.environ['FAKE_QUESTION']).read()}
print(json.dumps({'id': 'cli:pane:get', 'result': {'pane': pane, 'type': 'pane_info'}}))
'''


class NudgeCase(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='ctx-nudge-home-')
        self.addCleanup(shutil.rmtree, self.home, True)
        self.question, self.typed = os.path.join(self.home, 'question'), os.path.join(self.home, 'typed')
        self.notes, self.proc = os.path.join(self.home, 'notes'), os.path.join(self.home, 'proc')
        herdr = os.path.join(self.home, 'herdr')
        with open(herdr, 'w') as f:
            f.write(FAKE_HERDR)
        os.chmod(herdr, 0o755)
        env = unittest.mock.patch.dict(os.environ, {'HOME': self.home, 'HERDR_PANE_ID': 'w7:p6B', 'HERDR_BIN_PATH': herdr,
                                                    'FAKE_QUESTION': self.question, 'FAKE_TYPED': self.typed,
                                                    'PATH': self.home + ':' + os.environ['PATH']})
        self.waiters = []
        for patch in (env, unittest.mock.patch.object(kf_state, 'NOTES', self.notes),
                      unittest.mock.patch.multiple(kf_compact, KEEP=os.path.join(self.home, 'kept'), REPO=self.notes, PROC=self.proc,
                                                   launch_waiter=self.waiters.append)):
            patch.start()
            self.addCleanup(patch.stop)
        subprocess.run(['git', 'init', '-q', self.notes], check=True)
        self.process('1', 'init')
        os.environ.pop('KF_AGENT', None)  # these tests may themselves run in an agent kf-agent started
        self.lead = os.path.join(self.home, 'code', 'KaijuFlow')
        self.transcript = os.path.join(self.home, 'session.jsonl')

    def write(self, *lines):
        with open(self.transcript, 'w') as f:
            for line in lines:
                f.write(json.dumps(line) + '\n')

    def stop(self, tokens=None, **fields):
        """Run the hook as Claude Code does: (exit code, the JSON it printed or None)."""
        if tokens is not None:
            self.write({'type': 'user', 'message': {'content': 'hi'}}, usage(tokens))
        return self.hook({'session_id': 's1', 'transcript_path': self.transcript, 'cwd': self.lead,
                          'hook_event_name': 'Stop', 'stop_hook_active': False, 'background_tasks': [], **fields})

    def owner_types(self, text='yes', **fields):
        """The owner sends a message: what the hook adds for the lead to read, or None."""
        code, out = self.hook({'session_id': 's1', 'transcript_path': self.transcript, 'cwd': self.lead,
                               'hook_event_name': 'UserPromptSubmit', 'prompt': text, **fields})
        self.assertEqual(code, 0)
        if out is None:
            return None
        self.assertEqual(list(out), ['hookSpecificOutput'])  # a "decision" here would refuse the owner's message
        self.assertEqual(out['hookSpecificOutput']['hookEventName'], 'UserPromptSubmit')
        return out['hookSpecificOutput']['additionalContext']

    def process(self, pid, *argv):
        os.makedirs(os.path.join(self.proc, pid), exist_ok=True)
        with open(os.path.join(self.proc, pid, 'cmdline'), 'w') as f:
            f.write('\0'.join(argv) + '\0')

    def leads(self, ticket=664, **now):
        """The session says what it leads (kf-now), and has a lead file."""
        for name, text in ((f'leads/{ticket}.md', '# Lead'), ('now/w7_p6B.json', json.dumps({'ticket': ticket, **now}))):
            os.makedirs(os.path.dirname(os.path.join(self.notes, name)), exist_ok=True)
            with open(os.path.join(self.notes, name), 'w') as f:
                f.write(text)

    def ask(self, text='❓ Was it bad enough?'):
        with open(self.question, 'w') as f:
            f.write(text)

    def hook(self, payload):
        out = io.StringIO()
        with unittest.mock.patch('sys.stdin', io.StringIO(json.dumps(payload))), contextlib.redirect_stdout(out):
            code = ctx_nudge.main()
        return code, (json.loads(out.getvalue()) if out.getvalue().strip() else None)


class ContextSizeTest(NudgeCase):
    def test_the_last_assistant_usage_is_the_context(self):
        self.write(usage(50_000), {'type': 'user'}, usage(130_000), {'type': 'system'})
        self.assertEqual(ctx_nudge.context_size(self.transcript), 130_000)

    def test_a_subagent_line_in_the_transcript_is_not_the_lead_context(self):
        self.write(usage(130_000), usage(9_000, sidechain=True))
        self.assertEqual(ctx_nudge.context_size(self.transcript), 130_000)

    def test_a_missing_transcript_is_zero(self):
        self.assertEqual(ctx_nudge.context_size(os.path.join(self.home, 'none.jsonl')), 0)


    def test_a_session_can_ask_its_own_size(self):
        folder = os.path.join(self.home, '.claude', 'projects', '-a-worktree')
        os.makedirs(folder)
        self.write(usage(210_000))
        shutil.copy(self.transcript, os.path.join(folder, 'mine.jsonl'))

        def size(**session):
            env = {k: v for k, v in os.environ.items() if k != 'CLAUDE_CODE_SESSION_ID'} | {'HOME': self.home} | session
            return subprocess.run([sys.executable, '-I', ctx_nudge.__file__, 'size'], env=env, stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True).stdout.strip()
        self.assertEqual(size(CLAUDE_CODE_SESSION_ID='mine'), '210000')
        self.assertEqual(size(CLAUDE_CODE_SESSION_ID='other'), 'unknown')
        self.assertEqual(size(), 'unknown')


class NudgeTest(NudgeCase):
    def test_under_100k_nothing_happens(self):
        self.ask()
        self.assertEqual(self.stop(99_900), (0, None))
        os.remove(self.question)
        self.assertEqual(self.stop(99_900), (0, None))
        self.assertEqual(self.waiters, [])

    def test_past_100k_it_asks_once_for_a_compact_or_a_hand_off_at_a_good_pause(self):
        code, out = self.stop(101_500)
        self.assertEqual((code, out['decision']), (0, 'block'))
        for words in ('101k', 'good pause', 'kf-compact <ticket>', 'kf-next', 'resume.md', 'a plan already gives the go'):
            self.assertIn(words, out['reason'])
        self.assertIsNone(self.stop(120_000)[1])
        self.assertIsNone(self.stop(149_000)[1])

    def test_past_150k_a_lead_is_asked_at_every_safe_stop_until_it_is_smaller(self):
        self.leads(664)
        self.assertIsNotNone(self.stop(125_000)[1])
        for tokens in (150_500, 151_000):
            said = self.stop(tokens)[1]['reason']
            self.assertIn('kf-compact 664', said)
            self.assertIn('first safe moment', said)

    def test_past_150k_a_session_without_a_lead_file_is_asked_once(self):
        self.assertIsNotNone(self.stop(125_000)[1])
        self.assertIsNotNone(self.stop(151_000)[1])
        self.assertIsNone(self.stop(152_000)[1])

    def test_a_compact_makes_the_session_small_at_once(self):
        # the transcript goes on in the same file: the last reply in it is from before the compact
        self.assertIsNotNone(self.stop(125_000)[1])
        self.write(usage(125_000), {'type': 'system', 'subtype': 'compact_boundary'})
        self.assertEqual(self.stop(), (0, None))
        self.assertNotIn('kf-compact', self.owner_types() or '')
        self.assertIsNotNone(self.stop(102_000)[1])  # and asked again when it grows back

    def test_the_asks_are_kept_per_session(self):
        self.assertIsNotNone(self.stop(125_000)[1])
        self.assertTrue(os.path.exists(os.path.join(self.home, '.cache', 'kf-ctx-nudge', 's1')))

    def test_a_second_stop_after_its_own_block_is_let_through(self):
        self.assertEqual(self.stop(125_000, stop_hook_active=True), (0, None))
        self.assertIsNotNone(self.stop(125_000)[1])

    def test_it_asks_while_a_watcher_runs(self):
        self.assertIsNotNone(self.stop(125_000, background_tasks=[{'id': 'b1'}])[1])

    def test_it_waits_while_a_check_or_a_merge_runs_or_the_owner_types(self):
        self.leads()

        def typing():
            with open(self.typed, 'w') as f:
                f.write('wait, I want')
        for start, end in ((lambda: self.process('7', 'python3', '-I', 'tools/brain/brainrun.py', 'check', '--quick'),
                            lambda: shutil.rmtree(os.path.join(self.proc, '7'))),
                           (lambda: self.process('7', 'gh', 'pr', 'merge', '675'), lambda: shutil.rmtree(os.path.join(self.proc, '7'))),
                           (typing, lambda: os.remove(self.typed))):
            start()
            self.assertEqual(self.stop(125_000), (0, None))
            self.assertEqual(self.stop(155_000), (0, None))
            end()
            self.assertIsNotNone(self.stop(155_000)[1])
            self.assertIsNone(self.stop(40_000)[1])

    def test_no_second_ask_while_its_compact_is_on_its_way(self):
        self.leads()
        home = os.path.join(self.home, 'kept', 's1')
        os.makedirs(home)
        with kf_compact.locked(home, 'lock'):
            self.assertEqual(self.stop(155_000), (0, None))
        self.assertIsNotNone(self.stop(155_000)[1])

    def test_an_agent_kf_agent_started_is_never_nudged(self):
        with unittest.mock.patch.dict(os.environ, {'KF_AGENT': 'retro-F'}):
            self.assertEqual(self.stop(125_000), (0, None))
            self.assertIsNone(self.owner_types())

    def test_only_the_main_checkout_is_nudged(self):
        for cwd in (os.path.join(self.home, 'code', 'KF-wt-note-split'), self.lead + '/tools', self.lead + '-x', ''):
            self.assertEqual(self.stop(125_000, cwd=cwd), (0, None), cwd)

    def test_a_bad_payload_never_stops_the_session(self):
        out = io.StringIO()
        with unittest.mock.patch('sys.stdin', io.StringIO('not json')), contextlib.redirect_stdout(out):
            self.assertEqual(ctx_nudge.main(), 0)
        self.assertEqual(out.getvalue(), '')


class OpenQuestionTest(NudgeCase):
    """An open question to the owner is never cut off, and the lead is reminded again once it is answered."""

    def test_the_nudge_waits_while_a_question_is_open_and_comes_once_it_is_cleared(self):
        self.ask()
        self.assertEqual(self.stop(125_000), (0, None))
        self.assertEqual(self.stop(170_000), (0, None))
        os.remove(self.question)
        self.assertIsNotNone(self.stop(171_000)[1])
        self.assertIsNone(self.stop(172_000)[1])

    def test_the_nudge_says_to_put_an_open_question_again(self):
        # a question in the chat without kf-ask: the hook cannot see it, so its words must keep it
        self.assertIn('question', self.stop(125_000)[1]['reason'])

    def test_when_herdr_cannot_say_it_does_nothing(self):
        with unittest.mock.patch.dict(os.environ, {'HERDR_BIN_PATH': os.path.join(self.home, 'none')}):
            self.assertEqual(self.stop(125_000), (0, None))
        self.assertIsNotNone(self.stop(125_000)[1])

    def test_past_100k_an_open_question_starts_the_wait_for_the_owner(self):
        self.ask()
        self.assertEqual(self.stop(125_000, stop_hook_active=True), (0, None))
        self.assertEqual([(w['session'], w['pane'], w['transcript']) for w in self.waiters], [('s1', 'w7:p6B', self.transcript)])
        os.remove(self.question)
        self.leads(waits_on='owner')
        self.assertEqual(self.stop(125_000), (0, None))
        self.assertEqual(len(self.waiters), 2)

    def test_no_wait_is_started_for_a_helper(self):
        self.ask()
        with unittest.mock.patch.dict(os.environ, {'KF_AGENT': 'b1'}):
            self.stop(125_000)
        self.assertEqual(self.waiters, [])

    def test_a_tools_own_message_goes_alone(self):
        self.write(usage(125_000))
        for text in ('kf-compact: no answer for 50 minutes', 'kf-close-panes: fix-812 has words for the owner.'):
            sent = os.path.join(kf_compact.KEEP, 'session', 'sent')
            os.makedirs(os.path.dirname(sent), exist_ok=True)
            with open(sent, 'w') as f:
                f.write(text.replace(' ', '') + '\n')
            self.assertIsNone(self.owner_types(text))
            self.assertIsNotNone(self.owner_types(text + ' no, make it blue'))  # the owner's words got into it

    def test_the_owners_answer_brings_the_reminder_again_in_the_same_step(self):
        self.assertIsNotNone(self.stop(129_000)[1])
        for _ in range(2):  # each answer, not only the first
            note = self.owner_types('no its not bad enough')
            self.assertIn('129k', note)
            self.assertIn('kf-compact', note)
            self.assertIn('Never at', note)

    def test_under_100k_the_owners_message_goes_alone(self):
        self.write(usage(99_000))
        self.assertNotIn('kf-compact', self.owner_types())  # the 60k line, once
        self.assertIsNone(self.owner_types())

    def test_a_message_outside_the_main_checkout_goes_alone(self):
        self.write(usage(229_000))
        self.assertIsNone(self.owner_types(cwd=os.path.join(self.home, 'code', 'KF-wt-618')))

    def test_the_owners_message_does_not_use_up_the_nudge(self):
        self.write(usage(125_000))
        self.assertIsNotNone(self.owner_types())
        self.assertIsNotNone(self.stop(126_000)[1])


class ReadingTest(NudgeCase):
    """Past 60k a lead is told once, in the middle of its turn, to stop reading and send a helper (#668)."""

    def tool_ran(self, tokens=None, **fields):
        """A tool call of the session's ended: what the hook adds for the lead to read, or None."""
        if tokens is not None:
            self.write(usage(tokens))
        code, out = self.hook({'session_id': 's1', 'transcript_path': self.transcript, 'cwd': self.lead,
                               'hook_event_name': 'PostToolUse', 'tool_name': 'Read', 'tool_input': {}, 'tool_response': {},
                               **fields})
        self.assertEqual(code, 0)
        if out is None:
            return None
        self.assertEqual(list(out), ['hookSpecificOutput'])  # a "decision" here would read as a failed tool
        self.assertEqual(out['hookSpecificOutput']['hookEventName'], 'PostToolUse')
        return out['hookSpecificOutput']['additionalContext']

    def test_past_60k_it_is_told_once_per_session(self):
        self.assertIsNone(self.tool_ran(59_900))
        note = self.tool_ran(61_500)
        self.assertIn('61k', note)
        self.assertIn('kf-agent', note)
        for tokens in (62_000, 119_000, 130_000, 40_000, 61_000):  # nor after a compaction
            self.assertIsNone(self.tool_ran(tokens), tokens)
        self.assertIsNotNone(self.tool_ran(61_000, session_id='s2'))

    def test_helpers_are_never_told_and_do_not_use_it_up(self):
        with unittest.mock.patch.dict(os.environ, {'KF_AGENT': 'b664-668'}):
            self.assertIsNone(self.tool_ran(90_000))
        self.assertIsNone(self.tool_ran(90_000, cwd=os.path.join(self.home, 'code', 'KF-wt-664-668')))
        self.assertIsNone(self.tool_ran(90_000, agent_id='a1b2', agent_type='Explore'))  # a subagent inside the lead
        self.assertIsNotNone(self.tool_ran(90_000))

    def test_without_a_tool_call_it_comes_with_the_owners_next_message(self):
        self.write(usage(65_000))
        self.assertIn('65k', self.owner_types())
        self.assertIsNone(self.owner_types())
        self.assertIsNone(self.tool_ran())

    def test_it_leaves_the_hand_off_nudge_alone(self):
        self.assertEqual(self.stop(65_000), (0, None))  # a stop is never blocked for it
        self.assertIsNotNone(self.tool_ran(125_000))
        self.assertIsNotNone(self.stop(125_000)[1])
        self.assertIn('kf-compact', self.owner_types())


if __name__ == '__main__':
    unittest.main()
