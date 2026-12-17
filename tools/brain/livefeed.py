"""What a check writes as it goes for its live page (#1006; tools/brain/livepage/CONTRACT.md): `live.jsonl` in its folder.

- Live: writes the events, one JSON object a line, each flushed at once.
- Hunt: turns Codename: Kaiju's step lines into the copies Pulse Hunt tries and how far each is, and the Distributor's own
  lines into its state. Only what a line says is written: a step is `now` once the one before it ended well.
- Connections: counts, every second, the connections to the provider from outside the app, in both containers' own
  network tables, so one AltMount opened past the Distributor counts too.
"""
import json
import os
import re
import threading

LIVE_FILE = 'live.jsonl'
PROVIDER_PORTS = (119, 563)  # Usenet's own; never 443, where the app asks TMDB and TVDB
ESTABLISHED = '01'  # /proc/net/tcp's state of an open connection
STEP_LINE = re.compile(r'\[KAIJU-STEP\] (\{.*\})\s*$')
DISTRIBUTOR_LINE = re.compile(r'🧭 Distributor: (ready|exited with code \S+|stopped by \S+|failed to start.*|not ready in .*)\s*$')
COPY_STEPS = ('nzb', 'health', 'gate_send', 'altmount', 'gate_open', 'playing')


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


class Hunt:
    """Codename: Kaiju's log, line by line, as `copy` and `distributor` events. `show_of(ref)` gives the show a title's
    Stremio id belongs to, or None (a title only browsed: its copies are not shown)."""

    def __init__(self, live, show_of):
        self.live, self.show_of = live, show_of
        self.copies = {}  # (show, source, release) -> {'copy', 'rank', 'done': {step: state}}
        self.tried = {}  # show -> how many copies
        self.by_release = {}  # (source, release) -> the show that tried it last: a `played` line names no title
        self.stopping = False  # the check itself stops the Distributor now
        self.crashes = []

    def feed(self, line):
        m = DISTRIBUTOR_LINE.search(line)
        if m:
            return self._distributor(m.group(1))
        m = STEP_LINE.search(line)
        if not m:
            return None
        try:
            step = json.loads(m.group(1))
        except ValueError:
            return None
        return self._step(step) if isinstance(step, dict) else None

    def _distributor(self, said):
        if said == 'ready':
            return self.live.write('distributor', state='back' if self.stopping or self.crashes else 'running')
        if self.stopping:
            return self.live.write('distributor', state='stopped by the check')
        self.crashes.append(said)
        return self.live.write('distributor', state='crashed', say=said)

    def _copy(self, step):
        release, source = step.get('title'), step.get('source')
        if not release:
            return None
        show = self.show_of(step['ref']) if step.get('ref') else self.by_release.get((source, release))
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
            if ok and 'gate_send' not in done:
                self._say(copy, 'gate_send', 'now')
        elif what == 'unscramble' and not ok:
            self._say(copy, 'altmount', 'no', ms=ms, why=step.get('why') or step.get('result'))
        elif what == 'gate_send':
            self._say(copy, 'gate_send', 'ok' if ok else 'no', ms=ms, yes=step.get('yes'), why=step.get('reason') or (None if ok else step.get('ended')))
            if ok:
                self._say(copy, 'gate_open', 'now')
        elif what == 'gate_open':
            self._say(copy, 'gate_open', 'ok' if ok else 'no', ms=ms, yes=step.get('yes'), why=step.get('reason') or (None if ok else step.get('ended')))
        elif what == 'import_wait':
            self._say(copy, 'altmount', 'ok' if ok else 'no', ms=ms, why=None if ok else step.get('reason') or 'AltMount refused it')
        elif what == 'played':
            self._say(copy, 'playing', 'ok')
        elif what == 'play_failed':
            self._say(copy, 'playing', 'no', why=step.get('reason'))


def provider_connections(tables):
    """How many open connections to a provider the network tables (the text of /proc/net/tcp and tcp6) hold."""
    count = 0
    for text in tables:
        for line in text.splitlines()[1:]:
            parts = line.split()
            if len(parts) > 3 and parts[3] == ESTABLISHED and int(parts[2].rsplit(':', 1)[1], 16) in PROVIDER_PORTS:
                count += 1
    return count


class Connections:
    """Counts every second in a thread: `count()` gives {container: how many} or None when it cannot be read, `open_()` the
    Distributor's own count or None, `showing()` the titles playing. Over `plan` is kept in `over`, with when and which."""

    def __init__(self, live, count, plan, showing=lambda: [], open_=lambda: None, every=1.0):
        self.live, self.count, self.plan, self.showing, self.open_, self.every = live, count, plan, showing, open_, every
        self.samples, self.over, self.unread, self.peak = [], [], 0, 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def sample(self):
        try:
            seen = self.count()
        except Exception:  # noqa: BLE001  (a container starting or stopping: counted unread, said in the report)
            seen = None
        if seen is None:
            self.unread += 1
            return
        total = sum(seen.values())
        self.peak = max(self.peak, total)
        self.samples.append({'total': total, **seen})
        self.live.write('connections', total=total, open=self.open_())
        if total > self.plan:
            self.over.append({'total': total, 'by': total - self.plan, 'showing': list(self.showing())})
            self.live.write('fail', show=None, say=f'{total} connections to the provider, {total - self.plan} over the plan of '
                            f"{self.plan}, during {', '.join(self.over[-1]['showing']) or 'no video'}")

    def _run(self):
        while not self._stop.wait(self.every):
            self.sample()

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        self._thread.join(self.every + 5)
        return {'plan': self.plan, 'peak': self.peak, 'reads': len(self.samples), 'unread': self.unread, 'over': self.over}
