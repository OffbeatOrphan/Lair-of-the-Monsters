// What a video was found in goes from the Yamata Reactor's answer to the step lines and from them to the check tools'
// report, each of the contract's 8 words as it is (distributor/CONTRACT.md, `archiveKind`): on a first prepare, on the
// library hit after it, and on one from the catalog when Codename: Kaiju started again.
// Run: timeout 120 node --import tsx --test --test-force-exit tests/unit/kaiju-archive-kind.test.ts
import { after, test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { captureLogs } from './capture-logs.ts';
import { redirectConfigDir } from './redirect-config.ts';
import { standInReactor } from './stand-in-reactor.ts';

redirectConfigDir('ck-archive-kind-');
process.env.BACKEND_ID = 'kaiju';
const { createKaijuBackend } = await import('../../src/backends/index.ts');
const { parseStepLine } = await import('../../src/utils/stepTiming.ts');

const BRAIN = path.join(path.dirname(fileURLToPath(import.meta.url)), '../../tools/brain');
/** Each word, and whether the video is in an archive: a video cut into plain pieces is not. */
const KINDS: [string, boolean][] = [
  ['plain', false], ['rar4', true], ['scrambled-rar4', true], ['rar5', true], ['scrambled-rar5', true], ['7z', true],
  ['.001', false], ['encrypted', true],
];

const indexer = http.createServer((_req, res) => {
  res.end('<?xml version="1.0"?><nzb xmlns="http://www.newzbin.com/DTD/2003/nzb"><file poster="p" date="1" subject="&quot;f.mkv&quot; yEnc (1/1)"><groups><group>g</group></groups><segments><segment bytes="100" number="1">a@x</segment></segments></file></nzb>');
});
await new Promise<void>(done => indexer.listen(0, '127.0.0.1', done));
const address = `http://127.0.0.1:${(indexer.address() as AddressInfo).port}`;
// The title says nothing of the archive, so no reader can guess it.
const sourceOf = (kind: string) => {
  const n = KINDS.findIndex(([k]) => k === kind);
  return { nzbUrl: `${address}/${n}.nzb`, title: `Film.Number.${n}`, indexerName: 'I' };
};
const reactor = await standInReactor(asked => ({ archiveKind: KINDS[Number(asked.release.title.split('.').pop())][0] }));
const started = () => createKaijuBackend({ socketPath: reactor.socketPath, getProviders: () => [] });
const backend = started();
after(() => { reactor.close(); indexer.close(); });

type Step = Record<string, unknown>;
const importWaits = async (run: () => Promise<unknown>): Promise<Step[]> =>
  (await captureLogs(async () => { await run(); })).split('\n').map(parseStepLine).filter(s => s?.step === 'import_wait') as Step[];

/** The kind the check tools read from a play's step lines. */
function readByStarts(plays: Step[][]): string[] {
  const code = 'import json, sys; sys.path.insert(0, sys.argv[1]); import starts\n'
    + "print(json.dumps([starts.archive_kind({'steps': s}) for s in json.load(sys.stdin)]))";
  const ran = spawnSync('python3', ['-I', '-c', code, BRAIN], { input: JSON.stringify(plays), encoding: 'utf8' });
  assert.equal(ran.status, 0, ran.stderr);
  return JSON.parse(ran.stdout);
}

test('each kind is in the import_wait line as the Reactor said it, also on a library hit, and the check tools read it', async () => {
  const plays: Step[][] = [];
  for (const [kind] of KINDS) {
    const source = sourceOf(kind);
    const first = await importWaits(() => backend.prepare(source));
    const hit = await importWaits(() => backend.prepare(source));
    // Codename: Kaiju started again: only the Reactor's catalog knows the video.
    const afterRestart = await importWaits(() => started().prepare(source));
    assert.deepEqual([first, hit, afterRestart].map(lines => lines.map(s => [s.archive_kind, s.library_hit])),
      [[[kind, undefined]], [[kind, true]], [[kind, true]]], kind);
    plays.push(first, hit, afterRestart);
  }
  assert.deepEqual(readByStarts(plays), KINDS.flatMap(([kind]) => [kind, kind, kind]));
});

test('the Play-time check says each kind too, and whether the video is in an archive', async () => {
  for (const [kind, inArchive] of KINDS) {
    const checked = await backend.check!(sourceOf(kind));
    assert.deepEqual([checked.numbers?.archive_kind, checked.inArchive], [kind, inArchive], kind);
  }
});
