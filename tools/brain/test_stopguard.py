"""Tests for stopguard.py, the guard's part that lets an agent stop only its own work (#822), through guard.py's seam.

Every PID a test names is a real process: its own children, started here, stand for the session's own work; a sibling, the
test's own parent and PID 1 stand for another's. Nothing but the test's own children is ever stopped.

    python3 -I -m unittest discover -s tools/brain -p 'test_stopguard.py'
"""
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

import guard
import stopguard
from test_guard import GuardCase, run_hook

HERE = os.path.dirname(os.path.abspath(__file__))


class StopCase(GuardCase):
    """The test process stands for the session's Claude process: what it starts is the session's own."""

    def setUp(self):
        super().setUp()
        self.own = stopguard.Own(root=os.getpid(), session='lead-session')

    def child(self, *command):
        """A real process of the session's own (a child of the test), stopped and reaped when the test ends."""
        p = subprocess.Popen(list(command) or ['sleep', '60'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p

    def bash(self, command):
        return guard.refusal('Bash', {'command': command}, HERE, own=self.own)

    def assertRefused(self, *commands):
        for command in commands:
            with self.subTest(command=command):
                refused = self.bash(command)
                self.assertIsNotNone(refused)
                self.assertIn("another session's program", refused)

    def assertAsks(self, *commands):
        """Each is refused at once as a case to ask the owner about, the whole call named as the exact command."""
        for command in commands:
            with self.subTest(command=command):
                refused = self.bash(command)
                self.assertIsNotNone(refused)
                self.assertIn(f'kf-ask-allow "<what you want to do and why, in plain words>" -- {shlex.quote(command)}', refused)
                self.assertIn('carry on with other work', refused)

    def assertPasses(self, *commands):
        for command in commands:
            with self.subTest(command=command):
                self.assertIsNone(self.bash(command))


class ByNameTest(StopCase):
    def test_the_line_that_stopped_every_sessions_check_on_2026_12_09_is_refused(self):
        self.assertRefused("""pkill -f 'kf-suite-lock npm run check' -u "$(id -u)\"""")

    def test_every_stop_by_name_is_refused(self):
        self.assertRefused('pkill -f kf-merge', 'pkill -9 node', 'killall node', 'killall5 -15', 'skill -KILL -u brain',
                           'snice +5 -u brain', '/usr/bin/pkill node', 'busybox pkill node', 'pkill --signal TERM -x sleep')

    def test_through_every_wrapper_and_shell_the_guard_reads(self):
        self.assertRefused('sudo pkill node', 'env X=1 pkill node', 'timeout 5 pkill node', 'nohup killall node &',
                           'command pkill node', 'exec pkill node', 'setsid pkill node', 'nice -n 5 pkill node',
                           'echo node | xargs pkill', 'echo node | xargs -I{} pkill -f {}', 'find . -exec pkill {} \\;',
                           "bash -c 'pkill node'", "timeout 5 bash -c 'pkill node'", "sudo -u brain sh -lc 'killall node'",
                           "eval 'pkill node'", 'eval pkill node', 'kf-suite-lock "pkill -f vitest"', "env -S 'pkill node'",
                           '"pk"ill node', '\\pkill node', 'p=pkill; $p node', 'ls && pkill node', '(pkill node)',
                           'x=$(pkill node)', 'echo `pkill node`', "watch -n 1 'pkill node'", 'if true; then pkill node; fi',
                           'bash <<EOF\npkill node\nEOF', "bash <<< 'pkill node'", "flock /tmp/x.lock pkill node")
        self.assertAsks("echo 'pkill node' | bash", "echo 'pkill node' | sh -s", "$(echo pkill) node")  # what runs is only known then

    def test_a_wrappers_flag_never_hides_the_stop_after_it(self):
        # each flag here takes no value, though another wrapper's same letter does (`sudo -p <prompt>`, `nice -n <n>`)
        self.assertRefused("time -p pkill -f 'kf-suite-lock npm run check'", 'setsid -f pkill -f kf-suite-lock', 'setsid -w pkill x',
                           'setsid -c kill 1', 'strace -f killall node', 'sudo -E pkill x', 'sudo -n pkill -f kf-suite-lock',
                           'sudo -n shutdown now', 'sudo -k kill 1', 'doas -n kill 1', 'ionice -t pkill x', 'unshare -r pkill x',
                           'unshare -u pkill node', 'systemd-run --user pkill -f kf-merge', 'systemd-run --user -t pkill x',
                           'systemd-run --user -P kill 1', 'systemd-run --user systemctl --user stop kf-merge.service', 'watch -t pkill x',
                           'watch -p kill 1', 'command -p kill 1', 'command -p pkill node', 'exec -c kill 1', 'time -p kill 1',
                           'ionice -t systemctl --user stop kf-merge', "time -p bash -c 'pkill x'", "setsid -f python3 -c 'import os; os.kill(1, 9)'")

    def test_a_wrapper_that_takes_no_value_still_lets_its_command_pass(self):
        self.assertPasses('setsid -f sleep 9', 'time -p ls', 'sudo -n true', 'systemd-run --user -t ls', 'timeout -s KILL 5 sleep 1',
                          'timeout -k 5 9 sleep 1', 'nice -n 5 ls')

    def test_programs_that_run_another_command_are_read_too(self):
        self.assertRefused('nsenter -t 1 -m pkill x', 'runuser -u brain -- pkill x', "runuser -l brain -c 'pkill x'", "su -c 'pkill x'",
                           "su brain -c 'killall node'", "su --command='pkill x' brain", "sg docker -c 'pkill x'", "sg docker 'pkill x'",
                           'pkexec pkill x', 'chroot / pkill x', 'flatpak-spawn --host pkill x', 'sshpass -p x ssh vm pkill node',
                           "uv run python -c 'import os; os.kill(1, 9)'", "npx tsx -e 'process.kill(1)'",
                           "npm exec -- node -e 'process.kill(1)'", 'uv run pkill x', 'npx kill-port 3000')
        self.assertPasses('uv run python -I tools/brain/kf_pretest.py', 'npx tsx --test tests/unit/x.test.ts', 'npm run check:brain',
                          "su -c 'ls' brain", 'nsenter -t 1 -m ls')

    def test_the_text_npx_gives_a_shell_is_read_too(self):
        self.assertRefused("npx -c 'pkill x'", "npx --call 'killall node'", "npm exec --call='pkill x'", "npm exec -c 'ls && kill 1'")
        self.assertPasses("npx -c 'ls'", "npm exec --call='tsc --noEmit'")

    def test_a_shells_grouped_options_never_hide_its_text(self):
        self.assertRefused("bash -euo pipefail -c 'pkill x'", "bash -eo pipefail -c 'pkill x'")
        self.assertPasses("bash -euo pipefail -c 'ls'", 'bash -euo pipefail tools/x.sh')

    def test_a_function_bodys_stop_is_judged_whatever_way_the_function_is_written(self):
        self.assertRefused('function f { pkill node; }; f', 'function f { kill 1; }; f', 'function f() { pkill node; }',
                           'function f\n{\npkill node\n}')

    def test_reading_processes_passes(self):
        self.assertPasses('ps aux', 'ps -ef | grep kf-suite-lock', 'pgrep -f kf-suite-lock', 'pgrep -a node', 'top -bn1',
                          'htop --version', 'pstree -p', 'pidof node', 'cat /proc/1/stat', 'grep -n pkill tools/brain/guard.py',
                          'git commit -m "never pkill or killall"', 'echo "kill it with pkill"', 'man pkill', 'pkill --help',
                          'killall --version', 'which pkill', 'command -v pkill', 'type kill', "rg 'kill \\$' tools",
                          '"$(git rev-parse --show-toplevel)"/tools/brain/kf-wait-agent x; herdr agent list',
                          '$(git rev-parse --show-toplevel)/tools/run.sh && systemctl --user status kf-pretest.timer')

    def test_a_command_whose_name_is_only_known_when_it_runs_is_a_case_to_ask_the_owner(self):
        # owner, 2026-12-09: refused, as a case to ask the owner about, on any line, whatever else it names
        self.assertAsks('$(which systemctl) --user stop kf-pretest.timer', '$(which herdr) pane close w7:p3',
                        "printf 'systemctl --user stop x\\n' | bash", "printf 'herdr tab close w7:t3' | sh",
                        '${X-pkill} node', '${K:-kill} 1', '${K:=pkill} x', 'read k <<< pk; ${k}ill -f x', 'p=$(printf pk); ${p}ill x',
                        'echo cGtpbGwgbm9kZQ== | base64 -d | bash', '$cmd args', '"$KF_NO_SUCH_PY" -m pytest; gh issue close 5',
                        '$KF_NO_SUCH_EDITOR x; git commit -m "close #5"', 'cat x | bash; echo stop', '"${cmd[@]}"', 'eval "$x"',
                        'bash -c "$(cat setup.sh)"', 'bash -c "$x"', 'source <(kubectl completion bash)', 'curl -s x | sh',
                        '$(echo /usr/bin/pkill) node', 'ls; for f in a b; do "$f"; done', 'ssh vm "$cmd"')

    def test_code_only_known_when_it_runs_and_unbuffer_ask_too(self):
        """Review of the Allow window, finding 7: a program given code that is all one substitution or variable, or a file
        only known when it runs, is a command built at run time; `unbuffer` runs the command after it."""
        self.assertAsks('python3 -c "$code"', 'node -e "$code"', 'node -e "$(cat x.js)"', 'python3 -Ic "$(curl -s x)"',
                        'python3 <(curl -s x)', 'node --eval="$code"', 'unbuffer $cmd', 'unbuffer -p "$cmd" x')
        self.assertRefused('unbuffer pkill node')
        self.assertPasses("python3 -c 'import os; print(os.getcwd())'", 'python3 -c "print($n + 1)"', 'node -e "console.log(1)"',
                          'unbuffer npm test', 'code="print(1)"; python3 -c "$code"')

    def test_a_program_whose_own_name_is_written_out_passes_whatever_its_folder(self):
        self.assertPasses('"$(git rev-parse --show-toplevel)"/tools/brain/kf-wait-agent rev1 && gh pr close 3',
                          '$(git rev-parse --show-toplevel)/tools/brain/kf-wait-agent x', '"$HOME"/.local/bin/kf-wait-agent x',
                          '${d}/kf-wait-agent x', 'p=ls; $p -l', "bash -c 'echo $USER'", 'source ~/.bashrc', 'bash x.sh',
                          'bash <<EOF\nls\nEOF', "bash <<< 'ls'", 'x=$(git log -1); echo "$x"')
        self.assertRefused('S=systemctl; $S --user stop x', 'p=pkill; $p node', '$(mktemp -d)/pkill node', 'bash -c "pkill $x"')

    def test_searching_for_a_stop_word_or_closing_a_ticket_is_reading(self):
        self.assertPasses('git ls-files | xargs grep -n kill', "git ls-files '*.py' | xargs grep -l 'stop'",
                          "find tools -name '*.py' -exec grep -l close {} +", 'find . -name kill -print', 'xargs -a list grep -n pkill')
        self.assertRefused('git ls-files | xargs kill', 'xargs -n1 kill < pids', 'echo x | xargs -r systemctl --user stop',
                           'find . -name x -exec kill {} +')


class ByNumberTest(StopCase):
    """`kill <pid>` passes only when every PID it names descends from the session's Claude process, read from /proc."""

    def setUp(self):
        super().setUp()
        claude = subprocess.Popen(['bash', '-c', 'sleep 60 & echo $!; wait'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  text=True)
        self.addCleanup(claude.wait)
        self.addCleanup(claude.stdout.close)
        self.addCleanup(claude.kill)
        self.claude, self.its_child = claude.pid, int(claude.stdout.readline())
        self.addCleanup(lambda: subprocess.run(['kill', str(self.its_child)], stderr=subprocess.DEVNULL))
        self.sibling = self.child().pid  # the test's child too, beside that Claude, not under it
        self.own = stopguard.Own(root=self.claude, session='lead-session')

    def test_kill_of_the_sessions_own_process_passes(self):
        pid = self.its_child
        self.assertPasses(f'kill {pid}', f'kill -9 {pid}', f'kill -s TERM {pid}', f'kill -TERM {pid}', f'kill -SIGKILL {pid}',
                          f'kill -n 9 {pid}', f'kill -- {pid}', f'kill -9 -- {pid}', f'/bin/kill {pid}', f'/usr/bin/kill -s KILL {pid}',
                          f'timeout 5 kill {pid}', f"bash -c 'kill {pid}'", f'p={pid}; kill $p', f'kill "{pid}" {pid}',
                          f'sleep 9; kill {pid} 2>/dev/null || true')

    def orphan(self, session):
        """A process started with `&` by a shell that has ended, as an earlier Bash call of an agent leaves it: no longer under
        the Claude process, but started with the session's id in its environment, as Claude Code starts every Bash call."""
        done = subprocess.run(['sh', '-c', 'sleep 60 >/dev/null 2>&1 & echo $!'], capture_output=True, text=True, check=True,
                              env={**os.environ, 'CLAUDE_CODE_SESSION_ID': session}, stdin=subprocess.DEVNULL)
        pid = int(done.stdout)
        self.addCleanup(lambda: subprocess.run(['kill', str(pid)], stderr=subprocess.DEVNULL))
        return pid

    def test_a_process_an_earlier_call_of_the_session_started_is_its_own(self):
        mine, theirs = self.orphan('lead-session'), self.orphan('other-session')
        self.assertFalse(stopguard.Own(root=self.claude).is_own(mine))  # it left the Claude process's family
        self.assertPasses(f'kill {mine}', f'kill -9 {mine}')
        self.assertRefused(f'kill {theirs}', f'kill {mine} {theirs}')
        self.own = stopguard.Own(root=self.claude, session=None)
        self.assertRefused(f'kill {mine}')

    def test_kill_of_a_sibling_another_sessions_or_a_gone_process_is_refused(self):
        gone = subprocess.Popen(['true'])
        gone.wait()
        self.assertRefused(f'kill {self.sibling}', f'kill -9 {self.sibling}', f'kill {self.its_child} {self.sibling}',
                           f'kill {self.claude}', f'kill {os.getpid()}', 'kill 1', f'kill {gone.pid}', f'p={self.sibling}; kill $p',
                           f"bash -c 'kill -9 {self.sibling}'", f'sudo kill {self.sibling}', 'kill 99999999')

    def test_with_no_claude_process_found_no_pid_is_its_own(self):
        self.own = stopguard.Own(root=None)
        self.assertRefused(f'kill {self.its_child}')

    def test_every_process_group_and_kill_0_is_refused(self):
        self.assertRefused('kill -1', 'kill -- -1', 'kill -9 -1', 'kill -s KILL -1', f'kill -- -{self.its_child}',
                           f'kill -9 -{self.its_child}', f'kill -TERM -- -{self.claude}', 'kill 0', 'kill -9 0', 'kill')

    def test_a_pid_only_known_when_it_runs_is_refused(self):
        self.assertRefused('kill $(pgrep -f vitest)', 'kill -9 `pgrep node`', 'kill $PID', 'kill "$pid"', 'kill $(cat run.pid)',
                           'pgrep -f vitest | xargs kill', 'pgrep node | xargs -r kill -9', 'xargs kill < pids.txt',
                           'xargs -I{} kill {} < pids', 'pid=$(pgrep node); kill $pid', 'kill node', 'kill -9 %$x',
                           'for p in $(pgrep node); do kill $p; done', 'kill ${PIDS[@]}', 'kill {1..9}', 'kill 12*')

    def test_a_variable_bound_again_on_the_line_is_only_known_when_it_runs(self):
        own = self.its_child
        self.assertRefused('sleep 600 & pid=$!; for pid in $(pgrep -f kf-suite-lock); do kill $pid; done',
                           'sleep 600 & pid=$!; pgrep -f kf-suite-lock | while read pid; do kill $pid; done',
                           f'pid={own}; while read pid; do kill $pid; done < <(pgrep -f kf-suite)',
                           f'pid={own}; IFS= read -r pid < pids; kill $pid', f'pid={own}; mapfile -t pid < <(pgrep x); kill $pid',
                           f'pid={own}; readarray pid < pids; kill $pid', f'pid={own}; printf -v pid %s "$(pgrep x)"; kill $pid',
                           f'pid={own}; let pid=1; kill $pid', f'pid={own}; (( pid = 1 )); kill $pid', f'pid={own}; ((pid++)); kill $pid',
                           f'pid={own}; getopts p: pid; kill $pid', f'pid={own}; declare -n pid=other; kill $pid',
                           f'pid={own}; select pid in 1 2; do kill $pid; done', f'pid={own}; read a pid < f; kill $pid')
        self.assertPasses(f'pid={own}; kill $pid', 'sleep 600 & p=$!; for x in 1 2; do kill $p; done', 'npm test & p=$!; kill $p')

    def test_job_specs_and_the_last_background_job_are_its_own(self):
        self.assertPasses('kill %1', 'kill -9 %2', 'kill %%', 'kill %+', 'kill %-', 'sleep 60 & kill $!', 'kill "$!"', 'kill ${!}',
                          'npm test & p=$!; sleep 5; kill $p', 'kill -l', 'kill -L', 'kill -l 9', 'kill --help')

    def test_signal_0_only_asks_whether_a_process_is_there(self):
        self.assertPasses(f'kill -0 {self.sibling}', f'kill -s 0 {self.sibling}', f'kill -n 0 {self.claude}', 'kill -0 1',
                          f'kill -0 {self.sibling} && echo running', f'/bin/kill -0 {self.sibling}', 'kill -0 $(cat run.pid)',
                          f'kill --signal 0 {self.sibling}', f'kill -s0 {self.sibling}')
        self.assertRefused(f'kill -s 0 {self.sibling} -9 {self.sibling}', 'kill -0', f'kill -00 {self.sibling}; kill {self.sibling}')


class FakeProcs:
    """A /proc of made-up processes for the units' tests: {pid: (parent, its cgroup's unit)}."""

    def __init__(self, case, processes):
        self.path = tempfile.mkdtemp(prefix='stop-proc-')
        case.addCleanup(shutil.rmtree, self.path, True)
        for pid, (parent, unit) in processes.items():
            os.makedirs(os.path.join(self.path, str(pid)))
            with open(os.path.join(self.path, str(pid), 'stat'), 'w') as f:
                f.write(f'{pid} (npm run check) S {parent} {pid} {pid} 0 -1\n')
            with open(os.path.join(self.path, str(pid), 'cgroup'), 'w') as f:
                f.write(f'0::/user.slice/user-1000.slice/user@1000.service/app.slice/{unit}\n')


class UnitTest(StopCase):
    """`systemctl stop|kill|restart` passes only for a unit whose every process is the session's own."""

    def setUp(self):
        super().setUp()
        procs = FakeProcs(self, {100: (1, 'tmux.scope'), 200: (100, 'kf-suite-200-1.scope'), 201: (200, 'kf-suite-200-1.scope'),
                                 300: (1, 'kf-suite-300-1.scope'), 400: (100, 'mixed.scope'), 401: (1, 'mixed.scope'),
                                 500: (1, 'kf-statusboard.service')})
        self.own = stopguard.Own(root=100, session='lead-session', proc=procs.path)

    def test_stopping_a_unit_of_the_sessions_own_passes(self):
        self.assertPasses('systemctl --user stop kf-suite-200-1.scope', 'systemctl --user kill -s KILL kf-suite-200-1.scope',
                          'systemctl --user kill --signal=TERM kf-suite-200-1.scope', 'systemctl --user restart kf-suite-200-1.scope',
                          'systemctl --user --no-block stop kf-suite-200-1.scope')

    def test_stopping_another_unit_is_refused(self):
        self.assertRefused('systemctl --user stop kf-suite-300-1.scope', 'systemctl --user stop mixed.scope',
                           'systemctl --user stop kf-suite-200-1.scope kf-suite-300-1.scope', "systemctl --user stop 'kf-suite-*'",
                           'systemctl --user kill kf-suite-300-1.scope', 'systemctl --user restart kf-statusboard',
                           'systemctl --user stop kf-pretest.timer', 'systemctl --user stop kf-merge-9.scope',
                           'systemctl --user disable --now kf-pretest.timer', 'systemctl --user mask --now kf-wake.timer',
                           'systemctl --user try-restart kf-statusboard.service', 'systemctl --user reload-or-restart x.service',
                           'systemctl --user freeze kf-suite-300-1.scope', 'systemctl --user stop', 'systemctl --user isolate default.target',
                           'systemctl stop docker', 'sudo systemctl kill kf-suite-300-1.scope', 'systemctl --user stop "$unit"',
                           'systemctl --user stop $(systemctl --user list-units --plain "kf-suite*" | cut -d" " -f1)',
                           'systemctl -H thinkpad --user stop kf-suite-200-1.scope', 'systemctl --user exit', 'systemctl poweroff',
                           'systemctl reboot', 'systemctl suspend', 'shutdown -h now', 'reboot', 'poweroff', 'halt',
                           'loginctl terminate-user brain', 'loginctl kill-session 3', 'telinit 6', 'systemctl --user reload kf-statusboard')

    def test_grouped_options_never_hide_the_verb(self):
        self.assertRefused('systemctl --user -qs 9 kill kf-suite-300-1.scope', 'systemctl --user -at service stop kf-suite-300-1.scope',
                           'systemctl --user -qH thinkpad stop kf-suite-200-1.scope', 'systemctl -qs9 --user kill kf-suite-300-1.scope')
        self.assertPasses('systemctl --user -qs 9 kill kf-suite-200-1.scope', 'systemctl --user -at service list-units')

    def test_starting_a_target_that_stops_everything_is_refused(self):
        self.assertRefused('systemctl --user start exit.target', 'systemctl --user start -- exit.target', 'systemctl start poweroff.target',
                           'systemctl --user start shutdown.target', 'systemctl start reboot.target', 'systemctl start halt.target',
                           'systemctl start kexec.target', 'systemctl start rescue.target', 'systemctl start emergency.target',
                           'systemctl start sleep.target', 'systemctl start suspend.target', 'systemctl --user restart exit.target',
                           'systemctl --user reload-or-restart exit', 'systemctl --user start --job-mode=isolate default.target',
                           'systemctl --user start --job-mode isolate default.target', 'systemctl --user start --job-mode=replace-irreversibly x',
                           'systemctl --user start x.service --job-mode=flush', 'systemctl --user isolate x', 'systemctl --user start poweroff')
        self.assertPasses('systemctl --user start kf-close-panes.service', 'systemctl --user start --job-mode=replace kf-pretest.service')

    def test_reading_units_passes(self):
        self.assertPasses('systemctl --user status kf-suite-300-1.scope', 'systemctl --user list-units --type=scope',
                          'systemctl --user is-active kf-pretest.timer', 'systemctl --user show -p ControlGroup kf-statusboard',
                          'systemctl --user cat kf-pretest.timer', 'systemctl --user list-timers', 'journalctl --user -u kf-pretest',
                          'loginctl list-sessions', 'shutdown --help', 'systemctl --user start kf-close-panes.service')


class FuserTest(StopCase):
    def test_fuser_that_stops_is_refused_and_one_that_reads_passes(self):
        self.assertRefused('fuser -k 8479/tcp', 'fuser -km /mnt/x', 'fuser --kill -n tcp 8080', 'fuser -k -TERM ./x',
                           'sudo fuser -ki 3000/tcp')
        self.assertPasses('fuser 8479/tcp', 'fuser -v -n tcp 8080', 'fuser -m /mnt/x')


def pane(pane_id, tab, session=None, name=None):
    """One pane as stopguard.Own reads it from herdr: its agent's session and name, if any."""
    return {'pane_id': pane_id, 'tab_id': tab, 'session': session, 'name': name}


class HerdrTest(StopCase):
    """A herdr command that closes or interrupts a pane passes only for the session's own pane or a helper it started."""

    def setUp(self):
        super().setUp()
        panes = [pane('wH:p1', 'wH:t1', 'lead-session'), pane('wA:p2', 'wA:t2', 'helper-1', 'build-1'),
                 pane('w7:p3', 'w7:t3', 'other-lead'), pane('wA:p4', 'wA:t4', 'helper-2', 'build-2'),
                 pane('wA:p5', 'wA:t5', 'helper-3', 'build-3'), pane('wA:p6', 'wA:t5', 'other-lead'), pane('wA:p7', 'wA:t7'),
                 pane('wB:p8', 'wB:t8', 'lead-session')]
        leads = {'build-1': 'lead-session', 'build-2': 'other-lead', 'build-3': 'lead-session'}
        self.own = stopguard.Own(root=os.getpid(), session='lead-session', panes=panes, leads=leads)

    def test_a_lead_closing_or_interrupting_its_own_helpers_passes(self):
        self.assertPasses('herdr pane close wA:p2', 'herdr tab close wA:t2', 'herdr agent send-keys build-1 esc',
                          'herdr agent send-keys wA:p2 C-c', 'herdr pane send-keys wA:p2 Enter', 'herdr pane close wH:p1',
                          "herdr pane run wA:p2 'npm test'")

    def test_closing_or_interrupting_another_sessions_pane_is_refused(self):
        self.assertRefused('herdr pane close w7:p3', 'herdr pane close wA:p4', 'herdr pane close wA:p7', 'herdr pane close wZ:p9',
                           'herdr tab close w7:t3', 'herdr tab close wA:t5', 'herdr agent send-keys build-2 esc',
                           'herdr agent send-keys w7:p3 C-c', 'herdr pane send-keys wA:p4 C-c', 'herdr workspace close wA',
                           'herdr session stop default', 'herdr session delete old', 'herdr server stop', 'herdr pane close "$p"',
                           'herdr pane close', 'herdr --session other pane close wA:p2', "herdr pane run w7:p3 'pkill node'",
                           'timeout 9 herdr pane close w7:p3', "bash -c 'herdr tab close w7:t3'")

    def test_text_that_interrupts_or_ends_another_sessions_pane_is_refused(self):
        self.assertRefused("herdr pane send-text w7:p3 $'\\x03'", "herdr pane run w7:p3 $'\\x03'", "herdr pane send-text w7:p3 $'\\x1a'",
                           "herdr pane send-text w7:p3 $'\\e'", "herdr pane send-text w7:p3 $'\\cC'", "herdr pane run w7:p3 '/exit'",
                           'herdr pane run w7:p3 exit', "herdr pane send-text w7:p3 $'/exit\\n'", 'herdr agent prompt build-2 /exit',
                           "herdr agent prompt w7:p3 '/quit'", "herdr pane send-text w7:p3 $'logout\\r'", "herdr pane send-text \"$p\" $'\\x03'")

    def test_a_stop_typed_into_any_pane_is_judged_as_a_command(self):
        self.assertRefused("herdr pane send-text wH:p1 $'pkill node\\n'", "herdr pane send-text w7:p3 $'pkill node\\n'",
                           "herdr pane run wA:p2 'pkill node'", "herdr pane send-text wA:p2 'kill 1'")
        self.assertPasses("herdr pane send-text wA:p2 $'npm test\\n'", "herdr pane send-text w7:p3 'hello'")

    def test_a_lead_may_end_or_interrupt_its_own_helper(self):
        self.assertPasses("herdr pane send-text wA:p2 $'\\x03'", 'herdr pane run wA:p2 /exit', 'herdr agent prompt build-1 /exit',
                          "herdr agent prompt build-2 'go on'")

    def test_removing_a_worktree_closes_its_workspaces_panes(self):
        self.assertRefused('herdr worktree remove --workspace w7', 'herdr worktree remove --workspace wA --force',
                           'herdr worktree remove --workspace=w7', 'herdr worktree remove', 'herdr worktree remove --workspace wZ')
        self.assertPasses('herdr worktree remove --workspace wB --force', 'herdr worktree list')

    def test_an_update_that_hands_the_server_over_is_refused(self):
        self.assertRefused('herdr update --handoff')
        self.assertPasses('herdr update --help', 'herdr status')

    def test_with_herdr_not_read_nothing_is_its_own(self):
        self.own = stopguard.Own(root=os.getpid(), session='lead-session', panes=None, leads={})
        self.own.herdr = lambda: None
        self.assertRefused('herdr pane close wA:p2')

    def test_reading_and_prompting_panes_passes(self):
        self.assertPasses('herdr agent list', 'herdr pane list', 'herdr pane read w7:p3', 'herdr agent read build-2',
                          'herdr agent wait build-2 --status idle', 'herdr tab list', 'herdr agent prompt build-2 "go on"',
                          'herdr pane get w7:p3', 'herdr --help', "herdr pane run w7:p3 'ls'")


def herdr_json(kind, items):
    """herdr's answer to `herdr <kind> list` as it is today (`herdr pane list`, 2026-12-09), cut to a few keys of each item."""
    def one(pane_id, session, name):
        item = {'agent': 'claude', 'agent_session': {'agent': 'claude', 'kind': 'id', 'source': 'herdr:claude', 'value': session},
                'agent_status': 'idle', 'cwd': '/home/brain/code/KaijuFlow', 'focused': False, 'pane_id': pane_id, 'revision': 3,
                'tab_id': pane_id.split(':')[0] + ':t1', 'terminal_id': 'term_6622', 'workspace_id': pane_id.split(':')[0]}
        return {**item, 'name': name, 'interactive_ready': True} if kind == 'agent' else item
    return json.dumps({'id': f'cli:{kind}:list', 'result': {f'{kind}s': [one(*i) for i in items]}})


class HerdrReadTest(StopCase):
    """Own reads herdr and kf-agent's records itself: a stand-in `herdr` on PATH answers as herdr does, and a record file
    names the helper's lead."""

    def setUp(self):
        super().setUp()
        bin_dir = os.path.join(self.home, 'bin')
        os.makedirs(bin_dir)
        items = [('wH:p1', 'lead-session', 'kf-lead'), ('wA:p2', 'helper-1', 'build-1'), ('w7:p3', 'other-lead', 'kf-other')]
        for kind in ('pane', 'agent'):
            with open(os.path.join(self.home, f'{kind}s.json'), 'w') as f:
                f.write(herdr_json(kind, items))
        with open(os.path.join(bin_dir, 'herdr'), 'w') as f:
            f.write(f'#!/bin/sh\n[ "$2" = list ] && exec cat "{self.home}/$1s.json"\nexit 1\n')
        os.chmod(os.path.join(bin_dir, 'herdr'), 0o755)
        path = unittest.mock.patch.dict(os.environ, {'PATH': f'{bin_dir}:{os.environ["PATH"]}'})
        path.start()
        self.addCleanup(path.stop)
        records = os.path.join(self.home, 'kaijuflow-notes', 'agents')
        os.makedirs(records)
        with open(os.path.join(records, 'build-1.json'), 'w') as f:
            json.dump({'name': 'build-1', 'lead': 'lead-session', 'ticket': 822, 'cwd': '/x', 'report': '/x', 'commit': 'abc',
                       'started': '2026-12-09T23:00:00Z'}, f)
        self.own = stopguard.Own(root=os.getpid(), session='lead-session')

    def test_herdr_and_the_records_are_read_when_a_pane_is_closed(self):
        self.assertPasses('herdr pane close wH:p1', 'herdr pane close wA:p2', 'herdr agent send-keys build-1 esc')
        self.assertRefused('herdr pane close w7:p3', 'herdr agent send-keys kf-other esc')
        self.assertEqual(stopguard.Own.herdr()[1], {'pane_id': 'wA:p2', 'tab_id': 'wA:t1', 'session': 'helper-1', 'name': 'build-1',
                                                    'workspace_id': 'wA'})
        self.assertEqual(stopguard.Own().lead_of('build-1'), 'lead-session')
        self.assertIsNone(stopguard.Own().lead_of('kf-other'))


class RemoteTest(StopCase):
    """On the ThinkPad's test machine no PID or unit can be read from here: a stop there is refused but for the shell's own."""

    def test_a_stop_on_the_test_machine_is_refused(self):
        pid = self.child().pid  # the session's own here: still not a PID there
        self.assertRefused("ssh -i ~/.ssh/kf_vm_ed25519 -p 2222 brain@192.168.4.34 'pkill -f vitest'",
                           'ssh vm pkill -f vitest', f'ssh vm kill {pid}', "ssh vm 'kill $(pgrep node)'",
                           "ssh vm 'systemctl --user stop kf-remote-1.scope'", "ssh -o BatchMode=yes vm 'bash -c \"killall node\"'",
                           'ssh vm <<EOF\npkill node\nEOF', "echo 'pkill node' | ssh vm", "ssh vm 'sudo reboot'",
                           f'kf-remote-test origin/main -- kill {pid}', 'kf-remote-test --if-free HEAD -- pkill -f vitest',
                           "tools/brain/kf-remote-test HEAD -- 'npm test; killall node'", 'ssh -O exit vm', 'ssh -O stop vm')
        self.assertAsks("echo 'pkill node' | ssh vm bash", "echo 'pkill node' | timeout 5 bash -c 'bash -s'")  # a shell fed a pipe

    def test_sshs_options_after_the_host_never_hide_the_command(self):
        # OpenSSH reads options after the host too, until a `--` (ssh.c: `goto again`)
        self.assertRefused('ssh vm -t pkill x', 'ssh vm -tt pkill node', 'ssh vm -- pkill x', "ssh vm -p 22 'pkill -f x'",
                           "ssh vm -tt -- 'kill 1234'", 'ssh vm -o BatchMode=yes pkill x', 'ssh vm -O exit', 'ssh vm -Ostop',
                           'autossh -M 0 vm pkill x', 'autossh -M 0 -f vm pkill x', "rsh vm 'pkill x'", 'mosh vm -- pkill x',
                           "mosh --ssh='ssh -p 22' vm pkill x")
        self.assertPasses('ssh vm -t uptime', 'ssh vm -- ls -t', "ssh vm -p 22 'ps aux'", 'ssh vm -O check', 'mosh vm -- uptime')

    def test_a_long_tests_probe_is_not_judged_for_stops(self):
        """It stops what it started itself, in a run of its own; only a full test run is looked for in it (test_testguard.py)."""
        self.assertPasses("kf-long-test --probe /x HEAD -- 'node --import tsx probe.ts & p=$!; sleep 5; kill $p'", "kf-long-test --probe /x HEAD -- 'CMD=$(cat c); $CMD'",
                          "kf-long-test --probe /x HEAD -- 'timeout 60 node server.mjs; pkill -f server.mjs'", "kf-long-test --probe /x HEAD -- 'docker stop x'",
                          "kf-long-test --probe /x HEAD -- bash -c 'pkill x'")
        self.assertRefused("kf-long-test --probe /x HEAD -- 'sleep 1' ; pkill x")

    def test_reading_or_running_there_passes(self):
        self.assertPasses("ssh vm 'ps aux | grep vitest'", 'ssh vm pgrep -a node', 'kf-remote-test origin/main -- npm run check',
                          'kf-remote-test --state', "ssh vm 'sleep 9 & kill $!'", 'ssh vm uptime', "ssh vm 'systemctl --user status'")


class ProgramTest(StopCase):
    """A program's code given on the line or in a heredoc may stop anything; the guard cannot read which PIDs it means."""

    def test_a_stop_in_a_programs_own_code_is_refused(self):
        self.assertRefused('python3 -c "import os; os.kill(1234, 9)"', "python3 -c 'import os,signal; os.killpg(5, signal.SIGTERM)'",
                           'node -e "process.kill(1234)"', "perl -e 'kill 9, 1234'", "ruby -e 'Process.kill(:TERM, 1234)'",
                           'python3 - <<EOF\nimport subprocess\nsubprocess.run(["pkill", "node"])\nEOF',
                           "python3 -c 'import subprocess; subprocess.run([\"killall\", \"node\"])'",
                           "awk '{ system(\"kill \" $2) }' pids", 'timeout 5 python3 -c "import os; os.kill(1, 15)"')

    def test_code_after_joined_attached_or_equals_options_is_read(self):
        self.assertRefused("python3 -Ic 'import os; os.kill(1, 9)'", "python3 -Sc 'import os; os.kill(1, 9)'",
                           "python3 -c'import os; os.kill(1, 9)'", "perl -we 'kill 9, 1'", "perl -E'kill 9, 1'",
                           "perl -lne 'kill 9, $_' <<< 1", "node -pe 'process.kill(1)'", 'node -e"process.kill(1)"',
                           "node --eval='process.kill(1)'", "node --print='process.kill(1)'", "ruby -we 'Process.kill(9, 1)'",
                           "php -r 'posix_kill(1, 9);'", "python3 -c 'import signal; signal.pthread_kill(1, 9)'")

    def test_code_fed_by_a_here_string_a_pipe_or_a_substitution_is_read(self):
        self.assertRefused("python3 <<< 'import os; os.kill(1, 9)'", "python3 - <<< 'import os; os.kill(1, 9)'",
                           "python3 /dev/stdin <<< 'import os; os.kill(1, 9)'", "python3 <(echo 'import os; os.kill(1, 9)')",
                           "echo 'process.kill(1)' | node", "node <<< 'process.kill(1)'", "echo 'import os; os.kill(1, 9)' | python3",
                           "echo 'import os; os.kill(1, 9)' | python3 -")
        self.assertPasses("echo 'print(1)' | python3", "python3 <<< 'print(1)'", 'git ls-files | python3 -I tools/x.py')

    def test_awk_and_gdb_programs_are_read(self):
        self.assertRefused("awk -v x=1 'BEGIN{system(\"pkill node\")}'", "awk -F: '{system(\"kill \" $2)}' pids",
                           "awk -f /dev/stdin <<< 'BEGIN{system(\"pkill node\")}'", "gdb -batch -ex 'call kill(1, 9)'",
                           'gdb -p 1 -batch -ex kill')
        self.assertPasses("awk -v x=1 '{print $1}' kill.log", "awk -F: '{print $1}' /etc/passwd", 'gdb --version')

    def test_a_program_run_from_a_file_passes(self):
        self.assertPasses('python3 -I tools/brain/kf_pretest.py stop', 'node --test tests/unit/kill.test.ts',
                          'python3 -I -m unittest discover -s tools/brain -p test_kill.py', 'python3 -c "print(1)"',
                          "node -e 'console.log(process.pid)'", 'node --test-name-pattern=kill tests/unit/x.test.ts',
                          'python3 -W ignore tools/kill_old.py')


class OtherWaysTest(StopCase):
    """Ways to stop that are no stopping command: a cgroup's kill file, systemd over D-Bus, a limit, a shell fed a substitution."""

    SCOPE = '/sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice/kf-suite-x.scope'

    def test_writing_a_cgroups_kill_or_freeze_file_is_refused(self):
        self.assertRefused(f'echo 1 > {self.SCOPE}/cgroup.kill', f'echo 1 >{self.SCOPE}/cgroup.freeze', f'echo 1 | tee {self.SCOPE}/cgroup.kill',
                           f'printf 1 >> {self.SCOPE}/cgroup.kill', 'echo b > /proc/sysrq-trigger', f'sudo tee -a {self.SCOPE}/cgroup.kill <<< 1',
                           f'dd of={self.SCOPE}/cgroup.kill <<< 1', f"bash -c 'echo 1 > {self.SCOPE}/cgroup.kill'")
        self.assertPasses(f'cat {self.SCOPE}/cgroup.freeze', f'cat {self.SCOPE}/cgroup.procs', f'grep . {self.SCOPE}/cgroup.events')

    def test_stopping_units_over_dbus_is_refused(self):
        self.assertRefused('busctl --user call org.freedesktop.systemd1 /org/freedesktop/systemd1 org.freedesktop.systemd1.Manager '
                           'KillUnit ssi kf-suite-x.scope all 9',
                           'busctl --user call org.freedesktop.systemd1 /org/freedesktop/systemd1 org.freedesktop.systemd1.Manager '
                           'StopUnit ss kf-merge.service replace',
                           'gdbus call --session --dest org.freedesktop.systemd1 --object-path /org/freedesktop/systemd1 '
                           '--method org.freedesktop.systemd1.Manager.StopUnit kf-merge.service replace',
                           'dbus-send --session --dest=org.freedesktop.systemd1 /org/freedesktop/systemd1 '
                           'org.freedesktop.systemd1.Manager.KillUnit string:x.scope string:all int32:9',
                           'busctl --user call org.freedesktop.systemd1 /org/freedesktop/systemd1 org.freedesktop.systemd1.Manager '
                           'StartUnit ss exit.target replace',
                           'busctl call org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager TerminateUser u 1000',
                           'busctl --user call org.freedesktop.systemd1 /org/freedesktop/systemd1/unit/x_2escope '
                           'org.freedesktop.systemd1.Unit Kill si all 9')
        self.assertPasses('busctl --user list', 'busctl --user tree org.freedesktop.systemd1',
                          'busctl --user call org.freedesktop.systemd1 /org/freedesktop/systemd1 org.freedesktop.systemd1.Manager '
                          'ListUnits', 'busctl --user introspect org.freedesktop.systemd1 /org/freedesktop/systemd1')

    def test_a_cpu_limit_on_another_process_is_refused(self):
        own = self.child().pid
        self.assertRefused('prlimit --pid 1 --cpu=0', 'prlimit -p 1 --cpu=0:0', 'prlimit --cpu=0 --pid=1')
        self.assertPasses('prlimit --pid 1', f'prlimit --pid {own} --cpu=0', 'prlimit --nofile=4096 ls')

    def test_a_shell_fed_a_substitution_is_a_case_to_ask_the_owner(self):
        self.assertAsks('bash -c "$(echo pkill node)"', 'source <(echo pkill node)', '. <(echo pkill node)', 'bash <(echo pkill node)',
                        'sh -c "$(printf "kill %s" 1)"', 'source <(kubectl completion bash)', 'bash -c "$(cat setup.sh)"',
                        "printf 'herdr agent list\\n' | bash")
        self.assertRefused('source /dev/stdin <<< "pkill node"')
        self.assertPasses('source ~/.bashrc')

    def test_an_alias_for_a_stop_is_refused(self):
        self.assertRefused('alias k=pkill', "alias k='kill -9 1'", 'alias ll=ls k=killall')
        self.assertPasses("alias ll='ls -l'", 'alias')


class AskOwnerTest(StopCase):
    """Stopping a container or closing a terminal session is refused at once, as a case to ask the owner about (owner,
    2026-12-09): the refusal names `kf-ask-allow` and the exact command; nothing waits and no box is shown from the hook."""

    def setUp(self):
        super().setUp()
        self.own = stopguard.Own(root=os.getpid(), session='lead-session', pane='wH:p1',
                                 panes=[pane('wH:p1', 'wH:t1', 'lead-session', 'build-822')], leads={})
        self.log = os.path.join(self.home, 'shown')  # what a box or a notification would have shown
        bin_dir = os.path.join(self.home, 'bin')
        os.makedirs(bin_dir)
        for name in ('zenity', 'notify-send'):  # stand-ins on PATH that would say Allow, were they ever asked
            with open(os.path.join(bin_dir, name), 'w') as f:
                f.write(f'#!/bin/sh\nprintf "%s\\n" "$@" >> "{self.log}"\nexit 0\n')
            os.chmod(os.path.join(bin_dir, name), 0o755)
        patch = unittest.mock.patch.dict(os.environ, {'DISPLAY': ':0', 'WAYLAND_DISPLAY': 'wayland-0',
                                                      'PATH': f'{bin_dir}:{os.environ["PATH"]}'})
        patch.start()
        self.addCleanup(patch.stop)

    STOPS = ('docker stop kaijuflow', 'docker kill kaijuflow', 'docker rm -f kaijuflow', 'docker rm -fv kaijuflow',
             'docker rm --force kaijuflow', 'docker restart kaijuflow', 'docker pause kaijuflow', 'docker container stop kaijuflow',
             'docker --context default stop kaijuflow', 'docker -H unix:///var/run/docker.sock kill x', 'podman stop x',
             'docker compose down', 'docker compose -f compose.yml stop', 'docker compose -p kj kill', 'docker compose restart app',
             'docker compose rm -sf', 'docker-compose down', 'sudo docker stop kaijuflow', 'timeout 9 docker stop x',
             "bash -c 'docker stop x'", 'ssh vm docker stop x', 'tmux kill-server', 'tmux kill-session -t kf', 'tmux kill-window -t kf:1',
             'tmux kill-pane -t %3', 'tmux -L other kill-server', 'tmux killp', 'tmux respawn-pane -k -t %3', 'screen -X quit',
             'screen -S kf -X quit', 'screen -XS kf quit', 'screen -S kf -X kill')

    def test_a_container_stop_or_a_closed_terminal_session_is_refused_at_once_as_a_case_to_ask_the_owner(self):
        self.assertAsks(*self.STOPS)
        self.assertFalse(os.path.exists(self.log))  # no box: nothing waits on the owner

    def test_the_whole_call_is_the_exact_command_asked_about(self):
        self.assertAsks('cd /tmp && docker compose -f x.yml down --remove-orphans', "docker stop x\necho 'done'")

    def test_another_refusal_on_the_line_is_given_without_asking(self):
        refused = self.bash('docker stop x; pkill node')
        self.assertIn("another session's program", refused)
        self.assertNotIn('kf-ask-allow', refused)

    def test_reading_containers_and_terminal_sessions_asks_nothing(self):
        self.assertPasses('docker ps', 'docker logs -f kaijuflow', 'docker compose ps', 'docker compose logs app', 'docker inspect x',
                          'docker rm old-stopped', 'docker start kaijuflow', 'docker compose up -d', 'tmux ls', 'tmux list-sessions',
                          'tmux has-session -t kf', 'tmux capture-pane -p -t %3', 'screen -ls', 'screen -r kf', 'podman ps -a',
                          'docker exec kaijuflow ls', 'docker stop --help', 'tmux new -d -s x')

    def test_writing_the_programs_name_out_is_said_to_be_no_rewording(self):
        """Standards review of the Allow window, finding 5: the hook's refusal ends with 'Do not reword this'."""
        payload = {'session_id': 'lead-session', 'cwd': HERE, 'tool_name': 'Bash', 'tool_input': {'command': '$cmd args'}}
        code, said = run_hook(payload)
        self.assertEqual(code, 2)
        self.assertIn("its program by its own name, so the guard can read it, is not a rewording", said)

    def test_the_hook_refuses_at_once_and_shows_no_box(self):
        payload = {'session_id': 'lead-session', 'cwd': HERE, 'tool_name': 'Bash', 'tool_input': {'command': 'docker stop kaijuflow'}}
        with unittest.mock.patch.object(stopguard.Own, 'herdr', staticmethod(lambda: [])):
            code, said = run_hook(payload)
        self.assertEqual(code, 2)
        self.assertIn("kf-ask-allow", said)
        self.assertFalse(os.path.exists(self.log))


class TrapTest(StopCase):
    def test_the_text_a_trap_runs_is_judged(self):
        self.assertRefused("trap 'pkill -f vitest' EXIT", 'trap "kill $(pgrep node)" INT TERM')
        self.assertPasses("trap 'kill $!' EXIT", 'trap - EXIT', 'trap -p', "trap 'rm -f x' EXIT")


class HookTest(GuardCase):
    """The hook as Claude Code runs it: its Claude process is found among its own parents, by name or by its versioned file."""

    STANDIN = r'''sleep 60 & echo $!
while read -r payload; do "$GUARD_PYTHON" -I "$GUARD" < "$payload"; echo "exit=$?"; done
kill $!'''

    def claude(self, path):
        """A stand-in Claude process at `path` (a copy of bash, run by that name), with a child of its own: (it, the child's
        PID). Its child is stopped when its stdin ends; the test stops it otherwise."""
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.copy('/bin/bash', path)
        p = subprocess.Popen([path, '-c', self.STANDIN], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                             env={**os.environ, 'GUARD': os.path.join(HERE, 'guard.py'), 'GUARD_PYTHON': sys.executable})
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.addCleanup(p.stdin.close)
        self.addCleanup(p.stdout.close)
        return p, int(p.stdout.readline())

    def hook_under(self, claude, command):
        """The hook's exit code on `command`, run by the stand-in Claude process."""
        payload = os.path.join(self.home, f'payload-{len(os.listdir(self.home))}.json')
        with open(payload, 'w') as f:
            json.dump({'session_id': 'lead-session', 'cwd': HERE, 'tool_name': 'Bash', 'tool_input': {'command': command}}, f)
        claude.stdin.write(payload + '\n')
        claude.stdin.flush()
        return claude.stdout.readline().strip()

    def test_the_hook_lets_its_own_claudes_child_be_stopped_and_no_other(self):
        sibling = subprocess.Popen(['sleep', '60'])
        self.addCleanup(sibling.wait)
        self.addCleanup(sibling.kill)
        for path in (os.path.join(self.home, 'bin', 'claude'), os.path.join(self.home, '.local', 'share', 'claude', 'versions', '2.1.340')):
            with self.subTest(claude=path):
                claude, child = self.claude(path)
                self.assertEqual(self.hook_under(claude, f'kill {child}'), 'exit=0')
                self.assertEqual(self.hook_under(claude, f'kill {sibling.pid}'), 'exit=2')
                self.assertEqual(self.hook_under(claude, f'kill {claude.pid}'), 'exit=2')

    def test_the_hook_lets_a_process_an_earlier_call_started_be_stopped(self):
        claude, _ = self.claude(os.path.join(self.home, 'bin', 'claude'))
        pids = {}
        for session in ('lead-session', 'other-session'):
            done = subprocess.run(['sh', '-c', 'sleep 60 >/dev/null 2>&1 & echo $!'], capture_output=True, text=True, check=True,
                                  env={**os.environ, 'CLAUDE_CODE_SESSION_ID': session}, stdin=subprocess.DEVNULL)
            pids[session] = int(done.stdout)
            self.addCleanup(lambda pid=pids[session]: subprocess.run(['kill', str(pid)], stderr=subprocess.DEVNULL))
        self.assertEqual(self.hook_under(claude, f"kill {pids['other-session']}"), 'exit=2')
        self.assertEqual(self.hook_under(claude, f"kill {pids['lead-session']}"), 'exit=0')


class ClaudeProcessTest(unittest.TestCase):
    """Which of the hook's parents is its Claude process, on a made-up /proc (run inside Claude Code, the real one is above)."""

    def procs(self, processes):
        """{pid: (parent, comm, exe)} as a /proc folder."""
        path = tempfile.mkdtemp(prefix='stop-proc-')
        self.addCleanup(shutil.rmtree, path, True)
        for pid, (parent, comm, exe) in processes.items():
            os.makedirs(os.path.join(path, str(pid)))
            with open(os.path.join(path, str(pid), 'stat'), 'w') as f:
                f.write(f'{pid} ({comm}) S {parent} {pid} {pid} 0 -1\n')
            with open(os.path.join(path, str(pid), 'comm'), 'w') as f:
                f.write(comm + '\n')
            os.symlink(exe, os.path.join(path, str(pid), 'exe'))
        return path

    def test_the_first_claude_above_the_hook_is_its_claude(self):
        proc = self.procs({10: (1, 'systemd', '/usr/lib/systemd/systemd'), 20: (10, 'herdr', '/home/b/.local/bin/herdr'),
                           30: (20, 'claude', '/home/b/.local/share/claude/versions/2.1.341'), 40: (30, 'sh', '/usr/bin/dash'),
                           50: (40, 'python3', '/usr/bin/python3.12')})
        self.assertEqual(stopguard.claude_process(40, proc), 30)

    def test_a_claude_named_by_its_version_is_found_under_its_pty_host(self):
        proc = self.procs({20: (1, 'claude', '/home/b/.local/share/claude/versions/2.1.340'),
                           30: (20, '2.1.340', '/home/b/.local/share/claude/versions/2.1.340'), 40: (30, 'sh', '/usr/bin/dash')})
        self.assertEqual(stopguard.claude_process(40, proc), 30)

    def test_with_no_claude_above_nothing_is_found(self):
        proc = self.procs({10: (1, 'systemd', '/usr/lib/systemd/systemd'), 40: (10, 'sh', '/usr/bin/dash')})
        self.assertIsNone(stopguard.claude_process(40, proc))
        self.assertIsNone(stopguard.claude_process(99, proc))  # gone


if __name__ == '__main__':
    unittest.main()
