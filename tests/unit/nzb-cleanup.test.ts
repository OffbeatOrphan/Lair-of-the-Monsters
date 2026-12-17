import test from 'node:test';
import assert from 'node:assert/strict';
import { performance } from 'node:perf_hooks';
import { cleanNzb } from '../../src/backends/nzbCleanup.js';
import { altmountUploadName } from '../../src/backends/altmount.js';

interface SpecFile {
  subject: string;
  segments: Array<{ id: string; bytes?: number; number?: number }>;
  quote?: '"' | "'";
  poster?: string;
}

function buildNzb(files: SpecFile[], opts: { oneLine?: boolean; extraHead?: string } = {}): string {
  const nl = opts.oneLine ? '' : '\n';
  const ind = opts.oneLine ? '' : '  ';
  const segInd = opts.oneLine ? '' : '      ';
  const blocks = files.map(f => {
    const q = f.quote ?? '"';
    const poster = f.poster ?? 'poster@example.invalid';
    const segs = f.segments.map((s, i) =>
      `${segInd}<segment bytes="${s.bytes ?? 700000}" number="${s.number ?? i + 1}">${s.id}</segment>`
    ).join(nl);
    return (
      `${ind}<file poster="${poster}" date="1700000000" subject=${q}${f.subject}${q}>${nl}` +
      `${opts.oneLine ? '' : '    '}<groups><group>alt.binaries.example</group></groups>${nl}` +
      `${opts.oneLine ? '' : '    '}<segments>${nl}${segs}${nl}${opts.oneLine ? '' : '    '}</segments>${nl}` +
      `${ind}</file>`
    );
  }).join(nl);
  const head = opts.extraHead ? `${opts.extraHead}${nl}` : '';
  return `<?xml version="1.0" encoding="UTF-8"?>${nl}<nzb xmlns="http://www.newzbin.com/DTD/2003/nzb">${nl}${head}${blocks}${nl}</nzb>${nl}`;
}

function makeSegs(prefix: string, count: number, bytes = 700000): Array<{ id: string; bytes: number; number: number }> {
  return Array.from({ length: count }, (_, i) => ({
    id: `${prefix}-p${i + 1}@example.invalid`,
    bytes,
    number: i + 1,
  }));
}

test('ordinary plain-video NZB comes back byte-for-byte unchanged', () => {
  const nzb = buildNzb([
    { subject: '&quot;Ordinary.Film.2026.1080p.mkv&quot; yEnc (1/5)', segments: makeSegs('film', 5) },
  ]);
  const out = cleanNzb(nzb, { title: 'Ordinary.Film.2026.1080p' });
  assert.equal(out.nzb, nzb);
  assert.deepEqual(out.notes, []);
  assert.deepEqual(out.extras, []);
  assert.equal(out.dead, undefined);
  assert.match(out.nameTag, /^kj-[0-9a-f]{8}$/);
  assert.deepEqual(out.pieces, [
    'film-p1@example.invalid',
    'film-p2@example.invalid',
    'film-p3@example.invalid',
    'film-p4@example.invalid',
    'film-p5@example.invalid',
  ]);
  assert.deepEqual(out.firstPieces, [
    'film-p1@example.invalid',
    'film-p2@example.invalid',
    'film-p5@example.invalid',
  ]);
});

test('ordinary multi-part RAR NZB comes back unchanged and lists RAR firstPieces', () => {
  const nzb = buildNzb([
    { subject: '[1/3] &quot;Alpha.2026.part01.rar&quot; yEnc (1/4)', segments: makeSegs('r1', 4) },
    { subject: '[2/3] &quot;Alpha.2026.part02.rar&quot; yEnc (1/4)', segments: makeSegs('r2', 4) },
    { subject: '[3/3] &quot;Alpha.2026.part03.rar&quot; yEnc (1/4)', segments: makeSegs('r3', 4) },
  ]);
  const out = cleanNzb(nzb, { title: 'Alpha.2026' });
  assert.equal(out.nzb, nzb);
  assert.deepEqual(out.notes, []);
  assert.equal(out.pieces.length, 12);
  // Every part's first, plus part 1's second, plus last part's last (NOT part 2's last).
  assert.deepEqual(out.firstPieces, [
    'r1-p1@example.invalid',
    'r1-p2@example.invalid',
    'r2-p1@example.invalid',
    'r3-p1@example.invalid',
    'r3-p4@example.invalid',
  ]);
});

