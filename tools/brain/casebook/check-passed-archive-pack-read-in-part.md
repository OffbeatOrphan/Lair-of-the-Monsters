---
id: check-passed-archive-pack-read-in-part
title: The Play-time check passes an archived pack of other episodes when the one header it reads names only some of its files
kind: check miss
step: play_check
whose: KaijuFlow
status: open
match:
  - rules: 3
    sign: check miss | import_wait not ok | AltMount returned no ready file for this Source
confirm:
  - clue: check-passed-archive-pack-read-in-part
    answer: yes
fix: none yet
superseded: 0.9.0
seen:
  - check: 2026-12-17T135857Z-full-check-no-head-start
    title: Slam Dunk S01E43
    play: evidence/11-slam-dunk-s01e43
    date: 2026-12-17
    rules: 3
---

## What the viewer saw

Nothing for this Source: AltMount imported the pack and found no episode 43, and the play went on to the next Source (a check miss).

## Signs

The fingerprint: `check miss | import_wait not ok | AltMount returned no ready file for this Source`

- Clue check-passed-archive-pack-read-in-part, 2026-12-17T135857Z-full-check-no-head-start: "the check's list held 1 file of the pack's 26 videos"
- `logs/kaijuflow-test.log`, 2026-12-17T135857Z-full-check-no-head-start: "146 files (0 video, 127 archive)"
- `logs/kaijuflow-test.log`, 2026-12-17T135857Z-full-check-no-head-start: "files: Slam Dunk S01 Bluray EAC3 2 0 1080p x265-iVy/Slam.Dunk.S01E15."

## Cause

The Slam Dunk S01 pack is a RAR set of 127 parts holding S01E01 to S01E26, asked for S01E43. The check reads one part's header, which names S01E15 alone, and judges an archive's names only when the list read is the whole release's (listsWholeRelease, src/health/archiveGrouper.ts), so the pack passed.

## How it was proved

The confirming test is a recipe of Clues: check-passed-archive-pack-read-in-part answers yes. It passed on 2026-12-17T135857Z-full-check-no-head-start (check). Probable, not proved: it was not repeated at will (no Drill-down or replay has played it again).
Written up from Case log `check-miss-import-wait-f98e6990` (the notes repo, `diagnosis/cases/check-miss-import-wait-f98e6990/`), cause 4.
Its Case log holds 3 other causes under the same fingerprint, each told apart by its own recipe: AltMount v0.4.0 cannot pick an episode out of a pack whose files are named S0407 (season and episode with no E) (occurrences 1, 2, Casebook entry `altmount-ssee-episode-names`); KaijuFlow's Play-time check passes a pack in which AltMount's matcher finds no file for the asked episode (one multi-episode file, or videos that name no episode) (occurrences 3, 4, 5, Casebook entry `check-passed-pack-lacking-episode`); The Play-time check passes a pack whose videos are named by a bare number, none of them the asked episode's (occurrences 7, 8, Casebook entry `check-passed-numbered-pack`).

## Ruled out

- For occurrences 6 and 7, the .kj- tag Codename: Kaiju now puts on the NZB's name (#989) broke AltMount's episode pick: the files were there and the new name made AltMount miss them.: refuted (The asked episode is in neither list AltMount gave (InuYasha 1 to 27 for 73, Slam Dunk S01E01 to S01E26 for E43), so no name of the NZB could have made it match. The tag only hid AltMount's line from our Clues.; Case log `check-miss-import-wait-f98e6990`, hypothesis 8).
- looked like check-passed-pack-lacking-episode (`check miss | import_wait not ok | AltMount returned no ready file for this Source`); its confirming test: ruled out: check-passed-episode-not-in-pack answered no (wanted yes) (Case log `check-miss-import-wait-f98e6990`).
- looked like altmount-ssee-episode-names (`* | import_wait not ok | AltMount returned no ready file for this Source`); its confirming test: ruled out: altmount-episode-name-unread answered no (wanted yes) (Case log `check-miss-import-wait-f98e6990`).
- looked like yearless-pack-of-another-show (`* | import_wait not ok | AltMount returned no ready file for this Source`); its confirming test: ruled out: pack-lacks-episode answered no (wanted yes) (Case log `check-miss-import-wait-f98e6990`).
- 2026-12-17, 2026-12-17T155127Z-quick-check, InuYasha S01E73 (evidence/05-inuyasha-s01e73): matched `check miss | import_wait not ok | AltMount returned no ready file for this Source` (rules 3), but its confirming test said no: check-passed-archive-pack-read-in-part answered no (wanted yes). (Diagnosis, #283)

## Fix

None yet.

## History

- 2026-12-17: written up from Case log `check-miss-import-wait-f98e6990` (probable) by the diagnosing agent (#287).
- 2026-12-23: superseded by 0.9.0 (#1314): the cause was in the check made for AltMount and in what AltMount refused; the Yamata Reactor's check is its own prepare. A lead only for plays AltMount made.
