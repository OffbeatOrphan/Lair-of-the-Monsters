# Rules

This file is the one home of every standing rule for Codename: Kaiju's work: how checks run and are judged, the test setup, building, the tracker, secrets and sessions. Every rule is a heading (its name), one sentence, then **Why** (the owner's reason in plain words with the date, or the incident and its ticket; a quote here is from before 2026-12-06, [The owner's words stay private](#the-owners-words-stay-private)) and **Enforced by** (a tool or test, or "by hand"). History is in git and the tickets; how the code does it is in its docstrings. Other docs give the steps and link a rule here by its name; they do not restate it.

Rules name no indexer: which indexers are switched on, and their daily limits, are the key file's (`python3 -I tools/brain/testbed.py indexer list`). The rules of the replayed Recording, retired by ADR 0010, are archived in [archive/rules-retired.md](../archive/rules-retired.md). Words are defined in [GLOSSARY.md](../../../GLOSSARY.md), "Measuring". Back to the [runbook](../RUNBOOK.md) or the [index](../README.md).

## Machine and power

### Suites take turns

Up to three test suites run at once, each in one of the suite lock's three slots and its own 6G scope (`kf-suite-lock "<command>"`, never a bare `flock` on `suite.lock`, which takes slot 1 only), and no builder works while a full check plays.

The test machine (a VM on a second computer, five slots of its own, each run in its own 6G scope and in its slot's checkout, kept between runs with its installed packages) is tried first, for a clean commit's `npm run check`, `check:brain`, `test:unit`, `test:a4` or `test:integration [-- <suites>]` written just so; when it is busy (all five slots taken, the host's load from other programs above 3 threads over the last minute, under 6G free in the VM or the host low on memory, no answer within 5 s) or the run cannot start there, the run takes a slot here, and a line says so. `KF_REMOTE=0`, or the file `~/.local/share/kf-run/remote.off`, keeps runs here. While the repo is private, at night (nobody has used the Dell's keyboard or mouse for 4 hours, until someone does) `kf-nights` runs main's tests there again and again in at most two of its slots, the others left for builders' runs; `KF_NIGHTS=0`, or the file `~/.local/share/kf-run/nights.off`, turns the nights off, as it is while the repo is public ([The test commands](#the-test-commands)).

Such a run's result (pass or fail, when, where, which commit, how long, and a gzipped copy of its output) is kept by the files it tested (the commit's tree) plus the command, in `~/.local/share/kf-run/results/`; a later run of the same command on the same files, `kf-merge`'s included, reads a kept pass in one line instead of running (a fail always runs again, a dirty tree is never kept nor read), and `KF_RESULTS=0` runs it anyway.

A whole `npm run test:integration` (no suite named), `kf-merge`'s included, is split in two when the test machine is free: its suites are shared by their past times (the integration runner's own seconds per suite in kept results, else the log's runs of one suite; a suite never timed counts as the average), one half runs there and the other in a slot here, at once. It passes only when both halves pass, and the output says which half failed and which suites; each half's result is kept and logged as its own run, and the whole's too (where `split`). The test machine busy: the whole runs here; its half cut off there (it could not start, or the connection was lost): that half runs here. No slot free here and two free on the test machine (the same one look at it): both halves run there, at once, each in a slot of its own (#826), and the kept whole says so (where `split-there`); a half cut off there runs here, waiting for a slot.

While the repo is private, a builder's new commit is tested there before anyone asks (while it is public GitHub tests it, and this is off): each minute `kf-pretest.timer` finds each worktree of the Lair on a branch (not main's checkout nor `KF-merge/*`) with nothing uncommitted and a newest commit it has not seen, and sends the tests `kf-merge` would run to the test machine, one at a time, on that commit merged with origin/main's newest (as it is when it does not merge cleanly), only while that leaves one of its three slots free and it is not busy as above (never here), with their answers kept the same way; a newer commit replaces one waiting and stops a run on other files, and `KF_PRETEST=0`, the file `~/.local/share/kf-run/pretest.off` or `remote.off` turns it off.

- **Why:** "Yes to all" (owner, 2026-12-06, to keeping the queue at three and correcting this rule, then "update any old rules yes srule"; the trial of four failed and went back to three on 2026-12-03: `kf-suite-trial` found runs red only while four ran). Before: "can we go ahad and do 4 slots and make sure they are being used" (owner, 2026-11-30; three slots ran with about 6.5 GB still free and runs peaking at about 0.3–0.5 GB; the trial fails on a run killed for memory, under 1 GB available while four run, or a run red only while four ran, and passes after 10 four-wide runs with none). Before: "CPU and memory are good should we try 3 slots", then "yes trial" (owner, 2026-11-30; the trial fails on a run killed for memory, under 1 GB available while three run, or a run red only while three ran, and passes after 10 three-wide runs with none). Before: "should we allow more to run instead of queue", then "yes" to two slots (owner, 2026-11-30; one at a time had about ten runs queued across two parallel builds, and the machine's 15 GB fits two 6G-capped runs, not three). Before: #279's and #286's build plans (parallel builders' suites and builds load the machine a check measures on).
- **Why (the test machine):** decided with the owner on 2026-12-09 (#773, point 0): a run goes to the test machine when it is free, three slots there, and what counts as busy; five slots since the same day, the owner's decision for the work then waiting on it with the ThinkPad lightly loaded (about 22 GB free there, 18 GB in the VM), the busy check still keeping a run off the VM with under 6G free.
- **Why (the kept answers):** decided with the owner on 2026-12-09 (#773, point 1; #793): never test the same files twice, and only a pass is read.
- **Why (testing before anyone asks):** decided with the owner on 2026-12-09 (#773, point 4; #796): a builder's new commit is tested on the test machine at once, so its answer is often kept when asked for.
- **Why (quiet hours):** decided with the owner on 2026-12-09 (#773, point 5; #797): at night the test machine runs everything on main again and again, to catch a test that fails now and then before it holds up a merge; night is 4 hours with nobody at the Dell's keyboard or mouse, until someone uses it again (changed from the ThinkPad the same day).
- **Enforced by:** `~/.local/bin/kf-suite-lock`, a link to `tools/brain/kf-suite-lock` (slot 1 is the old `suite.lock`, then `suite2.lock`, `suite3.lock`; it logs every run, with where it ran (`local`, `remote`, or `read` for a kept pass, kept by `tools/brain/kf_results.py`) and the commit it tested, to `~/.local/share/kf-run/suite-runs.log`, which `~/.local/bin/kf-suite-trial` judges; `~/.local/share/kf-run/implementer-brief.md` gives it; the test machine is reached by `~/.local/bin/kf-remote-test`, a link to `tools/brain/kf-remote-test`; the tests before anyone asks are sent by `tools/brain/kf_pretest.py`, run each minute by the user timer `kf-pretest.timer` (`tools/brain/systemd/`), and logged to `~/.local/share/kf-run/pretest.log`); the nights by `~/.local/bin/kf-nights`, a link to `tools/brain/kf-nights`, run by the user timer `kf-nights.timer` (`tools/brain/systemd/`); no builder by hand.

### The test image holds the commit's code

The `kaijuflow:test` image is built from the repository's clean commit and rebuilt only when a build input changed, so a drill-down whose fix is in the image rebuilds first.

- **Why:** a docs-only commit should not force a rebuild (#113); an image from a dirty tree cannot name the code that ran.
- **Enforced by:** `brainrun.preflight` check 1 (`image_state`, `BUILD_INPUTS`, held in line with the `Dockerfile` by `test_preflight.py`); `--rebuild-image` and `--fix` rebuild.

### Connection caps

With the built-in Distributor on, Codename: Kaiju's provider plan of 100 (`expected-settings.json`, AltMount opening none of its own) is the pool cap, and provider connections counted every second from outside Codename: Kaiju across both containers' `/proc/<pid>/net/tcp` and `tcp6` (with `docker exec cat` fallback) never go even 1 connection over the plan.

- **Why:** the Usenet plan (`testbed.PROVIDER_LIMIT`, `expected-settings.json`); with the Distributor (#1006, ADR 0019), Codename: Kaiju and AltMount share one pool under that plan, and counting from outside catches any connection opened past it.
- **Enforced by:** `brainrun.preflight` check 4 (`testbed.connection_caps`, `expected-settings.json` holding `healthChecks.providers[*].connections`: 100); `livefeed.Connections` and `livefeed.ContainerConnections` (`test_livefeed.py`, `test_preflight.py`, `test_testbed.py`).

### The Dell and the ThinkPad

The owner's two laptops are named the Dell, where sessions and agents run, and the ThinkPad, which hosts the test machine's VM; anything that says where something runs names one of them and never says "the laptop".

- **Why:** both machines are laptops, so "the laptop" does not say which one (owner, 2026-12-09, #718).
- **Enforced by:** by hand until #786 builds its check.

## Indexers and allowance

### Indexers change only through the indexer command

An indexer is added, switched on or off, or removed in the test setup only with `testbed.py indexer add|on|off|remove` (agents may run it, the test copies stopped), the default key file is the only one used (never `--key-file`), and the test copy of AltMount has no indexers switched on.

- **Why:** adding the second indexer took four hand edits agents were blocked from (owner, 2026-11-24, when the second indexer was switched on; spec #298); KaijuFlow searches and AltMount only streams (#302).
- **Enforced by:** `testbed.py indexer` (`test_testbed_indexer.py`); `brainrun.preflight` check 2 (key file mode and switches; `--fix` switches Codename: Kaiju to match); `--key-file` by hand.

### Every indexer request goes through the stand-in, untouched

Every indexer address in Codename: Kaiju's test copy is the stand-in's, and the stand-in, on the check's own empty store, passes each answer on as the indexer sent it, so Codename: Kaiju's own filters choose.

- **Why:** no test may reach a real indexer around the cap rule and the allowance, and a check plays as at home (#185, ADR 0010).
- **Enforced by:** `brainrun.preflight` checks 3 and 6 (`testbed.standin_slug`, port 1340 free); `indexer_standin.py` (`test_indexer_standin.py`).

### The allowance

The preflight refuses a check unless every switched-on indexer has the check's searches left today (25 per title, plus one for its preflight search and one for Codename: Kaiju's caps fetch) and together they have its downloads (30 per title for a quick check or a Drill-down, 5 per title for a full check), counted against the daily limits in the key file, a full check's titles being every title it may ask for (its 12 base titles, the extra titles, the next episodes, the full-check scenes' titles and the replacements it may draw; `fullcheck.ALLOWANCE_TITLES`). A backup indexer (ADR 0014) must have a fifth of the check's searches and of its downloads left itself, plus its preflight search and caps fetch, and is left out of the others' downloads.

- **Why:** every title is searched on every indexer, while the Walk's 30 grabs are shared, taken from whichever indexer has the Source (owner's pick on #286, 2026-11-24, when an indexer with 100 downloads a day joined one with 450); a full check's original 36 titles at 30 would have needed 1080, and the Walk grabs about 2.3 NZBs a play (#250: 182 over 80 plays), so 5 per title fits the 450 + 100 a day (owner's pick, 2026-12-02; it was 10, 360, the owner's pick of 2026-11-30; #1009 shortened the full check to 12 base titles plus 3 viewer extras and 3 Scene 1 browses), and a backup indexer, asked only when the others found no sure Source, is budgeted a fifth of the titles (owner's pick, 2026-12-02, #448), and the first "limit reached" stops a check with no verdict, so a rare overrun costs one check, not a ban; KaijuFlow asks each indexer `t=caps` once (#297), which the stand-in counts as a search (owner's picks, 2026-11-30); a title's 25 searches are two more than the titles that ask most, one request per query: an anime episode past its first season with 3 other names and a cour of its own that nothing is found for asks 23, 3 by ID (4 until TVmaze was taken out, #476), its 4 names each in its season and counted straight through (8), its own cour's name, 2 packs, and its 3 other names again with their 2 packs each (9), its Search memory way being one of its names or numbers, never a query of its own; a foreign show asks 23 too, with Search memory's way counted straight through, and a film 11 (#388, from #384–#387's searches; TMDB's requests are no indexer's), staying well within the 1000 searches a day of the indexer with fewer; a page past a query's first, or a show with 3 or more short TVDB aliases, can ask more, a rare overrun costing one check as above, and a title asked so far took 16 at most (Weekly Idol, Drill-down of 2026-12-01).
- **Enforced by:** `brainrun.preflight` check 11 (`allowance.left`, `quickcheck.NEED_PER_TITLE` from `quickcheck.SEARCHES_OF_A_TITLE`, `brainrun.CAPS_SEARCHES`, `fullcheck.ALLOWANCE_TITLES`, `fullcheck.DOWNLOAD_PER_TITLE`, `brainrun.BACKUP_PART`; `test_allowance.py`, `test_preflight.py`, `test_quickcheck.py`, `test_search_ping.py`, `test_fullcheck.py`; the name queries counted in `tests/integration/title-lookup.mjs`); `brainrun.py usage` shows Used, Limit and Left.

## The preflight

### Every refusal names its fix

The preflight says each problem in one plain sentence that names the command or step that fixes it, and `--fix` runs only the safe fixes (the image rebuilt, the expected settings written, the key file made private, an indexer switched to match the key file), never power, the machine's addresses, DNS, the allowance or an indexer's key.

- **Why:** "a refusal is one step from fixed", and a check should start without rounds of refusals, while power, addresses, DNS and the allowance stay the owner's (spec #298 stories 10–12, #303).
- **Enforced by:** `brainrun.Problem`, `brainrun.checked` (`FIX_ROUNDS`; `test_preflight_fix.py`).

### Every switched-on indexer answers before titles are drawn

A check starts only when every switched-on indexer answers one one-result search, sent by the test tools only and counted as one search.

- **Why:** a wrong key, an expired account or a down indexer is caught before titles are drawn, without slowing real use (spec #298 stories 15–16, #303); a search, since indexers answer a caps request without a key (owner, 2026-11-27, the review of #298).
- **Enforced by:** `brainrun.preflight` check 12 (`ping_search`, `preflight-searches.log`; `test_search_ping.py`).

## Test copies and settings

### A test copy changes only through the tools

A test copy is never edited by hand: its expected settings go in with `testbed.py apply <copy>` or the preflight's `--fix`, its indexers with `testbed.py indexer`, the standard changes in the file and the copy together, and the preflight decides whether to rebuild or apply.

- **Why:** the tools back the config up and print each change, never a secret (#109, #302, #303).
- **Enforced by:** `testbed.py apply` (`test_apply_settings.py`), `testbed.py indexer`, `brainrun.checked` (`--fix`).

### One reset per check

A check resets the two test copies once, after drawing its titles and before its first play.

- **Why:** each title is new, so each play is cold (#268).
- **Enforced by:** `brainrun.play_check` (`test_quickcheck.py`, `test_fullcheck.py`, `test_drill.py`).

### The test copies run the Distributor

Both quick checks and full checks run with the built-in Distributor on (`ALTMOUNT_BUILT_IN=true` and the `codename-kaiju` alias in `tools/brain/compose.test.yaml`, no copied `altmount.db` on reset, provider plan of 100 in `tools/brain/expected-settings.json`), and if the Distributor is not in use after reset, the check refuses to play.

- **Why:** the test copies must run the Distributor as an installed Codename: Kaiju does so checks test the shared pool and gate rather than an unproxied AltMount (#1006, ADR 0019).
- **Enforced by:** `tools/brain/compose.test.yaml`, `tools/brain/expected-settings.json`, `testbed.reset` (no copied `altmount.db`), `testbed.wait_distributor` (`testbed.distributor_problem`, `brainrun.RealIO.reset`; `test_testbed.py`).

## Checks and verdicts

### When to check, and who says go

Any change in `src/`, and any other change to playing, health checks or search, needs a passed quick check before it goes in, and a full check runs before work is called done, after an indexer is added or when the owner asks; a quick check asks the owner first each time the everyday Codename: Kaiju has to stop for it and has a standing go otherwise, drill-downs have a standing go, and so does a diagnosing agent's Stand-in replay of a Case log's title, a full check needs the owner's go each time or a standing go that names it (`--standing-go`), and any other live step needs the owner's go.

- **Why:** "Uh go with your recommendations for both." (owner, 2026-12-06, asked to have this rule say, as a srule, that a quick check asks them first each time the everyday KaijuFlow has to stop for it, and that any change in `src/` needs a passed quick check before it goes in; #664). Before: "Diagnosing agents may run Stand-in replays and drill-downs without asking; it keeps diagnosis moving and drill-downs already have a standing go." (owner, 2026-12-02; Case log `regeneration-first-byte-b1ab7eb0`, #462); ADR 0010 (owner, 2026-11-24); the owner's "yes" to the standing go (#268); a check spends real indexer requests.
- **Enforced by:** a quick check before the merge: `prwatch.py` says "needs a quick check first" in place of GREEN (`needscheck.py`, `test_needscheck.py`, #666); the owner's go before a check of the waiting batch stops the everyday Codename: Kaiju: `batchcheck.py`, and `batchgo.py` at the stop, where an unused go runs out after an hour (`test_batchcheck.py`, #667); a quick check outside the batch stops it only with `--stop-everyday-kaijuflow`, the question first by hand; the rest by hand (`brainrun.py check --full` asks for no go itself); a diagnosing agent's replay: no tool; by hand.

### New titles every time

Every check draws new titles from TMDB by kind, never by hand and never from a fixed pool, skips every title in the ledger and writes them to it before they are played; a full check's next episode is of a show the ledger already holds (its drawn episode put it there before it played), so it adds no new entry.

- **Why:** "they wont be doing tests over and over and playing the same file over and over" (owner, 2026-11-24, ADR 0010).
- **Enforced by:** `draw.py titles` (`test_draw.py`); `brainrun.RealIO.next_episode` (`test_fullcheck.py`).

### How a title is played

A quick check plays 5 titles (2 popular films, 1 rare or older film, 1 popular episode, 1 rare or older episode), each by asking for its list, waiting the fixed 5 s Browse pause, pressing the Play entry once and waiting at most 300 s for video, while a full check uses a realistic Browse pause mix weighted toward faster clicks (0 s on next episodes; across the 12 base titles, 6 at 1 s, 4 at 3 s, and 2 at 5 s; scenes use 3 s for the long film, 1 s for the second film and Distributor-stopped film, and 0 s for the old list), a Full check (no Head start) (`brainrun.py check --full --no-head-start`) runs with Head start switched off (`play.whenToResolve = on-tile-selection`, restored automatically when the check ends) and a 0 s Browse pause on every title, and title to video leaves the pause out.

- **Why:** ADR 0010: "one cold play per title"; the pause stands for a viewer reading the page (owner, 2026-11-20, #205: "yes to all"); weighting the full check's Browse pauses toward shorter waits better reflects real clicks, and `--no-head-start` lets a full check test cold-press playback without Head start while restoring the test copy's setting automatically (#1009).
- **Enforced by:** `quickcheck.QUICK_KINDS`, `PLAY_TIMEOUT_S`; `brainrun.BROWSE_PAUSE_S`, `check_visit_answer`, `--no-head-start` (`test_quickcheck.py`, `test_fullcheck.py`).

### How a title is watched

A full check plays 12 base titles (2 popular films, 2 popular episodes, 2 rare or older films, 2 rare or older episodes, and one each of a foreign or alternate name, an anime, a remake's namesake and a daily show) as a quick check plays a title (with the realistic Browse pause mix, or 0 s on every title with Head start off under `--no-head-start`), then reads its video 30 s from the start at about its bitrate (its size over 110 minutes for a film, 45 for an episode) in 5 s reads, followed by 3 seeks (at about 30%, 65%, and 90% of the file) reading 10 s at each spot (60 s total per title), and a read that brings no bytes for 10 s, errors, is short or is the failure video is a freeze (a steady stream slower than the bitrate is not); each watch records its wall time, one that takes more than 2× its planned time is slow watching, reported in its own section and not a fail, and a watch is stopped at 3× its planned time and marked so.

- **Why:** "a play can pass the check and freeze later", since the health check samples only 3 or 7 pieces of a file (ADR 0010; #268, "the exact stall limit is set in the rules"); shortened to 12 base titles with a 60 s multi-seek watch (30 s from the start plus 10 s at 30%, 65%, and 90%) to test seeking across the whole file in less total time while keeping the 10 s freeze limit and 5 s reads (#1009; previously 20 titles with 120 s start and one 30 s middle skip, owner's picks of 2026-11-30, #271); a slow stream is no freeze, yet a viewer sits through its buffering and a watch with no bound could run a full check past its 2 h, so slow watching is reported and a watch is stopped at 3× (owner's pick, 2026-11-30).
- **Enforced by:** `fullcheck.FULL_KINDS`, `watch`, `WATCH_S`, `STALL_LIMIT_S`, `SLOW_WATCH`, `LATE_STOP`, `slow_watching`, `report_lines`, `url_reader` (`test_fullcheck.py`); `brainrun.py drill --full` watches the same way.

### How a full check browses

Between its plays a full check opens 2 other titles' lists and leaves them, finds 1 title by its name on TMDB and opens the top hit's list, plays 1 other title and stops it 15 s into its video to play the next, and plays the next episode after 2 of its TV plays (none after one that had nothing to play or failed, as a viewer would not watch on), each reported apart, reports whether each list it left had its Head start stopped by the next list (one left running is a finding, not a fail; one whose Walk ended on its own before it is not left running; with `--no-head-start`, Head start is off and not begun), and a hard-case title (foreign, anime, remake, daily) with nothing to play is replaced by a new one of its kind, twice at most.

- **Why:** a check browses, searches, picks the next episode and changes its mind as a viewer does, so the Head start is started and stopped as in real use, and hard cases are never set up to fail (#268 stories 5, 12 and 14); scaled to 2 next episodes and 1 stopped-early play alongside 2 browsed lists and 1 search by name to match the 12-title full check (#1009; previously 2 stopped at 15 s and 3 next episodes, owner's picks of 2026-11-30, #271), and a daily show's episode is one that aired 2 to 21 days ago (an older one only when no new show has one): "yes to all 3" (owner, 2026-12-06, #612).
- **Enforced by:** `fullcheck.viewer_plan`, `replacement`, `REPLACE_TRIES`, `head_start`; `brainrun.full_check_all`, `play_check`, `run_viewer_step`, `head_starts_after` (`test_fullcheck.py`).

### Full check scenes

After its 12 base titles and browsing, a full check runs three scenes on newly drawn titles (never searched before, replaced if nothing to play, and counted in `fullcheck.ALLOWANCE_TITLES`): Scene 1 is a 10-minute stress and lag scene with 2 played films and 3 browsed titles (0:00–1:30 quiet baseline on Film A with a quiet seek to 25% at 1:15; 1:30–5:30 peak contention against the dynamic shared 100-connection pool as Film B cold-starts alongside 2 rapid browses at 1:35 and 1:50, Film A makes a busy seek to 60% at 3:00, and Film B seeks to 50% at 4:00 with a 3rd browse at 4:10; 5:30–6:45 a 75 s idle pause on Film A past the upstream 60 s idle timeout; 6:45–10:00 resume and seek to 85% at 8:30) judged against a simulated 30 s video player buffer starting at 15 s (fail on a 10 s freeze, 0 s buffer / rebuffer, busy seek over 10 s, or over 100 external connections; warn on buffer under 5 s or busy seek over 4 s, over 2× the quiet seek); Scene 2 stops only the `kaiju-distributor` process in `kaijuflow-test` mid-film on its own film, where playback must move again within 30 s or fail; and Scene 3 fetches a fresh title's list, clears `play-sessions.json` and `regeneration-groups.json` while the test copy is stopped (instead of waiting 2.5 h, noted in the report), then presses Best, which must search again and play.

- **Why:** to stress concurrent playback, seeking under contention, idle-timeout recovery, mid-film Distributor recovery, and expired-list re-search in real use in 10 minutes rather than a 20-minute linear watch (#1006, #1009, ADR 0019).
- **Enforced by:** `fullcheck.ALLOWANCE_TITLES`, `quickcheck.check_fails` (`test_fullcheck.py`, `test_quickcheck.py`).

### What is a fail

A title fails when no video came while some Source passed, was tried or was left unchecked, when no list or no Play entry came, when the video is the wrong title or episode or its release is not named, or when the video is far too short to be the title, or in a full check when it froze or broke on a seek; a check also fails (even if every video played) when provider connections go even 1 over the plan (noted with when, which title, and by how much), when the Distributor stops on its own without being stopped by the check (noted with when, which title, and what happened), or when a full-check scene fails; and a new allowed word joins the match only once a release a check played shows it, through review, in both copies of the rule and the shared table.

- **Why:** "yes to all 3" (owner, 2026-12-06), to a video under a tenth of the title's length being a fail and to this wording (#611: a check passed UNABOMBER, which had played its sample); "a fail is a fail" (owner, 2026-11-24); a wrong title tests KaijuFlow's name search, Kaiju Search (ADR 0010, #285); going over the plan or an unplanned Distributor stop breaks the Distributor guarantees (#1006, ADR 0019).
- **Enforced by:** `quickcheck.judge`, `quickcheck.check_fails`, `quickcheck.verdict`, `right_title`, `too_short`, `FILM_TAGS`, `SHOW_TAGS`, `odd_word`, `freeze_text`, `clues.release_of` (a maybe film, #359), `livefeed.Connections`, `livefeed.Hunt` (`test_quickcheck.py`, `test_fullcheck.py`, `test_livefeed.py`, the shared table `tests/fixtures/release-names/table.tsv`); allowed words by review.

### What is reported but is not a fail

A slow play (right video after 60 s), a start over 20 s, with what it waited on, a check miss (a Source the health check passed that AltMount refused, or that froze while watched), a Regeneration, a next-episode play's speed (on its own line, apart from the typical title to video), nothing to play (every Source checked said no, or every switched-on indexer down), Scene 1 lag warnings (simulated player buffer under 5 s or busy seek over 4 s, over 2× the quiet seek), and any 0.4.0 feature marked `never came up` are reported and never fail a title or check, a title one indexer missed is judged on the list the others gave, and no extra test second-guesses a Source's reason.

- **Why:** "yes to all 3" (owner, 2026-12-06), to listing a start over 20 s here (#612); "a slow play is not a fail intnernallty but externally to a user it is a given up" (owner, 2026-11-24); "really no Source" is shown, not assumed (#268 story 13); one indexer's outage is not blamed on a title that had Sources (spec #298, #304); a feature that did not arise during a check is not a failure (#1006); Scene 1 lag warnings flag contention slowdowns without failing playback that kept buffering (#1009).
- **Enforced by:** `quickcheck.judge`, `_empty_list`, `SLOW_PLAY_S`, `SLOW_START_S`, `slow_start_text`, `typical_line`; `fullcheck.next_episode_line`; `livefeed.FEATURES_040` (`test_quickcheck.py`, `test_fullcheck.py`, `test_livefeed.py`).

### The verdict and the report

A check passes on zero fails, one stopped by the cap rule, by hand or by a failure has no verdict, and its `report.md` gives verdict and fails first (including any connections over the plan, unplanned Distributor stops, or failed scenes), then totals, the indexer table, provider connections, Distributor health, all 13 effective Distributor tuning settings (value and default), and a line per 0.4.0 feature (`worked`, `failed`, or `never came up`), with no per-title table and no comparison with an earlier check.

- **Why:** "the top prioirty is zero failed plays because thats the whole point of the health checking systems" (owner, 2026-11-24); titles differ from check to check, so speed differences are noise (ADR 0010); connections, tuning settings, and per-feature status document Distributor behavior (#1006).
- **Enforced by:** `quickcheck.verdict`, `quickcheck.check_fails`, `headline`, `render_report`, `connections_report_lines`, `distributor_report_lines`, `distributor_tuning_lines`, `livefeed.distributor_settings_rows`, `livefeed.FEATURES_040`, `fullcheck.report_lines`; `brainrun.quick_check_command` (exit codes; `test_quickcheck.py`, `test_fullcheck.py`, `test_livefeed.py`).

### After a check

After a check, its ticket texts are filed (one per fail and per check miss), `diagnosis.py record <folder>` runs in a worktree and its Casebook changes are committed, `tools/brain/backup.sh` backs it up and the handoff note names it, while fix tickets Diagnosis files during a build wait for the owner.

- **Why:** "Every fail becomes a ticket naming the title" (ADR 0010); the check itself leaves the repo clean; #279's "Building it" keeps fix tickets for the owner.
- **Enforced by:** `quickcheck.ticket_texts`; Diagnosis files a proved Codename: Kaiju cause's ticket itself (`fixing.py`, `--tickets-dry-run`); `unreported.py` lists checks the note misses; the rest by hand.

### A fix is proved by a drill-down

A fix is proved by one `brainrun.py drill` on that one title, live, with the fix in: in the waiting batch's temporary copy before the merge, which counts once the fix is in main as it was played and is not repeated, or after the merge for a fix that did not go through a batch, which marks each suspected cause proved fixed (no failure at all, or only nothing to play, every Source failing its check, for an entry whose fix's acceptance counts that a pass: `accepts: nothing to play`, #362, or only a list that held no Source after every search got a real answer, for one whose acceptance counts that: `accepts: no Source listed`, #469), reopened (any failure after the merge; one in the batch proves nothing) or not marked, and a cause proved on a play that froze is proved fixed only by a drill that watched (`--full`), the command its tickets give.

- **Why:** "Yes, it's good. One's enough." (owner, 2026-12-06, #667, asked whether the one play in the batch's copy before the merge is enough proof, or the title is played again after it). "Its fix is proven by drilling down on that title alone, played again live, not by a new full check" (ADR 0010); a fix that moves the problem does not count.
- **Enforced by:** `brainrun.drill_all`, `drill.py`, `diagnosis.py`, `batchgo.went_in` (`test_drill.py`); `fixing.drill_command`, `quickcheck.ticket_texts` (`test_fixing.py`, `test_fullcheck.py`).

### Diagnosis keeps its records only through its tools

`casebook/index.json` is never edited by hand, an entry claims proved only with a confirming recipe whose Clues all exist, and the diagnosing agent works a Case log only through `diagnosis.py case` commands.

- **Why:** a claim of proof must rest on a test that runs (#281, #287).
- **Enforced by:** `casebook.py check` (`test_casebook.py` checks the repo's Casebook); `caselog.py` (`test_caselog.py`).

### Live Clues only read

Live Clues read Usenet over one read-only connection (STAT, BODY checked in memory) and may search an indexer through the stand-in, on its own empty store and counted against the allowance, and save nothing but their answers.

- **Why:** "yes to all 3" (owner, 2026-11-30), to extending this rule to the indexer searches of the Clue `search-missed-yearless-release` (#320, Case log `nothing-to-play-indexer-page-1ee0d82c`); #279's standing go covers "any live read-only Clues" (#284).
- **Enforced by:** `nntp.Usenet`, `clues.py`; the searches by `diagnosis.live_searches` and `brainrun.StandinSearch` (#320).

### What AltMount streams changes only on evidence

The health check's pass list changes only when a check, a Drill-down or a probe on the AltMount test copy shows AltMount streaming or refusing a kind, a change made on a probe is then proved by a Drill-down and taken back if that fails, and a kind not yet shown either way is probed on the AltMount test copy only when titles fail for lack of a playable Source.

- **Why:** "Number 1, yes." and "4 yes." (owner, 2026-12-03, grilling of spec #530, round 1: Q1 asked whether the probe counts as evidence, the change made on it, a Drill-down proving it and the change taken back if it fails; Q4 asked for ADR 0009's amendment and this rule's wording; #536, after the probe of stored RAR4 sets on the test copy); "proven only" (owner, 2026-11-20, ADR 0009). The list of unproven kinds that stood here was taken out on 2026-12-09 (#744), the owner's pick: it went stale each time a kind was proven, as the stored 7z with a locked header was.
- **Enforced by:** no tool; by hand.

### Retired commands stay retired

A command of the replayed Recording, archived by #273, runs only when the owner asks for it, with `--revive`, and old run folders stay in the archive.

- **Why:** "ARCHIVE THE OLD STUFF AND STOP IT FROM COMING BACK UNLESS WE TELL IT TO" (owner, 2026-11-24, spec #298); ADR 0010 retired the path.
- **Enforced by:** `retired.gate` (exit 5); `test_live_docs.py` fails when a live doc describes a retired command again.

## Building and reviewing

### The test commands

While the repo is public, agents run only quick tests on the laptops (the test files of what they changed, lint, type checks, and the integration suites that fit, by name: `npm run test:integration -- <suite> ...`) and every full run (`npm run check`, `npm run check:brain`, a whole `npm run test:integration`) is GitHub's, on a draft pull request to main that every branch gets at its first push, a spec's ticket's too, and whose tests must all pass before any merge (main has no lock on GitHub: the list of required checks is the gate, `docs/agents/testing.md`, "The required checks"); while it is private, where GitHub runs none, a builder runs `npm run check` and `npm run test:a4` before its DONE and `kf-merge` runs all three in full on the exact commit before every merge; a change to only notes, rules or brain tools skips the integration run in both; and live tests (checks, Drill-downs, every step that uses real indexers or Usenet) are no test runs and stay here, run when their own rules ask, by whoever runs them today.

- **Why:** decided by the owner on 2026-12-11 (#878): every builder ran about 22 minutes of tests here that GitHub ran again on its pull request, where nothing merges before they pass; a tool blocks it, not only this rule. The one full run on GitHub is the owner's decision of 2026-12-06 (#514), and main without a lock there, its checks kept in a list in the repo, that of 2026-12-13 (#933, #939); a change once broke two A4 cases that only its pull request's tests caught (#343).
- **Enforced by:** the guard, which refuses an agent's full run while the repo is public (`testguard.py`, `test_testguard.py`); `kf-wait-agent`, which asks GitHub about a builder's commit (`test_kf_wait_agent.py`); `prwatch.py`, which says GREEN only when every check on `.github/required-checks.txt` passed (`test_prwatch.py`, which also holds the list to the workflows); `scripts/big-test.mjs` (`tests/unit/big-test.test.ts`); while the repo is private: `kf-merge` (`test_kf_merge.py`); which suites fit: by hand.

### The test runners' conditions

Integration and A4 runs test committed code with `src/` left alone while they go, each scenario under 4G and parallel suites each in their own 6G scope.

- **Why:** the runners test `dist/` built from committed code, and parallel agents' suites need their own memory cap ([testing.md](../../../docs/agents/testing.md)).
- **Enforced by:** `tests/integration/run-ci.sh` (STALE-DIST, SOURCE HASHES CHANGED), `in-namespace.sh` (4G); the 6G scope by hand.

### Bytes are compared with assertBytes

Tests compare bytes with `assertBytes` (`tests/integration/parity/bytes.mjs`), never `deepEqual`.

- **Why:** `deepEqual`'s mismatch diff over bytes can take tens of GB.
- **Enforced by:** `tests/unit/byte-compare-guard.test.ts`.

### A test reaches the caller

A test goes through the code that uses the change, not just the new helper.

- **Why:** #131's test passed while the coordinator never used the value (2026-11-15; review-standards.md).
- **Enforced by:** by hand (review).

### KaijuFlow is tested in a check's order

A change that Codename: Kaiju runs at startup or in the background is reviewed and tested in a check's order: the reset restarts Codename: Kaiju with its config kept, and only then does the stand-in start, so at startup no indexer answers.

- **Why:** "do them all" (owner, 2026-11-30, the retro of build-1130): #297's caps fetch failed at every check's startup and then waited an hour, which four agents missed on the belief that the reset wipes the config; only a cold review that read `testbed.py` and `server.ts` side by side found it (review-standards.md).
- **Enforced by:** `tests/integration/caps-at-startup.mjs` (the caps fetch, in that order); for other changes by hand (review).

### Only the owner sets the owner's numbers

A building agent writes a number or rule only the owner can set (a limit, an allowance, how long a check runs) in its report under "For the owner", never into rules.md.

- **Why:** "do them all" (owner, 2026-11-30, the retro of build-1130): #271's builder wrote its own watch numbers and an allowance change into rules.md, and the allowance made the full check refuse itself until the owner picked.
- **Enforced by:** no tool; by hand (the Spec review).

### One list of check kinds

Every tool that writes or reads a check folder takes the check kinds from `checkkinds.py`.

- **Why:** "do them all" (owner, 2026-11-30, the retro of build-1130): #271's full check was refused by the Speed Check page, missed by the fix ticket's drill command and never counted as a last good check, because each tool kept its own list of kinds.
- **Enforced by:** `test_checkkinds.py`.

### A GLOSSARY entry for unbuilt behaviour names its ticket

A GLOSSARY entry that describes behaviour not yet built carries "(from #n)", which that ticket's builder removes when it is built, and no tool rewrites the GLOSSARY wholesale.

- **Why:** "Yes" (owner, 2026-12-02, item 5 of the retro of #394: reviews 3 and 4 found the GLOSSARY's "Try it" and "Search memory" describing behaviour of #391 and #428 not yet built; the owner turned down an automatic rewrite of the GLOSSARY, as a big automatic change would confuse).
- **Enforced by:** no tool; by hand (review).

### Words and ADRs

Output uses the GLOSSARY's terms, and a contradiction of an ADR is said out loud, never made silently.

- **Why:** [domain.md](../../../docs/agents/domain.md), the domain-docs skill's rule.
- **Enforced by:** no tool; by hand.

### Tuning settings live in the app

For now, a tuning setting (a number or a switch someone may want to adjust) goes in the app's settings, seen by everyone, and nothing new is hidden behind the dev switch; the numbers already behind it move into the app in their own ticket.

- **Why:** the owner wants to adjust these from the app's settings without a separate developer mode, for the time being (owner, 2026-12-13, the Wayfinder's charting of the Distributor, #913). Before, the rule kept owner-only tuning in dev: "I think what we want right now for the beta version is to make sure that just everything plays correctly, regardless of time" ... "Maybe just different things for the dev option, but prioritize playing no fails" (owner, 2026-11-30, settings UI grilling).
- **Enforced by:** no tool; by hand.

### A builder's DONE is pushed and checked

A building agent's report ends with one line `DONE <branch> <sha>` naming a pushed commit whose quick tests passed and that GitHub tests ([The test commands](#the-test-commands)), its branch carries no mutation-testing commits, and it never force-pushes.

- **Why:** "Do all 7" (owner, 2026-12-01, the retro of #323): fix323-ui wrote its report with placeholders while its tests still ran, which woke the lead's watcher; it pushed b238085 before `npm run check`, which the byte guard failed; and it left WIP and MUTATION commits, then force-pushed its branch to fold them.
- **Enforced by:** `kf-wait-agent` (`tools/brain/kf_wait_agent.py`, `test_kf_wait_agent.py`: it asks GitHub and the worktree whether the named commit is pushed and clean and whether GitHub's tests on it failed or have no pull request to run for, still running being fine and said, or, while the repo is private, `kf-suite-lock`'s record whether it passed `npm run check` and `npm run test:a4`, and says what is missing or cannot be checked; `--check` asks the same before the DONE), `guard.py` (refuses a force push; `test_guard.py`); which integration suites fit, and no mutation commits, by hand.

### Long agents keep a progress file

Every review or build brief has the agent keep `<name>-progress.md` beside its report from its first step, updated after each part, so an agent cut off by the usage limit resumes from it.

- **Why:** "Do all 7" (owner, 2026-12-01, the retro of #323): the usage limit cut off #323's second review, and its parts were saved only because the lead asked mid-run for progress files.
- **Enforced by:** no tool; by hand.

### Names are searched in Latin letters only

Kaiju Search asks an indexer by names in Latin letters only, never by a native-script name from any place (TVDB, TMDB, AniList or another), not even as a last resort: a native name is only Search Flow's proof, a title no place gives a Latin name asks every ID ingredient at once, and a native name is asked only after the owner says yes on the ticket the Casebook entry "posted under its native name" files with its proof.

- **Why:** "Usenet posts are almost always in Latin letters, #409 showed native names match junk, and #412 garbles Hangul queries" (owner, 2026-12-01, #369); then, when TVDB's native name was found still asked on a miss: "make some safeguard to make sure that it never reverts or this never comes up again, especially since you said it finds junk" (owner, 2026-12-02, grilling `~/kaijuflow-notes/grill-latin-only.md`).
- **Enforced by:** the guard in `UsenetSearcher.search`, where every name query leaves for an indexer (`tests/unit/latin-only-guard.test.ts`), and `tests/integration/title-lookup.mjs`: "a non-Latin name in the list from any place sends no query", "a show TVDB names in another script is never asked by that name, which is only proof", "a show is never asked by its native name, and keeps no release named only the episode tag".

### Code review is Matt Pocock's

A code review runs `/mattpocock-skills:code-review` (its two agents on Opus high unless the owner names another model or effort), never the built-in `/code-review`, and notes and briefs name every skill in full.

- **Why:** "For number 1, let's not go that far. Let's just say that the S rule, is that it always uses map pocock skills code review and not the built-in one." and "For number 1, use it on high, Opus high, unless I specify otherwise." (owner, 2026-12-02, the retro of #394: the handoff note said "the `code-review` skill", so the session started the built-in one).
- **Enforced by:** no tool; by hand.

### A flaky test's fix goes to main at once

A fix to a flaky test goes to main in its own small PR as soon as it is found, holding the test fix only and never a spec's own code, and integration branches take it from main.

- **Why:** "I guess that's good as long as it doesn't break the spec." (owner, 2026-12-02, the retro of #394: `parity-play-time-check`'s millisecond tie failed #473's `discovery-stream` twice while its fix, 016d483, waited about 8 hours on `title-lookup-369`).
- **Enforced by:** no tool; by hand.

## The tracker and git

### Ticket first, order in the tracker

Work gets a ticket before it starts, a Road ticket or spec (in the list the owner approved, or Critical) as a sub-issue of the current Milestone's map so the status board draws it, other work under no map ([issue-tracker.md](../../../docs/agents/issue-tracker.md), "Map"), with its order as native blocked-by links, never a list in the body, and a claimed ticket is assigned as the session's first write.

- **Why:** the work off the Road lost its maps on 2026-12-17 (the owner's decision, #1023): 14 open tickets hung under neither and were on no list. Before: "when I say critical I mean that it breaks the way the milestone would function not just something I like or don't like or how would I decide because I right I don't want it to go on forever" and "I'd like to change the milestone to something else" (owner, 2026-12-06, the grilling of #647: the map changes with the Milestone, so the rule names none). Before: "yes to all except don't delete the old docs archive them somewhere and make note, on 9 okay" (owner, 2026-12-03), the yes to question 1 of the sort of open work (`~/kaijuflow-notes/wayfinder-beta/sort-2026-12-03.md`): the board draws the Road from #484's sub-issues and showed no open Road step while every ticket sat under #183. Before that: an order agreed only in chat is lost, and `frontier.py` reads only the tracker.
- **Enforced by:** `frontier.py` (warns on a "Blocked by" body; `test_frontier.py`); it lists every open ticket that can start, whatever it hangs under (#1023); that a Road ticket hangs under its map: by hand; `kf-now --ticket` claims an open ticket nobody holds (#620; `test_board_now.py`).

### One home per rule

A rule is written only in this file, as one sentence, why and enforced by, and every other doc (the runbook, the handoff note, GLOSSARY.md, the ADRs) links it by name.

- **Why:** the 2026-11-24 audit found most rules in three to five places, and one gone stale made an agent ask the owner for a step ADR 0010 had retired (spec #298 stories 42–45).
- **Enforced by:** the rules check (`rulescheck.py`, `test_rules_check.py`: every rule names its enforcer, a tool or test as code or "by hand"; no rule or runbook line names an indexer or a retired command; no page names a rule this file does not have); `/srule` writes a new rule here (#310).

### Check before claiming

Before a behaviour change goes into a ticket or to the owner, it is checked in the code that uses the value, not just the line that sets it.

- **Why:** written in [issue-tracker.md](../../../docs/agents/issue-tracker.md) without its incident.
- **Enforced by:** no tool; by hand.

### Every pushed PR is watched, and plan PRs merge on green

CI state is read with `prwatch.py`: right after a push `prwatch.py <n>` runs in the background on the pushed commit (`--sha <commit>`, or run from a checkout of the PR's branch, #392), and on GREEN (every check on the list of required checks passed: `docs/agents/testing.md`, "The required checks"; main has no lock on GitHub) a PR the plan names is merged at once (`gh pr merge <n> --merge --match-head-commit <commit>`, the commit that was GREEN) and the owner told in one line, on RED fixed or reported; once the repo is private, `kf-merge <n>` in the background tests and merges it instead, and is the only way onto main.

- **Why:** "if its not a fail why say it", then "can we make that permanent" (owner, 2026-12-06, #683: `gh pr checks` ends in an error while a check still runs); "make sure it knows when things are ready to merge i had to ask" (owner, 2026-11-23); "dont even wait for me to say go to merge just do it if green and part of plan" (owner, 2026-11-20); on 2026-12-02, in a GitHub outage, `gh api .../actions/runs?head_sha=...` showed 0 runs while the PR's check runs had passed, and PR #394 was closed and reopened for nothing (retro of #394).
- **Enforced by:** `prwatch.py` (`test_prwatch.py`); the guard refuses CI read by commit and `gh pr checks` (one look: `prwatch.py <n> --now`) (`test_guard.py`, `CiStateTest`), every way onto a private main but `kf-merge`, and, in a public repo while Power Test is on, a push straight to main, `--auto`, and a merge that names no commit, has a message of its own or still lacks something (`mainguard.py`, `test_mainguard.py`, `test_powertest.py`).

### Merging into an integration branch

A build merges each ticket's branch into its integration branch (one draft PR to main closing all its tickets) in a merge worktree with `git merge --no-ff`, runs `revcheck.py` against every earlier ticket merge and the tests that fit the merge ([The test commands](#the-test-commands)), pushes after every merge, so that GitHub runs every test on the draft PR, comments "merged into `<branch>` at <sha>" on the ticket, closes the ticket's own draft PR, which was only for its tests (GitHub tests only pull requests to main), and watches the draft PR with `prwatch.py`, whose RED stops further merges until it is fixed.

- **Why:** "Do all 7" (owner, 2026-12-01, the retro of #323): the draft PR's CI tests the branch merged with main and went red at 04:04 on main's new tests, but nobody watched it until the lead's own merge of main about two hours later; `check:brain` does not compile; twice a builder's squash undid a merged ticket (#326 undid #332, #336 deleted #329). Saving as it goes lets a stopped session resume from the branch, the ticket comments and the note (#279).
- **Enforced by:** `revcheck.py` (`test_revcheck.py`), `prwatch.py` (`test_prwatch.py`); the order by hand.

### Close when done

A ticket is closed in the session its work is done, with a done comment, and a parent whose last sub-issue closes is closed in the same session with a summary, except a Milestone's map, which only the owner's yes to "is it finished?" finishes and no session closes by hand.

- **Why:** "Yes, it can tell it's finished, but it should ask me, I guess, to confirm. Uh typing that milestone finished could be confusing because it might not know which one finished, right?" (owner, 2026-12-06, the grilling of #647: the rule as it was let a session close a Milestone with its last ticket, without the owner's yes). Before: written in issue-tracker.md without its incident; an open ticket whose work is done stays on the frontier (`frontier.py`).
- **Enforced by:** by hand (a PR's closing keywords); `milestone.py finish` refuses a Milestone whose Done list is not met, and the next switch closes its map (`test_milestone.py`).

### Only the owner sets the Milestone

Only the owner sets, changes or finishes a Milestone, by typing `/milestone` and saying what they want or by their yes to "is it finished?": no session, agent or tool starts `/milestone`, picks a Milestone, changes an approved Done list or moves a milestone label by itself.

- **Why:** "No, I'll initiate the the milestone skill and then I'll t say everything I was just saying out loud and then it will know and then follow that workflow." (owner, 2026-12-06, the grilling of #647). Before: "No, you don't get to change the milestone. I'm the one who has to do that explicitly." (owner, 2026-12-02, after a session labelled map #484 as the current milestone while writing spec #501; the label was taken off).
- **Enforced by:** Claude Code starts the skill only for a typed line (`disable-model-invocation` in `tools/brain/skills/milestone/SKILL.md`); typing it through `kf-next --raw` or herdr, and running `milestone.py` without the owner's word: by hand.

### Only the owner publishes a Version

Only the owner publishes a Version, against the bar the owner alone sets for that Version, written on its ticket, and with no bar there is no Version: no session, agent or tool sets a bar, reuses an earlier Version's bar or publishes.

- **Why:** "For each version, I decide what the bar is independently of any other version, and I'm the only person who ever publishes." and, to one ticket per Version with the owner's bar on it and no bar meaning no Version: "Yes." (owner, 2026-12-03, the grilling of #492; ADR 0018).
- **Enforced by:** `guard.py` refuses pushing or moving a Version tag, publishing a GitHub release, starting the publishing workflow, "Publish a Version" (`.github/workflows/publish-version.yml`), and pushing Codename: Kaiju's image from this machine, which only that workflow does (`test_guard.py`, `PublishVersionTest`); the workflow runs only for the repo's owner (`publishversion.py`, `test_publishversion.py`); setting or reusing a bar, and the guard's known limits, by hand.

### A Version passes on the blank machine first

No Version is published before its Kaiju Version Helper passed on the blank test machine with that draft's exact files: the update from each older Version that has the Updater, and a forced failure that goes back by itself with the settings kept.

- **Why:** no Version goes out to people until its updater has worked on an empty computer (owner, 2026-12-06, #707).
- **Enforced by:** `signversion.attach` puts the owner's signature on a draft only after `versiontest.py` passed with that exact draft, and installed copies of Codename: Kaiju take no Version without it (`test_signversion.py`); the order before publishing (DEVELOPING.md, "How a Version is made", step 4) by hand.

### Only the owner pushes to the app's public repo

Only the owner puts anything into the app's public repo (pushes of branches and tags, and the pull requests that push them): agents build and check the clean copy in the Lair and hand the owner the command, which the owner types with `! ck-owner` in the session (first `! ck-owner git -C ~/code/Codename-Kaiju push origin main:version-X.Y.Z`; every line in order: DEVELOPING.md, "The way in").

- **Why:** the owner alone decides and does what goes public; agents get it ready but never send it, even with the owner's yes (owner, 2026-12-09, after the app's first push, #718).
- **Enforced by:** `appguard.py` refuses an agent's push to the app's repo even when it passes every other check, and a `gh pr create` that would push there (`test_appguard.py`, `owner_only`); the GitHub key lock: the agents' key cannot write to the app's repo, so GitHub itself refuses their push, and only the owner's own key, locked with their passphrase, can, through `ck-owner`, which `appguard.py` refuses to agents (`test_appguard.py`, `OwnersKeyTest`); the guard's known limits, by hand.

## Secrets and the guard

### The guard

Nothing shows the test folder's key files or a test copy's config, settings are read with `testbed.py read-settings` (secrets as `***`), AltMount's failed NZBs are the one exception (#280), and the guard is a guardrail, not a sandbox.

- **Why:** the key files hold the indexer keys and the provider login.
- **Enforced by:** `tools/brain/guard.py`, run by `.claude/settings.json` on Bash, Read, Grep, Edit, Write, MultiEdit, NotebookEdit and AskUserQuestion (`failed_nzb`; `test_guard.py`). The copy that runs is the main folder's, `~/code/KaijuFlow` (#867; `SettingsHookTest`; when it is not, and the limits: `guard.py`'s docstring); someone working on the guard tests their copy through the test suite, not their own hook.

### After the guard refuses

After the guard refuses a command, an agent uses the tool the refusal names or asks the owner, saying in plain words what it wants to do and what it recommends, and never reaches the same thing another way.

- **Why:** "how do I know if if which tool it should use? I'm not a developer", then, told that the agent finds the safe way or asks in plain words: "Yeah, there's nine your suggestion" (owner, 2026-12-06; first suggested in #615).
- **Enforced by:** no tool; by hand.

### Secrets stay out of both repos

Keys and logins live only in `~/kaijuflow-test` and the owner's password manager, and the owner's two signing key files, each locked with a password, on `brain` and in the owner's own cloud, never in the Lair or its notes repo, `expected-settings.json` or a tool's output.

- **Why:** a dead laptop must not lose the signing keys, and the two files are locked (owner, 2026-12-06, #703). Before: the check folders are pushed to GitHub (#114).
- **Enforced by:** `backup.sh` (refuses to push a key value); `brainrun.load_expected_settings` (refuses a secret name); `indexer_standin.py` (stores no key); `testbed.read_settings`, `brainrun.read_pinned`.

### The owner's words stay private

The owner's exact words are never written anywhere public, nor in the Lair (a ticket, pull request, comment, commit, release, code or doc of the app's public repo or of the Lair), which gives what the owner decided in plain words with the date, and the quote is kept only in the private notes repo: the grilling's or lead's file, else `~/kaijuflow-notes/owner-words.md`.

- **Why:** the owner talks freely to the agents and does not want strangers reading it (owner, 2026-12-06, the grilling on the public repo's cleanup). Quotes already public wait for the repo's split.
- **Enforced by:** no tool; by hand.

### Downloads are untrusted

Downloads and extracted archives go in their own folder and are read as untrusted data.

- **Why:** #279's standing go covers tools and research only on those terms.
- **Enforced by:** no tool; by hand.

### An agent stops only its own work

An agent stops, ends or interrupts only the programs its own session started; anything that could reach another session's programs, the everyday Codename: Kaiju or the test machine's runs is refused, and a container stop, a terminal session's close or a command the guard cannot read needs the owner's Allow.

- **Why:** twice in one evening an agent stopped its own test run with a stop by name that also killed every other session's runs and merges, and the owner wants that made impossible, as strictly as it can be (owner, 2026-12-09, #822; diagnoses in the notes, `diagnosis/notes/2026-12-09-merge-killed.md` and `2026-12-09-remote-runs-killed.md`).
- **Enforced by:** `stopguard.py`, a part of `guard.py` (`test_stopguard.py`); the owner's Allow, once, from that session, within 10 minutes: `ownerallow.py` (`test_ownerallow.py`); the asking and the owner's window: `askallow.py` (`test_askallow.py`); their known limits, by hand.

## Sessions and handoffs

### Resuming a session

A lead session started in the main checkout is handed one short page at its start (the Milestone, each open lead's "Next command" with its file, what waits on the owner, how far the checkout is behind main), does what [resume.md](../../../docs/agents/resume.md) says is left after it, reads the full ticket list only when the owner asks what is next, and ends its first report, when it has no task, with what to type next (a ticket in plain words, such as `work on #493`).

- **Why:** "i want to get rid of /kf now and also review all the other changes we made to save context update any old rules yes srule" (owner, 2026-12-06); "I think we should just get rid of uh KF altogether because the new status board and all that milestones and all the things we're doing pretty much replaces it, right?" (owner, 2026-12-06; the old start's steps cost a session about 14k tokens). Before: the written records carry the work from one session to the next.
- **Enforced by:** `session_page.py`, a SessionStart hook (`test_session_page.py`, #663), hands over the page; the rest by hand.

### The handoff note holds state only

The handoff note is `~/kaijuflow-notes/NEXT_SESSION.md`, a short index (Goal, one "Next command" line per open lead, state no lead owns), plus one file per open lead, `~/kaijuflow-notes/leads/<ticket>.md`, each replaced, not appended, and holding only the current state (no rules); a session reads its start page and only its own lead's file; the note is pushed straight to the notes repo's `main` after every check and merge, stopped checks too, pulling first; every session that leads a spec or a side job keeps its state in its own lead file, and only there, until its work is complete (what is left issue by issue, where each piece is saved by branch and sha, progress file or patch, and the exact resume steps), commits and pushes all its work, or saves it as a patch in the notes repo, before a pause or a closed pane, and when the work is complete removes its file and its "Next command" line.

- **Why:** "Two questions for me one yes, two yes." (owner, 2026-12-06, one: change "reads the index" to "reads its start page", which gives the index in short, #669). Before: "update any old rules yes srule" (owner, 2026-12-06), for the split of the note: "why not do all 4?" (owner, 2026-12-03; a fresh session started near 75k tokens, partly because every lead read every other lead's section, 93 lines, about 9k tokens). Before: "save everything I need to save to resume everything in the handoff note for each new session until they done"; "YES SRULE UNTIL THEY COMPLETE" (owner, 2026-12-02: a pause until the allowance reset found a fix commit never pushed (#416) and a builder's edits uncommitted (#354)). Earlier: #117; a note pushed after every merge lets a stopped session resume (#279); rules kept in the note went stale beside this file (spec #298 story 45).
- **Enforced by:** `unreported.py` (checks the note misses, dated by the index or any lead file); `kf-next` refuses an index or own lead file not pushed or over 4,000 characters (`test_kf_next.py`); `kf-save-notes` pushes only the files a session names, taking in what origin has first (`test_kf_save_notes.py`, #665); each session's lines and saved work by hand.

### Fresh sessions at stopping points

A session carries on with the next job until its context passes about 100k tokens; then at the next good pause it compacts with `kf-compact` when the same job goes on, or, when the job is finished, updates its own lead file and its "Next command" line in the index, pulls, pushes the note and runs `kf-next "<task>"`; from 150k it does so at the first safe moment; past 100k with a question left 50 minutes without an answer it saves the question, compacts and asks it again; never mid-check, mid-merge or while the owner is typing, never with a question or alert open except in that 50-minute case, no handoff in a parallel build whose plan does not say so, and when the next step needs the owner it stops and `kf-alert`s instead.

- **Why:** "Yes." (owner, 2026-12-06, asked to put the smart compact's numbers in as a srule: 100k, 150k and 50 minutes; #673). Before: "if we have slow context and we're able to do sessions longer then yeah switching less often makes sense as long as maybe you can do some type of smart compact hook", then "update any old rules yes srule" (owner, 2026-12-06: "we're using so much just going to new sessions"). Before: "i want it to give me logical places it clears and starts a new session automatically"; "i dont want to have to type or hit enter" (owner, 2026-11-23).
- **Enforced by:** `kf-next` (refuses uncommitted changes, an index or own lead file not pushed or too long, a live check, a merge, an open question or typed text); `ctx_nudge.py` has a lead compact or hand off (from 100k tokens at a good pause, from 150k at the first safe moment, #673); carrying on until then, by hand.

### Alerts and questions

Every question to the owner, in any session (a grilling, the Wayfinder, a retro or any other), is put in the chat, never in AskUserQuestion's boxes, at most four at a time, its facts checked first and explained in enough detail for someone who is not a developer to choose well, with `kf-ask "<question>"` beside it, cleared with `kf-ask clear` once answered, and the voice alert `~/.local/bin/kf-alert "<what to type next>"` is raised only when a long run or build stops for the owner, never for a question in a conversation the owner is having.

- **Why:** "I always want to be asked in the chat for any session, like grilling, wayfinder, retro, whatever, and I want it to give me detailed information since I'm not a developer. so I can make an accurate choice." and "Number 3, make it an S rule." (owner, 2026-12-06, the Beta retro, #595: rounds of 7 to 12 questions lost answers, and an open question box held up the Installer's lead for 22 minutes). Before, for grillings alone: "I want to talk here in one long voice to text"; "12, yes. Every grilling questions in chat." (owner, 2026-12-02, the Wayfinder's grilling). On alerts: "Sending me alerts for the voice about Wayfinder questions", then "No voice when I'm here" (owner, 2026-12-02, during the Wayfinder's grilling); before that, the owner may be away from the screen (#183: a blocked pane is answered, otherwise `kf-alert`).
- **Enforced by:** `guard.py` refuses AskUserQuestion (`test_guard.py`); the rest by hand.

### An owner's answer is written as given

With more than one question open, a bare "yes" or "no" is asked about before anything is written, and an owner's decision in the tracker says only what the owner decided, with the date.

- **Why:** "Do all 7" (owner, 2026-12-01, the retro of #323): the lead took a "yes" as the answer to the other open question and posted owner confirmations on #338 and #323 the owner had not given.
- **Enforced by:** no tool; by hand.

### Research has one home

Every research note, with its brief and its downloaded sources, is kept in the notes repo's `research/` folder and listed in that folder's index, never in the Lair or another notes folder.

- **Why:** "Do you not have any of the research we did for the other stuff?"; "Let's make a S rule that all research is stored somewhere" (owner, 2026-12-01: research for recipes was about to redo Diagnosis research kept in another of four places).
- **Enforced by:** by hand until #421 builds its check.

### Grillings live in the notes repo

A grilling's answers file (`grill-*.md`) is kept in the notes repo (`~/kaijuflow-notes/`), never in the Lair.

- **Why:** "Yes" (owner, 2026-12-02, item 5 of the retro of #394: four grilling files at the repo root rode on `title-lookup-369` to one merge from main, and fix-up 3 moved them to the notes repo).
- **Enforced by:** `grillcheck.py` (`test_grill_check.py`, in `npm run check:brain`; #480).

### Finished agents' panes close at once

A finished agent's pane closes at once when its work is merged (a spec's builder: into the integration branch, and pushed), everything is saved and nobody needs the agent any more, and none stays open to be read: what it has for the owner first goes to its lead, which tells them, or, with that lead gone, on the status board, with a `kf-alert` when it is a question.

- **Why:** "Closing it at once is the new S rule, but have the agent before it closes give any relevant information to the lead uh agent that doesn't close so I know what it said so I have information. Or have it tell me something somewhere else so I can read it. But I don't want all these agents open." (owner, 2026-12-06). Before, the same day, with one to read left open under a red line: "I think it should close the agents not 30 minutes but immediately uh after it's merged and everything saved and whatever it doesn't need them anymore. Um unless it needs me to read something. And if it does need me to read something, it should ad alert me or make a red thing or something." and "I'm tired of always having to wonder w if agents can be closed or not." (owner, 2026-12-06, with 20 helpers open and 2 working; then "Yeah, S rule, yes."). Before, 30 minutes after the merge: "yes to all srule" (owner, 2026-12-06, asked whether a helper's window should close 30 minutes after its work is merged; #663). Before, at the handoff: "it was okay that they closed, because sometimes I don't ever know whether if a pane can be closed or not, and I always have to ask, and it has to figure it out. But it was closing so fast that I didn't have a chance to read it" and "yeah, I guess we can go with A for now. I can always change that in the future." (owner, 2026-12-02, the retro of #394).
- **Enforced by:** `kf-close-panes` (`tools/brain/kf_close_panes.py`, `test_kf_close_panes.py`), run every minute by the systemd user timer `kf-close-panes.timer`; a pane it cannot judge stays open and is closed by hand (`kf-close-panes --dry` says why).

### The Wayfinder runs on Opus high

A session that runs `/mattpocock-skills:wayfinder` runs on Opus 5.5 at high effort (`--model opus --effort high`), whichever session or tool starts it.

- **Why:** "Well, then we should just default do Wayfinder Opus 5.5 on high. Always do Wayfinder on that. thats a srule" (owner, 2026-12-02, after weighing Opus max and Fable medium for the road to a usable beta).
- **Enforced by:** no tool; by hand.

### Note to self is an idea for later

When the owner says "note to self", what they say after it is an idea for the app's future: it becomes one GitHub issue labelled `idea`, on no map and with no triage label, its body giving the idea in plain words with the date, and it is not worked on until the owner picks it up.

- **Why:** "I'll be able to say note to self, and then after I say note to self, whatever I say after that goes into ideas I have for future things for the app." and, for where: "A GitHub issue each" (owner, 2026-12-02, picked over a line on map #484 and a notes file, since GitHub already holds the plans for after the Beta).
- **Enforced by:** the status board shows only the current milestone's steps and `side-quest` and `chore` issues, so an `idea` issue is in none of its work (#501); `frontier.py` leaves `idea` issues out of its list (`test_frontier.py`); writing the issue, by hand.

### The lead session says what it is doing

The session leading Codename: Kaiju's work writes, at every step, what it is doing, what comes next and who that waits on, and writes it when the owner pauses something, where the status board reads it.

- **Why:** "when it shows what's happening now, it makes it look like nothing's happening" (owner, 2026-12-03, of the board while a session ran #274's checks: `~/kaijuflow-notes/status-board-gaps-2026-12-03.md` rows 1, 2 and 13a); and, asked whether this is a standing rule: "Yes." (owner, 2026-12-02, the status board grilling, `~/kaijuflow-notes/grill-status-board.md` round 5).
- **Enforced by:** `kf-now` (`tools/brain/kf_now.py`, #505) writes it, and the status board shows it as the current objective and in its strip; `docs/agents/resume.md` ("Say what you are doing") and the build brief have the lead run it at each step; running it, by hand.

### Times are told in 12-hour US Central time

Every time an agent tells the owner, in the chat, a question, an alert or a page the owner reads, is given on the 12-hour clock in US Central time (8:59 AM CST), never in UTC or on the 24-hour clock.

- **Why:** the owner reads times on their own clock, and a UTC or 24-hour time has to be worked out before it means anything (owner, 2026-12-09, after a progress reply gave a run's start in UTC).
- **Enforced by:** no tool; by hand.

### The owner is told what is being done, not a tool's name

Whatever an agent tells the owner, in the chat, a question, an alert or a page the owner reads, says in plain words what is actually being done (the tools' own tests run, a film is played through the provider) and never names it by a tool's or a command's name such as "brain check", "brain tests" or "check:brain".

- **Why:** a tool's name means nothing to the owner, who is not a developer, and they had to ask what one meant (owner, 2026-12-09, during go 3 of the split, #718).
- **Enforced by:** no tool; by hand.

### A status is read from GitHub first

Before any status for the owner, the session reads the live state of the pull requests and tickets in play from GitHub, compares it with the notes, says which notes were out of date and brings them up to date, and lists as waiting on the owner only what the owner has not answered in that conversation.

- **Why:** statuses built from notes alone were wrong: finished work was called stopped and answered questions were listed as still waiting on the owner (owner, 2026-12-09, #718).
- **Enforced by:** no tool; by hand.

### Notes, labs and reports live in the notes repo

Every note, research file, grilling, lab, benchmark, report, diagnosis and working write-up goes in the private notes repo (`Lair-Notes`, at `~/kaijuflow-notes`) in a clear folder and is committed and pushed there, never left only in temporary chat folders or mixed into the Lair, while app code and permanent docs stay in the Lair and secrets stay out of both repos ([Secrets stay out of both repos](#secrets-stay-out-of-both-repos)).

- **Why:** keeping all notes, labs and reports in one private repo makes everything easy to find, keeps private work out of the code repo and prevents work from being lost when a chat session ends (owner, 2026-12-13).
- **Enforced by:** no tool; by hand.

### A number told to the owner says what it is

Every number an agent gives the owner as a name, of a pull request, a ticket, a commit, an ADR or a check, in the chat, a question, an alert or a page the owner reads, comes with a few plain words saying what it is, each message anew (#977, the fix for the play button showing the failure video on an old list).

- **Why:** a bare number means nothing to the owner, who would have to look it up or remember it from an earlier message (owner, 2026-12-16, after a status asked about a pull request by its number).
- **Enforced by:** no tool; by hand.

### The owner's message is answered first

When the owner writes, the lead answers them in its next words, before any more work, and waits for nothing longer than a minute in the foreground: a longer wait runs in the background.

- **Why:** the owner asked three times in a row and got no word, because the lead sat in an eight-minute wait during the release of 0.4.0; without an answer they cannot tell whether anything still goes on or what to do next (owner, 2026-12-17).
- **Enforced by:** no tool; by hand.
