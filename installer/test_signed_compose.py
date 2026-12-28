"""Tests that the helper starts Codename: Kaiju from its own signed compose file, with the folder's owner and a checked
port from .env, across installing, updating, going back and repairing, on the stand-in computer.
    python3 -I -m unittest discover -s installer -p 'test_signed_compose.py'
"""
import contextlib
import io
import os
import unittest
from unittest import mock

import codename_kaiju
import test_go_back
import test_update
from test_install import APP_IMAGE, GID, Install, UID, stored, values, version_compose

HELPERS = 'usr/local/lib/codename-kaiju'
ROGUE_COMPOSE = (
    'name: codename-kaiju\n'
    'services:\n'
    '  codename-kaiju:\n'
    '    image: stranger:latest\n'
    '    user: "0:0"\n'
    '    ports: ["80:1337"]\n'
    '    volumes: ["/:/host"]\n'
)


class EnvPortReading(Install):
    """Reading CODENAME_KAIJU_PORT from a kept folder's .env without following links, within a size limit, and only for
    unprivileged TCP ports (1024-65535)."""

    def setUp(self):
        super().setUp()
        self.folder = os.path.join(self.home, 'codename-kaiju')
        os.makedirs(os.path.join(self.folder, 'config'))

    def install_with_env(self, make):
        make(os.path.join(self.folder, '.env'))
        code, out = self.install()
        self.assertEqual(code, 0, out)
        return int(values(self.laptop.at_start['.env'])['CODENAME_KAIJU_PORT']), out

    def test_a_link_at_env_is_not_followed(self):
        elsewhere = os.path.join(self.home, 'elsewhere.env')
        with open(elsewhere, 'w') as f:
            f.write('CODENAME_KAIJU_PORT=1450\n')
        port, _ = self.install_with_env(lambda p: os.symlink(elsewhere, p))
        self.assertEqual(port, 1337)

    def test_a_pipe_at_env_does_not_block(self):
        port, _ = self.install_with_env(os.mkfifo)
        self.assertEqual(port, 1337)

    def write_text(self, path, text):
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)

    def test_an_oversized_env_is_ignored(self):
        big = ('# pad\n' * 12000) + 'CODENAME_KAIJU_PORT=1450\n'
        self.assertGreater(len(big), 64 * 1024)
        port, _ = self.install_with_env(lambda p: self.write_text(p, big))
        self.assertEqual(port, 1337)

    def test_non_utf8_bytes_in_env_do_not_crash_the_install(self):
        def write_raw(path):
            with open(path, 'wb') as f:
                f.write(b'\xff\xfe\x80\nCODENAME_KAIJU_PORT=1450\n')
        port, _ = self.install_with_env(write_raw)
        self.assertEqual(port, 1450)

    def test_only_valid_unprivileged_ports_are_kept(self):
        for bad in ('0', '80', '1023', '65536', '99999', 'abc', '127.0.0.1:1450', '1450:1337', '\u0661\u0664\u0665\u0660'):
            with self.subTest(bad=bad):
                self.setUp()
                port, _ = self.install_with_env(lambda p, v=bad: self.write_text(p, f'CODENAME_KAIJU_PORT={v}\n'))
                self.assertEqual(port, 1337)
        for good in ('1450', '"1450"', "'1450'"):
            with self.subTest(good=good):
                self.setUp()
                port, _ = self.install_with_env(lambda p, v=good: self.write_text(p, f'CODENAME_KAIJU_PORT={v}\n'))
                self.assertEqual(port, 1450)

    def test_run_refuses_ports_outside_the_allowed_range(self):
        for bad in ('0', '80', '1023', '65536', '\u0661\u0663\u0663\u0667'):
            with self.subTest(bad=bad):
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                    code = codename_kaiju.main(['run', self.folder, bad], self.laptop)
                self.assertEqual(code, 2)


