// Direct vs. proxied addresses through proxyFetch, probeSearchExitIp, and verifyProxyCircuit:
// loopback addresses and localhost names go direct; other hosts go through the configured proxy.
// Run: npm run test:unit
import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import http from 'node:http';
import https from 'node:https';
import net from 'node:net';
import { syncBuiltinESMExports } from 'node:module';
import { after, before, beforeEach, test } from 'node:test';
import { configData } from '../../src/config/index.ts';
import { clearProxyCache, probeSearchExitIp, proxyFetch, verifyProxyCircuit } from '../../src/proxy.ts';
import { captureLogs } from './capture-logs.ts';

const savedMode = configData.proxyMode;
const savedUrl = configData.proxyUrl;
const origFetch = globalThis.fetch;
const origHttpsRequest = https.request;

const proxyConnects: string[] = [];
const directFetches: string[] = [];
let ipProbes = 0;

const v4Server = http.createServer((_req, res) => { res.writeHead(200); res.end('v4-ok'); });
const v6Server = http.createServer((_req, res) => { res.writeHead(200); res.end('v6-ok'); });
const proxyServer = http.createServer((_req, res) => { res.writeHead(405); res.end(); });

let v4Port = 0;
let v6Port = 0;

proxyServer.on('connect', (req, socket) => {
  proxyConnects.push(req.url ?? '');
  const upstream = net.connect(v4Port, '127.0.0.1', () => {
    socket.write('HTTP/1.1 200 Connection Established\r\n\r\n');
    upstream.pipe(socket);
    socket.pipe(upstream);
  });
  upstream.on('error', () => socket.destroy());
  socket.on('error', () => upstream.destroy());
});

const DIRECT_LOCAL_HOSTS = new Set(['127.0.0.1', 'localhost', '[::1]', '[::]', '[::ffff:7f00:1]', '0.0.0.0']);

before(async () => {
  await new Promise<void>(resolve => v4Server.listen(0, '127.0.0.1', resolve));
  await new Promise<void>(resolve => v6Server.listen(0, '::1', resolve));
  await new Promise<void>(resolve => proxyServer.listen(0, '127.0.0.1', resolve));
  v4Port = (v4Server.address() as net.AddressInfo).port;
  v6Port = (v6Server.address() as net.AddressInfo).port;
  const proxyPort = (proxyServer.address() as net.AddressInfo).port;

  https.request = ((_options: unknown, callback: (res: EventEmitter & { statusCode: number; headers: object }) => void) => {
    ipProbes++;
    const req = Object.assign(new EventEmitter(), {
      end() {
        queueMicrotask(() => {
          const res = Object.assign(new EventEmitter(), { statusCode: 200, headers: {} });
          callback(res);
          res.emit('data', Buffer.from('{"ip":"203.0.113.9"}'));
          res.emit('end');
        });
      },
      destroy() {},
    });
    return req as unknown as ReturnType<typeof https.request>;
  }) as typeof https.request;
  syncBuiltinESMExports();

  globalThis.fetch = ((input: string | URL | Request, init?: RequestInit) => {
    const raw = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
    const u = new URL(raw);
    directFetches.push(u.hostname);
    if (u.hostname === 'sub.localhost') {
      const local = new URL(u.href);
      local.hostname = '127.0.0.1';
      return origFetch(local, init);
    }
    if (!DIRECT_LOCAL_HOSTS.has(u.hostname)) {
      return Promise.reject(new Error(`unexpected direct fetch to ${u.href}`));
    }
    return origFetch(input, init);
  }) as typeof fetch;

  configData.proxyMode = 'http';
  configData.proxyUrl = `http://127.0.0.1:${proxyPort}`;
  clearProxyCache();
});

beforeEach(() => {
  proxyConnects.length = 0;
  directFetches.length = 0;
  ipProbes = 0;
});

after(() => {
  globalThis.fetch = origFetch;
  https.request = origHttpsRequest;
  syncBuiltinESMExports();
  v4Server.close();
  v6Server.close();
  proxyServer.close();
  v4Server.closeAllConnections?.();
  v6Server.closeAllConnections?.();
  proxyServer.closeAllConnections?.();
  configData.proxyMode = savedMode;
  configData.proxyUrl = savedUrl;
  clearProxyCache();
});

