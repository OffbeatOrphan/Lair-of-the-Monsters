"""What a check writes as it goes for its live page (#1006; tools/brain/livepage/CONTRACT.md): `live.jsonl` in its folder.

- Live: writes the events, one JSON object a line, each flushed at once.
- Hunt: turns Codename: Kaiju's step lines into the copies Pulse Hunt tries and how far each is, and the Distributor's own
  lines into its state. Only what a line says is written: a step is `now` once the one before it ended well.
- Connections: counts, every second, the connections to the provider from outside the app, in both containers' own
  network tables, so one AltMount opened past the Distributor counts too.
"""
import datetime
import json
import os
import re
import subprocess
import threading
import time

LIVE_FILE = 'live.jsonl'
CONNECTIONS_FILE = 'connections.json'
DISTRIBUTOR_LOG = 'distributor.log'
PROVIDER_PORTS = (119, 563)  # Usenet's own; never 443, where the app asks TMDB and TVDB
ESTABLISHED = '01'  # /proc/net/tcp's state of an open connection
SEND_THRESHOLD = 300  # distributor/internal/settings/settings.go: SendThreshold
GATE_THRESHOLD = 750  # distributor/internal/settings/settings.go: GateThreshold
# All 13 Distributor tuning settings (src/config/distributorSettings.ts; tied by test_livefeed.py).
DISTRIBUTOR_SETTINGS = (
    ('kaiju_share_pct', 'Kaiju connection share (%)', 60),
    ('altmount_share_pct', 'AltMount connection share (%)', 40),
    ('piece_inflight', 'Body requests per connection', 4),
    ('stat_inflight', 'Stat requests per connection', 10),
    ('send_threshold', 'Send threshold (pieces)', SEND_THRESHOLD),
    ('gate_threshold', 'Gate threshold (pieces)', GATE_THRESHOLD),
    ('slow_copy_sec', 'Slow copy timeout (seconds)', 4.5),
    ('gate_wait_sec', 'Gate wait timeout (seconds)', 2),
    ('retry_late_sec', 'Late check retry (seconds)', 0.5),
    ('silent_provider_sec', 'Silent provider timeout (seconds)', 2),
    ('quiet_zone_ms', 'Quiet zone (ms)', 120),
    ('check_ahead', 'Check ahead while playing', True),
    ('big_hole_pieces', 'Big hole threshold (pieces)', 5),
)


def distributor_settings_rows(kf_settings):
    """The 13 effective Distributor tuning settings from Kaiju's flattened settings dict (`check['settings']['kaijuflow']`),
    merged onto the app's defaults: [{'key', 'label', 'value', 'default'}]."""
    kf = kf_settings or {}
    rows = []
    for key, label, default in DISTRIBUTOR_SETTINGS:
        val = kf.get(f'distributor.settings.{key}')
        rows.append({'key': key, 'label': label, 'value': default if val is None else val, 'default': default})
    return rows


STEP_LINE = re.compile(r'\[KAIJU-STEP\] (\{.*\})\s*$')
DISTRIBUTOR_LINE = re.compile(r'🧭 Distributor: (ready|exited with code \S+|stopped by \S+|failed to start.*|not ready in .*)\s*$')
COPY_STEPS = ('nzb', 'health', 'gate_send', 'altmount', 'gate_open', 'playing')
TS_PREFIX = re.compile(r'^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)\s')

# 0.4.0 features shown on the live page and in report.md (release/notes/0.4.0.md, #1006).
FEATURES_040 = [
    {'id': 'distributor', 'name': 'Yamata Reactor',
     'what': 'AltMount and Kaiju both reach the Usenet provider through one local Go program.'},
    {'id': 'connection_plan', 'name': 'Never over the plan',
     'what': 'Provider connections counted from outside Kaiju never exceed the plan.'},
    {'id': 'gate_send', 'name': 'Two-stage gate (send at 300)',
     'what': 'Checks 300 spread pieces before sending a cleaned NZB to AltMount.'},
    {'id': 'gate_open', 'name': 'Two-stage gate (open at 750)',
     'what': 'Checks up to 750 spread pieces and holds first pieces before playing.'},
    {'id': 'check_ahead', 'name': 'Check-ahead while watching',
     'what': 'Scans unchecked pieces on spare connections while a film plays and marks big holes dead after.'},
    {'id': 'priority_share', 'name': 'Playing films come first',
     'what': 'A long playing film stays smooth while browsing and while other films open beside it.'},
    {'id': 'distributor_recovery', 'name': 'Yamata Reactor recovery',
     'what': 'When the Yamata Reactor stops mid-film, Kaiju starts it again and playback resumes within 30 s.'},
    {'id': 'faster_lists', 'name': 'Faster lists',
     'what': 'A list goes out as soon as one search finds a confirmed match, without waiting for slower indexers.'},
    {'id': 'old_list', 'name': 'Playing from an older list',
     'what': 'Pressing play on a list Kaiju no longer remembers searches again automatically and plays.'},
]


