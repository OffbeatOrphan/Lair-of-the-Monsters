"""Wait for a pull request's CI and say once whether it is ready to merge (#231).

    python3 -I tools/brain/prwatch.py <pr> [--sha COMMIT] [--interval S] [--timeout S]
    python3 -I tools/brain/prwatch.py <pr> --watch [the same]       waits for the verdict and never acts
    python3 -I tools/brain/prwatch.py <pr> --now [--sha COMMIT]     one look, one line, no waiting
    python3 -I tools/brain/prwatch.py <pr> --repo OWNER/REPO [--watch | --now | --fail-log] [the same]
                                                                    read-only watch of another repo's PR (#1280); never updates, checks or merges
    python3 -I tools/brain/prwatch.py <pr> --fail-log [--sha COMMIT] [--lines N]
                                                                    ANSI-stripped tail (default 80 lines) of every failed Actions job
    python3 -I tools/brain/prwatch.py --waiting                     every open PR of the owner's or an approved account's own that needs a quick check first (#666)
    python3 -I tools/brain/prwatch.py <pr> --no-quick-check         (or `--queue ... --no-quick-check`) only when the owner waived the quick check

`--no-quick-check` (#1246) skips only the quick check gate (needscheck.py, the ThinkPad): the PR is still brought up to date with main, every
required check must pass, HELD still waits for the owner's click and merges still go one at a time at the commit judged; its GREEN or
READY ends "(quick check skipped: --no-quick-check)".

After its verdict the plain command does the next step itself (#1180, landing.py): it brings a finished PR of the owner's or an
approved account's own up to date with main, has its live check played on the ThinkPad and merges it; its last line says in one
plain sentence what came of it, and landing.py says which exit code that gives.
`--watch`, `--now`, `--fail-log` and `--waiting` only read: to wait for another agent's PR, use `--watch`. Start it with the shell's longest time (2 hours): a live check can take that long.

Run it with the shell's background mode: it prints one line at once (how many checks, how many still running, the head
commit), then polls every --interval seconds (default 5) and exits on the first final state with one line:

    PR #230 GREEN at b025f27              exit 0: every check passed (a draft says "(draft)": not mergeable yet)
    PR #230 RED at b025f27: a4-isolated   exit 1: the checks that failed, said as soon as one fails (with
                                          "(n checks still running)" when the others have not finished)
    PR #230 TIMEOUT at b025f27: ...       exit 3: still running after --timeout seconds (default 1800)
    PR #230 CONFLICT at b025f27: ...      exit 4: GitHub says it clashes with its base (main), whatever its checks say; it
                                          starts no checks on such a push, so there is nothing to wait for (#665)

    PR #230 needs a quick check first at b025f27: ...
                                          exit 5: its tests passed, but it changes playing, Health check or search code and
                                          no passed quick check held this commit, or the title it fixes failed with it
                                          (#666; needscheck.py says what counts)
    PR #230 CANNOT TELL at b025f27: this key may not read its check results on GitHub
                                          exit 6: GitHub reads check runs only with `checks=read`, which the agents'
                                          fine-grained key cannot have (#810); never GREEN or READY. In a private repo it
                                          adds that GitHub runs no tests on its pull requests
    PR #230 HELD at b025f27: ...          exit 7: no agent merges it: it is not the owner's or an APPROVED account's own, from a
                                          branch of this repo, or it changes a path in OWNERS_CLICK and waits for the owner's click
    PR #230 BEHIND at b025f27: ...        exit 8: its tests passed, but on an older main; the plain command brings it up to date

HELD and BEHIND are said of open PRs only. They are the watcher's side of rules.md, "PRs merge one at a time, and some only by
the owner's click"; the hard wall is main's lock on GitHub. A PR's title, description and comments are never read here.

"Every check" is every one main's copy of `.github/required-checks.txt` names for a PR to main (read once; main's
lock on GitHub holds the same names, #939), not only those GitHub lists at that moment: it leaves a check out while its job is rerun, which once
gave a GREEN too early (#590). One left out counts as running. An open PR is not GREEN either while GitHub is still working out whether it clashes.

In a private repo (#757) GitHub runs no tests by itself and main has no lock (GitHub drops it there), so there is nothing to wait for but a run someone
started by hand. In place of GREEN, exit 0:

    PR #230 READY at b025f27: the repo is private, so GitHub runs no tests on its pull requests

`--now` says GREEN, RED, CONFLICT, CANNOT TELL, HELD, BEHIND or "needs a quick check first" as above, or "PR #230 STILL RUNNING at b025f27: 2 of 3 checks passed, none failed; waiting for
a4-isolated" with exit 0: Claude Code shows any other exit as an error, as it did `gh pr checks`'s 8 (#683). When
GitHub's head is not the commit asked about, it says NOT JUDGED and names both (exit 0).

It judges only the commit it was told to wait for (#392): GitHub can take seconds to move a PR's head after a push, and
a watch started at once used to say GREEN for the commit before. `--sha COMMIT` (7 or more hex digits) names that
commit; without it, when the local checkout's branch is the PR's head branch, the local `git rev-parse HEAD` is used.
Until the PR's head is that commit it says once that it waits, and TIMEOUT if it never arrives:

    PR #230 TIMEOUT at b025f27: c0ffee1 never became the head after 1800 s

A new push while it waits starts the count again (one line says so). A gh failure is printed and exits 2, so a broken
watch never looks like "still running". It reads `gh pr view <pr> --json` (FIELDS below; when GitHub refuses this key the checks,
again without them), `gh repo view --json isPrivate`, `gh api .../contents/.github/required-checks.txt?ref=main` and, once the tests passed, `gh api .../pulls/<pr>/files`,
`gh pr view <pr> --json author,isCrossRepository`, `gh repo view --json owner` and `gh api .../compare/main...<commit>`.
"""
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import brain_state as kf_state  # noqa: E402
import needscheck  # noqa: E402

