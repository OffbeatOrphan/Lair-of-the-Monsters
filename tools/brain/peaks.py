"""Connection peaks during a check's plays (#379, spec #369 stories 38-41; the Connection split, #370, starts from them).

Measuring only: nothing here changes a split, a limit or a setting.

- KaijuFlow's checks: each `play_check` step line carries `conns`, the most health-check connections KaijuFlow held at
  once while that check ran (every check's counted, idle pooled ones too: its limiter's count), and `conns_cap`, the
  limiter's cap (dev switch only, src/play/playTimeCheck.ts). A play's peak is the largest among its visit's lines.
- AltMount: it keeps no peak (~/kaijuflow-notes/research/altmount-connection-facts.md), so a Poller reads its pool
  metrics (`GET /api/system/pool/metrics`, `used_connections` and `max_connections` per provider, summed) every POLL_S
  while a play runs, from its list request to the end of the watch, and keeps the largest. The figure is AltMount's
  whole pool, every stream and check, and an idle session counts for 2 min after its last use. A kept play's evidence
  folder has every read with its time (evidence.POOL, #468).
- A play is marked when a Head start's check ran on after its video started: a `play_check` line of the visit that
  ended after the visit's first `played` line, so KaijuFlow's checks and AltMount's stream used connections at once.

check_peaks(check) gives every play's peaks and the overall ones; the check's ending writes them to peaks.json beside
report.md (PEAKS_FILE), so they outlive the report, and report_lines(peaks) is the report's section.
"""
import base64
import hashlib
import hmac
import json
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.request

import brainreport as br

PEAKS_FILE = 'peaks.json'
POLL_S = 1.0  # how often AltMount's pool metrics are read while a play runs
METRICS_PATH = '/api/system/pool/metrics'
LOGIN_PATH = '/api/auth/login'
TIMEOUT_S = 5
ALTMOUNT_DB = os.path.join('altmount-kf', 'config', 'altmount.db')  # AltMount's test copy's database, in the test folder
TEMPLATE_DB = os.path.join('templates', 'altmount', 'altmount.db')  # the database the reset puts back (testbed._restore)
ENV_FILE = '.env'  # the test folder's compose settings: JWT_SECRET is the one AltMount's test copy signs its logins with
TOKEN_S = 24 * 3600  # how long a token made here says it lasts (AltMount's own: 24 h)


class AltmountPool:
    """AltMount's pool metrics, read as KaijuFlow's own AltMount user (the login KaijuFlow made, its `JWT` cookie). read()
    gives (used, max) summed over the providers, or raises when AltMount does not answer them. The password and the
    token stay in memory: never printed, never written."""

    def __init__(self, base, username, password):
        self.base, self._login, self._token, self._lock = base.rstrip('/'), {'username': username, 'password': password}, None, threading.Lock()

    def _request(self, path, body=None):
        headers = {'Content-Type': 'application/json'} if body is not None else {}
        if self._token:
            headers['Cookie'] = f'JWT={self._token}'
        req = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(),
                                     headers=headers, method='POST' if body is not None else 'GET')
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            return r.headers, json.loads(r.read() or b'null')

    def _log_in(self):
        self._token = None
        headers, _ = self._request(LOGIN_PATH, self._login)
        for part in headers.get_all('Set-Cookie') or []:
            name, _, rest = part.partition('=')
            if name.strip() == 'JWT':
                self._token = rest.split(';', 1)[0]
        if not self._token:
            raise RuntimeError('AltMount login gave no token')

    def read(self):
        with self._lock:
            if not self._token:
                self._log_in()
            try:
                _, body = self._request(METRICS_PATH)
            except urllib.error.HTTPError as e:
                e.close()
                if e.code != 401:
                    raise
                self._log_in()  # the token ran out, or AltMount restarted with the reset
                _, body = self._request(METRICS_PATH)
        data = body.get('data', body) if isinstance(body, dict) else {}
        providers = (data or {}).get('providers') or []
        return (sum(int(p.get('used_connections') or 0) for p in providers),
                sum(int(p.get('max_connections') or 0) for p in providers))


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def signed_token(secret, user_id, now=None):
    """An AltMount login token for `user_id`, made as AltMount makes its own (go-pkgz/auth v2.0.0 with AltMount's
    options, internal/auth/service.go): HS256 signed with its JWT_SECRET, audience `altmount-api`, issuer `altmount`, the
    user's id in `user.id`. AltMount takes it as its own: it checks the signature, the one audience and that the user
    exists (internal/auth/middleware.go)."""
    now = int(time.time() if now is None else now)
    head = _b64(json.dumps({'alg': 'HS256', 'typ': 'JWT'}, separators=(',', ':')).encode())
    body = _b64(json.dumps({'aud': ['altmount-api'], 'iss': 'altmount', 'iat': now, 'exp': now + TOKEN_S,
                            'user': {'id': user_id, 'name': user_id}}, separators=(',', ':')).encode())
    sig = _b64(hmac.new(secret.encode(), f'{head}.{body}'.encode(), hashlib.sha256).digest())
    return f'{head}.{body}.{sig}'


