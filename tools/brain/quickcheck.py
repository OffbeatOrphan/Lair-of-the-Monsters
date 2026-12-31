"""The quick check's judging (#270, spec #268, ADR 0010): one visit's outcome, the verdict and report.md.

A quick check (`brainrun.py check --quick`) plays 5 new titles, live, one cold press of Best each, after the Browse pause,
and stops at the first video. This module holds what it decides from what it saw, with no I/O of its own, so the tests
can feed it any visit: whether a play is a fail (no video, or the wrong title or episode), a slow play, nothing to play,
which Sources were check misses and Regenerations, the verdict (pass on zero fails) and report.md with a ready-to-file
ticket text for each fail and check miss. The rules: tools/brain/docs/rules.md, "Checks and verdicts".
"""
import datetime
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import allowance  # noqa: E402
import brainreport as br  # noqa: E402
import checkkinds  # noqa: E402
import clues  # noqa: E402
import diagnosis  # noqa: E402
import drill  # noqa: E402
import fixing  # noqa: E402
import fullcheck  # noqa: E402  (it imports this module too; each uses the other only in its functions)
import namefold  # noqa: E402
import peaks  # noqa: E402
import pool  # noqa: E402
import searches  # noqa: E402
import searchrecord  # noqa: E402
import starts  # noqa: E402
import testbed  # noqa: E402

QUICK_KINDS = {'popular-film': 2, 'rare-film': 1, 'popular-episode': 1, 'rare-episode': 1}  # the 5 titles' kinds (draw.KINDS)
SLOW_PLAY_S = 60  # video later than this after the press is a slow play (GLOSSARY "Slow play")
SLOW_START_S = 20  # a start over this is listed with what it waited on, never a fail (owner, #612)
PLAY_TIMEOUT_S = 300  # how long the press is waited on: a slow play still shows, a play that never starts ends as a fail
# The searches one title can ask of each indexer (#388): the owner's 25, two more than the titles that ask
# most, 23, one request per query (24 until TVmaze was taken out, #476). An anime episode past its first season with 3
# other names and a cour of its own that nothing is found for (KaijuFlow's searchOrchestrator; the integration world counts its 20 name queries,
# 3 of them asked before and so not sent again, tests/integration/title-lookup.mjs): its Search memory way is one of its 3 other names or its numbers, never a query
# of its own (r2-11). A foreign show asks 23 too (3 IDs, 4 names, 2 packs, Search memory's way counted straight through,
# the absolute fallback, its 3 other names again with their 2 packs and absolute fallback each), a film 11 (3 IDs, 4
# names, the 3 other names again, the yearless search).
SEARCHES_OF_A_TITLE = {
    'by ID': 3,  # IMDb, TMDB and TVDB, as many as the indexer's caps list (Kaiju Search, #285; TVmaze until #476)
    'by name in its season': 4,  # its main name and its 3 other names (#383, #386)
    'by number counted straight through': 4,  # one per name (#384)
    "by its own cour's name": 1,  # name:anilist:own or name:manami:own (#384, #385)
    'packs': 2,  # its season pack and the series pack from season 1
    'its other names again': 9,  # the alt-title retry when nothing was found: each of the 3 with its 2 packs (#386)
    'more than any title asks': 2,  # the owner's 25 (#388); no title asks them today, one freed by TVmaze (#476)
}
# What one title can ask of an indexer at most, for the allowance check: its searches and the Walk's 30 grabs (#228).
NEED_PER_TITLE = {'search': sum(SEARCHES_OF_A_TITLE.values()), 'download': 30}
# the step lines a check keeps per visit (KaijuFlow's [KAIJU-STEP]): each indexer page's answer, the search's filter count, the
# list going out, the Play-time check's, the prepare/unravel steps (#1300), and the play's
KEPT_STEPS = ('indexer_page', 'list_filter', 'list', 'play_check',
              'unscramble', 'upload', 'import_wait', 'first_byte',
              'played', 'play_failed')
_FOREIGN_TITLE_STEPS = ('unscramble', 'upload', 'import_wait', 'first_byte', 'played', 'play_failed')
LOOKUP_STEPS = ('title_lookup', 'title_request')  # what a list's title lookup waited for (#1037, dev switch only)

BUSY_LOAD = 1.0  # the 1-minute load average at or above which the machine is busy

PLAYED, FAIL, NOTHING = 'played', 'fail', 'nothing to play'


def need(titles, download_per_title=NEED_PER_TITLE['download']):
    """What a check of `titles` titles may ask of each indexer at most: {'search': n, 'download': n}, downloads charged
    at `download_per_title` (a full check's are fullcheck.DOWNLOAD_PER_TITLE)."""
    return {'search': NEED_PER_TITLE['search'] * titles, 'download': download_per_title * titles}


# --------------------------------------------------------------------------- the right title

def _plain(text):
    """A name as plain lower-case ASCII (namefold, #776): mis-decoded text repaired, special letters plain, accents and
    apostrophes gone, `&` read as `and`: what `words` splits."""
    return namefold.plain(text)


def words(text):
    """A name as lower-case words, accents, apostrophes and punctuation gone, `&` read as `and`:
    "Amélie's.Café.&.Bar.2001" -> ['amelies', 'cafe', 'and', 'bar', '2001']."""
    return re.findall(r'[a-z0-9]+', _plain(text))


def name_words(name):
    """Each plain spelling of a title's name as words (namefold.spellings): `Kuruluş Osman` -> ['kurulus', 'osman'],
    ['kuruluay', 'osman'] (mis-decoded) and ['kurulua', 'osman']."""
    return [re.findall(r'[a-z0-9]+', s) for s in namefold.spellings(name)]


def _gaps(text):
    """What stands before each of `words(text)`: the punctuation and spaces since the word before it."""
    s, end, out = _plain(text), 0, []
    for m in re.finditer(r'[a-z0-9]+', s):
        out.append(s[end:m.start()])
        end = m.end()
    return out


def _holds(hay, needle):
    """Whether the words `needle` appear in `hay` one after another."""
    n = len(needle)
    return n > 0 and any(hay[i:i + n] == needle for i in range(len(hay) - n + 1))


EPISODE_LABEL = re.compile(r'^(.*) S(\d+)E(\d+)$')  # an episode's label from the draw: "Show Name S01E02"


NO_E = re.compile(r's(?!(?:19|20)\d\d$)(\d\d)(\d{2,3})')  # S0407, S01071; S2024 is a year


def _markers(tokens):
    """(episodes, seasons) a release name names: {(season, episode)} from S01E02, S01E01E02, S01E01-E03 and 1x02, and
    {season} from a season pack's S01, S01-S03 or "Season 1". One written with no E (S0407 is S04E07, S01071 is S01E71)
    counts only in a name that holds none of these."""
    episodes, seasons = set(), set()
    for i, t in enumerate(tokens):
        m = re.fullmatch(r's(\d{1,3})((?:e\d{1,4})+)', t) or (
            re.fullmatch(r's(\d{1,3})()', t) if i + 1 < len(tokens) and re.fullmatch(r'e\d{1,4}', tokens[i + 1]) else None)
        if m:  # S01E02, S01E01E02, or S01.E02 (the season and the episode as two words)
            nums = [int(x) for x in re.findall(r'e(\d+)', m.group(2))]
            j = i + 1
            if not nums:  # S01.E02: the episode is the next word
                nums, j = [int(tokens[i + 1][1:])], i + 2
            chain = len(nums)  # a chain names only its own: S01E01E03 is not S01E02
            while j < len(tokens) and re.fullmatch(r'e\d{1,4}', tokens[j]):  # S01E01-E03: the range's end
                nums.append(int(tokens[j][1:]))
                j += 1
            named = range(min(nums), max(nums) + 1) if len(nums) > chain else nums
            episodes |= {(int(m.group(1)), n) for n in named}
            continue
        m = re.fullmatch(r'(\d{1,2})x(\d{1,3})', t)
        if m:
            episodes.add((int(m.group(1)), int(m.group(2))))
            continue
        m = re.fullmatch(r's(\d{1,3})', t)
        if m:
            end = re.fullmatch(r's(\d{1,3})', tokens[i + 1]) if i + 1 < len(tokens) else None  # S01-S03
            seasons |= set(range(int(m.group(1)), int(end.group(1)) + 1)) if end else {int(m.group(1))}
        elif t == 'season' and i + 1 < len(tokens) and tokens[i + 1].isdigit():
            seasons.add(int(tokens[i + 1]))
    if not episodes and not seasons:
        episodes = {(int(m.group(1)), int(m.group(2))) for m in map(NO_E.fullmatch, tokens) if m}
    return episodes, seasons


# The words a release may put between an episode's show name and its marker, each seen there in the recordings' release
# names (`The.Witcher.US.S01E01`, `Utopia.UK.S01E01`, `Utopia.AU.S01`, `REACHER.TV.S01E01`, `Game.of.Thrones.complete
# .S01-S08`); beside them a year and a TVDB number (`The Witcher (2019) (362696) - S01E01`). Any other word there is a
# longer show around the name: `Squid.Game.The.Challenge.S01E01`, `The.Witcher.Blood.Origin.S01`.
SHOW_TAGS = {'us', 'uk', 'au', 'tv', 'complete'}
# The words a release may put between a film's name and its year, each seen there in the recordings' release names: an
# edition, a language, a 3D or video tag (`Vol.3.IMAX.1080p.2023`, `Deadpool.and.Wolverine.GERMAN.2024`,
# `Akira.Special.Edition.1988`, `Joker nl subs 2019`). Any other word there is a longer film around the name
# (`Inception.The.Cobol.Job.2010`, `Avatar.Pandoras.Box.2009`); a title in another language fits through TMDB's other
# names of it (`Avatar.Aufbruch.nach.Pandora.Extended.Collectors.Edition.2009`).
FILM_TAGS = {'imax', '3d', '2d', 'hsbs', '3dbd', 'uhd', 'multi', 'german', 'en', 'nl', 'eng', 'ukr', 'subs', 'anime',
             'se', 'ue', 'special', 'extended', 'collector', 'collectors', 's', 'edition', 'theatrical',
             'cut', 'remastered'}
