// Signing in: wrong answers wait longer and longer, counted for each device by itself, and nobody is ever locked out. A
// sign-in lasts 30 days from when the settings were last opened. A new password has 10 characters; a shorter one from an
// older Version, which the suite's copy starts with, works.
// The real Codename: Kaiju server (ui-world/world.mjs) over HTTP, its clock moved on by the suite (ui-world/clock.mjs); a
// device is an address on loopback, 127.0.0.2 and on. The pages' side is ui-login.mjs and ui-account.mjs.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import bcrypt from 'bcryptjs';
import jwt from 'jsonwebtoken';
import { createUiWorld, UI_WORLD_BOUNDARIES } from './ui-world/world.mjs';

const root = process.env.A4_APP_ROOT, output = process.env.INTEGRATION_RESULTS;
assert.ok(root && output && fs.existsSync(root + '/../app-import.started'));
assert.match(root, /codename-kaiju-a4-[^/]+\/positive\/work$/);
assert.deepEqual(Object.keys(os.networkInterfaces()), ['lo']);
const report = { id: 'INT-SIGN-IN-001', boundaries: [...UI_WORLD_BOUNDARIES.slice(0, 2), 'A browser on each of several devices: plain HTTP requests',
  'The server\'s clocks, moved on by the suite'], results: [] };
const check = async (id, fn) => {
  try {
    await fn();
    report.results.push({ id, status: 'pass' });
  } catch (e) {
    report.results.push({ id, status: 'fail', error: String(e?.stack || e).slice(0, 3000) });
  }
};

const CLOCK = root + '/clock', USERS = root + '/config/users.json';
const SECOND = 1000, DAY = 24 * 3600 * SECOND;
let ahead = 0;
/** Time goes by for the server. */
const pass = async (ms) => {
  ahead += ms;
  fs.writeFileSync(CLOCK, String(ahead));
  await new Promise((r) => setTimeout(r, 40));
};

