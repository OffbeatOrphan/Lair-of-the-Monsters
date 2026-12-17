"""The guard's part that keeps full test runs off the laptops while GitHub does them (#878): decided by the owner on 2026-12-11,
since GitHub runs the same tests for every pull request and nothing merges before they pass (prwatch.py's GREEN on the list
of required checks; main has no lock on GitHub). stopguard.py gives it each command as it reads it: wrappers
(`kf-suite-lock "..."`, `timeout`), shells, `npx`, `ssh` and `kf-remote-test` around it gone, the line's variables in.

Refused while the repo is public, on this computer and the test machine:
- `npm run check`, `npm run check:brain` and `npm run test:integration` with no suite named, however npm is told (`-s`, `--prefix`,
  `run-script`, `node --run`, `pnpm`, ...), in this repo: another project's `npm run check` passes;
- the scripts behind them: `tools/brain/check.sh`, `tests/integration/run-ci.sh` with no suite;
- all of the brain tools' tests at once: `unittest discover` (or pytest) over tools/brain with no `-p` or `-k` that picks a few.
Everything else passes: one test file or a few, named suites, `test:a4`, `test:unit`, lint, type checks, long tests, and every
live step (a check, a Drill-down, `brainrun.py`, `testbed.py`: a full check of 26 titles is no test run). What our own tools
start (kf-merge, cleancopy.py --test) is not an agent's command, so the guard never sees it.

While the repo is private GitHub runs no tests, so nothing here is refused. Whether it is, GitHub is asked only when a full run
comes, and the answer is remembered (FRESH; where GitHub does not answer, up to HELD). Not known: the run is let through, since
a wrong block would leave a change with no tests at all.

Known limits, with stopguard.py's: a full run from a file (`bash x.sh`, `make`) or a program's code, a script name only known
when it runs (`for t in check; do npm run $t`), every suite or test file named one by one or by a loop, a folder
gone to with `pushd`, and a `cd` to another project in a subshell, taken as lasting.

    python3 -I -m unittest discover -s tools/brain -p 'test_testguard.py'
"""
import fnmatch
import json
import os
import re
import string
import time

import appguard
import mainguard

REMEMBERED = '~/.local/share/kf-run/repo-private.json'
REFUSE = ('A full test run happens on GitHub, not on the laptops, while the repo is public (#878; tools/brain/docs/rules.md, "The test '
          'commands"). Here, run only the tests of what you changed: one file (`python3 -I -m unittest discover -s tools/brain -p '
          "'test_<name>.py'`, `node --import tsx --test tests/unit/<name>.test.ts`), or integration suites by name "
          '(`kf-suite-lock "npm run test:integration -- <suite>"`). For the rest, push and open a draft pull request to main '
          '(`gh pr create --draft --base main`): GitHub runs every test on it. Live tests (checks, Drill-downs) still run here.')
AGE = ('GitHub said {} that the repo is public; it is asked again after {} minutes. If it has just gone private, delete {} and '
       'run it again.')  # after REFUSE, with the answer's age (#943)
FULL = {'check', 'check:brain'}  # npm scripts that are a full run whatever follows them
SUITES = 'test:integration'  # and this one with no suite named
MANAGERS = {'npm', 'pnpm', 'yarn', 'bun'}
RUN = {'run', 'run-script', 'rum', 'urn'}  # npm's own names for `run`
FOLDER = {'--prefix', '-C', '--dir', '--cwd'}  # their options for another folder
NPM_VALUES = FOLDER | {'--workspace', '-w', '--loglevel', '--cache', '--userconfig', '--script-shell', '--filter'}
OURS = re.compile(r'(?:codename-kaiju|kaijuflow)\b')
FRESH = 10 * 60  # an answer this new is not asked again (#943: the repo can go public or private any time)
HELD = 24 * 3600  # one this old still counts when GitHub does not answer


