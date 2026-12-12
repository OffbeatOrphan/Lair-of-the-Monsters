"""The project's PreToolUse hook (#161): keeps secrets out of a session, stops a force push, CI read by commit, publishing
a Version and question boxes.

Claude Code runs it (`.claude/settings.json`, on Bash, Read, Grep, Edit, Write, MultiEdit, NotebookEdit and AskUserQuestion) with the tool call as JSON on stdin (captured
samples: `fixtures/2026-11-15-hook-payloads/`). It exits 2 with the reason on stderr to refuse the call, 0 to allow it. Every
refusal ends by saying not to reword the call to get it through (`DO_NOT_REWORD`, #615).

The settings' command runs the guard of the main folder, `~/code/KaijuFlow`, whatever the session's own folder is, so a change
to the guard is live once that folder is pulled, and a branch's own copy does not judge its session (#867). Where that folder
has no guard (another computer, the test machine, GitHub), the session's own copy runs. A guard that crashes as it starts, or
a missing `python3`, refuses the call: the command turns every exit but 0 into 2, the only one Claude Code refuses on. So a
change to the guard is tried through its test suite (below; the command itself: `SettingsHookTest`), never through one's own hook.
Known limits of that: a branch that edits its own `.claude/settings.json` (the command, or an `env` with another HOME or PATH)
chooses its guard; a worktree whose settings are from before #867 runs its own until it merges main; with no HOME set, the
session's own copy runs; and in the moment git writes the main folder's `guard.py` anew (about 0.2 ms) the file is missing, and
the session's own copy runs, or it is empty or cut off, and the call passes unjudged.

Refused: a shell command, Read or Grep that reaches into the test folder (`common.DEFAULT_TEST_DIR`, and TEST_DIR when
set) outside `store/` and `backups/`, where the key files (`indexers.json`, `limits.json`, ...) and the test copies'
config folders live; a search from a folder holding it (`grep -r x ~`, `find / -name ...`, a Grep on `~`); and a
`docker`/`podman` `exec` or `cp` that names `/config` or a key file, in any container. A relative path is judged from
the call's `cwd` and the `cd`s before it on the line. Merely naming a key file or `uu/config` is allowed
(`grep limits.json tools/brain/docs/formats.md`), and so are `ls`, `cd`, `du`, `df`, `stat`, `mkdir` on the test
folder or a folder holding it.
One narrow exception (#280): AltMount's failed NZBs, `altmount-kf/config/.nzbs/failed/**/<name>.nzb` (and `ls`/`stat` of
that folder), may be read, as the given path and with links resolved; the rest of that config folder stays refused.
Allowed here: the brain tools (`tools/brain/*.py|sh`: runs, preflights, applying expected settings
and `testbed.py read-settings`, the settings with secrets as ***) and every unrelated command.
`shellread.py` reads the command line once, as bash does, and gives the simple commands in it (#615): cut at `;`, `&`, `&&`,
`||`, `|`, newlines, `( )` and words like `then` and `do`, outside quotes and comments; what stands in `$( )`, backticks,
`<( )` or `${ ...; }` runs (also inside double quotes), so it is a command of its own. Each is judged alone, so a brain tool
does not excuse a read chained after it, and text in quotes that only mentions a refused form (`git commit -m "x; git push
--force"`) passes. A heredoc's body is judged as a command line of its own, never joined to what follows it, only when it may
run (a shell on its line: `bash`, `sh`, `ssh`, `eval`, `xargs`, ...; or a command not known to only store it); the body `cat`,
`tee`, `git`, `gh` or a `>` redirect stores, prints or sends as text is skipped, and a script read by `python3 -`/`node -` is
not judged as commands but still may not name the test folder (as `python3 -c` may not; retro of #394). Whatever reads it, the
`$( )` and backticks in the body of a bare heredoc (`<<EOF`) run before the text is read, so they are judged; under a quoted
marker (`<<'EOF'`) they are plain text. In a command that bash finds broken (a quote never closed, a heredoc never ended) each
line from there on is judged alone as well. Each command is judged from the word it runs: env assignments, redirects and the
plain wrappers `env`, `command`, `time`, `nohup`, `sudo` and `ck-owner` (the owner's key, which appguard.py refuses to agents
anyway) before it are skipped (`GIT_TRACE=1 git push --tags`), and the command string of `bash -c` (`sh -c`, `fish -c`, ...,
appguard.SHELLS) is judged as a command line of its own.
A call the guard itself fails on (too deeply nested, over SECONDS, a bug) is refused, and told why.
Known limits (a guardrail against slips, not a sandbox): paths and words built at run time (`$(...)` output, variables, an
array run as a command, globs over the folder's name, symlinks inside the repo), `pushd`, a `cd` in a subshell taken as lasting,
another program's own working folder (`git -C`, `docker exec -w /config`), a command run by another wrapper (`xargs git push`,
`timeout 9 git push`, `ssh host '...'`, `eval '...'`), and a stored heredoc that a shell on another line reads (`cat <<'EOF' |`
with `bash` after the text, `done | bash`, a file written and then run).
Also refused: a force push (`git push --force`, `-f`, `--force-with-lease`, a `+branch` refspec; retro of #323), and CI read by
commit (`gh api .../actions/runs?head_sha=...`, `gh run list --commit`) with `prwatch.py` named, which reads the PR's
check runs (retro of #394), and `gh pr checks`, which ends in an error while a check runs (#683);
`gh run view <id> --log` and a plain `gh run list` stay allowed. The `gh` calls it refused
on gh 2.46 all work on gh 2.106.0 (2026-12-02, retro of #394), so it no longer refuses them.
Also refused, naming the rule "Only the owner publishes a Version" (ADR 0018, #525; since the key lock the agents' GitHub key
cannot write to the app's public repo, but it still writes to this one, so the guard is the door here): a push of a Version tag (`v0.1.0`, `refs/tags/v*`, `tag v*`, deleting one too) or
of every tag (`--tags`, `--follow-tags`, `--mirror`, `push.followTags`), any push after `git tag v*` on the same line,
`gh release create` without `--draft` (a pre-release is a Test Version, published too), `gh release edit --draft=false`
or `--prerelease=false`, `gh workflow run` of the publishing workflow (`Publish a Version`, `publish-version.yml`, #559),
and a push of KaijuFlow's image (`ghcr.io/offbeatorphan/codename-kaiju`, or the old name; any letter case; only that workflow pushes it, spec
#554's review): `docker push`, `docker image push`, `docker manifest push`, `docker buildx imagetools create`, and a
build that pushes it (`--push`, `--output type=registry` or `push=true`); a build kept on this machine, `kaijuflow:test`
too, and a push of another image pass. A
bare name in a push counts as a Version tag only as `v<digit>...` (`voice-test-next` is a branch). Its known limits: a
GitHub release or tag made through `gh api`, `gh run rerun` of a publishing run, a workflow named by its number, an image
pushed by `docker buildx bake` or `docker compose push` (the name is in a file), a push
of a tag made in an earlier call (with push.followTags off, a plain push does not send it), and a branch named
`v<digit>...`, refused as a Version tag (`git push -u origin v3`; push it as `HEAD:refs/heads/v3`).
Also refused, only once the repo is private: every way onto its main but kf-merge (#756); and while it is public and Power Test is on
(#885), a push to main, a merge for later, and a merge Power Test finds something missing for (`mainguard.py` says which).
Also refused: turning Power Test on or off, or answering its window, for the owner (#885; `switchguard.py` says which).
Also refused: every way around the check before a push to the app's public repo, and old or private words that `gh` sends there (#753;
`appguard.py` says which).
Also refused: a stop that could reach another session's program; an agent stops only its own work (#822; `stopguard.py` says
which, and how the hook finds the session's own processes). Stopping a container, closing a terminal session and a command
whose name is only known when it runs are refused at once, as cases to ask the owner about with `kf-ask-allow` (askallow.py;
owner, 2026-12-09), only when nothing else in the call is refused; the owner's Allow lets that exact call through once, from
that session, run in the same folder under the same variables, within 10 minutes, while the owner's window holds it
(ownerallow.py). Any Bash call that names the place those answers are kept, or runs the owner's window itself (read as the
shell reads quotes, braces and globs), and an Edit or Write in that place are refused.
Also refused, while the repo is public: a full test run, which is GitHub's (#878; `testguard.py` says which). One test file, named
suites and every live step pass.
Also refused: AskUserQuestion, whatever it asks (rules.md, "Alerts and questions"; #608).

    python3 -I -m unittest discover -s tools/brain -p 'test_guard.py'
"""
import collections
import json
import os
import re
import shlex
import signal
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import appguard  # noqa: E402
import common  # noqa: E402
import ownerallow  # noqa: E402
import shellread  # noqa: E402
import stopguard  # noqa: E402

