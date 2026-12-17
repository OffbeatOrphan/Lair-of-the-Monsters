import { test, after, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { config, configData, CONFIG_FILE } from '../../src/config/index.ts';
import { createDistributor, type Distributor, type DistributorNotice } from '../../src/distributor/index.ts';
import type { UsenetProvider } from '../../src/types.ts';
import { captureLogs } from './capture-logs.ts';

/**
 * Stand-in script run as the `kaiju-distributor` child process. Speaks the same flags, stdout `ready`, stderr logs,
 * stdin-close shutdown, and unix-socket HTTP API, while coordinating over a private unix control socket so tests wait
 * on real events instead of sleeping.
 */
const STANDIN_SCRIPT = `#!/usr/bin/env node
const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');

const argv = process.argv.slice(2);
function flag(name) {
  const i = argv.indexOf(name);
  return i >= 0 ? argv[i + 1] : '';
}
const socketPath = flag('-socket');
const ctrlPath = process.env.STANDIN_CTRL_SOCK;

const ctrl = net.createConnection(ctrlPath);
function send(msg) {
  if (!ctrl.destroyed) ctrl.write(JSON.stringify(msg) + '\\n');
}

let noticeRes = null;
const activeChecks = new Map();
let nextReqId = 1;
const pendingReplies = new Map();

function readBody(req) {
  return new Promise(resolve => {
    const chunks = [];
    req.on('data', c => chunks.push(c));
    req.on('end', () => resolve(Buffer.concat(chunks).toString('utf8')));
  });
}

const server = http.createServer(async (req, res) => {
  const url = req.url || '/';
  const method = req.method || 'GET';

  if (method === 'GET' && url === '/v1/notices') {
    res.writeHead(200, { 'Content-Type': 'application/x-ndjson' });
    res.flushHeaders();
    noticeRes = res;
    res.on('close', () => {
      if (noticeRes === res) noticeRes = null;
      send({ kind: 'notices_closed' });
    });
    send({ kind: 'notices_open' });
    return;
  }

  const raw = await readBody(req);
  let json = null;
  try { json = raw ? JSON.parse(raw) : null; } catch {}

  if (method === 'POST' && url === '/v1/copies') {
    const reqId = String(nextReqId++);
    activeChecks.set(reqId, res);
    res.on('close', () => {
      if (!res.writableEnded && activeChecks.delete(reqId)) {
        send({ kind: 'check_closed', reqId, copyId: json && json.id });
      }
    });
    send({ kind: 'check_request', reqId, body: json });
    return;
  }

  const reqId = String(nextReqId++);
  pendingReplies.set(reqId, res);
  send({ kind: 'http_request', reqId, method, url, body: json });
});

let buf = '';
ctrl.on('data', chunk => {
  buf += chunk.toString('utf8');
  let nl;
  while ((nl = buf.indexOf('\\n')) !== -1) {
    const line = buf.slice(0, nl);
    buf = buf.slice(nl + 1);
    if (!line) continue;
    handleCmd(JSON.parse(line));
  }
});

function handleCmd(cmd) {
  if (cmd.cmd === 'reply') {
    const res = pendingReplies.get(cmd.reqId);
    pendingReplies.delete(cmd.reqId);
    if (!res || res.destroyed) return;
    if (cmd.hang) return;
    const status = cmd.status ?? 204;
    if (cmd.body !== undefined) {
      const payload = typeof cmd.body === 'string' ? cmd.body : JSON.stringify(cmd.body);
      res.writeHead(status, { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(payload) });
      res.end(payload);
    } else {
      res.writeHead(status);
      res.end();
    }
    return;
  }
  if (cmd.cmd === 'check_head') {
    const res = activeChecks.get(cmd.reqId);
    if (!res || res.destroyed) return;
    res.writeHead(cmd.status ?? 200, { 'Content-Type': 'application/x-ndjson' });
    res.flushHeaders();
    if (cmd.body !== undefined) {
      res.end(typeof cmd.body === 'string' ? cmd.body : JSON.stringify(cmd.body));
      activeChecks.delete(cmd.reqId);
    }
    return;
  }
  if (cmd.cmd === 'check_write') {
    const res = activeChecks.get(cmd.reqId);
    if (!res || res.destroyed) return;
    res.write(cmd.chunk);
    return;
  }
  if (cmd.cmd === 'check_end') {
    const res = activeChecks.get(cmd.reqId);
    activeChecks.delete(cmd.reqId);
    if (!res || res.destroyed) return;
    res.end(cmd.chunk || '');
    return;
  }
  if (cmd.cmd === 'notice_write') {
    if (noticeRes && !noticeRes.destroyed) noticeRes.write(cmd.chunk);
    return;
  }
  if (cmd.cmd === 'stderr') {
    process.stderr.write(cmd.text);
    return;
  }
  if (cmd.cmd === 'crash') {
    process.exit(cmd.code ?? 1);
    return;
  }
}

server.listen(socketPath, () => {
  send({ kind: 'started', pid: process.pid, argv, socketPath });
  // Split "ready\\n" across two writes to prove stdout line buffering works.
  process.stdout.write('rea');
  setImmediate(() => process.stdout.write('dy\\n'));
});

process.stdin.resume();
process.stdin.on('end', () => {
  send({ kind: 'stdin_closed', pid: process.pid });
  server.close(() => {
    ctrl.end(() => process.exit(0));
  });
});
`;

interface StandInMsg {
  kind: string;
  [key: string]: unknown;
}

interface ChildConn {
  socket: net.Socket;
  send(cmd: Record<string, unknown>): void;
}

class StandInHarness {
  readonly dir: string;
  readonly binPath: string;
  readonly ctrlPath: string;
  private server: net.Server;
  private children: ChildConn[] = [];
  private queue: Array<{ conn: ChildConn; msg: StandInMsg }> = [];
  private waiters: Array<{
    pred: (entry: { conn: ChildConn; msg: StandInMsg }) => boolean;
    resolve: (entry: { conn: ChildConn; msg: StandInMsg }) => void;
  }> = [];
  /** Optional auto-responder for PUT /v1/config or other HTTP requests. */
  httpAutoReply: ((conn: ChildConn, msg: StandInMsg) => boolean) | null = null;

  private constructor(dir: string, binPath: string, ctrlPath: string, server: net.Server) {
    this.dir = dir;
    this.binPath = binPath;
    this.ctrlPath = ctrlPath;
    this.server = server;
  }

  static async create(): Promise<StandInHarness> {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'dist-test-harness-'));
    const binPath = path.join(dir, 'kaiju-distributor');
    const ctrlPath = path.join(dir, 'ctrl.sock');
    fs.writeFileSync(binPath, STANDIN_SCRIPT, { mode: 0o755 });

    const server = net.createServer();
    const harness = new StandInHarness(dir, binPath, ctrlPath, server);

    server.on('connection', socket => {
      const conn: ChildConn = {
        socket,
        send(cmd) {
          if (!socket.destroyed) socket.write(JSON.stringify(cmd) + '\n');
        },
      };
      harness.children.push(conn);
      let buf = '';
      socket.on('data', chunk => {
        buf += chunk.toString('utf8');
        let nl: number;
        while ((nl = buf.indexOf('\n')) !== -1) {
          const line = buf.slice(0, nl);
          buf = buf.slice(nl + 1);
          if (!line) continue;
          const msg = JSON.parse(line) as StandInMsg;
          harness.dispatch(conn, msg);
        }
      });
    });

    await new Promise<void>(resolve => server.listen(ctrlPath, resolve));
    return harness;
  }

  private dispatch(conn: ChildConn, msg: StandInMsg): void {
    if (msg.kind === 'http_request' && this.httpAutoReply?.(conn, msg)) {
      // Still deliver the event to waiters so tests can assert on it.
    }
    const idx = this.waiters.findIndex(w => w.pred({ conn, msg }));
    if (idx >= 0) {
      const [w] = this.waiters.splice(idx, 1);
      w.resolve({ conn, msg });
    } else {
      this.queue.push({ conn, msg });
    }
  }

  waitFor(kind: string, extra?: (msg: StandInMsg) => boolean): Promise<{ conn: ChildConn; msg: StandInMsg }> {
    const pred = (entry: { conn: ChildConn; msg: StandInMsg }): boolean =>
      entry.msg.kind === kind && (extra ? extra(entry.msg) : true);
    const idx = this.queue.findIndex(pred);
    if (idx >= 0) {
      const [found] = this.queue.splice(idx, 1);
      return Promise.resolve(found);
    }
    return new Promise(resolve => {
      this.waiters.push({ pred, resolve });
    });
  }

  async close(): Promise<void> {
    for (const c of this.children) c.socket.destroy();
    this.children = [];
    await new Promise<void>(resolve => this.server.close(() => resolve()));
    fs.rmSync(this.dir, { recursive: true, force: true });
  }
}

