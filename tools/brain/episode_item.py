"""What an indexer's item is to a play's drawn episode (#868), for the Clues that say no indexer holds it (clues.py:
indexer-answer-names-episode, season-pack-search). A no there blames the indexers, so it stands only when nothing in hand
could be the episode or a pack holding it: `read` says an item is the episode or a pack by the check's title rule
(quickcheck.right_title) or by a plain range the rule does not read (`S01-05`), MAYBE when it could be, and None only for
one that is surely something else.

This is no copy of a Codename: Kaiju rule (ADR 0015): the app's rules choose what to play, and turn away what they do not
know. This one only doubts, wider than any of them, so it holds no list of theirs: a word of two or three letters before
the marker may be a country's tag, whichever countries the app knows (titleMatching.ts, COUNTRY_CODES)."""
import collections
import datetime
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import namefold  # noqa: E402

EPISODE, PACK, MAYBE = 'episode', 'pack', 'maybe'
# title: the draw's [type, id, label, kind, date]; show: its name; names: the other names the play searched by; known:
# every other name its title lookup knew; numbers: the episode's numbers counted straight through, as the play asked them
Drawn = collections.namedtuple('Drawn', 'title show names known season episode numbers')

# Words that do not make a longer title when they stand between a show's name and its marker, beside a year and any word of
# two or three letters (a country, a language, a service): release tags, languages, and words for the whole show.
WHOLE = {'complete', 'series', 'season', 'seasons', 'collection', 'collections', 'box', 'boxset', 'set', 'pack', 'batch', 'all',
         'integrale', 'komplett', 'komplette', 'completa', 'completo'}
PLAIN_WORDS = WHOLE | {
    'a', 'show', 'full', 'entire', 'original', 'miniseries', 'mini', 'episode', 'episodes', 'version',
    '4k', '8bit', '10bit', '480p', '540p', '576p', '720p', '1080p', '1080i', '2160p', 'bluray', 'bdrip', 'brrip',
    'remux', 'webrip', 'webdl', 'hdtv', 'dvdrip', 'x264', 'x265', 'h264', 'h265', 'hevc', 'hdr10', 'proper', 'repack', 'internal', 'remastered', 'extended', 'uncut',
    'uncensored', 'anime', 'multi', 'dual', 'audio', 'dubbed', 'subbed', 'subs', 'vostfr', 'nordic', 'english', 'german',
    'french', 'truefrench', 'italian', 'spanish', 'latino', 'portuguese', 'dutch', 'flemish', 'swedish', 'danish',
    'norwegian', 'finnish', 'polish', 'czech', 'hungarian', 'russian', 'turkish', 'greek', 'hindi', 'japanese', 'korean',
    'chinese', 'arabic', 'hebrew'}
DISC = re.compile(r'bluray|blu|uhd|dvd\w*|bd\w*')  # `Brothers.2009.COMPLETE.BLURAY`: a whole disc, not a whole show

SEASON = r'(?:s|se|t|seasons?|series|staffel|saison|temporada)[ ._-]*0*(\d{1,3})'
EP = r'(?:e|eps?|episodes?|folge)[ ._-]*0*(\d{1,4})(?!\d)'
ANY = 'any'  # a season its marker does not number (`The.Final.Season`)
COUNTS = ['one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten']
ORDINALS = ['first', 'second', 'third', 'fourth', 'fifth', 'sixth', 'seventh', 'eighth', 'ninth', 'tenth']
NUMBERED = re.compile(rf'(?:(\d{{1,2}})(?:st|nd|rd|th)|({"|".join(ORDINALS)}))[ ._-]+(?:season|series)(?![a-z])(?:[ ._-]*{EP})?')
POINTS = [re.compile(p) for p in (
    SEASON + r'[ ._-]*(?:' + EP + r'|x(?!26[45])0*(\d{1,4})(?!\d))',  # S03E02, Season 3 Episode 2
    r'0*(\d{1,2})x(?!26[45])0*(\d{1,4})(?!\d)',  # 3x02
    r's(\d{1,2})(\d{2})(?!\d)',  # S0302
    SEASON + r'(?!\d)')]  # S03, Season 3, S03D01