HOME_SPELLINGS = r'(?:~|\$HOME|\$\{HOME\}|/home/[^/\s]+)'
KEY_FILE = r'(?<![\w.-])(?:indexers|limits|provider|metadata-keys|admin-login|[\w-]*-secrets)\.json\b|(?<![\w.-])db\.sqlite\b'
CONTAINER_SECRET = re.compile(KEY_FILE + r'|(?<![\w.-])/config\b')
BRAIN_TOOL = re.compile(r'^(?:python3?\s+(?:-I\s+)?)?(?:\./)?tools/brain/[\w.-]+\.(?:py|sh)(?:\s|$)|^npm run check:brain\b')
REDIRECT = re.compile(r'^\d*[<>]+&?')
OPEN_FOLDER = {'ls', 'cd', 'du', 'df', 'stat', 'mkdir'}  # commands that name a folder without reading a file in it
SEARCH = {'find', 'grep', 'egrep', 'fgrep', 'rg', 'ag', 'ack', 'tree', 'tar', 'zip', 'rsync', 'cp'}  # a bare `/` counts for these only
SAFE_SUBFOLDERS = ('store', 'backups')
# The one narrow exception inside a test copy's config folder (#280, spec #279): the NZBs AltMount moves there when an
# import fails (`/config/.nzbs/failed/<category>/<release>.nzb` in its container), kept as evidence. They hold no key.
FAILED_NZBS = ('altmount-kf', 'config', '.nzbs', 'failed')

