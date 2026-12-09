"""Tests for the settings' move (#760): `settingsmove.main([...])` driven from outside, in a throwaway home folder, with a
stand-in laptop (below) for what needs root: the service manager's units and Docker's containers. Copying runs for real.
    python3 -I -m unittest discover -s tools/brain -p 'test_settingsmove.py'
"""
import contextlib
import io
import os
import re
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(REPO, 'installer'))
import codename_kaiju  # noqa: E402  the new Installer, which reads the moved folder
import settingsmove  # noqa: E402

OLD_UNITS = ('kaijuflow-helper.service', 'kaijuflow-rescue.service', 'kaijuflow-rescue.timer')
NEW_UNITS = ('codename-kaiju-helper.service', 'codename-kaiju-rescue.service', 'codename-kaiju-rescue.timer')


class StandIn(settingsmove.Laptop):
    """A laptop with 0.1.1 installed and running, as the Installer leaves it: its folder in the throwaway home, its three
    units (the rescue service only started by its timer), its two containers. Each change is written in `said`; after each
    one, both apps must never be on at once."""

    def __init__(self, home):
        self.home = home
        self.root = os.path.join(home, 'root')
        self.said, self.at = [], 0.0
        self.units = {}  # name: {'active': bool, 'enabled': bool}
        self.containers = {}  # id: {'project': name, 'running': bool, 'port': port}
        self.both_on = []
        self.install_old()

    def install_old(self, port=1337):
        folder = os.path.join(self.home, 'kaijuflow')
        for name, data in (('config/config.json', '{"login": "kept"}\n'), ('config/users.db', 'the TV key\n'),
                           ('altmount/config.yaml', 'providers: kept\n'), ('altmount/.kaijuflow-jwt-secret', 'secret\n'),
                           ('docker-compose.yml', 'name: kaijuflow\n'),
                           ('.env', f'KAIJUFLOW_PORT={port}\nKAIJUFLOW_UID={os.getuid()}\nKAIJUFLOW_GID={os.getgid()}\n')):
            os.makedirs(os.path.dirname(os.path.join(folder, name)), exist_ok=True)
            with open(os.path.join(folder, name), 'w') as f:
                f.write(data)
        self.add_units(OLD_UNITS)
        self.containers.update({'old-app': {'project': 'kaijuflow', 'running': True, 'port': port},
                                'old-altmount': {'project': 'kaijuflow', 'running': True, 'port': None}})

    def install_new(self, port):
        """What the new Installer leaves: its folder's files, units and containers, running."""
        folder = os.path.join(self.home, 'codename-kaiju')
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, 'docker-compose.yml'), 'w') as f:
            f.write('name: codename-kaiju\n')
        with open(os.path.join(folder, '.env'), 'w') as f:
            f.write(f'CODENAME_KAIJU_PORT={port}\n')
        self.add_units(NEW_UNITS)
        self.containers.update({'new-app': {'project': 'codename-kaiju', 'running': True, 'port': port},
                                'new-altmount': {'project': 'codename-kaiju', 'running': True, 'port': None}})

    def add_units(self, names):
        os.makedirs(os.path.join(self.root, 'etc/systemd/system'), exist_ok=True)
        for name in names:
            open(os.path.join(self.root, 'etc/systemd/system', name), 'w').close()
            self.units[name] = {'active': not name.endswith('rescue.service'), 'enabled': not name.endswith('rescue.service')}

    def on(self, project, units):
        return any(c['running'] for c in self.containers.values() if c['project'] == project) or \
            any(self.units.get(u, {}).get('active') for u in units)

    # --- settingsmove.Laptop
    def euid(self):
        return 0

    def sudo_user_name(self):
        return 'owner'

    def user(self, name):
        return (os.getuid(), os.getgid(), self.home) if name == 'owner' else None

    def system_path(self, path):
        return os.path.join(self.root, path.lstrip('/'))

    def now(self):
        return self.at

    def sleep(self, seconds):
        self.at += seconds

    def answers(self, port):
        return any(c['running'] and c['port'] == port for c in self.containers.values())

    def run(self, argv):
        if argv[0] == 'systemctl':
            code, out = self.systemctl(argv[1], argv[2:])
        elif argv[:2] == ['docker', 'ps']:
            project = re.search(r'label=com\.docker\.compose\.project=(\S+)', ' '.join(argv)).group(1)
            every = '-a' in argv
            code, out = 0, ''.join(f'{i}\n' for i, c in self.containers.items()
                                   if c['project'] == project and (every or c['running']))
        elif argv[:2] in (['docker', 'stop'], ['docker', 'start']):
            for i in argv[2:]:
                self.containers[i]['running'] = argv[1] == 'start'
            self.said.append(' '.join(argv))
            code, out = 0, ''
        else:
            return super().run(argv)
        if self.on('kaijuflow', OLD_UNITS) and self.on('codename-kaiju', NEW_UNITS):
            self.both_on.append(' '.join(argv))
        return code, out, ''

    def systemctl(self, verb, names):
        if verb == 'is-active':
            return (0, 'active\n') if self.units.get(names[0], {}).get('active') else (3, 'inactive\n')
        for name in names:
            if name not in self.units:
                return 5, ''
            unit = self.units[name]
            if verb in ('stop', 'start'):
                unit['active'] = verb == 'start'
            elif verb in ('disable', 'enable'):
                unit['enabled'] = verb == 'enable'
        self.said.append(f"systemctl {verb} {' '.join(names)}")
        return 0, ''


