"""Real-use checks on the test copies (spec #268, ADR 0010): the quick check, the full check, the Drill-down, their preflight and the allowance.

    python3 -I tools/brain/brainrun.py check --quick [--name quick-check] [--runs-root DIR] [--ledger FILE] [--key-file PATH]
           [--cases DIR] [--rebuild-image] [--fix]   (the quick check, #270: 5 new titles, live, one cold press of Best each; exit 0 pass, 4 fail)
    python3 -I tools/brain/brainrun.py check --full [--standing-go] [--no-head-start] [same options]   (the full check, #271/#1009:
           12 new titles, each watched 70 s with three forward seeks and one rewind seek, with a viewer's browsing between plays; the owner's go each time)
    python3 -I tools/brain/brainrun.py drill --title <imdb id> [--episode S01E02] [--entry ID ...] [--casebook DIR]
           [--cases DIR] [--tickets-dry-run] [--rebuild-image] [--fix] [--full]   (the Drill-down, #272: one failed title again, as a
           quick check plays it, watched as a full check watches with --full; its suspected causes marked proved fixed or
           reopened, drill.py)
    python3 -I tools/brain/brainrun.py preflight [--for check [--full [--standing-go]]] [--rebuild-image] [--fix]
           [--provider-limit 100] [--key-file PATH]   (the setup check alone; a check starts with it; every refusal names its
           fix, --fix runs the safe ones and the preflight again, #303)
    any of the three with --version 0.1.0 (or 0.1.0-test.1) in place of --rebuild-image: on that Version's image, downloaded
           by its fingerprint from its GitHub Release's Version file, never built here (#558, ADR 0018)
    a quick check and a Drill-down run beside the everyday KaijuFlow and never stop it (#1442). A full check and its preflight
           take --stop-everyday-kaijuflow, by the owner's standing go: while the everyday KaijuFlow
           runs, the preflight refuses; with it, the check's preflight stops it before its load
           reading and its searches, and the check starts it again when it ends, however it ends (#560, ADR 0018); --fix
           never stops it
    python3 -I tools/brain/brainrun.py usage   (the indexer allowance: used, limit and left per indexer)
    python3 -I tools/brain/brainrun.py stop --by-owner   (the owner stops the running check on purpose: its folder is marked
           "stopped by the owner", and the status board leaves it out, #508)

A check starts the indexer stand-in in record mode on the check's own empty store, so every answer comes from the live
indexer and the cap rule and the allowance count it, resets the test copies with testbed.py, plays each title once (its
list, the Browse pause, one press of Best), reads KaijuFlow's [KAIJU-STEP] lines and AltMount's imports from the test
containers' logs, and writes a check folder, one INDEX.md row and report.md (quickcheck.py); as it goes, every line it
prints goes into the folder's progress.log too (#496, for the status board). The first "limit reached"
from any indexer stops the check with no verdict. Ctrl-C or SIGTERM (what `timeout` sends) stops it too: the titles that
finished are kept, and a second stop is ignored until the ending is written. Only test containers are touched, but for
the everyday KaijuFlow a check told to stop it stops and starts again (--stop-everyday-kaijuflow, #560); secrets never
reach the check folder.

The replayed Recording's commands (run, record and its top-ups, smoke, preflight --for run|record, check --run) are
retired by ADR 0010 and archived (retired.py, archive/README.md): they stop unless run with --revive.
"""
import argparse
import contextlib
import dataclasses
import datetime
import errno
import html
import ipaddress
import json
import os
import random
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import allowance  # noqa: E402
import batchgo  # noqa: E402
import brainreport as br  # noqa: E402
import checkkinds  # noqa: E402
from expected_settings import (EMPTY, EXPECTED_SETTINGS_FILE, _holds_nothing, _settings_at, _show, _whole_gap,  # noqa: E402, F401
                               expand_names, load_expected_settings)
from checkwatch import (BUILD_INPUTS, CHECK_CMD, CLK_TCK, DEFAULT_RUNS_ROOT, DRAW, ENDED, ENDING,  # noqa: E402, F401
                        EVERYDAY_PROJECTS, FOLDER_START, IMAGE, OWNER_STOP, OWNER_STOP_TEXT, PROGRESS, PROGRESS_STEPS, REPLACE,
                        RESET, STARTED, STEP, TITLES, VIEWER_STEPS, VISIT_STEPS, build_inputs_changed, ended_line,
                        folder_start, owner_stopped, processes, read_ended, read_titles, started_at, titles_line)
import common  # noqa: E402
import draw  # noqa: E402
import drill  # noqa: E402
import caselog  # noqa: E402
import diagnosis  # noqa: E402
import evidence  # noqa: E402
import fullcheck  # noqa: E402
import fixing  # noqa: E402
import indexer_standin  # noqa: E402
import livefeed  # noqa: E402
import nntp  # noqa: E402
import peaks  # noqa: E402
import pool  # noqa: E402
import quickcheck  # noqa: E402
import retired  # noqa: E402
import searches  # noqa: E402
import searchrecord  # noqa: E402
import starts  # noqa: E402
import testbed  # noqa: E402
import turns  # noqa: E402
import videolength  # noqa: E402
from common import DEFAULT_TEST_DIR  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(os.path.join(REPO, 'release'))
import versionfile  # noqa: E402

MAIN_SIDES = ['kaijuflow']  # one setup (#185): KaijuFlow; the other test copies stay stopped
ALL_TESTBED = ['altmount-kf', 'kaijuflow']  # what the archived runs reset; a check resets testbed.check_sides
# KaijuFlow's container, with the [KAIJU-STEP] lines, and AltMount's, which only a check of a Version up to 0.8.0 runs
KF_CONTAINER, ALTMOUNT_CONTAINER = br.CLIENT_CONTAINER, 'altmount-kf-test'
GRACE_S = 5
BROWSE_PAUSE_S = 5  # the Browse pause of every check (#205): a viewer reading the page between the list and the play
EXIT_INTERRUPTED = 130  # a check: stopped by Ctrl-C or SIGTERM (130 is the shell's own code for Ctrl-C)


class CapReached(Exception):
    def __init__(self, indexer, time_, where, cut_visit=True):
        super().__init__(f'{indexer} limit reached at {time_} ({where})')
        self.indexer, self.time, self.where, self.cut_visit = indexer, time_, where, cut_visit


class Stop(KeyboardInterrupt):
    """A stop signal other than Ctrl-C (SIGTERM, which `timeout` sends), raised where the command is, so it takes the same
    path as Ctrl-C's KeyboardInterrupt and the command ends the normal way, with status `stopped`."""

    def __init__(self, signal_name):
        super().__init__(signal_name)
        self.signal_name = signal_name


class _PipeSafeStream:
    """Wraps stdout/stderr during a check so a dropped SSH pipe (BrokenPipeError/EPIPE) never kills the run or child procs."""

    def __init__(self, stream):
        self._stream = stream
        self._broken = False

    def _mark_broken(self):
        self._broken = True
        try:
            fd = self._stream.fileno()
        except Exception:  # noqa: BLE001  (StringIO or mock stream in tests)
            return
        if fd in (1, 2):
            try:
                dn = os.open(os.devnull, os.O_WRONLY)
                try:
                    os.dup2(dn, fd)
                finally:
                    os.close(dn)
            except OSError:
                pass

    def write(self, data):
        if self._broken:
            return len(data)
        try:
            return self._stream.write(data)
        except OSError as e:
            if isinstance(e, BrokenPipeError) or e.errno == errno.EPIPE:
                self._mark_broken()
                return len(data)
            raise

    def flush(self):
        if self._broken:
            return
        try:
            self._stream.flush()
        except OSError as e:
            if isinstance(e, BrokenPipeError) or e.errno == errno.EPIPE:
                self._mark_broken()
                return
            raise

    def __getattr__(self, name):
        return getattr(self._stream, name)


@contextlib.contextmanager
def survive_disconnect():
    """Ignore SIGHUP and swallow BrokenPipeError on stdout/stderr so a dropped SSH client cannot abort a check."""
    earlier_hup = None
    if hasattr(signal, 'SIGHUP'):
        try:
            earlier_hup = signal.signal(signal.SIGHUP, signal.SIG_IGN)
        except ValueError:
            earlier_hup = None
    orig_out, orig_err = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = _PipeSafeStream(orig_out), _PipeSafeStream(orig_err)
    try:
        yield
    finally:
        sys.stdout, sys.stderr = orig_out, orig_err
        if earlier_hup is not None:
            try:
                signal.signal(signal.SIGHUP, earlier_hup)
            except ValueError:
                pass


@contextlib.contextmanager
def sigterm_stops():
    """While a run or a record goes, SIGTERM stops it the way Ctrl-C does (raises Stop); the earlier handler comes back after."""
    def stop(signum, frame):
        raise Stop(signal.Signals(signum).name)
    earlier = signal.signal(signal.SIGTERM, stop)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, earlier)


def stop_note(io, stopped_by, stage, plays_done, plays_planned, playing):
    """How a run or a record was stopped, in the one shape both keep (meta.json's `stopped`; brainreport.stopped_text says
    it in words): when, by which signal (from the KeyboardInterrupt or Stop that `stopped_by` is), in which stage, the plays
    done out of those planned as the play lines count them, and the play that was cut off (None between two plays)."""
    return {'time': br.iso(io.now()), 'signal': getattr(stopped_by, 'signal_name', 'SIGINT'), 'stage': stage,
            'plays_done': plays_done, 'plays_planned': plays_planned, 'during': playing}


def finish_after_stop(stopped, command, files):
    """After the first stop: one line says the command is finishing its record, and further Ctrl-C and SIGTERM are ignored
    until it is written. Returns the function that puts the earlier handlers back (it does nothing off the main thread,
    where no handler can be set)."""
    print(f"Stopped by {br.STOP_SIGNALS.get(stopped['signal'], stopped['signal'])}: the {command} is finishing its record "
          f"({files}); a second Ctrl-C is ignored until it is written.", flush=True)
    try:
        earlier = {s: signal.signal(s, signal.SIG_IGN) for s in (signal.SIGINT, signal.SIGTERM)}
    except ValueError:
        return lambda: None
    return lambda: [signal.signal(s, h) for s, h in earlier.items()]


# --------------------------------------------------------------------------- settings