SETTINGS_HINT = ('use `python3 -I tools/brain/testbed.py read-settings [side]`, which prints every test copy\'s settings '
                 'with secrets as ***; runs and preflights go through tools/brain/brainrun.py')
REFUSE_SECRET = f"That would show a test key file or a test copy's config (secrets): {SETTINGS_HINT}."


DO_NOT_REWORD = 'Do not reword this to get it through: use the tool named here, or ask the owner.'  # ends every refusal (#615)


def test_dirs():
    """The test folder (`common.DEFAULT_TEST_DIR`, and TEST_DIR when set), as given and with links resolved."""
    given = [common.DEFAULT_TEST_DIR] + ([os.environ['TEST_DIR']] if os.environ.get('TEST_DIR') else [])
    return {f(os.path.expanduser(d)) for d in given for f in (os.path.normpath, os.path.realpath)}


def _resolve(value, cwd):
    return os.path.normpath(os.path.join(cwd, os.path.expandvars(os.path.expanduser(value))))


def failed_nzb(rel, folder_ok=False):
    """Whether `rel`, a path inside the test folder, is one of AltMount's failed NZBs (#280): a `.nzb` file under
    FAILED_NZBS, or, when `folder_ok` (a command that only names a folder: ls, stat), that folder or one under it."""
    parts = os.path.normpath(rel).split(os.sep)
    if tuple(parts[:len(FAILED_NZBS)]) != FAILED_NZBS or '..' in parts:
        return False
    return (len(parts) > len(FAILED_NZBS) and parts[-1].endswith('.nzb')) or folder_ok


def _place(path, folder_ok=False):
    """'secret' (inside the test folder, outside store/ and backups/ and not one of AltMount's failed NZBs), 'folder' (the
    test folder or one holding it) or None. The path as given and with links resolved must both pass."""
    places = set()
    for p in {path, os.path.realpath(path)}:
        for d in test_dirs():
            if p.startswith(d + os.sep):
                rel = p[len(d) + 1:]
                if rel.split(os.sep)[0] not in SAFE_SUBFOLDERS and not failed_nzb(rel, folder_ok):
                    places.add('secret')
                break
            if p == d or d.startswith(p.rstrip(os.sep) + os.sep):
                places.add('folder')
                break
    return 'secret' if 'secret' in places else ('folder' if places else None)


def _names_test_folder(segment, command):
    """The test folder spelled out in the text (also inside quotes and code), e.g. `~/kaijuflow-test/uu` or `$TEST_DIR`."""
    home = os.path.normpath(os.path.expanduser('~'))
    spellings = [r'\$\{?TEST_DIR\}?']
    for d in test_dirs():
        spellings.append(re.escape(d))
        if d.startswith(home + os.sep):
            spellings.append(HOME_SPELLINGS + re.escape(d[len(home):]))
    for m in re.finditer('(?:' + '|'.join(spellings) + r')(?![\w.-])', segment):
        tail = segment[m.end():]
        if tail.startswith('/'):
            if failed_nzb(re.match(r'/([^\s"\';|&<>]*)', tail).group(1), command in OPEN_FOLDER):
                continue  # one of AltMount's failed NZBs, still judged with its links resolved (_reaches_test_folder)
            if re.match(r'/([^/\s"\']*)', tail).group(1) not in SAFE_SUBFOLDERS:
                return True
        elif command not in OPEN_FOLDER:  # the folder itself, e.g. `grep -r x ~/kaijuflow-test`
            return True
    return False


