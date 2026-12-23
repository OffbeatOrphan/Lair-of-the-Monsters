---
id: check-passed-numbered-pack
title: The Play-time check passes a pack whose videos are named by a bare number, none of them the asked episode's
kind: check miss
step: play_check
whose: KaijuFlow
status: fix in progress
match:
  - rules: 3
    sign: check miss | import_wait not ok | AltMount returned no ready file for this Source
confirm:
  - clue: check-passed-numbered-pack-without-episode
    answer: yes
fix: "#1030 (fix ticket filed by Diagnosis)"
superseded: 0.9.0
seen:
  - check: 2026-12-17T155127Z-quick-check
    title: InuYasha S01E73
    play: evidence/05-inuyasha-s01e73
    date: 2026-12-17
    rules: 3
  - check: 2026-12-17T160008Z-drill-down
    title: InuYasha S01E73
    play: evidence/01-inuyasha-s01e73
    date: 2026-12-17
    rules: 3
---

## What the viewer saw

Nothing for this Source: the play lost about 2 s on the pack (tried twice), then went on to the next Source and video came (a check miss).

## Signs

The fingerprint: `check miss | import_wait not ok | AltMount returned no ready file for this Source`

- Clue check-passed-numbered-pack-without-episode, 2026-12-17T155127Z-quick-check: "the 27 videos are numbered 1 to 27"
- `logs/kaijuflow-test.log`, 2026-12-17T155127Z-quick-check: "Checking video: [Erai-raws] InuYasha - 001 [1080p NF WEB-DL AVC AAC][MultiSub][69675BCC].mkv"
- `logs/kaijuflow-test.log`, 2026-12-17T155127Z-quick-check: "36 files (27 video, 0 archive) [MKV]"
- Clue check-passed-numbered-pack-without-episode, 2026-12-17T155127Z-quick-check: "the pack does not hold it"
- Clue check-passed-archive-pack-read-in-part, 2026-12-17T155127Z-quick-check: "the pass rule does not refuse AltMount's list of 27 videos as a pack of other episodes"

## Cause

The InuYasha S01 pack holds 27 loose videos named [Erai-raws] InuYasha - 001 to 027, with no season or episode marker, and was asked for S01E73. whyReleaseLacksEpisode (src/health/altmountPassRule.ts) judges only names AltMount's matcher reads (SxxEyy, NxNN) and lets files with no marker pass, so the check sampled 001 and passed the pack, although the play knows the episode's number from the show's start (73).

## How it was proved

The confirming test is a recipe of Clues: check-passed-numbered-pack-without-episode answers yes. It passed on 2026-12-17T155127Z-quick-check (check), 2026-12-17T160008Z-drill-down (repeat). Proved: it was repeated at will (2026-12-17T160008Z-drill-down).
Written up from Case log `check-miss-import-wait-f98e6990` (the notes repo, `diagnosis/cases/check-miss-import-wait-f98e6990/`), cause 3.
Its Case log holds 3 other causes under the same fingerprint, each told apart by its own recipe: AltMount v0.4.0 cannot pick an episode out of a pack whose files are named S0407 (season and episode with no E) (occurrences 1, 2, Casebook entry `altmount-ssee-episode-names`); KaijuFlow's Play-time check passes a pack in which AltMount's matcher finds no file for the asked episode (one multi-episode file, or videos that name no episode) (occurrences 3, 4, 5, Casebook entry `check-passed-pack-lacking-episode`); The Play-time check passes an archived pack of other episodes when the one header it reads names only some of its files (occurrence 6).

## Ruled out

- For occurrences 6 and 7, the .kj- tag Codename: Kaiju now puts on the NZB's name (#989) broke AltMount's episode pick: the files were there and the new name made AltMount miss them.: refuted (The asked episode is in neither list AltMount gave (InuYasha 1 to 27 for 73, Slam Dunk S01E01 to S01E26 for E43), so no name of the NZB could have made it match. The tag only hid AltMount's line from our Clues.; Case log `check-miss-import-wait-f98e6990`, hypothesis 8).
- looked like check-passed-pack-lacking-episode (`check miss | import_wait not ok | AltMount returned no ready file for this Source`); its confirming test: ruled out: check-passed-episode-not-in-pack answered no (wanted yes) (Case log `check-miss-import-wait-f98e6990`).
- looked like altmount-ssee-episode-names (`* | import_wait not ok | AltMount returned no ready file for this Source`); its confirming test: ruled out: altmount-episode-name-unread answered no (wanted yes) (Case log `check-miss-import-wait-f98e6990`).
- looked like yearless-pack-of-another-show (`* | import_wait not ok | AltMount returned no ready file for this Source`); its confirming test: ruled out: pack-lacks-episode answered no (wanted yes) (Case log `check-miss-import-wait-f98e6990`).
- looked like check-passed-pack-lacking-episode (`check miss | import_wait not ok | AltMount returned no ready file for this Source`); its confirming test: ruled out: check-passed-episode-not-in-pack answered no (wanted yes) (Case log `check-miss-import-wait-f98e6990`).
- looked like altmount-ssee-episode-names (`* | import_wait not ok | AltMount returned no ready file for this Source`); its confirming test: ruled out: altmount-episode-name-unread answered no (wanted yes) (Case log `check-miss-import-wait-f98e6990`).

## Fix

None yet.

## History

- 2026-12-17: written up from Case log `check-miss-import-wait-f98e6990` (proved) by the diagnosing agent (#287).
- 2026-12-17: fix ticket #1030 filed by Diagnosis, proved in 2026-12-17T155127Z-quick-check, InuYasha S01E73 (evidence/05-inuyasha-s01e73). (Diagnosis, #288)
- 2026-12-23: superseded by 0.9.0 (#1314): the cause was in the check made for AltMount and in what AltMount refused; the Yamata Reactor's check is its own prepare. A lead only for plays AltMount made.
