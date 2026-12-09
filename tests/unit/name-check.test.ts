// The name check (#746, #747): an odd name, a Source an ID search found whose name fits none of the title's names, is
// looked up by its name on TMDB and TVDB (Cinemeta when no key is set). One that is exactly another title's name is
// dropped; one the lookup gives for the title asked for is sure; one that stays unsure plays last, with a mark. A
// matching size alone no longer makes an odd name sure. The release names and sizes are the saved checks' (2026-12-08).
// Run: npm run test:unit
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { listRuleForTitle } from '../../src/addon/listRule.ts';
import type { FlowTitle } from '../../src/parsers/searchFlow.ts';
import { captureLogs } from './capture-logs.ts';

/** A Release as Kaiju Search hands it to the list: one indexer's Source, the ways that found it. */
function found(title: string, size: number, foundBy: string[], indexerName = 'DrunkenSlug') {
  return { title, size, link: `https://indexer.test/getnzb/${encodeURIComponent(title)}-${size}`, indexerName, foundBy };
}

/** The list's rule for a title as its title lookup knows it, for a viewer's play of it. */
function ruleOf(imdbId: string, flow: FlowTitle) {
  return listRuleForTitle({ manifestKey: 'unit-test', type: flow.type, imdbId, season: flow.season, episode: flow.episode }, { flow }).rule;
}

const pansLabyrinth: FlowTitle = { type: 'movie', name: "Pan's Labyrinth", year: '2006' };

test("an odd name the size of a sure Source is not made sure by its size alone (#747: Hellboy under Pan's Labyrinth)", async () => {
  const rule = ruleOf('tt0457430', pansLabyrinth);
  const list = [
    found('Pans.Labyrinth.2006.2160p.HDR.UHD.BluRay.DTS-HD.MA.5.1.x265-10bit-HDS', 15516165473, ['id:imdb', 'name:main']),
    found('Hellboy I (2004) 1080p', 15516871914, ['id:imdb'], 'NinjaCentral'),
  ];
  let kept: any[] = [];
  await captureLogs(async () => { kept = rule.keeps(list); });
  const hellboy = kept.find(r => r.title.startsWith('Hellboy'));
  assert.ok(hellboy, 'the list keeps it (the lookup has not said it is another title)');
  assert.equal(hellboy.flow, 'maybe');
  assert.equal(hellboy.proof, undefined);
});
