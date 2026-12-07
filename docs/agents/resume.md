# Resuming a session

A lead session started in `~/code/KaijuFlow` has been handed one short page (the hook `tools/brain/session_page.py`): the Milestone, the open leads, what waits on the owner, the checkout. This is what is left to do after it. Without the page, read the handoff note's index, `~/kaijuflow-notes/NEXT_SESSION.md`.

1. **Behind main:** on `main` with no uncommitted change, `git pull --ff-only`. On any other branch, or with changes, leave it and say so. Offline or diverged: say so and carry on.
2. **With a task:** `git -C ~/kaijuflow-notes pull --ff-only` (when it fails, say so and carry on), then read the handoff note: the index and only its own lead file, `~/kaijuflow-notes/leads/<ticket>.md` (with none there, its ticket). Then start, the first step `kf-now "<doing>" --ticket <n>`, which claims the ticket too (assigned to you when nobody holds it). Read more only when the task needs it.
3. **Without a task:** report and stop. A few lines: where work stands, what waits on the owner, and last, in a code block to copy, what to type next: the open leads' "Next command" as written, or a ticket in plain words, such as `work on #812`. A lead paused with its Milestone is not offered: only the owner goes back, with `/milestone`, which no session types or hands to `kf-next`.
4. **The owner asks what is next:** only then `python3 -I tools/brain/frontier.py`, the tickets that can start now (`ready-for-agent`: an agent can build it; `ready-for-human`: needs the owner). Pass on its warnings; when it fails, say so and show `gh issue list`.
5. **Before a check or a Drill-down:** `python3 -I tools/brain/unreported.py`, the checks dated after the handoff note's last commit. Read the first line of `report.md` of each one the note does not name, and tell the owner its verdict.

The first report of any session reminds the owner of what the page says waits on them. Older KaijuFlow memory notes are listed in `~/.claude/projects/-home-brain-code/memory/MEMORY.md`: open one only when the task touches it.

## Say what you are doing

The session leading the work says, at every step, what it is doing, with `kf-now` (rules.md, "The lead session says what it is doing"); the status board shows it as the current objective (in Also going on when the ticket is off the Road), and in its magenta strip when it waits on the owner or the owner paused something. Run it:

- when starting a step: `kf-now "Building #505 with four builders" --ticket 505 --next "merge each into status-board-501" --waits-on agent --story "The split (#504) merged this morning." --how "Nothing to type: watch Agent activity."`;
- when the next step waits on the owner: `--waits-on owner`, and `--how` the exact words or command to type, commands in backticks (`` --how "Say `go` in this session." ``, `` --how "Type in a new session: `work on #812`" ``);
- when the owner pauses something: `kf-now pause "the review of #505"` (the board says "paused by you: say go to carry on"); when they say go, the next `kf-now "<doing>"` ends the pause;
- in an `implement-spec` build, the lead (the orchestrator) runs it at each of its steps: starting builders, each merge, each review round, each question to the owner; builders and other agents never run it, so the board's objective stays the lead's;
- at a handoff, `kf-now clear` before `kf-next`; the new session's first `kf-now` takes over.

Each `kf-now "<doing>"` says the whole state (what it leaves out is empty). `--story` is one plain sentence of how the work got here; `--waits-on` is `owner`, `agent` or a ticket number.

## When the Milestone is switched

The owner said yes to a plan in `/milestone`, and its session told you, with your word from that plan. **First, whatever your word is, get what you and your agents have now onto GitHub** ("Save half-done work", below): the new Milestone's first piece starts only after that. Then:

- **carries on:** carry on; a side quest holds itself against the new Road at once (`tools/brain/skills/side-quest/SKILL.md`, "Clash check").
- **finishes its ticket, then stops:** steps 1 to 4.
- **waits:** stop your agents and test runs, do steps 2 to 4, and link your ticket behind the step it clashes with (`gh issue edit <n> --add-blocked-by <step>`). A side quest does its skill's "Save" instead (with a PR open, first `git switch -c side-<n>-wip`).
- **stops**, or "stop it now": stop at once (the end of step 1), then steps 2 to 4.
- **No word given:** your ticket is under the Milestone before, at any depth (`gh issue view <n> --json parent`): finish it, then stop. If not, carry on.

