---
id: long-film-played-line-judged-for-second-film
title: The check judged the long film's played line as the second film's, so a right play failed as the wrong title
kind: wrong title
step: played
whose: test-only
status: open
match:
  - rules: 3
    sign: "wrong title | * | the wrong title played: <release> (the name \"<title>\" is not in it)"
confirm:
  - clue: played-line-of-another-title
    answer: yes
  - clue: own-played-line-names-title
    answer: yes
fix: none yet
seen:
  - check: 2026-12-19T052615Z-full-check
    title: Tenet
    play: evidence/18-tenet
    date: 2026-12-19
    rules: 3
---

## What the viewer saw

Nothing went wrong for the viewer: Tenet, the Stress & lag scene's second film, played its own copy (Tenet.2020.UHD.BluRay.2160p.DTS-HD.MA.5.1.DV.HEVC.HYBRID.REMUX-FraMeSToR). The check failed it as 'the wrong title played: Avatar.Fire.And.Ash…'.

## Signs

The sign: `wrong title | * | the wrong title played: <release> (the name "<title>" is not in it)`: any step part. The play's last step line is whatever ended last in the visit (here a blocked backup's `play_check`; without it, `first_byte ok`), so a repeat may carry another one.

- `steps.jsonl`, 2026-12-19T052615Z-full-check: the line the check judged, Avatar's: "{"step": "played", "source": "altHUB", "ms": 0, "ok": true, "t": "2026-12-19T05:43:24.689Z", "title": "Avatar.Fire.And.Ash.2025.2160p.UHD.BluRay.REMUX.DV.P7.HDR.MULTi-Ben.The.Men""

- Clue played-line-of-another-title, 2026-12-19T052615Z-full-check: "Lobby: cached resolve served (sk=profile-03d221:movie:tt1757678::)"
- `logs/kaijuflow-test.log`, 2026-12-19T052615Z-full-check: "▶️ Lobby: serving the Play entry's result for profile-03d221:movie:tt6723592::"
- `logs/kaijuflow-test.log`, 2026-12-19T052615Z-full-check: "2026-12-19T05:43:24.689944590Z ▶️ Lobby: cached resolve served (sk=profile-03d221:movie:tt1757678::)"
- `steps.jsonl`, 2026-12-19T052615Z-full-check: ""t": "2026-12-19T05:43:42.983Z", "title": "Tenet.2020.UHD.BluRay.2160p.DTS-HD.MA.5.1.DV.HEVC.HYBRID.REMUX-FraMeSToR""

## Cause

While the scene's long film, Avatar: Fire and Ash, kept playing, its player asked again about every 15 s, and Codename: Kaiju wrote a Lobby line with Avatar's session key and a played line, which names no title's id, each time. One came at 05:43:24.689, 0.45 s before the Tenet visit began, inside the 1 s the check reads before a visit (brainrun.collect_check_visit). quickcheck.visit_steps leaves out another title's played line only when that title had a play_check line in the window (#1006), and Avatar's checks were long done, so the line was kept, and judge took the visit's first played line, Avatar's, as what Tenet played. Fix in the check: tie each played line to its title (by the Lobby line's session key, or by a title id Codename: Kaiju writes on the played line) before judging.

## How it was proved

The confirming test is a recipe of two Clues: played-line-of-another-title answers yes (the line the check judged was written just after another title's Lobby line) and own-played-line-names-title answers yes (this title's own played line names the drawn title). The second keeps a real wrong title of Codename: Kaiju's off the check: without it, a long film's line judged first would blame the check even when the second film itself played the wrong title (review of #1173). Both passed on 2026-12-19T052615Z-full-check (check). Probable, not proved: it was not repeated at will. A Drill-down plays the title alone, so it cannot repeat this; only a full check's Stress & lag scene, with its overlapping second film, can (the owner's go each time).
Written up from Case log `wrong-title-play-check-38473c17` (the notes repo, `diagnosis/cases/wrong-title-play-check-38473c17/`).

## Ruled out

- (Codename: Kaiju's, step played) Codename: Kaiju served Avatar's video to the press of Tenet's Pulse Hunt: the Lobby's cached resolve crossed sessions, and the second film's player got the long film's stream.: refuted (The Lobby served Tenet's press under Tenet's own session key, and the played line right after it names Tenet's FraMeSToR copy (observation 3). Every Avatar played line in the visit follows a Lobby line with Avatar's key (tt1757678), Tenet's with Tenet's (tt6723592); none crosses.; Case log `wrong-title-play-check-38473c17`, hypothesis 2).
- (Codename: Kaiju's, what changed: commit 2e645d15 to 2367eea4, the 0.5.0 renames) A change since the last check that passed makes Codename: Kaiju write a played line for every repeat request of a video, so a long-running video's lines now land in another title's window.: refuted (Between the last passing check's commit and this one, streamHandler.showingPlayed and logLobbyServe changed only by the 0.5.0 rename (git log -L of src/play/streamHandler.ts). The full check of 2026-12-10 already wrote a played line after its repeat Lobby lines (97 of them). What is new is the scene that keeps one video playing through another title's visit (#1009).; Case log `wrong-title-play-check-38473c17`, hypothesis 3).

## Fix

None yet. A test-only cause gets a workaround, no ticket, unless the owner decides on one. The check's fix would tie each played line to its title before judging: by the Lobby line's session key in quickcheck.visit_steps, or by a title id Codename: Kaiju writes on the played line (ADR 0015 leans that way); which one is the owner's call. Workaround until then: when a second film of the Stress & lag scene fails as the wrong title, read this entry's two Clues; the long film's repeat lines come every 15 to 20 s, so most second-film visits hold one before the film's own.

## History

- 2026-12-19: written up from Case log `wrong-title-play-check-38473c17` (probable) by the diagnosing agent (#287).
- 2026-12-19: the Spec and Standards reviews of #1173: own-played-line-names-title joins the recipe, so a real wrong title of the second film is not put on the check; the sign's step is `*`; the proof says why no Drill-down repeats it; the Fix names the choice; two words as the GLOSSARY has them. The Case log's conclusion keeps its first recipe until a concluded recipe can be tightened (#1170).
