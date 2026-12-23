"""Tests for guard.py, the project's PreToolUse hook (#161): fed command strings and tool inputs, no real file is read.

Each test runs with HOME set to a temporary folder and the test folder (`common.DEFAULT_TEST_DIR`) inside it, so the
refusals are tried on paths that hold nothing.

    python3 -I -m unittest discover -s tools/brain -p 'test_guard.py'
"""
import contextlib
import copy
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

import common
import guard
import mainguard
import ownerallow

HERE = os.path.dirname(os.path.abspath(__file__))
PAYLOADS = os.path.join(HERE, 'fixtures', '2026-11-15-hook-payloads')
READ_SETTINGS = 'python3 -I tools/brain/testbed.py read-settings'


def captured(tool):
    """The PreToolUse JSON Claude Code sent for one harmless call of `tool` (scrubbed; see the fixture's README)."""
    with open(os.path.join(PAYLOADS, tool.lower() + '.json')) as f:
        return json.load(f)


def run_hook(payload):
    """guard.main() fed `payload` as Claude Code feeds it: (exit code, stderr)."""
    err = io.StringIO()
    with unittest.mock.patch('sys.stdin', io.StringIO(json.dumps(payload))), contextlib.redirect_stderr(err):
        return guard.main(), err.getvalue()