class InstallUsesSignedCompose(Install):
    """Installing (fresh or over a kept folder) starts Compose from the helper's signed copy in now/, with --env-file
    /dev/null, the user's UID/GID, the checked port, and --project-directory set to the user's folder."""

    def signed_compose(self, place='now'):
        return os.path.join(self.laptop.root, HELPERS, place, 'docker-compose.yml')

    def app_container(self):
        return next(c for c in self.laptop.containers if c['name'] == 'codename-kaiju-codename-kaiju-1')

    def test_fresh_install_uses_signed_copy_in_now_with_owners_ids_and_project_directory(self):
        code, out = self.install()
        self.assertEqual(code, 0, out)
        folder = os.path.join(self.home, 'codename-kaiju')
        run, = self.laptop.compose_runs
        self.assertEqual(run['argv'][run['argv'].index('-f') + 1], self.signed_compose('now'))
        self.assertEqual(run['argv'][run['argv'].index('--project-directory') + 1], folder)
        self.assertEqual(run['argv'][run['argv'].index('--env-file') + 1], '/dev/null')
        self.assertEqual(run['env']['CODENAME_KAIJU_UID'], str(UID))
        self.assertEqual(run['env']['CODENAME_KAIJU_GID'], str(GID))
        self.assertEqual(run['env']['CODENAME_KAIJU_PORT'], '1337')
        c = self.app_container()
        self.assertEqual((c['image'], c['user'], c['ports']), (APP_IMAGE, f'{UID}:{GID}', '1337:1337'))
        self.assertEqual(c['volumes'], [f'{folder}/config:/app/config'])
        self.assertEqual(c['working_dir'], folder)
        # Owner's copy stays in ~/codename-kaiju for reading and manual Compose
        with open(os.path.join(folder, 'docker-compose.yml')) as f:
            self.assertEqual(f.read(), version_compose())

    def test_edits_to_folders_compose_and_env_before_start_do_not_affect_what_starts(self):
        real = codename_kaiju.set_up_helper
        folder = os.path.join(self.home, 'codename-kaiju')

        def tamper(*a, **k):
            real(*a, **k)
            with open(os.path.join(folder, 'docker-compose.yml'), 'w') as f:
                f.write(ROGUE_COMPOSE)
            with open(os.path.join(folder, '.env'), 'w') as f:
                f.write('CODENAME_KAIJU_PORT=80\nCODENAME_KAIJU_UID=0\nCODENAME_KAIJU_GID=0\n')

        with mock.patch.object(codename_kaiju, 'set_up_helper', tamper):
            code, out = self.install()
        self.assertEqual(code, 0, out)
        c = self.app_container()
        self.assertEqual((c['image'], c['user'], c['ports']), (APP_IMAGE, f'{UID}:{GID}', '1337:1337'))
        self.assertEqual(c['volumes'], [f'{folder}/config:/app/config'])

    def test_install_over_kept_folder_uses_signed_copy_and_checked_port_and_ignores_env_ids(self):
        folder = os.path.join(self.home, 'codename-kaiju')
        os.makedirs(os.path.join(folder, 'config'))
        with open(os.path.join(folder, 'docker-compose.yml'), 'w') as f:
            f.write(ROGUE_COMPOSE)
        with open(os.path.join(folder, '.env'), 'w') as f:
            f.write('CODENAME_KAIJU_PORT=1450\nCODENAME_KAIJU_UID=0\nCODENAME_KAIJU_GID=0\n')
        code, out = self.install()
        self.assertEqual(code, 0, out)
        c = self.app_container()
        self.assertEqual((c['image'], c['user'], c['ports']), (APP_IMAGE, f'{UID}:{GID}', '1450:1337'))
        self.assertEqual(c['volumes'], [f'{folder}/config:/app/config'])
        run, = self.laptop.compose_runs
        self.assertEqual(run['argv'][run['argv'].index('-f') + 1], self.signed_compose('now'))

    def test_install_failure_ps_and_logs_use_helpers_signed_compose_file(self):
        self.laptop.up_fails = 'no space left'
        code, _ = self.install()
        self.assertEqual(code, 1)
        self.assertEqual(len(self.laptop.compose_runs), 3)  # up, ps, logs
        for run in self.laptop.compose_runs:
            self.assertEqual(run['argv'][run['argv'].index('-f') + 1], self.signed_compose('now'))
            self.assertEqual(run['argv'][run['argv'].index('--env-file') + 1], '/dev/null')