def _words(segment):
    try:
        return shlex.split(segment)
    except ValueError:
        return segment.split()


ASSIGNMENT = re.compile(r'[A-Za-z_]\w*=')
# The plain wrappers that run the command after them, each with its options that take a value.
WRAPPERS = {'env': {'-u', '--unset', '-C', '--chdir', '-S', '--split-string'}, 'command': set(), 'nohup': set(),
            'time': {'-f', '--format', '-o', '--output'}, 'sudo': {'-u', '-g', '-C', '-D', '-h', '-p', '-r', '-t', '-U', '-T'},
            'ck-owner': set()}  # the owner's key for the app's repo (appguard.py refuses it too): what it runs is judged
SHELL_C = appguard.SHELLS  # `<shell> -c '<cmd>'` runs <cmd>


def _command(words):
    """`words` from the command they run: without the env assignments, redirects and plain wrappers before it (`GIT_TRACE=1
    git push`, `2>/dev/null git push`, `env X=1 git push`, `command`, `time`, `nohup`, `sudo -u brain`)."""
    i = 0
    while i < len(words):
        redirect = REDIRECT.match(words[i])
        if redirect:
            i += 1 if redirect.end() < len(words[i]) else 2
        elif ASSIGNMENT.match(words[i]):
            i += 1
        elif words[i] in WRAPPERS:
            options, i = WRAPPERS[words[i]], i + 1
            while i < len(words) and words[i].startswith('-'):
                i += 2 if words[i] in options else 1
        else:
            break
    return words[i:]


def _shell_command(words):
    """The command string `bash -c '<cmd>'` runs (`sh`, `zsh`, ... too, and `-c` among other flags: `bash -lc`), or None."""
    if not words or os.path.basename(words[0]) not in SHELL_C:
        return None
    for i, word in enumerate(words[1:-1], 1):
        if re.fullmatch(r'-[a-zA-Z]*c[a-zA-Z]*', word):
            return words[i + 1]
    return None


def _reaches_test_folder(words, cwd):
    """A word that, as a path from `cwd`, lies in the test folder, or is a folder holding it and is searched."""
    command = words[0] if words else ''
    for word in words:
        word = REDIRECT.sub('', word)
        if word.startswith('-'):
            word = word.partition('=')[2]  # --file=<path>
        elif re.fullmatch(r'/+', word) and command not in SEARCH:
            continue  # `cut -d /`, `a / b` or a `//` comment line in a heredoc that goes to a shell (judged as commands)
        if not word:
            continue
        place = _place(_resolve(word, cwd), command in OPEN_FOLDER)
        if place == 'secret' or (place == 'folder' and command not in OPEN_FOLDER):
            return True
    return False


def _reads_in_container(words, segment):
    return (bool({'docker', 'podman'} & set(words)) and bool({'exec', 'cp'} & set(words))
            and bool(CONTAINER_SECRET.search(segment)))


REFUSE_CI_BY_COMMIT = ('CI state is read with `python3 -I tools/brain/prwatch.py <n> [--sha <commit>]`, which reads the PR\'s '
                       'check runs: on 2026-12-02, in a GitHub outage, the Actions runs for a commit showed 0 runs while the '
                       'checks had passed (retro of #394). A run\'s log: `gh run view <id> --log`.')


def _ci_by_commit(words):
    """`gh api .../actions/runs` filtered by `head_sha`, or `gh run list --commit|-c`: CI read by commit, not by the PR."""
    if words[:1] != ['gh']:
        return False
    if words[1:3] == ['run', 'list']:
        return any(w in ('--commit', '-c') or w.startswith(('--commit=', '-c=')) for w in words[3:])
    return (words[1:2] == ['api'] and any(re.search(r'/actions/runs/?(?:\?|$)', w) for w in words[2:])
            and any(re.search(r'(?:^|[?&])head_sha=', w) for w in words[2:]))


REFUSE_PR_CHECKS = ('`gh pr checks` ends in an error (exit 8) while a check still runs, which reads as a failure (owner, 2026-12-06, '
                    '#683). One look at a PR\'s tests: `python3 -I tools/brain/prwatch.py <n> --now [--sha <commit>]`; to wait for them, the same '
                    'without `--now`, in the background.')


