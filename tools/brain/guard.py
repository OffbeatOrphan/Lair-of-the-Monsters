"""The project's PreToolUse hook (#161): keeps secrets out of a session, stops a force push, CI read by commit, publishing
a Version and question boxes.

Claude Code runs it (`.claude/settings.json`, on Bash, Read, Grep and AskUserQuestion) with the tool call as JSON on stdin (captured
samples: `fixtures/2026-11-15-hook-payloads/`). It exits 2 with the reason on stderr to refuse the call, 0 to allow it. Every
refusal ends by saying not to reword the call to get it through (`DO_NOT_REWORD`, #615).

Refused: a shell command, Read or Grep that reaches into the test folder (`common.DEFAULT_TEST_DIR`, and TEST_DIR when
set) outside `store/` and `backups/`, where the key files (`indexers.json`, `limits.json`, ...) and the test copies'
config folders live; a search from a folder holding it (`grep -r x ~`, `find / -name ...`, a Grep on `~`); and a
`docker`/`podman` `exec` or `cp` that names `/config` or a key file, in any container. A relative path is judged from
the call's `cwd` and the `cd`s before it on the line. Merely naming a key file or `uu/config` is allowed
(`grep limits.json tools/brain/docs/formats.md`), and so are `ls`, `cd`, `du`, `df`, `stat`, `mkdir` on the test
folder or a folder holding it.
One narrow exception (#280): AltMount's failed NZBs, `altmount-kf/config/.nzbs/failed/**/<name>.nzb` (and `ls`/`stat` of
that folder), may be read, as the given path and with links resolved; the rest of that config folder stays refused.
Allowed: the brain tools (`tools/brain/*.py|sh`, `npm run check:brain`: runs, preflights, applying expected settings
and `testbed.py read-settings`, the settings with secrets as ***) and every unrelated command. A command line is cut at
`;`, `&&`, `||`, `|` and newlines outside quotes, and a `$( )` or backtick substitution (it runs, also inside double
quotes) is a command of its own; each piece is judged alone, so a brain tool does not excuse a read chained after it,
and text in quotes that only mentions a refused form (`git commit -m "x; git push --force"`) passes. A heredoc's body is
judged line by line as commands only when it may run (a shell on its line: `bash`, `sh`, `ssh`, `eval`, `xargs`, ...;
or a command not known to only store it); the body `cat`, `tee`, `git`, `gh` or a `>` redirect stores, prints or sends
as text is skipped, and a script read by `python3 -`/`node -` is not judged as commands but still may not name the test
folder (as `python3 -c` may not; retro of #394). Whatever reads it, the `$( )` and backticks in the body of a bare heredoc
(`<<EOF`) run before the text is read, so each is judged as a command line of its own (#615); under a quoted marker
(`<<'EOF'`) they are plain text. A `<<EOF` inside quotes, or with no end, hides nothing after it. Each piece is judged
from the command it runs: env assignments and the plain wrappers `env`, `command`, `time`, `nohup`, `sudo` before it are skipped (`GIT_TRACE=1 git push --tags`), and the
command string of `bash -c` (`sh -c`, ...) is judged as a command line of its own.
Known limits (a guardrail against slips, not a sandbox): paths built at run time (`$(...)` output, globs over the
folder's name, symlinks inside the repo), `pushd`/subshell `cd`s, another program's own working folder (`git -C`,
`docker exec -w /config`), a command run by another wrapper (`xargs git push`, `ssh host '...'`, `eval '...'`), and a push
or `gh` call inside shell grammar that is not cut (`( git push -f )`, `{ ...; }`, `then ...`, `do ...`, after a single `&`,
in `<( )`, in a `case` inside `$( )`), in a heredoc or out of one; and the rest of a heredoc's own line when a `\\` carries it
on to the next line (`cat <<'EOF' \\`, then `| bash`), which is read as the body.
Also refused: a force push (`git push --force`, `-f`, `--force-with-lease`, a `+branch` refspec; retro of #323), and CI read by
commit (`gh api .../actions/runs?head_sha=...`, `gh run list --commit`) with `prwatch.py` named, which reads the PR's
check runs (retro of #394); `gh run view <id> --log` and a plain `gh run list` stay allowed. The `gh` calls it refused
on gh 2.46 all work on gh 2.106.0 (2026-12-02, retro of #394), so it no longer refuses them.
Also refused, naming the rule "Only the owner publishes a Version" (ADR 0018, #525; agents push with the owner's GitHub
account, so GitHub does not stop them): a push of a Version tag (`v0.1.0`, `refs/tags/v*`, `tag v*`, deleting one too) or
of every tag (`--tags`, `--follow-tags`, `--mirror`, `push.followTags`), any push after `git tag v*` on the same line,
`gh release create` without `--draft` (a pre-release is a Test Version, published too), `gh release edit --draft=false`
or `--prerelease=false`, `gh workflow run` of the publishing workflow (`Publish a Version`, `publish-version.yml`, #559),
and a push of KaijuFlow's image (`ghcr.io/reyespascal/kaijuflow`, any letter case; only that workflow pushes it, spec
#554's review): `docker push`, `docker image push`, `docker manifest push`, `docker buildx imagetools create`, and a
build that pushes it (`--push`, `--output type=registry` or `push=true`); a build kept on this machine, `kaijuflow:test`
too, and a push of another image pass. A
bare name in a push counts as a Version tag only as `v<digit>...` (`voice-test-next` is a branch). Its known limits: a
GitHub release or tag made through `gh api`, `gh run rerun` of a publishing run, a workflow named by its number, an image
pushed by `docker buildx bake` or `docker compose push` (the name is in a file), a push
of a tag made in an earlier call (with push.followTags off, a plain push does not send it), and a branch named
`v<digit>...`, refused as a Version tag (`git push -u origin v3`; push it as `HEAD:refs/heads/v3`).
Also refused: AskUserQuestion, whatever it asks (rules.md, "Alerts and questions"; #608).

    python3 -I -m unittest discover -s tools/brain -p 'test_guard.py'
"""
import collections
import json
import os
import re
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import common  # noqa: E402
import versionfile  # noqa: E402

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


