---
id: multi-episode-files-cut-at-season-pack-filter
title: "The indexers gave the episode only inside multi-episode files, and Codename: Kaiju's season pack filter, which keeps only whole seasons, cut every one."
kind: nothing to play
step: search
whose: KaijuFlow
status: proved fixed
match:
  - rules: 3
    sign: "nothing to play | indexer_page ok | the list held no Source: <app>'s search kept <n> Source* and its filters kept none*"
confirm:
  - clue: episode-cut-inside-multi-episode-files
    answer: yes
fix: "#1104 (fix ticket filed by Diagnosis)"
seen:
  - check: 2026-12-18T064950Z-quick-check
    title: Tom & Jerry Kids Show S04E29
    play: evidence/05-tom-jerry-kids-show-s04e29
    date: 2026-12-18
    rules: 3
  - check: 2026-12-18T075239Z-drill-down
    title: Tom & Jerry Kids Show S04E29
    play: evidence/01-tom-jerry-kids-show-s04e29
    date: 2026-12-18
    rules: 3
---

## What the viewer saw

Nothing to play: the list held no Source for Tom & Jerry Kids Show S04E29 (1993-11-13).

## Signs

The fingerprint: `nothing to play | indexer_page ok | the list held no Source: <app>'s search kept <n> Sources and its filters kept none`

- Clue indexer-answer-names-episode, 2026-12-18T064950Z-quick-check: "6 items of the kept answers name Tom & Jerry Kids Show S04E29"
- Clue season-pack-search, 2026-12-18T064950Z-quick-check: "a page the play read holds one, so no more pages were asked"
- `logs/kaijuflow-test.log`, 2026-12-18T064950Z-quick-check: "📦 [DrunkenSlug] Season pack filter: 32 → 0 (removed 32 mismatches)"
- `logs/kaijuflow-test.log`, 2026-12-18T064950Z-quick-check: "✂️  Tom..Jerry.Kids.Show.1990.S04.1080p.AMZN.UPSCALE.WEB.AAC.2.0.H.265-tokar86a"
- `steps.jsonl`, 2026-12-18T064950Z-quick-check: ""strict_alone": "nothing", "kept": 1, "sure": 0, "maybe": 1"
- `steps.jsonl`, 2026-12-18T064950Z-quick-check: ""step": "list_filter", "ms": 0, "ok": true, "t": "2026-12-18T06:50:30.926Z", "ref": "tt0198254:4:29", "results": 0, "kept": 0"

## Cause

The episode is posted inside three-episode files (Tom.and.Jerry.Kids.Show.S04E28E29E30..., and 'S04E28-E30' on DrunkenSlug) and in a season 4 pack named Tom..Jerry.Kids.Show.1990.S04. The play's own season search got the three-episode files from altHUB, NZBGeek and DrunkenSlug, and the season pack from DrunkenSlug alone (its search `Tom & Jerry Kids Show S04`). The season pack filter (titleContainsSeasonPack) keeps only a release of the whole season, so it cut every three-episode file; the name rule (nameKeeps) does not read 'Tom..Jerry' as Tom & Jerry or Tom and Jerry, so it cut the season pack; and no episode search finds S04E29 inside S04E28E29E30. The one Source the search kept was another show's (The Tom and Jerry Show S04E29), dropped at the list. Fix in Codename: Kaiju, two parts:

- Keep a multi-episode release from the pack search when its run of episodes holds the drawn one. `buildEpisodePattern` matches `S04E28E29E30` for E29 but not the range form `S04E28-E30`; Search Flow's `strictMatch` reads both. The Play-time check (`whyReleaseLacksEpisode`) blocks a file named `S04E28-E30`, on purpose: AltMount reads only the two ends of a range. So a Source in that form still fails at play unless that changes too. `tagSeasonPack` divides a release's size by the season's episodes, which is wrong for a three-episode file.
- Let the name rule read a dropped '&' between words (`Tom..Jerry`). The recipe does not test this part.

## How it was proved

The confirming test is a recipe of Clues: episode-cut-inside-multi-episode-files answers yes. It passed on 2026-12-18T064950Z-quick-check (check), 2026-12-18T075239Z-drill-down (repeat). Proved: it was repeated at will (2026-12-18T075239Z-drill-down).
Written up from Case log `nothing-to-play-indexer-page-1ee0d82c` (the notes repo, `diagnosis/cases/nothing-to-play-indexer-page-1ee0d82c/`), cause 3.
Written up from Case log `nothing-to-play-indexer-page-690a4354` too, merged into that one: the History of `nothing-to-play-indexer-page-1ee0d82c` has its numbers and the new ones.
Its Case log holds 2 other causes under the same fingerprint, each told apart by its own recipe: Codename: Kaiju's movie search misses a film posted with no year, no IMDb id and in TV > Anime (5070) (occurrences 1, 2, Casebook entry `film-posted-yearless-as-anime`); Neither indexer holds the drawn episode, under any name or number that was asked, so the list is empty (occurrences 41, 43, 44, 45, 47, 52, 53, 55, 56, 62, 63, 64, 65, 66, 67, 68, 69, 73, 74, 75).

