Four Drill-downs of #381 and #389 (Your Name before and after the new search ways; One Piece and Amélie after), for each title's searches in a check's report (#420, spec #425; `test_searches.py`). Each folder is cut from `~/kaijuflow-notes/brain-runs/<folder>/`, in a check folder's own layout so `searches.read_check` reads it as it reads a real one:

- `meta.json`, `raw.json` and `logs/standin.log` (and in the before run `logs/kaijuflow-test.log`): its own files, unchanged (`RECORD` lines name the indexer, the query and an NZB's short id; no key).
- `evidence/01-<title>/steps.jsonl`: only the `search` lines of the play's evidence folder's `steps.jsonl`, unchanged.
- `evidence/01-<title>/answers/<indexer>/<sha256>.meta.json`: the stand-in's stored search answers' meta files, unchanged (the request, status, content type and time). The NZBs are left out.
- `evidence/01-<title>/answers/<indexer>/<sha256>.body`: each search answer cut to its items' `<title>`s, in order. The cut drops every link, guid and attribute, which lead to the indexer; the items' count, which the queries table reads, is the answer's own.

Every file runs through `brainreport.scrub_text` unchanged.

| Folder | What it shows |
|---|---|
| `2026-12-01T221600Z-after-389-your-name` | Every search line was read whole: 168 distinct sure Sources (NinjaCentral 104, DrunkenSlug 64), where #418's floor said 159. `Twoje imie. 2016` and `Numele tau e ... 2016` answered 0 on both indexers, so they have no search line. |
| `2026-12-01T133757Z-before-381-your-name` | The query was `Your Name. 2017` (a cut grep read `q=Your`). NinjaCentral's `name:main` line is over 16 KiB and Docker split it (#419), so its `steps.jsonl` lacks it. This folder also keeps the run's `logs/kaijuflow-test.log`, unchanged (already scrubbed; only the stand-in's address and NZB links cut to the indexer's host), which holds that line split: read whole it brings NinjaCentral from 53 to 174 sure Sources. |
| `2026-12-01T221216Z-after-389-one-piece` | One Piece S23E24: ID queries with the season and episode, `S23E24`, a number counted straight through (`1179`) and season packs (`S23`, `S01`), on the main name and three other names. DrunkenSlug's `name:main:absolute` line is over 16 KiB (#419) and missing. |
| `2026-12-01T222223Z-after-389-amelie` | Amélie: KaijuFlow asks `Amelie 2001` and `Le Fabuleux Destin dAmelie Poulain 2001`, and its search line names the way `name:tmdb-original "Le Fabuleux Destin d'Amelie Poulain"`. |
