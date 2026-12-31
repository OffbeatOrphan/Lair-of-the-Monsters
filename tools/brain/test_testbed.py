"""Tests for testbed.py (reset and emptiness check of the test copies), run in CI with no Docker.

    python3 -I -m unittest discover -s tools/brain -p 'test_*.py'

Seams: compose_cmd() (what may be run), reset() (what it does to config folders and containers)
and check_empty() (what counts as empty), all against fakes: a temp TEST_DIR, a recording
runner instead of Docker, and canned HTTP replies.
"""
import contextlib
import io
import os
import re
import sqlite3
import tempfile
import types
import unittest
from unittest import mock

import brainrun
import testbed

LIVE = ("usenet-ultimate", "nzbdav", "altmount-altmount-1", "ds-xml-proxy")
# the live services, and the test copies of the runs before #185, which nothing here sets up any more (#187)
NOT_TEST_SERVICES = ("usenet-ultimate", "altmount-altmount-1", "ds-xml-proxy", "altmount", "everything", "uu", "nzbdav",
                     "altmount-addon")


def make_altmount_db(path, queue=0, history=0, media=0):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        os.remove(path)
    db = sqlite3.connect(path)
    for t in ("import_queue", "import_history", "media_files", "file_health", "nzb_store_refs", "duplicate_lookup_catalog"):
        db.execute("create table %s (id integer)" % t)
    for t, n in (("import_queue", queue), ("import_history", history), ("media_files", media)):
        for i in range(n):
            db.execute("insert into %s values (?)" % t, (i,))
    db.commit()
    db.close()


def read(path):
    with open(path) as f:
        return f.read()


