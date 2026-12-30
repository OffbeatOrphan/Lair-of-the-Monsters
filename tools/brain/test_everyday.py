"""Tests for a check beside the everyday KaijuFlow (#560, spec #554, ADR 0018): the compose project `kaijuflow`, the
Installer's (ADR 0016), shares the Usenet provider's connections and the indexers' allowance with a check.

Through brainrun's preflight and check commands, with a stand-in for Docker (`docker ps|stop|start`) at the commands
RealIO sends: the preflight refuses while any container of project `kaijuflow` runs, naming the flag that lets the
check stop it; `--fix` never stops it; with the flag, the check stops it, writes so in its folder and starts again
exactly what it stopped, however the check ends. A quick check and a Drill-down run beside it, with no flag, and never stop it (#1442). The development (`kaijuflow-dev`) and test (`kaijuflow-test`)
projects are never taken for it. The container names are made up.
    python3 -I -m unittest discover -s tools/brain -p 'test_everyday.py'
"""
import contextlib
import io
import json
import os
import subprocess
import unittest
from unittest import mock

import brainrun
from test_board_checks import QUICK_CMD, fake_proc
from test_preflight import PLENTY, FakeWorld, make_cfg, run_command
from test_quickcheck import T0, CheckWorld, check_cfg, read, run_check
from test_settings import make_copies, tempdir

FLAG = '--stop-everyday-kaijuflow'
EVERYDAY = (('kaijuflow-app', 'kaijuflow'), ('kaijuflow-altmount', 'kaijuflow'))  # (name, compose project)
DEV_AND_TEST = (('kaijuflow', 'kaijuflow-dev'), ('altmount-kf-dev', 'kaijuflow-dev'),  # a dev container named kaijuflow
                ('kaijuflow-test', 'kaijuflow-test'), ('altmount-kf-test', 'kaijuflow-test'))
FOLDER = '2026-11-25T100000Z-quick-check'


def done(code=0, out='', err=''):
    return subprocess.CompletedProcess([], code, out, err)


class FakeDocker:
    """Docker's containers, as `docker ps`, `docker stop` and `docker start` answer them.

    `containers`: [(name, compose project or None, running)]. `docker ps` keeps the running ones and applies its filters
    as Docker does: `label=k=v` is an exact match, `name=x` a match anywhere in the name; `--format` fills in `{{.Names}}`
    and `{{.Label "com.docker.compose.project"}}`. `fail` maps a verb to the error it answers with."""

    PROJECT = 'com.docker.compose.project'

    def __init__(self, containers=(), fail=None):
        self.containers = {name: {'project': project, 'running': running} for name, project, running in containers}
        self.fail = dict(fail or {})
        self.commands = []

    def running(self, project=None):
        return sorted(n for n, c in self.containers.items() if c['running'] and (project is None or c['project'] == project))

    def __call__(self, argv):
        self.commands.append(list(argv))
        verb = argv[1]
        if verb in self.fail:
            return done(1, err=self.fail[verb] + '\n')
        if verb == 'ps':
            shown = [(n, c) for n, c in sorted(self.containers.items()) if c['running']]
            fmt = '{{.Names}}'
            for i, a in enumerate(argv):
                if a == '--filter':
                    key, _, value = argv[i + 1].partition('=')
                    if key == 'label':
                        label, _, want = value.partition('=')
                        assert label == self.PROJECT, argv
                        shown = [(n, c) for n, c in shown if c['project'] == want]
                    elif key == 'name':
                        shown = [(n, c) for n, c in shown if value in n]
                    else:
                        raise AssertionError(f'a docker ps filter the stand-in does not know: {argv}')
                if a == '--format':
                    fmt = argv[i + 1]
            return done(out=''.join(fmt.replace('{{.Names}}', n).replace('{{.Label "%s"}}' % self.PROJECT, c['project'] or '')
                                    .replace('\\t', '\t') + '\n' for n, c in shown))
        if verb in ('stop', 'start'):
            names = [a for a in argv[2:] if not a.startswith('-')]
            missing = [n for n in names if n not in self.containers]
            if missing:
                return done(1, err=f'Error response from daemon: No such container: {missing[0]}\n')
            for n in names:
                self.containers[n]['running'] = verb == 'start'
            return done(out=''.join(n + '\n' for n in names))
        raise AssertionError(f'a docker command the stand-in does not know: {argv}')

    def verbs(self, *verbs):
        return [c for c in self.commands if c[1] in verbs]