const origConfigRaw = fs.existsSync(CONFIG_FILE) ? fs.readFileSync(CONFIG_FILE, 'utf8') : null;
const origConfigData = structuredClone(configData);
const origEnv = {
  KAIJU_DISTRIBUTOR_BIN: process.env.KAIJU_DISTRIBUTOR_BIN,
  KAIJU_DISTRIBUTOR_HOST: process.env.KAIJU_DISTRIBUTOR_HOST,
  ALTMOUNT_BUILT_IN: process.env.ALTMOUNT_BUILT_IN,
  STANDIN_CTRL_SOCK: process.env.STANDIN_CTRL_SOCK,
};

function restoreEnv(): void {
  for (const [k, v] of Object.entries(origEnv)) {
    if (v === undefined) delete process.env[k];
    else process.env[k] = v;
  }
}

function resetConfigData(): void {
  for (const k of Object.keys(configData)) delete (configData as unknown as Record<string, unknown>)[k];
  Object.assign(configData, structuredClone(origConfigData));
}

function setProvider(overrides: Partial<UsenetProvider> = {}, verifyTlsCertificates = true): UsenetProvider {
  const provider: UsenetProvider = {
    id: 'prov-1',
    name: 'Example Usenet',
    host: 'news.secret-usenet.example',
    port: 563,
    useTLS: true,
    username: 'usenet-secret-user',
    password: 'usenet-secret-password',
    enabled: true,
    type: 'pool',
    connections: 30,
    ...overrides,
  };
  configData.healthChecks = {
    providers: [provider],
    verifyTlsCertificates,
  };
  return provider;
}

