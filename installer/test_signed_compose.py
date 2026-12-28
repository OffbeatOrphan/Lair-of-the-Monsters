"""Tests that the helper starts Codename: Kaiju from its own signed compose file, with the folder's owner and a checked
port from .env, across installing, updating, going back and repairing, on the stand-in computer.
    python3 -I -m unittest discover -s installer -p 'test_signed_compose.py'
"""
import contextlib
import io
import os
import unittest

import codename_kaiju
from test_install import Install, values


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


if __name__ == '__main__':
    unittest.main()