class SignedPool(AltmountPool):
    """AltMount's pool metrics read as the AltMount user KaijuFlow reaches it as (the one holding its `altmountApiKey`),
    with a token signed by AltMount's own JWT_SECRET (#405: the endpoint takes no API key, and that user's password is
    nowhere in the test folder). The user is looked up at each login, so a reset that puts AltMount's database back
    changes nothing. The secret and the token stay in memory."""

    def __init__(self, base, secret, db_path, api_key):
        super().__init__(base, None, None)
        self._secret, self._db_path, self._api_key = secret, db_path, api_key

    def _log_in(self):
        self._token = None
        user_id = altmount_user(self._db_path, self._api_key)
        if not user_id:
            raise RuntimeError("AltMount's database holds no user with Codename: Kaiju's API key")
        self._token = signed_token(self._secret, user_id)


def altmount_user(db_path, api_key):
    """The `user_id` of AltMount's user holding `api_key` in its database (read-only), or None."""
    try:
        db = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
        try:
            row = db.execute('SELECT user_id FROM users WHERE api_key = ?', (api_key,)).fetchone()
        finally:
            db.close()
    except sqlite3.Error:
        return None
    return row[0] if row else None


def env_value(test_dir, name):
    """`name`'s value in the test folder's .env, or None."""
    try:
        with open(os.path.join(test_dir, ENV_FILE)) as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    for line in lines:
        key, sep, value = line.partition('=')
        if sep and key.strip() == name:
            return value.strip().strip('\'"') or None
    return None


def find_pool(test_dir):
    """(pool, why) for the test copy in `test_dir`: pool is the AltmountPool at KaijuFlow's `altmountUrl` (as the user
    KaijuFlow made, `altmountBuiltIn`, src/backends/altmountSetup.ts; else, with an `altmountApiKey`, a SignedPool), or
    None and `why` says what is missing, in a clause that names its fix (None when KaijuFlow's config cannot be read or names
    no AltMount: the preflight refuses those in its own sentences)."""
    try:
        with open(os.path.join(test_dir, 'config', 'config.json')) as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return None, None
    if not isinstance(cfg, dict) or not cfg.get('altmountUrl'):
        return None, None
    own = cfg.get('altmountBuiltIn') or {}
    if own.get('username') and own.get('password'):
        return AltmountPool(cfg['altmountUrl'], own['username'], own['password']), None
    if not cfg.get('altmountApiKey'):
        return None, ("Codename: Kaiju's config holds neither the AltMount user it made (altmountBuiltIn) nor an AltMount API key "
                      "(altmountApiKey): set AltMount's API key in Codename: Kaiju's settings")
    secret = env_value(test_dir, 'JWT_SECRET')
    if not secret:
        return None, (f"the test folder's {ENV_FILE} holds no JWT_SECRET, the secret AltMount's test copy signs its logins with: "
                      f"put AltMount's JWT_SECRET back in {ENV_FILE} (compose.test.yaml needs it too)")
    return SignedPool(cfg['altmountUrl'], secret, os.path.join(test_dir, ALTMOUNT_DB), cfg['altmountApiKey']), None