def _scan(text, i, closer, segments):
    """Scan `text` from `i` to the end of the substitution `closer` (`)` or a backtick) ends, or of the text (None), adding
    its commands to `segments` (see `_segments`): (the index after the closer, whether the closer was found)."""
    current, quote, depth, closed = [], None, 0, False
    while i < len(text):
        c = text[i]
        if c == '\\' and quote != "'":
            current.append(text[i:i + 2])
            i += 2
            continue
        if quote == "'":
            quote = None if c == "'" else quote
        elif c == '`' and closer == '`':
            closed = True
        elif text.startswith('$(', i) or c == '`':
            i = _scan(text, i + (2 if c == '$' else 1), ')' if c == '$' else '`', segments)[0]
            continue
        elif quote == '"':
            quote = None if c == '"' else quote
        elif c in '\'"':
            quote = c
        elif c == '(':
            depth += 1
        elif c == ')' and closer == ')' and not depth:
            closed = True
        elif c == ')':
            depth = max(depth - 1, 0)
        elif c in ';|\n' or text.startswith('&&', i):
            segments.append(''.join(current))
            current = []
            i += 2 if text.startswith(('&&', '||'), i) else 1
            continue
        i += 1
        if closed:
            break
        current.append(c)
    segments.append(''.join(current))
    return i, closed


def _segments(text):
    """The commands in `text`: cut at `;`, `&&`, `||`, `|` and newlines outside quotes. A `$( )` or backtick substitution
    runs (also inside double quotes), so it is a command of its own, left out of the one around it
    (`git push "$(git remote)" --tags` is `git remote` and `git push "" --tags`). Text in single quotes, in double quotes
    or escaped with `\\` is not cut: `git commit -m "x; git push origin v0.1.0"` is one command."""
    segments = []
    _scan(text, 0, None, segments)
    return [s.strip() for s in segments if s.strip()]


def _words(segment):
    try:
        return shlex.split(segment)
    except ValueError:
        return segment.split()


ASSIGNMENT = re.compile(r'[A-Za-z_]\w*=')
# The plain wrappers that run the command after them, each with its options that take a value.
WRAPPERS = {'env': {'-u', '--unset', '-C', '--chdir', '-S', '--split-string'}, 'command': set(), 'nohup': set(),
            'time': {'-f', '--format', '-o', '--output'}, 'sudo': {'-u', '-g', '-C', '-D', '-h', '-p', '-r', '-t', '-U', '-T'}}
SHELL_C = {'bash', 'sh', 'zsh', 'dash', 'ksh'}  # `<shell> -c '<cmd>'` runs <cmd>


def _command(words):
    """`words` from the command they run: without the env assignments and plain wrappers before it (`GIT_TRACE=1 git
    push`, `env X=1 git push`, `command`, `time`, `nohup`, `sudo -u brain`)."""
    i = 0
    while i < len(words):
        if ASSIGNMENT.match(words[i]):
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
                  "owner's alone, and only that workflow pushes KaijuFlow's image. Ask the owner to do it.")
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