const activeDistributors: Distributor[] = [];
const activeHarnesses: StandInHarness[] = [];

afterEach(async () => {
  while (activeDistributors.length) {
    await activeDistributors.pop()!.stop();
  }
  while (activeHarnesses.length) {
    await activeHarnesses.pop()!.close();
  }
  restoreEnv();
  resetConfigData();
  if (origConfigRaw !== null) fs.writeFileSync(CONFIG_FILE, origConfigRaw, 'utf8');
});

after(() => {
  restoreEnv();
  resetConfigData();
  if (origConfigRaw !== null) fs.writeFileSync(CONFIG_FILE, origConfigRaw, 'utf8');
});

async function setupStandIn(opts: { host?: string; builtIn?: boolean } = {}): Promise<{
  harness: StandInHarness;
  dist: Distributor;
}> {
  const harness = await StandInHarness.create();
  activeHarnesses.push(harness);
  process.env.KAIJU_DISTRIBUTOR_BIN = harness.binPath;
  process.env.STANDIN_CTRL_SOCK = harness.ctrlPath;
  if (opts.host !== undefined) process.env.KAIJU_DISTRIBUTOR_HOST = opts.host;
  else process.env.KAIJU_DISTRIBUTOR_HOST = '127.0.0.1';
  if (opts.builtIn !== undefined) process.env.ALTMOUNT_BUILT_IN = opts.builtIn ? 'true' : 'false';
  else delete process.env.ALTMOUNT_BUILT_IN;

  const dist = createDistributor();
  activeDistributors.push(dist);
  return { harness, dist };
}

test('inUse requires the binary and either built-in AltMount or KAIJU_DISTRIBUTOR_HOST', async () => {
  const harness = await StandInHarness.create();
  activeHarnesses.push(harness);
  const dist = createDistributor();

  process.env.KAIJU_DISTRIBUTOR_BIN = path.join(harness.dir, 'does-not-exist');
  process.env.ALTMOUNT_BUILT_IN = 'true';
  process.env.KAIJU_DISTRIBUTOR_HOST = '127.0.0.1';
  assert.equal(dist.inUse(), false, 'missing binary means not in use');

  process.env.KAIJU_DISTRIBUTOR_BIN = harness.binPath;
  delete process.env.ALTMOUNT_BUILT_IN;
  delete process.env.KAIJU_DISTRIBUTOR_HOST;
  assert.equal(dist.inUse(), false, 'binary alone without built-in AltMount or host env is not in use');
  assert.doesNotThrow(() => dist.start(), 'start when not in use never throws');
  const stopped = dist.check({ id: 'unstarted', pieces: ['a'] });
  const [s, g] = await Promise.all([stopped.send, stopped.gate]);
  assert.equal(s.ok, false);
  assert.equal(g.ok, false);
  if (!s.ok) assert.equal(s.why, 'stopped');
  if (!g.ok) assert.equal(g.why, 'stopped');

  process.env.ALTMOUNT_BUILT_IN = 'true';
  assert.equal(dist.inUse(), true, 'binary + built-in AltMount is in use');

  delete process.env.ALTMOUNT_BUILT_IN;
  process.env.KAIJU_DISTRIBUTOR_HOST = 'host.example';
  assert.equal(dist.inUse(), true, 'binary + KAIJU_DISTRIBUTOR_HOST is in use');
});

