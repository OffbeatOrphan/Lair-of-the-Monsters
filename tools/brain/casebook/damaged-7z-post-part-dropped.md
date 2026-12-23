---
id: damaged-7z-post-part-dropped
title: A checked split-7z post was damaged on Usenet where the Health check's 3-article sample did not reach; AltMount opened the 7z without the part it could not size, and could not read its header.
kind: check miss
step: play_check
whose: Usenet
status: open
match:
  - rules: 2
    sign: "check miss | import_wait not ok | AltMount could not process the Source: {\"error\":{\"code\":\"INTERNAL_SERVER_ERROR\",\"details\":\"\",\"message\":\"failed to open password-protected 7zip archive \\\"vzOaL5EAPKqgHsmn2wqQc2KJO6ZgIX4y.7z.<n>\\\": seve"
confirm:
  - clue: check-passed-source
    answer: yes
  - clue: played-source-unchecked
    answer: no
  - clue: articles-missing
    answer: yes
  - clue: altmount-dropped-damaged-file
    answer: yes
fix: "workaround: none needed for the viewer, the showing regenerates on the next Source (a check miss); the Health check samples 3 articles by design, as in damaged-post-past-check-sample, and AltMount refuses the 7z it cannot open whole"
superseded: 0.9.0
seen:
  - check: 2026-12-03T184203Z-full-check
    title: Monty Python and the Holy Grail
    play: evidence/24-monty-python-and-the-holy-grail
    date: 2026-12-03
    rules: 2
---

## What the viewer saw

A check miss: Monty Python and the Holy Grail played, from the next Source (GAZPROM), after AltMount refused the FraMeSToR post with 'failed to open password-protected 7zip archive … error reading header id: unexpected EOF'.

## Signs

The fingerprint: `check miss | import_wait not ok | AltMount could not process the Source: {"error":{"code":"INTERNAL_SERVER_ERROR","details":"","message":"failed to open password-protected 7zip archive \"vzOaL5EAPKqgHsmn2wqQc2KJO6ZgIX4y.7z.<n>\": seve`

- Clue altmount-dropped-damaged-file, 2026-12-03T184203Z-full-check: "failed to normalize segment sizes for \"vzOaL5EAPKqgHsmn2wqQc2KJO6ZgIX4y.7z.063\""
- Clue articles-missing, 2026-12-03T184203Z-full-check: "vzOaL5EAPKqgHsmn2wqQc2KJO6ZgIX4y.7z.063: 2 of the 220 articles asked missing"
- `logs/altmount-kf-test.log`, 2026-12-03T184203Z-full-check: "msg="Analyzing 7zip archive content" parts=352"
- Clue check-passed-source, 2026-12-03T184203Z-full-check: "status=verified_stored"
- `logs/altmount-kf-test.log`, 2026-12-03T184203Z-full-check: "failed to fetch last segment yEnc part size: failed to get body: nntp: 430 no such article"

## Cause

The obfuscated 353-part split 7z by FraMeSToR on NinjaCentral lacks 5 of its 77550 articles on Newshosting, 2 of them in .7z.063. KaijuFlow's Health check STAT-samples 3 articles and passed the post. AltMount could not size .7z.063 (its last article answers 430), so it dropped that part and opened the archive with 352 of 353 parts, and reading the header hit EOF. 'password-protected' is only AltMount's wording: a complete FraMeSToR 7z (The Iron Giant) opens fine. This is the cause of damaged-post-past-check-sample, through AltMount's 7z path, as in Pan's Labyrinth's 12-01 Drill-down.

## How it was proved

The confirming test is a recipe of Clues: check-passed-source answers yes, played-source-unchecked answers no, articles-missing answers yes, altmount-dropped-damaged-file answers yes. It passed on 2026-12-03T184203Z-full-check (check). Probable, not proved: it was not repeated at will (no Drill-down or replay has played it again).
Written up from Case log `check-miss-import-wait-799ae47c` (the notes repo, `diagnosis/cases/check-miss-import-wait-799ae47c/`).

## Ruled out

- (the post's, or AltMount's) The 7z is encrypted (its header too), and AltMount has no password for it, as its error says: 'failed to open password-protected 7zip archive'.: refuted (The Iron Giant, a FraMeSToR split 7z that AltMount also marked has_password, was processed fine in the last check that passed. The error here is a header read EOF, which comes after a volume was dropped. Pan's Labyrinth failed the same way, with volumes dropped the same way. 'password-protected' is AltMount's wording, not the cause.; Case log `check-miss-import-wait-799ae47c`, hypothesis 2).
- (AltMount's; what changed: the image is now pinned by digest) AltMount's 7z reader breaks on a split 7z this large (353 volumes, 60 GB) whatever the post's health, and the digest pin brought in a different build.: refuted (Pan's Labyrinth failed the same way on 2026-12-01, before the digest pin: 341 parts analysed, the missing ones being the parts AltMount could not size for a 430. Here AltMount analysed 352 of 353 parts, and the missing one is .7z.063, whose last article is missing. Iron Giant's 275-volume split 7z opened under the same AltMount.; Case log `check-miss-import-wait-799ae47c`, hypothesis 3).

## Fix

A cause that is Usenet's gets a workaround, no ticket. None is needed for the viewer: the showing regenerated on the next Source (GAZPROM), which played. The cause is damaged-post-past-check-sample's: KaijuFlow's Health check samples 3 articles by design, so a post that lacks a few of its articles passes it now and then. Here AltMount tells it as a 7z it cannot open, `failed to open password-protected 7zip archive … unexpected EOF`. The archive is not really password-protected: the error comes from opening it without the part AltMount could not size.

## History

- 2026-12-03: written up from Case log `check-miss-import-wait-799ae47c` (probable) by the diagnosing agent (#287).
- 2026-12-23: superseded by 0.9.0 (#1314): the post is still damaged, but AltMount's refusal and the 3-article sample are gone; the Yamata Reactor's Gate checks far more of it before it plays. A lead only for plays AltMount made.
