---
id: unscramble-read-cause-unknown
title: Why Unscramble's first-article reads fail is not known.
kind: regeneration
step: unscramble
whose: unknown
status: open
match:
  - rules: 1
    sign: "check miss | import_wait not ok | *all files failed validation*"
  - rules: 1
    sign: "regeneration | import_wait not ok | *all files failed validation*"
confirm:
  - clue: unscramble-read-error
    answer: yes
  - clue: provider-read-failed
    answer: yes
fix: none yet
superseded: 0.9.0
seen:
  - check: 2026-11-21T050927Z-baseline-218-wifi
    title: The Witcher S01E01
    date: 2026-11-21
  - check: 2026-11-23T183239Z-baseline-218
    title: The Witcher S01E01
    date: 2026-11-23
  - check: 2026-11-23T190950Z-grouped-219
    title: The Witcher S01E01
    date: 2026-11-23
---

## What the viewer saw

The fallbacks of [unscramble-read-error](unscramble-read-error.md): this entry is the open part of that cause.

## Signs

KaijuFlow's `unscramble` step ends `read-error`. Before #403 the line gave no NNTP error; since #403, with the dev switch on, its `why` names the part, the provider and the answer or the error (`<hash>.57: Newshosting: getaddrinfo EAI_AGAIN <host>`). Seen in #218's stopped try, #218's re-run and #219, none in #250.

## Cause

Not known. Suspected: connection trouble on Newshosting while the same Walk's checks read.

## How it was proved

Not proved. The chain after the read-error is proved ([unscramble-read-error](unscramble-read-error.md)); the read-error itself is not. The confirming test it will need: the `unscramble` step ended `read-error`, and the news server's answer to the failed read was an error. That second Clue needs the NNTP error of the failed read, which KaijuFlow records since #403 (`why` on the `unscramble` step line, the fact #404 asked for): the Clue `provider-read-failed` is still to be built.

## Ruled out

KaijuFlow going over its own connection cap (#245's first test).

## Fix

None yet. [unscramble-read-error](unscramble-read-error.md)'s fix (#245) keeps such a Source from being uploaded, but not the read from failing. #403 does not fix the reads either: it records how each one failed. #411 takes the reads out of the Play-time check again and has each of Unscramble's readers keep its connection from part to part, so far fewer connections are opened; whether that ends these read-errors is not known (History, 2026-12-01, #411).

## History

- 2026-11-24: converted from the casebook sweep (draft D1).
- 2026-11-24: a `check miss` sign added (#283): the Source passed its Play-time check before AltMount refused it, so Diagnosis fingerprints the failure as a check miss when the play still ended in video (a fallback that hides a check miss, README "Not signs").
- 2026-12-01: #403 records the failed read (`why` on the `unscramble` step line, dev switch on) and moves the first-article reads into the Play-time check. Pan's Labyrinth's 4K4U set (check `2026-12-01T133841Z-before-381-pans-labyrinth`, Case log `check-miss-unscramble-4195e7e9`) ended `read-error` twice although all 133 of its first articles read intact 13 minutes later: not a missing article. The cause stays open.
- 2026-12-01: #411 found a lead, not proved. While the same Walk's checks hold connections, Unscramble's readers outnumber the slots left, and a connection given back while anyone waits for one is closed (`nntpConnection.ts`), so every part's read opened a new connection, with its DNS lookup and login (138 reads on 138 connections in the scrambled-set suite); #245's retry, with the Walk's checks stopped, has the cap to itself and opens few. A new connection's DNS lookup failed in both of Pan's Labyrinth's runs while first articles were read (`getaddrinfo EAI_AGAIN news.newshosting.com`: the 7z check's header read at 13:38:58 in `2026-12-01T133841Z-before-381-pans-labyrinth`, its STATs at 15:23:00 in `2026-12-01T152238Z-drill-down`). #411 has each reader keep its connection; the next `read-error`'s `why` will show whether its reads fail on new connections.
- 2026-12-23: superseded by 0.9.0 (#1314): the cause was in Unscramble, which 0.9.0 took out; the Yamata Reactor puts a Scrambled RAR set (RAR4 and RAR5) in order by its volumes' own headers. A lead only for plays AltMount made.
