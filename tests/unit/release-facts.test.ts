// A release's name and what its indexer says about it become the facts a Biome's order goes by. Every name here is made
// up. Each table row says only the facts it is about; the traps are names that hold a word without meaning it.
// Run: timeout 120 node --import tsx --test --test-force-exit tests/unit/release-facts.test.ts
import test from 'node:test';
import assert from 'node:assert/strict';
import type { ReleaseFacts } from '../../src/biome/picks.ts';
import { factsOf } from '../../src/biome/releaseFacts.ts';

type Row = [title: string, facts: Partial<ReleaseFacts>];

/** Only the facts a row is about are compared, so a row fails for its own reason. */
function check(name: string, rows: Row[]): void {
  for (const [title, want] of rows) {
    test(`${name}: ${title}`, () => {
      const facts = factsOf({ title });
      assert.deepEqual(Object.fromEntries(Object.keys(want).map((k) => [k, facts[k as keyof ReleaseFacts]])), want);
    });
  }
}

test('a plain name gives every fact, and nothing it does not say', () => {
  assert.deepEqual(factsOf({ title: 'Paper.Lantern.2019.1080p.BluRay.x264-NOBODY' }), {
    languages: [], severalLanguages: false, dubbed: false, subtitles: [],
    sharpness: '1080p', source: 'bluray', service: undefined, color: 'sdr',
    hybrid: false, imax: false, longer: false, atmos: false, trusted: false,
    cinema: false, threeD: false, burnedIn: false, aiUpscale: false, badlyMade: false,
  });
  assert.equal(factsOf({ title: '' }).sharpness, 'Unknown');
});

check('sharpness', [
  ['Paper.Lantern.2019.2160p.WEB-DL-NOBODY', { sharpness: '4k' }],
  ['Paper.Lantern.2019.1440p.WEB-DL-NOBODY', { sharpness: '1440p' }],
  ['Paper.Lantern.2019.810p.WEB-DL-NOBODY', { sharpness: '720p' }],
  ['Paper.Lantern.2019.480p.WEB-DL-NOBODY', { sharpness: '480p' }],
  ['Paper.Lantern.2019.WEB-DL-NOBODY', { sharpness: 'Unknown' }],
]);

check('source', [
  ['Paper.Lantern.2019.2160p.UHD.BluRay.REMUX.HEVC-NOBODY', { source: 'remux' }],
  ['Paper.Lantern.2019.2160p.Hybrid.UHD.BluRay.REMUX.HEVC-NOBODY', { source: 'remux', hybrid: true }],
  ['Paper.Lantern.2019.1080p.BDRip.x265-NOBODY', { source: 'bluray' }],
  ['Paper.Lantern.2019.1080p.WEBRip.x265-NOBODY', { source: 'web' }],
  ['Paper.Lantern.2019.1080p.WEB.h264-NOBODY', { source: 'web' }],
  ['Paper.Lantern.2019.2160p.WEB-DL.H.265.REMUX-NOBODY', { source: 'web' }],
  ['The.Paper.Web.2019.1080p.BluRay.REMUX.AVC-NOBODY', { source: 'remux' }],
  ['Paper.Lantern.2019.1080p.HDTV.x264-NOBODY', { source: 'other' }],
  ['Paper.Lantern.2019.1080p.x264-NOBODY', { source: 'other' }],
]);

check('service', [
  ['Paper.Lantern.2019.1080p.HMAX.WEB-DL.DDP5.1-NOBODY', { service: 'hmax' }],
  ['Paper.Lantern.2019.1080p.MAX.WEB-DL.DDP5.1-NOBODY', { service: 'hmax' }],
  ['Paper.Lantern.2019.1080p.NF.WEB-DL.DDP5.1-NOBODY', { service: 'nf' }],
  ['Paper.Lantern.S01E02.1080p.ATVP.WEB-DL-NOBODY', { service: 'atvp' }],
  ['Paper.Lantern.S01E02.1080p.ATVp.WEB-DL-NOBODY', { service: 'atvp' }],
  ['Paper Lantern 2019 1080p AMZN WEBRip x264-NOBODY', { service: 'amzn' }],
  ['Paper.Lantern.2019.AMZN.1080p.WEBRip.x264-NOBODY', { service: 'amzn' }],
  ['Paper.Lantern.2019.1080p.DSNP.WEB-DL-NOBODY', { service: 'dsnp' }],
  ['Paper.Lantern.2019.1080p.HULU.WEB-DL-NOBODY', { service: 'hulu' }],
  ['Paper.Lantern.2019.1080p.PCOK.WEB-DL-NOBODY', { service: 'pcok' }],
  ['Paper.Lantern.2019.1080p.PMTP.WEB-DL-NOBODY', { service: 'pmtp' }],
  ['paper.lantern.s01e02.1080p.nf.web-dl.h264-nobody', { service: 'nf' }],
  // A service nobody can pick is none, and a word of the title is not one
  ['Paper.Lantern.2019.1080p.CR.WEB-DL-NOBODY', { service: undefined }],
  ['Paper.MAX.2019.1080p.WEB-DL-NOBODY', { service: undefined }],
  ['Paper.Lantern.S01E02.Max.1080p.WEB-DL-NOBODY', { service: undefined }],
]);

