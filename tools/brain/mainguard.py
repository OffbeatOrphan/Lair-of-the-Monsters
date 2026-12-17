"""The guard's part that keeps every way but kf-merge off main once the repo is private (#756), where GitHub runs no tests by
itself. While it is public main has no lock on GitHub either: the gate is prwatch.py's GREEN on the list of required checks
(docs/agents/testing.md, "The required checks"). appguard.py gives it each `git` and `gh` call as it reads them: the line's
variables in (`b=main; ... HEAD:$b`), and the wrapper (`sudo`, `bash -c`) and git alias (`-c alias.p=push`, a saved one) around them gone.
When appguard.py fails on a call, it gives the words as written.

Refused, when GitHub says the repo is private: a `git push` that reaches main (by name, `HEAD:main`, deleting it, `--all`, `:`,
a pattern, the branch one is on, or a branch only known when it runs: `HEAD:${B:-main}`), `gh pr merge` (`-R`, GH_REPO), and the
`gh api` calls that merge, move main or write a file on it (`-X`, `-iX`). GitHub is asked only about such a command.

While the repo is public, or when GitHub does not say, Power Test (#885) judges the same commands, if it is on (the switch is read
first; off, nothing here is refused). Always refused: everything that goes straight into main, and `--auto`. A merge passes when
powertest.py finds nothing missing (powergate.py) and it names the commit that was looked at (`--match-head-commit`, or `sha` with
`gh api`), so that a piece added after the look stays out; without it the refusal gives the whole command. A message of its own is
refused: it could close a ticket that still waits.

"The repo" is the origin of the checkout this file is in, whatever an address calls it: GitHub is asked for its name, which
it also gives for a name the repo had before. Another repo's main (the notes') is not looked after here.
Known limits, with appguard.py's (a program or script that pushes, `python3 -c` too; a function, alias or variable a shell's
start-up file gives git; the Edit or Write tool changing the guard): `GIT_DIR` and `GIT_WORK_TREE`, and a git alias that runs a
shell (`!sh -c ...`). A graphql merge is refused by appguard.py for every repo, its body in a file too.
"""
import collections
import json
import os
import re
import subprocess

import common

HERE = os.path.dirname(os.path.abspath(__file__))
SECONDS = 5  # for one answer of git or gh; the guard has 20 in all
REFUSE = ('The repo is private, so GitHub runs no tests on its pull requests: the only way onto main is `tools/brain/kf-merge <pr number>` (in the background), '
          'which runs every test on the exact commit first.')
NOT_STRAIGHT = ('Power Test: nothing goes straight into main, whatever it holds. Push your own branch, open a pull request, and merge that '
                'when `prwatch.py <n>` says it is ready.')
NOT_LATER = ('Power Test: GitHub is never told to merge it later (`--auto`): what comes after would go in unseen. Wait until `prwatch.py <n>` '
             'says it is ready, then merge that very commit: gh pr merge <n> --merge --match-head-commit <commit>')
NO_ANSWER = "Power Test: can't tell {}, so it is refused: GitHub does not answer."
NAME_IT = 'Power Test: {} must name the commit that was looked at, so that nothing added after the look goes in with it. Run: {}'
NO_MESSAGE = ('Power Test: a merge gets no message of its own (`--subject`, `--body`, `commit_message`, `--input`): GitHub closes a ticket named in it, '
              'also one that still waits for a line. Give the merge without it: gh pr merge <n> --merge --match-head-commit <commit>')
MERGE_VALUES = {'-b', '--body', '-F', '--body-file', '-t', '--subject', '-A', '--author-email', '--match-head-commit'}
MESSAGE = re.compile(r'--(?:body|body-file|subject)|-[dmrs]*[bFt].*', re.S)  # `gh pr merge`'s options for it, the value joined on or not
PUSH_VALUES = {'-o', '--push-option', '--repo', '--receive-pack', '--exec'}
# `gh api`'s options that take a value; gh reads `-iX PUT` as `--include -X PUT`. appguard.py reads `gh api` with it too.
API_OPTION = re.compile(r'(-i*[XfFHqtp]|--(?:method|raw-field|field|input|header|jq|template|preview|hostname|cache))(?:=?(.+))?', re.S)
MUTATIONS = re.compile(r'\b(mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest|mergeBranch|createCommitOnBranch|updateRefs?|deleteRef)\b')