def _pr_checks(words):
    """`gh pr checks`, with `-R o/r` or `--repo o/r` anywhere before `checks`; its help page is allowed."""
    if words[:1] != ['gh'] or {'--help', '-h'} & set(words):
        return False
    rest, command = words[1:], []
    while rest and len(command) < 2:
        if rest[0] in ('-R', '--repo'):
            rest = rest[2:]
            continue
        if not rest[0].startswith('-'):
            command.append(rest[0])
        rest = rest[1:]
    return command == ['pr', 'checks']


REFUSE_FORCE_PUSH = ('A force push rewrites a branch the lead may already have fetched (retro of #323); bring the branch up to date '
                     'with `git merge` and push normally, keeping your commits as they are.')


Git = collections.namedtuple('Git', 'settings command args')


def _git(words):
    """The `-c` settings, the subcommand and its arguments of `git [-C dir] [-c k=v] <subcommand> ...` (a Git), or None."""
    if words[:1] != ['git']:
        return None
    rest, settings = words[1:], []
    while rest[:1] and rest[0].startswith('-'):
        if rest[0] == '-c':
            settings.append(rest[1] if len(rest) > 1 else '')
        rest = rest[2:] if rest[0] in ('-C', '-c') else rest[1:]
    return Git(settings, rest[0], rest[1:]) if rest else None


def _force_push(words):
    """`git [-C dir] push` with a force flag or a `+refspec`."""
    git = _git(words)
    if not git or git.command != 'push':
        return False
    for word in git.args:
        if word == '--force' or word.startswith('--force-with-lease'):
            return True
        if re.fullmatch(r'-[a-zA-Z0-9]*f[a-zA-Z0-9]*', word) or (word.startswith('+') and len(word) > 1):
            return True
    return False


REFUSE_PUBLISH = ('Only the owner publishes a Version (tools/brain/docs/rules.md, "Only the owner publishes a Version"; '
                  'ADR 0018): pushing a Version tag, publishing a GitHub release or starting the publishing workflow is the '
                  "owner's alone, and only that workflow pushes Codename: Kaiju's image. Ask the owner to do it.")
PUSH_ALL_TAGS = {'--tags', '--follow-tags', '--mirror'}
PUSH_VALUE_OPTIONS = {'-o', '--push-option', '--repo', '--receive-pack', '--exec'}


def _version_name(name, known_tag):
    """Whether `name` is a Version tag's. A name known to be a tag's (`refs/tags/<name>`, `tag <name>` in a push, `git tag
    <name>`) is one when it starts with `v` (`vnext` too). A bare name in a push may be a branch's, so it is one only as
    `v<digit>...` (`v0.1.0`; `voice-test-next` is a branch)."""
    return name.startswith('v') if known_tag else bool(re.match(r'v\d', name))


def _options_and_positionals(args, takes_value):
    """(the options, the positionals) in `args`; the value of an option that takes one (`takes_value(option)`, as `-m msg`)
    is in neither."""
    options, positionals, skip = [], [], False
    for word in args:
        if skip:
            skip = False
        elif word.startswith('-'):
            options.append(word)
            skip = takes_value(word)
        else:
            positionals.append(word)
    return options, positionals


def _version_ref(ref):
    """Whether a refspec's destination is a Version tag: `refs/tags/<Version name>` or a `refs/tags/*` glob, or a bare
    `v<digit>...`."""
    dst = ref.lstrip('+').rpartition(':')[2]
    if dst.startswith('refs/tags/'):
        tag = dst[len('refs/tags/'):]
        return tag.startswith('*') or _version_name(tag, known_tag=True)
    return _version_name(dst, known_tag=False)


def _pushes_version_tag(words):
    """`git push` of a Version tag (`v0.1.0`, `refs/tags/v0.1.0`, `tag v0.1.0`, also deleting one) or of every tag
    (`--tags`, `--follow-tags`, `--mirror`, `-c push.followTags=true`)."""
    git = _git(words)
    if not git or git.command != 'push':
        return False
    if any(re.fullmatch(r'(?i)push\.followtags(?:=(?:true|yes|on|1))?', setting) for setting in git.settings):
        return True
    options, refs = _options_and_positionals(git.args, PUSH_VALUE_OPTIONS.__contains__)
    if PUSH_ALL_TAGS & set(options):
        return True
    return any(_version_ref(ref) or (ref == 'tag' and _version_name(after, known_tag=True))  # `tag <name>`
               for ref, after in zip(refs, refs[1:] + ['']))


