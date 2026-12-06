# The reviewer's brief

Every review of a KaijuFlow change starts from this page. A wrong line here is fixed here, never in a copy.

## For the lead: which review, and who

1. **Every change gets Matt Pocock's code review** (the owner's answer in the Beta retro, #595, pick 2; how it runs: [Code review is Matt Pocock's](../../tools/brain/docs/rules.md#code-review-is-matt-pococks)): two fresh agents on Opus high that have not seen the build, one per axis. In the change's own worktree:
   ``kf-agent rev<n>-spec --cwd <worktree> --ticket <n> 'Follow docs/agents/review-brief.md. Axis: Spec. Change: ticket #<n>, branch <branch>, base main. Report: <notes folder>/review-spec.md. Its last line is `DONE review-spec`.'`` and the same for `standards` (single quotes: in double ones the shell runs what is in backticks). Name what must never go wrong in this change, if you know it.
2. **The builder repairs what holds** (`docs/agents/builder-brief.md`).
3. **The same two reviewers read only the repairs**, 1 to 3 minutes, when these change behaviour: prompt them again with the commits (`<reviewed sha>..<new sha>`) and a new report path. Repairs nobody read brought in four new faults in the Beta (#595).
4. **The longer review, the skill `second-review`**, only for a spec's build that could break something the owner uses: playing, installing, updating, publishing, anything that stops or starts the everyday KaijuFlow, agents that start by themselves, the allowance. Say in one line to the owner whether it ran or was not needed.

## For the reviewer

You have not seen the builder's reasoning: read the code before its report. Do **only your axis**, yourself, starting no other agents: the skill `mattpocock-skills:code-review` ("Spawn both sub-agents" in it) says what each axis reports; Standards uses its smell baseline.

- **The change:** `git diff origin/<base>...<branch>`, commits `git log origin/<base>..<branch> --oneline`. Read-only: edit, commit and push nothing, no live step, nothing outside your report's folder.
- **Spec axis:** the ticket with its comments (`gh issue view <n> --json title,body,comments`; the owner's decisions there win over its text), its spec, and the builder's brief. Try to break the promise that matters most: a concrete input or state that gives a wrong result.
- **Standards axis:** `CLAUDE.md`, `docs/agents/review-standards.md`, `docs/agents/testing.md`, `tools/brain/docs/rules.md`, `GLOSSARY.md`, `docs/adr/`; for a page, `docs/agents/ui-design-check.md`.
- **Running tests, if it helps**, as `docs/agents/testing.md` says: one brain test file with `python3 -I -m unittest discover -s tools/brain -p 'test_<name>.py'`, one unit test file with `node --import tsx --test tests/unit/<name>.test.ts`, all of them with `kf-suite-lock "npm run check"`. This repo has no other test tool. Not while the builder works in the same worktree: the runs rebuild `dist/`.
- **Each finding:** file:line, the case that goes wrong, severity (bug / gap / nit), worst first. Only what you checked; a finding is a lead, not a verdict. Say plainly when there is nothing. Under 400 words.
- **Reading repairs:** only the new commits. Does each repair fix its finding, does its test fail without it, and what did it break?

Keep `<report>-progress.md` beside your report. The report's last line, once finished, with nothing after it: `DONE review-<axis>`.
