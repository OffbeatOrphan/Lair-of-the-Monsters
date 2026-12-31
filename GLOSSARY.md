# Codename: Kaiju

Codename: Kaiju is the owner's maintained fork of an upstream Usenet addon. It finds Usenet releases for a title, checks they are complete, and hands them to a backend that turns them into a playable video.

## Language

**Codename: Kaiju**:
The owner's maintained fork of the upstream addon at v1.4.1, continued because the original is no longer maintained. It was called KaijuFlow until the split (#718): the same app. That old name stays only for the past and in folder names (`~/code/KaijuFlow`, `~/kaijuflow-notes`).
_Avoid_: KaijuFlow (for the app today), KF (in docs), UU fork

**Lair**:
The owner's home repo, `OffbeatOrphan/Lair-of-the-Monsters`, public until the owner says otherwise: the app's code with everything only its making needs (the speed-check and agent tools, the agent pages, the tickets and pull requests). The app's public repo, `OffbeatOrphan/Codename-Kaiju`, gets a clean copy of the app from it and nothing else. Its notes are in a private repo, `OffbeatOrphan/Lair-Notes`. Both were renamed in the split (#718); their folders keep their old names.
_Avoid_: the KaijuFlow repo, the home repo (in docs)

**Upstream**:
The original project at v1.4.1, which Codename: Kaiju was forked from and no longer tracks (its own files: `docs/upstream/`). Codename: Kaiju carries none of its names or branding (#340).
_Avoid_: upstream's name (when you mean Codename: Kaiju), original

### The app's names

Since 0.5.0 the settings app, the release notes and the live check page (`tools/brain/livepage/page.html`) call some features by names of their own, listed with the other feature names in `tools/brain/plain-words.txt`. The code's names, the docs and the checks keep this page's word, which has the full entry; the app's name has a short one pointing at it. The table names every feature on that list whose name differs from this page's word, and where users meet it (the settings app is `ui/src/`).

| App name | This page's word | Where users meet it | In the code |
|---|---|---|---|
| Biome | Device profile | settings app, release notes | `deviceProfiles`, `src/config/deviceProfiles.ts` |
| Ambush | Head start | settings app, release notes, live check page | `play.whenToResolve`, `headStart` |
| Unravel | Unscramble | release notes only | none since 0.9.0: part of Prepare |
| Taste Test | Health check | release notes, live check page | `check` in `src/backends/kaiju.ts` |
| Dredge | Kaiju Search | release notes only | `src/addon/kaijuSearch.ts` |
| Poke the Beast | Try it | settings app, release notes | `by: "try-it"`, `/setup/try`, `ui/src/app/setup/TryIt.tsx` |
| Field Notes | Detailed log | settings app, release notes | `detailedLog` |
| Yamata Reactor | Distributor | settings app, release notes, live check page | `distributor/`, `src/distributor/` |
| Egress | Gate | settings app, release notes | `distributor/crates/reactor/src/gate.rs` |
| Forewatch | Forewatch; only the code says check ahead | settings app, live check page | `check_ahead`, `check_ahead_inflight`, `distributor/crates/reactor/src/checks.rs`, `src/play/pieceCheck.ts` |

Pulse Hunt, Regeneration, Source and the Installer have one name everywhere. **Stalk** is on the list too, for the Hunt, but nothing users read uses it yet.

**Biome**:
The app's name for a **Device profile**: the cards on the Biomes page, the Install page's install links ("One for each Biome") and the Biome named beside each of the Status page's Recent plays. What it plays, and in which order, is said by its **Biome's answers**.

**Ambush**:
The app's name for the **Head start**: the Playback page's switch. Until a press it downloads at most 3 NZBs from each **Indexer** for a **Showing**, so that looking around does not use up the day: an indexer's own number in its Rate limits replaces the 3 (`rateLimits.ambushGrabs`; 0: no limit). A download that fails counts; an NZB that is here already, or on its way, does not. An indexer at its number has not refused: it is passed by, and a **Release** it shares with another indexer is taken from that one. When only Releases that wait for such indexers are left, the Ambush ends. That is no failure: none of them is dead or counted as tried, and no **Backup indexer** is asked because of it. Any press of the title lifts the number at once.

**Unravel**:
The release notes' name for **Unscramble**.

**Taste Test**:
The release notes' and the live check page's name for the **Health check**.

**Stalk**:
On `tools/brain/plain-words.txt` as a name for the **Hunt**, but neither the settings app nor the release notes use it yet.

**Dredge**:
The release notes' name for **Kaiju Search**.

**Poke the Beast**:
The app's name for **Try it**: setup's step 4, "Poke the Beast and install", and the mark on its showings on the Status page.

**Field Notes**:
At the Hub, the app's name for the **Detailed log**: the Status page's switch. In Orochi Player, the player's own log, always on and only on its computer: one line for every showing, and the last events before it when something went wrong; no address or key in it.

**Yamata Reactor**:
The app's and the release notes' name for the **Distributor**: the Playback page's section of its settings.

**Egress**:
The app's and the release notes' name for the **Gate**: its group of settings in the Yamata Reactor's section.

**Forewatch**:
The check in the background that every piece of the copy that would play is at the provider, behind everything else, so a hole is known before a film stops at it. It begins when the **Head start**'s video is ready, or at the press when there is no Head start, and goes on while the video plays; the pieces the Gate found are not asked for again. Before a press it asks for up to 500 pieces at once (`check_ahead_inflight`), but no more than playback's connections times the piece checks on each; from the press on, and while anyone watches, 4. Another title's list from the same **Device profile** ends it before a press. A run of missing pieces as long as the page's "Big hole threshold" marks the copy dead, once the film or the check has ended. On by default; its switch is in the Yamata Reactor's section (`check_ahead`). In the code: check ahead (`checks.rs`, `check_ahead.rs`, `src/play/pieceCheck.ts`); in the step lines: `forewatch`, and `check_ahead_hole` for a hole it found (#1431).
_Avoid_: check ahead (outside the code), full check (a kind of live check), pre-check

### Versions and the Beta

**Version**:
One numbered Codename: Kaiju, checked against the bar the owner sets for it alone and published on GitHub only by the owner, which the Installer installs and the Updater moves to; the Beta is 0.1.0 (ADR 0018).
_Avoid_: release (a Release is one upload of a title), build, drop

**Test Version**:
A Version numbered as a test (`0.1.0-test.1`) and published as a GitHub pre-release, only to prove the Installer and the Updater on a blank test machine, and never offered by the Updater to an everyday Codename: Kaiju.
_Avoid_: beta (that is the first real Version), preview, nightly

**Dev switch**:
The one setting that turns on what only development needs: Diagnosis's recording, extra logging and the owner's tuning numbers; off in a Version, on in the test copies.
_Avoid_: debug mode, developer options

**Detailed log**:
The Status page's switch that lets Codename: Kaiju's log name titles, releases and usernames; off unless turned on to find a fault, and on in the test copies. With it off, a title another program repeats in its own error text is left out too. Saved keys and passwords, install links and what follows an address's `?` are never in the log, on or off. In the app: Field Notes (`detailedLog` in the code).
_Avoid_: verbose, debug log, the Dev switch (that one adds lines for development and has no switch in the app)

**Installer**:
What puts a Version of Codename: Kaiju on a Linux computer from one command copied from the Version's Release page, once, using the Docker already there (ADR 0016).
_Avoid_: auto-installer (upstream's scripts), setup (that is first-time setup inside Codename: Kaiju)

**Updater**:
What tells the owner a newer Version is out and, when the owner clicks, moves Codename: Kaiju to it, keeping its settings and going back by itself when the new Version fails its check (ADR 0017).
_Avoid_: upgrade script, auto-update (when it asks first)

**Clean copy**:
Codename: Kaiju's own files, taken from the Lair at one commit without the Lair's tools, notes and pages, and put as one new commit in the folder that goes to the app's public repo. Each Version is built from one. It is **proven** when exactly these files passed in the Lair every test the public repo runs on a pull request, and nothing of it is public before that.
_Avoid_: mirror, export, "copy" alone where the settings' copy or a test copy could be meant

**Blank machine**:
The empty test computer, a virtual one put back to nothing before each step, on which a Version is tried before the owner publishes it: the update from the newest published Version, then a forced failure that must go back by itself with the settings kept (ADR 0017).
_Avoid_: test copy (that is Codename: Kaiju for the checks), clean machine, VM (in docs)

**Lookout**:
What looks at everything public in the app's repo and its account as a stranger does, without a login, after each push and once a day, and warns the owner when anything old or private is there, or when a published Version is not what its last search saw. When it cannot look at all of it, it says "cannot tell", never "clean".
_Avoid_: monitor, scanner, watcher (that one waits for a pull request)

**Kaiju Version Helper**:
The small service the Installer sets up on the laptop, outside Docker, run as root from a program only an administrator can change; "the helper" for short. It tells Codename: Kaiju the laptop's address, keeps the laptop awake while a video plays, and looks for a newer Version when it starts, every hour, and at once when **Check now** is clicked on the Account page, reading only the few fixed files Codename: Kaiju leaves for it, as data (ADR 0016, ADR 0017). Every Version carries its own, which does the update to that Version, tested on a blank machine before the Version is published.
_Avoid_: daemon, sidecar (it is not a container), updater (the Updater is the whole feature)

**Rescue program**:
The second small program on the laptop, beside the Kaiju Version Helper, which does no internet work: it puts the last working helper back when a new one does not work, and swaps in a helper Codename: Kaiju fetched when the owner's signature is right (ADR 0017).
_Avoid_: second helper, watchdog

**Beta**:
The first Version the owner installs from GitHub with the Installer and uses every day, on the laptop and on the TV over home Wi-Fi.
_Avoid_: release candidate, v1, "beta" for a test image

**Milestone**:
A destination the owner picks for Codename: Kaiju, such as the Beta. One is current at a time; the owner can switch at any moment, by their yes to one plan, which pauses an unfinished one. It is finished when its Done list is met and the owner confirms it, even with tickets left over.
_Avoid_: goal, target, release (a Release is one upload of a title)

**Done list**:
What must be true for a Milestone to be finished, each line something that can be checked; only the owner changes it once approved.
_Avoid_: bar (a Version has a bar), definition of done, acceptance criteria (a ticket has those)

**Critical**:
Said of a problem that is proved to stop a line of the current Milestone's Done list from being met. Once the owner has approved the Road, only a Critical problem is added to it; the owner is told at once, and its fix waits for their go.
_Avoid_: "critical" for a matter of taste, or for a fault that breaks no line of the Done list

**Road**:
The work, in build order, that takes Codename: Kaiju from today to the current Milestone: drawn by its map, shown first on the status board.
_Avoid_: roadmap, plan, backlog

**Path**:
One line of work on the Road: steps linked by what waits on what. The Road can have several Paths, worked side by side, and each ends at the Milestone. A spec's step opens into its tickets, one list in Steps.
_Avoid_: track, lane

**Barrier**:
The point on a Path where the steps after it wait for one step to be done; it lifts when that step is done.
_Avoid_: gate, frontier

**Side quest**:
A ticket that is not on the Road, is free to start, and conflicts with nothing on the Road; it starts only when the owner picks it. Several picked as one group run to the group's end, those whose turn comes later **next in line**. It stops and is saved when it gets in the Road's way.
_Avoid_: side work, side project, filler

**Available**:
A side quest the status board offers and the owner has not accepted: free to start, with a number to accept it by, or waiting on other work. `/side-quest`'s search puts it there; that starts nothing. A new Milestone clears it from there; its ticket stays open.

**Accepted**:
A side quest the owner picked: being worked on, next in line, claimed or saved. A new Milestone leaves it.

**Trample**:
A mode, off by default, in which a finished pull request waits in a line instead of being merged at once; on the owner's go the whole line is tested at once on the test machine only, each change on main plus the changes ahead of it, and each that passed is merged in order (#840). A change that fails is left out; those behind it are tested again. Typed alone while it is on, `/trample` shows the line and every test slot on both machines.
_Avoid_: merge queue, batch merge

**Main quest**:
The Road as the status board draws it: the current Milestone, its Paths and Barriers, and the current objective.

**Current objective**:
The one step of the Road the status board puts first: the one a lead session is on, else the first that needs the owner, else the first an agent can do. Work off the Road is never the current objective; it is "also going on".

**Step**:
One ticket, or one piece of the map not a ticket yet, on a Path. Inside a spec, "Step 1", "Step 2" and so on are groups of its tickets: those of one Step can go at the same time, and each Step comes after the ones its tickets wait on.

### Finding and playing

**Source**:
One NZB that search found for a title on one indexer, whether or not it is complete. A Source might be streamed; it is not yet a Stream.
_Avoid_: result, release (when you mean one indexer's copy), NZB (when you mean the search result), "source" for code

**Release**:
One upload of a title, found as one Source on each indexer that has it. The list shows a Release once, and the Health check checks it once. When one indexer's NZB cannot be fetched, or the Health check finds a hole in it (#872), the Release's Source on another indexer is used, and after a hole that NZB is checked too.
_Avoid_: duplicate, copy, release (when you mean a published Codename: Kaiju, that is a Version)

**Indexer**:
A Newznab site the owner added to Codename: Kaiju with its own address and key, which Codename: Kaiju asks directly for Sources. Every indexer is one the owner holds: Codename: Kaiju takes no indexers from another app and searches through no other service.
_Avoid_: index manager, synced indexer, Prowlarr, NZBHydra, EasyNews

**Backup indexer**:
An indexer used as Backup 1, Backup 2 and so on (chosen on the Indexers page, up to one for each other indexer), and not as Main, the default: Kaiju Search asks it for a title only when the indexers before it, the main ones and then each lower Backup number in use, found no sure Source the list keeps (only maybes, nothing, an error, "limit reached" or no answer in their time), and then asks it the ingredients they were asked. Those that share a number are asked together, and a number nobody has is passed over (#1494). It does not wait for another indexer's Rate limits: when every search that was sent is answered without a sure Source and the rest only wait for their turn, it is asked at once, and those keep their place (#1478). It is never switched to because another runs low on its allowance. A title never gives up while a backup has not been asked: when the list did not need them and every sure Source of the hunt failed, the hunt asks the next number not asked yet, again while its sure Sources fail and some are left, each once for the showing, and their sure Sources are hunted before the list's maybes (#537). The list a Device profile gets from the shared search cache asks them the same way: when the saved answer went out without them and holds no sure Source that profile keeps, the backups alone are asked, one number after another, once for every profile, and their answer joins the saved one (#1054). A list that needed them and misses one's answer (it failed, or was **Resting**) is shown, not saved, and an ask one of them did not answer is not used up: the next list that needs them asks again. With no main indexer, the lowest number in use is asked first (ADR 0014).
_Avoid_: fallback indexer, secondary indexer, tier

**Survey**:
One switch for the whole app on the Indexers page, off by default, for the time another program only checks which titles have a sure Source. While it is on, a title's list runs the ordinary search one indexer after another (the main ones first, then the Backup indexers in their order) and one search at a time within each (its further pages too), stopping at the first sure Source and saving nothing as the title's list. No NZB is downloaded, whoever asks, and there is no Ambush: a press leads to a video that says Survey is on, and Poke the Beast refuses. When an indexer could not be asked and nothing sure was found, the list's answer is "ask again later" (503), never "nothing". What already plays goes on. In the code: `survey`, `stepsOf` in `src/addon/searchOrchestrator.ts`, `OneByOne` in `src/indexers/listSearch.ts`, `src/addon/index.ts`, `src/play/streamHandler.ts`, and the refusal of downloads in `src/indexers/door.ts`.
_Avoid_: scan, dry run, check mode

**Rate limits**:
The numbers an indexer may be held to, in its Edit on the Indexers page and saved on its own entry in the settings: Burst, Requests per minute, Most at once, Cooldown (minutes), Searches per day, Downloads per day and Downloads before a press. All are off until filled in, but the last, which is 3 (0: no limit). "Max in 60 s" is Burst (1 when blank) plus Requests per minute. Burst, Requests per minute and Most at once count searches and NZB downloads together. The numbers hold for the whole app, every Biome together. A request without a free turn waits in the indexer's line, a press's download first, at most as long as it may take once sent. Searches per day and Downloads per day hold for any 24 hours, as the app counts them, over a restart too (`src/indexers/dayCounts.ts`): a test search counts as a search but is never held back, and capabilities, kept answers and kept NZBs do not count. At one of them the indexer is **Resting** for that kind only, until the oldest it counted is 24 hours old or the number is raised.
_Avoid_: throttle, quota, "limit reached" (that is the indexer's own answer)

**Cooldown**:
The time an indexer that refused is left alone: no search, download or capabilities request goes to it, and each one fails at once with its Source kept (ADR 0004). It lasts as long as the indexer says (at most 2 days); 10 s after its protection's browser check; 60 minutes after a daily limit, for searches or downloads only, whichever was refused; else its own Cooldown (minutes) (at most 31 days), or 1, 5, 15 and then 30 minutes, back to 1 after a good answer. After a daily limit's 60 minutes one real request is let through: refused, another 60 minutes; answered, it is open, and the time is kept as "Last reset observed". Nothing is asked in the background to see whether it is back, a connection that fails begins none, and it survives a restart (`src/indexers/cooldown.ts`).
_Avoid_: pause (said of a video), ban, lockout, backoff

**Resting**:
How the Indexers page and Status name an indexer in a Cooldown, or one at a daily limit the user set for it: with why, the time left and, but for the user's own limit, Try now, which sends one small test search. A resting indexer is not failing and is not counted so. A list searched while one rested is shown, not saved, so the next opening searches again; a resting **Backup indexer** counts only when it was needed.
_Avoid_: paused, blocked, failing

**Key refused**:
The state of an indexer that refused its API key (HTTP 401 or 403, or Newznab's error 100 or 101): it is asked nothing until a new key is saved, or Retry's test search is answered. It counts as failing. Capabilities that answer prove nothing, as many indexers answer them to any key.
_Avoid_: wrong key (the account may be closed), locked out

**Healthy Source**:
A Source that passed the Health check, so its articles are believed to be available.
_Avoid_: verified result, good source

**Unchecked Source**:
A Source no health check has looked at yet. It is neither healthy nor dead, and Codename: Kaiju never hands one to the Backend: a Source is checked before it is played.
_Avoid_: kept result, passed (when it was never checked)

**Stream**:
The playable link a Backend produced for one Source. A list entry's link names its Source by a reference Codename: Kaiju keeps for 90 days after the Source was last listed or played, through restarts; an older link shows a video that says to open the title again (#1126).
_Avoid_: tile, source (when you mean the link)

**Backend**:
What takes one Source, prepares it, and serves its video file to the Player. Since 0.9.0 the one Backend is the Yamata Reactor, Codename: Kaiju's own Rust program (`distributor/`, built on a vendored copy of `infinidysk` v2.3.0, `distributor/VENDORED.md`). It does all of it inside **Prepare**, with no AltMount and no Unscramble step before it. Until 0.9.0 the Backend was AltMount.
_Avoid_: streamer, engine, provider (providers are Usenet servers)

**Distributor**:
The code's name for the Yamata Reactor, Codename: Kaiju's own Rust program and its one **Backend** (`distributor/`). The app starts, stops and steers it. It fetches a film's pieces from the Usenet provider, prepares the film and serves it, holds the one set of connections to the provider, shares them between playback, preparing and checks (playback first), and holds the gate (ADR 0019). Before 0.9.0 it was a Go program between AltMount and the provider. In the app: the Yamata Reactor.
_Avoid_: proxy, relay, middleman

**Gate**:
The Distributor's check of one copy inside **Prepare**: it asks whether 300 of its pieces are there (as set; that many for each episode a whole-season set holds): the first 100, the very end, at least one of every archive part, and the rest spread evenly. It asks for them all in one run, so that one late answer holds back no other. Only when every one is there does it open and may the film play; one missing piece refuses the copy. A copy that is too slow to answer, wherever in the Gate, is left for another and not marked dead. For a **Head start** that time stands still while a pressed copy or a playing film goes before it; a press gives what is left of the Gate its whole time again. Before 0.9.6 it had two steps, 300 pieces and then the rest of 750. In the app: Egress.
_Avoid_: filter, lock, threshold (the number, not the gate)

**Door**:
One of the two ways into the Distributor before 0.9.0, each with its own login: AltMount's, and the one for Codename: Kaiju's own checks. Since 0.9.0 there are none: the app talks to it over one private socket (`distributor/CONTRACT.md`).
_Avoid_: port, endpoint, listener

**Player**:
An app that asks Codename: Kaiju for a title's list and plays its Streams: Stremio, or another app that speaks its addon protocol. "Stremio" is written only where Stremio's own behaviour is meant.
_Avoid_: Platter (briefly its name on 2026-12-02), client, Stremio (when any Player is meant)

**Device profile**:
A named set of the **Biome's answers** for one screen a **Player** plays on ("King of the Kaiju", the default: 4K first; "Mom's TV": 1080p first), as many as the owner makes, one of them the default. Each has its own install link, which the Player on that screen installs; a new one starts with nothing picked, and a deleted one's link stops working. The Install page's "New link" replaces a profile's link, the default's too (security work, part T1): the old link stops at once, with any press or video it had under way, and the profile keeps its name and settings; its Player must add the add-on again, which the page says before it does anything. The stream list, Pulse Hunt and the **Hunt** a **Showing** walks all follow the profile of the device that asked; every other setting is shared. In the app: a Biome.
_Avoid_: machine (that is the test machine), device (alone), screen profile, user

**Biome's answers**:
What a person says about how they like to watch on one **Device profile**, in nine questions: what the screen can play (sharpest it can play and best color it can show), languages (with dubs), sharpness, where it's from (with the streaming service), color, extras, a file size limit, the **Last resorts**, and what to hold on to when not everything can be had. Sharper or richer copies than the screen can play never play there — in no list, Pulse Hunt, **Hunt**, Gemini or **Backup indexer** — even when nothing else is there (1440p counts as sharper than 1080p; Dolby Vision with HDR counts as HDR; unnamed sharpness still plays; Not sure and the top choice block nothing). Every list, Pulse Hunt, the **Hunt** and its backups follow them. A Biome is set up when all nine are answered; nothing is picked beforehand, and the first set-up can't be finished before the default one is set up. One saved without the screen answer (including from Version 0.9.2) ignores its old answers (without rewriting the file on load) while keeping its name and install link, counts as not set up, and goes by its three old settings, which no page changes any more (which resolutions to show, what to prefer, entries per resolution), until answered again. In the code: `picks`, a `BiomePicks` (`src/biome/picks.ts`).
_Avoid_: preferences, filters, sort order, Results settings (the old three)

**Level**:
One step in the order a person gives their picks within one of the **Biome's answers**: the best level comes first, and everything on one level is equally good. What is tapped shares a level until it is put in order; no level at all means any. What was not picked comes after every level, the closest to the first pick first.
_Avoid_: rank, tier, priority, row

**Last resort**:
A kind of release that never plays unless the person switches it on in the **Biome's answers**: cinema recordings (a DCP copy, made from the file for cinema projectors, is one unless its name also says Blu-ray), 3D, burned-in subtitles, AI enhanced (upscaled, remastered or regraded by AI), badly made copies. Switched on, it plays only when there is nothing else, behind all the rest; on Never, the start for each, it is in no list and is never a backup. Not a **Backup indexer**, which is about where to search.
_Avoid_: fallback, filter, blocked, excluded

**Biome's order**:
The order every list, Pulse Hunt, the **Hunt** and its backups follow for a **Device profile** whose questions are answered (#1378). After every answer of the Biome (language, Dolby Vision without HDR, switched-on **Last resorts**, size limit, sharpness, source, color, streaming service, extras, subtitles, and the sharpest or best source when nothing was picked) and right before size, uploads go in three age groups: under 365 days, 365 to 1,094 days, and 1,095 days or older (missing, unreadable, or future dates go in the last group). Within a group, size orders as before (biggest first within the limit, smallest first over it, sizes within 10% level), then the newest valid upload, then the name. A **Release** found on several indexers takes the oldest valid date across its Sources so arrival order never changes the list. In the code: `src/biome/order.ts`.

**Approved address**:
An address of the owner's own, such as one behind a reverse proxy, that the settings also open at once it is approved under Web addresses on the Account page. The computer's own addresses and names, and the address saved on the Install page, need no approval, and a **Player** is answered at every address.
_Avoid_: allowed host, trusted origin, whitelist

**Sign-in**:
The login Codename: Kaiju's settings always need; there is no way to turn it off, and a copy an older Version ran without one asks for it to be made first (its install links go on working meanwhile). After five wrong tries at the sign-in, "Forgot your login?" or Account's current password, each next try waits longer (1 second, doubling to a minute), and nobody is locked out. A new password has at least 10 characters, and a sign-in lasts 30 days from the last time the settings were opened. A **Player** never signs in: it uses its install link.
_Avoid_: optional login, no-login mode, authentication

**Play history**:
The saved plays behind Recent plays and Today. The Status page's button for it (security work, part T2), after asking, empties them: Recent plays and Today go empty, and stay so after a restart. It touches nothing else: settings, install links and a video that is playing stay; the log, the saved searches, the remembered **Sources** and any copy or backup of the settings folder keep what they hold (the buttons under Caches and the log's own rotation empty some of those).
_Avoid_: wipe, reset

**Reading limit**:
The most Codename: Kaiju reads of one NZB (256 MB) or one indexer answer (16 MB); reading stops there, and a **Source** past it fails like any other bad one (security work, part T4); a request to an indexer follows at most 5 redirects. Set far above anything measured in real use, and fixed in the program (`src/limits.ts`), not a setting. A web address the settings make the app fetch must start with http or https.
_Avoid_: size cap, quota

**Showing**:
One press, of Pulse Hunt or of a list entry, from the press until its video arrives or it fails. Its **start** is the moment the video arrives. Codename: Kaiju still *plays* a Source, and a viewer *plays* a title.
_Avoid_: play (the noun), playback, stream (a Stream is the link), screening (it also means checking)

**Cinema Street**:
Codename: Kaiju's own address that every list entry and Pulse Hunt point at (`/play/stream/...`, and `/play/v` for the video bytes; the address in the code stays `/play/`): it hands the Source to the Backend and delivers the video.
_Avoid_: Play route, nzbdav route, stream proxy (unqualified)

**Delivery**:
How Cinema Street gets the video to the Player: through Codename: Kaiju's own buffer, by a redirect to its video route `/play/v`. There is one way and no setting; Codename: Kaiju always plays through the Backend. The UI never names it.
_Avoid_: delivery method, streaming method, streaming mode, proxy (as a choice)

**Parity**:
The bar a Backend's path through Codename: Kaiju must meet, tested by the shared Parity scenarios against the fake Yamata Reactor (`tests/integration/parity/fake-reactor.mjs`), and by the archive and episode suites against the real program: a good Source plays, seeking works, and a Source that fails shows the failure video and is not offered again.
_Avoid_: compatibility, support (unqualified)

### Preparing a Source

**Scrambled RAR set**:
A Source whose RAR parts are named only by numbers that do not match their real volume order.
_Avoid_: obfuscated release (obfuscated names can still be in order), broken RAR, shuffled parts

**Prepare**:
The Backend's work on one Source before its video can play: finding which file is the video and where its bytes lie, and that enough of its articles are at the provider. Since 0.9.0 the Yamata Reactor does it in one go: it puts the volumes of a RAR4, RAR5 or 7z set in order (a scrambled RAR set's by their own headers, a 7z's by the numbers in their names), joins a video cut into plain pieces (`.mkv.001`, `.002` …) end to end, and decrypts (AES) what a password opens. It unpacks nothing and changes no NZB. Which kinds pass is ADR 0009's. In the code: `POST /v1/prepare` (`distributor/crates/reactor/src/prepare.rs`).
_Avoid_: import (AltMount's word), mount, unpack

**Unscramble**:
Putting the parts of a **Scrambled RAR set** in their real volume order. Since 0.9.0 it is no step of its own: the Yamata Reactor does it inside **Prepare**, by the volumes' own headers, for RAR4 and RAR5 alike, and renames nothing. Before 0.9.0 Codename: Kaiju renamed the parts in the NZB before the Source went to AltMount, for RAR5 only (ADR 0005); that code is deleted. In the release notes: Unravel.
_Avoid_: reorder, repair, fix names

**Entry style**:
How each entry of Codename: Kaiju's stream list reads in a player: one of three ready-made styles, set on the Playback page (#337). Detailed (the default) gives the title, then a line each for the language, codec and size, HDR and audio, and group, indexer and age; Compact gives two short lines; Release name gives the release's own name, then its size and indexer. Pulse Hunt reads the same in every style.
_Avoid_: stream display, display config, format, template

**Head start**:
The Health check of Pulse Hunt's Sources and the prepare of the first Healthy one, begun in the background as soon as any Player asks for a title's stream list, so a press of Pulse Hunt finds the check done and the video ready. Since 0.9.6 **Forewatch** then checks every other piece of that video (#1431). In Stremio the list is asked for when a film's page opens or an episode is picked. Only the newest list request on each **Device profile** has a Head start: a new one on the same Device profile stops what is unfinished for the one before, unless a press of Pulse Hunt is waiting on it (a press makes it a showing). Once that showing's video arrives, the next list request on the same Device profile stops the rest of its hunt too; when it was a clicked entry's video, the hunt stops at once (#1017). A list on another profile stops nothing, even for the same title (#1058); both share the Usenet connections. The Yamata Reactor is told that nobody waits for it, so a pressed copy and a playing film go first, and a press raises the work under way at once: nothing is started twice (#1429). On by default; the Playback page's switch turns it off, and Pulse Hunt then starts on the press (`play.whenToResolve`: `on-results` on, `on-tile-selection` off). In the app: Ambush.
_Avoid_: prefetch, pre-warm, auto-queue

**Health check**:
The check of a Source picked to be tried (by the Head start, a press of Pulse Hunt, or a click on an entry) after the list has already gone out; a Source is played only if it passes. The list goes out at once, unchecked. Since 0.9.0 the check is the Yamata Reactor's whole **Prepare**, so a Source that passes is ready to play, and there is no hand-off to AltMount and no Unscramble after it. Before it asks Usenet anything it looks for a hole in the NZB: an article number missing between 1 and the highest one listed, in a file the video needs (its RAR or 7z volumes, or the plain video file), or whole volumes missing from its RAR set, below the highest one listed. A Source with a hole is dead, on that indexer only (ADR 0004); the totals in the subjects are never counted, and what cannot be judged passes. Codename: Kaiju's only health check: the list is never checked before it is shown, and no setting turns it off; what it passes is ADR 0009's. In the code: the Play-time check (`check` in `src/backends/kaiju.ts`); in the release notes and on the live check page: Taste Test.
_Avoid_: Play-time check, lazy check, on-demand check, deferred check, list-time check (deleted)

**Pulse Hunt**:
The entry on top of Codename: Kaiju's stream list, named "Pulse Hunt" with the description "Codename: Kaiju plays the first Source with a pulse", that plays the first Healthy Source of the list (or one below it, when that is its Gemini or its NZB is 15 s late: see Hunt), found by the Health check a few Sources at a time from the top down until one is healthy or the list runs out, rather than one chosen Source. Its way down the list is its **Hunt**. The Hunt tries the sure Sources first, then the maybes, the unsure odd names last (#746), each group in list order (Search Flow, #282), except that once a copy is blocked by its check in the hunt, re-uploads of that release move behind other releases in the same group (#1379); the list a viewer sees keeps its own sort. In the code: the Play entry (`playEntry.ts`).
_Avoid_: Play entry, Play (the button), Best entry, Best (it read as "highest quality" when it means "the first that works"), auto entry, smart pick, top pick (the top pick is the first Source of a list), upstream's name for it and its settings (no umbrella name replaces it)

**Hunt**:
One showing's progress down a list: grabbing and checking Sources a few at a time from the top until one is healthy, the list runs out, or the hunt stops ("a hunt", "the hunt", "hunts on"). A Source found healthy goes before every one still hunted above it that it is the **Gemini** of, and plays at once (#658). A worse one waits for the one above, but when that one's NZB has not come 15 s after it was asked for, the ready one plays. With nothing ready an NZB has 30 s, its whole body, then its indexer has failed. A maybe waits for every sure Source, however slow, and so does a remade show's season pack with no year in its name, which may be the other version's. An odd name still unsure waits for every other maybe as well, the 15 s aside. A failed grab is replaced once. Why it failed decides what follows (ADR 0004): an indexer that refuses a grab (a limit, an outage, refused credentials) is skipped for the rest of the hunt, but when no switched-on indexer can be reached the line is down, and the hunt waits up to 45 s for it instead (#1387), while a Source the indexer says is gone is a bad Source and the hunt moves on. A **Release** no indexer handed over whole (they refused, their links were gone, or their NZBs had a hole) has not been tried, whether this hunt found it so or another did: when a slower or a backup indexer brings a copy of it, the hunt tries that one, within its 30 grabs; one whose Health check failed, or could not judge it, is not hunted twice (#1400). In **Pulse Hunt**, after a copy is blocked by its check in this hunt (not a refused grab, a gone link, a slow NZB, a check error, a single indexer's NZB hole, or a failed prepare), the next copy tried is the first untried one of a release that has not failed in this hunt (#1379): two copies count as one release only when their cleaned-up names match after removing repeated trailing file extensions (such as `.mkv` or `.mkv.nzb`), and re-uploads of a failed release keep their relative order behind unfailed ones (sure before maybe, an unsure odd name after every other maybe, packs listed last still last) and are still tried if needed; until a copy is blocked, the order is the list's. A hunt stops after 30 grabs and ends as if the list had run out, so a list of gone Sources can't be hunted to its end. Before a press it takes at most 3 NZBs from each indexer (see Ambush); a press lifts that for a hunt under way too, which goes on from where it was, and what was downloaded before the press counts in the 30. While a sure Source waits for its indexer's number, no maybe plays in its place, nor does a Source clearly too short. A hunt ends when a Player on the same Device profile asks for another title's list (#1058; another profile's list never stops it): its unfinished grabs and checks stop, unless a press is still waiting on it for its video, and a video already playing goes on. While a slower indexer is still to answer after the list went out (#301), the hunt takes its Sources as they come: it does not run out before they do, and it plays no maybe while a sure Source may still come. A Head start begins a hunt; a press of Pulse Hunt joins it, and hunts on its own only when there is none (On Click, or the Head start was stopped), so the 30 grabs are one hunt's whether it began before or at the press, and a press whose video is gone goes on down the list in the same hunt, with the grabs it has left: one showing, one hunt. A clicked list entry has no way down the list of its own (#1017). When its Source fails, the Playback page's setting says what happens (`play.clickedFails`): Pulse Hunt takes over, the default, and the click becomes a press of Pulse Hunt, in the same hunt and the same order, a Source that is ready playing at once and one already found healthy not downloaded again; or Stop, and nothing else plays: the Player gets the failure video. The clicked entry's own grab counts in the showing's 30, and an indexer that refused it is skipped by the hunt too. A clicked Source still not ready after 5 s (`play.slowClickSeconds`, on the same page) has Pulse Hunt's next Source prepared beside it and whichever is ready first plays; the hunt no longer waits for the clicked one, and when every other one fails the showing goes back to it (#192). With Stop, or 0 s, it is waited for alone. Once the clicked entry's video arrives, the hunt stops its unfinished grabs and checks and keeps what it learned for a later click. A press still waiting is never stopped by another title's list; an Escape ends its hunt: its unfinished grabs and checks stop, and a prepare already under way, the clicked Source's too, finishes, ready for the next showing. A Source that needs no grab (one the Backend already holds, or remembered ready) is never held back by a hunt's limits. A Source clearly too short goes last (#745): its video runs more than 5% under the title's length on TMDB (a film's, or that very episode's) and another Source the hunt checked runs more than 5% longer. It plays only when nothing else does and is never marked dead; copies within 5% of each other keep their order, and a length that can't be read never moves a Source down. The length is read from the file's first bytes by its Health check, a Scrambled RAR set's too. In the code: the Walk (`walk.ts`).
_Avoid_: walk, pool loop, fallback walk, search (search finds the list; the hunt checks it)

**Gemini**:
A ready Source no worse than one above it in the Hunt, which plays at once instead of waiting for it (#658). It has the same resolution, the same source (a Remux for a Remux), HDR and sound the same or better by the sort's order (but Dolby Vision alone, without HDR, is the Gemini only of another such Source), and the same cut. It is not a foreign dub: its name gives no other language, or the same ones as the Source above. And it has at least three quarters of the size, a season pack by its size per episode. What a name does not say is never the same. In a Biome whose questions are answered, its answers say what is no worse in place of the resolution, source, HDR and sound: a Gemini is never on a lower level, nor one that never plays (#1359). It looks at neither the upload's age nor the size step in the **Biome's order** (#1378), so a copy already prepared is never held back for being older. A maybe is never a sure Source's Gemini, and a remade show's season pack with no year in its name is only another such pack's. These are the rules for now: the owner's Wayfinder on sorting may change them (`src/play/gemini.ts`).
_Avoid_: twin, equivalent, comparable release, duplicate (the same upload on two indexers is one Release)

**Try it**:
Setup's last step before Install: a showing with no Player, as a press of Pulse Hunt would be (#391). Codename: Kaiju searches a well-known film (The Super Mario Bros. Movie, 2023: long lists on every indexer, family-friendly) by itself, as a Player's list would (#449), hunts down that list with Pulse Hunt's own Hunt (a few Sources at a time, sure first, the same 30 grabs and refusing-indexer skip, no resolution band), hands the first healthy Source to the Yamata Reactor and waits for its video's first bytes, hunting on when the Reactor refuses one. It says only what it proved: the video arrived, in how many seconds of its own (press to video, no Player's list counted), from which Source (its place in the list the Player gets, or a backup indexer's) and how many the hunt skipped above it (failed, remembered dead, passed by for a refusing indexer, deferred behind unfailed releases after a blocked check, or put last as clearly too short); it fails only when Pulse Hunt would, with Pulse Hunt's words (the reason a Player's press records), and a hunt that ends in an error is said as an error. Past the Slow showing's 60 s the page says it is still waiting; a video that then arrives passes, named slow. It is seen as any showing: the Status page shows it, Search memory learns from it, its dead and ready marks are kept, and its step lines are a showing's, marked as Try it's (`by: "try-it"`). It is setup's only: nothing in search or showing calls it. In the app: Poke the Beast, setup's step 4 ("Poke the Beast and install").
_Avoid_: test play, demo, smoke test

**Escape**:
A showing the viewer leaves before its video arrives: backing out, picking another title or closing the Player. It neither started nor failed, and no check counts it.
_Avoid_: skip (a skip happens inside a showing: a Source that fails its check, an indexer that refuses), cancel, fail

**Regeneration**:
A showing coming back on another Source after its **Prepare** failed (the played entry's own, or with Pulse Hunt a checked Source that the Yamata Reactor then refused), instead of ending. A Source skipped because its check failed was never handed over to play, so skipping it is no Regeneration. A showing that regenerated is counted as started, with its extra seconds in its title to video.
_Avoid_: fallback, upstream's name for it, UF

**Flatline**:
A video that was playing stops before its last 5%, whatever the reason: the line, the Hub or a hole in the Source; the viewer closing it is none. It says what happened, never why, and is no verdict on the Source: only the Hub's own checks mark one dead. In Orochi Player it is what the player calls a video that breaks off: the viewer is told, the **Place** is kept, and the title does not count as **Watched**. At the Hub (Codename: Kaiju) it is the same event seen from the sending side, a video that breaks off while a Player still wants it; the name is for talk and tickets, as no code here uses it yet.
_Avoid_: **Fail** (no video came, or one far too short to be the title), **Regeneration** (the showing comes back on another Source), **Escape** (the viewer leaves before the video arrives), dead (a verdict on a Source), crash, dropout

**Watched**:
The last 5% of a title was reached. In Orochi Player it ends the title's **Place** and lets a series go on to its next episode; a Fail or a Flatline never makes a title Watched. The Hub does not use it yet: it knows which videos it sent (**Play history**), not how far a viewer came.
_Avoid_: finished, completed, seen, played (a title can be played and not Watched)

**Place**:
Where in a title the viewer stopped. In Orochi Player the title goes on from there the next time; a Fail or a Flatline never erases it. The Hub does not use it yet: it keeps no Place, and a **Player** saves its own.
_Avoid_: position, progress, resume point, bookmark; "place" for a Source's rank in a list is the plain word, not this one

**Showing context**:
What a showing of a list is for: the title's type, season, episode, aired date and episodes in season, and Pulse Hunt's session for it. Made once when the list is built and kept with the list, so a Head start, a press of Pulse Hunt and a clicked list entry all look for the same episode; a daily show's episode is found by its aired date whichever of them plays it (#246). It says what is wanted, not how the caches remember it. In the code: the Play context (`playContext`).
_Avoid_: Play context, play params, episode info, session data

**Source memory**:
What Codename: Kaiju remembers of Sources across showings and restarts: the ready ones (the Backend made their video, so a later showing reuses it) and the dead ones (bad Sources, ADR 0004, kept out of lists and hunts). A showing remembers what it learned and recalls a Source as its showing context asks for it; the memory alone decides how a Source is keyed, so a Source remembered by one showing is found by another for the same episode, a dated one included (#247). A dead mark is the Source's for every episode when its link is gone or the check blocked it, otherwise its episode's, unless a season pack fails whole before any episode of it played. A dead mark on a Release covers its Source on every indexer, except a link one indexer says is gone (#300) and a hole in one indexer's NZB (#872), which are that Source's alone.
_Avoid_: NZB database, healthy cache, stream cache (the prepares under way)

**Status page caches**:
What the Status page shows under Caches, each with what is in it and a button that clears it alone, and Clear all (#1480): the Video cache (the Backend's video on disk; left out for a Backend that keeps none), the Search cache (the saved titles, and the indexers' answers kept for 30 minutes), the NZB file cache (downloaded NZBs, kept 7 days) and the **Source memory**. Clearing the Video cache alone leaves what the Backend prepared, as the healthy Sources lead to it; Clear all takes that too. No clearing touches a setting, the **Play history**, a Cooldown or a day's count.
_Avoid_: saved searches (say titles or searches), stream cache

**Disc image**:
A Source whose content is a disc image file (`.iso`, `.img`) that the Backends cannot play; the Health check blocks it.
_Avoid_: ISO release, Blu-ray rip

### Measuring

**Cold start**:
The first showing of a Source on a Backend, when the Backend has never held it and must import it before the video can start.
_Avoid_: first play (unqualified), fresh start

**Warm start**:
A later showing of a Source the Backend already holds, so the video starts from what the Backend has.
_Avoid_: cached play, repeat play

**Side**:
One setup that is played in a timed run: Codename: Kaiju, or the same with one page asked of each indexer. Earlier runs also had upstream and AltMount direct as sides.
_Avoid_: variant, candidate, contestant

**AltMount direct**:
The setup where the player gets its Streams from AltMount itself, with no Codename: Kaiju or upstream in front of it. A side of earlier runs only; Codename: Kaiju's runs no longer play it.
_Avoid_: AltMount's own addon, addon, AltMount alone

**Browse pause**:
The wait in a check between a title's list arriving and its showing, standing for a viewer reading the page before pressing Pulse Hunt, so work begun when the list is asked for shows in the start: fixed at 5 s in a Quick check, a realistic mix weighted toward faster clicks in a Full check (0 s on next episodes; across the 12 base titles, 6 at 1 s, 4 at 3 s, and 2 at 5 s; scenes use 3 s for the long film, 1 s for the second film and Distributor-stopped film, and 0 s for the old list), and 0 s on every title in a Full check (no Head start). Not part of title to video. The rule is in `tools/brain/docs/rules.md` ("How a title is played").
_Avoid_: think time, settle (the settle was the pause after a play, retired with `--settle`)

**CPU probe**:
A short fixed piece of single-thread work (about 1 s on the ThinkPad plugged in) that a check's preflight times before the check starts, the same work every check, so a check whose CPU was slower says so. It judges nothing; the check keeps it in `meta.json` (`machine`), and no check is held against an earlier one's (ADR 0010). Format in `tools/brain/docs/formats.md`.
_Avoid_: benchmark (it measures the machine, not Codename: Kaiju)

**Top pick**:
The first Source in a side's list for a title. Two top picks are the same Source when their sizes match. A round plays the first entry of a side's list: the top pick, or on Codename: Kaiju's list (since #190) Pulse Hunt above it, which plays the first Healthy Source. Video that arrives only after a **Prepare** failed (the played entry's own, or with Pulse Hunt a checked Source that the Yamata Reactor then refused) is a showing that regenerated (Regeneration).
_Avoid_: first result, winner

**Fail**:
A showing that gives no video: the viewer presses Pulse Hunt or an entry and gets an error, the failure video or a refusal. A video of the wrong title or episode is a fail too, so is one far too short to be the title (a sample), and in a full check so is video that freezes or breaks on a seek while it is watched. Even if every video played, a check also fails when provider connections counted from outside Codename: Kaiju go even 1 over the plan, when the Distributor stops on its own without being stopped by the check, or when a Full check's scene fails (each noted with when, which title, and what happened or by how much); a 0.4.0 feature marked `never came up` is not a fail. Video after a Regeneration is a start, not a fail, and so is slow video (a Slow showing). Speed never makes up for a fail; fails come first, then fast. Fails are counted as showings, and a count names the titles too ("2 titles failed · 4 of 40 showings"); the rule is in `tools/brain/docs/rules.md` ("What is a fail"; a check passes on zero fails, "The verdict and the report").
_Avoid_: miss (a check miss is a Source the Health check passed that the Backend then refused, counted apart), error

**Nothing to show**:
A title for which no indexer Codename: Kaiju asks has a Source the Backend can stream, shown to the viewer as such. It is not a fail, but it counts only once it is shown that no Source would have played; a Source that would have played but was marked dead or never reached makes it a fail. The rule is in `tools/brain/docs/rules.md` ("What is reported but is not a fail").
_Avoid_: Nothing to play, no results (search may have found Sources that are all dead), fail (when nothing could play)

**Real-use check**:
A check that plays the way a viewer watches: new titles each time, the live indexers, one cold showing per title (Regeneration allowed), watched for a while after the video starts, with browsing, searching and changing one's mind between showings. It is the main measure of Codename: Kaiju; it is judged on its totals, never title by title.
_Avoid_: speed test, tuning test (both replay a Recording), soak test

**Quick check**:
A real-use check of 5 new titles, cold, ended as soon as each video starts: a fast look at how a change does. It runs with the built-in Distributor on (refusing to play if it is not in use after reset), counts provider connections every second from outside Codename: Kaiju, and records the 10 Distributor tuning settings and 0.4.0 feature status. Run with `brainrun.py check --quick`; its rules are in `tools/brain/docs/rules.md` ("Checks and verdicts", "The test copies run the Distributor", "Connection caps").
_Avoid_: smoke test, short run (a short run replays a Recording)

**Full check**:
A real-use check of 12 new base titles (2 popular films, 2 popular episodes, 2 rare or older films, 2 rare or older episodes, and 1 each of foreign/alternate name, anime, remake's namesake, and daily show) plus viewer extras (2 Next-episode showings, 1 showing stopped early at 15 s, 2 browsed lists, and 1 search by name), using a realistic Browse pause mix weighted toward faster clicks and a 60 s multi-seek watch per title (30 s from the start in 5 s reads, then 3 seeks at about 30%, 65%, and 90% reading 10 s at each spot), followed by three Distributor scenes on newly drawn titles (a 10-minute stress and lag scene with 2 played films, 3 browsed titles, peak contention seeks, a 75 s idle pause, resume, and a simulated 30 s video player buffer; stopping the Distributor mid-film with playback moving again within 30 s; and pressing Pulse Hunt on an old list whose session was cleared so it searches again and plays): the one that shows Codename: Kaiju really works. Run with `brainrun.py check --full`; its rules are in `tools/brain/docs/rules.md` ("How a title is played", "How a title is watched", "How a full check browses", "Full check scenes", "The test copies run the Distributor", "Connection caps").
_Avoid_: long run, soak test

**Full check (no Head start)**:
A Full check run with Head start switched off (`play.whenToResolve` set to `on-tile-selection` for the check and restored automatically when it ends) and a 0 s Browse pause on every title, measuring cold-press playback without Head start's background checks and prepares. Run with `brainrun.py check --full --no-head-start`; its rules are in `tools/brain/docs/rules.md` ("How a title is played", "How a title is watched", "How a full check browses", "Full check scenes", "The test copies run the Distributor", "Connection caps").
_Avoid_: cold full check, click-only check

**Drill-down**:
Playing one failed title again, live, with its fix in, to prove the fix: a single title, not a new check. It is played once: before the fix is merged, right after the Quick check of every change that waits for one, or after the merge for a fix that went in without that (#667). It plays the title as a Quick check plays one, keeps its evidence folder however it went, runs the suspected cause's confirming test on it, and marks the Casebook entry *proved fixed* (it played with no failure, or had nothing to play where the entry counts that as a pass) or *reopened* (a failure appeared). The command a fix ticket names: `brainrun.py drill --title <imdb id> [--episode S01E02]`.
_Avoid_: rerun, tuning test

**Check miss**:
A Source the Health check passed that the Backend then refused, or whose video froze: the check was wrong even when Regeneration saved the showing. It is counted apart, and each one becomes a ticket. The rule is in `tools/brain/docs/rules.md` ("What is reported but is not a fail").
_Avoid_: fail (when the showing regenerated), false positive

**Slow showing**:
A showing whose video arrives, but more than 60 s after the press, when a viewer would have given up. It is not a fail; it is counted and named apart, as the showings to speed up. The rule is in `tools/brain/docs/rules.md` ("What is reported but is not a fail").
_Avoid_: Slow play, fail (video arrived), timeout

**Next-episode showing**:
A showing of a TV episode whose Source Codename: Kaiju already prepared for an earlier episode, as a viewer watching on gets. It is reported apart from fresh showings, since it starts partly warm.
_Avoid_: Next-episode play, warm start (a warm start is the same Source and episode again), binge play

**Title to video**:
Seconds from asking for a title until its video arrives: the list and the start, on one clock for every side, so checking before the list and checking at the showing cost the same. The Browse pause between them is not counted. A fail has no title-to-video time.
_Avoid_: total time, end-to-end time

**Easy list**:
A title list of popular, well-kept titles whose top Sources nearly always play; it shows what checking costs where little is dead.
_Avoid_: baseline list, normal titles

**Hard list**:
A title list of the kinds where dead Sources are common (older releases, titles prone to takedowns, less popular titles), chosen by kind only and played as each app plays it, with no check beforehand; never chosen by which side failed. It shows what checking saves.
_Avoid_: stress list, fail list

**Target**:
A goal the Speed Check page holds Codename: Kaiju to, most of them against another setup: met, not met, or not measured when the run holds no figure for it; a time target is "inside the noise" when Codename: Kaiju's own two rounds of that kind differ by more than the target is met or missed by. A run itself is judged against the previous run, not on targets.
_Avoid_: goal, KPI, threshold

**Final bar**:
The owner's goal for a speed test beyond its targets, held against the other setups and shown apart from the targets.
_Avoid_: final target, end goal

**Expected settings**:
The settings every test copy must have, its default **Biome's answers** among them. The preflight fails when a copy differs.
_Avoid_: baseline settings, golden config

**Like for like**:
One rule set for every side of a comparison of setups (the same list of Sources, 4K first, one try per showing), and Codename: Kaiju's top pick compared per title with each other setup's. Codename: Kaiju's runs alone need neither.
_Avoid_: fair run, same settings

**Stand-in**:
The small stand-in indexer on port 1340 that every test copy talks to. In a real-use check it passes every request to the live indexer and keeps the answers in the check's own store, so the cap rule and the allowance count the check (its replay of a Recording is retired by ADR 0010).
_Avoid_: mock, proxy

**Cap rule**:
The first "limit reached" from any indexer stops the check at once with no verdict. The work waits for the indexer's reset.
_Avoid_: rate-limit handling

**Stopped run**:
A timed run that was stopped by Ctrl-C, or by SIGTERM as `timeout` sends it, before its last showing. Its record keeps the showings that finished and says where it stopped; it is not a baseline, and it is never the previous run of a comparison. A record command is stopped the same way.
_Avoid_: aborted run, cancelled run, null run (null is the cap rule's result)

**Archived run**:
A run from before the like-for-like rules, kept in the `archive/` folder of the runs root as a record. It is never the baseline, never compared with, and never on the Speed Check page.
_Avoid_: old run, deleted run (nothing is deleted)

### Diagnosis (spec #279)

**Diagnosis**:
The one system that finds, proves and learns why a showing in a check went wrong, run by itself after every check with a failure: it gathers the evidence folder, fingerprints the failure, looks it up in the Casebook, proves or rules out every lead with Clues, works an unknown failure through a Case log until it is solved, and proves the fix with a Drill-down. A cause is named only when its confirming test passes on this failure's own evidence; a look-alike with no confirming test is "suspected", never "found". Its recording is dev only, behind the dev switch (`devDiagnostics`, on in the test copies only).
_Avoid_: debugging (by hand), triage, root-cause tool

**Casebook**:
The known causes of failed showings, one readable file per cause in a fixed format (what the viewer saw, signs, cause, how it was proved, ruled out, fix, history), with an index generated from the files that the programs read. A match in it only orders the leads; it never names a cause by itself. A proved Codename: Kaiju cause files its own fix ticket; one that is not Codename: Kaiju's gets a workaround. A failure that proves a cause already proved fixed is a *comeback*, and reopens its entry (`tools/brain/docs/formats.md`, "Fixing").
_Avoid_: known-error database, FAQ, list of bugs

**Clue**:
One small reusable yes/no test that answers a single question from the evidence or from a live read-only look at Usenet or the Yamata Reactor (are all the articles there? what reason did the Reactor give? which kind of archive was it?). A cause's confirming test is a recipe of Clues; a new Clue is built only for a truly new question, and none is ever deleted.
_Avoid_: probe, check (a check plays titles), test (unqualified)

**Case log**:
The record of a failure with no proved cause yet: every observation, hypothesis (with the result that would refute it), Clue run and result, so a later attempt starts from what was tried and never runs a Clue twice. The diagnosing agent, started by the check, works it; every claim it writes must quote evidence that holds it. A concluded cause is *probable* until the failure is repeated at will (a Drill-down or a replay), then *proved*; it is written up as a Casebook entry. One fingerprint may have more than one cause: each is concluded for the occurrences it covers, with a recipe that tells it from the others (#471). A failure is under a cause only when that cause's recipe passes on it; when the recipe can't tell, the failure is under no cause and the log is open (#870).
_Avoid_: ticket (a ticket is for a fix), notes, incident

**Kaiju Search**:
Codename: Kaiju's whole search: every indexer that is not a backup asked by ID (the IDs each indexer's capabilities list: IMDb, TMDB, TVDB; IMDb when they are unknown, none when they list no ID; Codename: Kaiju fetches an indexer's capabilities itself when it has none saved, and keeps them) and by name (the title's other names too) at once, by the IDs the title came with and those the Title lookup got (only TVDB's ID of a film is looked up then: it holds its own search alone, for at most 2 s, #476), the answers merged and each Source listed once with the ingredients that found it, then sorted by Search Flow. The list goes out as soon as one indexer's answer holds a sure Source the list keeps (after its dedup and the user's filters), without waiting for slower indexers; their Sources join their Releases, the running hunt and the title's next list (#301). With no sure Source yet it waits for every indexer, each bounded by its own timeout. When they have all answered (or failed, or timed out) with no sure Source the list keeps, the backup indexers are asked the same ingredients, Backup 1 first and each next number only when those before it brought none either, and the list waits for them in the same way; with a sure Source, no further backup is asked (#448, #1494, ADR 0014). There is nothing to set but whether each indexer is Main or a Backup, and which: no search method. It ships in the release; it learns in dev. In the release notes: Dredge.
_Avoid_: Ultimate text search, search method, text search (one ingredient only)

**Title lookup**:
What Codename: Kaiju learns about a requested title before Kaiju Search asks the indexers: its name and other names, year, kind, IDs and episode numbers (in its season and counted straight through). Its main name is in Latin letters, the first a place gives; a title that no place gives a Latin name has none, and asks every ID ingredient at once. One that no place names in time is never asked by its empty name: it too asks every ID ingredient at once, and by the real names already held for it (Search memory's, and an anime's own cour's unless it was asked for by its TVDB ID). Cinemeta, TMDB, TVDB and the anime lists are asked at once, AniList for an anime once TMDB names its original title (and, for an anime the lists do not know, once Cinemeta says it is one), each within 2 s, and each fact is taken from the best place that answered; one that is slow or down only leaves its facts out, and its late answer is kept for the title's next request, a replay of the same episode too. A list made while a request of it failed is saved for one minute, not 2.5 h, so it is searched again soon after that place works again; a place that answers it has nothing, or refuses the key, has not failed. Remake detection asks TVDB by the show's name once the name is known, within what is left of the same 2 s. An anime the lists name but give no IMDb ID for is asked of TVDB alone, by its TVDB ID, for its episode details, within the same 2 s. A film TMDB knows no IMDb ID of is asked of TMDB alone, by its TMDB number; Kaiju Search then asks by that number and by its names and year, and by no name when TMDB gives it no year, as any film of its name would pass for it.
_Avoid_: title resolution, metadata fetch

**Other names**:
Every name a title is known by besides its main one: alternative and native-language titles, TVDB's short names ("Jimmy Fallon" for *The Tonight Show Starring Jimmy Fallon*), and for anime its romaji, English and alternative titles (from the anime names list, Manami's until July 2026 and its continuation since, AniList, TVDB and TMDB), a later season's from AniList's entry for that season. Each keeps where it came from. A title is asked by at most 3 (the most common first), and only by names in Latin letters (`tools/brain/docs/rules.md`, "Names are searched in Latin letters only"). An anime's and a foreign title's (TMDB's original language not English: a film, or a show whether TVDB knows it or not, #852) are asked at once, beside the main name; a foreign title's are TMDB's original title, then its alternative titles and a show's TVDB native name, the most given first, and a show TVDB knows keeps IMDb's name and TVDB's short names in the places these leave free. No prefix is cut from a name ("FPJ's"). A native-script name (기생충, 葬送のフリーレン) and the names not asked are only Search Flow's proof; a maybe whose name fits any of them is sure.
_Avoid_: aliases, alt titles

**Name lookup**:
Asking TMDB and TVDB (Cinemeta, only when neither key is set) whose name an **odd name** is, within the title's 2 s, each answer remembered a day: another title's (exactly its main or original name, a film's year at most one off, and only when the service placed the title asked for), the title asked for's (a name the service gives for it), or unsure. The first service that gives it for the title asked for settles it; after another's "another" the lookup waits for the other 1.8 s, after its "can't tell" up to the title's 2 s. With both services, a name is another title's only when both answered and neither gave it for the title asked for; with one, its answer stands. A name that fits one of the asked title's names only once another script's letters are left out (`II` and `겨울왕국 II`) is neither: it stays unsure, and its Source is not dropped (#1205). A service whose request fails is left out a minute, neither asked nor waited for; so is one with no answer in its wait 3 times in a row (owner, 2026-12-09). When: the Playback page's switch "Check Source names before showing the list" (`play.oddNamesLookedUp`): before the list goes out, the default, or at play. Either way the Hunt and a clicked entry look an odd name still unsure up again before they try it (#746).
_Avoid_: name check, title check, verification

**Odd name**:
A Source an ID search found whose name fits none of the title's names, not even by the loose rule: only the ID search keeps it in the list, and an indexer can file another title under the title's IDs (Casualty 1900s under Casualty, #746). Each odd name is looked up by the name before its year or episode marker, on TMDB and TVDB together (Cinemeta, only when neither key is set), within the title's 2 s; each answer is remembered a day. When, the Playback page's switch "Check Source names before showing the list" says (`play.oddNamesLookedUp`). On, the default: before the list goes out, the list waiting for the answers. A name the **name lookup** calls another title's: the Source leaves the list, which says why in its log. A name a service gives for the title asked for: sure. Neither, no name to look up, or no answer in time: unsure, hunted after every other maybe, its list entry's top line "CAUTION: Possible Imposter Title". Off: the list goes out at once, every odd name in it unsure and marked, and the Hunt looks each up when it is about to grab it, the title's 2 s counted from its first lookup: another title's is skipped, never grabbed nor marked dead; one a service gives for the title is sure from then on; the rest are tried last. A size alone never makes an odd name sure (#747). No check when the title's own name is not known.
_Avoid_: wrong name, mismatch, bad name

**Search memory**:
What Codename: Kaiju remembers of how a show's played Sources were found, the other name and the numbering (in its season, counted straight through, or in an anime's own cour), so the show's next episode always asks by that ingredient and tries what it finds first. Its other name takes one of the 3 asked names' places, the last one's, when the title's other names are asked at once (an anime, a foreign title); a cour's own name takes none, since the cour is asked anyway. One miss (that ingredient was asked and answered and found nothing, or its Source failed) forgets it; an indexer that did not answer is no miss.
_Avoid_: name cache, preferred alias

**Ingredient**:
One way Kaiju Search asks an indexer for a title: by one of its IDs, or by one of its names in Latin letters (the main name or an other name, with its episode numbering; a film by its name with no year is one too), named as its found-by names it (`id:imdb`, `name:main`, `name:main:season`, `name:main:yearless`, `name:anilist "Kimi no Na wa."`). An ingredient costs the searches it spends from the indexer's daily limit. In the code: a way (`FoundBy`, `nameWay`); "way" stays plain English.
_Avoid_: Way (the term), method, search type, query (one ingredient may send several queries)

**Nigella**:
The check's judge of the right title: the right-title, right-episode and maybe-film rules and the shared table of release names and allowed words that a check judges a showing by, kept as a copy of their own on purpose (ADR 0015; `tools/brain/docs/rules.md`, "What is a fail"). She grows only by proven cases added through review.
_Avoid_: the check's judge, the right-title judge (in docs), Codename: Kaiju's rule (she is not it)

**Search Flow**:
What Kaiju Search does with each result: the loose rule (the inherited name match) decides what stays, and nothing the strict rule passes is dropped (#282); the strict rule (the right title: its name not the end of a longer name, #417, and only seen tags between the name and the year or episode; names read by their **plain spellings**, #777) only sorts, never removes, into **sure** (passes strict) and **maybe** (loose only); **extra proof** makes a maybe sure (#286): the ID search returned it too, the video file name inside its NZB fits (read when the Health check fetches it), its size is a sure Source's (never for an **odd name**, #747), the name lookup gives an odd name for the title (#746), it fits another TMDB/TVDB name of the title, an anime episode's number follows its name (counted straight through by TVDB, not one counted from the seasons before, or its own cour's under the cour's name: "One Piece - 1071", #384; never after a **subtitle name**, an other name that is the main name or another other name with more words after it, "Ah! My Goddess: Flights of Fancy", since TVDB gives a sequel's names as the show's own, #535: such a release stays a maybe whose why names it; except a cour's own number under its cour's name, which still proves though the cour's name is the show's name with more words, "Spy x Family Part 2 - 03", "Sousou no Frieren 2nd Season - 05": the owner kept this exception at #530's review, 2026-12-03), or Search memory's ingredient found it (#387). No proof makes sure a name that says another year, season or episode (anywhere in it, after a fansub's number too). Pulse Hunt tries sure Sources first. A maybe that played the right title offers its **odd word** (the one word that kept the strict rule from passing it) as a new allowed word, with that release as proof.
_Avoid_: Name rule, name filter, strict filter

**Plain spellings**:
The spellings a name may take in a release name, by which the strict rule and the check's judge both read names (#776, #777): first the name itself, its mis-decoded text repaired (UTF-8 read as Windows-1252 or Latin-1), its special letters and accents made plain (ß as ss, ø as o, ş as s); then as German, Danish and Norwegian releases spell it (ä as ae, ø as oe, å as aa); then, for a name in Latin letters, the name mis-decoded and made plain (Kuruluş as kuruluay), unless that cuts a word in two (Bølgen as ba lgen). A release name is read by the first; a title's name fits by any of them. One copy on each side, the app's and the checks', held to one list of names and one table: the exception ADR 0015 makes for names, so the app and the checks always agree on them.
_Avoid_: name rule, name fold, normalised name

### Retired and dropped words

Words for what was deleted, retired or never built: each points at where its full definition and history are kept. Use them only for the past. The old names of today's words, and what deleted features did, are in `docs/kaijuflow/word-history.md`.

**Auto-queue** (deleted, #226):
Deleted in #226 with its setting; the Head start replaced it. History: `docs/kaijuflow/word-history.md`.

**Short run** (retired by ADR 0010):
Retired with the timed runs; defined in ADR 0010, "The retired words".

**Pass** (retired by ADR 0010):
Retired with the timed runs; defined in ADR 0010, "The retired words".

**Round** (retired by ADR 0010):
Retired with the timed runs; defined in ADR 0010, "The retired words".

**Previous run** (retired by ADR 0010):
Retired with the timed runs; defined in ADR 0010, "The retired words".

**Speed test** (retired by ADR 0010):
Retired with the timed runs; defined in ADR 0010, "The retired words".

**Tuning test** (retired by ADR 0010):
Retired with the timed runs; defined in ADR 0010, "The retired words".

**Grouped run** (retired by ADR 0010):
Retired with the timed runs; defined in ADR 0010, "The retired words".

**Recording** (retired by ADR 0010):
Retired with the timed runs; defined in ADR 0010, "The retired words".

**Cake**:
A word of the search recipes, which were not built; defined in ADR 0012, "The recipes' words".

**Recipe**:
A word of the search recipes, which were not built; defined in ADR 0012, "The recipes' words".

**Pinch**:
A word of the search recipes, which were not built; defined in ADR 0012, "The recipes' words".

**Wrong flavor**:
A word of the search recipes, which were not built; defined in ADR 0012, "The recipes' words".

**Hollywood**:
The judge of the search recipes, which was not built; a check still keeps its search answers for it (#426). Defined in ADR 0012, "The recipes' words".

**Lucky break**:
A word of the search recipes, which were not built; defined in ADR 0012, "The recipes' words".

**Blind bake**:
A word of the search recipes, which were not built; defined in ADR 0012, "The recipes' words".

**Trophied**:
A word of the search recipes, which were not built; defined in ADR 0012, "The recipes' words".

**Cookbook**:
A word of the search recipes, which were not built; defined in ADR 0012, "The recipes' words".

**Bake-off**:
A word of the search recipes, which were not built; defined in ADR 0012, "The recipes' words".

**Challenge**:
A word of the search recipes, which were not built; defined in ADR 0012, "The recipes' words".

**Showstopper**:
A word of the search recipes, which were not built; defined in ADR 0012, "The recipes' words".

**Money Maker**:
A word of the search recipes, which were not built; defined in ADR 0012, "The recipes' words".

**Soggy Bottom**:
A word of the search recipes, which were not built; defined in ADR 0012, "The recipes' words".

**Cook**:
A word of the search recipes, which were not built; defined in ADR 0012, "The recipes' words".

## Parked Pre-1.0 Seams (Do Not Delete)

Code that looks unused today, or used by one thing only, but is kept on purpose for work planned before 1.0 (another Backend, more than one Usenet provider; no ticket yet). A dead-code cleanup leaves these alone ([Parked Pre-1.0 seams stay intact](tools/brain/docs/rules.md#parked-pre-10-seams-stay-intact)).

**Backend slot**:
The `Backend` interface (`src/backends/types.ts`) that every caller (stream handling, the Play entry, the status) goes through, with the Yamata Reactor (`src/backends/kaiju.ts`) its only Backend, and the **Parity** scenarios (`tests/integration/parity/`) that any Backend must pass. Kept so another Backend can be put behind it and judged by Parity. Keep the interface's shape and the scenarios, though one Backend uses them.

**Library hit**:
A Source the Backend already holds, which plays without a grab: the Hunt's `library` marks and its `via: 'library'` (`src/play/walk.ts`), found by the Backend's `findPrepared` (`src/backends/types.ts`, called from `src/play/playEntry.ts` and `src/play/streamHandler.ts`). The Yamata Reactor keeps what it prepared, through restarts, so its `findPrepared` finds it. Before 0.9.0 AltMount's always answered none.

**Pool and backup providers**:
The `UsenetProvider[]` list and its `type: 'pool' | 'backup'` (`src/types.ts`), and `appProvider` in `src/config/providerCrud.ts`, the first switched-on provider that is not a backup and has an address. The pages hold one provider today, but the list and its pool and backup kinds stay, for a backup provider: the Yamata Reactor takes a list of providers (`POST /v1/config`), and `src/backends/kaiju.ts` sends it the one `appProvider` gives.

**POST /api/indexers**:
The route (`src/routes/indexers.ts`) that saves an indexer as given, without the test search that `POST /api/indexers/add` needs, behind the sign-in like every `/api` route. No page calls it; the browser suites, the integration suites and `npm run ui:shots` seed an indexer with it. A deliberate test seam: keep it.
