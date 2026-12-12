# The builder's brief

Every builder of a Codename: Kaiju ticket, and every agent that repairs what a review found, starts from this page. The lead's own brief adds only what is special to the job (ticket, branch, base, worktree, report path, what is settled), and where the two differ, the lead's wins. It names the exact parts to read (a file and its lines, a heading), never "read all of this". A wrong line here is fixed here, never in a copy. `kf-agent` starts a builder with four tools (Bash, Read, Edit, Write); the lead adds `--full` for a job that needs the web, an MCP server or agents of its own.

The lead, another session, reads your pane and report.

**Read this page, your brief and your ticket** with its comments (`gh issue view <n> --json title,body,comments`; the owner's decisions are often there); for a spec's ticket, the spec's "Building it" too; and "The builder" in `docs/agents/power-test.md`, then your list; never change its tests. No other page of this repo is read through unless this one says so, whatever a skill says: search, then read the part you need.

## Look up when you need it

- **A rule**, by its name: `sed -n "/^### <name>/,/^##/p" tools/brain/docs/rules.md`.
  - Every change: [A test reaches the caller](../../tools/brain/docs/rules.md#a-test-reaches-the-caller), [Words and ADRs](../../tools/brain/docs/rules.md#words-and-adrs), [One home per rule](../../tools/brain/docs/rules.md#one-home-per-rule), [Secrets stay out of both repos](../../tools/brain/docs/rules.md#secrets-stay-out-of-both-repos).
  - It runs at startup or in the background: [KaijuFlow is tested in a check's order](../../tools/brain/docs/rules.md#kaijuflow-is-tested-in-a-checks-order).
  - Tests that compare bytes: [Bytes are compared with assertBytes](../../tools/brain/docs/rules.md#bytes-are-compared-with-assertbytes). A flaky test: [A flaky test's fix goes to main at once](../../tools/brain/docs/rules.md#a-flaky-tests-fix-goes-to-main-at-once) (tell the lead).
  - A setting: [Owner-only tuning stays out of the release UI](../../tools/brain/docs/rules.md#owner-only-tuning-stays-out-of-the-release-ui). Search names: [Names are searched in Latin letters only](../../tools/brain/docs/rules.md#names-are-searched-in-latin-letters-only). A check folder: [One list of check kinds](../../tools/brain/docs/rules.md#one-list-of-check-kinds). The GLOSSARY: [A GLOSSARY entry for unbuilt behaviour names its ticket](../../tools/brain/docs/rules.md#a-glossary-entry-for-unbuilt-behaviour-names-its-ticket).
  - A refused command: [After the guard refuses](../../tools/brain/docs/rules.md#after-the-guard-refuses). A download: [Downloads are untrusted](../../tools/brain/docs/rules.md#downloads-are-untrusted).
- **A word:** `grep -A2 -i '^\*\*<word>' GLOSSARY.md`. **A decision:** the file names in `docs/adr/`.
- **A test world, a fake, a runner's error:** `grep -i '<word>' docs/agents/testing.md`.
- **Where code lives:** `grep -i '<word>' docs/kaijuflow/A3_STATIC_ARCHITECTURE.md | cut -c1-300`; its Backend slot row before you touch stream preparation.
- **A page the owner will look at:** `docs/agents/ui-design-check.md`, whole. **A `gh` step:** `docs/agents/issue-tracker.md`.

## Steps

0. From your first step keep `<report>-progress.md` beside your report, updated after each slice: what is done, what is next. A run cut off by the usage limit resumes from it ([Long agents keep a progress file](../../tools/brain/docs/rules.md#long-agents-keep-a-progress-file)).
   Each time you update it, look at your own size, from your worktree's top folder: `cat ~/.claude/projects/*/"$CLAUDE_CODE_SESSION_ID".jsonl | python3 -I -c 'import sys; sys.path.insert(0, "tools/brain"); import ctx_nudge; print(ctx_nudge.context_size("/dev/stdin"))'`. **From 200,000 tokens** start nothing new: finish what you have open, push it, write what is left into the progress file and the report, and stop (`BLOCKED: over 200,000 tokens, <what is left>` when the job isn't done); a fresh agent carries on from there.
1. `git fetch origin`. Your worktree is on your branch; merge the base in when its tip is not in HEAD. `kf-agent` installs a new worktree's packages; if `node_modules` or `ui/node_modules` is missing, run `kf-suite-lock "npm ci && npm --prefix ui ci"`.
2. If your brief names a wip branch, carry on from it (`git log` and `git diff` against yours first): don't rebuild what is there.
3. Build with the skill `mattpocock-skills:tdd`, one red-green slice at a time (no Skill tool: read the file `ls ~/.claude/plugins/cache/*/mattpocock-skills/*/skills/*/tdd/SKILL.md | sort -V | tail -1` names). Where it asks the user, your brief and ticket answer. Each repair of a review's finding starts with a test that fails on today's code. A finding that turns out wrong is said in the report, not "fixed".
4. Commit and push your branch after every green slice. Keep your commits as they are: never squash, never `git reset --soft` onto a ref another worktree's fetch can move, never force-push. Mutation testing runs on a throwaway detached commit (`git switch --detach`), never on your branch. Open a draft PR to main at your first push ("Part of #<n>"): GitHub tests only PRs to main. A spec's ticket too: that PR is only for its tests.
5. Before reporting: merge the base's tip in, run the tests (below) on that commit, and push once all pass. Merge once, even if it moves; name that commit in your report. `git diff origin/<base>...HEAD --stat` lists only your ticket's files. Then run `kf-wait-agent --check`: it prints your DONE line, or what is still missing.
6. **Then report at once. Never wait for GitHub's tests**: no `gh pr checks --watch`, no polling. The lead watches every PR and sends you back if it goes red.

## The tests

The rules: [The test commands](../../tools/brain/docs/rules.md#the-test-commands), [Suites take turns](../../tools/brain/docs/rules.md#suites-take-turns).

- **Only quick tests here; GitHub does the full run on your PR** (#878): the guard refuses `npm run check`, `check:brain` and a whole `test:integration`. Run the test files you touch, lint, and the suites that fit, through the lock: `kf-suite-lock "npm run test:integration -- <suite> ..."`. Live tests stay here, the lead's.
- Each alone on its line; at most a redirect or a pipe to `tail`, `head`, `grep`, `tee` or `cat` may follow. Anything else is no proof of a pass.
- On a clean, committed tree that you leave alone until the run ends ([The test runners' conditions](../../tools/brain/docs/rules.md#the-test-runners-conditions)).
- While you build, one file: `python3 -I -m unittest discover -s tools/brain -p 'test_<name>.py'` or `node --import tsx --test tests/unit/<name>.test.ts`.

## Not allowed, unless your brief says so

- No live step: no check, Drill-down, `brainrun.py preflight`, `testbed.py apply` or `stop`, Docker, sudo, indexer or provider request, nothing on the everyday Codename: Kaiju or in `~/kaijuflow-test`. An outside command's `--help`, or a form that only reads, is fine: a stand-in must copy what the real one does.
- Don't merge PRs, close tickets, edit the handoff note or touch another agent's branch or worktree.
- Never run `kf-now` or `kf-next`: they are the lead's.
- Change nothing outside your worktree and your notes folder; put the exact change under "For the lead" in your report.

A decision the ticket leaves open is not yours to guess: stop with `BLOCKED: <question>`. A number or taste only the owner can settle ([Only the owner sets the owner's numbers](../../tools/brain/docs/rules.md#only-the-owner-sets-the-owners-numbers)) goes under "For the owner" in your report, in plain words, with the careful option built meanwhile if your brief allows it.

## The report

It opens with a summary of at most 15 lines, above any `##` heading: what is built, the test results, and what the lead must know (settings or defaults added, whether the image needs a rebuild). The lead's wait prints only that summary, the last line and the path, so anything the lead must act on is named there; details and "For the lead" follow under their headings. What the owner should know or answer goes under "For the owner": the lead is given it whole and tells them, as your pane closes once merged. Prompted again later? Write the report again. Its last line, and your final message's, is `DONE <branch> <sha>` (the pushed, checked commit) or `BLOCKED: <question>`. Write it only after the push, with nothing after it: `kf-wait-agent` then checks that commit itself ([A builder's DONE is pushed and checked](../../tools/brain/docs/rules.md#a-builders-done-is-pushed-and-checked)).
