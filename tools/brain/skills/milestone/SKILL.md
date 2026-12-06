---
name: milestone
description: Say what you want next and it becomes your Milestone; or go back to a paused one, carry on planning, or see them all.
disable-model-invocation: true
---

# /milestone

The owner typed this to set, plan or change their **Milestone** (GLOSSARY.md: Milestone, Done list, Critical, Road, Side quest). They say what they want; everything else is your work. They are not a developer and often talk by voice: plain words, and questions as `tools/brain/docs/rules.md`, "Alerts and questions", says.

Run everything from `~/code/KaijuFlow`. `ms` below is `python3 -I tools/brain/milestone.py`; its docstring says what each command writes. It makes every write to a Milestone's labels, Done list and state; run again, it carries on where it stopped. `<n>` is the number of the Milestone's map.

Start with `ms list`, then take the branch their words ask for:

- **Something new** → [Name and switch](#1-name-and-switch), then every step after it.
- **"Go back to the Beta"** → [Go back](#go-back).
- **"Stop it now"** → [Stop it now](#stop-it-now), after the switch if they ask for one too.
- **They answer "is it finished?"** → yes: `ms finish "<name>"`. No: ask what is missing; it is a change to the Done list (next line).
- **A change to the current one** (its Done list, what is on its Road) → [Grill](#3-grill) on that change alone, then on from there. Another name: `gh issue edit <n> --title "Map: the Road to <name>"`.
- **Nothing after it** → show `ms list` in plain words: current with its Done list, paused, finished with the date. When a plan is half-way (`~/kaijuflow-notes/leads/<n>.md` of the current one), say where it stopped. Ask what they want: carry on, go back to a paused one, or something new. Carry on → the step that file names; with no file, Grill when there is no Done list, [Gaps](#4-done-list-and-gaps) when a line not met has no open step.

## The plan's two files

Planning can stop at any moment, and the next `/milestone` picks it up from these, in `~/kaijuflow-notes`. Pull before writing (`git -C ~/kaijuflow-notes pull --ff-only`); after each step and each round of answers, `kf-save-notes "<what changed>" <file> ...` with the files you wrote (it pushes only those).

- `leads/<n>.md`: the step you are at and what is left of it.
- `grill-milestone-<n>.md`: the owner's words as given, with the date, each round's questions and answers, and later the list they approve.

Their line under "Next command" in the index, for as long as the plan is open: ``- **#<n>, planning <name>** (only the owner starts it): type `/milestone`: `leads/<n>.md`.`` Only the owner types it: never `kf-next`. At a big context, stop after a pushed step and ask them to type `/milestone` in a new session.

## 1. Name and switch

Switching comes first and takes a moment.

1. **Name it** from their words: a short plain name; theirs if they gave one. `ms start` with a paused one's name goes back to that one: if they mean a new one, pick another name.
2. **The one before.** If their words say it is finished, that is the yes: tick each line not met with their words as the proof, then `ms finish "<name>"`. It has no Done list: ask which lines made it done, and write them first (`ms done-list`). If they did not say, and `ms list` says every line is met, ask by name ("Is the Beta finished?") before switching. Otherwise it is paused by the switch, with everything kept.
3. `ms start "<name>"`. Tell the owner in two lines: the name, and what became of the one before.
4. [Tell everyone](#tell-everyone).
5. Write the plan's two files and its index line. If this session already leads other work, stop here: ask the owner to type `/milestone` in a new session.
6. `kf-now "Planning <name>" --how "Answer the questions in this session."`, with no `--ticket`; again at each step, with `--waits-on owner` when you ask.

*Done when* `ms list` shows it current, every live lead is told, and the notes are pushed.

## 2. Sort

One agent sorts all the open work, so the grilling knows what exists. It changes nothing, and neither do you before the owner's yes in step 5.

```sh
kf-agent sort-<n> --job audit --report ~/kaijuflow-notes/milestone-<n>/sort.md "Follow ~/code/KaijuFlow/tools/brain/skills/milestone/sort-brief.md for the Milestone #<n>, <name>. The owner's words: ~/kaijuflow-notes/grill-milestone-<n>.md. Report: ~/kaijuflow-notes/milestone-<n>/sort.md"
```

Make the report's folder first. Wait with `kf-wait-agent sort-<n> ~/kaijuflow-notes/milestone-<n>/sort.md --review` in the background, and tell the owner the questions come after it.

*Done when* you have its summary (the wait prints it) and have read its `## No ticket yet` and `## Ask the owner`. The ticket lists are read once, for the one list of step 5.

## 3. Grill

Run the skills `mattpocock-skills:grilling` and `mattpocock-skills:domain-modeling`, with the sort in hand (a change to a planned Milestone needs no new one). Two things to find out: **what they want, and how they will know it is done**. Four questions a round at most, whatever the grilling skill says; each with what the answer changes for them, and your suggestion.

A changed word goes into GLOSSARY.md in a worktree (`~/code/KF-wt-milestone-<n>`, branch `milestone-<n>`) and in by a PR; the main checkout stays clean.

**Too big for one sitting** (questions are still open when the owner has had enough, or one waits on research or a prototype): settle what can be settled and go on with that. Each open question becomes a new ticket in the list of step 5, labelled `wayfinder:grilling` and `ready-for-human`: the question, what hangs on it, and "Answered in a grilling with the owner, by steps 3 to 6 of `tools/brain/skills/milestone/SKILL.md`". What waits on the answer is linked as blocked by it.

*Done when* the owner agrees you have understood them, and every question is answered or is one of those tickets.

## 4. Done list and gaps

1. **Write the Done list**: about three to six lines, each something a check, a log, a test or the owner's own look can prove ("A film starts on the TV within 10 seconds", not "playback is good").
2. **Trace each line.** Name the tickets that get it there, and the one whose work proves it. Read those tickets, not only the sort's line about them. What the line needs and no ticket holds is a **gap**.
3. **Close each gap**, one of three ways: ask (it is the owner's choice), write the ticket's text (it is clear), or tell them (nothing to build, such as something to buy or wait for).

Keep the table (line, tickets, proof, gaps and how each was closed) in the grilling's file. *Done when* every line has its tickets and its proof, and every gap was asked, ticketed or told.

## 5. One list, one yes

Show one list in the chat, one line each with a plain reason: every ticket the sort gave a word, once (for a change to a planned Milestone, only what changes).

1. The Done list.
2. **On the Road**, in build order: tickets there are, **new** ones, and each **move** from a paused Milestone, which names the one that loses it.
3. **Drop** and **merge** (into which).
4. **Side quests**, then **later**.

Save it in the grilling's file as checkbox lines with the exact write each needs, push, then ask: "Is this the list?" Change what they say and show the changed lines. *Done when* they said yes to the list as it now stands, quoted in the file.

## 6. Write it

Work down the saved list, ticking each line as GitHub shows it done. Picked up half-way, look at the tracker before each write: a new ticket may be there already.

- **The Done list:** `ms done-list "<name>" "<line>" ...`, the whole list.
- **On the Road:** `gh issue edit <t> --parent <n>`; a new one `gh issue create --parent <n> --label ready-for-agent` (or `ready-for-human`), with criteria that can be checked. Take `side-quest` off. Their order is blocked-by links. A spec moves whole, with its tickets under it.
- **Side quest:** label `side-quest`, and not under a Milestone's map: one left over from a finished Milestone goes under #646. One that follows another is blocked by it.
- **Later:** take `side-quest` off; a leftover of a finished Milestone goes under #646, the rest stay where they are.
- **Drop:** `gh issue close <t> --reason "not planned" --comment "<why, and the owner's yes quoted with the date>"`.
- **Merge:** copy what only it holds into the other ticket, then `gh issue close <t> --duplicate-of <other> --comment "<the same>"`.

A ticket a live session is on keeps its claim and its worktree; tell that session where its ticket went.

Then end the plan: the index's Goal says the Milestone and that its Road is approved, `Paused with` comes off the lines of work that has a new place, `leads/<n>.md` and its index line are removed, the notes are pushed (`kf-save-notes`, the removed file named too), `kf-now clear`. Run `ms list` after the last ticket is moved: the board reads GitHub again and shows the path within a minute. Then tell the owner what is on the board and, in a code block, the words that start the first step (`work on #<t>`).

*Done when* every line of the list is ticked, `ms list` shows the Done list, and `python3 -I tools/brain/frontier.py` offers the first step and names nothing as waiting for the next sort.

## Go back

1. The one before: as in step 1.2.
2. `ms back "<name>"`. It frees that Milestone's tickets and names any a live session is still on.
3. [Tell everyone](#tell-everyone).
4. Tell the owner what is current, its Done list, and the words that start its next step. It comes back as they left it: no new sort. A half-way plan (`leads/<n>.md`) carries on from its step if they want to.

## Tell everyone

After every switch:

1. **The index** (`~/kaijuflow-notes/NEXT_SESSION.md`): its Goal names the new Milestone and what became of the one before. Each "Next command" line of the one before's open work (its plan's line too) stays, its bold name now starting `Paused with <name>: `, as in ``- **Paused with the Beta: #574, the Updater**: `...`: `leads/574.md`.``: the start page then offers it to no new session. Going back takes those words off again; so does step 6 for work the owner gave a new place. Work is a Milestone's when its ticket is under that map, at any depth (`gh issue view <t> --json parent`). Lead files stay as they are. `kf-save-notes "<what changed>" NEXT_SESSION.md`.
2. **Each live lead** (`python3 -I tools/brain/sidequest.py look`, "At work"; not this session), each session in `herdr agent list` with no name whose `cwd` is `~/code/KaijuFlow` (by its `pane_id`), and each agent at work on the one before that no live lead leads:
   ```sh
   herdr agent prompt <session> "The owner switched the Milestone to <name>; <the one before> is <paused|finished>. Do what ~/code/KaijuFlow/docs/agents/resume.md says under 'When the Milestone is switched'."
   ```
   One that is at a question refuses it (`agent_blocked`): tell the owner which session, and that it has not heard.

## Stop it now

Work on a paused Milestone finishes the ticket it is on. On "stop it now" it stops at once, with its work saved:

1. Send each session on it the same message, ending "The owner says: stop it now."
2. Wait until each is saved: its branches pushed, its tickets saying where the work is and held by nobody. One that cannot answer (its pane gone, a usage limit, at a question): do it for it, from its worktree, by the same steps.
3. Tell the owner what stopped and where each piece is.

*Done when* `sidequest.py look` shows nobody at work on the paused Milestone and none of its open tickets has an assignee.