VIDEO_TAG = re.compile(r'\d{3,4}p|4k')  # a resolution among them (`Avatar.720P.(2009)`, `IMAX.2160p.4k.2023`)


DROPPED_AND = re.compile(r'([. _])\1')  # the gap a dropped `&` leaves: `Tom..Jerry` for Tom & Jerry (#1104)


def _places(rel, name, gap):
    """[(start, end)] of each place the name's words stand in the release words, one after another: its first word and the
    word just after it. `gap`: the release's gaps (`_gaps`); an `and` inside the name may be a dropped `&` (DROPPED_AND)."""
    out = []
    for start in range(len(rel) if name else 0):
        end = start
        for k, w in enumerate(name):
            if end < len(rel) and rel[end] == w:
                end += 1
            elif not (w == 'and' and 0 < k < len(name) - 1 and end < len(gap) and DROPPED_AND.fullmatch(gap[end])):
                break
        else:
            out.append((start, end))
    return out


AKAS = ([], ['aka'], ['a', 'k', 'a'])  # what may join two of a title's names


def _holds_at(hay, needle, i):
    """Whether the words `needle` stand in `hay` from word i."""
    return bool(needle) and i >= 0 and hay[i:i + len(needle)] == needle


def _starts_own(rel, gap, i, names):
    """Whether a name that starts at release word i starts a name of its own, not the end of a longer one (#417:
    `Call.Me.by.Your.Name.2017` is not Your Name, `Taxi.Whats.Your.Name.2016` neither). It does when it is the first
    word, comes after a bracket or quote (`[pcela] Your Name.`, `}Akira`), after a dash with a space beside it (`req 96401
    - Pushing.Daisies`), after a one-word group tag joined by a dash (`MegaMTBB-Kimi no Na wa`, `4kdvs-the.hitcher`), or
    after another of the title's names, with or without `aka` (`Kimi.no.na.wa.aka.Your.Name`, `A.K.A`,
    `Thief.Der.Einzelgaenger`), that name starting its own."""
    if i == 0 or re.search(r'[\[\](){}"]|\s-|-\s', gap[i]) or (i == 1 and '-' in gap[i]):
        return True
    return any((not aka or _holds_at(rel, aka, i - len(aka)))
               and any(_holds_at(rel, n, i - len(aka) - len(n)) and _starts_own(rel, gap, i - len(aka) - len(n), names)
                       for n in names)
               for aka in AKAS)


def _year(word):
    return int(word) if re.fullmatch(r'(19|20)\d\d', word or '') else None


def _film_year(rel, j):
    """The year that dates a film whose name ends before word j, past any FILM_TAGS and resolutions; None when another
    word or number comes first (`Inside.Out.2.2024` is not Inside Out, `Inception.The.Cobol.Job.2010` not Inception)."""
    for w in rel[j:]:
        if _year(w):
            return _year(w)
        if not (w in FILM_TAGS or VIDEO_TAG.fullmatch(w)):
            return None
    return None


def _episode_start(rel, j):
    """Whether an episode, season or date marker starts at word j, past any SHOW_TAGS, years and TVDB numbers."""
    for k, w in enumerate(rel[j:], j):
        if (re.fullmatch(r's\d{1,3}(e\d{1,4})*|\d{1,2}x\d{1,3}|season', w) or NO_E.fullmatch(w)
                or (_year(w) and k + 2 < len(rel) and rel[k + 1].isdigit() and rel[k + 2].isdigit())):
            return True
        if not (_year(w) or w in SHOW_TAGS or re.fullmatch(r'\d{5,}', w)):
            return False
    return False


def right_title(release, title, names=()):
    """(True, '') when the release name played is the drawn title, else (False, why). KaijuFlow's Search Flow holds a
    copy of this rule (`strictMatch`, src/parsers/searchFlow.ts, #282): both are tested on the shared table of real
    release names (tests/fixtures/release-names/table.tsv), so a change here (a tag allowed, a why reworded) goes into
    both copies and the table. `title` is the draw's
    [type, id, label, kind, date]; `names` are other names of it (TMDB's original and alternative titles), tried when the
    label's name does not fit.

    The name starts a name of its own, not the end of a longer one (`_starts_own`, #417: `Call.Me.by.Your.Name.2017`
    is not Your Name), and its `&` may be dropped (`Tom..Jerry`, #1104).
    A film's name is followed by a year within one of its release year (releases are dated by their own release), past
    only edition, language and video tags (FILM_TAGS), so a sequel or a longer film around it does not count. An episode's
    show name is followed by its marker, past only show tags, years and TVDB numbers (SHOW_TAGS); the marker
    is its episode (S01E02, 1x02, in a range S01E01-E03), or its season when the release is a season pack (KaijuFlow picks
    the file inside), or its air date (a daily show, 2026.11.20). A why that starts "the name" is one another name of the
    title may mend."""
    title_type, _, label, _, date = title
    rel = words(release)
    m = EPISODE_LABEL.match(label) if title_type == 'series' else None
    name = m.group(1) if m else label
    # Einzelgaenger, KuruluAY: namefold.spellings (#776); drop leftover-only mixed-script names (#1212)
    tried = [n for n in [name, *names] if not namefold.is_leftover_only(n, release)]
    names = [w for n in tried for w in name_words(n)]
    gap = _gaps(release)
    found = [place for n in names for place in _places(rel, n, gap)]
    if not found:
        return False, f'the name "{name}" is not in it'
    spots = [end for start, end in found if _starts_own(rel, gap, start, names)]
    if not spots:
        return False, f'the name "{name}" is part of a longer name'
    if title_type == 'movie':
        year = int(date[:4]) if re.match(r'\d{4}', date or '') else None
        years = [y for y in (_film_year(rel, j) for j in spots) if y]
        if not years:
            return False, f'the name "{name}" is not followed by a year' + (f' ({year} wanted)' if year else '')
        if year and not any(abs(y - year) <= 1 for y in years):
            return False, f"its year is {years[0]}, not {year}"
        return True, ''
    if not m:
        return False, f'the label "{label}" names no episode'
    if not any(_episode_start(rel, j) for j in spots):
        return False, f'the name "{name}" is not followed by a season or episode'
    season, episode = int(m.group(2)), int(m.group(3))
    if re.match(r'\d{4}-\d\d-\d\d$', date or '') and _holds(rel, [date[:4], date[5:7], date[8:10]]):
        return True, ''
    episodes, seasons = _markers(rel)
    if (season, episode) in episodes:
        return True, ''
    if episodes:
        s, e = sorted(episodes)[0]
        return False, f'it is S{s:02d}E{e:02d}, not S{season:02d}E{episode:02d}'
    if season in seasons:
        return True, ''
    if seasons:
        return False, f'it is a pack of season {min(seasons)}, not season {season}'
    return False, f'it names no season or episode (S{season:02d}E{episode:02d} wanted)'


def way_names(ways, label_name):
    """The names these ways of searching asked by (`name "Kanojo, Okarishimasu"`, `name:anilist:absolute "…"`), the
    main name's (`name:main:season`, a bare `name`) as `label_name`; ID ways ask by none. A way Search memory holds asks
    by its name as the `name…` way it remembers (`memory:anilist:absolute "…"`, `memory:main:absolute`; `nameWay`)."""
    out = []
    for way in ways:
        quoted = re.match(r'(?:name(?::\S*)?|memory:\S+)\s+"(.*)"$', way)
        main = re.match(r'name(:main(:\S*)?)?$', way) or re.match(r'memory:main:\S+$', way)
        name = quoted.group(1) if quoted else label_name if main else None
        if name and name not in out:
            out.append(name)
    return out


NUMBER_WORDS = {'e', 'ep', 'episode'}  # what a fansub name may put between a name and its number (`One Piece - Episode 1179`)


def right_number(release, title, numbers=(), searched=()):
    """Whether the release played is the drawn episode by its number, as fansubs name anime (spec #369, #384, #385):
    one of the episode's numbers KaijuFlow asked by (its played line's `numbers`, dev switch on: counted straight through
    or in its own cour, each with the names a release puts before it) is the next word after one of its names, past
    `ep` or `episode` (`One Piece - 1179`, `One.Piece.E1179`, `Sousou no Frieren 2nd Season - 05`; a version `v2` may
    follow), not followed by another number; and no episode marker in the name says another episode (`- 14 [S02E02]`).
    A number KaijuFlow counted from the seasons before is no proof (`counted`: a count misses what TVDB files in season
    0, One Piece S23E24 counts 1178 where TVDB says 1179), unless no season came before: a first season's episode
    counted as itself (Rent-a-Girlfriend S01E41, TMDB's one season of 60, named `Kanojo, Okarishimasu - 41`, #464);
    then only after a name KaijuFlow searched under that found the release (`searched`, way_names), not after any of
    its names (some are kept only for Search Flow's proof: `Kanojo`). KaijuFlow's copy: Search Flow's number proof (`fitsNumber`, `saysAnother`)."""
    m = EPISODE_LABEL.match(title[2]) if title[0] == 'series' else None
    if not m:
        return False
    season, episode = int(m.group(2)), int(m.group(3))
    rel, gap = words(release), _gaps(release)
    episodes, _ = _markers(rel)
    if episodes and (season, episode) not in episodes:
        return False
    for number in numbers or ():
        if not isinstance(number.get('episode'), int):
            continue
        names = number.get('names') or ()
        if number.get('counted'):
            if (season, episode) != (1, number['episode']):
                continue
            names = [n for n in names if words(n) in [words(x) for x in searched]]
        for name in names:
            if namefold.is_leftover_only(name, release):
                continue
            for _, j in _places(rel, words(name), gap):
                while j < len(rel) and rel[j] in NUMBER_WORDS:
                    j += 1
                hit = re.fullmatch(r'(?:e|ep)?(\d{1,4})(?:v\d)?', rel[j]) if j < len(rel) else None
                if hit and int(hit.group(1)) == number['episode'] and not (j + 1 < len(rel) and rel[j + 1].isdigit()):
                    return True
    return False


