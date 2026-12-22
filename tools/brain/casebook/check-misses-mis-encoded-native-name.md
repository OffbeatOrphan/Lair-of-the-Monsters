---
id: check-misses-mis-encoded-native-name
title: The right episode played, but its release names the show by its native name with the UTF-8 read as Windows-1252 (KuruluAY for Kuruluş), which the check's title rule does not read, so it failed the release.
kind: wrong title
step: played
whose: test-only
status: proved fixed
match:
  - rules: 2
    sign: "wrong title | first_byte ok | the wrong title played: <release> (the name \"<title>\" is not in it)"
confirm:
  - clue: played-name-mis-encoded
    answer: yes
fix: "#776: the check's title rule reads a Latin name's mis-decoded spellings (namefold.spellings)"
seen:
  - check: 2026-12-09T073005Z-full-check
    title: Kuruluş Osman S06E30
    play: evidence/01-kurulu-osman-s06e30
    date: 2026-12-09
    rules: 2
---

## What the viewer saw

Kuruluş Osman S06E30 played from KuruluAY.Osman.S06E30.1080p.ATR.WEB-DL.AAC2.0.H.264-AJ, video to the end, and the check called it the wrong title.

## Signs

The fingerprint: `wrong title | first_byte ok | the wrong title played: <release> (the name "<title>" is not in it)`

- Clue played-name-mis-encoded, 2026-12-09T073005Z-full-check: "with its UTF-8 read as Windows-1252"
- `logs/standin.log`, 2026-12-09T073005Z-full-check: "ep=30&extended=1&season=6&t=tvsearch&tvdbid=386436 -> 200"
- `steps.jsonl`, 2026-12-09T073005Z-full-check: ""why": "the name \"Founder: Osman\" is not in it; the loose rule does not fit it either""
- `logs/standin.log`, 2026-12-09T073005Z-full-check: "RECORD ninjacentral api ep=30&extended=1&season=6&t=tvsearch&tvdbid=386436 -> 200"
- `steps.jsonl`, 2026-12-09T073005Z-full-check: "{"name": "Kurulu\u015f Osman", "from": "native", "ask": "proof"}"
- `steps.jsonl`, 2026-12-09T073005Z-full-check: ""title": "KuruluAY.Osman.S06E30.1080p.ATR.WEB-DL.AAC2.0.H.264-AJ", "flow": "maybe""

## Cause

The poster wrote the native name Kuruluş in UTF-8 that was read as Windows-1252 (KuruluÅŸ, plain KuruluAY). NinjaCentral gave the release for the show's own TVDB id 386436 only, and KaijuFlow kept it as maybe and played it. The check's judge (quickcheck.right_title) reads the words kuruluay osman, not kurulus osman, so it failed a right play. The fix is the check's: its title rule should also try a name of the title so mis-encoded. Search Flow's copy (strictMatch) has the same gap, so KaijuFlow keeps such a release as maybe, not sure.

## How it was proved

The confirming test is a recipe of Clues: played-name-mis-encoded answers yes. It passed on 2026-12-09T073005Z-full-check (check). Probable, not proved: it was not repeated at will (no Drill-down or replay has played it again).
Written up from Case log `wrong-title-stream-end-914d833e` (the notes repo, `diagnosis/cases/wrong-title-stream-end-914d833e/`).

## Ruled out

- A real wrong title (a known cause, the Casualty 1900s kind, Case log wrong-title-first-byte-ae394b9f): the indexer filed another show's episode under the drawn show's IDs, and KaijuFlow played that ID find as a maybe.: refuted (The indexer answered the drawn show's own TVDB id (386436, which TVDB itself names Kuruluş Osman) with this release, and its show words are KuruluAY Osman: the drawn show's native name with its ş mis-encoded (observation 5), not a longer or other show's name. The indexer names no other show for it (no tvtitle), so nothing points to another show.; Case log `wrong-title-stream-end-914d833e`, hypothesis 2).
- A known cause changed: the release fits by another name KaijuFlow searched the title by (Founder: Osman, Establishment: Osman), which the check's title rule did not try (the #611 kind).: refuted (right-by-search-name says no: the name KaijuFlow searched by (Establishment: Osman) does not fit the played release either.; Case log `wrong-title-stream-end-914d833e`, hypothesis 3).

## Fix

Workaround: a wrong title whose played release fits the drawn title by a Latin name of the title with its UTF-8 read as Windows-1252 or Latin-1 (`played-name-mis-encoded` yes) is a played title, not a wrong one. The cure is the check's: `quickcheck.right_title` should also try each Latin name of the title so mis-encoded, beside its UMLAUTS fold. Search Flow's copy (`strictMatch`, src/parsers/searchFlow.ts) shares the table of real release names, so the same change there would keep such a release as sure, not maybe. Until the cure, each check that draws a title posted this way fails it again.

#776 built the check's cure (PR #780): `quickcheck.right_title` reads a Latin name's mis-decoded spellings through `namefold.spellings`. KaijuFlow's copy is #777. Proof waits on a Drill-down of Kuruluş Osman S06E30 that plays and passes.

## History

- 2026-12-09: written up from Case log `wrong-title-stream-end-914d833e` (probable) by the diagnosing agent (#287).
- 2026-12-09: its sign moved from `stream_end ok` (the Case log's fingerprint) to `first_byte ok`: since #778 a play-level failure's step leaves out stream lines that ended well.
- 2026-12-09: fixed by #776 (the check's title rule reads mis-decoded spellings), awaiting proof.
- 2026-12-09: proved fixed by the Drill-down 2026-12-09T204100Z-drill-down: Kuruluş Osman S06E30 played with no failure (evidence/01-kurulu-osman-s06e30). (Drill-down, #272)
- 2026-12-10: proved fixed by the Drill-down 2026-12-10T132420Z-drill-down: Kuruluş Osman S06E30 played with no failure (evidence/01-kurulu-osman-s06e30). (Drill-down, #272)