test('names starting with 127. and other external hosts go through the configured proxy', async () => {
  for (const host of ['127.example.com', '127.0.0.1.example.com', 'localhost.example.com', 'indexer.example', '126.255.255.255', '128.0.0.0']) {
    proxyConnects.length = 0;
    directFetches.length = 0;
    const res = await proxyFetch(`http://${host}:${v4Port}/ping`, undefined, 'Indexer');
    assert.equal(res.ok, true, host);
    assert.equal(await res.text(), 'v4-ok', host);
    assert.deepEqual(proxyConnects, [`${host}:${v4Port}`], host);
    assert.deepEqual(directFetches, [], host);
  }
});

test('IPv6 loopback addresses go direct without using the proxy', async () => {
  for (const [host, port, expectedBody, expectedHost] of [
    ['[::1]', v6Port, 'v6-ok', '[::1]'],
    ['[0:0:0:0:0:0:0:1]', v6Port, 'v6-ok', '[::1]'],
    ['[::]', v6Port, 'v6-ok', '[::]'],
    ['[0:0:0:0:0:0:0:0]', v6Port, 'v6-ok', '[::]'],
    ['[::ffff:127.0.0.1]', v4Port, 'v4-ok', '[::ffff:7f00:1]'],
  ] as const) {
    proxyConnects.length = 0;
    directFetches.length = 0;
    const res = await proxyFetch(`http://${host}:${port}/ping`, undefined, 'Indexer');
    assert.equal(res.ok, true, host);
    assert.equal(await res.text(), expectedBody, host);
    assert.deepEqual(proxyConnects, [], host);
    assert.deepEqual(directFetches, [expectedHost], host);
  }
});

test('IPv4 loopback, 0.0.0.0, localhost, and *.localhost go direct without using the proxy', async () => {
  for (const [host, expectedHost] of [
    ['127.0.0.1', '127.0.0.1'],
    ['127.1', '127.0.0.1'],
    ['0.0.0.0', '0.0.0.0'],
    ['localhost', 'localhost'],
    ['sub.localhost', 'sub.localhost'],
  ] as const) {
    proxyConnects.length = 0;
    directFetches.length = 0;
    const res = await proxyFetch(`http://${host}:${v4Port}/ping`, undefined, 'Indexer');
    assert.equal(res.ok, true, host);
    assert.equal(await res.text(), 'v4-ok', host);
    assert.deepEqual(proxyConnects, [], host);
    assert.deepEqual(directFetches, [expectedHost], host);
  }
});

test('probeSearchExitIp and verifyProxyCircuit treat 127.example.com as proxied and loopback addresses as direct', async () => {
  await captureLogs(async () => {
    const stamp = await probeSearchExitIp(`http://127.example.com:${v4Port}/api`, 'test', 'Indexer', true);
    assert.match(stamp ?? '', /^[0-9a-f]{16}$/);
    assert.equal(ipProbes, 1);

    await verifyProxyCircuit(`http://127.example.com:${v4Port}/grab`, 'test', 'Indexer', stamp);
    assert.equal(ipProbes, 2);

    for (const url of [
      `http://[::1]:${v6Port}/api`,
      `http://[::]:${v6Port}/api`,
      `http://[0:0:0:0:0:0:0:0]:${v6Port}/api`,
      `http://[::ffff:127.0.0.1]:${v4Port}/api`,
      `http://127.0.0.1:${v4Port}/api`,
      `http://localhost:${v4Port}/api`,
      `http://sub.localhost:${v4Port}/api`,
    ]) {
      const beforeProbes: number = ipProbes;
      assert.equal(await probeSearchExitIp(url, 'test', 'Indexer', true), undefined, url);
      await verifyProxyCircuit(url, 'test', 'Indexer', undefined);
      assert.equal(ipProbes, beforeProbes, url);
    }
  });
});