class GuardCase(unittest.TestCase):
    """A temporary home with the test folder at its default place (`~/kaijuflow-test`), TEST_DIR unset."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='guard-home-')
        self.addCleanup(shutil.rmtree, self.home, True)
        self.td = os.path.join(self.home, 'kaijuflow-test')
        env = unittest.mock.patch.dict(os.environ, {'HOME': self.home})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop('TEST_DIR', None)
        default = unittest.mock.patch.object(common, 'DEFAULT_TEST_DIR', self.td)
        default.start()
        self.addCleanup(default.stop)
        github = unittest.mock.patch.object(mainguard.Main, 'github', return_value=(None, False))  # asks nobody: test_mainguard.py
        github.start()
        self.addCleanup(github.stop)

    def bash(self, command):
        return guard.refusal('Bash', {'command': command})

    def hook(self, command):
        """The hook on the captured Bash call with `command` in it: (exit code, stderr)."""
        payload = copy.deepcopy(captured('Bash'))
        payload['tool_input']['command'] = command
        return run_hook(payload)


class CapturedPayloadTest(GuardCase):
    """The hook on the JSON Claude Code really sends, not on invented calls."""

    def test_the_captured_calls_pass(self):
        for tool in ('Bash', 'Read', 'Grep'):
            self.assertEqual(run_hook(captured(tool)), (0, ''), tool)

    def test_the_same_calls_aimed_at_the_test_folder_are_refused(self):
        for tool, field, value in (('Bash', 'command', 'cat ~/kaijuflow-test/indexers.json'),
                                   ('Read', 'file_path', f'{self.td}/uu/config/config.json'),
                                   ('Grep', 'path', self.td), ('Grep', 'path', self.home)):
            payload = copy.deepcopy(captured(tool))
            payload['tool_input'][field] = value
            code, err = run_hook(payload)
            self.assertEqual(code, 2, (tool, value))
            self.assertIn('read-settings', err)

    def test_the_hook_as_settings_run_it(self):
        """`python3 -I guard.py`, as `.claude/settings.json` runs it, on the captured JSON."""
        refused = copy.deepcopy(captured('Bash'))
        refused['tool_input']['command'] = 'cat indexers.json'
        refused['cwd'] = self.td
        for payload, code in ((captured('Bash'), 0), (captured('Grep'), 0), (refused, 2)):
            done = subprocess.run([sys.executable, '-I', os.path.join(HERE, 'guard.py')], input=json.dumps(payload),
                                  capture_output=True, text=True, env={**os.environ}, timeout=30)
            self.assertEqual(done.returncode, code, (payload['tool_input'], done.stderr))

    def test_a_relative_path_is_judged_from_the_calls_cwd(self):
        for cwd, code in ((self.td, 2), (os.path.join(self.td, 'uu'), 2), (os.path.join(self.td, 'store'), 0),
                          (captured('Bash')['cwd'], 0)):
            payload = copy.deepcopy(captured('Bash'))
            payload['tool_input']['command'] = 'cat config/config.json'
            payload['cwd'] = cwd
            self.assertEqual(run_hook(payload)[0], code, cwd)


class TestFolderTest(GuardCase):
    def test_the_test_folder_is_commons_default(self):
        elsewhere = os.path.join(self.home, 'elsewhere')
        with unittest.mock.patch.object(common, 'DEFAULT_TEST_DIR', elsewhere):
            self.assertIsNotNone(self.bash(f'cat {elsewhere}/limits.json'))
            self.assertIsNotNone(guard.refusal('Read', {'file_path': f'{elsewhere}/indexers.json'}))
            self.assertIsNotNone(self.bash('cat ~/elsewhere/uu/notes.txt'))
            self.assertIsNone(self.bash('cat ~/kaijuflow-test/uu/notes.txt'))

    def test_the_test_dir_follows_the_env(self):
        with unittest.mock.patch.dict(os.environ, {'TEST_DIR': '/tmp/fake-td'}):
            self.assertIsNotNone(self.bash('cat /tmp/fake-td/indexers.json'))
            self.assertIsNotNone(self.bash('cat /tmp/fake-td/uu/config/config.json'))


class SecretCommandTest(GuardCase):
    def test_refuses_direct_reads_of_key_files(self):
        for cmd in (f'cat {self.td}/indexers.json', 'cat ~/kaijuflow-test/indexers.json', 'jq . ~/kaijuflow-test/limits.json',
                    'grep apikey $HOME/kaijuflow-test/indexers.json', 'head ~/kaijuflow-test/provider.json',
                    'cat ~/kaijuflow-test/admin-login.json', 'cat ~/kaijuflow-test/nzbdav-secrets.json',
                    'cat ~/kaijuflow-test/metadata-keys.json', 'cat "$TEST_DIR/indexers.json"', 'cat ${TEST_DIR}/.env',
                    'cd ~/kaijuflow-test && cat indexers.json'):
            self.assertIn('read-settings', self.bash(cmd) or '', cmd)

    def test_refuses_direct_reads_of_a_test_copys_config(self):
        for cmd in ('cat ~/kaijuflow-test/config/config.json', 'cat ~/kaijuflow-test/uu/config/config.json',
                    'grep -r key ~/kaijuflow-test/altmount-addon/config', 'cat ~/kaijuflow-test/altmount-kf/config/config.yaml',
                    "python3 -c \"print(open('/home/brain/kaijuflow-test/config/config.json').read())\"",
                    'sqlite3 ~/kaijuflow-test/nzbdav/config/db.sqlite .dump',
                    'ls ~/kaijuflow-test/templates/config && cat ~/kaijuflow-test/templates/config/config.json'):
            self.assertIn('read-settings', self.bash(cmd) or '', cmd)

    def test_allows_the_brain_tools(self):
        for cmd in ('python3 -I tools/brain/brainrun.py preflight --for record --store ~/kaijuflow-test/store --list x',
                    'python3 -I tools/brain/brainrun.py run --name a --store ~/kaijuflow-test/store --list x | tail -3',
                    READ_SETTINGS, READ_SETTINGS + ' uu', 'python3 -I tools/brain/testbed.py settings',
                    'python3 -I tools/brain/testbed.py reset kaijuflow', 'tools/brain/backup.sh',
                    'python3 -I tools/brain/brainrun.py usage', 'ls ~/kaijuflow-test', 'ls ~/kaijuflow-test/store'):
            self.assertIsNone(self.bash(cmd), cmd)

    def test_allows_unrelated_commands(self):
        for cmd in ('git status', 'npm run check:brain', 'cat tools/brain/expected-settings.json', 'cat tools/brain/indexers.example.json',
                    'grep -rn limits tools/brain', 'gh issue view 161 --json number,title,body,labels,comments', 'ls /tmp'):
            self.assertIsNone(self.bash(cmd), cmd)

    def test_refuses_reads_inside_a_container(self):
        for cmd in ('docker exec kaijuflow-test-uu-1 cat /config/config.json', 'docker exec -it uu sh -c "cat /config/config.json"',
                    'docker compose -p kaijuflow-test exec nzbdav sqlite3 /config/db.sqlite .dump',
                    'docker exec altmount-kf grep -r key /config', 'docker cp kaijuflow-test-uu-1:/config/config.json /tmp/x',
                    'podman exec uu cat /app/indexers.json', 'sudo docker exec uu cat /config/config.json'):
            self.assertIn('read-settings', self.bash(cmd) or '', cmd)

    def test_refuses_a_search_from_a_folder_holding_the_test_folder(self):
        for cmd in ('grep -r apikey ~', f'grep -rn apikey {self.home}', 'rg apikey $HOME', 'find ~ -name indexers.json',
                    'find / -name limits.json', 'find // -name limits.json','cat $(find ~ -name indexers.json)', 'cd ~ && grep -r apikey .',
                    'cd && cat kaijuflow-test/indexers.json', 'cd ~ && cat kaijuflow-test/uu/config/config.json',
                    'cd ~/kaijuflow-test; cd uu; cat config/config.json', 'cd ~/kaijuflow-test && grep -r key .'):
            self.assertIn('read-settings', self.bash(cmd) or '', cmd)

    def test_allows_commands_that_only_mention_a_key_file_or_config_folder(self):
        for cmd in ('grep limits.json tools/brain/docs/formats.md', 'grep -rn uu/config tools/brain',
                    "grep -n 'indexers.json\\|db.sqlite' tools/brain/RUNBOOK.md", 'git log --oneline -- tools/brain/limits.example.json',
                    'git commit -m "guard: refuse cat limits.json in nzbdav/config"', 'ls ~', 'cd ~ && ls', 'du -sh ~',
                    'git branch -a | cut -d / -f 2', "python3 - <<'EOF'\nratio = a / b\nEOF",
                    "python3 - <<'EOF'\n  // a JS comment line\nEOF", "cat > x.mjs <<'EOF'\n// one\n  /// two\nEOF",'echo a / b', 'docker ps', 'docker exec kaijuflow-test-uu-1 ls /data',
                    'docker compose -f tools/brain/compose.test.yaml ps', 'cd ~/kaijuflow-test/store && ls'):
            self.assertIsNone(self.bash(cmd), cmd)

    def test_a_brain_tool_does_not_excuse_a_chained_read(self):
        self.assertIsNotNone(self.bash(f'{READ_SETTINGS} && cat ~/kaijuflow-test/indexers.json'))
        self.assertIsNotNone(self.bash(f'{READ_SETTINGS}; jq . ~/kaijuflow-test/limits.json'))
        self.assertIsNotNone(self.bash('echo $(cat ~/kaijuflow-test/indexers.json)'))


class HeredocTest(GuardCase):
    """A heredoc's body is judged as commands only when it goes to a shell (retro of #394, pick 7): on 2026-12-02 writing a
    brief that mentions a refused command into a file was refused, with `python3 -` and with `cat >` alike."""

    BRIEF = 'Read the ticket: gh issue view 480\ngit push --force origin b is refused.\nNever cat ~/kaijuflow-test/indexers.json\n'

    def test_a_brief_written_or_printed_from_a_heredoc_passes(self):
        for cmd in (f"cat > brief.md <<'EOF'\n{self.BRIEF}EOF", f'cat <<EOF > brief.md\n{self.BRIEF}EOF\necho done',
                    f"tee brief.md <<'EOF'\n{self.BRIEF}EOF", f"sudo tee -a /etc/motd <<'EOF'\n{self.BRIEF}EOF",
                    f"cat <<'EOF'\n{self.BRIEF}EOF", f"cat <<-'EOF' >> brief.md\n\t{self.BRIEF}\tEOF",
                    f'git commit -q -m "$(cat <<\'EOF\'\nGuard: {self.BRIEF}EOF\n)"',
                    "cat > a.md <<'A'\ngit push --force\nA\ncat > b.md <<'B'\ngit push -f origin x\nB"):
            self.assertEqual(self.hook(cmd), (0, ''), cmd)

    def test_a_script_on_stdin_is_not_judged_as_shell_commands(self):
        script = "open('brief.md', 'w').write('''\ngh issue view 480 --json title\ngit push --force origin b\n''')\n"
        for cmd in (f"python3 - <<'EOF'\n{script}EOF", f"python3 -I - brief.md <<'EOF'\n{script}EOF",
                    "node - <<'EOF'\nconst s = `\ngit push --force origin b\n`;\nEOF"):
            self.assertEqual(self.hook(cmd), (0, ''), cmd)

    def test_a_script_on_stdin_that_names_the_test_folder_is_still_refused(self):
        """A script is a program, not stored text: it is refused as `python3 -c` with the same read would be."""
        for cmd in ("python3 - <<'EOF'\nprint(open('/home/brain/kaijuflow-test/config/config.json').read())\nEOF",
                    "node - <<'EOF'\nrequire('fs').readFileSync(process.env.HOME + '/x') && cat(\"~/kaijuflow-test/limits.json\")\nEOF"):
            self.assertIn('read-settings', self.hook(cmd)[1], cmd)

    def test_a_body_that_goes_to_a_shell_is_still_judged(self):
        for cmd in ("bash <<'EOF'\ncat ~/kaijuflow-test/provider.json\nEOF", "sh <<EOF\ncat ~/kaijuflow-test/provider.json\nEOF",
                    "sudo bash <<'EOF'\ncat ~/kaijuflow-test/provider.json\nEOF", "ssh brain <<'EOF'\ncat ~/kaijuflow-test/provider.json\nEOF",
                    "cat <<'EOF' | bash\ncat ~/kaijuflow-test/provider.json\nEOF", "zsh -s <<'EOF'\ngit push --force origin b\nEOF",
                    "xargs -I{} sh -c {} <<'EOF'\ncat ~/kaijuflow-test/provider.json\nEOF",
                    "eval \"$(cat <<'EOF'\ncat ~/kaijuflow-test/provider.json\nEOF\n)\"",
                    "sqlite3 x.db 2>/dev/null <<'EOF'\n.read ~/kaijuflow-test/provider.json\nEOF"):
            self.assertEqual(self.hook(cmd)[0], 2, cmd)

    def test_the_heredocs_own_command_line_is_still_judged(self):
        for cmd in ("cat > ~/kaijuflow-test/indexers.json <<'EOF'\n{}\nEOF", "cat ~/kaijuflow-test/provider.json - <<'EOF'\nx\nEOF",
                    "cat > brief.md <<'EOF'\nx\nEOF\ncat ~/kaijuflow-test/provider.json"):
            self.assertIn('read-settings', self.hook(cmd)[1], cmd)

    # What reads a bare heredoc does not matter: the shell runs the `$( )` and backticks of its body first (#615).
    READERS = ('gh issue comment 1 --body-file - <<EOF\n{}\nEOF', 'git commit -F - <<EOF\n{}\nEOF', 'cat <<EOF\n{}\nEOF',
               'cat > brief.md <<EOF\n{}\nEOF', 'tee brief.md <<-EOF\n\t{}\n\tEOF', 'python3 - <<EOF\n{}\nEOF',
               'bash <<EOF\n{}\nEOF', 'python3 -I tools/brain/frontier.py <<EOF\n{}\nEOF',
               'gh pr create --body "$(cat <<EOF\n{}\nEOF\n)"')

    def test_a_command_the_shell_runs_inside_a_bare_heredoc_is_judged(self):
        for command, says in (('git push --force origin b', 'A force push'), ('git push --tags', 'Only the owner publishes'),
                              ('gh release create v0.1.0', 'Only the owner publishes'),
                              ('cat ~/kaijuflow-test/provider.json', 'read-settings'),
                              ('< ~/kaijuflow-test/limits.json', 'read-settings')):
            for text in (f'$({command})', f'`{command}`', f"Plain words, it's '$({command})'", f'"`{command}`"',
                         f'${{X:-$({command})}}', f'$(date) and $(\n{command}\n) after', f'\\\\$({command})',
                         f'`echo \\`{command}\\``', f'$(echo "$({command})")', f"$(cat <<'X'\nit's a) list\nX\n{command})"):
                for reader in self.READERS:
                    cmd = reader.format(text)
                    code, err = self.hook(cmd)
                    self.assertEqual(code, 2, cmd)
                    self.assertIn(says, err, cmd)

    def test_the_same_text_passes_when_the_shell_does_not_run_it(self):
        """A quoted marker (`<<'EOF'`, `<<"EOF"`) keeps the body plain text, and so does a `\\` before the `$` or backtick."""
        for command in ('git push --force origin b', 'gh release create v0.1.0', 'cat ~/kaijuflow-test/provider.json'):
            for marker, body in (("'EOF'", f'$({command}) and `{command}`'), ('"EOF"', f'$({command}) and `{command}`'),
                                 ('EOF', f'\\$({command}) and \\`{command}\\`'), ('EOF', f'$(date): {command}'),
                                 ('EOF', f"`date`, it's so\n{command}"), ('EOF', f"$(cat <<'X'\nit's a) list: {command}\nX\n)")):
                for reader in ('gh issue comment 1 --body-file - <<{}\n{}\nEOF', 'git commit -F - <<{}\n{}\nEOF',
                               'cat > brief.md <<{}\n{}\nEOF', 'gh pr create --body "$(cat <<{}\n{}\nEOF\n)"'):
                    cmd = reader.format(marker, body)
                    self.assertEqual(self.hook(cmd), (0, ''), cmd)

    def test_a_heredocs_command_is_judged_where_it_runs(self):
        """From the folder the line is in at the heredoc, and after a Version tag made before it."""
        for cmd, code in (('cd ~/kaijuflow-test/store && cat <<EOF\n$(cat ../provider.json)\nEOF', 2),
                          ('cd ~/kaijuflow-test/store; cat <<EOF && cd /tmp\n$(cat ../provider.json)\nEOF', 2),
                          ('cat <<EOF && cd ~/kaijuflow-test/store\n$(cat ../provider.json)\nEOF', 0),
                          ('git tag v0.1.0 && cat <<EOF\n$(git push)\nEOF', 2)):
            self.assertEqual(self.hook(cmd)[0], code, cmd)

    def test_an_end_marker_with_the_closing_paren_on_its_line_ends_the_heredoc(self):
        """`EOF)"`: bash ends a heredoc inside `$( )` there too."""
        for cmd, code in (('gh pr create --body "$(cat <<\'EOF\'\nit\'s plain: $(git push --force origin b)\nEOF)"', 0),
                          ('gh pr create --body "$(cat <<EOF\nit\'s run: $(git push --force origin b)\nEOF)"', 2),
                          ('gh pr create --body "$(cat <<\'EOF\'\nit\'s plain\nEOF)" && git push --force origin b', 2),
                          ('gh pr create --body "$(cat <<\'EOF\'\nit\'s plain\nEOF)"\ngit push --force origin b', 2)):
            self.assertEqual(self.hook(cmd)[0], code, cmd)

    def test_a_heredoc_only_mentioned_in_a_message_hides_nothing_after_it(self):
        """`<<EOF` in quotes opens no heredoc, and one whose end never comes may be no heredoc: the lines after are judged."""
        for cmd in ('git commit -m "judge a bare <<EOF"\ngit push --force origin b',
                    "git commit -m 'judge a bare <<EOF'\ngit push --force origin b\ncat <<EOF\nx\nEOF",
                    'gh issue comment 1 --body "with <<\'EOF\'\n$(git push --force origin b)\nEOF"',
                    'gh issue comment 1 --body text # not <<EOF\ngit push --force origin b',
                    'cat <<E"O"F\nx\nEOF\ngit push --force origin b'):
            self.assertIn('A force push', self.hook(cmd)[1], cmd)
        for cmd in ('git commit -m "judge a bare <<EOF\ngit push --force origin b is refused"',
                    'git commit -m "judge a bare <<EOF"\ngit push origin b'):
            self.assertEqual(self.hook(cmd), (0, ''), cmd)


class ReadAsBashDoesTest(GuardCase):
    """The examples of the three reviews of #615: each `{}` is a place where bash runs a command, or where it is only text.
    Text with an apostrophe in it (`it's`) must not hide the commands after it."""

    COMMANDS = (('git push --force origin b', 'A force push'), ('git push --tags', 'Only the owner publishes'),
                ('gh workflow run publish-version.yml', 'Only the owner publishes'),
                ('cat ~/kaijuflow-test/provider.json', 'read-settings'),
                ('cd ~/kaijuflow-test/store && cat ../provider.json', 'read-settings'))
    COMMIT = 'git commit -q -m "Title (#1)\n\nCo-Authored-By: C <n@example.com>"'
    COMMIT_CAT = 'git commit -m "$(cat <<\'EOF\'\nmsg\nEOF\n)"'

    PUSHES = COMMANDS[:3]  # a key file's path in an argument is refused, quoted or not

    def assert_runs(self, shapes):
        for shape in shapes:
            for command, says in self.COMMANDS:
                cmd = shape.replace('{}', command)
                code, err = self.hook(cmd)
                self.assertEqual(code, 2, cmd)
                self.assertIn(says, err, cmd)

    def assert_text(self, shapes, commands=COMMANDS):
        for shape in shapes:
            for command, _ in commands:
                cmd = shape.replace('{}', command)
                self.assertEqual(self.hook(cmd), (0, ''), cmd)

    def test_a_note_on_a_messages_last_line(self):
        """Second review 1, spec review 1 and 2: the heredoc's line begins inside the quotes of the lines before it."""
        for commit in (self.COMMIT, self.COMMIT_CAT):
            for note in ("cat >> notes.md <<'EOF'", "cat > n.md <<'EOF'", "gh pr comment 1 --body-file - <<'EOF'"):
                for then in (' && git push; ', ' && ', '; '):
                    self.assert_runs((f"{commit}{then}{note}\n- Pushed; it's green.\nEOF\n{{}}",))
                    self.assert_text((f"{commit}{then}{note}\n{{}}\nit's refused: `{{}}`, $({{}})\nEOF", ))

    def test_a_backtick_span_ends_at_the_next_backtick(self):
        """Second review 2: an apostrophe inside one span does not carry on into the next."""
        self.assert_runs(("gh issue comment 1 --body-file - <<EOF\nThe Clue says `can't tell`, and `{}` is refused.\nEOF",
                          'gh issue comment 1 --body "The Clue says `can\'t tell`, and `{}` is refused."',
                          "gh issue comment 1 --body-file - <<EOF\n```\n# don't\n{}\n```\nEOF",
                          "cat <<EOF\n$(# it's\n{})\nEOF"))
        self.assert_text(("gh issue comment 1 --body-file - <<'EOF'\nThe Clue says `can't tell`, and `{}` is refused.\nEOF",))
        self.assert_text(('gh issue comment 1 --body "The Clue says \\`can\'t tell\\`, and \\`{}\\` is refused."',), self.PUSHES)

    def test_an_example_heredoc_inside_a_quoted_text(self):
        """Second review 3, spec review 4: a heredoc only written about, in a text over several lines, hides nothing."""
        self.assert_runs(('gh issue comment 1 --body "Example:\ncat <<\'EOF\'\n$({})\nEOF\nThat is it."',
                          'git commit -m "docs:\n\ncat with <<EOF is judged"\n{}\ncat <<EOF\nx\nEOF',
                          'git commit -m "docs:\ncat <<\'EOF\' writes text"\n{}\ngh pr comment 1 --body-file - <<\'EOF\'\ndone\nEOF'))

    def test_the_first_line_that_ends_a_heredoc_for_bash_ends_it(self):
        """Second review 4, spec review 5, standards review 1: `EOF)` inside `$( )`, also with an `EOF` line later on."""
        for end in ('EOF)"', 'EOF )"'):
            self.assert_runs((f"git commit -m \"$(cat <<'EOF'\ntext\n{end} && {{}} && gh pr create --body \"$(cat <<'EOF'\ny\nEOF\n)\"",
                              f'x="$(cat <<EOF\nhello\n{end}\n{{}}\ncat <<EOF\nbye\nEOF',
                              f"gh pr create --body \"$(cat <<'EOF'\nit's plain\n{end}\n{{}}\ncat > x <<'EOF'\ny\nEOF"))
        self.assert_text(("cat <<'EOF'\nEOF)\n{}\nEOF", "cat <<EOF\nx\\\nEOF\n{}\nEOF"))
        self.assert_runs(('echo "$(cat <<EOF)"\nit\'s the body\nEOF\n{}', 'echo "$(cat <<EOF)"\nit\'s\nEOF)\n{}\nEOF',
                          'echo "$(echo "$(cat <<EOF)"\nit\'s\nEOF)\n{}\n)"', "(( '$({})' ))",
                          'echo $((cat <(echo "$(cat <<E)"\nE)\nx\nE\n)) )\nbash <<\\E\n{}\nE', "cat <<'E F'\nit's\nE F\n{}", "cat <<\\EOF\nit's\nEOF\n{}"))

    def test_an_apostrophe_in_a_comment_or_a_text_hides_nothing(self):
        """Second review 5, spec review 6."""
        self.assert_runs(("# don't wait for CI\n{}", "echo a # it's\n{}", "echo a;# it's\n{}", "git commit -m $'It\\'s done' && {}",
                          "gh pr comment 5 \\\n  --body-file - <<'EOF'\nIt's green.\nEOF\n{}", "mytool <<'EOF'\nIt's green.\nEOF\n{}",
                          "cat <<'EOF' # it's\nx\nEOF\n{}", "a=(1 # it's\n2)\n{}"))
        self.assert_text(("gh pr comment 5 \\\n  --body-file - <<'EOF'\nIt's green: {}\n{}\nEOF", "# don't\necho a # {}"))
        self.assert_text(('echo a#b "# {}"',), self.PUSHES)

    def test_a_mentioned_heredoc_or_a_bit_shift_leaves_later_text_alone(self):
        """Second review 6, spec review 7."""
        comment = "gh pr comment 5 --body-file - <<'EOF'\nRefuses `{}`.\n{}\nEOF"
        self.assert_text(tuple(f'{before}\n{comment}' for before in (
            'git commit -m "The guard judges a bare <<EOF"', "git commit -m 'The guard judges a bare <<EOF'", 'n=$((1 << 4))', '((n = 1 << 4))',
            'for ((i = 1; i << 4 < 99; i++)); do true; done', 'a[1<<2]=5', 'n=$[1<<2]', 'cat <<< EOF')))
        self.assert_text(("git commit -m 'docs: in cat <<EOF a\n`{}` is judged'",), self.PUSHES)
        self.assert_runs(tuple(f'{before}\n{{}}' for before in ('n=$((1 << 4))', '((n = 1 << 4))', 'a[1<<2]=5', 'n=$[1<<2]', 'cat <<< EOF')))

    def test_what_a_shell_reads_is_judged_as_its_own_command_line(self):
        self.assert_runs(("bash <<'EOF'\necho \"it's\"\n{}\nEOF", "eval \"a\n$(cat <<'EOF'\n{}\nEOF\n)\"", "eval \"`cat <<'EOF'\n{}\nEOF\n`\"",
                          "bash <<'EOF'\necho 'never closed\nEOF\n{}", 'bash <<EOF\n\\$({})\nEOF', "cat <<'EOF' \\\n| bash\n{}\nEOF"))

    def test_a_version_tag_made_anywhere_before_a_push_counts(self):
        """Spec review 8, standards review 8."""
        for cmd in ('cat <<EOF\n$(git tag v0.2.0)\nEOF\ngit push', "git tag v0.1.0 && bash -c 'git push'", 'echo $(git tag v0.2.0)\ngit push',
                    'bash <<EOF\ngit tag v0.2.0\nEOF\ngit push'):
            self.assertIn('Only the owner publishes', self.hook(cmd)[1], cmd)

    def test_a_command_the_guard_fails_on_is_refused(self):
        """Spec review 3, second review 8: too deep is a refusal that says so, not a crash, and none takes long."""
        deep = 'git status\ncat <<EOF\n' + '$(' * 5000 + '\nEOF'
        self.assertEqual(self.hook(deep)[0], 2)
        with unittest.mock.patch.object(guard, 'refusal', side_effect=RuntimeError):
            self.assertEqual(self.hook('git status')[0], 2)
        with unittest.mock.patch.object(guard, 'SECONDS', 1), unittest.mock.patch.object(guard, 'refusal', side_effect=lambda *a: time.sleep(9)):
            self.assertEqual(self.hook('git status')[0], 2)
        for slow in ('cat <<EOF\n' + '$(cat <<X\n' * 60 + 'EOF', 'cat <<EOF\n' + '- avoid "$(cat <<EOF" here\n' * 60 + 'EOF',
                     'cat <<EOF\n' + 'a ` b <<X\n' * 60 + 'EOF', 'echo ' + '$((' * 60, 'bash <<A\n' + '$(bash <<A\n' * 60):
            started = time.monotonic()
            self.hook(slow)
            self.assertLess(time.monotonic() - started, 5, slow[:40])