SPELT = re.compile(rf'(?:seasons?|series)[ ._-]+({"|".join(COUNTS)})(?![a-z])')
# numbered, but not by season: the last season, a part, a volume, `5 Seasons`
PART = re.compile(r'(?:vol|volume|parts?|book|cour)[ ._-]*\d{1,3}(?!\d)')
OTHERWISE = re.compile(rf'(?:final|last)[ ._-]+(?:season|series)(?![a-z])|{PART.pattern}|\d{{1,2}}[ ._-]+seasons(?![a-z])'
                       rf'|(?:seasons?|series)[ ._-]+(?:{"|".join(COUNTS)})[ ._-]+(?:to|thru|through|and)(?![a-z])')
ONWARD = re.compile(r'[ ._]*-[ ._]*(?:current|present|now|end)(?![a-z])')  # `S01-Current`
YEAR_SEASON = re.compile(r's((?:19|20)\d\d)(?:[ ._-]*' + EP + r')?(?!\d)')  # S2017E38
JOIN = re.compile(r'[ ._]*(?:[-~+,/]|(?:to|thru|through|and|bis)(?=[ ._]|s?\d))?[ ._]*')
PLAIN_JOIN = re.compile(r'[-~]|[ ._]*(?:to|thru|through|bis)[ ._]*')
DATE = re.compile(r'(\d{1,4})[ ._-](\d{1,2})[ ._-](\d{1,4})(?!\d)|((?:19|20)\d\d)(\d\d)(\d\d)(?!\d)|(\d\d)(\d\d)(\d\d)(?!\d)')
MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']
MONTH = re.compile(rf'(?<![a-z])({"|".join(MONTHS)})[a-z]*(?=[ ._-])')
BARE = re.compile(r'0*(\d{1,4})(?![0-9a-z])')


def _point(text, drawn):
    """(season, episode, where it ends, whether it is written plainly) of the marker `text` starts with: season ANY when it
    is not numbered, None when only an episode is (`E118`); episode None for a whole season. None when it starts none."""
    m = YEAR_SEASON.match(text)
    if m:  # S2017E38 is the season of a year; S2003 may be S20E03
        year, aired = m.group(1), (drawn.title[4] or '')[:4]
        split = (int(year[:2]), int(year[2:]))
        return (ANY, None, m.end(), False) if not aired or year == aired or split == (drawn.season, drawn.episode) \
            else (0, 0, m.end(), False)
    for n, rx in enumerate(POINTS):
        m = rx.match(text)
        if m:
            nums = [int(x) for x in m.groups() if x is not None]
            return nums[0], nums[1] if len(nums) > 1 else None, m.end(), n != 2 and not text[m.end():m.end() + 1].isalpha()
    m = NUMBERED.match(text)
    if m:
        season = int(m.group(1)) if m.group(1) else ORDINALS.index(m.group(2)) + 1
        return season, int(m.group(3)) if m.group(3) else None, m.end(), False
    m = OTHERWISE.match(text)
    if m:
        return ANY, None, m.end(), False
    m = SPELT.match(text)
    if m:
        return COUNTS.index(m.group(1)) + 1, None, m.end(), False
    m = re.match(EP, text)
    return (None, int(m.group(1)), m.end(), False) if m else None


def _markers(text, drawn):
    """([(season, episode)], plain) of the markers `text` starts with, joined as a range or a list (`S01-05`,
    `S03E01-E08`, `S01+S02`, `S01 05`); `plain` False when they can be read another way. None when it starts with none."""
    first = _point(text, drawn)
    if not first:
        return None
    season, episode, end, plain = first
    out = [(season, episode)]
    while True:
        if ONWARD.match(text, end):
            return [*out, (ANY, None)], False
        join = JOIN.match(text, end)
        rest, sep = text[join.end():], join.group(0)
        more = _point(rest, drawn) if sep or rest[:1] in ('e', 's') else None
        if more:
            season, episode, ends, sure = (out[-1][0] if more[0] is None else more[0]), *more[1:]
            # `S01 - S05` is as plain as `S01-S05`
            plain = plain and (sure or more[0] is None) and bool(PLAIN_JOIN.fullmatch(sep.strip(' ._') or ' '))
            out.append((season, episode))
            end = join.end() + ends
            continue
        bare = BARE.match(rest)
        spaced = not sep.strip(' ._')  # `S01 05`: an indexer writes the dash as a space or a dot
        if not sep or not bare or re.match(r'\d\.\d(?!\d)', rest) or (len(bare.group(0)) != 2 if spaced else len(bare.group(0)) > 3):
            return out, plain  # (the 5.1 of a sound track, a year, a resolution)
        n = int(bare.group(1))
        if n <= (out[-1][1] if out[-1][1] is not None else out[-1][0] if isinstance(out[-1][0], int) else 0):
            return out, plain  # no range goes back: `S02E03 - 001` tells its number counted straight through
        out.append((out[-1][0], n) if out[-1][1] is not None or out[-1][0] in (None, ANY) else (n, None))
        plain = plain and bool(PLAIN_JOIN.fullmatch(sep))
        end = join.end() + bare.end()