test('firstPieces for 7z sets includes part 1 second and every other part last, and single .7z includes last', () => {
  const split7z = buildNzb([
    { subject: '&quot;Beta.2026.7z.002&quot; yEnc (1/4)', segments: makeSegs('z2', 4) },
    { subject: '&quot;Beta.2026.7z.003&quot; yEnc (1/4)', segments: makeSegs('z3', 4) },
    { subject: '&quot;Beta.2026.7z.001&quot; yEnc (1/4)', segments: makeSegs('z1', 4) },
  ]);
  const out = cleanNzb(split7z, { title: 'Beta.2026' });
  assert.equal(out.nzb, split7z);
  assert.equal(out.pieces[0], 'z1-p1@example.invalid');
  assert.equal(out.pieces[out.pieces.length - 1], 'z3-p4@example.invalid');
  assert.deepEqual(out.firstPieces, [
    'z1-p1@example.invalid',
    'z1-p2@example.invalid',
    'z2-p1@example.invalid',
    'z2-p4@example.invalid',
    'z3-p1@example.invalid',
    'z3-p4@example.invalid',
  ]);

  const single7z = buildNzb([
    { subject: '&quot;Gamma.2026.7z&quot; yEnc (1/5)', segments: makeSegs('sz', 5) },
  ]);
  const singleOut = cleanNzb(single7z, { title: 'Gamma.2026' });
  assert.deepEqual(singleOut.firstPieces, [
    'sz-p1@example.invalid',
    'sz-p2@example.invalid',
    'sz-p5@example.invalid',
  ]);
});

test('old-style RAR parts listed out of order sort .rar before .r00/.r01/.s00 for pieces and firstPieces', () => {
  const nzb = buildNzb([
    { subject: '&quot;Delta.r00&quot; yEnc (1/3)', segments: makeSegs('d1', 3) },
    { subject: '&quot;Delta.r99&quot; yEnc (1/3)', segments: makeSegs('d2', 3) },
    { subject: '&quot;Delta.s00&quot; yEnc (1/3)', segments: makeSegs('d3', 3) },
    { subject: '&quot;Delta.rar&quot; yEnc (1/3)', segments: makeSegs('d0', 3) },
  ]);
  const out = cleanNzb(nzb, { title: 'Delta' });
  assert.equal(out.nzb, nzb);
  assert.deepEqual(out.pieces.map(p => p.slice(0, 2)), [
    'd0', 'd0', 'd0',
    'd1', 'd1', 'd1',
    'd2', 'd2', 'd2',
    'd3', 'd3', 'd3',
  ]);
  assert.deepEqual(out.firstPieces, [
    'd0-p1@example.invalid',
    'd0-p2@example.invalid',
    'd1-p1@example.invalid',
    'd2-p1@example.invalid',
    'd3-p1@example.invalid',
    'd3-p3@example.invalid',
  ]);
});

