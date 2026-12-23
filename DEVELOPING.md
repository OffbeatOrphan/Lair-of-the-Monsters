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

Use fabricated credentials and synthetic fixtures for testing. The things the scripts don't tell you are in [docs/agents/testing.md](docs/agents/testing.md).

## The speed and real-use checks

- What a run is and how it is judged, and the words it uses: [tools/brain/docs/rules.md](tools/brain/docs/rules.md) and [GLOSSARY.md](GLOSSARY.md), "Measuring"; spec #183 replaced most of [ADR 0007](docs/adr/0007-speed-tests-play-as-at-home.md) (its amendment of 2026-11-20).
- How a run is made: [tools/brain/RUNBOOK.md](tools/brain/RUNBOOK.md); the tools: [tools/brain/README.md](tools/brain/README.md).
- The plan: spec [#58](https://github.com/OffbeatOrphan/Lair-of-the-Monsters/issues/58); the speed-test build: spec [#159](https://github.com/OffbeatOrphan/Lair-of-the-Monsters/issues/159); Codename: Kaiju with AltMount, fast and lean: spec [#183](https://github.com/OffbeatOrphan/Lair-of-the-Monsters/issues/183) (the map since 2026-11-20).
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
| `PLAY_MOVIES_TIMEOUT` | How long the Play entry waits for the Backend to prepare a film's Source, in seconds (0 to 90; 0 waits without a limit) | 30 |
| `PLAY_TV_TIMEOUT` | The same for an episode | 15 |
| `PLAY_SEASON_PACK_TIMEOUT` | The same for an episode in a season pack | 30 |
| `PLAY_CANDIDATE_COUNT` | The Sources the Play-time check checks at once, from the top of the list down (1 to 10) | 3 |
| `PLAY_WHEN_TO_RESOLVE` | When the Play entry begins: `on-results` (the Head start: as soon as a player asks for the list) or `on-tile-selection` (on a press of the Play entry). It overrides the Playback page's Head start setting; with the dev switch off that setting applies | the saved setting, else `on-results` |
| `ALTMOUNT_PREPARE_TIMEOUT` | The AltMount prepare cap: how long AltMount may take to prepare a Source, in seconds (at least 1) | 300 |
| `PLAY_FIRST_SOURCE_SWITCH_MS` | The switch to the next Source: a clicked list entry still loading after this long gets the next Source prepared beside it, and whichever is ready first plays, in milliseconds (0 turns it off) | 25000 |
| `PLAY_STREAM_MAX_RECONNECTS` | The reconnect limit of a play: how many reconnects in a row with no film between them Codename: Kaiju makes to the Backend before it gives up a stream (one after film came through does not count; `STREAM_MAX_RECONNECTS` works too) | 30 |
| `PLAY_MAX_SELF_REDIRECTS` | The self-redirect limit of a play: how often Codename: Kaiju answers a waiting player with a redirect to itself before it stops redirecting | 500 |

The settings env can set for a user are not tuning numbers and work with the dev switch off: the indexers' search timeout (`SEARCH_TIMEOUT`), AltMount's address (`ALTMOUNT_URL`, `ALTMOUNT_API_KEY`, `ALTMOUNT_CATEGORY`) and the User-Agent override (`CODENAME_KAIJU_USER_AGENT`). They are in [.env.example](.env.example).

## How a Version is made

A Version (GLOSSARY) is made in five steps, and only the owner takes the first and the last (ADR 0018; [rules.md](tools/brain/docs/rules.md), "Only the owner publishes a Version"). The lead gives the owner the tag line only when the Version's ticket holds the owner's bar for it: no bar, no Version.

**Before the tag: a clean copy with its notes.** A Version is built in the app's public repo, from the clean copy of this one ([tools/brain/README.md](tools/brain/README.md), "The app's clean copy and the clean test"). With normal pull requests here, the lead raises `package.json`'s number and writes the Version's notes in plain words in `release/notes/<X.Y.Z>.md` (a Test Version uses its Version's), without the Version's name and the Install section, which the publishing workflow adds. They are never made from commits or pull requests. Codename: Kaiju's What changed shows the notes to people who already have Codename: Kaiju, so it leaves out the sections headed exactly "What you need" and "Install" (at any heading level, up to the next heading of the same or a higher level; `ui/src/app/version/Notes.tsx`): put nothing in them that an update needs said, and let the rest read well without them. All of that is on the Version's branch, `release-<number>`: each push there makes the copy on GitHub and runs its tests (`.github/workflows/clean-copy-proof.yml`). Once that branch is merged, the copy is made here from `main` (`python3 -I tools/brain/cleancopy.py <number>`): the same files, so the same proof. It says when the notes or the number are missing, and when anything old or private is in the copy, the notes too. Once a copy was pushed, a file `Codename-Kaiju` never had stops it, with nothing made, until the line names it with `--allow-new <path>` (#1254); the search always runs. Only with nothing found, and with "Yes" from `python3 -I tools/brain/copyproof.py ask --folder ~/code/Codename-Kaiju` (this very copy passed every test in the Lair), is the owner asked for the go to push it.

**The folder.** The tools that make the copy, search, sign and test a Version refuse to run from an old or changed folder, and name the one to use (`tools/brain/freshfolder.py`). Another merge during a Version does not stop them unless it changes `tools/`, `release/` or `installer/`.

**The way in: a branch, its six tests, then the same commit to `main`.** The public `main` takes a commit only once six tests passed on that very commit (Small tests, A4 test, Big app test 1 to 4), from the owner too. The lead gives the owner these lines one at a time, with the Version's number, to type in the session (`ck-owner`: tools/brain/README.md):

1. The copy goes to a branch. From here on it is public.

   ```
   ! ck-owner git -C ~/code/Codename-Kaiju push origin main:version-0.1.0
   ```

2. A pull request starts the six tests:

   ```
   ! ck-owner gh pr create -R OffbeatOrphan/Codename-Kaiju --base main --head version-0.1.0 --title "Codename: Kaiju 0.1.0" --body "Codename: Kaiju 0.1.0"
   ```

   Right after it the lead runs `python3 -I tools/brain/lookout.py` by hand. With "Cannot tell" it is run again: that is no clean answer. With a find, tell the owner: nothing goes to `main`, and they type line 4 at once, which also closes the pull request. Its commits stay readable on GitHub after that, until GitHub's support removes them.
3. With all six passed and nothing found, the same commit goes to `main`, and GitHub marks the pull request as merged by itself. **Never the merge button:** it makes a new commit by another author, which the check before a push never saw.

   ```
   ! ck-owner git -C ~/code/Codename-Kaiju push origin main
   ```

4. The branch goes:

   ```
   ! ck-owner git -C ~/code/Codename-Kaiju push origin --delete version-0.1.0
   ```

When a test fails, the fix is made here, the copy is made again, and line 1 is typed with `push -f` (the branch only, never `main`); the pull request takes the new commit, its tests start over, and the lead runs `python3 -I tools/brain/lookout.py` again. A copy made again after its tests passed is another commit, so GitHub refuses line 3 until the new one has passed.

Not proved yet (2026-12-12): GitHub's documentation says a commit whose required tests passed on another branch may be pushed straight to the protected one, and the tests of a pull request are kept on the branch's own commit; neither was tried on the public repo. Nor is it known here what the owner's key may do. When GitHub refuses a line, nothing has changed there, and its message says which case it is. ("Nothing was pushed (door 1, ...)" is not GitHub's: the check before a push refused it here, and says why. Nothing went out; the lead reads the reason and makes the copy again.)
- **"workflow" or "workflows" (line 1):** the key may not change the test files in `.github/workflows/`. The owner gives that key "Workflows: read and write" on GitHub's page of their keys, and types the line again.
- **"Resource not accessible" (line 2):** the key may not open pull requests. The owner opens it in the browser, logged in, with the same title: `https://github.com/OffbeatOrphan/Codename-Kaiju/compare/main...version-0.1.0`.
- **"protected branch" (line 3):** the lead checks that the pull request's newest commit is the copy's, and that all six passed on it. If so, GitHub does not take the commit this way, and the owner decides. The way that keeps the same commit: the owner switches off "Do not allow bypassing the above settings" for `main` in the repo's settings, types line 3 again, and switches it on at once; the lead reads the setting back. Still never the merge button.

