# Earlier history of amended rules

Prior `Before:` and `Earlier:` clauses moved out of [docs/rules.md](../docs/rules.md) to keep the active rules file lean. Every active rule and its current Why remain in `docs/rules.md`.

### Suites take turns

Before: #279's and #286's build plans (parallel builders' suites and builds load the machine a check measures on).

### When to check, and who says go

Before: a diagnosing agent had finished all it could and stood waiting, with four asks for indexer searches open on one Case log (owner, 2026-12-18; Case log `nothing-to-play-indexer-page-1ee0d82c`, #882). Before: "Uh go with your recommendations for both." (owner, 2026-12-06, asked to have this rule say, as a srule, that a quick check asks them first each time the everyday KaijuFlow has to stop for it, and that any change in `src/` needs a passed quick check before it goes in; #664). Before: "Diagnosing agents may run Stand-in replays and drill-downs without asking; it keeps diagnosis moving and drill-downs already have a standing go." (owner, 2026-12-02; Case log `regeneration-first-byte-b1ab7eb0`, #462); ADR 0010 (owner, 2026-11-24); the owner's "yes" to the standing go (#268); a check spends real indexer requests.

### The test commands

Before: builders ran single test files on the ThinkPad and never on the Dell, in their own worktree of the ThinkPad's clone, since the ThinkPad has the app's current version, Ethernet, more memory and is always on its charger (owner, 2026-12-18, after the Device profiles build #1054). Before: decided by the owner on 2026-12-13 (#1019): builders test on GitHub — only single test files on the Dell while building, and every suite run is the draft pull request's. Earlier: decided by the owner on 2026-12-11 (#878) to block local full runs (`npm run check`, `check:brain`, whole `test:integration`); the one full run on GitHub is the owner's decision of 2026-12-06 (#514), and the checks kept in a list in the repo that of 2026-12-13 (#933, #939), main without a lock on GitHub until 2026-12-20; a change once broke two A4 cases that only its pull request's tests caught (#343).

### Tuning settings live in the app

Before, the rule kept owner-only tuning in dev: "I think what we want right now for the beta version is to make sure that just everything plays correctly, regardless of time" ... "Maybe just different things for the dev option, but prioritize playing no fails" (owner, 2026-11-30, settings UI grilling).

### Code review is Matt Pocock's

Before: "For number 1, let's not go that far. Let's just say that the S rule, is that it always uses map pocock skills code review and not the built-in one." and "For number 1, use it on high, Opus high, unless I specify otherwise." (owner, 2026-12-02, the retro of #394: the handoff note said "the `code-review` skill", so the session started the built-in one).

### Who writes the code

Before, Claude did all the coding and Gemini only read (owner, 2026-12-06).

### Ticket first, order in the tracker

Before: "when I say critical I mean that it breaks the way the milestone would function not just something I like or don't like or how would I decide because I right I don't want it to go on forever" and "I'd like to change the milestone to something else" (owner, 2026-12-06, the grilling of #647: the map changes with the Milestone, so the rule names none). Before: "yes to all except don't delete the old docs archive them somewhere and make note, on 9 okay" (owner, 2026-12-03), the yes to question 1 of the sort of open work (`~/kaijuflow-notes/wayfinder-beta/sort-2026-12-03.md`): the board draws the Road from #484's sub-issues and showed no open Road step while every ticket sat under #183. Before that: an order agreed only in chat is lost, and `frontier.py` reads only the tracker.

### Every pushed PR is watched, and plan PRs merge on green

Before, only for PRs a plan names: "if its not a fail why say it", then "can we make that permanent" (owner, 2026-12-06, #683: `gh pr checks` ends in an error while a check still runs); "make sure it knows when things are ready to merge i had to ask" (owner, 2026-11-23); "dont even wait for me to say go to merge just do it if green and part of plan" (owner, 2026-11-20); on 2026-12-02, in a GitHub outage, `gh api .../actions/runs?head_sha=...` showed 0 runs while the PR's check runs had passed, and PR #394 was closed and reopened for nothing (retro of #394).

### Close when done

Before: written in issue-tracker.md without its incident; an open ticket whose work is done stays on the frontier (`frontier.py`).

### Only the owner sets the Milestone

Before: "No, you don't get to change the milestone. I'm the one who has to do that explicitly." (owner, 2026-12-02, after a session labelled map #484 as the current milestone while writing spec #501; the label was taken off).

### Secrets stay out of both repos

Before: the check folders are pushed to GitHub (#114).

### Resuming a session

Before: the written records carry the work from one session to the next.

### The handoff note holds state only

Before: "update any old rules yes srule" (owner, 2026-12-06), for the split of the note: "why not do all 4?" (owner, 2026-12-03; a fresh session started near 75k tokens, partly because every lead read every other lead's section, 93 lines, about 9k tokens). Before: "save everything I need to save to resume everything in the handoff note for each new session until they done"; "YES SRULE UNTIL THEY COMPLETE" (owner, 2026-12-02: a pause until the allowance reset found a fix commit never pushed (#416) and a builder's edits uncommitted (#354)). Earlier: #117; a note pushed after every merge lets a stopped session resume (#279); rules kept in the note went stale beside this file (spec #298 story 45).

### Fresh sessions at stopping points

Before: "if we have slow context and we're able to do sessions longer then yeah switching less often makes sense as long as maybe you can do some type of smart compact hook", then "update any old rules yes srule" (owner, 2026-12-06: "we're using so much just going to new sessions"). Before: "i want it to give me logical places it clears and starts a new session automatically"; "i dont want to have to type or hit enter" (owner, 2026-11-23).

### Alerts and questions

Before, for grillings alone: "I want to talk here in one long voice to text"; "12, yes. Every grilling questions in chat." (owner, 2026-12-02, the Wayfinder's grilling). On alerts: "Sending me alerts for the voice about Wayfinder questions", then "No voice when I'm here" (owner, 2026-12-02, during the Wayfinder's grilling); before that, the owner may be away from the screen (#183).

### Finished agents' panes close at once

Before, the same day, with one to read left open under a red line: "I think it should close the agents not 30 minutes but immediately uh after it's merged and everything saved and whatever it doesn't need them anymore. Um unless it needs me to read something. And if it does need me to read something, it should ad alert me or make a red thing or something." and "I'm tired of always having to wonder w if agents can be closed or not." (owner, 2026-12-06, with 20 helpers open and 2 working; then "Yeah, S rule, yes."). Before, 30 minutes after the merge: "yes to all srule" (owner, 2026-12-06, asked whether a helper's window should close 30 minutes after its work is merged; #663). Before, at the handoff: "it was okay that they closed, because sometimes I don't ever know whether if a pane can be closed or not, and I always have to ask, and it has to figure it out. But it was closing so fast that I didn't have a chance to read it" and "yeah, I guess we can go with A for now. I can always change that in the future." (owner, 2026-12-02, the retro of #394).
