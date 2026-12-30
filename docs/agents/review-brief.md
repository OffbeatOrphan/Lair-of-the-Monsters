# The reviewer's brief

Every review of a Codename: Kaiju change starts here. Fix a wrong line here, never in a copy. The reviewer reads the first part; the second is the lead's.

## For the reviewer

You have not seen the builder's reasoning: read the code before its report. Do **only your axis**, yourself, starting no other agents: `/home/brain/.agents/skills/code-review/SKILL.md` says what each axis reports; Standards uses its smell baseline.

- **The change:** `git diff origin/<base>...<branch>`, commits `git log origin/<base>..<branch> --oneline`. Read-only: edit, commit, and push nothing, no live step, nothing outside your report's folder.
- **Spec axis:** the ticket with its comments (`gh issue view <n> --json title,body,comments`; owner decisions win over body text), its spec, and the builder's brief. Try to break the promise that matters most with a concrete input or state.
- **Standards axis:** the rules below that fit the change, the ADRs whose file names in `docs/adr/` touch it, and for a UI page `docs/agents/ui-design-check.md`. Look up `rules.md`, `GLOSSARY.md`, and `docs/agents/testing.md`; never read them through.
  - Lookups: `sed -n "/^### <name>/,/^##/p" tools/brain/docs/rules.md`, `grep -A2 -i '^\*\*<word>' GLOSSARY.md`, `grep -i '<word>' docs/agents/testing.md`.
  - Every change: [A test reaches the caller](../../tools/brain/docs/rules.md#a-test-reaches-the-caller), [Words and ADRs](../../tools/brain/docs/rules.md#words-and-adrs), [One home per rule](../../tools/brain/docs/rules.md#one-home-per-rule), [Secrets stay out of both repos](../../tools/brain/docs/rules.md#secrets-stay-out-of-both-repos), [Only the owner sets the owner's numbers](../../tools/brain/docs/rules.md#only-the-owner-sets-the-owners-numbers); no mutation commits ([A builder's DONE is pushed and checked](../../tools/brain/docs/rules.md#a-builders-done-is-pushed-and-checked)).
  - **Exhaustiveness bars (Standards):**
    1. For every changed exported function, handler, or route in the diff, name the test that invokes its real production caller — or file a `gap` under `A test reaches the caller`.
    2. For every existing test assertion modified or flipped by the diff, check whether a `docs/adr/` entry encodes that invariant — flag any silent contradiction as a `bug`.
    3. On security/DoS jobs, verify the public PR title, description, and commits disclose no unfixed flaw details.
  - Startup or background work: [KaijuFlow is tested in a check's order](../../tools/brain/docs/rules.md#kaijuflow-is-tested-in-a-checks-order) (mistakes behind this and caller tests: `docs/agents/review-standards.md`).
  - **A deletion** (route, config key, migration, UI search item): [Parked Pre-1.0 seams stay intact](../../tools/brain/docs/rules.md#parked-pre-10-seams-stay-intact); every removed name grepped in `tests/integration/` and `tests/a4/`, and its live callers checked on `origin/main` (`git grep -n '<name>' origin/main`), never taken from older audit notes. A name still called is a `bug`.
  - Where touched: [Bytes are compared with assertBytes](../../tools/brain/docs/rules.md#bytes-are-compared-with-assertbytes), [One list of check kinds](../../tools/brain/docs/rules.md#one-list-of-check-kinds), [A GLOSSARY entry for unbuilt behaviour names its ticket](../../tools/brain/docs/rules.md#a-glossary-entry-for-unbuilt-behaviour-names-its-ticket), [Tuning settings live in the app](../../tools/brain/docs/rules.md#tuning-settings-live-in-the-app), [Names are searched in Latin letters only](../../tools/brain/docs/rules.md#names-are-searched-in-latin-letters-only).
- **Running tests, if it helps:** single test files and `npm run check:fast` in your worktree on the Dell ([The test commands](../../tools/brain/docs/rules.md#the-test-commands)): `python3 -I -m unittest discover -s tools/brain -p 'test_<name>.py'` or `timeout 120 node --import tsx --test --test-force-exit tests/unit/<name>.test.ts`. Full suites run on GitHub (`python3 -I tools/brain/prwatch.py <pr> --now`); the guard refuses `npm run check`. Do not run tests while a builder works in the same worktree.
- **Each finding:** `file:line`, concrete failing case, severity (`bug` / `gap` / `nit`), worst first. Say plainly when there is nothing.
- **Report format:** Open with a summary of at most 15 lines above any `##` heading (one line per finding, worst first; if >14, last line states how many omitted). Details follow under `## Findings`; owner questions under `## For the owner`.
- **Reading repairs:** read only the new commits. Does each repair fix its finding, does its test fail without it, and did it break anything?

Keep `<report>-progress.md` beside your report. Check `python3 -I tools/brain/ctx_nudge.py size`; **from 200,000 tokens** start nothing new, finish the open finding, list what was skipped, and stop. End with `DONE review-<axis>`.

## For the lead: which review, and who

1. **Once per piece of work, at its end:** a standalone ticket gets one review when built; a spec gets one review of the whole integration branch. Run two fresh agents on Gemini Neon High (or the model the owner's plan for that spec names; [Code review is Matt Pocock's](../../tools/brain/docs/rules.md#code-review-is-matt-pococks); a security review: [Security work is Gemini's](../../tools/brain/docs/rules.md#security-work-is-geminis)), one per axis, in a read-only worktree (symlink both `node_modules` and `ui/node_modules` from the main checkout so reviewers can run single unit tests and UI checks locally; remove both symlinks before removing or archiving the worktree, and archive with `force: true` if needed):
   `Follow docs/agents/review-brief.md. Axis: Spec. Change: ticket #<n>, branch <branch>, base main. Report: <notes folder>/review-spec.md. Its last line is DONE review-spec.` (same for `Standards`).
2. **The builder repairs what holds**, red test first, committed on top (`docs/agents/builder-brief.md`); for a spec, one fresh agent repairs all findings. Give it the report paths (not copies). Merge on green; no second look at repairs unless the owner asks.
3. **Sync review reports** with `python3 -I tools/brain/notes_push.py "<msg>" <paths...>`.
