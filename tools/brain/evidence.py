"""The evidence folder (#280, spec #279): what a failed or fallen-back play leaves for Diagnosis, saved by one shared part.

The quick check calls `save` for every play `kept_because` names, the Drill-down (#272) for its one play however it went
(and the full check will call the same part), so all three write one format: tools/brain/docs/formats.md, "Evidence folder". A play that went fine gets none.
`save` reads only what it is handed and what the io gives (the check's stored indexer answers, the stand-in's request
lines, AltMount's copy of a failed import, the test copies' secret values for scrubbing); it never asks an indexer.
"""
import collections
import datetime
import json
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import allowance  # noqa: E402
import brainreport as br  # noqa: E402
import indexer_standin  # noqa: E402
import nzbfile  # noqa: E402

FORMAT = 1  # the evidence folder's format version; a reader refuses a version it does not know
DIR = 'evidence'  # in the check's run folder: <run folder>/evidence/<NN>-<label>/
LIVE = 'live.json'  # the live Clues' answers, asked once right after the check (#284): diagnosis.live_clues writes it
POOL = 'pool.jsonl'  # AltMount's pool reads during the play (#468)
ANSWERS = 'answers'  # the kept indexer answers, a stand-in list: --store <evidence folder> --list answers replays them
_SECOND = datetime.timedelta(seconds=1)
MIN_SECRET = 6  # a secret value shorter than this is not scrubbed by value (it would blank ordinary words)

# AltMount's line when a failed import's NZB is moved, as its log writes it (fixtures/2026-11-23-failed-play/):
#   msg="Moved failed NZB to failed directory" component=importer-service new_path=/config/.nzbs/failed/kaijuflow/<name>.nzb
MOVED_FAILED = re.compile(r'msg="Moved failed NZB to failed directory".*?\bnew_path=(?:"((?:[^"\\]|\\.)*)"|(\S+))')


def froze(meta):
    """True when the play of an evidence folder's `meta` froze while watched (its outcome's watch: a full check's, or a
    Drill-down's with --full): only a watched Drill-down can prove its cause fixed (#271)."""
    return bool(((meta.get('outcome') or {}).get('watch') or {}).get('freeze'))


def kept_because(outcome):
    """Why a judged play gets an evidence folder: 'fail', 'nothing to play', 'regeneration', 'slow play', or None for a
    play that went fine (played, on time, with no Regeneration)."""
    if outcome.get('outcome') != 'played':
        return outcome.get('outcome')
    if br.judged_regenerations(outcome):
        return 'regeneration'
    if outcome.get('slow'):
        return 'slow play'
    return None


def scrub(text, secrets=()):
    """`text` as a run folder may keep it: brainreport.scrub_text (key=, password=, logins in links), then every known
    secret value (the test copies' keys and logins) replaced by ***, longest first."""
    text = br.scrub_text(text)
    for value in sorted({v for v in secrets if v and len(v) >= MIN_SECRET}, key=len, reverse=True):
        text = text.replace(value, '***')
    return text


def play_steps(kf_text, vid, since):
    """Every KaijuFlow step line of one play: its own title's (`ref` the title's id) or with no ref, from `since` on."""
    lo = br.parse_ts(since)

    def from_then(s):
        try:
            return br.parse_ts(s['t']) >= lo
        except (KeyError, TypeError, ValueError):
            return False
    return [s for s in br.parse_step_lines(kf_text) if s.get('ref') in (None, vid) and from_then(s)]


def failed_sources(steps):
    """The Sources that failed in a showing, each name once, in the order they first failed: a Health check that did
    not pass ('check', its status), a Source AltMount refused or that failed after its check ('play' from `play_failed`,
    or 'import' from a failed `import_wait` in builds without it). Several Sources can share a name, so a name first
    blocked by its check that later failed after a check (another Source of it) says the later failure: that one is a
    failure, the block is the check working (Case log check-miss-import-wait-ba6c483f)."""
    out, first = [], {}
    for s in steps:
        if s.get('ok') or not s.get('title'):
            continue
        how = {'play_check': 'check', 'play_failed': 'play', 'import_wait': 'import'}.get(s.get('step'))
        if not how:
            continue
        n = first.get(s['title'])
        if n is None:
            first[s['title']] = len(out)
            out.append({'release': s['title'], 'failed': how, 'status': s.get('status') if how == 'check' else None})
        elif out[n]['failed'] == 'check' and how != 'check':
            out[n].update(failed=how, status=None)
    return out