TAG_OTHER_MODES = {'-l', '--list', '-d', '--delete', '-v', '--verify', '--contains', '--no-contains', '--points-at',
                   '--merged', '--no-merged'}  # `git tag` listing, deleting or verifying, not making a tag
TAG_VALUE_OPTIONS = {'-m', '-F', '-u', '--message', '--file', '--local-user'}


def _makes_version_tag(words):
    """`git tag [-a|-s|-f|-m msg] v...`: a Version tag made here (a push after it on the line is refused)."""
    git = _git(words)
    if not git or git.command != 'tag':
        return False
    options, names = _options_and_positionals(
        git.args, lambda option: option in TAG_VALUE_OPTIONS or bool(re.fullmatch(r'-[a-zA-Z]*[mFu]', option)))
    if any(o in TAG_OTHER_MODES or re.fullmatch(r'-n\d*', o) or o.startswith(tuple(m + '=' for m in TAG_OTHER_MODES))
           for o in options):
        return False
    return bool(names) and _version_name(names[0], known_tag=True)


GH_FALSE = {'0', 'f', 'F', 'false', 'FALSE', 'False'}  # what gh's `--flag=<value>` reads as false (Go's strconv.ParseBool)


def _gh_bool(words, *names):
    """A gh bool flag's value from `--draft`, `-d`, `--draft=<value>` (the last one wins), or None when not given."""
    value = None
    for word in words:
        name, eq, given = word.partition('=')
        if name in names:
            value = given not in GH_FALSE if eq else True
    return value


def _publishes_github_release(words):
    """`gh release create` not as a draft (a GitHub release or pre-release, a Test Version, both published), or `gh release
    edit --draft=false|--prerelease=false` (a draft or a pre-release made a published GitHub release)."""
    if words[:3] == ['gh', 'release', 'create']:
        return not _gh_bool(words[3:], '--draft', '-d')
    if words[:3] == ['gh', 'release', 'edit']:
        return _gh_bool(words[3:], '--draft') is False or _gh_bool(words[3:], '--prerelease') is False
    return False


# The publishing workflow (ADR 0018, #559): `gh workflow run` takes its name or its file (the stand-in pattern of #525,
# any workflow named publish, release or version, is gone).
PUBLISHING_WORKFLOW_NAME = 'Publish a Version'
PUBLISHING_WORKFLOW_FILES = {'publish-version.yml', 'publish-version.yaml'}  # .github/workflows/publish-version.yml
WORKFLOW_RUN_VALUE_OPTIONS = {'-f', '--raw-field', '-F', '--field', '-r', '--ref', '-R', '--repo'}


def _runs_publishing_workflow(words):
    """`gh workflow run <workflow>` of the publishing workflow, named by its name (any case) or its file."""
    if words[:3] != ['gh', 'workflow', 'run']:
        return False
    workflow = _options_and_positionals(words[3:], WORKFLOW_RUN_VALUE_OPTIONS.__contains__)[1][:1]  # the first argument
    return bool(workflow) and (workflow[0].strip().casefold() == PUBLISHING_WORKFLOW_NAME.casefold()
                               or os.path.basename(workflow[0]) in PUBLISHING_WORKFLOW_FILES)


# KaijuFlow's image (release/versionfile.py's IMAGE and the old name, written out: a guard that cannot start refuses every call, so it
# needs no file of the app's), by any registry spelling and in any letter case: the publishing workflow is
# the only one that pushes it (spec #554, story 43), so a push from this machine never replaces a published number's image.
KAIJUFLOW_IMAGE = re.compile(r'(?<![\w.-])(?:(?:ghcr\.io|(?:index\.)?docker\.io)/)?'
                             + '(?:offbeatorphan|reyespascal)/(?:codename-kaiju|kaijuflow)' + r'(?![\w.-]|/)', re.I)
DOCKER_VALUE_OPTIONS = {'-c', '--context', '-H', '--host', '--config', '-l', '--log-level', '--tlscacert', '--tlscert',
                        '--tlskey'}
DOCKER_BUILDS = (['build'], ['image', 'build'], ['builder', 'build'], ['buildx', 'build'], ['buildx', 'b'])
DOCKER_PUSHES = (['push'], ['image', 'push'], ['manifest', 'push'], ['buildx', 'imagetools', 'create'])


