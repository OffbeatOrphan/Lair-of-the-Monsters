# Developing Codename: Kaiju

How Codename: Kaiju is built, tested and checked, the settings only development uses (the dev switch and the tuning numbers), and how a Version is made. Using Codename: Kaiju is the [README](README.md)'s part.

## Building it

Use an isolated development environment with the Node.js version the [Dockerfile](Dockerfile) builds on, from the committed lockfiles.

```sh
npm ci
npm run build
cd ui
npm ci
npm run build
```

The Yamata Reactor, the Rust program that checks, prepares and streams (`distributor/`, its contract in [distributor/CONTRACT.md](distributor/CONTRACT.md)), needs the Rust that `distributor/rust-toolchain.toml` names. In the image it is `/app/kaiju-distributor`; `KAIJU_REACTOR_BIN` names another one to run.

```sh
cd distributor
cargo build --locked --bin kaiju-distributor   # makes target/debug/kaiju-distributor
```

## Testing it

```sh
npm run check              # what CI runs: build, the upstream guard, unit tests, typecheck of the tests, the Installer, the brain tools
npm run test:unit
npm run test:integration   # commit first: it rebuilds dist/ from committed code
npm run test:a4            # the built app in a sealed network namespace, on synthetic data only, and its cache across a restart
npm run check:release      # the Installer and what publishes a Version: compile, lint, tests
npm run check:upstream     # the upstream guard alone: nothing of the upstream project is left, in the files or in the build
npm run check:brain        # the speed-check tools: the same
```

The Yamata Reactor's own tests, in `distributor/`: `cargo fmt --check` and `cargo test --workspace --locked`.

Use fabricated credentials and synthetic fixtures for testing. The things the scripts don't tell you are in [docs/agents/testing.md](docs/agents/testing.md).

## The speed and real-use checks