test('starting spawns with expected flags, 0700 socket dir, sends config, persists altmount login, and keeps distributor out of app config', async () => {
  const provider = setProvider({ connections: 30 }, false);
  configData.distributor = { settings: { quiet_zone_ms: 95 } };
  const { harness, dist } = await setupStandIn({ host: 'host.test.local' });

  harness.httpAutoReply = (conn, msg) => {
    if (msg.method === 'PUT' && msg.url === '/v1/config') {
      conn.send({ cmd: 'reply', reqId: msg.reqId, status: 204 });
      return true;
    }
    return false;
  };

  dist.start();

  const started = await harness.waitFor('started');
  const argv = started.msg.argv as string[];
  const sockPath = started.msg.socketPath as string;
  assert.deepEqual(argv, ['-socket', sockPath, '-altmount', ':1190', '-kaiju', '127.0.0.1:1191']);

  const sockDir = path.dirname(sockPath);
  assert.ok(sockDir.startsWith(os.tmpdir()), 'socket directory is under os.tmpdir()');
  assert.equal(fs.statSync(sockDir).mode & 0o777, 0o700, 'socket directory has mode 0700');

  const cfgReq = await harness.waitFor('http_request', m => m.method === 'PUT' && m.url === '/v1/config');
  await harness.waitFor('notices_open');

  const sent = cfgReq.msg.body as {
    provider: { host: string; port: number; tls: boolean; verify_tls: boolean; username: string; password: string };
    plan_connections: number;
    settings: Record<string, unknown>;
    backends: { altmount: { username: string; password: string }; kaiju: { username: string; password: string } };
  };

  assert.deepEqual(sent.provider, {
    host: provider.host,
    port: 563,
    tls: true,
    verify_tls: false,
    username: provider.username,
    password: provider.password,
  });
  assert.equal(sent.plan_connections, 30);
  assert.deepEqual(sent.settings, { quiet_zone_ms: 95 }, 'only configured settings are sent; defaults live in Go');
  assert.ok(sent.backends.altmount.username && sent.backends.altmount.password);
  assert.ok(sent.backends.kaiju.username && sent.backends.kaiju.password);
  assert.notEqual(sent.backends.altmount.username, sent.backends.kaiju.username);

  // AltMount login is saved in config.json; Kaiju login is per-start and not persisted.
  const onDisk = JSON.parse(fs.readFileSync(CONFIG_FILE, 'utf8'));
  assert.deepEqual(onDisk.distributor.altmountLogin, sent.backends.altmount);
  assert.equal(onDisk.distributor.kaijuLogin, undefined);
  assert.equal(Object.prototype.hasOwnProperty.call(config, 'distributor'), false, 'distributor config is never exposed on app config');

  // altmountDoor() and ownDoor() match the logins and rules.
  assert.deepEqual(dist.altmountDoor(), {
    host: 'host.test.local',
    port: 1190,
    username: sent.backends.altmount.username,
    password: sent.backends.altmount.password,
    connections: 12, // 40% of 30
  });
  assert.deepEqual(dist.ownDoor(provider), {
    ...provider,
    host: '127.0.0.1',
    port: 1191,
    useTLS: false,
    username: sent.backends.kaiju.username,
    password: sent.backends.kaiju.password,
  });

  // A second instance reuses the saved altmountLogin but generates a fresh kaiju login.
  const second = createDistributor();
  assert.equal(second.altmountDoor().username, sent.backends.altmount.username);
  assert.equal(second.altmountDoor().password, sent.backends.altmount.password);
  assert.notEqual(second.ownDoor(provider).username, sent.backends.kaiju.username);
  assert.notEqual(second.ownDoor(provider).password, sent.backends.kaiju.password);

  // Default host ('codename-kaiju'), default plan (20 -> 8), and minimum connections (2).
  delete process.env.KAIJU_DISTRIBUTOR_HOST;
  setProvider({ connections: undefined });
  assert.equal(dist.altmountDoor().host, 'codename-kaiju');
  assert.equal(dist.altmountDoor().connections, 8);

  // Default plan_connections (20) and empty settings when omitted.
  delete configData.distributor?.settings;
  process.env.KAIJU_DISTRIBUTOR_HOST = 'host.test.local';
  const err = await dist.configure();
  assert.equal(err, '');
  const secondCfg = await harness.waitFor('http_request', m => m.method === 'PUT' && m.url === '/v1/config');
  const secondBody = secondCfg.msg.body as { plan_connections: number; settings: Record<string, unknown> };
  assert.equal(secondBody.plan_connections, 20);
  assert.deepEqual(secondBody.settings, {});

  setProvider({ connections: 4 });
  assert.equal(dist.altmountDoor().connections, 2, 'at least 2 connections for small plans');
});