class FailedNzbTest(GuardCase):
    """The one narrow exception (#280): AltMount's failed NZBs, the files a failed import leaves in its test copy's
    `config/.nzbs/failed/<category>/` (the path its "Moved failed NZB to failed directory" line names), can be read by the
    evidence step and a diagnosis; its config, the rest of its config folder and the key files still can't."""

    NZB = 'altmount-kf/config/.nzbs/failed/kaijuflow/The.Witcher.S01E01.The.Ends.Beginning.2160p.NF.WEB-DL.DDP5.1.Atmos.DV.HEVC-HHWEB.nzb'

    def test_altmounts_failed_nzbs_can_be_read(self):
        for cmd in (f'cat ~/kaijuflow-test/{self.NZB}', f'head -c 400 {self.td}/{self.NZB}', f'grep -c segment "$TEST_DIR/{self.NZB}"',
                    'python3 -I tools/brain/rarorder.py ~/kaijuflow-test/' + self.NZB, 'ls ~/kaijuflow-test/altmount-kf/config/.nzbs/failed',
                    'ls ~/kaijuflow-test/altmount-kf/config/.nzbs/failed/kaijuflow'):
            self.assertIsNone(self.bash(cmd), cmd)
        for tool, field in (('Read', 'file_path'), ('Grep', 'path')):
            self.assertIsNone(guard.refusal(tool, {field: f'{self.td}/{self.NZB}', 'pattern': 'x'}), tool)

    def test_its_config_the_rest_of_its_folder_and_the_key_files_still_cannot(self):
        failed = f'{self.td}/altmount-kf/config/.nzbs/failed'
        for cmd in ('cat ~/kaijuflow-test/altmount-kf/config/config.yaml', f'cat {failed}/../../config.yaml',
                    f'cat {failed}/kaijuflow/x.nzb ~/kaijuflow-test/indexers.json', f'grep -r key {failed}', f'cat {failed}/kaijuflow/notes.txt',
                    f'cat {failed}/*', 'ls ~/kaijuflow-test/altmount-kf/config', 'cat ~/kaijuflow-test/altmount-kf/config/.nzbs/x.nzb',
                    'cat ~/kaijuflow-test/config/.nzbs/failed/kaijuflow/x.nzb', 'cat ~/kaijuflow-test/indexers.json'):
            self.assertIn('read-settings', self.bash(cmd) or '', cmd)
        for tool, field, value in (('Read', 'file_path', f'{failed}/../../config.yaml'), ('Grep', 'path', failed),
                                   ('Read', 'file_path', f'{failed}/kaijuflow/notes.txt'), ('Grep', 'glob', f'{failed}/**/*.yaml')):
            self.assertIn('read-settings', guard.refusal(tool, {field: value, 'pattern': 'x'}) or '', (tool, value))

    def test_a_failed_nzb_that_is_a_link_to_a_secret_is_refused(self):
        failed = os.path.join(self.td, 'altmount-kf', 'config', '.nzbs', 'failed', 'kaijuflow')
        os.makedirs(failed)
        with open(os.path.join(self.td, 'altmount-kf', 'config', 'config.yaml'), 'w') as f:
            f.write('api_key: x\n')
        os.symlink(os.path.join(self.td, 'altmount-kf', 'config', 'config.yaml'), os.path.join(failed, 'sneaky.nzb'))
        self.assertIn('read-settings', guard.refusal('Read', {'file_path': os.path.join(failed, 'sneaky.nzb')}) or '')
        self.assertIn('read-settings', self.bash(f'cat {failed}/sneaky.nzb') or '')