# KaijuFlow's image (versionfile.IMAGE), by any registry spelling and in any letter case: the publishing workflow is
# the only one that pushes it (spec #554, story 43), so a push from this machine never replaces a published number's image.
KAIJUFLOW_IMAGE = re.compile(r'(?<![\w.-])(?:(?:ghcr\.io|(?:index\.)?docker\.io)/)?'
                             + re.escape(versionfile.IMAGE.split('/', 1)[1]) + r'(?![\w.-]|/)', re.I)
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


HEREDOC = re.compile(r'(?<!<)<<(-?)\s*([\'"]?)([\w.-]+)\2')
SHELLS = {'bash', 'sh', 'zsh', 'dash', 'ksh', 'fish', 'ssh', 'eval', 'xargs', 'source', 'exec'}  # a heredoc they read runs
DATA = {'cat', 'tee', 'git', 'gh'}  # a heredoc they read is stored, printed or sent as text (a commit message, a PR body)
SCRIPTS = {'python', 'python3', 'node'}  # with `-`, a heredoc they read is a script


def _heredoc_kind(line, segment):
    """How a heredoc opened in `segment` of `line` is judged: 'judge' (its body goes to a shell, or to a command not known
    to only store or print it: each line judged as a command), 'data' (stored or printed: skipped) or 'script' (a
    program on stdin: not judged as commands, but a test-folder path it names is refused, as with `python3 -c`)."""
    if any(os.path.basename(w) in SHELLS for s in _segments(line) for w in _words(s)):
        return 'judge'
    words = _command(_words(segment))
    command = os.path.basename(words[0]) if words else ''
    if command in SCRIPTS and '-' in words:
        return 'script'
    if command in DATA or any(re.match(r'1?>>?(?!&)', w) for w in words):
        return 'data'
    return 'judge'


MARK = re.compile('\0(\\d+)\0')  # put after a heredoc's marker on its line: the number of its body's substitutions
MARKED_HEREDOC = re.compile(HEREDOC.pattern + MARK.pattern)


def _heredoc_end(lines, i, tabs, marker):
    """(the line that ends the heredoc whose body starts at line `i`, the next line to read); the first is len(lines) when
    none does. `tabs`: `<<-`. With no line that is the marker alone, one that starts `EOF)` ends it, as bash has it inside
    `$( )`, and is read on from the `)`: the marker is taken off it in `lines`, spaces in its place."""
    ends = [line.lstrip('\t') if tabs else line for line in lines[i:]]
    if marker in ends:
        end = i + ends.index(marker)
        return end, end + 1
    for end, line in enumerate(ends, i):
        if line.startswith(marker + ')'):
            lines[end] = lines[end].replace(marker, ' ' * len(marker), 1)
            return end, end
    return len(lines), len(lines)


def _without_heredoc_bodies(text):
    """`text` with the bodies of the heredocs in it blanked, its length kept: a quote or `)` in one ends nothing."""
    lines, i = text.split('\n'), 0
    while i < len(lines):
        markers = HEREDOC.findall(lines[i])
        i += 1
        for tabs, _, marker in markers:
            end, after = _heredoc_end(lines, i, tabs, marker)
            lines[i:end] = [' ' * len(line) for line in lines[i:end]]
            i = after
    return '\n'.join(lines)


def _substitutions(body):
    """The commands in the `$( )` and backticks of a bare heredoc's body (`<<EOF`), which the shell runs before anything
    reads the text (#615). Quotes mean nothing in a body; a `\\` before the `$` or the backtick keeps it as text. One that
    seems not to end is judged to the end of the body, and what comes after its start is looked through as well."""
    commands, i = [], 0
    while i < len(body):
        if body[i] == '\\':
            i += 2
            continue
        opener = '$(' if body.startswith('$(', i) else '`' if body[i] == '`' else ''
        i += len(opener) or 1
        if opener:
            rest = body[i:]
            end, closed = _scan(_without_heredoc_bodies(rest), 0, ')' if opener == '$(' else '`', [])
            command = rest[:end - 1] if closed else rest
            commands.append(command if opener == '$(' else re.sub(r'\\([$`\\])', r'\1', command))
            i += end if closed else 0
    return commands


def _in_quotes(before):
    """Whether what follows `before`, the start of a segment, is inside quotes."""
    quote = None
    for m in re.finditer(r'\\.|[\'"]', before, re.S):
        if quote is None and m.group() in '\'"':
            quote = m.group()
        elif m.group() == quote or (quote == "'" and m.group() == "\\'"):  # a `\` in single quotes escapes nothing
            quote = None
    return quote is not None


