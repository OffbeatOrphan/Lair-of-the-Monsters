/**
 * Stream handling types shared by the stream handler, the caches and Regeneration.
 */

import type { PlayContext } from './playContext.js';

export interface StreamData {
  nzoId: string;
  videoPath: string;
  videoSize: number;
  /** Files the Backend said it holds for this Source (names or paths), for the first-byte log line. */
  offered?: string[];
  /** Release name of the Source, set on the Play entry's session so a press can name what it plays (#206). */
  sourceTitle?: string;
}

/** One indexer's Source of a Release (#300; GLOSSARY: Release): its link, release name and size on that indexer. */
export interface ReleaseSource {
  nzbUrl: string;
  title: string;
  indexerName: string;
  size?: number;
  /** Proxy exit IP captured when that indexer was searched (see RegenerationCandidate.searchExitIp). */
  searchExitIp?: string;
}

/** A Release as the Walk plays it: its first Source's fields, and every Source it has (`sources`, #300). */
export interface RegenerationCandidate {
  nzbUrl: string;
  title: string;
  indexerName: string;
  size?: number;
  isSeasonPack?: boolean;
  /** A season pack's size per episode, as the sort reads it (#658, Gemini). Absent when its episodes are not counted. */
  episodeSize?: number;
  /** A remade show's season pack with no year in its name: it may be the other version's, so the remake filter lists it
   *  last, and the Hunt lets it go before no Source without this mark (#658). */
  listedLast?: boolean;
  /** Proxy exit IP captured at search time. verifyProxyCircuit compares against
   *  this when grabbing the NZB, so a rotation+new-search between search and
   *  grab cannot silently pass verification. Persisted with the group (it's a
   *  hash, never the raw IP) so post-restart grabs still verify against the
   *  search-time IP. */
  searchExitIp?: string;
  /** Search Flow's mark (#282): sure (passes the strict name rule) or maybe (the loose rule kept it alone), and why.
   *  The Play entry's Walk tries the sure Sources first. Absent in a group saved before Search Flow. */
  flow?: 'sure' | 'maybe';
  flowWhy?: string;
  /** The extra proof that made a maybe sure (#286): at list time, or the Play-time check's (the NZB's video file). */
  proof?: string;
  /** The Release's Sources, one per indexer, in search order (#299). Absent in a group saved before #300: then the
   *  candidate is its only Source. */
  sources?: ReleaseSource[];
  /** The ways that found it (Kaiju Search's FoundBy, #380): Search memory remembers the way a played Source was found
   *  and the Walk tries what its way found first (#387). Absent in a group saved before #387. */
  foundBy?: string[];
}

export interface RegenerationGroup {
  candidates: RegenerationCandidate[];
  /** What a play of this list is for, made once when the list was built (#246). */
  context: PlayContext;
  createdAt: number;
  /** Where the backup indexers' Sources begin in `candidates`, once the backups asked when every sure Source failed
   *  have answered (#537): a clicked entry's hunt puts them after its sure Sources. Absent until then. */
  backupsFrom?: number;
}
