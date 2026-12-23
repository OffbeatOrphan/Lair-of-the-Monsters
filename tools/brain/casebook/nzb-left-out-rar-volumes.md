---
id: nzb-left-out-rar-volumes
title: The indexer's NZB left out whole volumes of the RAR set, and the Health check, which looks only for articles missing inside a listed file, passed it; AltMount skipped the set for missing volumes.
kind: fail
step: play_check
whose: KaijuFlow
status: open
match:
  - rules: 3
    sign: "fail | import_wait not ok | AltMount could not process the Source: {\"error\":{\"code\":\"INTERNAL_SERVER_ERROR\",\"details\":\"\",\"message\":\"no files were successfully processed (all files failed validation)\"},\"success\":false}"
confirm:
  - clue: nzb-lacks-rar-volumes
    answer: yes
  - clue: check-passed-source
    answer: yes
  - clue: altmount-missing-volumes
    answer: yes
fix: none yet
superseded: 0.9.0
seen:
  - check: 2026-12-18T015108Z-quick-check
    title: The Cat in the Hat
    play: evidence/02-the-cat-in-the-hat
    date: 2026-12-18
    rules: 3
---

## What the viewer saw

A fail: The Cat in the Hat had one Source, DrunkenSlug's The.Cat.in.The.Hat.DVDRiP.HeB.DubbeD-DDL-IL.ReUp. It passed the Health check, AltMount refused it with 'no files were successfully processed (all files failed validation)', and the failure video played.

## Signs

The fingerprint: `fail | import_wait not ok | AltMount could not process the Source: {"error":{"code":"INTERNAL_SERVER_ERROR","details":"","message":"no files were successfully processed (all files failed validation)"},"success":false}`

- Clue check-passed-source, 2026-12-18T015108Z-quick-check: "status=verified_stored"
- `logs/altmount-kf-test.log`, 2026-12-18T015108Z-quick-check: "Skipping RAR archive group with missing volume(s)"
- `logs/kaijuflow-test.log`, 2026-12-18T015108Z-quick-check: "[The.Cat.in.The.Hat.DVDRiP] 31 files (0 video, 23 archive)"
- `logs/kaijuflow-test.log`, 2026-12-18T015108Z-quick-check: "[The.Cat.in.The.Hat.DVDRiP] → Verified: stored archive"
- `logs/altmount-kf-test.log`, 2026-12-18T015108Z-quick-check: "type=rar_archive total_size=480276899 files=23"
- Clue nzb-lacks-rar-volumes, 2026-12-18T015108Z-quick-check: "the NZB lists 23 of the 35 volumes rar to r33, and leaves out 12: r02, r03, r06, r09, r15, r17, r18, r20, r22, r23, r26, r29"
- Clue altmount-missing-volumes, 2026-12-18T015108Z-quick-check: "Skipping RAR archive group with missing volume(s)"

## Cause

DrunkenSlug's NZB of the DDL-IL post lists 31 files of the post's 44: 23 of its RAR set's 35 volumes (.rar, .r00 to .r33), leaving out r02, r03, r06, r09, r15, r17, r18, r20, r22, r23, r26 and r29. Whether the indexer cut the NZB or the post lacks those files is unknown. Codename: Kaiju passed the NZB on as it came (byte for byte). Its Health check's NZB-hole test (#872) looks only for articles missing inside each listed file, not for volumes missing from the set, and the 3 articles it sampled were on the provider, so it passed the Source (verified_stored). AltMount skipped the set ('Skipping RAR archive group with missing volume(s)') and, with nothing left to import, refused it.

## How it was proved

The confirming test is a recipe of Clues: nzb-lacks-rar-volumes answers yes, check-passed-source answers yes, altmount-missing-volumes answers yes. It passed on 2026-12-18T015108Z-quick-check (check). Probable, not proved: it was not repeated at will (no Drill-down or replay has played it again).
Written up from Case log `fail-import-wait-a8d52f46` (the notes repo, `diagnosis/cases/fail-import-wait-a8d52f46/`).

## Ruled out

- What changed (the commit, 0d0e0baa to 86771f4d): Codename: Kaiju dropped volumes from the NZB between its fetch and its upload to AltMount, so the indexer's NZB was whole and the one AltMount got was not.: refuted (The kept NZB is byte for byte (cmp) the 165781-byte body the stand-in recorded from DrunkenSlug for the grab nzb 37debaf20b40, and it already lacks the 12 volumes. The 23 RAR volumes it lists add up to 492891146 bytes, the file_size AltMount gave the NZB it was handed. Codename: Kaiju passed the NZB on as the indexer gave it.; Case log `fail-import-wait-a8d52f46`, hypothesis 2).
- A known cause (scrambled-rar4-set or scrambled-rar-name-order): every volume of the old-style RAR4 set is posted, but under names that do not follow the set's order, so AltMount sees gaps that are not there, and Unscramble wrongly called the set not scrambled.: refuted (The names follow the posting order: each of the 22 .rNN volumes listed is post number NN plus 2 ([02/44] is r00, [03/44] r01, [06/44] r04, [35/44] r33), and .rar is [36/44]. The volumes left out are left out with their post numbers: there is no [04/44] or [05/44] (r02, r03) in the NZB under any name. The files are missing, not misnamed, so Unscramble's not-scrambled was right.; Case log `fail-import-wait-a8d52f46`, hypothesis 3).
- The Casebook's lead unscramble-timeout-shared-connections: Unscramble ran out of time on connections it shared with AltMount and the check, so the set went up unread and AltMount found volumes missing.: refuted (Unscramble took 2 ms and found the set not scrambled (wait_ms 0): it did not wait for a connection or run out of time. AltMount's pool used 8 of its 40 connections through the whole play. The volumes are missing from the indexer's NZB itself (hypothesis 1), not unread.; Case log `fail-import-wait-a8d52f46`, hypothesis 4).
- looked like unscramble-read-error (`fail | import_wait not ok | *all files failed validation*`); its confirming test: ruled out: unscramble-read-error answered no (wanted yes), original-uploaded-after-unscramble answered no (wanted yes), altmount-missing-volumes answered yes (wanted yes) (Case log `fail-import-wait-a8d52f46`).

## Fix

None yet.

## History

- 2026-12-18: written up from Case log `fail-import-wait-a8d52f46` (probable) by the diagnosing agent (#287).
- 2026-12-23: superseded by 0.9.0 (#1314): the cause was in the check made for AltMount and in what AltMount refused; the Yamata Reactor's check is its own prepare. A lead only for plays AltMount made.
