// Pins what each Backend declares it can do: the Yamata Reactor, the default, and AltMount, chosen by BACKEND_ID. The
// Play entry, the Play-time check's way in, is on for both.
import { beforeEach, test } from 'node:test';
import assert from 'node:assert/strict';
import { createAltmountBackend, buildAltmountSettings } from '../../src/backends/altmount.js';
import { getActiveBackend } from '../../src/backends/index.js';
import { backendCapabilities } from '../../src/backends/capabilities.js';

beforeEach(() => { delete process.env.BACKEND_ID; });

test('the Backend is the Yamata Reactor, which runs the Play entry and serves over its socket', () => {
  assert.equal(getActiveBackend().id, 'kaiju');
  assert.equal(getActiveBackend().label, 'Yamata Reactor');
  assert.deepEqual({ ...backendCapabilities() }, { playEntry: true, socketStream: true });
  assert.deepEqual({ ...getActiveBackend().capabilities }, { ...backendCapabilities() });
});

test('BACKEND_ID=altmount: AltMount runs the Play entry (the Play-time check)', () => {
  process.env.BACKEND_ID = 'altmount';
  assert.equal(getActiveBackend().id, 'altmount');
  assert.equal(getActiveBackend().label, 'AltMount');
  const b = createAltmountBackend(buildAltmountSettings());
  assert.deepEqual({ ...b.capabilities }, { playEntry: true });
  assert.deepEqual({ ...backendCapabilities() }, { ...b.capabilities });
});