def evaluate_features(check, outcomes, steps=(), kf_text=''):
    """Per-0.4.0-feature verdict (`worked`, `failed`, or `never came up`) for `live.jsonl`, `raw.json` and `report.md` (#1006)."""
    scenes = {s['id']: s for s in check.get('scenes') or []}
    all_steps = list(steps) + [s for v in check.get('visits') or [] for s in v.get('steps') or []]
    crashes = check.get('distributor_crashes') or []
    conns = check.get('connections')
    gate_sends = [s for s in all_steps if s.get('step') == 'gate_send']
    gate_opens = [s for s in all_steps if s.get('step') == 'gate_open']
    early_lists = [s for s in all_steps if s.get('step') == 'list' and s.get('not_waited_for')]
    results = {}

    # 1. distributor
    if crashes:
        results['distributor'] = ('failed', f"Stopped on its own {len(crashes)} time(s): {crashes[0]['said']}", None)
    elif check.get('status') == 'ok' and outcomes:
        results['distributor'] = ('worked', 'AltMount and Kaiju reached Usenet through the Distributor with no unplanned stops.', None)
    else:
        results['distributor'] = ('never came up', 'Check did not complete any plays.', None)

    # 2. connection_plan
    if conns and conns.get('over'):
        worst = max(conns['over'], key=lambda o: o.get('by') or 0)
        results['connection_plan'] = ('failed', f"Peak {worst['total']} of {conns['plan']} (+{worst['by']}).", None)
    elif conns and conns.get('reads', 0) > 0:
        results['connection_plan'] = ('worked', f"Peak {conns['peak']} of {conns['plan']} across {conns['reads']} reads.", None)
    else:
        results['connection_plan'] = ('never came up', 'No external connection readings were recorded.', None)

    # 3. gate_send
    if gate_sends:
        ok_n = sum(1 for s in gate_sends if s.get('ok') is not False)
        no_n = len(gate_sends) - ok_n
        if ok_n:
            results['gate_send'] = ('worked', f'{ok_n} copy/copies passed send gate' + (f', {no_n} rejected.' if no_n else '.'), None)
        else:
            results['gate_send'] = ('worked', f'Rejected {no_n} copy/copies before AltMount.', None)
    else:
        results['gate_send'] = ('never came up', 'No gate_send step line appeared in this check.', None)

    # 4. gate_open
    if gate_opens:
        ok_n = sum(1 for s in gate_opens if s.get('ok') is not False)
        no_n = len(gate_opens) - ok_n
        if ok_n:
            results['gate_open'] = ('worked', f'{ok_n} copy/copies opened the gate' + (f', {no_n} stopped.' if no_n else '.'), None)
        else:
            results['gate_open'] = ('failed', f'All {no_n} gate_open checks failed.', None)
    else:
        results['gate_open'] = ('never came up', 'No gate_open step line appeared in this check.', None)

    # 5. check_ahead
    if 'big_hole' in kf_text or 'big hole' in kf_text.lower():
        results['check_ahead'] = ('worked', 'Check-ahead caught a big hole while watching.', None)
    else:
        results['check_ahead'] = ('never came up', 'Enabled, but no big hole occurred in this check.', None)

    # 6. priority_share
    s1 = scenes.get('long_film')
    if s1:
        say = s1.get('summary') or s1.get('why') or ''
        warns = s1.get('lag_warnings') or []
        if warns and 'Warning:' not in say:
            note = f"Warning: {'; '.join(warns)}"
            say = f"{say} · {note}" if say else note
        results['priority_share'] = ('worked' if s1['ok'] else 'failed', say, None)
    else:
        results['priority_share'] = ('never came up', 'Only exercised by a full check (10-minute stress & lag scene).', None)

    # 7. distributor_recovery
    s2 = scenes.get('distributor_stopped')
    if s2:
        results['distributor_recovery'] = ('worked' if s2['ok'] else 'failed', s2.get('summary') or s2.get('why') or '', None)
    else:
        results['distributor_recovery'] = ('never came up', 'Only exercised by a full check (Yamata Reactor stopped scene).', None)

    # 8. faster_lists
    if early_lists:
        results['faster_lists'] = ('worked', f'Sent {len(early_lists)} list(s) without waiting for slower indexers.', None)
    else:
        results['faster_lists'] = ('never came up', 'Every indexer answered before the list went out.', None)

    # 9. old_list
    s3 = scenes.get('old_list')
    if s3:
        results['old_list'] = ('worked' if s3['ok'] else 'failed', s3.get('summary') or s3.get('why') or '', None)
    else:
        results['old_list'] = ('never came up', 'Only exercised by a full check (old list pressed scene).', None)

    return [{**f, 'result': results[f['id']][0], 'say': results[f['id']][1], 'show': results[f['id']][2]} for f in FEATURES_040]


class Live:
    """Writes a check's events. One that cannot be written never stops the check."""

    def __init__(self, folder, now):
        self.path, self._now, self._n, self._lock = os.path.join(folder, LIVE_FILE), now, 0, threading.Lock()

    def write(self, type_, **fields):
        with self._lock:
            self._n += 1
            t = self._now().strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'
            line = json.dumps({'n': self._n, 't': t, 'type': type_, **fields}, ensure_ascii=False)
            try:
                with open(self.path, 'a', encoding='utf-8') as f:
                    f.write(line + '\n')
            except OSError:
                pass
            return t


