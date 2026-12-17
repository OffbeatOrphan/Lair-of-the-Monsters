"""The settings' move (#760, the split's step 3): the owner's KaijuFlow settings go over to Codename: Kaiju on the same laptop,
and the way back. A tool of the Lair's alone, never in the public copy (cleancopy.py's LAIR list holds tools/).

    sudo python3 -I tools/brain/archive/settingsmove.py status   which copy is installed and which is on
    sudo python3 -I tools/brain/archive/settingsmove.py move     KaijuFlow and its helper off, its settings copied to Codename: Kaiju
    sudo python3 -I tools/brain/archive/settingsmove.py back     Codename: Kaiju off, KaijuFlow on again with its own settings

The two are never on together (they would share the Usenet provider's connections): each command turns one copy off, and
sees it off, before the other comes on. A copy that is off stays off when the laptop starts again: its helper's units are
disabled and its containers stopped (their compose file restarts them only "unless stopped").

`move` copies `config` and `altmount` from ~/kaijuflow into ~/codename-kaiju, as they are, with AltMount's secret under its
new name, and writes the old port into ~/codename-kaiju/.env as CODENAME_KAIJU_PORT: the new Installer reads only that
name (#766), and keeps that port, so the TV's link stays. ~/kaijuflow is not changed. With Codename: Kaiju not installed
yet, the install line of its Release page comes next; when it is installed, its own settings are put aside in
~/codename-kaiju/left-<time> and it is started with the copied ones.
`back` changes no settings of either: KaijuFlow comes back with what it had.

Exit 0 done, 1 not done (it says why, and what is on and off), 2 a wrong or missing command (it shows the usage).
"""
import os
import pwd
import re
import subprocess
import sys
import time
import typing
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'installer'))  # -I leaves it off
import codename_kaiju as installer  # noqa: E402  the new Installer: its names for what it sets up

USAGE = __doc__.split('\n\n')[1]
SETTINGS = ('config', 'altmount')  # the settings folders, the same in both copies
COMPOSE_FILE = 'docker-compose.yml'
UNIT_PLACE = '/etc/systemd/system'
WAIT = 300  # seconds a copy that was turned on has to answer
EVERY = 3


class Copy(typing.NamedTuple):
    """One of the two copies, as its Installer sets it up."""
    name: str
    folder: str  # in the home folder of the user behind sudo
    project: str  # its compose project
    helper: str
    rescue: str
    timer: str
    port_name: str  # in its folder's .env
    secret: str  # AltMount's secret, in its altmount folder

    @property
    def units(self):
        """In the order they are stopped: the timer starts the rescue program, which can start the helper again."""
        return self.timer, self.rescue, self.helper


OLD = Copy('KaijuFlow', 'kaijuflow', 'kaijuflow', 'kaijuflow-helper.service', 'kaijuflow-rescue.service',
           'kaijuflow-rescue.timer', 'KAIJUFLOW_PORT', '.kaijuflow-jwt-secret')
NEW = Copy('Codename: Kaiju', installer.FOLDER, installer.PROJECT, installer.HELPER_UNIT, installer.RESCUE_UNIT, installer.RESCUE_TIMER,
           installer.PORT_NAME, '.codename-kaiju-jwt-secret')  # the secret's name is in docker-compose.yml


class Stop(Exception):
    """Not done; the message says why."""


class Laptop:
    """What the tool asks of the laptop, which the tests answer with a stand-in."""

    def euid(self):
        return os.geteuid()

    def sudo_user_name(self):
        return os.environ.get('SUDO_USER')

    def user(self, name):
        try:
            p = pwd.getpwnam(name)
        except KeyError:
            return None
        return p.pw_uid, p.pw_gid, p.pw_dir

    def system_path(self, path):
        return path

    def run(self, argv):
        """(exit code, output, errors); a program that cannot start answers 127."""
        try:
            r = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
        except (OSError, subprocess.TimeoutExpired) as e:
            return 127, '', str(e)
        return r.returncode, r.stdout, r.stderr

    def now(self):
        return time.monotonic()

    def sleep(self, seconds):
        time.sleep(seconds)

    def answers(self, port):
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=5) as r:
                return r.status == 200
        except OSError:
            return False


class Owner(typing.NamedTuple):
    uid: int
    gid: int
    home: str

    def folder(self, copy):
        return os.path.join(self.home, copy.folder)


