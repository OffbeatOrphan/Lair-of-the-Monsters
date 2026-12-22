---
id: native-name-keeps-bare-episode
title: KaijuFlow's absolute-numbering name search keeps a release named only the episode tag when the name searched by has no Latin letter or digit
kind: fail
step: search
whose: KaijuFlow
status: proved fixed
match:
  - rules: 2
    sign: "* | import_wait not ok | *does not match allowed extensions*"
confirm:
  - clue: empty-name-kept-bare-episode
    answer: yes
fix: "#409 (fix ticket filed by Diagnosis)"
accepts: no Source listed
seen:
  - check: 2026-12-01T150139Z-quick-check
    title: Weekly Idol S01E118
    play: evidence/04-weekly-idol-s01e118
    date: 2026-12-01
    rules: 2
  - check: 2026-12-01T151700Z-drill-down
    title: Weekly Idol S01E118
    play: evidence/01-weekly-idol-s01e118
    date: 2026-12-01
    rules: 2
---

## What the viewer saw

The failure video: Weekly Idol S01E118's only Source was a DrunkenSlug post titled just E118, which AltMount refused (its name has no extension); the post was Bleach (2004) season 6's E118.mkv, so it would have been the wrong show anyway.

## Signs

The sign: `* | import_wait not ok | *does not match allowed extensions*`, any kind: the fingerprint this was first seen with names the other show's post (`file '[ENTE] Bleach (<n>) S0<n> ...'`), and another title's wrong-show post fails the same way with its own name: a post filed under the bare episode tag is an AnimeTosho-style upload whose NZB name is its subject, which ends before the quoted file name's extension, so AltMount refuses it for its extension. Another reason is not matched yet. The first fingerprint: `fail | import_wait not ok | AltMount could not process the Source: {"error":{"code":"INTERNAL_SERVER_ERROR","details":"","message":"file '[ENTE] Bleach (<n>) S0<n> [AV1] [OPUS] [DVD] [<n>6p]' does not match allowed extensions (all`

- Clue empty-name-kept-bare-episode, 2026-12-01T150139Z-quick-check: "has no Latin letter or digit: the name rule compared "" with """
- `nzbs/E118.nzb`, 2026-12-01T150139Z-quick-check: "<meta type="name">[ENTE] Bleach (2004) S06 [AV1] [OPUS] [DVD] [576p] [1/6] - &quot;E118.mkv&quot; yEnc</meta>"
- `steps.jsonl`, 2026-12-01T150139Z-quick-check: ""way": "name:native:absolute", "asked": ["name"], "count": 1, "kept": 1"
- `logs/kaijuflow-test.log`, 2026-12-01T150139Z-quick-check: "[DrunkenSlug] Title filter: 351 → 1 (removed 350 mismatches)"

## Cause

No search by ID or by the name Weekly Idol kept anything, so KaijuFlow retried with TVDB's native name 주간 아이돌 numbered absolutely (주간 아이돌 E118); the indexer matched on E118 alone, and the absolute filter (src/parsers/usenetSearcher.ts matchTitle, then nameKeeps) strips E118 from each result before the exact-name rule, whose normalizeTitle keeps only a-z and 0-9: the Hangul name and the bare E118 both become empty, "" === "" holds, and another show's post is kept as the title's Source.

## How it was proved

The confirming test is a recipe of Clues: empty-name-kept-bare-episode answers yes. It passed on 2026-12-01T150139Z-quick-check (check). Proved: the Drill-down 2026-12-01T151700Z-drill-down played Weekly Idol S01E118 again, it failed the same way, and the recipe answered yes on it (Case log `fail-import-wait-e5a40e99`, occurrence 2).
Written up from Case log `fail-import-wait-e5a40e99` (the notes repo, `diagnosis/cases/fail-import-wait-e5a40e99/`).

## Ruled out

- AltMount's cause: the Source is a right one and AltMount v0.4.0 refused it only because it names a single-file import after the NZB's name, which lacks the .mkv the subject's quoted file name has.: refuted (The Source's NZB is Bleach (2004) season 6, not Weekly Idol S01E118: an import AltMount allowed would have played another show. AltMount's naming is a second defect, not the cause of this failure.; Case log `fail-import-wait-e5a40e99`, hypothesis 2).
- The indexer's cause alone: DrunkenSlug filed the post under the bare title E118, and KaijuFlow's filter would drop it under any name, so nothing of KaijuFlow's is wrong.: refuted (KaijuFlow's own name rules drop the release: Search Flow marked it as fitting neither the strict nor the loose rule, yet the searcher kept it; the code read (research 1) reproduces the filter dropping a bare E118 under the Latin name and keeping it only under the empty-normalized native name. The indexer's bare title is the occasion, KaijuFlow's filter the cause.; Case log `fail-import-wait-e5a40e99`, hypothesis 3).

## Fix

None yet.

## History

- 2026-12-01: written up from Case log `fail-import-wait-e5a40e99` (probable) by the diagnosing agent (#287).
- 2026-12-01: the Drill-down 2026-12-01T151700Z-drill-down did not mark it reopened: its cause was proved again on E118 by Clues empty-name-kept-bare-episode (evidence/01-weekly-idol-s01e118); it has no fix to prove (fix: none yet). (Drill-down, #272)
- 2026-12-01: fix ticket #409 filed by Diagnosis, proved in 2026-12-01T151700Z-drill-down, Weekly Idol S01E118 (evidence/01-weekly-idol-s01e118). (Diagnosis, #288)
- 2026-12-02: reopened by the Drill-down 2026-12-02T135445Z-drill-down: a new failure appeared: the play: suspected: recording-missing-requests (no confirming test) (evidence/01-weekly-idol-s01e118). (Drill-down, #272)
- 2026-12-07: accepts no Source listed: the fix drops the wrong show's post, the only one found, so an empty list is what it is meant to bring (#469); the Drill-down of 2026-12-02 was then recorded again.
- 2026-12-02: proved fixed by the Drill-down 2026-12-02T135445Z-drill-down: Weekly Idol S01E118 had nothing to play (the list held no Source: KaijuFlow's search kept 0 Sources and its filters kept none), accepted by native-name-keeps-bare-episode's acceptance (evidence/01-weekly-idol-s01e118). (Drill-down, #272)