test('check parses events split across chunks, settles send before gate, handles bad/slow/stop, and never rejects', async () => {
  setProvider();
  const { harness, dist } = await setupStandIn();
  harness.httpAutoReply = (conn, msg) => {
    if (msg.method === 'PUT' && msg.url === '/v1/config') {
      conn.send({ cmd: 'reply', reqId: msg.reqId, status: 204 });
      return true;
    }
    return false;
  };

  dist.start();
  await harness.waitFor('http_request', m => m.method === 'PUT' && m.url === '/v1/config');

  // 1) Normal check with events split mid-JSON across multiple chunks.
  const c1 = dist.check({
    id: 'copy-1',
    pieces: ['m1', 'm2', 'm3'],
    extras: ['e1'],
    firstPieces: ['m1'],
    episodes: 2,
  });
  const req1 = await harness.waitFor('check_request', m => (m.body as { id: string }).id === 'copy-1');
  assert.deepEqual(req1.msg.body, {
    id: 'copy-1',
    backend: 'altmount',
    pieces: ['m1', 'm2', 'm3'],
    extras: ['e1'],
    first_pieces: ['m1'],
    episodes: 2,
  });

  req1.conn.send({ cmd: 'check_head', reqId: req1.msg.reqId, status: 200 });
  const sendLine = JSON.stringify({ type: 'send', yes: 300, asked: 300, ms: 420 }) + '\n';
  const gateLine = JSON.stringify({ type: 'gate', yes: 750, asked: 750, ms: 910 }) + '\n';

  // Split sendLine into 3 fragments; send must not settle until newline completes it.
  let gateSettledEarly = false;
  void c1.gate.then(() => { gateSettledEarly = true; });
  req1.conn.send({ cmd: 'check_write', reqId: req1.msg.reqId, chunk: sendLine.slice(0, 11) });
  req1.conn.send({ cmd: 'check_write', reqId: req1.msg.reqId, chunk: sendLine.slice(11, 25) });
  req1.conn.send({ cmd: 'check_write', reqId: req1.msg.reqId, chunk: sendLine.slice(25) + gateLine.slice(0, 14) });

  assert.deepEqual(await c1.send, { ok: true, yes: 300, ms: 420 });
  assert.equal(gateSettledEarly, false, 'gate waits for its own line while send is already settled');

  req1.conn.send({ cmd: 'check_end', reqId: req1.msg.reqId, chunk: gateLine.slice(14) });
  assert.deepEqual(await c1.gate, { ok: true, yes: 750, ms: 910 });

  // 2) Bad after send: send stays ok, gate settles as bad.
  const c2 = dist.check({ id: 'copy-2', pieces: ['a', 'b'] });
  const req2 = await harness.waitFor('check_request', m => (m.body as { id: string }).id === 'copy-2');
  req2.conn.send({ cmd: 'check_head', reqId: req2.msg.reqId, status: 200 });
  req2.conn.send({
    cmd: 'check_end',
    reqId: req2.msg.reqId,
    chunk:
      JSON.stringify({ type: 'send', yes: 300, asked: 300, ms: 300 }) + '\n' +
      JSON.stringify({ type: 'bad', yes: 412, asked: 413, ms: 610, reason: 'missing_430' }) + '\n',
  });
  assert.deepEqual(await c2.send, { ok: true, yes: 300, ms: 300 });
  assert.deepEqual(await c2.gate, { ok: false, why: 'bad', reason: 'missing_430', yes: 412, ms: 610 });

  // 3) Slow before send: both send and gate settle as slow.
  const c3 = dist.check({ id: 'copy-3', pieces: ['a'] });
  const req3 = await harness.waitFor('check_request', m => (m.body as { id: string }).id === 'copy-3');
  req3.conn.send({ cmd: 'check_head', reqId: req3.msg.reqId, status: 200 });
  req3.conn.send({
    cmd: 'check_end',
    reqId: req3.msg.reqId,
    chunk: JSON.stringify({ type: 'slow', yes: 42, asked: 100, ms: 4500, reason: 'slow_copy' }) + '\n',
  });
  assert.deepEqual(await c3.send, { ok: false, why: 'slow', reason: 'slow_copy', yes: 42, ms: 4500 });
  assert.deepEqual(await c3.gate, { ok: false, why: 'slow', reason: 'slow_copy', yes: 42, ms: 4500 });

  // 4) Caller stop() closes the request on the server and settles as stopped.
  const c4 = dist.check({ id: 'copy-4', pieces: ['a'] });
  const req4 = await harness.waitFor('check_request', m => (m.body as { id: string }).id === 'copy-4');
  req4.conn.send({ cmd: 'check_head', reqId: req4.msg.reqId, status: 200 });
  const closedPromise = harness.waitFor('check_closed', m => m.copyId === 'copy-4');
  c4.stop();
  await closedPromise;
  const s4 = await c4.send;
  const g4 = await c4.gate;
  assert.equal(s4.ok, false);
  assert.equal(g4.ok, false);
  if (!s4.ok) assert.equal(s4.why, 'stopped');
  if (!g4.ok) assert.equal(g4.why, 'stopped');
});