def _read_text(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def _key_path(cfg):
    """The key file: --key-file, else the test folder's indexers.json."""
    return cfg.get('key_file') or os.path.join(cfg['test_dir'], 'indexers.json')


def snapshot_settings(test_dir):
    """Settings of every side with secrets removed: {side: {dotted key: value}}; the settings command's reader (testbed.py)."""
    return testbed.read_settings(test_dir)


def is_best_entry(stream):
    """Whether a Stream of KaijuFlow's list is the Best entry on top (#190): it plays one of the Sources below it, so it is
    no Source itself. Told by its play address, /play/stream/play-entry."""
    return '/play/stream/play-entry' in str(stream.get('url', ''))


def is_never_plays_entry(stream):
    """Whether a Stream is the informational 'Nothing to play' entry (#1359) shown when the Biome's answers exclude
    every Source found: it is no Source itself. Told by its play address, /play/stream/never-plays."""
    return '/play/stream/never-plays' in str(stream.get('url', ''))


def read_list(got):
    """One common.get() of a side's list address read as a list: ({'list_status', 'list_s', 'note', 'sources'}, the
    Streams). A copy that did not answer, or answered with an error or bad JSON, has no Streams and a note saying why;
    `sources` leaves the Best entry and the 'Nothing to play' entry out. A run's visit and a check's visit both read
    their list here."""
    st, h, body, t = got
    out = {'list_status': st, 'list_s': round(t.get('total', t['ready']), 2), 'note': None}
    try:
        streams = json.loads(body or b'{}').get('streams', []) if st == 200 else []
    except ValueError as e:
        streams, out['note'] = [], f'bad JSON: {e}'[:120]
    if st != 200:
        out['note'] = h.get('error') or f'HTTP {st}'
    out['sources'] = sum(1 for s in streams if not is_best_entry(s) and not is_never_plays_entry(s))
    return out, streams


def no_step(name):
    """The step function of a visit nobody follows (#496): told each step's name, it does nothing."""


# --------------------------------------------------------------------------- the real world

class RealIO:
    def __init__(self, cfg):
        self.cfg = cfg
        self.testbed = testbed
        self.repo = REPO
        self.turn = None
        self.with_altmount = False  # whether the last reset started AltMount's test copy

    def now(self):
        return datetime.datetime.now(datetime.timezone.utc)

    def sleep(self, s):
        time.sleep(s)

    def git_info(self):
        commit = subprocess.check_output(['git', '-C', self.repo, 'rev-parse', 'HEAD'], text=True).strip()
        dirty = bool(subprocess.check_output(['git', '-C', self.repo, 'status', '--porcelain', '--untracked-files=no'], text=True).strip())
        return commit, dirty

    def build_inputs_changed(self, since):
        return build_inputs_changed(self.repo, since)

    def snapshot(self):
        return snapshot_settings(self.cfg['test_dir'])

    def setup_report(self, limit):
        return testbed.settings_report(self.cfg['test_dir'], limit)

    def key_state(self, path):
        return read_key_file(path)

    def image_label(self):
        r = subprocess.run(['docker', 'image', 'inspect', IMAGE, '--format', '{{index .Config.Labels "%s"}}' % IMAGE_LABEL],
                           capture_output=True, text=True, timeout=60)
        label = r.stdout.strip()
        return label if r.returncode == 0 and label and label != '<no value>' else None

    def altmount_pool(self):
        """AltMount's pool metrics in the test copy (peaks.pool_of: KaijuFlow's AltMount address and the user it made there),
        read while each play runs (#379); None when this check runs no AltMount or KaijuFlow's config names none."""
        return peaks.pool_of(self.cfg['test_dir']) if self.with_altmount else None

    def altmount_note(self):
        """The sentence saying why AltMount's connection peaks cannot be recorded, with its fix, or None (#405)."""
        return peaks.preflight_note(self.cfg['test_dir'])

    def altmount_image(self):
        """{'image', 'id'} of AltMount's test copy as it runs (docker inspect, read-only), or None when it is not up."""
        if not self.with_altmount:
            return None
        r = subprocess.run(['docker', 'inspect', '-f', '{{.Config.Image}} {{.Image}}', ALTMOUNT_CONTAINER],
                           capture_output=True, text=True, timeout=60)
        parts = r.stdout.split()
        return {'image': parts[0], 'id': parts[1]} if r.returncode == 0 and len(parts) == 2 else None

    def rebuild_image(self, commit):
        build_image(commit, self.repo)

    def command(self, argv, timeout=60, env=None):
        """One `gh` or `docker` command (a check on a Version, #558), run in this repo so gh knows which one; its
        CompletedProcess, output as text."""
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, cwd=self.repo, check=False, env=env)

    def version_file(self, number):
        """(state, the Version file or what is wrong) of Version `number`'s Release (read_version_file)."""
        return read_version_file(number, lambda argv: self.command(argv, env={**os.environ, **OWNER_KEY}))

    def test_image_fingerprints(self):
        """The fingerprints (RepoDigests) of the test image (image_fingerprints), None when there is none."""
        return image_fingerprints(IMAGE, self.command)

    def download_image(self, ref):
        """KaijuFlow's image downloaded by its fingerprint `ref` and made the test image: None, or Docker's error."""
        return download_image(ref, self.command)

    def altmount_fingerprints(self):
        """(the image AltMount's test container was made from, its fingerprints), None when it has no container."""
        return container_fingerprints(ALTMOUNT_CONTAINER, self.command)

    def everyday_containers(self):
        """The running containers of the everyday KaijuFlow, sorted; EverydayUnknown when
        Docker cannot be asked (#560)."""
        return everyday_containers(self.command)

    def stop_everyday(self, names):
        """`docker stop` of the everyday KaijuFlow's containers `names`: None, or Docker's error."""
        return docker_verb('stop', names, self.command)

    def start_everyday(self, names):
        """`docker start` of the everyday KaijuFlow's containers `names` (those the check stopped): None, or Docker's error."""
        return docker_verb('start', names, self.command)

    def load_average(self):
        return os.getloadavg()[0]

    def power(self):
        return read_power()

    def cpu_policy(self):
        return read_cpu_policy()

    def cpu_probe_ms(self):
        return cpu_probe_ms()

    def machine_addresses(self):
        return read_machine_addresses()

    def pinned_addresses(self):
        return read_pinned(self.cfg['test_dir'])

    def dns_answer(self, name, server):
        return read_dns(name, server)

    def port_free(self, port):
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(('0.0.0.0', port))
            except OSError:
                return False
        return True


    def take_turn(self):
        """The live-check lock (#1180, turns.py), kept until `end_turn`: None, or why this check may not start."""
        who = f"brainrun.py {' '.join(sys.argv[1:])}, started by hand"
        self.turn, other = turns.live_play(self.cfg.get('batches', batchgo.BATCHES), who, os.environ, processes, self.sleep)
        return None if self.turn else (f'Another live check runs on this machine: {other}. Only one plays at a time, so this one did not start: nothing was '
                                       'stopped or played. Wait until that one has ended, then give this command again.')

    def end_turn(self):
        if self.turn:
            self.turn.close()

    def preflight(self, seen=None, stop_everyday=None):
        return checked(self.cfg, self, seen, stop_everyday)

    def tvdb_state(self):
        return testbed.tvdb_state(self.cfg['test_dir'])

    def marker(self):
        return br.read_json(os.path.join(self.cfg['store'], 'LIMIT_REACHED.json'))

    def start_standin(self, logpath, mode='replay', wait=True):
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'indexer_standin.py')
        port = self.cfg.get('standin_port', 1340)
        self.standin_log = logpath
        log = open(logpath, 'w')
        cmd = [sys.executable, '-I', script, '--mode', mode, '--store', self.cfg['store'],
               '--list', self.cfg['listname'], '--port', str(port), '--bind', '0.0.0.0']
        if mode == 'record':
            cmd += ['--config', _key_path(self.cfg)]
        elif not wait:
            cmd.append('--no-wait')
        proc = subprocess.Popen(cmd, stderr=log, stdout=subprocess.DEVNULL)
        end = time.time() + 20
        while time.time() < end:
            try:
                urllib.request.urlopen('http://127.0.0.1:%d/_standin/status' % port, timeout=2)
                break
            except OSError:
                time.sleep(0.3)
        else:
            proc.terminate()
            raise RuntimeError('indexer stand-in did not start')

        class Handle:
            def stop(self):
                proc.terminate()
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                log.close()
        return Handle()

    def standin_lines(self):
        """The stand-in's log so far, one entry per line."""
        return (_read_text(self.standin_log) or '').splitlines()

    def standin_line_count(self):
        return len(self.standin_lines())

    def reset(self, sides, log=print):
        since = br.iso(self.now())
        self.with_altmount = 'altmount-kf' in sides
        self.testbed.reset(self.cfg['test_dir'], sides, log=log)
        problems = self.testbed.check_empty(self.cfg['test_dir'], sides)
        if problems:
            raise RuntimeError('a test Backend is not empty after reset: ' + '; '.join(problems[:3]))
        if 'kaijuflow' in sides:
            self.testbed.wait_distributor(self.cfg['test_dir'], lambda: self.logs(KF_CONTAINER, since))
            log('the Yamata Reactor is in use: it alone reaches Usenet')

    def _compose(self, verb, *services):
        return self.testbed._run(self.testbed.compose_cmd(self.cfg['test_dir'], verb, *services))

    def stop_all(self):
        self._compose('stop')

    def set_head_start(self, enabled):
        """Updates ONLY `play.whenToResolve` in KaijuFlow's test config (#1009)."""
        return self.testbed.set_head_start(self.cfg['test_dir'], enabled)

    def check_visit(self, kind, vid, browse_pause_s, watch=None, step=no_step):
        """One title's list and press of Best (check_visit_answer), the press watched when `watch` (a full check's,
        fullcheck.watched_press). `step(name)` is told the Browse pause, the press and the watch as each starts (#496)."""
        got = common.get(f'{list_base(self.cfg)}/stream/{kind}/{vid}.json', timeout=180, limit=0)
        return check_visit_answer(got, lambda s: fullcheck.watched_press(
            common.play_stream(s, timeout=quickcheck.PLAY_TIMEOUT_S, measure=videolength.seconds), s, kind, watch,
            started=lambda: step(VISIT_STEPS['watch']), on_skip=getattr(step, 'on_skip', None),
            on_phase=getattr(step, 'on_phase', None), on_seek=getattr(step, 'on_seek', None),
            on_buffer=getattr(step, 'on_buffer', None)), browse_pause_s, self.sleep, step)

    def check_visit_stress(self, kind, vid, browse_pause_s, on_phase=None, step=no_step):
        """Scene 1 (#1009): list, pause, press Best, then run the 10-minute stress & lag watch."""
        got = common.get(f'{list_base(self.cfg)}/stream/{kind}/{vid}.json', timeout=180, limit=0)
        return check_visit_answer(got, lambda s: fullcheck.watched_press(
            common.play_stream(s, timeout=quickcheck.PLAY_TIMEOUT_S, measure=videolength.seconds), s, kind, fullcheck.LONG_FILM,
            started=lambda: step(VISIT_STEPS['watch']), on_skip=getattr(step, 'on_skip', None),
            on_phase=on_phase, on_seek=getattr(step, 'on_seek', None),
            on_buffer=getattr(step, 'on_buffer', None)), browse_pause_s, self.sleep, step)

    def check_visit_distributor_stop(self, kind, vid, browse_pause_s, stop_distributor, step=no_step):
        """Scene 2 (#1006): list, pause, press Best, then watch while stopping the Distributor mid-film."""
        got = common.get(f'{list_base(self.cfg)}/stream/{kind}/{vid}.json', timeout=180, limit=0)

        def play(stream):
            res = common.play_stream(stream, timeout=quickcheck.PLAY_TIMEOUT_S, measure=videolength.seconds)
            if not res.get('plays') or not res.get('size'):
                return res
            step(VISIT_STEPS['watch'])
            w = fullcheck.watch_with_distributor_stop(
                fullcheck.url_reader(stream['url']), res['size'], fullcheck.bitrate(res['size'], kind),
                time.monotonic, time.sleep, stop_distributor)
            return {**res, 'watch': w}
        return check_visit_answer(got, play, browse_pause_s, self.sleep, step)

    def list_only(self, kind, vid):
        """Scene 3 (#1006): fetches a title's list and returns (list_info, best_stream_or_None)."""
        got = common.get(f'{list_base(self.cfg)}/stream/{kind}/{vid}.json', timeout=180, limit=0)
        out, streams = read_list(got)
        best = next((s for s in streams if is_best_entry(s)), None)
        out.update(play=None, browse_pause_s=0, best=best is not None)
        return out, best

    def press_stream(self, stream, kind, watch=None, step=no_step):
        """Scene 3 (#1006): presses a previously saved Best stream URL and watches it."""
        step(VISIT_STEPS['press'])
        return fullcheck.watched_press(
            common.play_stream(stream, timeout=quickcheck.PLAY_TIMEOUT_S, measure=videolength.seconds), stream, kind, watch,
            started=lambda: step(VISIT_STEPS['watch']), on_skip=getattr(step, 'on_skip', None),
            on_seek=getattr(step, 'on_seek', None), on_buffer=getattr(step, 'on_buffer', None))

    def stop_distributor(self):
        """Scene 2 (#1006): kills ONLY `/app/kaiju-distributor` inside `kaijuflow-test`."""
        script = (
            'killed=0; for p in /proc/[0-9]*; do pid="${p#/proc/}"; [ "$pid" = "$$" ] && continue; '
            "if tr '\\0' ' ' < \"$p/cmdline\" 2>/dev/null | grep -qE '/app/(yamata-reactor/)?[k]aiju-distributor'; then "
            'kill -9 "$pid" && killed=$((killed + 1)); fi; done; [ "$killed" -gt 0 ]'
        )
        r = subprocess.run(['docker', 'exec', KF_CONTAINER, 'sh', '-c', script], capture_output=True, text=True, timeout=15)
        if r.returncode != 0:
            raise RuntimeError(f'could not stop kaiju-distributor in {KF_CONTAINER}: {(r.stderr or r.stdout).strip() or f"exit {r.returncode}"}')

    def forget_lists(self, log=print):
        """Scene 3 (#1006): stops kaijuflow, deletes play-sessions.json and regeneration-groups.json, starts it again
        and waits for the Distributor."""
        since = br.iso(self.now())
        self.testbed.forget_lists(self.cfg['test_dir'], log=log)
        self.testbed.wait_distributor(self.cfg['test_dir'], lambda: self.logs(KF_CONTAINER, since))
        log('forget lists: the Distributor is in use again')

    def restart_kaijuflow(self, log=print):
        """Scene 3 (#1300): restarts kaijuflow without wiping its library/disk cache or session files, then waits
        for HTTP ready and the Distributor."""
        since = br.iso(self.now())
        if self._compose('stop', 'kaijuflow') != 0:
            raise RuntimeError('docker compose stop kaijuflow failed; warm restart aborted')
        if self._compose('up', 'kaijuflow') != 0:
            raise RuntimeError('docker compose up kaijuflow failed during warm restart')
        self.testbed.wait_ready('kaijuflow')
        self.testbed.wait_distributor(self.cfg['test_dir'], lambda: self.logs(KF_CONTAINER, since))
        log('warm restart: kaijuflow is up with library and cache kept')

    def browse(self, kind, vid):
        """A title's list asked for and left (a full check's viewer, run_viewer_step): read_list's answer."""
        return read_list(common.get(f'{list_base(self.cfg)}/stream/{kind}/{vid}.json', timeout=180, limit=0))[0]

    def search_by_name(self, title):
        return fullcheck.found_by_name(pool.tmdb_getter(self.cfg['test_dir']), title)

    def next_episode(self, title, check):
        """The episode after a TV title (fullcheck.next_episode), written to the ledger for `check` before it is played,
        as a drawn title is; None when there is none."""
        today = self.now()
        got = fullcheck.next_episode(pool.tmdb_getter(self.cfg['test_dir']), title, today.date().isoformat())
        if got:
            draw.add_to_ledger(self.cfg['ledger'], [got], check, today.isoformat(timespec='seconds'))
        return got

    def rng(self):
        return random.Random()

    def draw_titles(self, check, kinds):
        """New titles of the kinds from TMDB (draw.draw), written to the ledger before they are played."""
        today = self.now()
        titles = draw.draw(pool.tmdb_getter(self.cfg['test_dir']), draw.read_ledger(self.cfg['ledger']), kinds,
                           random.Random(), today.date().isoformat(), say=lambda line: print(f'drawn {line}', flush=True))
        draw.add_to_ledger(self.cfg['ledger'], titles, check, today.isoformat(timespec='seconds'))
        return titles

    def drill_title(self, imdb, episode):
        """(title, named_by) of a Drill-down no earlier evidence folder names (#272): from TMDB, or for an episode TMDB
        does not know, from Cinemeta as a Stremio viewer numbers it (#401)."""
        return drill.name_title(pool.tmdb_getter(self.cfg['test_dir']), drill.cinemeta_getter(), imdb, episode)

    def title_names(self, title):
        return quickcheck.tmdb_names(pool.tmdb_getter(self.cfg['test_dir']), title)

    def title_runtime(self, title):
        return quickcheck.tmdb_runtime(pool.tmdb_getter(self.cfg['test_dir']), title)

    def title_facts(self, title):
        """What TMDB says of a title that its soup is read from (searchrecord.tmdb_facts, #426)."""
        return searchrecord.tmdb_facts(pool.tmdb_getter(self.cfg['test_dir']), title)

    def search_flow_version(self, commit):
        """Search Flow's rule version at the image's commit, read from this repo (searchrecord.search_flow_version)."""
        return searchrecord.search_flow_version(os.path.dirname(os.path.abspath(__file__)), commit)

    def search_memory(self):
        """KaijuFlow's Search memory in its test copy after the check (config/search-memory.json), None when it has none."""
        return br.read_json(os.path.join(self.cfg['test_dir'], 'config', 'search-memory.json'))

    def allowance_left(self):
        return allowance.left(self.cfg)

    def fix(self, fixes):
        return run_fixes(self.cfg, fixes, self.stop_all)

    def ping_answers(self, slugs):
        return ping_search(_key_path(self.cfg), slugs, self.cfg.get('standin_port', 1340), self.cfg.get('runs_root'))

    def open_check_store(self, run_dir):
        """The check's own empty store for the stand-in, in the test folder; the stand-in and the cap rule read it from cfg."""
        path = os.path.join(self.cfg['test_dir'], CHECK_STORE_DIR, os.path.basename(run_dir))
        os.makedirs(path)
        self.cfg['store'], self.cfg['listname'] = path, CHECK_LIST

    def check_answers(self):
        """The folder of the check's stored answers (the stand-in's list in the check's own store), or None outside a check."""
        store = self.cfg.get('store') or ''
        if os.path.basename(os.path.dirname(store)) != CHECK_STORE_DIR:
            return None
        return os.path.join(store, self.cfg['listname'])

    def altmount_file(self, path):
        """The bytes of one of AltMount's failed NZBs, named by its container path (`/config/.nzbs/failed/<category>/<name>.nzb`,
        as its "Moved failed NZB" line names it), read from its test copy's config folder; None for any other path or a file
        that is gone (the one narrow exception to the guard, #280)."""
        rel = os.path.normpath(path)
        parts = rel.split(os.sep)
        if parts[:4] != ['', 'config', '.nzbs', 'failed'] or len(parts) < 5 or not rel.endswith('.nzb') or '..' in parts:
            return None
        full = os.path.join(self.cfg['test_dir'], 'altmount-kf', rel.lstrip(os.sep))
        root = os.path.realpath(os.path.join(self.cfg['test_dir'], 'altmount-kf', 'config', '.nzbs', 'failed'))
        if not os.path.realpath(full).startswith(root + os.sep):
            return None
        try:
            with open(full, 'rb') as f:
                return f.read()
        except OSError:
            return None

    def indexer_search(self):
        """The live search Clues' stand-in (#287): searches sent to the switched-on indexers through the stand-in's own
        code, on a free loopback port of its own (the check's stand-in may still be letting go of its port), counted by
        the allowance."""
        return StandinSearch(_key_path(self.cfg), 0, self.cfg.get('runs_root'))

    def usenet(self):
        """The live Clues' one read-only connection to the test copy's Usenet provider (#284; #1415), opened at its first
        command."""
        return nntp.Usenet(login=nntp.provider(test_dir=self.cfg['test_dir']))

    def start_diagnosing_agent(self, cases, ids, run_dir):
        """The diagnosing agent on the check's open Case logs (#287): a herdr agent in the agents workspace, else claude -p. In
        the folder AGENT_DIR names, else this checkout."""
        return caselog.start_agent(cases, ids, run_dir, cwd=os.environ.get(AGENT_DIR) or caselog.REPO)

    def tracker(self):
        """The issue tracker a check files its fix tickets with (#288): this repo's GitHub Issues through gh."""
        return fixing.GitHub()

    def alert(self, line):
        """Notify the owner in one line when desktop notifications are available."""
        if shutil.which('notify-send'):
            subprocess.run(['notify-send', 'Codename: Kaiju', line], timeout=30, check=False)

    def secret_values(self):
        """The test copies' secret values (key files, logins, keys), for scrubbing what a check keeps; never shown."""
        return testbed.secret_values(self.cfg['test_dir'])

    def close_check_store(self):
        store = self.cfg.get('store') or ''
        if os.path.basename(os.path.dirname(store)) == CHECK_STORE_DIR:
            shutil.rmtree(store, ignore_errors=True)

    def logs(self, container, since):
        if container not in self.testbed.TEST_CONTAINERS:
            raise ValueError('not a test container: ' + container)
        if container not in self._containers().values():
            return ''  # not part of this check
        r = subprocess.run(['docker', 'logs', '--timestamps', '--since', since, container], capture_output=True, text=True, timeout=60)
        return r.stdout + r.stderr

    def follow_logs(self, container, since, on_line):
        """Follows a test container's log as it is written (`docker logs -f`, #1006)."""
        if container not in self.testbed.TEST_CONTAINERS:
            raise ValueError('not a test container: ' + container)
        return livefeed.LogFollower(container, since, on_line).start()

    def _containers(self):
        """The test containers this check runs: {label: container}."""
        return {'kaiju': KF_CONTAINER, **({'altmount': ALTMOUNT_CONTAINER} if self.with_altmount else {})}

    def provider_connections(self):
        """Open provider connections in each running test container (_containers), counted from `/proc/<pid>/net/tcp` and `tcp6` (#1006)."""
        if not hasattr(self, '_conn_reader'):
            self._conn_reader = livefeed.ContainerConnections(self._containers())
        return self._conn_reader()

    def container_resources(self):
        """1-second container RAM (RSS MB) and CPU seconds reader for each running test container (#1300), or None."""
        cls = getattr(livefeed, 'ContainerResources', None)
        if cls is None:
            return None
        return cls(self._containers()).read

    def distributor_open(self):
        """The Distributor's own open-connection count, or None when not exposed outside the container (#1006)."""
        return None

    def distributor_live(self):
        """The Distributor's live piece-map and connection-split snapshot, or None when unavailable."""
        return livefeed.fetch_distributor_live(KF_CONTAINER)


def build_image(commit, repo, popen=subprocess.Popen, run=subprocess.run):
    """Builds kaijuflow:test from the commit itself (an archive of HEAD piped into `docker build -`), so a file that is untracked
    or ignored can never get into an image whose label names that commit."""
    archive = popen(['git', '-C', repo, 'archive', 'HEAD'], stdout=subprocess.PIPE)
    try:
        run(['docker', 'build', '--label', f'{IMAGE_LABEL}={commit}', '-t', IMAGE, '-'], stdin=archive.stdout, check=True, timeout=1800)
    finally:
        archive.stdout.close()
        archive.wait()


# --------------------------------------------------------------------------- a check on a Version (#558, ADR 0018)

# The Version file's format: the app's release/versionfile.py, its one home (also publishversion.py's).


OWNER_KEY = {}  # GH_TOKEN, when the owner started this with `ck-owner`: for a draft's Version file only (RealIO.version_file)


def take_owner_key(env):
    """Moves the owner's key, which `ck-owner` puts in the environment, to OWNER_KEY: nothing else this starts gets it, above
    all no diagnosing agent."""
    if 'GH_TOKEN' in env:
        OWNER_KEY['GH_TOKEN'] = env.pop('GH_TOKEN')
    for name in [n for n in env if n.startswith('GIT_CONFIG_') and n.split('_')[2] in ('COUNT', 'KEY', 'VALUE')]:
        del env[name]


def _first_line(text):
    return next((line.strip() for line in (text or '').splitlines() if line.strip()), 'no answer')


def read_version_file(number, command):
    """(state, value) of Version `number`'s Version file, read only through `gh` from its Release, draft or published.

    'ok' and the file's dict; 'no-release'; 'no-file' and whether the Release is a draft; 'unreadable' and why;
    'gh' and gh's own first line, when gh could not be asked."""
    tag = versionfile.tag(number)
    r = command(['gh', 'release', 'view', tag, '--repo', versionfile.REPO, '--json', 'tagName,isDraft,assets'])
    if r.returncode != 0:
        return ('no-release', None) if 'release not found' in (r.stderr or '') else ('gh', _first_line(r.stderr))
    release = json.loads(r.stdout)
    if versionfile.FILE not in [a.get('name') for a in release.get('assets') or []]:
        return 'no-file', bool(release.get('isDraft'))
    r = command(['gh', 'release', 'download', tag, '--repo', versionfile.REPO, '--pattern', versionfile.FILE, '--output', '-'])
    if r.returncode != 0:
        return 'gh', _first_line(r.stderr)
    try:
        v = json.loads(r.stdout)
    except ValueError:
        return 'unreadable', 'it is not JSON'
    why = versionfile.fault(v, number)
    return ('unreadable', why) if why else ('ok', v)


def has_fingerprints(fingerprints):
    """What an image has, as a refusal says it: `the fingerprint <f>, ...`, or `no fingerprint` (one built here)."""
    return f"the fingerprint {', '.join(fingerprints)}" if fingerprints else 'no fingerprint'


def holds_fingerprint(ref, fingerprints):
    """Whether an image whose fingerprints (RepoDigests) are `fingerprints` is the image `ref` names: the digest names
    the image's content, whichever repository holds it."""
    want = versionfile.fingerprint_of(ref)
    return want is not None and any(versionfile.fingerprint_of(f) == want for f in fingerprints or ())


def image_fingerprints(image, command):
    """The RepoDigests of a local image, None when there is no such image. One built here has its own (brain's containerd
    image store gives `kaijuflow@sha256:<its id>`; the classic store gives []), never a Version's."""
    r = command(['docker', 'image', 'inspect', image, '--format', '{{json .RepoDigests}}'])
    if r.returncode != 0:
        return None
    return json.loads(r.stdout or 'null') or []


def container_fingerprints(container, command):
    """(the image a container, running or stopped, was made from as its compose file names it, the RepoDigests of that
    image), None when there is no container."""
    r = command(['docker', 'inspect', '-f', '{{.Config.Image}} {{.Image}}', container])
    parts = r.stdout.split() if r.returncode == 0 else []
    if len(parts) != 2:
        return None
    return parts[0], image_fingerprints(parts[1], command) or []


def download_image(ref, command):
    """`docker pull` of the image `ref` names by its fingerprint, then tagged as the test image: None, or Docker's error."""
    for argv, timeout in ((['docker', 'pull', ref], 1800), (['docker', 'tag', ref, IMAGE], 60)):
        r = command(argv, timeout=timeout)
        if r.returncode != 0:
            return _first_line(r.stderr)
    return None


# The everyday KaijuFlow's compose projects: checkwatch.EVERYDAY_PROJECTS (#952).
COMPOSE_PROJECT = 'com.docker.compose.project'  # the label Compose puts on each container of a project
EVERYDAY_FLAG = '--stop-everyday-kaijuflow'
AGENT_DIR = 'KF_AGENT_DIR'  # set by batchcheck.py (#667): an agent in its temporary copy could bring the copy into a PR
EVERYDAY_NOTE = 'stopped-everyday-kaijuflow'  # in a check's folder: the check stopped the everyday KaijuFlow, and after


class EverydayUnknown(Exception):
    """Docker could not be asked which containers of the everyday KaijuFlow run: its first line."""


def everyday_rows(command, all_of_them=False, labels=(COMPOSE_PROJECT,)):
    """[name, *`labels`] of each running container of the everyday KaijuFlow (`all_of_them`: the stopped ones too), under
    either name (#560, #757). Docker's label filter is an exact match, and each line's project is read back too, so a -dev or
    -test project is never taken for it. Two filters would both have to fit, so each name is asked for by itself."""
    rows = []
    for project in EVERYDAY_PROJECTS:
        r = command(['docker', 'ps', *(['-a'] if all_of_them else []), '--filter', f'label={COMPOSE_PROJECT}={project}',
                     '--format', '\\t'.join(['{{.Names}}', *('{{.Label "%s"}}' % label for label in labels)])])
        if r.returncode != 0:
            raise EverydayUnknown(_first_line(r.stderr))
        lines = ([p.strip() for p in line.split('\t')] for line in r.stdout.splitlines())
        rows += [p for p in lines if len(p) == 1 + len(labels) and p[0] and p[1] == project]
    return rows


def everyday_containers(command):
    """The names of the everyday KaijuFlow's running containers, sorted."""
    return sorted(row[0] for row in everyday_rows(command))


def docker_verb(verb, names, command):
    """`docker stop|start <names>`: None, or Docker's error (a command that could not run says why)."""
    try:
        r = command(['docker', verb, *names], timeout=180)
    except (OSError, subprocess.SubprocessError) as e:
        return batchgo.kf_state.in_words(e)
    return _first_line(r.stderr) if r.returncode != 0 else None


def everyday_text(names, the='The'):
    """The everyday KaijuFlow named with its running containers, as a sentence starts (or `the='the'` within one)."""
    return f"{the} everyday Codename: Kaiju ({', '.join(names)})"


class LookupFailed(Exception):
    """A reader of the machine's own state (#217) got no answer; the message says how, to finish a sentence."""


