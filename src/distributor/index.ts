import { spawn, type ChildProcessWithoutNullStreams } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { isAltmountBuiltIn } from '../backends/altmountSetup.js';
import { appProvider, config, configData, saveConfigFile } from '../config/index.js';
import type { UsenetProvider } from '../types.js';
import { CALL_TIMEOUT_MS, createLineReader, openSocketStream, parseApiError, socketCall, type OpenStream } from './ipc.js';
import type { CheckVerdict, CopyCheck, CopyToCheck, Distributor, DistributorNotice, ShortOf } from './types.js';

export type { CheckVerdict, CopyCheck, CopyToCheck, Distributor, DistributorNotice, ShortOf } from './types.js';

const DEFAULT_BIN = '/app/kaiju-distributor';
const DEFAULT_ALTMOUNT_HOST = 'codename-kaiju';
const ALTMOUNT_PORT = 1190;
const KAIJU_HOST = '127.0.0.1';
const KAIJU_PORT = 1191;
const DEFAULT_PLAN_CONNECTIONS = 20;
const DEFAULT_ALTMOUNT_SHARE_PCT = 40;
const MIN_ALTMOUNT_CONNECTIONS = 2;

const RESTART_BASE_WAIT_MS = 1_000;
const RESTART_MAX_WAIT_MS = 10_000;
const UPTIME_RESET_MS = 60_000;
const NOTICE_RECONNECT_MS = 250;
const STOP_SIGTERM_MS = 3_000;
const STOP_SIGKILL_MS = 1_000;
const LOG_PREFIX = '🧭 Distributor:';

interface DoorLogin {
  username: string;
  password: string;
}

interface ApiEvent {
  type?: unknown;
  yes?: unknown;
  ms?: unknown;
  reason?: unknown;
}

interface ActiveCheck {
  abort(reason: string): void;
}

interface ReadyWaiter {
  resolve(socketPath: string): void;
  reject(err: Error): void;
}

function envStr(name: string): string | undefined {
  const v = process.env[name]?.trim();
  return v ? v : undefined;
}

function binPath(): string {
  return envStr('KAIJU_DISTRIBUTOR_BIN') || DEFAULT_BIN;
}

function isRegularFile(filePath: string): boolean {
  try {
    return fs.statSync(filePath).isFile();
  } catch {
    return false;
  }
}

function makeRandomLogin(prefix: string): DoorLogin {
  return {
    username: `${prefix}-${crypto.randomBytes(12).toString('hex')}`,
    password: crypto.randomBytes(24).toString('base64url'),
  };
}

function isNotice(value: unknown): value is DistributorNotice {
  if (!value || typeof value !== 'object') return false;
  const n = value as Record<string, unknown>;
  return (
    (n.type === 'hole' || n.type === 'big_hole') &&
    typeof n.copy === 'string' &&
    typeof n.missing === 'number' &&
    typeof n.at === 'number' &&
    typeof n.of === 'number'
  );
}

/**
 * Creates a Distributor controller that runs `kaiju-distributor` as a child process and drives it over a private
 * unix-domain HTTP socket.
 */