def preflight_note(test_dir):
    """The preflight's sentence when AltMount's connection peaks cannot be recorded in a check of the test copy, naming its
    fix, or None. The preflight runs before the reset that starts AltMount's copy, so it asks no AltMount: it checks that
    a login can be made, and for a SignedPool that the database the reset puts back holds KaijuFlow's user."""
    pool, why = find_pool(test_dir)
    if pool is None:
        return why and f"AltMount's connection peaks will not be recorded: {why}."
    tpl_db = os.path.join(test_dir, TEMPLATE_DB)
    if isinstance(pool, SignedPool) and os.path.exists(tpl_db) and not altmount_user(tpl_db, pool._api_key):
        return ("AltMount's connection peaks will not be recorded: "
                f"{TEMPLATE_DB.replace(os.sep, '/')}, the AltMount database the reset puts back, holds no user with Codename: Kaiju's "
                "AltMount API key (altmountApiKey): set Codename: Kaiju's altmountApiKey to its user's API key (AltMount's web UI shows it).")
    return None


def pool_of(test_dir):
    """The AltmountPool of the test copy in `test_dir` (find_pool), or None when there is none to read."""
    return find_pool(test_dir)[0]


class Poller:
    """Reads `pool.read()` at once, every `every` seconds in a thread, and once more at stop(), keeping the largest
    `used` and the `max` it was read with. stop() gives {'peak', 'max', 'reads', 'unread'} (`peak` None when no read
    answered: `unread` reads failed). `samples` holds each read that answered, {'t', 'used', 'max'}, `t` the time of its
    answer by `now()`, for the play's evidence folder (#468)."""

    def __init__(self, pool, now, every=POLL_S):
        self.pool, self.now, self.every, self.samples = pool, now, every, []
        self.peak, self.max, self.reads, self.unread = None, None, 0, 0
        self._stop, self._lock = threading.Event(), threading.Lock()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _sample(self):
        try:
            used, most = self.pool.read()
            t = br.iso(self.now())
        except Exception:  # noqa: BLE001  (AltMount down or restarting: the play goes on, the read is counted unread)
            with self._lock:
                self.unread += 1
            return
        with self._lock:
            self.reads += 1
            self.samples.append({'t': t, 'used': used, 'max': most})
            if self.peak is None or used > self.peak:
                self.peak = used
            self.max = most if self.max is None else max(self.max, most)

    def _run(self):
        self._sample()
        while not self._stop.wait(self.every):
            self._sample()

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        self._thread.join()
        self._sample()
        return {'peak': self.peak, 'max': self.max, 'reads': self.reads, 'unread': self.unread}


def cpu_delta_s(prev_s, curr_s):
    """Non-negative CPU delta between two cumulative readings in seconds (clamped >= 0 on restart/wrap)."""
    return round(max(0.0, float(curr_s) - float(prev_s)), 6)


def accumulate_cpu_s(readings):
    """Total CPU seconds elapsed across a sequence of cumulative readings (clamping negative restart wraps to 0)."""
    if len(readings) < 2:
        return 0.0
    total = 0.0
    for prev, curr in zip(readings, readings[1:]):
        total += cpu_delta_s(prev, curr)
    return round(total, 6)


def _normalize_reading(reading):
    """Validates a single reader() output into {name: {'rss_mb': float, 'cpu_s': float}}, or None when empty."""
    if not isinstance(reading, dict):
        return None
    out = {}
    for name, vals in reading.items():
        if not isinstance(vals, dict):
            continue
        rss, cpu = vals.get('rss_mb'), vals.get('cpu_s')
        if rss is None or cpu is None:
            continue
        try:
            out[str(name)] = {'rss_mb': max(0.0, float(rss)), 'cpu_s': max(0.0, float(cpu))}
        except (TypeError, ValueError):
            continue
    return out or None