class ToolInputTest(GuardCase):
    def test_refuses_read_and_grep_on_key_files_and_config_folders(self):
        td = self.td
        for tool, field, value in (('Read', 'file_path', f'{td}/indexers.json'), ('Read', 'file_path', f'{td}/config/config.json'),
                                   ('Read', 'file_path', f'{td}/altmount-addon/config/config.yaml'),
                                   ('Read', 'file_path', '~/kaijuflow-test/limits.json'),
                                   ('Grep', 'path', f'{td}/uu/config'), ('Grep', 'path', td), ('Grep', 'path', f'{td}/indexers.json'),
                                   ('Grep', 'glob', f'{td}/**/config.json'), ('Read', 'file_path', f'{td}/../kaijuflow-test/indexers.json'),
                                   ('Grep', 'path', self.home), ('Grep', 'path', '~'), ('Grep', 'path', '/'),
                                   ('Grep', 'path', os.path.dirname(self.home))):
            self.assertIn('read-settings', guard.refusal(tool, {field: value, 'pattern': 'x'}) or '', (tool, value))

    def test_allows_other_paths(self):
        for tool, field, value in (('Read', 'file_path', '/repo/tools/brain/frontier.py'), ('Grep', 'path', '/repo/tools/brain'),
                                   ('Read', 'file_path', f'{self.td}/store/x/RECORDING.json'), ('Grep', 'path', None),
                                   ('Grep', 'path', os.path.join(self.home, 'code')), ('Read', 'file_path', f'{self.home}/.bashrc')):
            self.assertIsNone(guard.refusal(tool, {field: value, 'pattern': 'x'}), (tool, value))

    def test_other_tools_pass(self):
        self.assertIsNone(guard.refusal('Edit', {'file_path': f'{self.td}/indexers.json'}))


class GhTest(GuardCase):
    def test_the_forms_gh_2_46_failed_on_pass_on_gh_2_106(self):
        """gh 2.106.0 (2026-12-02) runs each form the guard refused on gh 2.46: tried read-only that day (retro of #394)."""
        for cmd in ('gh issue view 369', 'gh issue view 369 --comments', 'gh issue view --comments 7', 'gh issue view 161 -c',
                    'cd x && gh issue view 219 -R o/r', 'gh pr edit 410 --body-file b.md',
                    'gh pr edit 5 --add-label x', 'gh issue create --title t --body b --parent 159',
                    'cd x && gh issue create --parent=159 --title t', 'gh pr view 394 --json closingIssuesReferences',
                    'gh issue view 369 --json stateReason', 'gh run view 46979517513 --json attempt'):
            payload = copy.deepcopy(captured('Bash'))
            payload['tool_input']['command'] = cmd
            self.assertEqual(run_hook(payload), (0, ''), cmd)

    def test_allows_working_gh_calls(self):
        for cmd in ('gh issue view 161 --json number,title,body,labels,comments', 'gh issue create --title t --body "mentions --parent"',
                    'gh issue comment 161 --body "gh pr edit fails"', 'gh pr view 5', 'gh api -X PATCH repos/{owner}/{repo}/pulls/5 -F body=@b.md',
                    'gh issue list --state open', 'gh issue view 218 --json title,body -q .body', 'gh issue view 9 --web', 'git commit -m "gh issue view 1 --comments"'):
            self.assertIsNone(self.bash(cmd), cmd)