def odd_word(release, title, names=()):
    """The one word that keeps the strict rule from passing a release of the right title, with where it stands:
    ('ce', 'between the name and the year') for Pulp.Fiction.CE.1994. None when no single word does (the release
    passes already, or more than one word stands in the way, as another name of the title does). A maybe that played
    the right title offers it as a new allowed word (#286, spec #279 story 72)."""
    rel = words(release)
    if right_title(release, title, names)[0]:
        return None
    where = 'between the name and the year' if title[0] == 'movie' else 'between the name and the season or episode'
    for i, word in enumerate(rel):
        if right_title(' '.join(rel[:i] + rel[i + 1:]), title, names)[0]:
            return word, where
    return None


def tmdb_names(get, title):
    """The other names TMDB knows a title by, from its IMDb ID (an episode's show): original and alternative titles.
    `get(path)` -> (status, JSON), as pool.tmdb_getter gives it. [] when TMDB does not know it; pool.TmdbError when it
    did not answer (any status but 200: a limit, an outage), so the fail can say the names could not be read."""
    def answer(path):
        status, data = get(path)
        if status != 200:
            raise pool.TmdbError(f'TMDB answered HTTP {status} to {path.split("?")[0]}')
        return data or {}
    imdb = title[1].split(':')[0]
    what = 'movie' if title[0] == 'movie' else 'tv'
    hits = answer(f'/find/{imdb}?external_source=imdb_id').get(f'{what}_results') or []
    if not hits:
        return []
    hit = hits[0]
    names = [hit.get('title') or hit.get('name'), hit.get('original_title') or hit.get('original_name')]
    alt = answer(f"/{what}/{hit['id']}/alternative_titles")
    names += [a.get('title') for a in (alt.get('titles' if what == 'movie' else 'results') or [])]
    out = []
    for n in names:
        if n and n not in out:
            out.append(n)
    return out


# --------------------------------------------------------------------------- the title's length (#611)

# A video that runs under this part of the title's length cannot be the title (a sample, a trailer): the owner's pick
# (2026-12-06).
# Careful on purpose: TMDB can count a half hour of three cartoons as one episode, posted one cartoon to a file.
TOO_SHORT_PART = 10


def tmdb_runtime(get, title):
    """The minutes TMDB gives a film, or the episode itself (a show's usual length says nothing of one episode); None
    when it gives none or does not know it; pool.TmdbError when it did not answer. `get(path)` -> (status, JSON), as
    pool.tmdb_getter gives it."""
    def answer(path):
        status, data = get(path)
        if status not in (200, 404):
            raise pool.TmdbError(f'TMDB answered HTTP {status} to {path.split("?")[0]}')
        return (data or {}) if status == 200 else {}
    imdb, *episode = title[1].split(':')
    what = 'movie' if title[0] == 'movie' else 'tv'
    hits = answer(f'/find/{imdb}?external_source=imdb_id').get(f'{what}_results') or []
    if not hits:
        return None
    return answer(f"/{what}/{hits[0]['id']}" + (f'/season/{episode[0]}/episode/{episode[1]}' if episode else '')).get('runtime') or None


EPISODE_RANGE = re.compile(r'(?:e|\dx)\d{1,4}[\s._]*(?:-|~|\bto\b)[\s._]*\d', re.I)  # S01E01-24, which `_markers` reads as one episode
FILM_PACK = {'collection', 'collections', 'trilogy', 'quadrilogy', 'anthology', 'saga', 'pack', 'complete', 'boxset', 'movies', 'films'}


def _may_be_pack(release, film):
    """Whether a release may hold more than its one title, so its size says nothing of one file: an episode's that does
    not name one episode alone, a film's with a collection's word or a second year. Read widely on purpose: a single
    release taken for a pack is only not judged by its size."""
    rel = words(release)
    if film:
        return bool(FILM_PACK & set(rel)) or len({_year(w) for w in rel if _year(w)}) > 1
    return len(_markers(rel)[0]) != 1 or bool(EPISODE_RANGE.search(release))


def _source_size(visit, played):
    """The size of the Source played, as the indexer it played from lists it (the visit's `found`; the smallest when it
    lists several of the name); None when not known, or when the release may be a pack (_may_be_pack)."""
    if _may_be_pack(played['title'], visit['title'][0] == 'movie'):
        return None
    return min((r[1] for i, found in (visit.get('found') or {}).items() if played.get('source') in (None, i)
                for r in found if isinstance(r, list) and r[1] and release_key(r[0]) == release_key(played['title'])), default=None)


def too_short(visit, played):
    """Why the video played cannot be the title, in plain words, or None: it runs under a TOO_SHORT_PART of the title's
    length (the visit's `runtime_min`, TMDB's). Its length is what its first bytes say (the press's `length_s`), else
    about the part its size is of its Source's. None when the title's length, or the video's, is not known."""
    minutes, play = visit.get('runtime_min'), visit.get('play') or {}
    if not minutes:
        return None
    if play.get('length_s'):
        runs = play['length_s'] / 60
        text = f'runs {runs:.1f} min, the title {minutes} min'
    else:
        size, source = play.get('size'), _source_size(visit, played)
        if not size or not source:
            return None
        runs = minutes * size / source
        text = (f"is {size / 1e9:.2f} GB of its Source's {source / 1e9:.2f} GB, about {runs:.1f} min of the title's "
                f'{minutes} min')
    return f"{diagnosis.TOO_SHORT}: the video played {text} ({played['title']})" if runs * TOO_SHORT_PART < minutes else None


# --------------------------------------------------------------------------- one visit

def visit_steps(steps, vid, since):
    """The step lines of one visit that a check keeps, from `since` (an ISO time) on: the indexer pages, the filter count,
    the Play-time check's and the play's (KEPT_STEPS), and the search lines that say whether the backups were asked
    (_says_backups), its own title's (`ref` the title's id) or with no ref (excluding another concurrent title's
    `played`/`play_failed` lines when two videos run at once, #1006); and the title lookup's (LOOKUP_STEPS), its own
    title's only, as TVDB's token is fetched for no title."""
    lo = br.parse_ts(since)

    def from_then(s):
        try:
            return br.parse_ts(s['t']) >= lo
        except (KeyError, TypeError, ValueError):
            return False
    recent = [s for s in steps if from_then(s)]
    own = {s.get('title') for s in steps if s.get('step') == 'play_check' and s.get('ref') == vid and s.get('title')}
    other = {s.get('title') for s in steps if s.get('step') == 'play_check' and s.get('ref') not in (None, vid) and s.get('title')}
    foreign = other - own
    return [s for s in recent if (s.get('step') in KEPT_STEPS or _says_backups(s) or (s.get('step') in LOOKUP_STEPS and s.get('ref') == vid))
            and s.get('ref') in (None, vid)
            and not (s.get('ref') is None and s.get('step') in _FOREIGN_TITLE_STEPS and s.get('title') in foreign)]


def asked_names(steps, vid, since):
    """The other names KaijuFlow searched one visit's title by (clues.searched_names), from `since` (an ISO time) on; []
    when its search lines name none."""
    lo = br.parse_ts(since)
    return clues.searched_names([s for s in steps if s.get('ref') == vid and br.parse_ts(s.get('t') or since) >= lo]) or []


def held_names(steps, vid, since):
    """Every other name Codename: Kaiju held for one visit's title, as its search lines give them ({name, from, ask}),
    from `since` (an ISO time) on; [] when they name none. judge reads its proof-only names from them (#1088)."""
    lo = br.parse_ts(since)
    return [n for s in steps if s.get('step') == 'search' and s.get('ref') == vid and br.parse_ts(s.get('t') or since) >= lo
            for n in s.get('other_names') or []]


def _says_backups(step):
    """A `search` line saying whether the backup indexers were asked (#448), the hunt's later ask among them (#537)."""
    return step.get('step') == 'search' and 'backup' in step


def _and(items):
    """`A`, `A and B`, `A, B and C`."""
    items = list(items)
    return ', '.join(items[:-1]) + ' and ' + items[-1] if len(items) > 1 else ''.join(items)


def _indexer_names(steps):
    """{slug: the name KaijuFlow's lines give the indexer} (`ninjacentral` -> `NinjaCentral`), slugs as the key file's
    (allowance.norm)."""
    return {allowance.norm(s['source']): s['source'] for s in steps if s.get('step') == 'indexer_page' and s.get('source')}


def pages_of(steps, slug):
    """An indexer's `indexer_page` lines among `steps` (its slug, allowance.norm)."""
    return [s for s in steps if s.get('step') == 'indexer_page' and allowance.norm(s.get('source')) == slug]


def down_indexers(steps, indexers=()):
    """(asked, down): the switched-on indexers (`indexers`, slugs; else the ones the page lines name) and those of them no
    page of which answered, by the name KaijuFlow's lines give them. One that has no page line at all was not heard from
    either, so it is down too."""
    names = _indexer_names(steps)
    asked = [allowance.norm(i) for i in indexers] or list(names)
    return asked, [names.get(i, i) for i in asked if not any(s.get('ok') for s in pages_of(steps, i))]


