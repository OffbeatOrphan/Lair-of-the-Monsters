"""What a running check shows the tools that watch it from outside (#952): where check folders go, its progress file's
lines and steps, its command line and folder names in the process list, the owner's stop, the test image (its name, its
build inputs) and the everyday Codename: Kaiju's compose projects. brainrun.py writes and builds with these; the status
board (board_checks.py), kf_compact.py, askallow.py and needscheck.py read them here, so a change to brainrun's live-check
cluster no longer reaches their tests."""
import datetime
import os
import re
import subprocess

DEFAULT_RUNS_ROOT = os.path.expanduser('~/kaijuflow-notes/brain-runs')  # the check folders

# A check's lines as it goes (#496), in its folder as well as on stdout, so the status board reads what it is doing now
# from one known place (formats.md, "Check folder"). A line `> <step>[: <title>]` says a step starts; the first line is
# `<kind> started`, the last `ended: <result>, exit <n>: <headline>`.
PROGRESS = 'progress.log'
STARTED, STEP, ENDED, TITLES = 'started', '> ', 'ended: ', 'titles: '
DRAW, RESET = 'draw', 'reset'  # the steps before the plays (the visit's, the viewer's and the ending's are below)
# the progress line's name of each step of a visit (brainrun.check_visit_answer and visit)
VISIT_STEPS = {'list': 'list', 'pause': 'Browse pause', 'press': 'press of Best', 'watch': 'watch', 'logs': 'log wait'}
# the progress line's name of a step between plays (#496), and of the ending
VIEWER_STEPS = {'browse': 'browse', 'search': 'search by name', 'next': 'next episode after'}
REPLACE = 'draw a replacement'  # a full check's hard case with nothing to play (replace_hard_case)
ENDING = 'the ending: report, Diagnosis'
PROGRESS_STEPS = (DRAW, RESET, *VISIT_STEPS.values(), *VIEWER_STEPS.values(), REPLACE, ENDING)  # every step a `> ` line names


def ended_line(result, exit_code, headline):
    """A check's last progress line: `ended: <result>, exit <n>: <headline>`."""
    return f'{ENDED}{result}, exit {exit_code}: {headline}'


def read_ended(text):
    """An ending line (ended_line) read back: (result, exit, headline); ('?', None, the rest) when it cannot be read
    whole; None for any other line. The status board reads a check's ending with it (#496)."""
    if not text.startswith(ENDED):
        return None
    m = re.match(re.escape(ENDED) + r'(\S+), exit (\d+): (.*)$', text)
    return (m.group(1), int(m.group(2)), m.group(3)) if m else ('?', None, text[len(ENDED):])


def titles_line(check):
    """How many of the check's drawn titles are done (#496): `titles: <done> of <drawn> done`. A drawn title is one the
    draw gave (a quick check's 5, a full check's 20, a Drill-down's 1) or a hard case's replacement; a full check's next
    episodes and plays stopped early are plays, not titles (the line prefix counts every play)."""
    return f"{TITLES}{check['titles_done']} of {check['drawn']} done"


def read_titles(text):
    """A titles line (titles_line) read back: (done, drawn); None for any other line."""
    m = re.match(re.escape(TITLES) + r'(\d+) of (\d+) done$', text)
    return (int(m.group(1)), int(m.group(2))) if m else None


# `stop --by-owner` writes this file into the running check's folder before it stops the check, so the status board
# leaves a check the owner stopped on purpose out, and shows any other end without a verdict as didn't finish.
OWNER_STOP = 'stopped-by-owner'
OWNER_STOP_TEXT = 'stopped by the owner'
CHECK_CMD = re.compile(r'^\S*python3?\S* .*brainrun\.py (check|drill)\b(.*)')  # a check's command line, as /proc gives it
FOLDER_START = re.compile(r'^(\d{4}-\d\d-\d\dT\d{6}Z)-')  # brainreport.create_run_dir's name
CLK_TCK = os.sysconf('SC_CLK_TCK')  # /proc/<pid>/stat counts a process's start in these after boot


def processes(proc='/proc'):
    """[(pid, command line)] of the running processes, this one left out."""
    out = []
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit() and int(p) != os.getpid()]
    except OSError:
        return out
    for pid in pids:
        try:
            with open(os.path.join(proc, pid, 'cmdline'), 'rb') as f:
                out.append((pid, f.read().replace(b'\0', b' ').decode(errors='replace').strip()))
        except OSError:
            continue
    return out


def started_at(proc, pid):
    """When a process started (an epoch), from its stat and the boot time; None when it cannot be read."""
    try:
        with open(os.path.join(proc, pid, 'stat')) as f:
            ticks = int(f.read().rsplit(')', 1)[1].split()[19])
        with open(os.path.join(proc, 'stat')) as f:
            boot = int(next(ln.split()[1] for ln in f if ln.startswith('btime ')))
    except (OSError, ValueError, IndexError, StopIteration):
        return None
    return boot + ticks / CLK_TCK


def folder_start(name):
    """When a check folder was made, from its name (an aware datetime); None when its name's time is no date."""
    m = FOLDER_START.match(name)
    try:
        return datetime.datetime.strptime(m.group(1), '%Y-%m-%dT%H%M%SZ').replace(tzinfo=datetime.timezone.utc) if m else None
    except ValueError:
        return None


def owner_stopped(folder):
    """Whether the owner stopped the check of this folder on purpose (`stop --by-owner`)."""
    return os.path.exists(os.path.join(folder, OWNER_STOP))


IMAGE = 'kaijuflow:test'  # the test image a check plays on (brainrun.build_image, --rebuild-image)
# The build inputs: every path the Dockerfile copies into the image (test_preflight.py holds the two in line), the Dockerfile,
# and the two files that can change what a build gets to see (the image is built from `git archive HEAD`, see brainrun.build_image).
BUILD_INPUTS = ('Dockerfile', '.dockerignore', '.gitattributes', 'package.json', 'package-lock.json', 'tsconfig.json',
                'src', 'ui', 'distributor', 'scripts/docker-entrypoint.sh')


def build_inputs_changed(repo, since, run=subprocess.run, to='HEAD'):
    """Whether a build input differs between the commit `since` and `to`: True or False, or None when git cannot say
    (`since` is not a commit id, or the repository does not have one of the two)."""
    if not re.fullmatch(r'[0-9a-f]{7,40}', since or ''):
        return None
    r = run(['git', '-C', repo, 'diff', '--quiet', since + '^{commit}', to, '--', *BUILD_INPUTS],
            capture_output=True, text=True, timeout=60)
    return {0: False, 1: True}.get(r.returncode)


# The everyday KaijuFlow's compose project, the Installer's (ADR 0016), under its old and its new name (#757): the old copy is
# kept, switched off, after the move. Never a -dev or -test one
EVERYDAY_PROJECTS = ('kaijuflow', 'codename-kaiju')
