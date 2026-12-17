import http from 'node:http';
import { StringDecoder } from 'node:string_decoder';

export const CALL_TIMEOUT_MS = 5_000;

export interface LineReader {
  push(chunk: Buffer | string): void;
  end(): void;
}

/** Splits arbitrary UTF-8 chunks into non-empty lines as they arrive. */
export function createLineReader(onLine: (line: string) => void): LineReader {
  const decoder = new StringDecoder('utf8');
  let buffer = '';

  const drain = (): void => {
    let newline: number;
    while ((newline = buffer.indexOf('\n')) !== -1) {
      const line = buffer.slice(0, newline).replace(/\r$/, '');
      buffer = buffer.slice(newline + 1);
      if (line.length > 0) onLine(line);
    }
  };

  return {
    push(chunk: Buffer | string): void {
      buffer += typeof chunk === 'string' ? chunk : decoder.write(chunk);
      drain();
    },
    end(): void {
      buffer += decoder.end();
      drain();
      const tail = buffer.replace(/\r$/, '');
      buffer = '';
      if (tail.length > 0) onLine(tail);
    },
  };
}

/** Extracts `{"error": "..."}` from an HTTP error body, falling back to plain text or status. */
export function parseApiError(body: string, status: number): string {
  const trimmed = body.trim();
  if (trimmed) {
    try {
      const parsed = JSON.parse(trimmed) as { error?: unknown };
      if (typeof parsed?.error === 'string' && parsed.error.trim()) return parsed.error.trim();
    } catch {
      // Not JSON; fall back to the trimmed text.
    }
    return trimmed;
  }
  return `status ${status}`;
}

export interface SocketReply {
  status: number;
  body: string;
}

/**
 * One request/response call over the Distributor's unix socket. Fails if no complete answer arrives within
 * `timeoutMs` (5 s by default).
 */
export function socketCall(
  socketPath: string,
  method: string,
  urlPath: string,
  body?: unknown,
  timeoutMs = CALL_TIMEOUT_MS,
): Promise<SocketReply> {
  return new Promise((resolve, reject) => {
    const payload = body === undefined ? undefined : JSON.stringify(body);
    const headers: http.OutgoingHttpHeaders = {};
    if (payload !== undefined) {
      headers['Content-Type'] = 'application/json';
      headers['Content-Length'] = Buffer.byteLength(payload);
    }

    let settled = false;
    const finish = (err: Error | null, reply?: SocketReply): void => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      if (err) reject(err);
      else resolve(reply!);
    };

    const req = http.request({ socketPath, method, path: urlPath, headers, agent: false }, res => {
      const chunks: Buffer[] = [];
      res.on('data', (chunk: Buffer) => chunks.push(chunk));
      res.on('end', () => {
        finish(null, {
          status: res.statusCode ?? 0,
          body: Buffer.concat(chunks).toString('utf8'),
        });
      });
      res.on('error', err => finish(err));
      res.on('close', () => {
        if (!settled) finish(new Error('Distributor closed the connection early'));
      });
    });

    const timer = setTimeout(() => {
      req.destroy();
      finish(new Error('Distributor call timed out'));
    }, timeoutMs);

    req.on('error', err => finish(err));
    if (payload !== undefined) req.write(payload);
    req.end();
  });
}

export interface StreamHandlers {
  onLine: (line: string) => void;
  onHttpError: (status: number, message: string) => void;
  onEnd: (clean: boolean, err?: Error) => void;
}

export interface OpenStream {
  close(): void;
}

/**
 * Opens a long-lived line-delimited HTTP stream over the unix socket (for `/v1/copies` and `/v1/notices`).
 * No call timeout is applied; the caller ends it with `close()` or waits for the server to finish.
 */
export function openSocketStream(
  socketPath: string,
  method: string,
  urlPath: string,
  body: unknown | undefined,
  handlers: StreamHandlers,
): OpenStream {
  const payload = body === undefined ? undefined : JSON.stringify(body);
  const headers: http.OutgoingHttpHeaders = {};
  if (payload !== undefined) {
    headers['Content-Type'] = 'application/json';
    headers['Content-Length'] = Buffer.byteLength(payload);
  }

  let closed = false;
  let activeRes: http.IncomingMessage | null = null;

  const endOnce = (clean: boolean, err?: Error): void => {
    if (closed) return;
    closed = true;
    handlers.onEnd(clean, err);
  };

  const req = http.request({ socketPath, method, path: urlPath, headers, agent: false }, res => {
    activeRes = res;
    const status = res.statusCode ?? 0;

    if (status < 200 || status >= 300) {
      const chunks: Buffer[] = [];
      res.on('data', (chunk: Buffer) => chunks.push(chunk));
      res.on('end', () => {
        if (closed) return;
        closed = true;
        handlers.onHttpError(status, parseApiError(Buffer.concat(chunks).toString('utf8'), status));
      });
      res.on('error', err => endOnce(false, err));
      res.on('close', () => endOnce(false));
      return;
    }

    const lines = createLineReader(line => {
      if (!closed) handlers.onLine(line);
    });
    res.on('data', (chunk: Buffer) => lines.push(chunk));
    res.on('end', () => {
      lines.end();
      endOnce(res.complete !== false);
    });
    res.on('error', err => endOnce(false, err));
    res.on('close', () => endOnce(false));
  });

  req.on('error', err => endOnce(false, err));
  if (payload !== undefined) req.write(payload);
  req.end();

  return {
    close(): void {
      if (closed) return;
      closed = true;
      activeRes?.destroy();
      req.destroy();
    },
  };
}