def _empty_list(steps, indexers=()):
    """(outcome, why) of a list with no Source (#304, spec #298 stories 23 and 24). Every switched-on indexer down is
    nothing to play: `indexers down: no switched-on indexer answered its search (NinjaCentral)`, never a fail. Else the
    list is judged: nothing to play when KaijuFlow's `list_filter` line says what its search kept (its name match, junk
    strip and remake filter done) and what its filters (dead marks, the user's) left, `the list held no Source:
    Codename: Kaiju's search kept 12 Sources and its filters kept none`, naming any indexer that did not answer; no
    `list_filter` line (the list's handler failed) is a fail."""
    asked, down = down_indexers(steps, indexers)
    if asked and len(down) == len(asked):
        return NOTHING, f'indexers down: no switched-on indexer answered its search ({_and(down)})'
    f = next((s for s in steps if s.get('step') == 'list_filter'), None)
    if not f or f.get('results') is None:
        return FAIL, "the list held no Source, and Codename: Kaiju's log has no list_filter line, so it is not shown that nothing would play"
    n, kept = f['results'], f.get('kept') or 0
    why = (f"the list held no Source: Codename: Kaiju's search kept {n} Source{'' if n == 1 else 's'} and its filters "
           f"kept {kept or 'none'}")
    return NOTHING, why + (f'; {_and(down)} did not answer its search' if down else '')


def judge(visit, names=lambda: (), indexers=()):
    """One visit's outcome: {'outcome': played | fail | nothing to play, 'why', 'release' (the release played, or None),
    'title_to_video', 'start_s', 'slow', 'regenerations', 'video', 'check_misses': [{'release', 'reason'}],
    'checked': [{'release', 'ok', 'status'}]}.

    `visit` is what the check saw: 'title' (the draw's five fields), 'list_status', 'list_s', 'sources' (Sources in the
    list, the Best entry left out), 'best' (whether the list had the Best entry), 'play' (common.play_stream's result for
    the press of Best, or None), 'steps' (visit_steps), 'asked_names' (the other names KaijuFlow searched it by, #611),
    'other_names' (every other name it held, held_names, #1088), 'ways' (found_by_way),
    'runtime_min' (the title's length, TMDB's, #611: too_short).
    `names()` gives TMDB's other names of the title, asked for only when the release played carries neither the label's
    name nor one KaijuFlow searched by; None when TMDB could not be read (the fail then says so).
    `indexers` are the check's switched-on indexers (slugs): a list is judged on what it held when one of them was down
    and another answered, and is nothing to play, indexers down, only when every one of them was down."""
    steps = visit.get('steps') or []
    checked = [{'release': s.get('title'), 'ok': bool(s.get('ok')), 'status': s.get('status')} for s in steps if s['step'] == 'play_check']
    passed = {c['release'] for c in checked if c['ok']}
    failed = []  # one entry per release, its first reason: a Source the Head start and the press both tried fails twice
    for s in steps:
        if s['step'] == 'play_failed' and s.get('title') not in {f.get('title') for f in failed}:
            failed.append(s)
    played_all = []
    for s in steps:
        if s['step'] == 'played' and s.get('title') not in {p.get('title') for p in played_all}:
            played_all.append(s)
    played = played_all[0] if played_all else None
    play = visit.get('play') or {}
    video = bool(play.get('plays'))
    title = visit['title']
    # When multiple concurrent plays share the log window (Scene 1), prefer the played line matching this title.
    if len(played_all) > 1:
        for cand in played_all:
            if right_title(cand.get('title') or '', title)[0]:
                played = cand
                break
        else:
            cand_other = list(visit.get('asked_names') or [])
            for cand in played_all:
                if cand_other and right_title(cand.get('title') or '', title, cand_other)[0]:
                    played = cand
                    break
    out = {'label': title[2], 'id': title[1], 'kind': title[3], 'sources': visit.get('sources') or 0,
           'release': played.get('title') if played else None, 'video': video, 'checked': checked,
           'regenerations': len(failed),
           'check_misses': [{'release': f.get('title'), 'reason': f.get('reason') or ''} for f in failed if f.get('title') in passed],
           'start_s': play.get('first_byte_s') if video else None, 'title_to_video': None, 'slow': False,
           'allowed_word': None, 'role': visit.get('role'), 'waited': visit.get('waited')}

    def end(outcome, why):
        res = {**out, 'outcome': outcome, 'why': why}
        res['prepare'] = starts.prepare_breakdown(visit, res)
        return res

    if visit.get('list_status') != 200:
        return end(FAIL, f"Codename: Kaiju's list did not come: {visit.get('note') or 'HTTP %s' % visit.get('list_status')}")
    if not visit.get('sources'):
        return end(*_empty_list(steps, indexers))
    if not visit.get('best'):
        return end(FAIL, 'the list had no Best entry to press')
    if video:
        out['title_to_video'] = round(visit['list_s'] + play['first_byte_s'], 2) if visit.get('list_s') is not None else None
        if not played:
            return end(FAIL, "video came, but Codename: Kaiju's log names no release played, so the right title cannot be told")
        ok, why = right_title(played['title'], visit['title'])
        unnamed = why.startswith('the name')  # by the label's own name: another name's why never shuts out the proofs below
        other = list(visit.get('asked_names') or [])
        if not ok and why.startswith('the name') and other:  # a name KaijuFlow searched it by: `Jimmy Fallon` (#611)
            ok, why = right_title(played['title'], visit['title'], other)
        got = ()
        if not ok and why.startswith('the name'):  # another name of the title may fit
            got = names()
            if got is None:
                why += "; TMDB's other names of the title could not be read"
            else:
                other += got
                ok, why = right_title(played['title'], visit['title'], other)
        # A name held for proof only (#1088): by the Clue right-by-proof-name's own rule, for a release an ID search of the
        # drawn title found. Such a name stays out of `other`: the proofs below would take it without that rule.
        # Not with TMDB unread: the longer name that shows a short one up may be among the names it did not give.
        if not ok and unnamed and got is not None and id_ways_with(visit, played['title']):
            held = [{'step': 'search', 'other_names': visit.get('other_names') or []}]
            ok = bool(clues.proof_names_fitting(played['title'], title, held, other)[0])
        # A maybe (#286): the release name does not show the title, but the video file KaijuFlow played does (its played
        # line's `video`, dev switch on). It played the right title, and offers its odd word as a new allowed word. A
        # release that names another episode or night stays wrong, whatever its file says.
        file = played.get('video')
        if not ok and unnamed and why.startswith(('the name', 'it is a pack')) and file and right_title(file, visit['title'], other)[0]:
            ok = True
            odd = odd_word(played['title'], visit['title'], other)
            if odd:
                out['allowed_word'] = {'word': odd[0], 'where': odd[1], 'release': played['title'], 'video': file,
                                       'proof': played.get('proof')}
        # A maybe film (#345, #359): KaijuFlow kept it by the yearless film rule (clues.release_of, its copy
        # yearlessFilmMatch in Search Flow), as anime groups name a film. A sure Source is never judged by it.
        if not ok and title[0] == 'movie' and played.get('flow') == 'maybe' and clues.release_of(
                played['title'], title[2], [title[2], *other], (title[4] or '')[:4])[0]:
            ok = True
        # An anime episode named by its number (spec #369): one of the numbers KaijuFlow asked it by follows its name.
        label = EPISODE_LABEL.match(title[2]) if title[0] == 'series' else None
        searched = way_names(ways_with(visit, played['title']), label.group(1) if label else title[2])
        if not ok and unnamed and right_number(played['title'], title, played.get('numbers'), searched):
            ok = True
        if not ok:
            return end(FAIL, f"the wrong title played: {played['title']} ({why})")
        short = too_short(visit, played)
        if short:
            return end(FAIL, short)
        out['slow'] = play['first_byte_s'] > SLOW_PLAY_S  # a slow play is the right video, late
        watched = play.get('watch')  # a full check's watch (fullcheck.watch): video that froze is a fail
        if watched:
            out['watch'] = watched
            if watched.get('freeze'):
                froze = freeze_text(watched['freeze'])
                if played['title'] in passed:  # the health check passed a Source that froze: a check miss too
                    out['check_misses'].append({'release': played['title'], 'reason': f'its video {froze}', 'froze': froze})
                return end(FAIL, f'the video {froze}')
        return end(PLAYED, '')
    no_video = f"no video ({play.get('note') or 'no answer'})"
    if passed or failed:
        reason = f"; the Yamata Reactor refused {failed[0].get('title')}: {failed[0].get('reason')}" if failed else ''
        return end(FAIL, no_video + reason)
    looked = len(checked)  # one play_check line per Source checked (its NZB), several Sources may share a name (#359)
    if looked >= visit['sources']:
        return end(NOTHING, f"every Source Codename: Kaiju looked at failed its check ({looked} of {visit['sources']})")
    return end(FAIL, f"{no_video}, and only {looked} of {visit['sources']} Sources were checked")


def freeze_text(freeze):
    """A full check's freeze (fullcheck.watch) in words: `froze 40 s into the watch: HTTP 500`, `broke on the skip into the middle: ...`."""
    phase = freeze.get('phase')
    if phase == 'recovery':
        return freeze['why']
    if phase == 'after_recovery':
        return f"froze {freeze['at_s']} s into the watch (after Distributor recovery): {freeze['why']}"
    if phase == 'rebuffer':
        return f"rebuffered at {freeze['at_s']} s (player buffer drained): {freeze['why']}"
    if phase == 'busy_seek':
        return f"seek under load failed at {freeze['at_s']} s: {freeze['why']}"
    if phase == 'resume':
        return f"froze {freeze['at_s']} s into the watch (after pause): {freeze['why']}"
    if phase == 'pause':
        return f"froze {freeze['at_s']} s into the watch (during pause): {freeze['why']}"
    where = ('broke on the skip into the middle' if phase == 'skip' and not freeze['at_s']
             else f"froze {freeze['at_s']} s {'after the skip' if phase == 'skip' else 'into the watch'}")
    return f"{where}: {freeze['why']}"


# --------------------------------------------------------------------------- what each indexer is worth

def release_key(name):
    """A release name as KaijuFlow's Release merge matches it (`releaseNameKey`, src/addon/kaijuSearch.ts, #299): lower
    case, spaces, `.`, `-` and `_` gone. Both copies are tested on tests/fixtures/release-rule/table.tsv."""
    return re.sub(r'[\s._-]+', '', str(name or '').lower())