check('color', [
  ['Paper.Lantern.2019.2160p.WEB-DL.DV.HDR.H.265-NOBODY', { color: 'dvHdr' }],
  ['Paper.Lantern.2019.2160p.WEB-DL.DV.HDR10Plus.H.265-NOBODY', { color: 'dvHdr' }],
  // Dolby Vision alone: a disc always has HDR under it, a service does not
  ['Paper.Lantern.2019.2160p.UHD.BluRay.REMUX.DV.HEVC-NOBODY', { color: 'dvHdr' }],
  ['Paper.Lantern.2019.2160p.BluRay.DoVi.x265-NOBODY', { color: 'dvHdr' }],
  ['Paper.Lantern.2019.2160p.NF.WEB-DL.DV.H.265-NOBODY', { color: 'dv' }],
  ['Paper.Lantern.2019.2160p.WEB-DL.DV.H.265.REMUX-NOBODY', { color: 'dv' }],
  ['Paper.Lantern.2019.2160p.DV.H.265-NOBODY', { color: 'dv' }],
  ['Paper.Lantern.2019.2160p.WEB-DL.HDR10.H.265-NOBODY', { color: 'hdr' }],
  ['Paper.Lantern.2019.2160p.WEB-DL.HDR10+.H.265-NOBODY', { color: 'hdr' }],
  ['Paper.Lantern.2019.2160p.HLG.HDTV.H.265-NOBODY', { color: 'hdr' }],
  ['Paper.Lantern.2019.2160p.SDR.WEB-DL.H.265-NOBODY', { color: 'sdr' }],
  ['Paper.Lantern.2019.1080p.WEB-DL.10bit.H.265-NOBODY', { color: 'sdr' }],
]);

check('extras', [
  ['Paper.Lantern.2019.HYBRiD.2160p.WEB-DL-NOBODY', { hybrid: true }],
  ['Paper_Lantern_2019_Hybrid_1080p_BluRay_x264-NOBODY', { hybrid: true }],
  ['The.Hybrid.2019.1080p.BluRay-NOBODY', { hybrid: false }],
  ['Paper.Lantern.2019.IMAX.2160p.WEB-DL-NOBODY', { imax: true }],
  ['Paper.Lantern.IMAX.2019.2160p.WEB-DL-NOBODY', { imax: true }],
  ['IMAX.Lanterns.2019.2160p.WEB-DL-NOBODY', { imax: false }],
  ['Paper.Lantern.2019.EXTENDED.1080p.BluRay-NOBODY', { longer: true }],
  ['Paper.Lantern.Extended.2019.1080p.BluRay-NOBODY', { longer: true }],
  ['Paper.Lantern.2019.Directors.Cut.1080p.BluRay-NOBODY', { longer: true }],
  ["Paper Lantern 2019 Director's Cut 1080p BluRay-NOBODY", { longer: true }],
  ['Paper.Lantern.2019.DC.1080p.BluRay-NOBODY', { longer: true }],
  ['Paper.Lantern.2019.Theatrical.Cut.1080p.BluRay-NOBODY', { longer: false }],
  ['Paper.Lantern.2019.Remastered.1080p.BluRay-NOBODY', { longer: false }],
  ['The.Extended.Lantern.S01E02.1080p.WEB-DL-NOBODY', { longer: false }],
  ['DC.Lanterns.2019.1080p.WEB-DL-NOBODY', { longer: false }],
  ['Paper.Lantern.2019.2160p.WEB-DL.DDP5.1.Atmos-NOBODY', { atmos: true }],
  ['Paper.Lantern.2019.2160p.BluRay.TrueHD.7.1.Atmos-NOBODY', { atmos: true }],
  ['Paper.Lantern.2019.2160p.BluRay.TrueHD.7.1-NOBODY', { atmos: false }],
]);

check('last resorts', [
  ['Paper.Lantern.2019.HDCAM.x264-NOBODY', { cinema: true }],
  ['Paper.Lantern.2019.1080p.TELESYNC.x264-NOBODY', { cinema: true }],
  ['Cam.2019.1080p.NF.WEB-DL-NOBODY', { cinema: false }],
  ['Paper.Lantern.2019.3D.1080p.BluRay.HSBS-NOBODY', { threeD: true }],
  ['Paper.Lantern.3D.2019.1080p.BluRay.x264-NOBODY', { threeD: false }],
  ['Paper.Lantern.2019.HC.1080p.WEBRip-NOBODY', { burnedIn: true }],
  ['Paper.Lantern.2019.KORSUB.1080p.WEBRip-NOBODY', { burnedIn: true }],
  ['Paper.Lantern.2019.1080p.WEBRip.Hardsubbed-NOBODY', { burnedIn: true }],
  ['Paper.Lantern.2019.1080p.WEB-DL.ESub-NOBODY', { burnedIn: false }],
  ['HC.Lanterns.2019.1080p.WEB-DL-NOBODY', { burnedIn: false }],
  ['Paper.Lantern.2019.2160p.UPSCALED.x265-NOBODY', { aiUpscale: true }],
  ['Paper.Lantern.2019.2160p.Ai-Enhanced.x265-NOBODY', { aiUpscale: true }],
  ['The.Upscale.2019.1080p.WEB-DL-NOBODY', { aiUpscale: false }],
]);
