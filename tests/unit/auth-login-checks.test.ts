// Login and password checks through the auth module and routes.
// Redirects config/users.json writes to a temp folder so parallel unit tests stay isolated.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { after, mock, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import bcrypt from 'bcryptjs';
import express from 'express';

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const REAL_USERS_FILE = path.join(repoRoot, 'config', 'users.json');

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ck-auth-login-'));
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
const { createAuthRoutes } = await import('../../src/routes/auth.ts');

const { user } = await auth.createLogin('viewer', 'synthetic-password-1');

const app = express();
app.use(express.json());
app.use('/api', createAuthRoutes({
  hasAnyUsers: auth.hasAnyUsers,
  createUser: auth.createUser,
  authenticateUser: auth.authenticateUser,
  generateToken: auth.generateToken,
  verifyToken: auth.verifyToken,
  getUserById: auth.getUserById,
}));

const server = http.createServer(app);
await new Promise<void>(resolve => server.listen(0, '127.0.0.1', resolve));
const port = (server.address() as { port: number }).port;

after(async () => {
  await new Promise<void>(resolve => server.close(() => resolve()));
  mock.restoreAll();
  fs.rmSync(tmpDir, { recursive: true, force: true });
});

async function postJson(route: string, body: unknown): Promise<{ status: number; json: any }> {
  const res = await fetch(`http://127.0.0.1:${port}${route}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  return { status: res.status, json: await res.json() };
}

test('authenticateUser runs a cost-10 bcrypt compare for unknown usernames as well as wrong passwords', async () => {
  const compareSpy = mock.method(bcrypt, 'compare');
  try {
    const missing = await auth.authenticateUser('no-such-user', 'wrong-password-1');
    assert.equal(missing, null);
    assert.equal(compareSpy.mock.callCount(), 1, 'unknown username still runs bcrypt.compare');
    assert.match(String(compareSpy.mock.calls[0].arguments[1]), /^\$2[aby]\$10\$/);

    const wrong = await auth.authenticateUser(user.username, 'wrong-password-1');
    assert.equal(wrong, null);
    assert.equal(compareSpy.mock.callCount(), 2, 'wrong password runs bcrypt.compare');
    assert.match(String(compareSpy.mock.calls[1].arguments[1]), /^\$2[aby]\$10\$/);

    const ok = await auth.authenticateUser(user.username, 'synthetic-password-1');
    assert.equal(ok?.id, user.id);
  } finally {
    compareSpy.mock.restore();
  }
});

test('POST /api/auth/login returns identical status and error wording for unknown username and wrong password', async () => {
  const missing = await postJson('/api/auth/login', { username: 'no-such-user', password: 'wrong-password-1' });
  const wrong = await postJson('/api/auth/login', { username: user.username, password: 'wrong-password-1' });
  assert.equal(missing.status, 401);
  assert.equal(wrong.status, 401);
  assert.deepEqual(missing.json, wrong.json);
  assert.equal(missing.json.error, 'Invalid username or password');

  const nonString = await postJson('/api/auth/login', { username: 123, password: 'wrong-password-1' });
  assert.equal(nonString.status, 400);
  assert.equal(nonString.json.error, 'Username and password are required');
});