def with_everyday(running=True, more=()):
    return FakeDocker([(n, p, running) for n, p in EVERYDAY] + [(n, p, True) for n, p in DEV_AND_TEST] + list(more))


class EverydayWorld(FakeWorld):
    """FakeWorld (the fixture test copies) whose Docker commands go to the stand-in."""

    def __init__(self, cfg, docker=None, **kw):
        super().__init__(cfg, **{'allowance': PLENTY, **kw})
        self.docker = docker or with_everyday()

    everyday_containers = brainrun.RealIO.everyday_containers

    def command(self, argv, timeout=60):
        assert argv[0] == 'docker', argv
        return self.docker(argv)


class EverydayPreflightTest(unittest.TestCase):
    def setUp(self):
        self.td = make_copies(self)
        self.cfg = make_cfg(self.td)

    def test_a_running_everyday_kaijuflow_is_refused_with_a_sentence_naming_the_flag(self):
        world = EverydayWorld(self.cfg)
        code, text = run_command(self.cfg, world)
        self.assertEqual(code, 1, text)
        self.assertIn('The everyday Codename: Kaiju (kaijuflow-altmount, kaijuflow-app) is running', text)
        self.assertIn(FLAG, text)
        self.assertIn("without asking the owner", text)
        self.assertEqual(world.docker.verbs('stop', 'start'), [])
        self.assertEqual(world.pinged, [])  # a refused check spends no indexer request

    def test_it_is_seen_under_its_new_name_too_and_both_at_once(self):
        new = [('codename-kaiju-altmount-1', 'codename-kaiju', True), ('codename-kaiju-codename-kaiju-1', 'codename-kaiju', True)]
        for docker, names in ((with_everyday(running=False, more=new), 'codename-kaiju-altmount-1, codename-kaiju-codename-kaiju-1'),
                              (with_everyday(more=new[:1]), 'codename-kaiju-altmount-1, kaijuflow-altmount, kaijuflow-app')):
            world = EverydayWorld(self.cfg, docker=docker)
            code, text = run_command(self.cfg, world)
            self.assertEqual(code, 1, text)
            self.assertIn(f'({names}) is running', text)

    def test_fix_alone_does_not_stop_it(self):
        cfg = dict(self.cfg, fix=True)
        world = EverydayWorld(cfg)
        code, text = run_command(cfg, world)
        self.assertEqual(code, 1, text)
        self.assertIn(FLAG, text)
        self.assertEqual(world.docker.verbs('stop', 'start'), [])
        self.assertEqual(world.docker.running('kaijuflow'), ['kaijuflow-altmount', 'kaijuflow-app'])

    def test_the_development_and_test_projects_are_never_taken_for_the_everyday_one(self):
        world = EverydayWorld(self.cfg, docker=with_everyday(running=False))
        code, text = run_command(self.cfg, world)
        self.assertEqual(code, 0, text)
        self.assertNotIn('everyday', text)

    def test_with_nothing_running_the_flag_changes_nothing(self):
        for flag in (False, True):
            with self.subTest(flag=flag):
                cfg = dict(self.cfg, stop_everyday=flag)
                world = EverydayWorld(cfg, docker=FakeDocker())
                code, text = run_command(cfg, world)
                self.assertEqual(code, 0, text)
                self.assertNotIn('everyday', text)
                self.assertEqual(world.docker.verbs('stop', 'start'), [])

    def test_with_the_flag_the_preflight_passes_and_says_the_check_will_stop_it_but_stops_nothing(self):
        cfg = dict(self.cfg, stop_everyday=True)
        world = EverydayWorld(cfg)
        code, text = run_command(cfg, world)
        self.assertEqual(code, 0, text)
        self.assertIn('The everyday Codename: Kaiju (kaijuflow-altmount, kaijuflow-app) is running: '
                      'a check with ' + FLAG + ' stops it', text)
        self.assertEqual(world.docker.verbs('stop', 'start'), [])

    def test_docker_that_cannot_be_asked_is_refused_with_its_own_words(self):
        world = EverydayWorld(self.cfg, docker=FakeDocker(fail={'ps': 'Cannot connect to the Docker daemon'}))
        code, text = run_command(self.cfg, world)
        self.assertEqual(code, 1, text)
        self.assertIn('Docker could not be asked whether the everyday Codename: Kaiju runs (docker: Cannot connect to the Docker '
                      'daemon)', text)