def owner_behind_sudo(laptop):
    if laptop.euid() != 0:
        raise Stop('It turns services on and off: run it with sudo.')
    name = laptop.sudo_user_name()
    found = laptop.user(name) if name and name != 'root' else None
    if found is None:
        raise Stop('Run it with sudo from your own account, not as root: both copies are in your home folder.')
    return Owner(*found)


# --- On and off
def running_containers(laptop, copy, every=False):
    code, out, errors = laptop.run(['docker', 'ps', *(['-a'] if every else []), '-q', '--filter',
                                    f'label=com.docker.compose.project={copy.project}'])
    if code != 0:
        raise Stop(f"Docker does not say which of {copy.name}'s containers run: {errors.strip() or out.strip()}")
    return out.split()


def active_units(laptop, copy):
    return [u for u in copy.units if laptop.run(['systemctl', 'is-active', u])[0] == 0]


def is_on(laptop, copy):
    return bool(running_containers(laptop, copy) or active_units(laptop, copy))


def turn_off(laptop, copy):
    """The helper first (the timer, the rescue program, then the helper), then the containers; kept off at the next start."""
    print(f'Turning {copy.name} off')
    units = [u for u in copy.units if os.path.exists(os.path.join(laptop.system_path(UNIT_PLACE), u))]
    if units:
        systemctl(laptop, copy, 'stop', *units)
        systemctl(laptop, copy, 'disable', *[u for u in units if u != copy.rescue])
    running = running_containers(laptop, copy)
    if running:
        code, out, errors = laptop.run(['docker', 'stop', *running])
        if code != 0:
            raise Stop(f"{copy.name}'s containers did not stop: {errors.strip() or out.strip()}")
    left = running_containers(laptop, copy) + active_units(laptop, copy)
    if left:
        raise Stop(f"{copy.name} is still on: {', '.join(left)}")


def turn_on(laptop, copy, folder):
    """Its helper as its Installer set it up, then its containers as they were. Called only once turn_off saw the other off."""
    port = port_of(folder, copy)
    print(f'Turning {copy.name} on')
    systemctl(laptop, copy, 'enable', copy.helper, copy.timer)
    systemctl(laptop, copy, 'start', copy.helper, copy.timer)
    stopped = running_containers(laptop, copy, every=True)
    code, out, errors = laptop.run(['docker', 'start', *stopped] if stopped else
                                   ['docker', 'compose', '--project-directory', folder, 'up', '-d'])
    if code != 0:
        raise Stop(f"{copy.name}'s containers did not start: {errors.strip() or out.strip()}")
    until = laptop.now() + WAIT
    while not laptop.answers(port):
        if laptop.now() >= until:
            raise Stop(f'{copy.name} is on, but does not answer on port {port} after {WAIT // 60} minutes.')
        laptop.sleep(EVERY)
    print(f'{copy.name} answers on port {port}')


def systemctl(laptop, copy, verb, *units):
    code, out, errors = laptop.run(['systemctl', verb, *units])
    if code != 0:
        raise Stop(f"{copy.name}'s helper: systemctl {verb} {' '.join(units)} said {errors.strip() or out.strip()}")


# --- The move
def move(laptop):
    owner = owner_behind_sudo(laptop)
    old, new = owner.folder(OLD), owner.folder(NEW)
    port = port_of(old, OLD)
    for name in SETTINGS:
        if not os.path.isdir(os.path.join(old, name)) or os.path.islink(os.path.join(old, name)):
            raise Stop(f'{old}/{name} is not there, or not a folder: nothing was changed.')
    turn_off(laptop, NEW)
    turn_off(laptop, OLD)
    make_folder(owner, new)
    there = [name for name in SETTINGS if os.path.lexists(os.path.join(new, name))]
    if there:
        aside = os.path.join(new, time.strftime('left-%Y%m%d-%H%M%S'))
        os.mkdir(aside, 0o700)
        os.chown(aside, owner.uid, owner.gid)
        for name in there:
            os.rename(os.path.join(new, name), os.path.join(aside, name))
        print(f"{NEW.name}'s own {' and '.join(there)} are put aside in {aside}")
    for name in SETTINGS:
        copy(laptop, os.path.join(old, name), new, name)
    print(f'Copied {" and ".join(SETTINGS)} from {old} to {new}')
    if not installed(laptop, owner, NEW):
        write_env(owner, new, port)
        print(f'{OLD.name} is off, with its helper. Next: the install line on {NEW.name}\'s Release page.\n'
              f'The way back: sudo python3 -I {os.path.abspath(__file__)} back')
        return
    if port_of(new, NEW) != port:
        print(f'{NEW.name} has port {port_of(new, NEW)}, {OLD.name} had {port}: add it on the TV again, with the link its Install '
              'page shows.')
    turn_on(laptop, NEW, new)


