"""Tests for tools/brain/livepage (fake_check.py and livepage.py)."""

from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

LIVEPAGE_DIR = Path(__file__).resolve().parent
if str(LIVEPAGE_DIR) not in sys.path:
    sys.path.insert(0, str(LIVEPAGE_DIR))

import fake_check  # noqa: E402
import livepage  # noqa: E402


ISO_UTC_MS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


def _read_sse_events(resp: http.client.HTTPResponse, count: int) -> list[tuple[int, dict]]:
    """Read `count` SSE data events from an open HTTPResponse."""
    results: list[tuple[int, dict]] = []
    cur_id: int | None = None
    cur_data: list[str] = []
    while len(results) < count:
        raw = resp.fp.readline()
        if not raw:
            break
        line = raw.decode("utf-8").rstrip("\r\n")
        if line == "":
            if cur_data:
                assert cur_id is not None
                results.append((cur_id, json.loads("\n".join(cur_data))))
                cur_id = None
                cur_data = []
        elif line.startswith(":"):
            continue
        elif line.startswith("id: "):
            cur_id = int(line[4:])
        elif line.startswith("data: "):
            cur_data.append(line[6:])
    return results


class TestFakeCheck(unittest.TestCase):
    def test_covers_every_contract_event_and_edge_case(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = fake_check.write_fake_check(Path(td), speed=0, seed=1)
            lines = out.read_text(encoding="utf-8").splitlines()
            self.assertGreater(len(lines), 40)

            events = [json.loads(line) for line in lines]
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
            self.assertNotIn("send_threshold", events[0])  # with one, the page draws the two gates of before 0.9.6

            stages = {ev["name"] for ev in events if ev["type"] == "stage"}
            self.assertEqual(
                stages,
                {"reset", "titles", "long film", "distributor stopped", "old list", "ending"},
            )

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

            show_steps = {ev["step"] for ev in events if ev["type"] == "show_step"}
            self.assertEqual(
                show_steps,
                {"list", "pause", "press", "video", "watch", "skip", "done"},
            )

            dropped_steps = {
                ev["step"] for ev in events if ev["type"] == "copy" and ev.get("state") == "no"
            }
            self.assertEqual(
                dropped_steps,
                {"nzb", "health", "gate", "altmount", "playing"},
            )

            end_results = {ev["result"] for ev in events if ev["type"] == "show_end"}
            self.assertEqual(end_results, {"right video", "nothing to show", "fail"})

            active: set[str] = set()
            max_concurrent = 0
            for ev in events:
                if ev["type"] == "show":
                    active.add(ev["show"])
                    max_concurrent = max(max_concurrent, len(active))
                elif ev["type"] == "show_end":
                    active.discard(ev["show"])
            self.assertGreaterEqual(max_concurrent, 2)

            dist_states = [ev["state"] for ev in events if ev["type"] == "distributor"]
            self.assertIn("running", dist_states)
            self.assertIn("stopped by the check", dist_states)
            self.assertIn("back", dist_states)
            self.assertTrue(
                any(ev["type"] == "connections" and ev["open"] is None for ev in events)
            )

            feat_results = {ev["result"] for ev in events if ev["type"] == "feature"}
            self.assertEqual(feat_results, {"worked", "failed", "never came up"})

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

            fails = [ev for ev in events if ev["type"] == "fail"]
            self.assertTrue(any(ev["show"] is not None for ev in fails))
            self.assertTrue(any(ev["show"] is None for ev in fails))

            check_ev = next(ev for ev in events if ev["type"] == "check")
            self.assertIs(check_ev.get("head_start"), True)
            self.assertEqual(check_ev["planned"], 19)
            shows = [ev for ev in events if ev["type"] == "show"]
            self.assertEqual(len(shows), 19)

            pause_ms_values = {
                ev["ms"] for ev in events if ev["type"] == "show_step" and ev["step"] == "pause"
            }
            self.assertEqual(pause_ms_values, {0, 1000, 3000, 5000})

            long_film_ends = [
                ev
                for ev in events
                if ev["type"] == "show_end" and ev["show"] == "show-16"
            ]
            self.assertEqual(len(long_film_ends), 1)
            self.assertIn("Lowest buffer:", long_film_ends[0]["why"])
            self.assertIn("Peak: 96 / 100 connections", long_film_ends[0]["why"])

    def test_seed_is_deterministic(self) -> None:
        s1 = fake_check.build_script(seed=7)
        s2 = fake_check.build_script(seed=7)
        s3 = fake_check.build_script(seed=8)
        self.assertEqual(s1, s2)
        self.assertNotEqual(s1, s3)


class TestLivePageServer(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.server = livepage.LivePageServer(self.folder, port=0)
        self.host, self.port = self.server.server_address
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.tmp.cleanup()

    def test_binds_loopback_and_serves_page(self) -> None:
        self.assertEqual(self.host, "127.0.0.1")
        conn = http.client.HTTPConnection(self.host, self.port, timeout=3)
        try:
            conn.request("GET", "/")
            resp = conn.getresponse()
            body = resp.read().decode("utf-8")
            self.assertEqual(resp.status, 200)
            self.assertIn("text/html", resp.getheader("Content-Type", ""))
            self.assertIn('id="livepage-data"', body)
        finally:
            conn.close()

    def test_starts_before_file_exists_and_streams_appended_lines(self) -> None:
        jsonl = self.folder / "live.jsonl"
        self.assertFalse(jsonl.exists())

        conn = http.client.HTTPConnection(self.host, self.port, timeout=5)
        try:
            conn.request("GET", "/events")
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            self.assertIn("text/event-stream", resp.getheader("Content-Type", ""))

            # Write line 1 after the SSE stream is already open
            ev1 = {"n": 1, "t": "2026-12-17T10:00:00.000Z", "type": "stage", "name": "reset", "say": "Starting"}
            jsonl.write_text(json.dumps(ev1) + "\n", encoding="utf-8")

            got1 = _read_sse_events(resp, 1)
            self.assertEqual(got1, [(1, ev1)])

            # Append a partial line, then finish it, and measure arrival latency
            ev2 = {"n": 2, "t": "2026-12-17T10:00:01.000Z", "type": "viewer", "say": "Browsing"}
            raw2 = json.dumps(ev2)
            with jsonl.open("a", encoding="utf-8") as fh:
                fh.write(raw2[:10])
                fh.flush()
                time.sleep(0.12)
                t_written = time.monotonic()
                fh.write(raw2[10:] + "\n")
                fh.flush()

            got2 = _read_sse_events(resp, 1)
            elapsed_ms = (time.monotonic() - t_written) * 1000.0
            self.assertEqual(got2, [(2, ev2)])
            self.assertLess(elapsed_ms, 250.0)
        finally:
            conn.close()

    def test_last_event_id_resumes_strictly_after_given_line(self) -> None:
        jsonl = self.folder / "live.jsonl"
        events = [
            {"n": i, "t": f"2026-12-17T10:00:0{i}.000Z", "type": "viewer", "say": f"step {i}"}
            for i in range(1, 6)
        ]
        jsonl.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")

        conn = http.client.HTTPConnection(self.host, self.port, timeout=5)
        try:
            conn.request("GET", "/events", headers={"Last-Event-ID": "3"})
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            got = _read_sse_events(resp, 2)
            self.assertEqual(got, [(4, events[3]), (5, events[4])])
        finally:
            conn.close()


class TestTheServerEndsItself(unittest.TestCase):
    """The server as serve_forever wakes it, on a clock the test moves, over a link to a check's folder, as a check is served."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.link = self.root / "current"
        self.now = 1000.0
        clock = mock.patch.object(livepage, "_now", lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def serve(self) -> None:
        self.server = livepage.LivePageServer(self.link, port=0)
        self.addCleanup(self.server.server_close)
        self.server.shutdown = lambda: None  # it waits for serve_forever, which does not run here
        self.up_after(0)

    def look_after(self, seconds: float) -> bool:
        """Whether the server is still up when it looks again this much later."""
        self.now += seconds
        self.server.service_actions()
        return not self.server.stop_event.is_set()

    def up_after(self, seconds: float) -> None:
        self.assertTrue(self.look_after(seconds), "it ended too soon")

    def ends_after(self, seconds: float) -> None:
        self.up_after(seconds - 1)
        self.assertFalse(self.look_after(1), "it did not end")

    def check(self, name: str, *types: str) -> None:
        """A check's folder with one line of each type (no file without any), the link pointed at it."""
        (self.root / name).mkdir()
        if types:
            self.write(name, *types)
        fresh = self.root / "fresh"
        fresh.symlink_to(self.root / name)
        fresh.replace(self.link)

    def write(self, name: str, *types: str) -> None:
        with (self.root / name / "live.jsonl").open("a", encoding="utf-8") as fh:
            for kind in types:
                fh.write(json.dumps({"n": 1, "t": "2026-12-18T10:00:00.000Z", "type": kind}) + "\n")

    def test_a_minute_after_the_checks_end(self) -> None:
        self.check("one", "check")
        self.serve()
        self.up_after(600)
        self.write("one", "end")
        self.up_after(0)
        self.ends_after(60)

    def test_a_check_that_never_started(self) -> None:
        self.serve()
        self.ends_after(3600)

    def test_a_check_that_died_without_an_end(self) -> None:
        self.check("one", "check")
        self.serve()
        self.up_after(3000)
        self.write("one", "stage")
        self.up_after(0)
        self.ends_after(3600)

    def test_an_end_line_half_written_is_no_end_yet(self) -> None:
        self.check("one", "check")
        self.serve()
        with (self.root / "one" / "live.jsonl").open("a", encoding="utf-8") as fh:
            fh.write('{"type": "end"}')
            fh.flush()
            self.up_after(0)
            self.up_after(100)
            fh.write("\n")
        self.up_after(0)
        self.ends_after(60)

    def test_another_check_on_the_same_page_keeps_it_up(self) -> None:
        self.check("one", "check", "end")
        self.serve()
        self.up_after(40)
        self.check("two")  # its folder is there up to half a minute before its first line
        self.up_after(0)
        self.up_after(34)
        self.write("two", "check")
        self.up_after(0)
        self.up_after(600)
        self.write("two", "end")
        self.up_after(0)
        self.ends_after(60)

    def test_a_finished_check_served_later_stays_up_as_long(self) -> None:
        self.check("one", "check", "end")
        long_ago = time.time() - 7200
        os.utime(self.root / "one" / "live.jsonl", (long_ago, long_ago))
        self.serve()
        self.ends_after(60)

    def test_a_page_still_open_does_not_hold_it(self) -> None:
        self.check("one", "check")
        server = livepage.LivePageServer(self.link, port=0)
        self.addCleanup(server.server_close)
        serving = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        serving.start()
        conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=20)
        self.addCleanup(conn.close)
        conn.request("GET", "/events")
        resp = conn.getresponse()
        self.assertEqual([ev["type"] for _, ev in _read_sse_events(resp, 1)], ["check"])
        self.write("one", "end")
        self.assertEqual([ev["type"] for _, ev in _read_sse_events(resp, 1)], ["end"])
        give_up = time.monotonic() + 20
        while serving.is_alive() and time.monotonic() < give_up:
            self.now += 60
            serving.join(timeout=0.1)
        self.assertFalse(serving.is_alive(), "it never ended")

    def test_the_command_ends_by_itself_with_exit_0(self) -> None:
        self.check("one", "check", "end")
        # The command as it is run, its minute cut to a second.
        res = subprocess.run(
            [sys.executable, "-I", "-c",
             "import sys; sys.path.insert(0, sys.argv[1]); import livepage; livepage.AFTER_END_SECONDS = 1;"
             "sys.exit(livepage.main(['serve', sys.argv[2], '--port', '0']))",
             str(LIVEPAGE_DIR), str(self.link)],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual((res.returncode, res.stderr), (0, ""))


class TestArticleBuilder(unittest.TestCase):
    def test_article_embeds_and_escapes_script_tag_and_line_separators(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            tricky_title = "Tricky </script><img src=x onerror=1> \u2028 line \u2029 end"
            events = [
                {"n": 1, "t": "2026-12-17T10:00:00.000Z", "type": "check", "kind": "quick check", "version": "0.1", "planned": 1, "plan_connections": 10, "gate_threshold": 750, "features": []},
                {"n": 2, "t": "2026-12-17T10:00:01.000Z", "type": "show", "show": "s1", "title": tricky_title, "kind": "film", "role": "title"},
            ]
            (folder / "live.jsonl").write_text(
                "\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n",
                encoding="utf-8",
            )

            out_html = folder / "out" / "report.html"
            res = subprocess.run(
                [sys.executable, "-I", str(LIVEPAGE_DIR / "livepage.py"), "article", str(folder), str(out_html)],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0)
            html = out_html.read_text(encoding="utf-8")

            # Extract the embedded JSON block
            m = re.search(
                r'<script id="livepage-data" type="application/json">(.*?)</script>',
                html,
                re.DOTALL,
            )
            self.assertIsNotNone(m)
            assert m is not None
            embedded = m.group(1)

            # Must not contain raw <, U+2028, or U+2029 inside embedded JSON
            self.assertNotIn("<", embedded)
            self.assertNotIn("\u2028", embedded)
            self.assertNotIn("\u2029", embedded)
            self.assertIn(r"\u003c/script>", embedded)
            self.assertIn(r"\u2028", embedded)
            self.assertIn(r"\u2029", embedded)

            # JSON.parse recovers exact original values
            parsed = json.loads(embedded)
            self.assertEqual(parsed, events)
            self.assertEqual(parsed[1]["title"], tricky_title)

            # Self-contained: no external script/stylesheet URLs
            self.assertNotRegex(html, r'(?i)<(script|link)\b[^>]*(src|href)\s*=\s*["\']https?://')

    def test_article_from_fake_check_contains_all_events(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            fake_check.write_fake_check(folder, speed=0, seed=3)
            out_html = folder / "article.html"
            livepage.write_article(folder, out_html)
            html = out_html.read_text(encoding="utf-8")
            m = re.search(
                r'<script id="livepage-data" type="application/json">(.*?)</script>',
                html,
                re.DOTALL,
            )
            self.assertIsNotNone(m)
            assert m is not None
            embedded = m.group(1)
            self.assertNotIn("<", embedded)
            parsed = json.loads(embedded)
            expected_count = len((folder / "live.jsonl").read_text(encoding="utf-8").splitlines())
            self.assertEqual(len(parsed), expected_count)
            self.assertTrue(any("</script>" in ev.get("title", "") for ev in parsed if ev["type"] == "show"))

    def test_article_with_head_start_false(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            events = [
                {
                    "n": 1,
                    "t": "2026-12-17T10:00:00.000Z",
                    "type": "check",
                    "kind": "full check",
                    "version": "0.6.0",
                    "planned": 1,
                    "plan_connections": 100,
                    "gate_threshold": 750,
                    "head_start": False,
                    "features": [],
                },
                {
                    "n": 2,
                    "t": "2026-12-17T10:00:01.000Z",
                    "type": "show",
                    "show": "s1",
                    "title": "Solo Film (2025)",
                    "kind": "film",
                    "role": "title",
                },
                {
                    "n": 3,
                    "t": "2026-12-17T10:00:02.000Z",
                    "type": "show_step",
                    "show": "s1",
                    "step": "pause",
                    "ms": 0,
                },
                {
                    "n": 4,
                    "t": "2026-12-17T10:00:05.000Z",
                    "type": "end",
                    "verdict": "pass",
                    "headline": "1 of 1 videos played",
                    "seconds": 5,
                },
            ]
            (folder / "live.jsonl").write_text(
                "\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n",
                encoding="utf-8",
            )

            out_html = folder / "no-head-start.html"
            livepage.write_article(folder, out_html)
            html = out_html.read_text(encoding="utf-8")

            m = re.search(
                r'<script id="livepage-data" type="application/json">(.*?)</script>',
                html,
                re.DOTALL,
            )
            self.assertIsNotNone(m)
            assert m is not None
            parsed = json.loads(m.group(1))
            self.assertEqual(parsed, events)
            self.assertIs(parsed[0]["head_start"], False)
            self.assertIn("(no Ambush)", html)
            self.assertNotRegex(html, r'(?i)<(script|link)\b[^>]*(src|href)\s*=\s*["\']https?://')


if __name__ == "__main__":
    unittest.main()
