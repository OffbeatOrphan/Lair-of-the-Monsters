---
id: only-source-nzb-lacks-volumes
title: The only Source the indexers held is a post whose NZB leaves out whole RAR volumes, and the Health check rightly blocks it, so there is nothing to play.
kind: nothing to play
step: play_check
whose: indexer
status: open
match:
  - rules: 3
    sign: nothing to play | gate_send not ok | every Source <app> looked at failed its check (<n> of <n>)
  - rules: 3
    sign: nothing to play | gate not ok | every Source <app> looked at failed its check (<n> of <n>)
confirm:
  - clue: blocked-sources-lack-rar-volumes
    answer: yes
fix: none yet
seen:
  - check: 2026-12-18T073013Z-drill-down
    title: The Cat in the Hat
    play: evidence/01-the-cat-in-the-hat
    date: 2026-12-18
    rules: 3
---

## What the viewer saw

Nothing to play for The Cat in the Hat (tt2321555, the 2026 film): every Source Codename: Kaiju looked at (1 of 1) failed its check, and the failure video played.

## Signs

The fingerprint: `nothing to play | gate_send not ok | every Source <app> looked at failed its check (<n> of <n>)` (since 0.9.6 the step line is `gate`, so `gate not ok`)

- Clue blocked-sources-lack-rar-volumes, 2026-12-18T073013Z-drill-down: "the NZB lists 23 of the 35 volumes rar to r33, and leaves out 12: r02, r03, r06, r09, r15, r17, r18, r20, r22, r23, r26, r29"
- `logs/kaijuflow-test.log`, 2026-12-18T073013Z-drill-down: "→ Blocked: The NZB leaves out whole volumes of its RAR set, the lowest The.Cat.in.The.Hat.DVDRiP.HeB.DubbeD-DDL-IL.ReUp.r02"
- `logs/standin.log`, 2026-12-18T073013Z-drill-down: "ninjacentral api extended=1&imdbid=2321555&t=movie -> 200 977 bytes"
- `logs/standin.log`, 2026-12-18T073013Z-drill-down: "drunkenslug api extended=1&imdbid=2321555&t=movie -> 200 1002 bytes"
- `evidence.json`, 2026-12-18T073013Z-drill-down: ""nzb": "nzbs/The.Cat.in.The.Hat.DVDRiP.HeB.DubbeD-DDL-IL.ReUp.nzb""
- Clue nzb-lacks-rar-volumes, 2026-12-18T073013Z-drill-down: "the failure names no Source, so there is no NZB to ask about"

## Cause

No indexer holds a release of the 2026 film: its IMDb ID search and its name-plus-year search came back empty at all four. The one Source the no-year search kept as maybe, DrunkenSlug's The.Cat.in.The.Hat.DVDRiP.HeB.DubbeD-DDL-IL.ReUp (posted 24 Jul 2025, so not this film), has an NZB that lists 31 of the post's 44 files and leaves out 12 of its RAR set's 35 volumes (r02, r03, r06, r09, r15, r17, r18, r20, r22, r23, r26, r29). Such a set can never import (AltMount skipped it for missing volumes in 2026-12-18T015108Z-quick-check, Casebook nzb-left-out-rar-volumes). On this batch the Health check (#1084, for #1048) blocks it from the NZB alone, before any read, so nothing reaches AltMount and the play says nothing to play. That is the right outcome. Left open: the no-year answers were read to their first 100 hits only.

## How it was proved

The confirming test is a recipe of Clues: blocked-sources-lack-rar-volumes answers yes. It passed on 2026-12-18T073013Z-drill-down (check). Probable, not proved: it was not repeated at will (no Drill-down or replay has played it again).
Written up from Case log `nothing-to-play-gate-send-9fc87a3a` (the notes repo, `diagnosis/cases/nothing-to-play-gate-send-9fc87a3a/`).

## Ruled out

- (Codename: Kaiju's, a new cause in #1084's new test) The Health check's missing-volume test misread a whole set: the volumes it calls missing are in the post under other names or other numbers, so a playable Source was refused.: refuted (The volumes are missing with their post numbers, not misnamed: each .rNN listed is post NN plus 2 (r01 is [03/44], r04 is [06/44]), and there is no [04/44] or [05/44] subject in the NZB at all, so r02 and r03 are not in it under any name. DrunkenSlug's own answer counts 31 files for the item, the 31 the NZB lists of the post's 44. #1084's test read the NZB right; the set cannot import, as AltMount showed on the same Source in 2026-12-18T015108Z-quick-check.; Case log `nothing-to-play-gate-send-9fc87a3a`, hypothesis 2).
- (Codename: Kaiju's, Search Flow) A release of the 2026 film is on the indexers, under a name Search Flow dropped (such as one of 'Dr Seuss The Cat in the Hat 2026', dropped as part of a longer name) or did not ask for, so only the broken namesake post was left to check.: refuted (Every indexer's IMDb ID search for tt2321555 came back with no item (count 0 on all four), and so did every 'The Cat in the Hat 2026' search; the four yearless answers hold 316 items, and none names 2026 or carries IMDb 2321555 (each body read by hand). The 'Dr Seuss' names dropped as longer names are all the 2003 film's. So no release of the drawn film was dropped by Search Flow. What is left open (the confound): the yearless answers were read to their first 100 hits only, so a yearless post of the 2026 film past them is not ruled out (search-missed-yearless-release: can't tell); a 2026 film's release nearly always carries its year, which the year search would have found.; Case log `nothing-to-play-gate-send-9fc87a3a`, hypothesis 3).
- (the test machine's; the Casebook's recording-missing-requests) The stand-in had no recording for some of the play's indexer requests, so an ID or year search came back empty and hid the right Source.: refuted (standin.log holds 13 RECORD lines (12 searches and the NZB grab), the 13 requests the report logged, and not one MISS: every ID and year search was answered live by its indexer and kept, and the empty ones were empty at the indexer.; Case log `nothing-to-play-gate-send-9fc87a3a`, hypothesis 4).

## Fix

None yet. A cause that is indexer's gets a workaround, no ticket.

## History

- 2026-12-18: written up from Case log `nothing-to-play-gate-send-9fc87a3a` (probable) by the diagnosing agent (#287).
