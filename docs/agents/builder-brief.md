# The builder's brief

Every builder of a Codename: Kaiju ticket, and every repair agent, starts here. The lead adds only what is special to the job (ticket, branch, base, worktree, report path, what is settled), and where the two differ, the lead's wins. Name exact parts to read, never "read all of this". Fix a wrong line here, never in a copy.

**Read this page, your brief, and your ticket** with its comments (`gh issue view <n> --json title,body,comments`; owner decisions are often there); for a spec's ticket, read the spec's "Building it" too. Search other docs and read only the part you need.

## Look up when you need it

- **A rule**, by its name: `sed -n "/^### <name>/,/^##/p" tools/brain/docs/rules.md`.
  - Every change: [A test reaches the caller](../../tools/brain/docs/rules.md#a-test-reaches-the-caller), [Words and ADRs](../../tools/brain/docs/rules.md#words-and-adrs), [One home per rule](../../tools/brain/docs/rules.md#one-home-per-rule), [Secrets stay out of both repos](../../tools/brain/docs/rules.md#secrets-stay-out-of-both-repos), [One ticket per job, and no open security flaw in public](../../tools/brain/docs/rules.md#one-ticket-per-job-and-no-open-security-flaw-in-public) (any unfixed security gap or scope limitation outside the ticket goes only in the private report under `~/kaijuflow-notes/`, never in commits, ADRs, or public PR text).
  - Lead model choice: [Who writes the code](../../tools/brain/docs/rules.md#who-writes-the-code).
  - Startup or background work: [KaijuFlow is tested in a check's order](../../tools/brain/docs/rules.md#kaijuflow-is-tested-in-a-checks-order).
  - Byte comparisons: [Bytes are compared with assertBytes](../../tools/brain/docs/rules.md#bytes-are-compared-with-assertbytes). Flaky test: [A flaky test's fix goes to main at once](../../tools/brain/docs/rules.md#a-flaky-tests-fix-goes-to-main-at-once) (tell the lead).
  - Settings: [Tuning settings live in the app](../../tools/brain/docs/rules.md#tuning-settings-live-in-the-app). Search names: [Names are searched in Latin letters only](../../tools/brain/docs/rules.md#names-are-searched-in-latin-letters-only). Check folders: [One list of check kinds](../../tools/brain/docs/rules.md#one-list-of-check-kinds). Glossary: [A GLOSSARY entry for unbuilt behaviour names its ticket](../../tools/brain/docs/rules.md#a-glossary-entry-for-unbuilt-behaviour-names-its-ticket).
  - Refused command: [After the guard refuses](../../tools/brain/docs/rules.md#after-the-guard-refuses). Downloads: [Downloads are untrusted](../../tools/brain/docs/rules.md#downloads-are-untrusted).
- **Deleting** a route, config key, migration or UI search item: [Parked Pre-1.0 seams stay intact](../../tools/brain/docs/rules.md#parked-pre-10-seams-stay-intact) first; before pushing, `grep -rn '<name>' tests/integration/ tests/a4/` for every removed name, and find its live callers with `git grep -n '<name>' origin/main`, never from older audit notes.
- **A word:** `grep -A2 -i '^\*\*<word>' GLOSSARY.md`. **A decision:** file names in `docs/adr/`.
- **Test fakes / errors:** `grep -i '<word>' docs/agents/testing.md`; read "A stand-in copies what the real command does" in `docs/agents/testing.md` when writing a fake CLI. **Code map:** `grep -i '<word>' docs/kaijuflow/A3_STATIC_ARCHITECTURE.md | cut -c1-300` (read the Backend slot row before touching stream preparation).
- **Any page the owner sees:** `docs/agents/ui-design-check.md`, whole. **Tracker / `gh`:** `docs/agents/issue-tracker.md`.

## Steps

0. Keep `<report>-progress.md` beside your report from step 1, updated after each slice: done, next ([Long agents keep a progress file](../../tools/brain/docs/rules.md#long-agents-keep-a-progress-file)). Check `python3 -I tools/brain/ctx_nudge.py size`; **from 200,000 tokens** finish and push what is open, report what is left, and stop (`BLOCKED: over 200,000 tokens`).
1. `git fetch origin`. Merge the base into your branch when its tip is not in HEAD. If `node_modules` or `ui/node_modules` is missing, run `npm ci && npm --prefix ui ci`.
2. If your brief names a wip branch, carry on from it (`git log` and `git diff` first).
3. Build red-green one slice at a time using `/home/brain/.agents/skills/tdd/SKILL.md`. Every review repair starts with a test that fails on current code. A finding that turns out wrong is stated in the report, not "fixed".
4. Commit and push after each green slice. Keep commits linear: never squash, never `git reset --soft` onto a moving ref, never force-push. Run mutation checks on a detached commit (`git switch --detach`), never on your branch. Before committing or opening a draft PR, check [One ticket per job, and no open security flaw in public](../../tools/brain/docs/rules.md#one-ticket-per-job-and-no-open-security-flaw-in-public): any unfixed security gap or scope limitation outside the ticket goes only in your private report (`~/kaijuflow-notes/`), never in commits, ADRs, or public PR text. Open a draft PR to `main` at first push ("Part of #<n>"), leaving it draft until built and reviewed. Pull before pushing (the watcher may have updated the branch).
5. Before pushing and reporting: merge base's tip once, run `npm run check:fast` plus the single test files you touched on that commit, verify `git diff origin/<base>...HEAD --stat` holds only your ticket's files, and push. Sync your notes files with `python3 -I tools/brain/notes_push.py "<msg>" <paths...>`.
6. **Report immediately. Never wait for GitHub CI:** the lead watches every PR and sends you back if it goes red.

## The tests

Rules: [The test commands](../../tools/brain/docs/rules.md#the-test-commands), [Suites take turns](../../tools/brain/docs/rules.md#suites-take-turns), [The test runners' conditions](../../tools/brain/docs/rules.md#the-test-runners-conditions).

- **While building, run single test files and `npm run check:fast` in your own worktree on the Dell;** GitHub runs every suite on your draft PR, and the guard refuses `npm run check`, `check:brain` and whole `test:integration`.
- Run each test command alone on its line on a clean, committed tree:
  - `python3 -I -m unittest discover -s tools/brain -p 'test_<name>.py'`
  - `timeout 120 node --import tsx --test --test-force-exit tests/unit/<name>.test.ts`

## Not allowed, unless your brief says so

- No live steps (checks, Drill-downs, `brainrun.py preflight`, `testbed.py apply`/`stop`, Docker, sudo, indexer/provider requests, everyday Codename: Kaiju, or `~/kaijuflow-test`).
- Do not merge PRs, close tickets, edit the handoff note, or touch another agent's branch or worktree.
- Change nothing outside your worktree and notes folder; list external changes under "For the lead".
- Never guess an open ticket decision: stop with `BLOCKED: <question>`. Owner-only numbers/tastes ([Only the owner sets the owner's numbers](../../tools/brain/docs/rules.md#only-the-owner-sets-the-owners-numbers)) go under "For the owner".

## The report

Open with a summary of at most 15 lines above any `##` heading: what was built, test results, settings/defaults added, whether the container image needs a rebuild, and what the lead must act on. Put owner questions under `## For the owner`. End both the report and your final reply with `DONE <branch> <sha>` (pushed commit) or `BLOCKED: <question>` ([A builder's DONE is pushed and checked](../../tools/brain/docs/rules.md#a-builders-done-is-pushed-and-checked)).
