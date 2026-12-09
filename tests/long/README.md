# Long tests

A long test runs for hours, so it runs on the test machine, never in `npm run check` or on this laptop by itself (#773
point 6, #798): `tools/brain/kf-long-test <name> <commit>` runs `tests/long/<name>.test.ts` of that commit there
through `kf-remote-test`, and its output streams back here and is kept in `~/kaijuflow-notes/long-tests/`.
`kf-long-test` with no arguments lists them. Each needs no real key: fakes on loopback only.

| Long test | What it proves | How long |
|---|---|---|
| `video-proxy-4h-film` | A 4-hour film read at TV speed (1 MiB/s, in 64 MiB refills with a pause after each), over a link AltMount drops whenever it is left quiet, is never cut off (#770's grilling): the proxy's own numbers, nothing scaled down. Its scaled-down twin, seconds long, is in `tests/unit/video-proxy-reconnects.test.ts`. | 4 hours |

**A diagnosing agent's probe** that needs no real key and runs long (the 2026-12-08 probe of the TV's cut-off film ran 10
minutes at film speed against a fake AltMount) runs there too: `kf-long-test --probe <folder> <commit> -- <command>`
puts the folder's files into a throwaway commit on top of `<commit>`, as `probe/`, and runs the command in `probe/`.
Only its output comes back: a probe that writes files prints what matters.

## What stays on this laptop, and why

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
