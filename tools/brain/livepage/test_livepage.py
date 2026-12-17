"""Tests for tools/brain/livepage (fake_check.py and livepage.py)."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

LIVEPAGE_DIR = Path(__file__).resolve().parent
if str(LIVEPAGE_DIR) not in sys.path:
    sys.path.insert(0, str(LIVEPAGE_DIR))

import fake_check  # noqa: E402


ISO_UTC_MS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


class TestFakeCheck(unittest.TestCase):
    def test_covers_every_contract_event_and_edge_case(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = fake_check.write_fake_check(Path(td), speed=0, seed=1)
            lines = out.read_text(encoding="utf-8").splitlines()
            self.assertGreater(len(lines), 40)

            events = [json.loads(line) for line in lines]
            # Sequential n and ISO UTC ms timestamp
            for i, ev in enumerate(events, start=1):
                self.assertEqual(ev["n"], i)
                self.assertRegex(ev["t"], ISO_UTC_MS_RE)

            types = {ev["type"] for ev in events}
            expected_types = {
                "check",
                "stage",
                "show",
                "show_step",
                "copy",
                "show_end",
                "connections",
                "distributor",
                "viewer",
                "feature",
                "fail",
                "indexers",
                "end",
            }
            self.assertEqual(types, expected_types)

            # Every stage
            stages = {ev["name"] for ev in events if ev["type"] == "stage"}
            self.assertEqual(
                stages,
                {"reset", "titles", "long film", "distributor stopped", "old list", "ending"},
            )

            # Every show role
            roles = {ev["role"] for ev in events if ev["type"] == "show"}
            self.assertEqual(
                roles,
                {
                    "title",
                    "next episode",
                    "stopped early",
                    "long film",
                    "second film",
                    "distributor stopped",
                    "old list",
                },
            )

            # Every show_step
            show_steps = {ev["step"] for ev in events if ev["type"] == "show_step"}
            self.assertEqual(
                show_steps,
                {"list", "pause", "press", "video", "watch", "skip", "done"},
            )

            # Copy dropped at every step
            dropped_steps = {
                ev["step"] for ev in events if ev["type"] == "copy" and ev.get("state") == "no"
            }
            self.assertEqual(
                dropped_steps,
                {"nzb", "health", "gate_send", "altmount", "gate_open", "playing"},
            )

            # All three show_end results
            end_results = {ev["result"] for ev in events if ev["type"] == "show_end"}
            self.assertEqual(end_results, {"right video", "nothing to show", "fail"})

            # Two videos active at once
            active: set[str] = set()
            max_concurrent = 0
            for ev in events:
                if ev["type"] == "show":
                    active.add(ev["show"])
                    max_concurrent = max(max_concurrent, len(active))
                elif ev["type"] == "show_end":
                    active.discard(ev["show"])
            self.assertGreaterEqual(max_concurrent, 2)

            # Distributor stopped and back + null open connections while stopped
            dist_states = [ev["state"] for ev in events if ev["type"] == "distributor"]
            self.assertIn("running", dist_states)
            self.assertIn("stopped by the check", dist_states)
            self.assertIn("back", dist_states)
            self.assertTrue(
                any(ev["type"] == "connections" and ev["open"] is None for ev in events)
            )

            # Feature results include worked, failed, never came up
            feat_results = {ev["result"] for ev in events if ev["type"] == "feature"}
            self.assertEqual(feat_results, {"worked", "failed", "never came up"})

            # Title holding </script> and very long names
            titles = [ev["title"] for ev in events if ev["type"] == "show"]
            self.assertTrue(any("</script>" in t for t in titles))
            self.assertTrue(any(len(t) > 90 for t in titles))
            copy_names = [ev["name"] for ev in events if ev["type"] == "copy"]
            self.assertTrue(any(len(c) > 100 for c in copy_names))
            indexer_names = [
                row["name"]
                for ev in events
                if ev["type"] == "indexers"
                for row in ev["rows"]
            ]
            self.assertTrue(any(len(n) > 50 for n in indexer_names))

            # Fail events cover both show and null
            fails = [ev for ev in events if ev["type"] == "fail"]
            self.assertTrue(any(ev["show"] is not None for ev in fails))
            self.assertTrue(any(ev["show"] is None for ev in fails))

    def test_seed_is_deterministic(self) -> None:
        s1 = fake_check.build_script(seed=7)
        s2 = fake_check.build_script(seed=7)
        s3 = fake_check.build_script(seed=8)
        self.assertEqual(s1, s2)
        self.assertNotEqual(s1, s3)


if __name__ == "__main__":
    unittest.main()
