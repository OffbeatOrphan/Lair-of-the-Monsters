// A web address the settings make the app fetch is limited to http and https.
// Run: npm run test:unit
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createAltmountBackend } from '../../src/backends/altmount.ts';

const backend = createAltmountBackend({ url: 'http://127.0.0.1:9', apiKey: 'k' });

for (const address of ['ftp://127.0.0.1/x', 'file:///etc/hosts', 'gopher://127.0.0.1', 'javascript:alert(1)']) {
  test(`the AltMount test refuses ${address.split(':')[0]}: addresses`, async () => {
    const s = await backend.status({ altmountUrl: address, altmountApiKey: 'k' });
    assert.equal(s.httpStatus, 400);
    assert.match(s.message, /http or https/);
  });
}