def same_release(a, size_a, b, size_b):
    """Whether two Sources are one Release, as KaijuFlow's Release merge decides (`mergeReleases`): the same
    release_key, and both sizes known and at most 1 % apart (of the larger). Tested on the same table as Kaiju Search."""
    return (release_key(a) == release_key(b) and bool(size_a) and bool(size_b) and size_a > 0 and size_b > 0
            and abs(size_a - size_b) <= 0.01 * max(size_a, size_b))


def found_by_indexer(steps, vid, since):
    """{indexer: [[release name, size]]} that each indexer's search found for one visit, from KaijuFlow's `search` lines
    (the dev switch's, one per indexer and way, each Source with its name and size; size None when the line has none,
    a dropped Source or a line from before spec #298's review), from `since` (an ISO time) on. {} when there are none
    (the dev switch off)."""
    lo, out = br.parse_ts(since), {}
    for s in steps:
        if s.get('step') != 'search' or s.get('ref') != vid or not s.get('source'):
            continue
        try:
            if br.parse_ts(s['t']) < lo:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        found = out.setdefault(s['source'], [])
        found += [pair for pair in ([r['release'], r.get('size')] for r in s.get('results') or [] if r.get('release'))
                  if pair not in found]
    return out


def indexers_with(visit, release):
    """The indexers (slugs) whose search found the Release played from `release` in this visit (its `found`), by the
    Release rule (same_release: the name and a size within 1 %), the played Source's size taken from the indexer it
    played from (its `played` line's `source`). A visit whose `found` has no sizes (a check from before spec #298's
    review; a `found` of names only, from before that) is matched by the name alone."""
    found = {i: [r if isinstance(r, list) else [r, None] for r in rels] for i, rels in (visit.get('found') or {}).items()}
    if not any(size for rels in found.values() for _, size in rels):
        return {allowance.norm(i) for i, rels in found.items() if any(release_key(n) == release_key(release) for n, _ in rels)}
    by = next((s.get('source') for s in visit.get('steps') or [] if s.get('step') == 'played'), None)
    sizes = [size for i, rels in found.items() if by is None or i == by for n, size in rels
             if size and release_key(n) == release_key(release)]
    return {allowance.norm(i) for i, rels in found.items()
            if any(same_release(release, mine, n, size) for mine in sizes for n, size in rels)}


# --------------------------------------------------------------------------- what each way of searching is worth (#380)

def found_by_way(steps, vid, since):
    """{way: [[release name, size, indexer]]} each way of searching found for one visit (#380), from KaijuFlow's `search`
    lines (the dev switch's, one per indexer and way: `id:imdb`, `name:main:season` and so on, KaijuFlow's FoundBy in
    src/addon/kaijuSearch.ts; `id` and `name` on a line from before #380), from `since` on. Only what Search Flow kept: a
    dropped result was not found for the list. {} when there are no search lines (no_search_lines says why)."""
    lo, out = br.parse_ts(since), {}
    for s in steps:
        if s.get('step') != 'search' or s.get('ref') != vid or not s.get('way'):
            continue
        try:
            if br.parse_ts(s['t']) < lo:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        found = out.setdefault(s['way'], [])
        found += [entry for entry in ([r['release'], r.get('size'), s.get('source')] for r in s.get('results') or []
                                      if r.get('release') and r.get('flow') != 'dropped') if entry not in found]
    return {way: found for way, found in out.items() if found}


def ways_with(visit, release):
    """The ways of searching that found the Release played from `release` in this visit (its `ways`), by the Release
    rule (same_release: the name and a size within 1 %), the played Source's size taken from what the ways found on the
    indexer it played from (its `played` line's `source`), as indexers_with does. Without sizes (lines from before spec
    #298's review), by the name alone."""
    ways = visit.get('ways') or {}
    if not any(size for found in ways.values() for _, size, _ in found):
        return {w for w, found in ways.items() if any(release_key(n) == release_key(release) for n, _, _ in found)}
    by = next((s.get('source') for s in visit.get('steps') or [] if s.get('step') == 'played'), None)
    sizes = {size for found in ways.values() for n, size, src in found
             if size and (by is None or src == by) and release_key(n) == release_key(release)}
    return {w for w, found in ways.items() if any(same_release(release, mine, n, size) for mine in sizes for n, size, _ in found)}


OWN_ID_WAYS = ('id:imdb', 'id:tmdb', 'id:tvdb')  # the searches by the drawn title's own ID (Codename: Kaiju's FoundBy)


def id_ways_with(visit, release):
    """The searches by the drawn title's own ID (OWN_ID_WAYS) that found the Release played from `release`, by ways_with."""
    had = ways_with(visit, release)
    return [w for w in OWN_ID_WAYS if w in had]


def way_rows(check, outcomes):
    """One row per way of searching a check's search lines name (#380; spec #369, "Found-by gets finer"): `found`, the
    plays from a Release that way found, and `only_it`, those only it found, which the after run reads to choose what
    stays. ID ways first, then names, each in name order. [] when the check has no search lines. `outcomes` are judge's,
    in judged(check)'s order."""
    visits = judged(check)
    found, only = {}, {}
    for v in visits:
        for way in v.get('ways') or {}:
            found.setdefault(way, 0)
    for v, o in zip(visits, outcomes):
        if o['outcome'] != PLAYED or not o.get('release'):
            continue
        had = ways_with(v, o['release'])
        for way in had:
            found[way] = found.get(way, 0) + 1
        if len(had) == 1:
            way = next(iter(had))
            only[way] = only.get(way, 0) + 1
    order = sorted(found, key=lambda w: (not w.startswith('id'), w))
    return [{'way': w, 'found': found[w], 'only_it': only.get(w, 0)} for w in order]


WAY_HEADS = ('Way', 'Plays it found', 'Plays only it found')


def no_search_lines(visits):
    """Why a check's visits hold no search line (#416): each visit's own reason (searches.why_no_search_lines), once
    each, those of the visits that searched first; a cached list's only when every list was."""
    whys = [searches.why_no_search_lines(v) for v in visits] or [searches.why_no_search_lines({})]
    searched = [w for w in whys if w != searches.CACHED_LIST] or whys
    return 'no search lines: ' + '; '.join(dict.fromkeys(w.removeprefix('no search lines: ') for w in searched))


def way_lines(check, outcomes):
    """The report's table of way_rows, or why it is not known (no_search_lines), and unread_line."""
    rows = way_rows(check, outcomes)
    if not rows:
        return [f'Not known ({no_search_lines(judged(check))}).'] + unread_line(check)
    out = ['| ' + ' | '.join(WAY_HEADS) + ' |', '|' + '---|' * len(WAY_HEADS)]
    return out + [f"| {r['way']} | {r['found']} | {r['only_it']} |" for r in rows] + unread_line(check)


def unread_line(check):
    """The report's warning that found-by misses what some step lines said (#419): KaijuFlow's step lines in the judged
    visits that could not be read (`unread_steps`, brainreport.read_step_lines), as a paragraph of its own; [] when
    every one was read (or a check from before #419, which did not count them)."""
    n = sum(v.get('unread_steps') or 0 for v in judged(check))
    return ['', f"found-by incomplete: {br.plural(n, 'step line')} could not be read."] if n else []


def requests_by_indexer(requests):
    """{slug: {'search': n, 'download': n}} from the stand-in's requests ([(slug, kind, when)], allowance.requests_in)."""
    out = {}
    for slug, kind, _ in requests:
        out.setdefault(slug, {'search': 0, 'download': 0})[kind] += 1
    return out


# #301 (the list deadline) merged: from then on a list line names the indexers it went out without (`not_waited_for`)
LIST_DEADLINE_FROM = '2026-11-24T14:48:25.000Z'


def _list_line(steps):
    return next((s for s in steps if s.get('step') == 'list'), None)


def indexer_rows(check, outcomes):
    """One row per switched-on indexer (#304, spec #298 story 25), what it is worth: `searches` and `downloads` the
    stand-in sent it (check['requests']), its pages' answer time (`typical_s` the median, `slowest_s`, None when none
    answered; `not_answered`), `lists` (the lists KaijuFlow searched for, a cached one left out) and `without` (those whose
    `list` line names it in `not_waited_for`; for a check from before #301, those sent before this indexer's last page
    came, or with no page of it at all), and `only_it`: the plays from a Release
    only this indexer's search found (indexers_with: the Release rule, name and size), None when the check has no
    search lines, `unknown_why` then saying why (no_search_lines). `outcomes` are judge's, in judged(check)'s order."""
    visits = judged(check)
    steps = [s for v in visits for s in v.get('steps') or []]
    names = _indexer_names(steps)
    slugs = [allowance.norm(i) for i in check.get('indexers') or []] or list(names)
    requests = check.get('requests') or {}
    known = any(v.get('found') for v in visits)
    unknown_why = None if known else no_search_lines(visits)
    only = {}
    for v, o in zip(visits, outcomes):
        if o['outcome'] != PLAYED or not o.get('release'):
            continue
        had = indexers_with(v, o['release'])
        if len(had) == 1:
            slug = had.pop()
            only[slug] = only.get(slug, 0) + 1
    timed = br.parse_ts(check.get('started') or LIST_DEADLINE_FROM) < br.parse_ts(LIST_DEADLINE_FROM)
    rows = []
    for slug in slugs:
        pages = pages_of(steps, slug)
        ms = [s.get('ms') or 0 for s in pages if s.get('ok')]
        lists = without = 0
        for v in visits:
            line = _list_line(v.get('steps') or [])
            if not line or line.get('cache') == 'hit':
                continue
            lists += 1
            if timed:  # before #301 the list line does not say whom it went without: guessed from the page times
                mine = pages_of(v['steps'], slug)
                without += not mine or max(br.parse_ts(s['t']) for s in mine) > br.parse_ts(line['t'])
            else:
                without += slug in {allowance.norm(n) for n in line.get('not_waited_for') or []}
        rows.append({'indexer': names.get(slug, slug), 'searches': (requests.get(slug) or {}).get('search', 0),
                     'downloads': (requests.get(slug) or {}).get('download', 0),
                     'typical_s': round(statistics.median(ms) / 1000, 2) if ms else None,
                     'slowest_s': round(max(ms) / 1000, 2) if ms else None, 'not_answered': len(pages) - len(ms),
                     'lists': lists, 'without': without, 'only_it': only.get(slug, 0) if known else None,
                     'unknown_why': unknown_why})
    return rows