class Hunt:
    """Codename: Kaiju's log, line by line, as `copy` and `distributor` events. `show_of(ref)` gives the show a title's
    Stremio id belongs to, or None (a title only browsed: its copies are not shown)."""

    def __init__(self, live, show_of, showing=lambda: [], hunting=lambda: None):
        self.live, self.show_of, self.showing, self.hunting = live, show_of, showing, hunting
        self._lock = threading.Lock()
        self.copies = {}  # (show, source, release) -> {'copy', 'rank', 'done': {step: state}}
        self.tried = {}  # show -> how many copies
        self.by_release = {}  # (source, release) -> the show that tried it last: a `played` line names no title
        self.stopping = False  # the check itself stops the Distributor now
        self._stopped_at = None  # monotonic timestamp when check stopped Distributor (for recovery ms)
        self._planned_start = None  # UTC datetime when current planned stop began
        self._planned_windows = []  # [(start_dt, end_dt)] with grace window for async log delivery
        self.crashes = []  # [{'t', 'said', 'showing'}]
        self.distributor_lines = []  # every Distributor log line seen

    def mark_stopping(self, on=True, clock=time.monotonic, now=None):
        self._now_fn = now or getattr(self, '_now_fn', lambda: datetime.datetime.now(datetime.timezone.utc))
        utc_now = self._now_fn()
        with self._lock:
            if on:
                self.stopping = True
                self._stopped_at = clock()
                self._planned_start = utc_now - datetime.timedelta(seconds=2)
            else:
                if self._planned_start is not None:
                    self._planned_windows.append((self._planned_start, utc_now + datetime.timedelta(seconds=5)))
                    self._planned_start = None
                self.stopping = False
                self._stopped_at = None

    def _line_ts(self, line):
        m = TS_PREFIX.match(line)
        if not m:
            return None
        try:
            return datetime.datetime.fromisoformat(m.group(1).replace('Z', '+00:00'))
        except ValueError:
            return None

    def _in_planned_window(self, line):
        if self.stopping:
            return True
        ts = self._line_ts(line)
        if ts is None or not self._planned_windows:
            return False
        return any(lo <= ts <= hi for lo, hi in self._planned_windows)

    def feed(self, line):
        with self._lock:
            if '🧭 Distributor:' in line:
                self.distributor_lines.append(line.rstrip('\n'))
            m = DISTRIBUTOR_LINE.search(line)
            if m:
                return self._distributor(m.group(1), line)
            m = STEP_LINE.search(line)
            if not m:
                return None
            try:
                step = json.loads(m.group(1))
            except ValueError:
                return None
            return self._step(step) if isinstance(step, dict) else None

    def _distributor(self, said, line=''):
        if said == 'ready':
            ms = round((time.monotonic() - self._stopped_at) * 1000) if self._stopped_at is not None else None
            self._stopped_at = None
            state = 'back' if self._in_planned_window(line) or self.crashes else 'running'
            if self._planned_start is not None:
                end_ts = self._line_ts(line) or getattr(self, '_now_fn', lambda: datetime.datetime.now(datetime.timezone.utc))()
                self._planned_windows.append((self._planned_start, end_ts + datetime.timedelta(seconds=5)))
                self._planned_start = None
            self.stopping = False
            return self.live.write('distributor', state=state, **({'ms': ms} if ms is not None else {}))
        if self._in_planned_window(line):
            return self.live.write('distributor', state='stopped by the check')
        now_showing = list(self.showing())
        t = self.live.write('distributor', state='crashed', say=said)
        self.crashes.append({'t': t, 'said': said, 'showing': now_showing})
        self.live.write('fail', show=None, say=f"the Yamata Reactor stopped on its own ({said}) during "
                        f"{', '.join(now_showing) or 'no video'}")
        return t

    def _copy(self, step):
        release, source = step.get('title'), step.get('source')
        if not release:
            return None
        if step.get('ref'):
            show = self.show_of(step['ref'])
        else:
            show = self.by_release.get((source, release))
            if show is None:
                show = self.hunting()
        if show is None:
            return None
        self.by_release[(source, release)] = show
        key = (show, source, release)
        if key not in self.copies:
            self.tried[show] = self.tried.get(show, 0) + 1
            self.copies[key] = {'show': show, 'copy': f'{show}-{self.tried[show]}', 'rank': self.tried[show],
                                'name': release, 'indexer': source, 'done': {}}
        return self.copies[key]

    def _say(self, copy, step, state, **more):
        if copy['done'].get(step) in ('ok', 'no') and state == 'now':
            return
        if (step == 'gate_open' and state == 'no'
                and (copy['done'].get('gate_open') == 'ok' or copy['done'].get('playing') == 'ok')
                and more.get('why') in ('stopped', 'let_go', None)):
            return
        copy['done'][step] = state
        self.live.write('copy', **{k: copy[k] for k in ('show', 'copy', 'rank', 'name', 'indexer')}, step=step, state=state,
                        **{k: v for k, v in more.items() if v is not None})

    def _step(self, step):
        what, ok, ms = step.get('step'), step.get('ok') is not False, step.get('ms')
        if what not in ('play_check', 'nzb_fetch', 'unscramble', 'gate_send', 'gate_open', 'import_wait', 'played', 'play_failed'):
            return
        copy = self._copy(step)
        if copy is None:
            return
        done = copy['done']
        if what == 'nzb_fetch':
            self._say(copy, 'nzb', 'ok' if ok else 'no', ms=ms, why=None if ok else 'its NZB did not come')
        elif what == 'play_check':
            if 'nzb' not in done:  # it was checked, so its NZB was there
                self._say(copy, 'nzb', 'ok')
            self._say(copy, 'health', 'ok' if ok else 'no', ms=ms, why=None if ok else step.get('reason') or step.get('status'))
            if ok:
                if 'gate_send' not in done:
                    self._say(copy, 'gate_send', 'now')
                elif done.get('gate_send') == 'ok' and 'altmount' not in done:
                    self._say(copy, 'altmount', 'now')
        elif what == 'unscramble' and not ok:
            self._say(copy, 'altmount', 'no', ms=ms, why=step.get('why') or step.get('result'))
        elif what == 'gate_send':
            self._say(copy, 'gate_send', 'ok' if ok else 'no', ms=ms, yes=step.get('yes'), why=step.get('reason') or (None if ok else step.get('ended')))
            if ok and done.get('health') != 'no':
                if done.get('health') == 'ok' and 'altmount' not in done:
                    self._say(copy, 'altmount', 'now')
                self._say(copy, 'gate_open', 'now')
        elif what == 'gate_open':
            self._say(copy, 'gate_open', 'ok' if ok else 'no', ms=ms, yes=step.get('yes'), why=step.get('reason') or (None if ok else step.get('ended')))
        elif what == 'import_wait':
            self._say(copy, 'altmount', 'ok' if ok else 'no', ms=ms, why=None if ok else step.get('reason') or 'its prepare was refused')
        elif what == 'played':
            self._say(copy, 'playing', 'ok')
        elif what == 'play_failed':
            self._say(copy, 'playing', 'no', why=step.get('reason'))


