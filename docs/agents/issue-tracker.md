# Issue tracker: GitHub

Issues and specs for this repo live as GitHub issues. Use the `gh` CLI for all operations.

## `gh` on this machine

gh is GitHub's own build (2.106.0 since 2026-12-02, apt source `cli.github.com/packages`), not Ubuntu's 2.46: `gh issue view <n>` with or without `--json` or `--comments`, `gh pr edit`, `gh issue create --parent` and `gh issue edit --add-blocked-by` all work. A PR's CI is read by `tools/brain/prwatch.py <n>` (below).

## Conventions

- **Create an issue**: `gh issue create --title "..." --body "..."`. Use a heredoc for multi-line bodies.
- **Read an issue**: `gh issue view <number> --json number,title,body,labels,comments`.
- **List issues**: `gh issue list --state open --limit 500 --json number,title --jq '.[] | "#\(.number) \(.title)"'`, with `--label`, `--state` or `--search "<words>"` to narrow it. Numbers and titles only: then read the few you need, one by one (**Read an issue**).
- **Make an issue a sub-issue of a parent**: `gh issue create --parent <parent> ...` (or `gh issue edit <child> --parent <parent>`). Without sub-issues, put `Part of #<parent>` at the top of the child body.
- **Comment on an issue**: `gh issue comment <number> --body "..."`
- **Apply / remove labels**: `gh issue edit <number> --add-label "..."` / `--remove-label "..."`
- **Close**: `gh issue close <number> --comment "..."`
- **The rules for tickets, PRs and merging** are in `tools/brain/docs/rules.md`, their one home: [Ticket first, order in the tracker](../../tools/brain/docs/rules.md#ticket-first-order-in-the-tracker), [One home per rule](../../tools/brain/docs/rules.md#one-home-per-rule), [Check before claiming](../../tools/brain/docs/rules.md#check-before-claiming), [Every pushed PR is watched, and plan PRs merge on green](../../tools/brain/docs/rules.md#every-pushed-pr-is-watched-and-plan-prs-merge-on-green), [Close when done](../../tools/brain/docs/rules.md#close-when-done). The steps they take:
- **Order**: record an order as a blocked-by link (see **Blocking**); `tools/brain/frontier.py` leaves out a ticket that still waits.
- **Watch a PR**: right after pushing, start `python3 -I tools/brain/prwatch.py <n>` (or `prwatch.py --queue <n1> <n2> ...` when landing multiple ready PRs in order) in a **detached/daemon** terminal (`IsDaemon: true` or Paseo terminal) so incoming user chat messages never kill active watchers, from a checkout of the PR's branch or with `--sha <pushed commit>`: it judges only that commit, since GitHub can show the old head for a few seconds after a push (#392). Using `--queue` avoids redundant branch-update CI re-runs by updating each PR only once the one ahead of it merges.
  - **It does the next step itself** (#1180): it brings the branch up to date with main, has the live check played on the ThinkPad (RUNBOOK.md, "The waiting batch") and merges the commit that was GREEN. Don't update, check or merge such a PR by hand, and don't ask the owner about it. Its last line says what came of it, what is next when it stopped, and what else the owner must know (the everyday app stopped, or perhaps; notes that did not reach GitHub; a title not played): tell the owner all of it, after a merge too. "It is not known whether" it was merged: run the `gh pr view` line it gives before you say either. Stopped by the shell, or no clear answer? Start it again; that is safe.
  - **Pull the branch before your next push**: the watcher may have brought main into it.
  - **A PR stays a draft until it is built and had the review [review-brief.md](review-brief.md) asks for**, with its findings repaired. The watcher says a draft's verdict and leaves it alone. Then: `gh pr ready <n>`, and start the watcher again.
  - **After a live check** its last line names the check's folder: steps 1, 2 and 4 of [RUNBOOK.md](../../tools/brain/RUNBOOK.md), "A quick check", are yours for it, after a pass too.
  - **What it says on the way**: `GREEN` once every check on the list of required checks passed ([testing.md](testing.md), "The required checks"); `RED` with the failed checks as soon as one fails; `CONFLICT` as soon as GitHub says it clashes with main (stop and tell the owner); `needs a quick check first` when the tests passed but the PR changes playing, Health check or search code and no passed quick check held its newest commit (#666; every such PR: `prwatch.py --waiting`); `BEHIND` when main has moved since; `CANNOT TELL` when GitHub will not let this key read the PR's check results (#810: never taken as passed; the `--waiting` list names it with that reason). Such a PR that also needs a quick check stays out of the quick check: a push to its branch gives it a head with no check results, and then it reads as any other.
  - **`HELD`**: no agent merges it. One not opened by an approved account from a branch of this repo is left alone; tell the owner. One that changes `.github/workflows/`, `.claude/`, `.agents/`, `.githooks/`, or a `CLAUDE.md` needs the owner's click: the watcher brings it up to date and has its live check played like any other's, and stops there. Its last line says whether a live check was needed and passed; tell the owner that it waits for their click.
  - **`--no-quick-check`**, only for a PR whose quick check the owner waived ([When to check, and who says go](../../tools/brain/docs/rules.md#when-to-check-and-who-says-go)): `prwatch.py <n> --no-quick-check` (or `--queue <n1> <n2> --no-quick-check`) skips only the quick check. The update onto main, the required checks, `HELD`, one PR at a time and `--match-head-commit` all stay, and its lines say the quick check was skipped.
  - **One PR at a time**: the watchers on one machine take turns by themselves ([PRs merge one at a time, and some only by the owner's click](../../tools/brain/docs/rules.md#prs-merge-one-at-a-time-and-some-only-by-the-owners-click)).
  - **Only to wait, look, or inspect a failed log**: `prwatch.py <n> --watch` waits for the verdict, (with `--repo OWNER/REPO` for another repo's, by the checks its `main` requires), `--now` says how far it is, `--fail-log [--lines N]` prints the ANSI-stripped tail (default 80 lines) of every failed Actions job even while sibling shards still run, and none of them modifies the PR: use `--watch`/`--now` for a PR that is not yours to bring in (the guard refuses `gh pr checks`, #683).
  - **Once the repo is private** GitHub runs no tests by itself: `prwatch.py` says `READY` in place of `GREEN` and merges nothing, and the guard refuses direct pushes or merges onto main.
- **Close**: `gh issue close <n> --comment "..."`, the parent too when its last sub-issue closes, but never a Milestone's map.
- **A step of the Road closed**: `python3 -I tools/brain/milestone.py list` shows the Milestone's Done list. Hold each line not met against the proof there is (a check, a log, a test, the owner's own word) and tick what is proved: `milestone.py tick "<line>" --proof "<what proves it>"`. When it says every line is met, ask the owner by name ("Is the Beta finished?"); on their yes, `milestone.py finish "<name>"`. Its leftover tickets stay under its map for the next sort, and no session starts or moves one by itself; only the owner's `/side-quest` takes one out from under that map, when its search offers it under Available, and it starts once they accept it (owner, 2026-12-06: "it would just know automatically to look at what's leftovers from the milestone and find things that can be uh fit in").
- **A problem found on the way** (a Diagnosis ticket, a failed check, a bug someone hits) gets its ticket off the Road (Diagnosis files its own there). The lead then holds it against the Done list (`milestone.py list`). It is **Critical** only when a check, a log or a test proves that it stops a line from being met; taste never counts, and in doubt it is not.
  - **Critical:** `gh issue comment <n> --body "Critical: it breaks \"<line>\". Proof: <what proves it>"`, then `gh issue edit <n> --parent <the Milestone's map>` and its blocked-by links. Was that line ticked? `milestone.py untick "<line>"`. That it goes on the Road is told, not asked; **its fix waits for the owner's go** (owner, 2026-12-06: "tell me the problem right away right? make sure we can talk about it before i say go"): `gh issue edit <n> --remove-label ready-for-agent --add-label ready-for-human`, so no session starts it and the board says it needs them. Tell the owner at once, in plain words: the problem, the line it breaks, the proof, what you suggest. Talk it over; other work carries on. On their go, say so on the ticket with the date, in plain words, and swap the labels back.
  - **Not Critical:** label it `side-quest` when it is small and clashes with nothing on the Road; else it stays for later. When it breaks the everyday Codename: Kaiju (titles won't play, settings lost, a password leaks), also label it `bug` and tell the owner once, who says whether it goes before the rest.
  - **No Done list yet, or a finished Milestone:** nothing is Critical; the next sort takes it.
- **A change to an approved Done list or Road:** [Only the owner sets the Milestone](../../tools/brain/docs/rules.md#only-the-owner-sets-the-milestone).

Infer the repo from `git remote -v`; `gh` does this automatically when run inside a clone.

## Pull requests as a triage surface

**PRs as a request surface: no.** _(Set to `yes` if this repo treats external PRs as feature requests; `/triage` reads this flag.)_

When set to `yes`, PRs run through the same labels and states as issues, using the `gh pr` equivalents:

- **Read a PR**: `gh pr view <number> --comments` and `gh pr diff <number>` for the diff.
- **Edit a PR body**: `gh pr edit <n> --body-file <file>`.
- **List external PRs for triage**: `gh api --paginate 'repos/{owner}/{repo}/pulls?state=open' --jq '.[] | select(.author_association | IN("OWNER","MEMBER","COLLABORATOR") | not) | {number, title, author: .user.login, author_association, labels: [.labels[].name]}'`.
- **Comment / label / close**: `gh pr comment`, `gh pr close`; labels via `gh pr edit <n> --add-label`.

GitHub shares one number space across issues and PRs, so a bare `#42` may be either: resolve with `gh pr view 42` and fall back to `gh issue view 42`.

## When a skill says "publish to the issue tracker"

Create a GitHub issue.

## When a skill says "fetch the relevant ticket"

Read it as in **Read an issue** above.

## Wayfinding operations

Used by `/wayfinder`. The **map** is a single issue with **child** issues as tickets.

- **Map**: a single issue labelled `spec` (`docs/agents/triage-labels.md`), holding the spec as its body; this repo's maps are the Milestones' (made by `tools/brain/milestone.py` once the owner said yes to a plan in `/milestone`; one is `milestone:current`), and the questions of a plan too big for one sitting ("Questions for <name>", closed when its plan is settled). **Work off the Road has no map** (the owner, 2026-12-17, #1023): its tickets have no parent, or a spec of their own, and `frontier.py` lists every one that can start. The old maps #183 and #646 are closed; tickets still hang under them, which changes nothing. GitHub takes at most 100 sub-issues under one issue; `frontier.py` warns at 95. `gh issue create --label spec`.
- **Child ticket**: an issue linked to the map as a GitHub sub-issue (see **Make an issue a sub-issue of a parent**). Where sub-issues aren't enabled, add the child to a task list in the map body and put `Part of #<map>` at the top of the child body. Labels: `wayfinder:<type>` (`research`/`prototype`/`grilling`/`task`). Once claimed, the ticket is assigned to the driving dev.
- **Blocking**: GitHub's **native issue dependencies**, the canonical, UI-visible representation. Add an edge with `gh api --method POST repos/<owner>/<repo>/issues/<child>/dependencies/blocked_by -F issue_id=<blocker-db-id>`, where `<blocker-db-id>` is the blocker's numeric **database id** (`gh api repos/<owner>/<repo>/issues/<n> --jq .id`, _not_ the `#number` or `node_id`). GitHub reports `issue_dependencies_summary.blocked_by` (open blockers only, the live gate). Where dependencies aren't available, fall back to a `Blocked by: #<n>, #<n>` line at the top of the child body. Where they are, the body holds no blocker list; `tools/brain/frontier.py` warns about one. A ticket is unblocked when every blocker is closed.
- **Frontier query**: list the map's open children (`gh issue list --state open`, scoped to the map's sub-issues / task list), drop any with an open blocker (`issue_dependencies_summary.blocked_by > 0`, or an open issue in the `Blocked by` line) or an assignee; first in map order wins.
- **Claim**: `gh issue edit <n> --add-assignee @me`, the session's first write.
- **Resolve**: `gh issue comment <n> --body "<answer>"`, then `gh issue close <n>`, then append a context pointer (gist + link) to the map's Decisions-so-far.
