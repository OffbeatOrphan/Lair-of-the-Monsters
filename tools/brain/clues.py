"""The Clue library (spec #279, #283): small reusable yes / no / can't-tell tests, registered here by name.

A Clue answers one question about one failure from its evidence folder (or, from #284, a live read-only look at Usenet
or AltMount, and from #287 a live search of the indexers through the stand-in): it is a function `(evidence, failure) -> (answer, facts)`, `evidence` an `evidence.Saved`, `failure` the
failure Diagnosis is proving (`release`, the Source that failed, or None for a play with no failed Source; `kind`;
`step`, its failing step line), `answer` one of YES, NO, CANT, and `facts` the lines and fields it saw, quoted from the
evidence so every claim can be checked against it. A Casebook entry's `confirm` is a recipe of Clue names, each with the
answer that proves the cause (tools/brain/casebook/README.md); `casebook.py check` counts a recipe as a confirming test
that runs only when every Clue it names is registered here. A new Clue is built only for a truly new question, and
nothing is ever deleted from the library: the Clues that read AltMount's log answer for the plays it made, before 0.9.0
(`made_with_altmount`). Each Clue is tried in `npm run check:brain` on two real captures, the cause
present (yes) and absent (no): test_diagnosis.py.
"""
import collections
import datetime
import json
import os
import re
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import brainreport as br  # noqa: E402
import common  # noqa: E402
import episode_item  # noqa: E402
import kaijuflow_code  # noqa: E402
import nzbfile  # noqa: E402

YES, NO, CANT = 'yes', 'no', "can't tell"
ANSWERS = (YES, NO, CANT)
Clue = collections.namedtuple('Clue', 'name question run')
CLUES = {}

PREPARE = ('nzb_fetch', 'unscramble', 'upload', 'import_wait', 'first_byte')
GAVE_UP = ('read-error', 'timeout', 'error')  # Unscramble results that leave a Scrambled RAR set as it came
FACT_CHARS = 300


def clue(name, question):
    """Registers a Clue under `name`; `question` is the yes/no question it answers."""
    def register(fn):
        if name in CLUES:
            raise ValueError(f'Clue {name} is registered twice')
        CLUES[name] = Clue(name, question, fn)
        return fn
    return register


def run(name, evidence, failure, library=None):
    """{'clue', 'answer', 'facts'} of one Clue (from `library`, else CLUES) on one failure. A Clue that raises answers
    can't tell, with the error."""
    try:
        answer, facts = (CLUES if library is None else library)[name].run(evidence, failure)
    except Exception as e:  # noqa: BLE001  (one broken Clue never stops a diagnosis)
        answer, facts = CANT, [f'the Clue failed: {type(e).__name__}: {e}']
    if answer not in ANSWERS:
        answer, facts = CANT, [f'the Clue gave {answer!r}, not yes, no or can\'t tell']
    return {'clue': name, 'answer': answer, 'facts': [fact(f) for f in facts]}


def fact(text):
    text = str(text).strip()
    return text if len(text) <= FACT_CHARS else text[:FACT_CHARS - 1] + '…'


def step_text(s):
    """A step line as a fact: its JSON fields, as the log wrote them."""
    keep = ('step', 'source', 'ms', 'ok', 't', 'title', 'status', 'result', 'parts', 'retry', 'reason', 'job')
    return '[KAIJU-STEP] ' + ', '.join(f'{k}={s[k]}' for k in keep if k in s)


def source_steps(evidence, release):
    return [s for s in evidence.steps if s.get('title') == release]


def _nzb_of(release):
    """A pattern for the NZB file AltMount was handed for one Source, its tag read too (brainreport.upload_name)."""
    return re.compile(br.upload_name(release) + r'\.nzb')


def _ts(line):
    try:
        return br.parse_ts(line.split(' ', 1)[0])
    except (ValueError, IndexError):
        return None


def altmount_lines(evidence, release):
    """AltMount's log lines while one Source was prepared: from its first prepare step's start to a second after its last
    prepare step, leaving out lines that name another of the play's releases and not this one. None when the Source has
    no prepare step (nothing was handed to AltMount)."""
    steps = [s for s in source_steps(evidence, release) if s.get('step') in PREPARE]
    if not steps:
        return None
    lo = min(br.parse_ts(s['t']) - datetime.timedelta(milliseconds=s.get('ms') or 0) for s in steps)
    hi = max(br.parse_ts(s['t']) for s in steps) + datetime.timedelta(seconds=1)
    others = {s.get('title') for s in evidence.steps if s.get('title') and s.get('title') != release}
    others = {o for o in others if o not in release}
    out = []
    for line in evidence.am_lines:
        t = _ts(line)
        if t is None or not lo <= t <= hi:
            continue
        if release not in line and any(o in line for o in others):
            continue
        out.append(line)
    return out


def made_with_altmount(evidence):
    """Whether AltMount, the Backend until 0.9.0, made this play: its log names a Source the play prepared. The Yamata
    Reactor hands AltMount nothing, so a copy that still runs beside it names none."""
    sources = {s['title'] for s in evidence.steps if s.get('step') in PREPARE and s.get('title')}
    names = [re.compile(br.upload_name(release)) for release in sources]
    return any(name.search(line) for line in evidence.am_lines for name in names)


def _altmount_said(evidence, failure, pattern, what):
    if not failure.get('release'):
        return CANT, ['the failure names no Source, so no AltMount import is tied to it']
    lines = altmount_lines(evidence, failure['release'])
    if lines is None:
        return CANT, [f"{failure['release']} has no prepare step, so AltMount was not handed it"]
    if not lines:
        return CANT, [f"AltMount's log has no line while {failure['release']} was prepared"]
    said = [line for line in lines if re.search(pattern, line)]
    if said:
        return YES, said[:3]
    return NO, [f"none of AltMount's {len(lines)} lines while {failure['release']} was prepared says {what}"]


@clue('unscramble-read-error', 'Did Unscramble end in read-error for the Source that failed?')
def unscramble_read_error(evidence, failure):
    lines = [s for s in source_steps(evidence, failure.get('release')) if s.get('step') == 'unscramble']
    if not lines:
        return CANT, [f"no unscramble line for {failure.get('release')}"]
    last = lines[-1]  # a read-error is retried once (#245): the last line is the result
    return (YES if last.get('result') == 'read-error' else NO), [step_text(s) for s in lines]


@clue('original-uploaded-after-unscramble',
      'Was the Source uploaded as it came (still scrambled) after Unscramble gave up on it?')
def original_uploaded_after_unscramble(evidence, failure):
    steps = source_steps(evidence, failure.get('release'))
    unscrambles = [s for s in steps if s.get('step') == 'unscramble']
    if not unscrambles:
        return CANT, [f"no unscramble line for {failure.get('release')}"]
    gave_up = [s for s in unscrambles if s.get('result') in GAVE_UP]
    if not gave_up:
        return NO, [f"Unscramble did not give up on it ({', '.join(str(s.get('result')) for s in unscrambles)})"] + \
            [step_text(s) for s in unscrambles]
    when = br.parse_ts(gave_up[-1]['t'])
    after = [s for s in steps if s.get('step') in ('upload', 'import_wait') and br.parse_ts(s['t']) >= when]
    if after:
        return YES, [step_text(gave_up[-1]), step_text(after[0])]
    return NO, [step_text(gave_up[-1]), 'no upload or import_wait line for the Source after it']


@clue('altmount-missing-volumes', 'Did AltMount say volumes of the Source\'s RAR set were missing?')
def altmount_missing_volumes(evidence, failure):
    return _altmount_said(evidence, failure, r'Skipping RAR archive group with missing volume', 'volumes were missing')


SMART_NONE = 'Smart mode: no healthy result found after checking'  # the old list-time check (before #190) found none


def _check_lines(evidence, release):
    return [s for s in evidence.steps if s.get('step') == 'play_check' and s.get('title') == release]


def _old_check_found_none(evidence):
    """The old list-time check's line that it found no healthy Source, from a build before the Play-time check (#190),
    or None."""
    if any(s.get('step') == 'play_check' for s in evidence.steps):
        return None
    return next((line for line in evidence.kf_lines if SMART_NONE in line), None)


@clue('played-source-unchecked', 'Was the Source that failed handed to AltMount with no health check of its own?')
def played_source_unchecked(evidence, failure):
    release = failure.get('release')
    own = _check_lines(evidence, release)
    if own:
        return NO, [step_text(s) for s in own]
    if any(s.get('step') == 'play_check' for s in evidence.steps):
        return YES, [f'no play_check line for {release}, among the play\'s '
                     f"{sum(1 for s in evidence.steps if s.get('step') == 'play_check')} play_check lines"]
    none = _old_check_found_none(evidence)
    if none:  # the old check kept every Source it had not checked once it found none healthy (#190)
        return YES, [none, f'no check line names {release}']
    return CANT, ['this build writes no play_check lines, and its list-time check does not say which Sources it checked']


@clue('altmount-fast-fail-refused', 'Did AltMount refuse the Source at its fast-fail segment check?')
def altmount_fast_fail_refused(evidence, failure):
    return _altmount_said(evidence, failure, r'fast-fail segment check failed', 'its fast-fail segment check failed')


@clue('check-passed-source', 'Did the health check pass the Source before AltMount refused it?')
def check_passed_source(evidence, failure):
    release = failure.get('release')
    own = _check_lines(evidence, release)
    if own:
        return (YES if any(s.get('ok') for s in own) else NO), [step_text(s) for s in own]
    if any(s.get('step') == 'play_check' for s in evidence.steps):
        return NO, [f'no play_check line for {release}: it was not checked']
    none = _old_check_found_none(evidence)
    if none:
        return NO, [none]
    return CANT, ['this build writes no play_check lines, and its list-time check does not say which Sources it passed']


# A file AltMount drops for an article it cannot get (#287, Case logs check-miss-import-wait-f6344f68 and -799ae47c): its
# early fast-fail segment check fails on it (then a RAR set it belongs to is excluded whole), or the 430 of its last
# article leaves it unsized (then a split 7z is opened without it, and its header cannot be read).
DROPPED = (re.compile(r'early fast-fail segment check error".*?\bfile=(?:"((?:[^"\\]|\\.)*)"|(\S+))'),
           re.compile(r'normalize segment sizes for \\?"([^"\\]+)\\?".*?nntp: 430\b'))
EPISODE_TAGS = re.compile(r'(?i)(?<![a-z0-9])(?:s(\d{1,2})[ ._-]?e(\d{1,4})|s(\d{2})(\d{2})|(\d{1,2})x(\d{2,4}))(?![0-9])')


def _dropped_file(line):
    for pattern in DROPPED:
        m = pattern.search(line)
        if m:
            return re.sub(r'\\(.)', r'\1', next(g for g in m.groups() if g))
    return None


def _other_episode(name, title):
    """True when the file `name` is named as an episode, and not the drawn one (`title` an episode's draw): a pack's
    other episodes, which AltMount may drop with nothing lost (S04E08, The Wire's S0408, 4x08)."""
    import quickcheck  # the judge's own reading of an episode label (it imports this module)
    m = quickcheck.EPISODE_LABEL.match(title[2]) if title and title[0] == 'series' else None
    if not m:
        return False
    tags = {tuple(int(g) for g in t if g) for t in EPISODE_TAGS.findall(name)}
    return bool(tags) and (int(m.group(2)), int(m.group(3))) not in tags


def _source_file_names(evidence, release):
    """The file names the Source's kept NZBs list (as the indexer posted it, and AltMount's copy of its failed import,
    unscrambled), or None when no NZB of it is kept."""
    try:
        bodies = [evidence.nzb(release)]
    except OSError:  # evidence.json names an NZB the folder no longer keeps (a capture cut without it)
        bodies = []
    bodies += [_read_kept(evidence, a['nzb']) for a in evidence.meta.get('altmount_nzbs') or []
               if a.get('nzb') and _nzb_of(release).fullmatch(os.path.basename(a.get('from') or ''))]
    bodies = [b for b in bodies if b]
    return {name for b in bodies for name, _ in nzb_files(b)} if bodies else None


def _read_kept(evidence, path):
    try:
        with open(os.path.join(evidence.folder, path), 'rb') as f:
            return f.read()
    except OSError:
        return None


@clue('altmount-dropped-damaged-file', "Did AltMount drop a file of the Source (par2 left out) for an article it could "
      'not get: its early fast-fail segment check failed on the file, or the 430 of its last article left it unsized?')
def altmount_dropped_damaged_file(evidence, failure):
    """The damaged post of Casebook damaged-post-past-check-sample, told by AltMount in other words than its fast-fail
    refusal (#287): a part dropped at the early fast-fail check (The Lion King, 4K4U: its RAR set then excluded whole,
    only a .txt left, refused for its extension; Pan's Labyrinth, FraMeSToR: .7z.070 and .7z.076, before the whole
    import was refused), or a split 7z opened without the part whose last article answered 430 (Monty Python,
    FraMeSToR: `failed to open password-protected 7zip archive ... unexpected EOF`). A file whose loss breaks nothing is
    not counted: a par2 file, and for an episode a pack's other episodes (The Wire's S0408 when S04E07 was drawn).
    The early-check line names the file only, so a file is tied to the Source by the Source's kept NZBs when there are
    any (another Source prepared at the same moment may drop one), and by time alone, said in a fact, when there are
    none."""
    release = failure.get('release')
    if not release:
        return CANT, ['the failure names no Source, so no AltMount import is tied to it']
    lines = altmount_lines(evidence, release)
    if lines is None:
        return CANT, [f'{release} has no prepare step, so AltMount was not handed it']
    if not lines:
        return CANT, [f"AltMount's log has no line while {release} was prepared"]
    dropped = [(line, name) for line, name in ((line, _dropped_file(line)) for line in lines) if name]
    own = _source_file_names(evidence, release)
    title = _drawn(evidence)
    said, harmless, foreign = [], 0, 0
    for line, name in dropped:
        if own is not None and name not in own:
            foreign += 1
        elif _par2(name) or _other_episode(name, title):
            harmless += 1
        else:
            said.append(line)
    if said:
        tie = [] if own is not None else [f'no NZB of {release} is kept: the dropped file is tied to it by time only']
        return YES, said[:3] + tie
    notes = [f'{harmless} par2 or other-episode files dropped, which breaks nothing'] if harmless else []
    notes += [f'{foreign} dropped files not in its NZB, so another Source\'s'] if foreign else []
    return NO, [f"none of AltMount's {len(lines)} lines while the Source was prepared names a dropped file of it whose "
                'loss matters' + (f" ({'; '.join(notes)})" if notes else '')]


PRESS = '/stream hit'
CUT_GAP_S = 2  # how soon after the press's /stream hit the visit ended, for a copy cut there to be a read too early


@clue('log-cut-at-press', "Was Codename: Kaiju's log copied before it held the press's played line (video came, and the copy "
      'ends at the /stream hit)?')
def log_cut_at_press(evidence, failure):
    """A race of the check (#287): KaijuFlow writes its played line just before it serves, but Docker stores a line a few
    ms after it is written, and the check reads the log right after its 64 KiB read. A copy read in that gap ends at the
    press's /stream hit: no line stamped after it, the visit's end a moment later. A copy that goes on past the press
    was not cut there."""
    played = [s for s in evidence.steps if s.get('step') == 'played']
    if played:
        return NO, [step_text(played[-1])]
    outcome = evidence.meta.get('outcome') or {}
    if not outcome.get('video'):
        return CANT, ['no video came, so no played line was due']
    hits = [line for line in evidence.kf_lines if PRESS in line and _ts(line)]
    if not hits:
        return CANT, ["Codename: Kaiju's log holds no /stream hit: the press is not in the copy"]
    hit = hits[-1]
    at = _ts(hit)
    after = [line for line in evidence.kf_lines if (_ts(line) or at) > at]
    if after:
        return NO, [hit, after[-1]]
    try:
        end = br.parse_ts(evidence.meta['t_end'])
    except (KeyError, TypeError, ValueError):
        return CANT, [hit, 'the evidence names no end of the visit (t_end)']
    gap_ms = round((end - at).total_seconds() * 1000)
    facts = [hit, f'no Codename: Kaiju line is stamped after it; the visit ended (t_end {evidence.meta["t_end"]}) {gap_ms} ms '
                  'after it']
    if 0 <= gap_ms <= CUT_GAP_S * 1000:
        return YES, facts
    return CANT, facts


def _played(evidence):
    """The play's first played line, the one the judge reads (quickcheck.judge), or None."""
    return next((s for s in evidence.steps if s.get('step') == 'played'), None)


def _drawn(evidence):
    """The drawn title, [type, id, label, kind, date], or None."""
    title = evidence.meta.get('title')
    return title if isinstance(title, list) and len(title) == 5 else None


# The Lobby's line for a press it serves, with the press's session key (src/play/streamHandler.ts, logLobbyServe): the
# first `serving the Play entry's result for <key>`, a repeat `cached resolve served (sk=<key>)`.
LOBBY_KEY = re.compile(r"Lobby: (?:serving the Play entry's result for |cached resolve served \(sk=)([^\s)]+)")
LOBBY_GAP_S = 0.02  # how soon after its Lobby line a played line is written, for the two to be one serve: at most 6 ms
# in the real logs of 2026-11 to 2026-12 (197 pairs)
Serve = collections.namedtuple('Serve', 'lobby key line step')  # a played line, its step, and its Lobby line and key


def _played_serves(lines):
    """[Serve] for each played line of Codename: Kaiju's log (`lines`, in order). Codename: Kaiju writes the Lobby line,
    then at once the played line, for one serve (streamHandler.ts); each is held back on its own for 15 s, so a played
    line may come with no Lobby line. A played line is tied to the Lobby line just before it, with no other played line
    between and at most LOBBY_GAP_S before it; each Lobby line to one played line. Any other is tied to none (lobby and
    key None)."""
    out, lobby = [], None
    for line in lines:
        m = LOBBY_KEY.search(line)
        if m:
            lobby = (line, m.group(1), _ts(line))
            continue
        step = next(iter(br.parse_step_lines(line)), None)
        if not step or step.get('step') != 'played':
            continue
        at = _ts(line)
        near = lobby and at and lobby[2] and 0 <= (at - lobby[2]).total_seconds() <= LOBBY_GAP_S
        out.append(Serve(lobby[0], lobby[1], line, step) if near else Serve(None, None, line, step))
        lobby = None  # used, or too old to be this line's: the next played line needs a Lobby line of its own
    return out


@clue('played-line-of-another-title', "Is the played line the check judged another title's: was it written just after "
      "a Lobby line that serves another title's session key?")
def played_line_of_another_title(evidence, failure):
    """A fault of the check (#287): when two videos run at once (the full check's Stress & lag scene, #1009), the long
    film's player asks again about every 15 s, and each time Codename: Kaiju writes a Lobby line with that film's session
    key and a played line, which names no title's id. One written in the 1 s before the second film's visit began falls
    in the window the check reads (brainrun.collect_check_visit), and quickcheck.visit_steps keeps it, since that film
    had no play_check line in the window (#1006). The judge then reads the other film's release as this title's (Tenet,
    2026-12-19). The line judged is the first played line of the release the check judged (the outcome's `release`):
    visit_steps may have left out an earlier played line of another title. It is tied to its title by the Lobby line
    written just before it (_played_serves)."""
    release = (evidence.meta.get('outcome') or {}).get('release')
    if not release:
        return CANT, ['the check judged no release played']
    title_part = session_key_title_part(evidence)
    if title_part is None:
        return CANT, ['the evidence names no title, so no session key can be told as its own']
    serves = _played_serves(evidence.kf_lines)
    at = next((i for i, s in enumerate(serves) if s.step.get('title') == release), None)
    if at is None:
        return CANT, [f"Codename: Kaiju's log holds no played line of {release}, the release the check judged"]
    judged = serves[at]
    if judged.key is None:
        return CANT, [judged.line, 'no Lobby line was written just before it, so it is tied to no title']
    if judged.key.endswith(title_part):
        return NO, [judged.lobby, judged.line]
    own = next((s for s in serves[at + 1:] if s.key and s.key.endswith(title_part)), None)
    return YES, [judged.lobby, judged.line] + ([own.lobby, own.line] if own else
                                               [f'no played line after it follows a Lobby line of this title (…{title_part})'])


@clue('own-played-line-names-title', "Does this title's own played line, the first written just after a Lobby line "
      "serving its session key, name the drawn title by the check's title rule?")
def own_played_line_names_title(evidence, failure):
    """What Codename: Kaiju played for this title itself, whatever played line the check judged (#287): the first played
    line tied to a Lobby line with this title's session key (_played_serves), judged by the check's title rule
    (quickcheck.right_title) on the label's name and the names Codename: Kaiju searched by. With
    played-line-of-another-title it tells the check's misreading (yes: the right title played) from Codename: Kaiju's
    own wrong title (no). A right release named only by another name answers no: the safe side, it never puts a real
    wrong title on the check."""
    import quickcheck  # the judge's own title rule (it imports this module)
    title, title_part = _drawn(evidence), session_key_title_part(evidence)
    if title is None or title_part is None:
        return CANT, ['the evidence names no title, so no session key can be told as its own']
    own = next((s for s in _played_serves(evidence.kf_lines) if s.key and s.key.endswith(title_part)), None)
    if own is None:
        return CANT, [f'no played line follows a Lobby line of this title (…{title_part})']
    name = own.step.get('title') or ''
    ok, why = quickcheck.right_title(name, title, searched_names(evidence.steps) or ())
    return (YES, [own.lobby, own.line]) if ok else (NO, [own.lobby, own.line, why])


