# Only a bad Source is marked dead

The dead cache is for Sources that are bad: rejected by the Backend, failed preparation, never ready within the time budget, first byte missing. A Backend that is unreachable or misconfigured (network error, wrong key, Stremio integration off, AltMount's own internal errors) plays the failure video but leaves the Source alive, so it plays once the Backend is fixed. The dead mark is keyed by the Source, not the Backend. Spec #16, made true for NzbDAV in #20 (a network error on submit used to mark the Source dead).

The same rule holds on the indexer side (#51, 2026-11-09): an indexer that does not hand over the NZB (`429 Too Many Requests`, a 5xx, refused credentials, a network error, a download timeout) says nothing about the Source. Before #51 the grab threw a Source failure for every failed download, so a rate limit killed Healthy Sources for ever (45 such marks in the owner's config, almost all altHUB).

## Consequences

- Backends throw a Source failure (`isSourceFailure`) only for bad Sources; everything else is a plain error.
- The NZB grab (`grabNzb`) throws a Source failure only for bad content: an invalid NZB body, or a link the indexer says is gone (404 and other 4xx, an error payload with code 300). A 429, 5xx, 401/403, an error payload with another code, network error or download timeout is a plain error: failure video, Source kept. (A server that answers 500 for a removed NZB is retried on every play; that is the price of never killing a Source for a server fault.)
- The dead cache drops marks written by earlier builds for an unavailable indexer when it loads (`isIndexerUnavailableMessage`), so the lost Sources come back without a manual clean-up.
- The same load drops every mark an earlier build wrote for an error payload (`Indexer returned error: <description>`, written for every code, a refusal included, with the code not stored); a code-300 mark is now written as `Indexer says the NZB is gone (code 300): <description>` and stays. The cost, accepted by the owner (review of #239, round 2): an old mark that was a true code 300 is dropped once too, and its Source costs one grab, inside a Walk's 30, to learn again.
- The Parity scenarios `unreachable-backend-not-dead` and `indexer-unavailable-not-dead` run against every Backend.

## First byte (#86, 2026-11-10)

The first-byte check asks the Backend for the first byte of the video. Same rule for every Backend:

- 404 or 410: the file is gone. A bad Source, marked dead as before.
- 400, a refused connection or a dropped connection: says nothing about the Source. Failure video, Source stays alive and is in the next list.
- 5xx or a timeout: today's handling, unchanged (bad Source after the retries). The 2026-11-10 recording gave no evidence either way.

When a first byte fails, KaijuFlow logs one line with the status, the path it asked for and the names of the files the Backend offered. No addresses, no keys.

The case behind it, Oppenheimer: the release name ends in `.mkv`, so AltMount stored it as a folder. The file route answered 400 twice for that folder, KaijuFlow marked a good Source dead, and it plays on NzbDAV. Fixing the folder itself is a separate change in the AltMount adapter (#85). The Parity scenarios `first-byte-400-or-dropped-not-dead` and `first-byte-404-dead` run against every Backend.

## The walk's grabs (deepening spec, 2026-11-23)

The Walk's grab (`walkGrab`, then named `prefetchNzb`) used to treat every failed download alike: the Source was skipped for that play, never marked dead, and grabbed again on every later play, while the full grab (`grabNzb`) already followed this ADR. Found by the architecture review and #228 (a failed grab was also replaced twice, so a walk doubled through 324 Sources in 4.7 s). Owner's decision ("yes to all", grilling of 2026-11-23):

- The walk's grab sorts its answers as `grabNzb` does: a link the indexer says is gone (404, other 4xx) or bad content marks the Source dead; a refusal (429, 5xx, 401/403, a network error, a timeout) says nothing about the Source.
- A 200 with a Newznab error payload is sorted the same way, by its code: 300 (no such item) is a gone link, a Source failure and a dead mark; 1xx (credentials, suspended, privileges), 5xx (request or download limit) and every other code are a refusal, so the indexer is skipped for the rest of the walk and the Source is untouched (review of #239, 2026-11-23).
- An indexer that refuses a grab is skipped for the rest of that walk, so one indexer refusing downloads can't spend the day's allowance. The grabs already under way when it refuses still reach it, so it is asked at most `candidateCount` times (3 at the default setting), once at one Source at a time (review of #239, round 2). A grab that got no answer while no switched-on indexer could be reached is no refusal but a dropped line: it waits for the line, up to 45 s, and is made again; when the line stays away, the walk asks none of its indexers any more (`src/indexers/lineDown.ts`, #1387).
- An indexer in a Cooldown, or whose key was refused, is not asked at all (`src/indexers/cooldown.ts`, #1477). The grab fails at once as a refusal does: nothing is said of the Source, the walk passes that indexer by, and it is not taken for a line that is down.
- A walk stops after 30 grabs, about twice the deepest walk measured (16, The Twilight Zone S02E06), and ends as when the list runs out.
- Before a press an Ambush downloads at most 3 NZBs from each indexer for a showing, or the indexer's own number (`rateLimits.ambushGrabs`; 0: no limit), failed downloads included (#1475). An indexer at its number has not refused, and says nothing about its Sources: the walk passes it by and takes the Release from another indexer. A Release that only waits for such an indexer has not been tried, so it is not marked dead, and the backup indexers are not asked while a sure one waits. When only such Releases are left, the Ambush ends, which is no failure. A press lifts the number at once and the walk goes on, with what the Ambush downloaded counted in the 30.
- A clicked list entry (#190) grabs the same way and under the same limits. Since 0.9.6 they are the showing's (`src/play/showing.ts`, #1017): the Ambush, the clicked entry, the Pulse Hunt that takes over when it fails, and a hunt that goes on because the video went make 30 grabs in all. A grab counts when it is a download: an NZB that is here, or that another grab of the showing is downloading, is none. A new press after that showing ended has new ones.
- One rule says which episodes a dead mark is for, Pulse Hunt's and a clicked entry's alike (`isBadForEveryEpisode`, #1017): a bad grab, or a check that blocked more than the wanted episode, marks the Source for every episode; any other failure marks it as the played episode's. A Source that fails for its own reason after its hunt was stopped is marked too.
- The test stand-in answers a recording miss with 503 ("not recorded"), a refusal, so a gap in a Recording never writes a dead mark.

## Releases (#300, spec #298, 2026-11-24)

The same upload found on several indexers is one Release (GLOSSARY: Release). This ADR reads at the Release level:

- A bad Release (the check blocked it but for a hole in one indexer's NZB, below; its prepare failed for its own reason, the Backend never readied it) is marked dead on every indexer's Source of it, and a Release is dead when any of its Sources carries such a mark, a mark written before the upload was found on the other indexer included. A bad upload is not tried again from another indexer.
- A link one indexer took down (a 404 or code 300) is that indexer's: only that Source is marked (`linkOnly`), the Walk fetches the Release's Source on another indexer, and the Release is dead by such marks only once every Source's link is; so too when the link is gone only as the prepare asks for the NZB again (#1400). Up to 0.9.3 a clicked entry whose links were all gone marked the whole Release instead; the Source memory turns each such saved mark into its Source's alone as it loads, told by its words (#1400).
- A bad NZB is the upload's own: the Release is bad, marked dead on every indexer's Source, and no other indexer is asked for it (owner, 2026-11-27, the review of spec #298).
- A refusal says nothing about the Release: the Walk skips that indexer and fetches the Release's Source on another one. A Release is passed by for refusals only when every indexer that has it refused. So it is tried after all when a slower or a backup indexer brings a copy later in the same hunt, Pulse Hunt's or a clicked entry's, as one whose links were gone is, whether that hunt or another of the title found it so (#1400); the indexer that refused is not asked again, and each such grab is one of the 30.
- The Release's NZB is fetched first from the indexer whose recent NZB downloads (the last 10 timed grabs in KaijuFlow's stats) were fastest; an indexer with none comes after the measured ones; a tie goes to the indexer listed first. One Release is one grab of the Walk's 30, however many indexers that grab asked.

## A hole in the NZB (#872, 2026-12-11)

The health check samples only articles the NZB lists, so it passed a Source whose NZB left one out: The Walking Dead S05E13's NOGRP post lists `part24.rar` from article 2, and AltMount spent 6.6 s on it before refusing it. The owner's decisions:

- A Source whose NZB leaves out an article of a file the video needs is bad: the check blocks it before it asks Usenet anything, and it is marked dead as any Source the check blocks, with the file's name and the missing number in the reason. This covers a hole in the middle of a volume too, which AltMount sometimes fills and streams as degraded: an exception to [ADR 0009](0009-health-check-passes-what-altmount-streams.md).
- The mark is that indexer's Source's only (`linkOnly`, as a link one indexer took down). The hole is in this indexer's NZB; another's may be whole, so the same play grabs the Release again from the next indexer (one more of the Walk's 30 grabs).

A hole is a number missing between 1 and the highest one the NZB lists for that file (`src/health/nzbHoles.ts`). Never the subject's total or the post's file count: the Flights post of Pan's Labyrinth says 138 to 166 for most of its volumes of 137 articles, and it played. The mark has no expiry, so what cannot be judged passes:

- a file with a number under 1 (numbers from 0, a segment without a number), or with a number twice, or named more than once in the NZB;
- an archive whose names do not say it is one RAR or 7z set: number-named (`<hash>.12`, a Scrambled RAR set's too) and random names, as a par2 file can be among them, and two archives of one stem (`film.rar` beside `film.part01.rar`);
- an NZB with several videos or several archive sets, unless every one the video can come from has a hole. In a pack with a file or a set an episode, the asked episode's is judged alone, and the mark is that episode's only, as for a pack the check blocks on its wanted episode. That needs every other one to be named for one other episode: else the one named for the asked episode can be an extra, and the video in another;
- the archives of an NZB that also has a loose video, however small: the check then looks at the loose video only;
- a loose video beside archives or other files half its size or more, and an archive set beside such files: the video can be in those (par2 files are not counted).

A season pack in one RAR set with a hole is dead for every episode, also those that lie in whole volumes and would have played: the NZB does not say which volumes hold which. The owner decided on 2026-12-11 to keep it so for now, and to look at it again for the next Version.

### Whole volumes left out of a RAR set (#1048, 2026-12-18)

The Cat in the Hat's only Source listed 23 of its RAR set's 35 volumes, and AltMount refused it. A RAR set whose NZB leaves out whole volumes is a hole like the above: blocked at the same step, before Usenet is asked, the same mark, for that indexer's Source only, and the lowest missing volume's name in the reason. A volume is missing when the names show a gap between the set's first (`.rar`, or `.part1.rar`) and the highest one listed. The same cases pass as above, but for an old-style set without its `.rar`, which lacks its first volume. These pass too:

- a lone volume, and a 7z set;
- an old-style set that goes from `.rar` to `.r01`: the poster can have numbered it so, and AltMount v0.4.0 counts no gap there. Telling it from a missing `.r00` needs the RAR4 volume number (#528);
- any NZB with a file that can be the volume under another name: its subject quotes no name, or it is no RAR volume, par2 or video by name and half the size of the set's largest volume or more;
- a set whose missing volume is in another of the NZB's sets, as when a poster names a set's volumes `Movie` and `Other` by turns: the two are named one way, and the volume there is half to twice the size of the set's largest. Never in another episode's set, in a pack with a set an episode. A volume that neither name lists can go unseen then;
- volumes missing after the highest one listed, or only among the `.sNN` ones past `.r99`: the names don't show the first, and a season's name (`Show.S01`) ends like the second.

`Movie.Part1.rar` beside `Movie.Part1.r00` is the first volume of an old-style set named Part1, not part 1 of a `.partN.rar` set (`archivePartsOf`).

### What the rule fails

Of the 196 different NZBs kept from past checks, the rule for articles fails one, NOGRP's.
