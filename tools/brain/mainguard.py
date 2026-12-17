"""The guard's part that keeps every way but kf-merge off main once the repo is private (#756), where GitHub runs no tests by
itself. While it is public main has no lock on GitHub either: the gate is prwatch.py's GREEN on the list of required checks
(docs/agents/testing.md, "The required checks"). appguard.py gives it each `git` and `gh` call as it reads them: the line's
variables in (`b=main; ... HEAD:$b`), and the wrapper (`sudo`, `bash -c`) and git alias (`-c alias.p=push`, a saved one) around them gone.
When appguard.py fails on a call, it gives the words as written.

Refused, when GitHub says the repo is private: a `git push` that reaches main (by name, `HEAD:main`, deleting it, `--all`, `:`,
a pattern, the branch one is on, or a branch only known when it runs: `HEAD:${B:-main}`), `gh pr merge` (`-R`, GH_REPO), and the
`gh api` calls that merge, move main or write a file on it (`-X`, `-iX`). While the repo is public, or when GitHub does not
say, nothing here is refused. GitHub is asked only about such a command.

"The repo" is the origin of the checkout this file is in, whatever an address calls it: GitHub is asked for its name, which
it also gives for a name the repo had before. Another repo's main (the notes') is not looked after here.
Known limits, with appguard.py's (a program or script that pushes, `python3 -c` too; a function, alias or variable a shell's
start-up file gives git; the Edit or Write tool changing the guard): `GIT_DIR` and `GIT_WORK_TREE`, and a git alias that runs a
shell (`!sh -c ...`). A graphql merge is refused by appguard.py for every repo, its body in a file too.
"""
import json
import os
import re
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
SECONDS = 5  # for one answer of git or gh; the guard has 20 in all
REFUSE = ('The repo is private, so GitHub runs no tests on its pull requests: the only way onto main is `tools/brain/kf-merge <pr number>` (in the background), '
          'which runs every test on the exact commit first.')
MERGE_VALUES = {'-b', '--body', '-F', '--body-file', '-t', '--subject', '-A', '--author-email', '--match-head-commit'}
PUSH_VALUES = {'-o', '--push-option', '--repo', '--receive-pack', '--exec'}
# `gh api`'s options that take a value; gh reads `-iX PUT` as `--include -X PUT`. appguard.py reads `gh api` with it too.
API_OPTION = re.compile(r'(-i*[XfFHqtp]|--(?:method|raw-field|field|input|header|jq|template|preview|hostname|cache))(?:=?(.+))?', re.S)
MUTATIONS = re.compile(r'\b(mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest|mergeBranch|createCommitOnBranch|updateRefs?|deleteRef)\b')


def run(*command):
    """Its stdout; None when it fails or takes too long."""
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=SECONDS, stdin=subprocess.DEVNULL)
    except TimeoutError:  # the guard's own clock (an OSError too): it refuses the call
        raise
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return None if done.returncode else done.stdout.strip()


def slug(url):
    """owner/name of a GitHub address, or None."""
    found = re.search(r'github\.com(?::\d+)?[:/]+([\w.-]+/[\w.-]+)', url or '', re.I)
    return found and re.sub(r'\.git$', '', found[1]).lower()


def remote(folder, name='origin'):
    """owner/name of a remote of the checkout at `folder`; `name` may be an address itself."""
    return slug(name) or slug(run('git', '-C', folder, 'remote', 'get-url', '--push', name))


def split(args, values):
    """({option: its value or ''}, the other words); an option in `values` takes the next word."""
    options, words, args = {}, [], list(args)
    while args:
        word = args.pop(0)
        if not word.startswith('-') or word == '-':
            words.append(word)
            continue
        name, eq, value = word.partition('=')
        options[name] = value if eq else args.pop(0) if name in values and args else ''
    return options, words