def _failed_sources_now(saved, steps):
    """The saved `failed_sources` told again by today's rule: an entry saved as blocked by its check takes what
    failed_sources says for its name over the folder's steps, so a folder saved before that rule says a later failure
    of the name (another Source of it) too. Other entries stay as saved, each with the NZB the saver kept for its name
    (Saved.nzb picks again by failed_nzb, #467)."""
    told = {f['release']: f for f in failed_sources(steps)}
    return [dict(told[f['release']], nzb=f.get('nzb')) if f.get('failed') == 'check' and f.get('release') in told
            else f for f in saved]


def altmount_failed_nzbs(be_text):
    """The container paths of the NZBs AltMount moved to its failed folder in this log, in order, each once."""
    out = []
    for m in MOVED_FAILED.finditer(be_text):
        path = m.group(1).replace('\\"', '"') if m.group(1) is not None else m.group(2)
        if path not in out:
            out.append(path)
    return out


def request_lines(lines, lo_ms, hi_ms):
    """The stand-in's request lines (brainreport.LINE_RE) sent between lo_ms and hi_ms (epoch ms): [(line, kind, slug,
    request)], the request as the stand-in names it (`api <query>` or `nzb <12 characters of its stored key>`)."""
    out = []
    for line in lines:
        m = br.LINE_RE.match(line.strip())
        if not m or not lo_ms <= int(m.group(6)) <= hi_ms:
            continue
        kind, slug, request = m.group(1), m.group(2), m.group(3)
        request = re.sub(r' -> \d+.*$', '', request)  # RECORD/ERROR: the status and size after the request
        if request.startswith('nzb '):
            request = ' '.join(request.split(' ')[:2])  # a MISS adds the release title after the key
        out.append((line.strip(), kind, slug, request))
    return out


def _stored(list_dir, slug, request):
    """The stored answer's key (its file name) for one request, or None: an NZB by its key's first 12 characters, a
    search by the request its .meta.json names."""
    d = os.path.join(list_dir, slug)
    try:
        names = sorted(n[:-len('.meta.json')] for n in os.listdir(d) if n.endswith('.meta.json'))
    except OSError:
        return None
    if request.startswith('nzb '):
        hit = [n for n in names if n.startswith(request[4:])]
        return hit[0] if len(hit) == 1 else None
    for n in names:
        try:
            with open(os.path.join(d, n + '.meta.json')) as f:
                if json.load(f).get('request') == request:
                    return n
        except (OSError, ValueError):
            continue
    return None


def _safe_name(name):
    """A release or file name as a file name: no folder separators, no leading dot."""
    return re.sub(r'[/\\\0]', '_', name).lstrip('.') or 'unnamed'


def _slug(label):
    return '-'.join(re.findall(r'[a-z0-9]+', label.lower())) or 'title'


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb' if isinstance(data, bytes) else 'w') as f:
        f.write(data)


