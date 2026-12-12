Made up for the tests of Power Test's page (#884), `test_powerpage.py`: no real release, indexer, key or address. The lines have the shapes of two real checks of 2026-12-12 (a quick check and a drill-down), which stay in the private notes; the same tests read those with `POWERPAGE_RAW`.

- `2026-12-11T215000Z-quick-check`: Run 1, failed.
- `2026-12-11T222000Z-quick-check`: Run 2, cut off: its files just stop.
- `2026-12-11T235400Z-quick-check`: Run 3, over 00:00 in world time, which is 6 PM in US Central. `progress.log` gives times without a date. Two `search` lines have Docker's own time in their middle, where it cut them in two: one no longer reads as JSON, the other does, with the time inside a word.
- `2026-12-12T055930Z-drill-down`: Run 3 too, over midnight in US Central. It holds a step nobody named (`lamp_glow`) and a skipped copy whose line is used as proof; both carry `@KEY@`, `@LOGIN@` and `@ADDRESS@`, for which the test puts in a made-up key, login and web address (they would be found by the clean test if they stood here).
- `list.toml`: the made-up change, ticket 900.