def searched_names(steps):
    """The other names of the title the play's search line (among `steps`) says KaijuFlow searched by (`other_names`,
    each a name or {name, from, ask}; only `asked` and `short` ones are searched by, a `proof` one is kept for Search
    Flow's proof only), in order, or None when no search line carries the field (a build before it). The check's title
    rule tries them too (quickcheck.judge, #611)."""
    lines = [s for s in steps if s.get('step') == 'search' and 'other_names' in s]
    if not lines:
        return None
    out = []
    for s in lines:
        for n in s.get('other_names') or []:
            if isinstance(n, dict) and n.get('ask') not in ('asked', 'short'):
                continue
            name = n.get('name') if isinstance(n, dict) else n
            if name and name not in out:
                out.append(name)
    return out


def _played_text(played):
    return step_text(played) + ''.join(f', {k}={played[k]}' for k in ('flow', 'proof', 'video') if k in played)


@clue('right-by-search-name', 'Does the played release fit the drawn title only by another name Codename: Kaiju searched the '
      "title by (its search line's other_names), which the check's title rule did not try before #611?")
def right_by_search_name(evidence, failure):
    """A false wrong title of the check (#287, Case log wrong-title-first-byte-6f7606e1): before #611 the judge tried the
    label's name and TMDB's other names (quickcheck.right_title, names()), not the names KaijuFlow searched by, such as
    TVDB's short name `Jimmy Fallon` for The Tonight Show Starring Jimmy Fallon. Yes when the label's name does not fit
    the played release and one of the play's searched names does (with the drawn episode or air date, by the same rule);
    no when the label's name fits it, or no searched name does."""
    import quickcheck  # the judge's own title rule (it imports this module)
    played, title = _played(evidence), _drawn(evidence)
    if played is None:
        return CANT, ['no played line: no release played to judge']
    if title is None:
        return CANT, [_played_text(played), 'the evidence names no drawn title']
    ok, why = quickcheck.right_title(played['title'], title)
    if ok:
        return NO, [_played_text(played), f'the label\'s own name fits it: "{title[2]}"']
    names = searched_names(evidence.steps)
    if names is None:
        return CANT, [_played_text(played), f"the label's name does not fit it ({why}), and no search line names the "
                                            'other names Codename: Kaiju searched by (a build before other_names)']
    fits = [n for n in names if quickcheck.right_title(played['title'], title, [n])[0]]
    if fits:
        return YES, [_played_text(played), f"the label's name does not fit it ({why})",
                     f"it fits by a name Codename: Kaiju searched by: {', '.join(fits)}"]
    return NO, [_played_text(played), f"neither the label's name ({why}) nor a name Codename: Kaiju searched by "
                                      f"({', '.join(names) or 'none'}) fits it"]


def proof_names(steps):
    """The other names the play's search line (among `steps`) says Codename: Kaiju held for proof only (`other_names`
    entries with `ask` `proof`: Search Flow tries them on a release, the search never asks them), in order, less any it
    also searched by and TMDB's (`from` `tmdb`: the check's rule tries TMDB's other names itself); None when no search
    line carries the field."""
    searched = searched_names(steps)
    if searched is None:
        return None
    out = []
    for s in steps:
        if s.get('step') != 'search':
            continue
        for n in s.get('other_names') or []:
            if (isinstance(n, dict) and n.get('ask') == 'proof' and n.get('from') != 'tmdb' and n.get('name')
                    and n['name'] not in searched + out):
                out.append(n['name'])
    return out


def _starts_a_longer_name(name, names):
    """Whether some spelling of `name`'s words is the start, and only the start, of another of `names`' (by
    quickcheck.name_words): `Crayon Shin-chan` of `Crayon Shin-chan: Action Kamen vs Haigure Maou`, a franchise's name,
    and `Crayon Shinchan` too, the same letters split into words otherwise. A longer name may go on in another script
    (`Crayon Shin-chan アクション仮面`), which name_words leaves out: such a name is longer than its words, its own too.
    For a mixed-script name, compare its NFKC whole words so a short mixed-script franchise prefix still guards against
    a longer mixed-script title without self-matching (#1212)."""
    import namefold
    import quickcheck
    if namefold.has_other_script(name):
        whole = namefold._whole_words(name)
        return bool(whole) and any(
            namefold._whole_words(other).startswith(whole + ' ') for other in names
        )
    own = {''.join(w) for w in quickcheck.name_words(name)}
    return any(''.join(o[:n]) in own for other in names for o in quickcheck.name_words(other)
               for n in range(1, len(o) + _ends_in_another_script(other)))


def _ends_in_another_script(name):
    """Whether a name's last letter is not a Latin one."""
    last = next((c for c in reversed(name) if c.isalpha()), 'a')
    return not unicodedata.name(last, '').startswith(('LATIN', 'FULLWIDTH LATIN'))


def proof_names_fitting(release, title, steps, more=()):
    """(fits, franchise): the proof-only names (proof_names of `steps`) by which `release` is the drawn `title`, by the
    check's title rule, year or episode included; `franchise` those that are only the start of a longer name of the title
    (its label, any other name the search lines hold, TMDB's too, or one of `more`), which the franchise's other films
    fit as well, so they tie the release to nothing. That is half the rule: a name in `fits` counts only for a release an
    ID search of the drawn title found, which each caller asks of quickcheck.id_ways_with. The callers are the Clue
    right-by-proof-name and quickcheck.judge (#1088)."""
    import quickcheck
    fitting = [n for n in proof_names(steps) or [] if quickcheck.right_title(release, title, [n])[0]]
    held = [n.get('name') if isinstance(n, dict) else n for s in steps if s.get('step') == 'search'
            for n in s.get('other_names') or []]
    every = [title[2], *(n for n in held if n), *more]
    franchise = [n for n in fitting if _starts_a_longer_name(n, every)]
    return [n for n in fitting if n not in franchise], franchise


@clue('right-by-proof-name', 'Does the played release fit the drawn title only by another name Codename: Kaiju held for '
      "proof only (its search line's other_names, ask proof), which the check's title rule did not try before #1088?")
def right_by_proof_name(evidence, failure):
    """A false wrong title of the check (#287, Case log wrong-title-first-byte-0ce8b70a, Crayon Shinchan the Movie: Action
    Kamen VS Leotard Devil): before #1088 the judge tried the label's name, TMDB's other names and the names Codename:
    Kaiju searched by (#611), not the ones it held for proof only, such as manami's `Crayon Shin-chan: Action Kamen vs Haigure Maou`,
    which Search Flow made the release sure by. Yes when neither the label's name nor a searched name fits the played
    release, a proof-only name does (by the same rule, year or episode included), and an ID search of the drawn title
    listed it: Search never asks a proof-only name, and one alone is too weak to clear the check (a short franchise name
    fits the next film too, #1086's review). A proof-only name that is only the start of another of the title's names
    (a franchise's name: `Crayon Shin-chan`) does not count, since an indexer can file the franchise's next film under
    the drawn one's id (#1087's review). No when the label's name or a searched name fits it (right-by-search-name's
    question), no proof-only name does or only a franchise's does, or no ID search listed it."""
    import quickcheck  # the judge's own title rule (it imports this module)
    played, title = _played(evidence), _drawn(evidence)
    if played is None:
        return CANT, ['no played line: no release played to judge']
    if title is None:
        return CANT, [_played_text(played), 'the evidence names no drawn title']
    ok, why = quickcheck.right_title(played['title'], title)
    if ok:
        return NO, [_played_text(played), f'the label\'s own name fits it: "{title[2]}"']
    proof = proof_names(evidence.steps)
    if proof is None:
        return CANT, [_played_text(played), f"the label's name does not fit it ({why}), and no search line names the "
                                            'other names Codename: Kaiju held (a build before other_names)']
    searched = [n for n in searched_names(evidence.steps) if quickcheck.right_title(played['title'], title, [n])[0]]
    if searched:
        return NO, [_played_text(played), f"it fits by a name Codename: Kaiju searched by: {', '.join(searched)}"]
    fits, franchise = proof_names_fitting(played['title'], title, evidence.steps)
    if franchise and not fits:
        return NO, [_played_text(played), f"it fits by a name Codename: Kaiju held for proof only: {', '.join(franchise)}",
                    'but that name names only the start of a longer name of the title (a franchise\'s name, which its other '
                    'films fit too), so it does not tie the release to this film']
    if not fits:
        held = br.plural(len(proof), 'proof-only name') if proof else 'none for proof only'
        return NO, [_played_text(played), f"neither the label's name ({why}) nor a name Codename: Kaiju held ({held} "
                                          'among them) fits it']
    ways = quickcheck.found_by_way(evidence.steps, title[1], '1970-01-01T00:00:00.000Z')  # the evidence holds this play only
    by_id = quickcheck.id_ways_with({'steps': evidence.steps, 'ways': ways}, played['title'])
    fit = f"it fits by a name Codename: Kaiju held for proof only: {', '.join(fits)}"
    if not by_id:
        return NO, [_played_text(played), fit, 'but no ID search of the drawn title listed it, so a proof-only name is '
                                               'all that ties it to the title']
    return YES, [_played_text(played), f"neither the label's name ({why}) nor a name Codename: Kaiju searched by fits it",
                 f"an ID search of the drawn title listed it ({', '.join(by_id)})", fit]


@clue('played-maybe-is-the-film', 'Is the played release a film Codename: Kaiju kept as maybe, and does the yearless film rule '
      '(release_of) say it is the drawn film?')
def played_maybe_is_the_film(evidence, failure):
    """A false wrong title of the check before #359 (Case log wrong-title-first-byte-6f7606e1, Battle Through the
    Heavens): anime groups name a film without its year and in their own words, so the strict title rule fails it, while
    Search Flow kept it as maybe by its yearless film rule (`yearlessFilmMatch`, its copy release_of here). The judge has
    passed such a play since #359. Yes when the drawn title is a film, the played line says flow maybe and release_of
    passes the release by the label's name and the names KaijuFlow searched by; no for an episode, a sure or dropped
    flow, or a release the rule does not pass. Since #359 the judge makes this same pass by TMDB's names, so on a later
    build a yes on a wrong title means only that the names KaijuFlow searched by pass it where TMDB's did not."""
    played, title = _played(evidence), _drawn(evidence)
    if played is None:
        return CANT, ['no played line: no release played to judge']
    if title is None:
        return CANT, [_played_text(played), 'the evidence names no drawn title']
    if title[0] != 'movie':
        return NO, [_played_text(played), f'the drawn title is a {title[0]}, not a film']
    if 'flow' not in played:
        return CANT, [_played_text(played), 'the played line names no flow (a build before it)']
    if played['flow'] != 'maybe':
        return NO, [_played_text(played), f"Codename: Kaiju kept it as {played['flow']}, not maybe"]
    ok, why = release_of(played['title'], title[2], [title[2], *(searched_names(evidence.steps) or [])], (title[4] or '')[:4])
    if ok:
        return YES, [_played_text(played), f'the yearless film rule says it is "{title[2]}"']
    return NO, [_played_text(played), f'the yearless film rule does not pass it: {why}']


def _shows_named(evidence, release):
    """[(indexer slug, show)] each indexer's kept answers (answers/<slug>/) give for `release` as its `tvtitle`."""
    root, out = os.path.join(evidence.folder, 'answers'), []
    for slug in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        folder = os.path.join(root, slug)
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if name.endswith('.body'):
                with open(os.path.join(folder, name), 'rb') as f:
                    out += [(slug, h['show']) for h in hits(f.read()) if h['title'] == release and h['show']]
    return list(dict.fromkeys(out))


def _kept_by(evidence, release):
    """[(indexer, way, why)] of each search line that kept `release` (any flow but dropped)."""
    return [(s.get('source'), s['way'], r.get('why') or '') for s in evidence.steps if s.get('step') == 'search' and s.get('way')
            for r in s.get('results') or [] if r.get('release') == release and r.get('flow') != 'dropped']


def _odd_name(kept):
    """Whether only ID searches kept a release and its name fits none of the title's names, not even by the loose rule:
    Search Flow's odd name (GLOSSARY, `isOddName`)."""
    return all(way.startswith('id') and 'the loose rule does not fit it either' in why for _, way, why in kept)


def _played_odd_name(evidence):
    """The gate of the Clues on an episode that played as an odd name: (answer, facts) when the play is not one, else
    (None, facts, played line, drawn title). Not one: no played line or drawn title (can't tell), a film, a sure Source,
    a release or video the check's own rule passes, or one a name search kept too (no)."""
    import quickcheck  # the judge's own title rule (it imports this module)
    played, title = _played(evidence), _drawn(evidence)
    if played is None:
        return CANT, ['no played line: no release played to judge']
    facts = [_played_text(played)]
    if title is None:
        return CANT, facts + ['the evidence names no drawn title']
    if title[0] != 'series':
        return NO, facts + [f'the drawn title is a {title[0]}, not an episode']
    if 'flow' not in played:
        return CANT, facts + ['the played line names no flow (a build before it)']
    if played['flow'] != 'maybe':
        return NO, facts + [f"Codename: Kaiju kept it as {played['flow']}, not maybe"]
    searched = searched_names(evidence.steps) or []
    fits = next((n for n in (played['title'], played.get('video')) if n and quickcheck.right_title(n, title, searched)[0]), None)
    if fits:
        return NO, facts + [f'it fits the drawn title: {fits}']
    kept = _kept_by(evidence, played['title'])
    if not kept:
        return CANT, facts + ['no search line names it as kept']
    facts += [f'kept by {source} {way}: {why}' for source, way, why in kept]
    if not _odd_name(kept):
        return NO, facts + ['a name search kept it too, or its name fits the title\'s by the loose rule: no odd name']
    return None, facts, played, title


# Shows looked up by hand on TVDB and found to be another show than the drawn one whose name theirs holds: {(the drawn
# show's IMDb ID, the other show's name as name_norm writes it): what TVDB says}. A release name cannot tell another show
# from a subtitle of the drawn one, so only a pair in here gets played-id-find-of-longer-named-show's yes.
OTHER_SHOWS = {
    ('tt0096555', 'casualty1900s'): 'Casualty 1900s is TVDB 99341 (2008), Casualty is TVDB 71756 (1986)',
}


@clue('played-id-find-of-longer-named-show', 'Is the played release an episode only an ID search kept, as a maybe neither '
      'name rule fits, and is the show an indexer names for it known from TVDB to be another than the drawn one?')
def played_id_find_of_longer_named_show(evidence, failure):
    """A real wrong title (#287, Case log wrong-title-first-byte-ae394b9f): DrunkenSlug files Casualty 1900s (2008) under
    Casualty (1986)'s IDs, and no name rule drops an ID find (Search Flow), so with nothing sure on the list it played.
    Yes when the played line says maybe, only ID searches kept the release, and the show the indexers' kept answers name
    for it (`tvtitle`) is in OTHER_SHOWS for the drawn show. No when the release or its video fits the drawn title by the
    check's own rule, a name search or a name rule kept it too, or every `tvtitle` is a name of the drawn show. Can't tell
    when no kept answer names its show, the indexers disagree, or nobody has looked the show up: an indexer reads
    `tvtitle` from the release name, so a subtitle of the drawn show looks the same."""
    import quickcheck  # the judge's episode label (it imports this module)
    gate = _played_odd_name(evidence)
    if gate[0] is not None:
        return gate
    _, facts, played, title = gate
    shows = _shows_named(evidence, played['title'])
    if not shows:
        return CANT, facts + ["no kept answer of the play's searches names its show (tvtitle)"]
    label = quickcheck.EPISODE_LABEL.match(title[2])
    name = label.group(1) if label else title[2]
    facts += [f'{slug} gives its show as "{show}", the drawn show is "{name}"' for slug, show in shows]
    own = {name_norm(n) for n in [name, *(searched_names(evidence.steps) or [])]} - {''}  # '' has no Latin letter or digit
    others = [show for _, show in shows if name_norm(show) not in own]
    if not others:
        return NO, facts + ['every indexer that names its show gives a name of the drawn one']
    if len(others) < len(shows):
        return CANT, facts + ['the indexers disagree on its show']
    known = [OTHER_SHOWS.get((title[1].split(':')[0], name_norm(show))) for show in others]
    if all(known):
        return YES, facts + list(dict.fromkeys(known))
    return CANT, facts + ['not looked up yet: TVDB or TMDB says whether that is another show or a subtitle of the drawn one '
                          '(another show goes into OTHER_SHOWS)']


DATE_WORDS = re.compile(r'((?:19|20)\d\d)\.(0[1-9]|1[0-2])\.(0[1-9]|[12]\d|3[01])$')
COMPACT_DATE = re.compile(r'((?:19|20)\d\d)(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$')


def _dates_named(name):
    """The dates (datetime.date) a name holds: three words in a row, year, month and day (`2013.09.04`), or one word
    (`20130904`). Not episode_item._dated, which reads a date at the spot after the show's name, and an odd name has
    none."""
    w, out = words(name), []
    for i in range(len(w)):
        m = COMPACT_DATE.match(w[i]) or DATE_WORDS.match('.'.join(w[i:i + 3]))
        if m:
            try:
                out.append(datetime.date(int(m[1]), int(m[2]), int(m[3])))
            except ValueError:
                pass
    return out


@clue('played-id-find-dated-otherwise', "Is the played release an episode that played as an odd name (only ID searches "
      "kept it, its name fits none of the title's) whose name dates it to one night, more than a day from the drawn "
      "episode's air date?")
def played_id_find_dated_otherwise(evidence, failure):
    """A real wrong title (#287, Case log wrong-title-first-byte-6f7606e1, occurrence 4): DrunkenSlug files The Late Late
    Show with Craig Ferguson's 2013-09-04 show (TMDB's S10E03) as S10E01 under the show's IDs, the draw (TMDB) puts S10E01
    on 2013-09-02, and Search Flow keeps an odd name, so another night's show played. A daily show's release is dated by
    its night, so one date more than a day from the drawn air date is another episode (a day is left for time zones).
    Yes when the drawn title is an episode with an air date, it played as an odd name kept as maybe, its name holds one
    date and no season or episode marker, and neither that date nor any its video names is within a day of the air date.
    No for a film, a sure Source, a release the check's own rule passes, one a name search kept, a name with no date,
    more than one date (a range, a pack) or an episode marker, or a date of the release or its video within a day. Can't
    tell when the draw has no air date or no search line names it kept."""
    import quickcheck  # the episode markers of the judge's own title rule
    gate = _played_odd_name(evidence)
    if gate[0] is not None:
        return gate
    _, facts, played, title = gate
    try:
        aired = datetime.date.fromisoformat(title[4] or '')
    except ValueError:
        return CANT, facts + [f'the draw gives the episode no air date ({title[4]})']
    episodes, seasons = quickcheck._markers(quickcheck.words(played['title']))
    if episodes or seasons:
        return NO, facts + ['its name gives a season or episode marker, so its date is not its only number']
    dates = _dates_named(played['title'])
    if not dates:
        return NO, facts + [f'its name holds no date; the drawn episode aired {aired}']
    if len(set(dates)) > 1:
        return NO, facts + [f"its name holds {len(set(dates))} dates, a range or a pack, not one night's show"]
    near = [d for d in dates + _dates_named(played.get('video') or '') if abs((d - aired).days) <= 1]
    if near:
        return NO, facts + [f'it or its video is dated {near[0]}, within a day of the drawn air date {aired}']
    return YES, facts + [f'its name dates it {dates[0]}, the drawn episode aired {aired}: another night\'s show']


@clue('played-name-mis-encoded', "Does the played release fit the drawn title only by a Latin name of the title whose UTF-8 "
      "was read as Windows-1252 or Latin-1 (Kuruluş as KuruluÅŸ, KuruluAY), which the check's title rule did not read "
      "before #776?")