def save(run_dir, n, play, io):
    """Write the evidence folder of the n-th play (1-based) of a check into `run_dir`/evidence/ and return its path
    relative to `run_dir`. `play` holds: 'check' (the run folder's name), 'kind' ('quick check'), 'visit' (as raw.json
    keeps it), 'outcome' (quickcheck.judge's), 'kf_text' and 'be_text' (both containers' lines for the play, unscrubbed),
    'pool' (AltMount's pool reads, peaks.Poller.samples; those from the visit's start to its end are kept),
    'settings', 'commit', 'head', 'dirty', 'altmount' (its test copy's image), and 'until' (the end of the play's window: the next play's start, or its end
    plus the grace). `io` gives check_answers() (the folder of the check's stored answers, or None), standin_lines(),
    altmount_file(container path) (bytes or None) and secret_values()."""
    visit, outcome = play['visit'], play['outcome']
    rel = os.path.join(DIR, f'{n:02d}-{_slug(visit["label"])}')
    out = os.path.join(run_dir, rel)
    secrets = io.secret_values()
    steps = play_steps(play['kf_text'], visit['id'], br.iso(br.parse_ts(visit['t_start']) - _SECOND))
    _write(os.path.join(out, 'steps.jsonl'), ''.join(json.dumps(s) + '\n' for s in steps))
    start, end = br.parse_ts(visit['t_start']), br.parse_ts(visit['t_end'])
    reads = [r for r in play.get('pool') or [] if start <= br.parse_ts(r['t']) <= end]
    if reads:
        _write(os.path.join(out, POOL), ''.join(json.dumps(r) + '\n' for r in reads))
    _write(os.path.join(out, 'logs', 'kaijuflow-test.log'), scrub(play['kf_text'], secrets))
    _write(os.path.join(out, 'logs', 'altmount-kf-test.log'), scrub(play['be_text'], secrets))
    _write(os.path.join(out, 'settings.json'), json.dumps(play['settings'], indent=1, sort_keys=True))

    lo_ms = int((br.parse_ts(visit['t_start']) - _SECOND).timestamp() * 1000)
    hi_ms = int(br.parse_ts(play['until']).timestamp() * 1000)
    lines = request_lines(io.standin_lines(), lo_ms, hi_ms)
    _write(os.path.join(out, 'logs', 'standin.log'), scrub(''.join(line + '\n' for line, *_ in lines), secrets))
    list_dir = io.check_answers()
    kept, not_stored = set(), []
    for line, kind, slug, request in lines:
        key = _stored(list_dir, slug, request) if list_dir and kind != 'MISS' else None
        if key is None:
            not_stored.append(scrub(line, secrets))
            continue
        if (slug, key) not in kept:
            kept.add((slug, key))
            for ext in ('.body', '.meta.json'):
                _write(os.path.join(out, ANSWERS, slug, key + ext), _read_bytes(os.path.join(list_dir, slug, key + ext)))
            setting = os.path.join(list_dir, slug, indexer_standin.SETTINGS_FILE)
            if os.path.exists(setting):
                shutil.copyfile(setting, os.path.join(out, ANSWERS, slug, indexer_standin.SETTINGS_FILE))

    failed = failed_sources(steps)
    for f in failed:
        body = failed_nzb(_nzbs_of(out, f['release'], kept), f['release'], steps, play['be_text'])
        if body is not None:
            f['nzb'] = f'nzbs/{_safe_name(f["release"])}.nzb'
            _write(os.path.join(out, f['nzb']), body)
        else:
            f['nzb'] = None
    altmount = []
    for path in altmount_failed_nzbs(play['be_text']):
        body = io.altmount_file(path)
        entry = {'from': path, 'nzb': None}
        if body is not None:
            entry['nzb'] = f'nzbs/altmount/{_safe_name(os.path.basename(path))}'
            _write(os.path.join(out, entry['nzb']), body)
        altmount.append(entry)

    setting = (play['settings'].get('kaijuflow') or {}).get('devDiagnostics')
    meta = {'format': FORMAT, 'check': play['check'], 'kind': play['kind'], 'title': visit['title'], 'label': visit['label'],
            'id': visit['id'], 'kept_because': kept_because(outcome), 'outcome': outcome, 't_start': visit['t_start'],
            't_end': visit['t_end'], 'commit': play['commit'], 'head': play['head'], 'dirty': play['dirty'],
            'altmount': play.get('altmount'),
            'dev_switch': {'setting': setting is True, 'step_lines': sum(1 for s in steps if s.get('dev') is True), 'of': len(steps)},
            'failed_sources': failed, 'altmount_nzbs': altmount,
            'answers': {'list': ANSWERS, 'kept': len(kept), 'not_stored': not_stored}}
    _write(os.path.join(out, 'evidence.json'), json.dumps(meta, indent=1))
    return rel


def _read_bytes(path):
    with open(path, 'rb') as f:
        return f.read()


KeptNzb = collections.namedtuple('KeptNzb', 'slug body')  # an NZB and the answers/<slug>/ folder it is kept under


