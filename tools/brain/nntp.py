"""NNTP access for the Brain tools: the Usenet provider from the test copy's settings, read-only commands only.

The provider is the first switched-on main (not backup) provider with an address in `<test folder>/config/config.json`
(`healthChecks.providers`, matching `appProvider` in `src/config/providerCrud.ts`), falling back to
`<test folder>/altmount-kf/config/config.yaml` while the AltMount test copy is still there (#1415). The test folder is
`TEST_DIR` when set, else `common.DEFAULT_TEST_DIR` (#284). Its login is read by the program and never printed.

Usage (confirm one login without printing it):
    python3 -I tools/brain/nntp.py check [--test-dir DIR]
"""
import argparse
import json
import os
import socket
import ssl
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import common  # noqa: E402
import yenc  # noqa: E402

APP_CONFIG = os.path.join('config', 'config.json')
ALTMOUNT_CONFIG = os.path.join('altmount-kf', 'config', 'config.yaml')
NNTPS_PORT = 563
START_BYTES = 16  # Usenet.start: enough for a RAR signature (8 bytes) and the header size after it


def _test_dir(test_dir=None):
    return os.path.expanduser(test_dir or os.environ.get('TEST_DIR') or common.DEFAULT_TEST_DIR)


def config_path(test_dir=None):
    return os.path.join(_test_dir(test_dir), APP_CONFIG)


def altmount_config_path(test_dir=None):
    return os.path.join(_test_dir(test_dir), ALTMOUNT_CONFIG)


def _port(raw):
    if isinstance(raw, bool) or raw is None or raw == '':
        return NNTPS_PORT
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return NNTPS_PORT
    return n if 1 <= n <= 65535 else NNTPS_PORT


def _app_provider(path):
    """(login, missing, why) from Codename: Kaiju's config.json; login is (host, port, user, password) or None."""
    try:
        with open(path) as f:
            data = json.load(f)
    except FileNotFoundError:
        return None, True, f'{path} is missing'
    except OSError:
        return None, False, f'{path} could not be read'
    except ValueError:
        return None, False, f'{path} is not valid JSON'
    if not isinstance(data, dict):
        return None, False, f'{path} is not a JSON object'
    hc = data.get('healthChecks')
    providers = hc.get('providers') if isinstance(hc, dict) else None
    if isinstance(providers, list):
        for p in providers:
            if not isinstance(p, dict):
                continue
            host = p.get('host')
            if p.get('enabled') is True and p.get('type') != 'backup' and isinstance(host, str) and host.strip():
                user = p.get('username')
                pw = p.get('password')
                return (
                    host.strip(),
                    _port(p.get('port')),
                    user if isinstance(user, str) else '',
                    pw if isinstance(pw, str) else '',
                ), False, None
    return None, False, f'{path} names no enabled main provider'


def _providers(text):
    """The `providers:` list of AltMount's config.yaml as [{key: value}] (plain values only)."""
    out, inside, indent = [], False, None
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith('#'):
            continue
        here = len(raw) - len(raw.lstrip())
        line = raw.strip()
        if here == 0:
            inside = line == 'providers:'
            continue
        if not inside:
            continue
        if line.startswith('- '):
            if indent is None or here <= indent:
                indent = here
                out.append({})
            line = line[2:].strip()
        if not out:
            continue
        key, sep, value = line.partition(':')
        if sep and value.strip():
            out[-1][key.strip()] = value.strip().strip('"\'')
    return out


def _altmount_provider(path):
    """(login, missing, why) from AltMount's config.yaml; login is (host, port, user, password) or None."""
    try:
        with open(path) as f:
            text = f.read()
    except FileNotFoundError:
        return None, True, f'{path} is missing'
    except (OSError, ValueError):
        return None, False, f'{path} could not be read'
    for p in _providers(text):
        host = (p.get('host') or '').strip()
        if p.get('enabled', 'true').lower() == 'true' and p.get('is_backup_provider', 'false').lower() != 'true' and host:
            return (host, _port(p.get('port')), p.get('username', ''), p.get('password', '')), False, None
    return None, False, f'{path} names no enabled main provider'


def _resolve_provider(config=None, test_dir=None):
    """((host, port, user, password), source_label) from the test copy's settings, else AltMount's fallback."""
    if config is not None:
        reader = _altmount_provider if config.endswith(('.yaml', '.yml')) else _app_provider
        login, missing, why = reader(config)
        if login is not None:
            return login, config
        if missing:
            raise FileNotFoundError(f'no Usenet provider login: {why}') from None
        raise ValueError(f'no Usenet provider login: {why}') from None
    app_path, alt_path = config_path(test_dir), altmount_config_path(test_dir)
    login, app_missing, app_why = _app_provider(app_path)
    if login is not None:
        return login, APP_CONFIG
    login, alt_missing, alt_why = _altmount_provider(alt_path)
    if login is not None:
        return login, ALTMOUNT_CONFIG
    msg = f'no Usenet provider login: {app_why}; {alt_why}'
    if app_missing and alt_missing:
        raise FileNotFoundError(msg) from None
    raise ValueError(msg) from None