INDEXER_HEADS = ('Indexer', 'Searches', 'Downloads', 'Answer time', 'Lists sent without it', 'Plays from a Release only it had')


def indexer_cells(row):
    """One indexer_rows row as the table's cells (text), the report's and the Speed Check page's (checkpage.py)."""
    missed = f", {row['not_answered']} not answered" if row['not_answered'] else ''
    answer = (f"{row['typical_s']:.2f} s typical, {row['slowest_s']:.2f} s slowest" if row['typical_s'] is not None
              else 'none answered') + missed
    why = row.get('unknown_why') or searches.why_no_search_lines({})  # a row saved before #416 says no why
    only = f'not known ({why})' if row['only_it'] is None else str(row['only_it'])
    return [row['indexer'], str(row['searches']), str(row['downloads']), answer, f"{row['without']} of {row['lists']}", only]


# Why KaijuFlow asked the backups: its list line's (#448), then the hunt's search line when every sure Source failed (#537).
ASKED_LATE_WHY = 'every sure Source failed'
BACKUP_WHYS = ('no sure Source', 'nothing found', 'no answer', ASKED_LATE_WHY)


def _backups_asked(steps):
    """Whether a visit's title asked the backup indexers, and why: (`backup`, `backup_why`) of its searched list's `list`
    line, or ('asked', 'every sure Source failed') when the list did not need them and the hunt asked them later (its
    `search` line, #537); None when no line says (no indexer was a backup, or all were, or the list came from the cache)."""
    line = _list_line(steps)
    listed = line if line and line.get('cache') != 'hit' and line.get('backup') else None
    if listed and listed['backup'] == 'asked':
        return 'asked', listed.get('backup_why')
    late = next((s for s in steps if _says_backups(s) and s['backup'] == 'asked' and s.get('backup_why') == ASKED_LATE_WHY), None)
    if late:
        return 'asked', late['backup_why']
    return (listed['backup'], None) if listed else None


def backup_line(visits):
    """How many titles asked the backup indexers (#448), from the searched lists' `list` lines (`backup`: `asked` with its
    `backup_why`, or `not needed`) and the hunts' later asks (#537), as a sentence; None when no line says (no indexer
    was a backup, or all were)."""
    said = [asked for v in visits for asked in [_backups_asked(v.get('steps') or [])] if asked]
    if not said:
        return None
    asked = [why for backup, why in said if backup == 'asked']
    whys = [f'{why} {n}' for why in BACKUP_WHYS for n in [asked.count(why)] if n]
    return f"The backup indexers were asked for {len(asked)} of {br.plural(len(said), 'title')}" + (f" ({', '.join(whys)})." if whys else '.')


def indexer_lines(check, outcomes):
    """The report's table of indexer_rows, how many titles asked the backup indexers (backup_line), and unread_line."""
    out = ['| ' + ' | '.join(INDEXER_HEADS) + ' |', '|' + '---|' * len(INDEXER_HEADS)]
    backups = backup_line(judged(check))
    return (out + ['| ' + ' | '.join(indexer_cells(r)) + ' |' for r in indexer_rows(check, outcomes)]
            + (['', backups] if backups else []) + unread_line(check))


LOOKUP_HEADS = ('Title', 'The whole list', 'Title lookup', 'Waited longest for', 'Slowest request', 'Missed its limit')
CLOCK_MS = 5  # two lines' times can be this far apart for one moment: each is rounded, and written just after its work
NO_TIME_MS = 50  # a place that missed its limit sooner than this was asked with no time left: it says nothing of the place


def title_lookup(steps):
    """What one visit's list waited for before Kaiju Search was asked (#1037), from its first title lookup:
    {'ms', 'longest': the line of the place it waited for longest, 'missed': [the places past their limit], 'slowest':
    the lookup's slowest request, also one answered after the limit}; None without its line. The requests are those sent
    while it ran: a `tmdb:` title's other IDs are asked before it, a film's TVDB ID and an episode's length after it."""
    lookup = [s for s in steps if s.get('step') == 'title_lookup']
    at = next((i for i, s in enumerate(lookup) if 'place' not in s), None)
    if at is None:
        return None
    whole, places = lookup[at], lookup[:at]

    def sent(s):
        return br.parse_ts(s['t']) - datetime.timedelta(milliseconds=s['ms'])
    clock = datetime.timedelta(milliseconds=CLOCK_MS)
    requests = [s for s in steps if s.get('step') == 'title_request' and sent(whole) - clock <= sent(s) < br.parse_ts(whole['t']) - clock]
    return {'ms': whole['ms'], 'longest': max(places, key=lambda s: s['ms'], default=None),
            'missed': [s['place'] for s in places if not s.get('ok') and s['ms'] >= NO_TIME_MS],
            'slowest': max(requests, key=lambda s: s['ms'], default=None)}


def title_lookup_lines(check):
    """The report's table of what each title's list waited for (title_lookup), and the typical title lookup of an
    episode and of a film (the median)."""
    found = [(v, t) for v in judged(check) for t in [title_lookup(v.get('steps') or [])] if t]
    if not found:
        return ['Not known (no title_lookup lines: an app from before #1037 writes none).']

    def said(s, *names):
        return f"{' '.join(s[n] for n in names)}, {_s(s['ms'] / 1000)}" if s else 'none'
    out = ['| ' + ' | '.join(LOOKUP_HEADS) + ' |', '|' + '---|' * len(LOOKUP_HEADS)]
    for v, t in found:
        whole_list = _s(v['list_s']) if v.get('list_s') is not None else 'none'
        out.append('| ' + ' | '.join([v['title'][2], whole_list, _s(t['ms'] / 1000), said(t['longest'], 'place'),
                                      said(t['slowest'], 'place', 'ask'), ', '.join(t['missed']) or 'none']) + ' |')
    typical = []
    for kind, what in (('series', 'an episode'), ('movie', 'a film')):
        ms = [t['ms'] for v, t in found if v['title'][0] == kind]
        if ms:
            typical.append(f'{_s(statistics.median(ms) / 1000)} for {what} ({len(ms)})')
    return out + ['', f"Typical title lookup: {', '.join(typical)}."]


def requests_of(run_dir):
    """What the stand-in sent each indexer in a check (requests_by_indexer), from the folder's logs/standin.log: the
    check's ending and the Speed Check page read it the same way."""
    return requests_by_indexer(allowance.requests_in(os.path.join(run_dir, 'logs', 'standin.log')))


# --------------------------------------------------------------------------- the verdict and the report

def judged(check):
    """The visits a check judges: all but the one the cap rule stopped (its play was cut by the limit, so it says nothing
    of KaijuFlow)."""
    return [v for v in check.get('visits') or [] if not v.get('cut_by_limit')]


def check_fails(check):
    """Check-level fails beyond individual titles (#1006): provider connections over the plan, unplanned Distributor
    crashes, and failed Full-check scenes. Returns [{'kind', 'short', 'detail'}]."""
    out = []
    conns = check.get('connections') or {}
    over = conns.get('over') or []
    if over:
        plan = conns.get('plan')
        worst = max(over, key=lambda o: o.get('by') or 0)
        during = ', '.join(worst.get('showing') or ()) or 'no video'
        when = f" at {worst['t']}" if worst.get('t') else ''
        out.append({
            'kind': 'connections',
            'short': f"provider connections went over the plan (peak {worst['total']} of {plan}, +{worst['by']} during {during})",
            'detail': (f"Provider connections went over the plan{when}: {worst['total']} of {plan} (+{worst['by']}), "
                       f"during {during}" + (f' ({len(over)} readings over the plan)' if len(over) > 1 else '')),
        })
    crashes = check.get('distributor_crashes') or []
    if crashes:
        first = crashes[0]
        during = ', '.join(first.get('showing') or ()) or 'no video'
        when = f" at {first['t']}" if first.get('t') else ''
        out.append({
            'kind': 'distributor',
            'short': f"the Distributor stopped on its own ({first['said']} during {during})",
            'detail': (f"Distributor stopped on its own{when}: {first['said']}, during {during}"
                       + (f' ({len(crashes)} unplanned stops)' if len(crashes) > 1 else '')),
        })
    for scene in check.get('scenes') or []:
        if scene.get('ok') is False:
            out.append({
                'kind': 'scene',
                'short': f"{scene['name']} failed ({scene.get('why') or 'failed'})",
                'detail': f"{scene['name']}: {scene.get('why') or 'failed'}",
            })
    return out


def verdict(check, outcomes):
    """'pass', 'fail' or None (no verdict: the check did not finish, the cap rule stopped it, or it failed)."""
    if check.get('status') != 'ok':
        return None
    return 'fail' if any(o['outcome'] == FAIL for o in outcomes) or bool(check_fails(check)) else 'pass'


def _s(x):
    return f'{x:.2f} s'


def no_verdict_text(check):
    """Why a check has no verdict, in one sentence."""
    status = check.get('status')
    if status == 'null':
        n = check['null']
        return f"No verdict: {n['indexer']} said its limit was reached at {n['time']}, so the check stopped (the cap rule)."
    if status == 'stopped':
        return f"No verdict: the check was {check.get('stopped_text') or 'stopped'}."
    return f"No verdict: the check failed: {check.get('error')}"


