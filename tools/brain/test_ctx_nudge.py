"""Tests for ctx_nudge.py, the lead's hook that tells it to stop reading at 60k and nudges a hand-off from 120k.

Each test writes a fake transcript and feeds the hook the Stop payload Claude Code sends (fields seen in a live run of
2.1.335: session_id, transcript_path, cwd, stop_hook_active, background_tasks), a UserPromptSubmit one or a PostToolUse one, with HOME in a
temporary folder and a made-up herdr that answers `pane get` as herdr does (captured 2026-12-06).

    python3 -I -m unittest discover -s tools/brain -p 'test_ctx_nudge.py'
"""
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
import unittest.mock

import ctx_nudge


def usage(total, sidechain=False):
    """One assistant transcript line whose context is `total` tokens (split as Claude Code splits it)."""
    return {'type': 'assistant', 'isSidechain': sidechain,
            'message': {'usage': {'input_tokens': 2, 'cache_read_input_tokens': total - 1002,
                                  'cache_creation_input_tokens': 1000, 'output_tokens': 50}}}


FAKE_HERDR = '''#!/usr/bin/env python3
import json, os, sys
if sys.argv[1:] != ['pane', 'get', 'w7:p6B']:
    sys.exit(2)
pane = {'agent': 'claude', 'pane_id': 'w7:p6B'}
if os.path.exists(os.environ['FAKE_QUESTION']):  # kf-ask's token; a pane without one has no "tokens"
    pane['tokens'] = {'ask': open(os.environ['FAKE_QUESTION']).read()}
print(json.dumps({'id': 'cli:pane:get', 'result': {'pane': pane, 'type': 'pane_info'}}))
'''


class NudgeCase(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='ctx-nudge-home-')
        self.addCleanup(shutil.rmtree, self.home, True)
        self.question = os.path.join(self.home, 'question')
        herdr = os.path.join(self.home, 'herdr')
        with open(herdr, 'w') as f:
            f.write(FAKE_HERDR)
        os.chmod(herdr, 0o755)
        env = unittest.mock.patch.dict(os.environ, {'HOME': self.home, 'HERDR_PANE_ID': 'w7:p6B', 'HERDR_BIN_PATH': herdr,
                                                    'FAKE_QUESTION': self.question})
        env.start()
        self.addCleanup(env.stop)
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


class NudgeTest(NudgeCase):
    def test_under_120k_it_lets_the_session_stop(self):
        self.assertEqual(self.stop(119_000), (0, None))

    def test_past_120k_it_blocks_once_with_the_size_and_resume_md(self):
        code, out = self.stop(121_500)
        self.assertEqual(code, 0)
        self.assertEqual(out['decision'], 'block')
        self.assertIn('121k', out['reason'])
        self.assertIn("resume.md", out['reason'])
        self.assertIn("Fresh session", out['reason'])
        self.assertIn("Never at", out['reason'])

    def test_it_blocks_once_per_40k_step(self):
        self.assertIsNotNone(self.stop(125_000)[1])
        self.assertIsNone(self.stop(140_000)[1])
        self.assertIsNone(self.stop(159_000)[1])
        self.assertIsNotNone(self.stop(161_000)[1])
        self.assertIsNone(self.stop(170_000)[1])

    def test_a_jump_over_two_steps_nudges_once(self):
        self.assertIsNotNone(self.stop(125_000)[1])
        self.assertIsNotNone(self.stop(205_000)[1])
        self.assertIsNone(self.stop(210_000)[1])

    def test_after_a_compaction_it_nudges_again_when_it_grows_back(self):
        self.assertIsNotNone(self.stop(125_000)[1])
        self.assertIsNone(self.stop(60_000)[1])
        self.assertIsNotNone(self.stop(122_000)[1])

    def test_the_steps_are_kept_per_session(self):
        self.assertIsNotNone(self.stop(125_000)[1])
        self.assertIsNotNone(self.stop(125_000, session_id='s2')[1])
        self.assertTrue(os.path.isdir(os.path.join(self.home, '.cache', 'kf-ctx-nudge')))

    def test_a_second_stop_after_its_own_block_is_let_through(self):
        self.assertEqual(self.stop(125_000, stop_hook_active=True), (0, None))
        self.assertIsNotNone(self.stop(125_000)[1])

    def test_it_nudges_while_a_watcher_runs(self):
        self.assertIsNotNone(self.stop(125_000, background_tasks=[{'id': 'b1'}])[1])
        self.assertIsNone(self.stop(126_000, background_tasks=[{'id': 'b1'}])[1])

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

    def test_without_herdr_it_still_nudges(self):
        with unittest.mock.patch.dict(os.environ, {'HERDR_BIN_PATH': os.path.join(self.home, 'none')}):
            self.assertIsNotNone(self.stop(125_000)[1])

    def test_the_owners_answer_brings_the_reminder_again_in_the_same_step(self):
        self.assertIsNotNone(self.stop(229_000)[1])
        for _ in range(2):  # each answer, not only the first
            note = self.owner_types('no its not bad enough')
            self.assertIn('229k', note)
            self.assertIn('Fresh session', note)
            self.assertIn('Never at', note)

    def test_under_120k_the_owners_message_goes_alone(self):
        self.write(usage(119_000))
        self.assertNotIn('Fresh session', self.owner_types())  # the 60k line, once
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
        self.assertIn('Fresh session', self.owner_types())


if __name__ == '__main__':
    unittest.main()
