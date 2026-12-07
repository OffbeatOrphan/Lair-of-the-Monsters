# The reviewer's brief

Every review of a KaijuFlow change starts from this page. A wrong line here is fixed here, never in a copy. The reviewer reads the first part; the second is the lead's.

## For the reviewer

You have not seen the builder's reasoning: read the code before its report. Do **only your axis**, yourself, starting no other agents: the skill `mattpocock-skills:code-review` ("Spawn both sub-agents" in it) says what each axis reports; Standards uses its smell baseline.

- **The change:** `git diff origin/<base>...<branch>`, commits `git log origin/<base>..<branch> --oneline`. Read-only: edit, commit and push nothing, no live step, nothing outside your report's folder.
- **Spec axis:** the ticket with its comments (`gh issue view <n> --json title,body,comments`; the owner's decisions there win over its text), its spec, and the builder's brief. Try to break the promise that matters most: a concrete input or state that gives a wrong result.
- **Standards axis:** the rules below that fit the change, the ADRs whose file names in `docs/adr/` touch it, and for a page `docs/agents/ui-design-check.md`. `rules.md`, `GLOSSARY.md` and `docs/agents/testing.md` are looked up, never read through, also where the skill says to read the standards.
  - A rule, by its name: `sed -n "/^### <name>/,/^##/p" tools/brain/docs/rules.md`. A word: `grep -A2 -i '^\*\*<word>' GLOSSARY.md`. A test world or a fake: `grep -i '<word>' docs/agents/testing.md`.
  - Every change: [A test reaches the caller](../../tools/brain/docs/rules.md#a-test-reaches-the-caller), [Words and ADRs](../../tools/brain/docs/rules.md#words-and-adrs), [One home per rule](../../tools/brain/docs/rules.md#one-home-per-rule), [Secrets stay out of both repos](../../tools/brain/docs/rules.md#secrets-stay-out-of-both-repos), [Only the owner sets the owner's numbers](../../tools/brain/docs/rules.md#only-the-owner-sets-the-owners-numbers); no mutation commits ([A builder's DONE is pushed and checked](../../tools/brain/docs/rules.md#a-builders-done-is-pushed-and-checked)).
  - Startup or background work: [KaijuFlow is tested in a check's order](../../tools/brain/docs/rules.md#kaijuflow-is-tested-in-a-checks-order). The mistakes behind this one and the first: `docs/agents/review-standards.md`.
  - Where the change touches it: [Bytes are compared with assertBytes](../../tools/brain/docs/rules.md#bytes-are-compared-with-assertbytes), [One list of check kinds](../../tools/brain/docs/rules.md#one-list-of-check-kinds), [A GLOSSARY entry for unbuilt behaviour names its ticket](../../tools/brain/docs/rules.md#a-glossary-entry-for-unbuilt-behaviour-names-its-ticket), [Owner-only tuning stays out of the release UI](../../tools/brain/docs/rules.md#owner-only-tuning-stays-out-of-the-release-ui), [Names are searched in Latin letters only](../../tools/brain/docs/rules.md#names-are-searched-in-latin-letters-only).
- **Running tests, if it helps:** one brain test file with `python3 -I -m unittest discover -s tools/brain -p 'test_<name>.py'`, one unit test file with `node --import tsx --test tests/unit/<name>.test.ts`, all of them with `kf-suite-lock "npm run check"`. This repo has no other test tool. Not while the builder works in the same worktree: the runs rebuild `dist/`.
- **Each finding:** file:line, the case that goes wrong, severity (bug / gap / nit), worst first. Only what you checked; a finding is a lead, not a verdict. Say plainly when there is nothing.
- **The report opens with a summary of at most 15 lines**, above any `##` heading: one line per finding (severity, file:line, what goes wrong), worst first; with more than 14, the last line says how many are left out. The lead's wait prints only that, the last line and the path. Each finding's case follows under `## Findings`, for the agent that repairs it. What the owner should know or answer goes under `## For the owner`: the lead is given it whole and tells them.
- **Reading repairs:** only the new commits. Does each repair fix its finding, does its test fail without it, and what did it break?

Keep `<report>-progress.md` beside your report. The report's last line, once finished, with nothing after it: `DONE review-<axis>`.

## For the lead: which review, and who

1. **Once per piece of work, at its end, as Matt Pocock's skills do it** (owner, 2026-12-06: "do what matt does from now on"; it replaces #595's pick 2): a ticket built by itself gets one review when it is built (`implement`), a spec's build one review of the whole integration branch, not one per ticket (`implement-spec`). How it runs: [Code review is Matt Pocock's](../../tools/brain/docs/rules.md#code-review-is-matt-pococks), two fresh agents on Opus high that have not seen the build, one per axis. In the change's own worktree:
   ``kf-agent rev<n>-spec --job review --cwd <worktree> --ticket <n> 'Follow docs/agents/review-brief.md. Axis: Spec. Change: ticket #<n>, branch <branch>, base main. Report: <notes folder>/review-spec.md. Its last line is `DONE review-spec`.'`` and the same for `standards` (single quotes: in double ones the shell runs what is in backticks). Name what must never go wrong in this change, if you know it.
2. **The builder repairs what holds**, a red test first, and commits it on top (`docs/agents/builder-brief.md`); a spec's build gives all the findings to one fresh agent. It reads the full reports itself: you read only their summaries and give it the paths. Then it merges on green: no second look at the repairs.
3. **The longer review, the skill `second-review`, and a look at the repairs** run only when the owner asks.