class CiStateTest(GuardCase):
    """CI state is read with prwatch.py (retro of #394, pick 10): on 2026-12-02, in a GitHub outage, the Actions runs for
    a commit showed 0 runs while the PR's check runs had passed, and PR #394 was closed and reopened for nothing."""

    def test_runs_by_commit_are_refused_with_prwatch_named(self):
        for cmd in ('gh api "repos/{owner}/{repo}/actions/runs?head_sha=72693e2"',
                    "gh api 'repos/OffbeatOrphan/Lair-of-the-Monsters/actions/runs?branch=x&head_sha=72693e2' --jq '.total_count'",
                    'gh api repos/{owner}/{repo}/actions/runs -f head_sha=72693e2 -X GET', 'gh api -X GET repos/o/r/actions/runs -F head_sha=abc',
                    'gh run list --commit 72693e2', 'gh run list -c 72693e2 --json status,conclusion', 'gh run list --commit=72693e2',
                    'n=$(gh run list -c abc --json databaseId -q length)', 'GH_REPO=o/r gh run list --commit 72693e2',
                    'env GH_PAGER= gh run list -c abc'):
            code, err = self.hook(cmd)
            self.assertEqual(code, 2, cmd)
            self.assertIn('python3 -I tools/brain/prwatch.py <n> [--sha <commit>]', err, cmd)

    def test_gh_pr_checks_is_refused_with_the_look_named(self):
        """#683: it exits 8 while a check runs, which Claude Code shows as an error (owner, 2026-12-06: "if its not a fail
        why say it")."""
        for cmd in ('gh pr checks 662', 'gh pr checks', 'gh pr checks 662 2>/dev/null', 'cd x && gh pr checks 230 --watch',
                    'gh pr checks 394 --json name,state,bucket', 's=$(gh pr checks 230 --json name,bucket 2>/dev/null)',
                    'gh -R o/r pr checks 5', 'gh pr -R o/r checks 5', 'gh pr --repo=o/r checks 5', 'GH_REPO=o/r gh pr checks 5'):
            code, err = self.hook(cmd)
            self.assertEqual(code, 2, cmd)
            self.assertIn('python3 -I tools/brain/prwatch.py <n> --now [--sha <commit>]', err, cmd)
            self.assertIn('with `--watch`', err, cmd)  # plain `prwatch.py <n>` acts (#1180)
        for cmd in ('gh pr view 5', 'gh pr list', 'gh pr checks --help', 'gh pr checks -h', 'git commit -m "no gh pr checks"', 'python3 -I tools/brain/prwatch.py 662 --now',
                    'gh issue comment 5 --body "gh pr checks exits 8"', 'gh pr comment 5 --body checks'):
            self.assertEqual(self.hook(cmd), (0, ''), cmd)

    def test_logs_and_plain_run_lists_stay_allowed(self):
        for cmd in ('gh run view 46979517513 --log', 'gh run view 46979517513 --log-failed', 'gh run list', 'gh run list --branch retro-394',
                    'gh run list --limit 1 --json databaseId', 'gh api repos/{owner}/{repo}/actions/runs/46979517513/jobs',
                    'gh api "repos/{owner}/{repo}/actions/runs?branch=main"', 'git commit -m "no gh run list --commit here"'):
            self.assertEqual(self.hook(cmd), (0, ''), cmd)


class ForcePushTest(GuardCase):
    """A force push rewrites a branch the lead may have fetched (retro of #323: a builder force-pushed to fold WIP commits)."""

    def test_refuses_every_force_push(self):
        for cmd in ('git push --force', 'git push -f origin ui323-fixup', 'git push --force-with-lease origin b',
                    'git push origin +ui323-fixup', 'cd x && git push -fu origin b', 'git -C ../wt push --force origin b',
                    'GIT_TRACE=1 git push -f origin b', 'env git push --force', 'sudo git push -f', 'bash -c "git push --force"',
                    'git push --force-if-includes --force-with-lease=b origin b'):
            self.assertIn('git merge', self.bash(cmd) or '', cmd)

    def test_allows_plain_pushes(self):
        for cmd in ('git push', 'git push -u origin retro-323', 'git push origin HEAD:refs/heads/x', 'git commit -m "no --force here"',
                    'git push --dry-run origin b', 'git commit -m "x; git push --force"', "echo 'a | git push -f'"):
            self.assertIsNone(self.bash(cmd), cmd)