def _ask(argv, run=None):
    """The output of a read-only command, or LookupFailed saying how it failed. `run` stands in for subprocess.run."""
    try:
        r = (run or subprocess.run)(argv, capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        raise LookupFailed(f'{argv[0]} is not installed') from None
    except OSError as e:
        raise LookupFailed(f'{argv[0]} could not start: {e.strerror or e}') from None
    except subprocess.TimeoutExpired:
        raise LookupFailed(f'{argv[0]} gave no answer within 30 s') from None
    if r.returncode != 0:
        said = [line.strip() for line in f'{r.stdout or ""}\n{getattr(r, "stderr", "") or ""}'.splitlines() if line.strip()]
        raise LookupFailed(f'{argv[0]} stopped with exit code {r.returncode}' + (f': "{said[-1]}"' if said else ''))
    return r.stdout


def read_machine_addresses(run=None):
    """Every address this machine has now, on any interface, read with `ip -j addr show` (read-only), as ipaddress objects.
    LookupFailed when ip is missing, fails, or lists no address."""
    out = _ask(['ip', '-j', 'addr', 'show'], run)
    try:
        found = [_address(a.get('local')) for link in json.loads(out) for a in link.get('addr_info', [])]
    except (ValueError, TypeError, AttributeError):
        raise LookupFailed('ip -j addr show printed nothing readable') from None
    if not any(found):
        raise LookupFailed('ip -j addr show lists no address')
    return [a for a in found if a]


def read_dns(name, server, run=None):
    """The addresses `server` answers for `name`, read with `dig +short` (the CNAMEs it prints first are left out), as
    ipaddress objects; [] when the server has none. LookupFailed when dig is missing, fails or times out."""
    out = _ask(['dig', '+short', '+time=3', '+tries=2', name, '@' + server], run)
    return [a for a in map(_address, out.split()) if a]


def _sys_text(path):
    """The first line of a /sys file, stripped; None when it cannot be read."""
    try:
        with open(path) as f:
            return f.readline().strip()
    except OSError:
        return None


def read_power(root=None):
    """'battery' when the machine has a Mains supply (the AC adapter) and none of its Mains supplies is online, else 'ac' (#262).
    A machine with no Mains supply listed (a desktop) is 'ac'. A Mains supply whose `online` cannot be read counts as not online."""
    root = root or POWER_SUPPLY_ROOT
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return 'ac'
    mains = [n for n in names if _sys_text(os.path.join(root, n, 'type')) == 'Mains']
    if mains and not any(_sys_text(os.path.join(root, n, 'online')) == '1' for n in mains):
        return 'battery'
    return 'ac'


def read_cpu_policy(root=None):
    """The first CPU's frequency policy (#262): {'governor', 'energy_preference'}, each only when it can be read."""
    root, out = root or CPUFREQ_ROOT, {}
    for key, name in (('governor', 'scaling_governor'), ('energy_preference', 'energy_performance_preference')):
        value = _sys_text(os.path.join(root, name))
        if value:
            out[key] = value
    return out


def probe_work(rounds):
    """The CPU probe's work: `rounds` steps of integer arithmetic in one thread, the same every time."""
    x = 0
    for i in range(rounds):
        x = (x * 1103515245 + 12345 + i) & 0xFFFFFFFF
    return x


def cpu_probe_ms(rounds=None, clock=time.perf_counter, work=probe_work):
    """How long the CPU probe's fixed work took, in whole milliseconds (#262): about 1 s on Brain plugged in; more on a slower CPU."""
    start = clock()
    work(rounds or PROBE_ROUNDS)
    return round((clock() - start) * 1000)


def _env_value(path, key):
    """The value of `key` in a compose .env file (KEY=VALUE lines, quotes taken off); None when the file or the key is missing.
    Only that key is kept: the file holds secrets."""
    try:
        with open(path) as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    for line in lines:
        name, eq, value = line.strip().removeprefix('export ').partition('=')
        if eq and name.strip() == key:
            value = value.strip()
            return value[1:-1] if len(value) > 1 and value[0] == value[-1] and value[0] in '"\'' else value
    return None


def read_pinned(test_dir):
    """The two addresses the test setup pins (#217), and nothing else of the files they are in: `HOST_IP` from the test
    folder's .env, and the host of KaijuFlow's `altmountUrl` (its login, if any, left out). `altmount_url` says whether that
    URL is 'set', 'missing', or set but naming 'no host' (no http:// in front, say). `HOST_IP` and `altmount_host` are None
    when there is none."""
    url = (br.read_json(os.path.join(test_dir, 'config', 'config.json')) or {}).get('altmountUrl')
    try:
        host = urllib.parse.urlsplit(url).hostname if isinstance(url, str) else None
    except ValueError:
        host = None
    return {'HOST_IP': _env_value(os.path.join(test_dir, '.env'), 'HOST_IP') or None, 'altmount_host': host or None,
            'altmount_url': 'missing' if url in (None, '') else 'set' if host else 'no host'}


def _address(text):
    """`text` as an ipaddress object, so 2001:DB8::1 and 2001:db8:0::1 are one address; None when it is not an address."""
    try:
        return ipaddress.ip_address(text)
    except (ValueError, TypeError):
        return None


def list_base(cfg):
    """The address every side's list is asked of: KaijuFlow's test copy (the one-page side is the same copy, patched)."""
    return f"http://localhost:1338/{cfg['user_id']}"


# --------------------------------------------------------------------------- the preflight (spec #72, ticket #74)

IMAGE_LABEL = 'kaijuflow.commit'
# The build inputs and whether they changed: checkwatch.BUILD_INPUTS (#952).
# The copies whose indexers the preflight checks: KaijuFlow alone, since it searches and AltMount only streams; the test
# copy of AltMount has its indexers switched off and the preflight does not read them (#302).
INDEXER_SIDES = ('kaijuflow',)
# The settings every test copy is expected to have, and how the preflight compares a copy with them: expected_settings.py.


# A busy machine made the cold lists of #205's baseline with the Browse pause 30-70% slower. It never stops or holds up a
# check: the report says so (#612). Only a retired timed run (archive/retired_run.py) starts on an idle machine alone (#217).
BUSY_LOAD = quickcheck.BUSY_LOAD
# An image build by this preflight loads the machine itself: the load check then waits up to this long for it to settle.
SETTLE_AFTER_BUILD_S, SETTLE_POLL_S = 180, 10
# A run on battery is slower (#249: the same code's warm lists 20-25% slower): a run or a record starts plugged in (#262).
POWER_SUPPLY_ROOT = '/sys/class/power_supply'
CPUFREQ_ROOT = '/sys/devices/system/cpu/cpu0/cpufreq'
# The CPU probe's fixed work (#262), run by a run's preflight after the load check: about 1 s on Brain, the same every run.
PROBE_ROUNDS = 12_000_000
# The router has answered Newshosting's name with a dead 10.x address (2026-11-17): every Usenet read then fails.
NEWS_HOST, ROUTER, SINKHOLE = 'news.newshosting.com', '192.168.4.1', ipaddress.ip_network('10.0.0.0/8')


class Problem(str):
    """A preflight sentence (it is the text), with the safe fixes `--fix` may run for it (#303): Rebuild, ApplySettings,
    PrivateKeyFile or SwitchIndexer. A sentence with none names a fix the owner or the lead makes."""

    def __new__(cls, text, *fixes):
        out = super().__new__(cls, text)
        out.fixes = fixes
        return out


@dataclasses.dataclass(frozen=True)
class Rebuild:
    """The test image built again: --fix does it by turning on --rebuild-image, so run_fixes has nothing to do."""
    stops_copies = False
    name = 'rebuild'

    def run(self, cfg):
        return []


@dataclasses.dataclass(frozen=True)
class ApplySettings:
    """The expected settings written into one test copy (`testbed.py apply <side>`)."""
    side: str
    stops_copies = True

    @property
    def name(self):
        return f'apply {self.side}'

    def run(self, cfg):
        return testbed.apply_expected(cfg['test_dir'], self.side, cfg.get('expected_settings'))


@dataclasses.dataclass(frozen=True)
class PrivateKeyFile:
    """The key file made readable only by its owner (chmod 600)."""
    path: str
    stops_copies = False
    name = 'key_mode'

    def run(self, cfg):
        os.chmod(self.path, 0o600)
        return [f'the key file {self.path} made readable only by you (chmod 600).']


@dataclasses.dataclass(frozen=True)
class SwitchIndexer:
    """An indexer switched on or off in both the key file and KaijuFlow (`testbed.py indexer on|off <slug>`)."""
    verb: str  # 'on' or 'off'
    slug: str
    stops_copies = True

    @property
    def name(self):
        return f'indexer {self.verb}'

    def run(self, cfg):
        return testbed.indexer_command(cfg['test_dir'], [self.verb, self.slug])


FIX = ' (--fix runs it)'  # said in a sentence whose fix --fix runs
FIX_ROUNDS = 3  # --fix runs the preflight at most this many times more
ADD_INDEXER = allowance.add_command  # the indexer command that writes an indexer's entry from the stash, limits with it
TESTBED = 'python3 -I tools/brain/testbed.py'


class VersionRefused(Exception):
    """A check on a Version (#558) that cannot go on: its one sentence says why and what to do."""


class PreflightFailed(Exception):
    def __init__(self, problems):
        super().__init__(' '.join(problems))
        self.problems = problems


def read_key_file(path):
    """(state, switched-on indexer slugs) of the key file. Only the names and switches are read, so new per-indexer settings
    do no harm; an entry with "enabled": false is switched off (testbed.py indexer off, #302), one with no switch is on.

    state: 'missing', 'open' (readable by others), 'unreadable' or 'ok'.
    """
    try:
        mode = os.stat(path).st_mode
    except OSError:
        return 'missing', []
    if mode & 0o077:
        return 'open', []
    data = br.read_json(path)
    names = data.get('indexers') if isinstance(data, dict) else None
    if not isinstance(names, dict):
        return 'unreadable', []
    return 'ok', sorted(str(k) for k, v in names.items() if not (isinstance(v, dict) and v.get('enabled') is False))


def _list(items):
    return ', '.join(items) if items else 'none'


def image_state(label, head, inputs_changed):
    """Whether the test image holds the code of the commit `head`, given the commit its label names.

    'current': it does (same commit, or no build input changed in between); 'stale': a build input changed since the image's
    commit; 'unknown': git cannot compare the two (the repository does not have the image's commit); 'missing': no image, or
    no label on it. `inputs_changed(commit)` answers True, False or None and is only asked when the two commits differ.
    """
    if not label:
        return 'missing'
    if label == head:
        return 'current'
    return {False: 'current', True: 'stale'}.get(inputs_changed(label), 'unknown')


# The copies whose config is YAML (AltMount's config.yaml), read by br.flatten_yaml: every value as text, list entries by position.
YAML_COPIES = testbed.YAML_CONFIGS


def _as_yaml_read(value, prefix):
    """An expected value as br.flatten_yaml reads the same setting from AltMount's config.yaml: list entries tagged by position
    ([0], [1], ...), numbers, true, false and null as text, `key: ""` left out (the reader skips it), [] and {} for empty ones."""
    out = {}
    if isinstance(value, (dict, list)):
        items = value.items() if isinstance(value, dict) else ((f'[{i}]', v) for i, v in enumerate(value))
        for k, v in items:
            out.update(_as_yaml_read(v, prefix + k if k.startswith('[') else f'{prefix}.{k}'))
        if not value:
            out[prefix] = '[]' if isinstance(value, list) else '{}'
    elif value != '':
        out[prefix] = value if isinstance(value, str) else json.dumps(value)
    return out


def setting_differences(expected, settings, file=None, apply=None):
    """One sentence per setting of a test copy that differs from the expected settings; [] when every copy matches.

    expected: the entries of the expected settings file (load_expected_settings). settings: {side: {dotted name: value}}, as
    the settings reader gives them (testbed.read_settings). file: where the expected settings file is, for the first
    sentence, which also says what to do (the others stay short). apply: the copy whose `testbed.py apply` command the first
    sentence names (the preflight asks one copy at a time).
    """
    out = []

    def say(start, end):
        first = not out
        command = f" ({TESTBED} apply {apply} writes the file's settings into it; --fix runs it)" if apply else ''
        out.append(f"{start} the expected settings file{f' ({file})' if first and file else ''} {end}"
                   + (f": change the test copy's config{command}, or the file if the copy's value is the intended one." if first else '.'))

    for entry in expected:
        for side in entry['copies']:
            copy_name, have = testbed.SETTINGS[side]['short'], settings.get(side) or {}
            if not have or '(file missing)' in have:  # a config that cannot be read: the other preflight checks say so
                continue
            for name, value in ((n, v) for wild, v in entry['settings'].items() for n in expand_names(wild, have)):
                flat = _as_yaml_read(value, name) if side in YAML_COPIES else br.flatten(value, name)
                want, got = _settings_at(flat, name), _settings_at(have, name)
                gaps = []  # a setting, a rule or a section one of the two lacks as a whole, each named once
                for k in want:
                    if k not in got:
                        gap = (_whole_gap(k, name, got), 'missing')
                        if gap not in gaps:
                            gaps.append(gap)
                            say(f'{copy_name} has no {gap[0]} setting, but', 'has one')
                    elif got[k] != want[k] and isinstance(got[k], list) and isinstance(want[k], list):
                        copy_list, expected_list = got[k], want[k]
                        n = next((i for i, (a, b) in enumerate(zip(copy_list, expected_list)) if a != b), min(len(copy_list), len(expected_list)))
                        if n >= len(copy_list):
                            say(f'{copy_name} has no {k} entry {n + 1}, but', f'says {_show(expected_list[n])}')
                        elif n >= len(expected_list):
                            say(f'{copy_name} has {k} entry {n + 1} set to {_show(copy_list[n])}, but', f'has no entry {n + 1}')
                        else:
                            say(f'{copy_name} has {k} entry {n + 1} set to {_show(copy_list[n])}, but',
                                f'says {_show(expected_list[n])} (the first entry that differs)')
                    elif got[k] != want[k]:
                        say(f'{copy_name} has {k} set to {_show(got[k])}, but', f'says {_show(want[k])}')
                for k in got:
                    if got[k] in EMPTY and _settings_at(want, k):  # an empty list where the file has entries: named once above
                        continue
                    gap = (_whole_gap(k, name, want), 'extra')
                    if k not in want and gap not in gaps:
                        gaps.append(gap)
                        say(f'{copy_name} has a {gap[0]} setting that', 'does not have')
    return out


# The check's search (#303): one one-result search per switched-on indexer through the stand-in, so a wrong key, an
# expired account or a down indexer refuses the check before titles are drawn. A search, not a caps request: indexers
# answer `t=caps` without a key (spec #298's review, P3).
PING_REQUEST = 't=search&limit=1'
PING_SEARCHES = 1  # what the search costs each indexer, as the allowance counts it (an "api" request is a search)
# KaijuFlow's own caps fetch (#297): a test copy with no caps saved for an indexer (a new one, or one whose fetch has
# not yet been answered) has KaijuFlow ask it `t=caps` at its first search, through the stand-in, which counts it as a
# search. The reset leaves config.json alone, so once kept the caps stay and later checks make no caps request; the one
# search budgeted is harmless (owner's pick, 2026-11-30).
CAPS_SEARCHES = 1
PING_LOG = allowance.PING_LOG  # in the runs root: the stand-in's RECORD and ERROR lines of every preflight search
PING_TIMEOUT_S = 70  # the stand-in waits up to 60 s for the indexer (indexer_standin.fetch_real)
NOT_REACHED = (502, b'indexer not reachable')  # the stand-in's answer when the indexer could not be reached


def key_file_names(path):
    """Every indexer slug the key file has an entry for, switched on or off; [] when it cannot be read."""
    data = br.read_json(path)
    names = data.get('indexers') if isinstance(data, dict) else None
    return sorted(str(k) for k in names) if isinstance(names, dict) else []


def key_file_paces(path):
    """{slug: pace_s} for every indexer in the key file with a stand-in pace (common.pace_of); {} when it cannot be read."""
    data = br.read_json(path)
    names = data.get('indexers') if isinstance(data, dict) else None
    if not isinstance(names, dict):
        return {}
    return {str(k): p for k, v in names.items() if isinstance(v, dict) and (p := common.pace_of(v))}


def _get(url, timeout):
    """(status, body) of a GET, or None when nothing answered."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except OSError:
        return None


class StandinSearch:
    """Searches sent through the stand-in's own code in record mode (the key file's address, key and dropped parameters)
    on loopback, on an empty store of its own that is deleted at `close`, so every request reaches the real indexer and
    nothing is kept (rules.md, "Every indexer request goes through the stand-in, untouched"). `close` adds its RECORD and
    ERROR lines to the runs root's preflight search log, where the allowance counts each as a search. Used by the
    preflight's search (ping_search) and the live search Clues (diagnosis.live_searches, #287)."""

    def __init__(self, key_file, port, runs_root, timeout=PING_TIMEOUT_S, listname='ping'):
        cfg = br.read_json(key_file) or {'indexers': {}}
        self.key_file, self.runs_root, self.timeout = key_file, runs_root, timeout
        self.store = tempfile.mkdtemp(prefix='search-ping-')
        try:
            with open(os.devnull, 'w') as quiet, contextlib.redirect_stderr(quiet):  # its lines go to the search log
                self.srv = indexer_standin.make_server(cfg, self.store, 'record', listname, port, bind='127.0.0.1')
        except BaseException:
            shutil.rmtree(self.store, ignore_errors=True)
            raise
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def get(self, slug, params):
        """(status, body) of one request (`params` a query string or a dict), or None when the indexer gave no answer."""
        query = params if isinstance(params, str) else urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
        with open(os.devnull, 'w') as quiet, contextlib.redirect_stderr(quiet):
            got = _get(f'http://127.0.0.1:{self.srv.server_address[1]}/{urllib.parse.quote(slug)}/api?{query}'
                       f'&apikey={testbed.STANDIN_API_KEY}', self.timeout)
        return None if got is None or tuple(got) == NOT_REACHED else got

    def spare(self, slug):
        """(how many more searches the indexer may be asked today with one Drill-down's kept back, so the preflight of a
        check after this one is not refused, '') or (None, why it is not known). This stand-in's own requests count: they
        reach the search log only at `close`."""
        left, problem = allowance.left({'key_file': self.key_file, 'runs_root': self.runs_root},
                                       more=allowance.requests_of(list(self.srv.state.log_lines)))
        if problem:
            return None, problem
        if allowance.norm(slug) not in left:
            return None, f'The key file has no daily limits for {slug}'
        return left[allowance.norm(slug)]['search'] - check_need({'check_titles': 1})[0]['search'], ''

    def close(self):
        try:
            self.srv.shutdown()
            self.srv.server_close()
        finally:
            shutil.rmtree(self.store, ignore_errors=True)
        lines = self.srv.state.log_lines
        if self.runs_root and lines:
            os.makedirs(self.runs_root, exist_ok=True)
            with open(os.path.join(self.runs_root, PING_LOG), 'a') as f:
                f.write(''.join(line + '\n' for line in lines))


def ping_search(key_file, slugs, port, runs_root, timeout=PING_TIMEOUT_S):
    """{slug: (status, body), or None when the indexer gave no answer} for one one-result search of each indexer, sent
    through the stand-in (StandinSearch), each counted by the allowance as a search."""
    search = StandinSearch(key_file, port, runs_root, timeout)
    try:
        return {slug: search.get(slug, PING_REQUEST) for slug in slugs}
    finally:
        search.close()


def _error_text(body):
    """'code: description' of a small newznab error answer (XML or JSON), or ''."""
    if body.lstrip()[:1] == b'{':
        try:
            err = json.loads(body).get('error')
        except (ValueError, AttributeError):
            return ''
        err = err.get('@attributes', err) if isinstance(err, dict) else {'description': err}
        code, what = err.get('code'), err.get('description')
    else:
        tag = re.search(rb'<error\b[^>]*>', body)
        tag = tag.group(0).decode('utf-8', 'replace') if tag else ''
        code, what = (re.search(f'{k}="([^"]*)"', tag) for k in ('code', 'description'))
        code, what = code and html.unescape(code.group(1)), what and html.unescape(what.group(1))
    return ': '.join(str(x)[:120] for x in (code, what) if x)


def ping_problem(slug, answer):
    """The preflight's sentence for an indexer's answer to its search (ping_search), or None when it answered with a
    search answer (an RSS feed, with or without a result)."""
    off = f'{TESTBED} indexer off {slug}'
    fix = (f'put its right key in the key file ({allowance.add_command(slug)}, which reads it from the stash), or switch it '
           f'off for this check ({off})')
    if answer is None or tuple(answer) == NOT_REACHED:
        return (f'{slug} did not answer the search the preflight sent it through the indexer stand-in, so it is down or '
                f'cannot be reached: wait until it answers, or switch it off for this check ({off}).')
    status, body = answer
    if indexer_standin.is_limit(status, body):
        return (f'{slug} says its limit is reached (its answer to the search): wait for its reset (brainrun.py usage shows '
                f'the allowance), or switch it off for this check ({off}).')
    if indexer_standin.has_error(body):
        said = _error_text(body)
        return f"{slug} answered the search with an error{f' ({said})' if said else ''}, so its key or account is wrong: {fix}."
    if not 200 <= status < 300:
        return f'{slug} answered the search with HTTP {status}: {fix}.'
    if not re.search(rb'<rss\b', body):
        return f'{slug} answered the search with something that is not a search answer: {fix}.'
    return None


def switch_problem(start, key_on, key_all, rep, sides, port, ours):
    """The sentence for a key file and KaijuFlow that switch on other indexers, `start` saying how they differ. The key file
    says which are on: an indexer on there and off in KaijuFlow is switched on (`indexer on`), one off there and on in
    KaijuFlow is switched off (`indexer off`), and --fix runs those when the key file is the test folder's own (`ours`, the
    one the indexer command writes). An indexer the key file or KaijuFlow has no entry for is added with `indexer add`: its
    key comes from the stash and its limits from the owner, so --fix does not run it."""
    commands, fixes = [], []
    for s in sides:
        have = {testbed.standin_slug(r['url'], port) for r in rep['indexers'][s]} - {None}
        for slug in sorted(set(key_on) ^ set(rep['enabled'][s])):
            if slug in have and slug in key_all:
                verb = 'on' if slug in key_on else 'off'
                commands.append(f'{TESTBED} indexer {verb} {slug}')
                if ours:
                    fixes.append(SwitchIndexer(verb, slug))
            else:
                commands.append(ADD_INDEXER(slug))
    runs = '; --fix runs ' + ('it' if len(commands) == 1 else 'the indexer on and off ones') if fixes else ''
    return Problem(f"{start}: make them the same ({'; '.join(commands)}{runs}).", *fixes)


def checked(cfg, io, seen=None, stop_everyday=None):
    """The preflight, and with `fix` in cfg (--fix, #303) its safe fixes too: the image rebuilt when it is not current (as
    --rebuild-image does), then the fixes the refusals carry (the expected settings written, the key file made private, an
    indexer switched on or off to match the key file), then the preflight again, whose sentences are the answer. Power, the
    machine's addresses, DNS and the allowance are never touched: their sentences say what to do. The preflight command and
    every check use it."""
    if not cfg.get('fix'):
        return preflight(cfg, io, seen, stop_everyday)
    cfg, done = dict(cfg, rebuild_image=True), []
    problems = preflight(cfg, io, seen, stop_everyday)
    for _ in range(FIX_ROUNDS):  # a fix can show the next problem (an open key file hides which indexers it switches on)
        fixes = [f for f in dict.fromkeys(f for p in problems for f in getattr(p, 'fixes', ())) if not isinstance(f, Rebuild) and f not in done]
        if not fixes:
            break
        done += fixes
        for line in io.fix(fixes):
            print(f'Fixing: {line}', flush=True)
        if seen is not None:
            seen.clear()
        problems = preflight(cfg, io, seen, stop_everyday)
    return problems


def run_fixes(cfg, fixes, stop_all):
    """Runs the safe fixes (Problem.fixes) on the test folder; returns the lines to print, none with a secret in it. The test
    copies are stopped first when a fix writes a config, as `testbed.py apply` and `indexer` want them."""
    out = []
    if any(f.stops_copies for f in fixes):
        stop_all()
        out.append('the test copies stopped, so none writes its config over the fixes.')
    for f in fixes:
        try:
            out += f.run(cfg)
        except (OSError, ValueError) as e:  # its sentence comes back in the preflight that follows
            out.append(f'{f.name} could not be done ({type(e).__name__}: {e}).')
    return out


