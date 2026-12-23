"""Door 2 of the app's public repo (#753): the guard's part that keeps agents from going around door 1 (apppush.py, the check
before a push) and that searches the text `gh` sends there. guard.py gives it each simple command, in order.

To the app's repo (APP, by any address, remote, setting or alias that leads to it):
- A push goes only from the app's own clone (CLONE, its worktrees too), with its hook as cleancopy.py made it, and plainly: alone in
  its call (a `cd` before and `| tail` after are fine), with no setting, variable or wrapper before it and no --no-verify. Alone,
  since anything before it could take the hook away. `git send-pack` and its like run no hook: refused. Nor may Git's settings
  for the clone, its own or the laptop's, hold a program that runs during the push or an address it goes to instead (RUNS: a
  credential helper but gh's, core.sshCommand, remote.*.receivepack, a pushurl, ...): they run once the hook has passed.
- `gh` and `gh api` never write code there (contents, git, merges, forks, a pull request's merge, a ticket moved there), nor does curl.
- Any other text `gh` sends there, on the command line or in a file, goes through the clean test (cleansearch.py). It must be
  readable here: text from a pipe, `$( )` or a variable is refused, and the command stands alone in its call.
For every repo: a push or a `gh` write whose repo or folder cannot be read (`git push "$url"`) is refused, with the way to write it. A
variable set on the same line is read. So are `gh api graphql` changes to code, which name their repo by a number only.
Since #761 also: any repo but the app's made public or made anew as public, and another repo renamed, made from a template or moved
to the app's name; an option that runs other programs once the hook has passed (--exec-path, --receive-pack); a text from a file that
is a pipe or a link to stdin; and the account's own page and gists go through the clean test. Since #718's review also: a push by
a program's code given on the line or in a heredoc (`python3 -c`, `node -e`, `perl -e`, `python3 - <<E`) that names the app's repo
or runs in its clone, a web request whose method and address are in a `curl -K` file, and the clone's Git settings above.
Since the key lock also, `ck-owner`, the owner's own key for the app's repo, run by an agent (OWNERS_KEY): by its name or path, a
wildcard or `$'...'` that spells it, through a wrapper, `eval`, a shell's `-c` text or file, a `$( )` or variable that this line or
this laptop can make it (`x=$(which ck-owner); exec $x`), a shell fed from stdin, a here-string or `xargs` on a line that names it,
a program's code that runs a program and names it, `git rebase -x`, `submodule foreach` and an alias made for it; and gpg on its
locked key (`~/.config/ck-owner/`), and a copy or link of the script (`ln`, `cp`, `install`, `rsync`, `hash -p`). Reading it,
naming it (a grep, a message, a comment) and a command that starts with a `$( )` that cannot be it pass. A standalone Lair
`gh issue` or `gh pr` (`create`, `edit`, `comment`) command with a closed single-quoted heredoc body (`--body-file - <<'EOF'`
or `--body "$(cat <<'EOF'\n...\nEOF\n)"`, with no other commands, pipes, backticks, file redirects, wrappers or `$( )`, and
targeting another repo than the app's) passes without its heredoc body being scanned for `ck-owner` or the app's address (#1263).
Since #1285 also the owner's commands, `tools/brain/release.py` with any word (`open`, `ship`, `sign`, `finish`, `withdraw`), in the
same ways (RELEASE), and as a module, in Python's code or on its stdin. An agent may only practise, as one plain line: `python3 -I
tools/brain/release.py <word> <number> --practice`, with no variable, wrapper or wildcard, nothing but a `cd` before it and only
what AFTER names behind it. Its `--help`, reading it and naming it pass.

Everything else passes unseen, and reads always do. GitHub is never asked. When this part itself fails, only a push or a write that
could be the app's is refused.

Known limits (each one an agent's way around doors 1 and 2 on purpose; door 1, door 3 and the lookout stay):
- a program that pushes from a file (`python3 x.py`, `make`), through a pipe (`... | bash`), or by words it builds (`'pu' + 'sh'`);
- a push on another computer (ssh), a command in an array or a shell function's arguments, another program called git;
- a function, alias or variable a shell's start-up file gives git, and curl's own ~/.curlrc;
- a text changed through graphql by its number, text in a project, another name GitHub forwards to the app's repo;
- `ck-owner` run from a file (`python3 x.py`, a script), from a pipe into a shell on a line that does not name it (`cat f | bash`),
  by a name built at run time (`$(printf 'ck-%s' owner)`, `"ck-" + "owner"` in code, `ck-{owner,}`), a copy made by another
  program (`cat > f`, `tee`), and its locked key read by another program than gpg; the owner's passphrase box still asks;
- `release.py` run in ways like those last ones, moved first, or started by a program this file does not know (another launcher than
  uv, pipx, coverage and ipython; a scheduler, an editor); without the owner's key it stops before it changes anything;
- the guard's own files and the main checkout's door 1 (apppush.py, cleansearch.py, its word lists) changed by the Edit or Write
  tool: the guard sees only Bash, Read and Grep, and a guard an agent can edit is no sandbox;
- sessions started outside this repo, which have no guard.
"""
import fnmatch
import glob
import json
import os
import posixpath
import re
import shlex
import subprocess
import urllib.parse

import mainguard
import shellread

OWNER, NAME = 'offbeatorphan', 'codename-kaiju'
APP = re.compile(rf'(?<![\w.-]){OWNER}/+(?:\./+)*{NAME}(?:\.git)?(?![\w.-])', re.I)
CLONE = '~/code/Codename-Kaiju'  # cleancopy.FOLDER, written out: a guard that cannot start refuses every call
SECONDS = 5

ONE_WAY = ("The app's public repo only gets clean copies, through the check before the push. The one way: `tools/brain/cleancopy.py` makes the copy, "
           "and the owner brings it in with their own key: first to a branch with its pull request, typing "
           "`ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/release.py open X.Y.Z` in a terminal window of their own, and once GitHub's tests passed the same commit to main, with `ship` "
           "in place of `open` (DEVELOPING.md, \"How a Version is made\").")
# Only the owner puts anything into the app's public repo (rules.md, "Only the owner pushes to the app's public repo"): a push that
# passes every other check is still not an agent's, so it is handed to the owner, whose own terminal has no guard. The Lair's folder is freshfolder.FOLDER, written out as CLONE is.
REFUSE_OWNER = ("Only the owner pushes to the app's public repo, never an agent, even with their yes. This push passes the other checks: "
                "hand the owner their own command, which makes the push: `ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/release.py open X.Y.Z` in a terminal window of their own for a new copy, which goes "
                "to a branch first, and `ship` in place of `open` once its tests passed (DEVELOPING.md, \"How a Version is made\").")
# `ck-owner` unlocks the owner's own key for the app's public repo with their passphrase, for one command; the agents' key cannot write there.
REFUSE_OWNERS_KEY = ("Only the owner types `ck-owner`: it unlocks their own key for the app's public repo with their "
                     "passphrase, so no agent runs it, even with their yes. Hand them the command instead, as `ck-owner <the command>`, for a terminal window of their own.")
# The owner's commands (release.py): each puts something into the app's public repo, or takes it away.
REFUSE_RELEASE = ("Only the owner types the commands of `tools/brain/release.py`: they change the app's public repo. Hand them the line, for a terminal window of their own, as "
                  '`ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/release.py <word> <number>`. An agent may only practise, which changes nothing, with exactly '
                  'this line in a call of its own: `python3 -I tools/brain/release.py <word> <number> --practice`.')
REFUSE_PUSH = 'This push to the app\'s public repo is refused: {}. ' + ONE_WAY
REFUSE_CODE = 'This would change code or move things in the app\'s public repo without the check before a push. ' + ONE_WAY
REFUSE_TEXT = ("The clean test says no to this text for the app's public repo or its account: {}. Nothing old or private goes there: write it without that. "
               'A text that could not be read goes in a file (the Write tool), given with --body-file, --notes-file or --input, the command alone in its call.')
REFUSE_UNSEEN = ("The guard cannot see which repo this goes to, and the app's public repo is closed. The way: the same command with the folder and the "
                 'remote or repo written out (`git -C /folder push origin branch`, `gh ... -R owner/name`), in a call of its own.')
REFUSE_PUBLIC = ("This would make a repo public, or make a new public one. Only the app's public repo and the Lair are public: every other repo of the "
                 "account stays private, as anything old in them leads to the app (#761). If the owner wants it, the owner does it on GitHub's website.")
REFUSE_FAILED = ("The guard's part for the app's public repo failed on this ({}), and it may go there, so it is refused. Tell the lead.")