def _nzbs_of(folder, release, kept=None):
    """[KeptNzb(slug, body)]: the NZBs an evidence folder keeps for one release name, each once with the indexer
    folder it is kept under (answers/<slug>/, #1216), in the order the stand-in's links name them
    (indexer_standin.nzb_titles: each link takes the release before it): several when several Sources share the name
    (#467). An NZB is a kept answer at the stored key of a link the name gives; `kept` the (slug, key) pairs kept, else
    every answer in the folder."""
    bodies, seen = [], set()
    root = os.path.join(folder, ANSWERS)
    try:
        slugs = sorted(n for n in os.listdir(root) if os.path.isdir(os.path.join(root, n)))
    except OSError:
        return []
    for slug in slugs:
        d = os.path.join(root, slug)
        for token, title in indexer_standin.nzb_titles(d).items():
            key = indexer_standin.cache_key('nzb', [('token', token)])
            path = os.path.join(d, key + '.body')
            if title != release or (slug, key) in seen or (kept is not None and (slug, key) not in kept):
                continue
            if os.path.exists(path):
                seen.add((slug, key))
                bodies.append(KeptNzb(slug, _read_bytes(path)))
    return bodies


MIN_FILE_NAME = 8  # a file name shorter than this is not looked for in a log (it would match ordinary words)


def failed_nzb(nzbs, release, steps, altmount_log):
    """Which of the NZBs of one failed release name (`nzbs`, _nzbs_of's KeptNzbs) is the Source that failed:
    its body, or None (#467).
    This is the one statement of the rule; `save` keeps by it, `Saved.nzb` reads by it, and formats.md points here.
    Several Sources can share a name (one played, one failed). The failed one is, in this order:
    1. the NZB holding a file the name's own step lines name (Unscramble's `why` names the part it could not read,
       `46aed1c5….133: Newshosting: 430 No Such Article`);
    2. when an import of the name failed, the one holding a file AltMount's log (`altmount_log`) names (an import that
       stalled; a Source its check blocked never reached AltMount);
    in 1 and 2, when more than one NZB holds the file (two indexers carry one posting, #1216), the one kept under the
       answers folder of the indexer the step line names (its `source`, `altHUB` -> answers/althub/): in 1 the line
       whose text names the file, in 2 the failed import_wait; and only an indexer with a failed line of the name (a
       `play_failed`, or an `import_wait` not ok), so a `why` on a Source that then played never picks it;
    3. the name's only NZB, when the play checked only one Source of the name;
    4. the first, when every Source of the name was blocked by its check (each is one that failed);
    else none, so a Clue says it can't tell rather than answer about another Source."""
    if not nzbs:
        return None
    file_names = [{n for n in nzbfile.quoted_names(nzb.body) if len(n) >= MIN_FILE_NAME} for nzb in nzbs]

    def indexers(lines):
        return {allowance.norm(s['source']) for s in lines if s.get('source')}

    def the_one_named_in(texts):
        """The body of the one NZB holding a file `texts` names: [(text, the indexers of the step lines it stands
        for)]."""
        hits = {}
        for text, said_by in texts:
            for i, names in enumerate(file_names):
                if any(n in text for n in names):
                    hits.setdefault(i, set()).update(said_by)
        if len(hits) > 1:
            hits = {i: said_by for i, said_by in hits.items() if nzbs[i].slug in said_by & failed_indexers}
        return nzbs[next(iter(hits))].body if len(hits) == 1 else None
    steps_of_name = [s for s in steps if s.get('title') == release]
    failed_imports = [s for s in steps_of_name if s.get('step') == 'import_wait' and not s.get('ok')]
    failed_indexers = indexers(failed_imports + [s for s in steps_of_name if s.get('step') == 'play_failed'])
    body = the_one_named_in([(str(s[k]), indexers([s])) for s in steps_of_name for k in ('why', 'reason') if s.get(k)])
    if body is None and failed_imports:
        body = the_one_named_in([(altmount_log, indexers(failed_imports))])
    if body is not None:
        return body
    checks = [s for s in steps_of_name if s.get('step') == 'play_check']
    only_nzb_of_one_checked_source = len(nzbs) == 1 and len(checks) <= 1
    every_source_blocked = bool(checks) and not any(s.get('ok') for s in checks)
    return nzbs[0].body if only_nzb_of_one_checked_source or every_source_blocked else None


