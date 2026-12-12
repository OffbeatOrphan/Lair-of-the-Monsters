# Power Test

How every change of Codename: Kaiju is planned, tested and shown to the owner, so that they can see a test looked for the right thing without reading the code (#885). The tools hold it: `kf-agent` starts no builder, and `prwatch.py`, `kf-merge` and the guard let nothing in, while something is missing. They say what. What is missing is worked out by `tools/brain/powertest.py`; nobody writes "ready" anywhere.

**Needs no list:** only notes and proof records (`only_notes()` in `powertest.py` is the one list of them), and what was opened while Power Test was off; that goes in marked "without Power Test". Only the owner turns it on or off, with `/powertest`. A tool that refuses wrongly: tell the lead, who tells the owner. Never look for a way around it.

## The order

1. **The list.** The lead runs `powertest.py new <ticket>` in the change's worktree and writes "what you should see when it works", in lines that can be checked. The lead does not ask or answer the questions.
2. **The rounds.** The Questioner asks of each line, the Answerer answers and makes the lines clearer. At most three rounds, stopping at the first that finds nothing new. The last one asks what can be dropped or made simpler. Just a bug (a fix that adds no new rule or choice): one round by one new agent, `kind = "bug"` and the one line why.
3. **The tests in words**, as few as cover every line, with what proves each line and the words its log must hold (`find`). All of it stands in `list.toml` before any run.
4. **The owner's yes**, in their window: `ask-yes`. They type a change instead: one more round about it (`add ... round`), then ask again; the window shows only what changed. Just a bug needs no yes, unless a reviewer says it is none.
5. **The Tester** makes the tests and sees them fail, then **the builder** builds until they pass, then **the reviewer** looks.
6. **The whole test runs**, and each line gets `yes`, `no` or `not checked`. A no: the builder fixes the code and the whole test runs again. Not checked: the Tester makes a test that can see it. After three tries, or for a line that can only be seen after the merge (`after_merge`), the owner may let it in: `let-in`.
7. **Ready, and the merge.** `prwatch.py` also says what the page still lacks; that refuses nothing. The results go to the owner and the ticket: `results`. A line left for after the merge keeps its ticket open, with the label `power-test:after-merge`, until its yes: `after-merge`.

**The build's page** on claude.ai, where the owner follows all of this: made before the building starts, and sent to after every step. How: [power-page.md](power-page.md).

## The commands

`python3 -I tools/brain/powertest.py <command>`, in the change's worktree (or with `--branch <name>`):

| Command | What it does |
|---|---|
| `new <ticket>` | An empty list, `~/kaijuflow-notes/builds/<ticket>/<branch>/list.toml`; what each part means stands in it |
| `missing start\|ask-yes\|ready <ticket>` | What is still missing |
| `ask-yes <ticket>`, `let-in <ticket> <line>` | The owner's window. It can wait for hours: run it in the background, and tell the owner in the chat when there was no answer |
| `add <ticket> <event> '<JSON>'` | One event into the record. Who wrote it is taken from how the agent was started |
| `results <ticket>`, `after-merge <ticket>` | The results in words; what still waits after the merge |

| Event | Its JSON |
|---|---|
| `said` | `{"who": "Questioner", "round": 1, "line": "L1", "words": "..."}`: each message as it was said, never tidied afterwards |
| `round` | `{"round": 1, "changed": "..."}` |
| `started` | `{}`: the builder, before its first change |
| `tests-made` | `{"commit": "HEAD", "tests": ["T1"]}`: the Tester only |
| `fail-seen` | `{"test": "T1", "commit": "HEAD", "how": "before", "saw": "..."}`; `taken-out` with the promised thing taken out again; `record` for an earlier fail of a live test in our records |
| `review-said` | `{"about": "fail", "test": "T1", "answer": "yes", "words": "..."}` or `{"about": "bug", "answer": "no", "words": "..."}`: a reviewer only |
| `run`, `run-end` | `{"run": 1, "commit": "HEAD"}` when it begins; `{"run": 1, "how": "passed", "why": "", "changed": ""}` (`failed`, `cut off`: `why` is what stopped it, `changed` what was changed since the run before) |
| `result` | `{"run": 1, "line": "L1", "answer": "yes", "wanted": "...", "got": "...", "proof": {"file": "test.log", "words": "..."}}`: the file lies in `runs/1/` beside the list |

**A yes counts only when** the run passed from start to end, on a version that holds the change's newest commit, the list said before the run what proves the line, and every `find` of that line stands in the proof's log, in a line that is not of a skipped or failed test (a line that only announces a test, as Node's `# Subtest:`, proves nothing). Every run stays in the record.

Where an event takes only certain words (`answer`, `about`, `how`), they are written just so: `add` refuses any other and names them. A merge is given no message of its own (`--subject`, `--body`).

## What each agent is told

Start each with `kf-agent` and its job; give it the owner's request, the list and its part below.

**The Questioner** (`--job read`). For each line: how could this look true and still be broken? Say how it would happen, step by step, not only that a test may be wrong. Write each question down as `said`. When you find nothing, say what you looked at. In the last round ask instead: what can be dropped or made simpler without letting a real problem through? At the end hand over, for each of your lines, a test in words: what to do, and what proves it.

**The Answerer** (`--job read`). Answer each question from the code, or by trying it, and say where you saw it. Where the question holds, make the line clearer or add one; where it does not, say why. Something can't be fixed? Explain why, and the Questioner checks whether that is true. Hand over a test in words for your lines too.

**The Fixer** (`--job read`), for one problem both call impossible to fix. You get the problem and what must be true. First write down your own ways to solve it. Then read the two agents' reasons and look at each: is it true, is it true everywhere, what changes if one thing is different, is there something here already that does it? Hand over the best solution you found, step by step, with what it costs and what it leaves open.

**The Improver** (`--job read`). You get the problem, when it is solved, a solution another agent suggests, and facts with where to check each.
1. Say in your own words, step by step, how the solution solves the problem. Where one step does not lead to the next, ask the agent that suggested it; still not clear, then it is a step that does not hold.
2. See each step for yourself, in the code or by trying it, and write down what you saw. Change what does not hold until it does.
3. Write down the finished solution, what you changed and why, what it costs, and beside each step what would show that it works. You changed nothing: say what you checked.
4. Write down what it does not solve, each as a line of its own in the list's `open`.

Its solution goes into the list as one settled line: the others build on it and do not reopen it.

**The Tester** (`--job test`). You make the list's tests and nothing of the code.
1. Look first at what is there: the app's tests, earlier builds' lists and results, the Casebook. Anything useful counts: a part of a test, a stand-in, a title that showed the problem, a way something fooled us before. The list decides what is tested, never the old test. An old test may be added to, never made weaker for what it guards.
2. Write in the test's `words` what you used again, from where, and what is new; or "looked, nothing useful". The owner sees that.
3. After the owner's yes make the tests, commit them on the change's branch, and only then add `tests-made` for that commit.
4. See each fail because what its line promises is missing or broken, and add `fail-seen` with what you saw. "The part is not there yet" is no such fail: then wait for the code, take the promised thing out in a throwaway copy (`git switch --detach`), and see it fail there. The same for a line that stays as it is.
5. A test, or a test file it may lean on, was changed? Look at it, add `tests-made` for the new commit, and see it fail again.
A live test nobody ever saw fail: say so in `never_failed` before the owner's yes. What a test must download stands in `downloads`.

**The builder** (`--job build`, `--job fix`). Add `started`, then build until the tests pass. Do not change a test of the list, a helper or a test file that was there when the Tester finished: think one is wrong, or has to change with your code, then say so, and the Tester looks. Small tests of your own go in files of your own. `missing ready` shows what is left. A fix of a review's findings starts with `--repairs <the review's report>` instead of a list.

**The reviewer** (`--job review`). Read each test of the list and its `fail-seen`: did it fail because what the line promises was missing or broken, or because of something around it? `review-said` about `fail`, for each. The list says "just a bug"? Say whether that is true: a bug is something that does what it should not, and its fix adds no new rule or choice. `review-said` about `bug`. Your no means it needs the owner's yes; your yes holds only for the list as it is then, so look again when it changes.

## Afterwards

A problem found later is held against its build's list: was there a line for it, and a test? Write the miss down in that build's folder.
