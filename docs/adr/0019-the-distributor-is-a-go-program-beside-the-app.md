# The Distributor is a Go program in the app's container

Between AltMount and the Usenet provider stands the Distributor, a Go program Codename: Kaiju starts, stops and steers. AltMount and Codename: Kaiju's own checks ask it for articles; it holds the one pool of connections to the provider, never more than the plan allows, and serves playback first. It also holds the gate: it looks at a sample of a copy's pieces, and lets AltMount have the first ones only once enough of them are there. Decided by the owner in the grilling of #913 (the map is #916), with Go and the gate in Go on 2026-12-16. The contract is `distributor/README.md`.

## Why

Two pools of connections, AltMount's and the checks', each had to stay under a fixed part of the plan, so a check could not use what playback left free and playback could not take it back. A check of 3 pieces let copies through that failed while playing; one of 750 is only quick enough when it shares the whole plan. And AltMount v0.4.0 has habits a copy can die of (it takes 2 s of silence for a lost article): a program between them can answer around those without changing AltMount.

Go, with nothing but its standard library, because the program moves every byte of every film, over many connections at once, beside an app in Node that must not be held up. Choosing copies, cleaning the NZB and marking copies dead stay in TypeScript, where the rest of the hunt is. Changing AltMount itself was turned down: its fixes would then come only through Codename: Kaiju.

## Consequences

- It runs only where Codename: Kaiju sets AltMount up itself (`ALTMOUNT_BUILT_IN`) or `KAIJU_DISTRIBUTOR_HOST` is set, and the image holds it. Everywhere else the app works as before.
- AltMount is given the Distributor's address in place of the provider's. Without the Distributor it reaches nothing, so Codename: Kaiju starts it again when it stops.
- Its numbers are settings in the app, with the values the tests ended on.
- An exam on GitHub runs it with the real, pinned AltMount; moving the pin means passing it.

**Amended 2026-12-22** (spec #1313, #1314, the owner's decision). From 0.9.0 the Distributor (in the app: the Yamata Reactor) is a Rust program, `/app/kaiju-distributor`, built from `distributor/` as one file that needs no library of the system's, on parts of InfiniDysk kept in the repo (`distributor/VENDORED.md`). It replaces both the Go program and AltMount: it no longer stands between AltMount and the provider, but fetches the pieces, puts the film together and serves it to the app (ADR 0001). Its contract is `distributor/CONTRACT.md`. What stands: the app starts, stops and steers it, it holds the one pool of connections, never more than the plan allows, playback comes first, and its numbers are settings in the app. Choosing copies and marking them dead stay in TypeScript.

No longer true of the above: that it is in Go, that it runs only where the app sets AltMount up, that AltMount is given its address, and that an exam runs it with the pinned AltMount. With AltMount gone, fixes to any part of playback come through Codename: Kaiju's own Versions.

**Amended 2026-12-30** (spec #1422, #1425, #1388). From 0.9.6 the gate is one step. It used to ask for 300 pieces, wait for every answer and only then ask for the rest of 750, because AltMount was given the copy's first pieces at that point; with AltMount gone the stop did nothing but let one late answer hold up all the others. Now it asks for all of them in one run, with the default lowered from 750 to 300 pieces (still tunable from 300 to 2000 in the app's settings), and one missing piece still refuses the copy. The limit for a copy that is too slow (`slow_copy_sec`), once for the first step alone, covers the whole gate for a copy a viewer waits for. The setting `send_threshold` is gone; a saved one is ignored, and a save drops it, so that 0.9.5 finds settings it takes and fills in its own 300. The log has one step line, `gate`, in place of `gate_send` and `gate_open`.