def played_name_mis_encoded(evidence, failure):
    """A false wrong title of the check before #776 (#287, Case log wrong-title-stream-end-914d833e): a poster wrote the
    show's native name Kuruluş Osman in UTF-8 that was then read as Windows-1252, and with its accents off the release is
    named `KuruluAY.Osman.S06E30...`. The indexer gave it for the drawn show's own TVDB id, but the check's title rule
    read `kuruluay`, not `kurulus`, and failed it. Since #776 the rule reads a name's mis-decoded spellings too
    (namefold.spellings, Latin names only), so this Clue asks what the rule before it could not see. Yes when the
    release fits the drawn title by the label's name, a name KaijuFlow searched by or a native one (the rule as it is,
    with the drawn episode, air date or year), and no plain spelling of any of them (namefold.plain_spellings) is in its
    name: it fits only mis-decoded. No when it does not fit, or a plain spelling of a name is in it."""
    import namefold
    import quickcheck  # the judge's own title rule (it imports this module)
    played, title = _played(evidence), _drawn(evidence)
    if played is None:
        return CANT, ['no played line: no release played to judge']
    facts = [_played_text(played)]
    if title is None:
        return CANT, facts + ['the evidence names no drawn title']
    label = quickcheck.EPISODE_LABEL.match(title[2]) if title[0] == 'series' else None
    names = list(dict.fromkeys([label.group(1) if label else title[2], *(searched_names(evidence.steps) or []),
                                *(native_names(evidence) or [])]))
    ok, why = quickcheck.right_title(played['title'], title, names)
    if not ok:
        return NO, facts + [f"it does not fit the drawn title by any spelling of its names ({why})"]
    rel, gap = quickcheck.words(played['title']), quickcheck._gaps(played['title'])

    def held(spelling):
        return bool(quickcheck._places(rel, re.findall(r'[a-z0-9]+', spelling), gap))
    plain = [(n, s) for n in names if not namefold.is_leftover_only(n, played['title'])
             for s in namefold.plain_spellings(n) if held(s)]
    if plain:
        return NO, facts + [f'it holds "{n}" as spelt plain: "{s}"' for n, s in plain]
    mis = [(n, s) for n in names for s in namefold.spellings(n) if s not in namefold.plain_spellings(n) and held(s)]
    return YES, facts + [f'it fits only by "{n}" mis-decoded: "{s}"' for n, s in mis]


SHORT_COUNT = re.compile(r'only (\d+) of (\d+) Sources were checked')


@clue('sources-counted-by-name', 'Did the check say fewer Sources were checked than Codename: Kaiju checked, because Sources of '
      'one release name were counted as one?')
def sources_counted_by_name(evidence, failure):
    """A miscount of the check (#287): `quickcheck.judge` counts the checked Sources by distinct release name, so two
    Sources of one name (two NZBs, two play_check lines) count as one, and a play whose every Source failed its check is
    told as a fail, `only 1 of 2 Sources were checked`, not as nothing to play."""
    outcome = evidence.meta.get('outcome') or {}
    why = outcome.get('why')
    if why is None:
        return CANT, ['the evidence holds no outcome of the check']
    m = SHORT_COUNT.search(why)
    if not m:
        return NO, [f'the check claims no short count: {why}']
    looked, total = int(m.group(1)), int(m.group(2))
    checked = outcome.get('checked') or []
    lines = [s for s in evidence.steps if s.get('step') == 'play_check']
    facts = [f'the check says: {why}', f"its outcome lists {len(checked)} checked Source(s) of "
             f"{len({c.get('release') for c in checked})} release name(s); Codename: Kaiju wrote {len(lines)} play_check "
             f'line(s)'] + [step_text(s) for s in lines]
    if len(checked) >= total > looked and len(lines) >= total:
        return YES, facts
    return NO, facts
GRAB = re.compile(r'Downloading NZB from indexer: (\S+)')
STANDIN_LINK = re.compile(r'^https?://[^/\s]+/[A-Za-z0-9_-]+/nzb/')  # the stand-in's own link shape (indexer_standin)
BAD_KEY = 'Incorrect user credentials'
# A line of one play: the Play entry's paths bracket its session key (`▶️ Play entry [<session key>] …`,
# src/play/playEntry.ts); the user-pick path writes none on its lines, and its request's line before them names it
# (`🎯 User-pick attempt: sk=<session key>, …`, src/play/streamHandler.ts; older builds `userPickFallback=…, sk=…`).
SESSION_KEY = re.compile(r'\[([^\]\s:]+:[a-z]+:[^\]\s]*)\]')
USER_PICK_KEY = re.compile(r'User-pick attempt: .*?\bsk=([^,\s]+)')


def session_key_title_part(evidence):
    """The title's part of the session key of an evidence folder's play (common.session_key_title_part), or None when
    evidence.json names no title."""
    title_type, vid = evidence.title_type, evidence.meta.get('id')
    return common.session_key_title_part(title_type, vid) if title_type and vid else None


def own_lines(lines, title_part):
    """The lines of KaijuFlow's log (`lines`, in order) of the title whose session key ends `title_part` (#533): a line
    by its bracketed session key, a line with none by the session key of the latest user-pick line before it, and a line
    with neither belongs to no play. Another title's lines, browsed just before, can fall inside the window."""
    out, picked = [], None
    for line in lines:
        pick = USER_PICK_KEY.search(line)
        if pick:
            picked = pick.group(1)
            continue
        m = SESSION_KEY.search(line)
        key = m.group(1) if m else picked
        if key and key.endswith(title_part):
            out.append(line)
    return out


def title_lines(evidence):
    """(the title's part of the session key, this title's lines of KaijuFlow's log by own_lines), or (None, []) when
    evidence.json names no title."""
    title_part = session_key_title_part(evidence)
    return (title_part, own_lines(evidence.kf_lines, title_part)) if title_part else (None, [])


@clue('grab-past-standin', 'Did Codename: Kaiju fetch an NZB from the real indexer, past the stand-in, and the indexer refuse '
      'the key the link carried?')
def grab_past_standin(evidence, failure):
    """A fault of the test machine (#287): the stand-in points every NZB link of an answer back at itself
    (`http://<host>:<port>/<indexer>/nzb/<token>`) only when the link is on its key file's host for that indexer, and it
    scrubs the key out of every answer. A link on another host (the key file names `api.` while the answers link to the
    bare domain) goes out as the indexer wrote it with `***` as its key, so KaijuFlow fetches the real indexer and is
    refused for its credentials. Only this title's grab and refusal lines are read, by their session key (own_lines,
    #533): another title's, browsed just before, can fall inside the window."""
    title_part, mine = title_lines(evidence)
    if title_part is None:
        return CANT, ['the evidence names no title, so no grab line can be tied to this play']
    grabs = [line for line in mine if GRAB.search(line)]
    if not grabs:
        return CANT, [f'Codename: Kaiju fetched no NZB from an indexer for this title (session key …{title_part})']
    past = [line for line in grabs if not STANDIN_LINK.match(GRAB.search(line).group(1))]
    if not past:
        return NO, [grabs[0], f'all {len(grabs)} NZB fetches went to the stand-in']
    refused = [line for line in mine if BAD_KEY in line]
    facts = [past[0], f'{len(past)} of {len(grabs)} NZB fetches went past the stand-in']
    if refused:
        return YES, facts + [refused[0]]
    return CANT, facts + [f'no line of this title says {BAD_KEY}']


ABS_TAG = re.compile(r'\bE\d{1,3}\b', re.I | re.A)  # what an absolute retry strips from a name (usenetSearcher matchTitle)
ABS_FALLBACK = re.compile(r'(Alt-title )?[Aa]bsolute fallback: "(.*) E\d+"')
# extractTitleFromRelease's anchors (src/parsers/titleMatching.ts): a name's title ends at the first of these
TITLE_ANCHORS = [re.compile(p, re.I | re.A) for p in (
    r'\bS\d{1,2}(?:E\d{1,2})+', r'\bS\d{1,2}\b(?!\w)', r'\b(2160p|1440p|1080p|720p|576p|480p|360p|240p|144p|4K|UHD)\b',
    r'\b(BluRay|Blu-ray|WEB-DL|WEBDL|WEBRip|HDRip|DVDRip|HDTV|REMUX)\b', r'\b(HEVC|H\.?265|x265|H\.?264|x264|AV1|AVC)\b')]
TITLE_YEAR = re.compile(r'\b(19|20)\d{2}\b', re.A)


def name_norm(name):
    """A name as KaijuFlow's normalizeTitle compares it (src/parsers/titleMatching.ts): NFD, combining marks off,
    lowercase, & and + as `and`, then only a-z and 0-9."""
    s = re.sub('[̀-ͯ]', '', unicodedata.normalize('NFD', name)).lower()
    return re.sub(r'[^a-z0-9]', '', re.sub(r'[&+]', 'and', s))


def release_title(release):
    """The title part of a release name as KaijuFlow's extractTitleFromRelease cuts it: dots and underscores as spaces,
    everything before the first anchor (the last year counts, unless it starts the name); the whole name when that is
    empty."""
    cleaned = re.sub(r'\s+', ' ', re.sub(r'[._]', ' ', release)).strip()
    cut = len(cleaned)
    years = list(TITLE_YEAR.finditer(cleaned))
    if years and 0 < years[-1].start() < cut:
        cut = years[-1].start()
    for anchor in TITLE_ANCHORS:
        m = anchor.search(cleaned)
        if m and m.start() < cut:
            cut = m.start()
    return cleaned[:cut].strip() or cleaned


@clue('empty-name-kept-bare-episode', "Did an absolute-numbering name search keep the Source because both its name, less "
      'the episode tag, and the name searched by are empty to the name rule (a name with no Latin letter or digit)?')
def empty_name_kept_bare_episode(evidence, failure):
    """KaijuFlow's (#287, Case log fail-import-wait-e5a40e99): an absolute retry asks `<name> E118` and strips the first
    `E\\d{1,3}` from each result's name before the exact-name rule. A name with no Latin letter or digit (a TVDB native
    name in Hangul, kana, Cyrillic) normalizes to nothing, and so does a result named only `E118`, so the rule holds on
    "" === "" and another show's post, filed under the bare episode tag, is kept as the title's Source. A Source whose
    title part, less the tag, keeps a Latin letter or digit cannot be kept that way: no, from its name alone."""
    release = failure.get('release')
    if not release:
        return CANT, ['the failure names no Source']
    rest = name_norm(release_title(ABS_TAG.sub(' ', release, count=1)))
    if rest:
        return NO, [f'{release}: its title part less an episode tag is "{rest}" to the name rule, not empty']
    kept = [s for s in evidence.steps if s.get('step') == 'search' and isinstance(s.get('results'), list)
            and any(r.get('release') == release and r.get('flow') != 'dropped' for r in s['results'])]
    if not kept:
        return CANT, [f'no search line lists {release} as kept']
    absolute = [s for s in kept if str(s.get('way', '')).endswith(':absolute')]
    if not absolute:
        return NO, [f"{release} was kept by the search way {', '.join(sorted({str(s.get('way')) for s in kept}))}, "
                    'not an absolute-numbering name search']
    alt = any(str(s.get('way')).count(':') > 1 for s in absolute)  # name:<where the name came from>:absolute
    asked = [line for line in evidence.kf_lines
             if (m := ABS_FALLBACK.search(line)) and bool(m.group(1)) == alt]
    facts = [f"{release} was kept by the way {absolute[0].get('way')}, its title part empty to the name rule once the "
             'episode tag is stripped']
    if not asked:
        return CANT, facts + ["Codename: Kaiju's log holds no absolute fallback line naming what it asked"]
    empty = [line for line in asked if not name_norm(ABS_FALLBACK.search(line).group(2))]
    if not empty:
        return NO, facts + [asked[0], 'every name asked by an absolute fallback keeps a Latin letter or digit']
    return YES, facts + [empty[0], f'"{ABS_FALLBACK.search(empty[0]).group(2)}" has no Latin letter or digit: the '
                         'name rule compared "" with ""']


@clue('altmount-extension-refused', "Did AltMount refuse the Source's file for its extension?")
def altmount_extension_refused(evidence, failure):
    return _altmount_said(evidence, failure, r'does not match allowed extensions', 'the file does not match allowed extensions')


# --------------------------------------------------------------------------- AltMount's raw answer for an import (#284)
#
# KaijuFlow logs AltMount's HTTP answer to an import that failed (`AltMount could not process the Source: {"error":
# {"code": ..., "message": ...}}`); the answer stops at the queue item's top-level error, and the reason under it is in
# AltMount's log alone (DIAGNOSIS_EVIDENCE.md, section 2). altmount_answer joins the two for one Source.

KF_ANSWER = re.compile(r'AltMount could not process the Source: (\{.*\})\s*$')
QUEUED = 'msg="Added NZB file to queue"'
QUEUE_ID = re.compile(r'\bqueue_id=(\d+)\b')
ERROR_FIELD = re.compile(r'\berror="((?:[^"\\]|\\.)*)"')
LEVEL = re.compile(r'\blevel=(WARN|ERROR)\b')
MSG = re.compile(r'\bmsg="((?:[^"\\]|\\.)*)"')
NOT_A_REASON = ('First segment has no data', 'subscriber channel full', 'Live heap is pressing', 'Processing failed',
                'Item failed')  # noise in every import, good or bad (DIAGNOSIS_EVIDENCE.md 2), and the lifecycle itself
REASONS = 5


def kaijuflow_answer(evidence, release):
    """(code, message) of AltMount's answer to KaijuFlow for one Source's failed import, from KaijuFlow's line nearest
    its failed import_wait (within 2 s), or None."""
    failed = [s for s in source_steps(evidence, release) if s.get('step') == 'import_wait' and not s.get('ok')]
    if not failed:
        return None
    at, best = br.parse_ts(failed[-1]['t']), None
    for line in evidence.kf_lines:
        m, t = KF_ANSWER.search(line), _ts(line)
        if not m or t is None:
            continue
        gap = abs((t - at).total_seconds())
        if gap <= 2 and (best is None or gap < best[0]):
            best = (gap, m.group(1))
    if best is None:
        return None
    try:
        err = (json.loads(best[1]).get('error') or {})
    except ValueError:
        return None
    return err.get('code'), err.get('message')


def altmount_import(evidence, release):
    """{'queue_id', 'ended' (the last lifecycle line's msg), 'error', 'reasons' (its WARN and ERROR lines, noise left
    out)} of AltMount's import of one Source while it was prepared, or None when its log has no queue line for it."""
    lines = altmount_lines(evidence, release) or []
    added = [line for line in lines if QUEUED in line and _nzb_of(release).search(line)]
    if not added:
        return None
    qid = QUEUE_ID.search(added[-1]).group(1)
    start = lines.index(added[-1])
    out = {'queue_id': qid, 'ended': None, 'error': None, 'reasons': []}
    for line in lines[start + 1:]:
        q = QUEUE_ID.search(line)
        msg = (MSG.search(line) or [None, ''])[1]
        if q and q.group(1) == qid and msg == 'Processing failed':
            e = ERROR_FIELD.search(line)
            out['ended'], out['error'] = msg, e.group(1).replace('\\"', '"') if e else None
            continue  # its `Item failed` line follows
        if q and q.group(1) == qid and msg in ('Item failed', 'Successfully processed queue item'):
            out['ended'] = out['ended'] or msg
            break
        if q and q.group(1) != qid:
            continue  # another queue item's line
        if LEVEL.search(line) and not any(n in line for n in NOT_A_REASON):
            if msg not in [MSG.search(r)[1] for r in out['reasons'] if MSG.search(r)] and len(out['reasons']) < REASONS:
                out['reasons'].append(line)
    return out


@clue('altmount-refused-import', "Did AltMount refuse the Source's import (its answer, error and the reasons its log "
      'gives under it)?')
def altmount_refused_import(evidence, failure):
    release = failure.get('release')
    if not release:
        return CANT, ['the failure names no Source, so no AltMount import is tied to it']
    item = altmount_import(evidence, release)
    if item is None:
        return CANT, [f"AltMount's log has no queue line for {release} while it was prepared"]
    if item['ended'] == 'Successfully processed queue item':
        return NO, [f"queue item {item['queue_id']}: Successfully processed queue item"]
    facts = []
    answer = kaijuflow_answer(evidence, release)
    if answer:
        facts.append(f'AltMount answered Codename: Kaiju {answer[0]}: {answer[1]}')
    if item['ended'] is None:
        return CANT, facts + [f"queue item {item['queue_id']}: no end line while {release} was prepared"]
    facts.append(f"queue item {item['queue_id']}: {item['ended']}" + (f": {item['error']}" if item['error'] else ''))
    return YES, facts + item['reasons']


PERSIST_MOVED = 'msg="Moved NZB to persistent storage"'
PERSIST_FAILED = 'msg="Failed to move NZB to persistent storage"'
PERSIST_GAVE_UP = 'msg="Failed to ensure persistent NZB during queue addition"'
OLD_PATH = re.compile(r'\bold_path=(\S+)')
NEW_PATH = re.compile(r'\bnew_path=(\S+)')
SRC_PATH = re.compile(r'\bsrc=(\S+)')
FILE_PATH = re.compile(r'\bfile=(\S+)')
NO_FILE = 'no such file or directory'
UPLOAD_REFUSED = 'Failed to process NZB'  # the Stremio upload's 500 when AddToQueue fails (nzb_stremio_handlers.go)
SAME_CLOCK = datetime.timedelta(milliseconds=100)  # both logs are stamped by Docker on one machine


def _failed_import_answer(evidence, failure, says):
    """The failure's failed import_wait line and the play_failed line of the same Source (its indexer too: a same-named
    Source's answer is not this one's) right after it whose reason `says(reason)` passes, or (that import_wait line,
    None); (None, None) when the failure is no failed import_wait."""
    step = failure.get('step') if isinstance(failure.get('step'), dict) else {}
    if step.get('step') != 'import_wait' or step.get('ok'):
        return None, None
    at = br.parse_ts(step['t'])
    said = next((s for s in source_steps(evidence, failure['release']) if s.get('step') == 'play_failed'
                 and s.get('source') == step.get('source') and abs((br.parse_ts(s['t']) - at).total_seconds()) <= 1),
                None)
    return step, said if said and says(said.get('reason') or '') else None


def _refused_upload(evidence, failure):
    """_failed_import_answer for AltMount's refusal of the upload with 500 `Failed to process NZB`."""
    return _failed_import_answer(evidence, failure, lambda reason: UPLOAD_REFUSED in reason and '500' in reason)


def _field(pattern, line):
    """The value `pattern` reads from `line`, or None."""
    m = pattern.search(line)
    return m.group(1) if m else None


@clue('altmount-upload-moved-first', "Did AltMount's queue move the Source's uploaded NZB before the upload's own move, so "
      'that move found no file and AltMount answered 500?')
def altmount_upload_moved_first(evidence, failure):
    """A race in AltMount v0.4.0 (#287, Case log check-miss-import-wait-78aa8fa4): AddToQueue inserts the queue row as
    Pending before it moves the uploaded NZB to /tmp/.altmount-queue (internal/importer/service.go), and a queue worker
    that claims the row in that gap moves the file first (processNzbItem). AddToQueue's own move then finds no file, it
    rolls the row back (`Failed to ensure persistent NZB during queue addition`), and the Stremio upload answers 500
    `Failed to process NZB`, while the worker imports the NZB. Yes when the failure is that 500 for the Source, and while
    its failed import_wait ran AltMount's move of the Source's upload (`src`) failed for a missing file and was given up
    on, after another move of that same upload (`old_path`) that no `Added NZB file to queue` of its own followed (the
    queue's, not the upload's). No when the failure is not that 500, or no such move failed then, or the upload's own
    move won (the queue's then failed, and the upload got no 500). Can't tell when no earlier line moved the upload."""
    release = failure.get('release')
    if not release:
        return CANT, ['the failure names no Source, so no AltMount import is tied to it']
    lines = altmount_lines(evidence, release)
    if lines is None:
        return CANT, [f'{release} has no prepare step, so AltMount was not handed it']
    step, refused = _refused_upload(evidence, failure)
    if step is None:
        return NO, [f'the failure is not a failed import_wait of {release}']
    if refused is None:
        return NO, [step_text(step), 'AltMount did not refuse the upload with 500 Failed to process NZB']
    lo = br.parse_ts(step['t']) - datetime.timedelta(milliseconds=step.get('ms') or 0) - SAME_CLOCK
    hi = br.parse_ts(step['t']) + SAME_CLOCK
    nzb = _nzb_of(release)
    failed = [(i, line) for i, line in enumerate(lines) if PERSIST_FAILED in line and nzb.search(line)
              and _ts(line) is not None and lo <= _ts(line) <= hi]
    if not failed:
        return NO, [step_text(refused), f"no move of {release}'s NZB failed while its import_wait ran"]
    for i, line in failed:
        src = SRC_PATH.search(line)
        if NO_FILE not in line or not src:
            continue
        gave_up = any(PERSIST_GAVE_UP in m and (FILE_PATH.search(m) or [None, None])[1] == src.group(1) for m in lines[i + 1:])
        if not gave_up:
            continue
        before = [(j, m) for j, m in enumerate(lines[:i]) if PERSIST_MOVED in m
                  and (OLD_PATH.search(m) or [None, None])[1] == src.group(1)]
        if not before:
            return CANT, [line, 'no earlier line moved the same upload, so what took the file is not in the log']
        j, first = before[-1]
        new = (NEW_PATH.search(first) or [None, None])[1]
        if any(QUEUED in m and (FILE_PATH.search(m) or [None, None])[1] == new for m in lines[j + 1:i]):
            return NO, [first, line, "the upload's own move came first and added the queue row: the queue's move failed"]
        return YES, [first, line, step_text(refused)]
    return NO, [failed[0][1], 'the failed move was not of a file gone missing that the upload then gave up on']