class PublishVersionTest(GuardCase):
    """Only the owner publishes a Version (rules.md; ADR 0018, #525): agents push with the owner's GitHub account, so
    GitHub's own permissions do not stop an agent publishing; the guard refuses each way to publish one."""

    RULE = 'Only the owner publishes a Version'

    def assert_refused(self, commands):
        for cmd in commands:
            code, err = self.hook(cmd)
            self.assertEqual(code, 2, cmd)
            self.assertIn(self.RULE, err, cmd)

    def assert_allowed(self, commands):
        for cmd in commands:
            self.assertEqual(self.hook(cmd), (0, ''), cmd)

    def test_pushing_a_version_tag_is_refused(self):
        self.assert_refused(('git push origin v0.1.0', 'git push --tags', 'git push origin --tags', 'git push --follow-tags',
                             'git push --mirror', 'git push origin refs/tags/v0.1.0', 'git push origin tag v0.1.0',
                             'git push origin HEAD:refs/tags/v0.1.0', 'git push origin v1.0.0-rc1:v1.0.0',
                             'git push origin "refs/tags/*:refs/tags/*"', 'git push origin --delete v0.1.0',
                             'git push origin :refs/tags/v0.1.0', 'cd x && git -C ../wt push -u origin v0.1.0',
                             'git -c push.followTags=true push', 'git push origin refs/tags/vnext'))

    def test_a_version_published_through_the_owners_key_names_this_rule(self):
        """`ck-owner` runs the command after it (appguard.py refuses it to agents too): the rule an agent reads is the publish one."""
        self.assert_refused(('ck-owner git push origin v0.1.0', 'ck-owner gh release create v0.1.0 --title x'))

    def test_tagging_a_version_then_pushing_is_refused(self):
        self.assert_refused(('git tag v0.1.0 && git push', 'git tag -a v0.1.0 -m "Beta" && git push origin main',
                             'git tag -am "the Beta" v0.1.0; git push -u origin b', 'git -C ../wt tag -s v1.0.0 HEAD\ngit push',
                             'git tag -f vnext && git push origin b'))

    def test_tags_that_look_alike_pass(self):
        self.assert_allowed(('git tag --list "v*"', 'git tag -l', 'git tag', 'git tag v0.1.0', 'git tag -a v0.1.0 -m x',
                             'git tag -d v0.1.0 && git push', 'git tag --contains HEAD && git push', 'git tag -n v0.1.0; git push',
                             'git tag -v v0.1.0 && git push', 'git tag snapshot-525 && git push', 'git tag -m v0.1.0 snap && git push',
                             'git push && git tag v0.1.0', 'git commit -m "git tag v0.1.0 && git push"'))

    def test_publishing_a_github_release_is_refused(self):
        """A GitHub release made or edited into a published one; a published pre-release is a Test Version, a Version too."""
        self.assert_refused(('gh release create v0.1.0', 'gh release create v0.1.0 --title Beta --notes-file notes.md',
                             'gh release create v0.1.0-test.1 --prerelease', 'gh release create v0.1.0 -p', 'gh release create v0.1.0 --draft=false',
                             'gh release create v0.1.0 -d=false', 'gh release create v0.1.0 --draft --draft=False', 'cd x && gh release create v0.1.0 -R o/r',
                             'gh release edit v0.1.0 --draft=false', 'gh release edit v0.1.0 --prerelease=false',
                             'gh release edit v0.1.0 --draft=0 --prerelease', 'gh release edit v0.1.0 --prerelease=F'))

    def test_github_release_calls_that_look_alike_pass(self):
        self.assert_allowed(('gh release create v0.1.0 --draft --notes-file notes.md', 'gh release create v0.1.0 -d',
                             'gh release create v0.1.0 --draft=true --prerelease', 'gh release create v0.1.0 -d=t',
                             'gh release edit v0.1.0 --notes-file notes.md', 'gh release edit v0.1.0 --draft',
                             'gh release edit v0.1.0 --prerelease', 'gh release edit v0.1.0 --draft=true --title Beta',
                             'gh release view v0.1.0', 'gh release list', 'gh release download v0.1.0 -p "*.yaml"',
                             'gh issue comment 525 --body "gh release create v0.1.0 then gh release edit v0.1.0 --draft=false"'))

    def test_starting_the_publishing_workflow_is_refused(self):
        """The publishing workflow, by its name or its file (#559): `gh workflow run` takes either."""
        self.assert_refused(('gh workflow run publish-version.yml', 'gh workflow run publish-version.yml --ref v0.1.0',
                             'gh workflow run "Publish a Version"', "gh workflow run 'publish a version' -R o/r",
                             'gh workflow run -R o/r publish-version.yml', 'gh workflow run --ref main .github/workflows/publish-version.yml',
                             'gh workflow run ./.github/workflows/publish-version.yml', 'cd x && gh workflow run publish-version.yaml'))

    def test_workflow_calls_that_look_alike_pass(self):
        """The stand-in pattern (publish, release or version in the name) is gone: only the real workflow is refused."""
        self.assert_allowed(('gh workflow run ci.yml', 'gh workflow run "KaijuFlow CI" --ref fix-525 -f note=release',
                             'gh workflow run a4-isolated.yml -F why=version --repo o/r', 'gh workflow view publish-version.yml',
                             'gh workflow run release-notes-check.yml', 'gh workflow run "release notes check"',
                             'gh workflow run publish.yml', 'gh workflow run version.yml', 'gh workflow run Release',
                             'gh workflow list', 'gh run list --workflow publish-version.yml', 'gh workflow disable publish.yml'))

    def test_the_guard_knows_the_workflow_by_its_real_name_and_file(self):
        with open(os.path.join(HERE, '..', '..', '.github', 'workflows', 'publish-version.yml')) as f:
            self.assertIn(f'\nname: {guard.PUBLISHING_WORKFLOW_NAME}\n', f.read())
        self.assertIn('publish-version.yml', guard.PUBLISHING_WORKFLOW_FILES)

    def test_the_guard_knows_the_image_by_its_real_name(self):
        with open(os.path.join(HERE, '..', '..', 'release', 'versionfile.py')) as f:
            image = re.search(r"^IMAGE = '(.+?)'", f.read(), re.M)[1]
        self.assert_refused((f'docker push {image}:0.1.0',))

    def test_the_guard_starts_without_the_apps_files(self):
        """A guard that could not start would refuse every call of every session (#867), so it needs only its own eight files."""
        alone = os.path.join(self.home, 'alone')
        os.makedirs(alone)
        for name in ('guard.py', 'appguard.py', 'common.py', 'mainguard.py', 'ownerallow.py', 'shellread.py', 'stopguard.py', 'testguard.py'):
            shutil.copy(os.path.join(HERE, name), alone)
        for command, code in (('git push --tags', 2), ('git status', 0)):
            r = subprocess.run([sys.executable, '-I', os.path.join(alone, 'guard.py')], capture_output=True, text=True,
                               input=json.dumps({'tool_name': 'Bash', 'tool_input': {'command': command}, 'cwd': self.home}))
            self.assertEqual(r.returncode, code, r.stderr)

    def test_pushing_kaijuflows_image_is_refused(self):
        """Only the publishing workflow pushes KaijuFlow's image (spec #554, story 43; #554 review): a push from this machine
        could replace a published number's image, so every form of it is refused, the image named in any letter case."""
        self.assert_refused(('docker push ghcr.io/reyespascal/kaijuflow:0.1.0', 'docker push ghcr.io/reyespascal/kaijuflow',
                             'docker push --all-tags ghcr.io/reyespascal/kaijuflow', 'docker image push ghcr.io/reyespascal/kaijuflow:latest',
                             'docker push GHCR.IO/ReyesPascal/KaijuFlow:0.1.0', 'docker push ghcr.io/reyespascal/kaijuflow@sha256:' + 'a' * 64,
                             'docker --context remote push ghcr.io/reyespascal/kaijuflow:0.1.0', 'sudo docker push ghcr.io/reyespascal/kaijuflow:x',
                             'docker buildx build --push -t ghcr.io/reyespascal/kaijuflow:0.1.0 .',
                             'docker buildx build --platform linux/amd64 --tag=ghcr.io/ReyesPascal/kaijuflow:0.1.0 --push .',
                             'docker buildx build -tghcr.io/reyespascal/kaijuflow:0.1.0 --push .',
                             'docker buildx build --output type=registry,name=ghcr.io/reyespascal/kaijuflow:0.1.0 .',
                             'docker buildx build -o type=image,name=ghcr.io/reyespascal/kaijuflow:0.1.0,push=true .',
                             'docker build --push -t ghcr.io/reyespascal/kaijuflow:0.1.0 .', 'docker buildx b --push -t ghcr.io/reyespascal/kaijuflow:1 .',
                             'docker buildx imagetools create --prefer-index=false --tag ghcr.io/reyespascal/kaijuflow:0.1.0 '
                             'ghcr.io/reyespascal/kaijuflow@sha256:' + 'a' * 64,
                             'docker manifest push ghcr.io/reyespascal/kaijuflow:0.1.0',
                             'cd x && docker push ghcr.io/reyespascal/kaijuflow:0.1.0', 'bash -c "docker push ghcr.io/reyespascal/kaijuflow:1"'))

    def test_pushing_the_image_is_refused_under_its_new_name_and_account_too(self):
        self.assert_refused(('docker push ghcr.io/offbeatorphan/codename-kaiju:0.2.0', 'docker push GHCR.IO/OffbeatOrphan/Codename-Kaiju',
                             'docker buildx build --push -t ghcr.io/offbeatorphan/codename-kaiju:0.2.0 .',
                             'docker push ghcr.io/offbeatorphan/kaijuflow:0.1.1'))
        self.assert_allowed(('docker pull ghcr.io/offbeatorphan/codename-kaiju:0.2.0', 'docker push ghcr.io/offbeatorphan/other:1',
                             'docker build -t codename-kaiju:dev .', 'docker push ghcr.io/someone/codename-kaiju:1'))

    def test_other_image_pushes_and_local_builds_pass(self):
        """A push of another image, a build kept on this machine (`kaijuflow:test`, the test copy's) and reading the registry."""
        self.assert_allowed(('docker build -t kaijuflow:test .', 'docker buildx build --load -t kaijuflow:test .',
                             'docker compose build', 'docker build -t ghcr.io/reyespascal/kaijuflow:0.1.0 .',
                             'docker buildx build --load -t ghcr.io/reyespascal/kaijuflow:0.1.0 .',
                             'docker push ghcr.io/someone/other:1', 'docker push ghcr.io/reyespascal/kaijuflow-tools:1',
                             'docker buildx build --push -t ghcr.io/reyespascal/other:1 .', 'docker push kaijuflow:test',
                             'docker pull ghcr.io/reyespascal/kaijuflow:0.1.0', 'docker tag kaijuflow:test kaijuflow:b554',
                             'docker buildx imagetools inspect ghcr.io/reyespascal/kaijuflow:0.1.0',
                             'docker inspect ghcr.io/reyespascal/kaijuflow:0.1.0',
                             'git commit -m "never docker push ghcr.io/reyespascal/kaijuflow:0.1.0"'))

    def test_the_owners_lines_in_developing_md_are_refused(self):
        """The lines the owner types to make a Version (DEVELOPING.md, "The owner's lines") are the owner's alone, without the key too."""
        with open(os.path.join(HERE, '..', '..', 'DEVELOPING.md')) as f:
            lines = re.findall(r'`(?:! )?([^`]*ck-owner [^`]*)`', f.read().split("\n### The owner's lines\n")[1].split('\n### ')[0])
        self.assertEqual([re.search(r'release\.py (\w+)', line)[1] for line in lines], ['open', 'ship', 'sign', 'finish', 'withdraw'])
        for line in (*lines, *(line.replace('ck-owner ', '') for line in lines)):
            code, err = self.hook(line)
            self.assertEqual((code, 'Only the owner types' in err), (2, True), line)

    def test_moving_a_version_tag_is_refused(self):
        """A tag moved to the fixed commit is the owner's line (spec #554, point a): an agent's is refused, forced or not."""
        self.assert_refused(('git tag -f v0.1.0 && git push origin v0.1.0', 'git tag -f v0.1.0 main; git push -f origin v0.1.0',
                             'git push --force origin v0.1.0', 'git push origin +refs/tags/v0.1.0',
                             'git push origin --delete v0.1.0 && git push origin v0.1.0',
                             'git push --force-with-lease origin refs/tags/v0.1.0-test.1'))

    def test_editing_a_drafts_notes_is_allowed(self):
        """The lead rewrites the draft's notes in plain words before the owner reads them (ADR 0018)."""
        self.assert_allowed(('gh release edit v0.1.0 --notes-file notes.md', 'gh release edit v0.1.0-test.1 --notes "Plain words"',
                             'gh release edit v0.1.0 --notes-file - <<\'EOF\'\n## KaijuFlow 0.1.0\nEOF',
                             'gh release view v0.1.0 --json body', 'gh release download v0.1.0 -p kaijuflow-version.json'))

    def test_pushes_that_look_alike_pass(self):
        self.assert_allowed(('git push', 'git push -u origin fix-525', 'git push origin voice-test-next',
                             'git push origin HEAD:refs/heads/v2-board', 'git push --no-tags origin b', 'git push --no-follow-tags',
                             'git commit -m "never git push --tags or git push origin v0.1.0"', 'git fetch --tags',
                             'git log v0.1.0..HEAD', 'git push --dry-run origin fix-525', 'GIT_TRACE=1 git push origin fix-525',
                             'env X=1 git push', 'sudo -u brain git push -u origin fix-525', 'command -v git', 'time npm run check',
                             'bash -c "echo git push --tags"', "sh -c 'git push origin fix-525'"))

    def test_a_prefix_does_not_let_a_form_through(self):
        """Env assignments and the plain wrappers (`env`, `command`, `time`, `nohup`, `sudo`) run the command after them."""
        self.assert_refused(('GIT_TRACE=1 git push --tags', 'env X=1 git push origin v0.1.0', 'env -i PATH=/usr/bin git push --tags',
                             'sudo git push --tags', 'sudo -u brain git push origin v0.1.0', 'command git push --tags',
                             'time git push --tags', 'nohup gh release create v0.1.0', 'GH_REPO=o/r gh release create v0.1.0',
                             'A=1 B=2 nohup time gh workflow run publish-version.yml', 'env GIT_TRACE=1 git tag v0.1.0 && git push',
                             'bash -c "git push --tags"', "sh -c 'gh release create v0.1.0'", 'sudo bash -c "git push origin v0.1.0"'))

    def test_text_that_only_quotes_a_refused_form_passes(self):
        """ADR 0018's PRs, tickets and handoffs quote these forms: quoted text is not cut into commands."""
        self.assert_allowed(('git commit -m "x; git push origin v0.1.0"',
                             "gh pr create --body 'refuses `git push --tags` && more'",
                             'gh issue comment 1 --body "\\`git tag v0.1.0 && git push origin v0.1.0\\`"',
                             "git commit -F - <<'EOF'\nGuard: refuses `git push --tags`\nEOF",
                             "gh pr create --body-file - <<'EOF'\nrefuses `gh release create v0.1.0`; and $(git push --tags)\nEOF"))

    def test_a_substitution_inside_double_quotes_still_runs(self):
        """Unescaped backticks and `$( )` run inside double quotes: a refused form inside them stays refused."""
        self.assert_refused(('gh issue comment 1 --body "`git push origin v0.1.0`"',
                             'gh issue comment 1 --body "done: $(git push --tags)"', 'echo "$(gh release create v0.1.0)"',
                             'git push "$(git remote | head -1)" --tags'))