class Move(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='settingsmove-')
        self.addCleanup(shutil.rmtree, self.home)
        self.laptop = StandIn(self.home)
        self.old = os.path.join(self.home, 'kaijuflow')
        self.new = os.path.join(self.home, 'codename-kaiju')

    def main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = settingsmove.main(list(argv), self.laptop)
        return code, out.getvalue()

    def read(self, *path):
        with open(os.path.join(*path)) as f:
            return f.read()

    def test_the_settings_go_over_with_the_old_copy_and_its_helper_off(self):
        code, said = self.main('move')
        self.assertEqual(code, 0, said)
        self.assertEqual(self.read(self.new, 'config', 'config.json'), '{"login": "kept"}\n')
        self.assertEqual(self.read(self.new, 'config', 'users.db'), 'the TV key\n')
        self.assertEqual(self.read(self.new, 'altmount', 'config.yaml'), 'providers: kept\n')
        self.assertFalse(self.laptop.on('kaijuflow', OLD_UNITS), said)
        self.assertEqual({u: s['enabled'] for u, s in self.laptop.units.items()},
                         {u: False for u in OLD_UNITS}, 'kept off when the laptop starts again')
        stopped = self.laptop.said.index('docker stop old-app old-altmount')
        self.assertLess(self.laptop.said.index('systemctl stop kaijuflow-rescue.timer kaijuflow-rescue.service '
                                               'kaijuflow-helper.service'), stopped, 'the helper first: it could start it again')
        self.assertEqual(self.read(self.old, 'config', 'config.json'), '{"login": "kept"}\n', 'the old copy keeps its own')

    def test_the_new_installer_keeps_the_old_port_so_the_tv_link_stays(self):
        shutil.rmtree(self.old)
        self.laptop.containers.clear()
        self.laptop.install_old(port=1338)
        self.assertEqual(self.main('move')[0], 0)
        self.assertEqual(codename_kaiju.kept_port(self.new), 1338)
        self.assertTrue(any(os.path.isdir(os.path.join(self.new, d)) for d in codename_kaiju.SETTINGS),
                        'the Installer takes it for a put-back, which keeps the port')

    def test_altmount_keeps_its_secret_under_the_new_name(self):
        self.assertEqual(self.main('move')[0], 0)
        self.assertEqual(self.read(self.new, 'altmount', '.codename-kaiju-jwt-secret'), 'secret\n')
        self.assertFalse(os.path.exists(os.path.join(self.new, 'altmount', '.kaijuflow-jwt-secret')))
        self.assertEqual(self.read(self.old, 'altmount', '.kaijuflow-jwt-secret'), 'secret\n')


if __name__ == '__main__':
    unittest.main()