# A command that reaches a main: the repo (owner/name) it is of, and how: `merge` a pull request (`pr`, as written: a number, address,
# branch or None for the branch one is on; `sha`, the commit it names; `later`: --auto; `message`: one of its own), else straight into it.
Way = collections.namedtuple('Way', 'repo merge pr sha later message', defaults=(False, None, None, False, False))


def run(*command, cwd=None):
    """Its stdout; None when it fails or takes too long."""
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=SECONDS, stdin=subprocess.DEVNULL, cwd=cwd)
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


def commit(word):
    """`word` when it names one commit whole; None for anything else (a short one, `$(git rev-parse HEAD)`)."""
    return word.lower() if re.fullmatch(r'[0-9a-fA-F]{40}', word or '') else None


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
        """Why the command `words`, run from `cwd`, may not get onto the repo's main this way; else None. `words` as
        appguard.py reads them: the line's variables in, the wrapper and alias around them gone. `gh_repo`: GH_REPO as `gh` gets it."""
        name = os.path.basename(words[0]) if words else ''
        way = self.git(words[1:], cwd) if name == 'git' else self.gh(words[1:], cwd, gh_repo or '') if name == 'gh' else None
        if not way or not way.repo:
            return None
        here = remote(HERE)
        ours, private = self.github(here)
        if private and self.github(way.repo)[0] == ours:
            return REFUSE
        if not common.power_test_on():
            return None
        if way.repo != here:
            its = self.github(way.repo)[0]
            if not ours or not its:
                return NO_ANSWER.format('whether this is the main of Codename: Kaiju')
            if its != ours:
                return None
        return NOT_STRAIGHT if not way.merge else NOT_LATER if way.later else NO_MESSAGE if way.message else self.merge(way, cwd, here)

    @staticmethod
    def merge(way, cwd, here):
        """Why the merge `way` is refused, or None."""
        import powergate  # only now: broken, it stops nothing but a merge, and that only while Power Test is on
        number, sha = way.pr, way.sha
        if not sha or not re.fullmatch(r'\d+', number or ''):
            try:
                found = json.loads(run('gh', 'pr', 'view', *([number] if number else []), *(['-R', way.repo] if number else []), '--json', 'number,headRefOid',
                                       cwd=cwd) or '')
                number, newest = str(found['number']), found['headRefOid']
            except (ValueError, KeyError, TypeError):
                return NO_ANSWER.format('which pull request and commit this merges')
        got = powergate.pull_request(number, sha or '')
        if got.code:
            return got.words
        if not sha:
            elsewhere = '' if remote(cwd) == here else f' -R {way.repo}'
            return NAME_IT.format('a merge', f'gh pr merge {number} --merge --match-head-commit {newest}{elsewhere}')
        return None

    # Each gives the Way the command reaches a main, or None.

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
        return Way(remote(cwd, (words or [options.get('--repo') or 'origin'])[0])) if reaches else None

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
        pr = next(iter(command[2:3]), None)
        found = re.search(r'(?:^#?|/pull/)(\d+)/?$', pr or '')
        return Way(slug(pr) or repo or slug(gh_repo) or gh_repo.lower() or remote(cwd), True, found[1] if found else pr,
                   commit(options.get('--match-head-commit')), options.get('--auto', 'false').lower() not in ('false', 'f', '0'),
                   any(MESSAGE.fullmatch(option) for option in options))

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
            return Way(remote(cwd)) if any(MUTATIONS.search(value) for value in fields.values()) else None
        found = re.fullmatch(r'repos/([^/]+/[^/]+)/(.+)', path)
        if not found:
            return None
        what = found[2]
        onto = (re.fullmatch(r'pulls/\d+/merge|git/refs/heads/main|branches/main/rename', what)
                or what == 'merges' and fields.get('base', 'main') in ('main', 'refs/heads/main')
                or what.startswith('contents/') and fields.get('branch', 'main') in ('main', 'refs/heads/main'))
        if not onto:
            return None
        merged = re.fullmatch(r'pulls/(\d+)/merge', what)
        return Way(remote(cwd) if '{' in found[1] or ':owner' in found[1] else found[1].lower(), bool(merged), merged and merged[1],
                   commit(fields.get('sha')) if merged else None, message=bool(merged) and (body or bool({'commit_title', 'commit_message'} & set(fields))))
