---
id: episode-not-on-indexers-namesake-packs
title: No indexer holds the episode. The only Sources are a namesake show's season packs, and the pack check rightly blocks them, so there is nothing to play.
kind: nothing to play
step: search
whose: indexer
status: open
match:
  - rules: 3
    sign: nothing to play | indexer_page ok | every Source <app> looked at failed its check (<n> of <n>)
confirm:
  - clue: indexer-answer-names-episode
    answer: no
  - clue: short-name-episode-search
    answer: no
  - clue: posted-under-native-name
    answer: no
fix: "workaround: none; nothing to play is the right outcome when no indexer holds the episode, and #346's pack check blocks the namesake's packs as it should"
seen:
  - check: 2026-12-03T184203Z-full-check
    title: Doctors S01E35
    play: evidence/01-doctors-s01e35
    date: 2026-12-03
    rules: 2
  - check: 2026-12-03T194940Z-drill-down
    title: Doctors S01E35
    play: evidence/01-doctors-s01e35
    date: 2026-12-03
    rules: 2
---

## What the viewer saw

Nothing to play for Doctors S01E35: every Source KaijuFlow looked at (3 of 3) failed its check.

## Signs

The fingerprint: `nothing to play | indexer_page ok | every Source <app> looked at failed its check (<n> of <n>)` (rules 3: the app named either way, `KaijuFlow` before #718's rename, `Codename: Kaiju` since)

- Clue pack-lacks-episode, 2026-12-03T184203Z-full-check: "No file of the pack is S01E35: its files name S01E01 to S01E10"
- `steps.jsonl`, 2026-12-03T184203Z-full-check: ""way": "id:imdb", "asked": ["imdb"], "count": 0, "kept": 0"
- `logs/kaijuflow-test.log`, 2026-12-03T184203Z-full-check: "Remake detected for "Doctors": 2000, 2024"
- `nzbs/Doctors.S01.1080p.JIO.WEB-DL.DDP5.1.H.264-Spidey.nzb`, 2026-12-03T184203Z-full-check: "Doctors.S01E01.Meeting.with.the.enemy.1080p.JIO.WEB-DL.DDP5.1.H.264-Spidey.mkv"

## Cause

Neither indexer holds Doctors (2000) S01E35, and every ID search found nothing. The season name search found only 'Doctors.S01' packs of the 2024 namesake, 10 episodes each. #346's pack check blocked every one, because no file in them is S01E35. KaijuFlow behaved as designed. The content is not on the indexers.

## How it was proved

Suspected only: no confirming test has run on it. Doctors S01E35 was looked into by hand: no item in the play's 17 kept indexer answers names the episode (Ruled out, below), and the Drill-down 2026-12-03T194940Z-drill-down ended the same way. Its Clue, `indexer-answer-names-episode`, reads those answers: does one name the episode (built in #829, after this case). Its fixture (`fixtures/2026-12-03-full-check-cases/01-doctors-s01e35`) keeps none of them, so the Clue can't tell there. The recipe also needs the live searches by its short and native names to find nothing (#843). The first recipe (pack-lacks-episode yes, check-passed-episode-not-in-pack no) was taken out: it reads only the Sources KaijuFlow tried, so a search that missed the episode would have passed it too.
Written up from Case log `nothing-to-play-indexer-page-7dacef7b` (the notes repo, `diagnosis/cases/nothing-to-play-indexer-page-7dacef7b/`).

## Ruled out

- (KaijuFlow's, a new cause) The episode is on the indexers under a name Search Flow did not ask for, such as its air date (Doctors.2000.05.11), a longer show name, or a date-numbered post. Search Flow missed it, and the packs were all that was left.: refuted (The play's 17 indexer answers include the two bare-name searches (NinjaCentral 95 items, DrunkenSlug 105) and NinjaCentral's 'Doctors S01' search. No item title in them names E35, 2000.05.11 or 2000 05 11: the only 'e35' text is inside guid and sha1 hashes. So no episode-35 post was dropped by Search Flow. What is left open (the confound): an air-date post not tagged with the show's ids, which only a q=Doctors 2000.05.11 search would find.; Case log `nothing-to-play-indexer-page-7dacef7b`, hypothesis 2).
- (the test machine's; known lead recording-missing-requests) The stand-in had no recording for some of the play's indexer requests, so a search came back empty or short and hid the right Source.: refuted (standin.log holds 17 RECORD lines and not one MISS. The ID searches were recorded and came back empty from the indexers themselves.; Case log `nothing-to-play-indexer-page-7dacef7b`, hypothesis 3).
- looked like posted-under-native-name (`nothing to play | * | *`); its confirming test: ruled out: posted-under-native-name answered no (wanted yes) (Case log `nothing-to-play-indexer-page-7dacef7b`).

## Fix

An indexer's cause gets a workaround, no ticket. There is none to give: the indexers hold no copy of Doctors (2000) S01E35, and nothing to play is the right answer. KaijuFlow did what #346 asks of it: it blocked the namesake's packs (the outcome `yearless-pack-of-another-show` accepts). A later occurrence would only be a fail if an indexer then held the episode and KaijuFlow missed it.

## History

- 2026-12-03: written up from Case log `nothing-to-play-indexer-page-7dacef7b` (probable) by the diagnosing agent (#287).
- 2026-12-03: proved by the Drill-down 2026-12-03T194940Z-drill-down, added to the Case log with `case repeat`.
- 2026-12-06: its confirming recipe taken out on the owner's yes (the Beta retro, #595), so a look-alike is suspected, never found.
- 2026-12-09: the sign names the app `<app>` (rules 3, which read `KaijuFlow` and `Codename: Kaiju` as one), so it fits the check's words before #718's rename (`every Source KaijuFlow looked at`) and since (`every Source Codename: Kaiju looked at`) (#830).
- 2026-12-10: its recipe's Clue `indexer-answer-names-episode` built (#829). The owner went with the recommendation (#843): the recipe also needs the live searches by the show's TVDB short name and its native name to find nothing, so a show posted only under another name is never called the indexers'. It proves a case only after a check whose live searches ran.
- 2026-12-11: its Clue `indexer-answer-names-episode` no longer takes a namesake's episode (`Casualty.1900s.S01E02`) for one that may be the drawn show's, can't tell when an item could be the episode or a pack holding it in a way the title rule does not read (`Show.S01-05`, `Show.S0302`), and counts a season search read only in part as read once the live Clue `season-pack-search` read the rest and answered no (#868).