test('crash mid-check settles check as stopped, restarts immediately with config re-sent, and reopens notices', async () => {
  setProvider();
  const { harness, dist } = await setupStandIn();
  harness.httpAutoReply = (conn, msg) => {
    if (msg.method === 'PUT' && msg.url === '/v1/config') {
      conn.send({ cmd: 'reply', reqId: msg.reqId, status: 204 });
      return true;
    }
    return false;
  };

  const notices: DistributorNotice[] = [];
  const off = dist.onNotice(n => notices.push(n));

  dist.start();
  const firstStart = await harness.waitFor('started');
  const firstCfg = await harness.waitFor('http_request', m => m.method === 'PUT' && m.url === '/v1/config');
  await harness.waitFor('notices_open');

  // Start a check, deliver send, then crash the child before gate.
  const chk = dist.check({ id: 'crash-copy', pieces: ['p1', 'p2'] });
  const chkReq = await harness.waitFor('check_request', m => (m.body as { id: string }).id === 'crash-copy');
  chkReq.conn.send({ cmd: 'check_head', reqId: chkReq.msg.reqId, status: 200 });
  chkReq.conn.send({
    cmd: 'check_write',
    reqId: chkReq.msg.reqId,
    chunk: JSON.stringify({ type: 'send', yes: 300, asked: 300, ms: 200 }) + '\n',
  });
  assert.deepEqual(await chk.send, { ok: true, yes: 300, ms: 200 });

  chkReq.conn.send({ cmd: 'crash', code: 1 });

  const gateVerdict = await chk.gate;
  assert.equal(gateVerdict.ok, false);
  if (!gateVerdict.ok) assert.equal(gateVerdict.why, 'stopped');

  // Child restarts automatically with a new PID, gets the exact same config (same logins), and reopens /v1/notices.
  const secondStart = await harness.waitFor('started');
  assert.notEqual(secondStart.msg.pid, firstStart.msg.pid);
  const secondCfg = await harness.waitFor('http_request', m => m.method === 'PUT' && m.url === '/v1/config');
  assert.deepEqual(secondCfg.msg.body, firstCfg.msg.body);
  await harness.waitFor('notices_open');

  // Deliver a notice split across chunks over the reopened /v1/notices stream.
  const noticeLine = JSON.stringify({ type: 'big_hole', copy: 'crash-copy', missing: 6, at: 120, of: 500 }) + '\n';
  const gotNotice = new Promise<DistributorNotice>(resolve => {
    const unsub = dist.onNotice(n => {
      unsub();
      resolve(n);
    });
  });
  secondStart.conn.send({ cmd: 'notice_write', chunk: noticeLine.slice(0, 17) });
  secondStart.conn.send({ cmd: 'notice_write', chunk: noticeLine.slice(17) });

  assert.deepEqual(await gotNotice, { type: 'big_hole', copy: 'crash-copy', missing: 6, at: 120, of: 500 });
  assert.equal(notices.length, 1);

  off();
});

test('restart backoff grows 0 -> 1s -> 2s -> 4s -> 8s -> 10s cap and resets after 60s up', async t => {
  setProvider();
  const { harness, dist } = await setupStandIn();
  harness.httpAutoReply = (conn, msg) => {
    if (msg.method === 'PUT' && msg.url === '/v1/config') {
      conn.send({ cmd: 'reply', reqId: msg.reqId, status: 204 });
      return true;
    }
    return false;
  };

  t.mock.timers.enable({ apis: ['setTimeout', 'Date'] });

  dist.start();
  let cur = await harness.waitFor('started');
  await harness.waitFor('http_request', m => m.method === 'PUT' && m.url === '/v1/config');

  const expectedWaits = [0, 1_000, 2_000, 4_000, 8_000, 10_000, 10_000];
  for (const waitMs of expectedWaits) {
    let restarted = false;
    const nextStart = harness.waitFor('started').then(s => {
      restarted = true;
      return s;
    });

    cur.conn.send({ cmd: 'crash', code: 1 });
    // Wait for exit to be processed on the real event loop before ticking fake timers.
    await new Promise<void>(resolve => cur.conn.socket.once('close', resolve));
    // Give Node's child exit callback a tick to schedule the restart timer.
    await new Promise<void>(resolve => setImmediate(resolve));

    if (waitMs > 0) {
      t.mock.timers.tick(waitMs - 1);
      await new Promise<void>(resolve => setImmediate(resolve));
      assert.equal(restarted, false, `must not restart before ${waitMs}ms`);
      t.mock.timers.tick(1);
    } else {
      t.mock.timers.tick(0);
    }

    cur = await nextStart;
    await harness.waitFor('http_request', m => m.method === 'PUT' && m.url === '/v1/config');
  }

  // Stay up for 60s (after the startup config reply finishes): backoff resets so the next crash restarts at once.
  assert.equal(await dist.configure(), '');
  t.mock.timers.tick(60_000);
  const resetStart = harness.waitFor('started');
  cur.conn.send({ cmd: 'crash', code: 1 });
  await new Promise<void>(resolve => cur.conn.socket.once('close', resolve));
  await new Promise<void>(resolve => setImmediate(resolve));
  t.mock.timers.tick(0);
  await resetStart;
});

