---
id: altmount-ssee-episode-names
title: AltMount v0.4.0 cannot pick an episode out of a pack whose files are named S0407 (season and episode with no E)
kind: check miss
step: import_wait
whose: AltMount
status: proved fixed
match:
  - rules: 2
    sign: "* | import_wait not ok | AltMount returned no ready file for this Source"
confirm:
  - clue: altmount-episode-name-unread
    answer: yes
fix: "workaround: none needed for the viewer, the play falls back to the next Source (a check miss); KaijuFlow could put a season pack whose NZB names its episode SNNEE with no E below the others while the Backend is AltMount v0.4.0, and the matcher can be reported to AltMount (kipsilabs/altmount) on the owner's go"
superseded: 0.9.0
seen:
  - check: 2026-12-01T004045Z-quick-check
    title: The Wire S04E07
    play: evidence/04-the-wire-s04e07
    date: 2026-12-01
    rules: 2
  - check: 2026-12-01T021148Z-drill-down
    title: The Wire S04E07
    play: evidence/01-the-wire-s04e07
    date: 2026-12-01
    rules: 2
---

## What the viewer saw

Nothing for this Source: the check's Play-time check passed the CtrlHD season 4 pack, AltMount imported it, then said no file matched S4E7; the play fell back to XILEF's pack and played (a check miss).

## Signs

The sign: `* | import_wait not ok | AltMount returned no ready file for this Source`, any kind: whether another Source then played (check miss, fallback) or not (fail) says nothing of the cause, so this recipe and its sibling's (altmount-ssee-episode-names, yearless-pack-of-another-show) decide

- Clue altmount-episode-name-unread, 2026-12-01T004045Z-quick-check: "The.Wire.S0407.1080p.BluRay.DD5.1.x264-CtrlHD.mkv names S04E07 as S0407, with no E"
- `logs/altmount-kf-test.log`, 2026-12-01T004045Z-quick-check: "No media file in Stremio release matched the requested episode" nzb_name=The.Wire.S04.1080p.BluRay.DD5.1.x264-CtrlHD queue_id=3 season=4 episode=7"
- `logs/altmount-kf-test.log`, 2026-12-01T004045Z-quick-check: "season=4 episode=7 available_files="[The.Wire.S0401.1080p.BluRay.DD5.1.x264-CtrlHD.mkv"
- `logs/altmount-kf-test.log`, 2026-12-01T004045Z-quick-check: "The.Wire.S0406.1080p.BluRay.DD5.1.x264-CtrlHD.mkv The.Wire.S0407.1080p.BluRay.DD5.1.x264-CtrlHD.mkv"

## Cause

AltMount v0.4.0's Stremio episode matcher (internal/api/nzb_stremio_handlers.go, stremioEpisodeSelector.matches) reads SxxEyy or NxNN, else a season token plus an E/EP token; the CtrlHD pack names its files The.Wire.S0407..., which its fallback reads as season 40 with no episode, so the imported S0407 file is never matched.

## How it was proved

The confirming test is a recipe of Clues: altmount-episode-name-unread answers yes. It passed on 2026-12-01T004045Z-quick-check (check), 2026-12-01T021148Z-drill-down (repeat). Proved: it was repeated at will (2026-12-01T021148Z-drill-down).
Written up from Case log `check-miss-import-wait-f98e6990` (the notes repo, `diagnosis/cases/check-miss-import-wait-f98e6990/`).

## Ruled out

- Missing articles on Usenet (articles-missing answered yes) made the episode's file unreachable, so AltMount had no file for S4E7.: refuted (S0407 was imported and listed by AltMount; the fast-fail skips and the missing articles are in S0402, S0405, S0408 and S0409.; Case log `check-miss-import-wait-f98e6990`, hypothesis 2).
- AltMount's 30 s Stremio wait ran out before the import finished, so KaijuFlow got no ready file.: refuted (Queued at 00:41:36, processed at 00:41:51.585 (15 s, inside the 30 s), and AltMount answered with its no-match warning, not a timeout; import_wait took 15551 ms.; Case log `check-miss-import-wait-f98e6990`, hypothesis 3).
- 2026-12-01, 2026-12-01T004045Z-quick-check, Soul Mate S01E71 (evidence/05-soul-mate-s01e71): matched `* | import_wait not ok | AltMount returned no ready file for this Source` (rules 2), but its confirming test said no: altmount-episode-name-unread answered no (wanted yes). (Diagnosis, #283)
- 2026-12-02, 2026-12-02T135955Z-full-check, Star Wars: Clone Wars S01E04 (evidence/04-star-wars-clone-wars-s01e04): matched `* | import_wait not ok | AltMount returned no ready file for this Source` (rules 2), but its confirming test said no: altmount-episode-name-unread answered no (wanted yes). (Diagnosis, #283)
- 2026-12-02, 2026-12-02T135955Z-full-check, Rent-a-Girlfriend S01E41 (evidence/08-rent-a-girlfriend-s01e41): matched `* | import_wait not ok | AltMount returned no ready file for this Source` (rules 2), but its confirming test said no: altmount-episode-name-unread answered no (wanted yes). (Diagnosis, #283)
- 2026-12-02, 2026-12-02T161012Z-drill-down, Rent-a-Girlfriend S01E41 (evidence/01-rent-a-girlfriend-s01e41): matched `* | import_wait not ok | AltMount returned no ready file for this Source` (rules 2), but its confirming test said no: altmount-episode-name-unread answered no (wanted yes). (Diagnosis, #283)
- 2026-12-17, 2026-12-17T155127Z-quick-check, InuYasha S01E73 (evidence/05-inuyasha-s01e73): matched `* | import_wait not ok | AltMount returned no ready file for this Source` (rules 2), but its confirming test said no: altmount-episode-name-unread answered no (wanted yes). (Diagnosis, #283)

## Fix

AltMount's: a workaround, no ticket. The viewer is not left without video: the Walk falls back to the next Source (here XILEF's pack, which names its files S04E07). A KaijuFlow workaround, if the owner wants one: when the Backend is AltMount v0.4.0, put a season pack whose NZB names the episode's file SNNEE (no E) below the other Sources. The cause itself is AltMount's matcher (`stremioEpisodeSelector.matches`, v0.4.0), to be reported upstream on the owner's go.

## History

- 2026-12-01: written up from Case log `check-miss-import-wait-f98e6990` (proved) by the diagnosing agent (#287).
- 2026-12-01: proved fixed by the Drill-down 2026-12-01T040845Z-drill-down: The Wire S04E07 played with no failure (evidence/01-the-wire-s04e07). (Drill-down, #272)
- 2026-12-23: superseded by 0.9.0 (#1314): the cause was in AltMount v0.4.0, which 0.9.0 took out; the Yamata Reactor reads `S0407` and `S01071`. A lead only for plays AltMount made.