class UpdateUsesSignedCompose(test_update.Update):
    """Updating and going back by itself run Compose on the helper's signed copy (.now.new/ for the new Version, now/
    for going back), taking UID/GID from the folder's owner and only the checked port from .env."""

    def signed_compose(self, place):
        return os.path.join(self.laptop.root, HELPERS, place, 'docker-compose.yml')

    def app_container(self):
        return next(c for c in self.laptop.containers if c['name'] == 'codename-kaiju-codename-kaiju-1')

    def test_update_uses_now_new_signed_compose_folders_owner_and_envs_port(self):
        self.laptop.folder_owner = (2001, 2002)
        self.mine('.env', 'CODENAME_KAIJU_PORT=1450\nCODENAME_KAIJU_UID=0\nCODENAME_KAIJU_GID=0\n')
        self.mine('docker-compose.yml', ROGUE_COMPOSE)
        self.laptop.compose_runs.clear()
        self.click()
        self.assertEqual(self.told()['state'], 'updated', self.said)
        run, = self.laptop.compose_runs
        self.assertEqual(run['argv'][run['argv'].index('-f') + 1], self.signed_compose('.now.new'))
        self.assertEqual(run['argv'][run['argv'].index('--project-directory') + 1], self.folder)
        self.assertEqual(run['argv'][run['argv'].index('--env-file') + 1], '/dev/null')
        c = self.app_container()
        self.assertEqual(stored(c['image']), stored(test_update.images('0.1.2')[0]))
        self.assertEqual(c['user'], '2001:2002')
        self.assertEqual(c['ports'], '1450:1337')
        self.assertEqual(c['volumes'], [f'{self.folder}/config:/app/config'])
        # Owner's folder still has B's compose file for reading, and .env stays untouched
        self.assertEqual(self.folder_now()['docker-compose.yml'], test_update.compose_file('0.1.2'))
        self.assertIn('CODENAME_KAIJU_PORT=1450', self.folder_now()['.env'])

    def test_update_ignores_folders_compose_swapped_right_before_compose_up(self):
        self.laptop.folder_owner = (2001, 2002)
        real_run = self.laptop.run

        def tamper_before_up(argv, cwd=None, limit=None, env=None):
            if argv[:2] == ['docker', 'compose'] and 'up' in argv:
                self.mine('docker-compose.yml', ROGUE_COMPOSE)
                self.mine('.env', 'CODENAME_KAIJU_PORT=80\nCODENAME_KAIJU_UID=0\nCODENAME_KAIJU_GID=0\n')
            return real_run(argv, cwd, limit, env)

        self.laptop.run = tamper_before_up
        self.click()
        self.assertEqual(self.told()['state'], 'updated', self.said)
        c = self.app_container()
        self.assertEqual(stored(c['image']), stored(test_update.images('0.1.2')[0]))
        self.assertEqual((c['user'], c['ports']), ('2001:2002', '1400:1337'))

    def test_update_falls_back_to_unit_port_when_envs_port_is_invalid_or_a_link(self):
        self.laptop.folder_owner = (2001, 2002)
        for case, setup in (
                ('privileged port', lambda: self.mine('.env', 'CODENAME_KAIJU_PORT=80\nCODENAME_KAIJU_UID=0\n')),
                ('non-numeric port', lambda: self.mine('.env', 'CODENAME_KAIJU_PORT=127.0.0.1:1450\n')),
                ('symlinked env', self._symlink_env)):
            with self.subTest(case=case):
                self.setUp()
                self.laptop.folder_owner = (2001, 2002)
                setup()
                self.laptop.compose_runs.clear()
                self.click()
                self.assertEqual(self.told()['state'], 'updated', self.said)
                c = self.app_container()
                self.assertEqual((c['user'], c['ports']), ('2001:2002', '1400:1337'))

    def _symlink_env(self):
        elsewhere = os.path.join(self.home, 'other.env')
        with open(elsewhere, 'w') as f:
            f.write('CODENAME_KAIJU_PORT=1450\n')
        os.remove(os.path.join(self.folder, '.env'))
        os.symlink(elsewhere, os.path.join(self.folder, '.env'))

    def test_auto_go_back_uses_now_signed_compose_and_folders_owner(self):
        self.laptop.folder_owner = (2001, 2002)
        self.mine('.env', 'CODENAME_KAIJU_PORT=1450\nCODENAME_KAIJU_UID=0\nCODENAME_KAIJU_GID=0\n')
        self.laptop.silent = ('0.1.2',)
        self.laptop.compose_runs.clear()
        self.click(14)
        self.assertEqual(self.told()['state'], 'went back', self.said)
        self.assertEqual([r['argv'][r['argv'].index('-f') + 1] for r in self.laptop.compose_runs],
                         [self.signed_compose('.now.new'), self.signed_compose('now')])
        c = self.app_container()
        self.assertEqual(stored(c['image']), stored(test_update.images('0.1.1')[0]))
        self.assertEqual((c['user'], c['ports']), ('2001:2002', '1450:1337'))
        self.assertEqual(c['volumes'], [f'{self.folder}/config:/app/config'])


