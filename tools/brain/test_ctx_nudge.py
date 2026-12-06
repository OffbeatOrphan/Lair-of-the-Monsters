"""Tests for ctx_nudge.py, the lead's Stop hook that nudges a hand-off once its context is big.

Each test writes a fake transcript and feeds the hook the Stop payload Claude Code sends (fields seen in a live run of
2.1.335: session_id, transcript_path, cwd, stop_hook_active, background_tasks), with HOME in a temporary folder.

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


class NudgeCase(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='ctx-nudge-home-')
        self.addCleanup(shutil.rmtree, self.home, True)
        env = unittest.mock.patch.dict(os.environ, {'HOME': self.home})
        env.start()
        self.addCleanup(env.stop)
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
        payload = {'session_id': 's1', 'transcript_path': self.transcript, 'cwd': self.lead,
                   'hook_event_name': 'Stop', 'stop_hook_active': False, 'background_tasks': [], **fields}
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

    def test_it_waits_while_background_tasks_run(self):
        self.assertEqual(self.stop(125_000, background_tasks=[{'id': 'b1'}]), (0, None))
        self.assertIsNotNone(self.stop(125_000)[1])

    def test_only_the_main_checkout_is_nudged(self):
        for cwd in (os.path.join(self.home, 'code', 'KF-wt-note-split'), self.lead + '/tools', self.lead + '-x', ''):
            self.assertEqual(self.stop(125_000, cwd=cwd), (0, None), cwd)

    def test_a_bad_payload_never_stops_the_session(self):
        out = io.StringIO()
        with unittest.mock.patch('sys.stdin', io.StringIO('not json')), contextlib.redirect_stdout(out):
            self.assertEqual(ctx_nudge.main(), 0)
        self.assertEqual(out.getvalue(), '')


if __name__ == '__main__':
    unittest.main()