ITEM_PERSIST_FAILED = 'failed to ensure persistent NZB'  # processNzbItem's error when its own move fails (service.go)
PROCESSING_FAILED = 'msg="Processing failed"'


def _item_refused(evidence, failure):
    """_failed_import_answer for the queue item's own `failed to ensure persistent NZB` error as AltMount's answer."""
    return _failed_import_answer(evidence, failure, lambda reason: ITEM_PERSIST_FAILED in reason)


@clue('altmount-queue-move-lost', "Did AltMount's upload move the Source's uploaded NZB and add its queue row, while a "
      "queue worker holding the row's old upload path moved it too, found no file, and failed the item, so the upload "
      'answered 500 with that error?')
def altmount_queue_move_lost(evidence, failure):
    """The other side of the race `altmount-upload-moved-first` reads (#287, Case log check-miss-import-wait-7fba5aa2):
    a queue worker claims the Pending row AddToQueue inserted before AddToQueue moves the upload (internal/importer/
    service.go). When AddToQueue's move wins, it writes the new path and adds the row (`Added NZB file to queue`), but the
    worker still holds the upload path: its processNzbItem finds the plain name taken, renames the upload to the
    `<id>-` name, finds no file, and the item fails with `failed to ensure persistent NZB`, which the Stremio upload
    answers as 500 with that error (nzb_stremio_handlers.go). Nothing imports the NZB then. Yes when the failure is that
    answer for the Source, and while its failed import_wait ran a queue item of the Source's NZB failed so on a missing
    file, naming the upload path, and a move of that same upload whose new path `Added NZB file to queue` gave that
    item, in any order of the lines (two threads write them). No when the failure is not that answer from the same
    Source, or no item failed so then, or no move of the upload added that row (the queue's own move,
    `altmount-upload-moved-first`'s side, whose row is rolled back). Can't tell when no line moved the upload."""
    release = failure.get('release')
    if not release:
        return CANT, ['the failure names no Source, so no AltMount import is tied to it']
    lines = altmount_lines(evidence, release)
    if lines is None:
        return CANT, [f'{release} has no prepare step, so AltMount was not handed it']
    step, refused = _item_refused(evidence, failure)
    if step is None:
        return NO, [f'the failure is not a failed import_wait of {release}']
    if refused is None:
        return NO, [step_text(step), "AltMount's answer was not the queue item's failed to ensure persistent NZB"]
    lo = br.parse_ts(step['t']) - datetime.timedelta(milliseconds=step.get('ms') or 0) - SAME_CLOCK
    hi = br.parse_ts(step['t']) + SAME_CLOCK
    nzb = _nzb_of(release)
    failed = [(i, line) for i, line in enumerate(lines) if PROCESSING_FAILED in line and nzb.search(line)
              and ITEM_PERSIST_FAILED in line and _ts(line) is not None and lo <= _ts(line) <= hi]
    if not failed:
        return NO, [step_text(refused), f"no queue item of {release}'s NZB failed to make it persistent while its "
                                        'import_wait ran']
    for _, line in failed:
        src, qid = _field(FILE_PATH, line), _field(QUEUE_ID, line)
        if NO_FILE not in line or not src or not qid:
            continue
        # two threads write these lines, in no order AltMount fixes: the upload's move may be logged after the item's
        # failure, so every line of the Source is read; the other side never adds the row (it is rolled back)
        moves = [m for m in lines if PERSIST_MOVED in m and _field(OLD_PATH, m) == src]
        if not moves:
            return CANT, [line, 'no line moved the same upload, so what took the file is not in the log']
        for move in moves:
            added = next((m for m in lines if QUEUED in m and _field(FILE_PATH, m) == _field(NEW_PATH, move)
                          and _field(QUEUE_ID, m) == qid), None)
            if added:
                return YES, [move, added, line, step_text(refused)]
        return NO, [moves[-1], line, f'that move added no queue row {qid}: it was the queue\'s own move']
    return NO, [failed[0][1], 'the queue item did not fail on a file gone missing']

STAT_STALL = ('msg="Retrying inconclusive fast-fail STATs"', 'msg="Fast-fail release probe proceeding with unverified stragglers"')
IMPORT_ENDS = ('Successfully processed queue item', 'Processing failed', 'Item failed')
PROCESSING = 'msg="Processing file"'


def _gave_up_on(evidence, failure):
    """The Sources whose import KaijuFlow gave up on (a failed import_wait), each with its last such line: the failure's
    own Source, or for a failure that names none (a Regeneration) every one of the play's."""
    failed = [s for s in evidence.steps if s.get('step') == 'import_wait' and not s.get('ok') and s.get('title')]
    if failure.get('release'):
        failed = [s for s in failed if s['title'] == failure['release']]
    return list({s['title']: s for s in failed}.items())


def _stalled(evidence, release, gave_up):
    """(answer, facts) for one Source KaijuFlow gave up on at its import_wait line `gave_up`."""
    end_t = br.parse_ts(gave_up['t'])
    start_t = end_t - datetime.timedelta(milliseconds=(gave_up.get('ms') or 0) + 1000)
    lines = evidence.am_lines
    queued = [i for i, line in enumerate(lines) if QUEUED in line and _nzb_of(release).search(line)
              and _ts(line) is not None and start_t <= _ts(line) <= end_t]
    if not queued:
        return CANT, [step_text(gave_up), f"AltMount's log has no queue line for {release} before Codename: Kaiju gave up"]
    at = queued[-1]
    qid = QUEUE_ID.search(lines[at]).group(1)
    stall, end, probing = [], None, True
    for line in lines[at + 1:]:
        q, msg = QUEUE_ID.search(line), (MSG.search(line) or [None, ''])[1]
        if q and q.group(1) == qid and msg in IMPORT_ENDS:
            end = line
            break
        if QUEUED in line or (PROCESSING in line and _nzb_of(release).search(line)):
            probing = False  # its probe is over, or another item's STATs may follow: none after this are its own
        if probing and any(m in line for m in STAT_STALL):
            stall.append(line)
    facts = [step_text(gave_up), lines[at]]
    if end is None:
        return CANT, facts + [f"AltMount's log has no end for queue item {qid}"]
    if 'Successfully processed queue item' not in end:
        e = ERROR_FIELD.search(end)
        return NO, facts + [end, 'AltMount refused the import' + (f': {e.group(1)}' if e else '')]
    late = (_ts(end) - end_t).total_seconds()
    took = (_ts(end) - _ts(lines[at])).total_seconds()
    if late <= 0:
        return NO, facts + [end, f'AltMount finished {-late:.1f} s before Codename: Kaiju gave up: not a slow import']
    if not stall:
        return NO, facts + [end, f'queued {took:.1f} s in all, {late:.1f} s after Codename: Kaiju gave up, with no fast-fail '
                                 "STAT retry or unverified straggler in its probe: slow for another reason"]
    return YES, facts + stall[:2] + [end, f'AltMount finished {late:.1f} s after Codename: Kaiju gave up (queued {took:.1f} s '
                                          f'in all); its fast-fail STATs waited on the provider ({br.plural(len(stall), "line")})']


@clue('altmount-import-stalled-on-stats', "Did AltMount's import of a Source Codename: Kaiju gave up on (its import_wait "
      'timed out) stall in its fast-fail STATs, the provider slow to answer, and finish after Codename: Kaiju gave up?')
def altmount_import_stalled_on_stats(evidence, failure):
    sources = _gave_up_on(evidence, failure)
    if not sources:
        who = failure.get('release') or 'the play'
        return CANT, [f'no failed import_wait line for {who}: Codename: Kaiju gave up on no import']
    answers = [(release, *_stalled(evidence, release, line)) for release, line in sources]
    for want in (YES, NO):
        hit = next((a for a in answers if a[1] == want), None)
        if hit:
            return want, hit[2]
    return CANT, answers[-1][2]

NO_EPISODE = 'msg="No media file in Stremio release matched the requested episode"'
# slog quotes a value only when it holds a space, = or " (then with Go's escapes): `available_files=[a.mkv]` for one file
WANTED = re.compile(r'\bseason=(\d+) episode=(\d+) available_files=("(?:[^"\\]|\\.)*"|\[[^\]]*\])')
MEDIA = r'(?:mkv|mp4|m4v|avi|ts|m2ts|mts|wmv|mov|webm|mpg|mpeg|vob|iso|flv|divx|xvid|3gp|ogm|rmvb)'
OTHER = r'(?:srt|sub|idx|ass|ssa|vtt|sup|nfo|txt|jpe?g|png|sfv|md5|par2|rar|r\d{2}|zip|7z|strm|nzb)'  # a release's other files
# %v of a []string joins names by spaces; a name may hold one, so a name ends at a space after a file's extension
FILE = re.compile(rf'\S.*?\.(?:{MEDIA}|{OTHER})(?= |$)|\S.*$', re.IGNORECASE | re.DOTALL)
GO_ESCAPE = re.compile(r'\\(x[0-9a-f]{2}|u[0-9a-f]{4}|U[0-9a-f]{8}|.)', re.IGNORECASE | re.DOTALL)  # as strconv.Quote writes
GO_CHARS = {'a': '\a', 'b': '\b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t', 'v': '\v'}
NO_E = re.compile(r'(?<![A-Za-z0-9])S(\d{2})(\d{2,3})(?!\d)', re.IGNORECASE)  # S0407: season 4 episode 7, no E


def _go_char(m):
    e = m.group(1)
    return chr(int(e[1:], 16)) if len(e) > 1 else GO_CHARS.get(e, e)


def available_files(value):
    """The file names of AltMount's available_files value as its log writes it (`[a b]`, or quoted with Go's escapes
    when it holds a space, = or "): split at a space that follows a video's or another release file's extension, so a
    name holding a space stays whole. Both episode Clues read the list here."""
    if value.startswith('"'):
        value = GO_ESCAPE.sub(_go_char, value[1:-1])
    return FILE.findall(value[1:-1])


def no_e_file(files, season, episode):
    """The first of `files` whose own name (its folder left out) names season and episode as SSEE (S0407) and has no
    SxxEyy marker for them, or None."""
    marked = re.compile(rf'(?<![A-Za-z0-9])S0*{season}[ ._-]*E0*{episode}(?!\d)', re.IGNORECASE)
    for path in files:
        name = path.rsplit('/', 1)[-1]
        if marked.search(name):
            continue
        if any(int(m.group(1)) == season and int(m.group(2)) == episode for m in NO_E.finditer(name)):
            return path
    return None


@clue('altmount-episode-name-unread', 'Did AltMount find no file for the requested episode although one of its files '
      'names that season and episode with no E (SSEE, like S0407)?')
def altmount_episode_name_unread(evidence, failure):
    pattern = re.escape(NO_EPISODE) + r' nzb_name="?' + br.upload_name(failure.get('release') or '') + r'"?(?: |$)'
    answer, said = _altmount_said(evidence, failure, pattern,
                                  'no media file in the Stremio release matched the requested episode')
    if answer != YES:
        return answer, said
    for line in said:
        m = WANTED.search(line)
        if not m:
            continue
        season, episode, files = int(m.group(1)), int(m.group(2)), available_files(m.group(3))
        name = no_e_file(files, season, episode)
        if name:
            token = next(t.group(0) for t in NO_E.finditer(name.rsplit('/', 1)[-1])
                         if int(t.group(1)) == season and int(t.group(2)) == episode)
            return YES, [line, f"{name} names S{season:02d}E{episode:02d} as {token}, with no E, which AltMount v0.4.0's "
                               'matcher does not read']
        return NO, [line, f'none of the {len(files)} files AltMount listed names S{season:02d}E{episode:02d} with no E '
                          f'(as S{season:02d}{episode:02d})']
    return CANT, [said[0], 'AltMount did not say which season, episode and files it had']


# --------------------------------------------------------------------------- the requested episode in a pack (#287)
#
# For a series AltMount (v0.4.0) is asked one episode of the imported release; when its matcher finds no file for it,
# it logs `level=WARN msg="No media file in Stremio release matched the requested episode" ... season=<s> episode=<e>
# available_files="[<file> <file> ...]"`, the files a Go %v of a []string: names joined by one space, unquoted, a name
# with spaces of its own left as it is. pack-lacks-episode reads those names in every naming a release uses, wider than
# AltMount's matcher (which cannot read S0407), to tell a pack without the episode from one whose name AltMount missed.

SXXEYY = re.compile(r'(?<![a-z0-9])s0*(\d{1,2})[ ._-]*e0*(\d{1,3})(?!\d)'
                    r'((?:[ ._-]*e0*\d{1,3}(?!\d)|[ ._]*-[ ._]*0*\d{1,3}(?![a-z0-9]))*)', re.I)  # S01E01, S01E01E02, S01E01-03
MORE_EPISODES = re.compile(r'(-)?[ ._]*e?0*(\d+)', re.I)
LONGEST_RANGE = 50
SSEE = re.compile(r'(?<![a-z0-9])s(\d{2})(\d{2})(?![a-z0-9])', re.I)
NXNN = re.compile(r'(?<![a-z0-9])(?<!\d\.)(\d{1,2})x(\d{1,3})(?![a-z0-9])', re.I)  # not the 1x264 of DD5.1x264
SEASON_TOKEN = re.compile(r'\b(?:season|series|s)[ ._-]*0*(\d{1,2})(?!\d)', re.I)
SEASON_RANGE_AFTER = re.compile(r'[ ._]*-[ ._]*(?:season|series|s)?[ ._]*\d', re.I)  # S01-S05, Season 1-3
SEASON_RANGE_BEFORE = re.compile(r'-[ ._]*$')
EPISODE_TOKEN = re.compile(r'\b(?:episode|ep|e)[ ._-]*0*(\d{1,3})(?!\d)', re.I)


def episodes_named(name):
    """{(season, episode): the text that names it} of one file path, in every naming: SxxEyy (S01E01, S01E01E02,
    and S01E01-E03 or S01E01-03 for every episode of the range), SSEE (S0407), NxNN (4x07), and an episode token (E07, Ep 7,
    Episode 7) with the nearest season token before it in the path (S04, Season 4), a season range (S01-S05) left out."""
    out = {}
    for m in SXXEYY.finditer(name):
        season, last = int(m.group(1)), int(m.group(2))
        out.setdefault((season, last), m.group(0))
        for dash, e in MORE_EPISODES.findall(m.group(3)):
            e = int(e)
            for n in (range(last + 1, e + 1) if dash and 0 < e - last <= LONGEST_RANGE else (e,)):
                out.setdefault((season, n), m.group(0))
            last = e
    for rx in (SSEE, NXNN):
        for m in rx.finditer(name):
            out.setdefault((int(m.group(1)), int(m.group(2))), m.group(0))
    seasons = [m for m in SEASON_TOKEN.finditer(name)
               if not SEASON_RANGE_AFTER.match(name, m.end()) and not SEASON_RANGE_BEFORE.search(name, 0, m.start())]
    for m in EPISODE_TOKEN.finditer(name):
        before = [s for s in seasons if s.end() <= m.start()]
        if before:
            out.setdefault((int(before[-1].group(1)), int(m.group(1))), m.group(0))
    return out


def _files(n):
    return f'{n} file' + ('' if n == 1 else 's')


def _ep(season, episode):
    return f'S{season:02d}E{episode:02d}'


def _episode_runs(named):
    """'S01E01 to S01E08, S02E01' of a set of (season, episode)."""
    runs = []
    for s, e in sorted(named):
        if runs and runs[-1][0] == s and runs[-1][2] == e - 1:
            runs[-1][2] = e
        else:
            runs.append([s, e, e])
    return ', '.join(_ep(s, a) if a == b else f'{_ep(s, a)} to {_ep(s, b)}' for s, a, b in runs)


def _no_episode_said(evidence, failure):
    """{'line': AltMount's last no-match line for the failure's Source, 'want': the (season, episode) it was asked,
    'files': the files it listed}, or the (answer, facts) to give when there is no such line to read."""
    release = failure.get('release')
    if not release:
        return CANT, ['the failure names no Source, so no AltMount import is tied to it']
    lines = altmount_lines(evidence, release)
    if lines is None:
        return CANT, [f'{release} has no prepare step, so AltMount was not handed it']
    if not lines:
        return CANT, [f"AltMount's log has no line while {release} was prepared"]
    quoted = release.replace('\\', '\\\\').replace('"', '\\"')  # slog quotes a value with a space
    named_here = re.compile(rf'\bnzb_name=(?:{br.upload_name(release)}|"{br.upload_name(quoted)}")(\s|$)')
    said = [line for line in lines if NO_EPISODE in line and named_here.search(line)]
    if not said:
        return NO, [f"none of AltMount's {len(lines)} lines while {release} was prepared says no media file matched the "
                    'requested episode']
    line = said[-1]
    asked = WANTED.search(line)
    if not asked:
        return CANT, [line, "AltMount's line gives no season and episode or no available_files to read"]
    return {'line': line, 'want': (int(asked.group(1)), int(asked.group(2))), 'files': available_files(asked.group(3))}


PACK_BLOCKED = re.compile(r'❌ #(\d+) not healthy \(No file of the pack is S\d+E\d+: ')  # health/altmountPassRule, #346
# src/play/playEntry.ts's summary of a Walk: a row per Source it took, with its end (dead, grab-failed, check-error, …)
WALK_ROW = re.compile(r'\]   #(\d+) .* → [a-z() -]+$')


def _pack_lacks_episode_by_health_check(evidence):
    """The answer from KaijuFlow's own Health check (#534): when it blocks a pack none of whose files is the episode
    (`→ Blocked: No file of the pack is S01E71: its files name S01E01 to S01E08`, #346), AltMount is never handed it.
    That line carries no session key, so the play's own line of the same block is read, `▶️ Play entry [<session key>]
    ❌ #2 not healthy (No file of the pack is S01E71: ...) — <release>`, by its session key (title_lines). Yes when it
    blocked so every Source the play's Walks took, by `#n`: their summary lists each with its end, a Source stopped
    without a `not healthy` line too (a failed grab, a rejected check)."""
    key, mine = title_lines(evidence)
    if key is None:
        return CANT, ['the failure names no Source and the evidence names no title, so no line can be tied to this play']
    blocked, taken = {}, {}
    for line in mine:
        for pattern, seen in ((PACK_BLOCKED, blocked), (WALK_ROW, taken)):
            m = pattern.search(line)
            if m:
                seen.setdefault(m.group(1), line)
    if not blocked:
        return CANT, [f'the failure names no Source, and Codename: Kaiju blocked no Source of this play (session key …{key}) as '
                      'a pack without the episode']
    if not taken:
        return CANT, [next(iter(blocked.values())), "the play's Walk wrote no summary of the Sources it took"]
    stopped_otherwise = [line for n, line in taken.items() if n not in blocked]
    if stopped_otherwise:
        return CANT, [next(iter(blocked.values())), stopped_otherwise[0],
                      f"Codename: Kaiju blocked {len(set(blocked) & set(taken))} of the {len(taken)} Sources this play's Walk "
                      'took as a pack without the episode']
    return YES, list(blocked.values())[:3]


@clue('pack-lacks-episode', "Did AltMount find no file for the requested episode, or Codename: Kaiju's Health check block the "
      "pack, because none of the release's files is that episode, in any naming?")
def pack_lacks_episode(evidence, failure):
    if not failure.get('release') and failure.get('kind') == NOTHING:
        return _pack_lacks_episode_by_health_check(evidence)
    said = _no_episode_said(evidence, failure)
    if not isinstance(said, dict):
        return said
    line, want, files = said['line'], said['want'], said['files']
    named = {name: episodes_named(name) for name in files}
    hits = [(name, eps[want]) for name, eps in named.items() if want in eps]
    if hits:
        name, as_ = hits[0]
        return NO, [line, f"AltMount's file {name} names {_ep(*want)} (as {as_}), among its {_files(len(files))}"]
    every = set().union(*named.values()) if named else set()
    if not every:  # names in a naming not read here (absolute numbers, year seasons) may hold it
        return CANT, [line, f"none of AltMount's {_files(len(files))} names an episode in a naming this Clue reads"]
    bare = sum(1 for eps in named.values() if not eps)
    they = f"{'it names' if len(files) == 1 else 'they name'} {_episode_runs(every)}"
    if bare:
        they += f', and {bare} name{"s" if bare == 1 else ""} no episode'
    return YES, [line, f"none of AltMount's {_files(len(files))} names {_ep(*want)}; {they}"]


VIDEO = re.compile(rf'\.{MEDIA}$', re.I)
# `[Erai-raws] InuYasha - 001 [1080p...].mkv`: groups in brackets, the show's name, ` - `, the episode's number alone
BARE_NUMBER = re.compile(r'^(?:\[[^\]]*\][ ._]*)*(.+?)[ ._]+-[ ._]+0*(\d{1,4})(?:v\d)?(?=[ ._]*[\[(.]|[ ._]|$)')
CHECK_LIST = ']   files: '  # up to 3 of the files an archive's header names, as the Health check logs them
ARCHIVE_COUNT = re.compile(r'\] Archive: .*, (\d+) files')  # the line before it: how many the header names
# KaijuFlow's port of AltMount v0.4.0's matcher, and its pack rule (#346, #461): gone from the app with 0.9.0, kept for the
# evidence of the plays AltMount made
PASS_RULE = 'tools/brain/retired/altmountPassRule'