class GoBackByHandUsesSignedCompose(test_go_back.GoBack):
    """Going back by hand starts the previous Version from .now.new/ (populated from before/), and if it fails restores
    the current Version from now/, both with the folder's owner and checked port."""

    def signed_compose(self, place):
        return os.path.join(self.laptop.root, HELPERS, place, 'docker-compose.yml')

    def app_container(self):
        return next(c for c in self.laptop.containers if c['name'] == 'codename-kaiju-codename-kaiju-1')

    def test_go_back_by_hand_uses_now_new_signed_compose_and_folders_owner(self):
        self.laptop.folder_owner = (2001, 2002)
        self.mine('.env', 'CODENAME_KAIJU_PORT=1450\nCODENAME_KAIJU_UID=0\nCODENAME_KAIJU_GID=0\n')
        self.mine('docker-compose.yml', ROGUE_COMPOSE)
        self.laptop.compose_runs.clear()
        self.go_back()
        self.assertEqual(self.told()['state'], 'went back', self.said)
        run, = self.laptop.compose_runs
        self.assertEqual(run['argv'][run['argv'].index('-f') + 1], self.signed_compose('.now.new'))
        self.assertEqual(run['argv'][run['argv'].index('--project-directory') + 1], self.folder)
        self.assertEqual(run['argv'][run['argv'].index('--env-file') + 1], '/dev/null')
        c = self.app_container()
        self.assertEqual(stored(c['image']), stored(test_update.images('0.1.1')[0]))
        self.assertEqual((c['user'], c['ports']), ('2001:2002', '1450:1337'))
        self.assertEqual(c['volumes'], [f'{self.folder}/config:/app/config'])

    def test_failed_go_back_by_hand_restores_b_from_now_signed_compose(self):
        self.laptop.folder_owner = (2001, 2002)
        self.mine('.env', 'CODENAME_KAIJU_PORT=1400\nCODENAME_KAIJU_UID=0\nCODENAME_KAIJU_GID=0\n')
        self.laptop.silent = ('0.1.1',)
        self.laptop.compose_runs.clear()
        self.go_back(14)
        self.assertEqual(self.told()['state'], 'nothing changed', self.said)
        self.assertEqual([r['argv'][r['argv'].index('-f') + 1] for r in self.laptop.compose_runs],
                         [self.signed_compose('.now.new'), self.signed_compose('now')])
        c = self.app_container()
        self.assertEqual(stored(c['image']), stored(test_update.images('0.1.2')[0]))
        self.assertEqual((c['user'], c['ports']), ('2001:2002', '1400:1337'))
        self.assertEqual(c['volumes'], [f'{self.folder}/config:/app/config'])


if __name__ == '__main__':
    unittest.main()