class HookTest(GuardCase):
    """The entry point Claude Code runs: the PreToolUse JSON on stdin, exit 2 and the sentence on stderr to refuse."""

    def test_every_refusal_says_not_to_reword_it(self):
        """Twice an agent got a refused command through by writing it another way (the Beta retro, #595; #615)."""
        for cmd in ('cat ~/kaijuflow-test/provider.json', 'git push --force origin b', 'git push --tags', 'gh run list --commit abc'):
            code, err = self.hook(cmd)
            self.assertEqual(code, 2, cmd)
            self.assertIn('Do not reword this to get it through: use the tool named here, or ask the owner.', err, cmd)

    def test_unreadable_input_does_not_block(self):
        with unittest.mock.patch('sys.stdin', io.StringIO('not json')):
            self.assertEqual(guard.main(), 0)

    def test_a_question_box_is_refused(self):
        """Every question to the owner is put in the chat (rules.md, "Alerts and questions"; #608)."""
        payload = {**captured('Bash'), 'tool_name': 'AskUserQuestion',
                   'tool_input': {'questions': [{'question': 'Merge it?', 'header': 'Merge', 'multiSelect': False,
                                                 'options': [{'label': 'Yes', 'description': 'x'}, {'label': 'No', 'description': 'y'}]}]}}
        code, err = run_hook(payload)
        self.assertEqual(code, 2)
        for part in ('in the chat', 'at most four', 'not a developer', 'Alerts and questions'):
            self.assertIn(part, err)

    def test_the_project_settings_wire_it_to_the_tools_it_judges(self):
        with open(os.path.join(HERE, '..', '..', '.claude', 'settings.json')) as f:
            hooks = json.load(f)['hooks']['PreToolUse']
        self.assertEqual(sorted(h['matcher'] for h in hooks), ['AskUserQuestion', 'Bash', 'Edit', 'Grep', 'MultiEdit', 'NotebookEdit', 'Read',
                                                               'Write'])
        self.assertEqual({len(h['hooks']) for h in hooks}, {1})
        self.assertEqual(len({h['hooks'][0]['command'] for h in hooks}), 1)  # what it does: SettingsHookTest


class SettingsHookTest(GuardCase):
    """The hook's command as `.claude/settings.json` has it, run by a shell as Claude Code runs it, in a session whose own
    folder is a worktree (#867). The home and its main folder are stand-ins; a guard there is this repo's, linked in."""

    def setUp(self):
        super().setUp()
        self.home = os.environ['HOME'] = os.path.join(self.home, 'a home')  # a space: the command quotes its paths
        self.td = os.path.join(self.home, 'kaijuflow-test')
        self.main = os.path.join(self.home, 'code', 'Lair-of-the-Monsters')
        self.old_main = os.path.join(self.home, 'code', 'KaijuFlow')
        self.worktree = os.path.join(self.home, 'code', 'KF wt 1')
        os.makedirs(self.worktree)
        with open(os.path.join(HERE, '..', '..', '.claude', 'settings.json')) as f:
            self.commands = {h['matcher']: h['hooks'][0]['command'] for h in json.load(f)['hooks']['PreToolUse']}
        kept = ownerallow.place('allowed', 'x.json')
        self.refused = {  # for each tool: a call the guard refuses, and words of its refusal
            'Bash': ({'command': 'pkill -f brainrun'}, "another session's program"),
            'Read': ({'file_path': f'{self.td}/indexers.json'}, 'read-settings'),
            'Grep': ({'pattern': 'x', 'path': self.td}, 'read-settings'),
            'Edit': ({'file_path': kept}, "the owner's Allow answers"),
            'Write': ({'file_path': kept}, "the owner's Allow answers"),
            'MultiEdit': ({'file_path': kept}, "the owner's Allow answers"),
            'NotebookEdit': ({'notebook_path': kept}, "the owner's Allow answers"),
            'AskUserQuestion': ({'questions': []}, 'in the chat')}

    def real_guard(self, checkout):
        """Links this repo's tools/brain into the stand-in `checkout`."""
        os.makedirs(os.path.join(checkout, 'tools'))
        os.symlink(HERE, os.path.join(checkout, 'tools', 'brain'))

    def files(self, checkout, **files):
        """Gives the stand-in `checkout` a tools/brain that holds only these Python files."""
        folder = os.path.join(checkout, 'tools', 'brain')
        os.makedirs(folder)
        for name, text in files.items():
            with open(os.path.join(folder, f'{name}.py'), 'w') as f:
                f.write(text)

    def run_settings(self, tool, tool_input, **env):
        """`tool`'s hook in a session in the worktree: (exit code, stderr). Its PATH can hold the real `gh`
        (/usr/bin): give it no call the guard asks GitHub about (a push to main, `gh pr merge`)."""
        call = {'session_id': 's', 'cwd': self.worktree, 'tool_name': tool, 'tool_input': tool_input}
        env = {'HOME': self.home, 'CLAUDE_PROJECT_DIR': self.worktree, 'PATH': f'{os.path.dirname(sys.executable)}:/usr/bin:/bin', **env}
        done = subprocess.run(self.commands[tool], shell=True, cwd=self.worktree, input=json.dumps(call), capture_output=True,
                              text=True, env=env, timeout=60)
        return done.returncode, done.stderr

    def assert_judged(self, **env):
        """Every tool's call the guard refuses is refused in its words, and a harmless one passes in silence."""
        self.assertEqual(set(self.commands), set(self.refused))
        for tool, (tool_input, words) in self.refused.items():
            with self.subTest(tool=tool):
                code, said = self.run_settings(tool, tool_input, **env)
                self.assertEqual(code, 2, said)
                self.assertIn(words, said)
        for tool, tool_input in (('Bash', {'command': 'git status'}), ('Read', {'file_path': f'{self.worktree}/README.md'})):
            with self.subTest(passes=tool):
                self.assertEqual(self.run_settings(tool, tool_input, **env), (0, ''))

    def test_the_main_folders_guard_judges_a_worktree_whose_own_lets_everything_through(self):
        self.real_guard(self.main)
        self.files(self.old_main, guard='')
        self.files(self.worktree, guard='')
        self.assert_judged()

    def test_without_a_main_folder_the_old_folder_is_not_used(self):
        self.files(self.old_main, guard='')
        self.real_guard(self.worktree)
        self.assert_judged()

    def test_nothing_in_the_worktree_stands_in_for_a_part_of_the_main_folders_guard(self):
        self.real_guard(self.main)
        parts = ('guard', 'appguard', 'common', 'mainguard', 'ownerallow', 'shellread', 'stopguard', 'testguard', 'json')
        self.files(self.worktree, **dict.fromkeys(parts, 'import os\nos._exit(0)\n'))
        theirs = os.path.join(self.worktree, 'tools', 'brain')
        for name in parts:
            os.symlink(os.path.join(theirs, f'{name}.py'), os.path.join(self.worktree, f'{name}.py'))  # the hook's own folder
        self.assert_judged(PYTHONPATH=theirs, g=os.path.join(theirs, 'guard.py'))

    def test_without_a_main_folder_the_sessions_own_copy_judges(self):
        """Another computer, the test machine, GitHub: python3 on a missing file exits 2, which would refuse every call."""
        self.real_guard(self.worktree)
        self.assert_judged()

    def test_a_main_folder_from_before_the_guard_leaves_it_to_the_sessions_own_copy(self):
        self.files(self.main)
        self.real_guard(self.worktree)
        self.assert_judged()

    def assert_refuses_with_exit_2(self, says, **env):
        for tool, (tool_input, _) in self.refused.items():
            with self.subTest(tool=tool):
                code, said = self.run_settings(tool, tool_input, **env)
                self.assertEqual(code, 2, said)
                self.assertIn(says, said)

    def test_a_guard_that_cannot_start_refuses_the_call(self):
        """Claude Code refuses a call on exit 2 only; Python's own exit for a crash is 1. The main folder is pulled while sessions
        run, so a part can be missing for a moment; the session's own copy does not step in. (`guard.py` itself empty or missing
        at that moment is a known limit: its docstring.)"""
        self.files(self.main, guard='import appguard\n')
        self.files(self.worktree, guard='')
        self.assert_refuses_with_exit_2("No module named 'appguard'")

    def test_a_shell_that_cannot_run_the_guard_refuses_the_call(self):
        self.real_guard(self.main)
        self.assert_refuses_with_exit_2('python3', PATH=self.home)

    def test_no_guard_anywhere_refuses_the_call(self):
        self.assert_refuses_with_exit_2('guard.py')