def provider_connections(tables):
    """How many open connections to a provider the network tables (the text of /proc/net/tcp and tcp6) hold. Each counts
    once, by its two ends: the kernel hands a table out in pieces, and while others open it can list one twice (#1089)."""
    found = set()
    for text in tables:
        for line in text.splitlines()[1:]:
            parts = line.split()
            if len(parts) > 3 and parts[3] == ESTABLISHED and int(parts[2].rsplit(':', 1)[1], 16) in PROVIDER_PORTS:
                found.add((parts[1], parts[2]))
    return len(found)


class Connections:
    """Counts every second in a thread: `count()` gives {container: how many} or None when it cannot be read, `open_()` the
    Distributor's own count or None, `showing()` the titles playing. Over `plan` is kept in `over`, with when and which."""

    def __init__(self, live, count, plan, showing=lambda: [], open_=lambda: None, every=1.0):
        self.live, self.count, self.plan, self.showing, self.open_, self.every = live, count, plan, showing, open_, every
        self.samples, self.over, self.unread, self.peak = [], [], 0, 0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def sample(self):
        try:
            seen = self.count()
        except Exception:  # noqa: BLE001  (a container starting or stopping: counted unread, said in the report)
            seen = None
        if seen is None:
            with self._lock:
                self.unread += 1
            return
        total = sum(seen.values())
        t = self.live.write('connections', total=total, open=self.open_())
        with self._lock:
            self.peak = max(self.peak, total)
            self.samples.append({'t': t, 'total': total, **seen})
            if total > self.plan:
                showing = list(self.showing())
                self.over.append({'t': t, 'total': total, 'by': total - self.plan, 'showing': showing})
                self.live.write('fail', show=None, say=f'{total} connections to the provider, {total - self.plan} over the plan of '
                                f"{self.plan}, during {', '.join(showing) or 'no video'}")

    def _run(self):
        while not self._stop.wait(self.every):
            self.sample()

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        self._thread.join(self.every + 5)
        with self._lock:
            return {'plan': self.plan, 'peak': self.peak, 'reads': len(self.samples), 'unread': self.unread, 'over': list(self.over)}


def _default_pid(container):
    r = subprocess.run(['docker', 'inspect', '-f', '{{.State.Pid}}', container], capture_output=True, text=True, timeout=5)
    if r.returncode != 0:
        return None
    try:
        pid = int(r.stdout.strip())
    except ValueError:
        return None
    return pid if pid > 0 else None


def _default_read(path):
    with open(path, encoding='utf-8', errors='replace') as f:
        return f.read()


def _default_exec_cat(container, path):
    if path == '/proc/net/tcp+tcp6':
        r = subprocess.run(['docker', 'exec', container, 'sh', '-c', 'cat /proc/net/tcp /proc/net/tcp6 2>/dev/null'],
                           capture_output=True, text=True, timeout=5)
        return r.stdout if r.returncode == 0 else None
    r = subprocess.run(['docker', 'exec', container, 'cat', path], capture_output=True, text=True, timeout=5)
    return r.stdout if r.returncode == 0 else None


