"""Tests for ctx_nudge.py, the lead's hook that tells it to stop reading at 60k, and to compact or hand off from 100k (#673)."""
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


def usage(total, sidechain=False):
    return {'type': 'assistant', 'isSidechain': sidechain,
            'message': {'usage': {'input_tokens': 2, 'cache_read_input_tokens': total - 1002,
                                  'cache_creation_input_tokens': 1000, 'output_tokens': 50}}}


class NudgeCase(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='ctx-nudge-home-')
        self.addCleanup(shutil.rmtree, self.home, True)
        env = unittest.mock.patch.dict(os.environ, {'HOME': self.home})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop('KF_AGENT', None)
        self.lead = os.path.join(self.home, 'code', 'KaijuFlow')
        self.transcript = os.path.join(self.home, 'session.jsonl')

    def write(self, *lines):
        with open(self.transcript, 'w') as f:
            for line in lines:
                f.write(json.dumps(line) + '\n')

    def stop(self, tokens=None, **fields):
        if tokens is not None:
            self.write({'type': 'user', 'message': {'content': 'hi'}}, usage(tokens))
        return self.hook({'session_id': 's1', 'transcript_path': self.transcript, 'cwd': self.lead,
                          'hook_event_name': 'Stop', 'stop_hook_active': False, 'background_tasks': [], **fields})

    def owner_types(self, text='yes', **fields):
        code, out = self.hook({'session_id': 's1', 'transcript_path': self.transcript, 'cwd': self.lead,
                               'hook_event_name': 'UserPromptSubmit', 'prompt': text, **fields})
        self.assertEqual(code, 0)
        if out is None:
            return None
        self.assertEqual(list(out), ['hookSpecificOutput'])
        self.assertEqual(out['hookSpecificOutput']['hookEventName'], 'UserPromptSubmit')
        return out['hookSpecificOutput']['additionalContext']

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

    def test_antigravity_transcript_context_size_and_checkpoint_reset(self):
        self.write(
            {'type': 'PLANNER_RESPONSE', 'input_tokens': 5000, 'cache_read_tokens': 115_000, 'output_tokens': 200},
            {'type': 'GENERIC', 'content': 'ok'},
        )
        self.assertEqual(ctx_nudge.context_size(self.transcript), 120_000)
        self.write(
            {'type': 'PLANNER_RESPONSE', 'input_tokens': 5000, 'cache_read_tokens': 115_000},
            {'type': 'CHECKPOINT'},
            {'type': 'PLANNER_RESPONSE', 'input_tokens': 3000, 'cache_read_tokens': 20_000},
        )
        self.assertEqual(ctx_nudge.context_size(self.transcript), 23_000)

    def test_lead_recognizes_lair_of_the_monsters_checkout(self):
        lair = os.path.join(self.home, 'code', 'Lair-of-the-Monsters')
        self.assertTrue(ctx_nudge.is_lead({'cwd': lair}))
        self.assertTrue(ctx_nudge.is_lead({'cwd': self.lead}))
        self.assertFalse(ctx_nudge.is_lead({'cwd': os.path.join(self.home, 'code', 'KF-other')}))


class NudgeTest(NudgeCase):
    def test_under_100k_nothing_happens(self):
        self.assertEqual(self.stop(99_900), (0, None))

    def test_past_100k_it_asks_once_for_a_compact_or_a_hand_off_at_a_good_pause(self):
        code, out = self.stop(101_500)
        self.assertEqual((code, out['decision']), (0, 'block'))
        for words in ('101k', 'good pause', '/compact'):
            self.assertIn(words, out['reason'])
        self.assertIsNone(self.stop(120_000)[1])
        self.assertIsNone(self.stop(149_000)[1])

    def test_past_150k_it_asks_once_at_first_safe_moment(self):
        self.assertIsNotNone(self.stop(125_000)[1])
        said = self.stop(151_000)[1]['reason']
        self.assertIn('first safe moment', said)
        self.assertIn('/compact', said)
        self.assertIsNone(self.stop(152_000)[1])

    def test_a_compact_makes_the_session_small_at_once(self):
        self.assertIsNotNone(self.stop(125_000)[1])
        self.write(usage(125_000), {'type': 'system', 'subtype': 'compact_boundary'})
        self.assertEqual(self.stop(), (0, None))
        self.assertNotIn('/compact', self.owner_types() or '')
        self.assertIsNotNone(self.stop(102_000)[1])

    def test_a_second_stop_after_its_own_block_is_let_through(self):
        self.assertEqual(self.stop(125_000, stop_hook_active=True), (0, None))
        self.assertIsNotNone(self.stop(125_000)[1])

    def test_an_agent_started_with_kf_agent_env_is_never_nudged(self):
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

    def test_owner_message_past_100k_adds_compact_reminder(self):
        self.write(usage(129_000))
        note = self.owner_types('no its not bad enough')
        self.assertIn('129k', note)
        self.assertIn('/compact', note)


class ReadingTest(NudgeCase):
    def tool_ran(self, tokens=None, **fields):
        if tokens is not None:
            self.write(usage(tokens))
        code, out = self.hook({'session_id': 's1', 'transcript_path': self.transcript, 'cwd': self.lead,
                               'hook_event_name': 'PostToolUse', 'tool_name': 'Read', 'tool_input': {}, 'tool_response': {},
                               **fields})
        self.assertEqual(code, 0)
        if out is None:
            return None
        self.assertEqual(list(out), ['hookSpecificOutput'])
        self.assertEqual(out['hookSpecificOutput']['hookEventName'], 'PostToolUse')
        return out['hookSpecificOutput']['additionalContext']

    def test_past_60k_it_is_told_once_per_session(self):
        self.assertIsNone(self.tool_ran(59_900))
        note = self.tool_ran(61_500)
        self.assertIn('61k', note)
        self.assertIn('subagent', note)
        for tokens in (62_000, 119_000, 130_000, 40_000, 61_000):
            self.assertIsNone(self.tool_ran(tokens), tokens)
        self.assertIsNotNone(self.tool_ran(61_000, session_id='s2'))

    def test_without_a_tool_call_it_comes_with_the_owners_next_message(self):
        self.write(usage(65_000))
        self.assertIn('65k', self.owner_types())
        self.assertIsNone(self.owner_types())
        self.assertIsNone(self.tool_ran())


if __name__ == '__main__':
    unittest.main()
