---
id: yearless-pack-of-another-show
title: KaijuFlow's name search keeps a yearless season pack of a same-named other show, which does not hold the episode
kind: fail
step: search
whose: KaijuFlow
status: proved fixed
match:
  - rules: 2
    sign: "* | import_wait not ok | AltMount returned no ready file for this Source"
confirm:
  - clue: pack-lacks-episode
    answer: yes
  - clue: check-passed-archive-pack-read-in-part
    answer: no
fix: "#346 (fix ticket filed by Diagnosis)"
accepts: nothing to play
seen:
  - check: 2026-12-01T004045Z-quick-check
    title: Soul Mate S01E71
    play: evidence/05-soul-mate-s01e71
    date: 2026-12-01
    rules: 2
  - check: 2026-12-01T021104Z-drill-down
    title: Soul Mate S01E71
    play: evidence/01-soul-mate-s01e71
    date: 2026-12-01
    rules: 2
---

## What the viewer saw

The failure video: KaijuFlow offered the BLOOM Soul Mate S01 pack (twice) for the 2005 telenovela's S01E71; AltMount imported it and found no episode 71, and nothing else was on the list.

## Signs

The sign: `* | import_wait not ok | AltMount returned no ready file for this Source`, any kind: whether another Source then played (check miss, fallback) or not (fail) says nothing of the cause, so this recipe and its sibling's (altmount-ssee-episode-names, yearless-pack-of-another-show) decide

- Clue pack-lacks-episode, 2026-12-01T004045Z-quick-check: "none of AltMount's 8 files names S01E71; they name S01E01 to S01E08"
- `steps.jsonl`, 2026-12-01T004045Z-quick-check: ""why": "the name and season fit (a season pack)""
- `logs/kaijuflow-test.log`, 2026-12-01T004045Z-quick-check: "Title: "Soul Mate" (2005) [Brazil] — 227 eps in season"
- `logs/altmount-kf-test.log`, 2026-12-01T004045Z-quick-check: "Soul.Mate.S01E07.Because.of.Love.720p.NF.WEB-DL.DDP5.1.H.264-BLOOM.mkv"
- `logs/altmount-kf-test.log`, 2026-12-01T004045Z-quick-check: "Successfully processed 7zip archive files" files_processed=8"
- `steps.jsonl`, 2026-12-01T004045Z-quick-check: "Soul.Mate.2026.S01E07.2160p.WEB.h265-EDITH"

## Cause

No indexer had the 2005 title by id, so the name search ran; it dropped the 2026 Netflix Soul Mate's year-tagged episodes but kept two yearless S01 packs as sure because 'the name and season fit', and the remake filter only moves yearless packs to the end. The pack is the 2026 show's 8 episodes, so episode 71 of a 227-episode season is not in it.

## How it was proved

The confirming test is a recipe of Clues: pack-lacks-episode answers yes. It passed on 2026-12-01T004045Z-quick-check (check), 2026-12-01T021104Z-drill-down (repeat). Proved: it was repeated at will (2026-12-01T021104Z-drill-down).
Written up from Case log `fail-import-wait-fb131b04` (the notes repo, `diagnosis/cases/fail-import-wait-fb131b04/`).

## Ruled out

- The pack holds episode 71 under a name AltMount v0.4.0's matcher cannot read (as in the Wire's S0407 case, check-miss-import-wait-f98e6990), so AltMount's matcher is at fault.: refuted (Every one of the 8 files carries a plain S01Eyy marker for episodes 1 to 8 (S01E01 The Gravity of Fate ... S01E08 Soul Mate), which AltMount's matcher reads; none is episode 71.; Case log `fail-import-wait-fb131b04`, hypothesis 2).
- The 7z import failed part way (missing or bad articles), leaving the file for episode 71 out.: refuted (The archive analysis listed 8 files with no error, all 8 got metadata; articles-missing and segment-crc-bad answered no.; Case log `fail-import-wait-fb131b04`, hypothesis 3).
- 2026-12-01, 2026-12-01T004045Z-quick-check, The Wire S04E07 (evidence/04-the-wire-s04e07): matched `* | import_wait not ok | AltMount returned no ready file for this Source` (rules 2), but its confirming test said no: pack-lacks-episode answered no (wanted yes). (Diagnosis, #283)
- 2026-12-02, 2026-12-02T135955Z-full-check, Star Wars: Clone Wars S01E04 (evidence/04-star-wars-clone-wars-s01e04): matched `* | import_wait not ok | AltMount returned no ready file for this Source` (rules 2), but its confirming test said no: pack-lacks-episode answered no (wanted yes). (Diagnosis, #283)

## Fix

None yet.

## History

- 2026-12-01: written up from Case log `fail-import-wait-fb131b04` (proved) by the diagnosing agent (#287).
- 2026-12-01: fix ticket #346 filed by Diagnosis, proved in 2026-12-01T004045Z-quick-check, Soul Mate S01E71 (evidence/05-soul-mate-s01e71). (Diagnosis, #288)
- 2026-12-01: accepts nothing to play: #346's acceptance counts a Drill-down that ends with nothing to play, every Source blocked by its check and no failed AltMount import, as a pass (no indexer holds the 2005 telenovela; owner, 2026-11-30). (#362)
- 2026-12-01: proved fixed by the Drill-down 2026-12-01T045653Z-drill-down: Soul Mate S01E71 had nothing to play (every Source KaijuFlow looked at failed its check (2 of 2)), accepted by yearless-pack-of-another-show's acceptance (evidence/01-soul-mate-s01e71). (Drill-down, #272)
- 2026-12-17: the recipe asks check-passed-archive-pack-read-in-part = no too: a pack of the right show whose archive the check read in part (Slam Dunk S01E43, Case log `check-miss-import-wait-f98e6990`) also lacks the episode, and is another cause. (Diagnosing agent, #287)
