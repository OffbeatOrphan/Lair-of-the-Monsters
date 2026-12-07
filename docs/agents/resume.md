# Resuming a session

A lead session started in `~/code/KaijuFlow` has been handed one short page (the hook `tools/brain/session_page.py`): the Milestone, the open leads, what waits on the owner, the checkout. This is what is left to do after it. Without the page, read the handoff note's index, `~/kaijuflow-notes/NEXT_SESSION.md`.

1. **Behind main:** on `main` with no uncommitted change, `git pull --ff-only`. On any other branch, or with changes, leave it and say so. Offline or diverged: say so and carry on.
2. **With a task:** `git -C ~/kaijuflow-notes pull --ff-only` (when it fails, say so and carry on), then read only your own lead file, `~/kaijuflow-notes/leads/<ticket>.md` (with none there, its ticket). "Resume from the handoff note" means the same: the page already gave you the index, so open `NEXT_SESSION.md` only for a part the task needs (Board, the machine, gotchas) or when the page says a line was left out. Then start, the first step `kf-now "<doing>" --ticket <n>`, which claims the ticket too (assigned to you when nobody holds it). Read more only when the task needs it: `rules.md` is looked up (search for the rule your step touches), never read through.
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

## Read summaries, send helpers

A lead re-sends all it has read at every step, so a helper does the reading (the owner, 2026-12-06, #664).

- **A helper's report** opens with a summary of at most 15 lines. `kf-wait-agent` prints that summary, its "For the owner" whole, the last line and the path; **tell the owner what is for them in the same turn**, in full: the helper's pane then closes by itself (`kf-close-panes`), and nobody reads it there; a report without one is cut, and the output says so. Read it there once, and open the file (or `--full`) only for a part you must act on yourself. An agent that repairs or builds on from a report gets its path, not a copy.
- **Past 60k tokens** the hook `tools/brain/ctx_nudge.py` tells you once, mid-turn: stop reading files, logs and long tickets, and send a helper (`kf-agent <name> --job read`).
- **Before a grilling**, one helper gathers the facts on one page: `docs/agents/facts-brief.md`.

## When the Milestone is switched

The owner said yes to a plan in `/milestone`, and its session told you, with your word from that plan. **First, whatever your word is, get what you and your agents have now onto GitHub** ("Save half-done work", below): the new Milestone's first piece starts only after that. Then:

- **carries on:** carry on; a side quest holds itself against the new Road at once (`tools/brain/skills/side-quest/SKILL.md`, "Clash check").
- **finishes its ticket, then stops:** steps 1 to 4.
- **waits:** stop your agents and test runs, do steps 2 to 4, and link your ticket behind the step it clashes with (`gh issue edit <n> --add-blocked-by <step>`). A side quest does its skill's "Save" instead (with a PR open, first `git switch -c side-<n>-wip`).
- **stops**, or "stop it now": stop at once (the end of step 1), then steps 2 to 4.
- **No word given:** your ticket is under the Milestone before, at any depth (`gh issue view <n> --json parent`): finish it, then stop. If not, carry on.

1. **Finish the ticket you are on**, to its merge; in a build, the tickets your builders have started, merged into the integration branch. Start no other ticket of that Milestone, and hand none to `kf-next`. **Told "stop it now":** finish nothing; stop your agents and test runs at once (a running check as the runbook says, "Stopping a check on purpose").
2. **Save everything:** finished work committed and pushed on its branch, the rest as below, and your lead file (`kf-save-notes`, below). Your index line keeps its `Paused with ...` words.
3. **Give up the claims.** On each ticket still open that you or your agents hold, the spec too, first say where its work is: `gh issue comment <n> --body "Saved: branch <branch> at <sha>, half-done work on <wip branch>; <what is left>"`. Then `gh issue edit <n> --remove-assignee @me`.
4. `kf-now clear`, and tell the owner in one line what is saved.

**Save half-done work** always on a new `wip-...` branch: never on `main`, nor on a branch with an open PR, which could merge it. In its worktree, once you have looked through the new files for secrets (the repo is public), this pushes everything there, commits not pushed yet too, and leaves the branch and the files as they are:

```sh
( export GIT_INDEX_FILE=$(mktemp -u); git read-tree HEAD && git add -A && t=$(git write-tree) && c=$(git commit-tree "$t" -p HEAD -m "wip: <what>") && git push origin "$c:refs/heads/wip-$(basename "$PWD")-$(date +%m%d-%H%M)"; s=$?; rm -f "$GIT_INDEX_FILE"; exit $s )
```

A stray file in the main checkout (`~/code/KaijuFlow`) is named to the owner, not saved this way.

## A web page

A lead started by `kf-next` has no tools for publishing web pages (about 8k tokens in every step). To publish, read or change one, start a helper: `kf-agent <name> --job other "Publish <file> over <url> ..."`; its report gives the link.

## Compacting a lead

`kf-compact <ticket>` makes a long lead session small again and loses nothing that matters; the owner types nothing. A lead runs it, never a helper:

1. Bring `~/kaijuflow-notes/leads/<ticket>.md` up to date, with something under each of these headings: **Owner's decisions** (in their words), **Done**, **Next**, **Open questions** ("none" when there are none). Nothing new since the owner's last message? Look it through and `touch` it. Save it with `kf-save-notes`.
2. Run `kf-compact <ticket>`, then end your turn. It says in one line why it refuses; put that right, or carry on without the compact.
3. The session compacts, is handed its lead file back with the path of the full copy (`~/.local/share/kf-run/compacts/`: on this laptop only, never in a repo), and gets "kf-compact: compacted, carry on". On "kf-compact: no compact: ..." nothing was lost: tell the owner in one line and carry on.

**When:** the hook `tools/brain/ctx_nudge.py` looks at each end of a turn, and speaks only at a safe moment (no live check or merge, no question open, nothing typed in the input line). It never overrides "Never at" below. The sizes and times: rules.md, [Fresh sessions at stopping points](../../tools/brain/docs/rules.md#fresh-sessions-at-stopping-points).

- **At a good pause** (a step done, nothing half finished): the same job goes on after a compact; a finished job hands off ("Fresh session"). It asks once, and puts a line beside each message of the owner's.
- **Bigger still:** the same at the first safe moment, good pause or not; it asks at every one until you are smaller.
- **A question to the owner open** (`kf-ask`, or `kf-now --waits-on owner`) holds it back, until you get "kf-compact: 50 minutes without an answer", whether you wait or work on. Write the question word for word under **Open questions**, with what the owner needs to answer it, save, run `kf-compact <ticket> --ask-again` and end your turn. After the compact put the same question again and start nothing that waits on it; leave `kf-ask` as it is. Never use `--ask-again` otherwise.

## Fresh session

When a session hands off to a fresh one: rules.md, [Fresh sessions at stopping points](../../tools/brain/docs/rules.md#fresh-sessions-at-stopping-points). The written records (handoff note, ticket comments, check folders) carry everything the next step needs.

**Stopping points:**
- a real-use check is reported and backed up, and its fails are tickets;
- a PR merges and its ticket closes, outside a parallel build;
- a `/retro`'s fixes are merged;
- in an `implement-spec` build whose plan says so (the spec's "Building it", for example #279's): after a wave of tickets has merged into the integration branch and the handoff note is pushed, and after a review round's fix-up is pushed. The task is the plan's resume command (`kf-next --raw "/mattpocock-skills:implement-spec #<spec> (resume from the handoff note)"`); the builder panes carry on across the handoff, and the new session re-arms `panewatch.py` and finds them by the names in the note.

**Never at:** the middle of a check or a drill-down; the middle of a merge; a question to the owner or a `kf-alert` still open; a parallel build (`implement-spec`) whose plan does not say so, since its watcher and merges live in that session; between grilling, `/to-spec` and `/to-tickets`; a `/milestone` plan before its first piece starts (it carries on in its own conversation).

**The step:** update your lead's file `~/kaijuflow-notes/leads/<ticket>.md` and your line in the index's "Next command" (never another lead's: only `/milestone` marks those); save them with `kf-save-notes "<what changed>" NEXT_SESSION.md leads/<ticket>.md`, plus any other notes file of yours (it commits and pushes only the files named, a removed one too; never `git add -A`, a pull with autostash or a commit by hand there, since other sessions write in the same folder); then `~/.local/bin/kf-next "<task>"`, the task of your "Next command" line (`phase 2 of #183`; a line that is a `/` command goes as it is, with `--raw`). Only a task a plan already gives the go for: when the next step needs the owner, stop and `kf-alert` them instead. `kf-next` refuses uncommitted changes, or an index or own lead file not pushed or over 4,000 characters (it names what to trim: `/kf-prune-note`; another lead's file never stops it, and is never yours to save), opens the new session beside this one, checks its turn started and closes this pane 20 s later, once your turn has ended (it stays open when the owner types or says anything in it). It also refuses during a live check or a merge, with a question open and while something is typed here: run it again once that is over. Too long: trim, save with `kf-save-notes` and run it again. When it refuses or fails for anything else, say why in one line and stop.