test('nameTag comes from the pieces alone, differs across uploads, and stays stable under title or order changes', () => {
  const nzbA = buildNzb([
    { subject: '&quot;Some_Title.2026.1080p.mkv&quot; yEnc (1/3)', segments: makeSegs('alpha', 3) },
  ]);
  const nzbAReordered = buildNzb([
    {
      subject: '&quot;Other.Name.2026.mkv&quot; yEnc (1/3)',
      segments: makeSegs('alpha', 3).reverse(),
    },
  ]);
  const nzbB = buildNzb([
    { subject: '&quot;Title.2026.1080p.mkv&quot; yEnc (1/3)', segments: makeSegs('beta', 3) },
  ]);

  const a = cleanNzb(nzbA, { title: 'Some_Title.2026.1080p.mkv' });
  const a2 = cleanNzb(nzbAReordered, { title: 'Other.Name.2026' });
  const b = cleanNzb(nzbB, { title: 'Title.2026.1080p' });

  assert.equal(a.nameTag, a2.nameTag);
  assert.notEqual(a.nameTag, b.nameTag);
  const uploadA = `${altmountUploadName('Some_Title.2026.1080p.mkv').replace(/_/g, '.')}.${a.nameTag}`;
  const uploadB = `${altmountUploadName('Title.2026.1080p').replace(/_/g, '.')}.${b.nameTag}`;
  assert.equal(uploadA.includes(uploadB), false);
});

test('noise files (par2, nfo, pictures, text, real samples) are stripped while film and comments stay intact', () => {
  const nzb = buildNzb([
    { subject: '&quot;Epsilon.2026.nfo&quot; yEnc (1/1)', segments: makeSegs('nfo', 1, 1000) },
    { subject: '&quot;Epsilon.2026.par2&quot; yEnc (1/1)', segments: makeSegs('p2', 1, 2000) },
    { subject: '&quot;Epsilon.2026.vol00+01.par2&quot; yEnc (1/2)', segments: makeSegs('pv', 2, 50000) },
    { subject: '&quot;cover.jpg&quot; yEnc (1/1)', segments: makeSegs('img', 1, 40000) },
    { subject: '&quot;readme.txt&quot; yEnc (1/1)', segments: makeSegs('txt', 1, 500) },
    { subject: '&quot;Epsilon.2026-sample.mkv&quot; yEnc (1/2)', segments: makeSegs('smp', 2, 700000) },
    { subject: '&quot;Epsilon.2026.1080p.mkv&quot; yEnc (1/20)', segments: makeSegs('vid', 20, 700000) },
  ], { extraHead: '  <!-- note about <file> order -->' });

  const out = cleanNzb(nzb, { title: 'Epsilon.2026.1080p' });
  assert.ok(out.nzb.includes('<!-- note about <file> order -->'));
  assert.ok(out.nzb.includes('Epsilon.2026.1080p.mkv'));
  for (const dropped of ['.nfo', '.par2', 'cover.jpg', 'readme.txt', '-sample.mkv']) {
    assert.equal(out.nzb.includes(dropped), false, `expected ${dropped} to be stripped`);
  }
  assert.equal(out.pieces.length, 20);
  assert.ok(out.pieces.every(id => id.startsWith('vid-')));
  assert.ok(out.notes.some(n => /Removed 6 noise files/i.test(n)), out.notes.join('; '));
});

test('a film or episode with Sample in its own title is kept, and hidden-name films beside Subs.rar are kept', () => {
  const sampleFilm = buildNzb([
    { subject: '&quot;Free.Sample.2026.1080p.mkv&quot; yEnc (1/20)', segments: makeSegs('fs', 20) },
    { subject: '&quot;Subs.rar&quot; yEnc (1/1)', segments: makeSegs('sub', 1, 10000) },
    { subject: '&quot;Free.Sample.2026.par2&quot; yEnc (1/1)', segments: makeSegs('par', 1, 5000) },
  ]);
  const outFilm = cleanNzb(sampleFilm, { title: 'Free.Sample.2026.1080p' });
  assert.ok(outFilm.nzb.includes('Free.Sample.2026.1080p.mkv'));
  assert.equal(outFilm.nzb.includes('.par2'), false);
  assert.equal(outFilm.pieces.length, 20);
  assert.ok(outFilm.pieces.every(id => id.startsWith('fs-')));

  const hiddenFilm = buildNzb([
    { subject: '&quot;9f3ab77c01de&quot; yEnc (1/20)', segments: makeSegs('hid', 20) },
    { subject: '&quot;Subs.rar&quot; yEnc (1/1)', segments: makeSegs('sub', 1, 10000) },
    { subject: '&quot;info.nfo&quot; yEnc (1/1)', segments: makeSegs('nfo', 1, 500) },
  ]);
  const outHidden = cleanNzb(hiddenFilm, { title: 'Hidden.Film.2026' });
  assert.ok(outHidden.nzb.includes('9f3ab77c01de'));
  assert.ok(outHidden.nzb.includes('Subs.rar'));
  assert.equal(outHidden.nzb.includes('info.nfo'), false);
  assert.equal(outHidden.pieces.length, 20);
  assert.ok(outHidden.pieces.every(id => id.startsWith('hid-')));
});

