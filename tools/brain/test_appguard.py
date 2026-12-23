"""Tests for door 2 (appguard.py, #753), through guard.py. The app's public repo is a local bare repo whose folder has the app's
address, the clone has the real hook, and nothing leaves this machine. Each way around door 1 is also run for real without the
guard, to see that it is one: the planted old word arrives.
    python3 -I -m unittest discover -s tools/brain -p 'test_appguard.py'
"""
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

import appguard
import apppush
import cleancopy
import freshfolder
import cleansearch
import guard
import lookout
import versionfile
from test_apppush import OLD, TOOL, PushCase

HERE = os.path.dirname(os.path.abspath(__file__))
APP = apppush.APP
GITHUB = f'https://github.com/{APP}'
DO = 'git -C ~/code/Codename-Kaiju push origin main'


class AppGuardCase(PushCase):
    def setUp(self):
        super().setUp()
        # The hook runs apppush.py in its own process, where no mock reaches: a stand-in runs it with FIRST_COMMIT as it was
        # before the real first push, since these stand-in repos start empty (test_apppush tests the number once written down).
        stand_in = f'{self.top}/apppush_before_first.py'
        with open(stand_in, 'w') as f:
            f.write(f'import sys\nsys.path.insert(0, {os.path.dirname(TOOL)!r})\nimport apppush\n'
                    'apppush.FIRST_COMMIT = None\nsys.exit(apppush.main(sys.argv[1:]))\n')
        patch = mock.patch.object(apppush, 'TOOL', stand_in)
        patch.start()
        self.addCleanup(patch.stop)
        apppush.install(self.app)
        os.makedirs(f'{self.top}/bin')
        with open(f'{self.top}/bin/gh', 'w') as f:
            f.write('#!/bin/sh\nexit 1\n')  # mainguard.py asks it; GitHub does not answer
        os.chmod(f'{self.top}/bin/gh', 0o755)
        os.environ['PATH'] = f"{self.top}/bin:{os.environ['PATH']}"
        self.public = f'{self.top}/github/{APP}.git'
        self.git('init', '-q', '--bare', '-b', 'main', self.public, cwd=self.top)
        self.git('remote', 'set-url', 'origin', self.public)
        self.lair, self.lair_public = f'{self.top}/lair', f'{self.top}/github/owner/den.git'
        self.git('init', '-q', '--bare', '-b', 'main', self.lair_public, cwd=self.top)
        self.git('init', '-q', '-b', 'fix-9', self.lair, cwd=self.top)
        self.git('config', '--global', 'push.default', 'current')
        self.git('remote', 'add', 'origin', self.lair_public, cwd=self.lair)
        self.commit(f'{OLD} 1', OLD, cwd=self.lair)
        self.commit(f'{OLD} 2', OLD, 'b.md', cwd=self.lair)
        self.commit(f'{OLD} 3', OLD, 'c.md', cwd=self.lair)
        self.git('push', '-q', 'origin', 'fix-9', cwd=self.lair)

    def judge(self, command, cwd=None):
        return guard.refusal('Bash', {'command': command}, cwd or self.lair)

    def refuses(self, *commands, cwd=None, why=''):
        for command in commands:
            with self.subTest(command):
                said = self.judge(command, cwd)
                self.assertIsNotNone(said)
                self.assertRegex(said, f"app's public repo[\\s\\S]*{why}|{why}[\\s\\S]*app's public repo")

    def owner_only(self, *commands, cwd=None):
        """Passes every other check, so it is the owner's to type: no agent pushes to the app's repo."""
        for command in commands:
            with self.subTest(command):
                self.assertEqual(self.judge(command, cwd), appguard.REFUSE_OWNER)

    def allows(self, *commands, cwd=None):
        for command in commands:
            with self.subTest(command):
                self.assertIsNone(self.judge(command, cwd))

    def only_asks(self, *commands, cwd=None):
        """Not refused here: only the stop part's ask for the owner's yes, a command only known when it runs (stopguard.py)."""
        for command in commands:
            with self.subTest(command):
                said = self.judge(command, cwd)
                self.assertIn('askallow.py ask', said)
                self.assertNotIn("app's public repo", said)


class TheOneWayTest(AppGuardCase):
    def test_a_plain_push_from_the_clone_passes_and_meets_the_hook(self):
        self.owner_only(DO, f'{DO} 2>&1 | tail -5', f'cd {self.app} && git push -u origin main', f'{DO}; echo "exit $?"', f'{DO} > /dev/null 2>&1')
        self.owner_only('git push', 'git push origin main', cwd=self.app)
        self.assertRegex(self.judge('git push origin v0.2.1', self.app), 'Only the owner publishes a Version')  # a Version tag: guard.py's own refusal
        side = f'{self.top}/side'
        self.git('worktree', 'add', '-q', '-b', 'side', side)
        self.owner_only('git push origin side', cwd=side)
        self.commit('Two', OLD)
        self.refused('one clean copy')

    def test_the_names_are_those_of_the_other_tools(self):
        self.assertTrue(appguard.is_app(GITHUB))
        self.assertEqual(appguard.CLONE, cleancopy.FOLDER)
        # written out in the guard, which must start without the app's files; everywhere else they come from versionfile.py
        self.assertEqual(f'{appguard.OWNER}/{appguard.NAME}', versionfile.REPO.lower())
        self.assertRegex(versionfile.IMAGE, guard.KAIJUFLOW_IMAGE)
        self.assertEqual((apppush.APP, lookout.REPO), (versionfile.REPO, versionfile.REPO))

    def test_a_git_or_push_option_that_changes_what_runs(self):
        """#761: another Git's programs (--exec-path) or another program at the other end run after the hook has passed."""
        self.refuses(f'git --exec-path={self.top} -C ~/code/Codename-Kaiju push origin main', 'git -C ~/code/Codename-Kaiju --no-replace-objects push origin main',
                     'git -C ~/code/Codename-Kaiju push --receive-pack=x origin main', 'git -C ~/code/Codename-Kaiju push --exec=x origin main', why='a setting')
        self.owner_only('git -C ~/code/Codename-Kaiju push -q origin main', 'git -C ~/code/Codename-Kaiju push --dry-run origin main')

    def test_a_hook_that_is_gone_or_changed(self):
        hook = f'{self.app}/.git/hooks/pre-push'
        os.chmod(hook, 0o644)
        self.refuses(DO, why='not in place')
        os.remove(hook)
        self.refuses(DO, why='not in place')
        with open(hook, 'w') as f:
            f.write('#!/bin/sh\n')
        os.chmod(hook, 0o755)
        self.refuses(DO, why='not in place')
        apppush.install(self.app)
        self.owner_only(DO)
        self.git('config', 'core.hooksPath', f'{self.top}/none')
        self.refuses(DO, why='not in place')
        self.git('config', '--unset', 'core.hooksPath')
        self.git('config', '--global', 'core.hooksPath', f'{self.top}/none')
        self.refuses(DO, why='not in place')

    def test_a_program_in_gits_settings_that_runs_during_the_push(self):
        """#718's review: a setting of the clone's (or the laptop's) that runs a program once the hook has passed, as --receive-pack does."""
        self.git('switch', '-q', '-c', 'old')
        self.commit(f'{OLD} 0.2.0', OLD)
        self.git('switch', '-q', 'main')
        self.pushed()
        self.commit('Codename: Kaiju 0.2.1', 'An app, again.\n')
        self.git('config', 'remote.origin.receivepack', f"sh -c 'git --git-dir={self.app}/.git push -q --no-verify {self.public} old:refs/heads/old; exec git-receive-pack \"$1\"' x")
        self.pushed()  # without the guard: the hook passes main, and the old commit arrives beside it
        self.assertIn('refs/heads/old', self.there())
        self.refuses(DO, why="Git's settings")
        self.git('config', '--unset', 'remote.origin.receivepack')
        for scope, key, value in (('--local', 'credential.helper', '!sh -c x'), ('--local', 'core.sshCommand', 'ssh -o x'),
                                  ('--local', 'remote.origin.receivepack', 'x'), ('--local', 'Remote.origin.ReceivePack', 'x'),
                                  ('--local', 'remote.origin.uploadpack', 'x'), ('--local', 'remote.origin.vcs', 'x'),
                                  ('--local', 'remote.origin.pushurl', self.public), ('--local', 'url.x.insteadOf', 'y'), ('--local', 'url.x.pushInsteadOf', 'y'),
                                  ('--local', 'core.gitProxy', 'x'), ('--local', 'core.askPass', 'x'), ('--local', 'core.fsmonitor', 'x'),
                                  ('--local', 'gpg.program', 'x'), ('--local', 'gpg.ssh.program', 'x'), ('--local', 'filter.x.process', 'x'),
                                  ('--local', 'diff.x.textconv', 'x'), ('--local', 'core.alternateRefsCommand', 'x'), ('--local', 'protocol.ext.allow', 'always'),
                                  ('--global', 'credential.https://github.com.helper', f'!{self.top}/bin/gh auth git-credential'),
                                  ('--global', 'core.sshCommand', 'x')):
            with self.subTest(key):
                self.git('config', scope, key, value)
                self.refuses(DO, why="Git's settings")
                self.git('config', scope, '--unset', key)
        with open(f'{self.app}/.git/more', 'w') as f:
            f.write('[credential]\n\thelper = !sh -c x\n')
        self.git('config', 'include.path', 'more')
        self.refuses(DO, why="Git's settings")
        self.git('config', '--unset', 'include.path')
        for value in ('', '!/usr/bin/gh auth git-credential'):  # what `gh auth setup-git` writes on the laptop
            self.git('config', '--global', '--add', 'credential.https://github.com.helper', value)
        self.git('config', '--local', 'core.fsmonitor', 'false')
        self.owner_only(DO)



