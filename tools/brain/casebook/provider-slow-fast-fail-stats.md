---
id: provider-slow-fast-fail-stats
title: The provider answered AltMount's fast-fail STATs slowly for a moment, so a good Source's import outran KaijuFlow's 15 s budget
kind: check miss
step: import_wait
whose: Usenet
status: open
match:
  - rules: 2
    sign: "check miss | import_wait not ok | AltMount did not finish preparing within <timing>"
confirm:
  - clue: altmount-import-stalled-on-stats
    answer: yes
fix: none yet
superseded: 0.9.0
seen:
  - check: 2026-12-02T135955Z-full-check
    title: The Closer S04E04
    play: evidence/06-the-closer-s04e04
    date: 2026-12-02
    rules: 2
---

## What the viewer saw

Nothing wrong. The showing regenerated from The Closer S04E04's 4.96 GB NTb Source to the Vialle Source, and video came 13.5 s after the press. That NTb post had passed its Health check (another post of the same name was blocked), so this is a check miss, counted apart, not a quiet Regeneration.

## Signs

The fingerprint: `check miss | import_wait not ok | AltMount did not finish preparing within <timing>`

- Clue altmount-import-stalled-on-stats, 2026-12-02T135955Z-full-check: "AltMount finished 2.3 s after KaijuFlow gave up (queued 17.3 s in all)"
- `steps.jsonl`, 2026-12-02T135955Z-full-check: ""reason": "AltMount did not finish preparing within 15s""
- `evidence/01-the-closer-s04e04/steps.jsonl`, 2026-12-02T161903Z-drill-down: ""step": "import_wait", "source": "NinjaCentral", "ms": 10715, "ok": true"
- `logs/altmount-kf-test.log`, 2026-12-02T135955Z-full-check: "error="context deadline exceeded""
- `logs/altmount-kf-test.log`, 2026-12-02T135955Z-full-check: "msg="Fast-fail release probe proceeding with unverified stragglers" unverified=1 sampled=56 attempt=1"
- `logs/altmount-kf-test.log`, 2026-12-02T161903Z-drill-down: "msg="Retrying inconclusive fast-fail STATs" attempt=2 remaining=3 delay=100ms error="context deadline exceeded""

## Cause

AltMount v0.4.0's fast-fail STATs for the NTb NZB (7f1833fb…, 55 files, 45 RAR parts) hit their deadline and went on with an unverified straggler only 5.4 s later. KaijuFlow gave up at 15 s, and AltMount finished the import 2.3 s after that (17.3 s queued). Replayed with AltMount idle, the same NZB imported in 10.7 s, so the extra 6.6 s was the provider's moment of slowness. It was not the release (hypothesis 4), the pool (hypothesis 3) or a constant cost (hypothesis 2). The import's 10.7 s baseline leaves only 4.3 s of the budget, so modest stalls push large RAR sets over it.

## How it was proved

The confirming test is a recipe of Clues: altmount-import-stalled-on-stats answers yes. It passed on 2026-12-02T135955Z-full-check (check). Probable, not proved: it was not repeated at will (no Drill-down or replay has played it again).
Written up from Case log `regeneration-first-byte-b1ab7eb0` (the notes repo, `diagnosis/cases/regeneration-first-byte-b1ab7eb0/`).

## Ruled out

- KaijuFlow's, the budget: a 45-part, 55-file RAR set always takes AltMount v0.4.0 more than 15 s to import (a 56-STAT probe, then a first-segment fetch for each of the 55 files), so KaijuFlow's 15 s attempt budget gives up on a good Source every time. Whose: KaijuFlow, step import_wait.: refuted (The number of files does not force a long import. In the same check, AltMount imported The Shining's 223-file RAR set (98.9 GB) in 5.0 s: queued 14:17:27.59, processing at 14:17:32.31, done at 14:17:32.58. The Sopranos S01E04's 120-file set took 4.2 s. A 55-file set needs no 17 s, so a longer budget would only hide the stall.; Case log `regeneration-first-byte-b1ab7eb0`, hypothesis 2).
- A known cause changed: AltMount's pool was full (its peak in this play was 25 of 25), held by something AltMount does not log, such as the S04E03 stream before it or a reader left open. The import waited for connections. Whose: the test machine or KaijuFlow's play order, step import_wait.: refuted (Nothing but the import itself could have filled the pool, and a full pool does not go with slow imports in this check. The play before read at most 6 of 25 up to 3.3 s before the queue line, and AltMount logged nothing else until the Vialle import at 14:09:23. So 19 or more connections would have had to open within those 17 s, by something that logs nothing and that no earlier read saw. In the plays whose pool reached 25, imports took 2.4 s (An Officer and a Spy) and 5.0 s (The Shining, 223 files). The same fast-fail STAT timeouts slowed Black Widow's import to 12.9 s with its pool at 12 of 25 at most. Any 25 here is the import's own dialing or the Vialle watch's, not something else holding the pool (observation 5). The timed reads #468 asks for would still confirm it.; Case log `regeneration-first-byte-b1ab7eb0`, hypothesis 3).
- Usenet's, this release: the provider is always slow to answer for this NTb post's articles (old posts on slower storage, say), not stalling for a moment. AltMount's 56 STATs and the 55 first-segment fetches for 7f1833fb… take more than 15 s whenever it is imported, idle or not. Whose: Usenet (the provider), step import_wait. Unlike hypothesis 1, a second import is slow too.: refuted (The same NZB (7f1833fb…), imported again with AltMount idle, finished in 10.7 s, under 15 s. Its articles are not always too slow. Observation 6.; Case log `regeneration-first-byte-b1ab7eb0`, hypothesis 4).

## Fix

None yet. A cause that is Usenet's gets a workaround, no ticket.

## History

- 2026-12-02: written up from Case log `regeneration-first-byte-b1ab7eb0` (probable) by the diagnosing agent (#287).
- 2026-12-03: re-signed as a check miss by the owner ("Re-sign as a check miss"): the NTb post whose import stalled had passed its Health check, which Diagnosis did not see while a blocked NTb post of the same name came first (#423). Old sign `regeneration | first_byte ok | -` (kind regeneration); the Case log keeps the old fingerprint.
- 2026-12-23: superseded by 0.9.0 (#1314): the cause was in AltMount v0.4.0, which 0.9.0 took out. A lead only for plays AltMount made.