test('loose season pack picks only the wanted episode pieces, renames SSEE packs, and keeps one pack nameTag', () => {
  const pack = buildNzb([
    { subject: '&quot;Signal.S0406.1080p.mkv&quot; yEnc (1/4)', segments: makeSegs('e6', 4) },
    { subject: '&quot;Signal.S0407.1080p.mkv&quot; yEnc (1/4)', segments: makeSegs('e7', 4) },
    { subject: '&quot;Signal.S0408.1080p.mkv&quot; yEnc (1/4)', segments: makeSegs('e8', 4) },
    { subject: '&quot;Signal.S04.par2&quot; yEnc (1/1)', segments: makeSegs('p', 1, 1000) },
  ]);

  const ep7 = cleanNzb(pack, { title: 'Signal.S04.1080p', season: 4, episode: 7 });
  assert.ok(ep7.nzb.includes('Signal.S04E07.1080p.mkv'));
  assert.ok(ep7.nzb.includes('Signal.S04E06.1080p.mkv'));
  assert.equal(ep7.nzb.includes('.par2'), false);
  assert.deepEqual(ep7.pieces, [
    'e7-p1@example.invalid',
    'e7-p2@example.invalid',
    'e7-p3@example.invalid',
    'e7-p4@example.invalid',
  ]);
  assert.deepEqual(ep7.firstPieces, [
    'e7-p1@example.invalid',
    'e7-p2@example.invalid',
    'e7-p4@example.invalid',
  ]);
  assert.ok(ep7.notes.some(n => /Renamed 3 episode files/i.test(n)), ep7.notes.join('; '));

  const ep8 = cleanNzb(pack, { title: 'Signal.S04.1080p', season: 4, episode: 8 });
  assert.equal(ep8.pieces[0], 'e8-p1@example.invalid');
  assert.equal(ep7.nameTag, ep8.nameTag);
});

test('whole-season archive keeps all volumes in pieces even when season and episode are asked', () => {
  const pack = buildNzb([
    { subject: '&quot;Signal.S01.part01.rar&quot; yEnc (1/3)', segments: makeSegs('v1', 3) },
    { subject: '&quot;Signal.S01.part02.rar&quot; yEnc (1/3)', segments: makeSegs('v2', 3) },
  ]);
  const out = cleanNzb(pack, { title: 'Signal.S01', season: 1, episode: 2 });
  assert.equal(out.nzb, pack);
  assert.equal(out.pieces.length, 6);
});

test('obfuscated single-video AsRequested subject is rewritten, while multi-video releases stay untouched', () => {
  const single = buildNzb([
    { subject: 'Beacon.2026-AsRequested [1/1] &quot;6WMC.mkv&quot; yEnc (1/4)', segments: makeSegs('b', 4) },
  ]);
  const out = cleanNzb(single, { title: 'Beacon.2026-AsRequested' });
  assert.ok(out.nzb.includes('&quot;Beacon.2026-AsRequested.mkv&quot;'));
  assert.equal(out.nzb.includes('6WMC.mkv'), false);
  assert.ok(out.notes.some(n => n.includes('Beacon.2026-AsRequested.mkv')));

  const multi = buildNzb([
    { subject: 'Beacon.2026-AsRequested [1/2] &quot;Beacon.2026-AsRequested.mkv&quot; yEnc (1/20)', segments: makeSegs('m1', 20) },
    { subject: 'Beacon.2026-AsRequested [2/2] &quot;trailer.mkv&quot; yEnc (1/2)', segments: makeSegs('m2', 2) },
  ]);
  const outMulti = cleanNzb(multi, { title: 'Beacon.2026-AsRequested' });
  assert.equal(outMulti.nzb, multi);
  assert.deepEqual(outMulti.notes, []);
});

