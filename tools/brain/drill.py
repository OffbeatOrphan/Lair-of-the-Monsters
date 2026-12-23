"""The Drill-down (#272, spec #279): one failed title played again, live, to prove its cause fixed.

    python3 -I tools/brain/brainrun.py drill --title <imdb id> [--episode S01E02] [--entry ID ...] [--tickets-dry-run]

It runs the quick check's own path (brainrun.play_check: the preflight, the reset, the stand-in live on the check's own
empty store, the list, the Browse pause, one press of Best, the same verdict and report) on that one title, which is not
drawn and not added to the draw ledger again. Its play always keeps an evidence folder (evidence.save), a play that
went fine too, and Diagnosis runs on it as after a check. The suspected causes are the Casebook entries proved on this
title's earlier evidence folders under the runs root (and its archive/), and every entry `--entry` names. Each one's
confirming recipe of Clues runs on every failure of the drill's play (diagnosis.prove), and the entry is marked:

- **proved fixed**: the title played with no failure (no fail, no Regeneration, no slow play), or, for an entry whose fix's
  acceptance counts nothing to play as a pass (`accepts: nothing to play`, #362), its only failure was nothing to play,
  every Source failing its check (no failed import, no Regeneration, no check miss, no slow play), or, for one whose fix
  is meant to leave the list empty (`accepts: no Source listed`, #469), a list that held no Source, every search answered;
- **reopened**: a failure appeared, its cause proved again by the recipe, or a new one (a fix that moved the problem
  does not count);
- **not marked**: the entry has no fix to prove (`fix: none yet`), or no confirming test that runs (`proved fixed` and
  `reopened` claim proof, casebook/README.md), or its cause went with AltMount (`superseded`, #1314) and AltMount did not
  make the drill's play, or its failure was a freeze and the drill did not watch the play (only
  `--full` watches, so only it can prove a freeze fixed); its History still gets the Drill-down's line.

Played from a batch's temporary copy, before its fix is merged (#667, batchcheck.py; the folder holds `batch.json`), it proves
the same, once the fix is in main as it was played (batchgo.went_in, asked by `diagnosis.py record`). A failure there proves
nothing: the entry is not marked reopened, since the fix never went in.

A drill with no verdict (the cap rule, a stop, a failure) marks nothing. The marks go into the drill folder's
`diagnosis.json` (`drill`); `diagnosis.py record <drill folder>` marks the drill again with the Casebook as it is then
and writes the marks onto the entries (fixing.record_drill), as a check's fixes are, so the repository stays clean for
the next preflight. A title no earlier evidence folder names is named by TMDB, or for an episode TMDB does not
know, from Cinemeta as a Stremio viewer numbers it (name_title, #401). Formats: tools/brain/docs/formats.md, "Drill-down".
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import batchgo  # noqa: E402
import brainreport as br  # noqa: E402
import casebook  # noqa: E402
import checkkinds  # noqa: E402
import clues  # noqa: E402
import diagnosis  # noqa: E402
import evidence  # noqa: E402
import pool  # noqa: E402
import searchrecord  # noqa: E402

KIND = checkkinds.DRILL  # the check's kind, in its meta.json, its evidence folder and its report
EMPTY_LIST = re.compile(r'the list held no Source: .* and its filters kept none')  # quickcheck._empty_list's, no indexer silent
EPISODE = re.compile(r'^S(\d{1,3})E(\d{1,4})$', re.I)
IMDB = re.compile(r'^tt\d+$')
PROOF = ('proved fixed', 'reopened')


def title_id(imdb, episode=None):
    """The title's id as KaijuFlow's list address names it: `tt123`, or `tt123:1:2` for S01E02. ValueError when the
    IMDb id or the episode is not written that way."""
    if not IMDB.match(imdb or ''):
        raise ValueError(f'--title must be an IMDb id (tt and digits), not {imdb!r}')
    if not episode:
        return imdb
    m = EPISODE.match(episode)
    if not m:
        raise ValueError(f'--episode must be written S01E02, not {episode!r}')
    return f'{imdb}:{int(m.group(1))}:{int(m.group(2))}'


def earlier(runs_root, vid):
    """The diagnosed evidence folders of this title under the runs root and its archive/, newest check first: each
    {'evidence' (relative to the runs root), 'meta', 'diagnosis'}. A folder that cannot be read is left out."""
    out = []
    for run_dir in diagnosis.stored_checks(runs_root):
        for folder in diagnosis.evidence_folders(run_dir):
            try:
                meta = evidence.read(folder).meta
            except (OSError, ValueError, evidence.FormatUnknown):
                continue
            said = br.read_json(os.path.join(folder, diagnosis.STORED))
            title = meta.get('title') or []
            if said is not None and len(title) > 1 and title[1] == vid:
                out.append({'evidence': os.path.relpath(folder, runs_root), 'meta': meta, 'diagnosis': said,
                            'check': os.path.basename(run_dir)})
    return sorted(out, key=lambda e: e['check'], reverse=True)


def suspects(found, named=()):
    """The entries to mark: every one `--entry` named (`from` empty), then every entry a lead was proved for on the
    title's earlier evidence folders, each once, with the folders it was proved in, and `froze` when a play it was
    proved on froze while watched (evidence.froze)."""
    out = {i: {'entry': i, 'from': []} for i in named}
    for e in found:
        for f in e['diagnosis'].get('failures') or []:
            for lead in f.get('leads') or []:
                if lead.get('result') == 'proved':
                    row = out.setdefault(lead['id'], {'entry': lead['id'], 'from': []})
                    if e['evidence'] not in row['from']:
                        row['from'].append(e['evidence'])
                    if evidence.froze(e['meta']):
                        row['froze'] = True
    return list(out.values())


class Unknown(pool.TmdbError):
    """TMDB answered, and does not know the show or its episode (HTTP 404, or no such show): Cinemeta may (#401)."""


def tmdb_title(get, imdb, episode=None):
    """The title ([type, id, label, kind, date], as the draw writes it) from TMDB by its IMDb id, for a title no earlier
    evidence folder names: a film's name and release date, an episode's show name with `S01E02` and its air date.
    pool.TmdbError when TMDB did not answer or does not know it (Unknown for a show or episode it does not know)."""
    vid = title_id(imdb, episode)

    def answer(path):
        status, data = get(path)
        if status != 200:
            raise (Unknown if status == 404 else pool.TmdbError)(f'TMDB answered HTTP {status} to {path.split("?")[0]}')
        return data or {}
    found = answer(f'/find/{imdb}?external_source=imdb_id')
    if not episode:
        hit = (found.get('movie_results') or [None])[0]
        if not hit:
            raise pool.TmdbError(f'TMDB knows no film {imdb}' + (' (it is a show: name the episode with --episode)'
                                                                 if found.get('tv_results') else ''))
        return ['movie', vid, hit.get('title') or '', KIND, hit.get('release_date') or None]
    hit = (found.get('tv_results') or [None])[0]
    if not hit:
        raise Unknown(f'TMDB knows no show {imdb}')
    _, season, number = vid.split(':')
    ep = answer(f"/tv/{hit['id']}/season/{season}/episode/{number}")
    return ['series', vid, f"{hit.get('name') or ''} S{int(season):02d}E{int(number):02d}", KIND, ep.get('air_date') or None]


CINEMETA = 'https://v3-cinemeta.strem.io/meta/series/{}.json'  # public, no key; it redirects


def cinemeta_getter(http=pool.real_http):
    """get(imdb) -> (status, JSON) of Cinemeta's meta for a show (#401); pool.TmdbError when it did not answer."""
    def get(imdb):
        try:
            status, body = http(CINEMETA.format(imdb), {'User-Agent': 'kaijuflow-brain'})
        except pool.TmdbError:
            raise pool.TmdbError('Cinemeta did not answer') from None
        try:
            return status, json.loads(body)
        except ValueError:
            return status, None
    return get


def cinemeta_title(get, imdb, episode):
    """An episode's title from Cinemeta's meta for the show, numbered as a Stremio viewer numbers it: the show's name with
    `S01E02` and the episode's `released` date. pool.TmdbError when Cinemeta does not know it."""
    vid = title_id(imdb, episode)
    season, number = (int(x) for x in vid.split(':')[1:])
    tag = f'S{season:02d}E{number:02d}'
    status, data = get(imdb)
    meta = (data or {}).get('meta') if status == 200 and isinstance(data, dict) else None
    if not meta:
        raise pool.TmdbError(f'Cinemeta has no {tag} of {imdb} (' + (f'HTTP {status})' if status != 200 else 'no such show)'))
    ep = next((v for v in meta.get('videos') or [] if v.get('season') == season
               and (v.get('episode') if v.get('episode') is not None else v.get('number')) == number), None)
    if not ep:
        raise pool.TmdbError(f"Cinemeta has no {tag} of {meta.get('name') or imdb}")
    return ['series', vid, f"{meta.get('name') or ''} {tag}", KIND, (ep.get('released') or '')[:10] or None]


def name_title(tmdb_get, cinemeta_get, imdb, episode=None):
    """(title, named_by) of a Drill-down no earlier evidence folder names (#401): TMDB names every title it knows
    (`tmdb`); an episode TMDB does not know (Unknown) is named from Cinemeta (`cinemeta`), as a Stremio viewer numbers
    it. The request stays `imdb:season:episode` as given. pool.TmdbError naming both when neither knows it."""
    try:
        return tmdb_title(tmdb_get, imdb, episode), 'tmdb'
    except Unknown as e:
        if not episode:
            raise
        tmdb_said = str(e)
    try:
        return cinemeta_title(cinemeta_get, imdb, episode), 'cinemeta'
    except pool.TmdbError as e:
        raise pool.TmdbError(f'{tmdb_said}, and {e}') from None


def prepare(runs_root, imdb, episode, named, name):
    """(title, suspects, named_by) of a Drill-down, before it plays: the title as its newest earlier evidence folder names
    it (named_by None), else `name(imdb, episode)` -> (title, `tmdb` or `cinemeta`) (name_title); and the entries to mark."""
    found = earlier(runs_root, title_id(imdb, episode))
    title, named_by = (list(found[0]['meta']['title']), None) if found else name(imdb, episode)
    return title, suspects(found, named), named_by


def runnable(fields, library):
    confirm = fields['confirm']
    return confirm != casebook.NO_EVIDENCE and all(c['clue'] in library for c in confirm)


def _searched_whole(ev, run_dir):
    """Whether every search of the play got a real answer: each of KaijuFlow's page lines ok, and each search in the
    drill's request log a list of results (None for a timeout, an HTTP error, or an error or web page sent as HTTP 200)."""
    pages = [s for s in ev.steps if s.get('step') == 'indexer_page']
    asked = [r for r in searchrecord.read_requests(os.path.join(run_dir, searchrecord.ANSWERS, searchrecord.REQUESTS))
             if r.get('kind') == 'search']
    return (bool(pages) and all(s.get('ok') for s in pages)
            and bool(asked) and all(r.get('results') is not None for r in asked))


def _accepted(accepts, ev, fails, said, run_dir):
    """Whether the play's only failure is the nothing to play the entry's `accepts` counts as a pass: no Source failed
    after its check (no failed AltMount import), no Regeneration, no check miss, no slow play, and for `nothing to play`
    (#362) Sources were looked at and every one failed its check, for `no Source listed` (#469) the list held none,
    every search got a real answer (a failed one may be why the list is empty, which proves no fix), and Diagnosis
    (`said`) proved no KaijuFlow cause on it, such as a release its search missed."""
    o = ev.meta.get('outcome') or {}
    alone = (len(fails) == 1 and fails[0]['kind'] == 'nothing to play' and fails[0]['release'] is None
             and not any(f.get('failed') in ('play', 'import') for f in ev.meta.get('failed_sources') or [])
             and not br.judged_regenerations(o) and not o.get('check_misses') and not o.get('slow'))
    checked = o.get('checked') or []
    if accepts == 'no Source listed':
        missed = any(lead.get('result') == 'proved' and lead.get('whose') == 'KaijuFlow' for f in said for lead in f.get('leads') or [])
        return (alone and not checked and not missed and bool(EMPTY_LIST.fullmatch(o.get('why') or ''))
                and _searched_whole(ev, run_dir))
    return alone and accepts == 'nothing to play' and bool(checked) and not any(c.get('ok') for c in checked)


def mark(run_dir, suspected, book=None, library=None, no_proof=None):
    """Marks each suspected entry from the drill's own evidence folder (its first), after Diagnosis ran on it: the
    entry's recipe run on every failure of the play, and `result` proved fixed, reopened or not marked (module doc).
    `no_proof`: why a play in a batch's copy that went well proves nothing after all (record's).
    Returns {'evidence', 'check', 'date', 'label', 'marks', and 'batch' for one played in a batch}; also kept in the drill folder's diagnosis.json (`drill`)."""
    book = casebook.FOLDER if book is None else book
    library = clues.CLUES if library is None else library
    folders = diagnosis.evidence_folders(run_dir)
    batch = (br.read_json(os.path.join(run_dir, batchgo.PLAYED)) or {}) if os.path.exists(os.path.join(run_dir, batchgo.PLAYED)) else None
    if batch is not None and not batch.get('fixes'):
        no_proof = 'no change in its batch is known to fix this title'
    out = {'check': os.path.basename(os.path.normpath(run_dir)), 'suspects': suspected, 'marks': []}
    if not folders:
        out['error'] = 'the play left no evidence folder'
        return _keep(run_dir, out)
    if batch is not None:
        out['batch'] = batch
    folder = folders[0]
    ev = evidence.read(folder)
    rel = os.path.relpath(folder, run_dir)
    said = (br.read_json(os.path.join(folder, diagnosis.STORED)) or {}).get('failures') or []
    out.update(evidence=rel, date=(ev.meta.get('t_start') or '')[:10], label=ev.meta.get('label'))
    entries, _ = casebook.load(book)
    index = {e['id']: e for e in diagnosis.load_index(book)}
    fails = diagnosis.failures(ev)
    altmount = clues.made_with_altmount(ev)
    for s in suspected:
        fields = entries.get(s['entry'])
        row = {'entry': s['entry'], 'from': s['from'], 'before': fields and fields['status'], 'recipe': []}
        if fields is None or s['entry'] not in index:
            out['marks'].append(dict(row, result='not marked', would=None, why='no such Casebook entry'))
            continue
        row['file'] = fields['file']
        for f in fails:
            tried = diagnosis.prove(index[s['entry']], ev, f, library)
            row['recipe'].append({'release': f['release'], 'kind': f['kind'], 'result': tried['result'],
                                  'why': tried.get('why'), 'clues': tried['clues']})
        if not fails:
            would, why = 'proved fixed', f"{out['label']} played with no failure ({rel})"
            if s.get('froze') and not (ev.meta.get('outcome') or {}).get('watch'):
                out['marks'].append(dict(row, result='not marked', would=would, unwatched=True, why=why + '; its failure was a freeze and '
                                         'this Drill-down did not watch the play (run it with --full)'))
                continue
        else:
            proved = next((r for r in row['recipe'] if r['result'] == 'proved'), None)
            if proved:
                why = (f"its cause was proved again on {proved['release'] or 'the play'} by Clues "
                       f"{', '.join(c['clue'] for c in proved['clues'])} ({rel})")
                would = 'reopened'
            elif _accepted(fields.get('accepts'), ev, fails, said, run_dir):
                would, why = 'proved fixed', (f"{out['label']} had nothing to play ({fails[0]['reason']}), accepted by "
                                              f"{s['entry']}'s acceptance ({rel})")
            else:
                first = said[0] if said else {}
                why = (f"a new failure appeared: {(first.get('release') or fails[0]['release'] or 'the play')}: "
                       f"{first.get('says') or fails[0]['kind']} ({rel})")
                would = 'reopened'
        if fields.get('superseded') and not altmount:
            row.update(result='not marked', would=would,
                       why=why + f"; its cause went with {fields['superseded']}, and AltMount did not make this play")
        elif fields['fix'] == 'none yet':
            row.update(result='not marked', would=would, why=why + '; it has no fix to prove (fix: none yet)')
        elif not runnable(fields, library):
            row.update(result='not marked', would=would,
                       why=why + f"; {would} claims proof, and it has no confirming test that runs")
        elif batch is not None and would == 'reopened':
            row.update(result='not marked', would=would, why=why + '; it was played before its fix went in, which proves nothing')
        elif no_proof:
            row.update(result='not marked', would=would, why=f'{why}; {no_proof}')
        else:
            row.update(result=would, would=None, why=why)
        out['marks'].append(row)
    return _keep(run_dir, out)


def _keep(run_dir, out):
    path = os.path.join(run_dir, diagnosis.STORED)
    summary = br.read_json(path) or {}
    summary['drill'] = out
    br.write_json(path, summary)
    return out


def report_lines(drill, error=None):
    """The drill report's Drill-down section: one line per suspected entry and its mark."""
    lines = ['## Drill-down', '']
    if error:
        return lines + [f'No entry marked: {error}.']
    if not drill or 'marks' not in drill:
        return lines + ['No entry marked: the Drill-down has no verdict.']
    if drill.get('error'):
        return lines + [f"No entry marked: {drill['error']}."]
    if not drill['marks']:
        return lines + ['No Casebook entry to mark: no earlier evidence folder of this title has a proved cause '
                        '(name one with --entry).']
    for m in drill['marks']:
        if m['result'] == 'not marked':
            lines.append(f"- {m['entry']}: not marked{' ' + m['would'] if m.get('would') else ''}: {m['why']}.")
        else:
            lines.append(f"- {m['entry']}: {m['result']}: {m['why']}.")
    record = '`python3 -I tools/brain/diagnosis.py record <this folder>` writes the marks on the entries'
    if 'batch' in drill:
        prs = ', '.join(f"PR #{f['pr']}" for f in drill['batch'].get('fixes') or []) or 'no known PR'
        return lines + ['', f'Played in a batch, with the fix ({prs}) not merged yet. Once it is in main with no new commit, {record}, in '
                            'a new worktree of main; commit them there. The title is not played again.'
                        if any(m['result'] == 'proved fixed' for m in drill['marks']) else 'Played in a batch, before its fix was merged: this play proves nothing.']
    lines += ['', f'{record}; commit them.']
    if any(m['result'] == 'reopened' and any(r['result'] == 'proved' for r in m['recipe']) for m in drill['marks']):
        lines.append('Then `python3 -I tools/brain/diagnosis.py fix <this folder>` files the new fix ticket of a Codename: Kaiju '
                     'cause reopened here (its cause proved again).')
    return lines
