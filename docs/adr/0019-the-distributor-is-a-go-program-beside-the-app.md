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
