# Triage Labels

The skills speak in terms of five canonical triage roles. This file maps those roles to the actual label strings used in this repo's issue tracker.

| Label in mattpocock/skills | Label in our tracker | Meaning                                  |
| -------------------------- | -------------------- | ---------------------------------------- |
| `needs-triage`             | `needs-triage`       | Maintainer needs to evaluate this issue  |
| `needs-info`               | `needs-info`         | Waiting on reporter for more information |
| `ready-for-agent`          | `ready-for-agent`    | Fully specified, ready for an AFK agent  |
| `ready-for-human`          | `ready-for-human`    | Requires human implementation            |
| `wontfix`                  | `wontfix`            | Will not be actioned                     |

When a skill mentions a role (e.g. "apply the AFK-ready triage label"), use the corresponding label string from this table.

Edit the "Label in our tracker" column to match whatever vocabulary you actually use.

## Other labels

| Label  | Meaning                                |
| ------ | -------------------------------------- |
| `spec` | A spec: its sub-issues are the tickets |
| `side-quest` | A side quest (GLOSSARY.md): shown in the status board's Side quests box, under Available until the owner accepts it with `/side-quest` or a new Milestone starts (`milestone.py start` takes the label off); the label starts nothing; it keeps its triage label |
| `chore` | A small thing only the owner can do: shown in the status board's "When you have a minute", with the words of its text's last `` Say: `<words>` `` line; on no map, no triage label |
| `milestone:current` | The map of the Milestone the status board draws as the main quest: one open map at a time. The three milestone labels are moved only by `tools/brain/milestone.py`, on the owner's word |
| `milestone:paused` | The map of a Milestone put aside with everything kept: nothing of it is started until the owner goes back to it with `/milestone` |
| `milestone:finished` | The map of a Milestone the owner said is finished, the date in its text: open and still current until the next one is set, then closed |
| `idea` | An owner's "note to self" idea for later (rules.md, "Note to self is an idea for later"): on no map, no triage label, not worked on until the owner picks it up |
| `power-test:after-merge` | Its change is in, or may go in, with a line the owner let in that can only be seen after the merge (power-test.md): stays open until that line has its yes. `powertest.py` puts it on and takes it off |

A `spec` issue is never a ticket itself, so it carries no triage label. What can start now is every open ticket with no open blocker and no assignee, the current Milestone's first (`tools/brain/frontier.py`); a spec is built as one.