def _names_kaijuflow_image(words):
    """A word naming KaijuFlow's image: alone, as an option's value (`--tag=<image>`, `-t<image>`) or in an `--output`."""
    return any(KAIJUFLOW_IMAGE.search(w[2:] if re.match(r'-t[^-]', w) else w) for w in words)


def _pushes_kaijuflow_image(words):
    """`docker push|image push|manifest push|buildx imagetools create` of KaijuFlow's image, or a build of it that pushes
    (`--push`, an `--output` of `type=registry` or `push=true`)."""
    if not words or os.path.basename(words[0]) not in ('docker', 'podman'):
        return False
    rest = words[1:]
    while rest[:1] and rest[0].startswith('-'):  # docker's own options: `docker --context remote push ...`
        rest = rest[2:] if rest[0] in DOCKER_VALUE_OPTIONS else rest[1:]
    for command in DOCKER_PUSHES:
        if rest[:len(command)] == command:
            return _names_kaijuflow_image(rest[len(command):])
    for command in DOCKER_BUILDS:
        if rest[:len(command)] == command:
            args = rest[len(command):]
            pushes = '--push' in args or any(re.search(r'(?:^|,)(?:type=registry|push=true)(?:,|$)', w) for w in args)
            return pushes and _names_kaijuflow_image(args)
    return False


SHELLS = {*appguard.SHELLS, 'ssh', 'eval', 'xargs', 'source', 'exec'}  # a heredoc they read runs
DATA = {'cat', 'tee', 'git', 'gh'}  # a heredoc they read is stored, printed or sent as text (a commit message, a PR body)
SCRIPTS = {'python', 'python3', 'node'}  # with `-`, a heredoc they read is a script


def _heredoc_kind(command, heredoc):
    """How the text of a `heredoc` of `command` is judged: 'judge' (it goes to a shell, or to a command not known to only
    store or print it: a command line of its own), 'data' (stored or printed: skipped) or 'script' (a program on stdin: not
    judged as commands, but a test-folder path it names is refused, as with `python3 -c`)."""
    if any(os.path.basename(w) in SHELLS for c in heredoc.neighbours() for w in _words(c.text)):
        return 'judge'
    all_words = _words(command.text)
    words = _command(all_words)
    name = os.path.basename(words[0]) if words else ''
    if name in SCRIPTS and '-' in words:
        return 'script'
    if name in DATA or any(re.match(r'1?>>?(?!&)', w) for w in all_words):
        return 'data'
    return 'judge'


class _Judge:
    """Judges one Bash call. `tagged`: a Version tag was made earlier in it, so a push after it publishes the tag."""

    def __init__(self, own=None):
        self.tagged, self.passed, self.app = False, set(), appguard.App()
        self.stop = stopguard.Stop(self.app, own or stopguard.Own())

    def line(self, text, cwd, whole=True):
        """The sentence that refuses the command line `text` run from `cwd`, or None. `whole`: lines that are commands only if
        the reader misread `text` are judged too, each alone."""
        key = (text, cwd, whole, self.tagged)
        if key in self.passed:  # text inside text inside text is judged once, not once per way to it
            return None
        self.passed.add(key)
        commands, loose = shellread.commands(text)
        refused = self.commands(commands, cwd)
        for rest in loose if whole else ():
            refused = refused or self.line(rest, cwd, whole=False)
        return refused

    def commands(self, commands, cwd):
        for command in commands:
            refused = (self.heredocs(command, cwd) or self.command(command.text, cwd) or self.app.refusal(command, cwd)
                       or self.stop.refusal(command, cwd))
            if refused:
                return refused
            words = _command(_words(command.text))
            if words[:1] == ['cd'] and words[1:2] != ['-']:
                cwd = _resolve(words[1] if len(words) > 1 else '~', cwd)
        return None

    def heredocs(self, command, cwd):
        for heredoc in command.heredocs:
            kind = _heredoc_kind(command, heredoc)
            if kind == 'script' and _names_test_folder(heredoc.body, ''):
                return REFUSE_SECRET
            refused = ((heredoc.bare and self.commands(shellread.body_commands(heredoc.body), cwd))
                       or (kind == 'judge' and self.line(shellread.shell_text(heredoc), cwd)))
            if refused:
                return refused
        return None

    def command(self, segment, cwd):
        """Judges one simple command, without its heredocs and the substitutions in it."""
        words = _command(_words(segment))
        inner = _shell_command(words)
        refused = self.line(inner, cwd) if inner is not None else None
        if refused:
            return refused
        git = _git(words)
        if (_pushes_version_tag(words) or (self.tagged and git and git.command == 'push') or _publishes_github_release(words)
                or _runs_publishing_workflow(words) or _pushes_kaijuflow_image(words)):
            return REFUSE_PUBLISH  # before a force push's: a Version tag moved by force is the owner's to move
        if _force_push(words):
            return REFUSE_FORCE_PUSH
        self.tagged = self.tagged or _makes_version_tag(words)
        if _ci_by_commit(words):
            return REFUSE_CI_BY_COMMIT
        if _pr_checks(words):
            return REFUSE_PR_CHECKS
        if BRAIN_TOOL.match(segment):
            return None
        if (_names_test_folder(segment, words[0] if words else '') or _reaches_test_folder(words, cwd)
                or _reads_in_container(words, segment)):
            return REFUSE_SECRET
        return None