def back(laptop):
    """Codename: Kaiju off, then KaijuFlow on with its own settings, which the move did not change."""
    owner = owner_behind_sudo(laptop)
    if not installed(laptop, owner, OLD):
        raise Stop(f'{OLD.name} is not installed in {owner.folder(OLD)}: there is nothing to go back to.')
    turn_off(laptop, NEW)
    turn_on(laptop, OLD, owner.folder(OLD))
    print(f'{OLD.name} is on again with its own settings; {NEW.name} is off, its folder kept.')


def port_of(folder, copy):
    """The port in a copy's .env, as its Installer wrote it."""
    try:
        with open(os.path.join(folder, '.env')) as f:
            found = re.search(rf'^{copy.port_name}=(\d{{1,5}})\s*$', f.read(), re.M)
    except OSError:
        found = None
    if not found:
        raise Stop(f'{folder}/.env names no {copy.port_name}: is {copy.name} installed there?')
    return int(found.group(1))


def installed(laptop, owner, copy):
    """Its folder has its compose file, and its helper is set up."""
    return os.path.isfile(os.path.join(owner.folder(copy), COMPOSE_FILE)) and \
        os.path.exists(os.path.join(laptop.system_path(UNIT_PLACE), copy.helper))


def write_env(owner, folder, port):
    """The folder's own values in the form Codename: Kaiju's Installer writes them, the port under its new name: the
    Installer keeps that port (its put-back, #570), so the TV's link stays as it was."""
    path = os.path.join(folder, '.env')
    with open(path + '.new', 'w') as f:
        f.write("# Codename: Kaiju's own values for this folder, read by docker-compose.yml (written by the settings' move).\n"
                f'{NEW.port_name}={port}\nCODENAME_KAIJU_UID={owner.uid}\nCODENAME_KAIJU_GID={owner.gid}\n')
    os.chown(path + '.new', owner.uid, owner.gid)
    os.replace(path + '.new', path)
    print(f'{NEW.name} will keep port {port}, so the TV\'s link stays')


def make_folder(owner, folder):
    """The user's own folder, as the Installer makes it; never through a link."""
    if os.path.islink(folder) or (os.path.lexists(folder) and not os.path.isdir(folder)):
        raise Stop(f'{folder} is a link or a file, not a folder: move it away, then run this again.')
    if not os.path.isdir(folder):
        os.mkdir(folder, 0o755)
        os.chown(folder, owner.uid, owner.gid)


def copy(laptop, source, folder, name):
    """`source` as `folder`/`name`, with its owners, modes and times (cp -a), whole or not at all: it is copied beside
    under another name first, so a copy cut off half way is never taken for the settings."""
    beside = os.path.join(folder, f'.{name}.moving')
    if os.path.lexists(beside):
        laptop.run(['rm', '-rf', '--', beside])
    code, out, errors = laptop.run(['cp', '-a', '--', source, beside])
    if code != 0:
        raise Stop(f'{source} was not copied: {errors.strip() or out.strip()}')
    secret = os.path.join(beside, OLD.secret)
    if os.path.isfile(secret) and not os.path.islink(secret):  # AltMount's, kept under the name the new compose file reads
        os.rename(secret, os.path.join(beside, NEW.secret))
    os.rename(beside, os.path.join(folder, name))


def status(laptop):
    owner = owner_behind_sudo(laptop)
    for copy in (OLD, NEW):
        folder = owner.folder(copy)
        if not installed(laptop, owner, copy):
            print(f'{copy.name} is not installed')
            continue
        print(f"{copy.name} is installed in {folder}, {'on' if is_on(laptop, copy) else 'off'}, port {port_of(folder, copy)}")


COMMANDS = {'move': move, 'back': back, 'status': status}


def main(argv, laptop=None):
    laptop = laptop or Laptop()
    if len(argv) != 1 or argv[0] not in COMMANDS:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        COMMANDS[argv[0]](laptop)
    except Stop as e:
        print(f'\nNot done: {e}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
