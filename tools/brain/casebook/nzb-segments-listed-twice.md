---
id: nzb-segments-listed-twice
title: The indexer's NZB lists two postings of the same RAR volumes under one file (each segment number twice), so AltMount sums both postings as the set's size and its 80% coverage guard refuses the intact set as truncated.
kind: check miss
step: import_wait
whose: indexer
status: open
match:
  - rules: 3
    sign: "* | import_wait not ok | *\"message\":\"RAR archive \\\"*"
confirm:
  - clue: nzb-segments-listed-twice
    answer: yes
  - clue: altmount-refused-import
    answer: yes
fix: none yet
superseded: 0.9.0
seen:
  - check: 2026-12-20T173255Z-quick-check
    title: "X-Men: Days of Future Past"
    play: evidence/01-x-men-days-of-future-past
    date: 2026-12-20
    rules: 3
  - check: 2026-12-20T194032Z-drill-down
    title: "X-Men: Days of Future Past"
    play: evidence/01-x-men-days-of-future-past
    date: 2026-12-20
    rules: 3
---

## What the viewer saw

A check miss: X-Men: Days of Future Past played from the next Source (DepraveD) after altHUB's FraMeSToR release passed the Health check (verified_stored) and AltMount refused the import as truncated (followed 50,842,231,357 of 90,342,049,687 volume bytes across 255 of 255 volumes).

## Signs

The fingerprint: `check miss | import_wait not ok | AltMount could not process the Source: {"error":{"code":"INTERNAL_SERVER_ERROR","details":"","message":"RAR archive \"<release>`

- Clue nzb-segments-listed-twice, 2026-12-20T173255Z-quick-check: "198 of the NZB's 255 files (par2 left out) list a segment number more than once, each time under another message-id: two postings under one file"
- Clue altmount-refused-import, 2026-12-20T173255Z-quick-check: "followed 50842231357 of 90342049687 volume bytes across 255 of 255 volumes"
- `logs/altmount-kf-test.log`, 2026-12-20T173255Z-quick-check: "followed_bytes=50842231357 input_bytes=90342049687 volumes_referenced=255 volumes_supplied=255 coverage_percent=56"
- `answers/althub/89be9ef951683c78e6d2b527998c2db926746ee7986a93ac4ba65f4b3bf83502.body`, 2026-12-20T173255Z-quick-check: `<segment bytes="790842" number="1">` (its message-id left out here; the capture's scrubbed NZB has the two postings as `f2-1@fixture` and `f2-1.2@fixture`)
- `logs/altmount-kf-test.log`, 2026-12-20T173255Z-quick-check: "coverage_percent=56"
- `answers/althub/89be9ef951683c78e6d2b527998c2db926746ee7986a93ac4ba65f4b3bf83502.body`, 2026-12-20T173255Z-quick-check: `<segment bytes="793570" number="2">` (its message-id left out here; `f2-2.2@fixture` in the scrubbed capture)
- `answers/ninjacentral/db0ca10bd35822a21612b16631fca2c182f5466f0a395c38ed91ae7fc3c14a7a.body`, 2026-12-20T173255Z-quick-check: `<segment bytes="793490" number="2">` (its message-id left out here; single posting in NinjaCentral's NZB)
- Clue altmount-refused-import, 2026-12-20T173255Z-quick-check: "is truncated: followed 50842231357 of 90342049687 volume bytes across 255 of 255 volumes"

## Cause

altHUB's NZB lists two postings of 198 of its 255 RAR volumes (and its .par2) under a single <file> element each, so every segment number appears twice under two message-ids from two posting runs. Its RAR volumes sum to 93,227,486,247 bytes listed, versus 52,517,292,772 bytes counting each segment number once (within 0.02% of NinjaCentral's NZB of the first posting alone at 52,511,126,840 bytes). AltMount v0.4.0's NZB parser raises each file's size to the sum of all listed segment bytes without deduplicating repeated segment numbers, sizing the RAR set at 90,342,049,687 bytes. AltMount's RAR processor followed all 255 of 255 volumes (50,842,231,357 bytes, 3% under the single-posting size for yEnc and RAR overhead), but checkVolumeCoverage compared that against the doubled input size (56% coverage, under its 80% floor) and refused the complete set as truncated.

## How it was proved

The confirming test is a recipe of Clues: nzb-segments-listed-twice answers yes, altmount-refused-import answers yes. It passed on 2026-12-20T173255Z-quick-check (check), 2026-12-20T194032Z-drill-down (repeat). Proved: it was repeated at will (2026-12-20T194032Z-drill-down).
Written up from Case log `check-miss-import-wait-fa960df0` (the notes repo, `diagnosis/cases/check-miss-import-wait-fa960df0/`).

## Ruled out

- (Usenet's: the posting is incomplete) Volumes or their data are really missing or misnumbered on Usenet, so rardecode stopped following the set early and the import was rightly refused.: refuted (AltMount followed all 255 of the 255 volumes it was given, 50,842,231,357 bytes. The set counted once is 52,517,292,772 bytes in altHUB's NZB and 52,511,126,840 in NinjaCentral's (observations 4 and 5): what AltMount followed is 3% under it, the share yEnc and RAR headers take. Following did not stop early; the set is whole.; Case log `check-miss-import-wait-fa960df0`, hypothesis 2).
- (AltMount's, a change: its coverage guard misjudges ordinary RAR sets) AltMount's truncation guard refuses well-formed sets in general, e.g. because it estimates volume sizes from yEnc headers wrongly, so any large RAR set may fail.: refuted (The same AltMount image ran at the last check that passed (2026-12-20T165146Z-quick-check), and seconds later in this play it analysed and imported the next Source, another 2160p remux of the film in 98 RAR volumes (50.9 GB), with no coverage complaint; that one played. The guard refuses this set, not large sets in general.; Case log `check-miss-import-wait-fa960df0`, hypothesis 3).
- (Codename: Kaiju's, a change: the commit changed since the last check that passed) Codename: Kaiju altered the NZB before its upload (Unscramble or the upload joined or repeated files), so AltMount saw volumes the indexer did not list.: refuted (Unscramble left the NZB as it was (not-scrambled, no parts), and the size AltMount queued, 93,227,486,247 bytes, is exactly the sum of the RAR volumes' segment bytes in altHUB's NZB as the Stand-in kept it (observation 4). Codename: Kaiju passed on the indexer's NZB unchanged; the repeated segments came from altHUB.; Case log `check-miss-import-wait-fa960df0`, hypothesis 4).

## Fix

None yet (tracked in #1214). A cause that is indexer's gets a workaround in Codename: Kaiju (deduplicating repeated `<segment number="...">` entries per `<file>` before sending the NZB to the Distributor and AltMount, or refusing duplicate-segment NZBs in the Health check).

## History

- 2026-12-20: written up from Case log `check-miss-import-wait-fa960df0` (proved) by the diagnosing agent (#287).
- 2026-12-23: superseded by 0.9.0 (#1314): the cause was in AltMount v0.4.0, which 0.9.0 took out. A lead only for plays AltMount made.