def preflight(cfg, io, seen=None, stop_everyday=None):
    """Checks the setup before a real-use check (#270; a Drill-down too). Returns plain sentences, one per problem; []
    means go. `seen`, when given, gets the readings the checks judged: 'load', and 'machine', the power state, the CPU
    policy and the CPU probe taken after the load check ({'power', 'governor', 'energy_preference', 'cpu_probe_ms'}, #262),
    so the check keeps what was judged. Its steps are the functions below it, which the archive's retired preflights
    (archive/retired_run.py) put together their own way. `stop_everyday`, given by a check told to stop the everyday
    KaijuFlow (play_check), stops it in everyday_problems, before the load is read and the indexers are searched."""
    judged = {} if seen is None else seen
    problems, rebuilt = image_problems(cfg, io, judged)
    with_altmount = 'altmount-kf' in testbed.check_sides(judged.get('version'))
    rep, readable, more = setup_problems(cfg, io)
    problems += more + key_file_problems(cfg, io, rep, readable) + copies_problems(cfg, io, rep, readable, with_altmount)
    # (#560) before the load and the searches, which the everyday KaijuFlow would share; stopped only when nothing above
    # refused, so a check that cannot start never stops it (#554 review)
    problems += everyday_problems(cfg, io, seen, None if problems else stop_everyday)
    load, probe, more = load_problems(cfg, io, rebuilt, False)
    power, machine = machine_problems(cfg, io, with_altmount)
    problems += more + machine
    if seen is not None:
        seen['load'] = load
        seen['machine'] = {'power': power, **io.cpu_policy(), 'cpu_probe_ms': probe}
        # (#399) TVDB switched off by testbed.py tvdb off: a warning, never a refusal (a check may play without it on purpose)
        seen['tvdb'] = io.tvdb_state()
    # (#405) AltMount's connection peaks can be read: a warning, a refusal only for the full check, whose peaks #370 needs
    note = io.altmount_note() if with_altmount else None
    if note and cfg.get('full_check'):
        problems.append(Problem(note))
    elif note and seen is not None:
        seen['altmount_peaks'] = note
    problems += allowance_problems(cfg, io, rep, readable)
    # 12. (#303) every switched-on indexer answers one one-result search through the stand-in; sent last, and only when
    # nothing else refused, so a refused check spends no request
    if not problems:
        problems += ping_problems(io, rep, readable)
    return problems


def image_problems(cfg, io, seen=None):
    """1. The test image holds the code of the commit being tested: (problems, whether this preflight rebuilt it). With a
    Version named (`version`, #558) it is that Version's image instead (version_problems), never built here."""
    if cfg.get('version'):
        return version_problems(cfg['version'], io, seen), False
    problems, rebuilt = [], False
    commit, dirty = io.git_info()
    label = io.image_label()
    if dirty:
        problems.append('The repository has uncommitted changes, so the test image cannot name the code that runs: commit them first (git commit).')
    else:
        state = image_state(label, commit, io.build_inputs_changed)
        if cfg.get('rebuild_image') and state != 'current':
            io.rebuild_image(commit)
            rebuilt = True
            label = io.image_label()
            state = image_state(label, commit, io.build_inputs_changed)
        if state == 'missing':
            problems.append(Problem(f'The test image {IMAGE} is missing or does not say which commit it was built from: build it '
                                    f'again with --rebuild-image{FIX}.', Rebuild()))
        elif state == 'stale':
            problems.append(Problem(f'The test image was built from commit {label[:7]}, and the code that goes into the image has '
                                    f'changed since then (the repository is at {commit[:7]}): build it again with --rebuild-image{FIX}.',
                                    Rebuild()))
        elif state == 'unknown':
            problems.append(Problem(f'The test image was built from commit {label[:7]}, which this repository does not have, so '
                                    f'nothing says whether it holds the code at {commit[:7]}: build it again with --rebuild-image{FIX}.',
                                    Rebuild()))
    return problems, rebuilt


def version_problems(number, io, seen=None):
    """1. (a check on a Version, #558) The test image is Version `number`'s, judged by its fingerprint: the Version file read
    from its Release, KaijuFlow's image downloaded by its fingerprint and made the test image when it is not that already,
    and AltMount's test copy made from the AltMount the Version names. `seen` gets the Version file as 'version'."""
    tag = versionfile.tag(number)
    state, v = io.version_file(number)
    if state == 'no-release':
        return [f'GitHub has no Release of Version {number} (tag {tag}), draft or published: check the number; a '
                "Version's draft Release is made when the owner tags it. A draft shows only with the owner's key (`ck-owner`; "
                'DEVELOPING.md, "How a Version is made", step 5).']
    if state == 'gh':
        return [f"GitHub could not be asked for Version {number}'s Release (gh: {v}): check that gh is logged in "
                '(gh auth status) and that the network is up.']
    if state == 'no-file':
        return [f"Version {number}'s Release ({'draft' if v else 'published'}) holds no {versionfile.FILE}, the file naming "
                "its images by fingerprint: the publishing workflow writes it, so see that workflow's run for the tag "
                f'{tag} on GitHub; the owner tags the number again to make its draft anew.']
    if state == 'unreadable':
        return [f"Version {number}'s {versionfile.FILE} cannot be used: {v}. The publishing workflow writes it, so see that "
                f"workflow's run for the tag {tag} on GitHub; the owner tags the number again to make its draft anew."]
    if not holds_fingerprint(v['codename_kaiju'], io.test_image_fingerprints()):
        error = io.download_image(v['codename_kaiju'])
        if error:
            return [f"Codename: Kaiju's image of Version {number} ({v['codename_kaiju']}) could not be downloaded (docker: {error}): "
                    'check that the network is up and that the image can be read (docker login ghcr.io, or the package '
                    'made public).']
        got = io.test_image_fingerprints()
        if not holds_fingerprint(v['codename_kaiju'], got):
            has = has_fingerprints(got)
            return [f"The test image {IMAGE} has {has}, not Version {number}'s {v['codename_kaiju']}, so the check would not run "
                    f"the Version's image: remove it (docker image rm {IMAGE}) and run the preflight again, which downloads "
                    'it anew.']
    problem = altmount_version_problem(number, v, io)
    if problem:
        return [problem]
    if seen is not None:
        seen['version'] = v
    return []


def altmount_version_problem(number, v, io):
    """Why AltMount's test copy is not the AltMount Version `number` names (its Version file `v`), or None (#558, spec
    #554 point d: a check on a Version covers every image it ships). A Version from 0.9.0 on is one container and names none."""
    if 'altmount' not in v:
        return None
    got = io.altmount_fingerprints()
    if got is None:
        return (f"AltMount's test copy ({ALTMOUNT_CONTAINER}) has no container, so nothing says which AltMount the check would "
                f"run: start it ({TESTBED} reset altmount-kf) and run the preflight again.")
    image, fingerprints = got
    if holds_fingerprint(v['altmount'], fingerprints):
        return None
    has = has_fingerprints(fingerprints)
    return (f"The test copy's AltMount ({image}) has {has}, not Version {number}'s {v['altmount']}, so a check would not "
            "cover the AltMount the Version ships: name the Version's AltMount in the test copy's compose file "
            f"(tools/brain/compose.test.yaml) and start it again ({TESTBED} reset altmount-kf), or check the Version made "
            'with this AltMount.')


def everyday_problems(cfg, io, seen=None, stop=None):
    """(#560, ADR 0018) Only a quick check and a Drill-down run beside the everyday KaijuFlow (#1442, `beside_everyday`: they are
    short, and idle connections are given back): `seen` gets its containers as 'everyday_beside', and nothing is stopped; a batch's copy still
    needs its go open, which batchcheck.py uses up once the check has played. No other check does: both share the Usenet
    provider's connections and the indexers' allowance. While any of its containers runs the preflight refuses, unless
    the check was told to stop it (`stop_everyday`, the flag, by the owner's standing go; never one of --fix's fixes): then
    `seen` gets its containers as 'everyday', and a check's preflight stops them here (`stop(names)` -> Docker's error or
    None, play_check's), before the load is read and the indexers searched; a stop that fails refuses the check. The
    preflight command stops nothing. Nothing of it running: nothing to do."""
    try:
        names = io.everyday_containers()
    except EverydayUnknown as e:
        return [f'Docker could not be asked whether the everyday Codename: Kaiju runs (docker: {e}): check that Docker is up '
                '(docker ps) and run the preflight again.']
    if not names:
        return []
    if cfg.get('beside_everyday'):
        if seen is not None:
            seen['everyday_beside'] = names
        refused = batchgo.refusal(io.git_info()[0], cfg.get('batches', batchgo.BATCHES))
        return [refused] if refused else []
    if cfg.get('stop_everyday'):
        if seen is not None:
            seen['everyday'] = names
        refused = batchgo.use(io.git_info()[0], cfg.get('batches', batchgo.BATCHES)) if stop else None
        if refused:  # (#667) the temporary copy of a batch of waiting changes, without the owner's go for that batch
            return [refused]
        error = stop(names) if stop else None
        if error:
            return [f'The everyday Codename: Kaiju could not be stopped (docker: {error}), so the check played nothing: stop it '
                    f"yourself (docker stop {' '.join(names)}) and run the check again."]
        return []
    return [f"{everyday_text(names)} is running, and a check beside it would share the Usenet provider's connections and "
            f"the indexers' allowance with it: without asking the owner, run the check with "
            f'{EVERYDAY_FLAG}, which stops it and starts it again when the check ends (--fix never stops it).']


def setup_problems(cfg, io):
    """The test copies' setup (io.setup_report) and which of them can be read: (report, readable sides, problems)."""
    problems = []
    rep = io.setup_report(cfg.get('limit', testbed.PROVIDER_LIMIT))
    titles = {side: v['short'] for side, v in testbed.SETTINGS.items()}
    indexer_sides = INDEXER_SIDES
    unreadable = [s for s in indexer_sides if rep['indexers'].get(s) is None]
    for s in unreadable:
        problems.append(f"The config file of {titles[s]} cannot be read: check that it exists in the test folder ({TESTBED} settings "
                        'shows what can be read).')
    readable = [s for s in indexer_sides if s not in unreadable]
    return rep, readable, problems


def key_file_problems(cfg, io, rep, readable):
    """2. The key file switches on exactly the indexers KaijuFlow has switched on."""
    problems, port, titles = [], cfg.get('standin_port', 1340), {side: v['short'] for side, v in testbed.SETTINGS.items()}
    path = _key_path(cfg)
    state, key = io.key_state(path)
    if state == 'missing':
        problems.append(f'The key file {path} is missing: create it with one entry per indexer ({ADD_INDEXER()}).')
    elif state == 'open':
        problems.append(Problem(f'The key file {path} can be read by others: make the key file readable only by you (run: '
                                f'chmod 600 {path}){FIX}.', PrivateKeyFile(path)))
    elif state == 'unreadable':
        problems.append(f'The key file {path} has no "indexers" list of names: write it again with one entry per indexer '
                        f'({ADD_INDEXER()}).')
    else:
        differ = [f'{titles[s]} switches on {_list(rep["enabled"][s])}' for s in readable if rep['enabled'][s] != key]
        if differ:
            problems.append(switch_problem(f'The key file switches on {_list(key)}, but ' + '; '.join(differ), key,
                                           key_file_names(path), rep, readable, port,
                                           path == os.path.join(cfg['test_dir'], testbed.KEY_FILE)))
        paces = key_file_paces(path)
        for s in readable:
            for r in rep['indexers'][s]:
                if not r['enabled']:
                    continue
                slug = testbed.standin_slug(r['url'], port)
                pacing = testbed.pacing_limits_of(r) if slug and slug in paces else ()
                if pacing:
                    problems.append(Problem(
                        f'{slug} has a stand-in pace ({paces[slug]} s) in the key file and Rate limits in {titles[s]} '
                        f'({testbed.pacing_limits_text(pacing)}), which would slow it twice: take the stand-in pace away '
                        f"({TESTBED} indexer pace {slug} 0), or clear those Rate limits on Codename: Kaiju's Indexers page."))
    return problems


def copies_problems(cfg, io, rep, readable, with_altmount=True):
    """3. to 6.: the indexer addresses, the connection caps, the sort and filter settings and the stand-in's port. AltMount's
    test copy is judged only when the check runs it (`with_altmount`)."""
    sides = [s for s in testbed.SETTINGS_SIDES if with_altmount or s != 'altmount-kf']
    problems, port, titles = [], cfg.get('standin_port', 1340), {side: v['short'] for side, v in testbed.SETTINGS.items()}
    # 3. every indexer address in KaijuFlow is the indexer stand-in's (explained once, in the first sentence)
    what = ' (the local program that replays recorded indexer answers)'
    for s in readable:
        for r in rep['indexers'][s]:
            if testbed.standin_slug(r['url'], port) is None:
                problems.append(f'{r["name"]} in {titles[s]} points at {r["url"]}, not the indexer stand-in{what}: change the address '
                                f"in Codename: Kaiju's indexer settings to http://{testbed.STANDIN_HOST}:{port}/<indexer> so no test can reach a "
                                'real indexer.')
                what = ''

    # 4. the connection caps fit the provider limit
    for s in sides:
        if rep['caps'].get(s) is None:
            problems.append(f"The connection cap of {titles[s]} cannot be read from its config: check the file ({TESTBED} settings).")
    if rep['total'] > rep['limit']:
        per = ', '.join(f'{titles[s]} {rep["caps"][s]}' for s in sides if rep['caps'].get(s) is not None)
        problems.append(f'The test copies may open {rep["total"]} connections together ({per}), over the provider limit of {rep["limit"]}: '
                        f"lower the caps ({TESTBED} settings shows each copy's).")

    # 5. every test copy has the sort and filter settings of the expected settings file
    path = cfg.get('expected_settings') or EXPECTED_SETTINGS_FILE
    shown = os.path.relpath(path, REPO) if os.path.abspath(path).startswith(REPO + os.sep) else path
    try:
        expected = load_expected_settings(path)
        for side in sides:  # per copy, so each sentence carries the apply command of its copy
            mine = [dict(e, copies=[side]) for e in expected if side in e['copies']]
            problems += [Problem(t, ApplySettings(side)) for t in setting_differences(mine, rep['settings'], shown, apply=side)]
    except ValueError as e:
        problems.append(f'The expected settings file cannot be used ({e}): fix the file.')

    # 6. the stand-in's port is free
    if not io.port_free(port):
        problems.append(f"The indexer stand-in's port {port} is already in use: stop whatever listens there (ss -ltnp 'sport = :{port}' "
                        'shows it; an earlier indexer stand-in?) and try again.')
    return problems


def load_problems(cfg, io, rebuilt, wait):
    """7. The machine's load (#217) and the CPU probe taken after it (#262): (load, probe ms, problems). Only when `wait`
    (a retired timed run's; never a check's, #612) is a busy machine a problem, judged after an image build by this
    preflight once the build's own load has settled."""
    problems = []
    load = io.load_average()
    if rebuilt and load >= BUSY_LOAD and wait:
        print(f"Waiting up to {SETTLE_AFTER_BUILD_S // 60} minutes for the image build's load to settle (1-minute load average "
              f'{load:.2f}).', flush=True)
        waited = 0
        while load >= BUSY_LOAD and waited < SETTLE_AFTER_BUILD_S:
            io.sleep(SETTLE_POLL_S)
            waited += SETTLE_POLL_S
            load = io.load_average()
    probe = io.cpu_probe_ms()  # once the load is judged, so an image build's own load has settled first (#262)
    if load >= BUSY_LOAD and wait:
        after = f' {SETTLE_AFTER_BUILD_S // 60} minutes after the image build' if rebuilt else ''
        problems.append(f'The machine is busy: its 1-minute load average is {load:.2f}{after}, at or above {BUSY_LOAD:.2f}, which slows '
                        'the plays: stop what keeps it busy (other agents, test suites, builds; uptime shows the load) and wait until it is idle.')
    return load, probe, problems


def machine_problems(cfg, io, with_altmount=True):
    """8. to 10.: the pinned addresses (KaijuFlow's altmountUrl only when the check runs AltMount), the router's answer for
    the news server and the power: (power, problems)."""
    problems = []
    # 8. the pinned addresses are this machine's (#217): a stale altmountUrl made every play fail on 2026-11-20
    pinned, env = io.pinned_addresses(), os.path.join(cfg['test_dir'], '.env')
    try:
        mine, unread = io.machine_addresses(), None
    except LookupFailed as e:
        mine, unread = [], str(e)
        url = " and Codename: Kaiju's altmountUrl" if with_altmount else ''
        problems.append(f"This machine's addresses cannot be read ({unread}), so HOST_IP in {env}{url} cannot "
                        'be checked: check that ip -j addr show works.')
    others = [str(a) for a in mine if not a.is_loopback and not a.is_link_local]
    shown = _list(others) if others else 'only loopback and link-local ones'
    if not pinned['HOST_IP']:
        problems.append(f"The test folder's {env} has no HOST_IP: set it to this machine's address" + ('' if unread else f' ({shown})')
                        + f', then start the test copies again ({TESTBED} up).')
    elif not unread and _address(pinned['HOST_IP']) not in mine:
        problems.append(f'HOST_IP in {env} is {pinned["HOST_IP"]}, which is not an address this machine has now ({shown}): '
                        f'set it to the current one, then start the test copies again ({TESTBED} up).')
    host = pinned['altmount_host']
    if not with_altmount:
        pass  # nothing reads it
    elif pinned['altmount_url'] == 'missing':
        problems.append("Codename: Kaiju's config has no altmountUrl, so it cannot reach its AltMount: set it, with the owner's go.")
    elif pinned['altmount_url'] == 'no host':
        problems.append("Codename: Kaiju's altmountUrl names no host (it needs the form http://<address>:<port>), so it cannot reach its "
                        "AltMount: fix it, with the owner's go.")
    elif not unread and _address(host) and _address(host) not in mine:
        problems.append(f"Codename: Kaiju's altmountUrl points at {host}, which is not an address this machine has now ({shown}), so "
                        "every play would fail: change it to the current address, with the owner's go.")

    # 9. the router answers Newshosting's name with a real address, not its sinkhole (#217)
    try:
        answer, failed = io.dns_answer(NEWS_HOST, ROUTER), None
    except LookupFailed as e:
        answer, failed = [], str(e)
    sunk = [str(a) for a in answer if a in SINKHOLE]
    if failed:
        problems.append(f'The lookup of {NEWS_HOST} at the router ({ROUTER}) failed ({failed}), so nothing says the health check and '
                        f'AltMount can reach Usenet: run dig +short {NEWS_HOST} @{ROUTER} and fix what it shows.')
    elif not answer:
        problems.append(f'The router ({ROUTER}) gives no address for {NEWS_HOST}, so the health check and AltMount cannot reach '
                        f'Usenet: check the network (dig +short {NEWS_HOST} @{ROUTER}).')
    elif sunk:
        problems.append(f'The router ({ROUTER}) answers {NEWS_HOST} with {_list(sunk)}, its sinkhole, so every Usenet read would fail: '
                        f"fix the router's DNS until dig +short {NEWS_HOST} @{ROUTER} gives no 10.x address.")

    # 10. the machine is plugged in (#262): on battery the same code listed 20-25% slower (#249)
    power = io.power()
    if power == 'battery':
        problems.append(f'The machine runs on battery (no Mains supply in {POWER_SUPPLY_ROOT} is online), which slows the CPU and the '
                        'plays with it: plug it in and run the preflight again.')
    return power, problems


# A backup indexer (#448, ADR 0014) is asked for a title only when the others found no sure Source, so the allowance
# budgets it for 1 in BACKUP_PART of the check's titles: their searches and downloads (owner's pick, 2026-12-02). The
# preflight's search and the caps fetch still cost it what they cost every indexer.
BACKUP_PART = 5


def backup_slugs(rep, readable):
    """The slugs (testbed.indexer_slug, as rep['enabled'] has them) of the switched-on backup indexers (#448) of the
    readable copies, but none when every switched-on indexer of a copy is one: then they are all asked at once, as with
    none."""
    out = set()
    for s in readable:
        on = [r for r in rep['indexers'].get(s) or [] if r['enabled']]
        if any(not r.get('backup') for r in on):
            out |= {testbed.indexer_slug(r) for r in on if r.get('backup')}
    return out