test('refuse, playing, forget, 5s call timeout, and no timeout on check or notices', async t => {
  setProvider();
  const { harness, dist } = await setupStandIn();
  let hangConfig = false;
  harness.httpAutoReply = (conn, msg) => {
    if (msg.method === 'PUT' && msg.url === '/v1/config') {
      conn.send({ cmd: 'reply', reqId: msg.reqId, status: 204, hang: hangConfig });
      return true;
    }
    return false;
  };

  t.mock.timers.enable({ apis: ['setTimeout', 'Date'] });

  dist.start();
  const started = await harness.waitFor('started');
  await harness.waitFor('http_request', m => m.method === 'PUT' && m.url === '/v1/config');
  await harness.waitFor('notices_open');

  // refuse (204), playing (404 treated as ok), forget (204).
  const pRefuse = dist.refuse('copy/1');
  const rRefuse = await harness.waitFor('http_request', m => m.method === 'POST' && m.url === '/v1/copies/copy%2F1/refuse');
  rRefuse.conn.send({ cmd: 'reply', reqId: rRefuse.msg.reqId, status: 204 });
  await pRefuse;

  const pPlaying = dist.playing('copy-1', true);
  const rPlaying = await harness.waitFor('http_request', m => m.method === 'POST' && m.url === '/v1/copies/copy-1/playing');
  assert.deepEqual(rPlaying.msg.body, { playing: true });
  rPlaying.conn.send({ cmd: 'reply', reqId: rPlaying.msg.reqId, status: 404 });
  await pPlaying;

  const pForget = dist.forget('copy-1');
  const rForget = await harness.waitFor('http_request', m => m.method === 'DELETE' && m.url === '/v1/copies/copy-1');
  rForget.conn.send({ cmd: 'reply', reqId: rForget.msg.reqId, status: 204 });
  await pForget;

  // Open a check and keep notices open while ticking 10s past the 5s call timeout.
  const longCheck = dist.check({ id: 'long-copy', pieces: ['p1'] });
  const longReq = await harness.waitFor('check_request', m => (m.body as { id: string }).id === 'long-copy');
  longReq.conn.send({ cmd: 'check_head', reqId: longReq.msg.reqId, status: 200 });

  // A hanging configure() times out at 5s.
  hangConfig = true;
  const slowCfg = dist.configure();
  await harness.waitFor('http_request', m => m.method === 'PUT' && m.url === '/v1/config');
  t.mock.timers.tick(5_000);
  const cfgErr = await slowCfg;
  assert.match(cfgErr, /timed out/i);

  // A hanging refuse() rejects at 5s.
  const slowRefuse = dist.refuse('hang-copy');
  await harness.waitFor('http_request', m => m.method === 'POST' && m.url === '/v1/copies/hang-copy/refuse');
  t.mock.timers.tick(5_000);
  await assert.rejects(slowRefuse, /timed out/i);

  // After 10s total, both the long check and /v1/notices are still alive and working.
  longReq.conn.send({
    cmd: 'check_end',
    reqId: longReq.msg.reqId,
    chunk: JSON.stringify({ type: 'gate', yes: 1, asked: 1, ms: 10_000 }) + '\n',
  });
  assert.deepEqual(await longCheck.gate, { ok: true, yes: 1, ms: 10_000 });

  const gotNotice = new Promise<DistributorNotice>(resolve => {
    const off = dist.onNotice(n => {
      off();
      resolve(n);
    });
  });
  started.conn.send({
    cmd: 'notice_write',
    chunk: JSON.stringify({ type: 'hole', copy: 'long-copy', missing: 1, at: 5, of: 10 }) + '\n',
  });
  assert.deepEqual(await gotNotice, { type: 'hole', copy: 'long-copy', missing: 1, at: 5, of: 10 });
});

test('stop closes child stdin, removes the temp socket folder, settles active checks, and does not restart', async () => {
  setProvider();
  const { harness, dist } = await setupStandIn();
  harness.httpAutoReply = (conn, msg) => {
    if (msg.method === 'PUT' && msg.url === '/v1/config') {
      conn.send({ cmd: 'reply', reqId: msg.reqId, status: 204 });
      return true;
    }
    return false;
  };

  dist.start();
  const started = await harness.waitFor('started');
  const sockDir = path.dirname(started.msg.socketPath as string);
  await harness.waitFor('http_request', m => m.method === 'PUT' && m.url === '/v1/config');

  const chk = dist.check({ id: 'stop-copy', pieces: ['p1'] });
  const chkReq = await harness.waitFor('check_request', m => (m.body as { id: string }).id === 'stop-copy');
  chkReq.conn.send({ cmd: 'check_head', reqId: chkReq.msg.reqId, status: 200 });

  const stdinClosed = harness.waitFor('stdin_closed');
  await dist.stop();
  await stdinClosed;

  assert.equal(fs.existsSync(sockDir), false, 'temp socket folder is removed on stop');
  const sendVerdict = await chk.send;
  const gateVerdict = await chk.gate;
  assert.equal(sendVerdict.ok, false);
  assert.equal(gateVerdict.ok, false);
  if (!sendVerdict.ok) assert.equal(sendVerdict.why, 'stopped');
  if (!gateVerdict.ok) assert.equal(gateVerdict.why, 'stopped');
});

