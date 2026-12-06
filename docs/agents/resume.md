# Resuming a session

Run from the repo root, in order. The `/kf` skill brings you here; a session started in the repo follows the same steps.

1. `git status --short --branch`, then `git fetch origin`; also `git -C ~/kaijuflow-notes pull --ff-only`, where the handoff note lives.
2. Pull only when it is safe: on `main` with a clean tree, `git pull --ff-only`. On any other branch, or with uncommitted changes, leave the branch as it is and note how far `origin/main` is ahead. When the fetch or pull fails (offline, diverged), say so and carry on.
3. Read the handoff note (after the pull, so it is the latest): its index `~/kaijuflow-notes/NEXT_SESSION.md`, then only your own lead's file in `~/kaijuflow-notes/leads/` (the index's "Next command" names one per open lead, `leads/<ticket>.md`; the ticket in your `/kf` task picks it; with no task, the index alone). Then `python3 -I tools/brain/unreported.py`: the checks dated after the note's last commit (the index or any lead file). For each one it lists that the note does not name, read its `report.md` first line.
4. `git log -3 --oneline`.
5. `python3 -I tools/brain/frontier.py`: the tickets that can start now, with their labels. When it fails, say so and show `gh issue list` instead. Pass on any warning it prints.

## Report

A few lines, status first:

- The branch, uncommitted changes, and what the pull brought in.
- Where work left off, from the handoff note (the index and your lead's file), plus any check `unreported.py` listed that the note does not name, with its verdict.
- The next step: the frontier's tickets in its order, telling `ready-for-agent` (an agent can build it) from `ready-for-human` (needs the owner), plus any frontier warning.

- **What to type next**, last, in a code block the owner can copy: your lead's line in the index's "Next command" section, as written (with no task, every line). It is there when the next step is a command only the owner can start (a skill hidden from agents, such as `/mattpocock-skills:implement-spec`, or a `! ` command). When the section is empty or missing, say what to type for the first frontier ticket, or leave the line out if nothing waits on the owner.

Then start on the task the user gave, its first step `kf-now "<doing>" --ticket <n>`, which claims the ticket too (assigned to you when nobody holds it); without a task, stop after the report.

## Say what you are doing

The session leading the work says, at every step, what it is doing, with `kf-now` (rules.md, "The lead session says what it is doing"); the status board shows it as the current objective (in Also going on when the ticket is off the Road), and in its magenta strip when it waits on the owner or the owner paused something. Run it:

- when starting a step: `kf-now "Building #505 with four builders" --ticket 505 --next "merge each into status-board-501" --waits-on agent --story "The split (#504) merged this morning." --how "Nothing to type: watch Agent activity."`;
- when the next step waits on the owner: `--waits-on owner`, and `--how` the exact words or command to type, commands in backticks (`` --how "Say `go` in this session." ``, `` --how "Type in a new session: `/kf #493`" ``);
- when the owner pauses something: `kf-now pause "the review of #505"` (the board says "paused by you: say go to carry on"); when they say go, the next `kf-now "<doing>"` ends the pause;
- in an `implement-spec` build, the lead (the orchestrator) runs it at each of its steps: starting builders, each merge, each review round, each question to the owner; builders and other agents never run it, so the board's objective stays the lead's;
- at a handoff, `kf-now clear` before `kf-next`; the new session's first `kf-now` takes over.

Each `kf-now "<doing>"` says the whole state (what it leaves out is empty). `--story` is one plain sentence of how the work got here; `--waits-on` is `owner`, `agent` or a ticket number.

## Fresh session

At a **stopping point** this session hands the work to a fresh one, so the owner never types `/clear`, `/kf` or Enter (owner, 2026-11-23: "i want it to give me logical places it clears and starts a new session automatically"; "i dont want to have to type or hit enter"). The written records (handoff note, ticket comments, check folders) carry everything the next step needs, and a fresh session reloads in about 30–40k tokens, where a long one re-sends its whole history every turn.

**Stopping points:**
- a real-use check is reported and backed up, and its fails are tickets;
- a PR merges and its ticket closes, outside a parallel build;
- a `/retro`'s fixes are merged;
- in an `implement-spec` build whose plan says so (the spec's "Building it", for example #279's): after a wave of tickets has merged into the integration branch and the handoff note is pushed, and after a review round's fix-up is pushed. The task is the plan's resume command (`kf-next --raw "/mattpocock-skills:implement-spec #<spec> (resume from the handoff note)"`); the builder panes carry on across the handoff, and the new session re-arms `panewatch.py` and finds them by the names in the note.

**Never at:** the middle of a check or a drill-down; the middle of a merge; a question to the owner or a `kf-alert` still open; a parallel build (`implement-spec`) whose plan does not say so, since its watcher and merges live in that session; between grilling, `/to-spec` and `/to-tickets`.

**The nudge:** in the main checkout a hook (`tools/brain/ctx_nudge.py`) tells the lead how big its context is: it blocks a stop once when the context passes 120k tokens, then once per 40k more, also while watchers run; and past 120k each message of the owner's comes with a one-line note, so the reminder is there again once they have answered. Agents started with `kf-agent` get neither. It is a reason to look for the next stopping point above, never a reason to override "Never at": while a question is open (`kf-ask`) the block waits until `kf-ask clear`, and when it comes mid-check, carry on and hand off at the next stopping point. Automatic compaction is off, so nothing else keeps a session small.

**The step:** update your lead's file `~/kaijuflow-notes/leads/<ticket>.md` and your line in the index's "Next command" (never another lead's), pull, commit and push `~/kaijuflow-notes` (straight to its `main`: no branch, PR or CI), then run `~/.local/bin/kf-next "<task>"`, where `<task>` is the words after `/kf` in your "Next command" line (for example `phase 2 of #183`). The task starts on its own only when a plan already gives the go for it. When the next step needs the owner instead, do not hand off: stop and `kf-alert` them. `kf-next` refuses uncommitted changes in the repo or a note (the index or a lead file) not pushed to kaijuflow-notes' `origin/main`; it opens the new session in a pane beside this one, checks its turn started, and closes this pane 20 s later. On a refusal or a failed start, this pane stays: say why in one line and stop.