def private(now=False):
    """Whether the repo (the one this file is in) is private: True, False, or None when nobody can tell. An answer is kept in
    REMEMBERED, so a full run does not ask GitHub each time. `now`: only what GitHub says now counts (kf_wait_agent.py).
    KF_TEST_REPO, a GitHub address, names the repo in place of this checkout's origin: for tests run from a checkout
    without one, as the test machine's slots are (#941)."""
    return answer(now)[0]


def answer(now=False):
    """(`private`'s answer, how many seconds ago GitHub gave it: 0 when asked now, None when there is none)."""
    repo = mainguard.slug(os.environ.get('KF_TEST_REPO')) or mainguard.remote(mainguard.HERE)
    if not repo:
        return None, None
    kept, age = remembered(repo)
    if age is not None and age < FRESH and not now:
        return kept, age
    name, is_private = mainguard.Main().github(repo)
    if name:
        remember(repo, is_private)
        return is_private, 0
    return (kept, age) if age is not None and age < HELD and not now else (None, None)


def ago(seconds):
    """How long ago, in words: 'just now', '1 minute ago', '7 minutes ago', '5 hours ago'."""
    minutes = int(seconds // 60)
    if minutes < 1:
        return 'just now'
    if minutes < 120:
        return f"{minutes} minute{'' if minutes == 1 else 's'} ago"
    return f'{minutes // 60} hours ago'


def remembered(repo):
    """(whether `repo` was private when GitHub was last asked, how many seconds ago); (None, None) when that is not known."""
    try:
        with open(os.path.expanduser(REMEMBERED), encoding='utf-8') as f:
            kept = json.load(f)
        age = time.time() - kept['asked']
        return (kept['private'] is True, age) if kept['repo'] == repo and age >= 0 else (None, None)
    except TimeoutError:  # the guard's own clock (an OSError too): it refuses the call
        raise
    except (OSError, ValueError, KeyError, TypeError):
        return None, None


def remember(repo, is_private):
    path = os.path.expanduser(REMEMBERED)
    new = f'{path}.{os.getpid()}'
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(new, 'w', encoding='utf-8') as f:
            json.dump({'repo': repo, 'private': is_private, 'asked': time.time()}, f)
        os.replace(new, path)
    except TimeoutError:
        raise
    except OSError:
        pass  # GitHub is asked again next time


def refusal(words, cwd):
    """REFUSE, with how old the answer that the repo is public is, when the command `words`, run from `cwd`, is a full test
    run and the repo is public; else None."""
    if not full_run(words, cwd):
        return None
    is_private, age = answer()
    return f'{REFUSE} {AGE.format(ago(age), FRESH // 60, REMEMBERED)}' if is_private is False else None


def full_run(words, cwd):
    """Whether the command `words`, run from `cwd`, is a full test run of this repo's."""
    name = os.path.basename(words[0]) if words else ''
    if name in MANAGERS:
        return npm(words[1:], cwd)
    if name == 'node':
        given = [w[len('--run='):] for w in words if w.startswith('--run=')] + [v for o, v in zip(words, words[1:]) if o == '--run']
        return bool(given) and npm(['run', given[0]], cwd)
    if name in appguard.SOURCES:
        kind, file = appguard.shell_input([name, *words[1:]]) if name in appguard.SHELLS else ('file', (words[1:] or [''])[0])
        if kind != 'file' or not file:
            return False
        at = words.index(file, 1)
        if name in appguard.SHELLS and any(re.fullmatch(r'-[a-zA-Z]*n[a-zA-Z]*', w) for w in words[1:at]):
            return False  # `bash -n <file>` only reads it
        return script(words[at:], cwd)
    if re.fullmatch(r'(?:python|pypy)[\d.]*', name):
        at = 1
        while at < len(words) and words[at].startswith('-') and not re.fullmatch(r'-[a-zA-Z]*m', words[at]):
            at += 2 if re.fullmatch(r'-[a-zA-Z]*[WX]', words[at]) else 1  # `-W ignore`, `-X dev`
        return words[at:at + 1] != [] and words[at].startswith('-') and brain_tests(words[at + 1:], cwd)
    if name in ('pytest', 'py.test'):
        return brain_tests(['pytest', *words[1:]], cwd)
    return script(words, cwd)


def npm(args, cwd):
    """Whether `npm <args>` is a full run of this repo's."""
    words, folder, args = [], cwd, list(args)
    while args:
        word = args.pop(0)
        if word == '--':
            words += args
            break
        if word in ('--help', '-h'):
            return False
        if not word.startswith('-'):
            words.append(word)
            continue
        option, eq, value = word.partition('=')
        value = value if eq else args.pop(0) if option in NPM_VALUES and args else ''
        if option in FOLDER:
            folder = os.path.join(cwd, os.path.expanduser(value))
    if words[:1] and words[0] in RUN:
        words = words[1:]
    return bool(words) and (words[0] in FULL or words[0] == SUITES and not named(words[1:])) and ours(folder)


def named(suites):
    """The suites named: a blank names none, nor does a list only known when it runs (`$(ls ...)`)."""
    return [s for s in suites if s.strip() and not s.startswith(('$(', '`'))]


def ours(folder):
    """Whether npm, run in `folder`, finds this repo's package.json (a worktree's too). Another project's is not ours; a folder
    not there yet, or with none, may be."""
    folder = os.path.normpath(folder)
    while True:
        try:
            with open(os.path.join(folder, 'package.json'), encoding='utf-8') as f:
                return bool(OURS.match(str(json.load(f).get('name', ''))))
        except TimeoutError:
            raise
        except (OSError, ValueError, AttributeError):
            pass
        if folder == os.path.dirname(folder):
            return True
        folder = os.path.dirname(folder)


def script(words, cwd):
    """Whether `words` runs one of the scripts behind the full runs, by its path."""
    path = os.path.normpath(os.path.join(cwd, os.path.expanduser(words[0]))) if words else ''
    return path.endswith('/tools/brain/check.sh') or path.endswith('/tests/integration/run-ci.sh') and not named(words[1:])


def brain_tests(args, cwd):
    """Whether `python3 -m <args>` (unittest or pytest) runs all of the brain tools' tests: those of the folder tools/brain,
    with no pattern or name that picks a few."""
    module, args, options, words = (args or [''])[0], list(args[1:]), {}, []
    if module not in ('unittest', 'pytest'):
        return False
    option = re.compile(r'(-[spkt]|--(?:start-directory|pattern|top-level-directory))(?:=?(.+))?' if module == 'unittest' else r'(-[km])(?:=?(.+))?', re.S)
    while args:
        word = args.pop(0)
        found = option.fullmatch(word)
        if found:
            options[found[1].lstrip('-')[0]] = found[2] or (args.pop(0) if args else '')
        elif not word.startswith('-'):
            words.append(word)
    if {'k', 'm'} & set(options):
        return False  # the tests with that name
    if module == 'unittest' and (not words or words[0] == 'discover'):
        start, pattern = (words[1:] + ['', ''])[:2]
        return in_brain(options.get('s') or start or '.', cwd) and picks_most(options.get('p') or pattern or 'test*.py')
    return any(in_brain(w, cwd) or '*' in w and in_brain(os.path.dirname(w) or '.', cwd) and picks_most(os.path.basename(w))
               for w in words or ['.'])


def in_brain(folder, cwd):
    return os.path.normpath(os.path.join(cwd, os.path.expanduser(folder))).endswith('/tools/brain')


def picks_most(pattern):
    """Whether a file pattern picks most test files, not a few: told by one made-up name for each letter."""
    names = [f'test_{letter}_made_up.py' for letter in string.ascii_lowercase]
    return len(fnmatch.filter(names, pattern)) > len(names) / 2
