---
id: damaged-post-past-check-sample
title: A checked Source was damaged on Usenet in places the Health check's 3-article sample did not reach, and AltMount's fast-fail check refused it.
kind: check miss
step: play_check
whose: Usenet
status: open
match:
  - rules: 2
    sign: "check miss | import_wait not ok | AltMount could not process the Source: {\"error\":{\"code\":\"INTERNAL_SERVER_ERROR\",\"details\":\"\",\"message\":\"fast-fail segment check failed: no regular files were successfully processed (all files failed v"
confirm:
  - clue: check-passed-source
    answer: yes
  - clue: played-source-unchecked
    answer: no
  - clue: altmount-fast-fail-refused
    answer: yes
  - clue: articles-missing
    answer: yes
fix: "workaround: none needed for the viewer, the showing regenerates on the next Source (a check miss); the Health check samples 3 articles by design, so a post missing a few percent of its articles passes it now and then, and AltMount's fast-fail check stops it before it plays"
superseded: 0.9.0
seen:
  - check: 2026-12-01T221648Z-after-389-pans-labyrinth
    title: Pan's Labyrinth
    play: evidence/01-pan-s-labyrinth
    date: 2026-12-01
    rules: 2
  - check: 2026-12-01T214456Z-drill-down
    title: Pan's Labyrinth
    play: evidence/01-pan-s-labyrinth
    date: 2026-12-01
    rules: 2
---

## What the viewer saw

A check miss: the title played, from the next Source (playBD), after the 7z FraMeSToR post was refused by AltMount.

## Signs

The fingerprint: `check miss | import_wait not ok | AltMount could not process the Source: {"error":{"code":"INTERNAL_SERVER_ERROR","details":"","message":"fast-fail segment check failed: no regular files were successfully processed (all files failed v`

- Clue altmount-fast-fail-refused, 2026-12-01T221648Z-after-389-pans-labyrinth: "fast-fail segment check failed"
- Clue articles-missing, 2026-12-01T221648Z-after-389-pans-labyrinth: "11 missing (430 when asked twice)"
- Clue check-passed-source, 2026-12-01T221648Z-after-389-pans-labyrinth: "status=verified_stored"
- Clue articles-missing, 2026-12-01T221648Z-after-389-pans-labyrinth: "STAT of 9690 of 76583 articles of 349 files (par2 left out): 11 missing"
- Clue articles-missing, 2026-12-01T221648Z-after-389-pans-labyrinth: "cv1w6NmQ1pmlFuw4kieJiVR9Xdjw21Xc.7z.044: 8 of the 220 articles asked missing"
- `logs/altmount-kf-test.log`, 2026-12-01T221648Z-after-389-pans-labyrinth: "NNTP provider has high missing article rate"
- `evidence/01-pan-s-labyrinth/logs/altmount-kf-test.log`, 2026-12-01T214456Z-drill-down: "early fast-fail segment check error" component=nzb-processor file=cv1w6NmQ1pmlFuw4kieJiVR9Xdjw21Xc.7z.076"

## Cause

The obfuscated split-7z FraMeSToR post on NinjaCentral lacks about 2% of its articles on Newshosting (1514 of 76583, in 131 of 349 parts). KaijuFlow's Health check STAT-sampled 3 segments, all present, and passed it; AltMount's fast-fail check hit missing articles in .7z.070 and .7z.076 and refused the whole set. AltMount's 7z support is not at fault.

## How it was proved

The confirming test is a recipe of Clues: check-passed-source answers yes, played-source-unchecked answers no, altmount-fast-fail-refused answers yes, articles-missing answers yes. It passed on 2026-12-01T221648Z-after-389-pans-labyrinth (check), 2026-12-01T214456Z-drill-down (repeat). Proved: it was repeated at will (2026-12-01T214456Z-drill-down).
Written up from Case log `check-miss-import-wait-ba6c483f` (the notes repo, `diagnosis/cases/check-miss-import-wait-ba6c483f/`).

## Ruled out

- New cause (AltMount's): AltMount v0.4.0 refuses this split 7z set whatever the provider holds (its fast-fail STATs on 7z parts time out or misjudge), so the missing articles are a side matter.: refuted (The same AltMount v0.4.0 imports stored 7z sets in these checks (Frieren, 22:14 tonight), and the parts it skipped do lack articles on the provider (research 1), so its refusal follows the damage, not the format.; Case log `check-miss-import-wait-ba6c483f`, hypothesis 2).
- Known cause changed (unchecked-dead-season-pack / a stale verdict): the Source reached AltMount on an old or reused verdict, not a check of its own, e.g. the 13:39 'verified' of the same name.: refuted (The Source had a check of its own at this play: KaijuFlow read the 7z tail of this very NZB and STAT-sampled 3 of its segments; 'verified_stored' means a stored (uncompressed) archive, not a kept verdict. The 13:39 play was of another post with the same name.; Case log `check-miss-import-wait-ba6c483f`, hypothesis 3).

## Fix

A cause that is Usenet's gets a workaround, no ticket. None is needed for the viewer: the showing regenerates on the next Source, and both showings did (playBD at 22:17, 4K4U at 21:45). The Health check samples 3 articles by design; a post missing about 2% of its articles, as this one, passes it about one time in sixteen, and AltMount's fast-fail check stops it before it plays. A full STAT of the post (`tools/brain/statcheck.py`, 2026-12-01T22:23Z) found 1514 of 76583 video articles missing in 131 of 349 parts.

The repeat was found by the Diagnosis fix in the same change: several Sources share this release name, and in the Drill-down a blocked post of the name came first, so `evidence.failed_sources` had dropped the refusal of the 7z post.

## History

- 2026-12-01: written up from Case log `check-miss-import-wait-ba6c483f` (proved) by the diagnosing agent (#287).
- 2026-12-23: superseded by 0.9.0 (#1314): the post is still damaged, but AltMount's refusal and the 3-article sample are gone; the Yamata Reactor's Gate checks far more of it before it plays. A lead only for plays AltMount made.
