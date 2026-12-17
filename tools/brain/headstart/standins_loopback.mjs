// Loaded before the recorder's child in a stand-in world (`node --import`): nothing of it can leave this machine. A request
// to a service STANDIN_HOSTS names goes to its fake; any other connection off this machine fails, and its host is written
// to the file STANDIN_STRAYS.
import fs from 'node:fs';
import http from 'node:http';
import https from 'node:https';
import net from 'node:net';
import { syncBuiltinESMExports } from 'node:module';

const fakes = JSON.parse(process.env.STANDIN_HOSTS ?? '{}'); // host -> the fake's port
const HERE = new Set(['127.0.0.1', '::1', 'localhost']);

const real = https.request;
https.request = (options, ...more) => {
  const port = fakes[options?.hostname ?? options?.host];
  if (port === undefined) return real(options, ...more);
  return http.request({ ...options, protocol: 'http:', hostname: '127.0.0.1', host: '127.0.0.1', port, agent: undefined, agents: undefined }, ...more);
};
syncBuiltinESMExports();

const connect = net.Socket.prototype.connect;
net.Socket.prototype.connect = function (...args) {
  const first = Array.isArray(args[0]) ? args[0][0] : args[0];
  const host = typeof first === 'object' ? first.host ?? 'localhost' : typeof args[1] === 'string' ? args[1] : 'localhost';
  if (HERE.has(host)) return connect.apply(this, args);
  if (process.env.STANDIN_STRAYS) fs.appendFileSync(process.env.STANDIN_STRAYS, host + '\n');
  process.nextTick(() => this.destroy(new Error('the stand-in world has no way out')));
  return this;
};
