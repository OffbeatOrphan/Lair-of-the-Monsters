# Brain tools: test copies and the 1338 container

The test copies of the one setup and the 1338 test container. Back to the [runbook](../RUNBOOK.md) or the [index](../README.md).

## Test copies of the one setup (spec #58, #187)

`compose.test.yaml` holds the test copies a check plays (#185): KaijuFlow, and its AltMount, which only a check of a Version up to 0.8.0 starts (`testbed.check_sides`, #1314). They have their own compose project `kaijuflow-test` (own container names, own network `kaijuflow-test-net`, own config folders), so no compose command on it can reach a live container:

| Service | Container | Port | Role |
|---|---|---|---|
| `kaijuflow` | `kaijuflow-test` | 1338 | Codename: Kaiju, with its Yamata Reactor |
| `altmount-kf` | `altmount-kf-test` | 8087 | AltMount, for a Version up to 0.8.0 |

The test copies of the runs before #185 (`uu-test`, `nzbdav-test`, `altmount-addon-test`, with their config folders `uu/config/`, `nzbdav/config/`, `altmount-addon/config/`) stay stopped and on disk, kept, not deleted; since #187 neither `compose.test.yaml` nor `testbed.py` sets them up, resets or reads them. Their compose entries are in git history (`compose.test.yaml` before #187).

All config folders, with secrets, are in `~/kaijuflow-test/` (`TEST_DIR`, outside the repo): `config/` (KaijuFlow), `altmount-kf/config/`, `templates/` (the clean state a reset restores) and `.env` (`JWT_SECRET`, `TEST_DIR`, `HOST_IP`: this machine's LAN IP). KaijuFlow's indexer URLs point at the stand-in (`http://host.docker.internal:1340/<slug>/api`, ticket #59); the test copy of AltMount has its indexers switched off (#302). Settings per copy: `python3 -I tools/brain/testbed.py settings` (the hand-written `SETTINGS.md` was lost with the old machine). `python3 -I tools/brain/testbed.py apply <copy>` writes the expected settings into one copy, its config backed up into `backups/` first ([formats.md](formats.md#expected-settings-expected-settingsjson); [runbook](../RUNBOOK.md#before-a-check) step 2).

Recipe (from the repo root; `testbed.py` runs every Docker command through the test project and refuses any other service):

1. Rebuild KaijuFlow's image from the commit under test: `docker build -t kaijuflow:test .`
2. Start: `python3 -I tools/brain/testbed.py up` (both) or `... up kaijuflow` (named services). Wait until `status` shows them healthy.
3. Cold reset (a check does it by itself): `python3 -I tools/brain/testbed.py reset` (Codename: Kaiju alone) or `... reset altmount-kf kaijuflow` (both). It stops each copy, restores it from `templates/` (AltMount's database, metadata, `.nzbs` and segment cache, Codename: Kaiju's health/dead caches, stats, `indexer-state.json` and `nzb-cache/`, so a Cooldown, a day's count or a kept NZB never reaches the next check), starts it again and runs the emptiness check. Settings, logins and users are kept. Exit code 0 and the line `EMPTY: ...` mean every checked Backend holds no imported item.
4. Emptiness check alone: `python3 -I tools/brain/testbed.py check [side ...]` (database tables, the Backend's own API/WebDAV listing, leftover files, cache files). Exit 1 and `NOT EMPTY: ...` lines otherwise.
5. Stop when done: `python3 -I tools/brain/testbed.py stop`. `status` lists the test containers.

Never start a stopped test copy of before #185 beside them ([Connection caps](rules.md#connection-caps); `testbed.py settings` prints the connection budget). Tests of the scripts (no Docker): `python3 -I -m unittest discover -s tools/brain -p 'test_<name>.py'`; GitHub runs them all (`npm run check:brain`).

## Indexers (#302)

One command adds, switches and removes an indexer in the test setup, so no file is edited by hand. Agents may run it (a brain tool, allowed by the guard). Stop the test copies first (`testbed.py stop`), as for `apply`, and start them after (`testbed.py up`), so a running copy does not write over the change.

- `python3 -I tools/brain/testbed.py indexer add <slug> --stash <entry> --searches <n a day> --downloads <n a day> [--drop o] [--reset rolling-24h|HH:MM] [--timezone ZONE] [--name NAME]`: reads the indexer's key and address from the owner's stash entry (the `API key:` and `API URL:` lines; part of the name is enough, as with `stash get`), and writes its whole entry into the key file (`<test dir>/indexers.json`, readable only by the owner): address (without `/api`), key, `"enabled": true`, the stand-in's dropped parameters (`--drop`, once per parameter: DrunkenSlug's `o`, #73), and the daily limits the allowance reads (`search_per_day`, `download_per_day`, `reset`, `timezone`). KaijuFlow's config gets an entry pointing at the stand-in (`http://host.docker.internal:1340/<slug>/api`, a placeholder key; pages and timeout copied from its first indexer), or its entry is switched on. Run it again to change an indexer's key or limits.
- `indexer on|off <slug>`: switches it in both the key file and KaijuFlow's config. `indexer remove <slug>`: takes it out of both.
- `indexer pace <slug> <seconds>`: in a check, the stand-in asks this indexer one request at a time (searches and NZB files alike, in the order they came), with that many seconds of rest after each answer (0 to 60); for an indexer that refuses a quick run of requests. `0` takes it away. It is `pace_s` in its key file entry, and `indexer add` run again keeps it. Setting a pace warns when the indexer already has burst, requests per minute or "most at once" in Codename: Kaiju's Rate limits, and the preflight refuses a check while both are set so no indexer is slowed twice.
- `indexer list`: each indexer's switches, limits and pace.

Every change backs each file it changes up into `<test dir>/backups/` first, writes nothing when the command cannot be done (one sentence says why), and prints only names, switches, limits and paces, never a key or an address. Every change also switches the test copy of AltMount's indexers off (only its `stremio.indexers.newsnab[n].enabled` lines; once they are off, nothing more): KaijuFlow searches and AltMount only streams, and the preflight reads KaijuFlow's indexers only.

**The key file's limits** (#302). Each indexer's daily limits sit in its entry of the key file, beside its address and key; `indexer add` writes them. Example: `tools/brain/indexers.example.json`.

- `search_per_day`: the daily limit of search (API) requests. `download_per_day`: the daily limit of NZB downloads. Whole numbers.
- `reset`: `"rolling-24h"` (the last 24 hours count: the safe reading when an indexer's reply carries no usage fields and its reset is not confirmed) or a clock time such as `"04:00"`, read in UTC unless the entry also has `"timezone": "Europe/Berlin"`.
- The name is matched to the stand-in's indexer name and the copies' names ignoring case, spaces and dashes.

**`python3 -I tools/brain/brainrun.py usage [--key-file PATH] [--test-dir DIR] [--runs-root DIR]`** prints, per indexer, `Used`, `Limit` and `Left` for searches and for downloads since the indexer's last reset, the numbers the preflight's allowance check holds a check to ([The allowance](rules.md#the-allowance)). Used counts the stand-in's real requests in the check folders (`RECORD` and `ERROR` lines of each `logs/standin.log`; `api` is a search, `nzb` a download) and the preflight's searches in `preflight-searches.log` (and `caps-pings.log`, from when it sent a caps request); the test copies are not counted, since they only talk to the stand-in. Without a key file, or with no limits in it, it prints one sentence naming the `testbed.py indexer add` command. It never contacts an indexer. Code: `allowance.py`; tests: `test_allowance.py`.

## TVDB off for a drill-down (#399)

A check that should play without TVDB (spec #369's foreign shows) switches the test copy's TVDB key off with a tool, never by hand ([A test copy changes only through the tools](rules.md#a-test-copy-changes-only-through-the-tools)):

- `python3 -I tools/brain/testbed.py tvdb off`: stops KaijuFlow's test copy (a running copy would write the key it holds back), backs `config/config.json` up into `<test dir>/backups/` as `apply` does, and moves `searchConfig.tvdbApiKey` (and `tvdbPin` when set) out of it into `<test dir>/tvdb-moved-aside.json` (mode 0600, with where each stood). Every other setting stays as it was. KaijuFlow reads its config at start: the next check's reset starts the copy with no TVDB key (or `testbed.py up kaijuflow`).
- `python3 -I tools/brain/testbed.py tvdb on`: puts back exactly what `off` moved, in its place (off, then on, gives the config back byte for byte), and removes the file; a second `on` says there is nothing to put back.
- `python3 -I tools/brain/testbed.py tvdb status`: says whether TVDB is on or off.

None prints a key or a PIN; the moved-aside values stay secrets a check scrubs (`testbed.secret_values`). While it is off the preflight says so in a warning that names `testbed.py tvdb on` (not a refusal: a check may play without TVDB on purpose), the check says it at its start, and its report has a line `TVDB was off for this check` (`meta.json` `tvdb`: `off`). Code: `testbed.tvdb_command`; tests: `test_tvdb_switch.py`.

## The 1338 test container

`~/kaijuflow-test/config` is the container's own config, first copied from upstream's (`backend: altmount`, AltMount `http://<HOST_IP>:8087`, category `kaijuflow`). To use it:

(Its compose file is now part of `compose.test.yaml` above, pointing at the KaijuFlow-side test AltMount on 8087 instead of the live AltMount; the old live-AltMount settings are in `config.bak-60-*`.)

1. Rebuild the image from the commit under test: `docker build -t kaijuflow:test .`
2. Start it: `python3 -I tools/brain/testbed.py up kaijuflow`. Stop it with `... stop kaijuflow` afterwards.
3. Sources that fail during a check are marked dead in `config/dead-nzbs.json`. If a KaijuFlow bug caused the failure, stop the container and remove those entries before checking again.

Results of the 2026-11-09 check, the scrambled RAR finding and the re-check after the Unscramble fix (#46, with speed per side): `~/kaijuflow-notes/brain-1338/RESULTS.md` (outside the repo).
