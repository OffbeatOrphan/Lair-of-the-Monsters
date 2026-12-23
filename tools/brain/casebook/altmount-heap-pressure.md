---
id: altmount-heap-pressure
title: AltMount warns its live heap is pressing on its Go memory limit; no play has been tied to it.
kind: slow play
step: import_wait
whose: unknown
status: open
match:
  - rules: 2
    sign: "slow play | first_byte ok | *most time in import_wait*"
confirm:
  - clue: altmount-heap-warning
    answer: yes
  - clue: import-wait-long
    answer: yes
fix: none yet
superseded: 0.9.0
seen:
  - check: 2026-11-20T223814Z-baseline-189
    title: no play tied to it
    date: 2026-11-20
  - check: 2026-11-23T183239Z-baseline-218
    title: no play tied to it
    date: 2026-11-23
---

## What the viewer saw

Nothing known: no play has been tied to it. A slow import is the harm it could do, so it is filed as a slow play.

## Signs

AltMount's log: "Live heap is pressing on the Go memory limit" (`live_mb=682 limit_mb=678`), in #189 and #218.

## Cause

Not known whether it does any harm.

## How it was proved

Not proved. The Clues it will need: AltMount warned about its heap during this play, and the import wait was long.

## Ruled out

Nothing tested and rejected yet.

## Fix

None yet.

## History

- 2026-11-24: converted from the casebook sweep (draft D7).
- 2026-11-24: its slow-play sign names the last step line, `first_byte ok` (was `slow play | import_wait ok | *`, which no fingerprint gives: a slow play's video came, so its last step line is `first_byte`; where the time went is the confirming test's to tell; review of #279).
- 2026-11-24: its slow-play sign is `slow play | first_byte ok | *most time in import_wait*` (rules 2): the step of the played Source that took the most time, `import_wait`, as rules 2's fingerprint gives it (review of #279, round 2).
- 2026-12-23: superseded by 0.9.0 (#1314): the cause was in AltMount v0.4.0, which 0.9.0 took out. A lead only for plays AltMount made.
