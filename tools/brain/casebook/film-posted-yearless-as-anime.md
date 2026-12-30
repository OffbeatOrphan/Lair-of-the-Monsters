---
id: film-posted-yearless-as-anime
title: KaijuFlow's movie search misses a film posted with no year, no IMDb id and in TV > Anime (5070)
kind: nothing to play
step: search
whose: KaijuFlow
status: proved fixed
match:
  - rules: 3
    sign: "nothing to play | * | the list held no Source: <app>'s search kept <n> Source* and its filters kept none*"
confirm:
  - clue: search-missed-yearless-release
    answer: yes
fix: "#345 (fix ticket filed by Diagnosis)"
seen:
  - check: 2026-12-01T004045Z-quick-check
    title: "Battle Through the Heavens: The Battle of Two Emperors"
    play: evidence/02-battle-through-the-heavens-the-battle-of-two-emperors
    date: 2026-12-01
    rules: 2
  - check: 2026-12-01T021320Z-drill-down
    title: "Battle Through the Heavens: The Battle of Two Emperors"
    play: evidence/01-battle-through-the-heavens-the-battle-of-two-emperors
    date: 2026-12-01
    rules: 2
---

## What the viewer saw

Nothing to play: the list held no Source for Battle Through the Heavens: The Battle of Two Emperors (2026, Chinese animation).

## Signs

The sign: `nothing to play | * | the list held no Source: <app>'s search kept <n> Source* and its filters kept none*`: any step part (a play with no step lines has `none`), one Source or several, and an indexer that did not answer, the app named either way (`<app>`, rules 3: `KaijuFlow's` before #718's rename, `Codename: Kaiju's` since)

- Clue search-missed-yearless-release, 2026-12-01T004045Z-quick-check: "drunkenslug: 100 hits of 742, 15 of them a release of the film"
- Clue search-missed-yearless-release, 2026-12-01T004045Z-quick-check: "missed these 5: the year 2026, not in the name; category 2000, not 5070"
- Clue search-missed-yearless-release, 2026-12-01T004045Z-quick-check: "missed these 5: no IMDb id on the hit"
- `logs/standin.log`, 2026-12-01T004045Z-quick-check: "RECORD drunkenslug api cat=2000&extended=1&q=Battle Through the Heavens The Battle of Two Emperors 2026&t=search -> 200 866 bytes"
- `logs/standin.log`, 2026-12-01T004045Z-quick-check: "cat=2000&extended=1&q=Battle Through the Heavens The Battle of Two Emperors 2026&t=search"
- `logs/standin.log`, 2026-12-01T004045Z-quick-check: "RECORD drunkenslug api extended=1&imdbid=51165610&t=movie -> 200 866 bytes"

## Cause

DrunkenSlug holds 15 releases of the film posted as '[Shridhuu] Battle Through the Heavens Movie - Battle of the Two Emperors [...]': no year in the name, no IMDb id, category TV > Anime (5070). KaijuFlow's three searches each excluded them: the id search (no IMDb id on the hits) and both name searches (the year 2026 not in the name, and category 2000 only).

## How it was proved

The confirming test is a recipe of Clues: search-missed-yearless-release answers yes. It passed on 2026-12-01T004045Z-quick-check (check), 2026-12-01T021320Z-drill-down (repeat). Proved: it was repeated at will (2026-12-01T021320Z-drill-down).
Written up from Case log `nothing-to-play-indexer-page-1ee0d82c` (the notes repo, `diagnosis/cases/nothing-to-play-indexer-page-1ee0d82c/`).

## Ruled out

- Neither indexer holds any release of the film yet (a Tencent-only web release eight days old), so there was nothing to find: the indexers' and Usenet's, not KaijuFlow's; the check picked a title with no Source.: refuted (A release of the film exists on DrunkenSlug (research 2), so 'nothing on the indexers yet' is wrong.; Case log `nothing-to-play-indexer-page-1ee0d82c`, hypothesis 1).
- The Casebook lead recording-missing-requests: the Stand-in missed the requests (no recorded answer), so KaijuFlow saw nothing although the indexers had Sources.: refuted (All six requests went to the real indexers in RECORD mode and came back 200 with the indexer's own empty answer (total=0), kept in answers/.; Case log `nothing-to-play-indexer-page-1ee0d82c`, hypothesis 3).
- The Casebook lead ghost-in-the-shell-no-sources: the search's year differs from the id's, so the name search asked the wrong year.: refuted (The id resolves to 2026 and KaijuFlow searched with 2026; and the id search (no year) was empty too.; Case log `nothing-to-play-indexer-page-1ee0d82c`, hypothesis 4).
- 2026-12-30, 2026-12-30T183032Z-quick-check, Haunted Carnival (evidence/02-haunted-carnival): matched `nothing to play | * | the list held no Source: <app>'s search kept <n> Source* and its filters kept none*` (rules 3), but its confirming test said no: search-missed-yearless-release answered no (wanted yes). (Diagnosis, #283)

## Fix

None yet.

## History

- 2026-12-01: written up from Case log `nothing-to-play-indexer-page-1ee0d82c` (proved) by the diagnosing agent (#287).
- 2026-12-01: fix ticket #345 filed by Diagnosis, proved in 2026-12-01T004045Z-quick-check, Battle Through the Heavens: The Battle of Two Emperors (evidence/02-battle-through-the-heavens-the-battle-of-two-emperors). (Diagnosis, #288)
- 2026-12-01: proved fixed by the Drill-down 2026-12-01T045631Z-drill-down: Battle Through the Heavens: The Battle of Two Emperors played with no failure (evidence/01-battle-through-the-heavens-the-battle-of-two-emperors). (Drill-down, #272)
- 2026-12-03: proved fixed by the Drill-down 2026-12-03T195417Z-drill-down: Battle Through the Heavens: The Battle of Two Emperors played with no failure (evidence/01-battle-through-the-heavens-the-battle-of-two-emperors). (Drill-down, #272)
- 2026-12-09: the sign names the app `<app>` (rules 3, which read `KaijuFlow` and `Codename: Kaiju` as one), so it fits the check's words before #718's rename (`KaijuFlow's search kept`) and since (`Codename: Kaiju's search kept`) (#830).
