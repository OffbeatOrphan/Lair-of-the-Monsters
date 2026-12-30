# Runbook: real-use checks on the test copies

KaijuFlow is tested by real-use checks ([ADR 0010](../../docs/adr/0010-testing-plays-as-a-real-viewer-watches.md)): new titles every time, the live indexers, one cold press of Best per title. This page gives the steps. Every rule they follow is in [docs/rules.md](docs/rules.md), linked here by its name; this page restates none.

**The rules a check runs under:** [When to check, and who says go](docs/rules.md#when-to-check-and-who-says-go), [Indexers change only through the indexer command](docs/rules.md#indexers-change-only-through-the-indexer-command), [Every indexer request goes through the stand-in, untouched](docs/rules.md#every-indexer-request-goes-through-the-stand-in-untouched), [The allowance](docs/rules.md#the-allowance), [Connection caps](docs/rules.md#connection-caps), [The test copies run the Distributor](docs/rules.md#the-test-copies-run-the-distributor), [How a title is played](docs/rules.md#how-a-title-is-played), [Full check scenes](docs/rules.md#full-check-scenes), [The verdict and the report](docs/rules.md#the-verdict-and-the-report), [After a check](docs/rules.md#after-a-check), [The guard](docs/rules.md#the-guard), [Retired commands stay retired](docs/rules.md#retired-commands-stay-retired) (the archived recording path: [archive/README.md](archive/README.md)).

Every command runs from the repo root. For any check started by hand on the ThinkPad — quick check, waiting batch, full check or Drill-down ([Real-use checks run on the ThinkPad](docs/rules.md#real-use-checks-run-on-the-thinkpad)) — use a worktree of your own there, never the watcher's checkout (`~/.config/codename-kaiju/thinkpad.json`): from that checkout, `git fetch origin main && git worktree add --detach ../KF-<your check> FETCH_HEAD`, then in the new worktree run `npm ci` (so Diagnosis can run Codename: Kaiju's own code; `batchcheck.py` links it into the batch copy too). Write `check.log` / `drill.log` outside the worktree (for example `/tmp/check.log`) or read it before clean-up (`git worktree remove` deletes ignored `*.log` files), and `git worktree remove` the worktree only once the check has ended, you have read its log, and no diagnosing agent still works in it (after a fail, `report.md`'s Diagnosis section says if one started, and `python3 -I tools/brain/diagnosis.py case list` shows open Case logs).

Long ones use this one filter:

```
timeout 1h python3 -I tools/brain/brainrun.py check --quick --rebuild-image > check.log 2>&1; echo "EXIT $?" >> check.log
grep -E 'no video|Error|limit|^Pass|^Fail|^No verdict|^EXIT ' check.log    # failed plays, errors, limits, the verdict, the exit
tail -1 check.log                                                         # how far it is
```

**How far is it.** While a check goes, `tail -1` of its log says how far it is: every line of a play or of the reset starts with the UTC time and the plays done out of those planned, for example `05:46:35 [3/5] Inception: video list 2.1 s start 4.0 s`, a line `05:46:31 [2/5] > press of Best: Inception` says the step now, and `05:46:35 [3/5] titles: 3 of 5 done` the drawn titles done (a full check's 12 base titles make 15 plays with its 2 next episodes and 1 play stopped early, plus the scenes' plays). The same lines go into the check folder's `progress.log` as it goes ([formats](docs/formats.md#check-folder), #496), which the status board (http://127.0.0.1:8479/#now) shows: the title and step now, the titles done out of those drawn with the plays beside, and each finished line; its Allowance section says what each indexer has left, with the everyday KaijuFlow's searches and downloads counted from its log in Docker or said to be not counted (`everydayuse.py`, #650; the preflight and `usage` don't count them), and whether a quick or full check could start beside what runs now.

**Stopping a check on purpose.** `python3 -I tools/brain/brainrun.py stop --by-owner` stops the running check (as SIGTERM does: it finishes its record and ends `stopped`, exit 130) and first writes `stopped by the owner` into its folder (the file `stopped-by-owner`; none while it is still in its preflight). The status board leaves such a check out; a check that ended any other way without a verdict (the cap rule, a failure, Ctrl-C, `timeout`, killed) shows there as didn't finish, with a magenta ⚠ and why (#508). Exit 0, or 1 when no check runs.

**The everyday KaijuFlow runs.** A quick check runs beside it, with no flag, and never stops it (#1442): it takes about a minute, and both give idle connections back. Its report, `progress.log` and `everyday_beside` in `meta.json` say that it did; a film played there in that time can make the check slower, so read a slow or failed play with that in mind. The rest of this paragraph is for the full check and the Drill-down. Their preflight refuses while any container of the compose project `kaijuflow` or `codename-kaiju` (its new name, #757) runs: that is the owner's everyday KaijuFlow on the ThinkPad (the Installer's, ADR 0016), and a check beside it would share the Usenet provider's connections and the indexers' allowance with it, so a check could break the evening's viewing or be broken by it (ADR 0018, #560). The refusal names its containers. The check stops it with `--stop-everyday-kaijuflow`: give each of them that flag, **without asking the owner** ([When to check, and who says go](docs/rules.md#when-to-check-and-who-says-go)), and tell them in one line that the check runs. `--fix` never stops it. With the flag the check's preflight stops it once nothing before it has refused, before it reads the machine's load and sends its one search per indexer; the check writes so in its folder (the file `stopped-everyday-kaijuflow`, and `everyday_stopped` in `meta.json`), and starts exactly those containers again when the check ends: a pass, a fail, the owner's stop (`stop --by-owner`) or an error. A preflight that refuses after the stop (an indexer that does not answer its search, say) makes no folder and starts them again at once; a stop that fails is its refusal. One that does not start again is said with its `docker start` line and the owner is alerted. A check that stopped nothing starts nothing. The development project (`kaijuflow-dev`) and the test copies (`kaijuflow-test`) are never taken for it; until the Installer exists nothing runs under that name and checks go on as before. `preflight --stop-everyday-kaijuflow` stops nothing: it says the check would. A check that a pull request's watcher asked for looks once more at its end whether the app runs; if that run was killed, the next such run, or the watcher's next look, starts the app again (`batchrun.py`).

**One live check at a time.** Every check and Drill-down takes one lock on the machine it plays on (`turns.py`, #1180). One you start by hand while another plays refuses, names the one that plays, and stops and plays nothing: wait until that one has ended, then give the command again. `batchcheck.py check` and a watcher's check wait for their turn instead, up to two hours. The lock ends with the check that holds it, so there is never one to clear away.

**Reading the test setup.** The settings with secrets as `***`: `python3 -I tools/brain/testbed.py read-settings [side]`; the indexers, their switches and limits: `python3 -I tools/brain/testbed.py indexer list`.

## A quick check

```
timeout 1h python3 -I tools/brain/brainrun.py check --quick --rebuild-image > check.log 2>&1; echo "EXIT $?" >> check.log
grep -E 'no video|Error|limit|^Pass|^Fail|^No verdict|^EXIT ' check.log
```

1 to 2 minutes, plus an image build when one is needed: the preflight for a check, then the test copies reset with the built-in Distributor on (refusing to play if the Distributor is not in use) and the new titles played on the live indexers ([New titles every time](docs/rules.md#new-titles-every-time), [One reset per check](docs/rules.md#one-reset-per-check), [The test copies run the Distributor](docs/rules.md#the-test-copies-run-the-distributor), [How a title is played](docs/rules.md#how-a-title-is-played)). While it runs, provider connections are counted every second from outside Codename: Kaiju ([Connection caps](docs/rules.md#connection-caps)), and `report.md` records the connection peak, Distributor health, all 10 effective Distributor tuning settings, and per-feature 0.4.0 status (`worked`, `failed`, or `never came up`). Add `--fix` to run the preflight's safe fixes first. Then, in order:

1. Read the folder's `report.md` and file its ticket texts (one per fail and check miss). Diagnosis files the fix ticket of a proved KaijuFlow cause by itself (`fix-tickets/` in the folder; the report's Diagnosis section names it, #288); `--tickets-dry-run` writes the text only. Hold each ticket against the Milestone's Done list ([issue-tracker.md](../../docs/agents/issue-tracker.md), "A problem found on the way").
2. In a worktree, `python3 -I tools/brain/diagnosis.py record <folder>` puts the check's occurrences, comebacks and filed tickets on the Casebook; commit them for review.
3. Back up with `tools/brain/backup.sh` ([below](#before-a-check), step 3).
4. Name the check in the handoff note.

## The waiting batch

Every change that `prwatch.py` says "needs a quick check first" about, in one check, without asking the owner (#667; [When to check, and who says go](docs/rules.md#when-to-check-and-who-says-go)).

**By itself (#1180).** `prwatch.py <n>`, started after the push, has the batch that holds its pull request played on the ThinkPad, waits for the result, and merges after a pass ([issue-tracker.md](../../docs/agents/issue-tracker.md), "Watch a PR"). You start nothing. What it needs, and where to look:

- `~/.config/codename-kaiju/thinkpad.json` (mode 600, never in the notes) says how to reach the ThinkPad and which checkout there plays (its form: the docstring of `thinkpad.py`). Without it the watcher stops and says so. That checkout is the watcher's alone and stays on no branch, with no changed files: each start brings it to main, also from a commit that is on a branch on GitHub (its last line names the commit it left). Where something could be lost it refuses, and says what to run (#1207).
- The watcher prints the run's name. On the ThinkPad, in that checkout, `python3 -I tools/brain/batchrun.py job <name>` says how it stands and where its log is. A lost connection stops nothing there.
- **The everyday app left stopped** (the power went during a check, say): the next check asked for there starts it again before anything else, and so does that `job <name>` line, unless a check still plays. Until a watcher knows that the app runs again, its last line says that it may be stopped.
- The run backs the notes up itself. Steps 1, 2 and 4 of a quick check are still yours, for the folder its last line names.
- A change that failed a check is not played again by itself until it changes: find the cause, then go on by hand.

**By hand**, for what the watcher leaves out: a draft, or a check without the suspect after a fail. Run it on the ThinkPad from a worktree of your own with `node_modules` installed, never from the watcher's checkout (see the worktree step at the top of this page), and remove that worktree only once the check has ended, you have read its log, and no diagnosing agent still works in it.

1. `python3 -I tools/brain/batchcheck.py ask` stops nothing. It merges the waiting changes into a temporary copy and lists what is in it, and what is left out and why. Where a change's line is not plain words, run it again with `--say <PR>="<what the owner will notice>"`. A fix whose ticket names no drill-down command: add `--title <PR>=tt123[:S01E02]`. Only a ticket the repo's owner opened is read for drill-down commands, and one batch plays at most 5 titles from tickets; the line names the others, each with its `--title`. A draft is left out unless you add `--with <PR>`.
2. Tell the owner in one line which changes are being checked.
3. Run the line `ask` ends with, in the background:

```
timeout 3h python3 -I tools/brain/batchcheck.py check <batch> > check.log 2>&1; echo "EXIT $?" >> check.log
```

It refuses, with nothing stopped, when a change in the batch got a new push, was closed or was cleared since: run `ask` again. One `ask` is good for one check, of the newest batch, and unused it is too old an hour after your first try. The log's end says which changes can go in, or after a fail the `ask --without <PR>` line for each suspect. The suspect stays out, alone too, until it gets a new commit (one that only brings main in does not count) or you can say why they failed (`--cause`). A fix whose own title failed, or was not played to its end, still waits, until it changes or that title passes with it; one only not played is simply asked for again (`prwatch.py <PR>`). Changes played together each go in on that one check, also after another of them went in first; code from main that was not in the played copy needs a new check. Then the four steps of a quick check, for the quick check's folder.

5. **A fix's title that played** is the fix's proof, and is not played again ([A fix is proved by a drill-down](docs/rules.md#a-fix-is-proved-by-a-drill-down)). Once its PR is in main, make a new worktree of main, run the `diagnosis.py record <folder>` line the check's log gave, and commit the entries in a PR of their own: never on the fix's branch (a new commit there needs a new check) and never in the copy. Too early, it writes nothing and says so. If the fix got a commit after its play, that play is no proof, and the new commit's batch plays the title again; a clean merge of main that brought no file needing a check keeps the proof.

"already exists" for `KF-wt-batch-<batch>`: a check of that batch runs now, or one was killed. When none runs, `git worktree remove --force <the folder>`, then ask again. Never push or merge the copy, and leave `refs/kf-batch/` alone: `prwatch.py` reads there what a check held.

## A full check

Without asking the owner, when the rule calls for one ([When to check, and who says go](docs/rules.md#when-to-check-and-who-says-go)); no builder works while it plays ([Suites take turns](docs/rules.md#suites-take-turns)).

```
timeout 2h python3 -I tools/brain/brainrun.py check --full --rebuild-image --stop-everyday-kaijuflow > check.log 2>&1; echo "EXIT $?" >> check.log
grep -E 'no video|froze|broke|Error|limit|^Pass|^Fail|^No verdict|^EXIT ' check.log
```

When launching a check remotely over SSH, detach it (`nohup ... > /tmp/check.log 2>&1 </dev/null &`); `brainrun.py` also ignores `SIGHUP` and broken stdout pipes so a disconnected SSH session cannot abort a check mid-run.

About 35 to 45 minutes: the preflight for a full check (a busy machine does not stop it or hold it up: the report says at its top that the machine was busy, with the load, #612), then the reset with the built-in Distributor on ([The test copies run the Distributor](docs/rules.md#the-test-copies-run-the-distributor)), the 12 new base titles (watched for 60 s each: 30 s from the start plus 3 seeks at about 30%, 65%, and 90% reading 10 s at each spot, using the realistic Browse pause mix) and the viewer's extras between them (2 next episodes, 1 play stopped early at 15 s, 2 browsed lists, and 1 search by name; [How a title is played](docs/rules.md#how-a-title-is-played), [How a title is watched](docs/rules.md#how-a-title-is-watched), [How a full check browses](docs/rules.md#how-a-full-check-browses)), followed by the three [Full check scenes](docs/rules.md#full-check-scenes) on newly drawn titles (Scene 1: a 10-minute stress and lag scene with 2 played films, 3 browsed titles, peak contention seeks, a 75 s idle pause, resume, and a simulated 30 s video player buffer; Scene 2: stopping only `kaiju-distributor` in `kaijuflow-test` mid-film; Scene 3: pressing Best after clearing `play-sessions.json` and `regeneration-groups.json` while stopped to simulate an old list). Add `--no-head-start` to run a **Full check (no Head start)**, which switches Head start off (`play.whenToResolve = on-tile-selection`, restored automatically when the check ends) and uses a 0 s Browse pause on every title. Its report adds the watch and its freezes, the next-episode plays, the viewer's steps, the Head starts left running, the hard cases replaced, provider connections, Distributor health and all 10 tuning settings, the scene results (including Scene 1's lag telemetry and any lag warnings, and noting how old-list expiry was simulated), and a line per 0.4.0 feature (`worked`, `failed`, or `never came up`). After it, the same four steps as a quick check.

## A drill-down

```
timeout 30m python3 -I tools/brain/brainrun.py drill --title tt5180504 --episode S01E01 --stop-everyday-kaijuflow > drill.log 2>&1; echo "EXIT $?" >> drill.log
grep -E 'no video|Error|limit|^Pass|^Fail|^No verdict|^EXIT ' drill.log
```

The command a fix ticket names (#272). A fix that goes through [the waiting batch](#the-waiting-batch) has its title played there, and not again; run this yourself only for a fix that went in without it, once it is merged: [A fix is proved by a drill-down](docs/rules.md#a-fix-is-proved-by-a-drill-down). Add `--rebuild-image` when the fix is in the image. It plays that one title as a quick check plays a title ([How a title is played](docs/rules.md#how-a-title-is-played)) and the report's Drill-down section says what each suspected cause is marked. `--entry <id>` names an entry besides the ones proved on the title before. Then `python3 -I tools/brain/diagnosis.py record <folder>` in a worktree writes the marks on the entries, for review; a KaijuFlow cause it proved again gets its new fix ticket from `diagnosis.py fix <folder>`. `--full` watches the play as a full check does, with its 3 seeks ([How a title is watched](docs/rules.md#how-a-title-is-watched)): use it when the failure was a freeze. A title no earlier check folder names is named by TMDB; an episode TMDB does not know (a long or new-season anime it numbers as one long season) is named from Cinemeta's meta for the show, as a Stremio viewer numbers it, and played as `--title`/`--episode` give it (`meta.json` `named_by`; the report says when Cinemeta named it; neither knows it: refused, #401). To play it without TVDB, `python3 -I tools/brain/testbed.py tvdb off` first and `tvdb on` after; the preflight warns while it is off and the report says so.

## Before a check

0. A commit that changes the code in the image since it was built? Add `--rebuild-image` ([The test image holds the commit's code](docs/rules.md#the-test-image-holds-the-commits-code); the build inputs are `BUILD_INPUTS` in `tools/brain/checkwatch.py`). The preflight says when one is needed.
1. Allowance: `python3 -I tools/brain/brainrun.py usage` shows Used, Limit and Left per indexer ([testbed.md](docs/testbed.md#indexers-302)).
2. Preflight: `python3 -I tools/brain/brainrun.py preflight [--for check [--full [--standing-go]]] [--rebuild-image] [--fix]` (a check runs it first by itself). Exit 0 means go; otherwise do what each sentence says ([Every refusal names its fix](docs/rules.md#every-refusal-names-its-fix)), or add `--fix` for the safe ones. It also warns when AltMount's connection peaks cannot be recorded (no login to read its pool metrics: KaijuFlow's `altmountApiKey`, the `.env` `JWT_SECRET` and that key's user in `templates/altmount/altmount.db`, #405), and refuses a full check for it. To put a test copy's settings right without `--fix` ([A test copy changes only through the tools](docs/rules.md#a-test-copy-changes-only-through-the-tools)): `python3 -I tools/brain/testbed.py stop kaijuflow`, `python3 -I tools/brain/testbed.py apply kaijuflow`, then the preflight again. `apply` backs the config up into `~/kaijuflow-test/backups/`, writes the expected settings, leaves every other setting as it was and prints each one it changed; a copy that matches gets "nothing changed".
3. Back up after every check: `tools/brain/backup.sh` commits what checks write in `~/kaijuflow-notes` (the check folders with the ledger, and the Case logs) and pushes it to the private notes repo `OffbeatOrphan/Lair-Notes` (#114); your other notes you commit and push yourself; it refuses to push when a key value turns up in them ([Secrets stay out of both repos](docs/rules.md#secrets-stay-out-of-both-repos)). On a new machine: `git clone https://github.com/OffbeatOrphan/Lair-Notes ~/kaijuflow-notes` (the folder keeps its old name).

Other commands: `python3 -I tools/brain/testbed.py settings|status|stop|up`, `python3 -I tools/brain/testbed.py apply <copy>` (step 2), `python3 -I tools/brain/testbed.py indexer add|on|off|remove|list` ([testbed.md](docs/testbed.md#indexers-302)), `python3 -I tools/brain/testbed.py tvdb off|on|status` (the test copy's TVDB key moved aside for a drill-down that plays without TVDB, and back: [testbed.md](docs/testbed.md#tvdb-off-for-a-drill-down-399)).

What to work on next: `python3 -I tools/brain/frontier.py` prints the tickets that can start now, with no open blocker and no assignee: the current Milestone's in map order, then every other open one by number, each with all its labels, and warns about paused Case logs nobody holds. It reads the tracker and the Case logs, and changes nothing.

## Flags that matter

- `--rebuild-image` (check, drill, preflight): build `kaijuflow:test` from the current commit when the code in the image has changed since it was built (otherwise the image is left alone).
- `--fix` (check, drill, preflight): run the preflight's safe fixes first, then the preflight again (#303).
- `--version <number>` (check, drill, preflight; `0.1.0`, or a Test Version's `0.1.0-test.1`; #558, ADR 0018): run on that Version's image instead of one built here. The preflight reads the Version file (`codename-kaiju-version.json`) from the number's GitHub Release, draft or published (read only, through `gh`; a draft shows only with the owner's key, so the owner starts the check, with `ck-owner` before the line), downloads KaijuFlow's image by its fingerprint and makes it `kaijuflow:test`, judges the test image by fingerprint, not by commit, and refuses when the test copy's AltMount has another fingerprint than the Version's (again after the check's reset). `meta.json` (`version`, and `commit` the Version's) and the report name the Version, its commit and both fingerprints. Not with `--rebuild-image`.
- `--stop-everyday-kaijuflow` (`check --full`, drill, preflight; by the owner's standing go, #560; a quick check refuses it, #1442): the check stops the everyday KaijuFlow when it runs and starts it again when it ends ("The everyday KaijuFlow runs", above). Never one of `--fix`'s fixes.
- `--full` (check, drill, preflight): the full check; a drill-down watched as the full check watches; the full check's preflight. `--standing-go` (check --full, preflight --full): the lead's standing go for it; it changes nothing in the preflight since #612 (no check waits for an idle machine).
- `--no-head-start` (check --full): run a Full check (no Head start) with Head start switched off (`play.whenToResolve = on-tile-selection`, restored automatically when the check ends) and a 0 s Browse pause on every title ([How a title is played](docs/rules.md#how-a-title-is-played)).
- `--tickets-dry-run` (check, drill): write the fix tickets of proved KaijuFlow causes into the check folder, file none.
- `--runs-root DIR`: where check folders go (default `~/kaijuflow-notes/brain-runs`; use a temporary one for trials). `--ledger FILE`: the titles already played (default `<runs root>/titles-played.json`). `--provider-limit N`: connection cap, default 100.

## Exit codes

- check and drill: 0 pass; 4 a play failed; 2 the cap rule stopped it (no verdict); 130 stopped by Ctrl-C or by SIGTERM from `timeout` (the folder keeps the titles that finished); 1 a setup problem (sentences printed, no check folder) or a failure.
- preflight: 0 setup is right; 1 problems printed.
- usage: 0.
- stop --by-owner: 0 the check was stopped; 1 no check runs, or one could not be stopped (the sentence says how).
- A retired command run without `--revive`: 5, with one line saying it is retired by ADR 0010.

## What spends indexer requests

A quick check, a full check, a drill-down and the preflight, through the stand-in on the live indexers; how many each may spend is [The allowance](docs/rules.md#the-allowance). `usage` spends none.

## The live page

Watch a running check live from `live.jsonl` ([contract](livepage/CONTRACT.md), [formats](docs/formats.md#the-live-page-livepagepy)):

```
python3 -I tools/brain/livepage/livepage.py serve <check folder>
```

It binds `127.0.0.1:8492` (`--port` picks another) and may start before `live.jsonl` exists. It ends itself 1 minute after the check's end, or after an hour with nothing new, so nothing has to stop it; a page still open keeps the results, and to see them again later, serve the folder again or build the article. To build a standalone single-file HTML article from `live.jsonl` once a check ends:

```
python3 -I tools/brain/livepage/livepage.py article <check folder> <out.html>
```

## Publish the page

The "KaijuFlow Speed Check" page is https://claude.ai/artifact/VUydiLAYH9gbJ63FtXk3qD. It shows real-use checks: the newest check's verdict, its fails and its totals, then every check given.

1. Build: `python3 -I tools/brain/checkpage.py <check folder> [<check folder> ...] --out <folder>`. It writes `index.html` into `<folder>` and publishes nothing ([formats](docs/formats.md#the-speed-check-page-checkpagepy)).
2. Look before publishing: `cd ~/.local/share/kf-render && node <repo>/tools/brain/render.mjs <folder>/index.html <folder>/shots 1280 390`, fix anything it flags (TOO WIDE, CUT OFF, SQUEEZED), and open the screenshots.
A lead without the web page tools gives steps 3 to 5 to a helper ([resume.md](../../docs/agents/resume.md), "A web page").

3. Read what is published, with the Artifact tool (`action: read` with the URL above). A publish that replaces a page nobody read in this session is refused.
4. Publish over the same page: `index.html` as the page and `url` set to the URL above. Without `url` a second page is made.
5. Open the page and look at it at phone width and in dark mode.

## Measuring words

Real-use check, Quick check, Full check, Full check (no Head start), Drill-down, Fail, Slow play, Check miss, Nothing to play, Browse pause, Stand-in, Cap rule, Expected settings, Cold start are defined once, in [GLOSSARY.md](../../GLOSSARY.md) ("Measuring"); the retired words are marked there as retired by ADR 0010.

## Reference

[docs/rules.md](docs/rules.md) (every rule), [docs/formats.md](docs/formats.md) (check folder, evidence folder, Diagnosis, the title draw and ledger, the page, expected settings file, step lines), [docs/testbed.md](docs/testbed.md) (test copies, the indexer command, the key file's limits and `usage`). The retired recording path: [archive/README.md](archive/README.md). Index: [README.md](README.md).