**Whose key.** GitHub shows a draft Release only to a key that can write to its repo. The agents' GitHub key is scoped to the Lair and has no write access to `OffbeatOrphan/Codename-Kaiju`, so for it a draft is "release not found". Release pushes, tags and draft Release operations use the owner's passphrase-locked release key through `ck-owner`. Every step below that reads or changes a draft is the owner's, with `ck-owner` before the command:

| Step | What it does with the draft | Who types it, and where |
| --- | --- | --- |
| 1, the tag line | Makes GitHub build it | The owner, in their own terminal |
| 3, a check with `--version` | Reads its Version file | The owner starts it, in their own terminal |
| `ck-owner python3 -I tools/brain/signversion.py search 0.1.0` | Reads all of it | The owner, in the session with `!` before it |
| `ck-owner python3 -I tools/brain/signversion.py 0.1.0` | Reads all of it; puts a Test Version's signature on it | The owner, in their own terminal |
| 4, `versiontest.py` | Reads its files; puts the signature on it | The owner, in their own terminal |
| 5, `ck-owner gh release edit` | Changes its notes | The owner, in the session with `!` before it |
| 5, "Publish release" | Publishes it | The owner, in the browser |

The lead needs no key to read what is public: the tests, `main`, a published Release, and `python3 -I tools/brain/lookout.py`, which never logs in.