## Ruled out

- (the indexers'; the known cause 2) For occurrence 71 too, no indexer holds Tom & Jerry Kids Show S04E29 under any name, so nothing to play is right: what the searches found are other episodes and other shows (The Tom and Jerry Show, Tom und Jerry Kids Show S01).: refuted (Three indexers' answers to the play's own season search hold the episode: altHUB's, NZBGeek's and DrunkenSlug's S04E28E29E30, and DrunkenSlug's S04E28-E30. indexer-answer-names-episode answers yes on six items, so occurrence 71 is not under cause 2 (whose recipe wants no).; Case log `nothing-to-play-indexer-page-1ee0d82c`, hypothesis 41).
- (the test machine's; the known lead recording-missing-requests) For occurrence 71 the Stand-in had no answer for some of the play's requests, so a search came back empty and hid the episode.: refuted (All 25 lines of the Stand-in's log for the play are RECORD lines with status 200: no request went unanswered, and the answers that held the episode were recorded in full (the S04 searches, 18947 to 58556 bytes).; Case log `nothing-to-play-indexer-page-1ee0d82c`, hypothesis 42).
- (Codename: Kaiju's, what changed: the commit, 9f9f2825 to 1945b0b1, the #1043 branch) The new commit lost a search or a Source that would have found occurrence 71's episode.: refuted (The title's main name is in Latin letters, so #1043 (which changes only a title with no main name, or one in another script) does not touch it. The two filters that cut the releases are older than the last check that passed: titleContainsSeasonPack's whole-season rule (src/parsers/titleMatching.ts) dates from 2026-11-07 and the pack search's name filter from 2026-11-24 (git blame); the episode is a rare one drawn new this check, not a title that played before.; Case log `nothing-to-play-indexer-page-1ee0d82c`, hypothesis 43).
- looked like posted-under-native-name (`nothing to play | * | *`); its confirming test: ruled out: posted-under-native-name answered no (wanted yes) (Case log `nothing-to-play-indexer-page-1ee0d82c`).
- 2026-12-18, 2026-12-18T113558Z-quick-check, Diepe Waters S03E138 (evidence/04-diepe-waters-s03e138): matched `nothing to play | indexer_page ok | the list held no Source: <app>'s search kept <n> Source* and its filters kept none*` (rules 3), but its confirming test said no: episode-cut-inside-multi-episode-files answered no (wanted yes). (Diagnosis, #283)
- 2026-12-20, 2026-12-20T173255Z-quick-check, HANAKAPPA S01E62 (evidence/04-hanakappa-s01e62): matched `nothing to play | indexer_page ok | the list held no Source: <app>'s search kept <n> Source* and its filters kept none*` (rules 3), but its confirming test said no: episode-cut-inside-multi-episode-files answered no (wanted yes). (Diagnosis, #283)
- 2026-12-30, 2026-12-30T183032Z-quick-check, Egoli: Place of Gold S07E320 (evidence/04-egoli-place-of-gold-s07e320): matched `nothing to play | indexer_page ok | the list held no Source: <app>'s search kept <n> Source* and its filters kept none*` (rules 3), but its confirming test said no: episode-cut-inside-multi-episode-files answered no (wanted yes). (Diagnosis, #283)

## Fix

PR #1109 (#1104): a season's search also keeps a file of several episodes that holds the asked one, sized by its own episodes, and the name rule reads a dropped `&` (`Tom..Jerry`). Left as it was: a video file itself named `S04E28-E30` is still refused for S04E29, as AltMount reads only a range's two ends.

## History

- 2026-12-18: written up from Case log `nothing-to-play-indexer-page-1ee0d82c` (proved) by the diagnosing agent (#287).
- 2026-12-18: the review of #1100 replaced the recipe (indexer-answer-names-episode and season-pack-search, which the Case log still names): it said only that an indexer gave the episode, not which filter cut it.
- 2026-12-18: fix ticket #1104 filed by Diagnosis, proved in 2026-12-18T075239Z-drill-down, Tom & Jerry Kids Show S04E29 (evidence/01-tom-jerry-kids-show-s04e29). (Diagnosis, #288)
- 2026-12-18: proved fixed by the Drill-down 2026-12-18T113857Z-drill-down: Tom & Jerry Kids Show S04E29 played with no failure (evidence/01-tom-jerry-kids-show-s04e29). (Drill-down, #272)
