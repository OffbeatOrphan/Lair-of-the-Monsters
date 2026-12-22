---
id: id-find-of-another-show
title: KaijuFlow plays another show an indexer files under the drawn show's IDs, because no name rule drops an ID find
kind: wrong title
step: search
whose: KaijuFlow
status: fix in progress
match:
  - rules: 2
    sign: "wrong title | first_byte ok | the wrong title played: <release> (the name \"<title>\" is not followed by a season or episode)"
confirm:
  - clue: played-id-find-of-longer-named-show
    answer: yes
fix: "#746 (fix ticket filed by Diagnosis)"
seen:
  - check: 2026-12-08T204249Z-full-check
    title: Casualty S01E02
    play: evidence/15-casualty-s01e02
    date: 2026-12-08
    rules: 2
  - check: 2026-12-08T223150Z-drill-down
    title: Casualty S01E02
    play: evidence/01-casualty-s01e02
    date: 2026-12-08
    rules: 2
---

## What the viewer saw

Casualty (1986) S01E02 was asked for, and Casualty 1900s S01E02, a 2008 drama, played.

## Signs

The fingerprint: `wrong title | first_byte ok | the wrong title played: <release> (the name "<title>" is not followed by a season or episode)`

- Clue played-id-find-of-longer-named-show, 2026-12-08T204249Z-full-check: "ninjacentral gives its show as "Casualty 1900s", the drawn show is "Casualty""
- `steps.jsonl`, 2026-12-08T204249Z-full-check: ""strict_alone": "nothing", "kept": 1, "sure": 0, "maybe": 1"
- `steps.jsonl`, 2026-12-08T204249Z-full-check: ""flow": "maybe", "video": "Casualty.1900s.S01E02.WEBRip.x264-ION10.mp4""
- `answers/drunkenslug/6b4e66c6ba5d5b6aeaa327a3bd8453a82c425aaf3afea432a106a476816c913b.body`, 2026-12-08T204249Z-full-check: "<newznab:attr name="tvdbid" value="71756"/>"

## Cause

DrunkenSlug files Casualty.1900s.S01E02 under Casualty's IDs, air date and episode title, so all four ID searches gave it. Neither of Search Flow's name rules fits it, but a result found by ID is never dropped, only marked maybe. Nothing sure was found on either indexer, so it was the list's only Source and Pulse Hunt played it.

## How it was proved

The confirming test is a recipe of Clues: played-id-find-of-longer-named-show answers yes. The Clue says yes only when the show an indexer names for the release is in `OTHER_SHOWS` (`clues.py`): pairs of shows looked up by hand on TVDB, today only Casualty and Casualty 1900s. For any other name it can't tell, because a subtitle of the right show looks the same (Spartacus: Blood and Sand), so such a failure is suspected and files no ticket. It passed on 2026-12-08T204249Z-full-check (check). Proved: the Drill-down 2026-12-08T223150Z-drill-down played the same release again.
Written up from Case log `wrong-title-first-byte-ae394b9f` (the notes repo, `diagnosis/cases/wrong-title-first-byte-ae394b9f/`).

## Ruled out

- (test-only) The right episode played and the check's title rule failed it falsely, as in Case log wrong-title-first-byte-6f7606e1: Casualty 1900s would be another name of the drawn show, and DrunkenSlug's ids would be right.: refuted (Casualty 1900s is TVDB 99341 and TMDB 19101, first aired in 2008, unrelated to Casualty (TVDB 71756, 1986) (research 1). DrunkenSlug's ids are wrong and the check's fail is right. right-by-search-name answers no.; Case log `wrong-title-first-byte-ae394b9f`, hypothesis 2).
- (KaijuFlow's, a known kind of cause changed) A change since the last check that passed (445ea994 to 226ec3a3) made Search Flow keep or play this release.: refuted (git diff 445ea994 226ec3a3 -- src is empty: no KaijuFlow code changed between the two checks. The title was new to the checks.; Case log `wrong-title-first-byte-ae394b9f`, hypothesis 3).

## Fix

None yet.

## History

- 2026-12-08: written up from Case log `wrong-title-first-byte-ae394b9f` (probable) by the diagnosing agent (#287).
- 2026-12-08: the Clue no longer says yes on a longer name alone: a right episode under a subtitle got one too (the review of PR #743).
- 2026-12-08: fix ticket #746 filed by Diagnosis, proved in 2026-12-08T223150Z-drill-down, Casualty S01E02 (evidence/01-casualty-s01e02). (Diagnosis, #288)
- 2026-12-10: the Drill-down 2026-12-10T143725Z-drill-down, Casualty S01E02 (evidence/01-casualty-s01e02), had nothing to play, and that was not a failure: the only Source was Casualty.1900s, filed under Casualty's IDs, and the fix cut it. Its "reopened" mark was left out, because the fix works.
