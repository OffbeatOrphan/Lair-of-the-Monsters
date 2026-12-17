# On the yes

The owner said [the yes](SKILL.md#the-yes), and it is quoted in the grilling's file; without that, go back there. You do all of this; the owner types nothing more. `ms`, `sq` and `<slug>` are as in SKILL.md. Tick each line of the saved plan as it is done. Picked up half-way, look at the tracker before each write. If the owner says "wait", stop: [A half-way plan](SKILL.md#a-half-way-plan).

## 1. Look again

Run [the safety check](SKILL.md#the-safety-check) once more, and `ms list`. Something new that changes the plan goes back to the owner: that line, and their yes to it. *Done when* what you see is what they said yes to.

## 2. Switch and tell everyone

1. The one before is finished by the plan: `ms tick` the lines the owner's word proves, then `ms finish "<name>"`. Without a Done list, write the one the plan shows first (`ms done-list`).
2. `ms start "<name>"`, or `ms back <n>`. `<n>` from here on is the number of its map. `ms start` also takes the label `side-quest` off the side quests that are only offered (Available) and prints which; accepted ones keep it, and the tickets stay open. Tell the owner which.
3. **The index** (`NEXT_SESSION.md`): its Goal names the new Milestone and what became of the one before. Each "Next command" line of a paused one's open work stays, its bold name now starting `Paused with <name>: `, as in ``- **Paused with the Beta: #574, the Updater**: `...`: `leads/574.md`.``: the start page then offers it to no new session. Going back to it, or giving that work a new place, takes those words off again. Work is a Milestone's when its ticket is under that map, at any depth. `kf-save-notes "<what changed>" NEXT_SESSION.md`.
4. **Each session and agent of the safety check**, but this one; a lead tells its own agents. One with no name goes by its `pane_id`:
   ```sh
   herdr agent prompt <session> "The owner switched the Milestone to <name>; <the one before> is <paused|finished>. For you: <its word, and why>. Do what ~/code/KaijuFlow/docs/agents/resume.md says under 'When the Milestone is switched'."
   ```
   One that is at a question refuses it (`agent_blocked`): tell the owner which, and try again before step 4.

## 3. Write it

- **The Done list:** `ms done-list "<name>" "<line>" ...`, the whole list; `ms tick` what is proved already.
- **On the Road:** `gh issue edit <t> --parent <n>`; a new one `gh issue create --parent <n> --label ready-for-agent` (or `ready-for-human`), with criteria that can be checked. Take `side-quest` off. Their order is blocked-by links. A spec moves whole, with its tickets under it.
- **The first piece is a spec with no tickets:** make them now, as sub-issues of it, by steps 1 to 3 and 5 of the file `ls ~/.claude/plugins/cache/*/mattpocock-skills/*/skills/*/to-tickets/SKILL.md | sort -V | tail -1` names. The yes stands for its step 4; ask the owner only what the spec leaves open.
- **It builds on top of unmerged work:** say so on its ticket, with the branch it starts from.
- **Later:** a leftover of a finished Milestone that the sort put there comes out from under its map (`gh issue edit <t> --remove-parent`); the rest stay where they are.
- **Drop:** `gh issue close <t> --reason "not planned" --comment "<why, and that the owner said yes, with the date>"`.
- **Merge:** copy what only it holds into the other ticket, then `gh issue close <t> --duplicate-of <other> --comment "<the same>"`.

A ticket a live session is on keeps its claim and its worktree; tell that session where its ticket went. Run `ms list` after the last write: the board then shows the path within a minute.

*Done when* every line of the plan is ticked and `ms list` shows the Done list.

## 4. Start the first piece

1. **Saved?** Run the safety check's worktree list again. Every piece of the old work is on GitHub: each session you told has pushed since, its half-done files on a `wip-...` branch. One that has not heard counts as unsaved: the first piece waits, and the owner is told which session needs their answer. Save what nobody is on, where the plan says so, if it is not in `main` already: `docs/agents/resume.md`, "Save half-done work".
2. **Clashes?** Hold the first piece against what is still at work. If it must wait, link it (`gh issue edit <t> --add-blocked-by <x>`), tell the owner what it waits for, and wait in the background until that ticket is closed or nobody holds it, then do this step again from 1. What the plan says to finish first must be in `main`: leave out the `or (...)`, so that only its closing ends the wait.
   ```sh
   until [ "$(gh issue view <x> --json state,assignees -q '.state == "CLOSED" or (.assignees | length == 0)')" = true ]; do sleep 60; done
   ```
   Work with no ticket, or one nobody claimed: wait for its agent (`kf-wait-agent <agent>`) instead.
   Given up but not closed: its work is not in `main`. Hold the piece against its branch again: no clash, take the link off; a clash the plan did not settle goes to the owner, with the two choices of the safety check.
3. **End the plan's notes:** `leads/milestone-<slug>.md` and its index line go; the first piece gets its own "Next command" line, and the Goal says the Road is approved. Save them with `kf-save-notes` (the removed file named too).
4. **Start it**, and tell the owner which piece started and where:
   - a live session is on it already: it carries on there;
   - it needs the owner (`ready-for-human`, a grilling): begin it here, with them;
   - a ticket: `kf-now clear`, then `kf-next "work on #<t>"`;
   - a spec: the same with `kf-next --raw "/mattpocock-skills:implement-spec #<t>"`.

   `kf-next` closes this pane: add `--stay`, and leave out `kf-now clear`, when this session still leads other work. If it refuses, put right what it names and run it again.

*Done when* the first piece is being worked on, or waits for something the owner has been told.

## Stop it now

The owner said it outside a plan, or the plan says it: their words are the go for this alone; the Milestone stays as it is unless a plan says otherwise.

1. Send each session on that work the message of "Switch and tell everyone", with "For you: stops. The owner says: stop it now." With no switch, leave out its first sentence.
2. Wait until each is saved: its branches pushed, its tickets saying where the work is and held by nobody. One that cannot answer (its pane gone, a usage limit, at a question): do it for it, from its worktree, by the same steps.
3. Tell the owner what stopped and where each piece is.

*Done when* `sq look` shows nobody at work on it and none of its open tickets has an assignee.
