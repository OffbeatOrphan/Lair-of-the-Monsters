---
id: check-misses-searched-short-name
title: The right episode played, but the check's title rule does not try the short name KaijuFlow searched the show by (TVDB's 'Jimmy Fallon'), so it failed the release.
kind: wrong title
step: played
whose: test-only
status: fixed awaiting proof
match:
  - rules: 2
    sign: "wrong title | first_byte ok | the wrong title played: <release> (the name \"<title>\" is not in it)"
confirm:
  - clue: right-by-search-name
    answer: yes
fix: "#611: the check's title rule tries the names KaijuFlow searched by (the search line's other_names)"
seen:
  - check: 2026-12-03T184203Z-full-check
    title: The Tonight Show Starring Jimmy Fallon S03E41
    play: evidence/21-the-tonight-show-starring-jimmy-fallon-s03e41
    date: 2026-12-03
    rules: 2
  - check: 2026-12-03T195251Z-drill-down
    title: The Tonight Show Starring Jimmy Fallon S03E41
    play: evidence/01-the-tonight-show-starring-jimmy-fallon-s03e41
    date: 2026-12-03
    rules: 2
---

## What the viewer saw

The Tonight Show Starring Jimmy Fallon S03E41 played, from Jimmy.Fallon.2016.03.14.Shailene.Woodley.720p.HDTV.x264-CROOKS (the drawn air date, tagged S03E41 by the indexer), and the check called it the wrong title.

## Signs

The fingerprint: `wrong title | first_byte ok | the wrong title played: <release> (the name "<title>" is not in it)`

- Clue right-by-search-name, 2026-12-03T184203Z-full-check: "it fits by a name KaijuFlow searched by: Jimmy Fallon"
- `steps.jsonl`, 2026-12-03T184203Z-full-check: ""other_names": [{"name": "Jimmy Fallon", "from": "tvdb", "ask": "short"}]"
- `evidence.json`, 2026-12-03T184203Z-full-check: "the wrong title played: Jimmy.Fallon.2016.03.14.Shailene.Woodley.720p.HDTV.x264-CROOKS"
- Clue played-maybe-is-the-film, 2026-12-03T184203Z-full-check: "the drawn title is a series, not a film"

## Cause

Daily-show posts use the host's short name and the air date. KaijuFlow searched by TVDB's short name 'Jimmy Fallon' (the search line's other_names) and played the release on its id proof. The check's judge (quickcheck: right_title, then names(), TMDB's other names only) does not try that name, so 'The Tonight Show Starring Jimmy Fallon' is not in the release and the check failed it. The fix is the check's: the judge should also try the names the play searched by.

## How it was proved

The confirming test is a recipe of Clues: right-by-search-name answers yes. It passed on 2026-12-03T184203Z-full-check (check), 2026-12-03T195251Z-drill-down (repeat). Proved: it was repeated at will (2026-12-03T195251Z-drill-down, run on the owner's word with the everyday KaijuFlow stopped).
Written up from Case log `wrong-title-first-byte-6f7606e1` (the notes repo, `diagnosis/cases/wrong-title-first-byte-6f7606e1/`), cause 2.
Its Case log holds 1 other cause under the same fingerprint, each told apart by its own recipe: The right film played, but the check's strict title rule failed a yearless anime film that KaijuFlow kept as maybe; the judge has passed such a play since #359 (occurrence 1, Casebook entry `yearless-maybe-film-judged-strictly`).

## Ruled out

- (KaijuFlow's, for occurrence 2) KaijuFlow played a different episode or show: another Jimmy Fallon show (Late Night with Jimmy Fallon), or the episode TVDB's numbering gives (2015-11-23).: refuted (The played release names 2016.03.14, the drawn air date. DrunkenSlug's answer to the play's own ID search (imdbid=3444938, season 3, episode 41) lists it with season 3, episode 41, air date 2016-03-14, imdbid 3444938 and tvmazeid 718. Those are The Tonight Show's ids, not Late Night's. The guest list (Shailene Woodley, Eugene Levy, Catherine O'Hara) is that night's. It is the drawn episode.; Case log `wrong-title-first-byte-6f7606e1`, hypothesis 4).

## Fix

Workaround: a wrong title whose played release fits the drawn title by a name the play searched by (`right-by-search-name` yes) is a played title, not a wrong one. The cure is in the check, not KaijuFlow: `quickcheck.judge` should try the names the play's search line names (`other_names`, such as TVDB's short name) besides TMDB's (`names()`). #611 built it: `quickcheck.judge` tries them, with the same episode, air date and year rules. Proof waits on a Drill-down of The Tonight Show Starring Jimmy Fallon S03E41.

## History

- 2026-12-03: written up from Case log `wrong-title-first-byte-6f7606e1` (probable) by the diagnosing agent (#287).
- 2026-12-03: proved by the Drill-down 2026-12-03T195251Z-drill-down, added to the Case log with `case repeat`.
- 2026-12-06: fixed by #611 (the check's title rule tries the names KaijuFlow searched by), awaiting proof.
