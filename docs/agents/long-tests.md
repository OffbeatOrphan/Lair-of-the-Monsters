# Long tests

A long test (`tests/long/<name>.test.ts`) runs for hours, so it runs on the test machine, never in `npm run check` or on the Dell by itself (#773
point 6, #798); its output is kept in `~/kaijuflow-notes/long-tests/`. Each needs no real key: fakes on loopback only.

| Long test | What it proves | How long |
|---|---|---|
| None now | The one there was, `video-proxy-long-film`, went with the video proxy it tested (0.9.0, #1314). | |

**A diagnosing agent's probe** that needs no real key and runs long (the 2026-12-08 probe of the TV's cut-off film ran 10
minutes at film speed against a fake AltMount) runs on the test machine too. Only its output comes back: a probe that writes files prints what matters.

## What stays on the Dell, and why

Each of these needs a real key or the everyday Codename: Kaiju, which the test machine does not hold:

- **A Drill-down** (`brainrun.py drill`) and **a check**: they search the live indexers and play through AltMount from
  Usenet: an indexer's key and the provider's login.
- **A Stand-in replay of a title**: the Stand-in replays the kept indexer answers, but the play still goes through
  AltMount to Usenet: the provider's login.
- **A live Clue** (`clues.py`, from #284 and #287): a read-only look at Usenet or AltMount, or a search of the indexers
  through the Stand-in: the provider's login or an indexer's key. A Clue that reads only an evidence folder takes
  seconds, and needs no test machine.
- **A probe on the AltMount test copy** (as 2026-12-03's RAR4 and split-file probe): AltMount fetches from Usenet: the
  provider's login.
