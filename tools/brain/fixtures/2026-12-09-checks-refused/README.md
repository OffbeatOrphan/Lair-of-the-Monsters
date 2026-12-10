GitHub's answers on 2026-12-09 (gh 2.106.0) to the agents' fine-grained key, which cannot be given `checks=read` (#810).

- `pr-715-view.err`: what `gh pr view 715 --json baseRefName,headRefName,headRefOid,isDraft,mergeable,state,statusCheckRollup` (prwatch.py's fields) printed on stderr, exit 1, nothing on stdout. PR #715 has check runs.
- `pr-715-without-checks.json`: the same read without `statusCheckRollup`, exit 0.
- `board-pull-requests.json`: the status board's GraphQL read (`board_asks.PRS`), exit 1 with data beside errors: each open PR's last commit with its `statusCheckRollup` and `checkSuites`, and the `errors` as GitHub gave them. Every PR has a suite the key may not read (null); only #715 has check results (a rollup). Its other fields are left out.