def _covers(points, plain, drawn):
    """PACK when the markers plainly hold the drawn episode, EPISODE when they are just it, MAYBE when they could, None
    when they cannot: each marker, and all between the first and the last."""
    want = (drawn.season, drawn.episode)
    if any(s is ANY for s, _ in points):
        return MAYBE
    if points[0][0] is None:
        numbers = [e for _, e in points]
        wanted = {drawn.episode, *drawn.numbers}
        unknown = not drawn.numbers and drawn.season > 1 and max(numbers) >= drawn.episode  # its own number was not asked
        return MAYBE if unknown or any(min(numbers) <= n <= max(numbers) for n in wanted) else None
    here = [s == want[0] and e in (None, want[1]) for s, e in points]
    low = min((s, e or 0) for s, e in points)
    high = max((s, float('inf') if e is None else e) for s, e in points)
    if any(here) or low <= want <= high:
        return MAYBE if not plain else EPISODE if points == [want] else PACK
    # S01E1179: the episode counted straight through, posted as season 1's; a smaller number is its part's own
    # (`Attack on Titan Final Season Part 2` 02), and season 1's S01E02 another episode
    return MAYBE if any(s == 1 and e in drawn.numbers and e > drawn.episode for s, e in points) else None


def _dated(text, aired):
    """MAYBE when `text` starts with a date that may be the episode's air date `aired`, a day to either side; None when it
    is another day; False when it starts with no date."""
    m = DATE.match(MONTH.sub(lambda x: f'{MONTHS.index(x.group(1)) + 1:02d}', text[:40]))
    if not m:
        return False
    nums = [x for x in m.groups() if x]
    days = set()
    for y, mo, d in ((0, 1, 2), (2, 1, 0), (2, 0, 1)):
        year = int(nums[y]) + (2000 if len(nums[y]) == 2 else 0)
        if year < 1928:  # the first show on television: `3.02.1080p` is no date
            continue
        try:
            days.add(datetime.date(year, int(nums[mo]), int(nums[d])))
        except ValueError:
            continue
    sure = any(len(x) == 4 for x in nums) or m.group(1) is None  # `14-03-24` may be no date at all
    if not days:
        return False
    try:
        day = datetime.date.fromisoformat(aired or '')
    except ValueError:
        return MAYBE if sure else False
    return MAYBE if any(abs((x - day).days) <= 1 for x in days) else None if sure else False


def _another_year(word, drawn):
    """Whether `word` is a year that is not the show's: its year is no later than the episode's, and season 1's its own."""
    aired = (drawn.title[4] or '')[:4]
    if not aired.isdigit() or not re.fullmatch(r'(19|20)\d\d', word):
        return False
    return int(word) > int(aired) + 1 or (drawn.season == 1 and int(word) < int(aired) - 1)