FIELDS = 'baseRefName,headRefName,headRefOid,isDraft,mergeable,state,statusCheckRollup'
PASSED = ('SUCCESS', 'NEUTRAL', 'SKIPPED')
REFUSED = 'Resource not accessible by personal access token'  # GitHub, to a key that may not read what was asked
UNREADABLE = 'checksUnreadable'  # in read_pr's answer, for checks the key may not read (#810)
UNREAD = 'this key may not read its check results on GitHub'
REQUIRED = '.github/required-checks.txt'  # the checks a PR to main must pass, as main's lock on GitHub names them (#939)
APPROVED = ('offbeatorphan-bot',)  # accounts besides the repo owner's whose PRs agents act on (#1308)
NO_QUICK = '--no-quick-check'  # the owner waived the quick check: only its gate is skipped (#1246)
SKIPPED = f'(quick check skipped: {NO_QUICK})'  # at the end of a GREEN or READY it gave
OWNERS_CLICK = ('.github/workflows/', '.claude/', '.agents/', '.githooks/', 'CLAUDE.md')  # a PR that changes one of these, in any folder, waits for the owner
FAIL_LOG_LINES = 80
ANSI = re.compile(r'\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])')
JOB_ID = re.compile(r'/actions/runs/\d+/jobs?/(\d+)(?=[/?#]|$)')
REPO_SLUG = re.compile(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')


def extract_repo(argv):
    """Pull `--repo OWNER/REPO` or `-R OWNER/REPO` (also `=` form) from anywhere in `argv`: `(target_repo, rest)`.
    Raises ValueError on a missing, repeated or malformed repo slug."""
    target, rest, i = None, [], 0
    while i < len(argv):
        a = argv[i]
        val = None
        if a in ('--repo', '-R'):
            if i + 1 >= len(argv):
                raise ValueError(f'{a} needs OWNER/REPO')
            val, i = argv[i + 1], i + 2
        elif a.startswith(('--repo=', '-R=')):
            val, i = a.split('=', 1)[1], i + 1
        else:
            rest.append(a)
            i += 1
            continue
        if target is not None:
            raise ValueError('only one --repo may be named')
        if not REPO_SLUG.fullmatch(val) or any(part in ('.', '..') for part in val.split('/')):
            raise ValueError(f'invalid --repo: {val!r}')
        target = val
    return target, rest


class GhError(Exception):
    pass


class GitError(Exception):
    pass


def gh(args, cwd=None):
    """stdout of `gh <args>`, run in the folder `cwd`; GhError with gh's message when it fails."""
    try:
        done = subprocess.run(['gh', *args], cwd=cwd, capture_output=True, text=True, errors='replace', timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GhError(kf_state.in_words(e)) from e
    if done.returncode:
        raise GhError((done.stderr or done.stdout).strip() or f'gh exited {done.returncode}')
    return done.stdout


def git(args):
    """stdout of `git <args>` in the current folder, stripped; GitError when it fails (not a checkout, no git)."""
    try:
        done = subprocess.run(['git', *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GitError(kf_state.in_words(e)) from e
    if done.returncode:
        raise GitError((done.stderr or done.stdout).strip() or f'git exited {done.returncode}')
    return done.stdout.strip()


def local_head(branch, run_git):
    """The local HEAD commit when the checkout is on `branch` (the PR's head branch), else None."""
    try:
        return run_git(['rev-parse', 'HEAD']) if branch and run_git(['rev-parse', '--abbrev-ref', 'HEAD']) == branch else None
    except GitError:
        return None


def read_pr(pr, run_gh, target_repo=None):
    """`gh pr view <pr> --json FIELDS`, parsed. GitHub reads check runs only with `checks=read`, which no fine-grained key can
    have (#810): when it refuses them, the PR is read again without them, and the answer says UNREADABLE in their place."""
    repo_args = ['--repo', target_repo] if target_repo else []
    try:
        return json.loads(run_gh(['pr', 'view', str(pr), *repo_args, '--json', FIELDS]))
    except GhError as e:
        if REFUSED not in str(e) or 'statusCheckRollup' not in str(e):
            raise
    fields = ','.join(f for f in FIELDS.split(',') if f != 'statusCheckRollup')
    return dict(json.loads(run_gh(['pr', 'view', str(pr), *repo_args, '--json', fields])), **{UNREADABLE: True})


def outcome(check):
    """'running', 'passed' or 'failed' for one entry of statusCheckRollup (a CheckRun or a commit StatusContext)."""
    if check.get('__typename') == 'StatusContext' or 'state' in check and 'conclusion' not in check:
        state = (check.get('state') or '').upper()
        return 'running' if state in ('', 'PENDING', 'EXPECTED') else 'passed' if state == 'SUCCESS' else 'failed'
    if (check.get('status') or '').upper() != 'COMPLETED':
        return 'running'
    return 'passed' if (check.get('conclusion') or '').upper() in PASSED else 'failed'


def name(check):
    return check.get('name') or check.get('context') or '?'


def job_id(check):
    """GitHub Actions job ID from a CheckRun's `detailsUrl`, or None for non-Actions checks."""
    found = JOB_ID.search(check.get('detailsUrl') or '')
    return found[1] if found else None


def strip_ansi(text):
    """Strip ANSI escape sequences, leading UTF-8 BOM, and CR line endings from Actions logs."""
    return ANSI.sub('', text.lstrip('\ufeff')).replace('\r\n', '\n').replace('\r', '\n')


def fail_log(pr, want, lines_limit, run_gh, target_repo=None):
    """Print the ANSI-stripped tail (last `lines_limit` lines) of every failed GitHub Actions job on PR `pr`'s head,
    even while sibling checks are still running. Refuses untrusted external/fork PRs (`HELD`, exit 7) so untrusted
    job logs are never dumped blindly into agent context. Exit 0 on normal inspection (including zero failed checks),
    2 on gh/JSON errors, 6 when check runs cannot be read by this key, 7 when the PR is not from an approved account."""
    try:
        answer = read_pr(pr, run_gh, target_repo)
    except (GhError, json.JSONDecodeError) as e:
        print(f'PR #{pr}: cannot read its checks: {e}', flush=True)
        return 2
    full = (answer.get('headRefOid') or '').lower()
    sha = full[:7]
    draft = ' (draft)' if answer.get('isDraft') else ''
    if want and not full.startswith(want):
        print(f'PR #{pr} NOT JUDGED: GitHub has {sha}, not {want[:7]} (not pushed, just pushed, or this checkout is behind)', flush=True)
        return 0
    try:
        why = stranger(pr, run_gh, target_repo)
    except (GhError, ValueError, KeyError, TypeError) as e:
        print(f'PR #{pr}: cannot verify its author: {e}', flush=True)
        return 2
    if why:
        print(f'PR #{pr} HELD at {sha}{draft}: {why}', flush=True)
        return 7
    if answer.get(UNREADABLE):
        print(f'PR #{pr} CANNOT TELL at {sha}{draft}: {UNREAD}', flush=True)
        return 6
    checks = answer.get('statusCheckRollup') or []
    failed = [c for c in checks if outcome(c) == 'failed']
    running = sum(1 for c in checks if outcome(c) == 'running')
    still = f' ({running} still running)' if running else ''
    if not failed:
        print(f'PR #{pr} at {sha}{draft}: no failed checks{still}', flush=True)
        return 0
    print(f'PR #{pr} at {sha}{draft}: {len(failed)} failed check(s){still}', flush=True)
    repo_path = target_repo or '{owner}/{repo}'
    for check in failed:
        check_name = name(check)
        jid = job_id(check)
        if jid is None:
            print(f'=== {check_name} (no GitHub Actions job ID) ===', flush=True)
            url = check.get('detailsUrl') or check.get('targetUrl')
            if url:
                print(f'  details: {url}', flush=True)
            continue
        try:
            # gh 2.106.0 refuses to print responses with terminal escape sequences unless --allow-escape-sequences is set.
            raw = run_gh(['api', f'repos/{repo_path}/actions/jobs/{jid}/logs', '--allow-escape-sequences'])
        except GhError as e:
            print(f'=== {check_name} (job {jid}) ===', flush=True)
            print(f'  (logs unavailable: {e})', flush=True)
            continue
        log_lines = strip_ansi(raw).split('\n')
        if log_lines and log_lines[-1] == '':
            log_lines.pop()
        if not log_lines:
            print(f'=== {check_name} (job {jid}) ===', flush=True)
            print('  (log is empty)', flush=True)
            continue
        tail = log_lines[-lines_limit:]
        print(f'=== {check_name} (job {jid}, last {len(tail)} of {len(log_lines)} lines) ===', flush=True)
        for line in tail:
            print(line, flush=True)
    return 0


def required(text):
    """The check names in the text of REQUIRED: one a line, blank lines and `#` comments left out."""
    return [n for n in (line.strip() for line in text.splitlines()) if n and not n.startswith('#')]


def protection_checks(branch, target_repo):
    """Required check names from `GET /repos/{owner}/{repo}/branches/main`'s `protection` object (#1280).
    Readable without admin rights on a public repo. Raises GhError if protection or its checks cannot be read or are empty."""
    if not isinstance(branch, dict):
        raise GhError(f'{target_repo} main branch response was not a JSON object')
    protection = branch.get('protection')
    if not isinstance(protection, dict) or not protection.get('enabled'):
        raise GhError(f'{target_repo} main branch has no protection enabled')
    rsc = protection.get('required_status_checks')
    if not isinstance(rsc, dict):
        raise GhError(f'{target_repo} main protection has no required_status_checks')
    names = [n for n in (rsc.get('contexts') or []) if isinstance(n, str) and n.strip()]
    if not names:
        names = [c['context'] for c in (rsc.get('checks') or [])
                 if isinstance(c, dict) and isinstance(c.get('context'), str) and c['context'].strip()]
    names = list(dict.fromkeys(names))
    if not names:
        raise GhError(f'{target_repo} main protection names no required check')
    return names


def expected_checks(base, run_gh, target_repo=None):
    """The checks a PR to `base` must pass before a merge: for main, those main's copy of REQUIRED names (#939),
    or for another repo, those its `main` branch protection requires (#1280); none for another base, which GitHub
    does not test. A list that cannot be read, or names nothing, is raised: never GREEN on it."""
    if base != 'main':
        return []
    if target_repo:
        return protection_checks(json.loads(run_gh(['api', f'repos/{target_repo}/branches/main'])), target_repo)
    names = required(run_gh(['api', f'repos/{{owner}}/{{repo}}/contents/{REQUIRED}?ref=main', '-H', 'Accept: application/vnd.github.raw']))
    if not names:
        raise GhError(f'{REQUIRED} on main names no check')
    return names


def left_out(checks, expected):
    """The expected checks GitHub does not list: it leaves one out for a moment while its job is rerun (#590)."""
    listed = {name(c) for c in checks}
    return [n for n in expected if n not in listed]


def verdict(answer):
    """('red', [failed names], n still running) as soon as any check failed, even while others run; else ('running',
    n running, n checks) while any check runs or none has started; else ('green',): all the checks in the answer passed."""
    checks = answer.get('statusCheckRollup') or []
    if not checks:
        return 'running', 0, 0
    got = [(name(c), outcome(c)) for c in checks]
    running = sum(1 for _, o in got if o == 'running')
    failed = [n for n, o in got if o == 'failed']
    if failed:
        return 'red', failed, running
    return ('running', running, len(got)) if running else ('green',)


PRIVATE = ' the repo is private'  # in `locks`; no branch has a name with a space


def judge(answer, locks, run_gh, target_repo=None):
    """(verdict, the checks it judged, the expected ones GitHub left out) of a PR's answer, held to the checks its base asks
    for (`expected_checks`), asked for once and kept in `locks`. A failed check, or no check yet, needs no list. In a private
    repo, asked once too, nothing is asked for, and no check at all is green (`all_passed` says READY). Checks the key may
    not read are ('unreadable',): cannot tell, never green (#810)."""
    v, checks = (('unreadable',) if answer.get(UNREADABLE) else verdict(answer)), answer.get('statusCheckRollup') or []
    if v[0] == 'red':
        return v, checks, []
    if PRIVATE not in locks:
        view_args = ['repo', 'view', *([target_repo] if target_repo else []), '--json', 'isPrivate']
        locks[PRIVATE] = json.loads(run_gh(view_args))['isPrivate']
    if locks[PRIVATE] is True:
        return v if checks or v[0] == 'unreadable' else ('green',), checks, []
    if not checks:
        return v, checks, []
    base = answer.get('baseRefName') or 'main'
    if base not in locks:
        locks[base] = expected_checks(base, run_gh, target_repo)
    missing = left_out(checks, locks[base])
    checks = checks + [{'name': f'{n} (not listed by GitHub yet)', 'status': 'EXPECTED'} for n in missing]
    return verdict(dict(answer, statusCheckRollup=checks)), checks, missing


def repo_owner(run_gh, target_repo=None):
    """The login of the repo's owner; GhError when GitHub does not name one."""
    view_args = ['repo', 'view', *([target_repo] if target_repo else []), '--json', 'owner']
    login = (json.loads(run_gh(view_args)).get('owner') or {}).get('login')
    if not login:
        raise GhError("GitHub did not name the repo's owner")
    return login


def approved_author(author, owner=None, require_user_type=False):
    """Whether `author` (GitHub's author dict from `gh --json` or GraphQL) is a real user account matching `owner` or
    APPROVED: rejects missing authors, bots (`is_bot`, `app/` prefix, `[bot]` suffix), and non-User GraphQL actors."""
    if not isinstance(author, dict) or author.get('is_bot'):
        return False
    typename = author.get('__typename')
    if require_user_type and typename != 'User' or '__typename' in author and typename != 'User':
        return False
    login = author.get('login')
    if not isinstance(login, str) or not login or '/' in login or login.lower().endswith('[bot]'):
        return False
    allowed = {a.lower() for a in (*((owner,) if owner else ()), *APPROVED) if isinstance(a, str) and a}
    return login.lower() in allowed


def is_owners(pr, owner):
    """Whether a PR (its `author` and `isCrossRepository`) is the owner's own, or of an account in APPROVED, from a branch of
    this repo; False when it does not say. The one answer to whose PRs agents act on: `waiting` and `stranger` ask it."""
    return pr.get('isCrossRepository') is False and approved_author(pr.get('author'), owner)


def waiting(run_gh=gh, runs_root=needscheck.RUNS, repo=needscheck.REPO):
    """Every open PR of the owner's or an approved account's own that needs a quick check first (needscheck.py), worked out now, oldest first: (those whose tests
    passed, those not ready for a check yet). Each is {'pr', 'title', 'sha', 'branch', 'base', 'draft', 'why' (what it
    changes), 'not_yet' (why it is not ready, None in the first list)}. Any failure is raised, so a list is never short."""
    ready, later, locks, owner = [], [], {}, repo_owner(run_gh)
    prs = json.loads(run_gh(['pr', 'list', '--state', 'open', '--limit', '1000', '--json', 'number,title,author,isCrossRepository']))
    for pr in sorted((p for p in prs if is_owners(p, owner)), key=lambda p: p['number']):
        n = pr['number']
        for left in (2, 1, 0):
            answer = read_pr(n, run_gh)
            try:
                why = needscheck.needs(n, answer['headRefOid'], run_gh, runs_root, repo)
                break
            except needscheck.Moved as e:  # pushed to during the look
                if not left:
                    raise GhError(f'PR #{n} got a new push at every look; try again') from e
        if not why:
            continue
        v, base = judge(answer, locks, run_gh)[0], answer['baseRefName']
        not_yet = (f'it clashes with {base}' if answer['mergeable'] == 'CONFLICTING' else f"its tests failed: {', '.join(v[1])}" if v[0] == 'red'
                   else 'its tests are still running' if v[0] == 'running' else UNREAD if v[0] == 'unreadable' else None)
        (later if not_yet else ready).append({'pr': n, 'title': pr['title'], 'sha': answer['headRefOid'], 'branch': answer['headRefName'],
                                              'base': base, 'draft': answer['isDraft'], 'why': why, 'not_yet': not_yet})
    return ready, later


def print_waiting(run_gh, runs_root, repo):
    """`--waiting`: the list, one line a PR; exit code 0, or 2 when it cannot be worked out."""
    try:
        ready, later = waiting(run_gh, runs_root, repo)
    except (GhError, ValueError, KeyError, TypeError) as e:
        print(f'Cannot tell which changes need a quick check: {e}', flush=True)
        return 2
    for head, changes in (('Needs a quick check first', ready), ('Needs one too, but not ready for it', later)):
        if changes:
            print(f'{head} ({len(changes)}):')
        for c in changes:
            print(f"  PR #{c['pr']} at {c['sha'][:7]}{' (draft)' if c['draft'] else ''}: {c['title']} ({c['not_yet'] or c['why']})")
    if not ready and not later:
        print('No change needs a quick check.')
    return 0


def owners_click(path):
    """Whether a change to `path` is merged only by the owner's own click: OWNERS_CLICK, at the root or in any folder."""
    return any(f'/{p}' in f'/{path}/' for p in OWNERS_CLICK)  # the last slash: a link named `.claude` counts too


def stranger(pr, run_gh, target_repo=None):
    """Why no agent acts on the PR at all, when it is not the owner's or an approved account's own (`is_owners`); else None."""
    repo_args = ['--repo', target_repo] if target_repo else []
    got = json.loads(run_gh(['pr', 'view', str(pr), *repo_args, '--json', 'author,isCrossRepository']))
    if is_owners(got, repo_owner(run_gh, target_repo)):
        return None
    who = (got.get('author') or {}).get('login') or 'an unknown account'
    return f'{who} opened it, and only an approved account\'s PR from a branch of this repo is acted on; leave it alone and tell the owner'


def behind(sha, run_gh):
    """How many commits main has that `sha` does not hold."""
    return int(json.loads(run_gh(['api', f'repos/{{owner}}/{{repo}}/compare/main...{sha}']))['behind_by'])


def owners_only(pr, sha, run_gh):
    """Why only the owner's own click merges PR `pr` at its newest commit `sha`, else None."""
    files, whole = needscheck.changed_files(pr, sha, run_gh)
    mine = [f for f in files if owners_click(f)]
    if not mine and whole:
        return None
    why = (f"it changes {mine[0]}{f' and {len(mine) - 1} more like it' if len(mine) > 1 else ''}" if mine
           else 'GitHub did not list all its files, so it may change the workflows or the agents\' instructions')
    return f"{why}; only the owner's own click merges it"


def merge_stop(pr, answer, run_gh, acts):
    """(word, why, exit code) when an agent may not merge an open PR that passed everything else; None when it may.
    BEHIND comes first, so that a PR is up to date by the time the owner is asked to click. `acts`: this command brings it up to date itself."""
    n = behind(answer['headRefOid'], run_gh) if answer.get('baseRefName') == 'main' else 0
    if n:
        then = ('a draft is left as it is' if answer.get('isDraft') else 'this watcher brings it up to date' if acts
                else f'python3 -I tools/brain/prwatch.py {pr} brings it up to date')
        return 'BEHIND', f"main has {n} commit{'s' if n != 1 else ''} it does not hold; {then}", 8
    why = owners_only(pr, answer['headRefOid'], run_gh)
    return ('HELD', why, 7) if why else None


def all_passed(pr, answer, sha, draft, run_gh, runs_root, repo, private, gate, acts, quick_check=True, target_repo=None):
    """The last line and the exit code for a PR whose every expected check passed and that clashes with nothing. The one
    place that says GREEN, or READY in a private repo: a reason such a PR is not ready yet is said here instead, with its own exit code (#666).
    `gate`: whether an agent may merge it is asked too (`stranger`, `merge_stop`, which gets `acts`). `quick_check` False: NO_QUICK.
    When `target_repo` is set, nothing is checked, updated or merged (#1280)."""
    if not target_repo:
        gate = gate and answer.get('state') == 'OPEN'
        if gate and (why := stranger(pr, run_gh)):
            return f'PR #{pr} HELD at {sha}{draft}: {why}', 7
        why = quick_check and needscheck.needs(pr, answer['headRefOid'], run_gh, runs_root, repo)
        if why:
            but = why if why.startswith((needscheck.TITLE_FAILED, needscheck.TITLE_UNPLAYED)) else f'{needscheck.UNCHECKED} ({why})'
            return f"PR #{pr} needs a quick check first at {sha}{draft}: {'' if private else 'its tests passed, but '}{but}", 5
        if gate and (stop := merge_stop(pr, answer, run_gh, acts)):
            return f'PR #{pr} {stop[0]} at {sha}{draft}: {stop[1]}', stop[2]
    skipped = '' if (quick_check or target_repo) else f' {SKIPPED}'
    if private:
        return f'PR #{pr} READY at {sha}{draft}: the repo is private, so GitHub runs no tests on its pull requests{skipped}', 0
    return f'PR #{pr} GREEN at {sha}{draft}{skipped}', 0


def main(argv, run_gh=gh, sleep=time.sleep, clock=time.monotonic, run_git=git, runs_root=needscheck.RUNS,
         repo=needscheck.REPO, land=None):
    """`land`: landing.land, as the command passes it (below): HELD and BEHIND are said too, and without `--watch` or `--now` it does
    the next step once the verdict is known. None: only a verdict, for a caller that stands in for GitHub."""
    try:
        target_repo, argv = extract_repo(argv)
    except ValueError as e:
        print(f'prwatch.py: {e}', file=sys.stderr)
        return 2
    if target_repo and ('--queue' in argv or '--waiting' in argv):
        print('prwatch.py: --repo is read-only; --queue and --waiting are not allowed with --repo', file=sys.stderr)
        return 2
    if argv == ['--waiting']:
        return print_waiting(run_gh, runs_root, repo)
    quick_check = NO_QUICK not in argv
    argv = [a for a in argv if a != NO_QUICK]
    if argv[:1] == ['--queue']:
        queue_args = list(argv[1:])
        q_opts = {'--interval': 5.0, '--timeout': 1800.0}
        try:
            for flag in q_opts:
                if flag in queue_args:
                    i = queue_args.index(flag)
                    q_opts[flag] = float(queue_args[i + 1])
                    del queue_args[i:i + 2]
            prs = [int(a) for a in queue_args]
        except (ValueError, IndexError):
            prs = []
        if not prs:
            print(f'Usage: prwatch.py --queue <pr1> [<pr2> ...] [--interval S] [--timeout S] [{NO_QUICK}]', file=sys.stderr)
            return 2
        for idx, qpr in enumerate(prs, 1):
            print(f'Queue [{idx}/{len(prs)}]: landing PR #{qpr}', flush=True)
            sub_argv = [str(qpr), '--interval', str(q_opts['--interval']), '--timeout', str(q_opts['--timeout']), *([] if quick_check else [NO_QUICK])]
            code = main(sub_argv, run_gh=run_gh, sleep=sleep, clock=clock, run_git=run_git, runs_root=runs_root, repo=repo, land=land)
            if code != 0:
                left = ', '.join(f'#{n}' for n in prs[idx:])
                if left:
                    print(f'Queue stopped at PR #{qpr} (exit {code}); remaining PRs held back: {left}', flush=True)
                return code
        print(f"Queue finished: all {len(prs)} PR(s) landed ({', '.join(f'#{n}' for n in prs)}).", flush=True)
        return 0
    fail_log_mode = '--fail-log' in argv
    args, now = [a for a in argv if a not in ('--now', '--watch', '--fail-log')], '--now' in argv
    acts = bool(land) and not target_repo and not fail_log_mode and len(args) == len(argv)
    opts = {'--interval': 5.0, '--timeout': 1800.0, '--sha': None, '--lines': FAIL_LOG_LINES}
    try:
        for flag in opts:
            if flag in args:
                i = args.index(flag)
                opts[flag] = args[i + 1] if flag == '--sha' else int(args[i + 1]) if flag == '--lines' else float(args[i + 1])
                del args[i:i + 2]
        pr = int(args[0]) if len(args) == 1 else None
        want = opts['--sha']
        if want is not None and not (len(want) >= 7 and all(ch in '0123456789abcdef' for ch in want.lower())):
            pr = None
        if opts['--lines'] <= 0 or (fail_log_mode and (now or '--watch' in argv)) or ('--lines' in argv and not fail_log_mode):
            pr = None
    except (ValueError, IndexError):
        pr = None
    if pr is None:
        print(f'Usage: prwatch.py <pr number> [--repo OWNER/REPO] [--watch | --now] [--sha COMMIT] [--interval S] [--timeout S] [{NO_QUICK}]\n'
              '       prwatch.py <pr number> [--repo OWNER/REPO] --fail-log [--sha COMMIT] [--lines N]\n'
              '       prwatch.py --waiting', file=sys.stderr)
        return 2
    if fail_log_mode:
        return fail_log(pr, want.lower() if want else None, opts['--lines'], run_gh, target_repo=target_repo)

    def look(want, find_local):
        return watch(pr, want, find_local and not target_repo, now, opts, run_gh, sleep, clock, run_git, runs_root, repo,
                     bool(land) and not target_repo, acts, quick_check, target_repo=target_repo)
    seen = look(want.lower() if want else None, True)
    if not acts:
        return seen[0]
    return land(pr, seen, lambda: look(None, False), run_gh, sleep, clock, repo, runs_root, quick_check=quick_check)


def watch(pr, want, find_local, now, opts, run_gh, sleep, clock, run_git, runs_root, repo, gate, acts, quick_check=True,
          target_repo=None):
    """Waits for PR `pr`'s verdict and prints it: (exit code, the full commit it judged or None, its last line). `want`: the
    commit to wait for; without it the local checkout's when it is on the branch (`find_local`), else GitHub's newest."""
    def end(line, code):
        print(line, flush=True)
        return code, full, line
    start, head, first, arrived, said_wait, said_unknown, full = clock(), None, True, False, False, False, None
    locks = {}  # each base branch's expected checks, asked for once
    while True:
        try:
            answer = read_pr(pr, run_gh, target_repo)
        except (GhError, json.JSONDecodeError) as e:
            return end(f'PR #{pr}: cannot read its checks: {e}', 2)
        full = (answer.get('headRefOid') or '').lower()
        sha = full[:7]
        draft = ' (draft)' if answer.get('isDraft') else ''
        if not arrived:
            if want is None and head is None and find_local:
                want = local_head(answer.get('headRefName'), run_git)
            if want and not full.startswith(want):
                if now:
                    return end(f'PR #{pr} NOT JUDGED: GitHub has {sha}, not {want[:7]} (not pushed, just pushed, or this checkout is behind)', 0)
                if not said_wait:
                    print(f'PR #{pr}: head still at {sha}, waiting for {want[:7]} to arrive', flush=True)
                    said_wait = True
                if clock() - start >= opts['--timeout']:
                    return end(f"PR #{pr} TIMEOUT at {sha}{draft}: {want[:7]} never became the head after {opts['--timeout']:.0f} s", 3)
                head = ''  # not None: the local head is looked up once
                sleep(opts['--interval'])
                continue
            arrived, head, start = True, sha, clock()
        if answer.get('mergeable') == 'CONFLICTING':  # before the checks: GitHub starts none on a clashing push (#665)
            base = answer.get('baseRefName') or 'its base'
            return end(f'PR #{pr} CONFLICT at {sha}{draft}: it clashes with {base}; stop merging and tell the owner, never guess past it', 4)
        try:
            v, checks, missing = judge(answer, locks, run_gh, target_repo)
        except (GhError, ValueError, KeyError, TypeError) as e:
            return end(f"PR #{pr}: cannot read which tests {answer.get('baseRefName') or 'main'} expects: {e}", 2)
        if head is not None and sha != head:
            print(f'PR #{pr}: new push, now at {sha}; waiting for its checks again', flush=True)
            start = clock()
        head = sha
        if v[0] == 'unreadable':  # it never becomes readable: nothing to wait for
            then = '; the repo is private, so GitHub runs no tests on its pull requests' if locks.get(PRIVATE) is True else ''
            return end(f'PR #{pr} CANNOT TELL at {sha}{draft}: {UNREAD}{then}', 6)
        if v[0] == 'green' and answer.get('mergeable') == 'UNKNOWN' and answer.get('state') == 'OPEN':
            # GitHub works this out anew after each merge to the base, asked by this very look; a merged PR stays UNKNOWN
            base, n = answer.get('baseRefName') or 'its base', len(checks)
            passed = f'{n} of {n} checks passed' if n else 'no tests on GitHub to wait for'
            if now:
                return end(f'PR #{pr} STILL RUNNING at {sha}{draft}: {passed}; GitHub has not said yet whether it clashes with {base}', 0)
            if clock() - start >= opts['--timeout']:
                return end(f"PR #{pr} TIMEOUT at {sha}{draft}: {passed}, but GitHub did not say within {opts['--timeout']:.0f} s "
                           f'whether it clashes with {base}', 3)
            if not said_unknown:
                print(f"PR #{pr}: {f'{n} checks passed' if n else 'no tests on GitHub to wait for'} at {sha}{draft}, waiting for GitHub to say whether it clashes with {base}", flush=True)
                said_unknown = True
            sleep(opts['--interval'])
            continue
        if v[0] == 'green':
            try:
                line, code = all_passed(pr, answer, sha, draft, run_gh, runs_root, repo, locks.get(PRIVATE) is True, gate, acts,
                                        quick_check, target_repo=target_repo)
            except needscheck.Moved as e:
                if now:
                    return end(f'PR #{pr} NOT JUDGED: a new push came during this look, GitHub now has {str(e)[:7]}, not {sha}', 0)
                sleep(opts['--interval'])
                continue
            except (GhError, ValueError, KeyError, TypeError) as e:
                return end(f'PR #{pr}: cannot read which files it changes: {e}', 2)
            return end(line, code)
        if v[0] == 'red':
            still = f" ({v[2]} check{'s' if v[2] != 1 else ''} still running)" if v[2] else ''
            return end(f"PR #{pr} RED at {sha}{draft}: {', '.join(v[1])}{still}", 1)
        if now:
            waiting = ', '.join(name(c) for c in checks if outcome(c) == 'running')
            return end(f'PR #{pr} STILL RUNNING at {sha}{draft}: '
                       + (f'{v[2] - v[1]} of {v[2]} checks passed, none failed; waiting for {waiting}' if v[2] else 'no check has started yet'), 0)
        if first:
            print(f'PR #{pr}: watching {v[2]} checks at {sha}{draft}, {v[1]} still running' if v[2]
                  else f'PR #{pr}: watching at {sha}{draft}, no check has started yet', flush=True)
            first = False
        if clock() - start >= opts['--timeout']:
            return end(f"PR #{pr} TIMEOUT at {sha}{draft}: {v[1]} of {v[2]} checks still running after {opts['--timeout']:.0f} s"
                       + (f"; not listed by GitHub: {', '.join(missing)}" if missing else ''), 3)
        sleep(opts['--interval'])


if __name__ == '__main__':
    import landing  # by name, with its own prwatch: one copy of GhError for both
    import prwatch
    sys.exit(prwatch.main(sys.argv[1:], land=landing.land))
