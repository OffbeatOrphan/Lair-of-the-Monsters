// Session token algorithm checks: only HS256 tokens are issued and accepted.
// Redirects config/users.json writes to a temp folder so parallel unit tests stay isolated.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { after, mock, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import jwt from 'jsonwebtoken';

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const REAL_USERS_FILE = path.join(repoRoot, 'config', 'users.json');

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ck-auth-token-'));
const mapPath = (p: fs.PathLike): fs.PathLike => {
  const s = String(p);
  if (s === REAL_USERS_FILE || s.startsWith(`${REAL_USERS_FILE}.`)) return path.join(tmpDir, path.basename(s));
  return p;
};

const real = {
  existsSync: fs.existsSync,
  statSync: fs.statSync,
  readFileSync: fs.readFileSync,
  writeFileSync: fs.writeFileSync,
  rmSync: fs.rmSync,
  renameSync: fs.renameSync,
  unlinkSync: fs.unlinkSync,
};

mock.method(fs, 'existsSync', (p: fs.PathLike) => real.existsSync(mapPath(p)));
mock.method(fs, 'statSync', (p: fs.PathLike, ...rest: unknown[]) =>
  (real.statSync as (...a: unknown[]) => fs.Stats)(mapPath(p), ...rest));
mock.method(fs, 'readFileSync', (p: fs.PathLike, ...rest: unknown[]) =>
  (real.readFileSync as (...a: unknown[]) => unknown)(mapPath(p), ...rest));
mock.method(fs, 'writeFileSync', (p: fs.PathLike, data: unknown, ...rest: unknown[]) =>
  (real.writeFileSync as (...a: unknown[]) => void)(mapPath(p), data, ...rest));
mock.method(fs, 'rmSync', (p: fs.PathLike, ...rest: unknown[]) =>
  (real.rmSync as (...a: unknown[]) => void)(mapPath(p), ...rest));
mock.method(fs, 'renameSync', (from: fs.PathLike, to: fs.PathLike) =>
  real.renameSync(mapPath(from), mapPath(to)));
mock.method(fs, 'unlinkSync', (p: fs.PathLike) => real.unlinkSync(mapPath(p)));

const auth = await import('../../src/auth/auth.ts');
const { user } = await auth.createLogin('viewer', 'synthetic-password-1');
const { secret } = auth.markBasis();

after(() => {
  mock.restoreAll();
  fs.rmSync(tmpDir, { recursive: true, force: true });
});

test('generateToken signs with HS256 and verifyToken accepts a valid HS256 token', () => {
  const token = auth.generateToken(user, false);
  const header = JSON.parse(Buffer.from(token.split('.')[0], 'base64url').toString('utf8'));
  assert.equal(header.alg, 'HS256');
  assert.deepEqual(auth.verifyToken(token), {
    userId: user.id,
    username: user.username,
    shortPassword: false,
  });
});

test('verifyToken rejects tokens signed with algorithms other than HS256 (none, HS384, HS512)', () => {
  const payload = { userId: user.id, username: user.username, v: user.loginVersion ?? 0, short: false };

  const hs384 = jwt.sign(payload, secret, { algorithm: 'HS384', expiresIn: '30d' });
  const hs512 = jwt.sign(payload, secret, { algorithm: 'HS512', expiresIn: '30d' });
  const noneHeader = Buffer.from(JSON.stringify({ alg: 'none', typ: 'JWT' })).toString('base64url');
  const noneBody = Buffer.from(JSON.stringify(payload)).toString('base64url');
  const algNone = `${noneHeader}.${noneBody}.`;

  assert.equal(auth.verifyToken(hs384), null, 'HS384 token must be rejected');
  assert.equal(auth.verifyToken(hs512), null, 'HS512 token must be rejected');
  assert.equal(auth.verifyToken(algNone), null, 'alg: none token must be rejected');
});