def write(path, text="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


class Bed:
    """A fake TEST_DIR: clean templates, dirty live-looking config folders."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "kaijuflow-test")
        d = self.dir
        # templates (clean)
        make_altmount_db(d + "/templates/altmount/altmount.db")
        write(d + "/templates/kaijuflow/healthy-nzbs.json", "{}")
        write(d + "/templates/kaijuflow/dead-nzbs.json", "{}")
        # dirty config folders
        c = d + "/altmount-kf/config"
        make_altmount_db(c + "/altmount.db", queue=2, history=4, media=3)
        write(c + "/altmount.db-wal")
        write(c + "/metadata/movies/item.meta")
        write(c + "/.nzbs/a/x.nzb")
        write(c + "/segment-cache/seg1")
        write(c + "/config.yaml", "webdav:\n    port: 8080\n    user: wu\n    password: wp\n    host: \"\"\n")
        write(d + "/config/healthy-nzbs.json", '{"a": 1}')
        write(d + "/config/dead-nzbs.json", '{"b": 2}')
        write(d + "/config/stats.json", "{}")
        write(d + "/config/play-sessions.json", '[{"sessionKey": "k:movie:tt1::"}]')
        write(d + "/config/search-memory.json", '{"tt1": {"name": "Frieren"}}')  # #387
        write(d + "/config/stream-links.jsonl", '{"ref": "a"}')  # #1126
        write(d + "/config/indexer-state.json", '{"indexers": {"drunkenslug": {"cooldownUntil": 9999999999999}}}')
        write(d + "/config/nzb-cache/a1b2.nzb", "<nzb/>")
        write(d + "/config/config.json", '{"keep": true}')
        write(d + "/config/reactor-catalog/f1.film")  # what the Yamata Reactor prepared and cached (#1317)
        write(d + "/config/reactor-cache/articles-1/block")
        # a stopped test copy of the runs before #185: nothing here touches it (#187)
        write(d + "/uu/config/healthy-nzbs.json", '{"a": 1}')

    def close(self):
        self.tmp.cleanup()


class Runner:
    def __init__(self, bed=None):
        self.calls, self.bed, self.found_database = [], bed, None

    def __call__(self, argv):
        self.calls.append(list(argv))
        if self.bed and 'up' in argv and argv[-1] == 'altmount-kf':  # AltMount makes its database when it finds none
            path = self.bed.dir + "/altmount-kf/config/altmount.db"
            self.found_database = os.path.exists(path)
            if not self.found_database:
                make_altmount_db(path)
        return 0


def http_empty(method, url, headers=None):
    return 207, '<D:multistatus><D:response><D:href>/webdav/</D:href></D:response></D:multistatus>'


class ComposeCmd(unittest.TestCase):
    def test_every_command_is_pinned_to_the_test_project_and_file(self):
        cmd = testbed.compose_cmd("/x/kaijuflow-test", "stop", "altmount-kf")
        self.assertEqual(cmd[:3], ["docker", "compose", "-p"])
        self.assertEqual(cmd[3], "kaijuflow-test")
        self.assertIn("-f", cmd)
        self.assertTrue(cmd[cmd.index("-f") + 1].endswith("tools/brain/compose.test.yaml"))
        self.assertEqual(cmd[-2:], ["stop", "altmount-kf"])

    def test_refuses_a_service_that_is_not_a_test_copy(self):
        for name in NOT_TEST_SERVICES:
            with self.assertRaises(ValueError):
                testbed.compose_cmd("/x/kaijuflow-test", "stop", name)

    def test_refuses_a_test_dir_that_is_not_the_test_folder(self):
        with self.assertRaises(ValueError):
            testbed.compose_cmd("~/usenet-stack", "stop", "altmount-kf")

    def test_compose_file_names_only_test_containers(self):
        text = read(testbed.COMPOSE_FILE)
        self.assertIn("name: kaijuflow-test", text)
        for live in LIVE:
            self.assertNotIn("container_name: %s\n" % live, text)
        for c in testbed.TEST_CONTAINERS:
            self.assertIn("container_name: %s\n" % c, text)

    def test_the_compose_file_sets_up_the_one_setup_alone(self):
        text = read(testbed.COMPOSE_FILE)
        self.assertEqual(sorted(testbed.TEST_CONTAINERS), ["altmount-kf-test", "kaijuflow-test"])
        self.assertEqual(text.count("container_name: "), len(testbed.TEST_CONTAINERS))


class Reset(unittest.TestCase):
    def setUp(self):
        self.bed = Bed()
        self.addCleanup(self.bed.close)

    def test_dirty_beds_fail_the_check(self):
        problems = testbed.check_empty(self.bed.dir, http=http_empty)
        text = "\n".join(problems)
        self.assertIn("altmount-kf", text)
        self.assertIn("kaijuflow", text)

    def test_reset_all_leaves_every_backend_empty(self):
        runner = Runner(self.bed)
        testbed.reset(self.bed.dir, runner=runner, wait=lambda s: None)
        self.assertEqual(testbed.check_empty(self.bed.dir, http=http_empty), [])

    def test_altmount_starts_with_no_database_as_on_a_new_install(self):
        runner = Runner(self.bed)  # so Codename: Kaiju can make its own user in it (#1006)
        testbed.reset(self.bed.dir, runner=runner, wait=lambda s: None)
        self.assertIs(runner.found_database, False)

    def test_reset_stops_each_service_before_touching_files_and_starts_it_after(self):
        runner = Runner()
        testbed.reset(self.bed.dir, sides=["altmount-kf"], runner=runner, wait=lambda s: None)
        verbs = [c[c.index("kaijuflow-test") + 1:] for c in runner.calls]
        flat = [v for v in verbs if v]
        self.assertTrue(any("stop" in v and "altmount-kf" in v for v in flat))
        self.assertTrue(any("up" in v and "altmount-kf" in v for v in flat))
        stop_i = next(i for i, c in enumerate(runner.calls) if "stop" in c)
        up_i = next(i for i, c in enumerate(runner.calls) if "up" in c)
        self.assertLess(stop_i, up_i)

    def test_reset_touches_only_the_named_side(self):
        runner = Runner(self.bed)
        testbed.reset(self.bed.dir, sides=["altmount-kf"], runner=runner, wait=lambda s: None)
        problems = "\n".join(testbed.check_empty(self.bed.dir, http=http_empty))
        self.assertNotIn("altmount-kf", problems)
        self.assertIn("kaijuflow", problems)
        for call in runner.calls:
            self.assertNotIn("kaijuflow", call)

    def test_reset_keeps_settings_and_login_files(self):
        testbed.reset(self.bed.dir, runner=Runner(self.bed), wait=lambda s: None)
        d = self.bed.dir
        self.assertIn("wu", read(d + "/altmount-kf/config/config.yaml"))
        self.assertEqual(read(d + "/config/config.json"), '{"keep": true}')

    def test_reset_clears_kaijuflows_health_and_dead_caches_and_stats_and_leaves_the_stopped_copies_alone(self):
        runner = Runner()
        testbed.reset(self.bed.dir, runner=runner, wait=lambda s: None)
        d = self.bed.dir
        self.assertEqual(read(d + "/config/healthy-nzbs.json"), "{}")
        self.assertEqual(read(d + "/config/dead-nzbs.json"), "{}")
        self.assertFalse(os.path.exists(d + "/config/stats.json"))
        self.assertFalse(os.path.exists(d + "/config/play-sessions.json"), "the Play entry's remembered plays go too (#190)")
        self.assertFalse(os.path.exists(d + "/config/search-memory.json"), "Search memory goes as Source memory does (#387)")
        self.assertFalse(os.path.exists(d + "/config/stream-links.jsonl"), "the Sources earlier rounds' links name go too (#1126)")
        self.assertFalse(os.path.exists(d + "/config/indexer-state.json"), "Cooldown and day counts must not reach the next check")
        self.assertFalse(os.path.exists(d + "/config/nzb-cache"), "kept NZBs must not reach the next check")
        self.assertEqual(read(d + "/uu/config/healthy-nzbs.json"), '{"a": 1}')
        self.assertEqual(sorted(c[-1] for c in runner.calls if c[-2] == "stop"), ["altmount-kf", "kaijuflow"])

    def test_reset_works_on_an_older_version_without_indexer_state_or_nzb_cache(self):
        d = self.bed.dir
        os.remove(d + "/config/indexer-state.json")
        testbed.shutil.rmtree(d + "/config/nzb-cache")
        testbed.reset(d, sides=["kaijuflow"], runner=Runner(), wait=lambda s: None)
        self.assertEqual(testbed.check_empty(d, sides=["kaijuflow"], http=http_empty), [])

    def test_reset_removes_imported_files_and_blobs(self):
        testbed.reset(self.bed.dir, runner=Runner(self.bed), wait=lambda s: None)
        d = self.bed.dir
        self.assertFalse(os.path.exists(d + "/altmount-kf/config/.nzbs/a/x.nzb"))
        self.assertFalse(os.path.exists(d + "/altmount-kf/config/metadata/movies/item.meta"))
        self.assertFalse(os.path.exists(d + "/altmount-kf/config/segment-cache/seg1"))

    def test_reset_stops_when_a_container_command_fails(self):
        def failing(argv):
            return 1 if "stop" in argv else 0
        with self.assertRaises(RuntimeError):
            testbed.reset(self.bed.dir, runner=failing, wait=lambda s: None)
        # nothing was wiped
        self.assertTrue(os.path.exists(self.bed.dir + "/altmount-kf/config/.nzbs/a/x.nzb"))

    def test_unknown_side_is_refused(self):
        with self.assertRaises(ValueError):
            testbed.reset(self.bed.dir, sides=["usenet-ultimate"], runner=Runner(), wait=lambda s: None)


class CheckSides(unittest.TestCase):
    """#1314: from 0.9.0 on AltMount's test copy is neither started nor reset, unless a check names an older Version."""

    OLD = {"version": "0.8.0", "commit": "c" * 40, "codename_kaiju": "kf@sha256:1", "altmount": "am@sha256:2"}
    NEW = {k: v for k, v in dict(OLD, version="0.9.0").items() if k != "altmount"}

    def setUp(self):
        self.bed = Bed()
        self.addCleanup(self.bed.close)

    def test_only_a_version_whose_file_names_an_altmount_runs_it(self):
        self.assertEqual(testbed.check_sides(), ["kaijuflow"])
        self.assertEqual(testbed.check_sides(self.NEW), ["kaijuflow"])
        self.assertEqual(testbed.check_sides(self.OLD), ["altmount-kf", "kaijuflow"])

    def world(self, version):
        """The real reset of brainrun's world for a check of `version`, with Docker stood in: (world, services touched)."""
        world, runner = brainrun.RealIO({"test_dir": self.bed.dir}), Runner(self.bed)
        world.testbed = types.SimpleNamespace(
            TEST_CONTAINERS=testbed.TEST_CONTAINERS, wait_distributor=lambda *a: None,
            reset=lambda d, sides, log: testbed.reset(d, sides, runner=runner, wait=lambda s: None, log=log),
            check_empty=lambda d, sides: testbed.check_empty(d, sides, http=http_empty))
        world.reset(testbed.check_sides(version), log=lambda msg: None)
        return world, {c[-1] for c in runner.calls}

    def test_a_check_of_0_9_0_leaves_altmounts_container_and_files_alone_and_reads_nothing_of_it(self):
        for version in (None, self.NEW):
            world, touched = self.world(version)
            self.assertEqual(touched, {"kaijuflow"})
            self.assertTrue(os.path.exists(self.bed.dir + "/altmount-kf/config/.nzbs/a/x.nzb"))
            with mock.patch.object(brainrun.subprocess, "run", side_effect=AssertionError("asked Docker about AltMount")):
                self.assertEqual(world.logs(brainrun.ALTMOUNT_CONTAINER, "2026-12-20T10:00:00Z"), "")
                self.assertIsNone(world.altmount_image())
            self.assertIsNone(world.altmount_pool())
            with mock.patch.object(brainrun.livefeed, "ContainerConnections") as counted:  # one it cannot read gives no count
                world.provider_connections()
            counted.assert_called_once_with({"kaiju": brainrun.KF_CONTAINER})

    def test_a_check_of_0_8_0_starts_and_reads_altmount_too(self):
        world, touched = self.world(self.OLD)
        self.assertEqual(touched, {"altmount-kf", "kaijuflow"})
        self.assertFalse(os.path.exists(self.bed.dir + "/altmount-kf/config/.nzbs/a/x.nzb"))
        with mock.patch.object(brainrun.livefeed, "ContainerConnections") as counted:
            world.provider_connections()
        counted.assert_called_once_with({"kaiju": brainrun.KF_CONTAINER, "altmount": brainrun.ALTMOUNT_CONTAINER})

    def test_the_command_starts_and_resets_codename_kaiju_alone_unless_a_side_is_named(self):
        for argv, want in ((["up"], ["kaijuflow"]), (["up", "altmount-kf"], ["altmount-kf"]), (["stop"], [])):
            with self.subTest(argv), mock.patch.object(testbed, "_run", return_value=0) as ran, \
                 mock.patch.dict(os.environ, {"TEST_DIR": self.bed.dir}), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(testbed.main(["testbed.py", *argv]), 0)
                self.assertEqual([a for a in ran.call_args.args[0] if a in testbed.SIDES], want)
        with mock.patch.object(testbed, "reset") as reset, mock.patch.object(testbed, "check_empty", return_value=[]) as empty, \
             contextlib.redirect_stdout(io.StringIO()):
            testbed.main(["testbed.py", "reset"])
        self.assertEqual((reset.call_args.args[1], empty.call_args.args[1]), (["kaijuflow"], ["kaijuflow"]))


class DistributorInUse(unittest.TestCase):
    """#1006: a check plays only once AltMount reaches Usenet through the Distributor alone."""
    LOG = "x AltMount is set up (built in)\n"

    def setUp(self):
        self.bed = Bed()
        self.addCleanup(self.bed.close)

    def providers(self, *hosts):
        write(self.bed.dir + "/altmount-kf/config/config.yaml", "providers:\n" + "".join(
            "    - id: p%d\n      host: %s\n      max_connections: 100\n      enabled: true\n      is_backup_provider: false\n" % (i, h)
            for i, h in enumerate(hosts)))

    def wait(self, log):
        now = [0]
        testbed.wait_distributor(self.bed.dir, lambda: log, timeout=5, clock=lambda: now[0],
                                 sleep=lambda s: now.__setitem__(0, now[0] + s))

    def test_the_distributor_alone_passes(self):
        self.providers("codename-kaiju")
        self.wait(self.LOG)

    def test_not_set_up_is_refused(self):
        self.providers("codename-kaiju")
        with self.assertRaisesRegex(RuntimeError, "the Distributor is not in use.*has not set its AltMount up"):
            self.wait("")

    def test_the_real_provider_left_in_altmount_is_refused_and_not_named(self):
        for hosts in (["news.example.test"], ["codename-kaiju", "news.example.test"], []):
            self.providers(*hosts)
            with self.assertRaises(RuntimeError) as e:
                self.wait(self.LOG)
            self.assertNotIn("example.test", str(e.exception))

    def test_the_test_copy_is_set_up_as_an_installed_one(self):
        text = read(testbed.COMPOSE_FILE)
        self.assertIn('ALTMOUNT_BUILT_IN: "true"', text)
        self.assertIn("aliases: [%s]" % testbed.DOOR_HOST, text)


class ReactorInUse(unittest.TestCase):
    """#1317: with the Yamata Reactor as the Backend no AltMount is set up, and the Reactor itself is what must be in use."""
    READY = "2026-12-22T10:00:00Z 🧭 Distributor: ready\n"
    REACHED = "2026-12-22T10:00:02Z 🩺 Start-up check: Yamata Reactor reached, the Usenet provider logged in\n"

    def setUp(self):
        self.bed = Bed()
        self.addCleanup(self.bed.close)

    def wait(self, log, live=lambda: {"plan": 20, "open": 1}):
        now = [0]
        testbed.wait_distributor(self.bed.dir, lambda: log, timeout=5, clock=lambda: now[0],
                                 sleep=lambda s: now.__setitem__(0, now[0] + s), live=live)

    def refused(self, why, log, **kw):
        with self.assertRaisesRegex(RuntimeError, "the Distributor is not in use.*" + why):
            self.wait(log, **kw)

    def test_a_reactor_that_is_up_logged_in_and_has_its_provider_passes(self):
        self.wait(self.READY + self.REACHED)

    def test_one_that_came_back_after_a_stop_passes(self):
        self.wait(self.READY + self.REACHED + "🧭 Distributor: stopped by SIGKILL\n" + self.READY)

    def test_ready_alone_is_not_enough(self):
        self.refused("has not said", self.READY)

    def test_one_that_was_not_reached_is_refused(self):
        self.refused("Yamata Reactor not reached", self.REACHED.replace("reached", "not reached"))

    def test_a_provider_that_did_not_take_the_login_is_refused(self):
        for said in ("failed", "not set up"):
            self.refused("provider " + said, self.READY + self.REACHED.replace("logged in", said))

    def test_one_that_stopped_and_is_not_back_is_refused(self):
        for said in ("stopped by SIGKILL", "exited with code 101", "failed to start: spawn ENOENT", "not ready in 10 s, ending it"):
            self.refused("stopped and is not back", self.READY + self.REACHED + "🧭 Distributor: %s\n" % said)

    def test_one_that_does_not_answer_now_is_refused(self):
        self.refused("does not answer", self.READY + self.REACHED, live=lambda: None)

    def test_one_that_did_not_take_its_provider_is_refused(self):
        self.refused("has no Usenet provider", self.READY + self.REACHED, live=lambda: {"plan": 0})

    def test_the_program_is_asked_in_kaijus_test_container(self):
        with mock.patch.object(testbed.livefeed, "fetch_distributor_live", return_value={"plan": 20}) as asked:
            testbed.wait_distributor(self.bed.dir, lambda: self.READY + self.REACHED, timeout=0)
        asked.assert_called_once_with("kaijuflow-test")

    def test_the_lines_and_folders_are_the_ones_the_app_uses(self):
        repo = os.path.dirname(os.path.dirname(os.path.dirname(testbed.COMPOSE_FILE)))
        check = read(repo + "/src/setup/startupCheck.ts")
        self.assertIn("`🩺 Start-up check: Yamata Reactor ${content.reactor}, the Usenet provider ${content.provider}`", check)
        kaiju = read(repo + "/src/backends/kaiju.ts")
        self.assertIn("console.log(`🧭 Distributor: ", kaiju)
        for folder in testbed.REACTOR_DIRS:
            self.assertIn("'%s'" % folder, kaiju)


class ReactorReset(unittest.TestCase):
    """#1317: a cold round must not play what the Yamata Reactor prepared or cached in an earlier one."""

    def setUp(self):
        self.bed = Bed()
        self.addCleanup(self.bed.close)
        self.conf = self.bed.dir + "/config"

    def reset(self, runner):
        testbed.reset(self.bed.dir, sides=["kaijuflow"], runner=runner, wait=lambda s: None)

    def test_a_reset_removes_its_catalog_and_its_cache(self):
        self.assertTrue(any("reactor-catalog" in p for p in testbed.check_empty(self.bed.dir, ["kaijuflow"])))
        runner = Runner()
        self.reset(runner)
        for folder in testbed.REACTOR_DIRS:
            self.assertFalse(os.path.exists(os.path.join(self.conf, folder)), folder)
        self.assertEqual(testbed.check_empty(self.bed.dir, ["kaijuflow"]), [])
        self.assertEqual([c[8] for c in runner.calls], ["stop", "up"])

    def test_folders_the_containers_root_user_owns_are_removed_by_a_container(self):
        runner = Runner()
        real = testbed.shutil.rmtree

        def rmtree(path, *a, **kw):
            if "reactor-" in path:
                raise PermissionError(13, "Permission denied", path)
            return real(path, *a, **kw)

        def run(argv):
            if "run" in argv:
                for folder in testbed.REACTOR_DIRS:
                    real(os.path.join(self.conf, folder))
            return runner(argv)
        with mock.patch.object(testbed.shutil, "rmtree", side_effect=rmtree):
            self.reset(run)
        self.assertEqual([c[8] for c in runner.calls], ["stop", "run", "up"])
        self.assertEqual(runner.calls[1][9:], ["--rm", "--no-deps", "--user", "0:0", "--entrypoint", "rm", "kaijuflow", "-rf",
                                               "/app/config/reactor-catalog", "/app/config/reactor-cache"])
        self.assertIn(":/app/config", read(testbed.COMPOSE_FILE))

    def test_a_reset_that_cannot_remove_them_stops(self):
        def run(argv):
            return 1 if "run" in argv else 0
        with mock.patch.object(testbed.shutil, "rmtree", side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaisesRegex(RuntimeError, "Yamata Reactor"):
                self.reset(run)


class CheckEmpty(unittest.TestCase):
    def setUp(self):
        self.bed = Bed()
        self.addCleanup(self.bed.close)
        testbed.reset(self.bed.dir, runner=Runner(self.bed), wait=lambda s: None)

    def test_clean_beds_pass(self):
        self.assertEqual(testbed.check_empty(self.bed.dir, http=http_empty), [])

    def test_altmount_queue_row_fails(self):
        make_altmount_db(self.bed.dir + "/altmount-kf/config/altmount.db", queue=1)
        problems = testbed.check_empty(self.bed.dir, http=http_empty)
        self.assertTrue(any("altmount-kf" in p and "import_queue" in p for p in problems))

    def test_altmount_webdav_entry_fails(self):
        def http(method, url, headers=None):
            if method == "PROPFIND":
                return 207, ('<D:multistatus><D:response><D:href>/webdav/</D:href></D:response>'
                             '<D:response><D:href>/webdav/movies/</D:href></D:response></D:multistatus>')
            return http_empty(method, url, headers)
        self.assertTrue(any("webdav" in p for p in testbed.check_empty(self.bed.dir, http=http)))

    def test_altmount_metadata_file_fails(self):
        write(self.bed.dir + "/altmount-kf/config/metadata/tv/leftover.meta")
        problems = testbed.check_empty(self.bed.dir, http=http_empty)
        self.assertTrue(any("altmount-kf" in p and "metadata" in p for p in problems))

    def test_unreachable_backend_is_a_problem_not_a_pass(self):
        def http(method, url, headers=None):
            raise OSError("connection refused")
        problems = testbed.check_empty(self.bed.dir, http=http)
        self.assertTrue(problems)

    def test_kaijuflows_caches_must_be_empty_too(self):
        write(self.bed.dir + "/config/healthy-nzbs.json", '{"a": 1}')
        problems = testbed.check_empty(self.bed.dir, http=http_empty)
        self.assertTrue(any("kaijuflow" in p and "healthy-nzbs" in p for p in problems))

    def test_kaijuflows_search_memory_must_be_gone_too(self):
        write(self.bed.dir + "/config/search-memory.json", '{"tt1": {"name": "Frieren"}}')
        problems = testbed.check_empty(self.bed.dir, http=http_empty)
        self.assertTrue(any("kaijuflow" in p and "search-memory" in p for p in problems))

    def test_kaijuflows_remembered_play_entry_plays_must_be_gone_too(self):
        write(self.bed.dir + "/config/play-sessions.json", '[{"sessionKey": "k:movie:tt1::"}]')
        problems = testbed.check_empty(self.bed.dir, http=http_empty)
        self.assertTrue(any("kaijuflow" in p and "play-sessions" in p for p in problems))

    def test_kaijuflows_indexer_state_must_be_gone_too(self):
        write(self.bed.dir + "/config/indexer-state.json", '{"indexers": {}}')
        problems = testbed.check_empty(self.bed.dir, http=http_empty)
        self.assertTrue(any("kaijuflow" in p and "indexer-state.json" in p for p in problems))

    def test_kaijuflows_nzb_cache_must_hold_no_files(self):
        write(self.bed.dir + "/config/nzb-cache/abc.nzb", "<nzb/>")
        problems = testbed.check_empty(self.bed.dir, http=http_empty)
        self.assertTrue(any("kaijuflow" in p and "nzb-cache" in p for p in problems))
        os.remove(self.bed.dir + "/config/nzb-cache/abc.nzb")
        self.assertEqual(testbed.check_empty(self.bed.dir, http=http_empty), [])


class KaijuFlowDefaultCap(unittest.TestCase):
    def test_the_settings_reader_assumes_kaijuflows_own_default_connection_cap(self):
        # a provider that names no plan gets Codename: Kaiju's default: the reader must count the same number
        src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src", "backends", "kaiju.ts")
        with open(src, encoding="utf-8") as f:
            m = re.search(r"export const DEFAULT_PLAN_CONNECTIONS = (\d+);", f.read())
        self.assertIsNotNone(m, "Codename: Kaiju's default plan is no longer where the brain tools look for it")
        self.assertEqual(testbed.DEFAULT_PLAN, int(m.group(1)))


class SetHeadStart(unittest.TestCase):
    """#1009: set_head_start updates ONLY play.whenToResolve in config/config.json and returns the previous value."""

    def setUp(self):
        self.bed = Bed()
        self.addCleanup(self.bed.close)

    def test_toggles_only_when_to_resolve_and_returns_previous_value(self):
        import json
        cfg_path = os.path.join(self.bed.dir, "config", "config.json")
        original = {
            "play": {"whenToResolve": "on-results", "candidateCount": 3},
            "searchConfig": {"tmdbApiKey": "super-secret-token"},
            "keep": True,
        }
        write(cfg_path, json.dumps(original, indent=2) + "\n")

        prev = testbed.set_head_start(self.bed.dir, False)
        self.assertEqual(prev, "on-results")
        after_off = json.loads(read(cfg_path))
        self.assertEqual(after_off["play"]["whenToResolve"], "on-tile-selection")
        self.assertEqual(after_off["play"]["candidateCount"], 3)
        self.assertEqual(after_off["searchConfig"]["tmdbApiKey"], "super-secret-token")
        self.assertIs(after_off["keep"], True)

        prev2 = testbed.set_head_start(self.bed.dir, True)
        self.assertEqual(prev2, "on-tile-selection")
        after_on = json.loads(read(cfg_path))
        self.assertEqual(after_on, {**original, "headStartMigrated": True})

    def test_unset_play_section_returns_none_and_creates_setting(self):
        import json
        cfg_path = os.path.join(self.bed.dir, "config", "config.json")
        write(cfg_path, '{"keep": true}\n')
        self.assertIsNone(testbed.set_head_start(self.bed.dir, False))
        data = json.loads(read(cfg_path))
        self.assertEqual(data, {"keep": True, "play": {"whenToResolve": "on-tile-selection"}, "headStartMigrated": True})

    def test_missing_config_raises_value_error(self):
        os.remove(os.path.join(self.bed.dir, "config", "config.json"))
        with self.assertRaises(ValueError):
            testbed.set_head_start(self.bed.dir, False)


if __name__ == "__main__":
    unittest.main()