class PreflightWorld(EverydayWorld):
    """The check's preflight world: EverydayWorld (the fixture test copies, Docker stood in) noting which everyday
    containers ran when the preflight read the machine's load and when it sent its one search per indexer."""

    def __init__(self, cfg, docker, **kw):
        super().__init__(cfg, docker=docker, **kw)
        self.at_load, self.at_searches = [], []

    def load_average(self):
        self.at_load.append(tuple(self.docker.running('kaijuflow')))
        return super().load_average()

    def ping_answers(self, slugs):
        self.at_searches.append(tuple(self.docker.running('kaijuflow')))
        return super().ping_answers(slugs)


class EverydayCheckWorld(CheckWorld):
    """CheckWorld (a quick check's world) whose preflight is the real one (RealIO's, on the fixture test copies of
    PreflightWorld `setup`, the check's `test_dir`), with Docker stood in; each visit notes which everyday containers ran while it played.
    `preflight` passes PreflightWorld's own arguments (pings, dirty, ...)."""

    def __init__(self, cfg, docker=None, preflight=None, **kw):
        super().__init__(**kw)
        self.cfg = cfg
        self.docker = docker or with_everyday()
        self.alerts = []
        self.during_plays = []
        setup_cfg = make_cfg(cfg['test_dir'], **{k: cfg.get(k, False) for k in ('stop_everyday', 'beside_everyday')}, batches=cfg.get('batches', brainrun.batchgo.BATCHES))
        self.setup = PreflightWorld(setup_cfg, self.docker, **(preflight or {}))

    everyday_containers = brainrun.RealIO.everyday_containers
    stop_everyday = brainrun.RealIO.stop_everyday
    start_everyday = brainrun.RealIO.start_everyday
    command = EverydayWorld.command

    def preflight(self, seen=None, stop_everyday=None):
        self.calls.append(('preflight',))
        return self.setup.preflight(seen, stop_everyday)

    def reset(self, sides, log=print):
        self.calls.append(('everyday at reset', tuple(self.docker.running('kaijuflow'))))
        super().reset(sides, log)

    def check_visit(self, kind, vid, pause_s, step=None):
        self.during_plays.append(tuple(self.docker.running('kaijuflow')))
        return super().check_visit(kind, vid, pause_s, step)

    def alert(self, line):
        self.alerts.append(line)


