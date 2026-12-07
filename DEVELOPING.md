# Developing KaijuFlow

How KaijuFlow is built, tested and checked, the settings only development uses (the dev switch and the owner's tuning numbers), and how a Version is made. Using KaijuFlow is the [README](README.md)'s part.

## Building it

Use an isolated development environment with the Node.js version the [Dockerfile](Dockerfile) builds on, from the preserved lockfiles.

```sh
npm ci
npm run build
cd ui
npm ci
npm run build
```

## Testing it

```sh
npm run check              # what CI runs: build, the upstream guard, unit tests, typecheck of the tests, the brain tools
npm run test:unit
npm run test:integration   # commit first: it rebuilds dist/ from committed code
npm run test:a4
npm run check:brain        # the speed-check tools: compile, lint, tests
```

Use fabricated credentials and synthetic fixtures for testing. The things the scripts don't tell you are in [docs/agents/testing.md](docs/agents/testing.md).

## The speed and real-use checks

- What a run is and how it is judged, and the words it uses: [tools/brain/docs/rules.md](tools/brain/docs/rules.md) and [GLOSSARY.md](GLOSSARY.md), "Measuring"; spec #183 replaced most of [ADR 0007](docs/adr/0007-speed-tests-play-as-at-home.md) (its amendment of 2026-11-20).
- How a run is made: [tools/brain/RUNBOOK.md](tools/brain/RUNBOOK.md); the tools: [tools/brain/README.md](tools/brain/README.md).
- The plan: spec [#58](https://github.com/ReyesPascal/KaijuFlow/issues/58); the speed-test build: spec [#159](https://github.com/ReyesPascal/KaijuFlow/issues/159); KaijuFlow with AltMount, fast and lean: spec [#183](https://github.com/ReyesPascal/KaijuFlow/issues/183) (the map since 2026-11-20).
- The latest results: the [Speed Check page](https://claude.ai/artifact/VUydiLAYH9gbJ63FtXk3qD).

## The dev switch

One setting, `devDiagnostics` in `config/config.json`, turns on what only development needs (GLOSSARY: Dev switch):

- Diagnosis's recording and the extra log lines and fields: with it on, every step line ends with `dev: true`, so evidence made without it is never read as complete (#280);
- the owner's tuning numbers below (#556).

It is off by default, so it is off in a Version. It is on in the test copies: [tools/brain/expected-settings.json](tools/brain/expected-settings.json) holds it, and a check's preflight stops when a copy does not have it. It has no switch in the settings app; set it in `config.json`:

```json
{ "devDiagnostics": true }
```

## The owner's tuning numbers

The owner's tuning numbers are env-only values that change how KaijuFlow plays (#332). They live in one list, [src/config/tuning.ts](src/config/tuning.ts), and work only with the dev switch on: with it off each gives its default, and one startup line names those that were set and ignored (`Tuning numbers set but ignored, since the dev switch is off: …`). With it on the startup line names those in use. They are left out of `.env.example`, since a user who set one would change how KaijuFlow plays.

| Env | What it sets | Default |
|---|---|---|
| `PLAY_MOVIES_TIMEOUT` | How long the Play entry waits for the Backend to prepare a film's Source, in seconds (0 to 90; 0 waits without a limit) | 30 |
| `PLAY_TV_TIMEOUT` | The same for an episode | 15 |
| `PLAY_SEASON_PACK_TIMEOUT` | The same for an episode in a season pack | 30 |
| `PLAY_CANDIDATE_COUNT` | The Sources the Play-time check checks at once, from the top of the list down (1 to 10) | 3 |
| `PLAY_WHEN_TO_RESOLVE` | When the Play entry begins: `on-results` (the Head start: as soon as a player asks for the list) or `on-tile-selection` (on a press of the Play entry). It overrides the Playback page's Head start setting; with the dev switch off that setting applies | the saved setting, else `on-results` |
| `ALTMOUNT_PREPARE_TIMEOUT` | The AltMount prepare cap: how long AltMount may take to prepare a Source, in seconds (at least 1) | 300 |
| `PLAY_FIRST_SOURCE_SWITCH_MS` | The switch to the next Source: a clicked list entry still loading after this long gets the next Source prepared beside it, and whichever is ready first plays (#192), in milliseconds (0 turns it off) | 25000 |
| `PLAY_STREAM_MAX_RECONNECTS` | The reconnect limit of a play: how often KaijuFlow reconnects to the Backend when a stream drops before it gives up (`STREAM_MAX_RECONNECTS` is its older name) | 30 |
| `PLAY_MAX_SELF_REDIRECTS` | The self-redirect limit of a play: how often KaijuFlow answers a waiting player with a redirect to itself before it stops redirecting | 500 |

The settings env can set for a user are not tuning numbers and work with the dev switch off: the indexers' search timeout (`SEARCH_TIMEOUT`), the proxy (`PROXY_MODE`, `PROXY_URL`), the health-check provider (`HEALTH_CHECK_NNTP_*`), AltMount's address (`ALTMOUNT_URL`, `ALTMOUNT_API_KEY`, `ALTMOUNT_CATEGORY`) and the User-Agent override (`KAIJUFLOW_USER_AGENT`). They are in [.env.example](.env.example).

## How a Version is made

A Version (GLOSSARY) is made in five steps, and only the owner takes the first and the last (ADR 0018; [rules.md](tools/brain/docs/rules.md), "Only the owner publishes a Version"). The lead gives the owner the tag line only when the Version's ticket holds the owner's bar for it: no bar, no Version.

1. **The owner tags it.** The lead gives the owner this line, with the Version's number, to type in their own terminal (or after `! ` in a Claude Code session; an agent's own Bash is refused):

   ```sh
   git fetch origin && s=$(gh release view v0.1.0 --json isDraft --jq .isDraft 2>&1); case "$s" in true|*"release not found"*) git tag -f v0.1.0 origin/main && git push -f origin refs/tags/v0.1.0 ;; *) echo "Not tagged: v0.1.0 is published, or GitHub could not say ($s)" ;; esac
   ```

   It tags `main`'s tip, but only when GitHub has no Release of the number or only its draft: a published Version's tag is never moved (its Release's source archives would change). A Version is tagged `vX.Y.Z`, a Test Version `vX.Y.Z-test.N` (`v0.1.0-test.1`, `v0.1.0-test.2`, …). `X.Y.Z` must be KaijuFlow's own number, in `package.json`: raising it for the next Version is a normal pull request, before the tag.
2. **GitHub builds a draft.** The tag starts the publishing workflow, "Publish a Version" ([.github/workflows/publish-version.yml](.github/workflows/publish-version.yml)), which runs only for the repo's owner. It refuses a tag of another form or number, a number already published, and a commit whose `installer/rescue.py` lacks the owner's two public keys ("The owner's signature", below). It builds the image once from the tagged commit, for `linux/amd64` only (the Beta's), with the tag's number in it, pushes it to `ghcr.io/reyespascal/kaijuflow` as `<number>-candidate`, and makes a hidden draft Release, marked as a pre-release for a Test Version, holding:
   - `kaijuflow-version.json`, the Version file: the number, the commit and the fingerprints of KaijuFlow's and AltMount's images and of the three files below, and the address of the Releases list, where installed KaijuFlows look for Versions from then on;
   - `docker-compose.yml`, the Version's compose file: this repo's development one made project `kaijuflow` (the everyday KaijuFlow), with both images by fingerprint and no build line;
   - `kaijuflow.py`, the Installer's program (`installer/kaijuflow.py` of the tagged commit; spec #565, ADR 0016);
   - `rescue.py`, the rescue program (`installer/rescue.py` of the tagged commit; ADR 0017);
   - draft notes: the pull requests merged since the last published Version, marked as a draft, and an Install section with the Installer's two lines for this tag, the install line and the removal line. Each downloads this Version's `kaijuflow.py` from its own Release and runs it with `sudo`; the lead keeps both as they are when rewriting the notes.

   Everything but checkout, build and push is [tools/brain/publishversion.py](tools/brain/publishversion.py), tested with a fake GitHub in `npm run check:brain`.
3. **The check its bar names runs on that image.** The lead runs the check the Version's bar names with `--version <number>` (`tools/brain/RUNBOOK.md`): it reads the Version file from the draft, downloads the image by its fingerprint and checks it, and refuses when the test copy's AltMount is not the Version's.
4. **The blank machine tests its update.** No Version is published before this passed (the owner, #707; ADR 0017). The owner signs the draft (`kf-sign 0.1.2`, "The owner's signature", below), then the lead runs, from a checkout whose `installer/rescue.py` holds the owner's keys:

   ```sh
   python3 -I tools/brain/versiontest.py 0.1.2
   ```

   It gives the blank test machine (`~/kf-test-machine`) the draft's exact files and the signature, as if they were published, and tries there the update from each older Version that has the Updater (with none, from the newest Test Version), then a forced failure, which must go back by itself with the settings kept. Each starts on a blank machine. When all passed, the tool puts the signature on the draft, and nothing else does: installed KaijuFlows take no Version without it. What passed counts for that exact draft only: one built again is signed and tested again. Published too early, even as a pre-release, a Version can no longer get its signature this way, so no installed KaijuFlow is offered it. When something did not pass, the tool names the step and its log. The machine needs 6 GB of free memory and does not start while a check plays.
5. **The lead rewrites the notes and the owner publishes.** The lead rewrites the draft's notes in plain words (`gh release edit v0.1.0 --notes-file notes.md`: editing a draft's notes is allowed). KaijuFlow's What changed shows these notes to people who already have KaijuFlow, so it leaves out the sections headed exactly "What you need" and "Install" (at any heading level, up to the next heading of the same or a higher level) and the fold whose summary starts with "Every pull request" (`ui/src/app/version/Notes.tsx`): keep those headings, and put nothing in them that an update needs said. The owner reads them and publishes the draft with "Publish release" on GitHub's Releases page. That runs the workflow again: it adds the number as a tag to the same image (`ghcr.io/reyespascal/kaijuflow:0.1.0`) and builds nothing. There is no `latest` tag: installs name fingerprints.

A number is spent only once it is published. When a candidate fails and is fixed, the owner types the same line again once the fix is on `main`: the tag moves to the fixed commit, and the workflow replaces the draft and its image. A published number is never built again.

**0.1.0 went out in another order** (#587; the owner's choice for that Version, "yes to everything"): the owner published the draft as a pre-release before its check and made the image package public (once); the lead installed it on `brain` from the Release page's line, set it up through its pages and played titles on it; the full check ran on the same image with the installed copy stopped meanwhile (`--stop-everyday-kaijuflow`, on the owner's word); the owner ruled on its one fail, then made it the full release, which built nothing. So a pre-release is not always a Test Version: the number tells them apart. Published as a pre-release, a number is spent too. Which order the next Version takes is the owner's to say, on its ticket.

### The owner's signature

Installed KaijuFlows take an update only when the owner signed its Version file (ADR 0017; spec #574). The owner signs between step 2 and step 4, a Test Version before its publish too, with `kf-sign` ([tools/brain/signversion.py](tools/brain/signversion.py)), in a terminal window of their own: it asks for a password, so it refuses inside Claude Code. The password is never typed in a chat.

- **The keys, once:** `kf-sign make main`, then `kf-sign make spare`. Each makes one file, locked with its own password, and says where it is; the owner copies both files into their own cloud, never to GitHub. Either key signs. A session then runs `kf-sign public` and puts the two public lines (not secret) in `KEYS` in `installer/rescue.py`, as two quoted lines, with a pull request.
- **Each Version:** `kf-sign 0.1.1` (`kf-sign 0.1.1 spare` with the spare key). It reads the draft's Version file, signs it and checks the signature as a laptop will. A Test Version's signature goes on its draft at once. A Version's stays on `brain`, in `~/.local/share/kaijuflow-signed/`, until its test on the blank machine passed (step 4). A draft built again is signed again.
- **A lost file or password:** the cloud's copy goes back in its place, or the other key signs. Nothing else is lost. To change a key, a Version carries the new `KEYS` and is signed with a key the laptops still accept; with both keys lost, each laptop needs one install by hand.

## Working on it

- [CLAUDE.md](CLAUDE.md) points at everything an agent needs; [docs/agents/resume.md](docs/agents/resume.md) is how a session resumes.
- What can start now: `python3 -I tools/brain/frontier.py` (the current Milestone's tickets, then #183's, with no open blocker).
- Decisions: [docs/adr](docs/adr/).