# --------------------------------------------------------------------------- reading a saved folder (Diagnosis, #283)

class FormatUnknown(Exception):
    pass


class Saved:
    """One evidence folder as Diagnosis and the Clues read it: `meta` (evidence.json), `steps` (steps.jsonl), `kf_lines`
    and `am_lines` (both containers' log lines), `settings`, `live` (live.json: the live Clues' answers, {} when none ran),
    `pool` (pool.jsonl: AltMount's pool reads, [] when none were kept, as in a folder from before #468), and
    `nzb(release)` (the bytes of a failed Source's NZB, or None). Reading rewrites `meta['failed_sources']` in memory
    by today's rule (_failed_sources_now), so `meta` can differ from evidence.json on disk, which is never written."""

    def __init__(self, folder):
        self.folder = folder
        self._nzbs = {}  # release -> the NZBs of the name in answers/ (_nzbs_of), read on the first nzb(release)
        with open(os.path.join(folder, 'evidence.json')) as f:
            self.meta = json.load(f)
        if self.meta.get('format') != FORMAT:
            raise FormatUnknown(f"{folder}: evidence format {self.meta.get('format')!r}, this reader knows {FORMAT}")
        with open(os.path.join(folder, 'steps.jsonl')) as f:
            self.steps = [json.loads(line) for line in f if line.strip()]
        if self.meta.get('failed_sources'):
            self.meta['failed_sources'] = _failed_sources_now(self.meta['failed_sources'], self.steps)
        try:
            with open(os.path.join(folder, POOL)) as f:
                self.pool = [json.loads(line) for line in f if line.strip()]
        except (OSError, ValueError):
            self.pool = []
        self.kf_lines = self._lines('kaijuflow-test.log')
        self.am_lines = self._lines('altmount-kf-test.log')
        try:
            with open(os.path.join(folder, 'settings.json')) as f:
                self.settings = json.load(f)
        except (OSError, ValueError):
            self.settings = {}
        try:  # the live Clues' answers, asked once right after the check (#284)
            with open(os.path.join(folder, LIVE)) as f:
                self.live = json.load(f)
        except (OSError, ValueError):
            self.live = {}

    @property
    def title_type(self):
        """The title's type (`movie` or `series`), or None when evidence.json names no title."""
        return (self.meta.get('title') or [None])[0]

    def _lines(self, name):
        try:
            with open(os.path.join(self.folder, 'logs', name), errors='replace') as f:
                return f.read().splitlines()
        except OSError:
            return []

    def nzb(self, release):
        """The bytes of the NZB of the failed Source `release`, or None. When the folder keeps NZBs of the name in its
        answers, the one failed_nzb picks (so a folder saved before #467, whose nzbs/ kept the name's first NZB, maybe
        the Source that played, gives the failed one too); else the one in nzbs/. When neither gives one, AltMount's
        copy of its failed import named after the release."""
        for s in self.meta.get('failed_sources') or []:
            if s.get('release') != release:
                continue
            if release not in self._nzbs:  # read once: a folder's answers can hold tens of MB of NZBs
                self._nzbs[release] = _nzbs_of(self.folder, release)
            if self._nzbs[release]:  # never nzbs/ then: a folder saved before #467 may hold another Source's there
                body = failed_nzb(self._nzbs[release], release, self.steps, '\n'.join(self.am_lines))
                if body is not None:
                    return body
            elif s.get('nzb'):
                return _read_bytes(os.path.join(self.folder, s['nzb']))
        for a in self.meta.get('altmount_nzbs') or []:  # else AltMount's copy of its failed import, named after the release
            if a.get('nzb') and re.fullmatch(br.upload_name(release) + r'\.nzb', os.path.basename(a.get('from') or '')):
                return _read_bytes(os.path.join(self.folder, a['nzb']))
        return None


def read(folder):
    """The evidence folder at `folder` (Saved); FormatUnknown for a format this reader does not know."""
    return Saved(folder)