let world;
try {
  const user = { username: 'viewer', password: 'four', token: '' };
  fs.mkdirSync(root + '/config', { recursive: true });
  fs.writeFileSync(USERS, JSON.stringify({ jwtSecret: 'synthetic-jwt-secret', signIn: true, deviceProfiles: true, users: [{ id: 'synthetic-user',
    username: user.username, passwordHash: bcrypt.hashSync(user.password, 10), createdAt: '2026-11-01T00:00:00.000Z',
    manifests: [{ id: '11111111-1111-4111-8111-111111111111', name: 'King of the Kaiju', createdAt: '2026-11-01T00:00:00.000Z' }] }] }));
  world = await createUiWorld({ root, env: { NODE_OPTIONS: `--import ${root}/ui-world/clock.mjs`, KAIJU_TEST_CLOCK: CLOCK } });
  const { base } = world;
  /** One request from the device at `from`. */
  const call = (from, method, path, body, { token, headers = {} } = {}) => new Promise((resolve, reject) => {
    const r = http.request(base + path, { method, localAddress: from, agent: false,
      headers: { ...(body ? { 'Content-Type': 'application/json' } : {}), ...(token ? { Authorization: `Bearer ${token}` } : {}), ...headers } }, (res) => {
      let text = '';
      res.on('data', (d) => { text += d; });
      res.on('end', () => { let json = null; try { json = JSON.parse(text); } catch { /* not JSON */ } resolve({ status: res.statusCode, headers: res.headers, text, json }); });
    });
    r.on('error', reject);
    r.end(body && JSON.stringify(body));
  });
  const login = (from, password, more) => call(from, 'POST', '/api/auth/login', { username: user.username, password }, more);
  const recover = (from, kind, value) => call(from, 'POST', '/api/auth/recovery', { proof: { kind, value } });
  const change = (from, currentPassword) => call(from, 'POST', '/api/account/login', { username: user.username, currentPassword }, { token: user.token });
  const statuses = (answers) => answers.map((r) => r.status);

  const me = '127.0.0.20';
  const status = async (token) => (await call(me, 'GET', '/api/auth/status', null, { token })).json;
  const reads = async (token) => (await call(me, 'GET', '/api/config', null, { token })).status;

  await check('a shorter password from before still signs in, with a reminder until a longer one is set', async () => {
    const signed = await login(me, user.password);
    assert.equal(signed.status, 200, signed.text);
    user.token = signed.json.token;
    const opened = await status(signed.json.token);
    assert.deepEqual([signed.json.shortPassword, opened.shortPassword], [true, true]);
    assert.equal((await status(opened.token)).shortPassword, true, 'still said after a renewal');
    // Only the name changed: the password is as short as it was.
    const named = await call(me, 'POST', '/api/account/login', { username: 'renamed', currentPassword: user.password }, { token: opened.token });
    assert.deepEqual([named.status, named.json.shortPassword], [200, true], named.text);
    const longer = await call(me, 'POST', '/api/account/login', { username: 'renamed', currentPassword: user.password, newPassword: '1234567890' }, { token: named.json.token });
    assert.deepEqual([longer.status, longer.json.shortPassword], [200, false], longer.text);
    assert.equal((await status(longer.json.token)).shortPassword, false);
    Object.assign(user, { username: 'renamed', password: '1234567890', token: longer.json.token });
  });

  await check('five wrong tries are free; then the answer says how many seconds are left, and the right password waits too', async () => {
    const tries = [];
    for (let i = 0; i < 5; i++) tries.push(await login('127.0.0.2', 'wrong'));
    assert.deepEqual(statuses(tries), [401, 401, 401, 401, 401]);
    assert.deepEqual(tries.map((r) => r.json.wait), [undefined, undefined, undefined, undefined, 1], 'the fifth says a wait begins');
    const early = await login('127.0.0.2', user.password);
    assert.equal(early.status, 429);
    assert.deepEqual([early.json, early.headers['retry-after']], [{ error: 'Too many wrong tries. Try again in 1 second.', wait: 1 }, '1']);
    assert.equal((await login('127.0.0.3', user.password)).status, 200, 'another device signs in at once');
    assert.equal((await call('127.0.0.2', 'GET', '/api/config', null, { token: user.token })).status, 200, 'a browser signed in there is not slowed');
  });

  await check('each wrong answer doubles the wait, to one minute and no more; then the right password signs in and the count begins again', async () => {
    const waits = [];
    let wait = 1;
    for (let i = 0; i < 9; i++) {
      await pass(wait * SECOND - 500);
      assert.equal((await login('127.0.0.2', 'wrong')).status, 429, `still waiting out ${wait} s`);
      await pass(500);
      const r = await login('127.0.0.2', 'wrong');
      assert.equal(r.status, 401, r.text);
      waits.push(wait = r.json.wait);
    }
    assert.deepEqual(waits, [2, 4, 8, 16, 32, 60, 60, 60, 60]);
    assert.equal((await login('127.0.0.2', 'wrong')).json.error, 'Too many wrong tries. Try again in 60 seconds.');
    await pass(60 * SECOND);
    assert.equal((await login('127.0.0.2', user.password)).status, 200);
    const again = [];
    for (let i = 0; i < 5; i++) again.push(await login('127.0.0.2', 'wrong'));
    assert.deepEqual([statuses(again), again[4].json.wait], [[401, 401, 401, 401, 401], 1]);
  });

  await check('what a request says about where it comes from changes nothing: no fresh tries, and nobody else is made to wait', async () => {
    const claims = (n) => ({ headers: { 'X-Forwarded-For': `127.0.1.${n}`, 'X-Real-IP': `127.0.1.${n}`, Forwarded: `for=127.0.1.${n}` } });
    const tries = [];
    for (let i = 1; i <= 6; i++) tries.push(await login('127.0.0.4', 'wrong', claims(i)));
    assert.deepEqual(statuses(tries), [401, 401, 401, 401, 401, 429]);
    for (let i = 0; i < 6; i++) await login('127.0.0.5', 'wrong', claims(99));
    assert.equal((await login('127.0.1.99', user.password)).status, 200);
  });

  await check('many tries at once are no way round it', async () => {
    const tries = await Promise.all(Array.from({ length: 20 }, () => login('127.0.0.6', 'wrong')));
    assert.equal(tries.filter((r) => r.status === 401).length, 5);
    assert.equal(tries.filter((r) => r.status === 429).length, 15);
  });

  await check('signing in, "Forgot your login?" and the current password on Account share one count; a right answer in any clears it', async () => {
    const at = '127.0.0.7', provider = world.savedProviders()[0].password;
    const tries = [await login(at, 'wrong'), await recover(at, 'recovery-key', 'WRONG'), await recover(at, 'provider-password', 'wrong'),
      await change(at, 'wrong'), await change(at, 'wrong')];
    assert.deepEqual(statuses(tries), [401, 403, 403, 403, 403]);
    assert.equal(tries[4].json.wait, 1);
    for (const [r, field] of [[await login(at, user.password)], [await recover(at, 'provider-password', provider), 'proof'], [await change(at, user.password), 'currentPassword']]) {
      assert.deepEqual([r.status, r.json.wait, r.json.field], [429, 1, field], r.text);
    }
    assert.equal((await change('127.0.0.8', 'wrong')).json.wait, undefined);
    await pass(1 * SECOND);
    assert.equal((await recover(at, 'provider-password', provider)).status, 200);
    assert.equal((await login(at, 'wrong')).json.wait, undefined, 'the count began again');
  });

  await check('asking with a code when none waits is no guess', async () => {
    for (let i = 0; i < 7; i++) assert.equal((await recover('127.0.0.9', 'code', 'WRONG')).status, 403);
    assert.equal((await call('127.0.0.9', 'POST', '/api/auth/recovery/code', {})).status, 200);
    const tries = [];
    for (let i = 0; i < 6; i++) tries.push(await recover('127.0.0.9', 'code', 'WRONG'));
    assert.deepEqual(statuses(tries), [403, 403, 403, 403, 403, 429]);
  });

  await check('a sign-in lasts 30 days from when the settings were last opened', async () => {
    const { token } = (await login(me, user.password)).json;
    await pass(29 * DAY);
    const opened = await status(token);
    assert.equal(opened.status, 'authenticated');
    await pass(2 * DAY);
    assert.deepEqual([await reads(token), (await status(token)).status], [401, 'login_required'], 'the first one ran out');
    assert.equal(await reads(opened.token), 200, 'the one given when the settings were opened goes on');
    await pass(29 * DAY);
    assert.equal(await reads(opened.token), 401, 'not opened for 30 days');
  });

  await check('a changed login ends every sign-in, a renewed one too', async () => {
    const { token } = await status((await login(me, user.password)).json.token);
    assert.equal(await reads(token), 200);
    const r = await call(me, 'POST', '/api/account/login', { username: user.username, currentPassword: user.password, newPassword: 'synthetic-password-2' }, { token });
    assert.equal(r.status, 200, r.text);
    Object.assign(user, { password: 'synthetic-password-2', token: r.json.token });
    assert.deepEqual([await reads(token), (await status(token)).status, await reads(user.token)], [401, 'login_required', 200]);
  });

  await check('a sign-in is taken from its header, never from the address asked', async () => {
    assert.equal((await call(me, 'GET', `/api/config?token=${user.token}`)).status, 401);
    assert.equal(await reads(user.token), 200);
  });

  await check('a new password has at least 10 characters wherever one is set', async () => {
    const says = { error: 'Use at least 10 characters.' };
    const r = await call(me, 'POST', '/api/account/login', { username: user.username, currentPassword: user.password, newPassword: '123456789' }, { token: user.token });
    assert.deepEqual([r.status, r.json], [400, { field: 'newPassword', ...says }]);
    const proof = { kind: 'provider-password', value: world.savedProviders()[0].password };
    const reset = await call(me, 'POST', '/api/auth/recovery', { proof, login: { username: user.username, password: '123456789' } });
    assert.deepEqual([reset.status, reset.json], [400, { field: 'password', ...says }]);
    assert.equal((await login(me, user.password)).status, 200, 'nothing changed');
  });

  await check('a sign-in an older Version gave goes on until its own end and is not renewed: the next one tells the password\'s length', async () => {
    const data = JSON.parse(fs.readFileSync(USERS, 'utf8')), u = data.users[0];
    const old = jwt.sign({ userId: u.id, username: u.username, v: u.loginVersion, iat: Math.floor((Date.now() + ahead) / 1000) }, data.jwtSecret, { expiresIn: '7d' });
    const opened = await status(old);
    assert.deepEqual([opened.status, opened.token, opened.shortPassword], ['authenticated', undefined, undefined]);
    assert.equal(await reads(old), 200);
  });

  report.status = report.results.every((r) => r.status === 'pass') ? 'pass' : 'fail';
} catch (e) {
  Object.assign(report, { status: 'fail', error: String(e?.stack || e) });
} finally {
  await world?.stop();
}
if (report.status !== 'pass') report.server_output ??= world?.log().slice(-4000);
fs.writeFileSync(output, JSON.stringify(report, null, 2));
console.log('INTEGRATION RESULT', JSON.stringify(report));
process.exit(report.status === 'pass' ? 0 : 1);