def check_need(cfg):
    """What the check cfg names (a full check with `full_check`, else a quick check; `check_titles` titles, a Drill-down's
    1) may ask of the indexers at most: (want, as_backup). `want` is {'search': n of each indexer, 'download': n between
    them}; `as_backup` is a backup indexer's part of both (#448). The preflight holds the allowance against it, and the
    status board says it (#496)."""
    if cfg.get('full_check'):  # its titles are every title it may ask for, its downloads charged at fullcheck.DOWNLOAD_PER_TITLE each
        titles = quickcheck.need(cfg.get('check_titles') or fullcheck.ALLOWANCE_TITLES, fullcheck.DOWNLOAD_PER_TITLE)
    else:
        titles = quickcheck.need(cfg.get('check_titles') or sum(quickcheck.QUICK_KINDS.values()))
    extra = PING_SEARCHES + CAPS_SEARCHES  # check 12's search, and KaijuFlow's caps fetch
    want = {**titles, 'search': titles['search'] + extra}
    # A backup's part of the titles, rounded up (#448).
    as_backup = {'search': -(-titles['search'] // BACKUP_PART) + extra, 'download': -(-titles['download'] // BACKUP_PART)}
    return want, as_backup


def allowance_problems(cfg, io, rep, readable):
    """11. (#270) Every switched-on indexer has what the check may ask of it left in its daily allowance."""
    problems = []
    left, problem = io.allowance_left()
    want, as_backup = check_need(cfg)
    backups = backup_slugs(rep, readable)
    if problem:
        problems.append(problem)  # the key file's limits are missing or wrong: the sentence names the command
    else:
        # Every title is searched on every indexer but a backup, so each needs the check's searches; the Walk's grabs are
        # shared (at most 30 per title in all, from whichever indexer has the Source), so the indexers together must hold
        # the check's downloads (owner's pick on #286, 2026-11-24, when DrunkenSlug's 100 a day joined NinjaCentral). A
        # backup holds its part of both itself, and is left out of the others' downloads (#448).
        downloads = {}
        for slug in sorted({slug for s in readable for slug in rep['enabled'][s]}):
            have = left.get(allowance.norm(slug))
            if have is None:
                problems.append(f'The key file has no daily limits for {slug}, so its allowance cannot be checked: add them '
                                f'({allowance.add_command(slug)}).')
                continue
            if slug in backups:
                for kind in allowance.KINDS:
                    if have[kind] < as_backup[kind]:
                        problems.append(f'{slug} has {have[kind]} {allowance.KIND_NAMES[kind]} left today, and the check may need '
                                        f'{as_backup[kind]} of it as a backup indexer: wait for its reset (brainrun.py usage shows the allowance).')
                continue
            downloads[slug] = have['download']
            for kind in allowance.KINDS:
                if kind != 'download' and have[kind] < want[kind]:
                    problems.append(f'{slug} has {have[kind]} {allowance.KIND_NAMES[kind]} left today, and the check may need '
                                    f'{want[kind]}: wait for its reset (brainrun.py usage shows the allowance).')
        if downloads and sum(downloads.values()) < want['download']:
            name, each = allowance.KIND_NAMES['download'], ', '.join(f'{s} {n}' for s, n in downloads.items())
            if len(downloads) == 1:
                problems.append(f'{next(iter(downloads))} has {sum(downloads.values())} {name} left today, and the check may need '
                                f"{want['download']}: wait for its reset (brainrun.py usage shows the allowance).")
            else:
                problems.append(f'The indexers have {sum(downloads.values())} {name} left today between them ({each}), and the '
                                f"check may need {want['download']}: wait for a reset (brainrun.py usage shows the allowance).")
    return problems


def ping_problems(io, rep, readable):
    """12. The sentences of the preflight's search (ping_search) of every switched-on indexer."""
    slugs = sorted({slug for s in readable for slug in rep['enabled'][s]})
    answers = io.ping_answers(slugs)
    return [p for p in (ping_problem(slug, answers.get(slug)) for slug in slugs) if p]


def preflight_command(cfg, io):
    """Prints the preflight result in plain sentences; exit code 0 when the setup is right, 1 otherwise."""
    seen = {}
    problems = checked(cfg, io, seen)
    for p in problems:
        print(p)
    if seen.get('tvdb') == 'off':
        print(testbed.TVDB_OFF_SENTENCE)
    if seen.get('altmount_peaks'):
        print(seen['altmount_peaks'])
    if not problems:
        pinned = ('HOST_IP and altmountUrl are its addresses' if 'altmount-kf' in testbed.check_sides(seen.get('version'))
                  else 'HOST_IP is its address')
        machine = (f'; the machine is plugged in, {pinned}, {NEWS_HOST} resolves outside 10.x'
                   " and the indexer allowance holds the check's requests, and every indexer answered its search")
        print(f'Setup is right for a check: image, indexers, addresses, connection caps, sort and filter settings and port all check out{machine}.')
        if quickcheck.busy(seen.get('load')):
            print(f"The machine is busy (1-minute load average {seen['load']:.2f}): a check starts all the same, and its report says so.")
        if 'machine' in seen:
            print(f"CPU probe: {br.probe_text(seen['machine'])}.")
        if seen.get('version'):
            print(version_line(seen['version']))
        if seen.get('everyday'):
            print(f"{everyday_text(seen['everyday'])} is running: a check with {EVERYDAY_FLAG} stops it, and starts it again "
                  'when the check ends; this preflight stopped nothing.')
        if seen.get('everyday_beside'):
            print(f"{everyday_text(seen['everyday_beside'])} is running: a quick check and a Drill-down run beside it and never stop it.")
    return 1 if problems else 0


def version_line(v):
    """The preflight's line naming the Version a check runs on (#558): its number, commit and each image's fingerprint."""
    altmount = f", with AltMount {v['altmount']} in the test copy" if 'altmount' in v else ''
    return f"The test image is Version {v['version']}'s (commit {v['commit'][:7]}): Codename: Kaiju {v['codename_kaiju']}{altmount}."


# --------------------------------------------------------------------------- what every check shares


def _marker_is_old(m, since):
    """True when a marker was written before `since` (the start of this command): replay never contacts an indexer, so it cannot be new."""
    try:
        return br.parse_ts(m['time']) < since.replace(microsecond=0)
    except (TypeError, KeyError, ValueError):
        return False


def _check_cap(io, visit=None, since=None):
    m = io.marker()
    if m and since is not None and _marker_is_old(m, since):
        m = None
    if m:
        raise CapReached(m.get('indexer', 'unknown'), m.get('time', '?'), 'indexer stand-in LIMIT_REACHED.json')
    if visit and visit.get('limit'):
        lim = visit['limit']
        raise CapReached(lim['indexer'], lim.get('time') or visit['t_end'],
                         f"{visit['side']} log during {visit['title']}")


def line_prefix(io, done, planned, proof=False):
    """How every line starts that a run or a record prints while it plays: the UTC time and the plays done out of those
    planned (`05:46:35 [61/160]`, `?` planned before the titles are drawn), so the last line of the log says how far the
    command is. The proof of a record counts on its own and says `proof`."""
    return f"{io.now():%H:%M:%S} [{done}/{'?' if planned is None else planned}]{' proof' if proof else ''}"


def progress_log(io, done, planned, proof=False):
    """A log function for what happens between two plays (a reset): its lines start the way the play lines do (the
    archive's retired run and record; a check prints with check_say)."""
    return lambda msg: print(f'{line_prefix(io, done, planned, proof)} {msg}', flush=True)


def _write(path, text):
    with open(path, 'w') as f:
        f.write(text)


# A check's lines as it goes (#496), in its folder as well as on stdout, so the status board reads what it is doing now
# from one known place: their names and readers are checkwatch.py's (#952).


def check_say(io, check):
    """The function a check prints its lines with (#496): each line starts as line_prefix says (the plays done so far out of
    those planned) and goes to the check folder's progress.log and stdout at once. Neither a file error nor a broken stdout
    pipe (e.g. a disconnected SSH session) stops the check."""
    def say(text):
        line = f"{line_prefix(io, len(check['visits']), check.get('planned'))} {text}"
        try:
            with open(os.path.join(check['dir'], PROGRESS), 'a') as f:
                f.write(line + '\n')
        except OSError:
            pass
        try:
            print(line, flush=True)
        except OSError as e:
            if not (isinstance(e, BrokenPipeError) or e.errno == errno.EPIPE):
                raise
    return say


def check_result(check):
    """A check's result as its INDEX.md row and its last progress line give it: pass, FAIL, NULL (the cap rule), stopped
    or failed."""
    return {'pass': 'pass', 'fail': 'FAIL'}.get(check.get('verdict')) or {'null': 'NULL'}.get(check['status'], check['status'])


def check_exit(check):
    """A check's exit code (quick_check_command): 0 pass, 4 a play failed, 2 the cap rule stopped it, 130 stopped by Ctrl-C
    or SIGTERM, 1 a failure."""
    if check.get('verdict'):
        return 0 if check['verdict'] == 'pass' else EXIT_FAILS
    return {'null': EXIT_NO_VERDICT, 'stopped': EXIT_INTERRUPTED}.get(check['status'], 1)


# --------------------------------------------------------------------------- the quick check (#270, spec #268, ADR 0010)

CHECK_LIST = 'check'  # the stand-in's list name for a check's live answers, in the check's own store (emptied after it)
CHECK_STORE_DIR = 'check-answers'  # in the test folder: never in the run folder, which backup.sh pushes
EXIT_FAILS, EXIT_NO_VERDICT = 4, 2  # check --quick: a play failed; the cap rule stopped it (0 pass, 1 setup problem or failure)


# a visit's steps as its progress lines name them (#496): list, Browse pause, press of Best, watch (a full check's), then
# the wait for its lines in the containers' logs (played_log: up to PLAYED_WAIT_S and SEARCH_WAIT_S)


def check_visit_answer(got, play, pause_s=0, sleep=time.sleep, step=no_step):
    """What a check saw of one title: its list (one common.get() of the list address), then, when the list has the Best
    entry, the Browse pause and one press of Best (`play(stream)`, common.play_stream's result), nothing else played.
    The real world and the fakes both build a visit here, so a copy that is down looks the same. `step(name)` is told
    the Browse pause and the press as each starts (#496)."""
    out, streams = read_list(got)
    best = next((s for s in streams if is_best_entry(s)), None)
    out.update(play=None, browse_pause_s=0, best=best is not None)
    if best is not None:
        if pause_s:
            step(VISIT_STEPS['pause'])
            sleep(pause_s)
            out['browse_pause_s'] = pause_s
        step(VISIT_STEPS['press'])
        out['play'] = play(best)
    return out


PLAYED_WAIT_S, PLAYED_POLL_S = 5.0, 0.25  # how long a visit whose press brought video waits for its played line (#295)
# How long a visit waits for its search lines once the rest is read (#416): one indexer's request timeout (15 s), the
# time a page still asked for when the list went out without that indexer (#301) can take.
SEARCH_WAIT_S = 15.0


def _search_pending(text, vid, since):
    """Whether this visit's search lines are still to come (#416): the dev switch on (a step line of the visit says
    `"dev": true`), its list searched (not KaijuFlow's cache) and no `search` line for it yet. Kaiju Search writes them
    only once its whole search ends, which can be after the played line."""
    steps = br.parse_step_lines(text)
    mine = quickcheck.visit_steps(steps, vid, since)
    if not any(s.get('dev') is True for s in mine):
        return False
    listed = next((s for s in mine if s.get('step') == 'list'), None)
    if listed is None or listed.get('cache') == 'hit':
        return False
    lo = br.parse_ts(since)
    return not any(s.get('step') == 'search' and s.get('ref') == vid and br.parse_ts(s.get('t') or since) >= lo for s in steps)


def played_log(io, vid, since, wait):
    """KaijuFlow's log from `since`. After a press that brought video (`wait`), it is read again every PLAYED_POLL_S
    until it holds that press's `played` line, for at most PLAYED_WAIT_S; KaijuFlow writes the line before serving, but
    Docker can store it a few ms after the visit ends (#295: Girlfriends S04E04, 17 ms). Then, while the visit's search
    lines are still to come (_search_pending), it is read again every PLAYED_POLL_S for at most SEARCH_WAIT_S (#416:
    Jujutsu Kaisen S03E03's search ended after its play). Then it is what is there."""
    def read_while(text, pending, most_s):
        waited = 0.0
        while waited < most_s and pending(text):
            io.sleep(PLAYED_POLL_S)
            waited += PLAYED_POLL_S
            text = io.logs(KF_CONTAINER, since)
        return text
    text = read_while(io.logs(KF_CONTAINER, since), lambda text: wait and not any(
        s['step'] == 'played' for s in quickcheck.visit_steps(br.parse_step_lines(text), vid, since)), PLAYED_WAIT_S)
    return read_while(text, lambda text: _search_pending(text, vid, since), SEARCH_WAIT_S)


def collect_check_visit(cfg, io, title, logbuf, plays=None, secrets=(), after=None, watch=None, pool=None, step=no_step,
                        visit_fn=None, log_lock=None, pause_s=None, resources=None):
    """One title of a check: its list, the Browse pause, one press of Best; then KaijuFlow's play step lines for it
    (quickcheck.visit_steps), the Releases each indexer's search found (quickcheck.found_by_indexer) and each way of
    searching found (quickcheck.found_by_way, #380), how many of its step lines could not be read (`unread_steps`, #419:
    found-by is incomplete by them), its AltMount imports and any "limit reached" line in either log. Both containers' lines go
    to `logbuf` scrubbed (evidence.scrub, with the test copies' `secrets`) and, unscrubbed, to `plays` for the evidence
    folder of a play that fails (write_check_ending).

    Its lines are read from 1 s before it started, but never from before `after` (the previous title's end, an ISO time):
    a `played` line names no title, and the next title starts as soon as one ends, with no pause between them. After a
    press that brought video, KaijuFlow's log is read once it holds the press's `played` line (played_log, #295), and
    once it holds the visit's search lines, for a bounded time (#416). A full
    check's play is then watched (`watch`, fullcheck.WATCHED or STOPPED_EARLY: RealIO.check_visit).
    While it runs, AltMount's pool metrics are read (`pool`, peaks.Poller, every cfg['altmount_poll_s']) and container
    RAM/CPU (`resources`, peaks.ResourcePoller, every cfg['resource_poll_s'], #1300) and the visit keeps their peaks
    (`altmount_pool`, #379; `container_resources`, #1300; None when absent), `plays` each read (`pool`, #468). `step(name)`
    is told each step of the visit as it starts (#496): `list` and the log wait here, the others by io.check_visit
    (check_visit_answer, RealIO.check_visit)."""
    kind, vid, label = title[:3]
    t0 = io.now()
    poller = peaks.Poller(pool, io.now, cfg.get('altmount_poll_s', peaks.POLL_S)).start() if pool else None
    res_poller = (peaks.ResourcePoller(resources, io.now, cfg.get('resource_poll_s', peaks.POLL_S)).start()
                  if resources and hasattr(peaks, 'ResourcePoller') else None)
    pause = cfg['browse_pause'] if pause_s is None else pause_s
    try:
        step(VISIT_STEPS['list'])
        if visit_fn is not None:
            http = visit_fn(kind, vid, pause, step)
        else:
            http = io.check_visit(kind, vid, pause, *([watch] if watch else []), step=step)
    finally:
        try:
            altmount_pool = poller.stop() if poller else None
        finally:
            container_resources = res_poller.stop() if res_poller else None
    t1 = io.now()
    lo = t0 - datetime.timedelta(seconds=1)
    if after:
        lo = max(lo, br.parse_ts(after) + datetime.timedelta(milliseconds=1))
    since = br.iso(lo)
    step(VISIT_STEPS['logs'])
    kf_text = played_log(io, vid, since, wait=bool((http.get('play') or {}).get('plays')))
    be_text = io.logs(ALTMOUNT_CONTAINER, since)
    with (log_lock or contextlib.nullcontext()):
        for c, text in ((KF_CONTAINER, kf_text), (ALTMOUNT_CONTAINER, be_text)):
            logbuf.setdefault(c, []).append(f'--- {label} {br.iso(t0)}\n{evidence.scrub(text, secrets)}')
        if plays is not None:
            entry = {'kf_text': kf_text, 'be_text': be_text, 'pool': poller.samples if poller else []}
            if res_poller is not None:
                entry['resources'] = res_poller.samples
            plays.append(entry)
    hi = t1 + datetime.timedelta(seconds=GRACE_S)
    steps, unread = br.read_step_lines(kf_text)
    start_s, waited = http['play'].get('first_byte_s') if (http.get('play') or {}).get('plays') else None, None
    if start_s is not None:  # #612/#1300: compute waited on every played visit so per-play breakdown always has it
        with contextlib.suppress(KeyError, TypeError, ValueError):  # a line it cannot read never stops the check
            waited = starts.waited(kf_text, steps, title, start_s)
    return {'title': list(title), 'label': label, 'id': vid, 't_start': br.iso(t0), 't_end': br.iso(t1), **http,
            'altmount_pool': altmount_pool,
            'container_resources': container_resources,
            'steps': quickcheck.visit_steps(steps, vid, since), 'found': quickcheck.found_by_indexer(steps, vid, since),
            'archive_checks': starts.archive_inspections(kf_text, vid),
            'ways': quickcheck.found_by_way(steps, vid, since), 'unread_steps': unread,
            'waited': waited,
            'asked_names': quickcheck.asked_names(steps, vid, since),  # #611: the title rule tries them
            'other_names': quickcheck.held_names(steps, vid, since),  # #1088: and the proof-only ones among these
            'sure_sources': searches.title_sources(steps, vid, since),  # #420: distinct sure Sources, every way
            'imports': [i for i in br.altmount_imports(be_text) if lo <= br.parse_ts(i['start']) <= hi],
            'limit': br.limit_event(kf_text + '\n' + be_text, cfg['indexers'])}


FULL_CHECK = fullcheck.FULL_CHECK
STEP_ROLES = {'next': fullcheck.NEXT_EPISODE, 'stop': fullcheck.STOPPED_EARLY}  # a play's role in the report, by its step


def plays(titles, watch=None):
    """The steps that play each title once, in order (a quick check's, a Drill-down's), watched when `watch`."""
    return [{'do': 'play', 'title': list(t), 'watch': watch} for t in titles]


def quick_check_all(cfg, io):
    """The quick check (#270): play_check on 5 new titles drawn (and written to the ledger first)."""
    return play_check(cfg, io, checkkinds.QUICK, lambda check: plays(io.draw_titles(f"quick check {check['folder']}",
                                                                                 quickcheck.QUICK_KINDS)))


def full_check_all(cfg, io):
    """The full check (#271, #1009, #1300): play_check on 12 new titles (fullcheck.FULL_KINDS), each watched 70 s with
    three forward seeks and one rewind seek, and the extra titles a viewer opens, searches for or stops early
    (EXTRA_KINDS), all drawn and written to the ledger first, in a viewer's order (fullcheck.viewer_plan)."""
    def steps(check):
        name = f"{FULL_CHECK} {check['folder']}"
        titles = io.draw_titles(name, fullcheck.FULL_KINDS)
        extras = io.draw_titles(name, fullcheck.EXTRA_KINDS)
        return fullcheck.viewer_plan([list(t) for t in titles], [list(t) for t in extras], io.rng())
    return play_check(cfg, io, FULL_CHECK, steps)


def drill_all(cfg, io):
    """The Drill-down (#272): play_check on one failed title (`drill_title`, `drill_episode`), not drawn and not added
    to the ledger again; its suspected causes (drill.prepare) are marked after Diagnosis (write_check_ending)."""
    def title(check):
        t, check['drill_suspects'], check['named_by'] = drill.prepare(cfg['runs_root'], cfg['drill_title'], cfg.get('drill_episode'),
                                                   cfg.get('drill_entries') or (),
                                                   lambda imdb, episode: io.drill_title(imdb, episode))
        return plays([t], fullcheck.WATCHED if cfg.get('drill_full') else None)  # --full: watched as a full check watches
    return play_check(cfg, io, drill.KIND, title)


def _plan_connections(settings, cfg):
    """The Usenet provider's plan connections from Kaiju's flattened settings, else cfg['limit'] / PROVIDER_LIMIT."""
    kf = (settings or {}).get('kaijuflow') or {}
    for k, v in kf.items():
        if re.match(r'healthChecks\.providers\[[^\]]+\]\.connections$', k) and isinstance(v, int) and v > 0:
            return v
    return cfg.get('limit', testbed.PROVIDER_LIMIT)


def _gate_threshold(rows):
    """gate_threshold from livefeed.distributor_settings_rows."""
    return {r['key']: r['value'] for r in rows}.get('gate_threshold', livefeed.GATE_THRESHOLD)


def _indexer_live_rows(check, outcomes):
    """Indexer rows in the live-page contract's shape (`ms` instead of `s`)."""
    return [{'name': r['indexer'], 'searches': r['searches'], 'downloads': r['downloads'],
             'typical_ms': round(r['typical_s'] * 1000) if r['typical_s'] is not None else None,
             'slowest_ms': round(r['slowest_s'] * 1000) if r['slowest_s'] is not None else None}
            for r in quickcheck.indexer_rows(check, outcomes)]


LIVE_RESULT = {quickcheck.PLAYED: 'right video', quickcheck.NOTHING: 'nothing to show', quickcheck.FAIL: 'fail'}
LIVE_STEP_MAP = {VISIT_STEPS['list']: 'list', VISIT_STEPS['pause']: 'pause',
                 VISIT_STEPS['press']: 'press', VISIT_STEPS['watch']: 'watch'}


def play_check(cfg, io, kind, steps):
    """A real-use check of `kind` (the quick check, the full check, a Drill-down): the preflight for a check, a run
    folder, its steps (`steps(check)`, plays() or fullcheck.viewer_plan; its titles are the steps'), the test copies reset, the stand-in in record mode on the check's own empty store (so every answer
    comes from the live indexer, and its LIMIT_REACHED marker and RECORD lines work as in a record: the cap rule and the
    allowance count it), then each step: a play is a title's list, the Browse pause, one press of Best, stopped at the
    first video or watched (a full check's), and a viewer's step between plays is run_viewer_step's. In a full check, a
    hard-case title with nothing to play is replaced by another of its kind (fullcheck.replacement).
    The first "limit reached" stops the check with no verdict. Ctrl-C or SIGTERM stops it as it stops a run. The ending is
    written however it ends (write_check_ending)."""
    seen, stopped = {}, {}

    def stop(names):  # the preflight's everyday step (#560), by the owner's standing go: before its load reading and searches
        stopped['names'] = names  # set before the stop, so a stop cut short still starts them again
        error = io.stop_everyday(names)
        stopped['at'] = br.iso(io.now())
        return error
    busy = io.take_turn()  # before the preflight: it builds the image and stops the everyday Codename: Kaiju
    if busy:
        raise PreflightFailed([busy])
    try:  # until the check's folder is made, a refusal or an error starts again what the preflight stopped
        problems = io.preflight(seen, stop if cfg.get('stop_everyday') else None)
        if problems:
            raise PreflightFailed(problems)
        if seen.get('tvdb') == 'off':
            print(testbed.TVDB_OFF_SENTENCE, flush=True)
        if seen.get('altmount_peaks'):
            print(seen['altmount_peaks'], flush=True)
        started = io.now()
        run_dir = br.create_run_dir(cfg['runs_root'], cfg['name'], started)
        os.makedirs(os.path.join(run_dir, 'logs'))
    except BaseException:
        start_everyday_after_check(io, {'everyday_stopped': stopped.get('names'), 'folder': None, 'dir': None}, print)
        raise
    check = {'kind': kind, 'name': cfg['name'], 'status': 'ok', 'started': br.iso(started), 'dir': run_dir,
             'folder': os.path.basename(run_dir), 'titles': [], 'visits': [], 'null': None, 'stopped': None, 'error': None,
             'indexers': list(cfg['indexers']), 'browse_pause_s': 0 if cfg.get('no_head_start') else cfg['browse_pause'],
             'head_start': not bool(cfg.get('no_head_start')),
             'settings': {}, 'commit': None,
             'head': None, 'dirty': None, 'altmount': None, 'start_load': round(seen['load'], 2) if 'load' in seen else None,
             'machine': seen.get('machine'), 'tvdb': seen.get('tvdb'), 'stage': 'the draw', 'playing': None, 'viewer': [], 'replaced': [],
             'everyday_beside': seen.get('everyday_beside'),  # the everyday containers that ran when a quick check or a Drill-down started (#1442)
             'version': seen.get('version')}  # the Version the preflight judged the test image by (#558)
    logbuf, handle, failure, restore_signals = {}, None, None, lambda: None
    prev_head_start, head_start_changed = None, False
    check['plays'] = []  # both containers' lines and AltMount's pool reads per visit, for the evidence folders (never in raw.json)
    say = check_say(io, check)
    live = livefeed.Live(run_dir, io.now)
    live_lock, active_shows, showing, hunting_shows, show_seq, names_cache = threading.Lock(), {}, [], [], [0], {}
    log_follower, conn_counter, dist_live = None, None, None
    secrets = ()

    def current_showing():
        with live_lock:
            return list(showing)

    def current_hunting():
        with live_lock:
            return hunting_shows[-1] if hunting_shows else None

    def show_of(ref):
        with live_lock:
            return active_shows.get(ref)

    def cached_names(title):
        key = title[1]
        with live_lock:
            if key in names_cache:
                return names_cache[key]
        try:
            got = io.title_names(title)
        except Exception:  # noqa: BLE001  (TMDB down: judge says the other names could not be read)
            got = None
        with live_lock:
            names_cache[key] = got
        return got

    hunt = livefeed.Hunt(live, show_of, showing=current_showing, hunting=current_hunting)
    try:  # every exit from here on starts again what the preflight stopped (#560), a stop in the last seconds too
        say(f'{kind} {STARTED}')
        try:
            try:
                if stopped.get('names'):  # stopped by the preflight, started again however the check ends (the last finally)
                    everyday_stopped_for_check(check, stopped, say)
                if check['everyday_beside']:
                    say(quickcheck.beside_line(check['everyday_beside']))
                secrets = io.secret_values()
                check['settings'] = io.snapshot()
                check['distributor_settings'] = livefeed.distributor_settings_rows((check['settings'] or {}).get('kaijuflow'))
                check['head'], check['dirty'] = io.git_info()
                batch = batchgo.played(check['head'], (cfg.get('drill_title'), cfg.get('drill_episode')), cfg.get('batches', batchgo.BATCHES))
                if batch and not check['version']:  # (#667) the waiting changes this check plays, for drill.mark and diagnosis.record
                    _write(os.path.join(run_dir, batchgo.PLAYED), json.dumps(batch, indent=1))
                check['commit'] = check['version']['commit'] if check['version'] else io.image_label()
                _write(os.path.join(run_dir, 'settings.json'), json.dumps(check['settings'], indent=1, sort_keys=True))
                say(f'{STEP}{DRAW}')
                plan = steps(check)
                check['titles'] = [list(s['title']) for s in plan if s.get('title')]
                _write(os.path.join(run_dir, 'titles.json'), json.dumps(check['titles'], indent=1))
                check['planned'] = (sum(1 for s in plan if s['do'] in ('play', 'stop', 'next'))
                                    + (fullcheck.SCENE_PLAYED if kind == FULL_CHECK else 0))  # the plays, a viewer's steps left out
                check['scenes'] = []
                check['drawn'], check['titles_done'] = sum(1 for s in plan if s['do'] == 'play'), 0  # the titles drawn (titles_line)
                say(titles_line(check))
                plan_conns = _plan_connections(check['settings'], cfg)
                live.write('check', kind=kind, version=(check['version']['version'] if check.get('version') else None),
                           planned=check['planned'], plan_connections=plan_conns,
                           gate_threshold=_gate_threshold(check['distributor_settings']),
                           head_start=check['head_start'],
                           distributor_settings=check['distributor_settings'], features=livefeed.FEATURES_040)
                if cfg.get('no_head_start'):
                    prev_head_start = io.set_head_start(False)
                    head_start_changed = True
                    check['settings'] = io.snapshot()
                    _write(os.path.join(run_dir, 'settings.json'), json.dumps(check['settings'], indent=1, sort_keys=True))
                check['stage'] = 'the reset'
                live.write('stage', name='reset', say='Resetting test copies and verifying the Distributor')
                say(f'{STEP}{RESET}')
                io.reset(testbed.check_sides(check['version']), say)
                check['altmount'] = io.altmount_image()  # after the reset, which starts the copy (#287); None from 0.9.0 on
                if check['version']:  # the AltMount the reset started is the Version's too (#558), or nothing is played
                    problem = altmount_version_problem(check['version']['version'], check['version'], io)
                    if problem:
                        raise VersionRefused(problem)
                live.write('distributor', state='running')
                after_reset = br.iso(io.now())
                altmount = io.altmount_pool()  # read while each play runs (#379): one login for the check
                res_factory = getattr(io, 'container_resources', None)
                res_got = res_factory() if callable(res_factory) else None
                resources = res_got if callable(res_got) else (res_factory if isinstance(res_got, dict) else None)
                io.open_check_store(run_dir)
                handle = io.start_standin(os.path.join(run_dir, 'logs', 'standin.log'), mode='record')
                if hasattr(io, 'follow_logs'):
                    log_follower = io.follow_logs(KF_CONTAINER, after_reset, hunt.feed)
                if hasattr(io, 'provider_connections'):
                    conn_counter = livefeed.Connections(
                        live, io.provider_connections, plan_conns, showing=current_showing,
                        open_=getattr(io, 'distributor_open', lambda: None),
                        every=cfg.get('conn_poll_s', 1.0)).start()
                if hasattr(io, 'distributor_live'):
                    dist_live = livefeed.DistributorLive(
                        live, io.distributor_live,
                        label_for=lambda cid: current_showing() if cid is None else None,
                        every=cfg.get('dist_live_poll_s', 0.75)).start()
                check['stage'] = 'the plays'
                live.write('stage', name='titles', say=f"Playing {check['planned']} videos")

                def play(title, watch, role, visit_fn=None, on_watch_start=None, pause_s=None):
                    step_pause_s = 0 if cfg.get('no_head_start') else (cfg['browse_pause'] if pause_s is None else pause_s)
                    with live_lock:
                        check['playing'] = {'side': 'kaijuflow', 'phase': 'cold', 'round': None, 'title': title[2]}  # stop_note's shape
                        show_seq[0] += 1
                        show_id = f's{show_seq[0]}'
                        active_shows[title[1]] = show_id
                        showing.append(title[2])
                        hunting_shows.append(show_id)
                    live.write('show', show=show_id, title=title[2], kind=('episode' if title[0] == 'series' else 'film'),
                               role=role or 'title')
                    skip_emitted = [False]
                    pause_emitted = [False]

                    def _planned_watch_s(mode):
                        if mode == fullcheck.LONG_FILM:
                            return fullcheck.LONG_FILM_S + fullcheck.LONG_PAUSE_S
                        if mode == fullcheck.SECOND_FILM:
                            return fullcheck.SECOND_FILM_S
                        if mode == fullcheck.THIRD_FILM:
                            return fullcheck.THIRD_FILM_S
                        if mode == fullcheck.STOPPED_EARLY:
                            return fullcheck.STOP_AFTER_S
                        if mode == fullcheck.DIST_STOPPED:
                            return fullcheck.DIST_STOP_BEFORE_S + fullcheck.DIST_STOP_AFTER_S
                        if mode == fullcheck.WATCHED:
                            return fullcheck.planned_watch_s()
                        return None

                    def step(name):  # the visit's steps as they start (#496): its list, the Browse pause, the press, the watch
                        say(f"{STEP}{name}: {title[2]}" + (f' ({role})' if role and name == 'list' else ''))
                        if name == VISIT_STEPS['pause']:
                            pause_emitted[0] = True
                            live.write('show_step', show=show_id, step='pause', ms=int(step_pause_s * 1000))
                        elif name == VISIT_STEPS['press']:
                            if not pause_emitted[0]:
                                pause_emitted[0] = True
                                live.write('show_step', show=show_id, step='pause', ms=0)
                            live.write('show_step', show=show_id, step='press')
                        elif name == VISIT_STEPS['watch']:
                            live.write('show_step', show=show_id, step='watch', planned_s=_planned_watch_s(watch))
                        elif name in LIVE_STEP_MAP:
                            live.write('show_step', show=show_id, step=LIVE_STEP_MAP[name])
                        if name == VISIT_STEPS['watch']:
                            with live_lock:
                                if show_id in hunting_shows:
                                    hunting_shows.remove(show_id)
                            if on_watch_start:
                                on_watch_start()

                    def on_skip():
                        skip_emitted[0] = True
                        live.write('show_step', show=show_id, step='skip')
                    step.on_skip = on_skip
                    step.on_seek = lambda ev: live.write('seek', show=show_id, **ev)
                    step.on_buffer = lambda ev: live.write('buffer', show=show_id, **ev)
                    with live_lock:
                        after = check['visits'][-1]['t_end'] if check['visits'] else None
                    play_entry = []
                    try:
                        v = collect_check_visit(cfg, io, title, logbuf, play_entry, secrets,
                                                after=after, watch=watch, pool=altmount, step=step,
                                                visit_fn=visit_fn, log_lock=live_lock, pause_s=step_pause_s,
                                                resources=resources)
                    finally:
                        with live_lock:
                            if title[2] in showing:
                                showing.remove(title[2])
                            if show_id in hunting_shows:
                                hunting_shows.remove(show_id)
                    if role:
                        v['role'] = role
                    with live_lock:
                        check['visits'].append(v)
                        check['plays'].extend(play_entry)
                        check.setdefault('_show_ids', {})[id(v)] = show_id
                        check['playing'] = ({'side': 'kaijuflow', 'phase': 'cold', 'round': None, 'title': showing[-1]}
                                            if showing else None)
                    if (v['play'] or {}).get('plays'):  # the title's length, to tell a sample from it (quickcheck.too_short)
                        try:
                            v['runtime_min'] = io.title_runtime(title)
                        except Exception as e:  # noqa: BLE001  (TMDB down: the check goes on, and its report says so)
                            v['runtime_min'], v['runtime_error'] = None, br.scrub_text(f'{type(e).__name__}: {e}')
                    got = v['play'] or {}
                    watched = got.get('watch')
                    if v.get('list_s') is not None:
                        live.write('show_step', show=show_id, step='list', ms=round(v['list_s'] * 1000), sources=v.get('sources') or 0)
                    if got.get('plays') and got.get('first_byte_s') is not None:
                        live.write('show_step', show=show_id, step='video', ms=round(got['first_byte_s'] * 1000))
                    if watched and not skip_emitted[0] and watched.get('after_skip_s') is not None:
                        live.write('show_step', show=show_id, step='skip')
                    live.write('show_step', show=show_id, step='done')
                    live_outcome = quickcheck.judge(v, names=lambda: cached_names(title), indexers=check['indexers'])
                    watched_s = ((watched.get('watched_s') or 0) + (watched.get('after_skip_s') or 0)) if watched else None
                    live.write('show_end', show=show_id, result=LIVE_RESULT[live_outcome['outcome']],
                               why=live_outcome['why'] or None,
                               list_ms=round(v['list_s'] * 1000) if v.get('list_s') is not None else None,
                               start_ms=round(live_outcome['start_s'] * 1000) if live_outcome.get('start_s') is not None else None,
                               watched_s=watched_s, freezes=(1 if watched.get('freeze') else 0) if watched else 0)
                    if live_outcome['outcome'] == quickcheck.FAIL:
                        live.write('fail', show=show_id, say=f"{title[2]}: {live_outcome['why']}")
                    say(f"{title[2]}: {'video' if got.get('plays') else 'no video'} list {v['list_s']} s start {got.get('first_byte_s')} s"
                        + (f"; {watched_line(watched)}" if watched else '') + (f' ({role})' if role else ''))
                    if not role:  # a drawn title's play (or its replacement's), not a next episode's or one stopped early
                        check['titles_done'] += 1
                        say(titles_line(check))
                    _check_cap(io, {'limit': v['limit'], 'side': 'Codename: Kaiju', 'title': title[2], 't_end': v['t_end']}, since=started)
                    return v

                left = []  # the lists a viewer's step left, judged once the next list was asked for
                not_watched_on = {}  # a drawn title a viewer would not watch on from: its id -> why (nothing to play, a fail)
                for step in plan:
                    if step['do'] in ('browse', 'search'):
                        say(f"{STEP}{VIEWER_STEPS[step['do']]}: {step['title'][2]}")
                        seen, opened = run_viewer_step(io, step)
                        if 'list_status' in seen:  # it asked for a list (a search that found nothing asked for none)
                            head_starts_after(io, left, say)
                            left = [(seen, opened)] if opened else []
                        check['viewer'].append(seen)
                        say(fullcheck.viewer_text(seen))
                        live.write('viewer', say=fullcheck.viewer_text(seen))
                        continue
                    title = step.get('title')
                    if step['do'] == 'next' and step['after'][1] in not_watched_on:  # a viewer would not pick its next episode
                        skipped = {'do': 'next', 'label': step['after'][2], 'found': None,
                                   'skipped': not_watched_on[step['after'][1]]}
                        check['viewer'].append(skipped)
                        live.write('viewer', say=fullcheck.viewer_text(skipped))
                        check['planned'] -= 1
                        live.write('check', planned=check['planned'])
                        continue
                    if step['do'] == 'next':
                        say(f"{STEP}{VIEWER_STEPS['next']}: {step['after'][2]}")
                        try:
                            title, error = io.next_episode(step['after'], f"{kind} {check['folder']}"), None
                        except pool.TmdbError as e:  # TMDB down: the step is said not done, the check goes on
                            title, error = None, str(e)
                        if not title:
                            skipped = {'do': 'next', 'label': step['after'][2], 'found': None,
                                       **({'error': error} if error else {})}
                            check['viewer'].append(skipped)
                            live.write('viewer', say=fullcheck.viewer_text(skipped))
                            check['planned'] -= 1
                            live.write('check', planned=check['planned'])
                            continue
                        check['titles'].append(list(title))
                    v = play(title, step.get('watch'), STEP_ROLES.get(step['do']), pause_s=step.get('pause_s'))
                    head_starts_after(io, left, say)
                    left = []
                    if kind == FULL_CHECK and step['do'] == 'play':
                        replaced = len(check['replaced'])
                        replace_hard_case(io, check, run_dir, v,
                                          lambda new: play(new, step.get('watch'), None, pause_s=step.get('pause_s')),
                                          say, live=live)
                        judged = quickcheck.judge(v, indexers=check['indexers'])['outcome']
                        if judged != quickcheck.PLAYED:
                            not_watched_on[title[1]] = ('it failed' if judged == quickcheck.FAIL else 'it had nothing to play'
                                                        + (' and was replaced' if len(check['replaced']) > replaced else ''))
                if kind == FULL_CHECK:
                    run_full_scenes(cfg, io, check, run_dir, play, hunt, live, say, cached_names, live_lock,
                                    conn_counter=conn_counter, plan_conns=plan_conns, logbuf=logbuf,
                                    secrets=secrets, altmount=altmount, resources=resources, started=started)
                _write(os.path.join(run_dir, 'titles.json'), json.dumps(check['titles'], indent=1))
            except CapReached as e:
                check['status'], check['null'] = 'null', {'indexer': e.indexer, 'time': e.time, 'where': e.where}
                if e.cut_visit and check['visits']:  # the play the limit cut says nothing of KaijuFlow: kept in raw.json, not judged
                    check['visits'][-1]['cut_by_limit'] = True
            except KeyboardInterrupt as e:  # Ctrl-C or SIGTERM: the titles that finished are kept and judged, no verdict
                restore_signals = check_stopped(io, check, e)
            finally:
                try:
                    if dist_live:
                        dist_live.stop()
                    if conn_counter:
                        check['connections'] = conn_counter.stop()
                        check['connection_samples'] = list(conn_counter.samples)
                    if log_follower:
                        log_follower.stop()
                    check['distributor_crashes'] = list(hunt.crashes)
                    check['distributor_log'] = list(hunt.distributor_lines)
                    if handle:
                        handle.stop()
                        late = io.marker()  # a limit after the last title's check (a late grab of the Walk) still stops it
                        if late and check['status'] == 'ok':
                            check['status'] = 'null'
                            check['null'] = {'indexer': late.get('indexer', 'unknown'), 'time': late.get('time', '?'),
                                             'where': 'indexer stand-in LIMIT_REACHED.json, after the last title'}
                finally:
                    try:
                        io.stop_all()
                    finally:
                        if head_start_changed:
                            try:
                                io.set_head_start(prev_head_start != testbed.HEAD_START_OFF)
                            except Exception as e:  # noqa: BLE001
                                say(f'warning: could not restore play.whenToResolve after check ({type(e).__name__}: {e})')
        except KeyboardInterrupt as e:  # (#554 second review) a stop in the last seconds, while the test copies were being
            # stopped (the inner finally): kept as the owner's stop, so the ending is written and the everyday KaijuFlow started
            restore_signals = check_stopped(io, check, e)
        except (draw.Refused, pool.TmdbError, VersionRefused) as e:  # the draw could not be made or the Version's AltMount
            # did not start: its one sentence, no traceback
            check['status'], check['error'] = 'failed', str(e)
        except Exception as e:  # noqa: BLE001
            check['status'], check['error'] = 'failed', br.scrub_text(f'{type(e).__name__}: {e}')
            failure = e
        ended = None
        try:
            live.write('stage', name='ending', say='Writing report and verdict')
            say(f'{STEP}{ENDING}')
            write_check_ending(cfg, io, check, started, logbuf, live=live, names_cache=names_cache, secrets=secrets)
            ended = ended_line(check_result(check), check_exit(check), check['headline'])
        finally:
            say(ended or ended_line('failed', 1, 'its ending could not be written'))
            io.close_check_store()  # after the ending: the evidence folders keep a failed play's answers first
    finally:
        try:  # a pass, a fail, the owner's stop or an error: what the check stopped is started again (#560)
            start_everyday_after_check(io, check, say)
        finally:
            restore_signals()
    if failure:
        raise failure
    return check


def _append(path, text):
    with open(path, 'a') as f:
        f.write(text)


def check_stopped(io, check, stopped_by):
    """A check stopped by Ctrl-C or SIGTERM (`stopped_by`, the KeyboardInterrupt or Stop): marked stopped, with its
    stop_note; the titles that finished are kept and judged, no verdict. Returns finish_after_stop's restore function."""
    check['status'] = 'stopped'
    check['stopped'] = stop_note(io, stopped_by, check['stage'], len(check['visits']), check.get('planned', len(check['titles'])),
                                 check['playing'])
    check['stopped_text'] = br.stopped_text(check['stopped'])
    return finish_after_stop(check['stopped'], 'check', 'report.md, raw.json, meta.json and the INDEX.md row')


def everyday_stopped_for_check(check, stopped, say):
    """(#560) The everyday KaijuFlow's containers the check's preflight stopped (`stopped`: names, at) named in the
    check's folder (EVERYDAY_NOTE), in meta.json (`everyday_stopped`) and in its progress, once the folder is made."""
    names = check['everyday_stopped'] = stopped['names']
    _append(os.path.join(check['dir'], EVERYDAY_NOTE),
            f"{everyday_text(names, 'the')} stopped by the check ({EVERYDAY_FLAG}) at {stopped['at']}\n")
    say(f'{everyday_text(names)} stopped for the check ({EVERYDAY_FLAG}); it is started again when the check ends.')


def start_everyday_after_check(io, check, say):
    """(#560) The containers of the everyday KaijuFlow this check stopped (`everyday_stopped`) started again, however it
    ended, its preflight refusing too; one it did not stop is never started. Said, and written in the folder's
    EVERYDAY_NOTE when the check has a folder (`dir`; a refused preflight made none); one that does not start again is
    said with its command and the owner alerted, and the check's own result stands."""
    names = check.get('everyday_stopped')
    if not names:
        return
    error = io.start_everyday(names)
    at = br.iso(io.now())
    if error:
        line = (f'The everyday Codename: Kaiju could not be started again (docker: {error}): start it with docker start '
                f"{' '.join(names)}.")
        try:
            io.alert(f"{line} The check {check['folder'] or 'refused by its preflight'} stopped it.")
        except Exception:  # noqa: BLE001  (the line below says it anyway)
            pass
    else:
        line = f"The everyday Codename: Kaiju was started again ({', '.join(names)})."
    if check.get('dir'):
        _append(os.path.join(check['dir'], EVERYDAY_NOTE), f'{line} ({at})\n')
    say(line)


def run_full_scenes(cfg, io, check, run_dir, play, hunt, live, say, cached_names, live_lock,
                    conn_counter=None, plan_conns=None, logbuf=None, secrets=(), altmount=None,
                    resources=None, started=None):
    """The 3 scenes after a full check's 12 titles (#1006, #1009):
    1. 10-minute stress & lag scene: baseline + quiet seek (25%), contention with overlapping 4-minute second film (50% seek)
       and 3 rapid browses (+5 s, +20 s, +160 s) + busy seek (60%), 75 s pause, resume + seek (85%).
    2. Distributor stopped mid-film: kills only kaiju-distributor in kaijuflow-test; must resume within 30 s.
    3. Old list pressed: forgets play-sessions.json and regeneration-groups.json while stopped, then presses Best.
    Every scene draws fresh titles never searched before and draws a replacement on nothing to play."""
    check['stage'] = 'the scenes'

    draw_lock = threading.Lock()

    def draw_one():
        with draw_lock:
            title = [list(t) for t in io.draw_titles(f"{check['kind']} {check['folder']}", {'popular-film': 1})][0]
            with live_lock:
                check['titles'].append(title)
                _write(os.path.join(run_dir, 'titles.json'), json.dumps(check['titles'], indent=1))
        return title

    def play_with_replace(role, runner):
        pending_replace = None
        for attempt in range(fullcheck.SCENE_REPLACE_TRIES + 1):
            try:
                title = draw_one()
            except (draw.Refused, pool.TmdbError) as e:
                if pending_replace is not None:
                    with live_lock:
                        check['replaced'].append({'label': pending_replace[2], 'kind': pending_replace[3], 'by': None, 'why': str(e)})
                return None, None, None, f'could not draw a title: {e}'
            if pending_replace is not None:
                with live_lock:
                    check['replaced'].append({'label': pending_replace[2], 'kind': pending_replace[3], 'by': title[2]})
                pending_replace = None
            v = runner(title)
            o = quickcheck.judge(v, names=lambda t=title: cached_names(t), indexers=check['indexers'])
            if o['outcome'] == quickcheck.NOTHING and attempt < fullcheck.SCENE_REPLACE_TRIES:
                pending_replace = title
                with live_lock:
                    check['planned'] += 1
                    live.write('check', planned=check['planned'])
                continue
            return title, v, o, None
        return None, None, None, 'no playable title found'

    # --- Scene 1: 10-minute stress & lag scene (#1009) ---
    live.write('stage', name='long film',
               say='10-minute stress & lag scene: baseline, overlapping second film & rapid browses, 75 s pause, resume')
    say(f'{STEP}scene: long film')
    beside = {'thread': None, 'browsed': [], 'second': None, 'third': None, 'error': None, 'cap': None}
    cancel_beside = threading.Event()
    gap_s = cfg.get('scene_gap_s')
    browse_deltas = (5, 15, 140) if gap_s is None else tuple(d * (gap_s / 60.0) for d in (5, 15, 140))
    third_delay_s = fullcheck.THIRD_FILM_DELAY_S if gap_s is None else fullcheck.THIRD_FILM_DELAY_S * (gap_s / 60.0)

    def run_second():
        try:
            beside['second'] = play_with_replace(
                fullcheck.SECOND_FILM,
                lambda t: play(t, fullcheck.SECOND_FILM, fullcheck.SECOND_FILM,
                               pause_s=fullcheck.SCENE_PAUSES[fullcheck.SECOND_FILM]))
        except CapReached as e:
            beside['cap'] = e
            cancel_beside.set()
        except Exception as e:  # noqa: BLE001
            beside['error'] = br.scrub_text(f'{type(e).__name__}: {e}')

    def run_third():
        if third_delay_s > 0 and cancel_beside.wait(third_delay_s):
            return
        if cancel_beside.is_set():
            return
        try:
            beside['third'] = play_with_replace(
                fullcheck.THIRD_FILM,
                lambda t: play(t, fullcheck.THIRD_FILM, fullcheck.THIRD_FILM,
                               pause_s=fullcheck.SCENE_PAUSES[fullcheck.THIRD_FILM]))
        except CapReached as e:
            beside['cap'] = e
            cancel_beside.set()
        except Exception as e:  # noqa: BLE001
            beside['error'] = br.scrub_text(f'{type(e).__name__}: {e}')

    def run_beside():
        second_thread = threading.Thread(target=run_second, daemon=True)
        third_thread = threading.Thread(target=run_third, daemon=True)
        second_thread.start()
        third_thread.start()
        try:
            for idx in range(fullcheck.LONG_BROWSE_COUNT):
                wait_s = browse_deltas[idx] if idx < len(browse_deltas) else browse_deltas[-1]
                if wait_s > 0 and cancel_beside.wait(wait_s):
                    break
                if cancel_beside.is_set():
                    break
                try:
                    bt = draw_one()
                    seen = {'do': 'browse', 'label': bt[2], 'id': bt[1], 't_start': br.iso(io.now()), **io.browse(bt[0], bt[1])}
                    with live_lock:
                        check['viewer'].append(seen)
                    beside['browsed'].append(bt[2])
                    txt = fullcheck.viewer_text(seen)
                    say(txt)
                    live.write('viewer', say=txt)
                except (draw.Refused, pool.TmdbError) as e:
                    beside['browsed'].append(f'draw failed ({e})')
        except CapReached as e:
            beside['cap'] = e
            cancel_beside.set()
        except Exception as e:  # noqa: BLE001
            beside['error'] = br.scrub_text(f'{type(e).__name__}: {e}')
        finally:
            join_to = 10 if cancel_beside.is_set() else None
            second_thread.join(timeout=join_to)
            third_thread.join(timeout=join_to)

    def start_beside():
        if beside['thread'] is None:
            th = threading.Thread(target=run_beside, daemon=True)
            beside['thread'] = th
            th.start()

    def on_phase(phase):
        phase_dur = {'baseline': 90, 'contention': 240, 'pause': fullcheck.LONG_PAUSE_S, 'resume': 195}.get(phase)
        live.write('scene_phase', phase=phase, duration_s=phase_dur,
                   third_in_s=(round(third_delay_s) if phase == 'contention' else None),
                   browse_deltas=list(browse_deltas) if phase == 'contention' else None)
        if phase == 'contention':
            start_beside()

    def stress_visit(k, vid, pause_s, step):
        if hasattr(io, 'check_visit_stress'):
            return io.check_visit_stress(k, vid, pause_s, on_phase=on_phase, step=step)
        step.on_phase = on_phase
        return io.check_visit(k, vid, pause_s, fullcheck.LONG_FILM, step=step)

    try:
        t1, v1, o1, err1 = play_with_replace(
            fullcheck.LONG_FILM,
            lambda t: play(t, fullcheck.LONG_FILM, fullcheck.LONG_FILM, visit_fn=stress_visit,
                           pause_s=fullcheck.SCENE_PAUSES[fullcheck.LONG_FILM]))
    except BaseException:
        cancel_beside.set()
        if beside['thread'] is not None:
            beside['thread'].join(timeout=10)
        raise
    if err1 or (o1 and o1['outcome'] != quickcheck.PLAYED):
        cancel_beside.set()
    if beside['thread'] is not None:
        beside['thread'].join()
    if beside['cap'] is not None:
        raise beside['cap']
    sec = beside['second']
    t2, v2, o2, err2 = sec if sec else (None, None, None, 'second film did not run')
    thd = beside['third']
    t3, v3, o3, err3 = thd if thd else (None, None, None, None)
    s1_why = []
    if err1:
        s1_why.append(f'long film: {err1}')
    elif o1['outcome'] != quickcheck.PLAYED:
        s1_why.append(f"long film {t1[2]}: {o1['why']}")
    if beside['error']:
        s1_why.append(f"beside activity: {beside['error']}")
    elif err2:
        s1_why.append(f'second film: {err2}')
    elif o2 and o2['outcome'] != quickcheck.PLAYED:
        s1_why.append(f"second film {t2[2]}: {o2['why']}")
    if err3:
        s1_why.append(f'third film: {err3}')
    elif o3 and o3['outcome'] != quickcheck.PLAYED:
        s1_why.append(f"third film {t3[2]}: {o3['why']}")
    w1 = ((v1 or {}).get('play') or {}).get('watch') or {}
    w2 = ((v2 or {}).get('play') or {}).get('watch') or {}
    conn_peak = None
    if conn_counter is not None:
        with conn_counter._lock:
            conn_peak = conn_counter.peak
    s1_stress = fullcheck.stress_summary(w1, peak=conn_peak, plan=plan_conns)
    if s1_why:
        s1_summary = '; '.join(s1_why) + (f' ({s1_stress})' if s1_stress else '')
    elif s1_stress:
        s1_summary = s1_stress
    else:
        s1_summary = (f"{t1[2]} watched {w1.get('watched_s', 0)} s; {t2[2]} watched {w2.get('watched_s', 0)} s beside it; "
                      f"browsed {len(beside['browsed'])} titles")
    s1 = {'id': 'long_film',
          'name': 'Stress & lag scene (10 min with overlapping second film, rapid browses & 75 s pause)',
          'ok': not s1_why, 'why': '; '.join(s1_why) if s1_why else None,
          'long_film': t1[2] if t1 else None, 'second_film': t2[2] if t2 else None,
          'third_film': t3[2] if t3 else None,
          'browsed': beside['browsed'],
          'lag_warnings': list(w1.get('lag_warnings') or []),
          'min_buffer_s': w1.get('min_buffer_s'),
          'quiet_seek_s': w1.get('quiet_seek_s'),
          'busy_seek_s': w1.get('busy_seek_s'),
          'resume_seek_s': w1.get('resume_seek_s'),
          'summary': s1_summary}
    check['scenes'].append(s1)
    s1_show_id = check.get('_show_ids', {}).get(id(v1)) if v1 is not None else None
    if s1_show_id and s1_summary:
        w1_s = ((w1.get('watched_s') or 0) + (w1.get('after_skip_s') or 0)) if w1 else None
        live.write('show_end', show=s1_show_id, result=('right video' if s1['ok'] else 'fail'),
                   why=s1_summary,
                   list_ms=round(v1['list_s'] * 1000) if v1.get('list_s') is not None else None,
                   start_ms=round(o1['start_s'] * 1000) if o1 and o1.get('start_s') is not None else None,
                   watched_s=w1_s, freezes=(1 if w1.get('freeze') else 0) if w1 else 0)
    if not s1['ok']:
        live.write('fail', show=None, say=f"{s1['name']}: {s1['why']}")

    # --- Scene 2: Distributor stopped mid-film (resumes within 30 s, else fail) ---
    live.write('stage', name='distributor stopped', say='Stopping the Distributor mid-film; must resume within 30 s')
    say(f'{STEP}scene: distributor stopped')

    def dist_stop_visit(k, vid, pause_s, step):
        def do_stop():
            hunt.mark_stopping(True, now=io.now)
            io.stop_distributor()
        try:
            return io.check_visit_distributor_stop(k, vid, pause_s, do_stop, step=step)
        finally:
            hunt.mark_stopping(False, now=io.now)

    td, vd, od, errd = play_with_replace(
        fullcheck.DIST_STOPPED,
        lambda t: play(t, None, fullcheck.DIST_STOPPED, visit_fn=dist_stop_visit,
                       pause_s=fullcheck.SCENE_PAUSES[fullcheck.DIST_STOPPED]))
    wd = ((vd or {}).get('play') or {}).get('watch') or {}
    recovered = bool(wd.get('recovered'))
    rec_s = wd.get('recovery_s')
    d_why = None
    if errd:
        d_why = errd
    elif od['outcome'] != quickcheck.PLAYED:
        d_why = f"{td[2]}: {od['why']}"
    elif not recovered or rec_s is None or rec_s > fullcheck.DIST_RECOVERY_LIMIT_S:
        d_why = f"{td[2]} did not resume within {fullcheck.DIST_RECOVERY_LIMIT_S} s (recovery={rec_s} s)"
    s2 = {'id': 'distributor_stopped', 'name': 'Distributor stopped mid-film',
          'ok': d_why is None, 'why': d_why, 'title': td[2] if td else None,
          'recovery_s': rec_s, 'limit_s': fullcheck.DIST_RECOVERY_LIMIT_S,
          'summary': (f"{td[2]} resumed in {rec_s} s (limit {fullcheck.DIST_RECOVERY_LIMIT_S} s) and kept playing"
                      if d_why is None else d_why)}
    check['scenes'].append(s2)
    if not s2['ok']:
        live.write('fail', show=check.get('_show_ids', {}).get(id(vd)), say=f"{s2['name']}: {s2['why']}")

    # --- Scene 3: Old list pressed (forgets play-sessions.json and regeneration-groups.json while stopped) ---
    live.write('stage', name='old list', say='Pressing an old list after Kaiju forgets it (2.5 h expiry simulated)')
    say(f'{STEP}scene: old list')

    def old_list_visit(k, vid, pause_s, step):
        out, best = io.list_only(k, vid)
        if best is None:
            return out
        if pause_s:
            step(VISIT_STEPS['pause'])
            io.sleep(pause_s)
            out['browse_pause_s'] = pause_s
        hunt.mark_stopping(True, now=io.now)
        try:
            io.forget_lists(say)
        finally:
            hunt.mark_stopping(False, now=io.now)
        live.write('distributor', state='running')
        out['play'] = io.press_stream(best, k, fullcheck.WATCHED, step=step)
        return out

    to, vo, oo, erro = play_with_replace(
        fullcheck.OLD_LIST,
        lambda t: play(t, fullcheck.WATCHED, fullcheck.OLD_LIST, visit_fn=old_list_visit,
                       pause_s=fullcheck.SCENE_PAUSES[fullcheck.OLD_LIST]))
    relisted = False
    if vo is not None:
        relisted = any(s.get('step') == 'list' and s.get('again') == 'play_entry' for s in vo.get('steps') or [])
        if not relisted and check.get('plays'):
            idx = check['visits'].index(vo) if vo in check['visits'] else -1
            if 0 <= idx < len(check['plays']):
                relisted = 'after its list expired' in (check['plays'][idx].get('kf_text') or '')
    o_why = None
    if erro:
        o_why = erro
    elif oo['outcome'] != quickcheck.PLAYED:
        o_why = f"{to[2]}: {oo['why']}"
    elif not relisted:
        o_why = f"{to[2]} played without re-searching its expired list"
    sim_note = ('The test copy was made to forget the list (play-sessions.json and regeneration-groups.json were '
                'removed while Kaiju was stopped; 2.5 h was not waited).')

    # --- Scene 3b (#1300): Warm post-restart replay sensor (measuring only; intentional ADR 0010 exception) ---
    # Replays one already-played title after restart (no wipe, no extra TMDB draw) to measure library-hit vs cold
    # re-import. Measuring-only: never fails Scene 3 or expands `What is a fail` in rules.md.
    warm_target = fullcheck.pick_warm_replay_title(check.get('visits') or [])
    if warm_target is None:
        warm_replay = {
            'title': None, 'id': None, 'ok': False, 'plays': False, 'first_byte_s': None,
            'mode': fullcheck.WARM_SKIPPED, 'library_hit': False, 'cold_reimport': False,
            'why': 'no earlier played title available to replay',
        }
    else:
        say(f"{STEP}scene: warm restart replay ({warm_target[2]})")
        restart_err = None
        hunt.mark_stopping(True, now=io.now)
        try:
            if hasattr(io, 'restart_kaijuflow'):
                io.restart_kaijuflow(say)
        except Exception as e:  # noqa: BLE001
            restart_err = br.scrub_text(f'{type(e).__name__}: {e}')
        finally:
            hunt.mark_stopping(False, now=io.now)
        if restart_err is not None:
            warm_replay = {
                'title': warm_target[2], 'id': warm_target[1], 'ok': False, 'plays': False,
                'first_byte_s': None, 'mode': fullcheck.WARM_FAILED,
                'library_hit': False, 'cold_reimport': False,
                'why': f'warm restart failed: {restart_err}',
            }
        else:
            live.write('distributor', state='running')
            warm_after = br.iso(io.now())
            warm_plays = []
            wv = collect_check_visit(cfg, io, warm_target, logbuf if logbuf is not None else {}, warm_plays,
                                     secrets, after=warm_after, watch=None, pool=altmount,
                                     log_lock=live_lock, pause_s=0, resources=resources)
            try:
                _check_cap(io, {'limit': wv['limit'], 'side': 'Codename: Kaiju', 'title': warm_target[2], 't_end': wv['t_end']},
                           since=started)
            except CapReached as e:
                # wv is not appended to check['visits'], so never mark Scene 3a's completed visit cut_by_limit
                raise CapReached(e.indexer, e.time, e.where, cut_visit=False) from e
            warm_kf_text = warm_plays[0]['kf_text'] if warm_plays else ''
            warm_steps, _ = br.read_step_lines(warm_kf_text)
            wplay = wv.get('play') or {}
            wo = quickcheck.judge(wv, names=lambda t=warm_target: cached_names(t), indexers=check['indexers'])
            w_ok = wo['outcome'] == quickcheck.PLAYED
            w_mode = fullcheck.warm_replay_mode(warm_kf_text, warm_steps, played=w_ok)
            w_why = None if w_ok else (wo.get('why') or wplay.get('note') or 'no video')
            warm_replay = {
                'title': warm_target[2], 'id': warm_target[1], 'ok': w_ok,
                'plays': bool(wplay.get('plays')), 'first_byte_s': wplay.get('first_byte_s'),
                'mode': w_mode,
                'library_hit': w_mode == fullcheck.WARM_LIBRARY_HIT,
                'cold_reimport': w_mode == fullcheck.WARM_COLD_REIMPORT,
                'why': w_why,
            }

    s3_summary = (f"{to[2]} re-searched its expired list and played the right video; "
                  f"warm replay: {fullcheck.warm_replay_text(warm_replay)}"
                  if o_why is None else o_why)
    s3 = {'id': 'old_list', 'name': 'Old list pressed',
          'ok': o_why is None, 'why': o_why, 'title': to[2] if to else None,
          'relisted': relisted, 'simulated': sim_note,
          'warm_replay': warm_replay,
          'summary': s3_summary}
    check['scenes'].append(s3)
    if not s3['ok']:
        live.write('fail', show=check.get('_show_ids', {}).get(id(vo)), say=f"{s3['name']}: {s3['why']}")


def replace_hard_case(io, check, run_dir, v, play, say, live=None):
    """A full check's drawn title played (`v`, its visit): while it is a hard case with nothing to play, another title
    of its kind is drawn and played in its place (`play(title)` -> its visit), REPLACE_TRIES times at most
    (fullcheck.replacement). Each replacement goes into the check's titles, titles.json, its plays planned and its
    `replaced` and its titles drawn (titles_line); a kind with no new title left keeps its nothing to play, with why.
    Each draw is said as a step (`say`, check_say, #496)."""
    tries = 0
    while instead := fullcheck.replacement(quickcheck.judge(v, indexers=check['indexers']), tries):
        tries += 1
        say(f"{STEP}{REPLACE}: {v['label']}")
        try:
            new = [list(t) for t in io.draw_titles(f"{check['kind']} {check['folder']}", {instead: 1})][0]
        except (draw.Refused, pool.TmdbError) as e:  # no title of the kind: its nothing to play stands
            check['replaced'].append({'label': v['label'], 'kind': instead, 'by': None, 'why': str(e)})
            return
        check['replaced'].append({'label': v['label'], 'kind': instead, 'by': new[2]})
        check['titles'].append(new)
        _write(os.path.join(run_dir, 'titles.json'), json.dumps(check['titles'], indent=1))
        check['planned'] += 1
        check['drawn'] += 1
        if live is not None:
            live.write('check', planned=check['planned'])
        v = play(new)


def run_viewer_step(io, step):
    """A full check's step between plays (fullcheck.viewer_plan), never a play: `browse` asks for a title's list and
    leaves it (its Head start begins, and the next list stops it); `search` finds a title by its name on TMDB first, as
    a viewer searches, then asks for the top hit's list the same way. (what it saw, the list it left or None): what it
    saw is {'do', 'label', 'id', 'list_status', 'list_s', 'sources'}, a search's with 'name', 'found' (the hit's id, None
    when the name found nothing) and 'same'; the list left is (type, id, since: KaijuFlow's log of its Head start starts
    then), for head_starts_after once the next list was asked for."""
    title = step['title']
    out = {'do': step['do'], 'label': title[2], 'id': title[1], 't_start': br.iso(io.now())}
    if step['do'] == 'search':
        try:
            found = io.search_by_name(title)
        except pool.TmdbError as e:  # TMDB down: the search is said not done, the check goes on
            return {**out, 'name': None, 'found': None, 'error': str(e)}, None
        if not found:
            return {**out, 'name': fullcheck.name_of(title), 'found': None}, None
        out.update(name=found['name'], found=found['title'][1], same=found['same'])
        title = found['title']
    since = br.iso(io.now() - datetime.timedelta(seconds=1))
    out.update(io.browse(title[0], title[1]))
    return out, (title[0], title[1], since) if out.get('list_status') == 200 else None


def head_starts_after(io, left, say=print):
    """Each list left by a viewer's step (`left`: [(what it saw, (type, id, since))]), once the next list was asked
    for: whether KaijuFlow stopped its Head start (fullcheck.head_start), written into what the step saw. A Head start
    left running is a finding in the report, never a fail of a play."""
    for seen, (kind, vid, since) in left:
        seen['head_start'] = fullcheck.head_start(io.logs(KF_CONTAINER, since), kind, vid)
        if seen['head_start'] == fullcheck.HEAD_LEFT_RUNNING:
            say(f"{seen['label']}: its Head start began and the next list did not stop it")


def watched_line(watched):
    """A watch (fullcheck.watch) in a few words for the play's log line."""
    if watched.get('freeze'):
        return 'the video ' + quickcheck.freeze_text(watched['freeze'])
    seeks = watched.get('seeks') or []
    skip = (f", {watched['after_skip_s']} s across {len(seeks)} seeks" if watched.get('after_skip_s') and len(seeks) > 1
            else f", {watched['after_skip_s']} s after the skip" if watched.get('after_skip_s') else '')
    rewind = f" (rewind {watched['rewind_seek_s']:.2f} s)" if watched.get('rewind_seek_s') is not None else ''
    slow = (f" in {watched['wall_s']:g} s, {watched['planned_s']} s planned"
            + (' (stopped late)' if watched.get('stopped_late') else '') if fullcheck.slow_watching(watched) else '')
    return f"watched {watched['watched_s']} s{skip}{rewind}{slow}"


def write_check_ending(cfg, io, check, started, logbuf, live=None, names_cache=None, secrets=()):
    """The ending of every check, finished or not: the logs, report.md (quickcheck.render_report), raw.json (the visits
    and each one's outcome), meta.json and the INDEX.md row. A check names no recording, so no run is ever judged
    against it (runs.previous)."""
    run_dir = check['dir']
    finished = io.now()
    check['finished'], check['seconds'] = br.iso(finished), round((finished - started).total_seconds(), 3)
    for c, parts in logbuf.items():
        _write(os.path.join(run_dir, 'logs', c + '.log'), '\n'.join(parts) + '\n')
    dist_lines = check.get('distributor_log') or [
        ln for part in logbuf.get(KF_CONTAINER, ()) for ln in part.splitlines() if '🧭 Distributor:' in ln]
    if dist_lines:
        _write(os.path.join(run_dir, 'logs', livefeed.DISTRIBUTOR_LOG),
               evidence.scrub('\n'.join(dist_lines) + '\n', secrets))

    def names(title):
        if names_cache is not None and title[1] in names_cache:
            return names_cache[title[1]]
        try:
            return io.title_names(title)
        except Exception:  # noqa: BLE001  (TMDB down: judge says the other names could not be read)
            return None
    check['outcomes'] = [quickcheck.judge(v, names=lambda t=v['title']: names(t), indexers=check['indexers'])
                         for v in quickcheck.judged(check)]
    # what the stand-in sent each indexer, for the report's indexer table (#304)
    check['requests'] = quickcheck.requests_of(run_dir)
    save_evidence(io, check, every=check['kind'] == drill.KIND)  # a Drill-down keeps its play's folder however it went
    plays = check.get('plays') or []
    try:  # every search answer and request, and each title's search, for Hollywood (#426): the store is still there
        check['kept'] = searchrecord.keep(check, io, lambda i: br.parse_step_lines(plays[i]['kf_text']) if i < len(plays) else [])
    except Exception as e:  # noqa: BLE001  (the check's report and verdict come first)
        check['kept'], check['kept_error'] = None, br.scrub_text(f'{type(e).__name__}: {e}')
    # each title's queries (#420): from the request log just kept, else the stand-in's log and the store, still open
    searches.add_queries(check['visits'], run_dir, [io.check_answers()])
    try:  # Diagnosis runs by itself on a check with a failure (#283), the live read-only Clues first (#284); its report
        # section says if it could not
        # a proved KaijuFlow cause files its fix ticket, unless the check is a dry run (#288)
        check['diagnosis'] = diagnosis.after_check(run_dir, cfg['runs_root'], usenet=io.usenet,
                                                   # no more searches after a limit, or after the owner stopped the check
                                                   search=None if check['status'] in ('null', 'stopped') else io.indexer_search,
                                                   cases=cfg.get('cases'),
                                                   agent=io.start_diagnosing_agent, alert=io.alert, book=cfg.get('casebook'),
                                                   tracker=None if cfg.get('tickets_dry_run') else io.tracker())
    except Exception as e:  # noqa: BLE001  (the check's report and verdict come first)
        check['diagnosis'] = None
        check['diagnosis_error'] = br.scrub_text(f'{type(e).__name__}: {e}')
    check['verdict'] = quickcheck.verdict(check, check['outcomes'])
    if check['kind'] == drill.KIND and check['verdict'] is not None:
        if check.get('diagnosis_error'):
            check['drill_error'] = 'Diagnosis could not run'
        else:
            try:  # the suspected causes marked proved fixed or reopened (#272)
                check['drill'] = drill.mark(run_dir, check.get('drill_suspects') or [], cfg.get('casebook'))
            except Exception as e:  # noqa: BLE001  (the report and verdict come first)
                check['drill_error'] = br.scrub_text(f'{type(e).__name__}: {e}')
    check['headline'] = quickcheck.headline(check, check['outcomes'])
    all_kf = '\n'.join(p.get('kf_text') or '' for p in plays)
    all_steps = [s for p in plays for s in br.parse_step_lines(p.get('kf_text') or '')]
    check['features'] = livefeed.evaluate_features(check, check['outcomes'], all_steps, all_kf)
    peaks.write(run_dir, peaks.check_peaks(check))  # beside report.md, for the Connection split (#379, #370)
    if check.get('connections') is not None:
        _write(os.path.join(run_dir, livefeed.CONNECTIONS_FILE),
               json.dumps({**check['connections'], 'samples': check.get('connection_samples') or []}, indent=1))
    _write(os.path.join(run_dir, 'raw.json'), json.dumps({'status': check['status'], 'head_start': check.get('head_start', True),
                                                          'visits': check['visits'],
                                                          'outcomes': check['outcomes'], 'viewer': check.get('viewer') or [],
                                                          'replaced': check.get('replaced') or [],
                                                          'scenes': check.get('scenes') or [],
                                                          'features': check['features'],
                                                          'connections': check.get('connections'),
                                                          'distributor_crashes': check.get('distributor_crashes') or [],
                                                          'distributor_settings': check.get('distributor_settings') or []}, indent=1))
    check['size'] = {'answers': searchrecord.folder_bytes(os.path.join(run_dir, searchrecord.ANSWERS)),
                     'folder': searchrecord.folder_bytes(run_dir)}  # before report.md and meta.json (#426)
    _write(os.path.join(run_dir, 'report.md'), quickcheck.render_report(check, check['outcomes']))
    if live is not None:
        for feat in check['features']:
            live.write('feature', id=feat['id'], result=feat['result'], say=feat['say'], show=feat.get('show'))
        live.write('indexers', rows=_indexer_live_rows(check, check['outcomes']))
        live.write('end', verdict=check['verdict'] or 'no verdict', headline=check['headline'], seconds=check['seconds'])
    meta = {k: check.get(k) for k in ('kind', 'name', 'status', 'verdict', 'headline', 'started', 'finished', 'seconds', 'commit',
                                      'head', 'dirty', 'altmount', 'titles', 'indexers', 'null', 'stopped', 'error', 'browse_pause_s',
                                      'head_start', 'start_load', 'machine', 'tvdb', 'size')}
    if check['kind'] == drill.KIND:  # #401: which one named the title (null: an earlier evidence folder did)
        meta['named_by'] = check.get('named_by')
    if check.get('version'):  # #558: the Version the check ran on, its commit and both fingerprints
        meta['version'] = check['version']
    if check.get('everyday_stopped'):  # #560: the everyday KaijuFlow's containers the check stopped (and starts again)
        meta['everyday_stopped'] = check['everyday_stopped']
    if check.get('everyday_beside'):  # #1442: a quick check or a Drill-down ran beside these
        meta['everyday_beside'] = check['everyday_beside']
    _write(os.path.join(run_dir, 'meta.json'), json.dumps(meta, indent=1, sort_keys=True))
    br.append_index_row(os.path.join(cfg['runs_root'], 'INDEX.md'), {
        'date': check['started'], 'name': cfg['name'], 'result': check_result(check), 'changed': [], 'headline': check['headline'],
        'folder': check['folder']})


def save_evidence(io, check, every=False):
    """An evidence folder (evidence.save) for every judged play that failed or regenerated (`every`: every judged play), its
    path in the play's outcome as `evidence`; a play that went fine gets none. A folder that cannot be written is said in `evidence_error` and the
    check's ending goes on."""
    visits, plays = check.get('visits') or [], check.get('plays') or []
    judged = [(i, v) for i, v in enumerate(visits) if not v.get('cut_by_limit')]
    for (i, v), outcome in zip(judged, check.get('outcomes') or []):
        if not (every or evidence.kept_because(outcome)) or i >= len(plays):
            continue
        nxt = visits[i + 1]['t_start'] if i + 1 < len(visits) else br.iso(br.parse_ts(v['t_end']) + datetime.timedelta(seconds=GRACE_S))
        play = {'check': check['folder'], 'kind': check['kind'], 'visit': v, 'outcome': outcome, **plays[i],
                'settings': check.get('settings') or {}, 'until': nxt,
                **{k: check.get(k) for k in ('commit', 'head', 'dirty', 'altmount')}}
        try:
            outcome['evidence'] = evidence.save(check['dir'], i + 1, play, io)
        except Exception as e:  # noqa: BLE001  (the check's report and verdict come first)
            outcome['evidence_error'] = br.scrub_text(f'{type(e).__name__}: {e}')


# --------------------------------------------------------------------------- a check stopped by the owner (#508, spec #501)

# `stop --by-owner` writes checkwatch.OWNER_STOP into the running check's folder before it stops the check, so the status
# board leaves a check the owner stopped on purpose out, and shows any other end without a verdict as didn't finish.


def has_ending(folder):
    """Whether a check folder's progress file ends with its ending line (ended_line)."""
    try:
        with open(os.path.join(folder, PROGRESS), errors='replace') as f:
            return any(read_ended(ln.split('] ', 1)[-1]) for ln in f)
    except OSError:
        return False


def check_folder(runs_root, began):
    """The folder of a check whose command started at `began` (an epoch, or None): the newest in the runs root made
    after it started (5 s leeway) with no ending yet; when either time cannot be read, the newest with no ending. None
    while the check is in its preflight (no folder yet)."""
    try:
        names = sorted((n for n in os.listdir(runs_root) if FOLDER_START.match(n)), reverse=True)
    except OSError:
        return None
    for name in names:
        folder = os.path.join(runs_root, name)
        if not os.path.exists(os.path.join(folder, PROGRESS)):
            continue
        made = folder_start(name)
        if began is not None and made is not None and made.timestamp() < began - 5:
            return None
        return None if has_ending(folder) else folder
    return None


def stop_command(runs_root, proc='/proc', kill=os.kill, now=time.time):
    """`stop --by-owner` (#508): writes "stopped by the owner" into each running check's folder (none while it is in its
    preflight), then stops the check as SIGTERM does (it finishes its record, ending `stopped`). Exit 0, or 1 when no
    check runs or one cannot be stopped."""
    running = [(pid, m) for pid, c in processes(proc) for m in [CHECK_CMD.search(c)] if m]
    if not running:
        print('No check is running: nothing to stop.')
        return 1
    code = 0
    for pid, m in running:
        folder = check_folder(runs_root, started_at(proc, pid))
        if folder:
            with open(os.path.join(folder, OWNER_STOP), 'w') as f:
                at = datetime.datetime.fromtimestamp(now(), datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
                f.write(f'{OWNER_STOP_TEXT} at {at}\n')
        try:
            kill(int(pid), signal.SIGTERM)
        except OSError as e:
            print(f'Could not stop the check of process {pid} ({e.strerror}): stop it with kill {pid}.')
            code = 1
            continue
        where = (f'its folder {os.path.basename(folder)} is marked {OWNER_STOP_TEXT}, so the status board leaves it out'
                 if folder else 'it was in its preflight, so it made no folder')
        print(f'Stopped the {m.group(1)} of process {pid}: it is finishing its record; {where}.')
    return code


# --------------------------------------------------------------------------- the command line


def quick_check_command(cfg, io, run=quick_check_all):
    """`check --quick` (and `drill`, run=drill_all): runs the check and prints its verdict line and folder. Exit 0 pass,
    4 a play failed, 2 the cap rule stopped it, 130 stopped by Ctrl-C or SIGTERM, 1 a setup problem or a failure."""
    with survive_disconnect():
        try:
            with sigterm_stops():
                check = run(cfg, io)
        except PreflightFailed as e:
            for p in e.problems:
                print(p)
            return 1
        finally:
            io.end_turn()
        print(check['headline'])
        print(f"Folder: {check['dir']}")
        return check_exit(check)


def drill_command(cfg, io):
    """`drill`: the Drill-down (#272), with the quick check's exit codes."""
    return quick_check_command(cfg, io, drill_all)


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['check', 'drill', 'preflight', 'usage', 'stop'])
    ap.add_argument('--by-owner', action='store_true', help='stop only, and needed: the owner stops the running check on '
                    'purpose; its folder is marked "stopped by the owner" and the status board leaves it out (#508)')
    ap.add_argument('--for', dest='mode', choices=['check'], default='check',
                    help='preflight only: the setup check for a real-use check (the only one left; run and record are retired)')
    ap.add_argument('--name', help="the check folder's label (default quick-check, or drill-down)")
    ap.add_argument('--runs-root', default=DEFAULT_RUNS_ROOT)
    ap.add_argument('--rebuild-image', action='store_true', help='build kaijuflow:test again from the current commit when the code that goes into the image has changed since it was built')
    ap.add_argument('--provider-limit', type=int, default=testbed.PROVIDER_LIMIT)
    ap.add_argument('--key-file')
    ap.add_argument('--test-dir', default=os.environ.get('TEST_DIR', DEFAULT_TEST_DIR))
    ap.add_argument('--user-id')
    ap.add_argument('--quick', action='store_true', help='check: the quick check, 5 new titles played live (#270)')
    ap.add_argument('--title', dest='drill_title', help='drill only: the IMDb id of the failed title to play again (#272)')
    ap.add_argument('--episode', help='drill only: the episode of a show, written S01E02')
    ap.add_argument('--entry', action='append', default=[],
                    help='drill only: a Casebook entry to mark besides the ones proved on the title before (repeatable)')
    ap.add_argument('--full', action='store_true', help="check: the full check, 12 new titles played live and watched, with a "
                    "viewer's browsing, by the standing go every live check has (#271, #1009, #1180); drill: watch the play as the full check does; "
                    "preflight: the full check's preflight")
    ap.add_argument('--no-head-start', dest='no_head_start', action='store_true',
                    help='check: disable Head start (play.whenToResolve=on-tile-selection) and set Browse '
                    'pause to 0 s for the check, restoring config after (#1009)')
    ap.add_argument('--fix', action='store_true', help='preflight, check --quick and drill: run the safe fixes first (the expected '
                    'settings, the image rebuild, the key file made private, an indexer switched on or off to match the key '
                    'file), then the preflight again (#303); never power, addresses, DNS or the allowance')
    ap.add_argument('--standing-go', action='store_true', help="check --full and preflight --full: the full check runs under a standing go the "
                    'lead passes; it changes nothing since no check waits for an idle machine (#612)')
    ap.add_argument('--casebook', help="check --quick and drill: the Casebook folder Diagnosis reads (default the repo's)")
    ap.add_argument('--cases', default=caselog.CASES,
                    help='check --quick and drill: the Case logs of failures with no proved cause (default %(default)s, #287)')
    ap.add_argument('--tickets-dry-run', action='store_true',
                    help='check --quick and drill: write the fix tickets of proved Codename: Kaiju causes into the check folder, file none (#288)')
    ap.add_argument('--ledger', help='check --quick only: the titles already played (default <runs root>/titles-played.json)')
    ap.add_argument('--version', help="check, drill and preflight: run on this Version's image (#558, ADR 0018), 0.1.0 or "
                    '0.1.0-test.1: its Version file read from its GitHub Release (draft or published), its image downloaded by '
                    "its fingerprint and made the test image, never built here; refused when the test copy's AltMount is not "
                    "the Version's")
    ap.add_argument('--stop-everyday-kaijuflow', dest='stop_everyday', action='store_true',
                    help="check --full and preflight, by the owner's standing go (a quick check and a Drill-down run beside it and take no such flag, #1442): the check stops the everyday Codename: Kaiju "
                    'when it runs, writes so in its folder, and starts it again when the check '
                    "ends, however it ends (#560, ADR 0018); never one of --fix's fixes. The preflight alone stops nothing")
    return ap


def _option(argv, name):
    """The value argv gives the option `name` (`--for run` or `--for=run`), or None."""
    for i, a in enumerate(argv):
        if a == name and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith(name + '='):
            return a.split('=', 1)[1]
    return None


def retired_command(argv):
    """The retired command (ADR 0010, #273) that argv names, as its one line names it, or None for a live command."""
    cmd = argv[0] if argv else None
    if cmd in ('run', 'record', 'smoke'):
        return cmd
    if cmd == 'preflight' and _option(argv, '--for') in ('run', 'record'):
        return f"preflight --for {_option(argv, '--for')}"
    if cmd == 'check' and _option(argv, '--run') is not None:
        return 'check --run'
    return None


def main(argv):
    take_owner_key(os.environ)
    command = retired_command(argv)
    if command:
        return retired.gate('brainrun', command, argv)
    ap = build_parser()
    a = ap.parse_args(argv)
    if a.cmd == 'check' and a.quick == a.full:
        ap.error('--quick or --full is needed, one of them: the quick check (5 titles) or the full check (12 titles, '
                 "watched; the owner's go each time)")
    if a.cmd == 'drill':
        if not a.drill_title:
            ap.error('--title is needed: the IMDb id of the title to drill down on')
        try:
            drill.title_id(a.drill_title, a.episode)
        except ValueError as e:
            ap.error(str(e))
    if a.version is not None:
        a.version = a.version[1:] if a.version.startswith('v') else a.version  # the Version's tag names it too
        if not versionfile.NUMBER.match(a.version):
            ap.error("--version takes a Version's number, 0.1.0 or 0.1.0-test.1 (a Test Version)")
        if a.rebuild_image:
            ap.error('--rebuild-image builds the test image from a commit, and --version downloads a Version\'s image, '
                     'never built here: use one of them')
    if a.stop_everyday and a.cmd in ('usage', 'stop'):
        ap.error(f'{EVERYDAY_FLAG} goes with a full check or the preflight: {a.cmd} never stops the everyday Codename: Kaiju')
    if a.stop_everyday and (a.cmd == 'drill' or a.cmd == 'check' and a.quick):
        ap.error(f'{EVERYDAY_FLAG} is for a full check: a quick check and a Drill-down run beside the everyday Codename: Kaiju and never stop it. '
                 'Leave the flag out')
    if a.cmd == 'stop':
        if not a.by_owner:
            ap.error('stop needs --by-owner: it marks the check stopped by the owner on purpose, and the status board leaves it out')
        return stop_command(a.runs_root)
    td = a.test_dir
    users = (br.read_json(os.path.join(td, 'config/users.json')) or {}).get('users') or [{}]
    cfg = dict(name=a.name or 'quick-check', runs_root=a.runs_root, store=None, listname=None, test_dir=td,
               user_id=a.user_id or ((users[0].get('manifests') or [{}])[0].get('id') or users[0].get('id', '')),
               browse_pause=BROWSE_PAUSE_S, rebuild_image=a.rebuild_image, limit=a.provider_limit,
               key_file=a.key_file, standin_port=testbed.STANDIN_PORT, cases=a.cases, tickets_dry_run=a.tickets_dry_run,
               casebook=a.casebook, ledger=a.ledger or os.path.join(a.runs_root, 'titles-played.json'), fix=a.fix,
               standing_go=a.standing_go, full_check=a.cmd in ('preflight', 'check') and a.full, version=a.version,
               stop_everyday=a.stop_everyday, beside_everyday=(a.cmd == 'drill' or not a.full) and not a.stop_everyday,
               no_head_start=a.no_head_start)
    if a.cmd == 'usage':
        print('\n'.join(allowance.usage_lines(cfg)))
        return 0
    cfg['indexers'] = read_key_file(_key_path(cfg))[1]
    if a.cmd == 'preflight':
        return preflight_command(cfg, RealIO(cfg))
    if a.cmd == 'drill':  # one title, not drawn: the preflight's allowance is one title's (#272)
        cfg.update(name=a.name or checkkinds.DRILL, drill_title=a.drill_title, drill_episode=a.episode, drill_entries=a.entry,
                   check_titles=1, drill_full=a.full)
        return drill_command(cfg, RealIO(cfg))
    if a.full:  # every live check has a standing go (rules.md, "When to check, and who says go")
        default_name = 'full-check-no-head-start' if a.no_head_start else 'full-check'
        cfg.update(name=a.name or default_name, check_titles=fullcheck.ALLOWANCE_TITLES)
        return quick_check_command(cfg, RealIO(cfg), full_check_all)
    return quick_check_command(cfg, RealIO(cfg))


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
