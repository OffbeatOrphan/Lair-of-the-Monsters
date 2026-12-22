---
id: check-misses-proof-only-name
title: "The right film played, but the check's title rule does not try the names Codename: Kaiju held for proof only, and the release fit only one of those, so it failed the play."
kind: wrong title
step: played
whose: test-only
status: proved fixed
match:
  - rules: 3
    sign: "wrong title | first_byte ok | the wrong title played: <release> (the name \"<title>\" is not followed by a year (<n> wanted))"
confirm:
  - clue: right-by-proof-name
    answer: yes
fix: "#1088, PR #1111: the check's title rule tries the names Codename: Kaiju held for proof only, for a release an ID search of the drawn title found"
seen:
  - check: 2026-12-18T064950Z-quick-check
    title: "Crayon Shinchan the Movie: Action Kamen VS Leotard Devil"
    play: evidence/03-crayon-shinchan-the-movie-action-kamen-vs-leotard-devil
    date: 2026-12-18
    rules: 3
  - check: 2026-12-18T121144Z-drill-down
    title: "Crayon Shinchan the Movie: Action Kamen VS Leotard Devil"
    play: evidence/01-crayon-shinchan-the-movie-action-kamen-vs-leotard-devil
    date: 2026-12-18
    rules: 3
---

## What the viewer saw

Crayon Shinchan the Movie: Action Kamen VS Leotard Devil (1993) played, from Crayon.Shin-CHAN.ACTION.KAMEN.vs.HAIGURE.MAOU.(1993).[1080P.H.265], and the check called it the wrong title.

## Signs

The fingerprint: `wrong title | first_byte ok | the wrong title played: <release> (the name "<title>" is not followed by a year (<n> wanted))`

- Clue right-by-proof-name, 2026-12-18T064950Z-quick-check: "an ID search of the drawn title listed it (id:imdb)"
- `answers/ninjacentral/1354475861d78a6e73d2717d4bd21010bc95009299e3df25bca3d1819bca00f7.body`, 2026-12-18T064950Z-quick-check: "name="imdb" value="0409848""
- `steps.jsonl`, 2026-12-18T064950Z-quick-check: "{"name": "Crayon Shin-chan: Action Kamen vs Haigure Maou", "from": "manami", "ask": "proof"}"
- Clue right-by-search-name, 2026-12-18T064950Z-quick-check: "nor a name Codename: Kaiju searched by"
- Clue right-by-proof-name, 2026-12-18T064950Z-quick-check: "it fits by a name Codename: Kaiju held for proof only: Crayon Shin-chan: Action Kamen vs Haigure Maou"

## Cause

The release is the drawn film under its Japanese name: NinjaCentral's IMDb id search for tt0409848 gave it, tagged imdb 0409848 and year 1993, and Search Flow made it sure by manami's 'Crayon Shin-chan: Action Kamen vs Haigure Maou', a name held for proof only (ask proof). The check's judge (quickcheck.judge, right_title) tries the label's name, TMDB's other names and, since #611, the names searched by; not the proof-only ones. So the check failed a right play. The fix is the check's: the judge should also try the play's proof-only names (not TMDB's, which it tries already), but only for a release an ID search of the drawn title listed, as the Clue does, since a short proof name fits a franchise's next film too.

## How it was proved

The confirming test is a recipe of Clues: right-by-proof-name answers yes. It passed on 2026-12-18T064950Z-quick-check (check). Probable, not proved: it was not repeated at will (no Drill-down or replay has played it again).
Written up from Case log `wrong-title-first-byte-0ce8b70a` (the notes repo, `diagnosis/cases/wrong-title-first-byte-0ce8b70a/`).

## Ruled out

- (Codename: Kaiju's, a new cause, step search) Codename: Kaiju played another of the thirty-odd Crayon Shin-chan films, made sure by a loose proof-only name of the drawn one (manami holds such names as 'Crayon Shin-Chan Movie 01'), so the check was right to fail it.: refuted (NinjaCentral's answer to the play's own IMDb id search tags the played release with imdb 0409848 (the drawn tt0409848), the IMDb title 'Crayon Shin-chan: Action Mask vs. Leotard Devil' and the year 1993 (the drawn film's 1993-07-24). Its name, Action Kamen vs Haigure Maou, is the drawn film's Japanese name, word for word one of its proof names. It is the drawn film, not another Crayon Shin-chan film.; Case log `wrong-title-first-byte-0ce8b70a`, hypothesis 2).
- (Codename: Kaiju's, what changed: the commit, 9f9f2825 to 1945b0b1, the #1043 branch, which changes how a title's other names are held) The change moved the name the release fits from the names searched by (which the check tries) to the proof-only ones (which it does not), so a play the check passed before now fails.: refuted (The title has a main name in Latin letters, and the search line marks it neither nameless nor in another script. #1043's change marks only a title whose main name is empty, or in another script, and leaves the asked, short and proof tagging of the other names as it was (src/addon/titleResolver.ts, the otherNames list line is unchanged). The check also passes or fails a play by the names it held, not by which commit held them.; Case log `wrong-title-first-byte-0ce8b70a`, hypothesis 3).

## Fix

Built by #1088, in the check, not Codename: Kaiju: `quickcheck.judge` tries the play's proof-only names for a release an ID search of the drawn title (IMDb, TMDB or TVDB) found, with the same year and episode rules. A name that is only the start of a longer name of the title (`Crayon Shin-chan`) does not count, since the series' other films fit it too. The Clue right-by-proof-name and the judge ask one shared rule (`clues.proof_names_fitting`). Proof waits on a Drill-down of Crayon Shinchan the Movie: Action Kamen VS Leotard Devil.

## History

- 2026-12-18: written up from Case log `wrong-title-first-byte-0ce8b70a` (probable) by the diagnosing agent (#287).
- 2026-12-18: fixed by #1088 (the check's title rule tries the proof-only names, for a release an ID search found), awaiting proof.
- 2026-12-18: proved fixed by the Drill-down 2026-12-18T121810Z-drill-down: Crayon Shinchan the Movie: Action Kamen VS Leotard Devil played with no failure (evidence/01-crayon-shinchan-the-movie-action-kamen-vs-leotard-devil). (Drill-down, #272)