def summarize_resource_samples(samples):
    """Turns ResourcePoller samples into a per-play summary dict, or None when zero valid samples were collected."""
    if not samples:
        return None
    names = []
    for s in samples:
        for name in s.get('containers') or {}:
            if name not in names:
                names.append(name)
    if not names:
        return None
    containers = {}
    for name in names:
        rss_vals = [s['containers'][name]['rss_mb'] for s in samples if name in s['containers']]
        cpu_vals = [s['containers'][name]['cpu_s'] for s in samples if name in s['containers']]
        containers[name] = {
            'peak_rss_mb': round(max(rss_vals), 6),
            'cpu_s': accumulate_cpu_s(cpu_vals),
        }
    total_peak_rss_mb = round(max(
        sum(v['rss_mb'] for v in s['containers'].values()) for s in samples
    ), 6)
    total_cpu_s = round(sum(c['cpu_s'] for c in containers.values()), 6)
    return {
        'containers': containers,
        'total_peak_rss_mb': total_peak_rss_mb,
        'total_cpu_s': total_cpu_s,
        'samples': len(samples),
    }


class ResourcePoller:
    """Reads container RAM (RSS MB) and cumulative CPU seconds via `reader()` at once, every `every` seconds in a
    thread, and once more at stop(). `samples` holds each valid reading as `{'t': iso, 'containers': {...}}`.
    `stop()` returns `{'containers': {name: {'peak_rss_mb', 'cpu_s'}}, 'total_peak_rss_mb', 'total_cpu_s', 'samples'}`
    or None when zero valid samples were collected (#1300)."""

    def __init__(self, reader, now, every=POLL_S):
        self.reader, self.now, self.every, self.samples = reader, now, every, []
        self.unread = 0
        self._stop, self._lock, self._started = threading.Event(), threading.Lock(), False
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _call_reader(self):
        if callable(self.reader):
            return self.reader()
        return self.reader.read()

    def _sample(self):
        try:
            raw = self._call_reader()
            norm = _normalize_reading(raw)
        except Exception:  # noqa: BLE001  (container starting or stopping: counted unread, play continues)
            with self._lock:
                self.unread += 1
            return
        if not norm:
            with self._lock:
                self.unread += 1
            return
        t = br.iso(self.now())
        with self._lock:
            self.samples.append({'t': t, 'containers': norm})

    def _run(self):
        self._sample()
        while not self._stop.wait(self.every):
            self._sample()

    def start(self):
        self._started = True
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        if self._started:
            self._thread.join()
        self._sample()
        with self._lock:
            return summarize_resource_samples(list(self.samples))


def _parse_interval(interval):
    if not interval or len(interval) != 2:
        return None
    a, b = interval
    if a is None or b is None:
        return None
    try:
        start = a if hasattr(a, 'tzinfo') else br.parse_ts(a)
        end = b if hasattr(b, 'tzinfo') else br.parse_ts(b)
    except (TypeError, ValueError):
        return None
    return (start, end) if end > start else None


def _non_overlapping_weights(intervals):
    """Per-item uncovered fraction in [0.0, 1.0] so concurrent plays (e.g. Scene 1) do not double-count shared container CPU."""
    weights = [1.0] * len(intervals)
    timed = [(iv[0], iv[1], i) for i, iv in enumerate(intervals) if iv is not None]
    timed.sort(key=lambda x: (x[0], -(x[1] - x[0]).total_seconds(), x[2]))
    covered_until = None
    for start, end, idx in timed:
        if covered_until is None or start >= covered_until:
            weights[idx] = 1.0
            covered_until = end
        elif end <= covered_until:
            weights[idx] = 0.0
        else:
            dur = (end - start).total_seconds()
            weights[idx] = (end - covered_until).total_seconds() / dur if dur > 0 else 0.0
            covered_until = end
    return weights


