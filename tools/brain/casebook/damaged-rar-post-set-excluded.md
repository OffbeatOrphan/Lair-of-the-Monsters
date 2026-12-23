---
id: damaged-rar-post-set-excluded
title: A checked RAR post was damaged on Usenet where the Health check's 3-article sample did not reach; AltMount's early fast-fail check excluded the whole RAR set, leaving only a .txt it refused.
kind: check miss
step: play_check
whose: Usenet
status: open
match:
  - rules: 2
    sign: "check miss | import_wait not ok | AltMount could not process the Source: {\"error\":{\"code\":\"INTERNAL_SERVER_ERROR\",\"details\":\"\",\"message\":\"file '<release>.txt' does not matc"
confirm:
  - clue: check-passed-source
    answer: yes
  - clue: played-source-unchecked
    answer: no
  - clue: articles-missing
    answer: yes
  - clue: altmount-dropped-damaged-file
    answer: yes
fix: "workaround: none needed for the viewer, the showing regenerates on the next Source (a check miss); the Health check samples 3 articles by design, as in damaged-post-past-check-sample, and AltMount's fast-fail check stops the damaged post before it plays"
superseded: 0.9.0
seen:
  - check: 2026-12-03T184203Z-full-check
    title: The Lion King
    play: evidence/02-the-lion-king
    date: 2026-12-03
    rules: 2
  - check: 2026-12-03T195039Z-drill-down
    title: The Lion King
    play: evidence/01-the-lion-king
    date: 2026-12-03
    rules: 2
---

## What the viewer saw

A check miss: The Lion King played, from the next Source (HDH), after AltMount refused the 4K4U post with 'file …4K4U.txt does not match allowed extensions'.

## Signs

The fingerprint: `check miss | import_wait not ok | AltMount could not process the Source: {"error":{"code":"INTERNAL_SERVER_ERROR","details":"","message":"file '<release>.txt' does not matc`

- Clue altmount-dropped-damaged-file, 2026-12-03T184203Z-full-check: "Skipping file due to early fast-fail segment check error"
- Clue articles-missing, 2026-12-03T184203Z-full-check: "11 missing (430 when asked twice)"
- Clue articles-missing, 2026-12-03T184203Z-full-check: "281824d9aca1eb9dd82ce336b000ce3c.10: 11 of the 40 articles asked missing"
- `logs/altmount-kf-test.log`, 2026-12-03T184203Z-full-check: "Skipping file due to early fast-fail segment check error"
- Clue check-passed-source, 2026-12-03T184203Z-full-check: "status=verified_stored"
- `logs/altmount-kf-test.log`, 2026-12-03T184203Z-full-check: "broken_files=139 broken_rar_sets=1"

## Cause

The obfuscated 139-part RAR post by 4K4U on NinjaCentral lacks articles on Newshosting (11 of the first 40 asked, in part134.rar). KaijuFlow's Health check STAT-samples 3 articles, and they were there, so it passed the post. AltMount's early fast-fail check failed on part097.rar and excluded the whole RAR set as unreachable. That left the .txt as the only file, and AltMount refused it for its extension. This is the cause of damaged-post-past-check-sample, through AltMount's RAR-set path.

## How it was proved

The confirming test is a recipe of Clues: check-passed-source answers yes, played-source-unchecked answers no, articles-missing answers yes, altmount-dropped-damaged-file answers yes. It passed on 2026-12-03T184203Z-full-check (check), 2026-12-03T195039Z-drill-down (repeat). Proved: it was repeated at will (2026-12-03T195039Z-drill-down, run on the owner's word with the everyday KaijuFlow stopped).
Written up from Case log `check-miss-import-wait-f6344f68` (the notes repo, `diagnosis/cases/check-miss-import-wait-f6344f68/`).

## Ruled out

- (KaijuFlow's) Unscramble misnamed or misordered the obfuscated parts, so AltMount could not chain the RAR volumes and called the set broken.: refuted (AltMount names a segment-check error, not a volume-order error: rar-part-names-out-of-posting-order answers no. The parts' articles are really missing on the provider: 11 of 40 asked in .10, each asked twice. A misnaming by Unscramble cannot make articles answer 430.; Case log `check-miss-import-wait-f6344f68`, hypothesis 2).
- (AltMount's; what changed: the image is now pinned by digest) AltMount's fast-fail STATs timed out ('context deadline exceeded') and it excluded a healthy RAR set as unreachable, because of the timeout and not because articles were missing.: refuted (The set is damaged whatever AltMount's timing was. A STAT from the test machine, after the check, found 11 of the 40 articles asked missing in one RAR part (.10, part134.rar), each asked twice. So the set cannot be read whole, and excluding it was right.; Case log `check-miss-import-wait-f6344f68`, hypothesis 3).

## Fix

A cause that is Usenet's gets a workaround, no ticket. None is needed for the viewer: the showing regenerated on the next Source (HDH), which played. The cause is damaged-post-past-check-sample's: KaijuFlow's Health check samples 3 articles by design, so a post that lacks some of its articles passes it now and then. Here AltMount tells it as a RAR set excluded whole, with only the `.txt` left to refuse.

## History

- 2026-12-03: written up from Case log `check-miss-import-wait-f6344f68` (probable) by the diagnosing agent (#287).
- 2026-12-03: proved by the Drill-down 2026-12-03T195039Z-drill-down, added to the Case log with `case repeat`.
- 2026-12-23: superseded by 0.9.0 (#1314): the post is still damaged, but AltMount's refusal and the 3-article sample are gone; the Yamata Reactor's Gate checks far more of it before it plays. A lead only for plays AltMount made.
