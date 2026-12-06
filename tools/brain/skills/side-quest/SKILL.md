---
name: side-quest
description: Three ideas for work off the Road, or your own, checked against the Road and started; `/side-quest #n` picks one up.
disable-model-invocation: true
---

# /side-quest

The owner typed this to get one side quest going (GLOSSARY.md, "Side quest"). **The Road wins** unless the owner says otherwise. The owner is not a developer and often talks by voice: plain words, questions in the chat.

Run everything from `~/code/KaijuFlow` until the quest has its own worktree. `sq` below is `python3 -I tools/brain/sidequest.py`; `sq --help` and its docstring say what each command writes.

Which branch:

- **They ask for ideas** → [Ideas](#ideas).
- **They name their own** ("fix the colours") → [Their own](#their-own).
- **`#n`** → [Clash check](#clash-check) on that ticket, then [Start](#start). Typing its number is the owner's word for it. The check may find that its work is already done: then say so and ask whether to close it.
- **Nothing after it** → ask in one line: "Ideas, or one of your own?"

## Clash check

Run before offering a quest, before starting one, and at each checkpoint while building. `sq look` gives the facts, fresh each time. Name the files and parts the quest would change, then hold it against all four:

1. **The same part of KaijuFlow.** An open step of the Road, a ticket under one, an open PR of the Road or an agent at work on one changes those files or that behaviour. Read the steps' tickets (`gh issue view <n> --json title,body,comments`, a spec's sub-issues too) and the PRs' files (`gh pr diff <n> --name-only`); titles alone don't settle it.
2. **A busy machine.** The quest needs the test copies, a check or long test runs while a check runs or a step of the Road needs them.
3. **The allowance.** The quest needs a check, a Drill-down or any indexer request, and what it would use is what the Road's next check needs. Use that is not known or not counted is a clash for such a quest.
4. **An open decision.** A step of the Road that is a grilling, needs the owner or is not a ticket yet could change what the quest builds, or whether it is wanted.

Something `sq look` could not read counts as a clash of its kind until it can be read. *Done when* each of the four has a "no, because" or names the step it clashes with.

## Ideas

1. Candidates: the free and saved ones under "Side quests" in `sq look`, then the open tickets off the Road that can start (`python3 -I tools/brain/frontier.py`, its "Off the Road" lists; a ticket waiting for the next sort stays there).
2. Check each again, until three pass: its work is not done already (read the ticket with its comments, then the code it names and the merged PRs), and the clash check finds nothing.
3. Offer the three, best first, each in two lines: what it gets the owner, and about how big it is. Quests that follow on from each other are one idea, a **chain**: say its steps in order. With fewer than three that pass, offer those and say why there are no more. A stuck PR in the box can be one of the three; picked, it is repaired on its own branch with no ticket to take.
4. The owner picks. A chain's order goes in as links (`gh issue edit <later> --add-blocked-by <earlier>`). Then [Start](#start) the first.

## Their own

1. Look for a ticket that already says it (`gh issue list --search "<words>" --state all`). An open one off the Road is the quest's ticket, its text kept as it is, with no step 3; one on the Road is clash 1; a closed one: tell the owner what became of it, and ask.
2. Clash check. **On a clash, ask before anything is written:** say which step of the Road it meets, what could go wrong, and what waiting would cost; then "Start it anyway, or keep it for later?" Later: write the ticket (step 3), or label the one there is (Start, step 2); link it as blocked by the step it clashes with, if there is one, and stop there.
3. Write the ticket: the owner's words quoted with the date, what they will see when it is done, and criteria that can be checked. A wish too big for one ticket becomes a chain.
   ```sh
   gh issue create --parent 646 --label side-quest --label ready-for-agent --title "<plain words>" --body-file <file>
   ```
   If the owner said to start despite a clash, the ticket quotes that too, naming the clash: that clash no longer stops this quest.
4. [Start](#start) it. Their asking was the go.

## Start

1. **A free session.** If this session already leads other work (it is under "At work" in `sq look` with another ticket), leave that work as it is: give the owner `/side-quest #<n>` to type in a new session, and stop.
2. **Label it** if it has no `side-quest` label yet, on the owner's word (they picked it, asked for it or typed its number): `gh issue edit <n> --add-label side-quest`. Never one under a Milestone's map (`gh issue view <n> --json parent`, up to the top): that is the Road's, or a paused or finished Milestone's. Tell the owner so and stop.
3. **Take it:** `sq take <n>`. It claims the ticket and says where a saved one stands. A ticket made or labelled just now may need a second try some seconds later; on any other refusal, tell the owner its reason in one line and stop.
   - **"Waits on #x":** tell the owner what it waits on and ask "Start it anyway?", unless they have already said so of this very step. On their yes, quote it on the ticket with the date (`gh issue comment <n>`), then `sq take <n> --anyway`: that step no longer stops this quest. Never `--anyway` without their word.
4. **Say so:** `kf-now "<what you are doing>" --ticket <n> --how "Nothing to type."`, again at each step.
5. **Its worktree**, `~/code/KF-wt-side-<n>` on branch `side-<n>`. `sq save` pushes only a branch of that name.
   - New: `git fetch origin`, then `git worktree add ~/code/KF-wt-side-<n> -b side-<n> origin/main`.
   - Saved: use the worktree if it is still there, else `git worktree add ~/code/KF-wt-side-<n> side-<n>`; then merge `origin/main` in.
6. **Build it** as `docs/agents/builder-brief.md` says (its steps and tests; you are the lead, so `kf-now`, the PR and the merge are yours). Commit and push after every green slice.
7. **Checkpoint** before each slice, each test run, each live step and the merge: run `sq look`. Anything new on the Road since the last one gets the clash check. A clash the owner has not accepted → [Save](#save), at once.
8. **Finish:** one review (`docs/agents/review-brief.md`), the PR with `Closes #<n>`, watched with `prwatch.py` and merged on green. Then `kf-now clear`, and tell the owner in a line or two what they got. In a chain the owner picked, go on to the next one: clash check, then Start.

*Done when* the ticket is closed by its merged PR, or the quest is saved.

## Save

When the quest gets in the Road's way, when the owner says stop, or when this session ends before it is finished:

1. Stop your test runs, and any agent you started on it once its work is committed and in `side-<n>`.
2. Commit everything in the quest's worktree, half-done work too (`wip: ...`).
3. From that worktree: `sq save <n> "<what is done and what is left, one plain sentence>"`. If it refuses, fix what it names and run it again.
4. If a step of the Road is in the way, link it: `gh issue edit <n> --add-blocked-by <step>`. The board then shows the quest waiting until that step is done or its Milestone is paused or finished; the owner can start it before that (Start, step 3).
5. Tell the owner in one line why it stopped, and the words that pick it up: `/side-quest #<n>`.

*Done when* `sq look` lists it with its "Saved:" words and no session is on it.