def headline(check, outcomes):
    """The report's first line and the INDEX.md row's, with how many titles gave the right video and how many had nothing to
    show (#612): `Pass: 0 fails in 5 titles (4 gave the right video, 1 had nothing to show).` / `Fail: 2 of 5 titles failed ...`."""
    v = verdict(check, outcomes)
    gave = (f"{sum(1 for o in outcomes if o['outcome'] == PLAYED)} gave the right video, "
            f"{sum(1 for o in outcomes if o['outcome'] == NOTHING)} had nothing to show")
    if v is None:
        return no_verdict_text(check) + (f' Until then {gave}.' if outcomes else '')
    fails = [o for o in outcomes if o['outcome'] == FAIL]
    extra = [f['short'] for f in check_fails(check)]
    if v == 'pass':
        return f"Pass: 0 fails in {br.plural(len(outcomes), 'title')} ({gave})."
    if fails and not extra:
        return f"Fail: {len(fails)} of {br.plural(len(outcomes), 'title')} failed (" + '; '.join(o['label'] for o in fails) + f'); {gave}.'
    if extra and not fails:
        return f"Fail: {'; '.join(extra)} ({br.plural(len(outcomes), 'title')}: {gave})."
    return (f"Fail: {len(fails)} of {br.plural(len(outcomes), 'title')} failed ("
            + '; '.join(o['label'] for o in fails) + f"); {'; '.join(extra)}; {gave}.")


def busy(load):
    """Whether the machine was busy at a 1-minute load average (None: not read)."""
    return load is not None and load >= BUSY_LOAD


def beside_line(names):
    """That the everyday Codename: Kaiju's containers `names` ran beside a quick check or a Drill-down (#1442): whoever reads its times is told."""
    return (f"The everyday Codename: Kaiju ({', '.join(names)}) ran beside this check and shared the Usenet provider's connections "
            'with it: a film played there in that time can have made the check slower.')


def check_said(c):
    """What one Play-time check said of a Source: its status (`verified`, `blocked`), else passed or failed."""
    return c['status'] or ('passed' if c['ok'] else 'failed')


def checked_text(o):
    """The Sources a visit's Play-time check looked at, with what each check said: `A.2020.1080p (verified), B (blocked)`."""
    return ', '.join('%s (%s)' % (c['release'], check_said(c)) for c in o['checked']) or 'none'


def check_name(check):
    """`Quick check`, `Full check` (#271) or `Drill-down` (#272), as the report and its tickets name the check."""
    return checkkinds.NAMES.get(check.get('kind'), checkkinds.NAMES[checkkinds.QUICK])


def ticket_texts(check, outcomes):
    """One ready-to-file ticket per fail and per check miss: [(title, body)]."""
    name = check_name(check)
    version = f"Version {check['version']['version']}, " if check.get('version') else ''  # #558
    where = f"{name} `{check['folder']}` ({version}commit {str(check.get('commit') or '?')[:7]}, {check['started']})"
    out = []
    for o in outcomes:
        tid, kind = o['id'], o['kind']
        froze = bool((o.get('watch') or {}).get('freeze'))
        proven = ('The fix is proven by a Drill-down that watches this title, as the full check does: '
                  f"`{fixing.drill_command({'title': [None, tid], 'outcome': o})}`." if froze
                  else 'The fix is proven by a drill-down on this title.')
        if o['outcome'] == FAIL:
            out.append((f"{name} fail: {o['label']}",
                        f"{where}: pressing Best on **{o['label']}** (`{tid}`, {kind}) failed: {o['why']}.\n\n"
                        f"Release played: {o['release'] or 'none'}. Sources in the list: {o['sources']}; checked: "
                        f"{checked_text(o)}.\n\n"
                        'A fail is no video, the wrong title or episode, a video too short to be the title, or video that froze while watched '
                        '(tools/brain/docs/rules.md, "What is a fail"). ' + proven))
        for m in o['check_misses']:
            if m.get('froze'):  # a full check's watch: the Source played, then froze
                out.append((f"Check miss: {m['release']}",
                            f"{where}: the health check passed **{m['release']}** for {o['label']} (`{tid}`), and its video "
                            f"then {m['froze']}. The play is a fail.\n\n"
                            'A check miss is a Source the health check passed that the Yamata Reactor refused or that froze '
                            '(GLOSSARY.md "Check miss"). ' + proven))
                continue
            out.append((f"Check miss: {m['release']}",
                        f"{where}: the health check passed **{m['release']}** for {o['label']} (`{tid}`), and the Yamata Reactor then "
                        f"refused it: {m['reason'] or 'no reason given'}. The play {'still came, after a Regeneration' if o['video'] else 'gave no video'}.\n\n"
                        'A check miss counts even when a Regeneration saved the play (tools/brain/docs/rules.md, "What is reported but is not a fail"). '
                        'The fix is proven by a drill-down on this title.'))
    conns = check.get('connections') or {}
    over = conns.get('over') or []
    if over:
        plan = conns.get('plan')
        worst = max(over, key=lambda o: o.get('by') or 0)
        lines = [f"- {o.get('t') or '?'}: {o['total']} of {plan} (+{o['by']}), during {', '.join(o.get('showing') or ()) or 'no video'}"
                 for o in over]
        out.append((f"{name} fail: provider connections went over the plan (+{worst['by']})",
                    f"{where}: provider connections counted from outside Codename: Kaiju exceeded the plan of {plan} "
                    f"(peak {worst['total']}, +{worst['by']}).\n\n" + '\n'.join(lines)))
    for crash in check.get('distributor_crashes') or []:
        during = ', '.join(crash.get('showing') or ()) or 'no video'
        when = f" at {crash['t']}" if crash.get('t') else ''
        out.append((f"{name} fail: Distributor stopped on its own ({crash['said']})",
                    f"{where}: the Distributor stopped unexpectedly{when} ({crash['said']}) during {during}."))
    for scene in check.get('scenes') or []:
        if scene.get('ok') is False:
            out.append((f"{name} fail: {scene['name']}",
                        f"{where}: scene **{scene['name']}** failed: {scene.get('why') or 'failed'}."))
    return out


def played_line(check):
    """The report's line for a check that did not play every title: how many it played, and the play the cap rule cut,
    which is played but not judged. [] when every title was played and judged."""
    visits = check.get('visits') or []
    drawn = check.get('planned') or len(check.get('titles') or [])  # the plays planned: a full check's browsing left out
    cut = sum(1 for v in visits if v.get('cut_by_limit'))
    if len(visits) >= drawn and not cut:
        return []
    return [f"\nPlayed {len(visits)} of {br.plural(drawn, 'title')}" + (f"; {cut} cut by the limit, not judged." if cut else '.')]


def allowed_word_lines(outcomes):
    """The report's lines for the allowed words offered (#286): each with the play that offered it and its release, the
    proof. Added through normal review, no extra owner OK (spec #279, Q27)."""
    out = []
    for o in outcomes:
        a = o.get('allowed_word')
        if not a:
            continue
        sure = f"; Codename: Kaiju made it sure by: {a['proof']}" if a.get('proof') else ''
        out.append(f"- `{a['word']}` ({a['where']}), offered by {o['label']}: {a['release']} played the right title (its video "
                   f"file {a['video']} fits{sure}). Added through normal review: the tag lists of both copies of the strict "
                   'rule (tools/brain/quickcheck.py, src/parsers/searchFlow.ts) and a row in tests/fixtures/release-names/table.tsv.')
    return out


def regenerations_line(outcomes):
    """The Regenerations of a check in one line: how many, in how many titles, how many ended in video; or that none
    happened. A check from before #443 counts them as `fallbacks` (brainreport.judged_regenerations)."""
    fell = [o for o in outcomes if br.judged_regenerations(o)]
    if not fell:
        return 'Regenerations not tested this time: no play regenerated.'
    return (f"{br.plural(sum(br.judged_regenerations(o) for o in fell), 'Regeneration')} in {br.plural(len(fell), 'title')}; "
            f"{sum(1 for o in fell if o['video'])} of them ended in video.")


def typical_line(outcomes):
    """The typical title to video of a check in one line: the median of the fresh plays with the right video (a
    full check's next-episode plays and post-12-title scenes left out)."""
    skip_roles = (fullcheck.NEXT_EPISODE, *fullcheck.SCENE_ROLES)
    times = [o['title_to_video'] for o in outcomes if o['outcome'] == PLAYED and o['title_to_video'] is not None
             and o.get('role') not in skip_roles]
    if not times:
        return 'None: no play gave the right video.'
    return (f"{_s(statistics.median(times))} (median of {br.plural(len(times), 'play')} with the right video; the list plus "
            'the start, the Browse pause left out).')


PREPARE_HEADS = ('Title', 'Outcome', 'Archive', 'Prepare', 'Unravel', 'Backend')


def prepare_rows(check, outcomes):
    """Per-play Prepare / Unravel / Backend ms and archive kind for every judged play (#1300).

    Works directly from each visit's kept step lines, imports, and waited breakdown (or the outcome alone when the check
    record carries no visits), even for fast starts (<= 20 s) where `visit['waited']` is None.
    """
    visits = judged(check)
    pairs = (list(zip(visits, outcomes)) if visits and len(visits) == len(outcomes)
             else [(v, None) for v in visits] if visits
             else [(None, o) for o in outcomes])
    rows = []
    for v, o in pairs:
        if v is not None:
            info = starts.prepare_breakdown(v, o)
            if o and info['prepare_ms'] is None and info['archive_kind'] == starts.UNKNOWN_ARCHIVE and o.get('prepare'):
                info = dict(o['prepare'])
            label = (o or {}).get('label') or v.get('label') or (v.get('title') or [None, None, '?'])[2]
            status = (o or {}).get('outcome') or ''
        else:
            info = dict(o['prepare']) if o.get('prepare') else starts.prepare_breakdown({}, o)
            label = o.get('label') or '?'
            status = o.get('outcome') or ''
        rows.append({'label': label, 'outcome': status, **info})
    return rows


