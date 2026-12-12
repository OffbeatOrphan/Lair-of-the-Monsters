---
name: side-quest
description: Searches the open work off the Road for what fits now and starts only what you pick; or your own idea after it; `/side-quest 1 3` accepts those numbers of the status board's box; `/side-quest #n` picks one up.
disable-model-invocation: true
---

# /side-quest

The owner typed this to get a side quest going (GLOSSARY.md, "Side quest"). **The Road wins** unless the owner says otherwise, and **the owner picks**: until they have, read only, but for one thing: the search puts what it found under Available on the board ([Offer](#search), step 4: the label `side-quest`, and a finished Milestone's leftover moved under #646). Offering is not accepting: nothing is claimed, linked, picked or started. [Their own](#their-own) and [Accept](#accept) write nothing before the owner's yes. The owner is not a developer and often talks by voice: plain words, questions as `tools/brain/docs/rules.md`, "Alerts and questions", says.

Run everything from `~/code/KaijuFlow` until the quest has its own worktree. `sq` below is `python3 -I tools/brain/sidequest.py`; `sq --help` and its docstring say what each command writes.

Which branch:

- **Nothing after it** (or "ideas") → [Search](#search), at once, with no question first.
- **Their own words** ("fix the colours") → [Their own](#their-own).
- **Numbers** (`1 4 3`, "accept quests one, four and three", a single bare `1`, or several tickets, `#624 #451`) → [Accept](#accept).
- **One `#n`** → [Clash check](#clash-check) on that ticket, then [Start](#start). Typing its number is the owner's word for it. The check may find that its work is already done: then say so and ask whether to close it.

## Clash check

Run before offering a quest, before starting one, and at each checkpoint while building. `sq look` gives the facts, fresh each time. Name the files and parts the quest would change, then hold it against all four:

1. **The same part of Codename: Kaiju.** An open step of the Road, a ticket under one, an open PR of the Road or an agent at work on one changes those files or that behaviour. Read the steps' tickets (`gh issue view <n> --json title,body,comments`, a spec's sub-issues too) and the PRs' files (`gh pr diff <n> --name-only`); titles alone don't settle it.
2. **A busy machine.** The quest needs the test copies, a check or long test runs while a check runs or a step of the Road needs them.
3. **The allowance.** The quest needs a check, a Drill-down or any indexer request, and what it would use is what the Road's next check needs. Use that is not known or not counted is a clash for such a quest.
4. **An open decision.** A step of the Road that is a grilling, needs the owner or is not a ticket yet could change what the quest builds, or whether it is wanted.

Something `sq look` could not read counts as a clash of its kind until it can be read. *Done when* each of the four has a "no, because" or names the step it clashes with.

**A stuck PR is no side quest.** `sq look` lists those off the Road apart. When one says "No one is on it" and the machine is not busy (2), start an agent on its branch, without asking the owner: `kf-agent fix-<n> --job fix --ticket <ticket> --cwd <a worktree on its branch>`. `<n>` is the PR's number; `<ticket>` is the ticket it was made for (its text says `Closes #...` or `Part of #...`; with none there, ask the owner). Power Test goes by that ticket: the fix needs its list, or `--repairs <the review's report>` when it repairs what a review found. The board then says who is fixing it.

## Search

1. **Gather** every open ticket off the Road: `sq look` (its "Side quests", the saved ones too), `python3 -I tools/brain/frontier.py` (what is left over from a finished Milestone, the "Off the Road" lists, the loose ends), and the titles of the rest (`gh issue list --state open --limit 500 --json number,title,labels`). Left out: a stuck PR (`sq look` lists those apart; never offered, see Clash check), the Road, a paused Milestone's tickets at any depth (they stay its own), maps, what someone is on or the owner already has in line, and `idea`, `chore` and `wontfix`.
2. **Sift.** Titles and labels rule out what is plainly too big or on the Road's ground. Of each one left, read the ticket with its comments, the code it names and the merged PRs: drop it when its work is done already, when the clash check finds something, or when it waits on work that is not in this list. Keep the done ones to name at the end.
3. **Group** what is better picked as one, each group for a reason you can say:
   - **together**: they share one costly step, such as the same check;
   - **side by side**: they touch different parts, so they can be built at the same time;
   - **in order**: one builds on the other.
4. **Offer** what can start now, at most about six, best first, those already under Available that still fit among them: the single quests, and of a group every member that waits on nothing.
   - Put it there: its place and label (Start, step 2), nothing else. One behind another in an order stays as it is.
   - Take `side-quest` off a free one already there (one with a number in `sq look`) that is done or clashes now: `gh issue edit <n> --remove-label side-quest`. One that only falls outside the six stays.
   - Then `sq look`: the board shows them, each with its number. If one offered just now is missing, run it again some seconds later.
5. **Show one list** with the box's numbers, in the box's order, and say which you would take first: what each gets the owner, about how big it is, and what it needs of them (a go for a check, a decision). Under it the groups, by those numbers (one not in the box by its `#n`): how they run and why. Then the tickets that look done already, to close on their word. Ask which numbers they accept, here or later with `/side-quest 1 3`. A quest in a group can be picked alone.

If `sq look` cannot read GitHub, say so and stop: nothing is offered.

*Done when* every ticket gathered is in the list, dropped for a reason you can name, or left out by step 1, and the owner has the list.

**They pick.** Only what they picked goes on; the rest stays as it was.

1. Each picked ticket gets its place and label (Start, step 2).
2. Quests that run **in order** are one line, each linked behind the one right before it, the third behind the second: `gh issue edit <n> --add-blocked-by <the one before>`. Then `sq pick <n> ...` with all but the first. The board shows them "Next in line" until their turn. One the owner drops since: `sq unpick <n>`, take its link off (`--remove-blocked-by`), and link the one behind it to the one before it.
3. [Start](#start): a single quest, the first of an order, or every quest of a group that runs side by side or together.

## Accept

The owner picked by the numbers beside the Available quests in the board's Side quests box.

1. **What they are:** `sq look` prints the same numbers (`1. #850 ...`). If it cannot read GitHub, say so and stop. A number written with `#`, or a bare one of 100 or more, is a ticket. A bare one under 100 is always the box's; one the box does not have is "not in the box any more", never a ticket. A ticket that is not in the box: read it as in Search, step 2.
2. **Clash check** each, and work out how they run (together, side by side, in order) as in Search, step 3. One that clashes, is gone, is started already or waits on work that is not among them drops out; the rest go on.
3. **Say it back**, since the box may have changed since they looked: each quest by its name, how they run and why, and each one that dropped out, with the reason. Then ask for one yes. Nothing is written before it.
4. On their yes, [**They pick**](#search), steps 1 to 3, with those. The board shows them under Accepted, a line joining those that run in order.

*Done when* every number they typed is started, in line, or dropped with its reason said.

## Their own

1. **Look first**, before any question: a ticket that already says it (`gh issue list --search "<words>" --state all`), then the clash check. An open one off the Road is the quest's ticket, its text kept as it is; one on the Road is clash 1; a paused Milestone's stays there: say so and stop; a closed one: tell the owner what became of it, and ask.
2. **On a clash**, say which step of the Road it meets, what could go wrong, and what waiting would cost; then "Start it anyway, or keep it for later?" Later: write the ticket (step 4), or label the one there is (Start, step 2); link it as blocked by the step it clashes with, if there is one, run `sq look` so the board shows it, and stop there.
3. **Which is it?**
   - **Clear and small:** say back in a line or two what will be built and what they will see. Start on their yes.
   - **Unclear, or a matter of taste:** a short grilling in the chat, at most four questions a round, until you can say it back as above. Then their yes.
   - **Too big for a side quest:** say so and why, and offer two things: a small piece of it now (name it), or keeping it for a Milestone. Kept: a ticket under #646 saying what they want in plain words, with `needs-triage`, without `side-quest`; the next `/milestone` sorts it.
4. **Write the ticket** on their yes, if there is none: what they asked for in plain words, never a quote, with the date; what they will see when it is done, and criteria that can be checked.
   ```sh
   gh issue create --parent 646 --label side-quest --label ready-for-agent --title "<plain words>" --body-file <file>
   ```
   If the owner said to start despite a clash, the ticket says that too, naming the clash: that clash no longer stops this quest.
5. [Start](#start) it.

## Start

1. **A free session.** If this session already leads other work (it is under "At work" in `sq look` with a ticket outside the picked group), leave that work as it is: give the owner `/side-quest #<n>` to type in a new session, and stop.
2. **Its place and label**, on the owner's word (they picked it, asked for it or typed its number). Look where it hangs (`gh issue view <n> --json parent`, up to the top):
   - under a finished Milestone's map, a leftover: `gh issue edit <n> --parent 646 --add-label side-quest`;
   - under the current Milestone's map or a paused one's: it is theirs. Tell the owner so and stop;
   - anywhere else: `gh issue edit <n> --add-label side-quest`, if it has no such label yet.
3. **Take it:** `sq take <n>`. It claims the ticket and says where a saved one stands. A ticket made or labelled just now may need a second try some seconds later; on any other refusal, tell the owner its reason in one line and stop.
   - **"Waits on #x" or "Next in line, after #x":** tell the owner what it waits on and ask "Start it anyway?", unless they have already said so of this very step. On their yes, say so on the ticket in plain words with the date (`gh issue comment <n>`), then `sq take <n> --anyway`: that step no longer stops this quest. Never `--anyway` without their word.
4. **Say so:** `kf-now "<what you are doing>" --ticket <n> --how "Nothing to type."`, again at each step.
5. **Its worktree**, `~/code/KF-wt-side-<n>` on branch `side-<n>`. `sq save` pushes only a branch of that name.
   - New: `git fetch origin`, then `git worktree add ~/code/KF-wt-side-<n> -b side-<n> origin/main`.
   - Saved: use the worktree if it is still there, else `git worktree add ~/code/KF-wt-side-<n> side-<n>`; then merge `origin/main` in.
6. **Build it** as `docs/agents/builder-brief.md` says (its steps and tests; you are the lead, so `kf-now`, the PR and the merge are yours). Commit and push after every green slice.
7. **Checkpoint** before each slice, each test run, each live step and the merge: run `sq look`. Anything new on the Road since the last one gets the clash check. A clash the owner has not accepted → [Save](#save), at once.
8. **Finish:** one review (`docs/agents/review-brief.md`), the PR with `Closes #<n>`, watched with `prwatch.py` and merged on green. Then `kf-now clear`, and tell the owner in a line or two what they got.

**A picked group runs to its end**, in this session:

- **In order:** the rest are those `sq look` shows next in line behind this quest, also when an earlier session picked them. Note them before the merge closes it; right after, the next one: clash check, then Start.
- **Side by side:** `sq take` each, then one builder each (`kf-agent <name> --job build --ticket <n> --cwd <its worktree>`, `docs/agents/builder-brief.md`); you review and merge.
- **Together:** the same, but the step they share waits until each is ready for it, and is done once for all.

Then stop and tell the owner what they got; the next quest is theirs to pick.

*Done when* each picked ticket is closed by its merged PR, or saved, and nothing else was started.

## Save

When the quest gets in the Road's way, when the owner says stop, or when this session ends before it is finished:

1. Stop your test runs, and any agent you started on it once its work is committed and in `side-<n>`.
2. Commit everything in the quest's worktree, half-done work too (`wip: ...`).
3. From that worktree: `sq save <n> "<what is done and what is left, one plain sentence>"`. If it refuses, fix what it names and run it again.
4. If a step of the Road is in the way, link it: `gh issue edit <n> --add-blocked-by <step>`, then run `sq look` so the board shows it. The board then shows the quest waiting until that step is done or its Milestone is paused or finished; the owner can start it before that (Start, step 3).
5. Did the owner stop the whole group? `sq unpick` those in line. Otherwise they keep their place and follow when this one is picked up.
6. Tell the owner in one line why it stopped, and the words that pick it up: `/side-quest #<n>`.

*Done when* `sq look` lists it with its "Saved:" words and no session is on it.
