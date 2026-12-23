---
id: martian-refused-2026-11-09
title: A Martian release was refused by AltMount on 2026-11-09, and why was not recorded.
kind: check miss
step: import_wait
whose: unknown
status: open
match:
  - rules: 1
    sign: "check miss | import_wait not ok | *all files failed validation*"
confirm: none (no evidence kept)
fix: none yet
superseded: 0.9.0
seen:
  - check: 2026-11-09 runs (logs lost)
    title: The Martian
    date: 2026-11-09
---

## What the viewer saw

Nothing known: it was not a top pick.

## Signs

AltMount: "all files failed validation".

## Cause

Not known; why was not recorded.

## How it was proved

Not proved. The logs are lost, so there is no confirming test.

## Ruled out

Nothing tested and rejected yet.

## Fix

None yet.

## History

- 2026-11-24: converted from the casebook sweep (draft D6).
- 2026-12-23: superseded by 0.9.0 (#1314): the cause was in AltMount v0.4.0, which 0.9.0 took out. A lead only for plays AltMount made.
