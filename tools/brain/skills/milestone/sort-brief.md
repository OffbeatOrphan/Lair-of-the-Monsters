# The sort: brief

You sort all of KaijuFlow's open work for one Milestone, so the owner can be grilled on it and then approve one list. Your prompt names the Milestone, the owner's words about it and your report.

**You only read.** The tracker, the repo, the notes and other sessions stay as they are; commit nothing. You write your report and, from the start, `<report>-progress.md` beside it. Do it yourself, starting no other agents.

## Read

- The owner's words, first and last: they decide what the Milestone is.
- GLOSSARY.md: Milestone, Done list, Road, Side quest, Critical.
- Every open ticket with its comments: `gh issue list --state open --limit 500 --json number,title,body,labels,parent,assignees,comments`. Titles alone settle nothing.
- `python3 -I tools/brain/milestone.py list`; `python3 -I tools/brain/frontier.py` (what is left over from a finished Milestone, the loose ends); `python3 -I tools/brain/sidequest.py look` (who is at work, the open PRs).
- `~/kaijuflow-notes/NEXT_SESSION.md` and `owner-todo.md`: work that may have no ticket.
- The code and the merged PRs, wherever a ticket may be done already or wrong by now.

## Sort

Each open ticket gets one word and one plain reason the owner, who is not a developer, can judge:

- **Road**: the Milestone cannot be what the owner described without it. Nice to have is not Road.
- **side quest**: off the Road, free to start, and it clashes with nothing on it (the same part of KaijuFlow, a busy machine, the allowance, an open decision).
- **later**: everything else worth keeping. Faults that break the everyday KaijuFlow come first.
- **drop**: done already, or no longer true or wanted. Say the proof.
- **merge**: another ticket holds the same work. Say which, and what only this one holds.

In doubt between Road and anything else: not Road, and say the doubt.

Special cases:

- A spec is sorted whole, with its tickets under it; name one of them apart only when it goes elsewhere.
- A paused Milestone keeps its tickets. One this Milestone needs is **Road, a move from <its Milestone>**; the others are listed by number only, as kept.
- A ticket a live session is on: say who.
- An `idea` waits until the owner picks it up: name those that fit this Milestone as questions, the rest by number. A `chore` is the owner's own: by number.
- The maps (#183, #646, the Milestones') are not work.

## Report

It opens with a summary of at most 15 lines, above any `##` heading: how many tickets got each word, what surprised you, and what the owner must decide first. Then every heading, with "none" under an empty one:

- `## Road`: in build order, each with what it waits on.
- `## Side quests`
- `## Later`
- `## Drop`
- `## Merge`
- `## Left as they are`: numbers only (a paused Milestone's, ideas, chores, maps).
- `## No ticket yet`: what the Milestone seems to need and no ticket holds, and open work found outside the tracker.
- `## Ask the owner`: what only they can say, most important first.

End with two counts: the open tickets on GitHub, and the tickets in your report. *Done when* the two are equal, each ticket in one place. The last line is then `DONE sort`.