class ContainerConnections:
    """Reads open provider connections for each container ({key: container_name}) from `/proc/<pid>/net/tcp` and `tcp6`,
    falling back per container to `docker exec` when `/proc` cannot be read. Returns {key: count} or None if a container
    is unavailable."""

    def __init__(self, containers, inspect_pid=_default_pid, read_file=_default_read, exec_cat=_default_exec_cat):
        self.containers = dict(containers)
        self._pid_fn, self._read_fn, self._exec_fn = inspect_pid, read_file, exec_cat
        self._pids = {}
        self._use_exec = set()

    def _tables_from_proc(self, key, container):
        pid = self._pids.get(key)
        if not pid:
            pid = self._pids[key] = self._pid_fn(container)
        if not pid:
            return None, False
        try:
            tcp = self._read_fn(f'/proc/{pid}/net/tcp')
        except FileNotFoundError:
            pid = self._pids[key] = self._pid_fn(container)
            if not pid:
                return None, False
            try:
                tcp = self._read_fn(f'/proc/{pid}/net/tcp')
            except PermissionError:
                return None, True
            except OSError:
                return None, False
        except PermissionError:
            return None, True
        except OSError:
            return None, False
        try:
            tcp6 = self._read_fn(f'/proc/{pid}/net/tcp6')
        except OSError:
            tcp6 = ''
        return [tcp, tcp6], False

    def _tables_from_exec(self, container):
        both = self._exec_fn(container, '/proc/net/tcp+tcp6')
        if both is not None:
            return [both]
        tcp = self._exec_fn(container, '/proc/net/tcp')
        if tcp is None:
            return None
        tcp6 = self._exec_fn(container, '/proc/net/tcp6') or ''
        return [tcp, tcp6]

    def __call__(self):
        out = {}
        for key, container in self.containers.items():
            tables = None
            if key not in self._use_exec:
                tables, need_exec = self._tables_from_proc(key, container)
                if need_exec:
                    self._use_exec.add(key)
            if key in self._use_exec:
                tables = self._tables_from_exec(container)
            if tables is None:
                return None
            out[key] = provider_connections(tables)
        return out


CGROUP_ROOT = '/sys/fs/cgroup'
KB_PER_MB = 1024.0
BYTES_PER_MB = 1024.0 * 1024.0
USEC_PER_S = 1_000_000.0
NSEC_PER_S = 1_000_000_000.0
_VM_RSS_RE = re.compile(r'^VmRSS:\s*(\d+)\s*kB\b', re.MULTILINE | re.IGNORECASE)
_USAGE_USEC_RE = re.compile(r'^usage_usec\s+(\d+)\b', re.MULTILINE)
_INACTIVE_FILE_RE = re.compile(r'^(?:total_)?inactive_file\s+(\d+)\b', re.MULTILINE)
_EXEC_RESOURCES_SH = (
    'for p in /proc/[0-9]*; do '
    '[ -r "$p/status" ] && grep "^VmRSS:" "$p/status"; '
    '[ -r "$p/stat" ] && echo "STAT $(cat "$p/stat")"; '
    'done; '
    '[ -r /sys/fs/cgroup/cpu.stat ] && echo "CGV2 $(grep "^usage_usec " /sys/fs/cgroup/cpu.stat)"; '
    '[ -r /sys/fs/cgroup/cpuacct/cpuacct.usage ] && echo "CGV1 $(cat /sys/fs/cgroup/cpuacct/cpuacct.usage)"; '
    'true'
)


def _default_clk_tck():
    try:
        hz = os.sysconf('SC_CLK_TCK')
        return hz if hz and hz > 0 else 100
    except (AttributeError, OSError, ValueError):
        return 100


def kb_to_mb(kb):
    """Converts KiB (as reported by Linux `/proc/<pid>/status` `VmRSS`) to MiB."""
    return max(0.0, float(kb)) / KB_PER_MB


def bytes_to_mb(num_bytes):
    """Converts bytes (as reported by Linux cgroup memory files) to MiB."""
    return max(0.0, float(num_bytes)) / BYTES_PER_MB


def ticks_to_seconds(ticks, hz=100):
    """Converts Linux `/proc/<pid>/stat` CPU clock ticks to seconds."""
    if hz <= 0:
        raise ValueError(f'clk_tck must be positive, got {hz}')
    return max(0.0, float(ticks)) / float(hz)


def usec_to_seconds(usec):
    """Converts cgroup v2 `cpu.stat` `usage_usec` microseconds to seconds."""
    return max(0.0, float(usec)) / USEC_PER_S


def nsec_to_seconds(nsec):
    """Converts cgroup v1 `cpuacct.usage` nanoseconds to seconds."""
    return max(0.0, float(nsec)) / NSEC_PER_S


def parse_vm_rss_kb(status_text):
    """Reads `VmRSS` in kB from `/proc/<pid>/status` text, or None when absent."""
    if not status_text:
        return None
    m = _VM_RSS_RE.search(status_text)
    return int(m.group(1)) if m else None


def parse_proc_stat_ticks(stat_text):
    """Reads cumulative CPU ticks (`utime + stime + cutime + cstime`) from `/proc/<pid>/stat`, or None."""
    if not stat_text:
        return None
    end = stat_text.rfind(')')
    if end < 0:
        return None
    fields = stat_text[end + 1:].split()
    if len(fields) < 15:
        return None
    try:
        vals = [int(fields[i]) for i in (11, 12, 13, 14)]
    except ValueError:
        return None
    return sum(max(0, v) for v in vals)


def parse_cgroup_paths(cgroup_text):
    """Parses `/proc/<pid>/cgroup` into cgroup v2 (`v2`) and v1 (`memory`, `cpuacct`) relative paths."""
    paths = {}
    if not cgroup_text:
        return paths
    for line in cgroup_text.splitlines():
        parts = line.split(':', 2)
        if len(parts) != 3:
            continue
        hier, ctrls, rel = parts[0].strip(), parts[1].strip(), parts[2].strip().lstrip('/')
        if hier == '0' and not ctrls:
            paths['v2'] = rel
        elif ctrls:
            for ctrl in ctrls.split(','):
                if ctrl in ('memory', 'cpuacct'):
                    paths[ctrl] = (ctrls, rel)
    return paths


