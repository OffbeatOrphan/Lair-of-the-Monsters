// The real server (src/server.ts) with the Yamata Reactor as the Backend: a small program stands in for it
// (KAIJU_REACTOR_BIN), started and ended by the server as the real one is, and notes each thing it is asked. A copy of
// src/ gives the server a config folder of its own; it reaches nothing but this computer.
// Run: timeout 120 node --import tsx --test --test-force-exit tests/unit/kaiju-server.test.ts
import { after, test } from 'node:test';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import net, { type AddressInfo } from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { REPO_ROOT } from './redirect-config.ts';

const PROGRAM = `#!${process.execPath}
const fs = require('node:fs'), http = require('node:http');
const note = (what, body) => fs.appendFileSync(process.env.STANDIN_NOTES, JSON.stringify({ what, body }) + '\\n');
const answers = {
  '/v1/config': b => ({ providers: b.providers.length, connections: 7 }),
  '/v1/health': () => ({ configured: true, pool: { plan: 7, open: 0, busy: 0 }, providers: [], playing: false, copies: 0 }),
  '/v1/login-test': () => ({ ok: true }),
  '/v1/cache/clear': b => ({ scope: b.scope, freedBytes: 2097152 }),
};
http.createServer((req, res) => {
  let text = '';
  req.on('data', d => { text += d; }).on('end', () => {
    const body = text ? JSON.parse(text) : undefined;
    if (req.url === '/v1/notices') return res.writeHead(200).flushHeaders();
    note(req.url, body);
    const answer = answers[req.url];
    res.writeHead(answer ? 200 : 404).end(JSON.stringify(answer ? answer(body) : { error: 'not found' }));
  });
}).listen(process.argv[process.argv.indexOf('-socket') + 1], () => { note('started'); console.log('ready'); });
process.stdin.resume().on('end', () => { note('stdin closed'); process.exit(0); });
`;
const OFFLINE = `import dns from 'node:dns';
const lookup = dns.lookup;
dns.lookup = (host, ...rest) => (host === 'localhost' ? lookup(host, ...rest) : rest.at(-1)(Object.assign(new Error('offline'), { code: 'ENOTFOUND' })));`;

const app = fs.mkdtempSync(path.join(os.tmpdir(), 'ck-kaiju-server-'));
after(() => fs.rmSync(app, { recursive: true, force: true }));
fs.cpSync(path.join(REPO_ROOT, 'src'), path.join(app, 'src'), { recursive: true });
for (const f of ['package.json', 'tsconfig.json']) fs.copyFileSync(path.join(REPO_ROOT, f), path.join(app, f));
fs.symlinkSync(path.join(REPO_ROOT, 'node_modules'), path.join(app, 'node_modules'));
const at = (name: string) => path.join(app, name);
fs.writeFileSync(at('reactor.cjs'), PROGRAM, { mode: 0o755 });
fs.writeFileSync(at('offline.mjs'), OFFLINE);
fs.mkdirSync(at('config'));
const provider = { host: '127.0.0.1', port: 9, useTLS: false, username: 'someone', password: 'synthetic-word', connections: 7 };
fs.writeFileSync(at('config/config.json'), JSON.stringify({ indexers: [], healthChecks: { providers: [{ id: 'p', name: 'P', enabled: true, type: 'pool', ...provider }] } }));

const notes = () => (fs.existsSync(at('notes')) ? fs.readFileSync(at('notes'), 'utf8').trim().split('\n').map(l => JSON.parse(l) as { what: string; body?: any }) : []);
const asked = (what: string) => notes().filter(n => n.what === what).map(n => n.body);

test('server.ts runs the Yamata Reactor: start, start-up check, saves, both Clear buttons and the stop', { timeout: 90_000 }, async () => {
  const free = net.createServer().listen(0, '127.0.0.1');
  await new Promise(r => free.once('listening', r));
  const { port } = free.address() as AddressInfo;
  await new Promise(r => free.close(r));
  const clean = Object.fromEntries(Object.entries(process.env).filter(([k]) => !/^(INDEXER_|HEALTH_CHECK_|ALTMOUNT|KAIJU_|NODE_TEST_CONTEXT|NODE_OPTIONS|BASE_URL)/.test(k)));
  const server = spawn(process.execPath, ['--import', './offline.mjs', '--import', 'tsx', 'src/server.ts'], {
    cwd: app, stdio: ['ignore', 'pipe', 'pipe'],
    // The Go Distributor's program is there too, as in the image: running it would leave its own note.
    env: { ...clean, PORT: String(port), BACKEND_ID: 'kaiju', ALTMOUNT_BUILT_IN: 'true', KAIJU_REACTOR_BIN: at('reactor.cjs'), KAIJU_DISTRIBUTOR_BIN: at('reactor.cjs'), STANDIN_NOTES: at('notes') },
  });
  const ended = new Promise<number | null>(r => server.once('exit', r));
  let log = '';
  for (const out of [server.stdout, server.stderr]) out.on('data', d => { log += d; });
  const until = async (what: string, done: () => boolean) => {
    for (const end = Date.now() + 30_000; !done(); await new Promise(r => setTimeout(r, 50))) {
      if (Date.now() > end || server.exitCode !== null) assert.fail(`never happened: ${what}\n${log.slice(-3000)}`);
    }
  };
  let token = '';
  const api = async (method: string, url: string, body?: unknown) => {
    const r = await fetch(`http://127.0.0.1:${port}${url}`, { method, headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` }, body: body === undefined ? undefined : JSON.stringify(body) });
    const said = await r.json() as any;
    assert.equal(r.status, 200, `${method} ${url}: ${JSON.stringify(said)}`);
    return said;
  };
  try {
    await until('the server listens', () => /is running!/.test(log));
    // Its first try comes before the program is ready; a later one stands.
    await until('the start-up check reaches both', () => {
      const file = at('config/startup-check.json');
      const check = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf8')) : {};
      return check.altmount === 'reached' && check.provider === 'logged in';
    });
    assert.equal(asked('/v1/login-test').length, 1, 'the Reactor makes the login');
    assert.match(log, /Yamata Reactor reached/);
    assert.deepEqual(asked('/v1/config').map(c => c.providers[0].password), ['synthetic-word']);

    token = (await api('POST', '/api/auth/setup', { username: 'viewer', password: 'synthetic-password' })).token;
    await api('POST', '/api/usenet/provider', { ...provider, password: 'changed-word' });
    assert.equal(asked('/v1/config').at(-1).providers[0].password, 'changed-word', 'a saved provider reaches it');
    const tuning = await api('PUT', '/api/distributor-settings', { send_threshold: 200 });
    assert.equal(tuning.inUse, true);
    assert.equal(asked('/v1/config').at(-1).settings.send_threshold, 200, 'a saved number reaches it');
    const engine = await api('GET', '/api/usenet/altmount');
    assert.deepEqual([engine.ok, engine.backend, Object.values(engine.reactor ?? {}).includes(7)], [true, 'kaiju', true]);

    await api('POST', '/api/status/clear-history');
    assert.deepEqual(asked('/v1/cache/clear'), [], 'Clear history asks the Reactor nothing');
    assert.equal((await api('POST', '/api/status/clear-cache')).freedBytes, 2097152);
    assert.deepEqual(asked('/v1/cache/clear'), [{ scope: 'all' }]);
    assert.doesNotMatch(log, /AltMount/, 'AltMount is never set up');
  } finally {
    server.kill('SIGTERM');
    await ended;
  }
  assert.equal(notes().at(-1)?.what, 'stdin closed', 'it ends with the server');
  assert.equal(asked('started').length, 1, 'one program, once');
});
