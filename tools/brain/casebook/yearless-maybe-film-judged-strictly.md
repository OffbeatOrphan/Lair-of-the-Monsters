---
id: yearless-maybe-film-judged-strictly
title: "The right film played, but the check's strict title rule failed a yearless anime film that KaijuFlow kept as maybe; the judge has passed such a play since #359."
kind: wrong title
step: played
whose: test-only
status: proved fixed
match:
  - rules: 2
    sign: "wrong title | first_byte ok | the wrong title played: <release> (the name \"<title>\" is not in it)"
confirm:
  - clue: played-maybe-is-the-film
    answer: yes
fix: "#359 (PR, commit 606be81): the quick check's judge passes a maybe film by the yearless film rule (clues.release_of)"
seen:
  - check: 2026-12-01T042845Z-drill-down
    title: "Battle Through the Heavens: The Battle of Two Emperors"
    play: evidence/01-battle-through-the-heavens-the-battle-of-two-emperors
    date: 2026-12-01
    rules: 2
---

## What the viewer saw

The film played, from [Shridhuu] Battle Through the Heavens Movie - Battle of the Two Emperors, and the check called it the wrong title.

## Signs

The fingerprint: `wrong title | first_byte ok | the wrong title played: <release> (the name "<title>" is not in it)`

- Clue played-maybe-is-the-film, 2026-12-01T042845Z-drill-down: "the yearless film rule says it is "Battle Through the Heavens: The Battle of Two Emperors""
- `steps.jsonl`, 2026-12-01T042845Z-drill-down: ""step": "played", "source": "DrunkenSlug""
- `evidence.json`, 2026-12-01T042845Z-drill-down: "(the name \"Battle Through the Heavens: The Battle of Two Emperors\" is not in it)"
- `steps.jsonl`, 2026-12-01T042845Z-drill-down: ""video": "[Shridhuu] Battle Through the Heavens Movie - Battle of the Two Emperors [2160p HEVC + DDP2.0, AAC2.0, AAC2.0 HiFi].mkv""
- `logs/standin.log`, 2026-12-01T042845Z-drill-down: "Battle Through the Heavens Movie Duel of the Two Dou Emperors 2026"

## Cause

Anime groups name a film without its year and in their own words ('Movie - Battle of the Two Emperors'). Search Flow kept the release as maybe by its yearless film rule. The check's strict rule wants the label's name followed by a year, so it called the drawn film the wrong title. Since #359 (606be81) the judge passes a maybe film by the same rule (clues.release_of). This Drill-down ran on 1c4f675, before that fix.

## How it was proved

The confirming test is a recipe of Clues: played-maybe-is-the-film answers yes. It passed on 2026-12-01T042845Z-drill-down (check). Probable, not proved: it was not repeated at will (no Drill-down or replay has played it again).
Written up from Case log `wrong-title-first-byte-6f7606e1` (the notes repo, `diagnosis/cases/wrong-title-first-byte-6f7606e1/`), cause 1.
Its Case log holds 1 other cause under the same fingerprint, each told apart by its own recipe: The right episode played, but the check's title rule does not try the short name KaijuFlow searched the show by (TVDB's 'Jimmy Fallon'), so it failed the release (occurrence 2).

## Ruled out

- (KaijuFlow's) Search Flow's yearless-maybe path let in a different title: with no IMDb-id hit, it kept Shridhuu's releases on the bare show name 'Battle Through the Heavens', which also finds the series and its other films (the Fights Break Sphere films, the NF episodes), and KaijuFlow played one of those, not the drawn film.: refuted (Research 1: the drawn film is the only 'Battle Through the Heavens' feature film, its original name 斗破苍穹剧场版：双帝之战 reads 'Battle Through the Heavens Movie: Battle of the Two Emperors', and the played release, posted 2026-11-26, four days after the drawn date, words it so; the other films are named 'Fights Break Sphere', and the series' releases carry episode numbers (NF-187). Confound: IMDb could not be read, so the TMDB entry is tied to tt51165610 by label and date only.; Case log `wrong-title-first-byte-6f7606e1`, hypothesis 2).

## Fix

The cure is in the check, and it is in: #359 (606be81, 2026-11-30) made `quickcheck.judge` pass a film KaijuFlow kept as maybe when the yearless film rule (`clues.release_of`, Search Flow's `yearlessFilmMatch`) says it is the drawn film. This Drill-down ran on 1c4f675, before that commit. `fixtures/2026-12-01-judge/042845Z-battle-through-the-heavens` (`DrillDownJudgeTest`) is this visit, judged a pass by today's judge. A test-only cause files no fix ticket. A Drill-down of the title now passes, which would mark it proved fixed.

## History

- 2026-12-03: written up from Case log `wrong-title-first-byte-6f7606e1` (probable) by the diagnosing agent (#287).
- 2026-12-03: proved fixed by the Drill-down 2026-12-03T195417Z-drill-down: Battle Through the Heavens: The Battle of Two Emperors played with no failure (evidence/01-battle-through-the-heavens-the-battle-of-two-emperors). (Drill-down, #272)