def overall_container_resources(res_list, intervals=None):
    """Aggregates per-play `container_resources` dicts into overall peaks and deduplicated CPU/sample totals, or None when absent."""
    paired = []
    for idx, r in enumerate(res_list):
        if isinstance(r, dict) and r.get('containers'):
            iv = _parse_interval(intervals[idx]) if intervals is not None and idx < len(intervals) else None
            paired.append((r, iv))
    if not paired:
        return None
    valid = [r for r, _ in paired]
    names = []
    for r in valid:
        for name in r['containers']:
            if name not in names:
                names.append(name)
    containers = {}
    for name in names:
        c_items = [(r['containers'][name], iv) for r, iv in paired if name in r['containers']]
        entries = [e for e, _ in c_items]
        weights = _non_overlapping_weights([iv for _, iv in c_items])
        containers[name] = {
            'peak_rss_mb': round(max(float(e['peak_rss_mb']) for e in entries), 6),
            'cpu_s': round(sum(float(e['cpu_s']) * w for e, w in zip(entries, weights)), 6),
            'peak_cpu_s': round(max(float(e['cpu_s']) for e in entries), 6),
        }
    all_weights = _non_overlapping_weights([iv for _, iv in paired])
    return {
        'containers': containers,
        'total_peak_rss_mb': round(max(float(r['total_peak_rss_mb']) for r in valid), 6),
        'total_cpu_s': round(sum(c['cpu_s'] for c in containers.values()), 6),
        'samples': sum(round(int(r.get('samples') or 0) * w) for r, w in zip(valid, all_weights)),
    }


def _t(s):
    try:
        return br.parse_ts(s['t'])
    except (KeyError, TypeError, ValueError):
        return None


def kaijuflow_peak(steps):
    """{'peak', 'cap'} of KaijuFlow's checks in one visit's step lines (the largest `conns` of its play_check lines and
    the cap on that line), or None when no line carries one (the dev switch was off, or nothing was checked)."""
    lines = [s for s in steps if s.get('step') == 'play_check' and isinstance(s.get('conns'), int)]
    if not lines:
        return None
    top = max(lines, key=lambda s: s['conns'])
    return {'peak': top['conns'], 'cap': top.get('conns_cap')}


def overlapped(steps):
    """True when a check of the visit ended after its video started (its first `played` line): the Head start's checks
    ran on during the stream. False when nothing played."""
    played = [t for t in (_t(s) for s in steps if s.get('step') == 'played') if t]
    if not played:
        return False
    start = min(played)
    return any(t > start for t in (_t(s) for s in steps if s.get('step') == 'play_check') if t)


def check_peaks(check):
    """Every play's peaks in a check ({'label', 'id', 'kaijuflow', 'altmount', 'overlap'}, plus 'container_resources'
    when recorded, in play order) and the overall ones (the largest of each, how many plays overlapped, and overall
    container RAM/CPU peaks when recorded)."""
    visits = check.get('visits') or []
    overall_res = overall_container_resources(
        [v.get('container_resources') for v in visits],
        intervals=[(v.get('t_start'), v.get('t_end')) for v in visits],
    )
    plays = []
    for v in visits:
        steps = v.get('steps') or []
        entry = {'label': v.get('label'), 'id': v.get('id'), 'kaijuflow': kaijuflow_peak(steps),
                 'altmount': v.get('altmount_pool'), 'overlap': overlapped(steps)}
        if overall_res is not None:
            entry['container_resources'] = v.get('container_resources')
        plays.append(entry)

    def top(side, key):
        seen = [p[side] for p in plays if p[side] and p[side].get('peak') is not None]
        best = max(seen, key=lambda x: x['peak'], default=None)
        return {'peak': best['peak'], key: best.get(key)} if best else None
    overall = {'kaijuflow': top('kaijuflow', 'cap'), 'altmount': top('altmount', 'max'),
               'overlapped': sum(1 for p in plays if p['overlap'])}
    if overall_res is not None:
        overall['container_resources'] = overall_res
    return {'plays': plays, 'overall': overall}