test('all logs use the Distributor prefix and never leak logins or provider host in logs or errors', async () => {
  const provider = setProvider({
    host: 'news.private-provider.example',
    username: 'provider-secret-login',
    password: 'provider-secret-pass',
  });
  const { harness, dist } = await setupStandIn();

  let failConfig = false;
  let capturedBackends!: {
    altmount: { username: string; password: string };
    kaiju: { username: string; password: string };
  };

  harness.httpAutoReply = (conn, msg) => {
    if (msg.method === 'PUT' && msg.url === '/v1/config') {
      capturedBackends = (msg.body as { backends: typeof capturedBackends }).backends;
      if (failConfig) {
        conn.send({
          cmd: 'reply',
          reqId: msg.reqId,
          status: 400,
          body: {
            error: `bad login ${provider.username}:${provider.password} at ${provider.host} (${capturedBackends.altmount.password}, ${capturedBackends.kaiju.password})`,
          },
        });
      } else {
        conn.send({ cmd: 'reply', reqId: msg.reqId, status: 204 });
      }
      return true;
    }
    return false;
  };

  let configError = '';
  let refuseError = '';
  let checkReason = '';

  const logs = await captureLogs(async () => {
    dist.start();
    const started = await harness.waitFor('started');
    await harness.waitFor('http_request', m => m.method === 'PUT' && m.url === '/v1/config');

    // Emit normal stderr line and a leaky stderr line from the child.
    started.conn.send({
      cmd: 'stderr',
      text: `pool ready\nleaky ${provider.username} ${provider.password} ${provider.host} ${capturedBackends.altmount.username} ${capturedBackends.altmount.password} ${capturedBackends.kaiju.username} ${capturedBackends.kaiju.password}\n`,
    });

    // Trigger a failing configure() whose error body tries to echo secrets.
    failConfig = true;
    configError = await dist.configure();

    // Trigger a failing refuse() whose error body tries to echo secrets.
    const pRefuse = dist.refuse('copy-x');
    const rRefuse = await harness.waitFor('http_request', m => m.method === 'POST' && m.url === '/v1/copies/copy-x/refuse');
    rRefuse.conn.send({
      cmd: 'reply',
      reqId: rRefuse.msg.reqId,
      status: 500,
      body: { error: `failed on ${provider.host} for ${provider.username} / ${capturedBackends.kaiju.password}` },
    });
    try {
      await pRefuse;
    } catch (err) {
      refuseError = (err as Error).message;
    }

    // Trigger a failing check() whose HTTP error tries to echo secrets.
    const chk = dist.check({ id: 'copy-err', pieces: ['a'] });
    const chkReq = await harness.waitFor('check_request', m => (m.body as { id: string }).id === 'copy-err');
    chkReq.conn.send({
      cmd: 'check_head',
      reqId: chkReq.msg.reqId,
      status: 500,
      body: { error: `upstream ${provider.host} refused ${provider.password}` },
    });
    const verdict = await chk.gate;
    assert.equal(verdict.ok, false);
    if (!verdict.ok) checkReason = verdict.reason;

    await dist.stop();
  });

  const lines = logs.split('\n').filter(Boolean);
  assert.ok(lines.length >= 3, `expected Distributor log lines, got:\n${logs}`);
  assert.ok(lines.every(l => l.startsWith('🧭 Distributor: ')), `every line uses the prefix:\n${logs}`);
  assert.ok(lines.some(l => l === '🧭 Distributor: pool ready'), `child stderr is forwarded:\n${logs}`);

  const secrets = [
    provider.host,
    provider.username,
    provider.password,
    capturedBackends.altmount.username,
    capturedBackends.altmount.password,
    capturedBackends.kaiju.username,
    capturedBackends.kaiju.password,
  ];
  const surfaces = [
    ['logs', logs],
    ['configure error', configError],
    ['refuse error', refuseError],
    ['check reason', checkReason],
  ] as const;

  for (const [label, text] of surfaces) {
    assert.ok(text.length > 0, `${label} is non-empty`);
    for (const secret of secrets) {
      assert.equal(text.includes(secret), false, `${label} must not contain secret (${secret})`);
    }
  }
});