test('past-end extras: unknown stays in extras, confirmed missing is trimmed with subject counter updated, present joins pieces', () => {
  // Odd-sized volume: 3 full chunks, 1 short end chunk, 1 extra listed after it; subject has leading file count too.
  const nzbShortEnd = buildNzb([
    {
      subject: '(1/12) &quot;Harbor.2026.part01.rar&quot; yEnc (1/5)',
      segments: [
        { id: 'h1@example.invalid', bytes: 700000, number: 1 },
        { id: 'h2@example.invalid', bytes: 700000, number: 2 },
        { id: 'h3@example.invalid', bytes: 700000, number: 3 },
        { id: 'h4@example.invalid', bytes: 120000, number: 4 },
        { id: 'h5-extra@example.invalid', bytes: 700000, number: 5 },
      ],
    },
  ]);

  // Unknown (no pieceMissing): kept in NZB, listed in extras, excluded from pieces and firstPieces.
  const unknown = cleanNzb(nzbShortEnd, { title: 'Harbor.2026' });
  assert.equal(unknown.nzb, nzbShortEnd);
  assert.deepEqual(unknown.extras, ['h5-extra@example.invalid']);
  assert.deepEqual(unknown.pieces, ['h1@example.invalid', 'h2@example.invalid', 'h3@example.invalid', 'h4@example.invalid']);
  assert.deepEqual(unknown.firstPieces, ['h1@example.invalid', 'h2@example.invalid', 'h4@example.invalid']);

  // Confirmed missing: segment removed, piece counter (1/5) -> (1/4) while file counter (1/12) stays intact.
  const trimmed = cleanNzb(nzbShortEnd, {
    title: 'Harbor.2026',
    pieceMissing: id => (id === 'h5-extra@example.invalid' ? true : undefined),
  });
  assert.equal(trimmed.nzb.includes('h5-extra@example.invalid'), false);
  assert.ok(trimmed.nzb.includes('(1/12) &quot;Harbor.2026.part01.rar&quot; yEnc (1/4)'), trimmed.nzb);
  assert.deepEqual(trimmed.extras, []);
  assert.deepEqual(trimmed.pieces, ['h1@example.invalid', 'h2@example.invalid', 'h3@example.invalid', 'h4@example.invalid']);
  assert.ok(trimmed.notes.some(n => /Trimmed 1 missing past-end segment/i.test(n)));

  // Confirmed present: kept in NZB, joins pieces, not in extras.
  const present = cleanNzb(nzbShortEnd, {
    title: 'Harbor.2026',
    pieceMissing: id => (id === 'h5-extra@example.invalid' ? false : undefined),
  });
  assert.equal(present.nzb, nzbShortEnd);
  assert.deepEqual(present.extras, []);
  assert.equal(present.pieces.length, 5);
});