ASSIGNMENT = re.compile(r'([A-Za-z_]\w*)\+?=(.*)', re.S)
REDIRECT = re.compile(r'(\d*(?:&>>?|<<<|<<-?|>>|>\||<>|[<>]&?))(\S*)')
VARIABLE = re.compile(r'\$(?:\{(\w+)\}|(\w+))')
BLIND = re.compile(r'\$[\w{(@*]|`')  # what is only known when it runs
SETTERS = {'export', 'declare', 'typeset', 'readonly', 'local'}
WRAPPERS = {'env', 'command', 'builtin', 'exec', 'eval', 'time', 'nohup', 'sudo', 'doas', 'timeout', 'nice', 'ionice', 'chrt', 'taskset', 'stdbuf',
            'setsid', 'flock', 'xargs', 'parallel', 'watch', 'script', 'strace', 'unshare', 'systemd-run', 'systemd-inhibit', 'busybox', 'chronic',
            'find', 'unbuffer'}
SHELLS = {'bash', 'sh', 'zsh', 'dash', 'ksh', 'fish'}  # each runs its `-c` text, a file it is given or what comes on stdin (guard.py's too)
# The wrappers' options whose value is the next word (`sudo -u brain`, `xargs -I {}`, `timeout -s KILL`); `-I{}` holds its own.
VALUE_OPTIONS = set('''-u -U -g -C -D -h -p -r -t -T -n -s -k -L -P -d -a -I -E -f -o -c -w -S --user --group --chdir --unset --split-string --signal
    --kill-after --format --output --max-args --max-procs --max-lines --delimiter --arg-file --replace --adjustment --prompt --role --type
    --close-from --host --other-user --working-directory --unit --property --setenv --uid --gid --nice --interval --timeout'''.split())
# Each wrapper's own options that take a value, so a flag of one (`time -p`, `setsid -f`, `sudo -n`, `systemd-run --user`) never
# eats the command after it (#822's review); read as getopt reads them (`sudo -nu brain`: `-n`, then `-u brain`). A wrapper not
# here falls back on VALUE_OPTIONS.
WRAPPER_VALUES = {name: set(options.split()) for name, options in {
    'env': '-u -C -S -a --unset --chdir --split-string --argv0', 'command': '', 'builtin': '', 'exec': '-a', 'eval': '',
    'time': '-f -o --format --output', 'nohup': '', 'chronic': '', 'unbuffer': '', 'busybox': '', 'setsid': '', 'taskset': '',
    'sudo': '-u -g -C -D -h -p -r -t -T -U -R --user --group --chdir --prompt --role --type --close-from --host --other-user '
            '--command-timeout --chroot',
    'doas': '-u -C', 'timeout': '-s -k --signal --kill-after', 'nice': '-n --adjustment',
    'ionice': '-c -n -p -P -u --class --classdata --pid --pgid --uid', 'chrt': '-T -P -D --sched-runtime --sched-period --sched-deadline',
    'stdbuf': '-i -o -e --input --output --error', 'flock': '-w -E -c --wait --timeout --conflict-exit-code --command',
    'xargs': '-a -d -E -I -L -n -P -s --arg-file --delimiter --max-args --max-procs --max-chars --max-lines --process-slot-var',
    'watch': '-n -q --interval --equexit',
    'script': '-c -E -I -O -B -T -m -o --command --echo --log-in --log-out --log-io --log-timing --logging-format --output-limit',
    'strace': '-e -o -p -s -u -E -a -b -I -O -S -P -X --trace --signal --output --attach --string-limit --user --env',
    'unshare': '-S -G -R -w --setuid --setgid --root --wd --map-user --map-group --map-users --map-groups --propagation --setgroups',
    'systemd-run': '-u -p -E -H -M -C --unit --property --setenv --uid --gid --nice --host --machine --description --slice '
                   '--working-directory --on-active --on-boot --on-startup --on-unit-active --on-unit-inactive --on-calendar '
                   '--on-clock-change --on-timezone-change --timer-property --path-property --socket-property --service-type --capsule',
    'systemd-inhibit': '--what --who --why --mode'}.items()}
TAKES_TEXT = {'env', 'eval', 'watch', 'flock', 'script', 'parallel', *SHELLS}  # a command line as one word
OWNERS_KEY = re.compile(r'(?<![\w.-])ck-owner(?![\w.-])')
RELEASE = re.compile(r'(?<![\w.-])release\.py(?![\w.-])')
RELEASE_WORD = r'(?:open|ship|sign|finish|withdraw)'
RELEASE_LINE = re.compile(r'(?<![\w.-])release\.py[\'"]?\s+' + RELEASE_WORD + r'\b(?![^;&|\n]*--practice)')
STARTERS = {'uv', 'pipx', 'coverage'}  # with `run`: a program that starts another, or a Python file
START_VALUES = {'--with', '--python', '-p', '--directory', '--project', '--group', '--extra', '--env-file', '--spec', '--source', '--rcfile', '--data-file'}
TYPISTS = {'tmux', 'screen', 'ssh'}  # what they are given as text is typed or run as a line elsewhere
LATER = {'at', 'batch', 'make', 'gmake'}  # run lines that come to them through a pipe or a heredoc
# Python's code that takes release.py in as a module, and what in it runs a file
RELEASE_IN_CODE = re.compile(r'\bimport\s+(?:[\w.]+\s*,\s*)*(?:tools\.brain\.)?release\b(?!\.)|\bfrom\s+(?:tools\.brain\.)?release\s+import\b'
                             r'|\bfrom\s+tools\.brain\s+import\s[^\n;]*\brelease\b|(?:import_module|__import__|run_module)\W+(?:tools\.brain\.)?release\b')
RUNS_A_FILE = re.compile(r'\b(?:run_path|exec|spec_from_file_location|SourceFileLoader)\b')
READS_A_FILE = {'py_compile', 'compileall', 'unittest', 'ast', 'tokenize', 'ruff', 'mypy', 'pyflakes', 'pycodestyle'}  # as `python3 -m`
SOURCES = {'source', '.', *SHELLS}  # each runs a file it is given
COPIES = {'ln', 'cp', 'install', 'rsync'}  # each makes a copy or a link that runs as ck-owner does
AFTER = {'tail', 'head', 'cat', 'grep', 'echo', 'true', 'cd'}  # what may stand after a push to the app's repo: none of them writes a file

GIT_VALUES = {'-C', '-c', '--git-dir', '--work-tree', '--namespace', '--config-env', '--attr-source'}
PUSHES = {'push', 'send-pack', 'http-push'}
# Git's own commands that push nothing. Any other word may be an alias.
QUIET = set('''add am apply archive bisect blame branch bundle cat-file check-ignore checkout cherry cherry-pick clean clone commit commit-tree config
    count-objects describe diff diff-index diff-tree fetch for-each-ref format-patch fsck gc grep hash-object help init log ls-files ls-remote ls-tree
    merge merge-base merge-file merge-tree mv name-rev notes pull range-diff read-tree rebase reflog remote reset restore rev-list rev-parse revert rm
    shortlog show show-ref sparse-checkout stash status submodule switch symbolic-ref tag update-index update-ref var version whatchanged worktree
    write-tree'''.split())
MAKES = {'clone', 'init', 'worktree', 'remote'}  # a folder or remote that is not there yet when the guard looks

GH_REPO_COMMANDS = {'pr', 'issue', 'release', 'repo', 'label', 'run', 'workflow', 'variable', 'secret', 'cache', 'ruleset', 'attestation'}
GH_READS = {'view', 'list', 'ls', 'status', 'diff', 'checks', 'clone', 'download', 'checkout', 'watch', 'verify', 'verify-asset', 'set-default', 'check', 'trusted-root'}
GH_ELSEWHERE = {'alias', 'auth', 'browse', 'codespace', 'completion', 'config', 'copilot', 'extension', 'gist', 'gpg-key', 'help', 'licenses', 'org',
                'preview', 'project', 'search', 'ssh-key', 'status', 'version', 'co'}
GH_CODE = {('pr', 'merge'), ('pr', 'update-branch'), ('pr', 'revert'), ('issue', 'transfer'), ('issue', 'develop'), ('repo', 'sync'), ('repo', 'fork'),
           ('repo', 'rename')}
GH_TEXTS = re.compile(r'-[btndmsSqf]|--(?:body|title|notes|description|message|subject|search|jq|template|raw-field|json|label|add-label)')
API_CODE = re.compile(r'(?:contents|git|merges|merge-upstream|forks|generate|transfer|import)(?:/|$)|pulls/\d+/(?:merge|update-branch)$|branches/.+/rename$')
GRAPHQL_CODE = re.compile(mainguard.MUTATIONS.pattern + r'|\b(createRef|revertPullRequest|updatePullRequestBranch|transferIssue|cloneTemplateRepository)\b')
# A program given its code on the line or in a heredoc (`python3 -c`, `node -e`, `python3 - <<E`): the guard cannot read what it runs.
PROGRAMS = {'python', 'pypy', 'node', 'nodejs', 'perl', 'ruby', 'php', 'bun', 'deno', 'lua', 'tclsh', 'awk', 'gawk', 'mawk', 'pwsh', 'tsx', 'ts-node'}
# What in a program's code runs another program (`os.system`, `subprocess`, `execSync`, perl's `exec`, awk's `system`, a pipe beside a
# quote: perl's `open(F, "x |")`, awk's `print | "sh"`); in perl, ruby and php, backticks too (in node they are plain text).
RUNS_A_PROGRAM = re.compile(r'\b(?:system|exec\w*|spawn\w*|[Pp]open\d?|subprocess|child_process|shell_exec|passthru|proc_open|qx|getoutput|getline|Command)\b'
                            r'|\|\s*["\']')