def _split_heredocs(lines, substitutions):
    """(the lines judged as commands, the script bodies): a stored or printed heredoc body is left out (retro of #394). What
    the shell runs inside a bare heredoc's body, whatever reads it, goes in `substitutions` under the number its MARK holds.
    A `<<EOF` in quotes, or one whose end never comes, hides nothing: the lines after it are judged like any other (#615)."""
    judged, scripts, i = [], [], 0
    while i < len(lines):
        line = HEREDOC.sub(lambda m: f'{m.group(0)}\0{substitutions.append([]) or len(substitutions) - 1}\0', lines[i])
        judged.append(line)
        i += 1
        for segment in _segments(line):
            for m in MARKED_HEREDOC.finditer(segment):
                end, after = _heredoc_end(lines, i, m.group(1), m.group(3))
                body = lines[i:end]
                if not m.group(2):  # also when it may be no heredoc: `<<EOF` runs to the end of the command without one
                    substitutions[int(m.group(4))] = _substitutions('\n'.join(body))
                if end == len(lines) or _in_quotes(segment[:m.start()]):
                    continue
                i = after
                kind = _heredoc_kind(MARK.sub('', line), MARK.sub('', segment))
                if kind == 'judge':
                    inner, inner_scripts = _split_heredocs(body, substitutions)
                    judged += inner
                    scripts += inner_scripts
                elif kind == 'script':
                    scripts.append('\n'.join(body))
    return judged, scripts


def check_command(command, cwd, tagged=False):
    """The sentence that refuses this command line run from `cwd`, or None. `tagged`: a Version tag was made before it on
    the line, so a push in it publishes the tag."""
    substitutions = []
    judged, scripts = _split_heredocs(command.replace('\0', '').split('\n'), substitutions)
    if any(_names_test_folder(script, '') for script in scripts):
        return REFUSE_SECRET
    for segment in _segments('\n'.join(judged)):
        for run in (run for number in MARK.findall(segment) for run in substitutions[int(number)]):
            refused = check_command(run, cwd, tagged)
            if refused:
                return refused
        segment = MARK.sub('', segment)
        words = _command(_words(segment))
        inner = _shell_command(words)
        refused = check_command(inner, cwd) if inner is not None else None
        if refused:
            return refused
        git = _git(words)
        if (_pushes_version_tag(words) or (tagged and git and git.command == 'push') or _publishes_github_release(words)
                or _runs_publishing_workflow(words) or _pushes_kaijuflow_image(words)):
            return REFUSE_PUBLISH  # before a force push's: a Version tag moved by force is the owner's to move
        if _force_push(words):
            return REFUSE_FORCE_PUSH
        tagged = tagged or _makes_version_tag(words)
        if _ci_by_commit(words):
            return REFUSE_CI_BY_COMMIT
        if BRAIN_TOOL.match(segment):
            continue
        if (_names_test_folder(segment, words[0] if words else '') or _reaches_test_folder(words, cwd)
                or _reads_in_container(words, segment)):
            return REFUSE_SECRET
        if words[:1] == ['cd'] and words[1:2] != ['-']:
            cwd = _resolve(words[1] if len(words) > 1 else '~', cwd)
    return None


REFUSE_QUESTION_BOX = ('Questions to the owner are put in the chat, never in a question box (tools/brain/docs/rules.md, "Alerts and '
                       'questions"): write them in your message, at most four, each explained for someone who is not a '
                       'developer, and run `kf-ask "<question>"` beside it.')


def _protected_path(value, cwd):
    if not value:
        return False
    head = re.split(r'[*?\[{]', value, maxsplit=1)[0]
    return _place(_resolve(head, cwd)) is not None


def refusal(tool, tool_input, cwd=None):
    """The sentence that refuses this tool call, or None when it may go ahead. `cwd`: the call's folder (the payload's)."""
    cwd = cwd or os.getcwd()
    if tool == 'Bash':
        return check_command(tool_input.get('command') or '', cwd)
    if tool == 'AskUserQuestion':
        return REFUSE_QUESTION_BOX
    glob = tool_input.get('glob') or ''
    paths = ([tool_input.get('file_path')] if tool == 'Read'
             else [tool_input.get('path') or cwd] + ([glob] if glob.startswith(('/', '~', '$')) else []))  # else relative to path
    if tool in ('Read', 'Grep') and any(_protected_path(p, cwd) for p in paths):
        return REFUSE_SECRET
    return None


def main():
    try:
        call = json.load(sys.stdin)
        message = refusal(call.get('tool_name'), call.get('tool_input') or {}, call.get('cwd'))
    except (ValueError, AttributeError, TypeError):
        return 0
    if message:
        print(message, DO_NOT_REWORD, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