test('past-end extras past subject (1/N) count are detected, while bogus (1/1) and wrong-high totals are ignored', () => {
  const pastCount = buildNzb([
    {
      subject: '&quot;Pier.2026.mkv&quot; yEnc (1/3)',
      segments: [
        { id: 'p1@example.invalid', bytes: 700000, number: 1 },
        { id: 'p2@example.invalid', bytes: 700000, number: 2 },
        { id: 'p3@example.invalid', bytes: 700000, number: 3 },
        { id: 'p4-extra@example.invalid', bytes: 700000, number: 4 },
      ],
    },
  ]);
  const out = cleanNzb(pastCount, { title: 'Pier.2026', pieceMissing: id => (id === 'p4-extra@example.invalid' ? true : undefined) });
  assert.equal(out.nzb.includes('p4-extra@example.invalid'), false);
  assert.ok(out.nzb.includes('yEnc (1/3)'));
  assert.equal(out.pieces.length, 3);

  // Bogus yEnc (1/1) on 4 segments: must NOT treat segments 2..4 as extras.
  const bogusOne = buildNzb([
    { subject: '&quot;Bogus.2026.mkv&quot; yEnc (1/1)', segments: makeSegs('bg', 4) },
  ]);
  const outBogus = cleanNzb(bogusOne, { title: 'Bogus.2026' });
  assert.deepEqual(outBogus.extras, []);
  assert.equal(outBogus.pieces.length, 4);

  // Wrong-high subject total (1/10) on 4 segments: untouched.
  const highTotal = buildNzb([
    { subject: '&quot;High.2026.mkv&quot; yEnc (1/10)', segments: makeSegs('hi', 4) },
  ]);
  const outHigh = cleanNzb(highTotal, { title: 'High.2026' });
  assert.deepEqual(outHigh.extras, []);
  assert.equal(outHigh.pieces.length, 4);
});

test('unpadded scrambled parts (.1 to .9) are flagged dead; padded, lone, and .7z splits are not', () => {
  for (const names of [
    ['83c1.1', '83c1.2', '83c1.3'],
    ['83c1.9', '83c1.10', '83c1.11'],
  ]) {
    const nzb = buildNzb(names.map((n, i) => ({ subject: `&quot;${n}&quot; yEnc (1/3)`, segments: makeSegs(`u${i}`, 3) })));
    const out = cleanNzb(nzb, { title: 'Unpadded.2026' });
    assert.ok(out.dead, `expected dead for ${names.join(', ')}`);
    assert.deepEqual(out.pieces, []);
    assert.deepEqual(out.firstPieces, []);
  }

  for (const names of [
    ['Film.2026.DD5.1.mkv'],
    ['Film.DD5.1', 'Film.par2'],
    ['83c1.01', '83c1.02', '83c1.03'],
    ['archive.7z.1', 'archive.7z.2'],
  ]) {
    const nzb = buildNzb(names.map((n, i) => ({ subject: `&quot;${n}&quot; yEnc (1/3)`, segments: makeSegs(`ok${i}`, 3) })));
    const out = cleanNzb(nzb, { title: 'Allowed.2026' });
    assert.equal(out.dead, undefined, `unexpected dead for ${names.join(', ')}`);
  }
});

test('entities, angle brackets, odd quotes, nested brackets, and one-line NZBs all work', () => {
  const oddNzb = buildNzb([
    {
      subject: '[TAG]-[newz[NZB].nfo]-[1/3] - &quot;&quot; yEnc 13 (1/1)',
      segments: [{ id: '&lt;nfo&amp;1@example.invalid&gt;', bytes: 100, number: 1 }],
      poster: 'User <u@example.invalid>',
    },
    {
      subject: '&#34;Release Title&#34; [2/3] - &#34;It&#39;s.A&amp;B.2026.mkv&#34; yEnc (1/3)',
      segments: [
        { id: '&lt;seg&amp;1@example.invalid&gt;', bytes: 700000, number: 1 },
        { id: '  &lt;seg&#39;2@example.invalid&gt;  ', bytes: 700000, number: 2 },
        { id: 'seg3@example.invalid', bytes: 300000, number: 3 },
      ],
      poster: 'User <u@example.invalid>',
    },
  ], { oneLine: true });

  const out = cleanNzb(oddNzb, { title: "It's.A&B.2026" });
  assert.equal(out.nzb.includes('newz[NZB].nfo'), false);
  assert.ok(out.nzb.includes('It&#39;s.A&amp;B.2026.mkv'));
  assert.ok(out.nzb.startsWith('<?xml version="1.0" encoding="UTF-8"?><nzb'));
  assert.deepEqual(out.pieces, [
    'seg&1@example.invalid',
    "seg'2@example.invalid",
    'seg3@example.invalid',
  ]);

  // Single-quoted subject attribute with raw double quotes inside (extensionless rewrite + noise strip on one line).
  const singleQuoted = buildNzb([
    { subject: 'One.Line-AsRequested [1/2] "6WMC.mkv" yEnc (1/3)', quote: "'", segments: makeSegs('sq', 3) },
    { subject: '"One.Line.par2" yEnc (1/1)', quote: "'", segments: makeSegs('sp', 1, 1000) },
  ], { oneLine: true });
  const outSq = cleanNzb(singleQuoted, { title: 'One.Line-AsRequested' });
  assert.ok(outSq.nzb.includes(`subject='One.Line-AsRequested [1/2] "One.Line-AsRequested.mkv" yEnc (1/3)'`), outSq.nzb);
  assert.equal(outSq.nzb.includes('One.Line.par2'), false);
});