BACKTICKS = {'perl', 'ruby', 'php'}
WEB = {'curl', 'wget', 'http', 'https', 'xh'}
WEB_WRITE = re.compile(r'(?:-[a-zA-Z]*[XdFT]|--(?:request|data|json|form|upload|post|method|body)).*|POST|PUT|PATCH|DELETE', re.S)
WEB_CONFIG_WRITE = re.compile(r'(?m)^\s*-{0,2}(?:request|data[\w-]*|json|form[\w-]*|upload-file|post[\w-]*|method|body[\w-]*|[XdFT])\b')
WEB_GITHUB = re.compile(r'api\.github\.com/+(?:graphql|repositories)\b', re.I)

# Git's settings that run a program, or send the push elsewhere, once the hook has passed, as --receive-pack does (#718's review):
# {a setting, as `git config --list` names it: the values it may have}. A push from the clone with any other value is refused.
# cleancopy.py sets none of them; `gh auth setup-git` sets the laptop's credential helper.
RUNS = {r'credential(?:\..+)?\.helper': r'|!(?:/usr/bin|/usr/local/bin|/bin|/snap/bin)/gh auth git-credential',
        r'core\.(?:sshcommand|gitproxy|askpass|alternaterefscommand)|gpg(?:\..+)?\.program|filter\..+\.(?:clean|smudge|process)|diff\..+\.(?:textconv|command)': '',
        r'remote\..+\.(?:receivepack|uploadpack|vcs|pushurl)|url\..+\.(?:insteadof|pushinsteadof)': '',
        r'core\.fsmonitor': r'(?i)false|no|off|0|', r'protocol\.ext\.allow': r'never'}

THEIRS, OTHER, UNSEEN = 'the app', 'another repo', 'not seen'
LAIR_GH_HEREDOC_ACTIONS = {('issue', 'create'), ('issue', 'edit'), ('issue', 'comment'),
                           ('pr', 'create'), ('pr', 'edit'), ('pr', 'comment')}
SINGLE_QUOTED_HEREDOC = re.compile(r"<<-?\s*'[^'\s]+'")
PLAIN_CAT_HEREDOC = re.compile(r"^cat\s+<<-?\s*'[^'\s]+'$")


def is_app(address):
    return bool(APP.search(urllib.parse.unquote(address or '')))


def ask(folder, *command, env=None):
    """What git says, run in `folder`; None when it says no. One that takes too long raises: that is no answer."""
    try:
        done = subprocess.run(['git', *command], cwd=folder, env={**os.environ, **(env or {})}, capture_output=True, text=True, errors='replace',
                              timeout=SECONDS, stdin=subprocess.DEVNULL)
    except TimeoutError:  # the guard's own clock (an OSError too): it refuses the call
        raise
    except (OSError, ValueError):
        return None
    return None if done.returncode else done.stdout


def takes_value(wrapper, option):
    """Whether the wrapper's `option` takes the next word as its value (`sudo -u brain`, `sudo -nu brain`; not `sudo -n`,
    `sudo -ubrain` or `--user=brain`)."""
    if not re.match(r'-[^-\d]|--.', option) or '=' in option:
        return False
    table = WRAPPER_VALUES.get(wrapper)
    if table is None:
        return option in VALUE_OPTIONS
    if option.startswith('--'):
        return option in table
    for i, letter in enumerate(option[1:], 2):  # a group of letters: the first that takes a value takes the rest, or the next word
        if '-' + letter in table:
            return i == len(option)
    return False


def shell_input(words):
    """What a shell (`words[0]`, or `source`) runs: ('text', its `-c` text, None when none follows), ('file', the file),
    ('stdin', None): no file, or `-s`, or ('none', None) for `--version`. Only the first word that is no option is the file; those
    after it are its arguments."""
    args, i, stdin = words[1:], 0, False
    while i < len(args):
        arg = args[i]
        if arg == '--':
            i += 1
            break
        if arg in ('--version', '--help'):
            return 'none', None
        if re.fullmatch(r'[-+][abd-zA-Z]*[oO]|--(?:rcfile|init-file|init-command)', arg):
            i += 2
            continue
        if not re.match(r'[-+].', arg):
            break
        if re.fullmatch(r'-[a-zA-Z]*c[a-zA-Z]*|--command', arg) and words[0] in SHELLS:
            return 'text', args[i + 1] if i + 1 < len(args) else None
        stdin = stdin or re.fullmatch(r'-[a-zA-Z]*s[a-zA-Z]*', arg) is not None
        i += 1
    return ('stdin', None) if stdin or i >= len(args) else ('file', args[i])


def _end(text, i, quoted=False):
    """Where the quote, `$( )`, `${ }`, `<( )` or backtick that starts at `i` ends; None when none starts there. `quoted`: inside
    double quotes, where `'` is a plain letter."""
    c, two = text[i], text[i:i + 2]
    if c == '\\':
        return min(i + 2, len(text))
    if c == "'" and not quoted:
        j = text.find("'", i + 1)
        return len(text) if j < 0 else j + 1
    if c in '"`' or two == "$'" and not quoted:
        j, closer = i + (2 if c == '$' else 1), "'" if c == '$' else c
        while j < len(text) and text[j] != closer:
            j = (_end(text, j, True) if c == '"' and text[j] in '\\`$' else None) or (j + 2 if text[j] == '\\' else j + 1)
        return min(j + 1, len(text))
    if two in ('$(', '${', '<(', '>('):
        opener, closer, depth, j = two[1], '}' if two == '${' else ')', 1, i + 2
        while j < len(text) and depth:
            end = _end(text, j) if text[j] in '\\\'"`$<>' else None
            if end:
                j = end
                continue
            depth += {opener: 1, closer: -1}.get(text[j], 0)
            j += 1
        return j
    return None


def raw_words(text):
    """The words of a command as written, each whole with its quotes, `$( )` and backticks; `;`, `|`, `&`, `(`, `)` and a comment
    end a word, as do blanks."""
    words, word, i = [], '', 0
    while i < len(text):
        c = text[i]
        if c == '#' and not word:
            i = text.find('\n', i) if '\n' in text[i:] else len(text)
            continue
        end = _end(text, i)
        if end:
            word, i = word + text[i:end], end
            continue
        if c in ' \t\n;|()' or c == '&' and not (word.endswith(('>', '<')) or text[i + 1:i + 2] == '>'):
            words += [word] if word else []
            word, i = '', i + 1
            continue
        word, i = word + c, i + 1
    return words + ([word] if word else [])


def names_it(word):
    """Whether the file `word` runs is ck-owner: by its name, or a wildcard that matches it (`~/.local/bin/ck-own?r`)."""
    name = os.path.basename(word)
    return bool(OWNERS_KEY.fullmatch(name) or re.search(r'[*?[]', name) and fnmatch.fnmatchcase('ck-owner', name))


ANSI_C = {'a': '\a', 'b': '\b', 'e': '\x1b', 'E': '\x1b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t', 'v': '\v'}


def ansi_c(text):
    """The text of a `$'...'` as bash gives it: `\\x63k-owner` is `ck-owner`."""
    def one(m):
        escape = m[1]
        if escape[0] in 'xuU':
            return chr(min(int(escape[1:], 16), 0x10ffff)) if len(escape) > 1 else m[0]
        if escape[0] in '01234567':
            return chr(int(escape, 8) & 0xff)
        if escape[0] == 'c':
            return chr(ord(escape[1:] or '@') & 0x1f)
        return ANSI_C.get(escape, escape)
    return re.sub(r'\\(x[0-9a-fA-F]{0,2}|u[0-9a-fA-F]{0,4}|U[0-9a-fA-F]{0,8}|[0-7]{1,3}|c.?|.)', one, text, flags=re.S)