def _after_name(rel, gap, at, drawn, numbered):
    """(what the words from `at` on, right after the show's name, make of the item, whether that is a range standing right
    there, at most a year between): PACK, EPISODE or MAYBE, or None for another episode or a longer title. `numbered`: the
    release names an episode somewhere, so a number alone is not its marker (`Casualty.24.7.S01E02`)."""
    text = [''] * (len(rel) + 1)
    for k in range(len(rel) - 1, at - 1, -1):
        text[k] = rel[k] + (gap[k + 1] if k + 1 < len(rel) else '') + text[k + 1]
    inside = aka = whole = False
    for k in range(at, len(rel)):
        brackets = re.findall(r'[\[\](){}]', gap[k])
        inside = brackets[-1] in '[({' if brackets else inside
        dated = _dated(text[k], drawn.title[4])
        if dated is not False:
            return dated, False
        if PART.match(text[k]) and any(_another_year(w, drawn) for w in rel[at:k]):
            return None, False  # `Casualty.1909.Part2`: a part of another year's show
        got = _markers(text[k], drawn)
        if got:
            return _covers(*got, drawn), len(got[0]) > 1 and all(re.fullmatch(r'(19|20)\d\d', w) for w in rel[at:k])
        bare = BARE.match(text[k])
        if bare and not numbered and not re.fullmatch(r'(19|20)\d\d', rel[k]):  # `Show - 118`, `Show.302`
            pair = re.match(r'0*(\d{1,2})([ ._-])0*(\d{1,2})(?![0-9a-z])', text[k])  # `Show.3.02`, `Show 1-5`
            if int(bare.group(1)) in {drawn.episode, drawn.season * 100 + drawn.episode, *drawn.numbers} or (
                    pair and ((int(pair.group(1)), int(pair.group(3))) == (drawn.season, drawn.episode) or pair.group(2) == '-'
                              and int(pair.group(1)) <= drawn.season <= int(pair.group(3)))):
                return MAYBE, False
        word = rel[k]
        if word in WHOLE and not (k + 1 < len(rel) and DISC.fullmatch(rel[k + 1])):
            whole = True
        aka = aka or word == 'aka' or rel[k:k + 3] == ['a', 'k', 'a']
        if not (inside or aka or word in PLAIN_WORDS or re.fullmatch(r'[a-z]{2,3}|(19|20)\d\d|\d{5,}', word)):
            return (MAYBE if whole else None), False
    return (MAYBE if whole else None), False


def _ends_of(rel, name):
    """[(start, end)] of every place the name's words stand in the release's, however they are cut (`KaijuFlowWard`)."""
    out, whole = [], ''.join(name)
    for start in range(len(rel)):
        text = ''
        for end in range(start, len(rel)):
            text += rel[end]
            if not whole.startswith(text):
                break
            if text == whole:
                out.append((start, end + 1))
                break
    return out


def read(release, drawn):
    """(what, why) the item named `release` is to the drawn episode: EPISODE, PACK, MAYBE, or (None, '') for one that is
    surely something else: another episode or season of the show, a name with other words after it (`Casualty.1900s.S01E02`,
    `Brothers.and.Sisters.S02`), or one that holds the show's name elsewhere (an episode's title, the release group)."""
    import quickcheck  # the judge's own title rule and readings (it imports this module's caller)
    rel, gap = quickcheck.words(release), quickcheck._gaps(release)
    label = f'S{drawn.season:02d}E{drawn.episode:02d}'
    episodes, _ = quickcheck._markers(rel)
    if quickcheck.right_title(release, drawn.title, drawn.names)[0]:
        date = quickcheck.words(drawn.title[4] or '')
        if (drawn.season, drawn.episode) in episodes or (len(date) == 3 and quickcheck._holds(rel, date)):
            return EPISODE, ''
        return PACK, f'is a pack of season {drawn.season}, which may hold it'
    searched = [w for n in [drawn.show, *drawn.names] if not namefold.is_leftover_only(n, release)
                for w in quickcheck.name_words(n)]
    named = searched + [w for n in drawn.known if not namefold.is_leftover_only(n, release)
                        for w in quickcheck.name_words(n) if w and w not in searched]
    found = []
    for name in named:
        for start, at in _ends_of(rel, name):
            own = quickcheck._starts_own(rel, gap, start, named)
            front = rel[:start]
            what, is_range = _after_name(rel, gap, at, drawn, bool(episodes))
            if own and what == PACK and is_range and name in searched:
                return PACK, f'names a range that holds {label}'
            # `The.Show.S03`, `Other.AKA.Show.S03`: it may be the show; `Blood.Brothers.S02` is not Brothers
            own = own or front[-1:] == ['aka'] or front[-3:] == ['a', 'k', 'a'] or all(
                re.fullmatch(r'the|an?|\d+|s\d+(e\d+)?|e\d+|\d+x\d+', w) for w in front)
            if own and not what and 0 < len(front) <= 2:  # `05 - Show`, `S03E02 Show`
                before = quickcheck._plain(release).lstrip(' ._-[({')
                got = _markers(before, drawn)
                number = BARE.match(before)
                what = _covers(*got, drawn) if got else MAYBE if number and not episodes and int(number.group(1)) in {
                    drawn.episode, *drawn.numbers} else None
            # a longer name with the episode's own marker right behind it: the rule may have cut it wrong
            found.append(bool(what) if own else what == EPISODE)
    if any(found):
        holds = label if (drawn.season, drawn.episode) in episodes else f'may hold {label}'
        return MAYBE, f"holds the name and {holds}, but the check's title rule turns it away"
    return None, ''