def check_command(command, cwd, own=None):
    """The sentence that refuses the Bash call `command` run from `cwd`, or None. `own`: what is the session's own
    (stopguard.Own; none: no process is). The owner is asked last, only for a call nothing else refuses (stopguard.py), and an
    Allow of theirs lets it through once (ownerallow.py), whose place no Bash call may name."""
    refused, stop = asked(command, cwd, own)
    if refused:
        return refused
    asking = stop.permission(command)
    return None if asking and ownerallow.use(stop.own.session, command, cwd, os.environ) else asking


def asked(command, cwd, own=None):
    """(the sentence that refuses the Bash call `command` whatever the owner says, or None; the stop part that judged it, whose
    `asks` are what needs the owner's yes). kf-ask-allow (askallow.py) judges a command as the hook does."""
    if ownerallow.names_it(command, cwd):
        return ownerallow.REFUSE_PLACE, stopguard.Stop(None, own or stopguard.Own())
    judge = _Judge(own)
    return judge.line(command, cwd), judge.stop


REFUSE_QUESTION_BOX = ('Questions to the owner are put in the chat, never in a question box (tools/brain/docs/rules.md, "Alerts and '
                       'questions"): write them in your message, at most four, each explained for someone who is not a '
                       'developer, and run `kf-ask "<question>"` beside it.')


def _protected_path(value, cwd):
    if not value:
        return False
    head = re.split(r'[*?\[{]', value, maxsplit=1)[0]
    return _place(_resolve(head, cwd)) is not None


def refusal(tool, tool_input, cwd=None, own=None):
    """The sentence that refuses this tool call, or None when it may go ahead. `cwd`: the call's folder (the payload's);
    `own`: what is the session's own (stopguard.Own)."""
    cwd = cwd or os.getcwd()
    if tool == 'Bash':
        return check_command(tool_input.get('command') or '', cwd, own)
    if tool == 'AskUserQuestion':
        return REFUSE_QUESTION_BOX
    if tool in ('Edit', 'Write', 'MultiEdit', 'NotebookEdit'):
        return ownerallow.REFUSE_PLACE if ownerallow.inside(tool_input.get('file_path') or tool_input.get('notebook_path'), cwd) else None
    glob = tool_input.get('glob') or ''
    paths = ([tool_input.get('file_path')] if tool == 'Read'
             else [tool_input.get('path') or cwd] + ([glob] if glob.startswith(('/', '~', '$')) else []))  # else relative to path
    if tool in ('Read', 'Grep') and any(_protected_path(p, cwd) for p in paths):
        return REFUSE_SECRET
    return None


SECONDS = 20  # a hook that runs out of Claude Code's own time (600 s) does not block the call
REFUSE_FAILED = ('The guard failed on this call ({}), so it refuses it. If it holds a long or deeply nested text, write that to a '
                 'file with the Write tool and give the command the file.')


def _out_of_time(*_):
    raise TimeoutError


def main():
    try:
        call = json.load(sys.stdin)
        tool, tool_input, cwd = call.get('tool_name'), call.get('tool_input') or {}, call.get('cwd')
    except (ValueError, AttributeError):
        return 0
    signal.signal(signal.SIGALRM, _out_of_time)
    signal.alarm(SECONDS)
    try:
        message = refusal(tool, tool_input, cwd, stopguard.Own.of_hook(call.get('session_id')))
    except Exception as e:  # too deep, too slow or a bug: say so, not a traceback
        message = REFUSE_FAILED.format(type(e).__name__)
    finally:
        signal.alarm(0)
    if message:
        print(message, DO_NOT_REWORD, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
