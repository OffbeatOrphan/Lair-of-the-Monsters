# The live page of a check: the contract

A check writes `live.jsonl` in its folder, one JSON object a line, only ever added to. The page is made from these lines alone: live while the check runs, and as the finished article once it ended. One function in the page, `apply(state, event)`, serves both.

## The parts
- `livepage.py serve <check folder> [--port 8492] [--open]`: 127.0.0.1 only, Python's standard library only. `GET /` the page, `GET /events` Server-Sent Events: every line so far, then each new line as it is written (the file looked at every 100 ms). `id:` is the line's number; `Last-Event-ID` resumes after it. It may start before the file exists. `--open` opens the page in the default browser. It ends itself 1 minute after the `end` line (the file's last), also with a page open, which keeps the results; a check that starts on the same folder link before that keeps it up. Without an `end` line it ends after an hour with nothing new.
- `livepage.py article <check folder> <out.html>`: the same page as one file with the lines inside it, no server, nothing loaded from elsewhere. `<`, U+2028 and U+2029 in the data are escaped.
- `page.html`: markup, styles and script in one file, no library, no build.
- `fake_check.py <folder> [--speed N] [--seed N]`: writes a whole made-up check, every event type and every ending in it.

## Every event
`n` (1, 2, ...), `t` (ISO UTC, ms), `type`. An unknown type or field is ignored. A text is data: set with textContent, never as HTML.

| type | fields |
|---|---|
| `check` | `kind` (`full check`, `quick check`), `version`, `planned` (videos), `plan_connections`, `gate_threshold`, `send_threshold` (only before 0.9.6: the pieces of the Gate's first check), `head_start` (optional boolean, default `true`; `false` labels the check `(no Head start)`), `distributor_settings` [{`key`, `label`, `value`, `default`}], `features` [{`id`, `name`, `what`}] |
| `stage` | `name` (`reset`, `titles`, `long film`, `distributor stopped`, `old list`, `ending`), `say` |
| `show` | a video's turn begins: `show` (its id), `title`, `kind`, `role` (`title`, `next episode`, `stopped early`, `long film`, `second film`, `distributor stopped`, `old list`) |
| `show_step` | `show`, `step` (`list`, `pause`, `press`, `video`, `watch`, `skip`, `done`), `ms` (for `pause`, the browse wait duration in ms, rendered as `Wait N s`), `sources` (with `list`), `planned_s` (optional, with `watch`, drives live countdown) |
| `conn_split` | optional, from Distributor `GET /v1/live`: `plan`, `open`, `busy`, `other`, `by_copy` [{`copy`, `label`, `count`, `playing`}] |
| `pieces` | optional, bucketed piece map (no Message-IDs): `copy`, `label`, `playing`, `total`, `checked`, `ahead`, `read`, `missing`, `play_bucket`, `ahead_bucket`, `play_pct`, `ahead_pct`, `buckets` (`0` unchecked, `1` checked, `2` ahead, `3` read/playing, `4` missing) |
| `buffer` | optional, live smoothness/speed sample: `show`, `buf_s`, `buf_after_s`, `buf_cap_s`, `read_mb_s`, `need_mb_s`, `ratio`, `pct`, `phase`, `state` (`smooth`, `dipping`, `buffering`), `watched_s`, `planned_s` |
| `seek` | optional, skip/seek lifecycle: `show`, `pct`, `label`, `state` (`started`, `resumed`, `froze`), `seek_s`, `verdict` (`instant`, `fast`, `slow`, `lagged`), `why` |
| `scene_phase` | optional, Scene 1 phase timer: `phase` (`baseline`, `contention`, `pause`, `resume`), `duration_s`, `third_in_s`, `browse_deltas` |
| `copy` | one copy Pulse Hunt tries: `show`, `copy` (its id), `rank` (the order tried), `name`, `indexer`, `step`, `state` (`now`, `ok`, `no`), `ms`, `why`, `yes` (pieces found, the gate's step). Steps in order: `nzb`, `health`, `gate`, `altmount` (shown as Reactor; id kept for older checks), `playing`. `gate` and `altmount` may overlap. When the `check` line has a `send_threshold`: `gate_send` in place of `gate`, and `gate_open` after `altmount`. A later line of the same copy and step replaces the earlier. |
| `show_end` | `show`, `result` (`right video`, `nothing to show`, `fail`), `why`, `list_ms`, `start_ms`, `watched_s`, `freezes` |
| `connections` | every second: `total` (counted from outside Kaiju), `open` (the Distributor's own count, or null) |
| `distributor` | `state` (`running`, `stopped by the check`, `back`, `crashed`), `ms` |
| `viewer` | browsing between or during videos: `say` |
| `feature` | `id`, `result` (`worked`, `failed`, `never came up`), `say`, `show` |
| `fail` | `show` or null, `say` |
| `indexers` | `rows` [{`name`, `searches`, `downloads`, `typical_ms`, `slowest_ms`}] |
| `end` | `verdict` (`pass`, `fail`, `no verdict`), `headline`, `seconds` |

## The page
- **Locked.** Every box has its place and size from the first paint, whatever the data: room for `planned` videos from the start, long names cut with the full name on hover and focus, tables with fixed columns and rows. Nothing is inserted above something already shown. A list longer than its box scrolls inside it and never moves the reader's own scroll. The measured layout shift over a whole check is 0.
- **At once.** An event is on the page within 250 ms of its line being written. No reload, no polling by the page. A lost connection says so in a reserved place and comes back by itself with nothing lost or doubled.
- **Pulse Hunt at work**, the main box: the video now, and its copies from the top down, each with its five steps, the gate's as `yes` of `gate_threshold` (six for a check from before 0.9.6, `gate_send` as `yes` of `send_threshold`), and why a copy was dropped. With two videos at once, both. Any finished video can be opened again by a click, and the page stays there until the reader goes back to live.
- Also: how far it is; connections over time with the plan as a line; the Yamata Reactor's 9 tuning settings (value and default, in a box of fixed height; a check from before 0.9.6 has 10); each feature's line (waiting, worked, failed, never came up); fails; every video; what the viewer did; indexers; at the end the verdict on top, in a place kept for it.
- Plain words for a reader who is no developer. Every state in words too, never colour alone. Times shown in 12-hour US Central. Light and dark; 1440 and 390 wide; no sideways scroll. Motion only where something is under way, none with reduced motion. No gradients, glows or emoji headings.
- With the `end` line the same page reads as an article: what this Version does, what was tested, every result, what was not tested.

## Tests
`test_livepage.py` (unittest): the server, resuming, the article, escaping of a title holding `</script>`. `livepage.browser.mjs`: Playwright, headless only, over a whole `fake_check.py` at both widths and in both themes: layout shift 0, boxes' positions and sizes the same at start, middle and end, 250 ms, a dropped connection, two videos at once, the article showing the same as the live page's end. Shots go to a folder that git ignores.