def unquote(word):
    """`word` as the shell gives it to the command, its quotes taken away; what is only known when it runs is left as written."""
    out, i = '', 0
    while i < len(word):
        end = _end(word, i)
        if not end:
            out, i = out + word[i], i + 1
        elif word[i] == '\\':
            out, i = out + word[i + 1:end], end
        elif word[i] == "'":
            out, i = out + word[i + 1:end - 1], end
        elif word[i:i + 2] == "$'":
            out, i = out + ansi_c(word[i + 2:end - 1]), end
        elif word[i] == '"':
            out, i = out + re.sub(r'\\([$`"\\])', r'\1', word[i + 1:end - 1]), end
        else:
            out, i = out + word[i:end], end
    return out


class _Call:
    """One command as it is judged: its words (from the command itself on), the variables set before it, the files it writes to."""

    def __init__(self, text, raw, cwd):
        try:
            words = shlex.split(text)
        except ValueError:
            words = text.split()
        self.cwd, self.text, self.raw, self.env, self.words, self.writes = cwd, text, raw, {}, [], False
        self.blind = bool(re.search(r'\$\(|`|\$\{[ \t\n|]|<\(', raw))  # something in it is only known when it runs
        self.wrapped = self.piped = False
        self.appends = set()  # the variables it adds to (`c+=x`)
        self.stdin = ''  # the heredocs it reads
        while words:
            word = words.pop(0)
            redirect, setting = REDIRECT.fullmatch(word), ASSIGNMENT.fullmatch(word)
            if redirect:
                to = redirect[2] or (words.pop(0) if words else '')
                self.writes = self.writes or '>' in redirect[1] and not (redirect[1].endswith('&') and re.fullmatch(r'\d+|-', to)) and to != '/dev/null'
            elif setting and not self.words:
                self.env[setting[1]] = None if self.blind and not setting[2] else setting[2]
                self.appends.update([setting[1]] if word.startswith(f'{setting[1]}+=') else [])
            else:
                self.words.append(word)

    @property
    def name(self):
        return os.path.basename(self.words[0]) if self.words else ''


