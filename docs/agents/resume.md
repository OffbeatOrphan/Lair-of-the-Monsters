# Resuming a session

A lead session started in `~/code/Lair-of-the-Monsters` (or `~/code/KaijuFlow`) has been handed one short page when `tools/brain/session_page.py` runs: the Milestone, the open leads, what waits on the owner, the checkout. Without it, read the handoff note's index, `~/kaijuflow-notes/NEXT_SESSION.md`.

1. **Behind main:** on `main` with no uncommitted change, `git pull --ff-only`. On any other branch, or with changes, leave it and say so. Offline or diverged: say so and carry on.
2. **With a task:** `git -C ~/kaijuflow-notes pull --ff-only` (when it fails, say so and carry on), then read only your own lead file, `~/kaijuflow-notes/leads/<ticket>.md` (with none there, its ticket). "Resume from the handoff note" means the same: the page already gave you the index, so open `NEXT_SESSION.md` only for a part the task needs (Board, the machine, gotchas) or when the page says a line was left out. Claim the ticket (`gh issue edit <n> --add-assignee @me`) when nobody holds it. Read more only when the task needs it: `rules.md` is looked up (search for the rule your step touches), never read through.
3. **Without a task:** report and stop. A few lines: where work stands, what waits on the owner, and last, in a code block to copy, what to type next: the open leads' "Next command" as written, or a ticket in plain words, such as `work on #812`. A lead paused with its Milestone is not offered: only the owner goes back, with `/milestone`.
4. **The owner asks what is next:** only then `python3 -I tools/brain/frontier.py`, the tickets that can start now (`ready-for-agent`: an agent can build it; `ready-for-human`: needs the owner). Pass on its warnings; when it fails, say so and show `gh issue list`.
5. **Before a check or a Drill-down:** `python3 -I tools/brain/unreported.py`, the checks dated after the handoff note's last commit. Read the first line of `report.md` of each one the note does not name, and tell the owner its verdict.

The first report of any session reminds the owner of what the page says waits on them. Older KaijuFlow memory notes are listed in `~/.claude/projects/-home-brain-code/memory/MEMORY.md`: open one only when the task touches it.

## Say what you are doing

The session leading the work says, at every step, what it is doing, what comes next and who that waits on, and when the owner pauses something (rules.md, "The lead session says what it is doing").

## Read summaries, send helpers