1. **Finish the ticket you are on**, to its merge; in a build, the tickets your builders have started, merged into the integration branch. Start no other ticket of that Milestone, and hand none to `kf-next`. **Told "stop it now":** finish nothing; stop your agents and test runs at once (a running check as the runbook says, "Stopping a check on purpose").
2. **Save everything:** finished work committed and pushed on its branch, the rest as below, and your lead file. Your index line keeps its `Paused with ...` words.
3. **Give up the claims.** On each ticket still open that you or your agents hold, the spec too, first say where its work is: `gh issue comment <n> --body "Saved: branch <branch> at <sha>, half-done work on <wip branch>; <what is left>"`. Then `gh issue edit <n> --remove-assignee @me`.
4. `kf-now clear`, and tell the owner in one line what is saved.

**Save half-done work** always on a new `wip-...` branch: never on `main`, nor on a branch with an open PR, which could merge it. In its worktree, once you have looked through the new files for secrets (the repo is public), this pushes everything there, commits not pushed yet too, and leaves the branch and the files as they are:

```sh
( export GIT_INDEX_FILE=$(mktemp -u); git read-tree HEAD && git add -A && t=$(git write-tree) && c=$(git commit-tree "$t" -p HEAD -m "wip: <what>") && git push origin "$c:refs/heads/wip-$(basename "$PWD")-$(date +%m%d-%H%M)"; s=$?; rm -f "$GIT_INDEX_FILE"; exit $s )
```

A stray file in the main checkout (`~/code/KaijuFlow`) is named to the owner, not saved this way.

## Fresh session

When a session hands off to a fresh one: rules.md, [Fresh sessions at stopping points](../../tools/brain/docs/rules.md#fresh-sessions-at-stopping-points). The written records (handoff note, ticket comments, check folders) carry everything the next step needs.

**Stopping points:**
- a real-use check is reported and backed up, and its fails are tickets;
- a PR merges and its ticket closes, outside a parallel build;
- a `/retro`'s fixes are merged;
- in an `implement-spec` build whose plan says so (the spec's "Building it", for example #279's): after a wave of tickets has merged into the integration branch and the handoff note is pushed, and after a review round's fix-up is pushed. The task is the plan's resume command (`kf-next --raw "/mattpocock-skills:implement-spec #<spec> (resume from the handoff note)"`); the builder panes carry on across the handoff, and the new session re-arms `panewatch.py` and finds them by the names in the note.

**Never at:** the middle of a check or a drill-down; the middle of a merge; a question to the owner or a `kf-alert` still open; a parallel build (`implement-spec`) whose plan does not say so, since its watcher and merges live in that session; between grilling, `/to-spec` and `/to-tickets`; a `/milestone` plan before its first piece starts (it carries on in its own conversation).

**The nudge:** the hook `tools/brain/ctx_nudge.py` tells the lead its context size: it blocks a stop once past 120k tokens and once per 40k more, and past 120k it adds a line to each message of the owner's. It is a reason to look for the next stopping point, never to override "Never at": mid-check, carry on; with a question open (`kf-ask`), it waits for `kf-ask clear`.

**The step:** update your lead's file `~/kaijuflow-notes/leads/<ticket>.md` and your line in the index's "Next command" (never another lead's: only `/milestone` marks those); pull, commit and push `~/kaijuflow-notes` straight to its `main`; then `~/.local/bin/kf-next "<task>"`, the task of your "Next command" line (`phase 2 of #183`; a line that is a `/` command goes as it is, with `--raw`). Only a task a plan already gives the go for: when the next step needs the owner, stop and `kf-alert` them instead. `kf-next` refuses uncommitted changes or a note not pushed, opens the new session beside this one, checks its turn started and closes this pane 20 s later; when it refuses or fails, say why in one line and stop.