@clue('check-passed-episode-not-in-pack', "Did the Play-time check pass a Source in which no video file is one AltMount's "
      'matcher reads as the requested episode (a single file of many episodes, or only extras), not named SSEE?')
def check_passed_episode_not_in_pack(evidence, failure):
    """KaijuFlow's (#287, Case log check-miss-import-wait-f98e6990): the pass rule (now retired/altmountPassRule.ts,
    #346) refused a pack only when two or more of its videos named other episodes of the season, so a release of one
    video (Star.Wars.Clone.Wars.S01E01-E10...mkv, read as episodes 1 and 10) or of videos that name no episode (only the
    NCOP and NCED extras) passed the check, and AltMount then found no file for the episode; #461 refuses both. A
    refusal whyReleaseLacksEpisode gives as #346's (by 'pack-of-other-episodes') answers no; so does a file named SSEE
    (S0407), the other cause, AltMount's (altmount-episode-name-unread). KaijuFlow's own altMountReadsEpisode and
    whyReleaseLacksEpisode answer, run by kaijuflow_code (ADR 0015: no Python copy)."""
    passed = [s for s in _check_lines(evidence, failure.get('release')) if s.get('ok')]
    if not passed:
        return NO, [f"the Play-time check did not pass {failure.get('release')}"]
    said = _no_episode_said(evidence, failure)
    if not isinstance(said, dict):
        return said
    line, (season, episode), files = said['line'], said['want'], said['files']
    facts = [step_text(passed[-1]), line]
    videos = [f for f in files if VIDEO.search(f)]
    if not videos:
        return CANT, facts + [f"none of AltMount's {_files(len(files))} is a video"]
    names = [v.rsplit('/', 1)[-1] for v in videos]
    reads = kaijuflow_code.call(PASS_RULE, 'altMountReadsEpisode', [[n, season, episode] for n in names])
    read = next((v for v, yes in zip(videos, reads) if yes), None)
    if read:
        return NO, facts + [f"AltMount's matcher reads {read} as {_ep(season, episode)}, so it was not the file names"]
    ssee = no_e_file(videos, season, episode)
    if ssee:
        return NO, facts + [f'{ssee} names {_ep(season, episode)} with no E: the SSEE cause, AltMount\'s']
    numbered = bare_numbers(videos)
    if numbered:
        return NO, facts + [f'the {len(videos)} videos are named by a bare number ({_number_runs(numbered)}): the numbered '
                            "pack's cause (check-passed-numbered-pack-without-episode)"]
    [lacks] = kaijuflow_code.call(PASS_RULE, 'whyReleaseLacksEpisode', [[videos, season, episode]])
    if lacks and lacks['by'] == 'pack-of-other-episodes':
        return NO, facts + [f"{_files(len(videos))}: {lacks['reason']}; a pack of other episodes, #346's cause: the "
                            "pass rule refuses it when it can read the pack's whole list (not a RAR pack's, #617)"]
    return YES, facts + [f"none of the {br.plural(len(videos), 'video')} AltMount listed is read by its "
                         f"matcher as {_ep(season, episode)}: {', '.join(videos)}"]


def bare_numbers(videos):
    """The numbers of a pack of two or more videos each named `<one show> - <number>` with no season or episode marker, or
    None when one of them is named otherwise."""
    if len(videos) < 2:
        return None
    shows, numbers = set(), set()
    for path in videos:
        name = path.rsplit('/', 1)[-1]
        m = BARE_NUMBER.match(name)
        if not m or episodes_named(name):
            return None
        shows.add(re.sub(r'[ ._]+', ' ', m.group(1)).casefold())
        numbers.add(int(m.group(2)))
    return numbers if len(shows) == 1 else None


def _number_runs(numbers):
    runs = []
    for n in sorted(numbers):
        if runs and runs[-1][1] == n - 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return ', '.join(str(a) if a == b else f'{a} to {b}' for a, b in runs)


def _passed_then_no_match(evidence, failure):
    """(None, facts, the episode asked, AltMount's videos) of a Source the Play-time check passed and AltMount found no
    file for, or (answer, facts, None, None) when it is not one."""
    passed = [s for s in _check_lines(evidence, failure.get('release')) if s.get('ok')]
    if not passed:
        return NO, [f"the Play-time check did not pass {failure.get('release')}"], None, None
    said = _no_episode_said(evidence, failure)
    if not isinstance(said, dict):
        return (*said, None, None)
    facts = [step_text(passed[-1]), said['line']]
    videos = [f for f in said['files'] if VIDEO.search(f)]
    if not videos:
        return CANT, facts + [f"none of AltMount's {_files(len(said['files']))} is a video"], None, None
    return None, facts, said['want'], videos


@clue('check-passed-numbered-pack-without-episode', 'Did the Play-time check pass a pack whose videos are named only by a '
      "bare number (`Show - 001`, no season or episode marker), none of them the requested episode's number?")
def check_passed_numbered_pack_without_episode(evidence, failure):
    """Case log check-miss-import-wait-f98e6990: InuYasha's S01 pack holds 001 to 027 and was passed for S01E73, because the
    pass rule lets files with no episode marker pass. The number asked is the one Codename: Kaiju's own `played` line
    counts the episode as from the show's start, else the episode itself in season 1."""
    answer, facts, want, videos = _passed_then_no_match(evidence, failure)
    if want is None:
        return answer, facts
    numbers = bare_numbers(videos)
    if numbers is None:
        return NO, facts + [f"not every one of the {br.plural(len(videos), 'video')} AltMount listed is named by a bare number"]
    asked = {n['episode'] for s in evidence.steps if s.get('step') == 'played' for n in s.get('numbers') or []
             if n.get('numbering') == 'absolute' and n.get('episode') is not None}
    if not asked and want[0] == 1:
        asked = {want[1]}
    if not asked:
        return CANT, facts + [f'the videos are numbered {_number_runs(numbers)}, and nothing says which number {_ep(*want)} has']
    held = sorted(asked & numbers)
    if held:
        return NO, facts + [f'{_ep(*want)} is number {held[0]}, which the pack holds ({_number_runs(numbers)})']
    return YES, facts + [f'the {len(videos)} videos are numbered {_number_runs(numbers)}, and {_ep(*want)} is number '
                         f"{', '.join(map(str, sorted(asked)))}: the pack does not hold it"]


@clue('check-passed-archive-pack-read-in-part', 'Did the Play-time check pass an archived pack of other episodes because '
      'the file list it read held only some of the files?')
def check_passed_archive_pack_read_in_part(evidence, failure):
    """Case log check-miss-import-wait-f98e6990: Slam Dunk's S01 pack is a RAR set of S01E01 to S01E26. The check reads one
    part's header, whose list named S01E15 alone, and judges an archive's names only when the list is the whole
    release's (listsWholeRelease), so it passed the pack for S01E43. Codename: Kaiju's own whyReleaseLacksEpisode says
    whether AltMount's full list would have been refused (ADR 0015: no Python copy)."""
    answer, facts, want, videos = _passed_then_no_match(evidence, failure)
    if want is None:
        return answer, facts
    [lacks] = kaijuflow_code.call(PASS_RULE, 'whyReleaseLacksEpisode', [[videos, *want]])
    if not lacks or lacks['by'] != 'pack-of-other-episodes':
        return NO, facts + [f"the pass rule does not refuse AltMount's list of {br.plural(len(videos), 'video')} as a pack of other episodes"]
    read = [(before, int(m.group(1)), line) for before, line in zip(evidence.kf_lines, evidence.kf_lines[1:])
            if CHECK_LIST in line and any(v in line for v in videos) and (m := ARCHIVE_COUNT.search(before))]
    if not read:
        return CANT, facts + ["Codename: Kaiju's log has no list of this pack's files from its check"]
    before, n, line = max(read, key=lambda r: r[1])
    if n >= len(videos):
        return NO, facts + [before, f"the check's list held {_files(n)}, no fewer than the pack's {len(videos)} videos"]
    return YES, facts + [before, line, f"the check's list held {_files(n)} of the pack's {br.plural(len(videos), 'video')}; "
                         f"{lacks['reason']}"]


# --------------------------------------------------------------------------- RAR parts posted out of their names' order (#287)

POSTED = re.compile(r'^\s*\[(\d+)/(\d+)\]')
POSTED_IN = re.compile(r'\[(\d+)/(\d+)\]')  # [n/total] anywhere: '<name> [02/44] - "<file>"' too
PART_NAME = re.compile(r'\.part(\d+)\.rar$', re.I)
BAD_VOLUME = 'rardecode: bad volume number'
SEGMENT_READS = re.compile(r'msg="Import segment cache" component=rar-processor .*?\bmisses=(\d+)')
Part = collections.namedtuple('Part', 'posted total number name')


