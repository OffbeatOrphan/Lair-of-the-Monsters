---
name: milestone
description: Name a spec or ticket (`642`), or say what you want, and it becomes your Milestone after one plan and your yes; "go back to" a paused one; alone, it shows them all and what could come next.
disable-model-invocation: true
---

# /milestone

The owner typed this to set or change their **Milestone** (GLOSSARY.md: Milestone, Done list, Road). They are not a developer and often talk by voice: plain words, questions as `tools/brain/docs/rules.md`, "Alerts and questions", says.

**Nothing changes before the yes.** Until the owner has said a plain yes to the whole plan, you read, talk and write the plan's own notes: every label, ticket, branch, session and Milestone stays as it is. The one exception is the new question tickets of [Too big for one sitting](#too-big-for-one-sitting).

Run everything from `~/code/KaijuFlow`. `ms` below is `python3 -I tools/brain/milestone.py` (its docstring says what each command writes; run again, it carries on where it stopped), `sq` is `python3 -I tools/brain/sidequest.py`. Start with `ms list`, then:

- **A number** (`#642`, `642`, `spec 642`, several) → [They name work](#they-name-work).
- **What they want, in words** → [They say what they want](#they-say-what-they-want).
- **Both** ("642 and a working updater") → each part its own way, in one plan: only the wish gets the search and the questions.
- **"Go back to the Beta"** → [Go back](#go-back).
- **Nothing after it** → [Nothing after it](#nothing-after-it).
- **A change to the current one** (its Done list, its Road, its name) → [The plan](#the-plan) with only the lines that change, then on their yes [on-the-yes.md](on-the-yes.md), "Write it". Its name: `gh issue edit <n> --title "Map: the Road to <name>"`.
- **"Stop it now"**, alone → [on-the-yes.md](on-the-yes.md), "Stop it now". Said with a new Milestone, it is a line of that plan.
- **"It is finished"**, or their yes to "is it finished?" → every line met: `ms finish "<name>"`. Else name each line not met and ask; their word that it is met is its proof (`ms tick`).

## The plan's notes

In `~/kaijuflow-notes`, named by a short `<slug>` of the plan's name (`next-version`): the map, and so its number, comes only after the yes. Pull before writing; commit and push to `main` after each step and each round of answers.

- `leads/milestone-<slug>.md`: the step you are at and what is left of it.
- `grill-milestone-<slug>.md`: the owner's words as given, with the date, each round's questions and answers, and the plan as it stands.
- Their line under "Next command" in `NEXT_SESSION.md`: ``- **Planning <name>** (only the owner starts it): type `/milestone`: `leads/milestone-<slug>.md`.``

Say where you are with `kf-now "Planning <name>" --how "Answer the questions in this session."` at each step; a session that already leads other work adds that work's `--ticket`.

**Getting full:** push the notes and carry on in this conversation. After a compact, read this page and both files again. `/milestone` is the owner's alone to type, so a plan is never handed to `kf-next`; if this session is lost, `/milestone` alone in a new one picks the plan up from the notes, with nothing to repeat.

## They name work

No sort, no grilling.

1. Read each one with its comments, its tickets under it and what it waits on (`gh issue view <t> --json title,body,state,labels,parent,assignees,comments`; `gh api repos/{owner}/{repo}/issues/<t>/sub_issues`). Follow `parent` to the top.
2. Check what is built already, in the code and the merged PRs: a ticket's own text may be out of date.
3. **Say so and ask**, before any plan, when it is closed, done already, a PR, on the current Road, a paused Milestone's (go back to that one, or move only this?), or says too little to build from. A Milestone's own map: the current one → [Nothing after it](#nothing-after-it); a paused one → [Go back](#go-back).

*Done when* you can say of each named ticket what is built, what is left and what it waits on. Then [The plan](#the-plan).

## They say what they want

1. **Look first.** Save their words in the grilling's file, make the folder `~/kaijuflow-notes/milestone-<slug>/`, tell the owner the questions come after the search, and start it:
   ```sh
   kf-agent sort-<slug> --job audit --report ~/kaijuflow-notes/milestone-<slug>/sort.md "Follow ~/code/KaijuFlow/tools/brain/skills/milestone/sort-brief.md for the Milestone <name>. The owner's words: ~/kaijuflow-notes/grill-milestone-<slug>.md. Report: ~/kaijuflow-notes/milestone-<slug>/sort.md"
   ```
   Wait with `kf-wait-agent sort-<slug> ~/kaijuflow-notes/milestone-<slug>/sort.md --review` in the background. Read its summary, `## Decided already`, `## No ticket yet` and `## Ask the owner`; the ticket lists are for the plan.
2. **Then ask, in this same conversation.** Run the skills `mattpocock-skills:grilling` and `mattpocock-skills:domain-modeling` on what the search could not find out: what they want, and how they will know it is done. Four questions a round at most, whatever the grilling skill says; each with what the answer changes for them, and your suggestion. Nothing left to ask: go straight to the plan. A new or changed word waits in the grilling's file until the yes, then goes into GLOSSARY.md by a PR.

*Done when* every question that could change the plan is answered. Then [The plan](#the-plan).

### Too big for one sitting

Questions are still open when the owner has had enough, or one waits on research or a prototype. You switch to the Wayfinder's way yourself, as the Beta's plan was made (#484), and tell the owner in a line; they choose nothing.

1. **The map of questions**, off the Road and off the board: `gh issue create --parent 646 --label spec --title "Questions for <name>"`, its text "Destination" (their words), "Decisions so far", "Not yet specified" (what cannot be asked sharply yet) and the path of the plan's lead file.
2. **One ticket a question** under it, labelled only `wayfinder:grilling`, `wayfinder:research` or `wayfinder:prototype`: the question, what hangs on it, and "Settled by `tools/brain/skills/milestone/SKILL.md`, Too big for one sitting". What waits on another answer is linked `--add-blocked-by`.
3. **Settle them one at a time**, the first that waits on nothing: claim it; research goes to an agent (`kf-agent ... --job read`, kept in `~/kaijuflow-notes/research/`), the others are talked through here. Then the answer as a comment, the ticket closed, its line in "Decisions so far", and any question that has become sharp gets its ticket.

*Done when* every question is closed and "Not yet specified" is empty. Then [The plan](#the-plan). After its yes, or when the owner drops the plan, close the map of questions with a comment saying which.

## The safety check

What happens to everything open and at work, the current Milestone first. Run it before the plan is shown, and again right after the yes.

1. **Gather:**
   - `sq look`: the live sessions and their agents, side quests, open PRs, the running check, the allowance;
   - `herdr agent list`: sessions and agents `sq look` does not name, where the `cwd` is KaijuFlow's or one of its worktrees (the owner's other projects are left alone);
   - work that is only on this laptop:
     ```sh
     git worktree list --porcelain | sed -n 's/^worktree //p' | while read -r w; do c=$(git -C "$w" status --porcelain 2>&1 | wc -l); u=$(git -C "$w" log --oneline HEAD --not --remotes 2>&1 | wc -l); [ "$c$u" = 00 ] || echo "$w ($(git -C "$w" branch --show-current 2>&1)): $c files not committed, $u commits not pushed"; done
     ```
2. **The current Milestone.** The default: finished only when its Done list is met and the owner says so (all met and not said: the plan asks "Is the Beta finished?"); else paused, with everything kept. Work on it finishes the ticket it is on, then stops.
3. **Clashes.** Run `/side-quest`'s clash check (`tools/brain/skills/side-quest/SKILL.md`, "Clash check") on each thing at work, with the new Road's pieces, the first one above all, as the Road it is held against.
4. **One word and a reason each**, the default unless what you found says otherwise:
   - **carries on**: on the new Road, or off it with no clash;
   - **finishes its ticket, then stops**: the current Milestone's. If it clashes with the new first piece, that piece waits for it;
   - **waits**: off the new Road and in its way: saved now, and linked behind the step it clashes with;
   - **stops**: only when the owner said so, or the plan drops its work.

   Unsaved work nobody is on gets a line too: saved on the yes, or left, and why.

*Done when* everything gathered has its word, and you can name what the first piece waits for, or say nothing. What could not be read counts as a clash until it can be.

## The plan

One plan in the chat, short enough to take in by ear, for both ways:

1. **The name.** One spec or ticket: its own title, made short. Plain words, nothing in brackets, and no paused Milestone's name (`ms start` would go back to that one).
2. **What is in, in build order**, one line each: tickets there are, **new** ones, and each **move** from another Milestone, naming the one that loses it. Say what is built already, and which piece starts first.
3. **What is left out**: what they might expect in it, each with its reason; each ticket to **drop** or **merge** (into which); the rest as a count.
4. **What done means, as a proposal**: about three to six lines, each something a check, a log, a test or the owner's own look can prove ("A film starts on the TV within 10 seconds", not "playback is good"). Trace each first: the tickets that get it there, and the one whose work proves it. What no ticket holds becomes a new ticket, a question to the owner, or something to tell them. With a Version in it, its bar is asked for, never proposed (rules.md, "Only the owner publishes a Version").
5. **What happens to the current Milestone and to everything at work**: the safety check's words and reasons, with whatever goes differently from the default first.

Save it in the grilling's file, each line with the exact write it needs, and push. Then ask: **is this what done means, and is there anything to add, cut or change?** Any line can change, those of the safety check too. Show the changed lines again, as often as they like; a change to what is in, or to its order, runs the safety check's step 3 again.

*Done when* they said a plain yes to the plan as it now stands, quoted in the file with the date. A yes with a change in it is a change.

## On the yes

Follow [on-the-yes.md](on-the-yes.md) to its end: look again, switch and tell everyone, write it, start the first piece. The owner types nothing more.

## Go back

Read the paused Milestone's map, its open tickets and its leads' files. It comes back as they left it, with no sort and no questions. Then [The plan](#the-plan) in short: its Done list as it stands, its next piece, what happens to the current one, and the safety check's findings. One yes, then [On the yes](#on-the-yes) with `ms back <n>`; it frees that Milestone's tickets and names any a live session is still on. Of step 3 only what the owner changed.

## Nothing after it

1. A plan is half-way (`leads/milestone-*.md`, or the current Milestone has no Done list or no step yet): say where it stopped. A live session is on it (`sq look`, `herdr agent list`): say which, and leave it there. Its file quotes the owner's yes to the whole plan: carry on with [on-the-yes.md](on-the-yes.md) at once. Else offer first to carry on planning.
2. Say where they are, from `ms list`: the current one with its Done list, the paused ones, the finished ones with their dates.
3. Offer **two or three things that could come next**, numbered, each with its reason: what the current Done list still needs and no open step holds, a paused one worth going back to, a spec that is ready (`python3 -I tools/brain/frontier.py`, the open specs, the index's "Next command" lines, `owner-todo.md`). Read a ticket before you offer it.
4. Ask which, or what else they want. Their pick is the start of a plan, not its yes: take its way from the top of this page.