class EverydayCheckTest(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(check_cfg(self), stop_everyday=True, test_dir=make_copies(self))
        self.folder = os.path.join(self.cfg['runs_root'], FOLDER)

    def note(self):
        return read(os.path.join(self.folder, brainrun.EVERYDAY_NOTE))

    def assert_started_again(self, world):
        self.assertEqual(world.docker.running('kaijuflow'), ['kaijuflow-altmount', 'kaijuflow-app'])
        stops, starts = world.docker.verbs('stop'), world.docker.verbs('start')
        self.assertEqual(len(stops), 1, world.docker.commands)
        self.assertEqual(len(starts), 1, world.docker.commands)
        self.assertEqual(sorted(starts[0][2:]), ['kaijuflow-altmount', 'kaijuflow-app'])
        self.assertIn('started again', self.note())

    def test_without_the_flag_a_running_everyday_kaijuflow_starts_no_check(self):
        cfg = dict(check_cfg(self), test_dir=make_copies(self))
        world = EverydayCheckWorld(cfg)
        code, out = run_check(cfg, world)
        self.assertEqual(code, 1, out)
        self.assertIn(FLAG, out)
        self.assertFalse(os.path.exists(os.path.join(cfg['runs_root'], FOLDER)))
        self.assertEqual(world.docker.verbs('stop', 'start'), [])

    def test_with_the_flag_it_is_stopped_before_the_check_written_in_its_folder_and_started_again_after_a_pass(self):
        world = EverydayCheckWorld(self.cfg)
        code, out = run_check(self.cfg, world)
        self.assertEqual(code, 0, out)
        self.assertIn(('everyday at reset', ()), world.calls)  # stopped before the reset
        # (#554 review) and before the preflight read the machine's load and sent its one search per indexer
        self.assertEqual((world.setup.at_load, world.setup.at_searches), ([()], [()]))
        self.assertEqual(set(world.during_plays), {()})  # and stopped through every play
        self.assertEqual(sorted(world.docker.verbs('stop')[0][2:]), ['kaijuflow-altmount', 'kaijuflow-app'])
        note = self.note()
        self.assertIn('the everyday Codename: Kaiju (kaijuflow-altmount, kaijuflow-app) stopped by the '
                      f'check ({FLAG})', note)
        self.assertIn('started again', note)
        self.assert_started_again(world)
        meta = json.loads(read(os.path.join(self.folder, 'meta.json')))
        self.assertEqual(meta['everyday_stopped'], ['kaijuflow-altmount', 'kaijuflow-app'])
        self.assertIn('The everyday Codename: Kaiju was started again', out)
        # the dev and test projects were never touched
        self.assertEqual(world.docker.running('kaijuflow-dev'), ['altmount-kf-dev', 'kaijuflow'])

    def test_it_is_started_again_after_a_fail(self):
        world = EverydayCheckWorld(self.cfg, plays={'tt0000002': 'Wrong.Film.1999.1080p'})
        code, out = run_check(self.cfg, world)
        self.assertEqual(code, brainrun.EXIT_FAILS, out)
        self.assert_started_again(world)

    def test_it_is_started_again_after_the_owners_stop(self):
        root = tempdir(self)
        proc = fake_proc(root, {4242: (QUICK_CMD + [FLAG], T0.timestamp() - 60)})

        def kill(pid, sig):  # what SIGTERM does in the check's own process: sigterm_stops raises Stop there
            raise brainrun.Stop('SIGTERM')

        class OwnerStops(EverydayCheckWorld):
            def check_visit(self, kind, vid, pause_s, step=None):
                if vid == 'tt0000003':
                    with contextlib.redirect_stdout(io.StringIO()):
                        brainrun.stop_command(self_cfg['runs_root'], proc=proc, kill=kill, now=lambda: T0.timestamp() + 60)
                return super().check_visit(kind, vid, pause_s, step)
        self_cfg = self.cfg
        world = OwnerStops(self.cfg)
        code, out = run_check(self.cfg, world)
        self.assertEqual(code, brainrun.EXIT_INTERRUPTED, out)
        self.assertTrue(brainrun.owner_stopped(self.folder))
        self.assert_started_again(world)

    def test_it_is_started_again_after_a_stop_while_the_test_copies_stop(self):
        """(#554 second review) The owner's stop, Ctrl-C or `timeout` in the check's last seconds, while the test copies
        are being stopped: the everyday KaijuFlow is started again, and the check's ending is written as a stop."""
        class StopLands(EverydayCheckWorld):
            def stop_all(self):
                super().stop_all()
                raise brainrun.Stop('SIGTERM')
        world = StopLands(self.cfg)
        with mock.patch.object(brainrun, 'finish_after_stop', return_value=lambda: None):
            code, out = run_check(self.cfg, world)
        self.assertEqual(code, brainrun.EXIT_INTERRUPTED, out)
        self.assert_started_again(world)
        self.assertIn('The everyday Codename: Kaiju was started again', out)
        meta = json.loads(read(os.path.join(self.folder, 'meta.json')))
        self.assertEqual((meta['status'], meta['stopped']['signal']), ('stopped', 'SIGTERM'))

    def test_it_is_started_again_after_an_error(self):
        class Broken(EverydayCheckWorld):
            def reset(self, sides, log=print):
                super().reset(sides, log)
                raise RuntimeError('a test Backend is not empty after reset')
        world = Broken(self.cfg)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(RuntimeError):
            run_check(self.cfg, world)
        self.assert_started_again(world)
        meta = json.loads(read(os.path.join(self.folder, 'meta.json')))
        self.assertEqual(meta['status'], 'failed')

    def test_one_the_check_did_not_stop_is_never_started(self):
        # nothing of project kaijuflow runs when the check starts; the owner starts it during the check
        class OwnerStartsIt(EverydayCheckWorld):
            def check_visit(self, kind, vid, pause_s, step=None):
                if vid == 'tt0000002':
                    for n, _ in EVERYDAY:
                        self.docker.containers[n]['running'] = True
                return super().check_visit(kind, vid, pause_s, step)
        world = OwnerStartsIt(self.cfg, docker=with_everyday(running=False))
        code, out = run_check(self.cfg, world)
        self.assertEqual(code, 0, out)
        self.assertEqual(world.docker.verbs('stop', 'start'), [])
        self.assertFalse(os.path.exists(os.path.join(self.folder, brainrun.EVERYDAY_NOTE)))
        self.assertNotIn('everyday_stopped', json.loads(read(os.path.join(self.folder, 'meta.json'))))

    def test_a_container_of_the_project_that_was_not_running_is_neither_stopped_nor_started(self):
        docker = with_everyday(more=[('kaijuflow-extra', 'kaijuflow', False)])
        world = EverydayCheckWorld(self.cfg, docker=docker)
        code, out = run_check(self.cfg, world)
        self.assertEqual(code, 0, out)
        self.assertNotIn('kaijuflow-extra', [a for c in docker.verbs('stop', 'start') for a in c])
        self.assertFalse(docker.containers['kaijuflow-extra']['running'])

    def test_an_everyday_kaijuflow_that_cannot_be_stopped_refuses_the_check_before_any_search(self):
        """The stop is the preflight's (#554 review): one that fails is its refusal, and no indexer is searched."""
        world = EverydayCheckWorld(self.cfg, docker=FakeDocker(
            [(n, p, True) for n, p in EVERYDAY], fail={'stop': 'Error response from daemon: cannot stop container'}))
        code, out = run_check(self.cfg, world)
        self.assertEqual(code, 1, out)
        self.assertNotIn('Traceback', out)
        self.assertIn('The everyday Codename: Kaiju could not be stopped (docker: Error response from daemon: cannot stop '
                      'container)', out)
        self.assertEqual((world.during_plays, world.setup.pinged), ([], []))  # no play, and no indexer searched
        self.assertFalse(os.path.exists(self.folder))  # a refused preflight makes no check folder
        # a stop that failed may have stopped some of it: what it tried to stop is started again
        self.assertEqual([sorted(c[2:]) for c in world.docker.verbs('start')], [['kaijuflow-altmount', 'kaijuflow-app']])
        self.assertIn('The everyday Codename: Kaiju was started again', out)

    def test_a_preflight_that_refuses_after_the_stop_starts_it_again(self):
        """An indexer that does not answer the preflight's search: no check, and what the preflight stopped runs again."""
        world = EverydayCheckWorld(self.cfg, preflight={'pings': {'ninjacentral': None}})
        code, out = run_check(self.cfg, world)
        self.assertEqual(code, 1, out)
        self.assertEqual(world.setup.at_searches, [()])
        self.assertFalse(os.path.exists(self.folder))
        self.assertEqual(world.docker.running('kaijuflow'), ['kaijuflow-altmount', 'kaijuflow-app'])
        self.assertEqual([sorted(c[2:]) for c in world.docker.verbs('start')], [['kaijuflow-altmount', 'kaijuflow-app']])
        self.assertIn('The everyday Codename: Kaiju was started again (kaijuflow-altmount, kaijuflow-app)', out)
        self.assertEqual(world.during_plays, [])

    def test_a_preflight_that_refuses_before_the_stop_stops_nothing(self):
        """A refusal the owner's word cannot help (uncommitted changes): the everyday KaijuFlow is left running."""
        world = EverydayCheckWorld(self.cfg, preflight={'dirty': True})
        code, out = run_check(self.cfg, world)
        self.assertEqual(code, 1, out)
        self.assertIn('uncommitted changes', out)
        self.assertEqual(world.docker.verbs('stop', 'start'), [])
        self.assertEqual(world.setup.pinged, [])

    def test_one_that_cannot_be_started_again_is_said_with_its_command_and_the_owner_alerted(self):
        docker = with_everyday()
        world = EverydayCheckWorld(self.cfg, docker=docker)
        docker.fail['start'] = 'Error response from daemon: port is already allocated'
        code, out = run_check(self.cfg, world)
        self.assertEqual(code, 0, out)  # the check's own verdict stands
        said = ('The everyday Codename: Kaiju could not be started again (docker: Error response from daemon: port is already '
                'allocated): start it with docker start kaijuflow-altmount kaijuflow-app')
        self.assertIn(said, out)
        self.assertIn(said, self.note())
        self.assertEqual(len(world.alerts), 1)
        self.assertIn('everyday Codename: Kaiju', world.alerts[0])


class BesideTest(unittest.TestCase):
    """A quick check beside the running everyday Codename: Kaiju (#1442): `beside_everyday`, what main gives a quick check and a Drill-down."""

    def setUp(self):
        self.cfg = dict(check_cfg(self), beside_everyday=True, test_dir=make_copies(self), batches=tempdir(self))
        self.folder = os.path.join(self.cfg['runs_root'], FOLDER)

    def file(self, name):
        return read(os.path.join(self.folder, name))

    def test_it_runs_through_the_check_is_never_stopped_and_the_report_says_so(self):
        world = EverydayCheckWorld(self.cfg)
        code, out = run_check(self.cfg, world)
        self.assertEqual(code, 0, out)
        both = ('kaijuflow-altmount', 'kaijuflow-app')
        self.assertEqual((world.setup.at_load, world.setup.at_searches), ([both], [both]))
        self.assertEqual(set(world.during_plays), {both})
        self.assertEqual(world.docker.verbs('stop', 'start'), [])
        said = 'The everyday Codename: Kaiju (kaijuflow-altmount, kaijuflow-app) ran beside this check'
        for name in ('report.md', 'progress.log'):
            self.assertIn(said, self.file(name), name)
        meta = json.loads(self.file('meta.json'))
        self.assertEqual(meta['everyday_beside'], list(both))
        self.assertNotIn('everyday_stopped', meta)
        self.assertFalse(os.path.exists(os.path.join(self.folder, brainrun.EVERYDAY_NOTE)))

    def test_with_none_running_the_report_says_nothing_of_it(self):
        world = EverydayCheckWorld(self.cfg, docker=with_everyday(running=False))
        code, out = run_check(self.cfg, world)
        self.assertEqual(code, 0, out)
        self.assertNotIn('everyday', self.file('report.md'))
        self.assertNotIn('everyday_beside', json.loads(self.file('meta.json')))

    def test_a_batchs_copy_still_needs_its_go_which_only_batchcheck_uses_up(self):
        world = EverydayCheckWorld(self.cfg)
        commit = world.setup.git_info()[0]
        batch = {'id': 'b1', 'commit': commit, 'changes': [], 'titles': []}
        brainrun.batchgo.write(batch, self.cfg['batches'])
        code, out = run_check(self.cfg, world)
        self.assertEqual(code, 1, out)
        self.assertIn('the standing go opens it only through batchcheck.py', out)
        brainrun.batchgo.write(dict(batch, go={'stops': 1}), self.cfg['batches'])
        world = EverydayCheckWorld(self.cfg)
        code, out = run_check(self.cfg, world)
        self.assertEqual(code, 0, out)
        self.assertNotIn('used', brainrun.batchgo.read(commit, self.cfg['batches']))
        self.assertEqual(world.docker.verbs('stop', 'start'), [])

    def test_a_preflight_that_refuses_later_leaves_the_batch_unused(self):
        """An indexer that gives no answer: nothing was played, so the same batch can be tried again."""
        world = EverydayCheckWorld(self.cfg, preflight={'pings': {'ninjacentral': None}})
        batch = {'id': 'b1', 'commit': world.setup.git_info()[0], 'changes': [], 'titles': [], 'go': {'stops': 1}}
        brainrun.batchgo.write(batch, self.cfg['batches'])
        code, out = run_check(self.cfg, world)
        self.assertEqual(code, 1, out)
        self.assertEqual(world.during_plays, [])
        self.assertEqual(brainrun.batchgo.read(batch['commit'], self.cfg['batches']), batch)

    def test_the_preflight_is_never_handed_the_stop(self):
        world = EverydayCheckWorld(self.cfg)
        handed = []
        real = world.preflight
        world.preflight = lambda seen=None, stop_everyday=None: handed.append(stop_everyday) or real(seen, stop_everyday)
        run_check(self.cfg, world)
        self.assertEqual(handed, [None])

    def test_the_preflight_alone_passes_beside_it_and_uses_no_go(self):
        cfg = make_cfg(make_copies(self), beside_everyday=True, batches=self.cfg['batches'])
        world = EverydayWorld(cfg)
        batch = {'id': 'b1', 'commit': world.git_info()[0], 'go': {'stops': 1}}
        brainrun.batchgo.write(batch, cfg['batches'])
        code, text = run_command(cfg, world)
        self.assertEqual(code, 0, text)
        self.assertIn('is running: a quick check and a Drill-down run beside it', text)
        self.assertEqual(brainrun.batchgo.read(batch['commit'], cfg['batches']), batch)
        self.assertEqual(world.docker.verbs('stop', 'start'), [])


class EverydayCommandTest(unittest.TestCase):
    """The flag on the full check and the preflight, never on a quick check, a Drill-down, usage or stop."""

    def parsed(self, argv):
        seen = {}
        root, td = tempdir(self), make_copies(self)

        def took(cfg, world, run=None):
            seen.update(cfg)
            return 0
        with mock.patch.object(brainrun, 'quick_check_command', side_effect=took), \
                mock.patch.object(brainrun, 'preflight_command', side_effect=took):
            brainrun.main([argv[0], '--test-dir', td, '--runs-root', root] + argv[1:])
        return seen

    def test_a_quick_check_a_drill_down_and_their_preflight_run_beside_the_everyday_one_and_a_full_check_does_not(self):
        for argv, beside in ((['check', '--quick'], True), (['preflight'], True), (['preflight', FLAG], False), (['preflight', '--full'], False),
                             (['check', '--full'], False), (['check', '--full', FLAG], False), (['drill', '--title', 'tt5180504'], True), (['drill', '--title', 'tt5180504', '--full'], True)):
            with self.subTest(argv):
                self.assertEqual(self.parsed(argv)['beside_everyday'], beside)

    def test_a_quick_check_and_a_drill_down_refuse_the_flag_so_an_old_command_stops_nothing(self):
        for argv in (['check', '--quick'], ['drill', '--title', 'tt5180504'], ['drill', '--title', 'tt5180504', '--full']):
            with self.subTest(argv):
                err = io.StringIO()
                with self.assertRaises(SystemExit), contextlib.redirect_stderr(err):
                    self.parsed(argv + [FLAG])
                self.assertIn('run beside the everyday Codename: Kaiju', err.getvalue())

    def test_the_full_check_and_the_preflight_take_the_flag(self):
        for argv in (['check', '--full'], ['preflight']):
            with self.subTest(argv):
                self.assertTrue(self.parsed(argv + [FLAG])['stop_everyday'])
                self.assertFalse(self.parsed(argv)['stop_everyday'])
                self.assertFalse(self.parsed(argv + ['--fix'])['stop_everyday'])

    def test_usage_and_stop_refuse_it(self):
        for argv in (['usage'], ['stop', '--by-owner']):
            with self.subTest(argv):
                err = io.StringIO()
                with self.assertRaises(SystemExit), contextlib.redirect_stderr(err):
                    self.parsed(argv + [FLAG])
                self.assertIn(FLAG, err.getvalue())


if __name__ == '__main__':
    unittest.main()