test('20 MB NZB cleans accurately and scales linearly with size', () => {
  const makeBigNzb = (volumes: number) => {
    const segLine = (v: number, s: number) =>
      `      <segment bytes="739600" number="${s}">v${v}s${s}.abcdef0123456789abcdef0123456789@example.invalid</segment>\n`;
    const chunks: string[] = [
      '<?xml version="1.0" encoding="UTF-8"?>\n<nzb xmlns="http://www.newzbin.com/DTD/2003/nzb">\n',
      '  <file poster="p@example.invalid" date="1700000000" subject="&quot;Big.2026.par2&quot; yEnc (1/1)"><groups><group>a.b.x</group></groups><segments>\n' +
      '      <segment bytes="50000" number="1">par2.0001@example.invalid</segment>\n' +
      '  </segments></file>\n',
    ];
    for (let v = 1; v <= volumes; v++) {
      const num = String(v).padStart(3, '0');
      chunks.push(`  <file poster="p@example.invalid" date="1700000000" subject="&quot;Big.2026.part${num}.rar&quot; yEnc (1/1000)"><groups><group>a.b.x</group></groups><segments>\n`);
      for (let s = 1; s <= 1000; s++) chunks.push(segLine(v, s));
      chunks.push('  </segments></file>\n');
    }
    chunks.push('</nzb>\n');
    return chunks.join('');
  };

  const smallNzb = makeBigNzb(50);  // ~5 MB
  const bigNzb = makeBigNzb(200);   // ~21 MB (4x size)
  assert.ok(bigNzb.length >= 20 * 1024 * 1024, `expected >= 20 MB, got ${(bigNzb.length / 1024 / 1024).toFixed(2)} MB`);

  // Warm up V8 JIT on a small NZB first.
  cleanNzb(buildNzb([{ subject: '&quot;Warm.mkv&quot; yEnc (1/2)', segments: makeSegs('w', 2) }]), { title: 'Warm' });

  const tSmall0 = performance.now();
  const outSmall = cleanNzb(smallNzb, { title: 'Big.2026' });
  const smallMs = performance.now() - tSmall0;

  const tBig0 = performance.now();
  const outBig = cleanNzb(bigNzb, { title: 'Big.2026' });
  const bigMs = performance.now() - tBig0;

  assert.equal(outSmall.pieces.length, 50_000);
  assert.equal(outBig.pieces.length, 200_000);
  assert.equal(outBig.firstPieces.length, 202); // 200 volume firsts + part 1's 2nd + part 200's last
  assert.equal(outBig.nzb.includes('Big.2026.par2'), false);
  // 4x size must stay far below quadratic (16x) and well within a generous CI ceiling.
  assert.ok(bigMs < 5000, `20 MB NZB took ${bigMs.toFixed(1)} ms (5 MB took ${smallMs.toFixed(1)} ms)`);
  assert.ok(bigMs < Math.max(smallMs * 10, 500), `non-linear scaling: 5 MB=${smallMs.toFixed(1)} ms, 20 MB=${bigMs.toFixed(1)} ms`);
});