**The five steps:**

1. **The owner tags it.** The lead gives the owner this line, with the Version's number, to type in the copy's folder (`~/code/Codename-Kaiju`) in their own terminal (an agent's own Bash is refused); `ck-owner` asks their passphrase for the push, made with their own key (tools/brain/README.md, `ck-owner`):

   ```sh
   git fetch origin && s=$(gh release view v0.1.0 --json isDraft --jq .isDraft 2>&1); case "$s" in true|*"release not found"*) git tag -f v0.1.0 origin/main && ck-owner git push -f origin refs/tags/v0.1.0 ;; *) echo "Not tagged: v0.1.0 is published, or GitHub could not say ($s)" ;; esac
   ```

   It tags `main`'s tip, but only when GitHub has no Release of the number or only its draft (which the question, asked with the agents' key, cannot see: both answers tag): a published Version's tag is never moved (its Release's source archives would change). A Version is tagged `vX.Y.Z`, a Test Version `vX.Y.Z-test.N` (`v0.1.0-test.1`, `v0.1.0-test.2`, …). `X.Y.Z` must be Codename: Kaiju's own number, in `package.json`.
2. **GitHub builds a draft.** The tag starts the publishing workflow, "Publish a Version" ([.github/workflows/publish-version.yml](.github/workflows/publish-version.yml)), which runs only for the repo's owner and only in the app's public repo: its file is in this repo too, where it refuses every tag and Release before it builds or tags anything. It refuses a tag of another form or number, a number already published, a commit without the Version's written notes, and one whose `installer/rescue.py` lacks the owner's two public keys ("The owner's signature", below). It builds the image once from the tagged commit, for `linux/amd64` only (the Beta's), with the tag's number in it, pushes it to `ghcr.io/offbeatorphan/codename-kaiju` as `<number>-candidate`, and makes a hidden draft Release, marked as a pre-release for a Test Version, holding:
   - `codename-kaiju-version.json`, the Version file: the number, the commit and the fingerprints of Codename: Kaiju's and AltMount's images and of the three files below, and the address of the Releases list, where installed copies look for Versions from then on;
   - `docker-compose.yml`, the Version's compose file: this repo's development one made project `codename-kaiju` (the everyday Codename: Kaiju), with both images by fingerprint and no build line;
   - `codename_kaiju.py`, the Installer's program (`installer/codename_kaiju.py` of the tagged commit; spec #565, ADR 0016);
   - `rescue.py`, the rescue program (`installer/rescue.py` of the tagged commit; ADR 0017);
   - the notes: the Version's name, its text from `release/notes/`, and an Install section with the Installer's two lines for this tag, the install line and the removal line. Each downloads this Version's `codename_kaiju.py` from its own Release and runs it with `sudo`; both stay as they are when the notes are changed on the draft.

   Everything but checkout, build and push is [release/publishversion.py](release/publishversion.py), tested with a fake GitHub in `npm run check:release`.
3. **The check its bar names runs on that image.** When the bar names one, the lead prepares that check with `--version <number>` (`tools/brain/RUNBOOK.md`) and the owner starts it with `ck-owner` before the line (only its questions about the Version's Release get the key, nothing else it starts): it reads the Version file from the draft, downloads the image by its fingerprint and checks it, and refuses when the test copy's AltMount is not the Version's.
4. **The blank machine tests its update.** The rule: [rules.md](tools/brain/docs/rules.md#a-version-passes-on-the-blank-machine-first), "A Version passes on the blank machine first". The owner signs the draft (`ck-owner python3 -I tools/brain/signversion.py 0.1.2`, "The owner's signature", below), then types this in their own terminal, where the main checkout's `installer/rescue.py` holds the owner's keys:

   ```sh
   ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/versiontest.py 0.1.2
   ```

   It gives the blank test machine (`~/kf-test-machine`) the draft's exact files and the signature, as if they were published, and tries there the update from each older Version that has the Updater (with none, from the newest Test Version), then a forced failure, which must go back by itself with the settings kept. Each starts on a blank machine. When all passed, the tool puts the signature on the draft, and nothing else does: installed copies take no Version without it. What passed counts for that exact draft only: one built again is signed and tested again. Published too early, even as a pre-release, a Version can no longer get its signature this way, so no installed Codename: Kaiju is offered it. When something did not pass, the tool names the step and its log; a passed step is kept, so the same line goes on where it stopped. The machine needs 6 GB of free memory and does not start while a check plays.
5. **The owner reads the notes and publishes.** A last change to the words is made in `release/notes/` here and on the draft (editing a draft's notes is allowed), and the owner reads them there. The file in `release/notes/` never goes on the draft itself: it has two marks where the draft has its install and removal lines. The draft's own text is fetched with `! ck-owner gh release view v0.1.0 -R OffbeatOrphan/Codename-Kaiju --json body --jq .body > /tmp/notes-0.1.0.md`, the lead changes the words in it, and it goes back with `! ck-owner gh release edit v0.1.0 -R OffbeatOrphan/Codename-Kaiju --notes-file /tmp/notes-0.1.0.md`. The owner sees that both lines are still there. Then, in this order:
   - **The last search, on the final draft,** with the signature on it and the last words in it: `! ck-owner python3 -I tools/brain/signversion.py search 0.1.0`. Only with "Nothing old or private was found" and "This was the last search" is it published. That search leaves a receipt of the title, the notes, the files and the image's fingerprint in `~/.local/share/kaijuflow-searched/`, and the lookout holds the published Version against it (#1283). A search before the signature went on leaves none and says so; every new search voids the receipt before it.
   - **No edit after it.** Anything changed on the draft, one letter too, means that search again. So does a wanted edit after the publish: the same line, then the lookout again.
   - **The owner publishes it** with "Publish release" on GitHub's Releases page, with "Set as a pre-release" not ticked (a Test Version keeps it ticked).
   - **The lead runs `python3 -I tools/brain/lookout.py` by hand at once.** It looks at everything public without a login, and says so when a published Version above 0.8.0 has no receipt of its last search or differs from it, and in what; a find goes to the owner at once.

   The publish runs the workflow again: it adds the number as a tag to the same image (`ghcr.io/offbeatorphan/codename-kaiju:0.1.0`) and builds nothing. There is no `latest` tag: installs name fingerprints.

A number is spent only once it is published. When a candidate fails and is fixed, the owner types the same tag line again once a new clean copy with the fix is in `main` ("The way in"): the tag moves to the fixed commit, and the workflow replaces the draft and its image. A published number is never built again.

**0.1.0 went out in another order** (#587; the owner's choice for that Version): the owner published the draft as a pre-release before its check and made the image package public (once); the lead installed it on `brain` from the Release page's line, set it up through its pages and played titles on it; the full check ran on the same image with the installed copy stopped meanwhile (`--stop-everyday-kaijuflow`, on the owner's word); the owner ruled on its one fail, then made it the full release, which built nothing. So a pre-release is not always a Test Version: the number tells them apart. Published as a pre-release, a number is spent too. Which order the next Version takes is the owner's to say, on its ticket.

### The owner's signature

Installed copies take an update only when the owner signed its Version file (ADR 0017; spec #574). The owner signs between step 2 and step 4, a Test Version before its publish too, with `ck-owner python3 -I tools/brain/signversion.py` ([tools/brain/signversion.py](tools/brain/signversion.py)), in a terminal window of their own: it asks for a password, so it refuses inside Claude Code. The password is never typed in a chat.

- **The keys, once:** `python3 -I tools/brain/signversion.py make main`, then `python3 -I tools/brain/signversion.py make spare`. Each makes one file, locked with its own password, and says where it is; the owner copies both files into their own cloud, never to GitHub. Either key signs. A session then runs `python3 -I tools/brain/signversion.py public` and puts the two public lines (not secret) in `KEYS` in `installer/rescue.py`, as two quoted lines, with a pull request.
- **Each Version:** `ck-owner python3 -I tools/brain/signversion.py 0.1.1` (`ck-owner python3 -I tools/brain/signversion.py 0.1.1 spare` with the spare key). A box asks the passphrase of their GitHub key, then the terminal asks the signing key's password. First it looks for anything old or private (the clean test) in the draft's title, notes and files and in the whole image, which Docker downloads: one to two minutes. The image is searched once (#1278): a clean search leaves a receipt in `~/.local/share/kaijuflow-searched/`, and the next one says that it takes it and only does the rest again. Another image, another search or word list, another private word or key, or a receipt that is missing or damaged, and the image is searched again. With a find, or when it could not look at all of it, it shows why, asks for no password and signs nothing. Then it holds the draft against the commit the owner tagged in `~/code/Codename-Kaiju`: the Version file must name that commit and its AltMount pin, `codename_kaiju.py` and `rescue.py` must be that commit's `installer/` files byte for byte, and `docker-compose.yml` the one the publishing workflow makes from that commit's; with any difference, or no such tag there (`git -C ~/code/Codename-Kaiju fetch origin --tags --force` first), it signs nothing either (#1254). The same search comes first on its own (`! ck-owner python3 -I tools/brain/signversion.py search 0.1.1`, in the session, so the lead reads what it says), and the lead asks the owner to sign only when it found nothing. Then it signs the draft's Version file and checks the signature as a computer will. A Test Version's signature goes on its draft at once. A Version's stays on `brain`, in `~/.local/share/kaijuflow-signed/`, until its test on the blank machine passed (step 4); the title, notes and files are searched again just before it goes on. A draft built again is signed again.
- **A lost file or password:** the cloud's copy goes back in its place, or the other key signs. Nothing else is lost. To change a key, a Version carries the new `KEYS` and is signed with a key the computers still accept; with both keys lost, each computer needs one install by hand.

### Before the repo moves or goes private

Installed copies look for Versions at one address, the list of Releases. Each signed Version file says in `place` where to look from then on, and the signed one with the highest number a computer has seen counts (#705). The computer goes over once the list there holds a signed Release of that number or a higher one; until then it keeps looking at the old place, and afterwards it never asks the old one again. So do this in order, while the repo is still public where it is:

1. **Have the new place first.** The new account or repo name must be the owner's before a Version names it: whoever has that address decides what computers see there (never what they install, which is signed). It must be a list in GitHub's form that anyone can read without logging in: `https://api.github.com/repos/<owner>/<repo>/releases`. A private repo's list and files cannot be read, so if the code goes private, the Releases go to a public repo of their own.
2. **Publish a Version that says so, at the old place.** In `step_draft` of [release/publishversion.py](release/publishversion.py), set `place` to the new address, with a pull request; then make, sign, test and publish the Version as always. Before signing, read `place` in the draft's `codename-kaiju-version.json`. Computers with a Version follow only a Version no longer marked a pre-release; every later one published at the old place must say the new address too.
3. **Put that Release at the new place.** When GitHub moves or renames the repo, the Releases go along. Into another repo, copy it: the same tag, notes and files, byte for byte, with `codename-kaiju-version.json.sig`, published and not a pre-release. Check it in a browser window that is not logged in: the address opens, and the Release's files download.
4. **Keep the images public.** Version files and compose files name them at `ghcr.io/offbeatorphan/codename-kaiju`, and going back to an older Version downloads them from there. The package's visibility is its own setting on GitHub: look at it after the change. A move to another account leaves the images at the old name, so that account and its package stay.
5. **Change the addresses in the code** for the Versions after it: `PAGES` and `FIRST_PLACE` in `installer/codename_kaiju.py`, `RELEASES_LIST` and the repair line in `src/setup/helperRepair.ts`, `REPO` in `release/versionfile.py`, `IMAGE` there too if the images move, and the links in README.md, INSTALLATION.md and SETUP.md. `step_draft` takes the workflow's own repo again if the Releases are made there.
6. **Leave the old place open as long as possible**, and never give its name away. A computer looks every 6 hours, but only while it is on, and nothing tells us which computers went over. One that was off all that time needs one install by hand from the new place, which keeps its settings. So does 0.1.0, which has no Updater.

A wrong address in a published Version is put right by a higher Version at the old place, as long as that is still open.

## Working on it

- [CLAUDE.md](CLAUDE.md) points at everything an agent needs; [docs/agents/resume.md](docs/agents/resume.md) is how a session resumes.
- What can start now: `python3 -I tools/brain/frontier.py` (the current Milestone's tickets, then every other open one, with no open blocker).
- Decisions: [docs/adr](docs/adr/).
