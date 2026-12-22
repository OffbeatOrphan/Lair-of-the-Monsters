# KaijuFlow searches only its own Newznab indexers

KaijuFlow finds Sources by asking the Newznab indexers added on its Indexers page, each with its own address and key, and nothing else. Support for Prowlarr, NZBHydra and EasyNews, inherited from upstream and hidden since the settings rebuild (#323), was removed completely: their searchers, settings, routes, synced indexer lists and docs. Decided by the owner on 2026-12-02 in the grilling of #415 ("drop ALL support for prowlarr and nzbhydra"; EasyNews: "I want it deleted everywhere").

## Why

KaijuFlow has no control over how those services work inside it. Prowlarr and NZBHydra decide which indexers are asked, how, and what comes back. EasyNews has its own search and its own downloads. Any of them can change underneath KaijuFlow, and a user who had one connected would get a KaijuFlow that searches, matches and plays in ways nobody tested. The real-use checks prove only the direct Newznab path, and every search feature built since the fork (Kaiju Search, Search Flow, title lookup, Search memory) was built and proved there; through the other three, features were found silently doing nothing (#415). One path that is tested is worth more than four that might work.

Keeping them hidden but present was the other choice, and was turned down: hidden code still has to be kept compiling, reviewed and merged around, and a config that still names one can switch it on.

## Consequences

- A config that still names an index manager, a synced indexer list or EasyNews settings searches only its own indexers: nothing reads those fields. Up to 0.6.0 startup dropped them; 0.7.0 (#1239) stopped, since 0.2.0, the first release, had dropped them already.
- Don't restore any of the three, or add another index manager or a search service, without a new decision by the owner. Upstream's README and git history show them; that is history, not a gap.
- Captured logs under `tools/brain/fixtures/` that mention EasyNews stay as they were recorded; KaijuFlow's own log lines no longer name it.