A lead re-sends all it has read at every step, so a helper does the reading (the owner, 2026-12-06, #664).

- **A helper's report** opens with a summary of at most 15 lines. **Tell the owner what is under "For the owner" in the same turn**, in full, then unsubscribe (`unsubscribe_agent`) and archive (`archive_agent`) the finished Paseo subagent (or close its pane) so delayed notifications cannot wake an idle lead later. Read the summary once, and open the full report only for a part you must act on yourself. An agent that repairs or builds on from a report gets its path, not a copy.
- **Past 60k tokens** the hook `tools/brain/ctx_nudge.py` tells you once, mid-turn: stop reading files, logs and long tickets, and send a read-only helper.
- **Before a grilling**, one helper gathers the facts on one page: `docs/agents/facts-brief.md`.

## Notes and cleanup tickets

- **Lair-Notes holds about 40,000 files:** edit files by path in `~/kaijuflow-notes` and sync them with `python3 -I tools/brain/notes_push.py "<msg>" <paths...>`. An agent that needs a copy of its own gets a sparse one: `git worktree add --no-checkout <dir>`, then `git -C <dir> sparse-checkout set <folder>` and `git -C <dir> checkout`.
- **A cleanup ticket keeps one axis** (dead code, or names, or config), so its review has one question to answer ([One ticket per job, and no open security flaw in public](../../tools/brain/docs/rules.md#one-ticket-per-job-and-no-open-security-flaw-in-public)).

## When the Milestone is switched

The owner said yes to a plan in `/milestone`, and its session told you, with your word from that plan. **First, whatever your word is, get what you and your agents have now onto GitHub** ("Save half-done work", below): the new Milestone's first piece starts only after that. Then:

- **carries on:** carry on; a side quest holds itself against the new Road at once (`tools/brain/skills/side-quest/SKILL.md`, "Clash check").
- **finishes its ticket, then stops:** steps 1 to 4.
- **waits:** stop your agents and test runs, do steps 2 to 4, and link your ticket behind the step it clashes with (`gh issue edit <n> --add-blocked-by <step>`). A side quest does its skill's "Save" instead (with a PR open, first `git switch -c side-<n>-wip`).
- **stops**, or "stop it now": stop at once (the end of step 1), then steps 2 to 4.
- **No word given:** your ticket is under the Milestone before, at any depth (`gh issue view <n> --json parent`): finish it, then stop. If not, carry on.

1. **Finish the ticket you are on**, to its merge; in a build, the tickets your builders have started, merged into the integration branch. Start no other ticket of that Milestone. **Told "stop it now":** finish nothing; stop your agents and test runs at once (a running check as the runbook says, "Stopping a check on purpose").
2. **Save everything:** finished work committed and pushed on its branch, the rest as below, and your lead file (committed and pushed in `~/kaijuflow-notes`). Your index line keeps its `Paused with ...` words.
3. **Give up the claims.** On each ticket still open that you or your agents hold, the spec too, first say where its work is: `gh issue comment <n> --body "Saved: branch <branch> at <sha>, half-done work on <wip branch>; <what is left>"`. Then `gh issue edit <n> --remove-assignee @me` (or `--remove-assignee <login>` when the claim is held by the other account).
4. Tell the owner in one line what is saved.

**Save half-done work** always on a new `wip-...` branch: never on `main`, nor on a branch with an open PR, which could merge it. In its worktree, once you have looked through the new files for secrets (the repo is public), this pushes everything there, commits not pushed yet too, and leaves the branch and the files as they are:

```sh
( export GIT_INDEX_FILE=$(mktemp -u); git read-tree HEAD && git add -A && t=$(git write-tree) && c=$(git commit-tree "$t" -p HEAD -m "wip: <what>") && git push origin "$c:refs/heads/wip-$(basename "$PWD")-$(date +%m%d-%H%M)"; s=$?; rm -f "$GIT_INDEX_FILE"; exit $s )
```

A stray file in the main checkout (`~/code/KaijuFlow`) is named to the owner, not saved this way.

## A web page

To publish, read or change a web page from a session without artifact tools, start a helper with artifact tools; its report gives the link.

## Compacting a lead

Before compacting a long lead session:

1. Bring `~/kaijuflow-notes/leads/<ticket>.md` up to date, with something under each of these headings: **Owner's decisions** (in their words), **Done**, **Next**, **Open questions** ("none" when there are none). Commit and push your notes in `~/kaijuflow-notes`.
2. Compact at a safe moment (no live check or merge, no open question). The sizes and times: rules.md, [Fresh sessions at stopping points](../../tools/brain/docs/rules.md#fresh-sessions-at-stopping-points).

**When:** the hook `tools/brain/ctx_nudge.py` looks at each end of a turn, and speaks only at a safe moment (no live check or merge, no question open).

- **At a good pause** (a step done, nothing half finished): the same job goes on after a compact; a finished job hands off ("Fresh session"). It asks once, and puts a line beside each message of the owner's.
- **Bigger still:** the same at the first safe moment, good pause or not; it asks at every one until you are smaller.

## Fresh session

When a session hands off to a fresh one: rules.md, [Fresh sessions at stopping points](../../tools/brain/docs/rules.md#fresh-sessions-at-stopping-points). The written records (handoff note, ticket comments, check folders) carry everything the next step needs.

**Stopping points:**
- a real-use check is reported and backed up, and its fails are tickets;
- a PR merges and its ticket closes, outside a parallel build;
- a `/retro`'s fixes are merged;
- in an `implement-spec` build whose plan says so (the spec's "Building it", for example #279's): after a wave of tickets has merged into the integration branch and the handoff note is pushed, and after a review round's fix-up is pushed.

**Never at:** the middle of a check or a drill-down; the middle of a merge; a question to the owner still open; a parallel build (`implement-spec`) whose plan does not say so, since its watcher and merges live in that session; between grilling, `/to-spec` and `/to-tickets`; a `/milestone` plan before its first piece starts (it carries on in its own conversation).

**The step:** update your lead's file `~/kaijuflow-notes/leads/<ticket>.md` and your line in the index's "Next command" (never another lead's: only `/milestone` marks those); sync only your changed files in `~/kaijuflow-notes` with `python3 -I tools/brain/notes_push.py "<msg>" <paths...>` (never `git add -A` or autostash, since other sessions write in the same folder), keeping both the index and your lead file under 4,000 characters (`python3 -I tools/brain/notesize.py "<task>"` checks both). When the next step needs the owner, stop and tell them instead.