- What a run is and how it is judged, and the words it uses: [tools/brain/docs/rules.md](tools/brain/docs/rules.md) and [GLOSSARY.md](GLOSSARY.md), "Measuring"; spec #183 replaced most of [ADR 0007](docs/adr/0007-speed-tests-play-as-at-home.md) (its amendment of 2026-11-20).
- How a run is made: [tools/brain/RUNBOOK.md](tools/brain/RUNBOOK.md); the tools: [tools/brain/README.md](tools/brain/README.md).
- The plan: spec [#58](https://github.com/OffbeatOrphan/Lair-of-the-Monsters/issues/58); the speed-test build: spec [#159](https://github.com/OffbeatOrphan/Lair-of-the-Monsters/issues/159); Codename: Kaiju fast and lean: spec [#183](https://github.com/OffbeatOrphan/Lair-of-the-Monsters/issues/183) (the map since 2026-11-20); one container with the Yamata Reactor: spec [#1313](https://github.com/OffbeatOrphan/Lair-of-the-Monsters/issues/1313).
- The latest results: the [Speed Check page](https://claude.ai/artifact/VUydiLAYH9gbJ63FtXk3qD).

## The dev switch

One setting, `devDiagnostics` in `config/config.json`, turns on what only development needs (GLOSSARY: Dev switch):

- the extra log lines and fields: with it on, every step line ends with `dev: true`, so a log made without it is never read as complete;
- the tuning numbers below.

It is off by default, so it is off in a Version. It is on in the test copies: [tools/brain/expected-settings.json](tools/brain/expected-settings.json) holds it, and a check's preflight stops when a copy does not have it. It has no switch in the settings app; add `"devDiagnostics": true` as a top-level key inside the existing JSON object in `config/config.json` without replacing the other keys:

```json
"devDiagnostics": true
```

## The log

Every line Codename: Kaiju writes passes through [src/utils/appLog.ts](src/utils/appLog.ts), which takes out saved keys and passwords, install keys and what follows an address's `?`. Titles, release names and usernames are written only with **Detailed log** on (the Status page's switch, `detailedLog` in `config.json`, off by default): a line that writes one wraps it in `named()`. The test copies run with it on, since the checks read titles from the log. `tests/integration/app-log.mjs` reads the real server's whole log for what must not be in it.

## The tuning numbers

The tuning numbers are env-only values that change how Codename: Kaiju plays. They live in one list, [src/config/tuning.ts](src/config/tuning.ts), and work only with the dev switch on: with it off each gives its default, and one startup line names those that were set and ignored (`Tuning numbers set but ignored, since the dev switch is off: …`). With it on the startup line names those in use. They are left out of `.env.example`, since a user who set one would change how Codename: Kaiju plays.

| Env | What it sets | Default |
|---|---|---|
| `PLAY_MOVIES_TIMEOUT` | How long the Play entry waits for the Backend to prepare a film's Source, in seconds (0 to 90; 0 sets no limit here). The Yamata Reactor itself gives up after 30 | 30 |
| `PLAY_TV_TIMEOUT` | The same for an episode | 15 |
| `PLAY_SEASON_PACK_TIMEOUT` | The same for an episode in a season pack | 30 |
| `PLAY_CANDIDATE_COUNT` | The Sources the Play-time check checks at once, from the top of the list down (1 to 10) | 3 |
| `PLAY_WHEN_TO_RESOLVE` | When the Play entry begins: `on-results` (the Head start: as soon as a player asks for the list) or `on-tile-selection` (on a press of the Play entry). It overrides the Playback page's Head start setting; with the dev switch off that setting applies | the saved setting, else `on-results` |
| `PLAY_FIRST_SOURCE_SWITCH_MS` | The slow-click time: a clicked list entry still loading after this long gets Pulse Hunt's next Source prepared beside it, and whichever is ready first plays, in milliseconds (0 turns it off, 50000 at most). It overrides the Playback page's seconds; with the dev switch off that setting applies | the saved setting, else 5000 |
| `PLAY_MAX_SELF_REDIRECTS` | The self-redirect limit of a play: how often Codename: Kaiju answers a waiting player with a redirect to itself before it stops redirecting | 500 |

The settings env can set for a user are not tuning numbers and work with the dev switch off: the indexers' search timeout (`SEARCH_TIMEOUT`) and the User-Agent override (`CODENAME_KAIJU_USER_AGENT`). They are in [.env.example](.env.example).

## How a Version is made

The owner types four lines, `open`, `ship`, `sign` and `finish`, and clicks "Publish release". The AI (the lead agent) does everything between them and hands over one line at a time. The example Version here is 0.9.0; a Test Version (GLOSSARY) goes the same way as `0.9.0-test.1`.

The rules behind it: [Only the owner publishes a Version](tools/brain/docs/rules.md#only-the-owner-publishes-a-version), [Only the owner pushes to the app's public repo](tools/brain/docs/rules.md#only-the-owner-pushes-to-the-apps-public-repo), [A copy is proven in the Lair first](tools/brain/docs/rules.md#a-copy-is-proven-in-the-lair-first), [A Version passes on the blank machine first](tools/brain/docs/rules.md#a-version-passes-on-the-blank-machine-first), [Every Version gets a security check first](tools/brain/docs/rules.md#every-version-gets-a-security-check-first).

### The owner's lines

Paste each line into a terminal window of your own, in any folder. That goes for every line of yours on this page.

| | You type | What it does |
| --- | --- | --- |
| 1 | `ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/release.py open 0.9.0` | Puts the copy on a branch of the public repo and opens its pull request. From then on it is public. |
| 2 | `ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/release.py ship 0.9.0` | Puts that same copy in the public `main`, removes the branch and tags the Version. GitHub then builds the draft. |
| 3 | `ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/release.py sign 0.9.0` | Searches the draft, asks your signing password and signs it. |
| 4 | `ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/release.py finish 0.9.0` | Puts the signature on the draft, searches it a last time and gives you its link. |
| 5 | You click "Publish release", on the page of the link line 4 gives | Publishes the Version. |

- **Only type a line when the AI gives it to you.** Each line asks for the passphrase of your key in a box on the screen.
- **It shows its plan, then waits 5 seconds.** Ctrl+C stops it. A line typed too early or twice does no harm.
- **Then tell the AI how it ended:** the AI does not see that window.
  - A line starts with `Stopped:`? Copy everything from there to the end: why it stopped, what was done and what was not, and what comes next.
  - Else, when its last line starts with `Next:`, say "it ended with Next".
  - Neither? Copy what it says.
- **To take the copy back before line 2:** `ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/release.py withdraw 0.9.0`. It says what stays readable by direct link.

### The lead's steps, in order

Work in `~/code/Lair-of-the-Monsters`, on `main` and up to date (`git -C ~/code/Lair-of-the-Monsters pull`). The tools refuse an old or changed folder and name this one; only `versiontest.py rehearse` does not ask, so that a rehearsal can try a branch's tools.

Before each of the owner's lines, run it yourself with `--practice` at the end and without `ck-owner`. It changes nothing, and it names what it could not check. Hand the line over only when its step below says so and practice ends well: exit 0, and no line that starts with "Warning" (it warns where the real line would stop at the folder). "Cannot tell" is never a yes.

You do not see the owner's terminal. After each line, wait until they say how it ended. "It ended with Next": go on with the next step. `Stopped:`: read what they copied, then "When a step stops", below. When in doubt after `open` or `ship`, the same practice line says "All of it is done already" once it is.

1. **The Version's branch.** Check that the Version's ticket holds the owner's bar: no bar, no Version. On a branch `release-0.9.0` from `main`, raise the number in `package.json` and write `release/notes/0.9.0.md` ("The notes", below). A Test Version uses its Version's branch, number and notes. Push it and open its pull request to `main`. The push also starts the proof of the copy (`.github/workflows/clean-copy-proof.yml`), about 10 minutes.
   - From the main folder, see which files would be new to the public repo and what is missing: `git fetch origin`, then `python3 -I tools/brain/cleancopy.py 0.9.0 --dry-run --commit origin/release-0.9.0`.
   - **Done when** the pull request is merged and, after another `git fetch origin`, `python3 -I tools/brain/copyproof.py ask --commit origin/main` says "Yes". "Still running": ask again later. "No": "When a step stops", below.
2. **The copy.** Bring the main folder up to date, then `python3 -I tools/brain/cleancopy.py 0.9.0`. It stops, with nothing made, at a file the public repo never had. Look at each such file. When all of them belong there, list them one path a line in a file and add `--allow-new-file <file>`.
   - **Done when** it ends with exit 0, and `python3 -I tools/brain/release.py open 0.9.0 --practice` ends well. Hand over line 1.
3. **GitHub's tests, after `open`.** Find the pull request's number with `gh pr list -R OffbeatOrphan/Codename-Kaiju --head version-0.9.0`. Watch it with `python3 -I tools/brain/prwatch.py <n> --repo OffbeatOrphan/Codename-Kaiju --watch`, about 8 minutes; it only reads. Then look at everything public: `python3 -I tools/brain/lookout.py`.
   - **Done when** the watcher says GREEN, the lookout ends with exit 0, and `python3 -I tools/brain/release.py ship 0.9.0 --practice` ends well. Hand over line 2. Never GitHub's merge button: it makes another commit than the one that was searched and tested.
4. **The draft, after `ship`.** GitHub builds it in about a minute and a half ("What GitHub builds", below): `gh run list -R OffbeatOrphan/Codename-Kaiju --workflow publish-version.yml --limit 3`. After a new copy there are two runs for the same tag: only the one on the commit that `ship` named counts (`--json headSha,event,conclusion`).
   - **Done when** the run for `v0.9.0` with the event `push` says `completed` and `success`. You cannot see the draft itself: GitHub shows it only to the owner's key.
5. **The checks before the signature.** When the bar names a check, prepare it with `--version 0.9.0` ([RUNBOOK.md](tools/brain/RUNBOOK.md)); the owner starts it in their terminal window, with `ck-owner` before the line, since it reads the draft. It runs on the draft's own image. The security check (its rule is linked above) is done by now too, since a fix after the signature means signing and testing again. Last changes to the words of the notes come now ("The notes", below).
   - **Done when** the bar is met, the security check is done, and `python3 -I tools/brain/release.py sign 0.9.0 --practice` ends well. Hand over line 3.
6. **The blank machine, after `sign`.** `python3 -I tools/brain/versiontest.py 0.9.0`, about 7 minutes. You run it, without the owner's key. It tries the update from the newest published Version, then a forced failure that must go back by itself.
   - **Where it runs:** you start it on the Dell, and the blank machine runs on the ThinkPad. When the ThinkPad cannot start it, it says why and goes on on the Dell. Its first line names the computer. Signing, both keys and the record of what passed stay on the Dell. It needs 6 GB of free memory there and waits up to 10 minutes for it. It waits for a live check that plays on the ThinkPad, two hours at most, and a check started meanwhile waits for it.
   - **How far it is:** `~/.local/share/kaijuflow-signed/v0.9.0/progress.json` has the step, when it started and how long it took last time.
   - **Done when** it says "passed on the blank machine", and `python3 -I tools/brain/release.py finish 0.9.0 --practice` ends well. Hand over line 4.
7. **The publish, after `finish`.** The owner opens the link, reads the notes, sees that the install and the removal line are both there, and clicks "Publish release". If that button is not there, the edit button (the pencil) shows it. "Set as a pre-release" is not ticked; for a Test Version it stays ticked. Before `finish` ended well, nothing is published: a Version published without its signature is offered to no installed Codename: Kaiju, and can no longer get one this way.
   - Right after it, run `python3 -I tools/brain/lookout.py`.
   - **Done when** the lookout ends with exit 0, and the list of step 4 has a run for `v0.9.0` with the event `release` that says `success`. That run gives the image its number and builds nothing.

### When a step stops

A stopped line says why, and its `Next:` line says who acts. This table is for what needs more than that. **"A new copy"** means: the fix goes to `main` as in step 1, from a new branch `release-0.9.0`, then steps 2 and 3 again. Typed again, `open` puts the new copy in the old one's place, on the branch only.

| What happened | What to do |
| --- | --- |
| **A tool refuses its folder** | Go to the folder it names and bring it up to date. Another merge alone does not stop the tools, only one that changes `tools/`, `release/` or `installer/`. |
| **The proof says "No": a test failed** | Read the run it names. Failed by chance: start it again with `gh run rerun <run> --failed`, and the flaky test gets its own fix. A real bug: a new copy. |
| **The proof says "No": the run was stopped** | Pushing the same commit again starts nothing. Start it by hand: `gh workflow run clean-copy-proof.yml --ref release-0.9.0`. |
| **The proof says "No": the run does not count** | The branch has its own workflow or tools. They go into `main` first; then merge `main` into the branch and push it. |
| **The proof says "No": no run was on these files** (a late merge) | Something merged since the proof changes the copy. Prove `main` as it is now: `git fetch origin`, then `git push origin origin/main:refs/heads/release-0.9.0`. At "Yes", make the copy again (step 2). |
| **A test failed on GitHub after `open`, by chance** | Read it with `python3 -I tools/brain/prwatch.py <n> --repo OffbeatOrphan/Codename-Kaiju --fail-log`. Wait until no test runs any more, then the owner types line 1 again: only the failed tests start again. |
| **A test failed on GitHub after `open`, a real bug** | A new copy, and the owner types line 1 again. |
| **The lookout finds something before `ship`** | Tell the owner at once and hand over the `withdraw` line. Its last lines name what stays readable until GitHub's support removes it. Then a new copy without the find. If the find is not in the copy (another page or repo of the account), it is put right there. |
| **The lookout finds something after `ship`** | Tell the owner at once. `withdraw` refuses now: `main` is public history. Nothing is signed or published until the owner has decided. |
| **The lookout says "Cannot tell"** | Run it again later. GitHub answers only some questions an hour without a login. |
| **GitHub refuses the owner's key** | The line names the permission. The owner adds it on GitHub's page of their keys and types the line again. |
| **The draft's build failed, by chance** | Typing `ship` again starts nothing, as the tag is right already. Find the run with the list of step 4 and read it: `gh run view <run> -R OffbeatOrphan/Codename-Kaiju --log-failed`. The owner starts it again: `ck-owner gh run rerun <run> --failed -R OffbeatOrphan/Codename-Kaiju`, or "Re-run jobs", then "Re-run failed jobs", on that run's page. |
| **The draft's build refused the Version, or shows a real bug** | A new copy, then `ship` again: it moves the tag, and the new draft takes the old one's place. The old draft stays until the new build has ended: `sign` and `finish` refuse it. |
| **`sign` finds something in the title or the notes** | Change the words ("The notes", below), then the owner types line 3 again. |
| **`sign` finds something in the files or the image, or the draft is not what the tag makes** | Nothing was signed. A find: a new copy, then `ship` and `sign` again. A difference: tell the owner, and find out why before anything is signed. |
| **The blank machine's test was stopped, lost the ThinkPad, or failed by chance** | None of these is a pass. Read the log it names. The same line again goes on where it was; what passed is kept. |
| **The blank machine's test shows a real bug** | A new copy, then `ship`, `sign` and the whole test again: a pass counts for one exact draft. |
| **`finish` says the draft changed since it was signed** | Find out what changed it. Then `sign`, the blank machine and `finish` again. |
| **The words on the draft changed after `finish`** | The owner types line 4 again before the publish, for one letter too. |
| **The words changed after the publish** | The owner types `ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/signversion.py search 0.9.0`, then you run `python3 -I tools/brain/lookout.py`. |

A number is spent only once it is published. Until then the same number is used again; a published one never is.

### The notes

`release/notes/0.9.0.md` says in plain words what is new. It is written by hand, never made from commits or pull requests.

- Leave out the Version's name and the Install section: the publishing workflow adds both.
- Codename: Kaiju's What changed shows the notes to people who update, without the sections headed exactly "What you need" and "Install" (each up to the next heading of the same or a higher level; `ui/src/app/version/Notes.tsx`). So put nothing there that an update needs said, and let the rest read well without them.
- **A change once the draft is there** is made in `release/notes/` and on the draft. The file itself never goes on the draft: it may have two marks where the draft has its install and removal lines. So the owner fetches the draft's own text, the AI changes the words in it, and the owner puts it back:

  ```
  ck-owner gh release view v0.9.0 -R OffbeatOrphan/Codename-Kaiju --json body --jq .body > /tmp/notes-0.9.0.md
  ck-owner gh release edit v0.9.0 -R OffbeatOrphan/Codename-Kaiju --notes-file /tmp/notes-0.9.0.md
  ```

### What GitHub builds

The tag starts the workflow "Publish a Version" ([.github/workflows/publish-version.yml](.github/workflows/publish-version.yml)). It runs only for the repo's owner and only in the app's public repo. It refuses a tag of another form or number, a number already published, a commit without the Version's written notes, and one whose `installer/rescue.py` lacks the owner's two public keys. It builds the image once from the tagged commit, for `linux/amd64` only, pushes it to `ghcr.io/offbeatorphan/codename-kaiju` as `<number>-candidate`, and makes a hidden draft Release (marked as a pre-release for a Test Version) with:

- `codename-kaiju-version.json`, the Version file: the number, the commit, the fingerprints of Codename: Kaiju's image and of the three files below, and the address of the Releases list, where installed copies look for Versions from then on;
- `docker-compose.yml`, the Version's compose file: this repo's development one made project `codename-kaiju` (the everyday Codename: Kaiju), with the image by fingerprint and no build line;
- `codename_kaiju.py`, the Installer's program (`installer/codename_kaiju.py` of the tagged commit; spec #565, ADR 0016);
- `rescue.py`, the rescue program (`installer/rescue.py` of the tagged commit; ADR 0017);
- the notes: the Version's name, its text from `release/notes/`, and the Installer's install line and removal line for this tag. Each downloads this Version's `codename_kaiju.py` from its own Release and runs it with `sudo`; both stay as they are when the notes are changed.

The publish starts it again: it adds the number as a tag to the same image and builds nothing. There is no `latest` tag: installs name fingerprints. Everything but checkout, build and push is [release/publishversion.py](release/publishversion.py), tested with a fake GitHub in `npm run check:release`.

**0.1.0 went out in another order** (#587; the owner's choice for that Version): the owner published the draft as a pre-release before its check and made the image package public (once); the lead installed it on `brain` from the Release page's line, set it up through its pages and played titles on it; the full check ran on the same image with the installed copy stopped meanwhile (`--stop-everyday-kaijuflow`, on the owner's word); the owner ruled on its one fail, then made it the full release, which built nothing. So a pre-release is not always a Test Version: the number tells them apart. Published as a pre-release, a number is spent too. No later Version can go out that way: `sign` and `finish` refuse a published one.

### The owner's signature

Installed copies take an update only when the owner signed its Version file (ADR 0017; spec #574). The owner signs with `sign`, line 3 of "The owner's lines". It asks for a password, so it refuses inside Claude Code. The password is never typed in a chat.

- **What `sign` does before it asks:** it looks for anything old or private in the draft's title, notes and files and in the whole image, one to two minutes. An image found clean is searched again only when the image, the search or what it looks for changed. Then it holds the draft against the commit the owner tagged in `~/code/Codename-Kaiju`: the commit, the one image, both programs, the compose file and the address of the Releases list. With a find or a difference it asks for no password and signs nothing.
- **What it keeps:** the signature and the draft's exact files, title and notes, in `~/.local/share/kaijuflow-signed/`. The blank machine's test reads those. A Test Version's signature goes on its draft at once; a Version's goes on with `finish`, once that test passed. A draft built again is signed again.
- **What `finish` leaves:** a receipt of its last search, of exactly what it read, in `~/.local/share/kaijuflow-searched/`. The lookout holds each published Version above 0.8.0 against its receipt, so a later change is noticed.
- **The keys, made once:** `python3 -I ~/code/Lair-of-the-Monsters/tools/brain/signversion.py make main`, then `python3 -I ~/code/Lair-of-the-Monsters/tools/brain/signversion.py make spare`. Each makes one file, locked with its own password, and says where it is; the owner copies both files into their own cloud, never to GitHub. The AI then runs `python3 -I tools/brain/signversion.py public` and puts the two public lines (not secret) in `KEYS` in `installer/rescue.py`, as two quoted lines, with a pull request.
- **A lost file or password:** the cloud's copy goes back in its place, or the spare key signs: `ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/signversion.py 0.9.0 spare`. Nothing else is lost. To change a key, a Version carries the new `KEYS` and is signed with a key the computers still accept; with both keys lost, each computer needs one install by hand.

### Before the repo moves or goes private

Installed copies look for Versions at one address, the list of Releases. Each signed Version file says in `place` where to look from then on, and the signed one with the highest number a computer has seen counts (#705). The computer goes over once the list there holds a signed Release of that number or a higher one; until then it keeps looking at the old place, and afterwards it never asks the old one again. So do this in order, while the repo is still public where it is:

1. **Have the new place first.** The new account or repo name must be the owner's before a Version names it: whoever has that address decides what computers see there (never what they install, which is signed). It must be a list in GitHub's form that anyone can read without logging in: `https://api.github.com/repos/<owner>/<repo>/releases`. A private repo's list and files cannot be read, so if the code goes private, the Releases go to a public repo of their own.
2. **Publish a Version that says so, at the old place.** In `step_draft` of [release/publishversion.py](release/publishversion.py), set `place` to the new address, and `PLACE` in `tools/brain/signversion.py` to the same, with a pull request; then make, sign, test and publish the Version as always. `sign` refuses a draft whose `place` is another. Computers with a Version follow only a Version no longer marked a pre-release; every later one published at the old place must say the new address too.
3. **Put that Release at the new place.** When GitHub moves or renames the repo, the Releases go along. Into another repo, copy it: the same tag, notes and files, byte for byte, with `codename-kaiju-version.json.sig`, published and not a pre-release. Check it in a browser window that is not logged in: the address opens, and the Release's files download.
4. **Keep the images public.** Version files and compose files name them at `ghcr.io/offbeatorphan/codename-kaiju`, and going back to an older Version downloads them from there. The package's visibility is its own setting on GitHub: look at it after the change. A move to another account leaves the images at the old name, so that account and its package stay.
5. **Change the addresses in the code** for the Versions after it: `PAGES` and `FIRST_PLACE` in `installer/codename_kaiju.py`, `RELEASES_LIST` and the repair line in `src/setup/helperRepair.ts`, `REPO` in `release/versionfile.py`, `IMAGE` there too if the images move, and the links in README.md, INSTALLATION.md and SETUP.md. `step_draft` takes the workflow's own repo again if the Releases are made there.
6. **Leave the old place open as long as possible**, and never give its name away. A computer looks every hour (every 6 hours up to 0.9.4), but only while it is on, and nothing tells us which computers went over. One that was off all that time needs one install by hand from the new place, which keeps its settings. So does 0.1.0, which has no Updater.

A wrong address in a published Version is put right by a higher Version at the old place, as long as that is still open.

## Working on it

- [CLAUDE.md](CLAUDE.md) points at everything an agent needs; [docs/agents/resume.md](docs/agents/resume.md) is how a session resumes.
- What can start now: `python3 -I tools/brain/frontier.py` (the current Milestone's tickets, then every other open one, with no open blocker).
- Decisions: [docs/adr](docs/adr/).