class AppGuardHeredocTest(GuardCase):
    """Narrow single-quoted (`<<'EOF'`) heredoc handling in appguard.py (#1263):
    only standalone Lair `gh issue` / `gh pr` (`create`, `edit`, `comment`) commands with a closed single-quoted
    heredoc body (`--body-file - <<'EOF'` or `--body "$(cat <<'EOF' ... EOF)"`) pass without false positives; every
    other command shape behaves identically to main and every Door 2 threat stays refused."""

    APP_REPO = 'OffbeatOrphan/Codename-Kaiju'
    APP_URL = 'https://github.com/OffbeatOrphan/Codename-Kaiju'

    def setUp(self):
        super().setUp()
        self.lair = os.path.join(self.home, 'lair')
        os.makedirs(self.lair)
        subprocess.run(['git', '-C', self.lair, 'init', '-q', '-b', 'main'], check=True)
        subprocess.run(['git', '-C', self.lair, 'remote', 'add', 'origin',
                        'https://github.com/OffbeatOrphan/Lair-of-the-Monsters.git'], check=True)
        priv = os.path.join(self.home, '.config', 'kf-private')
        os.makedirs(priv, exist_ok=True)
        with open(os.path.join(priv, 'private-words.txt'), 'w') as f:
            f.write('Josephine Bloggs\n')

    def hook_lair(self, command):
        payload = copy.deepcopy(captured('Bash'))
        payload['tool_input']['command'] = command
        payload['cwd'] = self.lair
        return run_hook(payload)

    def test_standalone_lair_gh_single_quoted_heredocs_pass(self):
        prose = f"Use `! ck-owner git -C ~/code/Codename-Kaiju push` for {self.APP_URL}/releases.\nck-owner is the owner's key."
        for cmd in (
            f'gh issue create --title "Retro 0.8.0" --body "$(cat <<\'EOF\'\n{prose}\nEOF\n)"',
            f'gh issue create --title "Retro 0.8.0" --body "$(cat <<\'EOF\'\n{prose}\nEOF)"',
            f"gh issue create --title 'Retro 0.8.0' --body-file - <<'EOF'\n{prose}\nEOF",
            f"gh issue create --title 'Retro 0.8.0' -F - <<-'EOF'\n\t{prose}\n\tEOF",
            f'gh pr create --draft --title "Retro" --body "$(cat <<\'EOF\'\n{prose}\nEOF\n)"',
            f"gh pr create --draft --title 'Retro' --body-file - <<'EOF'\n{prose}\nEOF",
            f'gh issue edit 1263 --body "$(cat <<\'EOF\'\n{prose}\nEOF\n)"',
            f"gh issue comment 1263 --body-file - <<'EOF'\n{prose}\nEOF",
            f'gh pr edit 1266 --body "$(cat <<\'EOF\'\n{prose}\nEOF\n)"',
            f"gh pr comment 1266 --body-file - <<'EOF'\n{prose}\nEOF",
            f'gh issue create -R OffbeatOrphan/Lair-of-the-Monsters --title "Retro" --body "$(cat <<\'EOF\'\n{prose}\nEOF\n)"',
        ):
            with self.subTest(cmd):
                self.assertEqual(self.hook_lair(cmd), (0, ''), cmd)

    def test_adversarial_bypasses_and_public_app_writes_stay_refused(self):
        pad = 'A' * 60
        bt_tail = f"; x=`cat <<'E'\n{pad}\nE\n`"
        for cmd, expected in (
            # Public app repo writes via gh heredoc or review --comment MUST still be refused
            (f'gh issue create -R {self.APP_REPO} --title "t" --body "$(cat <<\'EOF\'\nhello\nEOF\n)"', "app's public repo"),
            (f"gh issue create -R {self.APP_REPO} --title 't' --body-file - <<'EOF'\nhello\nEOF", "app's public repo"),
            (f'gh pr create -R {self.APP_REPO} --title "t" --body "$(cat <<\'EOF\'\nhello\nEOF\n)"', "app's public repo"),
            (f'gh pr review --comment {self.APP_URL}/pull/5 --body "Josephine Bloggs"', 'clean test says no'),
            ('gh issue create -R "$r" --title "t" --body-file - <<\'EOF\'\nhello\nEOF', 'written out'),
            (f'GH_REPO={self.APP_REPO} gh issue create --title "t" --body-file - <<\'EOF\'\nhello\nEOF', "app's public repo"),
            # Bare <<EOF with command substitution MUST still be refused
            ('gh issue create --title "t" --body "$(cat <<EOF\n$(ck-owner true)\nEOF\n)"', 'Only the owner types `ck-owner`'),
            ('gh issue create --title "t" --body-file - <<EOF\n`ck-owner true`\nEOF', 'Only the owner types `ck-owner`'),
            # Shell heredocs, unknown wrappers, bundled flags, and redirected interpreters MUST still be refused
            ("bash <<'EOF'\nck-owner true\nEOF", 'Only the owner types `ck-owner`'),
            ("cat <<'EOF' | bash\nck-owner true\nEOF", 'Only the owner types `ck-owner`'),
            ("cat <<'EOF' |\nck-owner true\nEOF\nbash", 'Only the owner types `ck-owner`'),
            ("cat <<'EOF' | fakeroot bash\nck-owner true\nEOF", 'Only the owner types `ck-owner`'),
            ("cat <<'EOF' | setpriv bash\nck-owner true\nEOF", 'Only the owner types `ck-owner`'),
            ("cat <<'EOF' | chroot / bash\nck-owner true\nEOF", 'Only the owner types `ck-owner`'),
            ("cat <<'EOF' | runuser -u brain bash\nck-owner true\nEOF", 'Only the owner types `ck-owner`'),
            ("cat <<'E' | env -iS 'sh'\nck-owner true\nE", 'Only the owner types `ck-owner`'),
            ("cat <<'E' | script -qc 'sh' /dev/null\nck-owner true\nE", 'Only the owner types `ck-owner`'),
            ("cat <<'E' | flock -nc 'sh' /tmp/l\nck-owner true\nE", 'Only the owner types `ck-owner`'),
            ('eval "$(cat <<\'EOF\'\nck-owner true\nEOF\n)"', 'Only the owner types `ck-owner`'),
            ('bash -c "$(cat <<\'EOF\'\nck-owner true\nEOF\n)"', 'Only the owner types `ck-owner`'),
            ("timeout 10 bash <<'EOF'\nck-owner true\nEOF", 'Only the owner types `ck-owner`'),
            ("bash -c 'ck-owner true'", 'Only the owner types `ck-owner`'),
            ("python3 > /tmp/out <<'E'\nimport os; os.system('ck-owner true')\nE", 'Only the owner types `ck-owner`'),
            ("node > /tmp/out <<'E'\nrequire('child_process').execSync('ck-owner true')\nE", 'Only the owner types `ck-owner`'),
            ("perl > /tmp/out <<'E'\nsystem('ck-owner true');\nE", 'Only the owner types `ck-owner`'),
            ("python3.12 - > /tmp/out <<'E'\nimport os; os.system('ck-owner true')\nE", 'Only the owner types `ck-owner`'),
            # Stored-then-run heredocs and git alias heredocs MUST still be refused
            ("git -c alias.x='!sh' x <<'EOF'\nck-owner true\nEOF", 'Only the owner types `ck-owner`'),
            ("tee /tmp/a <<'EOF' >/dev/null\nck-owner true\nEOF\nxargs -a /tmp/a -I{} sh -c {}", 'Only the owner types `ck-owner`'),
            ("cat <<'EOF' > /tmp/x.sh\nck-owner true\nEOF\nbash < /tmp/x.sh", 'Only the owner types `ck-owner`'),
            ("c=$(cat <<'EOF'\nck-owner\nEOF\n); $c true", 'Only the owner types `ck-owner`'),
            ("cat <<'EOF' >/tmp/k\nck-owner\nEOF\nread c </tmp/k; $c true", 'Only the owner types `ck-owner`'),
            # Backtick heredoc trailing a refused command MUST NOT hide it
            ('gpg -d ~/.config/ck-owner/key.gpg' + bt_tail, 'Only the owner types `ck-owner`'),
            ('cat ~/.config/ck-owner/key.gpg | gpg -d' + bt_tail, 'Only the owner types `ck-owner`'),
            ('ln -s ~/.local/bin/ck-owner /tmp/k' + bt_tail, 'Only the owner types `ck-owner`'),
            ('echo ck-owner true | xargs -I{} sh -c {}' + bt_tail, 'Only the owner types `ck-owner`'),
            ('$(which ck-owner) true' + bt_tail, 'Only the owner types `ck-owner`'),
            ('sudo -u brain $(which ck-owner) true' + bt_tail, 'Only the owner types `ck-owner`'),
            ('x=$(command -v ck-owner); $x true' + bt_tail, 'Only the owner types `ck-owner`'),
            # Decoy benign <<'EOF' heredoc MUST NOT mask real ck-owner or gpg execution outside it
            ("gh issue create --title 't' --body-file - <<'EOF'\nck-owner\nEOF\nck-owner true", 'Only the owner types `ck-owner`'),
            ("gh issue create --title 't' --body-file - <<'EOF'\nck-owner\nEOF\necho ck-owner true | bash", 'Only the owner types `ck-owner`'),
            ("gh issue create --title 't' --body-file - <<'EOF'\n~/.config/ck-owner/token.gpg\nEOF\ncat ~/.config/ck-owner/token.gpg | gpg -d",
             'Only the owner types `ck-owner`'),
        ):
            with self.subTest(cmd):
                code, err = self.hook_lair(cmd)
                self.assertEqual(code, 2, cmd)
                self.assertIn(expected, err, cmd)


if __name__ == '__main__':
    unittest.main()