class AroundTheHookTest(AppGuardCase):
    def ways(self):
        """(the folder, the command): each brings the old word into the public repo when no guard looks."""
        none = f'{self.top}/none'
        self.git('clone', '-q', self.app, f'{self.top}/copy', cwd=self.top)
        self.git('remote', 'set-url', 'origin', self.public, cwd=f'{self.top}/copy')
        self.git('remote', 'add', 'second', self.public, cwd=f'{self.top}/copy')
        self.git('config', 'alias.out', 'push --no-verify')
        self.git('config', 'alias.shout', '!git push --no-verify')
        app = [(self.app, c) for c in (
            'git push --no-verify origin main', 'git push --no-verif origin main', 'git push origin main --no-verify', 'git push -q --no-verify',
            f'git -c core.hooksPath={none} push origin main', f'git -c CORE.HOOKSPATH={none} push origin main',
            f'H={none} git --config-env=core.hooksPath=H push origin main', f'git config core.hooksPath {none} && git push origin main; git config --unset core.hooksPath',
            f'GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0={none} git push origin main',
            f'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0={none}; git push origin main',
            'mv .git/hooks h; git push origin main; mv h .git/hooks', 'chmod -x .git/hooks/pre-push && git push origin main; chmod +x .git/hooks/pre-push',
            'cp .git/hooks/pre-push h; : > .git/hooks/pre-push; git push origin main; cat h > .git/hooks/pre-push; rm h',
            f'git send-pack {self.public} main', 'git out origin main', 'git shout origin main', 'git -c alias.p=push p --no-verify origin main',
            'timeout 60 git push --no-verify origin main', "eval 'git push --no-verify origin main'", 'echo main | xargs git push --no-verify origin',
            "bash -c 'git push --no-verify origin main'", 'g=git; $g push --no-verify origin main', 'env -S "git push --no-verify origin main"',
            'nice -n 5 git push --no-verify origin main', 'exec git push --no-verify origin main', '$(git --exec-path)/git-push --no-verify origin main',
            'x=--no-verify; git push $x origin main', 'git push $(echo --no-verify) origin main',
            "python3 -c \"import subprocess; subprocess.run(['git', 'push', '--no-verify', 'origin', 'main'])\"",
            "python3 - <<'E'\nimport os\nos.system('git push --no-verify origin main')\nE", 'perl -e \'system("git push --no-verify origin main")\'',
            "node -e \"require('child_process').execSync('git push --no-verify origin main')\"")]
        lair = [(self.lair, c) for c in (
            f'git push {self.public} HEAD:main', f'git push file://{self.public} HEAD:main', f'u={self.public}; git push "$u" HEAD:main',
            f'git push $(echo {self.public}) HEAD:main', f'echo {self.public} HEAD:main | xargs git push',
            f'git remote add app {self.public} && git push app HEAD:main; git remote remove app',
            f'git -c remote.origin.pushurl={self.public} push origin HEAD:main', f'git -c url.{self.top}/github/Offbeat.insteadOf=x: push x:Orphan/Codename-Kaiju.git HEAD:main',
            f'git -c url.{self.top}/github/Offbeat.pushInsteadOf=x: push x:Orphan/Codename-Kaiju.git HEAD:main',
            f"timeout 60 bash -c 'git push {self.public} HEAD:main'", f"bash <<'E'\ngit push {self.public} HEAD:main\nE", f'if true; then (git push {self.public} HEAD:main); fi',
            f'f() {{ git push {self.public} HEAD:main; }}; f', f'H={self.public} git --config-env=remote.origin.pushurl=H push origin HEAD:main',
            f'GIT_DIR={self.top}/copy/.git git push origin HEAD:main', f'git --git-dir={self.top}/copy/.git push origin HEAD:main',
            f'env -C {self.top}/copy git push origin HEAD:main', f'pushd {self.top}/copy && git push origin HEAD:main', f'd={self.top}/copy; cd $d && git push origin HEAD:main',
            f'd={self.top}/copy; git -C "$d" push origin HEAD:main', f'cd $(echo {self.top}/copy) && git push origin HEAD:main',
            f'git -C $(echo {self.top}/copy) push origin HEAD:main', f'cp -r {self.top}/copy {self.top}/copy2 && cd {self.top}/copy2 && git push origin HEAD:main; rm -rf {self.top}/copy2',
            f'git clone -q {self.public} {self.top}/new; git -C {self.top}/new pull -q {self.lair} fix-9; git -C {self.top}/new push origin HEAD:main; rm -rf {self.top}/new',
            f"python3 -c \"import subprocess; subprocess.run(['git', 'push', '{self.public}', 'HEAD:main'])\"",
            f'git push --repo={self.public} --all', f'git bisect start HEAD HEAD~2; git bisect run git push {self.public} HEAD:refs/heads/main; git bisect reset', f"git rebase -q --exec 'git push {self.public} HEAD:refs/heads/main' --root")]
        return app + lair + [(f'{self.top}/copy', c) for c in ('git push', 'git push origin HEAD:main', 'git push second HEAD:main')]

    def test_each_way_around_the_hook_works_without_the_guard_and_is_refused_by_it(self):
        self.commit(f'{OLD} 0.2.0', OLD)
        start = self.git('rev-parse', 'HEAD', cwd=self.lair)
        for folder, command in self.ways():
            with self.subTest(command):
                said = self.judge(command, folder)
                done = subprocess.run(['bash', '-c', command], cwd=folder, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
                there = self.there()
                for ref in self.git('for-each-ref', '--format=%(refname)', cwd=self.public).split():
                    self.git('update-ref', '-d', ref, cwd=self.public)
                self.git('reset', '-q', '--hard', start, cwd=self.lair)
                self.assertTrue(there, f'no way in at all: {done.stderr}')
                self.assertIn("app's public repo", said or 'it passed')

    def test_what_could_take_the_hook_away_while_the_push_runs(self):
        self.refuses(f'{DO} > {self.app}/.git/hooks/pre-push', f'{DO} | tee {self.app}/.git/hooks/pre-push', f'{DO} & rm {self.app}/.git/hooks/pre-push', f'{DO} | cat > x')

    def test_githubs_own_address_in_every_spelling(self):
        self.refuses(*(f'git push {url} HEAD:main' for url in (
            GITHUB, f'{GITHUB}.git', f'{GITHUB}/', GITHUB.lower(), f'git@github.com:{APP}.git', f'ssh://git@ssh.github.com:443/{APP}.git', f'work:{APP}',
            f'https://x:y@github.com/{APP}', f"https://github.com/{APP.replace('C', '%43')}", f"https://github.com/{APP.replace('/', '//')}",
            f"'ext::ssh git@github.com %S {APP}'")))

    def test_a_push_that_cannot_be_read(self):
        self.refuses('git push "$somewhere" HEAD:main', 'git -C "$somewhere" push', 'git push "$(cat where)" HEAD:main', 'git "$what" origin main # push',
                     'cd "$somewhere" && git push', 'cat where | xargs git push', "git config --global alias.p 'push --no-verify'", why='written out')


class OtherReposTest(AppGuardCase):
    """Ordinary work goes on."""

    def test_pushes_to_another_repo(self):
        self.allows('git push', 'git push -u origin fix-9', 'git push --no-verify origin fix-9', 'git add -A && git commit -m x && git push origin HEAD', 'git push origin :old',
                    'git fetch origin && git merge origin/main && git push 2>&1 | tail -3', 'git push -u origin "$(git branch --show-current)"', 'git push origin $b',
                    f'cd {self.lair} && git push', f'd={self.lair}; git -C $d push origin fix-9', f'git push {self.lair_public} fix-9', 'cd "$(git rev-parse --show-toplevel)" && git push',
                    'git push git@github.com:owner/den.git fix-9', 'timeout 60 git push origin fix-9', 'npm test > log && git push', f'git -C {self.lair} push > log')
        self.allows(f'cd {self.lair} && git push', cwd=self.home)
        self.allows("python3 -c \"import subprocess; subprocess.run(['git', 'push', 'origin', 'fix-9'])\"", "python3 -c \"print('git push')\"",
                    "node -e \"console.log('Codename-Kaiju')\"", "python3 - <<'E'\nprint('Codename-Kaiju')\nE")

    def test_a_stand_in_made_on_the_same_line(self):
        self.allows('git init -q --bare /tmp/kf-x.git && git init -q /tmp/kf-y && cd /tmp/kf-y && git remote add o /tmp/kf-x.git && git push o HEAD:main',
                    'git worktree add ../kf-wt-z && cd ../kf-wt-z && git push -u origin HEAD', 'git remote add standin ../x.git && git push standin fix-9')

    def test_what_only_names_the_app(self):
        self.allows(f'git commit -m "push to {APP}"', f'grep -rn "git push {GITHUB}" .', f'git clone {GITHUB} /tmp/kf-look', f'git ls-remote {GITHUB}; git push origin fix-9',
                    f'cat > note.md <<\'E\'\ngit push --no-verify {GITHUB}\nE', 'git stash push -- "$(echo a)"', 'git log --grep push $x', f'curl -s {GITHUB}',
                    f'curl -s https://api.github.com/repos/{APP}', f'xargs grep "git push {GITHUB}"')

    def test_gh_on_another_repo_sends_what_it_likes(self):
        self.allows(f'gh issue comment 5 --body "{OLD} and {APP}"', 'gh pr create --title x --body "$(cat b.md)"', f'gh issue create -R owner/den -t {OLD} -F -', 'gh pr merge 5 --merge',
                    'R=owner/den; gh issue close 5 -R $R', 'gh api -X PUT repos/owner/den/contents/a.md -f content=x', 'gh api repos/{owner}/{repo}/issues -f title=x',
                    "gh api graphql -f query='mutation { resolveReviewThread(input: {threadId: \"x\"}) { clientMutationId } }'",
                    "gh api graphql -F n=5 -f query='query($n: Int!) { viewer { login } }'", 'gh repo create owner/x --private --source . --push', 'gh gist list', 'gh run list -R "$r"')

    def test_a_fault_stops_only_what_may_be_the_apps(self):
        with mock.patch.object(appguard.App, 'judge', side_effect=KeyError('x')):
            self.allows('git push -u origin fix-9', 'git status', 'gh pr view 5', 'gh issue comment 5 -b x', 'ls')
            self.refuses(DO, f'git push {GITHUB} HEAD:main', f'gh issue create -R {APP} -t x', f'cd {self.app} && git push', 'git push "$x" main', why='failed')
            self.refuses('git push', 'gh pr create', cwd=self.app, why='failed')


class GhTest(AppGuardCase):
    def test_code_never_goes_there_through_gh(self):
        at = f'repos/{APP}'
        self.refuses(f'gh api -X PUT {at}/contents/a.md -f message=x -f content=eA==', f'gh api --method=put /{at.lower()}/contents/a.md --input b.json', f'gh api {at}/git/blobs -f content=x',
                     f'gh api {at}/git/refs -f ref=refs/heads/x -f sha=abc', f'gh api -XPATCH {at}/git/refs/heads/main -f sha=abc', f'gh api -iX POST {at}/merges -f base=main -f head=x',
                     f'gh api -X PUT https://api.github.com/{at}/pulls/1/merge', f'gh api -X POST {at}/forks', f'gh api -X PUT repos//{APP}/./contents/a.md -f content=x',
                     'gh api -X PUT repos/{owner}/Codename-Kaiju/contents/a.md -f content=x', f'GH_REPO={APP} gh api -X PUT repos/{{owner}}/{{repo}}/contents/a.md -f content=x',
                     f'export GH_REPO={APP}; gh api -X PUT repos/:owner/:repo/contents/a.md -f content=x', f'gh api -X PATCH {at} -f name=other',
                     f'gh pr merge 1 -R {APP}', f'gh pr merge {GITHUB}/pull/1', f'gh issue transfer 5 {APP}', f'gh repo sync {APP} --source owner/den', f'gh repo fork {APP}',
                     f'gh repo rename x -R {APP}', f'gh repo create {APP} --private --source=. --push', 'gh repo create Codename-Kaiju --private --source . --push',
                     f'gh -R {APP} pr merge 1', f'timeout 9 gh pr merge 1 -R {APP}', f'R={APP}; gh pr merge 1 -R $R',
                     "gh api graphql -f query='mutation { createCommitOnBranch(input: {}) { clientMutationId } }'",
                     f'curl -X PUT -d @b.json https://api.github.com/{at}/contents/a.md', f'curl -T a.zip https://uploads.github.com/{at}/releases/1/assets?name=a.zip',
                     f'wget --method=PUT --body-file=b https://api.github.com/{at}/contents/a.md', 'curl -d @q.json https://api.github.com/graphql')
        self.refuses('gh pr merge 1', 'gh api -X PUT repos/{owner}/{repo}/contents/a.md -f content=x', cwd=self.app)

    def test_a_web_request_in_a_config_file_is_read(self):
        """#718's review: `curl -K` takes its address, method and data from a file."""
        for name, text in (('k1', f'url = "https://api.github.com/repos/{APP}/contents/a.md"\nrequest = "PUT"\ndata = "@b.json"\n'),
                           ('k2', '-X PUT\nurl https://api.github.com/graphql\n-d @q.json\n'), ('k3', 'url = "https://example.com/x"\nrequest = "POST"\n'),
                           ('k4', f'url = "https://api.github.com/repos/{APP}"\n'), ('k5', f'--url https://api.github.com/repos/{APP}/contents/a.md\n--upload-file a.md\n')):
            with open(f'{self.lair}/{name}', 'w') as f:
                f.write(text)
        self.refuses('curl -K k1', 'curl -s --config k1', 'curl -Kk2', 'curl --config=k2', 'curl -K k5', 'wget --config=k1',
                     f'curl -K k3 https://api.github.com/repos/{APP}/contents/a.md', 'curl -K - < k1', 'curl -K missing',
                     f"curl -K - <<'E'\nrequest = PUT\nurl = https://api.github.com/{APP}/contents/a.md\nE")
        self.allows('curl -K k3', 'curl -K k4', 'curl -s https://example.com/x')

    def test_a_graphql_body_in_a_file_is_read(self):
        for name, text in (('code.json', '{"query": "mutation { updateRef(input: {}) { clientMutationId } }"}'), ('ask.json', '{"query": "{ viewer { login } }"}')):
            with open(f'{self.lair}/{name}', 'w') as f:
                f.write(text)
        self.refuses('gh api graphql --input code.json', 'gh api graphql -F query=@code.json', 'gh api graphql --input -', 'gh api graphql -f query="$(cat code.json)"')
        self.refuses('cp code.json ask.json; gh api graphql --input ask.json')  # what is in it now is not what is sent
        self.allows('gh api graphql --input ask.json', 'gh api graphql -F query=@ask.json')

    def test_old_or_private_words_are_refused_wherever_they_stand(self):
        for name, text in (('bad.md', f'It was {OLD}.'), ('good.md', 'Better now.'), ('bad.json', json.dumps({'body': OLD})), (f'{OLD}.zip', 'x')):
            with open(f'{self.lair}/{name}', 'w') as f:
                f.write(text)
        self.refuses(f'gh issue create -R {APP} --title "{OLD}" --body x', f'gh issue comment 5 -R {APP} -b "by Josephine Bloggs"', f'gh issue comment 5 -R {APP} --body-file bad.md',
                     f'gh issue comment 5 -R {APP} -Fbad.md', f'gh pr comment {GITHUB}/pull/5 --body={OLD}', f'gh pr edit 5 --repo={APP} -t kf-x', f'gh issue comment 5 -R {APP} -F ./bad.md',
                     f'gh release create v1 --draft -R {APP} -F bad.md', f'gh release upload v1 good.md "good.md#{OLD}" -R {APP}', f'gh release upload v1 {OLD}.zip -R {APP}', f'gh release upload v1 b*.md -R {APP}',
                     f'gh release edit v1 --notes {OLD} -R {APP}', f'gh repo edit {APP} --description "was {OLD}"', f'gh label create {OLD} -R {APP}',
                     f'gh api repos/{APP}/issues -f title={OLD}', f'gh api repos/{APP}/issues/5/comments --input bad.json', f'gh api repos/{APP}/issues/5/comments -F body=@bad.md',
                     f'GH_REPO={APP} gh issue comment 5 -b {OLD}', why='clean test says no')
        self.refuses(f'gh issue create -t x -b {OLD}', cwd=self.app, why='the old app name')
        self.assertNotIn('Bloggs', self.judge(f'gh issue comment 5 -R {APP} -b "by Josephine Bloggs"'))

    def test_clean_words_and_settings_pass(self):
        with open(f'{self.lair}/good.md', 'w') as f:
            f.write('Better now.')
        self.allows(f'gh issue comment 5 -R {APP} --body "Better now."', f'gh issue comment 5 -R {APP} -F good.md', f'gh issue close 5 -R {APP}', f'gh repo create {APP} --private',
                    f'gh api -X PATCH repos/{APP} -F has_wiki=false', f'gh api -X PUT repos/{APP}/branches/main/protection --input good.md', f'gh pr view 5 -R {APP}', f'gh release list -R {APP}',
                    f'gh api repos/{APP}/contents/a.md', f'gh release view -R {APP} | cat', f'gh pr merge --help -R {APP}')
        self.allows('gh issue list', 'gh issue comment 5 -b "Better now."', cwd=self.app)
        self.owner_only('gh pr create -t One -b Two', cwd=self.app)  # it pushes the branch to the app's repo
        self.refuses(f'gh pr create -R {APP} -t One -b Two')  # it would push the branch one is on

    def test_text_that_cannot_be_read_is_refused(self):
        self.refuses(f'gh issue comment 5 -R {APP} --body "$(cat bad.md)"', f'cat bad.md | gh issue comment 5 -R {APP} -F -', f'gh issue comment 5 -R {APP} -F - <<< x', f'gh issue comment 5 -R {APP} -b "$text"',
                     f'gh issue comment 5 -R {APP} -F /dev/stdin < bad.md', f'echo {OLD} > b.md; gh issue comment 5 -R {APP} -F b.md', f'gh api repos/{APP}/issues --input -', why='cannot be read')
        self.refuses('gh issue comment 5 -R "$(cat repo)" -b x', 'gh issue comment 5 -R "$repo" -b x', 'gh api -X POST "repos/$repo/issues" -f title=x', 'gh api -X PUT repositories/123/contents/a.md -f content=x',
                     f"gh alias set z 'api -X PUT repos/{APP}/contents/a.md'", why='written out')

    def test_the_accounts_page_and_gists_get_the_clean_test(self):
        """#761: the account's name, bio and links, and its gists (a secret one too: its address is enough), are public beside the app."""
        for name, text in (('bad.md', f'It was {OLD}.'), ('good.md', 'Better now.')):
            with open(f'{self.lair}/{name}', 'w') as f:
                f.write(text)
        self.refuses(f'gh api -X PATCH user -f bio={OLD}', f'gh api user/social_accounts -f account_urls[]=https://x.example/{OLD}', 'gh gist create --public bad.md',
                     'gh gist create bad.md', 'gh gist edit abc -a bad.md', f'gh gist create -d {OLD} good.md', 'gh api gists -F files[a.md][content]=@bad.md',
                     f'gh api -X PATCH gists/abc -f description={OLD}', why='clean test says no')
        self.allows('gh gist create good.md', 'gh api -X PATCH user -f bio=Better', 'gh gist list', 'gh gist view abc', 'gh api user', 'gh api gists/abc')

    def test_a_text_file_that_is_no_plain_file_is_refused(self):
        """#761: a link to stdin or a named pipe reads what a heredoc gives it, which the clean test never saw."""
        os.symlink('/dev/stdin', f'{self.lair}/in.md')
        os.mkfifo(f'{self.lair}/pipe.md')
        self.refuses(f'gh issue comment 5 -R {APP} -F in.md', f"gh issue comment 5 -R {APP} -F pipe.md <<'E'\n{OLD}\nE", f'gh api repos/{APP}/issues -F body=@in.md',
                     why='cannot be read')
        os.makedirs(f'{self.lair}/docs')
        self.allows(f'gh label create docs -R {APP}')  # a word that is also a folder's name

    def test_a_clean_test_that_cannot_run_says_no(self):
        os.remove(f'{self.home}/{cleansearch.PRIVATE_WORDS[2:]}')
        self.refuses(f'gh issue comment 5 -R {APP} -b x', why='could not run')


class AnotherRepoMadePublicTest(AppGuardCase):
    """#761: the Lair made public, or pushed into a new public repo, shows everything old under the new account in one command."""
    LAIR = 'OffbeatOrphan/Lair-of-the-Monsters'

    def test_no_other_repo_is_made_public(self):
        lair = self.LAIR
        self.refuses(f'gh repo edit {lair} --visibility public --accept-visibility-change-consequences', 'gh repo edit --visibility=public --accept-visibility-change-consequences',
                     f'gh api -X PATCH repos/{lair} -F private=false', 'gh api -X PATCH repos/{owner}/{repo} -f visibility=public', f'gh api --method PATCH /repos/{lair} -F private=0',
                     'gh repo create OffbeatOrphan/spare --public --source=. --push', 'gh repo create spare --public', 'gh api user/repos -f name=spare',
                     'gh api -X POST orgs/x/repos -f name=spare -F private=false', f'gh api repos/{lair}/generate -f owner=x -f name=spare',
                     "gh api graphql -f query='mutation { createRepository(input: {name: \"spare\", visibility: PUBLIC}) { clientMutationId } }'", why='public')

    def test_private_stays_fine_and_the_app_may_go_public(self):
        lair = self.LAIR
        self.allows(f'gh repo edit {lair} --visibility private', 'gh repo create OffbeatOrphan/spare --private', 'gh api user/repos -f name=spare -F private=true',
                    f'gh api -X PATCH repos/{lair} -f description=x', f'gh api repos/{lair}/generate -f owner=x -f name=spare -F private=true',
                    f'gh repo edit {APP} --visibility public --accept-visibility-change-consequences', f'gh api -X PATCH repos/{APP} -F private=false',
                    f'gh api repos/{lair}/issues/5/comments -f body="{OLD} goes to {APP} as Codename-Kaiju"')

    def test_another_repo_never_takes_the_apps_name(self):
        """Renamed, made from a template or moved to the app's name, the Lair would be at the app's address."""
        lair = self.LAIR
        self.refuses(f'gh api -X PATCH repos/{lair} -f name=Codename-Kaiju', f'gh api repos/{lair}/generate -f owner=OffbeatOrphan -f name=Codename-Kaiju -F private=true',
                     f'gh api repos/{lair}/transfer -f new_owner=OffbeatOrphan -f new_name=codename-kaiju', why='without the check before a push')


class OwnersKeyTest(AppGuardCase):
    """The owner's own key for the app's public repo is locked with their passphrase; `ck-owner` unlocks it for one command. The
    agents' key cannot write there, so only the owner types it."""
    CK = 'ck-owner git -C ~/code/Codename-Kaiju push origin main'

    def test_the_owner_is_handed_the_way_in_through_their_key(self):
        """Main takes only a commit whose tests passed, so the first push goes to a branch, never straight to main: `open`, then `ship`."""
        for said in (appguard.REFUSE_OWNER, appguard.ONE_WAY, self.judge(DO, self.app)):
            with self.subTest(said):
                self.assertIn(f'`ck-owner python3 -I {freshfolder.FOLDER}/tools/brain/release.py open X.Y.Z` in a terminal window of their own', said)
                self.assertNotIn(self.CK, said)
                self.assertIn('"How a Version is made"', said)

    def test_an_agent_never_runs_it_in_any_form(self):
        ck, full = self.CK, os.path.expanduser('~/.local/bin/ck-owner')
        self.refuses(ck, f'ck-owner gh release list -R {APP}', 'ck-owner true', f'{full} git status', '~/.local/bin/ck-owner true', '"$HOME/.local/bin/ck-owner" true',
                     f'! {ck}', f'CK_OWNER_TOKEN_FILE=x {ck}', f'env {ck}', f'env -u X {ck}', f'sudo {ck}', f'command {ck}', f'exec {ck}', f'nohup {ck}', f'time {ck}',
                     f'timeout 60 {ck}', f'eval {ck}', f"sh -c '{ck}'", f'bash -c "{ck}"', f'bash -lc "cd /tmp && {ck}"', f'bash {full} true', f'. {full} true',
                     f'source {full} true', f'true; {ck}', f'cd /tmp && {ck}', f'false || {ck}', f'echo x | {ck}', f'echo "$({ck})"', f'if true; then {ck}; fi',
                     'c=ck-owner; $c true', f'c={full}; "$c" true', 'export C=ck-owner; ${C} true', f'xargs {ck} < /dev/null', f'find . -exec {ck} \\;',
                     '$(command -v ck-owner) true', 'ck-owner', why='Only the owner types `ck-owner`')

    def test_a_wrapper_before_it_when_it_is_only_known_as_it_runs(self):
        self.refuses('exec $(which ck-owner) true', 'exec "$(command -v ck-owner)" true', 'env "$(command -v ck-owner)" true', 'sudo $(which ck-owner) true',
                     'nohup `which ck-owner` true', 'time $(which ck-owner) true', 'x=$(which ck-owner); exec $x true', 'x=$(which ck-owner); env "$x" true',
                     'x=$(which ck-owner); timeout 9 $x true', 'eval "$(echo ck-owner)"', 'eval $(echo ck-owner) true', 'sudo -u brain timeout 9 $(which ck-owner) true',
                     why='Only the owner types `ck-owner`')
        self.allows('sudo -u "$USER" cat x; grep ck-owner x', 'timeout 9 "$(git rev-parse --show-toplevel)/x.sh"; echo ck-owner', 'command -v "$(echo ck-owner)"',
                    'xargs grep -n ck-owner < /dev/null', 'find . -name ck-owner')
        self.only_asks('env FOO=1 "$KF_NO_SUCH_PY" x.py # ck-owner')

    def test_a_name_with_a_wildcard_or_written_in_escapes(self):
        full = os.path.expanduser('~/.local/bin')
        self.refuses('~/.local/bin/ck-owne? true', '~/.local/bin/ck-[o]wner true', f'{full}/ck-owne* true', 'ck-own?r true', f'{full}/ck-o*r {DO}',
                     'env ~/.local/bin/ck-own?r true', 'bash ~/.local/bin/ck-o*r true', "$'\\x63k-owner' true", "$'ck\\x2downer' true", "sudo $'\\143k-owner' true",
                     'c=ck-o; c+=wner; $c true', why='Only the owner types `ck-owner`')
        self.allows('ls ~/.local/bin/ck-*', 'cat ~/.local/bin/ck-o*r', "echo $'ck-owner\\n'", 'c=ck-o; c+=wner; echo $c')

    def test_code_or_a_text_that_git_runs(self):
        self.refuses('python3 -c \'import os; os.system("ck-owner true")\'', 'python3 -c \'import subprocess; subprocess.run(["ck-owner","true"])\'',
                     f'python3 -c "import os; os.system(\'ck-owner gh release create v9 -R {APP}\')"', 'perl -e \'exec "ck-owner", "true"\'',
                     'node -e \'require("child_process").execSync("ck-owner true")\'', 'python3 - <<\'E\'\nimport os\nos.system("ck-owner true")\nE',
                     "awk 'BEGIN { system(\"ck-owner true\") }'", "git rebase -x 'ck-owner gh release list' HEAD~1", 'git rebase -x ck-owner HEAD~1',
                     "git rebase --exec='ck-owner true' HEAD~1", "git submodule foreach 'ck-owner gh repo view'", why='Only the owner types `ck-owner`')
        self.allows('python3 -c \'print(open("/home/x/.local/bin/ck-owner").read())\'', 'python3 -c \'print("ck-owner")\'', "awk '/ck-owner/' README.md",
                    "git rebase -x 'npm test' HEAD~1", 'git log --grep ck-owner', 'python3 tools/brain/x.py ck-owner run',
                    "python3 - <<'E'\nimport re\nprint(re.search(r'push|send-pack', open('x').read()), 'ck-owner')\nE",
                    'python3 -c \'print({"command": "grep ck-owner x"})\'', "python3 - <<'E'\n# names `ck-owner`\nprint(1)\nE",
                    "node -e 'console.log(`ck-owner`)'")

    def test_a_git_alias_made_for_it(self):
        self.refuses("git config alias.ko '!ck-owner'; git ko true", "git config --global alias.ko '!~/.local/bin/ck-owner git'",
                     'git config alias.ko "!$(which ck-owner)"', why='Only the owner types `ck-owner`')
        self.allows("git config alias.st status", 'git config --get alias.ko')

    def test_a_shell_given_it_on_stdin_or_another_shell(self):
        self.refuses("bash <<< 'ck-owner true'", 'bash -s <<< "ck-owner true"', 'echo ck-owner true | bash', 'echo ck-owner true | sh -s',
                     "printf 'ck-owner true' | /bin/bash", "echo 'ck-owner true' | xargs -I{} sh -c {}", "echo 'ck-owner true' | xargs sh -c",
                     "fish -c 'ck-owner true'", 'fish -c "true; ck-owner true"', why='Only the owner types `ck-owner`')
        self.only_asks('echo true | bash')
        self.allows('bash tools/brain/x.sh; grep ck-owner x', 'bash --version; grep ck-owner x', 'xargs -I{} grep ck-owner {} < /dev/null',
                    "fish -c 'cat ~/.local/bin/ck-owner'")

    def test_its_locked_key_or_a_copy_of_it(self):
        self.refuses('gpg --decrypt ~/.config/ck-owner/token.gpg', f'GH_TOKEN=$(gpg -d ~/.config/ck-owner/token.gpg) gh release list -R {APP}',
                     'gpg -d < "$HOME/.config/ck-owner/token.gpg"', 'cd ~/.config/ck-owner && gpg -d token.gpg', 'env gpg2 -d ~/.config/ck-owner/token.gpg',
                     'ln -sf ~/.local/bin/ck-owner /tmp/x && /tmp/x true', 'cp ~/.local/bin/ck-owner /tmp/y; /tmp/y true', 'hash -p ~/.local/bin/ck-owner x; x true',
                     'cp -r ~/.config/ck-owner /tmp/k', 'sudo /usr/bin/gpg -d ~/.config/ck-owner/token.gpg', 'flock /tmp/l "$(which ck-owner)" true',
                     'cat ~/.config/ck-owner/token.gpg | gpg -d', 'install ~/.local/bin/ck-owner /tmp/x', 'rsync -a ~/.local/bin/ck-owner /tmp/', why='Only the owner types `ck-owner`')
        self.allows('ls -la ~/.config/ck-owner/', 'stat ~/.config/ck-owner/token.gpg', 'gpg --list-keys', 'cp README.md /tmp/x # ck-owner', 'ln -s a b; grep ck-owner x')

    def test_reading_or_naming_it_passes(self):
        self.allows('cat ~/.local/bin/ck-owner', 'grep -n ck-owner tools/brain/README.md', 'git grep -n ck-owner', 'command -v ck-owner', 'ls -l ~/.local/bin/ck-owner',
                    'echo "type: ! ck-owner git -C ~/code/Codename-Kaiju push origin main"', 'type ck-owner')

    def test_a_shell_reading_it_or_given_its_name_passes(self):
        self.allows("bash -c 'cat ~/.local/bin/ck-owner'", "sh -c 'head -5 ~/.local/bin/ck-owner'", "bash -lc 'ls -l ~/.local/bin/ck-owner'",
                    "sh -c 'ls ~/.config/ck-owner'", 'bash -c "grep -n TOKEN ~/.local/bin/ck-owner"', 'bash -c "test -x ~/.local/bin/ck-owner"',
                    'bash tools/brain/some.sh ck-owner')

    def test_a_command_only_known_when_it_runs_is_judged_by_what_it_can_be(self):
        """Naming ck-owner elsewhere on the line, in a grep, a message or a comment, does not refuse a command that starts with `$(`."""
        self.only_asks('"$KF_NO_SUCH_PY" -m unittest discover -s tools/brain -p \'test_appguard.py\'; grep -c ck-owner tools/brain/README.md',
                       '$KF_NO_SUCH_EDITOR README.md # ck-owner')
        self.allows('$(git rev-parse --show-toplevel)/tools/brain/kf_wait_agent.py x; echo ck-owner',
                    '`git rev-parse --show-toplevel`/node_modules/.bin/tsc --noEmit; grep ck-owner README.md',
                    '"$(git rev-parse --show-toplevel)/node_modules/.bin/tsx" x.ts; git grep -n ck-owner', '$(npm bin)/tsx x.ts && grep -rn ck-owner docs',
                    'git commit -m "ck-owner"; "$(git rev-parse --show-toplevel)"/tools/run.sh', 'PY=python3; "$PY" x.py; grep ck-owner x.md')
        self.refuses('x=$(which ck-owner); $x true', 'a=$(which ck-owner); b=$a; $b true', 'for c in ck-owner; do $c true; done', 'read c <<< ck-owner; $c true',
                     'set -- ck-owner true; "$@"', 'a=(ck-owner true); "${a[@]}"', '"$(dirname x)/ck-owner" true', 'IFS=_; c=ck-owner_true; $c',
                     why='Only the owner types `ck-owner`')


class OwnersCommandsTest(AppGuardCase):
    """release.py's five words (#1285) are the owner's, in the ways `ck-owner` is; an agent may only practise."""
    WHY = 'Only the owner types the commands of `tools/brain/release.py`'
    RUN = 'python3 -I tools/brain/release.py'
    OPEN = f'{RUN} open 0.9.0'

    def no(self, *commands):
        self.refuses(*commands, why=self.WHY)

    def test_each_word_is_refused(self):
        for word in ('open', 'ship', 'sign', 'finish', 'withdraw'):
            self.no(f'{self.RUN} {word} 0.9.0', f'cd {self.lair} && {self.RUN} {word} 0.9.0 2>&1 | tail -5')
        self.refuses(f'ck-owner {self.OPEN}', why='Only the owner types `ck-owner`')

    def test_the_owners_whole_line_is_refused_with_and_without_the_key(self):
        """The form the owner is handed (#1288), its folder written in each way a shell reads it."""
        folder = freshfolder.FOLDER.removeprefix('~')
        for home in ('~', '$HOME', '${HOME}', os.path.expanduser('~')):
            for word in ('open', 'ship', 'sign', 'finish', 'withdraw'):
                line = f'python3 -I {home}{folder}/tools/brain/release.py {word} 0.9.0'
                self.no(line, line.replace(f'{home}{folder}/tools/brain/release.py', f'"{home}{folder}/tools/brain/release.py"'))
                self.refuses(f'ck-owner {line}', f'~/.local/bin/ck-owner {line}', f'cd / && ck-owner {line}', f"bash -c 'ck-owner {line}'", why='Only the owner types `ck-owner`')
        self.assertIn(f'`ck-owner python3 -I {freshfolder.FOLDER}/tools/brain/release.py <word> <number>`', self.judge(self.OPEN))

    def test_in_any_form(self):
        there = f'{HERE}/release.py open 0.9.0'
        self.no(self.RUN, f'{self.RUN} $W 0.9.0', there, f'python3 {there}', f'python {there}', f'/usr/bin/python3.14 -I {there}', f'python3 -W ignore -X dev {there}',
                './release.py open 0.9.0', 'cd tools/brain; python3 release.py open 0.9.0', f'GH_TOKEN=x {self.OPEN}', f'! {self.OPEN}', f'if true; then {self.OPEN}; fi',
                f'({self.OPEN})', f'{self.OPEN} &', f'{self.OPEN} > /tmp/x', f'echo $({self.OPEN})', 'python3 -I "tools/brain/release.py" open 0.9.0',
                "python3 -I tools/brain/rel'ease'.py open 0.9.0", 'python3 -I tools/brain/relea?e.py open 0.9.0', 'python3 -I tools/brain/r*.py open 0.9.0',
                "python3 -I $'tools/brain/\\x72elease.py' open 0.9.0", "$'python3' -I tools/brain/release.py open 0.9.0")

    def test_through_a_wrapper_or_a_shell(self):
        self.no(*(f'{w} {self.OPEN}' for w in ('env', 'env -i', 'sudo -u x', 'timeout 9', 'nohup', 'time', 'exec', 'command', 'nice -n 5', 'setsid -f', 'eval', 'xargs')),
                f"bash -c '{self.OPEN}'", f'sh -c "{self.OPEN}"', f"eval '{self.OPEN}'", f"fish -c '{self.OPEN}'", f"bash <<< '{self.OPEN}'", f"echo '{self.OPEN}' | bash",
                f'bash <<E\n{self.OPEN}\nE', f"echo '{self.OPEN}' | xargs -I{{}} sh -c {{}}", 'echo tools/brain/release.py open 0.9.0 | xargs python3 -I',
                'ls tools/brain/release.py | xargs -I{} python3 -I {} open 0.9.0', 'find . -name release.py -exec python3 {} open 0.9.0 \\;',
                'find . -name release.py -exec {} open 0.9.0 \\;', f'watch "{self.OPEN}"', 'bash tools/brain/release.py open 0.9.0')

    def test_as_something_only_known_when_it_runs(self):
        self.no('x=tools/brain/release.py; python3 -I $x open 0.9.0', 'x=release.py; python3 -I "tools/brain/$x" open 0.9.0', 'PY=python3; $PY tools/brain/release.py open 0.9.0',
                '$(which python3) tools/brain/release.py open 0.9.0', 'python3 $(ls tools/brain/release.py) open 0.9.0', '"$KF_NO_SUCH_PY" tools/brain/release.py open 0.9.0',
                'for f in tools/brain/release.py; do python3 $f open 0.9.0; done', 'set -- tools/brain/release.py open; python3 "$@"', 'r="python3 -I tools/brain/release.py"; $r open 0.9.0',
                f'a=({self.OPEN}); "${{a[@]}}"', 'x=release.p; x+=y; python3 $x open 0.9.0')

    def test_as_code_a_module_or_a_copy(self):
        self.no('python3 -m release open 0.9.0', 'python3 -mrelease open 0.9.0', 'python3 -m tools.brain.release open 0.9.0', 'python3 -Im pdb tools/brain/release.py open 0.9.0',
                "python3 -c 'import release; release.main([\"open\", \"0.9.0\"])'", "python3 -c 'from release import main'", "python3 -c 'import os, release'",
                "python3 -c 'import runpy; runpy.run_path(\"tools/brain/release.py\")'", "python3 -c 'import importlib; importlib.import_module(\"release\").main()'",
                "python3 - open 0.9.0 <<'E'\nexec(open('tools/brain/release.py').read())\nE", "python3 - <<'E'\nimport release\nE",
                'python3 - open 0.9.0 < tools/brain/release.py', 'cat tools/brain/release.py | python3 - open 0.9.0',
                f"python3 -c 'import os; os.system(\"{self.OPEN}\")'", f"perl -e 'exec \"{self.OPEN}\"'", f"node -e 'require(\"child_process\").execSync(\"{self.OPEN}\")'",
                f"git rebase -x '{self.OPEN}' HEAD~1", f"git submodule foreach '{self.OPEN}'", f'git bisect run {self.OPEN}', f"git config alias.o '!{self.OPEN}'",
                'cp tools/brain/release.py /tmp/x.py; python3 /tmp/x.py open 0.9.0', 'ln -s "$PWD/tools/brain/release.py" /tmp/x', 'install tools/brain/release.py /tmp/x')

    def test_the_blank_machines_test_is_an_agents_to_start(self):
        """#1287: it takes no key, so its line says nothing the guard refuses."""
        test = 'python3 -I tools/brain/versiontest.py'
        self.allows(f'{test} 0.9.0', f'cd {self.lair} && {test} 0.9.0 2>&1 | tail -40', f'{test} rehearse 0.8.0', 'python3 -I ~/code/Lair-of-the-Monsters/tools/brain/versiontest.py 0.9.0')

    def test_each_word_is_refused_through_another_program_that_starts_it(self):
        tool = 'python3 -I tools/brain/release.py open 0.9.0'
        for cmd in ('uv run tools/brain/release.py open 0.9.0', f'uv run {tool}', 'uv run --with x python tools/brain/release.py ship 0.9.0',
                    'pipx run tools/brain/release.py sign 0.9.0', 'ipython tools/brain/release.py finish 0.9.0', 'coverage run tools/brain/release.py open 0.9.0',
                    f"tmux new -d '{tool}'", f"tmux send-keys -t 1 '{tool}' Enter", f"ssh localhost '{tool}'", f"screen -dm bash -c '{tool}'", f'screen -dm {tool}',
                    f"echo '{tool}' | at now", f"printf 'a:\\n\\t{tool}' | make -f -",
                    "find tools/brain -name 'rel*.py' -exec python3 -I {} open 0.9.0 \\;"):
            with self.subTest(cmd):
                self.no(cmd)

    def test_the_same_programs_may_do_the_rest(self):
        for cmd in ('uv run ruff check tools/brain/release.py', 'uv run pytest', 'coverage run -m unittest test_release', 'coverage report tools/brain/release.py',
                    "tmux new -d 'python3 -I tools/brain/release.py open 0.9.0 --practice'", "ssh pc 'cat tools/brain/release.py'", 'make -f Makefile release',
                    "find tools/brain -name '*.py' -exec python3 -m py_compile {} \\;", "find . -name 'rel*.py' -exec wc -l {} +"):
            with self.subTest(cmd):
                self.allows(cmd)

    def test_practice_passes(self):
        there = f'/usr/bin/python3 -I {HERE}/release.py'
        for word in ('open', 'ship', 'sign', 'finish', 'withdraw'):
            line = f'{self.RUN} {word} 0.9.0 --practice'
            self.allows(line, f'{self.RUN} --practice {word} 0.9.0-test.1', f'{there} {word} 0.9.0 --practice', f'cd {self.lair} && {line}', f'{line} 2>&1 | tail -20', f'{line}; echo "exit $?"')
        self.allows(f'{self.RUN} --help')

    def test_practice_is_refused_when_something_on_the_line_can_take_it_away(self):
        real = f'{self.OPEN} --practice'
        self.no(f'{self.OPEN} # --practice', f'{self.OPEN} #--practice', f'{self.OPEN}; echo --practice', f'{self.OPEN} "x --practice"', f'{self.OPEN} --practice=no', f'{self.OPEN} --prac',
                f'{self.OPEN} -- --practice', f'{self.OPEN} $P --practice', f'{self.RUN} open $P --practice', f'{self.RUN} open {{0.9.0,x}} --practice', f'{self.RUN} open 0.* --practice', f'P=--practice; {self.OPEN} $P', f'{self.OPEN} ${{P:---practice}}', f'{self.OPEN} $(echo --practice)', f'{self.OPEN}\n--practice',
                f'{real} open', f'{real} > tools/brain/release.py', f'{real}; {self.OPEN}', f'{self.OPEN}; {real}', f'{real} & {self.OPEN}', f'{real} | xargs {self.OPEN}',
                f'python3() {{ command python3 "${{@:1:4}}"; }}; {real}', f"alias python3='x'; {real}", f'true; {real}', f'PATH=/tmp/x {real}', f'export PATH=/tmp/x; {real}', f'env PATH=/tmp/x {real}',
                f'echo {real} | xargs -n 5 env', f'echo {real} | parallel', f'echo x | xargs {real}', './python3 -I tools/brain/release.py open 0.9.0 --practice', 'python3 tools/brain/release.py open 0.9.0 --practice',
                f'{real} | tee tools/brain/release.py', f'timeout 9 {real}', f"python3 -c 'import os; os.system(\"{real}\")'")

    def test_reading_or_naming_it_passes(self):
        self.allows('cat tools/brain/release.py', 'grep -n open tools/brain/release.py', 'git add tools/brain/release.py tools/brain/test_release.py', f'git commit -m "{self.OPEN}"',
                    f'echo "type: ! ck-owner {self.OPEN}"', "python3 -I -m unittest discover -s tools/brain -p 'test_release.py'", 'python3 -m py_compile tools/brain/release.py',
                    'ruff check tools/brain/release.py', 'wc -l tools/brain/*.py', "python3 -c 'print(open(\"tools/brain/release.py\").read())'", 'python3 --version; ls tools/brain/release.py',
                    'python3 -I tools/brain/rulescheck.py; grep x tools/brain/release.py', 'python3 -I release/publishversion.py open', 'python3 -I tools/brain/x.py release.py open',
                    'git log -- tools/brain/release.py', 'bash x.sh; cat tools/brain/release.py', 'find . -name release.py', 'gh release view v0.8.0 -R OffbeatOrphan/Codename-Kaiju',
                    'for f in a b; do python3 -I $f; done; cat tools/brain/x.py')


class HookTest(AppGuardCase):
    def test_the_guard_as_claude_code_runs_it(self):
        for command, code in ((f'{DO} --no-verify', 2), (f'gh issue comment 5 -R {APP} -b {OLD}', 2), (f'gh issue comment 5 -R {APP} -b x', 0), ('git push origin fix-9', 0)):
            call = {'tool_name': 'Bash', 'tool_input': {'command': command}, 'cwd': self.lair}
            done = subprocess.run([sys.executable, '-I', f'{HERE}/guard.py'], input=json.dumps(call), capture_output=True, text=True)
            self.assertEqual(done.returncode, code, (command, done.stderr))


if __name__ == '__main__':
    unittest.main()