def parse_cgroup_cpu_s(text, v1=False):
    """Parses cumulative container CPU seconds from cgroup v2 `cpu.stat` or v1 `cpuacct.usage`."""
    if not text:
        return None
    if v1:
        try:
            return nsec_to_seconds(int(text.strip()))
        except ValueError:
            return None
    m = _USAGE_USEC_RE.search(text)
    return usec_to_seconds(int(m.group(1))) if m else None


def parse_cgroup_memory_mb(current_text, stat_text=''):
    """Parses container RAM in MiB from cgroup `memory.current` minus `inactive_file` (when present)."""
    if not current_text:
        return None
    try:
        current = int(current_text.strip())
    except ValueError:
        return None
    m = _INACTIVE_FILE_RE.search(stat_text or '')
    inactive = int(m.group(1)) if m else 0
    return bytes_to_mb(max(0, current - inactive))


def _default_exec_resources(container):
    try:
        r = subprocess.run(['docker', 'exec', container, 'sh', '-c', _EXEC_RESOURCES_SH],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def parse_exec_resources(text, clk_tck=100):
    """Parses the stdout of `_default_exec_resources` into `{'rss_mb', 'cpu_s'}`, or None."""
    if not text:
        return None
    rss_vals = [int(m.group(1)) for m in _VM_RSS_RE.finditer(text)]
    if not rss_vals:
        return None
    cpu_s = None
    stat_ticks = []
    for line in text.splitlines():
        if line.startswith('CGV2 '):
            got = parse_cgroup_cpu_s(line[5:], v1=False)
            if got is not None:
                cpu_s = got
        elif line.startswith('CGV1 ') and cpu_s is None:
            got = parse_cgroup_cpu_s(line[5:], v1=True)
            if got is not None:
                cpu_s = got
        elif line.startswith('STAT '):
            ticks = parse_proc_stat_ticks(line[5:])
            if ticks is not None:
                stat_ticks.append(ticks)
    if cpu_s is None:
        if not stat_ticks:
            return None
        cpu_s = ticks_to_seconds(sum(stat_ticks), clk_tck)
    return {'rss_mb': kb_to_mb(sum(rss_vals)), 'cpu_s': cpu_s}


class ContainerResources:
    """Reads RAM (`rss_mb`, float MiB) and cumulative CPU seconds (`cpu_s`, float s) for each running container
    ({label: container_name}) from host `/proc` and cgroups, falling back per container to `docker exec` on
    PermissionError. Stopped or absent containers are omitted without raising (#1300)."""

    def __init__(self, containers, inspect_pid=_default_pid, read_file=_default_read,
                 exec_read=_default_exec_resources, cgroup_root=CGROUP_ROOT, clk_tck=None):
        self.containers = dict(containers)
        self._pid_fn, self._read_fn, self._exec_fn = inspect_pid, read_file, exec_read
        self._cgroup_root = cgroup_root.rstrip('/')
        self._clk_tck = _default_clk_tck() if clk_tck is None else clk_tck
        self._pids = {}
        self._use_exec = set()
        self._lock = threading.Lock()

    def _try_read(self, path):
        try:
            return self._read_fn(path)
        except (OSError, KeyError):
            return None

    def _cg_path(self, *parts):
        cleaned = [p.strip('/') for p in parts if p and p.strip('/')]
        return self._cgroup_root + ('/' + '/'.join(cleaned) if cleaned else '')

    def _container_pids(self, main_pid, cg_paths):
        procs_text = None
        if 'v2' in cg_paths:
            procs_text = self._try_read(self._cg_path(cg_paths['v2'], 'cgroup.procs'))
        if procs_text is None and 'memory' in cg_paths:
            ctrls, rel = cg_paths['memory']
            for mount in (ctrls, 'memory'):
                procs_text = self._try_read(self._cg_path(mount, rel, 'cgroup.procs'))
                if procs_text is not None:
                    break
        pids = []
        if procs_text:
            for tok in procs_text.split():
                try:
                    p = int(tok)
                except ValueError:
                    continue
                if p > 0 and p not in pids:
                    pids.append(p)
        if main_pid not in pids:
            pids.insert(0, main_pid)
        return pids

    def _cgroup_cpu(self, cg_paths):
        if 'v2' in cg_paths:
            cpu_stat = self._try_read(self._cg_path(cg_paths['v2'], 'cpu.stat'))
            got = parse_cgroup_cpu_s(cpu_stat, v1=False)
            if got is not None:
                return got
        if 'cpuacct' in cg_paths:
            ctrls, rel = cg_paths['cpuacct']
            for mount in (ctrls, 'cpuacct'):
                usage = self._try_read(self._cg_path(mount, rel, 'cpuacct.usage'))
                got = parse_cgroup_cpu_s(usage, v1=True)
                if got is not None:
                    return got
        return None

    def _cgroup_memory(self, cg_paths):
        if 'v2' in cg_paths:
            cur = self._try_read(self._cg_path(cg_paths['v2'], 'memory.current'))
            stat = self._try_read(self._cg_path(cg_paths['v2'], 'memory.stat')) or ''
            got = parse_cgroup_memory_mb(cur, stat)
            if got is not None:
                return got
        if 'memory' in cg_paths:
            ctrls, rel = cg_paths['memory']
            for mount in (ctrls, 'memory'):
                cur = self._try_read(self._cg_path(mount, rel, 'memory.usage_in_bytes'))
                stat = self._try_read(self._cg_path(mount, rel, 'memory.stat')) or ''
                got = parse_cgroup_memory_mb(cur, stat)
                if got is not None:
                    return got
        return None

    def _inspect_safe(self, container):
        try:
            pid = self._pid_fn(container)
        except (OSError, subprocess.SubprocessError):
            return None
        return pid if isinstance(pid, int) and pid > 0 else None

    def _read_from_proc(self, key, container):
        with self._lock:
            pid = self._pids.get(key)
        if not pid:
            pid = self._inspect_safe(container)
            with self._lock:
                if pid:
                    self._pids[key] = pid
                else:
                    self._pids.pop(key, None)
        if not pid:
            return None, False
        try:
            main_status = self._read_fn(f'/proc/{pid}/status')
        except PermissionError:
            return None, True
        except (FileNotFoundError, KeyError):
            pid = self._inspect_safe(container)
            with self._lock:
                if pid:
                    self._pids[key] = pid
                else:
                    self._pids.pop(key, None)
            if not pid:
                return None, False
            try:
                main_status = self._read_fn(f'/proc/{pid}/status')
            except PermissionError:
                return None, True
            except (OSError, KeyError):
                with self._lock:
                    self._pids.pop(key, None)
                return None, False
        except OSError:
            return None, False

        cg_paths = parse_cgroup_paths(self._try_read(f'/proc/{pid}/cgroup'))
        pids = self._container_pids(pid, cg_paths)

        rss_kb_list = []
        main_rss = parse_vm_rss_kb(main_status)
        if main_rss is not None:
            rss_kb_list.append(main_rss)
        for p in pids:
            if p == pid:
                continue
            kb = parse_vm_rss_kb(self._try_read(f'/proc/{p}/status'))
            if kb is not None:
                rss_kb_list.append(kb)
        if rss_kb_list:
            rss_mb = kb_to_mb(sum(rss_kb_list))
        else:
            rss_mb = self._cgroup_memory(cg_paths)
            if rss_mb is None:
                return None, False

        cpu_s = self._cgroup_cpu(cg_paths)
        if cpu_s is None:
            try:
                main_stat = self._read_fn(f'/proc/{pid}/stat')
            except PermissionError:
                return None, True
            except (OSError, KeyError):
                return None, False
            ticks_list = []
            main_ticks = parse_proc_stat_ticks(main_stat)
            if main_ticks is not None:
                ticks_list.append(main_ticks)
            for p in pids:
                if p == pid:
                    continue
                t = parse_proc_stat_ticks(self._try_read(f'/proc/{p}/stat'))
                if t is not None:
                    ticks_list.append(t)
            if not ticks_list:
                return None, False
            cpu_s = ticks_to_seconds(sum(ticks_list), self._clk_tck)

        return {'rss_mb': rss_mb, 'cpu_s': cpu_s}, False

    def _read_from_exec(self, container):
        try:
            out = self._exec_fn(container)
        except (OSError, subprocess.SubprocessError):
            return None
        return parse_exec_resources(out, self._clk_tck)

    def read(self):
        out = {}
        for key, container in self.containers.items():
            res = None
            with self._lock:
                use_exec = key in self._use_exec
            if not use_exec:
                res, need_exec = self._read_from_proc(key, container)
                if need_exec:
                    with self._lock:
                        self._use_exec.add(key)
                    use_exec = True
            if use_exec:
                res = self._read_from_exec(container)
            if res is not None:
                out[key] = res
        return out

    __call__ = read


class LogFollower:
    """Follows `docker logs -f --timestamps --since <since> <container>` in a thread and feeds each line to `on_line`.
    Reconnects if the container restarts before `stop()` is called."""

    def __init__(self, container, since, on_line, popen=subprocess.Popen, retry_s=0.5):
        self.container, self._since, self._on_line, self._popen, self._retry_s = container, since, on_line, popen, retry_s
        self._stop = threading.Event()
        self._proc = None
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        since, seen_at = self._since, set()
        while not self._stop.is_set():
            cmd = ['docker', 'logs', '-f', '--timestamps', '--since', since, self.container]
            try:
                proc = self._popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace')
            except OSError:
                if self._stop.wait(self._retry_s):
                    break
                continue
            with self._lock:
                self._proc = proc
                stopping_now = self._stop.is_set()
            try:
                if stopping_now:
                    break
                if proc.stdout:
                    for line in proc.stdout:
                        m = TS_PREFIX.match(line)
                        if m:
                            ts = m.group(1)
                            if ts == since and line in seen_at:
                                continue
                            if ts != since:
                                since, seen_at = ts, {line}
                            else:
                                seen_at.add(line)
                        try:
                            self._on_line(line)
                        except Exception:  # noqa: BLE001
                            pass
                        if self._stop.is_set():
                            break
            finally:
                with self._lock:
                    self._proc = None
                try:
                    proc.terminate()
                    proc.wait(timeout=2)
                except Exception:  # noqa: BLE001
                    try:
                        proc.kill()
                    except Exception:  # noqa: BLE001
                        pass
            if not self._stop.is_set():
                self._stop.wait(self._retry_s)

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        with self._lock:
            proc = self._proc
        if proc:
            try:
                proc.terminate()
            except OSError:
                pass
        self._thread.join(timeout=5)


# Runs inside kaijuflow-test (node:24-alpine, no python3) to query the Distributor's read-only GET /v1/live over its unix control socket.
_DIST_LIVE_JS = (
    "const fs=require('fs'),http=require('http');"
    "const ds=fs.readdirSync('/tmp').filter(d=>d.startsWith('kaiju-distributor-')).sort();"
    "if(!ds.length)process.exit(1);"
    "const sock='/tmp/'+ds[ds.length-1]+'/control.sock';"
    "const req=http.get({socketPath:sock,path:'/v1/live',timeout:2000},r=>{"
    "let b='';r.on('data',c=>b+=c);r.on('end',()=>{if(r.statusCode!==200)process.exit(2);process.stdout.write(b);});"
    "});"
    "req.on('timeout',()=>{req.destroy();process.exit(4);});"
    "req.on('error',()=>process.exit(3));"
)


def fetch_distributor_live(container, run=subprocess.run):
    """Queries GET /v1/live from the Distributor's unix socket inside `container`, or None when unavailable."""
    try:
        r = run(['docker', 'exec', container, 'node', '-e', _DIST_LIVE_JS],
                capture_output=True, text=True, timeout=4)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0 or not r.stdout.strip():
        return None
    try:
        data = json.loads(r.stdout)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


class DistributorLive:
    """Polls GET /v1/live and writes `conn_split` and `pieces` events into `live.jsonl`."""

    def __init__(self, live, fetch, label_for=None, every=0.75):
        self.live, self._fetch, self._label_for, self._every = live, fetch, label_for, every
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._known_labels = {}
        self._order = []
        self._last_buckets = {}

    def _resolve_label(self, copy_id, is_playing, active_names):
        if self._label_for:
            got = self._label_for(copy_id)
            if got:
                self._known_labels[copy_id] = got
                return got
        if copy_id in self._known_labels:
            return self._known_labels[copy_id]
        if is_playing:
            used = set(self._known_labels.values())
            for name in active_names:
                if name not in used:
                    self._known_labels[copy_id] = name
                    return name
        if copy_id not in self._order:
            self._order.append(copy_id)
        return copy_id[:12]

    def _tick(self):
        snap = self._fetch()
        if not isinstance(snap, dict):
            return
        copies = snap.get('copies') or []
        by_copy = snap.get('by_copy') or {}
        active_names = []
        if self._label_for:
            extra = self._label_for(None)
            if isinstance(extra, list):
                active_names = extra
        copy_map = {c.get('id'): c for c in copies if isinstance(c, dict) and c.get('id')}
        # Prune forgotten copy labels so a new play can claim its show name cleanly.
        for cid in list(self._known_labels):
            if cid not in copy_map and cid not in by_copy:
                self._known_labels.pop(cid, None)

        split_rows = []
        for cid, count in sorted(by_copy.items(), key=lambda kv: (-kv[1], kv[0])):
            if count <= 0:
                continue
            info = copy_map.get(cid) or {}
            lbl = self._resolve_label(cid, bool(info.get('playing')), active_names)
            split_rows.append({'copy': cid, 'label': lbl, 'count': int(count), 'playing': bool(info.get('playing'))})
        self.live.write(
            'conn_split',
            plan=int(snap.get('plan') or 0),
            open=int(snap.get('open') or 0),
            busy=int(snap.get('busy') or 0),
            other=int(snap.get('other') or 0),
            by_copy=split_rows,
        )

        # Emit bucketed piece maps only for playing copies (or ones whose buckets changed).
        for c in copies:
            if not isinstance(c, dict):
                continue
            cid = c.get('id')
            buckets = c.get('buckets') or ''
            if not cid or not buckets:
                continue
            playing = bool(c.get('playing'))
            if not playing and self._last_buckets.get(cid) == buckets:
                continue
            total = int(c.get('total') or 0)
            sig = (playing, buckets, c.get('play_bucket'), c.get('ahead_bucket'), c.get('missing'))
            if self._last_buckets.get(cid) == sig:
                continue
            self._last_buckets[cid] = sig
            lbl = self._resolve_label(cid, playing, active_names)
            nb = len(buckets)
            pb = c.get('play_bucket')
            ab = c.get('ahead_bucket')
            self.live.write(
                'pieces',
                copy=cid,
                label=lbl,
                playing=playing,
                total=total,
                checked=int(c.get('checked') or 0),
                ahead=int(c.get('ahead') or 0),
                read=int(c.get('read') or 0),
                missing=int(c.get('missing') or 0),
                play_bucket=pb if isinstance(pb, int) and pb >= 0 else -1,
                ahead_bucket=ab if isinstance(ab, int) and ab >= 0 else -1,
                play_pct=round((pb + 0.5) * 100.0 / nb, 1) if isinstance(pb, int) and pb >= 0 and nb else None,
                ahead_pct=round((ab + 0.5) * 100.0 / nb, 1) if isinstance(ab, int) and ab >= 0 and nb else None,
                buckets=buckets,
            )

    def _run(self):
        while not self._stop.is_set():
            try:
                self._tick()
            except Exception:  # noqa: BLE001
                pass
            if self._stop.wait(self._every):
                break

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=4)