def write(run_dir, peaks):
    with open(os.path.join(run_dir, PEAKS_FILE), 'w') as f:
        f.write(json.dumps(peaks, indent=1) + '\n')


def _cell(side, key):
    if not side:
        return 'not recorded'
    if side.get('peak') is None:
        return f"not read ({side.get('unread', 0)} reads failed)"
    return f"{side['peak']} of {side.get(key)}" if side.get(key) is not None else str(side['peak'])


def _mb(val):
    return f'{float(val):.1f} MB'


def _cpu(val):
    return f'{float(val):.2f} s'


def _resource_report_lines(plays, overall_res):
    names = list((overall_res.get('containers') or {}).keys())
    if not names:
        return []
    out = ['## Container resources', '',
           f'Peak RAM (RSS MB) and CPU seconds per play (read every {POLL_S:g} s across running containers).', '']
    cols = ['Play'] + [f'{n} RAM / CPU' for n in names] + ['Total peak RAM', 'Total CPU']
    out += ['| ' + ' | '.join(cols) + ' |', '|' + '|'.join(['---'] * len(cols)) + '|']
    for p in plays:
        res = p.get('container_resources')
        if not res or not res.get('containers'):
            cells = ['not recorded'] * (len(names) + 2)
        else:
            cs = res['containers']
            cells = [
                f"{_mb(cs[n]['peak_rss_mb'])} / {_cpu(cs[n]['cpu_s'])}" if n in cs else 'not running'
                for n in names
            ] + [_mb(res['total_peak_rss_mb']), _cpu(res['total_cpu_s'])]
        out.append('| ' + ' | '.join([str(p['label'])] + cells) + ' |')
    oc = overall_res['containers']
    ram_parts = ', '.join(f"{n} {_mb(oc[n]['peak_rss_mb'])}" for n in names)
    cpu_parts = ', '.join(f"{n} {_cpu(oc[n]['cpu_s'])}" for n in names)
    out += ['', f"Overall: peak RAM {_mb(overall_res['total_peak_rss_mb'])} total ({ram_parts}); "
                f"total CPU {_cpu(overall_res['total_cpu_s'])} ({cpu_parts}) "
                f"across {br.plural(int(overall_res.get('samples') or 0), 'sample')}."]
    return out


def report_lines(peaks):
    """The report's section: both peaks per play and overall, the plays whose Head start's checks ran during the
    stream, and container RAM/CPU peaks when recorded."""
    out = ['## Connection peaks', '',
           "The most Usenet connections in use at once during each play, from its list request to the end of its video: "
           "Codename: Kaiju's checks (its play_check lines, of its cap) and AltMount's whole pool (read every "
           f"{POLL_S:g} s, of its max; an idle session counts for 2 min). Measuring only (#379, for #370).", '']
    plays = peaks.get('plays') or []
    if not plays:
        return out + ['None: no play.']
    out += ['| Play | Codename: Kaiju checks | AltMount | Head start checks during the stream |', '|---|---|---|---|']
    for p in plays:
        out.append(f"| {p['label']} | {_cell(p['kaijuflow'], 'cap')} | {_cell(p['altmount'], 'max')} | "
                   f"{'yes' if p['overlap'] else 'no'} |")
    o = peaks.get('overall') or {}
    out += ['', f"Overall: Codename: Kaiju checks {_cell(o.get('kaijuflow'), 'cap')}, AltMount "
                f"{_cell(o.get('altmount'), 'max')}; {o.get('overlapped', 0)} of {br.plural(len(plays), 'play')} "
                "had Head start checks during the stream."]
    overall_res = o.get('container_resources')
    if overall_res:
        res_lines = _resource_report_lines(plays, overall_res)
        if res_lines:
            out += [''] + res_lines
    return out