def prepare_report_lines(check, outcomes):
    """The report's table of per-play Prepare / Unravel / Backend ms and archive kind (#1300)."""
    rows = prepare_rows(check, outcomes)
    if not rows:
        return ['None.']
    out = ['| ' + ' | '.join(PREPARE_HEADS) + ' |', '|' + '---|' * len(PREPARE_HEADS)]
    for r in rows:
        out.append('| ' + ' | '.join([
            str(r['label']).replace('|', '/'),
            r['outcome'] or '-',
            r['archive_kind'],
            starts.ms_text(r['prepare_ms']),
            starts.ms_text(r['unravel_ms']),
            starts.ms_text(r['altmount_ms']),
        ]) + ' |')
    preps = [r['prepare_ms'] for r in rows if r['prepare_ms'] is not None]
    if preps:
        unrs = [r['unravel_ms'] for r in rows if r['unravel_ms'] is not None]
        ams = [r['altmount_ms'] for r in rows if r['altmount_ms'] is not None]
        parts = [f"Unravel {starts.ms_text(round(statistics.median(unrs)))}" if unrs else 'Unravel -',
                 f"Backend {starts.ms_text(round(statistics.median(ams)))}" if ams else 'Backend -']
        out += ['', f"Typical prepare: {starts.ms_text(round(statistics.median(preps)))} (median of {br.plural(len(preps), 'play')}; {', '.join(parts)})."]
    return out


def slow_start_text(o):
    """One start over SLOW_START_S in the report, with what it waited on (starts.waited)."""
    waits = starts.text(o.get('waited'))
    return f"- {o['label']}: video {_s(o['start_s'])} after the press. " + (f'It waited on: {waits}.' if waits else 'What it waited on was not kept.')


def connections_report_lines(connections):
    """The report's section for the per-second provider connection count from outside Kaiju (#1006); [] when absent."""
    if not connections:
        return []
    plan, peak, reads, unread = connections.get('plan'), connections.get('peak', 0), connections.get('reads', 0), connections.get('unread', 0)
    over = connections.get('over') or []
    lines = ['## Provider connections (counted every second from outside Codename: Kaiju)', '']
    tail = f'; {unread} unread' if unread else ''
    lines.append(f'Peak {peak} of {plan} plan connections ({br.plural(reads, "read")}{tail}).')
    if over:
        for o in over:
            when = f" at {o['t']}" if o.get('t') else ''
            during = ', '.join(o.get('showing') or ()) or 'no video'
            lines.append(f"- Over the plan{when}: {o['total']} connections ({o['by']} over {plan}), during {during}.")
    else:
        lines.append('Never went over the plan.')
    return lines


def distributor_report_lines(crashes):
    """The report's section for the Distributor's health during the check (#1006)."""
    lines = ['## Distributor', '']
    if not crashes:
        lines.append('Stayed running throughout the check (no unplanned stops).')
        return lines
    for c in crashes:
        when = f" at {c['t']}" if c.get('t') else ''
        during = ', '.join(c.get('showing') or ()) or 'no video'
        lines.append(f"- Stopped on its own{when}: {c['said']}, during {during}.")
    return lines


def features_report_lines(features):
    """The report's table of features (`worked`, `failed`, or `never came up`, #1006); [] when absent."""
    if not features:
        return []
    lines = ['## Features', '', '| Feature | Status | Detail |', '|---|---|---|']
    for f in features:
        lines.append(f"| {f['name']} | {f['result']} | {f['say']} |")
    return lines


def distributor_tuning_lines(rows):
    """The report's table of the 10 Distributor tuning settings (#1006); [] when absent."""
    if not rows:
        return []
    lines = ['## Distributor tuning', '', '| Setting | Value | Default |', '|---|---|---|']
    for r in rows:
        changed = ' (changed)' if r['value'] != r['default'] else ''
        lines.append(f"| {r['label']} | {r['value']}{changed} | {r['default']} |")
    return lines


def render_report(check, outcomes):
    """report.md of a quick check: pass or fail first (and a busy machine), the fails, then slow plays, check misses, Regenerations, nothing to
    play, the typical title to video, measuring-only per-play tables (Title lookup, Prepare & Unravel, Connection peaks,
    Container resources), the allowed words offered (#286), and a ticket text for each fail and check miss. No comparison
    with an earlier check."""
    suffix = ' (no Head start)' if check.get('head_start') is False else ''
    lines = [f"# {check_name(check)}{suffix} {check['started']}", '', headline(check, outcomes), '']
    if busy(check.get('start_load')):  # #612: it stops no check, so whoever reads the times is told
        lines += [f"The machine was busy when the check started (1-minute load average {check['start_load']:.2f}; {BUSY_LOAD:.2f} or "
                  'more is busy), so its times may be slower than on a quiet one.', '']
    if check.get('everyday_beside'):
        lines += [beside_line(check['everyday_beside']), '']
    no_length = [v['label'] for v in judged(check) if v.get('runtime_error')]
    if no_length:  # #611: the too-short rule was off for them
        lines += [f"TMDB could not be asked for the length of {br.plural(len(no_length), 'title')} ({', '.join(no_length)}), so a video "
                  f"too short for {'it' if len(no_length) == 1 else 'them'} was not looked for.", '']
    v = check.get('version')
    if v:  # #558: a check on a Version's image names it, its commit and each image's fingerprint (one from 0.9.0 on)
        image = v.get('codename_kaiju') or v.get('kaijuflow')  # a check before #757 saved it under the old name
        altmount = f", AltMount {v['altmount']}" if 'altmount' in v else ''
        lines += [f"Version {v['version']}, commit {v['commit']}: Codename: Kaiju {image}{altmount}.", '']
    if check.get('tvdb') == 'off':  # #399: a check may play without TVDB on purpose (testbed.py tvdb off)
        lines += ['TVDB was off for this check (testbed.py tvdb off): its plays looked titles up without TVDB; '
                  f'`{testbed.TVDB_ON}` puts the key back.', '']
    if check.get('named_by') == 'cinemeta' and check.get('titles'):  # #401: a Drill-down of an episode TMDB does not know
        lines += [f"Cinemeta named this title ({check['titles'][0][2]}): TMDB does not know the episode as a Stremio viewer "
                  'numbers it.', '']
    if verdict(check, outcomes) is None and not outcomes:
        if check.get('kind') == drill.KIND:
            lines += drill.report_lines(check.get('drill'), check.get('drill_error')) + ['']
        lines += searchrecord.report_lines(check)
        return '\n'.join(lines) + '\n'
    fails = [o for o in outcomes if o['outcome'] == FAIL]
    extra_fails = check_fails(check)
    if fails or extra_fails:
        lines += (['## Fails', '']
                  + [f"- {o['label']}: {o['why']}." for o in fails]
                  + [f"- {f['detail']}." for f in extra_fails] + [''])
    slow = [o for o in outcomes if o['slow']]
    lines += [f'## Slow plays (video later than {SLOW_PLAY_S} s after the press)', '']
    lines += [f"- {o['label']}: video {_s(o['start_s'])} after the press." for o in slow] or ['None.']
    lines += ['', f'## Starts over {SLOW_START_S} s (from the press to the video, with what it waited on; not a fail)', '']
    lines += [slow_start_text(o) for o in outcomes if (o.get('start_s') or 0) > SLOW_START_S] or ['None.']
    misses = [(o, m) for o in outcomes for m in o['check_misses']]
    watched = check.get('kind') == fullcheck.FULL_CHECK or any(o.get('watch') for o in outcomes)  # drill --full watches too
    lines += ['', '## Check misses (a Source the health check passed that the Yamata Reactor refused'
              + (' or that froze' if watched else '') + ')', '']
    lines += [f"- {o['label']}: {m['release']}: {m['reason'] or 'no reason given'}." for o, m in misses] or ['None.']
    fell = [o for o in outcomes if br.judged_regenerations(o)]
    lines += ['', '## Regenerations', '', regenerations_line(outcomes)]
    lines += [f"- {o['label']}: {br.plural(br.judged_regenerations(o), 'Regeneration')}, {'ended in video' if o['video'] else 'no video'}." for o in fell]
    nothing = [o for o in outcomes if o['outcome'] == NOTHING]
    lines += ['', '## Nothing to play', '']
    for o in nothing:
        lines.append(f"- {o['label']}: {o['why']}.")
        lines += [f"  - {c['release']}: {check_said(c)}" for c in o['checked']]
    if not nothing:
        lines.append('None.')
    lines += ['', '## Typical title to video', '', typical_line(outcomes)]
    lines += played_line(check)
    if check.get('kind') == fullcheck.FULL_CHECK:
        lines += [''] + fullcheck.report_lines(check, outcomes)
    lines += ['', '## Indexers', ''] + indexer_lines(check, outcomes)
    lines += ['', '## Found by', ''] + way_lines(check, outcomes)
    lines += ['', '## Title lookup', ''] + title_lookup_lines(check)
    lines += ['', '## Prepare & Unravel', ''] + prepare_report_lines(check, outcomes)
    lines += [''] + peaks.report_lines(peaks.check_peaks(check))
    if check.get('connections') is not None:
        lines += [''] + connections_report_lines(check['connections'])
    if check.get('connections') is not None or check.get('distributor_crashes'):
        lines += [''] + distributor_report_lines(check.get('distributor_crashes') or [])
    if check.get('distributor_settings'):
        lines += [''] + distributor_tuning_lines(check['distributor_settings'])
    if check.get('features'):
        lines += [''] + features_report_lines(check['features'])
    lines += [''] + searchrecord.report_lines(check)
    lines += ['', '## Allowed words offered', ''] + (allowed_word_lines(outcomes) or ['None.'])
    lines += [''] + diagnosis.report_section(check.get('diagnosis'), check.get('diagnosis_error'))
    if check.get('kind') == drill.KIND:
        lines += [''] + drill.report_lines(check.get('drill'), check.get('drill_error'))
    lines += [''] + searches.report_lines(check)  # each title's sure Sources and queries (#420)
    tickets = ticket_texts(check, outcomes)
    if tickets:
        lines += ['', '## Tickets to file', '']
        for title, body in tickets:
            lines += [f'### {title}', '', body, '']
    return '\n'.join(lines).rstrip('\n') + '\n'