export function createDistributor(): Distributor {
  // Made once per Codename: Kaiju start so the local NNTP door login stays stable across child restarts.
  const kaijuLogin = makeRandomLogin('kaiju');
  const seenSecrets = new Set<string>([kaijuLogin.username, kaijuLogin.password]);

  let running = false;
  let generation = 0;
  let child: ChildProcessWithoutNullStreams | null = null;
  let childReady = false;
  let socketDir: string | null = null;
  let socketPath: string | null = null;
  let restartAttempt = 0;
  let restartTimer: ReturnType<typeof setTimeout> | null = null;
  let uptimeTimer: ReturnType<typeof setTimeout> | null = null;
  let noticeReconnectTimer: ReturnType<typeof setTimeout> | null = null;
  let noticeStream: OpenStream | null = null;
  let configChain: Promise<string> = Promise.resolve('');
  let stopPromise: Promise<void> | null = null;

  const activeChecks = new Set<ActiveCheck>();
  const noticeListeners = new Set<(n: DistributorNotice) => void>();
  const readyWaiters = new Set<ReadyWaiter>();

  function rememberSecret(value: string | undefined): void {
    if (value && value.length >= 3) seenSecrets.add(value);
  }

  function currentProvider(): UsenetProvider | undefined {
    return appProvider(config.healthChecks?.providers ?? []);
  }

  function redact(text: string): string {
    const secrets = new Set<string>(seenSecrets);
    const add = (v: string | undefined): void => {
      if (v && v.length >= 3) secrets.add(v);
    };
    add(configData.distributor?.altmountLogin?.username);
    add(configData.distributor?.altmountLogin?.password);
    for (const p of config.healthChecks?.providers ?? []) {
      add(p.username);
      add(p.password);
      add(p.host);
    }
    for (const p of configData.healthChecks?.providers ?? []) {
      add(p.username);
      add(p.password);
      add(p.host);
    }
    let out = text;
    for (const secret of [...secrets].sort((a, b) => b.length - a.length)) {
      if (out.includes(secret)) out = out.split(secret).join('[redacted]');
    }
    return out;
  }

  function log(message: string): void {
    console.log(`${LOG_PREFIX} ${redact(message)}`);
  }

  function ensureAltmountLogin(): DoorLogin {
    const saved = configData.distributor?.altmountLogin;
    if (saved?.username && saved?.password) {
      rememberSecret(saved.username);
      rememberSecret(saved.password);
      return { username: saved.username, password: saved.password };
    }
    const login = makeRandomLogin('am');
    rememberSecret(login.username);
    rememberSecret(login.password);
    configData.distributor = { ...configData.distributor, altmountLogin: login };
    saveConfigFile(configData);
    return login;
  }

  function clearTimers(): void {
    if (restartTimer) {
      clearTimeout(restartTimer);
      restartTimer = null;
    }
    if (uptimeTimer) {
      clearTimeout(uptimeTimer);
      uptimeTimer = null;
    }
    if (noticeReconnectTimer) {
      clearTimeout(noticeReconnectTimer);
      noticeReconnectTimer = null;
    }
  }

  function rejectReadyWaiters(message: string): void {
    const waiters = [...readyWaiters];
    readyWaiters.clear();
    const err = new Error(message);
    for (const w of waiters) w.reject(err);
  }

  function resolveReadyWaiters(sock: string): void {
    const waiters = [...readyWaiters];
    readyWaiters.clear();
    for (const w of waiters) w.resolve(sock);
  }

  function waitForSocket(timeoutMs: number): Promise<string> {
    if (!running) return Promise.reject(new Error('Distributor is not running'));
    if (childReady && socketPath) return Promise.resolve(socketPath);
    return new Promise((resolve, reject) => {
      const waiter: ReadyWaiter = {
        resolve(sock: string) {
          clearTimeout(timer);
          readyWaiters.delete(waiter);
          resolve(sock);
        },
        reject(err: Error) {
          clearTimeout(timer);
          readyWaiters.delete(waiter);
          reject(err);
        },
      };
      const timer = setTimeout(() => {
        readyWaiters.delete(waiter);
        reject(new Error('Distributor call timed out'));
      }, timeoutMs);
      readyWaiters.add(waiter);
    });
  }

  function closeNoticeStream(): void {
    if (noticeReconnectTimer) {
      clearTimeout(noticeReconnectTimer);
      noticeReconnectTimer = null;
    }
    if (noticeStream) {
      noticeStream.close();
      noticeStream = null;
    }
  }

  function openNotices(gen: number, sock: string): void {
    if (gen !== generation || !running || !childReady) return;
    closeNoticeStream();

    const scheduleReconnect = (): void => {
      if (gen !== generation || !running || !childReady || noticeReconnectTimer) return;
      noticeReconnectTimer = setTimeout(() => {
        noticeReconnectTimer = null;
        openNotices(gen, sock);
      }, NOTICE_RECONNECT_MS);
      noticeReconnectTimer.unref();
    };

    noticeStream = openSocketStream(sock, 'GET', '/v1/notices', undefined, {
      onLine(line: string) {
        if (gen !== generation) return;
        let parsed: unknown;
        try {
          parsed = JSON.parse(line);
        } catch {
          log('ignoring malformed notice');
          return;
        }
        if (!isNotice(parsed)) return;
        for (const listener of [...noticeListeners]) {
          try {
            listener(parsed);
          } catch (err) {
            log(`notice listener failed: ${(err as Error).message}`);
          }
        }
      },
      onHttpError(status: number, message: string) {
        if (gen !== generation || !running || !childReady) return;
        noticeStream = null;
        log(`notices failed: ${message || `status ${status}`}`);
        scheduleReconnect();
      },
      onEnd(_clean: boolean, err?: Error) {
        if (gen !== generation || !running || !childReady) return;
        noticeStream = null;
        if (err) log(`notices stream closed: ${err.message}`);
        scheduleReconnect();
      },
    });
  }

  function ensureSocketPath(): string {
    if (!socketDir) {
      socketDir = fs.mkdtempSync(path.join(os.tmpdir(), 'kaiju-distributor-'));
      fs.chmodSync(socketDir, 0o700);
      socketPath = path.join(socketDir, 'control.sock');
    }
    try {
      fs.unlinkSync(socketPath!);
    } catch {
      // No stale socket to remove.
    }
    return socketPath!;
  }

  function removeSocketDir(): void {
    if (!socketDir) return;
    const dir = socketDir;
    socketDir = null;
    socketPath = null;
    try {
      fs.rmSync(dir, { recursive: true, force: true });
    } catch {
      // Best-effort cleanup.
    }
  }

  function abortActiveChecks(reason: string): void {
    for (const check of [...activeChecks]) check.abort(reason);
  }

  function onChildGone(gen: number, why: string): void {
    if (gen !== generation) return;
    generation += 1;
    if (uptimeTimer) {
      clearTimeout(uptimeTimer);
      uptimeTimer = null;
    }
    closeNoticeStream();
    child = null;
    childReady = false;
    abortActiveChecks('distributor_stopped');
    rejectReadyWaiters('Distributor exited');

    if (!running) return;

    log(why);
    const waitMs =
      restartAttempt === 0
        ? 0
        : Math.min(RESTART_MAX_WAIT_MS, RESTART_BASE_WAIT_MS * 2 ** (restartAttempt - 1));
    restartAttempt += 1;
    restartTimer = setTimeout(() => {
      restartTimer = null;
      spawnChild();
    }, waitMs);
    restartTimer.unref();
  }

  function spawnChild(): void {
    if (!running) return;
    const gen = ++generation;
    let sock: string;
    try {
      sock = ensureSocketPath();
    } catch (err) {
      log(`could not create socket folder: ${(err as Error).message}`);
      onChildGone(gen, 'socket setup failed');
      return;
    }

    let proc: ChildProcessWithoutNullStreams;
    try {
      proc = spawn(
        binPath(),
        ['-socket', sock, '-altmount', `:${ALTMOUNT_PORT}`, '-kaiju', `${KAIJU_HOST}:${KAIJU_PORT}`],
        { stdio: ['pipe', 'pipe', 'pipe'] },
      );
    } catch (err) {
      onChildGone(gen, `failed to start: ${(err as Error).message}`);
      return;
    }

    child = proc;
    childReady = false;
    // Ignore EPIPE on stdin if the child dies while closing.
    proc.stdin.on('error', () => {});

    let handledExit = false;
    const finishChild = (why: string): void => {
      if (handledExit) return;
      handledExit = true;
      onChildGone(gen, why);
    };

    const stdoutLines = createLineReader(line => {
      if (gen !== generation || childReady) return;
      if (line.trim() === 'ready') {
        childReady = true;
        log('ready');
        uptimeTimer = setTimeout(() => {
          uptimeTimer = null;
          if (gen === generation && childReady) restartAttempt = 0;
        }, UPTIME_RESET_MS);
        uptimeTimer.unref();
        void sendConfig();
        openNotices(gen, sock);
        resolveReadyWaiters(sock);
      }
    });
    proc.stdout.on('data', (chunk: Buffer) => stdoutLines.push(chunk));
    proc.stdout.on('end', () => stdoutLines.end());

    const stderrLines = createLineReader(line => log(line));
    proc.stderr.on('data', (chunk: Buffer) => stderrLines.push(chunk));
    proc.stderr.on('end', () => stderrLines.end());

    proc.once('error', err => finishChild(`failed to start: ${err.message}`));
    proc.once('exit', (code, signal) => {
      const detail = signal ? `stopped by ${signal}` : `exited with code ${code ?? 'unknown'}`;
      finishChild(detail);
    });
  }

  function sendConfigOnce(): Promise<string> {
    const provider = currentProvider();
    if (!provider) return Promise.resolve('');

    rememberSecret(provider.host);
    rememberSecret(provider.username);
    rememberSecret(provider.password);
    const altmountLogin = ensureAltmountLogin();

    const payload = {
      provider: {
        host: provider.host,
        port: provider.port || (provider.useTLS === false ? 119 : 563),
        tls: provider.useTLS !== false,
        verify_tls: config.healthChecks?.verifyTlsCertificates !== false,
        username: provider.username ?? '',
        password: provider.password ?? '',
      },
      plan_connections:
        provider.connections && provider.connections > 0 ? provider.connections : DEFAULT_PLAN_CONNECTIONS,
      settings: configData.distributor?.settings ?? {},
      backends: {
        altmount: altmountLogin,
        kaiju: kaijuLogin,
      },
    };

    if (!running) {
      return Promise.resolve(inUse() ? 'Distributor is not running' : '');
    }

    const deadline = Date.now() + CALL_TIMEOUT_MS;
    return waitForSocket(CALL_TIMEOUT_MS)
      .then(sock => {
        const remaining = Math.max(1, deadline - Date.now());
        return socketCall(sock, 'PUT', '/v1/config', payload, remaining);
      })
      .then(reply => {
        if (reply.status >= 200 && reply.status < 300) return '';
        const msg = redact(parseApiError(reply.body, reply.status));
        log(`config rejected: ${msg}`);
        return msg;
      })
      .catch((err: unknown) => {
        const msg = redact((err as Error)?.message || 'config failed');
        log(`config failed: ${msg}`);
        return msg;
      });
  }

  function sendConfig(): Promise<string> {
    const next = configChain.then(() => sendConfigOnce());
    configChain = next.then(() => '', () => '');
    return next;
  }

  async function copyCommand(method: string, urlPath: string, body?: unknown): Promise<void> {
    const deadline = Date.now() + CALL_TIMEOUT_MS;
    try {
      const sock = await waitForSocket(CALL_TIMEOUT_MS);
      const remaining = Math.max(1, deadline - Date.now());
      const reply = await socketCall(sock, method, urlPath, body, remaining);
      if ((reply.status >= 200 && reply.status < 300) || reply.status === 404) return;
      throw new Error(parseApiError(reply.body, reply.status));
    } catch (err) {
      throw new Error(redact((err as Error)?.message || 'Distributor call failed'));
    }
  }

  function inUse(): boolean {
    return isRegularFile(binPath()) && (isAltmountBuiltIn() || Boolean(envStr('KAIJU_DISTRIBUTOR_HOST')));
  }

  function start(): void {
    if (running || !inUse()) return;
    running = true;
    restartAttempt = 0;
    spawnChild();
  }

  function stop(): Promise<void> {
    if (stopPromise) return stopPromise;
    running = false;
    generation += 1;
    restartAttempt = 0;
    clearTimers();
    closeNoticeStream();
    abortActiveChecks('stopped');
    rejectReadyWaiters('Distributor stopped');

    const proc = child;
    child = null;
    childReady = false;

    const finish = (): void => {
      removeSocketDir();
      stopPromise = null;
    };

    if (!proc || proc.exitCode !== null || proc.signalCode !== null) {
      finish();
      return Promise.resolve();
    }

    stopPromise = new Promise<void>(resolve => {
      let killTimer: ReturnType<typeof setTimeout> | null = null;
      const done = (): void => {
        clearTimeout(termTimer);
        if (killTimer) clearTimeout(killTimer);
        finish();
        resolve();
      };

      const termTimer = setTimeout(() => {
        try {
          proc.kill('SIGTERM');
        } catch {
          // Already exited.
        }
        killTimer = setTimeout(() => {
          try {
            proc.kill('SIGKILL');
          } catch {
            // Already exited.
          }
        }, STOP_SIGKILL_MS);
        killTimer.unref();
      }, STOP_SIGTERM_MS);
      termTimer.unref();

      proc.once('exit', done);
      proc.once('error', done);
      try {
        proc.stdin.end();
      } catch {
        // Stdin already closed.
      }
    });

    return stopPromise;
  }

  function check(copy: CopyToCheck): CopyCheck {
    const startedAt = Date.now();
    let lastYes = 0;
    let sendDone = false;
    let gateDone = false;
    let terminalSeen = false;
    let callerStopped = false;
    let stream: OpenStream | null = null;
    let readyWaiter: ReadyWaiter | null = null;

    let resolveSend!: (v: CheckVerdict) => void;
    let resolveGate!: (v: CheckVerdict) => void;
    const send = new Promise<CheckVerdict>(r => {
      resolveSend = r;
    });
    const gate = new Promise<CheckVerdict>(r => {
      resolveGate = r;
    });

    const settleSend = (v: CheckVerdict): void => {
      if (sendDone) return;
      sendDone = true;
      resolveSend(v);
    };
    const settleGate = (v: CheckVerdict): void => {
      if (gateDone) return;
      gateDone = true;
      resolveGate(v);
    };

    const handle: ActiveCheck = {
      abort(reason: string) {
        cleanup();
        settleShort('stopped', reason);
      },
    };

    const cleanup = (): void => {
      activeChecks.delete(handle);
      if (readyWaiter) {
        readyWaiters.delete(readyWaiter);
        readyWaiter = null;
      }
      if (stream) {
        const s = stream;
        stream = null;
        s.close();
      }
    };

    const settleShort = (why: ShortOf, reason: string, yes = lastYes, ms = Date.now() - startedAt): void => {
      const verdict: CheckVerdict = { ok: false, why, reason: redact(reason), yes, ms };
      settleSend(verdict);
      settleGate(verdict);
    };

    const startStream = (sock: string): void => {
      if (callerStopped || gateDone) return;
      const body: Record<string, unknown> = {
        id: copy.id,
        backend: 'altmount',
        pieces: copy.pieces,
      };
      if (copy.extras?.length) body.extras = copy.extras;
      if (copy.firstPieces?.length) body.first_pieces = copy.firstPieces;
      if (copy.episodes !== undefined && copy.episodes > 0) body.episodes = copy.episodes;

      stream = openSocketStream(sock, 'POST', '/v1/copies', body, {
        onLine(line: string) {
          let ev: ApiEvent;
          try {
            ev = JSON.parse(line) as ApiEvent;
          } catch {
            log('ignoring malformed check event');
            return;
          }
          if (typeof ev.yes === 'number') lastYes = ev.yes;
          const ms = typeof ev.ms === 'number' ? ev.ms : Date.now() - startedAt;
          const reason = typeof ev.reason === 'string' && ev.reason ? ev.reason : String(ev.type ?? '');

          if (ev.type === 'send') {
            settleSend({ ok: true, yes: lastYes, ms });
          } else if (ev.type === 'gate') {
            terminalSeen = true;
            settleSend({ ok: true, yes: lastYes, ms });
            settleGate({ ok: true, yes: lastYes, ms });
            cleanup();
          } else if (ev.type === 'bad' || ev.type === 'slow' || ev.type === 'incomplete') {
            terminalSeen = true;
            settleShort(ev.type, reason, lastYes, ms);
            cleanup();
          }
        },
        onHttpError(status: number, message: string) {
          terminalSeen = true;
          settleShort('incomplete', message || `status ${status}`);
          cleanup();
        },
        onEnd() {
          const reason = callerStopped ? 'stopped' : 'distributor_stopped';
          cleanup();
          if (!terminalSeen) settleShort('stopped', reason);
        },
      });
    };

    if (!running || (!childReady && !child)) {
      settleShort('stopped', 'distributor_not_running', 0, 0);
    } else if (childReady && socketPath) {
      activeChecks.add(handle);
      startStream(socketPath);
    } else {
      // Child was just spawned and has not printed ready yet; wait for it unless stopped or it exits.
      activeChecks.add(handle);
      readyWaiter = {
        resolve(sock: string) {
          readyWaiter = null;
          startStream(sock);
        },
        reject() {
          readyWaiter = null;
          cleanup();
          settleShort('stopped', callerStopped ? 'stopped' : 'distributor_stopped');
        },
      };
      readyWaiters.add(readyWaiter);
    }

    return {
      id: copy.id,
      send,
      gate,
      stop(): void {
        callerStopped = true;
        cleanup();
        settleShort('stopped', 'stopped');
      },
    };
  }

  function altmountDoor(): { host: string; port: number; username: string; password: string; connections: number } {
    const login = ensureAltmountLogin();
    const provider = currentProvider();
    const plan =
      provider?.connections && provider.connections > 0 ? provider.connections : DEFAULT_PLAN_CONNECTIONS;
    const rawPct = configData.distributor?.settings?.altmount_share_pct;
    const pct = typeof rawPct === 'number' && rawPct > 0 && rawPct < 100 ? rawPct : DEFAULT_ALTMOUNT_SHARE_PCT;
    const connections = Math.max(MIN_ALTMOUNT_CONNECTIONS, Math.floor((plan * pct) / 100));
    return {
      host: envStr('KAIJU_DISTRIBUTOR_HOST') || DEFAULT_ALTMOUNT_HOST,
      port: ALTMOUNT_PORT,
      username: login.username,
      password: login.password,
      connections,
    };
  }

  function ownDoor(real: UsenetProvider): UsenetProvider {
    return {
      ...real,
      host: KAIJU_HOST,
      port: KAIJU_PORT,
      useTLS: false,
      username: kaijuLogin.username,
      password: kaijuLogin.password,
    };
  }

  function onNotice(listener: (n: DistributorNotice) => void): () => void {
    noticeListeners.add(listener);
    return () => {
      noticeListeners.delete(listener);
    };
  }

  return {
    inUse,
    start,
    stop,
    configure: sendConfig,
    check,
    refuse: (id: string) => copyCommand('POST', `/v1/copies/${encodeURIComponent(id)}/refuse`),
    playing: (id: string, playing: boolean) =>
      copyCommand('POST', `/v1/copies/${encodeURIComponent(id)}/playing`, { playing }),
    forget: (id: string) => copyCommand('DELETE', `/v1/copies/${encodeURIComponent(id)}`),
    altmountDoor,
    ownDoor,
    onNotice,
  };
}

export const distributor: Distributor = createDistributor();