class Main:
    """Judges the commands of one Bash call, in their order."""

    def __init__(self):
        self.said, self.branch = {}, {}  # what GitHub said of a repo; the branch switched to in a folder

    def github(self, repo):
        """(the name GitHub has for `repo`, whether it is private); (None, False) when it does not say."""
        if repo not in self.said:
            try:
                got = json.loads((repo and run('gh', 'api', f'repos/{repo}')) or '{}')
                self.said[repo] = got['full_name'].lower(), got['private'] is True
            except (ValueError, KeyError, TypeError, AttributeError):
                self.said[repo] = None, False
        return self.said[repo]

    def refusal(self, words, cwd, gh_repo=''):
        """REFUSE when the command `words`, run from `cwd`, gets onto the private repo's main another way; else None. `words` as
        appguard.py reads them: the line's variables in, the wrapper and alias around them gone. `gh_repo`: GH_REPO as `gh` gets it."""
        name = os.path.basename(words[0]) if words else ''
        repo = self.git(words[1:], cwd) if name == 'git' else self.gh(words[1:], cwd, gh_repo or '') if name == 'gh' else None
        if not repo:
            return None
        ours, private = self.github(remote(HERE))
        return REFUSE if private and self.github(repo)[0] == ours else None

    # Each gives the repo (owner/name) whose main the command reaches, or None.

    def git(self, args, cwd):
        while args[:1] and args[0].startswith('-'):
            if args[0] == '-C' and len(args) > 1:
                cwd = os.path.join(cwd, os.path.expandvars(os.path.expanduser(args[1])))
            args = args[2:] if args[0] in ('-C', '-c', '--git-dir', '--work-tree') else args[1:]
        cwd = os.path.normpath(cwd)
        if args[:1] in (['switch'], ['checkout']):
            self.switch(args[0], args[1:], cwd)
        return self.push(args[1:], cwd) if args[:1] == ['push'] else None

    def switch(self, command, args, cwd):
        """Keeps the branch a `git switch` or `git checkout` goes to; a `git checkout` of files goes to none."""
        new = [after for word, after in zip(args, args[1:]) if word in ('-c', '-C', '-b', '-B', '--create', '--force-create', '--orphan')]
        names = [word for word in args if not word.startswith('-')]
        if new:
            self.branch[cwd] = new[0]
        elif len(names) == 1 and '--' not in args and (command == 'switch' or not os.path.exists(os.path.join(cwd, names[0]))):
            self.branch[cwd] = names[0]

    def push(self, args, cwd):
        options, words = split(args, PUSH_VALUES)
        if {'-n', '--dry-run'} & set(options):
            return None
        refs = words[1:]
        here = self.branch.get(cwd) or run('git', '-C', cwd, 'symbolic-ref', '--short', 'HEAD')
        if {'--all', '--branches', '--mirror'} & set(options):
            reaches = True
        elif refs:
            reaches = any(self.is_main(ref, here) for ref in refs)
        else:
            to = None if cwd in self.branch else run('git', '-C', cwd, 'rev-parse', '--symbolic-full-name', '@{push}')
            reaches = here == 'main' or bool(re.fullmatch(r'refs/remotes/[^/]+/main', to or ''))
        return remote(cwd, (words or [options.get('--repo') or 'origin'])[0]) if reaches else None

    @staticmethod
    def is_main(ref, here):
        source, colon, to = ref.lstrip('+').partition(':')
        if re.search(r'[$`]', to if colon else source):
            return True  # a branch only known when it runs (`HEAD:${B:-main}`) may be main
        to = ref.lstrip('+').rpartition(':')[2]
        if to in ('HEAD', '@'):
            to = here or ''
        to = re.sub(r'^(refs/)?heads/', '', to)
        return to in ('main', '') or '*' in to

    def gh(self, args, cwd, gh_repo=''):
        repo, rest = None, []
        args = list(args)
        while args:
            word = args.pop(0)
            found = re.fullmatch(r'(?:-R=?|--repo=)(.+)', word)
            if found or word in ('-R', '--repo'):
                repo = found[1] if found else args.pop(0) if args else None
            else:
                rest.append(word)
        if repo:
            repo = slug(repo) or repo.lower()
        if rest[:1] == ['api']:
            return self.api(rest[1:], cwd)
        options, command = split(rest, MERGE_VALUES)
        if command[:2] != ['pr', 'merge'] or {'--help', '-h', '--disable-auto'} & set(options):
            return None
        return slug(next(iter(command[2:3]), None)) or repo or slug(gh_repo) or gh_repo.lower() or remote(cwd)

    @staticmethod
    def api(args, cwd):
        """A `gh api` write that merges, moves main or writes a file on it."""
        method, fields, body, words, args = None, {}, False, [], list(args)
        while args:
            word = args.pop(0)
            found = API_OPTION.fullmatch(word)
            if not found:
                words += [word] if not word.startswith('-') else []
                continue
            option, value = re.sub(r'^-i+', '-', found[1]), found[2] or (args.pop(0) if args else '')
            if option in ('-X', '--method'):
                method = value.upper()
            elif option in ('-f', '-F', '--raw-field', '--field'):
                fields[value.partition('=')[0]] = value.partition('=')[2]
            body = body or option == '--input'
        path = re.sub(r'^(https://api\.github\.com)?/?', '', words[0] if words else '').partition('?')[0]
        if (method or ('POST' if fields or body else 'GET')) == 'GET':
            return None
        if path == 'graphql':  # it names no repo: the one the command is run from
            return remote(cwd) if any(MUTATIONS.search(value) for value in fields.values()) else None
        found = re.fullmatch(r'repos/([^/]+/[^/]+)/(.+)', path)
        if not found:
            return None
        what = found[2]
        onto = (re.fullmatch(r'pulls/\d+/merge|git/refs/heads/main|branches/main/rename', what)
                or what == 'merges' and fields.get('base', 'main') in ('main', 'refs/heads/main')
                or what.startswith('contents/') and fields.get('branch', 'main') in ('main', 'refs/heads/main'))
        return (remote(cwd) if '{' in found[1] or ':owner' in found[1] else found[1].lower()) if onto else None
