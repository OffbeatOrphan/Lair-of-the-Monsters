---
id: check-passed-pack-lacking-episode
title: KaijuFlow's Play-time check passes a pack in which AltMount's matcher finds no file for the asked episode (one multi-episode file, or videos that name no episode)
kind: check miss
step: play_check
whose: KaijuFlow
status: proved fixed
match:
  - rules: 2
    sign: check miss | import_wait not ok | AltMount returned no ready file for this Source
confirm:
  - clue: check-passed-episode-not-in-pack
    answer: yes
fix: "#461 (the fix ticket; #549, which `diagnosis.py fix` filed too, closed as its duplicate)"
superseded: 0.9.0
seen:
  - check: 2026-12-02T135955Z-full-check
    title: "Star Wars: Clone Wars S01E04"
    play: evidence/04-star-wars-clone-wars-s01e04
    date: 2026-12-02
    rules: 2
  - check: 2026-12-02T135955Z-full-check
    title: Rent-a-Girlfriend S01E41
    play: evidence/08-rent-a-girlfriend-s01e41
    date: 2026-12-02
    rules: 2
  - check: 2026-12-02T161012Z-drill-down
    title: Rent-a-Girlfriend S01E41
    play: evidence/01-rent-a-girlfriend-s01e41
    date: 2026-12-02
    rules: 2
---

## What the viewer saw

Nothing for this Source: the Play-time check passed a season pack, AltMount imported it, then said no file matched the episode; the play fell back to the next Source and played (a check miss).

## Signs

The fingerprint: `check miss | import_wait not ok | AltMount returned no ready file for this Source`

- Clue check-passed-episode-not-in-pack, 2026-12-02T135955Z-full-check: "none of the 1 video AltMount listed is read by its matcher as S01E04"
- Clue check-passed-episode-not-in-pack, 2026-12-02T135955Z-full-check: "none of the 2 videos AltMount listed is read by its matcher as S01E41"
- Clue check-passed-episode-not-in-pack, 2026-12-02T161012Z-drill-down: "none of the 2 videos AltMount listed is read by its matcher as S01E41"
- `logs/kaijuflow-test.log`, 2026-12-02T135955Z-full-check: "files: Extras, Extras/[TrashEnthusiast] Rent-a-Girlfriend - NCED (BD Remux 1080p FLAC) [7FAEAD98].mkv"
- `logs/kaijuflow-test.log`, 2026-12-02T135955Z-full-check: "Star.Wars.Clone.Wars.S01E01-E10.Chapter.I.-Chapter.X.1080p.WEBRip.10bit.EAC3.2.0.x265-iVy.mkv"
- Clue check-passed-episode-not-in-pack, 2026-12-01T004045Z-quick-check: "names S04E07 with no E: the SSEE cause"

## Cause

whyPackLacksEpisode (src/health/altmountPassRule.ts, #346) lets two cases through although the check read the video file names: a single video file whose name covers a range (Star.Wars.Clone.Wars.S01E01-E10..., which KaijuFlow's own port altMountReadsEpisode reads as episodes 1 and 10, never 4), and videos that name no episode at all (Rent-a-Girlfriend's 'S01' 7z holding only the NCED and NCOP extras).

## How it was proved

The confirming test is a recipe of Clues: check-passed-episode-not-in-pack answers yes. It passed on 2026-12-02T135955Z-full-check (check), 2026-12-02T135955Z-full-check (check), 2026-12-02T161012Z-drill-down (repeat). Proved: it was repeated at will (2026-12-02T161012Z-drill-down).
Written up from Case log `check-miss-import-wait-f98e6990` (the notes repo, `diagnosis/cases/check-miss-import-wait-f98e6990/`), cause 2.
Its Case log holds 1 other cause under the same fingerprint, each told apart by its own recipe: AltMount v0.4.0 cannot pick an episode out of a pack whose files are named S0407 (season and episode with no E) (occurrences 1, 2, Casebook entry `altmount-ssee-episode-names`).

## Ruled out

- For occurrences 3 and 4, the indexer's or the poster's: the releases are mislabelled, a 'S01' pack that is one compilation file and a 'S01' pack that is only extras. Nothing KaijuFlow read could tell, so a check miss and a Regeneration (both ended in video) are the best that can be done.: refuted (The Play-time check did read the names that show the episode is not there: the single S01E01-E10 file for Star Wars, and only the Extras for Rent-a-Girlfriend. KaijuFlow's own port of AltMount's matcher says no file is the asked episode (research 2). The mislabel was visible to KaijuFlow.; Case log `check-miss-import-wait-f98e6990`, hypothesis 5).
- looked like altmount-ssee-episode-names (`* | import_wait not ok | AltMount returned no ready file for this Source`); its confirming test: ruled out: altmount-episode-name-unread answered no (wanted yes) (Case log `check-miss-import-wait-f98e6990`).
- looked like yearless-pack-of-another-show (`* | import_wait not ok | AltMount returned no ready file for this Source`); its confirming test: ruled out: pack-lacks-episode answered no (wanted yes) (Case log `check-miss-import-wait-f98e6990`).
- looked like altmount-ssee-episode-names (`* | import_wait not ok | AltMount returned no ready file for this Source`); its confirming test: ruled out: altmount-episode-name-unread answered no (wanted yes) (Case log `check-miss-import-wait-f98e6990`).
- looked like altmount-ssee-episode-names (`* | import_wait not ok | AltMount returned no ready file for this Source`); its confirming test: ruled out: altmount-episode-name-unread answered no (wanted yes) (Case log `check-miss-import-wait-f98e6990`).
- 2026-12-17, 2026-12-17T155127Z-quick-check, InuYasha S01E73 (evidence/05-inuyasha-s01e73): matched `check miss | import_wait not ok | AltMount returned no ready file for this Source` (rules 2), but its confirming test said no: check-passed-episode-not-in-pack answered no (wanted yes). (Diagnosis, #283)

## Fix

None yet.

## History

- 2026-12-03: written up from Case log `check-miss-import-wait-f98e6990` (proved) by the diagnosing agent (#287).
- 2026-12-03: its fix is #461, an open ticket for the same cause (owner); #549, filed by Diagnosis the same day, closed as its duplicate.
- 2026-12-03: proved fixed by the Drill-down 2026-12-03T140206Z-drill-down: Star Wars: Clone Wars S01E04 played with no failure (evidence/01-star-wars-clone-wars-s01e04). (Drill-down, #272)
- 2026-12-23: superseded by 0.9.0 (#1314): the cause was in the check made for AltMount and in what AltMount refused; the Yamata Reactor's check is its own prepare. A lead only for plays AltMount made.
