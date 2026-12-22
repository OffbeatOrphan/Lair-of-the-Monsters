---
id: check-counts-sources-by-name
title: The check counts the checked Sources by release name, so two Sources of one name that both failed their check read as one unchecked, a fail instead of nothing to play
kind: fail
step: play_check
whose: test-only
status: proved fixed
match:
  - rules: 2
    sign: fail | play_check not ok | no video (failure video), and only <n> of <n> Sources were checked
confirm:
  - clue: sources-counted-by-name
    answer: yes
fix: "Workaround: read a fail whose why says only <n> of <n> Sources were checked, with sources-counted-by-name answering yes, as nothing to play. The cure is in quickcheck.judge: count the checked Sources per Source (one per play_check), not per release name."
accepts: nothing to play
seen:
  - check: 2026-12-01T043004Z-drill-down
    title: Soul Mate S01E71
    play: evidence/01-soul-mate-s01e71
    date: 2026-12-01
    rules: 2
  - check: 2026-12-01T043507Z-drill-down
    title: Soul Mate S01E71
    play: evidence/01-soul-mate-s01e71
    date: 2026-12-01
    rules: 2
---

## What the viewer saw

The failure video for Soul Mate S01E71 (the 2005 telenovela): KaijuFlow's list held two copies of the 2026 Netflix Soul Mate's S01 pack, and the Play-time check blocked both, since their files name S01E01 to S01E08 only.

## Signs

The fingerprint: `fail | play_check not ok | no video (failure video), and only <n> of <n> Sources were checked`

- Clue sources-counted-by-name, 2026-12-01T043004Z-drill-down: "its outcome lists 2 checked Source(s) of 1 release name(s); KaijuFlow wrote 2 play_check line(s)"
- `evidence.json`, 2026-12-01T043004Z-drill-down: "and only 1 of 2 Sources were checked"
- `evidence.json`, 2026-12-01T043004Z-drill-down: ""release": "Soul.Mate.S01.720p.NF.WEB-DL.DDP5.1.H.264-BLOOM", "ok": false, "status": "blocked""
- `evidence.json`, 2026-12-01T043004Z-drill-down: "only 1 of 2 Sources were checked"
- `logs/kaijuflow-test.log`, 2026-12-01T043004Z-drill-down: "Ultimate-Fallback [c309076c-9dcd-4ba3-bd6d-cae75b6148bc:series:tt0476078:1:71] Starting — 2 candidate(s)"

## Cause

quickcheck.judge counts the checked Sources as len({c['release'] for c in checked}): two Sources of one release name (two NZBs, two play_check lines) count as one, so a play whose every Source failed its check reads 'only 1 of 2 Sources were checked' and is judged a fail, when KaijuFlow checked both and rightly had nothing to play. KaijuFlow did nothing wrong here.

## How it was proved

The confirming test is a recipe of Clues: sources-counted-by-name answers yes. It passed on 2026-12-01T043004Z-drill-down (check), 2026-12-01T043507Z-drill-down (repeat). Proved: it was repeated at will (2026-12-01T043507Z-drill-down).
Written up from Case log `fail-play-check-2a72e9d4` (the notes repo, `diagnosis/cases/fail-play-check-2a72e9d4/`).

## Ruled out

- KaijuFlow left a Source unchecked: the Ultimate-Fallback stopped after the first blocked Source and never fetched or checked the second.: refuted (Both Sources were fetched (two NZBs of different sizes) and checked (two play_check lines, two job ids, each blocked), then both marked dead.; Case log `fail-play-check-2a72e9d4`, hypothesis 2).
- KaijuFlow's play_check wrongly blocked a pack that holds the episode (it misread the pack's file list or the episode numbering), so a playable Source was lost.: refuted (The pack is the 8-episode 2026 Netflix Soul Mate (its files name S01E01 to S01E08; the indexers list that show's S01E08 as FiNAL), not the 227-episode 2005 telenovela; blocking it for S01E71 is right.; Case log `fail-play-check-2a72e9d4`, hypothesis 3).

## Fix

Workaround: a fail whose why says `only <n> of <n> Sources were checked` while `sources-counted-by-name` answers yes is nothing to play (every Source KaijuFlow looked at failed its check). The cure is in the check, not KaijuFlow: `quickcheck.judge` should count the checked Sources per Source (one per `play_check` line), not per release name. A test-only cause files no fix ticket by itself; the owner decides on a ticket for the check.

## History

- 2026-12-01: written up from Case log `fail-play-check-2a72e9d4` (proved) by the diagnosing agent (#287).
- 2026-12-01: accepts nothing to play: #359's acceptance is that Soul Mate S01E71's visit is judged nothing to play, every Source blocked by its check (#360 counts the checked Sources per Source). (#362)
- 2026-12-01: proved fixed by the Drill-down 2026-12-01T045653Z-drill-down: Soul Mate S01E71 had nothing to play (every Source KaijuFlow looked at failed its check (2 of 2)), accepted by check-counts-sources-by-name's acceptance (evidence/01-soul-mate-s01e71). (Drill-down, #272)