def _ordinal(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _rar_parts(body):
    """The .partN.rar files of an NZB whose subject starts [n/total], as Parts."""
    out = []
    for subject, name, _ in nzb_entries(body):
        posted, number = POSTED.match(subject), PART_NAME.search(name)
        if posted and number:
            out.append(Part(int(posted.group(1)), int(posted.group(2)), int(number.group(1)), name))
    return out


@clue('rar-part-names-out-of-posting-order', "Did AltMount stop the Source's RAR set at 'bad volume number' while its NZB "
      'posts the .partN.rar parts in an order their names disagree with (the poster misnamed parts, whose names AltMount '
      'follows)?')
def rar_part_names_out_of_posting_order(evidence, failure):
    said, facts = _altmount_said(evidence, failure, re.escape(BAD_VOLUME), "rardecode's 'bad volume number'")
    if said != YES:
        return said, facts
    release = failure['release']
    body = evidence.nzb(release)
    if body is None:
        return CANT, facts + [f'no NZB of {release} was kept, so its parts\' posting order is unknown']
    parts = _rar_parts(body)
    if len(parts) < 2:
        return CANT, facts + [f'the NZB of {release} posts no .partN.rar set under [n/total] subjects']
    by_name = sorted(parts, key=lambda p: p.number)
    moved = [p for p, q in zip(by_name, sorted(parts, key=lambda p: p.posted)) if p is not q]
    if not moved:
        return CANT, facts + [f'the {len(parts)} .partN.rar parts are posted in the order of their names, so the NZB '
                              'cannot tell a misnamed part']
    facts.append(f'{len(moved)} of the {len(parts)} .partN.rar parts are posted out of the order of their names:')
    facts += [f'{p.name} posted {_ordinal(p.posted)} of {p.total}' for p in sorted(moved)[:6]]
    reads = [int(m.group(1)) for m in map(SEGMENT_READS.search, altmount_lines(evidence, release)) if m]
    first = by_name.index(moved[0])  # how many parts come before the first one out of place, by name
    if reads:
        facts.append(f'AltMount read {reads[-1]} segments of the set before it stopped; by name, {first} parts come '
                     f'before the first one out of place ({moved[0].name})')
    return YES, facts


# --------------------------------------------------------------------------- a RAR volume listed without its start (#287)
#
# Every RAR volume starts with the RAR signature, in its first article. rardecode checks it on each volume it opens
# (readerVolume.init -> findSig), and AltMount names the set by its first file whichever volume failed: 'failed to
# iterate RAR archive "<first>.part01.rar": rardecode: RAR signature not found'. An NZB that lists a volume without its
# article 1 (The Walking Dead S05E13's NOGRP lists 25 files of 51, the last, part24.rar, from article 2) hands AltMount a
# volume that starts in its middle. AltMount's log cannot say which volume failed: rardecode reads the volumes several
# at a time and, when one fails, again one by one (fs.go listFileBlocks, javi11/rardecode v2.2.4), so how many segments
# it read is no measure of where it stopped. Only the volumes' own first bytes say it: rar-volume-start-unsigned.

NO_SIGNATURE = 'rardecode: RAR signature not found'
RAR_VOLUME = re.compile(r'\.(?:part(\d+)\.rar|rar|r(\d{2,3}))$', re.I)
ARTICLES = re.compile(r'\((\d+)/(\d+)\)\s*$')  # a subject's yEnc counter: (1/293), the file's article count
RAR_SIGNATURES = ('526172211a070100', '526172211a0700')  # RAR5's 'Rar!\x1a\x07\x01\x00', RAR4's 'Rar!\x1a\x07\x00'
# The set's first file, as AltMount names it, right before its own error: one line can join the errors of several sets.
UNSIGNED_SET = re.compile(r'failed to iterate RAR archive \\?"([^"\\]+)\\?": ' + re.escape(NO_SIGNATURE))
Volume = collections.namedtuple('Volume', 'order name first listed articles mid')


def _set_name(name):
    """A RAR volume's name less its volume suffix: the name its set's volumes share."""
    return RAR_VOLUME.sub('', name)


def _rar_volumes(body, set_name=None):
    """The NZB's RAR volumes (of the set `set_name`, when given) in the order rardecode opens them (.partN.rar by N, else
    .rar then .r00, .r01, ...), as Volumes: `first` the lowest article number it lists, `articles` the count its
    subject's yEnc counter names (or None), `mid` the first listed article's message-id."""
    out = []
    for i, (subject, name, segs) in enumerate(nzb_entries(body)):
        m = RAR_VOLUME.search(name)
        if not m or not segs or (set_name is not None and _set_name(name) != set_name):
            continue
        order = int(m.group(1)) if m.group(1) else (int(m.group(2)) + 1 if m.group(2) else 0)
        count = ARTICLES.search(subject)
        out.append(Volume((order, i), name, segs[0][0], len(segs), int(count.group(2)) if count else None, segs[0][2]))
    return sorted(out)


def _articles_listed(v):
    """'20 of its 293 articles': how many of a volume's articles the NZB lists."""
    return f'{v.listed} of its {v.articles} articles' if v.articles else f'{v.listed} articles'


def _posted_count(body):
    """(files the NZB lists, the post's file count its [n/total] subjects name, or None)."""
    entries = nzb_entries(body)
    totals = [int(m.group(2)) for m in (POSTED_IN.search(s) for s, _, _ in entries) if m]
    return len(entries), (max(totals) if totals else None)


def _signature_stop(evidence, failure):
    """(answer, facts, (the failed set's RAR volumes, the NZB's bytes) or None): the volumes only once AltMount stopped
    this Source's import at 'RAR signature not found', by its line that names the Source's own NZB (an obfuscated set's
    other lines name only its hashed files)."""
    release = failure.get('release')
    own = (br.upload_name(release) + r'\.nzb error=.*?' + re.escape(NO_SIGNATURE)) if release else ''
    said, facts = _altmount_said(evidence, failure, own, f"rardecode's 'RAR signature not found' for {release}.nzb")
    if said != YES:
        return said, facts, None
    body = evidence.nzb(release)
    if body is None:
        return CANT, facts + [f'no NZB of {release} was kept, so its volumes are unknown'], None
    named = UNSIGNED_SET.search(facts[0])
    if named is None:
        return CANT, facts + ["AltMount's line does not say which RAR set had no signature"], None
    volumes = _rar_volumes(body, _set_name(named.group(1)))
    if not volumes:
        return CANT, facts + [f'the NZB of {release} lists no volume of the RAR set AltMount stopped'], None
    return YES, facts, (volumes, body)


@clue('rar-volume-start-unlisted', "Did AltMount stop the Source's RAR set at 'RAR signature not found' because of "
      "a volume its NZB lists without the volume's first article, where its signature is (the volume that fails is the "
      "kept answer of rar-volume-start-unsigned)?")
def rar_volume_start_unlisted(evidence, failure):
    said, facts, stopped = _signature_stop(evidence, failure)
    if stopped is None:
        return said, facts
    volumes, body = stopped
    cut = [v for v in volumes if v.first > 1]  # an NZB numbers a file's articles from 1
    if not cut:
        return NO, facts + [f'the NZB lists each of the {len(volumes)} RAR volumes from article 1']
    facts.append(f"{len(cut)} of the {len(volumes)} RAR volumes the NZB lists {'lacks its' if len(cut) == 1 else 'lack their'} "
                 'article 1:')
    facts += [f'{v.name}: listed from article {v.first}, {_articles_listed(v)}' for v in cut[:4]]
    listed, posted = _posted_count(body)
    if posted and posted > listed:
        facts.append(f'the NZB lists {listed} files of the {posted} its subjects number')
    failed, why = kept_live_answer(evidence, failure, 'rar-volume-start-unsigned')
    given = {fact(f) for f in facts}  # both Clues open with AltMount's own line
    return failed, facts + [f for f in why if f not in given]


# --------------------------------------------------------------------------- whole RAR volumes left out of the NZB (#287)
#
# An NZB can list a RAR set with whole volumes missing: The Cat in the Hat's DDL-IL post on DrunkenSlug lists 23 of its
# 35 volumes (.rar, .r00 to .r33) and leaves out r02, r03, r06 and 9 more. The Health check's NZB-hole test (#872) looks
# for articles missing inside each listed file, not for files missing from the set, and its 3-article sample finds the
# listed ones on the provider, so it passes the Source; AltMount then skips the set ('Skipping RAR archive group with
# missing volume(s)'). Only a gap below the highest volume listed can be seen by name: volumes missing after it cannot.

def _volume_sets(entries):
    """{stem (lower case): {order: the name listed}} of an NZB's RAR sets by name, as _rar_volumes orders volumes (.rar 0,
    .r00 1, ...; .partN.rar N), with a file listed with no segment counted too. An old-style set whose stem ends .partN
    (`Movie.Part1.rar`, `Movie.Part1.r00`) is one set, not a .partN.rar volume beside it. Old-style and .partN.rar sets
    are keyed apart: (stem, named .partN.rar)."""
    old = {_set_name(n).lower() for _, n, _ in entries if (m := RAR_VOLUME.search(n)) and m.group(2)}
    sets = collections.defaultdict(dict)
    for _, name, _ in entries:
        m = RAR_VOLUME.search(name)
        if not m:
            continue
        if name.lower().endswith('.rar') and name[:-4].lower() in old:  # the .rar of an old-style set
            sets[(name[:-4].lower(), False)].setdefault(0, name)
        elif m.group(1):
            sets[(_set_name(name).lower(), True)].setdefault(int(m.group(1)), name)
        else:
            sets[(_set_name(name).lower(), False)].setdefault(int(m.group(2)) + 1 if m.group(2) else 0, name)
    return sets


def _left_out_name(part, n, below):
    """The name volume `n` would have, its digits as wide as the listed volume `below` it (absent, it cannot be quoted)."""
    digits = RAR_VOLUME.search(below)
    width = len(digits.group(1) or digits.group(2) or '') or 2
    if part:
        return f'part{n:0{width}d}.rar'
    return 'rar' if n == 0 else f'r{n - 1:0{width}d}'


@clue('nzb-lacks-rar-volumes', "Does the Source's NZB leave out whole volumes of a RAR set: a number missing between "
      'the set\'s first volume (.rar or .part1.rar) and the highest one it lists?')
def nzb_lacks_rar_volumes(evidence, failure):
    release = failure.get('release')
    if not release:
        return CANT, ['the failure names no Source, so there is no NZB to ask about']
    body = evidence.nzb(release)
    if body is None:
        return CANT, [f'no NZB of {release} was kept']
    entries = nzb_entries(body)
    unnamed = [s for s, _, _ in entries if nzbfile.subject_name(s) is None]
    if unnamed:  # its volume could be any of the set's, so a gap is no proof
        return CANT, [f'{len(unnamed)} of the NZB\'s {len(entries)} subjects quote no file name: {unnamed[0]}']
    judged = {k: v for k, v in _volume_sets(entries).items() if len(v) > 1}  # one volume alone says nothing of a set
    if not judged:
        return CANT, [f'the NZB of {release} lists no RAR set of two volumes or more by name (.rar, .rNN or .partN.rar)']
    gapped, whole = [], []
    for (stem, part), listed in sorted(judged.items()):
        start = min(min(listed), 1) if part else 0
        last = max(listed)
        name = listed[min(listed)]
        stem_as_listed = name[:len(stem)]
        def short(n):
            return listed[n][len(stem) + 1:]
        first = short(min(listed)) if min(listed) == start else _left_out_name(part, start, listed[min(listed)])
        missing = [n for n in range(start, last + 1) if n not in listed]
        if missing:
            def below(n):  # the listed volume before a missing one, or the first listed
                return listed[max((k for k in listed if k < n), default=min(listed))]
            gapped.append(f'{stem_as_listed}: the NZB lists {len(listed)} of the {last - start + 1} volumes {first} to '
                          f'{short(last)}, and leaves out {len(missing)}: '
                          + ', '.join(_left_out_name(part, n, below(n)) for n in missing[:12])
                          + (', …' if len(missing) > 12 else ''))
        else:
            whole.append(f'{stem_as_listed}: the NZB lists all {len(listed)} volumes {first} to {short(last)}, with no gap')
    listed_files, posted = _posted_count(body)
    tail = [f'the NZB lists {listed_files} files of the {posted} its subjects number'] if posted and posted > listed_files else []
    if gapped:
        return YES, gapped + tail
    return NO, whole + tail


# --------------------------------------------------------------------------- two postings under one file (#1216)
#
# An NZB can list two postings of a file under one <file>: X-Men's FraMeSToR on altHUB lists 198 of its 255 RAR volumes
# with every segment number twice, under message-ids of two posting runs. AltMount v0.4.0 sizes a file as the sum of its
# listed segments when that is larger than the yEnc/PAR2 size (internal/importer/parser/parser.go), so the set came to
# 93 GB instead of 52, and checkVolumeCoverage refused it as truncated (followed 56%, under its 80%).

@clue('nzb-segments-listed-twice', "Does the failed Source's NZB list a segment number of one of its files more than "
      'once, two postings under one file, so that AltMount sizes the file as their sum?')
def nzb_segments_listed_twice(evidence, failure):
    release = failure.get('release')
    if not release:
        return CANT, ['the failure names no Source, so there is no NZB to ask about']
    body = evidence.nzb(release)
    if body is None:
        return CANT, [f'no NZB of {release} was kept']
    files = [(name, segs) for name, segs in nzb_files(body) if not _par2(name) and segs]
    if not files:
        return CANT, [f'the NZB of {release} lists no article outside its par2 files']
    listed = once = unnumbered = 0
    twice = []
    for name, segs in files:
        # number -> {message-id: bytes}, first posting first: nzb_files sorts by number alone (a stable sort), so a
        # number's postings keep the NZB's order and `once` takes the first
        postings = collections.defaultdict(dict)
        for number, size, mid in segs:
            if number < 1:  # no `number` (nzbfile reads it as 0; an NZB numbers from 1): not compared, counted once
                unnumbered += 1
                once += size
                continue
            postings[number].setdefault(mid, size)
        listed += sum(size for _, size, _ in segs)
        once += sum(next(iter(p.values())) for p in postings.values())
        repeated = [len(p) for p in postings.values() if len(p) > 1]
        if repeated:
            twice.append(f'{name}: {len(repeated)} of its {len(postings)} segment numbers listed {max(repeated)} times')
    if not twice and unnumbered:
        return CANT, [f'{unnumbered} segments of the NZB (par2 left out) carry no segment number, so a repeat among '
                      'them cannot be told']
    if not twice:
        return NO, [f"each of the NZB's {len(files)} files (par2 left out) lists each segment number once"]
    return YES, [f"{len(twice)} of the NZB's {len(files)} files (par2 left out) list a segment number more than once, "
                 'each time under another message-id: two postings under one file',
                 f'the {len(files)} files list {listed:,} bytes; counted once per number, {once:,}'] + twice[:4]


BLOCK_LINE = re.compile(r'\[([^\]]+)\] → Blocked: (.*)$')  # the Health check's verdict, `[<first 25 of the name>]`
MISSING_VOLUMES = 'The NZB leaves out whole volumes of its RAR set, the lowest '  # #1084's reason


def _block_reasons(evidence, release):
    """Why Codename: Kaiju's check blocked the Source `release`, from its log's `→ Blocked:` lines (each once): the
    lines whose label begins the name (the check labels a Source by the first 25 characters of its NZB's name)."""
    out = []
    for line in evidence.kf_lines:
        m = BLOCK_LINE.search(line)
        if m and m.group(1).strip() and release.startswith(m.group(1).strip()) and m.group(2) not in out:
            out.append(m.group(2))
    return out


def _volume_left_out(body, name):
    """Whether the RAR volume `name` is missing from its set in the NZB, below the highest volume the set lists: keyed
    and ordered as _volume_sets does, so a name the NZB lists, or one past the set's last listed volume, is not."""
    entries = nzb_entries(body)
    sets = _volume_sets(entries)
    for key, listed in _volume_sets(entries + [(name, name, None)]).items():
        new = set(listed) - set(sets.get(key, {}))
        if new:
            return bool(sets.get(key)) and min(new) < max(sets[key])
    return False


@clue('blocked-sources-lack-rar-volumes', 'Did the check block every Source of a play with nothing to play because its '
      "NZB leaves out whole volumes of its RAR set, and does each NZB leave out the volume the check names?")
def blocked_sources_lack_rar_volumes(evidence, failure):
    """A play with nothing to play names no Source, so nzb-lacks-rar-volumes, which asks about the Source that failed,
    can't tell there (Case log nothing-to-play-gate-send-9fc87a3a: The Cat in the Hat's one Source, blocked by #1084's
    test). This asks, of each Source the play's check stopped (failed_sources): was it blocked (status), did
    Codename: Kaiju's log say for leaving out whole volumes (#1084's reason, whose rule knows the gaps that are none),
    does the NZB leave out the volume it names, and does nzb-lacks-rar-volumes say yes. Yes when every Source passes all
    four. No when one failed past its check or ended another way than blocked, was blocked for another reason, or names
    a volume the NZB lists. Can't tell when a name was checked from more than one indexer (failed_sources lists a name
    once and one NZB of it is read: the other may be whole), or a block line or an NZB is missing."""
    if failure.get('release') or failure.get('kind') != NOTHING:
        return CANT, [f"the failure is a {failure.get('kind')}, not a play with nothing to play"]
    failed = evidence.meta.get('failed_sources') or []
    if not failed:
        return CANT, ['no Source of the play failed its check, so there is no NZB to ask about']
    facts, untold = [], []
    for f in failed:
        release = f['release']
        if f.get('failed') != 'check':
            return NO, [f"{release}: not blocked by its check: it failed at {f.get('failed')}"]
        if f.get('status') != 'blocked':
            return NO, [f"{release}: its check ended {f.get('status')}, not blocked"]
        reasons = _block_reasons(evidence, release)
        other = [r for r in reasons if not r.startswith(MISSING_VOLUMES)]
        if other:
            return NO, [f'{release}: blocked by its check for another reason: {other[0]}']
        sources = sorted({s.get('source') or '' for s in evidence.steps
                          if s.get('step') == 'play_check' and s.get('title') == release and not s.get('ok')})
        if len(sources) > 1:
            untold.append(f"{release}: {len(sources)} Sources of the name were checked ({', '.join(sources)}), and only "
                          'one NZB of a name is read')
            continue
        if not reasons:
            untold.append(f"{release}: no line of Codename: Kaiju's log says why its check blocked it")
            continue
        body = evidence.nzb(release)
        if body is None:
            untold.append(f'{release}: no NZB of it was kept')
            continue
        named = [r[len(MISSING_VOLUMES):] for r in reasons]
        wrong = [n for n in named if not _volume_left_out(body, n)]
        if wrong:
            return NO, [f'{release}: its check calls {wrong[0]} left out, and the NZB lists it or no volume above it']
        got = run('nzb-lacks-rar-volumes', evidence, {'release': release})
        if got['answer'] == NO:
            return NO, [f"{release}: blocked by its check ({f.get('status')})"] + got['facts']
        if got['answer'] != YES:
            untold += [f"{release}: blocked by its check ({f.get('status')})"] + got['facts']
            continue
        facts += [f"{release}: blocked by its check ({f.get('status')})"] + got['facts']
    if untold:
        return CANT, untold
    return YES, facts


# --------------------------------------------------------------------------- live read-only Clues (#284)
#
# A live Clue asks the provider, read-only, about the Source's NZB: `(evidence, failure, usenet) -> (answer, facts)`,
# `usenet` the one connection (nntp.Usenet: STAT and BODY, nothing saved). Facts that fade (articles, retention) are
# asked once, right after the check (diagnosis.live_clues), and the answers kept in the evidence folder's live.json; the
# Clue registered under the same name in CLUES reads that kept answer, so a later diagnosis never asks again.

LIVE = {}
MISS, HAVE = 430, 223


def live_clue(name, question):
    """Registers a live Clue under `name` in LIVE, and in CLUES the reader of its kept answer."""
    def register(fn):
        LIVE[name] = fn
        clue(name, question)(lambda evidence, failure: kept_live_answer(evidence, failure, name))
        return fn
    return register


def kept_live_answer(evidence, failure, name):
    release = failure.get('release')
    if not release:
        return CANT, ['the failure names no Source, so no NZB was asked about']
    if evidence.live.get('error'):
        return CANT, [f"the live Clues could not run after this check: {evidence.live['error']}"]
    kept = ((evidence.live.get('clues') or {}).get(name) or {}).get(release)
    if kept is None:
        why = ('no NZB of it was kept' if evidence.nzb(release) is None else
               'it was not among the live Clues asked after this check' if evidence.live.get('clues') else
               'the live Clues did not run after this check')
        return CANT, [f'{name} was not asked live for {release}: {why}']
    return kept['answer'], [f"asked live at {evidence.live.get('t')}"] + list(kept['facts'])


def run_live(name, evidence, failure, usenet):
    """{'clue', 'answer', 'facts'} of one live Clue, asked now. A Clue that raises answers can't tell, with the error."""
    try:
        answer, facts = LIVE[name](evidence, failure, usenet)
    except Exception as e:  # noqa: BLE001  (a dropped connection never stops the other Clues)
        answer, facts = CANT, [br.scrub_text(f'the Clue failed: {type(e).__name__}: {e}')]
    return {'clue': name, 'answer': answer, 'facts': [fact(f) for f in facts]}


nzb_entries = nzbfile.entries  # [(subject, file name, segments)] of an NZB's bytes


def nzb_files(body):
    """[(file name, [(segment number, bytes, message-id)] in number order)] of an NZB's bytes (nzb_entries less the
    subject)."""
    return [(name, segs) for _, name, segs in nzb_entries(body)]


def _par2(name):
    return name.lower().endswith('.par2')


def _source_files(evidence, failure):
    """(the Source's non-par2 files from its kept NZB, or None, and the facts when there are none to ask about)."""
    release = failure.get('release')
    if not release:
        return None, ['the failure names no Source, so there is no NZB to ask about']
    body = evidence.nzb(release)
    if body is None:
        return None, [f'no NZB of {release} was kept']
    files = [(n, segs) for n, segs in nzb_files(body) if not _par2(n) and segs]
    if not files:
        return None, [f'the NZB of {release} lists no article outside its par2 files']
    return files, []


ENOUGH_MISSES = 10  # the sweep stops once this many articles answered 430: each costs the provider about 0.5 s (#284)
FIRST_WINDOW, LAST_WINDOW = 10, 100  # STATs per window: from 10, doubling while every answer is 223


def sweep(usenet, mids):
    """(codes so far, articles asked) of a STAT sweep over `mids` in growing windows, stopping after the window in which
    ENOUGH_MISSES articles have answered something other than 223; the articles that did are asked a second time, after
    the sweep, so a moment's 430 is not counted."""
    codes, window = [], FIRST_WINDOW
    while len(codes) < len(mids):
        got = usenet.stat(mids[len(codes):len(codes) + window])
        codes += got
        if sum(1 for c in codes if c != HAVE) >= ENOUGH_MISSES:
            break
        window = FIRST_WINDOW if any(c != HAVE for c in got) else min(window * 2, LAST_WINDOW)
    again = [i for i, c in enumerate(codes) if c != HAVE]
    for i, c in zip(again, usenet.stat([mids[i] for i in again]) if again else []):
        codes[i] = c
    return codes


@live_clue('articles-missing', "Are articles of the Source's files (par2 left out) missing on the provider: a STAT of "
           'every article, each miss asked again?')
def articles_missing(evidence, failure, usenet):
    files, facts = _source_files(evidence, failure)
    if files is None:
        return CANT, facts
    mids = [s[2] for _, segs in files for s in segs]
    codes = sweep(usenet, mids)
    at, per_file = 0, []
    for name, segs in files:
        mine = codes[at:at + len(segs)]
        at += len(segs)
        if mine:
            per_file.append((name, len(mine), sum(1 for c in mine if c == MISS), sum(1 for c in mine if c not in (HAVE, MISS))))
    missing, odd = sum(p[2] for p in per_file), sum(p[3] for p in per_file)
    asked = f'all {len(mids)}' if len(codes) == len(mids) else f'{len(codes)} of {len(mids)}'
    facts = [f'STAT of {asked} articles of {len(files)} file{'' if len(files) == 1 else 's'} (par2 left out): {missing} missing (430 when asked twice), '
             f'{odd} other answers' + ('' if len(codes) == len(mids) else
                                       f'; the sweep stopped once {ENOUGH_MISSES} had not answered 223')]
    facts += [f'{name}: {m} of the {n} articles asked missing' for name, n, m, _ in sorted(per_file, key=lambda p: -p[2])[:5] if m]
    if missing:
        return YES, facts
    return (CANT if odd or len(codes) < len(mids) else NO), facts


@live_clue('segment-crc-bad', "Does an article of the Source's biggest file come back damaged (its yEnc size or CRC32 "
           'not the ones its trailer names) although the provider has it?')
def segment_crc_bad(evidence, failure, usenet):
    files, facts = _source_files(evidence, failure)
    if files is None:
        return CANT, facts
    name, segs = max(files, key=lambda f: sum(s[1] for s in f[1]))
    picks = sorted({0, len(segs) // 2, len(segs) - 1})  # first, middle and last, as KaijuFlow's own check picks
    facts, damaged, read = [f'BODY of articles {", ".join(str(segs[i][0]) for i in picks)} of {name} ({len(segs)} '
                            'articles), checked in memory and dropped'], 0, 0
    for i in picks:
        got = usenet.body(segs[i][2])
        if got.get('code') != 222:
            facts.append(f"{name} article {segs[i][0]}: answer {got.get('code')}, not read")
            continue
        read += 1
        damaged += not got.get('intact')
        facts.append(f"{name} article {segs[i][0]}: {got.get('why')}")
    if damaged:
        return YES, facts
    return (NO if read == len(picks) else CANT), facts


@live_clue('rar-volume-start-unsigned', "Is the first RAR volume of the Source that starts without the RAR signature, "
           "read from the first article its NZB lists, one listed without its article 1 (AltMount having stopped the "
           "set at 'RAR signature not found')?")
def rar_volume_start_unsigned(evidence, failure, usenet):
    said, facts, stopped = _signature_stop(evidence, failure)
    if stopped is None:
        return said, facts
    volumes, _ = stopped
    facts.append('BODY of the first listed article of the RAR volumes in the order they are opened, until one starts '
                 'without a signature; its first bytes read, the rest dropped')
    for before, v in enumerate(volumes):
        start = usenet.start(v.mid)
        if start.get('code') != 222:
            return CANT, facts + [f"{v.name} article {v.first}: answer {start.get('code')}, not read; the {before} "
                                  'volumes before it start with a signature']
        head = start.get('head') or ''
        if len(head) < len(RAR_SIGNATURES[0]):
            return CANT, facts + [f'{v.name} article {v.first}: {len(head) // 2} bytes, too few to hold a RAR signature']
        if head.startswith(RAR_SIGNATURES):
            continue
        if v.first <= 1 or start['begin'] == 1:  # its start is listed, however the NZB numbers it: another cause (a
            # self-extracting stub too)
            return NO, facts + [f'{v.name}, read from its article {max(v.first, 1)}: starts {head[:16]}, no RAR signature at its start, '
                                'and the NZB lists it whole']
        return YES, facts + [f"{v.name}, read from article {v.first} (byte {start['begin']} of the volume): starts "
                             f'{head[:16]}, no RAR signature',
                             f'the {before} volumes before it start with one' if before else 'it is the first volume']
    return NO, facts + [f'each of the {len(volumes)} RAR volumes starts with a RAR signature']


# --------------------------------------------------------------------------- live indexer Clues (#287)
#
# A play with nothing to play has no Source and no NZB, so the Usenet Clues have nothing to ask; what fades is what the
# indexers hold. A live search Clue asks the indexers the play's own searches asked, through the stand-in in record mode
# on an empty store of its own (brainrun.StandinSearch; rules.md, "Every indexer request goes through the stand-in,
# untouched"), each request counted by the allowance: `(evidence, failure, search) -> (answer, facts)`, `search(slug,
# params)` giving (status, body), or None when the indexer could not be reached. It is asked once per nothing-to-play
# play right after the check (diagnosis.live_searches), its answer kept in the evidence folder's live.json under `play`,
# and the Clue registered under the same name in CLUES reads that kept answer. One that may ask many pages (READS_PAGES)
# is given `spare(slug)` too, what the allowance lets it ask.

LIVE_SEARCH = {}
READS_PAGES = set()  # the live search Clues that may ask many pages: each is given `spare` too (run_live_search)
NOTHING = 'nothing to play'


def live_search_clue(name, question, reads_pages=False):
    """Registers a live search Clue under `name` in LIVE_SEARCH (`reads_pages`: in READS_PAGES too), and in CLUES the
    reader of its kept answer."""
    def register(fn):
        LIVE_SEARCH[name] = fn
        if reads_pages:
            READS_PAGES.add(name)
        clue(name, question)(lambda evidence, failure: kept_play_answer(evidence, failure, name))
        return fn
    return register


def kept_play_answer(evidence, failure, name):
    if failure.get('release') or failure.get('kind') != NOTHING:
        return CANT, [f"the failure is a {failure.get('kind')}, not a play with nothing to play, so the indexers were not "
                      'asked about it']
    play = evidence.live.get('play')
    if not play:
        return CANT, [f'{name} was not asked live: the live searches did not run after this check']
    if play.get('error'):
        return CANT, [f"the live searches could not run after this check: {play['error']}"]
    kept = (play.get('clues') or {}).get(name)
    if kept is None:
        return CANT, [f'{name} was not asked live after this check']
    return kept['answer'], [f"asked live at {play.get('t')}"] + list(kept['facts'])


def live_search_order():
    """The live search Clues' names in the order they are asked: one that reads pages last, so what it leaves of the
    allowance is not asked away after it."""
    return sorted(LIVE_SEARCH, key=lambda name: (name in READS_PAGES, name))


def run_live_search(name, evidence, failure, search, spare=None):
    """{'clue', 'answer', 'facts'} of one live search Clue, asked now, and `read` when it says which searches it read to
    their end (season-pack-search). `spare(slug)` is (how many searches the indexer may still be asked today, '') or
    (None, why it is not known): a Clue in READS_PAGES asks no more than that. A Clue that raises answers can't tell,
    with the error."""
    try:
        more = (spare or (lambda slug: (None, 'its allowance was not given')),) if name in READS_PAGES else ()
        answer, facts, *read = LIVE_SEARCH[name](evidence, failure, search, *more)
    except Exception as e:  # noqa: BLE001  (an indexer that drops the connection never stops the other Clues)
        answer, facts, read = CANT, [br.scrub_text(f'the Clue failed: {type(e).__name__}: {e}')], []
    return {'clue': name, 'answer': answer, 'facts': [fact(f) for f in facts], **({'read': read[0]} if read else {})}


# a HIT (a replayed answer) ends with its wait_ms, the others with their status or from=
STANDIN_REQUEST = re.compile(r'^(RECORD|HIT|MISS|ERROR) (\S+) api (\S.*?)(?: -> (\d+)\b.*| wait_ms=.*| from=.*)?$')
# a search the indexer met with its limit, or the stand-in refused: no answer kept (indexer_standin.py)
STANDIN_UNANSWERED = re.compile(r'^(?:LIMIT_REACHED indexer=(\S+) at=\S+ status=\d+|REFUSED (\S+)) api (\S.*?)'
                                r'(?: \(token leads to another host\))?(?: from=.*)?$')
ITEM = re.compile(rb'<item\b.*?</item>', re.DOTALL)
TAG = r'<{0}\b[^>]*>(.*?)</{0}>'
ATTR = re.compile(r'<newznab:attr\s+name="([^"]*)"\s+value="([^"]*)"')
ENCLOSURE_LENGTH = re.compile(r'<enclosure\b[^>]*\blength="(\d+)"')
YEAR = re.compile(r'(?<![A-Za-z0-9])((?:19|20)\d\d)(?![A-Za-z0-9])')
# a name holding one of these is an episode, a season or a part of a series: never the film
EPISODE = re.compile(r'(?<![A-Za-z0-9])(?:S\d{1,2}[ ._-]*E\d{1,4}|S\d{1,2}|E\d{2,4}|ep\.?[ ._-]*\d+|episode|season'
                     r'|\d{1,2}x\d{2,3})(?![A-Za-z0-9])|\s-\s\d{1,4}(?=\s|$|\[|\()', re.IGNORECASE)
# where a release name's own words end and its tags begin (a year ends them too)
TAG_WORDS = {'480p', '576p', '720p', '1080p', '1080i', '2160p', '4k', 'uhd', 'hd', 'sd', 'bluray', 'bdrip', 'brrip',
             'bdremux', 'remux', 'web', 'webrip', 'webdl', 'hdtv', 'dvdrip', 'dvd', 'hdrip', 'x264', 'x265', 'h264', 'h265',
             'hevc', 'avc', 'hdr', 'hdr10', 'dv', 'proper', 'repack', 'internal', 'multi', 'dual', 'uncut', 'extended',
             'remastered', 'imax', '10bit', 'aac', 'ddp', 'dts', 'ac3', 'subbed', 'dubbed', 'complete'}
# not a service's tag (NF, AMZN): `Battle.Through.the.Heavens.NF.182` is an episode whose number follows it
FILLER = {'movie', 'film', 'the', 'of', 'a', 'an', 'and'}  # words a film's release may add to its name
HITS_SHOWN = 5
TOTAL = re.compile(rb'<newznab:response\b[^>]*\btotal="(\d+)"')
SEARCH_LIMIT = 100  # results asked per search: one request each, however many come back


def words(text):
    return re.findall(r'[a-z0-9]+', text.lower().replace('&', ' and '))  # `Fast & Furious` is `Fast.and.Furious`


def main_name(label):
    """The title's main name, the part of its label before a subtitle (`Battle Through the Heavens: The Battle of Two
    Emperors` -> `Battle Through the Heavens`): what a release names first, the subtitle often in other words."""
    return re.split(r':\s| - ', label, maxsplit=1)[0].strip()


def play_searches(evidence):
    """[(slug, {param: value}, status or None)] of every api request the play sent the stand-in, from its logs/standin.log,
    in order; status None for one with no answer kept (a MISS, a LIMIT_REACHED, a REFUSED)."""
    out = []
    path = os.path.join(evidence.folder, 'logs', 'standin.log')
    try:
        with open(path, errors='replace') as f:
            lines = f.read().splitlines()
    except OSError:
        return out
    for line in lines:
        m, gone = STANDIN_REQUEST.match(line.strip()), STANDIN_UNANSWERED.match(line.strip())
        if not (m or gone):
            continue
        slug, request = (m.group(2), m.group(3)) if m else (gone.group(1) or gone.group(2), gone.group(3))
        # the log writes values decoded: split only before a parameter's name, so `q=Fast & Furious 2009` stays whole
        params = dict(p.split('=', 1) if '=' in p else (p, '') for p in re.split(r'&(?=[A-Za-z_]+=)', request))
        status = None if gone else int(m.group(4)) if m.group(4) else (200 if m.group(1) == 'HIT' else None)
        out.append((slug, params, status))
    return out


def kept_answer(evidence, slug, params):
    """The bytes of the play's kept answer (answers/<slug>/) to one search, or None when it was not kept."""
    d = os.path.join(evidence.folder, 'answers', slug)
    request = 'api ' + '&'.join(f'{k}={v}' for k, v in params.items())
    try:
        names = sorted(n[:-len('.meta.json')] for n in os.listdir(d) if n.endswith('.meta.json'))
    except OSError:
        return None
    for n in names:
        try:
            with open(os.path.join(d, n + '.meta.json')) as f:
                if json.load(f).get('request') != request:
                    continue
            with open(os.path.join(d, n + '.body'), 'rb') as f:
                return f.read()
        except (OSError, ValueError):
            continue
    return None


def hits(body):
    """[{'title', 'categories' (the <category> text, then each newznab category), 'size' (bytes or None), 'imdb', 'show'
    (its `tvtitle`)}] of a newznab search answer's items."""
    import html
    out = []
    for raw in ITEM.findall(body):
        item = raw.decode('utf-8', 'replace')
        title = re.search(TAG.format('title'), item, re.DOTALL)
        text = re.search(TAG.format('category'), item, re.DOTALL)
        attrs = [(k, html.unescape(v)) for k, v in ATTR.findall(item)]
        size = next((v for k, v in attrs if k == 'size'), None) or (ENCLOSURE_LENGTH.search(item) or [None, None])[1]
        out.append({'title': html.unescape(title.group(1).strip()) if title else '',
                    'categories': ([html.unescape(text.group(1).strip())] if text and text.group(1).strip() else [])
                    + [v for k, v in attrs if k == 'category'],
                    'size': int(size) if size and size.isdigit() else None,
                    'imdb': next((v for k, v in attrs if k == 'imdb'), None),
                    'show': next((v for k, v in attrs if k == 'tvtitle' and v.strip()), None)})
    return out


def release_of(name, title, names, year):
    """(True, why) when the release `name` is of the film: its name, after any leading [group] tags, begins with the
    title's main name, and every word after it up to its first tag (a resolution, a source, a codec, a year, a bracket)
    is a word of the title's names or `movie`, `film`, `the`, `of`, `a`, `an`, `and`; it holds no episode or season
    marker (SxxEyy, Sxx, Exx, epN, `- 219`), and no year other than the play's; a marker or a number that is a word of
    the title's names (`Star Wars: Episode IV`, `Blade Runner 2049`) is the title's own. Else (False, why). Search Flow's
    copy is `yearlessFilmMatch` (src/parsers/searchFlow.ts, #345); the quick check's judge passes a maybe film by it
    (#359)."""
    import namefold
    if namefold.is_leftover_only(title, name):
        return False, f'a name not beginning with {main_name(title)}'
    usable = [n for n in names if not namefold.is_leftover_only(n, name)]
    head = re.sub(r'^\s*"?(?:\s*[\[(【][^\])】]*[\])】])+', '', name)
    own = {w for n in [title, *usable] for w in words(n)}
    marker = next((m for m in EPISODE.finditer(name) if not set(words(m.group(0))) <= own), None)
    if marker:
        return False, f'an episode or season marker ({marker.group(0).strip()})'
    other = [y for y in YEAR.findall(name) if y != str(year) and y not in own]
    if other:
        return False, f'another year ({other[0]})'
    head = re.split(r'[\[(【]', head, maxsplit=1)[0]
    got, main = words(head), words(main_name(title))
    if not main or got[:len(main)] != main:
        return False, f'a name not beginning with {main_name(title)}'
    allowed = FILLER | {w for n in usable for w in words(n)}
    for w in got[len(main):]:
        if w in TAG_WORDS or YEAR.fullmatch(w) or re.fullmatch(r'\d{3,4}p', w):
            break
        if w not in allowed:
            return False, f'a word not in the title\'s names ({w})'
    return True, ''


def _read(body):
    """(the hits of a newznab answer, its total as it says it, or None when it says none)."""
    items, total = hits(body), TOTAL.search(body)
    return items, int(total.group(1)) if total else None


def _cut(items, total, offset=0):
    """How an answer was read only in part, or None when it was read whole: its total larger than the hits read (from
    `offset` on), or no total and a full page (SEARCH_LIMIT hits), which may be cut short."""
    if total is not None:
        return f'{len(items)} of its {total} hits' if total > len(items) + offset else None
    return f'{len(items)} hits, a full page with no total' if len(items) >= SEARCH_LIMIT else None


def _gb(size):
    return f'{size / 1e9:.1f} GB' if size else 'size not given'


def _missed_by(hit, params):
    """Why one of the play's searches did not return `hit`: its year not in the name, its category not the hit's, a word
    of its query not in the name, or an id the hit does not carry."""
    why, name = [], words(hit['title'])
    q = params.get('q')
    if q:
        qw = words(q)
        if qw and YEAR.fullmatch(qw[-1]) and qw[-1] not in name:
            why.append(f'the year {qw[-1]}, not in the name')
            qw = qw[:-1]
        lacking = [w for w in qw if w not in name]
        if lacking:
            why.append(f"the words {', '.join(lacking)}, not in the name")
    cat = params.get('cat')
    if cat:
        wanted = cat.split(',')
        nums = [c for c in hit['categories'] if c.isdigit()]
        if nums and not any(n == w or (w.endswith('000') and n[:1] == w[:1]) for n in nums for w in wanted):
            why.append(f"category {cat}, not {'/'.join(nums)}")
    if params.get('imdbid') and (hit.get('imdb') or '').lstrip('t') != params['imdbid'].lstrip('t'):
        why.append('no IMDb id on the hit' if not hit.get('imdb') else f"the hit's IMDb id {hit['imdb']}")
    return why


def _search_text(params):
    return '&'.join(f'{k}={v}' for k, v in params.items() if k != 'extended')


@live_search_clue('search-missed-yearless-release',
                  "Did a search with no year and no category find a release of the title that the play's own searches "
                  'did not?')
def search_missed_yearless_release(evidence, failure, search):
    """One `t=search&q=<main name>` (no year, no category, up to SEARCH_LIMIT results) of each indexer the play's own
    searches asked: one search per indexer, two with two switched on. Yes when a hit is a release of the film
    (release_of) that none of the play's kept answers holds, with which of its searches missed it and why; no when no
    hit is in answers read whole (an indexer's total no larger than the hits it gave); can't tell when an indexer answered
    with an error or its limit, when an answer was read only in part (its first SEARCH_LIMIT of a larger total) and held
    none (owner's pick, 2026-11-30), or when a play's answer was not kept and a hit might be in it. A series' episode is not asked about: its matching is another question."""
    if failure.get('release') or failure.get('kind') != NOTHING:
        return CANT, [f"the failure is a {failure.get('kind')}, not a play with nothing to play"]
    meta = evidence.meta
    title_type, title = evidence.title_type, meta.get('label') or ''
    if title_type != 'movie':
        return CANT, [f'{title} is not a film: only a film is asked about']
    own = play_searches(evidence)
    slugs = list(dict.fromkeys(slug for slug, _, _ in own))
    if not slugs:
        return CANT, ['the play sent the stand-in no search, so no indexer is known to ask']
    years = [w for _, p, _ in own for w in words(p.get('q', ''))[-1:] if YEAR.fullmatch(w) and w not in words(title)]
    year = years[0] if years else None
    if year is None:
        return CANT, ["the play's searches name no year (no name search ending in one), so a release's year cannot be "
                      "compared with the play's"]
    names = [title] + list(dict.fromkeys(' '.join(words(p['q'])[:-1] if year and words(p['q'])[-1:] == [year]
                                                  else words(p['q'])) for _, p, _ in own if p.get('q')))
    kept, unkept = set(), []
    for slug, params, status in own:
        body = kept_answer(evidence, slug, params)
        if body is None and status == 200:  # an ERROR or a MISS gave KaijuFlow no hit to hold
            unkept.append((slug, f"{slug} {_search_text(params)}"))
        elif body is not None:
            kept |= {(slug, h['title']) for h in hits(body)}
    main = main_name(title)
    facts = [f"searched {', '.join(slugs)}: t=search&q={main} (no year, no category, up to {SEARCH_LIMIT} hits)",
             f'a hit counts when its name, after any [group] tag, begins with {main}, adds only words of the title\'s '
             f"names (or movie, film) before its tags, and holds no episode or season marker and no year but {year or 'none'}"]
    found, trouble, other, partial = [], [], {}, []
    for slug in slugs:
        items, total, why = _ask_indexer(search, slug, main)
        if why:
            trouble.append(why)
            continue
        mine = 0
        for h in items:
            ok, why = release_of(h['title'], title, names, year)
            if not ok:
                why = why.split(' (')[0]
                other[why] = other.get(why, 0) + 1
                continue
            mine += 1
            if (slug, h['title']) not in kept and (slug, h['title']) not in [(s, x['title']) for s, x in found]:
                found.append((slug, h))
        cut = _cut(items, total)
        if cut:  # only part of the answer was read: the rest may hold a release of the film (owner's pick, 2026-11-30)
            partial.append(f'{slug}: {cut} were read, so a missed release may be among the rest')
        of = f' of {total}' if cut and total is not None else ''
        facts.append(f'{slug}: {len(items)} hits{of}, {mine} of them a release of the film')
    if other:
        facts.append('not counted: ' + ', '.join(f'{n} with {why}' for why, n in sorted(other.items(), key=lambda x: -x[1])))
    shown = []
    for slug, h in found[:HITS_SHOWN]:
        has_year = f'the year {year} in its name' if year and year in words(h['title']) else 'no year in its name'
        shown.append(f"{slug}: {h['title']} (category {', '.join(h['categories']) or 'not given'}; {_gb(h['size'])}; "
                     f'{has_year})')
    for slug in dict.fromkeys(s for s, _ in found):
        theirs = [h for s, h in found if s == slug]
        for s, params, _ in own:
            if s != slug:
                continue
            why = list(dict.fromkeys(w for h in theirs for w in _missed_by(h, params)))
            shown.append(f"the play's search of {slug} {_search_text(params)} missed "
                         f"{'it' if len(theirs) == 1 else f'these {len(theirs)}'}: {'; '.join(why) or 'no reason in their names or categories'}")
    unkept = [text for slug, text in unkept if slug in {s for s, _ in found}]  # only its own indexer's could hold a hit
    if found and not unkept:
        return YES, facts + [f"{len(found)} release name{'' if len(found) == 1 else 's'} of the film that the play's "
                             'answers did not hold' + (f' (the first {HITS_SHOWN} below)' if len(found) > HITS_SHOWN else '')] + shown
    if found:
        return CANT, facts + shown + [f"the play's answer to {u} was not kept, so it may hold them" for u in unkept[:3]]
    if trouble or partial:
        return CANT, facts + partial + trouble
    return NO, facts + ['no hit is a release of the film the play\'s answers did not hold']


def _kept_hits(evidence, own):
    """({(slug, release name)} of every item in the play's kept answers to its searches `own` (play_searches), [the slugs
    whose answered search was not kept, so it may hold more])."""
    kept, unkept = set(), []
    for slug, params, status in own:
        body = kept_answer(evidence, slug, params)
        if body is None and status == 200:  # an ERROR or a MISS gave Codename: Kaiju no hit to hold
            unkept.append(slug)
        elif body is not None:
            kept |= {(slug, h['title']) for h in hits(body)}
    return kept, unkept


def _ask_indexer(search, slug, q):
    """One live `t=search&q=<q>` (no category, up to SEARCH_LIMIT hits) of one indexer through the stand-in: (its hits,
    its total or None (_read), None), or ([], None, why) when it did not answer, is at its limit or answered with an
    error."""
    return _ask(search, slug, {'t': 'search', 'q': q, 'extended': '1', 'limit': str(SEARCH_LIMIT)})


def _ask(search, slug, params):
    """One live request of one indexer, answered as _ask_indexer says."""
    import indexer_standin  # the stand-in's own reading of a limit and an error answer
    got = search(slug, params)
    if got is None:
        return [], None, f'{slug} did not answer'
    status, body = got
    if indexer_standin.is_limit(status, body):
        return [], None, f'{slug} says its limit is reached ({status})'
    if status != 200 or indexer_standin.has_error(body):
        return [], None, f'{slug} answered {status} with an error'
    return (*_read(body), None)


def native_names(evidence):
    """The native-script names the title lookup knew for the play's title (rules.md "Names are searched in Latin letters
    only": never asked), as KaijuFlow's search line tagged them (`other_names`, from `native`); None when the play wrote
    no such line (its dev switch off, or a KaijuFlow before #369's fix-up 3)."""
    said = [s.get('other_names') for s in evidence.steps if s.get('step') == 'search' and 'other_names' in s]
    if not said:
        return None
    return list(dict.fromkeys(n['name'] for names in said for n in names or [] if n.get('from') == 'native' and n.get('name')))


def native_release_of(release, native, label):
    """Whether the release `release`, posted under the native name, is the play's episode by Nigella's rules: the
    native name whole in its name (composed, case aside), followed by its season and episode marker (a year may stand
    between), the label's (`S01E02`) or a pack of its season; (ok, why)."""
    import quickcheck  # the judge's own reading of a release's markers (it imports this module)
    m = quickcheck.EPISODE_LABEL.match(label or '')
    if not m:
        return False, 'not an episode'
    fold = lambda s: unicodedata.normalize('NFC', s).casefold()  # noqa: E731
    at = re.search(r'(?<!\w)' + re.escape(fold(native)) + r'(?!\w)', re.sub(r'[._]', ' ', fold(release)))
    if not at:
        return False, 'not the native name'
    after = quickcheck.words(re.sub(r'[._]', ' ', fold(release))[at.end():])
    after = after[1:] if after and re.fullmatch(r'(19|20)\d\d', after[0]) else after  # a year may stand between
    if not after or not re.fullmatch(r's\d{1,3}(e\d{1,4})*|\d{1,2}x\d{2,3}', after[0]):
        return False, 'the native name not followed by a season or episode'
    season, episode = int(m.group(2)), int(m.group(3))
    episodes, seasons = quickcheck._markers(after)
    if (season, episode) in episodes or (not episodes and season in seasons):
        return True, ''
    return False, 'another episode or no episode marker'


@live_search_clue('posted-under-native-name',
                  'Did a search by the native name, which Codename: Kaiju never asks by, find a release of the right episode '
                  "that the play's own searches did not?")
def posted_under_native_name(evidence, failure, search):
    """One `t=search&q=<native name>` (composed, NFC; no category, up to SEARCH_LIMIT results) of each indexer the
    play's own searches asked, for each native-script name the title lookup knew (#477, the Latin-only grilling of
    2026-12-02). Yes when a hit is the play's episode (native_release_of) that none of the play's kept answers holds;
    no when the title has no native name, or no such hit is in answers read whole; can't tell when an indexer answered
    with an error or its limit, when an answer was read only in part and held none, or when the play wrote no line of
    its other names. An episode's play only: a film's matching is another question."""
    if failure.get('release') or failure.get('kind') != NOTHING:
        return CANT, [f"the failure is a {failure.get('kind')}, not a play with nothing to play"]
    meta = evidence.meta
    title_type, label = evidence.title_type, (meta.get('title') or [None, None, ''])[2]
    if title_type != 'series':
        return CANT, [f'{label} is not an episode: only an episode is asked about']
    natives = native_names(evidence)
    if natives is None:
        return CANT, ["the play's search wrote no line of the title's other names, so its native names are not known"]
    if not natives:
        return NO, ['the title lookup knew no native-script name for it, so it cannot be posted under one']
    own = play_searches(evidence)
    slugs = list(dict.fromkeys(slug for slug, _, _ in own))
    if not slugs:
        return CANT, ['the play sent the stand-in no search, so no indexer is known to ask']
    kept, unkept = _kept_hits(evidence, own)
    facts = [f"searched {', '.join(slugs)} by {', '.join(natives)} (composed; no category, up to {SEARCH_LIMIT} hits)"]
    found, trouble, partial, other = [], [], [], {}
    for native in natives:
        q = unicodedata.normalize('NFC', native)
        for slug in slugs:
            items, total, why = _ask_indexer(search, slug, q)
            if why:
                trouble.append(why)
                continue
            mine = 0
            for h in items:
                ok, why = native_release_of(h['title'], q, label)
                if not ok:
                    other[why] = other.get(why, 0) + 1
                    continue
                mine += 1
                if (slug, h['title']) not in kept and (slug, h) not in found:
                    found.append((slug, h))
            cut = _cut(items, total)
            if cut:
                partial.append(f'{slug}: {cut} for {q} were read, so a missed release may be among the rest')
            facts.append(f'{slug}: {len(items)} hits for {q}, {mine} of them {label}')
    if other:
        facts.append('not counted: ' + ', '.join(f'{n} {why}' for why, n in sorted(other.items(), key=lambda x: -x[1])))
    shown = [f"{slug}: {h['title']} (category {', '.join(h['categories']) or 'not given'}; {_gb(h['size'])})"
             for slug, h in found[:HITS_SHOWN]]
    if found and not [s for s in unkept if s in {x for x, _ in found}]:
        return YES, facts + [f"{br.plural(len(found), 'release name')} of {label} posted under its "
                             "native name that the play's answers did not hold"] + shown
    if found:
        return CANT, facts + shown + [f"the play's answer from {s} was not kept, so it may hold them" for s in unkept[:3]]
    if trouble or partial:
        return CANT, facts + partial + trouble
    return NO, facts + [f'no hit is {label} posted under its native name']


def _episode_of(evidence):
    """(the drawn title [type, id, label, kind, date], its show's name, (season, episode)) of an episode's play, or None
    for a film or a label that names no episode."""
    import quickcheck  # the judge's own reading of an episode's label (it imports this module)
    title = _drawn(evidence)
    m = quickcheck.EPISODE_LABEL.match(title[2] or '') if title and title[0] == 'series' else None
    return (title, m.group(1), (int(m.group(2)), int(m.group(3)))) if m else None


def _drawn_item(evidence):
    """The drawn episode as episode_item.read takes it, or None for a film or a label that names no episode."""
    drawn = _episode_of(evidence)
    if not drawn:
        return None
    title, show, (season, episode) = drawn
    names = searched_names(evidence.steps) or []
    others = [n for s in evidence.steps if s.get('step') == 'search' for n in s.get('other_names') or []]
    known = [n for n in (x.get('name') if isinstance(x, dict) else x for x in others) if n and n not in names]
    # `Brothers E354`, `Doraemon 1353`: the episode counted straight through
    asked = [re.search(r'\sE?0*(\d{1,4})$', p.get('q', '')) for _, p, _ in play_searches(evidence)]
    return episode_item.Drawn(title, show, names, list(dict.fromkeys(known)), season, episode, {int(m.group(1)) for m in asked if m})


def _pages(evidence, own):
    """{(slug, search text): a search of the play's} over its pages, in the order first asked: 'params' (its request, less
    any offset), 'pages' [(text, hits)] of every page answered and kept, 'lacking' [(text, why)] of the others, 'total'
    the largest an answer said, or None, 'by_offset' {offset: hits}, a page asked twice once, and 'read' how many hits
    those hold."""
    out = {}
    for slug, params, status in own:
        first = {k: v for k, v in params.items() if k != 'offset'}
        page = out.setdefault((slug, _search_text(first)), {'params': first, 'pages': [], 'lacking': [], 'total': None,
                                                          'by_offset': {}})
        text = f'{slug}, {_search_text(params)}'
        body = kept_answer(evidence, slug, params) if status == 200 else None
        if body is None:
            page['lacking'].append((text, 'was not answered' if status != 200 else 'was answered but not kept'))
            continue
        items, total = _read(body)
        page['pages'].append((text, items))
        page['total'] = max((t for t in (page['total'], total) if t is not None), default=None)
        offset = int(params.get('offset') or 0)
        page['by_offset'][offset] = max(page['by_offset'].get(offset, []), items, key=len)
    for page in out.values():
        page['read'] = sum(map(len, page['by_offset'].values()))
    return out


def _cut_with_no_total(page):
    """Whether a search of _pages gave no total and may have been cut short: its last page full, or its first not kept."""
    return page['total'] is None and bool(page['pages']) and (
        0 not in page['by_offset'] or len(page['by_offset'][max(page['by_offset'])]) >= SEARCH_LIMIT)


def _for_episode(params, season, episode, aired):
    """Whether one of the play's searches asks for the episode itself: an ID search of its season and episode, or a
    name search holding its SxxEyy or its air date."""
    if params.get('t') == 'tvsearch' and params.get('season') == str(season) and params.get('ep') == str(episode):
        return True
    q = words(params.get('q', ''))
    date = words(aired or '')
    return f's{season:02d}e{episode:02d}' in q or (len(date) == 3 and any(q[i:i + 3] == date for i in range(len(q))))


def _rest_read_live(evidence):
    """{(slug, search text)} of the play's searches whose unread pages season-pack-search read live to the end and found
    no pack or episode in, when its kept answer is no; none for any other answer, whatever it read."""
    kept = ((evidence.live.get('play') or {}).get('clues') or {}).get('season-pack-search') or {}
    return {(x['indexer'], x['search']) for x in kept.get('read') or []} if kept.get('answer') == NO else set()


@clue('indexer-answer-names-episode',
      "Does an item in the play's kept indexer answers name the drawn episode of the drawn show?")
def indexer_answer_names_episode(evidence, failure):
    """Whether an indexer gave the play the drawn episode at all (#829; Casebook episode-not-on-indexers-namesake-packs).
    Yes when an item of a kept answer is the episode by the check's own title rule (quickcheck.right_title): the show's
    name, or a name the play searched by, starting a name of its own and followed by the episode's SxxEyy or its air
    date. No only when no item is, every search the play sent was answered, kept and read whole (its pages added up, or
    the rest of it read live by season-pack-search, when that answered no: _rest_read_live), and each indexer it asked has
    a search for the episode itself (_for_episode). Can't tell otherwise, and when an item
    may hold the episode though the rule does not read it as the episode (#843, episode_item.read): a pack of its season
    (a namesake's `Doctors.S01` looks the same), or an item that could be it though the rule turns it away
    (`Show.CA.S01E02`, `Show.S0102`: the rule is Search Flow's own, so a miss by it would be Codename: Kaiju's; a
    namesake's `Casualty.1900s.S01E02` is not the episode, #868), or when the play wrote no line of the names it searched by. An
    episode's play only. No says only what the play's own searches could find: a post under a name it never asked
    (short-name-episode-search) is another question."""
    drawn = _drawn_item(evidence)
    if not drawn:
        return CANT, [f"{evidence.meta.get('label') or 'the title'} is not an episode: only an episode is asked about"]
    title, show, names, season, episode = drawn.title, drawn.show, drawn.names, drawn.season, drawn.episode
    own = play_searches(evidence)
    if not own:
        return CANT, ['the play sent the stand-in no search, so no indexer answer is known']
    marker = f'S{season:02d}E{episode:02d}'
    facts = [f"an item counts when it names {title[2]} by the check's title rule: {' or '.join([show, *names])}, then "
             f'{marker}' + (f' or its air date {title[4]}' if title[4] else '')]
    found, near, gaps, pages = [], [], [], _pages(evidence, own)
    rest_read = _rest_read_live(evidence)
    for key, page in pages.items():
        if key not in rest_read:
            gaps += [f"the play's search {text} {why}, so it may hold the episode" for text, why in page['lacking']]
        for text, h in ((text, h) for text, items in page['pages'] for h in items):
            what, why = episode_item.read(h['title'], drawn)
            if what == episode_item.EPISODE:
                found.append(f"{text}: {h['title']}")
            elif what:
                near.append(f"{text}: {h['title']} {why}")
    found = list(dict.fromkeys(found))
    if found:
        return YES, facts + [f"{br.plural(len(found), 'item')} of the kept answers {'names' if len(found) == 1 else 'name'} "
                             f'{title[2]}'] + found[:HITS_SHOWN]
    if searched_names(evidence.steps) is None:
        gaps.append("the play's search wrote no line of the names it searched by, so an item under one cannot be read")
    whole = set()
    for (slug, text), page in pages.items():
        if (slug, text) in rest_read:
            facts.append(f'season-pack-search read the rest of {slug}, {text} live')
        elif page['total'] is not None and page['total'] > page['read']:
            gaps.append(f"the play's search {slug}, {text} was read only in part ({page['read']} of its {page['total']} hits), "
                        'so the rest may hold the episode')
        elif _cut_with_no_total(page):
            gaps.append(f"the play's search {slug}, {text} gave no total and a full page or no first one, so it may have been cut short")
        elif page['pages'] and _for_episode(page['params'], season, episode, title[4]):
            whole.add(slug)
    gaps += [f'no search of {slug} for the episode itself was read whole, so its answers may have left it out'
             for slug in dict.fromkeys(s for s, _, _ in own) if slug not in whole]
    near = list(dict.fromkeys(near))
    if near or gaps:
        return CANT, facts + near[:HITS_SHOWN] + gaps[:3]
    return NO, facts + [f"every indexer's search for the episode itself was read whole: {', '.join(sorted(whole))}",
                        f"no item of the {sum(1 for _, _, st in own if st == 200)} kept answers names {title[2]}"]

# src/parsers/usenetSearcher.ts: the season pack filter's count line of one indexer's answer, then a line per release it cut
PACK_FILTER = re.compile(r'📦 \[[^\]]+\] Season pack filter: \d+ → \d+ \(removed \d+ mismatches\)$')
CUT_RELEASE = re.compile(r'✂️\s+(.+)$')


def _cut_by_pack_filter(lines):
    """{release: its line} of every release the season pack filter cut, from Codename: Kaiju's log, or None when the log
    holds no line of that filter. Other filters list what they cut the same way, so only the lines right after the season
    pack filter's own count line are its."""
    cut, reading, seen = {}, False, False
    for line in lines:
        if PACK_FILTER.search(line):
            reading = seen = True
            continue
        m = CUT_RELEASE.search(line) if reading else None
        if m:
            cut.setdefault(m.group(1).strip(), line)
        else:
            reading = False
    return cut if seen else None


@clue('episode-cut-inside-multi-episode-files',
      "Did the indexers give the drawn episode only inside files of several episodes, and did Codename: Kaiju's season pack "
      'filter cut every one of them?')
def episode_cut_inside_multi_episode_files(evidence, failure):
    """Why a play's list lacks an episode an indexer gave it (Case log nothing-to-play-indexer-page-1ee0d82c, cause 3):
    indexer-answer-names-episode says only that an answer held it, whatever dropped it later. Yes when every item of the
    kept answers that names the episode names other episodes of its season too (`S04E28E29E30`, `S04E28-E30`), and the log
    lists each among the season pack filter's cuts. No when an item names the episode alone, as a season pack filter is
    not what should have kept it, or when the filter did not cut one of them: something else did. (The app lists what its
    name rule cut from the same answer under the same line; a multi-episode file would not have passed the filter either
    way.) The answer of
    indexer-answer-names-episode when that is not yes, and can't tell when the log has no line of the filter."""
    if failure.get('release') or failure.get('kind') != NOTHING:
        return CANT, [f"the failure is a {failure.get('kind')}, not a play with nothing to play"]
    given = run('indexer-answer-names-episode', evidence, failure)
    if given['answer'] != YES:
        return given['answer'], given['facts']
    drawn = _drawn_item(evidence)
    items = list(dict.fromkeys(h['title'] for page in _pages(evidence, play_searches(evidence)).values()
                               for _, found in page['pages'] for h in found
                               if episode_item.read(h['title'], drawn)[0] == episode_item.EPISODE))
    alone = [t for t in items if len({e for s, e in episodes_named(t) if s == drawn.season}) < 2]
    if alone:
        return NO, [f'{alone[0]}: names no other episode of the season, so it is no multi-episode file']
    cut = _cut_by_pack_filter(evidence.kf_lines)
    if cut is None:
        return CANT, ["Codename: Kaiju's log has no line of the season pack filter"]
    kept = [t for t in items if t.strip() not in cut]
    if kept:
        return NO, [f'{kept[0]}: not among the releases the season pack filter cut']
    return YES, [f"{br.plural(len(items), 'release')} of the kept answers {'holds' if len(items) == 1 else 'hold'} the episode, "
                 'each inside a multi-episode file the season pack filter cut'] + [cut[t.strip()] for t in items[:HITS_SHOWN]]


def short_names(steps):
    """TVDB's short names of the title the play's search line says Kaiju Search may ask by (`other_names`, `ask`
    `short`, #611's 'Jimmy Fallon'), or None when no search line carries the field."""
    lines = [s for s in steps if s.get('step') == 'search' and 'other_names' in s]
    if not lines:
        return None
    return list(dict.fromkeys(n['name'] for s in lines for n in s.get('other_names') or []
                              if isinstance(n, dict) and n.get('ask') == 'short' and n.get('name')))


@live_search_clue('short-name-episode-search',
                  "Did a search by TVDB's short name with the episode's marker or its season, which Kaiju Search never "
                  "asks (it asks the short name with the air date only), find the episode the play's own searches did "
                  'not?')
def short_name_episode_search(evidence, failure, search):
    """`t=search&q=<short name> SxxEyy` and `q=<short name> Sxx` (no category, up to SEARCH_LIMIT results) of each
    indexer the play's own searches asked, for each of TVDB's short names (short_names; #829: This Hour Has 22
    Minutes, '22 Minutes'): the alias fallback (src/addon/searchOrchestrator.ts) asks a short name with the date scheme
    whenever TVDB has an air date, so a weekly show posted as `22.Minutes.S01E04` is never asked for. Yes when a hit is
    the episode by the check's title rule (quickcheck.right_title, the short name tried) that none of the play's kept
    answers holds; no when the title has no short name, or no such hit is in answers read whole; can't tell when an
    indexer did not answer, answered with an error or its limit, an answer was read only in part and held none, or the
    play wrote no line of its other names. An episode's play only."""
    import quickcheck  # the judge's own title rule (it imports this module)
    if failure.get('release') or failure.get('kind') != NOTHING:
        return CANT, [f"the failure is a {failure.get('kind')}, not a play with nothing to play"]
    drawn = _episode_of(evidence)
    if not drawn:
        return CANT, [f"{evidence.meta.get('label') or 'the title'} is not an episode: only an episode is asked about"]
    title, _, (season, episode) = drawn
    shorts = short_names(evidence.steps)
    if shorts is None:
        return CANT, ["the play's search wrote no line of the title's other names, so its short names are not known"]
    if not shorts:
        return NO, ['TVDB gave the title no short name, so it cannot be posted under one']
    own = play_searches(evidence)
    slugs = list(dict.fromkeys(slug for slug, _, _ in own))
    if not slugs:
        return CANT, ['the play sent the stand-in no search, so no indexer is known to ask']
    kept, unkept = _kept_hits(evidence, own)
    queries = [q for short in shorts for q in (f'{short} S{season:02d}E{episode:02d}', f'{short} S{season:02d}')]
    facts = [f"searched {', '.join(slugs)} for {', '.join(queries)} (no category, up to {SEARCH_LIMIT} hits each)"]
    found, trouble, partial = [], [], []
    for q in queries:
        for slug in slugs:
            items, total, why = _ask_indexer(search, slug, q)
            if why:
                trouble.append(why)
                continue
            mine = [h for h in items if quickcheck.right_title(h['title'], title, shorts)[0]]
            found += [(slug, h) for h in mine if (slug, h['title']) not in kept
                      and (slug, h['title']) not in [(s, x['title']) for s, x in found]]
            cut = _cut(items, total)
            if cut:
                partial.append(f'{slug}: {cut} for {q} were read, so a missed release may be among the rest')
            facts.append(f'{slug}: {len(items)} hits for {q}, {len(mine)} of them {title[2]}')
    shown = [f"{slug}: {h['title']} (category {', '.join(h['categories']) or 'not given'}; {_gb(h['size'])})"
             for slug, h in found[:HITS_SHOWN]]
    if found and not [s for s in unkept if s in {x for x, _ in found}]:
        return YES, facts + [f"{br.plural(len(found), 'release name')} of {title[2]} under its short name that the "
                             "play's answers did not hold"] + shown
    if found:
        return CANT, facts + shown + [f"the play's answer from {s} was not kept, so it may hold them" for s in unkept[:3]]
    if trouble or partial:
        return CANT, facts + partial + trouble
    return NO, facts + [f'no hit is {title[2]} under its short name']


SEASON_SEARCH = re.compile(r'^(.*)\sS(\d{1,3})$', re.I)  # a name search for a whole season: `Brothers S02`
# The most pages season-pack-search asks of one indexer for one play, one search each (#868, the owner's decision of
# 2026-12-11).
SEASON_PAGES_CAP = 80


def _read_to(page):
    """How many hits the play read of a search (`page` of _pages) from the first on, with no page between left out."""
    end = 0
    while page['by_offset'].get(end):
        end += len(page['by_offset'][end])
    return end


def _rest_of(search, slug, query, page, can_ask):
    """Asks on, live, from where the play stopped reading a search (`page` of _pages): yields (its text, its hits, '') for
    each next page to the search's end, or (None, [], why) last, when it cannot be read whole. `can_ask()` is False once
    the indexer may be asked no more."""
    end, total, size = _read_to(page), page['total'], len(page['by_offset'][0])
    seen = [items for offset, items in page['by_offset'].items() if offset < end]
    while end < total:
        if not can_ask():
            yield None, [], f'{slug}, {query} grew to {total} hits while it was read, more than could be asked of {slug}'
            return
        params = {**page['params'], 'offset': str(end)}
        items, now, why = _ask(search, slug, params)
        total = max(total, now or 0)
        if why:
            yield None, [], f'{why}, at hit {end} of the {total} of {query}'
            return
        if len(items) > total - end or (items and any(all(h in before for h in items) for before in seen)):
            yield None, [], (f'{slug}, {query} gave an earlier page again, or more hits than were left, at offset {end} of '
                             f'{total}, so it was not read whole')
            return
        yield f'{slug}, {_search_text(params)}', items, ''
        end += len(items)
        seen.append(items)
        if len(items) < size and end < total:
            yield None, [], f'{slug}, {query} gave {len(items)} hits at offset {params["offset"]}, before its {total} hits were read'
            return


def _seasons_left(drawn, pages):
    """(the play's own season searches read only in part, as _pages has them, {slug: how many more pages that is}, the facts
    of them, the facts of those whose pages cannot be counted: no first page kept, or no total). Its own: by one of its
    names, for its season or season 1; its log also holds what another play beside it asked."""
    import namefold
    import quickcheck  # the judge's own reading of a name (it imports this module)
    own_names = [drawn.show, *drawn.names, *drawn.known]
    parts, need, facts, untold = {}, collections.Counter(), [], []
    for (slug, query), p in pages.items():
        m = SEASON_SEARCH.search(p['params'].get('q', ''))
        if not m or int(m.group(2)) not in (1, drawn.season):
            continue
        q_name = m.group(1)
        q_words = quickcheck.words(q_name)
        if not any(not namefold.is_leftover_only(n, q_name) and q_words in quickcheck.name_words(n) for n in own_names):
            continue
        end = _read_to(p)
        if p['total'] is None or 0 not in p['by_offset'] or (p['total'] and not end):
            why = 'has no first page kept' if 0 not in p['by_offset'] else 'gave no total' if p['total'] is None else 'gave an empty first page'
            untold.append(f"the play's search {slug}, {query} {why}, so its pages cannot be counted")
        elif p['total'] > end:
            parts[slug, query] = p
            need[slug] += -(-(p['total'] - end) // len(p['by_offset'][0]))
            facts.append(f"the play's search {slug}, {query} was read only in part ({end} of its {p['total']} hits)")
    return parts, need, facts, untold


def _room_for(need, spare):
    """({slug: the most pages it may be asked}, the facts of each indexer that needs more of them than that)."""
    room, short = {}, []
    for slug, n in need.items():
        left, why = spare(slug)
        room[slug] = min(SEASON_PAGES_CAP, max(0, left or 0))
        if n > SEASON_PAGES_CAP:
            short.append(f'{slug} needs {n} more pages, and the most this Clue asks of an indexer is {SEASON_PAGES_CAP}')
        elif left is None:
            short.append(f'{slug} needs {n} more pages, and what it may be asked today is not known: {why}')
        elif n > room[slug]:
            short.append(f'{slug} needs {n} more pages, and {room[slug]} can be asked today (a Drill-down kept back)')
    return room, short


@live_search_clue('season-pack-search',
                  "Do the play's answers, the pages it never read of its season searches asked live, hold a pack of the drawn "
                  "episode's season, or the episode itself, of the drawn show?", reads_pages=True)
def season_pack_search(evidence, failure, search, spare):
    """The play's own season searches (_seasons_left: `q=<name> Sxx`, the drawn season's, and season 1's, where a pack of
    several seasons is found) to their end: the pages it read, then live the ones it never did, each the play's own
    request with the next offset (#868: Brothers S02E92's play read 200 of the 1690 to 5942 hits of its four). Yes when a
    hit of any of the play's answers is the episode or a pack holding it (episode_item.read). No when none could be, every
    season search read to its end, `read` naming each read live, for indexer-answer-names-episode; nothing is asked when
    the play read none only in part. Can't tell when a hit could be it: the no is then out of reach, and a yes would not
    change what indexer-answer-names-episode says, so no more is asked (as after a yes). Can't tell too, with nothing
    asked, when the pages cannot all be read (half of them costs as much and settles nothing): more than SEASON_PAGES_CAP
    of an indexer, or than `spare` says it may be asked today, or a search whose pages cannot be counted; and when one
    could not be read whole (_rest_of) or an indexer did not answer. An episode's play only."""
    if failure.get('release') or failure.get('kind') != NOTHING:
        return CANT, [f"the failure is a {failure.get('kind')}, not a play with nothing to play"]
    drawn = _drawn_item(evidence)
    if not drawn:
        return CANT, [f"{evidence.meta.get('label') or 'the title'} is not an episode: only an episode is asked about"]
    if searched_names(evidence.steps) is None:
        return CANT, ["the play's search wrote no line of the names it searched by, so a pack under one cannot be read"]
    own = play_searches(evidence)
    if not own:
        return CANT, ['the play sent the stand-in no search, so there is none to read on']

    def held(text, items):
        """(YES or CANT, the facts) of the hits that are the episode or hold it, or that could be; (None, []) for none."""
        got = [(what, f"{text}: {h['title']} {why or 'is the episode itself'}") for h in items
               for what, why in [episode_item.read(h['title'], drawn)] if what]
        sure = [f for what, f in got if what != episode_item.MAYBE]
        return (YES if sure else CANT if got else None), (sure or [f for _, f in got])[:HITS_SHOWN]
    pages = _pages(evidence, own)
    read = [held(*page) for p in pages.values() for page in p['pages']]
    for answer, why in ((YES, 'a page the play read holds one, so no more pages were asked'),
                        (CANT, 'a page the play read holds one that could be it, which rules a no out, so no more pages were asked')):
        facts = [f for a, fs in read if a == answer for f in fs]
        if facts:
            return answer, [why] + facts[:HITS_SHOWN]
    parts, need, facts, untold = _seasons_left(drawn, pages)
    if untold:
        return CANT, facts + untold + ['nothing was asked']
    room, short = _room_for(need, spare)
    if short:
        return CANT, facts + short + ['nothing was asked']
    facts = facts or ['no season search of the play was read only in part, so nothing was asked']
    read, asked = [], collections.Counter()

    def can_ask(slug):
        asked[slug] += 1
        return asked[slug] <= room[slug]
    for (slug, query), p in parts.items():
        end = _read_to(p)
        for text, items, why in _rest_of(search, slug, query, p, lambda slug=slug: can_ask(slug)):
            answer, what = (CANT, [why]) if why else held(text, items)
            if answer:
                return answer, facts + what
            end += len(items)
        read.append({'indexer': slug, 'search': query, 'hits': end})
    facts += [f"{slug}: {br.plural(n, 'page')} asked live, to the end" for slug, n in asked.items()]
    return NO, facts + [f"no hit of the play's answers is {drawn.title[2]} or a pack that could hold it"], read