def provider(config=None, test_dir=None):
    """(host, port, user, password) of the first enabled main provider with an address in the test copy's
    config/config.json, falling back to altmount-kf/config/config.yaml."""
    return _resolve_provider(config=config, test_dir=test_dir)[0]


class Conn:
    def __init__(self, host, port, user, pw):
        self.s = ssl.create_default_context().wrap_socket(socket.create_connection((host, port), timeout=30), server_hostname=host)
        self.f = self.s.makefile('rb')
        self.line()
        assert self.cmd(f'AUTHINFO USER {user}').startswith('381')
        assert self.cmd(f'AUTHINFO PASS {pw}').startswith('281'), 'auth failed'

    def line(self):
        return self.f.readline().decode('latin-1').strip()

    def cmd(self, c):
        self.s.sendall((c + '\r\n').encode())
        return self.line()



class Usenet:
    """The live Clues' one read-only connection to the provider (#284), opened at the first command and closed by
    `close`: STAT (pipelined) and BODY only. A body is checked in memory (`body`: yenc.check) or its first bytes taken
    (`start`), and dropped; nothing is saved."""
    WINDOW = 100  # STATs sent before their answers are read (RFC 3977 3.5 pipelining)

    def __init__(self, login=None, connect=None):
        self._login, self._connect, self._conn = login, connect or Conn, None
        self.connections = 0

    def _c(self):
        if self._conn is None:
            self._conn = self._connect(*(self._login or provider()))
            self.connections += 1
        return self._conn

    def stat(self, mids):
        """The answer code to `STAT <mid>` for each message-id, in order (0 for an answer with no code)."""
        out = []
        for i in range(0, len(mids), self.WINDOW):
            window = mids[i:i + self.WINDOW]
            c = self._c()
            c.s.sendall(''.join(f'STAT <{m}>\r\n' for m in window).encode())
            for _ in window:
                line = c.line()
                out.append(int(line[:3]) if line[:3].isdigit() else 0)
        return out

    def _body_lines(self, mid):
        """(answer code, the body's lines dot-unstuffed, whether it ended with its '.' line) of `BODY <mid>`."""
        c = self._c()
        c.s.sendall(f'BODY <{mid}>\r\n'.encode())
        status = c.line()
        code = int(status[:3]) if status[:3].isdigit() else 0
        if code != 222:
            return code, [], True
        lines = []
        while True:
            ln = c.f.readline()
            if not ln:
                return code, lines, False
            ln = ln.rstrip(b'\r\n')
            if ln == b'.':
                return code, lines, True
            lines.append(ln[1:] if ln.startswith(b'..') else ln)

    def body(self, mid):
        """{'code', 'intact', 'why', 'size', 'want_size', 'crc', 'want_crc'} for `BODY <mid>`: the body yEnc-checked, not kept."""
        code, lines, ended = self._body_lines(mid)
        if code != 222:
            return {'code': code}
        if not ended:
            return dict(yenc.check(lines), code=code, intact=False, why='the connection ended inside the body')
        return dict(yenc.check(lines), code=code)

    def start(self, mid, n=START_BYTES):
        """{'code', 'begin', 'head'} for `BODY <mid>`: the byte of its file the article begins at (its =ypart begin, 1 for a
        one-part file) and its first `n` decoded bytes as hex; the rest is dropped (#287: does a RAR volume start with
        its signature)."""
        code, lines, _ = self._body_lines(mid)
        if code != 222:
            return {'code': code}
        part = yenc.fields(lines, b'=ypart ') or {}
        begin = int(part['begin']) if part.get('begin', '').isdigit() else 1
        head = b''
        for ln in lines:  # the first data lines only: one holds 128 bytes or so
            head += yenc.decode([ln])
            if len(head) >= n:
                break
        return {'code': code, 'begin': begin, 'head': head[:n].hex()}

    def close(self):
        if self._conn is not None:
            try:
                self._conn.cmd('QUIT')
            except OSError:
                pass
            self._conn.s.close()
            self._conn = None


def main(argv=None):
    ap = argparse.ArgumentParser(description='Confirm one Usenet login without printing any login value.')
    ap.add_argument('cmd', choices=['check'])
    ap.add_argument('--test-dir', default=None)
    args = ap.parse_args(argv)
    try:
        login, source = _resolve_provider(test_dir=args.test_dir)
    except (FileNotFoundError, ValueError) as e:
        print(str(e), file=sys.stderr)
        return 1
    try:
        c = Conn(*login)
    except AssertionError:
        print(f'Usenet login failed ({source}): auth failed', file=sys.stderr)
        return 1
    except OSError as e:
        print(f'Usenet login failed ({source}): connection error ({type(e).__name__})', file=sys.stderr)
        return 1
    try:
        c.cmd('QUIT')
    except OSError:
        pass
    finally:
        c.s.close()
    print(f'Usenet login ok ({source})')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