class App:
    """Judges the commands of one Bash call, in their order."""

    def __init__(self):
        self.set = {}  # the variables set so far; None: to something only known when it runs
        self.said = {}  # the text of each command that set them, as written
        self.before = []  # the commands so far but `cd`
        self.folders = []  # where the call has been
        self.lost = self.made = self.sent = False  # in a folder not known; a clone or remote made on this line; the app's repo written to
        self.practised = False  # release.py's practice mode stands on the line
        self.main = mainguard.Main()  # the main guard reads each git and gh call as this reads it: variables, wrappers and aliases (#718's review)

    def is_standalone_lair_gh_heredoc(self, command, cwd):
        """Whether this Bash call is strictly a standalone Lair `gh issue` / `gh pr` (`create`, `edit`, `comment`)
        whose body comes from a closed single-quoted heredoc (`--body-file - <<'EOF'` or `--body "$(cat <<'EOF'...)"`),
        with no other commands, pipes, backticks, file redirects, wrappers, env assignments, or extra `$( )` (#1263)."""
        if self.before or self.sent or self.lost or self.made:
            return False
        reader = command.reader
        cmds = reader.commands
        if not cmds or any(c.reader is not reader for c in cmds):
            return False
        if len(cmds) == 1:
            gh_cmd = cmds[0]
            if gh_cmd is not command or len(gh_cmd.heredocs) != 1:
                return False
            h = gh_cmd.heredocs[0]
            if h.bare or not h.ended or h.carried or not SINGLE_QUOTED_HEREDOC.search(gh_cmd.text):
                return False
            raw_head = reader.text[gh_cmd.start:gh_cmd.end]
            if reader.text[:gh_cmd.start].strip() or re.search(r'\$\(|`|<[(]|>[(]|[;|&]', raw_head):
                return False
            gh_call = _Call(gh_cmd.text, raw_head, self.folder(cwd))
            if gh_call.blind or gh_call.writes or gh_call.env or gh_call.words[:1] != ['gh']:
                return False
            words = gh_call.words[1:]
            has_body_stdin = (any(a in ('--body-file', '-F') and b == '-' for a, b in zip(words, words[1:]))
                              or any(w in ('--body-file=-', '-F-') for w in words))
            if not has_body_stdin:
                return False
        elif len(cmds) == 2:
            cat_cmd, gh_cmd = cmds
            if command not in (cat_cmd, gh_cmd):
                return False
            if not (gh_cmd.start <= cat_cmd.start and cat_cmd.end <= gh_cmd.end):
                return False
            if reader.text[:gh_cmd.start].strip() or reader.text[gh_cmd.end:].strip():
                return False
            if reader.text[cat_cmd.start - 2:cat_cmd.start] != '$(' or len(gh_cmd.heredocs) != 0:
                return False
            if len(cat_cmd.heredocs) != 1 or not PLAIN_CAT_HEREDOC.fullmatch(cat_cmd.text):
                return False
            h = cat_cmd.heredocs[0]
            if h.bare or not h.ended or h.carried:
                return False
            if re.search(r'\$\(|`|<[(]|>[(]', gh_cmd.text):
                return False
            gh_call = _Call(gh_cmd.text, gh_cmd.text, self.folder(cwd))
            if gh_call.blind or gh_call.writes or gh_call.env or gh_call.words[:1] != ['gh']:
                return False
            words = gh_call.words[1:]
            has_body_flag = any(w in ('--body', '-b') or w.startswith(('--body=', '-b=')) for w in words)
            if not has_body_flag:
                return False
        else:
            return False
        return self._is_lair_gh_issue_or_pr(gh_call)

    def _is_lair_gh_issue_or_pr(self, call):
        """Whether `call` (already verified plain `gh` with no env/writes/blindness) is an `issue`/`pr` `create|edit|comment`
        strictly targeting a repo other than the app's public repo (never THEIRS, never UNSEEN)."""
        words, repos, places, command, before = call.words[1:], [], [], [], ''
        for i, word in enumerate(words):
            named = re.fullmatch(r'-[a-zA-Z]*R=?(.*)|--repo(?:=(.*))?', word, re.S)
            if named:
                repos.append(named[1] or named[2] or (words[i + 1] if i + 1 < len(words) else ''))
            elif not word.startswith('-') and not re.fullmatch(r'-[a-zA-Z]*R|--repo', before):
                command.append(word)
                if not GH_TEXTS.fullmatch(before):
                    places.append(word)
            before = word
        if tuple((command + ['', ''])[:2]) not in LAIR_GH_HEREDOC_ACTIONS:
            return False
        if any(map(is_app, places + repos)):
            return False
        if repos:
            return not any(not r or BLIND.search(r) for r in repos)
        return self.base(call) is OTHER

    def refusal(self, command, cwd):
        """The sentence that refuses `command` (a shellread.Command) run from `cwd`, or None."""
        raw = command.reader.text[command.start:command.end]
        try:
            if self.is_standalone_lair_gh_heredoc(command, cwd):
                return None
            call = _Call(command.text, raw, cwd)
            call.stdin = '\n'.join(heredoc.body for heredoc in command.heredocs)
            return self.judge(call, command.reader.text)
        except TimeoutError:
            raise
        except Exception as e:  # noqa: BLE001  a fault here never stops work on other repos, nor lets a push to the app's through
            if self.may_be_the_apps(raw, command.reader.text, cwd):
                return REFUSE_FAILED.format(type(e).__name__)
            return self.main.refusal(_Call(command.text, raw, cwd).words, cwd)  # the words as written; a fault in it refuses the call (guard.py)

    @staticmethod
    def may_be_the_apps(raw, whole, cwd):
        """As simple as can be: for when the rest failed."""
        if not re.search(r'\b(?:push|send-pack|gh|curl|wget)\b', raw):
            return False
        if re.search(NAME, f'{whole} {cwd}', re.I):
            return True
        try:
            settings = ask(cwd, 'config', '--list')
        except subprocess.TimeoutExpired:
            settings = None
        return bool(settings and is_app(settings) or re.search(r'\b(?:push|send-pack)\b', raw) and (settings is None or BLIND.search(raw)))

    # ----------------------------------------------------------------------- the line so far

    def expand(self, word, env=None):
        def value(m):
            name = m[1] or m[2]
            known = {**os.environ, **self.set, **(env or {})}.get(name)
            return m[0] if known is None else known
        return VARIABLE.sub(value, word)

    def folder(self, cwd):
        """guard.py's folder with this line's variables in it (`d=/x; cd $d`)."""
        head, dollar, tail = cwd.partition('/$')
        return os.path.normpath(os.path.join(head or '/', os.path.expanduser(self.expand('$' + tail)))) if dollar else cwd

    def judge(self, call, whole, depth=0):
        if depth > 8:
            raise RecursionError
        call.cwd = self.folder(call.cwd)
        if call.cwd not in self.folders:
            self.folders.append(call.cwd)
        call.words = [self.expand(w) for w in call.words]
        name = call.name
        if not call.words or name in SETTERS:
            for word, setting in ((w, ASSIGNMENT.fullmatch(w)) for w in call.words[1:]):
                if setting:
                    call.env[setting[1]] = None if call.blind and not setting[2] else setting[2]
                    call.appends.update([setting[1]] if word.startswith(f'{setting[1]}+=') else [])
            for k, v in call.env.items():
                old = self.set[k] if k in self.set else os.environ.get(k, '')
                self.set[k] = None if v is None or k in call.appends and old is None else (old if k in call.appends else '') + self.expand(v)
            for k in call.env:
                self.said[k] = self.said.get(k, ()) + (call.raw or call.text,)
        if name in ('cd', 'pushd', 'popd') and not call.writes:
            self.go(call, whole)
            return None
        if self.practised and (name not in AFTER or call.writes):
            return REFUSE_RELEASE
        if self.sent and (name not in AFTER or call.writes):
            return REFUSE_PUSH.format('another command stands beside it in this call')
        refused = self.one(call, whole, depth)
        if depth == 0:
            self.before.append(call.text)
        return refused

    def go(self, call, whole):
        to = next((w for w in call.words[1:] if not w.startswith('-')), '')
        if call.blind and 'git rev-parse --show-toplevel' not in whole or BLIND.search(to):
            self.lost = True
        elif to.startswith(('/', '~')):
            self.lost = False
        if call.name == 'pushd' and to:
            self.folders.append(os.path.normpath(os.path.join(call.cwd, os.path.expanduser(to))))

    def one(self, call, whole, depth):
        name = call.name
        if self.owners_key(call, whole):
            return REFUSE_OWNERS_KEY
        if self.release(call, whole):
            self.practised = self.practice(call, depth)
            return None if self.practised else REFUSE_RELEASE
        if name in WRAPPERS:
            return self.wrapper(call, whole, depth)
        if name.startswith('git-'):
            call.words[:1] = ['git', name[4:]]
            name = 'git'
        if name in ('git', 'gh'):
            refused = self.main.refusal(call.words, call.cwd, {**os.environ, **self.set, **call.env}.get('GH_REPO'))
            if refused:
                return refused
        if name == 'git':
            return self.git(call, whole, depth)
        if name == 'gh':
            return self.gh(call)
        if re.sub(r'[\d.]+$', '', name) in PROGRAMS:
            return self.program(call)
        if name in WEB:
            sent, writes = ' '.join(call.words), any(map(WEB_WRITE.fullmatch, call.words[1:]))
            for text in self.web_configs(call):
                if text is None:
                    return REFUSE_UNSEEN
                sent, writes = f'{sent}\n{text}', writes or bool(WEB_CONFIG_WRITE.search(text))
            if writes and 'github' in sent.lower() and (is_app(sent) or WEB_GITHUB.search(sent)):
                return REFUSE_CODE
        return None

    def owners_key(self, call, whole):
        """Whether `call` runs `ck-owner`: by its name or path, as a file a shell runs, or as a command only known when it runs that
        may be it (`$(command -v ck-owner) ...`, `x=$(which ck-owner); $x ...`). Wrappers come here with the words after them."""
        head, plain = self.head(call), []
        rest = list(head)
        while rest:
            redirect, word = REDIRECT.fullmatch(rest[0]), rest.pop(0)
            if redirect and not redirect[2] and rest:
                rest.pop(0)
            elif not redirect:
                plain.append(unquote(word))
        for words in (call.words, plain):
            if words and names_it(words[0]):
                return True
            if words and os.path.basename(words[0]) in SOURCES:
                kind, given = shell_input([os.path.basename(words[0]), *words[1:]])
                if kind == 'file' and names_it(given):
                    return True
                # what it runs comes from stdin, `xargs` or a variable: on a line that names ck-owner, it may be it
                if (kind == 'stdin' or kind == 'text' and (given is None or given == '{}' or BLIND.search(given))) and OWNERS_KEY.search(whole):
                    return True
        # its locked key, which gpg's own passphrase box would open with no word of what it runs (also from a pipe on a line that
        # names its folder), and a copy or link of it
        name = os.path.basename(plain[0]) if plain else call.name
        if re.fullmatch(r'gpg\d?', name) and ('ck-owner' in ' '.join([*head, call.cwd]) or re.search(r'\.config/+ck-owner', whole)):
            return True
        if (name in COPIES or name == 'hash' and '-p' in plain) and any(names_it(w) for w in plain[1:] if not w.startswith('-')):
            return True
        return bool(head and BLIND.search(head[0]) and self.may_be_it(head[0], whole))

    def release(self, call, whole):
        """Whether `call` runs release.py, the owner's commands: by itself, by Python, or as something only known when it runs that may
        be it. Wrappers come here with the words after them, as for `owners_key`."""
        rest, plain = list(self.head(call)), []
        while rest:
            redirect, word = REDIRECT.fullmatch(rest[0]), rest.pop(0)
            if redirect and not redirect[2] and rest:
                rest.pop(0)
            elif not redirect:
                plain.append((unquote(word), word))
        if not plain and call.name in ('xargs', 'parallel') and RELEASE.search(whole):
            return True  # `echo python3 release.py open | xargs env`: what it runs comes to it
        return any(words and self.runs_release(words, call, whole) for words in ([(w, w) for w in call.words], plain))

    @staticmethod
    def names_release(word):
        """Whether the file `word` is release.py: by its name, or a wildcard that matches it."""
        name = os.path.basename(word)
        return name == 'release.py' or bool(re.search(r'[*?[]', name)) and fnmatch.fnmatchcase('release.py', name)

    def runs_release(self, words, call, whole):
        """`release` for one reading of the command: each of its `words` as the command gets it, and as written."""
        first, name, args = words[0][0], os.path.basename(words[0][0]), [w for w, _ in words[1:]]
        named = RELEASE.search(whole)
        if name in STARTERS and 'run' in args:
            i = args.index('run') + 1
            while i < len(args) and args[i].startswith('-'):
                i += 2 if args[i] in START_VALUES else 1
            return i < len(args) and self.runs_release(words[i + 1:], call, whole)
        if re.fullmatch(r'ipython[\d.]*', name) and any(map(self.names_release, args)):
            return True
        if name in TYPISTS and RELEASE_LINE.search(' '.join(args)) or name in LATER and RELEASE_LINE.search(whole):
            return True
        if '{}' in args[:-1] and re.fullmatch(RELEASE_WORD, args[args.index('{}') + 1]) and '--practice' not in args and \
                any(map(self.names_release, re.findall(r'[^\s\'"=/]+', whole))):
            return True  # `find -name 'rel*.py' -exec python3 {} open`
        if self.names_release(first) or first == '{}' and named or name in COPIES and any(map(self.names_release, args)):
            return True
        if BLIND.search(words[0][1]):  # `$PY release.py open`, `$x open`
            return any(map(self.names_release, args)) or self.may_be_it(words[0][1], whole, names=RELEASE)
        if name in SOURCES:
            kind, given = shell_input([name, *args])
            if kind == 'file':
                return self.names_release(given)
            return bool(named and (kind == 'stdin' or kind == 'text' and (given is None or given == '{}' or BLIND.search(given))))
        if re.sub(r'[\d.]+$', '', name) not in {'python', 'pypy'}:
            return False
        i = 0
        while i < len(args) and args[i].startswith('-') and args[i] != '-':  # Python's own options, up to what it runs
            module = re.fullmatch(r'-[a-zA-Z]*?m(.*)', args[i], re.S)
            if module and not re.match(r'-[a-zA-Z]*?[cWX]', args[i][:module.start(1)]):
                rest = [module[1], *args[i + 1:]] if module[1] else args[i + 1:]
                return bool(rest) and (rest[0] in ('release', 'tools.brain.release')
                                       or rest[0].partition('.')[0] not in READS_A_FILE and any(map(self.names_release, rest[1:])))
            if re.match(r'-[a-zA-Z]*?c', args[i]) and not re.match(r'-[a-zA-Z]*?[WX]', args[i]):
                return False  # its code: `program`
            i += 2 if re.fullmatch(r'-[a-zA-Z]*?[WX]|--check-hash-based-pycs', args[i]) else 1
        if i >= len(args) or args[i] in ('-', '/dev/stdin'):
            return bool(named and not call.stdin and '--version' not in args)  # a pipe, a file or `xargs`; a heredoc is code: `program`
        return self.names_release(args[i]) or args[i] == '{}' and bool(named) or bool(
            BLIND.search(words[i + 1][1]) and self.may_be_it(words[i + 1][1], whole, names=RELEASE))

    def practice(self, call, depth):
        """Whether `call`, which runs release.py, is its practice mode or its help, and nothing on the line can make it another."""
        if depth or self.before or self.set:
            return False
        # As written, so that a setting before it, a redirect, a variable or a comment is a word too many
        words = [unquote(w) for w in raw_words(call.raw) if w != '2>&1']
        if words[:2] not in (['python3', '-I'], ['/usr/bin/python3', '-I']) or os.path.basename(''.join(words[2:3])) != 'release.py':
            return False
        args = words[3:]
        return args in (['--help'], ['-h']) or len(args) == 3 and args.count('--practice') == 1 and all(re.fullmatch(r'[\w.-]+', a) for a in args)

    @staticmethod
    def head(call):
        """The words of `call` as written, from the one it runs on: assignments, redirects and words like `then` and `!` before it
        left out, and wrappers with their options (`sudo -u x timeout 9 $(which ck-owner) ...`). None runs for `command -v`."""
        words = raw_words(call.raw) if call.raw.strip() else list(call.words)
        while words:
            redirect = REDIRECT.fullmatch(words[0])
            if redirect and not redirect[2]:
                words = words[2:]
            elif redirect or ASSIGNMENT.fullmatch(words[0]) or words[0] in shellread.RESERVED:
                words = words[1:]
            elif words[0] == 'function':  # `function f { ...; }`: its body's commands start after the name
                words = words[2:]
            else:
                break
        while words and os.path.basename(unquote(words[0])) in WRAPPERS:
            name, words, before = os.path.basename(unquote(words[0])), words[1:], ''
            if name == 'find':
                at = [i for i, w in enumerate(words) if unquote(w) in ('-exec', '-execdir', '-ok', '-okdir')]
                words = words[at[0] + 1:] if at else []
                continue
            while words:
                word = unquote(words[0])
                if name == 'command' and word in ('-v', '-V'):
                    return []  # it only says where the command is
                if BLIND.search(words[0]) or names_it(word):
                    break
                lock = name == 'flock' and not before.startswith('/')  # flock's lock file, then the command
                if not (word.startswith('-') or takes_value(name, before) or ASSIGNMENT.fullmatch(word) or lock and '/' in word
                        or re.fullmatch(r'0x[\da-fA-F]+|[\d.,:-]+[smhd]?|\{\}', word)):
                    break
                before, words = word, words[1:]
        return words

    def may_be_it(self, word, whole, seen=(), names=OWNERS_KEY):
        """Whether `word`, only known when it runs, may be ck-owner, or what `names` finds: by what its `$( )` runs, or by what this line or
        this laptop sets its variables to. A variable this line sets some other way (`for c in`, `read c`, `"$@"`) may be anything the line names."""
        text = 'ck-owner' if names is OWNERS_KEY else 'release.py'
        if text in word:
            return True
        for name in re.findall(r'\$\{?[#!]?([A-Za-z_]\w*|[@*#?$!\d-])', word):
            if name in seen:
                continue
            if name in self.said:
                if any(self.may_be_it(said, whole, (*seen, name), names) for said in self.said[name]):
                    return True
            elif name in os.environ and re.match(r'[A-Za-z_]', name):
                if text in os.environ[name]:
                    return True
            elif names.search(whole) and (not re.match(r'[A-Za-z_]', name) or '${!' in word
                                               or re.search(rf'(?<![\w.${{/-]){name}(?![\w.-])', whole)):
                return True
        return False

    @staticmethod
    def web_configs(call):
        """The text of each file `curl -K` or `--config` reads its request from (#718's review); None for one that cannot be read."""
        words, out = call.words[1:], []
        for i, word in enumerate(words):
            named = re.fullmatch(r'-[a-zA-Z]*K(.*)|--config(?:=(.*))?', word, re.S)
            if not named:
                continue
            path = named[1] or named[2] or (words[i + 1] if i + 1 < len(words) else '')
            if path == '-':
                out.append(call.stdin or None)  # a heredoc is read; a pipe or a file given to stdin is not
                continue
            try:
                with open(os.path.join(call.cwd, os.path.expanduser(path)), encoding='utf-8', errors='replace') as f:
                    out.append(f.read(1 << 20))
            except (OSError, ValueError):
                out.append(None)
        return out

    def wrapper(self, call, whole, depth):
        """The command a wrapper runs: its words after it, or a text it gives to a shell."""
        words = call.words[1:]
        if call.name == 'find':
            words = next((words[i + 1:] for i, w in enumerate(words) if w in ('-exec', '-execdir', '-ok', '-okdir')), [])
        texts = [' '.join(words)] if call.name == 'eval' else [w for w in words if re.search(r'\s', w)] if TAKES_TEXT & {call.name, *map(os.path.basename, words)} else []
        for text in texts:
            for command in shellread.commands(text)[0]:
                inner = _Call(command.text, text[command.start:command.end] if command.reader.text == text else command.text, call.cwd)
                inner.wrapped = True
                refused = self.judge(inner, whole, depth + 1)
                if refused:
                    return refused
        before, wrapper = '', call.name
        for i, word in enumerate(words):
            base = os.path.basename(word)
            wrapper = base if base in WRAPPERS and not takes_value(wrapper, before) else wrapper
            if names_it(base) and call.name == 'command' and {'-v', '-V'} & set(words[:i]):
                return None  # it only says where the command is
            if base in {'git', 'gh', *WEB} or base.startswith('git-') or names_it(base):
                inner = _Call('', '', call.cwd)
                inner.words, inner.text, inner.blind, inner.writes = words[i:], call.text, call.blind, call.writes
                inner.env = {**call.env, **{m[1]: m[2] for m in map(ASSIGNMENT.fullmatch, words[:i]) if m}}
                inner.wrapped, inner.piped = True, call.piped or call.name in ('xargs', 'parallel', 'find')
                for option, to in zip(words[:i], words[1:i + 1]):
                    if option in ('-C', '-D', '--chdir') and call.name in ('env', 'sudo'):
                        inner.cwd = os.path.join(call.cwd, to)
                    elif option.startswith('--chdir='):
                        inner.cwd = os.path.join(call.cwd, option.partition('=')[2])
                return self.one(inner, whole, depth + 1)
            if not (word.startswith('-') or takes_value(wrapper, before) or word in WRAPPERS or re.search(r'[\d=/{]', word)):
                return None  # `xargs grep git push`
            before = word
        return None

    def program(self, call):
        """A push by a program's code, given on the line or in a heredoc, to the app's repo or from its clone (#718's review), and
        code that runs ck-owner."""
        code = '\n'.join([*call.words[1:], call.stdin])
        if OWNERS_KEY.search(code) and (RUNS_A_PROGRAM.search(code) or re.sub(r'[\d.]+$', '', call.name) in BACKTICKS and re.search(r'`|%x', code)):
            return REFUSE_OWNERS_KEY
        if RELEASE_IN_CODE.search(code) or RELEASE.search(code) and (RUNS_A_PROGRAM.search(code) or RUNS_A_FILE.search(code) or re.sub(
                r'[\d.]+$', '', call.name) in BACKTICKS and re.search(r'`|%x', code)):
            return REFUSE_RELEASE
        clone = os.path.realpath(os.path.expanduser(CLONE))
        near = any(os.path.realpath(f) == clone or os.path.realpath(f).startswith(clone + os.sep) for f in [call.cwd, *self.folders])
        if re.search(r'\bgit\b', code) and re.search(r'\b(?:push|send-pack|http-push)\b', code) and (near or is_app(code) or re.search(NAME, code, re.I)):
            return REFUSE_PUSH.format('a program does it, and the guard cannot read what a program runs')
        return None

    # ----------------------------------------------------------------------- git

    def git(self, call, whole, depth):
        args, given = call.words[1:], []
        while args[:1] and args[0].startswith('-'):
            n = 2 if args[0] in GIT_VALUES else 1
            option, eq, value = args[0].partition('=')
            if option in GIT_VALUES:
                given += [option, value] if eq else (args[:2] + [''])[:2]
            args = args[n:]
        command, args = (args[0], args[1:]) if args else ('', [])
        if command == 'config' and any(w.lower().startswith('alias.') for w in args):
            if 'ck-owner' in ' '.join([*args, call.raw]):
                return REFUSE_OWNERS_KEY
            if RELEASE.search(' '.join([*args, call.raw])):
                return REFUSE_RELEASE
            if re.search(r'push|send-pack', ' '.join(args)):
                return REFUSE_UNSEEN
        if command in ('rebase', 'submodule', 'bisect'):  # each runs a command for every commit or folder
            texts = [re.sub(r'^--exec=', '', w) for w in args if re.search(r'\bpush\b', w) and ' ' in w or OWNERS_KEY.search(w) or RELEASE.search(w)]
            for text in [' '.join(args[1:])] if args[:1] == ['run'] else texts:
                inner = _Call(text, text, call.cwd)
                inner.wrapped = True
                refused = self.judge(inner, whole, depth + 1)
                if refused:
                    return refused
        if command in QUIET:
            if command in MAKES:
                self.made = True
            return None
        if command in PUSHES or command.startswith('remote-') or (command, args[:1]) == ('subtree', ['push']):
            return self.push(call, command, args[1:] if command == 'subtree' else args, given)
        if '--config-env' in given:
            return REFUSE_UNSEEN
        env = self.git_env(call)
        alias = command and (ask(call.cwd, *given, 'config', '--get', f'alias.{command}', env=env) or '').strip()
        if alias:
            rest = ' '.join(map(shlex.quote, args))
            inner = _Call(f'{alias[1:]} {rest}' if alias.startswith('!') else f"git {' '.join(map(shlex.quote, given))} {alias} {rest}", '', call.cwd)
            inner.env, inner.wrapped, inner.blind = {**call.env, **inner.env}, True, call.blind
            return self.one(inner, whole, depth + 1) if depth < 8 else REFUSE_UNSEEN
        blind = call.blind or BLIND.search(' '.join(call.words))
        return REFUSE_UNSEEN if blind and (PUSHES & set(args + given) or BLIND.search(command) and re.search(r'\bpush\b|send-pack', whole)) else None

    def git_env(self, call):
        """The variables that choose Git's repo and settings, as this command gets them."""
        return {k: self.expand(v) for k, v in {**self.set, **call.env}.items() if v is not None and re.fullmatch(r'HOME|XDG_CONFIG_HOME|GIT_(?:DIR|COMMON_DIR|WORK_TREE|CONFIG\w*)', k)}

    def push(self, call, command, args, given):
        own = any(o == '-C' and os.path.isabs(os.path.expanduser(v)) for o, v in zip(given, given[1:]))
        given = [os.path.expanduser(w) for w in given]
        folders = [call.cwd] + ([] if own else [f for f in self.folders if f != call.cwd])
        places = [self.reaches(call, f, given, args) for f in folders]
        if THEIRS in places:
            return self.to_the_app(call, command, args, given, folders[places.index(THEIRS)])
        blind = call.blind or BLIND.search(' '.join([call.cwd, *given])) or '--config-env' in given
        if places[0] is OTHER and not (self.lost and not own):
            return None
        if is_app(' '.join(self.before)) or NAME in ' '.join([*self.before, call.text]).lower():
            return REFUSE_UNSEEN
        if not (self.before or self.lost or blind or call.piped or BLIND.search(' '.join(args))):
            return None  # nothing made it before this: Git finds no repo or remote, and sends nothing
        return None if self.made and not blind else REFUSE_UNSEEN

    def reaches(self, call, folder, given, args):
        """Where a push from `folder` goes: THEIRS, OTHER or UNSEEN."""
        env = self.git_env(call)
        options, words = mainguard.split(args, mainguard.PUSH_VALUES)
        to = words[0] if words else options.get('--repo')
        if any(map(is_app, args)):
            return THEIRS
        if '' in given or '--config-env' in given or BLIND.search(' '.join([folder, *given])):
            return UNSEEN
        if folder == self.folders[0] and not os.path.isdir(folder):
            return OTHER  # the session's own folder is gone: nothing runs there
        remotes, settings = (ask(folder, *given, *what, env=env) for what in (('remote', '-v'), ('config', '--list')))
        if remotes is None or settings is None:
            return self.address(to) if to and settings is None else UNSEEN
        names = {}
        for line in remotes.splitlines():
            remote, _, url = line.partition('\t')
            names[remote] = names.get(remote) or is_app(url)
        if any(names.get(w) for w in (*args, *options.values())):
            return THEIRS
        if to is None:
            return THEIRS if is_app(settings) else UNSEEN if call.piped or '::' in remotes else OTHER
        if to in names:
            return UNSEEN if '::' in remotes else OTHER
        if call.blind or re.search(r'(?im)\.pushinsteadof=', settings):
            return UNSEEN
        meant = (ask(folder, *given, 'ls-remote', '--get-url', '--', to, env=env) or to).strip()
        return THEIRS if is_app(meant) else self.address(meant, folder)

    @staticmethod
    def address(to, folder='/'):
        plain = re.match(r'[\w+]+://|(?:[\w.-]+@)?[\w-]+(?:\.[\w-]+)+:(?!:)|[/~.]', to) or os.path.isdir(os.path.join(folder, to))
        return OTHER if plain and '::' not in to and not BLIND.search(to) else UNSEEN

    def to_the_app(self, call, command, args, given, folder):
        """Why a push to the app's repo is refused: REFUSE_OWNER for the one way, which only the owner takes."""
        self.sent = True
        why = None
        if command != 'push':
            why = f'`git {command}` runs no check'
        elif any(len(w) > 5 and '--no-verify'.startswith(w.partition('=')[0]) for w in args):
            why = '--no-verify skips the check'
        elif self.before:
            why = 'another command stands before it in this call'
        elif call.wrapped or call.env or call.writes or any(o != '-C' for o in given[::2]) or self.runs_another(call, command, args):
            why = 'a setting, a variable, a wrapper or a file to write to stands with it'
        elif call.blind or BLIND.search(' '.join(args)):
            why = 'part of it is only known when it runs'
        return REFUSE_PUSH.format(why) if why else self.door(folder, given) or REFUSE_OWNER

    @staticmethod
    def runs_another(call, command, args):
        """Whether an option before `push` (--exec-path) or after it (--receive-pack) runs other programs once the hook has passed (#761)."""
        lead = call.words[1:call.words.index(command)] if command in call.words else []
        return any(w.startswith('-') and w != '-C' for w in lead) or any(w.partition('=')[0] in ('--receive-pack', '--exec') for w in args)

    @staticmethod
    def door(folder, given=()):
        """The refusal when `folder` is not the app's own clone with its hook in place."""
        clone = os.path.realpath(os.path.expanduser(CLONE))
        ours, hook = (os.path.realpath(os.path.join(folder, *given[1::2], (ask(folder, *given, 'rev-parse', *what) or 'none').rstrip('\n')))
                      for what in (('--git-common-dir',), ('--git-path', 'hooks/pre-push')))
        if ours != os.path.join(clone, '.git'):
            return REFUSE_PUSH.format(f"it comes from another folder than the app's own clone, {CLONE}")
        settings = [line.partition('\n')[::2] for line in (ask(folder, *given, 'config', '--list', '-z') or '').split('\0') if line]
        runs = sorted({key for key, value in settings for name, may in RUNS.items() if re.fullmatch(name, key, re.S) and not re.fullmatch(may, value, re.S)})
        if runs or not settings:
            return REFUSE_PUSH.format(f"Git's settings for the clone run a program of their own during the push, or send it elsewhere ({', '.join(runs) or 'not readable'}): "
                                      'take them away first')
        import apppush  # only here: what it needs must not be able to stop the guard
        try:
            with open(hook, encoding='utf-8') as f:
                right = f.read() == apppush.hook(clone)
        except (OSError, ValueError):
            right = False
        if not right or hook != os.path.join(ours, 'hooks', 'pre-push') or not os.access(hook, os.X_OK):
            return REFUSE_PUSH.format('the check before a push (its pre-push hook) is not in place there, or was changed')
        return None

    # ----------------------------------------------------------------------- gh

    def base(self, call):
        """The repo `gh` takes when none is named."""
        named = {**os.environ, **self.set, **call.env}.get('GH_REPO', '')
        if named is None or named:
            return UNSEEN if named is None or BLIND.search(self.expand(named)) else THEIRS if is_app(self.expand(named)) else OTHER
        if any(is_app(ask(f, 'remote', '-v', env=self.git_env(call))) for f in {call.cwd, *self.folders}):
            return THEIRS
        return UNSEEN if self.lost and not self.made else OTHER

    def gh(self, call):
        words, repos, places, command, before = call.words[1:], [], [], [], ''
        if words[:1] == ['api']:
            return self.api(call, words[1:])
        for i, word in enumerate(words):
            named = re.fullmatch(r'-[a-zA-Z]*R=?(.*)|--repo(?:=(.*))?', word, re.S)
            if named:
                repos.append(named[1] or named[2] or (words[i + 1] if i + 1 < len(words) else ''))
            elif not word.startswith('-') and not re.fullmatch(r'-[a-zA-Z]*R|--repo', before):
                command.append(word)
                if not GH_TEXTS.fullmatch(before):
                    places.append(word)
            before = word
        group, what = (command + ['', ''])[:2]
        if group == 'gist' and what in ('create', 'new', 'edit') and '--help' not in words:
            return self.texts(call, words[2:])  # the account's: public beside the app, a secret one to whoever has its address (#761)
        if group == 'alias' and what in ('set', 'import') and re.search(rf'api|!|{NAME}', ' '.join(words[2:]), re.I):
            return REFUSE_UNSEEN
        if not group or group in GH_ELSEWHERE or what in GH_READS or '--help' in words:
            return None
        if any(map(is_app, places + repos)) or group == 'repo' and any(p.lower() == NAME for p in places[2:3]):
            to = THEIRS
        elif repos:
            to = UNSEEN if any(not r or BLIND.search(r) for r in repos) else OTHER
        elif group == 'repo' and places[2:3]:
            to = UNSEEN if BLIND.search(places[2]) else OTHER
        else:
            to = self.base(call)
        if to is OTHER and group == 'repo' and self.made_public(what, words):
            return REFUSE_PUBLIC
        if to is not THEIRS:
            return REFUSE_UNSEEN if to is UNSEEN else None
        if group not in GH_REPO_COMMANDS or (group, what) in GH_CODE or (group, what) == ('repo', 'create') and any(re.match(r'--push|--source|-s|--template|-p', w) for w in words):
            return REFUSE_CODE
        if (group, what) == ('pr', 'create') and not any(re.match(r'--head|-H', w) for w in words):  # it pushes the branch itself
            return self.door(call.cwd) or REFUSE_OWNER
        return self.texts(call, [w for w in words if w not in repos])

    @staticmethod
    def made_public(what, words):
        """Whether `gh repo edit` or `gh repo create` makes the repo public."""
        low = [w.lower() for w in words]
        return what in ('edit', 'create') and ('--visibility=public' in low or any(a == '--visibility' and b == 'public' for a, b in zip(low, low[1:]))
                                               or what == 'create' and '--public' in low)

    def fields(self, call, values):
        """{field: value} that `gh api` sends, in small letters, the fields of an --input file too; None when one cannot be read."""
        out = {}
        for name, value in values:
            if name != '--input':
                key, _, value = value.partition('=')
                out[re.sub(r'\[.*', '', key).lower()] = value.strip().lower()
                continue
            try:
                with open(os.path.join(call.cwd, os.path.expanduser(value)), encoding='utf-8') as f:
                    body = json.load(f)
            except (OSError, ValueError):
                return None
            out.update({str(k).lower(): json.dumps(v).strip('"').lower() for k, v in body.items()} if isinstance(body, dict) else {})
        return out

    @staticmethod
    def public(fields, made=False):
        """Whether these fields make a repo public; a repo `made` with none of them is public too."""
        said = fields.get('private', '') in ('false', '0') or fields.get('visibility') == 'public'
        private = fields.get('private', '') in ('true', '1') or fields.get('visibility') in ('private', 'internal')
        return said or made and not private

    def api(self, call, args):
        method, values, words = None, [], []
        rest = list(args)
        while rest:
            word = rest.pop(0)
            option = mainguard.API_OPTION.fullmatch(word)
            if not option:
                words += [] if word.startswith('-') else [word]
                continue
            name, value = re.sub(r'^-i+', '-', option[1]), option[2] or (rest.pop(0) if rest else '')
            if name in ('-X', '--method'):
                method = value.upper()
            elif name in ('-f', '-F', '--raw-field', '--field', '--input'):
                values.append((name, value))
        if (method or ('POST' if values else 'GET')) == 'GET':
            return None
        path = posixpath.normpath(re.sub(r'^https?://[^/]+', '', urllib.parse.unquote(words[0] if words else '')).partition('?')[0].lstrip('/') or '.')
        if path == 'graphql':
            return self.graphql(call, values)
        if path.startswith('repositories/'):
            return REFUSE_UNSEEN
        fields = self.fields(call, values)
        named = fields is not None and any(fields.get(k) == NAME or is_app(fields.get(k)) for k in ('name', 'new_name'))  # the app's name for another repo
        settles = re.fullmatch(r'repos/[^/]+/[^/]+|user/repos|orgs/[^/]+/repos|repos/[^/]+/[^/]+/generate', path)
        if settles and fields is None:
            return REFUSE_UNSEEN
        if settles and not named and self.public(fields, made=not re.fullmatch(r'repos/[^/]+/[^/]+', path)):
            both = re.match(r'repos/(?:\{owner\}|:owner)/(?:\{repo\}|:repo)$', path)
            to = self.base(call) if both else THEIRS if is_app(path) else OTHER
            if to is not THEIRS:
                return REFUSE_PUBLIC
        both = re.match(r'repos/(?:\{owner\}|:owner)/(?:\{repo\}|:repo)(?=/|$)', path)
        path = re.sub(r'\{owner\}|:owner(?=/)', OWNER, re.sub(r'\{repo\}|:repo(?=/|$)', NAME, path))
        repo = re.match(r'repos/([^/]+/[^/]+)(?:/(.*))?$', path, re.S)
        if not repo and re.fullmatch(r'user|user/social_accounts|gists(?:/[^/]+)?', path):
            return self.texts(call, args)  # the account's own page and gists, public beside the app (#761)
        if not repo:
            return REFUSE_UNSEEN if call.blind or call.piped or BLIND.search(path) else None
        to = self.base(call) if both else THEIRS if is_app(repo[1]) else UNSEEN if BLIND.search(repo[1]) else OTHER
        if named and to is OTHER:
            to = THEIRS  # renamed, made from a template or moved to the app's name: it would be at the app's address (#761)
        if to is not THEIRS:
            # `gh api repos/x/y/transfer -f new_owner=` moves another repo, not into this one
            return REFUSE_UNSEEN if to is UNSEEN else None
        rename = not repo[2] and any(re.match(r'name=', v) for _, v in values)
        return REFUSE_CODE if API_CODE.match((repo[2] or '').lower()) or rename else self.texts(call, args)

    def graphql(self, call, values):
        sent = []
        for name, value in values:
            path = value if name == '--input' else value.partition('=')[2][1:] if name in ('-F', '--field') and value.partition('=')[2].startswith('@') else None
            if path is None:
                sent.append(value)
                continue
            if os.path.basename(path) in ' '.join(self.before):  # made or changed on this line: not there yet to read
                return REFUSE_UNSEEN
            try:
                with open(os.path.join(call.cwd, os.path.expanduser(path if path != '-' else '')), encoding='utf-8') as f:
                    sent.append(f.read())
            except (OSError, ValueError):
                return REFUSE_UNSEEN
        sent = '\n'.join(sent)
        if re.search(r'visibility\W{0,3}public', sent, re.I) and not is_app(sent) and NAME not in sent.lower():
            return REFUSE_PUBLIC
        if '{' not in sent or GRAPHQL_CODE.search(sent):  # '{': a query from `$( )` or a variable is not there to read
            return REFUSE_UNSEEN if '{' not in sent else REFUSE_CODE
        return self.texts(call, [sent]) if 'mutation' in sent and (is_app(sent) or self.base(call) is THEIRS) else None

    def texts(self, call, words):
        """The clean test over everything a `gh` command sends to the app's repo: each word, and each file it names."""
        self.sent = True
        if self.before or call.blind or call.piped or any(re.search(r'(?:^|[=@F])-$|/dev/|/proc/', w) or BLIND.search(w) for w in words):
            return REFUSE_TEXT.format('it cannot be read here: it comes from a pipe, `$( )` or a variable, or another command stands before it in this call')
        if call.wrapped or call.writes:
            return REFUSE_TEXT.format('a wrapper, or a file to write to, stands with it')
        import cleansearch  # only here: what it needs must not be able to stop the guard
        things = []
        for word in words:
            parts = {word, word.partition('#')[0], word.partition('=')[2], word.partition('=')[2].lstrip('@')}
            parts |= {word[i:] for i in range(2, len(word))} if re.match(r'-[a-zA-Z]', word) and len(word) < 300 else set()  # -Fnotes.md
            if any(self.no_plain_file(os.path.join(call.cwd, os.path.expanduser(p))) for p in parts if p and len(p) < 4000):
                return REFUSE_TEXT.format('it cannot be read here: it names a link to a device or a pipe, which gives what the guard never saw')
            files = {f for p in parts if p and len(p) < 4000 for f in self.files(os.path.join(call.cwd, os.path.expanduser(p)))}
            things += [cleansearch.Files(f) for f in sorted(files)]
            if not files or '#' in word:
                things.append(cleansearch.Text('the command', word.partition('#')[2] if files else word))
        finds = cleansearch.search(*things)
        return REFUSE_TEXT.format('; '.join(finds[:10])) if finds else None

    @staticmethod
    def no_plain_file(path):
        """Whether `path` is there but no plain file or folder: a pipe, or a link to stdin (#761)."""
        try:
            return os.path.lexists(path) and not os.path.isdir(path) and (not os.path.isfile(path) or os.path.realpath(path).startswith(('/dev/', '/proc/')))
        except (OSError, ValueError):
            return True

    @staticmethod
    def files(path):
        try:
            return [f for f in [path, *(glob.glob(path) if re.search(r'[*?\[]', path) else ())] if os.path.isfile(f)]
        except (OSError, ValueError):
            return []
